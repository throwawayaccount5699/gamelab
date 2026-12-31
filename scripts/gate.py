"""The gate of a tree: the PC runs it once, and this machine runs only what the PC cannot (ENV-11).

Why: the whole gate is minutes of load on every processor, and the PC computes several times faster than this machine.
But the PC has neither the keys nor the private list, so a pass there leaves some tests and two checks for this
machine. And a pass stays valid until something it depends on changes, so each step, review and publish of one tree can
share it.

    .venv/bin/python scripts/gate.py                # the tree of this script
    .venv/bin/python scripts/gate.py --tree PATH    # another worktree; every command runs there
    .venv/bin/python scripts/gate.py --again        # ask the PC although this tree passed there before

1. The PC's part. scripts/pc.py keeps a record of each gate that passed there, under a key of the tree, origin/main's
   tree, the input files and the gate's arguments ("The record of a gate" in its docstring). With a record for this key
   nothing is started on the PC; without one `scripts/pc.py gate` runs, and its lines are printed. It gets --recorded:
   a gate whose pass could not be recorded is refused before it begins. Its options --beside and --after are not offered
   here for the same reason: files of another run may be on the PC then.
2. This machine's part, on every call, because what it reads cannot be listed in a key: `scripts/pr_gate.py --after-pc`
   with the tests that the PC skipped, the data check and the personal check with the private list. It has a process
   group of its own, so that a signal, a terminal's Ctrl-C too, reaches it exactly once: from here.
   SIGKILL cannot be passed on: it leaves this machine's part running.
   A test that would play a battle here fails and is named: battles belong on the PC (gamelab/no_battle.py).

On the PC itself (a config with `here`, scripts/pc.py) there is no second machine: `scripts/pr_gate.py --sim --base` runs
whole here, on every call, and nothing is recorded. `--again` changes nothing then. A skipped test runs nowhere else, so it
fails the gate unless its reason is in PLATFORM, and so does a test file without a collected test; the last line says how many skipped. While a run is queued or live there,
nothing begins (exit 5).

The last line is `gate: PASS; ...` only when both parts passed and the tree, origin/main and the inputs are still the
same. The lines that the PC skipped, which nothing makes up for here, are printed before it.

Exit codes: 0 both parts passed; 1 a part failed, the PC's pass was not recorded, or the inputs or the tree changed
meanwhile; 2 bad use, or no usable PC config; 6 the tree has changes, no .venv or one that is not as uv.lock says, or a
scripts/pr_gate.py without --after-pc, or whose gamelab does not install no_battle.py, or a link of the inputs
leads to what the PC cannot have; 128 + N signal N ended this machine's part. Any other code is that of `scripts/pc.py gate` (3 no answer, 4 refused, as when a pass
could not be recorded, 5 busy, 10 still running, 12 died or stopped). With 2 from there the last line names the gate that needs no PC; it is never started from
here, because it loads this machine for long and plays battles on it. With 3 it says to ask again.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import pc  # noqa: E402
import pc_remote  # noqa: E402
from gamelab import luajit, no_battle, paths  # noqa: E402

AFTER_PC = "--after-pc"
WHOLE = ["--sim", "--base"]  # the arguments of scripts/pr_gate.py on the PC itself
# Why a test may skip in the whole gate on the PC, word for word: the reasons that belong to the platform. Any other one, a
# game file or a capture that is not there above all, is a test that ran nowhere.
PLATFORM = ("Apple libm entry points", "needs macOS caffeinate", "no sandbox-exec", "Linux has processors to choose",
            "the temporary file system is case-sensitive")
FIELDS = {"key": str, "run": str, "day": str, "tree": str, "commit": str, "base": str, "collected": int, "passed": int,
          "skipped": list, "lines": list}
# Ends with 0 when importing gamelab puts the guard before every other import finder.
GUARDED = "import sys, gamelab; sys.exit(type(sys.meta_path[0]).__module__ != 'gamelab.no_battle')"
HERE = "on this machine: scripts/pr_gate.py"
LATER = "gate: the PC gave no answer; give the same command again when it does"


def say(line):
    print(line, flush=True)  # flushed: the commands started here print between these lines


def checked_tree(path):
    """The top folder of a clean tree that this command can work with, and its HEAD's tree id."""
    if os.environ.get(luajit.VARIABLE) == "luajit":
        raise pc.PcError(f"{luajit.VARIABLE}=luajit is set, and the record of a pass does not say which engine played: unset it", 2)
    top, commit = pc.clean_tree(path)
    script = top / "scripts" / "pr_gate.py"
    if not script.is_file() or f'"{AFTER_PC}"' not in script.read_text(encoding="utf-8"):
        raise pc.PcError(f"scripts/pr_gate.py of this tree has no {AFTER_PC}: bring the tree up to date with main", 6)
    if not (top / ".venv" / "bin" / "python").exists():
        raise pc.PcError("the tree has no .venv: run `uv sync` in it", 6)
    if subprocess.run([str(top / ".venv" / "bin" / "python"), "-B", "-c", GUARDED], cwd=top, stdin=subprocess.DEVNULL,
                      env={**os.environ, no_battle.VARIABLE: os.devnull}, capture_output=True).returncode:
        raise pc.PcError("`import gamelab` of this tree does not install gamelab/no_battle.py, so its tests could play "
                         "battles here: bring it up to date with main", 6)
    return top, pc.git(top, "rev-parse", "--verify", f"{commit}^{{tree}}")


