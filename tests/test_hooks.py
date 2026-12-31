"""The git hooks and scripts/install_hooks.sh (ENV-7), in temporary repositories with a made-up global identity.

Nothing here reads or writes this checkout's git config, and `gh` is a stand-in: the real one is never called. A string
that a pattern of scripts/check_personal.py matches is written in two pieces, so that this file holds none.
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL_MAIL = "zorb.latt" "@zorbmail.com"
NOREPLY = "1+zorb@users.noreply.github.com"
WORD = "zorblattia"
FILES = (".githooks/pre-commit", ".githooks/pre-merge-commit", ".githooks/prepare-commit-msg", ".githooks/commit-msg",
         ".githooks/pre-push", "scripts/install_hooks.sh", "scripts/check_personal.py", "scripts/check_no_game_data.py", ".analysis-root",
         "scripts/publisher.py", "scripts/github.py", "scripts/notes.py", "gamelab/__init__.py", "gamelab/paths.py",
         "gamelab/no_battle.py", "gamelab/luajit/__init__.py")
A, B = 7 * 11 ** 9, 5 * 13 ** 9  # made-up values, in no file of the repository
GH = """#!/bin/sh
case "$*" in
    "api user --jq .login") echo zorb ;;
    "api user --jq .id") echo 1 ;;
    *) exit 1 ;;
