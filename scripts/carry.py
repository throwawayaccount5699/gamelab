"""Carry a branch of the private archive onto the public history, as one clean commit (ENV-7).

Why: the public repository starts from one commit with no parent, so an archive branch cannot be merged or rebased
into it: that would bring the old commits and their identities along. This takes only the branch's change. It makes
a throwaway squash of the branch on the main it grew from and cherry-picks that, a three-way merge that honours the
`union` files of `.gitattributes`. A dry run on six branches gave the same trees and the same conflicted paths as
`git merge-tree` (MEASURED 2026-12-23, 6 of 6).

    .venv/bin/python scripts/carry.py start BRANCH --base-ref REF
    .venv/bin/python scripts/carry.py text FILE
    .venv/bin/python scripts/carry.py commit --message FILE

Run it in a clean worktree of the checkout that holds BRANCH, on the commit to build on.

`start` stages the change and prints `carry BRANCH: F files, K conflicts` and each conflicted path. REF is the main
the branch grew from, and must be an ancestor of it. Resolve the conflicts and `git add` them. A notes path
(NOTES_PATHS of check_personal.py) lives in the notes folder, not here: `start` takes each one out of the index and
the working tree, a conflict on it included, and prints `dropped: K notes paths`.
`text` prints a pull request text rewritten for the new repository. `#N` becomes `archive PR N`, a commit id gets
`archive commit` before it, a `Depends on:` line goes, and a first line says where the text comes from. Only an id
that this repository knows as a commit counts (a battle or engine digest looks the same); an id inside a longer code
span or a code block stays as it is, so that a quoted command stays whole. The text goes through the check
of pr_open.py first; a text it refuses is not printed.
`commit` refuses conflicts, conflict markers and changes that are not staged. It runs the data check on the staged
files and the personal check on them and on the message, compared with the notes folder ($GAMELAB_NOTES_DIR, else
`afk-notes/` beside the main checkout), without which it refuses, then commits with the noreply identity of
`gh api user`, dated in UTC. Both are set in the environment of the child process only: no git config is written. It
never pushes.

Exit codes: 0 done; 1 the data check or the personal check did not pass, or is missing (nothing committed, no text
printed); 2 bad use, a dirty worktree, nothing to commit, git failing, or a text's check that could not run;
3 conflicts to resolve; 5 gh failing.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import pr_open  # noqa: E402
from check_personal import is_notes_path  # noqa: E402

STATE = "gamelab-carry.json"  # in the worktree's own git folder: what `start` staged, for `text` and `commit`
THROWAWAY = ("carry", "carry@example.com")  # identity of the squash commit, which no ref ever holds

FENCE = re.compile(r"\s*(```|~~~)")
DEPENDS = re.compile(r"[\s>*_-]*depends on[\s*_]*:", re.IGNORECASE)
# `GH-N` is a link on GitHub as well. Not `page.md#12`, `owner/name#12`, `&#12;` or a colour like #123456.
NUMBER = re.compile(r"(?:\b(?:PR|pull request) )?(?<![\w&/#])(?:#|GH-)(\d{1,5})(?!\w)")
COMMIT_ID = re.compile(r"(?<![\w/-])[0-9a-f]{7,40}(?![\w-])")
CODE_SPAN = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")


class Stop(Exception):
    """Ends the command: the exit code and the line to print."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def gh(*args):
    try:
        p = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError:
        raise Stop(5, "gh is not installed") from None
    if p.returncode:
        raise Stop(5, f"gh {' '.join(args[:2])} failed: {p.stderr.strip()[:200]}")
    return p.stdout


def identity_env(name, mail):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE")}
    env.update(TZ="UTC", GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=mail, GIT_COMMITTER_NAME=name,
               GIT_COMMITTER_EMAIL=mail)
    return env


