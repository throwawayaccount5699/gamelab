"""gamelab.verdict and tools.verdict (SIM-21): the captured starts, what followed them, and the lines of `list`
and `levels`, the rows of `play` with a fake engine, and `check` with fake children.

Synthetic: a hand-made schema with the real message names and invented field numbers and values, and streams written by
Framing.encode. No battle is played. One test reads the captures of the work folder and skips without them; it checks
properties only."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from gamelab import hotfix, packs, wire
from gamelab import verdict as v
from gamelab.server import battle
from tests.test_capture_coverage import KEY, body, stream
from tools import clean_streams, replay_battles
from tools import verdict as tool

U32, U64, I64, MSG, BOOL = 13, 4, 3, 11, 8
ONE, MANY = 1, 3
LABEL, OTHER = 7001, 7002  # version labels
UID, GROUP, SEED, HERO = 880011, 990022, 770033, 550044
MODULES = ("stage", "tower", "idolTower", "maze", "newMode")


def _file(pool, name, package, deps, *messages):
    f = descriptor_pb2.FileDescriptorProto(name=name, package=package, syntax="proto3", dependency=deps)
    for mname, oneof, fields in messages:
        m = f.message_type.add(name=mname)
        if oneof:
            m.oneof_decl.add(name=oneof)
        for fname, number, typ, label, *ref in fields:
            fd = m.field.add(name=fname, number=number, type=typ, label=label)
            if ref:
                fd.type_name = "." + ref[0]
                if oneof and number > 5:
                    fd.oneof_index = 0
    pool.Add(f)


def _pool():
    p = descriptor_pool.DescriptorPool()
    _file(p, "msg.proto", "msg", [],
          ("Hero", None, [("tid", 1, U32, ONE), ("gs", 2, U64, ONE)]),
          ("BtPlayerSet", None, [("uid", 1, I64, ONE), ("heroes", 2, MSG, MANY, "msg.Hero")]),
          ("BtSelf", None, [("players", 1, MSG, MANY, "msg.BtPlayerSet")]),
          ("BtData", None, [("mode", 1, U32, ONE), ("seed", 2, U32, ONE), ("groupID", 3, U32, ONE),
                            ("self", 4, MSG, ONE, "msg.BtSelf"), ("influenceID", 5, U32, ONE)]),
          ("BtTowerArg", None, [("seasonType", 1, U32, ONE), ("race", 2, U32, ONE)]),
          ("BtIdolTower", None, [("trialID", 1, U32, ONE)]),
          ("BtArg", "body", [("idolTower", 13, MSG, ONE, "msg.BtIdolTower"), ("tower", 14, MSG, ONE, "msg.BtTowerArg"),
                             ("mazeObjectID", 15, U32, ONE)]),
          ("BtUnitDynSet", None, [("hp", 1, U32, ONE)]),
          ("MazeMonster", None, [("id", 1, U32, ONE), ("battleMonsterID", 2, U32, ONE), ("battleGroupID", 3, U32, ONE),
                                 ("defeated", 4, BOOL, ONE), ("battleSceneID", 5, U32, ONE), ("battleFieldSkillID", 6, U32, ONE),
                                 ("monsterDyns", 7, MSG, MANY, "msg.BtUnitDynSet")]),
          ("MazeRoom", None, [("id", 1, U32, ONE), ("monsters", 2, MSG, MANY, "msg.MazeMonster")]),
          ("SlotUnit", None, [("slotID", 1, U32, ONE), ("hid", 2, U32, ONE)]),
          ("FormationTeam", None, [("slotUnits", 1, MSG, MANY, "msg.SlotUnit")]),
          ("BtField", None, [("self", 1, MSG, ONE, "msg.FormationTeam")]),
          ("BtMonster", None, [("teamID", 1, I64, ONE), ("monsterWaveIDs", 2, U32, MANY)]),
          ("BtOppoFormation", None, [("monster", 1, MSG, ONE, "msg.BtMonster")]),
          ("BtInputRound", None, [("oppoGs", 1, U64, ONE), ("roundID", 2, U32, ONE), ("fieldTid", 3, U32, ONE),
                                  ("sceneID", 4, U32, ONE), ("self", 5, MSG, ONE, "msg.FormationTeam"),
                                  ("oppo", 6, MSG, ONE, "msg.BtOppoFormation"), ("ops", 7, U64, MANY),
                                  ("result", 8, U32, ONE), ("damage", 9, I64, ONE), ("fieldSkillID", 10, U32, ONE)]),
          ("BtInput", None, [("rounds", 1, MSG, MANY, "msg.BtInputRound")]),
          ("BtMsg", None, [("data", 1, MSG, ONE, "msg.BtData"), ("input", 2, MSG, ONE, "msg.BtInput")]),
          ("BtOutputRound", None, [("Input", 1, MSG, ONE, "msg.BtInputRound"), ("result", 2, U32, ONE),
                                   ("damage", 3, I64, ONE)]),
          ("BtOutput", None, [("result", 1, U32, ONE), ("rounds", 2, MSG, MANY, "msg.BtOutputRound"),
                              ("btSvrVersion", 3, U64, ONE), ("control", 4, U32, ONE),
                              ("damage", 5, I64, ONE), ("battleSecs", 6, U32, ONE)]),
          ("BtRecord", None, [("data", 1, MSG, ONE, "msg.BtData"), ("output", 2, MSG, ONE, "msg.BtOutput")]))
    up = [("isNoSaveFormation", 1, BOOL, ONE), ("attemptCnt", 2, U32, ONE), ("arg", 3, MSG, ONE, "msg.BtArg"),
          ("fields", 4, MSG, MANY, "msg.BtField")]
    _file(p, "cs_common.proto", "cs_common", ["msg.proto"],
          ("Up_StartBattle", None, up), ("Up_StartBattleRound", None, up),
          ("Dn_StartBattle", None, [("id", 1, U32, ONE), ("data", 2, MSG, ONE, "msg.BtData")]),
          ("Dn_StartBattleRound", None, [("id", 1, U32, ONE), ("roundData", 2, MSG, ONE, "msg.BtData")]),
          ("Up_EndBattle", None, [("output", 1, MSG, ONE, "msg.BtOutput")]),
          ("Dn_EndBattle", None, [("result", 1, U32, ONE), ("output", 2, MSG, ONE, "msg.BtOutput"),
                                  ("data", 3, MSG, ONE, "msg.BtData")]),
          ("Dn_AutoBattle", None, [("data", 1, MSG, ONE, "msg.BtData"), ("output", 2, MSG, ONE, "msg.BtOutput")]))
    wrap = [(f"W_{n}", None, [("inner", 1, MSG, ONE, f"cs_common.{n}")])
            for n in ("Up_StartBattle", "Up_EndBattle", "Dn_StartBattle", "Dn_EndBattle")]
    unions = []
    for d in ("Up", "Dn"):
        end = f"cs_common.{d}_EndBattle"
        unions += [(f"{d}_Plain", "body", [("start", 11, MSG, ONE, f"cs_common.{d}_StartBattle"),
                                           ("round", 12, MSG, ONE, f"cs_common.{d}_StartBattleRound"),
                                           ("end", 13, MSG, ONE, end)]),
                   (f"{d}_Wrapped", "body", [("start", 11, MSG, ONE, f"mod.W_{d}_StartBattle"),
                                             ("end", 13, MSG, ONE, f"mod.W_{d}_EndBattle")])]
    unions += [("Dn_Extra", "body", [("auto", 11, MSG, ONE, "cs_common.Dn_AutoBattle"),
                                     ("btrecord", 12, MSG, ONE, "msg.BtRecord")]),
               ("Dn_Error", None, [("code", 1, U32, ONE)])]
    unions += [("Dn_Maze", None, [("room", 1, MSG, ONE, "msg.MazeRoom")]),
               ("Dn_EndMaze", None, [("maze", 1, MSG, ONE, "mod.Dn_Maze")]),
               ("Dn_ConfirmBattle", None, [("monster", 1, MSG, ONE, "msg.MazeMonster")]),
               ("Dn_Rooms", "body", [("start", 11, MSG, ONE, "cs_common.Dn_StartBattle"),
                                     ("end", 13, MSG, ONE, "cs_common.Dn_EndBattle"),
                                     ("openPanel", 14, MSG, ONE, "mod.Dn_Maze"), ("startMaze", 15, MSG, ONE, "mod.Dn_Maze"),
                                     ("enterNextRoom", 16, MSG, ONE, "mod.Dn_Maze"),
                                     ("confirmBattle", 17, MSG, ONE, "mod.Dn_ConfirmBattle"),
                                     ("endMaze", 18, MSG, ONE, "mod.Dn_EndMaze"), ("buyGoods", 19, U32, ONE)])]
    _file(p, "mod.proto", "mod", ["msg.proto", "cs_common.proto"], *wrap, *unions)

    def modules(d):
        return [(n, 1001 + i, MSG, ONE, "mod.Dn_Rooms" if (d, n) == ("Dn", "maze") else
                 f"mod.{d}_{'Wrapped' if n in ('idolTower', 'newMode') else 'Plain'}")
                for i, n in enumerate(MODULES)]
    _file(p, "cs.proto", "cs", ["mod.proto"],
          ("Up", "req", [("cliSeq", 1, U32, ONE), *modules("Up")]),
          ("Dn", "reply", [("cliSeq", 1, U32, ONE), ("svrMs", 3, I64, ONE), ("error", 4, MSG, ONE, "mod.Dn_Error"),
                           *modules("Dn"), ("extra", 1100, MSG, ONE, "mod.Dn_Extra")]))
    _file(p, "push.proto", "push", ["cs_common.proto"],
          ("Push", "body", [("svrSeq", 1, U32, ONE), ("end", 11, MSG, ONE, "cs_common.Dn_EndBattle")]))
    return p


POOL = _pool()


def cls(name):
    return message_factory.GetMessageClass(POOL.FindMessageTypeByName(name))


def fill_data(d, seed=SEED, level=0):
    d.mode, d.seed, d.groupID, d.influenceID = 17, seed, GROUP, level
    d.self.players.add(uid=UID).heroes.extend([cls("msg.Hero")(tid=1, gs=30), cls("msg.Hero")(tid=2, gs=12)])


class Wire:
    """Writes one gate stream, request and reply side by side."""

    def __init__(self):
        self.ups, self.dns, self.seq = [], [], 0

    def _part(self, m, module, name):
        x = getattr(getattr(m, module), name)
        x.SetInParent()
        return x.inner if "inner" in x.DESCRIPTOR.fields_by_name else x

    def _start_name(self, module):
        return "round" if module == "stage" else "start"

    def up(self, module, name):
        self.seq += 1
        m = cls("cs.Up")(cliSeq=self.seq)
        x = self._part(m, module, name)
        x.SetInParent()
        return m, x

    def dn(self, ms):
        return cls("cs.Dn")(cliSeq=self.seq, svrMs=ms)

    def send(self, up, dn):
        if up is not None:
            self.ups.append(body(up.SerializeToString()))
        if dn is not None:
            self.dns.append(body(dn.SerializeToString(), 0x04))
        return self

    def start(self, module, ms, seed=SEED, request=True, data=True, error=False, attempt=1, record=False, level=0,
              arg=None, fields=1):
        up, x = self.up(module, self._start_name(module))
        x.attemptCnt, x.isNoSaveFormation = attempt, record
        for _ in range(fields):
            team = getattr(x.fields.add(), "self")
            for slot in (3, 1):
                team.slotUnits.add(slotID=slot, hid=HERO + slot)
        if arg:
            arg(x.arg)
        dn = self.dn(ms)
        if error:
            dn.error.code = 5
        else:
            y = self._part(dn, module, self._start_name(module))
            y.id = 1
            if data:
                fill_data(y.roundData if module == "stage" else y.data, seed, level)
        return self.send(up if request else None, dn)

    def room(self, kind, *monsters, monster=None):
        """A maze reply `kind` with a room of `monsters`, or the one `monster` of a confirmed battle. Each: fields by name."""
        self.seq += 1
        dn = self.dn(1)
        x = getattr(dn.maze, kind)
        if monster is not None:
            x.monster.CopyFrom(cls("msg.MazeMonster")(**monster))
        else:
            x = x.maze if kind == "endMaze" else x
            x.room.monsters.extend([cls("msg.MazeMonster")(**m) for m in monsters])
        return self.send(None, dn)

    def end(self, module, ms, result=1, control=2, label=LABEL, refused=False, enemies=((40, (13, 14), 12, 0),)):
        """`enemies`: (strength, waves, scene, field skill) of each round that the server's end holds."""
        up, x = self.up(module, "end")
        x.output.control = control
        dn = self.dn(ms)
        if refused:
            dn.error.code = 9
        else:
            y = self._part(dn, module, "end")
            y.result = y.output.result = result
            y.output.control, y.output.btSvrVersion = control, label
            for gs, waves, scene, skill in enemies:
                r = y.output.rounds.add().Input
                r.oppoGs, r.sceneID, r.fieldSkillID = gs, scene, skill
                r.oppo.monster.monsterWaveIDs.extend(waves)
            fill_data(y.data)
        return self.send(up, dn)

    def battle(self, ms, label, record=False):
        """A battle the server played (an own one), or one inside a `btrecord`."""
        dn = self.dn(ms)
        b = dn.extra.btrecord if record else dn.extra.auto
        fill_data(b.data)
        b.output.btSvrVersion = label
        return self.send(None, dn)

    def push(self):
        """A push that holds an end: skipped, and counted in the numbering."""
        m = cls("push.Push")(svrSeq=1)
        m.end.result = 1
        self.dns.append(body(m.SerializeToString(), 0x06))
        return self

    def tick(self, ms):
        return self.send(None, self.dn(ms))


