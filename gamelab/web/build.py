"""Fill `site.db`: every stage, its enemy lineup from the engine, and the English names (WEB-1 step 5).

Why: see gamelab/web/store.py. The pure parts (`stage_record`, `name_rows`) take plain rows, so tests need no engine;
the hosted runtime is read only by `read_sources` and the probe.

Sources (READ IN CODE, decoded hot-update pack): `Stage` rows give season, StageLineType, BattleGroupID,
BattleAttrRuleID and ChapterID; the number on the line, the kind and the side come from `tools.stage_lines`
(`load_catalog`, once per SeasonType present). Those kind and side labels are ours, not the game's (the client has no
English stage-line title: not found in the game files), the side tag says MEASURED or ASSUMED. `chapter` is the raw
`Stage.ChapterID`: MEASURED that none of its distinct values is a key of `ChapterBranch` or `Chapter`,
so the route Stage.ChapterID -> ChapterBranch -> LineKey -> Chapter does not resolve on this pack and no chapter
name is stored. Names: an entry of `hero_names.json` or `artifact_names.json` first, then `gamelab.names.Text.tr`.
A stage whose probe fails twice (the second time on a fresh runtime) is counted by error text and left unbuilt: the
next run builds it again.
"""
import json
import os
import re
from pathlib import Path
from collections import Counter

PROBE_VERSION = 1
PROGRESS = 500
BATCH = 100


def read_sources(lua):
    """(stages, units, fairies) as plain dicts from the hosted runtime's config. stages: id, season, line, grp, rule,
    chapter; units: id, name (codename), cn; fairies: id, cn."""
    t = lua.eval("""function()
      for _, n in ipairs{'Stage', 'Unit', 'Fairy'} do pcall(function() ed.ConfigMgr:LoadConfigFile(n) end) end
      local s, u, f = {}, {}, {}
      for id, r in pairs(config.StageTable) do
        if type(r) == 'table' then
          s[#s + 1] = {id, r.SeasonType, r.StageLineType, r.BattleGroupID, r.BattleAttrRuleID, r.ChapterID}
        end
      end
      for id, r in pairs(config.UnitTable) do
        if type(r) == 'table' then u[#u + 1] = {id, r.Name or '', r.DisplayName or ''} end
      end
      for id, r in pairs(config.FairyTable) do
        if type(r) == 'table' then f[#f + 1] = {id, r.DisplayName or ''} end
      end
      return s, u, f
    end""")()

    def rows(tbl):
        return [tbl[i] for i in range(1, len(tbl) + 1)]
    stages = sorted(({"id": int(r[1]), "season": int(r[2]), "line": int(r[3]), "grp": int(r[4]), "rule": int(r[5]),
                      "chapter": None if r[6] is None else int(r[6])} for r in rows(t[0])), key=lambda x: x["id"])
    units = sorted(({"id": int(r[1]), "name": str(r[2]), "cn": str(r[3])} for r in rows(t[1])), key=lambda x: x["id"])
    fairies = sorted(({"id": int(r[1]), "cn": str(r[2])} for r in rows(t[2])), key=lambda x: x["id"])
    return stages, units, fairies


def stage_record(row, catalogs):
    """The `stages` row of one stage dict: (stage, season, line, number, kind, side, side_tag, grp, rule, chapter).
    `catalogs`: {season: tools.stage_lines catalog}. A stage on no catalog line has no number, kind or side."""
    line = None
    for r in (catalogs.get(row["season"]) or {}).get("lines", []):
        if r["line"] == row["line"]:
            line = r
    number = kind = side = tag = None
    if line is not None:
        kind, side, tag = line["kind"], line["side"], line["side_tag"]
        if line["first"] is not None and line["first"] <= row["id"] <= line["last"]:
            number = row["id"] - line["first"] + 1
    return (row["id"], row["season"], row["line"], number, kind, side, tag, row["grp"], row["rule"], row["chapter"])


def name_rows(kind, rows, text, files):
    """[(kind, id, name, status, codename)]. A non-empty entry of `files` ({id text: English name}) wins and has status
    `en`; else `text.tr(cn)` gives name and status (`text` None: every Han string is `miss`)."""
    from gamelab.names import CJK
    out = []
    for r in rows:
        mine = files.get(str(r["id"]))
        if mine:
            name, status = mine, "en"
        elif text is not None:
            name, status = text.tr(r["cn"])
        else:
            name, status = r["cn"], ("miss" if CJK.search(r["cn"] or "") else "plain" if r["cn"] else "empty")
        out.append((kind, r["id"], name, status, r.get("name", "")))
    return out


def read_art(lua, unit_ids, fairy_ids):
    """(units, fairies, frames, level_base) for `art.art_meta`: the config paths of the share card, read with its own
    helpers (`tools.share_image.art_rows`, `fairy_icon`, `quality_frames`, `knight_max_level`), so the fields are the
    card's. Imported here: they need the hosted runtime and the card's modules, which the server never loads."""
    from tools import share_image
    units = share_image.art_rows(lua, list(unit_ids))
    fairies = {fid: share_image.fairy_icon(lua, fid) for fid in fairy_ids}
    return units, fairies, share_image.quality_frames(lua), share_image.knight_max_level(lua)


