"""scripts/credit_agent.py: an agent on the API key keeps its limits, and never runs on the plan's login unseen."""
import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import tests  # noqa: E402,F401  (its guard, also when this file is run by itself)
import pc_remote  # noqa: E402

spec = importlib.util.spec_from_file_location("credit_agent", ROOT / "scripts" / "credit_agent.py")
credit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(credit)


def after(words, flag):
    return words[words.index(flag) + 1]


def test_an_agent_keeps_the_limits_of_its_file():
    scout, builder = credit.command("scout", 5, 1), credit.command("builder", 2.5, 1)
    assert (after(scout, "--effort"), after(scout, "--max-turns"), after(scout, "--max-budget-usd")) == ("low", "25", "5")
    assert "--worktree" not in scout and after(builder, "--worktree") == "builder-1"
    assert after(builder, "--max-budget-usd") == "2.5"


def test_the_plan_login_and_the_marks_of_this_session_do_not_reach_the_agent():
    env = credit.environment("k", {"PATH": "/b", "CLAUDE_CODE_OAUTH_TOKEN": "o", "CLAUDECODE": "1", "ANTHROPIC_BASE_URL": "u",
                                   "ANTHROPIC_API_KEY": "old"})
    assert env == {"PATH": "/b", "ANTHROPIC_API_KEY": "k"}


@pytest.mark.parametrize("source, error, code", [("ANTHROPIC_API_KEY", False, 0), ("none", False, 1), ("ANTHROPIC_API_KEY", True, 1)])
def test_only_a_good_answer_that_the_key_paid_for_counts(source, error, code):
    rows = [{"type": "system", "subtype": "init", "apiKeySource": source, "cwd": "/w"},
            {"type": "result", "is_error": error, "result": "found", "total_cost_usd": 0.5}]
    text, got = credit.report(["noise", *map(json.dumps, rows)])
    assert got == code and text.startswith("found\n") and "$0.50" in text
    assert credit.report([])[1] == 1


def test_a_line_that_is_json_but_no_object_loses_no_answer():
    lines = ["3", "null", "[]", '"a"', '{"type": "assistant", "message": null}', '{"type": "result", "result": "found"}']
    assert credit.report(lines)[0].startswith("found\n")


@pytest.mark.parametrize("cost", [{"total_cost_usd": None}, {}])
def test_a_cost_that_is_not_known_is_not_zero(cost):
    text, _ = credit.report([json.dumps({"type": "result", "result": "found", **cost})])
    assert text.startswith("found\n") and "cost unknown" in text and "$" not in text


def test_without_a_result_the_last_words_of_the_agent_itself_are_the_answer():
    def says(text, parent=None):
        return json.dumps({"type": "assistant", "parent_tool_use_id": parent, "message": {"content": [
            {"type": "tool_use", "input": {}}, {"type": "text", "text": text}]}})
    text, code = credit.report([says("first"), says("of a subagent", "t1"), says("second"), '{"type": "assist'])
    assert code == 1 and text.index("first") < text.index("second") and "of a subagent" not in text


def test_nothing_starts_without_a_private_key_and_a_whole_brief(tmp_path, monkeypatch):
    monkeypatch.setattr(credit.paths, "work_dir", lambda sub=None: tmp_path)
    monkeypatch.setattr(credit.subprocess, "Popen", lambda *a, **k: pytest.fail("a session was started"))
    file = tmp_path / "anthropic-api.key"
    monkeypatch.setattr("sys.stdin", io.StringIO("Scope: a\nDone when: b"))
    assert credit.main(["scout"]) == 2
    file.write_text("k")
    file.chmod(0o644)
    assert credit.main(["scout"]) == 2
    file.chmod(0o600)
    monkeypatch.setattr("sys.stdin", io.StringIO("Scope: a"))
    assert credit.main(["scout"]) == 2


def start(folder, claude, seconds, first=""):
    """The script at work with the text `claude` as its `claude`, a limit of `seconds` and a made-up key; `first` runs before."""
    (folder / "keys").mkdir()
    key = folder / "keys" / "anthropic-api.key"
    key.touch(0o600)
    key.write_text("k")
    (folder / "claude").write_text(f"#!{sys.executable}\n{claude}", encoding="utf-8")
    (folder / "claude").chmod(0o755)
    run = ("import signal, sys, credit_agent as c\n"
           "for s in c.pc_remote.SIGNALS: signal.signal(s, signal.SIG_DFL)\n"  # the tests may run under nohup
           f"c.SECONDS, c.GRACE = {seconds}, 1\n{first}\nsys.exit(c.main(['scout']))")
    script = subprocess.Popen([sys.executable, "-c", run], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8", env={
        **os.environ, "PATH": f"{folder}:{os.environ['PATH']}", "PYTHONPATH": str(ROOT / "scripts"), "PYTHONUTF8": "1",
        "GAMELAB_WORK_DIR": str(folder)})
    script.stdin.write("Scope: a\nDone when: half")
    script.stdin.close()
    script.stdin = None  # communicate() would write to it
    return script


