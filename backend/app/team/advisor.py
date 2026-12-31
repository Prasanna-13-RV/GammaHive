"""Account advisor: reads your linked CoinDCX account and says what looks wrong and what could be done.

Facts and numbers come from code (trend, liquidation distance, stops, signals). An AI, when available, only
explains in plain language, orders the suggestions and may add advice-only notes; it cannot change a price,
a stop or a size, so it cannot invent an order. Every action that would touch your account becomes a ticket
you approve on the Trade desk.
"""
import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.ai.claude_cli import extract_json
from app.ai.providers import ProviderError
from app.integrations.coindcx import CoinDCXError
from app.integrations.coindcx_account import load_portfolio
from app.team import agent_files as af
from app.team.session import Deps, Short, _cut, _research, scout
from app.trading import live

logger = logging.getLogger(__name__)
STABLE = {"USDT", "USDC", "BUSD", "INR"}
Action = Literal["hold", "close", "set_stop", "trail_stop", "hedge", "reduce", "rotate", "open_idea", "info"]
_cache: dict[UUID, tuple[float, UUID | None, "AdvisorReport"]] = {}


class Flag(BaseModel):
    severity: Literal["high", "medium", "info"]
    text: str


class PositionAudit(BaseModel):
    id: str
    pair: str
    margin_currency: str
    side: Literal["long", "short"]
    size: float
    leverage: float | None
    entry: float
    price: float | None
    liquidation: float | None
    liq_distance_pct: float | None
    stop: float | None
    target: float | None
    margin_type: str | None
    pnl_gross: float | None
    pnl_pct_of_margin: float | None
    verdict: Literal["keep", "review", "wrong"]
    flags: list[Flag]
    call: str | None = None
    trend: dict[str, str] = {}


class HoldingAudit(BaseModel):
    currency: str
    wallet: str
    value_usdt: float
    share_pct: float
    call: str | None = None
    comment: str


class Suggestion(BaseModel):
    id: str
    priority: Literal[1, 2, 3]
    action: Action
    title: str
    reason: str
    pair: str | None = None
    to_pair: str | None = None
    side: Literal["long", "short"] | None = None
    position_id: str | None = None
    new_stop: float | None = None
    new_target: float | None = None
    stop: float | None = None
    target: float | None = None
    source: Literal["rules", "ai"] = "rules"


class AdvisorReport(BaseModel):
    generated_at: datetime
    status: Literal["connected", "not_configured", "error"]
    message: str | None = None
    total_usdt: float | None = None
    positions: list[PositionAudit] = []
    holdings: list[HoldingAudit] = []
    suggestions: list[Suggestion] = []
    summary: str = ""
    ai: dict[str, Any] = {}


def _sym(pair: str) -> str:
    return pair[2:].split("_", 1)[0]


def _fx(v: float | None) -> str:
    return "n/a" if v is None else f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}" if abs(v) >= 1 else f"{v:.5g}"


