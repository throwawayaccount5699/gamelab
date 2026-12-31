"""What the scripts share to ask GitHub: one call of `gh`, its errors, and whose text counts.

This is a module, not a command. In a public repository anyone can open a pull request, and sessions act on what the
scripts print. So only the text of the owner, members and collaborators counts (INSIDE); the rest is a number.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from notes import clean_env  # noqa: E402

INSIDE = {"OWNER", "MEMBER", "COLLABORATOR"}


class Stop(Exception):
    """An error with the exit code to leave with."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class GhFailed(Stop):
    """gh ran, is signed in and failed."""


SAID = 200  # characters of what a failed gh says that are shown


def run_gh(folder, args, input=None, env=None):
    """Run gh for the repository of the checkout `folder` and return its stdout; exit code 5 when it is missing, signed
    out or fails. GH_REPO could name another repository, so it does not count here; `env` adds
    variables for this one call."""
    env = {**{k: v for k, v in clean_env().items() if k != "GH_REPO"}, **(env or {})}
    try:
        p = subprocess.run(["gh", *args], cwd=folder, env=env, capture_output=True, text=True, input=input)
    except FileNotFoundError:
        raise Stop(5, "gh is not installed") from None
    if p.returncode:
        signed_out = p.returncode == 4 or "gh auth login" in p.stderr
        what, said = f"gh {' '.join(args[:2])} failed: ", p.stderr.strip()
        error = (Stop if signed_out else GhFailed)(5, what + said[:SAID])
        error.uncut = what, said  # for publish.py: a token must be hidden before the cut, which can go through it
        raise error
    return p.stdout


def code_gh(*args):
    """gh for this repository, which holds the code and its pull requests."""
    return run_gh(ROOT, args)


def inside(items):
    """(kept, number left out): the items written by the owner, a member or a collaborator. One without an
    association is left out."""
    kept = [i for i in items if (i.get("authorAssociation") or i.get("author_association")) in INSIDE]
    return kept, len(items) - len(kept)


def outside_line(counts):
    """`3 comments and 1 pull request from outside, not shown`; empty when nothing was left out."""
    parts = [f"{n} {kind}{'' if n == 1 else 's'}" for kind, n in counts.items() if n]
    return " and ".join(parts) + " from outside, not shown" if parts else ""


def api_items(gh, path, jq):
    """The objects that `jq` prints for every page of a list of this repository. `gh issue list` and `gh pr list`
    cannot tell the author's association; the REST lists can."""
    out = gh("api", "--paginate", f"repos/{{owner}}/{{repo}}/{path}", "--jq", jq)
    return [json.loads(line) for line in out.split("\n") if line.strip()]  # a title may hold other line separators


def pull_requests(gh, state):
    """(the pull requests that count, newest first, how many others)"""
    return inside(api_items(gh, f"pulls?state={state}&per_page=100",
                            ".[] | {number, title, headRefName: .head.ref, author_association}"))
