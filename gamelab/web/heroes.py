"""Hero rows, the stat grid and the comparisons that check them against the engine (WEB-2 step 2).

Why: the site shows what the client's hero panel shows, and the panel number comes from the same function as the
battle number. `HeroData:CacheAttributes` calls `ed.calculateHeroAttributesAndGs(hero)`, which calls
`ed.calculateHeroUnit`, which calls `ed.unitCreate(hero, {rebuild = true, attrRuleID = rule})`, the battle engine's own
unit class (READ IN CODE `WORK/decompiled/hu_game_common1.lua` 383870-383940, `hu_game_base.lua` 40232-40390,
`hu_game_module1.lua` 148906-148914). Nothing is ported: this module calls it, one fresh hero table per point, because
the unit constructor writes `quality`, `level`, `epLevel`, `stdLvMerged` and `gemIDs` back into the table it is given.

Limits (MEASURED, hot-update pack): level 1 to 800 (801 raises), EP level 0 to 3000
(3001 only logs an error and returns numbers without EP, so a logged error counts as a failure: `clientlua.call`),
quality 1 to `MaxQuality` of the hero. Stats are flat from level 300.

The grid: levels 1, 10, 20 ... 300 at EP 0, and EP 50, 100 ... 3000 at level 300, for each (hero, quality): 91 rows.
A row is `[level, ep, power, power_base, value per key of "keys"]`; "keys" are the attributes that differ from "base"
(level 1, EP 0) in any row. Non-finite values are None. Pages show stored points only.

`--compare N` checks the stats against the battle: (a) one-hero battles on the lowest stage of each attribute rule,
power of the unit's `GetGs()` against the calculator; (b) the newest stored battles of this pack, `GetGs()` of each
roster hero against the server's `epGs` the roster blob recorded. lupa and the host are imported lazily.
"""
import argparse
import math
import sqlite3
import sys

from gamelab import names
from gamelab.web import clientlua, probe

LEVELS = (1,) + tuple(range(10, 301, 10))
EP_LEVELS = tuple(range(0, 3001, 50))
LEVEL_CAP = 300
LEVEL_MAX, EP_MAX = 800, 3000
POINTS = len(LEVELS) + len(EP_LEVELS) - 1  # (300, 0) is in both lists

HERO_FIELDS = ("ID", "Name", "DisplayName", "DisplayTitle", "Description", "HeroTagID", "UnitJob", "UnitRarity",
               "DamageType", "IsMelee", "MaxQuality")

_LOAD = "pcall(function() ed.ConfigMgr:LoadConfigFile(%r) end)"

_HEROES = """function(fields, hero_type)
  for _, n in ipairs({'Unit', 'GalleryHero', 'UnitTime'}) do pcall(function() ed.ConfigMgr:LoadConfigFile(n) end) end
  local U, G, T = ed.getDataTable('Unit'), ed.getDataTable('GalleryHero'), ed.getDataTable('UnitTime')
  local out = {}
  for id, r in pairs(U) do
    if r.UnitType == hero_type and r.Enable then
      local o = {gallery = G[id] ~= nil, enable_time = T[id] and T[id].EnableTime or false, subs = {}}
      for _, f in ipairs(fields) do local v = r[f]; if v == nil then v = false end; o[f] = v end
      local s = r.SubordinateID
      if type(s) == 'table' then for _, v in ipairs(s) do o.subs[#o.subs + 1] = v end end
      out[#out + 1] = o
    end
  end
  table.sort(out, function(a, b) return a.ID < b.ID end)
  return out
end"""

