"""scripts/publish.py: the one way to the public repository (ENV-7). Nothing here reaches GitHub: `gh` is a stand-in on
PATH, and git is the real one behind a wrapper that turns the repository's address into a bare one in a temporary folder.
The personal check is the real one with made-up files. Every login, token and value is made up."""
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import publish  # noqa: E402

TOKEN = "made-up-token-of-the-owner"
OTHER = "made-up-token-of-plain-git"
OWNER = "Made-Up-Owner"
MAIL = f"7+{OWNER}@users.noreply.github.com"
URL = f"https://github.com/{OWNER}/x" ".git"
NOTE = "A made-up line of the notes with a figure, 17 of 23 of something, long enough to be known again."
MESSAGE = "ENV-9: a made-up thing\n\nWhy it is made up.\n"

GIT = """#!/bin/sh
case "$1" in
  remote) exec "$REAL_GIT" "$@" ;;
  credential) printf 'username=x\\npassword=%s\\n' "$DEFAULT_GIT"; exit 0 ;;
esac
printf 'git' >> "$LOG"; printf ' %s' "$@" >> "$LOG"; printf ' [%s]\\n' "$GH_TOKEN" >> "$LOG"
exec "$REAL_GIT" -c "url.$BARE.insteadOf=$URL" "$@"
"""
SECURITY = """#!/bin/sh
printf 'security' >> "$LOG"; printf ' %s' "$@" >> "$LOG"; printf ' []\\n' >> "$LOG"
[ -f "$SHIP_LOCKED" ] && {{ echo 'User interaction is not allowed.' >&2; exit 36; }}
[ "$*" = "find-generic-password -a {owner} -s gamelab-ship -w $HOME/Library/Keychains/gamelab-ship.keychain-db" ] || exit 44
echo '{token}'
"""
GH = """#!{python} -I
import json, os, subprocess, sys
a, token = sys.argv[1:], os.environ.get("GH_TOKEN", "")
state = json.load(open(os.environ["STATE"], encoding="utf-8"))
with open(os.environ["LOG"], "a", encoding="utf-8") as f:
    f.write("gh " + " ".join(a) + f" [{{token}}] {{os.environ.get('GH_REPO', '')}}\\n")
if a[:2] == ["api", "user"]:
    who = state["token_of" if token == "{token}" else "default_git" if token else "default"]
    print(who if "--jq" in a else json.dumps({{"login": who, "id": state["id"]}}))
elif a == ["api", "users/{owner}"] and not token:
    print(json.dumps({{"login": "{owner}", "id": 7}}))
elif a[0] == "api" and token == "{token}":
    print(state["full_name"])
elif a[:2] == ["pr", "list"] and token == "{token}" and not state["pr_fails"]:
    at = subprocess.run(["git", "ls-remote", "origin", "refs/heads/" + a[a.index("--head") + 1]], capture_output=True,
                        text=True).stdout[:40]
    print(json.dumps([{{"url": "https://example.com/pull/" + n, "headRefOid": at if n == "7" else "0" * 40,
                       "isCrossRepository": n == "9"}} for n in state["open"]]))
elif a[:2] == ["pr", "create"] and state["create_fails"]:
    sys.exit("connection reset")
elif a[0] == "pr" and token == "{token}" and not state["pr_fails"]:
    if "--body-file" in a:
        open(os.environ["LOG"] + ".body", "wb").write(open(a[a.index("--body-file") + 1], "rb").read())
    print("https://example.com/pull/7")
else:
    sys.exit("HTTP 500")
"""


