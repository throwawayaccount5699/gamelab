#!/usr/bin/env python3
"""Stop: a turn does not end with a background agent or command still running unless the report names it.

Why: an agent that is started and forgotten goes on using its budget, and a report that says "done" hides it. Claude
Code gives a Stop hook the tasks that are still in flight (`background_tasks`) and the last message. When one runs that
the message does not name, the stop is refused once, with the list, so that the report gets a `Still running:` line or
the task is stopped by its id. With one task it is enough that the report says something still runs; with several, each
needs a word of its own. It refuses once only (`stop_hook_active`), and input it cannot read lets the turn end: a
session must never be trapped here.
Runs under the system's Python 3.9, standard library only.
"""
import json
import re
import sys

OVER = {"completed", "complete", "done", "failed", "error", "killed", "stopped", "cancelled", "canceled", "finished"}
PLAIN = {"with", "from", "this", "that", "into", "over", "then", "them", "they", "task", "agent", "bash", "command", "background"}


def running(event):
    tasks = event.get("background_tasks")
    return [t for t in tasks if isinstance(t, dict) and str(t.get("status", "running")).lower() not in OVER] \
        if isinstance(tasks, list) else []


def label(task):
    return " ".join(str(task.get("description") or task.get("type") or task.get("id") or "a task").split())[:80]


def says_running(message):
    return bool(re.search(r"still running|\b(?:is|are|keeps?)\b[^.\n]{0,40}\brunning\b"
                          r"|in the background|not finished|still going", message.lower()))


def named(task, message):
    """The report uses a word of this task's description (its first letters are enough: test, tests, testing), its type
    or its id."""
    text = message.lower()
    words = set(re.findall(r"[a-z0-9_-]{4,}", label(task).lower())) - PLAIN
    stems = {w[:4] for w in words} | ({str(task.get(k)).lower() for k in ("type", "id") if task.get(k)} - PLAIN)
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w), text) for w in stems) if stems else True


def refusal(event):
    if not isinstance(event, dict) or event.get("stop_hook_active"):
        return None
    message = str(event.get("last_assistant_message") or "")
    tasks = running(event)
    if not says_running(message):
        left = tasks
    elif len(tasks) == 1:  # one task, and the report says that something still runs: that is the one
        left = []
    else:
        left = [t for t in tasks if not named(t, message)]
    if not left:
        return None
    return (f"{len(left)} background task{'s' if len(left) > 1 else ''} still running and not named in your report: "
            f"{'; '.join(label(t) for t in left[:8])}. Wait for the notice, stop it by its task id, or end the report "
            "with a line `Still running: ...` that names each one and what it will bring.")


def main():
    try:
        why = refusal(json.load(sys.stdin))
    except Exception as e:  # never trap a session: say it and let the turn end
        print(f"loose_ends could not read this stop: {type(e).__name__}", file=sys.stderr)
        return 1
    if why:
        print(why, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
