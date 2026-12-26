"""Rebuild a local-arena (Arena of Heroes) battle from the opponent list the client was shown (OPT-42).

    GAMELAB_WORK_DIR=<work folder whose igame/ is the pack the battles ran on> \\
        python -m tools.arena check [DIR ...]

Why: the only request that draws an opponent list, `local_arena.refreshOppo`, spends a ticket, so a tool may not send
it. The list the client already holds (`refreshOppo`, `queryOppo` and `challenge` replies, `OppoEntry`) carries each
opponent's whole battle input (`OppoUser.btUser` and `formations`). This module turns one list entry into the
`msg.BtData` and the round team the server sends for that opponent, so the hosted engine can play it. Pure builders
first (messages in, messages out, no game data), then `check`, which counts how many captured challenges they
reproduce. Lua owns the battle (`gamelab.sim.host`); Python only copies fields.

Evidence (hot-update pack, 14 recorded challenges):
- Opponent player: `BtData.oppo.players[0]` equals `oppo_player(entry.btUser)` byte for byte (MEASURED, 14 of 14).
- Whole BtData: mode = `BattleGroup.Mode` of `OppoUser.battleGroup`, groupID = that group, stdLvID = Param
  `LocalArena_StdLevelID` (READ IN CODE, game_module2.lua 65288-65296), realUID = the own uid, the server's own side
  and seed kept: equal (MEASURED, 14 of 14).
- Opponent team: `formations[0]` sorted by slotID descending equals the server's round team (MEASURED, 11 of 14). The
  other 3 hold one hero key on two squares: the server keys one square as that hero's subordinate. Exactly one of the
  two placements is the server's; the square is not a function of slot number or list order (MEASURED, 3 of 3).
  `oppo_teams` therefore returns both placements, `sub-high` (the higher square is the subordinate) and `sub-low`.
- Own player: equals a rebuild from the login `Dn_User` (`own_player`, the parts of `lineup.ACCOUNT_PARTS`) in the
  challenges whose capture has a login; own team: the login's `formations` entry of type `LocalArena_Atk` whose `id`
  is the opponent's battle group equals the request's team.
- Round: `fieldTid` and `sceneID` are the group's first field and its scene; `oppoGs` does not decide the result.

`play` (step 2) plays the opponents of the captured lists (`refreshOppo` and `queryOppo` replies; `--list newest|all`)
against the account's saved attack formation: the login is the newest in the DIRs, else `--account-from`; each
distinct entry (`battle_key`: `btUser`, `formations`, `battleGroup`) is played on `--seeds K` seeds per placement through
`host.run`. A two-square hero is played both ways and the seeds on which the placements disagree are counted (the
client puts the subordinate on the square whose formation entry carries `extra.superior`, READ IN CODE
hu_game_common2.lua:239933-239938; which square that is was not found). Entries that cannot be played are counted by
name (robot, multi-team, group not single-field, no saved attack formation, a Rebuild reason); a host error is
counted, a fresh runtime follows and the exit code is 1. Then every arena-mode `BtRecord` in the DIRs is replayed as
recorded (`records: R of N`). Counts and list positions only; `--show` adds names locally. JSON goes to
`<main work>/arena/results/play-<UTC>.json`.

`fetch plan|run` (step 5) reads the arena through `gamelab.client.session.ArenaSession`, which sends only
`openPanel`, `queryOppo` (when the panel says `isChallenging`), `queryHis` and `queryBtRecord`, never anything that
spends a ticket (that `queryOppo` and `queryHis` change nothing is ASSUMED: neither is in a capture, and the client
sends nothing after them). The transport itself refuses every other frame (`allowed_ids`: the logins, the heartbeat and
these four), so the client's own Lua cannot send one on its own. The first `openPanel`
of a week carries the report, pays its reward and removes the flag `LocalArena_WeeklyReport` (MEASURED, 1 of 1), so the
game should be the one to open it. The run stops before any panel when the login holds that flag or lists no flag at all
(exit 17), and right after the first panel if that one carries a `weeklyReport` all the same (exit 12). A live run also
needs `--open-panel` (exit 2 without it): after the weekly reset, open the arena in the game first, then run the fetch.
Options: `--what oppos history` (default both), `--max-records` (default 20), `--pace` (at
least 2), `--max-requests` (default 30) and `--live` or `--to 127.0.0.1:PORT`. The request count is 2 logins + the
panel + `queryOppo` (with `oppos`) + `queryHis` and one `queryBtRecord` per record (with `history`) + the second panel:
26 at the defaults. `plan` touches no network. `run` reuses `tools.fetch_records` (template, first_gate,
session_folder, make_transport) and writes the stream files to `<main work>/arena/sessions/fetch-<UTC>/` (an empty folder is
removed; `<main work>` as `play` reads it, whatever GAMELAB_WORK_DIR says); ids already stored are those of the
`queryBtRecord` replies in earlier folders there. Prints counts only.
Exit codes are `tools.fetch_records`' plus 11 (`state`: the ticket count, challenge flag or refresh count differs
between the two panels). Bad arguments exit 2 before any file or socket is touched.

`check` handles each capture folder on its own (default: every folder of `<main work>/captures/streams`) and prints
only counts. A challenge is a `challenge` request with its reply (paired by `cliSeq`) and the entry of the newest
earlier list whose uid is the request's `oppoUid`. A rebuild that cannot be done raises `Rebuild` with a named reason.

`census` (OPT-48, `tools/arena_events.py`) reads every folder of the account and counts how the arena messages follow the
rules the advice rests on: the score step, the ticket spent at the draw, the saved team sent. It plays no battle; exit 1
when a recorded score change breaks the rule.

`advise` (OPT-48, `tools/arena_advise.py`) plays the opponents of the newest list in the DIRs against the saved attack
team of each one's map on held-out seeds and prints which is worth the most expected points; `advise --backtest` checks
that against the recorded battles. JSON goes to `<main work>/arena/results/`.
"""
import argparse
import math
import sys
from collections import Counter, namedtuple
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import accounts, fetch_records  # noqa: E402

