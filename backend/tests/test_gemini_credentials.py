import asyncio
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.ai.gemini import gemini_for_user
from app.ai.providers import ProviderError
from app.core.auth import AuthenticatedUser, get_current_user
from app.database.supabase_http import SupabaseStorageError
from app.integrations import coindcx_credentials, gemini_credentials
from app.main import app


def test_ciphertext_is_bound_to_user_and_revision(monkeypatch):
    user, other = uuid4(), uuid4()
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(coindcx_credentials, "get_settings", lambda: SimpleNamespace(
        coindcx_encryption_key=coindcx_credentials.SecretStr(key)))
    state = {}

    def request(method, name, **kwargs):
        payload = kwargs["payload"]
        if name == "gammahive_gemini_store":
            assert "private-gemini-key" not in repr(payload)
            state.update(ciphertext=payload["p_ciphertext"], revision=payload["p_revision"])
        else:
            return dict(state)

    monkeypatch.setattr(gemini_credentials, "get_supabase_http", lambda: SimpleNamespace(request=request))
    gemini_credentials.save(user, "private-gemini-key")
    assert gemini_credentials.load(user).get_secret_value() == "private-gemini-key"
    with pytest.raises(SupabaseStorageError):
        gemini_credentials.load(other)
    state["revision"] = str(uuid4())
    with pytest.raises(SupabaseStorageError):
        gemini_credentials.load(user)


def test_gemini_settings_require_password_and_keep_users_separate(monkeypatch):
    owner, other = uuid4(), uuid4()
    stored = {}
    monkeypatch.setattr(gemini_credentials, "configured", lambda user: user in stored)
    monkeypatch.setattr(gemini_credentials, "save", lambda user, key: stored.update({user: key}))
    monkeypatch.setattr(gemini_credentials, "delete", lambda user: stored.pop(user, None))
    try:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
        with TestClient(app) as client:
            assert client.put("/api/v1/settings/gemini", json={"api_key": "private-key"}).status_code == 403
            assert client.delete("/api/v1/settings/gemini").status_code == 403
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(owner), password_authenticated_at=int(time.time()))
            result = client.put("/api/v1/settings/gemini", json={"api_key": "private-key"})
            assert result.json() == {"configured": True}
            assert result.headers["cache-control"] == "no-store" and "private-key" not in result.text
            assert client.put("/api/v1/settings/gemini", json={"api_key": "bad\nkey"}).status_code == 422
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(other), password_authenticated_at=int(time.time()))
            assert client.get("/api/v1/settings/gemini").json() == {"configured": False}
            assert client.delete("/api/v1/settings/gemini").json() == {"configured": False}
            assert stored == {owner: "private-key"}
    finally:
        app.dependency_overrides.clear()


def test_missing_user_key_does_not_fall_back_to_environment(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-fallback")
    monkeypatch.setattr(gemini_credentials, "load", lambda user: None)

    async def check():
        with pytest.raises(ProviderError, match="No Gemini API key"):
            async with gemini_for_user(uuid4()):
                pass

    asyncio.run(check())
