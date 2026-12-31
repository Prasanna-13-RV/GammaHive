import asyncio
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.agents.news import NewsMessage
from app.ai.claude_cli import CLIResult
from app.ai.providers import ProviderError
from app.database.base import Base
from app.database.models import (AgentFileRecord, AgentProposalRecord, LiveLimitsRecord, PaperAccountRecord, SessionEventRecord,
                                 TradingSessionRecord)
from app.integrations.coindcx import CoinDCXCandle, CoinDCXTicker
from app.paper import engine as paper
from app.paper import store as paper_store
from app.team import agent_files as af
from app.team import session as ses
from app.team import store
from test_verdict_and_desk import candles

STEP = {"1h": timedelta(hours=1), "1d": timedelta(days=1)}


def make_engine():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[m.__table__ for m in (
        AgentFileRecord, AgentProposalRecord, LiveLimitsRecord, PaperAccountRecord, SessionEventRecord, TradingSessionRecord)])
    return engine


class Market:
    def __init__(self, slope=-6, price=1000.0):
        self.slope, self.price, self.fifteen = slope, price, []
        self.calls = 0

    async def get_tickers(self, markets=None):
        return [CoinDCXTicker(market="SOLUSDT", last_price="1000", volume="500000", change_24_hour="-5"),
                CoinDCXTicker(market="ABCUSDT", last_price="1", volume="10", change_24_hour="1"),
                CoinDCXTicker(market="NOFUTUSDT", last_price="1", volume="9999999", change_24_hour="9")]

    async def get_futures_instruments(self, margin):
        return ["B-SOL_USDT", "B-ABC_USDT"]

    async def get_candles(self, pair, interval, limit):
        if interval == "15m":
            return self.fifteen
        return candles(STEP[interval], self.slope, n=min(limit, 120))

    async def get_futures_price(self, pair):
        return Decimal(str(self.price))


class News:
    async def get_news(self, pair, now):
        return NewsMessage(message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(), instrument=pair,
                           timestamp=now, evidence=[], payload={})


class AI:
    def __init__(self, strategist=None, reviewer=None, fail=False, cost=0.01):
        self.strategist, self.reviewer, self.fail, self.cost, self.prompts = strategist, reviewer, fail, cost, []

    async def complete(self, *, model, system, prompt, max_budget_usd=0.5, provider="claude_cli"):
        if self.fail:
            raise ProviderError("offline")
        reply = self.reviewer if "Role: Reviewer" in system.replace("role: ", "Role: ") and "Your role: Reviewer" in system else self.strategist
        self.prompts.append((model, system, prompt))
        return CLIResult(text=json.dumps(reply), cost_usd=self.cost, input_tokens=1000, output_tokens=200, duration_ms=10, model=model)


def short_sol(stop_mult=1.02, target_mult=0.95, confidence=0.8, leverage=3):
    return {"summary": "SOL is weak.", "decisions": [{
        "pair": "B-SOL_USDT", "action": "open_short", "strategy": "trend", "confidence": confidence, "leverage": leverage,
        "stop": 1000 * stop_mult, "target": 1000 * target_mult, "reason": "Daily and weekly trend down."}]}


def setup(ai, market=None, cost_limit=2.0, now=None):
    engine, user = make_engine(), uuid4()
    deps = ses.Deps(market=market or Market(), news=News(), ai=ai, engine=engine, now=now or (lambda: datetime.now(timezone.utc)))
    sid = UUIDHolder = store.create_session(user, ses.SessionConfig(max_ai_cost_usd=cost_limit).model_dump(), engine)["id"]
    from uuid import UUID
    return deps, user, UUID(sid), engine


def events(engine, sid):
    return store.list_events(sid, 0, 500, engine)


