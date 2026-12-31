"""scripts/ship.py: the maintainer's one command for a finished branch (ENV-7), in the made-up world of test_publish.py:
nothing here reaches GitHub, and every login, token and value is made up."""
import contextlib
import io
import json
import os
import pty
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import publish  # noqa: E402
import ship  # noqa: E402
from tests.test_publish import MAIL, MESSAGE, OWNER, TOKEN, URL, Base  # noqa: E402

BRANCH = "env-9-thing"


class ShipTest(Base):
    main = staticmethod(ship.main)

    def setUp(self):
        super().setUp()
        self.message = self.message.rename(self.work / "publish" / f"{BRANCH}.msg")
        self.body = self.body.rename(self.work / "publish" / f"{BRANCH}.body")
        self.ci, self.states = "SUCCESS", []  # states: what the next views show, before the true state
        self.answer, self.seen = BRANCH, None  # what is typed (an exception: raised), what stood there at the question
        real = publish.github.run_gh

        def run_gh(folder, args, input=None, env=None):
            """GitHub's side of a pull request: number 7, of the branch as it is public now."""
            if args[:2] != ("pr", "view"):
                out = real(folder, args, input, env)
                if args[:2] == ("pr", "create"):
                    self.state(open=["7"])
                return out
            self.assertEqual((args[2], env), ("7", {"GH_TOKEN": TOKEN, "GH_REPO": f"{OWNER}/x"}))
            head = self.public()
            self.git("update-ref", "refs/pull/7/head", head, cwd=self.tmp / "public.git")
            state = self.states.pop(0) if self.states else "MERGED" if self.public("main") == head else "OPEN"
            return json.dumps({"headRefName": BRANCH, "state": state,
                               "isDraft": False, "mergeable": "MERGEABLE", "headRefOid": head, "baseRefName": "main",
                               "statusCheckRollup": [{"name": "a", "status": "COMPLETED", "conclusion": self.ci}]})

        def typed(prompt):
            self.assertEqual(prompt, "Type the branch name to ship it: ")
            self.seen = sys.stdout.getvalue()
            self.at_question()
            if isinstance(self.answer, type):
                raise self.answer
            return self.answer
        self.at_question = lambda: None  # what happens meanwhile
        self.terminal = mock.Mock(return_value=True)
        for patch in (mock.patch.object(publish.github, "run_gh", run_gh), mock.patch("builtins.input", typed),
                      mock.patch.object(ship, "terminal", self.terminal),
                      mock.patch.object(publish, "sleep", side_effect=AssertionError("no test waits"))):
            patch.start()
            self.addCleanup(patch.stop)

    def ship(self, *more):
        self.seen = None
        return self.run_(BRANCH, *more)

    def calls(self, *starts):
        return [line for line in self.lines if line.startswith(starts)]

    def pushes(self):
        return [line for line in self.lines if " push " in line]

    def unsent(self, code, says, *more, question=False):
        """The run stops with `code` before the keychain, and nothing changes in public."""
        before = self.public(), self.public("main")
        got, out = self.ship(*more)
        self.assertEqual((got, self.asked(), self.seen is not None), (code, False, question), out)
        self.assertEqual(((self.public(), self.public("main")), self.calls("gh pr"), self.pushes()), (before, [], []))
        self.assertIn(says, out)
        return out

    def test_the_right_answer_ships_one_commit(self):
        code, out = self.ship()
        self.assertEqual(code, 0, out)
        commit = self.public()
        self.assertEqual(self.public("main"), commit)
        self.assertEqual(self.git("log", "--format=%P|%an|%ae|%cn|%ce|%B", "-1", commit),
                         f"{self.root}|{OWNER}|{MAIL}|{OWNER}|{MAIL}|{MESSAGE.strip()}")
        self.assertEqual((len(self.calls("security")), len(self.calls("gh pr create"))), (1, 1))
        self.assertTrue(out.endswith(f"\nshipped: {BRANCH} is on main at {commit[:8]} (pull request 7)\n"), out)
        fetches = [line for line in self.lines if " fetch " in line]
        self.assertEqual(fetches[-1], f"git fetch --no-tags --refmap= {URL} "  # the last look needs no token
                                      "+refs/heads/main:refs/remotes/origin/main []")
        self.assertEqual(len(fetches), 4)  # before the question, before the push, for the merge, and that look

    def test_merged_elsewhere_is_not_shipped(self):
        self.states = ["MERGED"]  # squashed on the web page, say
        code, out = self.ship()
        self.assertEqual((code, self.public("main")), (9, self.root), out)
        self.assertIn("pull request 7 is merged, but main does not hold", out)
        self.assertNotIn("shipped:", out)

    def test_the_second_look_after_exit_9(self):
        self.states = ["OPEN"] * 8  # three views before the push, five after it
        with mock.patch.object(publish.land, "MERGED_WAIT", 0):
            code, out = self.ship()
        self.assertEqual((code, self.public("main")), (9, self.public()), out)
        self.assertIn("scripts/publish.py land 7\n", out)
        self.assertNotIn("shipped:", out)
        self.main, self.states = publish.main, ["OPEN"] * 2
        code, out = self.run_("land", "7")
        self.assertEqual((code, self.pushes()), (0, []), out)
        self.assertTrue(out.endswith("#7 merged\n"), out)

    def test_any_other_answer_sends_nothing(self):
        for answer in ("", "yes", "main", BRANCH.upper(), EOFError, KeyboardInterrupt):
            self.answer = answer
            self.assertTrue(self.unsent(4, "nothing sent", question=True).endswith("nothing sent\n"))

    def test_only_at_a_terminal(self):
        self.terminal.return_value = False
        self.message.unlink()  # it is not even looked for
        self.unsent(2, "terminal")
        self.assertEqual(self.lines, [])

    def test_a_check_that_fails_comes_before_the_question(self):
        self.body.write_text("by listedword\n", encoding="utf-8")
        self.unsent(1, "body:1: listed string [L1]")
        self.body.write_text("text\n", encoding="utf-8")
        self.read(tree="0" * 40)
        self.unsent(1, "no report on all 2 added lines")
        self.commit("wip", "a line\none\nlistedword\n")
        self.read()
        self.unsent(1, "the personal check of the commit did not pass")

    def test_the_view_comes_before_the_question(self):
        self.commit("wip", "one\ntwo\n")  # one line less, two more
        self.read()
        self.body.write_bytes(b"A clean text.\r\nhidden\x1b[2K end")
        self.assertEqual(self.ship()[0], 0)
        for text in (f"{OWNER}/x", BRANCH, self.public()[:8], f"main ({self.root[:8]})", "ENV-9: a made-up thing",
                     "1 file, 2 lines added, 1 removed", "file.txt | 3 ++-", "  A clean text.\n  hidden\\x1b[2K end\n",
                     "report (2 added lines)", "game data", "personal", "move main"):
            self.assertIn(text, self.seen)
        self.assertNotIn("pushed", self.seen)

    def test_the_view_holds_the_whole_message(self):
        self.message.write_text("ENV-9: x\n\nfirst\n\nhid\x1b[2Kden \u202e end\n", encoding="utf-8")
        for more, text, added in (([], "a line\none\ntwo\nthree\n", 3), (["--fix"], "a line\nfour\n", 1)):
            self.commit("wip", text)
            self.read(added=added)
            code, out = self.ship("--no-merge", *more)
            self.assertEqual(code, 0, out)
            self.assertIn("  ENV-9: x\n  \n  first\n  \n  hid\\x1b[2Kden \\u202e end\n", self.seen)
            self.assertIn(f"{OWNER} <{MAIL}>", self.seen)
            self.assertNotIn("\x1b", self.seen)

    def test_the_view_names_every_kind_of_change(self):
        deep = "/".join(["a-long-folder-name"] * 12)
        (self.repo / deep).mkdir(parents=True)
        (self.repo / deep / "new\u202e.txt").write_text("a line\n", encoding="utf-8")
        (self.repo / "link").symlink_to("file.txt")
        (self.repo / "file.txt").chmod(0o755)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "wip")
        self.read(added=4)
        self.answer = "no"
        self.unsent(4, "nothing sent", question=True)
        for text in (f'create mode 100644 "{deep}/new\\342\\200\\256.txt"', "create mode 120000 link",
                     "mode change 100644 => 100755 file.txt", f' "{deep}/new\\342\\200\\256.txt" | 1 +'):
            self.assertIn(text, self.seen)
        self.assertNotIn("\u202e", self.seen)

    def test_main_that_moves_at_the_question(self):
        self.at_question = self.move_main
        code, out = self.ship()
        self.assertEqual((code, self.public(), self.pushes(), self.calls("gh pr")), (8, "", [], []), out)
        self.assertIn("main has moved", out)

    def test_main_that_moves_at_the_question_of_a_repeat(self):
        self.state(create_fails=True)
        self.assertEqual(self.ship()[0], 5)
        self.state()
        self.at_question = self.move_main
        code, out = self.ship()
        self.assertEqual((code, self.pushes(), self.calls("gh pr create")), (8, [], []), out)

    def test_what_is_said_after_no_merge(self):
        for code, says, never in ((1, "--fix", "same command"), (6, "same command again", "--fix"),
                                  (2, "is published", "same command"), (3, "is published", "same command"),
                                  (7, "is published", "same command"), (8, "is published", "same command"),
                                  (5, "NOT KNOWN whether main moved", "same command")):
            with mock.patch.object(publish.land, "land", return_value=code):
                got, out = self.ship()
            last = out.splitlines()[-1]
            self.assertEqual(got, code)
            self.assertIn(says, last)
            self.assertNotIn(never, last)
            if code != 1:
                self.assertNotIn("--fix", last)
            # a push whose answer was lost may have moved main: only then is "not merged" not known, and a look tells
            self.assertEqual(("not merged" in last, "publish.py land 7" in last), (code != 5, code == 5), last)

    def test_a_failed_look_at_the_pull_request_says_what_is_not_known(self):
        real = publish.github.run_gh
        for good in (0, 1):  # the views that work before one fails: the wait for CI, and the view the merge acts on
            views = []

            def run_gh(folder, args, input=None, env=None):
                if args[:2] == ("pr", "view"):
                    views.append(args)
                    if len(views) > good:
                        raise publish.github.GhFailed(5, "gh pr view failed: HTTP 502")
                return real(folder, args, input, env)
            with mock.patch.object(publish.github, "run_gh", run_gh):
                code, out = self.ship()
            self.assertEqual((code, self.public("main")), (5, self.root), out)
            self.assertIn("gh pr view failed: HTTP 502\n", out)
            self.assertEqual(out.splitlines()[-1], f"NOT KNOWN whether main moved: {BRANCH} is published. To look: "
                                                   ".venv/bin/python scripts/publish.py land 7")

    def test_a_push_to_main_whose_answer_was_lost(self):
        real = publish.run_git

        def run_git(*args, **kw):
            p = real(*args, **kw)
            if "push" in args and args[-1].endswith(":refs/heads/main"):
                self.assertEqual(p.returncode, 0, p.stderr)  # it arrived
                return subprocess.CompletedProcess(p.args, 128, "", "fatal: the remote end hung up unexpectedly\n")
            return p
        with mock.patch.object(publish, "run_git", run_git):
            code, out = self.ship()
        self.assertEqual((code, self.public("main")), (5, self.public()), out)
        self.assertEqual(out.splitlines()[-1], f"NOT KNOWN whether main moved: {BRANCH} is published. To look: "
                                               ".venv/bin/python scripts/publish.py land 7")
        self.assertNotIn("pushed nothing to main", out)

    def test_merged_elsewhere_and_no_look_at_main(self):
        self.states = ["MERGED"]
        real, failed = publish.fetch_main, subprocess.CompletedProcess([], 128, "", "fatal: made up\n")
        with mock.patch.object(publish, "fetch_main", side_effect=[real(f"{OWNER}/x"), real(f"{OWNER}/x"), failed]):
            code, out = self.ship()
        self.assertEqual(code, 5, out)
        for text in ("pull request 7 is merged", "NOT KNOWN", "fatal: made up"):
            self.assertIn(text, out)

    def test_ctrl_c_after_the_answer(self):
        for name in ("Door", "send", "merge"):
            with mock.patch.object(publish, name, side_effect=KeyboardInterrupt):
                code, out = self.ship()
            self.assertEqual(code, 130, out)
            self.assertNotIn("Traceback", out)
            last = out.splitlines()[-1]
            self.assertIn("stopped", last)
            # in the merge main may have moved already, and the same command would then ask for a rebase
            says, never = ("publish.py land 7", "same command") if name == "merge" else ("same command", "publish.py land")
            self.assertIn(says, last)
            self.assertNotIn(never, last)
            self.assertIn(f"{BRANCH} is published" if name == "merge" else f"{BRANCH} may be published", last)

    def test_ctrl_c_at_the_passphrase_on_linux(self):
        with mock.patch.object(publish, "PLATFORM", "linux"), \
                mock.patch.object(publish.vault, "token", side_effect=KeyboardInterrupt):
            self.assertTrue(self.unsent(130, "stopped: nothing sent", question=True).endswith("\nstopped: nothing sent\n"))

    def test_a_false_main_in_the_settings_of_the_user(self):
        self.insteadof(self.false_main())
        self.unsent(8, "rebase needed: main has moved")

    def test_a_main_that_turns_false_at_the_question(self):
        def turn():
            false = self.tmp / "false.git"
            self.git("init", "-q", "--bare", "-b", "main", str(false))
            unread = self.git("commit-tree", "main^{tree}", "-p", "main", "-m", "unread")
            self.git("push", "-q", str(false), f"{unread}:refs/heads/main")
            self.git("update-ref", "refs/remotes/origin/main", unread)
            self.insteadof(false)
        self.at_question = turn
        code, out = self.ship()
        self.assertEqual((code, self.public("main")), (0, self.public()), out)
        self.assertEqual(self.git("rev-parse", self.public("main") + "^"), self.root)  # on the main that was checked

    def test_ctrl_c_before_the_answer(self):
        for where, name in ((publish, "ready"), (ship, "view")):
            with mock.patch.object(where, name, side_effect=KeyboardInterrupt):
                out = self.unsent(130, "stopped: nothing sent")
            self.assertNotIn("Traceback", out)

    def test_no_merge_and_then_the_rest(self):
        code, out = self.ship("--no-merge")
        self.assertEqual((code, self.public("main")), (0, self.root), out)
        first = self.public()
        self.assertTrue(first)
        self.assertEqual(len(self.calls("gh pr create")), 1)
        self.assertIn("stop after the pull request", self.seen)
        code, out = self.ship()
        self.assertEqual((code, self.public(), self.public("main")), (0, first, first), out)
        self.assertEqual(self.calls("gh pr create"), [])
        self.assertEqual([line for line in self.pushes() if f"refs/heads/{BRANCH}" in line], [])

    def test_a_failed_check_and_then_its_fix(self):
        self.ci = "FAILURE"
        code, out = self.ship()
        first = self.public()
        self.assertEqual((code, self.public("main")), (1, self.root), out)
        self.assertTrue(first)
        self.commit("wip fix", "a line\none\nthree\n")
        self.read(added=1)
        self.message.write_text("ENV-9: a fix\n", encoding="utf-8")
        code, out = self.ship("--fix")  # it fails again: the same command goes on from there
        fixed = self.public()
        self.assertEqual((code, self.public("main")), (1, self.root), out)
        self.assertIn(f"the published branch ({first[:8]})", self.seen)
        self.assertNotIn("A clean text.", self.seen)
        self.ci = "SUCCESS"
        code, out = self.ship("--fix")
        self.assertEqual((code, self.public("main"), self.public()), (0, fixed, fixed), out)
        self.assertEqual(self.git("rev-list", fixed).split(), [fixed, first, self.root])
        self.assertEqual(self.calls("gh pr create"), [])

    def test_a_fix_without_a_change(self):
        self.assertEqual(self.ship("--no-merge")[0], 0)
        self.unsent(2, "changes nothing", "--fix")

    def test_a_fix_waits_until_github_shows_it(self):
        self.assertEqual(self.ship("--no-merge")[0], 0)
        self.commit("wip fix", "a line\none\nthree\n")
        self.read(added=1)
        self.state(open=[])  # not shown yet
        with mock.patch.object(publish, "sleep", side_effect=lambda s: self.state(open=["7"])) as sleep:
            code, out = self.ship("--fix")
        self.assertEqual((code, sleep.call_count, self.public("main")), (0, 1, self.public()), out)

    def test_a_fix_whose_pull_request_is_gone(self):
        self.assertEqual(self.ship("--no-merge")[0], 0)
        self.commit("wip fix", "a line\none\nthree\n")
        self.read(added=1)
        self.state(open=[])
        with mock.patch.object(publish, "sleep"):
            code, out = self.ship("--fix")
        self.assertEqual((code, self.public("main")), (5, self.root))
        self.assertIn("no open pull request", out)

    def test_the_texts_come_from_the_work_folder_or_the_flags(self):
        other = {}
        for name, text in (("message", "ENV-9: another title\n"), ("body", "Another body.\n")):
            other[name] = self.tmp / f"other.{name}"
            other[name].write_text(text, encoding="utf-8")
        self.answer = "no"
        self.unsent(4, "Another body.", "--message", other["message"], "--body-file", other["body"], question=True)
        self.assertIn("ENV-9: another title", self.seen)
        self.assertNotIn("A clean text.", self.seen)
        for file in (self.body, self.message):
            file.unlink()
            self.unsent(2, f"publish/{file.name}")

    def test_a_token_of_another_identity(self):
        for state in ({"token_of": "someone"}, {"id": 8}):
            self.state(**state)
            code, out = self.ship()
            self.assertEqual((code, self.public(), self.pushes()), (5, "", []), out)

    def test_the_merge_waits_as_long_as_asked(self):
        with mock.patch.object(publish.land, "land", return_value=6) as land:
            self.assertEqual(self.ship("--timeout", "77")[0], 6)
        self.assertEqual(land.call_args.kwargs["timeout"], 77)


