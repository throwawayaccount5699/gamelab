"""Wait for a pull request's checks and, only when asked, merge it and post the `done:` line (ENV-4).

Why: each pull request cost a 5-minute poll by hand, a merge and two posts on the coordination issue. This does the wait
and prints one line; the merge and the posts happen only with `--merge`, which is for when the maintainer has allowed
merging (AGENTS.md, section 3).

    .venv/bin/python scripts/land.py PR [--merge [--finish]] [--id ID] [--timeout 1800] [--interval 30]

Polls `gh pr view` every 30 s and prints `#PR checks: n of n passed in T`. It never reports `0 of 0`: with no check
reported yet it waits. With `--merge` it merges only on one fresh view of the pull request that shows: state OPEN,
not a draft, base `main`, mergeable, the head it first saw, every check finished and none failed, and at least one
check with the conclusion SUCCESS (SKIPPED and NEUTRAL alone never merge).

The merge is a fast-forward push, never GitHub's merge button (ENV-7): the button writes a commit with the account's
profile name as author and the login in its message. It fetches `main` and `pull/PR/head` (the same for a fork),
checks that the fetched head is the one above and descends from `origin/main`, runs `scripts/check_personal.py
--commits origin/main..HEAD_SHA` and `scripts/check_no_game_data.py` on the same commits, pushes `HEAD_SHA:refs/heads/main` without force, and says `merged` only when GitHub
shows the pull request as MERGED (read up to 5 times, 5 s apart: GitHub notices the push on its own time). The check
runs with `--require-local`: without the local list nothing is pushed. Just before the push it asks whose credential git
would use (scripts/publisher.py). The push takes no tag along.

In a public repository a pull request's title and its check names can be anyone's text, and a session reads what this
prints: a title is shown only when its author is the owner, a member or a collaborator, a check name only when it is
made of letters, digits, spaces and `()._-/`.

It then posts the comment `done: ID -> #PR` once through `scripts/issue_row.py done --comment-only`. The row of the
issue is marked done only with `--finish` (an item often has several pull requests). A merged pull request is
reported as such; with `--merge` its missing `done:` comment is still posted. ID is the title's leading `PREFIX-n`
unless `--id` gives it.

Exit codes: 0 passed (or merged and posted); 1 a check failed or was cancelled (named, nothing merged), or no check
has the conclusion SUCCESS, or one of the two checks found something; 2 bad use (PR is not a number), no ID in the title
(with `--merge`), or a check that could not run; 3 the personal check had nothing to compare with (it names the
cure); 5 gh or git failing, a credential that is not the one named in WORK/keys/publish.login, or the push
refused; 6 timeout, checks still queued; 7 head changed; 8 conflict, draft or closed (at once, at any poll), base not
`main`, or rebase needed; 9 the head IS on `main`, but GitHub does not show the pull request as merged, or the issue was not updated (the `done`
step failed or raised): read its message, finish by hand. Every other code but 0 means nothing was pushed.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_row  # noqa: E402
import publisher  # noqa: E402
from issue_row import INSIDE, Stop  # noqa: E402
from notes import clean_env  # noqa: E402

FAILED = {"FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE", "ERROR"}
PASSED = {"SUCCESS", "SKIPPED", "NEUTRAL"}
FIELDS = "state,isDraft,mergeable,headRefOid,baseRefName,title,statusCheckRollup"
PERSONAL = Path(__file__).resolve().parent / "check_personal.py"
GAME_DATA = Path(__file__).resolve().parent / "check_no_game_data.py"
MERGED_READS, MERGED_WAIT = 5, 5  # reads of the pull request after the push, and the seconds between them


def gh(*args):
    try:
        p = subprocess.run(["gh", *args], cwd=issue_row.ROOT, env=clean_env(), capture_output=True, text=True)
    except FileNotFoundError:
        raise SystemExit("gh is not installed (exit 5)") from None
    if p.returncode:
        print(f"gh {' '.join(args[:2])} failed: {p.stderr.strip()[:200]}", file=sys.stderr)
        raise SystemExit(5)
    return p.stdout


def git(*args):
    """The finished process: the caller reads the exit code (`merge-base` answers with it). It runs in this checkout,
    the one whose push addresses scripts/publisher.py checks, wherever it was called from."""
    try:
        return subprocess.run(["git", *args], cwd=issue_row.ROOT, env=clean_env(), capture_output=True, text=True)
    except FileNotFoundError:
        raise SystemExit("git is not installed (exit 5)") from None


def personal_check(commits, *flags):
    """scripts/check_personal.py over a commit range: 0 none, 1 found, 3 nothing to compare with, anything else could not run."""
    if not PERSONAL.is_file():
        return subprocess.CompletedProcess([], 2, "", f"{PERSONAL.name} is missing")
    return subprocess.run([sys.executable, "-I", str(PERSONAL), "--require-local", *flags, "--commits", commits],
                          cwd=issue_row.ROOT, capture_output=True, text=True)


def data_check(commits):
    """scripts/check_no_game_data.py over every file of the commits, not of the checkout: 0 none, 1 found, else not run."""
    if not GAME_DATA.is_file():
        return subprocess.CompletedProcess([], 2, "", f"{GAME_DATA.name} is missing")
    return subprocess.run([sys.executable, "-I", str(GAME_DATA), "--commits", commits], cwd=issue_row.ROOT,
                          env=clean_env(), capture_output=True, text=True)


def shown(name):
    """A check name as it may be printed: anyone's workflow can name a check."""
    return name if re.fullmatch(r"[A-Za-z0-9 ()._/-]+", name or "") else "(check name not shown)"


