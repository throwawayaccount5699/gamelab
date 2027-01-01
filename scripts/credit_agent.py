"""Run one of the project's agents with `claude -p` on an API key, so that API credits pay and not the plan's limits.

    .venv/bin/python scripts/credit_agent.py AGENT [--budget USD] < BRIEF   # start it in the background

AGENT is a file of .claude/agents; its model, effort, turns and worktree hold as they do for the Agent tool. The brief
needs `Scope:` and `Done when:`, and the hooks hold the agent to a subagent's folders, calls and time. It prints the
agent's answer, then what it cost and which login paid.

At the limit of two hours, at Ctrl-C and at SIGTERM or SIGHUP it ends the agent with every command that the agent started,
and prints the agent's last words. Runs that scripts/pc.py started through systemd-run go on: they are no descendants
of the agent. After SIGKILL of this script the agent goes on too.

The key is WORK/keys/anthropic-api.key, readable by the user alone. Without it nothing runs: a session that fell back to
the plan's login would spend what this is meant to save.

shortcut: the agent's own commands can read the key in their environment; use a key with a spend limit of its own.

Exit codes: 0 done; 1 the agent failed, or something else than the key paid; 2 bad use, or no key;
128 + n ended by signal n.
"""
import argparse
import contextlib
import ctypes
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import pc_remote  # noqa: E402
from gamelab import paths  # noqa: E402

SECONDS = 7200  # as .claude/hooks/agent_limit.py
GRACE = 10  # seconds between SIGTERM and SIGKILL
LAST = 10  # texts that are shown of an agent without an answer
KEY = "ANTHROPIC_API_KEY"
MARK = "GAMELAB_CREDIT_AGENT"  # in the environment of what an agent starts, unless a command drops it
SUBREAPER = 36  # PR_SET_CHILD_SUBREAPER of Linux: a descendant whose parent has ended becomes this script's child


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


def words(row):
    """The texts of an "assistant" line; none of a subagent's."""
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) and not row.get("parent_tool_use_id") else None
    return [b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str)] if isinstance(content, list) else []


def report(lines, stopped=None):
    """(the text to print, the exit code) from the lines of `--output-format stream-json`; `stopped` says why it was ended."""
    start, end, said = {}, {}, []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if row.get("type") == "system" and row.get("subtype") == "init":
            start = row
        elif row.get("type") == "assistant":
            said += words(row)
        elif row.get("type") == "result":
            end = row
    paid, usd = start.get("apiKeySource"), end.get("total_cost_usd")
    good = bool(end) and not end.get("is_error") and paid == KEY and not stopped
    text = end.get("result") or "\n\n".join(
        [f"no answer: {stopped or end.get('subtype', 'the session ended early')}", *(["its last words:"] if said else []), *said[-LAST:]])
    cost = f"about ${usd:.2f}" if isinstance(usd, (int, float)) else "cost unknown"
    return (f"{text}\n\ncredit_agent: {'done' if good else 'FAILED'}{f' ({stopped})' if stopped else ''}; {cost}; "
            f"paid by {paid or 'unknown'}; folder {start.get('cwd', 'unknown')}"), 0 if good else 1


def alive(mark, known, before):
    """{process: its start} of all with `mark` in their environment, of this script's children, of `known`, and of all that
    descend from them; none of `before`."""
    seen, found = {}, {}
    for pid in map(int, filter(str.isdecimal, os.listdir("/proc"))):
        with contextlib.suppress(OSError):  # it has ended, or is another user's
            state, parent, *more = Path(f"/proc/{pid}/stat").read_text(errors="replace").rpartition(")")[2].split()
            if state == "Z" or before.get(pid) == more[17]:
                continue
            seen[pid] = int(parent), more[17]
            if int(parent) == os.getpid() or known.get(pid) == more[17] or \
                    mark.encode() in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
                found[pid] = more[17]
    while new := {pid: begun for pid, (parent, begun) in seen.items() if parent in found and pid not in found}:
        found |= new
    return found


def end_all(mark, before):
    """End what alive() finds: SIGTERM once to each, SIGKILL after GRACE. What is left of it."""
    begun, known = time.monotonic(), {}
    while (left := alive(mark, known, before)) and (age := time.monotonic() - begun) < 2 * GRACE:
        for pid in left:
            if age >= GRACE or pid not in known:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(pc_remote.process_number(pid), signal.SIGKILL if age >= GRACE else signal.SIGTERM)
        known |= left
        time.sleep(0.1)
    with contextlib.suppress(ChildProcessError):  # the ended ones are this script's children now: none stays as a zombie
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    return left


def run(argv, env, brief):
    """(the lines that `argv` wrote, why it was stopped or None, the signal that stopped it or None)."""
    got = []  # a handler that raised could cut end_all() short
    for s in pc_remote.SIGNALS:
        if signal.getsignal(s) != signal.SIG_IGN:  # nohup
            signal.signal(s, lambda number, frame: got.append(signal.Signals(number)))
    mark, stopped, before = f"{os.getpid()}-{time.time_ns()}", None, {}
    if sys.platform.startswith("linux"):
        ctypes.CDLL(None).prctl(SUBREAPER, 1)
        before = alive(f"{MARK}={mark}", {}, {})
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out:  # no pipe: a command that lives on cannot hold it
        given.write(brief.encode())
        given.seek(0)
        end = time.monotonic() + SECONDS
        claude = subprocess.Popen(argv, cwd=ROOT, env={**env, MARK: mark}, stdin=given, stdout=out, start_new_session=True)
        while not stopped and (claude.poll() is None or got):  # also when it ended in the moment of the signal
            if got or time.monotonic() >= end:
                stopped = f"stopped by {got[0].name}" if got else f"stopped at the limit of {SECONDS // 60} minutes"
                if left := end_all(f"{MARK}={mark}", before):
                    print(f"credit_agent: still live after SIGKILL: {sorted(left)}", file=sys.stderr)
            else:
                time.sleep(0.1)
        out.seek(0)
        return out.read().decode(errors="replace").split("\n"), stopped, got[0] if stopped and got else None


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
        lines, stopped, number = run(command(a.agent, a.budget, int(time.time())), environment(key, os.environ), brief)
    except OSError as e:
        print(f"credit_agent: FAILED: {type(e).__name__}", file=sys.stderr)
        return 1
    text, code = report(lines, stopped)
    with contextlib.suppress(AttributeError):  # a StringIO has no reconfigure()
        sys.stdout.reconfigure(errors="backslashreplace")
    print(text)
    return 128 + number if number else code


if __name__ == "__main__":
    sys.exit(main())