# One grid for one (hero, quality). Every point is one calculator call on a fresh hero table. Values are false where
# a number is missing or not finite.
_GRID = """function(tid, quality, levels, eps, cap)
  pcall(function() ed.ConfigMgr:LoadConfigFile('Unit') end)
  local row = ed.getDataTable('Unit')[tid]
  if row == nil then error('no hero ' .. tostring(tid)) end
  if quality < 1 or quality > row.MaxQuality then error('quality ' .. quality .. ' outside 1..' .. row.MaxQuality) end
  local function calc(level, ep)
    local a, gs, gb = ed.calculateHeroAttributesAndGs({tid = tid, level = level, epLevel = ep, quality = quality})
    local n = {}
    for k, v in pairs(a) do if type(v) == 'number' then n[k] = v end end
    return n, gs, gb
  end
  local function fin(v) if type(v) == 'number' and v == v and v ~= math.huge and v ~= -math.huge then return v end return false end
  local pts = {}
  for _, l in ipairs(levels) do pts[#pts + 1] = {l, 0} end
  for _, e in ipairs(eps) do if e ~= 0 then pts[#pts + 1] = {cap, e} end end
  local all, base = {}, nil
  for i, p in ipairs(pts) do
    local n, gs, gb = calc(p[1], p[2])
    if base == nil then base = n end
    all[i] = {n, gs, gb}
  end
  local keyset = {}
  for _, r in ipairs(all) do
    for k, v in pairs(r[1]) do if base[k] ~= v then keyset[k] = true end end
    for k in pairs(base) do if r[1][k] == nil then keyset[k] = true end end
  end
  local keys = {}
  for k in pairs(keyset) do keys[#keys + 1] = k end
  table.sort(keys)
  local rows = {}
  for i, p in ipairs(pts) do
    local r = {p[1], p[2], fin(all[i][2]), fin(all[i][3])}
    for _, k in ipairs(keys) do r[#r + 1] = fin(all[i][1][k]) end
    rows[i] = r
  end
  local b = {}
  for k, v in pairs(base) do b[k] = fin(v) end
  return {base = b, keys = keys, rows = rows}
end"""

_FLAT = """function(tid, quality, cap, top)
  local function calc(level)
    local a = ed.calculateHeroAttributesAndGs({tid = tid, level = level, epLevel = 0, quality = quality})
    return a
  end
  local a, b = calc(cap), calc(top)
  for k, v in pairs(a) do if type(v) == 'number' and b[k] ~= v then return false end end
  for k, v in pairs(b) do if type(v) == 'number' and a[k] ~= v then return false end end
  return true
end"""

_CALC = """function(tid, level, ep, quality, rule)
  local hero = {tid = tid, level = level, epLevel = ep, quality = quality}
  local a, gs, gb
  if rule then
    local u = ed.calculateHeroUnit(hero, rule)
    a, gs, gb = u.attribs, u.gs, u.gs_base
  else
    a, gs, gb = ed.calculateHeroAttributesAndGs(hero)
  end
  local n = {}
  for k, v in pairs(a) do if type(v) == 'number' then n[k] = v end end
  return {attribs = n, power = gs, power_base = gb}
end"""

_ATTRS = """function(fields)
  pcall(function() ed.ConfigMgr:LoadConfigFile('UnitAttr') end)
  local out = {}
  for _, r in pairs(ed.getDataTable('UnitAttr')) do
    local o = {}
    for _, f in ipairs(fields) do local v = r[f]; if v == nil then v = false end; o[f] = v end
    out[#out + 1] = o
  end
  table.sort(out, function(a, b) return a.Name < b.Name end)
  return out
end"""

_LABELS = """function(tbl, key, field)
  pcall(function() ed.ConfigMgr:LoadConfigFile(tbl) end)
  local out = {}
  for id, r in pairs(ed.getDataTable(tbl)) do out[#out + 1] = {id = r[key], src = r[field] or false} end
  table.sort(out, function(a, b) return a.id < b.id end)
  return out
end"""

_RULES = """function()
  pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
  local m = {}
  for id, r in pairs(ed.getDataTable('Stage')) do
    local rule = r.BattleAttrRuleID
    if m[rule] == nil or id < m[rule][1] then m[rule] = {id, r.BattleGroupID} end
  end
  local out = {}
  for rule, v in pairs(m) do out[#out + 1] = {rule = rule, stage = v[1], group = v[2]} end
  table.sort(out, function(a, b) return a.rule < b.rule end)
  return out
end"""

