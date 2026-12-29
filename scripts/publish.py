"""The one way to write to the public repository: a finished item, a merge, a comment (ENV-7).

The maintainer runs scripts/ship.py, which uses this one: it shows what goes out, asks, publishes and merges.

Why: a habit is no check. A plain `git push`, a `gh pr create` or a clone without hooks must not be able to write there, so
the credential named in WORK/keys/publish.login is used by this script only. It asks macOS for the token once the
texts and the commit are checked (`land`: before the checks), and gives it to git and gh in the environment of each call
alone: it is never printed, written to a file or put on a command line.

The token is in a keychain of its own, ~/Library/Keychains/gamelab-ship.keychain-db, under the service `gamelab-ship` and
that login, spelled as in publish.login. That keychain has a password of its own, so macOS asks the maintainer while it is
locked; docs/design.md ("External tools") says how to make it. A login of `gh` is not used: every script can read it while
the maintainer is logged in. `gh` and git keep one of another account.

    .venv/bin/python scripts/publish.py item BRANCH --message FILE --body-file FILE [--draft]
    .venv/bin/python scripts/publish.py item BRANCH --message FILE --fix
    .venv/bin/python scripts/publish.py land N      # your own finished work; any other only if allowed
    .venv/bin/python scripts/publish.py comment N FILE

Run it in a checkout whose `origin` is the public repository, which the login in WORK/keys/publish.login owns.

`item` publishes finished work, one item or a batch of them (AGENTS.md, section 3), as ONE commit: the files of
BRANCH on `origin/main`, with the message in FILE, whose first line is the pull request's title too. Unfinished commits and their messages stay private. The commit carries that
login and its noreply address, and the UTC time of BRANCH's last commit, so the same item gives the same commit
and a run that stopped after the push can be repeated: an open pull request is not opened twice, but one that was closed
by hand gets a new one. Before the push it wants WORK/publish/BRANCH.read, the report of
whoever read the change, with these two lines:

    tree <id of BRANCH's tree>
    read N of N added lines, 0 gating

(N counts from the commit below: `origin/main`, or with `--fix` the published one; a binary file has no lines to read and is
refused), `check_personal.py` passing on the message, the body, the branch name and the commit, with the local list and the
notes, and `check_no_game_data.py` passing on every file of the commit. A branch that is public already is never
replaced: `--fix` adds one commit on top of it, as `origin/BRANCH` was last seen here. When main has moved on, the
published branch cannot be rebased: publish it under a new name.

`land` waits for the checks as `scripts/land.py N` does and then merges. Use it for your own finished work once its
checks are green, and for any other pull request only when the maintainer has allowed it. It posts nothing: a finished item leaves the open-items file
of the private notes. Without a notes checkout nothing is pushed. It wants the report on the head's tree too, and
every commit it merges must carry the identity that `item` gives: one that was added elsewhere, on the web page for
example, was read by no one. `comment` is `scripts/pr_open.py comment`.

Exit codes: 0 done; 1 a check found something, no report for this tree, or BRANCH is public with another commit; 2 bad
use, a checkout that is not clean or not of the public repository, or a plain
git or gh would use the credential of publish.login; 3 no WORK/keys/publish.login, or a check that had nothing to compare
with; 5 the keychain gave no token for that login, or git or gh failed; 8 rebase needed. `land` leaves with the codes of
scripts/land.py.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from time import sleep  # a name of its own: a test that replaces it leaves subprocess alone
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carry  # noqa: E402
import issue_row  # noqa: E402
import land  # noqa: E402
import pr_open  # noqa: E402
import publisher  # noqa: E402
from gamelab import paths  # noqa: E402
from issue_row import Stop  # noqa: E402
from notes import clean_env  # noqa: E402

STRICT = ("--require-local", "--require-notes")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git knows it in every repository
HELPER = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")  # it reads GH_TOKEN
SHIP = "gamelab-ship"  # the keychain and the service in it
PERSON = 300  # seconds for typing the password of the keychain
MAX_TITLE = 256  # ASSUMED: GitHub's limit; refused here, because gh would refuse it after the push


def run_git(*args, env=None, text=None):
    """The finished process, in this checkout."""
    try:
        return subprocess.run(["git", *args], cwd=issue_row.ROOT, env={**clean_env(), **(env or {})}, input=text,
                              capture_output=True, encoding="utf-8", errors="surrogateescape")
    except FileNotFoundError:
        raise Stop(5, "git is not installed") from None


def must(p):
    if p.returncode:
        raise Stop(5, f"git failed: {land.last_line(p)}")
    return p.stdout.strip()


def commit_id(ref):
    p = run_git("rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if p.returncode:
        raise Stop(2, f"{ref}: no such commit here")
    return p.stdout.strip()


def descends(commit, base):
    return run_git("merge-base", "--is-ancestor", base, commit).returncode == 0


def fetch_main():
    """The finished fetch of the public `main`, which anyone may read: no token, and no question on the terminal."""
    return run_git("fetch", "--no-tags", "origin", "main", env={"GIT_TERMINAL_PROMPT": "0"})


def target():
    """(the login, OWNER/NAME of the public repository), when `origin` fetches from it and pushes to it."""
    account = publisher.login()
    if account is None:
        raise Stop(3, "WORK/keys/publish.login is missing: it names the login that publishes")
    urls = {publisher.ask(["git", "remote", "get-url", "--all", *push, "origin"], clean_env()).strip()
            for push in ((), ("--push",))}
    remote = publisher.GITHUB.fullmatch(urls.pop())
    if urls or not remote or remote[1].split("/")[0].casefold() != account.casefold():
        raise Stop(2, "origin is not a repository of the login in WORK/keys/publish.login")
    return account, remote[1]


def ship_token(account):
    """The token of `account` from the maintainer's own keychain, "" when it is missing, stays locked or is not allowed."""
    chain = Path.home() / "Library" / "Keychains" / f"{SHIP}.keychain-db"
    return publisher.ask(["security", "find-generic-password", "-a", account, "-s", SHIP, "-w", str(chain)], clean_env(),
                         timeout=PERSON).strip()


