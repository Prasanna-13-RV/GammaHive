from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.ai.claude_cli import ClaudeCLIProvider, KNOWN_MODELS as CLAUDE_MODELS
from app.ai.copilot_cli import CopilotCLIProvider, KNOWN_MODELS as COPILOT_MODELS
from app.ai.gemini import GeminiProvider, gemini_for_user
from app.ai.ollama import OllamaProvider
from app.ai.providers import ProviderError
from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.core.config import get_settings

router = APIRouter(
    prefix="/api/v1/ai",
    tags=["AI providers"],
    dependencies=[Depends(get_current_user)],
)


def get_ollama_provider(request: Request) -> OllamaProvider:
    return request.app.state.ollama


async def get_gemini_provider(user: Annotated[AuthenticatedUser, Depends(get_current_user)]):
    try:
        async with gemini_for_user(authenticated_user_id(user)) as provider:
            yield provider
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/ollama/models")
async def list_ollama_models(
    provider: Annotated[OllamaProvider, Depends(get_ollama_provider)],
) -> dict[str, list[str]]:
    try:
        return {"models": await provider.get_models()}
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/gemini/models")
async def list_gemini_models(
    provider: Annotated[GeminiProvider | None, Depends(get_gemini_provider)],
) -> dict[str, list[str]]:
    if provider is None:
        raise HTTPException(status_code=503, detail="Gemini is not configured.")
    try:
        return {"models": await provider.get_models()}
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


def get_claude_provider(request: Request) -> ClaudeCLIProvider:
    if not get_settings().allow_shared_cli_providers:
        raise HTTPException(status_code=503, detail="Shared host CLI providers are disabled.")
    return request.app.state.claude


@router.get("/claude/models")
async def claude_status(
    provider: Annotated[ClaudeCLIProvider, Depends(get_claude_provider)],
) -> dict:
    """Free check: is the `claude` CLI installed and logged in? Lists the models the team can use."""
    try:
        status = await provider.status()
        if not status["logged_in"]:
            raise ProviderError("The Claude CLI is installed but not logged in. Run `claude` once and sign in.")
        return {"models": list(CLAUDE_MODELS), **status}
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/claude/test")
async def claude_test(
    provider: Annotated[ClaudeCLIProvider, Depends(get_claude_provider)],
) -> dict:
    """One tiny real call (costs a fraction of a cent) to prove the whole path works."""
    try:
        result = await provider.complete(model="claude-haiku-5-5", system="Reply with the single word OK.", prompt="ping")
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"reply": result.text[:40], "cost_usd": result.cost_usd, "tokens": result.input_tokens + result.output_tokens,
            "ms": result.duration_ms}


def get_copilot_provider(request: Request) -> CopilotCLIProvider:
    if not get_settings().allow_shared_cli_providers:
        raise HTTPException(status_code=503, detail="Shared host CLI providers are disabled.")
    return request.app.state.copilot


@router.get("/copilot/models")
async def copilot_status(provider: Annotated[CopilotCLIProvider, Depends(get_copilot_provider)]) -> dict:
    """Free check: is the `copilot` CLI installed? (Login can only be proven by a real call.)"""
    try:
        status = await provider.status()
        return {"models": list(COPILOT_MODELS), **status}
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/copilot/test")
async def copilot_test(provider: Annotated[CopilotCLIProvider, Depends(get_copilot_provider)]) -> dict:
    """One tiny real call; it uses one of your Copilot premium requests."""
    try:
        result = await provider.complete(model="auto", system="Reply with the single word OK.", prompt="ping")
    except ProviderError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"reply": result.text[:40], "cost_usd": 0.0, "tokens": result.output_tokens, "ms": 0,
            "premium_requests": result.premium_requests}
