import asyncio
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

from app.agents.verdict import fnum  # noqa: F401  (import check)
from app.paper import engine as paper
from app.team import advisor as adv
from app.team import agent_files as af
from app.team import live_learning as learn
from app.team import session as ses
from app.team import store
from app.trading import live
from app.trading import store as live_store
from test_live import Exchange, Market, cfg, prep, request, run_place
from test_session import AI, FakeAccount, News, events, live_setup, make_engine, short_sol

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------------------------------------ trailing stops
def test_paper_trailing_stop_ratchets_up_never_down_and_exits_on_the_trail() -> None:
    acct = paper.new_account(1000)
    pos = paper.open_position(acct, pair="B-SOL_USDT", venue="futures", side="long", margin=100, leverage=2, price=100.0,
                              stop=98.0, target=130.0, now=NOW, trail_pct=2.0)
    start = int(NOW.timestamp() * 1000)
    bars = [(start, 100, 106, 101, 105),                     # new high 106 -> stop trails to 103.88
            (start + 900_000, 105, 105.5, 104, 104.5),       # pullback that stays above the stop: stop must NOT loosen
            (start + 1_800_000, 104.5, 105, 103.0, 103.2)]   # dips under 103.88: stopped out with a profit
    assert paper.evaluate(acct, pos, bars[:1], NOW + timedelta(minutes=15)) is None
    assert pos.stop == pytest.approx(106 * 0.98) and pos.best_price == 106
    assert paper.evaluate(acct, pos, bars[1:2], NOW + timedelta(minutes=30)) is None and pos.stop == pytest.approx(106 * 0.98)
    trade = paper.evaluate(acct, pos, bars[2:], NOW + timedelta(minutes=45))
    assert trade and trade.reason == "stop" and trade.net_pnl > 0 and trade.exit_price > 103


def test_paper_trailing_short_and_invalid_trail_is_ignored() -> None:
    acct = paper.new_account(1000)
    short = paper.open_position(acct, pair="B-SOL_USDT", venue="futures", side="short", margin=100, leverage=2, price=100.0,
                                stop=102.0, target=70.0, now=NOW, trail_pct=1.5)
    paper.evaluate(acct, short, [(int(NOW.timestamp() * 1000), 100, 100.2, 94, 95)], NOW + timedelta(minutes=15))
    assert short.stop == pytest.approx(94 * 1.015) and short.stop < 102
    assert paper.open_position(acct, pair="B-ETH_USDT", venue="futures", side="long", margin=50, leverage=1, price=10, stop=9, target=12,
                               now=NOW, trail_pct=0.01).trail_pct is None                      # absurdly tight trail is dropped


def test_strategist_may_ask_for_a_trailing_stop() -> None:
    d = ses.Decision.model_validate({"pair": "B-SOL_USDT", "action": "open_long", "confidence": 0.7, "trail_pct": "2.5"})
    assert d.trail_pct == 2.5
    assert ses.Decision.model_validate({"pair": "B-SOL_USDT", "action": "wait", "trail_pct": 0}).trail_pct is None
    assert ses.Decision.model_validate({"pair": "B-SOL_USDT", "action": "wait", "trail_pct": 99}).trail_pct == 10


# ----------------------------------------------------------------------------- cross margin, INR, adjust tickets
def test_cross_margin_is_opt_in_usdt_only_and_changes_the_order_and_warnings() -> None:
    with pytest.raises(live.TicketError, match="Cross margin is disabled"):
        prep(request(margin_type="crossed"))
    with pytest.raises(live.TicketError, match="only supports cross margin on USDT"):
        prep(request(margin_type="crossed", margin_currency="INR", margin=2000), config=cfg(live_allow_cross_margin=True))
    t = prep(request(margin_type="crossed"), config=cfg(live_allow_cross_margin=True))
    assert t.margin_type == "crossed" and t.liquidation_estimate is None and any("CROSS MARGIN" in w for w in t.warnings)
    ex = Exchange()
    run_place(t, ex, config=cfg(live_allow_cross_margin=True))
    assert ex.calls[1][1]["order"]["position_margin_type"] == "crossed"
    ex = Exchange()
    run_place(prep(), ex)
    assert ex.calls[1][1]["order"]["position_margin_type"] == "isolated"


