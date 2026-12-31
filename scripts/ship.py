"""Ship a finished branch: show what goes out, check it, ask, publish it, wait for CI and move `main` (ENV-7).

Why: publishing took two long commands of scripts/publish.py, the keychain asked twice, and nothing showed what would go
out before it asked. This is a front over that script and adds no second way to build or check a commit. Only the
maintainer runs it, by hand at a terminal: agents never push (.claude/hooks/guard.py).

    .venv/bin/python scripts/ship.py BRANCH [--fix] [--no-merge] [--message FILE] [--body-file FILE] [--timeout SECONDS]

BRANCH becomes one commit on `origin/main` with its pull request, as `publish.py item` says; with `--fix` one more commit
on the published branch. The message (its first line is the title) and the pull request's text are WORK/publish/BRANCH.msg
and BRANCH.body, beside the reader's report BRANCH.read. Every check runs first and needs no token. Then it prints what
goes out and asks for the branch name; only after that does macOS ask for the keychain, once. `--no-merge` stops after
the pull request. The same command again goes on where a run stopped: nothing is pushed twice, and an open pull request
is not opened twice, but one that was closed by hand gets a new one.

Exit codes: 0 shipped, or with `--no-merge` published; 1 a check or CI found something, no report for this tree, or
BRANCH is public with another commit; 2 bad use, not at a terminal, a text is missing, a checkout that is shallow, not
clean or not of the public repository, or a plain git or gh would use the credential that publishes; 3 no
WORK/keys/publish.login, or a check had nothing to compare with; 4 not confirmed: nothing sent; 5 no token, a token of
another identity, git or gh failed, or no open pull request for a fix; 6 CI did not finish in time; 7 the pull request's
head changed; 8 rebase needed, or the pull request is closed, a draft or in conflict; 9 GitHub and `main` do not agree:
the commit is on `main`, but the pull request is not shown as merged, or it is merged, but `main` does not hold the
commit (merged elsewhere); 130 stopped with Ctrl-C: its last line says whether anything was sent. After 5 from the
merge, 9 and 130 that line names the command that looks again, or says that this run pushed nothing to main.

    .venv/bin/python scripts/ship.py private BRANCH... [--replace]

This sends unfinished branches, as they are, to the private repository: the git remote `private`, of the login in
WORK/keys/private.login, whose token is in the same keychain. Nothing public changes. Both checks run over what BRANCH has
beyond the public main, which is fetched first from `origin`, and on the name; `origin` must be a repository of the
login in WORK/keys/publish.login. Then it prints every new commit's title and asks for the repository's
name, OWNER/NAME as the first line shows it; only after that does macOS ask for the keychain. What is there is shown as last
seen (refs/remotes/private/), and asked for after the answer. All branches go in one push or none does. `--replace` gives
up commits there that the branch here does not have, but only those that were shown. `main` is never sent and nothing is
deleted.

A branch that is itself named `private` is published with an option or `--` before its name: `ship.py --no-merge private`,
or `ship.py -- private`, which merges it too.

Exit codes of `private`: 0 sent, or nothing to send; 1 a check found something, or a branch needs --replace; 2 bad use,
not at a terminal, a shallow checkout, no such branch, `main`, a name twice, a branch without a commit of its own, a
remote `private` that is missing, has two addresses, is not a plain https GitHub one, is not that login's or is the
repository of `origin`, an `origin` that is not the publishing login's, git settings that turn the address into another
one (so for a public branch too), or GitHub names another repository or does not call it private; 3 no
WORK/keys/private.login or publish.login, or a check had nothing to compare with; 4 not confirmed: nothing sent; 5 no token, a token of another login, git or gh failed; 8 the private side moved
since it was last seen: it is fetched, run the same command again; 130 stopped with Ctrl-C: the last line says whether
anything was sent.
"""
import argparse
import os
import re
import sys
import tempfile
import termios
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carry  # noqa: E402
import land  # noqa: E402
import publish  # noqa: E402
from gamelab import paths  # noqa: E402
from github import Stop  # noqa: E402
from publish import plain  # noqa: E402


def terminal():
    return sys.stdin.isatty() and sys.stdout.isatty()


def default(branch, kind):
    """The text of `branch` in the work folder; Stop(2) naming it when it is missing."""
    file = paths.work_dir("publish") / f"{branch}.{kind}"
    if not file.is_file():
        raise Stop(2, f"{file} is missing")
    return file


