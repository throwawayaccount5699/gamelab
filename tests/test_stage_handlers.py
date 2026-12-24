"""gamelab.server.handlers.stage (SRV-16 step 3): every reject and accept case, on a hand-built schema and a fake
engine with canned rows and outputs (no game data, no hosted engine)."""
import asyncio
import contextlib
import io
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from gamelab.framing import Framing
from gamelab.server import battle, codec
from gamelab.server.handlers import stage
from gamelab.server.offline import FRAMING, OfflineServer
from gamelab.server.registry import HANDLERS, Refuse
from tests import stage_schema as ss
from tests.test_server import KEY, SIGN_KEY, client_frame


def _extra(msg):
    msg("BtArg", ("objectID", ss.U32, ss.ONE), ("stageID", ss.U32, ss.ONE), oneof={"objectID", "stageID"})
    msg("BtField", ("self", ss.MSG, ss.ONE, "FormationTeam"), ("roundID", ss.U32, ss.ONE))


def _cs_extra(msg):
    msg("Up_StartBattleRound", ("roundID", ss.U32, ss.ONE), ("arg", ss.MSG, ss.ONE, ".msg.BtArg"),
        ("fields", ss.MSG, ss.MANY, ".msg.BtField"), ("teamID", ss.I64, ss.ONE))
    msg("Dn_StartBattleRound", ("id", 9, ss.ONE), ("roundID", ss.U32, ss.ONE), ("roundData", ss.MSG, ss.ONE, ".msg.BtData"))
    msg("Up_EndBattle", ("result", ss.U32, ss.ONE), ("damage", ss.I64, ss.ONE),
        ("rounds", ss.MSG, ss.MANY, ".msg.BtEndBattleRound"), ("output", ss.MSG, ss.ONE, ".msg.BtOutput"),
        ("clientBtVersion", 9, ss.ONE))
    msg("Dn_EndBattle", ("result", ss.U32, ss.ONE), ("arg", ss.MSG, ss.ONE, ".msg.BtArg"),
        ("hasBtRecord", ss.BOOL, ss.ONE), ("output", ss.MSG, ss.ONE, ".msg.BtOutput"),
        ("data", ss.MSG, ss.ONE, ".msg.BtData"))


def _stage_pkg(msg):
    msg("Dn_EndBattle", ("endBattle", ss.MSG, ss.ONE, ".cs_common.Dn_EndBattle"))


def classes():
    from google.protobuf import descriptor_pool, message_factory
    pool = descriptor_pool.DescriptorPool()
    pool.Add(ss._file("t_msg.proto", "msg", [], ss._msg_types))
    pool.Add(ss._file("t_msg2.proto", "msg", ["t_msg.proto"], _extra))
    pool.Add(ss._file("t_cs_common.proto", "cs_common", ["t_msg.proto"], ss._user_types))
    pool.Add(ss._file("t_cs_common2.proto", "cs_common", ["t_msg.proto", "t_msg2.proto"], _cs_extra))
    pool.Add(ss._file("t_stage.proto", "stage", ["t_cs_common2.proto"], _stage_pkg))
    cache = {}

    def cls(name):
        if name not in cache:
            cache[name] = message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
        return cache[name]
    return cls


cls = classes()
UID, STAGE, GROUP = 5, 11, 70


class FakeEngine:
    """Canned config rows and engine output; `run` records the BtMsg it was given."""

    def __init__(self):
        self.up = True
        self.rows = {STAGE: (GROUP, 3, 1, 1)}
        self.fields = {GROUP: (1, 500, 600, [7, 8])}
        self.out = {"result": 1, "damage": 40, "battleSecs": 12, "unknown": 1}
        self.fail = False
        self.runs = []
        self.buff_calls = []

    def available(self):
        return self.up

    def cls(self, name):
        return cls(name)

    def stage(self, sid):
        return self.rows.get(sid)

    def field(self, gid):
        return self.fields.get(gid)

    def buffs(self, row, when_s):
        self.buff_calls.append(when_s)
        return [(9, [4])]

    def run(self, msg):
        self.runs.append(msg)
        if self.fail:
            raise battle.EngineError("boom")
        return dict(self.out)


