"""Stage records and shared lineups from the server's `btrecord` replies, in the history store (OPT-22).

    .venv/bin/python -m tools.records [--dir DIR] harvest [CAPTURE_STREAMS_DIR ...]
    .venv/bin/python -m tools.records [--dir DIR] stats
    .venv/bin/python -m tools.records [--dir DIR] check [--rerun] [--bt-version V ...]
    .venv/bin/python -m tools.records [--dir DIR] transfer [--captures DIR ...] [--stage ID ...] [--seeds 3]
    .venv/bin/python -m tools.records [--dir DIR] pets

Why: the client asks the server for other players' clears of a stage (`btrecord.recommendBtRecord`, a list of
lineups with their win counts) and for the whole battle of one of them (`btrecord.queryBtRecord`, a `msg.BtRecord`
with the `BtData` and the `BtOutput`, the input the hosted engine plays). Those replies sit in the own-session
captures. This keeps each distinct record and lineup once, with every sighting, in `<history>/battles.db` next to
the battles the optimizer played (tools.history, schema version 1, tables are `IF NOT EXISTS`), so later steps can
replay a record and learn which lineups clear which group.

Schemas are read from the work folder's descriptor pool at run time (`gamelab.sim.host.pool()`, the same pool
tools.lineup and tools.replay_battles use) and the frames are opened with the request key (`codec.request_key()`,
LD-9). Field names, READ IN CODE (WORK/protos, 2026-12-05): `cs.Up`/`cs.Dn` field `btrecord` = 1019 (`btrecord.Up_Union`
/ `Dn_Union`, oneof `body`: `queryBtRecord` 1 (Up: string id; Dn: `msg.BtRecord {id, data, output, ts}`),
`recommendBtRecord` 3 (Up `btGroupID`; Dn `records[].entry` = `msg.BtRecordEntry`), `saveBtRecord` 4);
`BtRecordEntry` has `btID, createTs, control, winCount, totalCount, selfTeams.teams` (`msg.FormationTeam`:
`slotUnits` = `msg.SlotUnit {slotID, unitKey}`, `fairies[].fairyID`); `UnitKey` bodies `player.hid`,
`subordinate {tid, superior}`, `campPet.tid`.

Tables (all keyed so a second harvest of the same frames inserts nothing):

    records(record_id PK, ts, bt_version, backstage, mode, grp, rule, seed, teams, ops, units, artifact_id, result,
            damage, battle_secs, blob)       blob = sha256 of the BtRecord bytes in `blobs` (kind btrecord)
    lineups(bt_id PK, grp, create_ts, control, win_count, total_count, teams, units, artifact_id, svr_ms)
    record_sightings(kind, bt_id, capture, stream, frame, svr_ms, win_count, total_count, UNIQUE of the first five;
                    the counts are a lineup sighting's)
    share_lineups(type, id, entry_sha, record_id, grp, std_lv, param, damage, ts, control, teams, units, artifacts,
                  round_damages; PK type, id, entry_sha)   OPT-47 F1: the entries of a `share_lineup` queryLineup, topX or
                  queryByUIDs reply (`msg.LineupEntry`); `type`, `id` from the request (paired by cliSeq), `entry_sha` the
                  sha256 of the entry's deterministic bytes, `record_id` its `btRecordID` (NULL when empty), `grp` its
                  `btGroupID`, `units` is `history.canon` of `[[teamID, formation_units(slotUnits)], ...]`, `artifacts` of
                  one fairy ID or 0 per team; no uid column
    share_sightings(entry_sha, capture, stream, frame, pos, svr_ms, UNIQUE of the first four)   `pos` the list position
    record_meta(key PK, value)              `max_bt_version`: the highest `BtOutput.btSvrVersion` of a reply that is not a btrecord one
    record_checks(record_id, engine_digest, pack_hash, verdict, ...)   `check` (step 5): one row per record, engine digest and pack; verdict exact|winner|unverifiable|no|error

`units` is `history.canon` of `[[kind, tid, square, superior], ...]` in message order (`formation_units`), kind
hero|sub|pet|other; the superior is a hero ID, or None. A record is never updated: an id seen again with
other content counts as a conflict and the first row stays. A lineup's win and total counts change between sightings
(the server counts on): `lineups` keeps those of the sighting with the highest `svr_ms` (a tie keeps the stored ones;
`lineups_updated`), `svr_ms` says which, and each sighting keeps its own. Only group or units differing is a conflict. One `BEGIN IMMEDIATE` transaction per folder.

`transfer` (step 4) plays every distinct formation of the store, record or lineup, with this account's heroes on
this account's squares (`fit`) against its group's stage, `--seeds` seeds each (the template's seed first, then
rng.battle_seeds, as tools.lineup). The battles go to the history store with source `transfer`, site `transfer` and
the formation's id (`Spool.record_id`). A formation of a group with no single-field Stage row is `no_stage`, one with
more than one team `multi_team`; the other cases are `fit`'s. The artifact is the template's (ASSUMED: the record's
own artifact is not transferred).

`pets` (OPT-29 step 1) classifies each stored formation once and counts how many whose team has a camp pet were
sent without it: `no_stage` (group not in the Stage config), `multi_team` (teams != 1), `several_rules` (the group's
stages have more than one BattleAttrRuleID), `no_pet_rule` (the rule's UseCampPet is false), else `pet_rule`, split by
`lineup.team_pets(heroes, rule, hero subordinates)`: non-empty is `eligible_with_pet` or `eligible_without_pet`
(no `pet` unit stored), empty is `not_eligible` or `not_eligible_with_pet` (a pet unit with no camp pet for the team).
Units are as `formation_units` makes them (READ IN CODE, this file): a hero is `u[0] == "hero"`, a hero subordinate
`u[0] == "sub"` with `u[3]` not None (a pet's own subordinate has no superior), a pet any `u[0] == "pet"`. The store
is opened read-only (sqlite URI `mode=ro`, as tools.lineup_seeds.load_formations). Counts only, no id.

A stream is read only when it is a gate connection (`capture_run.gate_dn_streams`) and not the offline server's own
(`replay.OWN_SERVER` in the file name). Frames use their own loop, not tools.lineup `_messages`, so a frame that
does not decode is counted (`undecoded`), not hidden, and an `_up.bin` stream the gate test dropped (no conn
request, or a frame `decode_request` rejects, which drops the whole stream) is counted in `not_gate`; a push
frame (`flag & 0x06 == 0x06`) is not a reply and is skipped. A reply is paired with its request by `cliSeq`. Printed output holds counts only: no uid, no record ID,
no hero ID.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import hotfix  # noqa: E402
from gamelab.framing import FrameError, Framing  # noqa: E402
from gamelab.paths import WORK_DIR_NAME, InsideRepoError, main_checkout, work_dir  # noqa: E402
from gamelab.accounts import AccountError  # noqa: E402
from tools import accounts, history, lineup  # noqa: E402

PUSH = 0x06
SHARE_LISTS = ("queryLineup", "topX", "queryByUIDs")  # the share_lineup actions whose reply is a list of `msg.LineupEntry`

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
  record_id TEXT PRIMARY KEY, ts, bt_version, backstage, mode, grp, rule, seed, teams, ops, units, artifact_id,
  result, damage, battle_secs, blob);
CREATE INDEX IF NOT EXISTS records_by_grp ON records (grp);
CREATE TABLE IF NOT EXISTS lineups (
  bt_id TEXT PRIMARY KEY, grp, create_ts, control, win_count, total_count, teams, units, artifact_id, svr_ms);
CREATE INDEX IF NOT EXISTS lineups_by_grp ON lineups (grp);
CREATE TABLE IF NOT EXISTS record_sightings (
  kind, bt_id, capture, stream, frame, svr_ms, win_count, total_count,
  UNIQUE (kind, bt_id, capture, stream, frame));
CREATE TABLE IF NOT EXISTS share_lineups (
  type, id, entry_sha, record_id, grp, std_lv, param, damage, ts, control, teams, units, artifacts, round_damages,
  PRIMARY KEY (type, id, entry_sha));
CREATE INDEX IF NOT EXISTS share_lineups_by_record ON share_lineups (record_id);
CREATE TABLE IF NOT EXISTS share_sightings (
  entry_sha, capture, stream, frame, pos, svr_ms, UNIQUE (entry_sha, capture, stream, frame));
CREATE TABLE IF NOT EXISTS record_meta (key TEXT PRIMARY KEY, value);
CREATE TABLE IF NOT EXISTS record_checks (
  record_id, engine_digest, pack_hash, verdict, bt_version, max_version, same_version, engine_version, result,
  damage, battle_secs, error, PRIMARY KEY (record_id, engine_digest, pack_hash));
"""