class TerminalTest(unittest.TestCase):
    """What every test above replaces."""

    def setUp(self):
        self.keyboard, slave = pty.openpty()
        self.addCleanup(os.close, self.keyboard)
        self.tty = open(slave, "r", encoding="utf-8")
        self.addCleanup(self.tty.close)

    def test_both_ends_must_be_a_terminal(self):
        read, write = os.pipe()
        with open(read, encoding="utf-8") as pipe_in, open(write, "w", encoding="utf-8") as pipe_out, \
                open(os.ttyname(self.tty.fileno()), "w", encoding="utf-8") as screen:
            for stdin, stdout, want in ((self.tty, screen, True), (self.tty, pipe_out, False), (pipe_in, screen, False)):
                with mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", stdout):
                    got = ship.terminal()
                self.assertEqual(got, want)

    def confirmed(self, before, after):
        """The answer to a question when `before` is typed ahead of it and `after` once it is there."""
        os.write(self.keyboard, before)
        real = input

        def late(prompt):
            os.write(self.keyboard, after)
            return real(prompt)
        with mock.patch.object(sys, "stdin", self.tty), mock.patch("builtins.input", late), \
                contextlib.redirect_stdout(io.StringIO()):
            return ship.confirmed(BRANCH)

    def test_what_was_typed_ahead_is_no_answer(self):
        self.assertFalse(self.confirmed(BRANCH.encode() + b"\n", b"\n"))
        self.assertTrue(self.confirmed(b"no\n", BRANCH.encode() + b"\n"))


class PlainTest(unittest.TestCase):
    def test_what_shows_nothing_is_written_out(self):
        for c, want in (("\ufe0f", "\\ufe0f"), ("\U000e0100", "\\U000e0100"), ("\u034f", "\\u034f"),
                        ("\u3164", "\\u3164"), ("\xa0", "\\xa0"), ("\u2028", "\\u2028"), ("\u2800", "\\u2800"),
                        ("\u115f", "\\u115f"), ("\u1160", "\\u1160"), ("\uffa0", "\\uffa0"), ("\r", "\\r"),
                        ("\u202e", "\\u202e"), ("\x1b", "\\x1b"), ("\u20dd", "\\u20dd")):
            self.assertEqual(ship.plain(f"a{c}b"), f"a{want}b")
        self.assertEqual(ship.plain("a b\tc\r\né—\n"), "a b\tc\né—\n")


if __name__ == "__main__":
    unittest.main()
