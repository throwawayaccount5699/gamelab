"""The agents' setup stays as it was decided: who may use what, on which model, and how much every session loads."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AGENTS = sorted((ROOT / ".claude" / "agents").glob("*.md"))
WRITERS = {"builder", "designer", "trainer"}
FABLE = {"planner"}
MAX_WORDS = 800  # AGENTS.md is read by every session

spec = importlib.util.spec_from_file_location("agent_skills", ROOT / "scripts" / "agent_skills.py")
skills = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skills)


def parts(path):
    _, head, body = path.read_text(encoding="utf-8").split("---\n", 2)
    return dict(re.findall(r"^(\w+): ?(.*)$", head, re.M)), head, body


def test_the_agents_are_the_seven_of_the_guide():
    listed = set(re.findall(r"^\| `(\w+)` \|", (ROOT / "AGENTS.md").read_text(encoding="utf-8"), re.M))
    assert {p.stem for p in AGENTS} == listed and len(listed) == 7


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.stem)
def test_an_agent_has_its_limits(path):
    head, text, body = parts(path)
    assert head["name"] == path.stem
    assert head["model"] == ("fable" if path.stem in FABLE else "opus")
    assert head["effort"] in ("low", "medium", "high")
    assert 0 < int(head["maxTurns"]) <= 150
    assert (head.get("isolation") == "worktree") == (path.stem in WRITERS)
    allowed = [t.strip() for t in head["tools"].split(",")]
    assert not {"Agent", "Skill", "WebSearch"} & set(allowed)
    assert ("Edit" in allowed) == (path.stem in WRITERS)
    assert "**Questions:**" in body


def test_only_the_reverser_has_rea():
    assert [p.stem for p in AGENTS if "mcp__rea" in parts(p)[1]] == ["reverser"]
    assert [p.stem for p in AGENTS if "mcpServers" in parts(p)[1]] == ["designer", "reverser"]
    text = (ROOT / ".claude" / "agents" / "reverser.md").read_text(encoding="utf-8")
    assert "mcp__rea__*" in text and re.search(r"rea_mcp\.sh\\?\" mcp'\]", text)  # the script needs the word `mcp` to serve
    shared = ROOT / ".mcp.json"
    assert not shared.exists() or not json.loads(shared.read_text(encoding="utf-8"))["mcpServers"]


def test_design_skills_are_read_by_the_designer_only_and_every_skill_is_pinned():
    used = {p.stem: set(re.findall(r"agent-skills/([\w-]+)/", parts(p)[2])) for p in AGENTS}
    assert set().union(*used.values()) <= set(skills.PINS)
    for name in ("hallmark", "unslop-ui", "hairline-create"):
        assert [a for a, s in used.items() if name in s] == ["designer"]
    assert all(re.fullmatch("[0-9a-f]{40}", commit) for _, commit, _ in skills.PINS.values())


def test_each_design_stage_has_one_tool_and_the_order_is_the_same_in_both_files():
    stages = re.findall(r"^\| (direction|build|figure|polish) \| (.*?) \|", (ROOT / ".claude/agents/designer.md").read_text(encoding="utf-8"), re.M)
    assert [n for n, _ in stages] == ["direction", "build", "figure", "polish"]
    tools = [set(re.findall(r"agent-skills/(\w+)", read)) for _, read in stages]
    assert tools == [{"hallmark"}, set(), {"hairline"}, {"unslop"}]
    flow = (ROOT / ".claude/skills/design/SKILL.md").read_text(encoding="utf-8")
    assert re.findall(r"^\d\. \*\*(\w+)\*\*", flow, re.M) == [n for n, _ in stages]


def test_the_project_skills_cost_nothing_until_they_are_typed():
    for path in (ROOT / ".claude" / "skills").glob("*/SKILL.md"):
        assert re.search(r"^disable-model-invocation: true$", path.read_text(encoding="utf-8"), re.M), path


def test_the_21st_server_is_the_read_only_one_and_its_key_is_in_no_file():
    text = (ROOT / ".claude/agents/designer.md").read_text(encoding="utf-8")
    assert "https://21st.dev/api/mcp/readonly\n" in text and "x-api-key" not in text


def test_agent_skills_reach_the_agents_worktrees_and_never_the_repository():
    assert ".claude/agent-skills/" in (ROOT / ".worktreeinclude").read_text(encoding="utf-8").split()
    assert ".claude/agent-skills/" in (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["worktree"]["baseRef"] == "head"


def test_the_guide_stays_one_page():
    assert len((ROOT / "AGENTS.md").read_text(encoding="utf-8").split()) <= MAX_WORDS


def test_a_skill_at_another_commit_counts_as_missing(tmp_path):
    assert skills.missing(tmp_path) == list(skills.PINS)
    name = next(iter(skills.PINS))
    (tmp_path / name).mkdir()
    (tmp_path / name / ".pin").write_text("0" * 40, encoding="utf-8")
    assert name in skills.missing(tmp_path)
    (tmp_path / name / ".pin").write_text(skills.PINS[name][1] + "\n", encoding="utf-8")
    assert name not in skills.missing(tmp_path)
