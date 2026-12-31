import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.agents.news import NewsError, NewsMessage
from app.agents.orchestrator import ResearchRun, run_research
from app.agents.portfolio import summarize_activity
from app.api.routes import agents as agent_routes
from app.api.routes.agents import get_news_client
from app.api.routes.coindcx import get_account_client, get_coindcx_client
from app.integrations.coindcx_account import CoinDCXAccountClient
from app.core.auth import AuthenticatedUser, get_current_user
from app.integrations.coindcx import CoinDCXCandle, CoinDCXError
from app.main import app
from test_options_analytics import option


def bars(interval: str) -> list[CoinDCXCandle]:
    now = datetime.now(timezone.utc)
    step = timedelta(hours=1) if interval == "1h" else timedelta(days=1)
    return [
        CoinDCXCandle(
            open=1000 + i, high=1002 + i, low=998 + i, close=1000 + i, volume=10,
            time=int((now - (80 - i) * step).timestamp() * 1000),
        )
        for i in range(80)
    ]


def test_orchestrator_runs_independent_tasks_concurrently() -> None:
    async def run() -> None:
        started = 0
        all_started = asyncio.Event()

        async def rendezvous():
            nonlocal started
            started += 1
            if started == 3:
                all_started.set()
            await asyncio.wait_for(all_started.wait(), timeout=1)

        class Market:
            async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
                await rendezvous()
                return bars(interval)

        class News:
            async def get_news(self, pair, now):
                await rendezvous()
                return NewsMessage(
                    message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(),
                    instrument=pair, timestamp=now, evidence=[], payload={"summary": "No articles"},
                )

        result = await run_research("B-BTC_USDT", Market(), News())
        assert result.status == "completed"
        assert len(result.messages) == 8  # + verdict + quant
        assert all(m.conversation_id == result.conversation_id for m in result.messages)
        critic = result.messages[-1]
        assert critic.sender_agent == "critic"
        assert set(critic.payload.reviewed_message_ids) == {m.message_id for m in result.messages[:-1]}
        assert any("No news evidence" in finding for finding in critic.payload.findings)
        strategy = next(m for m in result.messages if m.sender_agent == "strategy")
        regime = next(m for m in result.messages if m.sender_agent == "regime")
        assert strategy.payload.source_message_ids == [regime.message_id]
        assert len(strategy.payload.hypotheses) == 3
        assert all(item.backtest_status == "not_tested" for item in strategy.payload.hypotheses)
        assert any("overfit" in finding for finding in critic.payload.findings)
        restored = ResearchRun.model_validate(result.model_dump(mode="json"))
        assert restored.messages[-1].sender_agent == "critic"
        assert restored.messages[-1].payload == critic.payload

    asyncio.run(run())


def test_orchestrator_exposes_partial_failures() -> None:
    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            if interval == "1d":
                raise CoinDCXError("market unavailable")
            return bars(interval)

    class News:
        async def get_news(self, pair, now):
            raise NewsError("news unavailable")

    result = asyncio.run(run_research("B-BTC_USDT", Market(), News()))
    assert result.status == "partial"
    assert set(result.errors) == {"technical_1d", "news", "regime"}
    assert len(result.messages) == 4  # + verdict
    assert any("technical_1d" in finding for finding in result.messages[-1].payload.findings)
    strategy = next(m for m in result.messages if m.sender_agent == "strategy")
    assert strategy.status == "partial"
    assert strategy.payload.hypotheses == []


def test_orchestrator_reports_partial_news_sources() -> None:
    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            return bars(interval)

    class News:
        async def get_news(self, pair, now):
            return NewsMessage(
                message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(),
                instrument=pair, timestamp=now, evidence=[], status="partial",
                payload={"feed_errors": "Federal Reserve: feed unavailable"},
            )

    result = asyncio.run(run_research("B-BTC_USDT", Market(), News()))
    assert result.status == "partial"
    assert result.errors["news"] == "Federal Reserve: feed unavailable"


def test_research_api_requires_auth_and_reports_total_failure() -> None:
    class Market:
        async def get_spot_candles(self, *args):
            raise CoinDCXError("market unavailable")

    class News:
        async def get_news(self, *args):
            raise NewsError("news unavailable")

    with TestClient(app) as client:
        assert client.post("/api/v1/agents/research/B-BTC_USDT").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        app.dependency_overrides[get_coindcx_client] = lambda: Market()
        app.dependency_overrides[get_account_client] = lambda: CoinDCXAccountClient(None, None, None)  # never use real keys in tests
        app.dependency_overrides[get_news_client] = lambda: News()
        try:
            response = client.post("/api/v1/agents/research/B-BTC_USDT")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)
            app.dependency_overrides.pop(get_news_client)
    assert response.status_code == 503
    assert "news" in response.json()["detail"]


def test_research_succeeds_without_saving_results(monkeypatch) -> None:
    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            return bars(interval)

    class News:
        async def get_news(self, pair, now):
            raise NewsError("news unavailable")

    def fail_save(*args):
        raise OperationalError("redacted", None, Exception("connection failed"))

    monkeypatch.setattr(agent_routes, "save_run", fail_save, raising=False)
    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        app.dependency_overrides[get_coindcx_client] = lambda: Market()
        app.dependency_overrides[get_account_client] = lambda: CoinDCXAccountClient(None, None, None)  # never use real keys in tests
        app.dependency_overrides[get_news_client] = lambda: News()
        try:
            response = client.post("/api/v1/agents/research/B-BTC_USDT")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)
            app.dependency_overrides.pop(get_news_client)
    assert response.status_code == 200


