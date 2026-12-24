"""The enemy lineup of a stage, read from the game's own engine at its first tick (WEB-1 step 4).

Why: the lineup a stage shows is what the engine builds from `BattleGroup`, the monster waves and the attribute rule,
not something to rebuild from config tables in Python. A synthetic one-hero battle against the stage's own waves
(`host.stage`) is built, `BattleEngine.Tick` is wrapped so that the first tick records every unit of `self.unit_list`
and raises the sentinel `HOST_PROBE_STOP`; the host reports it as a Lua error, which is the expected end here.

Evidence (MEASURED, hot-update pack): the lineup equals the real stored
battle's (tid, cell, level, HP, 88 numeric attributes, suppression coefficient, influence ID) for 42 of 42 sampled
(group, rule) pairs; every stage has one field and one monster wave; a runtime is reused after the sentinel and equals
a fresh one in 7 of 7. READ IN CODE (decompiled hot-update game_module1: `battleStart_hexgonPosition` is set at 130943;
its fields are `x`, `y`). `python -m gamelab.web.probe --compare N` repeats the comparison against stored battles.

A battle that ends with no tick, or fails with any other error, raises `ProbeError`: the caller needs a new runtime.
`gamelab.sim` is not edited; lupa and the host are imported lazily.
"""
import argparse
import math
import sqlite3
import sys

SENTINEL = "HOST_PROBE_STOP"

PROBE = """
if PROBE_ORIG_TICK == nil then
  PROBE_ORIG_TICK = ed.BattleEngine.Tick
  PROBE_ON = false
  ed.BattleEngine.Tick = function(self, ...)
    if not PROBE_ON then return PROBE_ORIG_TICK(self, ...) end
    local out = {}
    for _, u in ipairs(self.unit_list) do
      local p = u.battleStart_hexgonPosition or u.hexgonPosition or {}
      local pos = u.position or {}
      local a = {}
      for k, v in pairs(u.attribs or {}) do if type(v) == 'number' then a[k] = v end end
      local key = u.unitKey
      out[#out + 1] = {tid = u.tid, level = u.level, hp = u.hp, camp = u.camp,
                       player = (key ~= nil and key.player ~= nil) or false, summoned = u.is_summoned and true or false,
                       cx = p.x, cy = p.y, wx = pos[1], wy = pos[2], attribs = a,
                       suppress = u.modeLevelSuppressCoef, influence = u.influenceID}
    end
    PROBE_OUT = out
    error('HOST_PROBE_STOP', 0)
  end
end
"""


class ProbeError(Exception):
    """The probe battle gave no lineup; the runtime must be replaced."""


def _host():
    from gamelab.sim import host
    return host


def _cells(lua, group):
    from tools import lineup
    return lineup.group_cells(lua, group)


def install(lua):
    """Wrap `ed.BattleEngine.Tick` in `lua` (a runtime after `host.load`); safe to call again."""
    lua.execute(PROBE)


def _num(v):
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _units(lua):
    """The units the probe recorded, as plain dicts (non-finite numbers as None), in engine order."""
    raw = _host().to_py(lua.globals().PROBE_OUT)
    if not isinstance(raw, list) or not raw:
        raise ProbeError("the probe recorded no units")
    out = []
    for u in raw:
        cell = [u.get("cx"), u.get("cy")]
        out.append({"tid": u.get("tid"), "level": _num(u.get("level")), "hp": _num(u.get("hp")), "camp": u.get("camp"),
                    "player": bool(u.get("player")), "summoned": bool(u.get("summoned")), "cell": cell,
                    "pos": [_num(u.get("wx")), _num(u.get("wy"))],
                    "attribs": {k: _num(v) for k, v in sorted((u.get("attribs") or {}).items())},
                    "suppress": _num(u.get("suppress")), "influence": u.get("influence")})
    return out


def split(units):
    """(hero units, enemy units): a hero has a player key; an enemy is a not-summoned unit whose camp differs from the
    heroes'. ProbeError when no unit has a player key."""
    heroes = [u for u in units if u["player"]]
    if not heroes:
        raise ProbeError("no hero unit in the first tick")
    camp = heroes[0]["camp"]
    enemies = [{k: v for k, v in u.items() if k not in ("camp", "player", "summoned")}
               for u in units if u["camp"] != camp and not u["summoned"]]
    return heroes, enemies


def run_probe(lua, play):
    """Set the probe on, call `play()`, expect the sentinel; returns the recorded units. PROBE_ON is cleared in
    `finally`. ProbeError when `play` returns (no tick) or raises anything but the sentinel."""
    g = lua.globals()
    g.PROBE_OUT = None
    g.PROBE_ON = True
    try:
        try:
            play()
        except Exception as e:
            if SENTINEL not in str(e):
                raise ProbeError(f"{type(e).__name__}: {str(e)[:200]}") from e
        else:
            raise ProbeError("the battle ended with no tick")
    finally:
        g.PROBE_ON = False
    return _units(lua)


