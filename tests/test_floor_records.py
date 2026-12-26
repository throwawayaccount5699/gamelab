"""OPT-73: the pool cut of a floor's stored records and the measurement over saved floor files (synthetic, but one test)."""
import contextlib
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from math import comb
from pathlib import Path
from unittest import mock

from gamelab.paths import REPO_ROOT
from gamelab.sim import host
from tests.test_records import hero_units, put_record
from tools import floor_records as fr
from tools import records

UID = 987654321
POOL = [7008, 7001, 7002, 7003, 7004, 7005, 7006, 7007]
LOGIN = 1_800_000_000_000  # ms
FREE = {"races": frozenset(), "jobs": frozenset(), "allow": frozenset(), "count": None}
UNITS = {h: (1, 1) for h in POOL}


def form(*heroes, teams=1, rid="secret-record"):
    return (rid, "record", 9, teams, hero_units(*heroes) + [["pet", 5000, 13, None]])


def row(team, wins=3, damage=100, ms=5):
    return {"team": list(team), "wins": wins, "seeds": 3, "damage": damage, **({"ms": ms} if ms else {})}


def floor_doc(group, ranking, pool=POOL, ladder=None, battles=None, state="s", **inputs):
    return {"inputs": {"pool": ",".join(map(str, pool)), "size": 5, "seeds": 3, "phase1_seeds": 1, "top": 20, "ults": "auto",
                       "seed_list": [1, 2, 3], "what_if": [], "template_hash": "t", "pack_hash": "p",
                       "account": {"uid": UID, "login_ms": LOGIN, "state": state},
                       **({"ladder": ladder} if ladder else {}), **inputs},
            "stages": {str(group): {"phase1": {"battles": comb(len(pool), 5) if battles is None else battles, "wins": 1,
                                               "host_errors": 0}, "ranking": ranking, "placed": []}}}


class PoolCut(unittest.TestCase):
    def cut(self, pool, *forms):
        return fr.pool_cut(pool, forms, 5)

    def test_no_formation(self):
        self.assertEqual(self.cut(POOL), ([], {"formations": 0, "multi_team": 0, "heroes": 0, "inside": 0, "outside": 0,
                                               "teams": 0}))

    def test_only_multi_team_formations(self):
        cut, n = self.cut(POOL, form(*POOL[:5], teams=2), form(*POOL[:5], teams=5))
        self.assertEqual((cut, n["formations"], n["multi_team"], n["heroes"]), ([], 2, 2, 0))

    def test_hero_twice_in_a_formation(self):
        cut, n = self.cut(POOL, form(7001, 7001, 7002))
        self.assertEqual((cut, n["heroes"], n["inside"]), ([7001, 7002], 2, 2))

    def test_equal_to_the_pool(self):
        cut, n = self.cut(POOL, form(*POOL[:5]), form(*POOL[3:]))
        self.assertEqual((cut, n["teams"]), (POOL, comb(8, 5)))

    def test_smaller_than_the_team(self):
        cut, n = self.cut(POOL, form(7001, 7002, 1, 2, 3))
        self.assertEqual((cut, n["inside"], n["outside"], n["teams"]), ([7001, 7002], 2, 3, 0))

    def test_empty_pool(self):
        cut, n = self.cut([], form(*POOL[:5]))
        self.assertEqual((cut, n["inside"], n["outside"]), ([], 0, 5))

    def test_order_of_the_pool_is_kept(self):
        self.assertEqual(self.cut(POOL, form(7005, 7003, 7008, 7001, 7002))[0], [7008, 7001, 7002, 7003, 7005])


class SearchPool(unittest.TestCase):
    def test_default_and_record_heroes_in_the_one_order(self):
        order, default = POOL, POOL[:3]
        got = fr.search_pool(order, default, [form(7007, 7004, 6999), form(7005, 7001)])
        self.assertEqual(got, [7008, 7001, 7002, 7004, 7005, 7007])   # 6999 is not owned; no record uses 7003 or 7006
        self.assertEqual(fr.search_pool(order, default, [form(7006, teams=2)]), default)
        self.assertEqual(fr.search_pool(order, default, []), default)