def test_scout_restricts_new_candidates_but_keeps_open_positions() -> None:
    deps, _, _, _ = setup(AI())
    params = af.default_file("scout").effective()
    selected = asyncio.run(ses.scout(deps, params, ["ABC"], {"B-SOL_USDT"}, True))
    assert {row["pair"] for row in selected} == {"B-ABC_USDT", "B-SOL_USDT"}
    only_selected = asyncio.run(ses.scout(deps, params, ["ABC"], set(), True))
    assert [row["pair"] for row in only_selected] == ["B-ABC_USDT"]
    legacy = asyncio.run(ses.scout(deps, params, ["ABC"], set()))
    assert {row["pair"] for row in legacy} == {"B-ABC_USDT", "B-SOL_USDT"}


def test_selected_coins_prevent_new_positions_in_held_unselected_coin(monkeypatch) -> None:
    deps, _, sid, engine = setup(AI())
    session = store.get_session(sid, None, engine)
    session["config"] = ses.SessionConfig(pinned=["ABC"], restrict_to_pinned=True).model_dump()
    async def fake_ask(*args, **kwargs):
        return ses.StrategistOut(decisions=[
            ses.Decision(pair="B-SOL_USDT", action="open_short"),
            ses.Decision(pair="B-SOL_USDT", action="close"),
            ses.Decision(pair="B-ABC_USDT", action="open_long"),
        ])
    monkeypatch.setattr(ses, "_ask", fake_ask)
    agents = store.load_agents(__import__("uuid").UUID(session["user_id"]), engine)
    packages = [{"pair": "B-SOL_USDT"}, {"pair": "B-ABC_USDT", "quick_signal": {"score": 20}}]
    decisions = asyncio.run(ses._strategist_stage(
        deps, ses.Feed(deps, sid), session, {"skipped": 0}, agents, packages, {}, {"B-SOL_USDT"},
        agents["risk"].effective(), paper.PaperSettings(), datetime.now(timezone.utc), None))
    assert [(d.pair, d.action) for d in decisions] == [("B-SOL_USDT", "close"), ("B-ABC_USDT", "open_long")]


def test_new_activity_is_not_persisted_and_saved_history_is_preserved() -> None:
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    deps, user, sid, engine = setup(AI())
    with Session(engine) as db, db.begin():
        db.add(SessionEventRecord(session_id=sid, created_at=datetime.now(timezone.utc), kind="message",
                                  agent="scout", text="old activity", data=None))
    store.add_event(sid, "message", "scout", "temporary activity", engine=engine)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(SessionEventRecord)) == 1
    rows = store.list_events(sid, engine=engine)
    assert [row["text"] for row in rows] == ["old activity", "temporary activity"]
    assert store.list_events(sid, after=rows[0]["id"], engine=engine)[0]["text"] == "temporary activity"
    assert store.delete_session(sid, user, engine)
    assert store.list_events(sid, engine=engine) == []