LIST_BODIES = ("refreshOppo", "queryOppo", "challenge")  # replies that carry an `oppos` list
ATK_TYPE = "FormationType_LocalArena_Atk"  # the enumx.FormationType value of the saved attack formation


class Rebuild(Exception):
    """A rebuild that cannot be done; `reason` names why (counted by name, never swallowed)."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def oppo_player(bt_user, cls):
    """The `msg.BtPlayerSet` of the opponent from the list entry's `OppoUser.btUser`: uid, `isLeader` true,
    `curAvatarSet` from `btAvatarSet` (unset when the entry has none), heroes, jobEquips, epJobEquips, campTalents,
    campPets and magicTalents in the entry's order, fairies as tid and level (`arg` unset). `voidRentHeroes` are not
    carried. `cls`: full message name to class."""
    p = cls("msg.BtPlayerSet")()
    p.uid = bt_user.uid
    p.isLeader = True
    if bt_user.HasField("btAvatarSet"):
        p.curAvatarSet.CopyFrom(bt_user.btAvatarSet)
    for name in ("heroes", "jobEquips", "epJobEquips", "campTalents", "campPets", "magicTalents"):
        getattr(p, name).extend(getattr(bt_user, name))
    for f in bt_user.fairies:
        p.fairies.add(tid=f.tid, level=f.level)
    return p


def oppo_teams(formation, sub_of):
    """[(label, FormationTeam)]: the round teams an opponent's `formations[0]` can be. Units sorted by slotID
    descending, an existing `subordinate` key untouched, `teamID`, `fairies` and `leader` copied. One hero key on two
    squares gives two teams, `sub-high` and `sub-low`: the higher or the lower of the two squares is keyed as the
    hero's subordinate `{uid, tid = sub_of(hid), superior.player}`. Any other team gives one, `placement`.
    Raises Rebuild for an empty formation, a key on three squares, two heroes each on two squares and a `sub_of`
    that returns None."""
    units = sorted(formation.slotUnits, key=lambda u: -u.slotID)
    if not units:
        raise Rebuild("empty formation")
    seen = Counter((u.unitKey.player.uid, u.unitKey.player.hid) for u in units
                   if u.unitKey.WhichOneof("body") == "player")
    if any(n > 2 for n in seen.values()):
        raise Rebuild("a hero key on three squares")
    doubled = sorted(k for k, n in seen.items() if n > 1)
    if len(doubled) > 1:
        raise Rebuild("two heroes each on two squares")
    base = type(formation)()
    base.teamID = formation.teamID
    base.fairies.extend(formation.fairies)
    if formation.HasField("leader"):
        base.leader.CopyFrom(formation.leader)

    def team(sub_square):
        t = type(formation)()
        t.CopyFrom(base)
        for u in units:
            x = t.slotUnits.add()
            x.CopyFrom(u)
            if u is sub_square:
                player = type(u.unitKey.player)()
                player.CopyFrom(u.unitKey.player)
                x.unitKey.Clear()
                s = x.unitKey.subordinate
                s.uid, s.tid = player.uid, tid
                s.superior.player.CopyFrom(player)
        return t

    if not doubled:
        return [("placement", team(None))]
    tid = sub_of(doubled[0][1])
    if tid is None:
        raise Rebuild("no subordinate unit in the config")
    two = [u for u in units if u.unitKey.WhichOneof("body") == "player"
           and (u.unitKey.player.uid, u.unitKey.player.hid) == doubled[0]]  # descending: the higher square first
    return [("sub-high", team(two[0])), ("sub-low", team(two[1]))]


def own_player(user, team, cls):
    """The own `msg.BtPlayerSet` from the login `Dn_User` `user` and the team: uid, `isLeader`, the avatar gender and
    the avatars of the slot set `curSlotID`, the roster `Hero` of each `player` slot in slot order (subordinate and
    pet slots add no hero), the account parts of `lineup.ACCOUNT_PARTS` and one fairy per team fairy with its level
    from `user.fairies`. Raises Rebuild for a hero missing from the roster, an artifact missing from `fairies` and an
    avatar slot set the login lacks."""
    p = cls("msg.BtPlayerSet")()
    p.uid = user.uid
    p.isLeader = True
    a = user.avatar
    slot = next((s for s in a.slotSets if s.slotID == a.curSlotID), None)
    if slot is None:
        raise Rebuild("no avatar slot set in the login")
    p.curAvatarSet.gender = a.gender
    p.curAvatarSet.curAvatars.extend(slot.avatars)
    roster = {h.tid: h for h in user.heroes}
    for u in sorted(team.slotUnits, key=lambda u: u.slotID):
        if u.unitKey.WhichOneof("body") == "player":
            if u.unitKey.player.hid not in roster:
                raise Rebuild("hero not in the login roster")
            p.heroes.add().CopyFrom(roster[u.unitKey.player.hid])
    p.jobEquips.extend(user.jobEquips)
    p.epJobEquips.extend(user.epEquip.jobEquips)
    p.campTalents.extend(user.campTalent.campTalents)
    p.campPets.extend(user.campPet.campPets)
    p.magicTalents.extend(user.magicTalent.talents)
    owned = {f.tid: f.level for f in user.fairies}
    for f in team.fairies:
        if f.fairyID not in owned:
            raise Rebuild("artifact not in the login's fairies")
        p.fairies.add(tid=f.fairyID, level=owned[f.fairyID])
    return p


def saved_attack_team(user, group, pool):
    """The `FormationTeam` of the login's `formations` entry of type `FormationType_LocalArena_Atk` (the enum value
    read from `pool`) whose `id` is `group`; None when there is none; Rebuild when the entry has more than one team."""
    want = pool.FindEnumTypeByName("enumx.FormationType").values_by_name[ATK_TYPE].number
    for f in user.formations:
        if f.type == want and f.id == group:
            if len(f.formationTeams) != 1:
                raise Rebuild("saved attack formation with more than one team")
            return f.formationTeams[0]
    return None


def arena_data(cls, mode, group, std_level, own_uid, seed, self_side, oppo):
    """The `msg.BtData` of an arena battle: mode, groupID, stdLvID, realUID, seed, the own side `self_side`
    (`msg.BtSelf`) and the opponent's player `oppo` (`msg.BtPlayerSet`). Nothing else is set."""
    d = cls("msg.BtData")()
    d.mode, d.groupID, d.stdLvID, d.realUID, d.seed = mode, group, std_level, own_uid, seed
    d.self.CopyFrom(self_side)
    d.oppo.players.add().CopyFrom(oppo)
    return d