def open_store(path=None):
    """A history.Store (version 1) with the record tables added; `path` as for history.history_dir."""
    st = history.Store(history.history_dir(path, cli=True))
    try:
        st.db.executescript(SCHEMA)
        for table, cols in (("lineups", ("svr_ms",)), ("record_sightings", ("win_count", "total_count"))):
            have = {r[1] for r in st.db.execute(f"PRAGMA table_info({table})")}  # CREATE IF NOT EXISTS adds none
            for c in cols:
                if c not in have:
                    st.db.execute(f"ALTER TABLE {table} ADD COLUMN {c}")
    except BaseException:
        st.close()
        raise
    return st


def formation_units(slot_units):
    """[[kind, tid, square, superior], ...] of repeated `msg.SlotUnit`, in message order."""
    out = []
    for su in slot_units:
        k = su.unitKey
        body = k.WhichOneof("body")
        if body == "player":
            out.append(["hero", k.player.hid, su.slotID, None])
        elif body == "subordinate":
            sup = k.subordinate.superior
            out.append(["sub", k.subordinate.tid, su.slotID,
                        sup.player.hid if sup.WhichOneof("body") == "player" else None])
        elif body == "campPet":
            out.append(["pet", k.campPet.tid, su.slotID, None])
        else:
            out.append(["other", 0, su.slotID, None])
    return out


def _fairy(team):
    return team.fairies[0].fairyID if len(team.fairies) else None


def _open(body, key):
    from gamelab.server import codec
    try:
        flag, _, data = codec.open_body(body, key)
    except Exception:
        return None, None
    return flag, data


def _requests(up_path, pool, key, cnt):
    from google.protobuf import message_factory
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Up"))
    reqs = {}
    for _, body in Framing("len:u32be").feed(Path(up_path).read_bytes()):
        flag, data = _open(body, key)
        if flag is None:
            cnt["undecoded"] += 1
            continue
        if flag & 0x08:  # a control frame (heartbeat), not a cs.Up
            continue
        try:
            m = cls.FromString(data)
        except Exception:
            cnt["undecoded"] += 1
            continue
        if m.WhichOneof("req") == "share_lineup":
            b = m.share_lineup
            which = b.WhichOneof("body")
            if which is not None:
                if m.cliSeq in reqs:
                    cnt["cliseq_reused"] += 1
                k = getattr(b, which)
                reqs[m.cliSeq] = (which, int(k.type), k.id) if which in SHARE_LISTS else (which,)
        elif m.WhichOneof("req") == "btrecord":
            b = m.btrecord
            which = b.WhichOneof("body")
            if which in ("queryBtRecord", "recommendBtRecord"):
                if m.cliSeq in reqs:
                    cnt["cliseq_reused"] += 1  # the later request wins
                reqs[m.cliSeq] = ((which, b.queryBtRecord) if which == "queryBtRecord"
                                  else (which, b.recommendBtRecord.btGroupID))
    return reqs


def _hex(cells, a, b):
    """Hex distance of squares a and b: the largest absolute difference of their cube components."""
    return max(abs(x - y) for x, y in zip(lineup.cube_of(cells[a]), lineup.cube_of(cells[b])))


def _fail(case):
    return {"case": case, "team": None, "slots": None, "moved": 0, "ignored_subs": 0}


def fit(units, tpl, free, cells, owned, pets=()):
    """Fit a formation's units (`formation_units`) to this account: {"case", "team", "slots", "moved",
    "ignored_subs"}. Pure. First rule that applies: `bad_units` (no hero, a hero twice, an `other` unit), `unowned`
    (a hero not in `owned`), `too_many` (more heroes than the template's hero slots), then the units are placed:
    `team` is the heroes in unit order, the unit list is `lineup.team_units(tpl, team)`; a hero takes its unit's square,
    each unit of `lineup.sub_units(tpl, team)` the square of the first `sub` unit with its (hero, tid) (else None, OPT-58);
    a `sub` whose (hero, tid) the template lacks is dropped and counted in `ignored_subs`. `pets` are the team's pet tids (`lineup.team_pets`; OPT-27):
    the slots then end with the square of the formation's first `pet` unit and, when `pets` has two, that of its first
    pet-subordinate (a `sub` of nobody), matched by role, not by tid; a missing one is None and filled like a missing
    hero-subordinate square. With `pets=()` the formation's pet units and pet-subordinates are dropped (not counted).
    A square outside `cells` gives `bad_squares`. A unit on a square of `cells` that is not in `free` (a pet square of
    this account) is moved, in unit-list order, to the nearest free square (hex distance, ties to the earlier in
    `free`) that no kept unit holds and none was given; none left gives `bad_squares`. A None square takes the lowest
    free square not taken. `lineup.check_slots` raising gives `bad_squares`; else `ok` with tuples. ASSUMED: "no unit
    of the formation holds" means the kept units (heroes and subordinates): a dropped pet's square is available."""
    heroes = [u[1] for u in units if u[0] == "hero"]
    if not heroes or len(set(heroes)) != len(heroes) or any(u[0] == "other" for u in units):
        return _fail("bad_units")
    if any(h not in owned for h in heroes):
        return _fail("unowned")
    if len(heroes) > len(tpl["hero_slots"]):
        return _fail("too_many")
    sq = {u[1]: u[2] for u in units if u[0] == "hero"}
    sub_sq = {}
    ignored = 0
    for u in units:
        if u[0] != "sub" or u[3] is None:
            continue
        if not any(x["unitKey"]["subordinate"]["tid"] == u[1] for _, x in lineup.sub_units(tpl, [u[3]])):
            ignored += 1
        else:
            sub_sq.setdefault((u[3], u[1]), u[2])
    order = lineup.placed_units(tpl, heroes, pets)
    slots = [sq[h] for h in heroes] + [sub_sq.get((h, x["unitKey"]["subordinate"]["tid"]))
                                    for h, x in lineup.sub_units(tpl, heroes)]
    if pets:
        slots.append(next((u[2] for u in units if u[0] == "pet"), None))
    if len(pets) > 1:
        slots.append(next((u[2] for u in units if u[0] == "sub" and u[3] is None), None))
    if any(s is not None and s not in cells for s in slots):
        return _fail("bad_squares")
    free = list(free)
    held = {s for s in slots if s in free}
    moved = 0
    for i, s in enumerate(slots):
        if s is None or s in free:
            continue
        cand = [f for f in free if f not in held]
        if not cand:
            return _fail("bad_squares")
        best = min(cand, key=lambda f: (_hex(cells, s, f), free.index(f)))
        slots[i] = best
        held.add(best)
        moved += 1
    for i, s in enumerate(slots):
        if s is None:
            nxt = min((f for f in free if f not in held), default=None)
            if nxt is None:
                return _fail("bad_squares")
            slots[i] = nxt
            held.add(nxt)
    try:
        lineup.check_slots(slots, free, len(order))
    except ValueError:
        return _fail("bad_squares")
    return {"case": "ok", "team": tuple(heroes), "slots": tuple(slots), "moved": moved, "ignored_subs": ignored}