def login():
    u = cls("cs_common.Dn_User")(uid=UID)
    for tid in (101, 102):
        u.heroes.add(tid=tid, level=400)
    return u


def start_req(stage_id=STAGE, hids=(101, 102), round_id=1, nfields=1):
    up = cls("cs_common.Up_StartBattleRound")(roundID=round_id)
    up.arg.stageID = stage_id
    for _ in range(nfields):
        f = up.fields.add()
        for i, h in enumerate(hids, 1):
            s = f.self.slotUnits.add(slotID=i)
            s.unitKey.player.hid = h
    return up.SerializeToString()


def end_req(result=1, rounds=1, control=3, damage=40, secs=12):
    up = cls("cs_common.Up_EndBattle")(result=result, damage=damage)
    for i in range(rounds):
        up.rounds.add(roundID=i + 1, fieldTid=500, ops=[1, 2], result=result, damage=damage)
    up.output.control, up.output.battleSecs = control, secs
    return up.SerializeToString()


def make(engine=None, account=True, log=None):
    eng = engine or FakeEngine()
    lines = [] if log is None else log
    svc = stage.Battles(eng, {"user": login()} if account else None, clock=lambda: 1000.9, seed=lambda: 77,
                        battle_id=lambda: "ID" * 10, log=lines.append)
    return eng, svc, types.SimpleNamespace(store={"battles": svc}), lines


def call(fn, session, payload):
    return fn(session, {"payload": payload})


def refused(test, fn, session, payload):
    with test.assertRaises(Refuse) as cm:
        call(fn, session, payload)
    return cm.exception


class Start(unittest.TestCase):
    def test_accept_builds_the_reply(self):
        eng, svc, ses, lines = make()
        rep = cls("cs_common.Dn_StartBattleRound").FromString(call(stage.start_battle_round, ses, start_req(round_id=4)))
        self.assertEqual((rep.id, rep.roundID), ("ID" * 10, 4))
        d = rep.roundData
        self.assertEqual((d.mode, d.seed, d.groupID, d.attrRuleID, d.realUID), (battle.STAGE_MODE, 77, GROUP, 3, UID))
        self.assertEqual([h.tid for h in d.self.players[0].heroes], [101, 102])
        self.assertEqual([(b.id, list(b.params)) for b in d.self.players[0].buffs], [(9, [4])])
        self.assertEqual(eng.buff_calls, [1000])  # the clock, whole seconds
        self.assertEqual(lines, ["stage battle 1 started"])
        self.assertEqual(ses.store["stage_battle"]["group"], GROUP)

    def test_registered_not_as_fallback(self):
        from gamelab.server.registry import FALLBACKS
        self.assertIn("1143/2", HANDLERS)
        self.assertIn("1143/3", HANDLERS)
        self.assertFalse({"1143/2", "1143/3"} & FALLBACKS)

    def test_retry_replaces_the_pending_battle(self):
        _, svc, ses, lines = make()
        call(stage.start_battle_round, ses, start_req(hids=(101,)))
        first = ses.store["stage_battle"]["data"]
        call(stage.start_battle_round, ses, start_req(hids=(101, 102)))
        self.assertNotEqual(ses.store["stage_battle"]["data"], first)
        self.assertEqual(ses.store["stage_battle"]["n"], 2)
        self.assertEqual(lines, ["stage battle 1 started", "stage battle 2 started"])

    def assert_start_refused(self, session, payload, text):
        e = refused(self, stage.start_battle_round, session, payload)
        self.assertEqual(e.code, codec.UNKNOWN_REQUEST)
        self.assertTrue(e.msg.startswith("offline: "), e.msg)
        self.assertIn(text, e.msg)

    def test_no_service(self):
        self.assert_start_refused(types.SimpleNamespace(store={}), start_req(), "no account")

    def test_no_account(self):
        _, _, ses, _ = make(account=False)
        self.assert_start_refused(ses, start_req(), "no account")

    def test_engine_unavailable(self):
        eng, _, ses, _ = make()
        eng.up = False
        self.assert_start_refused(ses, start_req(), "unavailable")

    def test_payload_does_not_parse(self):
        _, _, ses, _ = make()
        self.assert_start_refused(ses, b"\x0a\xff", "does not parse")

    def test_unknown_stage(self):
        _, _, ses, _ = make()
        self.assert_start_refused(ses, start_req(stage_id=999), "unknown stage")

    def test_fields_empty_or_many(self):
        _, _, ses, _ = make()
        self.assert_start_refused(ses, start_req(nfields=0), "0 formations")
        self.assert_start_refused(ses, start_req(nfields=2), "2 formations")

    def test_group_with_more_than_one_field(self):
        eng, _, ses, _ = make()
        eng.fields[GROUP] = (2, 500, 600, [7])
        self.assert_start_refused(ses, start_req(), "2 fields")

    def test_formation_problems(self):
        _, _, ses, _ = make()
        self.assert_start_refused(ses, start_req(hids=()), battle.NO_PLAYER_UNIT)
        self.assert_start_refused(ses, start_req(hids=(101, 999)), battle.HERO_NOT_IN_LOGIN)
        self.assert_start_refused(ses, start_req(hids=(101, 101)), battle.HERO_TWICE)
        up = cls("cs_common.Up_StartBattleRound").FromString(start_req())
        up.fields[0].self.slotUnits[0].unitKey.player.uid = UID + 1
        self.assert_start_refused(ses, up.SerializeToString(), battle.OTHER_UID)


