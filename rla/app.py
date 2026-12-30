"""River Level API: read-only forecasts for river gauges in England and Wales."""
import csv
import io
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, JSONResponse

from . import shape
from .limit import Buckets, Edge
from .store import Store

LICENCE = {
    "name": "CC BY-SA 4.0",
    "url": "https://creativecommons.org/licenses/by-sa/4.0/",
    "credit": "River Level Outlook (flood.habrt.com)",
    "notice": "A hobby project's forecasts, not a flood warning service. Official warnings: https://check-for-flooding.service.gov.uk",
}
FRESH = "public, max-age=60, s-maxage=300"
PAST = "public, max-age=86400"
STALE_HOURS = 14
Band = Literal["normal", "raised", "high", "very_high", "steady", "above_usual"]


def distance_km(lat1, lon1, lat2, lon2) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


class Catalogue:
    """The gauge list in memory, read again when the file changes."""

    def __init__(self, store: Store):
        self.store, self.mtime = store, None

    def get(self) -> "Catalogue":
        mtime = (self.store.root / "catalogue.json").stat().st_mtime_ns
        if mtime != self.mtime:
            data = self.store.catalogue()
            self.gauges = data["gauges"]
            self.by_id = {g["id"]: g for g in self.gauges}
            self.accuracy, self.issue, self.mtime = data["accuracy"], data["issue"], mtime
        return self


