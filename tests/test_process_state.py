"""tests/conftest.py puts `GAMELAB_*` and the handlers of SIGINT, SIGTERM and SIGHUP back after every test, class
and module, and turns the keep-awake switch off (ENV-5).

A child pytest runs hand-written test files that leak on purpose, once with the repository's conftest (all pass)
and once with an empty one (the control: the same files fail, so they do detect a leak)."""
import importlib.util
import os
import signal
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

CONFTEST = Path(__file__).with_name("conftest.py")

TEST_A = '''\
import os
import signal
import unittest
from unittest import mock

SIGNALS = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]
BEFORE = {s: signal.getsignal(s) for s in SIGNALS}


def setUpModule():
    os.environ["GAMELAB_MOD"] = "a"


class A1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["GAMELAB_WORK_DIR"] = "/from/class"

    def test_1(self):
        self.assertEqual(os.environ.get("GAMELAB_WORK_DIR"), "/from/class")
        os.environ["GAMELAB_WORK_DIR"] = "/from/test"
        os.environ["GAMELAB_X"] = "1"
        del os.environ["GAMELAB_MOD"]
        os.environ["OTHER_X"] = "1"
        for s in SIGNALS:
            signal.signal(s, signal.SIG_IGN)

    def test_2(self):
        self.assertEqual(os.environ.get("GAMELAB_WORK_DIR"), "/from/class")
        self.assertNotIn("GAMELAB_X", os.environ)
        self.assertEqual(os.environ.get("GAMELAB_MOD"), "a")
        self.assertEqual(os.environ.get("OTHER_X"), "1")
        for s in SIGNALS:
            self.assertIs(signal.getsignal(s), BEFORE[s])


class A2(unittest.TestCase):
    def test_3(self):
        self.assertNotIn("GAMELAB_WORK_DIR", os.environ)
        self.assertEqual(os.environ.get("GAMELAB_MOD"), "a")

    def test_4(self):
        p = mock.patch.dict(os.environ, {"GAMELAB_Y": "1"})
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(os.environ.get("GAMELAB_Y"), "1")


def test_5():
    os.environ["GAMELAB_WORK_DIR"] = "/from/function"
'''

TEST_B = '''\
import os


def test_6():
    assert "GAMELAB_MOD" not in os.environ
    assert "GAMELAB_WORK_DIR" not in os.environ
    assert os.environ.get("GAMELAB_KEEP_AWAKE") == "0"
    assert os.environ.get("GAMELAB_HISTORY_DIR")
'''


def child_pytest(conftest_text, *extra):
    """(exit code, output lines) of a pytest run on the two files above, in a folder of its own."""
    env = {"PYTHONPATH": str(CONFTEST.parent.parent), **{k: v for k, v in os.environ.items()
           if k not in ("GAMELAB_WORK_DIR", "GAMELAB_KEEP_AWAKE", "PYTEST_CURRENT_TEST", "PYTHONPATH")}}  # the conftest imports gamelab
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in (("conftest.py", conftest_text), ("test_a.py", TEST_A), ("test_b.py", TEST_B)):
            with open(Path(tmp) / name, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *extra, "."], cwd=tmp,
                           env=env, timeout=120, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout.splitlines()


def load_conftest(signal_module):
    """tests/conftest.py as a module of its own, built with `signal_module` in the place of `signal`."""
    spec = importlib.util.spec_from_file_location("conftest_under_test", CONFTEST)
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, {"signal": signal_module}):
        spec.loader.exec_module(mod)
    return mod


class ProcessState(unittest.TestCase):
    def test_with_the_conftest_no_leaking_test_reaches_the_next_one(self):
        code, lines = child_pytest(CONFTEST.read_text(encoding="utf-8"))
        self.assertEqual(code, 0, "\n".join(lines))
        self.assertTrue(lines[-1].startswith("6 passed"), "\n".join(lines))

    def test_without_the_conftest_the_same_files_fail(self):
        code, lines = child_pytest("", "-rf")
        self.assertEqual(code, 1, "\n".join(lines))
        failed = [line.split()[1] for line in lines if line.startswith("FAILED ")]
        self.assertIn("test_a.py::A1::test_2", failed)
        self.assertIn("test_a.py::A2::test_3", failed)

    def test_the_keep_awake_switch_is_off_in_this_process(self):
        if "PYTEST_CURRENT_TEST" not in os.environ:
            self.skipTest("not run by pytest: tests/conftest.py is not loaded")
        from tools import run_cost
        self.assertEqual(os.environ["GAMELAB_KEEP_AWAKE"], "0")
        self.assertEqual(run_cost.keep_awake_off(), "GAMELAB_KEEP_AWAKE=0")

    def test_a_handler_from_c_is_left_alone_and_a_platform_without_sighup_has_two_signals(self):
        def python_handler(_signum, _frame):
            pass
        current = {signal.SIGINT: None, signal.SIGTERM: python_handler}  # None: installed from C
        installed = []
        fake = types.SimpleNamespace(SIGINT=signal.SIGINT, SIGTERM=signal.SIGTERM, getsignal=current.get,
                                     signal=lambda s, h: installed.append((s, h)))
        conftest = load_conftest(fake)
        self.assertEqual(conftest._SIGNALS, (signal.SIGINT, signal.SIGTERM))
        snap = conftest._snapshot()
        current[signal.SIGINT] = current[signal.SIGTERM] = signal.SIG_IGN
        conftest._restore(snap)
        self.assertEqual(installed, [(signal.SIGTERM, python_handler)])


if __name__ == "__main__":
    unittest.main()
