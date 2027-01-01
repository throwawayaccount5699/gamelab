"""Run one of the project's agents with `claude -p` on an API key, so that API credits pay and not the plan's limits.

    .venv/bin/python scripts/credit_agent.py AGENT [--budget USD] < BRIEF   # start it in the background

AGENT is a file of .claude/agents; its model, effort, turns and worktree hold as they do for the Agent tool. The brief
needs `Scope:` and `Done when:`, and the hooks hold the agent to a subagent's folders, calls and time. It prints the
agent's answer, then what it cost and which login paid.

The key is WORK/keys/anthropic-api.key, readable by the user alone. Without it nothing runs: a session that fell back to
the plan's login would spend what this is meant to save.

shortcut: the agent's own commands can read the key in their environment; use a key with a spend limit of its own.

Exit codes: 0 done; 1 the agent failed, or something else than the key paid; 2 bad use, or no key.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gamelab import paths  # noqa: E402

SECONDS = 7200  # as .claude/hooks/agent_limit.py
KEY = "ANTHROPIC_API_KEY"


def command(agent, budget, now):
    """The `claude` command for an agent of .claude/agents, with the limits its file names."""
    head = (ROOT / ".claude" / "agents" / f"{agent}.md").read_text(encoding="utf-8").split("---\n", 2)[1]
    has = dict(re.findall(r"^(\w+): ?(.*)$", head, re.M))
    tree = ["--worktree", f"{agent}-{now}"] if has.get("isolation") == "worktree" else []
    return ["claude", "-p", "--agent", agent, "--model", has["model"], "--effort", has["effort"], "--max-turns", has["maxTurns"],
            "--max-budget-usd", str(budget), "--permission-mode", "bypassPermissions", "--output-format", "stream-json",
            "--verbose", *tree]


def environment(key, env):
    """`env` with the key, without the login and the marks of the session that started this."""
    return {**{k: v for k, v in env.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}, KEY: key}


def report(lines):
    """(the text to print, the exit code) from the lines of `--output-format stream-json`."""
    start, end = {}, {}
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("type") == "system" and row.get("subtype") == "init":
            start = row
        elif row.get("type") == "result":
            end = row
    paid = start.get("apiKeySource")
    good = bool(end) and not end.get("is_error") and paid == KEY
    text = end.get("result") or f"no answer: {end.get('subtype', 'the session ended early')}"
    return (f"{text}\n\ncredit_agent: {'done' if good else 'FAILED'}; about ${end.get('total_cost_usd', 0):.2f}; "
            f"paid by {paid or 'unknown'}; folder {start.get('cwd', 'unknown')}"), 0 if good else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("agent", choices=sorted(p.stem for p in (ROOT / ".claude" / "agents").glob("*.md")))
    ap.add_argument("--budget", type=float, default=5, help="stop at about this many dollars (default 5)")
    a = ap.parse_args(argv)
    file = paths.work_dir("keys") / "anthropic-api.key"
    if not file.is_file() or file.stat().st_mode & 0o077 or not (key := file.read_text(encoding="utf-8").strip()):
        print(f"credit_agent: no key: {file} must hold one and be readable by you alone (chmod 600)", file=sys.stderr)
        return 2
    brief = sys.stdin.read()
    missing = [w for w in ("Scope:", "Done when:") if not re.search(r"^\W*" + w, brief, re.M | re.I)]
    if missing:
        print(f"credit_agent: the brief has no {' and no '.join(missing)}", file=sys.stderr)
        return 2
    try:
        p = subprocess.run(command(a.agent, a.budget, int(time.time())), cwd=ROOT, env=environment(key, os.environ), input=brief,
                           stdout=subprocess.PIPE, text=True, errors="replace", timeout=SECONDS)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"credit_agent: FAILED: {type(e).__name__}", file=sys.stderr)
        return 1
    text, code = report(p.stdout.splitlines())
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
