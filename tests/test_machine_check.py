"""scripts/machine_check.py: the logins with write rights that lie outside the token store. Every home, Windows disk, work
folder and checkout is a temporary one, and every login and token is made up: nothing here reads the machine it runs on."""
import ast
import contextlib
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import machine_check  # noqa: E402
from gamelab import vault  # noqa: E402

LOGIN, PERSON = "made-up-login", "Made Up Person"
TOKEN = "ghp_" + "Zq7Rw2Xk" * 4 + "Jv9T"  # built here: no text of this file has the form of a token
OTHER = "cf-Yp4Ln8Bc" * 4  # a secret of no known form
KEY = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n" + OTHER + "\n"
HOSTS = f"github.com:\n    users:\n        {LOGIN}:\n            oauth_token: {TOKEN}\n    user: {LOGIN}\n"
HOSTS_AWAY = f"github.com:\n    users:\n        {LOGIN}:\n    user: {LOGIN}\n"
PEM = "-----BEGIN RSA " + "PRIVATE KEY-----\n" + OTHER + "\n"
NETRC = f"machine github.com login {LOGIN} password {OTHER}\n"
WRANGLER = f'oauth_token = "{OTHER}"\nrefresh_token = "{OTHER}"\n'
HELPER = "[credential]\n\thelper = store\n"

