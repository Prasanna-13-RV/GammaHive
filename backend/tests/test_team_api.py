import io
import zipfile
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.ai.claude_cli import CLIResult
from app.ai.providers import ProviderError
from app.core.auth import AuthenticatedUser, get_current_user
from app.main import app
from app.team import agent_files as af
from app.team import store
from test_session import make_engine


class FakeClaude:
    def __init__(self, logged_in=True):
        self.logged_in = logged_in

    async def check(self, provider):
        return None if self.logged_in else "The Claude CLI is installed but not logged in. Run `claude` once and sign in."


def client_for(monkeypatch, logged_in=True):
    engine = make_engine()
    monkeypatch.setattr(store, "get_engine", lambda: engine)
    user = AuthenticatedUser(id=str(uuid4()), email="t@example.com")
    app.dependency_overrides[get_current_user] = lambda: user
    c = TestClient(app)
    c.__enter__()
    app.state.ai = FakeClaude(logged_in)
    return c, engine


def test_export_edit_import_roundtrip_and_validation(monkeypatch) -> None:
    c, _ = client_for(monkeypatch)
    try:
        agents = c.get("/api/v1/team/agents").json()
        assert {a["id"] for a in agents} == {"scout", "strategist", "risk", "trader", "reviewer", "advisor"}
        exported = c.get("/api/v1/team/agents/risk/export")
        assert exported.headers["content-disposition"].endswith('"risk.md"') and exported.text.startswith("---\nid: risk")

        edited = exported.text.replace("max_leverage: 3.0", "max_leverage: 2.0")
        assert "max_leverage: 2.0" in edited
        ok = c.post("/api/v1/team/agents/import", json={"content": edited})
        assert ok.status_code == 200 and ok.json()["params"]["max_leverage"] == 2
        assert c.get("/api/v1/team/agents/risk/export").text.count("max_leverage: 2.0") == 1   # the app now uses the file

        too_high = exported.text.replace("max_leverage: 3.0", "max_leverage: 50")
        bad = c.post("/api/v1/team/agents/import", json={"content": too_high})
        assert bad.status_code == 422 and "between 1 and 5" in bad.json()["detail"]
        assert c.post("/api/v1/team/agents/import", json={"content": "hello"}).status_code == 422
        assert c.get("/api/v1/team/agents/nope/export").status_code == 404

        archive = zipfile.ZipFile(io.BytesIO(c.get("/api/v1/team/export").content))
        assert sorted(archive.namelist()) == ["advisor.md", "reviewer.md", "risk.md", "scout.md", "strategist.md", "trader.md"]
        assert c.post("/api/v1/team/agents/risk/reset").json()["params"]["max_leverage"] == 3
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_session_lifecycle_and_ownership(monkeypatch) -> None:
    c, engine = client_for(monkeypatch)
    try:
        created = c.post("/api/v1/sessions", json={"interval_minutes": 5, "pinned": ["sol", "bad symbol!"]})
        assert created.status_code == 201 and created.json()["config"]["pinned"] == ["SOL"]
        sid = created.json()["id"]
        assert created.json()["summary"]["own_paper_account"] and created.json()["summary"]["starting_usdt"] == 1000
        assert c.post("/api/v1/sessions", json={"interval_minutes": 3}).status_code == 422
        assert c.post(f"/api/v1/sessions/{sid}/pause").status_code == 200
        assert c.get(f"/api/v1/sessions/{sid}").json()["status"] == "paused"
        assert c.post(f"/api/v1/sessions/{sid}/run-now").status_code == 409          # must resume first
        assert c.post(f"/api/v1/sessions/{sid}/resume").status_code == 200
        events = c.get(f"/api/v1/sessions/{sid}/events").json()
        assert [e["text"] for e in events][:1] == ["Session paused."]
        assert c.get(f"/api/v1/sessions/{sid}/paper").json()["equity"] == 1000
        assert c.post(f"/api/v1/sessions/{sid}/stop").status_code == 200
        assert c.post(f"/api/v1/sessions/{sid}/resume").status_code == 409
        assert c.post(f"/api/v1/sessions/{sid}/explode").status_code == 404

        other = AuthenticatedUser(id=str(uuid4()), email="o@example.com")
        owner_override = app.dependency_overrides[get_current_user]
        app.dependency_overrides[get_current_user] = lambda: other
        assert c.get(f"/api/v1/sessions/{sid}").status_code == 404                    # not your session
        assert c.get(f"/api/v1/sessions/{sid}/paper").status_code == 404
        assert c.post(f"/api/v1/sessions/{sid}/stop").status_code == 404
        assert c.delete(f"/api/v1/sessions/{sid}").status_code == 404                 # cannot delete others' runs

        app.dependency_overrides[get_current_user] = owner_override
        assert c.delete(f"/api/v1/sessions/{sid}").json() == {"ok": True}
        assert c.get(f"/api/v1/sessions/{sid}").status_code == 404
        assert c.get(f"/api/v1/sessions/{sid}/events").status_code == 404
        assert store.list_events(UUID(sid), engine=engine) == []
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_edit_paused_run_keeps_other_configuration_and_checks_owner(monkeypatch) -> None:
    c, _ = client_for(monkeypatch)
    try:
        created = c.post("/api/v1/sessions", json={"name": "Before", "pinned": ["BTC"]}).json()
        sid = created["id"]
        url = f"/api/v1/sessions/{sid}/edit"
        edit = {"name": "After", "interval_minutes": 10, "max_ai_cost_usd": 3}
        assert c.post(url, json=edit).status_code == 409
        assert c.post(f"/api/v1/sessions/{sid}/pause").status_code == 200
        assert c.post(url, json={**edit, "interval_minutes": 3}).status_code == 422
        assert c.post(url, json={**edit, "pinned": ["ETH"]}).status_code == 422
        assert c.post(url, json=edit).status_code == 200
        current = c.get(f"/api/v1/sessions/{sid}").json()["config"]
        assert current == {**created["config"], **edit}
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        assert c.post(url, json=edit).status_code == 404
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_edit_detects_active_cycle_and_changed_status(monkeypatch) -> None:
    from types import SimpleNamespace

    c, _ = client_for(monkeypatch)
    runner = getattr(app.state, "runner", None)
    try:
        sid = c.post("/api/v1/sessions", json={}).json()["id"]
        c.post(f"/api/v1/sessions/{sid}/pause")
        app.state.runner = SimpleNamespace(active={UUID(sid)})
        edit = {"name": "New", "interval_minutes": 5, "max_ai_cost_usd": 2}
        assert c.post(f"/api/v1/sessions/{sid}/edit", json=edit).status_code == 409
        app.state.runner.active.clear()
        monkeypatch.setattr(store, "edit_paused_session", lambda *args: False)
        assert c.post(f"/api/v1/sessions/{sid}/edit", json=edit).status_code == 409
    finally:
        app.state.runner = runner
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_agent_model_check_calls_the_chosen_model_without_saving_it(monkeypatch) -> None:
    c, _ = client_for(monkeypatch)
    calls = []

    class AI:
        async def complete(self, **kwargs):
            calls.append(kwargs)
            if kwargs["model"] == "gemini-limited":
                raise ProviderError("Gemini returned HTTP 429.")
            return CLIResult(text="OK", cost_usd=0.0, input_tokens=1, output_tokens=1, duration_ms=1, model=kwargs["model"])

    try:
        app.state.ai = AI()
        url = "/api/v1/team/agents/reviewer/model/test"
        assert c.post(url, json={"provider": "gemini", "model": "gemini-ok"}).json() == {"model": "gemini-ok"}
        assert calls[0]["user_id"] is not None
        limited = c.post(url, json={"provider": "gemini", "model": "gemini-limited"})
        assert (limited.status_code, limited.json()["detail"]) == (503, "Gemini returned HTTP 429.")
        assert c.post("/api/v1/team/agents/risk/model/test", json={"provider": "gemini", "model": "gemini-ok"}).status_code == 404
        reviewer = next(a for a in c.get("/api/v1/team/agents").json() if a["id"] == "reviewer")
        assert reviewer["provider"] == "claude_cli"
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_agent_name_and_model_are_per_user_and_preserve_settings(monkeypatch) -> None:
    c, _ = client_for(monkeypatch)
    try:
        before = next(a for a in c.get("/api/v1/team/agents").json() if a["id"] == "strategist")
        assert c.post("/api/v1/team/agents/trader/name", json={"name": "Trader One"}).json()["name"] == "Trader One"
        assert c.post("/api/v1/team/agents/strategist/name", json={"name": "Nova"}).json()["name"] == "Nova"
        result = c.post("/api/v1/team/agents/strategist/model",
                        json={"provider": "gemini", "model": "gemini-example"})
        assert result.status_code == 200
        assert result.json()["name"] == "Nova" and result.json()["params"] == before["params"]
        assert c.post("/api/v1/team/agents/risk/model", json={"provider": "gemini", "model": "gemini-example"}).status_code == 404
        assert c.post("/api/v1/team/agents/strategist/model", json={"provider": "gemini", "model": "invalid"}).status_code == 422
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        other = next(a for a in c.get("/api/v1/team/agents").json() if a["id"] == "strategist")
        assert other["name"] == before["name"] and other["provider"] == before["provider"]
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_session_database_failure_does_not_assume_missing_migration(monkeypatch) -> None:
    c, _ = client_for(monkeypatch)

    def unavailable(*args, **kwargs):
        raise OperationalError("private connection", {}, Exception("connection failed"))

    monkeypatch.setattr(store, "list_sessions", unavailable)
    try:
        response = c.get("/api/v1/sessions")
        assert response.status_code == 503
        assert response.json()["detail"] == "Storage is unavailable. Check the database connection and migration status."
        assert "private connection" not in response.text
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_market_review_uses_owner_strategist_and_public_indicators_only(monkeypatch) -> None:
    from types import SimpleNamespace
    from app.api.routes import team as routes
    from app.integrations.coindcx import CoinDCXError

    c, engine = client_for(monkeypatch)
    user = app.dependency_overrides[get_current_user]()
    agent = af.default_file("strategist")
    agent.provider, agent.model = "copilot_cli", "auto"
    store.save_agent(UUID(user.id), agent, engine)

    class Market:
        async def get_spot_candles(self, pair, interval, limit, start, end):
            return [interval]

    class AI:
        async def complete(self, **kwargs):
            assert kwargs["provider"] == "copilot_cli" and kwargs["model"] == "auto"
            assert "BTC_USDT" in kwargs["prompt"] and user.email not in kwargs["prompt"]
            return SimpleNamespace(text='{"action":"wait","summary":"Mixed signals","timing":"Wait for confirmation","risks":["Volatility"]}', model="auto")

    app.dependency_overrides[routes.get_coindcx_client] = lambda: Market()
    monkeypatch.setattr(routes, "analyze_candles", lambda *args: SimpleNamespace(
        payload=SimpleNamespace(model_dump=lambda **kwargs: {"last_close": 10})))
    app.state.ai = AI()
    try:
        result = c.post("/api/v1/team/market-review", json={"coin": "BTC"})
        assert result.status_code == 200 and result.json()["review"]["action"] == "wait"
        assert result.json()["provider"] == "copilot_cli"
        assert c.post("/api/v1/team/market-review", json={"coin": "../BTC"}).status_code == 422

        class InvalidAI:
            async def complete(self, **kwargs):
                return SimpleNamespace(text='{"action":"guaranteed profit"}', model="auto")

        app.state.ai = InvalidAI()
        assert c.post("/api/v1/team/market-review", json={"coin": "BTC"}).status_code == 503

        class BadMarket:
            async def get_spot_candles(self, *args):
                raise CoinDCXError("not available")

        app.dependency_overrides[routes.get_coindcx_client] = lambda: BadMarket()
        assert c.post("/api/v1/team/market-review", json={"coin": "BTC"}).status_code == 503
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_many_runs_with_a_cap_and_one_real_run_per_wallet(monkeypatch) -> None:
    from app.api.routes import team as team_routes

    c, _ = client_for(monkeypatch)

    async def rate(_market):
        return 90.0
    monkeypatch.setattr(team_routes.live, "usdt_per_inr_rate", rate)
    try:
        inr = c.post("/api/v1/sessions", json={"currency": "INR", "start_amount": 45000, "name": "INR practice"})
        assert inr.status_code == 201
        assert inr.json()["config"]["fx_inr_per_usdt"] == 90 and inr.json()["summary"]["starting_usdt"] == 500
        assert inr.json()["summary"]["equity_in_currency"] == 45000
        live_usdt = c.post("/api/v1/sessions", json={"mode": "live_assist", "margin_currency": "USDT"})
        assert live_usdt.status_code == 201 and live_usdt.json()["summary"]["own_paper_account"] is False
        assert c.delete(f"/api/v1/sessions/{live_usdt.json()['id']}").status_code == 409   # real runs are kept
        clash = c.post("/api/v1/sessions", json={"mode": "live_assist", "margin_currency": "USDT"})
        assert clash.status_code == 409 and clash.json()["session_id"] == live_usdt.json()["id"]
        live_inr = c.post("/api/v1/sessions", json={"mode": "live_assist", "margin_currency": "INR"})
        assert live_inr.status_code == 201 and live_inr.json()["config"]["currency"] == "INR"
        assert c.post("/api/v1/sessions", json={}).status_code == 201
        assert c.post("/api/v1/sessions", json={}).status_code == 201
        full = c.post("/api/v1/sessions", json={})
        assert full.status_code == 409 and "5 active runs" in full.json()["detail"]
        assert c.post("/api/v1/sessions", json={"start_amount": 5}).status_code in (409, 422)
        runs = c.get("/api/v1/sessions").json()
        assert len(runs) == 5 and {r["config"]["name"] for r in runs} >= {"INR practice"}
        assert c.get("/api/v1/usage").json()["runs"] == 5
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_telemetry_does_not_expose_server_wide_activity(monkeypatch) -> None:
    from app.core.telemetry import TELEMETRY

    c, _ = client_for(monkeypatch)
    try:
        c.get("/api/v1/sessions")
        TELEMETRY.record_ai("claude_cli", "haiku", 120, 1000, 50, 0.02)
        after = c.get("/api/v1/telemetry").json()
        assert set(after) == {"saved_usage"}
        assert after["saved_usage"]["runs"] == 0
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def test_outbound_transport_records_host_without_query() -> None:
    import asyncio

    import httpx

    from app.core.telemetry import Telemetry, TelemetryTransport

    sink = Telemetry()
    inner = httpx.MockTransport(lambda request: httpx.Response(200, json={}))

    async def go():
        async with httpx.AsyncClient(transport=TelemetryTransport(inner, sink)) as client:
            await client.get("https://public.coindcx.com/market_data/candles?pair=B-BTC_USDT&secret=x")
    asyncio.run(go())
    row = sink.snapshot()["outbound"][0]
    assert row["to"] == "CoinDCX market data" and row["path"] == "/market_data/candles" and "secret" not in str(row)


