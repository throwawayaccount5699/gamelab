"""tools.primal (OPT-59 steps B1, B3 and B4): the Primal Lord window, attempts, pool readings, boss HP input, scorer,
back test, `show` and the `climb` command with its pet pass.

Synthetic: hand-made schemas that carry the field names the tool reads, a fake engine (`lineup._init` / `_play`), a
fake scorer for the climb, and made-up ids and numbers. One test reads the game's config (skipped without the decoded
pack) and asserts properties.
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tools import lineup, modes, primal, primal_starts, winprob


def setUpModule():
    """The fake scorers here play in this process: no worker processes (tests/test_score_pool.py has those)."""
    os.environ["GAMELAB_WORKERS"] = "1"

try:
    from lupa import lua54
except ImportError:  # a runner without lupa: the config reader's test is skipped
    lua54 = None

U32, U64, I64, MSG, BOOL = 13, 4, 3, 11, 8
ONE, MANY = 1, 3
DAY = 86400
BIG = 2 ** 62 + 4321          # above 2^53: a float would lose the last digits


def _schema():
    """A descriptor pool with the message names and fields `tools.primal` reads; every other field is left out."""
    pool = descriptor_pool.DescriptorPool()

    def add(name, package, deps, messages):
        f = descriptor_pb2.FileDescriptorProto(name=name, package=package, syntax="proto3", dependency=deps)
        for mname, fields in messages:
            m = f.message_type.add(name=mname)
            for fname, number, typ, label, *ref in fields:
                m.field.add(name=fname, number=number, type=typ, label=label,
                            **({"type_name": "." + ref[0]} if ref else {}))
        pool.Add(f)

    add("t_msg.proto", "msg", [], [
        ("CD", [("leftTimes", 2, U32, ONE), ("lastRefreshTs", 3, I64, ONE)]),
        ("UnitKeyMonster", [("teamID", 1, U32, ONE), ("waveID", 2, U32, ONE), ("waveCnt", 3, U32, ONE),
                            ("slotIdx", 4, U32, ONE)]),
        ("UnitKey", [("monster", 4, MSG, ONE, "msg.UnitKeyMonster")]),
        ("UnitDyn", [("hpLeft", 2, I64, ONE), ("hpMax", 3, U64, ONE)]),
        ("BtUnitDynSet", [("unitKey", 1, MSG, ONE, "msg.UnitKey"), ("dyn", 2, MSG, ONE, "msg.UnitDyn")]),
        ("BtOppo", [("dyns", 1, MSG, MANY, "msg.BtUnitDynSet")]),
        ("BtPlayer", [("uid", 1, I64, ONE)]),
        ("BtSide", [("players", 1, MSG, MANY, "msg.BtPlayer")]),
        ("BtData", [("mode", 1, U32, ONE), ("seed", 2, U32, ONE), ("groupID", 3, U32, ONE),
                    ("attrRuleID", 4, U32, ONE), ("self", 5, MSG, ONE, "msg.BtSide"),
                    ("oppo", 6, MSG, ONE, "msg.BtOppo")])])
    add("t_common.proto", "cs_common", ["t_msg.proto"], [
        ("MegaBossInfo", [("bossID", 1, U32, ONE), ("hp", 2, I64, ONE), ("state", 6, U32, ONE)]),
        ("Dn_MegaBoss", [("bosses", 1, MSG, MANY, "cs_common.MegaBossInfo"), ("battleCD", 2, MSG, ONE, "msg.CD")])])
    add("t_mega.proto", "mega_boss", ["t_msg.proto", "t_common.proto"], [
        ("BossHp", [("bossID", 1, U32, ONE), ("hp", 2, I64, ONE), ("isDead", 3, BOOL, ONE)]),
        ("Dn_LoadBossHp", [("bosses", 1, MSG, MANY, "mega_boss.BossHp")]),
        ("Dn_OpenPanel", [("bossID", 1, U32, ONE), ("hp", 2, I64, ONE), ("killedTs", 5, I64, ONE),
                          ("battleCD", 6, MSG, ONE, "msg.CD")]),
        ("Dn_Union", [("openPanel", 1, MSG, ONE, "mega_boss.Dn_OpenPanel"),
                      ("loadBossHp", 3, MSG, ONE, "mega_boss.Dn_LoadBossHp")]),
        ("Push", [("login", 1, MSG, ONE, "cs_common.Dn_MegaBoss")])])
    add("t_cs.proto", "cs", ["t_mega.proto"], [
        ("Other", [("x", 1, U32, ONE)]),
        ("Dn", [("svrMs", 3, I64, ONE), ("other", 4, MSG, ONE, "cs.Other"),
                ("megaBoss", 5, MSG, ONE, "mega_boss.Dn_Union")])])
    add("t_push.proto", "push", ["t_mega.proto"], [("Push", [("megaBoss", 23, MSG, ONE, "mega_boss.Push")])])
    return {n: message_factory.GetMessageClass(pool.FindMessageTypeByName(n))
            for n in ("msg.BtData", "cs.Dn", "push.Push")}


CLS = _schema()
BACK_TEST = primal.back_test     # the function itself: one test patches the module's name


def bt_data(uid=5, mode=36, group=700, seed=11, rule=1, hp=None, hp_max=1000, wave=7001):
    """A hand-made BtData of an own battle; `hp` writes the boss entry as the server does."""
    d = CLS["msg.BtData"](mode=mode, seed=seed, groupID=group, attrRuleID=rule)
    d.self.players.add(uid=uid)
    if hp is not None:
        primal.boss_dyn(d, wave, hp, hp_max)
    return d


class OpenBoss(unittest.TestCase):
    ROWS = {900: (7, 10, 22), 901: (8, 30, 40)}     # schedule: (boss, ActiveDays, DebriefDays), made up
    T0 = 1_000_000 * DAY

    def test_one_open_boss(self):
        got = primal.open_boss(self.ROWS, {900: (self.T0, 0), 901: (self.T0, 0)}, self.T0 + 15 * DAY)
        self.assertEqual(got, (7, 900, self.T0 + 10 * DAY, self.T0 + 22 * DAY))

    def test_none_open_names_boss_option(self):
        with self.assertRaisesRegex(ValueError, "--boss"):
            primal.open_boss(self.ROWS, {900: (self.T0, 0), 901: (self.T0, 0)}, self.T0 + 25 * DAY)
        with self.assertRaisesRegex(ValueError, "--boss"):
            primal.open_boss(self.ROWS, {}, self.T0)

    def test_two_open_is_refused(self):
        rows = {900: (7, 10, 22), 901: (8, 12, 40)}
        with self.assertRaisesRegex(ValueError, "more than one"):
            primal.open_boss(rows, {900: (self.T0, 0), 901: (self.T0, 0)}, self.T0 + 15 * DAY)

    def test_start_is_open_and_end_is_closed(self):
        entries = {900: (self.T0, 0)}
        self.assertEqual(primal.open_boss(self.ROWS, entries, self.T0 + 10 * DAY)[0], 7)
        self.assertEqual(primal.open_boss(self.ROWS, entries, self.T0 + 22 * DAY - 1)[0], 7)
        for when in (self.T0 + 10 * DAY - 1, self.T0 + 22 * DAY):
            with self.assertRaises(ValueError):
                primal.open_boss(self.ROWS, entries, when)

    def test_a_schedule_with_no_login_entry_is_ignored(self):
        # both rows would be open on day 35 of their own entry; only 901 has one
        rows = {900: (7, 30, 40), 901: (8, 30, 40)}
        self.assertEqual(primal.open_boss(rows, {901: (self.T0, 0)}, self.T0 + 35 * DAY)[:2], (8, 901))

    def test_close_ts_zero_and_nonzero_do_not_decide(self):
        when = self.T0 + 15 * DAY
        self.assertEqual(primal.open_boss(self.ROWS, {900: (self.T0, 0)}, when)[0], 7)
        self.assertEqual(primal.open_boss(self.ROWS, {900: (self.T0, self.T0 + DAY)}, when)[0], 7)

    def test_boss_window_of_a_named_boss(self):
        entries = {900: (self.T0, 0)}
        self.assertEqual(primal.boss_window(self.ROWS, entries, 7), (900, self.T0 + 10 * DAY, self.T0 + 22 * DAY))
        self.assertIsNone(primal.boss_window(self.ROWS, entries, 8))


class Attempts(unittest.TestCase):
    D = 20_000 * DAY               # 00:00 UTC of a made-up day
    END = D + 7 * DAY              # the window ends 7 days later, at 00:00 UTC

    def test_stamp_today_takes_what_is_left(self):
        when = self.D + 3600
        for left in (2, 1, 0):
            self.assertEqual(primal.attempts(left, self.D, when, self.END, 3), (left, left + 18))

    def test_stamp_of_an_earlier_day_gives_the_full_count(self):
        self.assertEqual(primal.attempts(0, self.D - 4 * DAY, self.D + 3600, self.END, 3), (3, 21))
        self.assertEqual(primal.attempts(2, self.D - 1, self.D, self.END, 3), (3, 21))

    def test_when_on_the_last_day(self):
        last = self.END - DAY
        self.assertEqual(primal.attempts(1, last, last + 60, self.END, 3), (1, 1))
        self.assertEqual(primal.attempts(1, last - DAY, self.END - 1, self.END, 3), (3, 3))

    def test_when_after_the_end(self):
        self.assertEqual(primal.attempts(3, self.D, self.END, self.END, 3), (0, 0))
        self.assertEqual(primal.attempts(3, self.D, self.END + 5 * DAY, self.END, 3), (0, 0))

    def test_an_end_inside_a_day_counts_that_day(self):
        self.assertEqual(primal.attempts(3, self.D, self.D + 60, self.D + DAY + 1, 3), (3, 6))


def row(kind, boss, hp, ms=None, before=None, after=None, dead=False, left=None, stamp=None, d="cap"):
    return {"kind": kind, "boss": boss, "hp": hp, "state": None, "dead": dead, "left": left, "stamp": stamp,
            "ms": ms, "before": before, "after": after, "dir": d}


class NewestReading(unittest.TestCase):
    def test_three_kinds_mixed_newest_wins(self):
        rows = [row("panel", 7, 900, ms=3000), row("login", 7, 800, before=5000), row("hp", 7, 850, ms=4000)]
        got = primal.newest_reading(rows, 7)
        self.assertEqual((got["kind"], got["hp"], got["ms"]), ("login", 800, 5000))
        rows.append(row("hp", 7, 790, ms=6000))
        self.assertEqual(primal.newest_reading(rows, 7)["hp"], 790)

    def test_a_tie_takes_the_later_read(self):
        rows = [row("hp", 7, 500, ms=4000), row("panel", 7, 499, ms=4000)]
        self.assertEqual(primal.newest_reading(rows, 7)["hp"], 499)
        self.assertEqual(primal.newest_reading(rows[::-1], 7)["hp"], 500)

    def test_a_reading_of_another_boss_is_ignored(self):
        rows = [row("hp", 7, 500, ms=1000), row("hp", 8, 1, ms=9000)]
        self.assertEqual(primal.newest_reading(rows, 7)["hp"], 500)

    def test_no_reading_gives_none(self):
        self.assertIsNone(primal.newest_reading([], 7))
        self.assertIsNone(primal.newest_reading([row("hp", 8, 1, ms=9000)], 7))

    def test_a_push_before_any_reply_takes_the_next_replys_time(self):
        early = row("login", 7, 600, after=7000)
        self.assertEqual(primal.reading_time(early), 7000)
        self.assertEqual(primal.newest_reading([row("hp", 7, 650, ms=6000), early], 7)["hp"], 600)
        self.assertEqual(primal.reading_time(row("login", 7, 600, before=2000, after=7000)), 2000)
        self.assertEqual(primal.reading_time(row("login", 7, 600)), 0)        # a stream with no timed reply

    def test_a_dead_reading_keeps_dead(self):
        got = primal.newest_reading([row("hp", 7, 10, ms=1000), row("panel", 7, 0, ms=2000, dead=True)], 7)
        self.assertTrue(got["dead"])
        with self.assertRaisesRegex(ValueError, "dead boss"):
            primal.pool_input(got, 1000)

    def test_the_counter_comes_from_the_newest_reading_that_has_one(self):
        rows = [row("panel", 7, 900, ms=3000, left=2, stamp=50), row("hp", 7, 850, ms=4000)]
        self.assertEqual(primal.newest_reading(rows, 7)["kind"], "hp")
        got = primal.newest_reading(rows, 7, counter=True)
        self.assertEqual((got["kind"], got["left"], got["stamp"]), ("panel", 2, 50))


class Readings(unittest.TestCase):
    """`readings` on hand-made messages: the three kinds, and the time a push takes from the replies around it."""

    def read(self, streams):
        with tempfile.TemporaryDirectory() as t:
            for name in streams:
                (Path(t) / name).write_bytes(b"")
            with mock.patch.object(lineup, "_messages", side_effect=lambda dn, pool, key, typ: streams[Path(dn).name]):
                return primal.readings([t], None, None)

    def reply(self, ms, **body):
        m = CLS["cs.Dn"](svrMs=ms)
        if "panel" in body:
            boss, hp, killed, left, stamp = body["panel"]
            p = m.megaBoss.openPanel
            p.bossID, p.hp, p.killedTs = boss, hp, killed
            p.battleCD.leftTimes, p.battleCD.lastRefreshTs = left, stamp
        elif "hp" in body:
            for boss, hp, dead in body["hp"]:
                m.megaBoss.loadBossHp.bosses.add(bossID=boss, hp=hp, isDead=dead)
        else:
            m.other.x = 1
        return m

    def push(self, bosses, left=3, stamp=77):
        m = CLS["push.Push"]()
        for boss, hp, state in bosses:
            m.megaBoss.login.bosses.add(bossID=boss, hp=hp, state=state)
        m.megaBoss.login.battleCD.leftTimes, m.megaBoss.login.battleCD.lastRefreshTs = left, stamp
        return m

    def test_three_kinds_and_their_fields(self):
        rows = self.read({"000_dn.bin": [
            self.reply(1000), self.push([(6, 0, 3), (7, BIG, 2)]), self.reply(2000, hp=[(7, 880, False), (6, 0, True)]),
            self.reply(3000, panel=(7, 870, 0, 1, 99)), self.reply(4000, panel=(6, 0, 55, 0, 99))]})
        self.assertEqual([(r["kind"], r["boss"], r["hp"], r["dead"]) for r in rows], [
            ("login", 6, 0, True), ("login", 7, BIG, False), ("hp", 7, 880, False), ("hp", 6, 0, True),
            ("panel", 7, 870, False), ("panel", 6, 0, True)])
        self.assertEqual([(r["left"], r["stamp"]) for r in rows],
                         [(3, 77), (3, 77), (None, None), (None, None), (1, 99), (0, 99)])
        self.assertEqual([r["state"] for r in rows[:3]], [3, 2, None])
        self.assertEqual([(r["ms"], r["before"], r["after"]) for r in rows[:3]],
                         [(None, 1000, 2000), (None, 1000, 2000), (2000, None, None)])
        self.assertEqual(primal.newest_reading(rows, 7)["hp"], 870)
        self.assertEqual(primal.newest_reading(rows, 6)["dead"], True)

    def test_a_push_before_any_reply_and_one_stream_does_not_time_another(self):
        rows = self.read({"000_dn.bin": [self.push([(7, 600, 2)]), self.reply(0), self.reply(5000), self.reply(6000)],
                          "001_dn.bin": [self.push([(7, 500, 2)])]})
        self.assertEqual([(r["before"], r["after"]) for r in rows], [(None, 5000), (None, None)])
        self.assertEqual([primal.reading_time(r) for r in rows], [5000, 0])
        self.assertEqual(primal.newest_reading(rows, 7)["hp"], 600)

    def test_pool_input_sources(self):
        rows = self.read({"000_dn.bin": [self.reply(1_700_000_000_000), self.push([(7, 400, 2)])]})
        r = primal.newest_reading(rows, 7)
        hp, share, source = primal.pool_input(r, 1000)
        self.assertEqual((hp, share), (400, 0.4))
        self.assertIn("login push in ", source)
        self.assertIn("about 2023-11-14 22:13 UTC", source)
        self.assertEqual(primal.pool_input(r, 1000, share=0.25)[::2], (250, "--pool-share"))
        self.assertEqual(primal.pool_input(r, 1000, hp_left=7)[::2], (7, "--hp-left"))
        self.assertEqual(primal.pool_input(None, 1000), (1000, 1.0, None))
        with self.assertRaisesRegex(ValueError, "--pool-share or --hp-left"):
            primal.pool_input(dict(r, hp=1001), 1000)


class BossDyn(unittest.TestCase):
    def test_the_entrys_five_numbers(self):
        d = primal.boss_dyn(bt_data(), 7001, 250, 1000)
        self.assertEqual(len(d.oppo.dyns), 1)
        e = d.oppo.dyns[0]
        k = e.unitKey.monster
        self.assertEqual((k.teamID, k.waveID, k.waveCnt, k.slotIdx), (1, 7001, 1, 1))
        self.assertEqual((e.dyn.hpLeft, e.dyn.hpMax), (250, 1000))
        self.assertEqual((d.mode, d.seed, d.groupID, d.self.players[0].uid), (36, 11, 700, 5))   # nothing else moved

    def test_an_earlier_entry_is_replaced_not_added_to(self):
        d = bt_data(hp=999, wave=1)
        d.oppo.dyns.add().dyn.hpLeft = 5
        primal.boss_dyn(d, 7002, 10, 20)
        self.assertEqual([(e.unitKey.monster.waveID, e.dyn.hpLeft, e.dyn.hpMax) for e in d.oppo.dyns], [(7002, 10, 20)])

    def test_bad_hp_raises_and_leaves_the_profile(self):
        for hp in (0, -1, 1001, 2.5, True, None):
            d = bt_data(hp=40)
            with self.assertRaises(ValueError, msg=hp):
                primal.boss_dyn(d, 7001, hp, 1000)
            self.assertEqual(d.oppo.dyns[0].dyn.hpLeft, 40)

    def test_hp_left_equal_to_hp_max_is_accepted(self):
        self.assertEqual(primal.boss_dyn(bt_data(), 7001, 1000, 1000).oppo.dyns[0].dyn.hpLeft, 1000)

    def test_values_above_2_to_53_survive_exactly(self):
        d = primal.boss_dyn(bt_data(), 7001, BIG - 1, BIG)
        back = CLS["msg.BtData"].FromString(d.SerializeToString())
        self.assertEqual((back.oppo.dyns[0].dyn.hpLeft, back.oppo.dyns[0].dyn.hpMax), (BIG - 1, BIG))
        self.assertNotEqual(int(float(BIG - 1)), BIG - 1)     # what a float would have done


class FakeHost:
    """Stands in for the host module: `run` returns one hand-written output per call from `plan` (None raises)."""

    def __init__(self):
        self.plan, self.runs = [], []

    def run(self, lua, msg, ults=None):
        self.runs.append(msg)
        r = self.plan.pop(0) if self.plan else {}
        if r is None:
            raise RuntimeError("host failure")
        return {"result": 1, "damage": 7, "battleSecs": 12.5, **r}

    def new_runtime(self):
        return object()

    def load(self, lua):
        pass


class Engine(unittest.TestCase):
    """A fake `lineup._init` / `_play` and config reads, for the scorer and the back test (made-up ids)."""
    ROSTER = {1: b"a", 2: b"b", 3: b"c"}
    OWNED = {50: 3, 51: 4}

    def setUp(self):
        self.host, self.played, self.inits = FakeHost(), [], []
        W = lineup._W
        keep = dict(W)
        self.addCleanup(lambda: (W.clear(), W.update(keep)))

        def fake_init(work, data, team, roster, ults="backstage", log=None, score="win"):
            self.inits.append((CLS["msg.BtData"].FromString(data), team, ults))
            W.update(host=self.host, lua=object(), team=team, roster=roster)

        def fake_play(task):
            self.played.append((dict(W["team"]), task))
            try:
                out = W["host"].run(W["lua"], {})
            except RuntimeError:           # the real `_play` catches a host error and gives no result
                return task[0], task[3], task[4], None, 0
            return task[0], task[3], task[4], out["result"], out["damage"]

        self.subs = {}
        self.profiled = []
        patches = [
            mock.patch.object(lineup, "_init", fake_init), mock.patch.object(lineup, "_play", fake_play),
            mock.patch.object(lineup, "use_camp_pet", lambda c, r: r == 99),
            mock.patch.object(lineup, "battle_profile",
                              lambda d, m, s: self.profiled.append((m, s)) or bt_data(mode=m, hp=1, wave=1)),
            mock.patch.object(lineup, "add_config_subs", lambda t, c, h: []),
            mock.patch.object(lineup, "clear_npc_squares", lambda t, q: []),
            mock.patch.object(lineup, "template_team", side_effect=lambda t, pets: {
                "self": {}, "pet_start": (13, 12) if pets else None, "hero_slots": [1, 2, 3], "subs": dict(self.subs)}),
            mock.patch.object(lineup, "team_pets", lambda cfg, heroes, rule, subs=(): (900, 901) if rule == 99 else ()),
            mock.patch("gamelab.sim.host.default_ults", return_value=("auto", 36)),
            mock.patch.object(modes, "hunt_fields", return_value={
                1: {"free": tuple(range(1, 14)), "npc": (), "npc_squares": (), "limits": None}}),
            mock.patch.object(modes, "default_rule", return_value=99),
            mock.patch.object(primal, "first_wave", return_value=7001)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def scorer(self, rule=1, seeds=(11,), hp=250, hp_max=1000):
        state = (object(), {}, dict(self.ROSTER), dict(self.OWNED))
        return primal.LordScorer(state, object(), 700, rule, [1, 2, 3], seeds, hp, hp_max)


class LordScorerTests(Engine):
    def test_the_task_it_sends_and_the_profile_it_starts_on(self):
        sc = self.scorer()
        self.assertEqual(sc.play(1, ((1, 2), (4, 5), 50), 11), 7)
        self.assertEqual(self.played[0][1], (0, 700, 1, (1, 2), 11, (50, 3), (4, 5)))   # std 0 first
        self.assertEqual((primal.LordScorer.MODE, self.profiled), (36, [(36, 0)]))
        data, team, ults = self.inits[0]
        self.assertEqual(len(self.inits), 1)
        self.assertEqual(ults, "auto")
        self.assertEqual([(e.unitKey.monster.waveID, e.dyn.hpLeft, e.dyn.hpMax) for e in data.oppo.dyns],
                         [(7001, 250, 1000)])                        # the boss HP is in the BtData every battle copies
        self.assertEqual(sc.boss_input, [e.SerializeToString(deterministic=True) for e in data.oppo.dyns])
        self.assertEqual((sc.last_secs, sc.battles, sc.failures), (12.5, 1, 0))

    def test_no_artifact_sends_a_zero_pair(self):
        sc = self.scorer()
        sc.play(1, ((1,), (4,), 0), 3)
        self.assertEqual(self.played[0][1][5], (0, 0))

    def test_an_artifact_not_owned_raises_before_any_battle(self):
        sc = self.scorer()
        with self.assertRaisesRegex(ValueError, "artifact 99 is not owned"):
            sc.play(1, ((1,), (4,), 99), 3)
        self.assertEqual((self.played, sc.battles), ([], 0))

    def test_a_host_failure_returns_none_and_counts(self):
        sc = self.scorer()
        self.host.plan = [None, {"damage": 9, "battleSecs": 90}]
        self.assertIsNone(sc.play(1, ((1,), (4,), 0), 3))
        self.assertEqual((sc.battles, sc.failures, sc.last_secs), (1, 1, None))
        self.assertEqual(sc.play(1, ((1,), (4,), 0), 3), 9)            # the next battle plays
        self.assertEqual((sc.battles, sc.failures, sc.last_secs), (2, 1, 90))

    def test_set_pets_changes_pet_start(self):
        sc = self.scorer(rule=99)
        self.assertEqual(sc.templates[1]["pet_start"], (13, 12))
        sc.set_pets((6, 7))
        sc.play(1, ((1,), (4,), 0), 3)
        self.assertEqual((sc.templates[1]["pet_start"], self.played[0][0]["pet_start"]), ((6, 7), (6, 7)))
        for bad in ((6, 6), (6,), (6, 7, 8)):
            with self.assertRaises(ValueError):
                sc.set_pets(bad)
        self.assertEqual(sc.templates[1]["pet_start"], (6, 7))

    def test_score_gives_one_damage_per_seed_and_none_when_one_seed_fails(self):
        sc = self.scorer(seeds=(1, 2, 3))
        self.host.plan = [{"damage": 4}, {"damage": 5}, {"damage": 6}]
        self.assertEqual(sc.score(1, ((1,), (4,), 0)), (4, 5, 6))
        self.assertEqual([t[4] for _, t in self.played], [1, 2, 3])
        self.host.plan = [{"damage": 4}, None]
        self.assertIsNone(sc.score(1, ((1,), (4,), 0)))
        self.assertEqual((sc.battles, sc.failures), (5, 1))

    def test_score_keeps_the_battle_seconds_per_seed(self):
        sc = self.scorer(seeds=(1, 2))
        self.host.plan = [{"battleSecs": 48.0}, {"battleSecs": 90}]
        sc.score(1, ((1,), (4,), 0))
        self.assertEqual(sc.score_secs, (48.0, 90))
        self.host.plan = [{"battleSecs": 48.0}, None]
        self.assertIsNone(sc.score(1, ((1,), (4,), 0)))
        self.assertIsNone(sc.score_secs)

    def test_a_rule_with_a_camp_pet_is_accepted(self):
        with self.assertRaisesRegex(ValueError, "camp pet"):       # the scorer this one replaces refuses the rule
            modes.HuntScorer((object(), {}, {}, {}), object(), 700, 0, 99, [1], (1,))
        sc = self.scorer(rule=99)
        self.assertEqual(sc.play(1, ((1, 2), (4, 5), 0), 11), 7)
        self.assertEqual(sc.pets_of([1, 2]), (900, 901))
        self.assertEqual(self.scorer(rule=1).pets_of([1, 2]), ())

    def test_the_tap_comes_back_after_the_host_was_rebuilt(self):
        sc = self.scorer()
        other = FakeHost()
        lineup._W["host"] = other                                   # as a second `lineup._init` leaves it
        other.plan = [{"damage": 3, "battleSecs": 1.5}]
        self.assertEqual(sc.play(1, ((1,), (4,), 0), 3), 3)
        self.assertIsInstance(lineup._W["host"], type(sc.tap))
        self.assertEqual(sc.last_secs, 1.5)

    def test_bad_boss_hp_stops_before_the_engine_starts(self):
        with self.assertRaises(ValueError):
            self.scorer(hp=0)
        self.assertEqual(self.inits, [])


def user(uid, heroes):
    return SimpleNamespace(uid=uid, heroes=list(heroes))


class BackTest(Engine):
    """`back_test` with fake battles: the account as of the battle comes from fake `scan_captures` rows, and the fake
    `account_state` turns a login into a roster, so the roster says which login was used."""
    TEAM = ([1, 2], {1: 4, 2: 5}, {}, [9, None], 50)
    CONF = {"bosses": {7: {"group": 700, "hp_max": 1000}, 8: {"group": 800, "hp_max": 0}}}

    def run_bt(self, battles, logins=None, templates=None, team=None):
        logins = [(1000, 1, "cap", user(5, (1, 2, 3)))] if logins is None else logins
        templates = [(900, 2, "cap", 5, "up", "data")] if templates is None else templates
        self.states = []

        def state(login, template):
            self.states.append((login[1], template[1]))
            return (object(), {}, {h: b"h" for h in login[3].heroes}, dict(self.OWNED))
        lines = []
        with mock.patch.object(primal, "own_battles", return_value=battles), \
                mock.patch.object(lineup, "scan_captures", return_value=(logins, templates, Counter())), \
                mock.patch.object(primal, "account_state", side_effect=state), \
                mock.patch.object(primal, "read_config", return_value=self.CONF), \
                mock.patch.object(modes, "recorded_team", return_value=team or self.TEAM):
            got = BACK_TEST(["cap"], None, None, object(), out=lines.append)
        return got, lines

    def battle(self, ms=2000, damage=7, rounds=1, **kw):
        kw.setdefault("hp", 250)
        return (ms, "/x/cap", 3, bt_data(**kw), SimpleNamespace(rounds=[0] * rounds, damage=damage))

    def test_equal(self):
        got, lines = self.run_bt([self.battle()])
        self.assertEqual(got, (1, 1, 1, 0, {}))
        self.assertEqual(lines, ["  cap #3 group 700: damage equal; boss HP input equal",
                                 "primal-lord: damage equal to the recorded battle: 1 of 1; boss HP input equal to the "
                                 "recorded: 1 of 1"])
        tpl, task = self.played[0]
        self.assertEqual(task, (0, 700, 1, (1, 2), 11, (50, 3), (4, 5)))    # the record's seed, group, rule, team
        self.assertEqual(tpl["pet_start"], (9, 13))     # the recorded pet square, and a square the team does not use
        self.assertEqual(self.inits[0][0].oppo.dyns[0].dyn.hpLeft, 250)     # the record's own hpLeft

    def test_a_record_with_no_rule_plays_the_modes_default(self):
        got, _ = self.run_bt([self.battle(rule=0, seed=4242)])
        self.assertEqual(got[:3], (1, 1, 1))
        self.assertEqual(self.played[0][1][:5], (0, 700, 99, (1, 2), 4242))

    def test_differs_and_exit_1(self):
        got, lines = self.run_bt([self.battle(), self.battle(damage=8)])
        self.assertEqual(got[:4], (1, 2, 2, 0))
        self.assertIn("damage differs", lines[1])
        self.assertTrue(lines[-1].startswith("primal-lord: damage equal to the recorded battle: 1 of 2;"))
        self.assertEqual(self.main_code([self.battle(damage=8)]), 1)
        self.assertEqual(self.main_code([self.battle()]), 0)
        self.assertEqual(self.main_code([]), 0)

    def test_a_battle_not_rebuilt_or_another_boss_hp_input_exits_1(self):
        self.assertEqual(self.main_code([self.battle(), self.battle(rounds=2)]), 1)
        self.assertEqual(self.main_code([self.battle(), self.battle(wave=7002)]), 1)     # damage equal, input not

    def test_an_unreadable_stream_is_counted_and_exits_1(self):
        with tempfile.TemporaryDirectory() as t:
            for d in ("good", "bad"):
                (Path(t) / d).mkdir()
                (Path(t) / d / "000_dn.bin").write_bytes(b"")
            dirs, lines = [str(Path(t) / "good"), str(Path(t) / "bad")], []
            msg = SimpleNamespace(DESCRIPTOR=SimpleNamespace(full_name="cs.Dn"), svrMs=2000, found=[
                (".megaBoss.autoBattle.reply", bt_data(hp=250), SimpleNamespace(rounds=[0], damage=7))])

            def messages(stream, pool, key, name):
                if stream.parent.name == "bad":
                    raise OSError("made up")
                return [msg]
            with mock.patch.object(lineup, "_messages", side_effect=messages), \
                    mock.patch.object(primal.replay_battles, "find_battles", side_effect=lambda m: m.found), \
                    mock.patch.object(lineup, "scan_captures", return_value=([], [], Counter())) as scan, \
                    mock.patch.object(primal, "read_config", return_value=self.CONF):
                got = BACK_TEST(dirs, None, None, object(), out=lines.append)
                with mock.patch.object(primal, "_engine", return_value=(None, None, None, object())), \
                        mock.patch.object(primal, "back_test", side_effect=lambda *a: (0, 0, 0, 0, {
                            "unreadable stream": 1})):
                    self.assertEqual(primal.main(["back-test", *dirs]), 1)
        self.assertEqual(got[4], {"unreadable stream": 1, "no login": 1})
        self.assertEqual(lines[0], "  bad 000_dn.bin: unreadable stream")
        self.assertIn("'unreadable stream': 1", lines[-1])
        self.assertEqual(scan.call_args[0][0], dirs[:1])             # the folder is not read again for logins

    def main_code(self, battles):
        with mock.patch.object(primal, "_engine", return_value=(None, None, None, object())), \
                mock.patch.object(primal, "back_test", side_effect=lambda *a: self.run_bt(battles)[0]):
            return primal.main(["back-test", "cap"])

    def test_host_failure_is_counted_and_exits_1(self):
        self.host.plan = [None]
        got, lines = self.run_bt([self.battle()])
        self.assertEqual(got, (0, 1, 1, 1, {}))
        self.assertIn("host failed", lines[0])
        self.assertIn("; host failures: 1", lines[-1])
        self.host.plan = [None]
        self.assertEqual(self.main_code([self.battle()]), 1)

    def test_no_login_when_the_login_is_only_after_the_battle(self):
        got, lines = self.run_bt([self.battle(ms=2000)], logins=[(2001, 1, "cap", user(5, (1, 2)))])
        self.assertEqual(got, (0, 0, 0, 0, {"no login": 1}))
        self.assertEqual(lines[0], "  cap #3 group 700: no login")
        self.assertTrue(lines[-1].endswith("0 of 0; not rebuilt: {'no login': 1}"))
        got, _ = self.run_bt([self.battle(uid=6)])                  # a login of another account is not this battle's
        self.assertEqual(got[4], {"no login": 1})
        self.assertEqual((self.inits, self.played), ([], []))

    def test_no_template(self):
        got, _ = self.run_bt([self.battle()], templates=[])
        self.assertEqual(got[4], {"no template": 1})
        got, _ = self.run_bt([self.battle()], templates=[(2001, 2, "cap", 5, "up", "data")])    # only a later one
        self.assertEqual(got[4], {"no template": 1})
        got, _ = self.run_bt([self.battle()], templates=[(900, 2, "cap", 6, "up", "data")])     # another account's
        self.assertEqual(got[4], {"no template": 1})

    def test_the_newest_login_at_or_before_the_battle_is_used_when_a_later_one_exists(self):
        logins = [(500, 1, "a", user(5, (1,))), (2000, 2, "b", user(5, (1, 2))), (3000, 3, "c", user(5, (1, 2, 3))),
                  (1900, 4, "d", user(6, (1, 2)))]
        templates = [(100, 5, "a", 5, "up", "old"), (1500, 6, "b", 5, "up", "new"), (2500, 7, "c", 5, "up", "later")]
        got, _ = self.run_bt([self.battle(ms=2000)], logins=logins, templates=templates)
        self.assertEqual((got[:3], self.states), ((1, 1, 1), [(2, 6)]))
        self.assertEqual(primal.account_at(logins, templates, 5, 2000), (logins[1], templates[1]))
        self.assertEqual(primal.account_at(logins, templates, 5, 499), (None, templates[0]))
        # the login of 500 lacks hero 2: a battle before the second login is refused by the roster of its own time
        got, _ = self.run_bt([self.battle(ms=1999)], logins=logins, templates=templates)
        self.assertEqual((got[4], self.states), ({"no roster hero": 1}, [(1, 6)]))

    def test_one_state_per_login_and_template(self):
        self.run_bt([self.battle(ms=2000), self.battle(ms=2001), self.battle(ms=2002)])
        self.assertEqual((self.states, len(self.inits)), ([(1, 2)], 3))

    def test_two_rounds_refuse_by_name(self):
        got, lines = self.run_bt([self.battle(rounds=2), self.battle(rounds=0)])
        self.assertEqual(got, (0, 0, 0, 0, {"rounds": 2}))
        self.assertEqual(lines[0], "  cap #3 group 700: rounds")
        self.assertEqual(self.played, [])

    def test_other_refusals_by_name(self):
        got, _ = self.run_bt([self.battle()], team=([1, 9], {1: 4, 9: 5}, {}, [None, None], 50))
        self.assertEqual(got[4], {"no roster hero": 1})
        got, _ = self.run_bt([self.battle()], team=([1, 2], {1: 4, 2: 5}, {}, [None, None], 52))
        self.assertEqual(got[4], {"no artifact level": 1})
        got, _ = self.run_bt([self.battle(group=800)])               # a boss with no max HP in the config
        self.assertEqual(got[4], {"no boss": 1})
        got, _ = self.run_bt([self.battle(group=900)])               # not a boss group
        self.assertEqual(got[4], {"no boss": 1})
        self.subs = {2: [{"slotID": 8, "unitKey": {"subordinate": {"tid": 77}}}]}
        got, _ = self.run_bt([self.battle()])
        self.assertEqual(got[4], {"no sub unit": 1})
        got, _ = self.run_bt([self.battle()], team=([1, 2], {1: 4, 2: 5}, {(2, 77): 6}, [None, None], 0))
        self.assertEqual(got[:3], (1, 1, 1))
        self.assertEqual(self.played[-1][1][5:], ((0, 0), (4, 5, 6)))   # second unit's square after the heroes'
        self.assertEqual(self.played[-1][0]["pet_start"], (13, 12))     # no recorded pet: squares the team leaves

    def test_the_boss_hp_input_is_counted_apart_from_the_damage(self):
        got, lines = self.run_bt([self.battle(wave=7002)])            # the record names another wave than the config
        self.assertEqual(got, (1, 0, 1, 0, {}))
        self.assertEqual(lines[0], "  cap #3 group 700: damage equal; boss HP input differs")
        got, _ = self.run_bt([self.battle(hp=None)])                 # no entry in the record: the full pool is played
        self.assertEqual(got[:3], (1, 0, 1))
        self.assertEqual(self.inits[-1][0].oppo.dyns[0].dyn.hpLeft, 1000)
        got, _ = self.run_bt([self.battle(hp=2000, hp_max=2000)])    # above the config's max
        self.assertEqual(got[4], {"boss HP": 1})

    def test_no_battle_reads_no_account(self):
        with mock.patch.object(lineup, "scan_captures", side_effect=AssertionError("not read")), \
                mock.patch.object(primal, "own_battles", return_value=[]):
            lines = []
            self.assertEqual(primal.back_test(["cap"], None, None, object(), out=lines.append), (0, 0, 0, 0, {}))
        self.assertEqual(lines, ["primal-lord: damage equal to the recorded battle: 0 of 0; boss HP input equal to the "
                                 "recorded: 0 of 0"])


class OwnBattles(unittest.TestCase):
    def test_a_battle_of_another_mode_a_record_and_a_push_are_not_counted(self):
        def msg(name, ms, found):
            return SimpleNamespace(DESCRIPTOR=SimpleNamespace(full_name=name), svrMs=ms, found=found)
        mine, other, record = bt_data(), bt_data(mode=14), bt_data()
        msgs = [msg("cs.Dn", 10, [(".megaBoss.autoBattle.reply", mine, "o1"), (".x", other, "o2")]),
                msg("cs.Dn", 20, [(".btrecord.queryRecord", record, "o3")]),
                msg("push.Push", 0, [(".x", bt_data(), "o4")]),
                msg("cs.Dn", 30, [])]
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "000_dn.bin").write_bytes(b"")
            (Path(t) / "000_up.bin").write_bytes(b"")
            with mock.patch.object(lineup, "_messages", return_value=msgs), \
                    mock.patch.object(primal.replay_battles, "find_battles", side_effect=lambda m: m.found):
                got = list(primal.own_battles([t], None, None))
        self.assertEqual([(ms, i, bt) for ms, _, i, _, bt in got], [(10, 0, "o1")])
        self.assertIs(got[0][3], mine)


@unittest.skipIf(lua54 is None, "lupa is not installed")
class BossUnit(unittest.TestCase):
    """`primal.boss_unit` on a hand-made battle config (made-up ids) in a plain Lua runtime."""

    def unit(self, waves):
        lua = lua54.LuaRuntime()
        lua.execute("""
          ed = {}
          local T = {BattleGroup = {FieldIDs = {[700] = {7000, 7009}, [701] = {7010}}},
                     BattleField = {MonsterWaveIDs = {[7000] = {7001, 7002}}},
                     BattleMonsterWave = {MonsterIDList = {%s}}}
          function ed.lookupBattleConfig(t, col, id)
            if T[t] == nil then error('no table ' .. t) end
            return T[t][col][id]
          end""" % waves)
        return lambda group: primal.boss_unit(lua, group)

    def test_the_first_monster_of_the_first_wave_of_the_first_field(self):
        self.assertEqual(self.unit("[7001] = {3300}, [7002] = {3999}")(700), 3300)
        self.assertEqual(self.unit("[7001] = {0, 3301, 3302}")(700), 3301)      # an empty slot is passed over
        self.assertIs(type(self.unit("[7001] = {3300.0}")(700)), int)

    def test_none_when_the_wave_lists_no_monster_and_an_error_when_the_field_has_no_wave(self):
        for waves in ("[7001] = {}", "[7001] = {0, 0}", "[7002] = {3999}", "[7001] = 'x'"):
            self.assertIsNone(self.unit(waves)(700), waves)
        with self.assertRaisesRegex(ValueError, "BattleGroup 701 has no monster wave"):
            self.unit("[7001] = {3303}")(701)


def run_main(*argv, patches=()):
    """(exit code, stdout, stderr) of `primal.main(argv)`."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.ExitStack() as st:
        for p in patches:
            st.enter_context(p)
        st.enter_context(contextlib.redirect_stdout(out))
        st.enter_context(contextlib.redirect_stderr(err))
        try:
            code = primal.main(list(argv))
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class ShowCommand(unittest.TestCase):
    """`show` and its arguments on fakes (made-up ids): no pack, no capture, no registry file is read."""
    T0 = 20_000 * DAY
    CONF = {"bosses": {7: {"group": 700, "type": 2, "season": 3, "hp_max": 1000, "thresholds": [10, 20, 30]},
                       8: {"group": 800, "type": 1, "season": 3, "hp_max": 500, "thresholds": []}},
            "schedules": {900: (7, 10, 22), 901: (8, 50, 60)},
            "cd": {"init": 3, "max": 3, "add": 3, "hour": 0}}

    def setUp(self):
        self.calls = []
        self.rows = []
        self.acc = {"uid": 5, "name": "one", "note": "account one",
                    "user": SimpleNamespace(heroes=[], schedules=[SimpleNamespace(id=900, openTs=self.T0, closeTs=0),
                                                                  SimpleNamespace(id=901, openTs=self.T0, closeTs=0)])}
        host = SimpleNamespace(default_ults=lambda cfg, group: ("auto", 36))

        def engine():
            self.calls.append("engine")
            return host, None, None, object()

        def read(captures, pool, key, acct=None, uid=None, account_from="auto"):
            self.calls.append(("account", acct, uid, account_from))
            return self.acc

        def settle(args, acc):
            args.uid, args.area = acc["uid"], acc["name"]
            return acc
        self.patches = [
            mock.patch.object(primal, "_engine", engine),
            mock.patch.object(primal, "read_config", return_value=self.CONF),
            mock.patch.object(primal.accounts, "read_account", read),
            mock.patch.object(modes, "settle", settle),
            mock.patch.object(primal.accounts, "leave_out_expired_hires", return_value=[]),
            mock.patch.object(modes, "default_rule", return_value=11),
            mock.patch.object(modes, "hunt_fields", return_value={
                1: {"free": tuple(range(1, 14)), "npc": (), "npc_squares": (),
                    "limits": {"races": frozenset(), "jobs": frozenset(), "allow": frozenset(), "count": None}}}),
            mock.patch.object(primal, "team_size", return_value=5),
            mock.patch.object(lineup, "account_folders", return_value=[]),
            mock.patch.object(modes, "account_dirs", side_effect=lambda dirs, pool, key, uid: list(dirs)),
            mock.patch.object(primal, "readings", side_effect=lambda dirs, pool, key: self.rows),
            mock.patch.object(modes, "own_battles", side_effect=lambda dirs, pool, key, ms, uid: self.own),
            mock.patch.object(primal_starts, "share_entries", side_effect=ValueError("no store in this test"))]
        self.own = []

    def go(self, *argv, date="1970-01-01"):
        day = self.T0 + 15 * DAY       # day 6 of the made-up window of boss 7
        with mock.patch.object(modes, "day_ts", return_value=day + 3600):
            return run_main("show", "cap", "--date", date, *argv, patches=self.patches)

    # --- arguments: exit 2 before the engine or any folder is read ---

    def test_pool_share_must_be_above_0_and_at_most_1(self):
        for bad in ("0", "-0.5", "1.01", "half", "nan", "inf"):
            code, _, err = self.go("--pool-share", bad)
            self.assertEqual((code, self.calls), (2, []), bad)
            self.assertIn("pool share", err)
        self.assertEqual(self.go("--pool-share", "1")[0], 0)

    def test_pool_share_with_hp_left_is_refused(self):
        code, _, err = self.go("--pool-share", "0.5", "--hp-left", "10")
        self.assertEqual((code, self.calls), (2, []))
        self.assertIn("exclusive", err)

    def test_hp_left_must_be_a_whole_number_of_1_or_more(self):
        for bad in ("0", "-3", "1.5", "x"):
            self.assertEqual((self.go("--hp-left", bad)[0], self.calls), (2, []), bad)

    def test_hp_left_above_the_bosss_max(self):
        code, _, err = self.go("--boss", "7", "--hp-left", "1001")
        self.assertEqual((code, self.calls), (2, ["engine"]))        # with --boss: before the account is read
        self.assertIn("--hp-left 1001: above the max HP of boss 7 (1000)", err)
        self.calls.clear()
        code, _, err = self.go("--hp-left", "1001")                  # the open boss: once it is known
        self.assertEqual(code, 2)
        self.assertIn("above the max HP of boss 7", err)
        code, out, _ = self.go("--hp-left", "1000")
        self.assertEqual(code, 0)
        self.assertIn("pool: 100.00% (1000 of 1000), --hp-left", out)

    def test_boss_not_in_the_config_is_named(self):
        code, _, err = self.go("--boss", "99")
        self.assertEqual((code, self.calls), (2, ["engine"]))
        self.assertIn("--boss 99: not a boss of the MegaBoss config", err)
        self.assertEqual(self.go("--boss", "0")[0], 2)

    def test_date_must_be_a_calendar_date(self):
        for bad in ("tomorrow", "2026-1-5", "2026-02-30", "20260105"):
            code, _, err = run_main("show", "cap", "--date", bad, patches=self.patches)
            self.assertEqual((code, self.calls), (2, []), bad)
            self.assertIn("--date", err)

    def test_acct_and_uid_are_exclusive_and_account_from_is_checked(self):
        self.assertEqual(self.go("--acct", "one", "--uid", "5")[0], 2)
        self.patches = [p for p in self.patches if p.attribute != "account_folders"]   # the real check of the values
        code, _, err = self.go("--account-from", "auto", "--account-from", "none")
        self.assertEqual(code, 2)
        self.assertIn("--account-from", err)
        self.assertEqual(self.calls, [])

    def test_two_accounts_and_no_acct_is_the_refusal_of_modes_refuse(self):
        logins = [(1, 1, "cap", SimpleNamespace(uid=5, heroes=[1])), (2, 2, "cap", SimpleNamespace(uid=6, heroes=[1]))]
        patches = [p for p in self.patches if getattr(p, "attribute", None) not in ("read_account", "settle")]
        patches += [mock.patch.object(lineup, "scan_captures", return_value=(logins, [], Counter())),
                    mock.patch("gamelab.accounts.load", return_value={"one": 5, "two": 6})]
        with mock.patch.object(modes, "day_ts", return_value=self.T0 + 15 * DAY):
            code, out, err = run_main("show", "cap", "--date", "1970-01-01", patches=patches)
        self.assertEqual(code, 2)
        self.assertIn("2 accounts found (one, two): choose one with --acct NAME", err)
        self.assertNotIn("Primal Lord", out)

    # --- what it prints ---

    def test_the_open_boss_with_a_reading(self):
        day = self.T0 + 15 * DAY
        self.rows = [row("panel", 7, 900, ms=(day - DAY) * 1000, left=1, stamp=day - DAY, d="/x/old"),
                     row("login", 7, 600, before=(day + 60) * 1000, left=2, stamp=day, d="/x/fetch-1"),
                     row("hp", 8, 1, ms=(day + 90) * 1000)]
        self.rows[1]["state"] = 2
        self.own = [("d", "s", 1, "p", SimpleNamespace(groupID=700), SimpleNamespace(damage=123456)),
                    ("d", "s", 2, "p", SimpleNamespace(groupID=700), SimpleNamespace(damage=99)),
                    ("d", "s", 3, "p", SimpleNamespace(groupID=800), SimpleNamespace(damage=10 ** 9))]
        code, out, _ = self.go("--acct", "one")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "Primal Lord: boss 7 (district boss, season 3), group 700, attribute rule 11, "
                                   "ultimates auto")
        self.assertEqual(lines[1], "  fields 1, team size 5 (no formation limit), squares 13")
        self.assertIn("(schedule 900), day 6 of 12 at ", lines[2])
        self.assertTrue(lines[3].startswith("  pool: 60.00% (600 of 1000), login push in fetch-1, about "), lines[3])
        self.assertEqual(lines[4], "  boss state: alive (login push)")
        self.assertTrue(lines[5].startswith("  attempts: 2 today, 20 until the end (3 free a day; "), lines[5])
        self.assertEqual(lines[6], "  reward thresholds: 3 (first 1.000e+01, last 3.000e+01)")
        self.assertEqual(lines[7], "  own recorded battles of the boss: 2, best damage 1.235e+05")
        self.assertEqual(self.calls, ["engine", ("account", "one", None, "auto")])

    def test_no_reading_plays_the_full_pool_and_pool_share_overrides_a_reading(self):
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("  pool: no reading, the full pool is played", out)
        self.assertIn("  attempts: no counter reading; at most 3 today, 21 until the end (3 free a day)", out)
        self.assertNotIn("boss state", out)
        self.assertIn("  own recorded battles of the boss: 0", out)
        self.rows = [row("hp", 7, 900, ms=1000)]
        code, out, _ = self.go("--pool-share", "0.4")
        self.assertIn("  pool: 40.00% (400 of 1000), --pool-share", out)
        self.assertIn("  boss state: alive (loadBossHp reply)", out)

    def test_a_dead_boss_is_said_and_not_played(self):
        self.rows = [row("panel", 7, 0, ms=1000, dead=True, left=3, stamp=0)]
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("is of a dead boss: no battle can be played", out)
        self.assertIn("  boss state: dead (panel reply)", out)

    def test_no_boss_open_names_the_option_and_a_named_boss_shows_its_window(self):
        with mock.patch.object(modes, "day_ts", return_value=self.T0 + 30 * DAY):
            code, _, err = run_main("show", "cap", "--date", "1970-01-01", patches=self.patches)
            self.assertEqual(code, 2)
            self.assertIn("--boss ID", err)
            code, out, _ = run_main("show", "cap", "--date", "1970-01-01", "--boss", "7", patches=self.patches)
        self.assertEqual(code, 0)
        self.assertIn("(schedule 900), not open at ", out)
        self.assertIn("  attempts: no counter reading; at most 0 today, 0 until the end", out)
        self.acc["user"].schedules = []
        code, out, _ = self.go("--boss", "8")
        self.assertIn("  window: the login has no schedule entry for boss 8", out)
        self.assertIn("Primal Lord: boss 8 (server boss, season 3), group 800", out)


