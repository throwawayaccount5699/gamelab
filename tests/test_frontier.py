"""tools.frontier steps 1, 2, 5, 6 and 7 (`report`, `closeness`, `levers`, `check`, `rank --plan`, `rank`): the pure functions and the command on hand-built inputs, no game data."""
import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools import frontier as F, history

UID = 777
TODAY = {"uid": UID, "state": "s-today", "login_ms": 1000, "pack_hash": "pk"}
BUFF = (None, None, "none")  # today's played daily buff (id, level, mode)


def row(line, first, count, category=1, caps=None, phases=(), kind="regular AFK"):
    return {"line": line, "category": category, "first": first, "last": first + count - 1, "count": count,
            "caps": dict(caps or {}), "phases": list(phases), "kind": kind}


# line 2: regular, stages 100..199; line 3: regular, 300..309; line 9: endless of phase 2, 900..999;
# line 11: endless of phase 3 (the current one), 1100..1199; line 12: phase 3, 1200..1299
CATALOG = {"season": 108, "phases": [], "unassigned": [], "lines": [
    row(2, 100, 100, caps={3: 150}), row(3, 300, 10), row(9, 900, 100, 2, phases=[2], kind="Season Apex"),
    row(11, 1100, 100, 2, phases=[3], kind="Season Apex"), row(12, 1200, 100, 2, phases=[3], kind="Season Apex")]}


def doc(wins=3, seeds=3):
    """A stage document: one ranked team with `wins` of `seeds` (no win when 0)."""
    return {"ranking": [{"team": [1, 2, 3, 4, 5], "wins": wins, "seeds": seeds, "damage": 10}]}


def saved(stage, won=True, state="s-today", uid=UID, login_ms=1000, pack="pk", buff=None, what_if=(), file="f.json",
          wins=None):
    """One `saved_entries` row. `state`/`uid`/`login_ms`/`pack` default to today's (a fresh result)."""
    inputs = {"what_if": list(what_if), "pack_hash": pack, "buff": buff or {"mode": "none", "id": None, "level": None}}
    if state is not None or uid is not None:
        inputs["account"] = {"uid": uid, "state": state, "login_ms": login_ms}
    return {"file": file, "stage": stage, "inputs": inputs, "doc": doc(wins if wins is not None else (3 if won else 0))}


def verdicts_of(entries, **kw):
    return F.stage_verdicts(entries, UID, TODAY, kw.get("buff_for", lambda s: BUFF), kw.get("min_wins", 1))


def view(entries, first=100, cur=None, point=0, horizon=30, cap=None, count=100):
    v, _ = verdicts_of(entries)
    r = row(2, first, count)
    return F.line_view(r, first + point if cur is None else cur, point, v, horizon, cap)


def unranked(wins, stage=110, more=(), art=None, **kw):
    """A saved result whose ranked team loses and whose placed team, with `wins`, has no ranking row."""
    e = saved(stage, won=False, **kw)
    team = {"team": [6, 7], "order": [7, 6], "slots": [4, 5, 9], "wins": wins, "seeds": 3, "damage": 8}
    e["doc"]["placed"] = [*more, team]
    e["doc"]["artifacts"] = [{"order": [7, 6], "ranking": [{"artifact": 5, "level": 2, "wins": art, "damage": 9}]}] if art else []
    return e


class Engine(unittest.TestCase):
    """SIM-23: a result of another engine is stale; one without a stamp is of the stock engine."""

    def test_a_result_is_fresh_on_its_own_engine_only(self):
        stamp = {"engine": "luajit x"}
        sure = {**stamp, "confirmed": {"battles": 5}}
        for its, now, fresh in (({}, {}, True), (sure, stamp, True), (sure, {}, False), ({}, stamp, False), (stamp, stamp, False)):
            with self.subTest(its=its, now=now), mock.patch("gamelab.luajit.stamp", return_value=now):
                e = saved(110)
                e["inputs"].update(its)
                self.assertEqual(verdicts_of([e])[0][110]["fresh"], fresh)


class PlacedOnly(unittest.TestCase):
    """A stage won only by a placed team that has no row in `ranking` is no blocker."""

    def test_it_is_won_and_no_blocker(self):
        for wins, won in ((3, True), (1, True), (0, False)):
            v = verdicts_of([unranked(wins)])[0]
            self.assertEqual(v[110]["won"], won)
            self.assertEqual(F.blocker_stages(row(2, 100, 100), 110, 10, v, 30), [] if won else [110])
        self.assertFalse(verdicts_of([unranked(2)], min_wins=3)[0][110]["won"])
        self.assertTrue(verdicts_of([unranked(0, art=3)])[0][110]["won"])  # with another artifact

    def test_a_fresh_one_beats_and_a_stale_one_does_not(self):
        self.assertFalse(verdicts_of([unranked(3, state="old"), saved(110, won=False)])[0][110]["won"])
        self.assertTrue(verdicts_of([unranked(3), saved(110, won=False)])[0][110]["won"])

    def test_the_formation_keeps_its_order_squares_and_artifact(self):
        w = F.saved_winners(unranked(2, art=3)["doc"])
        self.assertEqual([(x["order"], x["slots"], x["artifact"], x["wins"]) for x in w], [([7, 6], [4, 5, 9], 5, 3)])
        worse = {"team": [7, 6], "order": [6, 7], "slots": [1, 2, 3], "wins": 1, "seeds": 3, "damage": 1}
        w = F.saved_winners(unranked(2, more=[worse])["doc"])
        self.assertEqual([(x["order"], x["wins"]) for x in w], [([7, 6], 2)])  # the team's best row, once
        near = F.near_winners(111, row(2, 100, 100), {110: [unranked(3)["doc"]]})
        self.assertEqual(near, [{"order": [7, 6], "slots": (4, 5, 9), "artifact": None}])
        self.assertEqual(F.winning_teams([unranked(3)], UID), {110: (7, 6)})

    def test_a_ranked_team_is_read_as_the_site_reads_it(self):
        from gamelab.web.data import winners
        d = doc(0)
        d["placed"] = [{"team": [5, 4, 3, 2, 1], "order": [5, 4, 3, 2, 1], "slots": None, "wins": 3, "seeds": 3, "damage": 8}]
        self.assertEqual(F.saved_winners(d), winners(d))
        self.assertEqual(len(F.saved_winners(d)), 1)


class LineView(unittest.TestCase):
    def test_next_stage_won(self):
        v = view([saved(110), saved(111, won=False)], point=10)
        self.assertEqual((v["marks"], v["next_won"], v["blockers"]), ("W.?", True, 1))

    def test_next_stage_is_a_blocker_and_its_prize(self):
        v = view([saved(110, won=False)] + [saved(s) for s in range(111, 114)] + [saved(114, won=False)], point=10)
        self.assertEqual((v["marks"][:6], v["next_won"], v["blockers"], v["prizes"]), (".WWW.?", False, 2, [3, 0]))

    def test_unknown_stage_ends_the_playable_run(self):
        # 110 won, 111 unknown, 112 a blocker behind it: not counted
        v = view([saved(110), saved(112, won=False)], point=10)
        self.assertEqual((v["marks"], v["blockers"]), ("W?", 0))

    def test_unknown_next_stage(self):
        v = view([saved(120, won=False)], point=10)
        self.assertEqual((v["marks"], v["next_won"], v["blockers"]), ("?", False, 0))

    def test_prize_stops_at_an_unknown_stage(self):
        v = view([saved(110, won=False), saved(111), saved(112)], point=10)
        self.assertEqual(v["prizes"], [2])

    def test_prize_runs_past_the_horizon(self):
        v = view([saved(110, won=False)] + [saved(s) for s in range(111, 125)], point=10, horizon=2)
        self.assertEqual((v["marks"], v["prizes"], v["stages"]), (".W", [14], 2))

    def test_horizon_past_the_line_end(self):
        v = view([saved(s) for s in range(195, 200)], point=95, horizon=30)
        self.assertEqual((v["marks"], v["stages"], v["cut"]), ("WWWWW", 5, True))

    def test_horizon_past_the_phase_cap(self):
        v = view([saved(s) for s in range(120, 130)], point=20, horizon=30, cap=124)
        self.assertEqual((v["marks"], v["stages"], v["cut"]), ("WWWWW", 5, True))

    def test_position_past_the_cap_has_an_empty_view(self):
        v = view([saved(130)], point=30, cap=124)
        self.assertEqual((v["marks"], v["stages"], v["blockers"], v["next_won"]), ("", 0, 0, False))

    def test_horizon_inside_the_line_is_not_cut(self):
        self.assertFalse(view([saved(110)], point=10, horizon=30)["cut"])

    def test_cur_stage_not_first_plus_point_is_counted_and_not_trusted_off_the_line(self):
        self.assertTrue(view([saved(112)], point=10, cur=112)["mismatch"])
        v = view([saved(110)], point=10, cur=5000)  # off the line: the position is first + point
        self.assertEqual((v["mismatch"], v["number"], v["marks"]), (True, 11, "W?"))
        self.assertFalse(view([saved(110)], point=10)["mismatch"])

    def test_cleared_and_ahead_counts(self):
        v = view([saved(105), saved(106, won=False), saved(110), saved(115, won=False)], point=10)
        self.assertEqual((v["cleared"], v["cleared_won"], v["ahead"], v["ahead_fresh"]), (2, 1, 2, 2))


class Verdicts(unittest.TestCase):
    def test_opposite_verdicts_in_one_tier_make_a_won_stage_and_a_conflict(self):
        v, _ = verdicts_of([saved(110, True, file="a"), saved(110, False, file="b")])
        self.assertEqual(v[110], {"won": True, "fresh": True, "results": 2, "conflict": True, "overruled": False})

    def test_fresh_loss_overrules_a_stale_winner(self):
        v, _ = verdicts_of([saved(110, True, state="old"), saved(110, False)])
        self.assertEqual((v[110]["won"], v[110]["fresh"], v[110]["overruled"], v[110]["conflict"]),
                         (False, True, True, False))

    def test_fresh_winner_beats_a_stale_loss(self):
        v, _ = verdicts_of([saved(110, False, state="old"), saved(110, True)])
        self.assertEqual((v[110]["won"], v[110]["fresh"], v[110]["overruled"]), (True, True, True))

    def test_stale_only_stage_is_not_fresh(self):
        v, _ = verdicts_of([saved(110, True, state="old")])
        self.assertEqual((v[110]["won"], v[110]["fresh"], v[110]["overruled"]), (True, False, False))

    def test_every_freshness_key(self):
        for kw in ({"state": "x"}, {"uid": 1}, {"login_ms": 5}, {"pack": "other"}, {"state": None, "uid": None},
                   {"buff": {"mode": "computed", "id": 97, "level": 3}}):
            v, sk = verdicts_of([saved(110, **kw)])
            if kw.get("uid", UID) not in (UID, None):  # another uid is left out, not stale
                self.assertEqual((v, sk["other uid"]), ({}, 1), kw)
            else:
                self.assertFalse(v[110]["fresh"], kw)

    def test_buff_is_looked_up_only_when_the_account_matches(self):
        calls = []
        verdicts_of([saved(110, state="old"), saved(111)], buff_for=lambda s: calls.append(s) or BUFF)
        self.assertEqual(calls, [111])

    def test_played_buff_must_equal_todays(self):
        saved_buff = {"mode": "computed", "id": 97, "level": 4}
        v, _ = verdicts_of([saved(110, buff=saved_buff)], buff_for=lambda s: (97, 4, "computed"))
        self.assertTrue(v[110]["fresh"])
        v, _ = verdicts_of([saved(110, buff=saved_buff)], buff_for=lambda s: (97, 5, "computed"))
        self.assertFalse(v[110]["fresh"])

    def test_what_if_and_other_uid_are_left_out_and_counted(self):
        v, sk = verdicts_of([saved(110, what_if=["84:epLevel=+10"]), saved(111, uid=999), saved(112)])
        self.assertEqual(sorted(v), [112])
        self.assertEqual(dict(sk), {"what_if": 1, "other uid": 1})

    def test_a_result_with_no_uid_is_eligible(self):
        v, sk = verdicts_of([saved(110, state=None, uid=None)])
        self.assertEqual((v[110]["won"], v[110]["fresh"], dict(sk)), (True, False, {}))

    def test_malformed_and_unnumbered_results_are_counted(self):
        bad = {"file": "x", "stage": 110, "inputs": {}, "doc": {"nothing": 1}}
        v, sk = verdicts_of([bad, dict(saved(111), stage="oops")])
        self.assertEqual((v, dict(sk)), ({}, {"malformed": 1, "no stage number": 1}))

    def test_min_wins(self):
        v, _ = verdicts_of([saved(110, wins=2)], min_wins=1)
        self.assertTrue(v[110]["won"])
        v, _ = verdicts_of([saved(110, wins=2)], min_wins=3)
        self.assertFalse(v[110]["won"])

    def test_a_result_with_no_winner_is_a_saved_blocker(self):
        v, _ = verdicts_of([saved(110, won=False)])
        self.assertFalse(v[110]["won"])


class Report(unittest.TestCase):
    def report(self, progress, entries, phase=3, horizon=30, **kw):
        v, sk = verdicts_of(entries)
        return F.build_report(progress, CATALOG, phase, v, sk, horizon, **kw)

    def test_lines_in_progress_and_the_outcome_line(self):
        entries = [saved(110), saved(111, won=False), saved(305), saved(105, won=False), saved(102)]
        rep = self.report({2: {"cur": 110, "point": 10}, 3: {"cur": 305, "point": 5}}, entries)
        self.assertEqual((rep["lines_in_progress"], rep["next_won"], rep["blockers"]), (2, 2, 1))
        self.assertEqual(F.report_lines(rep)[0],
                         "lines in progress 2; next stage has a saved winner on 2 of 2; blockers within 30 stages: 1;"
                         " saved verdicts from today's login: 3 of 3; cleared stages that had a saved winner: 1 of 2")

    def test_line_at_zero_points_is_not_in_progress(self):
        rep = self.report({2: {"cur": 100, "point": 0}, 11: {"cur": 0, "point": 0}}, [saved(100)])
        self.assertEqual((rep["lines_in_progress"], rep["lines_not_counted"]), (0, {"at 0 points": 2}))

    def test_earlier_phase_line_is_listed_not_counted(self):
        rep = self.report({9: {"cur": 920, "point": 20}, 11: {"cur": 1105, "point": 5}}, [saved(905), saved(1105)])
        self.assertEqual((rep["lines_in_progress"], rep["lines_not_counted"], rep["earlier_phase"]),
                         (1, {"earlier phase": 1}, [(9, 20)]))
        text = "\n".join(F.report_lines(rep, verbose=True))
        self.assertIn("earlier-phase line 9: 20 points (listed, not counted)", text)
        self.assertNotIn("earlier-phase line", "\n".join(F.report_lines(rep)))

    def test_cleared_stages_count_earlier_phase_lines_too(self):
        rep = self.report({9: {"cur": 920, "point": 20}}, [saved(905), saved(906, won=False), saved(950)])
        self.assertEqual((rep["lines_in_progress"], rep["cleared"], rep["cleared_won"]), (0, 2, 1))

    def test_no_phase_counts_only_regular_lines(self):
        rep = self.report({2: {"cur": 105, "point": 5}, 11: {"cur": 1105, "point": 5}}, [], phase=None)
        self.assertEqual((rep["lines_in_progress"], rep["lines_not_counted"]), (1, {"earlier phase": 1}))

    def test_line_not_in_the_catalog_is_counted(self):
        rep = self.report({99: {"cur": 1, "point": 3}}, [])
        self.assertEqual(rep["lines_not_counted"], {"not in the catalog": 1})

    def test_phase_cap_cuts_the_horizon(self):
        rep = self.report({2: {"cur": 140, "point": 40}}, [saved(s) for s in range(140, 161)])
        v = rep["lines"][0]
        self.assertEqual((v["stages"], v["cut"], rep["cut_lines"]), (11, True, 1))  # cap 150 of phase 3

    def test_cur_stage_mismatch_is_counted_and_printed(self):
        rep = self.report({2: {"cur": 111, "point": 10}}, [saved(111)])
        self.assertEqual(rep["mismatch_lines"], 1)
        self.assertIn("curStageID differs from first + point on 1 of 1 lines", F.report_lines(rep)[4])

    def test_conflicts_are_counted(self):
        rep = self.report({2: {"cur": 110, "point": 10}}, [saved(110), saved(110, False), saved(111, state="o"),
                                                           saved(111, False)])
        self.assertEqual((rep["conflicts"], rep["overruled"]), (1, 1))

    def test_default_output_has_no_stage_numbers_and_verbose_has_relative_ones(self):
        rep = self.report({2: {"cur": 110, "point": 10}}, [saved(110, won=False), saved(111)])
        self.assertEqual(len(F.report_lines(rep)), 5)
        self.assertEqual(len(F.report_lines(rep, verbose=True)), 6)
        self.assertIn("at stage 11", F.report_lines(rep, verbose=True)[5])
        self.assertNotIn("lines", F.public(rep))
        self.assertEqual(F.public(rep, verbose=True)["lines"][0]["number"], 11)
        self.assertNotIn("line", F.public(rep, verbose=True)["lines"][0])

    def test_read_progress_takes_the_season_and_the_first_entry_of_a_line(self):
        def info(t, cur, p):
            return SimpleNamespace(type=t, curStageID=cur, point=p)
        user = SimpleNamespace(stages=[SimpleNamespace(season=108, stageLineInfos=[info(2, 5, 4), info(2, 9, 9)]),
                                       SimpleNamespace(season=107, stageLineInfos=[info(3, 1, 1)])])
        self.assertEqual(F.read_progress(user, 108), {2: {"cur": 5, "point": 4}})
        self.assertEqual(F.read_progress(user, 106), {})


def ctx(progress=None, phase=3, buff_for=lambda s: BUFF):
    return {"today": TODAY, "uid": UID, "progress": progress or {2: {"cur": 110, "point": 10}},
            "catalog": CATALOG, "phase": phase, "buff_for": buff_for}


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "lineup"
        self.dir.mkdir()
        self.json = Path(self.tmp.name) / "out" / "report.json"

    def write(self, name, entries_or_text):
        if isinstance(entries_or_text, str):
            (self.dir / name).write_text(entries_or_text, encoding="utf-8")
            return
        top = {"inputs": entries_or_text[0]["inputs"], "stages": {str(e["stage"]): e["doc"] for e in entries_or_text}}
        (self.dir / name).write_text(json.dumps(top), encoding="utf-8")

    def run_main(self, *argv, context=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "load_context", return_value=context if context is not None else ctx()):
            try:
                code = F.main(["report", "--results", str(self.dir), "--json", str(self.json), *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_counts_are_printed_and_written(self):
        self.write("a.json", [saved(110), saved(111, won=False)])
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("lines in progress 1; next stage has a saved winner on 1 of 1; blockers within "
                                       "30 stages: 1; saved verdicts from today's login: 2 of 2;"), out)
        rep = json.loads(self.json.read_text(encoding="utf-8"))
        self.assertEqual((rep["lines_in_progress"], rep["blockers"], rep["files"]), (1, 1, 1))

    def test_default_output_has_no_uid_or_absolute_stage(self):
        self.write("a.json", [saved(110), saved(1111, won=False)])
        _, out, _ = self.run_main()
        text = self.json.read_text(encoding="utf-8") + out
        self.assertNotIn(str(UID), text)
        self.assertNotIn("1111", text)

    def test_no_saved_results_gives_zeros_and_exit_0(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("next stage has a saved winner on 0 of 1; blockers within 30 stages: 0; saved verdicts from "
                      "today's login: 0 of 0; cleared stages that had a saved winner: 0 of 0", out)

    def test_unreadable_json_and_a_file_with_no_stages(self):
        self.write("bad.json", "{not json")
        self.write("none.json", json.dumps({"inputs": {}}))
        self.write("ok.json", [saved(110)])
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("saved results read: 3 files (2 unreadable)", out)

    def test_no_results_folder_at_all(self):
        self.dir = Path(self.tmp.name) / "missing"
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("saved results read: 0 files", out)

    def test_what_if_and_other_uid_are_excluded_and_printed(self):
        self.write("a.json", [saved(110, what_if=["x"])])
        self.write("b.json", [saved(111, uid=5)])
        _, out, _ = self.run_main()
        self.assertIn("left out: other uid 1, what_if 1", out)

    def test_horizon_option(self):
        self.write("a.json", [saved(110), saved(111, won=False), saved(112, won=False)])
        _, out, _ = self.run_main("--horizon", "2")
        self.assertIn("blockers within 2 stages: 1;", out)

    def test_horizon_0_exits_2(self):
        code, _, err = self.run_main("--horizon", "0")
        self.assertEqual(code, 2)
        self.assertIn("--horizon", err)
        self.assertFalse(self.json.exists())

    def test_min_wins_0_exits_2(self):
        self.assertEqual(self.run_main("--min-wins", "0")[0], 2)

    def test_no_login_or_no_template_exits_1(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "load_context", return_value=None):
            code = F.main(["report", "--results", str(self.dir), "--json", str(self.json)])
        self.assertEqual((code, out.getvalue()), (1, ""))
        self.assertFalse(self.json.exists())

    def test_json_inside_the_repo_is_refused(self):
        from gamelab.paths import InsideRepoError, REPO_ROOT
        with self.assertRaises(InsideRepoError), mock.patch.object(F, "load_context", return_value=ctx()):
            F.main(["report", "--results", str(self.dir), "--json", str(REPO_ROOT / "frontier.json")])

    def test_without_json_the_file_lands_in_the_folder_load_context_switched_to(self):
        stale, hot = Path(self.tmp.name) / "stale", Path(self.tmp.name) / "hot"
        state = {"folder": stale}

        def switching(args, err):
            state["folder"] = hot  # load_context moves the work folder to the hot-update one
            return ctx()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch("gamelab.paths.work_dir", lambda *parts: state["folder"].joinpath(*parts)), \
                mock.patch.object(F, "load_context", side_effect=switching):
            code = F.main(["report", "--results", str(self.dir)])
        self.assertEqual(code, 0)
        self.assertTrue((hot / "frontier" / "report.json").exists())
        self.assertFalse((stale / "frontier" / "report.json").exists())

    def test_json_path_is_written_where_given(self):
        self.assertEqual(self.run_main()[0], 0)
        self.assertTrue(self.json.exists())

    def test_bad_account_from_exits_2(self):
        code, _, err = self.run_main("--account-from", str(Path(self.tmp.name) / "nowhere"))
        self.assertEqual(code, 2)
        self.assertIn("not a folder", err)

    def test_verbose_adds_relative_numbers(self):
        self.write("a.json", [saved(110, won=False)])
        _, out, _ = self.run_main("--verbose")
        self.assertIn("at stage 11, next 2 stages .?", out)
        self.assertIn("lines", json.loads(self.json.read_text(encoding="utf-8")))


class LoadContext(unittest.TestCase):
    """`load_context` with the game's readers replaced: what it asks of them, and when it gives up."""

    def args(self, **kw):
        base = dict(captures=["/c1"], uid=None, account_from=None, season=108, when="now")
        return SimpleNamespace(**{**base, **kw})

    def patches(self, **over):
        from gamelab.sim import host
        from tools import accounts, check_stage, lineup, phase_buff, stage_lines
        from gamelab.server import codec
        user = SimpleNamespace(stages=[SimpleNamespace(season=108, stageLineInfos=[
            SimpleNamespace(type=2, curStageID=110, point=10)])])
        acc = {"data": SimpleNamespace(self=SimpleNamespace(players=[SimpleNamespace(buffs=[])])), "uid": UID,
               "user": user, "user_ms": 1000, "note": "n", "name": None}
        self.read = mock.Mock(return_value=over.get("acc", acc))
        stack = contextlib.ExitStack()
        for target, value in ((check_stage, ("_switch_to_hotupdate", mock.Mock())),
                              (host, ("available", mock.Mock(return_value=over.get("available", True)))),
                              (host, ("pool", mock.Mock(return_value="pool"))),
                              (host, ("new_runtime", mock.Mock())), (host, ("load", mock.Mock())),
                              (codec, ("request_key", mock.Mock(return_value=over.get("key", b"k")))),
                              (accounts, ("read_account", self.read)),
                              (accounts.registry, ("load", mock.Mock(return_value=over.get("table", {})))),
                              (accounts.registry, ("settings", mock.Mock(return_value=over.get("conf", {})))),
                              *(((accounts.registry, ("require_adopted", mock.Mock())),) if over.get("adopted", True) else ()),
                              (lineup, ("play_account", mock.Mock(return_value=(acc["data"], {})))),
                              (lineup, ("account_info", mock.Mock(return_value={"state": "st"}))),
                              (lineup, ("pack_hash", mock.Mock(return_value="pk"))),
                              (stage_lines, ("load_catalog", mock.Mock(return_value=CATALOG))),
                              (phase_buff, ("load_config", mock.Mock(return_value={"phases": []}))),
                              (phase_buff, ("phase_at", mock.Mock(return_value={"phase": 3})))):
            stack.enter_context(mock.patch.object(target, *value))
        self.addCleanup(stack.close)

    def load(self, **kw):
        errs = []
        got = F.load_context(self.args(**kw), errs.append)
        return got, errs

    def test_reads_the_account_and_the_position(self):
        self.patches()
        got, errs = self.load()
        self.assertEqual(errs, [])
        self.assertEqual((got["uid"], got["phase"], got["progress"], got["today"]),
                         (UID, 3, {2: {"cur": 110, "point": 10}},
                          {"uid": UID, "state": "st", "login_ms": 1000, "pack_hash": "pk"}))

    def test_uid_and_account_from_reach_read_account(self):
        self.patches()
        self.load(uid=42, account_from=["none"])
        self.assertEqual(self.read.call_args.args, ([Path("/c1")], "pool", b"k"))
        self.assertEqual((self.read.call_args.kwargs["uid"], self.read.call_args.kwargs["account_from"]),
                         (42, ["none"]))
        self.load()
        self.assertEqual((self.read.call_args.kwargs["uid"], self.read.call_args.kwargs["account_from"]),
                         (None, "auto"))

    def test_two_accounts_and_no_choice_exit_2(self):  # ENV-2 step 7
        from gamelab import accounts as registry
        self.patches()
        self.read.side_effect = registry.AccountError("2 accounts found (acct1, acct2): choose one with --acct NAME")
        errs = []
        with self.assertRaises(SystemExit) as cm:
            F.load_context(self.args(acct=None), errs.append)
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("acct1, acct2", errs[0])

    def test_unregistered_account_is_refused_when_a_registry_exists(self):
        self.patches(table={"acct1": 5})
        errs = []
        with self.assertRaises(SystemExit) as cm:
            F.load_context(self.args(), errs.append)
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("not registered", errs[0])

    def test_a_flat_layout_with_a_registry_is_refused_naming_adopt(self):  # ENV-2 review fix 1
        import tempfile
        self.patches(table={"acct1": UID}, adopted=False)
        acc = {"data": SimpleNamespace(self=SimpleNamespace(players=[SimpleNamespace(buffs=[])])), "uid": UID,
               "user": SimpleNamespace(stages=[]), "user_ms": 1, "note": "n", "name": "acct1"}
        self.read.return_value = acc
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "frontier").mkdir()
            (Path(t) / "frontier" / "report.json").write_text("{}")
            errs = []
            with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": t}):
                with self.assertRaises(SystemExit) as cm:
                    F.load_context(self.args(acct="acct1"), errs.append)
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("tools.accounts adopt", errs[0])

    def test_name_and_unlabelled_uid_reach_the_context(self):
        acc = {"data": SimpleNamespace(self=SimpleNamespace(players=[SimpleNamespace(buffs=[])])), "uid": UID,
               "user": SimpleNamespace(stages=[]), "user_ms": 1, "note": "n", "name": "acct1"}
        self.patches(acc=acc, table={"acct1": UID, "acct2": 99}, conf={"acct1": {"unlabelled": True}})
        args = self.args(acct="acct1")
        got = F.load_context(args, [].append)
        self.assertEqual((got["name"], got["unlabelled"], args.area_name), ("acct1", UID, "acct1"))
        self.assertEqual(self.read.call_args.kwargs["acct"], "acct1")

    def test_no_login_gives_none(self):
        self.patches()
        self.read.side_effect = ValueError("no login reply (Dn_User) in the captures")
        got, errs = self.load()
        self.assertIsNone(got)
        self.assertIn("no login reply", errs[0])

    def test_no_template_gives_none(self):
        self.patches(acc={"data": None, "note": "uid 1", "uid": 1, "name": None})
        got, errs = self.load()
        self.assertIsNone(got)
        self.assertIn("no template", errs[0])

    def test_no_pack_and_no_key_give_none(self):
        self.patches(available=False)
        self.assertIsNone(self.load()[0])
        self.patches(key=None)
        got, errs = self.load()
        self.assertIsNone(got)
        self.assertIn("no request key", errs[0])

    def test_no_capture_folder_gives_none(self):
        self.patches()
        with mock.patch("pathlib.Path.glob", return_value=iter(())):
            got, errs = self.load(captures=[])
        self.assertIsNone(got)
        self.assertIn("no capture folders", errs[0])


class UnlabelledResults(unittest.TestCase):
    """ENV-2 step 7: a result with no account recorded counts for the `unlabelled` account and not for the others."""

    def entries(self):
        e = saved(100, uid=None, state=None)  # no account recorded
        self.assertNotIn("account", e["inputs"])
        return [e]

    def test_stage_verdicts(self):
        mine = F.stage_verdicts(self.entries(), UID, TODAY, lambda s: BUFF, 1, UID)[0]
        other = F.stage_verdicts(self.entries(), 99, TODAY, lambda s: BUFF, 1, UID)
        self.assertEqual(sorted(mine), [100])
        self.assertEqual((other[0], other[1]["other uid"]), ({}, 1))

    def test_winning_teams_and_stage_docs(self):
        self.assertEqual(sorted(F.stage_docs(self.entries(), UID, UID)), [100])
        self.assertEqual(F.stage_docs(self.entries(), 99, UID), {})
        self.assertEqual(F.winning_teams(self.entries(), 99, UID), {})
        self.assertEqual(sorted(F.winning_teams(self.entries(), UID, UID)), [100])

    def test_no_unlabelled_account_counts_for_everyone_as_today(self):
        self.assertEqual(sorted(F.stage_docs(self.entries(), 99)), [100])
        self.assertEqual(sorted(F.stage_verdicts(self.entries(), 99, TODAY, lambda s: BUFF)[0]), [100])


class ScriptHelp(unittest.TestCase):
    def test_the_file_runs_as_a_script(self):  # ENV-2 review fix 8: the gamelab import follows the sys.path insert
        import subprocess
        r = subprocess.run([sys.executable, str(Path(F.__file__)), "--help"], capture_output=True, text=True,
                           cwd=tempfile.gettempdir())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("closeness", r.stdout)


class WriteArea(unittest.TestCase):
    def test_outputs_go_to_the_account_folder_and_none_without_a_registry(self):
        import tempfile
        from gamelab import paths
        with tempfile.TemporaryDirectory() as t, mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": t}):
            for name, rel in (("acct1", "frontier/acct1/x.json"), (None, "frontier/x.json")):
                F._write(SimpleNamespace(json=None, area_name=name), "x.json", {"a": 1})
                self.assertTrue((paths.work_dir() / rel).is_file(), rel)


# ---- step 2: closeness ---------------------------------------------------------------------------------------------

def mon(share=None, hp_max=100, left=None, loss=0, key="monster"):
    """One oppoDyns entry: `share` as hpPct (10000 = full), or `left` as dyn.hpLeft."""
    dyn = {"hpMax": hp_max}
    if left is not None:
        dyn["hpLeft"] = left
    elif share is not None:
        dyn["pct"] = {"hpPct": int(share * 10000)}
    u = {"unitKey": {key: {"tid": 1}}, "dyn": dyn, "stat": {"hpLoss": loss}}
    if hp_max is None:
        del dyn["hpMax"]
    return u


def out_of(*units, rounds=1):
    r = {"oppoDyns": list(units), "selfDyns": [{"unitKey": {"player": {}}}]}
    return {"rounds": [dict(r) for _ in range(rounds)], "battleSecs": 30}


class Detail(unittest.TestCase):
    def test_hp_pct_units_weighted_by_hp_max(self):
        d = F.detail(out_of(mon(0.5, 100, loss=50), mon(0.0, 300, loss=300), mon(1.0, 100)))
        self.assertEqual((d["units"], d["alive"]), (3, 2))
        self.assertAlmostEqual(d["share"], 150 / 500)  # (0.5*100 + 0 + 1*100) / 500
        self.assertAlmostEqual(d["loss"], 350 / 500)

    def test_hp_left_negative_is_clamped_to_zero(self):
        d = F.detail(out_of(mon(left=-40, hp_max=200), mon(left=100, hp_max=200)))
        self.assertEqual((d["units"], d["alive"]), (2, 1))
        self.assertAlmostEqual(d["share"], 100 / 400)

    def test_hp_max_zero_or_missing_counts_but_has_no_share(self):
        d = F.detail(out_of(mon(0.5, 0), mon(0.5, None), mon(0.25, 100)))
        self.assertEqual((d["units"], d["alive"]), (3, 1))
        self.assertAlmostEqual(d["share"], 0.25)
        d = F.detail(out_of(mon(0.5, 0)))
        self.assertEqual((d["units"], d["alive"], d["share"], d["loss"]), (1, 0, None, None))

    def test_no_oppo_dyns_is_zero_units_and_no_share(self):
        self.assertEqual(F.detail({"rounds": [{"selfDyns": []}]}), {"units": 0, "alive": 0, "share": None, "loss": None})

    def test_the_last_of_two_rounds_is_read(self):
        out = {"rounds": [{"oppoDyns": [mon(1.0)]}, {"oppoDyns": [mon(0.2), mon(0.2)]}]}
        d = F.detail(out)
        self.assertEqual(d["units"], 2)
        self.assertAlmostEqual(d["share"], 0.2)

    def test_a_spawn_monster_is_not_counted(self):
        d = F.detail(out_of(mon(0.5), mon(1.0, key="spawnMonster"), mon(1.0, key="player")))
        self.assertEqual(d["units"], 1)
        self.assertAlmostEqual(d["share"], 0.5)

    def test_malformed_output_returns_none_and_never_raises(self):
        for bad in (None, 5, [], {}, {"rounds": []}, {"rounds": [None]}, {"rounds": "x"},
                    {"rounds": [{"oppoDyns": 5}]}):
            self.assertIsNone(F.detail(bad), bad)
        self.assertEqual(F.detail({"rounds": [{"oppoDyns": [None, {"unitKey": 1}, {"unitKey": {"monster": 1}, "dyn": 3}]}]})["units"], 1)


class FakeHost:
    def __init__(self):
        self.outs, self.calls = [], []
        self.shape = "shape"

    def run(self, lua, msg, ults=None):
        self.calls.append((lua, msg, ults))
        o = self.outs.pop(0)
        if isinstance(o, Exception):
            raise o
        return o

    def lua_shape(self, d):
        return d

    def new_runtime(self):
        return "rt"


class Tap(unittest.TestCase):
    def test_delegates_and_keeps_the_last_output(self):
        h = FakeHost()
        h.outs = [{"result": 1}]
        t = F._Tap(h)
        self.assertEqual((t.lua_shape("d"), t.new_runtime(), t.shape), ("d", "rt", "shape"))
        self.assertEqual(t.run("L", {"m": 1}, ults="u"), {"result": 1})
        self.assertEqual((t.last, h.calls), ({"result": 1}, [("L", {"m": 1}, "u")]))

    def test_cleared_after_a_host_error(self):
        h = FakeHost()
        h.outs = [{"result": 1}, RuntimeError("boom")]
        t = F._Tap(h)
        t.run("L", {})
        with self.assertRaises(RuntimeError):
            t.run("L", {})
        self.assertIsNone(t.last)


# a store with the columns closeness reads
class Store:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript("""CREATE TABLE battles (battle_key, result, seed, data_blob, team_blob, units,
            artifact_id, artifact_level, artifact_swap, ults, pack_hash, error, engine_digest);
            CREATE TABLE sightings (battle_key, stage, source, site);
            CREATE TABLE runs (engine_digest, options);""")
        self.n = 0

    def add(self, cfg, result, stage=100, seed=1, data="d", pack="pk", error=None, site="team", source="optimizer",
            engine=None):
        self.n += 1
        key = f"k{self.n:04d}"
        self.db.execute("INSERT INTO battles VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (key, result, seed, data, "t", f'[["hero",{cfg},1]]', 1, 25, 0, '"u"', pack, error,
                         engine or history.engine_digest()))
        self.db.execute("INSERT INTO sightings VALUES (?,?,?,?)", (key, str(stage), source, site))
        return key

    def fill(self, negatives=30, stage=100, **kw):
        """A configuration 1 with a win and a loss, and `negatives` losing configurations 10..."""
        w = self.add(1, 1, stage, seed=2, **kw)
        p = self.add(1, 2, stage, **kw)
        ns = [self.add(10 + i, 2, stage, **kw) for i in range(negatives)]
        return w, p, ns


