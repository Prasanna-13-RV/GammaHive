"""Agents as Markdown files: YAML front matter (settings) + instructions + lessons.

Anyone can export a file, edit it and import it elsewhere. Imported files are untrusted input: size is
bounded, only known agents and known settings are accepted, and every setting is range-checked. The hard
limits below apply no matter what a file says, so a file can change how the AI reasons but never exceed them.
"""
import re
from dataclasses import dataclass
from datetime import date

import yaml
from pydantic import BaseModel, Field

MAX_FILE_BYTES = 40_000
MAX_INSTRUCTIONS = 9_000
MAX_LESSONS = 30
MAX_LESSON_CHARS = 400
AI_AGENTS = {"strategist", "reviewer", "advisor"}
MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{1,40}$")
AI_PROVIDERS = ("claude_cli", "copilot_cli", "gemini")


class AgentFileError(ValueError):
    pass


@dataclass(frozen=True)
class ParamSpec:
    low: float
    high: float
    default: float
    help: str
    integer: bool = False


# Hard limits. The numbers are enforced in code (clamped/rejected) regardless of file contents.
PARAMS: dict[str, dict[str, ParamSpec]] = {
    "scout": {
        "universe_size": ParamSpec(5, 50, 20, "How many of the most-traded futures coins to look at", True),
        "max_coins_per_cycle": ParamSpec(1, 8, 4, "How many coins get a full analysis each cycle", True),
    },
    "strategist": {
        "min_confidence": ParamSpec(0.3, 0.95, 0.55, "Lowest confidence at which a new trade may be proposed"),
        "max_new_positions_per_cycle": ParamSpec(1, 3, 1, "Most new trades proposed per cycle", True),
    },
    "risk": {
        "max_leverage": ParamSpec(1, 5, 3, "Highest leverage allowed"),
        "risk_per_trade_pct": ParamSpec(0.1, 2.0, 0.75, "Percent of equity lost if the stop is hit"),
        "max_margin_pct": ParamSpec(5, 50, 25, "Largest margin for one trade, percent of equity"),
        "max_open_positions": ParamSpec(1, 6, 3, "Most positions open at once", True),
        "min_reward_risk": ParamSpec(1.0, 4.0, 1.5, "Smallest allowed reward-to-risk ratio"),
        "cooldown_minutes": ParamSpec(0, 240, 30, "Wait after a trade on a coin closes before re-entering", True),
        "max_daily_loss_pct": ParamSpec(1, 20, 5, "Stop opening trades after losing this percent in a day"),
        "min_net_profit_multiple": ParamSpec(1.5, 10, 3, "The target move must be at least this many times the round-trip fees, slippage and funding"),
        "block_against_trend": ParamSpec(0, 1, 1, "1 = never trade against both the daily and weekly trend, 0 = allow it", True),
        "trail_pct": ParamSpec(0.3, 10, 2.0, "Default trailing-stop distance (percent) used when a trade asks for a trailing stop or the advisor suggests one"),
    },
    "trader": {},
    "reviewer": {
        "lessons_per_review": ParamSpec(1, 3, 2, "Most lessons written after each batch of closed trades", True),
    },
    "advisor": {
        "max_suggestions": ParamSpec(1, 8, 5, "Most suggestions shown after reviewing your account", True),
        "use_ai": ParamSpec(0, 1, 1, "1 = an AI writes the account review, 0 = rules only (no AI usage)", True),
        "refresh_minutes": ParamSpec(1, 120, 10, "How long a review is reused before the account is analysed again", True),
        "min_idea_score": ParamSpec(10, 80, 25, "How strong a coin's signal must be before it is suggested as a new idea"),
    },
}
ROLES = {"scout": "Scout", "strategist": "Strategist", "risk": "Risk manager", "trader": "Trader", "reviewer": "Reviewer", "advisor": "Account advisor"}
DEFAULT_MODEL = {"strategist": "claude-haiku-5-5", "reviewer": "claude-sonnet-5-6", "advisor": "claude-haiku-5-5"}

