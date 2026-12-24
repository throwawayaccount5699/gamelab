"""OPT-48: the reader of the arena messages and its counts, on invented messages, and the census on the real captures
(skips without the work folder, its key, the hot-update pack, the arena captures or the registered account)."""
import contextlib
import io
import itertools
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from tests import real_captures
from tests.pack_state import hot_update_pack
from tools import arena, arena_events as ae

ME, FOE, FOE2 = 7, 21, 22
OTHER = 555000222  # the uid of the other registered account
VICTORY, DEFEAT, ATK, DEF = 1, 2, 1, 2


class Pool:
    """The three enum lookups `read` makes."""
    ENUMS = {"enumx.BattleSide": {"BattleSide_Atk": N(number=ATK)},
             "enumx.BattleResult": {"BattleResult_Victory": N(number=VICTORY)}}

    def FindEnumTypeByName(self, name):
        return N(values_by_name=self.ENUMS[name])


class Body(N):
    """A message with one `oneof`: `Body("user", x)` has `.user` and answers WhichOneof."""

    def __init__(self, name, value, **more):
        super().__init__(**({name: value} if name else {}), **more)
        self._name = name

    def WhichOneof(self, _):
        return self._name


class Bytes:
    def __init__(self, data):
        self.data = data

    def SerializeToString(self):
        return self.data


SEEDS = itertools.count(1000)


def btdata(*fields, seed=None):
    """A BtData with these fields set; a new seed unless given: the seed names the battle."""
    return N(seed=next(SEEDS) if seed is None else seed, ListFields=lambda: [(N(name=f), 1) for f in fields])


def seven(seed=None):
    return btdata("mode", "seed", "groupID", "self", "oppo", "stdLvID", "realUID", seed=seed)


def change(own, new, other, other_new):
    return N(selfOldScore=own, selfNewScore=new, oppoOldScore=other, oppoNewScore=other_new)


WIN, LOSS = change(1500, 1510, 1500, 1490), change(1500, 1490, 1500, 1510)


def user_entry(uid, score=1500, group=3, formations=1):
    return Body("user", N(btUser=N(uid=uid), score=score, battleGroup=group, formations=[0] * formations))


def robot_entry():
    return Body("robot", N(robotID=1, score=1300))


def panel(ms, score=1500, tickets=5, buffs=0, order=0, folder="a"):
    return ae.Panel(ms, order, folder, score, tickets, buffs)


def listing(ms, *oppos, tickets=4, resets=5, order=0, folder="a"):
    return ae.Listing(ms, order, folder, list(oppos), tickets, resets)


def attack(ms, uid=FOE, team=None, data=None, result=VICTORY, change=WIN, order=0, folder="a"):
    return ae.Attack(ms, order, folder, uid, team, data or seven(), N(result=result), change)


def login(ms, uid=ME, order=0, **more):
    return ae.Login(ms, order, "a", N(uid=uid, **more))


def events(**kw):
    return ae.Events(*(kw.get(f, {} if f == "records" else []) for f in ae.Events._fields))


