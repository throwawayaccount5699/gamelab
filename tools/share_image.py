"""Draw a team's formation for one stage as a PNG, in the style of the game's share card (OPT-6).

    GAMELAB_WORK_DIR=<work folder whose igame/ is the pack the client runs> \\
        python -m tools.share_image <capture streams dir> [...] --stage 8200100 --team 1,2,3,4,5 [--out f.png]

Why: tools.lineup prints teams as hero IDs in template slot order, which the player cannot place in game. The engine
knows where each unit stands: the team is played once (same battle as tools.lineup: the player's template, the
stage's group and rule, `--ults`), and every unit's `battleStart_hexgonPosition` and `position` (world x, y)
are read when the engine creates the unit (`ed.BattleEngine.GetNewInstanceId`, wrapped; READ IN CODE,
game_module1). The picture puts each player unit on its hex at its world position, enemies' side up.

Summons are not drawn: the wrapper sees every player-camp unit created during the whole battle, and summons made
mid-battle (e.g. hero 108's) would otherwise show as extra slot-0 "pets". Both ways the engine makes one,
`ed.BattleEngine:AddSummonUnit` (puts `is_summoned = true` in the config it passes to `ed.unitCreate`) and
`ed.BattleEngine:SummonUnit` (sets `unit.config.is_summoned = true` before `AddUnit`), mark it, and the engine's
own checks read `unit.config.is_summoned` (READ IN CODE, game_module1 of the hot-update pack). Camp pets are
placed from the template (`isCampPet`), not summoned, so they stay (READ IN CODE, game_module1: `isCampPet` set on
`genNewStdLvHeroData`'s output). ASSUMED: no player-camp unit other than a summon is added mid-battle
(`TrySpawnMonster` and `AddWaveMonsters` add wave units).

The artifact (OPT-12): `--artifact ID` plays the team with that owned artifact (the config's `Fairy`; tools.lineup
phase 4 picks it), else the template's. The card and the layout name it: id, level, `Fairy.DisplayName`, which
`WORK/artifact_names.json` ({"<id>": "<English>"}), when present, overrides.

`--ults backstage` (default) plays the battle as the formation screen's auto-battle button does (server-run,
`isBackstage`); `--ults auto` as the Battle button with the auto-ult button on (`isBackstage` off).

`--seeds N` also plays N-1 more seeds (gamelab.sim.rng.battle_seeds) and prints the wins of N: the card shows the
capture's seed, one sample of a battle whose outcome depends on the seed (SIM-6).

`--buff-date {now,template,YYYY-MM-DD}` (default `now`) sets the phase's daily buff as tools.lineup does
(tools.phase_buff): the template's own level is the capture day's. The run prints the buff it plays.

`--account` and `--uid` (OPT-17) as in tools.lineup: the newest login of the uid gives the roster and, by default (`newest`),
the player-wide battle parts when it is later than the template.

Battle history (OPT-24, maintainer decision 2026-12-04): every battle the command plays is logged to the history
store (tools.history) with the site `draw`, one run per call, as tools.stage_pngs's drawings are; `--history off`
logs nothing.

`--json PATH` also writes the layout (stage, line, team, artifact, result, damage, units with world x, y) so one
page can draw several teams.

Names: `Unit.DisplayName` from the config (the pack's text is Chinese). The English names are downloaded content
(LD-14), so `WORK/hero_names.json` ({"<tid>": "<name>"}, built by tools.hero_names), when present, overrides them.
Written to WORK/share/<stage>-<team>.png: game text and art stay in the work folder.
The picture (OPT-56) is design A, drawn by `tools.share_card.draw` from a card that `tools.card_rules.build_card`
builds: the board with the player's and the enemy's units on their squares (the wrapper also records the enemy camp's
units), the artifact tab, the team as the game's hero icons with the charm line under each, and the card's manifest
embedded in the PNG. Each unit's square is `card_rules.cell_of(x, y)` of the engine's position; a unit farther than 0.25
from a square's centre is counted and printed. A unit is a `hero` when its tid is in the team, a `sub` when it is a
`Unit.SubordinateID` of a team hero, else a `pet`. The hero records are the login's (the ones the engine played), the
tables come from one config read (`tools.card_tables.read`, English text from `tools.stage_pngs.english_text`, config
text without it). The config paths of the art are read there; the files come from tools.hero_art (`--art`, default
`WORK/art/`, else `afk-work/art/` beside the main checkout). Without them the picture falls back to shapes and names, and
the count of files not found is printed.
"""
import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.server import codec  # noqa: E402
from tools import accounts, lineup, phase_buff  # noqa: E402