def formations(store, groups=None):
    """[(bt_id, source, grp, teams, units)], one per distinct id over `records` and `lineups`, ordered by (grp, bt_id).
    `source` is "record" when the id is in `records`, else "list"; `units` the parsed `formation_units` lists. `groups`
    (an iterable of group IDs) keeps only those groups."""
    out = {}
    for tbl, src, key in (("lineups", "list", "bt_id"), ("records", "record", "record_id")):
        for bt_id, grp, teams, units in store.db.execute(f"SELECT {key}, grp, teams, units FROM {tbl}"):
            out[bt_id] = (bt_id, src, grp, teams, json.loads(units))  # records last: they win
    keep = None if groups is None else set(groups)
    return sorted((f for f in out.values() if keep is None or f[2] in keep), key=lambda f: (f[2], f[0]))


def _pets(units, owned, pets_of):
    """The team's pet tids for a formation's heroes (`pets_of(team)`), () without `pets_of` or when the heroes are not a
    valid owned team (`fit` rejects those anyway)."""
    heroes = tuple(u[1] for u in units if u[0] == "hero")
    if pets_of is None or not heroes or len(set(heroes)) != len(heroes) or any(h not in owned for h in heroes):
        return ()
    return tuple(pets_of(heroes))


def play_formations(stage, group, rule, forms, tpl, free, cells, owned, seeds, play=lineup._play, pets_of=None):
    """[(bt_id, source, fit result, wins, errors, damage_sum)] for `forms` (`formations` rows of this group) on one
    stage. A formation of more than one team is `multi_team`; else `fit` with the team's pets
    (`pets_of(team)`, OPT-27). Only an `ok` fit plays: `play` gets
    `(stage, group, rule, team, seed, None, slots)` for each of `seeds`, inside the site `transfer`, with the open
    history log's `record_id` set to the formation's id. wins: result 1; errors: result None."""
    out = []
    for bt_id, src, _, teams, units in forms:
        res = (fit(units, tpl, free, cells, owned, _pets(units, owned, pets_of))
               if teams == 1 else _fail("multi_team"))
        wins = errors = dmg = 0
        if res["case"] == "ok":
            log = lineup._W.get("log")
            if log is not None:
                log.record_id = bt_id
            with lineup._site("transfer"):
                for seed in seeds:
                    r = play((stage, group, rule, res["team"], seed, None, res["slots"]))
                    wins += r[3] == 1
                    errors += r[3] is None
                    dmg += r[4] or 0
        out.append((bt_id, src, res, wins, errors, dmg))
    return out