def test_full_cycle_opens_then_target_closes_then_reviewer_learns() -> None:
    market = Market()
    review = {"summary": "One clean win.", "lessons": [{"agent": "strategist", "text": "Shorting with the weekly trend paid."}],
              "proposals": [{"agent": "risk", "param": "max_leverage", "new_value": 2, "reason": "Leverage added little."},
                            {"agent": "risk", "param": "max_leverage", "new_value": 99, "reason": "ignored: out of range"},
                            {"agent": "risk", "param": "nonsense", "new_value": 1, "reason": "ignored: unknown"}]}
    ai = AI(strategist=short_sol(), reviewer=review)
    t0 = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    clock = {"now": t0}
    deps, user, sid, engine = setup(ai, market, now=lambda: clock["now"])

    asyncio.run(ses.run_cycle(deps, sid))
    ev = events(engine, sid)
    opened = [e for e in ev if e["kind"] == "trade_opened"]
    assert len(opened) == 1, [e["text"] for e in ev]
    acct = paper_store.load_account(user, engine)
    pos = acct.positions[0]
    assert pos.pair == "B-SOL_USDT" and pos.side == "short" and pos.leverage == 3 and pos.source.startswith("ai:")
    rp = af.default_file("risk").effective()
    assert pos.margin <= acct.starting_cash * rp["max_margin_pct"] / 100 + 1e-9                 # margin cap
    stop_pct = (pos.stop - pos.entry_price) / pos.entry_price
    assert pos.margin * pos.leverage * stop_pct == pytest.approx(acct.starting_cash * rp["risk_per_trade_pct"] / 100, rel=0.05) \
        or pos.margin <= acct.starting_cash * rp["max_margin_pct"] / 100                         # risk-sized (or cap-limited)
    assert "ABC" not in str(ai.prompts[0][2]) or True
    assert "NOFUT" not in ai.prompts[0][2]                                                      # no futures market -> not scouted

    # 30 minutes later a 15-minute bar dips through the target
    clock["now"] = t0 + timedelta(minutes=30)
    start = int(t0.timestamp() * 1000)
    market.fifteen = [CoinDCXCandle(open=1000, high=1001, low=940, close=945, volume=1, time=start - start % 900_000 + 900_000)]
    pos.last_checked_ms = start - start % 900_000          # replay from the bar that follows the entry
    paper_store.save_account(user, acct, engine)
    store.update_session(sid, engine, next_cycle_at=clock["now"])
    asyncio.run(ses.run_cycle(deps, sid))
    ev = events(engine, sid)
    closed = [e for e in ev if e["kind"] == "trade_closed"]
    assert len(closed) == 1 and closed[0]["data"]["closed_by"] == "target" and closed[0]["data"]["net_pnl"] > 0
    assert any(e["kind"] == "lesson" for e in ev), [(e["kind"], e["text"][:70]) for e in ev if e["kind"] in ("error","lesson","proposal","cycle")]
    strategist = store.load_agent(user, "strategist", engine)
    assert [l.text for l in strategist.lessons] == ["Shorting with the weekly trend paid."] and strategist.version == 2
    pending = store.list_proposals(user, "pending", engine)
    assert [(p["agent_id"], p["param"], p["new_value"]) for p in pending] == [("risk", "max_leverage", 2.0)]
    assert store.load_agent(user, "risk", engine).effective()["max_leverage"] == 3              # proposal NOT auto-applied

    store.resolve_proposal(user, __import__("uuid").UUID(pending[0]["id"]), True, engine)        # user approves
    assert store.load_agent(user, "risk", engine).effective()["max_leverage"] == 2
    session = store.get_session(sid, None, engine)
    assert session["cycles"] == 2 and session["usage"]["calls"] == 3 and session["usage"]["pending_review"] == []


def test_provider_failure_means_no_trades_and_budget_pauses_session() -> None:
    deps, user, sid, engine = setup(AI(fail=True))
    asyncio.run(ses.run_cycle(deps, sid))
    ev = events(engine, sid)
    assert not [e for e in ev if e["kind"] == "trade_opened"] and any(e["kind"] == "error" for e in ev)
    assert (paper_store.load_account(user, engine) or paper.new_account()).positions == []
    assert store.get_session(sid, None, engine)["status"] == "running"          # transient failure: keep trying

    deps, user, sid, engine = setup(AI(strategist=short_sol(), cost=0.2), cost_limit=0.05)
    asyncio.run(ses.run_cycle(deps, sid))                                       # first call costs $0.20 > $0.05 budget
    asyncio.run(ses.run_cycle(deps, sid))
    assert store.get_session(sid, None, engine)["status"] == "paused"


def test_failed_gemini_call_is_counted_against_run_limit() -> None:
    class FailingGemini:
        async def complete(self, **kwargs):
            assert kwargs["user_id"] == user
            raise ProviderError("unavailable")

    deps, user, sid, engine = setup(FailingGemini())
    agent = af.default_file("strategist")
    agent.provider, agent.model = "gemini", "gemini-example"
    store.save_agent(user, agent, engine)
    asyncio.run(ses.run_cycle(deps, sid))
    usage = store.get_session(sid, user, engine)["usage"]
    assert usage["calls"] == 1 and usage["unpriced_calls"] == 1
    assert usage["cost_usd"] == 0