def read_zone_groups(lua):
    """[{"id", "season", "cn"}] for every `ZoneGroup` row, by id: `SeasonType` (None when the row has none) and the
    `ZoneGroupName` source string. `[]` when the table does not load."""
    got = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('ZoneGroup') end)
      local root = ed.getDataTable('ZoneGroup')
      local out = {}
      if type(root) == 'table' then
        for id, r in pairs(root) do
          if type(id) == 'number' and type(r) == 'table' then
            out[#out + 1] = {id, r.SeasonType, type(r.ZoneGroupName) == 'string' and r.ZoneGroupName or ''}
          end
        end
      end
      return out
    end""")()
    rows = [got[i] for i in range(1, len(got) + 1)]
    return sorted(({"id": int(r[1]), "season": None if r[2] is None else int(r[2]), "cn": str(r[3])} for r in rows),
                  key=lambda x: x["id"])


ZONE_SHOWN = ("en", "split", "plain")


def store_zone_groups(db, zones, text):
    """Store the `zone_groups` meta key from `read_zone_groups` rows and say what was done. No rows means the table did
    not load: print that and store nothing, so a good key already in the cache is kept. Returns True when stored."""
    from gamelab.web import store
    if not zones:
        print("zone groups: 0 rows: the ZoneGroup table did not load; the stored key is left as it was")
        return False
    meta = zone_group_meta(zones, text)
    store.set_meta(db, zone_groups=meta)
    print(f"zone groups: {len(zones)} rows, named {sum(1 for z in json.loads(meta).values() if z['name'])}")
    return True


def zone_group_meta(rows, text):
    """The JSON of the `zone_groups` meta key: {"<id>": {"name", "status", "season"}}. `text` is `names.Text` (None:
    no language table, every Han name is `miss`). The name is kept only for status en, split or plain, else "", so no
    Chinese text is stored."""
    from gamelab.names import CJK
    out = {}
    for r in rows:
        if text is not None:
            name, status = text.tr(r["cn"])
        else:
            name, status = r["cn"], ("miss" if CJK.search(r["cn"] or "") else "plain" if r["cn"] else "empty")
        out[str(r["id"])] = {"name": name if status in ZONE_SHOWN and not CJK.search(name or "") else "",
                             "status": status, "season": r["season"]}
    return json.dumps(out, sort_keys=True)


def read_seasons(lua):
    """`(rows, main_id)` from the `Season` table (WEB-13): rows `{"id", "name_cn", "title_cn", "open", "close",
    "client_close"}` by id, from `Name`, `SeasonTitle`, `OpenTs`, `CloseTs`, `ClientCloseTs` (a field of another type
    is "" or 0), and `enum.SeasonType.Mn` when it is a number, else None. `([], None)` when the table does not load."""
    got = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('Season') end)
      local root = ed.getDataTable('Season')
      local out = {}
      if type(root) == 'table' then
        local function s(v) return type(v) == 'string' and v or '' end
        local function n(v) return type(v) == 'number' and v or 0 end
        for id, r in pairs(root) do
          if type(id) == 'number' and type(r) == 'table' then
            out[#out + 1] = {id, s(r.Name), s(r.SeasonTitle), n(r.OpenTs), n(r.CloseTs), n(r.ClientCloseTs)}
          end
        end
      end
      local ok, mn = pcall(function() return enum.SeasonType.Mn end)
      return out, (ok and type(mn) == 'number') and mn or nil
    end""")()
    got, main = got
    rows = [got[i] for i in range(1, len(got) + 1)]
    return (sorted(({"id": int(r[1]), "name_cn": str(r[2]), "title_cn": str(r[3]), "open": r[4], "close": r[5],
                     "client_close": r[6]} for r in rows), key=lambda x: x["id"]),
            None if main is None else int(main))