def test_inr_margin_ticket_shows_rate_and_exchange_rate_risk() -> None:
    t = prep(request(margin_currency="INR", margin=2000))
    assert t.fx_rate == 100 and t.margin_usdt == pytest.approx(20)
    warning = next(w for w in t.warnings if "INR-margined" in w)
    assert "100.00 INR per USDT" in warning and "20 INR" in warning                       # 1% of 2000 INR
    ex = Exchange()
    run_place(t, ex)
    assert ex.calls[1][1]["order"]["margin_currency_short_name"] == "INR" and ex.calls[0][1]["margin_currency_short_name"] == "INR"


POSITION = {"id": "pos-1", "pair": "B-SOL_USDT", "margin_currency": "USDT", "size": 0.4, "avg_price": 100.0, "leverage": 2,
            "locked_margin": 20, "stop_loss_trigger": 98.0, "take_profit_trigger": 110.0, "liquidation_price": 50.0, "margin_type": "isolated"}


def test_adjust_ticket_only_tightens_and_places_create_tpsl() -> None:
    t = live.prepare_adjust(POSITION, 103.0, None, 106.0, cfg())
    assert t.kind == "adjust" and t.old_stop == 98 and t.stop == 103 and t.target == 110
    assert any("locks in about" in w for w in t.warnings)
    for bad, why in ((97.0, "never loosens"), (107.0, "losing side")):
        with pytest.raises(live.TicketError, match=why):
            live.prepare_adjust(POSITION, bad, None, 106.0, cfg())
    with pytest.raises(live.TicketError, match="together"):
        live.prepare_adjust({**POSITION, "take_profit_trigger": None}, 103.0, None, 106.0, cfg())
    ex = Exchange()
    r = run_place(t, ex)
    assert r.state == "adjusted" and [c[0] for c in ex.calls] == ["create_tpsl"]
    body = ex.calls[0][1]
    assert body["id"] == "pos-1" and body["stop_loss"] == {"stop_price": "103.0", "order_type": "stop_market"}
    short = live.prepare_adjust({**POSITION, "size": -0.4, "stop_loss_trigger": 102.0, "take_profit_trigger": 90.0}, 99.0, None, 96.0, cfg())
    assert short.side == "short" and short.stop == 99
    with pytest.raises(live.TicketError):
        live.prepare_adjust({**POSITION, "size": -0.4, "stop_loss_trigger": 102.0, "take_profit_trigger": 90.0}, 103.0, None, 96.0, cfg())


# ------------------------------------------------------------------------------------------ learning from live trades
def ticket(side="long", entry=100.0, stop=98.0, target=104.0) -> live.Ticket:
    t = prep(request(side=side, stop=stop if side == "long" else 102.0, target=target if side == "long" else 96.0))
    return t.model_copy(update={"created_at": NOW, "quote_price": entry})


def fill(side, price, qty, minutes, fee=0.01):
    return {"price": price, "quantity": qty, "side": side, "fee_amount": fee, "timestamp": (NOW + timedelta(minutes=minutes)).timestamp() * 1000}


def test_outcome_from_real_fills_long_and_short() -> None:
    t = ticket()
    o = learn.outcome_from_fills(t, [fill("buy", 100, 0.4, 0), fill("sell", 104, 0.4, 90), fill("buy", 50, 1, -600)], NOW)
    assert o["verified"] and o["entry"] == 100 and o["exit"] == 104 and o["gross"] == pytest.approx(1.6)
    assert o["net"] == pytest.approx(1.6 - 0.02) and o["minutes_held"] == 90                    # the old fill before the ticket is ignored
    s = ticket("short")
    o = learn.outcome_from_fills(s, [fill("sell", 100, 0.4, 0), fill("buy", 99, 0.2, 30), fill("buy", 97, 0.2, 40)], NOW)
    assert o["gross"] == pytest.approx((100 - 98) * 0.4)                                        # average exit 98, short gains
    assert learn.outcome_from_fills(t, [fill("buy", 100, 0.4, 0)], NOW) is None                 # no exit fill yet: cannot verify


