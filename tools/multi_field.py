"""Multi-field battles built from the game's config, one team per round (SIM-16).

Why: `host.stage` and `tools.lineup` build only single-field groups and refuse the rest. A BattleGroup with n fields
is n rounds fought one after another, each by its own team. This module builds those rounds and checks the rule
against every recorded battle of the loaded pack. It does not edit `gamelab/sim/`; the refusals there stay (OPT-47
lifts them).

The rule. Round i (1-based) has `roundID` i, the i-th field of the group with that field's scene, the own team with
`teamID` i, and `oppo.monster` with `teamID` i and the field's waves. READ IN CODE (decompiled hot-update
`hu_game_module1.lua`: 39880-39960 the client's round builder, 51244-51340 the round loop, 91656-91686 and
33346-33380 the field chosen by the own team's `teamID`). MEASURED on the one recorded multi-round battle (mode 94,
5 rounds): the built rounds equal the server's in 5 of 5 once `result`, `damage` and `oppoGs` (the echo of the
outcome) are cleared, the rebuilt battle replays to the recorded outcome, and each round played alone equals its
recorded round. Run `python -m tools.multi_field` for the counts on this machine's captures.

The waves. The server's round of modes 73 and 96 carries only the first wave of a field with several waves (MEASURED
by this command: the `first wave only` line). The line counts those apart and replays them with the whole list; it
is a finding for the offline server, not a skip list.

What the config supplies, and what the recording: from config, `roundID`, `fieldTid`, `sceneID` and the own team's
`teamID` (the round's position) in every round, and the monster opponent's `teamID` and waves. From the recording,
not compared: the own team's slots and the team opponent of a round that has one. Those are inputs.

shortcut: a team opponent in a recorded round is taken as recorded and passed in as `opponents[i]`; only monster
opponents are built from config.
"""
import argparse
import contextlib
import copy
import io
import sys
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ECHO = ("result", "damage", "oppoGs")  # the server's outcome echoed into the round it ran


def fields(lua, group):
    """`(mode, [(field_tid, scene_id, [wave ids]), ...])` of a BattleGroup, from the engine's own config lookups.
    Lua arrays are read by index (next() order is unspecified). Raises ValueError for a group not in the config."""
    look = lua.eval("""function(gid)
      local L = ed.lookupBattleConfig
      local fs = L('BattleGroup', 'FieldIDs', gid)
      if fs == nil then return nil, nil end
      local rows = {}
      for i = 1, #fs do
        local f = fs[i]
        local ws, out = L('BattleField', 'MonsterWaveIDs', f), {}
        if ws ~= nil then for j = 1, #ws do out[j] = ws[j] end end
        rows[i] = {f, L('BattleField', 'BattleSceneID', f), out}
      end
      return L('BattleGroup', 'Mode', gid), rows
    end""")
    mode, rows = look(group)
    if mode is None:
        raise ValueError(f"no BattleGroup {group} in the game's config")
    out = []
    for i in range(1, len(rows) + 1):
        f, scene, waves = rows[i][1], rows[i][2], rows[i][3]
        out.append((int(f), int(scene), [int(waves[j]) for j in range(1, len(waves) + 1)]))
    return int(mode), out


def team_units(heroes, slots=None, uid=1):
    """The `slotUnits` of one team, as `host.stage` builds them: hero k in slot k unless `slots` says otherwise."""
    slots = slots or range(1, len(heroes) + 1)
    return [{"slotID": s, "unitKey": {"player": {"uid": uid, "hid": h["tid"]}}} for s, h in zip(slots, heroes)]


def rounds(fields, teams, opponents=None):
    """The `input.rounds` list for a group's `fields` ((field, scene, waves) triples), one team per round. A team is
    a dict of formation fields with `slotUnits`, passed through; its `teamID` is set to its 1-based index.
    `opponents[i]`, when given and not None, replaces that round's `oppo`. Arguments are not changed."""
    n = len(fields)
    if not teams:
        raise ValueError("rounds: no teams")
    if len(teams) != n:
        raise ValueError(f"rounds: {len(teams)} teams for {n} fields: one team per field")
    if opponents is not None and len(opponents) != n:
        raise ValueError(f"rounds: {len(opponents)} opponents for {n} fields")
    out = []
    for i, ((field, scene, waves), team) in enumerate(zip(fields, teams), 1):
        slots = team.get("slotUnits") if isinstance(team, dict) else None
        if not slots:
            raise ValueError(f"rounds: team {i} has no slotUnits")
        if any("slotID" not in u for u in slots):
            raise ValueError(f"rounds: team {i} has a slot with no slotID")
        ids = [u["slotID"] for u in slots]
        if len(set(ids)) != len(ids):
            raise ValueError(f"rounds: team {i} uses a slot twice")
        if team.get("teamID", i) != i:
            raise ValueError(f"rounds: team {i} has teamID {team['teamID']}: it must be its index")
        oppo = opponents[i - 1] if opponents is not None and opponents[i - 1] is not None else \
            {"monster": {"teamID": i, "monsterWaveIDs": list(waves)}}
        out.append({"roundID": i, "fieldTid": field, "sceneID": scene,
                    "self": {**copy.deepcopy(team), "teamID": i}, "oppo": copy.deepcopy(oppo)})
    return out


