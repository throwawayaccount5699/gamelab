"""Tests of tools.score_pool: made-up scorers, no engine and no game data. The pool's own tests start real processes on
`Toy`; the commands' tests play the workers in this process: the fake scorers are steered by class attributes."""
import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.learn.order import MoveOrder
from tests import test_modes, test_primal
from tools import modes, primal, score_pool, team_split

FREE = [(1, 2, 3, 4), (1, 2, 3, 4)]
START = (((1, 2), (1, 2), 0), ((4, 3), (1, 2), 0))
NONE_HERO, RAISE_HERO, KILL_SEED, ONCE_SEED = 5, 66, 13, 17


class Toy(score_pool.PooledScorer):
    """A scorer of made-up numbers. Hero 5 fails on field 1, hero 66 raises, and seed 13 kills the process it is played
    in unless that is the one the scorer was made in; seed 17 does so only while the file `flag` is missing."""
    PARTS = ("seeds", "home", "flag")

    def __init__(self, seeds, flag=None):
        self.flag = flag
        self.seeds, self.home = tuple(seeds), os.getpid()
        self.inline = []

    def _start_engine(self):
        self.inline = []

    def _battle(self, field, team, seed):
        self.inline.append((field, team, seed))
        if seed == KILL_SEED and os.getpid() != self.home:
            os._exit(3)
        if seed == ONCE_SEED and self.flag and os.getpid() != self.home and not os.path.exists(self.flag):
            open(self.flag, "w").close()
            os._exit(3)
        if RAISE_HERO in team[0]:
            raise ValueError("stacked squares")
        if NONE_HERO in team[0] and field == 1:
            return None
        return field * 100 * sum(team[0]) + sum(a * b for a, b in zip(team[0], team[1])) + team[2] + seed % 7

    def play(self, field, team, seed):
        self.battles += 1
        got = self._outcome(field, team, seed)
        self.failures += got is None
        return got

    def score(self, field, team):
        out = []
        for sd in self.seeds:
            x = self.play(field, team, sd)
            if x is None:
                return None
            out.append(x)
        return tuple(out)


def total(scores):
    return sum(sum(s) for s in scores)


def climb(scorer, ahead, budget=400, bench=(6, 9, 5), stop_after=None, model=False, start=START):
    n = [0]

    def stop():
        n[0] += 1
        return stop_after is not None and n[0] > stop_after
    order = MoveOrder(modes.dream_value) if model else None
    return team_split.improve(start, bench, (50, 51), FREE, {}, lambda f, t: scorer.score(f + 1, t),
                              lambda f, h: True, total, total, budget, len(scorer.seeds), should_stop=stop,
                              order=order.order if order else None, ahead=ahead)


