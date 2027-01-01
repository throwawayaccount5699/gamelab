"""The config tables the share-picture card rules read, from one hosted runtime (OPT-56 step 3).

    GAMELAB_WORK_DIR=<work folder> .venv/bin/python -m tools.card_tables --check

Why: `tools.card_rules` is pure and takes `tables`; this module builds them once from the client's own config
(`gamelab.sim.host`) and checks the rules against the client's Lua functions. Nothing is hard-coded: sprite paths come
from the config rows and from the client's own icon table, text from the language table when `text` is given. Lupa is
imported only inside functions, and nothing is read at import.

Where it reads (READ IN CODE; `C1` = WORK/decompiled/hu_game_common1.lua):
- `Unit` (IconSquare, IconInBattle, HeroTagID, SubordinateID, DisplayName), `UnitTag`, `HeroSkin`, `Fairy` (Icon,
  DisplayName), `Exclusive`, `ExclusiveCommonLevel`, `Param`, `ed.HeroIconConfig`: as the hero icon does (C1 374076-378700).
- `Gem` (GemQuality, SeriesIndex, GemIcon), `GemSeriesTeam` (SeriesId, SeriesTeamName), `GemQuality` (IdolTowerShow),
  `GemSuit` (lowest key per hero), `UnitQualityLevel` (Quality, DisplayName): the charm rules of `tools.card_rules`
  (C1 400526-400565, 402747-402795).
- The charm icons are the upvalues of `ed.HeroIconGem.SetData` (C1 375541-375576): a table of integer thresholds to
  `.png` strings, and one `.png` string for the full set. Where that shape is not found, `charm_sprites` is `{}` and
  `tables["notes"]` says so.
- `Unit.GsCalcType`, `UnitTag.ActiveCampTalent` and `CampPet` (Camp, CampPetUnitID, CampPetSubUnitID): the camp a unit
  counts for and the pet of a camp, as `ed.getCampTalentActive` and `ed.getUnitIDByCampPetID` read them
  (WORK/decompiled/hu_game_base.lua 49369-49498, 49596-49613; WEB-14).

Shape of what `read` returns (plain JSON values, every dict key a string):
  unit {tid: {icon, battle_icon (false when none), tag, camp (0: the unit counts for no camp), sub: [tid]}},
  camp_pet {camp: [pet unit, its second unit or 0]}, tag_icon {tag: path}, skin {id: {unit, icon}},
  gem {id: [quality, series]}, gem_icon {id: path or ""}, series_name {series: name}, series_logo {series: path of the
  first charm of that series with a logo}, gem_tier {quality: the FULL GemQuality.IdolTowerShow name; the last word is
  taken by `card_rules.tier_word`}, gem_suit_min {hero: lowest GemSuit key}, exclusive [hero], star {level: [count,
  sprite]}, fairy_icon {id: path}, knight_max, icon {bg, strip, plus: {quality: ...}}, charm_sprites {"4", "6", "8",
  "10", "series": path} or {}, frame_sprites {} until `attach_frames` fills it from `frames(art_root)`,
  names {unit, artifact, quality: {id: text}}, notes [text].
`pets_num` {rule: how many units of one camp it takes, 0 for a rule without camp pets} is not in it: the caller names the
rules and fills it from `pets_num` (`gamelab.web.build.card_tables_doc`, `pet_parity`).
`text` None: names are the config text as it is. `text` a `gamelab.names.Text`: every name goes through `text.tr`.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from tools.card_rules import CardError, camp_pets, charm_set, suit_quality, tier_word

_NAMES = ("Unit", "UnitTag", "HeroSkin", "Gem", "GemSeriesTeam", "GemQuality", "GemSuit", "Exclusive",
          "ExclusiveCommonLevel", "Fairy", "Param", "UnitQualityLevel", "CampPet")

# One Lua function: loads the tables, returns every row as plain Lua data, and the names of tables that did not load.
_CONFIG = """function()
  local T = ed.getDataTable
  local bad = {}
  for _, n in ipairs{%s} do
    pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
    local ok, t = pcall(T, n)
    local rows = false
    if ok and type(t) == 'table' then
      for _, r in pairs(t) do if type(r) == 'table' then rows = true break end end
    end
    if not rows then bad[#bad + 1] = n end
  end
  if #bad > 0 then return {bad = bad} end
  pcall(require, 'Src.UI.Common.Icon.HeroIconConfig')
  local o = {unit = {}, tag_icon = {}, skin = {}, gem = {}, gem_icon = {}, series_name = {}, gem_tier = {},
             gem_suit_min = {}, exclusive = {}, star = {}, fairy_icon = {}, camp_pet = {}, raw_names = {unit = {}, artifact = {}, quality = {}},
             icon = {bg = {}, strip = {}, plus = {}}, notes = {}, charm_sprites = {}}
  local function each(n, f) for id, r in pairs(T(n)) do if type(r) == 'table' then f(id, r) end end end
  local tags = T('UnitTag')
  each('Unit', function(id, r)
    local s = {}
    for _, x in pairs(r.SubordinateID or {}) do s[#s + 1] = x end
    local tag = tags[r.HeroTagID or 0]
    o.unit[tostring(id)] = {icon = r.IconSquare or false, battle_icon = r.IconInBattle or false, tag = r.HeroTagID or 0, sub = s,
                            camp = r.GsCalcType ~= 1 and type(tag) == 'table' and tag.ActiveCampTalent or 0}
    o.raw_names.unit[tostring(id)] = r.DisplayName or ''
  end)
  each('CampPet', function(_, r) o.camp_pet[tostring(r.Camp)] = {r.CampPetUnitID, r.CampPetSubUnitID or 0} end)
  each('UnitTag', function(id, r) o.tag_icon[tostring(id)] = r.Icon or false end)
  each('HeroSkin', function(id, r) o.skin[tostring(id)] = {unit = r.UnitID, icon = r.HeroSkinListIcon or false} end)
  each('Gem', function(id, r)
    o.gem[tostring(id)] = {r.GemQuality, r.SeriesIndex or 0}
    o.gem_icon[tostring(id)] = r.GemIcon or ''
  end)
  each('GemSeriesTeam', function(id, r) o.series_name[tostring(r.SeriesId or id)] = r.SeriesTeamName or '' end)
  each('GemQuality', function(id, r) o.gem_tier[tostring(r.Quality or id)] = r.IdolTowerShow or '' end)
  each('UnitQualityLevel', function(id, r) o.raw_names.quality[tostring(r.Quality or id)] = r.DisplayName or '' end)
  for hero, rows in pairs(T('GemSuit')) do
    if type(rows) == 'table' then
      local m
      for q in pairs(rows) do if type(q) == 'number' and (not m or q < m) then m = q end end
      if m then o.gem_suit_min[tostring(hero)] = m end
    end
  end
  each('Exclusive', function(_, r) o.exclusive[#o.exclusive + 1] = r.HeroID end)
  each('ExclusiveCommonLevel', function(_, r) o.star[tostring(r.Level)] = {r.StarNum, r.StarLevel} end)
  each('Fairy', function(id, r)
    o.fairy_icon[tostring(r.FairyID or id)] = r.Icon or false
    o.raw_names.artifact[tostring(r.FairyID or id)] = r.DisplayName or ''
  end)
  local pid = enum and enum.ParamName and enum.ParamName.Knight_MaxLevel
  o.knight_max = pid and ed.lookupDataTable('Param', 'Value', pid) or 0
  local c = ed.HeroIconConfig or {}
  for q, p in pairs(c.QualityBg or {}) do o.icon.bg[tostring(q)] = p end
  for q, p in pairs(c.QualityIcon or {}) do o.icon.strip[tostring(q)] = p end
  for q, t in pairs(c.QualityPlusIcon or {}) do o.icon.plus[tostring(q)] = {t[1], t[2]} end
  local cls = ed.HeroIconGem
  local fn = cls and cls.SetData
  if type(fn) ~= 'function' then
    o.notes[#o.notes + 1] = 'ed.HeroIconGem.SetData not found: no charm icons'
  else
    local tbl, one, i = nil, nil, 1
    while true do
      local _, v = debug.getupvalue(fn, i)
      if _ == nil then break end
      if type(v) == 'string' and v:match('%%.png$') then one = one or v end
      if type(v) == 'table' and not tbl then
        local ok, n = true, 0
        for k, x in pairs(v) do
          n = n + 1
          if math.type(k) ~= 'integer' or type(x) ~= 'string' or not x:match('%%.png$') then ok = false end
        end
        if ok and n > 0 then tbl = v end
      end
      i = i + 1
    end
    if tbl and one then
      for k, x in pairs(tbl) do o.charm_sprites[tostring(k)] = x end
      o.charm_sprites.series = one
    else
      o.notes[#o.notes + 1] = 'ed.HeroIconGem.SetData upvalues have no icon table and full-set icon: no charm icons'
    end
  end
  return o
end""" % ", ".join(f"'{n}'" for n in _NAMES)


def lua_to_py(v):
    """A Lua value as plain Python: a table with keys 1..n is a list, any other table a dict with str keys."""
    from lupa import lua54  # not `lupa.lua54` itself: on LuaJIT, `gamelab.luajit` puts its own in this place
    if lua54.lua_type(v) == "table":
        keys = list(v.keys())
        if keys and all(isinstance(k, int) for k in keys) and sorted(keys) == list(range(1, len(keys) + 1)):
            return [lua_to_py(v[k]) for k in sorted(keys)]
        return {(k if isinstance(k, str) else str(k)): lua_to_py(v[k]) for k in keys}
    if isinstance(v, float) and v == int(v):
        return int(v)
    return v


def read(lua, text=None):
    """The tables dict (module docstring) from a hosted runtime. A config table that does not load raises CardError
    naming it. `text`: a `gamelab.names.Text` or None."""
    from gamelab.sim import host
    got = lua_to_py(host.trusted(lua, "return " + _CONFIG)())
    if "bad" in got:
        bad = got["bad"] if isinstance(got["bad"], list) else list(got["bad"].values())
        raise CardError("config table did not load: " + ", ".join(bad))
    raw = got.pop("raw_names")
    tr = (lambda s: s) if text is None else (lambda s: text.tr(s)[0])
    names = {k: {i: tr(n) for i, n in raw[k].items()} for k in raw}
    for r in got["unit"].values():
        r["sub"] = [x for x in (r["sub"] if isinstance(r["sub"], list) else list(r["sub"].values())) if x]
    got["exclusive"] = sorted(got["exclusive"]) if isinstance(got["exclusive"], list) else []
    got["series_name"] = {k: tr(n) for k, n in got["series_name"].items()}
    got["gem_tier"] = {k: tr(n) for k, n in got["gem_tier"].items()}
    logos = {}
    for gid, (_, series) in got["gem"].items():
        icon = got["gem_icon"].get(gid)
        if series and icon:
            logos.setdefault(str(series), icon)
    got["series_logo"] = logos
    for k in ("charm_sprites", "notes"):
        if not got.get(k):
            got[k] = {} if k == "charm_sprites" else []
    got["names"] = names
    got["frame_sprites"] = {}
    return got


def pets_num(lua, rule):
    """How many units of one camp bring its pet under attribute rule `rule`; 0 when the rule has no `UseCampPet`."""
    from tools import lineup
    return int(lua.eval("function(r) return ed.getCampPetActiveNum(r) end")(rule)) if lineup.use_camp_pet(lua, rule) else 0


def frames(art_root):
    """The parsed `art_root/card_frames.json` (`tools.hero_art frames`, step 4), or None when it is absent."""
    path = Path(art_root) / "card_frames.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def attach_frames(tables, fr):
    """Set `tables["frame_sprites"]` from the parsed frames file (its `frames` map), `{}` when `fr` is None."""
    tables["frame_sprites"] = dict((fr or {}).get("frames") or {})
    return tables


# ---- parity with the client's own functions

def _lcg(seed):
    state = seed
    while True:
        state = (state * 6364136223846793005 + 1442695040888963407) % (1 << 64)
        yield state >> 33


def triples(pool, n, seed):
    """`n` deterministic triples of ids from `pool` ({series: [ids]} of one hero): half drawn from one series, so true
    cases are common, half from the whole pool."""
    allids = [g for s in sorted(pool) for g in pool[s]]
    real = [s for s in sorted(pool) if s != 0 and pool[s]]
    rnd, out = _lcg(seed), []
    for i in range(n):
        if i % 2 == 0 and real:
            ids = pool[real[next(rnd) % len(real)]]
        else:
            ids = allids
        out.append([ids[next(rnd) % len(ids)] for _ in range(3)])
    return out


def hero_pools(lua, tables):
    """{hero: {series: [gem ids]}} for the heroes with a GemSuit row and at least one charm of a non-zero series."""
    rows = lua_to_py(lua.eval("""function()
      local o = {}
      for id, r in pairs(ed.getDataTable('Gem')) do
        if type(r) == 'table' and r.HeroID then o[#o + 1] = {id, r.HeroID} end
      end
      return o
    end""")())
    pools = {}
    for gid, hero in rows:
        series = tables["gem"][str(gid)][1]
        pools.setdefault(str(hero), {}).setdefault(series, []).append(gid)
    return {int(h): {s: sorted(v) for s, v in p.items()} for h, p in sorted(pools.items(), key=lambda kv: int(kv[0]))
            if h in tables["gem_suit_min"] and any(s for s in p)}


def parity(lua, tables, heroes=3, per_hero=1000):
    """(set matches, suit matches, total, true cases, per-hero true cases): `charm_set(...)["kind"] == "set"` against
    `ed.HeroGemUtils.GetPotentialSeriesInfo2`, and `suit_quality` against `GetGemSuitQualityByID`, on sampled triples."""
    set_fn = lua.eval("function(t) return (ed.HeroGemUtils.GetPotentialSeriesInfo2(t)) end")
    suit_fn = lua.eval("function(t, h) return ed.HeroGemUtils.GetGemSuitQualityByID(t, h) end")
    pools = hero_pools(lua, tables)
    set_ok = suit_ok = total = true_cases = 0
    per = []
    for hero in list(pools)[:heroes]:
        t_hero = 0
        for ids in triples(pools[hero], per_hero, hero):
            arr = lua.table_from(ids)
            client_set = bool(set_fn(arr))
            t_hero += client_set
            set_ok += (charm_set(ids, tables)["kind"] == "set") == client_set
            rec = {"tid": hero, "epLevel": 1, "gemIDs": ids}
            suit_ok += suit_quality(rec, tables) == (suit_fn(arr, hero) or 0)
            total += 1
        per.append(t_hero)
        true_cases += t_hero
    return set_ok, suit_ok, total, true_cases, per


def pet_teams(tables, rules, n, seed=14):
    """`n` deterministic (rule, unit ids) of 1 to 7 units. The units of a team come from two unit tags, so camps reach the
    threshold and tie often, and units that count for no camp are among them; every tag and rule is drawn."""
    pools = {}
    for tid in sorted(tables["unit"], key=int):
        pools.setdefault(tables["unit"][tid]["tag"], []).append(int(tid))
    tags, rules, rnd, out = sorted(pools), sorted(rules), _lcg(seed), []
    for _ in range(n):
        rule, pair = rules[next(rnd) % len(rules)], [tags[next(rnd) % len(tags)] for _ in range(2)]
        team = []
        for _ in range(1 + next(rnd) % 7):
            ids = pools[pair[next(rnd) % 2]]
            team.append(ids[next(rnd) % len(ids)])
        out.append((rule, team))
    return out


def pet_parity(lua, tables, n=3000):
    """(matches, total, Counter of the client's answers by number of pet units): `card_rules.camp_pets` against
    `tools.lineup.team_pets`, which asks the client's `ed.getCampPetActive`, over every BattleAttrRule row."""
    from tools import lineup
    rules = lua_to_py(lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('BattleAttrRule') end)
      local o = {}
      for id, r in pairs(ed.getDataTable('BattleAttrRule')) do if type(r) == 'table' then o[#o + 1] = id end end
      return o
    end""")())
    tables = dict(tables, pets_num={str(r): pets_num(lua, r) for r in rules})
    ok, sizes = 0, Counter()
    for rule, team in pet_teams(tables, rules, n):
        want = lineup.team_pets(lua, team, rule)
        ok += camp_pets(tables, rule, team) == want
        sizes[len(want)] += 1
    return ok, sum(sizes.values()), sizes


def check(lua, tables):
    """(lines, ok): the four lines of `--check` and whether every count is complete."""
    series = tables["series_name"]
    sets = [s for s in series if series[s] and tables["series_logo"].get(s)]
    tiers = [q for q in tables["gem_tier"] if tier_word(tables["gem_tier"][q])]
    icons = len(tables["charm_sprites"])
    set_ok, suit_ok, total, true_cases, per = parity(lua, tables)
    pet_ok, pet_total, sizes = pet_parity(lua, tables)
    lines = [
        f"sets: {len(sets)} of {len(series)} with a name and a logo path ({len(set(tables['series_logo'].values()))}"
        f" distinct logos); charm icons {icons} of 5 from the client's table; tier words {len(tiers)} of {len(tables['gem_tier'])}",
        f"set rule equals the client's function: {set_ok:,} of {total:,} (true cases {true_cases:,})",
        f"suit quality equals the client's function: {suit_ok:,} of {total:,}",
        f"pet rule equals the client's function: {pet_ok:,} of {pet_total:,}"
        f" (one-unit pet {sizes[1]:,}, two-unit pet {sizes[2]:,}, none {sizes[0]:,})"]
    ok = (len(sets) == len(series) and icons == 5 and len(tiers) == len(tables["gem_tier"]) and total == 3000
          and set_ok == total and suit_ok == total and all(n >= 100 for n in per)
          and pet_ok == pet_total == 3000 and all(sizes[k] >= 100 for k in (0, 1, 2)))
    return lines, ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="Config tables for the share-picture card rules.")
    ap.add_argument("--check", action="store_true", help="read the tables and compare the rules with the client's functions")
    ns = ap.parse_args(argv)
    if not ns.check:
        ap.error("nothing to do: give --check")
    from gamelab.sim import host
    from tools.stage_pngs import english_text
    lua = host.new_runtime()
    host.load(lua)
    try:
        tables = read(lua, english_text())
        lines, ok = check(lua, tables)
    except CardError as e:
        print(f"card_tables: {e}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    for note in tables["notes"]:
        print(f"note: {note}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