def message(lua, group, heroes, teams, seed, uid=1, **player):
    """The BtMsg dict (through `host.build`) of one player's `heroes` in a group: the data `host.stage` builds, and
    `rounds(...)` with one team per field. `player`: more BtPlayerSet fields. Raises what `rounds` raises."""
    from gamelab.sim import host
    mode, fs = fields(lua, group)
    return host.build({
        "data": {"mode": mode, "seed": seed, "groupID": group,
                 "self": {"players": [{"uid": uid, "isLeader": True, "heroes": heroes, **player}]}},
        "input": {"rounds": rounds(fs, teams)},
    })


# ---- the command: the rule against every recorded battle ----

def _clear(m, waves=False):
    c = type(m)()
    c.CopyFrom(m)
    for f in ECHO:
        c.ClearField(f)
    if waves and c.oppo.HasField("monster"):
        c.oppo.monster.ClearField("monsterWaveIDs")
    return c


def _has(m, name):
    try:
        return m.HasField(name)
    except ValueError:
        return bool(getattr(m, name))


def _differing(a, b):
    """Names of the BtInputRound fields in which a and b differ."""
    return [f.name for f in a.DESCRIPTOR.fields
            if _has(a, f.name) != _has(b, f.name) or getattr(a, f.name) != getattr(b, f.name)]


def _named(r):
    """The fields the config rule supplies for a round: round, field, scene and the own team's id (its position)."""
    return (r.roundID, r.fieldTid, r.sceneID, r.self.teamID)


def _kind(r):
    return r.oppo.WhichOneof("body") if r.HasField("oppo") else None


def built_round(cls, rb):
    from google.protobuf import json_format
    return json_format.ParseDict(rb, cls())


def recorded_inputs(rec_round):
    """(team dict, opponent dict or None) taken from a recorded round: its own formation, and its oppo only when that
    is a team (a monster opponent is built from config). The own team's `teamID` is left out so `rounds` sets it
    from the round's position and the comparison with the recording is a real one. Both are inputs, not results of
    the rule: the command does not count them as matches."""
    from google.protobuf import json_format
    team = json_format.MessageToDict(rec_round.self, preserving_proto_field_name=True)
    team.pop("teamID", None)
    opp = None
    if rec_round.oppo.WhichOneof("body") == "team":
        opp = json_format.MessageToDict(rec_round.oppo, preserving_proto_field_name=True)
    return team, opp


def try_build(fs, parts, to_msg):
    """`[to_msg(round dict)]` for a battle's `fs` (the group's fields) and `parts` ((team, opponent) per recorded
    round), or None when it cannot be built: a different field count, or a team `rounds` rejects (ValueError, or
    KeyError for a slot the recording lacks a key of)."""
    if len(fs) != len(parts):
        return None
    try:
        return [to_msg(r) for r in rounds(fs, [p[0] for p in parts], [p[1] for p in parts])]
    except (ValueError, KeyError):
        return None


def wave_counts(battles):
    """Waves of monster rounds against config. `battles`: [(mode, [(recorded waves, config waves), ...])], one entry
    per battle with its monster rounds. Returns rounds `whole` (equal), `first` (recorded is only the config list's
    first wave, a Counter by mode), `other`, and `first_battles`, the battles with at least one such round."""
    out = {"monster": 0, "whole": 0, "first": Counter(), "other": 0, "first_battles": 0}
    for mode, rs in battles:
        hit = False
        for got, cfg in rs:
            out["monster"] += 1
            if list(got) == list(cfg):
                out["whole"] += 1
            elif len(cfg) > 1 and list(got) == list(cfg)[:1]:
                out["first"][mode] += 1
                hit = True
            else:
                out["other"] += 1
        out["first_battles"] += hit
    return out