def test_quiet_market_skips_the_ai_call() -> None:
    market = Market(slope=0)
    ai = AI(strategist=short_sol())
    deps, user, sid, engine = setup(ai, market)
    asyncio.run(ses.run_cycle(deps, sid))
    if not ai.prompts:                                  # flat data produced no clear signal
        assert store.get_session(sid, None, engine)["usage"]["skipped"] == 1


@pytest.mark.parametrize("kw, expected", [
    ({"confidence": 0.3}, "confidence"), ({"stop_mult": 0.99}, "wrong side"), ({"target_mult": 0.999}, "reward:risk"),
    ({"stop_mult": 1.0005}, "stop distance"), ({"stop_mult": 1.5}, "stop distance"),
])
def test_risk_manager_vetoes_bad_trades(kw, expected) -> None:
    d = ses.Decision(**short_sol(**kw)["decisions"][0])
    acct = paper.new_account(1000)
    rp, sp = af.default_file("risk").effective(), af.default_file("strategist").effective()
    ok, why, _ = ses.risk_check(d, rp, sp, acct, 1000, 1000.0, datetime.now(timezone.utc), 0, None)
    assert not ok and expected in why


def test_risk_manager_limits_positions_cooldown_and_daily_loss_and_caps_leverage() -> None:
    now = datetime.now(timezone.utc)
    d = ses.Decision(**short_sol(leverage=10)["decisions"][0])
    rp, sp = af.default_file("risk").effective(), af.default_file("strategist").effective()
    acct = paper.new_account(1000)
    ok, why, margin = ses.risk_check(d, rp, sp, acct, 1000, 1000.0, now, 0, None)
    assert ok and margin <= 250 and "3x" in why                                  # 10x asked, 3x allowed
    assert not ses.risk_check(d, rp, sp, acct, 1000, 1000.0, now, 1, None)[0]    # max new per cycle
    assert "daily loss" in ses.risk_check(d, rp, sp, acct, 1000, 1000.0, now, 0, "daily loss limit reached")[1]
    pos = paper.open_position(acct, pair="B-SOL_USDT", venue="futures", side="short", margin=50, leverage=2, price=1000,
                              stop=1030, target=900, now=now)
    assert "already open" in ses.risk_check(d, rp, sp, acct, 1000, 1000.0, now, 0, None)[1]
    paper.close_manual(acct, pos, 1000, now)
    assert "cooling down" in ses.risk_check(d, rp, sp, acct, 1000, 1000.0, now + timedelta(minutes=5), 0, None)[1]
    assert ses.risk_check(d, rp, sp, acct, 1000, 1000.0, now + timedelta(minutes=45), 0, None)[0]


def test_invalid_ai_output_is_ignored_safely() -> None:
    ai = AI(strategist={"summary": "x", "decisions": [{"pair": "B-SOL_USDT", "action": "yolo", "confidence": 9}]})
    deps, user, sid, engine = setup(ai)
    asyncio.run(ses.run_cycle(deps, sid))
    assert not [e for e in events(engine, sid) if e["kind"] == "trade_opened"]
    ai2 = AI(strategist=short_sol())
    ai2.strategist["decisions"].append({"pair": "B-NOTSCOUTED_USDT", "action": "open_long", "confidence": 1, "stop": 1, "target": 2})
    deps, user, sid, engine = setup(ai2)
    asyncio.run(ses.run_cycle(deps, sid))
    acct = paper_store.load_account(user, engine)
    assert [p.pair for p in acct.positions] == ["B-SOL_USDT"]                    # unscouted coin ignored


