"""Refuse to write to the public repository when the credential is not the one named in WORK/keys/publish.login (ENV-7).

Why: everything on the public repository carries the name of whoever wrote it, and that cannot be taken back.
scripts/pr_open.py and scripts/land.py ask here just before they write, and the pre-push hook asks for every push:

    python3 -I scripts/publisher.py ADDRESS      # the address git is about to push to

`git` and `gh` keep credentials apart, so each is asked for the one it would use. The target decides:

- an address that does not name github.com (a folder, another host) is not the public repository: nothing is asked.
  shortcut: an ssh host alias of github.com is taken for another host;
- github.com in any form but a plain https address cannot be checked, so it is refused;
- a repository that GitHub calls private or internal, and that the named account does not own, is not the public one;
- any other repository needs the named credential. One that the named account owns counts before it is published too.

Without publish.login nothing is asked, as on an outside contributor's machine. On a machine that holds account data
(`data_machine` of check_personal.py) a missing file stops every write to a repository on GitHub that GitHub does not
call private or internal, also when it gives no answer.

No login and no token is printed; git's token reaches `gh` through the environment of that one call.

Exit codes: 0 go on; 2 bad use; 5 refused, or gh missing or failing.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import issue_row  # noqa: E402
from check_personal import data_machine  # noqa: E402
from gamelab import paths  # noqa: E402
from issue_row import Stop  # noqa: E402
from notes import clean_env  # noqa: E402

LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
GITHUB = re.compile(r"https://github\.com/([^/\s]+/[^/\s]+?)(?:\.git)?/?")


def login(name="publish"):
    """The login as WORK/keys/NAME.login has it, or None without that file; Stop(5) when it holds something else."""
    try:
        text = (paths.work_dir("keys") / f"{name}.login").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:  # ValueError: not UTF-8, or a work folder inside the source tree
        raise Stop(5, f"WORK/keys/{name}.login cannot be read ({type(e).__name__})") from None
    if not LOGIN.fullmatch(text):
        raise Stop(5, f"WORK/keys/{name}.login does not hold one login")
    return text


def asks():
    """False on a machine where nothing is asked."""
    return login() is not None or data_machine()


def guard(repo, used, how):
    """Stop(5) when `repo` is the public repository and `used()` is not the login that may write to it."""
    account = (login() or "").casefold()
    visibility, _, owner = issue_row.code_gh("api", f"repos/{repo}", "--jq",
                                             '"\\(.visibility) \\(.owner.login)"').strip().partition(" ")
    if visibility in ("private", "internal") and owner.casefold() != account:
        return
    if not account:
        raise Stop(5, "WORK/keys/publish.login is missing, and the repository is not a private one")
    if used().strip().casefold() != account:
        raise Stop(5, f"the credential of {how} is not the one named in WORK/keys/publish.login: use scripts/publish.py")


def check_gh():
    """Stop(5) when `gh` would write to the public repository with another credential than the named one."""
    if asks():
        guard("{owner}/{repo}", lambda: issue_row.code_gh("api", "user", "--jq", ".login"), "gh")


def ask(command, env, text=None, timeout=60):
    """The output of a command that handles a token, "" when it fails: its messages are never shown."""
    given = {"stdin": subprocess.DEVNULL} if text is None else {"input": text}
    try:
        p = subprocess.run(command, cwd=issue_row.ROOT, env=env, capture_output=True, text=True, timeout=timeout,
                           **given)
    except (OSError, ValueError, subprocess.TimeoutExpired):  # ValueError: the output is not UTF-8
        return ""
    return "" if p.returncode else p.stdout


def git_login(repo):
    """The login behind the credential that git would use for `repo` (OWNER/NAME), "" when there is none."""
    env = {**clean_env(), "GIT_ASKPASS": ""}  # and no question on the terminal: an answer is not a stored credential
    filled = ask(["git", "credential", "fill"], env, f"protocol=https\nhost=github.com\npath={repo}.git\n\n")
    token = re.search(r"^password=(.+)$", filled, re.M)
    return ask(["gh", "api", "user", "--jq", ".login"], {**env, "GH_TOKEN": token[1]}).strip() if token else ""


def check_address(url):
    """Stop(5) when a push to `url` would reach the public repository with another credential than the named one."""
    if not asks() or url and "github.com" not in url.casefold():
        return
    remote = GITHUB.fullmatch(url)
    if not remote:
        raise Stop(5, "the push address is not a plain https://github.com one, so its credential cannot be checked")
    guard(remote[1], lambda: git_login(remote[1]), "git")


def check_push():
    """`check_address` for every address that a plain `git push origin` writes to."""
    if asks():
        for url in ask(["git", "remote", "get-url", "--push", "--all", "origin"], clean_env()).splitlines() or [""]:
            check_address(url)


def main(argv):
    if len(argv) != 1:
        print("one push address", file=sys.stderr)
        return 2
    try:
        check_address(argv[0])
    except Stop as e:
        print(f"{e}: nothing pushed", file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
