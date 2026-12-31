import time
from uuid import UUID

from app.ai.claude_cli import CLIResult, ClaudeCLIProvider
from app.ai.copilot_cli import CopilotCLIProvider
from app.ai.providers import ProviderError
from app.core.telemetry import TELEMETRY
from app.core.config import get_settings

PROVIDERS = ("claude_cli", "copilot_cli", "gemini")


class AIRouter:
    """Sends each agent's request to the provider named in its .md file."""

    def __init__(self, claude: ClaudeCLIProvider | None = None, copilot: CopilotCLIProvider | None = None) -> None:
        self.claude = claude or ClaudeCLIProvider()
        self.copilot = copilot or CopilotCLIProvider()

    async def complete(self, *, provider: str = "claude_cli", model: str, system: str, prompt: str,
                       max_budget_usd: float = 0.5, user_id: UUID | None = None) -> CLIResult:
        start = time.perf_counter()
        try:
            result = await self._complete(provider=provider, model=model, system=system, prompt=prompt, max_budget_usd=max_budget_usd, user_id=user_id)
        except Exception as error:
            TELEMETRY.record_ai(provider, model, (time.perf_counter() - start) * 1000, error=type(error).__name__)
            raise
        TELEMETRY.record_ai(provider, result.model or model, (time.perf_counter() - start) * 1000, result.input_tokens,
                            result.output_tokens, result.cost_usd, result.premium_requests)
        return result

    async def _complete(self, *, provider: str, model: str, system: str, prompt: str, max_budget_usd: float, user_id: UUID | None) -> CLIResult:
        if provider in ("claude_cli", "copilot_cli") and not get_settings().allow_shared_cli_providers:
            raise ProviderError("Shared host CLI providers are disabled. Configure your own Gemini key instead.")
        if provider == "claude_cli":
            return await self.claude.complete(model=model, system=system, prompt=prompt, max_budget_usd=max_budget_usd)
        if provider == "copilot_cli":
            return await self.copilot.complete(model=model, system=system, prompt=prompt)
        if provider == "gemini":
            if user_id is None:
                raise ProviderError("A user is required for Gemini.")
            from app.ai.gemini import gemini_for_user
            async with gemini_for_user(user_id) as gemini:
                return await gemini.complete(model=model, system=system, prompt=prompt)
        raise ProviderError(f"Unknown AI provider '{provider}'.")

    async def check(self, provider: str, user_id: UUID | None = None) -> str | None:
        """None when the provider looks usable, otherwise a human-readable problem."""
        try:
            if provider in ("claude_cli", "copilot_cli") and not get_settings().allow_shared_cli_providers:
                return "Shared host CLI providers are disabled. Configure your own Gemini key instead."
            if provider == "claude_cli":
                status = await self.claude.status()
                return None if status["logged_in"] else "The Claude CLI is installed but not logged in. Run `claude` once and sign in."
            if provider == "copilot_cli":
                await self.copilot.status()
                return None
            if provider == "gemini":
                if user_id is None:
                    return "A user is required for Gemini."
                from app.ai.gemini import gemini_for_user
                async with gemini_for_user(user_id) as gemini:
                    await gemini.get_models()
                return None
        except ProviderError as error:
            return str(error)
        return f"Unknown AI provider '{provider}'."
