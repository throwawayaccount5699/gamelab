"""Check gamelab.sim.rules_time against the game's own engine: every Unit:UpdateSkill call, and the tick length.

Why: a cooldown formula is only as good as the number of real calls it reproduces (AGENTS.md section 5). RECORDER
wraps the default `ed.Unit.UpdateSkill` (a hero class that overrides it never reaches the wrapper) and records the
tick's dt, the unit's HAST and ATKHAST, whether its last skill was basic, its global cooldown before and after, and
the drain each of its skills' `Update` received. The global cooldown is read right after its drain (at the first
skill Update), since a skill that casts during the call sets a new one. Each call is replayed through rules_time and compared bit for bit.
Every battle's length must also be a whole number of ticks.

    .venv/bin/python -m tools.check_cooldowns [--every 20] [--seeds 2] [--influence max|N]

`--influence` forces `BtData.influenceID` (a `RedInfluenceParam` row; `max` is the table's largest key) on every
battle, since no recorded battle carries the value (LD-15: 0 of 70 captured battles, 0 of 1,838 records) and the
influence branch of `Skill:Start` would otherwise never run. Without it, the output is unchanged.

Needs WORK/igame (tools.decode_pkg). Nothing is written.
"""
import argparse
import sys
from collections import Counter

from gamelab.sim import host, rules_time
from gamelab.sim.rng import battle_seeds
from tools import check_hits

RECORDER = r"""
CD_CALLS = {}
local U, S = ed.Unit, ed.Skill
local SKILL_DRAINS, FRAME, UNIT = nil, nil, nil
local su = S.Update
S.Update = function(self, dt_action, drain, ...)
  if SKILL_DRAINS then SKILL_DRAINS[#SKILL_DRAINS + 1] = {basic = self:IsBasicSkill() and true or false, drain = drain} end
  -- the global cooldown right after its drain: UpdateSkill drains it before any skill updates, and a skill that
  -- casts during its Update sets a new one
  if FRAME and FRAME.gcd_mid == nil then FRAME.gcd_mid = UNIT.global_cd end
  return su(self, dt_action, drain, ...)
end
CD_EVENTS = {}
local function infl(u)
  local id = u and u.influenceID
  if not id or id <= 0 then return false end
  local row = ed.getDataTable('RedInfluenceParam')[id] or {}
  return {[30] = row[30] and row[30].Value or 0, [31] = row[31] and row[31].Value or 0}
end
local start, reset, finish = S.Start, S.Reset, S.Finish
S.Start = function(self, ...)
  local c = self.caster
  local fr = {event = 'start', cd = self.info.CD, player = c.camp == ed.BattleCamp.player,
              basic = self:IsBasicSkill() and true or false, ticks = ed.BattleEngine.ticks, influence = infl(c)}
  local r = table.pack(start(self, ...))
  fr.after = self.cd_remaining
  if #CD_EVENTS < 200000 then CD_EVENTS[#CD_EVENTS + 1] = fr end
  return table.unpack(r, 1, r.n)
end
S.Reset = function(self, ...)
  local r = table.pack(reset(self, ...))
  if #CD_EVENTS < 200000 then CD_EVENTS[#CD_EVENTS + 1] = {event = 'reset', init = self.info.InitCD or false, after = self.cd_remaining} end
  return table.unpack(r, 1, r.n)
end
S.Finish = function(self, ...)
  local c = self.caster
  local fr = {event = 'finish', before = self.cd_remaining,
              pve_manual = (ed.BattleEngine:IsUsePVEBattleLogic(c) and c.manualSkill == self) and true or false}
  local r = table.pack(finish(self, ...))
  fr.after = self.cd_remaining
  if #CD_EVENTS < 200000 then CD_EVENTS[#CD_EVENTS + 1] = fr end
  return table.unpack(r, 1, r.n)
end
local us = U.UpdateSkill
U.UpdateSkill = function(self, dt, ...)
  local fr = {dt = dt, HAST = self.attribs.HAST, ATKHAST = self.attribs.ATKHAST,
              last_basic = self.lastSkillIsBasic and true or false, gcd_before = self.global_cd, skills = {}}
  local outer, of, ou = SKILL_DRAINS, FRAME, UNIT
  SKILL_DRAINS, FRAME, UNIT = fr.skills, fr, self
  local r = table.pack(us(self, dt, ...))
  SKILL_DRAINS, FRAME, UNIT = outer, of, ou
  fr.gcd_after = self.global_cd
  if fr.gcd_mid == nil then fr.gcd_mid = fr.gcd_after end  -- no skills: nothing could reset it
  if #CD_CALLS < 200000 then CD_CALLS[#CD_CALLS + 1] = fr end
  return table.unpack(r, 1, r.n)
end
"""


def runtime():
    lua = host.new_runtime()
    host.load(lua)
    lua.execute(RECORDER)
    return lua


def replay(c):
    """One recorded UpdateSkill call -> "match" or "differ: ..." (global cooldown and each skill's drain)."""
    attribs = {"HAST": c.get("HAST"), "ATKHAST": c.get("ATKHAST")}
    gcd, basic, other = rules_time.cooldown_drain(c["dt"], attribs, c["last_basic"])
    want_gcd = c["gcd_before"] - gcd
    if want_gcd != c["gcd_mid"]:
        return f"differ: global cooldown {want_gcd!r}, engine {c['gcd_mid']!r}"
    for s in c.get("skills") or []:
        want = basic if s["basic"] else other
        if want != s["drain"]:
            return f"differ: {'basic' if s['basic'] else 'other'} skill drain {want!r}, engine {s['drain']!r}"
    return "match"