class Selection(unittest.TestCase):
    def pick(self, st, stage=100):
        return F.pick_set(F.stage_rows(st.db, stage, "pk"))

    def test_the_full_set(self):
        st = Store()
        w, p, ns = st.fill(32)
        got, why = self.pick(st)
        self.assertEqual((got["witness"]["key"], got["positive"]["key"], [n["key"] for n in got["negatives"]]),
                         (w, p, ns[:30]))

    def test_battles_of_the_other_engine_are_no_rows_and_older_ones_of_this_engine_are(self):
        st = Store()
        st.db.executemany("INSERT INTO runs VALUES (?,?)", [
            ("old", None), ("older", '{"top":20}'), ("jit", '{"engine":"luajit x","top":20}'), ("jit2", '{"engine":"luajit y"}')])
        stock = {st.add(1, 1, engine="old"), st.add(2, 2, engine="older"), st.add(3, 2)}
        jit = {st.add(4, 2, engine="jit"), st.add(5, 2, engine="jit2")}
        self.assertEqual({r["key"] for r in F.stage_rows(st.db, 100, "pk")}, stock)
        with mock.patch("gamelab.luajit.stamp", return_value={"engine": "luajit z"}):
            self.assertEqual({r["key"] for r in F.stage_rows(st.db, 100, "pk")}, jit)

    def test_wins_only_and_losses_only_give_no_set(self):
        st = Store()
        st.add(1, 1)
        st.add(2, 1)
        self.assertEqual(self.pick(st), (None, "no positive"))
        st = Store()
        for i in range(40):
            st.add(10 + i, 2)
        self.assertEqual(self.pick(st), (None, "no positive"))

    def test_29_negatives_is_enough_for_25_and_24_is_not(self):
        st = Store()
        st.fill(29)
        self.assertEqual(len(self.pick(st)[0]["negatives"]), 29)
        st = Store()
        st.fill(24)
        self.assertEqual(self.pick(st), (None, "few negatives"))

    def test_a_negative_whose_configuration_wins_elsewhere_is_not_one(self):
        st = Store()
        st.fill(30)
        st.add(10, 1, seed=9)  # configuration 10 won on another seed: it is a team that can win
        got, _ = self.pick(st)
        self.assertEqual(len(got["negatives"]), 29)
        self.assertNotIn(10, {json.loads(n["units"])[0][1] for n in got["negatives"]})

    def test_another_packs_rows_and_error_rows_are_left_out(self):
        st = Store()
        st.fill(30, pack="other")
        self.assertEqual(self.pick(st), (None, "no positive"))
        st = Store()
        w, p, _ = st.fill(0)
        for i in range(30):
            st.add(10 + i, None, error="boom")
        for i in range(5):
            st.add(50 + i, 2, error="boom")
        self.assertEqual(self.pick(st), (None, "few negatives"))

    def test_losses_must_be_site_team_and_share_data_blob_and_seed(self):
        st = Store()
        st.fill(30, site="screen")
        st.add(1, 1)  # a win at site team, no loss of it there
        self.assertEqual(self.pick(st), (None, "no positive"))
        st = Store()
        st.fill(30)
        st.add(99, 2, data="other")  # another data blob: its own group
        self.assertEqual(len(self.pick(st)[0]["negatives"]), 30)

    def test_the_same_store_gives_the_same_sets(self):
        st = Store()
        for stage in (100, 101, 102):
            st.fill(30, stage=stage)
        a = F.select_sets(st.db, "pk", 2)
        b = F.select_sets(st.db, "pk", 2)
        self.assertEqual(a, b)
        self.assertEqual([s["stage"] for s in a[0]], [100, 101])
        self.assertEqual(F.battles_in(a[0]), 64)

    def test_stages_passed_over_are_counted_by_reason(self):
        st = Store()
        st.fill(30, stage=100)
        st.fill(3, stage=101)
        st.add(1, 1, stage=102)
        sets, skipped = F.select_sets(st.db, "pk", 40)
        self.assertEqual(([s["stage"] for s in sets], dict(skipped)), ([100], {"few negatives": 1, "no positive": 1}))


def played(result, share=None, damage=0, secs=10):
    return {"result": result, "damage": damage, "secs": secs, "detail": None if share is None else {"share": share}}


class Ranking(unittest.TestCase):
    def test_rank_three_is_a_hit_and_four_a_miss(self):
        negs = [played(2, s) for s in (0.1, 0.2, 0.9, 0.9)]
        self.assertEqual(F.rank_of(played(2, 0.3), negs)[0], 3)
        self.assertEqual(F.rank_of(played(2, 0.95), negs)[0], 5)
        self.assertEqual(F.rank_of(played(2, 0.15), negs)[0], 2)

    def test_ties_count_against_the_positive(self):
        negs = [played(2, 0.5), played(2, 0.5), played(2, 0.6)]
        self.assertEqual(F.rank_of(played(2, 0.5), negs)[0], 3)

    def test_a_none_share_ranks_last(self):
        negs = [played(2, 0.9), played(2, 0.8)]
        self.assertEqual(F.rank_of(played(2, None), negs)[0], 3)
        self.assertEqual(F.rank_of(played(2, 0.99), [played(2, None)])[0], 1)

    def test_damage_and_seconds_rank_descending(self):
        negs = [played(2, 0.5, damage=d, secs=s) for d, s in ((10, 5), (30, 50))]
        self.assertEqual(F.rank_of(played(2, 0.5, damage=20, secs=20), negs), (3, 2, 2))

    def set_of(self, n=30):
        k = lambda x: {"key": x}  # noqa: E731
        return {"stage": 1, "witness": k("w"), "positive": k("p"), "negatives": [k(f"n{i}") for i in range(n)]}

    def all_played(self, pos_share, neg_share=0.5, n=30, witness=1, positive=2):
        d = {"w": played(witness), "p": played(positive, pos_share)}
        d.update({f"n{i}": played(2, neg_share) for i in range(n)})
        return d

    def test_pass_when_a_beats_b(self):
        sets = [self.set_of() for _ in range(5)]
        res = F.score_sets(sets, self.all_played(0.1))
        self.assertEqual((res["counted"], res["A"], res["B"], res["pass"]), (5, 5, 0, True))  # B ties on damage 0: all rank 31

    def test_pass_and_fail_lines(self):
        sets = [self.set_of() for _ in range(5)]
        p = self.all_played(0.1)
        for i in range(30):  # negatives out-damage the positive, so B misses
            p[f"n{i}"]["damage"] = 5
        p["p"]["damage"] = 1
        res = F.score_sets(sets, p)
        self.assertEqual((res["A"], res["B"], res["pass"]), (5, 0, True))
        self.assertEqual(F.closeness_lines(res)[-1], "PASS")
        res = F.score_sets(sets, self.all_played(0.9))
        self.assertEqual((res["A"], res["pass"]), (0, False))
        self.assertEqual(F.closeness_lines(res)[-1], "FAIL")

    def test_drops_and_the_25_floor(self):
        sets = [self.set_of(), self.set_of(), self.set_of(), self.set_of(26), self.set_of(26)]
        p = self.all_played(0.1)
        sets[0]["witness"] = {"key": "w0"}
        p["w0"] = played(2)  # the witness no longer wins
        sets[1]["positive"] = {"key": "p1"}
        p["p1"] = played(1, 0.0)  # the positive now wins
        p["n24"], p["n25"] = played(1), played(None)
        sets[3]["negatives"] = sets[3]["negatives"][:26]
        sets[4]["negatives"] = sets[4]["negatives"][:24]
        res = F.score_sets(sets, p)
        self.assertEqual(res["dropped"], {"witness not winning today": 1, "positive not losing today": 1,
                                          "too few negatives": 2})
        self.assertEqual((res["counted"], res["sets"]), (1, 5))
        self.assertGreaterEqual(res["negatives_dropped"], 4)

    def test_no_set_counted_is_a_fail(self):
        res = F.score_sets([], {})
        self.assertEqual((res["counted"], res["pass"]), (0, False))


class Replay(unittest.TestCase):
    """`replay_battles` with fakes for the history rebuild, `lineup._init` and `lineup._play` (no engine)."""

    def setUp(self):
        from tools import history, lineup
        self.lineup, self.host = lineup, FakeHost()
        self.inits = []

        def init(work, data, team, roster, ults, log=None):
            self.inits.append(log)
            lineup._W["host"] = self.host

        def play(task):
            o = lineup._W["host"].run("lua", {})  # as the real `_play` reads _W["host"]
            return (0, (), 0, o.get("result"), o.get("damage", 0))

        rebuild = lambda store, key: {"data": b"", "team": {}, "roster": {}, "ults": "u", "task": (0,)}  # noqa: E731
        stack = contextlib.ExitStack()
        for t, n, v in ((lineup, "_init", init), (lineup, "_play", play), (history, "rebuild", rebuild),
                        (lineup, "_W", {})):
            stack.enter_context(mock.patch.object(t, n, v))
        self.addCleanup(stack.close)

    def rows(self, n):
        return [{"key": f"k{i}", "data_blob": "d", "team_blob": "t", "ults": "u"} for i in range(n)]

    def test_output_is_tapped_per_battle_and_init_runs_once_without_a_spool(self):
        self.host.outs = [{"result": 2, "damage": 7, "battleSecs": 20, "rounds": [{"oppoDyns": [mon(0.4)]}]},
                          {"result": 1, "damage": 9, "battleSecs": 10, "rounds": [{"oppoDyns": []}]}]
        got = F.replay_battles(None, self.rows(2))
        self.assertEqual((got["k0"]["result"], got["k0"]["damage"], got["k0"]["secs"]), (2, 7, 20))
        self.assertAlmostEqual(got["k0"]["detail"]["share"], 0.4)
        self.assertEqual((got["k1"]["result"], got["k1"]["detail"]["share"]), (1, None))
        self.assertEqual(self.inits, [None])

    def test_a_host_error_gives_no_result_and_the_next_battle_still_plays(self):
        self.host.outs = [RuntimeError("boom"), {"result": 2, "damage": 1, "battleSecs": 3, "rounds": [{}]}]
        got = F.replay_battles(None, self.rows(2))
        self.assertEqual((got["k0"]["result"], got["k0"]["detail"]), (None, None))
        self.assertEqual(got["k1"]["result"], 2)
        self.assertEqual(len(self.inits), 2)  # the failed battle forces a new init


class ClosenessCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        st = Store()
        for stage in (100, 101):
            st.fill(30, stage=stage)
        disk = sqlite3.connect(self.dir / "battles.db")
        st.db.commit()
        st.db.backup(disk)
        disk.close()
        from tools import check_stage, lineup
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(check_stage, "_switch_to_hotupdate"))
        stack.enter_context(mock.patch.object(lineup, "pack_hash", return_value="pk"))
        self.table = {}
        stack.enter_context(mock.patch("gamelab.accounts.load", side_effect=lambda *a, **k: self.table))
        self.addCleanup(stack.close)

    def run_cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = F.main(["closeness", "--history-dir", str(self.dir), *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_plan_prints_the_size_and_plays_nothing(self):
        with mock.patch.object(F, "replay_battles", side_effect=AssertionError("played")):
            code, out, _ = self.run_cmd("--plan")
        self.assertEqual(code, 0)
        self.assertIn("sets 2, at most 64 battles, nothing played", out)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["battles.db"])

    def test_sets_limits_the_walk_and_zero_is_a_usage_error(self):
        self.assertIn("sets 1, at most 32 battles", self.run_cmd("--plan", "--sets", "1")[1])
        self.assertEqual(self.run_cmd("--plan", "--sets", "0")[0], 2)

    def test_missing_store_exits_1(self):
        (self.dir / "battles.db").unlink()
        code, _, err = self.run_cmd("--plan")
        self.assertEqual(code, 1)
        self.assertIn("no store", err)

    def test_the_store_is_opened_read_only(self):
        from tools import nearby
        db = nearby.open_ro(self.dir / "battles.db")
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("DELETE FROM battles")
        db.close()

    def test_a_run_prints_the_counts_and_writes_closeness_json(self):
        def fake(db, rows):
            return {r["key"]: played(1 if r["result"] == 1 else 2, 0.1 if r["key"] == "k0002" else 0.5)
                    for r in rows}
        with mock.patch.object(F, "replay_battles", side_effect=fake):
            code, out, _ = self.run_cmd("--json", str(self.dir / "c.json"))
        self.assertEqual(code, 0)
        self.assertIn("counted 2", out)
        self.assertIn("(A)", out)
        self.assertEqual(json.loads((self.dir / "c.json").read_text())["sets"], 2)


    # ---- ENV-2 review fixes 6 and 1: the result goes to the account's folder, once the layout is adopted
    def test_the_result_goes_to_the_account_folder_and_flat_with_no_registry(self):
        work = Path(self.tmp.name) / "work"
        work.mkdir()
        fake = lambda db, rows: {r["key"]: played(1 if r["result"] == 1 else 2, 0.5) for r in rows}
        with mock.patch.object(F, "replay_battles", side_effect=fake), \
                mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}):
            self.assertEqual(self.run_cmd()[0], 0)
            self.assertTrue((work / "frontier" / "closeness.json").is_file())
            self.table = {"acct1": 11}  # one account, no choice: its folder (as the other account folders)
            (work / "frontier" / "closeness.json").unlink()
            self.assertEqual(self.run_cmd()[0], 0)
            self.assertTrue((work / "frontier" / "acct1" / "closeness.json").is_file())
            self.assertEqual(self.run_cmd("--acct", "acct1")[0], 0)

    def test_two_accounts_and_no_choice_exit_2_and_a_flat_layout_is_refused(self):
        work = Path(self.tmp.name) / "work"
        (work / "share" / "123").mkdir(parents=True)
        self.table = {"acct1": 11, "acct2": 22}
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}):
            code, _, err = self.run_cmd("--plan")
            self.assertEqual(code, 2)
            self.assertIn("acct1, acct2", err)
            code, _, err = self.run_cmd("--plan", "--acct", "acct2")
            self.assertEqual(code, 2)
            self.assertIn("tools.accounts adopt", err)


# ---- step 5: levers and check ---------------------------------------------------------------------------------------

from collections import Counter  # noqa: E402
from dataclasses import replace  # noqa: E402

from tests import test_levers as tl  # noqa: E402
from tests import test_what_if as twi  # noqa: E402
from tools import levers as lv  # noqa: E402

NS = SimpleNamespace


class Hero(twi.FakeHero):
    """A login hero: the what_if fields plus the two fields no lever writes."""

    def __init__(self, tid=1, ep=700, skin=0, glory=False, **kw):
        super().__init__(tid, ep, **kw)
        self.skinID, self.hasGloryWing = skin, glory


def user(ep=700, knights=(1, 2, 3, 4, 5), gear=None, base=None, pets=None, fairies=None, heroes=None, money=None,
         parts=None):
    """A Dn_User stand-in: the fields `user_state` reads."""
    gear = gear if gear is not None else {(1, 1): 8000001, (1, 2): 8000101}
    base = base if base is not None else {(2, 1): 5}

    def jobs(d):
        out = {}
        for (j, s), e in d.items():
            out.setdefault(j, []).append(NS(slot=s, equipID=e))
        return [NS(job=j, slotEquips=v) for j, v in sorted(out.items())]
    pets = pets if pets is not None else {1: 10, 2: 6}
    fairies = fairies if fairies is not None else {10: 2}
    heroes = heroes if heroes is not None else [Hero(t, ep) for t in (1, 2, 3, 4, 5)] + [Hero(71, ep, quality=11)]
    p = parts or {}
    return NS(knight=NS(epLv=ep, lv=300, heroTids=list(knights)), epEquip=NS(jobEquips=jobs(gear)),
              jobEquips=jobs(base), campPet=NS(campPets=[NS(camp=c, lv=v) for c, v in pets.items()]),
              fairies=[NS(tid=t, level=v) for t, v in fairies.items()], heroes=heroes,
              currencies=[NS(type=t, amount=a) for (k, t), a in (money or {}).items() if k == 1001],
              items=[NS(tid=t, amount=a) for (k, t), a in (money or {}).items() if k == 1],
              campTalent=NS(campTalents=p.get("campTalents", [])), magicTalent=NS(talents=p.get("magicTalents", [])),
              avatar=p.get("avatar", "a0"), idolTower=NS(baseInfos=[NS(maxFinishedFloor=38)]))


def data_of(u):
    """The BtData stand-in of the earlier login (what `refresh_account` would build from it)."""
    jobs = lambda js: [(e.job, [(s.slot, s.equipID) for s in e.slotEquips]) for e in js]  # noqa: E731
    return tl.make_data(ep_jobs=jobs(u.epEquip.jobEquips), base_jobs=jobs(u.jobEquips),
                        pets=[(c.camp, c.lv) for c in u.campPet.campPets], fairies=[(f.tid, f.level) for f in u.fairies])


def ctx_of_factory(**over):
    def ctx_of(u, ms):
        base = dict(knight_ep=u.knight.epLv, knight_heroes=tuple(u.knight.heroTids), phase_cap=960, floor=38,
                    fairies={f.tid: f.level for f in u.fairies}, season_phase=2, knight_level=300)
        return tl.make_ctx(**{**base, **over})
    return ctx_of


def pair(a, b, rules=None, **over):
    return F.check_history([(1, a), (2, b)], rules or tl.make_rules(), ctx_of_factory(**over), data_of)


def kinds(res):
    return {k: tuple(v) for k, v in {**res["account"], **{"hero:" + f: v for f, v in res["hero"].items()}}.items() if v[1]}


class Diff(unittest.TestCase):
    def test_no_change_no_changes(self):
        ch, new = F.diff_states(F.user_state(user()), F.user_state(user()))
        self.assertEqual((ch, new), ([], 0))

    def test_every_kind_of_change(self):
        a = F.user_state(user(ep=700))
        b = F.user_state(user(ep=710, gear={(1, 1): 8000002, (1, 2): 8000101}, pets={1: 11, 2: 6}, fairies={10: 3},
                              heroes=[Hero(t, 710) for t in (1, 2, 3, 4, 5)] + [Hero(71, 710, quality=12, gemIDs=[1])],
                              parts={"magicTalents": ["m"], "avatar": "a1"}))
        ch, _ = F.diff_states(a, b)
        self.assertEqual([c[0] for c in ch], ["resonance", "gear", "pet", "artifact", "hero:quality", "hero:gems",
                                              "noLever:magicTalents", "noLever:avatar"])
        self.assertIn(("gear", (1, 1), 8000001, 8000002), ch)

    def test_gem_order_is_no_change_and_a_new_hero_is_counted_not_diffed(self):
        h1 = [Hero(71, gemIDs=[3, 1, 2])]
        h2 = [Hero(71, gemIDs=[1, 2, 3]), Hero(9)]
        ch, new = F.diff_states(F.user_state(user(heroes=h1)), F.user_state(user(heroes=h2)))
        self.assertEqual((ch, new), ([], 1))

    def test_fields_no_lever_writes_are_their_own_kind(self):
        ch, _ = F.diff_states(F.user_state(user(heroes=[Hero(71)])),
                              F.user_state(user(heroes=[Hero(71, skin=4, glory=True)])))
        self.assertEqual([c[0] for c in ch], ["noLever:skinID", "noLever:hasGloryWing"])