def classify(rollup):
    """(passed, pending, failed names, successes) over the check entries; CheckRun and StatusContext both.
    `passed` counts SUCCESS, SKIPPED and NEUTRAL; `successes` only SUCCESS."""
    passed, pending, failed, successes = 0, 0, [], 0
    for c in rollup or []:
        if "conclusion" in c or c.get("__typename") == "CheckRun":
            verdict = c.get("conclusion") if c.get("status") == "COMPLETED" else None
            name = c.get("name", "?")
        else:
            verdict = c.get("state") if c.get("state") not in ("PENDING", "EXPECTED", None) else None
            name = c.get("context", "?")
        if verdict is None or verdict == "":
            pending += 1
        elif verdict in FAILED:
            failed.append(shown(name))
        elif verdict in PASSED:
            passed += 1
            successes += verdict == "SUCCESS"
        else:
            pending += 1
    return passed, pending, failed, successes


def done_step(pr_id, pr, finish):
    """Post `done: ID -> #PR` once; with `finish` mark the row too. Returns issue_row's exit code."""
    argv = ["done", pr_id, pr] + ([] if finish else ["--comment-only"])
    return issue_row.main(argv)


def run_done(done, ident, pr, finish, out):
    """The done step after a merge; an exception in it is exit 9 too, never an exit that says the merge failed."""
    try:
        code = done(ident, pr, finish)
    except (Exception, SystemExit) as e:  # noqa: BLE001
        print(f"#{pr}: the done step raised {type(e).__name__}: {e}", file=out)
        code = "an exception"
    return report_done(code, pr, out)


def report_done(code, pr, out):
    if code == 0:
        return 0
    why = f"issue_row exit {code}" if isinstance(code, int) else "the done step raised"
    print(f"#{pr} is merged, but the issue was not updated ({why}): post the done line by hand", file=out)
    return 9


def last_line(p):
    """What a failed git says: its rejected-ref line, when there is one, and its last line that is not a hint."""
    lines = [s.strip() for s in p.stderr.splitlines() if s.strip() and not s.startswith("hint:")]
    return " | ".join(dict.fromkeys([s for s in lines if s.startswith("! [")] + lines[-1:])) or f"exit {p.returncode}"


def push_head(pr, head, git, personal, data, credential, out):
    """Put `head` on main as a fast-forward. None when it is there, else the exit code; nothing was pushed then."""
    # The pull request's head goes first: `FETCH_HEAD` names the first ref fetched; `main` updates origin/main.
    p = git("fetch", "origin", f"pull/{pr}/head", "main")
    if p.returncode:
        print(f"#{pr}: git fetch failed: {last_line(p)}; nothing pushed", file=out)
        return 5
    p = git("rev-parse", "--verify", "FETCH_HEAD")
    if p.returncode:
        print(f"#{pr}: git rev-parse failed: {last_line(p)}; nothing pushed", file=out)
        return 5
    fetched = p.stdout.strip()
    if fetched != head:
        print(f"#{pr} head changed: {head[:8]} -> {fetched[:8]} as fetched; nothing pushed", file=out)
        return 7
    p = git("merge-base", "--is-ancestor", "origin/main", head)
    if p.returncode == 1:
        print(f"#{pr} rebase needed: {head[:8]} does not descend from origin/main; nothing pushed", file=out)
        return 8
    if p.returncode:
        print(f"#{pr}: git merge-base failed: {last_line(p)}; nothing pushed", file=out)
        return 5
    for name, check in (("game data", data), ("personal", personal)):
        p = check(f"origin/main..{head}")
        if not p.returncode:
            continue
        print("\n".join(s for s in (p.stdout.strip(), p.stderr.strip()) if s), file=out)
        if p.returncode == 3 and check is personal:
            print(f"#{pr}: the check could not compare: nothing pushed", file=out)
            return 3
        found = p.returncode == 1
        print(f"#{pr}: the {name} check {'found something' if found else f'could not run (exit {p.returncode})'}; "
              "nothing pushed", file=out)
        return 1 if found else 2
    try:
        credential()
    except Stop as e:
        print(f"#{pr}: {e}; nothing pushed", file=out)
        return e.code
    p = git("push", "--no-follow-tags", "origin", f"{head}:refs/heads/main")
    if p.returncode:
        print(f"#{pr}: the push to main was refused: {last_line(p)}", file=out)
        return 5
    return None


