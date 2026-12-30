"""Published forecasts as Parquet tables, one file per issue.

  python -m lake.build --store DIR --lake DIR [--daily DIR]

  forecast_hourly/date=2026-12-30/20261230T16.parquet   one row per gauge and hour ahead
  issue_hourly/date=...                                 one row per gauge: held or not, chances, highest level
  forecast_daily/date=...                               one row per gauge and day ahead
  observed_hourly/date=2026-12-30/levels.parquet        the level at each gauge and hour, as last read
  gauges.parquet

A finished issue is never rewritten. A day of levels only gains or corrects readings.
"""
import argparse
import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from rla import shape
from rla.store import Store, unpack

TIME = pa.timestamp("s", tz="UTC")
M = pa.float32()
FORECAST = pa.schema([("issued", TIME), ("gauge_id", pa.int64()), ("lead_h", pa.int16()), ("valid", TIME),
                      ("p05", M), ("p25", M), ("p50", M), ("p75", M), ("p95", M)])
ISSUE = pa.schema([("issued", TIME), ("made", TIME), ("gauge_id", pa.int64()), ("held", pa.bool_()), ("held_reason", pa.string()),
                   ("level_now_m", M), *((f"threshold_{b}_m", M) for b in shape.BANDS),
                   *((f"chance_{b}_{w}h", M) for w in shape.WINDOWS for b in shape.BANDS),
                   *((f"highest_{w}h_{q}", M) for w in shape.WINDOWS for q in ("p05", "p50", "p95"))])
DAILY = pa.schema([("issued", pa.date32()), ("gauge_id", pa.int64()), ("lead_days", pa.int16()), ("day", pa.date32()),
                   *((q, M) for q in ("p05", "p25", "p50", "p75", "p95", "p99")),
                   *((f"chance_{b}", M) for b in shape.BANDS)])
OBSERVED = pa.schema([("gauge_id", pa.int64()), ("time", TIME), ("level_m", M)])


def write(path: Path, rows: list[dict], schema: pa.Schema) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), tmp, compression="zstd")
    if pq.read_metadata(tmp).num_rows != len(rows):
        raise RuntimeError(f"{path.name}: written short")
    os.replace(tmp, path)


def gauges_in(store: Store, kind: str, issue: str):
    db = sqlite3.connect(f"file:{store.path(kind, issue)}?immutable=1", uri=True)
    try:
        for i, body in db.execute("select id, body from gauge order by id"):
            yield i, unpack(body)
    finally:
        db.close()


def hourly_rows(gauges):
    ahead, summary, seen = [], [], {}
    for i, g in gauges:
        issued, held = shape.parse_time(g["issue"]), bool(g["held"])
        row = {"issued": issued, "made": shape.parse_time(g["made"]), "gauge_id": i, "held": held,
               "held_reason": g.get("why") if held else None, "level_now_m": shape.metres(g.get("now"))}
        row |= {f"threshold_{b}_m": shape.metres(t) for b, t in zip(shape.BANDS, g["thr"])}
        if not held:
            for w in shape.WINDOWS:
                row |= {f"chance_{b}_{w}h": c for b, c in zip(shape.BANDS, (g.get("p") or {}).get(w) or ())}
                row |= {f"highest_{w}h_{q}": shape.metres(v) for q, v in zip(("p05", "p50", "p95"), (g.get("wmax") or {}).get(w) or ())}
        summary.append(row)
        if g.get("obs"):
            start = shape.parse_time(g["obs"]["t0"])
            for n, v in enumerate(g["obs"]["l"]):
                if v is not None:
                    seen[i, start + timedelta(hours=n)] = shape.metres(v)
        fc = None if held else g.get("fc")
        if fc:
            start = shape.parse_time(fc["t0"])
            for n, (m, a, b, c, d) in enumerate(zip(fc["m"], fc["lo50"], fc["hi50"], fc["lo90"], fc["hi90"])):
                valid = start + timedelta(hours=n)
                ahead.append({"issued": issued, "gauge_id": i, "lead_h": round((valid - issued).total_seconds() / 3600), "valid": valid,
                              **{q: shape.metres(v) for q, v in zip(("p05", "p25", "p50", "p75", "p95"), (c, a, m, b, d))}})
    return ahead, summary, seen


