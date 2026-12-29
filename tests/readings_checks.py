"""What every review batch of `gamelab.client.readings` is held against (OPT-77): a made-up context for its sources, and
the client's own Lua when the pack is in the work folder."""
import importlib.util
import re
import unittest
from types import SimpleNamespace

from gamelab.client import readings, screens
from tests.pack_state import hot_update_pack

UID = 90071992547   # made up; long enough that a label with it is seen


class Ctx:
    """The contract of `readings`, filled by hand."""

    def __init__(self, tables=None, schedules=None, replies=None, login=None, enums=None, now=1000, asked=None):
        self.uid, self.svr, self.now, self.login = UID, 1, now, login or SimpleNamespace(user=SimpleNamespace())
        self._asked = asked or {}
        self._tables, self._schedules, self._replies, self._enums = tables or {}, schedules or {}, replies or {}, enums or {}

    def table(self, name):
        return self._tables.get(name, {})

    def schedules(self, name):
        return self._schedules.get(name, [])

    def replies(self, key):
        return self._replies.get(key, []) + [m for _, m in self._asked.get(key, [])]

    def asked(self, key):
        return self._asked.get(key, [])

    def enum(self, name):
        return self._enums[name]


def expand(module, key, ctx, name=None):
    """The argument sets of the one source of `key` (or the one called `name`), labels checked."""
    source, = (s for s in module.SOURCES if s.key == key and name in (None, s.name))
    got = source.expand(ctx)
    for a in got:
        assert not re.search(r"\d{7}", a.label), f"a long number in the label {a.label!r}"
    return got


def filled(message, depth=7):
    """`message` with every field set: 1, "1" or one entry, so that a source that reads a field the schema has not fails."""
    for f in message.DESCRIPTOR.fields:
        value = getattr(message, f.name)
        if f.message_type and depth:
            filled(value.add() if hasattr(value, "add") else value, depth - 1) if not hasattr(value, "keys") else None
        elif not f.message_type:
            one = {"string": "1", "bytes": b"1"}.get({9: "string", 12: "bytes"}.get(f.type), 1)
            if f.enum_type:
                one = f.enum_type.values[-1].number
            value.append(one) if hasattr(value, "append") else setattr(message, f.name, one)
    return message


def keyed(value):
    """A table as the contract has it: an array with the keys 1, 2, ..."""
    if isinstance(value, list):
        value = dict(enumerate(value, 1))
    return {k: keyed(v) for k, v in value.items()} if isinstance(value, dict) else value


# A config table answers `pairs` alone: its rows are behind a metatable that a plain walk from Python does not see.
COPY = ("local function copy(t) if type(t) ~= 'table' then return t end "
        "local o = {} for k, v in pairs(t) do o[k] = copy(v) end return o end ")


class PackCtx(Ctx):
    """The contract with the pack's own tables and enums, and every message `filled`."""

    def __init__(self, case):
        from gamelab.sim import host
        self.case, self.host = case, host
        super().__init__(login=self._message("conn.Dn_Login"), now=2)

    def _message(self, name):
        from google.protobuf import message_factory
        return filled(message_factory.GetMessageClass(self.case.pool.FindMessageTypeByName(name))())

    def table(self, name):
        got = self.host.to_py(self.case.probe.lua.execute(COPY + f"return copy(ed.getDataTable({name!r}))"))
        assert got, f"the pack has no table {name}"
        return keyed(got)

    def enum(self, name):
        return {v.name: v.number for v in self.case.pool.FindEnumTypeByName("enumx." + name).values}

    def schedules(self, name):
        kind = self.enum("ScheduleType")["ScheduleType_" + name]
        return [r for r in self.table("Schedule").values() if r["Type"] == kind][:3]

    def replies(self, key):
        return [self._message(self.case.uni[key].reply)]

    def asked(self, key):
        row, = (r for r in self.case.module.ROWS if r.key == key)
        return [(readings.Args(row.args, label="one"), m) for m in self.replies(key)]


@unittest.skipUnless(importlib.util.find_spec("lupa"), "needs lupa")
class OnThePack:
    """Mix into a TestCase with `batch`, `module` and `samples`: {(key, source name): [Args]} of stand-in argument sets."""

    @classmethod
    def setUpClass(cls):
        from gamelab.sim import host
        cls.enterClassContext(hot_update_pack())
        if not host.available():
            raise unittest.SkipTest("needs the decoded pack (tools.decode_pkg)")
        from gamelab.client.hosted import pool_from
        from gamelab.client.probe import Probe
        cls.pool = pool_from(host.igame_dir() / "Pb" / "igame.pbe")
        cls.probe, cls.uni = Probe(cls.pool), screens.universe(cls.pool)

    def test_every_request_of_the_batch_is_read(self):
        got = screens.classify(self.uni, self.pool, readings.rows({self.batch: self.module})[0])
        table = readings.batch_table()
        self.assertEqual([k for k, (c, _) in got.items()
                          if readings.batch_of(k[0], table) == self.batch and c in screens.UNEXPLAINED], [])

    def test_every_row_is_valid_and_every_read_only_row_emits_its_request_and_has_its_digest(self):
        rows, sourced = self.module.ROWS, {s.key for s in self.module.SOURCES}
        read = {r.key for r in rows}
        self.assertEqual(screens.validate(rows, self.uni, screens.gates(self.pool), read, sourced), [])
        self.assertEqual(screens.drift(rows, self.probe), [])

    def test_every_source_feeds_a_read_only_row_and_its_sender_emits_that_one_request(self):
        from gamelab.sim import host
        rows = {r.key: r for r in self.module.ROWS}
        for s in self.module.SOURCES:
            self.assertEqual(rows[s.key].kind, "read-only", s.key)
            if not s.limit:
                continue
            for a in self.samples[s.key, s.name]:
                with self.subTest(source=(*s.key, s.name), args=a.args):
                    if a.prime:
                        host.trusted(self.probe.lua, a.prime)
                    sent, = self.probe.emit(rows[s.key].sender, a.args)
                    self.assertEqual((sent.module, list(sent.body)), (s.key[0], [s.key[1]]))
                    name = self.uni[s.key].request
                    if "." in name and not name.startswith("enumx."):   # the schemas take every field of the body
                        from google.protobuf import json_format, message_factory
                        cls = message_factory.GetMessageClass(self.pool.FindMessageTypeByName(name))
                        body = sent.body[s.key[1]] or {}   # an empty Lua table reads as {}, also for a repeated field
                        json_format.ParseDict({k: v for k, v in body.items() if v != {}}, cls())

    def test_every_source_reads_only_tables_enums_and_fields_the_pack_has(self):
        ctx = PackCtx(self)
        for s in self.module.SOURCES:
            with self.subTest(source=(*s.key, s.name)):
                for a in s.expand(ctx):
                    self.assertIsInstance(a, readings.Args)
                self.assertTrue(all(k in self.uni for k in s.needs), s.needs)
