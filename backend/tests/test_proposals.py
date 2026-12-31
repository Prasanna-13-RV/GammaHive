from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.api.routes import trading
from app.core.auth import AuthenticatedUser, get_current_user
from app.main import app
from app.risk.workflow import (
    ProposalCancelled, ProposalCreate, ProposalNotFound, RiskSettingsInput,
    cancel_proposal, create_proposal, evaluate_proposal, list_proposals, read_settings, save_settings,
)
from test_risk_officer import limits


@pytest.fixture
def engine():
    db = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with db.begin() as connection:
        connection.execute(text(
            "CREATE TABLE risk_settings (user_id CHAR(32) PRIMARY KEY, limits JSON NOT NULL, "
            "paused BOOLEAN NOT NULL, updated_at DATETIME NOT NULL)"
        ))
        connection.execute(text(
            "CREATE TABLE trade_proposals (id CHAR(32) PRIMARY KEY, user_id CHAR(32) NOT NULL, "
            "details JSON NOT NULL, status VARCHAR(32) NOT NULL CHECK (status IN ('DRAFT', 'USER_CANCELLED')), "
            "last_assessment JSON, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
        ))
    yield db
    db.dispose()


def draft(**changes) -> ProposalCreate:
    data = {
        "exchange": "CoinDCX", "instrument": "user-contract", "underlying": "BTC",
        "option_type": "call", "side": "buy", "strike": "100", "quantity": "1",
        "multiplier": "0.01", "estimated_premium": "2", "quote_currency": "USDT",
        "expiry": datetime.now(timezone.utc) + timedelta(days=30), "rationale": "Research hypothesis",
    }
    data.update(changes)
    return ProposalCreate(**data)


def test_proposals_are_user_scoped_and_unverified_facts_block(engine) -> None:
    owner, other = uuid4(), uuid4()
    created = create_proposal(owner, draft(), engine)
    assert created.status == "DRAFT"
    assert list_proposals(other, engine) == []
    with pytest.raises(ProposalNotFound):
        evaluate_proposal(other, created.id, engine)
    assert read_settings(owner, engine) is None
    save_settings(owner, RiskSettingsInput(limits=limits(), paused=False), engine)
    assert read_settings(other, engine) is None
    checked = evaluate_proposal(owner, created.id, engine)
    assert checked.status == "DRAFT"
    assert checked.last_assessment is not None
    assert checked.last_assessment.result.decision == "blocked"
    statuses = {check.code: check.status for check in checked.last_assessment.result.checks}
    assert statuses["verified_data"] == "fail"
    assert statuses["trade_loss"] == "unknown"
    assert statuses["expiry"] == "unknown"
    assert checked.last_assessment.settings is not None
    assert cancel_proposal(owner, created.id, engine).status == "USER_CANCELLED"
    assert cancel_proposal(owner, created.id, engine).status == "USER_CANCELLED"
    with pytest.raises(ProposalCancelled):
        evaluate_proposal(owner, created.id, engine)


def test_api_never_accepts_client_risk_facts_or_promotes_drafts(engine, monkeypatch) -> None:
    owner = uuid4()
    monkeypatch.setattr(trading, "create_proposal", lambda user_id, data: create_proposal(user_id, data, engine))
    monkeypatch.setattr(trading, "evaluate_proposal", lambda user_id, item_id: evaluate_proposal(user_id, item_id, engine))
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
    try:
        with TestClient(app) as client:
            data = draft().model_dump(mode="json")
            invalid = client.post("/api/v1/trading/proposals", json={**data, "status": "READY_FOR_REVIEW"})
            assert invalid.status_code == 422
            response = client.post("/api/v1/trading/proposals", json=data)
            assert response.status_code == 201
            item_id = response.json()["id"]
            checked = client.post(f"/api/v1/trading/proposals/{item_id}/evaluate", json={"verified": True})
            assert checked.status_code == 200
            assert checked.json()["status"] == "DRAFT"
            assert checked.json()["last_assessment"]["result"]["decision"] == "blocked"
            assert client.post(f"/api/v1/trading/proposals/{item_id}/approve").status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user)
