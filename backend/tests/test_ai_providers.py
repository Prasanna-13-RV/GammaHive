import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.ai.ollama import MAX_RESPONSE_BYTES, OllamaProvider
from app.ai.claude_cli import ClaudeCLIProvider
from app.ai.copilot_cli import CopilotCLIProvider
from app.ai.providers import GenerationRequest, ProviderError
from app.api.routes.ai import get_claude_provider, get_copilot_provider, get_gemini_provider, get_ollama_provider
from app.core.auth import AuthenticatedUser, get_current_user
from app.main import app


class Analysis(BaseModel):
    summary: str
    confidence: float


def test_ollama_lists_models_and_validates_structured_output() -> None:
    async def run() -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            assert request.url.host == "127.0.0.1"
            if request.url.path == "/api/tags":
                return httpx.Response(200, json={"models": [{"name": "local-model"}]})
            assert request.url.path == "/api/generate"
            import json

            body = json.loads(request.content)
            assert body["stream"] is False
            assert body["format"]["properties"]["summary"]["type"] == "string"
            assert body["options"]["num_ctx"] == 1024
            return httpx.Response(
                200, json={"response": '{"summary":"uncertain","confidence":0.4}', "done": True}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            provider = OllamaProvider(http)
            assert await provider.get_models() == ["local-model"]
            result = await provider.generate_structured(
                GenerationRequest(model="local-model", prompt="Analyze", context_length=1024),
                Analysis,
            )
            assert result == Analysis(summary="uncertain", confidence=0.4)

    asyncio.run(run())


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"response": '{"summary":2}', "done": True}),
        httpx.Response(200, json={"response": "{}", "done": False}),
        httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1)),
        httpx.Response(404),
        httpx.Response(302, headers={"Location": "https://example.com"}),
    ],
)
def test_ollama_rejects_bad_or_incomplete_responses(response: httpx.Response) -> None:
    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: response), follow_redirects=True
        ) as http:
            with pytest.raises(ProviderError):
                await OllamaProvider(http).generate_structured(
                    GenerationRequest(model="model", prompt="Analyze"), Analysis
                )

    asyncio.run(run())


def test_ollama_timeout_is_reported() -> None:
    async def run() -> None:
        def respond(_: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout")

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            with pytest.raises(ProviderError, match="timed out"):
                await OllamaProvider(http).get_models()

    asyncio.run(run())


def test_models_endpoint_requires_auth_and_exposes_provider_failure() -> None:
    class Unavailable:
        async def get_models(self) -> list[str]:
            raise ProviderError("Ollama is unavailable on localhost.")

    with TestClient(app) as client:
        assert client.get("/api/v1/ai/ollama/models").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        app.dependency_overrides[get_ollama_provider] = lambda: Unavailable()
        try:
            response = client.get("/api/v1/ai/ollama/models")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_ollama_provider)
    assert response.status_code == 503
    assert response.json()["detail"] == "Ollama is unavailable on localhost."


def test_unconfigured_gemini_is_not_silently_reported_as_connected() -> None:
    with TestClient(app) as client:
        assert client.get("/api/v1/ai/gemini/models").status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        app.dependency_overrides[get_gemini_provider] = lambda: None
        try:
            response = client.get("/api/v1/ai/gemini/models")
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_gemini_provider)
    assert response.status_code == 503
    assert response.json()["detail"] == "Gemini is not configured."


@pytest.mark.parametrize("name,dependency", [("claude", get_claude_provider), ("copilot", get_copilot_provider)])
def test_cli_status_checks_once(name, dependency) -> None:
    class Provider:
        calls = 0

        async def status(self):
            self.calls += 1
            return {"version": "test", "logged_in": True}

    provider = Provider()
    with TestClient(app) as client:
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        app.dependency_overrides[dependency] = lambda: provider
        try:
            response = client.get(f"/api/v1/ai/{name}/models")
        finally:
            app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["models"]
    assert provider.calls == 1


@pytest.mark.parametrize("provider_type", [ClaudeCLIProvider, CopilotCLIProvider])
def test_cli_status_reports_failed_version(monkeypatch, provider_type) -> None:
    from subprocess import CompletedProcess

    provider = provider_type()
    monkeypatch.setattr(provider, "_run", lambda *args: CompletedProcess(args, 1, "", ""))
    with pytest.raises(ProviderError, match="version check failed"):
        asyncio.run(provider.status())