class PoolTests(unittest.TestCase):
    CASES = {"accepted move mid-window": {}, "None score": {"bench": (5, 9)}, "budget ends in the window": {"budget": 23},
             "should_stop": {"stop_after": 17}, "order model": {"model": True}}

    def test_the_climb_is_the_same_at_1_2_and_8_workers(self):
        for workers in (1, 2, 8):
            err = io.StringIO()
            with score_pool.Pool(workers, err) as pool:
                for i, (name, kw) in enumerate(self.CASES.items()):
                    with self.subTest(name, workers=workers):
                        seeds = (100 + 2 * i, 101 + 2 * i)       # their own battles: nothing is left from the last case
                        plain, pooled = Toy(seeds), Toy(seeds)
                        want = climb(plain, None, **kw)
                        ahead = score_pool.attach(pooled, pool)
                        self.assertEqual(ahead is None, workers == 1)
                        self.assertEqual(climb(pooled, ahead, **kw), want)
                        self.assertEqual((pooled.battles, pooled.failures), (plain.battles, plain.failures))
                        if name == "None score":
                            self.assertGreater(want["failed"], 0)
                        elif name == "budget ends in the window":
                            self.assertEqual(want["stop"], "budget")
                        elif name == "should_stop":
                            self.assertEqual(want["stop"], "interrupted")
                        else:
                            self.assertGreater(len(want["accepted"]), 1)
                        if workers > 1:                          # only the start's two teams were never announced
                            self.assertLessEqual({t for _, t, _ in pooled.inline}, set(START))
                played, used = len(pool.done), len(pool.used)
            if workers == 1:
                self.assertEqual((played, err.getvalue()), (0, ""))
            else:
                self.assertGreater(used, 0)
                line = err.getvalue()
                self.assertRegex(line, rf"^score ahead: \d+ battles played by {workers} workers, \d+ of them not used")
                self.assertEqual(line.count("\n"), 1)
                self.assertGreater(int(line.split("workers, ")[1].split()[0]), 0)   # accepted moves leave some

    def test_a_battle_that_raises_in_a_worker_raises_here(self):
        with score_pool.Pool(2, io.StringIO()) as pool:
            toy = Toy((7,))
            ahead = score_pool.attach(toy, pool)
            bad = ((RAISE_HERO, 1), (1, 2), 0)
            ahead([(0, bad), (0, START[0])])
            with self.assertRaisesRegex(ValueError, "stacked squares"):
                toy.score(1, bad)
            self.assertEqual(toy.score(1, START[0]), Toy((7,)).score(1, START[0]))   # the pool goes on
            self.assertEqual(len(toy.inline), 1)

    def test_a_battle_lost_once_is_played_again_and_the_climb_is_the_same(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as td, score_pool.Pool(2, err) as pool:
            flag = os.path.join(td, "died")
            toy = Toy((ONCE_SEED,), flag)
            got = climb(toy, score_pool.attach(toy, pool))
            self.assertTrue(os.path.exists(flag))
            self.assertEqual(got, climb(Toy((ONCE_SEED,)), None))
            self.assertEqual((pool.losses, pool.end(0, self.fail)), ([], 0))
        self.assertIn("its battles are played again", err.getvalue())

    def test_a_battle_that_fails_in_the_engine_is_not_lost(self):
        bad, err = ((NONE_HERO, 1), (1, 2), 0), io.StringIO()
        with mock.patch.object(score_pool, "ProcessPoolExecutor", Dying), score_pool.Pool(2, err) as pool:
            Dying.nth, Dying.times, Dying.key = 1, 1, None               # its worker dies once; its answer is None anywhere
            toy = Toy((7,))
            score_pool.attach(toy, pool)([(0, bad)])
            self.assertIsNone(toy.score(1, bad))
            self.assertEqual((Dying.times, toy.failures, pool.losses, pool.end(0, self.fail)), (0, 1, [], 0))
        self.assertNotIn("lost twice", err.getvalue())

    def test_a_first_battle_that_kills_its_worker_is_not_played_here(self):
        err = io.StringIO()
        with score_pool.Pool(2, err) as pool:
            toy = Toy((KILL_SEED,))
            score_pool.attach(toy, pool)([(0, START[0])])
            self.assertIsNone(toy.score(1, START[0]))
            self.assertEqual((toy.inline, len(pool.losses)), ([], 1))

    def test_a_worker_that_dies_twice_costs_one_battle_and_the_search_goes_on_here(self):
        err = io.StringIO()
        with score_pool.Pool(2, err) as pool:
            toy = Toy((7,))
            ahead = score_pool.attach(toy, pool)
            ahead([(0, START[0])])
            first = toy.score(1, START[0])
            ahead([(1, START[1])], (KILL_SEED,))
            self.assertIsNone(toy.play(2, START[1], KILL_SEED))
            self.assertEqual((toy.failures, toy.inline), (1, []))
            self.assertFalse(pool.on)
            self.assertEqual(pool.lost_doc(), [{"field": 2, "heroes": [4, 3], "squares": [1, 2], "artifact": 0,
                                                "seed": KILL_SEED}])
            said = []
            self.assertEqual((pool.end(0, said.append), pool.end(130, said.append)), (1, 130))
            self.assertIn("twice: 1, counted as failed", said[0])
            self.assertEqual(toy.score(1, START[0]), first)                # a battle that came back is still there
            got = climb(toy, ahead)                                        # announcements are ignored now
            self.assertEqual(got, climb(Toy((7,)), None))
            self.assertTrue(toy.inline)
            self.assertIsNone(toy.play(2, START[1], KILL_SEED))            # asked for again: neither played nor counted twice
            self.assertEqual(len(pool.losses), 1)
        self.assertIn("a battle was lost twice", err.getvalue())

    def test_workers_that_never_start_cost_no_battle(self):
        err = io.StringIO()
        with score_pool.Pool(2, err) as pool:
            toy = Toy((7,))
            ahead = score_pool.attach(toy, pool)
            pool.serve(_no_scorer)
            with contextlib.redirect_stderr(io.StringIO()):
                ahead([(0, START[0])])
                self.assertEqual(toy.score(1, START[0]), Toy((7,)).score(1, START[0]))
        self.assertEqual(toy.failures, 0)
        self.assertIn("the workers did not start", err.getvalue())

    def test_a_new_announcement_replaces_the_battles_not_started(self):
        with mock.patch.object(score_pool, "ProcessPoolExecutor", Held):
            pool = score_pool.Pool(2, io.StringIO())
            pool.serve(None)
            pool.ahead(["a", "b", "c", "d", "c"])
            self.assertEqual((sorted(pool.running.values()), list(pool.todo)), (["a", "b"], ["c", "d"]))
            pool.ahead(["d", "b", "e"])
            self.assertEqual((sorted(pool.running.values()), list(pool.todo)), (["a", "b"], ["d", "e"]))
            self.assertIs(pool.take("c"), score_pool.MISS)                 # no longer announced: the climb plays it
            for f in pool.running:
                f.set_result((True, 1))
            self.assertEqual(pool.take("b"), 1)
            self.assertEqual((list(pool.running.values()), list(pool.todo)), (["d", "e"], []))   # free workers go on


def _no_scorer():
    raise RuntimeError("no engine")


class Held:
    """An executor whose battles never end by themselves."""
    def __init__(self, *a):
        pass

    def submit(self, fn, key):
        return Future()


class InProcess:
    """`ProcessPoolExecutor` stand-in: one worker's scorer, built from copies of the arguments, in this process."""
    def __init__(self, workers, context, start, build):
        make, args = build
        self.scorer = make(*copy.deepcopy(args))

    def submit(self, fn, key):
        f = Future()
        f.set_result((True, self.scorer.run_key(key)))
        return f

    def shutdown(self, **kw):
        pass


class Dying(InProcess):
    """Its `nth` battle ends its process `times` times."""
    nth = times = 0
    key = None

    def submit(self, fn, *args):
        if fn is not score_pool._run:
            f = Future()
            f.set_result(fn(*args))
            return f
        cls = Dying
        cls.nth -= 1
        if cls.nth == 0:
            cls.key = args[0]
        if args[0] == cls.key and cls.times > 0:
            cls.times -= 1
            f = Future()
            f.set_exception(BrokenProcessPool("died"))
            return f
        return super().submit(fn, *args)


def served(fake, real):
    """`fake` (a scorer of the commands' tests) behind the pool side of the `real` scorer class."""
    with_secs = real is primal.LordScorer            # now: the commands' tests replace the name

    class Served(score_pool.PooledScorer, fake):
        PARTS = ("templates", "roster", "owned", "group", "seeds")
        key, run_key, play = real.key, real.run_key, real.play

        def _start_engine(self):
            pass

        def _battle(self, field, team, seed):
            one = object.__new__(fake)
            one.__dict__.update(self.__dict__, battles=0, failures=0, played=[])
            got = fake.play(one, field, team, seed)
            return (got, one.last_secs) if with_secs and got is not None else got
    return Served


class Commands(unittest.TestCase):
    """The three commands write the same file and print the same lines with 1 and with 4 workers."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = str(Path(self.td.name) / "r.json")

    def both(self, go, module, name, fake, real, take=None):
        """(document, stdout) of `go(workers, patches)`, equal with 1 and 4 workers; the pool must have been used."""
        docs, takes = [], []
        orig = score_pool.Pool.take

        def counted(pool, key):
            if take is not None and len(takes) >= take:
                raise KeyboardInterrupt
            got = orig(pool, key)
            takes.append(got is not score_pool.MISS)
            return got
        for workers in ("1", "4"):
            patches = [mock.patch.object(module, name, served(fake, real)),
                       mock.patch.object(score_pool, "ProcessPoolExecutor", InProcess),
                       mock.patch.object(score_pool.Pool, "take", counted)]
            code, out, err = go(workers, patches)
            docs.append((code, out, Path(self.out).read_text(encoding="utf-8")))
            self.assertEqual("score ahead: " in err, workers == "4", err)
        self.assertTrue(takes and all(takes), f"{takes.count(False)} of {len(takes)} battles not played ahead")
        if take is None:
            self.assertEqual(docs[0], docs[1])
        return docs[1][0], json.loads(docs[1][2]), docs

    def test_dream_realm(self):
        def go(w, patches):
            return test_modes.run_climb(["--search", "climb", "--seeds", "2", "--budget", "40", "--validate", "3",
                                         "--out", self.out, "--workers", w], extra_patches=patches,
                                        shares={1003: [test_modes.share_entry([9, 8])]})   # two start candidates
        code, doc, _ = self.both(go, modes, "DreamScorer", test_modes.FakeDreamScorer, modes.HuntScorer)
        self.assertEqual(code, 0)
        self.assertTrue(doc["accepted"])
        self.assertEqual(doc["validation"]["verdict"], "better")

    def hunt(self, w, patches):
        return test_modes.run_hunt(["--date", "2026-12-18", "--seeds", "2", "--budget", "60", "--validate", "2",
                                    "--out", self.out, "--workers", w], extra_patches=patches)

    def test_dream_hunt(self):
        code, doc, _ = self.both(self.hunt, modes, "HuntScorer", test_modes.FakeSearchScorer, modes.HuntScorer)
        self.assertEqual((code, doc["lost_battles"]), (0, []))
        self.assertTrue(doc["accepted"])
        self.assertEqual(doc["validation"]["battles"], 2 * (3 + sum(
            a != b for a, b in zip(doc["teams"], doc["start"]["teams"]))))

    def test_primal_with_its_pet_pass(self):
        case = test_primal.ClimbCommand("pet_start")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.out = self.out
        case.pet_start()
        fake = test_primal.FakeLordScorer
        fake.sweet, fake.pet_sweet, fake.none_pets = {2: 10}, {(8, 7): 30}, ((3, 4),)
        base = case.patches

        def go(w, patches):
            case.patches = base + patches
            return case.go("--budget", "600", "--seeds", "2", "--validate", "2", "--moves", "squares",
                           "--order", "model", "--workers", w)
        code, doc, _ = self.both(go, primal, "LordScorer", fake, primal.LordScorer)
        self.assertEqual(code, 0)
        self.assertGreater(doc["pet_battles"], 0)
        self.assertTrue(any(a["move"].startswith("pet squares") for a in doc["accepted"]), doc["accepted"])
        self.assertGreater(doc["host_failures"], 0)

    def dying(self, times, go, module, name, fake, real):
        """(exit code, document, stdout) with 4 workers of which one dies in the tenth battle, `times` times."""
        Dying.nth, Dying.times, Dying.key = 10, times, None
        code, out, err = go("4", [mock.patch.object(module, name, served(fake, real)),
                                  mock.patch.object(score_pool, "ProcessPoolExecutor", Dying)])
        self.assertEqual(Dying.times, 0, "nothing died")
        return code, json.loads(Path(self.out).read_text(encoding="utf-8")), out

    def test_a_lost_battle_is_in_the_file_the_summary_and_the_exit_code(self):
        def realm(w, patches):
            return test_modes.run_climb(["--search", "climb", "--seeds", "2", "--budget", "40", "--out", self.out,
                                         "--workers", w], extra_patches=patches)
        case = test_primal.ClimbCommand("pet_start")
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.out, base = self.out, case.patches

        def lord(w, patches):
            case.patches = base + patches
            return case.go("--budget", "60", "--seeds", "2", "--workers", w)
        for go, *what in ((realm, modes, "DreamScorer", test_modes.FakeDreamScorer, modes.HuntScorer),
                          (self.hunt, modes, "HuntScorer", test_modes.FakeSearchScorer, modes.HuntScorer),
                          (lord, primal, "LordScorer", test_primal.FakeLordScorer, primal.LordScorer)):
            with self.subTest(what[1]):
                code, doc, out = self.dying(1, go, *what)
                self.assertEqual((code, doc["lost_battles"]), (0, []))
                want = go("1", [])
                self.assertEqual((code, out, doc), (want[0], want[1], json.loads(Path(self.out).read_text(encoding="utf-8"))))
                code, doc, out = self.dying(2, go, *what)
                self.assertEqual((code, len(doc["lost_battles"])), (1, 1))
                self.assertIn("battles lost with their worker, twice: 1", out)

    def test_ctrl_c_writes_the_best_so_far_as_without_workers(self):
        code, doc, _ = self.both(self.hunt, modes, "HuntScorer", test_modes.FakeSearchScorer, modes.HuntScorer, take=17)
        self.assertEqual((code, doc["stop"], doc["validation"]), (130, "interrupted", None))
        with mock.patch.object(test_modes.FakeSearchScorer, "play", _interrupting(17)):
            code, _, _ = self.hunt("1", [])
        self.assertEqual((code, json.loads(Path(self.out).read_text(encoding="utf-8"))), (130, doc))


def _interrupting(after):
    real, n = test_modes.FakeSearchScorer.play, [0]

    def play(self, field, team, seed):
        if n[0] >= after:
            raise KeyboardInterrupt
        n[0] += 1
        return real(self, field, team, seed)
    return play


class Arguments(unittest.TestCase):
    CLIMBS = ((modes, ["dream-realm", "cap", "--search", "climb"]), (modes, ["dream-hunt", "cap"]),
              (primal, ["climb", "cap"]))

    def usage(self, module, argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as c:
            module.main(argv)
        self.assertEqual(c.exception.code, 2)
        return err.getvalue()

    def test_workers_must_be_1_or_more(self):
        for module, argv in self.CLIMBS:
            for n in ("0", "-1"):
                self.assertIn("--workers must be 1 or more", self.usage(module, [*argv, "--workers", n]))
            with mock.patch.dict(os.environ, GAMELAB_WORKERS="none"):
                self.assertIn("GAMELAB_WORKERS='none'", self.usage(module, argv))

    def test_the_other_search_takes_no_workers(self):
        self.assertIn("--workers goes with --search climb",
                      self.usage(modes, ["dream-realm", "cap", "--workers", "2"]))

    def test_the_default_is_the_machines(self):
        ap = mock.Mock()
        for platform, env, want in (("linux", {}, 6), ("win32", {}, 6), ("darwin", {}, 1),
                                    ("darwin", {"GAMELAB_WORKERS": "6"}, 6)):
            with self.subTest(platform, env=env), mock.patch.object(score_pool.sys, "platform", platform), \
                    mock.patch.object(score_pool.run_cost, "default_workers", return_value=6), \
                    mock.patch.dict(os.environ, env):
                if not env:
                    os.environ.pop("GAMELAB_WORKERS", None)
                self.assertEqual((score_pool.workers_of(ap, None), score_pool.workers_of(ap, 3)), (want, 3))


class CheckTests(unittest.TestCase):
    def go(self, change=lambda name, workers, doc: doc, code=0, climb=None, library=None):
        """`check` with made-up climbs: (exit code, printed lines, command lines run)."""
        lines, runs = [], []

        def run(argv, **kw):
            runs.append(argv)
            out, workers = Path(argv[argv.index("--out") + 1]), int(argv[argv.index("--workers") + 1])
            doc = change(out.name.split("-w")[0], workers, "same")
            if doc is not None:
                out.write_text(doc, encoding="utf-8")
            if library:
                out.with_suffix(".teams.jsonl").write_text(library(out.name.split("-w")[0], workers), encoding="utf-8")
            return SimpleNamespace(returncode=code, stdout=f"best 7; result: {out}\n", stderr="")
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "captures" / "streams" / "one").mkdir(parents=True)
            with mock.patch("gamelab.paths.work_dir", side_effect=lambda sub: Path(t) / sub):
                got = score_pool.check(SimpleNamespace(acct="acct1", date="2026-12-18", budget=30, workers=4, climb=climb,
                                                       out=str(Path(t) / "o")), run, lines.append)
        return got, lines, runs

    def test_equal(self):
        got, lines, runs = self.go()
        self.assertEqual((got, lines[-1]), (0, "climbs equal at 1 and 4 workers: 4 of 4"))
        self.assertRegex(lines[0], r"^dream-realm: \d+ s with 1 worker, \d+ s with 4$")
        self.assertEqual((len(lines), len(runs)), (5, 8))
        got, lines, runs = self.go(climb=["dream-hunt"])
        self.assertEqual((got, lines[-1], len(runs)), (0, "climbs equal at 1 and 4 workers: 1 of 1", 2))

    def test_the_charm_study_is_one_of_them(self):
        got, _, runs = self.go(climb=["charms"])
        self.assertEqual((got, len(runs)), (0, 2))
        at = runs[0].index("--search")
        self.assertEqual(runs[0][at:at + 6], ["--search", "charms", "--seeds", "1", "--fresh", "1"])
        self.assertNotIn("--budget", runs[0])

    def test_a_file_that_differs_a_climb_that_fails_and_one_without_a_file(self):
        got, lines, _ = self.go(lambda name, w, doc: doc + str(w) if name == "primal" else doc)
        self.assertEqual((got, lines[-1]), (1, "climbs equal at 1 and 4 workers: 3 of 4"))
        self.assertIn("primal: differs in result file", lines[-3])
        got, lines, _ = self.go(library=lambda name, w: str(w) if name == "dream-hunt" else "same")
        self.assertEqual((got, lines[-1]), (1, "climbs equal at 1 and 4 workers: 3 of 4"))
        self.assertIn("dream-hunt: differs in team library", "\n".join(lines))
        for kw in ({"code": 1}, {"change": lambda name, w, doc: None}):
            got, lines, _ = self.go(**kw)
            self.assertEqual((got, lines[-1]), (1, "climbs equal at 1 and 4 workers: 0 of 4"))


if __name__ == "__main__":
    unittest.main()