class CheckAccountWide(unittest.TestCase):
    def test_gear_resonance_pet_artifact_steps_are_reproduced_with_their_cost(self):
        a = user(ep=700, pets={1: 10, 2: 9})
        b = user(ep=710, gear={(1, 1): 8000003, (1, 2): 8000102}, pets={1: 13, 2: 9}, fairies={10: 3})
        res = pair(a, b)
        self.assertEqual(kinds(res), {"resonance": (1, 1), "gear": (2, 2), "pet": (1, 1), "artifact": (1, 1)})
        self.assertEqual(res["mismatches"], Counter())

    def test_a_slot_id_the_chain_does_not_reach_is_a_mismatch(self):
        res = pair(user(), user(gear={(1, 1): 8000101, (1, 2): 8000101}))  # slot 1 jumps to the other chain
        self.assertEqual(res["mismatches"], Counter({("gear", "not reachable by the chain"): 1}))
        self.assertEqual(res["account"]["gear"], [0, 1])

    def test_a_downgrade_and_an_id_outside_the_config_are_mismatches(self):
        res = pair(user(gear={(1, 1): 8000003, (1, 2): 8000101}),
                   user(gear={(1, 1): 8000001, (1, 2): 4242}))
        self.assertEqual(res["mismatches"], Counter({("gear", "not reachable by the chain"): 1,
                                                     ("gear", "equip not in config"): 1}))

    def test_a_gate_that_was_closed_when_the_player_made_the_step_is_printed_as_a_mismatch(self):
        low = [Hero(t, 10) for t in (1, 2, 3, 4, 5)] + [Hero(71, 10)]  # knight level 10: forging level 5, RequireLevel 10 is above
        res = pair(user(ep=10, heroes=low), user(ep=10, heroes=low, gear={(1, 1): 8000003, (1, 2): 8000101}))
        self.assertEqual(res["mismatches"], Counter({("gear", "gate closed"): 1}))
        self.assertIn("gear / gate closed 1", "\n".join(F.check_lines(res)))

    def test_a_gear_change_is_never_priced(self):
        # a slot can change by a free wear of a dropped piece, so the balances say nothing about it
        res = pair(user(money={(1001, 9): 1000}), user(gear={(1, 1): 8000003, (1, 2): 8000101}, money={(1001, 9): 700}))
        self.assertEqual(res["account"]["gear"], [1, 1])
        self.assertEqual(res["cost"], Counter({"unresolved": 1}))

    def test_a_change_up_to_the_later_forging_level_is_reproduced_and_one_above_it_is_not(self):
        res = pair(user(), user(gear={(1, 1): 8000004, (1, 2): 8000101}))  # RequireLevel 15, forging level 15
        self.assertEqual(res["account"]["gear"], [1, 1])
        low = [Hero(t, 10) for t in (1, 2, 3, 4, 5)] + [Hero(71, 10)]  # forging level 5
        res = pair(user(ep=10, heroes=low), user(ep=10, heroes=low, gear={(1, 1): 8000002, (1, 2): 8000101}))
        self.assertEqual(res["account"]["gear"], [1, 1])  # RequireLevel 5 is the level itself

    def test_the_gate_is_read_at_the_later_login(self):
        low = [Hero(t, 10) for t in (1, 2, 3, 4, 5)] + [Hero(71, 10)]
        res = pair(user(ep=10, heroes=low), user(ep=700, gear={(1, 1): 8000003, (1, 2): 8000101}))
        self.assertEqual(res["account"]["gear"], [1, 1])  # the later login's resonance opens it

    def test_base_gear_gate_is_not_evaluated(self):
        res = pair(user(), user(base={(2, 1): 6}))
        self.assertEqual(res["mismatches"], Counter({("basegear", "gate not evaluated"): 1}))

    def test_resonance_past_the_phase_cap_is_a_closed_gate(self):
        res = pair(user(ep=700), user(ep=710), phase_cap=705)
        self.assertEqual(res["mismatches"], Counter({("resonance", "gate closed"): 1}))

    def test_resonance_below_and_past_the_table(self):
        self.assertEqual(pair(user(ep=700), user(ep=690))["mismatches"], Counter({("resonance", "no step up"): 1}))
        self.assertEqual(pair(user(ep=700), user(ep=900))["mismatches"], Counter({("resonance", "past the config table"): 1}))

    def test_a_knight_hero_the_player_took_further_is_named(self):
        b = user(ep=710, heroes=[Hero(t, 710 + (5 if t == 4 else 0)) for t in (1, 2, 3, 4, 5)] + [Hero(71, 710)])
        res = pair(user(ep=700), b)
        self.assertEqual(res["mismatches"],
                         Counter({("resonance", "result differs: a hero ends above max(own, target)"): 1}))

    def test_pet_gate_and_pet_the_account_lacked(self):
        a, b = user(pets={1: 20, 2: 19}), user(pets={1: 21, 2: 19})
        self.assertEqual(pair(a, b, season_phase=1)["mismatches"], Counter({("pet", "gate closed"): 1}))  # phase 3 needs 2 or 3
        self.assertEqual(pair(a, b)["mismatches"], Counter())
        self.assertEqual(pair(user(pets={2: 6}), user(pets={1: 5, 2: 6}))["mismatches"],
                         Counter({("pet", "not at the earlier login"): 1}))
        self.assertEqual(pair(a, user(pets={1: 20, 2: 19}))["mismatches"], Counter())

    def test_artifact_gate_reads_the_later_knight_level(self):
        a, b = user(ep=600, fairies={10: 2}), user(ep=600, fairies={10: 3})  # level 3 needs 900, 600 + 240 = 840
        self.assertEqual(pair(a, b)["mismatches"], Counter({("artifact", "gate closed"): 1}))
        self.assertEqual(pair(user(ep=700, fairies={10: 2}), user(ep=700, fairies={10: 3}))["mismatches"], Counter())

    def test_parts_with_no_lever_are_counted_under_their_gate(self):
        res = pair(user(), user(parts={"magicTalents": ["m"], "avatar": "a1"}))
        self.assertEqual(res["noLever"], Counter({"magicTalents": 1, "avatar": 1}))
        self.assertEqual(kinds(res), {})
        text = "\n".join(F.check_lines(res, "rule gates over the 5 rules"))
        self.assertIn("avatar 1, magicTalents 1; rule gates over the 5 rules", text)

    def test_one_login_only_is_0_of_0(self):
        res = F.check_history([(1, user())], tl.make_rules(), ctx_of_factory(), data_of)
        self.assertEqual(res["pairs"], 0)
        first = F.check_lines(res)[0]
        self.assertIn("0 of 0 account-wide", first)
        self.assertIn("0 of 0 hero-field", first)
        self.assertEqual(F.check_history([], tl.make_rules(), ctx_of_factory(), data_of)["pairs"], 0)


class CheckHeroFields(unittest.TestCase):
    def heroes(self, **kw):
        return [Hero(t, 700) for t in (1, 2, 3, 4, 5)] + [Hero(71, 700, **kw)]

    def run_pair(self, a_kw, b_kw, **over):
        return pair(user(heroes=self.heroes(**a_kw)), user(heroes=self.heroes(**b_kw)), **over)

    def test_each_field_counts_and_reproduces(self):
        res = self.run_pair(dict(quality=11), dict(quality=13, awakenLevel=1, masteryLevel=2, exclusiveActivated=True,
                                                   exclusiveLevel=3))
        self.assertEqual(kinds(res), {"hero:quality": (1, 1), "hero:exclusiveActivated": (1, 1),
                                      "hero:exclusiveLevel": (1, 1), "hero:awakenLevel": (1, 1),
                                      "hero:masteryLevel": (1, 1)})
        self.assertEqual(res["mismatches"], Counter())

    def test_gems_reproduce_and_an_inexpressible_set_does_not(self):
        g = [71112088, 71212088, 71312088]
        res = self.run_pair(dict(gemIDs=[]), dict(gemIDs=g), floor=60)
        self.assertEqual(kinds(res), {"hero:gems": (1, 1)})
        res = self.run_pair(dict(gemIDs=[]), dict(gemIDs=g[:2]), floor=60)
        self.assertEqual(res["mismatches"], Counter({("hero:gems", "gems: not a spec-expressible set"): 1}))
        res = self.run_pair(dict(gemIDs=g), dict(gemIDs=[]), floor=60)
        self.assertEqual(kinds(res), {"hero:gems": (1, 1)})

    def test_a_gem_the_config_does_not_enable(self):
        res = self.run_pair(dict(gemIDs=[]), dict(gemIDs=[71110998, 71210998, 71310998]), floor=60)  # series 99
        self.assertEqual(res["mismatches"], Counter({("hero:gems", "gem not enabled in config"): 1}))

    def test_gem_quality_above_the_forging_floor_is_a_closed_gate(self):
        res = self.run_pair(dict(gemIDs=[]), dict(gemIDs=[71112088, 71212088, 71312088]), floor=10)
        self.assertEqual(res["mismatches"], Counter({("hero:gems", "gate closed"): 1}))

    def test_unlock_quality_and_range_rules(self):
        res = self.run_pair(dict(quality=11), dict(quality=11, awakenLevel=1))
        self.assertEqual(res["mismatches"], Counter({("hero:awakenLevel", "unlock quality gate"): 1}))
        res = self.run_pair(dict(quality=11), dict(quality=18))
        self.assertEqual(res["mismatches"], Counter({("hero:quality", "outside the config range"): 1}))

    def test_a_hero_missing_from_the_config_or_the_earlier_roster(self):
        a, b = user(heroes=[Hero(t, 700) for t in (1, 2, 3, 4, 5)] + [Hero(99, 700)]), \
            user(heroes=[Hero(t, 700) for t in (1, 2, 3, 4, 5)] + [Hero(99, 700, quality=12)])
        self.assertEqual(pair(a, b)["mismatches"], Counter({("hero:quality", "other rule"): 1}))

    def test_cost_is_carried_once_per_hero_and_unpriced_quality_is_unresolved(self):
        a, b = user(heroes=self.heroes(quality=11), money={(1001, 7): 100}), \
            user(heroes=self.heroes(quality=12, masteryLevel=1), money={(1001, 7): 100})
        res = pair(a, b)
        self.assertEqual(res["cost"], Counter({"unresolved": 1}))  # quality and mastery costs are not resolved


class CostState(unittest.TestCase):
    def outs(self, cost, unresolved=(), costed=True):
        return [{"ok": True, "costed": costed, "cost": cost, "unresolved": list(unresolved)}]

    def states(self, before, after):
        mk = lambda m: {"balances": m}  # noqa: E731
        return mk(before), mk(after)

    def test_exact_drop_is_consistent_and_any_other_is_not_a_mismatch(self):
        a, b = self.states({(1001, 7): 100, (1, 3): 9}, {(1001, 7): 60, (1, 3): 9})
        self.assertEqual(F.cost_state(a, b, self.outs({(1001, 7): 40})), "consistent")
        self.assertEqual(F.cost_state(a, b, self.outs({(1001, 7): 41})), "differs")
        a, b = self.states({(1001, 7): 100}, {(1001, 7): 160})  # income: no inference
        self.assertEqual(F.cost_state(a, b, self.outs({(1001, 7): 40})), "differs")

    def test_a_cost_on_two_assets_must_match_on_both(self):
        a, b = self.states({(1001, 7): 100, (1, 3): 9}, {(1001, 7): 60, (1, 3): 8})
        self.assertEqual(F.cost_state(a, b, self.outs({(1001, 7): 40, (1, 3): 1})), "consistent")
        self.assertEqual(F.cost_state(a, b, self.outs({(1001, 7): 40, (1, 3): 2})), "differs")

    def test_unresolved_unpriced_no_balances_and_nothing_to_price(self):
        a, b = self.states({(1001, 7): 100}, {(1001, 7): 60})
        self.assertEqual(F.cost_state(a, b, self.outs({(1001, 7): 40}, ["quality cost not resolved"])), "unresolved")
        self.assertEqual(F.cost_state(a, b, self.outs({}, costed=False)), "unresolved")
        self.assertEqual(F.cost_state(a, b, self.outs({})), "unresolved")
        self.assertEqual(F.cost_state(*self.states({}, {}), self.outs({(1001, 7): 40})), "unresolved")
        self.assertIsNone(F.cost_state(a, b, []))

    def test_pairs_end_to_end(self):
        a = user(pets={1: 10, 2: 9}, money={(1001, 5): 1000})
        b = user(pets={1: 12, 2: 9}, money={(1001, 5): 1000 - 11 - 12})  # CampPetLevel 11 and 12 cost [1001, 5, level]
        self.assertEqual(pair(a, b)["cost"], Counter({"consistent": 1}))
        b = user(pets={1: 12, 2: 9}, money={(1001, 5): 1000 - 11 - 12 + 400})
        self.assertEqual(pair(a, b)["cost"], Counter({"differs": 1}))
        text = "\n".join(F.check_lines(pair(a, b)))
        self.assertNotIn("cost consistent", text)
        self.assertIn("price confirmed by an exact balance match, login pairs: pet 0 of 1; read in code only: pet", text)
        text = "\n".join(F.check_lines(pair(user(pets={1: 10, 2: 9}, money={(1001, 5): 1000}),
                                              user(pets={1: 12, 2: 9}, money={(1001, 5): 1000 - 11 - 12}))))
        self.assertIn("login pairs: pet 1 of 1; read in code only: none", text)


class PriceMatch(unittest.TestCase):
    def out(self, kind, cost, costed=True, unresolved=()):
        return {"kind": kind, "ok": True, "costed": costed, "cost": cost, "unresolved": list(unresolved)}

    def st(self, bal):
        return {"balances": bal}

    def test_two_kinds_sharing_an_asset_are_both_exact_or_neither(self):
        outs = [self.out("pet", {(1001, 5): 10}), self.out("artifact", {(1001, 5): 5})]
        self.assertEqual(F.price_match(self.st({(1001, 5): 100}), self.st({(1001, 5): 85}), outs),
                         {"pet": True, "artifact": True})
        self.assertEqual(F.price_match(self.st({(1001, 5): 100}), self.st({(1001, 5): 90}), outs),
                         {"pet": False, "artifact": False})

    def test_a_kind_with_an_unresolved_cost_is_not_exact_and_another_is_still_judged(self):
        outs = [self.out("resonance", {(1001, 7): 4}, unresolved=["x"]), self.out("pet", {(1001, 5): 10})]
        got = F.price_match(self.st({(1001, 7): 9, (1001, 5): 100}), self.st({(1001, 7): 5, (1001, 5): 90}), outs)
        self.assertEqual(got, {"resonance": False, "pet": True})

    def test_a_pair_with_no_balances_has_no_exact_kind(self):
        outs = [self.out("pet", {(1001, 5): 10})]
        self.assertEqual(F.price_match(self.st({}), self.st({}), outs), {"pet": False})
        self.assertEqual(F.price_match(self.st({(1001, 5): 9}), self.st({}), outs), {"pet": False})

    def test_gear_beside_a_pet_change_leaves_the_pet_judged_and_gear_out(self):
        outs = [self.out("gear", {}, costed=False), self.out("pet", {(1001, 5): 10})]
        self.assertEqual(F.price_match(self.st({(1001, 5): 100}), self.st({(1001, 5): 90}), outs), {"pet": True})

    def test_hero_fields_are_one_group_and_a_group_priced_at_nothing_is_not_exact(self):
        outs = [self.out("hero:quality", {(1, 3): 1}), self.out("hero:masteryLevel", {(1, 3): 2})]
        self.assertEqual(F.price_match(self.st({(1, 3): 9}), self.st({(1, 3): 6}), outs), {"hero fields": True})
        self.assertEqual(F.price_match(self.st({(1, 3): 9}), self.st({(1, 3): 9}), [self.out("pet", {})]), {"pet": False})

    def test_a_kind_with_no_change_is_not_printed(self):
        res = pair(user(pets={1: 10, 2: 9}, money={(1001, 5): 1000}), user(pets={1: 12, 2: 9}, money={(1001, 5): 977}))
        self.assertEqual(res["price"], {"pet": [1, 1]})
        line = [x for x in F.check_lines(res) if x.startswith("price confirmed")][0]
        self.assertNotIn("resonance", line)
        self.assertNotIn("gear not comparable", line)

    def test_gear_is_named_not_comparable_when_it_changed(self):
        res = pair(user(), user(gear={(1, 1): 8000003, (1, 2): 8000101}))
        self.assertEqual((res["price"], res["gear_pairs"]), ({}, 1))
        line = [x for x in F.check_lines(res) if x.startswith("price confirmed")][0]
        self.assertIn("gear not comparable (a slot can also change by a free wear)", line)


class ForgeAndKnightCounts(unittest.TestCase):
    def test_a_slot_on_a_row_the_forge_never_offers_is_counted_not_hidden(self):
        # the fixture's forging levels are 5 and 15; RequireLevel 1 is on neither
        res = pair(user(), user(gear={(1, 1): 8000004, (1, 2): 8000101}))
        self.assertEqual(res["forge_slots"], [1, 4])
        self.assertIn("gear slots at a forging level: 1 of 4 slot-logins", "\n".join(F.check_lines(res)))

    def test_a_slot_not_in_the_config_is_not_at_a_forging_level(self):
        res = pair(user(gear={(1, 1): 8000004, (1, 2): 4242}), user(gear={(1, 1): 8000004, (1, 2): 8000104}))
        self.assertEqual(res["forge_slots"], [3, 4])

    def test_forge_targets_of_today(self):
        data, roster, ctx = tl.make_data(), tl.make_roster(), tl.make_ctx()
        self.assertEqual(F.forge_targets(data, roster, tl.make_rules(), ctx), [2, 2])
        rules = tl.make_rules(forge_level={x: 7 for x in range(1, 801)})  # no row at the level: the slots stay
        self.assertEqual(F.forge_targets(data, roster, rules, ctx), [0, 2])
        lines = F.check_lines({**pair(user(), user()), "forge_today": [2, 2]})
        self.assertIn("gear:all=max targets the forge can request: 2 of 2 slots", "\n".join(lines))

    def test_the_knight_rule_counts(self):
        heroes = [Hero(t, 700) for t in (1, 2, 3, 4)] + [Hero(5, 705), Hero(71, 700), Hero(9, 690)]
        res = F.check_history([(1, user(heroes=heroes))], tl.make_rules(), ctx_of_factory(), data_of)
        self.assertEqual(res["knight_rule"], {"knight": [5, 5], "other": [1, 2]})  # 5 is 5 above the epLv, within 10
        far = [Hero(t, 700) for t in (1, 2, 3, 4)] + [Hero(5, 711)]
        res = F.check_history([(1, user(heroes=far))], tl.make_rules(), ctx_of_factory(), data_of)
        self.assertEqual(res["knight_rule"]["knight"], [4, 5])  # 11 above is past the gap of 10
        self.assertIn("knight rule: knight heroes within the gap 4 of 5; other heroes at the resonance level 0 of 0",
                      "\n".join(F.check_lines(res)))

    def test_one_login_prints_zero_of_zero_for_the_pairs(self):
        res = F.check_history([(1, user())], tl.make_rules(), ctx_of_factory(), data_of)
        text = "\n".join(F.check_lines(res))
        self.assertIn("login pairs: none observed; read in code only: none", text)

    def test_levers_priced_at_nothing(self):
        rules = tl.make_rules(ep_total={n: [1001, 7, 5] for n in range(1, 801)})  # no difference between levels
        t = F.classify_steps(tl.make_data(), tl.make_roster(), rules, tl.make_ctx(), ["resonance=+1", "gear:tank=max"])
        self.assertEqual((t["resonance"]["priced at nothing"], t["gear"]["priced at nothing"]), (1, 0))
        self.assertEqual(F.levers_lines(t)[-1], "open steps priced at nothing: 1")


class Levers(unittest.TestCase):
    def setUp(self):
        self.rules = tl.make_rules()

    def table(self, ctx=None, data=None):
        ctx = ctx or tl.make_ctx()
        data = data or tl.make_data()
        return F.classify_steps(data, tl.make_roster(), self.rules, ctx, F.single_steps(data, ctx))

    def test_single_steps_are_one_per_class_camp_and_artifact(self):
        ctx = tl.make_ctx()
        self.assertEqual(F.single_steps(tl.make_data(), ctx),
                         ["resonance=+1", "gear:tank=max", "basegear:soldier=+1", "pet:1=+1", "pet:2=+1",
                          "artifact:10=+1", "artifact:20=+1"])

    def test_counts_by_kind(self):
        t = self.table()
        self.assertEqual(dict(t["resonance"]), {"steps": 1, "open": 1, "resolved": 1, "buyable": 1})
        self.assertEqual(dict(t["gear"]), {"steps": 1, "open": 1, "resolved": 1, "buyable": 1})
        self.assertEqual(t["basegear"]["steps"], 1)
        self.assertEqual(t["pet"]["open"], 2)
        self.assertEqual(t["artifact"]["steps"], 2)

    def test_needs_saving_when_the_balance_is_short_and_locked_when_the_gate_is_closed(self):
        t = self.table(tl.make_ctx(balances={(1001, 7): 1, (1001, 9): 1, (1001, 5): 1}))
        self.assertEqual((t["resonance"]["saving"], t["resonance"]["buyable"]), (1, 0))
        t = self.table(tl.make_ctx(phase_cap=700))  # resonance 701 is above the cap
        self.assertEqual((t["resonance"]["locked"], t["resonance"]["open"]), (1, 0))

    def test_not_evaluated_and_no_step_and_unresolved_cost(self):
        t = self.table(tl.make_ctx(phase_cap=None))
        self.assertEqual(t["resonance"]["not evaluated"], 1)
        t = self.table(tl.make_ctx(fairies={10: 5, 20: 3}))  # both at Fairy.MaxLevel: no step in the config
        self.assertEqual(t["artifact"]["none"], 2)
        rules = tl.make_rules(ep_total={n: [29, 1, n] for n in range(1, 801)})  # a CostGroup row is never priced
        t = F.classify_steps(tl.make_data(), tl.make_roster(), rules, tl.make_ctx(), ["resonance=+1"])
        self.assertEqual((t["resonance"]["open"], t["resonance"]["resolved"]), (1, 0))

    def test_lines_total_every_kind(self):
        lines = F.levers_lines(self.table())
        self.assertTrue(lines[0].startswith("single steps of the account: steps 7; open "))
        self.assertEqual(len(lines), 7)
        self.assertEqual(lines[-1], "open steps priced at nothing: 0")
        self.assertIn("buyable now", lines[0])
        self.assertTrue(all(len(x) < 300 for x in lines))


class FirstTick(unittest.TestCase):
    def unit(self, kind="hero", tid=1, level=10, **attribs):
        return {"kind": kind, "tid": tid, "level": level, "attribs": {"hp": 100, **attribs}}

    def test_unit_moves(self):
        base = [self.unit(), self.unit("pet", 5)]
        self.assertEqual(F.unit_moves(base, [self.unit(), self.unit("pet", 5)]), 0)
        self.assertEqual(F.unit_moves(base, [self.unit(hp=101), self.unit("pet", 5)]), 1)
        self.assertEqual(F.unit_moves(base, [self.unit(), self.unit("pet", 5, level=11)]), 1)
        self.assertEqual(F.unit_moves(base, [self.unit()]), 2)  # another shape counts every unit
        self.assertEqual(F.unit_moves([], []), 0)

    def test_expect_move(self):
        res = lambda gate="open", changes=("x",): lv.Result(gate=gate, changes=list(changes))  # noqa: E731
        on, off = {"UseEpGrowth": True, "UseCampPet": True}, {"UseEpGrowth": False, "UseCampPet": False}
        self.assertTrue(F.expect_move("resonance", res(), on))
        self.assertFalse(F.expect_move("resonance", res("locked (rule UseEpGrowth is false)"), off))
        self.assertTrue(F.expect_move("resonance", res("locked (level 710 is above the cap 705)"), on))  # not a rule gate
        self.assertFalse(F.expect_move("resonance", res(changes=()), on))
        self.assertTrue(F.expect_move("hero", res(changes=()), on))
        self.assertFalse(F.expect_move("hero", res(), off))
        self.assertTrue(F.expect_move("pet", res(), on, camp_fielded=True))
        self.assertFalse(F.expect_move("pet", res(), on, camp_fielded=False))  # a team with no pet of that camp
        self.assertFalse(F.expect_move("pet", res(), off))

    def fake(self, moves, none_moves=False):
        """probe/build over targets: `moves` {spec: units after}; the base is one hero unit."""
        base = [self.unit()]

        def probe(t, inp):
            if inp is None:
                return None if t.get("broken") else base
            return moves.get(inp, base) if inp != "none-input" else ([self.unit(hp=1)] if none_moves else base)

        def build(t, spec):
            if spec == "none":
                return "none-input", False
            if spec.startswith("basegear"):
                return None
            return spec, spec.startswith(("resonance", "gear")) or (spec.startswith("pet") and t["team_pets"])
        return probe, build

    def run_probe(self, targets, moves, **kw):
        probe, build = self.fake(moves, **kw)
        specs = lambda t: ["resonance=+10", "gear:all=+1", "basegear:tank=+1", "pet:1=+5"]  # noqa: E731
        return F.probe_levers(targets, specs, build, probe)

    def target(self, pets=False, broken=False):
        return {"rule": 4, "stage": 1, "team": (1,), "flags": {"UseEpGrowth": True, "UseCampPet": pets},
                "team_pets": pets, "broken": broken}

    def test_every_expected_lever_moves_and_none_moves_nothing(self):
        up = [self.unit(hp=2)]
        res = self.run_probe([self.target(pets=True)], {"resonance=+10": up, "gear:all=+1": up, "pet:1=+5": up})
        self.assertEqual((res["targets"], res["none_moved"]), (1, 0))
        self.assertEqual(sum(c["expected_moved"] for c in res["kinds"].values()), 3)
        self.assertEqual(sum(c["expected"] for c in res["kinds"].values()), 3)
        self.assertEqual(res["kinds"]["basegear"]["not_probed"], 1)
        self.assertEqual(res["deviations"], Counter())
        self.assertIn("levers that move the first tick: 3 of 3", F.probe_lines(res)[0])

    def test_a_team_with_no_pet_is_not_expected_to_move_and_does_not(self):
        res = self.run_probe([self.target(pets=False)], {"resonance=+10": [self.unit(hp=2)], "gear:all=+1": [self.unit(hp=2)]})
        pet = res["kinds"]["pet"]
        self.assertEqual((pet["expected"], pet["unexpected"], pet["unexpected_moved"]), (0, 1, 0))
        self.assertEqual(res["deviations"], Counter())

    def test_a_lever_that_moves_nothing_where_expected_is_a_deviation(self):
        res = self.run_probe([self.target()], {"resonance=+10": [self.unit(hp=2)]})  # gear leaves the units as they were
        self.assertEqual(res["deviations"], Counter({("gear", "no move where expected", "UseEpGrowth=T,UseCampPet=F"): 1}))
        self.assertIn("levers that move the first tick: 1 of 2", F.probe_lines(res)[0])
        self.assertIn("deviation: gear no move where expected on 1 rules", "\n".join(F.probe_lines(res)))

    def test_a_pet_that_moves_where_not_expected_is_a_deviation(self):
        res = self.run_probe([self.target(pets=False)], {"pet:1=+5": [self.unit(hp=2)]})
        self.assertEqual(res["deviations"][("pet", "moved where not expected", "UseEpGrowth=T,UseCampPet=F")], 1)

    def test_none_that_moves_is_counted(self):
        res = self.run_probe([self.target()], {}, none_moves=True)
        self.assertEqual(res["none_moved"], 1)

    def test_a_rule_whose_base_probe_fails_is_counted_not_probed(self):
        res = self.run_probe([self.target(broken=True), self.target()], {})
        self.assertEqual((res["targets"], res["base_failed"]), (1, 1))


class Targets(unittest.TestCase):
    ROWS = {10: (1, 4, 2, "a"), 11: (1, 4, 2, "a"), 12: (2, 9, 2, "b"), 13: (3, 15, 2, "c")}

    def test_one_target_per_rule_the_first_stage_with_a_team_the_account_owns(self):
        teams = {10: (1, 2), 11: (1, 3), 12: (7,), 13: (1,)}
        t, n, missing = F.rule_targets([[10, 11], [12, 13]], self.ROWS, teams, {1: 0, 2: 0, 3: 0, 7: 0}, lambda r: {"r": r})
        self.assertEqual([(x["rule"], x["stage"], x["team"]) for x in t], [(4, 10, (1, 2)), (9, 12, (7,)), (15, 13, (1,))])
        self.assertEqual((n, missing), (3, 0))

    def test_a_team_with_a_hero_the_account_lacks_is_skipped_and_a_rule_with_no_team_is_counted(self):
        teams = {10: (1, 9), 11: (1, 3)}
        t, n, missing = F.rule_targets([[10, 11], [12]], self.ROWS, teams, {1: 0, 3: 0}, lambda r: {})
        self.assertEqual([(x["rule"], x["stage"]) for x in t], [(4, 11)])
        self.assertEqual((n, missing), (2, 1))

    def test_no_lines_no_targets(self):
        self.assertEqual(F.rule_targets([], {}, {}, {}, lambda r: {}), ([], 0, 0))

    def test_winning_teams_leave_out_what_if_and_other_uids_and_keep_the_first(self):
        e = [saved(10, what_if=("71:epLevel=+1",)), saved(11, uid=5), saved(12), saved(12, won=False), saved(13, won=False),
             {"file": "x", "stage": 14, "inputs": {}, "doc": {}}]
        self.assertEqual(F.winning_teams(e, UID), {12: (1, 2, 3, 4, 5)})

    def test_horizon_stage_ids(self):
        r = row(2, 100, 100, caps={3: 105})
        self.assertEqual(F.line_stage_ids(r, 110, 10, 3), [110, 111, 112])
        self.assertEqual(F.line_stage_ids(r, 103, 3, 30, cap=105), [103, 104, 105])
        self.assertEqual(F.line_stage_ids(r, 5, 98, 30), [198, 199])  # curStageID off the line: first + point

    def test_rule_gate_text(self):
        t = F.rule_gate_text([{"UseMagicTalents": True}, {"UseMagicTalents": False}, {}])
        self.assertIn("over the 3 rules", t)
        self.assertIn("UseMagicTalents false for 2", t)
        self.assertIn("UseCampTalent false for 3", t)


