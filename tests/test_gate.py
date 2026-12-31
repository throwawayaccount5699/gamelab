"""scripts/gate.py: the gate of a tree (ENV-11). The PC's gate and this machine's part are fakes; the tree is a temporary
git repository and the work folder a temporary one. Nothing here reaches the PC or runs a real gate."""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import gate  # noqa: E402
import pc  # noqa: E402
from tests import test_clean_streams as frames  # noqa: E402
from tests.test_history import _dead_pid  # noqa: E402

PR_GATE = """import json, os, sys
OPTION = "--after-pc", "--on-pc"
if __name__ == "__main__":
    ids = open(sys.argv[2], encoding="utf-8").read().splitlines()
    with open(os.environ["GATE_SAID"], "w", encoding="utf-8") as f:
        json.dump([sys.argv[0], sys.argv[1], sys.argv[3:], os.getcwd(), ids, sys.argv[2]], f)
    print("said by this machine's part")
    if "GATE_BATTLES" in os.environ:  # what gamelab.no_battle writes when it refuses a battle
        with open(os.environ["GAMELAB_NO_BATTLE"], "a", encoding="utf-8") as f:
            f.write(os.environ["GATE_BATTLES"])
    sys.exit(int(os.environ.get("GATE_EXIT", "0")))
"""
SKIPPED = ["tests/test_a.py::A::test_b", "tests/test_a.py::test_c[x y-\u00e9]"]
PASS = "gate: PASS; tests 5 of 5 ran and passed, 3 on the PC and 2 here"
NOT_HERE = "gate: FAIL; this machine's part did not pass"
CHANGED = "gate: FAIL; the inputs changed while the gate ran"
NO_RECORD = "gate: FAIL; the PC's pass was not recorded (its first lines say why, or the inputs changed meanwhile)"
SLOW_GATE = """import os, signal, sys, time
OPTION = "--after-pc"
folder = os.environ["GATE_SAID"] + ".d"
got = []
for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
    signal.signal(number, lambda n, frame: got.append(n))
os.makedirs(folder)
open(os.path.join(folder, str(os.getpid())), "w").close()
end = time.monotonic() + 60
while not got and time.monotonic() < end:
    time.sleep(0.02)
time.sleep(0.5)  # the parent has to wait for this
with open(os.environ["GATE_SAID"], "w") as f:
    f.write(repr([int(n) for n in got]))
"""


class GateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.work = self.tmp / "afk-work"
        (self.work / "modes").mkdir(parents=True)
        self.input = self.work / "modes" / "a.json"
        self.input.write_text("one", encoding="utf-8")
        env = mock.patch.dict(os.environ, {
            "GAMELAB_WORK_DIR": str(self.work), "GAMELAB_PC_CONFIG": str(self.tmp / "pc.json"),
            "GATE_SAID": str(self.tmp / "said.json"), "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com",
            "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"})
        env.start()
        self.addCleanup(env.stop)
        self.uv("exit 0")
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit({".gitignore": ".venv/\n", "scripts/pr_gate.py": PR_GATE,
                     **{f"gamelab/{f}.py": (ROOT / "gamelab" / f"{f}.py").read_text(encoding="utf-8")
                        for f in ("__init__", "no_battle", "luajit/__init__")}})
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.commit({"a.txt": "the item"})
        self.venv(self.tree)
        self.on_pc, self.here = [], []  # the calls of the two parts
        self.pc_code, self.here_code, self.skipped, self.recorded = 0, 0, SKIPPED, True

    def uv(self, body):
        """A `uv` before the real one on PATH; it notes its folder and arguments."""
        folder = self.tmp / "bin"
        folder.mkdir(exist_ok=True)
        (folder / "uv").write_text(f"#!/bin/sh\necho \"$(pwd -P) $*\" >> '{self.tmp}/uv.txt'\n{body}\n", encoding="utf-8")
        (folder / "uv").chmod(0o755)
        if str(folder) not in os.environ["PATH"].split(os.pathsep):
            os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"  # put back by the patch of os.environ

    def git(self, *args, tree=None):
        return subprocess.run(["git", "-C", str(tree or self.tree), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            (self.tree / name).parent.mkdir(parents=True, exist_ok=True)
            (self.tree / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def venv(self, tree):
        (tree / ".venv" / "bin").mkdir(parents=True)
        (tree / ".venv" / "bin" / "python").symlink_to(sys.executable)

    def key(self, tree=None):
        ids = [self.git("rev-parse", f"{ref}^{{tree}}", tree=tree) for ref in ("HEAD", "origin/main")]
        return pc.gate_key(*ids, pc.mac_manifest(pc.SCOPES["gate"])[0], pc.GATE_ARGUMENTS,
                           pc.SCOPES["gate"])

    def file(self, tree=None):
        return self.work / "pc-runs" / "records" / f"gate-{self.key(tree)}.json"

    def record(self, **changes):
        """A record as pc.note_gate() writes it."""
        file = self.file()
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({
            "key": self.key(), "run": f"gate-{len(self.on_pc)}", "day": "2026-12-24",
            "tree": self.git("rev-parse", "HEAD^{tree}"), "commit": self.git("rev-parse", "HEAD"),
            "base": self.git("rev-parse", "origin/main^{tree}"), "collected": 3 + len(self.skipped), "passed": 3,
            "skipped": self.skipped, "lines": ["compileall: PASS"], **changes}), encoding="utf-8")
        return file

    def fake_pc(self, argv):
        self.on_pc.append(argv)
        if self.pc_code == 0 and self.recorded:
            self.record()
        return self.pc_code

    def fake_here(self, top, ids):
        self.here.append((top, ids))
        return self.here_code

    def run_gate(self, *options, tree=None, **parts):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = gate.main(["--tree", str(tree or self.tree), *options],
                             **{"on_pc": self.fake_pc, "here": self.fake_here, **parts})
        return code, out.getvalue().splitlines()

    def refused(self, code, word, **k):
        got, lines = self.run_gate(**k)
        self.assertEqual((got, len(lines), self.on_pc, self.here), (code, 1, [], []), lines)
        self.assertIn(word, lines[0])

    def calls(self):
        return len(self.on_pc), len(self.here)

    def test_no_record_the_pc_first_then_here(self):
        order = []
        code, lines = self.run_gate(on_pc=lambda argv: order.append("pc") or self.fake_pc(argv),
                                    here=lambda *a: order.append("here") or self.fake_here(*a))
        self.assertEqual((code, lines, order), (0, [PASS], ["pc", "here"]))
        self.assertEqual(self.on_pc, [["pc.py", "gate", "--recorded", "--tree", str(self.tree)]])
        self.assertEqual(self.here, [(self.tree, SKIPPED)])

    def test_a_record_the_pc_is_not_asked(self):
        self.record(run="gate-7")
        tree = self.git("rev-parse", "HEAD^{tree}")[:12]
        self.assertEqual(self.run_gate(), (0, [f"PC: tree {tree} passed before as gate-7 (2026-12-24): 3 passed, "
                                               "2 skipped of 5 collected; not run again", PASS]))
        self.assertEqual(self.calls(), (0, 1))

    def test_again_asks_the_pc(self):
        self.record()
        self.assertEqual(self.run_gate("--again"), (0, [PASS]))
        self.assertEqual(self.calls(), (1, 1))

    def test_again_does_not_take_the_old_record_for_the_new_pass(self):
        self.record()
        self.recorded = False
        self.assertEqual(self.run_gate("--again"), (1, [NO_RECORD]))
        self.assertEqual(self.here, [])

    def test_after_a_failed_again_the_pc_is_asked(self):
        """The fetch of a gate that fails removes the older record of its key."""
        file = self.record()

        def fails(argv):
            file.unlink()
            self.pc_code = 1
            return self.fake_pc(argv)
        self.assertEqual(self.run_gate("--again", on_pc=fails), (1, []))
        self.pc_code = 0
        self.assertEqual(self.run_gate(), (0, [PASS]))
        self.assertEqual(self.calls(), (2, 1))

    def test_a_changed_file(self):
        self.record()
        (self.tree / "a.txt").write_text("changed", encoding="utf-8")
        self.refused(6, "changes that are not committed")

    def test_an_untracked_file(self):
        self.record()
        (self.tree / "new.txt").write_text("new", encoding="utf-8")
        self.refused(6, "changes that are not committed")

    def test_the_same_tree_under_another_commit(self):
        self.record()
        old = self.git("rev-parse", "HEAD")
        self.git("commit", "-q", "--amend", "-m", "another message")
        self.assertNotEqual(self.git("rev-parse", "HEAD"), old)
        self.assertEqual(self.run_gate()[0], 0)
        self.assertEqual(self.calls(), (0, 1))

    def test_an_input_changed_added_or_removed_is_a_miss(self):
        self.record()
        other = self.input.with_name("b.json")
        for n, change in enumerate((lambda: self.input.write_text("two", encoding="utf-8"),
                                    lambda: other.write_text("one", encoding="utf-8"), self.input.unlink), 1):
            change()
            self.assertEqual(self.run_gate(), (0, [PASS]))
            self.assertEqual(self.calls(), (n, n))

    def test_origin_main_at_another_tree_is_a_miss(self):
        self.record()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(self.run_gate(), (0, [PASS]))
        self.assertEqual(self.calls(), (1, 1))

    def test_no_origin_main(self):
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.refused(2, "git rev-parse failed")

    def test_the_pc_gate_did_not_pass(self):
        for code in (1, 3, 5, 6, 10, 12):
            self.pc_code = code
            got, lines = self.run_gate()
            self.assertEqual((got, lines), (code, [gate.LATER] if code == 3 else []))
            self.assertNotIn("pr_gate", "".join(lines))  # it can play battles on this machine
        self.assertEqual(self.here, [])

    def test_no_record_follows_the_pc_gate(self):
        self.recorded = False
        self.assertEqual(self.run_gate(), (1, [NO_RECORD]))
        self.assertEqual(self.calls(), (1, 0))

    def test_this_part_fails_and_the_next_call_runs_only_it(self):
        self.here_code = 1
        self.assertEqual(self.run_gate(), (1, [NOT_HERE]))
        self.assertTrue(self.file().is_file())
        self.here_code = 0
        code, lines = self.run_gate()
        self.assertEqual((code, lines[-1]), (0, PASS))
        self.assertIn("not run again", lines[0])
        self.assertEqual(self.calls(), (1, 2))

    def test_a_tree_that_changes_meanwhile_does_not_pass(self):
        def edit(top, ids):
            (top / "a.txt").write_text("edited", encoding="utf-8")
            return 0
        self.assertEqual(self.run_gate(here=edit), (1, ["gate: FAIL; the tree changed while the gate ran"]))

    def test_inputs_that_change_meanwhile_do_not_pass(self):
        def input_file(top, ids):
            self.input.write_text("another", encoding="utf-8")
            return 0

        def main_moved(top, ids):
            self.git("update-ref", "refs/remotes/origin/main", "HEAD")
            return 0

        def main_gone(top, ids):
            self.git("update-ref", "-d", "refs/remotes/origin/main")
            return 0
        for here in (input_file, main_moved, main_gone):
            self.assertEqual(self.run_gate(here=here), (1, [CHANGED]), here.__name__)

    def test_lines_skipped_on_the_pc_are_named(self):
        lines = ["compileall: PASS", "compileall 3.11: SKIPPED, no 3.11", "personal check: SKIPPED, left for the Mac",
                 "coverage: SKIPPED, no captures"]
        self.record(lines=lines)
        named = ["skipped on the PC: " + lines[1], "skipped on the PC: " + lines[3]]
        self.assertEqual(self.run_gate()[1][1:], [*named, PASS])
        self.here_code = 1
        self.assertEqual(self.run_gate()[1][1:], [*named, NOT_HERE])

    def test_a_link_that_pc_gate_refuses(self):
        self.record()
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "x.json").write_text("{}", encoding="utf-8")
        link = self.work / "frontier"
        link.symlink_to(outside)
        with mock.patch.object(pc.Inputs, "__init__", lambda s, *a: s.__dict__.update(
                left=pc.mac_manifest(pc.SCOPES["gate"])[1], send=[], pc_only=[])):
            with self.assertRaises(pc.PcError) as e:
                pc.in_step(None, pc.SCOPES["gate"])
            self.refused(e.exception.code, "(R10)")
            link.unlink()
            link.mkdir()  # a real folder: Path.glob() of Python 3.11 leaves out a dead link that is the pattern itself
            (link / "dead").symlink_to(self.work / "nowhere")  # pc.py lets this one pass
            self.assertTrue(pc.in_step(None, pc.SCOPES["gate"]).left)
        self.assertEqual(self.run_gate()[0], 0)
        self.assertEqual(self.calls(), (0, 1))

    def test_a_venv_that_is_not_as_the_lockfile_says(self):
        self.record()
        self.uv("exit 1")
        self.refused(6, "run uv sync")
        self.assertEqual((self.tmp / "uv.txt").read_text(encoding="utf-8"), f"{self.tree} sync --locked --check\n")

    def test_no_uv_on_path(self):
        self.record()
        with mock.patch.object(gate.shutil, "which", return_value=None):
            code, lines = self.run_gate()
        self.assertEqual((code, lines[0], lines[-1]),
                         (0, "uv is not on PATH: .venv is not compared with uv.lock", PASS))
        self.assertFalse((self.tmp / "uv.txt").exists())

    def signalled(self, number, group):
        """The whole command gets `number` during this machine's part, alone or as a terminal sends it."""
        said = self.tmp / f"said-{number}-{group}"
        command = [sys.executable, str(ROOT / "scripts" / "gate.py"), "--tree", str(self.tree)]

        def fresh():  # a caller in the background may ignore a signal, and a child inherits that
            for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
                signal.signal(s, signal.default_int_handler if s == signal.SIGINT else signal.SIG_DFL)
        done = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, process_group=0,
                                preexec_fn=fresh,
                                env={**os.environ, "GATE_SAID": str(said)})
        self.addCleanup(lambda: done.poll() is None and done.kill())
        folder, end = Path(f"{said}.d"), time.monotonic() + 60
        while not (folder.is_dir() and list(folder.iterdir())):
            self.assertLess(time.monotonic(), end, "this machine's part did not start")
            time.sleep(0.02)
        [child] = [int(p.name) for p in folder.iterdir()]
        (os.killpg if group else os.kill)(done.pid, number)
        out, err = done.communicate(timeout=60)
        self.assertEqual((done.returncode, err), (128 + number, ""))
        self.assertEqual(out.splitlines()[-1], f"gate: stopped by {signal.Signals(number).name}")
        self.assertEqual(said.read_text(encoding="utf-8"), repr([int(number)]))  # it got it once and ended by itself
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)

    def test_a_signal_during_this_machines_part(self):
        self.commit({"scripts/pr_gate.py": SLOW_GATE})
        self.record()
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
            self.signalled(number, group=False)

    def test_ctrl_c_of_a_terminal(self):
        self.commit({"scripts/pr_gate.py": SLOW_GATE})
        self.record()
        self.signalled(signal.SIGINT, group=True)

    def test_nothing_skipped_on_the_pc(self):
        self.skipped = []
        self.record()
        code, lines = self.run_gate()
        self.assertEqual((code, lines[-1]), (0, "gate: PASS; tests 3 of 3 ran and passed, 3 on the PC and 0 here"))
        self.assertEqual(self.here, [(self.tree, [])])

    def test_a_record_that_cannot_be_used_is_none(self):
        file = self.record()
        whole = json.loads(file.read_text(encoding="utf-8"))
        texts = ["", "not json", "[]", *(json.dumps({k: v for k, v in whole.items() if k != gone}) for gone in whole),
                 json.dumps({**whole, "passed": 2}), json.dumps({**whole, "skipped": [1, 2]})]
        for n, text in enumerate(texts, 1):
            file.write_text(text, encoding="utf-8")
            self.assertEqual(self.run_gate(), (0, [PASS]), text)
            self.assertEqual(self.calls(), (n, n), text)

    def test_another_worktree_runs_every_command_there(self):
        other = self.tmp / "other"
        self.git("worktree", "add", "-q", str(other), "-b", "other")
        self.venv(other)
        (self.tree / "a.txt").write_text("not committed", encoding="utf-8")  # the first tree does not matter
        self.assertEqual(self.run_gate(tree=other), (0, [PASS]))
        self.assertEqual((self.on_pc, self.here),
                         ([["pc.py", "gate", "--recorded", "--tree", str(other)]], [(other, SKIPPED)]))

    def test_a_worktree_without_a_venv(self):
        other = self.tmp / "other"
        self.git("worktree", "add", "-q", str(other), "-b", "other")
        self.refused(6, "no .venv", tree=other)

    def test_a_tree_whose_gate_lacks_the_option(self):
        self.commit({"scripts/pr_gate.py": "print('an older gate')\n"})
        self.refused(6, "has no --after-pc")

    def test_a_tree_without_the_guard(self):
        self.git("rm", "-q", "gamelab/no_battle.py")
        self.git("commit", "-q", "-m", "c")
        self.refused(6, "does not install gamelab/no_battle.py")

    def test_a_tree_that_has_the_guard_and_does_not_install_it(self):
        self.commit({"gamelab/__init__.py": "from gamelab import no_battle\n"})
        self.refused(6, "does not install gamelab/no_battle.py")

    def test_luajit_is_refused_with_its_name(self):
        with mock.patch.dict(os.environ, {"GAMELAB_SIM_ENGINE": "luajit"}):
            self.refused(2, "GAMELAB_SIM_ENGINE")

    def test_a_battle_refused_here_fails_the_gate(self):
        """Also when this machine's part ends with 0, because the test caught the error."""
        self.record()
        for own, code in (("0", 1), ("3", 3)):
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"GATE_BATTLES": "tests/a.py::A::b\ntests/c.py::d\ntests/a.py::A::b\n",
                                              "GATE_EXIT": own}), contextlib.redirect_stdout(out):
                self.assertEqual(gate.run_here(self.tree, SKIPPED), code)
            self.assertEqual(out.getvalue().splitlines(), [
                f"gate: {t} would play a battle here: it belongs on the PC" for t in ("tests/a.py::A::b", "tests/c.py::d")])
        with mock.patch.dict(os.environ, {"GATE_BATTLES": "tests/a.py::A::b\n"}):
            self.assertEqual(self.run_gate(here=gate.run_here)[1][-1], NOT_HERE)
        self.assertEqual(gate.run_here(self.tree, SKIPPED), 0)

    WHOLE = "gate: PASS; scripts/pr_gate.py --sim --base passed whole on this machine, which is the PC; "
    WHOLE_GATE = """import json, os, shlex, sys
OPTION = "--after-pc"
with open(os.environ["GATE_SAID"], "w", encoding="utf-8") as f:
    json.dump([sys.argv, os.getcwd(), os.environ.get("GAMELAB_NO_BATTLE")], f)
print("said by the gate")
if "GATE_TOUCHES" in os.environ:
    open(os.environ["GATE_TOUCHES"], "w").close()
[junit] = [w[11:] for w in shlex.split(os.environ["PYTEST_ADDOPTS"]) if w.startswith("--junitxml=")]
cases = ['<testcase classname="tests.test_a" name="test_ok"/>',
         '<testcase classname="tests.test_a" name="test_x"><skipped type="pytest.xfail" message="known"/></testcase>',
         *(f'<testcase classname="tests.test_a.A" name="test_{n}"><skipped type="pytest.skip" message="{why}"/></testcase>'
           for n, why in enumerate(json.loads(os.environ.get("GATE_SKIPS", "[]"))))]
if "GATE_NO_JUNIT" not in os.environ:
    with open(junit, "w", encoding="utf-8") as f:
        f.write(f"<testsuites><testsuite>{''.join(cases)}</testsuite></testsuites>")
sys.exit(int(os.environ.get("GATE_EXIT", "0")))
"""

    def this_is_the_pc(self, script=WHOLE_GATE, **more):
        self.commit({"scripts/pr_gate.py": script})
        (self.tmp / "pc.json").write_text(json.dumps({"here": True, "wsl_root": str(self.tmp / "pcroot"),
                                                      "wsl_python": sys.executable, **more}), encoding="utf-8")

    def whole(self, *options, **env):
        """The whole command as it is typed: its exit code and its lines."""
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "gate.py"), "--tree", str(self.tree), *options],
                              capture_output=True, text=True, cwd=self.tmp, env={**os.environ, **env})
        self.assertEqual(done.stderr, "")
        return done.returncode, done.stdout.splitlines()

    def test_on_the_pc_itself_the_whole_gate_runs_here(self):
        self.this_is_the_pc()
        no = "gate: FAIL; scripts/pr_gate.py did not pass; "
        for options, more, code, last in (([], {}, 0, self.WHOLE), (["--again"], {}, 0, self.WHOLE),
                                          ([], {"GATE_EXIT": "1"}, 1, no),
                                          ([], {"GATE_TOUCHES": str(self.tree / "new.txt")}, 1,
                                           "gate: FAIL; the tree changed while the gate ran; ")):
            self.assertEqual(self.whole(*options, GAMELAB_NO_BATTLE="/no/such", **more),
                             (code, ["said by the gate", last + "tests 2, 0 skipped"]))
            self.assertEqual(json.loads((self.tmp / "said.json").read_text(encoding="utf-8")),
                             [[str(self.tree / "scripts" / "pr_gate.py"), "--sim", "--base"], str(self.tree), None])
        self.refused(6, "changes that are not committed")
        self.assertFalse((self.work / "pc-runs").exists())

    def test_on_the_pc_itself_a_skipped_test_needs_a_reason_of_the_platform(self):
        self.this_is_the_pc()
        platform = ["Apple libm entry points", "needs macOS caffeinate", "no sandbox-exec", "Linux has processors to choose",
                    "the temporary file system is case-sensitive"]
        self.assertEqual(self.whole(GATE_SKIPS=json.dumps(platform)),
                         (0, ["said by the gate", self.WHOLE + "tests 7, 5 skipped"]))
        for why in ("no keys or Game.json", "node is not installed", "no sandbox-exec, no capture"):
            self.assertEqual(self.whole(GATE_SKIPS=json.dumps([platform[0], why])), (1, [
                "said by the gate", f"gate: skipped: tests/test_a.py::A::test_1: {why}",
                "gate: FAIL; 1 tests were skipped for a reason that is not the platform's; tests 4, 2 skipped"]))

    def test_on_the_pc_itself_a_test_file_without_a_collected_test(self):
        """It has no test in the junit file, so nothing else would tell. No reason in its text is taken."""
        self.this_is_the_pc()
        self.commit({"tests/test_a.py": "import pytest\nnp = pytest.import" + "orskip('sys')\ndef test_ok(): pass\n",  # it ran
                     "tests/helper.py": "x = 1\n"})
        self.assertEqual(self.whole(), (0, ["said by the gate", self.WHOLE + "tests 2, 0 skipped"]))
        for text in ("import pytest\npytest.skip('needs macOS caffeinate', allow_" + "module_level=True)\ndef test_x(): pass\n",
                     "from tests import checks\n\n\nclass Real(checks.Base):\n    pass\n", "x = 1\n"):
            self.commit({"tests/deep/test_b.py": text})
            self.assertEqual(self.whole(), (1, [
                "said by the gate", "gate: no test was collected: tests/deep/test_b.py",
                "gate: FAIL; 1 test files have no collected test; tests 2, 0 skipped"]))
        self.assertEqual(self.whole(GATE_SKIPS='["no capture"]')[1][-1],
                         "gate: FAIL; 1 tests were skipped for a reason that is not the platform's, 1 test files have no "
                         "collected test; tests 3, 1 skipped")

    def test_on_the_pc_itself_tests_that_were_not_counted(self):
        self.this_is_the_pc()
        self.assertEqual(self.whole(GATE_NO_JUNIT="1"),
                         (1, ["said by the gate", "gate: FAIL; the junit file of the tests is missing or cannot be read"]))

    def test_on_the_pc_itself_no_gate_starts_on_top_of_a_run(self):
        self.this_is_the_pc()
        run = self.tmp / "pcroot" / "runs" / "dura-1"
        run.mkdir(parents=True)
        ticket = {"name": "dura-1", "kind": "search", "after": None, "decided": None, "decided_on": None, "unchecked": False}
        (run / "ticket.json").write_text(json.dumps(ticket), encoding="utf-8")
        self.assertEqual(self.whole(), (5, ["gate: dura-1 is live or queued on the PC: no gate starts on top of it (R5); "
                                            "scripts/pc.py wait dura-1, then this command again"]))
        self.assertFalse((self.tmp / "said.json").exists())
        (run / "attempt-1.json").write_text(json.dumps({"pid": _dead_pid(), "start": "x", "exit": 0, "began": 1.0,
                                                        "ended": 2.0}), encoding="utf-8")
        self.assertEqual(self.whole()[0], 0)

    def test_on_the_pc_itself_a_signal_reaches_the_gate_once(self):
        self.this_is_the_pc(SLOW_GATE)
        self.signalled(signal.SIGTERM, group=False)
        self.signalled(signal.SIGINT, group=True)

    def test_here_and_ssh_is_no_usable_config(self):
        self.this_is_the_pc(ssh="someone@pc.example")
        code, lines = self.run_gate(on_pc=pc.main)
        self.assertEqual((code, self.here), (2, []), lines)
        self.assertIn("both `here` and `ssh`", lines[0])

    def test_no_pc_config(self):
        code, lines = self.run_gate(on_pc=pc.main)
        self.assertEqual((code, len(lines), lines[1]), (2, 2, "on this machine: scripts/pr_gate.py"), lines)
        self.assertIn("no PC config", lines[0])
        self.assertEqual(self.here, [])

    def test_a_stream_that_cannot_be_cleaned(self):
        self.record()
        stream = self.work / "captures" / "streams" / "cap-of-somebody" / "a_up.bin"
        stream.parent.mkdir(parents=True)
        whole = frames.stream(frames.frame(frames.aoi_login(), frames.REQUEST))
        stream.write_bytes(whole[:-1])
        code, lines = self.run_gate()
        self.assertEqual((code, len(lines), self.calls()), (6, 1, (0, 0)), lines)
        self.assertIn("gate: 1 streams cannot be cleaned", lines[0])
        self.assertIn("(R15)", lines[0])
        self.assertNotIn("somebody", lines[0])
        [log] = (self.work / "logs").glob("pc-*.log")
        self.assertIn("/cap-of-somebody/a_up.bin: ", log.read_text(encoding="utf-8"))
        stream.write_bytes(whole)
        self.assertEqual(self.run_gate(), (0, [PASS]))
        self.assertEqual(self.calls(), (1, 1))
        # another login token is no other input
        stream.write_bytes(frames.stream(frames.frame(frames.aoi_login(frames.TOKEN), frames.REQUEST)))
        self.assertEqual(self.run_gate()[0], 0)
        self.assertEqual(self.calls(), (1, 2))

    def test_no_work_folder_makes_none(self):
        missing = self.tmp / "gone" / "afk-work"
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(missing)}):
            self.refused(2, gate.HERE)
        self.assertFalse(missing.parent.exists())

    def test_the_key_is_the_one_of_pc_gate(self):
        """pc.do_gate() itself, up to its ticket: what asks the PC is replaced."""
        (self.tmp / "pc.json").write_text(json.dumps(
            {"ssh": "pc.example", "distro": "Distro-1", "user": "worker", "wsl_root": "/srv/root"}), encoding="utf-8")

        class Never(pc.Ssh):
            def call(self, verb, *a, **k):
                if verb in ("info", "runs"):
                    return {"runs": []}, b""
                raise AssertionError(f"the PC was asked: {verb}")
        files = pc.mac_manifest(pc.SCOPES["gate"])[0]
        inputs = mock.Mock(files=files, total=len(files))
        parts = {"next_name": "gate-1", "room": {}, "quiet": None, "in_step": inputs, "able": None, "mac_digests": {},
                 "collected": 5, "send_code": self.git("rev-parse", "HEAD")}
        with contextlib.ExitStack() as stack:
            for name, value in parts.items():
                stack.enter_context(mock.patch.object(pc, name, return_value=value))
            prepare = stack.enter_context(mock.patch.object(pc, "prepare", side_effect=pc.PcError("not begun")))
            code, lines = self.run_gate(on_pc=lambda argv: pc.main(argv, transport=Never))
        self.assertEqual((code, lines), (3, ["gate: not begun", gate.LATER]))
        ticket = prepare.call_args.args[1]
        self.assertEqual(ticket["arguments"], pc.GATE_ARGUMENTS)
        top, tree = gate.checked_tree(self.tree)
        self.assertEqual(gate.key_of(top, tree), ticket["key"])

    def test_this_machines_part_as_a_command(self):
        """The real run_here() with a made-up scripts/pr_gate.py, and the whole command as it is typed."""
        self.record()
        command = [sys.executable, str(ROOT / "scripts" / "gate.py"), "--tree", str(self.tree)]
        done = subprocess.run(command, capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.splitlines()[1:], ["said by this machine's part", PASS])
        script, option, rest, folder, ids, file = json.loads((self.tmp / "said.json").read_text(encoding="utf-8"))
        self.assertEqual((script, option, rest, folder, ids),
                         (str(self.tree / "scripts" / "pr_gate.py"), "--after-pc", ["--report"], str(self.tree), SKIPPED))
        self.assertFalse(Path(file).exists())
        done = subprocess.run(command, capture_output=True, text=True, cwd=self.tmp, env={**os.environ, "GATE_EXIT": "1"})
        self.assertEqual((done.returncode, done.stdout.splitlines()[-1]), (1, NOT_HERE))

    def test_bad_use(self):
        for options in (["--nothing"], ["--beside"], ["--after", "gate-3"]):  # the last two are pc.py gate's alone
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                self.run_gate(*options)
            self.assertEqual(e.exception.code, 2)
        self.refused(2, "git rev-parse failed", tree=self.tmp)


if __name__ == "__main__":
    unittest.main()