def stage_map(lua):
    """{group: [(stage, rule, line, fields)]} from `config.StageTable` (`BattleGroupID`, `BattleAttrRuleID`,
    `StageLineType`) and the group's `FieldIDs` (the accessors of tools.lineup `stage_rows`, which exits on a miss)."""
    t = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
      local out = {}
      for id, r in pairs(config.StageTable) do
        local f = ed.lookupBattleConfig('BattleGroup', 'FieldIDs', r.BattleGroupID)
        out[#out + 1] = {id, r.BattleGroupID, r.BattleAttrRuleID, r.StageLineType, f and #f or 0}
      end
      return out
    end""")()
    out = {}
    for i in range(1, len(t) + 1):
        r = t[i]
        out.setdefault(r[2], []).append((r[1], r[3], r[4], r[5]))
    return {g: sorted(v) for g, v in out.items()}


def single_field(rows):
    """The stages of a group's `stage_map` rows when it has any and it is a single-field group, else []."""
    return list(rows) if rows and all(r[3] == 1 for r in rows) else []


class World:
    """What `transfer` needs from the game files: `smap` (stage_map), `roster` ({hero: msg.Hero bytes}), `owned`
    ({hero: level}), `ults`, and `stage(row, forms)` -> {tpl, cells, free, data (bytes), seeds, meta (callable)}."""
    pass


def _setup(args):
    """The account, the clock and the stage map, all before the first battle (as tools.share_image units_on_field and
    tools.stage_pngs): exits with the message when the captures hold no login or no template."""
    from gamelab.paths import WORK_DIR_NAME
    from gamelab.server import codec
    from gamelab.sim import host
    from gamelab.sim.rng import battle_seeds
    from tools import phase_buff, stage_pngs
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    caps = args.captures
    if not caps:
        streams = work_dir("captures") / "streams"
        if not streams.is_dir():
            streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        if not streams.is_dir():
            sys.exit(f"no captures: {streams} does not exist; pass --captures")
        caps = stage_pngs.discover_captures(streams, pool, key)[0]
    try:
        acc = accounts.read_account(caps, pool, key, acct=args.acct, uid=args.uid,
                                    account_from=getattr(args, "account_from", None) or "auto")
    except AccountError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    except ValueError as e:
        sys.exit(f"{e}: need a login reply (Dn_User) and a stage.startBattleRound in the captures")
    if acc["data"] is None:
        sys.exit(f"no stage.startBattleRound of {acc['note']} in the captures")
    user, up = acc["user"], acc["up"]
    template = (up, acc["data"])
    data0, parts = lineup.play_account(acc, args.account)
    tpl_self = host.lua_shape(up.fields[0].self)
    spec = args.buff_date
    if spec == "now":  # one clock reading for every stage
        spec = str(int(time.time()))
    elif spec == "auto":
        spec = f"auto@{int(time.time())}"
    cfg = host.new_runtime()
    host.load(cfg)
    w = World()
    w.smap, w.ults = stage_map(cfg), args.ults
    w.roster = {h.tid: h.SerializeToString() for h in user.heroes}
    w.owned = {h.tid: h.level for h in user.heroes}
    tpl_daily = phase_buff.template_buff(data0.self.players[0].buffs)
    tpl_hash = lineup.template_hash(acc["data"])
    digest = lineup.captures_digest(user, template, acc["deployed"])
    account = lineup.account_info(acc, parts, data0)

    def stage(row, forms):
        st, rule, line, _ = row
        try:
            mode, buff, _, _ = phase_buff.resolve(cfg, spec, st, tpl_daily)
        except ValueError as e:
            sys.exit(str(e))
        data = data0
        if mode in ("computed", "none"):
            data = type(data0).FromString(data0.SerializeToString())
            phase_buff.apply_buff(data.self.players[0].buffs, buff)
        tpl = lineup.template_team(tpl_self, lineup.use_camp_pet(cfg, rule))
        lineup.add_config_subs(tpl, cfg, sorted({u[1] for f in forms for u in f[4] if u[0] == "hero" and u[1] in w.owned}))
        cells = lineup.square_cells(cfg, st)
        free = lineup.front_to_back(cells, sorted(cells))  # no reserved squares: the pets stand where the formation put them

        def pets_of(team):
            subs = lineup.sub_tids(tpl, team)
            return lineup.team_pets(cfg, team, rule, subs)
        seeds = [data.seed, *battle_seeds(args.seeds - 1)]
        played = phase_buff.played(mode, buff, tpl_daily)
        return {"tpl": tpl, "cells": cells, "free": free, "data": data.SerializeToString(), "seeds": seeds,
                "pets_of": pets_of, "meta": lambda: lineup._history_meta(account, tpl_hash, digest, args.ults, played, None, seeds)}
    w.stage = stage
    return w


def _store_exists():
    return (history.history_dir(cli=True) / "battles.db").is_file()  # read-only commands must not create it


def transfer(args, argv):
    """Run the `transfer` command: print the counts, return 0."""
    forms = []
    if _store_exists():
        with open_store() as store:
            forms = formations(store)
    cases, tally, per_stage = {}, {s: {"played": 0, "moved": 0, "win": 0, "all": 0, "errors": 0}
                                   for s in ("record", "list")}, []
    if forms:
        w = _setup(args)
        if args.stage:
            keep = {g for g, rows in w.smap.items() if any(r[0] in args.stage for r in rows)}
            forms = [f for f in forms if f[2] in keep]
        by_grp = {}
        for f in forms:
            by_grp.setdefault(f[2], []).append(f)
        rows = []
        for grp, gf in by_grp.items():
            st = [r for r in single_field(w.smap.get(grp)) if not args.stage or r[0] in args.stage]
            if not st:
                cases.update({f[0]: "no_stage" for f in gf})
            rows += [(r, grp, gf) for r in st]
        n_form = sum(len(gf) for _, _, gf in rows)
        print(f"{n_form} formations x {args.seeds} seeds = {n_form * args.seeds} battles, one process")  # OPT-28 step 6
        for row, grp, gf in sorted(rows, key=lambda x: x[0][0]):
            stage, rule, line, _ = row
            prep = w.stage(row, gf)
            args_ = (stage, grp, rule, gf)
            tail = (prep["tpl"], prep["free"], prep["cells"], w.owned, prep["seeds"])
            pets_of = prep.get("pets_of")
            if any(fit(f[4], prep["tpl"], prep["free"], prep["cells"], w.owned, _pets(f[4], w.owned, pets_of))["case"] == "ok"
                   for f in gf if f[3] == 1):
                run = lineup.history_run(args, "records", argv, prep["meta"], {stage: line})
                try:
                    lineup._init(str(work_dir()), prep["data"], prep["tpl"], w.roster, w.ults,
                                 {**run.log, "source": "transfer"} if run else None)
                    res = play_formations(*args_, *tail, pets_of=pets_of)
                finally:
                    lineup._close_log()
                    lineup.history_finish(run)
            else:
                res = play_formations(*args_, *tail, pets_of=pets_of)
            n = len(prep["seeds"])
            st_row = {"stage": stage, "played": 0, "win": 0, "all": 0}
            for bt_id, src, r, wins, errors, _ in res:
                cases.setdefault(bt_id, r["case"])
                if r["case"] != "ok":
                    continue
                t = tally[src]
                t["played"] += 1
                t["moved"] += r["moved"] > 0
                t["win"] += wins >= 1
                t["all"] += wins == n
                t["errors"] += errors
                st_row["played"] += 1
                st_row["win"] += wins >= 1
                st_row["all"] += wins == n
            per_stage.append(st_row)
    counts = {}
    for c in cases.values():
        counts[c] = counts.get(c, 0) + 1
    print(f"formations: {len(forms)}; cases: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"))
    t = tally
    print(f"played: record {t['record']['played']} (moved {t['record']['moved']}), list {t['list']['played']}"
          f" (moved {t['list']['moved']})")
    for src in ("record", "list"):
        print(f"{src}: at least 1 win {t[src]['win']}, all {args.seeds} seeds won {t[src]['all']},"
              f" host errors {t[src]['errors']}")
    for r in per_stage:
        print(f"stage {r['stage']}: played {r['played']}, at least 1 win {r['win']}, all won {r['all']}")
    return 0


def _record_row(rec):
    d, o = rec.data, rec.output
    rounds = list(o.rounds)
    first = rounds[0].Input.self if rounds else None
    units = formation_units(first.slotUnits) if first is not None else []
    return (rec.id, rec.ts, o.btSvrVersion, int(d.isBackstage), int(d.mode), d.groupID, d.attrRuleID, d.seed,
            len(rounds), sum(len(r.Input.ops) for r in rounds), history.canon(units),
            _fairy(first) if first is not None else None, int(o.result), o.damage, o.battleSecs)