def test_estimated_outcome_when_fills_are_unavailable_is_labelled() -> None:
    t = ticket()
    stopped = learn.outcome_estimate(t, 97.9, NOW + timedelta(hours=1))
    assert not stopped["verified"] and stopped["exit"] == 98 and stopped["net"] < 0
    assert learn.outcome_estimate(t, 104.1, NOW + timedelta(hours=1))["exit"] == 104
    assert learn.closed_by(t, 98.0) == "stop" and learn.closed_by(t, 104.0) == "target" and learn.closed_by(t, 101.0) == "manual"


class LearnAccount(FakeAccount):
    def __init__(self, fills=None, positions=None):
        super().__init__(total=500, positions=positions or [])
        self.fills = fills

    async def _signed(self, method, path, extra=None):
        if path.endswith("/futures/trades"):
            if self.fills is None:
                from app.integrations.coindcx import CoinDCXError
                raise CoinDCXError("no history")
            return self.fills
        return await super()._signed(method, path, extra)


def placed_ticket(engine, user, position_id="pos-1") -> live.Ticket:
    t = ticket()
    live_store.save_new(user, t, engine)
    live_store.claim(user, t.id, engine)
    live_store.finish(t.id, "placed", {"state": "filled_protected", "steps": [], "position_id": position_id, "order_id": "o1", "error": None}, engine)
    return t


def test_reconcile_records_a_closed_real_trade_once_and_skips_open_ones() -> None:
    from app.database.models import LiveOrderRecord
    engine, user = make_engine(), uuid4()
    LiveOrderRecord.__table__.create(engine)
    t = placed_ticket(engine, user)
    still_open = LearnAccount(positions=[{"id": "pos-1", "pair": "B-SOL_USDT", "active_pos": 0.4, "avg_price": 100, "leverage": 2}])
    assert asyncio.run(learn.reconcile(user, still_open, Market(), engine, NOW + timedelta(hours=2))) == []
    gone = LearnAccount(fills=[fill("buy", 100, 0.4, 0), fill("sell", 98, 0.4, 60)])
    out = asyncio.run(learn.reconcile(user, gone, Market(), engine, NOW + timedelta(hours=2)))
    assert len(out) == 1 and out[0]["venue"] == "live" and out[0]["verified"] and out[0]["closed_by"] == "stop" and out[0]["net_pnl"] < 0
    assert live_store.get(user, t.id, engine)["result"]["closed"]["net_pnl"] == out[0]["net_pnl"]
    assert asyncio.run(learn.reconcile(user, gone, Market(), engine, NOW + timedelta(hours=3))) == []      # never counted twice
    t2 = placed_ticket(engine, user, "pos-2")
    est = asyncio.run(learn.reconcile(user, LearnAccount(fills=None), Market(), engine, NOW + timedelta(hours=2)))
    assert len(est) == 1 and est[0]["verified"] is False and est[0]["id"] == str(t2.id)


def test_live_assist_cycle_learns_from_a_closed_real_trade_and_proposes_a_trailing_stop() -> None:
    from app.database.models import LiveOrderRecord
    review = {"summary": "Stopped out cleanly.", "lessons": [{"agent": "risk", "text": "Real stop-outs cost more than the paper model assumed."}], "proposals": []}
    holding = [{"id": "pos-7", "pair": "B-ETH_USDT", "active_pos": 0.5, "avg_price": 900.0, "leverage": 2, "locked_margin": 225,
                "stop_loss_trigger": 880.0, "take_profit_trigger": 1100.0}]
    account = LearnAccount(fills=[fill("buy", 100, 0.4, 0), fill("sell", 98, 0.4, 60)], positions=holding)
    deps, user, sid, engine = live_setup(AI(strategist={"summary": "", "decisions": []}, reviewer=review), account)
    t = placed_ticket(engine, user)                                                # a real trade whose position is gone (pos-1)
    asyncio.run(ses.run_cycle(deps, sid))
    ev = events(engine, sid)
    closed = [e for e in ev if e["kind"] == "trade_closed"]
    assert closed and "REAL" in closed[0]["text"] and closed[0]["data"]["venue"] == "live"
    assert any(e["kind"] == "lesson" for e in ev) and store.load_agent(user, "risk", engine).lessons[0].text.startswith("Real stop-outs")
    trail = [e for e in ev if e["kind"] == "ticket" and e["data"]["kind"] == "adjust"]      # ETH: price 1000 vs entry 900, stop 880 -> trail up
    assert len(trail) == 1 and "Trailing stop" in trail[0]["text"]
    row = live_store.list_recent(user, 10, engine)
    adjust = next(r for r in row if r["ticket"]["kind"] == "adjust")
    assert adjust["status"] == "pending" and adjust["ticket"]["stop"] == pytest.approx(1000 * 0.98) and adjust["ticket"]["old_stop"] == 880
    assert account.writes == []                                                              # still nothing sent to the exchange


