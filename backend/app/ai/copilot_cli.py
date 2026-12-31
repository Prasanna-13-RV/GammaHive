"""GitHub Copilot CLI as a text-only provider.

Run non-interactively (prompt piped on stdin, which avoids command-line quoting entirely) with every tool unavailable, no questions allowed, no custom instructions, no
MCP servers, in an empty scratch directory. The CLI has no separate system-prompt flag, so the system text is
placed at the top of the prompt. Output is the JSONL event stream; only the final assistant message is used.
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool

from app.ai.claude_cli import CLIResult, NESTED_SESSION_VARS, extract_json
from app.ai.providers import AIProvider, GenerationRequest, ProviderError

ResponseModel = TypeVar("ResponseModel", bound=BaseModel)
KNOWN_MODELS = ("auto", "claude-sonnet-5.5", "claude-haiku-5.5", "gpt-5")
MODEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9.\-]{1,40}$")
MAX_PROMPT_CHARS = 120_000
MAX_OUTPUT_BYTES = 400_000


def parse_events(stdout: str) -> tuple[str, int, float]:
    """(final answer text, output tokens, premium requests) from the CLI's JSONL stream."""
    text, tokens, premium = "", 0, 0.0
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        data = event.get("data") or {}
        if event.get("type") == "assistant.message" and not data.get("toolRequests"):
            text = str(data.get("content", ""))
            tokens += int(data.get("outputTokens") or 0)
        elif event.get("type") == "session.usage_checkpoint":
            premium = float(data.get("totalPremiumRequests") or 0)
    return text, tokens, premium


class CopilotCLIProvider(AIProvider):
    def __init__(self, executable: str | None = None, timeout_seconds: float = 180) -> None:
        self._executable, self._timeout = executable, timeout_seconds
        self._workdir: Path | None = None
        self._gate = asyncio.Semaphore(1)

    def command(self) -> list[str]:
        """Argv prefix. On Windows `copilot` is an npm .cmd shim; running it through cmd.exe would mangle prompts,
        so the Node loader it points to is started directly."""
        path = self._executable or shutil.which("copilot")
        if not path:
            raise ProviderError("The `copilot` CLI was not found on PATH of the backend process.")
        if path.lower().endswith((".cmd", ".bat")):
            folder = Path(path).parent
            loader = folder / "node_modules" / "@github" / "copilot" / "npm-loader.js"
            node = folder / "node.exe"
            node_path = str(node) if node.exists() else shutil.which("node")
            if not loader.exists() or not node_path:
                raise ProviderError("Could not locate the Copilot CLI's Node entry point; reinstall it with npm.")
            return [node_path, str(loader)]
        return [path]

    def _scratch(self) -> Path:
        if self._workdir is None or not self._workdir.exists():
            self._workdir = Path(tempfile.mkdtemp(prefix="gammahive-copilot-"))
        return self._workdir

    def _run(self, args: list[str], timeout: float, stdin: str | None = None) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in NESTED_SESSION_VARS}
        try:
            return subprocess.run([*self.command(), *args], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=timeout, cwd=self._scratch(), env=env, shell=False,
                                  input=stdin if stdin is not None else "", )
        except subprocess.TimeoutExpired as error:
            raise ProviderError("The Copilot CLI timed out.") from error
        except OSError as error:
            raise ProviderError("The Copilot CLI could not be started.") from error

    async def status(self) -> dict:
        done = await run_in_threadpool(self._run, ["--version"], 15)
        if done.returncode != 0:
            raise ProviderError("The Copilot CLI version check failed.")
        first = (done.stdout or "").strip().splitlines()
        if not first:
            raise ProviderError("The Copilot CLI returned an empty version.")
        # No free login check exists; a login problem shows up on the first real call.
        return {"version": first[0][:60], "logged_in": None}

    async def get_models(self) -> list[str]:
        await self.status()
        return list(KNOWN_MODELS)

    async def complete(self, *, model: str, system: str, prompt: str, max_budget_usd: float = 0.5) -> CLIResult:
        if not MODEL_PATTERN.fullmatch(model):
            raise ProviderError("Invalid model name.")
        full = f"{system[:8_000]}\n\n---\n\n{prompt}"
        if len(full) > MAX_PROMPT_CHARS:
            raise ProviderError("The prompt is too large for the Copilot CLI.")
        args = ["--model", model, "--output-format", "json", "--available-tools", "", "--no-ask-user",
                "--no-auto-update", "--disable-builtin-mcps", "--no-custom-instructions", "--no-color"]
        async with self._gate:
            done = await run_in_threadpool(self._run, args, self._timeout, full)
        text, tokens, premium = parse_events((done.stdout or "")[:MAX_OUTPUT_BYTES])
        if not text:
            hint = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or ["no answer"]
            raise ProviderError(f"The Copilot CLI returned no answer (exit {done.returncode}): {hint[0][:160]}")
        return CLIResult(text=text, cost_usd=0.0, input_tokens=len(full) // 4, output_tokens=tokens, duration_ms=0,
                         model=model, premium_requests=premium)

    async def generate(self, request: GenerationRequest) -> str:
        return (await self.complete(model=request.model, system="Answer concisely.", prompt=request.prompt)).text

    async def generate_structured(self, request: GenerationRequest, response_model: type[ResponseModel]) -> ResponseModel:
        result = await self.complete(model=request.model, system="Reply with a single JSON object and nothing else.",
                                     prompt=request.prompt)
        try:
            return response_model.model_validate(extract_json(result.text))
        except ValidationError as error:
            raise ProviderError("The model's JSON did not match the expected schema.") from error