def arena_msg(cls, data, field, scene, self_team, oppo_team):
    """The `msg.BtMsg` the verifier runs: `data` with `isBackstage` false and one round (roundID 1, `fieldTid` and
    `sceneID` from the config, the own team, `oppo.team`). `selfGs`, `oppoGs` and `ops` stay unset."""
    m = cls("msg.BtMsg")()
    m.data.CopyFrom(data)
    m.data.isBackstage = False
    r = m.input.rounds.add()
    r.roundID, r.fieldTid, r.sceneID = 1, field, scene
    r.self.CopyFrom(self_team)
    r.oppo.team.CopyFrom(oppo_team)
    return m


Challenge = namedtuple("Challenge", "seq ms request reply entry login")


def challenges(up, dn, pool, key):
    """[Challenge] of one gate connection: every `challenge` request of the `up` stream with its reply in `dn` (paired
    by `cliSeq`), `entry` the `OppoUser` of the newest earlier list (`refreshOppo`, `queryOppo`, `challenge` replies)
    whose uid is the request's `oppoUid` (None when there is none, or it is a robot), `login` the newest earlier
    `Dn_User` with heroes (None when there is none). `request` is the `Up_Challenge`, `reply` the `Dn_Battle`."""
    from tools import lineup
    reqs = {m.cliSeq: m.localArena.challenge for m in lineup._messages(up, pool, key, "cs.Up")
            if m.WhichOneof("req") == "localArena" and m.localArena.WhichOneof("body") == "challenge"}
    lists, login, out = [], None, []
    for m in lineup._messages(dn, pool, key, "cs.Dn"):
        if m.DESCRIPTOR.full_name != "cs.Dn" or m.WhichOneof("reply") is None:
            continue
        users = [u for u in lineup._find(m, "cs_common.Dn_User") if len(u.heroes)]
        if m.WhichOneof("reply") == "localArena":
            body = m.localArena.WhichOneof("body")
            if body == "challenge" and m.cliSeq in reqs:
                uid = reqs[m.cliSeq].battle.arg.LocalArenaArg.oppoUid
                entry = None
                for oppos in reversed(lists):
                    entry = next((e.user for e in oppos if e.WhichOneof("body") == "user"
                                  and e.user.btUser.uid == uid), None)
                    if entry is not None:
                        break
                out.append(Challenge(m.cliSeq, m.svrMs, reqs[m.cliSeq], m.localArena.challenge, entry, login))
            if body in LIST_BODIES:
                lists.append(list(getattr(m.localArena, body).oppos))
        if users:
            login = users[-1]
    return out


def classes(pool):
    """A callable from a full message name to its class in `pool`."""
    from google.protobuf import message_factory
    cache = {}

    def cls(name):
        if name not in cache:
            cache[name] = message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
        return cache[name]
    return cls