class Git:
    """git in one worktree."""

    def __init__(self, cwd):
        self.top = cwd
        self.top = self("rev-parse", "--show-toplevel")

    def run(self, *args, env=None, stdin=None):
        # rerere could replay an old resolution unseen
        return subprocess.run(["git", "-c", "rerere.enabled=false", *args], cwd=self.top, env=env, input=stdin,
                              capture_output=True, text=True, encoding="utf-8", errors="surrogateescape")

    def __call__(self, *args, **kw):
        p = self.run(*args, **kw)
        if p.returncode:
            lines = (p.stderr or p.stdout).strip().splitlines() or ["no message"]
            raise Stop(2, f"git {args[0]} failed: {lines[-1]}")
        return p.stdout.strip()

    def names(self, *args):
        return sorted({n for n in self(*args, "-z").split("\0") if n})

    def commit(self, rev):
        p = self.run("rev-parse", "--verify", "--quiet", "--end-of-options", rev + "^{commit}")
        if p.returncode:
            raise Stop(2, f"{rev}: no such commit here")
        return p.stdout.strip()

    def ancestor(self, a, b):
        return self.run("merge-base", "--is-ancestor", a, b).returncode == 0

    def unmerged(self):
        return self.names("diff", "--name-only", "--diff-filter=U")

    def state_file(self):
        return Path(self.top, self("rev-parse", "--git-path", STATE))