def enemies(lua, group, rule, slot=7):
    """{"units": [enemy dicts], "squares": {slot: [x, y]}, "hero_cell_ok": bool} for BattleGroup `group` under attribute
    rule `rule`. The hero is a synthetic level-100 unit on square `slot`; `hero_cell_ok` says it stands on the map's
    square for that slot. ProbeError for a group with more than one field, an unknown group, or any failed battle."""
    host = _host()
    try:
        msg = host.stage(lua, group, [{"tid": 1, "level": 100, "quality": 4}], seed=1, slots=[slot])
    except ValueError as e:
        raise ProbeError(str(e)) from e
    msg["data"]["attrRuleID"] = rule
    units = run_probe(lua, lambda: host.run(lua, msg, ults="backstage"))
    heroes, foes = split(units)
    square = list(_cells(lua, group)[slot])
    return {"units": foes, "squares": {slot: square},
            "hero_cell_ok": any(h["cell"] == square for h in heroes)}


def _key(u):
    return (u["cell"][0], u["cell"][1], u["tid"])


def _diff(a, b):
    """Why two enemy lists differ, '' when equal (units matched by cell and tid)."""
    if len(a) != len(b):
        return f"{len(a)} units against {len(b)}"
    for x, y in zip(sorted(a, key=_key), sorted(b, key=_key)):
        if x != y:
            bad = sorted(k for k in x if x[k] != y.get(k))
            return f"tid {x['tid']} differs in {', '.join(bad)}"
    return ""


def _pairs(db, pack, n):
    rows = db.execute("SELECT grp, rule, MIN(battle_key) FROM battles WHERE pack_hash=? AND result IS NOT NULL "
                      "GROUP BY grp, rule ORDER BY grp, rule", (pack,)).fetchall()
    n = min(n, len(rows))
    return [rows[i * len(rows) // n] for i in range(n)]


def compare(n):
    """Compare the synthetic probe with one stored battle for each of `n` (group, rule) pairs spread over this pack's
    rows of the history store. A pair whose stored battle was played on a multi-field group (a `--battle-field` run) is skipped,
    not failed: `host.stage` refuses such groups. Returns (pairs, equal, hero_ok, failures[(group, rule, text)], skipped)."""
    from types import SimpleNamespace
    from gamelab.paths import work_dir
    from tools import history, lineup
    from tools.modes import quiet
    path = history.history_dir(cli=True) / "battles.db"
    if not path.is_file():
        raise SystemExit(f"no history store at {path}")
    host = _host()
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    pack = lineup.pack_hash()
    picks = _pairs(db, pack, n)
    store = SimpleNamespace(db=db)
    syn = None
    equal = hero_ok = 0
    failures = []
    skipped = 0
    for grp, rule, key in picks:
        try:
            r = history.rebuild(store, key)
            if syn is None:
                syn = host.new_runtime()
                host.load(syn)
                install(syn)
            if r["team"].get("field") or lineup.group_info(syn, grp)[1] > 1:
                skipped += 1
                continue
            with quiet():
                lineup._init(str(work_dir()), r["data"], r["team"], r["roster"], r["ults"])
                real = lineup._W["lua"]  # `_play` replaces it after the sentinel error
                install(real)
                real.globals().PROBE_OUT = None
                real.globals().PROBE_ON = True
                try:
                    lineup._play(r["task"])
                finally:
                    real.globals().PROBE_ON = False
            _, stored = split(_units(real))
            with quiet():
                got = enemies(syn, grp, rule)
        except Exception as e:
            syn = None
            failures.append((grp, rule, f"{type(e).__name__}: {str(e)[:150]}"))
            continue
        why = _diff(stored, got["units"])
        equal += not why
        hero_ok += got["hero_cell_ok"]
        if why:
            failures.append((grp, rule, why))
        if not got["hero_cell_ok"]:
            failures.append((grp, rule, "hero not on its map square"))
    db.close()
    return len(picks), equal, hero_ok, failures, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gamelab.web.probe", description="Compare the engine probe with stored battles")
    ap.add_argument("--compare", type=int, metavar="N", required=True, help="N (group, rule) pairs of the history store")
    args = ap.parse_args(argv)
    if args.compare < 1:
        ap.error("--compare must be at least 1")
    total, equal, hero_ok, failures, skipped = compare(args.compare)
    total -= skipped  # a multi-field pair is not compared, so it is not a failure
    print(f"enemy lineup equals the stored battle's: {equal} of {total}")
    print(f"hero stands on its map square: {hero_ok} of {total}")
    print(f"skipped (multi-field): {skipped}")
    for g, r, why in failures:
        print(f"  group {g} rule {r}: {why}")
    return 0 if equal == total and hero_ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
