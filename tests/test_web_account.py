"""gamelab.web.account, `tools.web account` and the account pages on an invented cache. Every machine dependency (the
host, lupa, the captures, the pack and engine hashes) is mocked: no game files and no work folder are needed."""
import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.paths import REPO_ROOT
from gamelab.web import account, account_pages, hero_pages, levels, server, store
from tests.test_web_hero_pages import XSS, seed_heroes
from tests.web_nav import nav_links
from tools import web

UID = 424242
TIDS = (1, 2, 3)


def roster(n=3, ep_gs=1000):
    return [{"tid": t, "level": 100 + t, "epLevel": 200 + t, "quality": 3, "gs": 50 + t, "epGs": ep_gs + t}
            for t in TIDS[:n]]


def unit(tid, gs=None, **kw):
    u = {"tid": tid, "level": 100 + tid, "epLevel": 200 + tid, "quality": 3, "fixed_attribs": {"ATK": 5.0, "HP": 0},
         "attribs": {"ATK": 7.5, "HP": 100.0}, "gs": 1000 + tid if gs is None else gs}
    u.update(kw)
    return u


NUMBERS = {"tid": 1, "level": 2, "epLevel": 3, "quality": 4, "exclusiveLevel": 5, "skinID": 6,
           "exclusiveActivated": 7, "hasGloryWing": 8, "gemIDs": 9}


def hero_obj(tid, level=100, ep=0, quality=3, **kw):
    """A login hero as the protobuf object `account.hero_levels` reads."""
    h = {"tid": tid, "level": level, "epLevel": ep, "quality": quality, "exclusiveLevel": 0, "skinID": 0,
         "exclusiveActivated": False, "hasGloryWing": False, "gemIDs": (4, 5)}
    h.update(kw)
    return SimpleNamespace(**h)


def login(ms, n, folder, heroes, uid=UID):
    return (ms, n, folder, SimpleNamespace(uid=uid, heroes=heroes))


def hero_descriptor(**gone):
    """A fake `msg.Hero` descriptor: right for the levels reader unless a name is in `gone`."""
    fields = {}
    for name, num in NUMBERS.items():
        if name in gone:
            continue
        fields[name] = SimpleNamespace(number=num, type=8 if name in levels.FLAGS else 13, label=3 if name == "gemIDs" else 1)
    return SimpleNamespace(fields_by_name=fields)


class Pure(unittest.TestCase):
    def test_hero_doc_compares_only_with_season_growth_and_a_recorded_value(self):
        h = {"tid": 1, "gs": 9, "epGs": 1001}
        self.assertTrue(account.hero_doc(h, unit(1), True)["equal"])
        self.assertFalse(account.hero_doc(h, unit(1, gs=1002), True)["equal"])
        self.assertIsNone(account.hero_doc(h, unit(1), False)["equal"])  # a rule without UseEpGrowth compares nothing
        self.assertIsNone(account.hero_doc({"tid": 1, "gs": 9, "epGs": 0}, unit(1), True)["equal"])
        self.assertFalse(account.hero_doc(h, {**unit(1), "gs": None}, True)["equal"])
        self.assertEqual(set(account.hero_doc(h, unit(1), True)),
                         {"hero", "level", "epLevel", "quality", "played", "fixed_attribs", "attribs", "power", "epGs", "gs",
                          "equal", "pre_ceil", "boundary", "gap"})

    def test_summary_counts_and_says_when_nothing_is_compared(self):
        docs = [account.hero_doc(h, unit(h["tid"]), True) for h in roster()]
        self.assertEqual(account.summary(docs, True, 4, 3, {}),
                         ["account heroes: 3 of 3 probed (errors 0)",
                          "season power: engine equals the login's for 3 of 3; off by one 0; other misses 0",
                          "levels: the engine played the login's level for 3 of 3 heroes, season level 3 of 3, quality 3 of 3"])
        docs = [account.hero_doc(h, unit(h["tid"]), False) for h in roster()]
        self.assertEqual(account.summary(docs, False, 5, 3, {})[1], "season power: not compared: rule 5 has no UseEpGrowth")
        self.assertEqual(account.summary(docs, False, 5, 3, {})[2], account.levels_line(docs))
        self.assertEqual(account.summary(docs[:2], False, 5, 3, {"x": 1})[0], "account heroes: 2 of 3 probed (errors 1)")

    def test_hero_doc_stores_the_logins_values_and_the_units_as_played(self):
        d = account.hero_doc({"tid": 1, "level": 12, "epLevel": 5, "quality": 3}, unit(1, level=12, epLevel=0, quality=3), True)
        self.assertEqual((d["level"], d["epLevel"], d["quality"]), (12, 5, 3))
        self.assertEqual(d["played"], {"level": 12, "epLevel": 0, "quality": 3})
        d = account.hero_doc({"tid": 1}, unit(1), True)
        self.assertEqual((d["level"], d["epLevel"], d["quality"]), (None, None, None))
        self.assertEqual(d["played"]["level"], 101)
        d = account.hero_doc({"tid": 1, "level": 7}, unit(1, level=None), True)
        self.assertEqual((d["level"], d["played"]["level"]), (7, None))
        self.assertEqual(account.ACCOUNT_VERSION, 2)

    def test_levels_line(self):
        def doc(login_vals, played_vals):
            return {"level": login_vals[0], "epLevel": login_vals[1], "quality": login_vals[2],
                    "played": dict(zip(("level", "epLevel", "quality"), played_vals))}
        head = "levels: the engine played the login's level for "
        docs = [doc((1, 2, 3), (1, 2, 3)), doc((4, 5, 6), (4, 5, 6))]
        self.assertEqual(account.levels_line(docs), head + "2 of 2 heroes, season level 2 of 2, quality 2 of 2")
        docs = [doc((1, 2, 3), (1, 0, 3)), doc((4, 5, 6), (4, 0, 6))]
        self.assertEqual(account.levels_line(docs), head + "2 of 2 heroes, season level 0 of 2, quality 2 of 2")
        docs = [doc((None, 2, 3), (None, 2, 9)), {"level": 1, "epLevel": 1, "quality": 1}]
        self.assertEqual(account.levels_line(docs), head + "0 of 2 heroes, season level 1 of 2, quality 0 of 2")
        self.assertEqual(account.levels_line([]), head + "0 of 0 heroes, season level 0 of 0, quality 0 of 0")

    def test_logins_of_another_uid_are_left_out_and_equal_times_rank_the_account_folders_newer(self):
        cap = [login(2000, 5, "/w/cap2", [hero_obj(1)]), login(1000, 1, "/w/cap1", [hero_obj(1, level=7)]),
               login(3000, 6, "/w/cap3", [hero_obj(1)], uid=UID + 1)]
        extra = [login(2000, 1, "C:\\w\\fetch1\\", [hero_obj(1, level=9)])]
        got = account.account_logins(cap, extra, UID)
        self.assertEqual([(ms, name) for ms, name, _ in got], [(1000, "cap1"), (2000, "cap2"), (2000, "fetch1")])
        self.assertEqual(got[0][2][1]["level"], 7)
        self.assertEqual(got[2][2][1]["level"], 9)
        self.assertEqual(account.account_logins(cap, extra, UID + 2), [])

    def test_hero_levels_reads_every_field_of_the_object(self):
        r = account.hero_levels(hero_obj(5, level=12, exclusiveActivated=True, skinID=3, gemIDs=[1, 2]))
        self.assertEqual(list(r), list(levels.FIELDS))
        self.assertEqual((r["tid"], r["skinID"], r["exclusiveActivated"], r["hasGloryWing"], r["gemIDs"]), (5, 3, True, False, [1, 2]))

    def test_a_failed_probe_is_retried_once_on_a_fresh_runtime_then_counted_without_numbers(self):
        calls, resets = [], []

        def play(h):
            calls.append(h["tid"])
            if h["tid"] == 1 and calls.count(1) == 1:
                raise RuntimeError("hiccup")  # first try only
            if h["tid"] == 2:
                raise ValueError(f"hero {h['tid']} at level 5000 broke")
            return unit(h["tid"])
        got, errors = account.measure(roster(), play, lambda: resets.append(1))
        self.assertEqual([h["tid"] for h, _ in got], [1, 3])
        self.assertEqual(calls, [1, 1, 2, 2, 3])
        self.assertEqual(len(resets), 3)  # after the hiccup and after both tries of hero 2
        self.assertEqual(errors, {"ValueError: hero N at level N broke": 1})

    def test_hero_and_subordinate_both_carry_a_player_key_so_the_unit_is_matched_by_tid(self):
        host = SimpleNamespace(stage=lambda lua, group, heroes, **kw: {"data": {}}, run=lambda lua, msg, ults=None: None)
        units = [unit(70), unit(1), unit(1, gs=5)]  # a subordinate (70) first, the hero, then a second unit of the hero
        lua = mock.MagicMock()
        lua.eval.return_value = lambda tid: 500.5 if tid == 1 else False
        with mock.patch.dict(sys.modules, {"gamelab.sim.host": host}), \
                mock.patch("gamelab.sim.host", host, create=True), \
                mock.patch("gamelab.web.account.new_runtime", return_value=lua), \
                mock.patch("gamelab.web.heroes.battle_units", return_value=units):
            play, reset = account.make_play(77, 4, UID, {})
            self.assertEqual(play({"tid": 1})["tid"], 1)
            self.assertEqual(play({"tid": 1})["pre_ceil"], 500.5)
            self.assertEqual(play({"tid": 1})["gs"], 1001)  # the first unit with the tid
            self.assertEqual(units[0]["tid"], 70)
            with self.assertRaises(Exception):
                play({"tid": 9})  # no unit with that tid is an error, not a neighbour's power


    def test_two_whole_numbers_that_differ_by_one_are_no_miss_at_any_distance(self):
        def doc(gs, pre, login, use_ep=True):
            return account.hero_doc({"tid": 1, "gs": 9, "epGs": login}, {**unit(1, gs=gs), "pre_ceil": pre}, use_ep)
        # (engine, the value before its ceil, login) -> (off by one, the distance to the whole number between, a miss)
        for args, off, gap, miss in (((500, 499.998, 500), False, None, 0),       # equal
                                     ((500, 499.96, 501), True, 0.04, 0),       # the engine one under
                                     ((500, 499.5, 501), True, 0.5, 0),           # however far the value is
                                     ((501, 500.2, 500), True, 0.2, 0),       # one over
                                     ((500, 500.0, 501), True, 0.0, 0),
                                     ((500, None, 501), True, None, 0),           # no value before the ceil recorded
                                     ((500, 499.998, 502), False, None, 1),       # two apart
                                     ((502, 501.002, 500), False, None, 1),
                                     ((None, None, 500), False, None, 1),         # the engine gave no power
                                     ((500, 499.998, 0), False, None, 0),         # no recorded power: not compared
                                     ((500, 499.998, 502, False), False, None, 0)):  # a rule without season growth
            with self.subTest(args):
                d = doc(*args)
                self.assertEqual((d["boundary"], account.other_misses([d])), (off, miss))
                if gap is None:
                    self.assertIsNone(d["gap"])
                else:
                    self.assertAlmostEqual(d["gap"], gap, places=9)

    def test_off_by_one_is_counted_apart_from_other_misses(self):
        h = {"tid": 1, "gs": 9, "epGs": 1002}
        edge = account.hero_doc(h, {**unit(1, gs=1001), "pre_ceil": 1000.9979}, True)
        far = account.hero_doc(h, {**unit(1, gs=1001), "pre_ceil": 999.5}, True)
        two = account.hero_doc(h, {**unit(1, gs=1000), "pre_ceil": 999.9999}, True)
        none = account.hero_doc(h, unit(1, gs=1001), True)  # no pre-ceil value recorded
        self.assertEqual([d["boundary"] for d in (edge, far, two, none)], [True, True, False, True])
        docs = [edge, far, two, none, account.hero_doc({**h, "epGs": 1001}, unit(1), True)]
        self.assertEqual(account.other_misses(docs), 1)
        self.assertEqual(account.summary(docs, True, 4, 5, {})[1],
                         "season power: engine equals the login's for 1 of 5; off by one 3 (largest distance to the whole number "
                         "between: 1.5 units); other misses 1")

    def test_read_errors_map_to_fixed_messages_without_uids(self):
        msg = account.read_error(ValueError("no login of uid 424242 in the captures (uids seen: [111, 222, 333])"))
        self.assertEqual(msg, "no login of the requested uid in the captures (3 uids seen)")
        self.assertEqual(account.read_error(ValueError("no login reply (Dn_User) in the captures")),
                         "no login reply (Dn_User) in the captures")
        other = account.read_error(ValueError("--account-from /x/777: not a folder"))
        self.assertNotIn("777", other)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "web"
        self.db = store.open_store(self.dir, check_same_thread=False)
        self.addCleanup(self.db.close)
        with self.db:
            self.db.execute("INSERT INTO stages VALUES (30, 1, 1, 1, 'k', 's', 't', 3000, 9, 9)")
            self.db.execute("INSERT INTO stages VALUES (25, 1, 1, 1, 'k', 's', 't', 2500, 4, 9)")
            self.db.execute("INSERT INTO stages VALUES (20, 1, 1, 1, 'k', 's', 't', 2000, 4, 9)")
            self.db.execute("INSERT INTO stages VALUES (10, 1, 1, 1, 'k', 's', 't', 1000, 6, 9)")
            store.set_meta(self.db, pack_hash="P", engine_digest="E")

    def rows(self):
        return self.db.execute("SELECT hero, json FROM account ORDER BY hero").fetchall()

    def meta(self):
        return {k: v for k, v in self.db.execute("SELECT key, value FROM meta WHERE key LIKE 'account_%'")}


