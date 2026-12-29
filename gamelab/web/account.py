"""The account view (WEB-2 step 9): each hero of the account's roster probed alone under one attribute rule.

Why: the hero pages show the client's stat grid for a hero in the abstract; the roster view shows what the engine builds
for the heroes the account owns: level, season (EP) level and quality from the login, the account's equipment, camp
talents, camp pets, magic talents and artifacts from the same parts a stage battle carries (`tools.lineup.ACCOUNT_PARTS`),
at the first tick of a one-hero battle under rule R (the engine's `fixed_attribs` and `attribs`, and `GetGs()`).

Where the roster comes from (READ IN CODE tools/lineup.py `read_account`, `play_account`): the newest login reply
(`cs_common.Dn_User` with heroes) among the capture folders given, and a stage battle template (`startBattleRound`) of the
same uid; the player-wide parts come from the login when its server time is later than the template's. Both times are in
the stored meta. The battle is `host.stage` on the lowest stage of the rule in the cache's `stages` table, as
`gamelab.web.probe.enemies` builds it, with `heroes.HERO_PROBE` recording the unit at the first tick.

Compared with the login (the client's own number): the roster hero's `epGs` against `round(GetGs())`, only for a rule with
`UseEpGrowth` and a hero whose `epGs` is above 0 (as `heroes.season_compare`). A subordinate of a hero carries a player key
too, so the unit is matched by tid.

Version 2 (WEB-10): a row's `level`, `epLevel` and `quality` are the login's own (the roster hero's), because the engine
plays a unit at other values where the rule says so: under a rule without season growth (rule 5) the unit's season level is
0 (MEASURED, 1 run). The unit's values go into `played`, so the page can say where
they differ. The same command stores every login of the account in meta key `account_levels` (`gamelab.web.levels.doc`,
no uid) in the one transaction with the rows: the board reads the levels each saved team was simulated with from it.

The cache holds account data: it lives in the work folder's `web/site.db` and never in the repository. Output and error
text carry counts only: no uid, name or hero id. `lupa` and the host are imported only by the functions that play battles;
the server never calls them.
"""
import datetime
import json
import re
import sqlite3

ACCOUNT_VERSION = 2
PART_NAMES = ("curAvatarSet", "jobEquips", "epJobEquips", "campTalents", "campPets", "magicTalents", "fairies")


class AccountError(Exception):
    """A usage error: the message says what to do. The cache is not changed."""


def read_rows(db):
    """`(state, rows, meta)` of the cache's account rows. `rows` is `{hero: row dict}`, `meta` the `account_*` keys.
    `state` is `none` (no `account` table, as in a file of version 5 or older that serve and check do not upgrade, or no
    rows), `old` (rows whose `account_version` is not the one this code reads: missing, lower or higher; no rows returned)
    or `ok`."""
    try:
        rows = {r[0]: json.loads(r[1]) for r in db.execute("SELECT hero, json FROM account ORDER BY hero")}
    except sqlite3.OperationalError:
        rows = {}
    meta = {k: v for k, v in db.execute("SELECT key, value FROM meta WHERE key LIKE 'account_%'")}
    if not rows:
        return "none", {}, meta
    if meta.get("account_version") != str(ACCOUNT_VERSION):
        return "old", {}, meta
    return "ok", rows, meta


def lowest_stage(db, rule):
    """(stage, group) of the lowest stage of attribute rule `rule` in the cache's `stages` table; AccountError when none."""
    row = db.execute("SELECT stage, grp FROM stages WHERE rule=? ORDER BY stage LIMIT 1", (rule,)).fetchone()
    if row is None:
        raise AccountError(f"no stage in the cache has attribute rule {rule}: pick another --rule, or build the stages part "
                           "(`.venv/bin/python -m tools.web build --part stages`)")
    return row


def read_error(e):
    """A fixed message for a ValueError of `tools.lineup.read_account` (its text carries uids, which must not be echoed)."""
    text = str(e)
    m = re.search(r"uids seen: \[([^\]]*)\]", text)
    if "no login of uid" in text:
        n = len([x for x in (m.group(1).split(",") if m else []) if x.strip()])
        return f"no login of the requested uid in the captures ({n} uids seen)"
    if "no login reply" in text:
        return "no login reply (Dn_User) in the captures"
    return "the captures or --account-from could not be read as an account"


def clean(text):
    """An error text without numbers (hero ids and levels), cut to 100 characters: what the counts are keyed on."""
    return re.sub(r"\d+", "N", str(text))[:100]


