"""scripts/pr_open.py: a pull request's text is checked before gh gets it (ENV-7 R5). gh is a stand-in; the check is
the real scripts/check_personal.py with a made-up list, values file and notes folder."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pr_open  # noqa: E402

NOTE = "A made-up line of the notes with a figure, 17 of 23 of something, long enough to be known again."


class PrOpenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.list, self.values, self.notes = (self.tmp / n for n in ("list", "values", "notes"))
        self.list.write_text("listedword\n", encoding="utf-8")
        self.values.write_text("7654321 412 938\n", encoding="utf-8")
        (self.notes / "docs").mkdir(parents=True)
        (self.notes / "docs" / "findings.md").write_text(NOTE + "\n", encoding="utf-8")
        os.environ.update(GAMELAB_PERSONAL_LIST=str(self.list), GAMELAB_ACCOUNT_VALUES=str(self.values),
                          GAMELAB_NOTES_DIR=str(self.notes),
                          GAMELAB_WORK_DIR=str(self.tmp / "work"))  # tests/conftest.py puts them back
        self.body = self.tmp / "body.md"
        self.posted = []

    def gh(self, *a):
        body = Path(a[a.index("--body-file") + 1]).read_bytes()
        self.posted.append((a[:a.index("--body-file")], body, a[a.index("--body-file") + 2:]))
        return "https://example.com/pull/7\n"

    def run_(self, *argv, body="A clean text.\n", gh=None):
        """(exit code, stdout, stderr)"""
        if body is not None:
            self.body.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(pr_open, "gh", gh or self.gh), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                code = pr_open.main([str(a) for a in argv])
            except SystemExit as e:  # argparse
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def open(self, title="ENV-9 a title", **kw):
        return self.run_("open", "--title", title, "--body-file", self.body, **kw)

    def test_a_clean_text_is_posted_as_it_was_checked(self):
        text = "Line é\r\n\r\nend"
        self.assertEqual(self.open(body=text), (0, "https://example.com/pull/7\n", ""))
        self.run_("open", "--title", "T", "--body-file", self.body, "--draft")
        self.run_("comment", "7", self.body)
        self.run_("edit", "#7", "--body-file", self.body)
        self.assertEqual(self.posted, [
            (("pr", "create", "--title", "ENV-9 a title"), text.encode("utf-8"), ()),
            (("pr", "create", "--title", "T"), b"A clean text.\n", ("--draft",)),
            (("pr", "comment", "7"), b"A clean text.\n", ()), (("pr", "edit", "7"), b"A clean text.\n", ())])

    def test_a_hit_posts_nothing_and_names_the_place_not_the_text(self):
        for text, place in (("fine\nby listedword\n", "body:2: listed string [L1]"),
                            ("fine\n\nit has 7654321 now\n", "body:3: [account value]"),
                            ("from 412 to 938\n", "body:1: [account values]"),
                            (f"fine\n{NOTE}\n", "body:2: [notes line]")):
            place = place.replace(": [", " [")
            for argv in (["open", "--title", "T", "--body-file", self.body], ["comment", "7", self.body],
                         ["edit", "7", "--body-file", self.body]):
                code, out, err = self.run_(*argv, body=text)
                self.assertEqual((code, out, self.posted), (1, "", []), (argv, text))
                self.assertIn(place, err)
                self.assertIn("nothing posted", err)
                for held in ("listedword", "7654321", "412", "938", "made-up line"):
                    self.assertNotIn(held, err)

    def test_the_title_is_checked_too(self):
        stamp = "2026-01-02 " + "03:04"  # a date with a time of day
        for title, hit in (("by listedword", "title:1: listed string [L1]"), (f"run of {stamp}", "[g9]"),
                           ("see docs/" + "findings.md", "[g10]")):
            code, _, err = self.open(title)
            self.assertEqual((code, self.posted), (1, []), hit)
            self.assertIn(hit, err)
            self.assertTrue(err.startswith("title:1: "), hit)
            self.assertNotIn("body", err)
        self.assertEqual(self.open("a hit in both by listedword", body="listedword")[0], 1)

    def test_a_missing_or_unreadable_or_empty_body_exits_2(self):
        self.assertEqual(self.open(body=None)[0], 2)
        for body in ("", " \n\n", b"\xff\xfe\x00"):
            code, _, err = self.open(body=body)
            self.assertEqual(code, 2, body)
            self.assertIn("nothing posted", err)
        self.assertEqual(self.posted, [])

    def test_bad_arguments_exit_2(self):
        self.body.write_text("x\n", encoding="utf-8")
        for argv in (["open", "--title", " ", "--body-file", self.body], 
                     ["open", "--title", "a\nb", "--body-file", self.body],
                     ["open", "--body-file", self.body], ["comment", "x", self.body], ["edit", "7"], []):
            self.assertEqual(self.run_(*argv)[0], 2, argv)
        self.assertEqual(self.posted, [])

    def test_without_the_list_it_posts_and_says_what_was_checked(self):
        del os.environ["GAMELAB_ACCOUNT_VALUES"], os.environ["GAMELAB_NOTES_DIR"]
        os.environ.update(GAMELAB_PERSONAL_LIST=str(self.tmp / "none"), GAMELAB_WORK_DIR=str(self.tmp / "none"),
                          GAMELAB_NOTES_DIR=str(self.tmp / "none"))
        code, _, err = self.open()
        self.assertEqual((code, len(self.posted)), (0, 1))
        self.assertEqual(err, "personal check: generic patterns only (no local list, no account values, no notes)\n")
        os.environ["GAMELAB_PERSONAL_LIST"] = str(self.list)
        self.assertEqual(self.open()[2], "personal check: not everything was compared (no account values, no notes)\n")
        self.assertEqual(self.open("at 2026-01-02 " + "03:04")[0], 1)  # the generic patterns still hold

    def test_a_check_that_cannot_compare_posts_nothing_and_exits_3(self):
        (self.tmp / "work" / "keys").mkdir(parents=True)
        (self.tmp / "work" / "keys" / "made-up.uid").write_text("7654321\n", encoding="utf-8")
        for argv in (["open", "--title", "T", "--body-file", self.body], ["comment", "7", self.body]):
            code, out, err = self.run_(*argv)
            self.assertEqual((code, out, self.posted), (3, "", []))
            self.assertEqual(err.count("tools.accounts seeds"), 1)  # there is no reply values file
            self.assertIn("the check could not compare: nothing posted", err)
        with mock.patch.dict(os.environ, GAMELAB_REPLY_VALUES=str(self.tmp / "replies")), \
                mock.patch.object(pr_open.publisher, "check_gh"):
            (self.tmp / "replies").write_text("98765\n", encoding="utf-8")
            seeds = self.tmp / "work" / "keys" / "account-seeds.txt"
            seeds.write_text("made-up-seed\n", encoding="utf-8")
            Path(f"{self.list}.seen").write_text(f"1 {seeds.stat().st_mtime_ns}\n", encoding="utf-8")
            self.assertEqual((self.open()[0], len(self.posted)), (0, 1))

    def test_another_credential_posts_nothing(self):
        wrong = mock.Mock(side_effect=pr_open.Stop(5, "the credential of gh is not the one named"))
        with mock.patch.object(pr_open.publisher, "check_gh", wrong):
            code, out, err = self.open()
            self.assertEqual((code, out, self.posted), (5, "", []))
            self.assertEqual(err, "the credential of gh is not the one named: nothing posted\n")
            self.assertEqual(self.open(body="by listedword\n")[0], 1)
        wrong.assert_called_once()  # the text is checked before anyone is asked

    def test_a_check_that_cannot_run_posts_nothing(self):
        self.list.write_text("abc\n", encoding="utf-8")  # too short: a malformed list
        code, _, err = self.open()
        self.assertEqual((code, self.posted), (2, []))
        self.assertIn("could not run", err)
        with mock.patch.object(pr_open, "CHECK", self.tmp / "absent.py"):
            self.assertEqual((self.open()[0], self.posted), (2, []))
        self.list.write_text("listedword\n", encoding="utf-8")
        os.environ["GAMELAB_NOTES_DIR"] = str(pr_open.issue_row.ROOT / "docs")  # a refused notes folder
        self.assertEqual((self.open()[0], self.posted), (2, []))

    def test_gh_failing_exits_5(self):
        bad = mock.Mock(returncode=1, stdout="", stderr="must first push the current branch")
        with mock.patch.object(pr_open.issue_row.subprocess, "run", return_value=bad), \
                mock.patch.object(pr_open, "check", return_value=(0, [])):
            code, _, err = self.open(gh=pr_open.issue_row.code_gh)
        self.assertEqual(code, 5)
        self.assertIn("must first push", err)


if __name__ == "__main__":
    unittest.main()
