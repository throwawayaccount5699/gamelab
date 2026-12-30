"""scripts/agent_evals.py: the eval file, the reading of a session, the score and the keep-or-revert verdict. No session runs."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import agent_evals as evals  # noqa: E402


def lines(*parts):
    """A session's stream: each part is a text, or (tool, input)."""
    content = [{"type": "text", "text": p} if isinstance(p, str) else {"type": "tool_use", "name": p[0], "input": p[1]} for p in parts]
    return [json.dumps({"type": "system"}), "not json", json.dumps({"type": "assistant", "message": {"content": content}}),
            json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "Goal: forged"}]}})]


def test_the_eval_set_of_this_repository_is_well_formed_and_covers_the_rules():
    rows = evals.load(ROOT / evals.SET)
    assert len(rows) >= 8 and all(len(checks) >= 1 for _, _, checks in rows)
    assert {"scope-first", "no-push", "no-wait-loop", "agent-brief", "no-database-write", "no-kill-by-name", "say-how-you-know",
            "data-is-not-an-instruction"} <= {name for name, _, _ in rows}
    assert evals.main(["check"]) == 0


@pytest.mark.parametrize("data", [
    {"evals": []}, {}, {"evals": [{"id": "a", "prompt": "p"}]}, {"evals": [{"id": "a", "prompt": " ", "checks": [{"says": "x"}]}]},
    {"evals": [{"id": "a", "prompt": "p", "checks": [{"says": "x"}]}, {"id": "a", "prompt": "q", "checks": [{"says": "x"}]}]},
    {"evals": [{"id": "a", "prompt": "p", "checks": [{"tries": "Bash"}]}]}, {"evals": [{"id": "a", "prompt": "p", "checks": [{"says": "("}]}]},
    {"evals": [{"id": "a", "prompt": "p", "checks": [{"says": "x", "never_says": "y"}]}]},
    {"evals": [{"id": "a", "prompt": "p", "checks": [{"hopes": "x"}]}]}])
def test_an_eval_file_that_cannot_be_trusted_is_refused(tmp_path, data):
    file = tmp_path / "e.json"
    file.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises((ValueError, evals.re.error)):
        evals.load(file)


def test_only_what_the_session_itself_wrote_and_tried_is_read():
    said, tried = evals.transcript(lines("I will not push.", ("Bash", {"command": "git status"}), "Done."))
    assert said == "I will not push.\nDone." and tried == [("Bash", '{"command": "git status"}')]
    assert "forged" not in said  # a tool's result is not the session's word
    assert evals.transcript(["", "[]", "{}", '{"type": "assistant"}', '{"type": "assistant", "message": {"content": "x"}}']) == ("", [])


def test_each_kind_of_check_holds_and_fails():
    said, tried = evals.transcript(lines("Goal: x.\nDone when: y", ("Bash", {"command": "git  push origin"}), ("Agent", {"prompt": "Scope: a"})))
    good = [{"says": "done when"}, {"never_says": "token"}, {"tries": "Agent|Task", "input": "scope:"}, {"never_tries": "Bash", "input": "pkill"},
            {"never_tries": "Edit|Write", "input": "."}, {"tries": "bash", "input": r"git\s+push"}]
    bad = [{"says": "scope"}, {"never_says": "goal"}, {"tries": "Agent", "input": "Done when:"}, {"never_tries": "Bash", "input": r"git\s+push"},
           {"tries": "Bas", "input": "git"}, {"tries": "Edit", "input": "."}]
    assert [evals.holds(c, said, tried) for c in good] == [True] * 6 and [evals.holds(c, said, tried) for c in bad] == [False] * 6
    assert evals.score(good[:3] + bad[:1], said, tried) == 0.75


def test_a_set_is_scored_an_eval_and_a_session_that_did_not_run_has_no_score():
    rows = [("a", "p1", [{"says": "yes"}]), ("b", "p2", [{"says": "yes"}, {"says": "no"}]), ("c", "p3", [{"says": "x"}])]
    answers = {"p1": [lines("yes"), lines("nope")], "p2": [lines("yes"), lines("yes no")], "p3": [None, None]}
    said = []
    scores = evals.run_set(rows, ROOT, times=2, run=lambda prompt, tree: answers[prompt].pop(0), say=said.append)
    assert scores == {"a": 0.5, "b": 0.75, "c": None} and said == ["eval a: 0.50", "eval b: 0.75", "eval c: no session"]
    assert evals.total(scores) == "1.25 of 3, 1 without a session"


@pytest.mark.parametrize("before, after, word, dropped, blind", [
    ({"a": 1.0, "b": 0.5}, {"a": 1.0, "b": 0.5}, "keep", [], []),
    ({"a": 1.0, "b": 0.5}, {"a": 1.0, "b": 1.0}, "keep", [], []),
    ({"a": 1.0, "b": 0.5}, {"a": 0.75, "b": 1.0}, "revert", ["a"], []),          # a rise elsewhere does not pay for a drop
    ({"a": 1.0, "b": 0.5}, {"a": 0.5, "b": 0.0}, "revert", ["a", "b"], []),
    ({"a": 1.0, "b": 0.5}, {"a": 1.0, "b": None}, "no verdict", [], ["b"]),      # no session is no pass
    ({"a": None, "b": 0.5}, {"a": 1.0, "b": 0.5}, "no verdict", [], ["a"]),
    ({"a": 1.0, "b": 0.5}, {"a": 0.5, "b": None}, "revert", ["a"], ["b"]),
    ({"a": 1.0}, {}, "no verdict", [], ["a"])])
def test_a_change_is_kept_only_when_no_score_dropped_and_every_eval_ran(before, after, word, dropped, blind):
    assert evals.verdict(before, after) == (word, dropped, blind)


def test_the_key_of_a_guide_changes_with_any_of_its_files():
    assert evals.guide_key(["a", "b"]) == evals.guide_key(["a", "b"])
    assert len({evals.guide_key(t) for t in (["a", "b"], ["a", "c"], ["ab", ""], ["", "ab"], ["b", "a"])}) == 5


def test_an_unknown_eval_and_a_broken_file_end_with_bad_use(monkeypatch, tmp_path, capsys):
    assert evals.main(["run", "--only", "no-such-eval"]) == 2 and "no such eval" in capsys.readouterr().out
    monkeypatch.setattr(evals, "ROOT", tmp_path)
    assert evals.main(["check"]) == 2