class EngineErrors(unittest.TestCase):
    def raising(self, name):
        eng, svc, ses, lines = make()

        def boom(*a):
            raise battle.EngineError("lua boom")
        setattr(eng, name, boom)
        return eng, ses, lines

    def test_start_stage_error_is_refused_1002(self):
        _, ses, lines = self.raising("stage")
        e = refused(self, stage.start_battle_round, ses, start_req())
        self.assertEqual((e.code, e.msg), (codec.UNKNOWN_REQUEST, "offline: engine error"))
        self.assertTrue(any("engine error" in x for x in lines))

    def test_start_field_error_is_refused_1002(self):
        _, ses, _ = self.raising("field")
        e = refused(self, stage.start_battle_round, ses, start_req())
        self.assertEqual(e.code, codec.UNKNOWN_REQUEST)

    def test_start_buffs_error_is_refused_1002_and_the_next_start_succeeds(self):
        eng, ses, lines = self.raising("buffs")
        e = refused(self, stage.start_battle_round, ses, start_req())
        self.assertEqual((e.code, e.msg), (codec.UNKNOWN_REQUEST, "offline: engine error"))
        self.assertTrue(any("engine error" in x for x in lines))
        del eng.buffs  # the instance attribute goes; the fake's own buffs() answers again
        call(stage.start_battle_round, ses, start_req())

    def test_real_engine_drops_the_runtime_when_the_buff_rule_fails(self):
        from tools import phase_buff
        eng = battle.Engine()
        eng._lua = object()
        line = next(i for i in range(1, 100) if i not in phase_buff.REGULAR_LINES)
        with mock.patch.object(phase_buff, "load_config", side_effect=RuntimeError("lua boom")):
            with self.assertRaises(battle.EngineError):
                eng.buffs((1, 1, 1, line), 0)
        self.assertIsNone(eng._lua)

    def test_end_field_error_is_42001(self):
        eng, svc, ses, lines = make()
        call(stage.start_battle_round, ses, start_req())

        def boom(*a):
            raise battle.EngineError("lua boom")
        eng.field = boom
        e = refused(self, stage.end_battle, ses, end_req())
        self.assertEqual((e.code, e.msg), (stage.BT_CHECK_LUA_CRASH, ""))

    def test_output_that_does_not_parse_is_42001(self):
        from google.protobuf.json_format import ParseError
        eng, svc, ses, lines = make()
        call(stage.start_battle_round, ses, start_req())
        with mock.patch.object(battle, "bt_output", side_effect=ParseError("bad")):
            e = refused(self, stage.end_battle, ses, end_req())
        self.assertEqual((e.code, e.msg), (stage.BT_CHECK_LUA_CRASH, ""))
        self.assertTrue(any("ParseError" in x for x in lines))

    def test_real_engine_drops_the_runtime_on_a_lua_error(self):
        eng = battle.Engine()

        class Lua:
            def eval(self, src):
                def f(*a):
                    raise RuntimeError("attempt to index a nil value")
                return f
        eng._lua = Lua()
        for call_ in (lambda: eng.stage(1), lambda: eng.field(1)):
            eng._lua = Lua()
            with self.assertRaises(battle.EngineError):
                call_()
            self.assertIsNone(eng._lua)