_USE_EP = """function(rule)
  local r = ed.lookupDataTable('BattleAttrRule', nil, rule)
  return r ~= nil and r.UseEpGrowth == true
end"""

HERO_PROBE = """
if HERO_ORIG_TICK == nil then
  HERO_ORIG_TICK = ed.BattleEngine.Tick
  HERO_PROBE_ON = false
  ed.BattleEngine.Tick = function(self, ...)
    if not HERO_PROBE_ON then return HERO_ORIG_TICK(self, ...) end
    local out = {}
    for _, u in ipairs(self.unit_list) do
      local key = u.unitKey
      if key ~= nil and key.player ~= nil then
        local fixed, a = {}, {}
        for k, v in pairs(u.fixed_attribs or {}) do if type(v) == 'number' then fixed[k] = v end end
        for k, v in pairs(u.attribs or {}) do if type(v) == 'number' then a[k] = v end end
        local ok, gs = pcall(function() return u:GetGs() end)
        out[#out + 1] = {tid = u.tid, level = u.level, epLevel = u.epLevel, quality = u.quality,
                         fixed_attribs = fixed, attribs = a, gs = ok and gs or false}
      end
    end
    HERO_PROBE_OUT = out
    error('HOST_PROBE_STOP', 0)
  end
end
"""


def _host():
    from gamelab.sim import host
    return host


def finite(v):
    """`v`, or None for a non-finite float or a Lua `false` (a missing value)."""
    if v is False or (isinstance(v, float) and not math.isfinite(v)):
        return None
    return v


def _rows(lua, code, *args):
    """A Lua function's table result as Python (arrays as lists, tables as dicts), through `clientlua.call`."""
    (out,) = clientlua.call(lua, lua.eval(code), *args)
    return _host().to_py(out)


def hero_rows(lua):
    """Every `Unit` row of UnitType Hero with `Enable`, sorted by id: dicts with id, codename, name_src, title_src,
    desc_src, tag, job, rarity, damage_type, melee, max_quality, gallery, enable_time, subs."""
    hero_type = int(lua.globals().PB_ENUMS[".enumx.UnitType"].by.UnitType_Hero)
    raw = _rows(lua, _HEROES, lua.table_from(list(HERO_FIELDS)), hero_type)
    out = []
    for r in raw:
        out.append({"id": int(r["ID"]), "codename": r["Name"] or "", "name_src": r["DisplayName"] or "",
                    "title_src": r["DisplayTitle"] or "", "desc_src": r["Description"] or "", "tag": r["HeroTagID"] or None,
                    "job": r["UnitJob"] or None, "rarity": r["UnitRarity"] or None,
                    "damage_type": r["DamageType"] or None, "melee": bool(r["IsMelee"]),
                    "max_quality": int(r["MaxQuality"]), "gallery": bool(r["gallery"]),
                    "enable_time": r["enable_time"] or None, "subs": [int(s) for s in (r["subs"] or [])]})
    return out


def check_point(level, ep, quality, max_quality=None):
    """`ClientError` for a point the calculator does not take: level outside 1..800, EP outside 0..3000, quality
    below 1 or above `max_quality`."""
    if not 1 <= level <= LEVEL_MAX:
        raise clientlua.ClientError(f"level {level} outside 1..{LEVEL_MAX}")
    if not 0 <= ep <= EP_MAX:
        raise clientlua.ClientError(f"EP level {ep} outside 0..{EP_MAX}")
    if quality < 1 or (max_quality is not None and quality > max_quality):
        raise clientlua.ClientError(f"quality {quality} outside 1..{max_quality}")