CELL_TOLERANCE = 0.25  # a unit farther than this (world units) from its square's centre is counted

SNAPSHOT = """
SNAP, FOES = {}, {}
local seen = {}
local E = ed.BattleEngine
local orig = E.GetNewInstanceId
E.GetNewInstanceId = function(self, ...)
  for _, u in ipairs(self.unit_list or {}) do
    if not seen[u] then
      seen[u] = true
      if u.camp == ed.BattleCamp.player then
        if not (u.config and u.config.is_summoned) then
          SNAP[#SNAP + 1] = {tid = u.tid, slot = u.config and u.config.slotId or 0, x = u.position[1], y = u.position[2],
                             pet = u.isCampPet or (u.tid or 0) >= 5000, name = ed.lookupDataTable('Unit', 'DisplayName', u.tid) or ''}
        end
      elseif not (u.config and u.config.is_summoned) then
        FOES[#FOES + 1] = {tid = u.tid, x = u.position[1], y = u.position[2], level = u.level or 0}
      end
    end
  end
  return orig(self, ...)
end
"""


def check_team(team, owned, hero_slots):
    """Raise ValueError unless `team` (hero tids, in tools.lineup's order) is a non-empty list of distinct heroes the
    login owns (`owned`), no more than the template has `hero_slots`; fewer is allowed."""
    if not team:
        raise ValueError("the team is empty")
    repeated = sorted({h for h in team if team.count(h) > 1})
    if repeated:
        raise ValueError(f"hero {repeated[0]} is in the team more than once")
    unowned = [h for h in team if h not in owned]
    if unowned:
        raise ValueError(f"hero {unowned[0]} is not in the login's roster")
    if len(team) > len(hero_slots):
        raise ValueError(f"{len(team)} heroes, but the template has {len(hero_slots)} hero slots")


