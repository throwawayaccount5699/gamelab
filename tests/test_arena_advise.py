"""OPT-48: the arena advice on invented lists, and on a listed arena capture (skips without the work folder,
its key, the hot-update pack, the arena captures or the registered account)."""
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from tests import real_captures
from tests.test_arena_events import (DEFEAT, FOE, LOSS, ME, VICTORY, WIN, Body, Pool, attack, events, listing, login,
                                     panel, robot_entry)
from tests.pack_state import hot_update_pack
from tools import arena, arena_advise as aa, arena_events as ae, arena_odds

OTHER, STRANGER = 555000222, 555000333  # uids of a registered and an unregistered account
HOUR = 3600 * 1000
NOON = 12 * HOUR  # a list time in ms: 12:00:00 UTC of day 0


def entry(uid=FOE, score=1500, units=5):
    return Body("user", N(btUser=N(uid=uid), score=score, battleGroup=3, formations=[N(slotUnits=[0] * units)],
                          uSummary=N(name=f"name{uid}")))


def opt(position=1, rel=0, units=5, win=10, loss=-10, p=1.0, low=0.7, high=1.0, n=10, errors=0, placements=(),
        reason=None):
    if reason:
        p = low = high = None
        n = 0
    return aa.Option(position, rel, units, win, loss, p, low, high, n, errors, list(placements), reason)


class OptionTest(unittest.TestCase):
    def test_a_user_beaten_on_every_seed(self):
        o = aa.option(2, 1500, entry(score=1530), {"placement": [1] * 10}, None, 0.95)
        self.assertEqual((o.position, o.rel, o.units, o.p, o.n, o.errors, o.placements, o.reason),
                         (2, 30, 5, 1.0, 10, 0, [], None))
        self.assertEqual((o.win, o.loss), aa.arena_points.points(1500, 1530))

    def test_a_robot_with_a_reason(self):
        o = aa.option(1, 1500, robot_entry(), {}, "robot", 0.95)
        self.assertEqual((o.rel, o.units, o.p, o.low, o.high, o.n, o.reason), (-200, None, None, None, None, 0, "robot"))
        self.assertEqual((o.win, o.loss), aa.arena_points.points(1500, 1300))

    def test_the_lower_of_two_placements(self):
        for first, second in ((3, 5), (5, 3)):
            o = aa.option(1, 1500, entry(), {"a": [1] * first + [0] * (10 - first),
                                             "b": [1] * second + [0] * (10 - second)}, None, 0.95)
            self.assertEqual((o.p, o.placements), (0.3, [("a", first / 10), ("b", second / 10)]))

    def test_a_tie_takes_the_lower_bound(self):
        o = aa.option(1, 1500, entry(), {"a": [1, 0] * 10, "b": [1, 0]}, None, 0.95)
        self.assertEqual((o.p, o.n), (0.5, 2))

    def test_a_placement_with_no_played_seed(self):
        o = aa.option(1, 1500, entry(), {"a": [1, 1], "b": [None, None]}, None, 0.95)
        self.assertEqual((o.reason, o.p, o.n, o.errors), ("host error", None, 0, 2))

    def test_one_error_among_ten(self):
        o = aa.option(1, 1500, entry(), {"a": [1] * 4 + [None] + [0] * 5}, None, 0.95)
        self.assertEqual((o.n, o.errors, o.reason), (9, 1, None))


