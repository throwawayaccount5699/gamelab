"""OPT-28 step 4: workers, progress lines, sleep detection, keep-awake, the plan, the engine-stdout switch.

Synthetic: clocks, environment, sysconf, getloadavg and the caffeinate spawn are injected. The `--plan` case runs
`tools.lineup.main` on the work folder's real captures (skipped when they are missing): it must play nothing.
"""
import contextlib
import io
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gamelab import paths
from tests import real_captures
from tools import history, lineup, run_cost

REPO = Path(__file__).resolve().parents[1]


class Clock:
    def __init__(self):
        self.m, self.w = 1000.0, 1.7e9

    def mono(self):
        return self.m

    def wall(self):
        return self.w

    def step(self, mono, wall=None):
        self.m += mono
        self.w += mono if wall is None else wall


def progress(clock, interval=15, stream=None):
    return run_cost.Progress(interval, stream or io.StringIO(), clock.mono, clock.wall)


class WorkersTest(unittest.TestCase):
    def test_env_wins_and_may_exceed_cores(self):
        self.assertEqual(run_cost.default_workers({"GAMELAB_WORKERS": "64"}, cpus=8), 64)

    def test_bad_env(self):
        for bad in ("abc", "0", "-3", ""):
            with self.assertRaises(run_cost.WorkersError):
                run_cost.default_workers({"GAMELAB_WORKERS": bad})

    def test_memory_caps_cores(self):
        gib = 2 ** 30
        sc = {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": 4 * gib // 4096}.__getitem__
        # half of 4 GiB / 256 MiB = 8
        self.assertEqual(run_cost.default_workers({}, cpus=16, sysconf=sc), 8)
        self.assertEqual(run_cost.default_workers({}, cpus=4, sysconf=sc), 4)

    def test_no_sysconf_no_cap(self):
        self.assertEqual(run_cost.default_workers({}, cpus=12, sysconf=None), 12)

        def boom(name):
            raise ValueError(name)
        self.assertEqual(run_cost.default_workers({}, cpus=12, sysconf=boom), 12)
        self.assertIn("no memory cap", run_cost.workers_why({}, cpus=12, sysconf=None)[1])

    def test_load_warning(self):
        self.assertIn("busy", run_cost.load_warning(8, lambda: (5.0, 1, 1)))
        self.assertIsNone(run_cost.load_warning(8, lambda: (3.9, 1, 1)))
        self.assertIsNone(run_cost.load_warning(8, None))

        def boom():
            raise OSError
        self.assertIsNone(run_cost.load_warning(8, boom))


class SleepTest(unittest.TestCase):
    def phase(self, c):
        p = progress(c, interval=0)
        p.phase("team", 100)
        return p

    def test_one_gap(self):
        c = Clock()
        p = self.phase(c)
        c.step(1, 600)
        p.tick()
        self.assertEqual((p.gaps, p.asleep), (1, 599))

    def test_two_gaps_sum(self):
        c = Clock()
        p = self.phase(c)
        c.step(1, 301)
        p.tick()
        c.step(2, 102)
        p.tick()
        self.assertEqual((p.gaps, p.asleep), (2, 300 + 100))

    def test_small_difference_is_not_a_gap(self):
        c = Clock()
        p = self.phase(c)
        c.step(1, 4)  # 3 s beyond monotonic
        p.tick()
        self.assertEqual((p.gaps, p.asleep), (0, 0))

    def test_wall_backwards_counts_nothing(self):
        c = Clock()
        p = self.phase(c)
        c.step(10, -50)
        p.tick()
        c.step(1)
        p.tick()
        self.assertEqual((p.gaps, p.asleep), (0, 0))

    def test_line_says_it_and_rates_exclude_it(self):
        c, out = Clock(), io.StringIO()
        p = run_cost.Progress(15, out, c.mono, c.wall)
        p.phase("team", 100)
        c.step(10)
        p.tick(10)
        c.step(10, 610)  # slept 600 s
        p.tick(10)
        line = out.getvalue().splitlines()[-1]
        self.assertIn("the machine slept 10:00; times and rates exclude it", line)
        self.assertIn("20 of 100", line)
        self.assertIn("1.0 battles/s", line)  # 20 battles in 20 awake seconds
        c.step(20)
        p.tick()
        self.assertNotIn("slept", out.getvalue().splitlines()[-1])

    def test_cost_record_and_no_save_after_sleep(self):
        c = Clock()
        p = self.phase(c)
        p.tick(50)
        c.step(1, 600)
        p.tick(50)
        cost = p.cost()
        self.assertEqual((cost["sleep_gaps"], cost["asleep_seconds"]), (1, 599))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.json"
            with mock.patch.object(run_cost, "ensure_outside_repo", lambda x: Path(x)):
                self.assertEqual(run_cost.maybe_save(cost, 4, path, "h", True), "the machine slept")
            self.assertFalse(path.exists())


class ProgressTest(unittest.TestCase):
    def test_every_interval_and_off(self):
        c, out = Clock(), io.StringIO()
        p = run_cost.Progress(15, out, c.mono, c.wall)
        p.phase("team", 1000, later=500)
        for _ in range(40):
            c.step(1)
            p.tick(5)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 2)  # at 15 s and 30 s
        self.assertTrue(lines[0].startswith("progress: team 75 of 1,000, 5.0 battles/s, "))
        self.assertIn("left in the phase", lines[0])
        self.assertIn("in the run", lines[0])
        off, out2 = Clock(), io.StringIO()
        q = run_cost.Progress(0, out2, off.mono, off.wall)
        q.phase("team", 10)
        off.step(100)
        q.tick()
        self.assertEqual(out2.getvalue(), "")

    def test_plain_lines_when_not_a_terminal(self):
        c, out = Clock(), io.StringIO()
        p = run_cost.Progress(1, out, c.mono, c.wall)
        p.phase("screen", 10)
        c.step(2)
        p.tick()
        self.assertNotIn("\r", out.getvalue())
        self.assertTrue(out.getvalue().endswith("\n"))

    def test_interval_from_env(self):
        self.assertEqual(run_cost.Progress(env={"GAMELAB_PROGRESS_SECS": "0"}).interval, 0)
        self.assertEqual(run_cost.Progress(env={}).interval, 15)

    def test_phases_and_rates(self):
        c = Clock()
        p = progress(c, 0)
        p.phase("team", 10, tasks=10)
        c.step(20)
        p.tick(10)
        p.phase("search", 100, tasks=4)
        c.step(8)
        p.tick(4)
        cost = p.cost()
        self.assertEqual(cost["sites"]["team"]["battles"], 10)
        r = run_cost.measured_rates(cost, 8)
        self.assertAlmostEqual(r["team"], 20 * 8 / 10)  # 20 s x min(8, 10) workers / 10 battles
        self.assertAlmostEqual(r["search"], 8 * 4 / 4)
        line = run_cost.cost_line(cost, {"total": (60, 120)})
        self.assertIn("team 10 battles 20s", line)
        self.assertIn("estimated 1m 00s to 2m 00s; asleep 0:00 in 0 gaps", line)

    def test_interrupted_run_saves_no_rates(self):
        c = Clock()
        p = progress(c, 0)
        p.phase("team", 10)
        c.step(5)
        p.tick(10)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.json"
            self.assertEqual(run_cost.maybe_save(p.cost(), 4, path, "h", False), "the run did not finish")
            self.assertFalse(path.exists())
            with mock.patch.object(run_cost, "ensure_outside_repo", lambda x: Path(x)):
                self.assertIsNone(run_cost.maybe_save(p.cost(), 4, path, "h", True))
            self.assertTrue(path.exists())

    def test_failed_write_is_a_reason_not_a_crash(self):
        c = Clock()
        p = progress(c, 0)
        p.phase("team", 10)
        c.step(5)
        p.tick(10)
        why = run_cost.maybe_save(p.cost(), 4, "/nonexistent-root/in/repo", "h", True)
        self.assertTrue(why.startswith("could not write"))