def name(n, host="203.0.113.5", port=50100):
    return f"{n:03d}_10.0.2.15.5000{n}-{host}.{port}_up.bin"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "streams"
        self.root.mkdir()

    def put(self, wire, folder="foldera", n=0, cut=0, **kw):
        d = self.root / folder
        d.mkdir(exist_ok=True)
        # a stream with no request still opens with a frame, so that it is seen as a gate stream
        up = stream(*(wire.ups or [body(cls("cs.Up")(cliSeq=9999).SerializeToString())]))
        dn = stream(*wire.dns)
        (d / name(n, **kw)).write_bytes(up)
        path = d / name(n, **kw).replace("_up", "_dn")
        path.write_bytes(dn[:len(dn) - cut])
        return path

    def read(self):
        return tool.read_starts(self.root, POOL, KEY)

    def one(self, wire):
        """The only start of a stream."""
        self.put(wire)
        got = self.read()
        self.assertEqual(len(got.starts), 1)
        return got.starts[0]

    def run_main(self, *argv, key=KEY, available=True):
        try:
            from gamelab.sim import host
        except ImportError:
            self.skipTest("lupa missing")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(host, "available", return_value=available), \
                mock.patch.object(host, "pool", return_value=POOL), \
                mock.patch.object(tool.codec, "request_key", return_value=key), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = tool.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue().splitlines(), err.getvalue()

    def lines(self):
        rc, out, _ = self.run_main("list", "--root", str(self.root))
        self.assertEqual(rc, 0)
        self.assertEqual(len(out), 2)
        return out


class Sequel(Case):
    def test_stage_accepted_end(self):
        s = self.one(Wire().start("stage", 1000, level=3, attempt=2, record=True).end("stage", 5000).tick(9000))
        self.assertEqual(s, v.Start(
            place=("foldera", 0, 0), module="stage", mode=17, group=GROUP, uid=UID, svr_ms=1000, attempt=2, record=True,
            level=3, own_gs=42, sequel=v.WIN, sequel_frame=1, control=2, label=LABEL, oppo_gs=40, digest=s.digest,
            version=LABEL, line="stage", input=s.input, echo=v.enemy_digest("stage", [((13, 14), 12, 0)])))
        end = self.read().messages[s.place].end
        self.assertEqual(s.digest, replay_battles.battle_digest(end.data, end.output))
        self.assertEqual(v.classify(s), (True, None))

    def test_stage_next_start_and_no_end(self):
        self.put(Wire().start("stage", 1000).start("stage", 2000, seed=2).end("stage", 3000))
        a, b = self.read().starts
        self.assertEqual((a.sequel, a.sequel_frame, a.version), (v.NEXT, 1, LABEL))
        self.assertEqual((v.classify(a), v.classify(b)), ((False, None), (True, None)))

    def test_stage_refused_end(self):
        self.put(Wire().battle(500, LABEL).start("stage", 1000).end("stage", 2000, refused=True)
                 .start("stage", 3000, seed=2))
        a = self.read().starts[0]
        self.assertEqual((a.sequel, a.sequel_frame, a.control), (v.REFUSED, 2, 2))
        self.assertEqual(v.classify(a), (False, None))

    def test_stage_refused_end_then_accepted(self):
        s = self.one(Wire().start("stage", 1000).end("stage", 2000, refused=True).end("stage", 3000))
        self.assertEqual((s.sequel, s.sequel_frame), (v.WIN, 2))

    def test_stage_two_accepted_ends(self):
        self.put(Wire().start("stage", 1000).end("stage", 2000).end("stage", 3000, result=2))
        got = self.read()
        self.assertEqual((got.starts[0].sequel, got.orphans), (v.WIN, 1))

    def test_second_end_is_not_given_to_a_replaced_start(self):
        self.put(Wire().start("stage", 1000).start("stage", 2000, seed=2).end("stage", 3000).end("stage", 4000))
        got = self.read()
        self.assertEqual(([s.sequel for s in got.starts], got.orphans), ([v.NEXT, v.WIN], 1))

    def test_tower_accepted_loss(self):
        s = self.one(Wire().start("tower", 1000).end("tower", 2000, result=2))
        self.assertEqual((s.sequel, v.classify(s)), (v.LOSS, (False, None)))

    def test_a_draw_is_no_win(self):
        s = self.one(Wire().start("tower", 1000).end("tower", 2000, result=3))
        self.assertEqual(v.classify(s), (False, None))

    def test_tower_no_end_and_a_next_start(self):
        self.put(Wire().start("tower", 1000).start("tower", 2000, seed=2).end("tower", 3000))
        self.assertEqual([v.classify(s)[1] for s in self.read().starts], ["no end", None])

    def test_wrapped_module(self):
        s = self.one(Wire().start("idolTower", 1000, attempt=4).end("idolTower", 2000))
        self.assertEqual((s.module, s.attempt, s.mode, s.sequel), ("idolTower", 4, 17, v.WIN))

    def test_wrapped_refused_end(self):
        s = self.one(Wire().start("idolTower", 1000).end("idolTower", 2000, refused=True))
        self.assertEqual(s.sequel, v.REFUSED)

    def test_module_never_seen(self):
        self.put(Wire().start("newMode", 1000).end("newMode", 2000))
        self.assertIn("(newMode 1)", self.lines()[0])

    def test_modules_interleaved(self):
        self.put(Wire().start("stage", 1000).start("maze", 2000).end("stage", 3000).end("maze", 4000, result=2))
        self.assertEqual([(s.module, s.sequel, s.sequel_frame) for s in self.read().starts],
                         [("stage", v.WIN, 2), ("maze", v.LOSS, 3)])

    def test_end_closes_its_own_module_only(self):
        self.put(Wire().start("stage", 1000).start("maze", 2000).end("maze", 3000))
        self.assertEqual([s.sequel for s in self.read().starts], [None, v.WIN])

    def test_error_reply(self):
        self.put(Wire().start("stage", 1000).start("stage", 2000, error=True).end("stage", 3000))
        got = self.read()
        self.assertEqual(([s.sequel for s in got.starts], got.errors), ([v.WIN], 1))

    def test_no_request(self):
        s = self.one(Wire().start("stage", 1000, request=False).end("stage", 2000))
        self.assertEqual((s.attempt, s.record, v.classify(s)), (None, None, (None, "no request")))

    def test_no_data(self):
        s = self.one(Wire().start("stage", 1000, data=False).end("stage", 2000))
        self.assertEqual((s.mode, s.group, s.uid, s.level, v.classify(s)), (None, None, None, None, (None, "no data")))

    def test_tail(self):
        """However long the capture runs on: the battle clock can stand still."""
        for module in ("stage", "tower"):
            for tail in (0, 100_000, 10_000_000):
                with self.subTest(module=module, tail=tail):
                    s = self.one(Wire().battle(500, LABEL).start(module, 1000).tick(1000 + tail))
                    self.assertEqual(v.classify(s), (None, "no sequel"))

    def test_no_field(self):
        s = self.one(Wire().start("stage", 1000, fields=0).end("stage", 2000))
        self.assertEqual((s.fields, v.classify(s), v.playable(s)), (0, (None, "no field"), False))

    def test_control_not_auto(self):
        for control in (1, 0):
            for refused in (False, True):
                with self.subTest(control=control, refused=refused):
                    s = self.one(Wire().start("stage", 1000).end("stage", 2000, control=control, refused=refused))
                    self.assertEqual(v.classify(s), (None, "not auto"))

    def test_end_with_no_start(self):
        self.put(Wire().end("stage", 1000).start("stage", 2000))
        got = self.read()
        self.assertEqual((got.starts[0].sequel, got.orphans), (None, 1))