esac
"""


@unittest.skipUnless(os.name == "posix" and shutil.which("git") and shutil.which("python3"), "needs sh, git, python3")
class HooksCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo, self.bin = self.tmp / "repo", self.tmp / "bin"
        self.bin.mkdir()
        for name in FILES:
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.repo / name)
        self.gh(GH)
        (self.tmp / "home").mkdir()
        (self.tmp / "global").write_text(f"[user]\n\tname = Zorb Latt\n\temail = {REAL_MAIL}\n"
                                         "[init]\n\tdefaultBranch = main\n", encoding="utf-8")
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GAMELAB_"))}
        self.env = {**keep, "HOME": str(self.tmp / "home"), "PATH": f"{self.bin}:{os.environ['PATH']}",
                    "GIT_CONFIG_GLOBAL": str(self.tmp / "global"), "GIT_CONFIG_NOSYSTEM": "1", "TZ": "XXX-8",
                    "GAMELAB_PERSONAL_LIST": str(self.tmp / "personal.list"),
                    "GAMELAB_WORK_DIR": str(self.tmp / "work")}
        self.git("init", "-q")
        self.git("add", "-A")

    def gh(self, text):
        (self.bin / "gh").write_text(text, encoding="utf-8")
        (self.bin / "gh").chmod(0o755)

    def run_(self, *argv, check=True, **env):
        p = subprocess.run(argv, cwd=self.repo, env={**self.env, **env}, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=120)
        if check:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def git(self, *args, check=True, **env):
        return self.run_("git", *args, check=check, **env)

    def install(self):
        return self.run_("sh", "scripts/install_hooks.sh").stdout

    def commits(self):
        p = self.git("rev-list", "--all", "--count")
        return int(p.stdout)

    def the_list(self):
        (self.tmp / "personal.list").write_text(WORD + "\n", encoding="utf-8")


class CommitTest(HooksCase):
    def test_the_global_identity_is_refused_before_the_commit_exists(self):
        self.git("config", "core.hooksPath", ".githooks")  # the hooks without the identity
        p = self.git("commit", "-q", "-m", "x", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.commits(), 0)
        said = [s for s in p.stderr.splitlines() if "TZ=UTC" in s]
        self.assertEqual(len(said), 1, p.stderr)
        self.assertIn("sh scripts/install_hooks.sh", said[0])
        self.assertNotIn(REAL_MAIL, p.stdout + p.stderr)

    def test_utc_and_the_noreply_identity_pass_with_no_list(self):
        self.install()
        self.git("commit", "-q", "-m", "x", TZ="UTC")
        self.assertEqual(self.commits(), 1)
        self.assertEqual(self.git("log", "-1", "--format=%an %ae %cn %ce %ad", "--date=format:%z").stdout,
                         f"zorb {NOREPLY} zorb {NOREPLY} +0000\n")

    def test_the_identity_in_the_environment_of_one_command_passes(self):
        self.git("config", "core.hooksPath", ".githooks")
        who = {f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "zorb"), ("EMAIL", NOREPLY))}
        self.git("commit", "-q", "-m", "x", TZ="UTC", **who)
        self.assertEqual(self.commits(), 1)

    def test_another_time_zone_is_refused(self):
        self.install()
        p = self.git("commit", "-q", "-m", "x", check=False)
        self.assertEqual(self.commits(), 0)
        self.assertIn("not in UTC", p.stdout + p.stderr)

    def test_a_listed_word_in_the_message_is_refused(self):
        self.install()
        self.the_list()
        p = self.git("commit", "-q", "-m", f"thanks to {WORD}", TZ="UTC", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.commits(), 0)
        self.assertNotIn(WORD, p.stdout + p.stderr)
        self.git("commit", "-q", "-m", "thanks", TZ="UTC")
        self.assertEqual(self.commits(), 1)

    def test_a_staged_file_is_checked(self):
        self.install()
        (self.repo / "note.md").write_text(f"write to {REAL_MAIL}\n", encoding="utf-8")
        self.git("add", "note.md")
        p = self.git("commit", "-q", "-m", "x", TZ="UTC", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("note.md:1: e-mail address [g3]", p.stdout + p.stderr)
        self.assertEqual(self.commits(), 0)

    def test_the_data_check_still_runs(self):
        self.install()
        (self.repo / "game.apk").write_bytes(b"x")
        self.git("add", "-f", "game.apk")
        p = self.git("commit", "-q", "-m", "x", TZ="UTC", check=False)
        self.assertIn("game.apk", p.stdout + p.stderr)
        self.assertEqual(self.commits(), 0)


class DataMachineTest(HooksCase):
    """The hooks on a machine that holds a game account."""

    def setUp(self):
        super().setUp()
        self.install()
        self.keys = self.tmp / "work" / "keys"
        self.keys.mkdir(parents=True)
        (self.keys / "made-up.uid").write_text("7654321\n", encoding="utf-8")

    def refused(self, cure):
        p = self.git("commit", "-q", "-m", "x", TZ="UTC", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.commits(), 0)
        self.assertIn(cure, p.stderr)
        self.assertNotIn("TZ=UTC", p.stderr)

    def test_a_commit_and_a_push_go_through_when_the_named_cures_were_run(self):
        self.refused("scripts/check_personal.py --seed")
        self.the_list()
        self.refused("tools.accounts seeds")
        (self.keys / "account-values.txt").write_text(f"{A} {B}\n", encoding="utf-8")
        (self.keys / "reply-values.txt").write_text(f"{A}\n", encoding="utf-8")
        self.refused("tools.accounts seeds")
        seeds = self.keys / "account-seeds.txt"
        seeds.write_text("made-up-seed\n", encoding="utf-8")
        self.refused("--seed --seed-from")
        Path(self.env["GAMELAB_PERSONAL_LIST"] + ".seen").write_text(f"1 {seeds.stat().st_mtime_ns}\n", encoding="utf-8")
        self.refused("export GAMELAB_NOTES_DIR=")
        notes = self.tmp / "notes"
        (notes / "docs").mkdir(parents=True)
        (notes / "docs" / "findings.md").write_text(
            "a made-up line of the notes with the figure 17, long enough for the overlap to count\n", encoding="utf-8")
        self.env["GAMELAB_NOTES_DIR"] = str(notes)
        self.git("commit", "-q", "-m", "x", TZ="UTC")
        self.git("init", "-q", "--bare", str(self.tmp / "remote.git"))
        (self.keys / "reply-values.txt").unlink()
        push = ("push", "-q", str(self.tmp / "remote.git"), "HEAD:refs/heads/x")
        self.assertIn("tools.accounts seeds", self.git(*push, check=False).stderr)
        self.assertEqual(self.run_("git", "-C", str(self.tmp / "remote.git"), "for-each-ref").stdout, "")
        (self.keys / "reply-values.txt").write_text(f"{A}\n", encoding="utf-8")
        self.git(*push)

    def test_the_identity_hook_alone_names_the_cure_and_not_the_time_zone(self):
        p = self.run_("sh", ".githooks/prepare-commit-msg", check=False, TZ="UTC")
        self.assertEqual(p.returncode, 3)
        self.assertIn("--seed", p.stderr)
        self.assertNotIn("TZ=UTC", p.stderr)


class OtherCommitsTest(HooksCase):
    """The commands that make a commit without `git commit`, with a real identity in a zone that is not UTC."""

    def setUp(self):
        super().setUp()
        self.install()
        self.good = {"TZ": "UTC"}
        self.bad = {f"GIT_{r}_EMAIL": REAL_MAIL for r in ("AUTHOR", "COMMITTER")}
        self.git("commit", "-q", "-m", "base", **self.good)
        self.git("switch", "-q", "-c", "side")
        self.file("side.md")
        self.git("switch", "-q", "main")
        self.file("main.md")
        self.head = self.rev("HEAD")

    def file(self, name, env=None, *before):
        (self.repo / name).write_text("text\n", encoding="utf-8")
        self.git("add", name)
        self.git(*before, "commit", "-q", "-m", name, **(env or self.good))

    def rev(self, name):
        return self.git("rev-parse", name).stdout.strip()

    def refused(self, *args):
        p = self.git(*args, check=False, **self.bad)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("TZ=UTC", p.stderr)
        self.assertNotIn(REAL_MAIL, p.stdout + p.stderr)

    def refused_at_push(self):
        self.git("init", "-q", "--bare", str(self.tmp / "remote.git"))
        p = self.git("push", "-q", str(self.tmp / "remote.git"), "HEAD:refs/heads/x", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("not a GitHub noreply address", p.stdout + p.stderr)

    def test_a_merge_is_refused(self):
        self.refused("merge", "--no-edit", "side")
        self.assertEqual(self.rev("HEAD"), self.head)

    def test_a_cherry_pick_is_refused(self):
        self.refused("cherry-pick", "side")
        self.assertEqual(self.rev("HEAD"), self.head)

    def test_a_revert_is_refused(self):
        self.refused("revert", "--no-edit", "HEAD")
        self.assertEqual(self.rev("HEAD"), self.head)

    def test_a_rebase_is_refused_at_its_first_commit(self):
        self.refused("rebase", "side")
        self.git("rebase", "--abort")
        self.assertEqual(self.rev("HEAD"), self.head)

    def test_with_the_right_identity_all_four_go_through(self):
        self.git("cherry-pick", "side", **self.good)
        self.git("revert", "--no-edit", "HEAD", **self.good)
        self.git("switch", "-q", "side")
        self.file("more.md")
        self.git("merge", "-q", "--no-edit", "main", **self.good)
        self.git("switch", "-q", "main")
        self.git("reset", "-q", "--hard", self.head)
        self.git("rebase", "-q", "side^", **self.good)
        self.assertEqual(self.run_("python3", "-I", "scripts/check_personal.py", "--commits", "--all").returncode, 0)

    def test_rebase_with_the_apply_backend_is_caught_at_push_only(self):
        self.git("rebase", "-q", "--apply", "side", **self.bad)  # git runs no hook here that can refuse
        self.assertNotEqual(self.rev("HEAD"), self.head)
        self.refused_at_push()

    def test_the_author_a_cherry_pick_copies_is_caught_at_push_only(self):
        self.git("switch", "-q", "side")
        self.file("old.md", {**self.bad, "TZ": "UTC"}, "-c", "core.hooksPath=/dev/null")
        self.git("switch", "-q", "main")
        self.git("cherry-pick", "side", **self.good)
        self.refused_at_push()


class PushTest(HooksCase):
    def setUp(self):
        super().setUp()
        self.git("init", "-q", "--bare", str(self.tmp / "remote.git"))
        self.git("remote", "add", "origin", str(self.tmp / "remote.git"))
        self.install()

    def remote_refs(self):
        return self.run_("git", "-C", str(self.tmp / "remote.git"), "for-each-ref", "--format=%(refname)").stdout.split()

    def test_a_push_with_another_credential_is_refused_by_its_target(self):
        hook = ("sh", ".githooks/pre-push", "origin")  # run as git runs it: git itself would ask GitHub first
        public = "https://github.com/" "made-up-owner/x.git"
        self.gh('#!/bin/sh\ncase "$*" in\n  "api user"*) echo someone ;;\n  *) echo "public made-up-owner" ;;\nesac\n')
        self.assertNotIn("publish.login", self.run_(*hook, public, check=False).stderr)  # nothing is asked here
        (self.tmp / "work" / "keys").mkdir(parents=True)
        (self.tmp / "work" / "keys" / "publish.login").write_text("made-up-owner\n", encoding="utf-8")
        p = self.run_(*hook, public, check=False)
        self.assertEqual((p.returncode, p.stdout), (5, ""))
        self.assertIn("is not the one named in WORK/keys/publish.login: use scripts/publish.py: nothing pushed", p.stderr)
        self.assertNotIn("publish.login", self.run_(*hook, str(self.tmp / "remote.git"), check=False).stderr)

    def test_a_clean_branch_is_pushed(self):
        self.git("commit", "-q", "-m", "x", TZ="UTC")
        self.git("push", "-q", "origin", "HEAD:refs/heads/main")
        self.assertEqual(self.remote_refs(), ["refs/heads/main"])

    def test_a_branch_that_holds_an_archive_commit_is_refused_and_counted(self):
        old = {"GIT_AUTHOR_EMAIL": REAL_MAIL, "GIT_COMMITTER_EMAIL": REAL_MAIL}
        for i in range(2):  # as the archive's: made before the hooks, with the machine's identity
            self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", f"old {i}", **old)
        self.git("commit", "-q", "--allow-empty", "-m", "new", TZ="UTC")
        p = self.git("push", "-q", "origin", "HEAD:refs/heads/main", check=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("identity: 1 of 3 commits noreply and UTC", p.stdout + p.stderr)
        self.assertEqual(self.remote_refs(), [])


class InstallTest(HooksCase):
    def config(self):
        return (self.repo / ".git/config").read_bytes()

    def test_twice_changes_nothing_the_second_time(self):
        self.assertIn("set in this clone from gh", self.install())
        before = self.config()
        self.assertIn("has its own, kept", self.install())
        self.assertEqual(self.config(), before)

    def test_an_identity_of_the_clone_is_never_overwritten(self):
        self.git("config", "user.name", "own")
        self.git("config", "user.email", "2+own@users.noreply.github.com")
        self.install()
        self.assertEqual(self.git("config", "--local", "user.name").stdout, "own\n")
        self.assertEqual(self.git("config", "--local", "user.email").stdout, "2+own@users.noreply.github.com\n")

    def test_a_personal_identity_of_the_clone_is_named_and_kept(self):
        self.git("config", "user.name", "own")
        self.git("config", "user.email", REAL_MAIL)
        before = self.config()
        out = self.install()
        self.assertIn("NOT a GitHub noreply address", out)
        self.assertIn("  git config user.name LOGIN\n  git config user.email ID+LOGIN@users.noreply.github.com\n", out)
        self.assertNotIn(REAL_MAIL, out)
        self.assertIn(b"zorbmail", self.config())
        self.assertEqual(self.config().count(b"[user]"), before.count(b"[user]"))

    def test_only_the_missing_half_is_filled(self):
        self.git("config", "user.name", "own")
        self.install()
        self.assertEqual(self.git("config", "--local", "user.name").stdout, "own\n")
        self.assertEqual(self.git("config", "--local", "user.email").stdout, NOREPLY + "\n")

    def test_without_gh_it_says_how_to_do_it_by_hand(self):
        self.gh("#!/bin/sh\necho no login >&2\nexit 4\n")
        out = self.install()
        self.assertIn("git config user.email ID+LOGIN@users.noreply.github.com", out)
        self.assertNotIn(b"[user]", self.config())
        self.assertEqual(self.git("config", "core.hooksPath").stdout, ".githooks\n")

    def test_the_global_config_is_not_touched(self):
        before = (self.tmp / "global").read_bytes()
        self.install()
        self.assertEqual((self.tmp / "global").read_bytes(), before)


del HooksCase  # a base, not a test


if __name__ == "__main__":
    unittest.main()