READ_CONFIG = """function(g)
  pcall(function() ed.ConfigMgr:LoadConfigFile('Param') end)
  local L = ed.lookupBattleConfig
  local f = L('BattleGroup', 'FieldIDs', g)
  local sid = enum and enum.ParamName and enum.ParamName.LocalArena_StdLevelID
  return L('BattleGroup', 'Mode', g), f and #f or 0, f and f[1], f and L('BattleField', 'BattleSceneID', f[1]),
         sid and ed.lookupDataTable('Param', 'Value', sid)
end"""


def sub_lookup(lua):
    """A function `hero -> its first subordinate tid or None` through `lineup.subordinate_tids` (OPT-58). Arena plays one
    subordinate unit per hero (`oppo_teams` refuses a hero key on three squares by name): a hero with two entries
    still gives its first."""
    from tools import lineup
    tids = lineup.subordinate_tids(lua)
    return lambda hid: next(iter(tids(hid)), None)


def group_config(lua, group):
    """(mode, fields, field, scene, std level) of a BattleGroup from the game's own config tables (the hosted
    runtime `lua`); Rebuild when the group is not in the config."""
    mode, n, field, scene, std = lua.eval(READ_CONFIG)(group)
    if mode is None:
        raise Rebuild("group not in the config")
    return mode, n, field, scene, std


def check(dirs):
    """Run the rebuild checks on every capture folder in `dirs` and print the counts. Returns (counts, ok): ok when
    every challenge's opponent player, BtData and team are byte-equal, every own player and team from a login are, and
    every rebuilt battle replays to the recorded result."""
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import modes, replay_battles
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    cls = classes(pool)
    lua = host.new_runtime()
    host.load(lua)
    sub_of = sub_lookup(lua)
    n = Counter()
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            up = dn.with_name(dn.name.replace("_dn", "_up"))
            for c in challenges(up, dn, pool, key):
                n["all"] += 1
                _one(n, c, cls, pool, lua, sub_of, host, modes, replay_battles)
    print(f"arena challenges: {n['all']}")
    print(f"opponent player byte-equal: {n['player']} of {n['all']}")
    print(f"opponent team byte-equal: {n['team']} of {n['all']} ({n['one']} one placement, {n['two']} one of two)")
    print(f"BtData byte-equal with the server's own side: {n['data']} of {n['all']}")
    print(f"own player from the login: {n['own']} of {n['own_all']} ({n['own_none']} without a login)")
    print(f"own team is the saved attack formation: {n['saved']} of {n['own_all']}")
    print(f"rebuilt battle replays to the recorded result: {n['replay']} of {n['all']}")
    print(f"other placement replays: {n['other']} of {n['other_all']}")
    every = n["all"]
    ok = (n["player"] == n["data"] == n["team"] == n["replay"] == every
          and n["own"] == n["saved"] == n["own_all"])
    return n, ok


def _one(n, c, cls, pool, lua, sub_of, host, modes, replay_battles):
    data = c.reply.reply.data
    out = c.reply.reply.output
    if c.entry is None:
        n["no_entry"] += 1
        return
    e = c.entry
    player = oppo_player(e.btUser, cls)
    n["player"] += player.SerializeToString() == data.oppo.players[0].SerializeToString()
    group = e.battleGroup
    mode, fields, field, scene, std = group_config(lua, group)
    uid = data.self.players[0].uid
    built = arena_data(cls, mode, group, std, uid, data.seed, data.self, player)
    n["data"] += built.SerializeToString() == data.SerializeToString()
    server_team = out.rounds[0].Input.oppo.team.SerializeToString()
    teams = oppo_teams(e.formations[0], sub_of)
    hits = [i for i, (_, t) in enumerate(teams) if t.SerializeToString() == server_team]
    if len(hits) == 1:
        n["team"] += 1
        n["one" if len(teams) == 1 else "two"] += 1
    own_team = c.request.battle.fields[0].self
    if c.login is None:
        n["own_none"] += 1
        self_side = data.self
    else:
        n["own_all"] += 1
        p = own_player(c.login, own_team, cls)
        n["own"] += p.SerializeToString() == data.self.players[0].SerializeToString()
        saved = saved_attack_team(c.login, group, pool)
        n["saved"] += saved is not None and saved.SerializeToString() == own_team.SerializeToString()
        self_side = cls("msg.BtSelf")()
        self_side.CopyFrom(data.self)
        self_side.players[0].CopyFrom(p)
    played = []
    for i, (label, t) in enumerate(teams):
        built = arena_data(cls, mode, group, std, uid, data.seed, self_side, player)
        msg = arena_msg(cls, built, field, scene, own_team, t)
        try:
            with modes.quiet():
                o = host.run(lua, host.lua_shape(msg))
            got = replay_battles.outcome_of_engine(o)
        except Exception:
            got = None
        played.append(got)
    want = replay_battles.outcome_of_proto(out)
    if len(hits) == 1:
        n["replay"] += played[hits[0]] == want
        if len(teams) == 2:
            n["other_all"] += 1
            n["other"] += played[1 - hits[0]] == want


ARENA_MODE = 11  # BtData.mode of every captured arena battle (MEASURED, 14 of 14)
NOT_PLAYED = ("robot", "multi-team", "group not single-field", "no saved attack formation")


