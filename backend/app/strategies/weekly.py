import asyncio
from datetime import datetime, timezone
from statistics import stdev
from typing import Literal

from pydantic import BaseModel

from app.integrations.coindcx import CoinDCXError, CoinDCXPublicClient
from app.strategies.backtest import DAY_MS, closed_daily_candles

UNIVERSE = ("B-BTC_USDT", "B-ETH_USDT")


class WeeklyRank(BaseModel):
    pair: str
    one_week_return: float
    four_week_return: float
    daily_volatility: float
    observed_at: datetime


class WeeklyScan(BaseModel):
    status: Literal["completed", "partial", "failed"]
    retrieved_at: datetime
    rankings: list[WeeklyRank]
    errors: dict[str, str]
    btc_four_week_return: float | None
    limitations: list[str]


async def scan_weekly(client: CoinDCXPublicClient, now: datetime) -> WeeklyScan:
    results = await asyncio.gather(
        *(client.get_spot_candles(pair, "1d", 35, None, None) for pair in UNIVERSE),
        return_exceptions=True,
    )
    rankings: list[WeeklyRank] = []
    errors: dict[str, str] = {}
    for pair, result in zip(UNIVERSE, results):
        if isinstance(result, CoinDCXError):
            errors[pair] = str(result)
            continue
        if isinstance(result, BaseException):
            raise result
        try:
            bars = closed_daily_candles(result, now, 29)
        except ValueError as error:
            errors[pair] = str(error)
            continue
        closes = [float(bar.close) for bar in bars[-29:]]
        daily_returns = [after / before - 1 for before, after in zip(closes, closes[1:])]
        rankings.append(WeeklyRank(
            pair=pair, one_week_return=closes[-1] / closes[-8] - 1,
            four_week_return=closes[-1] / closes[0] - 1,
            daily_volatility=stdev(daily_returns),
            observed_at=datetime.fromtimestamp((bars[-1].time + DAY_MS) / 1000, tz=timezone.utc),
        ))
    if rankings:
        latest = max(item.observed_at for item in rankings)
        for item in rankings:
            if item.observed_at != latest:
                errors[item.pair] = "Latest closed daily candle is not aligned with the other markets."
        rankings = [item for item in rankings if item.observed_at == latest]
    rankings.sort(key=lambda item: (item.one_week_return, item.pair))
    btc_return = next((item.four_week_return for item in rankings if item.pair == UNIVERSE[0]), None)
    return WeeklyScan(
        status="failed" if not rankings else "partial" if errors else "completed",
        retrieved_at=now.astimezone(timezone.utc), rankings=rankings, errors=errors,
        btc_four_week_return=btc_return,
        limitations=[
            "On-demand ranking of BTC and ETH only; it is not an automated weekly job or a broad market scan.",
            "Liquidity, news, options availability and reasons for a decline are not assessed.",
            "BTC's four-week return is a narrow context measure, not a complete market-direction assessment.",
            "A recent underperformer is not assumed to recover; no trade candidate or proposal is generated.",
        ],
    )
