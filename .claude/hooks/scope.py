#!/usr/bin/env python3
"""UserPromptSubmit: asks for goal, scope and finish line before work starts (maintainer request 2026-12-29).

It never blocks. A command (`/name`) and an answer of a few words add nothing, so they cost no tokens.
"""
import json
import sys

SHORT = 8  # words
ASK = ("If this message starts new work, first restate in three short lines: Goal, Scope (what is in and what is out), Done when. "
       "Take them from the message and the task in progress. If one is missing and changes what you would do, ask before "
       "you start. The work ends as a checked result or as questions for the maintainer.")


def context(prompt):
    prompt = prompt.strip()
    return "" if prompt.startswith("/") or len(prompt.split()) < SHORT else ASK


if __name__ == "__main__":
    try:
        text = context(str(json.load(sys.stdin).get("prompt", "")))
    except (ValueError, AttributeError):  # no JSON, or JSON that is no object: say nothing, never block
        text = ""
    if text:
        print(text)
