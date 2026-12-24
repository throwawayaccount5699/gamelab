"""Find the command for a chore without reading every docstring (ENV-4).

Why: `tools/` and `scripts/` hold dozens of small commands; an agent that wants one read 80 docstrings to find it
(READ IN CODE: AGENTS.md section 3 lists them only in part). This searches their first docstring lines, and checks
that each chore in the table "Repeated work and its command" of docs/design.md has a command that exists.

    .venv/bin/python scripts/cmds.py WORD [WORD...]   # up to 12 `path: first docstring line`, WORD in the first 15 lines
    .venv/bin/python scripts/cmds.py --chores         # `chores with a command: N of M`, then the missing rows

Exit codes: 0 found (or all chores have a command), 1 no hit (or chores missing), 2 bad use or the table missing.
Reads files with `ast`; imports nothing. A chore's command exists when its first word names a file (`scripts/x.py`,
or `python -m tools.x` for `tools/x.py`) and every lowercase subcommand or `--flag` after it appears in that file.
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_HITS = 12
HEAD_LINES = 15
SECTION = "## Repeated work and its command"


def _doc(path):
    """The docstring of `path`, or None if it has none; raises on a file that cannot be parsed."""
    return ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))


def search(words, root=ROOT):
    """Return (hits, unreadable): hits are `path: first line`, unreadable are paths that failed to parse."""
    hits, bad = [], []
    for sub in ("tools", "scripts"):
        for path in sorted((root / sub).glob("*.py")):
            rel = f"{sub}/{path.name}"
            try:
                doc = _doc(path)
            except (SyntaxError, ValueError, UnicodeDecodeError):
                bad.append(rel)
                continue
            if not doc:
                continue
            lines = doc.splitlines()
            head = "\n".join(lines[:HEAD_LINES]).lower()
            if all(w.lower() in head for w in words):
                hits.append(f"{rel}: {lines[0].strip()}")
    return hits, bad


def table_rows(text):
    """Rows (chore, command cell) of the chores table in design.md text; None when the section is missing."""
    if SECTION not in text:
        return None
    body = text.split(SECTION, 1)[1]
    body = re.split(r"\n## ", body, maxsplit=1)[0]
    rows = []
    for line in body.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or cells[0].lower() == "chore" or set(cells[0]) <= set("-: "):
            continue
        rows.append((cells[0], cells[1].strip("` ")))
    return rows


def command_exists(cmd, root=ROOT):
    """True when the command's file exists and its subcommands and flags appear in it."""
    words = cmd.replace("`", "").split()
    if words[:2] == ["python", "-m"] or words[:2] == [".venv/bin/python", "-m"]:
        words = words[2:]
    elif words and words[0] in ("python", ".venv/bin/python"):
        words = words[1:]
    if not words:
        return False
    first = words[0]
    if re.fullmatch(r"(tools|gamelab)(\.\w+)+", first):
        path = root / (first.replace(".", "/") + ".py")
    else:
        path = root / first
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    for w in words[1:]:
        if re.fullmatch(r"-{0,2}[a-z][a-z-]*", w) and w not in text:
            return False
    return True


def chores(root=ROOT):
    """Return (have, total, missing names), or None when the table is missing."""
    design = root / "docs" / "design.md"
    rows = table_rows(design.read_text(encoding="utf-8")) if design.is_file() else None
    if not rows:
        return None
    missing = [name for name, cmd in rows if not cmd or not command_exists(cmd, root)]
    return len(rows) - len(missing), len(rows), missing


def main(argv, root=ROOT, out=None):
    out = out or sys.stdout
    args = argv[1:]
    if args == ["--chores"]:
        res = chores(root)
        if res is None:
            print(f"no table '{SECTION[3:]}' in docs/design.md", file=out)
            return 2
        have, total, missing = res
        print(f"chores with a command: {have} of {total}", file=out)
        for name in missing:
            print(f"missing: {name}", file=out)
        return 0 if have == total else 1
    if not args or any(a.startswith("--") for a in args):
        print("usage: cmds.py WORD [WORD...] | --chores", file=out)
        return 2
    hits, bad = search(args, root)
    for h in hits[:MAX_HITS]:
        print(h, file=out)
    if len(hits) > MAX_HITS:
        print(f"+{len(hits) - MAX_HITS} more", file=out)
    for b in bad:
        print(f"{b}: unreadable", file=out)
    if not hits:
        print(f"no command mentions: {' '.join(args)}", file=out)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