class CheckCommands(unittest.TestCase):
    """`levers` and `check` with the game's readers replaced."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.json = Path(self.tmp.name) / "out.json"
        self.rules = tl.make_rules()
        self.u = user(pets={1: 10, 2: 9})
        data = tl.make_data()
        lua = mock.MagicMock()
        self.ctx = {"uid": UID, "acc": {"user": self.u, "data": data, "up": NS(fields=[NS(self="s")])}, "data": data,
                    "lua": lua, "now": 1, "buff_config": {}, "progress": {}, "catalog": CATALOG, "phase": 3,
                    "dirs": [], "key": b"k", "buff_for": lambda s: BUFF}
        self.lctx = tl.make_ctx()
        self.roster = {int(h.tid): h for h in self.u.heroes}

    def run_cmd(self, *argv, users=None):
        out, err = io.StringIO(), io.StringIO()
        from tools import lineup
        from gamelab.sim import host
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "load_context", return_value=self.ctx), \
                mock.patch.object(F, "_today", return_value=(self.roster, self.rules, self.lctx)), \
                mock.patch.object(F, "uid_logins", return_value=users if users is not None else [(1000, self.u)]), \
                mock.patch.object(F, "lineup_dirs", return_value=[]), \
                mock.patch.object(lineup, "stage_rows", return_value={}), \
                mock.patch.object(lineup, "refresh_account", side_effect=lambda t, u: (data_of(u), {})), \
                mock.patch.object(host, "lua_shape", return_value={}), \
                mock.patch.object(F, "make_probe", return_value=lambda t, i: None):
            try:
                code = F.main([*argv, "--json", str(self.json)])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_levers_prints_the_counts_and_writes_them(self):
        code, out, _ = self.run_cmd("levers")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("single steps of the account: steps "))
        self.assertIn("resonance: steps 1", out)
        self.assertEqual(json.loads(self.json.read_text())["resonance"]["steps"], 1)

    def test_check_with_one_login_is_0_of_0_and_exit_0(self):
        code, out, _ = self.run_cmd("check")
        self.assertEqual(code, 0)
        self.assertIn("observed upgrades the catalog reproduces: 0 of 0 account-wide", out)
        self.assertIn("levers that move the first tick: 0 of 0", out)
        doc = json.loads(self.json.read_text())
        self.assertEqual(doc["part_a"]["pairs"], 0)

    def test_check_counts_and_output_hold_no_ids(self):
        b = user(ep=710, pets={1: 13, 2: 9})
        code, out, _ = self.run_cmd("check", users=[(150_000, self.u), (160_000, b)])
        self.assertEqual(code, 0)
        self.assertIn("2 of 2 account-wide (resonance 1 of 1, pet 1 of 1)", out)
        for s in ("71", "8000001", str(UID)):
            self.assertNotIn(s, out)
            self.assertNotIn(s, self.json.read_text())

    def test_no_login_exits_1_and_a_bad_horizon_or_account_from_exits_2(self):
        with mock.patch.object(F, "load_context", return_value=None), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(F.main(["levers"]), 1)
            self.assertEqual(F.main(["check"]), 1)
        with contextlib.redirect_stderr(io.StringIO()):
            for argv in (["check", "--horizon", "0"], ["levers", "--account-from", "/nonexistent-folder"],
                         ["check", "--account-from", "/nonexistent-folder"]):
                with self.assertRaises(SystemExit) as c:
                    F.main(argv)
                self.assertEqual(c.exception.code, 2)

    def test_the_json_must_be_outside_the_repo(self):
        from gamelab.paths import REPO_ROOT
        with mock.patch.object(F, "load_context", return_value=self.ctx), \
                mock.patch.object(F, "_today", return_value=(self.roster, self.rules, self.lctx)):
            with self.assertRaises(Exception):
                F.cmd_levers(NS(json=str(REPO_ROOT / "x.json"), account_from=None), None)


# ---- step 6: formations and `rank --plan` ---------------------------------------------------------------------------

def sdoc(teams, placed=(), arts=()):
    """A stage document. `teams` [(team, wins, damage)]; `placed` [(order, slots, wins, damage)] (team = order sorted);
    `arts` [(order, artifact, level, wins, damage)]."""
    return {"ranking": [{"team": t, "wins": w, "seeds": 3, "damage": d} for t, w, d in teams],
            "placed": [{"team": sorted(o), "order": o, "slots": s, "wins": w, "damage": d} for o, s, w, d in placed],
            "artifacts": [{"order": o, "ranking": [{"artifact": a, "level": lvl, "wins": w, "damage": d}]}
                          for o, a, lvl, w, d in arts]}


def fits(order, slots):
    return None


LINE = row(2, 100, 100)


class Formations(unittest.TestCase):
    def build(self, docs, stage=110, fit=fits, **kw):
        return F.formations(stage, LINE, docs, fit, kw.pop("art_level", lambda a: None), **kw)

    def test_sources_come_in_the_plans_order(self):
        docs = {110: [sdoc([([1, 2], 0, 5)], placed=[([2, 1], (3, 4), 0, 9)])],
                109: [sdoc([([7, 8], 3, 50)])]}
        fs, c = self.build(docs)
        self.assertEqual([(f["source"], f["order"], f["slots"]) for f in fs],
                         [("own placed rows", [2, 1], (3, 4)), ("nearby winners", [7, 8], None),
                          ("own ranking rows", [1, 2], None)])
        self.assertEqual({s: c[s] for s in F.SOURCES}, {"own placed rows": 1, "nearby winners": 1, "own ranking rows": 1})

    def test_a_blocker_with_no_placed_rows_still_gets_formations(self):
        fs, c = self.build({110: [sdoc([([1, 2], 0, 5)])], 111: [sdoc([([4, 5], 3, 5)])]})
        self.assertEqual(c["own placed rows"], 0)
        self.assertEqual([f["source"] for f in fs], ["nearby winners", "own ranking rows"])

    def test_no_saved_document_at_all_gives_none(self):
        self.assertEqual(self.build({}), ([], Counter()))

    def test_fewer_than_six_stages_take_what_there_is_and_more_take_the_nearest_six(self):
        docs = {s: [sdoc([([s, 0], 3, 5)])] for s in (125, 127, 128, 129, 131, 133, 134, 140, 149)}
        fs, _ = self.build(docs, stage=130)
        # distances 5, 3, 2, 1, 1, 3, 4 ...: the six nearest are 129, 131, 128, 127, 133, 134
        self.assertEqual(sorted(f["order"][0] for f in fs), [127, 128, 129, 131, 133, 134])
        self.assertEqual(len(self.build({129: docs[129]}, stage=130)[0]), 1)

    def test_a_tie_in_distance_takes_the_lower_stage_first(self):
        docs = {129: [sdoc([([9, 0], 3, 5)])], 131: [sdoc([([11, 0], 3, 5)])]}
        fs, _ = F.formations(130, LINE, docs, fits, lambda a: None)
        self.assertEqual([f["order"][0] for f in fs], [9, 11])
        docs = {s: [sdoc([([s, 0], 3, 5)])] for s in (128, 129, 131, 132, 133, 134, 135)}
        fs, _ = self.build(docs, stage=130)  # 135 is 7th (distance 5): the six nearest stay
        self.assertNotIn(135, [f["order"][0] for f in fs])

    def test_two_best_winners_per_stage_and_stages_with_no_winner_do_not_count(self):
        docs = {129: [sdoc([([1, 0], 1, 5), ([2, 0], 3, 5), ([3, 0], 3, 9), ([4, 0], 0, 99)])], 128: [sdoc([([5, 0], 0, 1)])]}
        fs, _ = self.build(docs, stage=130)
        self.assertEqual([f["order"][0] for f in fs], [3, 2])

    def test_winners_of_other_lines_are_not_near(self):
        fs, _ = self.build({300: [sdoc([([1, 0], 3, 5)])]})
        self.assertEqual(fs, [])

    @staticmethod
    def with_squares(d, squares=(1, 3, 5, 8, 9, 7)):
        """`d` as a run saves it since WEB-14: every ranking row names the squares its team was played on."""
        return {**d, "ranking": [{**r, "slots": list(squares), "pets": []} for r in d["ranking"]], "start": {}}

    def test_a_ranking_rows_squares_change_no_formation(self):
        """20 own rows and 6 near stages with 2 unplaced winners each of the same teams: 20 teams with files saved before
        WEB-14, after it, or some of each."""
        near = (127, 128, 129, 131, 132, 133)
        old = {130: [sdoc([([i, 50], 0, 100 - i) for i in range(20)])],
               **{s: [sdoc([([2 * n, 50], 3, 9), ([2 * n + 1, 50], 3, 5)])] for n, s in enumerate(near)}}
        want = self.build(old, stage=130)
        self.assertEqual((len(want[0]), len({tuple(f["order"]) for f in want[0]}), want[1]["dropped: over the cap"]), (20, 20, 0))
        new = {s: [self.with_squares(d) for d in ds] for s, ds in old.items()}
        for what, docs in (("new", new), ("own old", {**new, 130: old[130]}), ("own new", {**old, 130: new[130]}),
                           ("both of each", {s: [*new[s], *old[s]] for s in old})):
            with self.subTest(what):
                fs, c = self.build(docs, stage=130)
                self.assertEqual(fs, want[0])
                self.assertEqual(c["dropped: over the cap"], 0)

    def test_an_old_and_a_new_file_of_a_near_stage_give_two_teams_and_a_placed_one_keeps_its_squares(self):
        old = sdoc([([1, 0], 3, 9), ([2, 0], 3, 5)])
        for docs in ([old, self.with_squares(old)], [self.with_squares(old), self.with_squares(old, (2, 4, 6))]):
            fs, _ = self.build({129: docs}, stage=130)
            self.assertEqual([(f["order"], f["slots"]) for f in fs], [([1, 0], None), ([2, 0], None)])
        placed = self.with_squares(sdoc([([1, 2], 1, 5)], placed=[([2, 1], (3, 4), 3, 9)]))
        fs, _ = self.build({129: [placed]}, stage=130)
        self.assertEqual([(f["order"], f["slots"]) for f in fs], [([2, 1], (3, 4))])

    def test_duplicates_across_sources_are_counted_and_the_first_source_wins(self):
        docs = {110: [sdoc([([1, 2], 0, 5)], placed=[([1, 2], None, 0, 9)])], 111: [sdoc([([2, 1], 3, 5)])]}
        # placed [1,2] on default squares; the neighbour's winner [2,1] differs in order; ranking [1,2] repeats the placed
        fs, c = self.build(docs)
        self.assertEqual([f["source"] for f in fs], ["own placed rows", "nearby winners"])
        self.assertEqual(c["dropped: duplicate"], 1)

    def test_the_same_order_on_other_squares_is_a_different_formation(self):
        docs = {110: [sdoc([], placed=[([1, 2], (3, 4), 0, 1), ([1, 2], (4, 3), 0, 0)])]}
        self.assertEqual(len(self.build(docs)[0]), 2)

    def test_squares_that_do_not_fit_are_dropped_and_counted_and_the_checker_decides(self):
        calls = []

        def fit(order, slots):
            calls.append((order, slots))
            return "squares do not fit" if slots == (1, 1) else ("hero not owned" if 9 in order else None)
        docs = {110: [sdoc([([9, 2], 0, 1), ([3, 4], 0, 1)], placed=[([5, 6], (1, 1), 0, 2), ([7, 8], (2, 3), 0, 1)])]}
        fs, c = self.build(docs, fit=fit)
        self.assertEqual([f["order"] for f in fs], [[7, 8], [3, 4]])
        self.assertEqual((c["dropped: squares do not fit"], c["dropped: hero not owned"]), (1, 1))

    def test_the_cap_cuts_in_order_and_counts_the_rest(self):
        docs = {110: [sdoc([([i, 0], 0, 100 - i) for i in range(30)])]}
        fs, c = self.build(docs)
        self.assertEqual((len(fs), c["dropped: over the cap"], c["own ranking rows"]), (24, 6, 24))
        self.assertEqual([f["order"][0] for f in fs], list(range(24)))
        self.assertEqual(len(self.build(docs, cap=5)[0]), 5)

    def test_artifact_at_the_accounts_level_and_one_it_lacks(self):
        docs = {110: [sdoc([], placed=[([1, 2], None, 3, 5), ([3, 4], None, 2, 5)],
                           arts=[([1, 2], 8005, 10, 3, 5), ([3, 4], 9999, 4, 2, 5)])]}
        fs, c = self.build(docs, art_level=lambda a: {8005: 25}.get(a))
        self.assertEqual([(f["artifact"], f["level"]) for f in fs], [(8005, 25), (None, None)])
        self.assertEqual(c["artifact not owned: template's played"], 1)

    def test_malformed_documents_are_skipped_not_raised(self):
        docs = {110: [{"placed": [{"order": "x"}, {"slots": 1}], "ranking": [{"wins": 1}]}], 111: [{"ranking": None}]}
        self.assertEqual(self.build(docs), ([], Counter()))

    def test_stage_docs_leave_out_what_if_and_other_uids(self):
        e = [saved(10), saved(11, what_if=("1:epLevel=+1",)), saved(12, uid=5), saved(13, uid=None),
             {"file": "x", "stage": "n", "inputs": {}, "doc": {}}]
        self.assertEqual(sorted(F.stage_docs(e, UID)), [10, 13])


class BlockerStages(unittest.TestCase):
    def test_blockers_in_line_order_up_to_the_first_unknown(self):
        v, _ = verdicts_of([saved(110), saved(111, won=False), saved(112), saved(113, won=False)])
        self.assertEqual(F.blocker_stages(LINE, 110, 10, v, 30), [111, 113])
        self.assertEqual(F.blocker_stages(LINE, 110, 10, v, 2), [111])
        self.assertEqual(F.blocker_stages(LINE, 110, 10, {}, 30), [])

    def test_no_blocker_and_the_cap(self):
        v, _ = verdicts_of([saved(110), saved(111), saved(112, won=False)])
        self.assertEqual(F.blocker_stages(LINE, 110, 10, v, 30), [112])
        self.assertEqual(F.blocker_stages(LINE, 110, 10, v, 30, cap=111), [])


class RankPlan(unittest.TestCase):
    def plan(self, blockers, nlevers=2, seeds=3, forms=4):
        seen = []

        def formations_of(s):
            return [{"order": [s, i]} for i in range(forms)], Counter({"own placed rows": 1, "dropped: duplicate": 1})

        def levers_of(s, fs):
            seen.append((s, fs))
            return ["a"] * nlevers, [("x", "locked (level 710 is above the cap 705)"), ("y", "locked (level 720 is above the cap 705)")], \
                Counter(resonance=nlevers)
        return F.rank_plan(blockers, formations_of, levers_of, seeds), seen

    def test_the_bound_counts_none_and_every_lever_on_every_formation_and_seed(self):
        p, _ = self.plan([("regular AFK", [101, 102]), ("regular Phantimal", [301])])
        self.assertEqual(p["bound"], 3 * (1 + 2) * 4 * 3)
        self.assertEqual((p["lines"], p["lines_without_blocker"], len(p["blockers"])), (2, 0, 3))
        self.assertEqual((p["sources"]["own placed rows"], p["dropped"]["dropped: duplicate"]), (3, 3))
        self.assertEqual(p["levers_by_kind"], Counter(resonance=6))

    def test_every_lever_of_a_blocker_sees_the_same_formations(self):
        p, seen = self.plan([("k", [101])])
        self.assertEqual(len(seen), 1)  # one call decides the levers on the one formation list
        self.assertEqual(len(seen[0][1]), 4)

    def test_skipped_candidates_are_counted_by_reason_with_numbers_folded(self):
        p, _ = self.plan([("k", [101, 102])])
        self.assertEqual(p["skipped"], Counter({"locked (level N is above the cap N)": 4}))

    def test_a_line_with_no_blocker_has_nothing_to_rank(self):
        p, _ = self.plan([("k", [])])
        self.assertEqual((p["bound"], p["lines_without_blocker"]), (0, 1))
        self.assertIn("nothing to rank", "\n".join(F.rank_plan_lines(p, "time")))
        self.assertEqual(self.plan([])[0]["bound"], 0)

    def test_lines_show_counts_and_no_stage_ids(self):
        p, _ = self.plan([("k", [8200901])])
        text = "\n".join(F.rank_plan_lines(p, "time: none"))
        self.assertIn("most battles 36", text)
        self.assertIn("by source: own placed rows 1, nearby winners 0, own ranking rows 0", text)
        self.assertNotIn("8200901", text)


class TimeText(unittest.TestCase):
    def test_a_measured_rate_gives_a_time_with_its_basis_and_the_batch_count(self):
        from tools import run_cost
        # 3 batches: 30 tasks on 10 workers = 3 rounds, 5 tasks = 1, 11 tasks = 2; 6 rounds x 3 seeds x 2.91
        t = F.time_text([30, 5, 11], 3, run_cost.SOURCE_MEASURED, 10, 2.91, "arm64:10:16GiB")
        self.assertIn("time at most 52s on 10 workers at 2.91 worker-seconds a battle: 3 batches", t)
        self.assertIn("rates: measured on this machine, machine arm64:10:16GiB", t)

    def test_the_built_in_rate_gives_no_time(self):
        from tools import run_cost
        t = F.time_text([30, 5], 3, run_cost.SOURCE_REFERENCE, 10, 1.1, "m")
        self.assertTrue(t.startswith("time: none"))
        self.assertIn("rates: reference", t)
        self.assertNotRegex(t, r"\dm \d\ds")

    def test_workers_at_or_above_the_tasks_are_one_round_and_one_more_task_is_two(self):
        self.assertEqual(F.rounds_seconds([10], 3, 10, 2.0), 6.0)
        self.assertEqual(F.rounds_seconds([4], 3, 10, 2.0), 6.0)
        self.assertEqual(F.rounds_seconds([11], 3, 10, 2.0), 12.0)
        self.assertEqual(F.rounds_seconds([10, 11], 3, 10, 2.0), 18.0)  # batches add up, they do not overlap

    def test_zero_battles_take_no_time(self):
        from tools import run_cost
        self.assertEqual(F.rounds_seconds([], 3, 10, 2.0), 0)
        self.assertEqual(F.rounds_seconds([0, 0], 3, 10, 2.0), 0)
        self.assertIn("0s on 10 workers", F.time_text([], 3, run_cost.SOURCE_MEASURED, 10, 3.0, "m"))


class RankCommand(unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "load_context", side_effect=AssertionError("must not load")):
            try:
                code = F.main(["rank", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_plan_and_show_together_exit_2(self):
        self.assertEqual(self.run_main("--plan", "--show")[0], 2)

    def test_min_wins_outside_the_seeds_exits_2(self):
        self.assertEqual(self.run_main("--show", "--min-wins", "4")[0], 2)
        self.assertEqual(self.run_main("--show", "--min-wins", "0")[0], 2)

    def test_zero_blockers_horizon_seeds_and_formations_exit_2(self):
        for opt in ("--blockers", "--horizon", "--seeds", "--max-formations"):
            self.assertEqual(self.run_main("--plan", opt, "0")[0], 2, opt)

    def test_a_bad_account_from_exits_2(self):
        with mock.patch.object(F, "load_context", return_value=None):
            self.assertEqual(self.run_main("--plan", "--account-from", "/nonexistent-folder")[0], 2)

    def test_no_login_exits_1(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "load_context", return_value=None):
            self.assertEqual(F.main(["rank", "--plan"]), 1)

    def plan_run(self, *extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name) / "lineup"
        d.mkdir()
        e = [saved(110), saved(111, won=False), saved(112)]
        e[1]["doc"] = sdoc([([1, 2, 3, 4, 5], 0, 5)], placed=[([5, 4, 3, 2, 1], (1, 2, 3, 4, 5), 0, 5)])
        e[0]["doc"] = sdoc([([1, 2, 3, 4, 5], 3, 5)])
        top = {"inputs": e[0]["inputs"], "stages": {str(x["stage"]): x["doc"] for x in e}}
        (d / "a.json").write_text(json.dumps(top), encoding="utf-8")
        cm = CheckCommands("test_levers_prints_the_counts_and_writes_them")
        cm.setUp()
        self.addCleanup(cm.tmp.cleanup)
        cm.ctx["progress"] = {2: {"cur": 110, "point": 10}}
        cm.ctx["today"], cm.ctx["catalog"] = TODAY, CATALOG
        cm.rules.what_if.heroes.update({t: twi.HeroRules(17, 1, 29, frozenset(), ()) for t in (1, 2, 3, 4, 5)})
        lua = cm.ctx["lua"]
        lua.eval.side_effect = lambda src: (lambda *a: None if "SubordinateID" in src else 0)
        from tools import lineup
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "load_context", return_value=cm.ctx), \
                mock.patch.object(F, "_today", return_value=(cm.roster, cm.rules, cm.lctx)), \
                mock.patch.object(F, "rule_flags", return_value={"UseEpGrowth": True, "UseCampPet": False}), \
                mock.patch.object(lineup, "stage_rows", return_value={111: (1, 4, 2, "n")}), \
                mock.patch.object(lineup, "team_pets", return_value=()), \
                mock.patch("tools.run_cost.load_rates", return_value=({"team": 1.1}, "reference")), \
                mock.patch.object(F, "lineup_dirs", return_value=[d]):
            code = F.main(["rank", "--plan", *extra, "--results", str(d), "--json", str(cm.json)])
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue(), cm

    def test_plan_end_to_end_on_hand_made_inputs(self):
        text, cm = self.plan_run()
        self.assertIn("blockers to rank 1", text)
        self.assertIn("own placed rows 1", text)
        self.assertIn("nearby winners 1, own ranking rows 0; dropped: duplicate 2", text)
        self.assertIn("time: none", text)
        self.assertIn("hero levers not included", text)
        self.assertEqual(json.loads(cm.json.read_text())["lines"], 1)

    def test_verbose_plan_prints_each_blockers_ids_and_the_default_plan_prints_none(self):
        plain, _ = self.plan_run()
        self.assertNotIn("stage id", plain)
        self.assertNotIn("blocker: line", plain)
        text, _ = self.plan_run("--verbose")
        self.assertTrue(text.startswith(plain))  # the default lines are unchanged, the ids come after them
        self.assertIn("blocker: line 2, 1 stages from the position, stage id 111, displayed stage n", text)

    def test_blocker_id_lines_and_the_accepted_ids(self):
        info = [{"line": 2, "pos": 100, "stages": [105, 109]}, {"line": 9, "pos": 900, "stages": []}]
        lines = F.blocker_id_lines(info, {105: (1, 2, 3, "1-5"), 109: (1, 2, 3, "1-9")})
        self.assertEqual(lines, ["blocker: line 2, 5 stages from the position, stage id 105, displayed stage 1-5",
                                 "blocker: line 2, 9 stages from the position, stage id 109, displayed stage 1-9"])
        self.assertEqual(F.accepted_ids(info), "105, 109")
        self.assertIn("none", F.accepted_ids([{"stages": []}]))

    def test_hero_levers_option_is_off_by_default_and_named_when_on(self):
        text, _ = self.plan_run("--hero-levers")
        self.assertIn("hero levers: the formations' heroes' single steps that are open and buyable now", text)
        self.assertNotIn("hero levers not included", text)



# ---- step 7: evaluation and `rank` ----------------------------------------------------------------------------------

STAMP = F.rank_stamp(TODAY, [7, 8, 9], "eng", "code")


class Ser:
    """A message stand-in that serializes to its text."""

    def __init__(self, text):
        self.text = text

    def SerializeToString(self, deterministic=False):
        return self.text.encode()


def forms(n=2, art=None):
    return [{"order": [10 + i, 20 + i], "slots": (1, 2) if i else None, "artifact": art, "level": 3 if art else None,
             "source": "own placed rows"} for i in range(n)]


def job(lever="none", stage=111, data="d", heroes=None, f=None, seeds=(7, 8, 9), stamp=None, buff=BUFF, artifact=None,
        template=""):
    f = f or forms()
    ros = heroes or {t: Ser(f"h{t}") for x in f for t in x["order"]}
    return F.make_job(stamp or STAMP, stage, buff, lever, Ser(data), ros, f, 5, 4, list(seeds), artifact,
                      {"afford": True}, ser=lambda m: m.SerializeToString(), template=template)


def result(win=True, err=False, share=None):
    return {"win": win, "err": err, "share": share}


class Keys(unittest.TestCase):
    def test_every_input_that_changes_an_outcome_changes_the_key(self):
        base = job().key
        self.assertEqual(job().key, base)
        other = {
            "engine": job(stamp=F.rank_stamp(TODAY, [7, 8, 9], "eng2", "code")),
            "code": job(stamp=F.rank_stamp(TODAY, [7, 8, 9], "eng", "code2")),
            "pack": job(stamp=F.rank_stamp({**TODAY, "pack_hash": "p2"}, [7, 8, 9], "eng", "code")),
            "uid": job(stamp=F.rank_stamp({**TODAY, "uid": 1}, [7, 8, 9], "eng", "code")),
            "state": job(stamp=F.rank_stamp({**TODAY, "state": "x"}, [7, 8, 9], "eng", "code")),
            "seeds": job(seeds=(7, 8), stamp=F.rank_stamp(TODAY, [7, 8], "eng", "code")),
            "stage": job(stage=112), "lever": job(lever="resonance=+5"), "buff": job(buff=(97, 3.0, "computed")),
            "data": job(data="d2"), "hero blob": job(heroes={10: Ser("x"), 20: Ser("h20"), 11: Ser("h11"),
                                                             21: Ser("h21")}),
            "formation list": job(f=forms(3)), "squares": job(f=[{**forms()[0], "slots": (3, 4)}, forms()[1]]),
            "artifact": job(f=forms(2, art=8005)), "artifact level": job(f=forms(2, art=8005), artifact={8005: 9}),
            "team template": job(template="t1"),
        }
        for what, j in other.items():
            self.assertNotEqual(j.key, base, what)
        self.assertEqual(len({j.key for j in other.values()}), len(other))

    def test_only_the_login_time_differs_so_the_key_is_the_same(self):
        later = F.rank_stamp({**TODAY, "login_ms": TODAY["login_ms"] + 123456}, [7, 8, 9], "eng", "code")
        self.assertNotIn("login_ms", later)
        self.assertEqual(job(stamp=later).key, job().key)

    def test_a_login_that_changed_the_played_data_roster_or_state_is_another_key(self):
        later = {**TODAY, "login_ms": TODAY["login_ms"] + 1}
        st = lambda t: F.rank_stamp(t, [7, 8, 9], "eng", "code")  # noqa: E731
        base = job().key
        self.assertNotEqual(job(stamp=st(later), data="d2").key, base)
        self.assertNotEqual(job(stamp=st(later), heroes={10: Ser("x"), 20: Ser("h20"), 11: Ser("h11"),
                                                         21: Ser("h21")}).key, base)
        self.assertNotEqual(job(stamp=st({**later, "state": "x"})).key, base)

    def test_the_artifact_level_of_a_lever_replaces_the_formations(self):
        j = job(f=forms(2, art=8005), artifact={8005: 9})
        self.assertEqual({t[5] for t in j.block["tasks"]}, {(8005, 9)})
        self.assertEqual({t[5] for t in job(f=forms(2, art=8005)).block["tasks"]}, {(8005, 3)})
        self.assertEqual({t[5] for t in job().block["tasks"]}, {None})

    def test_tasks_are_formation_major_then_seed_and_roster_holds_only_the_formations_heroes(self):
        j = job()
        self.assertEqual([(t[3], t[4]) for t in j.block["tasks"]][:4], [([10, 20], 7), ([10, 20], 8), ([10, 20], 9),
                                                                        ([11, 21], 7)])
        self.assertEqual(sorted(j.block["roster"]), [10, 11, 20, 21])
        self.assertEqual((j.formations, j.seeds), (2, [7, 8, 9]))


class RankStoreFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = F.RankStore(self.tmp.name)

    def test_a_row_round_trips_and_leaves_no_temp_file(self):
        j = job()
        row = F.build_row(j, [result()] * 6)
        self.store.put(j.key, row)
        self.assertEqual(self.store.get(j.key), row)
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], [f"rank-{j.key}.json"])

    def test_missing_corrupt_and_foreign_files_read_as_absent(self):
        j = job()
        self.assertIsNone(self.store.get(j.key))
        self.store.path(j.key).write_text("{not json", encoding="utf-8")
        self.assertIsNone(self.store.get(j.key))
        self.store.path(j.key).write_text(json.dumps({"v": 1, "key": "other", "wins": []}), encoding="utf-8")
        self.assertIsNone(self.store.get(j.key))
        self.store.path(j.key).write_text(json.dumps({"v": 0, "key": j.key, "wins": []}), encoding="utf-8")
        self.assertIsNone(self.store.get(j.key))

    def test_a_folder_inside_the_repository_is_refused(self):
        from gamelab.paths import REPO_ROOT
        with self.assertRaises(Exception):
            F.RankStore(REPO_ROOT / "frontier-test").put("k", {"v": 1})


class Rows(unittest.TestCase):
    def test_the_row_keeps_wins_and_shares_per_formation_and_seed(self):
        j = job()
        res = [result(True, share=0.0), result(False, share=0.4), result(False, err=True)] + \
              [result(True, share=0.0)] * 3
        row = F.build_row(j, res)
        self.assertEqual(row["wins"], [[1, 0, 0], [1, 1, 1]])
        self.assertEqual(row["share"], [[0.0, 0.4, None], [0.0, 0.0, 0.0]])
        self.assertEqual((row["errors"], row["battles"], row["seeds"]), (1, 6, [7, 8, 9]))

    def test_min_wins_changes_the_verdict_without_replaying(self):
        row = {"wins": [[1, 0, 0], [0, 0, 0]]}
        self.assertTrue(F.flips(row, 1))
        self.assertFalse(F.flips(row, 2))
        self.assertFalse(F.flips_on_all(row))
        self.assertTrue(F.flips_on_all({"wins": [[1, 1, 1]]}))
        self.assertFalse(F.flips({"wins": [[0, 0, 0]]}, 1))
        self.assertIsNone(F.flips(None))
        self.assertIsNone(F.flips_on_all(None))

    def test_closest_is_the_lowest_known_share(self):
        self.assertAlmostEqual(F.closest({"share": [[None, 0.4], [0.1, 0.9]]}), 0.1)
        self.assertIsNone(F.closest({"share": [[None]]}))
        self.assertIsNone(F.closest(None))


class Sim:
    """A runner that plays blocks from a table: wins(stage, lever text) -> a set of formation indexes that win."""

    def __init__(self, wins, err=()):
        self.wins, self.err, self.blocks = wins, set(err), []
        self.fail_after = None

    def __call__(self, blocks):
        for i, b in enumerate(blocks):
            if self.fail_after is not None and len(self.blocks) >= self.fail_after:
                raise KeyboardInterrupt
            self.blocks.append(b)
            stage, lever = b["tasks"][0][0], b["lever"]
            n = len(b["tasks"])
            seeds = len({t[4] for t in b["tasks"]})
            win = self.wins(stage, lever)
            out = []
            for k in range(n):
                fi = k // seeds
                err = (stage, lever, fi) in self.err
                out.append(result(fi in win and not err, err, None if err else 0.3))
            yield i, out


def make(sim, store, lever_texts, stamp=None, formations=2, seeds=3, template=""):
    """job_of/texts_for for a line: the block carries its lever text for the Sim."""
    def job_of(stage, text):
        f = forms(formations)
        j = F.make_job(stamp or STAMP, stage, BUFF, text, Ser("d"), {t: Ser("h") for x in f for t in x["order"]}, f, 1, 2,
                       [7, 8, 9][:seeds], None, {"afford": True}, ser=lambda m: m.SerializeToString(),
                       template=template)
        j.block["lever"] = text
        return j
    texts_for = lambda stage: list(lever_texts)  # noqa: E731
    return job_of, texts_for


class Flow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = F.RankStore(self.tmp.name)
        self.line = [{"kind": "regular AFK", "stages": [101, 102, 103], "prizes": [4, 0, 2]}]

    def run_flow(self, sim, levers=("resonance=+5", "gear:all=max"), min_wins=1, show=False, store=None):
        job_of, texts_for = make(sim, store or self.store, levers)
        ranker = F.Ranker(store or self.store, None if show else sim)
        out = F.rank_flow(self.line, texts_for, job_of, ranker, lambda k: None if show else sim, min_wins, show)
        return out, ranker

    def test_none_wins_one_blocker_and_it_counts_as_won_for_every_lever(self):
        # none wins 101 only; the lever wins 102 and not 103
        sim = Sim(lambda s, l: {0} if (s == 101 and l == "none") or (s == 102 and l == "resonance=+5") else set())
        (status, won, total, lines), ranker = self.run_flow(sim)
        self.assertEqual((status, won, total), ("ok", 1, 3))
        res = lines[0]["res"]
        self.assertEqual(res["cleared"], {"none": [0], "resonance=+5": [0, 1], "gear:all=max": [0]})
        self.assertEqual(res["advance"], {"none": 5, "resonance=+5": 5 + 1, "gear:all=max": 5})
        # 101 was not tested with a lever; 102 with both; 103 only with the one that flipped 102
        tested = [sorted(e["tested"]) for e in res["blockers"]]
        self.assertEqual(tested, [[], ["gear:all=max", "resonance=+5"], ["resonance=+5"]])

    def test_a_lever_flips_the_first_blocker_and_not_the_second(self):
        sim = Sim(lambda s, l: {1} if s == 101 and l == "gear:all=max" else set())
        (status, _, _, lines), _ = self.run_flow(sim)
        res = lines[0]["res"]
        self.assertEqual(status, "ok")
        self.assertEqual(res["cleared"]["gear:all=max"], [0])
        self.assertEqual(res["advance"]["gear:all=max"], 1 + 4)  # the blocker and the 4 won stages after it
        self.assertEqual(res["advance"]["resonance=+5"], 0)
        # nothing flipped 102, so the line ends there: 103 gets its `none` baseline and no lever
        self.assertEqual({(t[0], b["lever"]) for b in sim.blocks for t in b["tasks"] if t[0] == 103}, {(103, "none")})
        self.assertEqual(len(res["blockers"]), 2)

    def test_a_lever_that_did_not_flip_a_blocker_is_not_tested_on_the_next(self):
        sim = Sim(lambda s, l: {0} if (s == 101 and l == "resonance=+5") or (s == 102 and l == "none") else set())
        (_, _, _, lines), _ = self.run_flow(sim)
        res = lines[0]["res"]
        self.assertEqual(sorted(res["blockers"][0]["tested"]), ["gear:all=max", "resonance=+5"])
        self.assertTrue(res["blockers"][1]["winnable"])
        self.assertEqual(res["cleared"]["resonance=+5"], [0, 1])  # 102 is won by none for every lever
        self.assertEqual(res["cleared"]["gear:all=max"], [])  # it flipped nothing
        self.assertEqual(sorted(res["blockers"][2]["tested"]), ["resonance=+5"])

    def test_a_host_error_is_counted_and_the_pair_is_not_used(self):
        sim = Sim(lambda s, l: {0, 1} if s == 101 and l == "resonance=+5" else set(),
                  err={(101, "resonance=+5", 0)})
        (_, _, _, lines), ranker = self.run_flow(sim)
        self.assertIsNone(lines[0]["res"]["blockers"][0]["tested"]["resonance=+5"])  # formation 1 won: still not used
        self.assertEqual(ranker.host_errors(), 3)
        self.assertEqual(list(ranker.errored.values()), [(3, 6)])
        self.assertIn("host errors: 3 battles in 1 pairs; those pairs are not stored and not used; a rerun plays them "
                      "again", "\n".join(F.run_summary(ranker, False)))

    def test_a_second_run_plays_no_battle(self):
        wins = lambda s, l: {0} if l == "resonance=+5" else set()  # noqa: E731
        first = Sim(wins)
        (_, _, _, lines1), r1 = self.run_flow(first)
        self.assertGreater(r1.played, 0)
        again = Sim(wins)
        (_, _, _, lines2), r2 = self.run_flow(again)
        self.assertEqual((r2.played, again.blocks), (0, []))
        self.assertEqual(r2.reused, r1.played)
        self.assertEqual(lines1[0]["res"]["advance"], lines2[0]["res"]["advance"])

    def test_a_changed_input_plays_again(self):
        wins = lambda s, l: set()  # noqa: E731
        self.run_flow(Sim(wins))
        changed, texts_for = make(None, self.store, ("resonance=+5", "gear:all=max"),
                                  stamp=F.rank_stamp({**TODAY, "state": "new"}, [7, 8, 9], "eng", "code"))
        sim = Sim(wins)
        ranker = F.Ranker(self.store, sim)
        F.rank_flow(self.line, texts_for, changed, ranker, lambda k: sim, 1)
        self.assertGreater(ranker.played, 0)
        self.assertEqual(ranker.reused, 0)

    def test_an_interrupted_run_resumes_without_repeating_finished_pairs(self):
        wins = lambda s, l: {0} if l == "resonance=+5" else set()  # noqa: E731
        sim = Sim(wins)
        sim.fail_after = 2
        with self.assertRaises(KeyboardInterrupt):
            self.run_flow(sim)
        done = len(list(Path(self.tmp.name).glob("rank-*.json")))
        self.assertEqual(done, 2)  # each finished pair was written at once
        resumed = Sim(wins)
        (status, _, _, lines), ranker = self.run_flow(resumed)
        self.assertEqual(status, "ok")
        self.assertEqual(ranker.reused, 2 * 6)
        keys = [(b["tasks"][0][0], b["lever"]) for b in sim.blocks] + [(b["tasks"][0][0], b["lever"]) for b in resumed.blocks]
        self.assertEqual(len(keys), len(set(keys)))  # no pair played twice

    def test_the_stop_line_when_none_wins_half_or_more(self):
        sim = Sim(lambda s, l: {0} if l == "none" and s in (101, 102) else set())
        (status, won, total, lines), ranker = self.run_flow(sim)
        self.assertEqual((status, won, total, lines), ("stale", 2, 3, []))
        self.assertTrue(all(b["lever"] == "none" for b in sim.blocks))  # no lever was played
        self.assertIn("none wins 2 of 3 blockers (half or more): the saved verdicts are too stale to rank against",
                      F.STALE_LINE.format(n=won, m=total))
        # 1 of 2 is half, 1 of 3 is not
        self.line = [{"kind": "k", "stages": [101, 102], "prizes": [0, 0]}]
        sim = Sim(lambda s, l: {0} if l == "none" and s == 101 else set())
        self.assertEqual(self.run_flow(sim, store=F.RankStore(self.tmp.name + "/b"))[0][0], "stale")

    def test_show_plays_nothing_and_says_so_when_nothing_is_stored(self):
        sim = Sim(lambda s, l: set())
        (status, _, _, _), ranker = self.run_flow(sim, show=True)
        self.assertEqual(status, "unplayed")
        self.assertEqual((ranker.played, sim.blocks), (0, []))

    def test_show_prints_what_a_run_stored_and_marks_unplayed_pairs(self):
        wins = lambda s, l: {0} if l == "resonance=+5" and s == 101 else set()  # noqa: E731
        self.run_flow(Sim(wins))
        (status, _, _, lines), ranker = self.run_flow(Sim(wins), show=True)
        self.assertEqual((status, ranker.played), ("ok", 0))
        self.assertEqual(lines[0]["res"]["cleared"]["resonance=+5"], [0])
        # drop one stored pair: show marks it as not played and does not play it
        job_of, _ = make(None, self.store, ())
        self.store.path(job_of(102, "none").key).unlink()
        (status, _, _, lines), ranker = self.run_flow(Sim(wins), show=True)
        self.assertIn("not played yet", "\n".join(F.rank_lines(lines, 1, 3)))

    def test_no_blocker_is_empty(self):
        self.line = [{"kind": "k", "stages": [], "prizes": []}]
        self.assertEqual(self.run_flow(Sim(lambda s, l: set()))[0][0], "empty")

    def test_each_lever_is_listed_once_and_the_blockers_come_in_line_order(self):
        sim = Sim(lambda s, l: {0} if l != "none" else set())
        (_, _, _, lines), _ = self.run_flow(sim)
        self.assertEqual([e["stage"] for e in lines[0]["res"]["blockers"]], [101, 102, 103])


class Errors(unittest.TestCase):
    """Step 13: a pair with a host error is not stored, not used and never a loss."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = F.RankStore(self.tmp.name)
        self.line = [{"kind": "regular AFK", "stages": [101, 102, 103], "prizes": [4, 0, 2]}]

    def run_flow(self, sim, levers=("resonance=+5", "gear:all=max"), show=False, baseline=False):
        job_of, texts_for = make(sim, self.store, levers)
        ranker = F.Ranker(self.store, None if show else sim)
        extra = (baseline,) if baseline else ()
        out = F.rank_flow(self.line, texts_for, job_of, ranker, lambda k: None if show else sim, 1, show, *extra)
        return out, ranker

    def stored(self):
        return len(list(Path(self.tmp.name).glob("rank-*.json")))

    def test_none_with_one_errored_battle_is_not_stored_and_the_line_stops_there(self):
        sim = Sim(lambda s, l: {0} if l != "none" else set(), err={(101, "none", 1)})
        (status, _, _, lines), ranker = self.run_flow(sim)
        res = lines[0]["res"]
        self.assertEqual(status, "ok")
        self.assertEqual(list(ranker.errored.values()), [(3, 6)])
        self.assertEqual(self.stored(), 2)  # the other two baselines; the errored one is not written
        self.assertIsNone(res["blockers"][0]["none"])
        self.assertEqual(len(res["blockers"]), 1)
        self.assertEqual({b["lever"] for b in sim.blocks}, {"none"})  # no lever was played
        self.assertEqual(res["cleared"], {"none": []})  # no lever is credited
        text = "\n".join(F.rank_lines(lines, 1, 3))
        self.assertIn("baseline of blocker 1 not established: host errors", text)
        self.assertNotIn("flips at least", text)

    def test_none_erroring_on_blocker_2_leaves_blocker_1_flips_and_prize(self):
        sim = Sim(lambda s, l: {0} if l == "resonance=+5" and s == 101 else set(), err={(102, "none", 0)})
        (_, _, _, lines), ranker = self.run_flow(sim)
        res = lines[0]["res"]
        self.assertEqual(res["cleared"]["resonance=+5"], [0])
        self.assertEqual(res["advance"]["resonance=+5"], 1 + 4)  # the blocker and its prize
        self.assertEqual(len(res["blockers"]), 2)
        self.assertEqual(len(res["baseline"]), 3)  # blocker 3's baseline is still read
        text = "\n".join(F.rank_lines(lines, 1, 3))
        self.assertIn("baseline of blocker 2 not established: host errors", text)
        self.assertNotIn("baseline of blocker 1", text)
        self.assertEqual(len(ranker.errored), 1)

    def test_a_levers_pair_that_errors_is_not_established_and_the_others_are_unchanged(self):
        sim = Sim(lambda s, l: {0} if l == "gear:all=max" else set(), err={(101, "resonance=+5", 0)})
        (_, _, _, lines), ranker = self.run_flow(sim)
        res = lines[0]["res"]
        self.assertEqual(res["cleared"]["gear:all=max"], [0, 1, 2])
        self.assertEqual(res["cleared"]["resonance=+5"], [])
        text = "\n".join(F.rank_lines(lines, 1, 3))
        self.assertIn("not established (not played, or host errors): 1", text)
        self.assertNotIn("levers tested that flip no blocker", text)  # it is not a loss
        self.assertNotIn("not played yet", text)
        self.assertIn("gear:all=max: flips at least 3 of", text)

    def test_an_error_in_a_formation_beside_a_winning_one_is_still_not_used(self):
        sim = Sim(lambda s, l: {0, 1} if l == "resonance=+5" else set(), err={(101, "resonance=+5", 1)})
        (_, _, _, lines), _ = self.run_flow(sim)
        self.assertEqual(lines[0]["res"]["cleared"]["resonance=+5"], [])
        self.assertEqual(lines[0]["res"]["blockers"][0]["flipped"], set())

    def test_a_rerun_with_a_runner_that_no_longer_errors_plays_only_that_pair_and_exits_0(self):
        wins = lambda s, l: {0} if l == "resonance=+5" else set()  # noqa: E731
        first = Sim(wins, err={(101, "resonance=+5", 0)})
        (_, _, _, lines1), r1 = self.run_flow(first)
        again = Sim(wins)
        (_, _, _, lines2), r2 = self.run_flow(again)
        played = [(b["tasks"][0][0], b["lever"]) for b in again.blocks]
        self.assertEqual(played.count((101, "resonance=+5")), 1)  # the pair that had errors, once
        self.assertNotIn((101, "none"), played)  # nothing else of blocker 101 is played again
        self.assertNotIn((101, "gear:all=max"), played)
        self.assertEqual((r2.errored, r2.host_errors()), ({}, 0))
        self.assertIsNotNone(self.store.get(make(None, self.store, ())[0](101, "resonance=+5").key))
        self.assertEqual(lines2[0]["res"]["cleared"]["resonance=+5"], [0, 1, 2])
        self.assertEqual(r2.reused, 4 * 6)  # three baselines and gear at 101, read

    def test_the_same_pair_is_not_replayed_within_one_run(self):
        sim = Sim(lambda s, l: set(), err={(101, "none", 0)})
        (_, _, _, _), ranker = self.run_flow(sim)
        self.assertEqual([b["lever"] for b in sim.blocks if b["tasks"][0][0] == 101].count("none"), 1)

    def test_a_stored_version_1_row_and_a_stored_row_with_errors_are_ignored(self):
        job_of, _ = make(None, self.store, ())
        j = job_of(101, "none")
        good = F.build_row(j, [result(True)] * 6)
        self.store.put(j.key, good)
        self.assertIsNotNone(self.store.get(j.key))
        for bad in ({**good, "v": 1}, {**good, "errors": 2}):
            self.store.put(j.key, bad)
            self.assertIsNone(self.store.get(j.key), bad["v"])
        self.assertEqual(F.RANK_VERSION, 2)

    def test_show_after_an_errored_run_shows_the_pair_as_not_played(self):
        sim = Sim(lambda s, l: {0} if l == "gear:all=max" else set(), err={(101, "resonance=+5", 0)})
        self.run_flow(sim)
        (status, _, _, lines), ranker = self.run_flow(Sim(lambda s, l: set()), show=True)
        self.assertEqual((status, ranker.played), ("ok", 0))
        self.assertIsNone(lines[0]["res"]["blockers"][0]["tested"]["resonance=+5"])
        text = "\n".join(F.rank_lines(lines, 1, 3))
        self.assertIn("not played yet: 1 pairs", text)
        self.assertIn("not established (not played, or host errors): 1", text)

    def test_with_no_errors_the_table_is_the_same_and_the_summary_says_zero(self):
        sim = Sim(lambda s, l: {0} if l == "resonance=+5" else set())
        (_, _, _, lines), ranker = self.run_flow(sim)
        text = "\n".join(F.rank_lines(lines, 1, 3))
        self.assertNotIn("not established", text)
        self.assertNotIn("not played yet", text)
        self.assertIn("host errors: 0 battles in 0 pairs", "\n".join(F.run_summary(ranker, False)))

    def test_blocker_1_lost_and_blocker_2_winnable_is_1_of_2(self):
        row = lambda w: {"wins": [list(w)], "share": [[None] * len(w)], "errors": 0, "battles": len(w), "key": "k"}  # noqa: E731
        table = {(1, "none"): row((0,)), (2, "none"): row((1,))}
        out = F.evaluate_line([1, 2], lambda s: ["a"], lambda s, ts: {t: table.get((s, t)) if t == "none" else row((0,))
                                                                      for t in ts}, [0, 0])
        self.assertEqual([b["winnable"] for b in out["baseline"]], [False, True])
        text = "\n".join(F.rank_lines([{"kind": "k", "res": out, "info": {}}], 1, 3))
        self.assertIn("winnable today 1 of 2 blockers", text)

    def test_baseline_plays_only_none_prints_the_winnable_line_and_stops(self):
        sim = Sim(lambda s, l: {0} if s == 102 and l == "none" else set())
        (status, won, total, lines), ranker = self.run_flow(sim, baseline=True)
        self.assertEqual((status, won, total), ("baseline", 1, 3))
        self.assertEqual({b["lever"] for b in sim.blocks}, {"none"})
        self.assertEqual(ranker.played, 18)
        text = "\n".join(F.baseline_lines(lines, 1))
        self.assertIn("line 1 (regular AFK): baseline: winnable today 1 of 3 blockers; line advances +0 stages", text)

    def test_the_baseline_advance_is_the_leading_run(self):
        sim = Sim(lambda s, l: {0} if s in (101, 103) and l == "none" else set())
        (_, _, _, lines), _ = self.run_flow(sim, baseline=True)
        self.assertIn("winnable today 2 of 3 blockers; line advances +5 stages", "\n".join(F.baseline_lines(lines, 1)))

    def test_a_baseline_with_errors_says_so(self):
        sim = Sim(lambda s, l: set(), err={(102, "none", 0)})
        (_, _, _, lines), ranker = self.run_flow(sim, baseline=True)
        self.assertIn("baseline of blocker 2 not established: host errors", "\n".join(F.baseline_lines(lines, 1)))
        self.assertEqual(len(ranker.errored), 1)

    def test_a_rank_after_a_baseline_reuses_the_baseline(self):
        wins = lambda s, l: {0} if l == "resonance=+5" else set()  # noqa: E731
        self.run_flow(Sim(wins), baseline=True)
        sim = Sim(wins)
        (status, _, _, _), ranker = self.run_flow(sim)
        self.assertEqual(status, "ok")
        self.assertNotIn("none", {b["lever"] for b in sim.blocks})  # 0 played for the baseline
        self.assertEqual(ranker.reused, 18)

    def test_show_with_baseline_reads_only_what_is_stored(self):
        (status, _, _, _), _ = self.run_flow(Sim(lambda s, l: set()), show=True, baseline=True)
        self.assertEqual(status, "unplayed")
        self.run_flow(Sim(lambda s, l: set()), baseline=True)
        sim = Sim(lambda s, l: set())
        (status, won, total, lines), ranker = self.run_flow(sim, show=True, baseline=True)
        self.assertEqual((status, total, ranker.played, sim.blocks), ("baseline", 3, 0, []))
        self.assertEqual(ranker.reused, 18)

    def test_the_baseline_plan_is_the_formations_times_the_seeds(self):
        levers = mock.Mock(side_effect=AssertionError("no lever is looked up"))
        plan = F.rank_plan([("k", [1, 2])], lambda s: ([{"order": [1]}] * 3, Counter()), levers, 3, True)
        self.assertEqual(plan["bound"], 2 * 3 * 3)
        text = "\n".join(F.rank_plan_lines(plan, "time"))
        self.assertIn("baseline only", text)
        self.assertIn("most battles 18", text)

    def test_a_template_is_part_of_the_key(self):
        self.assertNotEqual(job(template="t1").key, job(template="t2").key)
        self.assertEqual(job(template="t1").key, job(template="t1").key)  # `--show` builds the same key
        a, _ = make(None, self.store, (), template="t1")
        b, _ = make(None, self.store, (), template="t2")
        self.assertNotEqual(a(101, "none").key, b(101, "none").key)

    def test_cheapest_a_top_probe_that_errors_is_not_established_not_losing_at_its_maximum(self):
        sim = Sim(lambda s, l: {0}, err={(101, "resonance=+4", 0)})
        job_of, _ = make(sim, self.store, ())
        ranker = F.Ranker(self.store, sim)
        rows = F.cheapest_rows([("resonance=+{n}", 4)], lambda spec: ranker.fetch([job_of(101, spec)], sim)[0])
        self.assertEqual((rows[0]["wins_at_max"], rows[0]["complete"]), (None, False))
        text = "\n".join(F.cheapest_lines(rows, lambda r: {}))
        self.assertIn("losing at their maximum 0", text)
        self.assertIn("not established: 1 families", text)

    def test_cheapest_a_lower_probe_that_errors_is_not_counted_in_one_step_lower_loses(self):
        sim = Sim(lambda s, l: {0} if l != "none" else set(), err={(101, "none", 0)})
        job_of, _ = make(sim, self.store, ())
        ranker = F.Ranker(self.store, sim)
        rows = F.cheapest_rows([("resonance=+{n}", 1)], lambda spec: ranker.fetch([job_of(101, spec)], sim)[0])
        self.assertEqual((rows[0]["found"], rows[0]["lower_loses"], rows[0]["complete"]), (1, None, False))
        text = "\n".join(F.cheapest_lines(rows, lambda r: {"afford": True}))
        self.assertIn("one step lower not established", text)
        self.assertIn("one step lower loses in 0 of 0", text)
        self.assertIn("not established: 1 families", text)


