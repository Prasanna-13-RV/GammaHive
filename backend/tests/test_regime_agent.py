from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.agents.regime import classify_regime
from app.agents.technical import analyze_candles
from app.integrations.coindcx import CoinDCXCandle


def analysis(interval: str, *, rising: bool = True):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    step = timedelta(hours=1) if interval == "1h" else timedelta(days=1)
    bars = []
    for i in range(80):
        price = Decimal(1000 + (i if rising else -i) * 2)
        bars.append(CoinDCXCandle(
            open=price, high=price + 2, low=price - 2, close=price,
            volume=10, time=int((now - (80 - i) * step).timestamp() * 1000),
        ))
    return analyze_candles("B-BTC_USDT", interval, bars, now)


def test_technical_agent_calculates_macd_and_resistance() -> None:
    result = analysis("1h").payload
    assert result.macd == pytest.approx(14)
    assert result.macd_signal == pytest.approx(14)
    assert result.macd_histogram == pytest.approx(0, abs=1e-10)
    assert result.volume_ratio_20 == pytest.approx(1)
    assert result.sma_50 == pytest.approx(1109)
    assert result.resistance_20 == pytest.approx(1158)
    assert result.vwap_utc_session_proxy == pytest.approx(1135)
    assert analysis("1d").payload.vwap_utc_session_proxy is None


def test_regime_preserves_timeframe_disagreement() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    result = classify_regime([analysis("1h"), analysis("1d", rising=False)], now)
    assert result.payload.regime == "unstable"
    assert result.payload.timeframe_directions == {"1h": "bullish", "1d": "bearish"}
    assert len(result.evidence) == 2
    assert result.confidence is None


def test_regime_requires_distinct_timeframes() -> None:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    one = analysis("1h")
    with pytest.raises(ValueError, match="distinct"):
        classify_regime([one, one], now)