class CliBase(Base):
    def run_cli(self, argv=(), template=True, use_ep=True, play=None, stale=False, roster_rows=None, rule=9, read_error=None,
                logins=None, extra_logins=(), user_ms=1_700_000_000_000, descriptor=None, folders=(), name=None, table=None, patches=(),
                captures="/nonexistent"):
        data = SimpleNamespace(attrRuleID=rule, self=SimpleNamespace(players=[{"jobEquips": [1], "fairies": [2],
                                                                                "heroes": [], "uid": UID}]))
        acc = {"user": SimpleNamespace(heroes=roster() if roster_rows is None else roster_rows), "uid": UID,
               "data": data if template else None, "user_ms": user_ms, "template_ms": 1_700_000_120_000,
               "note": f"uid {UID}", "name": name}
        resets = []
        if logins is None:
            logins = [login(user_ms, 1, "/w/capture-a", [hero_obj(t) for t in TIDS])]
        self.pool = SimpleNamespace(FindMessageTypeByName=lambda name: descriptor or hero_descriptor())
        self.scans = []

        def scan(dirs, pool, key):
            self.scans.append(list(dirs))
            return (list(extra_logins) if self.scans[-1] == list(folders) and folders else logins), [], None

        def default_play(h):
            return unit(h["tid"])
        out, err = io.StringIO(), io.StringIO()
        stack = contextlib.ExitStack()
        with stack:
            for target, kw in (("gamelab.sim.host.available", {"return_value": True}),
                               ("gamelab.sim.host.pool", {"return_value": self.pool}),
                               ("tools.lineup.scan_captures", {"side_effect": scan}),
                               ("tools.lineup.account_folders", {"return_value": list(folders)}),
                               ("tools.web._art_root", {"return_value": Path(self.tmp.name) / "art"}),  # never this machine's work folder
                               ("gamelab.sim.host.lua_shape", {"side_effect": lambda m: m}),
                               ("gamelab.server.codec.request_key", {"return_value": b"k"}),
                               ("tools.lineup.pack_hash", {"return_value": "OTHER" if stale else "P"}),
                               ("tools.history.engine_digest", {"return_value": "E"}),
                               ("tools.accounts.read_account", {"side_effect": read_error} if read_error else {"return_value": acc}),
                               ("gamelab.accounts.load", {"return_value": table or {}}),
                               ("tools.lineup.play_account", {"return_value": (data, {})}),
                               ("tools.lineup.account_state", {"return_value": "hash"}),
                               ("gamelab.web.account.use_ep_map", {"side_effect": lambda rules: {r: use_ep for r in rules}}),
                               ("gamelab.web.account.make_play", {"return_value": (play or default_play, lambda: resets.append(1))})):
                stack.enter_context(mock.patch(target, **dict(patches).get(target, kw)))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = web.main(["account", str(captures), "--dir", str(self.dir), *argv])
        return code, out.getvalue(), err.getvalue()



