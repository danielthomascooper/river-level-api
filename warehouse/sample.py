"""A small made-up lake for trying and testing the warehouse:  python -m warehouse.sample DIR"""
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa

from lake import build, warnings

GAUGES, DAYS = 12, 8
START = datetime(2026, 1, 1, 4, tzinfo=timezone.utc)


def level(gauge: int, t: datetime) -> float:
    """A river that floods every three days or so, each gauge a little later than the last."""
    h = (t - START).total_seconds() / 3600 - 3 * gauge
    return round(1 + 0.2 * math.sin(h / 24) + 1.5 * max(0, math.sin(h / 12)) ** 4, 3)


def main(lake: Path) -> None:
    gauges = [{"id": g, "name": f"Bridge {g}", "river": f"River {g % 3}", "region": "Sample", "lat": 52.0 + g / 10, "lon": -1.0,
               "steady_below_m": None, "thresholds_provisional": False, "accuracy_grade": "good", "official_page": None,
               "raised_m": 1.4, "high_m": 1.8, "very_high_m": 2.4, "record_m": 3.0, "record_date": "2020-02-16"} for g in range(1, GAUGES + 1)]
    schema = pa.schema([(k, pa.int64() if k == "id" else pa.bool_() if k == "thresholds_provisional" else pa.float64() if k in ("lat", "lon") or k.endswith("_m") else pa.string())
                        for k in gauges[0]])
    build.write(lake / "gauges.parquet", gauges, schema)
    seen = {}
    for n in range(DAYS * 4):
        issued = START + timedelta(hours=6 * n)
        ahead, summary = [], []
        for g in range(1, GAUGES + 1):
            path = [level(g, issued + timedelta(hours=h)) for h in range(73)]
            seen |= {(g, issued - timedelta(hours=h)): level(g, issued - timedelta(hours=h)) for h in range(48)}
            for h in range(1, 73):
                mid, wide = path[h] + 0.002 * h * math.sin(g + n), 0.01 + 0.003 * h
                ahead.append({"issued": issued, "gauge_id": g, "lead_h": h, "valid": issued + timedelta(hours=h),
                              "p05": mid - wide, "p25": mid - wide / 3, "p50": mid, "p75": mid + wide / 3, "p95": mid + wide})
            row = {"issued": issued, "made": issued + timedelta(minutes=50), "gauge_id": g, "held": False, "level_now_m": path[0]}
            for w in (6, 12, 24):
                top = max(path[1:w + 1])
                row |= {f"chance_{b}_{w}h": 0.8 if top >= t else 0.05 for b, t in (("raised", 1.4), ("high", 1.8), ("very_high", 2.4))}
            summary.append(row)
        day, name = f"date={issued:%Y-%m-%d}", f"{issued:%Y%m%dT%H}.parquet"
        build.write(lake / "forecast_hourly" / day / name, ahead, build.FORECAST)
        build.write(lake / "issue_hourly" / day / name, summary, build.ISSUE)
    build.merge_observed(lake, seen)
    first = START.date()
    build.write(lake / "forecast_daily" / f"date={first}" / f"{first}.parquet", [
        {"issued": first, "gauge_id": g, "lead_days": d, "day": first + timedelta(days=d), "p05": 1.0, "p25": 1.1, "p50": 1.2, "p75": 1.3, "p95": 1.5, "p99": 1.8,
         "chance_raised": 0.2, "chance_high": 0.05, "chance_very_high": 0.0} for g in range(1, GAUGES + 1) for d in (1, 2, 3)], build.DAILY)
    kinds = ("Flood Alert", "Flood Warning", "Update Flood Alert", "Severe Flood Warning")
    build.write(lake / "flood_messages.parquet", [
        {"sent_uk": datetime(2026, 1, 2 + n, 9), "region": "Sample", "area_code": f"AREA{n % 3}", "area_name": f"River {n % 3}", "type": k} for n, k in enumerate(kinds)], warnings.MESSAGES)
    build.write(lake / "gauge_warning_areas.parquet", [{"area_code": f"AREA{g % 3}", "gauge_id": g} for g in range(1, GAUGES + 1)], warnings.LINKS)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
