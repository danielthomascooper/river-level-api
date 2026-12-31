import json

import pytest
from starlette.testclient import TestClient

from rla import ingest, shape
from rla.app import create_app
from rla.limit import Buckets, client_key
from rla.shape import parse_time
from rla.store import Store

N = 72


def gauge_file(i, issue, held=False):
    d = {"id": i, "issue": issue, "made": issue, "held": int(held), "why": "no level reading" if held else None, "thr": [1000, 2000, 3000],
         "now": None if held else 2000, "obs": {"t0": "2026-12-30T15:00Z", "l": [1990, None]}}
    if not held:
        d |= {"fc": {"t0": "2026-12-30T17:00Z", **{k: [v] * N for k, v in dict(m=2100, lo50=2050, hi50=2150, lo90=1900, hi90=2300).items()}},
              "p": {w: [0.9, 0.6, None] for w in ("6", "12", "24")}, "wmax": {w: [2000, 2110, 2400] for w in ("6", "12", "24")}}
    return d


def write_hourly(d, issue="2026-12-30T16:00Z", ids=(1, 2), held=(2,)):
    (d / "g").mkdir(parents=True)
    (d / "latest.json").write_text(json.dumps({"issue": issue, "made": issue, "model": "m"}))
    for i in ids:
        (d / "g" / f"{i}.json").write_text(json.dumps(gauge_file(i, issue, i in held)))
    return d


def write_daily(d):
    d.mkdir()
    station = lambda i, name, river, lat: {
        "id": i, "name": name, "river": river, "region": "South", "lat": lat, "lon": -1.0, "thresholds_m": {"q90": 1, "q95": 2, "q99": 3},
        "record_m": 4, "record_date": "2000-01-01", "ea_live_url": None}
    lead = {"lead": 1, "date": "2026-12-30", "p": {"q90": .5, "q95": .2, "q99": .1}, "usable": {"q90": True, "q95": True, "q99": False},
            "quantiles_m": {"q05": 1, "q50": 2, "q95": 3}}
    (d / "stations.json").write_text(json.dumps({"issue": "2026-12-29", "stations": [
        station(1, "Reading", "Thames", 51.4), station(2, "Bath", "Avon", 52.4)]}))
    (d / "forecast.json").write_text(json.dumps({"issue": "2026-12-29", "engine": "lstm", "stations": {"1": {"level_now_m": 2, "leads": [lead]}}}))
    for n in ("skill", "skill_new"):
        (d / f"{n}.json").write_text("{}")
    return d


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "data")
    ingest.daily(s, write_daily(tmp_path / "daily"), 1)
    ingest.hourly(s, write_hourly(tmp_path / "h"), 1)
    return s


def client(store, **kw):
    return TestClient(create_app(store.root, now=lambda: parse_time("2026-12-30T18:00Z"), **kw))


def test_forecast(store):
    d = client(store).get("/v1/gauges/1/forecast").json()
    assert d["issued"] == "2026-12-30T16:00Z" and d["band_now"] == "high"
    assert d["forecast"][0] == {"time": "2026-12-30T17:00Z", "level_m": 2.1, "low_50_m": 2.05, "high_50_m": 2.15, "low_90_m": 1.9, "high_90_m": 2.3}
    assert len(d["forecast"]) == N and d["forecast"][-1]["time"] == "2027-01-02T16:00Z"
    assert d["observed"][1] == {"time": "2026-12-30T16:00Z", "level_m": None}
    assert d["chance_of_reaching"]["next_24h"] == {"raised": 0.9, "high": 0.6, "very_high": None}
    assert d["highest"]["next_6h"] == {"level_m": 2.11, "low_90_m": 2.0, "high_90_m": 2.4}
    assert d["licence"]["name"] == "CC BY-SA 4.0"


def test_held_gauge_has_a_reason_and_no_forecast(store):
    d = client(store).get("/v1/gauges/2/forecast").json()
    assert (d["status"], d["held_reason"], d["forecast"], d["highest"]) == ("held", "no level reading", [], None)


def test_csv(store):
    lines = client(store).get("/v1/gauges/1/forecast?format=csv").text.splitlines()
    assert lines[0].startswith("time,level_m") and len(lines) == N + 1