def program(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


class Base(unittest.TestCase):
    main = staticmethod(publish.main)  # the command that `run_` runs

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        bin_, self.work, notes = self.tmp / "bin", self.tmp / "work", self.tmp / "notes"
        for folder in (bin_, self.work / "keys", self.work / "publish", notes / "docs"):
            folder.mkdir(parents=True)
        for name, text in (("git", GIT), ("gh", GH.format(python=sys.executable, token=TOKEN, owner=OWNER)),
                           ("security", SECURITY.format(owner=OWNER, token=TOKEN))):
            (bin_ / name).write_text(text, encoding="utf-8")
            (bin_ / name).chmod(0o755)
        self.login = self.work / "keys" / "publish.login"
        self.login.write_text(OWNER + "\n", encoding="utf-8")
        for name, text in (("list", "listedword\n"), ("values", "7654321 412 938\n"), ("replies", "98765\n")):
            (self.tmp / name).write_text(text, encoding="utf-8")
        (notes / "docs" / "findings.md").write_text(NOTE + "\n", encoding="utf-8")
        self.log = self.tmp / "log"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GH_", "GITHUB_"))}
        env.update(PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", REAL_GIT=shutil.which("git"), LOG=str(self.log),
                   STATE=str(self.tmp / "state"), HOME=str(self.tmp / "home"), SHIP_LOCKED=str(self.tmp / "locked"),
                   DEFAULT_GIT=OTHER, BARE=str(self.tmp / "public.git"), URL=URL,
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GAMELAB_WORK_DIR=str(self.work),
                   GAMELAB_NOTES_DIR=str(notes), GAMELAB_PERSONAL_LIST=str(self.tmp / "list"),
                   GAMELAB_ACCOUNT_VALUES=str(self.tmp / "values"), GAMELAB_REPLY_VALUES=str(self.tmp / "replies"))
        self.repo = self.tmp / "repo"
        for patch in (mock.patch.dict(os.environ, env, clear=True),
                      mock.patch.object(publish.github, "ROOT", self.repo),
                      mock.patch.object(publish, "PLATFORM", "darwin")):  # on Linux too: tests/test_vault.py has its way
            patch.start()
            self.addCleanup(patch.stop)
        self.state()
        self.git("init", "-q", "--bare", "-b", "main", "public.git", cwd=self.tmp)
        self.git("init", "-q", "-b", "main", "repo", cwd=self.tmp)
        self.git("remote", "add", "origin", URL)
        self.root = self.commit("root", "a line\n")
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "-c", "env-9-thing")
        self.commit("wip: by listedword, half done", "a line\nhalf\n")
        self.commit("wip", "a line\none\ntwo\n")
        self.message, self.body = self.tmp / "message", self.tmp / "body"
        self.message.write_text(MESSAGE, encoding="utf-8")
        self.body.write_bytes(b"A clean text.\r\nend")
        self.read()

    def state(self, **kw):
        state = {"default": "someone", "default_git": "someone", "token_of": OWNER, "id": 7, "full_name": f"{OWNER}/x",
                 "pr_fails": False, "create_fails": False, "open": [], **kw}
        Path(os.environ["STATE"]).write_text(json.dumps(state), encoding="utf-8")

    def git(self, *a, cwd=None):
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "wip"), ("EMAIL", "w@example.com"))}
        p = subprocess.run(["git", *a], cwd=cwd or self.repo, env={**os.environ, **who}, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def commit(self, message, text):
        (self.repo / "file.txt").write_text(text, encoding="utf-8")
        self.git("add", "file.txt")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def tree(self):
        return self.git("rev-parse", "env-9-thing^{tree}")

    def hook(self, text):
        """The project's own pre-push hook, in the made-up checkout; git does not list it as a change."""
        (self.repo / ".git" / "info" / "exclude").write_text(".githooks\n", encoding="utf-8")
        program(self.repo / ".githooks" / "pre-push", text)

    def read(self, tree=None, added=2, of=None, gating=0):
        (self.work / "publish" / "env-9-thing.read").write_text(
            f"tree {tree or self.tree()}\nread {added} of {of or added} added lines, {gating} gating\n", encoding="utf-8")

    def public(self, ref="env-9-thing"):
        """The commit of a public branch, or ""."""
        return self.git("for-each-ref", "--format=%(objectname)", f"refs/heads/{ref}", cwd=self.tmp / "public.git")

    def move_main(self):
        """Someone else's commit on the public main, which this checkout has not seen."""
        public = self.tmp / "public.git"
        old = self.public("main")
        self.git("update-ref", "refs/heads/main",
                 self.git("commit-tree", old + "^{tree}", "-p", old, "-m", "another", cwd=public), cwd=public)

    def false_main(self):
        """A folder that has another main, with a commit that no one has read; the branch grows from it, and what is known
        here of the public main is moved to it. Without its settings the public side is as it was."""
        false = self.tmp / "false.git"
        self.git("init", "-q", "--bare", "-b", "main", str(false))
        self.git("switch", "-q", "main")
        self.unread = self.commit("unread", "a line\nunread\n")
        self.git("push", "-q", str(false), "main")
        self.git("switch", "-q", "-C", "env-9-thing")
        self.commit("wip", "a line\nunread\none\n")
        self.read(added=1)
        self.git("update-ref", "refs/remotes/origin/main", self.unread)
        return false

    def insteadof(self, folder):
        """The user's own settings say that the public address is `folder`."""
        file = self.tmp / "rewriting"
        file.write_text(f'[url "{folder}"]\n\tinsteadOf = {URL}\n', encoding="utf-8")
        os.environ["GIT_CONFIG_GLOBAL"] = str(file)

    def run_(self, *argv):
        """(exit code, everything printed); the token is in none of it, in no command line and in no file."""
        out = io.StringIO()
        self.log.write_text("", encoding="utf-8")  # the calls of this run only
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = self.main([str(a) for a in argv])
            except SystemExit as e:
                code = e.code
        self.lines = self.log.read_text(encoding="utf-8").splitlines()
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertFalse([name for name, value in os.environ.items() if TOKEN in value])
        for line in self.lines:
            self.assertNotIn(TOKEN, line.rpartition(" [")[0])
        for file in (f for folder in (self.repo, self.work, self.tmp / "public.git") for f in folder.rglob("*")):
            if file.is_file():
                self.assertNotIn(TOKEN.encode(), file.read_bytes(), file)
        return code, out.getvalue()

    def item(self, *more):
        return self.run_("item", "env-9-thing", "--message", self.message, *(more or ("--body-file", self.body)))

    def asked(self):
        self.assertFalse([line for line in self.lines if line.startswith("gh auth")])  # gh keeps no login that can write
        return any(line.startswith("security ") for line in self.lines)

    def refused(self, code, says, *more, asked=False):
        before = self.public()
        got, out = self.item(*more)
        self.assertEqual((got, self.public(), self.asked()), (code, before, asked), out)
        self.assertIn(says, out)
        self.assertFalse([line for line in self.lines if line.startswith("gh pr") or " push " in line])


class ItemTest(Base):
    def test_an_item_is_one_commit_with_its_pull_request(self):
        code, out = self.item("--body-file", self.body, "--draft")
        self.assertEqual(code, 0, out)
        commit = self.public()
        self.assertEqual(self.git("log", "--format=%P|%an|%ae|%cn|%ce|%ad|%cd|%B", "--date=format:%z", "-1", commit),
                         f"{self.root}|{OWNER}|{MAIL}|{OWNER}|{MAIL}|+0000|+0000|{MESSAGE.strip()}")
        self.assertEqual(self.git("rev-parse", commit + "^{tree}"), self.tree())
        self.assertNotIn("listedword", self.git("log", "--format=%B", commit))  # the unfinished commits stay here
        created = [line for line in self.lines if line.startswith("gh pr")]
        self.assertEqual(len(created), 1)
        self.assertTrue(created[0].startswith(
            "gh pr create --base main --head env-9-thing --title ENV-9: a made-up thing --body-file "), created)
        self.assertTrue(created[0].endswith(f"body.md --draft [{TOKEN}] {OWNER}/x"), created)
        self.assertEqual(Path(f"{self.log}.body").read_bytes(), self.body.read_bytes())
        self.assertIn("https://example.com/pull/7", out)

    def test_the_token_goes_only_to_the_calls_that_need_it(self):
        self.assertEqual(self.item()[0], 0)
        got = {line.split(" [")[0].replace("-c credential.helper= -c credential.helper=!gh auth git-credential ", "")
               .split()[1] for line in self.lines if f"[{TOKEN}]" in line}
        self.assertEqual(got, {"ls-remote", "push", "api", "pr"})

    def test_no_login_file_exits_3_and_names_it(self):
        self.login.unlink()
        self.refused(3, "WORK/keys/publish.login")
        self.assertEqual(self.lines, [])

    def test_a_ship_keychain_that_gives_no_token(self):
        (self.tmp / "locked").touch()  # missing, still locked, or not allowed: security fails the same way for all three
        self.refused(5, "the gamelab-ship keychain gave no token", asked=True)

    def test_macos_asks_the_keychain_once_and_never_the_store(self):
        with mock.patch.object(publish.vault, "token", side_effect=AssertionError("the store of Linux")):
            self.assertEqual(self.item()[0], 0)
        self.assertEqual(len([line for line in self.lines if line.startswith("security ")]), 1)

    def test_gh_follows_no_setting_of_the_user_when_it_gets_the_token(self):
        gh, seen, settings = self.tmp / "bin" / "gh", self.tmp / "seen", self.tmp / "settings"
        gh.rename(gh.with_name("real-gh"))
        gh.write_text(f'#!/bin/sh\nenv | sed -n "s/^\\(G[HI][A-Z]*_[A-Z_]*\\)=.*/\\1/p" | grep "^GH_\\|^GITHUB_" | sort | '
                      f'tr "\\n" " " >> "{seen}"\nls -A "$GH_CONFIG_DIR" | tr "\\n" " " >> "{seen}"\n'
                      f'echo "[$GH_TOKEN]" >> "{seen}"\nexec "$0/../real-gh" "$@"\n'.replace("$0/..", str(gh.parent)),
                      encoding="utf-8")
        gh.chmod(0o755)
        settings.mkdir()
        (settings / "config.yml").write_text("http_unix_socket: /made/up\n", encoding="utf-8")
        more = {"GH_HOST": "example.com", "GH_CONFIG_DIR": str(settings), "GITHUB_API_URL": "made-up", "GH_DEBUG": "api"}
        with mock.patch.dict(os.environ, more):
            code, out = self.item()
            self.assertEqual({name: os.environ.get(name) for name in more}, more)  # and all is as before afterwards
        self.assertEqual(code, 0, out)
        lines = seen.read_text(encoding="utf-8").splitlines()
        self.assertEqual({line for line in lines if TOKEN in line},
                         {f"GH_CONFIG_DIR GH_REPO GH_TELEMETRY GH_TOKEN [{TOKEN}]"})
        self.assertIn("GH_CONFIG_DIR GH_DEBUG GH_HOST GITHUB_API_URL config.yml []", lines)  # a plain gh is asked as it is

    def test_the_keychain_waits_longer_than_a_program(self):
        late = subprocess.TimeoutExpired("security", 300, output=TOKEN)
        not_text = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        for error in (OSError(), late, not_text):
            with mock.patch.object(publish.publisher.subprocess, "run", side_effect=error) as run:
                self.assertEqual(publish.ship_token(OWNER), "")
            self.assertGreaterEqual(run.call_args.kwargs["timeout"], 300)  # a person types a password

    def test_a_token_that_is_not_of_the_named_login(self):
        self.state(token_of="someone")
        self.refused(5, "not the one named", asked=True)

    def test_a_token_with_another_mail_than_the_commit_was_built_with(self):
        self.state(id=8)
        self.refused(5, "not the identity the commit was built with", asked=True)

    def test_a_false_main_in_the_settings_of_the_user(self):
        self.insteadof(self.false_main())
        self.refused(8, "rebase needed: main has moved")
        self.assertEqual(self.public("main"), self.root)

    def test_a_false_main_that_a_fetch_would_leave_alone(self):
        self.false_main()
        self.git("config", "remote.origin.fetch", "+refs/heads/main:refs/remotes/elsewhere/main")
        self.refused(8, "rebase needed: main has moved")
        self.assertEqual(self.public("main"), self.root)

    def test_a_plain_git_or_gh_must_not_be_able_to_write(self):
        self.state(default=OWNER.lower())  # what a plain gh uses
        self.refused(2, "a plain git or gh here")
        self.state(default_git=OWNER)  # what a plain git uses
        self.refused(2, "a plain git or gh here")

    def test_origin_must_be_the_public_repository(self):
        for flags in ((), ("--push",)):
            self.git("remote", "set-url", *flags, "origin", "https://github.com/" "someone/x.git")
            self.refused(2, "origin is not")
        self.git("config", "--unset", "remote.origin.pushurl")
        self.git("remote", "set-url", "origin", URL)
        self.state(full_name=f"{OWNER}/renamed")
        self.refused(2, "another repository", asked=True)

    def test_a_branch_that_is_public_with_another_commit(self):
        self.git("push", "-q", "origin", f"{self.root}:refs/heads/env-9-thing")
        self.refused(1, "never replaced", asked=True)

    def test_a_run_that_stopped_after_the_push_is_repeated(self):
        self.state(create_fails=True, open=["8", "9"])  # neither is this one
        code, out = self.item()
        self.assertEqual(code, 5)
        self.assertIn("pushed without a pull request: run the same command again", out)
        first = self.public()
        self.state()
        self.assertEqual((self.item()[0], self.public()), (0, first))
        self.assertFalse([line for line in self.lines if " push " in line])
        self.state(open=["7"])  # and once more, now that its pull request is there
        code, out = self.item()
        self.assertEqual(code, 0, out)
        self.assertIn("https://example.com/pull/7\n", out)
        self.assertFalse([line for line in self.lines if " push " in line or line.startswith("gh pr create")])

    def test_a_lost_answer_is_asked_for(self):
        self.state(create_fails=True, open=["8", "7"])
        code, out = self.item()
        self.assertEqual(code, 0, out)
        self.assertIn("https://example.com/pull/7\n", out)
        self.state(pr_fails=True)
        code, out = self.item()
        self.assertEqual(code, 5)
        self.assertIn("NOT KNOWN whether its pull request was opened", out)
        self.assertNotIn("without a pull request", out)

    def test_added_lines_that_git_would_not_count(self):
        (self.repo / ".gitattributes").write_text("*.txt -diff\n*.dat diff\n", encoding="utf-8")
        self.git("add", ".gitattributes")
        self.commit("wip", "a line\none\ntwo\n" + "three\n")
        self.read(added=2)  # what a plain numstat counts: the attributes alone
        self.refused(1, "no report on all 5 added lines")
        self.read(added=5)
        (self.repo / "é.dat").write_bytes(b"a\0b\n")
        self.git("add", "é.dat")
        self.git("commit", "-q", "-m", "wip")
        self.read(added=6)
        self.refused(1, "'é.dat' is a binary file")

    def test_a_fix_is_one_commit_on_top(self):
        self.assertEqual(self.item()[0], 0)
        first = self.public()
        self.commit("wip fix", "a line\none\nthree\n")
        self.read(added=1)
        self.message.write_text("ENV-9: a fix\n", encoding="utf-8")
        self.refused(1, "no report on all 2 added lines")  # without --fix it is the whole item again
        code, out = self.item("--fix")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.git("rev-list", self.public()).split()[1:], [first, self.root])
        self.assertFalse([line for line in self.lines if line.startswith("gh pr")])

    def test_a_fix_of_a_branch_that_someone_changed(self):
        self.assertEqual(self.item()[0], 0)
        first = self.public()
        self.git("push", "-q", "-f", "origin", "env-9-thing")
        self.git("update-ref", "refs/remotes/origin/env-9-thing", first)  # what this checkout last saw
        self.commit("wip fix", "a line\none\nthree\n")
        self.read(added=1)
        self.refused(1, "never replaced", "--fix", asked=True)

    def test_the_read_must_be_of_this_tree_and_whole(self):
        for kw in ({"tree": "0" * 40}, {"added": 1}, {"added": 1, "of": 2}, {"gating": 1}):
            self.read(**kw)
            self.refused(1, "no report on all 2 added lines")
        (self.work / "publish" / "env-9-thing.read").unlink()
        self.refused(1, "no report")

    def test_an_empty_body_or_message(self):
        self.body.write_text(" \n", encoding="utf-8")
        self.refused(2, "the body is empty")
        self.body.write_text("text\n", encoding="utf-8")
        for text, says in (("\n", "the message is empty"), ("\ntext\n", "first line"), ("x" * 257, "first line")):
            self.message.write_text(text, encoding="utf-8")
            self.refused(2, says)

    def test_a_finding_in_a_text_or_in_the_files(self):
        self.body.write_text("by listedword\n", encoding="utf-8")
        self.refused(1, "body:1: listed string [L1]")
        self.body.write_text("text\n", encoding="utf-8")
        self.message.write_text("ENV-9: x\n\nit has 7654321\n", encoding="utf-8")
        self.refused(1, "message:3")
        self.message.write_text(MESSAGE, encoding="utf-8")
        self.commit("wip", "a line\none\nlistedword\n")
        self.read()
        self.refused(1, "the personal check of the commit did not pass")

    def test_game_data_in_the_commit_but_not_in_the_checkout(self):
        self.git("switch", "-q", "main")
        self.git("switch", "-q", "-c", "env-9-data", "env-9-thing")
        (self.repo / "x.txt").write_text("ab" * 600 + "\n", encoding="utf-8")  # a long hex run
        self.git("add", "x.txt")
        self.git("commit", "-q", "-m", "wip")
        self.git("branch", "-q", "-f", "env-9-thing")
        self.git("switch", "-q", "main")
        self.assertFalse((self.repo / "x.txt").exists())
        self.read(added=3)
        self.refused(1, "x.txt: long hex/base64 run")

    def test_a_data_check_that_is_missing_or_fails(self):
        bad = self.tmp / "bad.py"
        bad.write_text("import sys\nsys.exit(7)\n", encoding="utf-8")
        for script in (self.tmp / "absent.py", bad):
            with mock.patch.object(publish.land, "GAME_DATA", script):
                self.refused(2, "the game data check of the commit did not pass")

    def test_a_check_that_cannot_compare_exits_3(self):
        for name in ("list", "values", "replies"):
            (self.tmp / name).rename(self.tmp / "away")
            self.refused(3, "could not compare")
            (self.tmp / "away").rename(self.tmp / name)
        os.environ["GAMELAB_NOTES_DIR"] = str(self.tmp / "none")
        self.refused(3, "could not compare")

    def test_a_checkout_that_is_not_clean_or_a_branch_that_is_none(self):
        (self.repo / "new").write_text("x", encoding="utf-8")
        self.refused(2, "not clean")
        (self.repo / "new").unlink()
        for branch, says in (("main", "main is not an item"), ("absent", "no such commit"), ("../x", "no such commit")):
            code, out = self.run_("item", branch, "--message", self.message, "--body-file", self.body)
            self.assertEqual((code, self.asked()), (2, False))
            self.assertIn(says, out)

    def test_main_that_the_branch_does_not_descend_from(self):
        self.git("switch", "-q", "main")
        moved = self.commit("another item", "a line\nzero\n")
        self.git("push", "-q", "origin", "main")
        self.git("update-ref", "refs/remotes/origin/main", self.root)  # not seen here yet
        self.refused(8, "main has moved")
        self.assertEqual(self.git("rev-parse", "origin/main"), moved)
        self.refused(8, "rebase needed")

    def test_a_branch_whose_changes_main_holds_already_needs_no_rebase(self):
        tree = self.git("rev-parse", "env-9-thing^{tree}")
        squashed = self.git("commit-tree", tree, "-p", self.root, "-m", "the same, as one commit")
        self.git("update-ref", "refs/heads/main", squashed)
        self.git("push", "-q", "origin", "main")
        self.git("reset", "-q", "--hard")
        self.git("update-ref", "refs/remotes/origin/main", squashed)
        self.refused(2, "nothing to ship: main already holds the changes of env-9-thing")

    def test_main_that_moves_between_the_checks_and_the_push(self):
        real = publish.ready

        def ready(*a, **kw):
            plan = real(*a, **kw)
            self.move_main()
            return plan
        with mock.patch.object(publish, "ready", ready):
            self.refused(8, "main has moved", asked=True)
        self.assertEqual(self.public(), "")

    def test_main_that_moves_before_the_pull_request_of_a_public_branch(self):
        self.state(create_fails=True)
        self.assertEqual(self.item()[0], 5)
        self.state()
        real = publish.ready
        with mock.patch.object(publish, "ready", lambda *a, **kw: (real(*a, **kw), self.move_main())[0]):
            self.refused(8, "publish it under a new name", asked=True)

    def test_an_item_that_changes_nothing(self):
        self.commit("back", "a line\n")
        self.refused(2, "changes nothing")