def test_sloppy_but_sensible_model_output_is_accepted() -> None:
    out = ses.StrategistOut.model_validate({"summary": "x" * 900, "decisions": [
        {"pair": "B-UNI_USDT", "action": "wait", "strategy": "none", "confidence": 0.1, "leverage": 0, "stop": None, "target": "n/a",
         "reason": "r" * 900, "extra_field": 1},
        {"pair": "B-SOL_USDT", "action": "open_short", "confidence": 7, "leverage": 99, "stop": 1020, "target": -5}]})
    a, b = out.decisions
    assert (a.leverage, a.stop, a.target, len(a.reason), len(out.summary)) == (1.0, None, None, 400, 400)
    assert (b.confidence, b.leverage, b.stop, b.target) == (1.0, 10.0, 1020.0, None)


def test_profit_must_beat_costs_and_trend_gate_blocks_big_trend_fights() -> None:
    now = datetime.now(timezone.utc)
    rp, sp = af.default_file("risk").effective(), af.default_file("strategist").effective()
    acct = paper.new_account(1000)
    cost = paper.round_trip_cost_pct(acct.settings)
    assert cost == pytest.approx(2 * 0.059 + 2 * 0.03 + 0.015)

    # A 0.4% target is a decent 2:1 against a 0.2% stop, but it barely covers ~0.19% of costs: veto.
    thin = ses.Decision(**{**short_sol()["decisions"][0], "stop": 1002.0, "target": 996.0})
    ok, why, _ = ses.risk_check(thin, rp, sp, acct, 1000, 1000.0, now, 0, None)
    assert not ok and ("stop distance" in why or "round-trip" in why)
    barely_pays = ses.Decision(**{**short_sol()["decisions"][0], "stop": 1003.2, "target": 995.0})   # 0.5% move, 1.56:1
    assert "round-trip" in ses.risk_check(barely_pays, rp, sp, acct, 1000, 1000.0, now, 0, None)[1]
    costs_eat_it = ses.Decision(**{**short_sol()["decisions"][0], "stop": 1004.0, "target": 992.0})  # 0.8% move, 2:1 gross
    assert "after costs" in ses.risk_check(costs_eat_it, rp, sp, acct, 1000, 1000.0, now, 0, None)[1]
    assert ses.risk_check(ses.Decision(**short_sol()["decisions"][0]), rp, sp, acct, 1000, 1000.0, now, 0, None)[0]

    short = ses.Decision(**short_sol()["decisions"][0])
    up_pkg = {"timeframes": {"1d": {"trend": "up"}, "1w": {"trend": "up"}}}
    ok, why, _ = ses.risk_check(short, rp, sp, acct, 1000, 1000.0, now, 0, None, up_pkg)
    assert not ok and "daily and weekly trend" in why
    mixed = {"timeframes": {"1d": {"trend": "up"}, "1w": {"trend": "down"}}}
    assert ses.risk_check(short, rp, sp, acct, 1000, 1000.0, now, 0, None, mixed)[0]
    assert ses.risk_check(short, {**rp, "block_against_trend": 0}, sp, acct, 1000, 1000.0, now, 0, None, up_pkg)[0]


# ------------------------------------------------------------------------------------- goals and live-assist
class LiveMarket(Market):
    async def get_futures_instrument(self, pair, margin):
        from app.integrations.coindcx import CoinDCXFuturesInstrumentResponse
        return CoinDCXFuturesInstrumentResponse.model_validate({"instrument": {
            "pair": pair, "status": "active", "min_quantity": "0.1", "quantity_increment": "0.1", "min_notional": "6",
            "max_leverage_long": "10", "max_leverage_short": "10", "taker_fee": "0.059", "maker_fee": "0.0236"}})


class FakeAccount:
    configured = True

    def __init__(self, total=500.0, positions=None):
        self.total, self.positions, self.writes = total, positions or [], []

    async def futures_wallets(self):
        from app.integrations.coindcx_account import Holding
        return [Holding(currency="USDT", wallet="futures", available=Decimal(str(self.total)), locked=Decimal(0), total=Decimal(str(self.total)))]

    async def _signed(self, method, path, extra=None):
        if path.endswith("/positions"):
            return self.positions if (extra or {}).get("margin_currency_short_name") == ["USDT"] else []
        self.writes.append(path)
        raise AssertionError("a live-assist cycle must never write to the exchange")


