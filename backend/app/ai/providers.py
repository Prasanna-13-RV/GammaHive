from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field

ResponseModel = TypeVar("ResponseModel", bound=BaseModel)


class ProviderError(Exception):
    """An AI provider could not complete the requested operation."""


class GenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=128)
    prompt: str = Field(min_length=1, max_length=120000)
    temperature: float = Field(default=0.2, ge=0, le=2, allow_inf_nan=False)
    context_length: int = Field(default=2048, ge=256, le=32768)


class AIProvider(ABC):
    @abstractmethod
    async def get_models(self) -> list[str]:
        """Return models that are currently available."""

    @abstractmethod
    async def generate(self, request: GenerationRequest) -> str:
        """Generate text, or raise ProviderError."""

    @abstractmethod
    async def generate_structured(
        self, request: GenerationRequest, response_model: type[ResponseModel]
    ) -> ResponseModel:
        """Generate and validate structured output, or raise ProviderError."""
