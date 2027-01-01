"""tools.confirm (SIM-23): a search on LuaJIT is played again on the stock engine. The fakes of tests.test_lineup_main play both."""
import contextlib
import errno
import io
import json
import os
import pickle
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab import luajit
from gamelab.paths import REPO_ROOT
from gamelab.sim import host
from tools import confirm, history, lineup, nearby, what_if
from tests import inline_pool
from tests.test_lineup_history import Hero
from tests.test_lineup_main import fake_run, norm_doc, run

JIT = {"engine": "luajit x"}
ARGS = ("--pool", "1,2,3,4,5,6,7,8", "--place-when", "always", "--top", "5", "--history", "on")


def hids(msg):
    return sorted(u["unitKey"]["player"]["hid"] for u in msg["input"]["rounds"][0]["self"]["slotUnits"] if "player" in u["unitKey"])


def stock(play, asked=None):
    """`on_stock` in this process: the engine is the fake battle `play`. `asked` gets its tasks."""
    def on_stock(init, tasks, workers):
        (asked if asked is not None else []).extend(tasks)
        with mock.patch.object(host, "run", side_effect=play):
            return inline_pool.on_stock(init, tasks, workers)
    return on_stock


class Search(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.battles = []

    def go(self, *argv, on_stock=None, engine=JIT, battle=fake_run, patches=()):
        def play(lua, msg, ults=None):
            self.battles.append(hids(msg))
            return battle(lua, msg, ults)
        env = {"GAMELAB_HISTORY_DIR": str(self.dir / "history"), "GAMELAB_WORK_DIR": str(self.dir)}
        return run([*ARGS, *argv], env=env, patches=[(host, "run", play), (luajit, "stamp", lambda: dict(engine)),
                                                     (lineup, "captures_digest", lambda *a: "d"),
                                                     (confirm, "on_stock", on_stock or stock(fake_run)), *patches])

    def test_every_battle_behind_a_reported_row_and_a_sample_of_the_others_is_played_again(self):
        def battle(units, artifact, seed):  # what a row says of its battles; [(hero or "pet", square)]
            return frozenset(units), artifact, seed

        def replay(lua, msg, ults=None):
            side = msg["input"]["rounds"][0]["self"]
            seen.append(battle([(u["unitKey"].get("player", {}).get("hid", "pet"), u["slotID"]) for u in side["slotUnits"]],
                               side["fairies"][0]["fairyID"], msg["data"]["seed"]))
            return fake_run(lua, msg, ults)
        asked, seen = [], []
        rc, out, doc = self.go(on_stock=stock(replay, asked))
        self.assertEqual(rc, 0)
        stage, got = doc["stages"]["1"], doc["inputs"]["confirmed"]

        def units(heroes, slots):
            return [*zip(heroes, slots), *(("pet", q) for q in slots[len(heroes):])]
        placed = {tuple(r["order"]): units(r["order"], r["slots"]) for r in stage["placed"]}
        own = stage["start"]["artifact"][0]
        rows = [(units(r["team"], r["slots"]), own) for r in stage["ranking"]] + [(u, own) for u in placed.values()] + [
            (placed[tuple(a["order"])], r["artifact"]) for a in stage["artifacts"] for r in a["ranking"]]
        reported = {battle(u, a, seed) for u, a in rows for seed in doc["inputs"]["seed_list"]}
        self.assertLessEqual(reported, set(seen))
        others = [b for b, play in zip(asked, seen) if play not in reported]
        starts = len(stage["placed"]) * len(doc["inputs"]["seed_list"])  # `pet_search.start`: a score whose squares the row does not name
        self.assertTrue(all(r["pet_search"]["start"] for r in stage["placed"]))
        self.assertEqual(len(others), got["sampled"] + starts)
        self.assertEqual({k: got[k] for k in ("battles", "sampled")}, {"battles": len(asked), "sampled": 20})
        self.assertEqual(got["of"], got["battles"] - 20 + got["sampled_of"])
        teams = [r["team"] for r in stage["ranking"]]
        self.assertTrue([b for (b, _) in others if b[6] and list(b[3]) in teams])  # a rejected placement of a reported team
        self.assertGreaterEqual(sum(not b[6] for b, _ in others), 3)  # teams, few beside the placements
        self.assertIn(f"confirmed on the stock engine: {len(asked)} of {got['of']} battles", out)
        again = []
        self.go(on_stock=stock(fake_run, again))
        self.assertEqual([b for b, _ in again], [b for b, _ in asked])

    def test_a_shown_flip_is_played_again_on_every_seed_and_the_others_are_in_the_sample(self):
        steps = [Hero(tid=1, level=n).SerializeToString() for n in range(10, 50)]

        def flip(ex, play_hero, stage, group, rule, team, slots, seeds, roster, rules, ctx, down=False):
            for new in (None, *steps):
                ex.map(play_hero, [(1, new, (stage, group, rule, team, seed)) for seed in seeds])
            return (0, 0), [{"hero": 1, "change": "x", "new": new, "cost": ""} for new in steps], 0
        asked = []
        patches = [(what_if, "load_rules", lambda lua, t: {}), (what_if, "flip", flip), (what_if, "print_flip", mock.Mock()),
                   (what_if, "account_context", lambda u: mock.Mock(floor=0, knight_ep=0, balances={}))]
        doc = self.go("--flip", "--team", "1,2,3,4,5", "--flip-seeds", "3", "--flip-top", "2", on_stock=stock(fake_run, asked), patches=patches)[2]
        played = Counter(dict(b[7]).get(1) for b, _ in asked)
        self.assertEqual([played[new] for new in (None, *steps[:2])], [3, 3, 3])
        self.assertEqual((doc["inputs"]["confirmed"]["sampled"], sum(played.values())), (20, 29))
        self.assertNotIn("new", doc["flip"]["1"]["candidates"][0])

    def test_the_sample_has_a_few_of_a_kind_that_is_rare(self):
        def battle(n, slots=None, changed=()):
            return 1, 1, 2, (n, n + 1), 7, None, slots, changed
        rare = [*(battle(n) for n in range(4)), *(battle(0, None, ((0, bytes([n])),)) for n in range(4))]
        battles = {b: [None] for b in (*rare, *(battle(n % 9, (n, n + 1)) for n in range(6000)))}
        asked = []

        def on_stock(init, tasks, workers):
            asked.extend(b for b, _ in tasks)
            return [None] * len(tasks)
        with mock.patch.object(confirm, "read", return_value=battles), mock.patch.object(confirm, "on_stock", on_stock):
            got = confirm.check((), None, lambda *row: row, set(), {(n, n + 1) for n in range(9)}, 1)
        self.assertEqual(got, {"battles": 31, "of": 6008, "sampled": 31, "sampled_of": 6008})  # 1 in 200
        self.assertGreaterEqual(sum(b in rare[:4] for b in asked), 3)
        self.assertGreaterEqual(sum(b in rare[4:] for b in asked), 3)

    def test_the_stock_engine_plays_nothing_again_and_its_result_is_the_same(self):
        never = mock.Mock(side_effect=AssertionError("played again"))
        _, out, doc = self.go(engine={}, on_stock=never)
        self.assertNotIn("confirmed", doc["inputs"])
        self.assertNotIn("confirmed", out)
        jit = self.go()[2]
        self.assertEqual(jit["inputs"].pop("engine"), JIT["engine"])
        jit["inputs"].pop("confirmed")
        for d in (jit, doc):  # by the rates that the run before has saved
            d["inputs"]["cost"].pop("estimated_seconds")
        self.assertEqual(norm_doc(jit), norm_doc(doc))

    def test_a_difference_stops_the_run_names_the_battle_and_saves_nothing(self):
        for what, change in (("damage", 1), ("battleSecs", 1), ("result", 1), ("rounds", None)):
            with self.subTest(what=what):
                def other(lua, msg, ults=None):
                    out = fake_run(lua, msg, ults)
                    return {**out, what: [{"battleMs": 7}] if change is None else out[what] + change} if hids(msg) == [4, 5, 6, 7, 8] else out
                shown = io.StringIO()
                with self.assertRaises(SystemExit) as e, contextlib.redirect_stdout(shown):
                    self.go(on_stock=stock(other))
                said = str(e.exception.code)
                self.assertRegex(said, r"stage 1, team \[[4-8, ]+\], seed \d+")
                path = Path(said.rpartition(": ")[2])
                self.assertEqual(path.parent, self.dir / "luajit" / "differences")
                doc = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(sorted(doc["battle"][3]), [4, 5, 6, 7, 8])
                self.assertTrue(doc["input"]["input"]["rounds"] and doc["ults"])
                self.assertEqual(doc["engine"], JIT["engine"])
                self.assertEqual(self.stored(), [0, 0])

    def test_a_reported_row_that_stands_on_no_battle_stops_the_run(self):
        with mock.patch.object(confirm, "read", return_value={}), self.assertRaisesRegex(confirm.Differs, r"team \[1, 2\].*no battle"):
            confirm.check((), None, lambda *row: row, {(1, (1, 2), (3, 4), None, ())}, set(), 1)

    def test_every_kind_of_placement_is_confirmed(self):
        for search in ("all", "swap", "none"):
            with self.subTest(search=search):
                got = self.go(*(("--place", "0") if search == "none" else ("--place-search", search)))[2]["inputs"]["confirmed"]
                self.assertGreater(got["battles"], got["sampled"])

    def test_the_replay_is_no_second_history(self):
        self.go()
        played = len(self.battles)
        with contextlib.closing(nearby.open_ro(self.dir / "history" / "battles.db")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sightings").fetchone(), (played,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM runs").fetchone(), (1,))

    def stored(self):
        """The battles in the store, before and after a sweep."""
        out = []
        for _ in range(2):
            with history.Store(self.dir / "history") as st:
                out.append(st.db.execute("SELECT COUNT(*) FROM battles").fetchone()[0])
            history.sweep(self.dir / "history")
        return out

    def test_a_run_that_ends_before_the_stock_engine_has_answered_stores_nothing(self):
        def interrupted(lua, msg, ults=None):
            if len(self.battles) > 100:
                raise KeyboardInterrupt
            return fake_run(lua, msg, ults)
        for what, error, kw in (("dead or raising worker", SystemExit, {"on_stock": mock.Mock(side_effect=confirm.Unanswered("no answer"))}),
                                ("Ctrl-C in the replay", KeyboardInterrupt, {"on_stock": mock.Mock(side_effect=KeyboardInterrupt)}),
                                ("Ctrl-C in the search", KeyboardInterrupt, {"battle": interrupted})):
            with self.subTest(what=what):
                self.battles.clear()
                with self.assertRaises(error), contextlib.redirect_stdout(io.StringIO()):
                    self.go(**kw)
                self.assertGreater(len(self.battles), 100)
                self.assertEqual(self.stored(), [0, 0])
                self.assertEqual(list(self.dir.glob("history/unconfirmed/*")), [])

    def test_a_full_disk_after_the_replay_costs_the_history_and_not_the_result(self):
        real, moved, err = os.replace, [], io.StringIO()

        def replace(src, dst, **kw):
            if "unconfirmed" in Path(src).parts:
                moved.append(dst)
                if len(moved) == 2:
                    raise OSError(errno.ENOSPC, "No space left on device")
            return real(src, dst, **kw)
        with contextlib.redirect_stderr(err):
            rc, out, doc = self.go(patches=[(os, "replace", replace)])
        self.assertEqual((rc, len(moved)), (0, 2))
        self.assertTrue(doc["stages"]["1"]["ranking"] and doc["inputs"]["confirmed"]["battles"])
        self.assertEqual(err.getvalue().count("warning: battle history"), 1, err.getvalue())
        self.assertIn(f"confirmed, but {len(self.battles)} of its battles could not be stored", out)
        self.assertNotIn("has not confirmed", out)
        self.assertEqual(self.stored(), [0, 0])
        self.assertEqual(list(self.dir.glob("history/unconfirmed/*")), [])
        with contextlib.closing(nearby.open_ro(self.dir / "history" / "battles.db")) as db:  # its history has a gap: not a finished run
            self.assertEqual(db.execute("SELECT finished_at FROM runs").fetchall(), [(None,)])

    @unittest.skipUnless(hasattr(os, "fork"), "needs fork")
    def test_a_killed_run_leaves_nothing_that_a_sweep_stores(self):
        for number in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(number=number):
                pid = os.fork()
                if not pid:
                    try:
                        signal.signal(signal.SIGTERM, signal.SIG_DFL)
                        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
                        self.go(on_stock=lambda *a: os.kill(os.getpid(), number))
                    finally:
                        os._exit(0)
                self.assertEqual(os.WTERMSIG(os.waitpid(pid, 0)[1]), number)
                self.assertTrue(list(self.dir.glob("history/unconfirmed/*/spool/*.jsonl")))  # it had battles
                self.assertEqual(self.stored(), [0, 0])
                self.assertEqual(list(self.dir.glob("history/unconfirmed/*")), [])

    def test_a_battle_that_failed_on_luajit_alone_is_a_difference(self):
        def broken(lua, msg, ults=None):
            if hids(msg) == [4, 5, 6, 7, 8]:
                raise RuntimeError("engine")
            return fake_run(lua, msg, ults)
        with mock.patch.object(confirm, "LEAST", 10 ** 6), self.assertRaises(SystemExit) as e:  # all of them
            self.go(battle=broken)
        self.assertIn("LuaJIT a failed battle; stock result", str(e.exception.code))


