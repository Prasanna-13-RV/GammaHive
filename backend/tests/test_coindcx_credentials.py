import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.core.auth as auth
from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import Settings
from app.database.supabase_http import SupabaseStorageError
from app.integrations import coindcx_credentials as credentials
from app.main import app
from app.team import advisor
from app.team import session as sessions


def test_credential_settings_require_recent_password_and_are_user_scoped(monkeypatch):
    stored = {}
    owner, other = uuid4(), uuid4()
    monkeypatch.setattr(credentials, "credentials_configured", lambda user: user in stored)
    monkeypatch.setattr(credentials, "save_credentials", lambda user, key, secret: stored.update({user: (key, secret)}))
    monkeypatch.setattr(credentials, "delete_credentials", lambda user: stored.pop(user, None))
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
    try:
        with TestClient(app) as client:
            data = {"api_key": "test-key", "api_secret": "test-secret"}
            assert client.get("/api/v1/settings/coindcx").json() == {"configured": False}
            assert client.put("/api/v1/settings/coindcx", json=data).status_code == 403
            assert client.delete("/api/v1/settings/coindcx").status_code == 403
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(owner), password_authenticated_at=int(time.time()))
            saved = client.put("/api/v1/settings/coindcx", json=data)
            assert saved.status_code == 200 and saved.json() == {"configured": True}
            assert saved.headers["cache-control"] == "no-store"
            assert "test-key" not in saved.text and "test-secret" not in saved.text
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(other), password_authenticated_at=int(time.time()))
            assert client.get("/api/v1/settings/coindcx").json() == {"configured": False}
            assert client.delete("/api/v1/settings/coindcx").json() == {"configured": False}
            assert owner in stored
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(owner), password_authenticated_at=int(time.time()) - 301)
            assert client.delete("/api/v1/settings/coindcx").status_code == 403
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(owner), password_authenticated_at=int(time.time()))
            assert client.delete("/api/v1/settings/coindcx").json() == {"configured": False}
            assert owner not in stored
    finally:
        app.dependency_overrides.clear()


def test_connection_test_uses_entered_or_owner_saved_credentials_without_leaking_errors(monkeypatch):
    from app.api.routes import settings
    from app.integrations.coindcx import CoinDCXError

    owner = uuid4()
    seen = []
    saved = credentials.CoinDCXCredentials(credentials.SecretStr("stored-key"),
                                           credentials.SecretStr("stored-secret"), uuid4())
    monkeypatch.setattr(credentials, "load_credentials", lambda user: saved if user == owner else None)

    class Account:
        def __init__(self, http, key, secret):
            seen.append((key, secret))

        async def spot_balances(self):
            if seen[-1][0] == "bad-key":
                raise CoinDCXError("private-provider-details")
            return []

    monkeypatch.setattr(settings, "CoinDCXAccountClient", Account)
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
    try:
        with TestClient(app) as client:
            assert client.post("/api/v1/settings/coindcx/test", json={}).status_code == 403
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(owner), password_authenticated_at=int(time.time()))
            assert client.post("/api/v1/settings/coindcx/test", json={}).json() == {"connected": True}
            assert seen[-1] == ("stored-key", "stored-secret")
            assert client.post("/api/v1/settings/coindcx/test",
                               json={"api_key": "new-key", "api_secret": "new-secret"}).status_code == 200
            assert seen[-1] == ("new-key", "new-secret")
            result = client.post("/api/v1/settings/coindcx/test",
                                 json={"api_key": "bad-key", "api_secret": "private-secret"})
            assert result.status_code == 502
            assert "private" not in result.text and "bad-key" not in result.text
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(uuid4()), password_authenticated_at=int(time.time()))
            assert client.post("/api/v1/settings/coindcx/test", json={}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_invalid_credential_input_is_not_echoed(monkeypatch):
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id=str(uuid4()), password_authenticated_at=int(time.time()))
    try:
        with TestClient(app) as client:
            response = client.put("/api/v1/settings/coindcx", json={"api_key": "secret\nvalue", "api_secret": "x"})
            assert response.status_code == 422 and "secret" not in response.text.lower().replace("api key or secret", "")
            assert client.put("/api/v1/settings/coindcx", content=b"x" * 4097).status_code == 413
    finally:
        app.dependency_overrides.clear()