NOLIM = {"races": frozenset(), "jobs": frozenset(), "allow": frozenset(), "count": None, "types": ()}


def share_entry(heroes, damage=1000, art=50, pet=None, pet_unit=None, subs=(), sha="a"):
    """A stored one-team shared lineup as `primal_starts.share_entries` returns it (made-up ids): the heroes on squares
    1.., `pet` and `pet_unit` as (tid, square), `subs` as (tid, square, hero)."""
    units = [["hero", h, i + 1, None] for i, h in enumerate(heroes)]
    units += [["pet", pet[0], pet[1], None]] if pet else []
    units += [["sub", pet_unit[0], pet_unit[1], None]] if pet_unit else []
    units += [["sub", t, q, h] for t, q, h in subs]
    return {"sha": sha * 8, "damage": damage, "ts": 1, "units": [[1, units]], "artifacts": [art], "seen": 1}


def fake_pets(camps, with_unit=()):
    """A made-up camp rule: the camp (`camps` {hero: camp}) with the most heroes of the team, at least 2, the lower
    camp on a tie, fields pet 900 + camp, and unit 950 + camp for a camp of `with_unit`."""
    def pets_of(heroes):
        count = Counter(camps[h] for h in heroes if h in camps)
        camp = min((c for c in count if count[c] >= 2), key=lambda c: (-count[c], c), default=None)
        if camp is None:
            return ()
        return (900 + camp, 950 + camp) if camp in with_unit else (900 + camp,)
    return pets_of


