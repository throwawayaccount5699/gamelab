"""OPT-67: `tools.today`, the counters found in decoded replies, the back-test of the client's rule and the list.

Synthetic but for the last class: the messages come from a descriptor made here (as `tests/test_info.py` builds its
pool), the evaluator of the pure tests is a Python function over a hand-made rule table, and the client objects are
hand-written Lua stand-ins in a bare runtime. Every name, uid and time is made up. The command tests replace
`info.load` and `read_sightings`, or run the real `info.load` on a made-up work folder with its readers replaced.
`RealData` alone reads the work folder, and skips without one."""
import ast
import contextlib
import io
import json
import os
import re
import tempfile
import time
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from gamelab import accounts as registry
from gamelab.names import CJK
from tools import info, today, today_rows
from tools.today_rows import (DAILY, INTERVAL, MONTHLY, PUSH_KIND, UNKNOWN, WEEKLY, Eval, Sighting, check_counts,
                              check_lines, check_passes, find_counters, single_names, stamp_ok)

U32, I64, STR, MSG, ENUM = 13, 3, 9, 11, 14
ONE, MANY = 1, 3
U1, U2 = 11111111, 22222222
DAY, WEEK = 86400, 604800
DAY0 = 20000 * DAY       # 2024-10-04 00:00 UTC, a Friday
MON0 = DAY0 + 3 * DAY    # 2024-10-07 00:00 UTC, a Monday
NOV1 = DAY0 + 28 * DAY   # 2024-11-01 00:00 UTC
HOUR = 3600
# the hand-made counters: name -> (kind, maximum, refill, period in seconds)
A, B, BANK, MONTH, TIMER, NO_ROW, LOOP = 1, 2, 3, 4, 5, 6, 7
RULES = {A: (DAILY, 3, 3, DAY), B: (WEEKLY, 5, 5, WEEK), BANK: (DAILY, 6, 2, DAY), TIMER: (INTERVAL, 1, 1, 600),
         LOOP: (DAILY, 1, 1, WEEK)}
LABELS = {A: "T_Alpha", B: "T_Beta", BANK: "T_Bank", MONTH: "T_Month", TIMER: "T_Timer",
          NO_ROW: "T_NoRow", LOOP: "T_Loop"}
CODE = "READ IN CODE (f.lua 1-2)"
ROLES = {"T_Alpha": ("attempt", "Mode A", "plays", CODE), "T_Beta": ("claim", "Mode B", "gifts", CODE),
         "T_Bank": ("chore", "Mode C", "chores", CODE), "T_Loop": ("claim", "Mode D", "chest", CODE)}
ALWAYS = {name: ("always", None, CODE, None) for name in LABELS.values()}


def _pool():
    pool = descriptor_pool.DescriptorPool()

    def file(package, build, *deps):
        f = descriptor_pb2.FileDescriptorProto(name=f"t_today_{package}.proto", package=package, syntax="proto3",
                                               dependency=[f"t_today_{d}.proto" for d in deps])
        build(f)
        pool.Add(f)

    def msg(f, name, *fields, oneof=None):
        m = f.message_type.add(name=name)
        for i, (fname, typ, label, *ref) in enumerate(fields, 1):
            if label == "map":  # (name, value type, "map", key type[, value message])
                entry = m.nested_type.add(name=fname.capitalize() + "Entry")
                entry.options.map_entry = True
                entry.field.add(name="key", number=1, type=ref[0], label=ONE)
                entry.field.add(name="value", number=2, type=typ, label=ONE,
                                **({"type_name": ref[1]} if ref[1:] else {}))
                m.field.add(name=fname, number=i, type=MSG, label=MANY,
                            type_name=f".{f.package}.{name}.{entry.name}")
            else:
                m.field.add(name=fname, number=i, type=typ, label=label, **({"type_name": ref[0]} if ref else {}))
        if oneof:
            m.oneof_decl.add(name=oneof[0])
            for field in m.field:
                if field.name in oneof[1:]:
                    field.oneof_index = 0

    def shared(f):
        enum = f.enum_type.add(name="Name")
        for number, name in [(0, "T_None"), *LABELS.items()]:
            enum.value.add(name=name, number=number)
        msg(f, "CD", ("name", ENUM, ONE, ".msg.Name"), ("leftTimes", U32, ONE), ("lastRefreshTs", I64, ONE))

    def parts(f):
        msg(f, "Fake", ("name", ENUM, ONE, ".msg.Name"), ("leftTimes", U32, ONE), ("lastRefreshTs", I64, ONE))
        msg(f, "Box", ("cd", MSG, ONE, ".msg.CD"))
        msg(f, "Deep", ("box", MSG, ONE, ".tt.Box"))
        msg(f, "Open", ("cd", MSG, ONE, ".msg.CD"), ("cds", MSG, MANY, ".msg.CD"), ("deep", MSG, ONE, ".tt.Deep"),
            ("byId", MSG, "map", U32, ".msg.CD"), ("boxes", MSG, "map", STR, ".tt.Box"),
            ("fake", MSG, ONE, ".tt.Fake"), ("note", STR, ONE), ("nums", U32, "map", STR))
        msg(f, "Panel", ("open", MSG, ONE, ".tt.Open"), ("close", MSG, ONE, ".tt.Open"),
            oneof=("body", "open", "close"))
        msg(f, "Vault", ("id", U32, ONE), ("completeTs", I64, ONE))
        msg(f, "Base", ("currentSeason", U32, ONE))
        msg(f, "Sched", ("id", U32, ONE), ("openTs", I64, ONE), ("closeTs", I64, ONE),
            ("modifiedActiveTs", I64, ONE), ("modifiedDebriefTs", I64, ONE))
        msg(f, "User", ("uid", I64, ONE), ("base", MSG, ONE, ".tt.Base"), ("vaultEntries", MSG, MANY, ".tt.Vault"),
            ("schedules", MSG, MANY, ".tt.Sched"))

    file("msg", shared)
    file("tt", parts, "msg")
    file("cs", lambda f: msg(f, "Dn", ("svrMs", I64, ONE), ("panel", MSG, ONE, ".tt.Panel"),
                             ("other", MSG, ONE, ".tt.Panel"), oneof=("reply", "panel", "other")), "tt")
    file("push", lambda f: msg(f, "Push", ("open", MSG, ONE, ".tt.Open")), "tt")
    return pool


POOL = _pool()
Dn, Push, Open, User, CD = (message_factory.GetMessageClass(POOL.FindMessageTypeByName(n))
                            for n in ("cs.Dn", "push.Push", "tt.Open", "tt.User", "msg.CD"))


def cd(name=A, left=1, stamp=DAY0):
    return CD(name=name, leftTimes=left, lastRefreshTs=stamp)


def reply(ms, *cds, module="panel", body="open"):
    m = Dn(svrMs=ms)
    inner = getattr(getattr(m, module), body)
    inner.SetInParent()
    inner.cds.extend(cds)
    return m


def push(*cds):
    return Push(open=Open(cds=cds))


def a_user(uid=U1, season=0, vault=(), schedules=()):
    u = User(uid=uid)
    u.base.currentSeason = season
    for i, ts in vault:
        u.vaultEntries.add(id=i, completeTs=ts)
    for i, (opens, closes) in enumerate(schedules, 1):
        u.schedules.add(id=i, openTs=opens, closeTs=closes)
    return u


def rule(name, left, stamp, at):
    """The counter rule by hand, for the pure tests: one refill per whole period since the stamp, up to the maximum."""
    if name == MONTH:
        return Eval(MONTHLY, None, None, None, None, "monthly")
    if name not in RULES:
        return Eval(UNKNOWN, None, None, None, None, "no rule row")
    kind, top, add, period = RULES[name]
    n = (at - stamp) // period
    return Eval(kind, min(top, left + n * add), top, add, stamp + (n + 1) * period, "")


def seen(at, left, stamp=DAY0, name=A, order=None, kind="panel.open"):
    """A sighting at `at` seconds."""
    seen.order += 1
    return Sighting(at * 1000, seen.order if order is None else order, kind, ("cd",), name, left, stamp, "f")


seen.order = 0


def lines_of(counts):
    return check_lines("one", counts, 1, 0, LABELS)


class FindCounters(unittest.TestCase):
    def found(self, m):
        return [(path, c.name, c.leftTimes) for path, c in find_counters(m)]

    def test_in_the_reply_body(self):
        m = Dn(svrMs=1)
        m.panel.open.cd.CopyFrom(cd(A, 2))
        self.assertEqual(self.found(m), [(("panel", "open", "cd"), A, 2)])

    def test_two_levels_down(self):
        m = Open()
        m.deep.box.cd.CopyFrom(cd(B, 4))
        self.assertEqual(self.found(m), [(("deep", "box", "cd"), B, 4)])

    def test_in_a_repeated_field_with_two_elements(self):
        self.assertEqual(self.found(Open(cds=[cd(A, 1), cd(B, 2)])), [(("cds", 0), A, 1), (("cds", 1), B, 2)])

    def test_as_a_map_value(self):
        m = Open()
        m.byId[9].CopyFrom(cd(B, 2))
        m.byId[7].CopyFrom(cd(A, 1))
        self.assertEqual(self.found(m), [(("byId", 7), A, 1), (("byId", 9), B, 2)])

    def test_in_a_message_that_is_itself_a_map_value(self):
        m = Open()
        m.boxes["x"].cd.CopyFrom(cd(A, 3))
        self.assertEqual(self.found(m), [(("boxes", "x", "cd"), A, 3)])

    def test_none(self):
        m = Open(note="x")
        m.nums["k"] = 5
        self.assertEqual(self.found(m), [])

    def test_another_type_with_the_same_three_field_names_is_not_one(self):
        m = Open()
        m.fake.name, m.fake.leftTimes, m.fake.lastRefreshTs = A, 1, DAY0
        self.assertEqual(self.found(m), [])
        self.assertEqual([p for p, _ in find_counters(m, "tt.Fake")], [("fake",)])

    def test_an_unset_singular_field_gives_nothing(self):
        m = Dn(svrMs=1)
        m.panel.open.deep.box.SetInParent()
        self.assertEqual(self.found(m), [])

    def test_a_set_counter_with_all_fields_zero_is_yielded(self):
        m = Open()
        m.cd.SetInParent()
        self.assertEqual(self.found(m), [(("cd",), 0, 0)])