# It starts a command in its group, one in a session of its own, one that ignores SIGTERM and has an empty environment, and
# two that ignore SIGTERM and whose parent has ended, one of them with an empty environment; then it writes their numbers and
# its own. It has no result, and goes on as WORKS or QUITS says.
BUSY = '''
import json, os, subprocess, sys, time
nap = [sys.executable, "-c", "import time; time.sleep(60)"]
deaf = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); time.sleep(60)"
orphan = ("import subprocess, sys; p = subprocess.Popen(sys.argv[1:], stdout=subprocess.PIPE, start_new_session=True); "
          "p.stdout.readline(); print(p.pid)")
started = [subprocess.Popen(nap), subprocess.Popen(nap, start_new_session=True),
           subprocess.Popen([sys.executable, "-c", deaf], env={}, stdout=subprocess.PIPE, start_new_session=True)]
started[-1].stdout.readline()
left = [int(subprocess.check_output([sys.executable, "-c", orphan, sys.executable, "-c", deaf], env=env)) for env in (None, {})]
print(json.dumps({"type": "system", "subtype": "init", "apiKeySource": "ANTHROPIC_API_KEY", "cwd": "/w"}), flush=True)
said = "so far: " + sys.stdin.read().split()[-1]
print(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": said}]}}), flush=True)
pids = os.path.join(os.path.dirname(__file__), "pids")
with open(pids + ".new", "w") as f:
    f.write(" ".join(map(str, [os.getpid(), *left, *(p.pid for p in started)])))
os.rename(pids + ".new", pids)
'''
WORKS = "time.sleep(60)\n"
QUITS = "import signal; os.kill(os.getppid(), signal.SIGTERM)\n"  # it ends in the moment in which the script gets a signal
# What the script runs before the agent: a child of its own, whose number goes to a file.
EARLIER = '''
import subprocess
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdout=subprocess.DEVNULL)
with open({!r}, "w") as f:
    f.write(str(child.pid))
'''


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
@pytest.mark.parametrize("then, number, code, why", [
    (WORKS, None, 1, "limit"), (WORKS, signal.SIGTERM, 143, "SIGTERM"), (WORKS, signal.SIGINT, 130, "SIGINT"),
    (WORKS, signal.SIGHUP, 129, "SIGHUP"), (QUITS, None, 143, "SIGTERM")])
def test_a_stopped_agent_leaves_its_words_and_no_process(tmp_path, then, number, code, why):
    started, pids, earlier = [], tmp_path / "pids", tmp_path / "earlier"
    script = start(tmp_path, BUSY + then, 3 if why == "limit" else 60, EARLIER.format(str(earlier)))
    try:
        end = time.monotonic() + 20
        while not pids.exists() and time.monotonic() < end:
            time.sleep(0.05)
        started = [int(n) for n in pids.read_text().split()]
        if number:
            script.send_signal(number)
        text = script.communicate(timeout=20)[0]
        assert [n for n in started if pc_remote.pid_start(n)] == []
        assert pc_remote.pid_start(int(earlier.read_text())), "it ended a process from before the agent"
        assert script.returncode == code
        assert "so far: half" in text and why in text and "cost unknown" in text and "folder /w" in text
    finally:
        for n in [script.pid, *started, *([int(earlier.read_text())] if earlier.exists() else [])]:
            if pc_remote.pid_start(n):
                os.kill(n, signal.SIGKILL)
        script.communicate()


def test_an_agent_that_ends_by_itself_keeps_its_answer(tmp_path):
    rows = ({"type": "system", "subtype": "init", "apiKeySource": "ANTHROPIC_API_KEY"},
            {"type": "result", "result": "a\u2028b", "total_cost_usd": 1})  # str.splitlines() would cut this line in two
    script = start(tmp_path, "".join(f"print({json.dumps(row, ensure_ascii=False)!r})\n" for row in rows), 20)
    text = script.communicate(timeout=30)[0]
    assert script.returncode == 0 and text.startswith("a\u2028b\n\ncredit_agent: done; about $1.00")


def test_a_character_that_cannot_be_printed_loses_no_answer(tmp_path):
    row = json.dumps({"type": "result", "result": "a\ud800b"})
    script = start(tmp_path, f"print({row!r})\n", 20)
    assert script.communicate(timeout=30)[0].startswith("a\\ud800b\n\ncredit_agent: ")
