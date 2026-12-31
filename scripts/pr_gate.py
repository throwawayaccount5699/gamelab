"""Run every check a pull request must pass and print one pass/fail summary to paste into it.

Why: before each pull request an agent ran CI's three checks (AGENTS.md section 6) and, for simulator work, the
recorded battles on the branch and again on origin/main (AGENTS.md section 6, "before and after"), then read
pages of output to find the counts. This runs them all and prints only the result lines.

    .venv/bin/python scripts/pr_gate.py                # compileall (venv and Python 3.11), data and personal check, pytest
    .venv/bin/python scripts/pr_gate.py --jobs N       # at most N pytest processes at a time
    .venv/bin/python scripts/pr_gate.py --sim          # + tools.replay_all on the branch
    .venv/bin/python scripts/pr_gate.py --sim --base   # + the same on origin/main, for the before count
    .venv/bin/python scripts/pr_gate.py --report       # + three lines: branch, changed files, tests added (ENV-4)
    .venv/bin/python scripts/pr_gate.py --after-pc FILE  # only what a gate on the PC leaves for this machine (ENV-11)
    .venv/bin/python scripts/pr_gate.py --changed [REF]  # a step's check: the tests the change can affect, on the PC

Each result line is printed to stdout when its step ends. Lines that start with `now: ` go to stderr while it runs: which
step started, and how far the tests are.

The tests run in parts, several pytest processes at a time (scripts/pytest_parts.py, ENV-11), and every collected test
must report. A failing pytest line names the failing tests (`failed: path::name`, at most 8) and says how many did not
report, so a failure needs no second run.

--changed is a step's check and no gate. Its tests run on the PC (`scripts/pc.py test`, which sends the tree as it is,
with what is not committed), because a wide step took this machine 11 to 14 minutes a commit, MEASURED (3 runs). The
tests that the PC skipped, the ones that need this machine's files or macOS, then run here, and the line counts both. One
that fails alone runs again with its whole file (a test may need the ones before it), and that result counts.
When the PC gives no count (not reachable, no config, no room, a refusal, its time limit) every chosen test runs here
and the line says why. --here asks for that. When the change means every test, they run here too: `pc.py test` takes
chosen tests only.

On the PC itself (a config with `here`, scripts/pc.py) --changed runs every chosen test here, as with --here, and each call
starts itself once more under the cap of `scripts/pc.py threads`, which holds it like any run.

--after-pc runs the data check, the personal check and the tests whose ids are in FILE, one a line: the ones the PC
skipped. A test that is skipped here too ran nowhere, so it fails the line.

The second compileall runs under Python 3.11, the oldest version CI tests (.github/workflows/ci.yml), when uv
finds one installed. The venv is 3.12, which accepts f-strings that 3.11 rejects (a backslash or a reused quote
inside the braces): one such line failed CI on several stacked pull requests after it had
passed here. `ast.parse(..., feature_version=(3, 11))` on 3.12 accepts those lines, MEASURED (3 samples), so the
check needs the real interpreter. With no 3.11 found the line says SKIPPED with uv's reason and does not fail;
nothing is downloaded (`uv python install 3.11` installs one; scripts/setup_machine.sh does it on a new Mac).

The `personal check` line (scripts/check_personal.py, ENV-7) covers the tracked files and says whether this machine's
local list was used or the generic patterns only. In a tree without the script it says SKIPPED and does not pass.
--on-pc is passed by scripts/pc.py and by nobody else (ENV-8): the run-only PC holds account ids and by design no private
list. The check is started there all the same, and it ends with exit 3 before any pattern was compared, the generic ones
included. With --on-pc that line says `SKIPPED, left for the Mac` and does not fail the gate. A finding (exit 1) or an
error (exit 2) fails with the option as without it.

The `web ui` line (scripts/webui_build.py) says whether the React pages could be built. Without Node or the packages it fails,
with the reason that the skipped tests give too: every page of the site is drawn with them, so about half of the web tests skip.
On the PC it says SKIPPED instead, as those tests run on the Mac afterwards, where one skipped again fails.

The `coverage` line (tools.capture_coverage, PROTO-8) runs after pytest, with or without --no-tests, and fails the gate
when a capture frame has an unknown field; it says SKIPPED, and passes, when the captures or the request key are missing.

--sim replays every capture in the main work folder (beside the checkout) through tools.replay_all: each battle runs
on the script pack of its battle-server version (gamelab/packs.py), and a battle whose pack is missing is counted as
not played, against the total. --base extracts origin/main with `git archive` into a temporary folder outside the
repo and runs the same command there with the same work folder. Battle lines are not printed, only counts (no player
data). `deep D of E` in that line counts the battles equal in every number (SIM-19); it does not decide the gate.
"""
import argparse
import os
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts import pytest_parts  # noqa: E402
from scripts.pytest_parts import now  # noqa: E402
from tools import capture_coverage  # noqa: E402