# (the place that is named, the file, what it holds, how the output names the file). A file starts with the folder of `World`.
FILES = [
    ("store", f"home/.config/gamelab-ship/{LOGIN}.token", TOKEN, "~/.config/gamelab-ship/*.token"),
    ("store", f"home/.config/gamelab-ship/{LOGIN}.txt", TOKEN, "~/.config/gamelab-ship/*"),
    ("store", f"home/.config/gamelab-ship/{LOGIN}.token.bak", TOKEN, "~/.config/gamelab-ship/*"),
    ("store", f"home/.config/gamelab-ship/{PERSON}/a.token", TOKEN, "~/.config/gamelab-ship/*/*.token"),
    ("gh", "home/.config/gh/hosts.yml", HOSTS, "~/.config/gh/hosts.yml"),
    ("gh", "home/.config/gh/hosts.yml", '{"github.com": {"oauth_token": "%s"}}' % TOKEN, "~/.config/gh/hosts.yml"),
    ("wrangler", "home/.wrangler/config/default.toml", WRANGLER, "~/.wrangler/config/default.toml"),
    ("wrangler", "home/.config/.wrangler/config/default.toml", f'api_token = "{OTHER}"', "~/.config/.wrangler/config/default.toml"),
    ("netrc", "home/.netrc", NETRC, "~/.netrc"),
    ("netrc", "home/.netrc", f"{NETRC}machine github.com login b\n", "~/.netrc"),  # the later entry has no password
    ("work", "work/keys/cloudflare.token", OTHER, "WORK/keys/cloudflare.token"),
    ("work", f"work/keys/{LOGIN}.txt", f"a note\n{TOKEN}\n", "WORK/keys/*"),
    ("work", f"work/keys/{PERSON}/x", TOKEN, "WORK/keys/*/*"),
    ("work", "work/keys/a/cloudflare.token", OTHER, "WORK/keys/*/cloudflare.token"),
    ("work", "work/keys/large", "x" * 1_000_000 + "\n" + TOKEN, "WORK/keys/*"),
    ("work", "work/keys/cloudflare.token.old", OTHER, "WORK/keys/*cloudflare*"),
    ("work", "work/keys/cloudflare.analytics", OTHER, "WORK/keys/*cloudflare*"),
    ("work", f"work/keys/{LOGIN}-Cloudflare", OTHER, "WORK/keys/*cloudflare*"),
    ("work", "work/keys/x", TOKEN.encode("utf-16"), "WORK/keys/*"),  # as `>` of PowerShell 5 writes it
    ("work", "work/keys/cloudflare/token", OTHER, "WORK/keys/*cloudflare*/*"),
    ("work", f"work/keys/Cloudflare.old/{PERSON}/api.txt", OTHER, "WORK/keys/*cloudflare*/*/*"),
    ("git", "etc/gitconfig", HELPER, "gitconfig"),
    ("git", "home/.gitconfig", HELPER, "~/.gitconfig"),
    ("git", "home/.gitconfig", '[credential "https://github.com"]\n\thelper = /made/up/program --flag\n', "~/.gitconfig"),
    ("git", "home/.gitconfig", "[core]\n\taskpass = /made/up/program\n", "~/.gitconfig"),
    ("git", "home/.config/git/config", f'[http "https://github.com/"]\n\textraheader = Authorization: {OTHER}\n', "~/.config/git/config"),
    ("git", "home/.gitconfig", f'[url "https://{LOGIN}:{OTHER}@github.com/"]\n\tinsteadOf = https://github.com/\n', "~/.gitconfig"),
    ("git", "checkout/.git/config", f'[remote "origin"]\n\turl = https://{LOGIN}:{OTHER}@example.com/a\n', "CHECKOUT/.git/config"),
    ("git", "checkout/.git/config", f'[remote "origin"]\n\tpushurl = https://{TOKEN}@example.com/a\n', "CHECKOUT/.git/config"),
    ("git", "checkout/.git/config", f'[remote "origin"]\n\turl = https://{"0a1b" * 10}@example.com/a\n', "CHECKOUT/.git/config"),
    ("git", "checkout/.git/config.worktree", HELPER, "CHECKOUT/.git/config.worktree"),
    ("git", "notes/.git/config", HELPER, "NOTES/.git/config"),
    ("git", "home/.git-credentials", f"https://{LOGIN}:{OTHER}@github.com\n", "~/.git-credentials"),
    ("git", "home/.config/git/credentials", f"https://{LOGIN}:{OTHER}@github.com\n", "~/.config/git/credentials"),
    ("ssh", "home/.ssh/id_ed25519", KEY, "~/.ssh/id_ed25519"),
    ("ssh", f"home/.ssh/{LOGIN}", KEY, "~/.ssh/*"),
    ("ssh", f"home/.ssh/{PERSON}/a/id_rsa", KEY, "~/.ssh/*/*/id_rsa"),
    ("ssh", "home/.ssh/id_rsa", "\n" + PEM, "~/.ssh/id_rsa"),
    ("ssh", "home/.ssh/id_rsa", f"Bag Attributes\n    friendlyName: {LOGIN}\nKey Attributes: <No Attributes>\n{PEM}", "~/.ssh/id_rsa"),
    ("ssh", "home/.ssh/id_rsa", PEM.encode("utf-16"), "~/.ssh/id_rsa"),
    ("start file", "home/.bashrc", f"# a line\nexport GH_TOKEN={OTHER}\n", "~/.bashrc"),
    ("start file", "home/.profile", f"SOME_NAME={TOKEN}\n", "~/.profile"),
    ("start file", "home/.pam_environment", f"GITHUB_TOKEN DEFAULT={OTHER}\n", "~/.pam_environment"),
    ("start file", "home/.config/fish/config.fish", f"set -gx CF_API_TOKEN {OTHER}\n", "~/.config/fish/config.fish"),
    ("start file", f"home/.config/environment.d/{LOGIN}.conf", f"CLOUDFLARE_API_TOKEN={OTHER}\n", "~/.config/environment.d/*.conf"),
    ("start file", "home/.claude/settings.json", '{"env": {"GH_TOKEN": "%s"}}' % OTHER, "~/.claude/settings.json"),
    ("start file", "home/.claude.json", '{"mcpServers": {"a": {"env": {"A": "%s"}}}}' % TOKEN, "~/.claude.json"),
    ("start file", "etc/environment", f'GITHUB_TOKEN="{OTHER}"\n', "environment"),
    ("start file", f"etc/profile.d/{LOGIN}.sh", f"export GITHUB_TOKEN='{OTHER}'\n", "profile.d/*.sh"),
    ("start file", "checkout/.env", f"CLOUDFLARE_API_KEY = {OTHER}\n", "CHECKOUT/.env"),
    ("start file", "checkout/.env", f"GH_TOKEN={OTHER}\r\n".encode("utf-16"), "CHECKOUT/.env"),
    ("start file", "checkout/.env", f"A=1\r\nB={TOKEN}\r\n".encode("utf-16-be"), "CHECKOUT/.env"),
    ("start file", "checkout/hosting/wrangler/.env", f"CLOUDFLARE_API_TOKEN={OTHER}\n", "CHECKOUT/hosting/wrangler/.env"),
    ("start file", "checkout/.claude/settings.local.json", '{"env": {"GH_TOKEN": "%s"}}' % OTHER, "CHECKOUT/.claude/settings.local.json"),
]
USERS = "mnt/c/Users"
W = f"{USERS}/{PERSON}"
WINDOWS = [
    ("gh", f"{W}/AppData/Roaming/GitHub CLI/hosts.yml", HOSTS_AWAY, "WINDOWS-HOME/AppData/Roaming/GitHub CLI/hosts.yml"),
    ("wrangler", f"{W}/.wrangler/config/default.toml", WRANGLER, "WINDOWS-HOME/.wrangler/config/default.toml"),
    ("wrangler", f"{W}/AppData/Roaming/xdg.config/.wrangler/config/default.toml", WRANGLER,
     "WINDOWS-HOME/AppData/Roaming/xdg.config/.wrangler/config/default.toml"),
    ("netrc", f"{W}/.netrc", NETRC, "WINDOWS-HOME/.netrc"),
    ("netrc", f"{W}/_netrc", NETRC, "WINDOWS-HOME/_netrc"),
    ("git", f"{W}/.gitconfig", HELPER, "WINDOWS-HOME/.gitconfig"),
    ("git", f"{W}/.config/git/config", HELPER, "WINDOWS-HOME/.config/git/config"),
    ("git", f"{W}/.git-credentials", f"https://{LOGIN}:{OTHER}@github.com\n", "WINDOWS-HOME/.git-credentials"),
    ("git", "mnt/c/Program Files/Git/etc/gitconfig", HELPER, "mnt/*/Program Files/Git/etc/gitconfig"),
    ("git", f"{W}/AppData/Local/Programs/Git/etc/gitconfig", HELPER, "WINDOWS-HOME/AppData/Local/Programs/Git/etc/gitconfig"),
    ("ssh", f"{W}/.ssh/id_rsa", KEY, "WINDOWS-HOME/.ssh/id_rsa"),
    ("ssh", f"{W}/.ssh/{LOGIN}.ppk", f"PuTTY-User-Key-File-3: ssh-ed25519\nEncryption: none\nComment: {LOGIN}\n{OTHER}\n",
     "WINDOWS-HOME/.ssh/*"),
    ("start file", f"{W}/.bashrc", f"export GH_TOKEN={OTHER}\n", "WINDOWS-HOME/.bashrc"),
    ("start file", f"{W}/.bashrc", f"export GH_TOKEN={TOKEN}\r\n".encode("utf-16"), "WINDOWS-HOME/.bashrc"),
    ("start file", f"{W}/.claude/settings.json", '{"env": {"GH_TOKEN": "%s"}}' % OTHER, "WINDOWS-HOME/.claude/settings.json"),
]
NOTHING = [  # what must not count
    ("home/.config/gh/hosts.yml", "{}\n"),
    ("home/.gitconfig", "[credential]\n\thelper =\n\thelper = !/usr/bin/gh auth git-credential\n[remote \"a\"]\n\turl = ssh://git@host/a\n"),
    ("home/.git-credentials", ""),
    ("home/.netrc", f"machine github.com login {LOGIN}\n"),
    ("home/.ssh/id_ed25519.pub", "ssh-ed25519 AAAA made-up\n"),
    ("home/.bashrc", 'unset GH_TOKEN\nexport GH_TOKEN\nexport GH_TOKEN=\nGH_TOKEN= gh pr list\nGH_TOKEN="" gh pr list\n'
                     '[ -n "${GH_TOKEN:-}" ] && [ "$GH_TOKEN" = x ]\n# GH_TOKEN=yours\nMY_GH_TOKENS=3\n'),
    ("work/keys/publish.login", LOGIN),
    ("work/keys/cloudflare.account", "0a1b" * 8),
    ("work/keys/a/cloudflare.account", "0a1b" * 8),
    ("work/keys/cloudflare.database", "0a1b2c3d-0a1b-0a1b-0a1b-0a1b2c3d4e5f"),
    (f"home/.config/gamelab-ship/.{LOGIN}.0a1b", ""),  # what a `put` that was cut off leaves
    ("checkout/.git/config", f'[remote "origin"]\n\turl = https://{LOGIN}@example.com/a\n'),  # a name alone gives no rights
    (f"{USERS}/Public/.netrc", NETRC),
]