def test_live_assist_in_an_inr_wallet_sizes_the_ticket_in_inr() -> None:
    from app.integrations.coindcx_account import Holding
    from decimal import Decimal

    class InrAccount(FakeAccount):
        async def futures_wallets(self):
            return [Holding(currency="INR", wallet="futures", available=Decimal(50000), locked=Decimal(0), total=Decimal(50000))]
    from test_session import LiveMarket

    class RateMarket(LiveMarket):
        async def get_tickers(self, markets=None):
            from app.integrations.coindcx import CoinDCXTicker
            return [t for t in await super().get_tickers(markets)] + [CoinDCXTicker(market="USDTINR", last_price="100")]
    deps, user, sid, engine = live_setup(AI(strategist=short_sol(), reviewer={}), InrAccount(total=0))
    deps.market = RateMarket()
    store.update_session(sid, engine, config=ses.SessionConfig(mode="live_assist", margin_currency="INR").model_dump(mode="json"))
    asyncio.run(ses.run_cycle(deps, sid))
    rows = live_store.list_recent(user, 5, engine)
    assert rows, [e["text"] for e in events(engine, sid)]
    t = rows[0]["ticket"]
    assert t["margin_currency"] == "INR" and t["fx_rate"] == 100 and t["margin"] == pytest.approx(t["margin_usdt"] * 100, rel=1e-3)
    assert t["margin_usdt"] <= 50 + 1e-9                                                       # the USDT safety cap still applies


# ------------------------------------------------------------------------------------------------- advisor
def pkg(trend_d="down", trend_w="down", call="STRONG SELL", score=-50, price=100.0, atr=1.0):
    return {"pair": "B-SOL_USDT", "price": price, "quick_signal": {"call": call, "score": score, "confidence": 0.7, "suggested_stop": price * 1.02, "suggested_target": price * 0.95},
            "timeframes": {"1h": {"trend": "up", "atr_pct": atr}, "1d": {"trend": trend_d}, "1w": {"trend": trend_w}}}


def position(**kw):
    base = dict(POSITION, size=0.4, stop_loss_trigger=98.0, take_profit_trigger=110.0)
    base.update(kw)
    return base


def test_position_audit_finds_the_wrong_one_and_explains_why() -> None:
    bad = adv.audit_position(position(stop_loss_trigger=None, leverage=12, liquidation_price=96.0), pkg(), 100.0, 100.0)
    assert bad.verdict == "wrong" and bad.liq_distance_pct == pytest.approx(4)
    texts = " ".join(f.text for f in bad.flags)
    assert "No stop-loss" in texts and "liquidation" in texts and "extreme" in texts and "fights both the daily and weekly trend" in texts
    fine = adv.audit_position(position(), pkg(trend_d="up", trend_w="up", call="BUY", score=40), 102.0, 100.0)
    assert fine.verdict == "keep" and fine.flags == []
    mild = adv.audit_position(position(leverage=6), pkg(trend_d="down", trend_w="up", call="WAIT", score=0), 100.0, 100.0)
    assert mild.verdict == "review"
    short_ok = adv.audit_position(position(size=-0.4), pkg(), 100.0, 100.0)               # short with a falling market is fine
    assert short_ok.verdict == "keep"