class ReadSightings(unittest.TestCase):
    def read(self, folders):
        """`folders` {folder name: {stream name: [messages] or an exception raised after its messages}}."""
        with tempfile.TemporaryDirectory() as tmp:
            streams = {}
            for folder, files in folders.items():
                (Path(tmp) / folder).mkdir()
                for name, content in files.items():
                    path = Path(tmp) / folder / f"{name}_dn.bin"
                    path.write_bytes(b"")
                    streams[path] = content

            def messages(stream, pool, key, type_name):
                self.assertEqual((pool, key, type_name), (POOL, b"k", "cs.Dn"))
                for m in streams[stream]:
                    if isinstance(m, Exception):
                        raise m
                    yield m

            return today.read_sightings([Path(tmp) / f for f in folders], POOL, b"k", messages=messages)

    def test_a_push_after_a_reply_takes_the_replys_time(self):
        got = self.read({"f": {"a": [reply(1000), reply(2000, cd(A, 2)), push(cd(B, 4)), reply(3000)]}})
        self.assertEqual([(s.ms, s.kind, s.name, s.left, s.stamp, s.folder, s.path) for s in got.sightings],
                         [(2000, "panel.open", A, 2, DAY0, "f", ("panel", "open", "cds", 0)),
                          (2000, PUSH_KIND, B, 4, DAY0, "f", ("open", "cds", 0))])
        self.assertEqual(got[1:], (0, 0, 0))

    def test_a_push_first_in_its_stream_is_dropped_and_counted(self):
        # the second stream too: the time of the first stream's reply is not carried over
        got = self.read({"f": {"a": [push(cd()), reply(1000, cd(B))], "b": [push(cd()), push(cd())]}})
        self.assertEqual([s.name for s in got.sightings], [B])
        self.assertEqual(got.early, 3)

    def test_a_reply_with_no_server_time_is_dropped_and_counted(self):
        got = self.read({"f": {"a": [reply(1000, cd(A)), reply(0, cd(B)), push(cd(BANK))]}})
        self.assertEqual([(s.name, s.ms) for s in got.sightings], [(A, 1000), (BANK, 1000)])
        self.assertEqual((got.untimed, got.early), (1, 0))

    def test_two_streams_in_one_folder(self):
        got = self.read({"f": {"b": [reply(2000, cd(B), module="other", body="close")], "a": [reply(1000, cd(A))]}})
        self.assertEqual([(s.name, s.kind) for s in got.sightings], [(A, "panel.open"), (B, "other.close")])

    def test_a_stream_whose_reader_raises_is_skipped_and_the_next_is_read(self):
        got = self.read({"f": {"a": [push(), reply(0), reply(1000, cd(A)), RuntimeError("x")],
                               "b": [reply(2000, cd(B))]}})
        self.assertEqual([s.name for s in got.sightings], [B])
        self.assertEqual((got.unread, got.untimed, got.early), (1, 0, 0))

    def test_an_empty_folder_gives_nothing(self):
        self.assertEqual(self.read({"f": {}}), ([], 0, 0, 0))

    def test_order_is_one_number_per_message_and_grows_across_streams_and_folders(self):
        got = self.read({"f": {"a": [reply(9000, cd(A), cd(B))], "b": [reply(5000, cd(A))]},
                         "g": {"a": [reply(1000, cd(A)), push(cd(A))]}})
        orders = [s.order for s in got.sightings]
        self.assertEqual(orders[0], orders[1])
        self.assertEqual(orders[1:], sorted(set(orders)))
        self.assertEqual(len(set(orders)), 4)


class SingleNames(unittest.TestCase):
    def test_a_name_twice_in_one_message_is_per_entity(self):
        rows = [seen(1, 1, order=1), seen(2, 1, order=2), seen(2, 1, order=2), seen(3, 1, order=3),
                seen(2, 1, name=B, order=2), seen(3, 1, name=B, order=3)]
        self.assertEqual(single_names(rows), {B})
        self.assertEqual(single_names([]), set())


class StampOk(unittest.TestCase):
    def test_daily(self):
        self.assertIs(stamp_ok(DAILY, DAY0), True)
        self.assertIs(stamp_ok(DAILY, DAY0 + 1), False)

    def test_weekly(self):
        self.assertIs(stamp_ok(WEEKLY, MON0), True)
        self.assertIs(stamp_ok(WEEKLY, MON0 - DAY), False)
        self.assertIs(stamp_ok(WEEKLY, MON0 + 1), False)

    def test_monthly(self):
        self.assertIs(stamp_ok(MONTHLY, NOV1), True)
        self.assertIs(stamp_ok(MONTHLY, NOV1 + DAY), False)
        self.assertIs(stamp_ok(MONTHLY, 1735689599), False)  # 2024-12-31 23:59:59
        self.assertIs(stamp_ok(MONTHLY, 1735689600), True)
        self.assertIs(stamp_ok(MONTHLY, DAY * 10**12), False)  # past the calendar

    def test_zero_is_unstamped_and_a_negative_stamp_is_not_ok(self):
        for kind in (DAILY, WEEKLY, MONTHLY):
            self.assertIsNone(stamp_ok(kind, 0), kind)
            self.assertIs(stamp_ok(kind, -DAY), False, kind)
            self.assertIs(stamp_ok(kind, 345600 - WEEK), False, kind)

    def test_a_kind_without_periods_is_refused(self):
        with self.assertRaises(ValueError):
            stamp_ok(INTERVAL, DAY0)


class Stamps(unittest.TestCase):
    def test_distinct_states_of_the_period_kinds(self):
        c = check_counts([seen(DAY0, 1), seen(DAY0 + 9, 1), seen(MON0, 1, MON0, B), seen(NOV1, 1, NOV1, MONTH),
                          seen(NOV1, 1, DAY0 + 5, TIMER), seen(NOV1, 1, DAY0 + 5, NO_ROW), seen(NOV1, 3, 0)], rule)
        self.assertEqual((c.stamps_ok, c.stamps, c.unstamped), (3, 3, 1))
        self.assertEqual(lines_of(c)[1], "stamp is a period start: 3 of 3; unstamped 1")

    def test_a_stamp_inside_a_period_is_short(self):
        c = check_counts([seen(DAY0 + HOUR, 1, DAY0 + 5)], rule)
        self.assertFalse(check_passes(c))
        self.assertEqual(lines_of(c)[1], "stamp is a period start: 0 of 1")
        self.assertEqual(lines_of(c)[4:],
                         ["  T_Alpha: left 1, stamp 2024-10-04 00:00:05 UTC: not the start of a daily period"])


