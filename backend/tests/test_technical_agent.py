from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.agents.technical import TechnicalDataError, analyze_candles
from app.api.routes.coindcx import get_coindcx_client
from app.core.auth import AuthenticatedUser, get_current_user
from app.integrations.coindcx import CoinDCXCandle
from app.main import app


def candles(now: datetime, *, flat: bool = False) -> list[CoinDCXCandle]:
    result = []
    for i in range(40):
        price = Decimal(100 if flat else 100 + i)
        result.append(CoinDCXCandle(
            open=price, high=price + 1, low=price - 1, close=price,
            volume=10, time=int((now - timedelta(hours=40 - i)).timestamp() * 1000),
        ))
    return result


def test_indicators_use_closed_candles_and_carry_evidence() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = candles(now)
    bars.append(CoinDCXCandle(open=999, high=1000, low=998, close=999, volume=10,
                             time=int(now.timestamp() * 1000)))
    message = analyze_candles("B-BTC_USDT", "1h", list(reversed(bars)), now)
    assert message.candle_count == 40
    assert message.payload.sma_20 == pytest.approx(129.5)
    assert message.payload.ema_20 == pytest.approx(129.5)
    assert message.payload.rsi_14 == 100
    assert message.payload.atr_14 == 2
    assert message.evidence[0].observed_at == now - timedelta(hours=1)
    assert message.evidence[0].retrieved_at == now


def test_flat_prices_have_neutral_rsi() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    result = analyze_candles("B-BTC_USDT", "1h", candles(now, flat=True), now)
    assert result.payload.rsi_14 == 50


def test_vwap_proxy_is_unavailable_without_a_complete_utc_session() -> None:
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    bars = candles(now)
    for i, bar in enumerate(bars):
        bar.time = int((now - timedelta(minutes=40 - i)).timestamp() * 1000)
    result = analyze_candles("B-BTC_USDT", "1m", bars, now)
    assert result.payload.vwap_utc_session_proxy is None


@pytest.mark.parametrize("problem", ["gap", "stale", "invalid", "insufficient"])
def test_invalid_market_data_never_produces_an_analysis(problem: str) -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = candles(now)
    if problem == "gap":
        bars.pop(10)
    elif problem == "stale":
        now += timedelta(hours=4)
    elif problem == "invalid":
        bars[-1].high = Decimal("1")
    else:
        bars = bars[-10:]
    with pytest.raises(TechnicalDataError):
        analyze_candles("B-BTC_USDT", "1h", bars, now)


def test_technical_endpoint_requires_auth_and_rejects_bad_data() -> None:
    class EmptyClient:
        async def get_spot_candles(self, *args):
            return []

    with TestClient(app) as client:
        assert client.get("/api/v1/agents/technical/B-BTC_USDT").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        app.dependency_overrides[get_coindcx_client] = lambda: EmptyClient()
        try:
            response = client.get("/api/v1/agents/technical/B-BTC_USDT")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)
    assert response.status_code == 503
    assert "35 closed candles" in response.json()["detail"]


def test_technical_endpoint_returns_timestamped_calculated_values() -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)

    class MarketClient:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            assert (pair, interval, limit, start_time, end_time) == (
                "B-BTC_USDT", "1h", 200, None, None
            )
            return candles(now)

    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        app.dependency_overrides[get_coindcx_client] = lambda: MarketClient()
        try:
            response = client.get("/api/v1/agents/technical/B-BTC_USDT")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)
    assert response.status_code == 200
    result = response.json()
    assert result["instrument"] == "B-BTC_USDT"
    assert result["payload"]["sma_20"] == pytest.approx(129.5)
    assert result["evidence"][0]["observed_at"]
