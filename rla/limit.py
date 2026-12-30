"""Per-client request limit and shared response headers, as plain ASGI."""
import ipaddress
import json
import time
from collections import OrderedDict


def client_key(address: str) -> str:
    """IPv6 clients own a whole /64, so they are counted by it."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "unknown"
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)


class Buckets:
    """Token buckets, oldest dropped first so memory is bounded."""

    def __init__(self, per_minute: int, clock=time.monotonic, max_clients: int = 20_000):
        self.size, self.clock, self.max_clients = per_minute, clock, max_clients
        self.seen: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def take(self, key: str) -> tuple[bool, int]:
        """(allowed, whole requests left)"""
        now = self.clock()
        tokens, then = self.seen.pop(key, (float(self.size), now))
        tokens = min(self.size, tokens + (now - then) * self.size / 60)
        ok = tokens >= 1
        tokens -= ok
        self.seen[key] = (tokens, now)
        while len(self.seen) > self.max_clients:
            self.seen.popitem(last=False)
        return ok, int(tokens)


class Edge:
    FREE = {"/healthz"}

    def __init__(self, app, buckets: Buckets):
        self.app, self.buckets = app, buckets

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        common = [(b"access-control-allow-origin", b"*"), (b"x-content-type-options", b"nosniff")]
        if scope["path"] not in self.FREE:
            # Only the local proxy can reach this port, and it always overwrites X-Real-IP.
            address = dict(scope["headers"]).get(b"x-real-ip", b"").decode("latin-1") or (scope["client"] or ("",))[0]
            ok, left = self.buckets.take(client_key(address))
            common += [(b"x-ratelimit-limit", str(self.buckets.size).encode()), (b"x-ratelimit-remaining", str(left).encode())]
            if not ok:
                wait = str(max(1, round(60 / self.buckets.size))).encode()
                body = json.dumps({"detail": f"Limit is {self.buckets.size} requests a minute. "
                                             "GET /v1/forecasts returns every gauge in one request."}).encode()
                await send({"type": "http.response.start", "status": 429, "headers": common + [
                    (b"retry-after", wait), (b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                    (b"content-length", str(len(body)).encode())]})
                return await send({"type": "http.response.body", "body": body})

        async def with_common(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message["headers"], *common]}
            await send(message)

        await self.app(scope, receive, with_common)
