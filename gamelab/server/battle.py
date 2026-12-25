"""Campaign battle builders for the offline server (SRV-16): login + formation + config rows -> the messages the
game's battle engine takes and the client reads.

Why: a campaign battle is the first exchange where the server must compute something. These pure builders turn the
account (a `cs_common.Dn_User`), the client's formation (`msg.FormationTeam`) and config values into `msg.BtData`
(the start reply's `roundData`), a `msg.BtInputRound`, a `msg.BtMsg` (the engine's input) and a `msg.BtOutput` (from
the engine's Lua table). Each takes `cls`, a callable from a full message name (`"msg.BtData"`) to its class, so the
module imports neither protobuf schemas nor `lupa`, `gamelab.sim` or `tools`; `Engine` is the glue to the hosted runtime (lazy imports).

Evidence (hot-update pack, MEASURED):
- A BtData built this way from the capture's own login, the request's formation, the `Stage` row and the daily-buff
  rule equals the server's start reply byte for byte in 28 of 29 captured replies; the one difference is
  `influenceID` alone.
- A round built by `input_round` equals the server's echoed `Input` with `oppoGs` cleared in 20 of 20 recorded
  campaign battles, and the engine gives the same outcome on it, 20 of 20.
- The engine's output parsed by `bt_output` equals the server's in every field except `btSvrVersion` and `control`,
  28 of 28 battles of two streams.
READ IN CODE: `tools.lineup.ACCOUNT_PARTS` / `refresh_account` take the same player-wide parts from the login; a test
pins `player_set` to them. `lineup` stays the template-based path for the optimizer and adopts this module at its
next unavoidable re-key (editing it now would re-key every saved result).

shortcut: no `RetryCD`/`RetryCost` in the start reply, and `influenceID` stays 0.
shortcut: `hasBtRecord` false; `btSvrVersion` and `verifySecs` unset.
shortcut: no `cs.Dn.extra`, so no stage progress and no rewards.
shortcut: the engine runs on the event loop.
shortcut: one account, one pending battle.
shortcut: the account is the newest stored login of the chosen account (`offline.py --acct`, ENV-2), not the client's live state.
"""
import base64

STAGE_MODE = 17  # `BtData.mode` of a campaign battle (MEASURED: every captured start reply and recorded stage battle)

# Reasons `formation_problems` names (the text is the contract; the tests match on it).
NO_PLAYER_UNIT = "no player unit"
HERO_NOT_IN_LOGIN = "hero not in the login"
HERO_TWICE = "same hero in two slots"
OTHER_UID = "player key with another uid"


def player_set(cls, user, team, buffs):
    """`msg.BtPlayerSet` for formation `team` from login `user` (`cs_common.Dn_User`); `buffs` is [(id, [params])].
    Heroes follow the team's slot order; non-player units add no hero; artifacts the login lacks are skipped."""
    p = cls("msg.BtPlayerSet")()
    p.uid, p.isLeader = user.uid, True
    heroes = {h.tid: h for h in user.heroes}
    for s in team.slotUnits:
        if s.unitKey.WhichOneof("body") == "player" and s.unitKey.player.hid in heroes:
            p.heroes.add().CopyFrom(heroes[s.unitKey.player.hid])
    p.jobEquips.extend(user.jobEquips)
    p.epJobEquips.extend(user.epEquip.jobEquips)
    p.campTalents.extend(user.campTalent.campTalents)
    p.campPets.extend(user.campPet.campPets)
    p.magicTalents.extend(user.magicTalent.talents)
    owned = {f.tid: f for f in user.fairies}
    for f in team.fairies:
        if f.fairyID in owned:
            bf = p.fairies.add()
            bf.tid, bf.level = owned[f.fairyID].tid, owned[f.fairyID].level
    p.curAvatarSet.gender = user.avatar.gender
    for s in user.avatar.slotSets:
        if s.slotID == user.avatar.curSlotID:
            p.curAvatarSet.curAvatars.extend(s.avatars)
    for bid, params in buffs:
        b = p.buffs.add()
        b.id = bid
        b.params.extend(params)
    return p


def bt_data(cls, mode, seed, group_id, attr_rule_id, uid, player):
    """`msg.BtData` of a start reply: one player on our side, an empty `oppo` (present, so it serializes)."""
    d = cls("msg.BtData")()
    d.mode, d.seed, d.groupID, d.attrRuleID, d.realUID = mode, seed, group_id, attr_rule_id, uid
    d.self.players.add().CopyFrom(player)
    d.oppo.SetInParent()
    return d


def input_round(cls, client_round, team, field_tid, scene_id, waves):
    """`msg.BtInputRound` from the client's `BtEndBattleRound` and config values: `ops`, `result`, `damage` are the
    client's, `self` the team with `slotUnits` sorted by `slotID`, `oppo` the field's monster waves (team 1)."""
    r = cls("msg.BtInputRound")()
    r.roundID, r.fieldTid, r.sceneID = client_round.roundID, field_tid, scene_id
    r.self.CopyFrom(team)
    units = sorted(team.slotUnits, key=lambda s: s.slotID)
    del r.self.slotUnits[:]
    for u in units:
        r.self.slotUnits.add().CopyFrom(u)
    r.oppo.monster.teamID = 1
    r.oppo.monster.monsterWaveIDs.extend(waves)
    r.ops.extend(client_round.ops)
    r.result, r.damage = client_round.result, client_round.damage
    return r


def bt_msg(cls, data, rounds):
    """`msg.BtMsg` for the engine: the battle data and one input round per reported round."""
    m = cls("msg.BtMsg")()
    m.data.CopyFrom(data)
    for r in rounds:
        m.input.rounds.add().CopyFrom(r)
    return m


