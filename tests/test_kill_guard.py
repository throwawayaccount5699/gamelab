"""No test and no damaged run record makes this project signal process 1 or lower: on Linux os.killpg(1, s) is kill(-1),
which ends every process of the user (MEASURED once: a test's record of process 1 ended the whole session).

Every signal function here is a mock before anything could call it: no test of this file sends a signal."""
import json
import os
import re
import runpy
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import tests  # noqa: E402
import pc  # noqa: E402
import pc_remote  # noqa: E402

LOW = (1, 0, -1)
# A record of process 1 or lower as it stands in a test's text: in a document, as JSON in a string, set in a dict, in a pair,
# or as a keyword or a name. shortcut: a number that comes through a variable is not found; the guard still refuses its signal.
RECORD = re.compile(r"""(?:\\*["']pid\\*["']\s*(?::|,|\]\s*=(?!=))|\bpid\s*=(?!=))[\s(]*(?:-\s*\d|0*[01](?![\w.])|True\b|False\b)""")


SIGNALS = re.compile(r"\bos\.kill(?:pg)?\b|\bos, *[\"']kill(?:pg)?\b|\bfrom os import\b.*\bkill")
GUARD = re.compile(r"^(?:import tests|from tests(?:\.\w+)? import)\b", re.M)  # each of them runs tests/__init__.py


def unguarded(folder):
    """The test files below `folder` that name os.kill or os.killpg and do not load the guard when they are run by themselves."""
    return [str(path.relative_to(folder)) for path in sorted(folder.rglob("test_*.py"))
            if SIGNALS.search(text := path.read_text(encoding="utf-8")) and not GUARD.search(text)]


def records(folder):
    """`file:line` of every record of process 1 or lower in the test files below `folder`."""
    found = []
    for path in sorted(folder.rglob("*")):
        if path.suffix in (".py", ".json", ".jsonl"):
            text = path.read_text(encoding="utf-8")
            found += [f"{path.relative_to(folder)}:{text.count(chr(10), 0, m.start()) + 1}" for m in RECORD.finditer(text)]
    return found


class GuardTest(unittest.TestCase):
    def setUp(self):
        """tests/__init__.py loaded again, around mocks: `real` stands for the system's calls."""
        self.real = mock.Mock()
        for change in (mock.patch.dict(os.environ), mock.patch.multiple(
                os, kill=self.real.kill, killpg=self.real.killpg, execv=self.real.execv, execve=self.real.execve)):
            change.start()
            self.addCleanup(change.stop)
        runpy.run_path(tests.__file__)

    def test_a_low_number_never_reaches_the_real_call(self):
        for name in ("kill", "killpg"):
            for number in (*LOW, -7, True, "1", 7.0, None):
                for s in (signal.SIGKILL, 0):
                    with self.subTest(name, number=number, signal=s), \
                            self.assertRaisesRegex(AssertionError, re.escape(f"os.{name}({number!r}, ")):
                        getattr(os, name)(number, s)
        self.assertEqual(self.real.mock_calls, [])

    def test_the_number_of_a_child_reaches_it(self):
        started = subprocess.Popen([sys.executable, "-I", "-S", "-c", "pass"])
        self.addCleanup(started.wait)
        child = started.pid
        os.kill(child, signal.SIGKILL)
        os.killpg(child, 0)
        self.assertEqual(self.real.mock_calls, [mock.call.kill(child, signal.SIGKILL), mock.call.killpg(child, 0)])

    @unittest.skipUnless(hasattr(os, "fork"), "no os.fork")
    def test_a_forked_child_is_refused_too(self):
        pid = os.fork()
        if not pid:
            code = 1
            try:
                os.killpg(1, 0)
            except AssertionError:
                code = 7 if not self.real.mock_calls else 2
            finally:
                os._exit(code)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 7)