def audit_position(p: dict, pkg: dict | None, price: float | None, wallet_total: float) -> PositionAudit:
    long = p["size"] > 0
    sign = 1 if long else -1
    flags: list[Flag] = []
    score = 0

    def flag(sev: str, text: str, points: int) -> None:
        nonlocal score
        flags.append(Flag(severity=sev, text=text))
        score += points

    liq_dist = abs(price - p["liquidation_price"]) / price * 100 if price and p["liquidation_price"] else None
    if liq_dist is not None and liq_dist < 5:
        flag("high", f"Only {liq_dist:.1f}% from liquidation: a small move against you loses the whole margin.", 3)
    elif liq_dist is not None and liq_dist < 10:
        flag("medium", f"{liq_dist:.1f}% from liquidation, which is close.", 1)
    if not p["stop_loss_trigger"]:
        flag("high", "No stop-loss is set, so a sudden move can take the whole margin.", 2)
    lev = p["leverage"] or 1
    if lev >= 10:
        flag("high", f"{lev:g}x leverage is extreme: a {100 / lev:.0f}% move against you wipes out the margin.", 3)
    elif lev >= 5:
        flag("medium", f"{lev:g}x leverage magnifies losses and fees.", 1)
    trend: dict[str, str] = {}
    call = None
    if pkg:
        tf = pkg.get("timeframes", {})
        trend = {k: v.get("trend", "?") for k, v in tf.items() if isinstance(v, dict)}
        call = (pkg.get("quick_signal") or {}).get("call")
        opposing = "down" if long else "up"
        if trend.get("1d") == opposing and trend.get("1w") == opposing:
            flag("high", f"This {'long' if long else 'short'} fights both the daily and weekly trend (both {opposing}).", 3)
        elif trend.get("1d") == opposing:
            flag("medium", f"The daily trend is {opposing}, against your {'long' if long else 'short'}.", 1)
        qs = pkg.get("quick_signal") or {}
        if (long and qs.get("call", "").endswith("SELL") and qs.get("score", 0) <= -25) or (not long and qs.get("call", "").endswith("BUY") and qs.get("score", 0) >= 25):
            flag("medium", f"The team's current call on this coin is {qs.get('call')}, the opposite of your position.", 1)
    pnl = (price - p["avg_price"]) * p["size"] if price else None
    pct = pnl / p["locked_margin"] * 100 if pnl is not None and p["locked_margin"] else None
    if pct is not None and pct <= -50:
        flag("high", f"Down {abs(pct):.0f}% of the margin already.", 2)
    elif pct is not None and pct <= -25:
        flag("medium", f"Down {abs(pct):.0f}% of the margin.", 1)
    if pct is not None and pct >= 20 and not p["stop_loss_trigger"]:
        flag("info", f"Up {pct:.0f}% of the margin with nothing protecting the profit.", 0)
    if wallet_total > 0 and (p["locked_margin"] or 0) / wallet_total > 0.5:
        flag("medium", "More than half of your futures balance is tied up in this one position.", 1)
    if p["margin_type"] and "cross" in str(p["margin_type"]).lower():
        flag("medium", "Cross margin: the whole futures wallet backs this position.", 1)
    verdict = "wrong" if score >= 3 else "review" if score >= 1 else "keep"
    return PositionAudit(
        id=p["id"], pair=p["pair"], margin_currency=p["margin_currency"], side="long" if long else "short", size=abs(p["size"]),
        leverage=p["leverage"], entry=p["avg_price"], price=price, liquidation=p["liquidation_price"], liq_distance_pct=liq_dist,
        stop=p["stop_loss_trigger"], target=p["take_profit_trigger"], margin_type=p["margin_type"], pnl_gross=pnl, pnl_pct_of_margin=pct,
        verdict=verdict, flags=flags, call=call, trend=trend)