class FakePopen:
    made = []

    def __init__(self, cmd, **kw):
        self.cmd, self.alive = cmd, True
        FakePopen.made.append(self)

    def terminate(self):
        self.alive = False

    def wait(self, timeout=None):
        pass


class KeepAwakeTest(unittest.TestCase):
    def setUp(self):
        FakePopen.made = []
        self.exists = tempfile.NamedTemporaryFile()
        self.addCleanup(self.exists.close)

    def hold(self, env=None, **kw):
        return run_cost.keep_awake(env or {}, "darwin", kw.get("caffeinate", self.exists.name), kw.get("popen", FakePopen))

    def test_spawn_and_release(self):
        with self.hold() as line:
            self.assertIn("idle sleep is held off", line)
            self.assertIn("closing the lid still sleeps", line)
            self.assertEqual(FakePopen.made[0].cmd, [self.exists.name, "-i", "-w", str(os.getpid())])
            self.assertTrue(FakePopen.made[0].alive)
        self.assertFalse(FakePopen.made[0].alive)

    def test_released_after_exception(self):
        with self.assertRaises(RuntimeError):
            with self.hold():
                raise RuntimeError
        self.assertFalse(FakePopen.made[0].alive)
        with self.hold():  # the guard is free again
            self.assertEqual(len(FakePopen.made), 2)

    def test_nested_starts_no_second(self):
        with self.hold():
            with self.hold() as line:
                self.assertIn("outer run", line)
            self.assertTrue(FakePopen.made[0].alive)
        self.assertEqual(len(FakePopen.made), 1)

    def test_no_caffeinate(self):
        with self.hold(caffeinate="/nonexistent/caffeinate") as line:
            self.assertIn("not held off", line)
            self.assertIn("no /usr/bin/caffeinate", line)
        self.assertEqual(FakePopen.made, [])

    def test_switched_off(self):
        with self.hold({"GAMELAB_KEEP_AWAKE": "0"}) as line:
            self.assertIn("GAMELAB_KEEP_AWAKE=0", line)
        self.assertEqual(FakePopen.made, [])

    def test_failed_spawn_is_ignored(self):
        def boom(*a, **k):
            raise OSError("no")
        with self.hold(popen=boom) as line:
            self.assertIn("not held off", line)
        self.assertIsNone(run_cost.keep_awake_off({}, "darwin", self.exists.name))

    def test_plan_line_starts_nothing(self):
        self.assertIn("held off", run_cost.sleep_line_for_plan({}, "darwin", self.exists.name))
        self.assertIn("not macOS", run_cost.sleep_line_for_plan({}, "linux", self.exists.name))

    def test_a_hold_that_does_not_end_on_terminate_is_killed(self):
        """ENV-5 step 6: `terminate`, one second, then `kill`. A child that ends on `terminate` is never killed, and
        an error from either call (the child is already gone) is swallowed."""
        class Child:
            def __init__(self, waits=(), terminate=None, kill=None):
                self.waits, self.errors, self.calls = list(waits), {"terminate": terminate, "kill": kill}, []

            def __call__(self, cmd, **kw):
                return self

            def _do(self, name):
                self.calls.append(name)
                if self.errors[name]:
                    raise self.errors[name]

            def terminate(self):
                self._do("terminate")

            def kill(self):
                self._do("kill")

            def wait(self, timeout=None):
                self.calls.append(("wait", timeout))
                if self.waits and self.waits.pop(0):
                    raise subprocess.TimeoutExpired("caffeinate", timeout)

        gone = ProcessLookupError("no such process")
        cases = {
            "ignores SIGTERM": (Child(waits=[True]), ["terminate", ("wait", 1), "kill", ("wait", 5)]),
            "ends on terminate": (Child(), ["terminate", ("wait", 1)]),
            "terminate raises": (Child(terminate=gone), ["terminate"]),
            "kill raises": (Child(waits=[True], kill=gone), ["terminate", ("wait", 1), "kill"]),
        }
        for name, (child, calls) in cases.items():
            with self.subTest(name):
                with self.hold(popen=child) as line:
                    self.assertIn("held off", line)
                    self.assertTrue(run_cost._HELD)
                    self.assertEqual(child.calls, [])
                self.assertEqual(child.calls, calls)
                self.assertFalse(run_cost._HELD)

    @unittest.skipUnless(sys.platform == "darwin" and os.path.exists("/usr/bin/caffeinate"), "needs macOS caffeinate")
    def test_the_real_hold_ends_when_it_ignores_sigterm(self):
        """ENV-5 step 6, the real thing: a `caffeinate` that inherited an ignored SIGTERM (a parent that ignores it
        hands that on through `exec`) survived `terminate` for the whole 5 s wait and was left running."""
        made = []

        def popen(cmd, **kw):
            # The shell sets the ignore, not a `preexec_fn` (unsafe with threads). It writes to the pipe once SIGTERM
            # is ignored, so `terminate` cannot come before that.
            ready, tell = os.pipe()
            try:
                script = f"trap '' TERM; echo >&{tell}; exec \"$@\""
                made.append(subprocess.Popen(["/bin/sh", "-c", script, "sh", *cmd], pass_fds=(tell,), **kw))
                self.assertTrue(select.select([ready], [], [], 10)[0], "the shell did not start")
            finally:
                os.close(ready)
                os.close(tell)
            return made[-1]

        def reap():  # only the child this test started, when the block did not end it
            for proc in made:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
        self.addCleanup(reap)
        with run_cost.keep_awake({}, sys.platform, popen=popen) as line:
            self.assertIn("held off", line)
            self.assertIsNone(made[0].poll())
            start = time.monotonic()
        took = time.monotonic() - start
        self.assertLess(took, 4)
        self.assertIsNotNone(made[0].poll())


