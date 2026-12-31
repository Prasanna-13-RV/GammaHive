import asyncio
import time

import httpx
from contextlib import asynccontextmanager
from uuid import UUID
from google import genai
from google.genai import errors, types
from google.genai.client import AsyncClient
from pydantic import ValidationError

from app.ai.providers import AIProvider, GenerationRequest, ProviderError, ResponseModel
from app.ai.claude_cli import CLIResult
from app.integrations import gemini_credentials
from starlette.concurrency import run_in_threadpool

MAX_TEXT_LENGTH = 100_000
# Google returns 5xx when a model is briefly overloaded; 429 (quota) is deliberately not retried.
RETRY = types.HttpRetryOptions(attempts=4, initial_delay=2, max_delay=8, http_status_codes=[500, 502, 503, 504])
CONNECT_ERROR = "Could not connect to Gemini. Check the backend's network, proxy or TLS certificates."


class GeminiProvider(AIProvider):
    def __init__(self, client: AsyncClient) -> None:
        self._client = client
        self._limit = asyncio.Semaphore(2)

    async def get_models(self) -> list[str]:
        try:
            async with self._limit, asyncio.timeout(20):
                pager = await self._client.models.list(config={"page_size": 100})
                names: list[str] = []
                async for model in pager:
                    if model.name:
                        names.append(model.name.removeprefix("models/"))
                    if len(names) >= 100:
                        break
                return names
        except TimeoutError as error:
            raise ProviderError("Gemini model discovery timed out.") from error
        except errors.APIError as error:
            raise ProviderError(f"Gemini returned HTTP {error.code}.") from error
        except httpx.ConnectError as error:
            raise ProviderError(CONNECT_ERROR) from error
        except httpx.HTTPError as error:
            raise ProviderError("Gemini is unavailable.") from error

    async def _generate_response(self, request: GenerationRequest, schema: type | None = None, system: str | None = None):
        options = types.GenerateContentConfig(
            temperature=request.temperature,
            max_output_tokens=4096,
            response_mime_type="application/json" if schema else None,
            response_schema=schema,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            system_instruction=system,
            http_options=types.HttpOptions(retry_options=RETRY),
        )
        try:
            async with self._limit, asyncio.timeout(60):
                response = await self._client.models.generate_content(
                    model=request.model, contents=request.prompt, config=options
                )
            text = response.text
        except TimeoutError as error:
            raise ProviderError("Gemini generation timed out.") from error
        except errors.APIError as error:
            hint = " Quota or rate limit reached for this model; try a Flash-Lite model or check Google AI Studio." if error.code == 429 else ""
            raise ProviderError(f"Gemini returned HTTP {error.code}.{hint}") from error
        except httpx.ConnectError as error:
            raise ProviderError(CONNECT_ERROR) from error
        except httpx.HTTPError as error:
            raise ProviderError("Gemini is unavailable.") from error
        except ValueError as error:
            raise ProviderError("Gemini returned an invalid response.") from error
        if not text or len(text) > MAX_TEXT_LENGTH:
            raise ProviderError("Gemini returned empty or oversized output.")
        if not response.candidates or response.candidates[0].finish_reason != types.FinishReason.STOP:
            raise ProviderError("Gemini generation did not finish normally.")
        return response

    async def _generate(self, request: GenerationRequest, schema: type | None = None) -> str:
        response = await self._generate_response(request, schema)
        return response.text

    async def complete(self, *, model: str, system: str, prompt: str) -> CLIResult:
        start = time.perf_counter()
        try:
            request = GenerationRequest(model=model, prompt=prompt)
        except ValidationError as error:
            raise ProviderError("Gemini request is too large or invalid.") from error
        response = await self._generate_response(request, system=system)
        metadata = response.usage_metadata
        return CLIResult(text=response.text, cost_usd=0.0,
                         input_tokens=metadata.prompt_token_count or 0 if metadata else 0,
                         output_tokens=metadata.candidates_token_count or 0 if metadata else 0,
                         duration_ms=int((time.perf_counter() - start) * 1000), model=model, cost_known=False)

    async def generate(self, request: GenerationRequest) -> str:
        return await self._generate(request)

    async def generate_structured(
        self, request: GenerationRequest, response_model: type[ResponseModel]
    ) -> ResponseModel:
        text = await self._generate(request, response_model)
        try:
            return response_model.model_validate_json(text)
        except ValidationError as error:
            raise ProviderError("Gemini returned invalid structured output.") from error


@asynccontextmanager
async def gemini_for_user(user: UUID):
    try:
        key = await run_in_threadpool(gemini_credentials.load, user)
    except RuntimeError as error:
        raise ProviderError("Gemini credential storage is unavailable.") from error
    if key is None:
        raise ProviderError("No Gemini API key is saved for this user.")
    client = genai.Client(api_key=key.get_secret_value(), vertexai=False,
                          http_options=types.HttpOptions(timeout=60000, retry_options={"attempts": 1})).aio
    try:
        yield GeminiProvider(client)
    finally:
        await client.aclose()