def test_rule_suggestions_close_protect_trail_rotate_hedge_and_ideas() -> None:
    idea = {"pair": "B-ETH_USDT", "side": "long", "score": 55, "call": "STRONG BUY", "confidence": 0.7, "stop": 95.0, "target": 120.0}
    wrong = adv.audit_position(position(stop_loss_trigger=None, leverage=12, liquidation_price=96.0), pkg(), 100.0, 100.0)
    sug = adv.rule_suggestions([wrong], {}, [], {"B-SOL_USDT": pkg()}, [idea], 2.0, 25)
    rotate = sug[0]
    assert rotate.action == "rotate" and rotate.priority == 1 and rotate.pair == "B-SOL_USDT" and rotate.to_pair == "B-ETH_USDT"
    assert rotate.position_id == "pos-1" and rotate.stop == 95 and "wrong" in rotate.reason.lower() or "fights" in rotate.reason
    alone = adv.rule_suggestions([wrong], {}, [], {"B-SOL_USDT": pkg()}, [], 2.0, 25)
    assert alone[0].action == "close"

    unprotected = adv.audit_position(position(stop_loss_trigger=None), pkg(trend_d="up", trend_w="up", call="BUY", score=30), 102.0, 100.0)
    s = adv.rule_suggestions([unprotected], {}, [], {"B-SOL_USDT": pkg(trend_d="up", trend_w="up")}, [], 2.0, 25)[0]
    assert s.action == "set_stop" and s.new_stop < 102 and s.new_target and s.priority == 1

    winner = adv.audit_position(position(avg_price=80.0, locked_margin=16.0, stop_loss_trigger=90.0), pkg(trend_d="up", trend_w="up", call="BUY", score=30), 100.0, 100.0)
    trail = adv.rule_suggestions([winner], {}, [], {}, [], 2.0, 25)[0]
    assert trail.action == "trail_stop" and trail.new_stop == pytest.approx(98.0) and trail.new_stop > 80
    hold = adv.rule_suggestions([adv.audit_position(position(), pkg(trend_d="up", trend_w="up", call="BUY", score=30), 100.4, 100.0)], {}, [], {}, [], 2.0, 25)[0]
    assert hold.action == "hold"

    holding = adv.HoldingAudit(currency="SOL", wallet="spot", value_usdt=400, share_pct=80, call="STRONG SELL", comment="")
    h = adv.rule_suggestions([], {}, [holding], {"B-SOL_USDT": pkg()}, [], 2.0, 25)
    assert h[0].action == "hedge" and h[0].side == "short" and "sell some" in h[0].reason
    weak = {**idea, "score": 10}
    assert adv.rule_suggestions([], {}, [], {}, [weak], 2.0, 25) == []                    # too weak to suggest
    assert adv.rule_suggestions([], {}, [], {}, [idea], 2.0, 25)[0].action == "open_idea"


def test_ai_wording_never_changes_numbers_or_hides_urgent_warnings() -> None:
    drafts = [adv.Suggestion(id="s1", priority=1, action="set_stop", title="t1", reason="r1", pair="B-SOL_USDT", position_id="p", new_stop=98.0, new_target=110.0),
              adv.Suggestion(id="s2", priority=1, action="close", title="t2", reason="r2", pair="B-ETH_USDT", position_id="q"),
              adv.Suggestion(id="s3", priority=3, action="hold", title="t3", reason="r3", pair="B-BTC_USDT")]
    out = adv.AIOut.model_validate({"summary": "S", "suggestions": [
        {"id": "s1", "title": "Better title", "reason": "Plain words", "priority": 2, "new_stop": 1.0, "action": "open_idea"},
        {"id": "nope", "title": "invented", "reason": "x"}], "notes": ["Markets move fast.", "b", "c"]})
    merged = adv.merge_ai(drafts, out, 5)
    first = next(m for m in merged if m.id == "s1")
    assert first.title == "Better title" and first.priority == 2 and first.source == "ai"
    assert first.new_stop == 98.0 and first.action == "set_stop" and first.new_target == 110.0                # numbers/actions untouched
    assert any(m.id == "s2" for m in merged)                                                                   # urgent draft kept though the AI omitted it
    assert not any(m.title == "invented" for m in merged) and len([m for m in merged if m.action == "info"]) == 2
    assert merged[0].priority == 1 and adv.merge_ai(drafts, out, 2).__len__() == 2


