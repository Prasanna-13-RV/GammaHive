import asyncio
from unittest.mock import AsyncMock

import pytest
from google.genai import errors, types
from pydantic import BaseModel

from app.ai.gemini import GeminiProvider
from app.ai.providers import GenerationRequest, ProviderError


class Output(BaseModel):
    summary: str


class StubClient:
    def __init__(self, response):
        self.models = type("Models", (), {})()
        self.models.generate_content = AsyncMock(return_value=response)


def response(text: str, reason=types.FinishReason.STOP):
    return types.GenerateContentResponse(candidates=[
        types.Candidate(
            content=types.Content(parts=[types.Part(text=text)]),
            finish_reason=reason,
        )
    ])


def test_gemini_validates_structured_output_without_enabling_tools() -> None:
    async def run() -> None:
        client = StubClient(response('{"summary":"uncertain"}'))
        result = await GeminiProvider(client).generate_structured(
            GenerationRequest(model="test-model", prompt="Analyze"), Output
        )
        assert result.summary == "uncertain"
        config = client.models.generate_content.call_args.kwargs["config"]
        assert config.response_mime_type == "application/json"
        assert config.response_schema is Output
        assert config.automatic_function_calling.disable is True

    asyncio.run(run())


@pytest.mark.parametrize("value", [
    response('{"summary":3}'),
    response('{"summary":"partial"}', types.FinishReason.MAX_TOKENS),
    response(""),
])
def test_gemini_rejects_invalid_or_incomplete_responses(value) -> None:
    async def run() -> None:
        with pytest.raises(ProviderError):
            await GeminiProvider(StubClient(value)).generate_structured(
                GenerationRequest(model="test", prompt="Analyze"), Output
            )

    asyncio.run(run())


def test_gemini_rate_limit_does_not_expose_provider_error_contents() -> None:
    async def run() -> None:
        client = StubClient(None)
        client.models.generate_content.side_effect = errors.APIError(429, {"message": "secret"})
        with pytest.raises(ProviderError, match="HTTP 429") as error:
            await GeminiProvider(client).generate(GenerationRequest(model="test", prompt="Analyze"))
        assert "secret" not in str(error.value)

    asyncio.run(run())


def test_gemini_model_discovery() -> None:
    async def run() -> None:
        async def models():
            yield types.Model(name="models/example")

        client = StubClient(None)
        client.models.list = AsyncMock(return_value=models())
        assert await GeminiProvider(client).get_models() == ["example"]

    asyncio.run(run())


def test_completion_reports_tokens_but_not_a_dollar_cost() -> None:
    async def run() -> None:
        value = response("review")
        value.usage_metadata = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=12, candidates_token_count=7)
        client = StubClient(value)
        result = await GeminiProvider(client).complete(model="gemini-example", system="role", prompt="analyze")
        assert result.text == "review"
        assert (result.input_tokens, result.output_tokens) == (12, 7)
        assert result.cost_known is False
        assert client.models.generate_content.call_args.kwargs["config"].system_instruction == "role"

    asyncio.run(run())
