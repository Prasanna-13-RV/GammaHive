import json
from datetime import datetime, timezone
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.database import supabase_http
from app.options import executions
from app.risk import workflow
from app.team import store as team
from app.team import supabase_store as team_http
from app.trading import store as trading
from test_execution_import import fields
from test_proposals import draft
from test_risk_officer import limits


@pytest.fixture
def https_mode(monkeypatch):
    settings = Settings(database_provider="supabase_https", _env_file=None)
    monkeypatch.setattr(supabase_http, "get_settings", lambda: settings)


def _session(owner, sid):
    return {"id": str(sid), "user_id": str(owner), "status": "stopped", "config": {}, "usage": {},
            "cycles": 0, "created_at": "2026-01-01T00:00:00+00:00", "last_cycle_at": None,
            "next_cycle_at": None, "note": None, "paper_state": None}


def test_session_queries_filter_by_authenticated_owner(https_mode, monkeypatch):
    owner, other, sid = uuid4(), uuid4(), uuid4()
    seen = []

    def handle(request):
        seen.append(request)
        assert request.url.params["user_id"] in (f"eq.{owner}", f"eq.{other}")
        return httpx.Response(200, json=[_session(owner, sid)] if request.url.params["user_id"] == f"eq.{owner}" else [])

    client = supabase_http.SupabaseHTTP("https://project.supabase.co", "secret", httpx.MockTransport(handle))
    monkeypatch.setattr(team_http, "get_supabase_http", lambda: client)
    try:
        assert team.list_sessions(owner)[0]["id"] == str(sid)
        assert team.list_sessions(other) == []
        assert team.get_session(sid, other) is None
        assert len(seen) == 3
    finally:
        client.close()


def test_ticket_claim_is_one_conditional_owner_scoped_request(https_mode, monkeypatch):
    owner, other, tid = uuid4(), uuid4(), uuid4()
    state = {"id": str(tid), "user_id": str(owner), "status": "pending", "ticket": {}, "result": None,
             "created_at": datetime.now(timezone.utc).isoformat(), "decided_at": None}

    def handle(request):
        params = request.url.params
        if params["user_id"] != f"eq.{owner}":
            return httpx.Response(200, json=[])
        if request.method == "PATCH":
            assert params["id"] == f"eq.{tid}" and params["status"] == "eq.pending"
            if state["status"] != "pending":
                return httpx.Response(200, json=[])
            state.update(json.loads(request.content))
        return httpx.Response(200, json=[state.copy()])

    client = supabase_http.SupabaseHTTP("https://project.supabase.co", "secret", httpx.MockTransport(handle))
    monkeypatch.setattr(trading, "get_supabase_http", lambda: client)
    try:
        with pytest.raises(LookupError):
            trading.claim(other, tid)
        assert trading.claim(owner, tid)["status"] == "placing"
        with pytest.raises(ValueError, match="already placing"):
            trading.claim(owner, tid)
    finally:
        client.close()


def test_http_errors_never_fall_back_to_local_storage(https_mode, monkeypatch):
    client = supabase_http.SupabaseHTTP(
        "https://project.supabase.co", "secret",
        httpx.MockTransport(lambda _: httpx.Response(403, text="private details")),
    )
    monkeypatch.setattr(team_http, "get_supabase_http", lambda: client)
    try:
        with pytest.raises(supabase_http.SupabaseStorageError, match="HTTP 403") as error:
            team.list_sessions(uuid4())
        assert "private details" not in str(error.value)
    finally:
        client.close()


def test_execution_import_is_one_batch_and_preserves_decimal_precision(https_mode, monkeypatch):
    owner = uuid4()
    requests = []

    def handle(request):
        requests.append(request)
        assert request.url.params["select"].find("premium::text") >= 0
        payload = json.loads(request.content)
        assert len(payload) == 2 and all(row["user_id"] == str(owner) for row in payload)
        return httpx.Response(201, json=payload)

    client = supabase_http.SupabaseHTTP("https://project.supabase.co", "secret", httpx.MockTransport(handle))
    monkeypatch.setattr(executions, "get_supabase_http", lambda: client)
    batch = executions.ExecutionImport(rows=[fields(premium="0.123456789012345678"), fields(instrument="other")],
                                       confirmed_executed=True)
    try:
        result = executions.save_import(owner, batch)
        assert len(requests) == 1
        assert str(result[0].premium) == "0.123456789012345678"
    finally:
        client.close()


def test_risk_assessment_retries_changed_settings_and_remains_blocked(https_mode, monkeypatch):
    owner, proposal_id = uuid4(), uuid4()
    now = datetime.now(timezone.utc).isoformat()
    proposal = {"id": str(proposal_id), "user_id": str(owner), "details": draft().model_dump(mode="json"),
                "status": "DRAFT", "last_assessment": None, "created_at": now, "updated_at": now}
    settings = {"user_id": str(owner), "limits": limits().model_dump(mode="json"), "paused": False, "updated_at": now}
    calls = []

    def handle(request):
        if request.method == "GET":
            assert request.url.params["user_id"] == f"eq.{owner}"
            return httpx.Response(200, json=[proposal] if request.url.path.endswith("trade_proposals") else [settings])
        payload = json.loads(request.content)
        assert payload["p_user"] == str(owner) and payload["p_proposal"] == str(proposal_id)
        assert payload["p_expected_settings"] == {"limits": settings["limits"], "paused": False}
        assert payload["p_assessment"]["result"]["decision"] == "blocked"
        calls.append(payload)
        if len(calls) == 1:
            return httpx.Response(200, json="retry")
        return httpx.Response(200, json={**proposal, "last_assessment": payload["p_assessment"]})

    client = supabase_http.SupabaseHTTP("https://project.supabase.co", "secret", httpx.MockTransport(handle))
    monkeypatch.setattr(workflow, "get_supabase_http", lambda: client)
    try:
        assert workflow.evaluate_proposal(owner, proposal_id).last_assessment.result.decision == "blocked"
        assert len(calls) == 2
    finally:
        client.close()
