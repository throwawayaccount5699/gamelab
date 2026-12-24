"""Write results into the private notes checkout: add an entry, then commit and push it (ENV-7).

Why: this repository is public and holds no results. Measurements, fix records, leads, plans and review findings go to
a second, private checkout (`gamelab.paths.notes_dir`: GAMELAB_NOTES_DIR, else `afk-notes/` beside the repository),
which several sessions share. By hand that is an append, a data check, a commit, a rebase and a push each time.

    .venv/bin/python scripts/notes.py where
    .venv/bin/python scripts/notes.py add KIND FILE     # FILE holds the entry, UTF-8
    .venv/bin/python scripts/notes.py push -m TEXT      # commit what `add` wrote, rebase on origin/main, push

KIND, and the file under NOTES/docs/ it goes to:
    journal, findings   journal.md, findings.md: appended; the file must exist
    lead:LD-n           leads/LD-n.md: created or appended
    plan:ITEM           plans/ITEM.md: created or appended (an addendum)
    review:ITEM         reviews/ITEM-n.md: each review is a new file, n is the next free number

The checkout must be on `main` and hold no change but those of `add`, which notes the SHA-256 of each file it wrote in
the checkout's git folder; anything else is refused before a byte is written. An entry that is already there is refused.
`push` runs this repository's `check_no_game_data.py --staged` in the notes checkout before it commits. When the push is
rejected it rebases and tries once more. An entry's text is never printed.

Exit codes: 0 done; 1 the data check found something, nothing committed; 2 refused or bad use, nothing written; 3 no notes
folder; 4 committed but not pushed (no network, a conflict, rejected twice): `push` again finishes it.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gamelab import paths  # noqa: E402

DATA_CHECK = ROOT / "scripts" / "check_no_game_data.py"
STATE = "gamelab-notes.json"  # in the notes checkout's git folder: {path: SHA-256 of the file as `add` left it}
KIND = re.compile(r"(journal|findings)|(lead):(LD-[0-9]+)|(plan|review):([A-Z]+-[0-9]+)")
FOLDER = {"lead": "leads", "plan": "plans", "review": "reviews"}


class Stop(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def clean_env():
    """The environment without git's own pointers to another repository (set when a git hook is the caller)."""
    drop = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")
    return {**{k: v for k, v in os.environ.items() if k not in drop}, "GIT_TERMINAL_PROMPT": "0"}


def git(notes, *args):
    """The finished process. Its messages are not printed: they can hold the remote's URL."""
    try:
        return subprocess.run(["git", *args], cwd=notes, env=clean_env(), stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="surrogateescape")
    except FileNotFoundError:
        raise Stop(2, "git is not installed") from None


def must(notes, *args):
    p = git(notes, *args)
    if p.returncode:
        raise Stop(2, f"git {args[0]} failed in the notes checkout: run it there to see why")
    return p.stdout


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def find_notes():
    try:
        notes = paths.notes_dir()
    except paths.InsideRepoError as e:
        raise Stop(2, str(e)) from None
    if notes is None:
        raise Stop(3, "notes: not available")
    return notes


def state_file(notes):
    return Path(must(notes, "rev-parse", "--absolute-git-dir").strip()) / STATE