class Read(unittest.TestCase):
    """`read` on fake decoded messages, one list per stream file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.streams = Path(tmp.name), {}

    def stream(self, name, *messages):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.touch()
        self.streams[path] = messages

    def read(self, *folders):
        with mock.patch("tools.lineup._messages", side_effect=lambda p, pool, key, t: self.streams[p]), \
                mock.patch("tools.lineup._find", side_effect=lambda m, t: m.users), \
                mock.patch("tools.replay_battles.find_battles", side_effect=lambda m: iter(m.battles)):
            return ae.read([self.root / f for f in folders], Pool(), b"")

    @staticmethod
    def dn(ms, name=None, value=None, seq=0, users=(), battles=(), module="localArena"):
        return Body(module, Body(name, value), svrMs=ms, cliSeq=seq, users=users, battles=battles,
                    DESCRIPTOR=N(full_name="cs.Dn"))

    @staticmethod
    def up(seq, uid, team):
        return Body("localArena", Body("challenge", N(battle=N(arg=N(LocalArenaArg=N(oppoUid=uid)),
                                                               fields=[N(self=team)]))), cliSeq=seq)

    @staticmethod
    def battle(result=VICTORY):
        return N(reply=N(data="data", output=N(result=result)), scoreChange=WIN)

    @staticmethod
    def past(battle_id, ts, uid=FOE, side=ATK, rslt=VICTORY):
        return N(battleID=battle_id, ts=ts, oppoUid=uid, side=side, rslt=rslt, scoreChange=WIN)

    def test_panel_list_and_buy(self):
        self.stream("a/1_dn.bin",
                    self.dn(30, "buyTickets", N(ticketCnt=6)),
                    self.dn(10, "openPanel", N(score=1500, ticketCnt=5, buff=N(buffIDs=[1, 2]))),
                    self.dn(20, "refreshOppo", N(oppos=("x", "y"), ticketCnt=4, refreshCnt=5)),
                    self.dn(40, "giveUpOppo", N()))
        ev, a = self.read("a"), self.root / "a"
        self.assertEqual(ev.panels, [ae.Panel(10, 2, a, 1500, 5, 2)])
        self.assertEqual(ev.lists, [ae.Listing(20, 3, a, ["x", "y"], 4, 5)])
        self.assertEqual(ev.buys, [ae.Buy(30, 1, a, 6)])

    def test_query_oppo_has_no_counts(self):
        self.stream("a/1_dn.bin", self.dn(1, "queryOppo", N(oppos=["x"])))
        li, = self.read("a").lists
        self.assertEqual((li.oppos, li.tickets, li.resets), (["x"], None, None))

    def test_challenge_with_and_without_its_request(self):
        self.stream("a/1_up.bin", self.up(8, FOE, "team"), Body("stage", N(), cliSeq=9))
        self.stream("a/1_dn.bin", self.dn(1, "challenge", self.battle(), seq=8),
                    self.dn(2, "challenge", self.battle(DEFEAT), seq=9))
        one, two = self.read("a").attacks
        self.assertEqual((one.oppo_uid, one.team, one.data, one.output.result, one.change),
                         (FOE, "team", "data", VICTORY, WIN))
        self.assertEqual((two.oppo_uid, two.team, two.output.result), (None, None, DEFEAT))

    def test_missing_up_file(self):
        self.stream("a/1_dn.bin", self.dn(1, "challenge", self.battle(), seq=8))
        self.assertIsNone(self.read("a").attacks[0].oppo_uid)

    def test_history_is_kept_once(self):
        nameless = self.past("", 5, side=DEF, rslt=DEFEAT)
        self.stream("a/1_dn.bin",
                    self.dn(1, "queryHis", N(hisList=[self.past("b1", 9), nameless])),
                    self.dn(2, "queryHis", N(hisList=[self.past("b1", 9), nameless, self.past("", 5, uid=FOE2)])))
        self.assertEqual([(p.ts, p.oppo_uid, p.battle_id, p.attack, p.won) for p in self.read("a").history],
                         [(5, FOE, "", False, False), (5, FOE2, "", True, True), (9, FOE, "b1", True, True)])

    def test_records(self):
        self.stream("a/1_dn.bin",
                    self.dn(1, "queryBtRecord", N(id="b1"), module="btrecord", battles=[("p", "d", "o"), ("q", 0, 0)]),
                    self.dn(2, "queryBtRecord", N(id="b2"), module="btrecord"),              # no battle in it
                    self.dn(3, "queryBtRecord", N(id=""), module="btrecord", battles=[("p", "d", "o")]))
        self.assertEqual(self.read("a").records, {"b1": ("d", "o")})

    def test_login_needs_heroes(self):
        full, bare = N(uid=ME, heroes=[1]), N(uid=ME, heroes=[])
        self.stream("a/1_dn.bin", self.dn(1, module="user", users=[bare]), self.dn(2, module="user", users=[full]))
        self.assertEqual([(x.ms, x.user) for x in self.read("a").logins], [(2, full)])

    def test_push_and_empty_reply_are_counted_and_skipped(self):
        push = N(DESCRIPTOR=N(full_name="push.Push"))
        empty = Body(None, None, DESCRIPTOR=N(full_name="cs.Dn"))
        self.stream("a/1_dn.bin", push, empty, self.dn(1, "buyTickets", N(ticketCnt=1)))
        self.assertEqual(self.read("a").buys[0].order, 3)

    def test_empty_folder(self):
        (self.root / "a").mkdir()
        self.assertEqual(self.read("a"), events())

    def test_order_runs_on_across_folders(self):
        for f in "ab":
            self.stream(f"{f}/1_dn.bin", *(self.dn(5, "buyTickets", N(ticketCnt=t)) for t in (1, 2)))
        ev = self.read("b", "a")
        self.assertEqual([(b.order, b.folder.name) for b in ev.buys], [(1, "b"), (2, "b"), (3, "a"), (4, "a")])


class Helpers(unittest.TestCase):
    def test_own_score_before(self):
        ev = events(panels=[panel(1, score=1500), panel(9, score=1700)], attacks=[attack(2)])
        self.assertEqual(ae.own_score_before(ev, 3, 0), 1510)
        self.assertEqual(ae.own_score_before(ev, 2, 0), 1500)
        self.assertIsNone(ae.own_score_before(ev, 1, 0))

    def test_same_time_goes_by_order(self):
        ev = events(panels=[panel(1, score=1500, order=1)], attacks=[attack(1, order=2)])
        self.assertEqual(ae.own_score_before(ev, 1, 3), 1510)
        self.assertEqual(ae.own_score_before(ev, 1, 2), 1500)

    def test_login_before(self):
        early, late, other = login(10), login(20), login(15, uid=FOE)
        ev = events(logins=[early, other, late])
        self.assertEqual(ae.login_before(ev, ME, 19), (early, True))
        self.assertEqual(ae.login_before(ev, ME, 20), (late, True))    # exactly at the list's time
        self.assertEqual(ae.login_before(ev, ME, 9), (early, False))   # only after: the earliest
        self.assertEqual(ae.login_before(ev, FOE2, 99), (None, False))
        self.assertEqual(ae.login_before(events(logins=[other]), ME, 99), (None, False))

    def test_entry_of(self):
        old, new = listing(1, user_entry(FOE)), listing(2, robot_entry(), user_entry(FOE))
        after = listing(9, user_entry(FOE))
        ev = events(lists=[old, new, after])
        li, pos, entry = ae.entry_of(ev, attack(5))
        self.assertIs(li, new)
        self.assertEqual((pos, entry), (2, new.oppos[1]))
        self.assertIsNone(ae.entry_of(ev, attack(5, uid=None)))
        self.assertIsNone(ae.entry_of(ev, attack(5, uid=FOE2)))
        self.assertIsNone(ae.entry_of(events(lists=[listing(1, robot_entry())]), attack(5, uid=1)))
        self.assertIsNone(ae.entry_of(events(lists=[after]), attack(5)))


class Counts(unittest.TestCase):
    def check(self, ev, uid=None, saved_team=None, **want):
        c = ae.counts(ev, VICTORY, uid, saved_team)
        self.assertEqual({k: c[k] for k in want}, want)

    def test_a_win_and_a_loss_by_the_rule(self):
        self.check(events(attacks=[attack(1), attack(2, result=DEFEAT, change=LOSS)]),
                   attacks=2, attacks_won=1, score_ok=2, score_all=2, zero_sum=2)

    def test_one_point_off(self):
        self.check(events(attacks=[attack(1, change=change(1500, 1511, 1500, 1490))]),
                   score_ok=0, score_all=1, zero_sum=0)

    def test_a_defence_is_keyed_by_its_own_result(self):
        past = [ae.Past(1, FOE, "b1", False, False, LOSS), ae.Past(2, FOE, "b2", False, True, LOSS),
                ae.Past(3, FOE, "b3", True, True, WIN)]
        self.check(events(history=past, records={"b1": (seven(), 0), "b9": (seven(), 0)}), score_ok=2, score_all=3,
                   history=3, history_attacks=1, history_defences=2, records_have=1)

    def test_a_battle_in_both_sources_counts_once(self):
        both = ae.Past(1, FOE, "b1", True, True, WIN)
        ev = events(attacks=[attack(1, data=seven(5))], history=[both], records={"b1": (seven(5), 0)})
        self.check(ev, score_ok=1, score_all=1, zero_sum=1, battles=1, both=1, unmatched=0, attacks=1, history=1)
        self.check(ev._replace(records={"b1": (seven(6), 0)}), score_ok=2, score_all=2, battles=2, both=0, unmatched=0)
        self.check(ev._replace(attacks=[attack(1, data=seven(5)), attack(1, data=seven(5), folder="b")]),
                   score_all=1, battles=1)

    def test_a_history_entry_without_a_record_is_counted_and_named(self):
        self.check(events(attacks=[attack(1)], history=[ae.Past(1, FOE, "gone", True, True, WIN)]),
                   score_ok=2, score_all=2, both=0, unmatched=1)

    def test_a_re_read_of_an_open_list_counts_once(self):
        def again(ms, *oppos):
            return listing(ms, *(oppos or (user_entry(FOE), robot_entry())), tickets=None, resets=None)
        drawn = listing(1, user_entry(FOE), robot_entry())
        self.check(events(lists=[drawn, again(2), again(3)]), lists=1, entries=2, rereads=2)
        self.check(events(lists=[again(2), again(3)]), lists=1, rereads=1)             # the draw was not captured
        self.check(events(lists=[drawn, again(2, user_entry(FOE2))]), lists=2, rereads=0)
        self.check(events(lists=[drawn, again(3)], attacks=[attack(2)]), lists=2, rereads=0)
        self.check(events(lists=[drawn, drawn._replace(ms=2)]), lists=2, rereads=0)    # a draw is never a re-read

    def test_ticket_at_the_draw(self):
        for ev, ok, every in (
            (events(panels=[panel(1, tickets=5)], lists=[listing(2, tickets=4)]), 1, 1),
            (events(buys=[ae.Buy(1, 0, "a", 1)], lists=[listing(2, tickets=0)]), 1, 1),
            (events(lists=[listing(1, tickets=3), listing(2, tickets=3)]), 0, 1),            # a reset
            (events(lists=[listing(1)]), 0, 0),
            (events(panels=[panel(1, tickets=5, folder="b")], lists=[listing(2, tickets=4)]), 0, 0),
            (events(panels=[panel(1, tickets=5)], lists=[listing(2, tickets=None, resets=None)]), 0, 0),
            (events(panels=[panel(1, tickets=5)],
                    lists=[listing(2, tickets=None, resets=None), listing(3, tickets=4)]), 1, 1),
        ):
            with self.subTest(ev=ev):
                self.check(ev, draw_ok=ok, draw_all=every)

    def test_entries(self):
        self.check(events(lists=[listing(1, user_entry(FOE), robot_entry(), user_entry(FOE2, formations=2))]),
                   lists=1, entries=3, users=2, robots=1, multi_team=1)

    def test_resets_buffs_and_extra_fields(self):
        self.check(events(lists=[listing(i, resets=r) for i, r in enumerate((5, 5, 4, None))],
                          panels=[panel(1), panel(2, buffs=1)]), resets_used=1, buff_panels=1, panels=2)
        self.check(events(attacks=[attack(1), attack(2, data=btdata("mode", "influenceID"))]),
                   extra_fields=1, battles=2)

    def test_only_a_record_the_history_names_is_an_arena_battle(self):
        more = btdata("seed", "influenceID")
        past = [ae.Past(1, FOE, "b1", True, True, WIN), ae.Past(2, FOE, "gone", True, True, WIN)]
        self.check(events(records={"other": (more, 0)}), extra_fields=0, battles=0)
        self.check(events(history=past, records={"b1": (more, 0), "other": (more, 0)}), extra_fields=1, battles=1)

    def test_scores_the_server_used(self):
        ev = events(panels=[panel(1)], lists=[listing(2, user_entry(FOE), user_entry(FOE2, score=1))],
                    attacks=[attack(3), attack(4, uid=FOE2), attack(5, uid=None)])
        self.check(ev, list_score_ok=1, list_score_all=2, own_score_ok=2, own_score_all=2)
        self.check(ev._replace(panels=[]), own_score_ok=0, own_score_all=2)

    def test_login_and_sent_team(self):
        ev = events(logins=[login(2, saved=b"t")],
                    lists=[listing(1, user_entry(FOE)), listing(3, user_entry(FOE2, group=4))],
                    attacks=[attack(2, team=Bytes(b"t")), attack(4, uid=FOE2, team=Bytes(b"t")),
                             attack(5, uid=FOE2, team=Bytes(b"other")), attack(6, uid=FOE2)])
        groups = []

        def saved(user, group):
            groups.append(group)
            return Bytes(user.saved)
        self.check(ev, ME, saved, login_before=1, login_all=2, sent_ok=1, sent_all=2)
        self.assertEqual(groups, [4, 4])
        self.check(ev, ME, lambda u, g: None, sent_ok=0, sent_all=2)
        self.check(ev, login_before=0, login_all=0, sent_ok=0, sent_all=0)

    def test_nothing_read_is_all_zeros(self):
        self.assertEqual(set(ae.counts(events(), VICTORY, ME, lambda u, g: None).values()), {0})


class Lines(unittest.TestCase):
    C = dict(panels=1, lists=2, entries=3, users=4, robots=5, multi_team=6, attacks=7, attacks_won=8, history=9,
             history_attacks=10, history_defences=11, records_have=12, score_ok=13, score_all=14, zero_sum=15,
             draw_ok=16, draw_all=17, list_score_ok=18, list_score_all=19, own_score_ok=20, own_score_all=21,
             login_before=22, login_all=23, sent_ok=24, sent_all=25, resets_used=26, buff_panels=27, extra_fields=28,
             battles=29, both=31, rereads=32, unmatched=33)
    WANT = [
        "folders read: 30 (account main)",
        "panels 1, opponent lists 2 (3 entries: 4 users, 5 robots, 6 multi-team), challenges 7, history entries 9 "
        "(10 attacks, 11 defences), records 12 of 9",
        "score rule: 13 of 14 recorded score changes",
        "the other side's change is minus the own: 15 of 14",
        "counted once: 31 battles that are a challenge and a history entry, 32 re-reads of an open list; history entries "
        "without a record, not matched: 33",
        "ticket spent at the draw: 16 of 17; list score is the one the server used: 18 of 19; own score from the "
        "panel before: 20 of 21",
        "login before the list: 22 of 23; team sent is the saved team: 24 of 25",
        "resets used: 26 of 2 lists; panels with a buff: 27 of 1; battles with a field beyond the seven: 28 of 29",
    ]

    def test_without_config(self):
        self.assertEqual(ae.census_lines(self.C, 30, "main", None), self.WANT)

    def test_with_config(self):
        config = dict(daily_tickets=1, ticket_limit=2, defence_maps=3, tiers=4, reward_equal=5, reward_rows=6,
                      elo_k=7, point_k=None, promotion_limit=8, top_rank_point=9)
        self.assertEqual(ae.census_lines(self.C, 30, "main", config), self.WANT + [
            "config: daily tickets 1, ticket limit 2, defence maps 3, tiers 4, battle reward equal for a win and a "
            "loss in 5 of 6 rows, client K parameters 7 and None"])


class Command(unittest.TestCase):
    """`tools.arena census` with the host, the key and the reader patched."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def census(self, *argv, account=("main", ME), ev=None, held=None):
        """(exit code, stdout, stderr, the patched reader). `held` {folder name: its uids}: the real `choose_account`
        runs, on two registered accounts; without it the choice is `account`."""
        choose = (mock.Mock(side_effect=account) if isinstance(account, Exception)
                  else mock.Mock(side_effect=lambda a, dirs, *r, **k: (*account, dirs)))
        if held is not None:
            choose = arena.choose_account
        mine = [] if isinstance(account, Exception) else [account[1]]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("tools.mode_smoke.use_hotupdate_pack"), \
                mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=Pool()), \
                mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"), \
                mock.patch("gamelab.server.codec.request_key", return_value=b""), \
                mock.patch.object(ae, "rules_config", return_value=None), \
                mock.patch.object(arena, "choose_account", choose), \
                mock.patch.object(arena, "login_uids", return_value=set()), \
                mock.patch.object(arena.accounts.registry, "load", return_value={"main": ME, "other": OTHER}), \
                mock.patch.object(arena.accounts, "folder_uids",
                                  side_effect=lambda d, *a, **k: (held or {}).get(Path(d).name, mine)), \
                mock.patch.object(ae, "read", return_value=ev or events()) as read, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = arena.main(["census", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue(), read

    def test_complete_rule_exits_0(self):
        code, out, _, _ = self.census(self.dir, ev=events(attacks=[attack(1)]))
        self.assertEqual(code, 0)
        self.assertIn("folders read: 1 (account main)", out)
        self.assertIn("score rule: 1 of 1 recorded score changes", out)

    def test_score_mismatch_and_no_change_exit_1(self):
        bad = events(attacks=[attack(1), attack(2, change=LOSS)])
        code, out, _, _ = self.census(self.dir, ev=bad)
        self.assertEqual(code, 1)
        self.assertIn("score rule: 1 of 2", out)
        self.assertEqual(self.census(self.dir)[0], 1)

    def test_a_dir_that_is_a_file_exits_1(self):
        path = Path(self.dir, "f")
        path.touch()
        code, _, err, read = self.census(str(path))
        self.assertEqual(code, 1)
        self.assertIn(f"not a folder: {path}", err)
        read.assert_not_called()

    def test_two_accounts_exit_2_before_a_stream_is_read(self):
        code, _, err, read = self.census(self.dir, account=arena.accounts.registry.AccountError("2 accounts found"))
        self.assertEqual(code, 2)
        self.assertEqual(err, "arena: 2 accounts found\n")
        read.assert_not_called()

    def test_no_account_exits_1(self):
        code, _, err, _ = self.census(self.dir, account=(None, None))
        self.assertEqual(code, 1)
        self.assertIn("no login (Dn_User) in the folders", err)

    def test_an_unregistered_account_prints_no_uid(self):
        _, out, _, _ = self.census(self.dir, account=(None, 555000111), ev=events(attacks=[attack(1)]))
        self.assertIn("(account not registered)", out)
        self.assertNotIn("555000111", out)

    def test_acct_twice_is_refused(self):
        code, _, err, read = self.census(self.dir, "--acct", "one", "--acct", "two")
        self.assertEqual(code, 2)
        self.assertIn("--acct given twice", err)
        read.assert_not_called()

    def folders(self, **held):
        """`census` on these folders for the account main; a won challenge is in them."""
        for d in held:
            Path(self.dir, d).mkdir()
        return self.census(*(str(Path(self.dir, d)) for d in held), "--acct", "main", held=held,
                           ev=events(attacks=[attack(1)]))

    def test_an_own_folder(self):
        code, out, err, _ = self.folders(a=[ME])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("folders read: 1 (account main)", out)

    def test_another_accounts_folder(self):
        code, out, err, read = self.folders(b=[OTHER])
        self.assertEqual((code, out, err), (2, "", f"arena: not a folder of main: {Path(self.dir, 'b')} (other)\n"))
        read.assert_not_called()

    def test_both_accounts_folders_together(self):
        code, out, err, read = self.folders(a=[ME], b=[OTHER])
        self.assertEqual((code, out, err), (2, "", f"arena: not a folder of main: {Path(self.dir, 'b')} (other)\n"))
        read.assert_not_called()

    def test_a_folder_with_no_account_evidence(self):
        code, out, err, _ = self.folders(a=[ME], c=[])
        self.assertEqual((code, err), (0, f"no account evidence, used as given: {Path(self.dir, 'c')}\n"))
        self.assertIn("folders read: 2 (account main)", out)

    def test_default_folders(self):
        for d in ("captures/streams/s1", "captures/streams/s2", "arena/sessions/f1"):
            Path(self.dir, d).mkdir(parents=True)
        Path(self.dir, "captures/streams/note.txt").touch()
        with mock.patch("tools.capture_coverage.main_work", return_value=Path(self.dir)):
            read = self.census()[3]
        self.assertEqual([p.name for p in read.call_args.args[0]], ["s1", "s2", "f1"])


class RealCensus(unittest.TestCase):
    def test_every_rule_holds_on_the_captures(self):
        from gamelab.sim import host
        from tools import capture_coverage
        work = capture_coverage.main_work()
        if capture_coverage.work_key(work) is None:
            self.skipTest("needs the request key in WORK/keys")
        if not real_captures.named("test_arena")[0]:
            self.skipTest(real_captures.needs("test_arena"))
        with hot_update_pack():
            if not host.available():
                self.skipTest("needs the decoded hot-update pack (tools.decode_pkg)")
            if "acct1" not in arena.accounts.registry.load():
                self.skipTest("needs the registered account acct1")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = arena.main(["census", "--acct", "acct1"])
        text = out.getvalue()
        rules = {label: tuple(map(int, re.search(rf"{label}: (\d+) of (\d+)", text).groups()))
                 for label in ("score rule", "minus the own", "the server used")}
        if not rules["score rule"][1]:
            self.skipTest("needs a captured arena challenge or history")
        self.assertEqual(code, 0, text)
        for label, (ok, every) in rules.items():
            self.assertEqual(ok, every, label)
        self.assertNotIn("None", text)   # every config value was read


if __name__ == "__main__":
    unittest.main()
