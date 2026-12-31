"""scripts/pr_gate.py: the --report lines (ENV-4) with an injected git, and the whole command on a made-up tree (ENV-11)."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pr_gate  # noqa: E402
import tests  # noqa: E402,F401  (its guard, also when this file is run by itself)
from scripts import affected  # noqa: E402  (pr_gate loads it under this name, inside run_changed)

PATCH = "+    def test_a(self):\n+        pass\n+    async def test_b(self):\n     def test_old(self):\n+# def test_comment\n"


def setUpModule():
    """No test reads the config of the machine it runs on: on the PC itself pr_gate.py would start itself again."""
    env = mock.patch.dict(os.environ, {"GAMELAB_PC_CONFIG": os.devnull})
    env.start()
    unittest.addModuleCleanup(env.stop)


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


def result(passed=0, **facts):
    """A finished run of the parts; every id that is not failed, skipped or missing passed."""
    other = [i for key in ("failed", "skipped", "missing") for i in facts.get(key, [])]
    return pr_gate.pytest_parts.Result(collected=[f"t.py::ok{i}" for i in range(passed)] + other, passed=passed,
                                       **{"parts": 1, "jobs": 1, "seconds": 1.0, **facts})


class MainTest(unittest.TestCase):
    def run_main(self, argv, extra=()):
        out = io.StringIO()
        ok = (True, "x: PASS")
        self.tests = mock.Mock(return_value=result(passed=1))
        self.pc = mock.Mock(return_value=getattr(self, "pc_says", (None, "exit 3: the PC did not answer", [])))
        with contextlib.ExitStack() as st:
            st.enter_context(mock.patch.object(pr_gate, "pc_tests", self.pc))
            step = st.enter_context(mock.patch.object(pr_gate, "step", return_value=ok))
            st.enter_context(mock.patch.object(pr_gate, "compile_oldest", return_value=ok))
            st.enter_context(mock.patch.object(pr_gate, "coverage", return_value=ok))
            st.enter_context(mock.patch.object(pr_gate, "web_ui", return_value=ok))
            st.enter_context(mock.patch.object(pr_gate.pytest_parts, "run", self.tests))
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
        self.tests.assert_not_called()

    def test_without_report_flag_no_report_lines(self):
        _, lines, _ = self.run_main([])
        self.assertNotIn("R1", lines)
        self.tests.assert_called_once()

    def test_jobs_reaches_the_runner_and_is_unused_without_tests(self):
        self.run_main(["--jobs", "3"])
        self.assertEqual(self.tests.call_args.kwargs["jobs"], 3)
        self.run_main([])
        self.assertEqual(self.tests.call_args.kwargs["jobs"], pr_gate.pytest_parts.default_jobs())
        code, _, _ = self.run_main(["--jobs", "3", "--no-tests"])
        self.assertEqual(code, 0)
        self.tests.assert_not_called()

    def changed(self, files, argv=("--changed",)):
        graph = mock.Mock(tests=["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"])
        self.base = mock.Mock(return_value=(*files, ["x.py"], "map of abc", graph))
        return self.run_main(list(argv), extra=[mock.patch.object(affected, "select", self.base)])

    def test_changed_runs_the_affected_files_and_its_line_is_no_gate(self):
        code, lines, _ = self.changed((["tests/test_a.py", "tests/test_c.py"], None, []), ["--changed", "abc", "--jobs", "2"])
        self.assertEqual(self.tests.call_args.kwargs["args"], ["tests/test_a.py", "tests/test_c.py"])
        self.assertEqual((self.tests.call_args.kwargs["jobs"], self.base.call_args.args[1]), (2, "abc"))
        (line,) = [x for x in lines if x.startswith("pytest")]
        self.assertTrue(line.startswith("pytest (changed only): PASS ") and line.endswith("2 of 3 test files, map of abc; no gate"), line)
        self.assertEqual(code, 0)

    def test_changed_without_a_ref_asks_for_the_merge_base_and_runs_nothing_when_no_test_reads_the_change(self):
        code, lines, _ = self.changed(([], None, ["x.txt"]))
        self.assertIsNone(self.base.call_args.args[1])
        self.tests.assert_not_called()
        self.assertIn("pytest (changed only): PASS 0 of 3 test files: no test reads the 1 changed files, map of abc; no gate", lines)
        self.assertEqual(code, 0)

    def test_changed_runs_every_test_when_the_change_says_so_and_fails_with_the_tests(self):
        code, lines, _ = self.changed((["tests/test_a.py"], "uv.lock", []))
        self.assertNotIn("args", self.tests.call_args.kwargs)
        self.assertTrue(any(x.startswith("pytest: PASS") and x.endswith("every test, because uv.lock changed") for x in lines))
        self.tests = None
        graph = mock.Mock(tests=["tests/test_a.py"])
        graph.affected.return_value = (["tests/test_a.py"], None, [])
        out = io.StringIO()
        no_map = mock.patch.object(affected, "read_map", return_value=(None, "no map"))
        with mock.patch.object(affected, "Graph", return_value=graph), no_map, \
                mock.patch.object(affected, "changed_files", side_effect=RuntimeError("no merge base")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(pr_gate.run_changed("", 1), (False, "pytest (changed only): FAIL no merge base"))
        with mock.patch.object(affected, "Graph", return_value=graph), no_map, \
                mock.patch.object(affected, "changed_files", return_value=["x.py"]), \
                mock.patch.object(pr_gate.pytest_parts, "run", return_value=result(passed=1, failed=["t.py::bad"])):
            ok, line = pr_gate.run_changed("", 1)
        self.assertFalse(ok)
        self.assertTrue(line.startswith("pytest (changed only): FAIL "), line)

    def pytest_line(self, lines):
        (line,) = [x for x in lines if x.startswith("pytest")]
        return line

    def test_changed_runs_on_the_pc_and_nothing_here_when_the_pc_skipped_nothing(self):
        self.pc_says = ((5, 0, 0, 5, 7), [], [])
        code, lines, _ = self.changed((["tests/test_a.py", "tests/test_c.py"], None, []))
        self.pc.assert_called_once_with(["tests/test_a.py", "tests/test_c.py"])
        self.tests.assert_not_called()
        self.assertEqual((code, self.pytest_line(lines)), (0, "pytest (changed only): PASS 5 passed, 0 skipped, 0 failed of 5; "
                         "on the PC 5 in 7 s; 2 of 3 test files, map of abc; no gate"))

    def on_the_pc_itself(self, options=None, before=lambda root: None, **config):
        """`--changed` with a config that says `here`; the calls of execv."""
        with tempfile.TemporaryDirectory() as tmp:
            file, root = Path(tmp).resolve() / "pc.json", Path(tmp).resolve() / "pcroot"
            file.write_text(json.dumps({"here": True, "wsl_root": str(root), **config}), encoding="utf-8")
            self.root = root
            before(root)
            with mock.patch.dict(os.environ, {"GAMELAB_PC_CONFIG": str(file)}), \
                    mock.patch.object(pr_gate.sys, "_xoptions", {} if options is None else options), \
                    mock.patch.object(pr_gate.os, "execv", side_effect=SystemExit(77)) as execv:
                code, lines, _ = self.changed((["tests/test_a.py"], None, []))
            return code, lines, execv.call_args_list

    def test_changed_on_the_pc_itself_runs_every_chosen_test_here(self):
        code, lines, again = self.on_the_pc_itself({"gamelab_root": "x"})
        self.pc.assert_not_called()
        self.assertEqual((code, again, self.tests.call_args.kwargs["args"]), (0, [], ["tests/test_a.py"]))
        self.assertTrue(self.pytest_line(lines).endswith("; all here, this machine is the PC; 1 of 3 test files, map of abc; no gate"), lines)

    def test_on_the_pc_itself_the_command_starts_again_under_the_cap(self):
        code, lines, [again] = self.on_the_pc_itself()
        line = [pr_gate.PY, "-X", f"gamelab_root={self.root}", str(Path(pr_gate.__file__).resolve()), "--changed"]
        self.assertEqual((code, lines, again), (77, [], mock.call(pr_gate.PY, line)))

    def test_on_the_pc_itself_a_cap_without_its_wrapper(self):
        def cap(root):
            (root / "staging").mkdir(parents=True)
            (root / "staging" / "threads").write_text("3\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, lines, again = self.on_the_pc_itself(before=cap)
        self.assertEqual((code, lines, again), (2, [], []))
        self.assertIn("the wrapper of the cap, PCROOT/staging/capped-python, is missing on the PC", err.getvalue())

    def test_a_config_that_cannot_be_used_is_not_the_pc_itself(self):
        code, _, again = self.on_the_pc_itself(ssh="someone@pc.example")
        self.assertEqual((code, again), (0, []))
        self.pc.assert_called_once_with(["tests/test_a.py"])  # `pc.py test` says why, and the tests run here

    def shared(self, counts, bad, left, *here, tests=("tests/test_a.py",)):
        """run_changed with a PC that gave `counts`, and this machine's runs: of the left ids, then of the files again."""
        self.pc, self.tests = mock.Mock(return_value=(counts, bad, left)), mock.Mock(side_effect=list(here))
        self.base = mock.Mock(return_value=(list(tests), None, [], ["x.py"], "map of abc",
                                            mock.Mock(tests=["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"])))
        with mock.patch.object(pr_gate, "pc_tests", self.pc), mock.patch.object(pr_gate.pytest_parts, "run", self.tests), \
                mock.patch.object(affected, "select", self.base):
            return pr_gate.run_changed("", 2)

    def test_what_the_pc_skipped_runs_here_by_its_ids_and_both_are_counted(self):
        left = ["tests/test_a.py::T::test_mac", "tests/test_b.py::test_nowhere"]
        here = pr_gate.pytest_parts.Result(collected=left, passed=1, skipped=left[1:], parts=1, jobs=2, seconds=3.2)
        ok, line = self.shared((5, 2, 0, 7, 7), [], left, here)
        self.assertEqual(self.tests.call_count, 1)
        self.assertEqual((self.tests.call_args.kwargs["ids"], self.tests.call_args.kwargs["jobs"]), (left, 2))
        self.assertEqual((ok, line), (True, "pytest (changed only): PASS 6 passed, 1 skipped, 0 failed of 7; on the PC 5 in 7 s, "
                                            "here 2 left by the PC in 3 s; 1 of 3 test files, map of abc; no gate"))

    def test_a_left_test_that_fails_alone_runs_again_with_its_file_and_that_result_counts(self):
        left = ["tests/test_a.py::T::test_needs_first", "tests/test_a.py::T::test_bad", "tests/test_b.py::test_mac"]
        first = "tests/test_a.py::T::test_first"  # passed on the PC; here it only prepares what the next one needs
        alone = pr_gate.pytest_parts.Result(collected=left, passed=1, failed=left[:2], parts=1, jobs=2, seconds=3.0)
        whole = pr_gate.pytest_parts.Result(collected=[first, *left[:2]], passed=2, failed=left[1:2], parts=1, jobs=2, seconds=4.0)
        ok, line = self.shared((5, 3, 0, 8, 7), [], left, alone, whole)
        self.assertEqual([c.kwargs.get("ids") or c.kwargs.get("args") for c in self.tests.call_args_list], [left, ["tests/test_a.py"]])
        self.assertEqual((ok, line), (False, "pytest (changed only): FAIL 7 passed, 0 skipped, 1 failed of 8; on the PC 5 in 7 s, "
                                             "here 3 left by the PC in 7 s, 2 of them again with their 1 files; "
                                             "failed: tests/test_a.py::T::test_bad; 1 of 3 test files, map of abc; no gate"))
        whole.failed, whole.passed = [], 3
        ok, line = self.shared((5, 3, 0, 8, 7), [], left, alone, whole)
        self.assertEqual((ok, line), (True, "pytest (changed only): PASS 8 passed, 0 skipped, 0 failed of 8; on the PC 5 in 7 s, "
                                            "here 3 left by the PC in 7 s, 2 of them again with their 1 files; "
                                            "1 of 3 test files, map of abc; no gate"))

    def test_a_test_that_passed_on_the_pc_and_fails_here_with_its_file_fails_the_step_and_is_not_counted_twice(self):
        left, other = ["tests/test_a.py::test_mac"], "tests/test_a.py::test_first"
        alone = pr_gate.pytest_parts.Result(collected=left, failed=left, parts=1, jobs=2, seconds=0.4)
        whole = pr_gate.pytest_parts.Result(collected=[other, *left], passed=1, failed=[other], parts=1, jobs=2, seconds=0.6)
        ok, line = self.shared((5, 1, 0, 6, 7), [], left, alone, whole)
        self.assertEqual((ok, line), (False, "pytest (changed only): FAIL 6 passed, 0 skipped, 0 failed of 6; on the PC 5 in 7 s, "
                                             "here 1 left by the PC in 1 s, 1 of them again with their 1 files; 1 more failed here that "
                                             "passed on the PC; failed: tests/test_a.py::test_first; 1 of 3 test files, map of abc; no gate"))

    def test_a_left_test_that_is_gone_from_the_second_run_fails_the_step(self):
        left = ["tests/test_a.py::test_mac"]
        alone = pr_gate.pytest_parts.Result(collected=left, failed=left, parts=1, jobs=2, seconds=1.0)
        for whole in (pr_gate.pytest_parts.Result(collected=left, missing=left, parts=1, jobs=2, seconds=1.0),
                      pr_gate.pytest_parts.Result(collected=left, passed=1, parts=1, jobs=2, seconds=1.0, error="a part died")):
            ok, line = self.shared((5, 1, 0, 6, 7), [], left, alone, whole)
            self.assertFalse(ok)
            self.assertIn("tests left by the PC did not report here", line)

    def test_a_file_that_may_skip_itself_as_a_whole_keeps_the_step_here(self):
        marks = ["import pytest\npytest.skip('x', allow_" + "module_level=True)\n", "import pytest\nnp = pytest.import" + "orskip('np')\n",
                 "import unittest\nraise unittest.SkipTest('x')\n", "from unittest import SkipTest\nraise SkipTest('x')\n"]
        fine = ["import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        raise unittest.SkipTest('x')\n",
                "import pytest\npytestmark = pytest.mark.skipif(True, reason='x')\n", "def test_a():\n    pass\n"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pr_gate, "ROOT", Path(tmp)):
            for i, text in enumerate(marks + fine):
                Path(tmp, f"t{i}.py").write_text(text, encoding="utf-8")
            names = [f"t{i}.py" for i in range(len(marks) + len(fine))]
            self.assertEqual(pr_gate.skips_itself([*names, "gone.py"]), names[:len(marks)])
        with mock.patch.object(pr_gate, "skips_itself", return_value=["tests/test_a.py"]):
            ok, line = self.shared((5, 0, 0, 5, 7), [], [], result(passed=1))
        self.pc.assert_not_called()
        self.assertEqual(self.tests.call_args.kwargs["args"], ["tests/test_a.py"])
        self.assertIn("; all here, not on the PC (a file may skip itself as a whole: tests/test_a.py); ", line)

    def test_a_failure_on_the_pc_fails_the_step_and_is_named(self):
        self.pc_says = ((4, 0, 1, 5, 7), ["tests/test_a.py::test_bad"], [])
        code, lines, _ = self.changed((["tests/test_a.py"], None, []))
        self.assertEqual((code, self.pytest_line(lines)), (1, "pytest (changed only): FAIL 4 passed, 0 skipped, 1 failed of 5; "
                         "on the PC 5 in 7 s; failed: tests/test_a.py::test_bad; 1 of 3 test files, map of abc; no gate"))

    def test_a_left_test_that_does_not_report_here_fails_the_step_and_a_failure_on_the_pc_stays_named(self):
        left = ["tests/test_a.py::test_mac"]
        for here in (result(passed=0, missing=left), result(passed=1), result(passed=0, skipped=left, error="a part died")):
            with self.subTest(here=here):
                ok, line = self.shared((5, 1, 1, 7, 7), ["tests/test_b.py::test_bad"], left, here)
                self.assertFalse(ok)
                self.assertIn(" tests left by the PC did not report here: ", line)
                self.assertIn("; failed on the PC: tests/test_b.py::test_bad; ", line)

    def test_nothing_passed_anywhere_is_no_pass(self):
        self.assertEqual(pr_gate.split_line((0, 1, 0, 1, 2), [], [], None)[0], False)

    def test_without_a_count_from_the_pc_every_chosen_test_runs_here_and_the_line_says_why(self):
        code, lines, _ = self.changed((["tests/test_a.py"], None, []))
        self.pc.assert_called_once()
        self.assertEqual(self.tests.call_args.kwargs["args"], ["tests/test_a.py"])
        self.assertEqual(code, 0)
        self.assertIn("; all here, not on the PC (exit 3: the PC did not answer); 1 of 3 test files, map of abc; no gate",
                      self.pytest_line(lines))

    def test_here_asks_for_this_machine_and_the_pc_is_not_called(self):
        self.pc_says = ((5, 0, 0, 5, 7), [], [])
        code, lines, _ = self.changed((["tests/test_a.py"], None, []), ["--changed", "--here"])
        self.pc.assert_not_called()
        self.assertEqual(self.tests.call_args.kwargs["args"], ["tests/test_a.py"])
        self.assertIn("; all here, not on the PC (--here); ", self.pytest_line(lines))
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            pr_gate.main(["--here"])
        self.assertEqual(e.exception.code, 2)

    def test_every_test_and_no_test_do_not_call_the_pc(self):
        self.pc_says = ((5, 0, 0, 5, 7), [], [])
        self.changed((["tests/test_a.py"], "uv.lock", []))
        self.pc.assert_not_called()
        self.changed(([], None, ["x.txt"]))
        self.pc.assert_not_called()

    def test_changed_does_not_go_with_the_other_ways_to_choose_tests(self):
        for argv in (["--changed", "--no-tests"], ["--changed", "--on-pc"]):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                pr_gate.main(argv)
            self.assertEqual(e.exception.code, 2)

    def test_each_line_is_printed_when_its_step_ends(self):
        out, seen = io.StringIO(), []

        def ends(name):
            def fake(*a, **k):
                seen.append(out.getvalue().splitlines())
                return True, f"{name}: PASS"
            return fake
        with mock.patch.object(pr_gate, "step", side_effect=lambda name, *a, **k: ends(name)()), \
                mock.patch.object(pr_gate, "compile_oldest", ends("oldest")), \
                mock.patch.object(pr_gate, "personal_check", ends("personal check")), \
                mock.patch.object(pr_gate, "web_ui", ends("web ui")), \
                mock.patch.object(pr_gate, "run_tests", ends("pytest")), \
                mock.patch.object(pr_gate, "coverage", ends("coverage")), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
            pr_gate.main([])
        lines = [f"{n}: PASS" for n in ("compileall", "oldest", "data check", "personal check", "web ui", "pytest",
                                           "coverage")]
        self.assertEqual((e.exception.code, out.getvalue().splitlines()), (0, lines))
        self.assertEqual(seen, [lines[:n] for n in range(7)])

    def test_report_with_sim_and_base_still_ends_with_the_three_lines(self):
        with tempfile.TemporaryDirectory() as work:
            extra = [mock.patch.object(pr_gate.capture_coverage, "main_work", return_value=work),
                     mock.patch.object(pr_gate, "replay", return_value=(True, "replay_battles: PASS 1 exact")),
                     mock.patch.object(pr_gate.subprocess, "run", return_value=mock.Mock(returncode=0, stderr="")),
                     mock.patch.object(pr_gate.tarfile, "open")]
            code, lines, _ = self.run_main(["--report", "--sim", "--base", "--no-tests"], extra)
        self.assertEqual((code, lines[-3:]), (0, ["R1", "R2", "R3"]))
        self.assertTrue(any("(origin/main)" in l for l in lines))