class Cli(CliBase):
    def test_a_run_stores_every_hero_and_prints_counts_only(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines(), ["account heroes: 3 of 3 probed (errors 0)",
                                            "season power: engine equals the login's for 3 of 3; off by one 0; other misses 0",
                                            "levels: the engine played the login's level for 3 of 3 heroes, season level 3 of 3, "
                                            "quality 3 of 3",
                                            "logins: 1 logins of the account in 1 folders read; 1 distinct rosters; 3 heroes in "
                                            "the newest"])
        self.assertEqual(len(self.rows()), 3)
        m = self.meta()
        self.assertEqual((m["account_rule"], m["account_use_ep"], m["account_login_ms"], m["account_pack"], m["account_engine"]),
                         ("9", "1", "1700000000000", "P", "E"))
        self.assertEqual(m["account_state"], "hash")
        self.assertEqual((m["account_template_ms"], m["account_parts_from"]), ("1700000120000", "template"))
        for text in (out, err, *(r[1] for r in self.rows())):  # no uid, no name; the rows hold hero ids and numbers only
            self.assertNotIn(str(UID), text)

    def key(self):
        return store.get_meta(self.db).get(levels.KEY)

    def test_the_login_list_is_stored_with_the_rows(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        lv = levels.load(self.db)
        self.assertEqual(sorted(lv.newest), list(TIDS))
        self.assertEqual(lv.use_ep, {4: True, 6: True, 9: True})  # every distinct rule of the stages table
        self.assertEqual(lv.numbers, NUMBERS)
        self.assertEqual(lv.logins[0][:2], (1_700_000_000_000, "capture-a"))
        self.assertNotIn(str(UID), self.key())
        self.assertIn("account_levels", store.ACCOUNT_META)

    def test_logins_of_another_uid_are_left_out_of_the_stored_list(self):
        other = login(1_700_000_000_500, 2, "/w/capture-b", [hero_obj(9)], uid=UID + 1)
        mine = login(1_700_000_000_000, 1, "/w/capture-a", [hero_obj(t) for t in TIDS])
        code, out, err = self.run_cli(logins=[mine, other])
        self.assertEqual(code, 0, err)
        self.assertEqual([l[0] for l in levels.load(self.db).logins], [1_700_000_000_000])

    def test_logins_that_differ_only_in_a_flag_or_skin_are_two_rosters(self):
        base = lambda **kw: [hero_obj(t, **kw) for t in TIDS]  # noqa: E731
        for kw in ({"hasGloryWing": True}, {"skinID": 7}, {"exclusiveActivated": True}):
            logins = [login(1_699_000_000_000, 1, "/w/a", base()), login(1_700_000_000_000, 2, "/w/b", base(**kw))]
            code, out, err = self.run_cli(logins=logins)
            self.assertEqual(code, 0, err)
            self.assertIn("2 logins of the account in 1 folders read; 2 distinct rosters; 3 heroes in the newest", out)
            lv = levels.load(self.db)
            self.assertNotEqual(lv.logins[0][2], lv.logins[1][2])

    def test_the_account_folders_are_scanned_and_counted(self):
        extra = [login(1_700_000_000_000, 1, "/w/fetch", [hero_obj(t) for t in TIDS])]
        old = [login(1_600_000_000_000, 1, "/w/capture-a", [hero_obj(1)])]
        code, out, err = self.run_cli(logins=old, extra_logins=extra, folders=["/w/fetch"])
        self.assertEqual(code, 0, err)
        self.assertIn("logins: 2 logins of the account in 2 folders read; 2 distinct rosters; 3 heroes in the newest", out)
        self.assertEqual(self.scans, [["/nonexistent"], ["/w/fetch"]])

    def test_a_newest_login_that_is_not_the_probes_exits_1_and_writes_nothing(self):
        self.run_cli(rule=4)
        before, meta, key = self.rows(), self.meta(), self.key()
        for logins in ([login(1_699_999_999_999, 1, "/w/a", [hero_obj(1)])], []):
            code, out, err = self.run_cli(logins=logins, roster_rows=roster(2))
            self.assertEqual(code, 1)
            self.assertIn("nothing written", err)
            self.assertNotIn(str(UID), out + err)
            self.assertEqual((self.rows(), self.meta(), self.key()), (before, meta, key))

    def test_a_schema_that_lacks_a_field_exits_2_and_writes_nothing(self):
        self.run_cli(rule=4)
        before, meta, key = self.rows(), self.meta(), self.key()
        for gone in ({"skinID": 1}, {"gemIDs": 1}):
            code, out, err = self.run_cli(descriptor=hero_descriptor(**gone), roster_rows=roster(2))
            self.assertEqual(code, 2)
            self.assertIn("does not have the fields", err)
            self.assertEqual((self.rows(), self.meta(), self.key()), (before, meta, key))

    def test_a_second_run_replaces_rows_meta_and_key_together(self):
        self.run_cli(rule=4, roster_rows=roster(3))
        first = self.key()
        later = [login(1_700_000_000_000, 1, "/w/z", [hero_obj(t, level=500) for t in TIDS[:2]])]
        code, out, err = self.run_cli(rule=6, roster_rows=roster(2), logins=later)
        self.assertEqual(code, 0, err)
        self.assertEqual([r[0] for r in self.rows()], [1, 2])
        self.assertEqual(self.meta()["account_rule"], "6")
        self.assertNotEqual(self.key(), first)
        self.assertEqual(levels.load(self.db).newest[1]["level"], 500)

    def test_a_failed_probe_leaves_the_old_key(self):
        self.run_cli(rule=4)
        key = self.key()

        def play(h):
            raise RuntimeError("x")
        later = [login(1_700_000_000_000, 1, "/w/z", [hero_obj(1, level=9)])]
        code, out, err = self.run_cli(play=play, logins=later)
        self.assertEqual(code, 1)
        self.assertEqual(self.key(), key)
        self.assertNotIn("logins:", out)

    def test_the_levels_line_follows_the_rule(self):
        def play(h):  # a rule without season growth: the unit's season level is 0
            return unit(h["tid"], epLevel=0)
        code, out, err = self.run_cli(play=play, use_ep=False, rule=6)
        self.assertEqual(code, 0, err)
        self.assertIn("levels: the engine played the login's level for 3 of 3 heroes, season level 0 of 3, quality 3 of 3",
                      out.splitlines())

    def test_output_holds_no_uid_name_hero_id_or_level(self):
        tids = (777001, 777002, 777003)
        rows = [{"tid": t, "level": 888, "epLevel": 999, "quality": 3, "gs": 50, "epGs": 1000 + i} for i, t in enumerate(tids)]
        logins = [login(1_700_000_000_000, 1, "/w/secret-name", [hero_obj(t, level=888, ep=999) for t in tids])]
        code, out, err = self.run_cli(roster_rows=rows, logins=logins,
                                      play=lambda h: unit(h["tid"], gs=1000 + tids.index(h["tid"])))
        self.assertEqual(code, 0, err)
        for text in (out, err):
            for secret in (str(UID), "777001", "888", "999", "secret-name"):
                self.assertNotIn(secret, text)

    def test_no_battle_template_exits_2_and_says_a_stage_battle_is_needed(self):
        before = self.rows()
        code, out, err = self.run_cli(template=False)
        self.assertEqual(code, 2)
        self.assertIn("a stage battle of the account is needed", err)
        self.assertNotIn(str(UID), err + out)
        self.assertEqual(self.rows(), before)

    def test_a_rule_with_no_stage_exits_2_and_clears_nothing(self):
        self.run_cli(rule=4)
        before = self.rows()
        self.assertEqual(len(before), 3)
        code, out, err = self.run_cli(["--rule", "77"])
        self.assertEqual(code, 2)
        self.assertIn("no stage in the cache has attribute rule 77", err)
        self.assertEqual(self.rows(), before)

    def test_the_lowest_stage_of_the_rule_gives_the_group(self):
        self.assertEqual(account.lowest_stage(self.db, 4), (20, 2000))
        self.assertEqual(account.lowest_stage(self.db, 6), (10, 1000))
        with self.assertRaises(account.AccountError):
            account.lowest_stage(self.db, 5)

    def test_the_rule_defaults_to_the_templates_and_rule_overrides_it(self):
        for argv, rule in (((), 4), (("--rule", "6"), 6)):
            with mock.patch.object(account, "lowest_stage", wraps=account.lowest_stage) as low:
                self.run_cli(argv, rule=4)
            self.assertEqual(low.call_args.args[1], rule)
        self.assertEqual(self.meta()["account_rule"], "6")

    def test_a_rule_without_season_growth_compares_nothing_and_says_so(self):
        code, out, err = self.run_cli(use_ep=False)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[1], "season power: not compared: rule 9 has no UseEpGrowth")
        self.assertEqual({json.loads(r[1])["equal"] for r in self.rows()}, {None})
        self.assertEqual(self.meta()["account_use_ep"], "0")

    def test_a_wrong_uid_exits_2_without_echoing_any_uid(self):
        before = self.rows()
        for text in ("no login of uid 424242 in the captures (uids seen: [111222, 333444])",
                     "no login reply (Dn_User) in the captures", "something with uid 555666 in it"):
            code, out, err = self.run_cli(["--uid", "424242"], read_error=ValueError(text))
            self.assertEqual(code, 2, text)
            self.assertNotRegex(out + err, r"\d{3}", text)  # no uid digits (the fixed text has only "(2 uids seen)")
        self.assertIn("(2 uids seen)", self.run_cli(read_error=ValueError(
            "no login of uid 424242 in the captures (uids seen: [111222, 333444])"))[2])
        self.assertEqual(self.rows(), before)

    def test_an_empty_roster_has_its_own_message(self):
        code, out, err = self.run_cli(roster_rows=[])
        self.assertEqual(code, 2)
        self.assertIn("the login has no heroes", err)
        self.assertNotIn("failed twice", err)
        self.assertEqual(self.rows(), [])

    def test_other_misses_are_a_remark_and_the_rows_are_stored(self):
        for wrong, two in (((1, 2, 3), 3), ((2,), 1)):
            self.db.execute("DELETE FROM account")
            self.db.commit()
            code, out, err = self.run_cli(play=lambda h: unit(h["tid"], gs=999 if h["tid"] in wrong else None))
            self.assertEqual(code, 3)
            self.assertIn(f"for {3 - two} of 3; off by one 0; other misses {two}", out)
            self.assertEqual(err.splitlines(), [f"web: written, with a remark: the season power of {two} of 3 heroes is not the login's"])
            self.assertEqual(len(self.rows()), 3)

    def test_off_by_one_is_written_without_a_remark(self):
        code, out, err = self.run_cli(play=lambda h: {**unit(h["tid"], gs=1001 if h["tid"] == 2 else None), "pre_ceil": 1000.96})
        self.assertEqual((code, err, len(self.rows())), (0, "", 3))
        self.assertIn("for 2 of 3; off by one 1 (largest distance to the whole number between: 0.04 units); other misses 0", out)

    def test_a_hero_that_fails_twice_exits_1_and_the_old_rows_stay(self):
        self.run_cli(rule=4)
        before, meta = self.rows(), self.meta()

        def play(h):
            if h["tid"] == 2:
                raise RuntimeError(f"engine failed for hero {h['tid']}")
            return unit(h["tid"], gs=1)
        code, out, err = self.run_cli(play=play)  # `measure` retries hero 2 once; it fails again
        self.assertEqual(code, 1)
        self.assertIn("account heroes: 2 of 3 probed (errors 1)", out)
        self.assertIn("1 x RuntimeError: engine failed for hero N", out)
        self.assertEqual((self.rows(), self.meta()), (before, meta))

    def test_a_cache_of_another_pack_exits_2_and_changes_nothing(self):
        before = self.rows()
        code, out, err = self.run_cli(stale=True)
        self.assertEqual(code, 2)
        self.assertIn("another pack_hash", err)
        self.assertEqual(self.rows(), before)

    def test_a_missing_cache_is_a_usage_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = web.main(["account", "/nonexistent", "--dir", str(Path(self.tmp.name) / "none")])
        self.assertEqual(code, 2)
        self.assertIn("no site cache", err.getvalue())

    def test_a_second_run_replaces_the_rows_in_one_transaction(self):
        self.run_cli(roster_rows=roster(3))
        self.run_cli(roster_rows=roster(2))
        self.assertEqual([r[0] for r in self.rows()], [1, 2])
        with self.assertRaises(sqlite3.IntegrityError):  # a failing insert rolls the delete back
            account.store_rows(self.db, [account.hero_doc(roster()[0], unit(1), True)] * 2, {"account_rule": 1})
        self.assertEqual([r[0] for r in self.rows()], [1, 2])
        self.assertEqual(self.meta()["account_rule"], "9")