class End(unittest.TestCase):
    def started(self, **kw):
        eng, svc, ses, lines = make(**kw)
        call(stage.start_battle_round, ses, start_req())
        return eng, svc, ses, lines

    def test_accept_victory(self):
        eng, _, ses, lines = self.started()
        rep = cls("stage.Dn_EndBattle").FromString(call(stage.end_battle, ses, end_req(control=3)))
        e = rep.endBattle
        self.assertEqual(e.result, 1)
        self.assertTrue(e.arg.HasField("stageID"))
        self.assertEqual(e.arg.stageID, STAGE)
        self.assertEqual((e.output.result, e.output.damage, e.output.battleSecs, e.output.control), (1, 40, 12, 3))
        self.assertEqual(e.data.seed, 77)
        self.assertFalse(e.hasBtRecord)
        self.assertEqual(lines[-1], "stage battle 1 ended: accepted, result 1/1, damage equal, seconds equal")
        r = eng.runs[0].input.rounds[0]  # the engine got the config's field and waves
        self.assertEqual((r.fieldTid, r.sceneID, list(r.oppo.monster.monsterWaveIDs)), (500, 600, [7, 8]))

    def test_defeat_the_engine_confirms_is_accepted(self):
        eng, _, ses, lines = self.started()
        eng.out = {"result": 2, "damage": 0, "battleSecs": 5}
        rep = cls("stage.Dn_EndBattle").FromString(call(stage.end_battle, ses, end_req(result=2, damage=0, secs=6)))
        self.assertEqual(rep.endBattle.result, 2)
        self.assertEqual(lines[-1], "stage battle 1 ended: accepted, result 2/2, damage equal, seconds differs")

    def test_same_end_request_twice_gets_the_same_reply(self):
        _, _, ses, _ = self.started()
        a = call(stage.end_battle, ses, end_req())
        self.assertEqual(call(stage.end_battle, ses, end_req()), a)

    def test_result_differs_is_bt_check_failed(self):
        _, _, ses, lines = self.started()
        e = refused(self, stage.end_battle, ses, end_req(result=2))
        self.assertEqual((e.code, e.msg), (stage.BT_CHECK_FAILED, ""))
        self.assertEqual(stage.BT_CHECK_FAILED, 42003)
        self.assertIn("refused, result 2/1", lines[-1])

    def test_no_pending_battle(self):
        _, _, ses, _ = make()
        e = refused(self, stage.end_battle, ses, end_req())
        self.assertEqual(e.code, codec.UNKNOWN_REQUEST)

    def test_rounds_not_exactly_one(self):
        _, _, ses, _ = self.started()
        for n in (0, 2):
            e = refused(self, stage.end_battle, ses, end_req(rounds=n))
            self.assertEqual((e.code, e.msg), (stage.BT_CHECK_OUTPUT_INVALID, ""))
        self.assertEqual(stage.BT_CHECK_OUTPUT_INVALID, 42002)

    def test_engine_raises_then_recovers(self):
        eng, _, ses, _ = self.started()
        eng.fail = True
        e = refused(self, stage.end_battle, ses, end_req())
        self.assertEqual((e.code, e.msg), (stage.BT_CHECK_LUA_CRASH, ""))
        self.assertEqual(stage.BT_CHECK_LUA_CRASH, 42001)
        eng.fail = False  # the real Engine.run drops its runtime on a failure; the next call starts a new one
        call(stage.start_battle_round, ses, start_req())
        self.assertTrue(call(stage.end_battle, ses, end_req()))

    def test_payload_does_not_parse(self):
        _, _, ses, _ = self.started()
        e = refused(self, stage.end_battle, ses, b"\x0a\xff")
        self.assertEqual(e.code, codec.UNKNOWN_REQUEST)


