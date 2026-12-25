"""tools.records on a hand-built schema and hand-made streams (no game data): tables, harvest rules, stats."""
import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from gamelab import wire
from gamelab.framing import Framing
from gamelab.server import codec
from tests.test_server import KEY, client_frame
from tests import test_lineup_history as tlh
from tools import history, lineup, records

T = descriptor_pb2.FieldDescriptorProto
FR = Framing("len:u32be")


def _file(name, package, deps, build):
    f = descriptor_pb2.FileDescriptorProto(name=name, package=package, syntax="proto3", dependency=deps)
    build(f)
    return f


def _msg(f, name, *fields, oneof=None):
    m = f.message_type.add(name=name)
    if oneof:
        m.oneof_decl.add(name=oneof)
    for fname, num, typ, type_name, rep, *rest in fields:
        fd = m.field.add(name=fname, number=num, type=typ, label=T.LABEL_REPEATED if rep else T.LABEL_OPTIONAL)
        if type_name:
            fd.type_name = type_name
        if rest:
            fd.oneof_index = 0


def _pool():
    M, U32, I64, S, B = T.TYPE_MESSAGE, T.TYPE_UINT32, T.TYPE_INT64, T.TYPE_STRING, T.TYPE_BOOL

    def msg(f):
        _msg(f, "Empty")
        _msg(f, "UnitKeyPlayer", ("hid", 2, U32, None, False))
        _msg(f, "UnitKeyCampPet", ("tid", 2, U32, None, False))
        _msg(f, "UnitKeySubordinate", ("tid", 2, U32, None, False), ("superior", 3, M, ".msg.UnitKey", False))
        _msg(f, "UnitKey", ("player", 1, M, ".msg.UnitKeyPlayer", False, 0), ("staticUnitID", 2, U32, None, False, 0),
             ("subordinate", 6, M, ".msg.UnitKeySubordinate", False, 0),
             ("campPet", 8, M, ".msg.UnitKeyCampPet", False, 0), oneof="body")
        _msg(f, "SlotUnit", ("slotID", 1, U32, None, False), ("unitKey", 2, M, ".msg.UnitKey", False))
        _msg(f, "BtFairy", ("fairyID", 2, U32, None, False))
        _msg(f, "FormationTeam", ("teamID", 1, I64, None, False), ("slotUnits", 2, M, ".msg.SlotUnit", True), ("fairies", 3, M, ".msg.BtFairy", True))
        _msg(f, "BtData", ("mode", 1, T.TYPE_INT32, None, False), ("seed", 2, U32, None, False),
             ("groupID", 3, U32, None, False), ("isBackstage", 9, B, None, False), ("attrRuleID", 10, U32, None, False))
        _msg(f, "BtInputRound", ("self", 5, M, ".msg.FormationTeam", False), ("ops", 7, T.TYPE_UINT64, None, True))
        _msg(f, "BtInput", ("rounds", 1, M, ".msg.BtInputRound", True))
        _msg(f, "BtMsg", ("data", 1, M, ".msg.BtData", False), ("input", 2, M, ".msg.BtInput", False))
        _msg(f, "BtOutputRound", ("Input", 1, M, ".msg.BtInputRound", False),
             ("result", 2, T.TYPE_INT32, None, False), ("damage", 3, I64, None, False))
        _msg(f, "BtOutput", ("result", 1, T.TYPE_INT32, None, False), ("damage", 2, I64, None, False),
             ("rounds", 3, M, ".msg.BtOutputRound", True), ("battleSecs", 4, U32, None, False),
             ("btSvrVersion", 6, T.TYPE_UINT64, None, False))
        _msg(f, "BtRecord", ("id", 1, S, None, False), ("data", 2, M, ".msg.BtData", False),
             ("output", 3, M, ".msg.BtOutput", False), ("ts", 4, I64, None, False))
        _msg(f, "BtRecordFormationTeams", ("teams", 1, M, ".msg.FormationTeam", True))
        _msg(f, "BtRecordEntry", ("btID", 1, S, None, False), ("createTs", 2, I64, None, False),
             ("selfTeams", 6, M, ".msg.BtRecordFormationTeams", False), ("control", 8, T.TYPE_INT32, None, False),
             ("winCount", 9, U32, None, False), ("totalCount", 10, U32, None, False))

    def lineup_entry(f):
        _msg(f, "LineupEntry", ("uid", 1, I64, None, False), ("formations", 2, M, ".msg.FormationTeam", True),
             ("btRecordID", 5, S, None, False), ("damage", 6, I64, None, False), ("ts", 7, I64, None, False),
             ("param", 8, U32, None, False), ("btGroupID", 9, U32, None, False), ("stdLvID", 10, U32, None, False),
             ("roundDamages", 11, I64, None, True), ("control", 12, T.TYPE_INT32, None, False))
        f.message_type[-1].field[-1].type = T.TYPE_INT32
        _msg(f, "SelfShareLineup", ("type", 1, T.TYPE_INT32, None, False), ("id", 2, U32, None, False),
             ("lineup", 3, M, ".msg.LineupEntry", False))

    def share(f):
        _msg(f, "Up_Key", ("type", 1, T.TYPE_INT32, None, False), ("id", 2, U32, None, False))
        _msg(f, "Up_QueryLineup", ("type", 1, T.TYPE_INT32, None, False), ("id", 2, U32, None, False),
             ("pageID", 5, U32, None, False))
        _msg(f, "Dn_Lineup", ("lineups", 1, M, ".msg.LineupEntry", True))
        _msg(f, "Dn_QueryLineup", ("lineups", 1, M, ".msg.LineupEntry", True), ("uids", 2, I64, None, True))
        _msg(f, "Up_Union", ("topX", 1, M, ".share_lineup.Up_Key", False, 0),
             ("queryLineup", 2, M, ".share_lineup.Up_QueryLineup", False, 0),
             ("queryHistory", 5, M, ".share_lineup.Up_Key", False, 0), oneof="body")
        _msg(f, "Dn_Union", ("topX", 1, M, ".share_lineup.Dn_Lineup", False, 0),
             ("queryLineup", 2, M, ".share_lineup.Dn_QueryLineup", False, 0),
             ("share", 3, M, ".msg.SelfShareLineup", False, 0),
             ("queryHistory", 5, M, ".share_lineup.Dn_Lineup", False, 0),
             ("queryByUIDs", 6, M, ".share_lineup.Dn_Lineup", False, 0), oneof="body")

    def bt(f):
        _msg(f, "Up_RecBtRecord", ("btGroupID", 1, I64, None, False))
        _msg(f, "Up_SaveBtRecord", ("btID", 1, S, None, False))
        _msg(f, "BtRecordRec", ("entry", 2, M, ".msg.BtRecordEntry", False))
        _msg(f, "Dn_RecBtRecord", ("records", 1, M, ".btrecord.BtRecordRec", True))
        _msg(f, "Up_Union", ("queryBtRecord", 1, S, None, False, 0),
             ("recommendBtRecord", 3, M, ".btrecord.Up_RecBtRecord", False, 0),
             ("saveBtRecord", 4, M, ".btrecord.Up_SaveBtRecord", False, 0), oneof="body")
        _msg(f, "Dn_Union", ("queryBtRecord", 1, M, ".msg.BtRecord", False, 0),
             ("recommendBtRecord", 3, M, ".btrecord.Dn_RecBtRecord", False, 0),
             ("saveBtRecord", 4, M, ".msg.Empty", False, 0), oneof="body")

    def cs(f):
        _msg(f, "OwnBattle", ("rec", 1, M, ".msg.BtRecord", False))  # stands for the account's own battle reply
        _msg(f, "Up", ("cliSeq", 1, U32, None, False), ("btrecord", 1019, M, ".btrecord.Up_Union", False, 0),
             ("share_lineup", 1116, M, ".share_lineup.Up_Union", False, 0), oneof="req")
        _msg(f, "Dn", ("cliSeq", 1, U32, None, False), ("svrSeq", 2, U32, None, False),
             ("svrMs", 3, I64, None, False), ("btrecord", 1019, M, ".btrecord.Dn_Union", False, 0),
             ("own", 1020, M, ".cs.OwnBattle", False, 0),
             ("share_lineup", 1116, M, ".share_lineup.Dn_Union", False, 0), oneof="reply")

    p = descriptor_pool.DescriptorPool()
    for f in (_file("msg.proto", "msg", [], msg), _file("lineup_entry.proto", "msg", ["msg.proto"], lineup_entry),
              _file("share.proto", "share_lineup", ["msg.proto", "lineup_entry.proto"], share),
              _file("btrecord.proto", "btrecord", ["msg.proto"], bt),
              _file("cs.proto", "cs", ["btrecord.proto", "share.proto", "msg.proto"], cs),
              _file("push.proto", "push", [], lambda f: _msg(f, "Push"))):
        p.Add(f)
    return p


POOL = _pool()


def cls(name):
    return message_factory.GetMessageClass(POOL.FindMessageTypeByName(name))


def team(*units, fairy=None):
    t = cls("msg.FormationTeam")()
    for kind, tid, sq in units:
        su = t.slotUnits.add(slotID=sq)
        if kind == "hero":
            su.unitKey.player.hid = tid
        elif kind == "pet":
            su.unitKey.campPet.tid = tid
        elif kind == "static":
            su.unitKey.staticUnitID = tid
    if fairy:
        t.fairies.add(fairyID=fairy)
    return t


def record(rid, group=7, hero=11, version=100, rounds=2, output=True, damage=5, mode=17):
    r = cls("msg.BtRecord")(id=rid, ts=99)
    r.data.groupID, r.data.seed, r.data.mode, r.data.attrRuleID, r.data.isBackstage = group, 4, mode, 3, True
    if output:
        r.output.btSvrVersion, r.output.result, r.output.damage, r.output.battleSecs = version, 1, damage, 30
        for i in range(rounds):
            rd = r.output.rounds.add()
            rd.Input.self.CopyFrom(team(("hero", hero, 1 + i), fairy=500 if i == 0 else None))
            rd.Input.ops.extend([1, 2])
    return r


