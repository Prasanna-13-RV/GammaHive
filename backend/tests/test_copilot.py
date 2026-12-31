import json

from app.ai.copilot_cli import parse_events
from app.ai.router import AIRouter


def stream(*events) -> str:
    return "\n".join(json.dumps(e) for e in events)


def test_parse_events_takes_final_answer_and_usage() -> None:
    out = stream(
        {"type": "session.start", "data": {}},
        {"type": "assistant.message", "data": {"content": "thinking", "toolRequests": [{"x": 1}], "outputTokens": 5}},
        {"type": "assistant.message", "data": {"content": '{"ok": true}', "outputTokens": 7}},
        {"type": "session.usage_checkpoint", "data": {"totalPremiumRequests": 1.0}},
        {"type": "result"},
    ) + "\nnot json at all"
    assert parse_events(out) == ('{"ok": true}', 7, 1.0)
    assert parse_events("") == ("", 0, 0.0)


def test_router_rejects_unknown_provider() -> None:
    import asyncio
    import pytest
    from app.ai.providers import ProviderError

    with pytest.raises(ProviderError):
        asyncio.run(AIRouter().complete(provider="skynet", model="x", system="s", prompt="p"))
    assert "Unknown" in asyncio.run(AIRouter().check("skynet"))


def test_shared_host_cli_providers_disabled_by_default(monkeypatch) -> None:
    import asyncio
    import pytest
    from app.ai.providers import ProviderError
    from app.core.config import Settings

    monkeypatch.setattr("app.ai.router.get_settings", lambda: Settings(allow_shared_cli_providers=False))
    for provider in ("claude_cli", "copilot_cli"):
        assert "disabled" in asyncio.run(AIRouter().check(provider))
        with pytest.raises(ProviderError, match="disabled"):
            asyncio.run(AIRouter().complete(provider=provider, model="x", system="s", prompt="p"))


def test_shared_cli_test_endpoints_are_disabled(monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException
    from app.api.routes.ai import get_claude_provider, get_copilot_provider
    from app.core.config import Settings

    monkeypatch.setattr("app.api.routes.ai.get_settings", lambda: Settings(allow_shared_cli_providers=False))
    for dependency in (get_claude_provider, get_copilot_provider):
        with pytest.raises(HTTPException) as error:
            dependency(None)
        assert error.value.status_code == 503