def synced(top):
    """Refuse a .venv that is not as the tree's uv.lock says. Nothing is installed."""
    if not shutil.which("uv"):
        say("uv is not on PATH: .venv is not compared with uv.lock")
    elif subprocess.run(["uv", "sync", "--locked", "--check"], cwd=top, stdin=subprocess.DEVNULL,
                        capture_output=True).returncode:
        raise pc.PcError("the tree's .venv is not as uv.lock says: run uv sync", 6)


def key_of(top, tree):
    """The key of the PC's part as things are now. Links that pc.in_step() refuses (R10) are refused here too."""
    if not paths.work_dir().is_dir():  # pc.mac_manifest() would make the folder
        raise pc.PcError(f"there is no work folder, so no PC config; {HERE}", 2)
    base = pc.git(top, "rev-parse", "--verify", "origin/main^{tree}", code=2)
    patterns = pc.SCOPES["gate"]
    files, left = pc.mac_manifest(patterns)
    away = [f"{rel}: {why}" for rel, why in left if not why.startswith("cannot be followed")]
    if away:
        raise pc.PcError(f"{len(away)} links of the inputs lead to what the PC cannot have (R10), the first: {away[0]}", 6)
    return pc.gate_key(tree, base, files, pc.GATE_ARGUMENTS, patterns)


def read_record(key):
    """The record of the PC's pass for `key`; None when there is none or it is not whole."""
    file = paths.work_dir("pc-runs") / "records" / f"gate-{key}.json"
    try:
        record = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    whole = isinstance(record, dict) and all(isinstance(record.get(k), t) for k, t in FIELDS.items()) \
        and record["key"] == key and all(isinstance(i, str) for i in record["skipped"] + record["lines"]) \
        and record["passed"] + len(record["skipped"]) == record["collected"]
    return record if whole else None


def run_child(top, arguments, env):
    """scripts/pr_gate.py of the tree `top`; its output goes where this command's goes. Returns (its exit code, the
    signal that ended it or None). A signal is passed on once, and this returns when the child has ended."""
    child, early, got = None, False, []

    def pass_on(number, frame):
        nonlocal early
        if got:
            return
        got.append(number)
        if child is None:
            early = True
        else:
            child.send_signal(number)
    # One that is ignored (nohup) stays ignored, here and in the child.
    old = {s: signal.signal(s, pass_on) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
           if signal.getsignal(s) is not signal.SIG_IGN}
    try:
        child = subprocess.Popen([str(top / ".venv" / "bin" / "python"), str(top / "scripts" / "pr_gate.py"), *arguments],
                                 cwd=top, stdin=subprocess.DEVNULL, process_group=0, env=env)
        if early:
            child.send_signal(got[0])
        code = child.wait()
    finally:
        for number, handler in old.items():
            signal.signal(number, handler)
    return code, got[0] if got else None


def end_by(number):
    """End this command when signal `number` ended its child."""
    if number is not None:
        say(f"gate: stopped by {signal.Signals(number).name}")
        sys.exit(128 + number)


def run_here(top, ids):
    """This machine's part, in the tree `top`. Returns the exit code. A battle that no_battle refused makes it 1, whatever
    the test made of the error."""
    with tempfile.TemporaryDirectory(prefix="gate_") as tmp:
        file, battles = Path(tmp) / "after-pc.txt", Path(tmp) / "battles.txt"
        with open(file, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(f"{i}\n" for i in ids))
        code, number = run_child(top, [AFTER_PC, str(file), "--report"], {**os.environ, no_battle.VARIABLE: str(battles)})
        refused = battles.read_text(encoding="utf-8").splitlines() if battles.is_file() else []
    for test in dict.fromkeys(refused):
        say(f"gate: {test} would play a battle here: it belongs on the PC")
        code = code or 1
    end_by(number)
    return code


def uncollected(top, seen):
    """The test files without a test among `seen`, the files of the junit file: one that skipped as a whole, whatever
    reason its text gives, or one that lost its tests."""
    return [f for p in sorted((top / "tests").rglob("test_*.py")) if (f := p.relative_to(top).as_posix()) not in seen]


def run_whole(top):
    """The whole gate on the PC itself, which may play battles. Returns its exit code, how many tests its junit file has
    (None: it cannot be read), (id, reason) of each skipped one, and uncollected()."""
    env = {k: v for k, v in os.environ.items() if k != no_battle.VARIABLE}
    with tempfile.TemporaryDirectory(prefix="gate_") as tmp:
        junit = Path(tmp) / "junit.xml"  # scripts/pytest_parts.py merges its parts into it
        env["PYTEST_ADDOPTS"] = f"{env.get('PYTEST_ADDOPTS', '')} {shlex.quote(f'--junitxml={junit}')}".strip()
        code, number = run_child(top, WHOLE, env)
        end_by(number)
        try:
            cases = list(ElementTree.parse(junit).getroot().iter("testcase"))
        except (OSError, ElementTree.ParseError):
            return code, None, [], []
    skipped = [(pc.test_id(c), " ".join((s.get("message") or "").split())) for c in cases
               if (s := c.find("skipped")) is not None and s.get("type") != "pytest.xfail"]
    return code, len(cases), skipped, uncollected(top, {pc.test_id(c).partition("::")[0] for c in cases})


