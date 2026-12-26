"""Tests for tools/own_records.py (OPT-74): the store's own records, the engine's verdict and the rebuild from a login.
All records are made up; `python -m tools.own_records` is the check on the stored ones."""
import contextlib
import io
import sqlite3
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from tools import own_records as OR
from tools import primal, replay_battles


def hero(tid, level):
    return NS(tid=tid, SerializeToString=lambda: b"%d:%d" % (tid, level))


def record(seed=1, ts=1000, uid=5, group=700, level=7, damage=9):
    unit = NS(unitKey=NS(WhichOneof=lambda _: "player"))
    return NS(ts=ts, data=NS(self=NS(players=[NS(uid=uid, heroes=[hero(1, level)])]), mode=36, groupID=group, seed=seed),
              output=NS(result=1, damage=damage, rounds=[NS(Input=NS(self=NS(slotUnits=[unit, unit])))]))


class Store(unittest.TestCase):
    def db(self):
        db = sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE records (record_id, ts, bt_version, blob); CREATE TABLE blobs (sha256, data);"
                         "CREATE TABLE own_records (record_id, module)")
        for k, module, ts in (("a", "megaBoss", 2), ("b", "megaBoss", 1), ("c", "dreamBoss", 3)):
            db.execute("INSERT INTO records VALUES (?, ?, 'v', ?)", (k, ts, k))
            db.execute("INSERT INTO blobs VALUES (?, ?)", (k, k.encode()))
            db.execute("INSERT INTO own_records VALUES (?, ?)", (k, module))
        db.execute("INSERT INTO records VALUES ('x', 9, 'v', 'a')")     # a record of another player
        return db

    def test_only_own_records_oldest_first(self):
        self.assertEqual(OR.stored(self.db()), [("dreamBoss", "v", b"c"), ("megaBoss", "v", b"b"), ("megaBoss", "v", b"a")])
        self.assertEqual(OR.stored(self.db(), "megaBoss"), [("megaBoss", "v", b"b"), ("megaBoss", "v", b"a")])

    def test_a_store_without_the_table_holds_none(self):
        self.assertEqual(OR.stored(sqlite3.connect(":memory:")), [])

    def test_nothing_stored_exits_2(self):
        with mock.patch.object(OR, "open_db", return_value=None), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(OR.main([]), 2)
        self.assertIn("tools.fetch_records run --own", err.getvalue())


class Replay(unittest.TestCase):
    def verdict(self, got, want):
        def run(rec):
            if isinstance(got, Exception):
                raise got
            return got
        with mock.patch.object(replay_battles, "outcome_of_engine", side_effect=lambda x: x), \
                mock.patch.object(replay_battles, "outcome_of_proto", return_value=want):
            return OR.replay(record(), run)

    def test_verdicts(self):
        self.assertEqual(self.verdict((1, 9), (1, 9)), "equal")
        self.assertEqual(self.verdict((1, 9), (1, 8)), "differs")
        self.assertEqual(self.verdict(RuntimeError("made up"), (1, 9)), "host failed")

    def test_the_line_names_no_player(self):
        text = OR.line("megaBoss", record(uid=424242), "equal")
        self.assertEqual(text, "  megaBoss mode 36 group 700 seed 1: 1 round of 2 heroes, result 1, damage 9, engine equal")


class Rebuild(unittest.TestCase):
    """The fake engine gives the record's damage only when hero 1 has the record's level."""

    def run_it(self, logins, records, broken=()):
        def scan(dirs, pool, key):
            if dirs[0] in broken:
                raise OSError("made up")
            return ([(ms, 1, dirs[0], NS(uid=uid, level=lv)) for ms, uid, lv in logins], [(0, 1, "cap", 5, "up", "data")], {})

        def play(state, cfg, data, bt, hp):
            same = state[2][1] == data.self.players[0].heroes[0].SerializeToString()
            return "ok", same, True, False
        lines = []
        with mock.patch("tools.lineup.scan_captures", side_effect=scan), \
                mock.patch.object(primal, "read_config", return_value={"bosses": {7: {"group": 700, "hp_max": 10}}}), \
                mock.patch.object(primal, "account_state",
                                  side_effect=lambda lg, t: (0, {}, {1: b"1:%d" % lg[3].level, 2: b"2"}, {})), \
                mock.patch.object(primal, "play_recorded", side_effect=play):
            got = OR.rebuild(records, ["bad", "good"] if broken else ["good"], None, None, None, out=lines.append)
        return got, lines

    def test_the_login_with_the_battles_levels_is_equal(self):
        got, lines = self.run_it([(900000, 5, 7)], [record()])
        self.assertEqual(got, (1, 1, 1, 1))
        self.assertIn("before, 0 of 1 hero rows differ: damage equal; boss HP input equal", lines[0])
        self.assertNotIn("not rebuilt", lines[-1])

    def test_another_level_is_equal_with_the_records_rows(self):
        got, lines = self.run_it([(1100000, 5, 8)], [record()])
        self.assertEqual(got, (1, 0, 1, 1))
        self.assertIn("after, 1 of 1 hero rows differ: damage differs, equal with the record's hero rows", lines[0])

    def test_the_nearest_login_of_the_own_account_is_taken(self):
        got, _ = self.run_it([(800000, 5, 1), (999000, 6, 1), (900000, 5, 7)], [record()])
        self.assertEqual(got, (1, 1, 1, 1))

    def test_no_login_or_boss_is_not_rebuilt_and_not_equal(self):
        got, lines = self.run_it([(1000000, 6, 7)], [record()])
        self.assertEqual(got, (1, 0, 0, 0))
        self.assertIn("not rebuilt: no login", lines[0])
        self.assertTrue(lines[-1].endswith("; not rebuilt 1"), lines[-1])
        got, lines = self.run_it([(1000000, 5, 7)], [record(group=1)])
        self.assertIn("not rebuilt: no boss", lines[0])

    def test_a_broken_folder_does_not_hide_the_others(self):
        got, lines = self.run_it([(900000, 5, 7)], [record()], broken=("bad",))
        self.assertEqual(got, (1, 1, 1, 1))
        self.assertEqual(lines[0], "  1 of 2 folders left out: a stream that cannot be read")

    def test_back_test_records_exit_codes(self):
        for result, code in (((2, 1, 2, 2), 0), ((2, 1, 1, 2), 1), ((2, 2, 2, 1), 1)):
            with mock.patch.object(OR, "open_db", return_value=object()), \
                    mock.patch.object(OR, "stored", return_value=[("megaBoss", "v", b"")]), \
                    mock.patch.object(OR, "parse", return_value=[]), mock.patch.object(OR, "rebuild", return_value=result), \
                    mock.patch("tools.fetch_records.session_roots", return_value=[]), \
                    mock.patch("tools.mode_smoke.use_hotupdate_pack"), \
                    mock.patch.object(primal, "_engine", return_value=(None,) * 4):
                self.assertEqual(primal.main(["back-test", "cap", "--records"]), code)
        with mock.patch.object(OR, "open_db", return_value=None), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                primal.main(["back-test", "cap", "--records"])
        self.assertEqual(e.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