class Lines(unittest.TestCase):
    HEADER = dict(ms=NOON + 7000, tickets=3, resets=5, login_ms=NOON - 4 * 60000, login_before=True)

    def lines(self, options, warnings=(), show=None, **header):
        return aa.advise_lines({**self.HEADER, **header}, options, *aa.choose(options), warnings, show)

    def test_simulated_and_clear(self):
        got = self.lines([opt(1, 700, 4, 20, 0, 0.1, 0.0, 0.14, 20), opt(2, -50, 5, 9, -11, 0.9, 0.7, 0.98, 20),
                          opt(3, 0, 6, 10, -10, 0.5, 0.3, 0.6, 20)])
        self.assertEqual(got, [
            "list: 3 opponents, drawn 12:00:07 UTC; tickets left 3; resets left 5",
            "own team: saved attack team per map, login 4 min before the list",
            "1: 700 above; 4 units; win +20, loss +0; chance 10% (0% to 14%, 20 battles); worth +2.0",
            "2: 50 below; 5 units; win +9, loss -11; chance 90% (70% to 98%, 20 battles); worth +7.0",
            "3: level; 6 units; win +10, loss -10; chance 50% (30% to 60%, 20 battles); worth +0.0",
            "attack 2: expected +7.0 points (+3.0 to +8.6)",
            "clear: no other simulated opponent reaches that"])

    def test_two_placements_an_error_and_a_close_call(self):
        got = self.lines([opt(1, 5, 6, 10, -10, 0.5, 0.2, 0.8, 9, 1, [("a", 0.5), ("b", 0.75)]),
                          opt(2, -5, 5, 10, -10, 0.75, 0.4, 0.95, 10)])
        self.assertEqual(got[2:], [
            "1: 5 above; 6 units; win +10, loss -10; chance 50% (20% to 80%, 9 battles); worth +0.0 "
            "[two squares possible: 50% and 75%; the lower is used] [1 host errors]",
            "2: 5 below; 5 units; win +10, loss -10; chance 75% (40% to 95%, 10 battles); worth +5.0",
            "attack 2: expected +5.0 points (-2.0 to +9.0)",
            "close: 1 could be worth up to +6.0; rerun with more --seeds"])

    def test_not_simulated_needs_a_chance_or_cannot_match(self):
        got = self.lines([opt(1, 0, win=10, loss=-10), opt(2, 300, win=17, loss=-3, reason="robot"),
                          opt(3, -300, win=3, loss=-17, reason="multi-team")])
        self.assertEqual(got[3:5], [
            "2: 300 above; win +17, loss -3; not simulated (robot); needs 65% to match the pick",
            "3: 300 below; win +3, loss -17; not simulated (multi-team); cannot match the pick"])

    def test_no_pick(self):
        got = self.lines([opt(1, reason="robot")], warnings=["w"])
        self.assertEqual(got[2:], ["1: level; win +10, loss -10; not simulated (robot)",
                                   "no opponent could be simulated", "warning: w"])

    def test_unknown_counts_and_a_later_login(self):
        got = self.lines([opt()], tickets=None, resets=None, login_ms=NOON + 7000 + 119999, login_before=False)
        self.assertEqual(got[:2], ["list: 1 opponents, drawn 12:00:07 UTC",
                                   "own team: saved attack team per map, login 1 min after the list (none before)"])

    def test_names_and_the_own_score_only_with_show(self):
        options = [opt(1), opt(2, reason="robot")]
        got = self.lines(options, show=({1: "Someone"}, 1234))
        self.assertTrue(got[0].endswith("; own score 1234"))
        self.assertTrue(got[2].startswith("1: [Someone] level; "))
        self.assertTrue(got[3].startswith("2: level; "))
        self.assertNotRegex("\n".join(self.lines(options)), "Someone|1234|own score")

    def test_warnings_are_last(self):
        self.assertEqual(self.lines([opt()], warnings=["a", "b"])[-2:], ["warning: a", "warning: b"])


