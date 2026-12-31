"""Which logins with write rights lie on this machine outside the token store (gamelab/vault.py)?

Why: the store asks the maintainer for a passphrase at each use. A login anywhere else (gh, git, .netrc, a variable, an SSH
key, wrangler, the work folder) lets every program of this user, agents too, write to GitHub or Cloudflare without a question.
On WSL the homes on the Windows disks count as well, because their programs start from here.

    .venv/bin/python scripts/machine_check.py

It only reads files, and asks `git` for its configs and `ssh-add` for the number of keys. It uses no network, needs no
passphrase, and asks no program for a login. It never prints a line of a file: only the place, the file, a line's number and a
host. `*` stands for a file name that could be a person's, WINDOWS-HOME for a home on a Windows disk.

It cannot tell what a login may do, so it names each one. One that the maintainer knows to be read-only goes into
WORK/keys/machine.readonly, as the line that the output gives; when the file changes, it counts again.

ASSUMED: the paths of wrangler's settings (it was not installed where this was written). The last line of the output says what is
not looked at (NOT_LOOKED_AT).

A work or notes folder that a variable names, or a link, must be there and hold `keys` or `.git`, else it counts as not read: the
mount point of a disk that is not mounted is an empty folder. Without either, "not there" is only said.

Exit codes: 0 clean; 1 a login was found; 2 bad use; 3 nothing found, but a place could not be read.
"""
import argparse
import collections
import fnmatch
import hashlib
import netrc
import os
import re
import stat
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gamelab import paths, vault  # noqa: E402
from notes import clean_env  # noqa: E402

# Every absolute path that is read, so that a test can put a temporary machine in its place
MACHINE = {
    "git": ["/etc/gitconfig"],
    "start": ["/etc/environment", "/etc/profile", "/etc/bash.bashrc", "/etc/profile.d/*.sh"],
    "windows": "/mnt/*/Users/*",
    "windows_git": "/mnt/*/Program Files/Git/etc/gitconfig",
}
NO_PERSON = {"public", "default", "default user", "all users"}  # folders beside the Windows homes
START = (".bashrc", ".bash_profile", ".bash_login", ".profile", ".bash_aliases", ".zshrc", ".zshenv", ".zprofile",
         ".pam_environment", ".config/fish/config.fish", ".claude/settings.json", ".claude.json")
CHECKOUT = ("hosting/wrangler/.env", ".env", ".envrc", ".mcp.json", ".claude/settings.json", ".claude/settings.local.json")
VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "CLOUDFLARE_API_TOKEN",
             "CLOUDFLARE_API_KEY", "CF_API_TOKEN", "CF_API_KEY", "GIT_ASKPASS")
SHAPE = re.compile(r"gh[a-z]_[A-Za-z0-9]{20}|github_pat_[A-Za-z0-9_]{20}")  # a token of GitHub
# NAME=x, NAME = x, "NAME": "x", `set -gx NAME x` of fish, `NAME DEFAULT=x` of pam; not $NAME, and not an empty value
GIVEN = re.compile(rf"""(?<![\w$\{{])(?P<name>{'|'.join(VARIABLES)})(?:=|\s+=\s*|["']\s*:\s*|\s+(?:DEFAULT|OVERRIDE)=)["']?[^\s"';&#)]"""
                   rf"""|\bset\s+(?:-\S+\s+)*(?P<fish>{'|'.join(VARIABLES)})\s+["']?[^\s"';&#]""")
GH_HELPER = re.compile(r"""!(?:'(?:[^']*[/\\])?gh(?:\.exe)?'|"(?:[^"]*[/\\])?gh(?:\.exe)?"|(?:\S*[/\\])?gh(?:\.exe)?) auth git-credential\s*""")
ADDRESS = re.compile(r"https?://(?:[^/\s@:]*:[^/\s@]+|[^/\s@:]{20,}:?)@")  # a password, or a name so long that it can be a token
HOST = re.compile(r"(?=.{1,60}$)[a-z0-9-]+(\.[a-z0-9-]+)+")
SSH_NAME = re.compile(r"id_(rsa|dsa|ecdsa|ed25519|ecdsa_sk|ed25519_sk)")
READONLY = "machine.readonly"
DEPLOY_TOKEN = "cloudflare.token"  # in WORK/keys, where the hosted deploy read it before the store had it
NO_TOKEN = ("cloudflare.account", "cloudflare.database")  # ids that gamelab/web/publish.py reads there
NOT_LOOKED_AT = ("Windows' credential manager and its variables, a system keyring, docker and npm logins, git settings in "
                 "GIT_CONFIG_KEY_n variables, files that a start file or ~/.ssh/config names, keys outside ~/.ssh, "
                 "a token of Cloudflare under another name")