DEFAULT_INSTRUCTIONS = {
    "scout": "Find the most active USDT futures coins and the biggest movers worth a closer look. Prefer liquid coins; ignore coins with thin history.",
    "strategist": (
        "You are the trading strategist of a paper-trading desk. For each candidate coin you receive indicator, regime, news and "
        "strategy-tournament evidence from other agents. Decide per coin: open_long, open_short, close (only for positions we hold), hold, or wait.\n"
        "- Waiting is a valid and often the best decision. The check interval is how often we look, not how often we trade; "
        "most cycles should result in no new trade.\n"
        "- Only propose a trade whose target is several times larger than the round-trip costs given in the input "
        "(fees, slippage, funding), so a win clearly pays after costs.\n"
        "- Trade with the larger timeframe trend unless you can explain a clear reason.\n"
        "- Always give a stop and a target, and name the strategy you are applying (trend, breakout, mean reversion...).\n"
        "- Use only numbers you were given. Never invent prices or news.\n"
        "- Keep reasons short, concrete and checkable."
    ),
    "risk": "Protect capital. Size every trade so that hitting the stop loses a small, fixed share of equity. Reject trades with poor reward-to-risk, excessive leverage, too many open positions or after a bad day.",
    "trader": "Carry out approved paper decisions or prepare real-account tickets for the user's approval.",
    "advisor": (
        "You review a trader's CoinDCX account: their open futures positions and coin holdings, with facts already computed by other agents "
        "(trend, risk flags, signals). Explain in plain language, for someone who is not an expert, what is working, what looks wrong and why, "
        "and what they could do: keep, add, reduce, close, protect profit with a trailing stop, hedge, or rotate into another coin. "
        "Be honest about risk and costs; never promise profit. Use only the facts provided. Put the most important action first."
    ),
    "reviewer": (
        "You review closed trades, paper or real (each is marked, and real ones say whether the outcome was verified). For each, judge whether the loss/win came from a good decision, bad luck or a flaw in the process "
        "(entry timing, stop too tight, fighting the trend, over-trading). Write short, general, reusable lessons (not play-by-play). "
        "Only propose a setting change if several trades point the same way; never propose raising risk after a losing streak."
    ),
}


class Lesson(BaseModel):
    day: str
    text: str = Field(max_length=MAX_LESSON_CHARS)


class AgentFile(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=40)
    role: str = Field(max_length=60)
    version: int = 1
    provider: str = "claude_cli"
    model: str | None = None
    params: dict[str, float] = {}
    instructions: str
    lessons: list[Lesson] = []

    def effective(self) -> dict[str, float]:
        """Settings with defaults filled in and clamped to the hard limits."""
        out = {}
        for key, spec in PARAMS[self.id].items():
            value = float(self.params.get(key, spec.default))
            value = min(max(value, spec.low), spec.high)
            out[key] = round(value) if spec.integer else value
        return out


def default_file(agent_id: str) -> AgentFile:
    names = {"scout": "Scout", "strategist": "Vince", "risk": "Rhea", "trader": "Toby", "reviewer": "Rafa", "advisor": "Ada"}
    return AgentFile(
        id=agent_id, name=names[agent_id], role=ROLES[agent_id],
        provider="claude_cli" if agent_id in AI_AGENTS else "code", model=DEFAULT_MODEL.get(agent_id),
        params={k: s.default for k, s in PARAMS[agent_id].items()}, instructions=DEFAULT_INSTRUCTIONS[agent_id],
    )


def serialize(agent: AgentFile) -> str:
    front = {"id": agent.id, "name": agent.name, "role": agent.role, "version": agent.version,
             "provider": agent.provider, "params": agent.params}
    if agent.model:
        front["model"] = agent.model
    lessons = "\n".join(f"- {l.day}: {l.text}" for l in agent.lessons) or "_None yet._"
    return (f"---\n{yaml.safe_dump(front, sort_keys=False, allow_unicode=True).strip()}\n---\n\n"
            f"# Instructions\n\n{agent.instructions.strip()}\n\n# Lessons\n\n{lessons}\n")