class Pairs(unittest.TestCase):
    def pairs(self, *rows):
        c = check_counts(list(rows), rule)
        return c.equal, c.lower, c.above

    def test_the_same_state_twice_is_equal(self):
        self.assertEqual(self.pairs(seen(DAY0 + 1, 2), seen(DAY0 + 9, 2)), (1, 0, 0))

    def test_a_new_stamp_with_the_same_count_shown_is_equal(self):
        self.assertEqual(self.pairs(seen(DAY0 + 1, 1), seen(DAY0 + DAY + 9, 3, DAY0 + DAY)), (1, 0, 0))
        # a counter that banks: 1 + 2 at the reset, stored unchanged with either stamp
        self.assertEqual(self.pairs(seen(DAY0 + 1, 1, name=BANK), seen(DAY0 + DAY + 9, 3, DAY0 + DAY, BANK)),
                         (1, 0, 0))

    def test_one_use_is_lower(self):
        self.assertEqual(self.pairs(seen(DAY0 + 1, 3), seen(DAY0 + 9, 2)), (0, 1, 0))
        self.assertEqual(self.pairs(seen(DAY0 + 1, 0), seen(DAY0 + DAY + 9, 2, DAY0 + DAY)), (0, 1, 0))

    def test_a_rise_is_above_and_named(self):
        c = check_counts([seen(DAY0 + 1, 1), seen(DAY0 + 9, 2)], rule)
        self.assertEqual((c.equal, c.lower, c.above), (0, 0, 1))
        self.assertFalse(check_passes(c))
        self.assertEqual(lines_of(c)[3:],
                         ["later count not above the prediction: 0 of 1 (equal 0, lower 0)",
                          "  T_Alpha: left 1, stamp 2024-10-04 00:00:00 UTC (panel.open, 2024-10-04 00:00:01 UTC) "
                          "predicts 1; left 2, stamp 2024-10-04 00:00:00 UTC (panel.open, 2024-10-04 00:00:09 UTC) "
                          "shows 2"])

    def test_at_most_three_lines_name_a_short_count(self):
        c = check_counts([seen(DAY0 + i, i, name=BANK) for i in range(1, 6)], rule)
        self.assertEqual((c.above, len(lines_of(c))), (4, 4 + 3))

    def test_a_pair_across_two_reply_kinds_counts(self):
        self.assertEqual(self.pairs(seen(DAY0 + 1, 2), seen(DAY0 + 9, 2, kind="other.close")), (1, 0, 0))

    def test_pushes_per_entity_monthly_and_no_row_names_are_not_paired_and_are_counted(self):
        rows = [seen(DAY0 + 1, 3), seen(DAY0 + 5, 1, kind=PUSH_KIND), seen(DAY0 + 9, 2),   # A: one pair, 3 -> 2
                seen(DAY0 + 1, 1, name=BANK, order=9001), seen(DAY0 + 1, 2, name=BANK, order=9001),
                seen(DAY0 + 9, 6, name=BANK),
                seen(NOV1, 1, NOV1, MONTH), seen(NOV1 + 1, 9, NOV1, MONTH),
                seen(DAY0 + 1, 1, name=NO_ROW), seen(DAY0 + 9, 5, name=NO_ROW)]
        c = check_counts(rows, rule)
        self.assertEqual((c.equal, c.lower, c.above), (0, 1, 0))
        self.assertTrue(check_passes(c))
        self.assertEqual(check_lines("one", c, 2, 3, LABELS)[0],
                         "one: 10 counter states in 9 messages of 2 folders (3 left out); 4 names: single 3, "
                         "per-entity 1; not evaluated: monthly 1, no rule row 1")

    def test_one_sighting_gives_no_pair(self):
        self.assertEqual(self.pairs(seen(DAY0 + 1, 2)), (0, 0, 0))

    def test_both_states_are_evaluated_at_the_second_of_the_later_reply(self):
        self.assertEqual(self.pairs(seen(DAY0 + 1, 1), seen(DAY0 + 2 * DAY + 1, 1)), (1, 0, 0))

    def test_the_same_time_is_ordered_by_read_order(self):
        self.assertEqual(self.pairs(seen(DAY0 + 1, 2, order=8), seen(DAY0 + 1, 3, order=7)), (0, 1, 0))
        self.assertEqual(self.pairs(seen(DAY0 + 1, 2, order=7), seen(DAY0 + 1, 3, order=8)), (0, 0, 1))

    def test_a_client_error_fails_the_check_and_is_counted(self):
        def broken(name, left, stamp, at):
            if at == DAY0 + 9:
                return Eval(DAILY, None, None, None, None, "client error")
            return rule(name, left, stamp, at)
        c = check_counts([seen(DAY0 + 1, 2), seen(DAY0 + 9, 2)], broken)
        self.assertEqual((c.equal, c.lower, c.above, c.errors), (0, 0, 0, {A}))
        self.assertFalse(check_passes(c))
        self.assertTrue(lines_of(c)[0].endswith("no rule row 0, client error 1"))


class Maximum(unittest.TestCase):
    def test_left_equal_to_the_maximum_is_within(self):
        c = check_counts([seen(DAY0 + 1, 3), seen(DAY0 + 2, 3)], rule)
        self.assertEqual((c.within, c.maxima), (1, 1))
        self.assertTrue(check_passes(c))

    def test_one_more_is_not(self):
        c = check_counts([seen(DAY0 + 1, 4)], rule)
        self.assertFalse(check_passes(c))
        self.assertEqual(lines_of(c)[2:], ["stored count within the client's maximum: 0 of 1",
                                           "later count not above the prediction: 0 of 0 (equal 0, lower 0)",
                                           "  T_Alpha: left 4, stamp 2024-10-04 00:00:00 UTC: above the maximum 3"])


STAND_INS = """
CALLS, BONUS, FED = {}, 0, nil
enum = {CdType = {Time = 1, Interval = 2, PeriodicInterval = 3}, CdPeriodType = {Daily = 1, Weekly = 2, Monthly = 3},
        SeasonType = {Mn = 1}}
local effects = {}
ed = {EffectManager = {GetAllEffect = function() return effects end}, VaultModel = {}, CdManager = {}}
function ed.VaultModel.New(proxy)
  return {UpdateLoginData = function(_, entries)
    FED = {season = ed.getClientSeasonType(), n = #entries, first = entries[1]}
    if entries[1] and entries[1].id == 666 then error('bad entry') end
    for _, e in ipairs(entries) do effects[e.id] = {{1}} BONUS = BONUS + 1 end
  end}
end
local m = {cdDatas = {
  [1] = {Type = 1, TimePeriodType = 1, Max = 3, Period = 86400},
  [2] = {Type = 1, TimePeriodType = 2, Max = 5, Period = 604800},
  [3] = {Type = 1, TimePeriodType = 1, Max = 6, Period = 86400, Broken = true},
  [4] = {Type = 1, TimePeriodType = 3, Max = 1},
  [5] = {Type = 2, Max = 1, Period = 600}}}
local function log(method) CALLS[#CALLS + 1] = method .. ' ' .. ed.getServerTime() end
local function periods(cd) return (ed.getServerTime() - cd.lastRefreshTs) // m.cdDatas[cd.name].Period end
function m:GetCDMaxTimes(cd) log('max') return m.cdDatas[cd.name].Max + BONUS + 0.0 end
function m:GetPeriodAdd(row) log('add') return row.Max + BONUS + 0.0 end
function m:GetCDLeftTimes(cd)
  log('left')
  local row = m.cdDatas[cd.name]
  if row.Broken then error('boom') end
  return math.min(row.Max + BONUS, cd.leftTimes + periods(cd) * row.Max) + 0.0
end
function m:GetNextTime(cd)
  log('next')
  local n = periods(cd)
  return cd.lastRefreshTs + (n + 1) * m.cdDatas[cd.name].Period + 0.0, n, cd.lastRefreshTs
end
function ed.CdManager.GetInstance() return m end
"""


def a_client():
    from lupa import lua54
    lua = lua54.LuaRuntime()
    lua.execute(STAND_INS)
    return lua


class ClientEvaluator(unittest.TestCase):
    def test_the_time_is_set_before_each_call(self):
        lua = a_client()
        evaluate = today.client_evaluator(lua, a_user(), POOL)
        self.assertEqual(evaluate(A, 1, DAY0, DAY0 + 5), Eval(DAILY, 1, 3, 3, DAY0 + DAY, ""))
        self.assertEqual(evaluate(A, 1, DAY0, DAY0 + DAY), Eval(DAILY, 3, 3, 3, DAY0 + 2 * DAY, ""))
        self.assertEqual(list(lua.globals().CALLS.values()),
                         [f"{m} {t}" for t in (DAY0 + 5, DAY0 + DAY) for m in ("left", "max", "add", "next")])

    def test_the_kinds(self):
        evaluate = today.client_evaluator(a_client(), a_user(), POOL)
        self.assertEqual(evaluate(B, 5, MON0, MON0).kind, WEEKLY)
        self.assertEqual(evaluate(TIMER, 0, DAY0, DAY0 + 599), Eval(INTERVAL, 0, 1, 1, DAY0 + 600, ""))

    def test_no_vault_entries_works_and_the_season_defaults_to_the_main_one(self):
        lua = a_client()
        today.client_evaluator(lua, a_user(), POOL)
        self.assertEqual((lua.globals().FED.n, lua.globals().FED.season), (0, 1))
        lua = a_client()  # no `base` at all
        today.client_evaluator(lua, User(uid=U1), POOL)
        self.assertEqual(lua.globals().FED.season, 1)

    def test_the_vault_entries_and_the_season_of_the_login_are_fed_once(self):
        lua = a_client()
        evaluate = today.client_evaluator(lua, a_user(season=102, vault=[(11, 7), (12, 8)]), POOL)
        fed = lua.globals().FED
        self.assertEqual((fed.season, fed.n, fed.first.id, fed.first.completeTs), (102, 2, 11, 7))
        self.assertEqual(evaluate(A, 5, DAY0, DAY0).top, 5)
        self.assertEqual(evaluate(A, 5, DAY0, DAY0).top, 5)

    def test_a_runtime_with_effects_already_set_is_refused(self):
        lua = a_client()
        user = a_user(vault=[(11, 7)])
        today.client_evaluator(lua, user, POOL)
        with self.assertRaisesRegex(ValueError, "already holds effects"):
            today.client_evaluator(lua, user, POOL)

    def test_vault_entries_the_client_refuses(self):
        with self.assertRaisesRegex(ValueError, "bad entry"):
            today.client_evaluator(a_client(), a_user(vault=[(666, 1)]), POOL)

    def test_a_lua_error_in_a_method_is_a_client_error(self):
        evaluate = today.client_evaluator(a_client(), a_user(), POOL)
        self.assertEqual(evaluate(BANK, 1, DAY0, DAY0), Eval(DAILY, None, None, None, None, "client error"))
        lua = a_client()
        evaluate = today.client_evaluator(lua, a_user(), POOL)
        lua.execute("ed.CdManager.GetInstance = function() error('gone') end")
        self.assertEqual(evaluate(A, 1, DAY0, DAY0).why, "client error")

    def test_a_name_without_a_rule_row(self):
        evaluate = today.client_evaluator(a_client(), a_user(), POOL)
        self.assertEqual(evaluate(NO_ROW, 1, DAY0, DAY0), Eval(UNKNOWN, None, None, None, None, "no rule row"))

    def test_a_monthly_row_does_not_call_the_manager(self):
        lua = a_client()
        evaluate = today.client_evaluator(lua, a_user(), POOL)
        self.assertEqual(evaluate(MONTH, 1, NOV1, NOV1), Eval(MONTHLY, None, None, None, None, "monthly"))
        self.assertEqual(len(lua.globals().CALLS), 0)

    def test_lua_floats_come_back_as_ints(self):
        got = today.client_evaluator(a_client(), a_user(), POOL)(A, 1, DAY0, DAY0)
        self.assertEqual([type(x) for x in got[1:5]], [int] * 4)