def merge_observed(lake: Path, seen: dict) -> int:
    """Newer readings win; hours only the old file has are kept."""
    days: dict[str, dict] = {}
    for (i, t), v in seen.items():
        days.setdefault(f"{t:%Y-%m-%d}", {})[i, t] = v
    for day, new in days.items():
        path = lake / "observed_hourly" / f"date={day}" / "levels.parquet"
        old = {(r["gauge_id"], r["time"]): r["level_m"] for r in pq.ParquetFile(path).read().to_pylist()} if path.exists() else {}
        rows = [{"gauge_id": i, "time": t, "level_m": v} for (i, t), v in sorted({**old, **new}.items())]
        write(path, rows, OBSERVED)
    return len(days)


def add_hourly(store: Store, lake: Path) -> list[str]:
    done, seen = [], {}
    for issue in reversed(store.issues("hourly")):
        day = f"date={issue[:4]}-{issue[4:6]}-{issue[6:8]}"
        ahead, summary = (lake / t / day / f"{issue}.parquet" for t in ("forecast_hourly", "issue_hourly"))
        if summary.exists():
            continue
        a, s, o = hourly_rows(gauges_in(store, "hourly", issue))
        seen |= o
        write(ahead, a, FORECAST)
        done.append((summary, s))
    # Each issue's summary goes last: it marks the issue as finished, levels included.
    merge_observed(lake, seen)
    for path, rows in done:
        write(path, rows, ISSUE)
    return [p.stem for p, _ in done]


def add_daily(src: Path, lake: Path) -> list[str]:
    done, keys = [], dict(zip(("q90", "q95", "q99"), shape.BANDS))
    for f in sorted(src.glob("????-??-??.json")):
        path = lake / "forecast_daily" / f"date={f.stem}" / f"{f.stem}.parquet"
        if path.exists():
            continue
        d, rows = json.loads(f.read_text()), []
        issued = datetime.strptime(d["issue"], "%Y-%m-%d").date()
        for i, s in d["stations"].items():
            for lead in s["leads"]:
                rows.append({"issued": issued, "gauge_id": int(i), "lead_days": lead["lead"], "day": datetime.strptime(lead["date"], "%Y-%m-%d").date(),
                             **{q.replace("q", "p"): v for q, v in lead["quantiles_m"].items()},
                             **{f"chance_{b}": lead["p"][k] if lead["usable"].get(k) else None for k, b in keys.items()}})
        write(path, rows, DAILY)
        done.append(f.stem)
    return done


def add_gauges(store: Store, lake: Path) -> int:
    rows = []
    for g in store.catalogue()["gauges"]:
        flat = {k: v for k, v in g.items() if k not in ("thresholds_m", "thresholds_credit", "record")}
        rows.append({**flat, **{f"{b}_m": v for b, v in g["thresholds_m"].items()}, "record_m": g["record"]["level_m"], "record_date": g["record"]["date"]})
    write(lake / "gauges.parquet", rows, pa.Table.from_pylist(rows).schema)
    return len(rows)


def missing(lake: Path, table: str, pattern: str, step: timedelta) -> list[str]:
    """Issues absent between the first and last held."""
    have = {p.stem for p in (lake / table).glob("date=*/*.parquet")}
    if not have:
        return []
    t, end = (datetime.strptime(s, pattern) for s in (min(have), max(have)))
    gaps = []
    while t < end:
        t += step
        if t.strftime(pattern) not in have:
            gaps.append(t.strftime(pattern))
    return gaps


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", required=True, type=Path)
    ap.add_argument("--lake", required=True, type=Path)
    ap.add_argument("--daily", type=Path, help="folder of past daily issues, YYYY-MM-DD.json")
    a = ap.parse_args()
    store = Store(a.store)
    new = add_hourly(store, a.lake)
    days = add_daily(a.daily, a.lake) if a.daily else []
    n = add_gauges(store, a.lake)
    print(f"lake: {len(new)} hourly and {len(days)} daily issues added, {n} gauges")
    for table, pattern, step in (("issue_hourly", "%Y%m%dT%H", timedelta(hours=6)), ("forecast_daily", "%Y-%m-%d", timedelta(days=1))):
        gaps = missing(a.lake, table, pattern, step)
        if gaps:
            print(f"lake: {table} is missing {len(gaps)}, {gaps[0]} to {gaps[-1]}")


if __name__ == "__main__":
    main()
