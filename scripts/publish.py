"""The one way to write to the public repository: a finished item, a merge, a comment (ENV-7).

The maintainer runs scripts/ship.py, which uses this one: it shows what goes out, asks, publishes and merges.

Why: a habit is no check. A plain `git push`, a `gh pr create` or a clone without hooks must not be able to write there, so
the credential named in WORK/keys/publish.login is used by this script only. It asks macOS for the token once the
texts and the commit are checked (`land`: before the checks), and gives it to git and gh in the environment of each call
alone: it is never printed, written to a file or put on a command line.

The token is in a keychain of its own, ~/Library/Keychains/gamelab-ship.keychain-db, under the service `gamelab-ship` and
that login, spelled as in publish.login. That keychain has a password of its own, so macOS asks the maintainer while it is
locked; docs/design.md ("External tools") says how to make it. A login of `gh` is not used: every script can read it while
the maintainer is logged in. `gh` and git keep one of another account. On Linux (WSL) the token is in an encrypted file
instead, and the maintainer types its passphrase at the terminal each time: scripts/vault.py.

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
checks are green, and for any other pull request only when the maintainer has allowed it. It posts nothing: a finished item leaves the task
queue (`scripts/queue_row.py done ID`). Without a notes checkout nothing is pushed. It wants the report on the head's tree too, and
every commit it merges must carry the identity that `item` gives: one that was added elsewhere, on the web page for
example, was read by no one. `comment` is `scripts/pr_open.py comment`.

Exit codes: 0 done; 1 a check found something, no report for this tree, or BRANCH is public with another commit; 2 bad
use, a checkout that is shallow, not clean or not of the public repository, or a plain
git or gh would use the credential of publish.login; 3 no WORK/keys/publish.login, or a check that had nothing to compare
with; 5 the keychain or the store gave no token for that login, or git or gh failed; 8 rebase needed; 130
Ctrl-C at the passphrase, nothing sent. `land` leaves with the codes of scripts/land.py.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from time import sleep  # a name of its own: a test that replaces it leaves subprocess alone
from typing import NamedTuple
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carry  # noqa: E402
import github  # noqa: E402
import land  # noqa: E402
import pr_open  # noqa: E402
import publisher  # noqa: E402
from gamelab import paths, vault  # noqa: E402
from github import Stop  # noqa: E402
from notes import clean_env  # noqa: E402

STRICT = ("--require-local", "--require-notes")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git knows it in every repository
HELPER = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")  # it reads GH_TOKEN
LOCAL = {"rev-parse", "merge-base", "update-ref"}  # the calls of land.py that talk to no one
SHIP = "gamelab-ship"  # the keychain and the service in it
PLATFORM = sys.platform  # "linux": the token is in the store of gamelab/vault.py, anywhere else in the keychain
PERSON = 300  # seconds for typing the password of the keychain
# git without what can stand in for a commit or its parents (`git replace`, grafts): neither goes along with a push. The
# commands set it for themselves, so the checks they start see the same commits.
NO_STAND_INS = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": os.devnull}
MAX_TITLE = 256  # ASSUMED: GitHub's limit; refused here, because gh would refuse it after the push


BLANK = "\u115f\u1160\u3164\uffa0\u2800"  # letters and a symbol that show nothing


def plain(text):
    """`text` with every character that a terminal would act on, hide or not show written out: the view must show all of
    it. `isprintable` is false for the categories C* and Z*, but for the plain space."""
    return "".join(c if c in "\n\t" or c.isprintable() and unicodedata.category(c) not in ("Mn", "Me") and c not in BLANK
                   else ascii(c)[1:-1] for c in text.replace("\r\n", "\n"))


def hide(text, token):
    """`text` without `token`: as it is, URL-encoded, or in base64, also in the middle of it and over a line's end."""
    raw, forms = token.encode("utf-8"), [re.escape(token), re.escape(quote(token, safe=""))]
    for encode in (base64.b64encode, base64.urlsafe_b64encode):
        for before in range(3):  # where the token starts in a group of three bytes; the characters that only it decides
            whole = encode(bytes(before) + raw).decode("ascii")[(before * 8 + 5) // 6:(before + len(raw)) * 8 // 6]
            forms.append(r"\s*".join(map(re.escape, whole)))
    return re.sub("|".join(forms), "(token)", text, flags=re.IGNORECASE)


def run_git(*args, env=None, text=None):
    """The finished process, in this checkout."""
    try:
        return subprocess.run(["git", *args], cwd=github.ROOT, input=text, capture_output=True, encoding="utf-8",
                              errors="surrogateescape", env={**clean_env(), **NO_STAND_INS, **(env or {})})
    except FileNotFoundError:
        raise Stop(5, "git is not installed") from None


def must(p):
    if p.returncode:
        raise Stop(5, f"git failed: {plain(land.last_line(p))}")
    return p.stdout.strip()


def commit_id(ref):
    p = run_git("rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if p.returncode:
        raise Stop(2, f"{ref}: no such commit here")
    return p.stdout.strip()


def whole_history():
    """Stop(2) in a shallow checkout: git takes a commit that .git/shallow or the file in GIT_SHALLOW_FILE lists for one
    without parents, so the checks would pass over what is behind it."""
    if "GIT_SHALLOW_FILE" in os.environ or must(run_git("rev-parse", "--is-shallow-repository")) != "false":
        raise Stop(2, "the checkout is shallow (.git/shallow or GIT_SHALLOW_FILE), which hides commits from the checks: "
                      "nothing pushed")


def descends(commit, base):
    return run_git("merge-base", "--is-ancestor", base, commit).returncode == 0


def held(commit, base):
    """Whether a merge of `commit` into `base` would change nothing: its changes are there, under other commits."""
    p = run_git("merge-tree", "--write-tree", base, commit)
    return p.returncode == 0 and p.stdout.strip() == must(run_git("rev-parse", base + "^{tree}"))


MAIN = land.MAIN


def fetch_public(repo, *flags):
    """The finished fetch of the public `main` of `repo` into MAIN, which anyone may read: no token, and no question on the
    terminal. Everything is checked against what it brings, so it follows neither the settings of the user nor what `origin`
    fetches: the address and both names are written out. The full name: for `main` alone git takes a tag of that name first."""
    url, settings = push_address(repo)
    with own_git():
        return run_git("fetch", *flags, "--no-tags", "--refmap=", url, f"+refs/heads/main:{MAIN}",
                       env={**settings, "GIT_TERMINAL_PROMPT": "0"})


def fetch_main(repo):
    """`fetch_public`; one that the settings of the checkout stop has failed, and its last line says why."""
    try:
        return fetch_public(repo)
    except Stop as e:
        return subprocess.CompletedProcess([], 128, "", str(e).removesuffix(": nothing pushed"))


def addresses(remote):
    """What `remote` fetches from and pushes to, each as git lists it: several lines when it has several. Asked as the calls
    with the token are: a rewriting in the user's settings, which they do not follow, could hide a foreign address."""
    with own_git():
        return {publisher.ask(["git", "remote", "get-url", "--all", *push, remote], clean_env()).strip()
                for push in ((), ("--push",))}


def fetched_main():
    """The public `main` as the server gave it to this very fetch: neither refs/remotes/origin/main nor FETCH_HEAD is
    believed, which others can move. Stop unless `origin` is a repository of the login that publishes."""
    p = fetch_public(target()[1], "--porcelain", "--verbose", "--no-write-fetch-head")
    if p.returncode == 129:  # git's exit code for an option that it does not know
        raise Stop(5, "git is too old: `git fetch --porcelain` needs git 2.41 or newer")
    got = re.findall(rf" ([0-9a-f]+) {MAIN}$", must(p), re.M)  # flag, the id before, the id now, the ref
    if len(got) != 1:
        raise Stop(5, "git fetch did not say where the public main is")
    return got[0]


def push_address(repo):
    """(the address that a push to `repo` names, the settings to give git with every use of it); Stop(2) when git's own
    settings turn it into another: `url.*.insteadOf` and `pushInsteadOf`, or a remote whose name is the address, which a
    push to an address looks up too. So git itself is asked about a remote of that name (`git ls-remote --get-url` does not
    know the settings for a push). Asked before the question and again just before a push. The push must get the same
    settings: an `includeIf "hasconfig:remote.*.url:..."` can depend on the remote that is added here."""
    url = f"https://github.com/{repo}.git"
    with own_git():
        # The second one: NO_STAND_INS makes every git say that grafts are deprecated, which is no reason for a failed push.
        settings = more_config({f"remote.{url}.url": url, "advice.graftFileDeprecated": "false"})
        lines = publisher.ask(["git", "remote", "-v"], {**clean_env(), **settings}).splitlines()
        if [line for line in lines if line.startswith(url + "\t")] != [f"{url}\t{url} ({way})" for way in ("fetch", "push")]:
            raise Stop(2, "git's url settings turn the address of the repository into another one (git config --show-origin "
                          "--get-regexp '^(url|remote)[.]'): nothing pushed")
        check_settings()
    return url, settings


@contextmanager
def own_git():
    """For the calls of git that get the token: without the settings of the user and of the machine and without GIT_*, of
    which a proxy, a hook, a trace or a helper is enough to lead the token elsewhere. GIT_ALLOW_PROTOCOL only takes ways
    away. What git needs comes as settings of the command, which beat those of the checkout: the project's own hooks, and
    that the checkout is safe, which the user's settings may have said: every git before this one has worked in it."""
    given = {"core.hooksPath": str(github.ROOT / ".githooks"), "safe.directory": str(github.ROOT.resolve()),
             # Never into a submodule: its settings are its own, and check_settings() does not see them.
             "fetch.recurseSubmodules": "false", "push.recurseSubmodules": "no"}
    with vault.own_gh(), vault.environment(lambda name: name.startswith("GIT_") and name != "GIT_ALLOW_PROTOCOL",
                                           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1"):
        os.environ.update(more_config(given))
        yield


# The settings that a checkout may have when git gets the token: what `git clone`, `git worktree`, `git maintenance`,
# scripts/install_hooks.sh, gh and an editor write there. git gives the first and the last part of a name in small letters.
ALLOWED = re.compile(
    r"core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|autocrlf|eol)"
    r"|extensions\.(worktreeconfig|objectformat|refstorage|relativeworktrees)"
    r"|remote\..+\.(url|pushurl|fetch|tagopt|prune|gh-resolved)|branch\..+\.[a-z0-9-]+|user\.(name|email)"
    r"|init\.defaultbranch|gc\.auto|maintenance\.(auto|strategy)", re.DOTALL)


def check_settings():
    """Stop(2), inside own_git(), when the checkout itself or this worktree has a setting that is not ALLOWED, also from
    a file that it includes. The message has the name alone: a value can be a secret."""
    found = must(run_git("config", "--list", "--show-scope", "-z")).split("\0")
    for scope, (key, _, value) in zip(found[::2], (entry.partition("\n") for entry in found[1::2])):
        if scope not in ("local", "worktree") or ALLOWED.fullmatch(key) or key == "core.hookspath" and own_hooks(value):
            continue
        raise Stop(2, f"git's settings of this checkout hold {plain(re.sub(r'//[^/@]*@', '//', key))}, which git must not "
                      "follow with the token (git config --show-origin --get-all NAME shows where): nothing pushed")


def own_hooks(value):
    """Whether `value` names the hooks of this checkout, or of the main one when this is a worktree of it."""
    main = Path(must(run_git("rev-parse", "--path-format=absolute", "--git-common-dir"))).parent
    return (github.ROOT / value).resolve() in [(top / ".githooks").resolve() for top in (github.ROOT, main)]


def config_count():
    """How many settings the environment gives git; Stop(2) when that is no number that git would take at every call."""
    count = os.environ.get("GIT_CONFIG_COUNT") or "0"
    if not re.fullmatch(r"[0-9]{1,4}", count):
        raise Stop(2, "GIT_CONFIG_COUNT is not a small whole number: nothing pushed")
    return int(count)


def more_config(pairs):
    """The variables that give git the settings `pairs` after those that the environment gives it already."""
    count = config_count()
    env = {"GIT_CONFIG_COUNT": str(count + len(pairs))}
    for n, (key, value) in enumerate(pairs.items(), count):
        env.update({f"GIT_CONFIG_KEY_{n}": key, f"GIT_CONFIG_VALUE_{n}": value})
    return env


def target(remote="origin", name="publish"):
    """(the login in WORK/keys/NAME.login, OWNER/NAME of its repository), when `remote` fetches from it and pushes to it.
    Any other remote than `origin` must name another repository than `origin` does."""
    account = publisher.login(name)
    if account is None:
        raise Stop(3, f"WORK/keys/{name}.login is missing: it names the login that publishes")
    config_count()
    urls = addresses(remote)
    found = publisher.GITHUB.fullmatch(urls.pop())
    if urls or not found or found[1].split("/")[0].casefold() != account.casefold():
        raise Stop(2, f"{remote} is not a repository of the login in WORK/keys/{name}.login")
    if remote != "origin":
        public = "\n".join(addresses("origin")).casefold().split("\n")
        if "" in public:
            raise Stop(2, f"origin has no address to compare {remote} with")
        # In any form, ssh too: only the end of an address names the repository.
        if any(re.sub(r"(\.git)?/*$", "", url).endswith((f"/{found[1]}".casefold(), f":{found[1]}".casefold()))
               for url in public):
            raise Stop(2, f"{remote} is the same repository as origin")
    push_address(found[1])
    return account, found[1]


def ship_token(account):
    """The token of `account` from the maintainer's own keychain, "" when it is missing, stays locked or is not allowed.
    On Linux from the encrypted store, "" for a wrong passphrase; Stop(5) says what else is wrong there."""
    if PLATFORM == "linux":
        try:
            return vault.token(account)
        except KeyboardInterrupt:  # every command opens the door before it sends anything
            raise Stop(130, "stopped: nothing sent") from None
        except vault.Refused as e:
            raise Stop(5, str(e)) from None
    chain = Path.home() / "Library" / "Keychains" / f"{SHIP}.keychain-db"
    return publisher.ask(["security", "find-generic-password", "-a", account, "-s", SHIP, "-w", str(chain)], clean_env(),
                         timeout=PERSON).strip()


class Door:
    """git and gh with the credential of WORK/keys/NAME.login, for `repo` only. `private` is for ship.py's private repository:
    a plain git or gh may write there, and GitHub must call it private."""

    def __init__(self, account, repo, name="publish"):
        self.repo = repo
        private = name == "private"
        if not private:
            default = github.code_gh("api", "user", "--jq", ".login").strip(), publisher.git_login(repo)
            if account.casefold() in [login.casefold() for login in default]:
                raise Stop(2, "a plain git or gh here uses the credential of WORK/keys/publish.login, so everything could "
                              "write to the public repository: only this script may")
        self._token = ship_token(account)
        if not self._token and PLATFORM == "linux":
            raise Stop(5, f"the {SHIP} store gave no token for the login in WORK/keys/{name}.login: wrong passphrase, or "
                          "its file was changed")
        if not self._token:
            raise Stop(5, f"the {SHIP} keychain gave no token for the login in WORK/keys/{name}.login: it is missing, "
                          "stayed locked, was not allowed, or has the login in another spelling")
        self.login, self.mail = carry.noreply(self.gh)
        if self.login.casefold() != account.casefold():
            raise Stop(5, f"the token of the {'store' if PLATFORM == 'linux' else 'keychain'} is not the one named in "
                          f"WORK/keys/{name}.login")
        if self.gh("api", "repos/{owner}/{repo}", "--jq", ".full_name").strip().casefold() != repo.casefold():
            raise Stop(2, f"GitHub answers for another repository than {'private' if private else 'origin'} names")
        if private and self.gh("api", "repos/{owner}/{repo}", "--jq", ".visibility").strip() != "private":
            raise Stop(2, "GitHub does not call the repository private")

    def gh(self, *args):
        try:
            with vault.own_gh():
                return github.run_gh(github.ROOT, args, env={"GH_TOKEN": self._token, "GH_REPO": self.repo})
        except Stop as e:
            what, said = getattr(e, "uncut", (str(e), ""))
            raise type(e)(e.code, self.safe(what) + self.safe(said)[:github.SAID]) from None

    def git(self, *args, env=None):
        """The finished git. One that is not LOCAL must name the address of `repo` itself: what a remote's name leads to is
        up to the settings, and it can be a folder with a hook, a program or ssh."""
        url = f"https://github.com/{self.repo}.git"
        if args[0] not in LOCAL and next((arg for arg in args[1:] if not arg.startswith("-")), "") != url:
            raise Stop(2, f"git gets the token only for {url}: nothing pushed")
        settings = {} if args[0] in LOCAL else push_address(self.repo)[1]  # each time: they can change during a wait
        with own_git():
            check_settings()
            p = run_git(*HELPER, *args, env={**(env or {}), **settings, "GH_TOKEN": self._token, "GIT_ASKPASS": ""})
        if p.returncode:  # what is shown of it: a hook or a helper can print the token
            p.stdout, p.stderr = self.safe(p.stdout), self.safe(p.stderr)
        return p

    def safe(self, text):
        return plain(hide(text, self._token))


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


def check_range(commits, what):
    """Stop unless both checks pass on every commit of the range `commits`; the message calls it `what`."""
    for name, check, known in (("game data", land.data_check, (1,)), ("personal", check_commit, (1, 3))):
        p = check(commits)
        if p.returncode:
            print((p.stdout + p.stderr).strip(), file=sys.stderr)
            raise Stop(p.returncode if p.returncode in known else 2,
                       f"the {name} check of {what} did not pass: nothing pushed")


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
    whole_history()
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
        if held(tip, main):
            raise Stop(2, f"nothing to ship: main already holds the changes of {branch}")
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
    must(fetch_main(repo))
    if commit_id(MAIN) != main:
        raise Stop(8, f"rebase needed: main has moved, {branch} does not descend from it")
    who = identity(account)
    commit = build(tip, tree, parent, who, message)
    check_range(f"{parent}..{commit}", "the commit")
    return Plan(account, repo, branch, title, main, parent, commit, tree, who, files, counts)


def identity(account):
    """(login, noreply mail) of the login that publishes, as anyone may read them."""
    return carry.noreply(lambda *_: github.code_gh("api", f"users/{account}"))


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
    url, settings = push_address(plan.repo)
    there = must(door.git("ls-remote", url, f"refs/heads/{branch}", env=settings)).split("\t")[0]
    if there not in (commit, plan.parent if a.fix else ""):
        raise Stop(1, f"{branch} is on the public repository with another commit, which is never replaced: nothing "
                      "pushed (a fix goes on top with --fix)")
    must(fetch_main(plan.repo))  # once more: the question and the keychain may have taken minutes
    if commit_id(MAIN) != plan.main:
        raise Stop(8, f"main has moved past the published {branch}: publish it under a new name" if there == commit else
                   f"rebase needed: main has moved, {branch} does not descend from it: nothing pushed")
    if there != commit:
        url, settings = push_address(plan.repo)
        must(door.git("push", "--no-follow-tags", url, f"{commit}:refs/heads/{branch}", env=settings))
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
    """The exit code of land.py. `a.held` says whether the last check before the push stopped it, so that this run
    pushed nothing to main. Another run can have moved it meanwhile."""
    a.held = False
    if not door:
        account, repo = target()
        whole_history()
        door = Door(account, repo)
    try:
        url, settings = push_address(door.repo)
    except Stop as e:  # ship.py has published the branch by now, and says so
        print(e, file=sys.stderr)
        a.held = True
        return 5

    def known(call, **more):  # land.py knows a gh that fails as SystemExit, also after the push; so too a git not started
        def run(*args):
            try:
                return call(*args, **more)
            except Stop as e:
                print(e, file=sys.stderr)
                raise SystemExit(5) from None
        return run

    checked = []  # the commits land.py is about to push, as it names them for its checks

    def personal(commits):
        checked.append(commits)
        return check_commit(commits)

    def last():  # Door has made sure whose credential it is; this is the last step before the push
        a.held = True
        try:
            branch = json.loads(door.gh("pr", "view", a.number, "--json", "headRefName"))["headRefName"]
        except (ValueError, KeyError, TypeError):
            raise Stop(5, "gh did not name the branch of the pull request") from None
        check_head(door, branch, checked[-1])
        try:  # the wait for CI lies between the first look at the addresses and this push
            now = target()
        except Stop as e:
            raise Stop(5, str(e).removesuffix(": nothing pushed")) from None  # land.py says that too
        if now[1] != door.repo:
            raise Stop(5, "origin is another repository than before")
        a.held = False
    return land.land(a.number, merge=True, timeout=a.timeout, gh=known(door.gh), git=known(door.git, env=settings),
                     personal=personal, credential=last, to=url)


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
    os.environ.update(NO_STAND_INS)
    try:
        return a.run(a)
    except (Stop, carry.Stop) as e:
        print(e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main())