class Version(Case):
    def test_own_end_goes_before_the_folder(self):
        s = self.one(Wire().battle(500, OTHER).start("tower", 1000).end("tower", 2000))
        self.assertEqual(s.version, LABEL)

    def test_the_one_label_of_the_folder(self):
        self.put(Wire().start("stage", 1000).start("stage", 2000, seed=2))
        self.put(Wire().battle(500, OTHER), n=1)  # another stream of the same folder
        self.put(Wire().battle(500, LABEL), folder="folderb")
        self.assertEqual([s.version for s in self.read().starts], [OTHER, OTHER])

    def test_two_labels(self):
        self.put(Wire().battle(500, LABEL).battle(600, OTHER).start("stage", 1000).start("stage", 2000, seed=2))
        s = self.read().starts[0]
        self.assertEqual((s.version, v.classify(s)), (None, (None, "no version")))

    def test_no_own_battle(self):
        self.put(Wire().start("stage", 1000).start("stage", 2000, seed=2))
        s = self.read().starts[0]
        self.assertEqual(v.classify(s), (None, "no version"))

    def test_a_record_gives_no_label(self):
        s = self.one(Wire().battle(500, LABEL, record=True).start("stage", 1000).tick(200_000))
        self.assertEqual(s.version, None)


class Streams(Case):
    def test_seen_in_two_folders(self):
        for folder in ("foldera", "folderb"):
            self.put(Wire().start("stage", 1000).end("stage", 2000), folder=folder)
        got = self.read()
        self.assertEqual((len(got.starts), got.again), (1, 1))
        self.assertIn("captured starts: 1 in 1 streams (stage 1); error replies 0; seen again 1;", self.lines()[0])

    def test_seen_again_keeps_the_copy_with_the_sequel(self):
        self.put(Wire().start("stage", 1000))
        self.put(Wire().start("stage", 1000).end("stage", 2000), folder="folderb")
        got = self.read()
        self.assertEqual(([(s.place[0], s.sequel) for s in got.starts], got.again), ([("folderb", v.WIN)], 1))

    def test_streams_that_are_not_read(self):
        self.put(Wire().start("stage", 1000).end("stage", 2000))
        self.put(Wire().start("stage", 1000, seed=2).end("stage", 2000), n=1, host="10.0.2.2", port=5555)
        (self.root / "foldera" / name(2)).write_bytes(b"\x16\x03\x01\x00\x05hello")
        (self.root / "foldera" / name(2).replace("_up", "_dn")).write_bytes(b"\x16\x03\x03\x00\x01x")
        (self.root / "empty").mkdir()
        self.assertEqual([s.place for s in self.read().starts], [("foldera", 0, 0)])

    def test_only_an_own_server_stream(self):
        self.put(Wire().start("stage", 1000).end("stage", 2000), host="10.0.2.2", port=5555)
        rc, out, err = self.run_main("list", "--root", str(self.root))
        self.assertEqual((rc, out, err), (1, [], "no captured start\n"))

    def test_damaged_official_stream(self):
        self.put(Wire().start("stage", 1000).end("stage", 2000))
        self.put(Wire().start("stage", 1000).end("stage", 2000), folder="folderb", cut=3)
        rc, out, err = self.run_main("list", "--root", str(self.root))
        self.assertEqual((rc, out), (1, []))
        self.assertIn("damaged official streams: 1 ", err)
        self.assertNotIn("folderb", err)

    def test_push_is_skipped_and_counted(self):
        w = Wire().start("stage", 1000).push().end("stage", 2000)
        path = self.put(w)
        s = self.read().starts[0]
        frames = [i for i, where, _, _ in replay_battles.battles_in(path, POOL, KEY) if "stage" in where]
        self.assertEqual(([s.sequel_frame], s.sequel), (frames, v.WIN))
        self.assertEqual(s.sequel_frame, 2)

    def test_a_frame_that_does_not_parse_is_counted(self):
        w = Wire().start("stage", 1000)
        w.dns.append(body(b"\xff\xff", 0x04))
        self.assertEqual(self.one(w.end("stage", 2000)).sequel_frame, 2)


def tup(n=0, level=0, uid=1, module="tower", group=None, ms=None, attempt=1, record=False, sequel=v.WIN, own=10, oppo=10,
        line="a", place=None):
    """One start as `read_starts` gives it; `n` makes the place, the time and the battle distinct."""
    return v.Start(place=place or ("f", 0, n), module=module, mode=9, group=n if group is None else group, uid=uid,
                   svr_ms=n if ms is None else ms, attempt=attempt, record=record, level=level, own_gs=own, sequel=sequel,
                   oppo_gs=oppo, line=line)


class Levels(Case):
    def strength(self, *starts):
        return v.level_lines(starts)[4:]

    def test_no_level(self):
        self.put(Wire().start("stage", 1000).end("stage", 2000).start("tower", 3000))
        rc, out, _ = self.run_main("levels", "--root", str(self.root))
        self.assertEqual((rc, out), (0, [
            "starts with a level: 0 of 2 (stage 0 of 1, tower 0 of 1)",
            "by request: own formation, first attempt 0 of 2; own formation, later attempt 0 of 0; "
            "a record's formation 0 of 0",
            "later attempts: 0",
            "with a level and no earlier captured start of the same battle: 0 of 0; "
            "at the highest value seen 0 of 0, lower 0 of 0",
            "level against strength: out of order in 0 of 0 pairs on one line, 0 of 0 across lines"]))

    def test_out_of_order_on_one_line_and_across(self):
        self.assertEqual(self.strength(tup(1, 5, oppo=20), tup(2, 3, oppo=10), tup(3, 4, oppo=5, line="b")),
                         ["level against strength (tower): out of order in 1 of 1 pairs on one line, 1 of 2 across lines"])

    def test_pairs_never_cross_accounts(self):
        self.assertIn("in 0 of 0 pairs on one line, 0 of 0 across",
                      self.strength(tup(1, 5, oppo=20), tup(2, 3, uid=2), tup(3, 0, uid=3, line="b"))[0])

    def test_equal_ratios_are_not_out_of_order(self):
        self.assertIn("in 0 of 1 pairs", self.strength(tup(1, 5, own=10, oppo=20), tup(2, 3, own=5, oppo=10))[0])

    def test_equal_levels_are_not_out_of_order(self):
        self.assertIn("in 0 of 1 pairs", self.strength(tup(1, 5, oppo=20), tup(2, 5))[0])

    def test_ratio_that_only_exact_fractions_tell_apart(self):
        a, b = tup(1, 5, own=10 ** 17, oppo=10 ** 17 + 1), tup(2, 3, own=10 ** 17, oppo=10 ** 17)
        self.assertEqual(a.oppo_gs / a.own_gs, b.oppo_gs / b.own_gs)
        self.assertIn("in 1 of 1 pairs", self.strength(a, b)[0])

    def test_strength_of_zero_is_in_no_pair(self):
        self.assertIn("in 0 of 0 pairs", self.strength(tup(1, 5, own=0), tup(2, 3), tup(3, 1, oppo=0))[0])

    def test_only_own_first_attempts_with_an_accepted_end(self):
        self.assertIn("in 0 of 0 pairs", self.strength(
            tup(1, 5, oppo=20), tup(2, 3, attempt=2), tup(3, 3, record=True), tup(4, 3, sequel=v.REFUSED),
            tup(5, 3, sequel=None))[0])

    def test_one_line_for_each_module_with_a_level(self):
        got = self.strength(tup(1, 5), tup(2, 5, module="maze"), tup(3, 0, module="stage"))
        self.assertEqual([x.split(":")[0] for x in got],
                         ["level against strength (maze)", "level against strength (tower)"])

    def test_attempts(self):
        lines = v.level_lines([tup(1, attempt=0, level=2), tup(2, attempt=2), tup(3, attempt=3, record=True, module="maze"),
                               tup(4, attempt=None)])
        self.assertEqual(lines[1], "by request: own formation, first attempt 0 of 0; own formation, later attempt 0 of 1; "
                                   "a record's formation 0 of 1; attempt not given 1 of 1; no request 0 of 1")
        self.assertEqual(lines[2], "later attempts: 2 (maze 1, tower 1)")

    def test_level_on_a_records_formation(self):
        lines = v.level_lines([tup(1, 5, record=True), tup(2)])
        self.assertIn("a record's formation 1 of 1", lines[1])
        self.assertTrue(lines[0].startswith("starts with a level: 1 of 2 "))

    def test_earlier_start_in_another_stream_and_folder(self):
        late = tup(1, 5, group=7, ms=9000, place=("a", 0, 1))
        for other, new in ((tup(2, group=7, ms=8000, place=("b", 3, 1)), 0),
                           (tup(2, group=7, ms=9500, place=("b", 3, 1)), 1),
                           (tup(2, group=7, ms=8000, uid=2), 1), (tup(2, group=8, ms=8000), 1),
                           (tup(2, group=7, ms=8000, module="maze"), 1)):
            with self.subTest(other=other):
                self.assertIn(f"same battle: {new} of 1;", v.level_lines([late, other])[3])

    def test_highest_and_lower(self):
        self.assertIn("at the highest value seen 2 of 3, lower 1 of 3",
                      v.level_lines([tup(1, 5), tup(2, 5), tup(3, 4), tup(4)])[3])

    def test_the_line_of_a_request(self):
        def tower(arg):
            arg.tower.seasonType, arg.tower.race = 2, 6

        def trial(arg):
            arg.idolTower.trialID = 4
        self.put(Wire().start("tower", 1000, arg=tower).start("idolTower", 2000, arg=trial).start("maze", 3000)
                 .start("tower", 4000, request=False))
        self.assertEqual([s.line for s in self.read().starts], ["tower 2 6", "trial 4", "maze", "tower"])

    def test_no_line_prints_a_value(self):
        self.put(Wire().start("stage", 1000, level=640077).end("stage", 2000).start("stage", 3000, seed=2, level=640078)
                 .end("stage", 4000))
        rc, out, _ = self.run_main("levels", "--root", str(self.root))
        self.assertEqual((rc, len(out)), (0, 5))
        for word in ("foldera", UID, GROUP, SEED, 640077, 640078, " 42", " 100"):
            self.assertNotIn(str(word), "\n".join(out))

    def test_exit_codes(self):
        self.assertEqual(self.run_main("levels", "--root", str(self.root))[:2], (1, []))
        self.assertEqual(self.run_main("levels", "--roo", "x")[:2], (2, []))


