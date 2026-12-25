"""OPT-69: the value round (`tools.upgrades value`): which levers it asks for, which `rank-levers.json` it reads, and what it
calls a confirmed flip. The document is written by hand in the shape docs/sim/optimizer.md describes, with invented values.
No game data, no battle."""
import contextlib
import io
import json
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab import upgrade as up
from tests import test_upgrade_plan as tp
from tools import frontier, upgrades
from tools.winprob import clopper_pearson

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

LEVERS = [f"pet:{c}=+{n}" for c in (1, 2, 3) for n in (3, 4, 6, 7)]  # of three pets at 0 on the table of tp.tables()
ASKED = {"levers": LEVERS, "seeds": frontier.SEEDS, "min_wins": 1, "held_out": upgrades.HELD_OUT, "results": None,
         "blockers": frontier.BLOCKERS, "horizon": frontier.HORIZON, "max_formations": frontier.MAX_FORMATIONS}
INPUTS = {**tp.INPUTS, **ASKED, "when": "now", "now": 5}


LOW = clopper_pearson(9, 10)[0]  # of 9 wins in 10


def side(low):
    return None if low is None else {"wins": 9, "n": 10, "low": low}


def won(lever=LOW, none=1, n=10):
    """A winner: the lower end of its held-out wins with the lever, and its wins without it on `n` seeds (None: not known).
    Another `lever` than LOW is for `judge_pairs` alone: a document that says so is refused."""
    without = None if none is None else {"wins": none, "n": n, "low": clopper_pearson(none, n)[0]}
    return {"formation": 0, "wins": 1, "order": [1], "held_out": {"seeds": [3], "lever": side(lever), "none": without}}


def pair(lever, *winners, stage=100, reason=None, prize=2, asked=None):
    return {"kind": "line", "stage": stage, "shown": str(stage + 1), "prize": prize, "lever": lever, "asked": asked or [lever],
            "played": reason is None, "reason": reason, "winners": list(winners)}


def document(pairs, status="ok", **inputs):
    return {"what_if": True, "run_at": 9, "status": status, "blockers": 1, "inputs": {**INPUTS, **inputs}, "pairs": pairs}


def every(*first, reason=None):
    """One pair a lever of the plan: `first` for the first lever, no flip for the others."""
    return [pair(t, *(first if t == LEVERS[0] else ()), reason=reason) for t in LEVERS]


