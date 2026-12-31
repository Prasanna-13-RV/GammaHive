import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx

from app.agents.news import NewsMessage
from app.agents.options_desk import build_options_desk, realized_volatility
from app.agents.orchestrator import run_research
from app.agents.technical import analyze_candles
from app.agents.verdict import build_verdict
from app.integrations.coindcx import CoinDCXCandle
from app.integrations.coindcx_account import AccountPortfolio, CoinDCXAccountClient, load_portfolio, sign


def candles(step: timedelta, slope: float, n: int = 120) -> list[CoinDCXCandle]:
    now = datetime.now(timezone.utc)
    out = []
    for i in range(n):
        close = 1000 + slope * i + (3 if i % 2 else -3)
        out.append(CoinDCXCandle(
            open=close - 1, high=close + 4, low=close - 4, close=close, volume=10,
            time=int((now - (n - i) * step).timestamp() * 1000),
        ))
    return out


def verdict_for(slope: float):
    now = datetime.now(timezone.utc)
    ts = [analyze_candles("B-BTC_USDT", i, candles(s, slope), now)
          for i, s in (("1h", timedelta(hours=1)), ("1d", timedelta(days=1)))]
    return build_verdict("B-BTC_USDT", uuid4(), ts, None, None, now), now


def test_uptrend_is_buy_with_levels_and_downtrend_is_sell() -> None:
    up, _ = verdict_for(+6)
    assert up.payload.action in ("buy", "strong_buy")
    assert up.payload.stop < up.payload.price < up.payload.target
    down, _ = verdict_for(-6)
    assert down.payload.action in ("sell", "strong_sell")
    assert down.payload.target < down.payload.price < down.payload.stop


def test_options_desk_sizes_to_budget_and_stands_aside_on_wait() -> None:
    up, now = verdict_for(+6)
    desk = build_options_desk("B-BTC_USDT", uuid4(), up, candles(timedelta(days=1), 6), 500.0, now)
    assert desk.payload.status == "ready" and desk.payload.direction == "call"
    assert sum(i.recommended for i in desk.payload.ideas) == 1
    for idea in desk.payload.ideas:
        assert abs(idea.premium_per_unit * idea.units - 500.0) < 1e-6
        assert idea.breakeven > idea.strike
    wait, now = verdict_for(0)
    if wait.payload.action == "hold":
        assert build_options_desk("B-BTC_USDT", uuid4(), wait, [], 500.0, now).payload.status == "no_trade"


def test_realized_volatility_needs_history() -> None:
    assert realized_volatility(candles(timedelta(days=1), 1, n=5)) is None
    assert realized_volatility(candles(timedelta(days=1), 1)) > 0


def test_signature_matches_known_hmac() -> None:
    assert sign("secret", "{}") == "77325902caca812dc259733aacd046b73817372c777b8d95b402647474516e13"


def test_account_unconfigured_and_balances_are_valued() -> None:
    class Market:
        async def get_tickers(self, markets=None):
            from app.integrations.coindcx import CoinDCXTicker
            return [CoinDCXTicker(market="BTCUSDT", last_price="50000")]

    unconfigured = CoinDCXAccountClient(httpx.AsyncClient(), None, None)
    assert asyncio.run(load_portfolio(unconfigured, Market())).status == "not_configured"

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path] = dict(request.headers)
        if request.url.path.endswith("/users/balances"):
            return httpx.Response(200, json=[
                {"currency": "BTC", "balance": "0.01", "locked_balance": "0"},
                {"currency": "USDT", "balance": "100", "locked_balance": "0"},
                {"currency": "ZZZ", "balance": "5", "locked_balance": "0"},
                {"currency": "ETH", "balance": "0", "locked_balance": "0"},
            ])
        return httpx.Response(403)

    async def go() -> AccountPortfolio:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await load_portfolio(CoinDCXAccountClient(http, "key", "secret"), Market())

    result = asyncio.run(go())
    assert result.status == "connected" and str(result.total_value_usdt) == "600.00"
    assert result.unpriced_currencies == ["ZZZ"] and result.futures_error
    headers = seen["/exchange/v1/users/balances"]
    assert headers["x-auth-apikey"] == "key" and len(headers["x-auth-signature"]) == 64


