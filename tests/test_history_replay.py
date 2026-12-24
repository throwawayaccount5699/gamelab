"""SIM-9 step 2: `tools.history_replay` counts how logged battles replay.

Synthetic, with the fakes of test_lineup_history: the store is built through the real spool and merge, the engine is
a fake whose `run` can raise or return, `lineup._init` is replaced by a fake that sets up the same `_W` entries.
"""
import contextlib
import io
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from tools import history, history_replay, lineup
from tests import test_history_rebuild as rebuild  # the module, so its test classes are not collected here
from tests.test_lineup_history import Base, BtData, FakeLua, Hero


class Replay(Base):
    # the store helpers of test_history_rebuild, without its tests
    run_log, merged, strip_pet_start = rebuild.Rebuild.run_log, rebuild.Rebuild.merged, rebuild.Rebuild.strip_pet_start

    def setUp(self):
        super().setUp()
        self.hist = Path(self._tmp.name) / "hist"
        for patch in (mock.patch.object(lineup, "_init", self.fake_init),
                      mock.patch.object(lineup, "pack_hash", return_value="p")):
            patch.start()
            self.addCleanup(patch.stop)

    def fake_init(self, work, data, team, roster, ults="backstage", log=None, score="win"):
        lineup._W.update(lua=FakeLua(), host=self.host, data=BtData.FromString(data), hero=Hero, team=team,
                         roster=roster, look=None, ults=ults, pets={}, score=score, site="team")
        lineup._close_log()
        if log:
            lineup._open_log(log)

    def store(self, *plays, fail=False, old=False):
        """Log one battle per task into the store; `fail` makes the engine raise while logging."""
        self.set_w()
        if old:
            lineup._W["team"] = rebuild._old(rebuild._old_pets())(lineup._W["team"])
        self.host.fail = fail
        keys, _ = self.merged(lambda: [lineup._play(t) for t in plays])
        self.host.fail = False
        if old:
            self.strip_pet_start()
        return keys

    def run_main(self, *argv, dir=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = history_replay.main(["--dir", str(dir or self.hist), *argv])
        return code, out.getvalue(), err.getvalue()

    def copy_row(self, key, **cols):
        with history.Store(self.hist) as st:
            names = [r[1] for r in st.db.execute("PRAGMA table_info(battles)")]
            row = dict(zip(names, st.db.execute("SELECT * FROM battles WHERE battle_key=?", (key,)).fetchone()))
            row.update(cols)
            st.db.execute(f"INSERT INTO battles ({','.join(names)}) VALUES ({','.join('?' * len(names))})",
                          [row[c] for c in names])
        return row["battle_key"]

    def test_same_error_exit_1(self):
        self.store(self.task(), fail=True)
        self.host.fail = True
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("rebuilt to the stored input hash: 1 of 1", out)
        self.assertIn("error rows that replay to a result: 0 of 1 (wins 0); same error 1, other error 0", out)

    def test_error_row_that_now_returns_a_result_exit_0(self):
        self.store(self.task(), fail=True)
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("error rows that replay to a result: 1 of 1 (wins 1); same error 0, other error 0", out)

    def test_other_error_text(self):
        self.store(self.task(), fail=True)
        with mock.patch.object(self.host, "run", side_effect=ValueError("else")):
            code, out, _ = self.run_main("--verbose")
        self.assertEqual(code, 1)
        self.assertIn("same error 0, other error 1", out)
        self.assertIn("other error: ValueError: else", out)

    def test_no_error_text_without_verbose(self):
        self.store(self.task(), fail=True)
        self.host.fail = True
        _, out, _ = self.run_main()
        self.assertNotIn("engine broke", out)
        self.assertNotRegex(out, r"(?i)uid|hid|hero")  # counts only: the synthetic rows' uid and hero IDs are not printed

    def test_result_rows_same_and_differ(self):
        self.store(self.task(seed=7), self.task(seed=8), self.task(seed=9))
        code, out, _ = self.run_main("--sample", "10")
        self.assertEqual(code, 0)
        self.assertIn("rebuilt to the stored input hash: 3 of 3", out)
        self.assertIn("result rows that replay to the stored outcome: 3 of 3 (differ 0, raise 0)", out)
        with mock.patch.object(self.host, "run", return_value={"result": 1, "damage": 1, "battleSecs": 33}):
            code, out, _ = self.run_main("--sample", "10")
        self.assertEqual(code, 1)
        self.assertIn("0 of 3 (differ 3, raise 0)", out)
        with mock.patch.object(self.host, "run", side_effect=RuntimeError("x")):
            _, out, _ = self.run_main("--sample", "10")
        self.assertIn("0 of 3 (differ 0, raise 3)", out)

    def test_sample_takes_first_n_by_key_and_more_than_the_store_takes_all(self):
        keys = self.store(self.task(seed=7), self.task(seed=8), self.task(seed=9))
        _, out, _ = self.run_main("--sample", "2")
        self.assertIn("2 of 2 (differ 0, raise 0)", out)
        _, out, _ = self.run_main("--sample", "500")
        self.assertIn("3 of 3 (differ 0, raise 0)", out)
        self.assertEqual(len(keys), 3)

    def test_missing_store_is_exit_2_and_creates_nothing(self):
        gone = self.hist / "nope"
        code, _, err = self.run_main(dir=gone)
        self.assertEqual(code, 2)
        self.assertIn("no history store", err)
        self.assertFalse(gone.exists())

    def test_store_without_error_rows(self):
        self.store(self.task())
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("rebuilt to the stored input hash: 0 of 0", out)
        self.assertIn("error rows that replay to a result: 0 of 0 (wins 0); same error 0, other error 0", out)
        self.assertNotIn("result rows that replay", out)

    def test_every_row_on_another_pack_is_exit_1(self):
        self.store(self.task(), fail=True)
        with mock.patch.object(lineup, "pack_hash", return_value="q"):
            code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("other pack 1", out)
        self.assertIn("GAMELAB_WORK_DIR", out)
        self.assertIn("rebuilt to the stored input hash: 0 of 0", out)

    def test_missing_blob_is_not_rebuilt(self):
        (key,) = self.store(self.task(), fail=True)
        self.copy_row(key, battle_key="k2", data_blob="nope")
        self.host.fail = True
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("rebuilt to the stored input hash: 1 of 2", out)
        self.assertIn("not rebuilt 1", out)

    def test_wrong_stored_hash_is_hash_differs_only(self):
        (key,) = self.store(self.task(), fail=True)
        self.copy_row(key, battle_key="k2", input_hash="0" * 64)
        self.host.fail = True
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("hash differs 1", out)
        self.assertIn("rebuilt to the stored input hash: 1 of 2", out)
        self.assertIn("same error 1, other error 0", out)  # the hash-differing row is in no other bucket

    def test_key_prefix_selects_one_row(self):
        k1, k2 = self.store(self.task(seed=7), self.task(seed=8))
        code, out, _ = self.run_main("--key", k1[:16])
        self.assertEqual(code, 0)
        self.assertIn("result rows that replay to the stored outcome: 1 of 1", out)

    def test_key_matching_zero_or_two_rows_is_exit_2(self):
        self.store(self.task(seed=7), self.task(seed=8))
        for prefix in ("zzzz", ""):
            code, _, err = self.run_main("--key", prefix)
            self.assertEqual(code, 2, prefix)
            self.assertIn("matches", err)

    def test_usage_errors(self):
        for argv in (["--sample", "0"], ["--sample", "-3"], ["--sample", "2", "--key", "ab"]):
            with self.assertRaises(SystemExit) as cm:
                self.run_main(*argv)
            self.assertEqual(cm.exception.code, 2, argv)

    def test_old_format_template_row(self):
        self.store(self.task(), old=True)
        code, out, _ = self.run_main("--sample", "5")
        self.assertEqual(code, 0)
        self.assertIn("rebuilt to the stored input hash: 1 of 1", out)
        self.assertIn("1 of 1 (differ 0, raise 0)", out)

    def test_store_is_not_written(self):
        self.store(self.task(), fail=True)
        before = (self.hist / "battles.db").read_bytes()
        self.run_main()
        self.assertEqual((self.hist / "battles.db").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.hist.iterdir()), ["battles.db", "spool"])
        self.assertEqual(list((self.hist / "spool").iterdir()), [])

    def test_store_is_opened_read_only(self):
        self.store(self.task(), fail=True)
        real, seen = sqlite3.connect, []

        def spy(target, *a, **k):
            seen.append((target, k))
            return real(target, *a, **k)
        with mock.patch.object(history_replay.sqlite3, "connect", spy):
            self.run_main()
        self.assertEqual(len(seen), 1)
        target, kw = seen[0]
        self.assertIn("mode=ro", target)
        self.assertTrue(kw.get("uri"))
        con = real(target, **kw)  # the connection the tool opened, reopened the same way: a write is refused
        self.addCleanup(con.close)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("CREATE TABLE x (a)")


