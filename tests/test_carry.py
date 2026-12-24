"""scripts/carry.py: an archive branch becomes one clean commit (ENV-7). Every repository here is a temporary one."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import carry  # noqa: E402
import pr_open  # noqa: E402

LOGIN, MAIL = "sample-login", "4242+sample-login@users.noreply.github.com"
NOTE = "docs/plans/sample.md"  # a notes path
# Stand-in for both checks: logs its arguments; refuses a staged file or a text that holds the word.
CHECK = """import subprocess, sys
from pathlib import Path
with open(Path(__file__).with_suffix(".log"), "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\\n")
if "--text" in sys.argv:
    data = Path(sys.argv[sys.argv.index("--text") + 1]).read_text()
else:
    data = subprocess.run(["git", "diff", "--cached"], capture_output=True, text=True, check=True).stdout
if "listedword" in data:
    print("text:3: local word [L1]")
    sys.exit(1)
print("local list: 1 entries\\naccount values: 0 lines")
"""


class CarryTest(unittest.TestCase):
    """`archive` holds main and the branches; `wt`, a worktree of it, stands on an orphan root with a cleaned tree."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.config = self.tmp / "gitconfig"
        self.config.write_text("[user]\n\tname = Global Person\n\temail = global@example.com\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=str(self.config), GIT_CONFIG_NOSYSTEM="1", TZ="Asia/Tokyo",
                   GAMELAB_WORK_DIR=str(self.tmp / "work"))
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

        self.scripts = self.tmp / "checks"
        self.scripts.mkdir()
        for name in ("check_no_game_data.py", "check_personal.py"):
            (self.scripts / name).write_text(CHECK)
        for patch in (mock.patch.object(carry, "SCRIPTS", self.scripts),
                      mock.patch.object(pr_open, "CHECK", self.scripts / "check_personal.py")):
            patch.start()
            self.addCleanup(patch.stop)

        self.archive, self.wt = self.tmp / "archive", self.tmp / "wt"
        self.archive.mkdir()
        self.git("init", "-q", "-b", "main", cwd=self.archive)
        self.write(self.archive, {".gitattributes": "log.md merge=union\n", "log.md": "entry 0\n",
                                  "doc.md": "one\nprivate wording\nthree\n", "code.py": "a = 1\n",
                                  NOTE: "note 1\n"})
        self.base = self.save(self.archive, "base")
        # the cleaned tree: one line reworded, one log entry of its own, no notes file, and no parent
        self.git("switch", "-q", "-c", "cleaned", cwd=self.archive)
        self.write(self.archive, {"doc.md": "one\nclean wording\nthree\n", "log.md": "entry 0\nentry clean\n"})
        (self.archive / NOTE).unlink()
        self.save(self.archive, "cleaned")
        self.root = self.git("commit-tree", "cleaned^{tree}", "-m", "root", cwd=self.archive)
        self.git("switch", "-q", "main", cwd=self.archive)
        self.git("worktree", "add", "-q", "--detach", str(self.wt), self.root, cwd=self.archive)
        self.message = self.tmp / "message.txt"
        self.message.write_text("X-1 a change\n\nWhat it does.\n")
        self.gh_calls = []

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.wt, capture_output=True, text=True,
                              check=True).stdout.strip()

    def write(self, where, files):
        for name, content in files.items():
            (where / name).parent.mkdir(parents=True, exist_ok=True)
            (where / name).write_text(content)

    def save(self, where, message):
        self.git("add", "-A", cwd=where)
        self.git("commit", "-q", "-m", message, cwd=where)
        return self.git("rev-parse", "HEAD", cwd=where)

    def branch(self, name, *versions, start="main"):
        """A branch of the archive with one commit per dict of files."""
        self.git("switch", "-q", "-c", name, start, cwd=self.archive)
        for i, files in enumerate(versions):
            self.write(self.archive, files)
            tip = self.save(self.archive, f"{name} {i}")
        self.git("switch", "-q", "main", cwd=self.archive)
        return tip

    def gh(self, *args):
        self.gh_calls.append(args)
        return json.dumps({"login": LOGIN, "id": 4242} if args[:2] == ("api", "user") else [{"number": 77}])

    def carry(self, *argv):
        """(exit code, stdout, stderr)"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err):
            code = carry.main([str(a) for a in argv], gh=self.gh, cwd=self.wt, out=out)
        return code, out.getvalue(), err.getvalue()

    def start(self, name):
        return self.carry("start", name, "--base-ref", "main")

    def commit(self):
        return self.carry("commit", "--message", self.message)

    def assert_nothing_committed(self):
        self.assertEqual(self.git("rev-parse", "HEAD"), self.root)

    def test_no_conflict_becomes_one_commit(self):
        self.branch("feat", {"code.py": "a = 2\n"}, {"new.py": "b = 1\n"})
        self.assertEqual(self.start("feat"), (0, "carry feat: 2 files, 0 conflicts\ndropped: 0 notes paths\n", ""))
        code, out, err = self.commit()
        self.assertEqual((code, err), (0, ""))
        sha, tree = self.git("rev-parse", "HEAD"), self.git("rev-parse", "HEAD^{tree}")
        self.assertEqual(out, f"carried: 1 commit {sha[:7]}, tree {tree[:7]}, 2 commits reachable\n")
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.root)
        self.assertEqual(self.git("show", "HEAD:doc.md"), "one\nclean wording\nthree")
        self.assertEqual(self.git("show", "HEAD:new.py"), "b = 1")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual((self.scripts / "check_no_game_data.log").read_text(), "--staged\n")
        self.assertEqual((self.scripts / "check_personal.log").read_text(),
                         "--staged --require-local --require-notes\n"
                         f"--text {self.message} --require-local --require-notes\n")

    def test_two_branches_stack(self):
        self.branch("one", {"code.py": "a = 2\n"})
        self.branch("two", {"new.py": "b = 1\n"})
        for name, reachable in (("one", 2), ("two", 3)):
            self.assertEqual(self.start(name)[0], 0)
            self.assertIn(f" {reachable} commits reachable", self.commit()[1])

    def test_union_file_keeps_both_sides(self):
        self.branch("feat", {"log.md": "entry 0\nentry feat\n"})
        self.assertEqual(self.start("feat"), (0, "carry feat: 1 files, 0 conflicts\ndropped: 0 notes paths\n", ""))
        self.assertEqual(sorted((self.wt / "log.md").read_text().splitlines()),
                         ["entry 0", "entry clean", "entry feat"])

    def test_conflict_is_left_for_the_worker(self):
        self.branch("feat", {"doc.md": "one\nprivate wording, more\nthree\n", "code.py": "a = 2\n"})
        self.assertEqual(self.start("feat"),
                         (3, "carry feat: 2 files, 1 conflicts\n  doc.md\ndropped: 0 notes paths\n", ""))
        self.assertIn("<" * 7, (self.wt / "doc.md").read_text())
        code, _, err = self.commit()
        self.assertEqual(code, 3)
        self.assertIn("doc.md", err)
        self.git("add", "doc.md")  # added with its markers
        code, _, err = self.commit()
        self.assertEqual(code, 3)
        self.assertIn("doc.md:2: leftover conflict marker", err)
        self.assert_nothing_committed()
        self.write(self.wt, {"doc.md": "one\nclean wording, more\nthree\n"})
        code, _, err = self.commit()  # resolved, but the fixed file is not staged
        self.assertEqual(code, 3)
        self.git("add", "doc.md")
        self.assertEqual(self.commit()[0], 0)
        self.assertEqual(self.git("show", "HEAD:doc.md"), "one\nclean wording, more\nthree")

    def assert_note_is_gone(self):
        self.assertEqual(self.git("ls-files", "--", NOTE), "")
        self.assertFalse((self.wt / NOTE).exists())

    def test_added_notes_file_is_dropped(self):
        added = "docs/plans/added [1].md"  # the brackets are no pattern
        self.branch("feat", {"new.py": "b = 1\n", added: "note\n"})
        self.assertEqual(self.start("feat"), (0, "carry feat: 1 files, 0 conflicts\ndropped: 1 notes paths\n", ""))
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "new.py")
        self.assertFalse((self.wt / added).exists())
        self.assertEqual(self.git("status", "--porcelain"), "A  new.py")
        self.assertEqual(self.commit()[0], 0)
        self.assertEqual(self.git("ls-files", "docs"), "")

    def test_modified_notes_file_the_tree_does_not_have_is_no_conflict(self):
        self.branch("feat", {"code.py": "a = 2\n", NOTE: "note 1\nnote 2\n"})
        self.assertEqual(self.start("feat"), (0, "carry feat: 1 files, 0 conflicts\ndropped: 1 notes paths\n", ""))
        self.assert_note_is_gone()
        self.assertEqual(self.git("status", "--porcelain"), "M  code.py")
        self.assertEqual(self.commit()[0], 0)

    def test_dropped_notes_file_beside_a_real_conflict(self):
        self.branch("feat", {"code.py": "a = 2\n", NOTE: "note 2\n"})
        self.write(self.wt, {"code.py": "a = 3\n"})
        self.save(self.wt, "the public side")
        self.assertEqual(self.start("feat"),
                         (3, "carry feat: 1 files, 1 conflicts\n  code.py\ndropped: 1 notes paths\n", ""))
        self.assert_note_is_gone()
        self.assertIn("<" * 7, (self.wt / "code.py").read_text())

    def test_only_notes_leaves_nothing_to_commit(self):
        self.branch("feat", {NOTE: "note 2\n"})
        self.assertEqual(self.start("feat"), (0, "carry feat: 0 files, 0 conflicts\ndropped: 1 notes paths\n", ""))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.commit()[0], 2)

    def test_start_twice_is_refused(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.branch("other", {"new.py": "b = 1\n"})
        self.start("feat")
        code, out, err = self.start("other")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not clean", err)
        self.assertFalse((self.wt / "new.py").exists())

    def test_untracked_file_is_a_dirty_worktree(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.write(self.wt, {"stray.txt": "x\n"})
        self.assertEqual(self.start("feat")[0], 2)

    def test_unstaged_change_is_refused_at_commit(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        self.write(self.wt, {"code.py": "a = 3\n"})
        code, _, err = self.commit()
        self.assertEqual(code, 2)
        self.assertIn("not staged", err)
        self.assert_nothing_committed()

    def test_branch_already_contained(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        self.commit()
        head = self.git("rev-parse", "HEAD")
        # the same content
        self.assertEqual(self.start("feat"), (0, "carry feat: 0 files, 0 conflicts\ndropped: 0 notes paths\n", ""))
        code, _, err = self.commit()
        self.assertEqual(code, 2)
        self.assertIn("nothing to commit", err)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)

    def test_branch_that_is_an_ancestor_of_head(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.branch("later", {"code.py": "a = 3\n"}, start="feat")
        self.git("checkout", "-q", "--detach", "later")
        self.assertEqual(self.start("feat"), (0, "carry feat: 0 files, 0 conflicts\ndropped: 0 notes paths\n", ""))
        self.assertEqual(self.commit()[0], 2)

    def test_commit_without_start_is_refused(self):
        self.write(self.wt, {"code.py": "a = 9\n"})
        self.git("add", "code.py")
        self.assertEqual(self.commit()[0], 2)
        self.assert_nothing_committed()

    def test_base_ref_not_an_ancestor(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.write(self.archive, {"code.py": "a = 5\n"})
        self.save(self.archive, "main moved on")
        code, out, err = self.start("feat")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(self.base[:7], err)  # where they meet
        code, _, err = self.carry("start", "feat", "--base-ref", self.root)
        self.assertEqual(code, 2)
        self.assertIn("share no commit", err)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_unknown_branch(self):
        self.assertEqual(self.start("nothing-here")[0], 2)

    def test_identity_is_noreply_and_utc_whatever_the_config_says(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        configs = [self.config, self.archive / ".git" / "config"]
        before = [p.read_bytes() for p in configs]
        with mock.patch.dict(os.environ, GIT_AUTHOR_NAME="Env Person", GIT_AUTHOR_DATE="2026-01-01T00:00:00+0900"):
            self.start("feat")
            self.assertEqual(self.commit()[0], 0)
        self.assertEqual(self.git("log", "-1", "--format=%an|%ae|%cn|%ce"), f"{LOGIN}|{MAIL}|{LOGIN}|{MAIL}")
        self.assertEqual(self.git("log", "-1", "--date=format:%z", "--format=%ad %cd"), "+0000 +0000")
        self.assertEqual(self.gh_calls, [("api", "user")])
        self.assertEqual([p.read_bytes() for p in configs], before)
        self.assertEqual(os.environ["TZ"], "Asia/Tokyo")

    def test_gh_failing_commits_nothing(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        for answer in ("{}", "not json"):
            with mock.patch.object(self, "gh", lambda *a, answer=answer: answer):
                self.assertEqual(self.commit()[0], 5)
        self.assert_nothing_committed()

    def test_message_with_a_listed_word(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        self.message.write_text("X-1 a change by listedword\n")
        code, out, _ = self.commit()
        self.assertEqual((code, out), (1, "text:3: local word [L1]\n"))
        self.assert_nothing_committed()
        self.message.write_text("X-1 a change\n")  # the carry is still there to commit
        self.assertEqual(self.commit()[0], 0)

    def test_staged_file_with_a_listed_word(self):
        self.branch("feat", {"code.py": "a = 'listedword'\n"})
        self.start("feat")
        self.assertEqual(self.commit()[0], 1)
        self.assert_nothing_committed()

    def test_no_notes_folder_is_a_refusal(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        real = Path(__file__).resolve().parent.parent / "scripts" / "check_personal.py"
        (self.scripts / "check_personal.py").write_text(real.read_text(encoding="utf-8"), encoding="utf-8")
        words, values = self.tmp / "words", self.tmp / "values"
        words.write_text("listedword\n")
        values.write_text("7654321\n")
        notes = self.tmp / "notes"
        line = "a made-up line of the notes with the figure 17, long enough for the overlap to count"
        with mock.patch.dict(os.environ, GAMELAB_PERSONAL_LIST=str(words), GAMELAB_ACCOUNT_VALUES=str(values),
                             GAMELAB_REPLY_VALUES=str(values), GAMELAB_NOTES_DIR=str(notes)):
            code, out, _ = self.commit()
            self.assertEqual(code, 1)
            self.assertIn("no notes (", out)
            self.assert_nothing_committed()
            self.write(notes, {NOTE: line + "\n"})
            self.write(self.wt, {"code.py": f"# x\n{line}\n"})  # a notes line copied into the staged file
            self.git("add", "code.py")
            code, out, _ = self.commit()
            self.assertEqual(code, 1)
            self.assertIn("code.py:2 [notes line]", out)
            self.assert_nothing_committed()
            self.write(self.wt, {"code.py": "a = 2\n"})
            self.git("add", "code.py")
            self.assertEqual(self.commit()[0], 0)

    def test_missing_check_is_a_refusal(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        for name in ("check_personal.py", "check_no_game_data.py"):
            with self.subTest(name):
                (self.scripts / name).unlink()
                code, _, err = self.commit()
                self.assertEqual(code, 1)
                self.assertIn(f"{name} is missing", err)
        self.assert_nothing_committed()

    def test_empty_or_missing_message(self):
        self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        self.message.write_text("\n")
        self.assertEqual(self.commit()[0], 2)
        self.message.unlink()
        self.assertEqual(self.commit()[0], 2)

    def text(self, body):
        path = self.tmp / "pr.md"
        path.write_text(body)
        return self.carry("text", path)

    def test_text_rules(self):
        sha, short = self.base, self.base[:7]
        for body, want in (
                ("see #12.", "see archive PR 12."),
                ("a title (#12)", "a title (archive PR 12)"),
                ("#12-#14", "archive PR 12-archive PR 14"),
                ("PR #12, GH-13, SPR #14", "archive PR 12, archive PR 13, SPR archive PR 14"),
                (f"fixed in `{short}` today", f"fixed in archive commit `{short}` today"),
                (f"fixed in {sha}", f"fixed in archive commit {sha}"),
                (f"`git show {short}` prints", f"`git show {short}` prints"),
                (f"```\n{short} #3\n```\n{short}", f"```\n{short} archive PR 3\n```\narchive commit {short}"),
                ("engine 00112233445566aa, 1234567 runs", "engine 00112233445566aa, 1234567 runs"),
                ("above\nDepends on: #3\nbelow", "above\nbelow"),
                ("- **Depends on:** #3, #4\nbelow", "below"),
                ("It depends on the map.", "It depends on the map."),
                ("## A heading\n\nNo reference, page.md#12, &#12; and #123456.",
                 "## A heading\n\nNo reference, page.md#12, &#12; and #123456.")):
            with self.subTest(body):
                code, out, err = self.text(body)
                self.assertEqual((code, err), (0, ""))
                first, blank, rest = out.split("\n", 2)
                self.assertEqual(first, "Carried from a private archive; the numbers below were measured there.")
                self.assertEqual((blank, rest), ("", want + "\n"))

    def test_text_the_rule_refuses_is_not_printed(self):
        code, out, err = self.text("see listedword")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("text:3: local word [L1]", err)
        self.assertIn("the personal check found something", err)
        (self.scripts / "check_personal.py").write_text("raise SystemExit(2)\n")
        code, out, err = self.text("fine")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("could not run", err)

    def test_text_says_what_was_not_compared(self):
        (self.scripts / "check_personal.py").write_text(
            "print('local list: 1 entries\\naccount values: 0 lines\\nnotes: not available')\n")
        code, out, err = self.text("fine")
        self.assertEqual((code, out.splitlines()[-1]), (0, "fine"))
        self.assertIn("(no notes)", err)

    def test_text_names_no_pull_request_and_no_tip_of_a_started_carry(self):
        tip = self.branch("feat", {"code.py": "a = 2\n"})
        self.start("feat")
        code, out, _ = self.carry("text", self.message)
        self.assertEqual(code, 0)
        self.assertNotIn(tip[:7], out)
        self.assertNotIn("PR", out.split("\n")[0])
        self.assertEqual(self.gh_calls, [])


if __name__ == "__main__":
    unittest.main()