def entry(btid, units=(("hero", 1, 1),), teams=1, fairy=900):
    e = cls("msg.BtRecordEntry")(btID=btid, createTs=5, control=2, winCount=3, totalCount=4)
    for _ in range(teams):
        e.selfTeams.teams.add().CopyFrom(team(*units, fairy=fairy))
    return e


def up_query(rid, seq):
    return client_frame(1019, 1, rid.encode(), seq)


def up_recommend(group, seq):
    return client_frame(1019, 3, wire.f_varint(1, group), seq)


def dn(action, msgobj, seq, ms=1000):
    return codec.encode_reply(f"1019/{action}", msgobj.SerializeToString(), seq, seq, ms)


def dn_query(rec, seq, ms=1000):
    return dn(1, rec, seq, ms)


def dn_recommend(entries, seq, ms=1000):
    m = cls("btrecord.Dn_RecBtRecord")()
    for e in entries:
        m.records.add().entry.CopyFrom(e)
    return dn(3, m, seq, ms)


def dn_own(rec, seq, ms=1000):
    """The account's own battle reply (module 1020 in the test pool): carries a BtRecord, so `find_battles` sees it."""
    return codec.encode_reply("1020/1", rec.SerializeToString(), seq, seq, ms)


def share_entry(rid="", param=5, damage=100, teams=1, group=3, uid=777, fairy=900):
    e = cls("msg.LineupEntry")(uid=uid, btRecordID=rid, damage=damage, ts=8, param=param, btGroupID=group, stdLvID=2,
                               control=1)
    e.roundDamages.extend([damage // 2, damage - damage // 2])
    for i in range(teams):
        t = e.formations.add()
        t.CopyFrom(team(("hero", 11 + i, 1), ("pet", 31, 2), fairy=fairy))
        t.teamID = i + 1
    return e


def up_share(action, type_, id_, seq):
    """`action` the Up_Union field number: 1 topX, 2 queryLineup, 5 queryHistory (a body of type and id)."""
    return client_frame(1116, action, wire.f_varint(1, type_) + wire.f_varint(2, id_), seq)


def dn_share(action, entries, seq, ms=1000):
    """`action` the Dn_Union field number: 1 topX, 2 queryLineup, 5 queryHistory, 6 queryByUIDs."""
    m = cls("share_lineup.Dn_Lineup")()
    m.lineups.extend(entries)
    return codec.encode_reply(f"1116/{action}", m.SerializeToString(), seq, seq, ms)


GATE = client_frame(11, 11, b"", 1)


def write_stream(folder, name, ups, dns, raw_dn=None):
    """`<name>_up.bin` with the conn request and `ups`, `<name>_dn.bin` with `dns` (frame bodies)."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / f"{name}_up.bin").write_bytes(b"".join(FR.encode(b) for b in [GATE, *ups]))
    (Path(folder) / f"{name}_dn.bin").write_bytes(b"".join(FR.encode(b) for b in dns))


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.root = Path(self._t.name)
        self.store = records.open_store(self.root / "history")
        self.addCleanup(self.store.close)

    def folder(self, name, ups, dns, stream="s1"):
        d = self.root / "streams" / name
        write_stream(d, stream, ups, dns)
        return d

    def run_h(self, *dirs):
        return records.harvest(self.store, dirs, POOL, KEY)

    def n(self, table):
        return self.store.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class Tables(Base):
    def test_schema_and_version(self):
        names = {r[0] for r in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"records", "lineups", "record_sightings", "record_meta", "record_checks", "battles"} <= names)
        self.assertEqual(self.store.db.execute("PRAGMA user_version").fetchone()[0], 1)
        records.open_store(self.root / "history").close()  # IF NOT EXISTS: opens again

    def test_unit_kinds(self):
        t = cls("msg.FormationTeam")()
        t.slotUnits.add(slotID=1).unitKey.player.hid = 11
        s = t.slotUnits.add(slotID=2).unitKey.subordinate
        s.tid = 21
        s.superior.player.hid = 11
        s = t.slotUnits.add(slotID=3).unitKey.subordinate
        s.tid = 22
        s.superior.campPet.tid = 31  # a subordinate of a pet
        t.slotUnits.add(slotID=4).unitKey.campPet.tid = 31
        t.slotUnits.add(slotID=5).unitKey.staticUnitID = 9
        t.slotUnits.add(slotID=6)  # no key at all
        self.assertEqual(records.formation_units(t.slotUnits),
                         [["hero", 11, 1, None], ["sub", 21, 2, 11], ["sub", 22, 3, None], ["pet", 31, 4, None],
                          ["other", 0, 5, None], ["other", 0, 6, None]])


class Harvest(Base):
    def basic(self, name="c1"):
        return self.folder(name, [up_query("r1", 2), up_recommend(7, 3)],
                           [dn_query(record("r1"), 2, 11), dn_recommend([entry("b1"), entry("b2")], 3, 12)])

    def test_paired_idempotent_and_duplicate_folder(self):
        d = self.basic()
        c = self.run_h(d, d)
        self.assertEqual((c["folders"], c["gate_streams"], c["records_new"], c["lineups_new"], c["sightings_new"]),
                         (1, 1, 1, 2, 3))
        self.assertEqual(c["replies"], {"queryBtRecord": 1, "recommendBtRecord": 1})
        self.assertEqual(c["unpaired"] + c["undecoded"] + c["records_conflicts"] + c["lineups_conflicts"], 0)
        row = self.store.db.execute("SELECT ts, bt_version, backstage, mode, grp, rule, seed, teams, ops, units, "
                                    "artifact_id, result, damage, battle_secs FROM records").fetchone()
        self.assertEqual(row, (99, 100, 1, 17, 7, 3, 4, 2, 4, history.canon([["hero", 11, 1, None]]), 500, 1, 5, 30))
        self.assertEqual(self.store.db.execute("SELECT grp, create_ts, control, win_count, total_count, teams, units, "
                                               "artifact_id FROM lineups WHERE bt_id='b1'").fetchone(),
                         (7, 5, 2, 3, 4, 1, history.canon([["hero", 1, 1, None]]), 900))
        self.assertEqual(self.store.db.execute("SELECT kind, bt_id, capture, stream, frame, svr_ms FROM "
                                               "record_sightings WHERE bt_id='r1'").fetchone(),
                         ("record", "r1", "c1", "s1_dn.bin", 0, 11))
        self.assertEqual(self.n("blobs"), 1)
        c2 = self.run_h(d)
        self.assertEqual((c2["records_new"], c2["lineups_new"], c2["sightings_new"]), (0, 0, 0))

    def test_same_record_later_stream(self):
        self.run_h(self.basic("c1"))
        d2 = self.folder("c2", [up_query("r1", 2)], [dn_query(record("r1"), 2)])
        c = self.run_h(d2)
        self.assertEqual((c["records_new"], c["sightings_new"], c["records_conflicts"]), (0, 1, 0))
        self.assertEqual(self.n("records"), 1)

    def test_rejected_replies(self):
        d = self.folder("c", [
            up_recommend(7, 3), up_query("other", 4), up_query("", 5), up_query("r6", 6), up_recommend(0, 7),
            up_recommend(7, 8)],
            [dn_query(record("r1"), 2),  # unpaired: no request 2
             dn_query(record("r3"), 3),  # wrong body: request 3 is a recommend
             dn_query(record("r4"), 4),  # id mismatch: asked for "other"
             dn_query(cls("msg.BtRecord")(), 5),  # empty id
             dn_query(record("r6", output=False), 6),  # no output
             dn_recommend([entry("b1")], 7),  # group 0
             dn_recommend([entry("")], 8),  # empty btID
             dn_recommend([entry("b9")], 9)])  # unpaired
        c = self.run_h(d)
        self.assertEqual((c["unpaired"], c["id_mismatch"], c["empty"], c["no_group"]), (3, 1, 3, 1))
        self.assertEqual((self.n("records"), self.n("lineups"), self.n("record_sightings"), self.n("blobs")),
                         (0, 0, 0, 0))

    def test_no_teams(self):
        d = self.folder("c", [up_recommend(7, 2)], [dn_recommend([entry("b0", teams=0)], 2)])
        self.run_h(d)
        self.assertEqual(self.store.db.execute("SELECT teams, units, artifact_id FROM lineups").fetchone(),
                         (0, "[]", None))
        d = self.folder("d", [up_query("r0", 2)], [dn_query(record("r0", rounds=0), 2)])
        self.run_h(d)
        self.assertEqual(self.store.db.execute("SELECT teams, ops, units, artifact_id FROM records").fetchone(),
                         (0, 0, "[]", None))

    def test_conflicts(self):
        self.run_h(self.basic("c1"))
        d = self.folder("c2", [up_query("r1", 2), up_recommend(8, 3), up_recommend(7, 4)],
                        [dn_query(record("r1", damage=6), 2),
                         dn_recommend([entry("b1")], 3),  # another group
                         dn_recommend([entry("b2", units=(("hero", 2, 1),))], 4)])  # other units
        c = self.run_h(d)
        self.assertEqual((c["records_conflicts"], c["lineups_conflicts"], c["records_new"], c["lineups_new"]),
                         (1, 2, 0, 0))
        self.assertEqual(self.store.db.execute("SELECT damage FROM records").fetchone()[0], 5)  # the first stays
        self.assertEqual(self.store.db.execute("SELECT grp FROM lineups WHERE bt_id='b1'").fetchone()[0], 7)

    def test_push_and_garbage_frame(self):
        push = bytes([0x06]) + wire.f_varint(1, 2)
        d = self.folder("c", [up_query("r1", 2), up_query("r2", 3)],
                        [dn_query(record("r1"), 2), push, bytes([0x04]) + b"\xff\xff\xff", b"",
                         dn_query(record("r2"), 3)])
        c = self.run_h(d)
        self.assertEqual((c["pushes"], c["undecoded"], c["records_new"]), (1, 2, 2))

    def test_stream_kinds(self):
        d = self.root / "streams" / "c"
        write_stream(d, "no-conn", [], [])
        (d / "no-conn_up.bin").write_bytes(FR.encode(up_query("r1", 2)))  # no conn request: not a gate stream
        (d / "no-conn_dn.bin").write_bytes(FR.encode(dn_query(record("r1"), 2)))
        write_stream(d, "127.0.0.1.8000-x", [up_query("r2", 2)], [dn_query(record("r2"), 2)])  # our own server
        write_stream(d, "ok", [up_query("r3", 2), up_query("r4", 3), up_query("r5", 4)],
                     [dn_query(record("r3"), 2), codec.encode_error(3, 3, 5, 1002),
                      dn(4, cls("msg.Empty")(), 4)])
        c = self.run_h(d)
        self.assertEqual((c["gate_streams"], c["own_server"], c["records_new"]), (2, 1, 1))
        self.assertEqual(c["not_gate"], 1)  # no-conn counts, the own server's stream does not
        self.assertEqual((c["no_reply"], c["other"]), (1, {"saveBtRecord": 1}))
        self.assertEqual(c["replies"], {"queryBtRecord": 1, "saveBtRecord": 1})

    def test_bad_stream_does_not_stop_the_next(self):
        d = self.root / "streams" / "c"
        write_stream(d, "a", [up_query("r1", 2)], [dn_query(record("r1"), 2)])
        (d / "a_dn.bin").write_bytes(b"\xff\xff\xff\xff" + b"x")  # implausible length: FrameError
        write_stream(d, "b", [up_query("r2", 2)], [dn_query(record("r2"), 2)])
        c = self.run_h(d)
        self.assertEqual((c["bad_streams"], c["records_new"]), (1, 1))

    def test_max_version_raised_never_lowered(self):
        def one(name, rid, ver):
            return self.folder(name, [], [dn_own(record(rid, version=ver), 2)])
        self.assertEqual(self.run_h(one("a", "r1", 10))["max_version"], 10)
        self.assertEqual(self.run_h(one("b", "r2", 5))["max_version"], 10)
        self.assertEqual(self.run_h(one("c", "r3", 20))["max_version"], 20)

    def test_missing_dn_is_skipped(self):
        d = self.folder("c", [up_query("r1", 2)], [dn_query(record("r1"), 2)])
        (d / "s1_dn.bin").unlink()
        c = self.run_h(d)
        self.assertEqual((c["missing_dn"], c["records_new"]), (1, 0))

    def test_max_version_only_from_own_battle_replies(self):
        d = self.folder("a", [up_query("r1", 2)], [dn_query(record("r1", version=500), 2)])
        c = self.run_h(d)
        self.assertEqual((c["records_new"], c["max_version"]), (1, None))  # a record's version is another player's
        d = self.folder("b", [], [dn_own(record("own", version=300), 3)])
        c = self.run_h(d)
        self.assertEqual((c["max_version"], c["other_modules"]), (300, 1))
        d = self.folder("c", [up_query("r2", 2)], [dn_query(record("r2", version=900), 2)])
        self.assertEqual(self.run_h(d)["max_version"], 300)

    def test_dropped_up_stream_is_counted(self):
        d = self.folder("c", [up_query("r1", 2)], [dn_query(record("r1"), 2)])
        write_stream(d, "bad", [up_query("r2", 2)], [dn_query(record("r2"), 2)])
        up = d / "bad_up.bin"  # a conn request, then a frame decode_request rejects: the whole stream is dropped
        up.write_bytes(FR.encode(GATE) + FR.encode(b"\xff\xff\xff") + FR.encode(up_query("r2", 2)))
        c = self.run_h(d)
        self.assertEqual((c["gate_streams"], c["not_gate"], c["records_new"]), (1, 1, 1))

    def test_cliseq_reused_is_counted_last_wins(self):
        d = self.folder("c", [up_query("r1", 2), up_query("r2", 2), up_query("r3", 3)],
                        [dn_query(record("r2"), 2), dn_query(record("r3"), 3)])
        c = self.run_h(d)
        self.assertEqual((c["cliseq_reused"], c["records_new"], c["id_mismatch"]), (1, 2, 0))

    def lineup_folder(self, name, ms, wins, total):
        e = entry("b1")
        e.winCount, e.totalCount = wins, total
        return self.folder(name, [up_recommend(7, 3)], [dn_recommend([e], 3, ms)])

    def counts(self, store):
        return store.db.execute("SELECT win_count, total_count, svr_ms FROM lineups WHERE bt_id='b1'").fetchone()

    def test_lineup_counts_follow_the_newest_sighting_in_either_order(self):
        old, new = self.lineup_folder("old", 100, 3, 4), self.lineup_folder("new", 200, 9, 12)
        other = records.open_store(self.root / "h2")
        self.addCleanup(other.close)
        c1 = self.run_h(old, new)
        c2 = records.harvest(other, [new, old], POOL, KEY)
        self.assertEqual((c1["lineups_updated"], c2["lineups_updated"]), (1, 0))
        self.assertEqual(c1["lineups_conflicts"] + c2["lineups_conflicts"], 0)  # other counts are no conflict
        self.assertEqual((self.counts(self.store), self.counts(other)), ((9, 12, 200), (9, 12, 200)))
        # each sighting keeps its own counts
        rows = self.store.db.execute("SELECT svr_ms, win_count, total_count FROM record_sightings "
                                     "WHERE kind='lineup' ORDER BY svr_ms").fetchall()
        self.assertEqual([tuple(r) for r in rows], [(100, 3, 4), (200, 9, 12)])
        tie = self.lineup_folder("tie", 200, 1, 1)  # same time: the stored counts stay
        self.assertEqual(self.run_h(tie)["lineups_updated"], 0)
        self.assertEqual(self.counts(self.store), (9, 12, 200))

    def test_old_store_gains_columns_and_counts(self):
        import sqlite3
        h = self.root / "oldh"
        h.mkdir()
        db = sqlite3.connect(h / "battles.db")
        db.executescript("""
            CREATE TABLE lineups (bt_id TEXT PRIMARY KEY, grp, create_ts, control, win_count, total_count, teams,
                                  units, artifact_id);
            CREATE TABLE record_sightings (kind, bt_id, capture, stream, frame, svr_ms,
                                           UNIQUE (kind, bt_id, capture, stream, frame));""")
        d = self.lineup_folder("c", 100, 3, 4)
        units = history.canon([["hero", 1, 1, None]])
        db.execute("INSERT INTO lineups VALUES ('b1', 7, 5, 2, 1, 1, 1, ?, 900)", (units,))
        db.execute("INSERT INTO record_sightings VALUES ('lineup', 'b1', 'c', 's1_dn.bin', 0, 100)")
        db.commit()
        db.close()
        st = records.open_store(h)
        self.addCleanup(st.close)
        records.open_store(h).close()  # a second open adds nothing
        c = records.harvest(st, [d], POOL, KEY)
        self.assertEqual((c["lineups_updated"], c["sightings_new"]), (1, 0))
        self.assertEqual(self.counts(st), (3, 4, 100))
        self.assertEqual(tuple(st.db.execute("SELECT win_count, total_count FROM record_sightings").fetchone()), (3, 4))
        self.assertEqual(records.harvest(st, [d], POOL, KEY)["lineups_updated"], 0)


class Share(Base):
    def share_folder(self, name="sh", entries=None, ms=50):
        entries = entries if entries is not None else [share_entry("r1", 9, 300), share_entry("r2", 9, 200),
                                                       share_entry("", 4, 900)]
        return self.folder(name, [up_share(2, 6, 12, 2)], [dn_share(2, entries, 2, ms)])

    def one(self, sql):
        return self.store.db.execute(sql).fetchall()

    def test_stored_idempotent_no_uid(self):
        d = self.share_folder()
        c = self.run_h(d)
        self.assertEqual((c["share_new"], c["share_sightings_new"], c["share_replies"]),
                         (3, 3, {"queryLineup": 1}))
        cols = [r[1] for r in self.one("PRAGMA table_info(share_lineups)")]
        self.assertFalse([c for c in cols if "uid" in c])
        row = self.one("SELECT type, id, record_id, grp, std_lv, param, damage, ts, control, teams, artifacts, "
                       "round_damages FROM share_lineups WHERE record_id='r1'")[0]
        self.assertEqual(row, (6, 12, "r1", 3, 2, 9, 300, 8, 1, 1, "[900]", "[150,150]"))
        self.assertEqual([r[0] for r in self.one("SELECT pos FROM share_sightings ORDER BY pos")], [0, 1, 2])
        c = self.run_h(d)  # the same frames again
        self.assertEqual((c["share_new"], c["share_sightings_new"]), (0, 0))
        self.assertEqual((self.n("share_lineups"), self.n("share_sightings")), (3, 3))

    def test_units_are_per_team(self):
        self.run_h(self.share_folder(entries=[share_entry("r1", teams=2)]))
        u, a, t = self.one("SELECT units, artifacts, teams FROM share_lineups")[0]
        self.assertEqual(json.loads(u), [[1, [["hero", 11, 1, None], ["pet", 31, 2, None]]],
                                         [2, [["hero", 12, 1, None], ["pet", 31, 2, None]]]])
        self.assertEqual((a, t), ("[900,900]", 2))

    def test_no_record_id_is_null_and_no_formations_is_zero_teams(self):
        self.run_h(self.share_folder(entries=[share_entry("", teams=0)]))
        self.assertEqual(self.one("SELECT record_id, teams, units, artifacts FROM share_lineups"),
                         [(None, 0, "[]", "[]")])

    def test_unpaired_and_other_action_are_counted_not_stored(self):
        unpaired = self.folder("a", [], [dn_share(2, [share_entry("r1")], 2)])
        other = self.folder("b", [up_share(5, 6, 12, 2)], [dn_share(2, [share_entry("r2")], 2)])
        c = self.run_h(unpaired, other)
        self.assertEqual((c["share_unpaired"], c["share_other_action"], c["share_new"]), (1, 1, 0))
        self.assertEqual(self.n("share_lineups"), 0)

    def test_topx_and_query_by_uids_replies_are_stored(self):
        d = self.folder("t", [up_share(1, 6, 12, 2)], [dn_share(1, [share_entry("r1")], 2)])
        self.run_h(d)
        self.assertEqual(self.one("SELECT type, id, record_id FROM share_lineups"), [(6, 12, "r1")])
        # queryByUIDs replies pair with a queryByUIDs request; the test pool has no such request, so it is unpaired
        c = self.run_h(self.folder("u", [], [dn_share(6, [share_entry("r2")], 2)]))
        self.assertEqual((c["share_unpaired"], self.n("share_lineups")), (1, 1))

    def test_own_share_replies_are_other(self):
        d = self.folder("o", [up_share(5, 6, 12, 2)], [dn_share(5, [share_entry("r1")], 2)])
        c = self.run_h(d)
        self.assertEqual((c["other"], self.n("share_lineups"), c["share_replies"]), ({"queryHistory": 1}, 0, {}))
        s = codec.encode_reply("1116/3", cls("msg.SelfShareLineup")(type=6, id=12).SerializeToString(), 3, 3, 1)
        c = self.run_h(self.folder("o2", [], [s]))
        self.assertEqual(c["other"], {"share": 1})

    def test_sightings_per_reply_and_one_row_per_entry(self):
        a = self.share_folder("a", [share_entry("r1")], 10)
        b = self.share_folder("b", [share_entry("r1")], 20)
        c = self.run_h(a, b)
        self.assertEqual((self.n("share_lineups"), self.n("share_sightings"), c["share_sightings_new"]), (1, 2, 2))

    def test_stats_outcome_line_and_by_type(self):
        d = self.share_folder("a", [share_entry("r1", 9, 300), share_entry("r2", 9, 200), share_entry("r1", 4, 10)])
        e = self.folder("b", [up_share(2, 1, 5, 2)], [dn_share(2, [share_entry("r2", 1, 5, uid=1)], 2)])
        f = self.folder("c", [up_share(2, 6, 12, 2)], [dn_share(2, [share_entry("r3", 1, 5), share_entry("r4", 8, 5)], 2)])
        g = self.folder("g", [up_query("r1", 2)], [dn_query(record("r1"), 2)])
        self.run_h(d, e, f, g)
        st = records.stats(self.store)
        self.assertEqual(records.share_lines(st["share"]),
                         ["share lineups: 6 entries seen, 4 distinct record ids, 1 of 4 stored as records; "
                          "lists sorted by (param, damage): 2 of 3",
                          "share type 1: 1 entries seen, 1 distinct, 1 record ids",
                          "share type 6: 5 entries seen, 5 distinct, 4 record ids"])
        self.assertEqual((st["share_lineups"], st["share_sightings"]), (6, 6))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            records._print(st)
        self.assertIn("share lineups: 6 entries seen", buf.getvalue())

    def test_one_entry_list_is_sorted_and_empty_store_prints_zeros(self):
        self.run_h(self.share_folder("a", [share_entry("r1")]))
        self.assertEqual(records.stats(self.store)["share"]["sorted"], 1)
        z = records.stats(None)["share"]
        self.assertEqual(records.share_lines(z),
                         ["share lineups: 0 entries seen, 0 distinct record ids, 0 of 0 stored as records; "
                          "lists sorted by (param, damage): 0 of 0"])

    def test_btrecord_paths_unchanged(self):
        c = self.run_h(Harvest.basic(self))
        self.assertEqual((c["records_new"], c["lineups_new"], c["share_new"]), (1, 2, 0))
        self.assertEqual(records.stats(self.store)["by_mode"][17]["n"], 1)


class Fit(unittest.TestCase):
    # a 5-wide row grid: squares 1-5 on y=0 (x 1-5), 6-10 on y=1 (x 1-5); free = 1-5 and 7-10 (6 is a pet square)
    CELLS = {i: (i, 0) for i in range(1, 6)} | {i: (i - 5, 1) for i in range(6, 11)}
    FREE = [1, 2, 3, 4, 5, 7, 8, 9, 10]

    def tpl(self, subs=()):
        """`subs`: heroes (one unit of tid 99 each) or (hero, tid) pairs, units in the order given (OPT-58)."""
        out = {}
        for s in subs:
            h, tid = s if isinstance(s, tuple) else (s, 99)
            out.setdefault(h, []).append({"slotID": 9, "unitKey": {"subordinate": {"tid": tid}}})
        return {"hero_slots": [1, 2, 3, 4, 5], "subs": out, "pet_start": None}

    def fit(self, units, subs=(), free=None, owned=None, pets=()):
        owned = {u[1] for u in units if u[0] == "hero"} if owned is None else owned
        return records.fit(units, self.tpl(subs), self.FREE if free is None else free, self.CELLS, owned, pets)

    def hs(self, *sq):
        return [["hero", 10 + i, s, None] for i, s in enumerate(sq)]

    def test_five_heroes(self):
        r = self.fit(self.hs(5, 4, 3, 2, 1))
        self.assertEqual((r["case"], r["team"], r["slots"], r["moved"]), ("ok", (10, 11, 12, 13, 14), (5, 4, 3, 2, 1), 0))

    def test_hero_with_sub_last(self):
        r = self.fit(self.hs(1, 2, 3, 4, 5) + [["sub", 99, 7, 10]], subs=[10])
        self.assertEqual((r["case"], r["slots"]), ("ok", (1, 2, 3, 4, 5, 7)))

    def test_two_units_of_a_hero_by_tid(self):  # OPT-58
        both = self.hs(1, 2, 3, 4, 5) + [["sub", 101, 7, 10], ["sub", 102, 8, 10]]
        r = self.fit(both, subs=[(10, 101), (10, 102)])
        self.assertEqual((r["case"], r["slots"], r["ignored_subs"]), ("ok", (1, 2, 3, 4, 5, 7, 8), 0))
        swapped = self.hs(1, 2, 3, 4, 5) + [["sub", 102, 8, 10], ["sub", 101, 7, 10]]
        self.assertEqual(self.fit(swapped, subs=[(10, 101), (10, 102)])["slots"], (1, 2, 3, 4, 5, 7, 8))  # each its own
        only_a = self.hs(1, 2, 3, 4, 5) + [["sub", 101, 7, 10]]
        r = self.fit(only_a, subs=[(10, 101), (10, 102)], free=self.ALL)
        self.assertEqual((r["case"], r["slots"]), ("ok", (1, 2, 3, 4, 5, 7, 6)))  # B: the lowest free square not taken
        self.assertEqual(self.fit(self.hs(1, 2, 3, 4, 5) + [["sub", 103, 7, 10]], subs=[(10, 101)])["ignored_subs"], 1)
        twice = self.hs(1, 2, 3, 4, 5) + [["sub", 101, 7, 10], ["sub", 101, 8, 10]]
        r = self.fit(twice, subs=[(10, 101)])
        self.assertEqual((r["slots"], r["ignored_subs"]), ((1, 2, 3, 4, 5, 7), 0))  # the first, uncounted
        pet_sub = self.hs(1, 2) + [["pet", 50, 6, None], ["sub", 51, 7, None]]
        self.assertEqual(self.fit(pet_sub, free=self.ALL, pets=(60, 61))["slots"], (1, 2, 6, 7))  # as today

    def test_template_sub_formation_lacks(self):
        r = self.fit(self.hs(1, 2), subs=[11])
        self.assertEqual((r["case"], r["slots"]), ("ok", (1, 2, 3)))  # lowest free square not taken

    def test_formation_sub_template_lacks(self):
        r = self.fit(self.hs(1, 2) + [["sub", 99, 7, 10]])
        self.assertEqual((r["case"], r["slots"], r["ignored_subs"]), ("ok", (1, 2), 1))

    def test_sub_of_pet_dropped(self):
        r = self.fit(self.hs(1, 2) + [["pet", 5, 7, None], ["sub", 99, 8, None]])
        self.assertEqual((r["case"], r["slots"], r["ignored_subs"]), ("ok", (1, 2), 0))

    def test_pet_square_tie_by_free_order(self):
        r = self.fit(self.hs(6, 2))
        d = {f: records._hex(self.CELLS, 6, f) for f in self.FREE}
        best = min(d.values())
        first = next(f for f in self.FREE if d[f] == best and f not in (2,))
        self.assertEqual((r["case"], r["slots"], r["moved"]), ("ok", (first, 2), 1))
        self.assertGreater(sum(1 for f in self.FREE if d[f] == best and f != 2), 1)  # a real tie

    def test_two_pet_squares_differ(self):
        free = [1, 2, 3, 4, 5, 7, 8, 9, 10]
        r = self.fit(self.hs(6, 6), free=free)
        self.assertEqual((r["case"], r["moved"]), ("ok", 2))
        self.assertEqual(len(set(r["slots"])), 2)

    def test_no_free_square_left(self):
        r = self.fit(self.hs(6, 1), free=[1])
        self.assertEqual(r["case"], "bad_squares")

    def test_two_heroes_one_square(self):
        r = self.fit(self.hs(1, 1))  # both on a free square: check_slots (rule 8) sees the duplicate
        self.assertEqual(r["case"], "bad_squares")

    def test_square_0_and_14(self):
        self.assertEqual(self.fit(self.hs(0, 1))["case"], "bad_squares")
        self.assertEqual(self.fit(self.hs(14, 1))["case"], "bad_squares")

    def test_rejects(self):
        self.assertEqual(self.fit(self.hs(1, 2), owned={10})["case"], "unowned")
        self.assertEqual(self.fit(self.hs(1, 2, 3, 4, 5, 7))["case"], "too_many")
        self.assertEqual(self.fit([["pet", 5, 7, None]])["case"], "bad_units")
        self.assertEqual(self.fit(self.hs(1, 2) + [["hero", 10, 3, None]])["case"], "bad_units")
        self.assertEqual(self.fit(self.hs(1, 2) + [["other", 0, 3, None]])["case"], "bad_units")
        self.assertEqual(self.fit([])["case"], "bad_units")

    def test_three_heroes(self):
        r = self.fit(self.hs(3, 2, 1))
        self.assertEqual((r["case"], r["slots"]), ("ok", (3, 2, 1)))

    def test_unowned_beats_too_many(self):
        self.assertEqual(self.fit(self.hs(1, 2, 3, 4, 5, 7), owned=set())["case"], "unowned")

    def test_hero_onto_own_pet_square(self):
        # the formation's pet stood on 7, which is free here; the hero on pet square 6 may move there
        r = self.fit(self.hs(6) + [["pet", 5, 7, None]], free=[7, 8])
        self.assertEqual((r["case"], r["slots"]), ("ok", (7,)))

    def test_free_is_all_cells_moves_nothing(self):
        r = self.fit(self.hs(6, 1), free=sorted(self.CELLS))
        self.assertEqual((r["case"], r["slots"], r["moved"]), ("ok", (6, 1), 0))

    def test_pure_and_repeatable(self):
        units = self.hs(6, 6) + [["sub", 99, 7, 10]]
        tpl, free = self.tpl([10]), list(self.FREE)
        before = copy.deepcopy((units, tpl, free))
        a = records.fit(units, tpl, free, self.CELLS, {10, 11})
        b = records.fit(units, tpl, free, self.CELLS, {10, 11})
        self.assertEqual(a, b)
        self.assertEqual(before, (units, tpl, free))

    # OPT-27: the team's pets; free = every square (no reserved ones)
    ALL = list(range(1, 11))

    def test_pets_keep_squares(self):
        r = self.fit(self.hs(1, 2) + [["pet", 50, 6, None], ["sub", 51, 7, None]], free=self.ALL, pets=(60, 61))
        self.assertEqual((r["case"], r["slots"], r["moved"], r["ignored_subs"]), ("ok", (1, 2, 6, 7), 0, 0))

    def test_pet_matched_by_role_not_tid(self):
        r = self.fit(self.hs(1) + [["pet", 999, 8, None]], free=self.ALL, pets=(60,))
        self.assertEqual((r["case"], r["slots"]), ("ok", (1, 8)))

    def test_pet_sub_ignored_with_one_pet(self):
        r = self.fit(self.hs(1) + [["pet", 50, 6, None], ["sub", 51, 7, None]], free=self.ALL, pets=(60,))
        self.assertEqual((r["case"], r["slots"], r["ignored_subs"]), ("ok", (1, 6), 0))

    def test_no_pet_in_formation_takes_lowest_free_pet_first(self):
        r = self.fit(self.hs(1, 3), free=self.ALL, pets=(60, 61))
        self.assertEqual((r["case"], r["slots"]), ("ok", (1, 3, 2, 4)))

    def test_no_pets_drops_formation_pets(self):
        r = self.fit(self.hs(6, 1) + [["pet", 50, 6, None], ["sub", 51, 7, None]], free=self.ALL)
        self.assertEqual((r["case"], r["slots"], r["ignored_subs"]), ("ok", (6, 1), 0))

    def test_hero_and_pet_on_one_square(self):
        r = self.fit(self.hs(1) + [["pet", 50, 1, None]], free=self.ALL, pets=(60,))
        self.assertEqual(r["case"], "bad_squares")

    def test_two_pet_units_first_wins(self):
        r = self.fit(self.hs(1) + [["pet", 50, 6, None], ["pet", 52, 7, None]], free=self.ALL, pets=(60,))
        self.assertEqual(r["slots"], (1, 6))

    def test_too_few_free_squares_for_pets(self):
        self.assertEqual(self.fit(self.hs(1, 2), free=[1, 2, 3], pets=(60, 61))["case"], "bad_squares")

    def test_pets_with_hero_subordinate(self):
        r = self.fit(self.hs(1, 2) + [["sub", 99, 7, 10], ["pet", 50, 6, None]], subs=[10], free=self.ALL, pets=(60,))
        self.assertEqual((r["case"], r["slots"]), ("ok", (1, 2, 7, 6)))

    def test_pets_do_not_mutate(self):
        units = self.hs(1, 2) + [["pet", 50, 6, None], ["sub", 51, 7, None]]
        before = copy.deepcopy(units)
        a = self.fit(units, free=self.ALL, pets=(60, 61))
        self.assertEqual(a, self.fit(units, free=self.ALL, pets=(60, 61)))
        self.assertEqual(before, units)


class Cli(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ)  # main sets GAMELAB_WORK_DIR and the history folder
        p.start()
        self.addCleanup(p.stop)

    def test_stats_and_main(self):
        d = self.folder("c", [up_query("r1", 2), up_recommend(7, 3)],
                        [dn_query(record("r1"), 2), dn_recommend([entry("b1"), entry("b2")], 3)])
        self.run_h(d)
        s = records.stats(self.store)
        self.assertEqual((s["records"], s["lineups"], s["record_sightings"], s["record_meta"]), (1, 2, 3, 0))
        self.assertEqual((s["sightings_by_kind"], s["formations_per_group"], s["checks_by_verdict"]),
                         ({"lineup": 2, "record": 1}, [2], {}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(records.main(["--dir", str(self.root / "history"), "stats"]), 0)
        self.assertIn("records: 1", buf.getvalue())
        self.assertNotIn("r1", json.dumps(buf.getvalue().split()))  # no record id in the output

    def test_read_commands_on_a_new_dir_create_nothing(self):
        new = self.root / "new"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(records.main(["--dir", str(new), "stats"]), 0)
        self.assertIn("records: 0", buf.getvalue())
        from gamelab.sim import host
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool", return_value=POOL):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(records.main(["--dir", str(new), "check"]), 0)
        self.assertIn("checked: 0", buf.getvalue())
        self.assertFalse(new.exists())

    def test_dir_inside_repo_exits(self):
        from gamelab.paths import REPO_ROOT
        with self.assertRaises(SystemExit):
            records.main(["--dir", str(REPO_ROOT / "tmp-records"), "stats"])


CELLS13 = {i: (i, 0) for i in range(1, 14)}
FREE13 = [i for i in range(1, 14) if i != 7]
TEAM_SQ = (8, 10, 4, 5, 12)


def hero_units(*heroes):
    return [["hero", h, s, None] for h, s in zip(heroes, TEAM_SQ)]


def put_lineup(db, bt_id, grp, units, teams=1):
    db.execute("INSERT INTO lineups (bt_id, grp, create_ts, control, win_count, total_count, teams, units, artifact_id)"
               " VALUES (?,?,?,?,?,?,?,?,?)",
               (bt_id, grp, 5, 2, 3, 4, teams, history.canon(units), None))


def put_record(db, rid, grp, units, teams=1):
    db.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (rid, 99, 100, 1, 17, grp, 3, 4, teams, 0, history.canon(units), None, 1, 5, 30, "x"))


class Formations(Base):
    def test_one_row_per_id_record_wins_and_order(self):
        db = self.store.db
        put_lineup(db, "b", 9, hero_units(1, 2, 3, 4, 5))
        put_lineup(db, "a", 9, hero_units(1, 2, 3, 4, 5))
        put_lineup(db, "z", 3, hero_units(1, 2, 3, 4, 5), teams=2)
        put_record(db, "a", 9, hero_units(1, 2, 3, 4, 5))
        put_record(db, "r", 9, hero_units(2, 3, 4, 5, 6))
        got = records.formations(self.store)
        self.assertEqual([(f[0], f[1], f[2], f[3]) for f in got],
                         [("z", "list", 3, 2), ("a", "record", 9, 1), ("b", "list", 9, 1), ("r", "record", 9, 1)])
        self.assertEqual(got[1][4], hero_units(1, 2, 3, 4, 5))
        self.assertEqual(got, records.formations(self.store))
        self.assertEqual([f[0] for f in records.formations(self.store, groups=[3])], ["z"])
        self.assertEqual(records.formations(self.store, groups=[]), [])


class PlayFormations(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(lineup._W, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.tpl = {"hero_slots": list(TEAM_SQ), "subs": {}, "pet_start": None}

    def forms(self):
        ok = hero_units(1, 2, 3, 4, 5)
        return [("a", "record", 9, 1, ok), ("b", "list", 9, 1, ok), ("c", "list", 9, 2, ok),
                ("d", "list", 9, 1, hero_units(1, 2, 3, 4, 99)), ("e", "list", 9, 1, [["pet", 5, 1, None]])]

    def test_counts_and_cases(self):
        seen = []

        def play(task):
            seen.append(task)
            n = len(seen)
            return (task[0], task[3], task[4], None if n == 3 else (1 if n % 2 else 2), 0 if n == 3 else 10 * n)
        out = records.play_formations(5, 9, 3, self.forms(), self.tpl, FREE13, CELLS13, set(range(1, 6)), [7, 8, 9], play)
        self.assertEqual([(r[0], r[1], r[2]["case"]) for r in out],
                         [("a", "record", "ok"), ("b", "list", "ok"), ("c", "list", "multi_team"),
                          ("d", "list", "unowned"), ("e", "list", "bad_units")])
        self.assertEqual([r[3:] for r in out], [(1, 1, 30), (1, 0, 150), (0, 0, 0), (0, 0, 0), (0, 0, 0)])
        self.assertEqual(len(seen), 6)  # only the two ok formations, three seeds each
        self.assertEqual(seen[0], (5, 9, 3, (1, 2, 3, 4, 5), 7, None, TEAM_SQ))
        self.assertEqual(sum(1 for _ in out), len(self.forms()))

    def test_pets_of_reaches_fit_and_play(self):
        seen, asked = [], []

        def play(task):
            seen.append(task)
            return (task[0], task[3], task[4], 1, 1)

        def pets_of(team):
            asked.append(team)
            return (60, 61)
        forms = [("a", "record", 9, 1, hero_units(1, 2, 3, 4, 5) + [["pet", 50, 1, None], ["sub", 51, 2, None]]),
                 ("d", "list", 9, 1, hero_units(1, 2, 3, 4, 99))]
        out = records.play_formations(5, 9, 3, forms, self.tpl, list(range(1, 14)), CELLS13, set(range(1, 6)), [7],
                                      play, pets_of)
        self.assertEqual(asked, [(1, 2, 3, 4, 5)])  # not asked for the unowned team
        self.assertEqual(out[0][2]["slots"][-2:], (1, 2))
        self.assertEqual(seen[0][6][-2:], (1, 2))
        self.assertEqual(out[1][2]["case"], "unowned")

    def test_site_and_record_id_reach_the_spool(self):
        with tempfile.TemporaryDirectory() as t:
            hist = Path(t) / "history"
            lineup._W.update(lua=tlh.FakeLua(), host=tlh.FakeHost(), data=tlh.make_data(), hero=tlh.Hero,
                             team=tlh.make_team(), roster={x: tlh.Hero(tid=x, level=3).SerializeToString()
                                                           for x in range(1, 8)},
                             look=None, ults="backstage", site="team", log=None)
            self.addCleanup(lineup._close_log)
            lineup._open_log({"dir": str(hist), "run_id": "ab12", "source": "transfer"})
            tpl = lineup._W["team"]
            out = records.play_formations(1, 1, 2, self.forms()[:2], tpl, FREE13, CELLS13, set(range(1, 6)), [7, 8])
            self.assertEqual([r[3] for r in out], [2, 2])  # both seeds won by the fake host
            self.assertEqual(lineup._W["site"], "team")  # restored
            lineup._close_log()
            lines = [json.loads(x) for f in sorted((hist / "spool").glob("*.jsonl"))
                     for x in f.read_text(encoding="utf-8").splitlines()]
            b = [x for x in lines if x["k"] == "battle"]
            self.assertEqual([(x["source"], x["site"], x["record_id"]) for x in b],
                             [("transfer", "transfer", "a")] * 2 + [("transfer", "transfer", "b")] * 2)


class FakeWorld:
    roster = {x: tlh.Hero(tid=x, level=3).SerializeToString() for x in range(1, 8)}
    owned = {x: 3 for x in range(1, 8)}
    ults = "backstage"

    def __init__(self, smap):
        self.smap = smap

    def stage(self, row, forms):
        return {"tpl": tlh.make_team(), "cells": CELLS13, "free": FREE13, "data": tlh.make_data().SerializeToString(),
                "seeds": [7, 8], "meta": dict}


class TransferCli(Base):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.dict(os.environ), mock.patch.dict(lineup._W, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.hist = self.root / "history"
        put_lineup(self.store.db, "b1", 7, hero_units(1, 2, 3, 4, 5))
        put_record(self.store.db, "r1", 7, hero_units(2, 3, 4, 5, 6))
        put_lineup(self.store.db, "b2", 8, hero_units(1, 2, 3, 4, 5))
        self.store.close()
        self.world = FakeWorld({7: [(101, 2, 3, 1)], 8: [(102, 2, 3, 2)]})

    def fake_init(self, work, data, team, roster, ults, log):
        lineup._W.clear()
        lineup._W.update(lua=tlh.FakeLua(), host=tlh.FakeHost(), data=tlh.make_data(), hero=tlh.Hero, team=team,
                         roster=roster, look=None, ults=ults, site="team", log=None)
        if log:
            lineup._open_log(log)

    def go(self, *a, hist=None):
        out = io.StringIO()
        with mock.patch.object(records, "_setup", lambda args: self.world), \
                mock.patch.object(lineup, "_init", self.fake_init), contextlib.redirect_stdout(out):
            rc = records.main(["--dir", str(hist or self.hist), "transfer", *a])
        self.assertEqual(rc, 0)
        return out.getvalue()

    def db(self, path=None):
        import sqlite3
        return sqlite3.connect(str(path or self.hist / "battles.db"))

    def test_run_prints_counts_and_logs(self):
        out = self.go()
        self.assertIn("formations: 3; cases: no_stage 1, ok 2", out)
        self.assertIn("played: record 1 (moved 0), list 1 (moved 0)", out)
        self.assertIn("stage 101: played 2, at least 1 win 2, all won 2", out)  # the fake host wins every seed
        n = self.db().execute("SELECT COUNT(*) FROM sightings WHERE source='transfer' AND site='transfer'").fetchone()[0]
        self.assertEqual(n, 4)

    def test_history_off_writes_nothing(self):
        before = self.db().execute("SELECT COUNT(*) FROM battles").fetchone()[0]
        self.go("--history", "off")
        self.assertFalse((self.hist / "spool").exists())
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM battles").fetchone()[0], before)

    def test_dir_gets_the_battles_and_nothing_else_does(self):
        other = self.root / "other"
        os.environ[history.HISTORY_ENV] = str(other)
        self.go()
        self.assertFalse(other.exists())
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["history"])
        self.assertGreater(self.db().execute("SELECT COUNT(*) FROM battles").fetchone()[0], 0)

    def test_history_off_on_a_new_dir_creates_nothing(self):
        new = self.root / "fresh"
        out = self.go("--history", "off", hist=new)
        self.assertIn("formations: 0", out)
        self.assertFalse(new.exists())

    def test_stage_without_formations_plays_nothing(self):
        out = self.go("--stage", "555")
        self.assertIn("formations: 0", out)
        self.assertIn("played: record 0 (moved 0), list 0 (moved 0)", out)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM battles").fetchone()[0], 0)

    def test_two_field_group_is_no_stage(self):
        out = self.go("--stage", "102")
        self.assertIn("formations: 1; cases: no_stage 1", out)
        self.assertIn("played: record 0", out)

    def test_empty_store_and_seeds(self):
        e = self.root / "empty"
        with mock.patch.object(records, "_setup", side_effect=AssertionError("no setup for an empty store")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(records.main(["--dir", str(e), "transfer"]), 0)
        self.assertIn("formations: 0; cases: none", out.getvalue())
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            records.main(["--dir", str(e), "transfer", "--seeds", "0"])

    def test_stage_map_and_single_field(self):
        rows = {i: dict(enumerate(r, 1)) for i, r in enumerate([(11, 7, 2, 3, 1), (12, 7, 2, 3, 1), (13, 8, 2, 3, 2)], 1)}

        class Lua:
            def eval(self, code):
                return lambda: rows
        m = records.stage_map(Lua())
        self.assertEqual(m, {7: [(11, 2, 3, 1), (12, 2, 3, 1)], 8: [(13, 2, 3, 2)]})
        self.assertEqual(records.single_field(m[7]), m[7])
        self.assertEqual(records.single_field(m[8]), [])
        self.assertEqual(records.single_field(None), [])


class Check(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)

    def load(self, *recs):
        ups = [up_query(r.id, 2 + i) for i, r in enumerate(recs)]
        dns = [dn_query(r, 2 + i) for i, r in enumerate(recs)]
        self.run_h(self.folder("c", ups, dns))

    def play_as(self, result=1, damage=5, secs=30, rd=(0, 0), version=7, log=None):
        def play(m):
            if log is not None:
                log.append(m)
            return {"result": result, "damage": damage, "battleSecs": secs, "btSvrVersion": version,
                    "rounds": [{"result": rd[0], "damage": rd[1]}] * 2}
        return play

    def go(self, play, rerun=False, digest="d", pack="p", versions=None):
        return records.check(self.store, cls("msg.BtRecord"), cls("msg.BtMsg"), play, digest, pack, rerun, versions)

    def verdicts(self):
        return {r[0]: r[1:] for r in self.store.db.execute(
            "SELECT record_id, verdict, same_version, max_version, error FROM record_checks")}

    def test_verdict_of(self):
        want = (1, 5, 30, [(0, 0)])
        self.assertEqual(records.verdict_of(None, want, True), "error")
        self.assertEqual(records.verdict_of(want, want, True), "exact")
        self.assertEqual(records.verdict_of((1, 6, 30, [(0, 0)]), want, True), "winner")
        self.assertEqual(records.verdict_of((2, 5, 30, [(0, 0)]), want, True), "no")
        self.assertEqual(records.verdict_of((2, 5, 30, [(0, 0)]), want, False), "unverifiable")
        self.assertEqual(records.verdict_of(want, want, False), "exact")  # exact on another version stays exact
        self.assertEqual(records.verdict_of((1, 5, 30, [(1, 3)]), want, True), "winner")  # equal totals, other round

    def test_rows_exact_winner_and_round_mismatch(self):
        self.load(record("a"), record("b"))
        self.go(self.play_as(rd=(0, 0)))
        self.assertEqual({v[0] for v in self.verdicts().values()}, {"exact"})
        self.store.db.execute("DELETE FROM record_checks")
        self.go(self.play_as(rd=(1, 2)))  # rounds differ though the totals are equal
        self.assertEqual({v[0] for v in self.verdicts().values()}, {"winner"})
        row = self.store.db.execute("SELECT engine_version, result, damage, battle_secs FROM record_checks").fetchone()
        self.assertEqual(tuple(row), (7, 1, 5, 30))

    def test_a_record_of_the_hotfix_files_version_plays_with_it_under_its_own_hash(self):
        self.load(record("a", version=100), record("b", version=90), record("c", version=100))
        pack, modes = records.hotfix.Versions(90, "with", "plain"), []

        def play(m, *mode):
            modes.append(mode)
            return self.play_as()(m)
        self.go(play, pack="plain")  # before the file was adopted
        self.assertEqual(modes, [()] * 3)
        c = self.go(play, pack=pack)
        self.assertEqual((c["checked"], c["already"], modes[3:]), (1, 2, [("auto",)]))
        rows = self.store.db.execute("SELECT record_id, pack_hash FROM record_checks ORDER BY 1, 2").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("a", "plain"), ("b", "plain"), ("b", "with"), ("c", "plain")])
        self.assertEqual(self.go(play, pack=pack)["checked"], 0)
        self.assertEqual(records.check_summary(self.store, "d", pack)["verdicts"]["exact"], 3)
        self.assertEqual(records.by_mode(self.store, "d", pack)[17]["checked"], 3)

    def test_message_is_the_records_battle(self):
        self.load(record("a"))
        log = []
        self.go(self.play_as(log=log))
        self.assertEqual(len(log), 1)
        self.assertEqual((log[0].data.groupID, len(log[0].input.rounds)), (7, 2))

    def test_raise_is_error_and_next_is_checked(self):
        self.load(record("a"), record("b"))
        calls = []

        def play(m):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("x" * 600)
            return self.play_as()(m)
        c = self.go(play)
        self.assertEqual((c["checked"], len(calls)), (2, 2))
        v = self.verdicts()
        self.assertEqual(sorted(x[0] for x in v.values()), ["error", "exact"])
        err = [x[3] for x in v.values() if x[0] == "error"][0]
        self.assertEqual(len(err), 500)

    def test_second_run_and_rerun(self):
        self.load(record("a"), record("b"))
        self.assertEqual(self.go(self.play_as())["checked"], 2)
        c = self.go(self.play_as())
        self.assertEqual((c["checked"], c["already"], c["records"]), (0, 2, 2))
        c = self.go(self.play_as(result=2), rerun=True)
        self.assertEqual((c["checked"], self.n("record_checks")), (2, 2))
        self.assertEqual({v[0] for v in self.verdicts().values()}, {"no"})

    def test_row_made_against_an_older_max_is_checked_again(self):
        self.load(record("a", version=100))
        self.go(self.play_as(result=2))
        self.assertEqual(self.verdicts()["a"][:3], ("no", 1, 100))
        self.assertEqual(self.go(self.play_as(result=2))["stale"], 0)
        self.run_h(self.folder("n", [], [dn_own(record("own", version=200), 9)]))  # a later harvest raises the max
        c = self.go(self.play_as(result=2))
        self.assertEqual((c["checked"], c["stale"], c["already"]), (1, 1, 0))
        self.assertEqual(self.verdicts()["a"][:3], ("unverifiable", 0, 200))
        self.assertEqual(self.n("record_checks"), 1)
        c = self.go(self.play_as(result=2))
        self.assertEqual((c["checked"], c["stale"], c["already"]), (0, 0, 1))

    def test_other_digest_adds_rows(self):
        self.load(record("a"))
        self.go(self.play_as(), digest="d1")
        self.assertEqual(self.go(self.play_as(), digest="d2")["checked"], 1)
        self.assertEqual(self.go(self.play_as(), digest="d2", pack="q")["checked"], 1)
        self.assertEqual(self.n("record_checks"), 3)

    def test_same_version_from_meta_and_fallback(self):
        self.load(record("a", version=100), record("b", version=90))
        self.go(self.play_as(result=2))
        v = self.verdicts()
        self.assertEqual((v["a"][:2], v["b"][:2]), (("no", 1), ("unverifiable", 0)))
        self.store.db.execute("DELETE FROM record_meta")
        self.store.db.execute("DELETE FROM record_checks")
        self.go(self.play_as(result=2))
        self.assertEqual(self.verdicts()["a"][:3], ("no", 1, 100))
        self.store.db.execute("INSERT INTO record_meta VALUES ('max_bt_version', 95)")
        self.store.db.execute("DELETE FROM record_checks")
        self.go(self.play_as(result=2))
        self.assertEqual({k: v[:3] for k, v in self.verdicts().items()},
                         {"a": ("unverifiable", 0, 95), "b": ("unverifiable", 0, 95)})

    def modes_store(self):
        self.load(record("a", mode=17), record("b", mode=17, version=90), record("c", mode=96), record("d", mode=20))

    def test_by_mode_rows_and_a_mode_with_no_check_row(self):
        self.modes_store()
        before = records.stats(self.store, "d", "p")["by_mode"]
        self.assertEqual(records.mode_lines(before), ["mode 17: not checked 2", "mode 20: not checked 1",
                                                       "mode 96: not checked 1"])
        self.go(self.play_as(result=2), versions={100})  # checks a, c, d only
        lines = records.mode_lines(records.stats(self.store, "d", "p")["by_mode"])
        self.assertEqual(lines, ["mode 17: exact 0, winner 0, no 1, unverifiable 0, error 0; sum 1; not checked 1",
                                 "mode 20: exact 0, winner 0, no 1, unverifiable 0, error 0; sum 1",
                                 "mode 96: exact 0, winner 0, no 1, unverifiable 0, error 0; sum 1"])
        self.assertEqual(records.mode_lines(records.stats(self.store, "other", "p")["by_mode"])[0],
                         "mode 17: not checked 2")

    def test_by_mode_follows_bt_version(self):
        self.modes_store()
        self.go(self.play_as())
        s = records.check_summary(self.store, "d", "p", {90})
        self.assertEqual(records.mode_lines(s["by_mode"]),
                         ["mode 17: exact 1, winner 0, no 0, unverifiable 0, error 0; sum 1"])
        s = records.check_summary(self.store, "d", "p")
        self.assertEqual([r["checked"] for r in s["by_mode"].values()], [2, 1, 1])
        self.assertEqual(list(s["by_mode"]), [17, 20, 96])

    def test_by_mode_printed_by_the_check_summary_and_stats(self):
        self.modes_store()
        self.go(self.play_as())
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            records._print_check({"records": 4, "checked": 4, "already": 0, "stale": 0},
                                 records.check_summary(self.store, "d", "p"))
        self.assertIn("mode 96: exact 1, winner 0, no 0, unverifiable 0, error 0; sum 1", buf.getvalue())
        self.assertNotIn('"c"', buf.getvalue())

    def test_empty_store_prints_no_mode_row(self):
        self.assertEqual(records.stats(self.store, "d", "p")["by_mode"], {})
        self.assertEqual(records.check_summary(self.store, "d", "p")["by_mode"], {})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            records._print(records.stats(self.store))
            records._print_check({"records": 0, "checked": 0, "already": 0, "stale": 0},
                                 records.check_summary(self.store, "d", "p"))
        self.assertNotIn("mode ", buf.getvalue())

    def test_store_made_by_earlier_code_opens_unchanged(self):
        self.modes_store()
        self.store.db.execute("DROP TABLE record_checks")
        self.store.close()
        old = records.open_store(self.root / "history")  # the same file, reopened: the schema is rebuilt, nothing else is touched
        self.addCleanup(old.close)
        self.assertEqual(old.db.execute("SELECT COUNT(*) FROM records").fetchone()[0], 4)
        self.assertEqual(records.mode_lines(records.stats(old, "d", "p")["by_mode"])[0], "mode 17: not checked 2")

    def test_empty_store_prints_zeros(self):
        self.assertEqual(self.go(self.play_as()), {"records": 0, "checked": 0, "already": 0, "stale": 0})
        s = records.check_summary(self.store, "d", "p")
        self.assertEqual(sum(s["verdicts"].values()), 0)

    def test_summary_by_flags(self):
        self.load(record("a"), record("b", version=90))
        self.go(self.play_as(result=2))
        s = records.check_summary(self.store, "d", "p")
        self.assertEqual(s["by_same_version"], {0: {"unverifiable": 1}, 1: {"no": 1}})
        self.assertEqual(s["by_backstage"], {1: {"no": 1, "unverifiable": 1}})
        self.assertEqual(s["verdicts"]["no"], 1)

    def test_cli_prints_counts_only(self):
        self.load(record("a"))
        from gamelab.sim import host
        pool = POOL
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool", return_value=pool), \
                mock.patch.object(host, "new_runtime", return_value=object()), mock.patch.object(host, "load"), \
                mock.patch.object(host, "lua_shape", side_effect=lambda m: m), \
                mock.patch.object(host, "run", side_effect=lambda lua, m: self.play_as()(m)), \
                mock.patch.object(history, "engine_digest", return_value="d"), \
                mock.patch.object(records.hotfix, "versions", return_value=records.of_pack("p")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(records.main(["--dir", str(self.root / "history"), "check"]), 0)
            out = buf.getvalue()
            self.assertIn("checked: 1", out)
            self.assertIn("exact: 1", out)
            self.assertIn("sum: 1", out)
            self.assertNotIn("'a'", out)  # no record id
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                records.main(["--dir", str(self.root / "history"), "check"])
            self.assertIn("checked: 0", buf.getvalue())
            self.assertIn("already: 1", buf.getvalue())

    def three(self):
        self.load(record("a", version=100), record("b", version=90), record("c", version=100))

    def test_version_filter_plays_and_writes_only_the_selected(self):
        self.three()
        log = []
        c = self.go(self.play_as(log=log), versions={90})
        self.assertEqual((c["records"], c["checked"], c["already"], c["stale"]), (1, 1, 0, 0))
        self.assertEqual((len(log), sorted(self.verdicts())), (1, ["b"]))

    def test_filter_leaves_other_versions_rows_and_summary_alone(self):
        self.three()
        self.go(self.play_as())
        before = {k: v for k, v in self.verdicts().items()}
        self.go(self.play_as(result=2), rerun=True, versions={90})
        after = self.verdicts()
        self.assertEqual((after["a"], after["c"]), (before["a"], before["c"]))
        self.assertNotEqual(after["b"], before["b"])
        s = records.check_summary(self.store, "d", "p", {90})
        self.assertEqual((sum(s["verdicts"].values()), s["verdicts"]["unverifiable"]), (1, 1))
        self.assertEqual(s["by_same_version"], {0: {"unverifiable": 1}})
        s = records.check_summary(self.store, "d", "p", {100})
        self.assertEqual((sum(s["verdicts"].values()), s["verdicts"]["exact"]), (2, 2))
        self.assertEqual(sum(records.check_summary(self.store, "d", "p")["verdicts"].values()), 3)

    def test_filter_with_rerun_replays_only_the_selected(self):
        self.three()
        self.go(self.play_as())
        log = []
        c = self.go(self.play_as(log=log), rerun=True, versions={100})
        self.assertEqual((len(log), c["records"], c["checked"], c["already"]), (2, 2, 2, 0))

    def test_filter_second_run_is_already(self):
        self.three()
        self.assertEqual(self.go(self.play_as(), versions={100})["checked"], 2)
        c = self.go(self.play_as(), versions={100})
        self.assertEqual((c["records"], c["checked"], c["already"]), (2, 0, 2))
        self.assertEqual(self.n("record_checks"), 2)

    def test_filter_still_redoes_stale_rows(self):
        self.three()
        self.go(self.play_as(result=2), versions={90})
        self.run_h(self.folder("n", [], [dn_own(record("own", version=200), 9)]))
        c = self.go(self.play_as(result=2), versions={90})
        self.assertEqual((c["checked"], c["stale"], c["already"]), (1, 1, 0))

    def test_filter_repeated_values_equal_once(self):
        self.three()
        a = self.go(self.play_as(), versions=[100, 100, 90])
        self.assertEqual((a["records"], a["checked"]), (3, 3))
        s = records.check_summary(self.store, "d", "p", [100, 100, 90])
        self.assertEqual(sum(s["verdicts"].values()), 3)

    def test_cli_filter_prints_versions_and_rejects_bad_values(self):
        self.three()
        from gamelab.sim import host
        d = str(self.root / "history")
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool", return_value=POOL), \
                mock.patch.object(host, "new_runtime", return_value=object()), mock.patch.object(host, "load"), \
                mock.patch.object(host, "lua_shape", side_effect=lambda m: m), \
                mock.patch.object(host, "run", side_effect=lambda lua, m: self.play_as()(m)), \
                mock.patch.object(history, "engine_digest", return_value="d"), \
                mock.patch.object(records.hotfix, "versions", return_value=records.of_pack("p")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                records.main(["--dir", d, "check", "--bt-version", "100", "--bt-version", "90", "--bt-version", "100"])
            out = buf.getvalue().splitlines()
            self.assertEqual(out[0], "bt_version: [90, 100]")
            self.assertIn("checked: 3", out)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                records.main(["--dir", d, "check", "--bt-version", "x"])
            self.assertEqual(cm.exception.code, 2)
            with self.assertRaises(SystemExit) as cm:
                records.main(["--dir", d, "check", "--bt-version", "55"])
            self.assertIsInstance(cm.exception.code, str)
            self.assertIn("55", cm.exception.code)
            self.assertIn("[90, 100]", cm.exception.code)

    def test_cli_no_store_prints_zeros_with_or_without_the_flag(self):
        d = str(self.root / "nostore")
        from gamelab.sim import host
        for extra in ([], ["--bt-version", "5"]):
            buf = io.StringIO()
            with mock.patch.dict(os.environ), contextlib.redirect_stdout(buf), \
                    mock.patch.object(host, "available", return_value=True), \
                    mock.patch.object(host, "pool", return_value=None):
                self.assertEqual(records.main(["--dir", d, "check"] + extra), 0)
            self.assertIn("checked: 0", buf.getvalue())
            self.assertEqual(buf.getvalue().startswith("bt_version: [5]"), bool(extra))


class Pets(Base):
    """`pet_counts` and the `pets` command on hand-made formations (OPT-29 step 1)."""
    SMAP = {1: [(10, 9, 1, 1)], 2: [(20, 4, 1, 1)], 3: [(30, 9, 1, 1), (31, 15, 1, 1)]}

    @staticmethod
    def pets_of(heroes, rule, subs):
        return (500,) + tuple(subs) if len(heroes) >= 3 else ()

    def count(self, forms):
        return records.pet_counts(forms, self.SMAP, lambda r: r in (9, 15), self.pets_of)

    @staticmethod
    def f(grp, units, teams=1, i="x"):
        return (i, "list", grp, teams, units)

    def test_classes(self):
        h = hero_units(1, 2, 3, 4, 5)
        pet = [["pet", 500, 6, None]]
        forms = [
            self.f(7, h),                                   # no_stage
            self.f(1, h, teams=2),                          # multi_team
            self.f(3, h),                                   # several_rules
            self.f(2, h),                                   # no_pet_rule
            self.f(1, h + pet),                             # eligible_with_pet
            self.f(1, h),                                   # eligible_without_pet
            self.f(1, hero_units(1, 2)),                    # not_eligible
            self.f(1, hero_units(1, 2) + pet),              # not_eligible_with_pet
            self.f(1, [["sub", 600, 6, None]]),             # no hero, a pet's own sub: not eligible, no pet
        ]
        c = self.count(forms)
        self.assertEqual(c, {"no_stage": 1, "multi_team": 1, "several_rules": 1, "no_pet_rule": 1, "pet_rule": 5,
                             "eligible_with_pet": 1, "eligible_without_pet": 1, "not_eligible": 2,
                             "not_eligible_with_pet": 1})
        self.assertEqual(sum(c[k] for k in records.PET_CLASSES[:5]), len(forms))

    def test_hero_subordinates_only(self):
        seen = []
        records.pet_counts([self.f(1, hero_units(1, 2, 3) + [["sub", 601, 6, 1], ["sub", 602, 7, None]])], self.SMAP,
                           lambda r: True, lambda h, r, s: seen.append((h, r, s)) or ())
        self.assertEqual(seen, [((1, 2, 3), 9, (601,))])

    def test_no_hero_not_eligible(self):
        c = self.count([self.f(1, [["pet", 500, 6, None]])])
        self.assertEqual((c["not_eligible_with_pet"], c["eligible_with_pet"], c["eligible_without_pet"]), (1, 0, 0))

    def test_empty(self):
        self.assertEqual(sum(self.count([]).values()), 0)

    def run_pets(self, d):
        buf = io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(buf):
            from gamelab.sim import host
            with mock.patch.object(host, "available", return_value=True):
                self.assertEqual(records.main(["--dir", str(d), "pets"]), 0)
        return buf.getvalue()

    def test_no_store_prints_zeros_and_creates_nothing(self):
        new = self.root / "new"
        out = self.run_pets(new)
        self.assertIn("formations: 0", out)
        self.assertIn("pet check: 0 of 0 formations whose team has a camp pet were sent without it", out)
        self.assertFalse(new.exists())

    def test_empty_store_and_dir_honoured(self):
        out = self.run_pets(self.root / "history")  # the store of Base: tables, no rows
        self.assertIn("formations: 0", out)
        self.assertIn("no_stage: 0", out)
        self.assertIn("pet check: 0 of 0", out)

    def test_same_id_counts_once_and_counts_only(self):
        from gamelab.sim import host
        h = hero_units(1, 2, 3, 4, 5)
        put_lineup(self.store.db, "secret", 1, h)
        put_record(self.store.db, "secret", 1, h)
        self.store.db.commit()
        lua = object()
        with mock.patch.object(host, "new_runtime", return_value=lua), mock.patch.object(host, "load"), \
                mock.patch.object(records, "stage_map", return_value=self.SMAP), \
                mock.patch.object(lineup, "use_camp_pet", side_effect=lambda l, r: r in (9, 15)), \
                mock.patch.object(lineup, "team_pets", side_effect=lambda l, h, r, s=(): self.pets_of(h, r, s)):
            out = self.run_pets(self.root / "history")
        self.assertIn("formations: 1", out)
        self.assertIn("eligible_without_pet: 1", out)
        self.assertIn("pet check: 1 of 1", out)
        self.assertNotIn("secret", out)

    def test_inside_repo_exits_with_message(self):
        from gamelab.paths import REPO_ROOT
        from gamelab.sim import host
        with mock.patch.object(host, "available", return_value=True), self.assertRaises(SystemExit) as cm:
            records.main(["--dir", str(REPO_ROOT / "tmp-records"), "pets"])
        self.assertIn("repository", str(cm.exception).lower())

    def test_no_pack_exits_like_check(self):
        from gamelab.sim import host
        with mock.patch.object(host, "available", return_value=False), self.assertRaises(SystemExit) as cm:
            records.main(["--dir", str(self.root / "history"), "pets"])
        self.assertIn("no decoded pack", str(cm.exception))


class RealDataHarvest(unittest.TestCase):
    """Harvest the real captures into a temporary store: properties only, skipped without captures, pack or key."""

    def test_harvest_real_captures(self):
        from gamelab import paths
        from gamelab.server import codec
        hot = paths.hotupdate_work_dir()
        env = {"GAMELAB_WORK_DIR": str(hot)} if hot.is_dir() and not os.environ.get("GAMELAB_WORK_DIR") else {}
        from gamelab.sim import host
        self.addCleanup(host._files.cache_clear)  # the pool is cached per process, not per work folder
        self.addCleanup(host.pool.cache_clear)
        host._files.cache_clear()
        host.pool.cache_clear()
        with mock.patch.dict(os.environ, env):
            if not host.available():
                self.skipTest("no decoded pack")
            key = codec.request_key()
            if key is None:
                self.skipTest("no request key")
            streams = paths.work_dir("captures") / "streams"
            if not streams.is_dir():
                streams = paths.main_checkout().parent / paths.WORK_DIR_NAME / "captures" / "streams"
            dirs = sorted(p for p in streams.iterdir() if p.is_dir()) if streams.is_dir() else []
            if not dirs:
                self.skipTest("no capture folders")
            pool = host.pool()
            with tempfile.TemporaryDirectory() as t:
                with records.open_store(Path(t) / "history") as store:
                    c = records.harvest(store, dirs, pool, key)
                    if not c["replies"]:
                        self.skipTest("no btrecord replies in the captures")
                    for k in ("unpaired", "id_mismatch", "undecoded", "records_conflicts", "lineups_conflicts"):
                        self.assertEqual(c[k], 0, k)
                    n_rec = store.db.execute("SELECT COUNT(*) FROM records").fetchone()[0]
                    n_lin = store.db.execute("SELECT COUNT(*) FROM lineups").fetchone()[0]
                    self.assertGreaterEqual(n_rec + n_lin, 1)  # a btrecord reply was read and stored something
                    again = records.harvest(store, dirs, pool, key)
                    self.assertEqual((again["records_new"], again["lineups_new"], again["sightings_new"]), (0, 0, 0))
                    bad = store.db.execute(
                        "SELECT COUNT(*) FROM records r JOIN lineups l ON r.record_id = l.bt_id WHERE r.units IS NOT l.units"
                    ).fetchone()[0]
                    self.assertEqual(bad, 0)


if __name__ == "__main__":
    unittest.main()
