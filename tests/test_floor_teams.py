"""OPT-73: tools.floor_teams on the fake world of tests/test_lineup_main.py (no game data): the fake battle is won only with hero 6
on square 1, so WIN's formation wins every seed and LOSE's none."""
import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import accounts as registry
from gamelab.paths import REPO_ROOT
from gamelab.server import codec
from gamelab.sim import host
from gamelab.web import modes as web_modes
from tests import test_lineup_main as world
from tests.test_lineup_main import LOSE, WIN
from tests.test_lineup_squares import CELLS
from tests.test_records import put_record
from tools import floor_records, floor_teams as ft
from tools import lineup, lineup_seeds, modes, record_file, records, starts, winprob

DATE = "2026-12-26"
OTHER = [["hero", 6, 2, None], ["hero", 1, 8, None], ["hero", 2, 10, None], ["hero", 3, 4, None], ["hero", 4, 5, None],
         ["pet", 9001, 7, None]]   # WIN's heroes, hero 6 on square 2: lost
LEGEND = {1: {1: (11, 2, "true"), 2: (12, 2, "true"), 3: (13, 2, "true")}, 4: {1: (41, 2, "true")}}


class Pure(unittest.TestCase):
    def test_floors(self):
        self.assertEqual([list(ft.parse_floors(t)) for t in ("7", "3-9", "4-4")], [[7], [3, 4, 5, 6, 7, 8, 9], [4]])
        for text in ("0", "9-3", "3-", "a", "", "1-2-3", "-3", "07", " 7", "0-3"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                ft.parse_floors(text)

    def cand(self, *order, slots=(1, 2, 3, 4, 5), sources=1):
        return lineup_seeds.Candidate(tuple(sorted(order)), order, slots, (), sources)

    def play(self, results, first=3, fresh=10):
        """One candidate whose battle on seed i ends with results[i]."""
        calls = []

        def battle(order, slots, seed):
            calls.append(seed)
            return results[seed], 5 if results[seed] is not None else None
        (row,), n = ft.play([self.cand(5, 4, 3, 2, 1)], list(range(first)), list(range(first, first + fresh)), battle)
        self.assertEqual(n, len(calls))
        return {k: v for k, v in row.items() if k != "cand"}

    def test_a_lost_first_seed_ends_the_team(self):
        self.assertEqual(self.play([1, 1, 2] + [1] * 10), {"wins": 2, "seeds": 3, "damage": 15, "host_errors": 0, "first": [2, 3],
                                                           "fresh": None, "sure": False})

    def test_a_team_that_wins_the_first_seeds_plays_the_fresh_ones(self):
        self.assertEqual(self.play([1] * 13), {"wins": 13, "seeds": 13, "damage": 65, "host_errors": 0, "first": [3, 3],
                                               "fresh": [10, 10], "sure": True})
        self.assertEqual(self.play([1] * 12 + [2])["sure"], False)

    def test_a_host_error_is_no_win(self):
        self.assertEqual(self.play([1, None, 1] + [1] * 10), {"wins": 2, "seeds": 3, "damage": 10, "host_errors": 1, "first": [2, 3],
                                                              "fresh": None, "sure": False})
        row = self.play([1] * 12 + [None])
        self.assertEqual((row["wins"], row["host_errors"], row["fresh"], row["sure"]), (12, 1, [9, 10], False))

    def test_sure_needs_ten_fresh_seeds(self):
        for first, fresh, sure in ((3, 0, False), (1, 0, False), (3, 9, False), (3, 10, True), (1, 10, True)):
            with self.subTest(first=first, fresh=fresh):
                row = self.play([1] * 13, first, fresh)
                self.assertEqual((row["wins"], row["seeds"], row["sure"]), (first + fresh, first + fresh, sure))
                self.assertEqual(row["fresh"], [fresh, fresh] if fresh else None)

    def rows(self, *specs):
        return [{"cand": self.cand(*order, slots=slots), "slots": list(slots), "pets": [], "wins": w, "seeds": s, "damage": d,
                 "host_errors": 0, "first": [min(w, 3), 3], "fresh": None if s == 3 else [w - 3, 10], "sure": w == 13}
                for order, slots, w, s, d in specs]

    def test_stage_doc(self):
        rows = self.rows(((5, 4, 3, 2, 1), (1, 2, 3, 4, 5), 1, 3, 9), ((1, 2, 3, 4, 5), (6, 7, 8, 9, 10), 13, 13, 5),
                         ((2, 3, 4, 5, 6), (1, 2, 3, 4, 5), 2, 3, 5))
        make = lambda: ft.stage_doc(11, 2, "dura", {"artifact": None, "cells": {}}, rows, {"ok": 3}, "f")  # noqa: E731
        doc = make()
        self.assertEqual(json.dumps(doc), json.dumps(make()))
        self.assertEqual(len(doc["formations"]), 3)
        self.assertEqual(doc["ranking"], [{"team": [1, 2, 3, 4, 5], "wins": 13, "seeds": 13, "damage": 5},
                                          {"team": [2, 3, 4, 5, 6], "wins": 2, "seeds": 3, "damage": 5}])
        self.assertEqual([(p["order"], p["slots"], p["orders"], p["battles"], p["sure"]) for p in doc["placed"]],
                         [([1, 2, 3, 4, 5], [6, 7, 8, 9, 10], 0, 13, True), ([2, 3, 4, 5, 6], [1, 2, 3, 4, 5], 0, 3, False)])
        self.assertEqual(doc["records"], {"formations": 3, "cases": {"ok": 3}, "forms": "f"})


class Command(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        self.folder = self.tmp / "modes"
        self.npcs, self.battles, self.acc, self.limit_mode = {}, 0, world.make_acc(), 20
        self.defend = {}
        self.acc.update(name=None, user_ms=1)   # the template is not older than the login, so its player-wide parts are played

    def store(self, *rows):
        """rows: (group, units, teams=1)."""
        with records.open_store(self.tmp / "history") as st:
            st.db.execute("DELETE FROM records")
            for i, (group, units, *teams) in enumerate(rows):
                put_record(st.db, f"secret-record-{i}", group, units, *teams)
            st.db.commit()

    def run_(self, *argv, mode="legend-trial", tower="1", floors="1-3", base=True, env=None):
        def profile(data, *mode_and_level):   # the fake BtData has no such fields
            self.profile = mode_and_level
            return data

        def fake_run(*a, **k):
            self.battles += 1
            return world.fake_run(*a, **k)
        self.battles = 0
        dura = {1: {f: (r[0], 0) for f, r in LEGEND[1].items()}}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as st:
            for obj, name, value in (
                    (host, "available", lambda: True), (host, "pool", lambda: None), (host, "lua_shape", world._lua_shape),
                    (host, "new_runtime", world.FakeLua), (host, "load", lambda lua: None), (host, "run", fake_run),
                    (host, "default_ults", lambda lua, g: ("auto", 20)), (codec, "request_key", lambda: b"k"),
                    (registry, "load", dict), (lineup, "read_account", lambda *a, **k: self.acc),
                    (lineup, "group_info", lambda lua, g: (self.limit_mode, 1)), (lineup, "use_camp_pet", lambda lua, r: True),
                    (lineup, "group_cells", lambda lua, g, field=1: dict(CELLS)),
                    (lineup, "field_npcs", lambda lua, g, field=1: self.npcs.get(g, ())),
                    (lineup, "defend_squares", lambda lua, g: self.defend.get(g, ())), (lineup, "pack_hash", lambda: "p"),
                    (lineup, "_init", world.fake_init), (lineup, "battle_profile", profile), (modes, "quiet", contextlib.nullcontext),
                    (modes, "read_legend_config", lambda lua: (108, LEGEND, {}, {})),
                    (modes, "read_idol_config", lambda lua: ({}, dura, []))):
                st.enter_context(mock.patch.object(obj, name, value))
            st.enter_context(mock.patch.dict(lineup._W, clear=True))
            st.enter_context(mock.patch.dict(os.environ, {
                "GAMELAB_WORK_DIR": str(self.tmp), "GAMELAB_HISTORY_DIR": str(self.tmp / "history"), **(env or {})}))
            st.enter_context(contextlib.redirect_stdout(out))
            st.enter_context(contextlib.redirect_stderr(err))
            given = ["--date", DATE, "--tower", tower, "--floors", floors] if base else []
            try:
                code = ft.main([mode, "caps", *given, *argv])
            except SystemExit as e:
                code = e.code
        self.err = err.getvalue()
        return code, out.getvalue()

    def files(self):
        return sorted(p.name for p in self.folder.glob("*")) if self.folder.exists() else []

    def path(self, floor, mode="legend-trial", prefix="floor-teams-"):
        return self.folder / f"{prefix}{mode}-{DATE}-t1-f{floor}.json"

    def doc(self, floor, **kw):
        return json.loads(self.path(floor, **kw).read_text(encoding="utf-8"))

    def test_bad_use(self):
        self.store((11, WIN))
        for argv in (["--acct", "main", "--uid", "5"], ["--plan", "--verify"], ["--seeds", "0"], ["--fresh", "-1"], ["--pla"],
                     ["--floors", "3-"], ["--date", "2026-13-01"], ["--date", "today"], ["--account-from", "nowhere"],
                     ["--out-dir", ""], ["--out-dir", "x", "--verify"], ["--out-dir", str(REPO_ROOT / "tmp-held")]):
            with self.subTest(argv=argv):
                self.assertEqual((self.run_(*argv)[0], self.battles, self.files()), (2, 0, []))
        for left_out in range(3):
            argv = [["--date", DATE], ["--tower", "1"], ["--floors", "1"]]
            argv.pop(left_out)
            with self.subTest(left_out=left_out):
                self.assertEqual(self.run_(*sum(argv, []), base=False)[0], 2)
        self.assertEqual(self.run_(mode="dream-realm")[0], 2)

    def test_unknown_tower_or_floor(self):
        self.store((11, WIN))
        self.assertEqual((self.run_(tower="2")[0], self.battles), (2, 0))
        self.assertIn("the towers 1, 4", self.err)
        self.assertEqual((self.run_(floors="2-4")[0], self.battles), (2, 0))
        self.assertIn("tower 1 has no floor 4 (1-3)", self.err)
        self.assertEqual(self.files(), [])

    def test_play(self):
        self.store((11, WIN), (11, WIN), (11, LOSE), (12, LOSE))
        code, text = self.run_()
        self.assertEqual((code, self.battles), (0, 13 + 3 + 3))   # WIN once for its two records, LOSE on two floors
        self.assertEqual(self.files(), [self.path(1).name, self.path(2).name])
        self.assertIn("  floor 1: 3 formations (ok 3), 2 candidates\n", text)
        self.assertIn("  floor 1: 2 candidates, 1 win every first seed, best fresh 10 of 10\n", text)
        self.assertIn("  floor 2: 1 candidates, 0 win every first seed\n", text)
        self.assertIn("  floor 3: no stored formation\n", text)
        self.assertTrue(text.endswith("floors with stored formations 2 of 3; a recorded team wins every first seed on 1; every fresh "
                                      "seed too on 1; battles 19\n"), text)
        doc = self.doc(1)
        self.assertNotIn("secret", text + json.dumps(doc))
        self.assertNotIn("pool", doc["inputs"])
        self.assertEqual(doc["inputs"]["seed_list"][3:], winprob.fresh_seeds(10, exclude=doc["inputs"]["seed_list"][:3]))
        self.assertEqual((doc["inputs"]["stages"], doc["inputs"]["battle"]), ([11], {"kind": "legend-trial", "std_level": 0, "mode": 20}))
        stage = doc["stages"]["11"]
        self.assertEqual((stage["group"], stage["rule"], len(stage["start"]["cells"]), stage["start"]["artifact"][0]), (11, 2, 13, 30))
        self.assertEqual([(f["sources"], f["wins"], f["seeds"], f["sure"]) for f in stage["formations"]], [(1, 0, 3, False), (2, 13, 13, True)])
        self.assertEqual((stage["placed"][0]["order"], stage["placed"][0]["slots"][:5]), ([6, 1, 2, 3, 4], [1, 8, 10, 4, 5]))
        self.assertEqual([(p["tid"], p["slot"]) for p in stage["placed"][0]["pets"]][:1], [(9001, 7)])
        self.assertEqual(records.fit(WIN, {"hero_slots": [0] * 5, "subs": {}, "pet_start": None}, list(CELLS), CELLS, {1, 2, 3, 4, 6})["case"], "ok")

    def test_the_same_heroes_on_other_squares(self):
        self.store((11, OTHER), (11, WIN))
        self.run_(floors="1")
        stage = self.doc(1)["stages"]["11"]
        self.assertEqual((len(stage["formations"]), len(stage["ranking"]), len(stage["placed"])), (2, 1, 1))
        self.assertEqual((stage["placed"][0]["slots"][0], stage["ranking"][0]["wins"]), (1, 13))
        self.assertNotIn("slots", stage["ranking"][0])

    def test_no_file_when_no_formation_can_be_played(self):
        self.store((11, [["hero", 77, 1, None], *WIN[1:]]), (11, [WIN[0], WIN[0], *WIN[1:]]), (11, WIN, 2), (12, [["hero", 6, 99, None], *WIN[1:]]))
        code, text = self.run_()
        self.assertEqual((code, self.battles, self.files()), (0, 0, []))
        self.assertIn("  floor 1: 3 formations (bad_units 1, multi_team 1, unowned 1), 0 candidates\n", text)
        self.assertIn("  floor 2: 1 formations (bad_squares 1), 0 candidates\n", text)
        self.assertIn("floors with stored formations 2 of 3; a recorded team wins every first seed on 0", text)

    def test_a_hero_that_is_the_floors_npc(self):
        self.npcs = {11: ((900, 6, 13),)}   # static unit 900 is hero 6, on square 13; floor 2 has none
        self.store((11, WIN), (11, LOSE), (12, WIN))
        text = self.run_("--plan")[1]
        self.assertIn("  floor 1: 2 formations (npc_unit 1, ok 1), 1 candidates\n", text)
        self.assertIn("  floor 2: 1 formations (ok 1), 1 candidates\n", text)

    def test_a_unit_on_the_npcs_square_is_moved(self):
        self.npcs = {11: ((900, 77, 8),)}   # LOSE's hero 1 stands on square 8
        self.store((11, LOSE))
        self.assertEqual(self.run_(floors="1")[0], 0)
        self.assertNotIn(8, self.doc(1)["stages"]["11"]["placed"][0]["slots"])

    def test_the_floors_own_units_are_not_the_teams(self):
        self.npcs, self.defend = {11: ((900, 77, 13),)}, {11: (9,), 12: (9,)}
        own = [["other", 0, 13, None], ["other", 0, 9, None]]
        self.store((11, [*WIN, *own]), (11, WIN), (12, [*WIN, *own]), (13, [*WIN, own[1]]))
        code, text = self.run_()
        self.assertEqual((code, self.battles), (0, 13))
        self.assertIn("  floor 1: 2 formations (ok 2), 1 candidates\n", text)               # the same team with and without them
        self.assertIn("  floor 2: 1 formations (bad_units 1), 0 candidates\n", text)        # no NPC is on square 13 there
        self.assertIn("  floor 3: 1 formations (bad_units 1), 0 candidates\n", text)        # and nothing on square 9
        self.assertFalse({13, 9} & set(self.doc(1)["stages"]["11"]["placed"][0]["slots"]))

    def test_a_unit_on_the_protected_square_is_moved(self):
        self.defend = {11: (8,)}   # LOSE's hero 1 stands on square 8
        self.store((11, LOSE))
        self.assertEqual(self.run_(floors="1")[0], 0)
        self.assertNotIn(8, self.doc(1)["stages"]["11"]["placed"][0]["slots"])

    def test_plan(self):
        self.store((11, WIN), (11, LOSE), (12, LOSE))
        code, text = self.run_("--plan")
        self.assertEqual((code, self.battles, self.files()), (0, 0, []))
        want = ("plan: floors 3, with stored formations 2; formations 3 (ok 3); candidates 3; battles 9 first, at most 30 fresh; "
                "without a file yet: {} first\n")
        self.assertTrue(text.endswith(want.format(9)), text)
        self.run_(floors="1")
        self.assertTrue(self.run_("--plan")[1].endswith(want.format(3)))

    def test_without_fresh_seeds_nothing_is_sure(self):
        self.store((11, WIN))
        text = self.run_("--fresh", "0")[1]
        self.assertEqual(self.battles, 3)
        self.assertIn("wins every first seed on 1; every fresh seed too on not known (under 10 fresh seeds); battles 3\n", text)
        self.assertEqual((self.doc(1)["stages"]["11"]["placed"][0]["sure"], self.doc(1)["stages"]["11"]["formations"][0]["fresh"]), (False, None))

    def test_a_saved_floor_is_not_played_again(self):
        self.store((11, WIN), (12, LOSE))
        self.run_()
        before = self.path(1).read_bytes()
        code, text = self.run_()
        self.assertEqual((code, self.battles), (0, 0))
        self.assertIn("1 candidates; saved\n", text)
        self.assertIn("a recorded team wins every first seed on 1; every fresh seed too on 1; battles 0\n", text)
        self.path(1).unlink()
        self.run_()
        self.assertEqual(self.path(1).read_bytes(), before)   # the same run gives the same bytes

    def test_out_dir(self):
        self.store((11, WIN), (12, LOSE))
        held = self.folder / "held"
        self.assertEqual(self.run_("--out-dir", str(held))[0], 0)
        self.assertEqual((self.battles, self.files(), sorted(p.name for p in held.iterdir())),
                         (16, ["held"], [self.path(1).name, self.path(2).name]))
        code, text = self.run_("--out-dir", str(held))
        self.assertEqual((code, self.battles, text.count("; saved\n")), (0, 0, 2))
        (held / self.path(1).name).rename(self.path(1))          # copied over later: saved in the default folder counts too
        self.assertEqual((self.run_("--out-dir", str(held))[0], self.battles), (0, 0))
        doc = self.doc(1)
        doc["inputs"]["pack_hash"] = "q"
        self.path(1).write_text(json.dumps(doc))
        self.assertEqual((self.run_("--out-dir", str(held))[0], self.battles), (0, 13))   # nothing is in its way there
        self.assertEqual(self.doc(1)["inputs"]["pack_hash"], "q")

    def test_the_readers_skip_a_folder_below(self):
        self.store((11, WIN))
        self.run_("--out-dir", str(self.folder / "held"), floors="1")
        (self.folder / "other.json").write_text("{}")
        with mock.patch.object(web_modes, "registered", lambda root: {"modes"}):
            self.assertEqual(web_modes.files(self.tmp, "modes"), ["other.json"])
        self.assertEqual(modes.legend_files(self.folder), ([], []))
        self.assertEqual(floor_records.floor_files(self.folder, 5), ([], []))

    def test_a_floor_with_host_errors_is_played_again(self):
        self.store((11, WIN), (12, LOSE))
        with mock.patch.object(world, "fake_run", side_effect=RuntimeError("x")):
            self.assertEqual(self.run_(floors="1")[0], 0)
        self.assertEqual(self.doc(1)["stages"]["11"]["formations"][0]["host_errors"], 3)
        text = self.run_("--plan", floors="1")[1]
        self.assertIn("1 candidates; saved with host errors, played again\n", text)
        self.assertTrue(text.endswith("without a file yet: 3 first\n"), text)
        held = self.folder / "held"
        self.assertEqual((self.run_("--out-dir", str(held), floors="1")[0], self.battles), (0, 13))
        self.assertEqual(self.doc(1)["stages"]["11"]["formations"][0]["host_errors"], 3)   # only the file it writes is replaced
        self.assertEqual((self.run_(floors="1")[0], self.battles), (0, 13))
        self.assertEqual(self.doc(1)["stages"]["11"]["formations"][0]["host_errors"], 0)
        self.assertEqual((self.run_(floors="1")[0], self.battles), (0, 0))

    def test_a_hire_that_ends_during_the_day_is_named(self):
        self.store((11, WIN))
        self.acc["hired_ending"] = [(6, 34 * 60)]   # a made-up time: 00:34 UTC
        with mock.patch.object(ft.accounts, "leave_out_expired_hires", lambda *a, **k: []):
            self.assertRegex(self.run_("--plan")[1], r"hired hero 6: the hire ends at 00:34 UTC later on the run's day")

    def test_the_pets_of_a_later_floor_count_its_own_subordinates(self):
        other = [["hero", 5, 1, None], *WIN[1:]]   # hero 5 is on floor 2 only, and only it has a subordinate
        self.store((11, WIN), (12, other))
        seen = {}

        def pets(lua, heroes, rule, subs=()):
            seen.setdefault(tuple(sorted(heroes)), set()).add(tuple(subs))
            return (9001,)
        with mock.patch.dict(world.SUBS, {5: 5001}), mock.patch.object(lineup, "team_pets", pets):
            self.assertEqual(self.run_()[0], 0)
        self.assertEqual(seen, {(1, 2, 3, 4, 6): {()}, (1, 2, 3, 4, 5): {(5001,)}})   # the plan and the battle agree

    def test_a_file_of_another_setup_stays(self):
        self.store((11, WIN), (12, LOSE))
        self.run_(floors="1")
        good = self.doc(1)
        changes = [lambda d: d["inputs"].update(pack_hash="q"), lambda d: d["inputs"].update(template_hash="q"),
                   lambda d: d["inputs"].update(ults="backstage"), lambda d: d["inputs"]["account"].update(login_ms=99),
                   lambda d: d["inputs"]["account"].update(uid=1), lambda d: d["inputs"].update(fresh=0),
                   lambda d: d["stages"]["11"]["records"].update(forms="q")]
        for i, change in enumerate(changes):
            doc = copy.deepcopy(good)
            change(doc)
            self.path(1).write_text(json.dumps(doc))
            with self.subTest(i=i):
                code, text = self.run_(floors="1")
                self.assertEqual((code, self.battles, self.doc(1)), (0, 0, doc))
                self.assertIn(f"left as they are: 1 ({self.path(1).name})", text)
        self.path(1).write_text("{")
        self.assertIn("left as they are: 1", self.run_(floors="1")[1])
        self.assertEqual(self.path(1).read_text(), "{")

    def test_the_readers_of_the_file(self):
        self.store((11, WIN), (11, LOSE))
        self.run_(floors="1")
        res = web_modes.read(self.tmp, "modes", self.path(1).name)
        self.assertEqual((res["error"], res["mode"], res["role"]), (None, "legend-trial", "result"))
        team = res["teams"][0]
        self.assertEqual((team["heroes"], team["slots"][:5]), ([6, 1, 2, 3, 4], [1, 8, 10, 4, 5]))
        doc, _ = starts.load(self.path(1))
        self.assertTrue(starts.has_own(doc))
        self.assertEqual(starts.refusal(doc, "p"), "the file does not name its hero pool")
        self.assertEqual(modes.legend_files(self.folder), ([], []))
        self.assertEqual(floor_records.floor_files(self.folder, 5), ([], []))

    def test_dura(self):
        self.store((11, WIN))
        self.assertEqual(self.run_(mode="dura", floors="1")[0], 0)
        doc = self.doc(1, mode="dura")
        self.assertEqual((doc["inputs"]["battle"]["kind"], doc["stages"]["11"]["rule"], self.profile), ("dura", 0, (20, 0)))
        self.limit_mode = 75
        self.assertIn("UNVERIFIED: mode 75 has no reference battle\n", self.run_("--plan", mode="dura", floors="1")[1])

    def test_formations_that_cannot_be_used(self):
        self.store((11, WIN))
        for text in (None, "{"):
            if text:
                record_file.path_of(self.tmp / "history").parent.mkdir(parents=True, exist_ok=True)
                record_file.path_of(self.tmp / "history").write_text(text)
            with self.subTest(text=text):
                code, _ = self.run_(env={"GAMELAB_HISTORY_SPOOL_ONLY": "1"})
                self.assertEqual((code, self.battles), (2, 0))
                self.assertIn("scripts/pc.py inputs --push", self.err)

    def test_a_folder_inside_the_repository(self):
        self.store((11, WIN))
        for env in ({"GAMELAB_WORK_DIR": str(REPO_ROOT / "tmp-work")}, {"GAMELAB_HISTORY_DIR": str(REPO_ROOT / "tmp-history")}):
            with self.subTest(env=env):
                self.assertEqual((self.run_(env=env)[0], self.battles), (2, 0))
        self.assertFalse((REPO_ROOT / "tmp-work").exists() or (REPO_ROOT / "tmp-history").exists())

    def test_an_account_without_a_template(self):
        self.store((11, WIN))
        self.acc["data"] = None
        self.assertEqual((self.run_()[0], self.battles), (1, 0))

    def test_verify(self):
        self.store((11, WIN))
        self.assertEqual(self.run_("--verify")[0], 1)              # nothing to compare
        self.run_(floors="1")
        good = self.doc(1)
        saved = self.path(1, prefix="")
        code, text = self.run_("--verify")
        self.assertEqual((code, self.battles), (1, 0))             # its own files are not what it is compared with
        self.assertIn("verify: 0 of 0 saved rows reproduce (wins and damage), on 0 of 3 floors\n", text)
        saved.write_text(json.dumps(good))
        code, text = self.run_("--verify")
        self.assertEqual((code, self.battles), (0, 13))
        self.assertTrue(text.endswith("verify: 1 of 1 saved rows reproduce (wins and damage), on 1 of 3 floors\n"))
        for key in ("wins", "damage"):
            doc = copy.deepcopy(good)
            doc["stages"]["11"]["placed"][0][key] -= 1
            saved.write_text(json.dumps(doc))
            with self.subTest(key=key):
                code, text = self.run_("--verify")
                self.assertEqual(code, 1)
                self.assertIn(f"  differs: {saved.name}: ", text)
                self.assertIn("verify: 0 of 1 ", text)
        for change in (lambda d: d["inputs"].update(pack_hash="q"), lambda d: d["inputs"].update(template_hash="q"),
                       lambda d: d["inputs"]["account"].update(login_ms=99), lambda d: d["inputs"]["account"].update(state="q"),
                       lambda d: d["inputs"].update(what_if=[1]), lambda d: d["stages"]["11"].update(group=12),
                       lambda d: d["stages"]["11"].pop("start"), lambda d: d["stages"]["11"].update(placed=[])):
            doc = copy.deepcopy(good)
            change(doc)
            saved.write_text(json.dumps(doc))
            code, text = self.run_("--verify")
            self.assertEqual((code, self.battles), (1, 0))
            self.assertIn("no squares): 1\n", text)

    def test_verify_does_not_play_a_team_on_the_protected_square(self):
        self.store((11, WIN))
        self.run_(floors="1")
        self.path(1, prefix="").write_bytes(self.path(1).read_bytes())
        self.defend = {11: (8,)}   # a file from before the rule
        code, text = self.run_("--verify", floors="1")
        self.assertEqual((code, self.battles), (1, 0))
        self.assertIn(f"count as not reproduced: 1 ({self.path(1, prefix='').name})", text)
        self.assertIn("verify: 0 of 1 saved rows reproduce", text)

    def test_verify_takes_a_ranking_row_with_squares(self):
        self.store((11, WIN))
        self.run_(floors="1")
        doc = self.doc(1)
        stage = doc["stages"]["11"]
        p = stage.pop("placed")[0]
        stage["ranking"] = [{"team": p["order"], "slots": p["slots"], "pets": p["pets"], "wins": 13, "seeds": 13, "damage": p["damage"]}]
        self.path(1, prefix="").write_text(json.dumps(doc))
        self.assertEqual(self.run_("--verify")[0], 0)


if __name__ == "__main__":
    unittest.main()