def stat_grid(lua, tid, quality):
    """{"base", "keys", "rows"} for one (hero, quality): `POINTS` rows, each `[level, ep, power, power_base, value per
    key]`. `base` is {key: number or None}. `ClientError` for a quality the hero does not have or any logged error."""
    check_point(1, 0, quality)
    levels, eps = lua.table_from(list(LEVELS)), lua.table_from(list(EP_LEVELS))
    g = _rows(lua, _GRID, tid, quality, levels, eps, LEVEL_CAP)
    rows = [[finite(v) for v in r] for r in g["rows"]]
    keys = list(g["keys"]) if isinstance(g["keys"], list) else []
    base = g["base"] if isinstance(g["base"], dict) else {}
    return {"base": {k: finite(v) for k, v in sorted(base.items())}, "keys": keys, "rows": rows}


def flat_from_cap(lua, tid, quality):
    """True when the attributes at (level 300, EP 0) equal those at (level 800, EP 0)."""
    check_point(LEVEL_MAX, 0, quality)
    (ok,) = clientlua.call(lua, lua.eval(_FLAT), tid, quality, LEVEL_CAP, LEVEL_MAX)
    return bool(ok)


def calc(lua, tid, level, ep, quality, max_quality=None, rule=None):
    """{"attribs", "power", "power_base"} of one calculator call on a fresh hero table: the panel's
    `ed.calculateHeroAttributesAndGs`, or with `rule` (an attribute rule id) `ed.calculateHeroUnit(hero, rule)`, the
    same function the panel's wrapper calls."""
    check_point(level, ep, quality, max_quality)
    r = _rows(lua, _CALC, tid, level, ep, quality, rule)
    return {"attribs": r["attribs"], "power": finite(r["power"]), "power_base": finite(r["power_base"])}


ATTR_FIELDS = ("Tips", "Label", "Description", "SimpleTips")
ATTR_PLAIN = ("Decimal", "DisplayRule", "IsDisplay", "DisplayOrder")


SHOWN = ("en", "split", "plain")  # statuses whose text a page prints (hero_pages.SHOWN)


def _text(lua, text, src):
    """{"src", "en", "status"} of a source string. `T` runs through `clientlua.call` (a client error or a logged `E` line
    is a `ClientError`). For a shown status `en` is `names.Text`'s translation: the client's `T` reads the whole string
    and returns the Chinese source for a `;` list (status `split`), which must never be shown as English. A shown text
    that still holds a CJK character is stored as `miss`."""
    if not src:
        return {"src": "", "en": "", "status": "empty"}
    want, status = text.tr(src)
    (got,) = clientlua.call(lua, lua.eval("T"), "k", src)
    en = want if status in SHOWN else str(got)
    if status in SHOWN and names.CJK.search(en):
        status = "miss"
    return {"src": src, "en": en, "status": status}


def attr_rows(lua, text, keys=()):
    """One row per attribute key in `keys` (the calculator's) or in `UnitAttr`, sorted by key: key, has_row, the four
    text fields through `T` (each {"src", "en", "status"}), decimal, display_rule, is_display, display_order."""
    raw = {r["Name"]: r for r in _rows(lua, _ATTRS, lua.table_from(["Name", *ATTR_FIELDS, *ATTR_PLAIN]))}
    out = []
    for key in sorted(set(keys) | set(raw)):
        r = raw.get(key)
        row = {"key": key, "has_row": r is not None}
        for f in ATTR_FIELDS:
            row[f.lower()] = _text(lua, text, r[f] if r else "")
        for f, name in zip(ATTR_PLAIN, ("decimal", "display_rule", "is_display", "display_order")):
            v = r[f] if r else None
            row[name] = None if v is False else v
        out.append(row)
    return out


LABELS = (("faction", "UnitTag", "Tag"), ("job", "Job", "Name"), ("rarity", "UnitRarity", "Name"),
          ("quality", "UnitQualityLevel", "Quality"))