class WebUiTest(unittest.TestCase):
    def line(self, body=None, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            if body is not None:
                (Path(tmp) / "scripts").mkdir()
                (Path(tmp) / "scripts/webui_build.py").write_text(body, encoding="utf-8")
            return pr_gate.web_ui(cwd=tmp, **kw)

    def test_the_line_says_what_the_build_said(self):
        self.assertEqual(self.line("print('webui: current, 3 pages')"), (True, "web ui: PASS current, 3 pages"))
        self.assertEqual(self.line("import sys; sys.exit('webui: the build failed: x')"),
                         (False, "web ui: FAIL the build failed: x"))

    def test_without_the_packages_it_fails_because_the_tests_skip(self):
        missing = "import sys; print('webui: run: X', file=sys.stderr); sys.exit(3)"
        self.assertEqual(self.line(missing, on_pc=True), (True, "web ui: SKIPPED, the tests that draw a page are left for the Mac: run: X"))
        self.assertEqual(self.line(missing),
                         (False, "web ui: FAIL, every test that draws a page skips: run: X"))
        self.assertEqual(self.line(), (True, "web ui: SKIPPED, no scripts/webui_build.py in this tree"))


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
                    mock.patch.object(pr_gate, "run_tests", return_value=(True, "t")), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                pr_gate.main(argv)
            check.assert_called_once_with(on_pc=on_pc)

    def test_the_line_comes_after_the_data_check(self):
        with mock.patch.object(pr_gate, "step", side_effect=lambda name, *a, **k: (True, f"{name}: PASS")), \
                mock.patch.object(pr_gate, "compile_oldest", return_value=(True, "c")), \
                mock.patch.object(pr_gate, "coverage", return_value=(True, "coverage")), \
                mock.patch.object(pr_gate, "run_tests", return_value=(True, "t")), \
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


class PytestLineTest(unittest.TestCase):
    def lines(self, facts):
        """The line of a whole run and the one of --after-pc, for the same result."""
        with mock.patch.object(pr_gate.pytest_parts, "run", return_value=facts):
            return pr_gate.run_tests(1), pr_gate.run_left(["x"], 1)

    def test_a_passing_run(self):
        self.assertEqual(self.lines(result(passed=4)), (
            (True, "pytest: PASS 4 passed, 0 skipped, 0 failed of 4 in 1 parts, 1 at a time, 1 s"),
            (True, "pytest: PASS 4 passed of 4 left by the PC in 1 parts, 1 at a time, 1 s")))

    def test_at_most_8_names(self):
        ids = [f"t.py::t{i}" for i in range(10)]
        for ok, line in self.lines(result(failed=ids)):
            self.assertFalse(ok)
            self.assertTrue(line.startswith("pytest: FAIL 0 passed"), line)
            self.assertTrue(line.endswith("; failed: " + ", ".join(ids[:8]) + " +2 more"), line)
        whole, left = self.lines(result(skipped=ids))
        self.assertTrue(whole[0])  # a skip is a failure only where it was the last place to run
        self.assertFalse(left[0])
        self.assertTrue(left[1].endswith("; skipped here too: " + ", ".join(ids[:8]) + " +2 more"), left[1])

    def test_a_test_that_did_not_report_fails_the_line_and_is_counted(self):
        for ok, line in self.lines(result(passed=1, missing=["t.py::a", "t.py::b"])):
            self.assertFalse(ok)
            self.assertTrue(line.startswith("pytest: FAIL 1 passed"), line)
            self.assertIn("; 2 did not report: t.py::a", line)


TESTS = """
import unittest
import pytest

@pytest.fixture
def broken():
    raise RuntimeError("broken")

def test_good(): pass
def test_other(): pass
def test_bad(): assert False
def test_fixture(broken): pass
def test_skips(): pytest.skip("not here")
"""


class CommandTest(unittest.TestCase):
    """The real command, in a process of its own, on a made-up tree with the real pytest."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name) / "tree"
        scripts = Path(pr_gate.__file__).resolve().parent
        self.write("gamelab/a.py", "")
        self.write("tools/capture_coverage.py", "def skip_reasons():\n    return ['no captures']\n")
        self.write("scripts/check_no_game_data.py", "print('data ok')\n")
        self.write("scripts/check_personal.py", "print('personal ok')\n")
        self.write("tests/test_a.py", "def test_good(): pass\n")
        for name in ("pr_gate.py", "pytest_parts.py", "affected.py"):
            shutil.copy(scripts / name, self.tree / "scripts" / name)
        (self.tree / ".venv").symlink_to(sys.prefix)

    def write(self, name, text):
        file = self.tree / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def gate(self, *argv):
        env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}  # it may name this run's own junit file
        p = subprocess.run([sys.executable, str(self.tree / "scripts/pr_gate.py"), *argv], cwd=self.tree, env=env,
                           capture_output=True, text=True, timeout=300)
        return p.returncode, p.stdout.splitlines(), p.stderr.splitlines()

    def after(self, text, *argv):
        code, out, err = self.gate("--after-pc", str(self.write("ids.txt", text)), *argv)
        self.assertEqual([x.partition(":")[0] for x in out[:3]], ["data check", "personal check", "pytest"], (out, err))
        return code, out, err

    def refused(self, *argv):
        code, out, err = self.gate(*argv)
        self.assertEqual((code, out), (2, []))
        self.assertFalse([x for x in err if x.startswith("now: ")])  # nothing was started
        self.assertTrue(err[-1].startswith("pr_gate.py: error: "), err)
        return err[-1]

    def test_stdout_holds_the_results_and_stderr_the_live_lines(self):
        code, out, err = self.gate("--report", "--jobs", "2")
        self.assertEqual(code, 0, (out, err))
        self.assertEqual([x.partition(":")[0] for x in out], [
            "compileall", "compileall 3.11", "data check", "personal check", "web ui", "pytest", "coverage",
            "branch", "changed", "tests added"])
        self.assertRegex(out[5], r"^pytest: PASS 1 passed, 0 skipped, 0 failed of 1 in 1 parts, 1 at a time, \d+ s$")
        self.assertTrue(all(x.startswith("now: ") for x in err), err)
        for text in ("now: compileall started", "now: data check started", "now: personal check started"):
            self.assertIn(text, err)
        self.assertTrue(any(x.startswith("now: pytest started: 1 tests") for x in err), err)
        self.assertFalse([x for x in err if re.match(r"[^:]+: (PASS|FAIL|SKIPPED)\b", x)])  # as scripts/pc.py's verdict

    def test_failures_and_errors_are_named(self):
        self.write("tests/test_b.py", TESTS)
        code, out, err = self.gate()
        self.assertEqual(code, 1)
        self.assertRegex(out[5], r"^pytest: FAIL 3 passed, 1 skipped, 2 failed of 6 in 2 parts, .*; failed: "
                                 r"tests/test_b\.py::test_bad, tests/test_b\.py::test_fixture$")
        self.assertFalse([x for x in err if re.match(r"[^:]+: (PASS|FAIL|SKIPPED)\b", x)])

    def test_a_bad_import_is_named(self):
        self.write("tests/test_b.py", "import no_such_module_q\ndef test_a(): pass\n")
        code, out, _ = self.gate()
        self.assertEqual(code, 1)
        self.assertRegex(out[5], r"^pytest: FAIL .*tests/test_b\.py")

    def test_after_pc_runs_only_the_listed_tests_each_once(self):
        self.write("tests/test_b.py", TESTS)
        code, out, err = self.after("tests/test_b.py::test_good\n\n  \ntests/test_a.py::test_good\n"
                                    "tests/test_b.py::test_good\n")
        self.assertEqual((code, len(out)), (0, 3), (out, err))
        self.assertRegex(out[2], r"^pytest: PASS 2 passed of 2 left by the PC in 2 parts, \d+ at a time, \d+ s$")
        self.assertTrue(all(x.startswith("now: ") for x in err), err)

    def test_after_pc_without_an_id_starts_no_pytest(self):
        for text in ("", "\n  \n\n"):
            with self.subTest(text=text):
                code, out, err = self.after(text)
                self.assertEqual((code, out[2]), (0, "pytest: PASS 0 tests left by the PC"))
                self.assertEqual(err, ["now: data check started", "now: personal check started"])

    def test_after_pc_with_an_id_that_does_not_exist(self):
        code, out, _ = self.after("tests/test_a.py::test_gone\n")
        self.assertEqual(code, 1)
        self.assertRegex(out[2], r"^pytest: FAIL 0 passed of 1 left by the PC .*; 1 did not report: tests/test_a\.py::test_gone")

    def test_after_pc_with_a_test_that_fails(self):
        self.write("tests/test_b.py", TESTS)
        code, out, _ = self.after("tests/test_b.py::test_good\ntests/test_b.py::test_bad\n")
        self.assertEqual(code, 1)
        self.assertRegex(out[2], r"^pytest: FAIL 1 passed of 2 left by the PC .*; failed: tests/test_b\.py::test_bad$")

    def test_after_pc_with_a_test_that_skips_here_too(self):
        self.write("tests/test_b.py", TESTS)
        code, out, _ = self.after("tests/test_b.py::test_good\ntests/test_b.py::test_skips\n")
        self.assertEqual(code, 1)
        self.assertRegex(out[2], r"^pytest: FAIL 1 passed of 2 left by the PC .*; skipped here too: tests/test_b\.py::test_skips$")

    def test_after_pc_with_report_ends_with_the_three_lines(self):
        code, out, _ = self.after("tests/test_a.py::test_good\n", "--report")
        self.assertEqual((code, [x.partition(":")[0] for x in out[3:]]), (0, ["branch", "changed", "tests added"]))

    def test_after_pc_never_leaves_the_personal_check_for_the_mac(self):
        self.write("scripts/check_personal.py", "print('no list')\nraise SystemExit(3)\n")
        code, out, _ = self.after("")
        self.assertEqual((code, out[1]), (1, "personal check: FAIL no list"))

    def test_after_pc_goes_with_no_other_choice_of_checks(self):
        file = str(self.write("ids.txt", ""))
        for option in ("--sim", "--base", "--no-tests", "--on-pc"):
            with self.subTest(option=option):
                self.assertIn("--after-pc goes with --jobs and --report only", self.refused("--after-pc", file, option))

    def test_after_pc_without_its_file(self):
        self.assertIn("cannot read the file", self.refused("--after-pc", str(self.tree / "none.txt")))

    def test_jobs_is_a_whole_number_from_1(self):
        for jobs in ("0", "-3", "x"):
            with self.subTest(jobs=jobs):
                self.assertIn("--jobs", self.refused("--jobs", jobs))



class PcTestsTest(unittest.TestCase):
    """pr_gate.pc_tests: what `scripts/pc.py test` printed, read as counts or as the reason why there are none."""
    COUNT = "tests on the PC: {} passed, {} skipped, {} failed of {} in 41 s; 4 at a time; snapshot of 2 changed files; not a gate\n"

    def call(self, code, out, ids=None, err=""):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "ids.txt"
            if ids is not None:
                file.write_text("".join(f"{i}\n" for i in ids), encoding="utf-8")
            done = subprocess.CompletedProcess([], code, out, err)
            with mock.patch.object(pr_gate.subprocess, "run", return_value=done) as run, \
                    mock.patch("scripts.pc.skipped_ids", return_value=file), mock.patch.object(pr_gate, "now"):
                found = pr_gate.pc_tests(["tests/test_a.py", "tests/test_b.py"])
            self.argv = run.call_args.args[0]
            return found

    def test_the_tree_and_the_chosen_files_go_to_the_test_verb(self):
        self.assertEqual(self.call(0, self.COUNT.format(9, 0, 0, 9)), ((9, 0, 0, 9, 41), [], []))
        self.assertEqual(self.argv, [pr_gate.PY, "scripts/pc.py", "test", "--tree", str(pr_gate.ROOT), "tests/test_a.py",
                                     "tests/test_b.py"])

    def test_failed_tests_are_named_and_the_line_of_more_is_none(self):
        out = "failed: tests/test_a.py::T::test_x[a b]\nfailed: 3 more; log: logs/pc-test-ab.log in the work folder\n"
        self.assertEqual(self.call(1, out + self.COUNT.format(8, 0, 1, 9)), ((8, 0, 1, 9, 41), ["tests/test_a.py::T::test_x[a b]"], []))

    def test_the_skipped_ids_are_read_from_the_file_of_this_tree(self):
        ids = ["tests/test_a.py::test_s", "tests/test_b.py::test_p[x: y]"]
        self.assertEqual(self.call(0, self.COUNT.format(8, 2, 0, 10), ids), ((8, 2, 0, 10, 41), [], ids))

    def test_no_count_gives_the_exit_code_and_the_last_line(self):
        for code, text in ((3, "pc: the PC did not answer\n"), (2, "pc: no usable config\n"), (5, "pc: no room for 4 more\n"),
                           (4, "pc: 1 files hold a login token\n"),
                           (1, "tests on the PC: ended at the time limit of 900 s, no count; snapshot of 0 changed files\n")):
            counts, why, left = self.call(code, "", err=text) if code != 1 else self.call(code, text)
            self.assertEqual((counts, why, left), (None, f"exit {code}: {text.strip()}", []))
        self.assertEqual(self.call(3, ""), (None, "exit 3: no output", []))

    def test_a_count_that_cannot_be_trusted_is_no_count(self):
        for code, numbers, ids in ((0, (7, 1, 0, 9), ["a::b"]),        # one test did not report
                                   (1, (9, 0, 0, 9), None),            # a compile line failed there
                                   (1, (0, 2, 0, 2), ["a::b", "c::d"]),  # nothing ran there
                                   (0, (7, 1, 0, 8), ["a::b", "c::d"]),  # more ids than skips: the file of another call
                                   (0, (5, 3, 0, 8), []),              # ids lost: three tests would run nowhere
                                   (0, (5, 3, 0, 8), ["a::b"]),
                                   (0, (6, 2, 0, 8), ["a::b", "a::b"])):  # the same id twice is one test
            with self.subTest(numbers=numbers):
                self.assertIsNone(self.call(code, self.COUNT.format(*numbers), ids)[0])
        counts, why, _ = self.call(0, self.COUNT.format(7, 1, 0, 8))   # skipped, and no file with the ids
        self.assertEqual((counts, why), (None, "the PC skipped tests and their ids could not be read here"))

    def test_a_signal_during_the_call_ends_the_command_and_the_handler_is_put_back(self):
        before = pr_gate.signal.getsignal(pr_gate.signal.SIGTERM)

        def run(*args, **kwargs):
            pr_gate.signal.getsignal(pr_gate.signal.SIGTERM)(pr_gate.signal.SIGTERM, None)  # as if the signal came now
        with mock.patch.object(pr_gate.subprocess, "run", run), mock.patch.object(pr_gate, "now"), self.assertRaises(SystemExit) as e:
            pr_gate.pc_tests(["tests/test_a.py"])
        self.assertEqual((e.exception.code, pr_gate.signal.getsignal(pr_gate.signal.SIGTERM)), (128 + pr_gate.signal.SIGTERM, before))

    def test_a_tree_without_the_pc_script_runs_here(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pr_gate, "ROOT", Path(tmp)), \
                mock.patch.object(pr_gate.subprocess, "run") as run:
            self.assertEqual(pr_gate.pc_tests(["tests/test_a.py"]), (None, "this tree has no scripts/pc.py", []))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