PY = str(ROOT / ".venv" / "bin" / "python")
OLDEST = "3.11"  # the oldest Python in CI's matrix and in pyproject.toml's requires-python
SOURCES = ["gamelab", "tools", "tests", "scripts"]  # as CI
NEW_TEST = r"^\+\s*(?:async\s+)?def test_"  # an added test function in a `git diff -U0`
PC_COUNT = re.compile(r"^tests on the PC: (?:nothing ran: )?(\d+) passed, (\d+) skipped, (\d+) failed of (\d+) in (\d+) s",
                      re.M)


def run_tests(jobs):
    """Every test, in parts."""
    result = pytest_parts.run(jobs=jobs, python=PY, cwd=ROOT, say=now)
    return result.ok, f"pytest: {'PASS' if result.ok else 'FAIL'} {pytest_parts.line(result)}"


def pc_tests(tests):
    """`tests` on the PC, through scripts/pc.py test: ((passed, skipped, failed, total, seconds), the ids that failed, the
    ids left for this machine), or (None, why there is no count, []). The command is its own process: it ends itself at
    its time limit, and nothing of it is loaded in a tree that has not got it. A count is used only when it is whole and
    every skipped test has its id: an id that was lost would be a test that ran nowhere."""
    if not (ROOT / "scripts" / "pc.py").is_file():
        return None, "this tree has no scripts/pc.py", []
    now(f"tests on the PC started: {len(tests)} test files")

    def ended(number, frame):  # subprocess.run ends its child when an exception passes through it, not at a signal
        raise SystemExit(128 + number)
    before = signal.signal(signal.SIGTERM, ended)
    try:
        p = subprocess.run([PY, "scripts/pc.py", "test", "--tree", str(ROOT), *tests], cwd=ROOT, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace")
    finally:
        signal.signal(signal.SIGTERM, before)
    lines = (p.stdout + p.stderr).strip().splitlines()
    for text in lines:
        now(text)
    count = PC_COUNT.search(p.stdout)
    if not count:
        return None, f"exit {p.returncode}: {lines[-1] if lines else 'no output'}", []
    passed, skipped, failed, total, seconds = map(int, count.groups())
    left = []
    if skipped:
        from scripts import pc
        try:
            left = pc.skipped_ids(ROOT).read_text(encoding="utf-8").split("\n")[:-1]
        except OSError:
            return None, "the PC skipped tests and their ids could not be read here", []
    if not passed and not failed:
        return None, "the PC ran none of them", []
    if passed + skipped + failed != total or (p.returncode and not failed) or len(set(left)) != skipped:
        return None, f"exit {p.returncode} and a count that cannot be used: {count[0]}; {len(left)} ids of skipped tests", []
    return (passed, skipped, failed, total, seconds), re.findall(r"^failed: (\S+::.*)$", p.stdout, re.M), left


def on_the_pc():
    """(scripts/pc.py, its config) when this machine is the PC itself (`here`), else (None, None)."""
    if not (ROOT / "scripts" / "pc.py").is_file():
        return None, None
    try:
        from scripts import pc
        config = pc.here_config()
    except Exception:  # code of the tree that cannot be loaded, or a bad work folder: the lines of the gate name it
        return None, None
    return (pc, config) if config else (None, None)


def files_of(ids):
    return sorted({i.partition("::")[0] for i in ids})


def states(result):
    """{id: failed | skipped | missing | passed} of a run."""
    found = dict.fromkeys(result.collected, "passed")
    for state in ("skipped", "failed", "missing"):
        found.update(dict.fromkeys(getattr(result, state), state))
    return found


def split_line(counts, bad, left, here, again=None):
    """(ok, the counts of a run that the PC and this machine share). `here` is the Result of the `left` tests, run by
    their ids, or None. `again` is the Result of the whole files of the ones that failed so, or None: a test may need
    the ones before it in its file (MEASURED: 27 of 91 left tests failed alone and passed with their file), and what a
    test does with its file is what a run of every test here would show. Another test of such a file that fails here,
    though it passed on the PC, fails the step and is named."""
    passed, skipped, failed, total, seconds = counts
    text, more = f"on the PC {total - len(left)} in {seconds} s", []
    if here is not None:
        found, mine, spent = states(here), set(left), here.seconds
        if again is not None:
            found.update(states(again))
            more, spent = [i for i in again.failed if i not in mine], spent + again.seconds
        lost = [i for i in left if found.get(i, "missing") == "missing"]
        error = here.error or (again.error if again is not None else None)
        if lost or error:
            return False, (f"{len(lost)} of {len(left)} tests left by the PC did not report here: "
                           f"{pytest_parts.line(here if again is None or here.error else again)}"
                           + (f"; failed on the PC: {pytest_parts.named(bad, 8)}" if bad else ""))
        failed_here, still = [i for i in left if found[i] == "failed"], [i for i in left if found[i] == "skipped"]
        passed, failed = passed + len(left) - len(failed_here) - len(still), failed + len(failed_here)
        skipped, bad = skipped - len(left) + len(still), [*bad, *failed_here, *more]
        text += f", here {len(left)} left by the PC in {round(spent)} s"
        if again is not None:
            text += f", {len(here.failed)} of them again with their {len(files_of(here.failed))} files"
    detail = f"{passed} passed, {skipped} skipped, {failed} failed of {total}; {text}"
    if more:
        detail += f"; {len(more)} more failed here that passed on the PC"
    if bad:
        detail += f"; failed: {pytest_parts.named(bad, 8)}"
    return bool(passed) and not failed and not more, detail


SKIPS_ITSELF = re.compile(r"allow_module_level|importorskip|^raise\s+(?:\w+\.)?SkipTest", re.M)


def skips_itself(tests):
    """The test files that may skip themselves as a whole: such a file is in no count of the PC and has no id to run here."""
    found = []
    for name in tests:
        try:
            if SKIPS_ITSELF.search((ROOT / name).read_text(encoding="utf-8", errors="replace")):
                found.append(name)
        except OSError:
            pass
    return found


def run_changed(base, jobs, here=False, is_pc=False):
    """The tests that the change since `base` can affect (scripts/affected.py). A step's check, never the gate of a tree:
    its line says `changed only` and `no gate`, so that it cannot pass for the line of every test. They run on the PC,
    and here what the PC skipped; all of them here with `here`, when this machine is the PC (`is_pc`), or when the PC gives
    no count.
    scripts/affected.py is loaded here and not at the top: the PC runs this file's compile lines in trees that have this
    file alone (scripts/pc_remote.py COMPILE)."""
    from scripts import affected
    try:
        tests, everything, _, changed, source, graph = affected.select(ROOT, base or None)
    except RuntimeError as e:
        return False, f"pytest (changed only): FAIL {e}"
    if everything:
        ok, line = run_tests(jobs)
        return ok, f"{line}; every test, because {everything} changed"
    if not tests:
        return True, (f"pytest (changed only): PASS 0 of {len(graph.tests)} test files: no test reads the "
                      f"{len(changed)} changed files, {source}; no gate")
    end = f"{len(tests)} of {len(graph.tests)} test files, {source}; no gate"
    here = here or is_pc
    whole = [] if here else skips_itself(tests)
    counts, bad, left = (None, "--here", []) if here else \
        (None, f"a file may skip itself as a whole: {pytest_parts.named(whole, 3)}", []) if whole else pc_tests(tests)
    if counts is None:
        result = pytest_parts.run(args=tests, jobs=jobs, python=PY, cwd=ROOT, say=now)
        return result.ok, (f"pytest (changed only): {'PASS' if result.ok else 'FAIL'} {pytest_parts.line(result)}; "
                           f"all here, {'this machine is the PC' if is_pc else f'not on the PC ({bad})'}; {end}")
    mine = pytest_parts.run(ids=left, jobs=jobs, python=PY, cwd=ROOT, say=now) if left else None
    again = None
    if mine is not None and mine.failed and not mine.error:  # alone they fail: with their files, as a run of every test has them
        again = pytest_parts.run(args=files_of(mine.failed), jobs=jobs, python=PY, cwd=ROOT, say=now)
    ok, detail = split_line(counts, bad, left, mine, again)
    return ok, f"pytest (changed only): {'PASS' if ok else 'FAIL'} {detail}; {end}"


def run_left(ids, jobs):
    """The tests the PC skipped. One that is skipped here too ran nowhere, which is a failure."""
    if not ids:
        return True, "pytest: PASS 0 tests left by the PC"
    result = pytest_parts.run(ids=ids, jobs=jobs, python=PY, cwd=ROOT, say=now)
    ok = result.ok and not result.skipped
    detail = re.sub(r"^(\d+ passed), \d+ skipped, \d+ failed of (\d+) in ", r"\1 of \2 left by the PC in ",
                    pytest_parts.line(result))
    if result.skipped:
        detail += f"; skipped here too: {pytest_parts.named(result.skipped, 8)}"
    return ok, f"pytest: {'PASS' if ok else 'FAIL'} {detail}"


def git(*args, cwd=ROOT):
    """(returncode, stdout) of a git command."""
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


def count_lines(rel):
    """Lines of an untracked file (0 when it cannot be read as text)."""
    try:
        return len((ROOT / rel).read_text(encoding="utf-8").splitlines())
    except (OSError, UnicodeDecodeError):
        return 0


def report_lines(git=git, read=count_lines, read_text=None):
    """The three ENV-4 report lines: branch, changed files, tests added. Untracked files count in all three
    (a new file is changed, its lines are added). `git`, `read` and `read_text` are injectable for tests."""
    rc, branch = git("branch", "--show-current")
    if not branch:
        branch = f"(detached {git('rev-parse', '--short', 'HEAD')[1] or '?'})"
    unc = len(git("status", "--porcelain", "--untracked-files=all")[1].splitlines())
    untracked = [n for n in git("ls-files", "--others", "--exclude-standard")[1].splitlines() if n]
    rc, base = git("merge-base", "origin/main", "HEAD")
    if rc or not base:
        ahead, diff_base = "? ahead (no origin/main)", None
    else:
        ahead, diff_base = f"{git('rev-list', '--count', f'{base}..HEAD')[1]} ahead of origin/main", base
    lines = [f"branch: {branch}, {ahead}, {unc} uncommitted"]
    if diff_base is None:
        lines += ["changed: ? files (no origin/main)", "tests added: ?"]
        return lines
    names, add, dele = [], 0, 0
    for row in git("diff", "--numstat", diff_base)[1].splitlines():
        a, d, name = row.split("\t", 2)
        add += int(a) if a.isdigit() else 0
        dele += int(d) if d.isdigit() else 0
        names.append(name)
    for name in untracked:
        add += read(name)
        names.append(name)
    shown = ", ".join(names[:8]) + (f" +{len(names) - 8} more" if len(names) > 8 else "")
    lines.append(f"changed: {len(names)} files (+{add} -{dele})" + (f": {shown}" if names else ""))
    patch = git("diff", "-U0", diff_base, "--", "tests")[1]
    added = len(re.findall(NEW_TEST, patch, re.M))
    for name in untracked:  # a new test file adds every test it holds
        if name.startswith("tests/"):
            text = read_text(name) if read_text else (ROOT / name).read_text(encoding="utf-8", errors="replace")
            added += len(re.findall(r"^\s*(?:async\s+)?def test_", text, re.M))
    lines.append(f"tests added: {added}")
    return lines


def step(name, cmd, cwd=ROOT, env=None, pick=None, skipped=None):
    """Run cmd; return (ok, one-line result). pick(stdout) chooses the line(s) to keep. `skipped`: {exit code: why it is no
    failure here}, which reads SKIPPED."""
    now(f"{name} started")
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    out = (p.stdout + p.stderr).strip()
    if p.returncode < 0:  # ended by a signal (a pkill, a timeout): say so instead of quoting the last output line
        try:
            sig = signal.Signals(-p.returncode).name
        except ValueError:
            sig = f"signal {-p.returncode}"
        return False, f"{name}: FAIL killed by {sig}"
    if skipped and p.returncode in skipped:
        return True, f"{name}: SKIPPED, {skipped[p.returncode]}"
    if pick:
        detail = pick(out)
    else:
        detail = out.splitlines()[-1] if out else ""
    if p.returncode and not detail:
        detail = f"exit {p.returncode}"
    return p.returncode == 0, f"{name}: {'PASS' if p.returncode == 0 else 'FAIL'} {detail}".rstrip()


def oldest_python():
    """(path, "") for an installed Python OLDEST, or (None, why not). uv only looks: it never downloads one here.

    Run from ROOT so the project's uv settings apply wherever the gate was started."""
    try:
        p = subprocess.run(["uv", "python", "find", "--no-python-downloads", OLDEST], cwd=ROOT, capture_output=True,
                           text=True, timeout=120)
    except FileNotFoundError:
        return None, "uv is not on PATH"
    except subprocess.TimeoutExpired:
        return None, "uv python find timed out"
    path = p.stdout.strip()
    if p.returncode == 0 and path:
        return path, ""
    return None, (p.stderr.strip().splitlines() or [f"uv python find: exit {p.returncode}"])[-1]  # uv's own reason


def compile_oldest(paths=SOURCES, cwd=ROOT):
    """compileall under Python OLDEST; a SKIPPED line that passes when none is found (CI still runs it)."""
    py, why = oldest_python()
    if py is None:
        return True, f"compileall {OLDEST}: SKIPPED, {why} (uv python install {OLDEST}; CI runs it)"
    return step(f"compileall {OLDEST}", [py, "-m", "compileall", "-q", *paths], cwd=cwd)


def personal_detail(out):
    """The count line of scripts/check_personal.py and which patterns it had; the hits themselves stay in its output."""
    count = re.search(r"^personal check: (.*)$", out, re.M)
    if not count:
        return out.splitlines()[-1] if out else ""
    generic = re.search(r"^local list: none$", out, re.M)
    return f"{count.group(1)} ({'generic patterns only' if generic else 'with the local list'})"


def personal_check(cwd=ROOT, on_pc=False):
    """The personal check of the tree at `cwd`; a tree older than the script (`--base`) reads SKIPPED, never PASS. `on_pc`:
    the check is started all the same; where it ends with exit 3 no pattern was compared, the generic ones included, and
    that is left for the Mac."""
    if not (Path(cwd) / "scripts" / "check_personal.py").is_file():
        return False, "personal check: SKIPPED, no scripts/check_personal.py in this tree"
    return step("personal check", ["python3", "-I", "scripts/check_personal.py"], cwd=cwd, pick=personal_detail,
                skipped={3: "left for the Mac"} if on_pc else None)


def web_ui(cwd=ROOT, on_pc=False):
    """The React bundle, built when a source changed, before the tests that draw pages with it start side by side. Without Node
    or its packages those tests skip (tests/conftest.py), so the line fails: a run without them is no pass.
    `on_pc`: they are left for the Mac (`--after-pc`), which fails for one it cannot run either."""
    if not (Path(cwd) / "scripts" / "webui_build.py").is_file():
        return True, "web ui: SKIPPED, no scripts/webui_build.py in this tree"
    now("web ui started")
    p = subprocess.run([PY, "scripts/webui_build.py"], cwd=cwd, capture_output=True, text=True)
    detail = (p.stdout + p.stderr).strip().removeprefix("webui: ")
    if p.returncode == 3 and on_pc:
        return True, f"web ui: SKIPPED, the tests that draw a page are left for the Mac: {detail}"
    if p.returncode == 3:
        return False, f"web ui: FAIL, every test that draws a page skips: {detail}"
    return p.returncode == 0, f"web ui: {'PASS' if p.returncode == 0 else 'FAIL'} {detail}"


def coverage_line(out):
    """'gate 5,603 of 5,603, aoi 1,220 of 1,220, rows seen ..., catalog: ...' from the command's output lines."""
    parts = []
    for label in ("gate", "aoi"):
        m = re.search(rf"^{label}: \d+ connections, ([\d,]+ of [\d,]+) frames", out, re.M)
        parts.append(f"{label} {m.group(1)}" if m else f"{label} ?")
    parts += re.findall(r"^(rows seen: .*|catalog: .*)$", out, re.M)
    return ", ".join(parts)


def coverage():
    """The capture coverage run; a SKIPPED line that passes when the captures, the request key or the schema sets are missing."""
    missing = capture_coverage.skip_reasons()   # the main work folder, as the tool reads it
    if missing:
        return True, f"coverage: SKIPPED, {' and '.join(missing)}"
    return step("coverage", [PY, "-m", "tools.capture_coverage"], pick=coverage_line)


def replay_counts(out):
    """The total and the current battle-server version's count, e.g.
    '9 of 30 exact, deep 9 of 30 (current 200008: 8 of 12)'; no deep part when the output has no such line."""
    total = re.search(r"(\d+ of \d+) recorded battles reproduce exactly", out)
    cur = re.search(r"current (\d+)", out)
    cur_n = cur and re.search(rf"^\s*{cur.group(1)}: (\d+ of \d+)", out, re.M)
    if not total:
        return out.splitlines()[-1] if out else ""
    deep = re.search(r"^(\d+ of \d+) recorded battles equal in every number", out, re.M)
    line = f"{total.group(1)} exact" + (f", deep {deep.group(1)}" if deep else "") + (
        f" (current {cur.group(1)}: {cur_n.group(1)})" if cur_n else "")
    miss = re.search(r"^played \d+ of \d+ enumerated battles; not played (\d+) \((no pack: .*)\)$", out, re.M)
    return line + (f"; {miss.group(1)} not played ({miss.group(2)})" if miss else "")


def replay(cwd, work):
    return step("replay_battles", [PY, "-m", "tools.replay_all", "--work", str(work)], cwd=cwd, pick=replay_counts)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sim", action="store_true", help="also replay the recorded battles")
    ap.add_argument("--base", action="store_true", help="with --sim: also replay on origin/main")
    ap.add_argument("--report", action="store_true", help="also print the branch, changed-files and tests-added lines")
    ap.add_argument("--no-tests", action="store_true", help="skip pytest: a step's check, or a quick recount with --sim")
    ap.add_argument("--on-pc", action="store_true", help="only scripts/pc.py passes this: the personal check is started "
                    "all the same, but where it ends with exit 3 (no private list) no pattern was compared, the generic "
                    "ones included, and it is left for the Mac")
    ap.add_argument("--jobs", type=pytest_parts.job_count, metavar="N", default=pytest_parts.default_jobs(),
                    help="pytest processes at a time (default here: %(default)s)")
    ap.add_argument("--after-pc", metavar="FILE", help="only the data check, the personal check and the tests whose ids are "
                    "in FILE, one a line: what a gate on the PC leaves for this machine")
    ap.add_argument("--changed", nargs="?", const="", metavar="REF", help="a step's check, no gate: only the tests that "
                    "the change since REF can affect (default: the merge base with origin/main), what is not committed "
                    "included (scripts/affected.py)")
    ap.add_argument("--here", action="store_true", help="with --changed: every chosen test on this machine, none on the PC")
    a = ap.parse_args(argv)
    if a.here and a.changed is None:
        ap.error("--here goes with --changed only")
    if a.changed is not None and (a.no_tests or a.on_pc or a.after_pc is not None):
        ap.error("--changed does not go with --no-tests, --on-pc or --after-pc")
    left = None
    if a.after_pc is not None:
        if a.sim or a.base or a.no_tests or a.on_pc:
            ap.error("--after-pc goes with --jobs and --report only")
        try:
            text = Path(a.after_pc).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            ap.error(f"--after-pc: cannot read the file: {e}")
        left = list(dict.fromkeys(x for x in text.splitlines() if x.strip()))

    pc, config = on_the_pc()
    if pc and pc.ROOT_OPTION not in sys._xoptions:  # else this is the second start
        try:
            line = pc.capped(config, [PY, str(Path(__file__).resolve()), *(sys.argv[1:] if argv is None else argv)])
        except pc.PcError as e:
            ap.error(pc.Here(config).scrub(str(e)))
        os.execv(line[0], line)
    oks = []

    def done(result):
        ok, line = result
        print(line)
        sys.stdout.flush()  # the PC's log is a file: the line must be there when the step ends
        oks.append(ok)

    if left is None:
        done(step("compileall", [PY, "-m", "compileall", "-q", *SOURCES]))
        done(compile_oldest())
    done(step("data check", ["python3", "-I", "scripts/check_no_game_data.py"]))
    done(personal_check(on_pc=a.on_pc))
    if left is not None:
        done(run_left(left, a.jobs))
    else:
        done(web_ui(on_pc=a.on_pc))
        if a.changed is not None:
            done(run_changed(a.changed, a.jobs, a.here, bool(pc)))
        elif not a.no_tests:
            done(run_tests(a.jobs))
        done(coverage())

    if a.sim:
        work = capture_coverage.main_work()
        if not Path(work).is_dir():
            done((False, "replay_battles: SKIPPED, no work folder beside the checkout"))
        else:
            ok, line = replay(ROOT, work)
            done((ok, line.replace("replay_battles", "replay_battles (branch)", 1)))
            fetch = a.base and subprocess.run(["git", "fetch", "-q", "origin"], cwd=ROOT, capture_output=True,
                                              text=True)
            if fetch and fetch.returncode:  # a stale origin/main would give a wrong "before" count
                done((False, f"replay_battles (origin/main): SKIPPED, git fetch failed: "
                             f"{(fetch.stderr.strip().splitlines() or [f'exit {fetch.returncode}'])[0]}"))  # one line
            elif a.base:
                with tempfile.TemporaryDirectory(prefix="pr_gate_base_") as tmp:
                    tar = Path(tmp) / "base.tar"
                    subprocess.run(["git", "archive", "-o", str(tar), "origin/main"], cwd=ROOT, check=True)
                    with tarfile.open(tar) as t:
                        t.extractall(Path(tmp) / "src", filter="data")
                    ok_b, line_b = replay(Path(tmp) / "src", work)
                    done((ok_b, line_b.replace("replay_battles", "replay_battles (origin/main)", 1)))

    if a.report:
        print("\n".join(report_lines()))
    sys.exit(0 if all(oks) else 1)


if __name__ == "__main__":
    main()
