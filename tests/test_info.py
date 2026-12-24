"""ENV-4 part 2, steps P2-4 and P2-5: `tools.info`, the login diff, the open schedules and the boss names.

Synthetic only: the messages come from a descriptor made here (as `tests/test_modes.py` builds its pool), the config
tables are hand-written Lua tables in a bare Lua runtime, and every uid, id and time is made up. `info.load` is
replaced in the command tests; its own tests replace the readers it calls. The `bosses` tests replace
`tools.modes.newest_reply` and the two config readers by plain values and name the bosses from a hand-made cache."""
import contextlib
import io
import json
import os
import re
import sqlite3
import tempfile
import time
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from gamelab import accounts as registry
from tools import info

U32, I64, MSG, STR, ENUM = 13, 3, 11, 9, 14
ONE, MANY = 1, 3
U1, U2 = 11111111, 22222222
DAY = 86400
DAY0 = 20000 * DAY                    # 2024-10-04 00:00 UTC, seconds
T_OLD = (DAY0 + 3600) * 1000          # 2024-10-04 01:00 UTC, a reply time in ms
T_NEW = (DAY0 + DAY + 7200) * 1000    # 2024-10-05 02:00 UTC
NOW = DAY0 + DAY + 10800              # 2024-10-05 03:00 UTC, the time of the run
HERO_STATS = [f"stat{i:02d}" for i in range(1, 13)]
MORE_PARTS = [f"part{i:02d}" for i in range(1, 14)]
N_PARTS = 5 + len(MORE_PARTS)         # uid, voidRent, gold, name, bag and the rest: every field but heroes, schedules
HEAD = "one: login of 2024-10-05 02:00 UTC against 2024-10-04 01:00 UTC (2 logins read)"


def _pool(with_enum=True):
    pool = descriptor_pool.DescriptorPool()
    f = descriptor_pb2.FileDescriptorProto(name="t_info.proto", package="ti", syntax="proto3")

    def msg(name, *fields):
        m = f.message_type.add(name=name)
        for i, (fname, typ, label, *ref) in enumerate(fields, 1):
            m.field.add(name=fname, number=i, type=typ, label=label, **({"type_name": ".ti." + ref[0]} if ref else {}))

    msg("Hero", ("tid", U32, ONE), ("level", U32, ONE), ("gs", U32, ONE), ("gems", U32, MANY),
        *[(n, U32, ONE) for n in HERO_STATS])
    msg("Sched", ("id", U32, ONE), ("openTs", I64, ONE), ("closeTs", I64, ONE))
    msg("Rent", ("heroID", U32, ONE), ("ts", I64, ONE))
    msg("VoidRent", ("heroes", MSG, MANY, "Rent"))
    msg("User", ("uid", I64, ONE), ("heroes", MSG, MANY, "Hero"), ("schedules", MSG, MANY, "Sched"),
        ("voidRent", MSG, ONE, "VoidRent"), ("gold", U32, ONE), ("name", STR, ONE), ("bag", U32, MANY),
        *[(n, U32, ONE) for n in MORE_PARTS])
    pool.Add(f)
    if with_enum:
        e = descriptor_pb2.FileDescriptorProto(name="t_info_enum.proto", package="enumx", syntax="proto3")
        enum = e.enum_type.add(name="ScheduleType")
        for name, number in (("ScheduleType_None", 0), ("ScheduleType_Arena", 1), ("Tower", 2)):
            enum.value.add(name=name, number=number)
        pool.Add(e)
    return pool


POOL = _pool()
User = message_factory.GetMessageClass(POOL.FindMessageTypeByName("ti.User"))


def a_user(uid=U1, heroes=(), schedules=(), hires=(), **parts):
    """A login: `heroes` are dicts of hero fields, `schedules` (id, open, close), `hires` (hero id, start)."""
    u = User(uid=uid, **parts)
    for h in heroes:
        u.heroes.add(**h)
    for sid, opens, closes in schedules:
        u.schedules.add(id=sid, openTs=opens, closeTs=closes)
    for hero, ts in hires:
        u.voidRent.heroes.add(heroID=hero, ts=ts)
    return u


def a_cfg(schedule=None, rent_days=30):
    """A bare Lua runtime with the two client functions the tool calls and hand-written tables: `schedule`
    {id: Type or None}, `rent_days` the hire length (None: the lookup function is missing, so it cannot be read)."""
    from lupa import lua54
    lua = lua54.LuaRuntime()
    lua.execute("ed = {ConfigMgr = {LoadConfigFile = function() end}, tables = {}}\n"
                "function ed.getDataTable(n) return ed.tables[n] end")
    rows = ", ".join(f"[{i}] = {{{'' if t is None else f'Type = {t}'}}}" for i, t in (schedule or {}).items())
    lua.execute(f"ed.tables.Schedule = {{{rows}}}")
    if rent_days is not None:
        lua.execute(f"ed.tables.VoidRent = {{[1] = {{RentDurationDays = {rent_days}}}}}\n"
                    "function ed.lookupDataTable(n, _, id) return ed.tables[n] and ed.tables[n][id] end")
    return lua


class Commands(unittest.TestCase):
    """`info.main` with `info.load` replaced by hand-built logins."""

    def run_main(self, *argv, logins=(), name="one", cfg=None, now=NOW, load=None):
        got = info.Loaded(name, list(logins), cfg if cfg is not None else a_cfg(), POOL)
        self.loads = 0

        def fake(args):
            self.loads += 1
            return got

        out, err = io.StringIO(), io.StringIO()
        before = dict(os.environ)
        with mock.patch.dict(os.environ), mock.patch.object(info, "load", load or fake), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = info.main([str(a) for a in argv], now=now)
            except SystemExit as e:
                code = e.code
        self.assertEqual(dict(os.environ), before)
        return code, out.getvalue().splitlines(), err.getvalue()

    def diff(self, old, new, *argv, **kw):
        return self.run_main("diff", "--acct", "one", *argv, logins=[(T_OLD, old), (T_NEW, new)], **kw)