def list_replies(dirs, pool, key):
    """[(svrMs, order, [OppoEntry])] of every `refreshOppo` and `queryOppo` reply in the `_dn.bin` streams of `dirs`,
    in read order."""
    from tools import lineup
    out, n = [], 0
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                n += 1
                if m.DESCRIPTOR.full_name == "cs.Dn" and m.WhichOneof("reply") == "localArena":
                    body = m.localArena.WhichOneof("body")
                    if body in ("refreshOppo", "queryOppo"):
                        out.append((m.svrMs, n, list(getattr(m.localArena, body).oppos)))
    return out


def newest_login(dirs, pool, key, uid=None):
    """The newest `Dn_User` with heroes (by the reply's server time) in the streams of `dirs`, or None. With `uid`,
    only that account's logins count."""
    from tools import lineup
    best, n = None, 0
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                n += 1
                if m.DESCRIPTOR.full_name != "cs.Dn":
                    continue
                for u in lineup._find(m, "cs_common.Dn_User"):
                    if uid is not None and u.uid != uid:
                        continue
                    if len(u.heroes) and (best is None or (m.svrMs, n) >= best[0]):
                        best = ((m.svrMs, n), u)
    return best[1] if best else None


def battle_key(e):
    """What makes two list entries the same opponent to play: a user's `btUser`, `formations` and `battleGroup` (rank,
    score and summary change between lists, MEASURED: 38 entries of 14 lists, 35 by this key), a robot's whole entry."""
    if e.WhichOneof("body") != "user":
        return e.SerializeToString()
    u = e.user
    return (u.btUser.SerializeToString(), u.battleGroup, tuple(f.SerializeToString() for f in u.formations))


def distinct_entries(replies, which):
    """[(list number, position, OppoEntry)] of the distinct entries (`battle_key`) of the lists (`newest`: the one with the latest
    server time; `all`: every list), each at its first list and position, lists in server-time order."""
    ordered = sorted(replies, key=lambda r: (r[0], r[1]))
    if which == "newest":
        ordered = ordered[-1:]
    seen, out = set(), []
    for li, (_, _, oppos) in enumerate(ordered, 1):
        for pos, e in enumerate(oppos, 1):
            k = battle_key(e)
            if k not in seen:
                seen.add(k)
                out.append((li, pos, e))
    return out


def arena_records(dirs, pool, key):
    """[(BtData, BtOutput)] of the distinct arena-mode battles in `btrecord` replies of `dirs`."""
    from tools import replay_battles
    seen, out = set(), []
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            try:
                found = list(replay_battles.battles_in(dn, pool, key))
            except Exception:  # not a gate stream
                continue
            for _, path, data, o in found:
                k = data.SerializeToString()
                if "btrecord" in path and data.mode == ARENA_MODE and k not in seen:
                    seen.add(k)
                    out.append((data, o))
    return out


def prepare(e, login, pool, cls, config_of, sub_of, own_cache):
    """(OppoUser, (mode, field, scene, std level), own team, own `BtSelf`, [(label, team)]) to play list entry `e`
    against the saved attack formation of `login`; Rebuild with the reason it cannot be played: `robot`,
    `multi-team` (not exactly one formation), `group not single-field`, `no saved attack formation`, or the reason
    of the builders. `config_of(group)` is `group_config`'s tuple; `own_cache` {group: (team, side)} is filled."""
    if e.WhichOneof("body") != "user":
        raise Rebuild("robot")
    u = e.user
    if len(u.formations) != 1:
        raise Rebuild("multi-team")
    group = u.battleGroup
    mode, fields, field, scene, std = config_of(group)
    if fields != 1:
        raise Rebuild("group not single-field")
    if group not in own_cache:
        team = saved_attack_team(login, group, pool)
        if team is None:
            raise Rebuild("no saved attack formation")
        side = cls("msg.BtSelf")()
        side.players.add().CopyFrom(own_player(login, team, cls))
        own_cache[group] = (team, side)
    team, side = own_cache[group]
    return u, (mode, field, scene, std), team, side, oppo_teams(u.formations[0], sub_of)


def choose_account(args, dirs, pool, key, explicit):
    """(name, uid, dirs) for `play`. The uid is `--acct`'s, else the one account the folders hold (two accounts and no
    choice raise AccountError); name is the registered name or None. Folders the account does not own are dropped
    from the default list (the account's own sessions); explicit DIRs are used as given. Folders with no evidence
    stay when the folders hold one account only (`accounts.account_dirs`, the rule of tools.modes). The accounts are
    those of the folders and of the `--account-from` folders; with no gate evidence in any, those of the logins."""
    from tools import lineup
    registry = accounts.registry
    table = registry.load()
    extra = lineup.account_folders([], args.account_from) if getattr(args, "account_from", None) else []
    seen = sorted({u for d in [*dirs, *extra] for u in accounts.folder_uids(d, pool, key)})
    if not seen:
        seen = sorted(login_uids([*dirs, *extra], pool, key))
    uid = registry.pick(table, seen, args.acct)
    name = registry.name_of(table, uid) if uid is not None else None
    if uid is None or explicit:
        return name, uid, dirs
    return name, uid, accounts.account_dirs(dirs, uid, pool, key)


