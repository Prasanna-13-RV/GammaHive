from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import DateTime, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.types import TypeDecorator

from app.core.auth import AuthenticatedUser, get_current_user
from app.database.models import ManualExecutionRecord
from app.main import app
from app.options.executions import ExecutionCreate, list_executions, save_execution


def execution(**changes) -> ExecutionCreate:
    now = datetime.now(timezone.utc)
    values = {
        "exchange": "CoinDCX", "instrument": "manual-contract", "underlying": "BTC",
        "option_type": "call", "side": "buy", "strike": "100", "expiry": now + timedelta(days=30),
        "premium": "2.345678901234567891", "quantity": "1", "multiplier": "0.01",
        "fees": "0", "quote_currency": "USD", "fee_currency": "USD",
        "executed_at": now - timedelta(minutes=5), "confirmed_executed": True,
    }
    values.update(changes)
    return ExecutionCreate(**values)


class SQLiteUTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None else None


def test_execution_storage_is_scoped_to_owner(monkeypatch) -> None:
    for name in ("expiry", "executed_at", "recorded_at"):
        monkeypatch.setattr(ManualExecutionRecord.__table__.c[name], "type", SQLiteUTCDateTime())
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE manual_executions ("
            "id CHAR(32) PRIMARY KEY, user_id CHAR(32) NOT NULL, "
            "exchange VARCHAR(60), instrument VARCHAR(80), underlying VARCHAR(30), "
            "option_type VARCHAR(4), side VARCHAR(4), strike NUMERIC(38,18), expiry DATETIME, "
            "premium NUMERIC(38,18), quantity NUMERIC(38,18), multiplier NUMERIC(38,18), "
            "fees NUMERIC(38,18), quote_currency VARCHAR(20), fee_currency VARCHAR(20), "
            "executed_at DATETIME, recorded_at DATETIME)"
        ))
    owner, other = uuid4(), uuid4()
    created = save_execution(owner, execution(), engine)
    assert created.source == "manual"
    records = list_executions(owner, engine)
    assert len(records) == 1
    assert records[0].id == created.id
    assert records[0].quantity == Decimal("1")
    assert list_executions(other, engine) == []


@pytest.mark.parametrize("changes", [
    {"confirmed_executed": False}, {"confirmed_executed": 1}, {"quantity": "0"},
    {"fees": "-1"}, {"premium": "NaN"}, {"side": "approve"},
    {"strike": "100000000000000000000"}, {"premium": "0.1234567890123456789"},
    {"executed_at": datetime(2026, 1, 1)},
    {"expiry": datetime(2020, 1, 1, tzinfo=timezone.utc)},
])
def test_invalid_or_unconfirmed_execution_is_rejected(changes) -> None:
    with pytest.raises(ValidationError):
        execution(**changes)


def test_execution_preserves_decimal_input() -> None:
    data = execution(premium="0.123456789012345678")
    assert data.premium == Decimal("0.123456789012345678")
    assert data.model_dump(mode="json")["premium"] == "0.123456789012345678"


def test_future_execution_is_rejected_before_storage() -> None:
    with pytest.raises(ValidationError, match="future"):
        execution(executed_at=datetime.now(timezone.utc) + timedelta(days=1))


def test_execution_endpoint_requires_auth_and_confirmation() -> None:
    data = execution().model_dump(mode="json")
    data["confirmed_executed"] = False
    with TestClient(app) as client:
        assert client.post("/api/v1/manual-executions", json=data).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        try:
            response = client.post("/api/v1/manual-executions", json=data)
        finally:
            app.dependency_overrides.pop(get_current_user)
    assert response.status_code == 422


def test_execution_endpoint_uses_verified_owner_and_reports_storage_failure(monkeypatch) -> None:
    from app.api.routes import executions

    owner = uuid4()
    received = []

    def fail_save(user_id, data):
        received.append((user_id, data))
        raise OperationalError("sensitive connection details", {}, Exception())

    monkeypatch.setattr(executions, "save_execution", fail_save)
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/manual-executions", json=execution().model_dump(mode="json"))
    finally:
        app.dependency_overrides.pop(get_current_user)
    assert received[0][0] == owner
    assert response.status_code == 503
    assert response.json() == {"detail": "Execution record could not be saved."}