def units_on_field(captures, stage, team, artifact=None, seeds=1, ults="backstage", buff_date="auto", uid=None,
                   account="newest", slots=None, account_from="auto", history=None):
    """[(tid, slot, x, y, is_pet, name)] for the player's units at battle start, the battle's (result, damage), the
    stage's (line, shown name), the artifact played as (id, level, config name), [(seed, result, damage)] for
    `seeds` seeds (the capture's first, then rng.battle_seeds) and the picture's extras (`extras`, with "buff": the
    daily buff played, as a line); `artifact` an owned id or None for the template's; `ults` as tools.lineup
    `--ults`; `buff_date` as its `--buff-date`; `uid` and `account` as its `--uid` and `--account` (OPT-17: the
    newest login of the uid, and the player-wide parts from it); `slots` one square per unit of `team` (heroes, then
    hero subordinates), optionally followed by the pet and its subordinate (OPT-18,
    OPT-27: the squares the search chose; default the template's hero slots); pets are drawn where the battle snapshot
    puts them; `account_from` as tools.lineup `--account-from` (OPT-36: the folders beside the captures whose login replies
    count; a list from a caller that resolved it once); `history` the log of tools.lineup `_init` (OPT-21:
    `Run.log`; the battles played here are logged with the site `draw`, default none), or a function
    (meta builder, stages) that starts the run once the stage's line and the account are known and returns its log
    or None (OPT-24, the command line's own run; the builder is not called until the function wants the metadata).
    Raises ValueError (no login, no template of the uid, artifact not owned, a team `check_team` rejects)."""
    from gamelab.paths import work_dir
    from gamelab.sim import host
    from gamelab.sim.rng import battle_seeds
    pool, key = host.pool(), codec.request_key()
    acc = accounts.read_account(captures, pool, key, uid=uid, account_from=account_from)
    if acc["data"] is None:
        raise ValueError(f"no stage.startBattleRound of {acc['note']} in the captures")
    user, up, data = acc["user"], acc["up"], acc["data"]
    data, parts = lineup.play_account(acc, account)
    tpl = host.lua_shape(up.fields[0].self)
    owned = {f.tid: f.level for f in user.fairies}
    if artifact is None:
        art = next(((f.tid, f.level) for f in data.self.players[0].fairies), None)
    elif artifact in owned:
        art = (artifact, owned[artifact])
    else:
        raise ValueError(f"artifact {artifact} is not owned: {sorted(owned)}")
    cfg = host.new_runtime()  # config lookups on their own runtime, as before: the battle's stays untouched
    host.load(cfg)
    group, rule, line, shown = lineup.stage_rows([stage], cfg)[stage]
    tmpl = lineup.template_team(tpl, lineup.use_camp_pet(cfg, rule))
    check_team(team, {h.tid for h in user.heroes}, tmpl["hero_slots"])
    lineup.add_config_subs(tmpl, cfg, team)
    tpl_daily = phase_buff.template_buff(data.self.players[0].buffs)
    mode, buff, buff_text, _ = phase_buff.resolve(cfg, buff_date, stage, tpl_daily)
    if mode in ("computed", "none"):
        data = type(data).FromString(data.SerializeToString())  # the template as captured stays as it is
        phase_buff.apply_buff(data.self.players[0].buffs, buff)
    art_name = lineup.artifact_rows(cfg, [art[0]]).get(art[0], (0, ""))[1] if art else ""
    if callable(history):  # OPT-24: the run's metadata as tools.stage_pngs gives it (lineup._history_meta), no options
        history = history(lambda: lineup._history_meta(
            lineup.account_info(acc, parts, data), lineup.template_hash(acc["data"]),
            lineup.captures_digest(user, (up, acc["data"]), acc["deployed"]), ults,
            phase_buff.played(mode, buff, tpl_daily), None, [data.seed, *battle_seeds(seeds - 1)]), {stage: line})
    lineup._init(str(work_dir()), data.SerializeToString(), tmpl, {h.tid: h.SerializeToString() for h in user.heroes},
                 ults, history)
    lua = lineup._W["lua"]
    try:
        lua.execute(SNAPSHOT)
        with lineup._site("draw"):
            *_, res, dmg = lineup._play((stage, group, rule, tuple(team), data.seed, art if artifact is not None else None,
                                         tuple(slots) if slots else None))
        g = lua.globals()
        snap, foes = g.SNAP, g.FOES
        units = [(s.tid, s.slot, s.x, s.y, bool(s.pet), s.name) for s in (snap[i] for i in range(1, len(snap) + 1))]
        enemies = [{"tid": f.tid, "x": f.x, "y": f.y, "level": f.level} for f in (foes[i] for i in range(1, len(foes) + 1))]
        heroes = {h.tid: {"level": h.level, "ep_level": h.epLevel, "quality": h.quality, "record": hero_record(h)}
                  for h in user.heroes}
        tids = sorted({u[0] for u in units} | {e["tid"] for e in enemies})
        extras = {"enemies": enemies, "heroes": heroes, "art": art_rows(cfg, tids), "knight_max": knight_max_level(cfg),
                  "frames": quality_frames(cfg), "artifact_icon": fairy_icon(cfg, art[0]) if art else None, "buff": buff_text,
                  "tables": read_tables(cfg), "login_ms": acc["user_ms"],
                  "squares": {str(k): list(v) for k, v in lineup.group_cells(cfg, group).items()}}
        del cfg
        with lineup._site("draw"):
            runs = [(data.seed, res, dmg)] + [
                (seed, *lineup._play((stage, group, rule, tuple(team), seed, art if artifact is not None else None,
                                      tuple(slots) if slots else None))[3:])
                for seed in battle_seeds(seeds - 1)]
        return units, (res, dmg), (line, shown), (*art, art_name) if art else None, runs, extras
    finally:
        lineup._close_log()


