"""Request limits (each client by the minute and the day, and everyone together) and shared response headers, as plain ASGI."""
import ipaddress
import json
import math
import re
import time
from collections import OrderedDict
from urllib.parse import parse_qs


def client_key(address: str) -> str:
    """IPv6 clients own a whole /64, so they are counted by it."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "unknown"
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)


class Buckets:
    """Token buckets that refill over `period` seconds, oldest dropped first so memory is bounded."""

    def __init__(self, size: int, period: float = 60, clock=time.monotonic, max_clients: int = 20_000):
        self.size, self.period, self.clock, self.max_clients = size, period, clock, max_clients
        self.seen: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def level(self, key: str) -> float:
        now = self.clock()
        tokens, then = self.seen.get(key, (float(self.size), now))
        return min(self.size, tokens + (now - then) * self.size / self.period)

    def wait(self, key: str, cost: int = 1) -> int:
        """Whole seconds until `cost` can be paid; 0 if it can be now."""
        short = cost - self.level(key)
        return max(1, math.ceil(short * self.period / self.size)) if short > 0 else 0

    def pay(self, key: str, cost: int = 1) -> int:
        """Take `cost` and return the whole tokens left."""
        left = self.level(key) - cost
        self.seen.pop(key, None)
        self.seen[key] = (left, self.clock())
        while len(self.seen) > self.max_clients:
            self.seen.popitem(last=False)
        return int(left)


class Edge:
    FREE = {"/healthz"}
    BULK = {"/v1/forecasts", "/v1/rivers"}
    BULK_COST = 5
    BIG_PAGE = 200

    def __init__(self, app, minute: Buckets, day: Buckets, everyone: Buckets):
        self.app, self.minute, self.day, self.everyone = app, minute, day, everyone

    def cost(self, scope) -> int:
        if scope["path"] in self.BULK:
            return self.BULK_COST
        if scope["path"] == "/v1/gauges":
            limits = parse_qs(scope["query_string"].decode("latin-1")).get("limit", [])
            # Anything but a plain small number counts as bulk, so odd spellings can't get a big page cheaply.
            if not all(re.fullmatch(r"[0-9]{1,3}", v) and int(v) <= self.BIG_PAGE for v in limits):
                return self.BULK_COST
        return 1

    def refuse(self, client: str, cost: int):
        """(status, seconds to wait, reason), or None. Nobody pays for a refused request."""
        if wait := self.minute.wait(client, cost):
            return 429, wait, f"The limit is {self.minute.size} requests a minute; requests for every gauge count as {self.BULK_COST}."
        if wait := self.day.wait(client, cost):
            return 429, wait, f"The limit is {self.day.size} requests a day."
        if wait := self.everyone.wait("", cost):
            return 503, wait, "The API is busy. Please try again shortly."
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        common = [(b"access-control-allow-origin", b"*"), (b"x-content-type-options", b"nosniff")]
        if scope["path"] not in self.FREE:
            # Only the local proxy can reach this port, and it always overwrites X-Real-IP.
            address = dict(scope["headers"]).get(b"x-real-ip", b"").decode("latin-1") or (scope["client"] or ("",))[0]
            client, cost = client_key(address), self.cost(scope)
            common.append((b"x-ratelimit-limit", str(self.minute.size).encode()))
            if refused := self.refuse(client, cost):
                status, wait, reason = refused
                body = json.dumps({"detail": reason}).encode()
                left = int(self.minute.level(client))
                await send({"type": "http.response.start", "status": status, "headers": common + [
                    (b"x-ratelimit-remaining", str(left).encode()), (b"retry-after", str(wait).encode()),
                    (b"content-type", b"application/json"), (b"cache-control", b"no-store"),
                    (b"content-length", str(len(body)).encode())]})
                return await send({"type": "http.response.body", "body": body})
            left = self.minute.pay(client, cost)
            self.day.pay(client, cost)
            self.everyone.pay("", cost)
            common.append((b"x-ratelimit-remaining", str(left).encode()))

        async def with_common(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message["headers"], *common]}
            await send(message)

        await self.app(scope, receive, with_common)