class Door:
    """git and gh with the credential of publish.login, for `repo` only."""

    def __init__(self, account, repo):
        self.repo = repo
        default = issue_row.code_gh("api", "user", "--jq", ".login").strip(), publisher.git_login(repo)
        if account.casefold() in [login.casefold() for login in default]:
            raise Stop(2, "a plain git or gh here uses the credential of WORK/keys/publish.login, so everything could write "
                          "to the public repository: only this script may")
        self._token = ship_token(account)
        if not self._token:
            raise Stop(5, f"the {SHIP} keychain gave no token for the login in WORK/keys/publish.login: it is missing, "
                          "stayed locked, was not allowed, or has the login in another spelling")
        self.login, self.mail = carry.noreply(self.gh)
        if self.login.casefold() != account.casefold():
            raise Stop(5, "the token of the keychain is not the one named in WORK/keys/publish.login")
        if self.gh("api", "repos/{owner}/{repo}", "--jq", ".full_name").strip().casefold() != repo.casefold():
            raise Stop(2, "GitHub answers for another repository than origin names")

    def gh(self, *args):
        return issue_row.run_gh(issue_row.ROOT, args, env={"GH_TOKEN": self._token, "GH_REPO": self.repo})

    def git(self, *args):
        return run_git(*HELPER, *args, env={"GH_TOKEN": self._token, "GIT_ASKPASS": ""})


def check_read(branch, tree, parent):
    """(files, added lines, removed lines); Stop unless the reader's report is for this tree and covers every added line."""
    # Without the attributes of the files: `-diff` would leave a text out of the count, `diff` would count a binary.
    rows = must(run_git(f"--attr-source={EMPTY_TREE}", "diff", "--numstat", "-z", "--no-renames", "--no-ext-diff",
                        parent, tree)).split("\0")[:-1]
    added = removed = 0
    for number, gone, path in (row.split("\t", 2) for row in rows):
        if not number.isdigit():  # `-`
            raise Stop(1, f"{path!r} is a binary file, which no reader can read by lines: nothing pushed")
        added, removed = added + int(number), removed + int(gone)
    try:
        lines = (paths.work_dir("publish") / f"{branch}.read").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        lines = []
    if f"tree {tree}" not in lines or f"read {added} of {added} added lines, 0 gating" not in lines:
        raise Stop(1, f"WORK/publish/{branch}.read is no report on all {added} added lines of tree {tree}: "
                      "nothing pushed")
    return len(rows), added, removed


def check_commit(commits, *flags):
    return land.personal_check(commits, "--require-notes", *flags)


def check_head(door, branch, commits):
    """Stop unless every commit of the range has the identity `item` gives and the last one was read."""
    head = commits.rpartition("..")[2]
    for line in must(run_git("log", "--format=%h%x00%an%x00%ae%x00%cn%x00%ce", commits)).splitlines():
        commit, *who = line.split("\0")
        if who != [door.login, door.mail] * 2:
            raise Stop(1, f"commit {commit} was not made by scripts/publish.py: its author or committer is another")
    check_read(branch, must(run_git("rev-parse", head + "^{tree}")), head + "^")