class Diff(Commands):
    def test_one_login_only(self):
        code, lines, _ = self.run_main("diff", "--acct", "one", logins=[(T_NEW, a_user())])
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["one: 1 login read, --back 1 needs 2"])

    def test_back_2_with_two_logins(self):
        code, lines, _ = self.diff(a_user(), a_user(), "--back", "2")
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["one: 2 logins read, --back 2 needs 3"])

    def test_back_2_with_three_logins_compares_the_newest_with_the_oldest(self):
        logins = [(T_OLD, a_user(gold=1)), (T_OLD + 1000, a_user(gold=2)), (T_NEW, a_user(gold=1))]
        code, lines, _ = self.run_main("diff", "--acct", "one", "--back", "2", logins=logins)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "one: login of 2024-10-05 02:00 UTC against 2024-10-04 01:00 UTC (3 logins read)")
        self.assertIn(f"parts changed: 0 of {N_PARTS}", lines)
        code, lines, _ = self.run_main("diff", "--acct", "one", logins=logins)
        self.assertIn(f"parts changed: 1 of {N_PARTS}: gold", lines)

    def test_back_0_is_a_usage_error_before_anything_is_read(self):
        code, lines, err = self.diff(a_user(), a_user(), "--back", "0")
        self.assertEqual((code, lines, self.loads), (2, [], 0))
        self.assertIn("--back must be 1 or more", err)

    def test_hero_added_removed_changed_and_unchanged(self):
        old = a_user(heroes=[dict(tid=1, level=10, gs=100), dict(tid=2, level=5, gs=50), dict(tid=3, level=7, gs=70)])
        new = a_user(heroes=[dict(tid=1, level=11, gs=120), dict(tid=3, level=7, gs=70), dict(tid=4, level=1, gs=9)])
        code, lines, _ = self.diff(old, new)
        self.assertEqual(code, 0)
        self.assertEqual(lines, [HEAD,
                                 "heroes: 3 -> 3; added 1, removed 1, changed 1",
                                 "  changed fields: gs 1, level 1",
                                 f"parts changed: 0 of {N_PARTS}",
                                 "hired: 0",
                                 "schedules: opened 0, closed 0"])

    def test_a_field_counts_once_per_hero_and_ranks_by_count_then_name(self):
        old = a_user(heroes=[dict(tid=1, level=1, gs=1, gems=[1, 2]), dict(tid=2, level=1, gs=1), dict(tid=3)])
        new = a_user(heroes=[dict(tid=1, level=2, gs=2, gems=[2, 1]), dict(tid=2, level=2, gs=1), dict(tid=3)])
        _, lines, _ = self.diff(old, new)
        self.assertEqual(lines[1:3], ["heroes: 3 -> 3; added 0, removed 0, changed 2",
                                      "  changed fields: level 2, gems 1, gs 1"])

    def test_more_than_ten_changed_field_names(self):
        old = a_user(heroes=[dict(tid=1)])
        new = a_user(heroes=[dict(tid=1, level=1, **{n: 1 for n in HERO_STATS})])
        _, lines, _ = self.diff(old, new)
        names = ["level"] + HERO_STATS[:9]
        self.assertEqual(lines[2], "  changed fields: " + ", ".join(f"{n} 1" for n in names) + ", +3 more")

    def test_no_change_at_all(self):
        def same():
            return a_user(heroes=[dict(tid=1, level=3)], schedules=[(5, DAY0, 0)], hires=[(1, DAY0)], gold=4, bag=[1])
        code, lines, _ = self.diff(same(), same())
        self.assertEqual(code, 0)
        self.assertEqual(lines, [HEAD,
                                 "heroes: 1 -> 1; added 0, removed 0, changed 0",
                                 f"parts changed: 0 of {N_PARTS}",
                                 "hired: 1: hero 1 ends 2024-11-03 00:00 UTC",
                                 "schedules: opened 0, closed 0"])

    def test_parts_are_named_in_the_messages_order_and_capped_at_twelve(self):
        self.assertEqual(len(User.DESCRIPTOR.fields) - 2, N_PARTS)
        new = a_user(gold=1, name="x", bag=[3], hires=[(1, DAY0)], **{n: 1 for n in MORE_PARTS})
        _, lines, _ = self.diff(a_user(), new)
        names = ["voidRent", "gold", "name", "bag"] + MORE_PARTS[:8]
        self.assertEqual(lines[2], f"parts changed: 17 of {N_PARTS}: " + ", ".join(names) + ", +5 more")

    def test_heroes_and_schedules_are_not_parts(self):
        _, lines, _ = self.diff(a_user(), a_user(heroes=[dict(tid=1)], schedules=[(5, DAY0, 0)]))
        self.assertIn(f"parts changed: 0 of {N_PARTS}", lines)

    def test_a_hire_with_two_records_the_last_decides(self):
        late, early = DAY0 - 10 * DAY, DAY0 - 40 * DAY
        _, lines, _ = self.diff(a_user(), a_user(hires=[(7, early), (7, late)]))
        self.assertEqual(lines[3], "hired: 1: hero 7 ends 2024-10-24 00:00 UTC")
        _, lines, _ = self.diff(a_user(), a_user(hires=[(7, late), (7, early)]))
        self.assertEqual(lines[3], "hired: 1: hero 7 ends 2024-09-24 00:00 UTC (ended)")

    def test_a_hire_that_ended_before_the_newer_login(self):
        new = a_user(hires=[(7, DAY0 - 10 * DAY), (8, DAY0 - 31 * DAY)])
        _, lines, _ = self.diff(a_user(), new)
        self.assertEqual(lines[3], "hired: 2: hero 8 ends 2024-10-03 00:00 UTC (ended); "
                                   "hero 7 ends 2024-10-24 00:00 UTC")

    def test_a_hire_that_ends_exactly_at_the_newer_login_has_not_ended(self):
        _, lines, _ = self.diff(a_user(), a_user(hires=[(7, T_NEW // 1000 - 30 * DAY)]))
        self.assertEqual(lines[3], "hired: 1: hero 7 ends 2024-10-05 02:00 UTC")

    def test_hire_length_not_readable(self):
        new = a_user(hires=[(8, DAY0), (7, DAY0)])
        _, lines, _ = self.diff(a_user(), new, cfg=a_cfg(rent_days=None))
        self.assertEqual(lines[3], "hired: 2: hero 7, hero 8; ends not known")

    def test_schedule_with_no_config_row_and_a_type_the_enum_lacks(self):
        new = a_user(schedules=[(1, DAY0, DAY0 + 7 * DAY), (2, DAY0, 0), (3, DAY0, DAY0 + DAY), (4, DAY0, 0)])
        old = a_user(schedules=[(2, DAY0, 0), (6, DAY0, 0)])
        code, lines, _ = self.diff(old, new, cfg=a_cfg(schedule={1: 1, 2: 2, 3: 9, 6: 2}))
        self.assertEqual(code, 0)
        self.assertEqual(lines[4:], ["schedules: opened 3, closed 1",
                                     "  opened: Arena (id 1), closes 2024-10-11 00:00 UTC",
                                     "  opened: type 9 (id 3), closes 2024-10-05 00:00 UTC",
                                     "  opened: ? (id 4), closes no end",
                                     "  closed: Tower (id 6)"])

    def test_at_most_four_lines_of_each_and_fifteen_in_all(self):
        old = a_user(heroes=[dict(tid=1)], schedules=[(i, DAY0, 0) for i in range(10, 15)])
        new = a_user(heroes=[dict(tid=1, level=2)], schedules=[(i, DAY0, 0) for i in range(20, 26)], gold=1,
                     hires=[(1, DAY0)])
        code, lines, _ = self.diff(old, new)
        self.assertEqual(code, 0)
        self.assertEqual(lines[5], "schedules: opened 6, closed 5")
        self.assertEqual([x.split("(")[1] for x in lines[6:14]],
                         [f"id {i}), closes no end" for i in range(20, 24)] + [f"id {i})" for i in range(10, 14)])
        self.assertEqual(lines[14], "  +3 more")
        self.assertEqual(len(lines), 15)


class Schedules(Commands):
    ROWS = [(1, DAY0 - 1800, NOW + 2 * DAY),        # open since 23:30 UTC of the day before, closes in 2 days
            (2, DAY0, 0),                           # no end
            (3, DAY0, NOW),                         # closes exactly at the run's time
            (4, NOW + 3600, NOW + 30 * DAY),        # opens later
            (5, DAY0, NOW + 7 * DAY),               # closes exactly 7 days after the run
            (6, DAY0, NOW + 7 * DAY + 1)]           # one second later
    HEAD = ("one: login of 2024-10-05 02:00 UTC (1 h old): 6 schedules; open 4 (no end 1), not yet open 1, "
            "ended since the login 1")
    LATER = "  2024-11-04 03:00 UTC  ? (id 4), not yet open, opens 2024-10-05 04:00 UTC"

    def schedules(self, *argv, rows=None, **kw):
        user = a_user(schedules=self.ROWS if rows is None else rows)
        kw.setdefault("cfg", a_cfg(schedule={1: 1, 2: 2}))
        return self.run_main("schedules", "--acct", "one", *argv, logins=[(T_OLD, a_user()), (T_NEW, user)], **kw)

    def test_the_default_list(self):
        code, lines, _ = self.schedules()
        self.assertEqual(code, 0)
        self.assertEqual(lines, [self.HEAD, self.LATER,
                                 "  2024-10-07 03:00 UTC  Arena (id 1), opened 2024-10-03",
                                 "  2024-10-12 03:00 UTC  ? (id 5), opened 2024-10-04"])

    def test_no_end_is_never_closing_within(self):
        code, lines, _ = self.schedules("--within", "100000")
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], self.HEAD)
        self.assertEqual([x for x in lines if "(id 2)" in x], [])
        self.assertEqual(len(lines), 5)  # ids 4, 1, 5 and 6

    def test_a_schedule_that_closes_at_the_runs_time_is_ended(self):
        _, lines, _ = self.schedules()
        self.assertIn("ended since the login 1", lines[0])
        self.assertEqual([x for x in lines if "(id 3)" in x], [])
        _, lines, _ = self.schedules(now=NOW - 1)  # a second earlier it is still open, and closes within the week
        self.assertIn("open 5 (no end 1), not yet open 1, ended since the login 0", lines[0])
        self.assertEqual([x for x in lines if "(id 3)" in x], ["  2024-10-05 03:00 UTC  ? (id 3), opened 2024-10-04"])

    def test_not_yet_open_is_listed_with_within_0_too(self):
        code, lines, _ = self.schedules("--within", "0")
        self.assertEqual(code, 0)
        self.assertEqual(lines, [self.HEAD, self.LATER])

    def test_within_below_0_is_a_usage_error(self):
        code, lines, err = self.schedules("--within", "-1")
        self.assertEqual((code, lines, self.loads), (2, [], 0))
        self.assertIn("--within must be 0 or more", err)

    def test_all_prints_every_row_with_no_end_last(self):
        code, lines, _ = self.schedules("--all")
        self.assertEqual(code, 0)
        self.assertEqual(lines, [self.HEAD, self.LATER,
                                 "  2024-10-05 03:00 UTC  ? (id 3), opened 2024-10-04 (ended)",
                                 "  2024-10-07 03:00 UTC  Arena (id 1), opened 2024-10-03",
                                 "  2024-10-12 03:00 UTC  ? (id 5), opened 2024-10-04",
                                 "  2024-10-12 03:00 UTC  ? (id 6), opened 2024-10-04",
                                 "  no end                Tower (id 2), opened 2024-10-04"])

    def test_more_than_twelve_rows(self):
        rows = [(i, DAY0, NOW + i * 60) for i in range(1, 16)]
        code, lines, _ = self.schedules(rows=rows)
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 14)
        self.assertTrue(lines[12].endswith("(id 12), opened 2024-10-04"), lines[12])
        self.assertEqual(lines[13], "  +3 more (--all lists every row)")
        code, lines, _ = self.schedules("--all", rows=rows)
        self.assertEqual((code, len(lines)), (0, 16))
        self.assertTrue(lines[15].endswith("(id 15), opened 2024-10-04"), lines[15])

    def test_no_login(self):
        code, lines, _ = self.run_main("schedules", "--acct", "one")
        self.assertEqual((code, lines), (1, ["one: 0 logins read"]))

    def test_a_login_with_no_server_time(self):
        code, lines, _ = self.run_main("schedules", "--acct", "one", logins=[(0, a_user(schedules=[(2, DAY0, 0)]))])
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "one: login of time not known (age not known): 1 schedules; open 1 (no end 1), "
                                   "not yet open 0, ended since the login 0")


