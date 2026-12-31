"""scripts/pytest_parts.py (ENV-11): made-up test files in a temporary folder, run by the real pytest."""
import contextlib
import io
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "pytest_parts.py"
sys.path[:0] = [str(SCRIPT.parent.parent), str(SCRIPT.parent)]
import pytest_parts  # noqa: E402
import tests  # noqa: E402,F401  (its guard, also when this file is run by itself)

VERDICT = re.compile(r"[^:]+: (PASS|FAIL|SKIPPED)\b")  # what scripts/pc.py takes for a result line of the gate
MIXED = """
import pytest
def test_pass(): pass
@pytest.mark.skip(reason="a PASSED b")
def test_skip(): pass
@pytest.mark.xfail(reason="known")
def test_xfail(): assert 0
@pytest.mark.xfail
def test_xpass(): pass
"""
BROKEN = """
import pytest
@pytest.fixture
def bad(): raise RuntimeError
@pytest.fixture
def late():
    yield
    raise RuntimeError
def test_fails(): assert 0
def test_setup(bad): pass
def test_teardown(late): pass
def test_both(late): assert 0
def test_fine(): pass
"""
BIG = """
def test_first(): pass
class A:
    pass
class TestA:
    def test_1(self): pass
    class TestInner:
        def test_2(self): pass
def test_between(): pass
class TestB:
    def test_3(self): pass
    def test_4(self): pass
    def test_5(self): pass
"""


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.tree, self.temp = self.top / "tree", self.top / "temp"
        (self.tree / "tests").mkdir(parents=True)
        self.temp.mkdir()
        patch = mock.patch.object(tempfile, "tempdir", str(self.temp))  # where a run makes its folder
        patch.start()
        self.addCleanup(patch.stop)
        # the pytest that runs this file may have a report of its own (the PC's gate does)
        self.env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
        # no .pyc files: a test file rewritten within the second at the same size would run its old one
        self.env.update(TMPDIR=str(self.temp), PYTHONDONTWRITEBYTECODE="1")
        self.said = []

    def write(self, **files):
        for name, text in files.items():
            (self.tree / "tests" / f"test_{name}.py").write_text(text, encoding="utf-8")

    def run_parts(self, *args, **options):
        result = pytest_parts.run(args, cwd=self.tree, env=self.env, **{"jobs": 4, "say": self.said.append, **options})
        for text in self.said:
            self.assertNotRegex(f"now: {text}", rf"^{VERDICT.pattern}")
            self.assertNotIn("\n", text)
        return result

    def command(self, *args):
        """main() in this process, on the made-up tree: (exit code, stdout, stderr)."""
        out, err, real = io.StringIO(), io.StringIO(), pytest_parts.run
        with mock.patch.object(pytest_parts, "run", lambda a, jobs: real(a, jobs=jobs, cwd=self.tree, env=self.env)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = pytest_parts.main(list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def left(self):
        return sorted(p.name for p in self.temp.iterdir())


class PartsTest(Case):
    def test_a_large_file_is_cut_into_its_classes(self):
        self.write(big=BIG, small="def test_a(): pass\nclass TestS:\n    def test_b(self): pass\n")
        ids = pytest_parts.collect(sys.executable, self.tree, [], self.env)
        cut = pytest_parts.parts(ids, 4)
        big, small = "tests/test_big.py::", "tests/test_small.py::"
        self.assertEqual(sorted(map(sorted, cut)), sorted(map(sorted, [
            [big + "TestB::test_3", big + "TestB::test_4", big + "TestB::test_5"],
            [big + "TestA::test_1", big + "TestA::TestInner::test_2"], [big + "test_first", big + "test_between"],
            [small + "test_a", small + "TestS::test_b"]])))
        self.assertEqual([len(p) for p in cut], [3, 2, 2, 2])  # the largest first
        self.assertEqual(sorted(i for p in cut for i in p), sorted(ids))
        result = self.run_parts(split_over=4)
        self.assertTrue(result.ok, result)
        self.assertEqual((result.parts, result.passed, result.collected), (4, 9, ids))

    def test_a_file_at_the_limit_stays_whole(self):
        ids = [f"tests/test_a.py::T{n}::test_x" for n in range(4)]
        self.assertEqual(pytest_parts.parts(ids, 4), [ids])
        self.assertEqual(len(pytest_parts.parts(ids, 3)), 4)

    def test_a_double_colon_in_a_parameter_is_no_class(self):
        ids = ["tests/test_a.py::test_x[a::b]", "tests/test_a.py::test_x[c]"]
        self.assertEqual(pytest_parts.parts(ids, 1), [ids])


class RunTest(Case):
    def test_passes_skips_and_expected_failures(self):
        self.write(mixed=MIXED, other="def test_a(): pass\n")
        result = self.run_parts(jobs=50)  # more than there are parts
        self.assertTrue(result.ok, result)
        self.assertEqual((result.passed, result.skipped, result.failed, result.missing, result.parts, result.jobs),
                         (4, ["tests/test_mixed.py::test_skip"], [], [], 2, 2))
        self.assertRegex(pytest_parts.line(result), r"^4 passed, 1 skipped, 0 failed of 5 in 2 parts, 2 at a time, \d+ s$")
        self.assertIsNone(result.output)
        self.assertEqual(self.left(), [])
        self.assertEqual(self.said, ["pytest started: 5 tests in 2 parts, 2 at a time"])

    def test_one_at_a_time(self):
        body = ("import os, time\ndef test_a():\n    f = os.open('running', os.O_CREAT | os.O_EXCL)\n    time.sleep(0.2)\n"
                "    os.close(f)\n    os.remove('running')\n")
        self.write(a=body, b=body, c=body)
        result = self.run_parts(jobs=1)
        self.assertTrue(result.ok, result)
        self.assertEqual((result.parts, result.jobs, result.passed), (3, 1, 3))

    def test_ids_with_odd_parameters(self):
        self.write(odd="import pytest\n@pytest.mark.parametrize('v', ['a b', 'x::y', 'p[1]', '\u00e9', 'z ', ' FAILED q'])\n"
                       "def test_p(v): pass\n")
        result = self.run_parts()
        self.assertTrue(result.ok, result)
        self.assertEqual(result.passed, 6)

    def test_verbosity_in_addopts_does_not_matter(self):
        self.write(a="def test_a(): pass\n")
        for options in ("-q -q", "-v -rs"):
            self.env["PYTEST_ADDOPTS"] = options
            self.assertTrue(self.run_parts().ok, options)

    def test_failures_are_counted_once_and_said_while_it_runs(self):
        self.write(broken=BROKEN, slow="import time\ndef test_slow(): time.sleep(2.5)\n")
        result = self.run_parts()
        names = [f"tests/test_broken.py::test_{n}" for n in ("fails", "setup", "teardown", "both")]
        self.assertFalse(result.ok)
        self.assertEqual((result.failed, result.passed, result.missing, result.error), (names, 2, [], None))
        live = [x for x in self.said if " done: " in x]
        self.assertTrue(live and names[0] in live[0], self.said)
        self.assertRegex(live[0], r"^pytest \d of 6 done: ")  # not all: the slow part was still running
        self.assertIn("; failed: " + ", ".join(names), pytest_parts.line(result))
        self.assertEqual(self.said[-1], f"pytest output kept in {result.output}")
        self.assertTrue(Path(result.output).is_dir())

    def test_progress_comes_at_its_interval(self):
        self.write(slow="import time\ndef test_slow(): time.sleep(1.2)\n")
        self.assertTrue(self.run_parts(every=0.3).ok)
        self.assertIn("pytest 0 of 1 done: 0 passed, 0 skipped, 0 failed", self.said)

    def test_a_process_that_ends_early(self):
        for how, word in (("os._exit(3)", "exit 3"), ("os._exit(0)", "exit 0"), ("os._exit(1)", "exit 1"),
                          ("os.kill(os.getpid(), signal.SIGKILL)", "SIGKILL")):
            with self.subTest(how):
                self.write(dies=f"import os, signal\ndef test_a(): pass\ndef test_b(): {how}\ndef test_c(): pass\n",
                           fine="def test_a(): pass\n")
                result = self.run_parts()
                self.assertFalse(result.ok)
                self.assertEqual(result.missing, ["tests/test_dies.py::test_b", "tests/test_dies.py::test_c"])
                self.assertEqual((result.passed, result.failed), (2, []))
                self.assertIn("; 2 did not report: tests/test_dies.py::test_b", pytest_parts.line(result))
                self.assertEqual(result.error, "the part of tests/test_dies.py::test_a " + (
                    "left no readable junit file" if word == "exit 0" else f"ended with {word}"))

    def test_a_process_that_ends_in_its_last_teardown(self):
        self.write(dies="import os, pytest\n@pytest.fixture(scope='session')\ndef gone():\n    yield\n    os._exit(0)\n"
                        "def test_a(gone): pass\n", fine="def test_a(): pass\n")
        result = self.run_parts()
        self.assertFalse(result.ok)
        self.assertEqual((result.passed, result.missing), (2, []))  # both had said PASSED
        self.assertEqual(result.error, "the part of tests/test_dies.py::test_a left no readable junit file")
        self.assertEqual([Path(f).parent for f in result.bad_logs], [Path(result.output)])

    def test_a_junit_file_that_lacks_tests(self):
        file, case = self.top / "part.xml", '<testcase classname="a" name="{}"/>'
        both = case.format("x") + case.format("y")
        for text, why in (("<testsuites>" + both + "</testsuites>", None),
                          ("<testsuites>" + both, "left no readable junit file"), ("", "left no readable junit file"),
                          ("<testsuites>" + case.format("x") * 2 + "</testsuites>", "has 1 of its 2 tests in its junit file")):
            file.write_text(text, encoding="utf-8")
            self.assertEqual(pytest_parts.report_fault(file, ["a::x", "a::y"]), why)

    def test_a_file_that_cannot_be_imported(self):
        self.write(bad="import no_such_module\n", fine="def test_a(): open('ran', 'w').close()\n")
        for options in ("", "-rs"):  # -rs alone would hide pytest's ERROR lines
            self.env["PYTEST_ADDOPTS"] = options
            with mock.patch.object(pytest_parts, "Runner", side_effect=AssertionError("a child was started")):
                result = self.run_parts()
            self.assertFalse(result.ok)
            self.assertIn("ERROR tests/test_bad.py", result.error)
            self.assertEqual(pytest_parts.line(result), result.error)
        self.assertFalse((self.tree / "ran").exists())
        self.assertEqual(self.left(), [])

    def test_no_tests_starts_nothing(self):
        self.write(a="def test_a(): pass\n")
        with mock.patch.object(pytest_parts, "Runner", side_effect=AssertionError("a child was started")):
            for result in (self.run_parts("-k", "nothing_like_it"), self.run_parts(ids=[])):
                self.assertFalse(result.ok)
                self.assertEqual(pytest_parts.line(result), "no tests")

    def test_ids_run_without_a_collection(self):
        self.write(a="def test_a(): pass\ndef test_b(): assert 0\n", b="def test_a(): pass\n")
        with mock.patch.object(pytest_parts, "collect", side_effect=AssertionError("collected")):
            result = self.run_parts(ids=["tests/test_a.py::test_a", "tests/test_a.py::test_a"])
            self.assertTrue(result.ok, result)
            self.assertEqual((result.passed, len(result.collected)), (1, 1))
            result = self.run_parts(ids=["tests/test_a.py::test_gone", "tests/test_b.py::test_a"])
        self.assertFalse(result.ok)
        self.assertEqual((result.missing, result.passed), (["tests/test_a.py::test_gone"], 1))

    def test_a_collection_that_does_not_add_up(self):
        def collected(out):
            return mock.patch.object(pytest_parts.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=out, stderr=""))
        for out, why in (("a.py::x\na.py::x\n\n2 tests collected in 1s\n", "twice"), ("a.py::x\n\n", "no count"),
                         ("a.py::x\n\n2 tests collected in 1s\n", "counted 2 tests and listed 1")):
            with collected(out), self.assertRaisesRegex(pytest_parts.CollectError, why):
                pytest_parts.collect(sys.executable, self.tree, [], self.env)

    def test_deselected_tests_need_an_argument(self):
        self.write(a="def test_ok(): pass\ndef test_other(): pass\n")
        self.assertTrue(self.run_parts("-k", "ok").ok)
        self.env["PYTEST_ADDOPTS"] = "-k ok"
        result = self.run_parts()
        self.assertFalse(result.ok)
        self.assertRegex(pytest_parts.line(result), "^only 1 of 2 tests collected, .* PYTEST_ADDOPTS$")
        self.assertTrue(self.run_parts("tests").ok)


class JunitTest(Case):
    def cases(self, file):
        return {(c.get("classname"), c.get("name")): sorted(x.tag for x in c)
                for c in ElementTree.parse(file).getroot().iter("testcase")}

    def test_the_callers_file_holds_every_test_once(self):
        inner = ("import subprocess, sys\ndef test_inner(tmp_path):\n    (tmp_path / 'test_in.py').write_text('def test_x(): pass')\n"
                 "    subprocess.run([sys.executable, '-m', 'pytest', 'test_in.py'], cwd=tmp_path, check=True)\n")
        self.write(mixed=MIXED, broken=BROKEN, inner=inner)
        file = self.top / "out put" / "junit.xml"
        for options in (f"'--junitxml={file}' -rs", f"-rs --junitxml '{file}'"):
            with self.subTest(options):
                self.env["PYTEST_ADDOPTS"] = options
                result = self.run_parts()
                self.assertEqual((len(result.collected), result.passed, len(result.skipped), len(result.failed)), (10, 5, 1, 4))
                self.assertEqual(self.cases(file), {
                    ("tests.test_mixed", "test_pass"): [], ("tests.test_mixed", "test_skip"): ["skipped"],
                    ("tests.test_mixed", "test_xfail"): ["skipped"], ("tests.test_mixed", "test_xpass"): [],
                    ("tests.test_broken", "test_fails"): ["failure"], ("tests.test_broken", "test_setup"): ["error"],
                    ("tests.test_broken", "test_teardown"): ["error"], ("tests.test_broken", "test_both"): ["error", "failure"],
                    ("tests.test_broken", "test_fine"): [], ("tests.test_inner", "test_inner"): []})
                self.assertEqual(sum(1 for _ in ElementTree.parse(file).getroot().iter("testcase")), 10)
                file.unlink()

    def test_an_old_file_does_not_stay(self):
        self.write(bad="import no_such_module\n")
        file = self.top / "junit.xml"
        file.write_text("<old/>", encoding="utf-8")
        self.env["PYTEST_ADDOPTS"] = f"--junitxml={file}"
        self.assertFalse(self.run_parts().ok)
        self.assertFalse(file.exists())

    def test_nothing_is_written_without_it(self):
        self.write(a="def test_a(tmp_path): (tmp_path / 'x').write_text('x')\n")
        before = sorted(self.top.rglob("*"))
        self.assertTrue(self.run_parts().ok)
        self.assertEqual(sorted(self.top.rglob("*")), before)


class CommandTest(Case):
    def test_exit_codes_and_the_last_line(self):
        self.write(a="def test_a(): pass\ndef test_b(): assert 'left' == 'right'\n")
        code, out, err = self.command("--jobs", "2", "tests/test_a.py", "-k", "test_a and not test_b")
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"\Atests: 1 passed, 0 skipped, 0 failed of 1 in 1 parts, 1 at a time, \d+ s\n\Z")
        self.assertTrue(all(x.startswith("now: ") for x in err.splitlines()), err)
        code, out, err = self.command()
        self.assertEqual(code, 1)
        self.assertIn("assert 'left' == 'right'", out)  # the log of the failed part
        self.assertRegex(out.splitlines()[-1], r"^tests: 1 passed, .*; failed: tests/test_a\.py::test_b$")
        self.assertEqual(self.command("-k", "nothing_like_it")[:2], (1, "tests: no tests\n"))

    def test_bad_jobs(self):
        with mock.patch.object(pytest_parts, "collect", side_effect=AssertionError("collected")):
            for bad in ("0", "-1", "x"):
                self.assertEqual(self.command("--jobs", bad)[0], 2, bad)

    def test_a_failed_line_names_eight(self):
        ids = [f"t.py::test_{n}" for n in range(10)]
        text = pytest_parts.line(pytest_parts.Result(collected=ids, failed=ids, parts=1, jobs=1, seconds=95))
        self.assertIn("1 at a time, 1 min 35 s; failed: t.py::test_0, ", text)
        self.assertTrue(text.endswith("t.py::test_7 +2 more"), text)

    def test_default_jobs(self):
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(os, "sched_getaffinity", lambda pid: {0, 1, 5}, create=True):
            self.assertEqual(pytest_parts.default_jobs(), 3)
        for count, jobs in ((10, 5), (1, 1), (None, 1)):
            with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(os, "cpu_count", return_value=count):
                self.assertEqual(pytest_parts.default_jobs(), jobs)


