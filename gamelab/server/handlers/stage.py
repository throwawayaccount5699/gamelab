"""Campaign battles (SRV-16): stage.startBattleRound (`1143/2`) and stage.endBattle (`1143/3`).

Why: the first exchange where the server must compute something. The start reply carries the battle's data
(`msg.BtData`, built by gamelab.server.battle from the account, the client's formation and the `Stage` row); the end
request carries the client's claimed result, and the server decides it by running the hosted engine on the stored
battle plus the client's input, as the official server did.

Evidence (MEASURED unless tagged):
- Start reply: 28 of 29 captured replies equal ours byte for byte, the one difference being `influenceID` (step 2).
- Reply shape: `id` (opaque 20-character string), `roundID` (the request's), `roundData`; the client reads `id`,
  `roundID`, `roundData.groupID` unguarded and guards a missing `RetryCD`/`RetryCost` (READ IN CODE, hu_game_module3.lua
  155166-155257, hu_game_common2.lua 229891-229930, game_module2.lua 255455-255487).
- End reply: `stage.Dn_EndBattle` whose inner `endBattle` must always be set (indexed unguarded, hu_game_module3.lua
  155322-155413, READ IN CODE), with `result`, `arg` (the start request's), `output` (the engine's, `control` the
  client's) and `data` (the start reply's `roundData`). A disagreement is `errorx.BtCheckFailed` with no message.
- The client's reaction to the three battle-check codes (`ed.TryReportBattleLog`) is in hu_game_module1.lua
  36313-36381 (READ IN CODE).

shortcut: the pending battle (`session.store["stage_battle"]`) is one for the whole server, replaced by the next start
and never cleared, so a re-sent end request gets the same answer.
shortcut: no `RetryCD`/`RetryCost`, `influenceID` 0, `hasBtRecord` unset, no `extra` (no progress, no rewards).
ASSUMED: seeds 0 and 1 are left out of the random draw (harmless); a client `fieldTid` that differs from the config's is
logged, not refused; the mapping of "not exactly one round" to 42002 and of an engine failure to 42001.
"""
import secrets
import time

from google.protobuf.json_format import ParseError
from google.protobuf.message import DecodeError

from gamelab.server import battle, codec
from gamelab.server.registry import Refuse, handler

# errorx.Code names (schemas, LD-3: afk-work/protos/errorx_errorx.proto)
UNKNOWN_REQUEST = codec.UNKNOWN_REQUEST  # 1002 UnknownRequest
BT_CHECK_LUA_CRASH = 42001  # BtCheckLuaCrash: the engine raised (ASSUMED mapping)
BT_CHECK_OUTPUT_INVALID = 42002  # BtCheckOutputInvalid: not exactly one round reported (ASSUMED mapping)
BT_CHECK_FAILED = 42003  # BtCheckFailed: the engine's result differs from the client's (MEASURED)

MODE_NAME = "BattleMode_Stage_Normal_Single"  # enumx.BattleMode 17 (STAGE_MODE)


def _random_seed():
    return secrets.randbelow(2 ** 32 - 2) + 2


def _random_id():
    return secrets.token_hex(10)  # 20 opaque characters, like the server's