def hero_record(h):
    """The nine fields of `gamelab.web.levels.FIELDS` of a login's hero message, as plain values: what the engine played
    and what the card shows (`tools.card_rules.build_card` takes `{tid: record}`)."""
    from gamelab.web.levels import FIELDS, FLAGS, LISTS
    return {n: (list(getattr(h, n)) if n in LISTS else bool(getattr(h, n)) if n in FLAGS else int(getattr(h, n)))
            for n in FIELDS}


def read_tables(lua):
    """The tables of `tools.card_tables` on a config runtime, with the English language table when the work folder has
    one (`tools.stage_pngs.english_text`), else the config text as it is."""
    from tools import card_tables, stage_pngs
    return card_tables.read(lua, stage_pngs.english_text())


def art_rows(lua, tids):
    """{tid: {"icon", "faction", "job"}}: the config paths `ed.HeroIcon` draws (tools.formation_card docstring):
    `Unit.IconSquare`, `UnitTag.Icon` by `Unit.HeroTagID`, `Job.Icon` by `Unit.UnitJob`."""
    get = lua.eval("""function(tid)
      for _, t in ipairs({'Unit', 'UnitTag', 'Job'}) do pcall(function() ed.ConfigMgr:LoadConfigFile(t) end) end
      local look = ed.lookupDataTable
      local tag, job = look('Unit', 'HeroTagID', tid), look('Unit', 'UnitJob', tid)
      return look('Unit', 'IconSquare', tid) or '', tag and look('UnitTag', 'Icon', tag) or '',
             job and look('Job', 'Icon', job) or ''
    end""")
    rows = {}
    for t in tids:
        icon, faction, job = get(t)
        rows[t] = {"icon": icon or None, "faction": faction or None, "job": job or None}
    return rows