def _store_record(db, rec, capture, stream, frame, ms, cnt):
    row = _record_row(rec)
    data = rec.SerializeToString(deterministic=True)
    sha = history.sha(data)
    cur = db.execute("INSERT OR IGNORE INTO records VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row + (sha,))
    if cur.rowcount:
        cnt["records_new"] += 1
        db.execute("INSERT OR IGNORE INTO blobs VALUES (?,?,?)", (sha, "btrecord", data))
    elif db.execute("SELECT blob FROM records WHERE record_id=?", (rec.id,)).fetchone()[0] != sha:
        cnt["records_conflicts"] += 1
    _sight(db, "record", rec.id, capture, stream, frame, ms, cnt)


def _store_lineup(db, e, grp, capture, stream, frame, ms, cnt):
    teams = list(e.selfTeams.teams)
    units = history.canon(formation_units(teams[0].slotUnits) if teams else [])
    art = _fairy(teams[0]) if teams else None
    cur = db.execute("INSERT OR IGNORE INTO lineups VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (e.btID, grp, e.createTs, int(e.control), e.winCount, e.totalCount, len(teams), units, art, ms))
    if cur.rowcount:
        cnt["lineups_new"] += 1
    else:
        old = db.execute("SELECT grp, units, svr_ms FROM lineups WHERE bt_id=?", (e.btID,)).fetchone()
        if tuple(old[:2]) != (grp, units):
            cnt["lineups_conflicts"] += 1
        elif old[2] is None or ms > old[2]:  # the counts of the newest sighting stay; a tie keeps the stored ones
            db.execute("UPDATE lineups SET win_count=?, total_count=?, svr_ms=? WHERE bt_id=?",
                       (e.winCount, e.totalCount, ms, e.btID))
            cnt["lineups_updated"] += 1
    _sight(db, "lineup", e.btID, capture, stream, frame, ms, cnt, e.winCount, e.totalCount)


def _store_share(db, e, type_, id_, capture, stream, frame, pos, ms, cnt):
    sha = history.sha(e.SerializeToString(deterministic=True))
    forms = list(e.formations)
    units = history.canon([[t.teamID, formation_units(t.slotUnits)] for t in forms])
    arts = history.canon([_fairy(t) or 0 for t in forms])
    cur = db.execute("INSERT OR IGNORE INTO share_lineups VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (type_, id_, sha, e.btRecordID or None, e.btGroupID, e.stdLvID, e.param, e.damage, e.ts,
                      int(e.control), len(forms), units, arts, history.canon(list(e.roundDamages))))
    cnt["share_new"] += cur.rowcount
    cur = db.execute("INSERT OR IGNORE INTO share_sightings VALUES (?,?,?,?,?,?)", (sha, capture, stream, frame, pos, ms))
    cnt["share_sightings_new"] += cur.rowcount


def _sight(db, kind, bt_id, capture, stream, frame, ms, cnt, wins=None, total=None):
    cur = db.execute("INSERT OR IGNORE INTO record_sightings VALUES (?,?,?,?,?,?,?,?)",
                     (kind, bt_id, capture, stream, frame, ms, wins, total))
    cnt["sightings_new"] += cur.rowcount
    if not cur.rowcount and wins is not None:  # a sighting stored before the counts were kept
        db.execute("UPDATE record_sightings SET win_count=?, total_count=? WHERE kind=? AND bt_id=? AND capture=? "
                   "AND stream=? AND frame=? AND win_count IS NULL", (wins, total, kind, bt_id, capture, stream, frame))


def _read_stream(db, dn, capture, pool, key, cnt):
    from google.protobuf import message_factory
    from tools.replay_battles import find_battles
    up = dn.with_name(dn.name.replace("_dn.bin", "_up.bin"))
    dn_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Dn"))
    reqs = _requests(up, pool, key, cnt)
    top = 0
    for i, (_, body) in enumerate(Framing("len:u32be").feed(dn.read_bytes())):
        flag, data = _open(body, key)
        if flag is None:
            cnt["undecoded"] += 1
            continue
        if flag & PUSH == PUSH:
            cnt["pushes"] += 1
            continue
        try:
            m = dn_cls.FromString(data)
        except Exception:
            cnt["undecoded"] += 1
            continue
        if m.WhichOneof("reply") == "share_lineup":
            b = m.share_lineup
            name = b.WhichOneof("body")
            req = reqs.get(m.cliSeq)
            if name not in SHARE_LISTS:  # the account's own shares (queryHistory, share, cancel)
                cnt["other"][name] = cnt["other"].get(name, 0) + 1
                continue
            cnt["share_replies"][name] = cnt["share_replies"].get(name, 0) + 1
            if req is None:
                cnt["share_unpaired"] += 1
            elif req[0] != name:
                cnt["share_other_action"] += 1
            else:
                for pos, e in enumerate(getattr(b, name).lineups):
                    _store_share(db, e, req[1], req[2], capture, dn.name, i, pos, m.svrMs, cnt)
            continue
        if m.WhichOneof("reply") != "btrecord":
            for _, _, out in find_battles(m):  # the account's own battles; a record's version is another player's
                top = max(top, out.btSvrVersion)
            cnt["no_reply" if m.WhichOneof("reply") is None else "other_modules"] += 1
            continue
        b = m.btrecord
        name = b.WhichOneof("body")
        cnt["replies"][name] = cnt["replies"].get(name, 0) + 1
        req = reqs.get(m.cliSeq)
        if name == "queryBtRecord":
            rec = b.queryBtRecord
            if req is None or req[0] != name:
                cnt["unpaired"] += 1
            elif req[1] != rec.id:
                cnt["id_mismatch"] += 1
            elif not rec.id or not rec.HasField("data") or not rec.HasField("output"):
                cnt["empty"] += 1
            else:
                _store_record(db, rec, capture, dn.name, i, m.svrMs, cnt)
        elif name == "recommendBtRecord":
            if req is None or req[0] != name:
                cnt["unpaired"] += 1
            elif not req[1]:
                cnt["no_group"] += 1
            else:
                for r in b.recommendBtRecord.records:
                    if not r.entry.btID:
                        cnt["empty"] += 1
                    else:
                        _store_lineup(db, r.entry, req[1], capture, dn.name, i, m.svrMs, cnt)
        else:
            cnt["other"][name] = cnt["other"].get(name, 0) + 1
    if top:
        db.execute("INSERT INTO record_meta VALUES ('max_bt_version', ?) "
                   "ON CONFLICT(key) DO UPDATE SET value=MAX(value, excluded.value)", (top,))


def harvest(store, dirs, pool, key):
    """Fold the btrecord replies of the capture folders `dirs` into `store`; returns the counts dict."""
    from gamelab.server import replay
    from tools import capture_run
    cnt = {"folders": 0, "gate_streams": 0, "own_server": 0, "bad_streams": 0, "missing_dn": 0, "undecoded": 0,
           "pushes": 0, "no_reply": 0, "other_modules": 0, "replies": {}, "other": {}, "unpaired": 0,
           "id_mismatch": 0, "empty": 0, "no_group": 0, "records_new": 0, "lineups_new": 0, "sightings_new": 0,
           "records_conflicts": 0, "lineups_conflicts": 0, "lineups_updated": 0, "cliseq_reused": 0, "not_gate": 0,
           "share_replies": {}, "share_unpaired": 0, "share_other_action": 0, "share_new": 0, "share_sightings_new": 0,
           "max_version": None}
    seen = set()
    db = store.db
    for d in dirs:
        d = Path(d)
        if d.resolve() in seen:
            continue
        seen.add(d.resolve())
        cnt["folders"] += 1
        db.execute("BEGIN IMMEDIATE")
        try:
            gate = capture_run.gate_dn_streams(d, key)
            cnt["not_gate"] += sum(  # an up stream the gate test dropped: no conn request, or a frame that failed it
                1 for up in d.glob("*_up.bin")
                if not any(s in up.name for s in replay.OWN_SERVER)
                and up.with_name(up.name.replace("_up.bin", "_dn.bin")) not in gate)
            for dn in gate:
                cnt["gate_streams"] += 1  # includes the own-server ones, which are then skipped
                if any(s in dn.name for s in replay.OWN_SERVER):
                    cnt["own_server"] += 1
                    continue
                if not dn.is_file():
                    cnt["missing_dn"] += 1
                    continue
                try:
                    _read_stream(db, dn, d.name, pool, key, cnt)
                except FrameError:
                    cnt["bad_streams"] += 1
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    row = db.execute("SELECT value FROM record_meta WHERE key='max_bt_version'").fetchone()
    cnt["max_version"] = row[0] if row else None
    return cnt


# The pack hash of a record's `record_checks` row: a record of the version of the pack's startup hotfix file plays with
# the file, under another hash than the rest (`gamelab.hotfix.Versions`). Three parameters: `of_pack(pack)`.
PACK_OF = "CASE r.bt_version WHEN ? THEN ? ELSE ? END"


def of_pack(pack):
    """`pack` as `hotfix.Versions`: a plain hash is a pack without a file."""
    return pack if isinstance(pack, hotfix.Versions) else hotfix.Versions(None, pack, pack)


def play_of(play, msg, mode):
    """`play(msg)`, or `play(msg, "auto")` for a battle that plays with the hotfix file."""
    return play(msg) if mode == "off" else play(msg, mode)


def by_mode(store, digest=None, pack=None, versions=None):
    """{mode: {"n": stored records, <verdict>: rows of (digest, pack), "checked": rows, "not_checked": n - checked}}
    over the stored records (SIM-17), only those of `versions` (`bt_version`s) when given; with no digest every record
    counts as not checked. A mode with no stored record has no entry."""
    vs = sorted(set(versions)) if versions else []
    vf = f" WHERE r.bt_version IN ({','.join('?' * len(vs))})" if vs else ""
    q = store.db.execute
    out = {int(m): {"n": n, **dict.fromkeys(VERDICTS, 0), "checked": 0, "not_checked": n}
           for m, n in q("SELECT r.mode, COUNT(*) FROM records r" + vf + " GROUP BY 1 ORDER BY 1", vs)}
    if digest is not None:
        for m, v, n in q("SELECT r.mode, c.verdict, COUNT(*) FROM records r JOIN record_checks c USING (record_id) "
                         f"WHERE c.engine_digest=? AND c.pack_hash={PACK_OF}" + vf.replace(" WHERE", " AND") + " GROUP BY 1, 2",
                         (digest, *of_pack(pack), *vs)):
            row = out[int(m)]
            row[v] = n
            row["checked"] += n
            row["not_checked"] -= n
    return out


def share_stats(store):
    """{"seen", "ids", "stored", "sorted", "lists", "by_type": {type: {"seen", "distinct", "ids"}}} of the share tables
    (counts only). `seen` is the sightings, `ids` the distinct non-empty record ids of the entries, `stored` those that
    are a `records` row; a list is one reply (capture, stream, frame) and `sorted` when its entries, in list order, never
    rise in (param, damage); a one-entry list is sorted."""
    q = lambda sql: store.db.execute(sql).fetchall()  # noqa: E731
    seen = q("SELECT COUNT(*) FROM share_sightings")[0][0]
    ids, stored = q("SELECT COUNT(DISTINCT record_id), COUNT(DISTINCT CASE WHEN record_id IN (SELECT record_id FROM records) "
                    "THEN record_id END) FROM share_lineups WHERE record_id IS NOT NULL")[0]
    lists = {}
    for cap, st, fr, param, dmg in q("SELECT s.capture, s.stream, s.frame, l.param, l.damage FROM share_sightings s "
                                     "JOIN (SELECT entry_sha, MIN(param) param, MIN(damage) damage FROM share_lineups "
                                     "GROUP BY entry_sha) l USING (entry_sha) ORDER BY s.capture, s.stream, s.frame, s.pos"):
        lists.setdefault((cap, st, fr), []).append((param, dmg))
    ok = sum(all(a >= b for a, b in zip(v, v[1:])) for v in lists.values())
    by_type = {t: {"seen": n, "distinct": d, "ids": r} for t, n, d, r in q(
        "SELECT l.type, COUNT(s.entry_sha), COUNT(DISTINCT s.entry_sha), COUNT(DISTINCT l.record_id) FROM share_sightings s "
        "JOIN share_lineups l USING (entry_sha) GROUP BY 1 ORDER BY 1")}
    return {"seen": seen, "ids": ids, "stored": stored, "sorted": ok, "lists": len(lists), "by_type": by_type}


def share_lines(d):
    out = [f"share lineups: {d['seen']} entries seen, {d['ids']} distinct record ids, {d['stored']} of {d['ids']} "
           f"stored as records; lists sorted by (param, damage): {d['sorted']} of {d['lists']}"]
    out += [f"share type {t}: {v['seen']} entries seen, {v['distinct']} distinct, {v['ids']} record ids"
            for t, v in sorted(d["by_type"].items())]
    return out


def mode_lines(rows):
    """One line per mode: `mode M: exact a, winner b, no c, unverifiable d, error e; sum n`, with `; not checked k`
    when some records have no row and `mode M: not checked n` when none has."""
    out = []
    for m in sorted(rows):
        r = rows[m]
        if r["checked"] == 0:
            out.append(f"mode {m}: not checked {r['n']}")
            continue
        out.append(f"mode {m}: exact {r['exact']}, winner {r['winner']}, no {r['no']}, unverifiable "
                   f"{r['unverifiable']}, error {r['error']}; sum {r['checked']}"
                   + (f"; not checked {r['not_checked']}" if r["not_checked"] else ""))
    return out


def stats(store, digest=None, pack=None):
    """Counts; `store` None (no battles.db yet) gives zeros without creating one. `by_mode` counts the stored
    records per mode and, with `digest` and `pack`, their `record_checks` rows."""
    if store is None:
        return {**dict.fromkeys(("records", "lineups", "record_sightings", "record_meta", "record_checks",
                                 "share_lineups", "share_sightings"), 0),
                "sightings_by_kind": {}, "formations_per_group": [], "checks_by_verdict": {}, "by_mode": {},
                "share": {"seen": 0, "ids": 0, "stored": 0, "sorted": 0, "lists": 0, "by_type": {}}}
    q = lambda sql: store.db.execute(sql).fetchall()  # noqa: E731
    out = {t: q(f"SELECT COUNT(*) FROM {t}")[0][0]
           for t in ("records", "lineups", "record_sightings", "record_meta", "record_checks", "share_lineups",
                 "share_sightings")}
    out["sightings_by_kind"] = dict(q("SELECT kind, COUNT(*) FROM record_sightings GROUP BY 1 ORDER BY 1"))
    out["formations_per_group"] = [n for (n,) in q("SELECT COUNT(*) FROM lineups GROUP BY grp ORDER BY 1")]
    out["checks_by_verdict"] = dict(q("SELECT verdict, COUNT(*) FROM record_checks GROUP BY 1 ORDER BY 1"))
    out["by_mode"] = by_mode(store, digest, pack)
    out["share"] = share_stats(store)
    return out


def verdict_of(got, want, same_version):
    """error (no outcome: the host raised), exact (equal tuples), winner (equal result codes), else `no` when the
    record is on today's version, `unverifiable` on an older one. Today's version is the highest `btSvrVersion` of the
    account's own battle replies in the captures (`max_bt_version`; the btrecord replies are other players' and do not
    count), ASSUMED to be the version the hosted pack plays. The engine's own `btSvrVersion` (`engine_version` in
    `record_checks`) is the same counter, `ed.battleCheckVersion`: the pack sets it, and a startup hotfix file sets a higher
    one, so a pack played without its file gives a lower number (docs/sim/rules.md, "Scripts by battle-server version").
    The client compares only its thousands with the record's (READ IN CODE, `hu_game_common2.lua` 264100-264170)."""
    if got is None:
        return "error"
    if got == want:
        return "exact"
    if got[0] == want[0]:
        return "winner"
    return "no" if same_version else "unverifiable"


VERDICTS = ("exact", "winner", "unverifiable", "no", "error")


def check(store, record_cls, msg_cls, play, digest, pack, rerun=False, versions=None):
    """Replay each stored record that has no `record_checks` row for (digest, pack), or whose row was made against
    another `max_version` than today's (`stale`: a later harvest raised it, so same_version may have changed), or every
    record with `rerun`, through `play(BtMsg) -> BtOutput dict` (raises on a host error) and store the verdict.
    Returns the counts (`checked` includes `stale`, `already` is the rows still current). With `versions` (a set of
    `bt_version`), only those records are selected, played and counted (`records` is the number selected). `pack` is a
    pack hash or `hotfix.Versions`; `play` gets a second argument for a record that plays with the hotfix file."""
    from tools import replay_battles as rb
    db, pack = store.db, of_pack(pack)
    row = db.execute("SELECT value FROM record_meta WHERE key='max_bt_version'").fetchone()
    if row is not None:
        top = int(row[0])
    else:
        top = db.execute("SELECT MAX(bt_version) FROM records").fetchone()[0] or 0
    vs = sorted(set(versions)) if versions else None
    vf = f" r.bt_version IN ({','.join('?' * len(vs))})" if vs else ""
    total = db.execute("SELECT COUNT(*) FROM records r" + (" WHERE" + vf if vs else ""), vs or ()).fetchone()[0]
    todo = db.execute(
        "SELECT r.record_id, r.bt_version, b.data, EXISTS (SELECT 1 FROM record_checks c WHERE c.record_id = r.record_id"
        f" AND c.engine_digest = ? AND c.pack_hash = {PACK_OF}) FROM records r JOIN blobs b ON b.sha256 = r.blob"
        + ("" if rerun and not vs else " WHERE")
        + vf + (" AND" if vs and not rerun else "")
        + ("" if rerun else " NOT EXISTS (SELECT 1 FROM record_checks c WHERE c.record_id = r.record_id"
                            f" AND c.engine_digest = ? AND c.pack_hash = {PACK_OF} AND c.max_version = ?)")
        + " ORDER BY r.record_id",
        (digest, *pack) + tuple(vs or ()) + (() if rerun else (digest, *pack, top))).fetchall()
    cnt = {"records": total, "checked": 0, "already": 0 if rerun else total - len(todo),
           "stale": 0 if rerun else sum(t[3] for t in todo)}
    for rid, ver, blob, _ in todo:
        rec = record_cls.FromString(blob)
        want = rb.outcome_of_proto(rec.output)
        got = out = err = None
        try:
            out = play_of(play, rb.battle_msg(msg_cls, rec.data, rec.output), pack.mode(ver))
            got = rb.outcome_of_engine(out)
        except Exception as e:
            err = (f"{type(e).__name__}: {e}")[:500]
        same = int(ver == top)
        v = verdict_of(got, want, bool(same))
        db.execute("INSERT OR REPLACE INTO record_checks VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (rid, digest, pack.of(ver), v, ver, top, same, out.get("btSvrVersion", 0) if out else None,
                    got[0] if got else None, got[1] if got else None, got[2] if got else None, err))
        db.commit()
        cnt["checked"] += 1
    return cnt