def test_orchestrator_emits_status_and_dialogue_with_budget() -> None:
    class Market:
        async def get_spot_candles(self, pair, interval, limit, a, b):
            return candles(timedelta(hours=1) if interval == "1h" else timedelta(days=1), 6)

    class News:
        async def get_news(self, pair, now):
            return NewsMessage(message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(),
                               instrument=pair, timestamp=now, evidence=[], payload={})

    events = []

    async def emit(event):
        events.append(event)

    result = asyncio.run(run_research("B-BTC_USDT", Market(), News(), budget=250, emit=emit))
    senders = {m.sender_agent for m in result.messages}
    assert {"verdict", "options_desk", "critic"} <= senders
    working = {e["agent"] for e in events if e["type"] == "status" and e["state"] == "working"}
    assert {"technical", "news", "verdict", "options_desk", "critic"} <= working
    assert any(e["type"] == "message" for e in events) and result.dialogue


def test_trade_plans_cover_spot_futures_and_options() -> None:
    from app.agents.options_desk import options_plan
    from app.agents.verdict import trade_plans

    down, now = verdict_for(-6)
    plans = trade_plans(down.payload, "BTC", "USDT", 100, held=0)
    by = {p.venue: p for p in plans}
    assert by["spot"].fit == "avoid" and by["futures"].side == "Short" and by["futures"].fit == "best"
    fut = by["futures"]
    assert fut.liquidation > fut.entry and fut.profit_at_target > 0 and fut.loss_at_stop > 0
    assert trade_plans(down.payload, "BTC", "USDT", 100, held=0.5)[0].side == "Sell"
    desk = build_options_desk("B-BTC_USDT", uuid4(), down, candles(timedelta(days=1), -6), 100.0, now)
    assert options_plan(desk.payload).side == "Buy put"
    up, _ = verdict_for(6)
    assert [p.side for p in trade_plans(up.payload, "BTC", "USDT", 100, 0)] == ["Buy", "Long"]


def test_research_distinguishes_unknown_and_empty_spot_holdings() -> None:
    class Market:
        async def get_spot_candles(self, pair, interval, limit, a, b):
            return candles(timedelta(hours=1) if interval == "1h" else timedelta(days=1), -6)

    class News:
        async def get_news(self, pair, now):
            return NewsMessage(message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(),
                               instrument=pair, timestamp=now, evidence=[], payload={})

    async def connected():
        return AccountPortfolio(status="connected")

    unknown = asyncio.run(run_research("B-BTC_USDT", Market(), News(), budget=100))
    empty = asyncio.run(run_research("B-BTC_USDT", Market(), News(), budget=100, account_loader=connected))
    unknown_plan = next(m for m in unknown.messages if m.sender_agent == "verdict").payload.plans[0]
    empty_plan = next(m for m in empty.messages if m.sender_agent == "verdict").payload.plans[0]
    assert unknown_plan.side == "Check holdings"
    assert empty_plan.side == "Stand aside" and "hold no BTC" in empty_plan.summary


