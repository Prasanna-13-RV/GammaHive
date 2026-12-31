from datetime import datetime, timezone
from math import isfinite
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from app.integrations.coindcx import CoinDCXCandle

INTERVAL_SECONDS = {"1m": 60, "15m": 900, "1h": 3600, "1d": 86400, "1w": 604800}


class Evidence(BaseModel):
    source: str
    observed_at: datetime
    retrieved_at: datetime


class TechnicalIndicators(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    last_close: float
    sma_20: float
    ema_20: float
    sma_50: float | None = None
    ema_50: float | None = None
    rsi_14: float
    atr_14: float
    macd: float | None = None
    macd_signal: float | None = None
    macd_histogram: float | None = None
    support_20: float
    resistance_20: float
    volume_ratio_20: float | None = None
    breakout: str | None = None
    vwap_utc_session_proxy: float | None = None


class TechnicalMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: str = "technical"
    receiver_agent: str = "orchestrator"
    instrument: str
    message_type: str = "analysis"
    timestamp: datetime
    evidence: list[Evidence]
    data_source: str = "CoinDCX public spot candles"
    confidence: float | None = None
    payload: TechnicalIndicators
    status: str = "completed"
    interval: str
    candle_count: int


class TechnicalDataError(ValueError):
    pass


def _ema_series(values: list[float], period: int) -> list[float]:
    if len(values) < period:
        return []
    current = sum(values[:period]) / period
    result = [current]
    for value in values[period:]:
        current += (value - current) * 2 / (period + 1)
        result.append(current)
    return result


def analyze_candles(
    pair: str, interval: str, candles: list[CoinDCXCandle], now: datetime
) -> TechnicalMessage:
    if interval not in INTERVAL_SECONDS or now.tzinfo is None or now.utcoffset() is None:
        raise TechnicalDataError("Unsupported interval or invalid observation time.")
    seconds = INTERVAL_SECONDS[interval]
    if any(c.time <= 0 for c in candles):
        raise TechnicalDataError("Candles contain invalid timestamps.")
    bars = sorted(candles, key=lambda candle: candle.time)
    if any((b.time - a.time) != seconds * 1000 for a, b in zip(bars, bars[1:])):
        raise TechnicalDataError("Candles contain duplicate timestamps or gaps.")

    now_ms = now.timestamp() * 1000
    if any(c.time > now_ms for c in bars):
        raise TechnicalDataError("Candles contain future timestamps.")
    bars = [c for c in bars if c.time + seconds * 1000 <= now_ms]
    minimum = 22 if interval == "1w" else 35
    if len(bars) < minimum:
        raise TechnicalDataError(f"At least {minimum} closed candles are required.")
    if now_ms - (bars[-1].time + seconds * 1000) > seconds * 2000:
        raise TechnicalDataError("Latest closed candle is stale.")

    for c in bars:
        values = (c.open, c.high, c.low, c.close, c.volume)
        if (
            any(not value.is_finite() for value in values)
            or min(c.open, c.high, c.low, c.close) <= 0
            or c.volume < 0
            or c.high < max(c.open, c.close, c.low)
            or c.low > min(c.open, c.close)
            or any(not isfinite(float(value)) for value in values)
        ):
            raise TechnicalDataError("Candles contain invalid OHLCV values.")

    closes = [float(c.close) for c in bars]
    sma = sum(closes[-20:]) / 20
    ema = _ema_series(closes, 20)[-1]
    ema_50 = _ema_series(closes, 50)
    ema_12 = _ema_series(closes, 12)
    ema_26 = _ema_series(closes, 26)
    macd_values = [fast - slow for fast, slow in zip(ema_12[14:], ema_26)]
    signal_values = _ema_series(macd_values, 9)
    macd = macd_values[-1] if macd_values else None
    macd_signal = signal_values[-1] if signal_values else None
    previous = bars[-21:-1]
    support = min(float(c.low) for c in previous)
    resistance = max(float(c.high) for c in previous)
    average_volume = sum(float(c.volume) for c in previous) / 20
    volume_ratio = float(bars[-1].volume) / average_volume if average_volume else None
    breakout = "above_resistance" if closes[-1] > resistance else (
        "below_support" if closes[-1] < support else None
    )
    latest = datetime.fromtimestamp(bars[-1].time / 1000, tz=timezone.utc)
    session_start = latest.replace(hour=0, minute=0, second=0, microsecond=0)
    session_start_ms = int(session_start.timestamp() * 1000)
    session_bars = [bar for bar in bars if bar.time >= session_start_ms]
    session_volume = sum(float(bar.volume) for bar in session_bars)
    vwap_proxy = None
    if interval not in ("1d", "1w") and session_bars[0].time == session_start_ms and session_volume > 0:
        vwap_proxy = sum(
            (float(bar.high) + float(bar.low) + float(bar.close)) / 3 * float(bar.volume)
            for bar in session_bars
        ) / session_volume

    gains = [max(b - a, 0) for a, b in zip(closes, closes[1:])]
    losses = [max(a - b, 0) for a, b in zip(closes, closes[1:])]
    avg_gain, avg_loss = sum(gains[:14]) / 14, sum(losses[:14]) / 14
    true_ranges = [
        max(float(current.high - current.low), abs(float(current.high) - previous),
            abs(float(current.low) - previous))
        for current, previous in zip(bars[1:], closes)
    ]
    atr = sum(true_ranges[:14]) / 14
    for gain, loss, true_range in zip(gains[14:], losses[14:], true_ranges[14:]):
        avg_gain = (avg_gain * 13 + gain) / 14
        avg_loss = (avg_loss * 13 + loss) / 14
        atr = (atr * 13 + true_range) / 14
    rsi = 50.0 if avg_gain == avg_loss == 0 else (
        100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)
    )
    try:
        indicators = TechnicalIndicators(
            last_close=closes[-1], sma_20=sma, ema_20=ema,
            sma_50=sum(closes[-50:]) / 50 if len(closes) >= 50 else None,
            ema_50=ema_50[-1] if ema_50 else None,
            rsi_14=rsi, atr_14=atr,
            macd=macd, macd_signal=macd_signal,
            macd_histogram=macd - macd_signal if macd is not None and macd_signal is not None else None,
            support_20=support, resistance_20=resistance, volume_ratio_20=volume_ratio,
            breakout=breakout, vwap_utc_session_proxy=vwap_proxy,
        )
    except ValueError as error:
        raise TechnicalDataError("Candles produced non-finite indicators.") from error
    return TechnicalMessage(
        message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(), instrument=pair,
        timestamp=now, interval=interval, candle_count=len(bars), payload=indicators,
        evidence=[Evidence(
            source="https://public.coindcx.com/market_data/candles/",
            observed_at=datetime.fromtimestamp(bars[-1].time / 1000, tz=timezone.utc),
            retrieved_at=now,
        )],
    )