def test_session_requires_a_logged_in_claude_cli(monkeypatch) -> None:
    c, _ = client_for(monkeypatch, logged_in=False)
    try:
        r = c.post("/api/v1/sessions", json={"interval_minutes": 5})
        assert r.status_code == 503 and "not logged in" in r.json()["detail"]
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def fake_report(rating: str):
    from app.team.goal import GoalReport
    ok = rating in ("realistic", "stretch")
    return GoalReport(rating=rating, headline="h", required_return_pct=160, required_per_day_pct=14, conservative_hit_rate=0.2,
                      best_combo_hit_rate=0.3, ruin_rate=0.1, typical_outcome_pct=1, worst_tenth_pct=-20, top=[], scenarios=[],
                      advice=["a"], realistic_target=5100, can_start=ok, can_practice=True, coins=["BTC"], windows=10, assumptions=[])


def test_goal_rules_for_paper_and_live_assist(monkeypatch) -> None:
    from app.paper import store as paper_store
    from app.team import goal as goal_engine

    c, engine = client_for(monkeypatch)
    monkeypatch.setattr(paper_store, "get_engine", lambda: engine)
    state = {"rating": "unrealistic"}

    async def fake_research(req, market):
        state["last_analysis_leverage"] = req.analysis_leverage
        return fake_report(state["rating"])
    monkeypatch.setattr(goal_engine, "research", fake_research)
    body = {"start_amount": 5000, "target_amount": 13000, "days": 7, "mode": "paper", "interval_minutes": 5}
    try:
        research = c.post("/api/v1/goals/research", json={k: body[k] for k in ("start_amount", "target_amount", "days")})
        assert research.status_code == 200 and research.json()["rating"] == "unrealistic"
        selected = c.post("/api/v1/goals/research", json={
            **{k: body[k] for k in ("start_amount", "target_amount", "days")}, "analysis_leverage": 100})
        assert selected.status_code == 200 and state["last_analysis_leverage"] == 100
        assert c.post("/api/v1/goals/research", json={"start_amount": 100, "target_amount": 50, "days": 3}).status_code == 422

        r = c.post("/api/v1/goals/start", json={**body, "analysis_leverage": 100})          # unrealistic, no acknowledgement
        assert r.status_code == 422 and "unrealistic" in r.json()["detail"]
        assert state["last_analysis_leverage"] is None
        live = c.post("/api/v1/goals/start", json={**body, "mode": "live_assist", "acknowledge_risk": True})
        assert live.status_code == 422 and "only offered" in live.json()["detail"]         # never for real money

        state["rating"] = "stretch"
        ok = c.post("/api/v1/goals/start", json={**body, "coins": ["btc", "eth", "sol", "abc", "def", "ghi"]})
        assert ok.status_code == 201
        run = ok.json()["session"]
        assert run["config"]["pinned"] == ["BTC", "ETH", "SOL", "ABC", "DEF", "GHI"]
        assert run["config"]["restrict_to_pinned"] is True
        goal = run["config"]["goal"]
        assert goal["target_amount"] == 13000 and goal["start_amount"] == 5000 and goal["rating"] == "stretch"
        assert run["summary"]["starting_usdt"] == 5000 and run["config"]["name"].startswith("5,000")
        from sqlalchemy.orm import Session as DbSession
        from app.database.models import PaperAccountRecord
        with DbSession(engine) as db:
            assert db.query(PaperAccountRecord).count() == 0                                # your manual paper account is untouched
        second = c.post("/api/v1/goals/start", json={**body, "target_amount": 6000})
        assert second.status_code == 201 and second.json()["session"]["id"] != run["id"]     # several goal runs at once

        async def outlook(req, market):
            assert req.target_amount is None
            return fake_outlook()
        monkeypatch.setattr(goal_engine, "research", outlook)
        no_goal = {"start_amount": 2000, "days": 7, "mode": "paper"}
        assert c.post("/api/v1/goals/research", json=no_goal).json()["kind"] == "outlook"
        market_led = c.post("/api/v1/goals/start", json=no_goal)
        assert market_led.status_code == 201
        cfg = market_led.json()["session"]["config"]
        assert cfg["goal"] is None and cfg["start_amount"] == 2000 and cfg["name"].startswith("Market-led")
    finally:
        c.__exit__(None, None, None)
        app.dependency_overrides.clear()


def fake_outlook():
    from app.team.goal import MarketOutlook
    return MarketOutlook(stance="mixed", headline="h", days=7, positive_rate=0.3, ruin_rate=0.05, typical_outcome_pct=1,
                         worst_tenth_pct=-8, best_tenth_pct=9, expected_amount=2020, trends=[], top=[], advice=["a"],
                         coins=["BTC"], windows=10, assumptions=[])