class Times(Commands):
    def lines(self):
        new = a_user(hires=[(7, DAY0 - 10 * DAY)], schedules=[(1, DAY0 - 1800, NOW + 2 * DAY)])
        got = self.diff(a_user(), new)[1]
        login = (T_NEW, a_user(schedules=Schedules.ROWS))
        return got + self.run_main("schedules", "--acct", "one", "--all", logins=[login])[1]

    def test_every_time_printed_names_utc(self):
        text = "\n".join(self.lines())
        stamps = re.findall(r"\d{4}-\d\d-\d\d \d\d:\d\d", text)
        self.assertGreaterEqual(len(stamps), 10)
        self.assertEqual(len(re.findall(r"\d{4}-\d\d-\d\d \d\d:\d\d UTC", text)), len(stamps))
        self.assertIn("opened 2024-10-03", text)  # 23:30 UTC of the day before: the date is UTC's

    @unittest.skipUnless(hasattr(time, "tzset"), "the local time zone cannot be changed on this platform")
    def test_the_lines_do_not_depend_on_the_local_time_zone(self):
        got = {}
        try:
            for zone in ("UTC", "Pacific/Kiritimati", "America/Anchorage"):
                with mock.patch.dict(os.environ, {"TZ": zone}):
                    time.tzset()
                    got[zone] = self.lines()
        finally:
            time.tzset()
        self.assertEqual(got["Pacific/Kiritimati"], got["UTC"])
        self.assertEqual(got["America/Anchorage"], got["UTC"])


