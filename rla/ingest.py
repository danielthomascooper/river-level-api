"""Load published forecast files into the store.

  python -m rla.ingest --root DATA hourly DIR     DIR holds latest.json and g/<id>.json
  python -m rla.ingest --root DATA daily DIR      DIR is the site's public/data/v1
  python -m rla.ingest --root DATA daily-issue FILE   a past issue, without touching the catalogue
"""
import argparse
import json
from pathlib import Path

from . import shape
from .store import Store

KEEP_HOURLY = 30 * 24
KEEP_DAILY = 400
MIN_GAUGES = 1000


def load(path: Path):
    return json.loads(path.read_text())


def check_count(n: int, least: int) -> None:
    if n < least:
        raise SystemExit(f"only {n} gauges, expected at least {least}: not loaded")


def hourly(store: Store, src: Path, least: int, history_only: bool = False) -> str:
    latest = load(src / "latest.json")
    raw = {int(p.stem): load(p) for p in sorted((src / "g").glob("*.json"))}
    check_count(len(raw), least)
    mixed = sorted(i for i, g in raw.items() if g["issue"] != latest["issue"])
    if mixed:
        raise SystemExit(f"{len(mixed)} gauges are from another issue than {latest['issue']}, e.g. {mixed[0]}: not loaded")
    issue = shape.parse_time(latest["issue"]).strftime("%Y%m%dT%H")
    summary = {"issued": latest["issue"], "made": latest["made"], "model": latest["model"],
               "gauges": [shape.hourly_row(i, g) for i, g in raw.items()]}
    # The site's files first: once current.json names the issue, everything about it is in place.
    if not history_only:
        store.write_site(issue, src)
    store.write_issue("hourly", issue, raw, summary)
    store.prune("hourly", KEEP_HOURLY)
    return issue


def daily_issue(store: Store, path: Path, least: int) -> str:
    d = load(path)
    check_count(len(d["stations"]), least)
    store.write_issue("daily", d["issue"], d["stations"], {"issued": d["issue"], "engine": d["engine"]})
    store.prune("daily", KEEP_DAILY)
    return d["issue"]


def daily(store: Store, src: Path, least: int) -> str:
    stations = load(src / "stations.json")
    check_count(len(stations["stations"]), least)
    skill = {name: load(src / f"{name}.json") for name in ("skill", "skill_new")}
    store.write_catalogue({
        "issue": stations["issue"],
        "gauges": [shape.gauge(s) for s in stations["stations"]],
        "accuracy": skill,
    })
    return daily_issue(store, src / "forecast.json", least)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--min-gauges", type=int, default=MIN_GAUGES)
    ap.add_argument("--history-only", action="store_true", help="hourly: leave the website's files alone")
    ap.add_argument("kind", choices=("hourly", "daily", "daily-issue"))
    ap.add_argument("src", type=Path)
    a = ap.parse_args()
    store = Store(a.root)
    if a.kind == "hourly":
        issue = hourly(store, a.src, a.min_gauges, a.history_only)
    else:
        issue = {"daily": daily, "daily-issue": daily_issue}[a.kind](store, a.src, a.min_gauges)
    print(f"loaded {a.kind} {issue}")


if __name__ == "__main__":
    main()
