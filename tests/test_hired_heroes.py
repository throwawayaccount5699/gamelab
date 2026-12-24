"""Heroes another player lent: an expired hire is left out of the roster (made-up ids, synthetic accounts; no game data).

The rule: the client's `IsExpired` is `ts + RentDurationDays * 86400 < now` (tools/accounts.py, "hired heroes")."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from tests import real_captures
from tools import accounts, modes

DAY = accounts.HIRE_DAY_SECONDS
NOW = 10_000_000


def hero(tid):
    return NS(tid=tid, gs=1000 - tid)


def acc_with(hires, owned=(1, 2, 3, 4, 5, 901, 902)):
    """A synthetic account: `hires` is [(hero id, ts)]."""
    user = NS(heroes=[hero(t) for t in owned],
              voidRent=NS(heroes=[NS(heroID=h, ts=ts) for h, ts in hires]))
    return {"user": user}


class Rule(unittest.TestCase):
    def test_expired_hire_leaves_pool_bench_and_replacements(self):
        acc = acc_with([(901, NOW - 31 * DAY), (902, NOW - 30 * DAY + 5)])
        ids = accounts.leave_out_expired_hires(acc, NOW, days=30)
        self.assertEqual(ids, [901])
        roster = {h.tid: h.gs for h in acc["user"].heroes}
        self.assertNotIn(901, roster)
        self.assertIn(902, roster)  # five seconds left: still active
        # the bench and a replacement pool are cut from the roster, so the expired hero cannot appear in either
        bench = modes.hunt_bench({t: g for t, g in roster.items()}, roster, {1, 2}, 10)
        self.assertNotIn(901, bench)
        self.assertEqual(acc["hired_left_out"], [901])

    def test_active_hire_is_kept(self):
        acc = acc_with([(901, NOW - 29 * DAY)])
        self.assertEqual(accounts.leave_out_expired_hires(acc, NOW, days=30), [])
        self.assertIn(901, [h.tid for h in acc["user"].heroes])

    def test_the_end_is_strict(self):
        acc = acc_with([(901, NOW - 30 * DAY)])  # ts + 30 days == now: not yet before it
        self.assertEqual(accounts.leave_out_expired_hires(acc, NOW, days=30), [])
        acc = acc_with([(901, NOW - 30 * DAY - 1)])
        self.assertEqual(accounts.leave_out_expired_hires(acc, NOW, days=30), [901])

    def test_unknown_length_counts_every_hire_as_expired(self):
        acc = acc_with([(901, NOW), (902, NOW)])
        self.assertEqual(accounts.expired_hires(acc["user"], NOW, None), [901, 902])

    def test_account_with_no_hires_is_unchanged(self):
        acc = acc_with([])
        before = [h.tid for h in acc["user"].heroes]
        self.assertEqual(accounts.leave_out_expired_hires(acc, NOW), [])  # no runtime is started
        self.assertEqual([h.tid for h in acc["user"].heroes], before)
        self.assertIsNone(accounts.hired_line([]))

    def test_line_names_the_count(self):
        self.assertEqual(accounts.hired_line([901, 902]), "2 hired heroes left out: the hire has expired")
        self.assertEqual(accounts.hired_line([901]), "1 hired hero left out: the hire has expired")


class TwoRecords(unittest.TestCase):
    def test_last_record_of_a_hero_decides(self):
        old, new = NOW - 40 * DAY, NOW - DAY
        acc = acc_with([(901, old), (901, new)])
        self.assertEqual(accounts.leave_out_expired_hires(acc, NOW, days=30), [])
        self.assertIn(901, [h.tid for h in acc["user"].heroes])
        acc = acc_with([(901, new), (901, old)])
        self.assertEqual(accounts.leave_out_expired_hires(acc, NOW, days=30), [901])


class PassThrough(unittest.TestCase):
    def test_pool_and_team_with_an_expired_hire_are_refused_by_hero(self):
        for args in (["--pool", "1,901,2"], ["--pool=1,901"], ["--team", "2,901"], ["--team=901"]):
            with self.assertRaises(ValueError) as cm:
                modes.refuse_hired(args, [901])
            self.assertIn("hero 901", str(cm.exception))
            self.assertIn("hire has expired", str(cm.exception))

    def test_shortened_options_and_odd_ids_are_read_as_lineup_reads_them(self):
        for args in (["--poo", "1,901"], ["--po=1,901"], ["--tea", "901"], ["--te=901"], ["--pool", "+901"],
                     ["--pool=9_01"], ["--team", "2,0901"], ["--size", "5", "--poo=901"]):
            with self.assertRaises(ValueError, msg=args) as cm:
                modes.refuse_hired(args, [901])
            self.assertIn("hero 901", str(cm.exception))

    def test_the_two_parsers_agree_on_what_is_ambiguous(self):
        # `--p` and `--pl` are ambiguous in lineup's parser (--pool, --place, --plan, ...): lineup rejects the run
        # itself, so nothing is refused here and nothing crashes
        for args in (["--p", "901"], ["--pl", "901"], ["--t", "901"]):
            modes.refuse_hired(args, [901])
        with self.assertRaises(ValueError):
            modes.lineup_probe().parse_args(["--pl", "1"])

    def test_others_pass(self):
        modes.refuse_hired(["--pool", "1,2", "--team=3,4", "--size", "5"], [901])
        modes.refuse_hired(["--pool", "901"], [])


class Ending(unittest.TestCase):
    def test_a_hire_that_ends_later_on_the_date_counts_and_is_named(self):
        midnight = (NOW // DAY) * DAY
        acc = acc_with([(901, midnight - 30 * DAY + 3600), (902, midnight - 30 * DAY - 1), (1, midnight - DAY)])
        self.assertEqual(accounts.leave_out_expired_hires(acc, midnight, days=30), [902])
        self.assertEqual(acc["hired_ending"], [(901, midnight + 3600)])
        self.assertIn(901, [h.tid for h in acc["user"].heroes])        # it still counts at 00:00 UTC
        lines = accounts.hired_ending_lines(acc)
        self.assertEqual(len(lines), 1)
        self.assertIn("hired hero 901", lines[0])
        self.assertIn("01:00 UTC", lines[0])

    def test_a_hire_ending_tomorrow_is_not_named(self):
        midnight = (NOW // DAY) * DAY
        acc = acc_with([(901, midnight - 30 * DAY + DAY + 5)])
        accounts.leave_out_expired_hires(acc, midnight, days=30)
        self.assertEqual(acc["hired_ending"], [])
        self.assertEqual(accounts.hired_ending_lines(acc), [])


class Field:
    pass


class NewestBattle(unittest.TestCase):
    """The default Dream Hunt start: a recorded team holding an expired hire gets a replacement before the engine starts."""
    def setUp(self):
        self.out = NS(rounds=[0, 1])
        self.teams = {0: ([1, 901], {1: 10, 901: 11}, {(901, 7): 12}, None, 0), 1: ([2, 3], {2: 20, 3: 21}, {}, None, 0)}
        self.fields = {1: {"npc": {5}, "limits": None}, 2: {"npc": set(), "limits": None}}
        self._rt, self._pl, self._al = modes.recorded_team, modes.hunt_place, modes.allowed
        modes.recorded_team = lambda out, k=0: self.teams[k]
        modes.allowed = lambda c, lim, units: True

    def tearDown(self):
        modes.recorded_team, modes.hunt_place, modes.allowed = self._rt, self._pl, self._al

    def test_replacement_is_the_strongest_free_roster_hero(self):
        gs = {1: 9, 2: 9, 3: 9, 4: 50, 5: 99, 6: 60}
        swaps, notes = modes.hunt_swap_hired(self.out, {901}, set(gs), gs, self.fields, {})
        self.assertEqual(swaps, {1: {901: 6}})          # 5 is stronger but is field 1's NPC; 2 and 3 are held
        self.assertEqual(len(notes), 1)
        self.assertIn("hired hero whose hire has expired", notes[0][1])

    def test_none_left_is_refused_by_hero(self):
        with self.assertRaises(ValueError) as cm:
            modes.hunt_swap_hired(self.out, {901}, {1, 2, 3}, {}, self.fields, {})
        self.assertIn("hero 901", str(cm.exception))

    def test_start_gives_the_replacement_the_square_and_drops_its_subordinates(self):
        seen = {}
        def place(t, f, field, heroes, hsq, ssq, art):
            seen[field] = (heroes, hsq, ssq)
            return ((), (), 0), []
        modes.hunt_place = place
        modes.hunt_start(self.out, {}, self.fields, {1, 2, 3, 6}, set(), {1: {901: 6}})
        self.assertEqual(seen[1], ([1, 6], {1: 10, 6: 11}, {}))
        self.assertEqual(seen[2][0], [2, 3])


class RealmDate(unittest.TestCase):
    """dream-realm judges a hire at the run's --date, not at the clock (both directions)."""
    def run_with(self, when):
        from gamelab.sim import host
        from gamelab.server import codec
        seen = []

        class Stop(Exception):
            pass

        def leave(acc, now, **kw):
            seen.append(now)
            raise Stop

        args = NS(date_value=None, state=[], captures=[], acct=None, uid=None, account_from=None)
        if when is not None:
            args.when = when
        patches = [(host, "available", lambda: True), (host, "pool", lambda: None), (codec, "request_key", lambda: b""),
                   (modes, "default_state", lambda c: []), (modes, "settle", lambda a, x: x),
                   (accounts, "read_account", lambda *a, **k: {"user": None}),
                   (accounts, "leave_out_expired_hires", leave), (modes.time, "time", lambda: 777.0)]
        old = [(o, n, getattr(o, n)) for o, n, _ in patches]
        for o, n, v in patches:
            setattr(o, n, v)
        try:
            with self.assertRaises(Stop):
                modes.dream_realm(args, [], out=lambda *_: None)
        finally:
            for o, n, v in old:
                setattr(o, n, v)
        return seen[0]

    def test_date_is_used_when_given(self):
        self.assertEqual(self.run_with(123456), 123456)

    def test_clock_is_used_without_a_date(self):
        self.assertEqual(self.run_with(None), 777)


