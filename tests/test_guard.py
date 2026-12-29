"""The gates of .claude/hooks: every refusal has a case, and so has the ordinary command that looks like it."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / ".claude" / "hooks"


def load(name):
    spec = importlib.util.spec_from_file_location("hook_" + name, HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard, scope, limit = load("guard"), load("scope"), load("agent_limit")

REFUSED = {
    "NO_PUSH": [
        "git push", "git push origin main", "git -C /x push", "git -c a.b=c push -f", "cd x && git push", "FOO=1 git push",
        "sudo git push", "/usr/bin/git push", "echo $(git push)", "echo `git push`", "bash -c 'git push'", "true; git push &",
        "git commit -m x && \\\n git push", "bash <<'E'\ngit push\nE", "python3 - <<'E'\nsubprocess.run(['git', 'push'])\nE",
        "python3 -c \"import os; os.system('git push')\"", "if true; then git push; fi", "echo a | xargs git push",
        "gh pr merge 3", "gh pr create -t x", "gh pr comment 3 -b x", "gh repo delete a/b", "gh repo create x", "gh issue create",
        "gh api -X POST repos/a/b", "gh api --method=DELETE x", "gh api -XPUT x", "gh api repos/a/b -f name=x", "gh secret set A",
        "gh workflow run ci", ".venv/bin/python scripts/publish.py item b", "python3 -I scripts/land.py 4 --merge",
        "scripts/publish.py land 3", ".venv/bin/python scripts/notes.py push -m x", "uv run python scripts/ship.py",
        "python scripts/issue_row.py done A-1 4", "timeout 60 git push", "env A=b git push", "eval 'git push'",
    ],
    "NO_DEPLOY": ["wrangler deploy", "npx wrangler d1 execute x", "npx wrangler@4 deploy", ".venv/bin/python -m tools.web publish",
                  "python -m tools.web takedown"],
    "NO_KILL": ["pkill -f x", "killall node", "kill $(pgrep -f x)", "a; pkill sleep", "sudo pkill x", "kill -9 `pgrep x`",
                "pgrep -f x | xargs kill -9"],
    "NO_WAIT": ["sleep 30", "sleep 2m", "sleep 5 && sleep 60", "until test -f x; do sleep 1; done",
                "while true; do ls; sleep 5; done"],
    "NO_DB": ["sqlite3 w/history/battles.db 'delete from runs'", "rm w/history/battles.db", "mv a/site.db b", "cp x w/site.db",
              "echo x > w/site.db", "python3 -c \"import sqlite3; sqlite3.connect('battles.db')\"",
              "python3 - <<'E'\nimport sqlite3\nsqlite3.connect('w/battles.db')\nE"],
    "NO_SECRET": ["gh auth token", "git credential fill", "security find-internet-password -s github.com -w"],
}
ALLOWED = [
    "git status", "git commit -m 'explain git push'", "git log --grep push", "git stash list", "echo 'git push'", "git fetch origin",
    "grep -rn 'git push' docs", "cat > notes.md <<'E'\nrun git push\npkill x\nE", "git branch push-fix", "gh pr view 3", "gh pr checks 3",
    "gh api repos/a/b", "gh api -X GET search/code -f q=x", "gh run list", "gh search repos x", "gh auth status", "gh pr merge --help",
    "sleep 2", "sleep 29", "for i in 1 2; do sleep 1; done", "kill 123", "pgrep -f x", "sqlite3 'file:w/battles.db?mode=ro' 'select 1'",
    "sqlite3 -readonly w/site.db 'select 1'", "cp w/battles.db ../Backups/battles.db", "ls -la w/battles.db",
    "python3 -c \"import sqlite3; sqlite3.connect('file:battles.db?mode=ro', uri=True)\"", "npx wrangler --version",
    ".venv/bin/python scripts/notes.py add journal f", "python scripts/issue_row.py show A-1", ".venv/bin/python -m pytest -q",
    ".venv/bin/python scripts/pc.py test tests/test_x.py", ".venv/bin/python -m tools.web build", "python scripts/publish.py --help",
    "gh auth token --help", "sqlite3 /private/tmp/x/site.db 'select 1'", "rm /private/tmp/x/battles.db",
    "python3 -c \"import sqlite3; sqlite3.connect('/private/tmp/x/site.db')\"",
    "python3 - <<'E'\ns = s.replace('a', 'site.db')\nsqlite3.connect(path)\nE", "echo \"it's fine\"", "rm -rf build", "",
]


@pytest.mark.parametrize("name, command", [(n, c) for n, cs in REFUSED.items() for c in cs])
def test_refused(name, command):
    assert guard.shell_reason(command) == getattr(guard, name)


@pytest.mark.parametrize("command", ALLOWED)
def test_allowed(command):
    assert guard.shell_reason(command) is None


def test_a_background_command_may_wait_but_not_push():
    assert guard.shell_reason("until test -f x; do sleep 1; done", background=True) is None
    assert guard.shell_reason("sleep 60; git push", background=True) == guard.NO_PUSH


def test_a_subagent_needs_its_limits():
    assert "Scope:" in guard.brief_reason({"prompt": "Done when: tests pass"})
    assert "Done when:" in guard.brief_reason({"prompt": "Scope: one file"})
    assert guard.brief_reason({"prompt": "Goal: x\n**Scope:** one file\n- Done when: tests pass"}) is None


def test_a_subagent_may_not_edit_its_gates():
    event = {"tool_name": "Edit", "tool_input": {"file_path": "/r/.claude/hooks/guard.py"}}
    assert guard.reason(event) is None
    assert guard.reason({**event, "agent_id": "a1"})
    assert guard.reason({"tool_name": "Edit", "agent_id": "a1", "tool_input": {"file_path": "/r/tools/x.py"}}) is None


def run(name, text):
    return subprocess.run([sys.executable, str(HOOKS / f"{name}.py")], input=text, capture_output=True, text=True, timeout=20)


def test_the_hook_as_claude_code_calls_it():
    call = lambda c: run("guard", json.dumps({"tool_name": "Bash", "tool_input": {"command": c}}))
    assert (call("git push").returncode, call("git push").stderr.strip()) == (2, guard.NO_PUSH)
    assert call("git status").returncode == 0


@pytest.mark.parametrize("text", ["", "not json", "[]", "{}"])
def test_unreadable_input_is_refused(text):
    assert run("guard", text).returncode == 2


def test_an_agent_over_its_budget_is_told_to_hand_back(tmp_path):
    env = {"TMPDIR": str(tmp_path), "GAMELAB_AGENT_CALLS": "2"}
    call = lambda **e: subprocess.run([sys.executable, str(HOOKS / "agent_limit.py")], env=env, capture_output=True, text=True,
                                      input=json.dumps({"session_id": "s", "tool_name": "Bash", **e}), timeout=20)
    assert [call(agent_id="a").returncode for _ in range(3)] == [0, 0, 2]
    assert "hand back" in call(agent_id="a").stderr
    assert call(agent_id="a", tool_name="SubagentHandback").returncode == 0
    assert call(agent_id="b").returncode == 0 and call().returncode == 0


def test_an_agent_over_its_time_is_told_to_hand_back():
    assert limit.refusal(1, limit.SECONDS) is None and limit.refusal(1, limit.SECONDS + 1)


def test_scope_is_asked_for_work_only():
    ask = lambda p: run("scope", json.dumps({"prompt": p})).stdout.strip()
    assert ask("please build the new page for the season stages and test it") == scope.ASK
    assert ask("yes do it") == "" and ask("/office-hours tell me about the plan for this project") == ""


def test_the_gates_are_switched_on():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    pre = {m["matcher"]: m["hooks"][0]["command"] for m in settings["hooks"]["PreToolUse"]}
    assert any("guard.py" in c and all(t in k.split("|") for t in ("Bash", "Agent", "Edit", "Write")) for k, c in pre.items())
    assert "agent_limit.py" in pre["*"]
    assert "scope.py" in settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
    assert {"Bash(git push:*)", "Bash(gh pr merge:*)"} <= set(settings["permissions"]["deny"])