class PlanTest(unittest.TestCase):
    TPL = {"subs": {}, "hero_slots": [1, 2, 3, 4, 5]}

    def args(self, **kw):
        a = dict(effort="standard", place_when="needed", place_search="squares", place=3, place_top=10,
                 place_moves=100, workers=8, seeds=3, phase1_seeds=1, top=20, flip=False, pet_search="squares", pet_top=2)
        a.update(kw)
        return mock.Mock(**a)

    def plan(self, args, stages=(1,), free=None, TPL=None, **kw):
        free = free if free is not None else {s: list(range(1, 12)) for s in stages}
        teams = [tuple(range(i, i + 5)) for i in range(462)]
        with tempfile.TemporaryDirectory() as d:
            return lineup.make_plan(args, TPL or self.TPL, teams, list(stages), free, 5, 12, "test", "sleep: x",
                                    Path(d) / "none.json", **kw)

    def test_reference_rates_and_lines(self):
        pl = self.plan(self.args())
        text = "\n".join(pl["lines"])
        self.assertEqual(pl["rates_source"], "reference")
        self.assertIn("rates: reference", text)
        self.assertIn("team: 502 battles", text)
        self.assertIn("workers: 8 (test)", text)
        self.assertIn("if quick:", text)
        self.assertIn("if thorough:", text)
        self.assertNotIn("if standard:", text)
        self.assertEqual(pl["lines"][-1], "sleep: x")

    def test_pet_start_sets_the_pet_sites_and_the_line(self):  # OPT-27 step 4
        tpl = {**self.TPL, "pet_start": (9, 7)}
        free_all = {1: list(range(1, 14))}  # 13 squares, 5-unit teams: perm(8, 2) - 1 = 55
        pl = self.plan(self.args(place_when="always"), TPL=tpl, free_all=free_all)
        c = pl["counts"]
        self.assertEqual(c["pet-screen"]["at_most"], 165)  # 3 placed teams x 55
        self.assertEqual(c["pet-search"]["at_most"], 2700)
        self.assertIn("pet squares: pet-search squares, pet-top 2 (not set by --effort)", pl["lines"])
        text = "\n".join(pl["lines"])
        self.assertIn("pet-search: at most 2,700 battles", text)
        self.assertIn("if quick:", text)

    def test_pet_start_none_has_no_pet_sites(self):
        free_all = {1: list(range(1, 14))}
        for tpl in ({**self.TPL, "pet_start": None}, self.TPL):
            pl = self.plan(self.args(), TPL=tpl, free_all=free_all)
            self.assertFalse({"pet-screen", "pet-search"} & set(pl["counts"]))
        pl = self.plan(self.args(), TPL={**self.TPL, "pet_start": (9, 7)})  # free_all not read
        self.assertNotIn("pet-search", pl["counts"])

    def test_pet_squares_line_only_when_some_stage_has_pets(self):  # OPT-27 review
        line = "pet squares: pet-search squares, pet-top 2 (not set by --effort)"
        free_all = {1: list(range(1, 14))}
        for tpl, pets, shown in (({**self.TPL, "pet_start": (9, 7)}, True, True),
                                 ({**self.TPL, "pet_start": (9, 7)}, False, False),  # no stage's rule uses camp pets
                                 ({**self.TPL, "pet_start": None}, True, False),  # the template has no camp pet
                                 (self.TPL, True, False)):
            pl = self.plan(self.args(), TPL=tpl, free_all=free_all, pets=pets)
            self.assertEqual(line in pl["lines"], shown, (tpl, pets))
            self.assertFalse(any(l.startswith("pet squares") for l in pl["lines"]) and not shown)

    def test_plan_shape_pet_screen(self):
        shape = lineup.plan_shape({**self.TPL, "pet_start": (9, 7)}, [tuple(range(5))] * 4, [1, 2],
                                  {1: list(range(11)), 2: list(range(11))}, 20, 3, 12,
                                  {1: list(range(13)), 2: list(range(12))})
        self.assertEqual(shape["pet_screen"], [55] * 3 + [41] * 3)  # perm(8,2) - 1, perm(7,2) - 1

    def test_plan_shape_screen_open(self):  # OPT-29 step 4
        tpl = {**self.TPL, "pet_start": (9, 7)}
        free, free_all = {1: list(range(11)), 2: list(range(11))}, {1: list(range(13)), 2: list(range(12))}
        shape = lineup.plan_shape(tpl, [tuple(range(5))] * 4, [1, 2], free, 20, 3, 12, free_all)
        self.assertEqual(shape["screen"], [462] * 6)
        self.assertEqual(shape["screen_open"], [1287] * 3 + [792] * 3)  # two stages, 3 placed teams each
        mixed = [tuple(range(5)), tuple(range(6))]
        shape = lineup.plan_shape(tpl, mixed, [1], {1: list(range(11))}, 20, 1, 12, {1: list(range(13))})
        self.assertEqual(shape["screen_open"], [1716])  # sizes {5, 6}
        for t, fa in (({**self.TPL, "pet_start": None}, free_all), (tpl, None)):
            self.assertNotIn("screen_open", lineup.plan_shape(t, [tuple(range(5))], [1], free, 20, 3, 12, fa))

    def test_plan_shape_screen_open_follows_fewest_pets(self):  # OPT-31 step 2
        tpl = {**self.TPL, "pet_start": (9, 7)}
        free, free_all = {1: list(range(11)), 2: list(range(11))}, {1: list(range(13)), 2: list(range(12))}
        args = (tpl, [tuple(range(5))] * 4, [1, 2], free, 20, 3, 12, free_all)
        for fewest, want in ((None, [1287] * 3 + [792] * 3), ({1: 2, 2: 2}, None), ({1: 2, 2: 0}, [462] * 3 + [792] * 3),
                             ({1: 0, 2: 0}, [1287] * 3 + [792] * 3), ({1: 1, 2: 2}, [792] * 3 + [462] * 3),
                             ({1: 1, 2: 1}, [792] * 6), ({1: 3, 2: 3}, None), ({}, None)):
            shape = lineup.plan_shape(*args, fewest=fewest)
            self.assertEqual(shape.get("screen_open"), want, fewest)
            self.assertEqual(shape["screen"], [462] * 6)
            self.assertEqual(shape["pet_screen"], [55] * 3 + [41] * 3)
        mixed = [tuple(range(5)), tuple(range(6))]
        shape = lineup.plan_shape(tpl, mixed, [1], {1: list(range(11))}, 20, 1, 12, {1: list(range(13))}, fewest={1: 1})
        self.assertEqual(shape["screen_open"], [924])
        for t, fa in (({**self.TPL, "pet_start": None}, free_all), (tpl, None)):
            self.assertNotIn("screen_open", lineup.plan_shape(t, [tuple(range(5))], [1], free, 20, 3, 12, fa, fewest={1: 0}))

    def test_fewest_pets(self):
        tpl = {"subs": {}}
        rows = {1: (0, 2, 7), 2: (0, 3, 7)}
        pets = lambda lua, t, rule, subs=(): () if rule == 3 or 1 in t else (9001,)
        with mock.patch.object(lineup, "team_pets", pets):
            self.assertEqual(lineup.fewest_pets(None, [(2, 3), (4, 5)], rows, tpl), {1: 1, 2: 0})  # rule 3 plays none
            self.assertEqual(lineup.fewest_pets(None, [(1, 3), (4, 5)], rows, tpl), {1: 0, 2: 0})
            self.assertEqual(lineup.fewest_pets(None, [(2, 3)], {1: (0, 2, 7)}, tpl), {1: 1})
            self.assertEqual(lineup.fewest_pets(None, [], {1: (0, 2, 7)}, tpl), {1: 0})
        with mock.patch.object(lineup, "team_pets", lambda lua, t, rule, subs=(): (9001, 9002)):
            self.assertEqual(lineup.fewest_pets(None, [(2, 3)], {1: (0, 2, 7)}, tpl), {1: 2})
        calls = []
        def counting(lua, t, rule, subs=()):
            calls.append(t)
            return () if t == (1, 3) else (9001,)
        with mock.patch.object(lineup, "team_pets", counting):
            self.assertEqual(lineup.fewest_pets(None, [(2, 3), (1, 3), (4, 5)], {1: (0, 2, 7)}, tpl), {1: 0})
        self.assertEqual(calls, [(2, 3), (1, 3)])  # stops at the first team with no pet
        seen = []
        def spy(lua, t, rule, subs=()):
            seen.append(list(subs))
            return (9001,)
        with mock.patch.object(lineup, "team_pets", spy):
            lineup.fewest_pets(None, [(1, 2)], {1: (0, 2, 7)}, {"subs": {2: [{"unitKey": {"subordinate": {"tid": 77}}}]}})
        self.assertEqual(seen, [[77]])

    def test_open_summary(self):
        to_place = [(1, 0, 0, (1, 2), []), (1, 0, 0, (3, 4), []), (2, 0, 0, (1, 2), [])]
        free_of = {(1, (1, 2)): [1], (2, (1, 2)): [1]}
        self.assertEqual(lineup.open_summary(free_of, to_place, {1}), (1, 2))
        self.assertEqual(lineup.open_summary(free_of, to_place, set()), (0, 0))

    def test_screen_line_one_unit_pet(self):  # OPT-31 step 2
        tpl = {**self.TPL, "pet_start": (9, 7)}
        for when, line in (("always", "screen: 1,386 to 2,376 battles"), ("needed", "screen: 0, or 7,128 battles")):
            pl = self.plan(self.args(place_when=when), TPL=tpl, free_all={1: list(range(1, 14))}, fewest={1: 1})
            self.assertTrue(any(x.startswith(line) for x in pl["lines"]), pl["lines"])

    def test_pet_start_screen_line_and_effort_totals(self):  # OPT-29 step 4
        tpl = {**self.TPL, "pet_start": (9, 7)}
        free_all = {1: list(range(1, 14))}
        for when, line in (("always", "screen: 1,386 to 3,861 battles"), ("needed", "screen: 0, or 11,583 battles")):
            pl = self.plan(self.args(place_when=when), TPL=tpl, free_all=free_all)
            self.assertTrue(any(x.startswith(line) for x in pl["lines"]), pl["lines"])
        teams = [tuple(range(i, i + 5)) for i in range(462)]
        free = {1: list(range(1, 12))}
        ns = self.args()
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "none.json"
            base, _ = lineup.effort_totals(ns, tpl, teams, [1], free, 5, 12, path)
            wide, _ = lineup.effort_totals(ns, tpl, teams, [1], free, 5, 12, path, free_all=free_all)
        for e in base:
            self.assertEqual(wide[e][0], base[e][0], e)
            self.assertGreater(wide[e][1], base[e][1], e)

    def test_two_stages(self):
        one = self.plan(self.args())["counts"]
        two = self.plan(self.args(), stages=(1, 2))["counts"]
        self.assertEqual(two["team"]["battles"], 2 * one["team"]["battles"])
        self.assertEqual(two["screen"]["battles"], 2 * one["screen"]["battles"])

    def test_flip_not_estimated(self):
        pl = self.plan(self.args(flip=True), flip_only=True)
        self.assertIn("flip: not estimated", pl["lines"])
        self.assertEqual(pl["counts"], {})

    def test_no_squares_no_estimate_for_squares_efforts(self):
        pl = self.plan(self.args(place=0), free={})
        self.assertTrue(any("not estimated (the squares were not read)" in l for l in pl["lines"]))

    def test_load_warning_line(self):
        with mock.patch.object(run_cost, "load_warning", lambda cores: "warning: busy"):
            self.assertIn("warning: busy", self.plan(self.args())["lines"])


