import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents.critic import CriticMessage, critique
from app.agents.charts import ChartSeries, chart_series, recent_contiguous, weekly_from_daily
from app.agents.news import NewsClient, NewsError, NewsMessage
from app.agents.options import OptionsSpecialistMessage, assess_manual_option
from app.agents.options_desk import OptionsDeskMessage, build_options_desk, options_plan
from app.agents.quant import QuantMessage, run_tournament
from app.agents.portfolio import PortfolioActivity, PortfolioMessage, activity_message
from app.agents.regime import RegimeMessage, classify_regime
from app.agents.strategy import StrategyMessage, strategy_hypotheses
from app.agents.technical import TechnicalDataError, TechnicalMessage, analyze_candles
from app.agents.verdict import VerdictMessage, build_verdict, trade_plans
from app.integrations.coindcx import CoinDCXError, CoinDCXPublicClient
from app.integrations.coindcx_account import AccountPortfolio
from app.options.analytics import ManualOptionInput

ResearchMessage = (
    VerdictMessage | OptionsDeskMessage | QuantMessage | TechnicalMessage | RegimeMessage | NewsMessage | CriticMessage
    | StrategyMessage | PortfolioMessage | OptionsSpecialistMessage
)
ReviewedMessage = (
    TechnicalMessage | RegimeMessage | NewsMessage | StrategyMessage | PortfolioMessage
    | OptionsSpecialistMessage | VerdictMessage | OptionsDeskMessage | QuantMessage
)


Emit = Callable[[dict[str, Any]], Awaitable[None]]


class DialogueLine(BaseModel):
    from_agent: str
    to_agent: str
    text: str
    timestamp: datetime


class ResearchRun(BaseModel):
    conversation_id: UUID
    instrument: str
    timestamp: datetime
    status: Literal["completed", "partial", "failed"]
    messages: list[ResearchMessage]
    errors: dict[str, str]
    limitations: list[str]
    dialogue: list[DialogueLine] = []
    budget: float | None = None
    account: AccountPortfolio | None = None
    charts: list[ChartSeries] = []
    price_source: str = "futures"


def _fmt(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.2f}" if abs(value) >= 1 else f"{value:.6g}"


async def _candles(market, pair: str, interval: str, limit: int):
    """Perpetual-futures candles from CoinDCX; test doubles that only offer spot candles still work."""
    getter = getattr(market, "get_candles", None)
    if getter is not None:
        return await getter(pair, interval, limit)
    return await market.get_spot_candles(pair, interval, limit, None, None)