class Prepare(unittest.TestCase):
    """stage.prepare: the line it prints and the store it fills, with the engine and the account read mocked."""

    def run_prepare(self, available=True, key=b"k", account=None, read=None, acct=None):
        eng = mock.Mock()
        eng.available.return_value = available
        lines, log, store = [], [], {}
        read = read or mock.Mock(return_value=account or {"user": login(), "uid": 123456789})
        with mock.patch.object(battle, "Engine", return_value=eng), \
                mock.patch("tools.accounts.read_account", read), \
                mock.patch("gamelab.sim.host.pool", return_value=object()), \
                mock.patch("gamelab.sim.host.igame_dir", return_value=Path("/x/igame-pack-1")):
            stage.prepare(store, ["d"], key, log.append, out=lines.append, account=acct)
        return store, lines, log, eng

    def test_on_line_and_service(self):
        store, lines, log, eng = self.run_prepare()
        self.assertEqual(lines, ["stage battles: on (2 heroes, pack igame-pack-1)"])
        self.assertEqual(log, lines)
        self.assertIsInstance(store["battles"], stage.Battles)
        eng.stage.assert_called_once()  # warmed
        self.assertNotIn("123456789", lines[0])

    def test_no_login_is_off_and_does_not_raise(self):
        store, lines, _, _ = self.run_prepare(read=mock.Mock(side_effect=ValueError("no login for uid 123456789")))
        self.assertEqual(lines, ["stage battles: off (no login in the replay folders)"])
        self.assertNotIn("battles", store)

    def test_two_accounts_and_no_choice_is_off_with_the_reason_and_does_not_raise(self):  # ENV-2 step 8
        from gamelab import accounts as registry
        err = registry.AccountError("2 accounts found (acct1, acct2): choose one with --acct NAME")
        store, lines, _, _ = self.run_prepare(read=mock.Mock(side_effect=err))
        self.assertEqual(lines, ["stage battles: off (2 accounts found (acct1, acct2): choose one with --acct NAME)"])
        self.assertNotIn("battles", store)

    def test_the_chosen_account_is_passed_to_the_read(self):
        read = mock.Mock(return_value={"user": login(), "uid": 123456789})
        store, lines, _, _ = self.run_prepare(read=read, acct="acct2")
        self.assertEqual(read.call_args.kwargs["acct"], "acct2")
        self.assertIn("stage battles: on", lines[0])

    def test_no_pack_is_off(self):
        store, lines, _, _ = self.run_prepare(available=False)
        self.assertTrue(lines[0].startswith("stage battles: off (no decoded pack in "), lines)
        self.assertNotIn("battles", store)

    def test_no_key_is_off(self):
        store, lines, _, _ = self.run_prepare(key=None)
        self.assertEqual(lines, ["stage battles: off (no request key)"])
        self.assertNotIn("battles", store)

    def test_any_other_error_is_off_without_its_text(self):
        store, lines, _, _ = self.run_prepare(read=mock.Mock(side_effect=RuntimeError("uid 123456789")))
        self.assertEqual(lines, ["stage battles: off (RuntimeError)"])

    def test_without_the_service_start_is_refused_no_account(self):
        e = refused(self, stage.start_battle_round, types.SimpleNamespace(store={}), start_req())
        self.assertEqual((e.code, e.msg), (codec.UNKNOWN_REQUEST, "offline: no account"))


