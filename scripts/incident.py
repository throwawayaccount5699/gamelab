"""Something private was published: take the repository back to private at once, and see who may have it (ENV-7).

Why: after a repository is public, rewriting it recalls nothing (docs/data-policy.md, "If something private was
published"). What helps is to stop showing it, in one call that can be undone, and to know what is already out.

    .venv/bin/python scripts/incident.py private --repo OWNER/NAME      # the visibility goes to private
    .venv/bin/python scripts/incident.py private --drill [--repo OWNER/NAME]        # says what it would do, changes nothing
    .venv/bin/python scripts/incident.py status [--repo OWNER/NAME]     # forks, stars, watchers, open pull requests by others

Only `private` without --drill writes, so it takes the repository by name and never from the checkout it stands in.
The others use this checkout's repository when --repo is left out. `gh` signs in as its active account, or with
GH_TOKEN when that is set; the token is never printed. Going private needs the admin right: --drill reads from
GitHub's answer whether the signed-in account has it, and ends with 5 when it does not.

Each command first prints which repository GitHub answered for, and stops when it is not the one --repo names: the old
name of a renamed repository still leads to it. After the call `private` asks GitHub again and believes that answer
only. The number of forks is the one from before the call: a fork made while the repository was public stays public,
as a repository of its own, and nothing here can take it back. `status` prints counts, never a login.

Exit codes: 0 done (also when it was private already, and nothing was sent); 2 bad use, or another repository than
--repo names; 5 gh missing, signed out or failing, or a drill without the admin right. After a failure `private` says in capitals whether nothing was
changed or whether that is not known.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flip_check  # noqa: E402
from issue_row import Stop  # noqa: E402


def drill(this):
    if (this.get("permissions") or {}).get("admin") is not True:
        raise Stop(5, "drill: the signed-in gh account cannot change this repository (no admin right)")
    now = this["visibility"]
    print(f"drill: visibility {now}, " + ("the real run would send nothing" if now == "private" else "would take 1 call"))
    return 0


def private(this):
    name, forks = this["full_name"], this["forks_count"]
    if this["visibility"] == "private":
        print("visibility: private (it was already, nothing was sent)")
    else:
        failed = "GitHub took the call and did not act on it"
        try:
            flip_check.gh("api", "--method", "PATCH", f"repos/{name}", "-f", "visibility=private")
        except Stop as e:
            failed = str(e)
        try:  # a call that failed on the way back may have worked, so only a second question tells
            now = flip_check.api(f"repos/{name}")["visibility"]
        except (Stop, KeyError, TypeError):
            raise Stop(5, "NOT KNOWN WHETHER ANYTHING WAS CHANGED: look at the repository's page, then run this again. "
                          f"{failed}") from None
        if now != "private":
            raise Stop(5, f"NOTHING WAS CHANGED: the visibility is still {now}. {failed}")
        print("visibility: private")
    print(f"forks: {forks}" + (": they stay public, and what they hold cannot be taken back" if forks else ""))
    return 0


def status(this):
    owner = this["owner"]["login"]
    others = sum((pr["user"] or {}).get("login") != owner
                 for pr in flip_check.pages(f"repos/{this['full_name']}/pulls?state=open"))
    # subscribers_count: GitHub's watchers_count is the number of stars under an old name.
    print(f"forks {this['forks_count']}, stars {this['stargazers_count']}, watchers {this['subscribers_count']}, "
          f"open pull requests by others {others}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("private", "status"):
        p = sub.add_parser(name)
        p.add_argument("--repo", type=flip_check.repository, metavar="OWNER/NAME")
        if name == "private":
            p.add_argument("--drill", action="store_true", help="say what it would do and change nothing")
    a = ap.parse_args(argv)
    writes = a.cmd == "private" and not a.drill
    if writes and not a.repo:
        ap.error("private needs --repo OWNER/NAME")
    this = flip_check.guarded(flip_check.identify, a.repo or flip_check.HERE)
    if isinstance(this, int):
        if writes:
            print("NOTHING WAS CHANGED", file=sys.stderr)
        return this
    return flip_check.guarded(status if a.cmd == "status" else private if writes else drill, this)


if __name__ == "__main__":
    sys.exit(main())
