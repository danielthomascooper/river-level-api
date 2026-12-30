import json
from datetime import datetime, timedelta, timezone

import pyarrow.parquet as pq
import pytest

pytest.importorskip("pyarrow")
from lake import build
from rla import ingest
from test_api import N, store, write_hourly  # noqa: F401

read = lambda p: pq.ParquetFile(p).read().to_pylist()


def test_an_issue_becomes_tables(store, tmp_path):  # noqa: F811
    lake = tmp_path / "lake"
    assert build.add_hourly(store, lake) == ["20261230T16"]
    f = read(lake / "forecast_hourly/date=2026-12-30/20261230T16.parquet")
    assert len(f) == N and {r["gauge_id"] for r in f} == {1}
    assert (f[0]["lead_h"], round(f[0]["p50"], 3), round(f[0]["p05"], 3), round(f[0]["p75"], 3)) == (1, 2.1, 1.9, 2.15)
    ok, held = read(lake / "issue_hourly/date=2026-12-30/20261230T16.parquet")
    assert not ok["held"] and round(ok["chance_high_24h"], 2) == 0.6 and ok["chance_very_high_24h"] is None and round(ok["highest_6h_p50"], 2) == 2.11
    assert held["held"] and held["held_reason"] == "no level reading" and held["highest_6h_p50"] is None
    assert build.add_hourly(store, lake) == []


def test_levels_gain_and_correct_but_never_lose(tmp_path):
    t = [datetime(2026, 12, 30, h, tzinfo=timezone.utc) for h in range(3)]
    build.merge_observed(tmp_path, {(1, t[0]): 1.0, (1, t[1]): 1.5})
    build.merge_observed(tmp_path, {(1, t[1]): 2.0, (1, t[2]): 2.5})
    rows = read(tmp_path / "observed_hourly/date=2026-12-30/levels.parquet")
    assert [r["level_m"] for r in rows] == [1.0, 2.0, 2.5]


def test_gaps_are_reported(store, tmp_path):  # noqa: F811
    ingest.hourly(store, write_hourly(tmp_path / "later", "2026-12-31T04:00Z"), 1)
    build.add_hourly(store, tmp_path / "lake")
    assert build.missing(tmp_path / "lake", "issue_hourly", "%Y%m%dT%H", timedelta(hours=6)) == ["20261230T22"]


def test_daily(store, tmp_path):  # noqa: F811
    (tmp_path / "issues").mkdir()
    (tmp_path / "issues/2026-12-29.json").write_text((tmp_path / "daily/forecast.json").read_text())
    assert build.add_daily(tmp_path / "issues", tmp_path / "lake") == ["2026-12-29"]
    r, = read(tmp_path / "lake/forecast_daily/date=2026-12-29/2026-12-29.parquet")
    assert r["p50"] == 2 and r["chance_very_high"] is None and str(r["day"]) == "2026-12-30"


def test_dataset_keeps_provisional_heights_apart(tmp_path):
    import pyarrow.parquet as pq
    from lake import dataset
    from warehouse import sample
    lake, out = tmp_path / "lake", tmp_path / "out"
    sample.main(lake)
    t = pq.read_table(lake / "gauges.parquet").to_pylist()
    t[0]["thresholds_provisional"] = True
    build.write(lake / "gauges.parquet", t, pq.read_schema(lake / "gauges.parquet"))
    rows = dataset.build(lake, out)
    g = pq.read_table(out / "data/gauges/gauges.parquet").to_pylist()
    assert g[0]["high_m"] is None and g[1]["high_m"] == 1.8 and rows["provisional_heights"] == 1
    assert not [c for c in pq.read_schema(next((out / "data/issue_hourly").glob("*.parquet"))).names if c.startswith("threshold")]
    assert rows["forecast_hourly"] == 32 * 12 * 72
    assert "{{" not in dataset.card(out, rows)


def test_website_record(tmp_path):
    import duckdb
    from lake import record
    db = tmp_path / "w.duckdb"
    c = duckdb.connect(str(db))
    c.execute("""
        create table fct_forecast_scored as select timestamptz '2026-01-01 04:00+00' issued, timestamptz '2026-01-01 10:00+00' valid_at, 6 lead_h, 0.02 error_m, true in_90_range, 'high' level_band;
        create table dim_gauge as select 1 gauge_id, 'Bridge' gauge_name, 'Avon' river;
        create table fct_high_crossing as select * from (values
            (1, timestamptz '2026-01-01 12:00+00', 4, 0.8, true, 5.5), (1, timestamptz '2026-01-03 12:00+00', 4, 0.1, false, null),
            (1, timestamptz '2026-01-05 12:00+00', 4, null, false, null), (1, timestamptz '2026-01-07 12:00+00', 1, 0.9, true, 3.0)
        ) t(gauge_id, crossed_at, issues_before, highest_chance, was_flagged, hours_ahead);
        create table fct_high_flag as select * from (values (0.8, true), (0.35, false)) t(highest_chance, came_true)""")
    c.close()
    d = record.record(db)
    assert d["reached"] == {"n": 3, "shown": 1, "no_chance": 1, "median_hours": 6}
    assert d["shown"] == {"likely": {"n": 1, "came_true": 1}, "possible": {"n": 1, "came_true": 0}}
    assert [(r["at"], r["hours"]) for r in d["recent"]] == [("2026-01-03T12:00Z", None), ("2026-01-01T12:00Z", 5)]
