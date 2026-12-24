"""OPT-68: a stored battle as a formation, and `tools.push check`, on fakes (no game data).

The store is a hand-made SQLite file, the account a hand-made `ladder.Account`, and `ladder.play_stages` is replaced
by one that answers from a table, so what is tested is what reaches the ladder's path and what is counted. Every id,
level and square is made up.
"""
import contextlib
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_ladder_engine import CELLS13, FREE13, GROUP, LINE, RULE, TEAM_SQ, TPL_ART, plain_tpl, sub_unit
from tools import accounts, frontier, history, ladder, lineup, push, records

HEROES = (1, 2, 3, 4, 5)
FIRST, LAST = 101, 106
ROSTER = {h: b"hero %d" % h for h in range(1, 8)}
SHA = {h: hashlib.sha256(b).hexdigest() for h, b in ROSTER.items()}


def stored_units(*extra, heroes=HEROES, squares=TEAM_SQ):
    return [["hero", h, s] for h, s in zip(heroes, squares)] + [list(x) for x in extra]


class Units(unittest.TestCase):
    def fit(self, units, tpl, pets=(), free=FREE13):
        return records.fit(units, tpl, free, CELLS13, {h: 1 for h in range(1, 8)}, pets)

    def test_a_subordinate_gets_its_hero_in_the_stored_order(self):
        tpl = plain_tpl({2: [sub_unit(2, 50, 1), sub_unit(2, 51, 2)], 4: [sub_unit(4, 50, 3)], 7: [sub_unit(7, 52, 6)]})
        got = push.formation_units(stored_units(("sub", 50, 9), ("sub", 51, 11), ("sub", 50, 13)), tpl)
        self.assertEqual(got[:5], [["hero", h, s, None] for h, s in zip(HEROES, TEAM_SQ)])
        self.assertEqual(got[5:], [["sub", 50, 9, 2], ["sub", 51, 11, 2], ["sub", 50, 13, 4]])
        res = self.fit(got, tpl)
        self.assertEqual((res["case"], res["slots"], res["moved"]), ("ok", TEAM_SQ + (9, 11, 13), 0))

    def test_a_pets_own_subordinate_keeps_its_square(self):
        stored = stored_units(("pet", 9001, 9), ("pet", 9002, 11))
        got = push.formation_units(stored, plain_tpl(pets=True))
        self.assertEqual(got[5:], [["pet", 9001, 9, None], ["sub", 9002, 11, None]])
        self.assertEqual(self.fit(got, plain_tpl(pets=True), (9001, 9002))["slots"], TEAM_SQ + (9, 11))
        # as stored, `fit` finds no square for it and takes the lowest free one: another battle
        raw = [[*u, None] for u in stored]
        self.assertEqual(self.fit(raw, plain_tpl(pets=True), (9001, 9002))["slots"], TEAM_SQ + (9, 1))

    def test_a_pet_and_a_heros_subordinate_together(self):
        tpl = plain_tpl({2: [sub_unit(2, 50, 1)]}, pets=True)
        got = push.formation_units(stored_units(("sub", 50, 3), ("pet", 9001, 9)), tpl)
        self.assertEqual(got[5:], [["sub", 50, 3, 2], ["pet", 9001, 9, None]])

    def test_extra_units_the_template_does_not_give_are_refused(self):
        tpl = plain_tpl({2: [sub_unit(2, 50, 1)]})
        for extra in ([], [("sub", 51, 3)], [("sub", 50, 3), ("sub", 50, 6)]):
            with self.subTest(extra), self.assertRaises(ValueError):
                push.formation_units(stored_units(*extra), tpl)
        with self.assertRaises(ValueError):
            push.formation_units(stored_units(("pet", 1, 1), ("pet", 2, 2), ("pet", 3, 3)), plain_tpl())

    def test_the_input_is_not_changed(self):
        units = stored_units(("pet", 9001, 9), ("pet", 9002, 11))
        before = json.dumps(units)
        push.formation_units(units, plain_tpl(pets=True))
        self.assertEqual(json.dumps(units), before)


class Spread(unittest.TestCase):
    def test_over_lines_stages_and_rows(self):
        a = {s: [f"a{s}-{i}" for i in range(3)] for s in range(1, 11)}
        b = {20: ["b0"]}
        got = push.spread([a, b, {}], 6)
        self.assertEqual(got, [(1, "a1-0"), (3, "a3-0"), (5, "a5-0"), (7, "a7-0"), (9, "a9-0"), (20, "b0")])
        every = push.spread([a, b, {}], 1000)
        self.assertEqual((len(every), len({r for _, r in every})), (31, 31))
        self.assertEqual(push.spread([], 5), [])


class World:
    ults = "backstage"

    def __init__(self, tpl, free=FREE13, pets_of=None):
        self.smap = {GROUP: [(s, RULE, LINE, 1) for s in range(FIRST, LAST + 1)]}
        self.roster, self.owned = dict(ROSTER), {h: 3 for h in ROSTER}
        self.tpl, self.free, self.pets_of = tpl, free, pets_of

    def stage(self, row, forms):
        return {"tpl": self.tpl, "cells": CELLS13, "free": self.free, "data": b"", "seeds": [7, 8],
                "pets_of": self.pets_of, "meta": lambda: {"buff": [None, None, "none"]}}


