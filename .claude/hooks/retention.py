#!/usr/bin/env python3
"""SessionStart: says so when Claude Code would delete the session history sooner than the maintainer decided.

Why: recurring mistakes are found in the history (maintainer decision 2026-12-29: kept 365 days). `cleanupPeriodDays`
is a setting of the user and not of this repository, so nothing here could hold it: a new machine, or a settings file
written again, starts at the default of 30 days and the history is gone before anybody looks. This reads the setting
where Claude Code reads it, the nearest file first, and prints one line for the session when it is missing or lower.
It never blocks and changes no file. Runs under the system's Python 3.9, standard library only.
"""
import json
import os
import sys

DAYS = 365
NAME = "cleanupPeriodDays"


def files(project, home):
    """The settings files that may hold the value, the one that wins first."""
    return [os.path.join(project, ".claude", "settings.local.json"), os.path.join(project, ".claude", "settings.json"),
            os.path.join(home, "settings.json")]


def found(paths):
    """(the value in force, the file that sets it), or (None, None) when no file sets it. A file that cannot be read
    counts as one that sets nothing."""
    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and NAME in data:
            return data[NAME], path
    return None, None


def warning(value, path):
    if isinstance(value, int) and not isinstance(value, bool) and value >= DAYS:
        return ""
    what = f"no settings file sets {NAME}, so the default holds" if path is None else f"{NAME} is {value!r} in {path}"
    return (f"History check: {what}; the maintainer decided {DAYS} days. Tell the maintainer in your first reply, and do "
            "not change the file yourself.")


def main():
    project = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    text = warning(*found(files(project, home)))
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
