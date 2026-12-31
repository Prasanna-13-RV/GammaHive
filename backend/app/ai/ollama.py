import json

import httpx
from pydantic import ValidationError

from app.ai.providers import AIProvider, GenerationRequest, ProviderError, ResponseModel

OLLAMA_URL = "http://127.0.0.1:11434"
MAX_RESPONSE_BYTES = 1_000_000


class OllamaProvider(AIProvider):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def _request(self, method: str, path: str, **kwargs: object) -> object:
        try:
            async with self._client.stream(
                method, f"{OLLAMA_URL}{path}", timeout=httpx.Timeout(120, connect=3),
                follow_redirects=False, **kwargs
            ) as response:
                if response.status_code == 404:
                    raise ProviderError("Ollama model or endpoint was not found.")
                if response.status_code != 200:
                    raise ProviderError(f"Ollama returned HTTP {response.status_code}.")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise ProviderError("Ollama response exceeded the size limit.")
            return json.loads(data)
        except httpx.TimeoutException as error:
            raise ProviderError("Ollama request timed out.") from error
        except httpx.RequestError as error:
            raise ProviderError("Ollama is unavailable on localhost.") from error
        except (ValueError, UnicodeDecodeError) as error:
            raise ProviderError("Ollama returned invalid JSON.") from error

    async def get_models(self) -> list[str]:
        data = await self._request("GET", "/api/tags")
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise ProviderError("Ollama returned an invalid model list.")
        models = data["models"]
        if any(not isinstance(model, dict) or not isinstance(model.get("name"), str) for model in models):
            raise ProviderError("Ollama returned an invalid model list.")
        return [model["name"] for model in models]

    async def _generate(self, request: GenerationRequest, output_format: object = None) -> str:
        body: dict[str, object] = {
            "model": request.model,
            "prompt": request.prompt,
            "stream": False,
            "options": {"temperature": request.temperature, "num_ctx": request.context_length},
        }
        if output_format is not None:
            body["format"] = output_format
        data = await self._request("POST", "/api/generate", json=body)
        if not isinstance(data, dict) or not isinstance(data.get("response"), str) or data.get("done") is not True:
            raise ProviderError("Ollama returned an invalid or incomplete generation.")
        return data["response"]

    async def generate(self, request: GenerationRequest) -> str:
        return await self._generate(request)

    async def generate_structured(
        self, request: GenerationRequest, response_model: type[ResponseModel]
    ) -> ResponseModel:
        content = await self._generate(request, response_model.model_json_schema())
        try:
            return response_model.model_validate_json(content)
        except ValidationError as error:
            raise ProviderError("Ollama returned invalid structured output.") from error