def hero_doc(hero, unit, use_ep):
    """The stored row of one hero. `hero`: the roster hero as a dict (tid, gs, epGs, ...); `unit`: `heroes.battle_units`'
    entry. `equal` is None when it is not compared (rule without `UseEpGrowth`, or `epGs` 0), else whether
    `round(unit gs)` equals `epGs`. `level`, `epLevel` and `quality` are the login's; `played` holds the unit's.

    `boundary`: the two whole numbers differ by exactly one. The engine's is the result of a ceil (READ IN CODE, below)
    and the login's by all signs too (ASSUMED), so the hero agrees with the login to its last digit: off by one, no miss. No limit
    on the distance: how the server reaches its number is not known. `gap` keeps that distance: from the value before the ceil to the whole number that lies between the two (None
    when nothing is off by one, or no such value was recorded)."""
    gs = unit.get("gs")
    ep_gs = hero.get("epGs") or 0
    equal = (gs is not None and round(gs) == ep_gs) if use_ep and ep_gs else None
    pre = unit.get("pre_ceil")
    boundary = equal is False and gs is not None and abs(round(gs) - ep_gs) == 1
    # one value before the ceil lies at or under the smaller of the two whole numbers, the other just over it
    gap = abs(pre - min(round(gs), ep_gs)) if boundary and pre is not None else None
    return {"hero": hero["tid"], "level": hero.get("level"), "epLevel": hero.get("epLevel"), "quality": hero.get("quality"),
            "played": {"level": unit.get("level"), "epLevel": unit.get("epLevel"), "quality": unit.get("quality")},
            "fixed_attribs": unit.get("fixed_attribs") or {}, "attribs": unit.get("attribs") or {}, "power": gs,
            "epGs": ep_gs, "gs": hero.get("gs") or 0, "equal": equal, "pre_ceil": pre, "boundary": boundary, "gap": gap}


def measure(heroes, play, reset):
    """([doc dicts], {error text: n}). `play(hero)` returns the hero's unit dict; on any exception `reset()` makes a fresh
    runtime and the hero is tried once more; a second failure is counted by its (number-free) text and the hero left out."""
    docs, errors = [], {}
    for h in heroes:
        for attempt in (1, 2):
            try:
                docs.append((h, play(h)))
                break
            except Exception as e:  # the engine or the client's Lua raised: a fresh runtime, then count it
                reset()
                if attempt == 2:
                    text = clean(f"{type(e).__name__}: {e}")
                    errors[text] = errors.get(text, 0) + 1
    return docs, errors


def other_misses(docs):
    """The compared heroes that differ from the login by two or more (or have no value)."""
    return sum(1 for d in docs if d["equal"] is False and not d["boundary"])


def levels_line(docs):
    """How many heroes the engine played at the login's level, season level and quality (equal: both values are not None
    and equal)."""
    def same(d, key):
        a, b = d.get(key), (d.get("played") or {}).get(key)
        return a is not None and a == b
    n = [sum(1 for d in docs if same(d, k)) for k in ("level", "epLevel", "quality")]
    m = len(docs)
    return f"levels: the engine played the login's level for {n[0]} of {m} heroes, season level {n[1]} of {m}, quality {n[2]} of {m}"


def summary(docs, use_ep, rule, n_heroes, errors):
    """The output lines (counts only)."""
    out = [f"account heroes: {len(docs)} of {n_heroes} probed (errors {sum(errors.values())})"]
    if not use_ep:
        out.append(f"season power: not compared: rule {rule} has no UseEpGrowth")
        out.append(levels_line(docs))
        return out
    compared = [d for d in docs if d["equal"] is not None]
    equal = sum(1 for d in compared if d["equal"])
    gaps = [d["gap"] for d in docs if d["gap"] is not None]
    far = f" (largest distance to the whole number between: {max(gaps):.3g} units)" if gaps else ""
    line = (f"season power: engine equals the login's for {equal} of {len(compared)}; off by one "
            f"{sum(1 for d in docs if d['boundary'])}{far}; other misses {other_misses(docs)}")
    if len(compared) < len(docs):
        line += f" (not compared {len(docs) - len(compared)}: no recorded season power)"
    out.append(line)
    out.append(levels_line(docs))
    return out


def hero_levels(hero):
    """The `gamelab.web.levels` record of a login's hero (a `msg.Hero` object): every name of `levels.FIELDS`, read from
    the protobuf attributes (integers, `bool` flags, a list of charms)."""
    from gamelab.web import levels
    return {n: (list(map(int, getattr(hero, n))) if n in levels.LISTS else bool(getattr(hero, n)) if n in levels.FLAGS
                else int(getattr(hero, n))) for n in levels.FIELDS}


def account_logins(scanned, extra, uid):
    """`[(ms, folder name, {tid: record})]` of the account's logins (`uid`) in oldest-first read order. `scanned` and
    `extra` are the `logins` of `tools.lineup.scan_captures` for the capture folders and the account folders: rows
    `(ms, n, dir, Dn_User)`. As `tools.lineup.read_account` ranks them, the account folders' read order continues after
    the captures' (`n` offset), so equal server times rank them newer. Another uid's logins are left out."""
    n0 = max([r[1] for r in scanned], default=0)
    rows = list(scanned) + [(ms, n0 + n, d, u) for ms, n, d, u in extra]
    out = []
    for ms, _n, d, user in sorted(rows, key=lambda r: (r[0], r[1])):
        if user.uid == uid:
            out.append((ms, str(d).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1], {h.tid: hero_levels(h) for h in user.heroes}))
    return out


