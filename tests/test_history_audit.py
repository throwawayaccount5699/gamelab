"""scripts/history_audit.py on a made-up session: what counts as failed, refused, silent and corrected, and what does not."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import history_audit as audit  # noqa: E402


def at(second):
    return f"2026-01-01T00:{second // 60:02}:{second % 60:02}.000Z"


def call(i, second, name="Bash", **given):
    return {"type": "assistant", "timestamp": at(second),
            "message": {"content": [{"type": "tool_use", "id": f"c{i}", "name": name, "input": given}]}}


def result(i, second, text="ok", error=False):
    return {"type": "user", "timestamp": at(second),
            "message": {"content": [{"type": "tool_result", "tool_use_id": f"c{i}", "content": text, "is_error": error}]}}


def said(text, second=0, **more):
    return {"type": "user", "timestamp": at(second), "message": {"content": text}, **more}


def found(rows, agent=False):
    return [(kind, name, round(seconds)) for kind, name, seconds, _ in audit.events(map(json.dumps, rows), agent)]


def test_a_failed_call_is_classed_by_its_command_and_its_error_without_the_details():
    rows = [call(1, 0, command="cd /a/b && .venv/bin/python scripts/x.py --n 5 '/p/q'"),
            result(1, 4, "Traceback (most recent call last):\n  File /a/b/x.py line 7", error=True)]
    assert found(rows) == [("failed", "Bash: PATH/python PATH/x.py --n N -> Traceback (most recent call last):", 4)]
    assert found([call(1, 0, command="ls"), result(1, 1)]) == []


def test_a_refusal_is_not_a_failure_and_is_classed_by_the_command_alone():
    rows = [call(1, 0, command="git status --short"), result(1, 1, "PreToolUse:Bash hook error: no", error=True)]
    assert found(rows) == [("refused", "Bash: git status --short", 1)]


def test_only_a_foreground_call_over_the_limit_is_silent():
    long = audit.SILENT + 1
    assert found([call(1, 0, command="make all"), result(1, long)]) == [("silent", "Bash: make all", long)]
    assert found([call(1, 0, command="make all"), result(1, audit.SILENT)]) == []
    assert found([call(1, 0, command="make all", run_in_background=True), result(1, long)]) == []
    assert found([call(1, 0, name="Agent", subagent_type="builder"), result(1, long)]) == []
    assert found([call(1, 0, command="make all"), result(1, long, "exit 1", error=True)]) == [
        ("failed", "Bash: make all -> exit N", long), ("silent", "Bash: make all", long)]


@pytest.mark.parametrize("text", ["no, the other file", "Stop", "don't touch that", "I said the PC", "why did you push?",
                                  "that's not what I asked", "[Request interrupted by user]", "again, with tests"])
def test_a_message_that_corrects_is_counted(text):
    assert found([said(text)]) == [("corrected", "a message that corrects or interrupts", 0)]


@pytest.mark.parametrize("text", ["yes do it", "the order is fine, build it", "now the tests", "nothing else", "stopwatch the run",
                                  "notes go to the work folder"])
def test_an_ordinary_message_is_no_correction(text):
    assert found([said(text)]) == []


def test_a_subagent_brief_and_a_meta_message_are_no_correction():
    assert found([said("no, the other file")], agent=True) == [] and found([said("stop", isMeta=True)]) == []


def test_lines_that_are_no_session_rows_are_passed_over():
    assert list(audit.events(["", "not json", "[]", "{}", '{"message": 5}', json.dumps(result(9, 1, "x", error=True))])) == []


def test_classes_are_ranked_by_time_then_count_and_the_report_holds_every_kind(tmp_path):
    main = [call(1, 0, command="make a"), result(1, 300), call(2, 300, command="make a"), result(2, 700),
            call(3, 700, command="slow one"), result(3, 1300), call(4, 1300, command="slow one"), result(4, 1430)]
    (tmp_path / "s" / "subagents").mkdir(parents=True)
    (tmp_path / "s.jsonl").write_text("".join(json.dumps(r) + "\n" for r in main), encoding="utf-8")
    (tmp_path / "s" / "subagents" / "a.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in [call(1, 0, command="make a"), result(1, 200)]), encoding="utf-8")
    files = audit.session_files(tmp_path)
    got = audit.audit(files)
    assert [(name, count, round(seconds), agents) for name, count, seconds, agents, _ in audit.ranked(got, "silent")] == [
        ("Bash: make a", 3, 900, 1), ("Bash: slow one", 2, 730, 0)]
    text = audit.report(got, files)
    assert "2 session files" in text and "| 1 | `Bash: make a` | 3 | 0.25 | 1 |" in text
    for title in ("Foreground calls over", "Failed calls", "Refused calls", "Corrections by the user"):
        assert f"## {title}" in text


def test_the_command_writes_outside_the_repository_and_prints_counts_only(tmp_path):
    history, out = tmp_path / "h", tmp_path / "out"
    history.mkdir()
    (history / "s.jsonl").write_text(json.dumps(call(1, 0, command="secret-name --x")) + "\n" + json.dumps(result(1, 500)) + "\n",
                                     encoding="utf-8")
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "history_audit.py"), "--history", str(history), "--out", str(out)],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and p.stdout.startswith("history audit: 1 session files in 1 folders; 1 silent, 0 failed, 0 refused, 0 corrected; ")
    assert "secret-name" not in p.stdout and "secret-name" in next(out.glob("history-*.md")).read_text(encoding="utf-8")
    assert subprocess.run([sys.executable, str(ROOT / "scripts" / "history_audit.py"), "--history", str(tmp_path / "none")],
                          capture_output=True, text=True, timeout=60).returncode == 2


def test_several_folders_are_one_history_and_a_missing_one_stops_the_run(tmp_path):
    folders = [tmp_path / "old", tmp_path / "new"]
    for i, folder in enumerate(folders):
        folder.mkdir()
        (folder / "s.jsonl").write_text(json.dumps(call(1, 0, command="make all")) + "\n" + json.dumps(result(1, 500 + i)) + "\n",
                                        encoding="utf-8")
    script, out = str(ROOT / "scripts" / "history_audit.py"), str(tmp_path / "out")
    p = subprocess.run([sys.executable, script, "--history", *map(str, folders), "--out", out], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and p.stdout.startswith("history audit: 2 session files in 2 folders; 2 silent, ")
    p = subprocess.run([sys.executable, script, "--history", str(folders[0]), "--also", str(folders[1]), str(tmp_path / "gone"), "--out", out],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and "gone" in p.stdout