Spot = collections.namedtuple("Spot", "path shown")
Found = collections.namedtuple("Found", "place what shown line")  # line: what declares it read-only, None when nothing can


class NoAnswer(ValueError):
    """A program that is missing or failed. Its own words are not kept: they can hold a login."""


def answer(command, env, codes=(0,)):
    """(exit code, output) of a program that only reads."""
    try:
        p = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise NoAnswer from None
    if p.returncode not in codes:
        raise NoAnswer
    return p.returncode, p.stdout.decode("utf-8", "replace")


def git(*args):
    """What git says without the user's and the system's config: a damaged one would stop every call."""
    return answer(["git", *args], {**clean_env(), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})[1]


def text(path):
    return path.read_text(encoding="utf-8", errors="replace").replace("\0", "")  # UTF-16 has a zero byte beside each letter


def dangling(path):
    """Is there a link on the way to this path that leads nowhere now, as to a disk that is not mounted?"""
    return any(p.is_symlink() and not os.path.exists(p) for p in (path, *path.parents))


def host(name):
    return name if HOST.fullmatch(name) else "a host"  # a damaged file can have a token in that place


# ---- what one file holds: each gives the findings as texts ---------------------------------------------------------

def gh(path):
    lines = [line for line in text(path).splitlines() if line.strip() and not line.lstrip().startswith("#")]
    hosts = []
    for line in lines:
        top = re.fullmatch(r"""["']?([^\s"'{}:]+)["']?:\s*""", line)
        if top:
            hosts.append([top[1], False])
        elif hosts and re.match(r"\s+oauth_token:\s*\S", line):
            hosts[-1][1] = True
    for name, inside in hosts:
        yield f"gh is logged in to {host(name)}, with its token {'in the file' if inside else 'kept elsewhere'}"
    if not hosts and "".join(lines).strip() not in ("", "{}"):
        yield "gh has settings of a form that is not known here"


def wrangler(path):
    if any(tomllib.loads(text(path)).get(name) for name in ("oauth_token", "refresh_token", "api_token")):
        yield "wrangler is logged in"


class Netrc(netrc.netrc):
    """The standard one keeps only the last entry of a host, which can hide a password in an earlier one."""
    class Hosts(dict):
        def __setitem__(self, name, entry):
            if entry and (entry[2] or name not in self):
                super().__setitem__(name, entry)

    @property
    def hosts(self):
        return self.kept

    @hosts.setter
    def hosts(self, _):
        self.kept = self.Hosts()


def passwords(path):
    for name, (_, _, password) in Netrc(path).hosts.items():
        if password:
            yield f"a password for {host(name)}"


def credentials(path):
    if text(path).strip():
        yield "a login that git stored"


def private_key(path):
    with open(path, "rb") as f:  # every line: other text may stand before the key
        if any(re.search(b"PRIVATE KEY-----|PuTTY-User-Key-File", line.replace(b"\0", b"")) for line in f):
            yield "a private key"


def start_file(path):
    for number, line in enumerate(text(path).splitlines(), 1):
        given = None if line.lstrip().startswith("#") else GIVEN.search(line)
        if given:
            yield f"line {number} gives {given['name'] or given['fish']} a value"
        elif SHAPE.search(line):
            yield f"line {number} holds a token of GitHub"


def key_name(name):
    return name if name == DEPLOY_TOKEN else "*cloudflare*" if "cloudflare" in name.casefold() else "*"


def key_file(path, below):
    """`below` is the path from WORK/keys on: a folder there can have the name of Cloudflare too."""
    if path.name == DEPLOY_TOKEN:
        yield "the token of Cloudflare: scripts/vault.py put cloudflare, then delete the file"
    elif key_name(str(below)) != "*" and path.name not in NO_TOKEN:
        yield "a file under the name of Cloudflare, whose tokens have no form to know them by"
    else:
        with open(path, encoding="utf-8", errors="replace") as f:  # line by line: the file can be large
            if any(SHAPE.search(line.replace("\0", "")) for line in f):  # as in text()
                yield "a token of GitHub"


# ---- the places ------------------------------------------------------------------------------------------------------