class Battles:
    """The campaign battle service, in `session.store["battles"]`. `engine` is a gamelab.server.battle.Engine (or a
    stand-in with `available`, `cls`, `stage`, `field`, `buffs`, `run`), `account` the dict `tools.lineup.read_account`
    returns (None: no account). `clock`, `seed` and `battle_id` are callables, injected by tests; `log` takes a line."""

    def __init__(self, engine, account, clock=time.time, seed=_random_seed, battle_id=_random_id, log=None):
        self.engine, self.account = engine, account
        self.clock, self.seed, self.battle_id = clock, seed, battle_id
        self.log = log or (lambda line: None)
        self.count = 0

    def start(self, store, payload):
        try:
            return self._start(store, payload)
        except battle.EngineError as e:  # the engine dropped its runtime; the client gets a reply, not a silent failure
            self.log(f"stage battle start failed: engine error: {e}")
            raise Refuse(UNKNOWN_REQUEST, "offline: engine error")

    def _start(self, store, payload):
        def no(why):
            return Refuse(UNKNOWN_REQUEST, f"offline: {why}")

        if not self.account or self.account.get("user") is None:
            raise no("no account")
        if not self.engine.available():
            raise no("battle engine unavailable")
        cls = self.engine.cls
        try:
            up = cls("cs_common.Up_StartBattleRound").FromString(payload)
        except DecodeError as e:
            raise no(f"start request does not parse ({e})")
        row = self.engine.stage(up.arg.stageID)
        if row is None:
            raise no("unknown stage")
        if len(up.fields) != 1:
            raise no(f"{len(up.fields)} formations in the start request, need 1")
        look = self.engine.field(row[0])
        if look is None:
            raise no("unknown battle group")
        if look[0] != 1:
            raise no(f"battle group with {look[0]} fields")
        user, team = self.account["user"], up.fields[0].self
        problems = battle.formation_problems(user, team)
        if problems:
            raise no("; ".join(problems))
        player = battle.player_set(cls, user, team, self.engine.buffs(row, int(self.clock())))
        data_cls = cls("msg.BtData")
        enum = data_cls.DESCRIPTOR.fields_by_name["mode"].enum_type
        mode = enum.values_by_name[MODE_NAME].number if enum is not None else battle.STAGE_MODE
        data = battle.bt_data(cls, mode, self.seed(), row[0], row[1], user.uid, player)
        self.count += 1
        bid = self.battle_id()
        store["stage_battle"] = {"n": self.count, "data": data.SerializeToString(), "team": team.SerializeToString(),
                                 "arg": up.arg.SerializeToString(), "group": row[0]}
        self.log(f"stage battle {self.count} started")
        reply = cls("cs_common.Dn_StartBattleRound")(id=bid, roundID=up.roundID)
        reply.roundData.CopyFrom(data)
        return reply.SerializeToString()

    def end(self, store, payload):
        try:
            return self._end(store, payload)
        except (battle.EngineError, ParseError) as e:  # code ASSUMED, as for the engine failure in run
            n = (store.get("stage_battle") or {}).get("n", 0)
            self.log(f"stage battle {n} ended: refused, {type(e).__name__}: {e}")
            raise Refuse(BT_CHECK_LUA_CRASH, "")

    def _end(self, store, payload):
        def no(code, why):
            return Refuse(code, f"offline: {why}" if code == UNKNOWN_REQUEST else "")

        pending = store.get("stage_battle")
        if pending is None:
            raise no(UNKNOWN_REQUEST, "no battle was started")
        cls = self.engine.cls
        try:
            up = cls("cs_common.Up_EndBattle").FromString(payload)
        except DecodeError as e:
            raise no(UNKNOWN_REQUEST, f"end request does not parse ({e})")
        n = pending["n"]
        if len(up.rounds) != 1:
            self.log(f"stage battle {n} ended: refused, {len(up.rounds)} rounds reported")
            raise no(BT_CHECK_OUTPUT_INVALID, "rounds")
        look = self.engine.field(pending["group"])
        if look is None:
            raise no(UNKNOWN_REQUEST, "unknown battle group")
        data = cls("msg.BtData").FromString(pending["data"])
        team = cls("msg.FormationTeam").FromString(pending["team"])
        client_round = up.rounds[0]
        if client_round.fieldTid != look[1]:
            self.log(f"stage battle {n}: client fieldTid differs from the config's")
        msg = battle.bt_msg(cls, data, [battle.input_round(cls, client_round, team, look[1], look[2], look[3])])
        try:
            out = self.engine.run(msg)
        except battle.EngineError as e:
            self.log(f"stage battle {n} ended: refused, engine error: {e}")
            raise no(BT_CHECK_LUA_CRASH, "engine")
        result = out.get("result", 0)
        same_damage = out.get("damage", 0) == up.damage
        same_secs = out.get("battleSecs", 0) == up.output.battleSecs
        verdict = "accepted" if result == up.result else "refused"
        self.log(f"stage battle {n} ended: {verdict}, result {up.result}/{result}, "
                 f"damage {'equal' if same_damage else 'differs'}, seconds {'equal' if same_secs else 'differs'}")
        if verdict == "refused":
            raise no(BT_CHECK_FAILED, "result")
        reply = cls("stage.Dn_EndBattle")()
        end = reply.endBattle
        end.SetInParent()
        end.result = result
        end.arg.SetInParent()
        end.arg.ParseFromString(pending["arg"])
        end.output.CopyFrom(battle.bt_output(cls, out, up.output.control))
        end.data.CopyFrom(data)
        return reply.SerializeToString()


@handler("1143/2")
def start_battle_round(session, req):
    svc = session.store.get("battles")
    if svc is None:
        raise Refuse(UNKNOWN_REQUEST, "offline: no account")
    return svc.start(session.store, req["payload"])


@handler("1143/3")
def end_battle(session, req):
    svc = session.store.get("battles")
    if svc is None:
        raise Refuse(UNKNOWN_REQUEST, "offline: no account")
    return svc.end(session.store, req["payload"])


def prepare(store, dirs, key, log, out=print, account=None):
    """Load the campaign battle service into `store["battles"]` from the replay folders `dirs` (SRV-16 step 4): the
    account is the newest login stored there (tools.lineup.read_account), the engine is warmed so the first battle
    does not wait for it. `account` is the registered name (`--acct`); with two accounts in the folders and no name,
    stage battles are off and the reason says so. Prints one line, `stage battles: on (N heroes, pack <folder>)` or `stage battles: off
    (<reason>)`, and never raises; the line carries no uid. The pack is the one `GAMELAB_WORK_DIR` names."""
    def off(why):
        out(f"stage battles: off ({why})")
        log(f"stage battles: off ({why})")

    try:
        from gamelab.sim import host
        from tools import accounts
        eng = battle.Engine()
        if not eng.available():
            return off(f"no decoded pack in {host.igame_dir()}")
        if key is None:
            return off("no request key")
        try:
            account = accounts.read_account(dirs, host.pool(), key, acct=account)
        except accounts.registry.AccountError as e:
            return off(str(e))
        except ValueError:
            return off("no login in the replay folders")
        eng.stage(0)  # loads the runtime and the Stage config
        store["battles"] = Battles(eng, account, log=log)
        line = f"stage battles: on ({len(account['user'].heroes)} heroes, pack {host.igame_dir().name})"
        out(line)
        log(line)
    except Exception as e:  # never stops the server: the handlers then refuse with "no account"
        off(type(e).__name__)