class FakeEngines:
    """`Engines` with no engine: `results` are the plays' outputs in order (an int is a result, an exception is raised)."""

    def __init__(self, *results, look=(1, 11, 12, [13, 14])):
        self.results, self.look, self.plays, self.lookups = list(results), look, [], []

    cls = staticmethod(cls)

    def field(self, mode, group):
        self.lookups.append((mode, group))
        if isinstance(self.look, Exception):
            raise self.look
        return self.look

    def play(self, mode, msg):
        self.plays.append((mode, msg))
        r = self.results.pop(0) if self.results else 1
        if isinstance(r, Exception):
            raise r
        return r if isinstance(r, dict) else {"result": r, "damage": 5, "battleSecs": 6, "rounds": []}

    def levels(self):
        return [m.data.influenceID for _, m in self.plays]


class Play(Case):
    """`play_rows` on written streams; every start's label maps to the pack `hotupdate` unless a test says otherwise."""

    def rows(self, wire, eng, pack=packs.DEFAULT, mode_of=lambda label: "off"):
        self.put(wire)
        return list(tool.play_rows(self.read(), pack, self.root, mode_of, eng))

    def one_row(self, wire, result):
        rows = self.rows(wire, FakeEngines(result))
        return {k: rows[0].get(k) for k in ("class", "expected", "right", "miss")}

    def test_the_row_of_an_accepted_win(self):
        w = Wire().start("stage", 1000).end("stage", 2000)
        eng = FakeEngines({"result": 1, "damage": 0, "battleSecs": 0,
                           "rounds": [{"result": 0, "damage": 0}]})
        rows = self.rows(w, eng)
        end = self.read().messages[("foldera", 0, 0)].end
        self.assertEqual(rows, [{
            "key": v.key_of(("foldera", 0, 0)), "kind": "start", "module": "stage", "mode": 17, "class": "accepted win",
            "expected": "win", "label": LABEL, "pack": "hotupdate", "hotfix": "off", "result": 1, "damage": 0,
            "seconds": 0, "right": True, "outcome_equal": True,
            "digest": replay_battles.battle_digest(end.data, end.output), "input": self.read().starts[0].input,
            "enemy": v.enemy_digest("stage", [((13, 14), 12, 0)])}])
        self.assertEqual(rows[0], json.loads(json.dumps(rows[0])))

    def test_the_battle_that_is_built(self):
        eng = FakeEngines()
        self.rows(Wire().start("stage", 1000, level=3, fields=2).end("stage", 2000), eng)
        mode, m = eng.plays[0]
        rnd = m.input.rounds[0]
        self.assertEqual((mode, eng.lookups, len(m.input.rounds)), ("off", [("off", GROUP)], 1))
        self.assertEqual((m.data.seed, m.data.influenceID, rnd.roundID, rnd.fieldTid, rnd.sceneID), (SEED, 3, 1, 11, 12))
        self.assertEqual([u.slotID for u in getattr(rnd, "self").slotUnits], [1, 3])
        self.assertEqual(list(rnd.oppo.monster.monsterWaveIDs), [13, 14])

    def test_another_outcome_is_not_equal(self):
        self.assertIs(self.rows(Wire().start("stage", 1000).end("stage", 2000), FakeEngines(1))[0]["outcome_equal"], False)

    def test_verdicts(self):
        def stage():
            return Wire().battle(500, LABEL).start("stage", 1000)
        for wire, result, want in (
                (stage().end("stage", 2000), 1, ("accepted win", "win", True, None)),
                (stage().end("stage", 2000), 2, ("accepted win", "win", False, "loss predicted, accepted win")),
                (stage().start("stage", 2000, seed=2), 1,
                 ("no end then a next start", "loss", False, "win predicted, no end")),
                (stage().start("stage", 2000, seed=2), 2, ("no end then a next start", "loss", True, None)),
                (stage().tick(1_000_000), 1, ("no sequel", None, None, None)),
                (stage().end("stage", 2000, result=2), 2, ("accepted loss", "loss", True, None)),
                (stage().end("stage", 2000, result=2), 1, ("accepted loss", "loss", False, "win predicted, accepted loss")),
                (stage().end("stage", 2000, refused=True), 2, ("refused end", "loss", True, None)),
                (stage().end("stage", 2000, refused=True), 1, ("refused end", "loss", False, "win predicted, refused end")),
                (stage(), 1, ("no sequel", None, None, None)),
                (stage().end("stage", 2000, control=1), 1, ("not auto", None, None, None))):
            with self.subTest(want=want):
                self.assertEqual(tuple(self.one_row(wire, result).values()), want)

    def test_only_an_accepted_end_has_an_outcome_and_a_digest(self):
        rows = self.rows(Wire().battle(500, LABEL).start("stage", 1000).end("stage", 2000, refused=True)
                         .start("stage", 3000, seed=2), FakeEngines())
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertNotIn("outcome_equal", r)
            self.assertIsNone(r["digest"])
        self.assertNotIn("right", rows[1])

    def test_a_start_that_cannot_be_played_has_no_row(self):
        self.assertEqual(self.rows(Wire().start("stage", 1000, request=False).start("stage", 2000, data=False)
                                   .start("stage", 3000, seed=3), FakeEngines()), [])

    def test_level_taken_away(self):
        eng = FakeEngines(1, 2)
        rows = self.rows(Wire().start("tower", 1000, level=5).end("tower", 2000), eng)
        self.assertEqual(eng.levels(), [5, 0])
        self.assertEqual([(r["kind"], r["result"], "right" in r) for r in rows], [("start", 1, True), ("taken away", 2, False)])
        self.assertFalse({"outcome_equal", "miss"} & set(rows[1]))
        self.assertEqual(rows[1]["digest"], rows[0]["digest"])

    def test_level_given_to_a_later_start_of_the_same_battle(self):
        eng = FakeEngines()
        rows = self.rows(Wire().battle(1, LABEL).start("stage", 1000, level=5).start("stage", 2000, seed=2)
                         .start("stage", 3000, seed=3, level=4).start("stage", 4000, seed=4), eng)
        self.assertEqual([r["kind"] for r in rows], ["start", "taken away", "start", "given", "start", "taken away",
                                                     "start", "given"])
        self.assertEqual(eng.levels(), [5, 0, 0, 5, 4, 0, 0, 4])  # the latest of two earlier levels

    def test_no_what_if(self):
        for wire in (Wire().battle(1, LABEL).start("stage", 1000).start("stage", 2000, seed=2, level=0),
                     Wire().battle(1, LABEL).start("stage", 1000).start("tower", 2000, seed=2)):
            self.assertEqual([r["kind"] for r in self.rows(wire, FakeEngines())], ["start", "start"])

    def test_a_level_of_another_battle_is_not_given(self):
        a = tup(1, 5, group=1)
        for other, want in ((tup(2, group=1), 5), (tup(2, group=2), None), (tup(2, group=1, uid=2), None),
                            (tup(2, group=1, module="maze"), None)):
            self.assertEqual(v.pair([a._replace(sequel=None), other._replace(sequel=None)])[0][1].earlier_level, want)

    def test_starts_with_no_play(self):
        for look, why in (((2, 11, 12, [13]), "multi-field"), (None, "unknown group")):
            with self.subTest(why=why):
                eng = FakeEngines(look=look)
                rows = self.rows(Wire().start("stage", 1000, level=5).end("stage", 2000), eng)
                self.assertEqual((len(rows), eng.plays, rows[0]["unplayed"]), (1, [], why))
                self.assertFalse({"result", "right"} & set(rows[0]))

    def test_a_request_with_no_field_has_no_row(self):
        self.assertEqual(self.rows(Wire().start("stage", 1000, fields=0).end("stage", 2000), FakeEngines()), [])

    MONSTER = {"id": 100, "battleMonsterID": 31, "battleGroupID": GROUP, "battleSceneID": 32}

    def maze(self, *before, after=None, monster_id=100, enemies=((40, (31,), 32, 0),)):
        """The start and the enemy of the maze battle after the replies `before`, as (row, the round that was built or None)."""
        w = Wire()
        for kind, *monsters in before:
            w.room(kind, *monsters, **({"monster": monsters.pop()} if kind == "confirmBattle" else {}))
        w.start("maze", 1000, arg=lambda a: setattr(a, "mazeObjectID", monster_id))
        for kind, *monsters in after or ():
            w.room(kind, *monsters)
        eng = FakeEngines()
        rows = self.rows(w.end("maze", 2000, enemies=enemies), eng)
        self.assertEqual(len(rows), 1)
        return rows[0], eng.plays[0][1].input.rounds[0] if eng.plays else None

    def test_a_maze_start_fights_the_monster_it_names(self):
        other = {**self.MONSTER, "id": 101, "battleMonsterID": 41}
        old = {**self.MONSTER, "battleMonsterID": 51}
        for before in ([("startMaze", other, self.MONSTER)], [("openPanel", self.MONSTER)],
                       [("startMaze", old), ("enterNextRoom", self.MONSTER)],
                       [("startMaze", old), ("confirmBattle", self.MONSTER)]):
            with self.subTest(before=before):
                row, rnd = self.maze(*before, after=[("enterNextRoom", old)])
                self.assertEqual((list(rnd.oppo.monster.monsterWaveIDs), rnd.sceneID, rnd.fieldSkillID, rnd.fieldTid),
                                 ([31], 32, 0, 11))
                self.assertEqual((row["right"], row["enemy"]), (True, self.read().starts[0].echo))

    def test_the_field_skill_and_the_scene_of_a_monster(self):
        row, rnd = self.maze(("startMaze", {**self.MONSTER, "battleFieldSkillID": 33, "battleSceneID": 0}))
        self.assertEqual((rnd.sceneID, rnd.fieldSkillID), (12, 33))  # no scene of its own: the field's
        self.assertNotEqual(row["enemy"], self.read().starts[0].echo)

    def test_a_maze_start_whose_monster_is_not_known(self):
        m = self.MONSTER
        for before, why in (([], "monster not found"), ([("startMaze", {**m, "id": 101})], "monster not found"),
                            ([("startMaze", {**m, "battleGroupID": 5})], "monster not found"),
                            ([("startMaze", {**m, "battleMonsterID": 0})], "monster not found"),
                            ([("startMaze", m), ("enterNextRoom",)], "monster not found"),
                            ([("startMaze", m), ("endMaze",)], "monster not found"),
                            ([("startMaze", m, m)], "monster found twice"),
                            ([("startMaze", {**m, "monsterDyns": [{"hp": 1}]})], "monster damaged"),
                            ([("startMaze", m), ("confirmBattle", {**m, "monsterDyns": [{"hp": 1}]})], "monster damaged"),
                            ([("startMaze", {**m, "defeated": True})], "monster damaged")):
            with self.subTest(before=before):
                row, rnd = self.maze(*before)
                self.assertEqual((row.get("unplayed"), rnd), (why, None))
                self.assertFalse({"result", "right", "enemy"} & set(row))

    def test_a_refused_maze_start_is_not_played(self):
        def refused():
            return Wire().battle(1, LABEL).room("startMaze", self.MONSTER).start(
                "maze", 1000, arg=lambda a: setattr(a, "mazeObjectID", 100)).end("maze", 2000, refused=True)
        eng = FakeEngines()
        rows = self.rows(refused(), eng)
        self.assertEqual(([(x["class"], x.get("unplayed")) for x in rows], eng.plays),
                         ([("refused end", "monster not confirmed")], []))
        rows = self.rows(refused().end("maze", 3000, enemies=((40, (31,), 32, 0),)), eng)  # an accepted end follows
        self.assertEqual([x["right"] for x in rows], [True])

    def test_the_monster_is_in_the_input_digest(self):
        got = set()
        for m in (self.MONSTER, {**self.MONSTER, "battleMonsterID": 41}, {**self.MONSTER, "battleSceneID": 41}):
            self.maze(("startMaze", m))
            got.add(self.read().starts[0].input)
        self.assertEqual(len(got), 3)

    def test_a_module_whose_enemy_is_not_known(self):
        eng = FakeEngines()
        rows = self.rows(Wire().start("newMode", 1000).end("newMode", 2000), eng)
        self.assertEqual(([x.get("unplayed") for x in rows], eng.plays, eng.lookups), (["enemy not known"], [], []))

    def test_every_module_of_the_group_is_played(self):
        for module in ("stage", "tower", "idolTower"):
            rows = self.rows(Wire().start(module, 1000).end(module, 2000), FakeEngines())
            self.assertEqual([(x["right"], x["enemy"]) for x in rows], [(True, self.read().starts[0].echo)])

    def test_the_enemy_of_several_waves_and_rounds(self):
        def same(module, a, b):
            return v.enemy_digest(module, a) == v.enemy_digest(module, b)
        self.assertTrue(same("idolTower", [((7, 7, 7), 1, 0)], [((7,), 1, 0)]))
        self.assertFalse(same("idolTower", [((7, 8), 1, 0)], [((7,), 1, 0)]))
        self.assertFalse(same("stage", [((7, 7), 1, 0)], [((7,), 1, 0)]))
        for other in ([((8,), 1, 0)], [((7,), 2, 0)], [((7,), 1, 3)], [((7,), 1, 0)] * 2, []):
            self.assertFalse(same("stage", [((7,), 1, 0)], other))
        two = self.one(Wire().start("stage", 1000).end("stage", 2000, enemies=((40, (13,), 12, 0), (60, (14,), 12, 0))))
        self.assertEqual((two.oppo_gs, two.echo), (100, v.enemy_digest("stage", [((13,), 12, 0), ((14,), 12, 0)])))

    def test_errors(self):
        """The class of the error alone: its text can name a hero."""
        boom = battle.EngineError(f"Lua: Src/hero/goatshooter:12: no hero {HERO}")
        boom.__cause__ = RuntimeError("goatshooter")
        rows = self.rows(Wire().start("tower", 1000).end("tower", 2000).start("tower", 3000, seed=2).end("tower", 4000),
                         FakeEngines(boom, 1))
        self.assertEqual([("error" in x, "right" in x) for x in rows], [(True, False), (False, True)])
        self.assertEqual(rows[0]["error"], "RuntimeError")
        self.assertNotIn("goatshooter", json.dumps(rows))
        rows = self.rows(Wire().start("tower", 1000).end("tower", 2000), FakeEngines(look=battle.EngineError("goatshooter")))
        self.assertEqual([x["error"] for x in rows], ["EngineError"])

    def test_packs_and_hotfix_modes(self):
        old = next(iter(packs.BY_BT_VERSION))
        w = Wire()
        for n, label in enumerate((LABEL, OTHER, old)):
            w.start("tower", 1000 * n, seed=n + 1).end("tower", 1000 * n + 500, label=label)

        def mode_of(label):
            return "auto" if label == OTHER else "off"
        eng = FakeEngines()
        self.assertEqual([(r["label"], r["hotfix"]) for r in self.rows(w, eng, mode_of=mode_of)],
                         [(LABEL, "off"), (OTHER, "auto")])
        self.assertEqual([m for m, _ in eng.plays], ["off", "auto"])
        self.assertEqual([r["label"] for r in self.rows(w, eng, pack=packs.BY_BT_VERSION[old], mode_of=mode_of)], [old])

    def test_an_own_server_stream_is_never_played(self):
        self.put(Wire().start("stage", 1000, seed=2).end("stage", 2000), n=1, host="10.0.2.2", port=5555)
        self.assertEqual(len(self.rows(Wire().start("stage", 1000).end("stage", 2000), FakeEngines())), 1)

    def test_no_row_names_anything(self):
        rows = self.rows(Wire().start("stage", 1000, level=640077).end("stage", 2000).start("stage", 3000, seed=2)
                         .end("stage", 4000), FakeEngines())
        self.assertEqual(len(rows), 4)
        text = json.dumps([{k: x for k, x in r.items() if k not in ("key", "digest")} for r in rows])
        for word in ("foldera", UID, GROUP, SEED, HERO, 640077):
            self.assertNotIn(str(word), text)

    def test_key_of(self):
        keys = [v.key_of(p) for p in (("foldera", 0, 1), ("foldera", 0, 2), ("foldera", 1, 1), ("folderb", 0, 1))]
        self.assertEqual(len(set(keys)), 4)
        self.assertEqual(v.key_of(("foldera", 0, 1)), keys[0])
        for k in keys:
            self.assertRegex(k, "^[0-9a-f]{16}$")
            self.assertNotIn("folder", k)