def parse(text: str) -> AgentFile:
    if len(text.encode("utf-8", "ignore")) > MAX_FILE_BYTES:
        raise AgentFileError("The file is too large (limit 40 KB).")
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not match:
        raise AgentFileError("Missing the `---` front matter block at the top of the file.")
    try:
        front = yaml.safe_load(match.group(1))
    except yaml.YAMLError as error:
        raise AgentFileError("The front matter is not valid YAML.") from error
    if not isinstance(front, dict):
        raise AgentFileError("The front matter must be a YAML mapping.")
    agent_id = str(front.get("id", "")).strip().lower()
    if agent_id not in PARAMS:
        raise AgentFileError(f"Unknown agent id '{agent_id}'. Known agents: {', '.join(PARAMS)}.")
    unknown = set(front) - {"id", "name", "role", "version", "provider", "model", "params"}
    if unknown:
        raise AgentFileError(f"Unknown front matter keys: {', '.join(sorted(map(str, unknown)))}.")
    raw_params = front.get("params") or {}
    if not isinstance(raw_params, dict):
        raise AgentFileError("`params` must be a mapping.")
    params: dict[str, float] = {}
    for key, value in raw_params.items():
        spec = PARAMS[agent_id].get(str(key))
        if spec is None:
            raise AgentFileError(f"Unknown setting '{key}' for {agent_id}. Allowed: {', '.join(PARAMS[agent_id])}.")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AgentFileError(f"Setting '{key}' must be a number.")
        if not spec.low <= value <= spec.high:
            raise AgentFileError(f"Setting '{key}' must be between {spec.low:g} and {spec.high:g} (got {value}).")
        params[str(key)] = float(value)
    provider = str(front.get("provider", "claude_cli" if agent_id in AI_AGENTS else "code"))
    if agent_id in AI_AGENTS and provider not in AI_PROVIDERS:
        raise AgentFileError("`provider` must be claude_cli, copilot_cli or gemini for AI agents.")
    if agent_id not in AI_AGENTS and provider != "code":
        raise AgentFileError(f"{agent_id} is plain code, so `provider` must be code.")
    model = front.get("model")
    if provider == "claude_cli" and model is not None and not str(model).startswith("claude-"):
        raise AgentFileError("A claude_cli agent needs a Claude model name such as claude-haiku-5-5.")
    if provider == "gemini" and (model is None or not str(model).startswith("gemini-")):
        raise AgentFileError("A Gemini agent needs an explicit Gemini model ID from your provider's model list.")
    if model is not None and not MODEL_RE.fullmatch(str(model)):
        raise AgentFileError("`model` must look like claude-haiku-5-5 or gpt-5.")
    body = match.group(2)
    sections = re.split(r"^# (Instructions|Lessons)\s*$", body, flags=re.M)
    found = {sections[i]: sections[i + 1].strip() for i in range(1, len(sections) - 1, 2)}
    instructions = found.get("Instructions", "").strip()
    if not instructions:
        raise AgentFileError("The file needs a non-empty `# Instructions` section.")
    if len(instructions) > MAX_INSTRUCTIONS:
        raise AgentFileError(f"Instructions are too long (limit {MAX_INSTRUCTIONS} characters).")
    lessons = []
    for line in found.get("Lessons", "").splitlines():
        m = re.match(r"^- (\d{4}-\d{2}-\d{2}): (.+)$", line.strip())
        if m:
            lessons.append(Lesson(day=m.group(1), text=m.group(2)[:MAX_LESSON_CHARS]))
    try:
        version = int(front.get("version", 1))
    except (TypeError, ValueError) as error:
        raise AgentFileError("`version` must be a whole number.") from error
    return AgentFile(
        id=agent_id, name=str(front.get("name") or default_file(agent_id).name)[:40],
        role=str(front.get("role") or ROLES[agent_id])[:60], version=max(version, 1), provider=provider,
        model=str(model) if model else ("auto" if provider == "copilot_cli" else DEFAULT_MODEL.get(agent_id)), params=params, instructions=instructions,
        lessons=lessons[-MAX_LESSONS:],
    )


def add_lesson(agent: AgentFile, text: str, today: date) -> AgentFile:
    text = " ".join(text.split())[:MAX_LESSON_CHARS]
    if not text or any(l.text.casefold() == text.casefold() for l in agent.lessons):
        return agent
    lessons = [*agent.lessons, Lesson(day=today.isoformat(), text=text)][-MAX_LESSONS:]
    return agent.model_copy(update={"lessons": lessons, "version": agent.version + 1})


def with_param(agent: AgentFile, key: str, value: float) -> AgentFile:
    spec = PARAMS[agent.id].get(key)
    if spec is None or not spec.low <= value <= spec.high:
        raise AgentFileError("That setting change is outside the allowed range.")
    return agent.model_copy(update={"params": {**agent.params, key: float(value)}, "version": agent.version + 1})