def login_uids(dirs, pool, key):
    """The uids of the `Dn_User` replies with heroes in the streams of `dirs`."""
    from tools import lineup
    out = set()
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                if m.DESCRIPTOR.full_name == "cs.Dn":
                    out.update(u.uid for u in lineup._find(m, "cs_common.Dn_User") if len(u.heroes))
    return out


def play(args):
    """The `play` command; returns the exit code."""
    import datetime
    import json
    from google.protobuf import message_factory
    from gamelab.paths import ensure_outside_repo
    from gamelab.server import codec
    from gamelab.sim import host, rng
    from tools import capture_coverage, lineup, modes, replay_battles
    work = capture_coverage.main_work()
    dirs = [Path(d) for d in args.dirs]
    if not dirs:
        sessions = sessions_dir()
        dirs = sorted(p for p in sessions.iterdir() if p.is_dir()) if sessions.is_dir() else []
        if not dirs:
            print(f"no DIR given and no sessions folder {sessions}", file=sys.stderr)
            return 1
    missing = [str(d) for d in dirs if not d.is_dir()]
    if missing:
        print(f"not a folder: {', '.join(missing)}", file=sys.stderr)
        return 1
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    cls = classes(pool)
    try:
        name, uid, dirs = choose_account(args, dirs, pool, key, explicit=bool(args.dirs))
    except accounts.registry.AccountError as e:
        print(f"arena: {e}", file=sys.stderr)
        return 2
    if uid is None:  # no login in the folders or --account-from: nothing to choose
        print("no login (Dn_User) in the folders or --account-from", file=sys.stderr)
        return 1
    login = newest_login(dirs, pool, key, uid=uid)
    if login is None and args.account_from:
        login = newest_login(lineup.account_folders([], args.account_from), pool, key, uid=uid)
    if login is None:
        print("no login (Dn_User) in the folders or --account-from", file=sys.stderr)
        return 1
    win = pool.FindEnumTypeByName("enumx.BattleResult").values_by_name["BattleResult_Victory"].number
    lua = host.new_runtime()
    host.load(lua)
    sub_of = sub_lookup(lua)
    seeds = rng.battle_seeds(args.seeds)
    entries = distinct_entries(list_replies(dirs, pool, key), args.list)
    bt_msg = cls("msg.BtMsg")
    lines, rows, skipped, errors, played = [], [], Counter(), 0, 0
    own_cache = {}
    for k, (li, pos, e) in enumerate(entries, 1):
        head = f"opponent {k} (list {li} position {pos})"
        row = {"opponent": k, "list": li, "position": pos}
        rows.append(row)
        try:
            u, (mode, field, scene, std), team, side, teams = prepare(
                e, login, pool, cls, lambda g: group_config(lua, g), sub_of, own_cache)
        except Rebuild as r:
            skipped[r.reason] += 1
            row["not played"] = r.reason
            lines.append(f"{head}: not played ({r.reason})")
            continue
        group = u.battleGroup
        player = oppo_player(u.btUser, cls)
        wins = {label: [] for label, _ in teams}
        failed = False
        for label, t in teams:
            for seed in seeds:
                msg = arena_msg(cls, arena_data(cls, mode, group, std, login.uid, seed, side, player), field, scene,
                                team, t)
                try:
                    with modes.quiet():
                        o = host.run(lua, host.lua_shape(msg))
                    wins[label].append(int(o.get("result", 0) == win))
                except Exception:
                    errors += 1
                    failed = True
                    wins[label].append(None)
                    lua = host.new_runtime()  # a Lua error leaves the engine mid-battle
                    host.load(lua)
        units = len(teams[0][1].slotUnits)
        parts = [f"{label} wins {sum(w for w in v if w)} of {len(seeds)}" for label, v in wins.items()]
        row.update(units=units, wins={label: v for label, v in wins.items()})
        if len(teams) == 2:
            a, b = (wins[label] for label, _ in teams)
            row["seeds disagree"] = sum(x != y for x, y in zip(a, b))
            parts.append(f"{row['seeds disagree']} of {len(seeds)} seeds disagree")
        name = f" [{u.uSummary.name}]" if args.show else ""
        lines.append(f"{head}{name}: {units} units, " + ", ".join(parts) + (" (host error)" if failed else ""))
        played += not failed
    for line in lines:
        print(line)
    if entries:
        print(f"opponents: {len(entries)} distinct entries, {played} rebuilt and played")
        if skipped:
            print("not played: " + ", ".join(f"{r} {skipped[r]}" for r in sorted(skipped)))
    else:
        print("opponents: 0")
    if errors:
        print(f"host errors: {errors}")
    recs = arena_records(dirs, pool, key)
    ok = 0
    for data, o in recs:
        msg = replay_battles.battle_msg(bt_msg, data, o)
        try:
            with modes.quiet():
                out = host.run(lua, host.lua_shape(msg))
            ok += replay_battles.outcome_of_engine(out) == replay_battles.outcome_of_proto(o)
        except Exception:
            errors += 1
            lua = host.new_runtime()
            host.load(lua)
    print(f"records: {ok} of {len(recs)}")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = ensure_outside_repo(work / "arena" / "results")
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"play-{stamp}.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump({"account": name, "seeds": len(seeds), "list": args.list, "opponents": rows,
                   "records": {"replayed": ok, "total": len(recs)}, "host errors": errors}, f, indent=1)
    return 1 if errors else 0