class Pool(unittest.TestCase):
    """Step 14: one formation a pool task, a pair yielded when all its formations are in, in formation order."""

    class Ex:
        """An executor that resolves every task at submit; `as_completed` is patched to a chosen order."""

        def __init__(self):
            self.submitted = []

        def submit(self, fn, block):
            from concurrent.futures import Future
            f = Future()
            self.submitted.append(block)
            try:
                f.set_result(fn(block))
            except Exception as e:
                f.set_exception(e)
            return f

    @staticmethod
    def play(block):
        """What a worker returns: one result per task, its share naming the formation and the seed."""
        return [{"win": True, "err": False, "share": t[3][0] + t[4] / 100} for t in block["tasks"]]

    def go(self, jobs, order=lambda fs: list(reversed(fs)), play=None, progress=None):
        ex = self.Ex()
        with mock.patch.object(F, "play_block", play or self.play), \
                mock.patch("concurrent.futures.as_completed", lambda fs: order(list(fs))):
            runner = F.pool_runner(ex, progress)
            out = list(runner([j.block for j in jobs]))
        return ex, out

    def jobs(self, n=2, formations=3, seeds=2):
        job_of, _ = make(None, None, (), formations=formations, seeds=seeds)
        return [job_of(100 + i, "none") for i in range(n)]

    def test_tasks_finishing_in_reverse_order_still_give_formation_major_rows(self):
        jobs = self.jobs(1, formations=3, seeds=2)
        _, out = self.go(jobs)  # the last formation finishes first
        shares = [r["share"] for r in out[0][1]]
        self.assertEqual(shares, [10 + 0.07, 10 + 0.08, 11 + 0.07, 11 + 0.08, 12 + 0.07, 12 + 0.08])

    def test_a_pair_is_not_yielded_before_all_its_formations_are_in(self):
        jobs = self.jobs(2, formations=2, seeds=1)
        # the order: pair 0's formation 1, pair 1's two formations, pair 0's formation 0
        def order(fs):
            return [fs[1], fs[2], fs[3], fs[0]]
        _, out = self.go(jobs, order)
        self.assertEqual([i for i, _ in out], [1, 0])  # pair 1 completes first; pair 0 waits for its formation 0
        self.assertEqual(len(out[1][1]), 2)

    def test_one_formation_is_one_task_and_a_pair_is_as_many_tasks_as_formations(self):
        ex, out = self.go(self.jobs(1, formations=1, seeds=3))
        self.assertEqual((len(ex.submitted), len(out[0][1])), (1, 3))
        ex, _ = self.go(self.jobs(3, formations=4, seeds=3))
        self.assertEqual(len(ex.submitted), 12)
        self.assertTrue(all(len(b["tasks"]) == 3 for b in ex.submitted))

    def test_a_task_that_raises_errors_only_its_own_pair(self):
        jobs = self.jobs(2, formations=2, seeds=2)

        def play(block):
            if block["tasks"][0][0] == 100 and block["tasks"][0][3][0] == 11:
                raise RuntimeError("worker lost")
            return self.play(block)
        with tempfile.TemporaryDirectory() as d:
            ex = self.Ex()
            ranker = F.Ranker(F.RankStore(d))
            with mock.patch.object(F, "play_block", play), \
                    mock.patch("concurrent.futures.as_completed", lambda fs: list(fs)):
                rows = ranker.fetch(jobs, F.pool_runner(ex))
        self.assertEqual(rows[0], None)
        self.assertEqual(rows[1]["errors"], 0)
        self.assertEqual(list(ranker.errored.values()), [(2, 4)])  # the two battles of the lost formation

    def test_progress_ticks_each_finished_task_and_is_silent_when_off(self):
        import io as io_
        from tools import run_cost
        out = io_.StringIO()
        prog = run_cost.Progress(stream=out, env={"GAMELAB_PROGRESS_SECS": "0"})
        self.go(self.jobs(2, formations=2, seeds=3), progress=prog)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(prog.done, 12)  # every battle was counted, nothing written
        loud = io_.StringIO()
        prog = run_cost.Progress(interval=1e-9, stream=loud, env={})
        self.go(self.jobs(1, formations=2, seeds=1), progress=prog)
        self.assertIn("progress: rank 1 of 2", loud.getvalue())

    def test_the_plan_batches_are_the_baselines_then_each_blockers_levers_times_formations(self):
        p = F.rank_plan([("k", [1, 2]), ("j", [3])], lambda s: ([{"order": [1]}] * (2 if s == 1 else 4), Counter()),
                        lambda s, fs: (["a"] * (3 if s == 1 else 0 if s == 2 else 5), [], Counter()), 3)
        # baselines: one batch a line: line k = 2 + 4 tasks, line j = 4; levers: blocker 1 = 3 x 2, blocker 2 = 0
        # (dropped), blocker 3 =
        # 5 x 4
        self.assertEqual(p["batches"], [6, 4, 6, 20])
        self.assertEqual(sum(p["batches"]) * 3, p["bound"])  # every task plays its seeds: the bound, no pair skipped
        one = F.rank_plan([("k", [1])], lambda s: ([{"order": [1]}] * 3, Counter()), None, 3, True)
        self.assertEqual(one["batches"], [3])

    def test_a_real_run_holds_sleep_off_and_says_so_and_a_plan_says_what_a_run_would_do(self):
        from tools import run_cost
        with mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}):
            self.assertIn("sleep: idle sleep is not held off (GAMELAB_KEEP_AWAKE=0)", run_cost.sleep_line_for_plan())
            code, out = ErrorExit().run_rank({})
        self.assertIn("sleep: idle sleep is not held off (GAMELAB_KEEP_AWAKE=0)", out)