def opened(door, branch, commit):
    """The address of the open pull request from `branch` at `commit`, or None."""
    found = door.gh("pr", "list", "--head", branch, "--json", "url,headRefOid,isCrossRepository")
    try:
        return next((pr["url"] for pr in json.loads(found)
                     if pr["headRefOid"] == commit and not pr["isCrossRepository"]), None)
    except (ValueError, KeyError, TypeError):
        raise Stop(5, "gh did not list the pull requests") from None


class Plan(NamedTuple):
    """A commit that is ready to go out: `ready` made and checked it, `send` pushes it."""
    account: str  # as WORK/keys/publish.login spells it
    repo: str
    branch: str
    title: str
    main: str  # the public main that everything was checked against
    parent: str
    commit: str
    tree: str
    who: tuple  # (name, mail) of the commit
    files: list  # the checked texts: branch, message and, without --fix, body
    counts: tuple  # (files, added lines, removed lines) from parent to commit


def ready(a, folder, again=False):
    """The Plan of `a`, with everything checked that needs no token; its texts are written to `folder`. With `again` a
    fix that is public already is planned once more, so that ship.py can go on with it."""
    account, repo = target()
    branch = a.branch
    texts = [("branch", branch.encode("utf-8")), ("message", pr_open.read_body(a.message, "the message"))]
    title = texts[1][1].decode("utf-8").split("\n")[0]
    if not title.strip() or not title.isprintable() or len(title) > MAX_TITLE:
        raise Stop(2, f"the message's first line is the title: 1 to {MAX_TITLE} characters")
    if not a.fix:
        texts.append(("body", pr_open.read_body(a.body_file)))
    if must(run_git("status", "--porcelain")):
        raise Stop(2, "the checkout is not clean")
    if branch == "main":
        raise Stop(2, "main is not an item")
    tip, main = commit_id(f"refs/heads/{branch}"), commit_id("refs/remotes/origin/main")
    if not descends(tip, main):
        raise Stop(8, f"rebase needed: {branch} does not descend from origin/main")
    parent = commit_id(f"refs/remotes/origin/{branch}") if a.fix else main
    if not descends(parent, main):
        raise Stop(8, f"main has moved past the published {branch}: publish it under a new name")
    tree = must(run_git("rev-parse", tip + "^{tree}"))
    message = texts[1][1].decode("utf-8")
    if again and parent != main:
        before = commit_id(parent + "^")
        if before != main and build(tip, tree, before, identity(account), message) == parent:
            parent = before
    if tree == must(run_git("rev-parse", parent + "^{tree}")):
        raise Stop(2, f"{branch} changes nothing")
    counts = check_read(branch, tree, parent)
    files = pr_open.check_texts(folder, texts, *STRICT)
    must(fetch_main())
    if commit_id("refs/remotes/origin/main") != main:
        raise Stop(8, f"rebase needed: main has moved, {branch} does not descend from it")
    who = identity(account)
    commit = build(tip, tree, parent, who, message)
    for name, check, known in (("game data", land.data_check, (1,)), ("personal", check_commit, (1, 3))):
        p = check(f"{parent}..{commit}")
        if p.returncode:
            print((p.stdout + p.stderr).strip(), file=sys.stderr)
            raise Stop(p.returncode if p.returncode in known else 2,
                       f"the {name} check of the commit did not pass: nothing pushed")
    return Plan(account, repo, branch, title, main, parent, commit, tree, who, files, counts)


def identity(account):
    """(login, noreply mail) of the login that publishes, as anyone may read them."""
    return carry.noreply(lambda *_: issue_row.code_gh("api", f"users/{account}"))


def build(tip, tree, parent, who, message):
    """The one commit: the same for the same input, so a run can be repeated."""
    when = must(run_git("show", "-s", "--format=%ct", tip))
    env = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
           for key, value in (("NAME", who[0]), ("EMAIL", who[1]), ("DATE", f"@{when} +0000"))}
    return must(run_git("commit-tree", tree, "-p", parent, "-F", "-", env={**env, "TZ": "UTC"}, text=message))