def test_daily_hides_unusable_chances(store):
    c = client(store)
    d = c.get("/v1/gauges/1/forecast/daily").json()
    assert d["days"][0]["highest_m"]["p50"] == 2 and d["days"][0]["chance_of_reaching"]["very_high"] is None
    assert c.get("/v1/gauges/2/forecast/daily").status_code == 404


@pytest.mark.parametrize("query,ids", [
    ("", [1, 2]), ("q=thames+read", [1]), ("river=AVON", [2]), ("lat=52.4&lon=-1", [2]), ("lat=52.3&lon=-1&radius_km=200", [2, 1]),
    ("limit=1&offset=1", [2]), ("q=nowhere", []),
])
def test_search(store, query, ids):
    assert [g["id"] for g in client(store).get(f"/v1/gauges?{query}").json()["gauges"]] == ids


def test_geojson(store):
    f = client(store).get("/v1/gauges?format=geojson").json()["features"][0]
    assert f["geometry"]["coordinates"] == [-1.0, 51.4] and "lat" not in f["properties"]


@pytest.mark.parametrize("path,code", [
    ("/v1/gauges/9", 404), ("/v1/gauges/x", 422), ("/v1/gauges?lat=52", 422), ("/v1/gauges?limit=99999", 422), ("/nope", 404),
    ("/v1/gauges/1/forecast?issue=20200101T00", 404), ("/v1/gauges/1/forecast?issue=../../etc/passwd", 422),
    ("/v1/gauges/1/forecast?issue=20261230T16%0A", 422), ("/v1/gauges/99999999999999999999999/forecast", 404),
])
def test_bad_requests(store, path, code):
    r = client(store).get(path)
    assert r.status_code == code and r.headers["access-control-allow-origin"] == "*"


def test_past_issue_stays_after_a_new_one(store, tmp_path):
    ingest.hourly(store, write_hourly(tmp_path / "h2", "2026-12-30T22:00Z"), 1)
    c = client(store)
    assert c.get("/v1/gauges/1/forecast").json()["issued"] == "2026-12-30T22:00Z"
    assert c.get("/v1/gauges/1/forecast?issue=20261230T16").json()["issued"] == "2026-12-30T16:00Z"
    assert c.get("/v1/status").json()["hourly"] == {"latest": "20261230T22", "held": ["20261230T22", "20261230T16"]}
    assert c.get("/v1/forecasts").json()["issued"] == "2026-12-30T22:00Z"


def test_loading_history_moves_nothing(store, tmp_path):
    site = (store.root / "site/current").resolve()
    ingest.hourly(store, write_hourly(tmp_path / "old", "2026-12-29T16:00Z"), 1, history_only=True)
    assert store.current()["hourly"] == "20261230T16" and (store.root / "site/current").resolve() == site


def test_bad_loads_leave_the_store_alone(store, tmp_path):
    with pytest.raises(SystemExit):
        ingest.hourly(store, write_hourly(tmp_path / "few", "2026-12-30T22:00Z"), 1000)
    mixed = write_hourly(tmp_path / "mixed", "2026-12-30T22:00Z")
    (mixed / "g/1.json").write_text(json.dumps(gauge_file(1, "2026-12-30T16:00Z")))
    with pytest.raises(SystemExit):
        ingest.hourly(store, mixed, 1)
    assert store.current()["hourly"] == "20261230T16"
    assert json.loads((store.root / "site/current/v1/hourly/latest.json").read_text())["issue"] == "2026-12-30T16:00Z"


def test_site_files_are_served_unchanged_and_swept(store, tmp_path):
    src = write_hourly(tmp_path / "h2", "2026-12-30T22:00Z")
    for _ in range(3):
        ingest.hourly(store, src, 1)
    assert (store.root / "site/current/v1/hourly/g/1.json").read_bytes() == (src / "g/1.json").read_bytes()
    assert len([d for d in (store.root / "site").iterdir() if not d.is_symlink()]) == 2


def test_prune(store, tmp_path):
    ingest.hourly(store, write_hourly(tmp_path / "h2", "2026-12-30T22:00Z"), 1)
    assert store.prune("hourly", 1) == 1 and store.issues("hourly") == ["20261230T22"]