class RealEngines(unittest.TestCase):
    """`Engines` over a host whose runtime and battle are fakes."""

    def test_one_runtime_a_mode_and_a_new_one_after_an_error(self):
        try:
            from gamelab.sim import host
        except ImportError:
            self.skipTest("lupa missing")
        made, played = [], []

        def new_runtime(hotfix=None):
            made.append(hotfix)
            return (hotfix, len(made))

        def run(lua, msg, ults=None):
            played.append((lua, ults))
            if msg == "bad":
                raise RuntimeError("boom")
            return {"result": 1}
        eng = tool.Engines()
        with mock.patch.object(host, "new_runtime", side_effect=new_runtime), mock.patch.object(host, "load"), \
                mock.patch.object(host, "lua_shape", side_effect=lambda m: m), mock.patch.object(host, "run", side_effect=run):
            eng.play("off", "a")
            eng.play("auto", "a")
            with self.assertRaises(battle.EngineError):
                eng.play("off", "bad")
            eng.play("off", "a")
            eng.play("auto", "a")
        self.assertEqual(made, ["off", "auto", "off"])
        self.assertEqual(played, [(("off", 1), "auto"), (("auto", 2), "auto"), (("off", 1), "auto"), (("off", 3), "auto"),
                                  (("auto", 2), "auto")])


class PlayCommand(Case):
    def setUp(self):
        super().setUp()
        self.main_dir = self.root.parent / "work"
        self.pack = packs.folder("v125010", self.main_dir)
        self.pack.mkdir(parents=True)
        self.eng = FakeEngines()

    def play(self, *argv, work=None, **kw):
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work or self.pack)}), \
                mock.patch.object(tool, "Engines", return_value=self.eng):
            return self.run_main("play", "--main", str(self.main_dir), "--root", str(self.root), *argv, **kw)

    def test_rows_and_the_last_line(self):
        self.put(Wire().start("tower", 1000, level=5).end("tower", 2000, label=125010).start("tower", 3000, seed=2)
                 .end("tower", 4000))
        rc, out, err = self.play("--pack", "v125010")
        self.assertEqual((rc, err, len(out), out[-1]), (0, "", 3, "played 2"))
        self.assertEqual([json.loads(x)["kind"] for x in out[:-1]], ["start", "taken away"])
        self.assertTrue("".join(out).isascii())

    def test_no_start_of_the_pack(self):
        self.put(Wire().start("tower", 1000).end("tower", 2000))
        self.assertEqual(self.play("--pack", "v125010")[:2], (0, ["played 0"]))

    def test_usage(self):
        self.put(Wire().start("tower", 1000).end("tower", 2000))
        for argv, kw in (([], {}), (["--pack"], {}), (["--pack", "nope"], {}), (["--pac", "v125010"], {}),
                         (["--pack", "v125010", "more"], {}), (["--pack", "v125010"], {"work": self.main_dir}),
                         (["--pack", "hotupdate"], {})):
            with self.subTest(argv=argv):
                self.assertEqual(self.play(*argv, **kw)[:2], (2, []))
        self.assertEqual(self.eng.plays, [])

    def test_exit_1(self):
        for kw, word in (({"key": None}, "no request key"), ({"available": False}, "no decoded pack"), ({}, "no captured")):
            with self.subTest(word=word):
                rc, out, err = self.play("--pack", "v125010", **kw)
                self.assertEqual((rc, out), (1, []))
                self.assertIn(word, err)

    def test_a_hotfix_folder_that_is_not_whole(self):
        self.put(Wire().start("tower", 1000).end("tower", 2000, label=125010))
        (self.pack / hotfix.FOLDER).mkdir()
        (self.pack / hotfix.FOLDER / hotfix.FILE).write_bytes(b"x")
        rc, out, err = self.play("--pack", "v125010")
        self.assertEqual((rc, out, self.eng.plays), (1, [], []))
        self.assertIn("is not whole", err)
        self.assertEqual(err.count("\n"), 1)
        for word in ("foldera", str(self.main_dir)):
            self.assertNotIn(word, err)


HOT = packs.DEFAULT
HEAD = {"version": 3, "engine": "e1", "code": "c1", "packs": {HOT: {"hash": "h1", "label": None}}}