class Command(unittest.TestCase):
    """`today.main` with `info.load` and `read_sightings` replaced and the stand-in client."""

    def run_main(self, *argv, sightings=(), logins=None, client=None, mine=lambda dirs: dirs):
        logins = [((DAY0 + 1) * 1000, a_user(U1))] if logins is None else logins
        out, err = io.StringIO(), io.StringIO()
        self.read, self.asked = [], []

        def load(args):
            return info.Loaded("one", logins, client or a_client(), POOL, [Path(d) for d in args.folders], b"k")

        def read(folders, pool, key):
            self.read.append(list(folders))
            return today.Read(list(sightings), 0, 0, 0)

        def account_dirs(dirs, pool, key, uid):
            self.asked.append((list(dirs), uid))
            print("a line about folders left out")
            return mine(dirs)

        with mock.patch.object(info, "load", load), mock.patch.object(today, "read_sightings", read), \
                mock.patch.object(today, "default_folders", lambda: []), \
                mock.patch.object(today.modes, "account_dirs", account_dirs), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = today.main([str(a) for a in argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue().splitlines(), err.getvalue()

    def check(self, *sightings, **kw):
        return self.run_main("check", "--acct", "one", sightings=sightings, **kw)

    def test_full_counts_exit_0_with_four_lines(self):
        code, lines, _ = self.check(seen(DAY0 + 1, 3), seen(DAY0 + 9, 2), seen(DAY0 + DAY, 3, DAY0 + DAY))
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["one: 3 counter states in 3 messages of 0 folders (0 left out); 1 names: single 1, "
                                 "per-entity 0; not evaluated: monthly 0, no rule row 0",
                                 "stamp is a period start: 3 of 3",
                                 "stored count within the client's maximum: 3 of 3",
                                 "later count not above the prediction: 2 of 2 (equal 1, lower 1)"])

    def test_a_rise_exits_25_and_names_the_counter(self):
        code, lines, _ = self.check(seen(DAY0 + 1, 1), seen(DAY0 + 9, 2))
        self.assertEqual((code, len(lines)), (25, 5))
        self.assertTrue(lines[4].startswith("  T_Alpha: left 1, "), lines[4])

    def test_a_count_above_the_maximum_exits_25(self):
        self.assertEqual(self.check(seen(DAY0 + 1, 3))[0], 0)
        code, lines, _ = self.check(seen(DAY0 + 1, 4))
        self.assertEqual((code, lines[2]), (25, "stored count within the client's maximum: 0 of 1"))

    def test_a_client_error_exits_25(self):
        code, lines, _ = self.check(seen(DAY0 + 1, 1, name=BANK))
        self.assertEqual(code, 25)
        self.assertIn("client error 1", lines[0])

    def test_the_folders_beside_the_captures_are_read_and_cut_to_the_newest_logins_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            a, s, r = base / "captures/streams/a", base / "modes/state/s", base / "records/sessions/r"
            for d in (a, s, r):
                d.mkdir(parents=True)
            code, lines, _ = self.run_main("check", a, sightings=[seen(DAY0 + 1, 1)],
                                           logins=[(1, a_user(U2)), (2, a_user(U1))], mine=lambda dirs: dirs[:1])
        self.assertEqual(code, 0)
        self.assertEqual(self.asked, [([a, r, s], U1)])
        self.assertEqual(self.read, [[a]])
        self.assertIn("of 1 folders (2 left out)", lines[0])
        self.assertEqual([x for x in lines if "a line about" in x], [])

    def test_no_login_of_the_account(self):
        code, lines, _ = self.check(logins=[])
        self.assertEqual((code, lines, self.read), (1, ["one: 0 logins read"], []))

    def test_no_counter_state(self):
        code, lines, _ = self.check()
        self.assertEqual((code, lines), (1, ["one: no counter state in 0 folders (0 left out)"]))

    def test_a_runtime_that_already_holds_effects(self):
        client = a_client()
        client.execute("ed.EffectManager:GetAllEffect()[1] = {}")
        code, lines, err = self.check(seen(DAY0 + 1, 1), client=client)
        self.assertEqual((code, lines), (1, []))
        self.assertIn("already holds effects", err)

    def test_acct_twice_is_a_usage_error(self):
        code, lines, err = self.run_main("check", "--acct", "one", "--acct", "two")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("--acct given twice", err)

    def test_a_folder_that_is_not_a_directory_is_a_usage_error(self):
        code, lines, err = self.run_main("check", "--acct", "one", "/nonexistent/x")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("is not a directory", err)

    def test_no_command_is_a_usage_error(self):
        self.assertEqual(self.run_main()[0], 2)


class CommandAccounts(unittest.TestCase):
    """`today.main` with the real `info.load` on a made-up work folder: the readers it calls are replaced."""

    def run_main(self, *argv, uids=(U1, U2)):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / "keys").mkdir()
            (work / "captures/streams/a").mkdir(parents=True)
            for name, uid in (("one", U1), ("two", U2)):
                (work / "keys" / f"{name}.uid").write_text(f"{uid}\n", encoding="utf-8", newline="\n")
            rows = [(k * 1000, k, "a", types.SimpleNamespace(uid=u)) for k, u in enumerate(uids, 1)]
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work)}), \
                    mock.patch.object(info.capture_coverage, "main_work", lambda: work), \
                    mock.patch.object(info.mode_smoke, "use_hotupdate_pack", lambda: None), \
                    mock.patch.object(info.lineup, "scan_captures", lambda *a: (rows, [], Counter())), \
                    mock.patch("gamelab.sim.host.available", lambda: True), \
                    mock.patch("gamelab.sim.host.pool", lambda: POOL), \
                    mock.patch("gamelab.sim.host.new_runtime", a_client), \
                    mock.patch("gamelab.sim.host.load", lambda lua: None), \
                    mock.patch("gamelab.server.codec.request_key", lambda: b"k"), \
                    mock.patch.object(today, "read_sightings", side_effect=AssertionError("read")), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = today.main(list(argv))
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_two_accounts_and_no_acct(self):
        code, lines, err = self.run_main("check")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("2 accounts found (one, two): choose one with --acct NAME", err)
        self.assertNotIn(str(U1), err)

    def test_an_unknown_account(self):
        code, lines, err = self.run_main("check", "--acct", "three")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("unknown account 'three'", err)

    def test_no_login_of_the_account(self):
        code, lines, _ = self.run_main("check", "--acct", "two", uids=(U1,))
        self.assertEqual((code, lines), (1, ["two: 0 logins read"]))


# --- the list ---------------------------------------------------------------------------------------------------------

def board(*rows, now, roles=ROLES, evaluate=rule, schedules=(), open_by=ALWAYS):
    return today_rows.build_board(list(rows), evaluate, now, LABELS, roles, schedules=schedules, open_by=open_by)


def one_row(*rows, now):
    """(state, left, top, lost) of the one listed row."""
    [r] = board(*rows, now=now).rows
    return r.state, r.left, r.top, r.lost


class DailyRow(unittest.TestCase):
    """Refill equal to the maximum (3 a day)."""

    def test_seen_after_todays_reset(self):
        self.assertEqual(one_row(seen(DAY0 + HOUR, 2), now=DAY0 + 2 * HOUR), ("seen", 2, 3, 2))
        self.assertEqual(one_row(seen(DAY0 + HOUR, 0), now=DAY0 + 2 * HOUR), ("seen", 0, 3, 0))

    def test_seen_today_with_an_older_stamp_shows_the_refilled_count(self):
        self.assertEqual(one_row(seen(DAY0 + HOUR, 0, DAY0 - DAY), now=DAY0 + 2 * HOUR), ("seen", 3, 3, 3))

    def test_a_sighting_of_yesterday_and_of_two_days_ago(self):
        for days in (1, 2):
            self.assertEqual(one_row(seen(DAY0 + HOUR, 1), now=DAY0 + days * DAY + 1), ("refilled", 3, 3, 3), days)

    def test_a_sighting_exactly_at_the_reset_is_seen(self):
        self.assertEqual(one_row(seen(DAY0, 2), now=DAY0 + HOUR), ("seen", 2, 3, 2))

    def test_a_push_with_the_time_of_a_reply_before_the_reset_and_a_stamp_after_it_is_seen(self):
        s = seen(DAY0 - 5, 2, DAY0, kind=PUSH_KIND)
        self.assertEqual(one_row(s, now=DAY0 + HOUR), ("seen", 2, 3, 2))

    def test_now_exactly_at_the_next_refresh_is_refilled(self):
        self.assertEqual(one_row(seen(DAY0 + HOUR, 2), now=DAY0 + DAY - 1)[0], "seen")
        self.assertEqual(one_row(seen(DAY0 + HOUR, 2), now=DAY0 + DAY), ("refilled", 3, 3, 3))