class ShowShares(ShowCommand):
    """`show` lists the stored shared lineups as starts (OPT-59 step B3); no battle, no engine start."""

    def setUp(self):
        super().setUp()
        self.acc["user"].heroes = [SimpleNamespace(tid=h, gs=100 * h) for h in range(1, 13)]
        self.acc["user"].fairies = [SimpleNamespace(tid=50, level=1)]
        self.shares = ([], 0)
        self.patches += [
            mock.patch.object(primal_starts, "share_entries", side_effect=lambda path, group: self.shares),
            mock.patch.object(modes, "read_units", return_value={}),
            mock.patch.object(primal, "config_pets", side_effect=lambda cfg, rule: fake_pets({1: 1, 2: 1, 10: 1}))]

    def test_eight_stored_entries_are_listed_best_first(self):
        self.shares = ([share_entry([1, 2, 3], damage=9000 - 1000 * i, sha="abcdefgh"[i]) for i in range(8)], 0)
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        lines = out.splitlines()
        i = lines.index("  shared lineups: 8 distinct stored; mapped on the roster: 8 of 8")
        self.assertEqual(i, len(lines) - 9)
        self.assertEqual(lines[i + 1], "    share:1: entry aaaaaaaa, damage 9.000e+03, owned heroes 3 of 3, no "
                                       "replacement; no pet listed")
        self.assertEqual([ln.split(",")[0] for ln in lines[i + 1:]],
                         [f"    share:{k}: entry {c * 8}" for k, c in enumerate("abcdefgh", 1)])

    def test_an_unmappable_entry_is_listed_with_its_reason_and_counted_out(self):
        twice = share_entry([1, 2, 3], damage=700, sha="b")
        twice["units"][0][1].append(["hero", 3, 9, None])
        self.shares = ([share_entry([1, 2, 99], damage=900, art=77, pet=(901, 8), pet_unit=(951, 9)), twice,
                        share_entry([1, 3, 98], damage=500, pet=(901, 8), sha="c"),
                        share_entry([1, 2, 97], damage=400, pet=(905, 8), sha="d")], 2)
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        lines = out.splitlines()[-5:]
        self.assertEqual(lines[0], "  shared lineups: 4 distinct stored; mapped on the roster: 3 of 4; 2 stored with "
                                   "another number of teams left out")
        self.assertEqual(lines[1], "    share:1: entry aaaaaaaa, damage 9.000e+02, owned heroes 2 of 3, hero 99 not "
                                   "owned: replaced by hero 12 on square 3; artifact not owned: none; pet kept")
        self.assertEqual(lines[2], "    share:2: entry bbbbbbbb, damage 7.000e+02, owned heroes 4 of 4, not mapped: "
                                   "share entry: hero 3 is twice in team 1")
        # hero 98 is replaced by the strongest free hero (12), which loses the pet; hero 11 does not bring it back,
        # hero 10 does
        self.assertEqual(lines[3], "    share:3: entry cccccccc, damage 5.000e+02, owned heroes 2 of 3, hero 98 not "
                                   "owned: replaced by hero 12 on square 3; hero 12 replaced by hero 10 on square 3: "
                                   "it brings back the entry's pet 901; pet kept")
        self.assertEqual(lines[4], "    share:4: entry dddddddd, damage 4.000e+02, owned heroes 2 of 3, hero 97 not "
                                   "owned: replaced by hero 12 on square 3; pet not kept (the entry fields pet 905, "
                                   "the team pet 901)")

    def test_no_store_is_said_in_one_line(self):
        self.patches = [p for p in self.patches if getattr(p, "attribute", None) != "share_entries"]
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": td}):
            code, out, _ = self.go()        # the real reader on a history folder that holds no store
        self.assertEqual(code, 0)
        self.assertIn("  shared lineups: 0 distinct stored (no shared lineup of type 3 for group 700: no history store",
                      out.splitlines()[-1])


