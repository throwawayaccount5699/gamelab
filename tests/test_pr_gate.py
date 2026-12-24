"""scripts/pr_gate.py: the failing-test names and the --report lines (ENV-4), with an injected git."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pr_gate  # noqa: E402

PATCH = "+    def test_a(self):\n+        pass\n+    async def test_b(self):\n     def test_old(self):\n+# def test_comment\n"


def fake_git(branch="feat", head="abc1234", merge_base="b" * 40, ahead="3", porcelain=" M a\n?? b", numstat="", patch="",
             untracked=""):
    def git(*args, cwd=None):
        if args[0] == "branch":
            return 0, branch
        if args[0] == "rev-parse":
            return 0, head
        if args[0] == "status":
            return 0, porcelain
        if args[0] == "merge-base":
            return (0, merge_base) if merge_base else (1, "")
        if args[0] == "rev-list":
            return 0, ahead
        if args[:2] == ("diff", "--numstat"):
            return 0, numstat
        if args[0] == "ls-files":
            return 0, untracked
        if args[:2] == ("diff", "-U0"):
            return 0, patch
        raise AssertionError(args)
    return git


class ReportTest(unittest.TestCase):
    def test_three_lines_with_changes(self):
        numstat = "10\t2\tgamelab/a.py\n-\t-\timg.bin\n5\t0\ttests/test_x.py"
        lines = pr_gate.report_lines(fake_git(numstat=numstat, patch=PATCH))
        self.assertEqual(lines, ["branch: feat, 3 ahead of origin/main, 2 uncommitted",
                                 "changed: 3 files (+15 -2): gamelab/a.py, img.bin, tests/test_x.py",
                                 "tests added: 2"])

    def test_untracked_files_count_as_uncommitted_changed_and_tests_added(self):
        git = fake_git(porcelain="?? tests/test_new.py\n?? scripts/new.py\n M a", numstat="1\t1\ta.py",
                       untracked="tests/test_new.py\nscripts/new.py")
        lines = pr_gate.report_lines(git, read=lambda n: {"tests/test_new.py": 30, "scripts/new.py": 10}[n],
                                     read_text=lambda n: "def test_a():\n    pass\nasync def test_b(): pass\n")
        self.assertEqual(lines, ["branch: feat, 3 ahead of origin/main, 3 uncommitted",
                                 "changed: 3 files (+41 -1): a.py, tests/test_new.py, scripts/new.py",
                                 "tests added: 2"])

    def test_detached_head(self):
        self.assertEqual(pr_gate.report_lines(fake_git(branch=""))[0],
                         "branch: (detached abc1234), 3 ahead of origin/main, 2 uncommitted")

    def test_origin_main_missing(self):
        lines = pr_gate.report_lines(fake_git(merge_base=""))
        self.assertEqual(len(lines), 3)
        self.assertIn("no origin/main", lines[0])
        self.assertTrue(lines[2].startswith("tests added: ?"))

    def test_no_changes(self):
        lines = pr_gate.report_lines(fake_git(ahead="0", porcelain="", numstat=""))
        self.assertEqual(lines, ["branch: feat, 0 ahead of origin/main, 0 uncommitted",
                                 "changed: 0 files (+0 -0)", "tests added: 0"])

    def test_more_than_8_names_are_cut(self):
        numstat = "\n".join(f"1\t0\tf{i}.py" for i in range(10))
        self.assertTrue(pr_gate.report_lines(fake_git(numstat=numstat))[1].endswith("f7.py +2 more"))


class MainTest(unittest.TestCase):
    def run_main(self, argv, extra=()):
        out = io.StringIO()
        ok = (True, "x: PASS")
        with contextlib.ExitStack() as st:
            step = st.enter_context(mock.patch.object(pr_gate, "step", return_value=ok))
            st.enter_context(mock.patch.object(pr_gate, "compile_oldest", return_value=ok))
            st.enter_context(mock.patch.object(pr_gate, "coverage", return_value=ok))
            st.enter_context(mock.patch.object(pr_gate, "report_lines", return_value=["R1", "R2", "R3"]))
            for p in extra:
                st.enter_context(p)
            st.enter_context(contextlib.redirect_stdout(out))
            with self.assertRaises(SystemExit) as e:
                pr_gate.main(argv)
        return e.exception.code, out.getvalue().splitlines(), step

    def test_report_with_no_tests_ends_with_the_three_lines_and_skips_pytest(self):
        code, lines, step = self.run_main(["--report", "--no-tests"])
        self.assertEqual((code, lines[-3:]), (0, ["R1", "R2", "R3"]))
        self.assertFalse(any(c.args[0] == "pytest" for c in step.call_args_list))

    def test_without_report_flag_no_report_lines(self):
        _, lines, _ = self.run_main([])
        self.assertNotIn("R1", lines)

    def test_report_with_sim_and_base_still_ends_with_the_three_lines(self):
        with tempfile.TemporaryDirectory() as work:
            extra = [mock.patch.object(pr_gate.capture_coverage, "main_work", return_value=work),
                     mock.patch.object(pr_gate, "replay", return_value=(True, "replay_battles: PASS 1 exact")),
                     mock.patch.object(pr_gate.subprocess, "run", return_value=mock.Mock(returncode=0, stderr="")),
                     mock.patch.object(pr_gate.tarfile, "open")]
            code, lines, _ = self.run_main(["--report", "--sim", "--base", "--no-tests"], extra)
        self.assertEqual((code, lines[-3:]), (0, ["R1", "R2", "R3"]))
        self.assertTrue(any("(origin/main)" in l for l in lines))


class PersonalCheckTest(unittest.TestCase):
    def tree(self, body=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        if body is not None:
            (Path(tmp.name) / "scripts").mkdir()
            (Path(tmp.name) / "scripts/check_personal.py").write_text(body, encoding="utf-8")
        return tmp.name

    def test_a_tree_without_the_script_reads_skipped_and_does_not_pass(self):
        self.assertEqual(pr_gate.personal_check(self.tree()),
                         (False, "personal check: SKIPPED, no scripts/check_personal.py in this tree"))

    def test_the_line_says_which_patterns_it_had(self):
        for last, words in (("local list: none", "generic patterns only"),
                            ("local list: 3 patterns", "with the local list")):
            tree = self.tree(f"print('personal check: 0 of 8 patterns found in 5 files')\nprint({last!r})\n")
            self.assertEqual(pr_gate.personal_check(tree),
                             (True, f"personal check: PASS 0 of 8 patterns found in 5 files ({words})"))

    def test_a_finding_fails_the_gate(self):
        tree = self.tree("print('a.md:1: e-mail address [g3]\\npersonal check: 1 of 8 patterns found in 5 files\\n"
                         "local list: none')\nraise SystemExit(1)\n")
        self.assertEqual(pr_gate.personal_check(tree), (
            False, "personal check: FAIL 1 of 8 patterns found in 5 files (generic patterns only)"))

    def test_a_check_that_could_not_run_quotes_its_reason(self):
        tree = self.tree("import sys\nprint('personal list, line 3: bad', file=sys.stderr)\nsys.exit(2)\n")
        self.assertEqual(pr_gate.personal_check(tree), (False, "personal check: FAIL personal list, line 3: bad"))

    def test_on_the_pc_only_exit_3_is_left_for_the_mac(self):
        for code, on_pc, want in ((0, True, (True, "personal check: PASS said")), (1, True, (False, "personal check: FAIL said")),
                                  (2, True, (False, "personal check: FAIL said")),
                                  (3, True, (True, "personal check: SKIPPED, left for the Mac")),
                                  (3, False, (False, "personal check: FAIL said"))):
            with self.subTest(code=code, on_pc=on_pc):
                tree = self.tree(f"print('said')\nraise SystemExit({code})\n")
                self.assertEqual(pr_gate.personal_check(tree, on_pc=on_pc), want)

    def test_the_option_reaches_the_check_and_is_off_by_default(self):
        for argv, on_pc in (([], False), (["--on-pc"], True)):
            with mock.patch.object(pr_gate, "step", return_value=(True, "x: PASS")), \
                    mock.patch.object(pr_gate, "compile_oldest", return_value=(True, "c")), \
                    mock.patch.object(pr_gate, "coverage", return_value=(True, "coverage")), \
                    mock.patch.object(pr_gate, "personal_check", return_value=(True, "p")) as check, \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                pr_gate.main(argv)
            check.assert_called_once_with(on_pc=on_pc)

    def test_the_line_comes_after_the_data_check(self):
        with mock.patch.object(pr_gate, "step", side_effect=lambda name, *a, **k: (True, f"{name}: PASS")), \
                mock.patch.object(pr_gate, "compile_oldest", return_value=(True, "c")), \
                mock.patch.object(pr_gate, "coverage", return_value=(True, "coverage")), \
                contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as e:
            pr_gate.main([])
        lines = out.getvalue().splitlines()
        self.assertEqual((e.exception.code, lines[lines.index("data check: PASS") + 1]), (0, "personal check: PASS"))


class SignalTest(unittest.TestCase):
    def test_a_step_killed_by_a_signal_says_which(self):
        ok, line = pr_gate.step("pytest", [sys.executable, "-c",
                                           "import os, signal; signal.signal(signal.SIGTERM, signal.SIG_DFL); print('...'); "
                                           "os.kill(os.getpid(), signal.SIGTERM)"])
        self.assertEqual((ok, line), (False, "pytest: FAIL killed by SIGTERM"))

    def test_a_plain_failure_still_quotes_the_last_line(self):
        ok, line = pr_gate.step("x", [sys.executable, "-c", "print('boom'); raise SystemExit(2)"])
        self.assertEqual((ok, line), (False, "x: FAIL boom"))


class PytestDetailTest(unittest.TestCase):
    def test_failing_tests_are_named(self):  # the two kinds of line pytest prints with -rfE
        out = ("x\nFAILED tests/a.py::T::test_one - AssertionError: boom\n"
               "ERROR tests/b.py::test_two - RuntimeError: broken fixture\n1 failed, 1 error, 3 passed in 1s")
        self.assertEqual(pr_gate.pytest_detail(out),
                         "1 failed, 1 error, 3 passed in 1s; failed: tests/a.py::T::test_one, tests/b.py::test_two")

    def run_real_pytest(self, files):
        """The gate's own pytest command, on files in a folder outside the repository."""
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                (Path(d) / name).write_text(text, encoding="utf-8")
            return pr_gate.step("pytest", [sys.executable] + pr_gate.PYTEST[1:] + ["-p", "no:cacheprovider"],
                                cwd=d, pick=pr_gate.pytest_detail)

    def test_real_pytest_a_bad_import_is_named(self):
        ok, line = self.run_real_pytest({"test_badimport.py": "import no_such_module_q\ndef test_a(): pass\n"})
        self.assertFalse(ok)
        self.assertIn("failed: test_badimport.py", line)

    def test_real_pytest_a_broken_fixture_is_named(self):
        src = ("import pytest\n@pytest.fixture\ndef f():\n    raise RuntimeError('broken')\n"
               "def test_a(f): pass\n")
        ok, line = self.run_real_pytest({"test_fixture.py": src})
        self.assertFalse(ok)
        self.assertIn("failed: test_fixture.py::test_a", line)

    def test_real_pytest_a_failing_test_is_named(self):
        ok, line = self.run_real_pytest({"test_fail.py": "def test_x(): assert False\n"})
        self.assertIn("failed: test_fail.py::test_x", line)

    def test_passing_run_keeps_the_last_line(self):
        self.assertEqual(pr_gate.pytest_detail("....\n4 passed in 1s"), "4 passed in 1s")

    def test_more_than_8_failures_are_cut(self):
        out = "\n".join(f"FAILED t.py::t{i} - x" for i in range(10)) + "\n10 failed in 1s"
        self.assertTrue(pr_gate.pytest_detail(out).endswith("t.py::t7 +2 more"))


if __name__ == "__main__":
    unittest.main()
