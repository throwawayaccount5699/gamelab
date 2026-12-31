"""tests/__init__.py: no test reads the PC config of its machine, and none replaces the process that runs the tests.

On the PC itself (`here` in the config) scripts/pr_gate.py starts itself again with os.execv. A test that called its main()
there became a real gate, and the tests after it never reported (MEASURED on the PC: 42 tests of one file)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import tests  # noqa: E402

FILE, CASE, TEST = "test_session_scripts", "SessionScripts", "test_a_failing_coverage_fails_the_gate_and_no_tests_still_runs_it"
# Runs a test as `python ARGS` does, but a program that would take the place of this process ends it with exit 97: without
# the guard the test would start a real gate.
RUN = """
import os, runpy, sys
def replaced(*args):
    print("replaced by", args[0], flush=True)
    os._exit(97)
os.execv = os.execve = replaced
how, sys.argv = sys.argv[1], sys.argv[1:]
if how.endswith(".py"):
    sys.path[0] = os.path.dirname(how)
    runpy.run_path(how, run_name="__main__")
else:
    runpy.run_module(how, run_name="__main__", alter_sys=True)
"""


class GuardTest(unittest.TestCase):
    def test_a_test_of_the_gate_on_the_pc_itself_stays_a_test(self):
        """However it is started, with a config outside that says `here`."""
        ways = {"pytest": ["pytest", "-q", "-p", "no:cacheprovider", f"tests/{FILE}.py::{CASE}::{TEST}"],
                "unittest": ["unittest", f"tests.{FILE}.{CASE}.{TEST}"],
                "the file": [str(ROOT / "tests" / f"{FILE}.py"), f"{CASE}.{TEST}"]}
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp).resolve() / "pc.json"
            config.write_text(json.dumps({"here": True, "wsl_root": str(config.parent / "pcroot")}), encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTEST_CURRENT_TEST")}
            for way, args in ways.items():
                with self.subTest(way):
                    done = subprocess.run([sys.executable, "-c", RUN, *args], cwd=ROOT, timeout=120, text=True,
                                          env={**env, "GAMELAB_PC_CONFIG": str(config)}, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                    self.assertEqual(done.returncode, 0, done.stdout)
                    self.assertRegex(done.stdout, r"(?m)^(1 passed|Ran 1 test) ")

    def test_the_config_named_here_is_missing(self):
        self.assertEqual(os.environ["GAMELAB_PC_CONFIG"], str(tests.NO_PC_CONFIG))
        self.assertFalse(tests.NO_PC_CONFIG.parent.exists())

    def test_no_exec_takes_the_place_of_this_process(self):
        program = "/nonexistent/program"  # without the guard: FileNotFoundError
        for name, args in (("execv", (program, [program])), ("execve", (program, [program], {})), ("execl", (program, program)),
                           ("execvp", (program, [program])), ("execvpe", (program, [program], {}))):
            with self.subTest(name), self.assertRaisesRegex(AssertionError, "in place of the tests: /nonexistent/program"):
                getattr(os, name)(*args)

    @unittest.skipUnless(hasattr(os, "fork"), "no os.fork")
    def test_a_forked_child_may_exec(self):
        """tests/test_vault.py gives a command a terminal of its own so."""
        pid = os.fork()
        if not pid:
            try:
                os.execv(sys.executable, [sys.executable, "-I", "-S", "-c", "raise SystemExit(7)"])
            finally:
                os._exit(99)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 7)


if __name__ == "__main__":
    unittest.main()
