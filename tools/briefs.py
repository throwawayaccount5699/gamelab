"""Which heroes of a list have a hero brief, so that no search fields a hero whose skills nobody has read (OPT-63).

Why: AGENTS.md section 5 forbids a search with a hero whose skills were not read, and the check comes back before every
search. A brief names its heroes in its first line, `briefed hero ids: A,B,..` (READ IN the brief files under
`WORK/learn/briefs/`), in any case and after a byte-order mark too. A file without that first line (a mode brief, a script) briefs no hero and is only counted.

    .venv/bin/python -m tools.briefs covered --ids 12,34          # `heroes with a brief: N of M`, then the ids without
    .venv/bin/python -m tools.briefs covered --file FILE          # ids one a line, or separated by commas
    .venv/bin/python -m tools.briefs covered --file FILE --out F  # also writes the ids without a brief, one a line

Exit codes: 0 every hero has a brief, 1 some have none, 2 bad use, an unreadable file or a brief's header that is no
list of ids. `--out` must be a new file outside the repository. Reads files only: no battle, no request.
"""
import argparse
import re
import sys
from pathlib import Path

from gamelab.paths import ensure_outside_repo, work_dir

HEADER = "briefed hero ids:"
BRIEFS = "learn/briefs"


def parse_ids(text):
    """The distinct ids of `text`, in order; separators are commas and white space. ValueError names a bad item."""
    ids = []
    for item in re.split(r"[,\s]+", text.strip(", \t\r\n")):
        if not item:
            continue
        if not re.fullmatch(r"[0-9]+", item):
            raise ValueError(f"not a whole number: {item!r}")
        ids.append(int(item))
    return list(dict.fromkeys(ids))


def briefed(folder):
    """(ids with a brief, files with the header, files without it) of every file below `folder`."""
    ids, with_header, without = set(), 0, 0
    for path in sorted(p for p in Path(folder).rglob("*") if p.is_file()):
        with open(path, encoding="utf-8-sig", errors="replace") as f:  # -sig: a byte-order mark is no text
            line = f.readline()
        if not line.lower().startswith(HEADER):
            without += 1
            continue
        try:
            ids.update(parse_ids(line[len(HEADER):]))
        except ValueError as e:
            raise ValueError(f"{path}: {e}") from None
        with_header += 1
    return ids, with_header, without


def covered(args):
    ids = parse_ids(args.ids if args.file is None else Path(args.file).read_text(encoding="utf-8"))
    if not ids:
        raise ValueError("no hero ids given")
    out = ensure_outside_repo(args.out) if args.out else None
    folder = work_dir(BRIEFS)
    have, with_header, without = briefed(folder)
    missing = [i for i in ids if i not in have]
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "x", encoding="utf-8", newline="\n") as f:
            f.writelines(f"{i}\n" for i in missing)
    print(f"brief files: {with_header} with hero ids, {without} without ({folder})")
    print(f"heroes with a brief: {len(ids) - len(missing)} of {len(ids)}")
    if missing:
        print("without a brief: " + ",".join(map(str, missing)))
    return 1 if missing else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="tools.briefs", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("covered", help="which heroes of a list have a brief")
    given = p.add_mutually_exclusive_group(required=True)
    given.add_argument("--ids", help="hero ids, separated by commas")
    given.add_argument("--file", help="file with hero ids, one a line")
    p.add_argument("--out", help="new file for the ids without a brief, one a line")
    args = parser.parse_args(argv)
    try:
        return covered(args)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