class Look:
    """What was found so far, what could not be read, and the number of sealed files in the store."""

    def __init__(self):
        self.found, self.unread, self.absent, self.sealed, self.seen = [], [], [], 0, set()

    @staticmethod
    def why(e):
        return type(e).__name__  # never its text, which can quote the file

    def file(self, place, spot, check, declare=True):
        if (place, spot.path) in self.seen:
            return
        self.seen.add((place, spot.path))
        try:
            info = os.stat(spot.path)
            if stat.S_ISREG(info.st_mode):
                # the digest, because one shown name can stand for many files
                digest = hashlib.sha256(os.fsencode(os.path.realpath(spot.path))).hexdigest()[:12]
                line = f"{info.st_mtime_ns} {digest} {spot.shown}" if declare else None
                for what in check(spot.path):
                    self.found.append(Found(place, what, spot.shown, line))
        except (FileNotFoundError, NotADirectoryError):
            self.missing(place, spot)
        except (OSError, ValueError, netrc.NetrcParseError) as e:
            self.unread.append((place, spot.shown, self.why(e)))

    def missing(self, place, spot):
        if dangling(spot.path):
            self.unread.append((place, spot.shown, "a broken link"))

    def files(self, place, folder, name=lambda name: "*"):
        """The files of a folder; `name` gives what is shown of a file's name."""
        try:
            return [Spot(folder.path / n, f"{folder.shown}/{name(n)}") for n in sorted(os.listdir(folder.path))]
        except (FileNotFoundError, NotADirectoryError):
            self.missing(place, folder)
        except OSError as e:
            self.unread.append((place, folder.shown, self.why(e)))
        return []

    def tree(self, place, folder, name):
        """The files of a folder and of the folders in it, each folder once: a link can lead back. Once more under the name of
        Cloudflare, which changes what its files are."""
        real = (place, os.path.realpath(folder.path), key_name(folder.shown))
        if real not in self.seen:
            self.seen.add(real)
            for spot in self.files(place, folder, name):
                if os.path.isdir(spot.path):
                    yield from self.tree(place, spot, name)
                else:
                    yield spot

    def matching(self, place, pattern, start=Spot(Path("/"), "")):
        """What fits a pattern. Not `glob`: it passes over a folder that it may not read."""
        spots = [start]
        for part in pattern.strip("/").split("/"):
            if "*" in part:
                spots = [s for spot in spots for s in self.files(place, spot, lambda name, part=part: part)
                         if fnmatch.fnmatchcase(s.path.name, part)]
            else:
                spots = [Spot(spot.path / part, f"{spot.shown}/{part}") for spot in spots]
        return spots

    def store(self, folder):
        def unsealed(path):
            with open(path, "rb") as f:
                start = f.read(len(vault.MAGIC))
                if start == vault.MAGIC:
                    self.sealed += path.suffix == ".token"
                elif start:  # an empty one is what a `put` that was cut off leaves
                    yield "a file that is not sealed"
        for spot in self.tree("store", folder, lambda name: "*.token" if name.endswith(".token") else "*"):
            self.file("store", spot, unsealed, declare=False)

    def git_config(self, spot, home):
        """A config of git and all that it includes, whatever the condition: it can be true in another folder."""
        def settings(path):
            for item in filter(None, git("config", "--file", str(path), "--list", "-z").split("\0")):
                key, _, value = item.partition("\n")
                section, name = key.partition(".")[0], key.rpartition(".")[2]
                if section in ("include", "includeif") and name == "path" and value:
                    drive = re.fullmatch(r"([A-Za-z]):[/\\](.*)", value)
                    if drive:
                        target = Path(MACHINE["windows"].partition("/*")[0], drive[1].lower(), drive[2].replace("\\", "/"))
                    else:
                        target = home / value[2:] if value.startswith("~/") else path.parent / value
                    included = Spot(Path(os.path.normpath(target)), f"a file that {spot.shown} includes")
                    if not os.path.lexists(included.path):  # git says nothing, but a disk may not be mounted
                        self.unread.append(("git", included.shown, "it is missing"))
                    self.git_config(included, home)
                elif section == "credential" and name == "helper" and value and not GH_HELPER.fullmatch(value):
                    yield "a credential helper"
                elif key == "core.askpass" and value:
                    yield "a program that answers for a password (core.askpass)"
                elif section == "http" and name == "extraheader" and value:
                    yield "a header for each request (http.extraheader)"
                elif section != "credential" and ADDRESS.search(item) or SHAPE.search(item):
                    yield "an address or a setting with a login in it"
        self.file("git", spot, settings)

    def git_folder(self, repo, shown, home):
        """The configs of a checkout, for a worktree those of the checkout it belongs to."""
        try:
            os.lstat(repo / ".git")
            common = Path(git("-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n"))
        except (FileNotFoundError, NotADirectoryError):
            return
        except (OSError, NoAnswer) as e:
            self.unread.append(("git", f"{shown}/.git", self.why(e)))
            return
        start = Spot(common, f"{shown}/.git")
        for pattern in ("config", "config.worktree", "worktrees/*/config.worktree"):
            for spot in self.matching("git", pattern, start):
                self.git_config(spot, home)

    def ssh(self, folder):
        for spot in self.tree("ssh", folder, lambda name: name if SSH_NAME.fullmatch(name) else "*"):
            self.file("ssh", spot, private_key)

    def environment(self, env):
        for name, value in env.items():
            if value and name in VARIABLES or SHAPE.search(value):
                shown = name if re.fullmatch(r"[A-Za-z_]\w*", name) else "a variable"
                self.found.append(Found("environment", "a variable of this process", shown, None))
        if env.get("SSH_AUTH_SOCK"):
            try:
                code, listed = answer(["ssh-add", "-l"], env, codes=(0, 1))  # 1: it holds none
                if not code:
                    self.found.append(Found("ssh", f"the SSH agent holds {len(listed.splitlines())} keys", "$SSH_AUTH_SOCK", None))
            except NoAnswer as e:
                self.unread.append(("ssh", "$SSH_AUTH_SOCK", self.why(e)))

    def home(self, home, env):
        def at(name):
            return Spot(home / name, f"~/{name}")
        config = [at(".config")]
        if env.get("XDG_CONFIG_HOME"):  # as well as the usual one: a program without the variable still reads that
            config.append(Spot(Path(env["XDG_CONFIG_HOME"]), "$XDG_CONFIG_HOME"))

        def in_config(name):
            return [Spot(c.path / name, f"{c.shown}/{name}") for c in config]
        for name, variable, spots, check in (
                ("gh", "GH_CONFIG_DIR", in_config("gh/hosts.yml"), gh),
                ("wrangler", None, [at(".wrangler/config/default.toml"), *in_config(".wrangler/config/default.toml")], wrangler),
                ("netrc", "NETRC", [at(".netrc")], passwords),
                ("git", None, [at(".git-credentials"), *in_config("git/credentials")], credentials),
                ("start file", None, [at(name) for name in START], start_file)):
            if env.get(variable or ""):
                last = "hosts.yml" if name == "gh" else ""
                spots.append(Spot(Path(env[variable], last), f"${variable}/{last}".rstrip("/")))
            for spot in spots:
                self.file(name, spot, check)
        named = [Spot(Path(env[v]), f"${v}") for v in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM") if env.get(v)]
        for spot in (at(".gitconfig"), *in_config("git/config"), *named):
            self.git_config(spot, home)
        for folder in in_config("environment.d"):
            for spot in self.files("start file", folder, lambda name: "*.conf"):
                if spot.path.suffix == ".conf":
                    self.file("start file", spot, start_file)
        self.ssh(at(".ssh"))

    def system(self, home):
        for path in MACHINE["git"]:
            self.git_config(Spot(Path(path), path), home)
        for pattern in MACHINE["start"]:
            for spot in self.matching("start file", pattern):
                self.file("start file", spot, start_file)
        for spot in self.matching("git", MACHINE["windows_git"]):
            self.git_config(spot, home)
        for spot in self.matching("windows", MACHINE["windows"]):
            if spot.path.name.casefold() not in NO_PERSON and self.files("windows", Spot(spot.path, "WINDOWS-HOME")):
                self.windows_home(spot.path)

    def windows_home(self, home):
        for name, file, check in (
                ("gh", "AppData/Roaming/GitHub CLI/hosts.yml", gh),
                ("wrangler", ".wrangler/config/default.toml", wrangler),
                ("wrangler", "AppData/Roaming/xdg.config/.wrangler/config/default.toml", wrangler),
                ("netrc", ".netrc", passwords), ("netrc", "_netrc", passwords), ("git", ".git-credentials", credentials),
                *(("start file", name, start_file) for name in START)):
            self.file(name, Spot(home / file, f"WINDOWS-HOME/{file}"), check)
        for file in (".gitconfig", ".config/git/config", "AppData/Local/Programs/Git/etc/gitconfig"):  # the last: Git for one user
            self.git_config(Spot(home / file, f"WINDOWS-HOME/{file}"), home)
        self.ssh(Spot(home / ".ssh", "WINDOWS-HOME/.ssh"))

    def beside(self, place, variable, name, shown, inside):
        """The work or the notes folder, None when it is not there; `inside` is what it must hold. Not from
        gamelab/paths.py, which follows a link first: one to a disk that is gone would then pass as a folder that nobody has."""
        named = os.environ.get(variable)
        try:
            folder = Path(named).expanduser() if named else paths.main_checkout(paths.REPO_ROOT).parent / name
            if os.path.lexists(folder) or named:
                os.stat(folder)
                try:
                    os.lstat(folder / inside)
                except FileNotFoundError:
                    if named or folder.is_symlink():
                        self.unread.append((place, f"{shown}/{inside}", "it is missing"))
                    else:
                        self.absent.append(f"{shown}/{inside}")
                return folder
            self.absent.append(shown)
        except (OSError, RuntimeError) as e:  # RuntimeError: ~ of a user that is not there
            self.unread.append((place, shown, self.why(e)))
        return None

    def work(self, folder):
        """The key files; returns the lines with which the maintainer has declared some read-only."""
        try:
            keys = paths.ensure_outside_repo(folder) / "keys"
        except (OSError, ValueError) as e:  # not readable, or inside the source tree
            self.unread.append(("work", "WORK", self.why(e)))
            return set()
        for spot in self.tree("work", Spot(keys, "WORK/keys"), key_name):
            self.file("work", spot, lambda path: key_file(path, path.relative_to(keys)), declare=spot.path.name != DEPLOY_TOKEN)
        known = set()

        def lines(path):
            each = {line.strip() for line in text(path).splitlines() if line.strip()}
            known.update(each)
            if not all(re.fullmatch(r"\d+ [0-9a-f]{12} \S.*", line) for line in each):
                raise ValueError
            return ()
        self.file("declared", Spot(keys / READONLY, f"WORK/keys/{READONLY}"), lines)
        return known


class Parser(argparse.ArgumentParser):
    def error(self, message):
        super().error("no argument is taken")  # argparse would repeat it, and it can be a token in the wrong place


def main(argv=None):
    Parser(description=__doc__.split("\n", 1)[0]).parse_args(argv)
    look, home, known = Look(), Path.home(), set()
    look.store(Spot(vault.folder(), "~/.config/gamelab-ship"))
    look.home(home, os.environ)
    look.environment(dict(os.environ))
    look.system(home)
    for repo in dict.fromkeys((paths.REPO_ROOT, paths.main_checkout(paths.REPO_ROOT))):
        look.git_folder(repo, "CHECKOUT", home)
        for name in CHECKOUT:
            look.file("start file", Spot(repo / name, f"CHECKOUT/{name}"), start_file)
    notes = look.beside("git", paths.NOTES_DIR_ENV, paths.NOTES_DIR_NAME, "NOTES", ".git")
    if notes:
        look.git_folder(notes, "NOTES", home)
    work = look.beside("work", paths.WORK_DIR_ENV, paths.WORK_DIR_NAME, "WORK", "keys")
    if work:
        known = look.work(work)

    declared = [f for f in look.found if f.line in known]
    found = [f for f in look.found if f not in declared]
    for f in declared:
        print(f"declared read-only by the maintainer: {f.place}: {f.what}: {f.shown}")
    for f in found:
        print(f"found: {f.place}: {f.what}: {f.shown}")
    for place, shown, why in look.unread:
        print(f"not read: {place}: {shown} ({why})")
    for shown in look.absent:
        print(f"not there: {shown}")
    lines = dict.fromkeys(f.line for f in found if f.line)
    if lines:
        print(f"A login that can only read may stay: its line goes into WORK/keys/{READONLY}, which only the maintainer writes:")
        for line in lines:
            print(f"    {line}")
    print(f"machine_check: {len(found)} outside the store, {len(look.unread)} unread, {len(declared)} declared, {look.sealed} in "
          f"the store; not looked at: {NOT_LOOKED_AT}")
    return 1 if found else 3 if look.unread else 0


if __name__ == "__main__":
    sys.exit(main())
