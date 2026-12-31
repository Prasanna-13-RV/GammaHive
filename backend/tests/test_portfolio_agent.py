from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.agents.portfolio import MAX_EXECUTIONS, portfolio_activity, summarize_activity
from app.api.routes import agents
from app.core.auth import AuthenticatedUser, get_current_user
from app.database.models import ManualExecutionRecord
from app.main import app
from app.options.executions import ExecutionCreate, ExecutionRead, save_execution
from test_manual_executions import SQLiteUTCDateTime

NOW = datetime.now(timezone.utc)


def execution(**changes) -> ExecutionRead:
    data = {
        "id": uuid4(), "exchange": "CoinDCX", "instrument": "contract", "underlying": "BTC",
        "option_type": "call", "side": "buy", "strike": Decimal("100"),
        "expiry": NOW + timedelta(days=30), "premium": Decimal("2"), "quantity": Decimal("1"),
        "multiplier": Decimal("0.01"), "fees": Decimal("0"), "quote_currency": "USDT",
        "fee_currency": "USDT", "executed_at": NOW - timedelta(minutes=5), "recorded_at": NOW,
    }
    data.update(changes)
    return ExecutionRead(**data)


def test_summary_uses_exact_quantities_and_separate_contract_terms() -> None:
    large = Decimal("99999999999999999999.999999999999999999")
    first = execution(quantity=large)
    second = execution(quantity=large)
    third = execution(side="sell", quantity=Decimal("1"))
    other = execution(strike=Decimal("101"))
    report = summarize_activity([first, second, third, other], NOW)
    groups = {item.strike: item for item in report.reported_flows}
    assert groups[Decimal("100")].net_reported_quantity == Decimal("199999999999999999998.999999999999999998")
    assert set(groups[Decimal("100")].execution_ids) == {first.id, second.id, third.id}
    assert groups[Decimal("101")].record_count == 1
    assert report.status == "partial"
    assert any("not reconciled positions" in text for text in report.limitations)


def test_too_many_records_do_not_produce_partial_net_position() -> None:
    report = summarize_activity([execution()] * (MAX_EXECUTIONS + 1), NOW)
    assert report.status == "unavailable"
    assert report.record_count is None
    assert report.reported_flows == []


def test_portfolio_query_filters_owner(monkeypatch) -> None:
    for name in ("expiry", "executed_at", "recorded_at"):
        monkeypatch.setattr(ManualExecutionRecord.__table__.c[name], "type", SQLiteUTCDateTime())
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE manual_executions (id CHAR(32) PRIMARY KEY, user_id CHAR(32) NOT NULL, "
            "exchange VARCHAR(60), instrument VARCHAR(80), underlying VARCHAR(30), option_type VARCHAR(4), "
            "side VARCHAR(4), strike NUMERIC(38,18), expiry DATETIME, premium NUMERIC(38,18), "
            "quantity NUMERIC(38,18), multiplier NUMERIC(38,18), fees NUMERIC(38,18), "
            "quote_currency VARCHAR(20), fee_currency VARCHAR(20), executed_at DATETIME, recorded_at DATETIME)"
        ))
    owner, other = uuid4(), uuid4()
    item = execution()
    data = ExecutionCreate(**item.model_dump(exclude={"id", "recorded_at", "source"}), confirmed_executed=True)
    saved = save_execution(owner, data, engine)
    assert portfolio_activity(owner, engine).reported_flows[0].execution_ids == [saved.id]
    assert portfolio_activity(other, engine).record_count == 0
    engine.dispose()


def test_portfolio_api_uses_authenticated_user(monkeypatch) -> None:
    owner = uuid4()
    received = []
    monkeypatch.setattr(agents, "portfolio_activity", lambda user_id: (
        received.append(user_id) or summarize_activity([], NOW)
    ))
    with TestClient(app) as client:
        assert client.get("/api/v1/agents/portfolio").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
        try:
            response = client.get("/api/v1/agents/portfolio")
        finally:
            app.dependency_overrides.pop(get_current_user)
    assert response.status_code == 200
    assert received == [owner]