def check_summary(store, digest, pack, versions=None):
    """Verdict counts of the (digest, pack) rows, by same_version and by the record's backstage flag; with
    `versions`, only the rows of records of those `bt_version`s."""
    vs = sorted(set(versions)) if versions else []
    vf = f" AND r.bt_version IN ({','.join('?' * len(vs))})" if vs else ""
    q = store.db.execute
    out = {"verdicts": {v: 0 for v in VERDICTS}, "by_same_version": {}, "by_backstage": {},
           "by_mode": by_mode(store, digest, pack, versions)}
    for v, n in q("SELECT c.verdict, COUNT(*) FROM record_checks c JOIN records r USING (record_id) "
                  f"WHERE c.engine_digest=? AND c.pack_hash={PACK_OF}" + vf + " GROUP BY 1", (digest, *of_pack(pack), *vs)):
        out["verdicts"][v] = n
    for key, col in (("by_same_version", "c.same_version"), ("by_backstage", "r.backstage")):
        for k, v, n in q(f"SELECT {col}, c.verdict, COUNT(*) FROM record_checks c JOIN records r USING (record_id) "
                         f"WHERE c.engine_digest=? AND c.pack_hash={PACK_OF}" + vf + " GROUP BY 1, 2 ORDER BY 1, 2",
                         (digest, *of_pack(pack), *vs)):
            out[key].setdefault(int(k), {})[v] = n
    return out