def test_reveal_requires_recent_password_and_returns_only_owners_credentials(monkeypatch):
    owner, other = uuid4(), uuid4()
    value = credentials.CoinDCXCredentials(credentials.SecretStr("owner-key"),
                                         credentials.SecretStr("owner-secret"), uuid4())
    monkeypatch.setattr(credentials, "load_credentials", lambda user: value if user == owner else None)
    try:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
        with TestClient(app) as client:
            assert client.post("/api/v1/settings/coindcx").status_code == 403
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(owner), password_authenticated_at=int(time.time()) - 301)
            assert client.post("/api/v1/settings/coindcx").status_code == 403
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(other), password_authenticated_at=int(time.time()))
            assert client.post("/api/v1/settings/coindcx").status_code == 404
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=str(owner), password_authenticated_at=int(time.time()))
            response = client.post("/api/v1/settings/coindcx")
            assert response.status_code == 200
            assert response.json() == {"api_key": "owner-key", "api_secret": "owner-secret"}
            assert response.headers["cache-control"] == "no-store"
    finally:
        app.dependency_overrides.clear()


def test_verified_authentication_method_controls_recent_password(monkeypatch):
    secret = "local-test-secret-with-at-least-32-bytes"
    settings = Settings(supabase_url="https://project.supabase.co", supabase_jwt_secret=secret,
                        database_provider="supabase", _env_file=None)
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(auth, "ensure_local_user", lambda *_: None)
    now = int(time.time())
    base = {"sub": str(uuid4()), "aud": "authenticated", "iss": settings.jwt_issuer, "exp": now + 60}
    password = jwt.encode({**base, "amr": [{"method": "password", "timestamp": now}]}, secret, algorithm="HS256")
    oauth = jwt.encode({**base, "amr": [{"method": "oauth", "timestamp": now}]}, secret, algorithm="HS256")
    stored = credentials.CoinDCXCredentials(credentials.SecretStr("key"), credentials.SecretStr("secret"), uuid4())
    monkeypatch.setattr(credentials, "load_credentials", lambda *_: stored)
    with TestClient(app) as client:
        for token, expected in ((password, 200), (oauth, 403)):
            monkeypatch.setattr(credentials, "save_credentials", lambda *_: None)
            response = client.put("/api/v1/settings/coindcx", headers={"Authorization": f"Bearer {token}"},
                                  json={"api_key": "key", "api_secret": "secret"})
            assert response.status_code == expected
            response = client.post("/api/v1/settings/coindcx", headers={"Authorization": f"Bearer {token}"})
            assert response.status_code == expected


def test_account_clients_use_only_the_requested_users_credentials(monkeypatch):
    owner, other = uuid4(), uuid4()
    first = credentials.CoinDCXCredentials(credentials.SecretStr("key-one"), credentials.SecretStr("secret-one"), uuid4())
    second = credentials.CoinDCXCredentials(credentials.SecretStr("key-two"), credentials.SecretStr("secret-two"), uuid4())
    monkeypatch.setattr(credentials, "load_credentials", lambda user: {owner: first, other: second}.get(user))
    seen = []

    async def handler(request):
        seen.append(request.headers["x-auth-apikey"])
        return httpx.Response(200, json=[])

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            a, b = await asyncio.gather(credentials.account_for_user(http, owner), credentials.account_for_user(http, other))
            await asyncio.gather(a.spot_balances(), b.spot_balances())
            missing = await credentials.account_for_user(http, uuid4())
            assert not missing.configured
    asyncio.run(check())
    assert set(seen) == {"key-one", "key-two"}


@pytest.mark.parametrize("value", [
    {"key": "key", "secret": "secret"},
    {"key": "", "secret": "secret", "revision": str(uuid4())},
    {"key": "key", "secret": None, "revision": str(uuid4())},
    {"key": "key", "secret": "secret", "revision": "invalid"},
    [],
])
def test_incomplete_encrypted_credentials_fail_closed(monkeypatch, value):
    monkeypatch.setattr(credentials, "get_supabase_http",
                        lambda: SimpleNamespace(request=lambda *args, **kwargs: value))
    with pytest.raises(SupabaseStorageError, match="unavailable"):
        credentials.load_credentials(uuid4())