class BankingRow(unittest.TestCase):
    """Refill 2 a day, maximum 6."""

    def line(self, *rows, now):
        [r] = board(*rows, now=now).rows
        return today_rows.row_line(r, now)

    def test_an_old_sighting_below_the_cap(self):
        s = seen(DAY0 + HOUR, 1, name=BANK)
        self.assertEqual(one_row(s, now=DAY0 + DAY + 1), ("at most", 3, 6, 0))
        self.assertEqual(self.line(s, now=DAY0 + DAY + 1),
                         "  Mode C: chores 3 of 6, at most (last state 10-04 01:00)")

    def test_an_old_sighting_that_reaches_the_cap(self):
        s = seen(DAY0 + HOUR, 1, name=BANK)
        self.assertEqual(one_row(s, now=DAY0 + 3 * DAY), ("at most", 6, 6, 2))
        self.assertTrue(self.line(s, now=DAY0 + 3 * DAY).endswith("; lost at the reset: up to 2"))

    def test_a_sighting_of_today(self):
        self.assertEqual(one_row(seen(DAY0 + HOUR, 5, name=BANK), now=DAY0 + 2 * HOUR), ("seen", 5, 6, 1))


class WeeklyRow(unittest.TestCase):
    def test_a_sighting_of_last_week_and_of_this_week(self):
        s = seen(MON0 + HOUR, 1, MON0, B)
        self.assertEqual(one_row(s, now=MON0 + WEEK), ("refilled", 5, 5, 5))
        self.assertEqual(one_row(s, now=MON0 + WEEK - 1), ("seen", 1, 5, 1))

    def test_a_daily_rule_with_a_7_day_loop_takes_its_refresh_from_the_evaluator(self):
        b = board(seen(DAY0 + HOUR, 1, name=LOOP), now=DAY0 + 3 * DAY)
        self.assertEqual((b.rows[0].state, b.rows[0].kind, b.rows[0].next_ts), ("seen", DAILY, DAY0 + WEEK))


class NewestSighting(unittest.TestCase):
    def test_across_reply_kinds_and_pushes(self):
        rows = [seen(DAY0 + 9, 1, kind=PUSH_KIND), seen(DAY0 + 1, 3), seen(DAY0 + 5, 2, kind="other.close")]
        self.assertEqual(one_row(*rows, now=DAY0 + HOUR)[1], 1)

    def test_the_same_time_by_read_order(self):
        rows = [seen(DAY0 + 1, 1, order=8), seen(DAY0 + 1, 2, order=7)]
        self.assertEqual(one_row(*rows, now=DAY0 + HOUR)[1], 1)
        self.assertEqual(one_row(*rows[::-1], now=DAY0 + HOUR)[1], 1)


class NotListed(unittest.TestCase):
    def reason(self, name=A, role=None, evaluate=rule):
        b = board(seen(NOV1, 1, NOV1, name), now=NOV1 + 1, roles={LABELS[name]: role} if role else {},
                  evaluate=evaluate)
        self.assertEqual(b.rows, [])
        return today_rows.not_listed(b)

    def test_paid_reset_and_other_roles(self):
        for role in ("paid", "reset", "other"):
            self.assertEqual(self.reason(role=(role, "M", "n", CODE)), {role: 1})

    def test_unread_no_entry_or_assumed(self):
        self.assertEqual(self.reason(), {"unread": 1})
        self.assertEqual(self.reason(role=("attempt", "M", "n", "ASSUMED: the name")), {"unread": 1})

    def test_cooldown_monthly_no_rule_row_whatever_the_role(self):
        role = ("attempt", "M", "n", CODE)
        self.assertEqual(self.reason(TIMER, role), {"cooldown": 1})
        self.assertEqual(self.reason(MONTH, role), {"monthly": 1})
        self.assertEqual(self.reason(NO_ROW, role), {"no rule row": 1})

    def test_a_client_error_is_counted(self):
        self.assertEqual(self.reason(role=ROLES["T_Alpha"], evaluate=lambda *a: Eval(DAILY, *[None] * 4,
                                                                                     "client error")),
                         {"client error": 1})

    def test_per_entity_holds_each_instance_of_the_newest_message(self):
        rows = [seen(DAY0 + 1, 3, order=9101), seen(DAY0 + 5, 1, order=9102), seen(DAY0 + 5, 2, order=9102)]
        b = board(*rows, now=DAY0 + 9)
        self.assertEqual((b.rows, b.others, today_rows.not_listed(b)), ([], [], {"per-entity": 1}))
        self.assertEqual([r.left for r in b.entities["T_Alpha"]], [1, 2])

    def test_rows_and_counted_names_are_the_names_seen(self):
        rows = [seen(NOV1, 1, NOV1, n) for n in (A, B, MONTH, TIMER, NO_ROW, LOOP)]
        rows += [seen(NOV1, 1, NOV1, BANK, order=9200)] * 2
        b = board(*rows, now=NOV1 + 1, roles={"T_Alpha": ROLES["T_Alpha"], "T_Beta": ("paid", "M", "n", CODE)})
        self.assertEqual(today_rows.not_listed(b),
                         {"paid": 1, "cooldown": 1, "monthly": 1, "per-entity": 1, "unread": 1, "no rule row": 1})
        self.assertEqual(len(b.rows) + sum(today_rows.not_listed(b).values()), len({s.name for s in rows}))
        self.assertEqual(today_rows.roles_read(b), (2, 3))  # A and B of A, B and LOOP

    def test_a_paid_role_is_counted_and_an_attempt_is_listed(self):
        for role, listed, counted in (("paid", 0, {"paid": 1}), ("attempt", 1, {})):
            b = board(seen(DAY0 + 1, 1), now=DAY0 + 9, roles={"T_Alpha": (role, "M", "n", CODE)})
            self.assertEqual((len(b.rows), today_rows.not_listed(b)), (listed, counted), role)