def test_weekly_resample_quant_and_charts() -> None:
    from app.agents.charts import chart_series, recent_contiguous, weekly_from_daily
    from app.agents.quant import run_tournament

    day = 86_400_000
    monday = (((int(datetime.now(timezone.utc).timestamp() * 1000) - 4 * day) // (7 * day)) * 7 * day) + 4 * day
    start = monday - 60 * 7 * day
    bars = [CoinDCXCandle(open=100 + i * 0.5, high=102 + i * 0.5, low=98 + i * 0.5, close=101 + i * 0.5, volume=5,
                          time=start + i * day) for i in range(60 * 7 + 3)]
    weeks = weekly_from_daily(bars)
    assert len(weeks) == 60 and weeks[0].time == start and weeks[0].high == bars[0].high.__class__(max(b.high for b in bars[:7]))
    assert all(b.time - a.time == 7 * day for a, b in zip(weeks, weeks[1:]))
    broken = bars[:100] + bars[150:]                      # a hole in the middle
    assert recent_contiguous(broken, day, 1000)[0].time == bars[150].time
    series = chart_series("1w", weeks, keep=30)
    assert len(series.points) == 30 and series.points[-1].ema20 is not None and series.support <= series.resistance
    msg = run_tournament("B-BTC_USDT", uuid4(), bars, datetime.now(timezone.utc))
    assert msg.payload.status == "ready" and msg.payload.tested == 42
    assert all(s.rating == "fails" or s.normal.max_drawdown_pct <= 100 for s in msg.payload.top)
    short = run_tournament("B-BTC_USDT", uuid4(), bars[:100], datetime.now(timezone.utc))
    assert short.payload.status == "unavailable"


def test_futures_candles_and_price_and_15m_resample() -> None:
    import httpx
    from app.agents.charts import resample
    from app.integrations.coindcx import CoinDCXPublicClient

    five = 300_000
    base = 1_800_000_000_000 - 1_800_000_000_000 % 900_000
    rows = [{"open": 1 + i, "high": 2 + i, "low": 0.5 + i, "close": 1.5 + i, "volume": 10, "time": base + i * five}
            for i in range(9)]
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen[request.url.path] = dict(request.url.params)
        if request.url.path.endswith("/candlesticks"):
            return httpx.Response(200, json={"s": "ok", "data": rows})
        return httpx.Response(200, json=[
            {"price": 59.8, "quantity": 1, "timestamp": 1000.0, "is_maker": True},
            {"price": 59.9, "quantity": 1, "timestamp": 3000.0, "is_maker": False},
            {"price": 59.7, "quantity": 1, "timestamp": 2000.0, "is_maker": False}])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = CoinDCXPublicClient(http)
            return await client.get_candles("B-SOL_USDT", "15m", 3), await client.get_futures_price("B-SOL_USDT")

    candles, price = asyncio.run(go())
    assert seen["/market_data/candlesticks"]["resolution"] == "5" and seen["/market_data/candlesticks"]["pcode"] == "f"
    assert len(candles) == 3 and candles[0].time == base and float(candles[0].high) == 4 and float(candles[0].low) == 0.5
    assert float(candles[0].open) == 1 and float(candles[0].close) == 3.5     # first open, last close of 3 bars
    assert float(price) == 59.9                                               # most recent trade, not list order
    assert len(resample(sorted(candles, key=lambda c: c.time), 900_000)) == 3


def test_news_matches_known_coins_and_ignores_word_tickers() -> None:
    from app.agents.news import NewsClient

    feed = b"""<rss><channel>%s</channel></rss>"""
    def item(title):
        return (f"<item><title>{title}</title><link>https://cointelegraph.com/{abs(hash(title))}</link>"
                f"<pubDate>{datetime.now(timezone.utc).strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item>")
    body = feed % ("".join(item(t) for t in ("Solana rallies on ETF news", "Buy a new home with crypto",
                                              "HOME token surges 30%", "SOL staking grows")) ).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body) if "cointelegraph" in request.url.host else httpx.Response(404)

    async def rel(pair):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            msg = await NewsClient(http).get_news(pair, datetime.now(timezone.utc))
        return {a.title for a in msg.evidence if a.relevance != "unassessed"}

    assert asyncio.run(rel("B-SOL_USDT")) == {"Solana rallies on ETF news", "SOL staking grows"}
    assert asyncio.run(rel("B-HOME_USDT")) == {"HOME token surges 30%"}      # not "a new home"
