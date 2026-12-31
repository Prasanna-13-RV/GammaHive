"""Chart data and timeframe helpers (weekly candles are built from daily ones)."""
from decimal import Decimal

from pydantic import BaseModel

from app.integrations.coindcx import CoinDCXCandle

DAY_MS = 86_400_000
WEEK_MS = 7 * DAY_MS
MONDAY_OFFSET_MS = 4 * DAY_MS  # the Unix epoch was a Thursday


def weekly_from_daily(daily: list[CoinDCXCandle]) -> list[CoinDCXCandle]:
    """Group UTC daily candles into complete Monday-aligned weeks."""
    bins: dict[int, list[CoinDCXCandle]] = {}
    for candle in sorted(daily, key=lambda c: c.time):
        start = ((candle.time - MONDAY_OFFSET_MS) // WEEK_MS) * WEEK_MS + MONDAY_OFFSET_MS
        bins.setdefault(start, []).append(candle)
    weeks = []
    for start, group in sorted(bins.items()):
        if len(group) != 7 or any(b.time - a.time != DAY_MS for a, b in zip(group, group[1:])):
            continue  # skip partial or gappy weeks
        weeks.append(CoinDCXCandle(
            open=group[0].open, high=max(c.high for c in group), low=min(c.low for c in group),
            close=group[-1].close, volume=sum((c.volume for c in group), Decimal(0)), time=start,
        ))
    # analysis needs an unbroken series: keep the most recent contiguous run of weeks
    start_idx = 0
    for i in range(len(weeks) - 1, 0, -1):
        if weeks[i].time - weeks[i - 1].time != WEEK_MS:
            start_idx = i
            break
    return weeks[start_idx:]


def recent_contiguous(candles: list[CoinDCXCandle], step_ms: int, keep: int) -> list[CoinDCXCandle]:
    """The latest unbroken run of candles (at most `keep`), so one history hole can't poison analysis."""
    bars = sorted(candles, key=lambda c: c.time)
    start = 0
    for i in range(len(bars) - 1, 0, -1):
        if bars[i].time - bars[i - 1].time != step_ms:
            start = i
            break
    return bars[start:][-keep:]


def resample(candles: list[CoinDCXCandle], step_ms: int) -> list[CoinDCXCandle]:
    """Merge finer candles into `step_ms` bars aligned to the epoch; incomplete groups are dropped."""
    base = candles[1].time - candles[0].time if len(candles) > 1 else step_ms
    per = max(step_ms // base, 1)
    groups: dict[int, list[CoinDCXCandle]] = {}
    for c in sorted(candles, key=lambda x: x.time):
        groups.setdefault(c.time - c.time % step_ms, []).append(c)
    out = []
    for start, g in sorted(groups.items()):
        if len(g) != per or any(b.time - a.time != base for a, b in zip(g, g[1:])):
            continue
        out.append(CoinDCXCandle(open=g[0].open, high=max(c.high for c in g), low=min(c.low for c in g),
                                 close=g[-1].close, volume=sum((c.volume for c in g), Decimal(0)), time=start))
    return out


class ChartPoint(BaseModel):
    t: int
    o: float
    h: float
    l: float
    c: float
    ema20: float | None = None
    sma50: float | None = None


class ChartSeries(BaseModel):
    interval: str
    points: list[ChartPoint]
    support: float | None = None
    resistance: float | None = None


def chart_series(interval: str, candles: list[CoinDCXCandle], keep: int = 90) -> ChartSeries:
    bars = sorted(candles, key=lambda c: c.time)
    closes = [float(c.close) for c in bars]
    ema: list[float | None] = [None] * len(bars)
    if len(bars) >= 20:
        cur = sum(closes[:20]) / 20
        ema[19] = cur
        for i in range(20, len(bars)):
            cur += (closes[i] - cur) * 2 / 21
            ema[i] = cur
    sma = [sum(closes[i - 49:i + 1]) / 50 if i >= 49 else None for i in range(len(bars))]
    tail = range(max(0, len(bars) - keep), len(bars))
    recent = bars[-21:-1] if len(bars) > 21 else bars
    return ChartSeries(
        interval=interval,
        points=[ChartPoint(t=bars[i].time, o=float(bars[i].open), h=float(bars[i].high), l=float(bars[i].low),
                           c=closes[i], ema20=ema[i], sma50=sma[i]) for i in tail],
        support=min((float(c.low) for c in recent), default=None),
        resistance=max((float(c.high) for c in recent), default=None),
    )