def rule_suggestions(audits: list[PositionAudit], positions: dict[str, dict], holdings: list[HoldingAudit], packages: dict[str, dict],
                     ideas: list[dict], trail_pct: float, min_idea_score: float) -> list[Suggestion]:
    out: list[Suggestion] = []
    n = 0

    def add(**kw: Any) -> Suggestion:
        nonlocal n
        n += 1
        s = Suggestion(id=f"s{n}", **kw)
        out.append(s)
        return s

    best = next(iter(sorted(ideas, key=lambda i: -abs(i["score"]))), None)
    for a in audits:
        long = a.side == "long"
        pkg = packages.get(a.pair, {})
        atr = (pkg.get("timeframes", {}).get("1h", {}) or {}).get("atr_pct", 1.0)
        if a.verdict == "wrong":
            reasons = " ".join(f.text for f in a.flags if f.severity != "info")
            if best and best["pair"] != a.pair:
                add(priority=1, action="rotate", pair=a.pair, to_pair=best["pair"], side=best["side"], position_id=a.id, stop=best["stop"], target=best["target"],
                    title=f"Close {_sym(a.pair)} {a.side} and consider {_sym(best['pair'])} {best['side']}",
                    reason=f"{reasons} The team's strongest current idea is {_sym(best['pair'])} {best['side']} ({best['call']}).")
            else:
                add(priority=1, action="close", pair=a.pair, position_id=a.id, title=f"Close your {_sym(a.pair)} {a.side}",
                    reason=f"This position looks wrong: {reasons}")
            continue
        if a.price and not a.stop:
            stop_pct = max(1.5, 2 * atr)
            sign = -1 if long else 1
            new_stop = a.price * (1 + sign * stop_pct / 100)
            new_target = a.target or a.price * (1 - sign * 2 * stop_pct / 100)
            add(priority=1, action="set_stop", pair=a.pair, position_id=a.id, new_stop=new_stop, new_target=new_target,
                title=f"Protect your {_sym(a.pair)} {a.side} with a stop-loss",
                reason=f"It has no stop-loss. A stop about {stop_pct:.1f}% away (twice the recent hourly range) caps the damage at roughly {stop_pct * (a.leverage or 1):.0f}% of the margin.")
            continue
        if a.price and a.pnl_pct_of_margin is not None and a.pnl_pct_of_margin >= 15:
            cand = a.price * (1 - trail_pct / 100) if long else a.price * (1 + trail_pct / 100)
            better = (a.stop is None or (cand > a.stop if long else cand < a.stop)) and (cand > a.entry if long else cand < a.entry)
            if better:
                add(priority=2, action="trail_stop", pair=a.pair, position_id=a.id, new_stop=cand, new_target=a.target or a.price * (1 + (1 if long else -1) * 3 * trail_pct / 100),
                    title=f"Lock in profit on {_sym(a.pair)} with a trailing stop",
                    reason=f"You are up {a.pnl_pct_of_margin:.0f}% of the margin. Moving the stop to {_fx(cand)} ({trail_pct:g}% behind the price) keeps the gain if the market turns, and still lets the trade run.")
                continue
        add(priority=3, action="hold", pair=a.pair, position_id=a.id, title=f"Keep your {_sym(a.pair)} {a.side}",
            reason=("It is aligned with the trend and protected. " if a.stop else "") + (f"Currently {a.pnl_pct_of_margin:+.0f}% of the margin." if a.pnl_pct_of_margin is not None else ""))
    for h in holdings:
        pkg = next((p for k, p in packages.items() if _sym(k) == h.currency), None)
        qs = (pkg or {}).get("quick_signal") or {}
        if not pkg or h.value_usdt < 10:
            continue
        if qs.get("call", "").endswith("SELL"):
            hedge_stop, hedge_target = qs.get("suggested_stop"), qs.get("suggested_target")
            add(priority=2, action="hedge" if hedge_stop and hedge_target else "reduce", pair=pkg["pair"], side="short", stop=hedge_stop, target=hedge_target,
                title=f"Your {h.currency} holding looks weak: protect or reduce it",
                reason=f"The team's call on {h.currency} is {qs.get('call')} (score {qs.get('score'):+.0f}). Options: sell some on CoinDCX spot, or open a small SHORT futures position "
                       f"(about {min(h.value_usdt * 0.5, 500):,.0f} USDT) to offset a fall while you keep the coins. A hedge also costs fees and funding.")
        elif qs.get("call", "").endswith("BUY"):
            add(priority=3, action="hold", pair=pkg["pair"], title=f"Your {h.currency} holding is supported by the trend",
                reason=f"The team's call on {h.currency} is {qs.get('call')}. Nothing to change.")
    for i in ideas:
        if abs(i["score"]) >= min_idea_score and not any(s.action in ("rotate", "open_idea") and s.to_pair == i["pair"] for s in out):
            add(priority=3, action="open_idea", pair=i["pair"], side=i["side"], stop=i["stop"], target=i["target"],
                title=f"Idea: {i['side']} {_sym(i['pair'])}",
                reason=f"The team's call is {i['call']} (score {i['score']:+.0f}, confidence {i['confidence']:.0%}). Suggested stop {_fx(i['stop'])}, target {_fx(i['target'])}. "
                       "Review it on the Trade desk; nothing is sent without your approval.")
    out.sort(key=lambda s: s.priority)
    return out