def _jsonable(v):
    """An engine output (Lua table as Python) as json_format takes it: bytes base64, empty tables and non-string
    keys dropped."""
    if isinstance(v, bytes):
        return base64.b64encode(v).decode()
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items() if x != {} and isinstance(k, str)}
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    return v


def bt_output(cls, engine_out, control):
    """`msg.BtOutput` from the engine's output dict, unknown keys ignored, then `control` (the client's) set."""
    from google.protobuf import json_format
    o = cls("msg.BtOutput")()
    json_format.ParseDict(_jsonable(engine_out), o, ignore_unknown_fields=True)
    o.control = control
    return o


def formation_problems(user, team):
    """Reasons the formation cannot be played from this login (an empty list means it can)."""
    out = []
    keys = [s.unitKey.player for s in team.slotUnits if s.unitKey.WhichOneof("body") == "player"]
    if not keys:
        out.append(NO_PLAYER_UNIT)
    have = {h.tid for h in user.heroes}
    seen = set()
    for k in keys:
        if k.hid not in have and HERO_NOT_IN_LOGIN not in out:
            out.append(HERO_NOT_IN_LOGIN)
        if k.hid in seen and HERO_TWICE not in out:
            out.append(HERO_TWICE)
        seen.add(k.hid)
        if k.uid and k.uid != user.uid and OTHER_UID not in out:
            out.append(OTHER_UID)
    return out


class EngineError(Exception):
    """The hosted engine raised (a Lua error, bad input); the runtime was dropped and the next call starts a new one."""


class Engine:
    """The hosted battle engine and the config rows a campaign battle needs, loaded on first use (about a second).
    `gamelab.sim.host` and `tools.phase_buff` are imported inside the methods, so importing this module needs neither
    `lupa` nor a work folder. The pack is the one `GAMELAB_WORK_DIR` names (`host.igame_dir`), in the `hotfix` mode of `host.new_runtime` (None: its default)."""

    def __init__(self, hotfix=None):
        self._hotfix = hotfix
        self._lua = None
        self._phase_config = {}

    def available(self):
        """True when the decoded pack is in the work folder."""
        from gamelab.sim import host
        return host.available()

    def _runtime(self):
        if self._lua is None:
            from gamelab.sim import host
            lua = host.new_runtime(hotfix=self._hotfix)
            host.load(lua)
            self._lua, self._phase_config = lua, {}
        return self._lua

    def cls(self, name):
        """The message class of a full name (`"msg.BtData"`) from the game's own descriptor pool."""
        from google.protobuf import message_factory
        from gamelab.sim import host
        return message_factory.GetMessageClass(host.pool().FindMessageTypeByName(name))

    def stage(self, stage_id):
        """(BattleGroupID, BattleAttrRuleID, SeasonType, StageLineType) of a `Stage` row, or None."""
        try:
            r = self._runtime().eval("""function(id)
              pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
              local r = config.StageTable[id]
              if not r then return nil end
              return r.BattleGroupID, r.BattleAttrRuleID, r.SeasonType, r.StageLineType
            end""")(stage_id)
            return tuple(int(x) for x in r) if r else None
        except EngineError:
            raise
        except Exception as e:  # a Lua error leaves the engine mid-call: start a new runtime next time
            self._lua = None
            raise EngineError(str(e)[:200]) from e

    def field(self, group_id):
        """(field_count, field_tid, scene_id, waves) of a `BattleGroup`'s first field, or None for an unknown group.
        A group with more than one field is a round per field; the caller decides (field_count says)."""
        try:
            r = self._runtime().eval("""function(gid)
              local L = ed.lookupBattleConfig
              local fields = L('BattleGroup', 'FieldIDs', gid)
              if fields == nil then return nil end
              local f = fields[1]
              local w, waves = L('BattleField', 'MonsterWaveIDs', f), {}
              for i = 1, #w do waves[i] = w[i] end
              return #fields, f, L('BattleField', 'BattleSceneID', f), waves
            end""")(group_id)
            if r is None or r[1] is None:
                return None
            return int(r[0]), int(r[1]), int(r[2]), [int(r[3][i]) for i in range(1, len(r[3]) + 1)]
        except EngineError:
            raise
        except Exception as e:  # a Lua error leaves the engine mid-call: start a new runtime next time
            self._lua = None
            raise EngineError(str(e)[:200]) from e

    def buffs(self, row, when_s):
        """[(id, [param])] of the daily buff at `when_s` (epoch seconds) for a `stage()` row: none on a regular line
        (`tools.phase_buff.REGULAR_LINES`, ASSUMED for the server as in `phase_buff.resolve`) or when no row is due."""
        from tools import phase_buff
        _, _, season, line = row
        if line in phase_buff.REGULAR_LINES:
            return []
        try:
            lua = self._runtime()
            if season not in self._phase_config:
                self._phase_config[season] = phase_buff.load_config(lua, season)
            b = phase_buff.phase_buff(self._phase_config[season], when_s, season)
        except EngineError:
            raise
        except Exception as e:  # a Lua error leaves the engine mid-call: start a new runtime next time
            self._lua = None
            raise EngineError(str(e)[:200]) from e
        return [] if b is None or b.id is None else [(b.id, [b.param])]

    def run(self, msg):
        """The engine's BtOutput as a dict for a `msg.BtMsg`. Any exception drops the runtime and raises EngineError."""
        from gamelab.sim import host
        try:
            return host.run(self._runtime(), host.lua_shape(msg))
        except Exception as e:  # a Lua error leaves the engine mid-battle: start a new runtime next time
            self._lua = None
            raise EngineError(str(e)[:200]) from e