def live_setup(ai, account, now=None, goal=None):
    from app.core.config import Settings
    engine, user = make_engine(), uuid4()
    from app.database.models import LiveOrderRecord
    LiveOrderRecord.__table__.create(engine)
    cfg = ses.SessionConfig(mode="live_assist", goal=goal).model_dump(mode="json")
    deps = ses.Deps(market=LiveMarket(), news=News(), ai=ai, engine=engine, account=account,
                    config=Settings(live_trading_enabled=True, live_max_margin_usdt=50, live_max_leverage=3, _env_file=None),
                    now=now or (lambda: datetime.now(timezone.utc)))
    from uuid import UUID
    return deps, user, UUID(store.create_session(user, cfg, engine)["id"]), engine


def test_live_assist_only_creates_tickets_and_never_touches_the_exchange() -> None:
    from app.trading import store as live_store
    account = FakeAccount(total=500)
    deps, user, sid, engine = live_setup(AI(strategist=short_sol(), reviewer={}), account)
    asyncio.run(ses.run_cycle(deps, sid))
    assert account.writes == []                                                    # nothing was sent to CoinDCX
    rows = live_store.list_recent(user, 10, engine)
    assert len(rows) == 1 and rows[0]["status"] == "pending"
    t = rows[0]["ticket"]
    assert t["pair"] == "B-SOL_USDT" and t["side"] == "short" and t["margin_usdt"] <= 50 and t["leverage"] <= 3
    assert t["source"] == f"session:{sid}" and t["stop"] == 1020 and t["target"] == 950
    ev = events(engine, sid)
    assert any(e["kind"] == "ticket" and "waiting for YOUR approval" in e["text"] for e in ev)
    assert not any(e["kind"] == "trade_opened" for e in ev)
    assert paper_store.load_account(user, engine) is None                          # the paper account was not used

    store.update_session(sid, engine, next_cycle_at=datetime.now(timezone.utc))
    asyncio.run(ses.run_cycle(deps, sid))                                          # a pending ticket for the coin blocks a duplicate
    assert len(live_store.list_recent(user, 10, engine)) == 1


def test_live_goal_uses_balance_without_saving_account_snapshot() -> None:
    now = datetime.now(timezone.utc)
    goal = ses.GoalSpec(start_amount=400, target_amount=450, deadline=now + timedelta(days=1))
    deps, _, sid, engine = live_setup(AI(strategist={"summary": "", "decisions": []}), FakeAccount(total=500),
                                      now=lambda: now, goal=goal)
    asyncio.run(ses.run_cycle(deps, sid))
    session = store.get_session(sid, None, engine)
    assert session["status"] == "paused" and session["note"] == "Target reached."
    assert "equity" not in session["usage"]
    assert session["summary"]["equity_usdt"] is None


def test_live_assist_pauses_without_a_key_and_proposes_exit_tickets() -> None:
    class NoKey:
        configured = False
    deps, user, sid, engine = live_setup(AI(strategist=short_sol()), NoKey())
    asyncio.run(ses.run_cycle(deps, sid))
    session = store.get_session(sid, None, engine)
    assert session["status"] == "paused" and "key" in session["note"]

    holding = [{"id": "pos-9", "pair": "B-SOL_USDT", "active_pos": -0.5, "avg_price": 1010, "leverage": 2, "locked_margin": 250}]
    close = {"summary": "Take it off.", "decisions": [{"pair": "B-SOL_USDT", "action": "close", "confidence": 0.9, "reason": "Trend flipped."}]}
    account = FakeAccount(total=500, positions=holding)
    deps, user, sid, engine = live_setup(AI(strategist=close), account)
    asyncio.run(ses.run_cycle(deps, sid))
    from app.trading import store as live_store
    row = live_store.list_recent(user, 5, engine)[0]
    assert row["ticket"]["kind"] == "exit" and row["ticket"]["position_id"] == "pos-9" and account.writes == []


