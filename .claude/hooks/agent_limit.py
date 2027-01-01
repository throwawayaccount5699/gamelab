#!/usr/bin/env python3
"""PreToolUse gate for subagents: a budget of tool calls and of time, so that none runs on unseen.

Why: 130 of the 974 subagents in this project's history went past 150 turns and 138 lived over two hours, while the
median was 54 turns (counted 2026-12-29). `maxTurns` in an agent file holds only the agents that have one; this holds
all of them. The main session has no `agent_id` and no budget here. Over budget, every further call is refused with the
request to hand back, so the work so far reaches the session that asked for it.

shortcut: the count is one line appended a call, in the temporary folder; a restart of the computer clears it.
"""
import json
import os
import re
import sys
import tempfile
import time

CALLS = int(os.environ.get("GAMELAB_AGENT_CALLS", "150"))
SECONDS = int(os.environ.get("GAMELAB_AGENT_SECONDS", "7200"))
HAND_BACK = {"SubagentHandback", "SendMessage", "TaskStop"}  # what a subagent needs to end cleanly


def refusal(calls, seconds):
    if calls <= CALLS and seconds <= SECONDS:
        return None
    return (f"Budget used up ({calls} calls, {int(seconds // 60)} minutes; the limits are {CALLS} and {SECONDS // 60}). Stop now and "
            "hand back: what is done, what is not, and what you would do next.")


def spend(folder, session, agent, now):
    """(calls with this one, seconds since the first)."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, re.sub(r"\W", "_", f"{session}-{agent}"))
    with open(path, "a+", encoding="utf-8", newline="\n") as f:
        f.write(f"{now}\n")
        f.flush()
        f.seek(0)
        lines = f.read().split()
    return len(lines), now - float(lines[0])


def main():
    try:
        event = json.load(sys.stdin)
        agent = event.get("agent_id") or event.get("agent_type")  # `claude -p --agent` has only a type
        if not agent or event.get("tool_name") in HAND_BACK:
            return 0
        folder = os.path.join(tempfile.gettempdir(), "gamelab-agent-budget")
        why = refusal(*spend(folder, event.get("session_id", ""), agent, time.time()))
    except (ValueError, AttributeError, OSError) as e:
        print(f"agent_limit could not count this call: {type(e).__name__}", file=sys.stderr)
        return 1  # shown, but lets the call pass: guard.py is the gate that must fail closed
    if why:
        print(why, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