class SignalTest(Case):
    def end_with(self, *numbers, call="pytest_parts.main(['--jobs', '2'])"):
        """Start a run of three long parts, two at a time, send it the signals: (its exit code, its output)."""
        body = "import os, signal, time\ndef test_a():\n    open(f'pid-{os.getpid()}', 'w').close()\n    time.sleep(60)\n"
        deaf = body.replace("    time", "    signal.signal(signal.SIGINT, signal.SIG_IGN)\n    time")
        self.write(a=deaf, b=body, c=body)  # the first one has to be killed
        for f in self.tree.glob("pid-*"):
            f.unlink()
        code = (f"import sys; sys.path.insert(0, {str(SCRIPT.parent)!r}); import pytest_parts, functools; "
                "pytest_parts.GRACE = 1; "
                f"pytest_parts.run = functools.partial(pytest_parts.run, cwd={str(self.tree)!r}); sys.exit({call})")

        def fresh():  # a caller in the background may ignore a signal, and a child inherits that
            signal.signal(signal.SIGINT, signal.default_int_handler)
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            signal.signal(signal.SIGHUP, signal.SIG_DFL)
            signal.signal(signal.SIGQUIT, signal.SIG_DFL)
        p = subprocess.Popen([sys.executable, "-c", code], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, preexec_fn=fresh)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        end = time.monotonic() + 30
        while len(pids := [int(f.name[4:]) for f in self.tree.glob("pid-*")]) < 2:
            self.assertLess(time.monotonic(), end, "the children did not start")
            time.sleep(0.05)
        for number in numbers:
            p.send_signal(number)
            time.sleep(0.3)
        out = p.communicate(timeout=30)[0]
        for pid in pids:
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
        self.assertEqual(len(list(self.tree.glob("pid-*"))), 2)  # the third part never started
        return p.returncode, out

    def test_a_signal_leaves_no_child(self):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
            with self.subTest(number.name):
                code, out = self.end_with(number)
                self.assertEqual(code, 128 + number, out)
                self.assertIn(f"now: pytest ended by {number.name}\n", out)
                kept = re.search("^now: pytest output kept in (.*)$", out, re.M)
                self.assertTrue(Path(kept.group(1)).is_dir())

    def test_a_second_signal_does_not_cut_the_cleanup(self):
        code, out = self.end_with(signal.SIGINT, signal.SIGTERM, signal.SIGINT)
        self.assertEqual(code, 128 + signal.SIGINT, out)

    def test_a_caller_of_run_ends_the_same_way(self):  # scripts/pr_gate.py calls run() and knows nothing of signals
        code, out = self.end_with(signal.SIGTERM, call="pytest_parts.run(jobs=2).ok")
        self.assertEqual(code, 128 + signal.SIGTERM, out)

    def test_the_handlers_are_put_back(self):
        self.write(a="def test_a(): pass\n")
        numbers = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

        def mine(number, frame):
            pass
        before = {s: signal.getsignal(s) for s in numbers}
        self.addCleanup(lambda: [signal.signal(s, h) for s, h in before.items()])
        signal.signal(signal.SIGINT, signal.default_int_handler)
        signal.signal(signal.SIGTERM, mine)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        during = []
        result = self.run_parts(say=lambda text: during.append([signal.getsignal(s) for s in numbers]))
        self.assertTrue(result.ok, result)
        self.assertNotIn(during[0][0], (signal.default_int_handler, mine))
        self.assertNotIn(during[0][1], (signal.default_int_handler, mine))
        after = [signal.getsignal(s) for s in numbers]
        self.assertEqual((during[0][2], after), (signal.SIG_IGN, [signal.default_int_handler, mine, signal.SIG_IGN]))

    def test_a_signal_during_the_cleanup_is_not_lost(self):
        handler = signal.getsignal(signal.SIGTERM)
        with self.assertRaises(SystemExit) as e, pytest_parts.Signals().installed() as signals:
            signals.closing = True
            signals.handle(signal.SIGTERM, None)
        self.assertEqual(e.exception.code, 128 + signal.SIGTERM)
        self.assertEqual(signal.getsignal(signal.SIGTERM), handler)

    def test_another_thread_installs_nothing(self):
        self.write(a="def test_a(): pass\n")
        results = []
        with mock.patch.object(pytest_parts.signal, "signal", side_effect=AssertionError("a handler was set")):
            t = threading.Thread(target=lambda: results.append(self.run_parts()))
            t.start()
            t.join()
        self.assertTrue(results and results[0].ok, results)


if __name__ == "__main__":
    unittest.main()
