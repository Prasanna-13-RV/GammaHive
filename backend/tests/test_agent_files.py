from datetime import date

import pytest

from app.team import agent_files as af


def test_default_round_trip_and_effective_params() -> None:
    for agent_id in af.PARAMS:
        original = af.default_file(agent_id)
        again = af.parse(af.serialize(original))
        assert again.id == agent_id and again.instructions == original.instructions
        assert again.effective() == original.effective()


def test_lessons_round_trip_cap_and_dedupe() -> None:
    agent = af.default_file("strategist")
    for i in range(40):
        agent = af.add_lesson(agent, f"Lesson number {i}", date(2026, 12, 29))
    assert len(agent.lessons) == af.MAX_LESSONS and agent.lessons[-1].text == "Lesson number 39"
    assert af.add_lesson(agent, "lesson NUMBER 39", date(2026, 12, 30)) is agent
    assert [l.text for l in af.parse(af.serialize(agent)).lessons] == [l.text for l in agent.lessons]


@pytest.mark.parametrize("bad, message", [
    ("no front matter", "front matter"),
    ("---\nid: hacker\n---\n# Instructions\nx", "Unknown agent"),
    ("---\nid: risk\nparams:\n  max_leverage: 50\n---\n# Instructions\nx", "between 1 and 5"),
    ("---\nid: risk\nparams:\n  shell: 1\n---\n# Instructions\nx", "Unknown setting"),
    ("---\nid: risk\nparams:\n  max_leverage: 'high'\n---\n# Instructions\nx", "must be a number"),
    ("---\nid: risk\nextra: 1\n---\n# Instructions\nx", "Unknown front matter"),
    ("---\nid: strategist\nprovider: openai\n---\n# Instructions\nx", "claude_cli"),
    ("---\nid: strategist\nmodel: '; rm -rf /'\n---\n# Instructions\nx", "model"),
    ("---\nid: risk\n---\n# Lessons\n- nothing", "Instructions"),
    ("---\nid: risk\n---\n# Instructions\n" + "x" * 50_000, "too large"),
], ids=["no-front", "unknown-agent", "leverage-range", "unknown-setting", "not-number", "extra-key", "provider",
        "model", "no-instructions", "too-large"])
def test_import_rejects_unsafe_or_invalid_files(bad: str, message: str) -> None:
    with pytest.raises(af.AgentFileError, match=message):
        af.parse(bad)


def test_param_changes_are_bounded() -> None:
    risk = af.default_file("risk")
    assert af.with_param(risk, "max_leverage", 2).effective()["max_leverage"] == 2
    with pytest.raises(af.AgentFileError):
        af.with_param(risk, "max_leverage", 9)
    with pytest.raises(af.AgentFileError):
        af.with_param(risk, "nonsense", 1)


def test_copilot_provider_and_model_rules() -> None:
    base = "---\nid: strategist\nprovider: {p}\n{m}---\n# Instructions\nx"
    ok = af.parse(base.format(p="copilot_cli", m="model: gpt-5\n"))
    assert (ok.provider, ok.model) == ("copilot_cli", "gpt-5")
    assert af.parse(base.format(p="copilot_cli", m="")).model == "auto"
    with pytest.raises(af.AgentFileError, match="Claude model"):
        af.parse(base.format(p="claude_cli", m="model: gpt-5\n"))
    with pytest.raises(af.AgentFileError, match="plain code"):
        af.parse("---\nid: risk\nprovider: copilot_cli\n---\n# Instructions\nx")