class PureStartParts(unittest.TestCase):
    def test_start_kind(self):
        self.assertEqual(primal.start_kind("own"), ("own", None))
        self.assertEqual(primal.start_kind("share:12"), ("share", 12))
        self.assertEqual(primal.start_kind("x/own.json"), ("file", "x/own.json"))
        for bad in ("share:0", "share:x", "share:", "share:-1", "share:1.5"):
            with self.assertRaisesRegex(ValueError, "--start share:.*whole number of 1 or more"):
                primal.start_kind(bad)

    def test_bench_order(self):
        gs = {h: 100 * h for h in range(1, 10)}
        usable = dict.fromkeys(range(1, 10))
        others = [[1, 5, 4], [5, 3, 77], [4, 5, 1]]       # 5 in three entries, 4 in two, 3 in one; 1 is the start's
        self.assertEqual(primal.bench_order(None, [1, 2], usable, gs, others, 6), [5, 4, 3, 9, 8, 7])
        self.assertEqual(primal.bench_order(None, [1, 2], usable, gs, others, 2), [5, 4])
        self.assertEqual(primal.bench_order(None, [1, 2], usable, gs, [], 3), [9, 8, 7])
        self.assertEqual(primal.bench_order(None, [1, 2], usable, gs, others, 0), [])
        self.assertEqual(primal.bench_order([3, 9, 2, 4], [1, 2], usable, gs, others, 2), [3, 9])   # the order given
        self.assertEqual(primal.bench_order([3, 9, 2, 4], [1, 2], usable, gs, others, 9), [3, 9, 4])


class FakeLordScorer:
    """`LordScorer` stand-in for the climb's tests (made-up ids). A team's damage is 1000 times the sum of its hero
    ids, plus 500 with an artifact, plus 10 for each hero of `sweet` {hero: square} on that square, plus the seed
    modulo 7, plus, for a team that fields a pet, `pet_sweet` {(pet square, its unit's square): bonus} of the reserved
    pair and {pet square: bonus} of its first square. Class attributes steer it: `none_heroes` (a team holding one
    fails), `none_seeds`, `none_pets` (reserved pairs whose battle fails), `interrupt_after` (KeyboardInterrupt on
    that battle), `init_error`, `subs` {hero: second unit tid}, `camps` and `with_unit` (`fake_pets`). A hero on a
    reserved pet square is an AssertionError: the real `lineup._play` refuses it."""
    MODE = 36
    made = []
    none_heroes, none_seeds, interrupt_after, init_error = (), (), None, None
    subs, camps, with_unit, sweet, pet_sweet, none_pets = {}, {}, (), {}, {}, ()

    @classmethod
    def reset(cls):
        cls.made = []
        cls.none_heroes, cls.none_seeds, cls.interrupt_after, cls.init_error = (), (), None, None
        cls.subs, cls.camps, cls.with_unit, cls.sweet, cls.pet_sweet, cls.none_pets = {}, {}, (), {}, {}, ()

    def __init__(self, state, cfg, group, rule, heroes, seeds, hp_left, hp_max):
        if FakeLordScorer.init_error is not None:
            raise FakeLordScorer.init_error
        self.roster, self.owned = state[2], state[3]
        self.group, self.rule, self.heroes, self.seeds = group, rule, list(heroes), tuple(seeds)
        self.hp = (hp_left, hp_max)
        self.templates = {1: {"subs": {h: [{"unitKey": {"subordinate": {"tid": t}}, "slotID": 6}]
                                       for h, t in FakeLordScorer.subs.items()},
                              "hero_slots": [1, 2, 3, 4, 5], "pet_start": (13, 12)}}
        self.battles = self.failures = 0
        self.last_secs = self.score_secs = None
        self.played = []
        FakeLordScorer.made.append(self)

    def set_pets(self, squares):
        a, b = squares
        self.templates[1]["pet_start"] = (a, b)

    def pets_of(self, heroes):
        return fake_pets(FakeLordScorer.camps, FakeLordScorer.with_unit)(heroes)

    def play(self, field, team, seed):
        if FakeLordScorer.interrupt_after is not None and self.battles >= FakeLordScorer.interrupt_after:
            raise KeyboardInterrupt
        pets = self.templates[1]["pet_start"]
        assert not set(team[1]) & set(pets), (team, pets)
        self.battles += 1
        self.played.append((team, seed, pets))
        self.last_secs = None
        if (any(h in FakeLordScorer.none_heroes for h in team[0]) or seed in FakeLordScorer.none_seeds
                or pets in FakeLordScorer.none_pets):
            self.failures += 1
            return None
        self.last_secs = 90.0 - len(team[0])
        sweet = sum(10 for h, q in zip(team[0], team[1]) if FakeLordScorer.sweet.get(h) == q)
        if self.pets_of(team[0]):
            sweet += FakeLordScorer.pet_sweet.get(pets, 0) + FakeLordScorer.pet_sweet.get(pets[0], 0)
        return 1000 * sum(team[0]) + (500 if team[2] else 0) + sweet + seed % 7

    def score(self, field, team):
        out, secs = [], []
        self.score_secs = None
        for seed in self.seeds:
            x = self.play(field, team, seed)
            if x is None:
                return None
            out.append(x)
            secs.append(self.last_secs)
        self.score_secs = tuple(secs)
        return tuple(out)