def run_check(store, record_cls, msg_cls, digest, pack, rerun=False, versions=None):
    """`check` with one hosted runtime for each hotfix mode (a new one after an error); prints the counts."""
    from gamelab.sim import host
    box = {}

    def play(m, mode="off"):
        if mode not in box:
            lua = host.new_runtime(hotfix=mode)
            host.load(lua)
            box[mode] = lua
        try:
            return host.run(box[mode], host.lua_shape(m))
        except Exception:  # a Lua error leaves the engine mid-battle
            box.pop(mode, None)
            raise

    cnt = check(store, record_cls, msg_cls, play, digest, pack, rerun, versions)
    s = check_summary(store, digest, pack, versions)
    _print_check(cnt, s)
    return cnt


def _print_check(cnt, s):
    for k in ("records", "checked", "already", "stale"):
        print(f"{k}: {cnt[k]}")
    for v in VERDICTS:
        print(f"{v}: {s['verdicts'][v]}")
    print(f"sum: {sum(s['verdicts'].values())}")
    print(f"by same_version: {s['by_same_version']}")
    print(f"by backstage: {s['by_backstage']}")
    print("\n".join(mode_lines(s.get("by_mode", {}))), end="\n" if s.get("by_mode") else "")


PET_CLASSES = ("no_stage", "multi_team", "several_rules", "no_pet_rule", "pet_rule", "eligible_with_pet",
               "eligible_without_pet", "not_eligible", "not_eligible_with_pet")