MAX_RECORDS = 20
DEFAULT_BUDGET = 30


def request_count(what, max_records):
    """The most requests a fetch sends: 2 logins, the panel, `queryOppo` (`oppos`), `queryHis` and `max_records` record
    queries (`history`), the second panel."""
    return 2 + 1 + ("oppos" in what) + (("history" in what) * (1 + max_records)) + 1


def validate_fetch(ap, args):
    """Argument errors exit 2 before any file or socket is touched; returns (what, (host, port) of --to or None)."""
    what = list(dict.fromkeys(args.what or ["oppos", "history"]))
    unknown = sorted(set(what) - {"oppos", "history"})
    if unknown:
        ap.error(f"unknown --what {', '.join(unknown)} (choose oppos, history)")
    if args.max_records < 0:
        ap.error("--max-records must be 0 or more")
    if not math.isfinite(args.pace) or args.pace < fetch_records.PACE_FLOOR:
        ap.error(f"--pace must be at least {fetch_records.PACE_FLOOR:g} seconds")
    need = request_count(what, args.max_records)
    if not need <= args.max_requests <= fetch_records.MAX_REQUESTS:
        ap.error(f"--max-requests must be from {need} (the plan's count) to {fetch_records.MAX_REQUESTS}")
    if args.fetch_cmd == "plan":
        return what, None
    if args.live and args.to:
        ap.error("--live and --to exclude each other")
    if not args.live and not args.to:
        ap.error("give --to 127.0.0.1:PORT or --live")
    if args.live and not args.open_panel:
        ap.error("this run opens the arena panel, and the first opening of a week collects the weekly reward and uses up its "
                 "report: open the arena in the game first, then add --open-panel")
    if args.live:
        return what, None
    host_, _, port = args.to.rpartition(":")
    if host_ not in fetch_records.LOOPBACK:
        ap.error("--to takes only 127.0.0.1:PORT; use --live for the official server")
    if not port.isdigit() or not 0 < int(port) < 65536:
        ap.error("--to needs a port: 127.0.0.1:PORT")
    return what, (host_, int(port))


def fetch_plan(args, what, out=print):
    n = request_count(what, args.max_records)
    out(f"requests: at most {n} (2 logins, panel{', queryOppo' if 'oppos' in what else ''}"
        f"{', queryHis, ' + str(args.max_records) + ' records' if 'history' in what else ''}, panel), "
        f"budget {args.max_requests}")
    secs = n * args.pace
    out(f"at {args.pace:g} s per request: {secs:.0f} s ({secs / 60:.1f} min)")
    return 0


def sessions_dir():
    """`<main work>/arena/sessions`, where `fetch` writes and `play` and `stored_ids` read, whatever GAMELAB_WORK_DIR
    says (the hot-update work folder holds no captures or sessions); refused inside the repository."""
    from gamelab.paths import ensure_outside_repo
    from tools import capture_coverage
    return ensure_outside_repo(capture_coverage.main_work() / "arena" / "sessions")


def stored_ids(base, uid=None):
    """The ids of the `queryBtRecord` replies in the `_dn.bin` streams of the folders under `base` (earlier arena
    fetches): what is already stored. With `uid` (ENV-2), only the folders that carry that account by `accounts.folder_uids`
    (all three kinds: login or reconnect, continued connection, own battle): a folder with no evidence or another account's is not read."""
    from gamelab.client.hosted import hot_update_pool
    from gamelab.server import codec
    from tools import lineup
    pool, key = hot_update_pool(), codec.request_key()
    ids = set()
    files = sorted(base.glob("*/*_dn.bin")) if base.is_dir() else []
    if files and pool is None:
        raise fetch_records.Missing("the hot-update schema set (igame-hotupdate-*/Pb/igame.pbe) to read earlier sessions")
    if uid is not None and files:
        mine = {str(f) for f in base.iterdir() if f.is_dir() and set(accounts.folder_uids(f, pool, key)) == {uid}}
        files = [f for f in files if str(f.parent) in mine]
    for dn in files:
        for m in lineup._messages(dn, pool, key, "cs.Dn"):
            if (m.DESCRIPTOR.full_name == "cs.Dn" and m.WhichOneof("reply") == "btrecord"
                    and m.btrecord.WhichOneof("body") == "queryBtRecord" and m.btrecord.queryBtRecord.id):
                ids.add(m.btrecord.queryBtRecord.id)
    return ids