class ScheduleTypes(unittest.TestCase):
    def test_names_from_the_enum_without_the_prefix(self):
        cfg = a_cfg(schedule={1: 1, 2: 2, 3: 9, 4: None})
        self.assertEqual(info.schedule_types(cfg, POOL), {1: "Arena", 2: "Tower", 3: "type 9", 4: "None"})

    def test_a_pool_without_the_enum(self):
        self.assertEqual(info.schedule_types(a_cfg(schedule={1: 1, 3: 9}), _pool(with_enum=False)),
                         {1: "type 1", 3: "type 9"})

    def test_an_empty_table(self):
        self.assertEqual(info.schedule_types(a_cfg(), POOL), {})


class OwnLogins(unittest.TestCase):
    TABLE = {"one": U1, "two": U2}

    def test_sorted_by_server_time_then_read_order(self):
        a, b, c = a_user(gold=1), a_user(gold=2), a_user(gold=3)
        rows = [(T_NEW, 1, "x", a), (T_OLD, 2, "x", b), (T_OLD + 5, 3, "y", c), (T_NEW, 4, "y", a_user(U2))]
        name, logins = info.own_logins(rows, self.TABLE, "one")
        self.assertEqual(name, "one")
        self.assertEqual([(ms, u.gold) for ms, u in logins], [(T_OLD, 2), (T_OLD + 5, 3), (T_NEW, 1)])

    def test_two_logins_with_the_same_server_time_count_once(self):
        rows = [(T_NEW, 1, "x", a_user(gold=1)), (T_OLD, 2, "x", a_user()), (T_NEW, 3, "y", a_user(gold=3))]
        _, logins = info.own_logins(rows, self.TABLE, "one")
        self.assertEqual([(ms, u.gold) for ms, u in logins], [(T_OLD, 0), (T_NEW, 3)])  # the later read is kept

    def test_a_login_with_no_server_time_ranks_oldest(self):
        rows = [(T_OLD, 1, "x", a_user(gold=1)), (0, 2, "x", a_user(gold=2)), (T_NEW, 3, "x", a_user(gold=3))]
        _, logins = info.own_logins(rows, self.TABLE, "one")
        self.assertEqual([(ms, u.gold) for ms, u in logins], [(0, 2), (T_OLD, 1), (T_NEW, 3)])

    def test_two_accounts_and_no_name(self):
        rows = [(T_OLD, 1, "x", a_user(U1)), (T_NEW, 2, "x", a_user(U2))]
        with self.assertRaises(registry.AccountError) as c:
            info.own_logins(rows, self.TABLE)
        self.assertNotIn(str(U1), str(c.exception))

    def test_an_unknown_name(self):
        with self.assertRaises(registry.AccountError):
            info.own_logins([(T_OLD, 1, "x", a_user(U1))], self.TABLE, "three")

    def test_one_account_and_no_name(self):
        self.assertEqual(info.own_logins([(T_OLD, 1, "x", a_user(U2))], self.TABLE)[0], "two")
        self.assertEqual(info.own_logins([(T_OLD, 1, "x", a_user(U2))], {})[0], "an unregistered account")
        self.assertEqual(info.own_logins([], self.TABLE), (None, []))

    def test_a_name_with_no_login(self):
        self.assertEqual(info.own_logins([(T_OLD, 1, "x", a_user(U2))], self.TABLE, "one"), ("one", []))