def label_rows(lua, text):
    """[{"kind", "id", "src", "en", "status"}] for the `DisplayName` of `UnitTag`, `Job`, `UnitRarity` and
    `UnitQualityLevel` (kinds faction, job, rarity, quality)."""
    out = []
    for kind, tbl, key in LABELS:
        for r in _rows(lua, _LABELS, tbl, key, "DisplayName"):
            out.append({"kind": kind, "id": int(r["id"]), **_text(lua, text, r["src"] or "")})
    return out


def battle_units(lua, play, strict=True):
    """Run `play()` with `HERO_PROBE` on; the units with a player key at the first tick, as dicts: tid, level,
    epLevel, quality, fixed_attribs, attribs, gs (None when `GetGs` failed). `probe.ProbeError` when `play` fails with
    anything but the sentinel, or (strict) returns with no tick. `lineup._play` swallows the sentinel and returns, so
    it is run with `strict=False`; the units must still have been recorded."""
    lua.execute(HERO_PROBE)
    g = lua.globals()
    g.HERO_PROBE_OUT = None
    g.HERO_PROBE_ON = True
    try:
        try:
            play()
        except Exception as e:
            if probe.SENTINEL not in str(e):
                raise probe.ProbeError(f"{type(e).__name__}: {str(e)[:200]}") from e
        else:
            if strict:
                raise probe.ProbeError("the battle ended with no tick")
    finally:
        g.HERO_PROBE_ON = False
    raw = _host().to_py(g.HERO_PROBE_OUT)
    if not isinstance(raw, list) or not raw:
        raise probe.ProbeError("no hero unit in the first tick")
    return [{"tid": u.get("tid"), "level": finite(u.get("level")), "epLevel": finite(u.get("epLevel")),
             "quality": finite(u.get("quality")),
             "fixed_attribs": {k: finite(v) for k, v in sorted((u.get("fixed_attribs") or {}).items())
                               } if isinstance(u.get("fixed_attribs"), dict) else {},
             "attribs": {k: finite(v) for k, v in sorted((u.get("attribs") or {}).items())
                         } if isinstance(u.get("attribs"), dict) else {},
             "gs": finite(u.get("gs"))} for u in raw]


def new_runtime():
    host = _host()
    lua = host.new_runtime()
    host.load(lua)
    return lua


# ---- the grid --------------------------------------------------------------------------------------------------

def grid_all(lua, heroes=None, log=None):
    """The grid for every hero and quality: (rows, expected, errors, flat, n_heroes). `rows` counts the stored rows,
    `expected` is heroes' qualities times `POINTS`, `flat` the heroes whose every quality is flat from level 300.
    `log(text)` gets each error."""
    heroes = hero_rows(lua) if heroes is None else heroes
    rows = expected = errors = flat = 0
    for h in heroes:
        is_flat = True
        for q in range(1, h["max_quality"] + 1):
            expected += POINTS
            try:
                g = stat_grid(lua, h["id"], q)
                rows += len(g["rows"])
                is_flat = flat_from_cap(lua, h["id"], q) and is_flat
            except clientlua.ClientError as e:
                errors += 1
                is_flat = False
                if log:
                    log(f"hero {h['id']} quality {q}: {str(e)[:200]}")
        flat += is_flat
    return rows, expected, errors, flat, len(heroes)


# ---- the comparisons -------------------------------------------------------------------------------------------

BUILDS = ((240, 0, 9), (300, 500, 13))  # level, EP level, the quality cap of the build