class ClimbCommand(unittest.TestCase):
    """`climb` on the fake scorer and made-up ids (OPT-59 steps B3 and B4): no pack, no capture, no store, no battle.
    The account owns heroes 1-12 (power 100 times the id; hero 7 is the field's NPC) and artifacts 50-52; the field
    has the free squares 1-10; boss 7 (group 700) has 1,000,000 HP."""
    T0 = 20_000 * DAY
    CONF = {"bosses": {7: {"group": 700, "type": 2, "season": 3, "hp_max": 1_000_000,
                           "thresholds": [2000, 9000, 10 ** 9]}},
            "schedules": {900: (7, 10, 22)}, "cd": {"init": 3, "max": 3, "add": 3, "hour": 0}}

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = str(Path(self.td.name) / "r.json")
        FakeLordScorer.reset()
        self.addCleanup(FakeLordScorer.reset)
        self.calls, self.rows, self.hired, self.shares = [], [], [], None
        self.unit = 3300                                             # the boss's unit, as `primal.boss_unit` reads it
        self.owned = {50: 1, 51: 1, 52: 1}
        self.battles = [self.battle()]
        user = SimpleNamespace(heroes=[SimpleNamespace(tid=h, gs=100 * h) for h in range(1, 13)],
                               schedules=[SimpleNamespace(id=900, openTs=self.T0, closeTs=0)])
        self.acc = {"uid": 5, "name": "one", "note": "account one", "user": user, "user_ms": 123456}
        fields = {1: {"free": tuple(range(1, 11)), "npc": (7,), "npc_squares": (13,), "limits": NOLIM}}

        def engine():
            self.calls.append("engine")
            return SimpleNamespace(default_ults=lambda cfg, group: ("auto", 36)), None, None, object()

        def settle(args, acc):
            args.uid, args.area = acc["uid"], acc["name"]
            return acc

        def leave_out(acc, when, cfg=None):      # as the real one: the expired hires leave the account's heroes
            acc["user"].heroes = [h for h in acc["user"].heroes if h.tid not in self.hired]
            return sorted(self.hired)

        def shares(path, group):
            if self.shares is None:
                raise ValueError(f"no shared lineup of type 3 for group {group}: no history store at battles.db")
            return self.shares, 0
        self.patches = [
            mock.patch.object(primal, "_engine", engine),
            mock.patch.object(primal, "read_config", return_value=self.CONF),
            mock.patch.object(primal.accounts, "read_account", side_effect=lambda *a, **k: self.acc),
            mock.patch.object(modes, "settle", settle),
            mock.patch.object(primal.accounts, "leave_out_expired_hires", leave_out),
            mock.patch.object(primal.accounts, "hire_days", return_value=30),
            mock.patch.object(modes, "default_rule", return_value=11),
            mock.patch.object(modes, "hunt_fields", return_value=fields),
            mock.patch.object(modes, "read_units", return_value={}),
            mock.patch.object(modes, "default_state", return_value=[]),
            mock.patch.object(modes, "base_of", return_value=Path(self.td.name)),
            mock.patch.object(modes, "round_state", side_effect=lambda acc: (
                None, {}, {h.tid: b"" for h in acc["user"].heroes}, dict(self.owned))),
            mock.patch.object(modes, "recorded_team", side_effect=lambda o, k=0: o.team),
            mock.patch.object(primal, "team_size", return_value=5),
            mock.patch.object(primal, "boss_unit", side_effect=lambda cfg, group: self.unit),
            mock.patch.object(lineup, "account_folders", return_value=[]),
            mock.patch.object(lineup, "pack_hash", return_value="pk"),
            mock.patch("tools.history.engine_digest", return_value="dg"),
            mock.patch.object(modes, "account_dirs", side_effect=lambda dirs, pool, key, uid: list(dirs)),
            mock.patch.object(primal, "readings", side_effect=lambda dirs, pool, key: self.rows),
            mock.patch.object(primal, "own_battles", side_effect=lambda dirs, pool, key: iter(self.battles)),
            mock.patch.object(primal_starts, "share_entries", side_effect=shares),
            mock.patch.object(primal, "LordScorer", FakeLordScorer)]

    def battle(self, ms=None, heroes=(1, 2), squares=(1, 2), subs=None, pets=(None, None), art=50, uid=5, group=700,
               damage=4000, rounds=1):
        """One own battle as `primal.own_battles` yields it; `modes.recorded_team` (patched) reads `team`."""
        data = SimpleNamespace(self=SimpleNamespace(players=[SimpleNamespace(uid=uid)]), groupID=group)
        bt = SimpleNamespace(rounds=[0] * rounds, damage=damage,
                             team=(list(heroes), dict(zip(heroes, squares)), dict(subs or {}), list(pets), art))
        return (self.T0 * 1000 if ms is None else ms), "cap", 0, data, bt

    def go(self, *argv, out=True):
        day = self.T0 + 15 * DAY
        with mock.patch.object(modes, "day_ts", return_value=day + 3600):
            return run_main("climb", "cap", "--date", "1970-01-01", *(("--out", self.out) if out else ()), *argv,
                            patches=self.patches)

    def doc(self, path=None):
        return json.loads(Path(path or self.out).read_text(encoding="utf-8"))

    def file(self, doc, name="t.json"):
        p = Path(self.td.name) / name
        p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        return str(p)

    def played(self):
        return sum(sc.battles for sc in FakeLordScorer.made)

    # --- the start only, and the file ---

    def test_budget_0_writes_the_start_as_teams_and_start(self):
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        doc = self.doc()
        team = {"heroes": [1, 2], "squares": [1, 2], "artifact": 50, "pets": [], "pet_squares": [10, 9]}
        self.assertEqual((doc["teams"], doc["start"]["teams"]), ([team], [team]))
        self.assertEqual((doc["battles"], doc["start_battles"], doc["pet_battles"], doc["budget"], doc["stop"]),
                         (0, 3, 0, 0, "budget"))
        self.assertIsNone(doc["validation"])
        self.assertEqual((doc["mode"], doc["boss"], doc["group"], doc["attribute_rule"], doc["attempts"]),
                         ("primal-lord", 7, 700, 11, 3))
        self.assertEqual(doc["boss_unit"], 3300)                    # the start file names the boss's unit too
        self.assertEqual((doc["engine_digest"], doc["pack_hash"], doc["login_ms"]), ("dg", "pk", 123456))
        self.assertEqual(doc["moves"], ["bench", "artifact", "squares"])
        self.assertEqual(doc["damage"], doc["start"]["damage"])
        self.assertEqual(doc["secs"], [88.0, 88.0, 88.0])
        self.assertEqual(doc["stats"], primal_starts.stats(doc["damage"], 3))
        self.assertEqual(len(doc["seeds"]), 3)
        self.assertEqual(self.played(), 3)                         # the start on the 3 default seeds
        self.assertIn("start: the newest own battle (", out)
        line = next(ln for ln in out.splitlines() if ln.startswith("primal-lord: damage per seed: start "))
        self.assertTrue(line.endswith("over 3 seeds; battles 0 of budget 0; stopped: no search was asked for; accepted 0; "
                                      "host failures 0"), line)
        self.assertEqual(out.splitlines()[-1], f"result: {Path(self.out).resolve()}")
        self.assertNotIn("validation", out)

    def test_the_bosss_unit_is_written_by_a_climb_and_is_null_when_the_config_names_none(self):
        self.assertEqual(self.go("--budget", "30", "--seeds", "1")[0], 0)
        self.assertEqual((self.doc()["boss"], self.doc()["boss_unit"]), (7, 3300))
        self.unit = None
        self.assertEqual(self.go()[0], 0)
        self.assertIsNone(self.doc()["boss_unit"])
        self.assertIn("boss_unit", self.doc())
        self.patches.append(mock.patch.object(primal, "boss_unit",
                                              side_effect=ValueError("BattleGroup 700 has no monster wave")))
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("BattleGroup 700 has no monster wave", err)

    def test_the_same_input_writes_the_same_bytes_and_no_timestamp(self):
        got = []
        for name in ("a.json", "b.json"):
            self.out = str(Path(self.td.name) / name)
            self.assertEqual(self.go("--budget", "40", "--seeds", "1")[0], 0)
            got.append(Path(self.out).read_bytes())
        self.assertEqual(got[0], got[1])

    def test_one_bench_move_and_one_square_move_are_accepted(self):
        FakeLordScorer.sweet = {2: 8}                              # hero 2 on square 8 is worth 10 more
        code, out, _ = self.go("--budget", "500", "--seeds", "2", "--bench", "1", "--artifacts", "51")
        self.assertEqual(code, 0)
        doc = self.doc()
        self.assertEqual([a["move"] for a in doc["accepted"]],
                         ["bench field 1 1 -> 12", "squares field 1 (1, 2) -> (1, 8)"])
        self.assertEqual(doc["accepted"][1]["key"], [sum(doc["damage"]) - 20, sum(doc["damage"])])
        self.assertEqual(doc["teams"], [{"heroes": [12, 2], "squares": [1, 8], "artifact": 50, "pets": [],
                                         "pet_squares": [10, 9]}])
        self.assertEqual((doc["bench"], doc["spare"], doc["stop"]), ([1], [51], "local optimum"))
        seeds = doc["seeds"]
        self.assertEqual(doc["damage"], [14000 + 500 + 10 + sd % 7 for sd in seeds])
        self.assertEqual(doc["start"]["damage"], [3000 + 500 + sd % 7 for sd in seeds])
        self.assertEqual(doc["evaluated"][0], {"field": 1, "damage": doc["start"]["damage"], "pet_squares": [10, 9],
                                               "team": {"heroes": [1, 2], "squares": [1, 2], "artifact": 50}})
        self.assertEqual(len(doc["evaluated"]) * 2, doc["battles"] + doc["start_battles"])
        self.assertEqual(self.played(), doc["battles"] + 2)
        self.assertIn("  move 1: bench field 1 1 -> 12 (damage per seed ", out)
        self.assertIn("  best team per seed: damage ", out)
        self.assertIn("; battle seconds 88.0, 88.0", out)

    def test_order_model_is_written_and_fixed_is_the_default(self):
        self.assertEqual(self.go("--budget", "30", "--seeds", "1")[0], 0)
        self.assertEqual(self.doc()["order"], {"kind": "fixed"})
        self.assertEqual(self.go("--budget", "30", "--seeds", "1", "--order", "model")[0], 0)
        order = self.doc()["order"]
        self.assertEqual(order["kind"], "model")
        self.assertIn("passes", order)
        self.assertEqual(self.go("--order", "random")[0], 2)

    # --- start own ---

    def test_own_takes_the_accounts_newest_battle(self):
        self.battles = [self.battle(ms=5000, heroes=(3, 4)), self.battle(ms=9000, heroes=(5, 6), squares=(4, 5)),
                        self.battle(ms=9999, heroes=(8, 9), uid=6), self.battle(ms=7000, heroes=(1, 2))]
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(self.doc()["teams"][0]["heroes"], [5, 6])
        self.assertEqual(self.doc()["teams"][0]["squares"], [4, 5])

    def test_own_with_no_own_battle_stops_naming_start(self):
        for battles in ([], [self.battle(uid=6)]):
            self.battles = battles
            code, _, err = self.go()
            self.assertEqual(code, 2)
            self.assertIn("--start own: no own Primal Lord battle of the account in the folders: give --start share:K "
                          "or --start FILE", err)
        self.battles = [self.battle(rounds=2)]
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("has 2 rounds, Primal Lord plays 1", err)
        self.assertEqual((self.played(), Path(self.out).exists()), (0, False))

    def test_own_replaces_an_expired_hire_and_names_it(self):
        self.hired = [1, 12]                                       # hero 1 of the battle, and the strongest hero
        self.battles = [self.battle(subs={(1, 5001): 6})]
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("  hero 1 is a hired hero whose hire has expired: replaced by hero 11", out)
        doc = self.doc()
        self.assertEqual(doc["teams"][0], {"heroes": [11, 2], "squares": [1, 2], "artifact": 50, "pets": [],
                                           "pet_squares": [10, 9]})
        self.assertFalse({1, 12} & (set(doc["bench"]) | set(FakeLordScorer.made[0].heroes)))

    def test_own_with_a_hero_no_longer_on_the_roster_stops_by_name(self):
        self.battles = [self.battle(heroes=(1, 99))]
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("no roster hero: hero 99 of the newest own battle is not in the account's roster", err)
        self.battles = [self.battle(heroes=(1, 7))]                # the field's NPC
        self.assertIn("start hero 7 of the newest own battle may not stand on the boss's field", self.go()[2])
        self.battles = [self.battle(art=99)]
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("artifact 99 (field 1) is not owned", err)
        self.assertEqual(self.played(), 0)

    def test_own_keeps_the_recorded_pet_squares(self):
        self.battles = [self.battle(pets=(8, 3))]
        FakeLordScorer.camps, FakeLordScorer.with_unit = {1: 4, 2: 4}, (4,)
        self.assertEqual(self.go()[0], 0)
        self.assertEqual(self.doc()["teams"][0]["pets"], [[904, 8], [954, 3]])
        self.assertEqual(FakeLordScorer.made[0].templates[1]["pet_start"], (8, 3))

    # --- start share:K ---

    def three(self):
        return [share_entry([1, 2, 3], damage=900), share_entry([4, 5], damage=800, sha="b"),
                share_entry([8, 9], damage=700, sha="c")]

    def test_share_1_and_the_last_k(self):
        self.shares = self.three()
        code, out, _ = self.go("--start", "share:1")
        self.assertEqual(code, 0)
        self.assertIn("start: share:1: entry aaaaaaaa, damage 9.000e+02, owned heroes 3 of 3", out)
        self.assertEqual(self.doc()["teams"][0]["heroes"], [1, 2, 3])
        self.assertEqual(self.doc()["start_from"], "share:1: entry aaaaaaaa, damage 9.000e+02, owned heroes 3 of 3")
        code, out, _ = self.go("--start", "share:3")
        self.assertEqual(code, 0)
        self.assertEqual(self.doc()["teams"][0]["heroes"], [8, 9])
        # the bench: the heroes of the other stored entries first (none is in two), by power, then the roster by power
        self.assertEqual(self.doc()["bench"][:6], [5, 4, 3, 2, 1, 12])

    def test_share_k_that_cannot_be_used_exits_2_with_the_reason(self):
        self.shares = self.three()
        for bad, why in (("share:0", "K must be a whole number of 1 or more"), ("share:x", "K must be a whole number"),
                         ("share:4", "--start share:4: the store holds 3 entries of group 700")):
            code, _, err = self.go("--start", bad)
            self.assertEqual(code, 2, bad)
            self.assertIn(why, err)
        self.assertEqual(self.calls, ["engine"])                    # share:0 and share:x stop before the engine
        self.shares = None
        code, _, err = self.go("--start", "share:1")
        self.assertEqual(code, 2)
        self.assertIn("--start share:1: no shared lineup of type 3 for group 700: no history store", err)
        twice = share_entry([1, 2, 3])
        twice["units"][0][1].append(["hero", 3, 9, None])
        self.shares = [twice]
        code, _, err = self.go("--start", "share:1")
        self.assertEqual(code, 2)
        self.assertIn("--start share:1: share entry: hero 3 is twice in team 1", err)
        self.assertEqual((self.played(), Path(self.out).exists()), (0, False))

    def test_share_replaces_a_missing_hero_by_power(self):
        self.shares = [share_entry([1, 99, 2])]
        code, out, _ = self.go("--start", "share:1")
        self.assertEqual(code, 0)
        self.assertIn("  hero 99 not owned: replaced by hero 12 on square 2", out)
        self.assertIn("  no pet listed", out)
        self.assertEqual(self.doc()["teams"][0],
                         {"heroes": [1, 12, 2], "squares": [1, 2, 3], "artifact": 50, "pets": [],
                          "pet_squares": [10, 9]})

    def test_share_swaps_the_replacement_to_keep_the_pet(self):
        FakeLordScorer.camps, FakeLordScorer.with_unit = {1: 1, 99: 1, 10: 1, 2: 2, 11: 2, 12: 2}, (1,)
        FakeLordScorer.subs = {12: 5012, 10: 5010}
        self.shares = [share_entry([1, 99, 2], pet=(901, 8), pet_unit=(951, 9))]
        code, out, _ = self.go("--start", "share:1")
        self.assertEqual(code, 0)
        self.assertIn("  hero 99 not owned: replaced by hero 12 on square 2", out)
        # hero 11 is stronger than 10 but does not bring the pet back: the first that does is taken
        self.assertIn("  hero 12 replaced by hero 10 on square 2: it brings back the entry's pet 901", out)
        self.assertIn("  pet kept", out)
        team = self.doc()["teams"][0]
        self.assertEqual((team["heroes"], team["squares"][:3], team["pets"]),
                         ([1, 10, 2], [1, 2, 3], [[901, 8], [951, 9]]))
        self.assertEqual(team["squares"][3], 4)                    # hero 10's second unit: the lowest free square
        self.assertIn("with no recorded square: square 4 (repaired)", out)
        self.assertEqual(FakeLordScorer.made[0].templates[1]["pet_start"], (8, 9))

    def test_share_says_pet_not_kept(self):
        FakeLordScorer.camps = {1: 1, 99: 1, 2: 2}
        self.shares = [share_entry([1, 99, 2], pet=(901, 8))]
        code, out, _ = self.go("--start", "share:1")
        self.assertEqual(code, 0)
        self.assertIn("  pet not kept (the entry fields pet 901, the team no pet)", out)
        self.assertEqual(self.doc()["teams"][0]["heroes"], [1, 12, 2])
        self.assertEqual(self.doc()["teams"][0]["pets"], [])
        self.assertEqual(FakeLordScorer.made[0].templates[1]["pet_start"], (8, 10))   # the listed one, then the highest

    def test_share_artifact_not_owned_becomes_none_with_the_note(self):
        self.shares = [share_entry([1, 2], art=99)]
        code, out, _ = self.go("--start", "share:1")
        self.assertEqual(code, 0)
        self.assertIn("  artifact not owned: none", out)
        self.assertEqual(self.doc()["teams"][0]["artifact"], 0)
        self.assertEqual(self.doc()["spare"], [50, 51, 52])

    # --- start FILE ---

    def test_a_file_this_command_wrote_reads_back_to_the_same_team_pet_squares_and_seeds(self):
        FakeLordScorer.camps, FakeLordScorer.with_unit = {1: 1, 2: 1, 3: 1, 12: 1}, (1,)
        FakeLordScorer.sweet = {2: 9}
        self.shares = [share_entry([1, 2, 3], pet=(901, 8), pet_unit=(951, 4))]
        first = str(Path(self.td.name) / "first.json")
        self.out = first
        self.assertEqual(self.go("--start", "share:1", "--budget", "300", "--seed", "77", "--seed", "78", "--moves",
                                 "squares")[0], 0)
        a = self.doc(first)
        self.assertEqual(a["teams"][0]["squares"], [1, 9, 3])
        self.assertEqual(a["teams"][0]["pets"], [[901, 8], [951, 4]])
        self.out = str(Path(self.td.name) / "second.json")
        code, out, _ = self.go("--start", first)
        self.assertEqual(code, 0)
        b = self.doc()
        self.assertIn(f"seeds: 2 from {first}", out)
        self.assertEqual((b["teams"], b["start"]["teams"], b["seeds"]), (a["teams"], a["teams"], [77, 78]))
        self.assertEqual((b["damage"], b["start_from"]), (a["damage"], first))
        self.assertEqual(self.go("--start", first, "--seeds", "1")[0], 0)      # a seed option wins over the file's
        self.assertEqual(len(self.doc()["seeds"]), 1)
        self.assertNotEqual(self.doc()["seeds"], [77])

    def test_file_with_no_pets_and_with_no_squares(self):
        FakeLordScorer.camps = {1: 1, 2: 1}
        f = self.file({"teams": [{"heroes": [1, 2], "squares": [4, 5], "artifact": 51}]})
        self.assertEqual(self.go("--start", f)[0], 0)
        self.assertEqual(self.doc()["teams"],
                         [{"heroes": [1, 2], "squares": [4, 5], "artifact": 51, "pets": [[901, 10]],
                           "pet_squares": [10, 9]}])
        self.assertEqual(FakeLordScorer.made[0].templates[1]["pet_start"], (10, 9))    # the highest free squares
        FakeLordScorer.subs = {2: 5002}
        f = self.file({"teams": [{"heroes": [1, 2]}]})
        self.assertEqual(self.go("--start", f)[0], 0)
        team = self.doc()["teams"][0]                    # the template's squares: heroes 1, 2 and the unit's 6
        self.assertEqual((team["squares"], team["artifact"]), ([1, 2, 6], 0))
        f = self.file({"teams": [{"heroes": [1, 2], "squares": [1, 2]}]})      # one square short for hero 2's unit
        code, _, err = self.go("--start", f)
        self.assertEqual(code, 2)
        self.assertIn("2 squares for 2 heroes and 1 second units", err)

    def test_file_that_cannot_be_used_exits_2_by_name(self):
        self.hired = [12]
        team = {"heroes": [1, 2], "squares": [1, 2], "artifact": 50}
        cases = (({"teams": [team, team]}, "2 teams for 1 fields"),
                 ({"teams": [dict(team, heroes=[1, 99])]}, "hero 99 (field 1) is not in the account's roster"),
                 ({"teams": [dict(team, heroes=[1, 12])]}, "hero 12 (field 1) is a hired hero whose hire has expired"),
                 ({"teams": [dict(team, heroes=[1, 7])]}, "hero 7 is the NPC of field 1"),
                 ({"teams": [dict(team, artifact=99)]}, "artifact 99 (field 1) is not owned"),
                 ({"teams": [dict(team, pets=[[901, "x"]])]}, "pets must be at most two [unit id, square] pairs"),
                 ({"teams": [dict(team, squares=[1, 1])]}, "square 1 used twice"),
                 ({"teams": [dict(team, squares=[1, 11])]}, "square 11 is not free"),
                 ({"teams": [dict(team)], "seeds": [1, 1]}, "seeds must be a list of distinct integers"),
                 ("{not json", "not JSON"))
        for doc, why in cases:
            f = self.file(doc)
            code, _, err = self.go("--start", f)
            self.assertEqual(code, 2, why)
            self.assertIn(why, err)
            self.assertNotIn("--teams", err)
        code, _, err = self.go("--start", str(Path(self.td.name) / "none.json"))
        self.assertEqual(code, 2)
        self.assertIn("none.json: no such file", err)
        self.assertIn("--start ", err)
        self.assertEqual((self.played(), Path(self.out).exists()), (0, False))

    def test_file_hero_on_a_listed_pet_square_keeps_its_square_and_the_pet_moves(self):
        FakeLordScorer.camps, FakeLordScorer.with_unit = {1: 1, 2: 1}, (1,)
        f = self.file({"teams": [{"heroes": [1, 2], "squares": [1, 8], "artifact": 50, "pets": [[901, 8], [951, 9]]}]})
        self.assertEqual(self.go("--start", f)[0], 0)
        team = self.doc()["teams"][0]
        self.assertEqual((team["squares"], team["pets"]), ([1, 8], [[901, 9], [951, 10]]))

    # --- the reserved pet squares in the file (step B4a) ---

    def one_unit_share(self, camps):
        """A shared entry that lists a pet on square 8 and the pet's unit on square 4; with `camps` the mapped team
        fields the pet alone (camp 1 for two of its heroes) or no pet (no camp)."""
        FakeLordScorer.camps, FakeLordScorer.with_unit = camps, ()
        self.shares = [share_entry([1, 2, 3], pet=(901, 8), pet_unit=(951, 4))]

    def test_the_reserved_pair_is_written_and_read_back_for_a_one_unit_pet_and_for_none(self):
        for camps, pets in (({1: 1, 2: 1}, [[901, 8]]), ({}, [])):
            self.one_unit_share(camps)
            first = str(Path(self.td.name) / f"first{len(pets)}.json")
            self.out = first
            self.assertEqual(self.go("--start", "share:1", "--seed", "77")[0], 0)
            a = self.doc(first)
            self.assertEqual((a["teams"][0]["pets"], a["teams"][0]["pet_squares"]), (pets, [8, 4]))
            self.assertEqual(a["start"]["teams"][0]["pet_squares"], [8, 4])
            self.assertEqual(FakeLordScorer.made[-1].templates[1]["pet_start"], (8, 4))
            self.out = str(Path(self.td.name) / "second.json")
            self.assertEqual(self.go("--start", first)[0], 0)
            b = self.doc()
            self.assertEqual(FakeLordScorer.made[-1].templates[1]["pet_start"], (8, 4), pets)   # the same pair
            self.assertEqual((b["teams"], b["start"]["teams"], b["damage"]), (a["teams"], a["teams"], a["damage"]))
            self.assertEqual({p for _, _, p in FakeLordScorer.made[-1].played}, {(8, 4)})

    def test_a_file_without_the_key_picks_the_second_square_as_before(self):
        self.one_unit_share({1: 1, 2: 1})
        first = str(Path(self.td.name) / "first.json")
        self.out = first
        self.assertEqual(self.go("--start", "share:1")[0], 0)
        old = self.doc(first)
        for t in (old["teams"][0], old["start"]["teams"][0]):
            del t["pet_squares"]                                     # a file written before the key
        self.out = str(Path(self.td.name) / "second.json")
        self.assertEqual(self.go("--start", self.file(old, "older.json"))[0], 0)
        self.assertEqual(FakeLordScorer.made[-1].templates[1]["pet_start"], (8, 10))   # the pet's own, then the highest
        self.assertEqual((self.doc()["teams"][0]["pets"], self.doc()["teams"][0]["pet_squares"]), ([[901, 8]], [8, 10]))

    def test_the_adopted_pair_of_a_one_unit_pet_is_read_back(self):
        self.pet_start(unit=False, pets=(10, None))
        FakeLordScorer.pet_sweet = {5: 40}
        first = str(Path(self.td.name) / "first.json")
        self.out = first
        self.assertEqual(self.go("--budget", "500", "--seed", "77", "--moves", "bench", "--bench", "0")[0], 0)
        a = self.doc(first)
        self.assertEqual((a["teams"][0]["pets"], a["teams"][0]["pet_squares"]), ([[901, 5]], [5, 9]))
        self.assertEqual(a["start"]["teams"][0]["pet_squares"], [10, 9])
        self.out = str(Path(self.td.name) / "second.json")
        self.assertEqual(self.go("--start", first)[0], 0)
        self.assertEqual(FakeLordScorer.made[-1].templates[1]["pet_start"], (5, 9))
        self.assertEqual(self.doc()["teams"], a["teams"])

    def test_pet_squares_that_cannot_be_reserved(self):
        team = {"heroes": [1, 2], "squares": [1, 2], "artifact": 50, "pets": [[901, 8]]}
        for bad in ([8], [8, 8], [8, "x"], "x", [8, 4, 3], [True, 4], None, {"8": 4}):
            code, _, err = self.go("--start", self.file({"teams": [dict(team, pet_squares=bad)]}))
            self.assertEqual(code, 2, bad)
            self.assertIn("pet_squares must be two distinct squares", err)
        self.assertEqual(self.played(), 0)
        # a reserved square a hero stands on, or one that is not a square of the field: the hero keeps its own and
        # the pair is filled up as for any listed square (`primal_starts.reserve_pets`)
        FakeLordScorer.camps = {1: 1, 2: 1}
        for pair, want in (([1, 4], (4, 10)), ([4, 2], (4, 10)), ([4, 11], (4, 10)), ([4, 8], (4, 8))):
            self.assertEqual(self.go("--start", self.file({"teams": [dict(team, pet_squares=pair)]}))[0], 0, pair)
            self.assertEqual(FakeLordScorer.made[-1].templates[1]["pet_start"], want, pair)
            self.assertEqual(self.doc()["teams"][0]["pet_squares"], list(want))

    # --- --bench-heroes ---

    def test_bench_heroes_that_cannot_be_used_exit_2_by_name(self):
        self.hired = [3]
        for bad, why in (("4,99", "--bench-heroes: hero 99 is not in the account's roster"),
                         ("3,4", "--bench-heroes: hero 3 is a hired hero whose hire has expired"),
                         ("4,7", "--bench-heroes: hero 7 may not stand on the boss's field"),
                         ("4,5,4", "hero 4 is listed twice"), ("4,x", "'x' is not a hero id"),
                         ("4,,5", "is not a hero id"), ("0", "'0' is not a hero id")):
            code, _, err = self.go("--bench-heroes", bad)
            self.assertEqual(code, 2, bad)
            self.assertIn(why, err)
        self.assertEqual(self.calls, ["engine"] * 3)                 # the last four stop at the arguments
        self.assertEqual(self.played(), 0)

    def test_bench_heroes_is_the_bench_in_the_order_given_without_the_starts_heroes(self):
        code, out, _ = self.go("--bench-heroes", "4,2,9,3")
        self.assertEqual(code, 0)
        self.assertIn("  --bench-heroes: hero 2 in the start: not on the bench", out)
        self.assertEqual(self.doc()["bench"], [4, 9, 3])
        self.assertEqual(FakeLordScorer.made[0].heroes, [1, 2, 4, 9, 3])
        code, out, _ = self.go("--bench-heroes", "4,2,9,3", "--bench", "2")
        self.assertEqual(self.doc()["bench"], [4, 9])
        self.assertIn("bench: 2 heroes of the 3 listed (cut by --bench 2)", out)
        self.assertEqual(self.go("--bench-heroes", "4,9", "--budget", "200", "--seeds", "1")[0], 0)
        used = {h for e in self.doc()["evaluated"] for h in e["team"]["heroes"]}
        self.assertEqual(used, {1, 2, 4, 9})                         # no other hero is ever fielded

    def test_bench_heroes_bounds_the_replacement_of_a_shared_entry(self):
        self.shares = [share_entry([1, 99, 2])]
        code, out, _ = self.go("--start", "share:1", "--bench-heroes", "3,4")
        self.assertEqual(code, 0)
        self.assertIn("  hero 99 not owned: replaced by hero 4 on square 2", out)     # not hero 12, the strongest owned
        self.assertEqual((self.doc()["teams"][0]["heroes"], self.doc()["bench"]), ([1, 4, 2], [3]))
        self.shares = [share_entry([3, 99, 4])]
        code, out, _ = self.go("--start", "share:1", "--bench-heroes", "3,4")
        self.assertEqual(code, 0)
        self.assertIn("  hero 99 not owned: no replacement left, the team is shorter", out)
        self.assertEqual((self.doc()["teams"][0]["heroes"], self.doc()["bench"]), ([3, 4], []))
        self.assertIn("  --bench-heroes: hero 3, hero 4 in the start: not on the bench", out)

    def test_bench_heroes_bounds_the_replacement_of_an_expired_hire(self):
        self.hired = [1]
        code, out, _ = self.go("--bench-heroes", "3,4")
        self.assertEqual(code, 0)
        self.assertIn("  hero 1 is a hired hero whose hire has expired: replaced by hero 4", out)
        self.assertEqual((self.doc()["teams"][0]["heroes"], self.doc()["bench"]), ([4, 2], [3]))

    # --- arguments ---

    def test_bad_arguments_exit_2_before_the_engine(self):
        for bad in (["--seeds", "2", "--seed", "5"], ["--seeds", "0"], ["--budget", "-1"], ["--validate", "-1"],
                    ["--attempts", "0"], ["--bench", "-1"], ["--moves", "swap"], ["--moves", "bench,swap"],
                    ["--moves", "jump"], ["--moves", "bench,bench"], ["--seed", "5", "--seed", "5"],
                    ["--pool-share", "0"], ["--pool-share", "0.5", "--hp-left", "10"], ["--date", "tomorrow"],
                    ["--acct", "one", "--uid", "5"], ["--boss", "0"]):
            code, _, err = self.go(*bad)
            self.assertEqual((code, self.calls), (2, []), bad)
        self.assertIn("--seed given twice with the same value: 5", self.go("--seed", "5", "--seed", "5")[2])
        self.assertIn("--moves swap: the mode plays one field", self.go("--moves", "swap")[2])
        self.assertIn("--seed and --seeds are exclusive", self.go("--seeds", "2", "--seed", "5")[2])
        self.assertEqual(self.go("--seed", "5", "--seed", "6", "--moves", "squares,bench", "--bench", "0")[0], 0)
        self.assertEqual((self.doc()["seeds"], self.doc()["moves"], self.doc()["bench"]),
                         ([5, 6], ["bench", "squares"], []))

    def test_artifacts_must_be_owned_and_not_in_the_team(self):
        code, _, err = self.go("--artifacts", "51", "99")
        self.assertEqual(code, 2)
        self.assertIn("--artifacts 99: not owned", err)
        code, _, err = self.go("--artifacts", "50", "51")
        self.assertEqual(code, 2)
        self.assertIn("--artifacts 50: already in the team", err)
        self.assertEqual(self.played(), 0)
        self.assertEqual(self.go("--artifacts", "52", "51")[0], 0)
        self.assertEqual(self.doc()["spare"], [52, 51])
        self.assertEqual(self.go()[0], 0)
        self.assertEqual(self.doc()["spare"], [51, 52])              # every owned one not in the team

    def test_out_inside_the_repository_is_refused(self):
        inside = str(Path(primal.__file__).resolve().parent / "r.json")
        code, _, err = self.go("--out", inside, out=False)
        self.assertEqual((code, self.calls), (2, []))
        self.assertIn("repository", err)
        self.assertFalse(Path(inside).exists())
        with mock.patch.object(modes, "results_folder", return_value=Path(primal.__file__).resolve().parent):
            code, _, err = self.go(out=False)                        # the default folder is checked too
        self.assertEqual((code, self.played()), (2, 0))

    def test_a_name_the_site_would_not_serve_exits_2_before_any_battle(self):
        f = self.file({"teams": [{"heroes": [1, 2], "squares": [1, 2]}]}, "x-0.4.json")
        code, _, err = self.go("--start", f, out=False)
        self.assertEqual((code, self.played()), (2, 0))
        self.assertIn("primal-lord-7-x-0.4.json", err)
        self.assertIn("only letters, digits, `_` and `-`", err)
        self.calls.clear()
        for name in ("a-0.4.json", "r.txt", "r", "_r.json", "a b.json", "a" * 102 + ".json"):
            code, _, err = self.go("--start", f, "--out", str(Path(self.td.name) / name), out=False)
            self.assertEqual((code, self.calls, self.played()), (2, [], 0), name)
            self.assertIn("only letters, digits, `_` and `-`", err)
        self.assertEqual(self.go("--start", f)[0], 0)                # an --out the site serves, from the same file

    def test_the_default_name_per_start_kind(self):
        folder = Path(self.td.name) / "modes" / "one"                # `modes.results_folder`: <base>/modes/<account>
        self.shares = self.three()
        f = self.file({"teams": [{"heroes": [1, 2], "squares": [1, 2]}]}, "my-team.json")
        for argv, name in (((), "primal-lord-7-own.json"), (("--start", "share:2"), "primal-lord-7-share2.json"),
                           (("--start", f), "primal-lord-7-my-team.json")):
            code, out, _ = self.go(*argv, out=False)
            self.assertEqual(code, 0)
            self.assertEqual(out.splitlines()[-1], f"result: {(folder / name).resolve()}")
            self.assertTrue((folder / name).is_file())

    def test_more_than_one_field_stops_by_name(self):
        for p in self.patches:
            if getattr(p, "attribute", None) == "hunt_fields":
                p.kwargs["return_value"] = {1: p.kwargs["return_value"][1], 2: p.kwargs["return_value"][1]}
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("boss 7 (group 700) has 2 fields: the climb plays one", err)

    def test_no_account_template_stops_by_name(self):
        self.patches.append(mock.patch.object(modes, "round_state", side_effect=ValueError("no stage template")))
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("no account template to build teams from: no stage template", err)

    # --- failures and interrupts ---

    def test_a_move_whose_battle_fails_is_rejected_and_counted(self):
        FakeLordScorer.none_heroes = (12,)
        code, out, _ = self.go("--budget", "400", "--seeds", "1", "--bench", "2", "--moves", "bench")
        self.assertEqual(code, 0)
        doc = self.doc()
        # hero 12 for hero 1; after hero 11 took hero 1's place, hero 12 for hero 11 (the same team: no new battle)
        # and for hero 2
        self.assertEqual(doc["failed_moves"], 3)
        self.assertEqual(doc["host_failures"], 2)
        self.assertEqual(doc["teams"][0]["heroes"], [11, 2])
        self.assertNotIn(12, doc["teams"][0]["heroes"])
        self.assertIn("host failures 2", out)
        self.assertIn({"field": 1, "damage": None, "pet_squares": [10, 9],
                       "team": {"heroes": [12, 2], "squares": [1, 2], "artifact": 50}}, doc["evaluated"])

    def test_the_start_failing_exits_1_and_writes_nothing(self):
        FakeLordScorer.none_heroes = (1,)
        code, out, err = self.go("--budget", "50")
        self.assertEqual(code, 1)
        self.assertIn("the start scores None on field 1 (host failures 1): nothing written", err)
        self.assertFalse(Path(self.out).exists())
        self.assertNotIn("result:", out)

    def test_ctrl_c_during_the_climb_writes_the_best_so_far(self):
        FakeLordScorer.interrupt_after = 4
        code, out, _ = self.go("--budget", "500", "--seeds", "1", "--validate", "3")
        self.assertEqual(code, 130)
        doc = self.doc()
        self.assertEqual((doc["stop"], doc["validation"]), ("interrupted", None))
        self.assertTrue(doc["teams"])
        self.assertTrue(doc["accepted"])                             # the first bench move was taken before it
        self.assertIn("stopped: interrupted;", out)
        self.assertIn("validation: skipped, the search was interrupted", out)
        self.assertEqual(self.played(), 4)

    def test_ctrl_c_before_anything_is_scored_writes_nothing(self):
        FakeLordScorer.init_error = KeyboardInterrupt()
        code, _, err = self.go("--budget", "50")
        self.assertEqual(code, 130)
        self.assertIn("interrupted while the engine started: nothing written", err)
        FakeLordScorer.init_error, FakeLordScorer.interrupt_after = None, 1
        code, _, err = self.go("--budget", "50")                     # on the start's second seed
        self.assertEqual(code, 130)
        self.assertIn("interrupted before the start was scored: nothing written", err)
        self.assertFalse(Path(self.out).exists())

    def test_ctrl_c_during_the_validation_leaves_it_null(self):
        FakeLordScorer.interrupt_after = 2
        code, out, _ = self.go("--seeds", "1", "--validate", "3")
        self.assertEqual(code, 130)
        self.assertEqual((self.doc()["stop"], self.doc()["validation"]), ("interrupted during validation", None))
        self.assertIn("validation: interrupted, left null in the result", out)

    # --- the pet squares ---

    def test_the_reserved_pet_squares_never_hold_a_hero(self):
        FakeLordScorer.camps, FakeLordScorer.with_unit = {1: 1, 2: 1}, (1,)
        FakeLordScorer.sweet = {1: 10, 2: 9}                         # the best squares are the two reserved ones
        self.battles = [self.battle(pets=(10, 9))]
        code, out, _ = self.go("--budget", "600", "--seeds", "1", "--no-pet-pass")
        self.assertEqual(code, 0)
        self.assertNotIn("pet pass", out)
        doc = self.doc()
        self.assertGreater(len(doc["evaluated"]), 40)
        self.assertTrue(any(e["team"]["squares"] != [1, 2] for e in doc["evaluated"]))
        for e in doc["evaluated"]:
            self.assertFalse({9, 10} & set(e["team"]["squares"]), e)
            self.assertEqual(e["pet_squares"], [10, 9])
        self.assertEqual(doc["pet_battles"], 0)
        self.assertEqual({p for _, _, p in FakeLordScorer.made[0].played}, {(10, 9)})
        self.assertEqual(doc["start"]["teams"][0]["pets"], [[901, 10], [951, 9]])

    def test_fewer_than_two_squares_left_for_the_pet_exits_2(self):
        for p in self.patches:
            if getattr(p, "attribute", None) == "hunt_fields":
                p.kwargs["return_value"] = {1: dict(p.kwargs["return_value"][1], free=(1, 2, 3))}
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("pet squares: 1 free squares are left beside the team", err)

    # --- the pet pass (step B4) ---

    def pet_start(self, unit=True, pets=(10, 9)):
        """The start is heroes 1 and 2 on squares 1 and 2, with camp pet 901 (and its unit 951) recorded on `pets`."""
        FakeLordScorer.camps, FakeLordScorer.with_unit = {1: 1, 2: 1}, ((1,) if unit else ())
        self.battles = [self.battle(pets=pets)]

    @staticmethod
    def pet_lines(out):
        return [ln for ln in out.splitlines() if ln.startswith("pet pass: ")]

    def placements(self):
        """The reserved pairs the scorer played, in order, each once."""
        return list(dict.fromkeys(p for _, _, p in FakeLordScorer.made[-1].played))

    def test_a_better_pet_placement_is_adopted_and_the_squares_round_runs_on_the_new_free_squares(self):
        self.pet_start()
        # hero 2's best square is the pet's own until the pet moves away
        FakeLordScorer.sweet, FakeLordScorer.pet_sweet = {2: 10}, {(8, 7): 30}
        code, out, _ = self.go("--budget", "500", "--seeds", "1", "--moves", "squares")
        self.assertEqual(code, 0)
        doc = self.doc()
        self.assertEqual([a["move"] for a in doc["accepted"]],
                         ["pet squares (10, 9) -> (8, 7)", "squares field 1 (1, 2) -> (1, 10)"])
        self.assertEqual(doc["teams"], [{"heroes": [1, 2], "squares": [1, 10], "artifact": 50,
                                         "pets": [[901, 8], [951, 7]], "pet_squares": [8, 7]}])
        self.assertEqual(doc["start"]["teams"], [{"heroes": [1, 2], "squares": [1, 2], "artifact": 50,
                                                  "pets": [[901, 10], [951, 9]], "pet_squares": [10, 9]}])
        was = 3500 + doc["seeds"][0] % 7
        self.assertEqual((doc["start"]["damage"], doc["damage"], doc["secs"]), ([was], [was + 40], [88.0]))
        self.assertEqual([a["key"] for a in doc["accepted"]], [[was, was + 30], [was + 30, was + 40]])
        # 8 squares beside the team: 56 ordered pairs without the one in place, in each of the two passes
        self.assertEqual(self.pet_lines(out),
                         [f"pet pass: tried 55 placements, adopted 8, 7 (+{((was + 30) / was - 1) * 100:.2f}%)",
                          "pet pass: tried 55 placements, none better"])
        self.assertEqual((doc["pet_battles"], doc["stop"], doc["failed_moves"]), (110, "local optimum", 0))
        self.assertEqual(doc["battles"] + doc["start_battles"], self.played())
        self.assertEqual(len(doc["evaluated"]), self.played())           # every battle once, the start first
        for e in doc["evaluated"]:
            self.assertFalse(set(e["team"]["squares"]) & set(e["pet_squares"]), e)
        self.assertIn({"field": 1, "team": {"heroes": [1, 2], "squares": [1, 10], "artifact": 50},
                       "pet_squares": [8, 7], "damage": [was + 40]}, doc["evaluated"])
        self.assertFalse(any(e["team"]["squares"] == [1, 10] and e["pet_squares"] == [10, 9] for e in doc["evaluated"]))
        line = next(ln for ln in out.splitlines() if ln.startswith("primal-lord: damage per seed: start "))
        self.assertIn(f"battles {doc['battles']} of budget 500; stopped: local optimum; accepted 2;", line)
        self.assertIn("  move 1: pet squares (10, 9) -> (8, 7) (damage per seed ", out)
        self.assertIn("  move 2: squares field 1 (1, 2) -> (1, 10) (damage per seed ", out)

    def test_a_second_pass_may_adopt_and_no_third_follows(self):
        self.pet_start()
        # the pair (2, 3) is open to the pet only after hero 2 has left square 2
        FakeLordScorer.sweet, FakeLordScorer.pet_sweet = {2: 10}, {(8, 7): 30, (2, 3): 50}
        code, out, _ = self.go("--budget", "500", "--seeds", "1", "--moves", "squares")
        self.assertEqual(code, 0)
        doc = self.doc()
        self.assertEqual([a["move"] for a in doc["accepted"]],
                         ["pet squares (10, 9) -> (8, 7)", "squares field 1 (1, 2) -> (1, 10)",
                          "pet squares (8, 7) -> (2, 3)"])
        self.assertEqual(doc["teams"][0]["pets"], [[901, 2], [951, 3]])
        self.assertEqual(len(self.pet_lines(out)), 2)
        self.assertIn("pet pass: tried 55 placements, adopted 2, 3 (+", self.pet_lines(out)[1])
        self.assertEqual(doc["pet_battles"], 110)
        # no round of square moves follows the second pass: its last placement is the last battle
        self.assertEqual(FakeLordScorer.made[0].played[-1][2], (9, 8))
        self.assertEqual(FakeLordScorer.made[0].templates[1]["pet_start"], (2, 3))
        self.assertEqual(doc["stop"], "local optimum")

    def test_no_better_placement_keeps_the_pet_and_ends_after_one_pass(self):
        self.pet_start()
        code, out, _ = self.go("--budget", "500", "--seeds", "2", "--moves", "squares")
        self.assertEqual(code, 0)
        doc = self.doc()
        self.assertEqual(self.pet_lines(out), ["pet pass: tried 55 placements, none better"])
        self.assertEqual((doc["accepted"], doc["pet_battles"], doc["stop"]), ([], 110, "local optimum"))
        self.assertEqual(doc["teams"], doc["start"]["teams"])
        self.assertEqual(doc["teams"][0]["pets"], [[901, 10], [951, 9]])
        self.assertEqual(FakeLordScorer.made[0].templates[1]["pet_start"], (10, 9))
        self.assertEqual(doc["battles"] + doc["start_battles"], self.played())

    def test_a_team_with_no_pet_plays_no_placement(self):
        code, out, _ = self.go("--budget", "500", "--seeds", "1", "--moves", "squares")
        self.assertEqual(code, 0)
        doc = self.doc()
        self.assertEqual(self.pet_lines(out), ["pet pass: no pet in this team"])
        self.assertEqual((doc["pet_battles"], doc["teams"][0]["pets"]), (0, []))
        self.assertEqual(len(self.placements()), 1)
        self.assertEqual(doc["battles"] + doc["start_battles"], self.played())

    def test_a_pet_with_no_unit_moves_one_square(self):
        self.pet_start(unit=False, pets=(10, None))
        FakeLordScorer.pet_sweet = {5: 40}
        code, out, _ = self.go("--budget", "500", "--seeds", "1", "--moves", "bench", "--bench", "0")
        self.assertEqual(code, 0)
        doc = self.doc()
        self.assertEqual(doc["start"]["teams"][0]["pets"], [[901, 10]])
        self.assertEqual(doc["teams"][0]["pets"], [[901, 5]])
        self.assertIn("pet pass: tried 7 placements, adopted 5, 9 (+", self.pet_lines(out)[0])
        # the first pass moves the pet only: the second reserved square stays 9 while it is free
        self.assertEqual(self.placements()[:8], [(10, 9), (3, 9), (4, 9), (5, 9), (6, 9), (7, 9), (8, 9), (9, 10)])
        # the second pass on the same team: 6 of its 7 placements were played before, so one battle
        self.assertEqual(self.pet_lines(out)[1], "pet pass: tried 7 placements, none better")
        self.assertEqual(self.placements()[8:], [(9, 5)])
        self.assertEqual(doc["pet_battles"], 8)
        # the round of square moves after the adoption runs whatever `--moves` names
        self.assertTrue(any(e["pet_squares"] == [5, 9] and e["team"]["squares"] != [1, 2] for e in doc["evaluated"]))
        self.assertEqual(doc["battles"] + doc["start_battles"], self.played())

    def test_the_budget_ending_in_a_pass_keeps_the_best_so_far_and_plays_no_partial_placement(self):
        self.pet_start()
        FakeLordScorer.pet_sweet = {(3, 5): 30, (8, 7): 99}          # the second placement, and one never reached
        code, out, _ = self.go("--budget", "7", "--seeds", "2", "--moves", "bench", "--bench", "0")
        self.assertEqual(code, 0)
        doc = self.doc()
        was = sum(doc["start"]["damage"])
        self.assertEqual(self.pet_lines(out),
                         [f"pet pass: tried 3 placements, adopted 3, 5 (+{((was + 60) / was - 1) * 100:.2f}%); the "
                          "budget ended the pass with 52 placements not tried"])
        self.assertEqual(doc["teams"][0]["pets"], [[901, 3], [951, 5]])
        self.assertEqual((doc["battles"], doc["pet_battles"], doc["stop"]), (6, 6, "budget"))
        self.assertEqual(self.placements(), [(10, 9), (3, 4), (3, 5), (3, 6)])
        count = Counter(p for _, _, p in FakeLordScorer.made[0].played)
        self.assertEqual(set(count.values()), {2})                   # every placement on both seeds, none on one
        self.assertIn("stopped: budget;", out)
        self.assertEqual(FakeLordScorer.made[0].templates[1]["pet_start"], (3, 5))
        self.assertEqual(self.go("--budget", "1", "--seeds", "2", "--moves", "bench", "--bench", "0")[0], 0)
        self.assertEqual((self.doc()["pet_battles"], self.doc()["stop"], self.played() - 8), (0, "budget", 2))
        code, out, _ = self.go()                                     # the start only: nothing to play a placement with
        self.assertEqual((code, self.doc()["battles"], self.doc()["stop"]), (0, 0, "budget"))
        self.assertIn("; stopped: no search was asked for; accepted 0;", out)
        self.assertNotIn("budget ended", out)
        self.assertEqual(self.pet_lines(out), [])

    def test_the_pet_pass_gets_the_budget_the_climb_left(self):
        self.pet_start()
        argv = ("--seeds", "1", "--moves", "artifact")
        self.assertEqual(self.go("--budget", "500", *argv, "--no-pet-pass")[0], 0)
        used = self.doc()["battles"]
        self.assertGreater(used, 0)
        self.assertEqual(self.go("--budget", str(used + 1), *argv)[0], 0)
        doc = self.doc()
        self.assertEqual((doc["battles"], doc["pet_battles"], doc["stop"]), (used + 1, 1, "budget"))

    def test_the_squares_round_gets_the_budget_the_pet_pass_left(self):
        self.pet_start()
        FakeLordScorer.pet_sweet = {(8, 7): 30}
        argv = ("--seeds", "1", "--moves", "artifact")
        self.assertEqual(self.go("--budget", "500", *argv, "--no-pet-pass")[0], 0)
        budget = self.doc()["battles"] + 55 + 3                      # the first pass whole, then 3 square moves
        self.assertEqual(self.go("--budget", str(budget), *argv)[0], 0)
        doc = self.doc()
        self.assertEqual((doc["battles"], doc["pet_battles"], doc["stop"]), (budget, 55, "budget"))
        self.assertEqual(doc["teams"][0]["pet_squares"], [8, 7])

    def test_no_pet_pass_leaves_the_pet(self):
        self.pet_start()
        FakeLordScorer.pet_sweet = {(8, 7): 30}
        code, out, _ = self.go("--budget", "500", "--seeds", "1", "--moves", "squares", "--no-pet-pass")
        self.assertEqual(code, 0)
        self.assertEqual(self.pet_lines(out), [])
        self.assertEqual(self.placements(), [(10, 9)])
        self.assertEqual((self.doc()["pet_battles"], self.doc()["teams"][0]["pets"]), (0, [[901, 10], [951, 9]]))

    def test_ctrl_c_during_the_pet_pass_writes_the_best_so_far(self):
        self.pet_start()
        FakeLordScorer.pet_sweet = {(3, 5): 30, (8, 7): 99}
        FakeLordScorer.interrupt_after = 7                           # on the second seed of the third placement
        code, out, _ = self.go("--budget", "500", "--seeds", "2", "--moves", "bench", "--bench", "0", "--validate", "2")
        self.assertEqual(code, 130)
        doc = self.doc()
        self.assertEqual((doc["stop"], doc["validation"]), ("interrupted", None))
        self.assertEqual(doc["teams"][0]["pets"], [[901, 3], [951, 5]])
        self.assertEqual((doc["battles"], doc["pet_battles"]), (4, 4))        # the placement cut short is not charged
        self.assertEqual([e["pet_squares"] for e in doc["evaluated"]], [[10, 9], [3, 4], [3, 5]])
        self.assertIn("pet pass: tried 2 placements, adopted 3, 5 (+", self.pet_lines(out)[0])
        self.assertEqual(len(self.pet_lines(out)), 1)
        self.assertIn("stopped: interrupted;", out)
        self.assertIn("validation: skipped, the search was interrupted", out)
        self.assertEqual(self.played(), 7)

    def test_a_placement_whose_battle_fails_is_skipped_and_counted(self):
        self.pet_start()
        FakeLordScorer.none_pets = ((3, 4), (8, 7))
        FakeLordScorer.pet_sweet = {(8, 7): 99, (3, 6): 5}
        code, out, _ = self.go("--budget", "500", "--seeds", "2", "--moves", "bench", "--bench", "0", "--no-pet-pass")
        base = self.doc()
        code, out, _ = self.go("--budget", "500", "--seeds", "2", "--moves", "bench", "--bench", "0")
        self.assertEqual(code, 0)
        doc = self.doc()
        self.assertEqual(doc["failed_moves"] - base["failed_moves"], 2)
        self.assertEqual(doc["host_failures"], 2)
        self.assertEqual(doc["teams"][0]["pets"], [[901, 3], [951, 6]])           # never a failed placement
        self.assertIn({"field": 1, "team": {"heroes": [1, 2], "squares": [1, 2], "artifact": 50}, "pet_squares": [3, 4],
                       "damage": None}, doc["evaluated"])
        self.assertIn("pet pass: tried 55 placements, adopted 3, 6 (+", self.pet_lines(out)[0])
        self.assertIn("host failures 2", out)

    def test_the_file_read_back_puts_the_pet_on_the_adopted_squares(self):
        self.pet_start()
        FakeLordScorer.sweet, FakeLordScorer.pet_sweet = {2: 10}, {(8, 7): 30}
        first = str(Path(self.td.name) / "first.json")
        self.out = first
        self.assertEqual(self.go("--budget", "500", "--seed", "77", "--moves", "squares")[0], 0)
        a = self.doc(first)
        self.assertEqual(a["teams"][0]["pets"], [[901, 8], [951, 7]])
        self.out = str(Path(self.td.name) / "second.json")
        self.assertEqual(self.go("--start", first)[0], 0)
        b = self.doc()
        self.assertEqual((b["teams"], b["start"]["teams"], b["seeds"], b["damage"]),
                         (a["teams"], a["teams"], [77], a["damage"]))
        self.assertEqual(self.placements(), [(8, 7)])
        self.assertEqual(b["evaluated"][0]["pet_squares"], [8, 7])

    def test_validate_plays_the_start_on_its_pet_squares_and_the_best_on_its_own(self):
        self.pet_start()
        FakeLordScorer.pet_sweet = {(8, 7): 30}
        code, out, _ = self.go("--budget", "500", "--seeds", "1", "--moves", "bench", "--bench", "0", "--validate", "2")
        self.assertEqual(code, 0)
        doc = self.doc()
        v = doc["validation"]
        held = winprob.fresh_seeds(2, exclude=doc["seeds"])
        self.assertEqual((v["seeds"], v["battles"], v["verdict"]), (held, 4, "better"))   # one team, two placements
        self.assertEqual(v["start"]["damage"], [3500 + sd % 7 for sd in held])
        self.assertEqual(v["best"]["damage"], [3530 + sd % 7 for sd in held])
        self.assertEqual([(sd, p) for _, sd, p in FakeLordScorer.made[0].played if sd in held],
                         [(sd, p) for sd in held for p in ((10, 9), (8, 7))])
        self.assertEqual(doc["battles"] + doc["start_battles"] + 4, self.played())

    # --- the pool ---

    def test_pool_share_is_played_and_written(self):
        code, out, _ = self.go("--pool-share", "0.4")
        self.assertEqual(code, 0)
        self.assertEqual(FakeLordScorer.made[0].hp, (400_000, 1_000_000))
        doc = self.doc()
        self.assertEqual((doc["hp_left"], doc["hp_max"], doc["pool_share"], doc["pool_source"]),
                         (400_000, 1_000_000, 0.4, "--pool-share"))
        self.assertIn("  pool: 40.00% (400000 of 1000000), --pool-share", out)
        self.assertEqual(self.go("--hp-left", "123")[0], 0)
        self.assertEqual((self.doc()["hp_left"], self.doc()["pool_source"]), (123, "--hp-left"))
        code, _, err = self.go("--hp-left", "1000002")
        self.assertEqual(code, 2)
        self.assertIn("above the max HP of boss 7", err)
        code, _, err = self.go("--pool-share", "0.0000001")
        self.assertEqual(code, 2)
        self.assertIn("less than 1 HP", err)

    def test_no_reading_plays_the_full_pool_and_says_so(self):
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertIn("  pool: no reading, the full pool is played", out)
        self.assertEqual(FakeLordScorer.made[0].hp, (1_000_000, 1_000_000))
        self.assertEqual((self.doc()["hp_left"], self.doc()["pool_share"], self.doc()["pool_source"]),
                         (1_000_000, 1.0, "no reading: the full pool"))

    def test_the_newest_reading_is_played_and_a_dead_boss_is_not(self):
        self.rows = [row("panel", 7, 900_000, ms=1000, d="/x/old"), row("hp", 7, 600_000, ms=2000, d="/x/new")]
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(FakeLordScorer.made[0].hp, (600_000, 1_000_000))
        self.assertIn("  pool: 60.00% (600000 of 1000000), loadBossHp reply in new, ", out)
        self.assertEqual(self.doc()["pool_source"].split(",")[0], "loadBossHp reply in new")
        self.rows = [row("panel", 7, 0, ms=3000, dead=True)]
        code, _, err = self.go()
        self.assertEqual(code, 2)
        self.assertIn("is of a dead boss: no battle can be played; give --pool-share or --hp-left", err)
        self.assertEqual(self.go("--pool-share", "1")[0], 0)

    # --- the validation and the yardsticks ---

    def test_validate_plays_both_sides_on_held_out_seeds(self):
        code, out, _ = self.go("--budget", "200", "--seeds", "2", "--bench", "1", "--moves", "bench", "--validate", "4",
                               "--attempts", "2")
        self.assertEqual(code, 0)
        doc = self.doc()
        v = doc["validation"]
        held = winprob.fresh_seeds(4, exclude=doc["seeds"])
        self.assertEqual((v["seeds"], v["failed_seeds"], v["battles"], v["verdict"]), (held, [], 8, "better"))
        self.assertEqual(v["start"]["damage"], [3500 + sd % 7 for sd in held])
        self.assertEqual(v["best"]["damage"], [14500 + sd % 7 for sd in held])
        for side in ("start", "best"):
            self.assertEqual(v[side]["stats"], primal_starts.stats(v[side]["damage"], 2))
        self.assertEqual(doc["battles"] + doc["start_battles"] + 8, self.played())   # not charged to the budget
        self.assertIn("validation: 4 of 4 held-out seeds: start mean 3.50", out)
        self.assertIn("expected best of 2 ", out)
        self.assertIn(": better; 8 battles", out)

    def test_validate_drops_a_seed_where_a_side_fails_and_says_same_teams_for_the_start(self):
        held = winprob.fresh_seeds(3, exclude=[5])
        FakeLordScorer.none_seeds = (held[1],)
        code, out, _ = self.go("--seed", "5", "--validate", "3")
        self.assertEqual(code, 0)
        v = self.doc()["validation"]
        self.assertEqual((v["seeds"], v["failed_seeds"], v["battles"], v["verdict"]),
                         (held, [held[1]], 3, "same teams"))
        self.assertEqual(v["start"]["damage"], v["best"]["damage"])
        self.assertEqual(len(v["best"]["damage"]), 2)
        self.assertIn("validation: 2 of 3 held-out seeds: ", out)
        FakeLordScorer.none_seeds = tuple(held)
        code, out, _ = self.go("--seed", "5", "--validate", "3")
        v = self.doc()["validation"]
        self.assertEqual((v["start"], v["best"], v["verdict"]), (None, None, "not played"))
        self.assertIn("validation: 0 of 3 held-out seeds: not played; 3 battles", out)

    def test_the_against_line(self):
        self.shares = [share_entry([8, 9], damage=70_000), share_entry([4, 5], damage=7_000, sha="b")]
        self.battles = [self.battle(damage=1750), self.battle(ms=1, damage=1000),
                        self.battle(ms=2, damage=10 ** 9, group=800)]
        code, out, _ = self.go("--seed", "7")                        # seed 7: the team's damage is 3500 exactly
        self.assertEqual(code, 0)
        self.assertIn("against: own best recorded 1.750e+03 (2.00 times); lowest stored shared lineup 7.000e+03 "
                      "(50.0%); reward thresholds passed 1 of 3\n", out)
        code, out, _ = self.go("--seed", "7", "--budget", "100", "--bench", "1", "--moves", "bench", "--validate", "2")
        line = next(ln for ln in out.splitlines() if ln.startswith("against: "))
        self.assertIn("reward thresholds passed 2 of 3 (by the held-out mean)", line)
        self.shares, self.battles = None, [self.battle(group=800)]
        code, out, _ = self.go("--seed", "7")
        self.assertIn("against: no own recorded battle of the boss; no stored shared lineup; reward thresholds "
                      "passed 1 of 3\n", out)
        self.assertIn("bench: 9 heroes; by power only: no shared lineup of type 3 for group 700", out)

    def test_the_against_line_goes_by_the_held_out_mean(self):
        self.shares, self.battles = [share_entry([8, 9], damage=100)], [self.battle(damage=10)]
        held = [3500 + sd % 7 for sd in winprob.fresh_seeds(2, exclude=[7])]
        mean = sum(held) / 2
        self.assertNotEqual(mean, 3500)                              # the search's own mean on seed 7
        code, out, _ = self.go("--seed", "7", "--validate", "2")
        self.assertEqual(code, 0)
        self.assertIn(f"({mean / 10:.2f} times); lowest stored shared lineup 1.000e+02 ({mean:.1f}%)", out)

    def test_validate_drops_a_seed_where_only_the_best_fails(self):
        start, best = ((1, 2), (1, 2), 50), ((1, 3), (1, 2), 50)
        scorer = SimpleNamespace(set_pets=lambda pair: None,
                                 play=lambda f, team, sd: None if team == best and sd == 11 else 100 * sum(team[0]))
        v = primal.lord_validate(scorer, start, (10, 9), best, (10, 9), [10, 11, 12], 3)
        self.assertEqual((v["failed_seeds"], v["battles"], v["verdict"]), ([11], 6, "better"))
        self.assertEqual((v["start"]["damage"], v["best"]["damage"]), ([300, 300], [400, 400]))

    def test_a_hired_hero_in_the_best_team_is_named(self):
        self.acc["user"].voidRent = SimpleNamespace(heroes=[SimpleNamespace(heroID=2, ts=self.T0),
                                                            SimpleNamespace(heroID=9, ts=self.T0)])
        code, out, _ = self.go()
        self.assertEqual(code, 0)
        hired = [ln for ln in out.splitlines() if ln.startswith("hired hero in the best team: ")]
        self.assertEqual(hired, [f"hired hero in the best team: hero 2 (the hire ends "
                                 f"{modes.date_text(self.T0 + 30 * DAY)} UTC)"])
        self.acc["user"].voidRent = SimpleNamespace(heroes=[SimpleNamespace(heroID=9, ts=self.T0)])
        self.assertNotIn("hired hero in the best team", self.go()[1])