def value(doc=None, more=(), swap=(), files=(), wrote="valued.json", accepts=None, clock=None):
    """(exit code, output, the file it wrote) of `value` on a `rank-levers.json`."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "rank-levers.json"
        if doc is not None:
            path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        return tp.Command().run_plan(files, "value", more=more, wrote=wrote, clock=clock, swap={
            "tools.upgrades.rank_doc_path": lambda args: path, "tools.frontier.lineup_dirs": lambda: [], "tools.upgrades.pc_judges": lambda *a: (accepts, ()), **dict(swap)})


class Judge(unittest.TestCase):
    def verdict(self, *winners, reason=None, others=()):
        rows, _ = up.judge_pairs([pair("pet:1=+3", *winners, reason=reason), *others], ["pet:1=+3"])
        return rows[0]["verdict"]

    def test_verdicts_by_the_held_out_lower_ends(self):
        for got, want in ((self.verdict(won(0.5)), up.CONFIRMED), (self.verdict(won(0.49)), up.WEAK),
                          (self.verdict(), up.NO_FLIP)):
            self.assertEqual(got, want)

    def test_a_baseline_that_wins_half_its_seeds_needs_no_upgrade(self):
        for wins, n, want in ((4, 10, up.CONFIRMED), (5, 10, up.NOT_UPGRADE), (8, 10, up.NOT_UPGRADE),
                              (4, 9, up.NOT_ESTABLISHED), (5, 9, up.NOT_UPGRADE)):
            self.assertEqual(self.verdict(won(0.7, wins, n)), want, (wins, n))
        self.assertEqual(self.verdict(won(0.7, 0), won(0.6, 5)), up.NOT_UPGRADE)  # the best team without it, not the best with it
        self.assertEqual(self.verdict(won(None, 8)), up.NOT_UPGRADE)  # known without the lever's battles

    def test_an_unknown_baseline_anywhere_on_the_blocker_is_not_established(self):
        dark, free = pair("pet:2=+3", won(0.9, None)), pair("pet:3=+3", won(0.9, 5))
        self.assertEqual(self.verdict(won(0.9), others=[dark]), up.NOT_ESTABLISHED)
        self.assertEqual(self.verdict(won(0.9), won(0.8, None)), up.NOT_ESTABLISHED)
        self.assertEqual(self.verdict(won(0.2), others=[dark]), up.NOT_ESTABLISHED)
        self.assertEqual(self.verdict(won(0.9), others=[dark, free]), up.NOT_UPGRADE)  # one team that wins anyway is enough
        self.assertEqual(self.verdict(won(0.9), others=[{**dark, "stage": 101}]), up.CONFIRMED)
        self.assertEqual(self.verdict(others=[dark]), up.NO_FLIP)

    def test_both_sides_need_every_seed_that_was_asked_and_ten_at_least(self):
        def one(lever_n, none_n, asked):
            w = won(0.9, 1, none_n)
            w["held_out"]["lever"]["n"] = lever_n
            return up.judge_pairs([pair("pet:1=+3", w)], ["pet:1=+3"], (), asked)[0][0]["verdict"]
        for sides, want in (((10, 10, 10), up.CONFIRMED), ((9, 10, 10), up.NOT_ESTABLISHED), ((10, 9, 10), up.NOT_ESTABLISHED),
                            ((10, 10, 20), up.NOT_ESTABLISHED), ((20, 20, 20), up.CONFIRMED), ((5, 5, 5), up.NOT_ESTABLISHED)):
            self.assertEqual(one(*sides), want, sides)

    def test_blockers_are_taken_in_stage_order(self):
        t = "pet:1=+3"
        first, second = {**pair(t, won(0.2)), "shown": "9"}, {**pair(t, won(), stage=104), "shown": "10"}  # as texts, 10 < 9
        for pairs in ([first, second], [second, first]):
            rows, _ = up.judge_pairs(pairs, [t])
            self.assertEqual([(r["stage"], r["verdict"], r["advanced"]) for r in rows], [(100, up.WEAK, 0), (104, up.CONFIRMED, 0)])

    def test_a_blocker_beaten_since_is_out_of_date(self):
        t = "pet:1=+3"
        rows, _ = up.judge_pairs([pair(t, won()), pair(t, won(), stage=104)], [t], {100})
        self.assertEqual([(r["verdict"], r["flipped"], r["advanced"]) for r in rows],
                         [(up.OUT_OF_DATE, None, 0), (up.CONFIRMED, True, 3)])

    def test_the_best_winner_decides(self):
        self.assertEqual(self.verdict(won(0.2), won(0.7)), up.CONFIRMED)
        rows, _ = up.judge_pairs([pair("pet:1=+3", won(0.2), won(0.7))], ["pet:1=+3"])
        self.assertEqual(rows[0]["held_out"]["lever"]["low"], 0.7)

    def test_a_team_that_wins_without_the_lever_speaks_for_the_whole_blocker(self):
        other = pair("pet:2=+3", won(0.9, 8))
        self.assertEqual(self.verdict(won(0.9), others=[other]), up.NOT_UPGRADE)
        self.assertEqual(self.verdict(won(0.9), others=[{**other, "stage": 101}]), up.CONFIRMED)

    def test_missing_battles_are_never_a_loss(self):
        for winners in ((won(None),), (won(0.9, None),), (won(0.2), won(None)), ({"formation": 0, "wins": 1},)):
            self.assertEqual(self.verdict(*winners), up.NOT_ESTABLISHED)
        self.assertEqual(self.verdict(won(0.7), won(None)), up.CONFIRMED)  # the other's battles without the lever are known

    def test_the_reasons_of_rank(self):
        """The texts are read from `tools.frontier` itself, so that a changed one shows here."""
        def reason(none, winnable, errored=()):
            base = [{"stage": 100, "none": none, "winnable": winnable}]
            return frontier.pair_row({"res": {"baseline": base, "blockers": []}, "errored": set(errored)}, "ok", 0, "pet:1=+3")[1]
        self.assertEqual(self.verdict(reason=reason({}, True)), up.NOT_UPGRADE)
        self.assertEqual(self.verdict(reason=reason(None, False, [(100, "none")])), up.NOT_ESTABLISHED)
        self.assertEqual(self.verdict(reason=reason({}, False)), up.NOT_PLAYED)
        self.assertEqual(self.verdict(reason="not fielded"), up.NOT_PLAYED)

    def test_stages_advanced_stop_at_a_blocker_that_stands(self):
        t = "pet:1=+3"
        rows, _ = up.judge_pairs([pair(t, won()), pair(t, won(), stage=104, prize=0)], [t])
        self.assertEqual([r["advanced"] for r in rows], [3, 1])
        rows, _ = up.judge_pairs([pair(t, won(0.2)), pair(t, won(), stage=104)], [t])
        self.assertEqual([(r["verdict"], r["advanced"]) for r in rows], [(up.WEAK, 0), (up.CONFIRMED, 0)])

    def test_a_played_lever_is_found_through_asked(self):
        p = pair("artifact:801=+2", won(), asked=["artifact:played=+2"])
        for wanted in ("artifact:801=+2", "artifact:played=+2"):
            rows, missing = up.judge_pairs([p], [wanted])
            self.assertEqual(([r["lever"] for r in rows], missing), (["artifact:801=+2"], []))
        self.assertEqual(up.judge_pairs([p], ["artifact:802=+2"]), ([], ["artifact:802=+2"]))


class Read(unittest.TestCase):
    def test_no_document_prints_the_command(self):
        rc, out, doc = value()
        self.assertEqual((rc, doc), (1, None))
        self.assertIn("rank-levers.json is missing", out)
        self.assertIn("-- tools.frontier rank --season 7 --when ", out)

    def test_a_document_of_other_inputs_is_refused_by_name(self):
        changed = {k: "other" for k in ("uid", "state", "login_ms", "pack_hash", "engine", "code", "levers_py", "frontier_py",
                                        "season", "phase", "seeds", "min_wins", "held_out", "blockers", "horizon",
                                        "max_formations", "results")}
        for k, v in changed.items():
            rc, out, doc = value(document(every(won()), **{k: v}))
            self.assertEqual((rc, doc), (1, None), k)
            self.assertIn(f"refused: of other inputs ({k})", out)
        out = value(document(every(won()), buffs={"100": {"id": 9, "level": 2, "mode": "computed"}}))[1]
        self.assertIn("(buffs)", out)

    def test_a_round_read_on_another_day_is_refused_by_name(self):
        doc = document(every(won()), when="2026-01-02")
        for differs, on_day in (("phase", lambda d: {"phase": 1 if d == "2026-01-02" else 2}),
                                ("buffs", lambda d: {"buff_for": lambda s: (3 if d == "2026-01-02" else 4, 2, "computed")})):
            self.assertEqual(value(doc, more=["--when", "2026-01-02"], clock=on_day)[0], 0)
            for more in (["--when", "2026-01-05"], []):
                rc, out, wrote = value(doc, more=more, clock=on_day)
                self.assertEqual((rc, wrote), (1, None))
                self.assertIn(f"refused: of other inputs ({differs}); it was played with --when 2026-01-02, read it with the same", out)

    def test_a_round_of_another_day_is_planned_with_its_day(self):
        doc = document(every(won()), when="2026-01-02")
        out = value(doc, more=["--when", "2026-01-02"])[1]
        self.assertRegex(out.splitlines()[-1], r"tools\.upgrades plan --season 7 --when 2026-01-02 --out ")
        self.assertNotIn("tools.upgrades plan", value(doc)[1])

    def test_the_clock_is_for_information(self):
        doc = document(every(won()), when="2026-01-01", now=77)
        doc["run_at"] = 1
        self.assertEqual(value(doc)[0], 0)

    def test_a_document_that_is_no_what_if_or_not_readable_is_refused(self):
        doc = document(every())
        del doc["what_if"]
        self.assertIn("does not say `what_if`", value(doc)[1])
        for bad in ("{", "[]", '{"what_if": true}'):
            rc, out, wrote = value(bad)
            self.assertEqual((rc, wrote), (1, None))
            self.assertIn("refused: not readable", out)

    def test_a_malformed_pair_is_refused_by_its_field(self):
        def refused(change):
            p = pair(LEVERS[0], won())
            change(p)
            err = io.StringIO()
            with contextlib.redirect_stderr(err), mock.patch("tests.test_upgrade_plan.contextlib.redirect_stderr",
                                                             lambda _: contextlib.nullcontext()):
                rc, _, wrote = value(document([p]))
            self.assertEqual((rc, wrote), (1, None))
            return err.getvalue()
        for k in ("kind", "stage", "shown", "prize", "lever", "asked", "played", "winners"):
            self.assertIn(f"rank-levers.json: pair 1: `{k}`", refused(lambda p: p.pop(k)))
        for k, v in (("stage", "100"), ("shown", 101), ("prize", None), ("lever", "pet:1"), ("asked", [1]), ("reason", 5), ("winners", [3])):
            self.assertIn(f"pair 1: `{k}`", refused(lambda p: p.update({k: v})))
        for k, v in (("lever", {"n": 10, "low": 0.6}), ("none", {"wins": 11, "n": 10, "low": 0.6}), ("none", 5)):
            self.assertIn(f"pair 1: `held_out.{k}`", refused(lambda p: p["winners"][0]["held_out"].update({k: v})))
        self.assertIn("pair 1: `held_out`", refused(lambda p: p["winners"][0].update(held_out=[1])))

    def test_a_lower_end_that_its_wins_do_not_give_is_refused(self):
        def check(side, **change):
            p = pair(LEVERS[0], won())
            p["winners"][0]["held_out"][side].update(change)
            upgrades.check_pairs([p])
        for side_, change in (("lever", {}), ("none", {"wins": 0, "low": 0.0}), ("lever", {"wins": 0, "n": 0, "low": None})):
            check(side_, **change)
        for side_, change in (("lever", {"wins": 5}), ("lever", {"low": 0.6}), ("lever", {"low": None}), ("none", {"low": 0.0}),
                              ("lever", {"wins": 0, "n": 0})):
            with self.assertRaisesRegex(up.LedgerError, rf"pair 1: `held_out\.{side_}\.low` is .* give "):
                check(side_, **change)

    def test_a_round_that_is_not_ok_confirms_nothing(self):
        _, _, doc = value(document(every(won()), "stale"))
        self.assertEqual({r["verdict"] for r in doc["pairs"]}, {up.NO_FLIP})
        self.assertEqual(len(doc["pairs"]), 11)

    def test_flips_are_counted_and_written(self):
        rc, out, doc = value(document(every(won())))
        self.assertEqual(rc, 0)
        self.assertIn("valued: 1 of 12 pairs flip; 1 of 1 confirmed", out)
        self.assertIn("line stage 101: pet:1=+3: confirmed, advances 3; held-out with it 9 of 10 (low 0.55), without 1 of 10", out)
        self.assertEqual((doc["inputs"], doc["status"], len(doc["pairs"])), (INPUTS, "ok", 12))
        self.assertNotIn("order", json.dumps(doc))

    def test_a_blocker_that_a_later_search_beat_is_refused_by_name(self):
        def entry(wins, stage=100, **inputs):
            row = {"team": [1], "wins": wins, "seeds": 3, "damage": 1}
            return {"file": "f", "stage": stage, "doc": {"ranking": [row]}, "inputs": {
                "seed_list": [1, 2, 3], "account": {"uid": 1}, "fresh": True, **inputs}}

        def run(*entries):
            return value(document(every(won())), swap={
                "tools.frontier.lineup_dirs": lambda: ["d"], "gamelab.web.data.saved_entries": lambda d: (list(entries), 1, 0),
                "gamelab.accounts.result_is_of": lambda acc, uid, unlabelled: acc["uid"] == uid,
                "tools.frontier.is_fresh": lambda inputs, *a: inputs["fresh"]})
        rc, out, doc = run(entry(3))
        self.assertEqual((rc, {r["verdict"] for r in doc["pairs"]}), (1, {up.OUT_OF_DATE}))
        self.assertIn("12 pairs: line stage 101: a saved team of today's inputs wins it on every seed; its row is out of date", out)
        self.assertNotIn("no bundle flips", out)
        for e in (entry(2), entry(3, fresh=False), entry(3, account={"uid": 2}), entry(3, what_if=True), entry(3, stage=101)):
            rc, _, doc = run(e)
            self.assertEqual((rc, doc["pairs"][0]["verdict"]), (0, up.CONFIRMED))

    def test_the_plan_reads_what_value_wrote(self):
        _, _, doc = value(document(every(won())))
        rc, out, plan = tp.Command().run_plan([("valued.json", doc)])
        self.assertEqual((rc, plan["checked"]["valued"], plan["timeline"][0]["valued"]), (0, 3, True))

    def test_a_round_does_not_change_its_own_question(self):
        _, _, doc = value(document(every(won())))
        self.assertIn("valued: 1 of 12 pairs flip", value(document(every(won())), files=[("valued.json", doc)])[1])

    def test_no_flip(self):
        rc, out, _ = value(document(every()))
        self.assertEqual(rc, 0)
        self.assertIn("valued: 0 of 12 pairs flip; 0 of 0 confirmed\nno bundle flips the first blocker", out)

    def test_host_errors_are_not_established(self):
        rc, out, doc = value(document(every(reason="not established: host errors")))
        self.assertEqual((rc, {r["verdict"] for r in doc["pairs"]}), (1, {up.NOT_ESTABLISHED}))
        self.assertIn("12 pairs: not established: host errors", out)
        self.assertNotIn("no bundle flips", out)

    def test_the_levers_are_compared_as_a_set(self):
        turned = document(every(won())[::-1], levers=LEVERS[::-1])
        self.assertEqual(value(turned)[0], 0)
        rc, out, doc = value(document(every(won())[:-1] + [pair("pet:3=+5", won())], levers=[*LEVERS[:-1], "pet:3=+5"]))
        self.assertEqual((rc, doc["not_valued"], len(doc["pairs"])), (1, [LEVERS[-1]], 11))
        self.assertIn("not valued, the document has no pair of them: pet:3=+7", out)
        self.assertIn("left out, not a lever of today's plan: pet:3=+5", out)

    def test_a_document_of_another_question_leaves_the_file(self):
        rc, out, doc = value(document([pair("pet:3=+5", won())], levers=["pet:3=+5"]))
        self.assertEqual((rc, doc), (1, None))
        self.assertIn("answers none of the levers of today's plan", out)

    def test_status_stale(self):
        rc, out, doc = value(document(every(reason=frontier.NO_LEVER_PLAYED["stale"]), "stale"))
        self.assertEqual((rc, {r["verdict"] for r in doc["pairs"]}), (1, {up.NOT_PLAYED}))
        self.assertIn("Refresh the reach first", out)
        self.assertNotIn("scripts/pc.py", out)

    def test_status_undecided_and_unplayed_leave_the_file_and_ask_again(self):
        for status, said in (("undecided", "Run it again"), ("unplayed", "nothing is stored for today's inputs")):
            rc, out, doc = value(document(every(reason=frontier.NO_LEVER_PLAYED[status]), status))
            self.assertEqual((rc, doc), (1, None))
            self.assertIn(said, out)
            self.assertIn("scripts/pc.py", out)

    def test_status_empty(self):
        rc, out, doc = value(document([], "empty"))
        self.assertEqual((rc, doc["pairs"]), (0, []))
        self.assertIn("pairs: 0; no stage line has a blocker in sight, so the reach is not known", out)

    def test_an_unknown_status_is_refused(self):
        self.assertIn("refused: its status is 'new'", value(document(every(), "new"))[1])


class Plan(unittest.TestCase):
    def size(self, blockers=1, rc=0, more=(), clock=None):
        """`value --plan` with `rank --plan` replaced: (exit code, output, the arguments it got)."""
        seen = []

        def rank(argv):
            seen.append(argv)
            print("chatter")
            Path(argv[argv.index("--json") + 1]).write_text(json.dumps({
                "blockers": [{"levers": 4}] * blockers, "bound": 1234 * blockers, "held_out_bound": 240 * blockers,
                "skipped": {"not fielded": 8} if blockers else {}}), encoding="utf-8")
            return rc
        got = value(more=["--plan", *more], swap={"tools.frontier.main": rank}, clock=clock)
        return got[0], got[1], seen

    def test_size_and_command(self):
        rc, out, seen = self.size()
        self.assertEqual((rc, out.splitlines()[1]), (
            0, "value round: 4 pairs on 1 blockers, at most 1,234 battles, held-out at most 240"))
        self.assertIn("pairs not played: not fielded 8", out)
        self.assertNotIn("chatter", out)
        self.assertEqual([seen[0][n + 1] for n, a in enumerate(seen[0]) if a == "--lever"], LEVERS)
        self.assertIn("--plan", seen[0])
        command = next(x for x in out.splitlines() if "scripts/pc.py" in x)
        self.assertTrue(command.endswith("--lever pet:3=+7 --held-out 10"))
        self.assertNotIn("--uid", command)

    def test_the_day_of_the_round_is_in_both_commands(self):
        days = []
        for more, want in (([], r"\d{4}-\d\d-\d\d"), (["--when", "2026-01-02"], "2026-01-02"), (["--when", "77"], "77")):
            rc, out, seen = self.size(more=more, clock=lambda when: days.append(when) or {})
            self.assertEqual(rc, 0)
            self.assertRegex(days[-1], f"^{want}$")  # the plan and the size are of the day that is printed
            self.assertEqual(seen[0][seen[0].index("--when") + 1], days[-1])
            self.assertIn(f"day: {days[-1]},", out)
            self.assertIn(f"-- tools.frontier rank --season 7 --when {days[-1]} --lever ", out)
            self.assertRegex(out, rf"tools\.upgrades value --season 7 --when {days[-1]} --out ")

    def test_no_blocker(self):
        rc, out, _ = self.size(blockers=0)
        self.assertEqual(rc, 0)
        self.assertIn("value round: 0 pairs on 0 blockers, at most 0 battles, held-out at most 0", out)
        self.assertIn("pairs: 0; no stage line has a blocker in sight, so the reach is not known", out)
        self.assertNotIn("scripts/pc.py", out)

    def test_a_failed_size_is_said(self):
        rc, out, _ = self.size(rc=1)
        self.assertEqual(rc, 1)
        self.assertIn("no size", out)

    def test_the_command_is_judged_by_the_rule_of_the_pc(self):
        args = NS(captures=[], acct="acctx", season=frontier.SEASON, when="2026-01-02", account_from=None)
        import pc
        with mock.patch.dict(pc.MODULES):
            pc.MODULES.pop("tools.frontier rank")
            lines = upgrades.pc_lines(args, ["pet:1=+3"])
            self.assertTrue(lines[0].startswith("THE PC REFUSES THIS COMMAND: tools.frontier rank has no row in the table"))
            self.assertNotRegex(lines[0], r"\bYET\b|\b[A-Z]+-\d+\b")
            self.assertNotIn("--canary", "\n".join(lines))  # no advice for a command that is refused
            row = {"kind": "search", "pack": None, "canary": ("twice",), "adopt": (), "machine": ()}
            pc.MODULES["tools.frontier rank"] = row
            twice = upgrades.pc_lines(args, ["pet:1=+3"])
            pc.MODULES["tools.frontier rank"] = {**row, "canary": ("spool",)}
            lines = upgrades.pc_lines(args, ["pet:1=+3"])
        self.assertIn("`--canary twice` before the `--`", twice[2])
        self.assertEqual(twice[:2] + twice[3:], lines)
        self.assertNotIn("--canary", "\n".join(lines))
        self.assertEqual(lines[0], "on the PC:")
        self.assertIn("pc.py start value-round --decided ", lines[1])
        self.assertTrue(lines[1].endswith("-- tools.frontier rank --acct acctx --when 2026-01-02 --lever pet:1=+3 --held-out 10"))
        self.assertEqual(lines[-3:], ["  .venv/bin/python -m tools.upgrades value --acct acctx --when 2026-01-02",
                                      "then plan with it, on another day with the day of the round:",
                                      "  .venv/bin/python -m tools.upgrades plan --acct acctx --when 2026-01-02"])

    def test_the_pc_accepts_the_printed_command(self):
        """The real table: a named account passes and is told of the canary, without one the PC would refuse."""
        import pc
        args = NS(captures=["a folder"], acct="acctx", season=frontier.SEASON + 1, when="now", account_from=["auto"])
        lines = upgrades.pc_lines(args, ["pet:1=+3", "hero:24:gems=12:8/12:8/10:1", "artifact:played=+2"])
        self.assertEqual(lines[0], "on the PC:")
        self.assertIn("`--canary twice` before the `--`", lines[2])
        words = shlex.split(lines[1])
        self.assertEqual(pc.module_kind("tools.frontier", words[words.index("--") + 2:], "twice"), "search")
        args.acct = None
        lines = upgrades.pc_lines(args, ["pet:1=+3"])
        self.assertIn("THE PC REFUSES THIS COMMAND: tools.frontier rank needs one --acct or --uid (R2)", lines[0])
        self.assertNotIn("--canary", "\n".join(lines))

    def test_the_rule_gets_the_words_of_the_printed_command(self):
        import pc
        args = NS(captures=["a folder"], acct="acctx", season=frontier.SEASON, when="2026-01-02", account_from=["x y"])
        with mock.patch.object(pc, "module_kind") as rule, mock.patch.dict(pc.MODULES, {"tools.frontier rank": {"canary": ()}}):
            line = upgrades.pc_lines(args, ["pet:1=+3"])[1]
        words = shlex.split(line)
        module, *argv = words[words.index("--") + 1:]
        rule.assert_called_once_with(module, argv, None)
        self.assertEqual((module, argv[:2]), ("tools.frontier", ["rank", "a folder"]))

    def test_only_pets_of_the_stage_lines_are_asked(self):
        plan = {"value": {tp.P1: [3], tp.P2: [4], tp.X: [2, 4]}}
        fronts = [tp.front("line", ("w", False, {tp.P2: 5})), tp.front("tower 1", ("t", False, {tp.P1: 5}))]
        self.assertEqual(upgrades.rank_levers_asked(plan, fronts), (["pet:2=+4", "artifact:801=+2", "artifact:801=+4"], [tp.P1]))
        self.assertEqual(upgrades.rank_levers_asked(plan, None)[1], [])


if __name__ == "__main__":
    unittest.main()