def indented(file):
    return "".join(f"  {line}\n" for line in plain(file.read_bytes().decode("utf-8")).split("\n"))


def view(a, plan):
    files, added, removed = plan.counts
    # Without the attributes of the files, as the reader's report counts them.
    stat = publish.must(publish.run_git("-c", "core.quotePath=true", f"--attr-source={publish.EMPTY_TREE}", "diff",
                                        "--no-color", "--stat=20000,19000", "--stat-graph-width=20", "--summary",
                                        "--no-renames", "--no-ext-diff", plan.parent, plan.commit))
    print(f"repository: {plan.repo}\nbranch:     {plan.branch}\n"
          f"commit:     {plan.commit[:8]} on {'the published branch' if a.fix else 'main'} ({plan.parent[:8]})\n"
          f"author:     {plain(plan.who[0])} <{plain(plan.who[1])}>\n"
          f"title:      {plain(plan.title)}\n"
          f"changes:    {files} file{'s' * (files != 1)}, {added} line{'s' * (added != 1)} added, {removed} removed\n\n"
          f" {plain(stat)}\n\ncommit message:\n{indented(plan.files[1])}")
    if not a.fix:
        print(f"pull request:\n{indented(plan.files[2])}")
    print(f"passed: the reader's report ({added} added lines), the texts, game data, personal")
    print("next: push, then " + ("stop after the pull request" if a.no_merge else "wait for CI and move main"))


def confirmed(expected, prompt="Type the branch name to ship it: "):
    if sys.stdin.isatty():
        termios.tcflush(sys.stdin, termios.TCIFLUSH)  # what was typed before the view was there is no answer to it
    try:
        return input(prompt).strip() == expected
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def ship(a):
    if not terminal():
        raise Stop(2, "ship.py is run by hand at a terminal: nothing sent")
    a.message = a.message or default(a.branch, "msg")
    if not a.fix:
        a.body_file = a.body_file or default(a.branch, "body")
    a.number, a.held, answered = None, False, False
    try:
        with tempfile.TemporaryDirectory() as d:
            plan = publish.ready(a, d, again=a.fix)
            view(a, plan)
            if not confirmed(a.branch):
                print("nothing sent")
                return 4
            answered = True
            return go(a, plan)
    except KeyboardInterrupt:
        if not answered:
            print("stopped: nothing sent")
        elif a.number:  # in the merge: once main has moved, the same command would only ask for a rebase
            print(f"stopped: {a.branch} is published, and main may hold it already. {look(a)}")
        else:
            print(f"stopped: {a.branch} may be published; the same command goes on from there")
        return 130


def look(a):
    return f"To look: .venv/bin/python scripts/publish.py land {a.number}"


def go(a, plan):
    """Everything after the answer: the keychain, the push, the pull request and the merge."""
    door = publish.Door(plan.account, plan.repo)
    url = publish.send(a, plan, door)
    if not url:
        raise Stop(5, f"{a.branch} is pushed, but GitHub shows no open pull request at {plan.commit[:8]}")
    if a.no_merge:
        return 0
    number = re.search(r"/pull/([0-9]+)$", url)
    if not number:
        raise Stop(5, f"{a.branch} is pushed, but gh gave no pull request number: run the same command again")
    a.number = number[1]
    try:
        code = publish.merge(a, door)
    except SystemExit as e:  # how land.py knows a gh that fails; what it said is printed already
        code = e.code
    if code == 9:
        print(f"to look again: .venv/bin/python scripts/publish.py land {a.number}")
    elif code == 5 and a.held:
        print(f"not merged: {a.branch} is published, and this run pushed nothing to main")
    elif code == 5:  # git or gh failed, and a push whose answer was lost has moved main all the same
        print(f"NOT KNOWN whether main moved: {a.branch} is published. {look(a)}")
    elif code:
        more = {1: ". When its files need a change, publish that with --fix", 6: ". Run the same command again"}
        print(f"not merged: {a.branch} is published{more.get(code, '')}")
    else:
        fetched = publish.fetch_main(plan.repo)
        if not publish.descends("refs/remotes/origin/main", plan.commit):
            if fetched.returncode:
                raise Stop(5, f"pull request {a.number} is merged, but it is NOT KNOWN whether main holds "
                              f"{plan.commit[:8]}: git fetch failed: {land.last_line(fetched)}")
            print(f"pull request {a.number} is merged, but main does not hold {plan.commit[:8]}: it was merged elsewhere")
            return 9
        print(f"shipped: {a.branch} is on main at {plan.commit[:8]} (pull request {a.number})")
    return code


