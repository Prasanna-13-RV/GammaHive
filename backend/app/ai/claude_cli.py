"""Claude Code CLI as a text-only provider.

The CLI is run non-interactively with every tool disabled (no shell, files, web or MCP), no session
persistence, in an empty scratch directory, with the prompt passed on stdin. Output is bounded and the
caller must validate it; model text is data, never an instruction to this program.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool

from app.ai.providers import AIProvider, GenerationRequest, ProviderError

ResponseModel = TypeVar("ResponseModel", bound=BaseModel)
KNOWN_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
MODEL_PATTERN = re.compile(r"^claude-[a-z0-9.\-]{3,40}$")
MAX_OUTPUT_BYTES = 200_000
MAX_PROMPT_CHARS = 60_000
# Markers that would make a nested CLI believe it is a child of another running session.
NESTED_SESSION_VARS = {"CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID",
                       "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN"}


@dataclass
class CLIResult:
    text: str
    cost_usd: float
    input_tokens: int
    output_tokens: int
    duration_ms: int
    model: str
    premium_requests: float = 0.0
    cost_known: bool = True


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of model text (tolerates code fences and chatter)."""
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ProviderError("The model did not return a JSON object.")
    try:
        value = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as error:
        raise ProviderError("The model returned malformed JSON.") from error
    if not isinstance(value, dict):
        raise ProviderError("The model returned JSON that is not an object.")
    return value


class ClaudeCLIProvider(AIProvider):
    def __init__(self, executable: str | None = None, timeout_seconds: float = 120) -> None:
        self._executable = executable
        self._timeout = timeout_seconds
        self._workdir: Path | None = None
        self._gate = asyncio.Semaphore(2)

    def executable(self) -> str:
        path = self._executable or shutil.which("claude")
        if not path:
            raise ProviderError("The `claude` CLI was not found on PATH of the backend process.")
        return path

    def _scratch(self) -> Path:
        if self._workdir is None or not self._workdir.exists():
            self._workdir = Path(tempfile.mkdtemp(prefix="gammahive-claude-"))
        return self._workdir

    def _run(self, args: list[str], prompt: str | None, timeout: float) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in NESTED_SESSION_VARS}
        try:
            return subprocess.run(
                [self.executable(), *args], input=prompt, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, cwd=self._scratch(), env=env, shell=False,
            )
        except subprocess.TimeoutExpired as error:
            raise ProviderError("The Claude CLI timed out.") from error
        except OSError as error:
            raise ProviderError("The Claude CLI could not be started.") from error

    async def status(self) -> dict:
        """Free availability check (no model call)."""
        version = await run_in_threadpool(self._run, ["--version"], None, 10)
        if version.returncode != 0:
            raise ProviderError("The Claude CLI version check failed.")
        auth = await run_in_threadpool(self._run, ["auth", "status"], None, 10)
        try:
            logged_in = bool(json.loads(auth.stdout).get("loggedIn"))
        except (json.JSONDecodeError, AttributeError) as error:
            raise ProviderError("The Claude CLI returned an unreadable authentication status.") from error
        return {"version": version.stdout.strip()[:60], "logged_in": logged_in}

    async def get_models(self) -> list[str]:
        status = await self.status()
        if not status["logged_in"]:
            raise ProviderError("The Claude CLI is installed but not logged in. Run `claude` once and sign in.")
        return list(KNOWN_MODELS)

    async def complete(self, *, model: str, system: str, prompt: str, max_budget_usd: float = 0.5) -> CLIResult:
        if not MODEL_PATTERN.fullmatch(model):
            raise ProviderError("Invalid model name.")
        if len(prompt) > MAX_PROMPT_CHARS:
            raise ProviderError("The prompt is too large.")
        args = [
            "-p", "--model", model, "--output-format", "json", "--tools", "", "--no-session-persistence",
            "--disable-slash-commands", "--strict-mcp-config", "--setting-sources", "user",
            "--system-prompt", system[:20_000], "--max-budget-usd", f"{max_budget_usd:g}",
        ]
        async with self._gate:
            done = await run_in_threadpool(self._run, args, prompt, self._timeout)
        raw = (done.stdout or "")[:MAX_OUTPUT_BYTES]
        try:
            data = json.loads(raw[raw.index("{"):])
        except (ValueError, json.JSONDecodeError) as error:
            raise ProviderError(f"The Claude CLI returned unreadable output (exit {done.returncode}).") from error
        if data.get("is_error"):
            raise ProviderError(f"Claude CLI error: {str(data.get('result') or data.get('api_error'))[:200]}")
        usage = data.get("usage") or {}
        return CLIResult(
            text=str(data.get("result", "")), cost_usd=float(data.get("total_cost_usd") or 0),
            input_tokens=int(usage.get("input_tokens") or 0) + int(usage.get("cache_read_input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0), duration_ms=int(data.get("duration_ms") or 0), model=model,
        )

    async def generate(self, request: GenerationRequest) -> str:
        return (await self.complete(model=request.model, system="Answer concisely.", prompt=request.prompt)).text

    async def generate_structured(self, request: GenerationRequest, response_model: type[ResponseModel]) -> ResponseModel:
        result = await self.complete(model=request.model, system="Reply with a single JSON object and nothing else.",
                                     prompt=request.prompt)
        try:
            return response_model.model_validate(extract_json(result.text))
        except ValidationError as error:
            raise ProviderError("The model's JSON did not match the expected schema.") from error