class World(unittest.TestCase):
    def setUp(self):
        self.fresh()

    def fresh(self):
        """An empty machine: a home, a system, a Windows disk, a work folder, this checkout and the notes checkout."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp / "home"), "GAMELAB_WORK_DIR": str(self.tmp / "work"),
                    "GAMELAB_NOTES_DIR": str(self.tmp / "notes")}
        for name in ("home", "work/keys", "etc"):
            (self.tmp / name).mkdir(parents=True)
        for name in ("checkout", "notes"):
            subprocess.run(["git", "init", "-q", str(self.tmp / name)], env=self.env, check=True)

    def put(self, name, text):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def check(self, *argv, **env):
        """(exit code, all that was printed), with no part of a token or a login in it."""
        t, out = self.tmp, io.StringIO()
        machine = {"git": [f"{t}/etc/gitconfig"], "start": [f"{t}/etc/environment", f"{t}/etc/profile.d/*.sh"],
                   "windows": f"{t}/mnt/*/Users/*", "windows_git": f"{t}/mnt/*/Program Files/Git/etc/gitconfig"}
        with mock.patch.dict(os.environ, {**self.env, **env}, clear=True), mock.patch.object(machine_check, "MACHINE", machine), \
                mock.patch.object(machine_check.paths, "REPO_ROOT", t / "checkout"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = machine_check.main(list(argv))
            except SystemExit as e:
                code = e.code
        said = out.getvalue()
        for secret in (TOKEN, OTHER):
            for at in range(len(secret) - 7):
                self.assertNotIn(secret[at:at + 8], said)
        for name in (LOGIN, PERSON):
            self.assertNotIn(name, said)
        return code, said

    def finds(self, place, shown, **env):
        code, said = self.check(**env)
        self.assertEqual(code, 1, said)
        self.assertRegex(said, rf"(?m)^found: {place}: .*{re.escape(shown)}$")
        self.assertIn("machine_check: 1 outside the store, 0 unread", said)
        return said

    def clean(self, **env):
        code, said = self.check(**env)
        self.assertEqual(code, 0, said)
        self.assertIn("machine_check: 0 outside the store, 0 unread", said)
        return said


class Places(World):
    def test_a_clean_home_exits_0(self):
        self.put(f"home/.config/gamelab-ship/{LOGIN}.token", vault.MAGIC + b"sealed")
        self.assertIn("1 in the store", self.clean())

    def test_each_place_with_a_login_is_found_and_named(self):
        for place, name, text, shown in FILES + WINDOWS:
            with self.subTest(name, text=text[:20]):
                self.fresh()
                self.put(name, text)
                self.finds(place, shown)

    def test_what_is_no_login_is_not_found(self):
        for name, text in NOTHING:
            with self.subTest(name):
                self.fresh()
                self.put(name, text)
                self.clean()

    def test_a_link_with_the_name_of_Cloudflare_to_a_folder(self):
        for target in ("else", "work/keys/a"):  # the second is also looked at under its own name, before the link
            with self.subTest(target):
                self.fresh()
                self.put(f"{target}/token", OTHER)
                (self.tmp / "work/keys/cloudflare").symlink_to(self.tmp / target)
                self.finds("work", "WORK/keys/*cloudflare*/*")

    def test_a_folder_above_the_keys_with_the_name_of_Cloudflare_says_nothing(self):
        self.put("cloudflare/keys/publish.login", LOGIN)
        self.clean(GAMELAB_WORK_DIR=str(self.tmp / "cloudflare"))

    def test_the_folders_that_the_environment_names(self):
        for place, name, text, variable, value, shown in (
                ("gh", "else/hosts.yml", HOSTS_AWAY, "GH_CONFIG_DIR", "else", "$GH_CONFIG_DIR/hosts.yml"),
                ("gh", "else/gh/hosts.yml", HOSTS, "XDG_CONFIG_HOME", "else", "$XDG_CONFIG_HOME/gh/hosts.yml"),
                ("git", "else/git/config", HELPER, "XDG_CONFIG_HOME", "else", "$XDG_CONFIG_HOME/git/config"),
                ("git", "else", HELPER, "GIT_CONFIG_GLOBAL", "else", "$GIT_CONFIG_GLOBAL"),
                ("git", "else", HELPER, "GIT_CONFIG_SYSTEM", "else", "$GIT_CONFIG_SYSTEM"),
                ("netrc", "else", NETRC, "NETRC", "else", "$NETRC")):
            with self.subTest(variable, name=name):
                self.fresh()
                self.put(name, text)
                self.finds(place, shown, **{variable: str(self.tmp / value)})

    def test_gh_says_where_its_token_is(self):
        self.put("home/.config/gh/hosts.yml", HOSTS)
        self.assertIn("github.com, with its token in the file", self.finds("gh", "hosts.yml"))
        self.put("home/.config/gh/hosts.yml", HOSTS_AWAY)
        self.assertIn("github.com, with its token kept elsewhere", self.finds("gh", "hosts.yml"))

    def test_a_file_that_a_git_config_includes(self):
        for how, value in (("[include]", "~/more"), ('[includeIf "gitdir:~/work/"]', "more")):
            with self.subTest(how):
                self.fresh()
                self.put("home/.gitconfig", f"{how}\n\tpath = {value}\n")
                self.put("home/more", f"{HELPER}[include]\n\tpath = .gitconfig\n")  # round in a circle: it ends
                self.finds("git", "a file that ~/.gitconfig includes")
        self.fresh()
        self.put(f"{W}/.gitconfig", "[include]\n\tpath = C:/made/up\n")
        self.put("mnt/c/made/up", HELPER)
        self.finds("git", "a file that WINDOWS-HOME/.gitconfig includes")

    def test_a_worktree_of_the_checkout_finds_the_config_they_share(self):
        run = {"env": self.env, "check": True, "capture_output": True}
        main = str(self.tmp / "checkout")
        subprocess.run(["git", "-C", main, "-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-q", "--allow-empty",
                        "-m", "a"], **run)
        subprocess.run(["git", "-C", main, "worktree", "add", "-q", str(self.tmp / "tree")], **run)
        self.put("checkout/.git/config", HELPER)
        (self.tmp / "checkout").rename(self.tmp / "main")
        self.put("tree/.git", f"gitdir: {self.tmp}/main/.git/worktrees/tree\n")
        (self.tmp / "tree").rename(self.tmp / "checkout")
        self.finds("git", "CHECKOUT/.git/config")

    def test_the_environment(self):
        said = self.finds("environment", "GH_TOKEN", GH_TOKEN=OTHER)
        self.assertNotIn("readonly", said)
        self.finds("environment", "SOME_NAME", SOME_NAME=f"x {TOKEN}")
        self.clean(GH_TOKEN="")

    def test_the_ssh_agent(self):
        for says, code, want in ((f"256 {OTHER} {LOGIN}\n256 {OTHER} {LOGIN}", 0, 1), ("The agent has no identities.", 1, 0),
                                 (f"error {LOGIN}", 2, 3)):
            with self.subTest(code=code):
                self.put("bin/ssh-add", f"#!/bin/sh\necho '{says}'\nexit {code}\n").chmod(0o755)
                env = {"PATH": f"{self.tmp / 'bin'}{os.pathsep}{self.env['PATH']}"}
                got, said = self.check(SSH_AUTH_SOCK="made-up", **env)
                self.assertEqual(got, want, said)
                if want == 1:
                    self.assertIn("the SSH agent holds 2 keys", said)
                self.clean(**env)  # without an agent nobody is asked

    def test_nothing_of_a_token_or_a_login_is_printed(self):
        for _, name, text, _ in FILES + WINDOWS:
            self.put(name, text)
        self.put("home/.netrc", f"{NETRC}machine {TOKEN} login a password {OTHER}\n")
        self.put(f"{W}/_netrc", f"{TOKEN} {LOGIN} no such word\n")
        self.put(f"{W}/.wrangler/config/default.toml", f"{TOKEN} {LOGIN} no toml")
        self.put(f"{W}/.gitconfig", f"[{TOKEN} {LOGIN}")
        code, said = self.check(GH_TOKEN=TOKEN, **{f"BASH_FUNC_{LOGIN}%%": TOKEN})  # `check` looks for the secrets
        self.assertEqual(code, 1, said)
        self.assertRegex(said, r"machine_check: \d\d outside the store, 3 unread")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_an_unreadable_place_exits_3_and_a_finding_wins(self):
        for name in ("home/.netrc", "home/.ssh/id_rsa", "home/.gitconfig", "work/keys/x", f"{W}/.netrc"):
            with self.subTest(name):
                self.fresh()
                self.put(name, NETRC).chmod(0)
                code, said = self.check()
                self.assertEqual(code, 3, said)
                self.assertIn("0 outside the store, 1 unread", said)
        for name in ("home/.ssh", "home/.config/gamelab-ship", "work/keys", W):
            with self.subTest(name):
                self.fresh()
                folder = self.put(f"{name}/x", "").parent
                folder.chmod(0)
                self.addCleanup(folder.chmod, 0o700)
                code, said = self.check()
                self.assertEqual(code, 3, said)
                self.put("home/.netrc", NETRC)
                self.assertEqual(self.check()[0], 1)

    def test_a_broken_link_is_unread(self):
        for name in ("home/.netrc", "home/.gitconfig", "home/.config/gh/hosts.yml", "home/.git-credentials", "home/.bashrc",
                     "home/.ssh/id_rsa", "home/.ssh", "home/.ssh/a/b", "home/.config", "home/.wrangler/config/default.toml",
                     "home/.config/environment.d", "home/.config/gamelab-ship", "home/.config/gamelab-ship/a.token", "work/keys/x",
                     W, f"{W}/.ssh", "mnt/c", "etc/profile.d"):
            with self.subTest(name):
                self.fresh()
                (self.tmp / name).parent.mkdir(parents=True, exist_ok=True)
                (self.tmp / name).symlink_to(self.tmp / "not mounted")
                code, said = self.check()
                self.assertEqual(code, 3, said)
                self.assertIn("not read: ", said)

    def test_a_work_or_notes_folder_that_cannot_be_looked_at_is_unread(self):
        def moved(name):  # to a disk that is gone
            (self.tmp / name).rename(self.tmp / "disk")
            (self.tmp / name).symlink_to(self.tmp / "not mounted")

        def closed(name):
            (self.tmp / name).chmod(0)
            self.addCleanup((self.tmp / name).chmod, 0o700)

        def round_in_a_circle(name):
            (self.tmp / name).rename(self.tmp / "disk")
            (self.tmp / name).symlink_to(self.tmp / name)
        for name, shown in (("work", "WORK"), ("notes", "NOTES")):
            for how in (moved, closed, round_in_a_circle):
                if how is closed and os.geteuid() == 0:  # root reads everything
                    continue
                with self.subTest(name, how=how.__name__):
                    self.fresh()
                    self.put("work/keys/cloudflare.token", OTHER)
                    self.put("notes/.git/config", HELPER)
                    self.put("home/.netrc", NETRC)
                    how(name)
                    code, said = self.check()  # what the other places hold is still said
                    self.assertEqual(code, 1, said)
                    self.assertRegex(said, rf"(?m)^not read: \w+: {shown}\b")
                    self.assertIn("2 outside the store, 1 unread", said)

    def test_a_named_folder_that_is_missing_is_unread(self):
        for variable, shown in (("GAMELAB_WORK_DIR", "WORK"), ("GAMELAB_NOTES_DIR", "NOTES")):
            for value in (str(self.tmp / "none"), "~no-such-made-up-user/x"):
                with self.subTest(variable, value=value):
                    code, said = self.check(**{variable: value})
                    self.assertEqual(code, 3, said)
                    self.assertRegex(said, rf"(?m)^not read: \w+: {shown} ")

    def test_a_usual_folder_that_is_missing_is_said(self):
        shutil.rmtree(self.tmp / "work")
        shutil.rmtree(self.tmp / "notes")
        said = self.clean(GAMELAB_WORK_DIR="", GAMELAB_NOTES_DIR="")  # a fresh clone has neither
        self.assertIn("not there: NOTES\nnot there: WORK\n", said)
        for name in (machine_check.paths.NOTES_DIR_NAME, machine_check.paths.WORK_DIR_NAME):
            (self.tmp / name).mkdir()
        said = self.clean(GAMELAB_WORK_DIR="", GAMELAB_NOTES_DIR="")
        self.assertIn("not there: NOTES/.git\nnot there: WORK/keys\n", said)

    def test_an_empty_folder_that_a_variable_or_a_link_names_is_unread(self):
        """The mount point of a disk that is not mounted."""
        (self.tmp / "empty").mkdir()
        for variable, name, shown in (("GAMELAB_WORK_DIR", machine_check.paths.WORK_DIR_NAME, "WORK/keys"),
                                      ("GAMELAB_NOTES_DIR", machine_check.paths.NOTES_DIR_NAME, "NOTES/.git")):
            for value in (str(self.tmp / "empty"), ""):
                with self.subTest(variable, value=value):
                    if not value:
                        (self.tmp / name).symlink_to(self.tmp / "empty")
                    code, said = self.check(**{variable: value})
                    self.assertEqual(code, 3, said)
                    self.assertRegex(said, rf"(?m)^not read: \w+: {shown} ")
                    self.assertIn("1 unread", said)

    def test_a_link_at_the_usual_place_to_a_disk_that_is_gone_is_unread(self):
        (self.tmp / machine_check.paths.NOTES_DIR_NAME).symlink_to(self.tmp / "not mounted")
        self.assertEqual(self.check(GAMELAB_NOTES_DIR="")[0], 3)

    def test_an_included_config_that_is_missing_is_unread(self):
        self.put("home/.gitconfig", "[include]\n\tpath = ~/more\n")
        code, said = self.check()
        self.assertEqual(code, 3, said)
        self.assertIn("a file that ~/.gitconfig includes", said)

    def test_a_folder_that_links_to_itself_ends(self):
        self.put("home/.ssh/id_rsa", KEY)
        for name in "ab":
            (self.tmp / "home/.ssh" / name).symlink_to(self.tmp / "home/.ssh")
        self.finds("ssh", "~/.ssh/id_rsa")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_folder_of_a_pattern_that_cannot_be_read(self):
        for name, text, mode in ((f"{W}/.netrc", NETRC, 0), (f"{W}/.netrc", NETRC, 0o444), ("etc/profile.d/a.sh", f"GH_TOKEN={OTHER}", 0),
                                 ("checkout/.git/worktrees/a/config.worktree", HELPER, 0)):
            with self.subTest(name, mode=mode):
                self.fresh()
                folder = self.put(name, text).parent
                folder = folder if folder.name == "profile.d" else folder.parent
                folder.chmod(mode)
                self.addCleanup(folder.chmod, 0o700)
                code, said = self.check()
                self.assertEqual(code, 3, said)
                self.assertIn("0 outside the store, 1 unread", said)

    def test_the_last_line_names_what_is_not_looked_at(self):
        self.assertRegex(self.clean(), r"not looked at: .*GIT_CONFIG_KEY_n.*files that a start file or ~/\.ssh/config names"
                                       r".*a token of Cloudflare under another name")

    def test_bad_use_exits_2(self):
        for argv in ((TOKEN,), (f"--{LOGIN}",)):
            self.assertEqual(self.check(*argv)[0], 2)

    def test_main_reads_only_the_home_of_the_environment(self):
        self.put("other/.netrc", NETRC)
        self.clean()
        self.finds("netrc", "~/.netrc", HOME=str(self.tmp / "other"))

    def test_the_work_folder_inside_a_checkout_is_said(self):
        self.put("checkout/.analysis-root", "")
        code, said = self.check(GAMELAB_WORK_DIR=str(self.tmp / "checkout" / "work"))
        self.assertEqual(code, 3, said)

    def test_no_absolute_path_outside_MACHINE(self):
        tree = ast.parse((ROOT / "scripts" / "machine_check.py").read_text(encoding="utf-8"))
        machine = [n for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "MACHINE"]
        self.assertEqual(len(machine), 1)
        inside = {id(n) for n in ast.walk(machine[0])}
        roots = re.compile(r"/(etc|mnt|home|usr|var|opt|root|run|proc|tmp|Users)\b")
        self.assertTrue(any(isinstance(n, ast.Constant) and roots.match(str(n.value)) for n in ast.walk(machine[0])))
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in inside:
                self.assertFalse(roots.match(n.value), n.value)


class Declared(World):
    """What the maintainer has written down as read-only."""

    def declare(self, said):
        """Write the lines that the output gives, as the maintainer would."""
        lines = re.findall(r"(?m)^ +(\d+ \S.*)$", said)
        self.put("work/keys/machine.readonly", "".join(f"{line}\n" for line in lines))
        return lines

    @staticmethod
    def line(path, shown):
        return f"{path.stat().st_mtime_ns} {hashlib.sha256(str(path).encode()).hexdigest()[:12]} {shown}"

    def test_a_declared_login_covers_no_other_file(self):
        first = self.put("home/.ssh/read_only_key", KEY)
        self.declare(self.finds("ssh", "~/.ssh/*"))
        self.clean()
        second = self.put("home/.ssh/write_key", KEY)
        os.utime(second, ns=(1, first.stat().st_mtime_ns))
        self.assertIn("1 declared", self.finds("ssh", "~/.ssh/*"))

    def test_a_declared_login_does_not_count_until_its_file_changes(self):
        path = self.put(f"{W}/.ssh/id_rsa", KEY)
        said = self.finds("ssh", "WINDOWS-HOME/.ssh/id_rsa")
        self.assertIn("only the maintainer writes", said)
        self.assertEqual(self.declare(said), [self.line(path, "WINDOWS-HOME/.ssh/id_rsa")])
        said = self.clean()
        self.assertIn("declared read-only by the maintainer: ssh: ", said)
        self.assertIn("1 declared", said)
        os.utime(path, ns=(1, path.stat().st_mtime_ns + 1))
        self.finds("ssh", "WINDOWS-HOME/.ssh/id_rsa")

    def test_what_cannot_be_declared(self):
        for name, shown in (("work/keys/cloudflare.token", "WORK/keys/cloudflare.token"),
                            (f"home/.config/gamelab-ship/{LOGIN}.token", "~/.config/gamelab-ship/*.token")):
            with self.subTest(shown):
                self.fresh()
                path = self.put(name, OTHER)
                self.assertEqual(self.declare(self.check()[1]), [])
                self.put("work/keys/machine.readonly", f"{self.line(path, shown)}\n")
                self.assertEqual(self.check()[0], 1)

    def test_a_line_that_cannot_be_read_exits_3(self):
        self.put("home/.netrc", NETRC)
        lines = self.declare(self.check()[1])
        self.put("work/keys/machine.readonly", f"1 ~/.netrc\n{lines[0]}\n")
        code, said = self.check()
        self.assertEqual(code, 3, said)
        self.assertIn("WORK/keys/machine.readonly", said)


if __name__ == "__main__":
    unittest.main()