def scope(lua):
    """Counts of the multi-field groups in the config, through the engine's lookups: (multi-field modes, their
    groups, groups of the largest mode and that mode, modes with only multi-field groups, fields of multi-field
    groups, of those with exactly one wave)."""
    rows = lua.eval("""function()
      local L, out = ed.lookupBattleConfig, {}
      for gid in pairs(ed.GetBattleSplitIndexMap('BattleGroup')) do
        local fs = L('BattleGroup', 'FieldIDs', gid)
        if fs ~= nil and #fs >= 1 then
          local one = 0
          for i = 1, #fs do
            local w = L('BattleField', 'MonsterWaveIDs', fs[i])
            if w ~= nil and #w == 1 then one = one + 1 end
          end
          out[#out + 1] = {L('BattleGroup', 'Mode', gid), #fs, one}
        end
      end
      return out
    end""")()
    groups, multi_modes, all_modes, fields_n, one_wave = Counter(), set(), set(), 0, 0
    single_modes = set()
    for i in range(1, len(rows) + 1):
        mode, n, one = int(rows[i][1]), int(rows[i][2]), int(rows[i][3])
        all_modes.add(mode)
        if n > 1:
            groups[mode] += 1
            multi_modes.add(mode)
            fields_n += n
            one_wave += one
        else:
            single_modes.add(mode)
    top = max(groups.items(), key=lambda kv: (kv[1], -kv[0])) if groups else (0, 0)
    return (len(multi_modes), sum(groups.values()), top[1], top[0], len(multi_modes - single_modes),
            fields_n, one_wave)


def scope_line(t):
    return (f"multi-field modes {t[0]}, groups {t[1]} (largest: mode {t[3]} with {t[2]}); modes with only "
            f"multi-field groups {t[4]}; fields {t[5]}, with exactly one wave {t[6]}")