def test_history_uses_the_authenticated_user_id(monkeypatch) -> None:
    owner = uuid4()
    called = []

    def history(user_id):
        called.append(user_id)
        return []

    monkeypatch.setattr(agent_routes, "list_runs", history)
    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
        try:
            response = client.get("/api/v1/agents/research")
        finally:
            app.dependency_overrides.pop(get_current_user)
    assert response.status_code == 200
    assert called == [owner]


def test_research_api_does_not_store_market_results(monkeypatch) -> None:
    owner = uuid4()
    saved = []

    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            return bars(interval)

    class News:
        async def get_news(self, pair, now):
            raise NewsError("news unavailable")

    monkeypatch.setattr(agent_routes, "save_run", lambda user_id, run: saved.append((user_id, run)), raising=False)
    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
        app.dependency_overrides[get_coindcx_client] = lambda: Market()
        app.dependency_overrides[get_account_client] = lambda: CoinDCXAccountClient(None, None, None)  # never use real keys in tests
        app.dependency_overrides[get_news_client] = lambda: News()
        try:
            response = client.post("/api/v1/agents/research/B-BTC_USDT")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)
            app.dependency_overrides.pop(get_news_client)
    assert response.status_code == 200
    assert response.json()["status"] == "partial"
    assert saved == []


def test_research_includes_opted_in_user_evidence_and_reviews_it(monkeypatch) -> None:
    owner = uuid4()
    now = datetime.now(timezone.utc)
    calls = []
    saved = []

    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            return bars(interval)

    class News:
        async def get_news(self, pair, timestamp):
            return NewsMessage(
                message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(),
                instrument=pair, timestamp=timestamp, evidence=[], payload={"summary": "No articles"},
            )

    monkeypatch.setattr(agent_routes, "portfolio_activity", lambda user_id: (
        calls.append(user_id) or summarize_activity([], now)
    ))
    monkeypatch.setattr(agent_routes, "save_run", lambda user_id, run: saved.append((user_id, run)), raising=False)
    manual = option(underlying="BTC", observed_at=now - timedelta(minutes=6),
                    expiry=now + timedelta(days=30)).model_dump(mode="json")
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
    app.dependency_overrides[get_coindcx_client] = lambda: Market()
    app.dependency_overrides[get_account_client] = lambda: CoinDCXAccountClient(None, None, None)  # never use real keys in tests
    app.dependency_overrides[get_news_client] = lambda: News()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/agents/research/B-BTC_USDT", json={
                "include_portfolio": True, "manual_option": manual,
            })
            assert response.status_code == 200
            result = ResearchRun.model_validate(response.json())
            assert result.status == "partial"
            assert calls == [owner]
            assert saved == []
            assert all(message.conversation_id == result.conversation_id for message in result.messages)
            portfolio = next(message for message in result.messages if message.sender_agent == "portfolio")
            options = next(message for message in result.messages if message.sender_agent == "options_specialist")
            critic = result.messages[-1]
            assert portfolio.payload.record_count == 0
            assert portfolio.evidence == []
            assert options.payload.analytics.stale
            assert {portfolio.message_id, options.message_id} <= set(critic.payload.reviewed_message_ids)
            assert any("stale" in finding for finding in critic.payload.findings)
            assert ResearchRun.model_validate(result.model_dump(mode="json")) == result

            manual["underlying"] = "ETH"
            assert client.post("/api/v1/agents/research/B-BTC_USDT", json={"manual_option": manual}).status_code == 422
            assert calls == [owner]
    finally:
        app.dependency_overrides.pop(get_current_user)
        app.dependency_overrides.pop(get_coindcx_client)
        app.dependency_overrides.pop(get_news_client)


def test_research_does_not_silently_drop_requested_portfolio_failure(monkeypatch) -> None:
    def fail_portfolio(user_id):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(agent_routes, "portfolio_activity", fail_portfolio)
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
    app.dependency_overrides[get_coindcx_client] = lambda: object()
    app.dependency_overrides[get_news_client] = lambda: object()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/agents/research/B-BTC_USDT", json={"include_portfolio": True})
        assert response.status_code == 503
        assert response.json()["detail"] == "Portfolio activity is unavailable."
    finally:
        app.dependency_overrides.pop(get_current_user)
        app.dependency_overrides.pop(get_coindcx_client)
        app.dependency_overrides.pop(get_news_client)


def test_inr_budget_is_converted_to_usdt_at_the_live_rate(monkeypatch) -> None:
    async def rate(_market):
        return 90.0
    monkeypatch.setattr(agent_routes.live, "usdt_per_inr_rate", rate)
    inr = agent_routes.ResearchInputs(budget=45_000, budget_currency="INR")
    assert asyncio.run(agent_routes._budget_usdt(inr, None)) == (500.0, 90.0)
    usdt = agent_routes.ResearchInputs(budget=500)
    assert asyncio.run(agent_routes._budget_usdt(usdt, None)) == (500, None)