class Fake(unittest.TestCase):
    """The commands with the reader, the builders, the runtime and the battles patched."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.dir = self.work / "a"
        self.dir.mkdir()
        self.played = []                   # (message, seeds) of every chances call
        self.wins = lambda msg, seed: 1    # the result of one battle
        self.prepared = {}                 # uid -> a Rebuild reason or the placement labels
        self.limit = None

    def prepare(self, e, user, *_):
        got = self.prepared.get(e.user.btUser.uid if e.WhichOneof("body") == "user" else "robot", ("placement",))
        if isinstance(got, str):
            raise arena.Rebuild(got)
        team = N(slotUnits=[N(unitKey=Body("player", N(hid=901)))])
        return e.user, (11, 1, 1, 1), team, "side", [(label, f"{e.user.btUser.uid}:{label}") for label in got]

    def chances(self, msgs, seed_lists, workers=None, errors=None):
        self.played += list(zip(msgs, seed_lists))
        out = [[self.wins(m.decode(), s) for s in seeds] for m, seeds in zip(msgs, seed_lists)]
        errors.update({i: ["RuntimeError: Lua: a nil value"] * r.count(None) for i, r in enumerate(out) if None in r})
        return out

    def run_main(self, *argv, ev=None, account=("main", ME), work=None, held=None):
        """(exit code, stdout lines, stderr). `held` {folder name: its uids}: the real `choose_account` runs, on two
        registered accounts; without it the choice is `account`."""
        real = arena.choose_account
        choose = (mock.Mock(side_effect=account) if isinstance(account, Exception)
                  else mock.Mock(side_effect=lambda a, dirs, *r, **k: (*account, dirs)))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            for target, value in (
                ("tools.mode_smoke.use_hotupdate_pack", mock.Mock()),
                ("tools.capture_coverage.main_work", lambda: work or self.work),
                ("gamelab.sim.host.available", lambda: True), ("gamelab.sim.host.pool", Pool),
                ("gamelab.sim.host.new_runtime", mock.Mock()), ("gamelab.sim.host.load", mock.Mock()),
                ("gamelab.server.codec.request_key", lambda: b""),
                ("tools.arena.choose_account", choose if held is None else real),
                ("tools.accounts.registry.load", lambda *a: {"main": ME, "other": OTHER}),
                ("tools.accounts.folder_uids", lambda d, *a, **k: (held or {}).get(Path(d).name, [ME])),
                ("tools.arena.login_uids", lambda *a: set()),
                ("tools.arena.classes", lambda pool: lambda name: None),
                ("tools.arena.sub_lookup", mock.Mock()), ("tools.arena.group_config", mock.Mock()),
                ("tools.arena.prepare", self.prepare), ("tools.arena.oppo_player", mock.Mock()),
                ("tools.arena.arena_data", mock.Mock()),
                ("tools.arena.arena_msg", lambda c, d, f, s, own, t: N(SerializeToString=lambda: t.encode())),
                ("tools.accounts.hire_days", lambda lua: 30),
                ("tools.accounts.account_dirs", lambda dirs, *a, **k: []),
                ("tools.arena_events.read", mock.Mock(side_effect=lambda dirs, *a: ev if dirs else events())),
                ("tools.arena_events.rules_config", lambda lua: {"promotion_limit": self.limit}),
                ("tools.arena_odds.chances", self.chances),
            ):
                stack.enter_context(mock.patch(target, value))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            try:
                code = arena.main(["advise", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue().splitlines(), err.getvalue()


class Advise(Fake):
    def ev(self, *entries, **kw):
        base = dict(panels=[panel(NOON - 1000, score=1500)], logins=[login(NOON - 5 * 60000)],
                    lists=[listing(NOON, *(entries or (entry(21, 1900), entry(22, 1500), entry(23, 1100))))])
        return events(**{**base, **kw})

    def advise(self, *argv, ev=None, **kw):
        return self.run_main(str(self.dir), *argv, ev=ev or self.ev(), **kw)

    def test_rejected_arguments(self):
        for argv in ((), ("--seeds", "0"), ("--seeds", "1001"), ("--confidence", "95"), ("--workers", "0"),
                     ("--acct", "one", "--acct", "two")):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_main(*(argv and (str(self.dir), *argv)), ev=self.ev())[0], 2)
        self.assertEqual(self.played, [])

    def test_a_dir_that_is_a_file(self):
        path = self.work / "f"
        path.touch()
        code, _, err = self.run_main(str(path), ev=self.ev())
        self.assertEqual(code, 1)
        self.assertIn("not a folder", err)

    def test_two_accounts(self):
        code, _, err = self.advise(account=arena.accounts.registry.AccountError("2 accounts found"))
        self.assertEqual((code, err), (2, "arena: 2 accounts found\n"))

    def test_what_the_folders_lack(self):
        for lacks, text in (("lists", "no opponent list in the folders"), ("panels", "no own score before the list"),
                            ("logins", "no login (Dn_User) for the account")):
            with self.subTest(lacks=lacks):
                code, out, err = self.advise(ev=self.ev(**{lacks: []}))
                self.assertEqual((code, out), (1, []))
                self.assertIn(text, err)

    def test_three_playable_entries(self):
        self.wins = lambda msg, seed: int(not msg.startswith("21"))
        code, out, _ = self.advise()
        self.assertEqual(code, 0)
        self.assertEqual([line.split(":")[0] for line in out],
                         ["list", "own team", "1", "2", "3", "attack 2", "clear", "battles"])
        self.assertIn("login 5 min before the list", out[1])
        self.assertTrue(out[-1].startswith("battles: 90 in "))
        self.assertEqual({tuple(s) for _, s in self.played}, {tuple(arena_odds.seed_block(0, 30))})
        doc = json.loads(next((self.work / "arena" / "results").glob("advise-*.json")).read_text(encoding="utf-8"))
        self.assertEqual((doc["account"], doc["pick"], doc["battles"], len(doc["options"])), ("main", 2, 90, 3))

    def test_the_newest_list_is_used(self):
        ev = self.ev(lists=[listing(NOON - 500, entry(24)), listing(NOON, entry(25), order=2)])
        self.advise("--seeds", "1", ev=ev)
        self.assertEqual([m for m, _ in self.played], [b"25:placement"])

    def test_only_a_later_login(self):
        code, out, _ = self.advise(ev=self.ev(logins=[login(NOON + 60000)]))
        self.assertEqual(code, 0)
        self.assertIn("login 1 min after the list (none before)", out[1])

    def test_logins_of_the_accounts_other_folders(self):
        other = self.work / "captures" / "streams" / "s1"
        other.mkdir(parents=True)
        s = N(dirs=[self.dir], uid=ME, pool=None, key=None)
        own, late = login(1), login(2)
        with mock.patch("tools.capture_coverage.main_work", return_value=self.work), \
                mock.patch.object(aa.accounts, "account_dirs", return_value=[other, self.dir]) as mine, \
                mock.patch.object(aa.arena_events, "read", return_value=events(logins=[late])) as read:
            self.assertEqual(aa._with_account_logins(events(logins=[own]), s).logins, [own, late])
        self.assertEqual(read.call_args.args[0], [other])    # self.dir was already read
        self.assertIsNone(mine.call_args.kwargs["out"]("x"))

    def folders(self, held, *argv, dirs=None):
        for d in held:
            (self.work / d).mkdir(exist_ok=True)
        got = self.run_main(*(str(self.work / d) for d in dirs or held), *argv, ev=self.ev(), held=held)
        return *got, list((self.work / "arena").glob("**/*.json"))

    def refused(self, held, *argv, names):
        code, out, err, files = self.folders(held, *argv)
        self.assertEqual((code, out, files, self.played), (2, [], [], []))
        self.assertEqual(len(err.splitlines()), 1)
        for text in names:
            self.assertIn(text, err)
        self.assertNotRegex(err, "555000")
        return err

    def test_an_own_folder(self):
        code, out, err, files = self.folders({"a": [ME]}, "--acct", "main")
        self.assertEqual((code, err, len(files)), (0, "", 1))
        self.assertTrue(out[-1].startswith("battles: 90 in "))

    def test_another_accounts_folder(self):
        self.refused({"b": [OTHER]}, "--acct", "main", names=[str(self.work / "b"), "(other)", "not a folder of main"])
        self.refused({"b": [STRANGER]}, "--acct", "main", names=["(another account)"])
        self.refused({"b": [ME, OTHER]}, "--acct", "main", names=["(other)"])    # one folder that holds both

    def test_both_accounts_folders_together(self):
        err = self.refused({"a": [ME], "b": [OTHER]}, "--acct", "main", names=[str(self.work / "b")])
        self.assertNotIn(str(self.work / "a") + " ", err)
        self.refused({"a": [ME], "b": [OTHER]}, names=["2 accounts found"])      # no --acct: nothing to choose by

    def test_a_folder_with_no_account_evidence(self):
        code, out, err, _ = self.folders({"a": [ME], "c": []}, "--acct", "main")
        self.assertEqual((code, err), (0, f"no account evidence, used as given: {self.work / 'c'}\n"))
        self.assertTrue(out[-1].startswith("battles: "))

    def test_the_back_test_refuses_another_accounts_folder(self):
        self.refused({"a": [ME], "b": [OTHER]}, "--acct", "main", "--backtest", names=[str(self.work / "b"), "(other)"])

    def test_a_robot_keeps_its_line(self):
        self.prepared = {"robot": "robot"}
        code, out, _ = self.advise(ev=self.ev(robot_entry(), entry(22), entry(23, 1100)))
        self.assertEqual(code, 0)
        self.assertIn("not simulated (robot)", out[2])
        self.assertTrue(out[5].startswith("attack 2: "))
        self.assertEqual(len(self.played), 2)

    def test_none_can_be_built(self):
        self.prepared = {u: "multi-team" for u in (21, 22, 23)}
        code, out, _ = self.advise()
        self.assertEqual(code, 1)
        self.assertIn("no opponent could be simulated", out)

    def test_an_expired_hired_hero(self):
        day = 86400
        for ts, code, reason in ((NOON // 1000 - 31 * day, 1, True), (NOON // 1000 - 29 * day, 0, False)):
            hired = N(heroes=[N(heroID=901, ts=ts)])
            got, out, _ = self.advise(ev=self.ev(logins=[login(NOON - 1, voidRent=hired)]))
            self.assertEqual(got, code)
            self.assertEqual("not simulated (saved team holds an expired hired hero)" in out[2], reason)

    def test_a_host_error_prints_the_advice_and_exits_1(self):
        first = arena_odds.seed_block(0, 1)[0]
        self.wins = lambda msg, seed: None if (msg, seed) == ("22:placement", first) else 1
        code, out, _ = self.advise()
        self.assertEqual(code, 1)
        self.assertIn("[1 host errors: RuntimeError]", out[3])
        self.assertTrue(out[5].startswith("attack "))

    def test_an_opponent_with_host_errors_only_names_the_error(self):
        self.wins = lambda msg, seed: None if msg.startswith("22") else 1
        code, out, _ = self.advise()
        self.assertEqual(code, 1)
        self.assertIn("not simulated (host error: RuntimeError)", out[3])
        self.assertNotIn("RuntimeError", out[2] + out[4])
        doc = json.loads(next((self.work / "arena" / "results").glob("advise-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(doc["host errors"], ["RuntimeError: Lua: a nil value"])

    def test_warnings(self):
        def warned(ev):
            return [line for line in self.advise(ev=ev)[1] if line.startswith("warning: ")]
        self.assertEqual(warned(self.ev()), [])
        self.assertEqual(warned(self.ev(attacks=[attack(NOON + 1)])),
                         ["warning: a challenge follows this list: it was already played"])
        self.assertEqual(warned(self.ev(panels=[panel(NOON - 1, buffs=2)])),
                         ["warning: an arena buff is active (2): it was never captured and the chances ignore it"])
        self.assertEqual(warned(self.ev(logins=[login(NOON - 25 * HOUR)])),
                         ["warning: the login is 25 hours older than the list"])
        self.limit = 1501
        self.assertEqual(warned(self.ev()), [])
        self.limit = 1500
        line, = warned(self.ev())
        self.assertTrue(line.startswith("warning: the own score is at or above the promotion limit: the point rule is "
                                        "ASSUMED there"))

    def test_a_results_folder_inside_the_repository(self):
        inside = Path(aa.__file__).resolve().parent
        code, out, err = self.advise(work=inside)
        self.assertEqual((code, out, self.played), (1, [], []))
        self.assertIn("inside the source tree", err)
        self.assertFalse((inside / "arena").exists())

    def test_two_runs_agree(self):
        self.assertEqual(self.advise()[1][:-1], self.advise()[1][:-1])

    def test_show(self):
        plain, shown = self.advise()[1], self.advise("--show")[1]
        self.assertNotRegex("\n".join(plain), "name2|1500")
        self.assertTrue(shown[0].endswith("; own score 1500"))
        self.assertIn("[name22]", shown[3])


def tried(won, *results, anchor_ok=True):
    return {"won": won, "anchor_ok": anchor_ok, "results": list(results)}


def shown(*options, pick=None, made=None, earned=0, played=True, login_before=True, attacked=False):
    return {"played": played, "login_before": login_before, "options": list(options), "pick": pick, "made": made,
            "earned": earned, "attacked": attacked}


class BacktestLines(unittest.TestCase):
    def test_the_eight_lines(self):
        attacks = [tried(True, *[1] * 10), tried(False, *[1] * 10), tried(True, *[1, 0] * 5, anchor_ok=False)]
        lists = [shown(opt(1, win=20, loss=0, p=0.0), opt(2, p=0.9, placements=[("a", 0.9), ("b", 1.0)]),
                       opt(3, reason="robot"), pick=2, made=2, earned=10),
                 shown(played=False, login_before=False)]
        self.assertEqual(aa.backtest_lines(5, 6, attacks, lists, 10), [
            "score rule: 5 of 6 recorded score changes",
            "own attacks with a recorded result: 3 (2 won); replayed on their own seed to the recorded result: 2 of 3",
            "held-out seeds: 10 a battle, 60 battles, 0 host errors",
            "predicted favourite won 2 of 3 (always-win guess: 2 of 3)",
            "sure calls: 2, right 1; contested: 1, won 1, expected 0.5",
            "captured lists: 2, played 1 (3 opponents: 2 simulated, 1 not); login before the list 1 of 2",
            "points: earned +10; picks made expected +8.0; advised picks expected +8.0; advised pick was the pick made "
            "in 1 of 1",
            "advised position: 1st 0, 2nd 1, 3rd 0",
            "lists left out of the points: 1 (no own score or login: 1)"])

    def test_nothing_is_zeros(self):
        got = aa.backtest_lines(0, 0, [], [], 10)
        self.assertEqual(len(got), 8)
        self.assertEqual(got[2:5], ["held-out seeds: 10 a battle, 0 battles, 0 host errors",
                                    "predicted favourite won 0 of 0 (always-win guess: 0 of 0)",
                                    "sure calls: 0, right 0; contested: 0, won 0, expected 0.0"])
        self.assertEqual(got[6], "points: earned +0; picks made expected +0.0; advised picks expected +0.0; advised "
                                 "pick was the pick made in 0 of 0")

    def test_one_half_is_a_predicted_win(self):
        self.assertIn("won 1 of 1", aa.backtest_lines(0, 0, [tried(True, 1, 0)], [], 2)[3])
        self.assertIn("won 0 of 1", aa.backtest_lines(0, 0, [tried(False, 1, 0)], [], 2)[3])

    def test_an_attack_with_no_played_seed(self):
        for won in (True, False):
            got = aa.backtest_lines(0, 0, [tried(won, None, None)], [], 2)
            self.assertIn("2 battles, 2 host errors", got[2])
            self.assertIn("won 0 of 1", got[3])
            self.assertIn("sure calls: 0, right 0; contested: 0", got[4])

    def test_a_pick_made_that_was_not_simulated(self):
        got = aa.backtest_lines(0, 0, [], [shown(opt(1, reason="robot"), opt(2, win=12, loss=-8), pick=2, made=1,
                                                 earned=-3)], 10)
        self.assertEqual(got[6], "points: earned -3; picks made expected +0.0; advised picks expected +12.0; advised "
                                 "pick was the pick made in 0 of 1")
        self.assertEqual(got[8:], ["picks made that could not be simulated: 1"])

    def test_a_list_with_no_pick_made_is_left_out_of_the_points(self):
        got = aa.backtest_lines(0, 0, [], [shown(opt(1), pick=1)], 10)
        self.assertIn("advised picks expected +0.0; advised pick was the pick made in 0 of 0", got[6])
        self.assertEqual(got[7:], ["advised position: 1st 1, 2nd 0, 3rd 0",
                                   "lists left out of the points: 1 (no attack recorded: 1)"])

    def test_why_lists_are_left_out_and_re_reads(self):
        lists = [shown(opt(1), pick=1), shown(opt(1), pick=1, attacked=True), shown(opt(1), pick=1, attacked=True),
                 shown(played=False, attacked=True), shown(opt(1), pick=1, made=1, attacked=True)]
        self.assertEqual(aa.backtest_lines(0, 0, [], lists, 10, rereads=2)[8:], [
            "lists left out of the points: 4 (no attack recorded: 1, no own score or login: 1, the attack matches no "
            "listed user (a robot or unknown): 2)",
            "re-reads of an open list, counted once: 2"])


class Backtest(Fake):
    """Two challenges (a win at the second position of the first list, a loss at the first of the second list) and one
    own attack of the history. The message of a recorded battle is `own<seed>`, won by its seed."""
    OWN = {101: VICTORY, 102: DEFEAT, 103: VICTORY}

    def setUp(self):
        super().setUp()
        self.wins = lambda msg, seed: int(self.OWN[int(msg[3:])] == VICTORY) if msg.startswith("own") else 1
        p = mock.patch("tools.replay_battles.battle_msg",
                       lambda cls, data, out: N(SerializeToString=lambda: f"own{data.seed}".encode()))
        p.start()
        self.addCleanup(p.stop)

    def data(self, seed):
        return N(seed=seed, ListFields=lambda: [])

    def ev(self, **kw):
        base = dict(
            panels=[panel(NOON - 1000)], logins=[login(NOON - 5 * 60000)],
            lists=[listing(NOON, entry(21), entry(22)), listing(NOON + 100, entry(23), entry(24))],
            attacks=[attack(NOON + 50, uid=22, data=self.data(101)),
                     attack(NOON + 150, uid=23, data=self.data(102), result=DEFEAT, change=LOSS)],
            history=[ae.Past(1, FOE, "b", True, True, WIN), ae.Past(2, FOE, "d", False, True, WIN),
                     ae.Past(3, FOE, "gone", True, True, WIN)],
            records={"b": (self.data(103), N(result=VICTORY)), "d": (self.data(104), N(result=VICTORY))})
        return events(**{**base, **kw})

    def backtest(self, *argv, ev=None, **kw):
        return self.run_main(*(argv or (str(self.dir),)), "--backtest", ev=ev or self.ev(), **kw)

    def test_complete(self):
        code, out, err = self.backtest()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, [
            "score rule: 5 of 5 recorded score changes",
            "own attacks with a recorded result: 3 (2 won); replayed on their own seed to the recorded result: 3 of 3",
            "held-out seeds: 10 a battle, 70 battles, 0 host errors",
            "predicted favourite won 3 of 3 (always-win guess: 2 of 3)",
            "sure calls: 3, right 3; contested: 0, won 0, expected 0.0",
            "captured lists: 2, played 2 (4 opponents: 4 simulated, 0 not); login before the list 2 of 2",
            "points: earned +0; picks made expected +20.0; advised picks expected +20.0; advised pick was the pick made "
            "in 1 of 2",
            "advised position: 1st 2, 2nd 0, 3rd 0"])
        doc = json.loads(next((self.work / "arena" / "results").glob("backtest-*.json")).read_text(encoding="utf-8"))
        self.assertEqual((len(doc["attacks"]), len(doc["lists"]), doc["lines"]), (3, 2, out))
        self.assertEqual([a["own seed"] for a in doc["attacks"]], [101, 102, 103])

    def test_seeds(self):
        gone = arena_odds.seed_block(0, 3)    # recorded seeds that the scheme would play first
        self.OWN = {gone[0]: VICTORY, gone[1]: VICTORY}
        self.prepared = {21: ("sub-high", "sub-low")}
        ev = self.ev(attacks=[attack(NOON + 50, uid=22, data=self.data(gone[0]))],
                     records={"b": (self.data(gone[1]), N(result=VICTORY)), "d": (self.data(gone[2]), N(result=DEFEAT))})
        self.assertEqual(self.backtest(ev=ev)[0], 0)
        self.assertEqual([s for _, s in self.played[:2]], [[gone[0]], [gone[1]]])
        held = self.played[2:]
        self.assertFalse(set(gone) & {s for _, block in held for s in block})
        blocks = dict(held)
        self.assertEqual(blocks[b"21:sub-high"], blocks[b"21:sub-low"])
        self.assertEqual(len({s for block in blocks.values() for s in block}), 60)    # 2 attacks and 4 entries, apart

    def test_a_challenge_that_is_also_in_the_history_counts_once(self):
        ev = self.ev()
        for seed, n in ((101, 2), (103, 3)):    # the history's record is the first challenge, or another battle
            self.OWN = {**self.OWN, seed: VICTORY}
            got = self.backtest(ev=ev._replace(records={**ev.records, "b": (self.data(seed), N(result=VICTORY))}))[1]
            self.assertEqual(got[0], f"score rule: {n + 2} of {n + 2} recorded score changes")
            self.assertTrue(got[1].startswith(f"own attacks with a recorded result: {n} ("))

    def test_an_attack_on_a_robot_is_named(self):
        ev = self.ev(lists=[listing(NOON, entry(21), entry(22)), listing(NOON + 100, entry(23), robot_entry())])
        ev = ev._replace(attacks=[ev.attacks[0], ev.attacks[1]._replace(oppo_uid=0)])
        self.prepared = {"robot": "robot"}
        code, out, _ = self.backtest(ev=ev)
        self.assertEqual(code, 0)
        self.assertIn("in 0 of 1", out[6])
        self.assertEqual(out[8:], ["lists left out of the points: 1 (the attack matches no listed user (a robot or "
                                   "unknown): 1)"])

    def test_a_re_read_of_an_open_list(self):
        ev = self.ev()
        again = ev.lists[0]._replace(ms=NOON + 10, tickets=None, resets=None)
        code, out, _ = self.backtest(ev=ev._replace(lists=[ev.lists[0], again, ev.lists[1]]))
        self.assertEqual(code, 0)
        self.assertEqual(out[8:], ["re-reads of an open list, counted once: 1"])
        self.assertEqual(out[:8], self.backtest()[1])

    def test_an_anchor_that_disagrees(self):
        self.wins = lambda msg, seed: 1
        code, out, _ = self.backtest()
        self.assertEqual(code, 1)
        self.assertIn("recorded result: 2 of 3", out[1])
        self.assertEqual(len(out), 8)

    def test_a_score_mismatch(self):
        code, out, _ = self.backtest(ev=self.ev(history=[ae.Past(1, FOE, "b", True, False, WIN)]))
        self.assertEqual((code, out[0]), (1, "score rule: 2 of 3 recorded score changes"))

    def test_a_host_error(self):
        ok, bad = self.wins, arena_odds.seed_block(3, 10)[0]    # the first seed of the first entry
        self.wins = lambda msg, seed: None if seed == bad else ok(msg, seed)
        code, out, _ = self.backtest()
        self.assertEqual(code, 1)
        self.assertIn("70 battles, 1 host errors", out[2])

    def test_a_list_that_cannot_be_played(self):
        for lacks in ("panels", "logins"):
            self.played = []
            code, out, _ = self.backtest(ev=self.ev(**{lacks: [], "attacks": []}))
            self.assertEqual(code, 0)
            self.assertIn("captured lists: 2, played 0 (0 opponents", out[5])
            self.assertEqual(len(self.played), 2)    # the history's attack, on its own seed and on held-out seeds

    def test_reasons_are_counted_by_name(self):
        self.prepared = {21: "multi-team", 24: "multi-team"}
        self.assertIn("2 simulated, 2 not", self.backtest()[1][5])
        doc = json.loads(next((self.work / "arena" / "results").glob("backtest-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(doc["not simulated"], {"multi-team": 2})

    def test_two_accounts(self):
        self.assertEqual(self.backtest(account=arena.accounts.registry.AccountError("2 accounts found"))[0], 2)

    def test_nothing_to_back_test(self):
        code, out, err = self.backtest(ev=events())
        self.assertEqual((code, out), (1, []))
        self.assertIn("nothing to back-test in the folders", err)

    def test_folders(self):
        for d in ("captures/streams/s1", "arena/sessions/f1"):
            (self.work / d).mkdir(parents=True)
        for argv, want in (((), ["s1", "f1"]), ((str(self.dir),), ["a"])):
            with mock.patch.object(aa, "backtest", side_effect=lambda args: seen.append(aa.setup(args)) or 0):
                seen = []
                self.run_main(*argv, "--backtest", ev=self.ev())
            self.assertEqual([d.name for d in seen[0].dirs], want)


class Real(unittest.TestCase):
    """On the captures, with the results folder redirected to a temporary one."""

    def advise(self, *argv):
        from gamelab.sim import host
        from tools import capture_coverage
        work = capture_coverage.main_work()
        if capture_coverage.work_key(work) is None:
            self.skipTest("needs the request key in WORK/keys")
        folders, _ = real_captures.named("test_arena")  # the same captures as tests/test_arena.py
        if not folders:
            self.skipTest(real_captures.needs("test_arena"))
        with hot_update_pack():
            if not host.available():
                self.skipTest("needs the decoded hot-update pack (tools.decode_pkg)")
            if "acct1" not in arena.accounts.registry.load():
                self.skipTest("needs the registered account acct1")
            out, err = io.StringIO(), io.StringIO()
            with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err), \
                    mock.patch.object(aa, "ensure_outside_repo", lambda p: Path(t)):
                code = arena.main(["advise", *(str(folders[-1]) if a == "DIR" else a for a in argv),
                                   "--acct", "acct1", "--workers", "1"])
        for lacks in ("no opponent list in the folders", "no own score before the list", "no login (Dn_User)",
                      "nothing to back-test in the folders"):
            if lacks in err.getvalue():
                self.skipTest(f"the captures do not hold what the test needs: {lacks}")
        return code, out.getvalue().splitlines()

    def test_a_listed_arena_capture(self):
        code, out = self.advise("DIR", "--seeds", "2")
        self.assertEqual(code, 0, out)
        self.assertTrue(any(re.match(r"attack \d", line) for line in out), out)

    def test_the_back_test(self):
        """Properties of any captures: the lines are there, the score rule and every replay hold, n of n."""
        code, out = self.advise("--backtest", "--seeds", "1")
        for line, start in zip(out[:8], ("score rule: ", "own attacks with a recorded result: ", "held-out seeds: ",
                                         "predicted favourite won ", "sure calls: ", "captured lists: ", "points: ",
                                         "advised position: "), strict=True):
            self.assertTrue(line.startswith(start), line)
        ok, every = map(int, re.fullmatch(r"score rule: (\d+) of (\d+) recorded score changes", out[0]).groups())
        self.assertEqual(ok, every)
        n, replayed, of = map(int, re.search(r"result: (\d+) \(.*result: (\d+) of (\d+)$", out[1]).groups())
        self.assertEqual((replayed, of), (n, n))
        if not every or not n:
            self.skipTest("needs a recorded own attack")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