def _season_time(v):
    """A time as an integer of at least 0: a negative number, a fraction, a boolean or a non-number is 0."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v != int(v):
        return 0
    return int(v)


def season_meta(rows, main_id, text):
    """The JSON of the `seasons` meta key: {"<id>": {"name", "name_status", "title", "title_status", "open", "close",
    "client_close", "main"}}. Name and title are kept only for status en, split or plain and with no Han character,
    else "" (`text` None: every Han string is `miss`). `main` is `id == main_id`, null when `main_id` is None."""
    from gamelab.names import CJK

    def shown(cn):
        if text is not None:
            t, status = text.tr(cn)
        else:
            t, status = cn, ("miss" if CJK.search(cn or "") else "plain" if cn else "empty")
        return (t if status in ZONE_SHOWN and not CJK.search(t or "") else ""), status
    out = {}
    for r in rows:
        name, name_status = shown(r["name_cn"])
        title, title_status = shown(r["title_cn"])
        out[str(r["id"])] = {"name": name, "name_status": name_status, "title": title, "title_status": title_status,
                             "open": _season_time(r.get("open")), "close": _season_time(r["close"]),
                             "client_close": _season_time(r.get("client_close")),
                             "main": None if main_id is None else r["id"] == main_id}
    return json.dumps(out, sort_keys=True)


def store_seasons(db, rows, main_id, text):
    """Store the `seasons` meta key and say what was done. No rows means the table did not load: print that and store
    nothing, so a good key already in the cache is kept. Returns True when stored."""
    from gamelab.web import store
    if not rows:
        print("seasons: 0 rows: the Season table did not load; the stored key is left as it was")
        return False
    meta = season_meta(rows, main_id, text)
    store.set_meta(db, seasons=meta)
    got = json.loads(meta).values()
    print(f"seasons: {len(rows)} rows, named {sum(1 for s in got if s['name'] or s['title'])}, "
          f"with start and end {sum(1 for s in got if s['open'] > 0 and s['close'] > s['open'])}")
    return True


MODE_NAMES_VERSION = 1
MODE_NAMES_LUA = """function()
  local L, pg = ed.lookupBattleConfig, pcall
  local N = ed.getDataTable('BattleGroupName')
  local function cn(g)
    local r = type(N) == 'table' and N[g] or nil
    return (type(r) == 'table' and type(r.StrParam1) == 'string') and r.StrParam1 or ''
  end
  local function fields(g)   -- the first monster of each field of a battle group (0: none)
    local out = {}
    local ok, fs = pg(L, 'BattleGroup', 'FieldIDs', g)
    if ok and type(fs) == 'table' then
      for k = 1, #fs do
        local u = 0
        local ok2, ws = pg(L, 'BattleField', 'MonsterWaveIDs', fs[k])
        if ok2 and type(ws) == 'table' then
          for i = 1, #ws do
            local ok3, ids = pg(L, 'BattleMonsterWave', 'MonsterIDList', ws[i])
            if ok3 and type(ids) == 'table' then
              for j = 1, #ids do if ids[j] ~= 0 then u = ids[j]; break end end
            end
            if u ~= 0 then break end
          end
        end
        out[#out + 1] = u
      end
    end
    return out
  end
  local realm, hunt, towers = {}, {}, {}
  local D = ed.getDataTable('DreamBoss')
  if type(D) == 'table' then
    for g, rows in pairs(D) do
      local top = 0
      for lvl in pairs(rows) do if lvl > top then top = lvl end end
      for lvl, r in pairs(rows) do
        realm[#realm + 1] = {r.BossID, lvl, top, cn(r.BossID), fields(r.BossID)[1] or 0}
      end
    end
  end
  local B = ed.getDataTable('BossRaceSchedule')
  if type(B) == 'table' then
    for span, weeks in pairs(B) do
      for week, r in pairs(weeks) do
        hunt[#hunt + 1] = {r.BattleGroupID, cn(r.BattleGroupID), fields(r.BattleGroupID)}
      end
    end
  end
  local T, TF = ed.getDataTable('Tower'), ed.getDataTable('TowerFloor')
  if type(TF) == 'table' then
    for season, types in pairs(TF) do
      for ty, fl in pairs(types) do
        local lo, hi, f0 = nil, 0, 0
        for _, r in pairs(fl) do
          if lo == nil or r.BattleGroupID < lo then lo, f0 = r.BattleGroupID, r.FloorLevel end
          if r.BattleGroupID > hi then hi = r.BattleGroupID end
        end
        local row = type(T) == 'table' and T[season] and T[season][ty] or {}
        towers[#towers + 1] = {'legend-trial', lo or 0, hi, f0, row.Name or '', row.DisplayRule or '', season, ty}
      end
    end
  end
  local I, IF = ed.getDataTable('IdolTower'), ed.getDataTable('IdolTowerFloor')
  if type(IF) == 'table' then
    for tw, fl in pairs(IF) do
      local lo, hi, f0 = nil, 0, 0
      for _, r in pairs(fl) do
        if lo == nil or r.BattleGroupID < lo then lo, f0 = r.BattleGroupID, r.FloorLevel end
        if r.BattleGroupID > hi then hi = r.BattleGroupID end
      end
      local row = type(I) == 'table' and I[tw] or {}
      towers[#towers + 1] = {'dura', lo or 0, hi, f0, row.Name or '', '', tw, tw}
    end
  end
  local dura_mode = ''
  if type(IF) == 'table' and IF[1] and IF[1][1] then dura_mode = cn(IF[1][1].BattleGroupID) end
  local gauntlet = {}
  local EC = ed.getDataTable('EliteChallenge')
  if type(EC) == 'table' then
    for span in pairs(EC) do
      for level = 1, 99 do
        local r = ed.lookupDataTable('EliteChallenge', nil, span, level)
        if not r then break end
        gauntlet[#gauntlet + 1] = {r.BattleGroupID, level}
      end
    end
  end
  return {realm, hunt, towers, dura_mode, cn(hunt[1] and hunt[1][1] or 0), gauntlet}
end"""


def _rows(t):
    return [t[i] for i in range(1, len(t) + 1)] if t is not None else []


def read_mode_names(lua):
    """The raw rows for the `mode_names` meta key (WEB-12): Dream Realm bosses (`DreamBoss`: boss id, level, top level of its
    group, the Han name of `BattleGroupName`, the first monster of its field), Dream Hunt weeks (`BossRaceSchedule`: group id,
    name, the monster of each of its five fields), the tower ranges (`TowerFloor` with `Tower`, `IdolTowerFloor` with
    `IdolTower`: first and last group id, the floor level of the first, name, `DisplayRule`) and the Han names of the Dura's
    Trials and Dream Hunt modes (`BattleGroupName`), and the level of each Heroic Gauntlet group (`EliteChallenge`). READ IN CODE (config): a tower floor's group id is its range's first id plus
    the floor offset. None when the tables do not load."""
    try:
        got = lua.eval(MODE_NAMES_LUA)()
    except Exception as ex:  # a runtime without these tables: no key, the pages say the names are not known yet
        print(f"mode names: the tables did not load ({type(ex).__name__}: {ex})")
        return None
    realm, hunt, towers = _rows(got[1]), _rows(got[2]), _rows(got[3])
    return {"realm": [{"boss": int(r[0]), "level": int(r[1]), "top": int(r[2]), "cn": str(r[3]), "unit": int(r[4])}
                      for r in map(_rows, realm)],
            "hunt": [{"group": int(r[0]), "cn": str(r[1]), "units": [int(u) for u in _rows(r[2])]} for r in map(_rows, hunt)],
            "towers": [{"kind": str(r[0]), "lo": int(r[1]), "hi": int(r[2]), "floor0": int(r[3]), "cn": str(r[4]),
                        "rule": str(r[5]), "tid": int(r[7]), "season": int(r[6]) if str(r[0]) == "legend-trial" else None} for r in map(_rows, towers) if int(r[1])],
            "dura_cn": str(got[4]), "hunt_cn": str(got[5]),
            "gauntlet": [[int(r[0]), int(r[1])] for r in map(_rows, _rows(got[6]))]}


def mode_names_meta(raw, text):
    """The JSON of the `mode_names` meta key: English names only (status en, split or plain, no Han text), by what the pages
    look up: `realm` {boss id: {name, level, endless, unit}}, `hunt` {group id: [monster ids]}, `towers` [{kind, lo, hi,
    floor0, name, open}], `gauntlet` {group id: level}, `modes` {mode key: name}. `text` is `names.Text` (None: no language table, every Han name is empty)."""
    from gamelab.names import CJK

    def en(cn):
        if not cn:
            return ""
        if text is None:
            return "" if CJK.search(cn) else cn
        name, status = text.tr(cn)
        return (name or "").strip() if status in ZONE_SHOWN and not CJK.search(name or "") else ""

    days = {}
    realm = {str(r["boss"]): {"name": en(r["cn"]), "level": r["level"], "endless": r["level"] == r["top"] and r["top"] > 1,
                              "unit": r["unit"]} for r in raw["realm"]}
    towers = []
    for t in raw["towers"]:
        rule = en(t["rule"])
        towers.append({"kind": t["kind"], "lo": t["lo"], "hi": t["hi"], "floor0": t["floor0"], "name": en(t["cn"]), "tid": t.get("tid"), "season": t.get("season"),
                       "open": rule.replace("/", ", ") if re.fullmatch(r"[A-Za-z]{3,5}(/[A-Za-z]{3,5})*", rule) else ""})
    modes = {"dream-hunt": en(raw["hunt_cn"]), "dura": en(raw["dura_cn"])}
    return json.dumps({"version": MODE_NAMES_VERSION, "modes": {k: v for k, v in modes.items() if v},
                       "realm": realm, "hunt": {str(h["group"]): h["units"] for h in raw["hunt"]}, "towers": towers,
                       "gauntlet": {str(g): level for g, level in raw.get("gauntlet") or ()}},
                      sort_keys=True)


def store_mode_names(db, raw, text):
    """Store the `mode_names` meta key from `read_mode_names` rows and say what was done. None (the tables did not load)
    stores nothing and keeps a good key already in the cache. Returns True when stored."""
    from gamelab.web import store
    if not raw or not (raw["realm"] or raw["hunt"] or raw["towers"]):
        print("mode names: 0 rows: the key is left as it was")
        return False
    meta = mode_names_meta(raw, text)
    store.set_meta(db, mode_names=meta)
    doc = json.loads(meta)
    print(f"mode names: {sum(1 for v in doc['realm'].values() if v['name'])} of {len(doc['realm'])} Dream Realm bosses named, "
          f"{len(doc['hunt'])} Dream Hunt weeks, {sum(1 for t in doc['towers'] if t['name'])} of {len(doc['towers'])} towers named")
    return True


MEGA_BOSS_LUA = """function()
  local T, out = ed.getDataTable('MegaBoss'), {}
  if type(T) == 'table' then for _, r in pairs(T) do out[#out + 1] = r.BossGroupID end end
  return out
end"""


def read_stage_fields(lua, raw, squares):
    """{battle group: [its fields (1-based) whose player squares are `squares`, the one set of the stages]} for the modes whose
    result files may hold no cells (WEB-14), or None without `squares` or the `read_mode_names` rows `raw`. The groups are the
    ones the config tables name: `DreamBoss`, `BossRaceSchedule`, `TowerFloor`, `MagicTalentTowerBattle` and `MegaBoss`.
    Asked per field, because one mode can have both kinds: Dream Realm has bosses on a field of 10 squares. A field with
    other squares, or one the pack cannot build, is left out. Dura's Trials are left out whole: `tools.starts` gives the
    cells of its files."""
    if not raw or not squares:
        return None
    from tools import lineup, modes
    fields = [(r["boss"], 1) for r in raw["realm"]]
    fields += [(h["group"], f) for h in raw["hunt"] for f in range(1, len(h["units"]) + 1)]
    fields += [(g, 1) for t in raw["towers"] if t["kind"] == "legend-trial" for g in range(t["lo"], t["hi"] + 1)]
    for what, groups in (("Union Campaign", lambda: modes.read_union_config(lua)[2]),
                         ("Primal Lord", lambda: _rows(lua.eval(MEGA_BOSS_LUA)()))):
        try:
            fields += [(int(g), 1) for g in groups() if g]
        except Exception as ex:  # noqa: BLE001 - a runtime without the table: those results draw no board without cells
            print(f"stage fields: the {what} table did not load ({type(ex).__name__}: {ex})")
    want, out = {int(k): tuple(v) for k, v in squares.items()}, {}
    for group, field in sorted(set(fields)):
        try:
            same = lineup.group_cells(lua, group, field) == want
        except Exception:  # noqa: BLE001 - a Lua error: the pack does not hold this field
            same = False
        if same:
            out.setdefault(str(group), []).append(field)
    print(f"stage fields: {sum(map(len, out.values()))} of {len(set(fields))} mode fields have the squares of a stage")
    return out


STD_RULES_LUA = """function()
  local T, out = ed.getDataTable('StdLv'), {}
  if type(T) == 'table' then
    for id, r in pairs(T) do
      local th = r.StdQualityThreshold or {}
      out[#out + 1] = {id, r.StdQuality or 0, th[1] or 0, th[2] or 0, r.StdForceAttackingGemQuality or 0, r.IsBanGem and 1 or 0,
                       r.IsBanCampPet and 1 or 0}
    end
  end
  return out
end"""


def read_std_rules(lua):
    """What each standard-level row (config table `StdLv`) does to the account's own tiers and charms, as {row id: {quality,
    low, high, gem, ban, no_pet}} read from the fields `StdQuality`, `StdQualityThreshold` (low, high) and `StdForceAttackingGemQuality`.
    READ IN CODE: `ed.CalculateStdHeroQuality` (hu_game_module1.lua ~42722-42788) raises a hero whose quality is in
    [low, high] to `quality` and never lowers it (quality 0: no change). READ IN CODE: `ed.CalculateStdGemIDs` (hu_game_module1.lua ~47103-47150)
    drops the charms when `IsBanGem` is set and, when the gem quality is above 0, replaces them with the hero's own set of that
    quality (`GemHero` row, `BuildByQuality<q>`); at 0 they stay.
    `no_pet` (`IsBanCampPet`): the client takes the camp pet out of every team whatever the attribute rule says (READ IN CODE
    `ed.fixCampPetData`, hu_game_base.lua 49850-49886; `ed.CanUseCampPet`, hu_game_module1.lua 35762-35787). Empty when the table does not load."""
    try:
        rows = _rows(lua.eval(STD_RULES_LUA)())
    except Exception as ex:  # noqa: BLE001 - a runtime without the table: no rules, the pictures say so
        print(f"std rules: the table did not load ({type(ex).__name__}: {ex})")
        return {}
    return {str(int(r[0])): {"quality": int(r[1]), "low": int(r[2]), "high": int(r[3]), "gem": int(r[4]), "ban": int(r[5]),
                              "no_pet": int(r[6])}
            for r in map(_rows, rows)}


def card_tables_doc(lua, text, work, rules=()):
    """The card tables (`tools.card_tables.read`, names through `text`, the hero and artifact name files of `work`), the
    standard-level rules, and `pets_rule`: BattleAttrRule.UseCampPet (`tools.lineup.use_camp_pet`) of each rule of `rules`,
    which a result without its own squares needs (WEB-13), and `pets_num`: the units of one camp that bring its pet, 0
    without `UseCampPet` (`tools.card_rules.camp_pets`, WEB-14). A rule whose lookup raises is left out."""
    from tools import card_tables, lineup
    tables = card_tables.read(lua, text)
    for fname, key in (("hero_names.json", "unit"), ("artifact_names.json", "artifact")):
        f = Path(work) / fname
        if f.is_file():
            names = json.loads(f.read_text(encoding="utf-8"))
            tables["names"][key].update({k: v for k, v in names.items() if k in tables["names"][key] or key == "artifact"})
    tables["std_rules"] = read_std_rules(lua)
    tables["pets_rule"], tables["pets_num"] = {}, {}
    for rule in rules:
        try:
            tables["pets_rule"][str(rule)] = lineup.use_camp_pet(lua, rule)
            tables["pets_num"][str(rule)] = card_tables.pets_num(lua, rule)
        except Exception:  # noqa: BLE001 - no entry: the reader of the file reports the rule as unknown
            pass
    return tables


def _write_json(path, doc):
    from gamelab.paths import ensure_outside_repo
    ensure_outside_repo(path)
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, sort_keys=True)
    os.replace(tmp, path)


def store_card_tables(path, lua, text, work, rules=()):
    """Write `card_tables_doc` to `path` (`card_tables.json` beside `site.db`) for the pages' pictures
    (`gamelab.web.mode_cards`), which must not load lupa. Atomic (a temporary name, then a rename). A table that does not
    load keeps the old file. Returns True when written."""
    try:
        tables = card_tables_doc(lua, text, work, rules)
    except Exception as ex:  # noqa: BLE001 - CardError or a runtime without the tables: keep the old file
        print(f"card tables: not written ({type(ex).__name__}: {ex})")
        return False
    _write_json(path, tables)
    print(f"card tables: {len(tables['unit'])} units, {len(tables['gem'])} charms")
    pets = tables["pets_rule"]
    print(f"pets rule: {len(pets)} rules, {sum(pets.values())} with camp pets")
    return True


def _capture_folders(captures_dir):
    d = Path(captures_dir)
    return sum(1 for x in d.iterdir() if x.is_dir()) if d.is_dir() else 0


def card_templates_doc(work, captures_dir):
    """The battle templates of the captures, as `tools.redraw_cards` reads them: a result that names a template and saved
    no squares of its own stands on the template's (WEB-13), its camp pet on `pet_start` (WEB-14). Raises when
    there is no capture folder or the reader fails."""
    from tools import redraw_cards
    if not _capture_folders(captures_dir):
        raise FileNotFoundError(f"no capture folder in {captures_dir}")
    templates = redraw_cards._templates_reader(work, captures_dir)()
    return {"version": 1, "templates": {
        h: {"hero_slots": list(t["hero_slots"]), "pets": [list(p) for p in t["pets"]],
            "pet_start": list(t["pet_start"]),
            "artifact": None if t["artifact"] is None else list(t["artifact"])} for h, t in templates.items()}}


def store_card_templates(path, work, captures_dir):
    """Write `card_templates_doc` to `path` (`card_templates.json` beside `site.db`), atomically. On a failure the old file
    stays. Returns True when written."""
    try:
        doc = card_templates_doc(work, captures_dir)
    except Exception as ex:  # noqa: BLE001 - no captures, no request key or a frame that does not decode: keep the old file
        print(f"card templates: not written ({type(ex).__name__}: {ex})")
        return False
    _write_json(path, doc)
    print(f"card templates: {len(doc['templates'])} templates from {_capture_folders(captures_dir)} capture folders")
    return True


def store_names(db, kind, rows):
    with db:
        db.executemany("INSERT OR REPLACE INTO names VALUES (?, ?, ?, ?, ?)", rows)
        counts = Counter(r[3] for r in rows)
        db.execute("DELETE FROM coverage WHERE kind=?", (kind,))
        db.executemany("INSERT INTO coverage VALUES (?, ?, ?)", [(kind, s, n) for s, n in sorted(counts.items())])
    return counts


def build_stages(db, stages, catalogs, probe, new_runtime, only=None, limit=None, out=print):
    """Write every stage row; probe the stages in `only` (default all) that have no enemies row yet, at most `limit`.
    `probe(lua, grp, rule)` returns the dict stored as JSON; `new_runtime()` a runtime for it. A failed probe is tried
    again on a fresh runtime. Returns (stored, in_scope, {error text: count})."""
    from gamelab.web.probe import ProbeError
    with db:
        db.executemany("INSERT OR REPLACE INTO stages VALUES (?,?,?,?,?,?,?,?,?,?)",
                       [stage_record(s, catalogs) for s in stages])
    scope = [s for s in stages if only is None or s["id"] in only]
    have = {r[0] for r in db.execute("SELECT stage FROM enemies")}
    todo = [s for s in scope if s["id"] not in have]
    if limit is not None:
        todo = todo[:limit]
    out(f"{len(todo)} to build")
    errors = Counter()
    lua = None
    done = 0
    for s in todo:
        got = None
        for attempt in (1, 2):
            if lua is None:
                lua = new_runtime()
            try:
                got = probe(lua, s["grp"], s["rule"])
                break
            except ProbeError as e:
                lua = None  # a Lua error leaves the runtime mid-battle
                err = f"{e}"[:100]
        if got is None:
            errors[err] += 1
        else:
            db.execute("INSERT OR REPLACE INTO enemies VALUES (?, ?)", (s["id"], json.dumps(got, sort_keys=True)))
        done += 1
        if done % BATCH == 0:
            db.commit()
        if done % PROGRESS == 0:
            out(f"  {done} of {len(todo)} lineups")
    db.commit()
    ids = {s["id"] for s in scope}
    stored = sum(1 for r in db.execute("SELECT stage FROM enemies") if r[0] in ids)
    return stored, len(ids), dict(errors)


# ---- the heroes part (WEB-2 step 3) ----------------------------------------------------------------------------

HEROES_VERSION = 1
LABEL_ID_KINDS = ("faction", "job", "rarity", "quality")


def heroes_grid_meta():
    """The grid constants as stored in meta `heroes_grid`: a changed grid makes the stored one stale."""
    from gamelab.web import heroes
    return json.dumps({"levels": list(heroes.LEVELS), "ep_levels": list(heroes.EP_LEVELS), "cap": heroes.LEVEL_CAP},
                      sort_keys=True)


def hero_profile(h, text_of):
    """The `heroes.json` dict of one `heroes.hero_rows` row: the three texts as {"en", "status"} (`text_of(src)` gives
    {"src", "en", "status"}; the source string is not stored), the ids, flags and the release time."""
    def t(src):
        r = text_of(src)
        return {"en": r["en"], "status": r["status"]}
    return {"id": h["id"], "codename": h["codename"], "name": t(h["name_src"]), "title": t(h["title_src"]),
            "desc": t(h["desc_src"]), "tag": h["tag"], "job": h["job"], "rarity": h["rarity"],
            "damage_type": h["damage_type"], "melee": h["melee"], "max_quality": h["max_quality"],
            "gallery": h["gallery"], "enable_time": h["enable_time"], "subs": h["subs"]}


def reset_if_stale(db, clear, out=print):
    """Clear the heroes part (`clear(db)`) with one line when the stored `heroes_version` or `heroes_grid` differs from
    the code's. Stages are untouched. True when it cleared."""
    from gamelab.web import store
    have = store.get_meta(db)
    mine = {"heroes_version": str(HEROES_VERSION), "heroes_grid": heroes_grid_meta()}
    if not any(k in have and have[k] != v for k, v in mine.items()):
        return False
    out("web: the heroes were built with another version or grid: clearing and rebuilding the heroes part")
    clear(db)
    return True


def label_name_rows(labels):
    """[(kind, id, name, status, "")] for `store_names` from `heroes.label_rows`."""
    return [(r["kind"], r["id"], r["en"], r["status"], "") for r in labels]


def store_attrs(db, rows):
    """Replace `attrs` with `rows` (`heroes.attr_rows`, the source strings dropped). Returns (keys, named, not_translated,
    no_row): named = a client row whose `Tips` text is English."""
    out = []
    with db:
        db.execute("DELETE FROM attrs")
        for r in rows:
            r = {k: ({"en": v["en"], "status": v["status"]} if isinstance(v, dict) else v) for k, v in r.items()}
            db.execute("INSERT INTO attrs VALUES (?, ?)", (r["key"], json.dumps(r, sort_keys=True)))
            out.append(r)
    no_row = sum(1 for r in out if not r["has_row"])
    named = sum(1 for r in out if r["has_row"] and r["tips"]["status"] in ("en", "split", "plain"))
    return len(out), named, len(out) - named - no_row, no_row


def hero_is_built(db, h):
    """True when `h` has its `heroes` row and a `hero_stats` row for every quality 1 to `max_quality`."""
    if db.execute("SELECT 1 FROM heroes WHERE id=?", (h["id"],)).fetchone() is None:
        return False
    n = db.execute("SELECT COUNT(*) FROM hero_stats WHERE hero=? AND quality BETWEEN 1 AND ?",
                   (h["id"], h["max_quality"])).fetchone()[0]
    return n == h["max_quality"]


def build_heroes(db, heroes, profile, grid, only=None, out=print):
    """Store the profile and the stat grids of each hero in `heroes` (`only`: a set of ids; default all) that is not built,
    one commit per hero. `profile(h)` returns the `heroes.json` dict, `grid(h, q)` the grid of one quality; either may
    raise `ClientError`: the hero is counted by error text (100 characters) and left unbuilt (its partial rows are
    removed). A hero with only some qualities stored is rebuilt whole. Returns (built, in_scope, {error text: n})."""
    from gamelab.web.clientlua import ClientError
    scope = [h for h in heroes if only is None or h["id"] in only]
    todo = [h for h in scope if not hero_is_built(db, h)]
    out(f"{len(todo)} heroes to build")
    errors = Counter()
    for h in todo:
        try:
            doc = profile(h)
            grids = [(q, grid(h, q)) for q in range(1, h["max_quality"] + 1)]
        except ClientError as e:
            errors[f"{e}"[:100]] += 1
            db.rollback()
            continue
        with db:
            db.execute("DELETE FROM hero_stats WHERE hero=?", (h["id"],))
            db.executemany("INSERT INTO hero_stats VALUES (?, ?, ?)",
                           [(h["id"], q, json.dumps(g, sort_keys=True)) for q, g in grids])
            db.execute("INSERT OR REPLACE INTO heroes VALUES (?, ?)", (h["id"], json.dumps(doc, sort_keys=True)))
    ids = {h["id"] for h in scope}
    built = sum(1 for h in scope if hero_is_built(db, h))
    return built, len(ids), dict(errors)


def hero_totals(db):
    """(stat rows stored, {field: {status: n}} of the heroes' name, title and description)."""
    rows = 0
    for (j,) in db.execute("SELECT json FROM hero_stats"):
        rows += len(json.loads(j)["rows"])
    stat = {f: Counter() for f in ("name", "title", "desc")}
    for (j,) in db.execute("SELECT json FROM heroes"):
        d = json.loads(j)
        for f in stat:
            stat[f][d[f]["status"]] += 1
    return rows, stat


# ---- the skills part (WEB-2 step 8) ----------------------------------------------------------------------------

SKILLS_VERSION = 1


def skills_meta(season):
    """The skills meta as stored: the code's version and the pack season the `ep` texts were built for."""
    return {"skills_version": str(SKILLS_VERSION), "skills_season": str(season)}


def reset_skills_if_stale(db, clear, season, out=print):
    """Clear the skills part (`clear(db)`) with one line when the stored `skills_version` or `skills_season` differs from
    the code's. The other parts are untouched. True when it cleared."""
    from gamelab.web import store
    have = store.get_meta(db)
    mine = skills_meta(season)
    if not any(k in have and have[k] != v for k, v in mine.items()):
        return False
    out("web: the skills were built with another version or season: clearing and rebuilding the skills part")
    clear(db)
    return True


def build_skills(db, heroes, doc_of, only=None, out=print):
    """Store `doc_of(h)` (the `skills.hero_doc` dict) for each hero in `heroes` (`only`: a set of ids; default all) that has
    no `hero_skills` row, one commit per hero. A `ClientError` counts the hero by error text (100 characters) and leaves
    it unbuilt. Returns (built, in_scope, {error text: n})."""
    from gamelab.web.clientlua import ClientError
    scope = [h for h in heroes if only is None or h["id"] in only]
    have = {r[0] for r in db.execute("SELECT hero FROM hero_skills")}
    todo = [h for h in scope if h["id"] not in have]
    out(f"{len(todo)} heroes to build")
    errors = Counter()
    for h in todo:
        try:
            doc = doc_of(h)
        except ClientError as e:
            errors[f"{e}"[:100]] += 1
            continue
        with db:
            db.execute("INSERT OR REPLACE INTO hero_skills VALUES (?, ?)", (h["id"], json.dumps(doc, sort_keys=True)))
    have = {r[0] for r in db.execute("SELECT hero FROM hero_skills")}
    return sum(1 for h in scope if h["id"] in have), len(scope), dict(errors)


def store_glossary(db, entries):
    """Replace `glossary` with `entries` ({key: `skills.glossary_doc` dict}). Returns {kind: n}."""
    with db:
        db.execute("DELETE FROM glossary")
        db.executemany("INSERT INTO glossary VALUES (?, ?)",
                       [(k, json.dumps(v, sort_keys=True)) for k, v in sorted(entries.items())])
    return dict(Counter(v["kind"] for v in entries.values()))


def load_skill_docs(db):
    """({hero id: doc}, {key: glossary doc}) as stored."""
    docs = {r[0]: json.loads(r[1]) for r in db.execute("SELECT hero, json FROM hero_skills ORDER BY hero")}
    gl = {r[0]: json.loads(r[1]) for r in db.execute("SELECT key, json FROM glossary")}
    return docs, gl


# ---- the synergy part (WEB-3 step 4) ---------------------------------------------------------------------------

SYNERGY_VERSION = 2  # 2: the `squares` row (WEB-3 step 7)


def pool_key(pool):
    """`pool/<12 hex of sha256 of the sorted hero ids>`: the `synergy` row of one pool."""
    import hashlib
    return "pool/" + hashlib.sha256(",".join(map(str, sorted(pool))).encode()).hexdigest()[:12]


def store_stamp(path):
    """`<size>:<mtime_ns>` of the history store file: what the stored measurement was read from."""
    st = os.stat(path)
    return f"{st.st_size}:{st.st_mtime_ns}"


def build_synergy(db, stores, out=print, top=20):
    """Measure the history `stores` (`tools.synergy.measure`, read-only; its lines go to `out`) and replace the `synergy`
    table and its two meta keys in one transaction. The measurement runs first: when it raises, the old rows stay.
    Returns the number of pools stored."""
    from tools import synergy
    stamp = store_stamp(stores[0])
    tables, counts = synergy.measure(stores, None, False, out, top)
    rows = [(pool_key(pool), json.dumps(t, sort_keys=True)) for pool, t in sorted(tables.items())]
    sq = synergy.squares(stores, None, out)
    squares = synergy.squares_counts(sq)
    summary = {"counts": dict(counts), "top": top, "pools": [k for k, _ in rows]}
    with db:
        db.execute("DELETE FROM synergy")
        db.execute("INSERT INTO synergy VALUES ('summary', ?)", (json.dumps(summary, sort_keys=True),))
        db.executemany("INSERT INTO synergy VALUES (?, ?)", rows)
        db.execute("INSERT INTO synergy VALUES ('squares', ?)", (json.dumps(squares, sort_keys=True),))
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)",
                       [("synergy_version", str(SYNERGY_VERSION)), ("synergy_store", stamp)])
    return len(rows)


# ---- the lore part (WEB-4 step 6) ------------------------------------------------------------------------------

LORE_VERSION = 1


def _slim(t):
    """The stored text: `{"en", "f" (only when it differs), "status"}`. The per-gender statuses are not kept. A text whose
    status is not shown (`en`, `split`, `plain`) is stored with an empty `en` and no `f`: the client's result for a miss
    or a placeholder holds the Chinese source, which the cache must not keep."""
    if t is None:
        return None
    if t.get("status") not in ("en", "split", "plain"):
        return {"en": "", "status": t.get("status")}
    return {k: t[k] for k in ("en", "f", "status") if k in t}


def lore_rows(data):
    """(docs, plots, unreferenced choices) of `lore.read_all`'s result, as plain rows. docs: `(kind, id, parent, ord,
    json)`; plots: `(plot, chapter, kind, json)`. A plot row exists for every plot a step lists, every plot with a
    `Plot` row that dialogue uses, and every plot id of a dialogue row; its chapter is that of the first story line
    (in id order) that lists it, else None. Choices go into the plot of the dialogue row that names them; the number
    of choice ids no row names is returned and they are not stored. A text that is not shown is stored empty (`_slim`), so no Chinese reaches a row."""
    docs = []
    chapter_of = {}
    for c in data["chapters"]:
        docs.append(("chapter", str(c["id"]), "", c["id"],
                     json.dumps({k: _slim(c[k]) for k in ("name", "order", "text", "tip")}, sort_keys=True)))
    for ln in data["lines"]:
        steps = [{"task": s["task"], "step": s["step"], "story": _slim(s["story"]), "detail": _slim(s["detail"]),
                  "plots": [{"id": p["id"], "kind": p["kind"], "des": _slim(p["des"]), "outline": _slim(p["outline"])}
                            for p in s["plots"]]} for s in ln["steps"]]
        for s in ln["steps"]:
            for p in s["plots"]:
                chapter_of.setdefault(p["id"], ln["chapter"])
        docs.append(("line", str(ln["id"]), str(ln["chapter"]), ln["id"],
                     json.dumps({"type": ln["type"], "name": _slim(ln["name"]), "steps": steps}, sort_keys=True)))
    for hero, stories in sorted(data["heroes"].items()):
        docs.append(("hero", str(hero), "", hero, json.dumps(
            [{"id": s["id"], "default": s["default"], "trust": s["trust"], "story": _slim(s["story"])}
             for s in stories], sort_keys=True)))
    a = data["archive"]
    for i, g in enumerate(a["groups"]):
        docs.append(("group", g["key"], "", i, json.dumps(
            {"order": g["order"], "zone": g["zone"], "name": _slim(g["name"]), "zone_name": _slim(g["zone_name"])},
            sort_keys=True)))
    for i, t in enumerate(a["texts"]):
        docs.append(("text", str(t["id"]), t["type"], i, json.dumps(
            {"order": t["order"], "has_rows": t["has_rows"],
             "pages": [{"order": p["order"], "title": _slim(p["title"]), "content": _slim(p["content"])}
                       for p in t["pages"]]}, sort_keys=True)))
    for i, t in enumerate(a["items"]):
        docs.append(("item", str(t["id"]), t["type"], i, json.dumps(
            {"has_row": t["has_row"], "content": _slim(t["content"])}, sort_keys=True)))
    for i, c in enumerate(a["cases"]):
        docs.append(("case", str(c["id"]), "", i, json.dumps(
            {"name": _slim(c["name"]), "text": _slim(c["text"])}, sort_keys=True)))

    options = {}
    for o in data["choices"]:
        options.setdefault(o["choice"], []).append(
            {"i": o["i"], "text": _slim(o["text"]), "empty": o["empty"], "statements": o["statements"],
             "last": o["last"], "next": o["next"]})
    lines = {}
    for d in data["dialogue"]:
        lines.setdefault(d["plot"], []).append(d)
    ids = set(data["plots"]) | set(lines) | set(chapter_of)
    used = set()
    plots = []
    for pid in sorted(ids):
        head = data["plots"].get(pid)
        rows, choices = [], {}
        for d in sorted(lines.get(pid, []), key=lambda d: d["id"]):
            rows.append({"n": d["n"], "speaker": _slim(d["speaker"]), "text": _slim(d["text"]), "choice": d["choice"],
                         "dgender": d["dgender"]})
            if d["choice"] in options:
                choices[str(d["choice"])] = options[d["choice"]]
                used.add(d["choice"])
        doc = {"skip": _slim(head["skip"]) if head else None, "mode": head["mode"] if head else None,
               "file": head["file"] if head else None, "lines": rows, "choices": choices}
        plots.append((pid, chapter_of.get(pid), head["kind"] if head else "", json.dumps(doc, sort_keys=True)))
    docs += unlisted_rows(data.get("unlisted"))
    return docs, plots, len(set(options) - used)


def unlisted_rows(u):
    """The `lore_docs` rows of the dialogue outside the index (WEB-7), from `lore.read_unlisted`'s result: one `unlisted`
    row per plot (id the plot id, parent the stem of its first row's file, json `lines` and `choices` in the
    `lore_plots` shape, texts through `_slim`) and one `unlisted_summary` row with the reader's counts. `[]` for None
    (no files were read)."""
    if u is None:
        return []
    options = {}
    for o in u["choices"]:
        options.setdefault(o["choice"], []).append(
            {"i": o["i"], "text": _slim(o["text"]), "empty": o["empty"], "statements": o["statements"],
             "last": o["last"], "next": o["next"]})
    by_plot = {}
    for d in u["rows"]:
        by_plot.setdefault(d["plot"], []).append(d)
    out = []
    for i, pid in enumerate(sorted(by_plot)):
        rows, choices = [], {}
        for d in sorted(by_plot[pid], key=lambda d: d["id"]):
            rows.append({"n": d["n"], "speaker": _slim(d["speaker"]), "text": _slim(d["text"]), "choice": d["choice"],
                         "dgender": d["dgender"]})
            if d["choice"] in options:
                choices[str(d["choice"])] = options[d["choice"]]
        doc = {"skip": None, "mode": None, "file": None, "lines": rows, "choices": choices}
        out.append(("unlisted", str(pid), by_plot[pid][0]["file"], i, json.dumps(doc, sort_keys=True)))
    shown = [d["text"]["status"] for d in u["rows"]]
    english = sum(1 for x in shown if x in ("en", "split"))
    plain = sum(1 for x in shown if x == "plain")
    summary = {"rows": len(u["rows"]), "plots": len(by_plot), "english": english, "plain": plain,
               "not_translated": len(shown) - english - plain, "pack_season": u["pack_season"], "files": u["files"],
               "options": sum(f["options"] for f in u["files"]), "choices": sum(f["choices"] for f in u["files"]),
               "choices_missing": u["choices_missing"], "choices_unused": u["choices_unused"]}
    out.append(("unlisted_summary", "summary", "", 0, json.dumps(summary, sort_keys=True)))
    return out


def lore_link_keys(data):
    """The sorted `<link=KEY>` keys in every shown lore text, male and female."""
    from gamelab.web import lore, skills
    return skills.link_keys([s for t in lore._all_texts(data) + lore.unlisted_texts(data) for s in (t["en"], t.get("f", ""))])


def reset_lore_if_stale(db, clear, out=print):
    """Clear the lore part (`clear(db)`) with one line when the stored `lore_version` differs from the code's. True
    when it cleared."""
    from gamelab.web import store
    have = store.get_meta(db)
    if "lore_version" not in have or have["lore_version"] == str(LORE_VERSION):
        return False
    out("web: the lore was built with another version: clearing and rebuilding the lore part")
    clear(db)
    return True


def build_lore(db, data, links, meta, out=print):
    """Replace `lore_docs`, `lore_plots` and the `lore_version` meta key with `data`'s rows in one transaction, after
    the rows have been made: a failure in either leaves the old rows. `links` ({key: glossary doc}) are stored as
    `lore_docs` rows of kind `link`, the part's own copy: the skills part replaces `glossary` whole and the lore part
    never writes there, so neither part removes the other's entries (`load_lore_links` merges them for the pages).
    `meta` is stored with the version. Returns {"docs": {kind: n}, "plots": n, "choices_unused": n, "links": n}."""
    docs, plots, unused = lore_rows(data)
    docs += [("link", k, "", i, json.dumps(v, sort_keys=True)) for i, (k, v) in enumerate(sorted(links.items()))]
    with db:
        db.execute("DELETE FROM lore_docs")
        db.execute("DELETE FROM lore_plots")
        db.executemany("INSERT INTO lore_docs VALUES (?, ?, ?, ?, ?)", docs)
        db.executemany("INSERT INTO lore_plots VALUES (?, ?, ?, ?)", plots)
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)",
                       [(k, str(v)) for k, v in {**meta, "lore_version": LORE_VERSION}.items()])
    return {"docs": {k: n for k, n in Counter(d[0] for d in docs).items() if k != "link"}, "plots": len(plots),
            "choices_unused": unused, "links": len(links)}


def load_lore_links(db):
    """{key: glossary doc} for the lore pages: the skills glossary, with the part's own `link` rows winning a shared key."""
    out = {r[0]: json.loads(r[1]) for r in db.execute("SELECT key, json FROM glossary")}
    out.update({r[0]: json.loads(r[1]) for r in db.execute("SELECT id, json FROM lore_docs WHERE kind='link'")})
    return out


def load_site_links(db):
    """{key: glossary doc} for the skills pages and `/glossary`: the lore `link` rows only for keys the glossary lacks,
    so the skills row wins a shared key."""
    out = {r[0]: json.loads(r[1]) for r in db.execute("SELECT id, json FROM lore_docs WHERE kind='link'")}
    out.update({r[0]: json.loads(r[1]) for r in db.execute("SELECT key, json FROM glossary")})
    return out