def knight_max_level(lua):
    """Param `Knight_MaxLevel` (the level a season adds `epLevel` to on the formation screen); 0 if absent."""
    v = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('Param') end)
      local id = enum and enum.ParamName and enum.ParamName.Knight_MaxLevel
      return id and ed.lookupDataTable('Param', 'Value', id) or 0
    end""")()
    return int(v or 0)


def quality_frames(lua):
    """{quality: (background, bottom strip)} config paths from the client's own `ed.HeroIconConfig.QualityBg` /
    `QualityIcon` (module `Src.UI.Common.Icon.HeroIconConfig`, required in the hosted runtime); {} if it does not
    load."""
    t = lua.eval("""function()
      pcall(require, 'Src.UI.Common.Icon.HeroIconConfig')
      local c, out = ed.HeroIconConfig, {}
      if not c then return out end
      for q, bg in pairs(c.QualityBg or {}) do out[q] = {bg, (c.QualityIcon or {})[q] or ''} end
      return out
    end""")()
    return {int(q): (v[1] or None, v[2] or None) for q, v in t.items()}


def fairy_icon(lua, fid):
    return lua.eval("""function(id)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Fairy') end)
      return ed.lookupDataTable('Fairy', 'Icon', id)
    end""")(fid) or None


def layout(stage, line, shown, team, res, dmg, units, artifact=None, extras=None):
    """The JSON-ready layout of one team on one stage; units as units_on_field gives them, artifact as
    (id, level, name) or None; `extras` (units_on_field's) adds the art paths, levels, quality and the enemies."""
    art = dict(zip(("id", "level", "name"), artifact)) if artifact else None
    out = {"stage": stage, "line": line, "shown": shown, "team": list(team), "artifact": art, "result": res,
           "damage": dmg,
           "units": [{"tid": tid, "slot": slot, "x": x, "y": y, "pet": pet, "name": name}
                     for tid, slot, x, y, pet, name in units]}
    if not extras:
        return out
    from tools.formation_card import display_level
    rows, heroes, frames = extras.get("art", {}), extras.get("heroes", {}), extras.get("frames", {})
    for u in out["units"]:
        u.update(rows.get(u["tid"], {}))
        h = heroes.get(u["tid"])
        if h:
            # shortcut: the player's heroes from Dn_User carry no displayEpLevel / displayLevel / fakeLevel (the
            # client sets those in previews), so only level and epLevel reach display_level
            u["level"] = display_level(h["level"], h["ep_level"], extras.get("knight_max", 0))
            u["quality"] = h["quality"]
            u["frame"], u["strip"] = frames.get(h["quality"], (None, None))
    out["enemies"] = [{**e, **rows.get(e["tid"], {})} for e in extras.get("enemies", [])]
    if art:
        art["icon"] = extras.get("artifact_icon")
    return out


def artifact_label(artifact, names):
    """'Artifact <id> lv <level>: <name>' for the card ('' when none); `names` ({"<id>": "<English>"}) first."""
    if not artifact:
        return ""
    aid, level, name = artifact
    name = names.get(str(aid)) or name
    return f"Artifact {aid} lv {level}" + (f": {name}" if name else "")


def default_art():
    """WORK/art when it exists, else `afk-work/art` beside the main checkout (the art is decoded once, while
    GAMELAB_WORK_DIR may point at another work folder such as a hot-update one)."""
    from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
    art = work_dir("art")
    return art if art.is_dir() else main_checkout().parent / WORK_DIR_NAME / "art"


def unit_kind(tid, team, tables):
    """`hero` for a tid of the team, `sub` for a `Unit.SubordinateID` of a team hero (the second unit of a pair), else
    `pet` (a camp pet and its subordinate)."""
    if tid in team:
        return "hero"
    if any(tid in tables["unit"][str(h)]["sub"] for h in team if str(h) in tables["unit"]):
        return "sub"
    return "pet"


def build_card(team, units, enemies, tables, records, artifact, runs, line, shown, login_ms, squares=None):
    """(card, cells off their square centre) from the engine's snapshot: units as units_on_field gives them, `enemies`
    its dicts with world x, y, `records` {hero tid: the nine fields}, `runs` [(seed, result, damage)], `squares` {slot: cell} the
    player's squares of the stage's map (`lineup.group_cells`, the source of the site cache's `squares` row: one board for a new
    picture and a redraw; default: the cells the units stand on). Cells are `cell_of(x, y)`; the footer is the login's date."""
    import datetime
    from tools import card_rules
    off = [0]

    def cell(x, y):
        c, dist = card_rules.cell_of(x, y)
        off[0] += dist > CELL_TOLERANCE
        return c

    rows = [(unit_kind(tid, team, tables), tid, slot, cell(x, y)) for tid, slot, x, y, _pet, _name in units]
    rank = {"hero": 0, "sub": 1, "pet": 2}  # the cards follow the team's order, then the second units, then the pets
    rows.sort(key=lambda r: (rank[r[0]], team.index(r[1]) if r[0] == "hero" else 0))  # stable: snapshot order otherwise
    foes = [{"tid": e["tid"], "cell": cell(e["x"], e["y"])} for e in enemies]
    card = card_rules.build_card(
        rows, records, tables, foes, f"Stage {shown}",
        {"line": line, "wins": sum(r == 1 for _, r, _ in runs), "seeds": len(runs), "damage": sum(d or 0 for _, _, d in runs)},
        (artifact[0], artifact[1]) if artifact else None, {"squares": "engine", "records": "played"},
        "" if not login_ms else (lambda d: f"Levels as of {d.day} {d:%b} {d.year}")(
            datetime.datetime.fromtimestamp(login_ms / 1000, datetime.timezone.utc)))
    card["squares"] = [tuple(c) for c in squares.values()] if squares else [tuple(u["cell"]) for u in card["units"]]
    return card, off[0]


def render(captures, stage, team, out, artifact=None, seeds=1, ults="backstage", buff_date="auto", art=None, uid=None,
           account="newest", slots=None, account_from="auto", history=None):
    """Play `team` on `stage` and draw its card (design A, `tools.share_card.draw`) to `out`; returns (layout dict, runs,
    artifact tuple, count of art files not found, art folder, buff line, artifact names). Raises ValueError (artifact not
    owned, a hero the login lacks) or RuntimeError (host error: the battle was not played)."""
    from gamelab.paths import ensure_outside_repo, work_dir
    from tools import card_tables, share_card
    units, (res, dmg), (line, shown), art_row, runs, extras = units_on_field(
        captures, stage, team, artifact, seeds, ults, buff_date, uid, account, slots, account_from, history)
    names, art_names = (json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
                        for f in (work_dir() / "hero_names.json", work_dir() / "artifact_names.json"))
    ensure_outside_repo(out)
    if res is None:  # _play swapped in a fresh runtime: SNAP and the score are not this battle's
        raise RuntimeError("host error: the battle was not played (engine parity gap); no card written")
    data = layout(stage, line, shown, team, res, dmg, units, art_row, extras)
    if data["artifact"]:  # "name" the English one when known, "config_name" the pack's
        data["artifact"]["config_name"] = art_row[2]
        data["artifact"]["name"] = art_names.get(str(art_row[0])) or art_row[2]
    for u in data["units"]:
        u["name"] = names.get(str(u["tid"])) or u["name"]
    for e in data.get("enemies", []):
        e["name"] = names.get(str(e["tid"])) or e.get("name") or str(e["tid"])
    art_root = Path(art) if art else default_art()
    tables = extras["tables"]
    tables["names"]["unit"].update({k: v for k, v in names.items() if str(k) in tables["unit"]})
    tables["names"]["artifact"].update(art_names)
    frames = card_tables.frames(art_root)
    card_tables.attach_frames(tables, frames)
    if frames is None:  # no frames file: no front frames are drawn, but a peak quality needs a key to be looked up
        tables["frame_sprites"] = {k: "" for k in [*map(str, range(12, 18)), "wing"]}
    records = {t: h["record"] for t, h in extras["heroes"].items()}
    card, off = build_card(list(team), units, extras.get("enemies", []), tables, records, art_row[:2] if art_row else None,
                           runs, line, shown, extras.get("login_ms"), extras.get("squares"))
    if off:
        print(f"{off} units stand more than {CELL_TOLERANCE} from the centre of their square (cell_of)")
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    manifest = share_card.draw(card, out, art_root, frames, tables)
    data["ults"] = ults
    data["seeds"] = [{"seed": s, "result": r, "damage": d} for s, r, d in runs]
    data["buff"] = extras["buff"]
    return data, runs, art_row, manifest["missing"], art_root, extras["buff"], art_names


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("captures", nargs="+")
    ap.add_argument("--stage", type=int, required=True)
    ap.add_argument("--team", required=True, help="hero tids in tools.lineup's order, comma-separated")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--json", type=Path, help="also write the layout as JSON here")
    ap.add_argument("--artifact", type=int, help="owned artifact (Fairy) id to play (default: the template's)")
    ap.add_argument("--ults", choices=("backstage", "auto"), default="backstage",
                    help="backstage: the auto-battle button (server-run); auto: the Battle button with auto ults"
                         " (tools.lineup docstring)")
    ap.add_argument("--seeds", type=int, default=1,
                    help="also play N-1 more seeds and print the wins of N (SIM-6: one seed is one sample)")
    ap.add_argument("--buff-date", default="auto", help="date of the phase's daily buff: auto (now; none on regular lines), now, template (the capture's"
                    " own) or YYYY-MM-DD (tools.phase_buff)")
    ap.add_argument("--art", type=Path, help="art folder (tools.hero_art; default: WORK/art, else afk-work/art "
                                             "beside the main checkout)")
    ap.add_argument("--account", choices=("newest", "login", "template"), default="newest",
                    help="player-wide battle parts: newest (default: the login if later than the template, else the template), login or template (tools.lineup)")
    ap.add_argument("--uid", type=int, help="the account to play (default: the one account in the captures; tools.lineup)")
    accounts.add_argument(ap)
    ap.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="login replies from the fetch sessions beside the captures (tools.lineup --account-from)")
    ap.add_argument("--history", choices=("on", "off"), default="on",
                    help="log the battles played to the history store (tools.history, OPT-24); off: log nothing")
    args = ap.parse_args(argv)
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    from gamelab import accounts as registry
    from gamelab.paths import ensure_outside_repo, work_dir
    from gamelab.sim import host
    try:
        lineup.check_account_from(args.account_from)
    except ValueError as e:
        ap.error(str(e))
    if args.seeds < 1:
        ap.error("--seeds must be 1 or more")
    try:
        team = [int(t) for t in args.team.split(",")]
    except ValueError:
        ap.error(f"--team: comma-separated hero tids, not {args.team!r}")
    if args.json:
        ensure_outside_repo(args.json)
    try:  # a name is resolved to its uid here; the default output goes under the account's share folder
        table = registry.load()
        if args.acct is not None:
            args.uid = registry.pick(table, [], acct=args.acct)
    except registry.AccountError as e:
        ap.error(str(e))
    if args.out:
        out = args.out
    else:  # the default output follows the account actually read (auto-picked included): its share folder
        if not host.available():
            sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
        try:
            acc = accounts.read_account(args.captures, host.pool(), codec.request_key(), uid=args.uid,
                                        account_from=args.account_from or "auto")
            if acc["name"] is None and table:  # a registry exists: the share folder needs the account's name
                raise registry.AccountError(f"{acc['note']} is not registered: python -m tools.accounts add NAME")
        except registry.AccountError as e:
            print(e, file=sys.stderr)
            sys.exit(2)
        except ValueError as e:
            sys.exit(str(e))
        args.uid = acc["uid"]
        out = accounts.area(acc["name"], "share") / f"{args.stage}-{'-'.join(map(str, team))}.png"
    run = []

    def start(meta, stages):  # called by units_on_field once the stage's line and the account are known
        run.append(lineup.history_run(args, "share_image", sys.argv[1:] if argv is None else list(argv), meta, stages))
        return run[0].log if run[0] else None  # `meta` is a builder: history_run calls it and warns if it fails
    try:
        data, runs, art, units_missing, art_root, buff_text, art_names = render(
            args.captures, args.stage, team, out, args.artifact, args.seeds, args.ults, args.buff_date, args.art,
            args.uid, args.account, history=None if args.history == "off" else start,
            account_from=args.account_from or "auto")
    except registry.AccountError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))
    finally:  # a battle the host could not play is logged too (OPT-21: wins and losses)
        lineup.history_finish(run[0] if run else None)
    print(f"daily buff played: {buff_text}")
    if units_missing:
        print(f"{units_missing} art files not found in {art_root} (tools.hero_art): drawn with fallbacks")
    print(artifact_label(art, art_names) or "no artifact")
    if len(runs) > 1:
        print(f"{sum(r == 1 for _, r, _ in runs)} of {len(runs)} seeds won ({sum(r is None for _, r, _ in runs)}"
              f" host errors): " + ", ".join(f"{s} {'win' if r == 1 else 'loss' if r == 2 else r} {d / 1e9:,.0f}B"
                                             for s, r, d in runs))
    for u in data["units"]:
        print(f"slot {u['slot']}: {'pet' if u['pet'] else u['tid']} at ({u['x']:.1f}, {u['y']:.1f})")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        with open(args.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print(args.json)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