class ReplaySeeds(Base):
    """OPT-46 step 3: `history_replay.replay_seeds`. The store helpers of `Replay`, without its tests."""
    run_log, merged, strip_pet_start = rebuild.Rebuild.run_log, rebuild.Rebuild.merged, rebuild.Rebuild.strip_pet_start
    fake_init, store, copy_row = Replay.fake_init, Replay.store, Replay.copy_row

    def setUp(self):
        Base.setUp(self)
        self.hist = Path(self._tmp.name) / "hist"
        for patch in (mock.patch.object(lineup, "_init", self.fake_init),
                      mock.patch.object(lineup, "pack_hash", return_value="p")):
            patch.start()
            self.addCleanup(patch.stop)

    def rows(self, *keys):
        with history.Store(self.hist) as st:
            cur = st.db.execute(f"SELECT {history_replay._COLS} FROM battles")
            names = [c[0] for c in cur.description]
            rows = {r[0]: dict(zip(names, r)) for r in cur}
        return [rows[k] for k in keys]

    def play(self, items):
        con = sqlite3.connect(f"{(self.hist / 'battles.db').as_uri()}?mode=ro", uri=True)
        self.addCleanup(con.close)
        return history_replay.replay_seeds(mock.Mock(db=con), items)

    def test_seeds_replace_the_task_seed(self):
        (k,) = self.store(self.task(seed=7))
        (res,) = self.play([(self.rows(k)[0], [20, 30])])
        row, kind, detail, line, outcomes = res
        self.assertEqual((kind, line["result"]), ("same", 1))
        self.assertEqual(outcomes, [(20, 1, 120), (30, 1, 130)])

    def test_empty_seed_list_and_repeat_seed(self):
        (k,) = self.store(self.task(seed=7))
        self.assertEqual(self.play([(self.rows(k)[0], [])])[0][4], [])
        self.assertEqual(self.play([(self.rows(k)[0], [5, 5, 5])])[0][4], [(5, 1, 105)] * 3)

    def test_anchor_that_is_not_ok_plays_no_seed(self):
        (k,) = self.store(self.task(seed=7))
        (row,) = self.rows(k)
        bad = {"hash differs": dict(row, input_hash="0" * 64),
               "not rebuilt": dict(row, battle_key="gone", data_blob="nope")}
        for kind, r in bad.items():
            res = self.play([(r, [20])])[0]
            self.assertEqual((res[1], res[4]), (kind, []))
        with mock.patch.object(lineup, "_init", side_effect=RuntimeError("x")):
            res = self.play([(row, [20])])[0]
        self.assertEqual((res[1], res[4]), ("not logged", []))
        k2 = self.store(self.task(seed=9), fail=True)[-1]  # an error row that errors again: "same error"
        self.host.fail = True
        res = self.play([(self.rows(k2)[0], [20])])[0]
        self.assertEqual((res[1], res[4]), ("same error", []))
        with mock.patch.object(self.host, "run", side_effect=RuntimeError("x")):
            res = self.play([(row, [20])])[0]  # a result row that now raises
        self.assertEqual((res[1], res[4]), ("raises", []))

    def test_differ_anchor_plays_seeds(self):
        (k,) = self.store(self.task(seed=7))
        with mock.patch.object(self.host, "run", return_value={"result": 0, "damage": 1, "battleSecs": 33}):
            res = self.play([(self.rows(k)[0], [20])])[0]
        self.assertEqual((res[1], res[4]), ("differ", [(20, 0, 1)]))

    def test_host_error_on_a_seed_is_result_none(self):
        (k,) = self.store(self.task(seed=7))
        calls = []

        def run(lua, msg, ults=None):
            calls.append(1)
            if len(calls) > 1:
                raise RuntimeError("boom")
            return {"result": 1, "damage": 107, "battleSecs": 33}
        with mock.patch.object(self.host, "run", run):
            res = self.play([(self.rows(k)[0], [20])])[0]
        self.assertEqual(res[1], "same")
        self.assertEqual(res[4], [(20, None, 0)])  # `_play` catches the host error and returns 0 damage

    def test_raise_on_a_seed_forces_init_before_the_next(self):
        (k,) = self.store(self.task(seed=7))
        inits, real = [], lineup._play

        def play(task):
            if task[4] == 20:
                raise RuntimeError("x")
            return real(task)
        with mock.patch.object(lineup, "_play", play), \
                mock.patch.object(lineup, "_init", lambda *a, **k: (inits.append(1), self.fake_init(*a, **k))[1]):
            res = self.play([(self.rows(k)[0], [20, 30])])[0]
        self.assertEqual(res[4], [(20, None, None), (30, 1, 130)])
        self.assertEqual(len(inits), 2)

    def test_two_items_sharing_a_team_init_once(self):
        k1, k2 = self.store(self.task(seed=7), self.task(seed=8))
        inits = []
        with mock.patch.object(lineup, "_init", lambda *a, **k: (inits.append(1), self.fake_init(*a, **k))[1]):
            res = self.play([(self.rows(k1)[0], [20]), (self.rows(k2)[0], [21])])
        self.assertEqual(len(inits), 1)
        self.assertEqual(sorted(x[4][0][0] for x in res), [20, 21])

    def test_close_log_runs_after_an_exception(self):
        (k,) = self.store(self.task(seed=7))
        with mock.patch.object(lineup, "_close_log") as close, \
                mock.patch.object(history, "rebuild", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.play([(self.rows(k)[0], [20])])
        close.assert_called()

    def test_replay_is_replay_seeds_without_seeds_and_store_is_not_written(self):
        (k,) = self.store(self.task(seed=7))
        before = (self.hist / "battles.db").read_bytes()
        row = self.rows(k)[0]
        con = sqlite3.connect(f"{(self.hist / 'battles.db').as_uri()}?mode=ro", uri=True)
        self.addCleanup(con.close)
        out = history_replay.replay(mock.Mock(db=con), [row])
        self.assertEqual(len(out), 1)
        self.assertEqual(len(out[0]), 4)
        self.assertEqual(out[0][1], "same")
        self.play([(row, [20, 21])])
        self.assertEqual((self.hist / "battles.db").read_bytes(), before)
        self.assertEqual(list((self.hist / "spool").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