class Folders(CliBase):
    """WEB-17: the account command reads the folders of the roster command, on a made-up work folder."""
    OLD, NEW = 1_600_000_000_000, 1_700_000_000_000

    def run_in(self, where, argv=(), offline=()):
        """Run with an old login in the captures and a new one in each of `where`; `offline`: those that are offline-server runs."""
        from tools import lineup
        work = Path(self.tmp.name)
        caps = work / "captures" / "streams" / "s1"
        at = {str(caps): self.OLD, **{str(work / w): self.NEW for w in where}}
        for d in at:
            Path(d).mkdir(parents=True, exist_ok=True)
            host = "127.0.0.1" if any(d == str(work / w) for w in offline) else "192.0.2.1"
            (Path(d) / f"000_10.0.0.1.1-{host}.2_dn.bin").write_bytes(b"")
        self.read = []

        def scan(dirs, pool, key):
            return [login(at[str(d)], n, str(d), [hero_obj(t) for t in TIDS]) for n, d in enumerate(dirs, 1) if str(d) in at], [], None

        def read(dirs, pool, key, acct=None, uid=None, account_from="auto"):
            self.read = [str(Path(d).relative_to(work)) for d in lineup.account_folders(dirs, account_from)]
            newest = max(at.get(str(d), 0) for d in [*dirs, *(work / r for r in self.read)])
            player = {"jobEquips": [1], "fairies": [2], "heroes": [], "uid": UID}
            return {"user": SimpleNamespace(heroes=roster()), "uid": UID, "data": SimpleNamespace(attrRuleID=9, self=SimpleNamespace(players=[player])),
                    "user_ms": newest, "template_ms": 1, "note": "", "name": None}
        got = self.run_cli(argv=argv, captures=caps, patches=(
            ("tools.lineup.scan_captures", {"side_effect": scan}), ("tools.lineup.account_folders", {"side_effect": lineup.account_folders}),
            ("tools.accounts.read_account", {"side_effect": read})))
        return got, int(self.meta().get("account_login_ms", 0))

    def test_a_login_in_any_folder_of_the_roster_command_is_the_one_probed(self):
        for where in ("records/sessions/fetch-1", "snapshot/streams/fetch-2", "modes/state/fetch-3"):
            with self.subTest(where):
                (code, out, err), ms = self.run_in([where])
                self.assertEqual((code, ms), (0, self.NEW), err)
                self.assertIn(where, self.read)
                shutil.rmtree(Path(self.tmp.name) / where)

    def test_offline_server_runs_are_left_out(self):
        where = ["records/sessions/fetch-1", "snapshot/streams/fetch-2", "modes/state/fetch-3"]
        (code, out, err), ms = self.run_in(where, offline=where)
        self.assertEqual((code, ms, self.read), (0, self.OLD, []), err)

    def test_folders_that_are_named_are_the_only_ones_read(self):
        where = ["records/sessions/fetch-1", "snapshot/streams/fetch-2"]
        (code, out, err), ms = self.run_in(where)
        self.assertEqual((code, ms, sorted(self.read)), (0, self.NEW, where), err)
        (code, out, err), ms = self.run_in(where, argv=["--account-from", str(Path(self.tmp.name) / where[1])])
        self.assertEqual((code, ms, self.read), (0, self.NEW, where[1:]), err)
        (code, out, err), ms = self.run_in(where, argv=["--account-from", "none"])
        self.assertEqual((code, ms, self.read), (0, self.OLD, []), err)


class AccountName(CliBase):
    """ENV-2 step 9: `account --acct`, the stored name, the replaced account."""
    TABLE = {"acct1": UID, "acct2": UID + 1}

    def test_the_name_is_stored_and_shown(self):
        code, out, err = self.run_cli(["--acct", "acct1"], name="acct1", table=self.TABLE)
        self.assertEqual(code, 0, err)
        self.assertEqual(store.get_meta(self.db)["account_name"], "acct1")
        self.assertNotIn("replaced", out)
        from gamelab.web import account_pages
        app = SimpleNamespace(db=self.db, banners=[])
        self.assertEqual(account_pages.account_doc(app, {})["props"]["roster"]["account"], "acct1")

    def test_no_registry_stores_no_name(self):
        code, _, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertEqual(store.get_meta(self.db)["account_name"], "")

    def test_another_account_replaces_the_rows_in_one_run_and_says_which(self):
        self.run_cli(["--acct", "acct1"], name="acct1", table=self.TABLE)
        code, out, err = self.run_cli(["--acct", "acct2"], name="acct2", table=self.TABLE)
        self.assertEqual(code, 0, err)
        self.assertIn("replaced the account rows of acct1", out.splitlines())
        self.assertEqual(store.get_meta(self.db)["account_name"], "acct2")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM account").fetchone()[0], len(TIDS))

    def test_a_registry_that_does_not_hold_the_account_refuses(self):
        code, out, err = self.run_cli(table=self.TABLE)  # name None: the account is not registered
        self.assertEqual(code, 2)
        self.assertIn("not registered", err)

    def test_no_stage_battle_still_exits_2(self):
        code, _, err = self.run_cli(["--acct", "acct1"], template=False, name="acct1", table=self.TABLE)
        self.assertEqual(code, 2)

    def test_acct_and_uid_are_exclusive(self):
        with self.assertRaises(SystemExit) as c, contextlib.redirect_stderr(io.StringIO()):
            web.main(["account", "/x", "--acct", "acct1", "--uid", "5"])
        self.assertEqual(c.exception.code, 2)