class AIPoint(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: Annotated[str, _cut(20)] = ""
    title: Annotated[str, _cut(120)] = ""
    reason: Annotated[str, _cut(800)] = ""
    priority: int = 3


class AIOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: Short = ""
    suggestions: list[AIPoint] = []
    notes: list[Annotated[str, _cut(300)]] = []


def merge_ai(drafts: list[Suggestion], out: AIOut, limit: int) -> list[Suggestion]:
    """The AI may rewrite wording, reorder, drop drafts and add advice-only notes. It never changes a number or an action."""
    by_id = {s.id: s for s in drafts}
    merged, used = [], set()
    for point in out.suggestions:
        draft = by_id.get(point.id)
        if draft is None or draft.id in used:
            continue
        used.add(draft.id)
        merged.append(draft.model_copy(update={"title": point.title or draft.title, "reason": point.reason or draft.reason,
                                               "priority": min(max(point.priority, 1), 3), "source": "ai"}))
    merged += [d for d in drafts if d.id not in used and d.priority <= 2]       # never silently lose an urgent warning
    for i, note in enumerate(out.notes[:2]):
        merged.append(Suggestion(id=f"n{i}", priority=3, action="info", title="Note", reason=note, source="ai"))
    merged.sort(key=lambda s: s.priority)
    return merged[:limit]


async def review(deps: Deps, user: UUID, agents: dict[str, af.AgentFile], force: bool = False) -> AdvisorReport:
    advisor, risk = agents["advisor"], agents["risk"]
    ap, rp = advisor.effective(), risk.effective()
    cached = _cache.get(user)
    revision = getattr(deps.account, "credential_revision", None)
    if cached and cached[1] == revision and not force and time.time() - cached[0] < ap["refresh_minutes"] * 60:
        return cached[2]
    now = datetime.now(timezone.utc)
    if deps.account is None or not deps.account.configured:
        return AdvisorReport(generated_at=now, status="not_configured",
                             message="Link your CoinDCX account in Settings and the team will review your positions and holdings.")
    try:
        portfolio = await load_portfolio(deps.account, deps.market)
        if portfolio.status != "connected":
            return AdvisorReport(generated_at=now, status="error", message=portfolio.message)
        rows = await live.fetch_positions(deps.account)
    except CoinDCXError as error:
        return AdvisorReport(generated_at=now, status="error", message=str(error))
    holdings_raw = [h for h in portfolio.holdings if h.currency not in STABLE and h.value_usdt and float(h.value_usdt) >= 1]
    held_pairs = {p["pair"] for p in rows}
    coin_pairs = {f"B-{h.currency}_USDT" for h in holdings_raw}
    futures = set(await deps.market.get_futures_instruments("USDT"))
    scp = agents["scout"].effective()
    picks = await scout(deps, {**scp, "max_coins_per_cycle": 4}, [], held_pairs)
    pairs = {p for p in (held_pairs | coin_pairs) if p in futures} | {r["pair"] for r in picks}
    gate = asyncio.Semaphore(3)
    metas = {r["pair"]: r for r in picks}
    pkgs = await asyncio.gather(*(_research(deps, p, metas.get(p, {"why": "in your account", "change_24h_pct": 0}), gate) for p in sorted(pairs)))
    packages = {p["pair"]: p for p in pkgs if p}
    prices: dict[str, float | None] = {}
    for p in rows:
        try:
            prices[p["pair"]] = float(await deps.market.get_futures_price(p["pair"]))
        except CoinDCXError:
            prices[p["pair"]] = packages.get(p["pair"], {}).get("price")
    wallet_total = float(sum(h.total for h in portfolio.holdings if h.wallet == "futures" and h.currency == "USDT"))
    audits = [audit_position(p, packages.get(p["pair"]), prices.get(p["pair"]), wallet_total) for p in rows]
    total = float(portfolio.total_value_usdt or 0) or 1.0
    holdings = []
    for h in holdings_raw:
        pkg = packages.get(f"B-{h.currency}_USDT")
        call = ((pkg or {}).get("quick_signal") or {}).get("call")
        share = float(h.value_usdt) / total * 100
        comment = ("No futures market to analyse this coin." if not pkg else f"The team's call is {call}.") + (" This is a large part of your account." if share > 60 else "")
        holdings.append(HoldingAudit(currency=h.currency, wallet=h.wallet, value_usdt=float(h.value_usdt), share_pct=share, call=call, comment=comment))
    ideas = []
    for pair, pkg in packages.items():
        qs = pkg.get("quick_signal") or {}
        if pair in held_pairs or not qs.get("suggested_stop") or "WAIT" in qs.get("call", "WAIT"):
            continue
        ideas.append({"pair": pair, "side": "long" if qs["call"].endswith("BUY") else "short", "score": qs.get("score", 0), "call": qs["call"],
                      "confidence": qs.get("confidence", 0), "stop": qs.get("suggested_stop"), "target": qs.get("suggested_target")})
    drafts = rule_suggestions(audits, {p["id"]: p for p in rows}, holdings, packages, ideas, rp["trail_pct"], ap["min_idea_score"])
    limit = int(ap["max_suggestions"])
    suggestions, summary, ai = drafts[:limit], "", {"used": False, "note": "Rules only."}
    wrong = [a for a in audits if a.verdict == "wrong"]
    summary = (f"{len(rows)} open position(s): {len(wrong)} look wrong, {sum(a.verdict == 'review' for a in audits)} need a look. " if rows else "No open futures positions. ")
    if ap["use_ai"] and deps.ai is not None and drafts:
        prompt = ("Review this trader's CoinDCX account and help them. Schema: {\"summary\": str (2-3 plain sentences), \"suggestions\": [{\"id\": draft id, "
                  "\"title\": str, \"reason\": str (plain language, why and what to do, under 450 characters), \"priority\": 1-3}], \"notes\": [advice-only strings]}. "
                  "Rewrite each draft clearly for a non-expert, order by importance, drop none that are priority 1. You cannot change numbers or actions.\n\n"
                  + json.dumps({"positions": [a.model_dump(mode="json", exclude={"id"}) for a in audits], "holdings": [h.model_dump(mode="json") for h in holdings],
                                             "drafts": [s.model_dump(mode="json", include={"id", "priority", "action", "title", "reason", "pair"}) for s in drafts]}, separators=(",", ":")))
        system = (f"You are {advisor.name}, {advisor.role}. {advisor.instructions}\n\nLessons: " + "; ".join(l.text for l in advisor.lessons[-10:])
                  + "\n\nReply with ONE JSON object only. Use only facts given. Never promise profit.")
        try:
            result = await deps.ai.complete(provider=advisor.provider, model=advisor.model or af.DEFAULT_MODEL["advisor"], system=system, prompt=prompt, max_budget_usd=0.3,
                                            **({"user_id": user} if advisor.provider == "gemini" else {}))
            parsed = AIOut.model_validate(extract_json(result.text))
            suggestions = merge_ai(drafts, parsed, limit)
            summary = parsed.summary or summary
            ai = {"used": True, "provider": advisor.provider, "model": advisor.model, "cost_usd": result.cost_usd, "premium_requests": result.premium_requests,
                  "note": "" if getattr(result, "cost_known", True) else "Gemini cost is unavailable; check Google billing."}
        except (ProviderError, ValueError) as error:
            ai = {"used": False, "note": f"The AI was unavailable ({str(error)[:120]}), so these are rule-based suggestions."}
    report = AdvisorReport(generated_at=now, status="connected", total_usdt=float(portfolio.total_value_usdt or 0), positions=audits, holdings=holdings,
                           suggestions=suggestions, summary=summary, ai=ai)
    _cache[user] = (time.time(), revision, report)
    return report