def create_app(root, per_minute: int = 60, per_day: int = 5000, total_per_second: int = 100, now=lambda: datetime.now(timezone.utc)) -> FastAPI:
    store = Store(root)
    catalogue = Catalogue(store)
    app = FastAPI(
        title="River Level API",
        version="1.0.0",
        description="Forecasts of river levels at gauges in England and Wales, up to three days ahead. "
                    "Heights are metres on each gauge's own scale; times are UTC. " + LICENCE["notice"],
        license_info={"name": LICENCE["name"], "url": LICENCE["url"]},
        docs_url=None,
        redoc_url=None,
    )

    def reply(body: dict, cache: str = FRESH) -> JSONResponse:
        return JSONResponse({**body, "licence": LICENCE}, headers={"cache-control": cache})

    def known(gauge_id: int) -> dict:
        g = catalogue.get().by_id.get(gauge_id)
        if g is None:
            raise HTTPException(404, "No such gauge. GET /v1/gauges lists them.")
        return g

    def pick(kind: str, issue: str | None) -> str:
        chosen = issue or store.current().get(kind)
        if chosen is None:
            raise HTTPException(503, "No forecast is loaded yet.")
        try:
            exists = store.path(kind, chosen).exists()
        except ValueError:
            example = "20261230T16" if kind == "hourly" else "2026-12-30"
            raise HTTPException(422, f"issue should look like {example}.") from None
        if not exists:
            raise HTTPException(404, "That issue is not held.")
        return chosen

    def body_of(kind: str, issue: str, gauge_id: int):
        raw = store.gauge(kind, issue, gauge_id)
        if raw is None:
            raise HTTPException(404, f"This gauge has no {kind} forecast in that issue.")
        return raw

    @app.get("/", include_in_schema=False)
    def docs():
        return FileResponse(Path(__file__).with_name("docs.html"), headers={"cache-control": "public, max-age=300"})

    @app.get("/healthz", include_in_schema=False)
    def health():
        issue = store.current().get("hourly")
        age = None
        if issue:
            issued = datetime.strptime(issue, "%Y%m%dT%H").replace(tzinfo=timezone.utc)
            age = round((now() - issued).total_seconds() / 3600, 1)
        ok = age is not None and age < STALE_HOURS
        return JSONResponse({"ok": ok, "hourly": issue, "age_hours": age}, 200 if ok else 503, {"cache-control": "no-store"})

    @app.get("/v1/status", summary="Newest issues")
    def status():
        current = store.current()
        return reply({
            "gauges": len(catalogue.get().gauges),
            "hourly": {"latest": current.get("hourly"), "held": store.issues("hourly")},
            "daily": {"latest": current.get("daily"), "held": store.issues("daily")},
        })

    @app.get("/v1/gauges", summary="Find gauges")
    def gauges(
        q: Annotated[str | None, Query(max_length=80, description="Part of the gauge or river name")] = None,
        river: Annotated[str | None, Query(max_length=80, description="River name, exact, any case. Different rivers can share a name.")] = None,
        lat: Annotated[float | None, Query(ge=49, le=61)] = None,
        lon: Annotated[float | None, Query(ge=-9, le=3)] = None,
        radius_km: Annotated[float, Query(gt=0, le=200)] = 25,
        limit: Annotated[int, Query(ge=1, le=2000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        format: Literal["json", "geojson"] = "json",
    ):
        if (lat is None) != (lon is None):
            raise HTTPException(422, "Give both lat and lon, or neither.")
        found = catalogue.get().gauges
        if river:
            found = [g for g in found if (g["river"] or "").casefold() == river.casefold()]
        if q:
            words = q.casefold().split()
            found = [g for g in found if all(w in f"{g['river'] or ''} {g['name']}".casefold() for w in words)]
        if lat is not None:
            near = [{**g, "distance_km": round(distance_km(lat, lon, g["lat"], g["lon"]), 1)} for g in found]
            found = sorted((g for g in near if g["distance_km"] <= radius_km), key=lambda g: g["distance_km"])
        page = found[offset:offset + limit]
        if format == "geojson":
            features = [{"type": "Feature", "id": g["id"], "geometry": {"type": "Point", "coordinates": [g["lon"], g["lat"]]},
                         "properties": {k: v for k, v in g.items() if k not in ("lat", "lon")}} for g in page]
            return reply({"type": "FeatureCollection", "total": len(found), "features": features})
        return reply({"total": len(found), "gauges": page})

    @app.get("/v1/gauges/{gauge_id}", summary="One gauge")
    def one_gauge(gauge_id: int):
        return reply({"gauge": known(gauge_id)})

    @app.get("/v1/gauges/{gauge_id}/forecast", summary="Hourly forecast, 72 hours ahead")
    def forecast(
        gauge_id: int,
        issue: Annotated[str | None, Query(description="A past issue, such as 20261230T16. Default: the newest.")] = None,
        format: Literal["json", "csv"] = "json",
    ):
        g = known(gauge_id)
        out = shape.hourly(body_of("hourly", pick("hourly", issue), gauge_id))
        cache = PAST if issue else FRESH
        if format == "csv":
            text = io.StringIO()
            cols = ("time", "level_m", "low_50_m", "high_50_m", "low_90_m", "high_90_m")
            w = csv.DictWriter(text, cols, lineterminator="\n")
            w.writeheader()
            w.writerows(out["forecast"])
            return Response(text.getvalue(), media_type="text/csv", headers={
                "cache-control": cache, "content-disposition": f'inline; filename="{gauge_id}.csv"'})
        return reply({"gauge": {k: g[k] for k in ("id", "name", "river")}, "thresholds_credit": g.get("thresholds_credit"), **out}, cache)

    @app.get("/v1/gauges/{gauge_id}/forecast/daily", summary="Daily highest level, three days ahead")
    def forecast_daily(
        gauge_id: int,
        issue: Annotated[str | None, Query(description="A past issue, such as 2026-12-29. Default: the newest.")] = None,
    ):
        g, chosen = known(gauge_id), pick("daily", issue)
        out = shape.daily(body_of("daily", chosen, gauge_id))
        return reply({"gauge": {k: g[k] for k in ("id", "name", "river")}, "issued": chosen, **out}, PAST if issue else FRESH)

    @app.get("/v1/forecasts", summary="Every gauge, next 24 hours")
    def forecasts(
        band: Annotated[Band | None, Query(description="Only gauges in this band now")] = None,
        issue: Annotated[str | None, Query(description="A past issue, such as 20261230T16")] = None,
    ):
        s = store.summary("hourly", pick("hourly", issue))
        rows = [r for r in s["gauges"] if band is None or r["band_now"] == band]
        return reply({"issued": s["issued"], "total": len(rows), "gauges": rows}, PAST if issue else FRESH)

    @app.get("/v1/rivers", summary="Rivers and their gauges")
    def rivers():
        by: dict[str, list[int]] = {}
        for g in catalogue.get().gauges:
            if g["river"]:
                by.setdefault(g["river"], []).append(g["id"])
        return reply({"total": len(by), "rivers": [{"river": r, "gauges": by[r]} for r in sorted(by)]})

    @app.get("/v1/accuracy", summary="How past forecasts did")
    def accuracy():
        return reply(catalogue.get().accuracy)

    app.add_middleware(Edge, minute=Buckets(per_minute), day=Buckets(per_day, 86400), everyone=Buckets(total_per_second * 5, 5))
    return app


def from_env() -> FastAPI:
    return create_app(os.environ["RLA_DATA"])