class OlderFile(CliBase):
    """A version 5 file (no `account` table) is upgraded only by a command that writes."""

    def setUp(self):
        super().setUp()
        self.db.close()
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.execute("DROP TABLE account")
        raw.execute("DROP TABLE search")
        raw.execute("PRAGMA user_version=5")
        raw.commit()
        raw.close()
        self.db = sqlite3.connect(str(self.dir / "site.db"))
        self.addCleanup(self.db.close)

    def state(self):
        raw = sqlite3.connect(str(self.dir / "site.db"))
        try:
            return (raw.execute("PRAGMA user_version").fetchone()[0],
                    raw.execute("SELECT group_concat(name) FROM (SELECT name FROM sqlite_master ORDER BY name)").fetchone()[0])
        finally:
            raw.close()

    def test_non_writing_opens_leave_the_file_alone_and_the_pages_say_no_rows(self):
        before = self.state()
        self.assertEqual(before[0], 5)
        db = store.open_store(self.dir, create=False, check_same_thread=False, upgrade=False)  # serve, check, the recorder
        app = SimpleNamespace(db=db, banners=[])
        self.assertEqual(account_pages.account_doc(app, {})["props"]["state"], "none")
        self.assertIsNone(account_pages.known(app, {}))
        self.assertEqual(account_pages.hero_facts(app, {}, 1, None)["state"], "unknown")
        db.close()
        self.assertEqual(self.state(), before)

    def test_the_serve_check_and_recorder_opens_do_not_upgrade(self):
        before = self.state()
        with mock.patch("gamelab.web.data.Site.from_work"), mock.patch("gamelab.web.server.App"):
            app, db = web._open_app(SimpleNamespace(dir=str(self.dir)))  # `check` and `serve` open the cache this way
            db.close()
        self.assertEqual(self.state(), before)
        with mock.patch("gamelab.web.server.record_outcome"):
            web.make_record(SimpleNamespace(site=SimpleNamespace(invalidate=lambda: None)), str(self.dir))({"result": {}})
        self.assertEqual(self.state(), before)

    def test_a_version_1_file_still_becomes_5_under_serve_and_check_and_the_pages_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "web"
            d.mkdir()
            raw = sqlite3.connect(str(d / "site.db"))
            raw.executescript(store.SCHEMA)
            raw.execute("PRAGMA user_version=1")
            raw.commit()
            raw.close()
            with mock.patch("gamelab.web.data.Site.from_work"), mock.patch("gamelab.web.server.App"):
                app, db = web._open_app(SimpleNamespace(dir=str(d)))  # the opener of `check` and `serve`
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='account'").fetchone()[0], 0)
            page_app = SimpleNamespace(db=db, banners=[], site=None, glossary_cache=None)
            for path in ("/account", "/heroes", "/stats"):
                self.assertEqual(server.route(page_app, path, {})[0], 200, path)
            db.close()

    def test_a_new_file_is_created_at_5_without_the_upgrade_and_at_7_with_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            for flag, version in ((False, 5), (True, 7)):
                d = Path(tmp) / str(flag)
                db = store.open_store(d, upgrade=flag)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], version)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='account'").fetchone()[0],
                                 int(flag))
                db.close()
            db = store.open_store(Path(tmp) / "False")  # a writer opening it later takes the last step
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
            db.close()

    def build_usage(self, argv, pack="P", table=object(), history_store=None):
        stub = lambda a, d, w: 0  # noqa: E731
        with mock.patch("tools.lineup.pack_hash", return_value=pack), mock.patch("tools.history.engine_digest", return_value="E"), \
                mock.patch.object(web, "_stages_part", stub), mock.patch.object(web, "_heroes_part", stub), \
                mock.patch.object(web, "_skills_part", stub), mock.patch.object(web, "_synergy_part", stub), \
                mock.patch.object(web, "_lore_part", stub), mock.patch.object(web, "_synergy_store", return_value=history_store), \
                mock.patch("gamelab.names.load_table", return_value=table), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return web.main(["build", "--dir", str(self.dir), *argv])

    def test_a_build_usage_error_leaves_an_older_file_at_5_and_a_good_build_makes_it_7(self):
        raw = sqlite3.connect(str(self.dir / "site.db"))
        raw.execute("INSERT OR REPLACE INTO meta VALUES ('pack_hash', 'P')")
        raw.execute("INSERT OR REPLACE INTO meta VALUES ('engine_digest', 'E')")
        raw.commit()
        raw.close()
        before = self.state()
        for argv, kw in ((["--part", "stages"], dict(pack="OTHER")),  # another pack, no --rebuild
                         (["--part", "skills", "--rebuild"], dict(pack="OTHER")),
                         (["--part", "skills"], {}),  # the heroes part has no rows
                         (["--part", "lore"], dict(table=None)),  # no language table
                         (["--part", "synergy"], {})):  # no history store
            self.assertEqual(self.build_usage(argv, **kw), 2, argv)
            self.assertEqual(self.state(), before, argv)
        self.assertEqual(self.build_usage(["--part", "stages"]), 0)
        self.assertEqual(self.state()[0], 7)

    def test_serve_leaves_an_older_file_alone(self):
        before = self.state()
        srv = SimpleNamespace(server_port=0, serve_forever=mock.Mock(side_effect=KeyboardInterrupt), server_close=lambda: None)
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.dir.parent)}), \
                mock.patch("signal.signal"), \
                mock.patch("gamelab.web.server.make_server", return_value=srv), \
                mock.patch("gamelab.web.jobs.JobRunner"), mock.patch("gamelab.web.data.Site.from_work"), \
                mock.patch("gamelab.web.server.close_cache", wraps=server.close_cache) as closer, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(web.main(["serve", "--dir", str(self.dir), "--port", "0"]), 0)
        self.assertEqual(self.state(), before)
        closer.assert_called_once()  # `db.close()` back in place of `close_cache` fails here
        app, db = closer.call_args.args
        self.assertIs(app.db, db)
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")

    def test_each_account_usage_error_leaves_the_file_alone(self):
        before = self.state()
        cases = (dict(template=False), dict(stale=True), dict(argv=["--rule", "77"]), dict(roster_rows=[]),
                 dict(read_error=ValueError("no login of uid 424242 in the captures (uids seen: [1])")))
        for kw in cases:
            self.assertEqual(self.run_cli(**kw)[0], 2, kw)
            self.assertEqual(self.state(), before, kw)

    def test_a_failed_measurement_leaves_it_alone_and_a_successful_run_makes_it_version_7(self):
        before = self.state()
        self.assertEqual(self.run_cli(play=lambda h: 1 / 0)[0], 1)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.run_cli()[0], 0)
        self.assertEqual(self.state()[0], 7)
        self.assertEqual(len(self.rows()), 3)

    def rows(self):
        return sqlite3.connect(str(self.dir / "site.db")).execute("SELECT hero FROM account").fetchall() \
            if self.state()[0] == 7 else []


class UnknownIds(unittest.TestCase):
    """`build --stage X` / `--hero X` with an id the game does not have exits 2 and changes nothing: not the version, not a
    row, not under `--rebuild` (which would clear first). The real `_unknown_ids` runs: it reads the game's tables."""

    @classmethod
    def setUpClass(cls):
        from gamelab.sim import host
        if not host.available():
            raise unittest.SkipTest("the decoded pack is not in the work folder")
        from gamelab.web import build, clientlua, heroes
        lua = host.new_runtime()
        host.load(lua)
        cls.stage = build.read_sources(lua)[0][0]["id"]
        cls.hero = heroes.hero_rows(clientlua.open_text_runtime(None)[0])[0]["id"]

    def make(self, version):
        d = Path(tempfile.mkdtemp()) / "web"
        d.mkdir()
        self.addCleanup(lambda: __import__("shutil").rmtree(d.parent, ignore_errors=True))
        raw = sqlite3.connect(str(d / "site.db"))
        raw.executescript(store.SCHEMA)  # version 1: no hero, skills, synergy, lore or account tables
        raw.execute("INSERT INTO stages VALUES (30, 1, 1, 1, 'k', 's', 't', 3000, 9, 9)")
        if version > 1:
            raw.executescript(store.HERO_SCHEMA + store.SKILLS_SCHEMA + store.SYNERGY_SCHEMA + store.LORE_SCHEMA)
            raw.execute("INSERT INTO heroes VALUES (1, '{}')")
        raw.execute("INSERT INTO meta VALUES ('pack_hash', 'P')")
        raw.execute("INSERT INTO meta VALUES ('engine_digest', 'E')")
        raw.execute(f"PRAGMA user_version={version}")
        raw.commit()
        raw.close()
        return d

    @staticmethod
    def dump(d):
        raw = sqlite3.connect(str(d / "site.db"))
        try:
            return raw.execute("PRAGMA user_version").fetchone()[0], list(raw.iterdump())
        finally:
            raw.close()

    def build(self, d, *argv):
        stub = lambda a, db, w: 0  # noqa: E731
        err = io.StringIO()
        with mock.patch("tools.lineup.pack_hash", return_value="P"), mock.patch("tools.history.engine_digest", return_value="E"), \
                mock.patch.object(web, "_stages_part", stub), mock.patch.object(web, "_heroes_part", stub), \
                mock.patch.object(web, "_search_part", return_value=0), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            return web.main(["build", "--dir", str(d), *argv]), err.getvalue()

    def test_an_unknown_stage_or_hero_changes_nothing_from_v5_and_v1(self):
        for version in (5, 1):
            for flag, bad in (("--stage", "stage"), ("--hero", "hero")):
                for rebuild in ([], ["--rebuild"]):
                    d = self.make(version)
                    before = self.dump(d)
                    code, err = self.build(d, flag, "999999999", *rebuild)
                    self.assertEqual((code, self.dump(d)), (2, before), (version, flag, rebuild))
                    self.assertIn(f"no such {bad}", err)

    def test_a_known_id_builds_and_ends_at_7(self):
        for flag, value in (("--stage", self.stage), ("--hero", self.hero)):
            d = self.make(5)
            self.assertEqual(self.build(d, flag, str(value))[0], 0, flag)
            self.assertEqual(self.dump(d)[0], 7)