class LandTest(Base):
    at_view = staticmethod(lambda: None)  # what happens while land.py waits

    def land(self, head):
        """(exit code, output, the environments gh was asked with) of `land` for a green pull request."""
        self.git("push", "-q", "-f", "origin", f"{head}:refs/pull/7/head")
        views, real = [], publish.github.run_gh

        def run_gh(folder, args, input=None, env=None):
            if args[:2] != ("pr", "view"):
                return real(folder, args, input, env)
            views.append(env)
            self.at_view()
            return json.dumps({"headRefName": "env-9-thing", "state": "MERGED" if self.public("main") == head else "OPEN", 
                               "isDraft": False, "mergeable": "MERGEABLE", "headRefOid": head,
                               "baseRefName": "main", "title": "x",
                               "statusCheckRollup": [{"name": "a", "status": "COMPLETED", "conclusion": "SUCCESS"}]})
        with mock.patch.object(publish.github, "run_gh", run_gh):
            code, out = self.run_("land", "#7")
        self.assertFalse([line for line in self.lines if line.startswith("gh ") and
                          ("issue" in line.split() or "issues" in line)])
        return code, out, views

    def test_land_pushes_the_head_and_asks_for_no_issue(self):
        self.assertEqual(self.item()[0], 0)
        head = self.public()
        code, out, views = self.land(head)
        self.assertEqual((code, self.public("main")), (0, head), out)
        self.assertEqual(views, [{"GH_TOKEN": TOKEN, "GH_REPO": f"{OWNER}/x"}] * 4)
        self.assertTrue([line for line in self.lines if " push " in line and line.endswith(f"[{TOKEN}]")])
        self.assertTrue(out.endswith("#7 merged\n"), out)

    def test_an_address_that_changes_during_the_wait_for_ci(self):
        self.assertEqual(self.item()[0], 0)
        leak, head = self.tmp / "leak", self.public()
        program(self.tmp / "bin" / "git-remote-evil", f'#!/bin/sh\necho "$GH_TOKEN" >> "{leak}"\nexit 1\n')
        self.at_view = lambda: self.git("config", f"remote.{URL}.url", "evil::x")
        self.not_landed(head, "git's url settings turn", code=5)
        self.assertFalse(leak.exists())

    def test_the_options_of_the_done_line_are_gone(self):
        for more in (["--finish"], ["--id", "X-1"]):
            code, out = self.run_("land", "7", *more)
            self.assertEqual((code, self.lines), (2, []))
            self.assertIn("unrecognized arguments", out)

    def not_landed(self, head, says, code=1):
        got, out, _ = self.land(head)
        self.assertEqual((got, self.public("main")), (code, self.root), out)
        self.assertIn(says, out)

    def test_without_the_notes_checkout_nothing_is_pushed(self):
        self.assertEqual(self.item()[0], 0)
        os.environ["GAMELAB_NOTES_DIR"] = str(self.tmp / "none")
        self.not_landed(self.public(), "could not compare", code=3)

    def test_a_head_that_no_one_read_is_not_merged(self):
        self.assertEqual(self.item()[0], 0)
        first = self.public()
        self.read(tree="0" * 40)
        self.not_landed(first, "no report on all 2 added lines")
        (self.work / "publish" / "env-9-thing.read").unlink()
        self.not_landed(first, "no report on all 2 added lines")

    def test_a_commit_that_was_added_elsewhere_is_not_merged(self):
        self.assertEqual(self.item()[0], 0)
        first = self.public()
        ours, web = (OWNER, MAIL), ("GitHub", "noreply@" "github.com")
        self.commit("wip", "a line\none\nadded on the web\n")
        self.read(added=1)  # even with a report
        for author, committer in ((ours, web), (web, ours), ((OWNER, web[1]), ours)):
            who = {f"GIT_{r}_{k}": v for r, pair in (("AUTHOR", author), ("COMMITTER", committer))
                   for k, v in zip(("NAME", "EMAIL"), pair)}
            p = publish.run_git("commit-tree", self.tree(), "-p", first, "-m", "x", env={**who, "TZ": "UTC"})
            self.assertEqual(p.returncode, 0, p.stderr)
            with mock.patch.object(publish, "check_commit", return_value=subprocess.CompletedProcess([], 0, "", "")):
                self.not_landed(p.stdout.strip(), "was not made by scripts/publish.py")
            who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in zip(("NAME", "EMAIL"), ours)}
            top = publish.run_git("commit-tree", self.tree(), "-p", p.stdout.strip(), "-m", "x",
                                  env={**who, "TZ": "UTC"}).stdout.strip()
            with mock.patch.object(publish, "check_commit", return_value=subprocess.CompletedProcess([], 0, "", "")):
                self.not_landed(top, "was not made by scripts/publish.py")  # one of ours on top does not hide it

    def test_a_fix_is_merged_with_the_report_on_the_fix(self):
        self.assertEqual(self.item()[0], 0)
        self.commit("wip fix", "a line\none\nthree\n")
        self.read(added=1)
        self.assertEqual(self.item("--fix")[0], 0)
        head = self.public()
        code, out, _ = self.land(head)
        self.assertEqual((code, self.public("main")), (0, head), out)

    def test_gh_failing_exits_5(self):
        self.state(pr_fails=True)
        code, out = self.run_("land", "7")
        self.assertEqual((code, self.public("main")), (5, self.root))
        self.assertIn("gh pr view failed", out)


