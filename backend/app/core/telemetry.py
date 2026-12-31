"""Live, in-memory telemetry: requests the API receives, requests it sends out, and AI calls with tokens and cost.

Nothing here is persisted (restart = reset) and nothing sensitive is kept: query strings, headers and bodies are
never recorded, only method, host, path, status and timing. Persisted per-run AI usage lives in trading_sessions.
"""
import re
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock

import httpx

_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|\b\d{4,}\b")
_NAMES = {"api.coindcx.com": "CoinDCX API", "public.coindcx.com": "CoinDCX market data", "localhost:11434": "Ollama (local AI)",
          "127.0.0.1:11434": "Ollama (local AI)", "news.google.com": "Google News", "www.coindesk.com": "CoinDesk",
          "cointelegraph.com": "Cointelegraph", "api.alternative.me": "Fear & Greed index"}
RECENT = 60
SKIP_INBOUND = ("/api/v1/telemetry", "/health", "/api/v1/health")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(path: str) -> str:
    return _ID.sub(":id", path.split("?", 1)[0])[:120]


def destination(host: str) -> str:
    return _NAMES.get(host, host)


@dataclass
class Telemetry:
    started_at: str = field(default_factory=_now)
    _lock: Lock = field(default_factory=Lock, repr=False)
    inbound: deque = field(default_factory=lambda: deque(maxlen=RECENT))
    outbound: deque = field(default_factory=lambda: deque(maxlen=RECENT))
    ai: deque = field(default_factory=lambda: deque(maxlen=RECENT))
    _stamps: dict = field(default_factory=lambda: {"inbound": deque(maxlen=5000), "outbound": deque(maxlen=5000), "ai": deque(maxlen=2000)})
    totals: dict = field(default_factory=lambda: {"inbound": 0, "inbound_errors": 0, "outbound": 0, "outbound_errors": 0,
                                                  "ai_calls": 0, "ai_errors": 0, "input_tokens": 0, "output_tokens": 0,
                                                  "cost_usd": 0.0, "premium_requests": 0.0})
    by_route: Counter = field(default_factory=Counter)
    by_destination: Counter = field(default_factory=Counter)
    by_model: dict = field(default_factory=dict)

    def record_inbound(self, method: str, path: str, status: int, ms: float, client: str = "") -> None:
        route = _clean(path)
        with self._lock:
            self.totals["inbound"] += 1
            self.totals["inbound_errors"] += status >= 500
            self.by_route[f"{method} {route}"] += 1
            self._stamps["inbound"].append(time.monotonic())
            self.inbound.appendleft({"at": _now(), "method": method, "path": route, "status": status, "ms": round(ms, 1),
                                     "from": client or "browser / Next.js"})

    def record_outbound(self, method: str, host: str, path: str, status: int | None, ms: float, error: str | None = None) -> None:
        dest = destination(host)
        with self._lock:
            self.totals["outbound"] += 1
            self.totals["outbound_errors"] += error is not None or (status or 0) >= 500
            self.by_destination[dest] += 1
            self._stamps["outbound"].append(time.monotonic())
            self.outbound.appendleft({"at": _now(), "method": method, "to": dest, "host": host, "path": _clean(path),
                                      "status": status, "ms": round(ms, 1), "error": error})

    def record_ai(self, provider: str, model: str, ms: float, input_tokens: int = 0, output_tokens: int = 0,
                  cost_usd: float = 0.0, premium_requests: float = 0.0, error: str | None = None) -> None:
        key = f"{provider}:{model}"
        with self._lock:
            t = self.totals
            t["ai_calls"] += 1
            t["ai_errors"] += error is not None
            t["input_tokens"] += input_tokens
            t["output_tokens"] += output_tokens
            t["cost_usd"] = round(t["cost_usd"] + cost_usd, 6)
            t["premium_requests"] = round(t["premium_requests"] + premium_requests, 3)
            m = self.by_model.setdefault(key, {"provider": provider, "model": model, "calls": 0, "input_tokens": 0,
                                               "output_tokens": 0, "cost_usd": 0.0})
            m["calls"] += 1
            m["input_tokens"] += input_tokens
            m["output_tokens"] += output_tokens
            m["cost_usd"] = round(m["cost_usd"] + cost_usd, 6)
            self._stamps["ai"].append(time.monotonic())
            self.ai.appendleft({"at": _now(), "provider": provider, "model": model, "ms": round(ms, 1), "input_tokens": input_tokens,
                                "output_tokens": output_tokens, "cost_usd": round(cost_usd, 6), "error": error})

    def snapshot(self) -> dict:
        now = time.monotonic()
        with self._lock:
            per_min = {k: sum(1 for s in v if now - s <= 60) for k, v in self._stamps.items()}
            return {"started_at": self.started_at, "now": _now(), "totals": dict(self.totals), "last_minute": per_min,
                    "by_route": [{"route": r, "count": c} for r, c in self.by_route.most_common(12)],
                    "by_destination": [{"to": d, "count": c} for d, c in self.by_destination.most_common(12)],
                    "by_model": sorted(self.by_model.values(), key=lambda m: -m["calls"]),
                    "inbound": list(self.inbound)[:40], "outbound": list(self.outbound)[:40], "ai": list(self.ai)[:30]}


TELEMETRY = Telemetry()


class TelemetryTransport(httpx.AsyncBaseTransport):
    """Wraps a real transport and records every outbound request (including failures)."""

    def __init__(self, inner: httpx.AsyncBaseTransport, sink: Telemetry = TELEMETRY) -> None:
        self.inner, self.sink = inner, sink

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        start = time.perf_counter()
        host = request.url.host + (f":{request.url.port}" if request.url.port else "")
        try:
            response = await self.inner.handle_async_request(request)
        except Exception as error:
            self.sink.record_outbound(request.method, host, request.url.path, None, (time.perf_counter() - start) * 1000, type(error).__name__)
            raise
        self.sink.record_outbound(request.method, host, request.url.path, response.status_code, (time.perf_counter() - start) * 1000)
        return response

    async def aclose(self) -> None:
        await self.inner.aclose()


class InboundMiddleware:
    """Pure ASGI middleware (safe with streaming responses) that records each HTTP request the API receives."""

    def __init__(self, app, sink: Telemetry = TELEMETRY) -> None:
        self.app, self.sink = app, sink

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(SKIP_INBOUND) or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        start, status = time.perf_counter(), {"code": 500}

        async def _send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, _send)
        finally:
            agent = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"user-agent"), "")
            source = "Next.js server" if "node" in agent.lower() or "undici" in agent.lower() else ("browser" if "mozilla" in agent.lower() else "client")
            self.sink.record_inbound(scope["method"], scope["path"], status["code"], (time.perf_counter() - start) * 1000, source)
