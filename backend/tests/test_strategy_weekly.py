import asyncio
from datetime import datetime, timedelta, timezone

from app.integrations.coindcx import CoinDCXCandle, CoinDCXError
from app.strategies.weekly import scan_weekly


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def bars(start: int, step: int) -> list[CoinDCXCandle]:
    return [
        CoinDCXCandle(open=p, high=p + 1, low=p - 1, close=p, volume=10,
                      time=int((NOW - timedelta(days=35 - i)).timestamp() * 1000))
        for i in range(35) for p in [start + step * i]
    ]


def test_weekly_ranking_uses_correct_periods_and_preserves_partial_failure() -> None:
    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            return bars(200, -1) if "BTC" in pair else bars(100, 1)

    result = asyncio.run(scan_weekly(Market(), NOW))
    assert result.status == "completed"
    assert [item.pair for item in result.rankings] == ["B-BTC_USDT", "B-ETH_USDT"]
    assert result.rankings[0].one_week_return == (166 / 173 - 1)
    assert result.rankings[0].four_week_return == (166 / 194 - 1)
    assert result.btc_four_week_return == result.rankings[0].four_week_return

    class Partial(Market):
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            if "BTC" in pair:
                raise CoinDCXError("market unavailable")
            return await super().get_spot_candles(pair, interval, limit, start_time, end_time)

    partial = asyncio.run(scan_weekly(Partial(), NOW))
    assert partial.status == "partial"
    assert partial.btc_four_week_return is None
    assert partial.errors == {"B-BTC_USDT": "market unavailable"}

    class Misaligned(Market):
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            result = await super().get_spot_candles(pair, interval, limit, start_time, end_time)
            return result[:-1] if "ETH" in pair else result

    misaligned = asyncio.run(scan_weekly(Misaligned(), NOW))
    assert misaligned.status == "partial"
    assert [item.pair for item in misaligned.rankings] == ["B-BTC_USDT"]
    assert "not aligned" in misaligned.errors["B-ETH_USDT"]