class Load(unittest.TestCase):
    """`info.main` with the real `info.load` on a made-up work folder: the readers it calls are replaced."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.work, self.hot = self.tmp / "work", self.tmp / "hot"
        for base in (self.work, self.hot):  # the pack's folder reaches the same keys (a link on the workstation)
            (base / "keys").mkdir(parents=True)
            for name, uid in (("one", U1), ("two", U2)):
                (base / "keys" / f"{name}.uid").write_text(f"{uid}\n", encoding="utf-8", newline="\n")
        self.logins = {}   # folder name -> [(svrMs, Dn_User)]
        self.events = []
        self.key, self.pack = b"0123456789abcdef", True

    def folder(self, name, *logins, sub="captures/streams"):
        d = self.work / sub / name
        d.mkdir(parents=True)
        self.logins[name] = list(logins)
        return d

    def scan(self, dirs, pool, key):
        self.events.append(("scan", [str(d) for d in dirs], os.environ.get("GAMELAB_WORK_DIR")))
        rows = []
        for d in dirs:
            for ms, user in self.logins[Path(d).name]:
                rows.append((ms, len(rows) + 1, str(d), user))
        return rows, [], Counter()

    def switch(self):
        self.events.append(("switch",))
        os.environ["GAMELAB_WORK_DIR"] = str(self.hot)

    def run_main(self, *argv, now=NOW):
        cfg = a_cfg(schedule={1: 1})
        out, err = io.StringIO(), io.StringIO()
        before = dict(os.environ)
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}), \
                mock.patch.object(info.capture_coverage, "main_work", lambda: self.work), \
                mock.patch.object(info.mode_smoke, "use_hotupdate_pack", self.switch), \
                mock.patch.object(info.lineup, "scan_captures", self.scan), \
                mock.patch("gamelab.sim.host.available", lambda: self.pack), \
                mock.patch("gamelab.sim.host.pool", lambda: POOL), \
                mock.patch("gamelab.sim.host.new_runtime", lambda: cfg), \
                mock.patch("gamelab.sim.host.load", lambda lua: self.events.append(("runtime",))), \
                mock.patch("gamelab.server.codec.request_key", lambda: self.key), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = info.main([str(a) for a in argv], now=now)
            except SystemExit as e:
                code = e.code
        self.assertEqual(dict(os.environ), before)
        return code, out.getvalue().splitlines(), err.getvalue()

    def kinds(self):
        return [e[0] for e in self.events]

    def test_the_default_folders_and_the_account_folders_beside_them(self):
        a = self.folder("a", (T_OLD, a_user(gold=1)))
        b = self.folder("b", (T_NEW, a_user(U2)))
        s = self.folder("s1", (T_NEW, a_user(gold=2)), sub="modes/state")
        r = self.folder("r1", (T_OLD, a_user(gold=3)), sub="records/sessions")
        code, lines, _ = self.run_main("diff", "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(self.kinds(), ["switch", "scan", "scan", "runtime"])
        self.assertEqual(self.events[1][1], [str(a), str(b)])
        self.assertEqual(self.events[2][1], [str(r), str(s)])
        # the session's login at T_OLD is read after the capture's: one login per server time, the later read
        self.assertEqual(lines[0], HEAD)
        self.assertEqual(lines[2], f"parts changed: 1 of {N_PARTS}: gold")

    def test_no_capture_folder(self):
        code, lines, err = self.run_main("schedules", "--acct", "one")
        self.assertEqual((code, lines, self.events), (1, [], []))
        self.assertIn("no capture folder", err)

    def test_no_pack(self):
        self.folder("a", (T_OLD, a_user()))
        self.pack = False
        code, lines, err = self.run_main("schedules", "--acct", "one")
        self.assertEqual((code, lines, self.kinds()), (1, [], ["switch"]))
        self.assertIn("no decoded pack", err)

    def test_no_request_key(self):
        self.folder("a", (T_OLD, a_user()))
        self.key = None
        code, lines, err = self.run_main("diff", "--acct", "one")
        self.assertEqual((code, lines, self.kinds()), (1, [], ["switch"]))
        self.assertIn("no request key", err)

    def test_two_accounts_and_no_acct(self):
        self.folder("a", (T_OLD, a_user(U1)), (T_NEW, a_user(U2)))
        for command in ("diff", "schedules"):
            code, lines, err = self.run_main(command)
            self.assertEqual((code, lines), (2, []), command)
            self.assertIn("2 accounts found (one, two): choose one with --acct NAME", err)
            self.assertNotIn(str(U1), err)
        self.assertNotIn("runtime", self.kinds())

    def test_an_unknown_acct_stops_before_the_folders_are_read(self):
        self.folder("a", (T_OLD, a_user(U1)))
        for command in ("diff", "schedules"):
            code, lines, err = self.run_main(command, "--acct", "three")
            self.assertEqual((code, lines), (2, []), command)
            self.assertIn("unknown account 'three'", err)
        self.assertEqual(self.kinds(), ["switch", "switch"])

    def test_one_account_and_no_acct_is_named_from_the_registry(self):
        self.folder("a", (T_NEW, a_user(U2, schedules=[(1, DAY0, 0)])))
        code, lines, _ = self.run_main("schedules")
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith("two: login of 2024-10-05 02:00 UTC (1 h old): 1 schedules"), lines[0])

    def test_fewer_logins_than_back_needs(self):
        self.folder("a", (T_OLD, a_user(U1)), (T_NEW, a_user(U2)))
        code, lines, _ = self.run_main("diff", "--acct", "one")
        self.assertEqual((code, lines), (1, ["one: 1 login read, --back 1 needs 2"]))

    def test_a_folder_that_is_not_a_directory(self):
        self.folder("a", (T_OLD, a_user()))
        for command in ("diff", "schedules"):
            code, lines, err = self.run_main(command, "--acct", "one", self.work / "captures" / "streams" / "none")
            self.assertEqual((code, lines), (2, []), command)
            self.assertIn("is not a directory", err)
        self.assertEqual(self.events, [])

    def test_a_work_prefix_is_resolved_before_the_pack_is_switched(self):
        a = self.folder("a", (T_OLD, a_user()), (T_NEW, a_user(gold=1)))
        self.folder("b", (T_NEW, a_user(U2)))
        code, lines, _ = self.run_main("diff", "--acct", "one", "WORK/captures/streams/a")
        self.assertEqual(code, 0)
        self.assertEqual(self.kinds()[:2], ["switch", "scan"])
        # the folder is the main work folder's, though the scan runs with the work folder switched to the pack's
        self.assertEqual(self.events[1][1], [str(a)])
        self.assertEqual(self.events[1][2], str(self.hot))
        self.assertEqual(lines[0], HEAD)

    def test_a_given_folder_is_read_in_place_of_the_default(self):
        a = self.folder("a", (T_NEW, a_user(schedules=[(1, DAY0, 0)])))
        self.folder("b", (T_NEW + 1000, a_user(schedules=[])))
        code, lines, _ = self.run_main("schedules", "--acct", "one", a)
        self.assertEqual(code, 0)
        self.assertEqual(self.events[1][1], [str(a)])
        self.assertIn("1 schedules", lines[0])

    def test_bosses_asks_for_the_reply_with_the_folders_the_key_and_the_uid_of_the_load(self):
        a = self.folder("a", (T_NEW, a_user()))
        self.folder("b", (T_NEW, a_user(U2)))
        state = self.folder("s1", sub="modes/state")
        asked = []
        with mock.patch.object(info.modes, "newest_reply", lambda dirs, *a, **kw: asked.append((dirs, a, kw))), \
                mock.patch.object(info.modes, "read_hunt_config", lambda lua: ({}, {})):
            code, lines, _ = self.run_main("bosses", "--acct", "one", "--db", self.tmp / "web",
                                           "WORK/captures/streams/a")
        self.assertEqual(self.kinds(), ["switch", "scan", "scan", "runtime"])
        (dirs, rest, kw), = asked
        self.assertEqual(dirs, [str(a), str(state)])
        self.assertEqual(rest, ("dreamBoss", "openPanel", POOL, self.key))
        self.assertEqual(kw["uid"], U1)
        # no reply and a login with no Dream Hunt schedule: both lines say so, and the exit code is 1
        self.assertEqual((code, lines[0], len(lines)), (1, "one: no Dream Realm panel reply in the folders read", 2))
        self.assertTrue(lines[1].startswith("Dream Hunt: the login has no Dream Hunt schedule"), lines[1])


# ---- bosses (step P2-5): every id and name below is made up
G1, G2, G3, G_NONE = 71, 72, 73, 74   # Dream Realm boss groups; G_NONE is not in the boss table
REALM = {G1: [(7101, [501, 502]), (7102, [503]), (7103, [504])],   # group: [(BossID, reward ids)] from level 1
         G2: [(7201, [511])], G3: [(7301, [521])]}
SEASON = 3
HUNT_ROWS = {901: (5, 0, 0)}                                        # schedule id: (span, ActiveDays, DebriefDays)
HUNT_WEEKS = {5: {1: (61, 1, 0), 2: (62, 1, 0), 3: (63, 1, 0)}}    # span: {week: (group, std level, buff)}
UNITS = {8101: "Boss One", 8102: "Boss Two", 8103: "Boss Three",
         8201: "Hunt A", 8202: "Hunt B", 8203: "Hunt C", 8204: "Hunt D", 8205: "Hunt E"}
BOSS_NAMES = {"realm": {"7101": {"unit": 8101, "level": 1}, "7102": {"unit": 8101, "level": 2},
                        "7201": {"unit": 8102, "endless": True}, "7301": {"unit": 8103, "level": 1}},
              "hunt": {"61": [8201, 8202, 8203, 8204, 8205]}}
REPLY_HEAD = "one: Dream Realm, calendar of the panel reply of 2024-10-05 02:00 UTC"
NO_REPLY = "one: no Dream Realm panel reply in the folders read"
HUNT_LINE = "Dream Hunt week 1 of 3: field 1 Hunt A; field 2 Hunt B; field 3 Hunt C; field 4 Hunt D; field 5 Hunt E"
NO_HUNT = ("Dream Hunt: no Dream Hunt schedule of the login is open at 2024-10-05 03:00 UTC (schedules [901]): pick "
           "another --date")


def boss_cache(folder, skip=()):
    """A `site.db` with the two tables the name functions read (`gamelab/web/store.py` SCHEMA), without the units of
    `skip`."""
    db = sqlite3.connect(str(Path(folder) / "site.db"))
    with db:
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE names (kind TEXT, id INTEGER, name TEXT, status TEXT, codename TEXT, "
                   "PRIMARY KEY (kind, id))")
        for tid, name in UNITS.items():
            if tid not in skip:
                db.execute("INSERT INTO names VALUES ('unit', ?, ?, 'en', 'c')", (tid, name))
        db.execute("INSERT INTO meta VALUES ('mode_names', ?)", (json.dumps(BOSS_NAMES),))
    db.close()


def a_panel(calendar=((DAY0 + DAY, G1), (DAY0 + 2 * DAY, G2), (DAY0 + 3 * DAY, G3)), entries=((G1, 1, (501, 502)),)):
    """A `dreamBoss` `openPanel` reply as plain values: `calendar` (start, group), `entries` (group, server level,
    received reward ids). The default calendar starts on the day of NOW; G1's level 1 has every reward received."""
    return types.SimpleNamespace(
        bossCalendars=[types.SimpleNamespace(startTs=t, bossGroup=g) for t, g in calendar],
        dreamBoss=types.SimpleNamespace(seasonType=SEASON, groups=[
            types.SimpleNamespace(bossGroup=g, level=level, recvdDamageRewardIDs=list(got))
            for g, level, got in entries]))