class StartFile(unittest.TestCase):
    def read(self, heroes, hired):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.json"
            p.write_text(json.dumps({"teams": [{"heroes": heroes}]}), encoding="utf-8")
            return modes.hunt_read_teams(str(p), 1, {1: b"", 2: b"", 3: b""}, {}, [set()], hired)

    def test_expired_hire_in_a_start_file_is_refused_by_hero(self):
        with self.assertRaises(ValueError) as cm:
            self.read([1, 901], [901])
        msg = str(cm.exception)
        self.assertIn("hero 901", msg)
        self.assertIn("hire has expired", msg)
        self.assertNotIn("--", msg.split(": ", 1)[1])  # no option suggested

    def test_file_without_one_is_read(self):
        self.assertEqual(self.read([1, 2], [901])[0][0], (1, 2))
        self.assertEqual(self.read([1, 2], ())[0][0], (1, 2))


class RealLogin(unittest.TestCase):
    """A login of the work folder with an active and an expired hire (no ids in the test): the active one stays in
    the roster, the expired one goes, at the login's own server time and the config's hire length."""

    def test_active_hire_kept_and_expired_hire_left_out(self):
        from gamelab.sim import host
        dirs, _ = real_captures.named("test_hired_heroes")
        if not dirs:
            self.skipTest(real_captures.needs("test_hired_heroes"))
        if not host.available():
            self.skipTest("no decoded pack")
        folder = dirs[0]
        from gamelab.server import codec
        try:
            acc = accounts.read_account([folder], host.pool(), codec.request_key(), account_from="none")
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"the folder holds no readable login: {e}")
        user = acc["user"]
        cfg = host.new_runtime()
        host.load(cfg)
        days = accounts.hire_days(cfg)
        self.assertEqual(days, 30)
        now = int(acc["user_ms"] // 1000)
        hires = [(int(r.heroID), r.ts + days * DAY < now) for r in user.voidRent.heroes]
        if not any(not e for _, e in hires) or not any(e for _, e in hires):
            self.skipTest("the login holds no active and expired hire together")
        before = {h.tid for h in user.heroes}
        left = accounts.leave_out_expired_hires(acc, now, cfg=cfg)
        after = {h.tid for h in user.heroes}
        self.assertEqual(left, sorted(h for h, e in hires if e))
        self.assertEqual(after, before - set(left))
        self.assertTrue(all(h in after for h, e in hires if not e and h in before))




class Runs(unittest.TestCase):
    """dura and union-campaign leave out expired hires at their own time: dura at its --date, union at the clock."""
    def stop_at_leave(self, fn, args):
        from gamelab.sim import host
        from gamelab.server import codec
        seen = []

        class Stop(Exception):
            pass

        def leave(acc, now, **kw):
            seen.append(now)
            raise Stop

        patches = [(host, "available", lambda: True), (host, "pool", lambda: None), (codec, "request_key", lambda: b""),
                   (modes, "default_state", lambda c: []), (modes, "settle", lambda a, x: x),
                   (accounts, "read_account", lambda *a, **k: {"user": None}),
                   (accounts, "leave_out_expired_hires", leave), (modes.time, "time", lambda: 777.0)]
        old = [(o, n, getattr(o, n)) for o, n, _ in patches]
        for o, n, v in patches:
            setattr(o, n, v)
        try:
            with self.assertRaises(Stop):
                fn(args, [], out=lambda *_: None)
        finally:
            for o, n, v in old:
                setattr(o, n, v)
        return seen[0]

    def base(self, **kw):
        return NS(state=[], captures=[], acct=None, uid=None, account_from=None, date=None, **kw)

    def test_dura_uses_its_date(self):
        self.assertEqual(self.stop_at_leave(modes.dura, self.base(date_value=None, when=4242, utc_offset=0)), 4242)

    def test_union_campaign_uses_the_clock(self):
        self.assertEqual(self.stop_at_leave(modes.union_campaign, self.base()), 777)

    def test_pass_through_pool_is_refused_in_both(self):
        for fn in (modes.dura, modes.union_campaign):
            with self.assertRaises(SystemExit) as cm:
                self._refused(fn)
            self.assertIn("hero 901", str(cm.exception))

    def _refused(self, fn):
        from gamelab.sim import host
        from gamelab.server import codec
        patches = [(host, "available", lambda: True), (host, "pool", lambda: None), (codec, "request_key", lambda: b""),
                   (modes, "default_state", lambda c: []), (modes, "settle", lambda a, x: x),
                   (accounts, "read_account", lambda *a, **k: {"user": None}),
                   (accounts, "leave_out_expired_hires", lambda acc, now, **k: [901])]
        old = [(o, n, getattr(o, n)) for o, n, _ in patches]
        for o, n, v in patches:
            setattr(o, n, v)
        try:
            args = self.base(date_value=None, when=1, utc_offset=0)
            fn(args, ["--pool", "1,901"], out=lambda *_: None)
        finally:
            for o, n, v in old:
                setattr(o, n, v)


class UnionPool(unittest.TestCase):
    """union-campaign: the pool lineup would build, minus the left-out hires (`--extra` kept as the pool's size)."""
    def acc(self, hired_ids, deployed):
        owned = [1, 2, 3, 4, 5, 6, 7]
        gs = {t: 1000 - t for t in owned}                      # 1 is the strongest
        gs.update({901: 5000, 902: 10})                        # a strong hire and a weak one
        heroes = [NS(tid=t, gs=g) for t, g in gs.items()]
        acc = {"user": NS(heroes=[h for h in heroes if h.tid not in hired_ids]), "deployed": deployed,
               "hired_removed": [h for h in heroes if h.tid in hired_ids]}
        return acc

    def test_default_without_the_hire(self):
        acc = self.acc([901], {3: 9, 901: 8, 5: 1})            # the hire is a deployed hero: in the default pool
        more, rest = modes.union_pool_args(acc, [901], ["--size", "5"])
        self.assertEqual(more, ["--pool", "3,5"])              # lineup's default (deployed, most used first) minus 901
        self.assertEqual(rest, ["--size", "5"])

    def test_extra_is_kept_as_pool_size_and_taken_out(self):
        acc = self.acc([901], {3: 9, 901: 8})
        for spelling in (["--extra", "2"], ["--extra=2"], ["--ex", "2"]):
            more, rest = modes.union_pool_args(acc, [901], spelling + ["--size", "5"])
            self.assertEqual(more, ["--pool", "3,1,2"], spelling)   # the 2 strongest others, 901 gone
            self.assertEqual(rest, ["--size", "5"], spelling)

    def test_a_hire_outside_the_default_pool_passes_nothing(self):
        acc = self.acc([902], {3: 9})
        self.assertEqual(modes.union_pool_args(acc, [902], ["--extra", "2"]), ([], ["--extra", "2"]))

    def test_the_hire_in_the_extra_slots_is_dropped(self):
        acc = self.acc([901], {3: 9})                           # 901 is the strongest: it would be the extra hero
        more, _ = modes.union_pool_args(acc, [901], ["--extra", "1"])
        self.assertEqual(more, ["--pool", "3,1"])

    def test_bad_pool_prints_one_line_and_exits_2(self):
        import io
        from contextlib import redirect_stderr
        from gamelab.sim import host
        err = io.StringIO()
        old = host.available
        host.available = lambda: True
        try:
            with redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                modes.union_campaign(NS(), ["--pool", "1,x"], out=lambda *_: None)
        finally:
            host.available = old
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1)
        self.assertNotIn("Traceback", err.getvalue())


class ProbeNames(unittest.TestCase):
    def test_same_option_names_as_lineups_parser(self):
        from tools import lineup, what_if
        seen = {}
        real = what_if.add_options       # the last thing `_main` does to its parser before `parse_args`

        def spy(ap):
            real(ap)
            seen["names"] = set(ap._option_string_actions)
            raise RuntimeError("stop")

        what_if.add_options = spy
        try:
            with self.assertRaises(RuntimeError):
                lineup.main(["x", "--stage", "1"])
        finally:
            what_if.add_options = real
        self.assertEqual(seen["names"], set(modes.lineup_probe()._option_string_actions))


class EndingText(unittest.TestCase):
    def test_without_a_date_the_time_of_the_run_is_named(self):
        midnight = (NOW // DAY) * DAY
        acc = acc_with([(901, midnight - 30 * DAY + 7200)])
        accounts.leave_out_expired_hires(acc, midnight + 60, days=30)
        self.assertIn("judged at 00:00 UTC", accounts.hired_ending_lines(acc, True)[0])
        text = accounts.hired_ending_lines(acc, False)[0]
        self.assertIn("the time of the run (00:01 UTC)", text)
        self.assertNotIn("judged at 00:00", text)


if __name__ == "__main__":
    unittest.main()