class PetPass(unittest.TestCase):
    """`primal.pet_pass` on a made-up team and scores (OPT-59 step B4): no scorer."""
    TEAM = ((1, 2), (1, 2), 50)

    def run_pass(self, scores, cands, left=100, cost=2, seen=None, stop_after=None):
        seen = {(self.TEAM, (10, 9)): (100, 100), **(seen or {})}
        calls = []

        def score_at(pair):
            calls.append(pair)
            if stop_after is not None and len(calls) > stop_after:
                return None                                         # interrupted: nothing is written
            seen[(self.TEAM, pair)] = scores.get(pair, (100, 100))
            return seen[(self.TEAM, pair)]
        got = primal.pet_pass(score_at, seen, self.TEAM, (10, 9), cands, left, cost,
                              lambda: stop_after is not None and len(calls) > stop_after)
        return got, calls

    def test_the_highest_strictly_higher_sum_is_adopted_the_earliest_on_a_tie(self):
        cands = [(3, 4), (3, 5), (3, 6), (4, 3)]
        got, calls = self.run_pass({(3, 5): (160, 80), (3, 6): (120, 120), (4, 3): (100, 101)}, cands)
        self.assertEqual((got["pets"], got["scores"], got["tried"], got["battles"], got["failed"], got["ran_out"]),
                         ((3, 5), (160, 80), 4, 8, 0, False))
        self.assertEqual(got["skipped"], 0)
        self.assertEqual((calls, [p for p, _ in got["played"]]), (cands, cands))
        got, _ = self.run_pass({(3, 4): (100, 100), (3, 5): (99, 100)}, cands[:2])      # equal is not better
        self.assertEqual((got["pets"], got["scores"]), (None, (100, 100)))

    def test_a_higher_best_seed_with_a_lower_sum_is_not_adopted(self):
        got, _ = self.run_pass({(3, 4): (150, 40), (3, 5): (101, 100)}, [(3, 4), (3, 5)])
        self.assertEqual((got["pets"], got["scores"]), ((3, 5), (101, 100)))

    def test_a_placement_already_played_costs_nothing(self):
        seen = {(self.TEAM, (3, 4)): (300, 300), (self.TEAM, (3, 5)): None, (((1, 3), (1, 2), 50), (3, 6)): (900, 900)}
        got, calls = self.run_pass({}, [(3, 4), (3, 5), (3, 6)], left=2, seen=seen)
        self.assertEqual(calls, [(3, 6)])                           # the other team's score of (3, 6) is not this one's
        self.assertEqual((got["pets"], got["tried"], got["battles"], got["failed"], got["ran_out"]),
                         ((3, 4), 3, 2, 0, False))

    def test_the_budget_ends_the_pass_before_a_placement_it_cannot_hold(self):
        got, calls = self.run_pass({(3, 5): (500, 500)}, [(3, 4), (3, 5), (3, 6)], left=3)
        self.assertEqual((calls, got["pets"], got["tried"], got["skipped"], got["battles"], got["ran_out"]),
                         ([(3, 4)], None, 1, 2, 2, True))
        got, calls = self.run_pass({}, [(3, 4)], left=1)
        self.assertEqual((calls, got["tried"], got["battles"], got["ran_out"]), ([], 0, 0, True))
        got, calls = self.run_pass({}, [], left=0)
        self.assertEqual((got["pets"], got["tried"], got["ran_out"]), (None, 0, False))

    def test_a_failed_placement_is_skipped_and_counted_and_an_interrupt_keeps_the_best_so_far(self):
        got, _ = self.run_pass({(3, 4): None, (3, 5): (101, 100)}, [(3, 4), (3, 5)])
        self.assertEqual((got["pets"], got["failed"], got["tried"], got["battles"]), ((3, 5), 1, 2, 4))
        self.assertEqual(got["played"], [((3, 4), None), ((3, 5), (101, 100))])
        got, calls = self.run_pass({(3, 4): (200, 200), (3, 5): (900, 900)}, [(3, 4), (3, 5), (3, 6)], stop_after=1)
        self.assertEqual((calls, got["pets"], got["tried"], got["battles"], got["ran_out"]),
                         ([(3, 4), (3, 5)], (3, 4), 1, 2, False))


