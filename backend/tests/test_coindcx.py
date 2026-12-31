import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.routes.coindcx import get_coindcx_client
from app.core.auth import AuthenticatedUser, get_current_user
from app.integrations.coindcx import (
    CoinDCXError,
    CoinDCXPublicClient,
    CoinDCXRateLimitError,
    CoinDCXTimeoutError,
)
from app.integrations import coindcx
from app.main import app


def run_async(coroutine):
    return asyncio.run(coroutine)


def test_tickers_are_validated_and_filtered_to_requested_markets() -> None:
    async def test() -> None:
        async def respond(request: httpx.Request) -> httpx.Response:
            assert request.url.host == "api.coindcx.com"
            assert request.url.path == "/exchange/ticker"
            return httpx.Response(
                200,
                json=[
                    {"market": "BTCUSDT", "last_price": "65000.25"},
                    {"market": "ETHUSDT", "last_price": "3200.50"},
                ],
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = CoinDCXPublicClient(http)
            tickers = await client.get_tickers(["BTCUSDT"])

        assert len(tickers) == 1
        assert tickers[0].market == "BTCUSDT"
        assert str(tickers[0].last_price) == "65000.25"

    run_async(test())


def test_public_metadata_cache_coalesces_expires_and_is_isolated(monkeypatch) -> None:
    class Clock:
        now = 0.0
        @classmethod
        def monotonic(cls):
            return cls.now

    monkeypatch.setattr(coindcx, "time", Clock)

    async def test() -> None:
        calls = 0
        started, release = asyncio.Event(), asyncio.Event()

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return httpx.Response(200, json=["BTCUSDT"])

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = CoinDCXPublicClient(http)
            one = asyncio.create_task(client.get_markets())
            await started.wait()
            two = asyncio.create_task(client.get_markets())
            await asyncio.sleep(0)
            release.set()
            first, second = await asyncio.gather(one, two)
            assert calls == 1
            first.append("MODIFIED")
            assert second == ["BTCUSDT"] and await client.get_markets() == ["BTCUSDT"]
            Clock.now = 300
            assert await client.get_markets() == ["BTCUSDT"]
            assert calls == 2

    run_async(test())


def test_tickers_are_not_cached_after_concurrent_request_and_errors_are_not_cached() -> None:
    async def test() -> None:
        calls = 0
        started, release = asyncio.Event(), asyncio.Event()

        async def respond(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                started.set()
                await release.wait()
            if calls == 2:
                return httpx.Response(429)
            return httpx.Response(200, json=[{"market": "BTCUSDT", "last_price": str(calls)}])

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = CoinDCXPublicClient(http)
            one = asyncio.create_task(client.get_tickers())
            await started.wait()
            two = asyncio.create_task(client.get_tickers())
            await asyncio.sleep(0)
            release.set()
            await asyncio.gather(one, two)
            assert calls == 1
            with pytest.raises(CoinDCXRateLimitError):
                await client.get_tickers()
            assert str((await client.get_tickers())[0].last_price) == "3"

    run_async(test())


def test_spot_candles_use_documented_public_host_and_query() -> None:
    async def test() -> None:
        async def respond(request: httpx.Request) -> httpx.Response:
            assert request.url.host == "public.coindcx.com"
            assert request.url.path == "/market_data/candles/"
            assert request.url.params["pair"] == "B-BTC_USDT"
            assert request.url.params["interval"] == "1m"
            assert request.url.params["limit"] == "100"
            return httpx.Response(
                200,
                json=[
                    {
                        "open": "65000",
                        "high": "65100",
                        "low": "64900",
                        "close": "65050",
                        "volume": "1.5",
                        "time": 1700000000000,
                    }
                ],
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = CoinDCXPublicClient(http)
            candles = await client.get_spot_candles("B-BTC_USDT", "1m", 100, None, None)

        assert candles[0].close == 65050

    run_async(test())


def test_upstream_timeout_is_reported_as_gateway_timeout() -> None:
    async def test() -> None:
        async def timeout(_: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("read timed out")

        async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as http:
            client = CoinDCXPublicClient(http)
            with pytest.raises(CoinDCXTimeoutError):
                await client.get_markets()

    run_async(test())


def test_upstream_rate_limit_is_reported_without_retrying() -> None:
    async def test() -> None:
        async def respond(_: httpx.Request) -> httpx.Response:
            return httpx.Response(429, headers={"Retry-After": "3"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = CoinDCXPublicClient(http)
            with pytest.raises(CoinDCXRateLimitError) as error:
                await client.get_markets()

        assert error.value.retry_after == "3"

    run_async(test())


def test_malformed_upstream_ticker_payload_is_rejected() -> None:
    async def test() -> None:
        async def respond(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=[{"market": "BTCUSDT"}])

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            client = CoinDCXPublicClient(http)
            with pytest.raises(CoinDCXError, match="invalid spot ticker"):
                await client.get_tickers()

    run_async(test())


def test_capabilities_require_authentication_and_report_rest_coverage() -> None:
    with TestClient(app) as client:
        assert client.get("/api/v1/integrations/coindcx/capabilities").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        try:
            response = client.get("/api/v1/integrations/coindcx/capabilities")
        finally:
            app.dependency_overrides.pop(get_current_user)

    assert response.status_code == 200
    capabilities = response.json()
    assert capabilities["read_only"] is True
    assert capabilities["rest"]["spot_tickers"] is True
    assert capabilities["rest"]["futures_candles"] is True
    assert capabilities["streaming"]["spot_public_streams_documented"] is True
    assert capabilities["streaming"]["spot_current_prices_10s_implemented"] is True
    assert capabilities["streaming"]["futures_public_streams_implemented"] is False


def test_connection_endpoint_uses_public_market_list() -> None:
    class StubCoinDCXClient:
        async def get_markets(self) -> list[str]:
            return ["BTCUSDT", "ETHUSDT"]

    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        app.dependency_overrides[get_coindcx_client] = lambda: StubCoinDCXClient()
        try:
            response = client.get("/api/v1/integrations/coindcx/connection")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)

    assert response.status_code == 200
    assert response.json() == {
        "exchange": "CoinDCX",
        "status": "connected",
        "spot_markets_available": 2,
    }


def test_connection_endpoint_preserves_upstream_rate_limit_delay() -> None:
    class RateLimitedCoinDCXClient:
        async def get_markets(self) -> list[str]:
            raise CoinDCXRateLimitError("4")

    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        app.dependency_overrides[get_coindcx_client] = lambda: RateLimitedCoinDCXClient()
        try:
            response = client.get("/api/v1/integrations/coindcx/connection")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)

    assert response.status_code == 503
    assert response.headers["retry-after"] == "4"
    assert "rate-limiting" in response.json()["detail"]


def test_spot_candle_route_rejects_invalid_pair_and_interval() -> None:
    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        try:
            invalid_pair = client.get("/api/v1/integrations/coindcx/spot/not-a-pair/candles")
            invalid_interval = client.get(
                "/api/v1/integrations/coindcx/spot/B-BTC_USDT/candles?interval=invalid"
            )
        finally:
            app.dependency_overrides.pop(get_current_user)

    assert invalid_pair.status_code == 422
    assert invalid_interval.status_code == 422