def rows_of(starts, results=(), pack=HOT, **more):
    """The rows a run would print: `results` {n of the start or (n, kind): result}, else what followed (a loss for a what-if)."""
    out, results = [], dict(results)
    for n, s in enumerate(starts):
        base = v.base_row(s, pack, "off")
        first = results.get(n, 1 if v.classify(s)[0] else 2)
        row = {**base, "result": first, "damage": 5, "seconds": 6, "enemy": f"e{n}", **v.judged(s, first)}
        if s.sequel in (v.WIN, v.LOSS):
            row["outcome_equal"] = True
        out.append({**row, **more})
        if v.what_if(s):
            kind = v.what_if(s)[0]
            out.append({**base, "kind": kind, "result": results.get((n, kind), 2), "damage": 5, "seconds": 6, "enemy": f"e{n}"})
    return out


def log_of(rows, head=HEAD):
    texts = [json.dumps(x) for x in rows]
    return "\n".join([f"verdict-head {json.dumps(head)}", *(f"verdict-row {t}" for t in texts),
                      v.end_line(json.dumps(head), texts)]).encode() + b"\n"


def good(n=0, **kw):
    return tup(n, **kw)._replace(control=2, version=LABEL, digest=f"d{n}")


class Tallied(unittest.TestCase):
    def tally(self, starts, rows, head=HEAD, here=HEAD, pack=HOT):
        return v.tally(starts, rows, head, here, lambda label: pack)

    def said(self, *a, **kw):
        t = self.tally(*a, **kw)
        return v.tally_code(t), v.tally_lines(t)

    def test_the_lines_and_the_sums(self):
        starts = [good(1, module="stage", level=5), good(2, sequel=v.LOSS), good(3, module="stage", sequel=v.NEXT)
                  ._replace(earlier_level=5), good(4, sequel=None), good(5, attempt=None), good(6, sequel=v.REFUSED)]
        rows = [x for x in rows_of(starts) if x["key"] != v.key_of(starts[4].place)]
        code, lines = self.said(starts, rows)
        self.assertEqual((code, lines), (0, [
            "verdicts from the start reply alone: right 4 of 4 captured starts (stage 2 of 2, tower 2 of 2); "
            "apart 2 (no request 1, no sequel 1)",
            "the accepted end's result, damage and seconds: equal 2 of 2",
            "the server's level changed the result in 1 of 2 starts (taken away 1 of 1, "
            "given to a later start of the same battle 0 of 1)"]))
        t = self.tally(starts, rows)
        self.assertEqual(sum(t.total.values()) + sum(t.apart.values()), len(starts))
        self.assertLessEqual(t.equal, t.ends)

    def test_only_an_accepted_end_is_counted_as_equal(self):
        for sequel in (v.REFUSED, v.NEXT):
            s = good(1, module="stage", sequel=sequel)._replace(digest=None)
            t = self.tally([s], [{**x, "outcome_equal": True} for x in rows_of([s])])
            self.assertEqual((t.equal, t.ends, sum(t.right.values())), (0, 0, 1))

    def test_a_wrong_start(self):
        t = self.tally([good(1), good(2, sequel=v.LOSS)], rows_of([good(1), good(2, sequel=v.LOSS)], {1: 1}))
        self.assertEqual((v.tally_code(t), sum(t.right.values()), sum(t.total.values())), (25, 1, 2))
        self.assertEqual(t.wrong, [f"wrong {v.key_of(('f', 0, 2))} tower, accepted loss, expected loss, "
                                   f"engine win (result 1) in 6 s, label {LABEL}"])

    def test_an_error_is_wrong(self):
        s = good(1)
        code, lines = self.said([s], [{**v.base_row(s, HOT, "off"), "error": "RuntimeError"}])
        self.assertEqual((code, lines[-1]), (25, "rows with an engine error 1"))

    def test_an_error_of_a_start_with_a_level_needs_no_what_if(self):
        s = good(1, level=5)
        t = self.tally([s], [{**v.base_row(s, HOT, "off"), "error": "RuntimeError"}])
        self.assertEqual((dict(t.missing), len(t.wrong), sum(t.of.values()), sum(t.changed.values())), ({}, 1, 1, 0))

    def test_a_row_with_no_play_never_makes_the_count_smaller(self):
        starts = [good(1), good(2, level=5), good(3, sequel=None)]
        for why in ("multi-field", "unknown group"):
            rows = rows_of(starts[:1]) + [{**v.base_row(s, HOT, "off"), "unplayed": why} for s in starts[1:]]
            code, lines = self.said(starts, rows)
            self.assertEqual(code, 1)
            self.assertIn("right 1 of 2 captured starts (tower 1 of 2); apart 1 (no sequel 1)", lines[0])
            self.assertIn("equal 1 of 2", lines[1])
            self.assertEqual(lines[3], f"not played 2 ({why} 2)")

    def test_nothing_to_count(self):
        self.assertEqual(self.said([good(1, sequel=None)], rows_of([good(1, sequel=None)]))[0], 1)

    def test_a_row_of_a_pack_the_head_does_not_have(self):
        for packs_, why in (({}, "no pack"), ({HOT: {"label": None}}, "other engine"), ({HOT: {"hash": ""}}, "other engine")):
            head = {**HEAD, "packs": packs_}
            self.assertEqual(self.said([good(1)], rows_of([good(1)]), head, head)[1][-1], f"not played 1 ({why} 1)")

    def test_the_hotfix_mode_is_the_labels(self):
        s, head = good(1), {**HEAD, "packs": {HOT: {"hash": "h1", "label": LABEL}}}
        row = rows_of([s])[0]
        self.assertEqual(self.said([s], [{**row, "hotfix": "auto"}], head, head)[0], 0)
        self.assertEqual(self.said([s], [row], head, head)[1][-1], "not played 1 (differs 1)")
        self.assertEqual(self.said([s], [{**row, "hotfix": "auto"}])[1][-1], "not played 1 (differs 1)")

    def test_the_recorded_battle_is_this_machines(self):
        s = good(1)
        row = rows_of([s])[0]
        for bad in ({**row, "digest": "x"}, {**row, "digest": None}, {k: x for k, x in row.items() if k != "digest"}):
            self.assertEqual(self.said([s], [bad])[1][-1], "not played 1 (differs 1)")

    def test_a_row_that_contradicts_itself(self):
        s = good(1)
        self.assertEqual(self.said([s], rows_of([s], right=False))[1][-1], "not played 1 (differs 1)")
        self.assertEqual(self.said([s], rows_of([s], {0: 2}, right=True))[1][-1], "not played 1 (differs 1)")

    def test_equal_needs_the_result_of_the_end(self):
        s = good(1)
        self.assertIn("equal 0 of 1", self.said([s], rows_of([s], {0: 2}))[1][1])
        self.assertIn("equal 0 of 1", self.said([s], [{**v.base_row(s, HOT, "off"), "error": "RuntimeError",
                                                       "outcome_equal": True}])[1][1])

    def test_other_code(self):
        self.assertEqual(self.said([good(1)], rows_of([good(1)]), {**HEAD, "code": "c2"})[1][-1], "not played 1 (other code 1)")

    def test_a_what_if_never_enters_the_count(self):
        s = good(1, level=5)
        for result, changed in ((1, 0), (2, 1)):
            t = self.tally([s], rows_of([s], {(0, "taken away"): result}))
            self.assertEqual((sum(t.right.values()), sum(t.total.values()), sum(t.changed.values()), t.wrong), (1, 1, changed, []))

    def test_no_row(self):
        starts = [good(1), good(2, level=5), good(3, sequel=None)]
        full = rows_of(starts)
        for rows, missing, right in ((full[1:], 1, 1), (full[:2] + full[3:], 1, 1), (full[:1] + full[2:], 1, 1),
                                     (full[:-1], 1, 2), ([], 3, 0)):
            t = self.tally(starts, rows)
            self.assertEqual((dict(t.missing), sum(t.right.values()), sum(t.total.values())), ({"no row": missing}, right, 2))
            self.assertEqual(v.tally_code(t), 1)
            self.assertIn(f"not played {missing} (no row {missing})", v.tally_lines(t))

    def test_a_start_whose_enemy_is_not_known(self):
        for why in v.NO_ENEMY:
            starts = [good(1), good(2)._replace(no_enemy=why)]
            rows = rows_of(starts)
            said = [rows[0], {**v.base_row(starts[1], HOT, "off"), "unplayed": why}]
            code, lines = self.said(starts, said)
            self.assertEqual((code, lines[-1]), (1, f"not played 1 ({why} 1)"))
            self.assertIn("right 1 of 2", lines[0])
            self.assertEqual(self.said(starts, rows)[1][-1], "not played 1 (differs 1)")  # the row has a result
            self.assertEqual(self.said([good(1), good(2)], said)[1][-1], "not played 1 (differs 1)")  # known here

    def test_another_enemy_than_the_accepted_end(self):
        for kw in ({}, {"sequel": v.LOSS}, {"level": 5}):
            s = good(0, **kw)._replace(echo="e0")
            self.assertEqual(self.said([s], rows_of([s]))[0], 0)
            code, lines = self.said([s], rows_of([s], enemy="x"))
            self.assertEqual((code, lines[-1]), (1, "not played 1 (other enemy 1)"))
            self.assertIn("right 0 of 1", lines[0])
            self.assertIn("equal 0 of 1", lines[1])
        s = good(0)._replace(echo="e0")
        self.assertEqual(self.said([s], [{**v.base_row(s, HOT, "off"), "enemy": "x", "error": "RuntimeError"}])[1][3],
                         "not played 1 (other enemy 1)")

    def test_no_pack(self):
        self.assertEqual(self.said([good(1)], [], pack="v9")[1][-1], "not played 1 (no pack 1)")

    def test_other_engine(self):
        starts = [good(1), good(2, sequel=None)]
        two = {**HEAD, "packs": {**HEAD["packs"], "v9": {"hash": "x", "label": None}}}
        for head, here in (({**HEAD, "engine": "e2"}, HEAD), (two, HEAD),
                           (two, {**two, "packs": {**two["packs"], "v9": {"hash": "y", "label": None}}})):
            code, lines = self.said(starts, rows_of(starts), head, here)
            self.assertEqual((code, lines[-1]), (1, "not played 2 (other engine 2)"))
            self.assertIn("right 0 of 1", lines[0])
        self.assertEqual(self.said(starts, rows_of(starts), HEAD, two)[0], 0)  # a pack that only this machine has

    def test_differs(self):
        s, seq = good(1), {"class": "accepted loss", "expected": "loss"}
        for change in (seq, {"expected": "loss"}, {"label": OTHER}, {"pack": "v9"}):
            with self.subTest(change=change):
                self.assertEqual(self.said([s], rows_of([s], **change))[1][-1], "not played 1 (differs 1)")
        extra = {**rows_of([s])[0], "kind": "given"}
        self.assertEqual(self.said([s], rows_of([s]) + [extra])[1][-1], "not played 1 (differs 1)")
        none = good(2, attempt=None)  # this machine has no request for it, the run had one
        self.assertIn("not played 1 (differs 1)", self.said([s, none], rows_of([s, good(2)]))[1])

    def test_rows_of_no_start(self):
        code, lines = self.said([good(1)], rows_of([good(1), good(2)]))
        self.assertEqual((code, lines[-1]), (1, "rows of no start here 1"))

    def test_not_played_goes_before_wrong(self):
        starts = [good(1), good(2)]
        self.assertEqual(self.said(starts, rows_of(starts[:1], {0: 2}))[0], 1)