def pending(notes):
    """{path: digest} of the uncommitted files `add` wrote; Stop when the checkout is not one to write in."""
    top = git(notes, "rev-parse", "--show-toplevel")
    if top.returncode or Path(top.stdout.rstrip("\n")).resolve() != notes:
        raise Stop(2, "refused: the notes folder is not a git checkout")
    if (notes / "scripts" / Path(__file__).name).exists():
        raise Stop(2, "refused: the notes folder is a checkout of the code repository, and notes are private")
    if git(notes, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip() != "main":
        raise Stop(2, "refused: the notes checkout is not on main")
    try:
        ours = json.loads(state_file(notes).read_text(encoding="utf-8"))
    except FileNotFoundError:
        ours = {}
    except ValueError:
        raise Stop(2, f"refused: {STATE} in the notes checkout's git folder is damaged") from None
    listed = must(notes, "status", "--porcelain", "-z", "-uall", "--no-renames").split("\0")
    changed = [entry[3:] for entry in listed if entry]
    other = [p for p in changed if p not in ours or digest(notes / p) != ours[p]]
    if other:
        raise Stop(2, f"refused: the notes checkout has {len(other)} change(s) this command did not make: "
                      + ascii(other[:5]))
    return {p: ours[p] for p in changed}


def read_entry(name):
    """The entry with `\\n` line ends, without blank lines around it, ending in one `\\n`."""
    try:
        text = Path(name).read_text(encoding="utf-8-sig")  # universal newlines: \r\n is read as \n
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(2, f"cannot read the entry file ({type(e).__name__})") from None
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        raise Stop(2, "the entry file is empty")
    return "\n".join(lines) + "\n"


def target_of(notes, kind):
    """(the file to write, the files that may already hold the entry)."""
    m = KIND.fullmatch(kind)
    if not m:
        raise Stop(2, "unknown KIND: journal, findings, lead:LD-n, plan:ITEM or review:ITEM (ITEM like ENV-7)")
    if m[1]:
        path = notes / "docs" / f"{m[1]}.md"
        if not path.is_file():
            raise Stop(2, f"refused: the notes checkout has no docs/{m[1]}.md to append to")
        return path, [path]
    word, item = m[2] or m[4], m[3] or m[5]
    folder = notes / "docs" / FOLDER[word]
    if word != "review":
        path = folder / f"{item}.md"
        return path, [path] if path.is_file() else []
    numbered = {int(f.stem.rsplit("-", 1)[1]): f for f in folder.glob(f"{item}-*.md")
                if re.fullmatch(r"[0-9]+", f.stem.rsplit("-", 1)[1])}
    return folder / f"{item}-{max(numbered, default=0) + 1}.md", list(numbered.values())


def add(kind, name):
    notes = find_notes()
    ours = pending(notes)
    entry = read_entry(name).encode("utf-8")
    path, holders = target_of(notes, kind)
    rel = path.relative_to(notes).as_posix()
    if any(b"\n" + entry in b"\n" + f.read_bytes().replace(b"\r\n", b"\n") + b"\n" for f in holders):
        raise Stop(2, "refused: this entry is already in the notes")
    old = path.read_bytes() if path.is_file() else b""
    gap = b"" if not old or old.endswith(b"\n\n") else b"\n" if old.endswith(b"\n") else b"\n\n"
    ours[rel] = hashlib.sha256(old + gap + entry).hexdigest()
    path.parent.mkdir(parents=True, exist_ok=True)
    state_file(notes).write_text(json.dumps(ours), encoding="utf-8", newline="\n")
    with open(path, "ab") as f:  # bytes, so the old text stays as it is and line ends are \n on every system
        f.write(gap + entry)
    print(f"added: {rel}, {entry.count(bytes([10]))} lines; next: scripts/notes.py push -m TEXT")
    return 0


def data_check(notes):
    """This repository's data check on what is staged in the notes checkout. The work folder, which holds the keys it
    looks for, is passed as an absolute path: a relative GAMELAB_WORK_DIR means another folder from there."""
    try:
        work = paths.work_dir()
    except paths.InsideRepoError as e:
        raise Stop(2, str(e)) from None
    return subprocess.run([sys.executable, "-I", str(DATA_CHECK), "--staged"], cwd=notes,
                          env={**clean_env(), paths.WORK_DIR_ENV: str(work)}, capture_output=True, text=True,
                          errors="replace")


def commit(notes, files, text):
    must(notes, "add", "--", *files)
    check = data_check(notes)
    if check.returncode:
        git(notes, "reset", "-q", "--", *files)
        print((check.stdout + check.stderr).strip(), file=sys.stderr)
        raise Stop(1 if check.returncode == 1 else 2, "data check failed: nothing committed")
    if git(notes, "commit", "-q", "-m", text, "--", *files).returncode:
        git(notes, "reset", "-q", "--", *files)
        raise Stop(2, "git commit failed in the notes checkout (identity, or a hook): nothing committed")
    state_file(notes).unlink(missing_ok=True)


def rebase(notes):
    """Bring in origin's main; Stop(4) when it cannot be reached or conflicts, with the local commits as they were."""
    if git(notes, "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main").returncode:
        raise Stop(4, "not pushed: origin cannot be reached; the commit stays")
    if git(notes, "merge-base", "--is-ancestor", "origin/main", "HEAD").returncode == 0:
        return  # nothing new there, and a rebase would flatten a local merge
    if git(notes, "rebase", "-q", "origin/main").returncode:
        files = git(notes, "diff", "--name-only", "--diff-filter=U", "-z").stdout.split("\0")
        git(notes, "rebase", "--abort")
        raise Stop(4, f"not pushed: the rebase on origin/main stopped, conflicts in {ascii([f for f in files if f])}; "
                      "the commit stays, rebase it by hand")


def push(text):
    if not text.strip():
        raise Stop(2, "the commit message is empty")
    notes = find_notes()
    files = sorted(pending(notes))
    if files:
        commit(notes, files, text)
    for _ in range(2):
        rebase(notes)
        ahead = must(notes, "rev-list", "--count", "origin/main..HEAD").strip()
        if ahead == "0":
            print("notes: nothing to push")
            return 0
        if git(notes, "push", "-q", "origin", "HEAD:refs/heads/main").returncode == 0:
            print(f"pushed: {ahead} commit(s), {len(files)} file(s) in this one")
            return 0
    raise Stop(4, "not pushed: origin refused the push twice; the commit stays")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("where", help="print the notes folder")
    p = sub.add_parser("add", help="append an entry")
    p.add_argument("kind", metavar="KIND")
    p.add_argument("file", metavar="FILE")
    p = sub.add_parser("push", help="commit what `add` wrote, and push")
    p.add_argument("-m", dest="text", metavar="TEXT", required=True)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "add":
            return add(args.kind, args.file)
        if args.cmd == "push":
            return push(args.text)
        print(f"notes: {find_notes()}")
        return 0
    except Stop as e:
        print(e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