class Keep(unittest.TestCase):
    def test_a_flipped_hero_is_played_again_as_it_was(self):
        with tempfile.TemporaryDirectory() as tmp, open(Path(tmp) / "1", "ab", buffering=0) as f:
            own = {1: b"a", 2: b"b"}
            worker = {"own": own, "roster": {**own, 2: b"c"}, "played": f, "out": {"result": 1, "damage": 5, "battleSecs": 3}}
            confirm.keep(worker, (9, 1, 2, [1, 2], 7), (9, (1, 2), 7, 1, 5, 0))
            confirm.keep({**worker, "roster": own, "out": None}, (9, 1, 2, (1, 2), 7, (30, 4), [5, 6]), (9, (1, 2), 7, None, 0, 0))
            got = confirm.read(tmp)
        self.assertEqual(got, {(9, 1, 2, (1, 2), 7, None, None, ((2, b"c"),)): [(1, 5, 0, 1, 5, 3, 0)],
                               (9, 1, 2, (1, 2), 7, (30, 4), (5, 6), ()): [None]})


class Process(unittest.TestCase):
    def test_the_replay_runs_without_the_variable(self):
        with mock.patch.dict(os.environ, {luajit.VARIABLE: "luajit"}):
            self.assertEqual(confirm.on_stock((), [], 1), [])  # it raises for an answer that names LuaJIT

    def test_a_replay_whose_workers_die_ends_with_a_message(self):
        with self.assertRaisesRegex(confirm.Unanswered, "nothing of this search is saved"):
            confirm.on_stock((), [None], 1)  # `_init_worker` fails without arguments

    def test_the_time_limit_follows_from_the_number_of_battles(self):
        self.assertLess(confirm.limit(8, 8), confirm.limit(800, 8))
        self.assertLess(confirm.limit(800, 8), confirm.limit(800, 1))

    @unittest.skipUnless(os.path.isdir("/proc"), "reads /proc")
    def test_a_replay_that_hangs_is_ended_with_its_workers(self):
        with tempfile.TemporaryDirectory() as tmp:
            note = Path(tmp) / "pid"
            code = ("import multiprocessing, pathlib, time\np = multiprocessing.Process(target=time.sleep, args=(600,))\np.start()\n"
                    f"pathlib.Path({str(note)!r}).write_text(str(p.pid))\ntime.sleep(600)")
            with mock.patch.object(confirm, "limit", return_value=5), self.assertRaisesRegex(confirm.Unanswered, "5 s"):
                confirm.on_stock((), [Hang(code)], 1)
            self.assertEqual(self.left([note.read_text()]), [])

    def left(self, pids):
        """Those of the processes `pids` that still run after five seconds."""
        for _ in range(50):
            alive = []
            for pid in pids:
                with contextlib.suppress(FileNotFoundError, ProcessLookupError):
                    if "State:\tZ" not in (Path("/proc") / pid / "status").read_text():
                        alive.append(pid)
            if not alive:
                break
            time.sleep(0.1)
        return alive

    @unittest.skipUnless(os.path.isdir("/proc"), "reads /proc")
    def test_the_workers_end_when_the_main_process_of_the_replay_alone_is_killed(self):
        code = """if 1:
            import os, pathlib, sys, time
            from tools import confirm, lineup
            def again(task):
                (pathlib.Path(sys.argv[1]) / f"pid-{os.getpid()}").touch()
                time.sleep(600)
            lineup._init_worker, confirm.again = lambda: None, again
            confirm.main(sys.argv[1])"""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tasks").write_bytes(pickle.dumps(((), [1] * 12, 3)))
            replay = subprocess.Popen([sys.executable, "-c", code, tmp], stdin=subprocess.PIPE, cwd=REPO_ROOT)
            pids = []
            try:
                for _ in range(300):
                    pids = [p.name[4:] for p in Path(tmp).glob("pid-*")]
                    if len(pids) == 3:
                        break
                    time.sleep(0.1)
                self.assertEqual(len(pids), 3)
                replay.send_signal(signal.SIGKILL)
                replay.wait()  # our end of its stdin stays open: only the main process is gone
                self.assertEqual(self.left(pids), [])
            finally:
                replay.kill()
                replay.wait()
                replay.stdin.close()
                for pid in self.left(pids):
                    os.kill(int(pid), signal.SIGKILL)


class Hang:
    """Runs `code` where it is unpickled."""
    def __init__(self, code):
        self.code = code

    def __reduce__(self):
        return exec, (self.code,)


if __name__ == "__main__":
    unittest.main()
