"""The lake as a public dataset: one Parquet file a month per table, and a description.

  python -m lake.dataset --lake DIR --out DIR
"""
import argparse
import shutil
from pathlib import Path

import duckdb

# Runs before this were rebuilt from the saved model output with later publishing rules.
AS_PUBLISHED = "timestamptz '2026-12-30 16:00:00+00'"
HEIGHTS = "raised_m, high_m, very_high_m"

MONTHLY = {
    "forecast_hourly": ("issued", "issued, gauge_id, lead_h, valid as valid_at, p05, p25, p50, p75, p95", "issued, gauge_id, lead_h"),
    "issue_hourly": ("issued", f"* exclude (threshold_raised_m, threshold_high_m, threshold_very_high_m), issued >= {AS_PUBLISHED} as as_published", "issued, gauge_id"),
    "forecast_daily": ("issued", "*", "issued, gauge_id, lead_days"),
    "observed_hourly": ("time", "gauge_id, time as observed_at, level_m", "gauge_id, time"),
}


def build(lake: Path, out: Path) -> dict[str, int]:
    c = duckdb.connect()
    c.execute("set timezone = 'UTC'; set memory_limit = '3GB'; set threads = 2")
    data = out / "data"
    shutil.rmtree(data, ignore_errors=True)
    rows = {}

    def save(sql: str, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        c.execute(f"copy ({sql}) to '{path}' (format parquet, compression zstd)")
        table = path.parent.name
        rows[table] = rows.get(table, 0) + c.sql(f"select count(*) from read_parquet('{path}')").fetchall()[0][0]

    for table, (by, columns, order) in MONTHLY.items():
        src = f"read_parquet('{lake / table}/*/*.parquet', hive_partitioning = false)"
        for (month,) in c.sql(f"select distinct strftime({by}, '%Y-%m') from {src} order by 1").fetchall():
            save(f"select {columns} from {src} where strftime({by}, '%Y-%m') = '{month}' order by {order}", data / table / f"{month}.parquet")

    gauges = f"read_parquet('{lake / 'gauges.parquet'}')"
    # Provisional heights derive from RiverLevels.uk under an older share-alike licence, so they get their own file.
    own = ", ".join(f"case when not thresholds_provisional then {h} end as {h}" for h in HEIGHTS.split(", "))
    save(f"""select id as gauge_id, name, river, region, lat, lon, {own}, thresholds_provisional, steady_below_m,
             record_m, try_cast(record_date as date) as record_date from {gauges} order by id""", data / "gauges" / "gauges.parquet")
    save(f"select id as gauge_id, {HEIGHTS} from {gauges} where thresholds_provisional order by id", data / "provisional_heights" / "provisional_heights.parquet")
    return rows


def accuracy(out: Path) -> list[tuple]:
    c = duckdb.connect()
    c.execute("set memory_limit = '3GB'; set threads = 2")
    return c.sql(f"""
        select f.lead_h, 100 * avg(abs(f.p50 - o.level_m)), 100 * median(abs(f.p50 - o.level_m)), 100 * avg((o.level_m between f.p05 and f.p95)::int), count(*)
        from '{out}/data/forecast_hourly/*.parquet' f join '{out}/data/observed_hourly/*.parquet' o on o.gauge_id = f.gauge_id and o.observed_at = f.valid_at
        where f.lead_h in (3, 6, 12, 24, 48, 72) group by 1 order by 1""").fetchall()


def card(out: Path, rows: dict[str, int]) -> str:
    c = duckdb.connect()
    c.execute("set timezone = 'UTC'")
    span = lambda t, k: [f"{d.day} {d:%B %Y}" for d in c.sql(f"select min({k})::date, max({k})::date from '{out}/data/{t}/*.parquet'").fetchall()[0]]
    runs, days = (c.sql(f"select count(distinct issued) from '{out}/data/{t}/*.parquet'").fetchall()[0][0] for t in ("issue_hourly", "forecast_daily"))
    total = sum(rows.values())
    size = next(name for top, name in ((1e6, "100K<n<1M"), (1e7, "1M<n<10M"), (1e8, "10M<n<100M"), (1e9, "100M<n<1B")) if total < top)
    table = "\n".join(f"| {h} | {e:.1f} cm | {m:.1f} cm | {r:.0f}% | {n:,} |" for h, e, m, r, n in accuracy(out))
    text = (Path(__file__).parent / "dataset_card.md").read_text()
    for k, v in {"SIZE": size, "ACCURACY": table, "RUNS": runs, "DAYS": days, "HOURLY": " to ".join(span("issue_hourly", "issued")),
                 "DAILY": " to ".join(span("forecast_daily", "issued")), **{f"N_{t}": f"{n:,}" for t, n in rows.items()}}.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lake", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    rows = build(a.lake, a.out)
    (a.out / "README.md").write_text(card(a.out, rows))
    print("dataset:", ", ".join(f"{t} {n:,}" for t, n in rows.items()))


if __name__ == "__main__":
    main()