class Check(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name).resolve() / "history"
        self.world = World(plain_tpl())
        self.expired, self.live = [], True
        self.tasks, self.inits, self.override, self.fail = [], [], {}, None
        self.outcomes = {}
        line = {"first": FIRST, "last": LAST, "line": LINE, "kind": "made up"}
        for p in (mock.patch.object(history, "history_dir", lambda *a, **k: self.dir),
                  mock.patch.object(accounts, "resolve", lambda *a: None),
                  mock.patch.object(lineup, "pack_hash", lambda: "pack"),
                  mock.patch.object(history, "engine_digest", lambda: "eng"),
                  mock.patch.object(ladder, "context", self.context),
                  mock.patch.object(ladder, "play_stages", self.play),
                  mock.patch.object(frontier, "classify_lines",
                                    lambda *a: ([(line, FIRST, 0)] if self.live else [], [], []))):
            p.start()
            self.addCleanup(p.stop)

    def context(self, args):
        self.assertEqual(args.history, "off")
        for h in self.expired:
            self.world.owned.pop(h, None)
        ctx = {"progress": None, "catalog": None, "phase": 1, "today": {"uid": 5, "state": "st"}}
        return ladder.Account(ctx, self.world, self.expired, [], {TPL_ART: 4}, TPL_ART, {})

    def play(self, tasks, workers, init):
        self.tasks, self.inits = list(tasks), [*self.inits, init]
        for t in self.tasks:
            if self.fail == t["stage"]:
                yield t["stage"], None, "RuntimeError: made up"
                continue
            yield t["stage"], {f["id"]: [{"seed": s, **self.outcomes[f["id"]], **self.override.get(f["id"], {})}
                                         for s in t["seeds"]] for f in t["formations"]}, None

    def store(self, *rows):
        """Rows as dicts over the defaults of a reproducible battle; the key is "k<position>"."""
        self.dir.mkdir()
        con = sqlite3.connect(self.dir / "battles.db")
        con.executescript(history._SCHEMA)
        for i, over in enumerate(rows):
            r = {"stage": FIRST, "site": "team", "pack_hash": "pack", "engine_digest": "eng", "uid": 5,
                 "account_state": "st", "seed": 70 + i, "ults": '"backstage"', "units": stored_units(),
                 "artifact_id": TPL_ART, "result": 1, "damage": 1000 + i, "battle_secs": 30 + i, **over}
            stage, site, key = r.pop("stage"), r.pop("site"), f"k{i}"
            r.setdefault("hero_blobs", json.dumps([SHA[u[1]] for u in r["units"] if u[0] == "hero"]))
            r["units"] = json.dumps(r["units"])
            self.outcomes[key] = {"result": r["result"], "damage": r["damage"], "secs": r["battle_secs"], "ms": 1}
            r["battle_key"] = key
            con.execute(f"INSERT INTO battles ({', '.join(r)}) VALUES ({','.join('?' * len(r))})", list(r.values()))
            for seq in (1, 2):  # sighted twice: still one battle
                con.execute("INSERT INTO sightings (battle_key, run_id, pid, seq, source, site, stage) "
                            "VALUES (?,?,?,?,?,?,?)", (key, "r", i, seq, "optimizer", site, str(stage)))
        con.commit()
        con.close()

    def run_(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = push.main(["check", "--acct", "acct1", "--workers", "1", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def last(self, out):
        return out.splitlines()[-1]

    def test_every_battle_plays_on_its_own_seed_with_history_off(self):
        self.store({}, {"result": 2}, {"stage": LAST}, {"site": "screen"})
        before = (self.dir / "battles.db").read_bytes()
        code, out, _ = self.run_()
        self.assertEqual((code, self.last(out)),
                         (0, "push check: 3 of 3 stored battles reproduced (result, damage, seconds)"))
        self.assertEqual(sorted((t["stage"], t["seeds"], [f["id"] for f in t["formations"]]) for t in self.tasks),
                         [(FIRST, [70], ["k0"]), (FIRST, [71], ["k1"]), (LAST, [72], ["k2"])])
        self.assertEqual(self.tasks[0]["formations"][0]["slots"], TEAM_SQ)
        self.assertIsNone(self.tasks[0]["formations"][0]["play"])  # the template's artifact: no swap
        self.assertIsNone(self.inits[0][3])  # no spool
        self.assertEqual((self.dir / "battles.db").read_bytes(), before)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["battles.db"])

    def test_a_difference_in_any_of_the_three_fails(self):
        self.store({}, {}, {}, {})
        self.override = {"k0": {"result": 2}, "k1": {"damage": 1}, "k2": {"secs": 1}}
        code, out, _ = self.run_()
        self.assertEqual(code, 1)
        self.assertIn("differ: 3 (result 1, damage 1, seconds 1)", out)
        self.assertIn("push check: 1 of 4 stored", self.last(out))

    def test_a_subordinate_and_a_pet_stage(self):
        self.world.tpl = plain_tpl({2: [sub_unit(2, 50, 1)]}, pets=True)
        self.world.pets_of = lambda team: (9001, 9002)
        self.store({"units": stored_units(("sub", 50, 3), ("pet", 9001, 9), ("pet", 9002, 11))})
        code, out, _ = self.run_()
        self.assertEqual(code, 0)
        self.assertEqual(self.tasks[0]["formations"][0]["slots"], TEAM_SQ + (3, 9, 11))
        self.assertIn("with a subordinate 1, with a camp pet 1 (with the pet's own subordinate 1)", out)

    def test_another_pet_square_is_counted_apart(self):
        self.world.pets_of = lambda team: (9001,)
        self.world.tpl = plain_tpl(pets=True)
        self.world.free = [s for s in FREE13 if s != 9]
        self.store({"units": stored_units(("pet", 9001, 9))}, {"units": stored_units(("pet", 9001, 11))})
        code, out, _ = self.run_()
        self.assertEqual(code, 0)
        self.assertIn("not compared: not_exact 1", out)
        self.assertIn("1 of 1 stored", self.last(out))
        self.assertEqual([f["id"] for t in self.tasks for f in t["formations"]], ["k1"])

    def test_other_extra_units_are_counted_apart(self):
        self.store({"units": stored_units(("sub", 50, 3))}, {})
        code, out, _ = self.run_()
        self.assertEqual(code, 0)
        self.assertIn("not compared: other_subs 1", out)

    def test_nothing_compared_is_not_a_pass(self):
        self.store({"units": stored_units(("sub", 50, 3))})
        code, out, _ = self.run_()
        self.assertEqual((code, self.last(out)[:18]), (1, "push check: 0 of 0"))

    def test_rows_of_other_inputs_are_left_out_and_counted(self):
        self.store({}, {"pack_hash": "old"}, {"account_state": "old"}, {"uid": 6},
                   {"hero_blobs": json.dumps(["old"] * 5)}, {"buff_id": 97, "buff_level": 3}, {"ults": '"auto"'},
                   {"error": "made up", "result": None})
        code, out, _ = self.run_()
        self.assertEqual(code, 0)
        self.assertIn("in progress: 8; of today's inputs 1; left out: a stored host error 1; another account state 3; "
                      "another buff or ults 2; another pack 1", out)
        self.assertIn("1 of 1 stored", self.last(out))

    def test_no_stored_row(self):
        code, _, err = self.run_()
        self.assertEqual(code, 1)
        self.assertIn("no history store", err)
        self.store()
        code, _, err = self.run_()
        self.assertEqual(code, 1)
        self.assertIn("no stored battle of today's pack and account state", err)
        self.assertEqual(self.tasks, [])

    def test_a_store_without_tables_and_no_line_in_progress(self):
        self.dir.mkdir()
        sqlite3.connect(self.dir / "battles.db").close()
        (self.dir / "battles.db").touch()
        code, _, err = self.run_()
        self.assertEqual(code, 1)
        self.assertIn("no battle tables", err)
        self.live = False
        code, _, err = self.run_()
        self.assertEqual(code, 1)
        self.assertIn("no line in progress", err)

    def test_sample_below_one_is_a_usage_error(self):
        for n in ("0", "-3", "x"):
            with self.subTest(n):
                code, _, err = self.run_(f"--sample={n}")
                self.assertEqual(code, 2)
                self.assertIn("--sample", err)

    def test_sample_limits_the_battles(self):
        self.store(*[{"stage": s} for s in range(FIRST, LAST + 1)])
        code, out, _ = self.run_("--sample", "2")
        self.assertEqual((code, self.last(out)[:18]), (0, "push check: 2 of 2"))

    def test_an_expired_hire_is_counted_and_not_played(self):
        self.expired = [6]
        self.store({"units": stored_units(heroes=(1, 2, 3, 4, 6))}, {})
        code, out, _ = self.run_()
        self.assertEqual(code, 0)
        self.assertIn("not compared: expired_hire 1", out)
        self.assertIn("1 of 1 stored", self.last(out))

    def test_a_host_error_is_counted_and_exits_3(self):
        self.store({}, {})
        self.override = {"k0": {"result": None, "damage": 0, "secs": None}}
        code, out, _ = self.run_()
        self.assertEqual(code, 3)
        self.assertIn("battles with a host error: 1; stages that failed: 0", out)
        self.assertIn("1 of 2 stored", self.last(out))

    def test_a_failed_stage_is_a_host_error_of_its_battles(self):
        self.store({}, {"stage": LAST})
        self.fail = LAST
        code, out, err = self.run_()
        self.assertEqual(code, 3)
        self.assertIn("battles with a host error: 1; stages that failed: 1", out)
        self.assertIn("a stage failed: RuntimeError", err)
        self.assertNotIn(str(LAST), out + err)


if __name__ == "__main__":
    unittest.main()