class Log(unittest.TestCase):
    ROWS = rows_of([good(1), good(2, level=5)])

    def bad(self, data, word):
        with self.assertRaises(v.BadRows) as cm:
            v.parse_log(data)
        self.assertIn(word, str(cm.exception))
        self.assertNotIn("\n", str(cm.exception))

    def test_read_back(self):
        self.assertEqual(v.parse_log(log_of(self.ROWS)), (HEAD, self.ROWS))

    def test_line_ends_and_other_lines(self):
        noise = b"audit \xff\xfe read\nx verdict-row {}\nverdicts from the start\nverdict-rows 3\n"
        data = b"".join(noise + line + b"\n" for line in log_of(self.ROWS).splitlines()) + noise
        self.assertEqual(v.parse_log(data), (HEAD, self.ROWS))
        self.assertEqual(v.parse_log(data.replace(b"\n", b"\r\n")), (HEAD, self.ROWS))

    def test_no_rows(self):
        self.assertEqual(v.parse_log(log_of([])), (HEAD, []))

    def test_not_whole(self):
        head, *rows, end = log_of(self.ROWS).splitlines(keepends=True)
        self.bad(b"", "no head")
        self.bad(b"other\n", "no head")
        self.bad(b"".join(rows) + end, "no head")
        self.bad(head + head + b"".join(rows) + end, "two heads")
        self.bad(head + b"".join(rows), "no end line")
        self.bad(head + b"".join(rows)[:-20], "not readable")
        self.bad(head + b"".join(rows[1:]) + end, "does not fit")
        self.bad(head + b"".join(rows[::-1]) + end, "does not fit")
        self.bad(head + b"".join(rows) + b"verdict-end rows 9\n", "does not fit")
        self.bad(head + b"".join(rows) + end + rows[0], "after the end")
        self.bad(head + b"".join(rows) + end + end, "after the end")
        self.bad(log_of(self.ROWS + self.ROWS[:1]), "two rows of one play")

    def test_a_head_of_another_run(self):
        """The end line covers the head too."""
        head, *rest = log_of(self.ROWS, {**HEAD, "engine": "old"}).splitlines(keepends=True)
        self.bad(log_of([]).splitlines(keepends=True)[0] + b"".join(rest), "does not fit")

    def test_heads(self):
        for head, word in (({**HEAD, "version": 2}, "another version"), ({"version": 3}, "not readable"), ([], "not readable"),
                           ({**HEAD, "packs": []}, "not readable"), ({**HEAD, "packs": {HOT: 3}}, "not readable")):
            self.bad(log_of(self.ROWS, head), word)
        self.bad(b"verdict-head {\n", "not readable")
        self.bad(b"verdict-head " + b"[" * 100_000, "not readable")

    def test_rows_that_are_no_rows(self):
        row = self.ROWS[0]
        for text in ("[" * 100_000, "{", "[]", "3", "{}", json.dumps({**row, "kind": "x"}), json.dumps({**row, "result": "1"}),
                     json.dumps({**row, "unplayed": "multi-field"}), json.dumps({**row, "error": "x"}),
                     json.dumps({"key": "k", "kind": "start", "unplayed": "x"}),
                     json.dumps({"key": "k", "kind": "start", "error": "a text"}),
                     json.dumps({k: x for k, x in row.items() if k != "seconds"}),
                     json.dumps({k: x for k, x in row.items() if k != "enemy"}), json.dumps({**row, "enemy": 5})):
            with self.subTest(text=text[:80]):
                self.bad(b"verdict-head " + json.dumps(HEAD).encode() + b"\nverdict-row " + text.encode() + b"\n", "a row that")
        self.bad(b"verdict-head " + json.dumps(HEAD).encode() + b"\nverdict-row \xff\n", "not ASCII")