class Check(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.work = Path(t.name).resolve()
        self.modes = self.work / "modes" / "main"
        self.modes.mkdir(parents=True)
        self.towers = {"dura": {1: {1: (11, FREE), 2: (12, FREE), 3: (13, None)}}, "legend-trial": {2: {1: (21, FREE)}}}
        for p in (mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work),
                                               "GAMELAB_HISTORY_DIR": str(self.work / "history")}),
                  mock.patch.object(fr.accounts, "resolve", lambda ap, acct: (acct, UID)),
                  mock.patch.object(fr, "read_towers", lambda groups: self.towers and (self.towers, UNITS))):
            p.start()
            self.addCleanup(p.stop)

    def put(self, name, doc):
        (self.modes / f"{name}.json").write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")

    def store(self, *rows):
        """rows: (group, heroes, teams)."""
        with records.open_store(self.work / "history") as st:
            for i, (grp, heroes, teams) in enumerate(rows):
                put_record(st.db, f"secret-record-{i}", grp, hero_units(*heroes), teams=teams)
            st.db.commit()

    def roster(self, heroes=POOL, hired=None):
        d = self.work / "modes" / "state"
        d.mkdir(exist_ok=True)
        (d / "roster-main.json").write_text(json.dumps({"version": 1, "heroes": heroes, "hired": hired or {},
                                                        "hire_days": 30, "login_ms": LOGIN}), encoding="utf-8")

    def run_check(self, *more):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fr.main(["check", "--acct", "main", *more])
        self.err = err.getvalue()
        return code, out.getvalue()

    def test_counts_and_no_ids_printed(self):
        self.store((11, POOL[:5], 1), (11, [*POOL[:4], 6999], 1), (12, POOL[3:], 1), (12, POOL[:5], 5))
        self.roster()
        a, b = POOL[:5], POOL[1:6]
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(a), row(b, wins=2)]))   # cut: the first five, a winner
        self.put("dura-2026-01-01-t1-f2", floor_doc(12, [row(b), row(a)]))           # cut: the last five, no winner
        self.put("dura-2026-01-01-t1-f3", floor_doc(13, [row(b), row(a, wins=1)]))   # floor 2's best team wins here
        self.put("dura-2026-01-02-t1-f3", floor_doc(13, [row(a, wins=1)]))           # another day: no pair
        code, text = self.run_check()
        self.assertEqual(code, 0, text)
        lines = text.splitlines()
        self.assertIn("full searches on file: 4 (Dura 4, Legend Trial 0); with a team that wins every seed: 3", lines)
        self.assertIn("record heroes: floors with stored records 2 of 4; cut smaller than the pool 2; a listed winner inside the "
                      "cut 1 of 2; teams in the cuts 2 against 112 in the pools", lines)
        self.assertIn("carry: pairs 2; the lower floor's best team is a listed winner above: 2 of 2", lines)
        self.assertIn("dura tower 1: floors with records 2 of 3; records 4, usable with the account's own heroes 2; floors with a "
                      "usable record 2; floors whose owned record heroes make a team 2", lines)
        self.assertIn("same battle, same result: 1 of 1 rows that two files of one floor and account state share", lines)
        self.assertEqual(lines[-1], "check: ok")
        self.assertIsNone(re.search(r"\b(70\d\d|6999)\b|secret|" + str(UID), text))

    def test_carry_needs_the_same_order(self):
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])]))
        self.put("dura-2026-01-01-t1-f2", floor_doc(12, [row(POOL[4::-1])]))
        self.assertIn("listed winner above: 0 of 1", self.run_check()[1])

    def test_no_store(self):
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])]))
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("floors with stored records 0 of 1", text)
        self.assertFalse((self.work / "history").exists())

    def test_store_without_the_record_tables(self):
        (self.work / "history").mkdir()
        sqlite3.connect(self.work / "history" / "battles.db").close()
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])]))
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("floors with stored records 0 of 1", text)

    def test_formations_that_cannot_be_read(self):
        with mock.patch.object(fr.lineup_seeds, "load_formations", side_effect=RuntimeError("do this first")):
            code, text = self.run_check()
        self.assertEqual((code, text), (1, ""))
        self.assertIn("do this first", self.err)

    def test_history_folder_inside_the_repository(self):
        self.assertEqual(self.run_check("--dir", str(REPO_ROOT / "tmp-history"))[0], 2)

    def test_no_roster(self):
        self.store((11, POOL[:5], 1))
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("dura tower 1: floors with records 1 of 3; records 1, usable: not known (tools.web roster --acct main)", text)

    def test_no_pack(self):
        self.towers = None
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("towers: not counted (no decoded pack)", text)
        self.assertIn("full searches on file: 0", text)

    def test_records_of_a_floor_without_a_file(self):
        self.store((21, POOL[:5], 1))
        self.roster()
        text = self.run_check()[1]
        self.assertIn("floors with stored records 0 of 0", text)
        self.assertIn("legend-trial tower 2: floors with records 1 of 1; records 1, usable with the account's own heroes 1", text)

    def test_hire_that_ended_before_the_login(self):
        self.store((11, POOL[:5], 1))
        for days_ago, usable in ((31, 0), (29, 1)):
            self.roster(hired={POOL[0]: LOGIN // 1000 - days_ago * 86400})
            with self.subTest(days_ago=days_ago):
                self.assertIn(f"usable with the account's own heroes {usable}; floors with a usable record {usable}; "
                              f"floors whose owned record heroes make a team {usable}", self.run_check()[1])

    def test_limits_of_the_floor(self):
        self.store((11, POOL[:5], 1))
        self.roster()
        for lim in ({**FREE, "count": (4, "less_equal")}, {**FREE, "races": frozenset({2})}):
            self.towers["dura"][1][1] = (11, lim)
            with self.subTest(lim=lim):
                self.assertIn("own heroes 0; floors with a usable record 0; floors whose owned record heroes make a team 0",
                              self.run_check()[1])

    def test_file_that_does_not_parse(self):
        self.put("dura-2026-01-01-t1-f1", "{")
        self.put("dura-2026-01-01-t1-f2", {"stages": {}})
        self.put("dura-2026-01-01-t1-f3", floor_doc(13, [row(POOL[:5])]))
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("cannot be read, left out: 2 (dura-2026-01-01-t1-f1.json, dura-2026-01-01-t1-f2.json)", text)
        self.assertIn("full searches on file: 1 ", text)

    def test_files_left_out(self):
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])], what_if=[{"x": 1}]))
        self.put("dura-2026-01-01-t1-f2", floor_doc(12, [row(POOL[:5])], score="damage"))
        self.put("dura-2026-01-01-t1-f3", floor_doc(13, [row(POOL[:5])], account={"uid": 1}))
        self.put("legend-trial-2026-01-01-t2-f1", floor_doc(21, [row(POOL[:5])], battles=3))   # not every team
        self.put("legend-trial-2026-01-02-t2-f1", floor_doc(21, [row(POOL[:5])], pool=POOL[:5]))  # one team
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("full searches on file: 0 ", text)
        self.assertNotIn("cannot be read", text)

    def test_teams_that_do_not_fit_are_not_missing(self):
        doc = floor_doc(11, [row(POOL[:5])], battles=50)
        doc["stages"]["11"]["left_out"] = {"teams": 6, "of": 56, "reason": "x"}
        self.put("dura-2026-01-01-t1-f1", doc)
        self.assertIn("full searches on file: 1 ", self.run_check()[1])

    def test_ladder_files(self):
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])], pool=POOL[:5], ladder={"step": "carry", "of": 8}))
        self.put("dura-2026-01-01-t1-f2", floor_doc(12, [row(POOL[:5], wins=1)], ladder={"step": "search"}))
        self.put("dura-2026-01-01-t1-f3", floor_doc(13, [row(POOL[:5])], pool=POOL[:6], ladder={"step": "records"}))
        code, text = self.run_check()
        self.assertEqual(code, 0, text)
        # carry: 1 + 3 against 56 + 20 * 3; the search: 56 + 3 against the same
        self.assertIn("ladder files: 3; with a winner 2; without one and not searched in full 0; battles 63 against 232 in full "
                      "(1 files do not name the full pool's size)", text)
        self.assertIn("full searches on file: 1 ", text)

    def test_ladder_file_that_overclaims(self):
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5], wins=1)], pool=POOL[:6], ladder={"step": "records", "of": 8}))
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("not searched in full 1;", text)
        self.assertTrue(text.splitlines()[-1].startswith("check: FAILED: 1 ladder files"))

    def test_full_searches_with_host_errors_are_named(self):
        for fl, errors in ((1, 0), (2, 7)):
            doc = floor_doc(10 + fl, [row(POOL[:5])])
            doc["stages"][str(10 + fl)]["phase1"]["host_errors"] = errors
            self.put(f"dura-2026-01-01-t1-f{fl}", doc)
        code, text = self.run_check()
        self.assertEqual(code, 0)   # both floors have a winner
        self.assertIn("full searches on file: 2 ", text)
        self.assertIn("full searches with host errors: 1 (dura-2026-01-01-t1-f2.json)\n", text)

    def test_a_losing_ladder_search_with_host_errors_is_not_in_full(self):
        for wins, errors, code in ((1, 0, 0), (1, 7, 1), (3, 7, 0)):
            doc = floor_doc(11, [row(POOL[:5], wins=wins)], ladder={"step": "search"})
            doc["stages"]["11"]["phase1"]["host_errors"] = errors
            self.put("dura-2026-01-01-t1-f1", doc)
            with self.subTest(wins=wins, errors=errors):
                got, text = self.run_check()
                self.assertEqual(got, code)
                self.assertIn(f"without one and not searched in full {code};", text)

    def test_a_ladder_search_without_a_pool_was_not_in_full(self):
        for pool, code in ((POOL[:4], 1), ([], 1), (POOL[:5], 0)):   # a pool of just one team is searched in full by it
            self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5], wins=1)], pool=pool, battles=1, ladder={"step": "search"}))
            with self.subTest(pool=len(pool)):
                got, text = self.run_check()
                self.assertEqual(got, code)
                self.assertIn(f"without one and not searched in full {code};", text)

    def test_records_against_the_pool_of_the_newest_full_search(self):
        self.store((11, POOL[:5], 1), (11, [*POOL[:4], POOL[7]], 1), (12, POOL[3:], 1), (12, [*POOL[:4], 6999], 1), (12, POOL[2:7], 5))
        self.roster()
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])]))
        self.put("dura-2026-01-02-t1-f3", floor_doc(13, [row(POOL[:5])], pool=POOL[:7]))
        self.put("dura-2026-01-03-t1-f3", floor_doc(13, [row(POOL[:5])], pool=POOL[:5]))   # one team is no full search
        with mock.patch.object(fr, "default_pools", return_value=mock.Mock(side_effect=AssertionError("not asked"))):
            text = self.run_check()[1]
        self.assertIn("\n  pool of the full search of 2026-01-02: usable records wholly inside 1 of 3; owned record heroes outside it 1 "
                      "(in 2 records)\n", text)
        self.assertIsNone(re.search(r"\b(70\d\d|6999)\b|secret|" + str(UID), text))

    def test_records_against_the_default_pool_without_a_full_search(self):
        self.store((21, POOL[:5], 1), (21, POOL[3:], 1))
        self.roster()
        for pool, want in ((POOL[:6], "usable records wholly inside 1 of 2; owned record heroes outside it 2 (in 1, 1 records)"),
                           (POOL, "usable records wholly inside 2 of 2; owned record heroes outside it 0"), (None, "not known")):
            with self.subTest(pool=pool), \
                    mock.patch.object(fr, "default_pools", return_value=lambda mode, lim: pool and (POOL, pool)):
                self.assertIn(f"\n  default pool, no full search on file: {want}\n", self.run_check()[1])

    def test_default_pools(self):
        self.assertIsNone(fr.default_pools([], "main", UNITS)("dura", FREE))   # no file names a capture folder
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])], captures=["../x/captures/streams/cap", "../gone"]))
        cap = self.work / "captures" / "streams" / "cap"
        cap.mkdir(parents=True)
        files, _ = fr.floor_files(self.modes, UID)
        acc = {"user_ms": LOGIN}
        fits = mock.Mock(side_effect=lambda dirs, acc, p, k, extras, battles, keep: [extras, battles, *filter(keep, POOL)])
        with mock.patch.object(host, "pool", return_value=None), mock.patch.object(fr.modes.codec, "request_key", return_value=b""), \
                mock.patch.object(fr.accounts, "read_account", return_value=acc) as read, \
                mock.patch.object(fr.accounts, "leave_out_expired_hires") as hires, mock.patch.object(fr.modes, "own_pools", fits), \
                mock.patch.object(fr.modes, "default_state", return_value=[]):
            pool = fr.default_pools(files, "main", UNITS)
            self.assertEqual(read.call_count, 0)
            self.assertEqual(pool("dura", FREE), [(None, 20), (73,), *POOL])
            self.assertEqual(pool("legend-trial", {**FREE, "races": frozenset({2})}), [(None, 20), (20,)])
            pool("dura", FREE)
            self.assertEqual((read.call_count, fits.call_count), (1, 2))
            self.assertEqual(read.call_args.args[0], [str(cap)])
            hires.assert_called_once_with(acc, LOGIN / 1000)
            fr.default_pools(files, "main", UNITS, ["given"])
            self.assertEqual([(c.args[0], c.kwargs.get("account_from")) for c in read.call_args_list[1:]],
                             [(["given"], "none"), (["given"], None)])
        with mock.patch.object(host, "pool", return_value=None), mock.patch.object(fr.modes.codec, "request_key", return_value=b""), \
                mock.patch.object(fr.accounts, "read_account", side_effect=ValueError("no login")):
            self.assertIsNone(fr.default_pools(files, "main", UNITS)("dura", FREE))

    def test_pools_of_given_captures(self):
        self.store((11, POOL[:5], 1), (12, POOL[3:], 1), (12, [*POOL[:4], 6999], 1), (21, POOL[:5], 1))
        self.roster()
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])]))   # a full search on file does not stand in for the pools
        for order, default, a, b, code in ((POOL, POOL[:5], 2, 3, 0), (POOL[:7], POOL[:5], 2, 2, 1), (POOL, POOL, 3, 3, 0)):
            with self.subTest(order=len(order), default=len(default)), \
                    mock.patch.object(fr, "default_pools", return_value=lambda mode, lim: (order, default)):
                got, text = self.run_check("cap")
                self.assertEqual(got, code)
                self.assertIn("\nstored records usable with the account's own heroes: 3; wholly inside the pool a search plays: "
                              f"{b} of 3; inside the default pool alone: {a} of 3\n", text)
                self.assertIn(f"make a team 2; inside the default pool {a - 1}; inside the search pool {b - 1}\n", text)
                self.assertEqual(text.splitlines()[-1], "check: FAILED: 1 usable records are not inside the pool a search plays"
                                 if code else "check: ok")
                self.assertIsNone(re.search(r"\b(70\d\d|6999)\b|secret|" + str(UID), text))

    def test_without_captures_the_pools_are_not_counted(self):
        self.store((11, POOL[:5], 1))
        self.roster()
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("\npools: not counted (give the capture folders)\n", text)
        self.assertNotIn("inside the search pool", text)

    def test_captures_of_another_account(self):
        from tools import accounts
        with mock.patch.object(host, "pool", return_value=None), mock.patch.object(fr.modes.codec, "request_key", return_value=b""), \
                mock.patch.object(fr.accounts, "read_account", side_effect=accounts.registry.AccountError("no login of main")):
            code, text = self.run_check("cap")
        self.assertEqual(code, 2)
        self.assertNotIn("check: ok", text)
        self.assertIn("no login of main", self.err)

    def test_a_ladder_file_is_counted_against_the_search_it_replaced(self):
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])], pool=POOL[:5],
                                                    ladder={"step": "records", "pool": 6, "of": 8, "heroes": 5}))
        self.assertIn("battles 4 against 24 in full\n", self.run_check()[1])   # 1 + 3 against 6 teams once and 3 seeds each

    def test_a_search_with_added_record_heroes_is_not_the_towers_pool(self):
        self.store((11, POOL[:5], 1))
        self.roster()
        for added, want in ((1, "default pool, no full search on file"), (0, "pool of the full search of 2026-01-01")):
            self.put("dura-2026-01-01-t1-f1", floor_doc(11, [row(POOL[:5])], ladder={"step": "search", "record_heroes": added}))
            with self.subTest(added=added), mock.patch.object(fr, "default_pools", return_value=lambda mode, lim: (POOL, POOL)):
                self.assertIn(f"\n  {want}: ", self.run_check()[1])

    def test_shared_row(self):
        a = row(POOL[:5])
        self.put("dura-2026-01-01-t1-f1", floor_doc(11, [a]))
        for other, state, shared, code in (({**a, "damage": 101}, "s", "0 of 1", 1), ({**a, "ms": 6}, "s", "0 of 1", 1),
                                           (row(POOL[:5], ms=None), "s", "1 of 1", 0), ({**a, "damage": 101}, "new", "0 of 0", 0)):
            self.put("dura-2026-01-02-t1-f1", floor_doc(11, [other], state=state))
            with self.subTest(other=other, state=state):
                got, text = self.run_check()
                self.assertEqual(got, code)
                self.assertIn(f"same battle, same result: {shared} rows", text)
                self.assertEqual(text.splitlines()[-1], "check: FAILED: 1 shared rows differ" if code else "check: ok")


class Usage(unittest.TestCase):
    def test_acct_missing(self):
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            fr.main(["check"])
        self.assertEqual(e.exception.code, 2)


class RealConfig(unittest.TestCase):
    @unittest.skipUnless(host.available(), "needs WORK/igame")
    def test_every_floor_has_a_group_and_limits_where_asked(self):
        towers, units = fr.read_towers(set())
        asked = {next(iter(rows.values()))[0] for rows in towers["dura"].values()}
        towers, units = fr.read_towers(asked)
        self.assertEqual(set(towers), {"dura", "legend-trial"})
        self.assertTrue(units)
        for mode, by_tower in towers.items():
            for rows in by_tower.values():
                for group, lim in rows.values():
                    self.assertGreater(group, 0)
                    self.assertEqual(lim is None, mode == "dura" and group not in asked)


if __name__ == "__main__":
    unittest.main()