class GameConfig(unittest.TestCase):
    """On the game files (skipped without the decoded pack): properties of the mode's config."""

    def test_every_boss_has_a_group_a_positive_max_hp_and_ascending_thresholds(self):
        from gamelab import paths
        from gamelab.sim import host
        hot = paths.hotupdate_work_dir()
        env = {"GAMELAB_WORK_DIR": str(hot)} if hot.is_dir() and not os.environ.get("GAMELAB_WORK_DIR") else {}
        with mock.patch.dict(os.environ, env):
            try:
                if not host.available():
                    self.skipTest("no decoded pack")
                with modes.quiet():
                    lua = host.new_runtime()
                    host.load(lua)
            except unittest.SkipTest:
                raise
            except Exception as e:
                self.skipTest(f"no hosted runtime: {e}")
            conf = primal.read_config(lua)
            bosses = conf["bosses"]
            if not bosses:
                self.skipTest("this pack has no MegaBoss table")
            groups = [b["group"] for b in bosses.values()]
            self.assertEqual(len(set(groups)), len(groups))
            for boss, b in bosses.items():
                self.assertGreater(b["group"], 0, boss)
                self.assertIs(type(b["hp_max"]), int, boss)
                self.assertGreater(b["hp_max"], 0, boss)
                self.assertTrue(b["thresholds"], boss)
                self.assertTrue(all(type(x) is int for x in b["thresholds"]), boss)
                self.assertTrue(all(a < c for a, c in zip(b["thresholds"], b["thresholds"][1:])), boss)
                self.assertEqual(primal.first_wave(lua, b["group"]) > 0, True, boss)
                self.assertIs(type(primal.boss_unit(lua, b["group"])), int, boss)
                self.assertGreater(primal.boss_unit(lua, b["group"]), 0, boss)
            for sid, (boss, active, debrief) in conf["schedules"].items():
                self.assertIn(boss, bosses, sid)
                self.assertLess(active, debrief, sid)
            self.assertGreaterEqual(conf["cd"]["max"], conf["cd"]["add"])
            self.assertGreater(conf["cd"]["add"], 0)


if __name__ == "__main__":
    unittest.main()
