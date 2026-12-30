#!/usr/bin/env python3
"""SessionStart: says so when a skill that an agent is told to read is not installed.

Why: the agents' skills live in `.claude/agent-skills/`, which git ignores and `scripts/agent_skills.py` fills. A fresh
checkout has none, and an agent told to read a missing file works on without it and says nothing or little. A new
worktree gets the folder from the main checkout (`.worktreeinclude`), so the main checkout is the place to look. This
reads the names from the agent definitions and prints one line for the session when one has no `SKILL.md`. It never
blocks and changes no file. Runs under the system's Python 3.9, standard library only.
"""
import glob
import os
import re
import sys

NAMED = re.compile(r"\.claude/agent-skills/([\w-]+)/SKILL\.md")


def named(project):
    """The skills the agent definitions name, sorted."""
    names = set()
    for path in glob.glob(os.path.join(project, ".claude", "agents", "*.md")):
        try:
            with open(path, encoding="utf-8") as f:
                names.update(NAMED.findall(f.read()))
        except (OSError, ValueError):
            continue
    return sorted(names)


def absent(project):
    return [n for n in named(project) if not os.path.isfile(os.path.join(project, ".claude", "agent-skills", n, "SKILL.md"))]


def warning(names):
    if not names:
        return ""
    return ("Skills check: the agents are told to read " + ", ".join(names) + ", and these are not installed. Run "
            "`.venv/bin/python scripts/agent_skills.py` in the main checkout before you send an agent, or tell the "
            "maintainer in your first reply.")


def main():
    text = warning(absent(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()))
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