class Branch(NamedTuple):
    """A branch that `private` was asked to send, before the private repository was asked."""
    name: str
    tip: str
    shown: str  # where refs/remotes/private/ has it: the private side as last seen, "" when it was not there
    titles: tuple  # of the commits that neither that one nor the public main has, the newest first
    lost: int  # commits there that are not in this branch


def git_lines(*args):
    return publish.must(publish.run_git(*args)).split("\n")


def found(names, main):
    """The Branch of every name. The names are compared with git's own list: a disk that ignores case, or a name with
    `~1` behind it, would find something else."""
    refs = dict(line.split(" ") for line in
                git_lines("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/remotes/private") if line)
    out = []
    for name in names:
        tip, shown = refs.get(f"refs/heads/{name}"), refs.get(f"refs/remotes/private/{name}", "")
        if not tip:
            raise Stop(2, f"{plain(name)}: no such branch here")
        new = publish.must(publish.run_git("log", "--no-show-signature", "--no-color", "--format=%h %s", tip, "--not", main,
                                           *([shown] if shown else [])))
        lost = int(git_lines("rev-list", "--count", f"{tip}..{shown}")[0]) if shown else 0
        out.append(Branch(name, tip, shown, tuple(new.split("\n")) if new else (), lost))
    return out


def count(n, thing):
    return f"{n} {thing}{('es' if thing.endswith('h') else 's') * (n != 1)}"


def view_branches(repo, branches):
    print(f"repository: {repo}")
    for b in branches:
        new = count(len(b.titles), "new commit")
        print(f"{plain(b.name)}: " + (
            f"at {b.tip[:8]} there, as last seen" if b.shown == b.tip else
            f"REPLACES {b.shown[:8]}: {count(b.lost, 'commit')} there {'is' if b.lost == 1 else 'are'} not in this branch"
            if b.lost else f"{new} on {b.shown[:8]}" if b.shown else f"{new}, new there"))
        if b.shown != b.tip:
            for title in b.titles:
                print(f"  {plain(title)}")


def ship_private(a):
    if not terminal():
        raise Stop(2, "ship.py is run by hand at a terminal: nothing sent")
    for name in a.branches:
        if name.startswith("-"):
            raise Stop(2, f"{plain(name)} is an option, not a branch")
        if name.casefold() == "main":
            raise Stop(2, "main is never sent")
        if a.branches.count(name) > 1:
            raise Stop(2, f"{plain(name)} is named twice")
    answered = False
    try:
        account, repo = publish.target("private", "private")
        publish.whole_history()
        main_ = publish.fetched_main()
        branches = found(a.branches, main_)
        if all(b.shown == b.tip for b in branches):
            view_branches(repo, branches)
            print("nothing to send, as last seen: the private side was not asked")
            return 0
        for b in branches:  # against the public main alone: what is there already may never have been checked
            if publish.descends(main_, b.tip):
                raise Stop(2, f"{plain(b.name)} has no commit that origin/main lacks: nothing sent")
            with tempfile.TemporaryDirectory() as d:  # the name goes out too
                publish.pr_open.check_texts(d, [("branch", b.name.encode("utf-8", "surrogateescape"))], *publish.STRICT)
            publish.check_range(f"{main_}..{b.tip}", plain(b.name))
        checked = int(git_lines("rev-list", "--count", *(b.tip for b in branches), "--not", main_)[0])
        view_branches(repo, branches)
        print(f"passed: game data, personal ({count(checked, 'commit')})")
        need_replace(a, branches, "as last seen, ", "; a fetch of the remote `private` shows what is there now")
        print(f"next: push {count(sum(b.shown != b.tip for b in branches), 'branch')}; nothing public changes")
        if not confirmed(repo, "Type the repository's name to send them: "):
            print("nothing sent")
            return 4
        answered = True
        return send_private(a, branches, publish.Door(account, repo, "private"))
    except KeyboardInterrupt:
        print("stopped: the branches may be sent; the same command goes on" if answered else "stopped: nothing sent")
        return 130


def need_replace(a, branches, seen="", more=""):
    lost = [plain(b.name) for b in branches if b.lost]
    if lost and not a.replace:
        raise Stop(1, f"{seen}the private side has commits that are not in {', '.join(lost)}: nothing sent. The same "
                      f"command with --replace gives them up{more}")


