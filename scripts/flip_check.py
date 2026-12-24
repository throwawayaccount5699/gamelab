"""Is a repository's past on GitHub clean enough to go public: branches, tags, runs, replaced commits, features (ENV-7).

Why: a force push replaces what a branch shows, not what GitHub serves. A replaced commit still answers under its id,
and the repository's activity log and its list of Actions runs name that id to every reader of a public repository
(MEASURED: a replaced commit is still served). A clone holds none of them, so no
check of a clone or of the tree sees this. These commands ask GitHub, and only read.

    .venv/bin/python scripts/flip_check.py all --ids FILE [--repo OWNER/NAME]     # the first five, one line each
    .venv/bin/python scripts/flip_check.py activity          # branches created once, rewritten, deleted
    .venv/bin/python scripts/flip_check.py tags              # tags: none, because the log does not cover them
    .venv/bin/python scripts/flip_check.py runs              # Actions runs: each names a commit
    .venv/bin/python scripts/flip_check.py served --ids FILE [--anonymous]        # replaced commits that still answer
    .venv/bin/python scripts/flip_check.py features          # issues, wiki, projects, discussions, pages
    .venv/bin/python scripts/flip_check.py owner             # the owner's other public repositories, and the profile

FILE holds one replaced commit id per line (7 to 40 hex characters; `#` starts a comment). It stays in the work
folder. --repo names a repository of any owner; without it, it is the one of this checkout. `gh` signs in as its
active account, or with GH_TOKEN when that is set. --anonymous asks the public commit pages without any credential;
`gh` is asked only which repository it is and, for an id that is served, whether a branch or tag holds it.

Each command first prints which repository GitHub answered for, and stops when it is not the one --repo names: the old
name of a renamed repository still leads to it, so the wrong one could pass or fail unseen.

The activity log is one of branches. MEASURED (1 run each, the logs of three public repositories that have tags,
3,000 entries read of the largest): no creation or move of a tag, and in one of them three deletions of a tag, as
`branch_deletion`. So a moved tag leaves no trace here, and `tags` must count 0.

`owner` reads every commit of every branch of the owner's other public repositories. It prints counts only, never an
address or the name of another repository, and needs the local list of `check_personal.py`.

Exit codes: 0 clean; 1 a count that should be 0 is not; 2 nothing was tested, or bad use: the ids file is missing,
empty or malformed, an id on it is still on a branch or tag (the others are counted first), the repository was never
pushed to or is another one than --repo names, --anonymous on one that is not public, or `owner` without a local list;
5 gh missing, signed out or failing, or an answer that says neither yes nor no (a server error, a rate limit, a feature
not named). `all` runs all five and leaves with the highest code.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_row  # noqa: E402
from issue_row import GhFailed, Stop  # noqa: E402

CHECK = Path(__file__).resolve().parent / "check_personal.py"
HERE = "{owner}/{repo}"  # gh fills in this checkout's repository
SITE = "https://github.com"
FEATURES = ("issues", "wiki", "projects", "discussions", "pages")
PROFILE = ("name", "bio", "blog", "company", "location", "email", "twitter_username")
CREATED, REWRITTEN, DELETED = "branch_creation", "force_push", "branch_deletion"
HARMLESS = {"push", "pr_merge", "merge_queue_merge"}  # these only add commits to a ref
NO_REPLY = re.compile(r"(?:[^@]+@users\.noreply\.github\.com|no-?reply@[^@]+)", re.I)
gh = issue_row.code_gh


def api(path, *flags, absent=()):
    """The decoded answer of a GET, or None when its HTTP status is one of `absent`."""
    try:
        out = gh("api", "--method", "GET", path, *flags)
    except GhFailed as e:
        status = re.search(r"\(HTTP (\d{3})\)", str(e))
        if status and int(status[1]) in absent:
            return None
        raise
    try:
        return json.loads(out)
    except ValueError:
        raise Stop(5, "gh gave an answer that is not JSON") from None


def pages(path, **kw):
    """Every entry of a list, over all its pages: gh joins them into one."""
    return api(f"{path}{'&' if '?' in path else '?'}per_page=100", "--paginate", **kw)


def identify(repo):
    """What GitHub says about the repository, after printing which one it is."""
    this = api(f"repos/{repo}")
    name = this["full_name"]
    print(f"repository: {name} (id {this['id']}), {this['visibility']}")
    if repo != HERE and name.lower() != repo.lower():
        raise Stop(2, "GitHub answered for another repository than --repo names (renamed?): nothing was tested")
    return this


def activity(this):
    repo = this["full_name"]
    events = pages(f"repos/{repo}/activity")
    if not events:
        raise Stop(2, "activity: none, the repository was never pushed to: nothing was tested")
    kinds = [e["activity_type"] for e in events]
    unknown = sorted({str(k) for k in kinds} - HARMLESS - {CREATED, REWRITTEN, DELETED})
    if unknown:
        raise Stop(5, f"activity: unknown kind of entry: {', '.join(unknown)}")
    created = [e["ref"] for e in events if e["activity_type"] == CREATED]
    once = sum(created.count(ref) == 1 for ref in set(created))
    rewritten, deleted = kinds.count(REWRITTEN), kinds.count(DELETED)
    print(f"activity: {once} branches created once, {rewritten} rewritten, {deleted} deleted")
    return 1 if rewritten or deleted else 0


def tags(this):
    count = len(pages(f"repos/{this['full_name']}/git/matching-refs/tags/"))
    print(f"tags: {count}")
    return 1 if count else 0


def runs(this):
    count = api(f"repos/{this['full_name']}/actions/runs?per_page=1")["total_count"]
    print(f"runs: {count}")
    return 1 if count else 0


def read_ids(name):
    """The commit ids of the file, each once; an id that shortens another one is the same commit."""
    try:
        lines = Path(name).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(2, f"cannot read the ids file ({type(e).__name__})") from None
    ids = set()
    for n, line in enumerate(lines, 1):
        text = line.partition("#")[0].strip().lower()
        if text and not re.fullmatch("[0-9a-f]{7,40}", text):
            raise Stop(2, f"ids file, line {n}: not a commit id of 7 to 40 hex characters")
        ids.add(text)
    ids.discard("")
    if not ids:
        raise Stop(2, "the ids file holds no id: nothing was tested")
    return sorted(i for i in ids if not any(o != i and o.startswith(i) for o in ids))


def page_there(path):
    """Whether github.com shows the page to a reader without credentials."""
    request = urllib.request.Request(f"{SITE}/{path}", headers={"User-Agent": "flip-check"})
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:
            status, url = answer.status, answer.geturl()
    except urllib.error.HTTPError as e:
        if e.code in (404, 422):
            return False
        raise Stop(5, f"github.com answered {e.code}: not tested") from None
    except OSError as e:
        raise Stop(5, f"github.com cannot be reached ({type(e).__name__}): not tested") from None
    if status != 200 or "/commit/" in path and "/commit/" not in url:  # for example a page to sign in
        raise Stop(5, "github.com answered with another page: not tested")
    return True


def own(repo, ids):
    """Those of `ids` that a branch or a tag of the repository reaches: they are not replaced commits."""
    found = []
    heads = {ref["commit"]["sha"] for kind in ("branches", "tags") for ref in pages(f"repos/{repo}/{kind}")}
    for i in ids:
        for head in sorted(heads):
            # Page 2 has the status without the files. 404: the two have no common ancestor.
            seen = api(f"repos/{repo}/compare/{i}...{head}?per_page=1&page=2", absent=(404,))
            if seen and seen["status"] in ("ahead", "identical"):
                found.append(i)
                break
    return found


def served(this, ids_file, anonymous=False):
    repo, ids = this["full_name"], read_ids(ids_file)
    if anonymous:
        if not page_there(repo):
            raise Stop(2, "not public: nothing was tested")
        there = [i for i in ids if page_there(f"{repo}/commit/{i}")]
    else:
        # Without the right to read the repository every id is a 404, so first a question whose answer is known.
        if not api(f"repos/{repo}/commits?per_page=1"):
            raise Stop(5, "served: the repository shows no commit: not tested")
        there = [i for i in ids if api(f"repos/{repo}/commits/{i}?per_page=1&page=2", absent=(404, 422)) is not None]
    wrong = own(repo, there) if there else []
    left = len(there) - len(wrong)
    print(f"replaced commits served{' to an anonymous reader' if anonymous else ''}: {left} of {len(ids) - len(wrong)}")
    if wrong:
        raise Stop(2, f"the list is wrong, a branch or tag still holds: {', '.join(i[:12] for i in wrong)}")
    return 1 if left else 0


def features(this):
    unknown = [f for f in FEATURES if not isinstance(this.get(f"has_{f}"), bool)]
    if unknown:
        raise Stop(5, f"features: GitHub did not say: {', '.join(unknown)}")
    on = [f for f in FEATURES if this[f"has_{f}"]]
    print(f"features: {len(on)} of {len(FEATURES)} on")
    return 1 if on else 0


def owner(this):
    login = this["owner"]["login"]
    profile = api(f"users/{login}")
    text = "".join(f"{profile.get(field) or ''}\n" for field in PROFILE)
    p = subprocess.run([sys.executable, "-I", str(CHECK), "--text", "-"], input=text.encode("utf-8"),
                       capture_output=True)
    said = p.stdout.decode("utf-8", "replace")
    counts = re.search(r"^personal check: (\d+) of (\d+) patterns", said, re.M)
    if p.returncode not in (0, 1) or not counts:
        raise Stop(2, "owner: the personal check could not run")
    if "local list: none" in said.splitlines():
        raise Stop(2, "owner: no local list to compare the profile with: not tested")
    others = [r["full_name"] for r in pages(f"users/{login}/repos?type=owner")
              if not r["private"] and r["full_name"] != this["full_name"]]
    mails = set()
    for name in others:
        for head in sorted({branch["commit"]["sha"] for branch in pages(f"repos/{name}/branches")}):
            for entry in pages(f"repos/{name}/commits?sha={head}"):
                mails |= {(entry["commit"][role] or {}).get("email") or "" for role in ("author", "committer")}
    mails = {m.lower() for m in mails if m and not NO_REPLY.fullmatch(m)}
    print(f"owner: {len(mails)} mail addresses in {len(others)} other public repositories, "
          f"profile {counts[1]} of {counts[2]} patterns")
    return 1 if mails or p.returncode else 0


def guarded(command, *args):
    """What the command returns, or the exit code of its Stop, printed without the token gh was given."""
    try:
        return command(*args)
    except Stop as e:
        code, text = e.code, str(e)
    except (KeyError, TypeError, AttributeError):
        code, text = 5, f"{command.__name__}: GitHub gave an answer of an unknown form"
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name):
            text = text.replace(os.environ[name], "(token)")
    print(text, file=sys.stderr)
    return code


def repository(text):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", text, re.A):
        raise argparse.ArgumentTypeError("not OWNER/NAME")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("activity", "tags", "runs", "served", "features", "owner", "all"):
        p = sub.add_parser(name)
        p.add_argument("--repo", type=repository, metavar="OWNER/NAME")
        if name in ("served", "all"):
            p.add_argument("--ids", required=True, metavar="FILE", help="replaced commit ids, one per line")
        if name == "served":
            p.add_argument("--anonymous", action="store_true", help="ask the public pages without credentials")
    a = ap.parse_args(argv)
    this = guarded(identify, a.repo or HERE)  # HERE is not the default: argparse would check its form
    if isinstance(this, int):
        return this
    if a.cmd == "served":
        return guarded(served, this, a.ids, a.anonymous)
    if a.cmd == "all":
        return max(guarded(activity, this), guarded(tags, this), guarded(runs, this), guarded(served, this, a.ids),
                   guarded(features, this))
    return guarded({"activity": activity, "tags": tags, "runs": runs, "features": features, "owner": owner}[a.cmd],
                   this)


if __name__ == "__main__":
    sys.exit(main())