def nothing_runs(config):
    """R5, as `pc.py gate` asks it: no gate starts on top of a run that is queued or live."""
    far = pc.Here(config)
    if not Path(far.root, "runs").is_dir():  # there was no run yet
        return
    active = far.call("runs")[0]["active"]
    try:
        pc_remote.refuse_a_second_run(active, None, gate=True)
    except pc_remote.Refused as e:
        names = sorted(active)
        raise pc.PcError(f"{', '.join(names)} is live or queued on the PC: no gate starts on top of it (R5); "
                         f"scripts/pc.py wait {names[0]}, then this command again", e.code) from None


def whole_gate(top, tree, config):
    """The gate on the PC itself. Returns the exit code."""
    nothing_runs(config)
    code, tests, skipped, files = run_whole(top)
    what = changed(top, tree)
    bad = [(i, why) for i, why in skipped if why not in PLATFORM]
    for i, why in bad[:pc.NAMED]:
        say(f"gate: skipped: {i}: {why}")
    if len(bad) > pc.NAMED:
        say(f"gate: skipped: {len(bad) - pc.NAMED} more")
    if files:
        say(f"gate: no test was collected: {', '.join(files[:pc.NAMED])}{f' +{len(files) - pc.NAMED} more' if len(files) > pc.NAMED else ''}")
    count = f"; tests {tests}, {len(skipped)} skipped" if tests is not None else ""
    left = [f"{n} {text}" for n, text in ((len(bad), "tests were skipped for a reason that is not the platform's"),
                                         (len(files), "test files have no collected test")) if n]
    fault = f"{what} changed while the gate ran" if what else "scripts/pr_gate.py did not pass" if code else \
        "the junit file of the tests is missing or cannot be read" if tests is None else \
        ", ".join(left) or None
    if fault:
        say(f"gate: FAIL; {fault}{count}")
        return 1
    say(f"gate: PASS; scripts/pr_gate.py {' '.join(WHOLE)} passed whole on this machine, which is the PC{count}")
    return 0


def changed(top, tree, key=None):
    """What is no longer as it was when the gate began: "the tree", "the inputs" (origin/main is one), or None. Without
    `key` only the tree counts: the whole gate fetches origin/main itself."""
    try:
        if checked_tree(top)[1] != tree:
            return "the tree"
    except pc.PcError:
        return "the tree"
    try:
        return None if key is None or key_of(top, tree) == key else "the inputs"
    except pc.PcError:
        return "the inputs"


def gate(args, on_pc, here):
    top, tree = checked_tree(args.tree)
    synced(top)
    config = pc.here_config()
    if config:
        return whole_gate(top, tree, config)
    key = key_of(top, tree)
    before = read_record(key)
    if before and not args.again:
        record = before
        say(f"PC: tree {tree[:12]} passed before as {record['run']} ({record['day']}): {record['passed']} passed, "
            f"{len(record['skipped'])} skipped of {record['collected']} collected; not run again")
    else:
        code = on_pc(["pc.py", "gate", "--recorded", "--tree", str(top)])
        if code:
            if code in (2, 3):  # without an answer nothing is advised that could play battles on this machine
                say(HERE if code == 2 else LATER)
            return code
        record = read_record(key)
        if not record or (before and record["run"] == before["run"]):  # an old record is not this pass
            say("gate: FAIL; the PC's pass was not recorded (its first lines say why, or the inputs changed meanwhile)")
            return 1
    code = here(top, record["skipped"])
    for line in record["lines"]:
        if re.match(r"[^:]+: SKIPPED\b", line) and not line.startswith("personal check:"):  # that one runs here
            say(f"skipped on the PC: {line}")
    if code:
        say("gate: FAIL; this machine's part did not pass")
        return 1
    what = changed(top, tree, key)
    if what:
        say(f"gate: FAIL; {what} changed while the gate ran")
        return 1
    count = record["collected"]
    say(f"gate: PASS; tests {count} of {count} ran and passed, {record['passed']} on the PC and "
        f"{len(record['skipped'])} here")
    return 0


def main(argv=None, on_pc=pc.main, here=run_here):
    """`on_pc` and `here` run the two parts; the tests put their own there."""
    ap = argparse.ArgumentParser(prog="gate.py", description=__doc__.splitlines()[0])
    ap.add_argument("--tree", default=ROOT, help="the tree on this machine whose HEAD is checked (default: this one)")
    ap.add_argument("--again", action="store_true", help="run on the PC although this tree passed there before")
    try:
        return gate(ap.parse_args(argv), on_pc, here)
    except pc.PcError as e:
        say(f"gate: {e}")
        return e.code
    except paths.InsideRepoError as e:
        say(f"gate: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