def test_rate_limit(store):
    c = client(store, per_minute=2)
    ask = lambda ip: c.get("/v1/status", headers={"x-real-ip": ip})
    assert [ask("1.1.1.1").status_code for _ in range(3)] == [200, 200, 429]
    r = ask("1.1.1.1")
    assert r.headers["retry-after"] == "30" and r.headers["access-control-allow-origin"] == "*"
    assert ask("2.2.2.2").status_code == 200 and c.get("/healthz").status_code == 200


def codes(c, path, n, ip="1.1.1.1"):
    return [c.get(path, headers={"x-real-ip": ip}).status_code for _ in range(n)]


@pytest.mark.parametrize("path", ["/v1/forecasts", "/v1/rivers", "/v1/gauges?limit=2000", "/v1/gauges?limit=%2B2000", "/v1/gauges?limit=0000000002000", "/v1/gauges?limit=1&limit=2000"])
def test_bulk_requests_cost_more(store, path):
    assert codes(client(store, per_minute=12), path, 3) == [200, 200, 429]


def test_day_limit(store):
    c = client(store, per_day=3)
    assert codes(c, "/v1/status", 4) == [200, 200, 200, 429]
    assert "a day" in c.get("/v1/status", headers={"x-real-ip": "1.1.1.1"}).json()["detail"]


def test_total_limit_spares_health_and_is_not_spent_by_refused_clients(store):
    c = client(store, per_minute=1, total_per_second=1)
    assert codes(c, "/v1/status", 20) == [200] + [429] * 19
    assert [codes(c, "/v1/status", 1, f"2.2.2.{i}")[0] for i in range(5)] == [200] * 4 + [503]
    assert c.get("/healthz").status_code == 200


def test_buckets_refill_and_stay_bounded():
    t = [0.0]
    b = Buckets(60, clock=lambda: t[0], max_clients=3)
    b.pay("a", 60)
    assert b.wait("a") == 1 and b.wait("a", 5) == 5
    t[0] = 1.0
    assert b.wait("a") == 0
    for k in "bcdef":
        b.pay(k)
    assert len(b.seen) == 3


def test_ipv6_counts_by_network():
    assert client_key("2001:db8::1") == client_key("2001:db8::ffff") != client_key("2001:db8:0:1::1")
    assert client_key("junk") == "unknown"


def test_health_goes_bad_when_old(store):
    app = create_app(store.root, now=lambda: parse_time("2026-12-31T16:00Z"))
    assert TestClient(app).get("/healthz").status_code == 503


def test_docs_page_covers_every_endpoint(store):
    c = client(store)
    page = c.get("/").text
    for path in c.get("/openapi.json").json()["paths"]:
        assert path.replace("{gauge_id}", "{id}") in page, path


def test_steady_gauges_have_their_own_bands():
    i, top = next(iter(shape.STEADY.items()))
    mm = round(top * 1000)
    assert [shape.band_of(i, v, [1, 2, 3]) for v in (mm - 1, mm)] == ["steady", "above_usual"]
    assert shape.band_of(1, 2, [1, 2, 3]) == "high"


def test_provisional_heights_carry_their_credit(store):
    s = {"id": 3, "name": "a", "region": "b", "lat": 1, "lon": 1, "thresholds_m": {"q90": 1, "q95": 2, "q99": 3}, "record_m": 1, "record_date": None}
    assert "RiverLevels.uk" in shape.gauge({**s, "provisional": True})["thresholds_credit"]["text"]
    assert shape.gauge(s)["thresholds_credit"] is None
    assert "riverlevels.uk" in client(store).get("/").text


def test_extra_site_files_outlive_a_release(tmp_path):
    s, src = Store(tmp_path / "data"), tmp_path / "hourly"
    src.mkdir()
    (src / "latest.json").write_text("{}")
    (s.root / "extra").mkdir(parents=True)
    (s.root / "extra/record.json").write_text("[1]")
    for release in ("20260101T04", "20260101T10"):
        s.write_site(release, src)
        assert (s.root / "site/current/v1/record.json").read_text() == "[1]"
        assert (s.root / "site/current/v1/hourly/latest.json").exists()