class Inputs(unittest.TestCase):
    """Step 15: the played artifact, buyable levers, unbounded families, single steps."""

    def test_the_artifact_most_formations_play_wins_a_tie_goes_to_the_lowest_id(self):
        f = lambda *a: [{"artifact": x} for x in a]  # noqa: E731
        self.assertEqual(F.played_artifact(f(8, 8, 5), None), (8, 2))
        self.assertEqual(F.played_artifact(f(8, 5, 8, 5), None), (5, 2))  # tie
        self.assertEqual(F.played_artifact(f(9, 7), None), (7, 1))

    def test_a_formation_with_no_artifact_counts_as_the_templates(self):
        f = lambda *a: [{"artifact": x} for x in a]  # noqa: E731
        self.assertEqual(F.played_artifact(f(None, None, 8), 10), (10, 2))
        self.assertEqual(F.played_artifact(f(None, 8, 8), 10), (8, 2))

    def test_all_formations_with_no_artifact_play_the_templates_or_none(self):
        f = [{"artifact": None}] * 3
        self.assertEqual(F.played_artifact(f, 10), (10, 3))
        self.assertEqual(F.played_artifact(f, None), (None, 0))
        self.assertEqual(F.played_artifact([], 10), (10, 0))

    def levers(self, **kw):
        ctx = tl.make_ctx(**kw.pop("ctx", {}))
        return F.rank_levers(tl.make_data(), tl.make_roster(), tl.make_rules(), ctx, None, None, set(), **kw)

    def test_an_artifact_the_account_lacks_gives_no_lever_and_is_counted(self):
        levers, skipped, kinds = self.levers(ctx={"played_artifact": 999})
        self.assertNotIn("artifact", kinds)
        self.assertIn(("artifact:played=+1", "the account has no such artifact"), skipped)
        self.assertEqual(F.skip_reasons(skipped)["the account has no such artifact"], 1)
        _, skipped, kinds = self.levers()  # the account's own artifact: a lever, nothing skipped for it
        self.assertIn("artifact", kinds)
        self.assertFalse([w for _, w in skipped if "no such artifact" in w])

    def test_include_saving_restores_the_list_with_saving_levers_and_the_default_leaves_them_out(self):
        poor = {"balances": {(1001, 7): 1}}
        todays = lv.candidates(tl.make_data(), tl.make_roster(), tl.make_rules(), tl.make_ctx(**poor)).levers
        default = self.levers(ctx=poor)[0]
        saving = self.levers(ctx=poor, include_saving=True)
        self.assertEqual([lv.text(x) for x in saving[0]], [lv.text(x) for x in todays])
        self.assertLess(len(default), len(todays))
        self.assertTrue(set(map(lv.text, default)) < set(map(lv.text, todays)))
        self.assertTrue([w for _, w in self.levers(ctx=poor)[1] if w.startswith("needs saving")])

    def test_hero_levers_are_added_when_asked(self):
        levers, _, kinds = self.levers(hero_levers=True)
        self.assertEqual(sum(kinds.values()), len(levers))

    def plan(self, **kw):
        arts = {1: (8, 14), 2: (None, 0)}
        p = F.rank_plan([("k", [1, 2])], lambda s: ([{"order": [1]}] * 21, Counter()),
                        lambda s, fs: (["a"], [("x", "needs saving: the balances do not cover the cost")] * 5
                                       + [("y", "cost not resolved")] * 2, Counter(resonance=1)), 3,
                        artifact_of=lambda fs: arts[1 if kw.get("first", True) else 2])
        p.update({k: v for k, v in kw.items() if k != "first"})
        return "\n".join(F.rank_plan_lines(p, "time"))

    def test_the_plan_prints_the_artifact_line_and_the_left_out_count(self):
        text = self.plan()
        self.assertIn("blocker 1: artifact lever on the artifact 14 of 21 formations play", text)
        self.assertIn("levers left out as needing saving: 10; with a cost not resolved: 4", text)
        self.assertIn("no formation plays an artifact", self.plan(first=False))
        self.assertIn("levers that need saving are included (--include-saving)", self.plan(include_saving=True))

    def test_a_family_with_no_step_limit_is_counted_and_not_played(self):
        inp = SimpleNamespace(rows_of={5: 1}, line_info=[{"stages": [5], "kind": "k"}], roster=None, rules=None,
                              formations_of=lambda s: ([{}], Counter()), fielded=lambda s, fs: (set(), set(), set()),
                              lctx_for=lambda s, fs: None)
        with tempfile.TemporaryDirectory() as d:
            sim = Sim(lambda s, l: {0})
            job_of, _ = make(sim, F.RankStore(d), ())
            ss = SimpleNamespace(ranker=F.Ranker(F.RankStore(d), sim), job_of=job_of, runner_for=lambda k: sim,
                                 jobs={(5, f"resonance=+{n}"): SimpleNamespace(info={"afford": True}) for n in (1, 2)},
                                 folder=d)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}), \
                    mock.patch.object(F, "_common", return_value={"data": None}), \
                    mock.patch.object(F, "_rank_inputs", return_value=inp), \
                    mock.patch.object(F, "_rank_session", return_value=ss), \
                    mock.patch("tools.levers.family_templates", return_value=["resonance=+{n}", "days=+{n}"]), \
                    mock.patch("tools.levers.max_open", side_effect=lambda t, *a: 2 if t.startswith("res") else 2048), \
                    mock.patch.object(F, "_write"):
                code = F.main(["cheapest", "--stage", "5"])
        self.assertEqual(code, 0)
        self.assertIn("families with no step limit, not searched: 1", out.getvalue())
        self.assertIn("families offered 1;", out.getvalue())
        self.assertFalse([b for b in sim.blocks if b["lever"].startswith("days")])

    def rows(self, wins_at):
        probe = lambda spec: row_of((1,) if spec in wins_at else (0,))  # noqa: E731
        return F.cheapest_rows([("gear:all=max", 1)], probe)

    def test_a_single_step_family_that_wins_says_single_step(self):
        rows = self.rows({"gear:all=max"})
        self.assertEqual((rows[0]["found"], rows[0]["lower_loses"]), (1, True))
        text = "\n".join(F.cheapest_lines(rows, lambda r: {"afford": True, "share": 0.1}))
        self.assertIn("gear:all=max: single step; one step lower loses; buyable now", text)
        self.assertNotIn("at most", text)

    def test_a_single_step_family_that_loses_is_counted_as_losing(self):
        rows = self.rows(set())
        text = "\n".join(F.cheapest_lines(rows, lambda r: {}))
        self.assertIn("losing at their maximum 1; winning at their maximum 0", text)
        self.assertNotIn("single step", text)

    def test_a_family_with_a_size_still_prints_its_range(self):
        rows = F.cheapest_rows([("resonance=+{n}", 4)], lambda spec: row_of((0,) if spec == "none" else (1,)))
        self.assertIn("smallest winning step found +1 of at most +4",
                      "\n".join(F.cheapest_lines(rows, lambda r: {"afford": True})))


class ErrorExit(unittest.TestCase):
    """`rank` and `cheapest` exit 1 when any pair errored."""

    def run_rank(self, errored, status="ok", *argv):
        with mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}):  # no real caffeinate in a test
            return self._run_rank(errored, status, *argv)

    def _run_rank(self, errored, status="ok", *argv):
        ranker = F.Ranker(F.RankStore(tempfile.gettempdir()))
        ranker.errored = errored
        ss = SimpleNamespace(ranker=ranker, job_of=None, texts_for=None, runner_for=None, folder=tempfile.gettempdir())
        res = {"blockers": [], "cleared": {"none": []}, "advance": {"none": 0}}
        lines = [{"kind": "k", "info": {}, "res": res}] if status == "ok" else []
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(F, "_common", return_value={}), \
                mock.patch.object(F, "_rank_inputs", return_value=SimpleNamespace(line_info=[])), \
                mock.patch.object(F, "_rank_session", return_value=ss), \
                mock.patch.object(F, "rank_flow", return_value=(status, 1, 3, lines)), \
                mock.patch.object(F, "_write"):
            code = F.main(["rank", *argv])
        return code, out.getvalue()

    def test_rank_exits_1_when_a_pair_errored_and_0_otherwise(self):
        self.assertEqual(self.run_rank({"k": (1, 6)})[0], 1)
        self.assertEqual(self.run_rank({})[0], 0)
        self.assertEqual(self.run_rank({"k": (1, 6)}, "stale")[0], 1)
        self.assertEqual(self.run_rank({"k": (1, 6)}, "baseline", "--baseline")[0], 1)
        self.assertEqual(self.run_rank({}, "baseline", "--baseline")[0], 0)
        self.assertIn("host errors: 1 battles in 1 pairs", self.run_rank({"k": (1, 6)})[1])

    def test_cheapest_exits_1_when_a_probe_pair_errored(self):
        inp = SimpleNamespace(rows_of={5: 1}, line_info=[{"stages": [5], "kind": "k"}], roster=None, rules=None,
                              formations_of=lambda s: ([{}], Counter()), fielded=lambda s, fs: (set(), set(), set()),
                              lctx_for=lambda s, fs: None)
        for errs, expect in (({(5, "resonance=+2", 0)}, 1), (set(), 0)):
            with tempfile.TemporaryDirectory() as d:
                sim = Sim(lambda s, l: {0}, err=errs)
                job_of, _ = make(sim, F.RankStore(d), ())
                ss = SimpleNamespace(ranker=F.Ranker(F.RankStore(d), sim), job_of=job_of, runner_for=lambda k: sim,
                                     jobs=SimpleNamespace(__getitem__=None), folder=d)
                ss.jobs = {(5, f"resonance=+{n}"): SimpleNamespace(info={"afford": True}) for n in (1, 2)}
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                        mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}), \
                        mock.patch.object(F, "_common", return_value={"data": None}), \
                        mock.patch.object(F, "_rank_inputs", return_value=inp), \
                        mock.patch.object(F, "_rank_session", return_value=ss), \
                        mock.patch("tools.levers.family_templates", return_value=["resonance=+{n}"]), \
                        mock.patch("tools.levers.max_open", return_value=2), \
                        mock.patch.object(F, "_write"):
                    code = F.main(["cheapest", "--stage", "5"])
            self.assertEqual(code, expect, errs)


class Evaluate(unittest.TestCase):
    def fetch_of(self, table):
        def fetch(stage, texts):
            return {t: table.get((stage, t)) for t in texts}
        return fetch

    def row(self, *wins):
        return {"wins": [list(w) for w in wins], "share": [[None] * len(w) for w in wins], "errors": 0, "battles": 1,
                "key": "k"}

    def test_a_missing_none_row_ends_the_walk(self):
        out = F.evaluate_line([1, 2], lambda s: ["a"], self.fetch_of({}), [0, 0])
        self.assertEqual(len(out["blockers"]), 1)
        self.assertEqual(out["advance"], {"none": 0})

    def test_min_wins_decides_the_flip_and_all_seeds_are_counted_apart(self):
        table = {(1, "none"): self.row((0, 0, 0)), (1, "a"): self.row((1, 0, 0)), (1, "b"): self.row((1, 1, 1))}
        for mw, expect in ((1, ["a", "b"]), (2, ["b"]), (3, ["b"])):
            out = F.evaluate_line([1], lambda s: ["a", "b"], self.fetch_of(table), [3], mw)
            self.assertEqual(sorted(out["blockers"][0]["flipped"]), expect, mw)
        out = F.evaluate_line([1], lambda s: ["a", "b"], self.fetch_of(table), [3], 1)
        rows = {r["text"]: r for r in F.result_rows(out, {}, 1)}
        self.assertEqual((rows["a"]["flips"], rows["a"]["all"]), (1, 0))
        self.assertEqual((rows["b"]["flips"], rows["b"]["all"]), (1, 1))

    def test_a_prize_past_the_listed_blockers_is_zero(self):
        table = {(1, "none"): self.row((0,)), (1, "a"): self.row((1,))}
        out = F.evaluate_line([1], lambda s: ["a"], self.fetch_of(table), [])
        self.assertEqual(out["advance"]["a"], 1)


