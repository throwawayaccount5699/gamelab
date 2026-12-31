"""scripts/q.py: quiet run with a log, an exit code and a tail (ENV-4). Runs small child Python programs."""
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import q  # noqa: E402
import tests  # noqa: E402,F401  (its guard, also when this file is run by itself)

PY = sys.executable


def run(args, logdir):
    out = io.StringIO()
    code = q.main(["q.py"] + args, logdir=logdir, out=out)
    return code, out.getvalue().splitlines()


class QTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.logs = Path(self._tmp.name) / "logs"

    def test_no_cmd_exits_2(self):
        self.assertEqual(run([], self.logs)[0], 2)
        self.assertEqual(run(["--tail", "1", "--"], self.logs)[0], 2)

    def test_bad_regex_exits_2(self):
        self.assertEqual(run(["--keep", "(", "--", PY, "-c", "pass"], self.logs)[0], 2)

    def test_command_not_found_exits_127(self):
        code, lines = run(["--", "no-such-program-q"], self.logs)
        self.assertEqual(code, 127)
        self.assertTrue(lines[-1].startswith("exit 127"))

    def test_tail_and_exit_code(self):
        code, lines = run(["--tail", "1", "--", PY, "-c", "print('a');print('b');raise SystemExit(3)"], self.logs)
        self.assertEqual(code, 3)
        self.assertEqual(lines[0], "b")
        self.assertTrue(lines[1].startswith("exit 3 in "))
        self.assertEqual(len(lines), 2)

    def test_tail_zero_prints_only_the_exit_line(self):
        code, lines = run(["--tail", "0", "--", PY, "-c", "print('a')"], self.logs)
        self.assertEqual((code, len(lines)), (0, 1))

    def test_keep_prints_matches_at_most_20(self):
        prog = "[print('hit', i) for i in range(30)]; print('other')"
        code, lines = run(["--keep", "^hit", "--", PY, "-c", prog], self.logs)
        self.assertEqual(len(lines), 22)
        self.assertEqual(lines[0], "hit 0")
        self.assertEqual(lines[20], "+10 matches not shown")

    def test_stderr_goes_to_the_log(self):
        code, lines = run(["--tail", "1", "--", PY, "-c", "import sys; sys.stderr.write('err\\n')"], self.logs)
        self.assertEqual(lines[0], "err")

    def test_non_utf8_output(self):
        prog = "import sys; sys.stdout.buffer.write(b'ok \\xff\\xfe\\n')"
        code, lines = run(["--tail", "1", "--", PY, "-c", prog], self.logs)
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith("ok "))

    def test_child_killed_by_signal(self):
        prog = "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"
        code, lines = run(["--", PY, "-c", prog], self.logs)
        self.assertEqual(code, 128 + signal.SIGKILL)

    def test_sigint_reaches_child_and_log_is_kept(self):
        # SIGINT is ignored in a process started from a background shell and inherited: restore the default in the child
        prog = "import signal, time; signal.signal(signal.SIGINT, signal.SIG_DFL); print('started', flush=True); time.sleep(60)"
        env = dict(os.environ, GAMELAB_WORK_DIR=self._tmp.name)
        p = subprocess.Popen([PY, str(ROOT / "scripts" / "q.py"), "--tail", "3", "--", PY, "-c", prog],
                             stdout=subprocess.PIPE, text=True, env=env)
        deadline = time.time() + 20
        logs = Path(self._tmp.name) / "logs"
        while time.time() < deadline and not any("started" in f.read_text() for f in logs.glob("*.log")):
            time.sleep(0.1)
        time.sleep(0.5)  # the child has printed: q.py's handler is long installed
        p.send_signal(signal.SIGINT)
        out, _ = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 128 + signal.SIGINT)
        self.assertEqual(len(list((Path(self._tmp.name) / "logs").glob("*.log"))), 1)
        self.assertIn("exit 130", out)

    def test_10mb_output_is_not_held_in_memory(self):
        prog = "import sys\nline = 'x' * 99 + '\\n'\nfor _ in range(100000): sys.stdout.write(line)"
        tracemalloc.start()
        try:
            code, lines = run(["--tail", "2", "--", PY, "-c", prog], self.logs)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(code, 0)
        log = next(self.logs.glob("*.log"))
        self.assertGreaterEqual(log.stat().st_size, 10_000_000)
        self.assertLess(peak, 2_000_000)

    def test_a_printed_line_is_capped_and_a_carriage_return_line_shows_its_last_piece(self):
        prog = ("import sys\nsys.stdout.write('x' * 5000 + '\\n')\n"
                "sys.stdout.write('10%\\r50%\\r100% done\\n')")
        code, lines = run(["--tail", "2", "--", PY, "-c", prog], self.logs)
        self.assertEqual(len(lines[0]), q.LINE_CAP)
        self.assertTrue(lines[0].endswith("..."))
        self.assertEqual(lines[1], "100% done")
        prog = "import sys\nsys.stdout.write('p' * 100000 + '\\r')"  # one huge unterminated progress line
        code, lines = run(["--tail", "1", "--", PY, "-c", prog], self.logs)
        self.assertLessEqual(len(lines[0]), q.LINE_CAP)

    def test_ctrl_c_to_the_group_reaches_the_command_once(self):
        # a terminal sends SIGINT to the whole foreground group: q.py forwards it, the command must not get it twice
        prog = ("import signal, time, sys\n"
                "def h(*a): print('got-int', flush=True)\n"
                "signal.signal(signal.SIGINT, h)\n"
                "print('started', flush=True)\n"
                "time.sleep(1.5)\n")
        env = dict(os.environ, GAMELAB_WORK_DIR=self._tmp.name)
        p = subprocess.Popen([PY, str(ROOT / "scripts" / "q.py"), "--tail", "10", "--", PY, "-c", prog],
                             stdout=subprocess.PIPE, text=True, env=env, start_new_session=True)
        logs = Path(self._tmp.name) / "logs"
        deadline = time.time() + 20
        while time.time() < deadline and not any("started" in f.read_text() for f in logs.glob("*.log")):
            time.sleep(0.1)
        time.sleep(0.3)
        os.killpg(p.pid, signal.SIGINT)
        out, _ = p.communicate(timeout=30)
        self.assertEqual(out.count("got-int"), 1)

    def test_keep_searches_the_full_text_and_shortens_only_what_is_printed(self):
        prog = "print('x' * 400 + 'NEEDLE'); print('other')"
        code, lines = run(["--keep", "NEEDLE", "--", PY, "-c", prog], self.logs)
        self.assertEqual(len(lines[0]), q.LINE_CAP)
        self.assertTrue(lines[0].endswith("..."))
        self.assertTrue(lines[1].startswith("exit 0"))

    def test_sighup_reaches_the_command_and_a_gone_command_does_not_raise(self):
        prog = ("import signal, time\nsignal.signal(signal.SIGHUP, lambda *a: (print('got-hup', flush=True), "
                "exit(0)))\nprint('started', flush=True)\ntime.sleep(30)\n")
        env = dict(os.environ, GAMELAB_WORK_DIR=self._tmp.name)
        p = subprocess.Popen([PY, str(ROOT / "scripts" / "q.py"), "--tail", "5", "--", PY, "-c", prog],
                             stdout=subprocess.PIPE, text=True, env=env)
        logs = Path(self._tmp.name) / "logs"
        deadline = time.time() + 20
        while time.time() < deadline and not any("started" in f.read_text() for f in logs.glob("*.log")):
            time.sleep(0.1)
        time.sleep(0.3)
        p.send_signal(signal.SIGHUP)
        out, _ = p.communicate(timeout=30)
        self.assertIn("got-hup", out)
        self.assertEqual(p.returncode, 0)

    def test_signalling_an_ended_command_may_raise_permission_error(self):
        import threading
        from unittest import mock

        def quiet(_signum, _frame):  # a SIGTERM that misses q's forwarder lands here, never on the default action
            pass
        old = signal.signal(signal.SIGTERM, quiet)
        self.addCleanup(signal.signal, signal.SIGTERM, old)
        over = threading.Event()

        def send_once_q_forwards():  # 10 ms steps, at most 10 s
            for _ in range(1000):
                if signal.getsignal(signal.SIGTERM) is not quiet:  # q has installed its forwarder
                    os.kill(os.getpid(), signal.SIGTERM)
                    return
                if over.wait(0.01):
                    return
        sender = threading.Thread(target=send_once_q_forwards, daemon=True)
        with mock.patch.object(q.os, "killpg", side_effect=PermissionError("ended")) as killpg:
            sender.start()
            try:
                code, lines = run(["--tail", "1", "--", PY, "-c", "import time; time.sleep(1.5); print('end')"], self.logs)
            finally:
                over.set()
                sender.join()  # it has ended before the cleanup puts the old handler back
        killpg.assert_called_once()
        self.assertEqual((code, lines[0]), (0, "end"))

    def test_two_runs_in_one_second_get_distinct_files(self):
        for _ in range(3):
            run(["--", PY, "-c", "pass"], self.logs)
        self.assertEqual(len(list(self.logs.glob("*.log"))), 3)

    def test_clash_gets_a_counter(self):
        self.logs.mkdir()
        a, fa = q.new_log(self.logs, "x")
        b, fb = q.new_log(self.logs, "x")
        fa.close(), fb.close()
        self.assertNotEqual(a, b)

    def test_log_folder_inside_repo_is_refused(self):
        code, lines = run(["--", PY, "-c", "pass"], ROOT / "docs" / "q-test-logs")
        self.assertEqual(code, 2)
        self.assertFalse((ROOT / "docs" / "q-test-logs").exists())


if __name__ == "__main__":
    unittest.main()