def fetch(args, rk, sk, cfg, roots, what, out=print, *, uid):
    """The `fetch run` command after the arguments and inputs are checked; returns the exit code. `uid` is the
    account (`--acct`): its template, its earlier sessions, and with `--live` the uid the login reply must carry."""
    from gamelab.client.hosted import hot_update_pool
    from gamelab.client.session import ARENA_WIRE_IDS, ArenaSession
    try:
        base = sessions_dir()   # inside the repository: refused here, before a socket
    except Exception as e:
        print(f"cannot use the sessions folder: {e}", file=sys.stderr)
        return 1
    try:
        tpl = fetch_records.template(roots, rk, hot_update_pool(), uid=uid)
    except fetch_records.Missing as e:
        print(f"cannot run, missing: {e}", file=sys.stderr)
        return 1
    pool = hot_update_pool()
    try:
        known = stored_ids(base, uid)
    except fetch_records.Missing as e:
        print(f"cannot run, missing: {e}", file=sys.stderr)
        return 1
    gate = fetch_records.first_gate(cfg, rk, sk, pool) if args.live else args.to
    cfg = {**cfg, "host": {**cfg["host"], "gate": [gate], "aoi": []}}
    folder = fetch_records.session_folder(base)
    transport = fetch_records.make_transport(folder, args.live, ARENA_WIRE_IDS, rk)
    outcome = ArenaSession(transport, rk, sk, cfg, tpl, what, known, args.max_records, pool=pool, pace=args.pace,
                           max_requests=args.max_requests, expect_uid=uid if args.live else None).run()
    if not any(folder.iterdir()):
        folder.rmdir()
    o = outcome
    out(f"requests sent: {o.requests} of {args.max_requests}")
    out(f"open challenge: {'yes' if o.open_challenge else 'no'}; users {o.users}, robots {o.robots}")
    out(f"history listed {o.history_listed}, fetched {o.fetched}, already stored {o.skipped_known}")
    out(f"state after: {o.state_after or 'not read'}; weekly report: "
        f"{'yes' if o.weekly_report else 'panel not opened' if o.stop == 'mark' else 'no'}")
    out("stopped: " + (f"{o.stop} ({o.detail})" if o.stop and o.detail else o.stop or "no, finished"))
    return o.code


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="count how many captured arena challenges the builders reproduce")
    c.add_argument("dirs", nargs="*", metavar="DIR", help="capture folders (default: every folder of "
                   "<main work>/captures/streams)")
    f = sub.add_parser("fetch", help="read the arena through the client's own path (plan: no network)")
    f.add_argument("fetch_cmd", choices=("plan", "run"))
    f.add_argument("--what", nargs="+", metavar="oppos|history", help="what to read (default: both)")
    f.add_argument("--max-records", type=int, default=MAX_RECORDS, help="history records to fetch (default 20)")
    f.add_argument("--pace", type=float, default=fetch_records.PACE_FLOOR, help="seconds between requests (at least 2)")
    f.add_argument("--max-requests", type=int, default=DEFAULT_BUDGET,
                   help="request budget, logins included; heartbeats are not counted (default 30)")
    f.add_argument("--to", help="a server on this machine, 127.0.0.1:PORT")
    f.add_argument("--live", action="store_true", help="the official server (the maintainer's decision)")
    f.add_argument("--open-panel", action="store_true", help="needed with --live: the run opens the arena panel; "
                   "it stops before that when the week's report still waits (exit 17)")
    accounts.add_argument(f)   # required for `fetch run`
    p = sub.add_parser("play", help="play the opponents of the captured lists against the saved attack formation")
    p.add_argument("dirs", nargs="*", metavar="DIR", help="folders with the lists (default: the folders of "
                   "<main work>/arena/sessions)")
    p.add_argument("--account-from", nargs="+", metavar="DIR", help="folders to read the login from when DIRs have none")
    p.add_argument("--list", choices=("newest", "all"), default="newest", help="which lists to play (default newest)")
    p.add_argument("--seeds", type=int, default=20, metavar="K", help="battle seeds per placement (default 20)")
    p.add_argument("--show", action="store_true", help="print opponent names (local use only)")
    accounts.add_argument(p)   # the account whose sessions and login play uses (default: the one the folders hold)
    n = sub.add_parser("census", help="count how the captured arena messages follow the score and ticket rules (OPT-48)")
    n.add_argument("dirs", nargs="*", metavar="DIR", help="folders to read (default: every folder of "
                   "<main work>/captures/streams and <main work>/arena/sessions)")
    accounts.add_argument(n)
    from tools import arena_advise
    arena_advise.add_arguments(sub.add_parser(
        "advise", help="which opponent of the newest list is worth the most expected points (OPT-48)"))
    args = ap.parse_args(argv)
    if args.cmd == "fetch":
        what, _ = validate_fetch(ap, args)
        if args.fetch_cmd == "plan":
            return fetch_plan(args, what)
        name, uid = accounts.resolve(ap, args.acct)
        try:
            rk, sk, cfg, roots = fetch_records.inputs(need_keys=True)
        except fetch_records.Missing as e:
            print(f"cannot run, missing: {e}", file=sys.stderr)
            return 1
        return accounts.guarded(args.live, name, lambda: fetch(args, rk, sk, cfg, roots, what, uid=uid))
    if args.cmd == "play":
        if args.seeds < 1:
            ap.error("--seeds must be at least 1")
        return play(args)
    if args.cmd == "check":
        dirs = args.dirs
        if not dirs:
            from tools import capture_coverage
            root = capture_coverage.main_work() / "captures" / "streams"
            dirs = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
        return 0 if check(dirs)[1] else 1
    if args.cmd == "census":
        from tools import arena_events
        return arena_events.census(args)
    if args.cmd == "advise":
        return arena_advise.run(ap, args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