class Check(Case):
    """`check` on written streams in a main work folder of its own, with children that `play_rows` answers."""

    def setUp(self):
        super().setUp()
        from tools import capture_coverage, history
        self.work = self.root.parent / "afk-work"
        self.root = self.work / "captures" / "streams"
        self.root.mkdir(parents=True)
        self.eng = FakeEngines()
        self.add_pack(HOT)
        self.calls, self.digest = [], "e1"
        for x in (mock.patch.object(capture_coverage, "main_work", return_value=self.work),
                  mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}),
                  mock.patch.object(history, "engine_digest", side_effect=lambda: self.digest),
                  mock.patch.object(tool, "run_child", side_effect=self.child)):
            x.start()
            self.addCleanup(x.stop)
        self.put(Wire().start("tower", 1000, level=5).end("tower", 2000).start("tower", 3000, seed=2)
                 .end("tower", 4000, result=2).start("idolTower", 5000))

    def add_pack(self, name_, manifest=b"m"):
        d = packs.folder(name_, self.work)
        for f in ("igame/Src/game_base.luae", "igame/Pb/igame.pbe", "keys/request.key", "igame/manifest.json"):
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_bytes(manifest)
        return d

    def child(self, name_, folder, root, work):
        self.calls.append((name_, folder, root, work))
        got = tool.read_starts(root, POOL, KEY)
        rows = [json.dumps(x) for x in tool.play_rows(got, name_, work, lambda label: "off", self.eng)]
        return 0, "".join(x + "\n" for x in rows) + f"played {len(rows)}\n", ""

    def check(self, *argv):
        return self.run_main("check", *argv)

    def saved(self, lines, name_="run-1"):
        d = self.work / "pc-runs" / name_
        d.mkdir(parents=True, exist_ok=True)
        (d / "log.txt").write_bytes("\r\n".join(["opened x", *lines, ""]).encode())
        return d / "log.txt"

    def test_a_start_without_an_end_whose_capture_was_replaced(self):
        def capture(seed=5, hid=0):
            w = Wire().battle(1, LABEL).start("stage", 1000, seed=seed)
            if hid:
                w.ups.clear()
                w.seq -= 1
                up, x = w.up("stage", "round")
                x.attemptCnt = 1
                getattr(x.fields.add(), "self").slotUnits.add(slotID=1, hid=hid)
                w.ups.append(body(up.SerializeToString()))
            return w.start("stage", 2000, seed=9)
        self.eng.results = [2]
        self.put(capture())
        code, out, _ = self.check("--play")
        log = str(self.saved(out))
        self.assertEqual((code, self.check("--rows", log)[0]), (0, 0))
        for other in ({"seed": 6}, {"hid": HERO}):
            with self.subTest(other):
                self.put(capture(**other))
                code, out, _ = self.check("--rows", log)
                self.assertEqual(code, 1)
                self.assertIn("differs 1", "\n".join(out))

    def test_the_enemy_of_the_echo_is_compared(self):
        """The maze and a module of the group, from the streams to the lines."""
        m = {"id": 100, "battleMonsterID": 31, "battleGroupID": GROUP, "battleSceneID": 32}
        for wave, scene, code, last in ((31, 32, 0, "the server's level"), (77, 32, 1, "not played 1 (other enemy 1)"),
                                        (31, 77, 1, "not played 1 (other enemy 1)")):
            self.put(Wire().room("startMaze", m).start("maze", 1000, arg=lambda a: setattr(a, "mazeObjectID", 100))
                     .end("maze", 2000, enemies=((40, (wave,), scene, 0),)).start("tower", 3000).end("tower", 4000))
            rc, out, _ = self.check("--play")
            self.assertEqual(rc, code)
            self.assertTrue(out[-1].startswith(last), out[-1])
        self.put(Wire().start("tower", 3000).end("tower", 4000, enemies=((40, (13,), 12, 0),)))
        self.assertEqual(self.check("--play")[1][-1], "not played 1 (other enemy 1)")

    def test_a_cleaned_copy_gives_the_same_starts(self):
        token = b"synthetic-token"
        w = (Wire().start("stage", 1000, level=3).end("stage", 2000).start("tower", 3000, fields=2)
             .start("tower", 4000, request=False))
        login = wire.f_bytes(3, token)
        for n in (1, 11):
            login = wire.f_bytes(n, login)
        w.ups.insert(0, body(login))
        self.put(w)
        path = next(self.root.rglob("*_up.bin"))
        before = self.read()
        new, values = clean_streams.clean(path.read_bytes(), "up", KEY)
        self.assertEqual(values, [token])
        path.write_bytes(new)
        dn = path.with_name(path.name.replace("_up.bin", "_dn.bin"))
        dn.write_bytes(clean_streams.clean(dn.read_bytes(), "dn", KEY)[0])
        self.assertEqual(self.read().starts, before.starts)
        self.assertEqual(len({s.input for s in before.starts}), 3)

    RESULTS = (1, 2, 2, 2, 1)

    def test_play_and_the_same_lines_from_its_log(self):
        for results, code in ((self.RESULTS, 0), ((2, 2, 2, 2, 1), 25), ((1, 2, battle.EngineError("boom"), 2, 1), 25)):
            with self.subTest(results=results):
                self.eng = FakeEngines(*results)
                before = sorted(self.work.rglob("*"))
                rc, out, err = self.check("--play")
                self.assertEqual((rc, err), (code, ""))
                self.assertEqual(sorted(self.work.rglob("*")), before)
                self.assertEqual([x.split(" ")[0] for x in out[:7]],
                                 ["verdict-head", *["verdict-row"] * 5, "verdict-end"])
                file = self.saved(out)
                for how in (("--run", "run-1"), ("--rows", str(file))):
                    self.assertEqual(self.check(*how), (code, out[7:], ""))
                file.unlink(), file.parent.rmdir(), file.parent.parent.rmdir()

    def test_the_lines(self):
        self.eng = FakeEngines(*self.RESULTS)
        rc, out, _ = self.check("--play")
        self.assertEqual(out[7:], [
            "verdicts from the start reply alone: right 2 of 2 captured starts (tower 2 of 2); apart 1 (no sequel 1)",
            "the accepted end's result, damage and seconds: equal 0 of 2",
            "the server's level changed the result in 1 of 2 starts (taken away 1 of 1, "
            "given to a later start of the same battle 0 of 1)"])
        self.assertEqual(self.calls, [(HOT, packs.folder(HOT, self.work), self.root, self.work)])
        for word in ("foldera", UID, GROUP, SEED, HERO, self.work):
            self.assertNotIn(str(word), "\n".join(x for x in out if not x.startswith("verdict-end")))
        self.assertTrue("".join(out).isascii())

    def test_wrong(self):
        self.eng = FakeEngines(2)
        rc, out, _ = self.check("--play")
        file = self.saved(out)
        rc, out, _ = self.check("--rows", str(file), "--wrong")
        self.assertEqual((rc, len(out)), (25, 5))
        self.assertRegex(out[3], f"^wrong [0-9a-f]{{16}} tower, accepted win, expected win, engine loss .* label {LABEL}$")
        self.assertNotIn("foldera", "\n".join(out))

    def test_no_play_in_both_forms(self):
        self.eng = FakeEngines(look=(2, 11, 12, [13]))
        rc, out, err = self.check("--play")
        self.assertEqual((rc, err, out[-1]), (1, "", "not played 3 (multi-field 3)"))
        self.assertIn("right 0 of 2 captured starts (tower 0 of 2); apart 1 (no sequel 1)", out[5])
        self.saved(out)
        self.assertEqual(self.check("--run", "run-1")[:2], (1, out[5:]))

    def test_the_head_names_the_code(self):
        head = json.loads(self.check("--play")[1][0].split(" ", 1)[1])
        self.assertEqual(sorted(head), ["code", "engine", "packs", "version"])
        self.assertIn("gamelab/server/battle.py", tool.CODE_FILES)
        self.assertIn("tools/verdict.py", tool.CODE_FILES)
        for name_ in tool.CODE_FILES:
            files = {n: (tool.REPO_ROOT / n).read_bytes() for n in tool.CODE_FILES}
            files[name_] += b"#"
            with tempfile.TemporaryDirectory() as t, mock.patch.object(tool, "REPO_ROOT", Path(t)):
                for n, data in files.items():
                    (Path(t) / n).parent.mkdir(parents=True, exist_ok=True)
                    (Path(t) / n).write_bytes(data)
                self.assertNotEqual(tool._head({})["code"], head["code"])

    def test_a_pack_that_is_not_there(self):
        self.put(Wire().start("tower", 1000, seed=9).end("tower", 2000, label=125010), folder="folderb")
        self.eng = FakeEngines(*self.RESULTS)
        rc, out, _ = self.check("--play")
        self.assertEqual((rc, out[-1]), (1, "not played 1 (no pack 1)"))
        self.saved(out)
        self.assertEqual(self.check("--run", "run-1")[:2], (1, out[7:]))
        self.add_pack("v125010")
        self.eng = FakeEngines(*self.RESULTS)
        self.calls.clear()
        self.assertEqual(self.check("--play")[0], 0)
        self.assertEqual([c[0] for c in self.calls], [HOT, "v125010"])

    def test_no_pack_at_all(self):
        (packs.folder(HOT, self.work) / "keys" / "request.key").unlink()
        rc, out, err = self.check("--play")
        self.assertEqual((rc, out, self.calls), (1, [], []))
        self.assertIn("no pack is available", err)

    def test_a_child_that_fails(self):
        rows = self.child(HOT, None, self.root, self.work)[1].splitlines()
        stranger = json.dumps({**json.loads(rows[0]), "key": "0" * 16})
        full = "\n".join(rows)
        for result, printed, word in (
                ((1, "", "Traceback\nOSError: /x/y/foldera/z.bin foldera 12\n"), 0, "ended with exit 1: OSError: z.bin # #"),
                ((1, "", "OSError: C:\\\\x\\y\\z.bin"), 0, "exit 1: OSError: z.bin"),
                ((3, "\n".join(rows[:2]), ""), 2, "ended with exit 3: no message"),
                ((-9, rows[0], ""), 1, "was ended by signal 9"),
                ((0, f"{rows[0]}\n{stranger}\nplayed 2", ""), 1, "not in the list"),
                ((0, f"{rows[0]}\n{rows[0]}\nplayed 2", ""), 1, "two rows of one play"),
                ((0, "\n".join(rows[:-1]), ""), 5, "does not say how many"),
                ((0, "\n".join(rows[1:]), ""), 4, "does not say how many"),
                ((0, "", ""), 0, "does not say how many"),
                ((0, full[:50], ""), 0, "not readable")):
            with self.subTest(word=word), mock.patch.object(tool, "run_child", return_value=result):
                rc, out, err = self.check("--play")
                self.assertEqual((rc, len(out)), (1, printed + 1))
                self.assertTrue(out[0].startswith("verdict-head "))
                self.assertIn(f"pack {HOT}: ", err)
                self.assertIn(word, err)
                self.assertNotIn("foldera", err)
                self.assertNotIn("/x", err)
                self.assertNotIn("x\\", err)

    def test_the_real_child_is_told_its_pack(self):
        done = mock.Mock(returncode=0, stdout="o", stderr="e")
        mock.patch.stopall()
        with mock.patch.object(tool.subprocess, "run", return_value=done) as run:
            self.assertEqual(tool.run_child("p", Path("f"), Path("r"), Path("w")), (0, "o", "e"))
        self.assertEqual(run.call_args.args[0][1:], ["-m", "tools.verdict", "play", "--pack", "p", "--main", "w", "--root", "r"])
        self.assertEqual(run.call_args.kwargs["env"]["GAMELAB_WORK_DIR"], "f")

    def test_another_engine_or_pack_here(self):
        out = self.check("--play")[1]
        self.saved(out)
        self.digest = "e2"
        rc, out, _ = self.check("--run", "run-1")
        self.assertEqual((rc, out[-1]), (1, "not played 3 (other engine 3)"))
        self.digest = "e1"
        self.add_pack(HOT, b"other")
        self.assertEqual(self.check("--run", "run-1")[1][-1], "not played 3 (other engine 3)")

    def test_logs_that_cannot_be_read(self):
        for argv, word in ((("--run", "gone"), "scripts/pc.py fetch gone"), (("--rows", str(self.work / "gone")), "no such file")):
            rc, out, err = self.check(*argv)
            self.assertEqual((rc, out), (1, []))
            self.assertIn(word, err)
        (self.work / "pc-runs" / "bare").mkdir(parents=True)
        self.assertEqual(self.check("--run", "bare")[0], 1)
        self.saved(["verdict-row {}"])
        rc, out, err = self.check("--run", "run-1")
        self.assertEqual((rc, out, err), (1, [], "verdict check: the rows cannot be read: no head before the rows\n"))

    def test_usage(self):
        for argv in ((), ("--play", "--run", "x"), ("--run", "x", "--rows", "y"), ("--play", "--rows", "y"), ("--out", "x"),
                     ("--pla",), ("--run", "a/b"), ("--run", ".."), ("--run", "a..b"), ("--run", ""), ("--run", "a\\b"),
                     ("--play", "--wrong"), ("--wrong",), ("--play", "more"), ("--root", "x", "--play")):
            with self.subTest(argv=argv):
                self.assertEqual(self.check(*argv)[:2], (2, []))
        self.assertEqual(self.calls, [])
        self.assertIn("scripts/pc.py start NAME --tree TREE --audit -- tools.verdict check --play", self.check()[2])


class Command(Case):
    def test_the_two_lines(self):
        self.put(Wire().start("stage", 1000).start("stage", 2000, seed=2).end("stage", 3000)
                 .start("tower", 4000).end("tower", 5000, result=2).start("tower", 6000, error=True)
                 .end("maze", 7000).start("stage", 8000, seed=3).end("stage", 9000, refused=True)
                 .start("maze", 10_000).end("maze", 11_000, control=1).start("maze", 12_000, seed=4)
                 .start("stage", 13_000, seed=5).tick(113_000))
        self.assertEqual(self.lines(), [
            "captured starts: 7 in 1 streams (maze 2, stage 4, tower 1); error replies 1; seen again 0; "
            "ends with no start 1",
            "what followed: accepted win 1, accepted loss 1, refused end 1, no end then a next start 1; "
            "apart 3 (no sequel 2, not auto 1)"])

    def test_nothing_apart(self):
        self.put(Wire().start("stage", 1000).end("stage", 2000))
        self.assertTrue(self.lines()[1].endswith("; apart 0"))

    def test_no_line_names_anything(self):
        self.put(Wire().start("stage", 1000).end("stage", 2000).start("tower", 3000))
        text = "\n".join(self.lines())
        for word in ("foldera", UID, GROUP, SEED, LABEL, self.root):
            self.assertNotIn(str(word), text)

    def test_exit_1(self):
        for argv, kw, word in ((["--root", str(self.root / "gone")], {}, "not a folder"),
                               (["--root", str(self.root)], {}, "no captured start"),
                               (["--root", str(self.root)], {"key": None}, "no request key"),
                               (["--root", str(self.root)], {"available": False}, "no decoded pack")):
            with self.subTest(word=word):
                rc, out, err = self.run_main("list", *argv, **kw)
                self.assertEqual((rc, out), (1, []))
                self.assertIn(word, err)

    def test_an_unreadable_folder_is_not_named(self):
        with mock.patch.object(replay_battles, "capture_streams", side_effect=SystemExit("folder foldera failed")):
            rc, out, err = self.run_main("list", "--root", str(self.root))
        self.assertEqual((rc, out), (1, []))
        self.assertNotIn("foldera", err)

    def test_usage(self):
        for argv in ([], ["list", "--roots", "x"], ["list", "--roo", "x"], ["list", "more"], ["list", "--root"], ["other"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_main(*argv)[:2], (2, []))

    def test_captures_of_the_work_folder(self):
        try:
            from gamelab.sim import host
        except ImportError:
            self.skipTest("lupa missing")
        from tools.capture_coverage import main_work
        from tools.check_stage import _switch_to_hotupdate
        root = main_work() / "captures" / "streams"
        _switch_to_hotupdate()
        key = tool.codec.request_key()
        if not root.is_dir() or key is None or not host.available():
            self.skipTest("no captures, key or decoded pack")
        got = tool.read_starts(root, host.pool(), key)
        if not got.starts and not got.damaged:
            self.skipTest("the captures hold no start")
        self.assertEqual((got.damaged, got.orphans), (0, 0))
        for s in got.starts:
            expected, reason = v.classify(s)
            self.assertTrue((expected is None) == (reason in v.APART))


if __name__ == "__main__":
    unittest.main()
