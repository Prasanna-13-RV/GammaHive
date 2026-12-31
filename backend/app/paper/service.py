import asyncio
from datetime import datetime

from app.integrations.coindcx import CoinDCXPublicClient
from app.paper import engine


async def live_prices(market: CoinDCXPublicClient, pairs: set[str]) -> dict[str, float]:
    """Latest perpetual-futures trade price for each pair."""
    if not pairs:
        return {}
    ordered = sorted(pairs)
    found = await asyncio.gather(*(market.get_futures_price(p) for p in ordered))
    return {p: float(v) for p, v in zip(ordered, found)}


async def tick(acct: engine.PaperAccount, market: CoinDCXPublicClient, now: datetime) -> tuple[dict[str, float], list[engine.PaperTrade]]:
    """Replay price action since each position was last checked. Returns live prices and the trades that closed."""
    pairs = {p.pair for p in acct.positions}
    if not pairs:
        return {}, []
    prices = await live_prices(market, pairs)
    ordered = sorted(pairs)
    candles = dict(zip(ordered, await asyncio.gather(*(market.get_candles(p, "15m", 1000) for p in ordered))))
    before = {t.id for t in acct.trades}
    now_ms = now.timestamp() * 1000
    for pos in list(acct.positions):
        bars = [(c.time, float(c.open), float(c.high), float(c.low), float(c.close))
                for c in candles.get(pos.pair, []) if c.time + engine.BAR_MS <= now_ms]
        if engine.evaluate(acct, pos, bars, now) is None and pos.pair in prices:  # then test the live price too
            live, saved = prices[pos.pair], pos.last_checked_ms
            engine.evaluate(acct, pos, [(max(saved, int(now_ms) - 1), live, live, live, live)], now)
            pos.last_checked_ms = saved  # the live probe must not advance the replay clock
    return prices, [t for t in acct.trades if t.id not in before]
