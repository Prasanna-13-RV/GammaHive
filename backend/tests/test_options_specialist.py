from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.agents.options import assess_manual_option
from app.core.auth import AuthenticatedUser, get_current_user
from app.main import app
from test_options_analytics import NOW, option


def test_specialist_labels_manual_source_and_stale_observation() -> None:
    result = assess_manual_option(option(), NOW + timedelta(minutes=6))
    assert result.status == "partial"
    assert result.evidence[0].observed_at == NOW
    assert result.evidence[0].source == "User-supplied manual inputs"
    assert result.payload.analytics.stale
    assert any("unverified" in finding or "not independently verified" in finding for finding in result.payload.findings)
    assert any("five minutes" in finding for finding in result.payload.findings)


def test_specialist_endpoint_requires_auth_and_is_not_approval() -> None:
    now = datetime.now(timezone.utc)
    data = option(observed_at=now - timedelta(minutes=1),
                  expiry=now + timedelta(days=365)).model_dump(mode="json")
    with TestClient(app) as client:
        assert client.post("/api/v1/agents/options/manual", json=data).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        try:
            response = client.post("/api/v1/agents/options/manual", json=data)
        finally:
            app.dependency_overrides.pop(get_current_user)
    assert response.status_code == 200
    assert response.json()["status"] == "partial"
    assert response.json()["sender_agent"] == "options_specialist"
    assert any("not assessed" in item for item in response.json()["payload"]["findings"])