class DamagedRecordTest(unittest.TestCase):
    """scripts/pc_remote.py."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.sent = mock.Mock()
        for change in (mock.patch.multiple(os, kill=self.sent.kill, killpg=self.sent.killpg),
                       mock.patch.object(pc_remote, "GRACE", 0.01)):
            change.start()
            self.addCleanup(change.stop)

    def refused(self, number):
        return self.assertRaisesRegex(ValueError, f"process {re.escape(repr(number))}:")

    def test_stop(self):
        folder = self.root / "runs" / "smoke-1"
        folder.mkdir(parents=True)
        (folder / "ticket.json").write_text('{"kind": "search"}', encoding="utf-8")
        file = folder / "attempt-1.json"
        for number in (*LOW, True, "7"):
            for start in ("1", "another"):  # of a run that seems live, and of one that seems to have died
                text = json.dumps({"pid": number, "start": "1", "began": 1.0})
                file.write_text(text, encoding="utf-8")
                with self.subTest(number=number, start=start), mock.patch.object(pc_remote, "pid_start", return_value=start), \
                        mock.patch.object(pc_remote, "group_size", return_value=0), self.refused(number):
                    pc_remote.stop(self.root, {"name": "smoke-1"}, b"")
                self.assertEqual(file.read_text(encoding="utf-8"), text)  # not reported as stopped
        self.assertEqual(self.sent.mock_calls, [])

    def test_no_advice_of_pc_py_names_such_a_process(self):
        folder = self.root / "runs" / "smoke-1"
        folder.mkdir(parents=True)
        for number in LOW:
            for start in ("1", None):  # of a run that seems live, and of one whose leader seems gone
                (folder / "attempt-1.json").write_text(json.dumps({"pid": number, "start": "1", "began": 1.0}), encoding="utf-8")
                with self.subTest(number=number, start=start), mock.patch.object(pc_remote, "pid_start", return_value=start), \
                        mock.patch.object(pc, "unit_of", return_value=None):
                    with self.assertRaisesRegex(pc.PcError, "the record of smoke-1 cannot be read"):
                        pc.record_of(self.root, "smoke-1")
                    line = pc.by_hand(self.root, "smoke-1")
                    self.assertIn("the record of smoke-1 cannot be read", line)
                    self.assertNotRegex(line, r"-- --?\d|still live: |kill -?\d")
        self.assertEqual(self.sent.mock_calls, [])

    def test_end_group(self):
        for number in LOW:
            for size in (0, 3):
                with self.subTest(number=number, size=size), self.refused(number), \
                        mock.patch.object(pc_remote, "group_size", return_value=size):
                    pc_remote.end_group(number)
        self.assertEqual(self.sent.mock_calls, [])

    def test_end_strays(self):
        for number in LOW:
            with self.subTest(number=number), self.refused(number), \
                    mock.patch.object(pc_remote, "with_tmpdir", return_value=[number]):
                pc_remote.end_strays(self.root)
        self.assertEqual(self.sent.mock_calls, [])

    def test_every_signal_of_the_file_asks_first(self):
        calls = re.findall(r"\bos\.kill(?:pg)?\(.*", Path(pc_remote.__file__).read_text(encoding="utf-8"))
        self.assertTrue(calls)
        self.assertEqual([c for c in calls if not re.match(r"os\.kill(pg)?\(process_number\(", c)], [])


class LoadsTheGuardTest(unittest.TestCase):
    def test_every_test_file_that_may_signal_loads_the_guard(self):
        self.assertEqual(unguarded(ROOT / "tests"), [], "add `import tests`, as in tests/test_session_scripts.py")

    def test_the_search_finds_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            for n, (use, load) in enumerate((("os.kill(7, 9)", ""), ("(os.killpg if group else f)(7, 9)", ""), ("from os import getpid, kill", ""),
                                             ('patch.object(q.os, "killpg")', ""), ("os.kill(7, 9)", "# import tests"),
                                             ("os.kill(7, 9)", "import tests"), ("os.kill(7, 9)", "from tests.test_a import b"),
                                             ("os.killer", ""))):
                (Path(tmp) / f"test_{n}.py").write_text(f"{load}\n{use}\n", encoding="utf-8")
            self.assertEqual(unguarded(Path(tmp)), [f"test_{n}.py" for n in range(5)])


class RecordSearchTest(unittest.TestCase):
    def test_no_test_writes_a_record_of_process_1_or_lower(self):
        self.assertEqual(records(ROOT / "tests"), [], "use the number of a child that the test started itself")

    def test_the_search_finds_one(self):
        key = '"pid"'
        bad = (f"{{{key}: 1}}", f"{{{key}: -1, 'a': 2}}", f"{{{key}:0}}", f"record[{key}] = 1", "{'pid'" + ": 1}",
               '"{\\"pid\\"' + ': 1}"', f"{{{key}: True}}",
               f"{{{key}: (1)}}", f"({key}, 1)", f"rec.setdefault({key}, 1)", "note(pid" + "=1)", "write_state(a, pid" + "=0)",
               "rec.update(pid" + " = -1)", "    pid" + " = 1")
        good = (f"{{{key}: 17}}", f"{{{key}: child.pid}}", f"record[{key}] == 1", f"{{{key}: 1.5}}", f"{{{key}: None}}",
                f"({key}, 17)", "note(pid=None)", "note(pid=17)", "pid == 1", "pid = os.fork()", "old_pid = 1")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "sub").mkdir()
            (Path(tmp) / "sub" / "test_a.py").write_text("\n".join(good + bad), encoding="utf-8")
            self.assertEqual(records(Path(tmp)), [f"{Path('sub', 'test_a.py')}:{len(good) + n}" for n in range(1, len(bad) + 1)])


if __name__ == "__main__":
    unittest.main()
