"""What the published forecasts said before rivers reached High, and how far off they were, as one JSON file for the website.

  python -m lake.record --warehouse FILE --out FILE
"""
import argparse
import json
from pathlib import Path

import duckdb

# A river needs three forecasts before it for a miss to be the forecast's and not a missing run's.
COUNTED = "issues_before >= 3"
RECENT = 10


def record(warehouse: Path) -> dict:
    c = duckdb.connect(str(warehouse), read_only=True)
    c.execute("set timezone = 'UTC'")

    def rows(sql: str) -> list[dict]:
        r = c.sql(sql)
        return [dict(zip(r.columns, x)) for x in r.fetchall()]

    iso = "strftime({}, '%Y-%m-%dT%H:%MZ')".format
    return {
        "v": 1,
        **rows(f"select {iso('min(issued)')} as since, {iso('max(valid_at)')} as until from fct_forecast_scored")[0],
        "reached": rows(f"""
            select count(*) as n, count(*) filter (where was_flagged) as shown, count(*) filter (where highest_chance is null) as no_chance,
                   round(median(hours_ahead)) ::int as median_hours
            from fct_high_crossing where {COUNTED}""")[0],
        "shown": {k: rows(f"select count(*) as n, count(*) filter (where came_true) as came_true from fct_high_flag where {w}")[0]
                  for k, w in (("likely", "highest_chance >= 0.5"), ("possible", "highest_chance < 0.5"))},
        "recent": rows(f"""
            select x.gauge_id as id, g.gauge_name as name, g.river, {iso('x.crossed_at')} as at,
                   round(x.highest_chance::double, 2) as chance, floor(x.hours_ahead)::int as hours
            from fct_high_crossing x join dim_gauge g using (gauge_id)
            where {COUNTED} and x.highest_chance is not null
            order by x.crossed_at desc, x.gauge_id limit {RECENT}"""),
        "error": rows("""
            select lead_h, count(*) as n, round(100 * avg(error_m), 1)::double as cm, round(avg(in_90_range::int), 3)::double as in_range,
                   count(*) filter (where level_band in ('high', 'very_high')) as high_n,
                   round(100 * avg(error_m) filter (where level_band in ('high', 'very_high')), 1)::double as high_cm,
                   round(avg(in_90_range::int) filter (where level_band in ('high', 'very_high')), 3)::double as high_in_range
            from fct_forecast_scored where lead_h in (6, 24, 48, 72) group by lead_h order by lead_h"""),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--warehouse", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    d = record(a.warehouse)
    tmp = a.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, separators=(",", ":"), ensure_ascii=False))
    tmp.replace(a.out)
    print(f"record: {d['reached']} {d['shown']}")


if __name__ == "__main__":
    main()