def read_state(git):
    try:
        return json.loads(git.state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_text(path, cwd):
    try:
        return Path(cwd, path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(2, f"cannot read {path}: {type(e).__name__}") from None


def start(git, branch, base_ref, out):
    if git("status", "--porcelain"):
        raise Stop(2, "the worktree is not clean: commit the started carry or clean up first")
    tip, ref, head = git.commit(branch), git.commit(base_ref), git.commit("HEAD")
    if not git.ancestor(ref, tip):
        fork = git.run("merge-base", ref, tip).stdout.strip()
        hint = f"; they meet at {fork[:7]}: give the main it grew from" if fork else "; they share no commit"
        raise Stop(2, f"{base_ref} is not an ancestor of {branch}{hint}")
    git.state_file().unlink(missing_ok=True)
    conflicts, files, dropped = [], [], []
    if not git.ancestor(tip, head):
        env = identity_env(*THROWAWAY)
        base = git("merge-base", ref, tip)
        squash = git("commit-tree", tip + "^{tree}", "-p", base, "-m", "carry", env=env)
        p = git.run("cherry-pick", "-n", squash, env=env)
        conflicts = git.unmerged()
        if p.returncode and not conflicts:
            raise Stop(2, f"git cherry-pick failed: {(p.stderr.strip().splitlines() or ['no message'])[0]}")
        staged = ("diff", "--cached", "--no-renames", "--name-only", "HEAD")
        dropped = [path for path in sorted({*git.names(*staged), *conflicts}) if is_notes_path(path)]
        if dropped:
            git("rm", "-r", "-f", "--quiet", "--ignore-unmatch", "--", *(f":(literal){path}" for path in dropped))
            conflicts = git.unmerged()
        files = sorted({*git.names(*staged), *conflicts})
    if files:
        git.state_file().write_text(json.dumps({"branch": branch, "tip": tip, "head": head}) + "\n",
                                    encoding="utf-8", newline="\n")
    print(f"carry {branch}: {len(files)} files, {len(conflicts)} conflicts", file=out)
    for path in conflicts:
        print(f"  {path}", file=out)
    print(f"dropped: {len(dropped)} notes paths", file=out)
    return 3 if conflicts else 0


def check(git, script, *args, out):
    """Run a check of scripts/ in the worktree. A check that is not there has not passed."""
    path = SCRIPTS / script
    if not path.is_file():
        raise Stop(1, f"scripts/{script} is missing: nothing committed")
    p = subprocess.run([sys.executable, "-I", str(path), *args], cwd=git.top, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode:
        print((p.stdout + p.stderr).rstrip(), file=out)
        raise Stop(1, f"{script} {args[0]}: exit {p.returncode}, nothing committed")


def noreply(gh):
    try:
        user = json.loads(gh("api", "user"))
        login, number = user["login"], int(user["id"])
    except (ValueError, KeyError, TypeError):
        raise Stop(5, "gh api user gave no login and id") from None
    return login, f"{number}+{login}@users.noreply.github.com"


def commit(git, message, cwd, gh, out):
    if not read_text(message, cwd).strip():
        raise Stop(2, "the message file is empty")
    message = str(Path(cwd, message).resolve())
    conflicts = git.unmerged()
    if conflicts:
        raise Stop(3, "conflicts to resolve and add: " + ", ".join(conflicts))
    state = read_state(git)
    if not state or state["head"] != git.commit("HEAD") or not git.names("diff", "--cached", "--name-only", "HEAD"):
        raise Stop(2, "nothing to commit: no started carry on this commit")
    found = git.run("diff", "--cached", "--check", "--no-ext-diff", "HEAD", env={**os.environ, "LC_ALL": "C"}).stdout
    markers = [line for line in found.splitlines() if line.endswith(": leftover conflict marker")]
    if markers:
        raise Stop(3, "\n".join(markers))
    if git.names("diff", "--name-only") or git.names("ls-files", "--others", "--exclude-standard"):
        raise Stop(2, "some changes are not staged: add them or remove them, the checks read what is staged")
    check(git, "check_no_game_data.py", "--staged", out=out)
    check(git, "check_personal.py", "--staged", "--require-local", "--require-notes", out=out)
    check(git, "check_personal.py", "--text", message, "--require-local", "--require-notes", out=out)
    # no signature: a key names its owner
    git("commit", "--quiet", "--no-gpg-sign", "--cleanup=whitespace", "-F", message, env=identity_env(*noreply(gh)))
    git.state_file().unlink(missing_ok=True)
    print(f"carried: 1 commit {git('rev-parse', 'HEAD')[:7]}, tree {git('rev-parse', 'HEAD^{tree}')[:7]}, "
          f"{git('rev-list', '--count', 'HEAD')} commits reachable", file=out)
    return 0


def known_commits(git, text):
    ids = sorted(set(COMMIT_ID.findall(text)))
    if not ids:
        return set()
    lines = git("cat-file", "--batch-check=%(objecttype)", stdin="\n".join(ids) + "\n").splitlines()
    return {i for i, kind in zip(ids, lines, strict=True) if kind == "commit"}


def rewrite(text, commits):
    """`text` with the archive's numbers and commit ids marked as such; `commits` are the ids that are commits."""
    def mark(plain):
        return COMMIT_ID.sub(lambda m: ("archive commit " if m[0] in commits else "") + m[0], plain)

    def line_ids(line):
        done, at = [], 0
        for m in CODE_SPAN.finditer(line):
            done += [mark(line[at:m.start()]), "archive commit " if m[2].strip() in commits else "", m[0]]
            at = m.end()
        return "".join(done) + mark(line[at:])

    out, fence = [], None
    for line in text.splitlines():
        if DEPENDS.match(line):
            continue
        m = FENCE.match(line)
        if fence is None and not m:
            line = line_ids(line)
        elif fence is None:
            fence = m[1]
        elif m and m[1] == fence:
            fence = None
        out.append(NUMBER.sub(r"archive PR \1", line))
    return "\n".join(out).strip("\n") + "\n"


def text(git, path, cwd, out):
    body = read_text(path, cwd)
    body = ("Carried from a private archive; the numbers below were measured there.\n\n"
            + rewrite(body, known_commits(git, body)))
    with tempfile.TemporaryDirectory() as d:
        checked = Path(d, "text.md")
        checked.write_text(body, encoding="utf-8", newline="\n")
        code, missing = pr_open.check("text", checked)
    if code:
        raise Stop(1 if code == 1 else 2, "the personal check " + (
            "found something" if code == 1 else "could not run") + ": text not printed")
    if missing:
        print(f"personal check: not everything was compared ({', '.join(missing)})", file=sys.stderr)
    out.write(body)
    return 0


def main(argv=None, gh=gh, cwd=None, out=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("start", help="stage the change of BRANCH on this commit")
    p.add_argument("branch", metavar="BRANCH")
    p.add_argument("--base-ref", required=True, metavar="REF", help="the main the branch grew from")
    p = sub.add_parser("text", help="print a pull request text rewritten for the new repository")
    p.add_argument("file", metavar="FILE")
    p = sub.add_parser("commit", help="check and commit what is staged")
    p.add_argument("--message", required=True, metavar="FILE")
    a = ap.parse_args(argv)
    cwd, out = str(cwd or Path.cwd()), out or sys.stdout
    try:
        git = Git(cwd)
        if a.command == "start":
            return start(git, a.branch, a.base_ref, out)
        if a.command == "text":
            return text(git, a.file, cwd, out)
        return commit(git, a.message, cwd, gh, out)
    except Stop as e:
        print(f"carry: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