class AdvisorAccount:
    configured = True

    async def futures_wallets(self):
        from app.integrations.coindcx_account import Holding
        from decimal import Decimal
        return [Holding(currency="USDT", wallet="futures", available=Decimal(100), locked=Decimal(20), total=Decimal(120))]

    async def spot_balances(self):
        return []

    async def _signed(self, method, path, extra=None):
        if path.endswith("/positions"):
            return [{"id": "pos-1", "pair": "B-SOL_USDT", "active_pos": 0.4, "avg_price": 100.0, "leverage": 12, "locked_margin": 20,
                     "liquidation_price": 96.0}] if extra["margin_currency_short_name"] == ["USDT"] else []
        raise AssertionError("the advisor only reads")


def advisor_deps(ai):
    from test_session import LiveMarket
    from app.core.config import Settings
    from app.integrations.coindcx import CoinDCXTicker

    class M(LiveMarket):
        async def get_tickers(self, markets=None):
            return [CoinDCXTicker(market="SOLUSDT", last_price="1000", volume="500000", change_24_hour="-5")]

        async def get_futures_instruments(self, margin):
            return ["B-SOL_USDT"]
    return ses.Deps(market=M(), news=News(), ai=ai, engine=make_engine(), account=AdvisorAccount(), config=Settings(_env_file=None))


def test_full_account_review_with_ai_fallback_and_cache(monkeypatch) -> None:
    from app.integrations import coindcx_account as ca
    from decimal import Decimal

    async def portfolio(account, market):
        return ca.AccountPortfolio(status="connected", total_value_usdt=Decimal("300"), holdings=[
            ca.Holding(currency="USDT", wallet="futures", available=Decimal(100), locked=Decimal(20), total=Decimal(120), value_usdt=Decimal(120)),
            ca.Holding(currency="SOL", wallet="spot", available=Decimal(1), locked=Decimal(0), total=Decimal(1), value_usdt=Decimal(180))])
    monkeypatch.setattr(adv, "load_portfolio", portfolio)
    agents = {a: af.default_file(a) for a in af.PARAMS}
    user = uuid4()
    ai_reply = {"summary": "Your SOL short is the problem.", "suggestions": [{"id": "s1", "title": "Close SOL now", "reason": "No stop and 12x.", "priority": 1}]}
    deps = advisor_deps(AI(strategist=ai_reply))
    deps.ai.reviewer = ai_reply
    report = asyncio.run(adv.review(deps, user, agents, True))
    assert report.status == "connected" and report.positions[0].verdict in ("wrong", "review") and report.total_usdt == 300
    assert report.holdings[0].currency == "SOL" and report.suggestions and report.suggestions[0].priority == 1
    advisor_prompt = next(p for p in deps.ai.prompts if "Review this trader's CoinDCX account" in p[2])
    assert advisor_prompt[0] == af.default_file("advisor").model
    again = asyncio.run(adv.review(deps, user, agents, False))
    assert again is report                                                                    # cached: no second AI call
    failing = advisor_deps(AI(fail=True))
    fallback = asyncio.run(adv.review(failing, uuid4(), agents, True))
    assert fallback.ai["used"] is False and "rule-based" in fallback.ai["note"] and fallback.suggestions
    rules_only = {**agents, "advisor": af.parse(af.serialize(af.default_file("advisor")).replace("use_ai: 1.0", "use_ai: 0.0"))}
    quiet = advisor_deps(AI(strategist=ai_reply))
    r = asyncio.run(adv.review(quiet, uuid4(), rules_only, True))
    assert r.ai["used"] is False and quiet.ai.prompts == []                                   # AI switched off in the agent file: no calls
    none = ses.Deps(market=deps.market, news=News(), ai=None, engine=None, account=None)
    assert asyncio.run(adv.review(none, uuid4(), agents, True)).status == "not_configured"