class Rebuild(Base):
    def seed(self):
        with self.db:
            self.db.execute("INSERT INTO account VALUES (1, '{}')")
            store.set_meta(self.db, probe_version=1, account_levels="{}", **account.meta_of(4, True, 1, 2, "h", "P", "E"))

    def test_clear_build_keeps_the_account_only_when_asked(self):
        self.seed()
        store.clear_build(self.db, None, keep_synergy=True, keep_account=True)
        self.assertEqual(len(self.rows()), 1)
        self.assertEqual(set(self.meta()), set(store.ACCOUNT_META))
        self.assertNotIn("pack_hash", store.get_meta(self.db))
        store.clear_build(self.db, None, keep_synergy=True)
        self.assertEqual((len(self.rows()), self.meta()), (0, {}))

    def test_clearing_the_account_part_removes_the_key_and_a_stages_clear_keeps_it(self):
        self.seed()
        store.clear_build(self.db, "stages")
        self.assertEqual(store.get_meta(self.db)["account_levels"], "{}")
        store.clear_build(self.db, "account")
        self.assertEqual((len(self.rows()), self.meta()), (0, {}))
        self.assertNotIn("account_levels", store.get_meta(self.db))

    def run_rebuild(self, pack):
        stub = lambda a, d, w: 0  # noqa: E731
        with mock.patch("tools.lineup.pack_hash", return_value=pack), mock.patch("tools.history.engine_digest", return_value="E"), \
                mock.patch.object(web, "_stages_part", stub), mock.patch.object(web, "_heroes_part", stub), \
                mock.patch.object(web, "_skills_part", stub), mock.patch.object(web, "_synergy_part", stub), \
                mock.patch.object(web, "_lore_part", stub), mock.patch.object(web, "_synergy_store", return_value=Path("x")), \
                mock.patch("gamelab.names.load_table", return_value=object()), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return web.main(["build", "--dir", str(self.dir), "--rebuild"])

    def test_a_rebuild_of_the_same_pack_keeps_the_account_and_another_pack_clears_it(self):
        self.seed()
        self.db.commit()
        self.assertEqual(self.run_rebuild("P"), 0)
        self.assertEqual((len(self.rows()), self.meta()["account_rule"]), (1, "4"))
        with self.db:  # the stubbed parts stamp nothing: put the cache's pack and engine back
            store.set_meta(self.db, pack_hash="P", engine_digest="E")
        self.assertEqual(self.run_rebuild("NEW"), 0)
        self.assertEqual((len(self.rows()), self.meta()), (0, {}))


class Upgrade(unittest.TestCase):
    def test_version_5_upgrades_in_place_and_keeps_its_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = sqlite3.connect(str(Path(tmp) / "site.db"))
            raw.executescript(store.SCHEMA + store.HERO_SCHEMA + store.SKILLS_SCHEMA + store.SYNERGY_SCHEMA + store.LORE_SCHEMA)
            raw.execute("INSERT INTO heroes VALUES (1, '{}')")
            raw.execute("PRAGMA user_version=5")
            raw.commit()
            raw.close()
            db = store.open_store(tmp)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM heroes").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM account").fetchone()[0], 0)
            db.close()

    def test_clear_build_clears_the_account_with_everything_else_and_stages_keeps_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = store.open_store(tmp)
            with db:
                db.execute("INSERT INTO account VALUES (1, '{}')")
                store.set_meta(db, pack_hash="P", account_rule=4)
            store.clear_build(db, "stages")
            self.assertEqual((db.execute("SELECT COUNT(*) FROM account").fetchone()[0], store.get_meta(db).get("account_rule")),
                             (1, "4"))
            store.clear_build(db)
            self.assertEqual((db.execute("SELECT COUNT(*) FROM account").fetchone()[0], store.get_meta(db)), (0, {}))
            db.close()