def land(pr, merge=False, pr_id=None, timeout=1800, interval=30, gh=gh, sleep=time.sleep, clock=time.monotonic,
         done=done_step, out=None, finish=False, git=git, personal=personal_check, data=data_check,
         credential=publisher.check_push):
    out = out or sys.stdout
    pr = str(pr).lstrip("#")
    if not pr.isdigit():
        print(f"{pr!r} is not a pull request number", file=out)
        return 2
    start, head0, last = clock(), None, None
    ident = pr_id

    def view():
        return json.loads(gh("pr", "view", pr, "--json", FIELDS))

    def stop_state(v):
        """The exit code when the pull request is merged, closed, a draft or in conflict, else None."""
        if v["state"] == "MERGED":
            print(f"#{pr} already merged", file=out)
            if not merge:
                return 0
            if ident is None:
                print(f"#{pr}: no ID in the title; pass --id", file=out)
                return 2
            return run_done(done, ident, pr, finish, out)
        if v["state"] != "OPEN":
            print(f"#{pr} is {v['state'].lower()}, not merged", file=out)
            return 8
        if v["isDraft"] or v["mergeable"] == "CONFLICTING":
            print(f"#{pr} {'is a draft' if v['isDraft'] else 'conflicts with its base'}", file=out)
            return 8
        if merge and v["baseRefName"] != "main":  # the push goes to main, whatever the base is
            print(f"#{pr} has the base {v['baseRefName']}, not main; nothing merged", file=out)
            return 8
        return None

    while True:
        v = view()
        if ident is None:
            m = re.match(r"\s*([A-Z]+-\d+)\b", v["title"])
            ident = m.group(1) if m else None
        code = stop_state(v)
        if code is not None:
            return code
        if merge and ident is None:
            by = gh("api", f"repos/{{owner}}/{{repo}}/pulls/{pr}", "--jq", ".author_association").strip()
            title = repr(v["title"]) if by in INSIDE else "(title from outside, not shown)"
            print(f"#{pr}: no ID in the title {title}; pass --id", file=out)
            return 2
        head0 = head0 or v["headRefOid"]
        passed, pending, failed, _ = classify(v["statusCheckRollup"])
        if failed:
            print(f"#{pr} checks: failed: {', '.join(failed)}", file=out)
            return 1
        total = passed + pending
        elapsed = int(clock() - start)
        if total and not pending:
            print(f"#{pr} checks: {passed} of {total} passed in {elapsed // 60}m{elapsed % 60:02d}s", file=out)
            break
        if (passed, total) != last and total:
            print(f"#{pr} checks: {passed} of {total} passed, waiting ({elapsed}s)", file=out)
        last = (passed, total)
        if clock() - start > timeout:
            print(f"#{pr} timeout after {timeout}s: {pending} checks not finished", file=out)
            return 6
        sleep(interval)
    if not merge:
        return 0
    while True:  # one fresh view must show everything the merge needs; it is the view the merge acts on
        v = view()
        code = stop_state(v)
        if code is not None:
            return code
        if v["headRefOid"] != head0:
            print(f"#{pr} head changed: {head0[:8]} -> {v['headRefOid'][:8]}; nothing merged", file=out)
            return 7
        passed, pending, failed, successes = classify(v["statusCheckRollup"])
        if failed:
            print(f"#{pr} checks: failed: {', '.join(failed)}; nothing merged", file=out)
            return 1
        if not pending and not successes:
            print(f"#{pr} has no check with the conclusion SUCCESS (only skipped or neutral); nothing merged", file=out)
            return 1
        if not pending and v["mergeable"] == "MERGEABLE":
            break
        if clock() - start > timeout:
            print(f"#{pr} timeout: {pending} checks pending, mergeable {v['mergeable']}", file=out)
            return 6
        sleep(interval)
    code = push_head(pr, head0, git, personal, data, credential, out)
    if code is not None:
        return code
    for n in range(MERGED_READS):
        if n:
            sleep(MERGED_WAIT)
        try:
            state = view()["state"]
        except (SystemExit, ValueError) as e:  # main has the head already: never an exit that says otherwise
            state = f"unknown (gh: {e})"
        if state == "MERGED":
            print(f"#{pr} merged", file=out)
            return run_done(done, ident, pr, finish, out)
    print(f"#{pr}: main is at {head0}, but the pull request's state is {state}, not MERGED. Run this again: when it is "
          f"merged by then, the done line is posted. If not, close it by hand with that commit's id and post "
          f"`done: {ident} -> #{pr}`", file=out)
    return 9


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pr")
    ap.add_argument("--merge", action="store_true", help="merge on green (only when the maintainer has allowed it: AGENTS.md, section 3)")
    ap.add_argument("--finish", action="store_true", help="with --merge: also mark the issue row done")
    ap.add_argument("--id")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--interval", type=int, default=30)
    a = ap.parse_args(argv)
    if a.finish and not a.merge:
        ap.error("--finish needs --merge")
    return land(a.pr, a.merge, a.id, a.timeout, a.interval, finish=a.finish)


if __name__ == "__main__":
    sys.exit(main())