def a_hunter(schedules=((901, DAY0, DAY0 + 21 * DAY),)):
    """A login as plain values: its uid and its schedules (id, open, close), one Dream Hunt schedule open at NOW."""
    return types.SimpleNamespace(uid=U1, schedules=[
        types.SimpleNamespace(id=i, openTs=a, closeTs=b, modifiedActiveTs=0, modifiedDebriefTs=0, spanID=0)
        for i, a, b in schedules])


class WorkArg(unittest.TestCase):
    def test_the_work_prefix_is_the_main_work_folder_whatever_the_variable_says(self):
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as other, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": other}):
            self.assertEqual(info._work_arg("WORK/x"), info.capture_coverage.main_work() / "x")
            self.assertNotEqual(info._work_arg("WORK/x").resolve(), (Path(other) / "x").resolve())
            for text in ("x", "x/WORK/y", "WORKS/x", str(Path(other) / "x")):  # no prefix: unchanged
                self.assertEqual(info._work_arg(text), Path(text))
        self.assertEqual(dict(os.environ), before)


class Bosses(unittest.TestCase):
    """`info.main bosses` with `info.load`, `modes.newest_reply` and the two config readers replaced."""
    FOLDERS = [Path("/made-up/captures/streams/a"), Path("/made-up/captures/streams/b")]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.web = Path(tmp.name).resolve()
        self.loads, self.asked, self.dream_calls = 0, [], []

    def run_main(self, *argv, panel=True, user=None, cache=True, skip=(), logins=None, now=NOW, said=None):
        """(exit code, stdout lines, stderr). `panel`: True the default reply, None no reply, else the reply's panel.
        `cache`: False for no `site.db` in the `--db` folder. `said`: a line the replaced `newest_reply` prints."""
        if cache and not (self.web / "site.db").exists():
            boss_cache(self.web, skip)
        if logins is None:
            logins = [(T_OLD, a_hunter(())), (T_NEW, user or a_hunter())]
        cfg = object()   # the runtime is only handed to the config readers, which are replaced

        def load(args):
            self.loads += 1
            return info.Loaded("one", logins, cfg, POOL, self.FOLDERS, b"made-up key")

        def newest_reply(dirs, module, body, pool=None, key=None, usable=None, uid=None):
            self.asked.append((dirs, module, body, pool, key, usable, uid))
            if said:
                print(said)
            return None if panel is None else (a_panel() if panel is True else panel, T_NEW, "a")

        def read_dream_config(lua, group, season):
            self.dream_calls.append((lua is cfg, group, season))
            return REALM.get(group), {}

        out, err = io.StringIO(), io.StringIO()
        before = dict(os.environ)
        with mock.patch.dict(os.environ), mock.patch.object(info, "load", load), \
                mock.patch.object(info.modes, "newest_reply", newest_reply), \
                mock.patch.object(info.modes, "default_state", lambda dirs: [Path("/made-up/modes/state/s")]), \
                mock.patch.object(info.modes, "read_dream_config", read_dream_config), \
                mock.patch.object(info.modes, "read_hunt_config", lambda lua: (HUNT_ROWS, HUNT_WEEKS)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = info.main(["bosses", "--acct", "one", "--db", str(self.web), *map(str, argv)], now=now)
            except SystemExit as e:
                code = e.code
        self.assertEqual(dict(os.environ), before)
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_the_days_and_the_week(self):
        code, lines, _ = self.run_main("--days", "3")
        self.assertEqual(code, 0)
        self.assertEqual(lines, [REPLY_HEAD, "  2024-10-05: Boss One, level 2", "  2024-10-06: Boss Two, Endless",
                                 "  2024-10-07: Boss Three, level 1", HUNT_LINE])
        self.assertEqual(self.dream_calls, [(True, G1, SEASON), (True, G2, SEASON), (True, G3, SEASON)])

    def test_the_reply_is_asked_for_as_dream_realm_asks(self):
        self.run_main()
        (dirs, module, body, pool, key, usable, uid), = self.asked
        self.assertEqual(dirs, [str(d) for d in self.FOLDERS] + ["/made-up/modes/state/s"])
        self.assertEqual((module, body, pool, key, uid), ("dreamBoss", "openPanel", POOL, b"made-up key", U1))
        self.assertTrue(usable(a_panel()))
        self.assertFalse(usable(a_panel(calendar=())))   # a reply with no calendar is passed over

    def test_no_panel_reply(self):
        code, lines, _ = self.run_main(panel=None)
        self.assertEqual((code, lines), (0, [NO_REPLY, HUNT_LINE]))

    def test_a_date_before_the_first_calendar_entry(self):
        code, lines, _ = self.run_main("--date", "2024-10-04", "--days", "2")
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "  2024-10-04: 2024-10-04 is before the first calendar entry (2024-10-05 00:00): "
                                   "give --boss-group")
        self.assertEqual(lines[2:], ["  2024-10-05: Boss One, level 2", HUNT_LINE])

    def test_a_date_past_the_last_entry_is_the_assumed_cycle(self):
        code, lines, _ = self.run_main("--date", "2024-10-07", "--days", "3")
        self.assertEqual(code, 0)
        self.assertEqual(lines[1:4], ["  2024-10-07: Boss Three, level 1",
                                      "  2024-10-08: Boss One, level 2; ASSUMED: cycle",
                                      "  2024-10-09: Boss Two, Endless; ASSUMED: cycle"])

    def test_a_day_inside_the_calendar_that_starts_no_entry(self):
        code, lines, _ = self.run_main("--days", "2", panel=a_panel(calendar=((DAY0 + DAY, G1), (DAY0 + 3 * DAY, G3))))
        self.assertEqual(code, 0)
        self.assertEqual(lines[1:3], ["  2024-10-05: Boss One, level 2",
                                      "  2024-10-06: 2024-10-06 is inside the calendar but starts no entry: give "
                                      "--boss-group"])

    def test_a_group_that_is_not_in_the_boss_table(self):
        panel = a_panel(calendar=((DAY0 + DAY, G_NONE), (DAY0 + 2 * DAY, G2)))
        code, lines, _ = self.run_main("--days", "2", panel=panel)
        self.assertEqual(code, 0)
        self.assertEqual(lines[1:], [f"  2024-10-05: BossGroup {G_NONE} is not in the game's DreamBoss config",
                                     "  2024-10-06: Boss Two, Endless", HUNT_LINE])

    def test_the_level_is_the_server_level_plus_one_when_every_reward_is_received(self):
        with mock.patch.object(info.modes, "pick_level", wraps=info.modes.pick_level) as pick:
            _, lines, _ = self.run_main("--days", "2")
        self.assertEqual(lines[1], "  2024-10-05: Boss One, level 2")
        self.assertEqual(pick.call_args_list, [mock.call(1, [501, 502], [[501, 502], [503], [504]], 3),
                                               mock.call(None, (), [[511]], 1)])   # no entry for the group: level 1
        _, lines, _ = self.run_main("--days", "1", panel=a_panel(entries=((G1, 1, (501,)),)))
        self.assertEqual(lines[1], "  2024-10-05: Boss One, level 1")   # a reward is open: the server level

    def test_a_server_level_outside_the_groups_rows(self):
        code, lines, _ = self.run_main("--days", "1", panel=a_panel(entries=((G1, 9, ()),)))
        self.assertEqual((code, lines[1]), (0, "  2024-10-05: server level 9 is outside the group's rows (1..3)"))

    def test_no_dream_hunt_schedule_open_at_the_date(self):
        code, lines, _ = self.run_main("--days", "1", user=a_hunter(((901, DAY0, NOW),)))  # it closes at the run's time
        self.assertEqual((code, lines), (0, [REPLY_HEAD, "  2024-10-05: Boss One, level 2", NO_HUNT]))

    def test_a_login_with_no_dream_hunt_schedule(self):
        code, lines, _ = self.run_main("--days", "1", user=a_hunter(()))
        self.assertEqual(code, 0)
        self.assertTrue(lines[2].startswith("Dream Hunt: the login has no Dream Hunt schedule"), lines[2])

    def test_the_week_is_judged_at_the_dates_first_second(self):
        _, lines, _ = self.run_main("--date", "2024-10-10", "--days", "1")
        self.assertEqual(lines[-1], HUNT_LINE)                         # 6 days after the open time: still week 1
        code, lines, _ = self.run_main("--date", "2024-10-11", "--days", "1")
        self.assertEqual(code, 0)
        self.assertEqual(lines[-2:], ["Dream Hunt week 2 of 3: group 62", "unnamed: 1"])   # a week the cache lacks
        code, lines, _ = self.run_main("--days", "1", now=DAY0 + 7 * DAY - 1)   # no --date: the time of the run
        self.assertEqual((lines[1], lines[-1]), ("  2024-10-10: Boss Three, level 1; ASSUMED: cycle", HUNT_LINE))

    def test_no_cache(self):
        code, lines, _ = self.run_main("--days", "3", cache=False)
        self.assertEqual(code, 0)
        self.assertEqual(lines, [REPLY_HEAD, "  2024-10-05: boss id 7102", "  2024-10-06: boss id 7201",
                                 "  2024-10-07: boss id 7301", "Dream Hunt week 1 of 3: group 61", "unnamed: 4"])

    def test_a_cache_that_lacks_one_boss(self):
        code, lines, _ = self.run_main("--days", "3", skip=(8102,))
        self.assertEqual(code, 0)
        self.assertEqual(lines, [REPLY_HEAD, "  2024-10-05: Boss One, level 2", "  2024-10-06: boss id 7201",
                                 "  2024-10-07: Boss Three, level 1", HUNT_LINE, "unnamed: 1"])

    def test_a_cache_that_lacks_one_dream_hunt_boss(self):
        code, lines, _ = self.run_main("--days", "1", skip=(8203,))
        self.assertEqual(code, 0)
        self.assertEqual(lines[-2:], [HUNT_LINE.replace("Hunt C", "unnamed"), "unnamed: 1"])

    def test_a_cache_file_that_is_not_a_database(self):
        with open(self.web / "site.db", "w", encoding="utf-8", newline="\n") as f:
            f.write("not a database\n")
        code, lines, _ = self.run_main("--days", "1")
        self.assertEqual((code, lines), (0, [REPLY_HEAD, "  2024-10-05: boss id 7102",
                                             "Dream Hunt week 1 of 3: group 61", "unnamed: 2"]))

    def test_the_cache_is_only_read(self):
        boss_cache(self.web)
        before = (self.web / "site.db").read_bytes()
        self.run_main()
        self.assertEqual((self.web / "site.db").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.web.iterdir()), ["site.db"])

    def test_days_and_date_usage_errors_stop_before_anything_is_read(self):
        for argv, text in ((("--days", "0"), "--days must be 1 to 14"), (("--days", "15"), "--days must be 1 to 14"),
                           (("--date", "2026-13-01"), "not a calendar date"), (("--date", "tomorrow"), "YYYY-MM-DD")):
            code, lines, err = self.run_main(*argv)
            self.assertEqual((code, lines, self.loads, self.asked), (2, [], 0, []), argv)
            self.assertIn(text, err)

    def test_days_1_and_14_are_accepted(self):
        self.assertEqual(len(self.run_main("--days", "1")[1]), 3)
        code, lines, _ = self.run_main("--days", "14")
        self.assertEqual((code, len(lines)), (0, 16))

    def test_a_db_inside_the_repository_is_a_usage_error(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ), mock.patch.object(info, "load", self.fail), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            info.main(["bosses", "--acct", "one", "--db", str(Path(info.__file__).resolve().parent)], now=NOW)
        self.assertEqual((stop.exception.code, out.getvalue()), (2, ""))
        self.assertIn("--db must be outside the repository", err.getvalue())

    def test_neither_a_panel_reply_nor_an_open_dream_hunt_schedule(self):
        code, lines, _ = self.run_main(panel=None, user=a_hunter(((901, DAY0, NOW),)))
        self.assertEqual((code, lines), (1, [NO_REPLY, NO_HUNT]))

    def test_a_reply_whose_days_all_fail_and_no_week_is_exit_1(self):
        code, lines, _ = self.run_main("--date", "2024-10-01", "--days", "2", user=a_hunter(()))
        self.assertEqual((code, len(lines)), (1, 4))
        self.assertIn("is before the first calendar entry", lines[1])

    def test_no_login(self):
        code, lines, _ = self.run_main(logins=[])
        self.assertEqual((code, lines, self.asked), (1, ["one: 0 logins read"], []))

    def test_the_default_is_ten_lines_at_most(self):
        code, lines, _ = self.run_main(cache=False)
        self.assertEqual((code, len(lines)), (0, 10))   # the heading, 7 days, the Dream Hunt line, `unnamed`
        self.assertEqual(lines[-1], "unnamed: 8")

    def test_a_line_the_reader_prints_is_not_a_line_of_the_command(self):
        code, lines, _ = self.run_main("--days", "1", said="3 folders with no account evidence left out")
        self.assertEqual((code, lines), (0, [REPLY_HEAD, "  2024-10-05: Boss One, level 2", HUNT_LINE]))

    @unittest.skipUnless(hasattr(time, "tzset"), "the local time zone cannot be changed on this platform")
    def test_the_default_day_is_the_utc_day_of_the_run(self):
        got = {}
        try:
            for zone in ("UTC", "Pacific/Kiritimati", "America/Anchorage"):
                with mock.patch.dict(os.environ, {"TZ": zone}):
                    time.tzset()
                    got[zone] = self.run_main("--days", "1", now=DAY0 + 2 * DAY - 600)[1]   # 23:50 UTC of 2024-10-05
        finally:
            time.tzset()
        self.assertEqual(got["UTC"][1], "  2024-10-05: Boss One, level 2")
        self.assertEqual(got["Pacific/Kiritimati"], got["UTC"])
        self.assertEqual(got["America/Anchorage"], got["UTC"])


if __name__ == "__main__":
    unittest.main()