class RecordPlanTest(PlanTest):  # OPT-26 step 7
    """Plan lines for record candidates; inherits the helpers (its inherited tests are switched off below)."""

    def args(self, **kw):
        return super().args(**{"place_when": "always", "seed_from": "records", "seed_max": 2, **kw})

    @staticmethod
    def cands(teams):
        from tools.lineup_seeds import Candidate
        return [Candidate(t, (), (), (), ()) for t in teams]

    def recs(self):
        a, b = (1, 2, 3, 4, 5), (2, 3, 4, 5, 6)
        return {1: self.cands([a, a, b]), 2: []}  # stage 1: 3 candidates, 2 distinct teams; stage 2: none

    def test_none_leaves_the_plan_unchanged(self):
        base = self.plan(self.args(), stages=(1, 2))
        pl = self.plan(self.args(), stages=(1, 2), records=None)
        self.assertEqual(pl["lines"], base["lines"])
        self.assertEqual(pl["counts"], base["counts"])
        self.assertFalse({"record", "record-search", "record-team"} & set(pl["counts"]))
        self.assertFalse(any(l.startswith("record candidates") for l in pl["lines"]))
        shape = lineup.plan_shape(self.TPL, [(1, 2, 3, 4, 5)], [1], {1: list(range(11))}, 20, 3, 12)
        self.assertNotIn("records", shape)
        self.assertNotIn("record_teams", shape)

    def test_records_add_three_sites_and_the_line(self):
        pl = self.plan(self.args(), stages=(1, 2), records=self.recs())
        c = pl["counts"]
        self.assertEqual(c["record"]["battles"], 9)  # 3 candidates x 3 seeds
        self.assertEqual(c["record-search"]["at_most"], 2 * 100 * 3)  # min(2, 3) starts x moves x seeds
        self.assertEqual(c["record-team"]["at_most"], 2 * 3)  # 2 distinct teams x seeds
        self.assertIn("record candidates: seed-from records, seed-max 2 (not set by --effort): "
                      "3 candidates in 1 of 2 stages", pl["lines"])
        text = "\n".join(pl["lines"])
        self.assertIn("record-search:", text)
        self.assertIn("record-team:", text)
        base = self.plan(self.args(), stages=(1, 2))["others"]
        for name in ("quick", "thorough"):  # the `if` lines count the records too
            self.assertGreaterEqual(pl["others"][name]["battles"][1], base[name]["battles"][1], name)
        self.assertGreater(pl["others"]["thorough"]["battles"][1], base["thorough"]["battles"][1])
        shape = lineup.plan_shape(self.TPL, [(1, 2, 3, 4, 5)], [1, 2], {1: [1], 2: [1]}, 20, 3, 12, records=self.recs())
        self.assertEqual((shape["records"], shape["record_teams"]), ([3, 0], [2, 0]))

    def test_default_and_fetched_lines(self):  # OPT-30 step 7
        pl = self.plan(self.args(seed_from_default=False), stages=(1, 2), records=self.recs())
        self.assertFalse(any(l.startswith("seed-from records: the default") or l.startswith("records fetched")
                             for l in pl["lines"]))
        a = self.args(seed_from_default=True)
        pl = self.plan(a, stages=(1, 2), records=self.recs(), fetched=1)
        self.assertIn("seed-from records: the default (--place-search squares, --place 1 or more, no --flip)",
                      pl["lines"])
        self.assertIn("records fetched for 1 of 2 stages", pl["lines"])

    def test_records_with_no_candidates_have_no_sites(self):
        pl = self.plan(self.args(), stages=(1, 2), records={1: [], 2: []})
        self.assertFalse({"record", "record-search", "record-team"} & set(pl["counts"]))
        self.assertIn("record candidates: seed-from records, seed-max 2 (not set by --effort): "
                      "0 candidates in 0 of 2 stages", pl["lines"])

    def test_fit_totals_include_the_records(self):
        ns = self.args(workers=8)
        teams = [tuple(range(i, i + 5)) for i in range(30)]
        free = {1: list(range(1, 12))}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "none.json"
            base, _ = lineup.effort_totals(ns, self.TPL, teams, [1], free, 5, 12, path)
            withrec, _ = lineup.effort_totals(ns, self.TPL, teams, [1], free, 5, 12, path,
                                              records={1: self.cands(teams[:4])})
        for name in base:
            self.assertGreaterEqual(withrec[name][1], base[name][1], name)
        self.assertGreater(withrec["thorough"][1], base["thorough"][1])

    def test_plan_plays_nothing(self):
        # make_plan only counts: no battle runner is reachable from it (the --plan flag stops _main after it)
        import inspect
        src = inspect.getsource(lineup.make_plan) + inspect.getsource(lineup.plan_shape)
        for word in ("run_battle", "play(", "Pool(", "subprocess"):
            self.assertNotIn(word, src)

