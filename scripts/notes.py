"""Write results into the private notes checkout: add an entry, then commit and push it (ENV-7).

Why: this repository is public and holds no results. Measurements, fix records, leads, plans and review findings go to
a second, private checkout, the notes folder (`scripts/notes.py where` prints it), which
several sessions share. By hand that is an append, a data check, a commit, a rebase and a push each time.

    .venv/bin/python scripts/notes.py where
    .venv/bin/python scripts/notes.py check             # is the folder whole: the paths that the tools expect
    .venv/bin/python scripts/notes.py add KIND FILE     # FILE holds the entry, UTF-8
    .venv/bin/python scripts/notes.py push -m TEXT      # commit what `add` wrote, rebase on origin/main, push

KIND, and the file under NOTES/docs/ it goes to:
    journal, findings   journal.md, findings.md: appended; the file must exist
    lead:LD-n           leads/LD-n.md: created or appended
    plan:ITEM           plans/ITEM.md: created or appended (an addendum)
    review:ITEM         reviews/ITEM-n.md: each review is a new file, n is the next free number

`add` and the writing commands of `scripts/queue_row.py` take turns: each holds a lock (`flock`) on a file in the
checkout's git folder. Native Windows has no such lock, so there nothing protects two commands that run together.
`push` holds it from its look at the checkout to the end of its commit, not while it talks to origin.

The checkout must be on `main` and hold no change but those of `add` and of `scripts/queue_row.py`, which note the
SHA-256 of each file they wrote in the checkout's git folder; anything else is refused before a byte is written, and so
is an unfinished merge, rebase, cherry-pick or revert. An entry that is already there is refused.
`push` runs this repository's `check_no_game_data.py --staged` in the notes checkout before it commits, and commits
nothing when the index changed meanwhile. When the push is rejected it rebases and tries once more. An entry's text is
never printed.

Exit codes: 0 done; 1 the data check found something, nothing committed, or `check` misses a path; 2 refused or
bad use, nothing written; 3 no notes folder; 4 committed but not pushed (no network, a conflict, rejected twice): `push` again finishes it;
5 another command held the lock for 10 seconds, nothing written: run it again.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # native Windows
    fcntl = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gamelab import paths  # noqa: E402

DATA_CHECK = ROOT / "scripts" / "check_no_game_data.py"
# In the notes checkout's git folder: {path: [SHA-256 of the file as the tools wrote it, that of their file before it]}.
STATE = "gamelab-notes.json"
LOCK = "notes-tools.lock"  # beside STATE; empty, and it stays there: the lock is on the open file, not its existence
LOCK_WAIT = 10  # seconds
# What git keeps in its folder while a person's command is unfinished.
IN_PROGRESS = {"MERGE_HEAD": "merge", "CHERRY_PICK_HEAD": "cherry-pick", "REVERT_HEAD": "revert",
               "rebase-merge": "rebase", "rebase-apply": "rebase"}
KIND = re.compile(r"(journal|findings)|(lead):(LD-[0-9]+)|(plan|review):([A-Z]+-[0-9]+)")
EXPECTED = ("AGENTS.md", "queue.md", "decisions.md",
            *(f"docs/{name}" for name in ("journal.md", "findings.md", "plans", "reviews")))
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


@contextlib.contextmanager
def locked(notes):
    """Keep every other writing command out of the notes checkout, from before pending() until the file and the state
    are written. Stop(5) when another one holds the lock for LOCK_WAIT seconds. The system frees the lock when the
    process ends, however it ends. Without `fcntl` (native Windows) there is no protection."""
    if fcntl is None:
        yield
        return
    if git(notes, "rev-parse", "--absolute-git-dir").returncode:
        raise Stop(2, "refused: the notes folder is not a git checkout")
    try:
        file = open(state_file(notes).with_name(LOCK), "a")
    except OSError as e:
        raise Stop(2, f"refused: cannot open the lock file of the notes checkout ({type(e).__name__})") from None
    with file:
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise Stop(5, "refused: another command is writing to the notes checkout; run this again") from None
                time.sleep(0.05)
            except OSError as e:
                raise Stop(2, f"refused: the notes checkout cannot be locked ({type(e).__name__})") from None
        yield


def replace(notes, path, data, check=lambda: None):
    """Give `path` the content `data` in one step: a reader or a crash finds the old file or the new one, never a part.
    The mode stays. `check()` runs last before the step. The new file is made in the git folder, so that a crash leaves
    nothing stray in the notes."""
    temp = state_file(notes).with_name(f"notes-tools.{os.getpid()}.tmp")
    try:
        temp.write_bytes(data)
        if path.exists():
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
        check()
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def record(notes, ours, rel, digest):
    """Note that the file `rel` with this digest is the tools' own change; `ours` is what pending() gave. This comes
    before the file is written. A crash in between leaves the file as it was, so the digest of an earlier change stays."""
    ours[rel] = [digest, ours[rel]] if rel in ours else [digest]
    replace(notes, state_file(notes), json.dumps(ours).encode("utf-8"))


def write(notes, ours, rel, old, data):
    """Record and write the file `rel`, under locked(); `old` is the content that `data` was made from (None: no file)."""
    path = notes / rel

    def same():
        if (path.read_bytes() if path.is_file() else None) != old:
            raise Stop(2, f"refused: {rel} changed while this command ran; run it again")

    same()
    record(notes, ours, rel, hashlib.sha256(data).hexdigest())
    replace(notes, path, data, same)


def pending(notes):
    """{path: digest on disk} of the uncommitted files the tools wrote; Stop when the checkout is not one to write in."""
    top = git(notes, "rev-parse", "--show-toplevel")
    if top.returncode or Path(top.stdout.rstrip("\n")).resolve() != notes:
        raise Stop(2, "refused: the notes folder is not a git checkout")
    if (notes / "scripts" / Path(__file__).name).exists():
        raise Stop(2, "refused: the notes folder is a checkout of the code repository, and notes are private")
    for name, word in IN_PROGRESS.items():  # a commit would finish it, with commits that no data check read
        if state_file(notes).with_name(name).exists():
            raise Stop(2, f"refused: a {word} is in progress in the notes checkout; finish or abort it there first")
    if git(notes, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip() != "main":
        raise Stop(2, "refused: the notes checkout is not on main")
    try:
        ours = json.loads(state_file(notes).read_text(encoding="utf-8"))
        if not isinstance(ours, dict):
            raise ValueError
    except FileNotFoundError:
        ours = {}
    except ValueError:
        raise Stop(2, f"refused: {STATE} in the notes checkout's git folder is damaged") from None
    listed = must(notes, "status", "--porcelain", "-z", "-uall", "--no-renames").split("\0")
    changed = {entry[3:]: digest(notes / entry[3:]) for entry in listed if entry}
    # a plain string instead of a list: a state file from before a crash was allowed for
    other = [p for p, found in changed.items()
             if found is None or found not in ([ours[p]] if isinstance(ours.get(p), str) else ours.get(p, []))]
    if other:
        raise Stop(2, f"refused: the notes checkout has {len(other)} change(s) this command did not make: "
                      + ascii(other[:5]))
    return changed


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
    with locked(notes):
        ours = pending(notes)
        entry = read_entry(name).encode("utf-8")
        path, holders = target_of(notes, kind)
        rel = path.relative_to(notes).as_posix()
        if any(b"\n" + entry in b"\n" + f.read_bytes().replace(b"\r\n", b"\n") + b"\n" for f in holders):
            raise Stop(2, "refused: this entry is already in the notes")
        before = path.read_bytes() if path.is_file() else None
        old = before or b""
        gap = b"" if not old or old.endswith(b"\n\n") else b"\n" if old.endswith(b"\n") else b"\n\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        write(notes, ours, rel, before, old + gap + entry)  # bytes: the old text stays as it is, line ends are \n
        print(f"added: {rel}, {entry.count(bytes([10]))} lines; next: scripts/notes.py push -m TEXT")
        return 0


def check():
    notes = find_notes()
    missing = [name for name in EXPECTED if not (notes / name).exists()]
    print(f"notes: {len(EXPECTED) - len(missing)} of {len(EXPECTED)} expected paths")
    if missing:
        print(f"missing: {', '.join(missing)}")
    return 1 if missing else 0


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
    """Stage `files` and commit the whole index, under locked(). The index is what the data check read: with paths,
    `git commit` would read the files again, with any edit made since. The lock does not stop a person's `git add`, so
    an index that is no longer the one from before the check is not committed."""
    must(notes, "add", "--", *files)
    tree = must(notes, "write-tree")
    check = data_check(notes)
    if check.returncode:
        git(notes, "reset", "-q", "--", *files)
        print((check.stdout + check.stderr).strip(), file=sys.stderr)
        raise Stop(1 if check.returncode == 1 else 2, "data check failed: nothing committed")
    if git(notes, "write-tree").stdout != tree:
        git(notes, "reset", "-q", "--", *files)
        raise Stop(2, "refused: the notes checkout's index changed during the data check: nothing committed")
    if git(notes, "commit", "-q", "-m", text).returncode:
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
        files = [f for f in git(notes, "diff", "--name-only", "--diff-filter=U", "-z").stdout.split("\0") if f]
        git(notes, "rebase", "--abort")
        if not files:  # git does not start a rebase over an uncommitted change
            raise Stop(4, "not pushed: a change arrived in the notes checkout during the push; the commit stays, "
                          "run `push` again")
        raise Stop(4, f"not pushed: the rebase on origin/main stopped, conflicts in {ascii(files)}; "
                      "the commit stays, rebase it by hand")


def push(text):
    if not text.strip():
        raise Stop(2, "the commit message is empty")
    notes = find_notes()
    with locked(notes):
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
    sub.add_parser("check", help="count the paths that the tools expect in it")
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
        if args.cmd == "check":
            return check()
        print(f"notes: {find_notes()}")
        return 0
    except Stop as e:
        print(e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