def pet_counts(forms, smap, use_pet, pets_of):
    """{class: count} over `forms` (`formations` rows) for the classes of the module docstring (`pets`); each formation
    counts in exactly one of the first five, and a `pet_rule` one also in one of the last four. `smap` is
    `stage_map(lua)`, `use_pet(rule) -> bool`, `pets_of(hero tids, rule, hero subordinate tids) -> tuple`."""
    out = dict.fromkeys(PET_CLASSES, 0)
    for _, _, grp, teams, units in forms:
        rules = {r[1] for r in smap.get(grp, ())}
        if not rules:
            out["no_stage"] += 1
        elif teams != 1:
            out["multi_team"] += 1
        elif len(rules) > 1:
            out["several_rules"] += 1
        else:
            rule = next(iter(rules))
            if not use_pet(rule):
                out["no_pet_rule"] += 1
                continue
            out["pet_rule"] += 1
            heroes = tuple(u[1] for u in units if u[0] == "hero")
            subs = tuple(u[1] for u in units if u[0] == "sub" and u[3] is not None)
            has_pet = any(u[0] == "pet" for u in units)
            if pets_of(heroes, rule, subs):
                out["eligible_with_pet" if has_pet else "eligible_without_pet"] += 1
            else:
                out["not_eligible_with_pet" if has_pet else "not_eligible"] += 1
    return out


def _read_formations():
    """`formations` rows from <history>/battles.db opened read-only; [] when there is no file or no table."""
    import sqlite3
    from urllib.parse import quote
    from types import SimpleNamespace
    db = history.history_dir(cli=True) / "battles.db"
    if not db.is_file():
        return []
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        return formations(SimpleNamespace(db=con))
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise
    finally:
        con.close()


def run_pets():
    """Prints `pet_counts` of the stored formations with one hosted runtime (none when there are no formations)."""
    forms = _read_formations()
    if forms:
        from gamelab.sim import host
        lua = host.new_runtime()
        host.load(lua)
        cnt = pet_counts(forms, stage_map(lua), lambda r: lineup.use_camp_pet(lua, r),
                         lambda h, r, s: lineup.team_pets(lua, h, r, s))
    else:
        cnt = dict.fromkeys(PET_CLASSES, 0)
    print(f"formations: {len(forms)}")
    for k in PET_CLASSES:
        print(f"{k}: {cnt[k]}")
    n = cnt["eligible_with_pet"] + cnt["eligible_without_pet"]
    print(f"pet check: {cnt['eligible_without_pet']} of {n} formations whose team has a camp pet were sent without it")
    return cnt


def _print(d):
    for k, v in d.items():
        if k not in ("by_mode", "share"):
            print(f"{k}: {v}")
    if d.get("share"):
        print("\n".join(share_lines(d["share"])))
    if d.get("by_mode"):
        print("\n".join(mode_lines(d["by_mode"])))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    hv = sub.add_parser("harvest", help="read the btrecord replies of capture stream folders into the store")
    hv.add_argument("dirs", nargs="*", type=Path, help="folders of *_up.bin/*_dn.bin (default: all in captures/streams)")
    sub.add_parser("stats", help="print counts (no uid, no record ID)")
    ck = sub.add_parser("check", help="replay each stored record in the hosted engine and store a verdict")
    ck.add_argument("--rerun", action="store_true", help="check records that already have a row, replacing it")
    ck.add_argument("--bt-version", type=int, action="append", metavar="V", dest="bt_version",
                    help="check only the records of this bt_version (repeatable)")
    sub.add_parser("pets", help="count stored formations sent without their team's camp pet (OPT-29)")
    tr = sub.add_parser("transfer", help="play every stored formation with this account's heroes (OPT-22 step 4)")
    tr.add_argument("--captures", type=Path, nargs="+", help="capture stream folders (default: every readable one)")
    tr.add_argument("--stage", type=int, action="append", help="Stage ID (repeatable; default: every group's stages)")
    tr.add_argument("--seeds", type=int, default=3)
    tr.add_argument("--ults", choices=("backstage", "auto"), default="backstage")
    tr.add_argument("--buff-date", default="auto", help="as tools.lineup")
    tr.add_argument("--account", choices=("newest", "login", "template"), default="newest")
    tr.add_argument("--uid", type=int)
    accounts.add_argument(tr)
    tr.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="login replies from the fetch sessions beside the captures (tools.lineup --account-from)")
    tr.add_argument("--history", choices=("on", "off"), default="on")
    args = ap.parse_args(argv)
    if args.cmd == "transfer" and args.seeds < 1:
        ap.error("--seeds must be 1 or more")
    if args.cmd == "transfer" and args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    if args.cmd == "transfer":
        try:
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)
    if args.dir:
        os.environ[history.HISTORY_ENV] = args.dir
    pool = key = dirs = None
    if args.cmd in ("check", "pets"):
        from gamelab.sim import host
        if not host.available():
            sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
        pool = host.pool() if args.cmd == "check" else None
    if args.cmd == "harvest":
        from gamelab.server import codec
        from gamelab.sim import host
        if not host.available():
            sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
        key = codec.request_key()
        if key is None:
            sys.exit(f"no request key in {work_dir('keys')}: the frames cannot be opened (LD-9)")
        pool = host.pool()
        if args.dirs:
            missing = [d for d in args.dirs if not d.is_dir()]
            if missing:
                sys.exit(f"not a folder: {', '.join(d.name for d in missing)}")
            dirs = args.dirs
        else:
            streams = work_dir("captures") / "streams"
            if not streams.is_dir():  # the hot-update work folder has no captures: they are in afk-work
                streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
            if not streams.is_dir():
                sys.exit(f"no captures: {streams} does not exist; pass folders")
            dirs = sorted(p for p in streams.iterdir() if p.is_dir())
            sessions = streams.parents[1] / "records" / "sessions"  # tools.fetch_records run folders
            if sessions.is_dir():
                dirs += sorted(p for p in sessions.iterdir() if p.is_dir())
    if args.cmd == "transfer":
        try:
            return transfer(args, sys.argv[1:] if argv is None else list(argv))
        except InsideRepoError as e:
            sys.exit(str(e))
    if args.cmd == "pets":
        try:
            run_pets()
        except InsideRepoError as e:
            sys.exit(str(e))
        return 0
    try:
        store = open_store() if args.cmd == "harvest" or _store_exists() else None
    except InsideRepoError as e:
        sys.exit(str(e))
    vers = sorted(set(args.bt_version)) if args.cmd == "check" and args.bt_version else None
    if vers:
        print(f"bt_version: {vers}")
    if store is None:  # stats or check on a folder with no battles.db: zeros, nothing created
        if args.cmd == "check":
            _print_check({"records": 0, "checked": 0, "already": 0, "stale": 0},
                         {"verdicts": dict.fromkeys(VERDICTS, 0), "by_same_version": {}, "by_backstage": {}})
        else:
            _print(stats(None))
        return 0
    if args.cmd == "check":
        from google.protobuf import message_factory
        get = lambda n: message_factory.GetMessageClass(pool.FindMessageTypeByName(n))  # noqa: E731
        with store:
            if vers:
                have = [r[0] for r in store.db.execute("SELECT DISTINCT bt_version FROM records ORDER BY 1")]
                if any(v not in have for v in vers):
                    sys.exit(f"no stored record of bt_version {[v for v in vers if v not in have]}; stored: {have}")
            run_check(store, get("msg.BtRecord"), get("msg.BtMsg"), history.engine_digest(), hotfix.versions(work_dir()),
                      args.rerun, vers)
        return 0
    with store:
        _print(harvest(store, dirs, pool, key) if args.cmd == "harvest"
               else stats(store, history.engine_digest(), hotfix.versions(work_dir())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