class Pages(Base):
    def setUp(self):
        super().setUp()
        seed_heroes(self.db)
        with self.db:
            store.set_meta(self.db, pack_hash="P", engine_digest="E")  # `seed_heroes` has names of its own
        self.app = SimpleNamespace(db=self.db, banners=[], site=None)

    def seed_account(self, use_ep="1", pack="P"):
        docs = [account.hero_doc(h, unit(h["tid"], gs=h["epGs"] if h["tid"] != 2 else 5), True) for h in roster()]
        docs[0]["fixed_attribs"] = {"ATK": 5.0, "HP": 0, "ARM": 12.0}
        store_meta = account.meta_of(4, use_ep == "1", 1_700_000_000_000, 1_700_000_120_000, "hash", pack, "E")
        account.store_rows(self.db, docs, store_meta)

    def props(self, query=None):
        """The props of the document, which is plain JSON."""
        doc = account_pages.account_doc(self.app, query or {})
        self.assertEqual((doc["page"], doc["title"], json.loads(json.dumps(doc))), ("Account", "My roster", doc))
        return doc["props"]

    def page(self, query=None):
        """The page as React draws it, as text without its marks of a split text."""
        return server.route(self.app, "/account", query or {})[2].decode("utf-8").split("</nav>")[1]

    def drawn(self, query=None):
        """The heroes of the first table, by the links to their pages."""
        return [int(x) for x in re.findall('data-label="Hero"><a class="who" href="/hero/([0-9]+)">', self.page(query).split('id="changes"')[0])]

    def roster(self, query=None):
        return self.props(query)["roster"]

    def test_account_without_rows_names_the_command(self):
        self.assertEqual(self.props(), {"state": "none", "command": ".venv/bin/python -m tools.web account CAPTURES...", "version": None, "roster": None})
        self.assertIn("Your heroes have not been read yet.", self.page())
        self.assertIn("<code>.venv/bin/python -m tools.web account CAPTURES...</code>", self.page())
        self.assertEqual(self.copy(1), {"state": "unknown", "text": None, "copy": None, "command": ".venv/bin/python -m tools.web account CAPTURES..."})

    def test_the_page_labels_the_numbers_and_follows_the_stored_figures(self):
        self.seed_account()
        got = self.roster()
        self.assertEqual({k: got[k] for k in ("account", "rule", "login", "template", "parts_from", "stale")}, {
            "account": None, "rule": "4", "login": "2023-11-14 22:13 UTC", "template": "2023-11-14 22:15 UTC", "parts_from": "template", "stale": False})
        self.assertEqual(got["season"], {"equal": 2, "compared": 3, "not_compared": 0, "off_by_one": 0})
        self.assertEqual(got["heroes"][-1], {"id": 2, "name": "code2 (id 2)", "page": True, "face": None, "hired": False, "quality": 3, "quality_name": "Q3", "level": 102, "season_level": 202,
                                             "power": 5, "power_text": "5",
                                             "recorded": 1002, "match": "differs"})
        self.assertNotIn(str(UID), json.dumps(got))
        page = self.page()
        for want in ("<strong>3 heroes</strong>", "at battle start under rule 4", "2023-11-14 22:13 UTC", '<a class="who" href="/hero/1"><span class="face"></span><span>Hero1</span></a>',
                     "equals the login&#x27;s recorded value for 2 of 3 compared heroes", ">differs</td>"):
            self.assertIn(want, page)
        self.assertNotIn(str(UID), page)
        self.assertNotRegex(page.split('data-key="details"')[0], "rule|recorded|differs|<code")  # how it is checked is for Details
        self.assertNotIn(">equal</td>", page)

    def test_a_hero_without_a_profile_and_a_value_that_is_missing(self):
        doc = {**account.hero_doc({"tid": 99, "epGs": 0}, unit(99), True), "power": None}
        account.store_rows(self.db, [doc], account.meta_of(4, True, None, None, "h", "P", "E"))
        got = self.roster()
        self.assertEqual(got["heroes"], [{"id": 99, "name": "hero 99", "page": False, "face": None, "hired": False, "quality": 0, "quality_name": None, "level": 0, "season_level": 0,
                                          "power": None, "power_text": None, "recorded": None, "match": "not compared"}])
        self.assertEqual((got["login"], got["season"]["not_compared"]), ("unknown", 1))
        self.assertIn("It is not known which login this is from.", self.page())

    def test_a_rule_without_season_growth_says_it_compares_nothing(self):
        docs = [account.hero_doc(h, unit(h["tid"]), False) for h in roster()]
        account.store_rows(self.db, docs, account.meta_of(5, False, 1_700_000_000_000, 1_700_000_120_000, "h", "P", "E"))
        got = self.roster()
        self.assertEqual((got["season"], {h["match"] for h in got["heroes"]}), (None, {"not compared"}))
        page = self.page()
        self.assertIn("Season power is not compared", page)

    def test_the_page_says_where_the_levels_and_the_equipment_come_from(self):
        self.seed_account()
        page = self.page()
        self.assertIn("The levels come from the login of 2023-11-14 22:13 UTC", page)
        self.assertIn("equipment, camp talents, camp pets, magic talents and artifacts come from the account&#x27;s stage "
                      "battle template of 2023-11-14 22:15 UTC", page)
        meta = account.meta_of(4, True, 1_700_000_300_000, 1_700_000_120_000, "h", "P", "E")
        self.assertEqual(meta["account_parts_from"], "login")
        account.store_rows(self.db, [account.hero_doc(roster()[0], unit(1), True)], meta)
        self.assertEqual(self.roster()["parts_from"], "login")

    def test_a_boundary_miss_is_named_on_the_page(self):
        h = {"tid": 1, "gs": 9, "epGs": 1002}
        docs = [account.hero_doc(h, {**unit(1, gs=1001), "pre_ceil": 1000.9979}, True)]
        account.store_rows(self.db, docs, account.meta_of(4, True, 1_700_000_000_000, 1_700_000_120_000, "h", "P", "E"))
        page = self.page()
        self.assertIn("off by one</td>", page)
        self.assertIn("1 of the differences are one.", page)
        old = {k: v for k, v in docs[0].items() if k != "gap"}  # a row from before WEB-17
        account.store_rows(self.db, [old], account.meta_of(4, True, 1_700_000_000_000, 1_700_000_120_000, "h", "P", "E"))
        self.assertEqual(self.page(), page)
        self.assertEqual(account.other_misses([old]), 0)

    def test_a_difference_of_one_is_named_so_whatever_the_stored_row_calls_it(self):
        """A row stored before every difference of one counted as such has `boundary` False."""
        docs = [account.hero_doc({"tid": t, "epGs": 1000}, unit(t, gs=gs), True) for t, gs in ((1, 999), (2, 1001), (3, 998))]
        docs[0]["boundary"] = False
        account.store_rows(self.db, docs, account.meta_of(4, True, 1_700_000_000_000, 1_700_000_120_000, "h", "P", "E"))
        got = self.roster()
        self.assertEqual({h["id"]: h["match"] for h in got["heroes"]}, {1: "off by one", 2: "off by one", 3: "differs"})
        self.assertEqual(got["season"], {"equal": 0, "compared": 3, "not_compared": 0, "off_by_one": 2})
        self.assertIn("2 of the differences are one.", self.page())

    def copy(self, hero):
        """What the page of `hero` says of the account's copy."""
        return account_pages.hero_facts(self.app, hero_pages.load_attrs(self.db), hero, account_pages.known(self.app, hero_pages.load_heroes(self.db)))

    def test_the_hero_page_has_the_accounts_copy_and_fixed_beside_attribs(self):
        self.seed_account()
        got = self.copy(1)
        self.assertEqual((got["state"], got["text"]), ("owned", "Q3, level 101"))
        self.assertEqual({k: got["copy"][k] for k in ("quality", "level", "season_level", "rule", "login", "stale")},
                         {"quality": 3, "level": 101, "season_level": 201, "rule": "4", "login": "2023-11-14 22:13 UTC", "stale": False})
        self.assertIn("Name ARM", [v["name"] for v in got["copy"]["values"]])  # a fixed value that attribs lacks still has its row
        self.assertEqual({k: self.copy(99)[k] for k in ("state", "text", "copy")}, {"state": "not", "text": "Not owned", "copy": None})

    def test_what_the_hero_pages_say_of_a_hired_hero_ends_with_the_hire(self):
        self.seed_account()
        rows = [{"id": 1, "name": "x", "page": True, "until": "5 Jan", "over": False}, {"id": 2, "name": "y", "page": True, "until": "1 Jan", "over": True},
                {"id": 9, "name": "z", "page": True, "until": None, "over": False}]
        with mock.patch.object(account_pages, "hired", lambda *a: rows):
            own = account_pages.known(self.app, {})["own"]
        self.assertEqual({h: (own[h]["state"], own[h]["text"]) for h in (1, 2, 9)}, {1: ("hired", "Hired until 5 Jan"), 2: ("not", "Not owned"), 9: ("hired", "Hired")})
        self.assertEqual(own[3]["state"], "owned")

    def test_rows_of_another_pack_are_flagged(self):
        self.seed_account(pack="OLD")
        self.assertTrue(self.roster()["stale"])
        self.assertIn("another pack or engine", self.page())
        self.assertEqual([r["about"] for r in self.roster()["fresh"]["reasons"]], ["hired", "made"])

    def test_text_is_escaped(self):
        self.seed_account()
        with self.db:
            self.db.execute("UPDATE heroes SET json=? WHERE id=1", (json.dumps(
                {"id": 1, "codename": "c", "name": {"en": XSS, "status": "en"}, "max_quality": 3, "tag": 1, "job": 2,
                 "rarity": 3}),))
        self.assertIn(XSS, [h["name"] for h in self.roster()["heroes"]])  # the document escapes nothing: who draws it does
        self.assertNotIn("<script>", self.page())

    def store_docs(self, mutate=lambda docs: None, version=None, rule=4):
        docs = [account.hero_doc(h, unit(h["tid"]), True) for h in roster()]
        mutate(docs)
        meta = account.meta_of(rule, True, 1_700_000_000_000, 1_700_000_120_000, "h", "P", "E")
        if version is not None:
            meta["account_version"] = version
        account.store_rows(self.db, docs, meta)

    def played(self):
        return self.roster()["played"]

    def test_the_strongest_do_not_follow_the_order_of_the_table(self):
        def mutate(docs):
            for d, power in zip(docs, (7, None, 9)):
                d["power"] = power
        self.store_docs(mutate)
        for sort in ("name", "power"):
            self.assertEqual([h["id"] for h in self.roster({"sort": [sort]})["strongest"]], [3, 1])  # one without a power is not among them

    def test_every_hero_has_a_row(self):
        self.seed_account()
        self.assertEqual(sorted(self.drawn()), [1, 2, 3])

    def test_all_played_values_equal_the_logins_says_so(self):
        self.store_docs()
        self.assertEqual(self.played(), {"differ": 0, "level": 0, "season_level": 0, "quality": 0})
        self.assertIn("Every hero was played at the login&#x27;s level, season level and quality.", self.page())

    def test_every_season_level_played_0_names_the_rule_and_the_counts(self):
        def mutate(docs):
            for d in docs:
                d["played"]["epLevel"] = 0
        self.store_docs(mutate, rule=5)
        self.assertEqual(self.played(), {"differ": 3, "level": 0, "season_level": 3, "quality": 0})
        page = self.page()
        self.assertIn("Of 3 heroes 3 were played at another level, season level or quality than the login&#x27;s "
                      "(level 0, season level 3, quality 0 differ); the power is for the played values.", page)
        self.assertIn("The power of 3 heroes is for another level", page.split("<table")[0])

    def test_one_of_three_differs(self):
        def mutate(docs):
            docs[1]["played"].update(level=1, quality=9)
        self.store_docs(mutate)
        self.assertEqual(self.played(), {"differ": 1, "level": 1, "season_level": 0, "quality": 1})

    def test_a_played_value_of_none_counts_as_different_and_does_not_break_the_page(self):
        def mutate(docs):
            docs[0]["played"]["level"] = None
            del docs[2]["played"]
        self.store_docs(mutate)
        self.assertEqual((self.played()["differ"], len(self.roster()["heroes"])), (2, 3))

    def test_sorting_uses_the_logins_values(self):
        def mutate(docs):
            for d, played in zip(docs, (500, 1, 1)):
                d["played"]["level"] = played  # the unit's level must not decide the order
        self.store_docs(mutate)
        for sort in ("level", "season"):
            got = self.roster({"sort": [sort]})
            self.assertEqual((got["sort"], [h["id"] for h in got["heroes"]]), (sort, [3, 2, 1]))  # the login's 103, 102, 101
        self.assertEqual(self.drawn({"sort": ["level"]}), [3, 2, 1])

    def test_the_document_names_the_order_that_is_shown(self):
        def mutate(docs):
            for d, quality, power in zip(docs, (1, 3, 2), (30, 10, 20)):
                d.update(quality=quality, power=power)
        self.store_docs(mutate)
        for query, sort, ids in (({}, "power", [1, 3, 2]), ({"sort": ["quality"]}, "quality", [2, 3, 1]), ({"sort": ["foo"]}, "power", [1, 3, 2]),
                                 ({"sort": ["LEVEL"]}, "power", [1, 3, 2])):
            got = self.roster(query)
            self.assertEqual((got["sort"], got["desc"], [h["id"] for h in got["heroes"]]), (sort, True, ids), query)

    def order(self, **query):
        got = self.roster({k: [v] for k, v in query.items()})
        return got["sort"], got["desc"], [h["id"] for h in got["heroes"]]

    def test_a_second_press_turns_the_order_round(self):
        self.store_docs(lambda docs: docs[1].update(power=None))
        self.assertEqual(self.order(sort="level", desc="0"), ("level", False, [1, 2, 3]))
        self.assertEqual(self.order(sort="level", desc="1"), ("level", True, [3, 2, 1]))
        self.assertEqual([self.order(sort="power", desc=d)[2][-1] for d in "01"], [2, 2])  # without a value: last in both directions
        self.assertEqual(self.order(sort="level", desc="x"), ("level", True, [3, 2, 1]))

    def test_the_names_are_sorted_without_regard_to_capitals(self):
        self.seed_account()
        with self.db:
            for hero, name in ((1, "beryl"), (2, "Coral"), (3, "Amber")):
                self.db.execute("UPDATE heroes SET json=? WHERE id=?", (json.dumps({"id": hero, "codename": "c", "name": {"en": name, "status": "en"}}), hero))
        self.assertEqual(self.order(sort="name"), ("name", False, [3, 1, 2]))
        self.assertEqual(self.order(sort="name", desc="1"), ("name", True, [2, 1, 3]))

    def test_the_sorted_column_is_marked_and_its_head_turns_it_round(self):
        self.seed_account()
        for query, marked, href in (({}, ("power", "descending"), "sort=power&desc=0"), ({"sort": ["name"]}, ("name", "ascending"), "sort=name&desc=1"),
                                    ({"sort": ["season"], "desc": ["0"]}, ("season", "ascending"), "sort=season&desc=1")):
            columns = self.roster(query)["columns"]
            self.assertEqual([(c["key"], c["order"]) for c in columns if c["order"]], [marked])
            self.assertEqual({c["key"]: c["href"] for c in columns}[marked[0]], f"/account?{href}#heroes")
            self.assertEqual([c["label"] for c in columns], ["Hero", "Quality", "Level", "Season level", "Power"])
            self.assertEqual(re.findall('aria-sort="([a-z]+)"', self.page(query)), [marked[1]])

    def test_what_changed_between_the_two_newest_stored_logins(self):
        def record(quality, level, ep):
            return {**{n: 0 for n in levels.SCALARS}, **{n: False for n in levels.FLAGS}, "gemIDs": [], "quality": quality, "level": level, "epLevel": ep}

        def seen(*logins):
            with self.db:
                store.set_meta(self.db, **{levels.KEY: json.dumps(levels.doc(logins, {n: i + 1 for i, n in enumerate(levels.FIELDS)}, {4: True}))})
            return self.roster()["changes"]
        self.seed_account()
        self.assertIsNone(self.roster()["changes"])
        self.assertIn("No login is stored to compare with.", self.page())
        day = 86_400_000
        first, second = {1: record(3, 10, 5), 2: record(3, 10, 5)}, {1: record(4, 10, 6), 2: record(3, 10, 6), 3: record(1, 1, 0)}
        self.assertEqual(seen((day, "a", first)), {"before": None, "at": "2 Jan", "heroes": 0, "new": [], "steps": []})
        self.assertIn("Only one login is stored", self.page())
        got = seen((0, "z", {1: record(1, 1, 1)}), (day, "a", first), (2 * day, "b", second))
        one, two, three = ({"id": n, "name": name, "page": True} for n, name in ((1, "Hero1"), (2, "code2 (id 2)"), (3, self.roster()["heroes"][0]["name"])))
        self.assertEqual((got["before"], got["at"], got["heroes"], [h["id"] for h in got["new"]]), ("2 Jan", "3 Jan", 2, [three["id"]]))
        self.assertEqual(got["steps"], [{"what": "Quality", "from": "Q3", "to": "4", "heroes": [one]}, {"what": "Season level", "from": "5", "to": "6", "heroes": [one, two]}])
        self.assertIn("3 changed between the last two stored logins", self.page())
        self.assertEqual(seen((day, "a", first), (2 * day, "b", first))["steps"], [])
        self.assertIn("none changed", self.page())

    def test_the_hired_heroes_and_which_hire_is_over(self):
        self.seed_account()
        self.assertIsNone(self.roster()["hired"])
        self.assertIn("hired", [r["about"] for r in self.roster()["fresh"]["reasons"]])  # no list of hires: any hero may be one
        with self.db:
            store.set_meta(self.db, account_name="acctx")
        with tempfile.TemporaryDirectory() as root:
            self.app.modes_root, self.app.modes_now = Path(root), 10 * 86400
            path = Path(root) / "state" / "roster-acctx.json"
            path.parent.mkdir()

            def hired(rows, days=3):
                path.write_text(json.dumps({"heroes": [1], "hired": rows, "hire_days": days, "login_ms": 1_700_000_500_000}), encoding="utf-8")
                return [(h["id"], h["until"], h["over"]) for h in self.roster()["hired"]]
            self.assertEqual(hired({"2": 9 * 86400, "1": 2 * 86400}), [(1, "6 Jan", True), (2, "13 Jan", False)])
            self.assertIn("Ended on 6 Jan", self.page())
            self.assertEqual([(h["id"], h["hired"]) for h in sorted(self.roster()["heroes"], key=lambda h: h["id"])], [(2, True), (3, False)])  # an ended hire is not owned, on any page
            attrs = hero_pages.load_attrs(self.db)
            known = account_pages.known(self.app, hero_pages.load_heroes(self.db))
            self.assertEqual([(got["state"], got["copy"] is None) for got in (account_pages.hero_facts(self.app, attrs, h, known) for h in (1, 2))],
                             [("not", True), ("hired", False)])
            self.assertEqual(hired({"1": 0}, None), [(1, None, True)])
            self.assertEqual(hired({}), [])
            self.assertIn("No hired hero.", self.page())
            fresh = self.roster()["fresh"]
            self.assertEqual(fresh["warning"], "Your heroes may have changed.")  # the file is of a newer login
            self.assertEqual([s["login"] for s in fresh["sources"]], ["14 Nov", "14 Nov"])

    def test_the_page_says_what_the_levels_are(self):
        self.seed_account()
        page = self.page()
        self.assertIn("at the start of a battle, worked out by our simulator", page)

    def test_rows_of_another_version_show_one_sentence_and_no_table_on_both_pages(self):
        for version in ("1", None, "3", "5"):
            self.store_docs(version=version)
            if version is None:
                with self.db:
                    self.db.execute("DELETE FROM meta WHERE key='account_version'")
            self.assertEqual(account.read_rows(self.db)[0], "old", version)
            props = self.props()
            self.assertEqual((props["state"], props["version"], props["roster"]), ("old", {"stored": version or "unknown", "read": "2"}, None))
            page = self.page()
            self.assertIn(f"account rows are of version {version or 'unknown'}; this code reads version 2.", page)
            self.assertIn("tools.web account CAPTURES...", page)
            self.assertNotIn("<table", page)
            self.assertEqual((self.copy(1)["state"], self.copy(1)["copy"]), ("old", None))
            code, _, body = server.route(SimpleNamespace(db=self.db, banners=[], site=None), "/account", {})
            self.assertEqual(code, 200)

    def test_read_rows_states(self):
        self.assertEqual(account.read_rows(self.db)[0], "none")
        self.store_docs()
        state, rows, meta = account.read_rows(self.db)
        self.assertEqual((state, sorted(rows), meta["account_version"]), ("ok", [1, 2, 3], "2"))
        self.store_docs(version="1")
        self.assertEqual(account.read_rows(self.db)[:2], ("old", {}))
        self.db.execute("DROP TABLE account")
        self.assertEqual(account.read_rows(self.db)[:2], ("none", {}))

    def test_the_rule_and_version_text_is_escaped(self):
        self.store_docs(version=XSS)
        self.assertNotIn("<script>", self.page())
        self.store_docs(rule=XSS, mutate=lambda docs: docs[0]["played"].update(level=1))
        self.assertNotIn("<script>", self.page())

    def test_the_module_writes_no_tag(self):
        self.assertNotRegex(Path(account_pages.__file__).read_text(encoding="utf-8"), r"</|<(p|td|tr|table)\b")

    def test_route_and_nav(self):
        self.seed_account()
        code, ctype, body = server.route(SimpleNamespace(db=self.db, banners=[], site=None), "/account", {})
        self.assertEqual(code, 200)
        self.assertEqual(nav_links(body.decode())["My roster"], "/account")


class NoLupa(unittest.TestCase):
    def test_the_server_and_pages_load_without_lupa(self):
        code = ("import sys; sys.modules['lupa'] = None\n"
                "import gamelab.web.server, gamelab.web.account_pages, gamelab.web.account\n"
                "print('ok', 'gamelab.sim.host' in sys.modules)")
        r = subprocess.run([sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok False"), r.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