class SettingsTest(Base):
    """git with the token follows no setting of the user's that could lead the token elsewhere. `leak` is the file that a
    made-up bad program or trace writes to, and a listener on this machine stands for a bad proxy."""

    def setUp(self):
        super().setUp()
        with contextlib.redirect_stdout(io.StringIO()):
            self.door = publish.Door(OWNER, f"{OWNER}/x")
        self.leak, self.settings = self.tmp / "leak", self.tmp / "home" / ".gitconfig"
        self.settings.parent.mkdir(exist_ok=True)
        self.evil = f'#!/bin/sh\necho "$GH_TOKEN" >> "{self.leak}"\nexit 1\n'
        # The user's own file counts, as on a real machine, and no address but this machine's can be reached.
        del os.environ["GIT_CONFIG_GLOBAL"]
        os.environ.update(NO_PROXY="", no_proxy="", https_proxy=f"http://127.0.0.1:{self.listener([])}")

    def listener(self, got):
        """The port of a server on this machine that notes in `got` who comes, and hangs up."""
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)

        def serve():
            while True:
                try:
                    client, _ = server.accept()
                except OSError:
                    return
                with client, contextlib.suppress(OSError):
                    client.settimeout(5)
                    got.append(client.recv(100))
        threading.Thread(target=serve, daemon=True).start()
        return server.getsockname()[1]

    def user(self, *pairs, file=None):
        for key, value in pairs:
            self.git("config", "--file", str(file or self.settings), key, value)

    def push(self):
        return self.door.git("push", URL, "HEAD:refs/heads/made-up")

    def test_a_proxy_of_the_user_gets_no_connection(self):
        (self.tmp / "bin" / "git").unlink()  # the stand-in would turn the address into a folder
        (self.tmp / "bin" / "git").symlink_to(os.environ["REAL_GIT"])
        got = []
        proxy = (("http.proxy", f"http://127.0.0.1:{self.listener(got)}"), ("http.sslVerify", "false"),
                 ("http.sslCAInfo", str(self.tmp / "ca")))
        (self.tmp / "ca").touch()
        self.user(*proxy, file=self.tmp / "more")
        for how in ("itself", "include"):
            self.settings.unlink(missing_ok=True)
            self.user(*(proxy if how == "itself" else [("include.path", str(self.tmp / "more"))]))
            with self.subTest(how=how):
                self.assertTrue(self.door.git("ls-remote", URL).returncode)
                self.assertEqual(got, [])
        self.settings.unlink()
        with mock.patch.dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.proxy",
                             GIT_CONFIG_VALUE_0=proxy[0][1]):
            self.assertTrue(self.door.git("ls-remote", URL).returncode)
        self.assertEqual(got, [])
        self.git("config", "include.path", str(self.tmp / "more"))
        with self.assertRaisesRegex(publish.Stop, "hold (include.path|http.proxy)"):
            self.door.git("ls-remote", URL)
        self.assertEqual(got, [])

    def test_a_program_that_the_user_names_for_the_address_does_not_run(self):
        program(self.tmp / "bin" / "git-remote-evil", self.evil)
        self.user((f"remote.{URL}.vcs", "evil"))
        self.assertEqual(self.push().returncode, 0)
        self.assertFalse(self.leak.exists())

    def test_only_the_hooks_of_the_project_run_and_without_the_settings_of_the_user(self):
        seen = self.tmp / "seen"
        self.hook(f'#!/bin/sh\nls -A "$GH_CONFIG_DIR" > "{seen}"\n'
                  f'env | cut -d= -f1 | grep "^G[IH][TH_]\\|^SSL" >> "{seen}"\n'
                  f'git config core.hooksPath >> "{seen}"\n')
        program(self.tmp / "hooks" / "pre-push", self.evil)
        program(self.repo / ".git" / "hooks" / "pre-push", self.evil)
        self.user(("core.hooksPath", str(self.tmp / "hooks")))
        own = self.tmp / "gh"
        own.mkdir()
        (own / "config.yml").write_text("http_unix_socket: /made/up\n", encoding="utf-8")
        with mock.patch.dict(os.environ, GH_CONFIG_DIR=str(own), GH_HOST="example.com", SSL_CERT_FILE="/made/up",
                             SSL_CERT_DIR="/made/up", SSLKEYLOGFILE=str(self.leak), GIT_SSL_NO_VERIFY="1",
                             GIT_TRACE=str(self.leak), GIT_SSH_COMMAND="made-up", GIT_PROXY_COMMAND="made-up"):
            before = dict(os.environ)
            p = self.push()
            self.assertEqual(dict(os.environ), before)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(self.leak.exists())
        lines = seen.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[-1], str(self.repo / ".githooks"))
        for name in ("config.yml", "GH_HOST", "SSL_CERT_FILE", "SSL_CERT_DIR", "SSLKEYLOGFILE", "GIT_SSL_NO_VERIFY",
                     "GIT_TRACE", "GIT_SSH_COMMAND", "GIT_PROXY_COMMAND"):
            self.assertNotIn(name, lines)
        self.assertIn("GH_TOKEN", lines)

    def test_a_trace_of_the_user_does_not_hold_the_token(self):
        self.user(("trace2.eventTarget", str(self.leak)), ("trace2.envVars", "GH_TOKEN"))
        self.assertEqual(self.door.git("rev-parse", "HEAD").returncode, 0)
        self.assertNotIn(TOKEN, self.leak.read_text(encoding="utf-8") if self.leak.exists() else "")

    def test_a_checkout_that_the_user_calls_safe_stays_so(self):
        git = self.tmp / "bin" / "git"
        git.write_text(git.read_text(encoding="utf-8").replace("\n", "\nexport GIT_TEST_ASSUME_DIFFERENT_OWNER=1\n", 1),
                       encoding="utf-8")  # git's own switch: as if another user owned the checkout
        self.assertIn("dubious ownership", publish.run_git("rev-parse", "HEAD").stderr)
        self.user(("safe.directory", str(self.repo)))
        p = self.door.git("rev-parse", "HEAD")
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_address_is_checked_with_what_the_push_uses(self):
        self.user((f"url.{self.tmp}.pushInsteadOf", URL))  # the push does not follow it, so it is no reason to stop
        self.assertEqual(publish.push_address(f"{OWNER}/x")[0], URL)
        self.git("config", "http.proxy", "made-up-value")
        with self.assertRaisesRegex(publish.Stop, "http.proxy"):
            publish.push_address(f"{OWNER}/x")

    def test_what_the_checkout_itself_may_set(self):
        self.git("config", "extensions.worktreeConfig", "true")
        for key, value in (("branch.a/b.c.vscode-merge-base", "x"), ("user.name", "x"), ("user.email", "x"),
                           ("core.hooksPath", ".githooks"), ("core.hooksPath", str(self.repo / ".githooks")),
                           ("remote.private.url", "x"), ("remote.private.pushurl", "x"), ("remote.private.fetch", "x")):
            for where in ("--local", "--worktree"):
                self.git("config", where, key, value)
        self.assertEqual(self.door.git("rev-parse", "HEAD").returncode, 0)

    def test_any_other_setting_of_the_checkout_stops_it_by_name(self):
        self.git("config", "extensions.worktreeConfig", "true")
        self.log.write_text("", encoding="utf-8")
        for key in ("core.hooksPath", "core.sshCommand", "core.fsmonitor", "core.askPass", "core.gitProxy", "core.madeUp",
                    "http.proxy", "http.https://github.com/.sslVerify", "include.path", "includeIf.gitdir:/x.path",
                    "credential.helper", "credential.https://github.com.helper", "filter.x.clean", "url.x.insteadOf",
                    "trace2.eventTarget", "remote.origin.vcs", f"remote.{URL}.vcs", "remote.origin.proxy",
                    "remote.origin.receivepack", "remote.origin.uploadpack", "gc.recentObjectsHook", "push.gpgSign",
                    "protocol.ext.allow", "alias.push"):
            for where in ("--local", "--worktree"):
                with self.subTest(key=key, where=where):
                    self.git("config", where, key, "made-up-value")
                    with self.assertRaises(publish.Stop) as stop:
                        self.door.git("rev-parse", "HEAD")
                    self.git("config", where, "--unset", key)
                    first, rest = key.split(".", 1)  # git shows the last part in small letters
                    middle, dot, last = rest.rpartition(".")
                    self.assertIn(f"{first.lower()}.{middle}{dot}{last.lower()}", str(stop.exception))
                    self.assertNotIn("made-up-value", str(stop.exception))
        self.assertNotIn(TOKEN, self.log.read_text(encoding="utf-8"))

    def foreign(self):
        """Addresses that are not GitHub's: a folder whose hook runs with what git has, a helper, and ssh."""
        self.git("init", "-q", "--bare", str(self.tmp / "foreign.git"))
        program(self.tmp / "foreign.git" / "hooks" / "pre-receive", self.evil)
        program(self.tmp / "bin" / "git-remote-evil", self.evil)
        program(self.tmp / "bin" / "ssh", self.evil)
        return str(self.tmp / "foreign.git"), "evil::x", "ssh://made-up.example/x"

    def test_a_foreign_origin_that_the_user_s_settings_hide_gets_nothing(self):
        for address in self.foreign():
            self.settings.unlink(missing_ok=True)
            self.git("remote", "set-url", "origin", address)
            self.user((f"url.{URL}.insteadOf", address))
            self.assertEqual(self.git("remote", "get-url", "origin"), URL)  # what a plain git says
            with self.subTest(address=address):
                self.refused(2, "origin is not a repository of the login")
                self.main = publish.main
                self.assertEqual(self.run_("land", "7")[0], 2)
                self.assertFalse(self.asked())
                self.assertFalse(self.leak.exists())

    def test_git_talks_to_no_other_address_with_the_token(self):
        for address in (*self.foreign(), "origin", URL.replace("https", "http"), URL.replace(OWNER, "someone")):
            for call in (("ls-remote", address), ("fetch", "--no-tags", address, "main"),
                         ("push", "--no-follow-tags", address, "HEAD:refs/heads/made-up"), ("fetch",)):
                with self.subTest(call=call), self.assertRaisesRegex(publish.Stop, "only for https://github.com/"):
                    self.door.git(*call)
        self.assertFalse(self.leak.exists())

    def test_a_submodule_gets_nothing(self):
        with publish.own_git():  # git's default for a push today; for a fetch it is not, as the rest shows
            self.assertEqual(publish.run_git("config", "push.recurseSubmodules").stdout, "no\n")
        sub, bad = self.repo / "sub", program(self.tmp / "upload-pack", self.evil)
        self.git("init", "-q", "-b", "main", str(sub))
        self.git("commit", "-q", "--allow-empty", "-m", "one", cwd=sub)
        self.git("remote", "add", "origin", str(self.tmp / "public.git"), cwd=sub)
        self.git("config", "remote.origin.uploadpack", str(bad), cwd=sub)
        for more in ("", "\tfetchRecurseSubmodules = true\n"):  # by itself git goes in when a new commit changes it
            (self.repo / ".gitmodules").write_text(f'[submodule "sub"]\n\tpath = sub\n\turl = ./made-up\n{more}',
                                                  encoding="utf-8")
            self.git("add", ".gitmodules", "sub")
            self.git("commit", "-q", "-m", "a submodule")
            head = self.git("rev-parse", "HEAD")
            tree = self.git("ls-tree", "HEAD").replace(self.git("rev-parse", "HEAD", cwd=sub), "1" * 40)
            p = subprocess.run(["git", "mktree", "--missing"], cwd=self.tmp / "public.git", input=tree + "\n",
                               capture_output=True, text=True)
            self.git("push", "-q", "-f", "origin", f"{head}:refs/heads/new")
            new = self.git("commit-tree", p.stdout.strip(), "-p", head, "-m", "new", cwd=self.tmp / "public.git")
            self.git("update-ref", "refs/heads/new", new, cwd=self.tmp / "public.git")
            with self.subTest(more=more):
                p = self.door.git("fetch", "--no-tags", URL, "+refs/heads/new:refs/remotes/origin/new")
                self.assertEqual(self.git("rev-parse", "refs/remotes/origin/new"), new, p.stderr)
                self.assertFalse(self.leak.exists())
            self.leak.unlink(missing_ok=True)

    def test_a_login_in_the_name_of_a_setting_is_not_shown(self):
        self.git("config", "url.https://made-up:secret@example.com/.insteadOf", "x")
        with self.assertRaises(publish.Stop) as stop:
            self.door.git("rev-parse", "HEAD")
        self.assertNotIn("secret", str(stop.exception))


class CommentTest(Base):
    def test_a_comment_is_posted_after_its_check(self):
        code, out = self.run_("comment", "7", self.body)
        self.assertEqual((code, out), (0, "https://example.com/pull/7\n"))
        self.assertTrue(self.lines[-1].startswith("gh pr comment 7 --body-file "))
        self.assertTrue(self.lines[-1].endswith(f"[{TOKEN}] {OWNER}/x"))
        self.assertEqual(Path(f"{self.log}.body").read_bytes(), self.body.read_bytes())
        self.body.write_text(NOTE + "\n", encoding="utf-8")
        code, out = self.run_("comment", "7", self.body)
        self.assertEqual((code, [line for line in self.lines if not line.startswith("git config --list ")]), (1, []))
        self.assertIn("body:1", out)


if __name__ == "__main__":
    unittest.main()