def report_lines(s):
    """The command's output lines for the counts in `s`. Counts and mode numbers only."""
    first = sum(s["waves"]["first"].values())
    modes = ", ".join(map(str, sorted(s["waves"]["first"])))
    diff = ", ".join(f"{k} {v}" for k, v in sorted(s["differing"].items()))
    R = s["rounds"]
    return [
        f"recorded battles: {s['battles']} distinct on this pack (other pack {s['other_pack']}); rounds {R}; "
        f"battles not built {s['not_built']}",
        f"round fields from config: {s['named_ok']} of {R} rounds equal the server's "
        "(roundID, fieldTid, sceneID, own teamID = position)",
        f"monster opponent from config: {s['team_ok']} of {s['waves']['monster']} monster rounds equal the server's "
        "teamID (the wave list is the next count)",
        f"taken from the recording, not compared: own team in {s['built_rounds']} rounds, team opponent in "
        f"{s['team_opp']} rounds",
        f"whole round (own team and team opponents copied from the recording), echo fields cleared, waves apart: "
        f"{s['whole_ok']} of {R}" + (f" (differing: {diff})" if s["whole_ok"] < R else ""),
        f"single-round battles, same: {s['single_whole']} of {s['single_total']}",
        f"monster rounds: {s['waves']['monster']}; whole wave list {s['waves']['whole']}, first wave only {first} "
        f"(modes {modes}), other {s['waves']['other']}",
        f"rounds with recorded ops: {s['ops']} of {R}; first-wave-only rounds with ops: {s['ops_first']} of {first}",
        f"first-wave-only battles ({s['waves']['first_battles']}, {first} rounds) replayed with the whole list and "
        f"their recorded ops kept: {s['replay_ok']} of {s['waves']['first_battles']} give the recorded outcome "
        f"(ops dropped as well: {s['replay_noops']} of {s['waves']['first_battles']})",
        f"multi-round battles: {s['n_multi']}; rebuilt from config, same engine outcome as recorded: "
        f"{s['rebuilt_ok']} of {s['n_multi']}",
        f"rounds of multi-round battles played alone: {s['alone_ok']} of {s['alone_n']} equal their recorded round",
    ]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.multi_field", description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, metavar="DIR",
                    help="the folder of capture folders (default: WORK/captures/streams of the main work folder)")
    ap.add_argument("--scope", action="store_true",
                    help="print the counts of multi-field groups in the config and stop (needs only the pack)")
    args = ap.parse_args(argv)

    def refuse(msg):
        print(f"multi_field: {msg}", file=sys.stderr)
        return 1

    from tools.mode_smoke import use_hotupdate_pack
    use_hotupdate_pack()
    from gamelab import packs
    from gamelab.paths import work_dir
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import capture_coverage as cc
    from tools import replay_battles as rb
    from google.protobuf import message_factory
    if not host.available():
        return refuse(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    if args.scope:
        lua = host.new_runtime()
        host.load(lua)
        print("config scope: " + scope_line(scope(lua)))
        return 0
    key = codec.request_key()
    if key is None:
        return refuse("no request key (codec.request_key() found none in WORK/keys)")
    root = args.root if args.root is not None else cc.main_work() / "captures" / "streams"
    if not root.is_dir():
        return refuse(f"{root} is not a folder of capture folders")
    gate, _, _, damaged = rb.capture_streams(root, key)
    if damaged:
        return refuse("damaged official streams: " + ", ".join(f"{f} {n:03d}" for f, n in damaged))
    if not gate:
        return refuse(f"no official gate connection under {root}")
    here = next((n for n in packs.names()
                 if packs.folder(n, cc.main_work()).resolve() == work_dir().resolve()), packs.DEFAULT)

    pool = host.pool()
    bt_msg = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtMsg"))
    rnd_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtInputRound"))
    seen, battles, other = set(), [], 0
    for _, _, dn in gate:
        if not dn.is_file():
            continue
        for _i, _p, d, o in rb.battles_in(dn, pool, key):
            dig = rb.battle_digest(d, o)
            if dig in seen:
                continue
            seen.add(dig)
            if packs.pack_of(o.btSvrVersion) != here:
                other += 1
            else:
                battles.append((d, o))

    state = {"lua": None}

    def runtime():
        if state["lua"] is None:
            state["lua"] = host.new_runtime()
            host.load(state["lua"])
        return state["lua"]

    def play(msg):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return host.run(runtime(), host.lua_shape(msg))
        except Exception:
            state["lua"] = None
            return None

    def with_rounds(d, round_msgs):
        m = bt_msg()
        m.data.CopyFrom(d)
        for r in round_msgs:
            m.input.rounds.add().CopyFrom(r)
        return m

    s = {"battles": len(battles), "other_pack": other, "rounds": 0, "not_built": 0, "named_ok": 0, "team_ok": 0,
         "built_rounds": 0, "team_opp": 0, "whole_ok": 0, "differing": Counter(), "single_whole": 0,
         "single_total": 0, "ops": 0, "ops_first": 0, "replay_ok": 0, "replay_noops": 0, "n_multi": 0,
         "rebuilt_ok": 0, "alone_ok": 0, "alone_n": 0}
    wave_rows, first_battles = [], []
    for d, o in battles:
        recs = [r.Input for r in o.rounds]
        s["rounds"] += len(recs)
        try:
            _, fs = fields(runtime(), d.groupID)
        except ValueError:
            fs = []
        built = try_build(fs, [recorded_inputs(r) for r in recs], lambda x: built_round(rnd_cls, x))
        if built is None:
            s["not_built"] += 1
            continue
        s["built_rounds"] += len(recs)
        rows, first_changed = [], False
        for b, r in zip(built, recs):
            s["named_ok"] += _named(b) == _named(r)
            diff = _differing(_clear(b, True), _clear(r, True))
            if not diff:
                s["whole_ok"] += 1
                s["single_whole"] += len(recs) == 1
            else:
                s["differing"].update(diff)
            s["single_total"] += len(recs) == 1
            s["ops"] += bool(r.ops)
            if _kind(r) == "team":
                s["team_opp"] += 1
            if _kind(r) == "monster":
                s["team_ok"] += b.oppo.monster.teamID == r.oppo.monster.teamID
                rows.append((list(r.oppo.monster.monsterWaveIDs), list(b.oppo.monster.monsterWaveIDs)))
        wave_rows.append((d.mode, rows))
        got = wave_counts([(d.mode, rows)])
        if got["first"]:
            first_battles.append((d, o, built, recs))
            s["ops_first"] += sum(bool(r.ops) for r, (g, c) in zip(recs, rows) if len(c) > 1 and g == c[:1])
        if len(recs) > 1:
            s["n_multi"] += 1
            out = play(with_rounds(d, [_clear(b) for b in built]))
            s["rebuilt_ok"] += out is not None and rb.outcome_of_engine(out) == rb.outcome_of_proto(o)
            for i, r in enumerate(recs):
                s["alone_n"] += 1
                out = play(with_rounds(d, [r]))
                res = rb.outcome_of_engine(out)[3] if out is not None else None
                s["alone_ok"] += (res is not None and len(res) == 1
                                  and res[0] == (o.rounds[i].result, o.rounds[i].damage))
    s["waves"] = wave_counts(wave_rows)
    for d, o, built, recs in first_battles:
        kept = []
        for b, r in zip(built, recs):
            c = _clear(b)
            c.ops.extend(r.ops)
            kept.append(c)
        for key_, msgs in (("replay_ok", kept), ("replay_noops", [_clear(b) for b in built])):
            out = play(with_rounds(d, msgs))
            s[key_] += out is not None and rb.outcome_of_engine(out) == rb.outcome_of_proto(o)

    print("\n".join(report_lines(s)))
    w = s["waves"]
    ok = (s["named_ok"] == s["rounds"] and s["not_built"] == 0 and s["team_ok"] == w["monster"]
          and s["rebuilt_ok"] == s["n_multi"] and s["alone_ok"] == s["alone_n"] and w["other"] == 0
          and s["replay_ok"] == w["first_battles"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