def spread(items, n):
    """`n` items spread over the list (the same rule as `probe._pairs`)."""
    n = min(n, len(items))
    return [items[i * len(items) // n] for i in range(n)]


def same_attribs(a, b):
    """True when two {key: number} dicts have the same keys and values."""
    return a == b


def compare_battles(heroes, rules, play_one, calculate):
    """(a): for each hero, build and rule, `play_one(tid, level, ep, quality, rule)` returns the hero's unit dict at the
    first tick and `calculate(tid, level, ep, quality, rule)` the calculator's result under that attribute rule.
    Returns {"total", "power_equal", "attrs_equal", "failures": [text]}; power is compared after rounding to an integer, attributes are reported only."""
    out = {"total": 0, "power_equal": 0, "attrs_equal": 0, "failures": []}
    for h in heroes:
        for level, ep, qcap in BUILDS:
            q = min(qcap, h["max_quality"])
            for r in rules:
                out["total"] += 1
                want = calculate(h["id"], level, ep, q, r["rule"])
                tag = f"hero {h['id']} level {level} EP {ep} quality {q} rule {r['rule']}"
                try:
                    unit = play_one(h["id"], level, ep, q, r)
                except Exception as e:
                    out["failures"].append(f"{tag}: {type(e).__name__}: {str(e)[:150]}")
                    continue
                got, exp = unit.get("gs"), want["power"]
                if got is not None and exp is not None and round(got) == round(exp):
                    out["power_equal"] += 1
                else:
                    out["failures"].append(f"{tag}: power {got} against {exp}")
                out["attrs_equal"] += same_attribs(unit.get("fixed_attribs"), want["attribs"])
    return out


def stored_picks(db, pack, scan=400):
    """[(battle_key, rule, [hero ids])] from the newest `scan` battles of `pack` (rows with a result), kept when they add
    a hero none of the earlier picks has; the heroes come from the `units` column."""
    import json
    rows = db.execute("SELECT battle_key, rule, units FROM battles WHERE pack_hash=? AND result IS NOT NULL "
                      "ORDER BY rowid DESC LIMIT ?", (pack, scan)).fetchall()
    seen, picks = set(), []
    for key, rule, units in rows:
        heroes = [u[1] for u in json.loads(units) if u[0] == "hero"]
        if set(heroes) - seen:
            seen.update(heroes)
            picks.append((key, rule, heroes))
    return picks


def season_compare(units, recorded, use_ep):
    """(equal tids, {tid: why} not equal, not compared tids) for one stored battle. `units`: `battle_units` result;
    `recorded`: {tid: the roster blob's epGs}. A hero is matched by tid (a subordinate has a player key too). A hero
    with `epGs` 0, no unit, or a rule without `UseEpGrowth` is not compared."""
    good, wrong, left = [], {}, []
    for tid, ep_gs in recorded.items():
        mine = [u for u in units if u["tid"] == tid]
        if not mine or not ep_gs or not use_ep:
            left.append(tid)
        elif mine[0]["gs"] is not None and round(mine[0]["gs"]) == ep_gs:
            good.append(tid)
        else:
            wrong[tid] = f"power {mine[0]['gs']} against epGs {ep_gs}"
    return good, wrong, left


def compare_stored(db, pack, scan=400):
    """(b): returns {"battles", "heroes", "equal", "not_compared", "failures"}. A hero counts as equal when every stored
    roster of it matches: `round(GetGs())` against `epGs`, compared when `epGs` is above 0 and the rule has `UseEpGrowth`."""
    from gamelab.paths import work_dir
    from tools import history, lineup
    from tools.modes import quiet
    from types import SimpleNamespace
    store = SimpleNamespace(db=db)
    picks = stored_picks(db, pack, scan)
    ok, bad, skipped = {}, {}, set()
    failures = []
    for key, rule, _ in picks:
        try:
            r = history.rebuild(store, key)
            with quiet():
                lineup._init(str(work_dir()), r["data"], r["team"], r["roster"], r["ults"])
                real = lineup._W["lua"]  # `_play` replaces it after the sentinel error
                use_ep = bool(real.eval(_USE_EP)(rule))
                units = battle_units(real, lambda: lineup._play(r["task"]), strict=False)
            msg_cls = lineup._W["hero"]
            recorded = {tid: msg_cls.FromString(blob).epGs for tid, blob in r["roster"].items()}
            good, wrong, left = season_compare(units, recorded, use_ep)
            for t in good:
                ok[t] = ok.get(t, 0) + 1
            for t, text in wrong.items():
                bad[t] = bad.get(t, 0) + 1
                failures.append(f"battle {key[:12]} hero {t}: {text}")
            skipped.update(left)
        except Exception as e:
            failures.append(f"battle {key[:12]}: {type(e).__name__}: {str(e)[:150]}")
    compared = set(ok) | set(bad)
    return {"battles": len(picks), "heroes": len(compared), "equal": len(set(ok) - set(bad)),
            "not_compared": len(skipped - compared), "failures": failures}


def _one_hero(state):
    """`play_one` for (a): a synthetic one-hero battle on the rule's lowest stage group, as `probe.enemies` builds it."""
    host = _host()

    def play_one(tid, level, ep, quality, rule):
        if state.get("lua") is None:
            state["lua"] = new_runtime()
        lua = state["lua"]
        try:
            msg = host.stage(lua, rule["group"], [{"tid": tid, "level": level, "epLevel": ep, "quality": quality}],
                             seed=1, slots=[7])
        except ValueError as e:
            raise probe.ProbeError(str(e)) from e
        msg["data"]["attrRuleID"] = rule["rule"]
        try:
            units = battle_units(lua, lambda: host.run(lua, msg, ults="backstage"))
        except probe.ProbeError:
            state["lua"] = None  # after a non-sentinel error the runtime is replaced
            raise
        mine = [u for u in units if u["tid"] == tid]
        if not mine:
            raise probe.ProbeError(f"no unit with tid {tid} in the first tick")
        return mine[0]
    return play_one


def compare(n):
    """Run (a) and (b), print the lines; the exit code (0 when every compared power is equal)."""
    from tools import history, lineup
    from tools.modes import quiet
    calc_lua = new_runtime()
    heroes = hero_rows(calc_lua)
    picked = spread(heroes, n)
    (rules,) = clientlua.call(calc_lua, calc_lua.eval(_RULES))
    rules = _host().to_py(rules)
    state = {}
    with quiet():
        a = compare_battles(picked, rules, _one_hero(state),
                            lambda t, lv, ep, q, rule: calc(calc_lua, t, lv, ep, q, rule=rule))
    print(f"power: battle equals calculator for {a['power_equal']} of {a['total']} "
          f"({len(picked)} heroes, {len(BUILDS)} builds, {len(rules)} attribute rules)")
    print(f"start attributes: battle equals calculator for {a['attrs_equal']} of {a['total']} (reported only)")
    for f in a["failures"][:20]:
        print(f"  {f}")
    code = 0 if a["power_equal"] == a["total"] else 1
    path = history.history_dir(cli=True) / "battles.db"
    if not path.is_file():
        print("no history store: season power not compared")
        return code
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        b = compare_stored(db, lineup.pack_hash())
    finally:
        db.close()
    print(f"season power: engine equals the roster's recorded value for {b['equal']} of {b['heroes']} heroes "
          f"({b['battles']} battles, not compared {b['not_compared']})")
    for f in b["failures"][:20]:
        print(f"  {f}")
    return code if b["equal"] == b["heroes"] and not b["failures"] else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gamelab.web.heroes", description="Hero stat grid and comparisons with the engine")
    ap.add_argument("--grid", action="store_true", help="run the grid for every hero without storing it")
    ap.add_argument("--compare", type=int, metavar="N", help="compare N heroes with one-hero battles and stored battles")
    args = ap.parse_args(argv)
    if args.grid == (args.compare is not None):
        ap.error("give exactly one of --grid and --compare")
    if args.grid:
        lua = new_runtime()
        rows, expected, errors, flat, n = grid_all(lua, log=lambda t: print(f"  {t}"))
        print(f"hero stat grid: {rows} of {expected} rows (errors {errors}); flat from level 300: {flat} of {n} heroes")
        return 0 if rows == expected and not errors and flat == n else 1
    if args.compare < 1:
        ap.error("--compare must be at least 1")
    return compare(args.compare)


if __name__ == "__main__":
    sys.exit(main())