def send(a, plan, door, find=True):
    """Push the commit of `plan` and open its pull request; what is there already stays. The pull request's address: with
    --fix the open one's, None when GitHub shows none at this commit or, without `find`, when it was not asked."""
    branch, commit = plan.branch, plan.commit
    if (door.login, door.mail) != plan.who:
        raise Stop(5, "the token's login and mail are not the identity the commit was built with: nothing pushed")
    there = must(door.git("ls-remote", "origin", f"refs/heads/{branch}")).split("\t")[0]
    if there not in (commit, plan.parent if a.fix else ""):
        raise Stop(1, f"{branch} is on the public repository with another commit, which is never replaced: nothing "
                      "pushed (a fix goes on top with --fix)")
    must(fetch_main())  # once more: the question and the keychain may have taken minutes
    if commit_id("refs/remotes/origin/main") != plan.main:
        raise Stop(8, f"main has moved past the published {branch}: publish it under a new name" if there == commit else
                   f"rebase needed: main has moved, {branch} does not descend from it: nothing pushed")
    if there != commit:
        must(door.git("push", "--no-follow-tags", f"https://github.com/{plan.repo}.git",
                      f"{commit}:refs/heads/{branch}"))
    must(run_git("update-ref", f"refs/remotes/origin/{branch}", commit))  # a push to an address does not do it
    print(f"pushed: {branch} at {commit[:8]}, 1 commit on {plan.parent[:8]}")
    if a.fix:
        for n in range(land.MERGED_READS if find else 0):  # GitHub notices a push on its own time
            if n:
                sleep(land.MERGED_WAIT)
            url = opened(door, branch, commit)
            if url:
                print(url)
                return url
        return None
    try:
        url = there == commit and opened(door, branch, commit) or door.gh(
            "pr", "create", "--base", "main", "--head", branch, "--title", plan.title, "--body-file",
            str(plan.files[2]), *(["--draft"] if a.draft else [])).strip()
    except Stop as e:  # it may have worked all the same, so only a question tells
        try:
            url = opened(door, branch, commit)
        except Stop:
            raise Stop(5, f"{e}\n{branch} is pushed. NOT KNOWN whether its pull request was opened: run the same "
                          "command again") from None
        if not url:
            raise Stop(e.code, f"{e}\n{branch} is pushed without a pull request: run the same command again") from None
    print(url)
    return url


def item(a):
    with tempfile.TemporaryDirectory() as d:
        plan = ready(a, d)
        send(a, plan, Door(plan.account, plan.repo), find=False)
    return 0


def merge(a, door=None):
    door = door or Door(*target())

    def gh(*args):  # land.py knows a gh that fails as SystemExit, also after the push
        try:
            return door.gh(*args)
        except Stop as e:
            print(e, file=sys.stderr)
            raise SystemExit(5) from None

    checked = []  # the commits land.py is about to push, as it names them for its checks

    def personal(commits):
        checked.append(commits)
        return check_commit(commits)

    def last():  # Door has made sure whose credential it is; this is the last step before the push
        try:
            branch = json.loads(door.gh("pr", "view", a.number, "--json", "headRefName"))["headRefName"]
        except (ValueError, KeyError, TypeError):
            raise Stop(5, "gh did not name the branch of the pull request") from None
        check_head(door, branch, checked[-1])
    return land.land(a.number, merge=True, timeout=a.timeout, gh=gh, git=door.git, personal=personal, credential=last)


def comment(a):
    account, repo = target()
    body = pr_open.read_body(a.body_file)
    with tempfile.TemporaryDirectory() as d:
        file, = pr_open.check_texts(d, [("body", body)], *STRICT)
        print(Door(account, repo).gh("pr", "comment", a.number, "--body-file", str(file)).strip())
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("item", help="publish a branch as one commit, with its pull request")
    p.set_defaults(run=item)
    p.add_argument("branch", metavar="BRANCH")
    p.add_argument("--message", metavar="FILE", required=True)
    how = p.add_mutually_exclusive_group(required=True)
    how.add_argument("--body-file", metavar="FILE")
    how.add_argument("--fix", action="store_true", help="one more commit on top of the published branch")
    p.add_argument("--draft", action="store_true")
    p = sub.add_parser("land", help="merge a green pull request")
    p.set_defaults(run=merge, timeout=land.TIMEOUT)
    p.add_argument("number", type=pr_open.number, metavar="N")
    p = sub.add_parser("comment", help="comment on a pull request")
    p.set_defaults(run=comment)
    p.add_argument("number", type=pr_open.number, metavar="N")
    p.add_argument("body_file", metavar="FILE")
    a = ap.parse_args(argv)
    try:
        return a.run(a)
    except (Stop, carry.Stop) as e:
        print(e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