class RoleTable(unittest.TestCase):
    """The committed `ROLES` and `MODES`."""

    def test_every_entry_is_well_formed(self):
        for enum, (role, mode, noun, source) in today_rows.ROLES.items():
            self.assertIn(role, ("attempt", "claim", "chore", "paid", "reset", "other"), enum)
            self.assertTrue(mode.strip() and noun.strip(), enum)
            self.assertRegex(source, r"^(READ IN CODE \(hu_\w+\.lua [0-9]+-[0-9]+|ASSUMED)", enum)
            for start, end in re.findall(r"([0-9]+)-([0-9]+)(?=[,;)])", source):
                self.assertLess(int(start), int(end), enum)

    def test_a_name_that_says_it_is_bought_is_never_listed(self):
        bought = [k for k in today_rows.ROLES if re.search("Buy|Purchase|Pay|Paid", k)]
        self.assertGreater(len(bought), 5)
        for enum in bought:
            self.assertNotIn(today_rows.ROLES[enum][0], today_rows.LISTED, enum)

    def test_no_entry_twice(self):
        tree = ast.parse(Path(today_rows.__file__).read_text(encoding="utf-8"))
        [table] = [n.value for n in tree.body
                   if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ROLES"]
        keys = [k.value for k in table.keys]
        self.assertEqual(sorted(keys), sorted(set(keys)))
        self.assertEqual(len(keys), len(today_rows.ROLES))

    def test_every_open_entry_is_well_formed(self):
        self.assertLessEqual(set(today_rows.OPEN_BY), set(today_rows.ROLES))
        for enum, (kind, name, source, refusal) in today_rows.OPEN_BY.items():
            self.assertIn(kind, ("schedule", "always"), enum)
            if kind == "schedule":
                self.assertRegex(name, r"^[A-Za-z]+$", enum)
            else:
                self.assertEqual((name, refusal), (None, None), enum)
            for text in (source, refusal or source):
                self.assertRegex(text, r"^(READ IN CODE \(hu_\w+\.lua [0-9]+-[0-9]+|ASSUMED)", enum)
                for start, end in re.findall(r"([0-9]+)-([0-9]+)(?=[,;)])", text):
                    self.assertLess(int(start), int(end), enum)
                self.assertIsNone(CJK.search(text), enum)

    def test_no_cjk_character(self):
        for text in [t for e in today_rows.ROLES.values() for t in e] + list(today_rows.MODES.values()):
            self.assertIsNone(CJK.search(text), text)


def screen(b, now, login=DAY0, closing=None, ignored=0):
    return today_rows.list_lines("one", b, today_rows.Clock(now, "given", 0), login, now, ignored, closing, "D")


class Order(unittest.TestCase):
    def test_by_refresh_state_lost_label_and_number(self):
        def ev(name, left, stamp, at):  # name: (refill, refresh)
            add, nxt = {1: (3, 100), 2: (3, 50), 3: (3, 100), 4: (3, 100), 5: (3, 100), 6: (1, 100), 7: (3, 100)}[name]
            return Eval(DAILY, left, 3, add, at + 1 if name in (4, 6) and at == 10 else nxt, "")
        names = dict(LABELS)
        roles = {names[n]: ("attempt", mode, "x", CODE)
                 for n, mode in {1: "Z", 2: "Z", 3: "B", 4: "A", 5: "A", 6: "A", 7: "A"}.items()}
        rows = [seen(10, left, 0, n) for n, left in {1: 1, 2: 1, 3: 1, 4: 1, 5: 2, 6: 3, 7: 1}.items()]
        got = today_rows.build_board(rows, ev, 20, names, roles, open_by=ALWAYS).rows
        self.assertEqual([(r.sighting.name, r.state) for r in got],
                         [(2, "seen"), (5, "seen"), (7, "seen"), (3, "seen"), (1, "seen"), (6, "at most"),
                          (4, "refilled")])

    def test_at_most_thirty_rows(self):
        def rows(n):
            labels = {i: f"T_{i}" for i in range(1, n + 1)}
            roles = {v: ("attempt", f"M{k:02d}", "x", CODE) for k, v in labels.items()}
            return today_rows.build_board([seen(DAY0 + 1, 1, name=i) for i in labels],
                                          lambda _n, left, stamp, at: rule(A, left, stamp, at), DAY0 + 9, labels, roles,
                                          open_by={v: ("always", None, CODE, None) for v in labels.values()})
        lines = screen(rows(33), DAY0 + 9, closing=4)
        self.assertEqual((sum(x.startswith("  M") for x in lines), lines[32]),
                         (30, "  +3 more (the detail file has every row)"))
        self.assertLessEqual(len(lines) + 1, 40)
        self.assertEqual([x for x in screen(rows(30), DAY0 + 9) if "more" in x], [])


class OpenState(unittest.TestCase):
    """Whether the mode of a listed row is open, by the login's schedule entries (`Mode A` hangs on type `Ev`)."""
    NOW = DAY0 + 2 * HOUR
    BY = {**ALWAYS, "T_Alpha": ("schedule", "Ev", CODE, CODE)}
    NO_REFUSAL = {**ALWAYS, "T_Alpha": ("schedule", "Ev", CODE, None)}

    def entries(self, *entries):
        """`Schedule` per (type name, opens, closes[, (active, debrief) days or None[, modified start, debrief]])."""
        out = []
        for name, opens, closes, *rest in entries:
            days, start, debrief = (*rest, *((0, 0), 0, 0)[len(rest):])
            entry = types.SimpleNamespace(openTs=opens, closeTs=closes, modifiedActiveTs=start,
                                          modifiedDebriefTs=debrief)
            out.append(today_rows.schedule_at(name, entry, days, self.NOW))
        return out

    def board(self, *entries, open_by=BY, rows=None):
        return board(*(rows or [seen(DAY0 + HOUR, 1)]), now=self.NOW, schedules=self.entries(*entries),
                     open_by=open_by)

    def state(self, *entries, open_by=BY):
        """(open, type, close time, the `not listed` counts) of the counter A."""
        b = self.board(*entries, open_by=open_by)
        [r] = b.rows + b.others
        self.assertEqual(len(b.rows) + sum(today_rows.not_listed(b).values()), 1)
        return r.open, r.open_type, r.close_ts, today_rows.not_listed(b)

    def line(self, *entries, open_by=BY):
        [r] = self.board(*entries, open_by=open_by).rows
        return today_rows.row_line(r, self.NOW)

    def test_an_open_entry_lists_the_row(self):
        self.assertEqual(self.state(("Ev", DAY0, DAY0 + 9 * DAY)), ("open", "Ev", DAY0 + 9 * DAY, {}))

    def test_closing_in_47_and_in_49_hours(self):
        self.assertTrue(self.line(("Ev", DAY0, self.NOW + 47 * HOUR)).endswith("; mode closes 10-06 01:00"))
        self.assertNotIn("closes", self.line(("Ev", DAY0, self.NOW + 49 * HOUR)))

    def test_an_entry_that_closes_exactly_now_is_closed(self):
        self.assertEqual(self.state(("Ev", DAY0, self.NOW)), ("closed", "Ev", None, {"closed": 1}))

    def test_an_entry_that_opens_later_is_closed(self):
        self.assertEqual(self.state(("Ev", self.NOW + 1, self.NOW + 9)), ("closed", "Ev", None, {"closed": 1}))

    def test_an_entry_with_no_end_is_open(self):
        self.assertEqual(self.state(("Ev", DAY0, 0)), ("open", "Ev", 0, {}))
        self.assertNotIn("closes", self.line(("Ev", DAY0, 0)))

    def test_no_entry_of_the_type_is_closed_and_counted(self):
        self.assertEqual(self.state(("Other", DAY0, 0)), ("closed", "Ev", None, {"closed": 1}))
        self.assertIn("not listed: closed 1", screen(self.board(("Other", DAY0, 0)), self.NOW))

    def test_one_ended_and_one_open_entry_is_open(self):
        end = DAY0 + 9 * DAY
        for entries in ([("Ev", DAY0, self.NOW), ("Ev", DAY0, end)], [("Ev", DAY0, end), ("Ev", DAY0, self.NOW)]):
            self.assertEqual(self.state(*entries), ("open", "Ev", end, {}))

    def test_two_open_entries_close_with_the_later_one(self):
        self.assertEqual(self.state(("Ev", DAY0, self.NOW + 9), ("Ev", DAY0, self.NOW + 5))[2], self.NOW + 9)
        self.assertEqual(self.state(("Ev", DAY0, 0), ("Ev", DAY0, self.NOW + 5))[2], 0)

    def test_before_the_start_day_is_closed(self):
        end = DAY0 + 9 * DAY
        self.assertEqual(self.state(("Ev", DAY0, end, (1, 5))), ("closed", "Ev", None, {"closed": 1}))
        self.assertEqual(self.state(("Ev", DAY0 - DAY, end, (1, 5)))[0], "open")

    def test_between_the_start_and_the_debrief_is_open_until_the_debrief(self):
        self.assertEqual(self.state(("Ev", DAY0 - 3 * DAY, DAY0 + 9 * DAY, (2, 7))),
                         ("open", "Ev", DAY0 + 4 * DAY, {}))
        self.assertNotIn("closes", self.line(("Ev", DAY0 - 3 * DAY, DAY0 + 9 * DAY, (2, 7))))

    def test_within_48_hours_of_the_debrief_the_debrief_is_named(self):
        self.assertTrue(self.line(("Ev", DAY0 - 3 * DAY, DAY0 + 9 * DAY, (0, 5))).endswith("; mode closes 10-06 00:00"))

    def test_after_the_debrief_and_before_the_close_time_is_closed(self):
        for opens in (DAY0 - 5 * DAY, self.NOW - 5 * DAY):  # past it, and exactly at it
            self.assertEqual(self.state(("Ev", opens, DAY0 + 9 * DAY, (0, 5))), ("closed", "Ev", None, {"closed": 1}))

    def test_outside_the_period_without_a_refusal_read_is_listed_as_not_read(self):
        end = DAY0 + 9 * DAY
        for phase, entry in (("before the start day", ("Ev", DAY0, end, (1, 5))),
                             ("before the start day", ("Ev", DAY0, 0, (0, 0), self.NOW + 1, 0)),
                             ("past the debrief day", ("Ev", DAY0 - 5 * DAY, end, (0, 5))),
                             ("past the debrief day", ("Ev", self.NOW - 5 * DAY, 0, (0, 5)))):
            for by in (self.NO_REFUSAL, {"T_Alpha": ("schedule", "Ev", CODE, "ASSUMED: as the others")}):
                self.assertEqual(self.state(entry, open_by=by), ("not read", "Ev", None, {}), entry)
                self.assertTrue(self.line(entry, open_by=by).endswith(f"; open now: not read ({phase})"), entry)
                self.assertIn("open state read: 0 of 1 rows", screen(self.board(entry, open_by=by), self.NOW))
            self.assertEqual(self.state(entry), ("closed", "Ev", None, {"closed": 1}), entry)

    def test_the_row_past_its_debrief_comes_after_every_open_one(self):
        rows = [seen(DAY0 + HOUR, 1), seen(DAY0 + HOUR, 1, MON0 - WEEK, B)]
        got = self.board(("Ev", DAY0 - 5 * DAY, 0, (0, 5)), open_by=self.NO_REFUSAL, rows=rows).rows
        self.assertEqual([r.enum for r in got], ["T_Beta", "T_Alpha"])
        self.assertLess(got[1].next_ts, got[0].next_ts)

    def test_without_a_refusal_read_the_period_and_the_close_time_count_as_before(self):
        by, end = self.NO_REFUSAL, DAY0 + 9 * DAY
        past = ("Ev", DAY0 - 5 * DAY, end, (0, 5))
        self.assertEqual(self.state(("Ev", DAY0 - 3 * DAY, end, (2, 7)), open_by=by),
                         ("open", "Ev", DAY0 + 4 * DAY, {}))
        self.assertEqual(self.state(past, ("Ev", DAY0, end), open_by=by), ("open", "Ev", end, {}))
        for entry in (("Other", DAY0, 0), ("Ev", DAY0 - 5 * DAY, self.NOW, (0, 5)), ("Ev", self.NOW + 1, end, (1, 5))):
            self.assertEqual(self.state(entry, open_by=by), ("closed", "Ev", None, {"closed": 1}), entry)

    def test_no_close_time_with_a_debrief(self):
        self.assertTrue(self.line(("Ev", DAY0 - 3 * DAY, 0, (0, 4))).endswith("; mode closes 10-05 00:00"))
        self.assertEqual(self.state(("Ev", DAY0 - 3 * DAY, 0, (0, 3)))[0], "closed")

    def test_modified_times_win_over_the_days(self):
        early, late = DAY0 - 9 * DAY, DAY0 + 9 * DAY
        self.assertEqual(self.state(("Ev", early, late, (20, 1), DAY0, DAY0 + DAY)), ("open", "Ev", DAY0 + DAY, {}))
        self.assertEqual(self.state(("Ev", early, late, (0, 0), self.NOW + 1, 0))[0], "closed")
        self.assertEqual(self.state(("Ev", early, late, (0, 0), 0, self.NOW))[0], "closed")

    def test_a_missing_config_row_is_not_read_whatever_the_close_time(self):
        for closes in (0, DAY0 + 9 * DAY, self.NOW):
            self.assertEqual(self.state(("Ev", DAY0, closes, None)), ("not read", "Ev", None, {}), closes)

    def test_an_unnamed_type_and_no_named_match_is_not_read(self):
        for name in ("?", "type 7"):
            self.assertEqual(self.state((name, DAY0, 0), ("Other", DAY0, 0)), ("not read", "Ev", None, {}), name)
            self.assertEqual(self.state((name, DAY0, 0), ("Ev", DAY0, 0))[0], "open", name)

    def test_a_login_with_no_schedules_is_not_read(self):
        self.assertEqual(self.state(), ("not read", "Ev", None, {}))

    def test_always_is_listed_and_counted_as_read(self):
        for entries in ((), (("Other", DAY0, 0),)):
            self.assertEqual(self.state(*entries, open_by=ALWAYS), ("open", None, None, {}))
        b = self.board(open_by=ALWAYS)
        self.assertEqual(today_rows.open_read(b), (1, 1))
        self.assertIn("open state read: 1 of 1 rows", screen(b, self.NOW))

    def test_an_assumed_source_and_a_missing_entry_are_not_read(self):
        for by in ({}, {"T_Alpha": ("schedule", "Ev", "ASSUMED: the name", CODE)},
                   {"T_Alpha": ("always", None, "ASSUMED", None)}):
            self.assertEqual(self.state(("Other", DAY0, 0), open_by=by)[0], "not read", by)
            self.assertTrue(self.line(("Ev", DAY0, 0), open_by=by).endswith("; open now: not read"), by)
            self.assertIn("open state read: 0 of 1 rows", screen(self.board(open_by=by), self.NOW))

    def test_a_not_read_row_comes_after_every_open_one(self):
        rows = [seen(DAY0 + HOUR, 1, name=n) for n in (A, BANK, LOOP)] + [seen(DAY0 + HOUR, 1, MON0 - WEEK, B)]
        self.assertEqual([r.enum for r in board(*rows, now=self.NOW).rows], ["T_Alpha", "T_Bank", "T_Beta", "T_Loop"])
        by = {k: v for k, v in ALWAYS.items() if k in ("T_Beta", "T_Loop")}
        got = self.board(open_by=by, rows=rows).rows
        self.assertEqual([(r.enum, r.open) for r in got], [("T_Beta", "open"), ("T_Loop", "open"),
                                                           ("T_Alpha", "not read"), ("T_Bank", "not read")])
        self.assertLess(got[2].next_ts, got[0].next_ts)

    def test_rows_and_counted_names_are_the_names_seen(self):
        rows = [seen(NOV1, 1, NOV1, n) for n in (A, B, BANK, LOOP, MONTH, TIMER, NO_ROW)]
        b = board(*rows, now=NOV1 + 1, roles={**ROLES, "T_Bank": ("paid", "M", "n", CODE)}, open_by=self.BY,
                  schedules=[today_rows.Schedule("Other", True, 0)])
        self.assertEqual(today_rows.not_listed(b),
                         {"closed": 1, "paid": 1, "cooldown": 1, "monthly": 1, "no rule row": 1})
        self.assertEqual(len(b.rows) + sum(today_rows.not_listed(b).values()), 7)

    def test_closed_is_left_off_when_there_is_none(self):
        self.assertIn("not listed: none", screen(self.board(("Ev", DAY0, 0)), self.NOW))

    def test_a_name_with_another_reason_has_no_open_state(self):
        b = board(seen(DAY0 + 1, 1), now=self.NOW, roles={"T_Alpha": ("paid", "M", "n", CODE)}, open_by=self.BY,
                  schedules=[today_rows.Schedule("Other", True, 0)])
        self.assertEqual((today_rows.not_listed(b), b.others[0].open), ({"paid": 1}, None))


class PickClock(unittest.TestCase):
    def test_the_machines_time_after_the_newest_state(self):
        self.assertEqual(today_rows.pick_clock(100, 100), (100, "machine clock", 0))
        self.assertEqual(today_rows.pick_clock(500, 100), (500, "machine clock", 0))

    def test_up_to_300_seconds_behind_is_the_states_time(self):
        self.assertEqual(today_rows.pick_clock(100, 400), (400, "newest reply", 300))

    def test_301_seconds_behind_is_refused_with_both_times(self):
        with self.assertRaisesRegex(ValueError, "2024-10-04 00:00:00 UTC.*2024-10-04 00:05:01 UTC"):
            today_rows.pick_clock(DAY0, DAY0 + 301)

    def test_a_given_time_wins(self):
        self.assertEqual(today_rows.pick_clock(100, 9000, 50), (50, "given", 0))


class ListCommand(unittest.TestCase):
    """`today.main(["list", ...])` on a temporary work folder, `info.load` and `read_sightings` replaced."""
    NOW = DAY0 + 5 * HOUR

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "work"
        self.file = self.work / "today" / "one.json"

    def run_main(self, *argv, sightings=None, logins=None, name="one", now=NOW, roles=ROLES, client=None,
                 open_by=ALWAYS, schedule_types=None, days=None):
        if sightings is None:
            sightings = [seen(DAY0 + HOUR, 2, order=1), seen(MON0 - WEEK + HOUR, 4, MON0 - WEEK, B, order=2)]
        if logins is None:
            logins = [((DAY0 + HOUR) * 1000, a_user())]
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(info, "load", lambda args: info.Loaded(name, logins, client or a_client(), POOL, [],
                                                                      b"k")), \
                mock.patch.object(today, "read_sightings", lambda *a: today.Read(sightings, 0, 0, 0)), \
                mock.patch.object(today.capture_coverage, "main_work", lambda: self.work), \
                mock.patch.object(today_rows, "ROLES", roles), mock.patch.object(today_rows, "OPEN_BY", open_by), \
                mock.patch.object(info, "schedule_types", lambda cfg, pool: schedule_types or {}), \
                mock.patch.object(today, "schedule_days", lambda lua: days or {i: (0, 0) for i in range(1, 9)}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = today.main(["list", *map(str, argv)], now=now)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_the_screen(self):
        user = a_user(schedules=[(DAY0, self.NOW + 48 * HOUR), (DAY0, self.NOW + 48 * HOUR + 1), (DAY0, 0),
                                 (DAY0, self.NOW), (self.NOW + 1, self.NOW + 9)])
        code, lines, err = self.run_main("--acct", "one", logins=[((DAY0 + HOUR) * 1000, user)])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, [
            "one: now 2024-10-04 05:00 UTC (machine clock); daily reset in 19 h 0 min, weekly in 2 d 19 h",
            "newest login 2024-10-04 01:00 UTC (4 h old), newest state 2024-10-04 01:00 UTC (4 h old); seen since the "
            "last reset: 2 of 2 rows",
            "  Mode A: plays 2 of 3, seen 10-04 01:00; lost at the reset: 2",
            "  Mode B: gifts 4 of 5, seen 09-30 01:00; lost at the reset: 4",
            "rows that lose something at the next daily reset: 1 of 2",
            "not listed: none",
            "roles read in code: 2 of 2 names",
            "open state read: 2 of 2 rows",
            "closing within 48 h: 1 schedules (python -m tools.info schedules --acct one --within 2)",
            "detail: WORK/today/one.json"])

    def test_a_refilled_row(self):
        _, lines, _ = self.run_main("--acct", "one", now=DAY0 + DAY + 60)
        self.assertEqual(lines[2], "  Mode A: plays 3 of 3, refilled at the reset, not seen since (last state 10-04 "
                                   "01:00); lost at the reset: 3")

    def test_the_detail_file(self):
        code, _, _ = self.run_main("--acct", "one", sightings=[
            seen(DAY0 + 1, 2, order=1), seen(DAY0 + 1, 1, name=TIMER, order=1),
            seen(DAY0 + 1, 1, name=B, order=1), seen(DAY0 + 1, 2, name=B, order=1)])
        text = self.file.read_text(encoding="utf-8")
        doc = json.loads(text)
        self.assertEqual((code, text[-2:], list(doc)), (0, "}\n", sorted(doc)))
        self.assertEqual((doc["version"], doc["account"], doc["now"], doc["clock"], doc["newest_login"],
                          doc["newest_state"]), (1, "one", self.NOW, "machine clock", DAY0 + HOUR, DAY0 + 1))
        first = doc["rows"][0]
        self.assertEqual({k: first[k] for k in ("name", "reply", "path", "kind", "role", "state", "left", "max",
                                                "seen_ms", "folder", "not_listed")},
                         {"name": "T_Alpha", "reply": "panel.open", "path": ["cd"], "kind": "daily",
                          "role": "attempt", "state": "seen", "left": 2, "max": 3, "seen_ms": (DAY0 + 1) * 1000,
                          "folder": "f", "not_listed": ""})
        self.assertEqual([first[k] for k in ("open", "open_type", "mode_closes")], ["open", None, None])
        self.assertEqual((doc["open_read"], doc["open_rows"]), (1, 1))
        self.assertEqual([(r["name"], r["not_listed"]) for r in doc["rows"][1:]], [("T_Timer", "cooldown")])
        [entity] = doc["per_entity"]
        self.assertEqual((entity["name"], [r["stored_left"] for r in entity["instances"]]), ("T_Beta", [1, 2]))

    def test_the_machine_300_and_301_seconds_behind(self):
        code, lines, _ = self.run_main("--acct", "one", now=DAY0 + HOUR - 300)
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].startswith("one: now 2024-10-04 01:00 UTC (newest reply: the machine's clock is 300 "
                                            "s behind)"), lines[0])
        self.file.unlink()
        code, lines, err = self.run_main("--acct", "one", now=DAY0 + HOUR - 301)
        self.assertEqual((code, lines, self.file.exists()), (1, [], False))
        self.assertIn("2024-10-04 00:54:59 UTC", err)
        self.assertIn("2024-10-04 01:00:00 UTC", err)

    def test_at_before_the_first_sighting(self):
        code, lines, _ = self.run_main("--acct", "one", "--at", "2024-09-01")
        self.assertEqual((code, lines), (1, ["one: no counter state at or before 2024-09-01 00:00 UTC"]))
        self.assertFalse(self.file.exists())

    def test_at_between_two_sightings_ignores_the_later_state_and_login(self):
        rows = [seen(DAY0 + HOUR, 2), seen(DAY0 + 3 * HOUR, 1)]
        logins = [((DAY0 + HOUR) * 1000, a_user()), ((DAY0 + 3 * HOUR) * 1000, a_user(vault=[(11, 1)]))]
        code, lines, _ = self.run_main("--acct", "one", "--at", "2024-10-04T02:00", sightings=rows, logins=logins)
        self.assertEqual(code, 0)
        self.assertIn("now 2024-10-04 02:00 UTC (given)", lines[0])
        self.assertTrue(lines[1].startswith("newest login 2024-10-04 01:00 UTC (1 h old)"), lines[1])
        self.assertTrue(lines[1].endswith("; 1 later states ignored"), lines[1])
        self.assertTrue(lines[2].startswith("  Mode A: plays 2 of 3,"), lines[2])

    def test_the_open_state_is_that_of_the_newest_login_at_or_before_the_time(self):
        # the type's entry (id 1) is open in the first login and ended in the second, which has an open one of another
        later = a_user(schedules=[(DAY0, 1), (DAY0, 0)])
        logins = [((DAY0 + HOUR) * 1000, a_user(schedules=[(DAY0, DAY0 + DAY)])), ((DAY0 + 3 * HOUR) * 1000, later)]
        how = {"sightings": [seen(DAY0 + 1, 2)], "logins": logins, "schedule_types": {1: "Ev", 2: "Other"},
               "open_by": {"T_Alpha": ("schedule", "Ev", CODE, CODE)}}
        code, lines, _ = self.run_main("--acct", "one", "--at", "2024-10-04T02:00", **how)
        self.assertEqual(code, 0)
        self.assertTrue(lines[2].endswith("; mode closes 10-05 00:00"), lines[2])
        [row] = json.loads(self.file.read_text(encoding="utf-8"))["rows"]
        self.assertEqual([row[k] for k in ("open", "open_type", "mode_closes")], ["open", "Ev", DAY0 + DAY])
        _, lines, _ = self.run_main("--acct", "one", "--at", "2024-10-04T04:00", **how)
        self.assertIn("not listed: closed 1", lines)
        [row] = json.loads(self.file.read_text(encoding="utf-8"))["rows"]
        self.assertEqual([row[k] for k in ("open", "open_type", "mode_closes", "not_listed")],
                         ["closed", "Ev", None, "closed"])

    def test_the_modified_times_of_the_login_and_the_days_of_the_config_are_read(self):
        user = a_user(schedules=[(DAY0 - DAY, 0)])
        how = {"sightings": [seen(DAY0 + 1, 2)], "logins": [(DAY0 * 1000, user)], "schedule_types": {1: "Ev"},
               "open_by": {"T_Alpha": ("schedule", "Ev", CODE, CODE)}, "days": {1: (0, 2)}}
        self.assertTrue(self.run_main("--acct", "one", **how)[1][2].endswith("; mode closes 10-05 00:00"))
        user.schedules[0].modifiedDebriefTs = DAY0 + 6 * HOUR
        self.assertTrue(self.run_main("--acct", "one", **how)[1][2].endswith("; mode closes 10-04 06:00"))
        user.schedules[0].modifiedActiveTs = self.NOW + 1
        self.assertIn("not listed: closed 1", self.run_main("--acct", "one", **how)[1])

    def test_the_days_come_from_the_clients_table_and_an_empty_cell_is_0(self):
        lua = a_client()
        lua.execute("ed.getDataTable = function(n) return n == 'Schedule' and "
                    "{[4] = {ActiveDays = 5, DebriefDays = 9}, [7] = {}} or nil end")
        self.assertEqual(today.schedule_days(lua), {4: (5, 9), 7: (0, 0)})

    def test_a_schedule_id_the_config_lacks_is_an_unnamed_type(self):
        _, lines, _ = self.run_main("--acct", "one", sightings=[seen(DAY0 + 1, 2)],
                                    logins=[(DAY0 * 1000, a_user(schedules=[(DAY0, 0)]))],
                                    open_by={"T_Alpha": ("schedule", "Ev", CODE, CODE)})
        self.assertTrue(lines[2].endswith("; open now: not read"), lines[2])

    def test_at_before_every_login(self):
        code, lines, _ = self.run_main("--acct", "one", "--at", "2024-10-04T00:30")
        self.assertEqual((code, lines), (1, ["one: no login at or before 2024-10-04 00:30 UTC"]))

    def test_at_after_the_machines_time(self):
        code, lines, _ = self.run_main("--acct", "one", "--at", "2024-10-05", now=DAY0)
        self.assertEqual(code, 0)
        self.assertIn("now 2024-10-05 00:00 UTC (given)", lines[0])

    def test_a_bad_at_is_a_usage_error(self):
        for argv in (["--at", ""], ["--at", "2026-13-01"], ["--at", "2026-12-23T25:00"], ["--at", "2026-12-3"],
                     ["--at", "2026-12-23", "--at", "2026-12-23"]):
            code, lines, _ = self.run_main("--acct", "one", *argv)
            self.assertEqual((code, lines), (2, []), argv)

    def test_out_inside_the_repository_is_a_usage_error(self):
        target = Path(today.__file__).resolve().parent / "today_test_out.json"
        code, lines, err = self.run_main("--acct", "one", "--out", target)
        self.assertEqual((code, lines, target.exists()), (2, [], False))
        self.assertIn("outside the repository", err)

    def test_out_names_the_detail_file(self):
        target = self.work.parent / "x" / "d.json"
        code, lines, _ = self.run_main("--acct", "one", "--out", target)
        self.assertEqual((code, lines[-1], target.is_file(), self.file.exists()),
                         (0, f"detail: {target}", True, False))
        self.assertEqual(self.run_main("--acct", "one", "--out", target.parent)[0], 2)

    def test_an_account_with_no_registered_name(self):
        code, lines, _ = self.run_main(name="an unregistered account",
                                       logins=[((DAY0 + HOUR) * 1000, a_user(schedules=[(DAY0, 0)]))])
        self.assertEqual((code, lines[-1]), (0, "detail: WORK/today/account.json"))
        self.assertIn("closing within 48 h: 0 schedules (python -m tools.info schedules --within 2)", lines)
        self.assertTrue((self.work / "today/account.json").is_file())

    def test_two_runs_with_one_at_give_the_same_bytes_and_lines(self):
        got = []
        for now in (DAY0, DAY0 + 99):
            lines = self.run_main("--acct", "one", "--at", "2024-10-04T06:00", now=now)[1]
            got.append((lines, self.file.read_bytes()))
        self.assertEqual(got[0], got[1])

    @unittest.skipUnless(hasattr(time, "tzset"), "no tzset on this system")
    def test_the_lines_do_not_depend_on_the_local_time_zone(self):
        old, got = os.environ.get("TZ"), []
        try:
            for zone in ("America/New_York", "Asia/Tokyo"):
                os.environ["TZ"] = zone
                time.tzset()
                got.append((self.run_main("--acct", "one", "--at", "2024-10-04T06:00")[1], self.file.read_bytes()))
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()
        self.assertEqual(len(got[0][0]), 9)
        self.assertEqual(got[0], got[1])

    def test_no_login_of_the_account(self):
        code, lines, _ = self.run_main("--acct", "one", logins=[])
        self.assertEqual((code, lines, self.file.exists()), (1, ["one: 0 logins read"], False))

    def test_a_login_with_no_schedules_has_no_closing_line(self):
        code, lines, _ = self.run_main("--acct", "one")
        self.assertEqual((code, [x for x in lines if "closing" in x]), (0, []))

    def test_no_listed_row(self):
        code, lines, _ = self.run_main("--acct", "one", roles={})
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["one: now 2024-10-04 05:00 UTC (machine clock)",
                                 "newest login 2024-10-04 01:00 UTC (4 h old), newest state 2024-10-04 01:00 UTC (4 h "
                                 "old); seen since the last reset: 0 of 0 rows",
                                 "not listed: unread 2", "roles read in code: 0 of 2 names",
                                 "open state read: 0 of 0 rows",
                                 "detail: WORK/today/one.json"])

    def test_a_stored_count_above_the_maximum(self):
        code, lines, _ = self.run_main("--acct", "one", sightings=[seen(DAY0 + 1, 9)])
        self.assertEqual(code, 0)
        self.assertTrue(lines[2].startswith("  Mode A: plays 3 of 3,"), lines[2])
        self.assertEqual(lines[-2], "1 states above their maximum (python -m tools.today check)")


# --- the work folder --------------------------------------------------------------------------------------------------

class RealData(unittest.TestCase):
    def test_check_exits_0_for_every_registered_account_with_a_login(self):
        """Prints the lines of `check` per account; the counts are its own (N of N or exit 25)."""
        checked = 0
        for name in registry.load():
            try:
                got = info.load(types.SimpleNamespace(folders=[], acct=name))
            except info.Stop as e:  # no work folder, no decoded pack or no request key
                self.skipTest(str(e))
            if not got.logins:
                continue
            checked += 1
            with self.subTest(account=name), mock.patch.object(info, "load", lambda args: got):
                self.assertEqual(today.main(["check", "--acct", name]), 0)
        if not checked:
            self.skipTest("no registered account with a login in the work folder")


if __name__ == "__main__":
    unittest.main()