def test_supabase_receives_only_ciphertext_and_binding_is_checked(monkeypatch):
    user, other = uuid4(), uuid4()
    encryption_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setattr(credentials, "get_settings", lambda: SimpleNamespace(
        coindcx_encryption_key=credentials.SecretStr(encryption_key)))
    state = {}

    def request(method, name, **kwargs):
        payload = kwargs["payload"]
        if name == "gammahive_coindcx_store":
            state.update(ciphertext=payload["p_ciphertext"], revision=payload["p_revision"])
            assert "test-api-key" not in repr(payload) and "test-api-secret" not in repr(payload)
        else:
            return dict(state)

    monkeypatch.setattr(credentials, "get_supabase_http",
                        lambda: SimpleNamespace(request=request))
    credentials.save_credentials(user, "test-api-key", "test-api-secret")
    first = credentials.load_credentials(user)
    assert first.key.get_secret_value() == "test-api-key"
    assert first.secret.get_secret_value() == "test-api-secret"
    with pytest.raises(SupabaseStorageError, match="unavailable"):
        credentials.load_credentials(other)
    state["revision"] = str(uuid4())
    with pytest.raises(SupabaseStorageError, match="unavailable"):
        credentials.load_credentials(user)
    credentials.save_credentials(user, "test-api-key", "test-api-secret")
    assert credentials.load_credentials(user).revision != first.revision
    monkeypatch.setattr(credentials, "get_settings", lambda: SimpleNamespace(
        coindcx_encryption_key=credentials.SecretStr(Fernet.generate_key().decode("ascii"))))
    with pytest.raises(SupabaseStorageError, match="unavailable"):
        credentials.load_credentials(user)
    monkeypatch.setattr(credentials, "get_settings", lambda: SimpleNamespace(
        coindcx_encryption_key=credentials.SecretStr(encryption_key)))
    state["ciphertext"] = ("A" if state["ciphertext"][0] != "A" else "B") + state["ciphertext"][1:]
    with pytest.raises(SupabaseStorageError, match="unavailable"):
        credentials.load_credentials(user)


@pytest.mark.parametrize("key", [None, "invalid", "not-ascii-\u2603"])
def test_encryption_key_must_be_configured_and_valid(monkeypatch, key):
    monkeypatch.setattr(credentials, "get_settings", lambda: SimpleNamespace(
        coindcx_encryption_key=credentials.SecretStr(key) if key else None))
    with pytest.raises(SupabaseStorageError, match="encryption key"):
        credentials.save_credentials(uuid4(), "key", "secret")


def test_credential_storage_failure_does_not_expose_secrets(monkeypatch, caplog):
    def fail(*args):
        raise SupabaseStorageError("sensitive upstream message")

    monkeypatch.setattr(credentials, "save_credentials", fail)
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id=str(uuid4()), password_authenticated_at=int(time.time()))
    try:
        with TestClient(app) as client:
            response = client.put("/api/v1/settings/coindcx",
                                  json={"api_key": "test-key", "api_secret": "test-secret"})
        assert response.status_code == 503
        assert "test-key" not in response.text and "test-secret" not in response.text
        assert "sensitive upstream message" not in response.text and "sensitive upstream message" not in caplog.text
    finally:
        app.dependency_overrides.clear()


def test_advisor_cache_does_not_cross_user_or_credential_revision():
    user, other, old_revision, new_revision = uuid4(), uuid4(), uuid4(), uuid4()
    report = advisor.AdvisorReport(generated_at=datetime.now(timezone.utc), status="connected")
    agents = {
        "advisor": SimpleNamespace(effective=lambda: {"refresh_minutes": 5}),
        "risk": SimpleNamespace(effective=lambda: {}),
    }
    deps = SimpleNamespace(account=SimpleNamespace(configured=False, credential_revision=new_revision))
    advisor._cache[user] = (time.time(), old_revision, report)
    try:
        assert asyncio.run(advisor.review(deps, user, agents)).status == "not_configured"
        assert asyncio.run(advisor.review(deps, other, agents)).status == "not_configured"
        deps.account.credential_revision = old_revision
        assert asyncio.run(advisor.review(deps, user, agents)) is report
    finally:
        advisor._cache.pop(user, None)


def test_live_runner_loads_credentials_for_session_owner(monkeypatch):
    owner, session_id = uuid4(), uuid4()
    seen = []
    updates = []

    async def load(user):
        seen.append(user)
        return SimpleNamespace(configured=False)

    async def add(*args, **kwargs):
        pass

    monkeypatch.setattr(sessions.store, "get_session", lambda *_: {"status": "running"})
    monkeypatch.setattr(sessions.store, "update_session", lambda *args, **kwargs: updates.append(kwargs))
    monkeypatch.setattr(sessions.store, "prune_events", lambda *_: None)
    deps = sessions.Deps(market=None, news=None, ai=None, account_loader=load, config=object())
    asyncio.run(sessions._live_cycle(deps, session_id, {"cycles": 0}, sessions.SessionConfig(mode="live_assist"),
                                    SimpleNamespace(add=add), {}, datetime.now(timezone.utc), owner))
    assert seen == [owner]
    assert updates[0]["status"] == "paused"
