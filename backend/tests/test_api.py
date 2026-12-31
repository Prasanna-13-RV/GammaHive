from fastapi.testclient import TestClient

import app.core.auth as auth
from app.core.config import Settings
from app.main import app

client = TestClient(app)


def test_health_endpoint_reports_backend_only() -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "gammahive-backend"}


def test_identity_endpoint_requires_authentication() -> None:
    response = client.get("/api/v1/me")

    assert response.status_code == 401


def test_identity_endpoint_fails_closed_when_auth_is_unconfigured(monkeypatch) -> None:
    monkeypatch.setattr(auth, "get_settings", lambda: Settings(supabase_url=None))
    response = client.get("/api/v1/me", headers={"Authorization": "Bearer invalid"})

    assert response.status_code == 503