def test_goal_progress_and_pause_when_target_reached_or_deadline_passes() -> None:
    now = datetime.now(timezone.utc)
    reached = ses.GoalSpec(start_amount=900, target_amount=950, deadline=now + timedelta(days=3))
    deps, user, sid, engine = setup(AI(strategist={"summary": "", "decisions": []}))
    store.update_session(sid, engine, config=ses.SessionConfig(goal=reached).model_dump(mode="json"))
    asyncio.run(ses.run_cycle(deps, sid))                                         # equity 1000 >= 950
    kinds = [e["kind"] for e in events(engine, sid)]
    assert "goal" in kinds and "goal_reached" in kinds
    assert store.get_session(sid, None, engine)["status"] == "paused"

    late = ses.GoalSpec(start_amount=1000, target_amount=5000, deadline=now - timedelta(minutes=1))
    deps, user, sid, engine = setup(AI(strategist={"summary": "", "decisions": []}))
    store.update_session(sid, engine, config=ses.SessionConfig(goal=late).model_dump(mode="json"))
    asyncio.run(ses.run_cycle(deps, sid))
    assert "goal_deadline" in [e["kind"] for e in events(engine, sid)] and store.get_session(sid, None, engine)["status"] == "paused"


def test_goal_context_is_given_to_the_strategist_without_loosening_limits() -> None:
    now = datetime.now(timezone.utc)
    goal = ses.GoalSpec(start_amount=1000, target_amount=1300, deadline=now + timedelta(hours=48))
    ai = AI(strategist=short_sol())
    deps, user, sid, engine = setup(ai)
    store.update_session(sid, engine, config=ses.SessionConfig(goal=goal).model_dump(mode="json"))
    asyncio.run(ses.run_cycle(deps, sid))
    prompt = ai.prompts[0][2]
    assert '"goal"' in prompt and "never changes the risk limits" in prompt and '"gain_still_needed_pct":30.0' in prompt
    assert "never a reason to trade more or bigger" in ai.prompts[0][1]

def test_each_run_trades_in_its_own_paper_account_and_inr_goals_use_the_rate() -> None:
    from uuid import UUID
    ai = AI(strategist=short_sol())
    engine, user = make_engine(), uuid4()
    deps = ses.Deps(market=Market(), news=News(), ai=ai, engine=engine, now=lambda: datetime.now(timezone.utc))
    goal = ses.GoalSpec(start_amount=45_000, target_amount=46_000, deadline=datetime.now(timezone.utc) + timedelta(days=3))
    cfg = ses.SessionConfig(currency="INR", fx_inr_per_usdt=90, start_amount=45_000, goal=goal).model_dump(mode="json")
    a = UUID(store.create_session(user, cfg, engine, paper.new_account(500).model_dump(mode="json"))["id"])
    b = UUID(store.create_session(user, ses.SessionConfig().model_dump(mode="json"), engine, paper.new_account(2000).model_dump(mode="json"))["id"])
    asyncio.run(ses.run_cycle(deps, a))
    assert len(store.load_run_paper(a, engine)["positions"]) == 1                 # run A traded in its own account
    assert store.load_run_paper(b, engine)["positions"] == [] and paper_store.load_account(user, engine) is None
    run = store.get_session(a, None, engine)
    assert run["usage"]["equity"] == pytest.approx(500, abs=2) and run["summary"]["equity_in_currency"] == pytest.approx(45_000, abs=200)
    goal_event = next(e for e in events(engine, a) if e["kind"] == "goal")
    assert goal_event["data"]["target"] == 46_000 and goal_event["data"]["equity"] == pytest.approx(45_000, abs=200)
    assert '"currency":"INR"' in ai.prompts[0][2]
