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
BRANCH is public with another commit; 2 bad use, not at a terminal, a text is missing, a checkout that is not clean or not
of the public repository, or a plain git or gh would use the credential that publishes; 3 no WORK/keys/publish.login, or
a check had nothing to compare with; 4 not confirmed: nothing sent; 5 no token, a token of another identity, git or gh
failed, or no open pull request for a fix; 6 CI did not finish in time; 7 the pull request's head changed; 8 rebase
needed, or the pull request is closed, a draft or in conflict; 9 GitHub and `main` do not agree: the commit is on `main`,
but the pull request is not shown as merged, or it is merged, but `main` does not hold the commit (merged elsewhere);
130 stopped with Ctrl-C: its last line says whether anything was sent. After 5 from the merge, 9 and 130 that line names the
command that looks again.
"""
import argparse
import re
import sys
import tempfile
import termios
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carry  # noqa: E402
import land  # noqa: E402
import publish  # noqa: E402
from gamelab import paths  # noqa: E402
from issue_row import Stop  # noqa: E402


def terminal():
    return sys.stdin.isatty() and sys.stdout.isatty()


def default(branch, kind):
    """The text of `branch` in the work folder; Stop(2) naming it when it is missing."""
    file = paths.work_dir("publish") / f"{branch}.{kind}"
    if not file.is_file():
        raise Stop(2, f"{file} is missing")
    return file


BLANK = "\u115f\u1160\u3164\uffa0\u2800"  # letters and a symbol that show nothing


def plain(text):
    """`text` with every character that a terminal would act on, hide or not show written out: the view must show all of
    it. `isprintable` is false for the categories C* and Z*, but for the plain space."""
    return "".join(c if c in "\n\t" or c.isprintable() and unicodedata.category(c) not in ("Mn", "Me") and c not in BLANK
                   else ascii(c)[1:-1] for c in text.replace("\r\n", "\n"))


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


def confirmed(branch):
    if sys.stdin.isatty():
        termios.tcflush(sys.stdin, termios.TCIFLUSH)  # what was typed before the view was there is no answer to it
    try:
        return input("Type the branch name to ship it: ").strip() == branch
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def ship(a):
    if not terminal():
        raise Stop(2, "ship.py is run by hand at a terminal: nothing sent")
    a.message = a.message or default(a.branch, "msg")
    if not a.fix:
        a.body_file = a.body_file or default(a.branch, "body")
    a.number, answered = None, False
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
    found = re.search(r"/pull/([0-9]+)$", url)
    if not found:
        raise Stop(5, f"{a.branch} is pushed, but gh gave no pull request number: run the same command again")
    a.number = found[1]
    code = publish.merge(a, door)
    if code == 9:
        print(f"to look again: .venv/bin/python scripts/publish.py land {a.number}")
    elif code == 5:  # git or gh failed, and a push whose answer was lost has moved main all the same
        print(f"NOT KNOWN whether main moved: {a.branch} is published. {look(a)}")
    elif code:
        more = {1: ". When its files need a change, publish that with --fix", 6: ". Run the same command again"}
        print(f"not merged: {a.branch} is published{more.get(code, '')}")
    else:
        fetched = publish.fetch_main()
        if not publish.descends("refs/remotes/origin/main", plan.commit):
            if fetched.returncode:
                raise Stop(5, f"pull request {a.number} is merged, but it is NOT KNOWN whether main holds "
                              f"{plan.commit[:8]}: git fetch failed: {land.last_line(fetched)}")
            print(f"pull request {a.number} is merged, but main does not hold {plan.commit[:8]}: it was merged elsewhere")
            return 9
        print(f"shipped: {a.branch} is on main at {plan.commit[:8]} (pull request {a.number})")
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("branch", metavar="BRANCH")
    how = ap.add_mutually_exclusive_group()
    how.add_argument("--fix", action="store_true", help="one more commit on top of the published branch")
    how.add_argument("--body-file", metavar="FILE", help="the pull request's text (default: WORK/publish/BRANCH.body)")
    ap.add_argument("--message", metavar="FILE", help="the commit's message (default: WORK/publish/BRANCH.msg)")
    ap.add_argument("--no-merge", action="store_true", help="stop after the pull request")
    ap.add_argument("--timeout", type=int, default=land.TIMEOUT, metavar="SECONDS", help="how long to wait for CI")
    ap.set_defaults(draft=False)
    a = ap.parse_args(argv)
    try:
        return ship(a)
    except (Stop, carry.Stop) as e:
        print(e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