class Table(unittest.TestCase):
    def line(self, closeness=0.25):
        row = lambda w, sh=None: {"wins": [list(w)], "share": [[sh] * len(w)], "errors": 0, "battles": len(w),  # noqa: E731
                                  "key": "k"}
        table = {(1, "none"): row((0, 0, 0)), (2, "none"): row((0, 0, 0)),
                 (1, "resonance=+5"): row((1, 0, 0)), (1, "gear:all=max"): row((1, 1, 1)),
                 (1, "pet:3=+5"): row((0, 0, 0), 0.9), (1, "hero:71:epLevel=+10"): row((1, 1, 1)),
                 (2, "resonance=+5"): row((0, 0, 0), closeness), (2, "gear:all=max"): row((0, 0, 0), 0.5),
                 (2, "hero:71:epLevel=+10"): row((0, 0, 0), 0.5)}
        out = F.evaluate_line([1, 2], lambda s: ["resonance=+5", "gear:all=max", "pet:3=+5", "hero:71:epLevel=+10"],
                              lambda s, ts: {t: table.get((s, t)) for t in ts}, [2, 0])
        info = {"resonance=+5": {"afford": False}, "gear:all=max": {"afford": True},
                "hero:71:epLevel=+10": {"afford": None}, "pet:3=+5": {"afford": True}}
        return [{"kind": "regular AFK", "res": out, "info": info}]

    def test_sorted_by_advance_then_flips_then_affordability_and_flips_say_at_least(self):
        text = "\n".join(F.rank_lines(self.line(), 1, 3))
        self.assertIn("none (today's account, no upgrade): winnable today 0 of 2 blockers; line advances +0 stages", text)
        order = [ln.split(": flips")[0].strip() for ln in text.splitlines() if "flips at least" in ln]
        self.assertEqual(order, ["gear:all=max", "hero #1", "resonance=+5"])  # same advance: affordability, then spec
        self.assertIn("gear:all=max: flips at least 1 of 2 blockers (1 also hold on all 3 seeds); line advances +3 stages; "
                      "buyable now", text)
        self.assertIn("resonance=+5: flips at least 1 of 2 blockers (0 also hold on all 3 seeds); line advances +3 "
                      "stages; needs saving", text)
        self.assertIn("levers tested that flip no blocker: 1", text)
        self.assertNotIn("71", text)  # a hero lever is `hero #k` unless --verbose

    def test_verbose_names_hero_ids_and_lists_the_levers_with_no_flip(self):
        text = "\n".join(F.rank_lines(self.line(), 1, 3, verbose=True))
        self.assertIn("hero:71:epLevel=+10: flips at least", text)
        self.assertIn("    pet:3=+5", text)

    def test_the_closeness_column_only_with_a_pass(self):
        self.assertNotIn("enemy HP left", "\n".join(F.rank_lines(self.line(), 1, 3)))
        # resonance=+5 flipped blocker 1 and failed 2 with a closest battle of 25% left
        text = "\n".join(F.rank_lines(self.line(), 1, 3, with_closeness=True))
        self.assertIn("resonance=+5: flips at least 1 of 2 blockers (0 also hold on all 3 seeds); line advances +3 stages; "
                      "needs saving; enemy HP left in the closest battle 25%", text)

    def test_no_stage_id_appears(self):
        self.assertNotRegex("\n".join(F.rank_lines(self.line(), 1, 3)), r"stage \d")

    def test_closeness_passed_reads_the_pass_flag(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(F.closeness_passed(d))
            (Path(d) / "closeness.json").write_text(json.dumps({"pass": True}), encoding="utf-8")
            self.assertTrue(F.closeness_passed(d))
            (Path(d) / "closeness.json").write_text(json.dumps({"pass": False}), encoding="utf-8")
            self.assertFalse(F.closeness_passed(d))
            (Path(d) / "closeness.json").write_text("[", encoding="utf-8")
            self.assertFalse(F.closeness_passed(d))


class Summary(unittest.TestCase):
    def test_the_summary_names_the_pool_time_and_the_battles_played(self):
        r = F.Ranker(F.RankStore(tempfile.gettempdir()))
        r.played, r.reused, r.seconds = 12, 30, 4.25
        text = "\n".join(F.run_summary(r, False))
        self.assertIn("pool time 4.2 s; battles actually played 12, reused from stored pairs 30", text)
        self.assertIn("nothing was played (--show)", "\n".join(F.run_summary(r, True)))

    def test_hero_levers_are_numbered_in_the_order_met(self):
        heroes = {}
        self.assertEqual(F.lever_label("hero:1:epLevel=+1", heroes), "hero #1")
        self.assertEqual(F.lever_label("hero:2:epLevel=+1", heroes), "hero #2")
        self.assertEqual(F.lever_label("hero:1:epLevel=+1", heroes), "hero #1")
        self.assertEqual(F.lever_label("hero:1:epLevel=+1", heroes, verbose=True), "hero:1:epLevel=+1")
        self.assertEqual(F.lever_label("resonance=+5", heroes), "resonance=+5")


class NoPetLever(unittest.TestCase):
    def test_a_line_whose_formations_field_no_pet_offers_no_pet_lever(self):
        c = lv.candidates(tl.make_data(), tl.make_roster(), tl.RULES, tl.make_ctx(), jobs=[], camps=set())
        self.assertFalse([x for x in c.levers if x.kind == "pet"])
        c = lv.candidates(tl.make_data(), tl.make_roster(), tl.RULES, tl.make_ctx(), jobs=[], camps=[2])
        self.assertTrue([x for x in c.levers if x.kind == "pet"])


# ---- the worker, with the fake host of the history tests ------------------------------------------------------------

from tests import test_lineup_history as tlh  # noqa: E402
from tools import history, lineup  # noqa: E402


class RankHost(tlh.FakeHost):
    """Records the hero levels each battle was played with; loses when `lose` and reports an enemy left at 40%."""

    def __init__(self):
        super().__init__()
        self.levels, self.lose = [], False

    def lua_shape(self, d):
        self.levels.append([h.level for h in d.self.players[0].heroes])
        return super().lua_shape(d)

    def run(self, lua, msg, ults=None):
        out = super().run(lua, msg, ults)
        unit = {"unitKey": {"monster": {}}, "dyn": {"hpMax": 100, "pct": {"hpPct": 4000}}, "stat": {"hpLoss": 60}}
        out["rounds"] = [{"oppoDyns": [unit]}]
        out["result"] = 2 if self.lose else 1
        return out


class Worker(tlh.Base):
    def setUp(self):
        super().setUp()
        self.host = RankHost()
        self.set_w()
        lineup._W["host"] = F._Tap(self.host)
        hist = Path(self._tmp.name) / "hist"
        self.hist = hist
        patcher = mock.patch.dict("os.environ", {history.HISTORY_ENV: str(hist)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def block(self, levels=(50, 60), tasks=None):
        roster = {t: tlh.Hero(tid=t, level=lv_).SerializeToString() for t, lv_ in zip((1, 2), levels)}
        data = tlh.make_data()
        data.seed = 99
        task = lambda seed: [111, 1, 2, [1, 2], seed, None, None]  # noqa: E731
        return {"data": data.SerializeToString(), "roster": roster, "tasks": tasks or [task(7), task(8)]}

    def test_the_block_swaps_data_and_heroes_for_its_battles_and_puts_them_back(self):
        old_data, old_roster = lineup._W["data"], lineup._W["roster"]
        out = F.play_block(self.block((50, 60)))
        self.assertEqual(self.host.levels, [[50, 60], [50, 60]])  # the lever's heroes, not the worker's own
        self.assertEqual([r["win"] for r in out], [True, True])
        self.assertIs(lineup._W["data"], old_data)
        self.assertIs(lineup._W["roster"], old_roster)

    def test_the_tap_gives_the_enemy_hp_share_and_a_loss_is_not_a_win(self):
        self.host.lose = True
        out = F.play_block(self.block())
        self.assertEqual([r["win"] for r in out], [False, False])
        self.assertAlmostEqual(out[0]["share"], 0.4)

    def test_a_host_error_is_a_loss_and_an_error(self):
        self.host.fail = True
        out = F.play_block(self.block())
        self.assertEqual([(r["win"], r["err"], r["share"]) for r in out], [(False, True, None)] * 2)
        self.assertIsNotNone(lineup._W["data"])  # the worker's own data is back after the errors

    def test_a_task_the_worker_cannot_build_is_an_error_too(self):
        bad = [[111, 1, 2, [1, 2], 7, None, [1, 1]]]  # two heroes on one square
        out = F.play_block(self.block(tasks=bad))
        self.assertEqual([(r["win"], r["err"]) for r in out], [(False, True)])

    def test_the_history_spool_stays_empty(self):
        F.play_block(self.block())
        self.assertIsNone(lineup._W.get("log"))
        self.assertFalse(self.hist.exists())

    def test_init_rank_wraps_the_host_in_the_tap_and_starts_no_log(self):
        seen = {}
        with mock.patch.object(lineup, "_init_worker", side_effect=lambda *a: lineup._W.update(host="H", log=None)) as m:
            F._init_rank("w", b"d", {}, {}, "backstage")
        m.assert_called_once_with("w", b"d", {}, {}, "backstage")  # no log argument
        self.assertIsInstance(lineup._W["host"], F._Tap)
        self.assertEqual(lineup._W["host"]._host, "H")
        self.assertIsNone(lineup._W["log"])


class ShowCommand(unittest.TestCase):
    """`rank --show` and a run through `cmd_rank` with every game-reading step replaced."""

    def run_cmd(self, *argv, status="ok", lines=(), played=0):
        out, err = io.StringIO(), io.StringIO()
        inp = SimpleNamespace(line_info=[], lua=None)
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "_common", return_value={"data": SimpleNamespace(seed=1, self=SimpleNamespace(
                    players=[SimpleNamespace(buffs=[])])), "today": TODAY, "buff_for": lambda s: BUFF}), \
                mock.patch.object(F, "_rank_inputs", return_value=inp), \
                mock.patch.object(F, "rank_flow", return_value=(status, 2, 3, list(lines))), \
                mock.patch("gamelab.paths.work_dir", return_value=Path(d)), \
                mock.patch("tools.history.engine_digest", return_value="e"), \
                mock.patch("tools.stage_pngs.code_digest", return_value="c"), \
                mock.patch("tools.phase_buff.template_buff", return_value=None), \
                mock.patch.object(F, "_write"):
            code = F.main(["rank", *argv])
        return code, out.getvalue(), err.getvalue()

    def test_show_with_nothing_stored_exits_1(self):
        code, out, err = self.run_cmd("--show", status="unplayed")
        self.assertEqual(code, 1)
        self.assertIn("nothing played yet", err)

    def test_the_stop_line_is_printed_with_the_summary(self):
        code, out, _ = self.run_cmd("--show", status="stale")
        self.assertEqual(code, 0)
        self.assertIn("none wins 2 of 3 blockers (half or more)", out)
        self.assertIn("pool time", out)

    def test_a_table_ends_with_the_at_least_note_and_the_summary(self):
        res = {"blockers": [], "cleared": {"none": []}, "advance": {"none": 0}}
        code, out, _ = self.run_cmd("--show", lines=[{"kind": "k", "info": {}, "res": res}])
        self.assertEqual(code, 0)
        self.assertIn("flips are 'at least'", out)
        self.assertIn("battles actually played 0", out)

    def test_no_blocker_prints_nothing_to_rank(self):
        code, out, _ = self.run_cmd("--show", status="empty")
        self.assertEqual(code, 0)
        self.assertIn("nothing to rank", out)


# ---- step 8: `cheapest`, hero costs in `check`, `rank --hero-levers` ------------------------------------------------

class CheckHeroCosts(unittest.TestCase):
    ROWS = {("quality", 71, 12): [1, 900001, 3], ("masteryLevel", 71, 1): []}

    def pair_(self, before, after, rows=ROWS):
        h = lambda **kw: [Hero(t, 700) for t in (1, 2, 3, 4, 5)] + [Hero(71, 700, **kw)]  # noqa: E731
        a = user(heroes=h(quality=11), money={(1, 900001): before})
        b = user(heroes=h(quality=12, masteryLevel=1), money={(1, 900001): after})
        rules = tl.make_rules(hero_cost=lambda k, t, n: rows.get((k, t, n)))
        return pair(a, b, rules)

    def test_a_priced_quality_and_mastery_step_makes_the_pair_priced(self):
        self.assertEqual(self.pair_(100, 97)["cost"], Counter({"consistent": 1}))
        self.assertEqual(self.pair_(100, 90)["cost"], Counter({"differs": 1}))

    def test_a_missing_row_keeps_the_pair_unpriced(self):
        self.assertEqual(self.pair_(100, 97, rows={("quality", 71, 12): [1, 900001, 3]})["cost"],
                         Counter({"unresolved": 1}))

    def test_a_cost_group_keeps_the_pair_unpriced(self):
        self.assertEqual(self.pair_(100, 97, rows={("quality", 71, 12): [29, 77, 700],
                                                   ("masteryLevel", 71, 1): []})["cost"], Counter({"unresolved": 1}))


class Bisect(unittest.TestCase):
    def run_(self, top, wins):
        """wins: a set of winning steps (any n in it wins), or a function."""
        calls = []
        fn = wins if callable(wins) else (lambda n: n in wins)

        def win(n):
            calls.append(n)
            return fn(n)
        return F.bisect_family(top, win), calls

    def test_the_smallest_step_is_found_and_one_lower_is_played_to_confirm(self):
        r, calls = self.run_(10, lambda n: n >= 4)
        self.assertEqual((r["found"], r["lower_loses"], r["monotone"], r["complete"]), (4, True, True, True))
        self.assertEqual(calls[0], 10)  # the maximum first
        self.assertFalse(r["probed"][3])  # one step lower was played (the bisection already had)
        self.assertLessEqual(len(calls), F.probe_bound(10))

    def test_no_lever_wins(self):
        r, calls = self.run_(10, lambda n: False)
        self.assertEqual((r["wins_at_max"], r["found"], calls), (False, None, [10]))

    def test_the_smallest_step_already_wins_and_step_zero_is_none(self):
        r, calls = self.run_(10, lambda n: n >= 1)
        self.assertEqual((r["found"], r["lower_loses"]), (1, True))
        self.assertEqual(calls[-1], 0)  # step 0 is `none`, played (or read from the stored baseline)
        self.assertFalse(r["probed"][0])

    def test_a_win_at_the_maximum_only(self):
        r, _ = self.run_(8, {8})
        self.assertEqual((r["found"], r["lower_loses"], r["probed"][8], r["probed"][7]), (8, True, True, False))

    def test_a_maximum_of_one(self):
        r, calls = self.run_(1, {1})
        self.assertEqual((r["found"], calls), (1, [1, 0]))

    def test_a_non_monotone_result_is_reported_not_smoothed(self):
        # the blocker wins as it stands (step 0 is `none`): more of the upgrade is not what wins it
        r, calls = self.run_(6, lambda n: True)
        self.assertEqual((r["found"], r["lower_loses"], r["monotone"], r["probed"][0]), (1, False, False, True))
        # a win at 6, a loss at 3 and 5 and a win at 7..10: the loss is below the win, the answer stands
        r, _ = self.run_(10, lambda n: n >= 7)
        self.assertEqual((r["found"], r["lower_loses"], r["monotone"]), (7, True, True))

    def test_not_played_pairs_leave_it_incomplete(self):
        r = F.bisect_family(10, lambda n: None)
        self.assertEqual((r["complete"], r["found"], r["probed"]), (False, None, {}))
        r = F.bisect_family(10, lambda n: True if n == 10 else None)
        self.assertEqual((r["complete"], r["wins_at_max"]), (False, True))
        r2 = F.bisect_family(4, lambda n: {4: True, 2: False, 3: True}.get(n))
        self.assertEqual((r2["found"], r2["lower_loses"], r2["complete"]), (3, True, True))
        r3 = F.bisect_family(1, lambda n: True if n == 1 else None)  # the confirm step (`none`) is not stored
        self.assertEqual((r3["found"], r3["lower_loses"], r3["complete"]), (1, None, False))

    def test_probe_bound_covers_the_real_count(self):
        for top in (1, 2, 3, 7, 8, 100, 2048):
            for k in (1, top // 2 or 1, top):
                _, calls = self.run_(top, lambda n, k=k: n >= k)
                self.assertLessEqual(len(calls), F.probe_bound(top), (top, k))


def row_of(*wins):
    return {"wins": [list(w) for w in wins], "share": [[None] * len(w) for w in wins], "errors": 0, "battles": 1,
            "key": "k"}


class CheapestRows(unittest.TestCase):
    def test_probe_texts_come_from_the_template_and_step_zero_is_none(self):
        seen = []

        def probe(spec):
            seen.append(spec)
            if spec == "none":
                return row_of((0,))
            name, n = spec.split("=+")
            return row_of((1,) if name == "gear:all" or int(n) >= 3 else (0,))
        rows = F.cheapest_rows([("resonance=+{n}", 8), ("gear:all=+{n}", 1)], probe)
        self.assertEqual([r["found"] for r in rows], [3, 1])
        self.assertIn("resonance=+8", seen)
        self.assertIn("resonance=+2", seen)
        self.assertIn("none", seen)

    def test_min_wins_decides_what_wins(self):
        probe = lambda spec: row_of((0, 0, 0) if spec == "none" else (1, 0, 0))  # noqa: E731
        self.assertEqual(F.cheapest_rows([("resonance=+{n}", 4)], probe, 1)[0]["found"], 1)
        self.assertIsNone(F.cheapest_rows([("resonance=+{n}", 4)], probe, 2)[0]["found"])

    def test_totals_and_the_outcome_line(self):
        rows = [{"family": "a=+{n}", "max": 5, "wins_at_max": True, "found": 2, "lower_loses": True, "monotone": True,
                 "complete": True, "probed": {}},
                {"family": "b=+{n}", "max": 5, "wins_at_max": True, "found": 1, "lower_loses": False, "monotone": False,
                 "complete": True, "probed": {}},
                {"family": "c=+{n}", "max": 5, "wins_at_max": False, "found": None, "lower_loses": None, "monotone": True,
                 "complete": True, "probed": {}}]
        self.assertEqual(F.cheapest_summary(rows), (2, 2, 1, 1, 0))
        info = {"a=+2": {"afford": False, "share": 0.1}, "b=+1": {"afford": True, "share": 0.9}}
        text = "\n".join(F.cheapest_lines(rows, lambda r: info[r["family"].format(n=r["found"])]))
        self.assertIn("minimum found for 2 of 2 winning levers; one step lower loses in 1 of 2", text)
        self.assertIn("non-monotone families (not smoothed): 1", text)
        self.assertIn("b=+1: smallest winning step found +1 of at most +5; one step lower ALSO WINS (non-monotone); "
                      "buyable now; largest share of one balance 90.0%", text)
        self.assertIn("losing at their maximum 1", text)
        order = [ln.split(":")[0].strip() for ln in text.splitlines() if "smallest winning step" in ln]
        self.assertEqual(order, ["b=+1", "a=+2"])  # buyable now first

    def test_winners_are_ordered_by_affordability_then_the_scarcest_balance(self):
        rows = [{"family": f} for f in ("w", "x", "y", "z")]
        info = {"w": {"afford": False, "share": 0.01}, "x": {"afford": True, "share": 0.5}, "y": {"afford": True, "share": 0.2},
                "z": {"afford": None, "share": 0.0}}
        self.assertEqual([r["family"] for r in F.order_winners(rows, lambda r: info[r["family"]])], ["y", "x", "z", "w"])

    def test_scarce_share(self):
        bal = {(1, 5): 100, (1001, 7): 1000}
        self.assertEqual(F.scarce_share({(1, 5): 50, (1001, 7): 100}, bal), 0.5)
        self.assertEqual(F.scarce_share({(1, 9): 1}, bal), float("inf"))
        self.assertEqual(F.scarce_share({}, bal), 0.0)

    def test_an_incomplete_family_is_counted_not_hidden(self):
        rows = F.cheapest_rows([("resonance=+{n}", 4)], lambda spec: None)
        self.assertEqual(F.cheapest_summary(rows)[4], 1)
        self.assertIn("not established: 1 families", "\n".join(F.cheapest_lines(rows, lambda r: {})))

    def test_the_plan_bound(self):
        p = F.cheapest_plan(21, [("a", 8), ("b", 1)], 3)
        self.assertEqual((p["probes"], p["bound"]), (F.probe_bound(8) + F.probe_bound(1), (5 + 2) * 21 * 3))
        self.assertEqual(p["batches"], [21] * 7)  # one batch a probe


class PairReuse(unittest.TestCase):
    """A pair `rank` played is not played again by `cheapest` (one store, one key)."""

    def test_cheapest_reuses_the_pairs_rank_stored(self):
        with tempfile.TemporaryDirectory() as d:
            store = F.RankStore(d)
            sim = Sim(lambda s, l: {0} if l == "resonance=+8" else set())
            job_of, texts_for = make(sim, store, ("resonance=+8",))
            line = [{"kind": "k", "stages": [101], "prizes": [0]}]
            ranker = F.Ranker(store, sim)
            F.rank_flow(line, texts_for, job_of, ranker, lambda k: sim, 1)
            played = ranker.played
            self.assertGreater(played, 0)
            blocks_before = len(sim.blocks)
            second = F.Ranker(store, sim)
            # cheapest's first probe is the maximum, `resonance=+8`, and the confirm of a found step 1 is `none`
            r = F.cheapest_rows([("resonance=+{n}", 8)],
                                lambda spec: second.fetch([job_of(101, spec)], sim)[0])
            self.assertEqual(r[0]["wins_at_max"], True)
            new = {b["lever"] for b in sim.blocks[blocks_before:]}
            self.assertNotIn("resonance=+8", new)  # not played again
            self.assertNotIn("none", new)
            self.assertGreater(second.reused, 0)

    def test_show_plays_nothing_and_reads_only_stored_pairs(self):
        with tempfile.TemporaryDirectory() as d:
            store = F.RankStore(d)
            job_of, _ = make(None, store, ())
            second = F.Ranker(store)  # no runner
            rows = F.cheapest_rows([("resonance=+{n}", 8)], lambda spec: second.fetch([job_of(101, spec)])[0])
            self.assertEqual((rows[0]["complete"], second.played, second.seen), (False, 0, {}))


class CheapestCommand(unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(F, "load_context", side_effect=AssertionError("must not load")):
            try:
                code = F.main(["cheapest", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_a_stage_is_required(self):
        self.assertEqual(self.run_main("--plan")[0], 2)

    def test_bad_options_exit_2(self):
        self.assertEqual(self.run_main("--plan", "--show", "--stage", "1")[0], 2)
        self.assertEqual(self.run_main("--show", "--stage", "1", "--min-wins", "9")[0], 2)
        for opt in ("--blockers", "--horizon", "--seeds", "--max-formations"):
            self.assertEqual(self.run_main("--plan", "--stage", "1", opt, "0")[0], 2, opt)

    def test_no_login_exits_1_and_a_stage_that_is_not_a_blocker_exits_2(self):
        with mock.patch.object(F, "load_context", return_value=None):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(F.main(["cheapest", "--plan", "--stage", "1"]), 1)
        inp = SimpleNamespace(rows_of={}, line_info=[{"stages": [7, 8]}])
        with mock.patch.object(F, "_common", return_value={}), mock.patch.object(F, "_rank_inputs", return_value=inp):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as cm:
                    F.main(["cheapest", "--plan", "--stage", "1"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("not one of the blockers", err.getvalue())
        self.assertIn("accepted: 7, 8", err.getvalue())


class HeroLeverPlan(unittest.TestCase):
    def plan(self, hero_levers):
        p = F.rank_plan([("k", [1])], lambda s: ([{"order": [1]}], Counter()),
                        lambda s, fs: (["a"] * (5 if hero_levers else 2), [], Counter(resonance=2, hero=3 * hero_levers)), 3)
        p["hero_levers"] = hero_levers
        return "\n".join(F.rank_plan_lines(p, "time"))

    def test_the_default_plan_says_hero_levers_are_not_included(self):
        self.assertIn("hero levers not included", self.plan(False))

    def test_the_option_is_named_in_the_plan_and_adds_its_levers_to_the_size(self):
        text = self.plan(True)
        self.assertIn("hero levers: the formations' heroes' single steps that are open and buyable now", text)
        self.assertIn("most battles 18", text)  # (1 + 5) * 1 * 3

    def test_the_options_exist_on_both_commands(self):
        for cmd in ("rank", "cheapest"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                F.main([cmd, "--help"])
            self.assertIn("--hero-levers", out.getvalue())
            self.assertIn("--show", out.getvalue())


def _worker_dies_on_stage_999(block):
    """A stand-in for `play_block` in a real worker process: the pair of stage 999 kills its worker."""
    import os
    if block["tasks"][0][0] == 999:
        os._exit(7)
    return [{"win": True, "err": False, "share": 0.1} for _ in block["tasks"]]


class BrokenRunner:
    """A runner that yields the first `finish` pairs and then reports a broken pool; it counts its calls."""

    def __init__(self, finish=0):
        self.finish, self.calls, self.blocks = finish, 0, []

    def __call__(self, blocks):
        self.calls += 1
        self.blocks.append(len(blocks))
        for i in range(min(self.finish, len(blocks))):
            n = len(blocks[i]["tasks"])
            yield i, [result(False, False, 0.3) for _ in range(n)]
        raise F.PoolBroken()


class PoolBreak(unittest.TestCase):
    """A dead worker breaks the pool: stop cleanly, keep the finished pairs, count nothing unplayed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = F.RankStore(self.tmp.name)

    def jobs(self, n=3, stages=None):
        job_of, _ = make(None, None, (), formations=2, seeds=3)
        return [job_of(s, "none") for s in (stages or [100 + i for i in range(n)])]

    def test_finished_pairs_stay_stored_and_the_rest_are_neither_played_nor_errors(self):
        runner = BrokenRunner(finish=1)
        ranker = F.Ranker(self.store, runner)
        jobs = self.jobs(3)
        rows = ranker.fetch(jobs)
        self.assertIsNotNone(rows[0])
        self.assertEqual(rows[1:], [None, None])
        self.assertTrue(ranker.broken)
        self.assertEqual((ranker.played, ranker.errored, ranker.host_errors()), (6, {}, 0))  # only the finished pair
        self.assertIsNotNone(self.store.get(jobs[0].key))
        self.assertIsNone(self.store.get(jobs[1].key))

    def test_nothing_more_is_submitted_after_the_break(self):
        runner = BrokenRunner()
        ranker = F.Ranker(self.store, runner)
        ranker.fetch(self.jobs(2))
        again = ranker.fetch(self.jobs(2, stages=[300, 301]))
        self.assertEqual((runner.calls, again), (1, [None, None]))
        self.assertEqual(ranker.played, 0)

    def test_the_summary_says_the_pool_broke_and_a_rerun_resumes(self):
        ranker = F.Ranker(self.store, BrokenRunner())
        ranker.fetch(self.jobs(1))
        text = "\n".join(F.run_summary(ranker, False))
        self.assertIn("process pool broke", text)
        self.assertIn("a rerun resumes", text)
        self.assertIn("host errors: 0 battles in 0 pairs", text)
        self.assertNotIn("process pool broke", "\n".join(F.run_summary(F.Ranker(self.store), False)))

    def test_a_real_process_pool_whose_worker_exits_ends_in_poolbroken_and_no_traceback(self):
        from concurrent.futures import ProcessPoolExecutor
        jobs = self.jobs(stages=[100, 999, 101])
        with ProcessPoolExecutor(2) as ex, mock.patch.object(F, "play_block", _worker_dies_on_stage_999):
            runner = F.pool_runner(ex)
            got = []
            with self.assertRaises(F.PoolBroken):
                for i, res in runner([j.block for j in jobs]):
                    got.append(i)
            self.assertNotIn(1, got)  # the pair of the dying worker is never yielded
            # the next call on the same pool: submit raises inside, nothing is submitted, PoolBroken again
            with self.assertRaises(F.PoolBroken):
                list(runner([j.block for j in jobs]))

    def test_a_real_pool_through_the_ranker_stores_no_error_and_stops(self):
        from concurrent.futures import ProcessPoolExecutor
        jobs = self.jobs(stages=[999, 100])
        with ProcessPoolExecutor(2) as ex, mock.patch.object(F, "play_block", _worker_dies_on_stage_999):
            ranker = F.Ranker(self.store, F.pool_runner(ex))
            rows = ranker.fetch(jobs)
            self.assertIsNone(rows[0])
            self.assertTrue(ranker.broken)
            self.assertEqual((ranker.errored, ranker.host_errors()), ({}, 0))
            again = ranker.fetch(self.jobs(stages=[500]))
        self.assertEqual(again, [None])
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).glob("rank-*.json")),
                         sorted(f"rank-{j.key}.json" for j, r in zip(jobs, rows) if r is not None))


class PoolBreakCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_main(self, argv, ranker, status=None, lines=(), inp=None, ss=None):
        ss = ss or SimpleNamespace(ranker=ranker, job_of=None, texts_for=None, runner_for=None, folder=self.tmp.name)
        out = io.StringIO()
        flow = mock.patch.object(F, "rank_flow", return_value=(status, 1, 3, list(lines))) if status else \
            contextlib.nullcontext()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), flow, \
                mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}), \
                mock.patch.object(F, "_common", return_value={"data": None}), \
                mock.patch.object(F, "_rank_inputs", return_value=inp or SimpleNamespace(line_info=[])), \
                mock.patch.object(F, "_rank_session", return_value=ss), mock.patch.object(F, "_write"):
            code = F.main(argv)
        return code, out.getvalue()

    def test_rank_prints_the_table_what_it_knows_the_pool_line_and_exits_1(self):
        ranker = F.Ranker(F.RankStore(self.tmp.name))
        ranker.broken = True
        res = {"blockers": [], "cleared": {"none": []}, "advance": {"none": 0}}
        code, text = self.run_main(["rank"], ranker, "ok", [{"kind": "k", "info": {}, "res": res}])
        self.assertEqual(code, 1)
        self.assertIn("process pool broke", text)
        self.assertIn("line 1 (k)", text)

    def test_rank_baseline_exits_1_and_says_so(self):
        ranker = F.Ranker(F.RankStore(self.tmp.name))
        ranker.broken = True
        line = {"kind": "k", "stages": [1, 2], "prizes": [0, 0], "none": [None, None], "errored": set()}
        code, text = self.run_main(["rank", "--baseline"], ranker, "baseline", [line])
        self.assertEqual(code, 1)
        self.assertIn("process pool broke", text)
        self.assertIn("baseline of blocker 1 not established: not played", text)

    def test_cheapest_plays_no_next_probe_after_the_break(self):
        inp = SimpleNamespace(rows_of={5: 1}, line_info=[{"stages": [5], "kind": "k"}], roster=None, rules=None,
                              formations_of=lambda s: ([{}], Counter()), fielded=lambda s, fs: (set(), set(), set()),
                              lctx_for=lambda s, fs: None)
        runner = BrokenRunner()
        job_of, _ = make(None, None, (), formations=1, seeds=3)
        ranker = F.Ranker(F.RankStore(self.tmp.name), runner)
        ss = SimpleNamespace(ranker=ranker, job_of=job_of, runner_for=lambda k: runner, folder=self.tmp.name,
                             jobs={(5, t): SimpleNamespace(info={"afford": True})
                                   for t in ("resonance=+1", "resonance=+2", "pet:1=+1", "pet:1=+2")})
        with mock.patch("tools.levers.family_templates", return_value=["resonance=+{n}", "pet:1=+{n}"]), \
                mock.patch("tools.levers.max_open", return_value=2):
            code, text = self.run_main(["cheapest", "--stage", "5"], ranker, inp=inp, ss=ss)
        self.assertEqual((code, runner.calls), (1, 1))  # the second family's probe never reaches the pool
        self.assertIn("process pool broke", text)
        self.assertIn("not established: 2 families", text)
        self.assertEqual(ranker.played, 0)


    def test_cheapest_counts_the_days_family_when_the_phase_end_is_unknown(self):
        inp = SimpleNamespace(rows_of={5: 1}, line_info=[{"stages": [5], "kind": "k"}], roster=None, rules=None,
                              formations_of=lambda s: ([{}], Counter()), fielded=lambda s, fs: (set(), set(), set()),
                              lctx_for=lambda s, fs: SimpleNamespace(now=None, buff_config=None, stage_line=7))
        ranker = F.Ranker(F.RankStore(self.tmp.name))
        ss = SimpleNamespace(ranker=ranker, job_of=None, runner_for=lambda k: None, folder=self.tmp.name, jobs={})
        with mock.patch("tools.levers.family_templates", return_value=["days=+{n}"]):
            code, text = self.run_main(["cheapest", "--stage", "5"], ranker, inp=inp, ss=ss)
        self.assertIn("families not evaluated: 1 (days: needs the clock and the buff config)", text)


class StaleRule(unittest.TestCase):
    """Unestablished baselines count in the total, never as won; they can make the verdict undecided."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = F.RankStore(self.tmp.name)

    def flow(self, stages, wins, err=(), show=False, store=None, baseline=False):
        line = [{"kind": "regular AFK", "stages": stages, "prizes": [0] * len(stages)}]
        sim = Sim(lambda s, l: {0} if (s, l) in wins else set(), err=err)
        job_of, texts_for = make(sim, self.store, ("resonance=+5",))
        ranker = F.Ranker(store or self.store, None if show else sim)
        extra = (baseline,) if baseline else ()
        out = F.rank_flow(line, texts_for, job_of, ranker, lambda k: None if show else sim, 1, show, *extra)
        return out, ranker, sim

    def test_the_verdict_function(self):
        v = F.stale_verdict
        self.assertEqual([v(1, 0, 2), v(0, 3, 3), v(0, 1, 3), v(1, 0, 3), v(1, 1, 4), v(1, 1, 3), v(0, 0, 3)],
                         ["stale", "undecided", "ok", "ok", "undecided", "undecided", "ok"])

    def test_lost_errored_won_of_3_is_undecided_and_plays_no_lever(self):
        (status, won, total, lines), ranker, sim = self.flow(
            [101, 102, 103], {(103, "none")}, err={(102, "none", 0)})
        self.assertEqual((status, won, total, lines), ("undecided", 1, 3, [{"unknown": 1}]))
        self.assertEqual({b["lever"] for b in sim.blocks}, {"none"})

    def test_lost_lost_errored_of_3_is_decided_and_goes_on(self):
        (status, won, total, lines), ranker, sim = self.flow([101, 102, 103], set(), err={(103, "none", 0)})
        self.assertEqual((status, won, total), ("ok", 0, 3))  # 1 of 3 at most: below half
        self.assertIn("resonance=+5", {b["lever"] for b in sim.blocks})

    def test_an_errored_baseline_is_never_counted_as_won(self):
        # both baselines lost or errored: won stays 0, however many errored
        (status, won, total, _), _, _ = self.flow([101, 102], set(), err={(101, "none", 0)})
        self.assertEqual((status, won, total), ("undecided", 0, 2))

    def test_won_alone_at_half_is_stale_as_before(self):
        (status, won, total, lines), _, sim = self.flow([101, 102], {(101, "none")})
        self.assertEqual((status, won, total, lines), ("stale", 1, 2, []))
        self.assertEqual({b["lever"] for b in sim.blocks}, {"none"})

    def test_show_with_unplayed_baselines_prints_no_false_verdict(self):
        self.flow([101], set(), baseline=True)  # one baseline is stored (lost), two are not
        (status, won, total, lines), ranker, _ = self.flow([101, 102, 103], set(), show=True)
        self.assertEqual((status, won, total, lines), ("undecided", 0, 3, [{"unknown": 2}]))
        self.assertTrue(ranker.seen)

    def test_the_command_prints_the_undecided_line_and_exits_1(self):
        ranker = F.Ranker(F.RankStore(self.tmp.name))
        ss = SimpleNamespace(ranker=ranker, job_of=None, texts_for=None, runner_for=None, folder=self.tmp.name)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}), \
                mock.patch.object(F, "_common", return_value={}), \
                mock.patch.object(F, "_rank_inputs", return_value=SimpleNamespace(line_info=[])), \
                mock.patch.object(F, "_rank_session", return_value=ss), \
                mock.patch.object(F, "rank_flow", return_value=("undecided", 1, 3, [{"unknown": 1}])), \
                mock.patch.object(F, "_write"):
            code = F.main(["rank"])
        self.assertEqual(code, 1)
        self.assertIn("the stale rule is undecided: 1 of 3 baselines are not established", out.getvalue())
        self.assertIn("rerun", out.getvalue())

    def test_the_undecided_line_reads_forwards_and_show_adds_the_blockers_hint(self):
        ranker = F.Ranker(F.RankStore(self.tmp.name))
        ss = SimpleNamespace(ranker=ranker, job_of=None, texts_for=None, runner_for=None, folder=self.tmp.name)
        texts = {}
        for argv in (["rank"], ["rank", "--show"]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}), \
                    mock.patch.object(F, "_common", return_value={}), \
                    mock.patch.object(F, "_rank_inputs", return_value=SimpleNamespace(line_info=[])), \
                    mock.patch.object(F, "_rank_session", return_value=ss), \
                    mock.patch.object(F, "rank_flow", return_value=("undecided", 1, 3, [{"unknown": 1}])), \
                    mock.patch.object(F, "_write"):
                self.assertEqual(F.main(argv), 1)
            texts[argv[-1]] = out.getvalue()
        for t in texts.values():
            self.assertIn("if they won, the no-upgrade baseline would win half or more", t)
            self.assertNotIn("with them won", t)
        self.assertNotIn("--blockers", texts["rank"])
        self.assertIn("pass the same --blockers", texts["--show"])

    def test_the_baseline_command_prints_undecided_too(self):
        ranker = F.Ranker(F.RankStore(self.tmp.name))
        ss = SimpleNamespace(ranker=ranker, job_of=None, texts_for=None, runner_for=None, folder=self.tmp.name)
        line = {"kind": "k", "stages": [1, 2, 3], "prizes": [0, 0, 0], "none": [None, None, F.build_row(
            F.Job(3, "none", "k", {}, 1, [7]), [result(True)])], "errored": set()}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}), \
                mock.patch.object(F, "_common", return_value={}), \
                mock.patch.object(F, "_rank_inputs", return_value=SimpleNamespace(line_info=[])), \
                mock.patch.object(F, "_rank_session", return_value=ss), \
                mock.patch.object(F, "rank_flow", return_value=("baseline", 1, 3, [line])), \
                mock.patch.object(F, "_write"):
            code = F.main(["rank", "--baseline"])
        self.assertEqual(code, 1)
        self.assertIn("the stale rule is undecided: 2 of 3 baselines are not established", out.getvalue())


# ---- OPT-69: `rank --lever` ------------------------------------------------------------------------------------------

class PickledData(tl.Msg):
    """A BtData stand-in that a block can carry."""
    seed = 7

    def SerializeToString(self, deterministic=False):
        import pickle
        return pickle.dumps(self.__dict__)

    @classmethod
    def FromString(cls, b):
        import pickle
        return cls(**pickle.loads(b))


class PickledHero(Hero):
    def SerializeToString(self, deterministic=False):
        return super().SerializeToString()


class ExplicitLevers(unittest.TestCase):
    """`rank --lever` through the real `_rank_inputs` and `_rank_session`, with a fake Lua, a fake pool and one blocker
    (stage 111). Its formations, in order: PET (fields the pet of camp 2, plays the account's artifact 10), ART (no pet,
    plays artifact 20) and PLAIN (no pet, artifact 10)."""
    PET, ART, PLAIN = [5, 4, 3, 2, 1], [1, 2, 3, 4, 5], [1, 2, 3, 5, 4]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "lineup"
        self.dir.mkdir()
        self.save(111)
        self.blocks, self.wins, self.camp_pet = [], lambda block, order: False, True
        self.now, self.phase, self.buff = 1000, 3, BUFF
        self.err, self.stop = lambda block: False, None  # which blocks have a host error; (blocks to finish, exception)
        self.doc = None
        self.store = Path(self.tmp.name) / "store"

    def save(self, *blockers, **arts):
        """The saved results: 110 won, `blockers` lost; `arts` {"s112": the teams that play artifact 20 there}."""
        blocked = {s: sdoc([], placed=[(self.PET, None, 0, 9), (self.ART, None, 0, 5)],
                           arts=[(o, 20, 1, 0, 5) for o in arts.get(f"s{s}", [self.ART])]) for s in blockers}
        top = {"inputs": saved(110)["inputs"],
               "stages": {"110": sdoc([(self.PLAIN, 3, 5)]), **{str(s): d for s, d in blocked.items()}}}
        (self.dir / "a.json").write_text(json.dumps(top), encoding="utf-8")

    def write(self, args, name, doc):
        self.doc = (name, doc)
        self.real_write(args, name, doc)

    def pool(self, blocks):
        for i, b in enumerate(blocks):
            if self.stop and len(self.blocks) >= self.stop[0]:
                raise self.stop[1]
            self.blocks.append(b)
            err = self.err(b)
            yield i, [result(not err and self.wins(b, t[3]), err, None if err else 0.5) for t in b["tasks"]]

    def held(self):
        """[(the pet level, the team, how many seeds)] of the held-out blocks of the last command."""
        return [(self.pet_level(b), b["tasks"][0][3], b["seeds"]) for b in self.blocks if b["seeds"] != 3]

    def files(self):
        return {p.name: p.read_bytes() for p in self.store.glob("rank-*.json") if b'"wins"' in p.read_bytes()
                and p.name != "rank-levers.json"}

    def pet_level(self, block, camp=2):
        return {c.camp: c.lv for c in PickledData.FromString(block["data"]).self.players[0].campPets}[camp]

    def played(self):
        """[the orders of each block's formations, one entry a formation] of the last command, in the order played."""
        return [[t[3] for t in b["tasks"][::3]] for b in self.blocks]

    def rank(self, *argv, **lctx):
        from gamelab.sim import host
        from tools import accounts, phase_buff, stage_pngs
        self.blocks, self.real_write = [], F._write
        roster = {t: PickledHero(t) for t in (1, 2, 3, 4, 5)}
        data = PickledData(**tl.make_data().__dict__)
        rules = tl.make_rules()
        rules.what_if.heroes.update({t: twi.HeroRules(17, 1, 29, frozenset(), ()) for t in roster})
        lua = mock.MagicMock()
        lua.eval.side_effect = lambda src: (lambda *a: None if "SubordinateID" in src else 100 + a[0])
        ctx = {"uid": UID, "acc": {"up": NS(fields=[NS(self="s")])}, "data": data, "lua": lua, "today": TODAY,
               "progress": {2: {"cur": 110, "point": 10}}, "catalog": CATALOG, "phase": self.phase,
               "buff_for": lambda s: self.buff, "now": self.now}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as st:
            for target, name, value in (
                    (F, "load_context", lambda *a: ctx), (F, "_today", lambda *a: (roster, rules, tl.make_ctx(**lctx))),
                    (F, "rule_flags", lambda *a: {"UseEpGrowth": True, "UseCampPet": self.camp_pet}),
                    (F, "pool_runner", lambda ex, progress=None: self.pool),
                    (F, "_write", self.write),
                    (lineup, "stage_rows", lambda *a: {111: (1, 4, 2, "n"), 112: (1, 4, 2, "m")}),
                    (lineup, "team_pets", lambda lua, order, rule, subs: (102,) if order == self.PET else ()),
                    (lineup, "use_camp_pet", lambda *a: self.camp_pet), (lineup, "template_team", lambda *a: {}),
                    (lineup, "add_config_subs", lambda *a: None), (host, "lua_shape", lambda x: x),
                    (accounts, "area", lambda *a: self.store),
                    (phase_buff, "resolve", lambda *a: ("off", None, None, None)),
                    (phase_buff, "template_buff", lambda *a: None),
                    (history, "engine_digest", lambda: "e"), (stage_pngs, "code_digest", lambda: "c")):
                st.enter_context(mock.patch.object(target, name, value))
            st.enter_context(mock.patch("concurrent.futures.ProcessPoolExecutor", mock.MagicMock()))
            st.enter_context(mock.patch("tools.run_cost.load_rates", return_value=({"team": 1.1}, "reference")))
            st.enter_context(mock.patch.dict("os.environ", {"GAMELAB_KEEP_AWAKE": "0"}))
            st.enter_context(contextlib.redirect_stdout(out))
            st.enter_context(contextlib.redirect_stderr(err))
            try:
                code = F.main(["rank", "--results", str(self.dir), *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_a_spec_that_does_not_parse_exits_2_before_the_account_is_read(self):
        for bad in ("pet:2=5", "pet:2=+0", "bogus=+1", "", "hero:x"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm, \
                    mock.patch.object(F, "load_context", side_effect=AssertionError("must not load")):
                F.main(["rank", "--plan", "--lever", "none", "--lever", bad])
            self.assertEqual(cm.exception.code, 2, bad)
            self.assertIn("--lever", err.getvalue())

    def test_lever_with_hero_levers_is_refused(self):
        code, _, err = self.rank("--plan", "--lever", "pet:2=+3", "--hero-levers")
        self.assertEqual(code, 2)
        self.assertIn("--lever replaces the default candidates", err)
        self.assertEqual(self.rank("--plan", "--lever", "hero:5:epLevel=+1")[0], 0)  # one hero step, named

    def test_lever_with_include_saving_is_refused(self):
        code, _, err = self.rank("--plan", "--lever", "pet:2=+3", "--include-saving")
        self.assertEqual(code, 2)
        self.assertIn("--lever plays what needs saving anyway", err)
        self.assertEqual(self.rank("--plan", "--include-saving")[0], 0)

    def test_an_explicit_run_and_a_default_run_never_write_each_others_files(self):
        own = {"rank.json", "rank-plan.json"}
        given = {"rank-levers.json", "rank-levers-plan.json"}
        self.store.mkdir()
        for mine, others, argv in ((given, own, ["--lever", "resonance=+5"]), (own, given, [])):
            for name in own | given:
                (self.store / name).write_bytes(b"kept " + name.encode())
            for extra in ([], ["--show"], ["--plan"]):
                self.assertEqual(self.rank(*argv, *extra)[0], 0)
            for name in others:
                self.assertEqual((self.store / name).read_bytes(), b"kept " + name.encode())
            for name in mine:
                self.assertTrue({"seeds", "inputs"} & set(json.loads((self.store / name).read_text(encoding="utf-8"))))
        there = self.store / "mine.json"
        self.rank("--lever", "resonance=+5", "--json", str(there))
        self.assertTrue(there.is_file())  # --json still decides
        self.assertEqual((self.store / "rank-levers.json").read_bytes(), b"kept rank-levers.json")

    def test_a_repeated_spec_is_played_once(self):
        self.assertEqual([lv.text(x) for x in F.parse_levers(["gear:1=max", "none", "gear:tank=max", "pet:2=+3"])],
                         ["gear:tank=max", "pet:2=+3"])  # the canonical text decides
        code, _, err = self.rank("--lever", "pet:2=+3", "--lever", " pet:2=+3")
        self.assertEqual((code, len(self.blocks)), (0, 2), err)  # `none` and the pet

    def test_none_alone_is_the_baseline(self):
        a = self.rank("--lever", "none")
        self.assertEqual((a[0], self.played()), (0, [[self.PET, self.ART, self.PLAIN]]))
        self.assertIn("baseline: winnable today 0 of 1 blockers", a[1])
        self.assertEqual(self.doc[0], "rank-baseline.json")
        self.assertEqual([p.name for p in self.store.glob("rank-*.json") if "wins" not in p.read_text()],
                         ["rank-baseline.json"])  # besides the stored pair
        plan = self.rank("--plan", "--lever", "none")[1]
        self.assertEqual(plan, self.rank("--plan", "--baseline")[1])
        self.assertIn("baseline only", plan)

    def test_only_the_given_levers_are_played_and_a_pet_only_on_the_formations_that_field_it(self):
        self.wins = lambda b, order: self.pet_level(b) == 9 and order == self.PET
        code, out, err = self.rank("--lever", "pet:2=+3")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.played(), [[self.PET, self.ART, self.PLAIN], [self.PET]])
        self.assertEqual([self.pet_level(b) for b in self.blocks], [6, 9])
        self.assertIn("pet:2=+3: flips at least 1 of 1 blockers (1 also hold on all 3 seeds); line advances +1 stages; "
                      "needs saving", out)  # played although the balances do not cover it
        self.assertIn("battles actually played 12,", out)

    def test_an_artifact_is_played_on_the_formations_that_play_it(self):
        self.rank("--lever", "artifact:20=+1", "--lever", "artifact:10=+1", knight_ep=720)
        self.assertEqual(self.played()[1:], [[self.ART], [self.PET, self.PLAIN]])
        self.assertEqual({t[5] for t in self.blocks[1]["tasks"]}, {(20, 2)})
        self.assertEqual({t[5] for t in self.blocks[2]["tasks"]}, {None})  # the account's own, at its level in the data

    def test_played_is_one_lever_for_each_artifact_the_formations_play(self):
        self.save(111, 112, s112=[self.PET, self.ART])  # most teams play the account's 10 on 111 and 20 on 112

        def wins(b, order):
            if b["tasks"][0][0] == 111:  # won by one more level of 10, 112 by one more of 20
                own = PickledData.FromString(b["data"]).self.players[0].fairies[0]
                return order == self.PET and (own.tid, own.level) == (10, 3)
            return (20, 2) in [t[5] for t in b["tasks"]]
        self.wins = wins
        code, out, err = self.rank("--lever", "artifact:played=+1", knight_ep=720)
        self.assertEqual(code, 0, err)
        self.assertNotIn("artifact:played", out)
        self.assertNotIn("flips at least 2 of 2", out)  # two purchases, never one upgrade
        self.assertIn("artifact:10=+1: flips at least 1 of 2 blockers", out)
        got = self.pairs()
        self.assertEqual({k: (p["artifact"], p["asked"], p["played"], bool(p["winners"])) for k, p in got.items()}, {
            (111, "artifact:10=+1"): (10, ["artifact:played=+1"], True, True),
            (111, "artifact:20=+1"): (20, ["artifact:played=+1"], True, False),
            (112, "artifact:10=+1"): (10, ["artifact:played=+1"], True, False),
            (112, "artifact:20=+1"): (20, ["artifact:played=+1"], False, False)})  # it did not flip 111
        self.assertEqual([got[111, f"artifact:{i}=+1"]["cost"]["assets"] for i in (10, 20)],
                         [[[1001, 9, 20]], [[1001, 9, 5]]])  # each its own price
        w, = got[111, "artifact:10=+1"]["winners"]
        self.assertEqual((w["artifact"], w["level"]), (10, 2))  # the account's own, at today's level
        self.rank("--lever", "artifact:played=+1", "--lever", "artifact:20=+1", knight_ep=720)
        self.assertEqual(self.pairs()[111, "artifact:20=+1"]["asked"], ["artifact:played=+1", "artifact:20=+1"])

    def test_played_with_no_artifact_known_stays_as_given_and_is_listed(self):
        x = lv.parse("artifact:played=+1")
        self.assertEqual(F.resolve_played([x], []), [(x, ["artifact:played=+1"])])
        self.save()  # no blocker, so no formation
        self.assertEqual(self.rank("--lever", "artifact:played=+1")[0], 0)
        self.assertEqual(self.doc[1]["inputs"]["levers"], ["artifact:played=+1"])

    def test_the_other_formations_keep_the_baselines_results(self):
        none = {"wins": [[0], [1], [0]], "share": [[0.5], [0.0], [0.9]], "key": "n"}
        row = {"wins": [[1]], "share": [[0.1]], "key": "p", "battles": 1}
        self.assertEqual(F.with_baseline(none, row, [2]),
                         {"wins": [[0], [1], [1]], "share": [[0.5], [0.0], [0.1]], "key": "p", "battles": 1})
        self.assertEqual(none["wins"], [[0], [1], [0]])  # the baseline row is not changed
        self.assertIs(F.with_baseline(none, row, None), row)
        self.assertIsNone(F.with_baseline(none, None, [2]))

    def test_a_locked_lever_is_listed_and_not_played(self):
        code, out, err = self.rank("--lever", "pet:2=+20", "--lever", "resonance=+5")
        self.assertEqual((code, len(self.blocks)), (0, 2), err)  # `none` and resonance
        self.assertIn("line 1, blocker 1: pet:2=+20: not played: locked (step to level 16: gap limit 5 reached", out)
        plan = self.rank("--plan", "--lever", "pet:2=+20")[1]
        self.assertIn("pet:2=+20: not played: locked", plan)
        self.assertIn("most battles 9 ", plan)  # `none` alone

    def test_a_step_the_config_or_the_account_lacks_is_listed_with_its_reason(self):
        _, out, _ = self.rank("--lever", "pet:9=+1", "--lever", "artifact:99=+1", "--lever", "days=+3")
        self.assertEqual(len(self.blocks), 1)
        self.assertIn("pet:9=+1: not played: pet:9=+1: the account has no camp 9 pet", out)
        self.assertIn("artifact:99=+1: not played: artifact:99=+1: the account has no such artifact", out)
        self.assertIn("days=+3: not played:", out)

    def test_a_pet_no_formation_fields_is_not_fielded_and_plays_no_battle(self):
        code, out, _ = self.rank("--lever", "pet:1=+1")
        self.assertEqual((code, len(self.blocks)), (0, 1))  # the baseline only
        self.assertIn("line 1, blocker 1: pet:1=+1: not played: not fielded", out)
        self.assertIn("candidates skipped by reason: not fielded 1", self.rank("--plan", "--lever", "pet:1=+1")[1])

    def test_plan_counts_only_the_battles_of_the_given_levers(self):
        code, out, err = self.rank("--plan", "--lever", "pet:2=+3", "--lever", "resonance=+5", "--lever", "pet:1=+1")
        self.assertEqual((code, self.blocks), (0, []), err)
        self.assertIn("levers (given with --lever, in place of the default candidates): 2 over 1 blockers by kind: pet 1, "
                      "resonance 1", out)
        self.assertIn("line 1, blocker 1: pet:2=+3: played on 1 of 3 formations", out)
        self.assertIn("line 1, blocker 1: resonance=+5: played on 3 of 3 formations", out)
        self.assertIn("most battles 21 ", out)  # (3 + 1 + 3) formations x 3 seeds
        self.assertEqual((self.doc[1]["bound"], self.doc[1]["batches"]), (21, [3, 4]))
        self.rank("--lever", "pet:2=+3", "--lever", "resonance=+5", "--lever", "pet:1=+1")
        self.assertEqual(sum(len(b["tasks"]) for b in self.blocks), 21)  # the run plays what the plan said

    def test_show_reads_the_pairs_of_the_given_levers_and_plays_nothing(self):
        code, _, err = self.rank("--show", "--lever", "pet:2=+3")
        self.assertEqual((code, self.blocks), (1, []))
        self.assertIn("nothing played yet", err)
        self.wins = lambda b, order: self.pet_level(b) == 9
        ran = self.rank("--lever", "pet:2=+3", "--lever", "pet:1=+1")[1]
        code, out, _ = self.rank("--show", "--lever", "pet:2=+3", "--lever", "pet:1=+1")
        self.assertEqual((code, self.blocks), (0, []))
        table = lambda t: [x for x in t.splitlines() if x.startswith(("line", "  "))]  # noqa: E731
        self.assertEqual(table(out), table(ran))
        self.assertIn("reused from stored pairs 12", out)
        self.assertIn("not played yet: 1 pairs", self.rank("--show", "--lever", "resonance=+5")[1])

    def test_a_stored_pair_with_equal_lever_text_and_formations_is_reused(self):
        rich = {"balances": {(1001, 7): 10**9, (1001, 9): 10**6, (1001, 5): 10**6}}
        self.rank(**rich)  # the default candidates, each on every formation
        texts = [[t[3] for t in b["tasks"][::3]] for b in self.blocks]
        self.assertTrue(len(texts) > 1 and all(len(x) == 3 for x in texts))  # the default run is as it was
        code, out, _ = self.rank("--lever", "resonance=+5", **rich)
        self.assertEqual((code, self.blocks), (0, []))
        self.assertIn("reused from stored pairs 18", out)
        self.rank("--lever", "pet:2=+3", **rich)
        self.assertEqual(self.played(), [[self.PET]])
        self.rank("--lever", "pet:2=+3", "--lever", "pet:2=+4", **rich)
        self.assertEqual([self.pet_level(b) for b in self.blocks], [10])  # only the new spec

    # ---- the pairs of `rank-levers.json` and `--held-out`
    def pet_wins(self, *levels):
        self.wins = lambda b, order: order == self.PET and self.pet_level(b) in levels

    def pairs(self):
        return {(p["stage"], p["lever"]): p for p in self.doc[1]["pairs"]}

    def test_the_document_holds_every_pair_given_with_its_facts_and_winners(self):
        self.pet_wins(9)
        code, out, err = self.rank("--lever", "pet:2=+3", "--lever", "pet:1=+1", "--lever", "pet:2=+20",
                                   "--lever", "pet:9=+1")
        self.assertEqual((code, self.doc[0]), (0, "rank-levers.json"), err)
        doc = json.loads((self.store / "rank-levers.json").read_text(encoding="utf-8"))
        self.assertIs(doc["what_if"], True)
        self.assertEqual({k: doc["inputs"][k] for k in (*TODAY, "engine", "code")}, {**TODAY, "engine": "e", "code": "c"})
        self.assertEqual([p["lever"] for p in doc["pairs"]], ["pet:2=+3", "pet:1=+1", "pet:2=+20", "pet:9=+1"])
        self.assertEqual(doc["pairs"][0], {
            "kind": "regular AFK", "stage": 111, "shown": "n", "prize": 0, "lever": "pet:2=+3", "asked": ["pet:2=+3"],
            "artifact": None, "gate": "open",
            "cost": {"assets": [[1001, 5, 7 + 8 + 9]], "unresolved": []}, "covered": False, "played": True,
            "reason": None, "formations": 3, "fielded": [0], "wins": [[1, 1, 1], [0, 0, 0], [0, 0, 0]],
            "winners": [{"formation": 0, "wins": 3, "order": self.PET, "slots": None, "artifact": 10, "level": 2,
                         "source": "own placed rows"}]})
        got = [(p["played"], p["reason"], p["winners"], p["wins"]) for p in doc["pairs"][1:]]
        self.assertEqual(got[0], (False, "not fielded", [], None))
        self.assertTrue(got[1][1].startswith("locked (") and doc["pairs"][2]["gate"].startswith("locked ("))
        self.assertIn("the account has no camp 9 pet", got[2][1])
        self.assertIsNone(doc["pairs"][3]["gate"])
        self.assertNotIn("111", out)  # the output stays counts

    def test_the_inputs_name_the_clock_the_question_and_the_price_rules(self):
        import hashlib
        import time
        self.buff = (97, 4, "computed")
        self.save(111, 112)
        t0 = int(time.time())
        with mock.patch.object(time, "time", return_value=t0):  # the clock of WSL is set back now and then
            self.rank("--lever", " pet:2=+3", "--lever", "gear:1=max", "--held-out", "10", "--blockers", "2", "--horizon",
                      "9", "--max-formations", "8", "--when", "2026-12-20")
        got = self.doc[1]["inputs"]
        digest = lambda m: hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()[:16]  # noqa: E731
        self.assertEqual({k: v for k, v in got.items() if k not in (*TODAY, "engine", "code")}, {
            "levers_py": digest(lv), "frontier_py": digest(F), "when": "2026-12-20", "now": 1000, "season": 108,
            "phase": 3, "buffs": {s: {"id": 97, "level": 4, "mode": "computed"} for s in ("111", "112")},
            "levers": ["pet:2=+3", "gear:tank=max"], "seeds": 3, "min_wins": 1, "held_out": 10, "blockers": 2,
            "horizon": 9, "max_formations": 8, "results": [str(self.dir)]})
        self.assertEqual(self.doc[1]["run_at"], t0)
        self.now, self.phase, self.buff = 2000, 2, (97, 5, "computed")
        self.rank("--lever", "pet:2=+3")
        later = self.doc[1]["inputs"]
        self.assertEqual([k for k in ("now", "phase", "buffs", "levers") if later[k] == got[k]], [])

    def test_a_blocker_the_lever_is_not_tested_on_says_why(self):
        self.save(111, 112)
        self.pet_wins(9)  # +3 flips both, +4 neither
        self.rank("--lever", "pet:2=+3", "--lever", "pet:2=+4")
        got = {k: (p["played"], p["reason"]) for k, p in self.pairs().items()}
        self.assertEqual(got, {(111, "pet:2=+3"): (True, None), (111, "pet:2=+4"): (True, None),
                               (112, "pet:2=+3"): (True, None), (112, "pet:2=+4"): (
                                   False, "not tested: no flip of the blocker before it is established")})
        self.assertEqual(self.pairs()[112, "pet:2=+3"]["shown"], "m")

    def test_a_stale_rank_an_undecided_one_and_no_blocker_write_the_document_too(self):
        self.wins = lambda b, order: True
        self.rank("--lever", "pet:2=+3", "--held-out", "10")
        self.assertEqual((self.doc[1]["status"], self.pairs()[111, "pet:2=+3"]["reason"], len(self.blocks)),
                         ("stale", "no lever is played: the saved verdicts are too stale to rank against", 1))
        self.store = self.store.with_name("other")
        self.err = lambda b: True
        self.assertEqual(self.rank("--lever", "pet:2=+3")[0], 1)
        self.assertEqual((self.doc[1]["status"], self.pairs()[111, "pet:2=+3"]["played"]), ("undecided", False))
        self.save()
        self.assertEqual(self.rank("--lever", "pet:2=+3", "--held-out", "10")[0], 0)
        self.assertEqual((self.doc[1]["status"], self.doc[1]["blockers"], self.doc[1]["pairs"]), ("empty", 0, []))

    def test_a_pair_with_host_errors_has_no_winners_and_is_not_established(self):
        self.pet_wins(9, 10)
        self.err = lambda b: self.pet_level(b) == 9
        code, _, _ = self.rank("--lever", "pet:2=+3", "--lever", "pet:2=+4", "--held-out", "10")
        bad, good = (self.pairs()[111, t] for t in ("pet:2=+3", "pet:2=+4"))
        self.assertEqual((code, bad["played"], bad["reason"], bad["winners"], bad["wins"]),
                         (1, False, "not established: host errors", [], None))
        self.assertEqual(good["winners"][0]["held_out"]["lever"]["wins"], 10)  # the other pair is unchanged

    def test_the_reasons_of_a_line_with_no_established_baseline(self):
        base = [{"stage": 1, "none": {"wins": []}, "winnable": True}, {"stage": 2, "none": None, "winnable": False},
                {"stage": 3, "none": None, "winnable": False}]
        got = {"res": {"baseline": base, "blockers": [{"tested": {}}, {"tested": {}}]}, "errored": {(2, "none")}}
        self.assertEqual([F.pair_row(got, "ok", i, "a")[1] for i in range(3)],
                         ["the blocker is winnable today, with no upgrade", "not established: the baseline: host errors",
                          "not established: the baseline: not played"])

    def test_at_most_three_winners_most_wins_first_then_list_order(self):
        wins = [[1, 0, 0], [1, 1, 0], [0, 0, 0], [1, 1, 1], [1, 1, 0], [1, 1, 0]]
        fs = forms(6)
        inp = NS(formations_of=lambda s: (fs, Counter()), levers_of=lambda s, fs: ([], [], Counter()),
                 levers=[(lv.parse("resonance=+5"), ["resonance=+5"])], own={}, facts=lambda *a: {}, fielding=lambda *a: list(range(6)), srows={5: (1, 2, 3, "n")})
        got = {"res": {"baseline": [], "blockers": [{"tested": {"resonance=+5": {"wins": wins}}}]}, "errored": set()}
        got["res"]["baseline"] = [{"stage": 5, "none": {"wins": []}, "winnable": False}]
        info = [{"kind": "k", "stages": [], "prizes": []}, {"kind": "k", "stages": [5], "prizes": [4]}]
        for min_wins, expect in ((1, [3, 1, 4]), (3, [3])):
            p, = F.lever_pairs(info, inp, "ok", [got], min_wins)
            self.assertEqual(([w["formation"] for w in p["winners"]], p["prize"]), (expect, 4))

    def test_a_flip_is_played_on_the_held_out_seeds_under_the_lever_and_under_none(self):
        from tools import winprob
        self.pet_wins(9)
        code, out, err = self.rank("--lever", "pet:2=+3", "--held-out", "10")
        self.assertEqual((code, self.held()), (0, [(9, self.PET, 10), (6, self.PET, 10)]), err)
        run = [t[4] for t in self.blocks[0]["tasks"][:3]]
        h = self.pairs()[111, "pet:2=+3"]["winners"][0]["held_out"]
        self.assertEqual(h["seeds"], winprob.fresh_seeds(10, exclude=run))
        self.assertEqual([t[4] for t in self.blocks[-1]["tasks"]], h["seeds"])
        self.assertFalse(set(h["seeds"]) & set(run))
        self.assertEqual(h["lever"], {"wins": 10, "n": 10, "low": winprob.estimate([1] * 10)["low"]})
        self.assertEqual(h["none"], {"wins": 0, "n": 10, "low": 0.0})
        self.assertIn("held-out: 1 winners of 1 flipped pairs on 10 fresh seeds, under the lever and under `none`; "
                      "established 1 of 1", out)

    def test_no_flip_means_no_held_out_battle(self):
        code, out, _ = self.rank("--lever", "pet:2=+3", "--held-out", "10")
        self.assertEqual((code, self.held(), len(self.blocks)), (0, [], 2))
        self.assertIn("held-out: 0 winners of 0 flipped pairs", out)

    def test_a_formation_that_wins_under_two_levers_plays_its_none_battles_once(self):
        self.pet_wins(9, 10)
        self.rank("--lever", "pet:2=+3", "--lever", "pet:2=+4", "--held-out", "10")
        self.assertEqual(sorted(x[0] for x in self.held()), [6, 9, 10])
        a, b = (self.pairs()[111, t]["winners"][0]["held_out"] for t in ("pet:2=+3", "pet:2=+4"))
        self.assertEqual((a["none"], a["none"]["n"]), (b["none"], 10))

    def test_held_out_is_refused_without_a_lever_with_baseline_and_below_zero(self):
        for argv in (["--held-out", "10"], ["--held-out", "10", "--plan"], ["--held-out", "10", "--lever", "none"],
                     ["--held-out", "10", "--lever", "pet:2=+3", "--baseline"],
                     ["--held-out", "-1", "--lever", "pet:2=+3"]):
            code, _, err = self.rank(*argv)
            self.assertEqual((code, self.blocks), (2, []), argv)
            self.assertIn("--held-out", err)

    def test_the_plan_counts_the_upper_bound_of_the_held_out_battles_and_plays_none(self):
        code, out, _ = self.rank("--plan", "--lever", "pet:2=+3", "--lever", "resonance=+5", "--lever", "pet:1=+1",
                                 "--held-out", "10")
        self.assertEqual((code, self.blocks), (0, []))
        self.assertIn("held-out: at most 120 more battles", out)  # 2 played pairs x 3 winners x 2 x 10
        self.assertEqual((self.doc[0], self.doc[1]["held_out_bound"], self.doc[1]["bound"]),
                         ("rank-levers-plan.json", 120, 21))
        self.assertNotIn("held-out", self.rank("--plan", "--lever", "pet:2=+3")[1])
        self.assertIs(self.doc[1]["explicit"], True)

    def test_a_default_plan_document_has_no_key_of_an_explicit_one(self):
        self.rank("--plan")
        self.assertEqual((self.doc[0], sorted(self.doc[1])), ("rank-plan.json", [
            "baseline", "batches", "blockers", "bound", "dropped", "hero_levers", "include_saving", "levers_by_kind",
            "lines", "lines_without_blocker", "rates_source", "seeds", "skipped", "sources"]))

    def test_held_out_0_plays_none(self):
        self.pet_wins(9)
        _, out, _ = self.rank("--lever", "pet:2=+3", "--held-out", "0")
        self.assertEqual((self.held(), len(self.blocks)), ([], 2))
        self.assertNotIn("held_out", self.pairs()[111, "pet:2=+3"]["winners"][0])
        self.assertNotIn("held-out", out)

    def test_a_rerun_plays_nothing_and_show_writes_the_same_document(self):
        self.pet_wins(9)
        argv = ["--lever", "pet:2=+3", "--lever", "pet:1=+1", "--held-out", "10"]
        self.rank(*argv)
        first = self.doc[1]
        for extra in ([], ["--show", "--json", str(self.store / "shown.json")]):
            self.assertEqual((self.rank(*argv, *extra)[0], self.blocks), (0, []))
            self.assertEqual((self.doc[1]["pairs"], self.doc[1]["inputs"]), (first["pairs"], first["inputs"]))
            self.assertEqual((self.doc[1]["played"], self.doc[1]["reused"]), (0, first["played"]))

    def test_an_explicit_show_never_touches_the_default_document(self):
        self.save(111, 112)
        self.wins = lambda b, order: order == self.PET and self.pet_level(b) == 9 and b["tasks"][0][0] == 111
        ask = ["--lever", "pet:2=+3", "--lever", "resonance=+5"]
        for argv in ([*ask, "--held-out", "10"], ["--lever", "pet:2=+4"], ask):
            self.rank(*argv)
        self.rank(*ask, "--held-out", "10")  # the fullest document is the one in place, and all of it is stored
        path = self.store / "rank-levers.json"
        full = path.read_bytes()
        today, buff = dict(TODAY), self.buff
        for what, argv, change, expect in (
                ("the same question", [*ask, "--held-out", "10"], {}, 0),
                ("another buff", [*ask, "--held-out", "10"], {"buff": (97, 5, "computed")}, 1),
                ("another login", [*ask, "--held-out", "10"], {"login": 2000}, 0),  # the pairs are the same battles
                ("another state", [*ask, "--held-out", "10"], {"state": "new"}, 1),
                ("levers in another order", [*ask[2:], *ask[:2], "--held-out", "10"], {}, 0),
                ("a subset of the levers", [*ask[:2], "--held-out", "10"], {}, 0),
                ("fewer blockers", [*ask, "--held-out", "10", "--blockers", "1"], {}, 0),
                ("no held-out", ask, {}, 0), ("more held-out seeds", [*ask, "--held-out", "20"], {}, 1),
                ("another lever", ["--lever", "pet:2=+2"], {}, 1), ("nothing stored", ask, {"state": "x"}, 1)):
            self.buff = change.get("buff", buff)
            with mock.patch.dict(TODAY, {**today, "login_ms": change.get("login", 1000),
                                         "state": change.get("state", today["state"])}):
                code, _, err = self.rank("--show", *argv)
            self.assertEqual((code, self.blocks, path.read_bytes() == full), (expect, [], True), (what, err))

    def test_show_with_json_writes_what_is_stored_and_names_what_is_not(self):
        self.pet_wins(9)
        self.rank("--lever", "pet:2=+3", "--held-out", "10")
        there = Path(self.tmp.name) / "shown.json"

        def show(*argv):
            there.unlink(missing_ok=True)
            code, out, _ = self.rank("--show", "--json", str(there), *argv)
            doc_ = json.loads(there.read_text(encoding="utf-8"))
            return code, out, doc_, {p["lever"]: p for p in doc_["pairs"]}
        code, out, _, got = show("--lever", "pet:2=+3", "--lever", "pet:2=+4", "--held-out", "10")
        self.assertEqual((code, got["pet:2=+3"]["played"], got["pet:2=+4"]["played"], got["pet:2=+4"]["reason"]),
                         (1, True, False, "not established: not stored"))
        self.assertEqual(got["pet:2=+3"]["winners"][0]["held_out"]["lever"]["wins"], 10)
        self.assertIn("not stored: pet:2=+4 on 3 seeds", out)
        code, out, _, got = show("--lever", "pet:2=+3", "--held-out", "20")
        h = got["pet:2=+3"]["winners"][0]["held_out"]
        self.assertEqual((code, h["lever"], h["none"]), (1, None, None))
        self.assertIn("not stored: none on 20 seeds, pet:2=+3 on 20 seeds", out)
        code, out, doc_, _ = show("--lever", "pet:2=+3", "--held-out", "10")
        self.assertEqual((code, doc_["played"], "not stored: " in out), (0, 0, False))
        self.save(111, 112)  # the baseline of 112 was never played
        code, out, doc_, got = show("--lever", "pet:2=+3", "--held-out", "10")
        self.assertEqual((code, doc_["status"], got["pet:2=+3"]["reason"]),
                         (1, "undecided", "no lever is played: the stale rule is undecided: a baseline is not stored"))
        self.assertIn("not stored: none on 3 seeds", out)
        self.store = self.store.with_name("other")
        code, _, doc_, got = show("--lever", "pet:2=+3", "--lever", "pet:1=+1", "--held-out", "10")
        self.assertEqual((code, doc_["status"], [p["reason"] for p in doc_["pairs"][:2]]),
                         (1, "unplayed", ["not established: not stored", "not fielded"]))
        self.assertFalse((self.store / "rank-levers.json").exists())

    def test_an_interrupted_run_leaves_a_document_that_names_other_levers(self):
        self.rank("--lever", "pet:2=+3")
        self.stop = (0, KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.rank("--lever", "pet:2=+4")
        doc = json.loads((self.store / "rank-levers.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["inputs"]["levers"], ["pet:2=+3"])
        self.assertIsInstance(doc["run_at"], int)

    def test_show_with_no_stored_pair_keeps_the_document_there_is(self):
        self.store.mkdir()
        (self.store / "rank-levers.json").write_bytes(b"kept")
        self.assertEqual(self.rank("--show", "--lever", "pet:2=+3", "--held-out", "10")[0], 1)
        self.assertEqual((self.store / "rank-levers.json").read_bytes(), b"kept")

    def test_an_interrupted_held_out_phase_resumes(self):
        self.pet_wins(9)
        argv = ["--lever", "pet:2=+3", "--held-out", "10"]
        self.stop = (3, KeyboardInterrupt())  # after the baseline, the lever and one held-out pair
        with self.assertRaises(KeyboardInterrupt):
            self.rank(*argv)
        self.assertEqual(self.held(), [(9, self.PET, 10)])
        self.stop = None
        self.assertEqual(self.rank(*argv)[0], 0)
        self.assertEqual([(self.pet_level(b), b["seeds"]) for b in self.blocks], [(6, 10)])  # only what was missing

    def test_a_pool_that_breaks_in_the_held_out_phase_stops_there(self):
        self.pet_wins(9)
        self.stop = (3, F.PoolBroken())
        code, out, _ = self.rank("--lever", "pet:2=+3", "--held-out", "10")
        self.assertEqual((code, len(self.blocks)), (1, 3))
        self.assertIn("process pool broke", out)
        self.assertIn("established 0 of 1", out)
        h = self.pairs()[111, "pet:2=+3"]["winners"][0]["held_out"]
        self.assertEqual((h["lever"]["wins"], h["none"], self.doc[1]["pool_broken"]), (10, None, True))
        self.store = self.store.with_name("other")
        self.stop = (1, F.PoolBroken())  # in the pairs phase: no held-out pair is given to the pool
        self.assertEqual(self.rank("--lever", "pet:2=+3", "--held-out", "10")[0], 1)
        self.assertEqual((len(self.blocks), self.pairs()[111, "pet:2=+3"]["reason"]),
                         (1, "not established: not played"))

    def test_a_host_error_on_the_held_out_seeds_is_not_a_loss(self):
        self.pet_wins(9)
        self.err = lambda b: b["seeds"] == 10 and self.pet_level(b) == 9
        code, _, _ = self.rank("--lever", "pet:2=+3", "--held-out", "10")
        h = self.pairs()[111, "pet:2=+3"]["winners"][0]["held_out"]
        self.assertEqual((code, h["lever"], h["none"]["n"]), (1, None, 10))

    def test_a_default_runs_stored_pairs_are_unchanged(self):
        self.pet_wins(9)
        self.rank()
        before = self.files()
        self.assertGreater(len(before), 1)
        self.rank("--lever", "pet:2=+3", "--held-out", "10")
        after = self.files()
        self.assertEqual({k: after[k] for k in before}, before)
        self.assertEqual(len(after), len(before) + 3)  # the lever's pair and its two held-out ones
        self.rank()
        self.assertEqual((self.blocks, self.doc[0], "pairs" in self.doc[1]), ([], "rank.json", False))

    def test_a_hero_lever_is_named_only_with_verbose(self):
        out = self.rank("--plan", "--lever", "hero:5:epLevel=+1")[1]
        self.assertIn("a hero lever (--verbose names it)", out)
        self.assertNotIn("hero:5", out)
        self.assertIn("hero:5:epLevel=+1: ", self.rank("--plan", "--verbose", "--lever", "hero:5:epLevel=+1")[1])


class BaselineBatch(unittest.TestCase):
    def test_the_plan_counts_one_baseline_batch_a_line_as_the_run_submits(self):
        line = [{"kind": "k", "stages": [101, 102, 103], "prizes": [0, 0, 0]}]
        plan = F.rank_plan([("k", [101, 102, 103])], lambda s: ([{"order": [1]}] * 2, Counter()),
                           lambda s, fs: ([], [], Counter()), 3, baseline=True)
        calls = []
        sim = Sim(lambda s, l: set())
        job_of, texts_for = make(sim, None, ())
        with tempfile.TemporaryDirectory() as d:
            runner = lambda blocks: (calls.append(len(blocks)), sim(blocks))[1]  # noqa: E731
            F.rank_flow(line, texts_for, job_of, F.Ranker(F.RankStore(d), runner), lambda k: runner, 1, False, True)
        self.assertEqual(calls, [3])  # one `fetch` call for the line's three baselines
        self.assertEqual(plan["batches"], [6])  # one batch: 3 blockers x 2 formations


if __name__ == "__main__":
    unittest.main()