def listed(door, address, branches):
    """The finished question for `branches` at `address`, as publish.push_address gives it, and {name: commit, "" when it
    is not there}."""
    url, settings = address
    p = door.git("ls-remote", url, *(f"refs/heads/{b.name}" for b in branches), env=settings)
    refs = {} if p.returncode else {ref: commit for commit, ref in (line.split("\t") for line in p.stdout.splitlines())}
    return p, {b.name: refs.get(f"refs/heads/{b.name}", "") for b in branches}


def send_private(a, branches, door):
    """Everything after the keychain: one look at the private side, and one push of all that is not there yet, or of none."""
    address = url, settings = publish.push_address(door.repo)
    p, there = listed(door, address, branches)
    publish.must(p)
    moved = [b for b in branches if there[b.name] not in (b.tip, b.shown)]
    if moved:
        fetch = [f"+refs/heads/{b.name}:refs/remotes/private/{b.name}" for b in moved if there[b.name]]
        if fetch:
            publish.must(door.git("fetch", "--no-tags", "--no-write-fetch-head", url, *fetch, env=settings))
        for b in moved:
            if not there[b.name]:
                publish.must(publish.run_git("update-ref", "-d", f"refs/remotes/private/{b.name}"))
        raise Stop(8, f"the private side moved since it was last seen: {', '.join(plain(b.name) for b in moved)}. Nothing "
                      "sent: run the same command again, it shows what is there now")
    todo = [b for b in branches if there[b.name] != b.tip]
    need_replace(a, todo)
    lost = [b for b in todo if b.lost]
    if todo:
        # The lease of a branch that is new there is empty: it must still not exist.
        leases = [f"--force-with-lease=refs/heads/{b.name}:{b.shown}" for b in todo] if a.replace else []
        address = url, settings = publish.push_address(door.repo)
        p = door.git("push", "--atomic", "--no-follow-tags", *leases, url,
                     *(f"{b.tip}:refs/heads/{b.name}" for b in todo), env=settings)
        if p.returncode:
            # A hook that refuses says why, and check_personal.py says it on standard output.
            print((p.stdout + p.stderr).strip(), file=sys.stderr)
            looked, now = listed(door, address, branches)  # what was printed decides nothing: a hook can print anything
            raise Stop(5, "the push failed\n" + (
                "nothing sent" if not looked.returncode and now == there else
                "NOT KNOWN whether anything was sent: the same command goes on"))
    p = publish.run_git("update-ref", "--stdin",  # a push to an address does not do it
                        text="".join(f"update refs/remotes/private/{b.name} {b.tip}\n" for b in branches))

    def names(some):
        return ", ".join(f"{plain(b.name)} at {b.tip[:8]}" for b in some) or "-"
    print(f"sent: {names(b for b in todo if not b.lost)} | same: {names(b for b in branches if b not in todo)} | "
          f"replaced: {names(lost)}")
    if p.returncode:
        raise Stop(5, "the private side has them all, but refs/remotes/private/ here could not be set: "
                      f"{land.last_line(p)}")
    return 0


def main_private(argv):
    ap = argparse.ArgumentParser(prog="ship.py private", description="Send named branches to the private repository.",
                                 allow_abbrev=False)
    ap.add_argument("branches", metavar="BRANCH", nargs="+")
    ap.add_argument("--replace", action="store_true", help="give up commits there that the branch here does not have")
    return run(ship_private, ap.parse_args(argv))


def run(command, a):
    os.environ.update(publish.NO_STAND_INS)
    try:
        return command(a)
    except (Stop, carry.Stop) as e:
        print(e, file=sys.stderr)
        return e.code


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["private"]:
        return main_private(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("branch", metavar="BRANCH")
    how = ap.add_mutually_exclusive_group()
    how.add_argument("--fix", action="store_true", help="one more commit on top of the published branch")
    how.add_argument("--body-file", metavar="FILE", help="the pull request's text (default: WORK/publish/BRANCH.body)")
    ap.add_argument("--message", metavar="FILE", help="the commit's message (default: WORK/publish/BRANCH.msg)")
    ap.add_argument("--no-merge", action="store_true", help="stop after the pull request")
    ap.add_argument("--timeout", type=int, default=land.TIMEOUT, metavar="SECONDS", help="how long to wait for CI")
    ap.set_defaults(draft=False)
    return run(ship, ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