async def run_research(
    pair: str, market: CoinDCXPublicClient, news: NewsClient,
    portfolio: PortfolioActivity | None = None, manual_option: ManualOptionInput | None = None,
    budget: float | None = None,
    account_loader: Callable[[], Awaitable[AccountPortfolio]] | None = None,
    emit: Emit | None = None,
) -> ResearchRun:
    conversation_id = uuid4()
    now = datetime.now(timezone.utc)
    dialogue: list[DialogueLine] = []
    asset = pair[2:].split("_", 1)[0]

    async def status(agent: str, state: str, task: str) -> None:
        if emit:
            await emit({"type": "status", "agent": agent, "state": state, "task": task})

    async def say(sender: str, receiver: str, text: str) -> None:
        line = DialogueLine(from_agent=sender, to_agent=receiver, text=text, timestamp=datetime.now(timezone.utc))
        dialogue.append(line)
        if emit:
            await emit({"type": "message", **line.model_dump(mode="json")})

    await status("orchestrator", "working", f"Planning research on {pair[2:].replace('_', '/')}")
    await say("orchestrator", "technical", f"Pull 1h, 1d and 1w {asset} candles and read the charts.")
    await say("orchestrator", "news", f"Scan the latest crypto and Fed headlines for anything touching {asset}.")
    if account_loader:
        await say("orchestrator", "portfolio", "Check what we actually hold on CoinDCX.")
    await status("technical", "working", "Downloading 1h & 1d candles")
    await status("news", "working", "Reading Cointelegraph + Federal Reserve feeds")
    if account_loader:
        await status("portfolio", "working", "Reading CoinDCX balances")
    option_message = assess_manual_option(manual_option, now) if manual_option else None
    tasks = [
        _candles(market, pair, "1h", 200),
        _candles(market, pair, "1d", 1000),
        news.get_news(pair, now),
    ]
    if account_loader:
        tasks.append(account_loader())
    results = await asyncio.gather(*tasks, return_exceptions=True)
    messages: list[TechnicalMessage | RegimeMessage | NewsMessage] = []
    technical: list[TechnicalMessage] = []
    errors: dict[str, str] = {}
    retrieved_at = datetime.now(timezone.utc)
    daily_candles = None
    charts: list[ChartSeries] = []
    for interval, result in zip(("1h", "1d"), results[:2]):
        if isinstance(result, CoinDCXError):
            errors[f"technical_{interval}"] = str(result)
        elif isinstance(result, BaseException):
            raise result
        else:
            if interval == "1d":
                daily_candles = result
                result = recent_contiguous(result, 86_400_000, 200)
            charts.append(chart_series(interval, result))
            try:
                message = analyze_candles(pair, interval, result, retrieved_at).model_copy(
                    update={"conversation_id": conversation_id}
                )
                technical.append(message)
                messages.append(message)
            except TechnicalDataError as error:
                errors[f"technical_{interval}"] = str(error)

    weekly_message: TechnicalMessage | None = None
    if daily_candles:
        weeks = weekly_from_daily(daily_candles)
        if weeks:
            charts.append(chart_series("1w", weeks))
        try:
            weekly_message = analyze_candles(pair, "1w", weeks, retrieved_at).model_copy(
                update={"conversation_id": conversation_id})
            messages.append(weekly_message)
        except TechnicalDataError:
            weekly_message = None
    charts.sort(key=lambda x: ("1h", "1d", "1w").index(x.interval))

    if technical:
        await status("technical", "done", "Charts read")
        parts = []
        for m in sorted(technical, key=lambda m: m.interval):
            p = m.payload
            parts.append(f"{m.interval}: close {_fmt(p.last_close)}, RSI {p.rsi_14:.0f}, "
                         f"{'MACD up' if (p.macd_histogram or 0) >= 0 else 'MACD down'}, "
                         f"support {_fmt(p.support_20)} / resistance {_fmt(p.resistance_20)}")
        if weekly_message:
            wp = weekly_message.payload
            parts.append(f"1w: close {_fmt(wp.last_close)}, RSI {wp.rsi_14:.0f}, trend "
                         f"{'up' if wp.ema_20 >= (wp.sma_50 or wp.sma_20) else 'down'}")
        await say("technical", "regime", " | ".join(parts))
    else:
        await status("technical", "error", "No candle data")
        await say("technical", "orchestrator", "I couldn't get usable candles: " + "; ".join(errors.values()))

    news_result = results[2]
    news_message: NewsMessage | None = None
    if isinstance(news_result, NewsError):
        errors["news"] = str(news_result)
    elif isinstance(news_result, BaseException):
        raise news_result
    else:
        news_message = news_result.model_copy(update={"conversation_id": conversation_id})
        messages.append(news_message)
        if news_result.status != "completed":
            errors["news"] = str(news_result.payload.get("feed_errors", "Some news feeds are unavailable."))
    if news_message is not None:
        relevant = [a for a in news_message.evidence if a.relevance != "unassessed"]
        tones = [a.sentiment for a in relevant if a.sentiment is not None]
        lean = "no clear tone" if not tones else ("leaning positive" if sum(tones) > 0 else "leaning negative")
        await status("news", "done", f"{len(news_message.evidence)} headlines read")
        await say("news", "verdict", f"{len(news_message.evidence)} headlines, {len(relevant)} mention {asset}: {lean}. "
                  + (f"Top: \"{relevant[0].title}\"" if relevant else "Nothing asset-specific right now."))
    else:
        await status("news", "error", "News unavailable")
        await say("news", "orchestrator", "News feeds failed: " + errors.get("news", "unknown error"))

    account: AccountPortfolio | None = None
    if account_loader:
        account_result = results[3]
        if isinstance(account_result, AccountPortfolio):
            account = account_result
        elif isinstance(account_result, BaseException) and not isinstance(account_result, CoinDCXError):
            raise account_result
        else:
            account = AccountPortfolio(status="error", message=str(account_result))
        if account.status == "connected":
            held = sum((h.total for h in account.holdings if h.currency == asset), start=0)
            await status("portfolio", "done", "CoinDCX balances loaded")
            await say("portfolio", "verdict",
                      f"CoinDCX account: about {account.total_value_usdt} USDT total. "
                      + (f"We hold {held} {asset}." if held else f"No {asset} held right now."))
        else:
            await status("portfolio", "error", "CoinDCX not connected")
            await say("portfolio", "orchestrator", account.message or "CoinDCX account is unavailable.")

    regime_message: RegimeMessage | None = None
    await status("regime", "working", "Comparing timeframes")
    if len(technical) == 2:
        try:
            regime_message = classify_regime(technical, retrieved_at).model_copy(
                update={"conversation_id": conversation_id}
            )
            messages.append(regime_message)
        except ValueError as error:
            errors["regime"] = str(error)
    else:
        errors["regime"] = "Both technical timeframes are required."
    if regime_message:
        await status("regime", "done", "Regime classified")
        await say("regime", "verdict", f"Market regime is {regime_message.payload.regime.replace('_', ' ')} "
                  f"(1h {regime_message.payload.timeframe_directions.get('1h')}, "
                  f"1d {regime_message.payload.timeframe_directions.get('1d')}).")
    else:
        await status("regime", "error", "Needs both timeframes")

    status_value = "failed" if not messages else "partial" if errors or portfolio is not None or option_message is not None else "completed"
    reviewed: list[ReviewedMessage] = list(messages)
    verdict_message: VerdictMessage | None = None
    desk_message: OptionsDeskMessage | None = None
    if reviewed:
        await status("strategy", "working", "Matching strategy templates to the regime")
        strategy_message = strategy_hypotheses(pair, conversation_id, regime_message, retrieved_at)
        reviewed.append(strategy_message)
        await status("strategy", "done", "Templates matched")
        await say("strategy", "verdict", "Candidate templates (untested): "
                  + ", ".join(h.name for h in strategy_message.payload.hypotheses) + ".")
        if portfolio is not None:
            reviewed.append(activity_message(pair, conversation_id, portfolio))
        if option_message is not None:
            reviewed.append(option_message.model_copy(update={
                "conversation_id": conversation_id, "receiver_agent": "orchestrator",
            }))

        quant_message: QuantMessage | None = None
        if daily_candles:
            await status("quant", "working", "Stress-testing strategies on history")
            quant_message = run_tournament(pair, conversation_id, daily_candles, retrieved_at)
            reviewed.append(quant_message)
            ok = quant_message.payload.status == "ready"
            await status("quant", "done" if ok else "error", f"{quant_message.payload.tested} strategies tested" if ok else "Not enough history")
            await say("quant", "verdict", quant_message.payload.summary)
        else:
            await status("quant", "error", "No daily history")

        await status("verdict", "working", "Weighing every signal")
        verdict_message = build_verdict(pair, conversation_id, technical, regime_message, news_message, retrieved_at, weekly_message)
        if quant_message and quant_message.payload.status == "ready" and quant_message.payload.top:
            cons = quant_message.payload.consensus
            lean = max(cons, key=cons.get) if any(cons.values()) else "flat"
            act = verdict_message.payload.action
            if (act in ("buy", "strong_buy") and lean == "short") or (act in ("sell", "strong_sell") and lean == "long"):
                verdict_message.payload.caveats.append(f"The strategy tournament's best survivors lean {lean}, which disagrees with this call.")
        vp = verdict_message.payload
        held = None
        if account and account.status == "connected":
            held = sum((h.total for h in account.holdings if h.currency == asset and h.wallet == "spot"), start=0)
            if vp.action in ("buy", "strong_buy") and held:
                vp.caveats.append(f"You already hold {held} {asset}; buying adds to that exposure.")
            if budget is not None:
                spot_usdt = sum((h.available for h in account.holdings if h.currency == "USDT" and h.wallet == "spot"), start=0)
                fut_usdt = sum((h.available for h in account.holdings if h.currency == "USDT" and h.wallet == "futures"), start=0)
                if budget > max(spot_usdt, fut_usdt):
                    vp.caveats.append(f"Your budget ({budget:,.0f}) exceeds your free USDT on CoinDCX "
                                      f"(spot {spot_usdt:,.2f}, futures {fut_usdt:,.2f}); fund a wallet before acting.")
        if budget is not None:
            vp.plans = trade_plans(vp, asset, pair.rsplit("_", 1)[-1], budget, float(held) if held is not None else None)
        reviewed.append(verdict_message)
        await status("verdict", "done", f"Call: {vp.label}")
        await say("verdict", "orchestrator", f"{vp.label} (score {vp.score:+.0f}, confidence {vp.confidence:.0%}). {vp.headline}")

        if budget is not None:
            await status("options_desk", "working", f"Pricing options for a {budget:,.0f} budget")
            desk_message = build_options_desk(pair, conversation_id, verdict_message, daily_candles or [], budget, retrieved_at)
            reviewed.append(desk_message)
            if verdict_message.payload.plans:
                verdict_message.payload.plans.append(options_plan(desk_message.payload))
            await status("options_desk", "done", "Ideas ready" if desk_message.payload.status == "ready" else "Standing aside")
            await say("options_desk", "orchestrator", desk_message.payload.summary)
        else:
            await status("options_desk", "done", "No budget set")

    final_messages: list[ResearchMessage] = list(reviewed)
    if reviewed:
        await status("critic", "working", "Challenging the evidence")
        critic_message = critique(pair, conversation_id, reviewed, errors, retrieved_at)
        final_messages.append(critic_message)
        await status("critic", "done", "Review complete")
        await say("critic", "verdict", critic_message.payload.findings[2] if len(critic_message.payload.findings) > 2
                  else critic_message.payload.findings[0])
    if verdict_message:
        await say("orchestrator", "user", f"Research on {asset} is done. Final call: {verdict_message.payload.label}.")
    await status("orchestrator", "done", "Report delivered")

    return ResearchRun(
        conversation_id=conversation_id, instrument=pair, timestamp=retrieved_at,
        status=status_value,
        messages=final_messages, errors=errors,
        dialogue=dialogue, budget=budget, account=account, charts=charts,
        price_source="futures" if hasattr(market, "get_candles") else "spot",
        limitations=[
            "News coverage is limited to two feeds; headline tone is a rough keyword heuristic, not verified sentiment.",
            "Regime thresholds and the buy/sell score are unvalidated heuristics, not trade recommendations.",
            "Option premiums are model estimates; CoinDCX provides no options chain through its API.",
            "Optional reported portfolio activity and manual options inputs are unverified and do not establish risk approval.",
            "This run does not create an order or proposal.",
        ],
    )
