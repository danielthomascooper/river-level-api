"""The site's compact files (millimetres, positional arrays) as the public API's objects (metres, named fields)."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

BANDS = ("raised", "high", "very_high")
WINDOWS = ("6", "12", "24")
# Gauges whose bands are centimetres apart, so a band says little: the level (m) each is out of its usual range above.
STEADY = {int(k): v for k, v in json.loads(Path(__file__).with_name("steady.json").read_text()).items()}

# Provisional gauges' heights come from RiverLevels.uk's records, whose licence asks for this wherever they appear.
PROVISIONAL_CREDIT = {
    "text": "Provisional heights derived from historical daily river levels published by RiverLevels.uk "
            "(https://riverlevels.uk), with spikes and implausible values removed. Contains Environment Agency data "
            "(c) Crown copyright, Open Government Licence v3.0.",
    "name": "CC BY-SA 2.0 UK: England & Wales",
    "url": "https://creativecommons.org/licenses/by-sa/2.0/uk/",
}


def metres(mm):
    return None if mm is None else round(mm / 1000, 3)


def parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%MZ")


def hours(start: str, n: int) -> list[str]:
    t = parse_time(start)
    return [stamp(t + timedelta(hours=i)) for i in range(n)]


def band_of(gauge_id, level, thresholds):
    """The highest band the level is at or above; a steady gauge is only ever in or above its usual range."""
    if level is None or not thresholds:
        return None
    if gauge_id in STEADY:
        return "above_usual" if level >= round(STEADY[gauge_id] * 1000) else "steady"
    reached = [b for b, t in zip(BANDS, thresholds) if t is not None and level >= t]
    return reached[-1] if reached else "normal"


def windows(raw, fn):
    return {f"next_{w}h": fn(raw[w]) for w in WINDOWS if w in raw} if raw else None


def chances(p):
    return dict(zip(BANDS, p))


def highest(w):
    return {"level_m": metres(w[1]), "low_90_m": metres(w[0]), "high_90_m": metres(w[2])}


def hourly(raw: dict) -> dict:
    """`raw` is one v1/hourly/g/<id>.json."""
    held = bool(raw.get("held"))
    obs, fc = raw.get("obs"), None if held else raw.get("fc")
    out = {
        "issued": raw["issue"],
        "status": "held" if held else "ok",
        "held_reason": raw.get("why") if held else None,
        "level_now_m": metres(raw.get("now")),
        "band_now": band_of(raw["id"], raw.get("now"), raw.get("thr")),
        "thresholds_m": dict(zip(BANDS, map(metres, raw["thr"]))) if raw.get("thr") else None,
        "chance_of_reaching": None if held else windows(raw.get("p"), chances),
        "highest": None if held else windows(raw.get("wmax"), highest),
        "observed": [],
        "forecast": [],
    }
    if obs:
        out["observed"] = [{"time": t, "level_m": metres(v)} for t, v in zip(hours(obs["t0"], len(obs["l"])), obs["l"])]
    if fc:
        cols = zip(hours(fc["t0"], len(fc["m"])), fc["m"], fc["lo50"], fc["hi50"], fc["lo90"], fc["hi90"])
        out["forecast"] = [
            {"time": t, "level_m": metres(m), "low_50_m": metres(a), "high_50_m": metres(b),
             "low_90_m": metres(c), "high_90_m": metres(d)}
            for t, m, a, b, c, d in cols
        ]
    return out


def hourly_row(gauge_id: int, raw: dict) -> dict:
    """One gauge's line in the all-gauges file."""
    held = bool(raw.get("held"))
    top = None if held else (raw.get("wmax") or {}).get("24")
    p = None if held else (raw.get("p") or {}).get("24")
    return {
        "id": gauge_id,
        "status": "held" if held else "ok",
        "level_now_m": metres(raw.get("now")),
        "band_now": band_of(raw["id"], raw.get("now"), raw.get("thr")),
        "highest_24h": highest(top) if top else None,
        "chance_24h": chances(p) if p else None,
    }


def daily(raw: dict) -> dict:
    """`raw` is one station of the site's forecast.json."""
    keys = dict(zip(("q90", "q95", "q99"), BANDS))
    return {
        "level_now_m": raw.get("level_now_m"),
        "days": [
            {
                "date": d["date"],
                "highest_m": {k.replace("q", "p"): v for k, v in d["quantiles_m"].items()},
                "chance_of_reaching": {name: d["p"][k] if d["usable"].get(k) else None for k, name in keys.items()},
            }
            for d in raw["leads"]
        ],
    }


def gauge(s: dict) -> dict:
    """`s` is one station of the site's stations.json."""
    t = s["thresholds_m"]
    acc = s.get("accuracy") or {}
    return {
        "id": s["id"],
        "name": s["name"],
        "river": s.get("river"),
        "region": s["region"],
        "lat": s["lat"],
        "lon": s["lon"],
        "thresholds_m": {"raised": t["q90"], "high": t["q95"], "very_high": t["q99"]},
        "steady_below_m": STEADY.get(s["id"]),
        "thresholds_provisional": bool(s.get("provisional")),
        "thresholds_credit": PROVISIONAL_CREDIT if s.get("provisional") else None,
        "record": {"level_m": s["record_m"], "date": s["record_date"]},
        "accuracy_grade": acc.get("grade"),
        "official_page": s.get("ea_live_url"),
    }