def store_rows(db, docs, meta):
    """Replace the `account` rows and the `account_*` meta in one transaction (the old rows stay if anything raises)."""
    import json
    from gamelab.web import store
    with db:
        db.execute("DELETE FROM account")
        db.executemany("INSERT INTO account VALUES (?, ?)", [(d["hero"], json.dumps(d)) for d in docs])
        store.set_meta(db, **meta)


def meta_of(rule, use_ep, login_ms, template_ms, state, pack, engine, name=None):
    """The `account_*` meta. `account_parts_from` follows `tools.lineup.play_account` (mode newest): the player-wide parts
    come from the login only when its server time is later than the template's."""
    return {"account_name": name or "", "account_template_ms": template_ms,
            "account_parts_from": "login" if (login_ms or 0) > (template_ms or 0) else "template",
            "account_version": ACCOUNT_VERSION, "account_rule": rule, "account_use_ep": int(bool(use_ep)),
            "account_login_ms": login_ms, "account_state": state, "account_pack": pack, "account_engine": engine,
            "account_built_at": datetime.datetime.now(datetime.timezone.utc).isoformat()}


# ---- the machine part: the host and lupa are imported here only ------------------------------------------------------
# `GetGs` before its `math.ceil` can lie a hair under an integer while the login's value is the next one. The game's Lua keeps `math.ceil` in a local at load, so the
# wrapper goes in before `host.load`. A second `Tick` wrapper (outside `heroes.HERO_PROBE`'s) recomputes each hero's `GetGs`
# with the argument of the last ceil recorded, then puts the cached values back. `gamelab.sim` is not edited.
CEIL_WRAP = """
if CEIL_ORIG == nil then
  CEIL_ORIG = math.ceil
  CEIL_REC = false
  math.ceil = function(x) if CEIL_REC then CEIL_LAST = x end return CEIL_ORIG(x) end
end
"""
PRE_PROBE = """
if PRE_INSTALLED == nil then
  PRE_INSTALLED = true
  PRECEIL = {}
  local tick = ed.BattleEngine.Tick
  ed.BattleEngine.Tick = function(self, ...)
    if HERO_PROBE_ON then
      PRECEIL = {}
      for _, u in ipairs(self.unit_list) do
        local key = u.unitKey
        if key ~= nil and key.player ~= nil and PRECEIL[u.tid] == nil then
          local g, gb = u._gs, u._gs_base
          u._gs = nil
          u._gs_base = nil
          CEIL_REC = true
          CEIL_LAST = nil
          local ok = pcall(function() return u:GetGs() end)
          CEIL_REC = false
          if ok and CEIL_LAST ~= nil then PRECEIL[u.tid] = CEIL_LAST end
          u._gs = g
          u._gs_base = gb
        end
      end
    end
    return tick(self, ...)
  end
end
"""
_PRE_OF = "function(tid) local v = PRECEIL and PRECEIL[tid]; if v == nil then return false end return v end"


def new_runtime():
    """A runtime with `math.ceil` wrapped before the game's code is loaded."""
    from gamelab.sim import host
    lua = host.new_runtime()
    lua.execute(CEIL_WRAP)
    host.load(lua)
    return lua


def make_play(group, rule, uid, parts, state=None):
    """(play, reset): `play(hero dict in lua_shape)` runs a one-hero battle of `group` under `rule` with the account's
    `parts` and returns the hero's unit at the first tick (matched by tid); `reset()` drops the runtime."""
    from gamelab.sim import host
    from gamelab.web import heroes, probe
    state = {} if state is None else state

    def play(hero):
        if state.get("lua") is None:
            state["lua"] = new_runtime()
        lua = state["lua"]
        lua.execute(heroes.HERO_PROBE)  # first, so that `PRE_PROBE`'s Tick wrapper sits outside it
        lua.execute(PRE_PROBE)
        try:
            msg = host.stage(lua, group, [hero], seed=1, slots=[7], uid=uid, **parts)
        except ValueError as e:
            raise probe.ProbeError(str(e)) from e
        msg["data"]["attrRuleID"] = rule
        units = heroes.battle_units(lua, lambda: host.run(lua, msg, ults="backstage"))
        mine = [u for u in units if u["tid"] == hero["tid"]]
        if not mine:
            raise probe.ProbeError("no unit of the hero in the first tick")
        pre = lua.eval(_PRE_OF)(hero["tid"])
        mine[0]["pre_ceil"] = None if pre is False else float(pre)
        return mine[0]

    def reset():
        state["lua"] = None
    return play, reset


def use_ep_map(rules):
    """`{rule: bool}`: the client's `UseEpGrowth` of each attribute rule, read in one runtime."""
    from gamelab.web import heroes
    lua = heroes.new_runtime()
    use = lua.eval(heroes._USE_EP)
    return {r: bool(use(r)) for r in rules}