def replay_event(e):
    """One recorded Skill Start / Reset / Finish -> "match" or "differ: ..."."""
    if e["event"] == "reset":
        want = rules_time.init_cd({"InitCD": e.get("init") or 0})
    elif e["event"] == "start":
        inf = e.get("influence") or None
        if isinstance(inf, list):  # to_py turns {[30]=..,[31]=..} into a dict; guard a list form
            inf = None
        want = rules_time.cast_cd(e["cd"], e["player"], e["basic"], e["ticks"], inf)
    else:
        want = rules_time.finish_cd(e["before"], e["pve_manual"])
    return "match" if want == e["after"] else f"differ: {e['event']} {want!r}, engine {e['after']!r}"


def influence_id(text):
    """argparse type: "max" or a positive integer."""
    if text == "max":
        return text
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n <= 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not 'max' or a positive integer")
    return n


def with_influence(msg, row_id):
    """Set `influenceID` on the BtMsg `host.stage` returns (a dict in lua shape: `msg["data"]` is the BtData) and
    return the same object."""
    msg["data"]["influenceID"] = row_id
    return msg


def max_influence(lua):
    """The largest key of `RedInfluenceParam` in the runtime, None when the table is missing or empty."""
    return lua.eval("""function()
      local t = ed.getDataTable('RedInfluenceParam')
      local m = nil
      for k in pairs(t or {}) do if m == nil or k > m then m = k end end
      return m
    end""")()


def has_influence_row(lua, row_id):
    """True when `RedInfluenceParam` has the row `row_id` in the runtime."""
    return bool(lua.eval("""function(id)
      local t = ed.getDataTable('RedInfluenceParam')
      return t ~= nil and t[id] ~= nil
    end""")(row_id))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--seeds", type=int, default=2)
    ap.add_argument("--influence", type=influence_id, help="force this RedInfluenceParam row (or 'max') on every battle")
    a = ap.parse_args(argv)
    lua = runtime()
    row = a.influence
    if row == "max":
        row = max_influence(lua)
        if row is None:
            print("--influence max: RedInfluenceParam is missing or empty in the runtime", file=sys.stderr)
            return 1
    elif row is not None and not has_influence_row(lua, row):
        print(f"--influence: row {row} is not in RedInfluenceParam", file=sys.stderr)
        return 1
    if row is not None:
        print("influenceID forced on every battle (--influence)")
    gids = check_hits.groups(lua, a.every)
    teams = [[{"tid": t, "level": 100, "quality": 4} for t in range(lo, lo + 5)] for lo in (1, 6, 11)]
    count, first, ticks, n, failed, skills, events = Counter(), {}, Counter(), 0, 0, Counter(), Counter()
    for team in teams:
        for g in gids:
            for seed in battle_seeds(a.seeds):
                lua.globals().CD_CALLS = lua.table()
                lua.globals().CD_EVENTS = lua.table()
                try:
                    msg = host.stage(lua, g, team, seed=seed)
                    out = host.run(lua, msg if row is None else with_influence(msg, row))
                except (RuntimeError, ValueError):
                    failed += 1
                    lua = runtime()
                    continue
                n += 1
                ms = sum(r.get("battleMs") or 0 for r in out["rounds"])
                ticks["whole" if ms % int(rules_time.TICK * 1000) == 0 else "not whole"] += 1
                for c in host.to_py(lua.globals().CD_CALLS):
                    kind = replay(c)
                    count[kind.split(":")[0]] += 1
                    skills["basic" if any(s["basic"] for s in c.get("skills") or []) else "none"] += 1
                    skills["hasted"] += bool(c.get("HAST") or c.get("ATKHAST"))
                    first.setdefault(kind, (g, seed))
                for e in host.to_py(lua.globals().CD_EVENTS):
                    kind = replay_event(e)
                    events[e["event"], kind.split(":")[0]] += 1
                    if e["event"] == "start" and e["after"] != e["cd"]:
                        events["start", "influenced"] += 1
                    if e["event"] == "finish" and e["after"] != e["before"]:
                        events["finish", "floored"] += 1
                    first.setdefault(kind, (g, seed))
    total = sum(count.values())
    print(f"{n} battles ran ({failed} failed); battle lengths a whole number of {rules_time.TICK} s ticks: "
          f"{ticks['whole']} of {n}")
    print(f"UpdateSkill: matched {count['match']} of {total} ({count['differ']} differ); "
          f"{skills['hasted']} with HAST or ATKHAST set")
    for ev in ("reset", "start", "finish"):
        m = sum(v for (e, _), v in events.items() if e == ev)
        m -= events[ev, "influenced"] + events[ev, "floored"]
        extra = {"start": f", {events['start', 'influenced']} changed by an influence row",
                 "finish": f", {events['finish', 'floored']} raised to the 5 s floor"}.get(ev, "")
        print(f"Skill:{ev.capitalize()}: matched {events[ev, 'match']} of {m} ({events[ev, 'differ']} differ{extra})")
    for kind, where in first.items():
        if kind != "match":
            print(f"  first {kind} (group, seed {where})")
    return 1 if count["differ"] or any(k == "differ" for _, k in events) else 0


if __name__ == "__main__":
    raise SystemExit(main())