for _n in [n for n in dir(PlanTest) if n.startswith("test_")]:
    setattr(RecordPlanTest, _n, None)  # the inherited tests run in PlanTest only
del _n


class EngineStdoutTest(unittest.TestCase):
    CODE = ("import os, sys; from tools import lineup; lineup._init = lambda *a: None; "
            "lineup._init_worker(); os.write(1, b'CLCHECK\\n')")

    def run_it(self, env):
        e = {**os.environ, **env}
        e.pop("GAMELAB_ENGINE_STDOUT", None) if "GAMELAB_ENGINE_STDOUT" not in env else None
        return subprocess.run([sys.executable, "-c", self.CODE], cwd=REPO, env=e, capture_output=True, text=True)

    def test_fd1_goes_to_devnull(self):
        self.assertEqual(self.run_it({}).stdout, "")

    def test_switch_keeps_it(self):
        self.assertEqual(self.run_it({"GAMELAB_ENGINE_STDOUT": "1"}).stdout, "CLCHECK\n")


class MainTest(unittest.TestCase):
    def test_workers_zero_is_a_usage_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            lineup.main(["x", "--stage", "1", "--workers", "0"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--workers", err.getvalue())

    def test_bad_env_workers_is_one_line(self):
        with mock.patch.dict(os.environ, {"GAMELAB_WORKERS": "abc"}), self.assertRaises(SystemExit) as cm:
            lineup.main(["x", "--stage", "1"])
        self.assertIn("GAMELAB_WORKERS", str(cm.exception.code))
        self.assertNotIn("\n", str(cm.exception.code))

    def test_plan_plays_nothing(self):
        caps, listed = real_captures.named("test_run_cost_run")
        if not listed or len(caps) < listed:
            self.skipTest(real_captures.needs("test_run_cost_run"))
        if not (paths.hotupdate_work_dir() / "igame").exists() and not (paths.work_dir() / "igame").exists():
            self.skipTest("no decoded pack in the work folder")
        from gamelab import accounts as registry
        try:
            table = registry.load()
        except registry.AccountError:
            table = {}
        acct = ["--acct", sorted(table)[0]] if table else []  # several accounts need a choice (ENV-2): the first one
        seen = []
        out = io.StringIO()
        with mock.patch.object(lineup, "ProcessPoolExecutor", side_effect=AssertionError("pool")), \
                mock.patch.object(history, "start_run", side_effect=AssertionError("history")), \
                mock.patch.object(run_cost, "keep_awake", side_effect=AssertionError("hold")), \
                contextlib.redirect_stdout(out):
            try:
                rc = lineup.main([*map(str, caps), "--stage", "1", "--plan", "--effort", "quick", *acct],
                                 on_plan=seen.append)
            except SystemExit as e:
                self.skipTest(f"the run cannot start here: {e}")
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen), 1)
        self.assertIn("team:", out.getvalue())
        self.assertIn("sleep:", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class OverTest(unittest.TestCase):
    def test_counts_items_taken_without_exhausting(self):
        p = progress(Clock(), 0)
        p.phase("search", 10)
        it = iter(p.over(iter(range(3))))
        [next(it) for _ in range(3)]  # the consumer never asks for a fourth
        self.assertEqual(p.done, 3)
