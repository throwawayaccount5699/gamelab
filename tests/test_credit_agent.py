"""scripts/credit_agent.py: an agent on the API key keeps its limits, and never runs on the plan's login unseen."""
import importlib.util
import io
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("credit_agent", ROOT / "scripts" / "credit_agent.py")
credit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(credit)


def after(words, flag):
    return words[words.index(flag) + 1]


def test_an_agent_keeps_the_limits_of_its_file():
    scout, builder = credit.command("scout", 5, 1), credit.command("builder", 2.5, 1)
    assert (after(scout, "--effort"), after(scout, "--max-turns"), after(scout, "--max-budget-usd")) == ("low", "25", "5")
    assert "--worktree" not in scout and after(builder, "--worktree") == "builder-1"
    assert after(builder, "--max-budget-usd") == "2.5"


def test_the_plan_login_and_the_marks_of_this_session_do_not_reach_the_agent():
    env = credit.environment("k", {"PATH": "/b", "CLAUDE_CODE_OAUTH_TOKEN": "o", "CLAUDECODE": "1", "ANTHROPIC_BASE_URL": "u",
                                   "ANTHROPIC_API_KEY": "old"})
    assert env == {"PATH": "/b", "ANTHROPIC_API_KEY": "k"}


@pytest.mark.parametrize("source, error, code", [("ANTHROPIC_API_KEY", False, 0), ("none", False, 1), ("ANTHROPIC_API_KEY", True, 1)])
def test_only_a_good_answer_that_the_key_paid_for_counts(source, error, code):
    rows = [{"type": "system", "subtype": "init", "apiKeySource": source, "cwd": "/w"},
            {"type": "result", "is_error": error, "result": "found", "total_cost_usd": 0.5}]
    text, got = credit.report(["noise", *map(json.dumps, rows)])
    assert got == code and text.startswith("found\n") and "$0.50" in text
    assert credit.report([])[1] == 1


def test_nothing_starts_without_a_private_key_and_a_whole_brief(tmp_path, monkeypatch):
    monkeypatch.setattr(credit.paths, "work_dir", lambda sub=None: tmp_path)
    monkeypatch.setattr(credit.subprocess, "run", lambda *a, **k: pytest.fail("a session was started"))
    file = tmp_path / "anthropic-api.key"
    monkeypatch.setattr("sys.stdin", io.StringIO("Scope: a\nDone when: b"))
    assert credit.main(["scout"]) == 2
    file.write_text("k")
    file.chmod(0o644)
    assert credit.main(["scout"]) == 2
    file.chmod(0o600)
    monkeypatch.setattr("sys.stdin", io.StringIO("Scope: a"))
    assert credit.main(["scout"]) == 2