class MainWiring(unittest.TestCase):
    """offline.main: --replay loads the service after the replay store, switches the pack folder only when
    GAMELAB_WORK_DIR is unset, and still resolves the logs first."""

    def run_main(self, argv, env=None, hot_exists=True, on_load=None):
        from gamelab.server import offline
        seen = {}
        with tempfile.TemporaryDirectory() as t:
            hot = Path(t) / "hot"
            if hot_exists:
                hot.mkdir()
            logs = Path(t) / "logs"

            def work_dir(sub=None):
                seen["env_at_logs"] = os.environ.get("GAMELAB_WORK_DIR")
                return logs

            def prepare(store, dirs, key, log, out=print, account=None):
                seen["prepare"] = (store, [str(d) for d in dirs], os.environ.get("GAMELAB_WORK_DIR"))
                seen["account"] = account
                log("stage battles: on (test)")

            patches = [mock.patch.object(offline, "work_dir", work_dir),
                       mock.patch("gamelab.paths.hotupdate_work_dir", return_value=hot),
                       mock.patch.object(offline.replay, "load", lambda folders, key: (on_load(folders) if on_load else None) or {}),
                       mock.patch.object(offline, "reply_ids", return_value={}),
                       mock.patch.object(offline.asyncio, "run", lambda c: c.close()),
                       mock.patch.object(stage, "prepare", prepare),
                       mock.patch.dict(os.environ, env or {}, clear=False)]
            with contextlib.ExitStack() as st, contextlib.redirect_stdout(io.StringIO()):
                for p in patches:
                    st.enter_context(p)
                if not env:
                    os.environ.pop("GAMELAB_WORK_DIR", None)
                offline.main(argv)
            seen["hot"], seen["logs"] = str(hot), logs
            seen["log_files"] = [p.name for p in logs.glob("*.log")] if logs.is_dir() else []
        return seen

    def test_replay_switches_to_the_hotupdate_folder_after_the_logs(self):
        seen = self.run_main(["--port", "1", "--replay", "/tmp/claude-501/x"])
        self.assertIsNone(seen["env_at_logs"])  # the log folder was resolved before the switch
        self.assertEqual(seen["prepare"][2], seen["hot"])
        self.assertEqual(len(seen["log_files"]), 1)
        self.assertEqual([Path(d).name for d in seen["prepare"][1]], ["x"])

    def test_acct_without_replay_exits_2(self):  # review fix 10
        from gamelab.server import offline
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as c:
            offline.main(["--port", "1", "--acct", "acct1"])
        self.assertEqual(c.exception.code, 2)
        self.assertIn("--replay", err.getvalue())

    def test_the_replay_store_and_prepare_read_only_the_accounts_folders(self):
        from gamelab.server import offline
        seen = {}
        loaded = []
        with mock.patch.object(offline, "account_folders", lambda f, a, k: seen.update(acct=a) or f[:1]), \
                mock.patch("gamelab.accounts.load", return_value={"acct1": 11}):
            out = self.run_main(["--port", "1", "--replay", "/tmp/claude-501/x", "/tmp/claude-501/y", "--acct", "acct1"],
                                on_load=loaded.append)
        self.assertEqual(seen["acct"], "acct1")
        self.assertEqual([[Path(d).name for d in f] for f in loaded], [["x"]])  # what replay.load was given
        self.assertEqual([Path(d).name for d in out["prepare"][1]], ["x"])

    def test_account_folders_filters_and_states_the_limit_when_it_cannot(self):
        from gamelab.server import offline
        from gamelab.sim import host
        from tools import accounts
        dirs = [Path("a"), Path("b")]
        with mock.patch("gamelab.accounts.load", return_value={"acct1": 11}), \
                mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool"), \
                mock.patch.object(accounts, "account_dirs", return_value=[dirs[0]]) as shared:
            self.assertEqual(offline.account_folders(dirs, "acct1", b"k"), [dirs[0]])
        self.assertEqual(shared.call_args.args[1], 11)
        out = io.StringIO()
        with mock.patch("gamelab.accounts.load", return_value={"acct1": 11}), \
                mock.patch.object(host, "available", return_value=False), contextlib.redirect_stdout(out):
            self.assertEqual(offline.account_folders(dirs, "acct1", b"k"), dirs)
        self.assertIn("could not filter the replay folders by account", out.getvalue())

    def test_an_unknown_acct_exits_2(self):
        from gamelab.server import offline
        with mock.patch("gamelab.accounts.load", return_value={"acct1": 11}), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as c:
            offline.main(["--port", "1", "--replay", "/tmp/claude-501/x", "--acct", "nobody"])
        self.assertEqual(c.exception.code, 2)

    def test_acct_reaches_prepare(self):  # ENV-2 step 8
        with mock.patch("gamelab.accounts.load", return_value={"acct2": 12}):  # not the machine's registry
            self.assertEqual(self.run_main(["--port", "1", "--replay", "/tmp/claude-501/x", "--acct", "acct2"])["account"],
                             "acct2")
        self.assertIsNone(self.run_main(["--port", "1", "--replay", "/tmp/claude-501/x"])["account"])

    def test_work_dir_already_set_is_not_overridden(self):
        seen = self.run_main(["--port", "1", "--replay", "/tmp/claude-501/x"], env={"GAMELAB_WORK_DIR": "/tmp/claude-501/mine"})
        self.assertEqual(seen["prepare"][2], "/tmp/claude-501/mine")

    def test_no_hotupdate_folder_leaves_the_variable_unset(self):
        seen = self.run_main(["--port", "1", "--replay", "/tmp/claude-501/x"], hot_exists=False)
        self.assertIsNone(seen["prepare"][2])

    def test_without_replay_nothing_is_loaded(self):
        seen = self.run_main(["--port", "1"])
        self.assertNotIn("prepare", seen)

    def test_log_dir_is_honoured(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_main(["--port", "1", "--log-dir", d, "--replay", "/tmp/claude-501/x"])
            self.assertEqual(len(list(Path(d).glob("server-*.log"))), 1)
            self.assertIn("stage battles: on (test)", next(Path(d).glob("server-*.log")).read_text())


class Socket(unittest.TestCase):
    def test_handler_reply_wins_over_a_replayed_one(self):
        replayed = ("1143/2", b"\x0a\x03CAP")

        async def go():
            srv = OfflineServer(KEY, sign_key=SIGN_KEY, replayed={"1143/2": replayed})
            eng = FakeEngine()
            srv.store["battles"] = stage.Battles(eng, {"user": login()}, seed=lambda: 77, battle_id=lambda: "ID" * 10)
            server = await srv.start("127.0.0.1", 0)
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            f = Framing(FRAMING)
            writer.write(f.encode(client_frame(1143, 2, start_req(round_id=6), 9)))
            await writer.drain()
            frames = []
            while not frames:
                frames += f.feed(await asyncio.wait_for(reader.read(65536), 5))
            writer.close()
            server.close()
            await server.wait_closed()
            return frames[0][1]

        from gamelab import wire
        _, _, data = codec.open_body(asyncio.run(go()), KEY)
        fields = {n: v for n, _, v in wire.parse(data)}
        self.assertEqual(fields[1], 9)
        inner = wire.parse(fields[1143])
        self.assertEqual(inner[0][0], 2)
        rep = cls("cs_common.Dn_StartBattleRound").FromString(inner[0][2])
        self.assertEqual((rep.id, rep.roundID, rep.roundData.seed), ("ID" * 10, 6, 77))
        self.assertNotEqual(inner[0][2], replayed[1])


if __name__ == "__main__":
    unittest.main()
