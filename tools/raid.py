"""Stellar Ascent (the client's TowerRaid, battle mode 81): the config, the client's day, phase and unlock rules, the
level cut of field effect 91, and the search for a team of three and its squares (OPT-60).

    python -m tools.raid floors
    python -m tools.raid show <capture folders> [--acct NAME | --uid N] [--account-from auto|none|DIR]
        [--date YYYY-MM-DD]
    python -m tools.raid check --raid R [--seed N]
    python -m tools.raid reference <capture folders>
    python -m tools.raid search <capture folders> [--acct NAME | --uid N] [--account-from auto|none|DIR]
        [--date YYYY-MM-DD] [--floors A[-B]] [--pool IDS | --pool-size N --with IDS] [--screen M] [--link-screen J]
        [--top K] [--place-max P] [--final F] [--seeds S | --seed N ...] [--artifacts IDS|none] [--workers W]
        [--out-dir DIR] [--plan] [--redo]
    python -m tools.raid validate <capture folders> [--acct NAME | --uid N] [--account-from auto|none|DIR]
        [--date YYYY-MM-DD] --floors A[-B] --pool IDS [--screens 6,12,24,48] [--link-screens 1] [--top K]
        [--table-max N] [--workers W]
    python -m tools.raid play <capture folders> [--acct NAME | --uid N] [--account-from auto|none|DIR]
        [--date YYYY-MM-DD] --floors A[-B] --team IDS --slots SQUARES [--slots SQUARES ...] [--seeds S | --seed N ...]
        [--workers W]
    python -m tools.raid report <folder> --date YYYY-MM-DD

Why: the mode has no adapter, and what a team can do in it is decided by the day before it is decided by the team.
The facts this module rests on (hot-update pack):

- A season tower of 3 phases of 12 floors; a floor is one battle of 3 heroes against 5 enemies on one field, played by
  the server, which records only the win (READ IN CODE: hu_game_module8.lua 146128-154756).
  The hosted engine plays the mode: 2,160 of 2,160 battles, 0 host failures (MEASURED, 1 run).
- Day: `ScheduleOpenedDays` = passed days + 1, whole UTC days (READ IN CODE, as `modes.day_of` cites). A floor is open
  while its `UnlockCondition` holds; the string has two forms, `ScheduleOpenedDays(S)<=N` alone or joined by ` and `
  with `ScheduleOpenedDays(S)>M`: 324 of 324 floors (MEASURED, 1 run). The phase the client shows is the first whose
  `RemainingDays`, taken from the day in turn, leave 0 or less, else the last (READ IN CODE: the model's `UpdateTime`,
  hu_game_module8.lua 146370-146470); `floors` counts the raid-days on which the two agree.
- Standard level: `TowerRaid[raid].StdLvIDs[day]` (READ IN CODE, the same lines). With both `*CompressFactorEp` 99999
  it is a clamp of the hero's season level (`epLevel`) to `LowerLimitEp`..`UpperLimitEp` (READ IN CODE:
  `CalculateStdHeroLevel`, hu_game_module1.lua 42792-42922; MEASURED in the engine, 39 battles).
- Field effect 91 runs the script `Tower_lvadddmgbuff` (READ IN CODE: the pack's
  `Src/Battle/Logic/SkillScripts/Tower_lvadddmgbuff`, lines 14 to 181 of its unluac translation). At battle start,
  over the player side's alive common units: `E` and `Q` are the means of the two highest season levels and of the two
  highest qualities (each list sorted on its own; the one unit's when alone); every player unit gets a buff with
  `MakeHpLossMulti` = `max(0, 0.1 * (Q - 13))` and `MakeHpLossDivision` = `max(0, 0.02 * (EnemyLevel - (E + 240)))`.
  The engine's two values equal `level_cut` in 39 of 39 battles (MEASURED). The script reads `EnemyLevel`
  from BattleField `group * 10` (999 without one); `floors` counts that this is the group's own field. The effect is
  on 36 of 36 floors of raid 9 and on none of raids 7 and 8 (MEASURED, 1 run).
- The two hooks (docs/sim/rules.md "Buff damage hooks", READ IN CODE there): the attacker's multi is
  `x max(1 + v, 1)`, its division `x clamp(1 - v, 0, 1)`, so a cut of 1 or more is no damage: 18 of 18 such battles
  ended with damage 0 (MEASURED).

Python holds only the reader and this arithmetic: the hosted engine is the simulator, and nothing plays through
`level_cut`. It is the table `show` prints and the expected value of `check`.

`floors` (no account) reads every raid of the config and prints the counts: unlock conditions read, floors with a
group in the pack and their playable shape, the raid-days on which the phase table agrees with the unlock conditions,
and one line per raid. It exits 1, naming the first floor and the reason, when a condition is not read, a raid-day
disagrees, or a raid that has a group in the pack has a floor that does not resolve or a standard level not read.

`show` resolves the account's open raid from the login's `schedules`, the day (`modes.day_of`), the open phase and
the day's standard level, and prints, for the account's roster after the clamp, the damage factor of each floor of
the open phase and, per remaining day of the phase, the floors that can be damaged. Without `--date` the day is the
last day of the phase open now. It plays nothing. A rule the reader does not know (another unlock form, a compress
factor other than 99999, a field with a limit, an NPC or a rule with a camp pet) stops the command naming it.

`check --raid R` (no account) counts the engine facts above on every floor of raid R that has a group in the pack,
with plain heroes (tids 1 to 3, level 240) through `host.stage` and the standard level of the last day of the floor's
phase in the message's `stdLvID`. Three battles a floor: `below` (season level 0, quality 13), `inside` (the lower
limit + 10, quality 15) and `above` (the upper limit + 50, quality 17); and the `inside` battle once more with
`attrRuleID` set to the default rule. What the engine did is read by a Lua wrapper around the script's
`RunBattleStartLogic`: after the original ran it stores the effect unit's `dmgadd` and `dmglow` and, of every alive
unit of the player's side, `IsCommonUnit()`, `epLevel` and `quality`. The script is loaded by the first battle that
uses it (MEASURED: a fresh runtime has no `ed.battleSkill.Tower_lvadddmgbuff`), so one warm-up battle is played before
the wrapper is installed and is not counted; after a host error the runtime is rebuilt the same way. The lines: battles
played, units at the clamp (`std_clamp`), battles whose two values equal `level_cut` of the units the engine listed as
common units (`==`; a floor without the effect counts when nothing was stored), battles under a total cut with damage
0, battles under a smaller cut with damage above 0 (reported only: a plain hero may deal nothing for other reasons),
and floors on which rule 0 and the default rule give one result and damage. Exit 1, naming the first battle, unless
every line but the reported one is full. On a floor without the effect the wrapper never runs, so its units are not
read: the standard-level line says how many battles that is.

Subordinate units are common units to the script and carry their hero's season level and quality, so one hero with a
subordinate fills both of the rule's two values: 3 of 3 battles with two heroes that bring a subordinate (the top
floor of raid 9) gave the engine `level_cut` of every common unit, (0.4, 0.1), where the heroes alone give (0.2, 0.67)
(MEASURED, 1 run, hot-update pack). The engine adds the subordinate itself when the team names none (1 of 1).
`check` counts them as the engine lists them; `show` and `search` count them in Python through `effect_units`: each
hero once and once more per subordinate unit of the config (`lineup.subordinate_tids`). ASSUMED: the engine fields
exactly the config's subordinates (MEASURED for two heroes that bring a subordinate, 3 of 3 battles).

`reference <capture folders>` handles every own battle of mode 81 in the folders as `modes.check` handles its modes:
the host on the server's own input, and `modes.rebuild` from the folder's login and stage template. It prints the two
counts, the battles not rebuilt by reason, and for a rebuilt battle that differs the names (never the values) of the
top-level `BtData` fields in which the server's message differs from what the rebuild played (`played_data`). With no
battle it prints the UNVERIFIED line and exits 0; else exit 1 unless both counts are full. The battles arrive in the
`team_battle` push, whose `challenge` holds a `BtData` beside a `BtOutput` (READ IN CODE: WORK/protos
`cs_team_battle_team_battle.proto` `Dn_Challenge`, `cs_common` `Dn_AutoBattle`), the shape
`replay_battles.find_battles` reads.

`search` finds, per floor of the open phase, a team of three with its squares. Lua owns the battles: every battle goes
through `lineup._play` in a pool of worker processes, whose host carries a `frontier._Tap` for the battle's time.
Python holds the funnel, a pure function of a `play(tasks)` callback (`funnel`), so it is tested on made-up tables:

1. Screen: every team of three of the pool on `--screen` placements spread over all its placements (`spread`, a fixed
   golden-ratio stride over `itertools.permutations(free, units)`), first seed. A team that holds the twins
   (`lineup.twin_heroes`) has link classes (`link_classes`): its placements grouped by which of its other units stand
   between the twins (`lineup.line_between`; the engine linked those units in 192 of 192 battles of this mode,
   MEASURED, 1 run), each class split by the twins' ordered pair of squares. The screen also plays
   `--link-screen` placements of every such pair of every class (`cover`). A team's score is its best placement.
2. Place: the `--top` teams on every placement when there are at most `--place-max`, else on a spread sample of that
   many plus every placement of every link class.
3. Confirm: the `--final` best (team, placement) entries, at most 2 a team, on every seed.
4. Artifact: the best entry with each other artifact `lineup.artifact_candidates` offers, on every seed; another
   artifact replaces the template's only when strictly better. ASSUMED for this mode: the formation offers the
   client season's artifacts, one a team, as the stage formation does.

Key (`score`): more wins, then less time summed over the won seeds (`rounds[].battleMs`), then more damage; the mode
records only the win. Ties keep team order, then placement order. A team's units are its heroes and then their
subordinate units (`lineup.team_units`), each on a square of its own; the floor's squares are `lineup.group_cells`,
front to back. The pool: the owned heroes (expired hires out) by quality, then `gs`, then id, the first `--pool-size`
after the `--with` heroes (default: the owned twins), which lead the pool. A floor whose least cut over the pool's
units (`effect_units`) is 1 or more is not searched: it is played once (the three pool heroes of the highest season
level on the first squares, first seed), and anything but damage 0 stops the command with `the skip rule is wrong`
before any search. One file per searched floor, `stellar-ascent-<date>-p<phase>-f<NN>.json`, in the lineup file's
shape (`inputs`, `stages`) with `inputs.raid` and `stages[group].best`; its `cut`, `bonus` and `factor` are the best
team's own, over its units. A floor that has its file is skipped when the file was made with this run's inputs
(`DECIDING` and the artifacts tried); a file that differs, or cannot be read, stops the command with exit 2 before any
battle, naming the fields. `--redo` searches the floors again and replaces their files. `--plan` prints the battle
counts and such files and plays nothing. With a twins team in the pool a line per floor counts the link classes and
what the two stages play of them; a class the screen would leave out, or the place stage would not play whole, stops the
command with exit 1 before any battle (`coverage_problem`). A floor's first host failure (team, squares, seed, error) is
printed and kept in `inputs.raid.first_failure` (null without one). What was played is printed and kept too: per number
of heroes between the twins the battles of the first seed and the best of them (`twin_cases`; `stages[group].twins`),
how many of a finalist's placements were played (`stages[group].coverage`) and the best team that was not placed
(`stages[group].not_placed`). No history log is written. The run is
deterministic: no clock and no `random` decide anything, and the printed rate is the only number a clock gives.

`validate` plays every placement of every team of a small pool on the first seed (the table; refused above
`--table-max` battles a floor, since a team with a subordinate has 5,040 placements on 10 squares, not 720), then
runs the same funnel on the table for each screen size (and, with a twins team in the pool, each `--link-screens`
value) and prints the table's best entry, where the funnel's best team stands in the exhaustive ranking and its
placement among all of that team's, and for each twins team who stands between the twins in its best placement and
where its best one with nobody between stands. It writes nothing. `report` reads the result files of a date and prints
one line per floor of the phase; it starts no engine and reads no account. A file of another `FUNNEL` is named, not
counted, and makes the exit code 1.

`play` is the controlled comparison: one team on the given squares, one line per floor and `--slots` in the order given,
every seed (`search`'s seeds). The squares are those of the heroes in `--team` order, then of their subordinate units.
A floor under a total cut is played as asked. It writes no file, prints no rate, and exits 1 after a host failure.

UNVERIFIED: nothing here is checked against the server (`reference` counts the recorded battles of the mode).
ASSUMED: the server's day flips at 00:00 UTC, as the client's count does.
shortcut: `show` takes the two highest season levels and the two highest qualities over the units of the whole
roster; they may belong to more heroes than a team holds, so its factor is the most any team of the roster can have,
not one team's (the least cut and the highest bonus may need different teams). The cut alone decides whether a floor
can be damaged, and one or two heroes reach it, so that part is exact.
shortcut: a finalist of more than `--place-max` placements (a team with a subordinate unit: 5,040 on 10 squares) is
placed on a spread sample plus every placement of its link classes, so of a twins team only the placements with nobody
between the twins are sampled; not measured until `validate` is run on such a team.
shortcut: `funnel` screens on one seed and a team whose screen sample holds no good placement is lost (the documented
limit; `validate` measures it).
shortcut: `damage_factor` takes the buff owner's support coefficient as 1 (rules.md: the multi is `1 + v * S`).
"""
import argparse
import contextlib
import datetime
import io
import itertools
import json
import math
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import luajit  # noqa: E402
from gamelab.server import codec  # noqa: E402
from tools import accounts, lineup, modes  # noqa: E402

RAID_SCHEDULE_TYPE = 58   # enumx ScheduleType_TowerRaid; `Schedule.ParamID` of these rows is the raid id
RAID_MODE = 81            # enumx TowerRaid_Normal_Single
EFFECT = 91               # the field effect whose skill runs Tower_lvadddmgbuff
PLAIN_CLAMP = 99999       # the compress factor id whose one range makes the standard level a plain clamp
SHOWN_LEVEL = 240         # shown level = season level + 240; the script's own constant
SHAPE = (5, 3)            # enemies on the field, heroes a player fields (MEASURED: 108 of 108 groups in the pack)
UNVERIFIED = "UNVERIFIED: mode 81 has no reference battle"
PHASE_FLOORS = 12         # floors of a phase, DisplayFloor 1 to 12 (MEASURED: 27 of 27 phases of the 9 raids, 1 run)
KIND = "stellar-ascent"   # the result files' prefix, battle kind and line
GOLDEN = 0.6180339887     # the stride of `spread`, as a share of the count
PER_TEAM = 2              # entries of one team among the finalists
POOL_SIZE, SCREEN, TOP, PLACE_MAX, FINAL, SEEDS, TABLE_MAX = 14, 12, 8, 1000, 8, 5, 20000   # the defaults
LINK_SCREEN = 1           # default of --link-screen: screened placements per class and pair of twin squares
# The version of what the funnel plays and keeps, stored in every result file and compared (`DECIDING`). Raise it with
# any change after which a run of equal options would play or keep something else: `spread`, `placements`, the link
# classes, `cover`, `funnel`, `score`. A test pins the lists of made-up boards to it. 2: the link classes (OPT-60).
FUNNEL = 2
SCREENS = (6, 12, 24, 48)  # `validate`'s screen sizes
ERROR_CHARS = 200         # a host error's message is cut to this
# what decides a floor's result, as (the name printed, its path in a result file's `inputs`); the artifacts are compared
# apart (`saved_differences`). The rest of `inputs` follows from these and the date and phase in the file's name.
DECIDING = (("account", ("account", "uid")), ("login", ("account", "login_ms")),
            ("template", ("account", "template_ms")), ("pack_hash", ("pack_hash",)), ("seeds", ("seed_list",)),
            *((k, ("raid", k)) for k in ("funnel", "pool", "screen", "link_screen", "top", "place_max", "final")))
_MISSING = object()

_UP_TO = re.compile(r"ed\.ConditionX\.ScheduleOpenedDays\((\d+)\)<=(\d+)")
_AFTER = re.compile(r"ed\.ConditionX\.ScheduleOpenedDays\((\d+)\)>(\d+)")


# ---- the client's rules (pure) ----

def condition(cond):
    """(schedule id, last day, the day it opens after or None) of a TowerRaidFloor `UnlockCondition`: the two forms
    of the config, `ScheduleOpenedDays(S)<=N` alone or followed by ` and ScheduleOpenedDays(S)>M`. ValueError naming
    the string for any other text, and for a string whose two terms name two schedules."""
    parts = [p.strip() for p in str(cond).strip().split(" and ")]
    up = _UP_TO.fullmatch(parts[0])
    after = _AFTER.fullmatch(parts[1]) if len(parts) == 2 else None
    if up is None or len(parts) > 2 or (len(parts) == 2 and after is None):
        raise ValueError(f"unknown TowerRaidFloor UnlockCondition {cond!r}: not read here")
    if after is not None and after.group(1) != up.group(1):
        raise ValueError(f"TowerRaidFloor UnlockCondition {cond!r} names two schedules: not read here")
    return int(up.group(1)), int(up.group(2)), int(after.group(2)) if after is not None else None


def unlocked(cond, day, schedule):
    """Whether `cond` holds on schedule day `day` (`ScheduleOpenedDays(schedule)`, 1 on the open day). ValueError
    naming the string for a text `condition` does not read and for a condition that names another schedule id."""
    sid, last, after = condition(cond)
    if sid != schedule:
        raise ValueError(f"TowerRaidFloor UnlockCondition {cond!r} names schedule {sid}, not {schedule}")
    return day <= last and (after is None or day > after)


def raid_schedule(raid_of, entries, when):
    """(schedule id, raid id, openTs, closeTs) of the Stellar Ascent schedule open at `when` (epoch seconds):
    `raid_of` {schedule id: raid id} (the `Schedule` rows of Type 58), `entries` {id: (openTs, closeTs)} of the
    login's `schedules`. closeTs 0 is no end; the latest open time when several are open. ValueError when the login
    holds none of them or none is open at `when`."""
    have = {i: entries[i] for i in raid_of if i in entries}
    if not have:
        raise ValueError("the login has no Stellar Ascent schedule (Schedule Type 58): give the account a login "
                         "that has one (--account-from)")
    live = {i: e for i, e in have.items() if e[0] <= when and (not e[1] or when < e[1])}
    if not live:
        raise ValueError(f"Stellar Ascent schedules of the login {sorted(have)}: none is open at "
                         f"{modes.date_text(when)} UTC: give --date")
    i = max(live, key=lambda k: (live[k][0], k))
    return i, raid_of[i], live[i][0], live[i][1]


def open_floors(floors, day, schedule):
    """[(DisplayFloor, floor id, Phase, BattleGroupID)] of the floors of `floors` {floor id: (Phase, DisplayFloor,
    BattleGroupID, UnlockCondition)} whose condition holds on `day`, sorted by `DisplayFloor`. ValueError when they
    are of more than one phase (and `unlocked`'s, for a condition that is not read)."""
    got = sorted((disp, fid, phase, group) for fid, (phase, disp, group, cond) in floors.items()
                 if unlocked(cond, day, schedule))
    phases = sorted({g[2] for g in got})
    if len(phases) > 1:
        raise ValueError(f"day {day}: the open floors are of more than one phase ({phases})")
    return got


def phase_of(phases, day):
    """The phase the client shows on `day`, from `phases` {phase: (StartDays, RemainingDays)}: `RemainingDays` of
    each phase in turn is taken from the day, and the first phase at which 0 or less is left is the one; the last
    phase when none is (READ IN CODE: `UpdateTime`, hu_game_module8.lua 146370-146470). None without a phase."""
    left = day
    for p in sorted(phases):
        left -= phases[p][1]
        if left <= 0:
            return p
    return max(phases) if phases else None


def last_day(phases, phase):
    """The last schedule day of `phase`: `StartDays + RemainingDays`."""
    start, remaining = phases[phase]
    return start + remaining


def std_clamp(ep, lower, upper):
    """A hero's season level under a standard level that is a plain clamp."""
    return min(max(ep, lower), upper)


def level_cut(enemy_level, ep_levels, qualities):
    """(bonus, cut): the script's `dmgadd` (`MakeHpLossMulti`) and `dmglow` (`MakeHpLossDivision`) for the player's
    common units, whose season levels and qualities are the two lists. The script's arithmetic in the script's order
    of operations, so the floats are bit-equal to the engine's: each list sorted descending on its own; with two or
    more units the mean of the first two, with one the unit's, with none 0. ValueError for lists of two lengths."""
    if len(ep_levels) != len(qualities):
        raise ValueError(f"{len(ep_levels)} levels for {len(qualities)} qualities: one of each per unit")
    e, q = sorted(ep_levels, reverse=True), sorted(qualities, reverse=True)
    if len(e) >= 2:
        level, quality = (e[0] + e[1]) / 2, (q[0] + q[1]) / 2
    else:
        level, quality = (e[0], q[0]) if e else (0, 0)
    bonus = max(0, 0.1 * (quality - 13))
    cut = max(0, (0.02 * ((level + SHOWN_LEVEL) - enemy_level)) * -1)
    return bonus, cut


def damage_factor(bonus, cut):
    """What the two values do to the damage a player unit deals (docs/sim/rules.md "Buff damage hooks"): the
    attacker's multi `max(1 + v, 1)` times its division `clamp(1 - v, 0, 1)`. A cut of 1 or more gives 0."""
    return max(1 + bonus, 1) * min(max(1 - cut, 0), 1)


def effect_units(heroes, subs_of):
    """[(epLevel, quality)] of the units the field effect reads for `heroes` [(tid, epLevel, quality)]: each hero once
    and once more per subordinate unit, which carries its hero's season level and quality (MEASURED, module
    docstring), in roster order. `subs_of` is a function tid -> the hero's subordinate units
    (`lineup.subordinate_tids(lua)`)."""
    return [(ep, quality) for tid, ep, quality in heroes for _ in range(1 + len(subs_of(tid)))]


# ---- the config ----

def read_raid_config(lua):
    """The mode's config through the client's tables, as `modes.read_idol_config` reads its own:
    {"raids": {raid: {"std": {day: StdLv id} (`TowerRaid.StdLvIDs`), "floors": {floor id: (Phase, DisplayFloor,
    BattleGroupID, str(UnlockCondition))} (`TowerRaidFloor`), "phases": {phase: (StartDays, RemainingDays)}
    (`TowerRaidPhase`)}}, "schedules": {schedule id: raid id} (`Schedule` rows of Type 58, `ParamID`), "std": {StdLv
    id: (LowerLimitEp, UpperLimitEp, LowerCompressFactorEp, UpperCompressFactorEp)} for the ids `StdLvIDs` names,
    "groups": {BattleGroupID: {...}} for the floor groups the pack holds}. A group's dict: `mode` (BattleGroup.Mode),
    `fields` (how many), `field` (the first field's id), and of that field `enemy_level`, `max_heroes`, `effects`
    (EffectList), `monsters` (MonsterIDList length), `npcs` (NPCList length), `limit_array` (LimitArray length);
    `limits` (`modes.team_limits`, or the text of its ValueError), `rule` (`modes.default_rule` for mode 81) and
    `camp_pet` (that rule's `UseCampPet`)."""
    raids_t, floors_t, phases_t, sched_t, std_t = lua.eval("""function(stype)
      for _, n in ipairs{'TowerRaid', 'TowerRaidFloor', 'TowerRaidPhase', 'Schedule', 'StdLv', 'BattleAttrRule'} do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      local raids, floors, phases, sched, std, want = {}, {}, {}, {}, {}, {}
      for raid, r in pairs(ed.getDataTable('TowerRaid')) do
        raids[#raids + 1] = {raid, 0, 0}
        for day, id in pairs(r.StdLvIDs or {}) do
          raids[#raids + 1] = {raid, day, id}
          want[id] = true
        end
      end
      for raid, rows in pairs(ed.getDataTable('TowerRaidFloor')) do
        for id, r in pairs(rows) do
          floors[#floors + 1] = {raid, id, r.Phase or 0, r.DisplayFloor or 0, r.BattleGroupID or 0,
                                 tostring(r.UnlockCondition)}
        end
      end
      for raid, rows in pairs(ed.getDataTable('TowerRaidPhase')) do
        for p, r in pairs(rows) do phases[#phases + 1] = {raid, p, r.StartDays or 0, r.RemainingDays or 0} end
      end
      for id, r in pairs(ed.getDataTable('Schedule')) do
        if r.Type == stype then sched[#sched + 1] = {id, r.ParamID or 0} end
      end
      local rows = ed.getDataTable('StdLv')
      for id in pairs(want) do
        local r = rows[id]
        if r then
          std[#std + 1] = {id, r.LowerLimitEp or 0, r.UpperLimitEp or 0, r.LowerCompressFactorEp or 0,
                           r.UpperCompressFactorEp or 0}
        end
      end
      return raids, floors, phases, sched, std
    end""")(RAID_SCHEDULE_TYPE)
    raids = {}
    for v in raids_t.values():
        r = raids.setdefault(int(v[1]), {"std": {}, "floors": {}, "phases": {}})
        if int(v[2]):
            r["std"][int(v[2])] = int(v[3])
    for v in floors_t.values():
        raids.setdefault(int(v[1]), {"std": {}, "floors": {}, "phases": {}})["floors"][int(v[2])] = (
            int(v[3]), int(v[4]), int(v[5]), str(v[6]))
    for v in phases_t.values():
        raids.setdefault(int(v[1]), {"std": {}, "floors": {}, "phases": {}})["phases"][int(v[2])] = (
            int(v[3]), int(v[4]))
    read_group = lua.eval("""function(g)
      local L = ed.lookupBattleConfig
      local fids = L('BattleGroup', 'FieldIDs', g)
      if not fids then return nil end
      local fid = fids[1]
      local function count(col)
        local t = fid and L('BattleField', col, fid)
        return type(t) == 'table' and #t or 0
      end
      local eff = {}
      for _, e in ipairs(fid and L('BattleField', 'EffectList', fid) or {}) do eff[#eff + 1] = e end
      return {L('BattleGroup', 'Mode', g) or 0, #fids, fid or 0, fid and L('BattleField', 'EnemyLevel', fid) or 0,
              fid and L('BattleField', 'MaxHeroNumber', fid) or 0, eff, count('MonsterIDList'), count('NPCList'),
              count('LimitArray')}
    end""")
    camp_pet = lua.eval("""function(rule)
      local t = ed.getDataTable('BattleAttrRule')
      local r = t and t[rule]
      return r and r.UseCampPet and true or false
    end""")
    groups = {}
    for raid in sorted(raids):
        for fid in sorted(raids[raid]["floors"]):
            group = raids[raid]["floors"][fid][2]
            got = read_group(group) if group not in groups else None
            if got is None:
                continue
            try:
                limits = modes.team_limits(lua, group)
            except ValueError as e:
                limits = str(e)
            rule = modes.default_rule(lua, group, RAID_MODE)
            groups[group] = {"mode": int(got[1]), "fields": int(got[2]), "field": int(got[3]),
                             "enemy_level": int(got[4]), "max_heroes": int(got[5]),
                             "effects": [int(x) for _, x in sorted(got[6].items())], "monsters": int(got[7]),
                             "npcs": int(got[8]), "limit_array": int(got[9]), "limits": limits, "rule": rule,
                             "camp_pet": bool(camp_pet(rule))}
    return {"raids": raids, "schedules": {int(v[1]): int(v[2]) for v in sched_t.values()},
            "std": {int(v[1]): (int(v[2]), int(v[3]), int(v[4]), int(v[5])) for v in std_t.values()},
            "groups": groups}


def shape_problem(g):
    """Why a floor group of `read_raid_config` is not the shape this module plays, or None: mode 81, one field, 5
    enemies, 3 heroes, no formation limit, no NPC, a default rule without the camp pet."""
    if g["mode"] != RAID_MODE:
        return f"BattleGroup.Mode is {g['mode']}, not {RAID_MODE}"
    if g["fields"] != 1:
        return f"the group has {g['fields']} fields"
    if g["monsters"] != SHAPE[0]:
        return f"the field has {g['monsters']} enemies, not {SHAPE[0]}"
    if g["max_heroes"] != SHAPE[1]:
        return f"MaxHeroNumber is {g['max_heroes']}, not {SHAPE[1]}"
    lim = g["limits"]
    if isinstance(lim, str):
        return lim
    if lim["races"] or lim["jobs"] or lim["allow"] or lim["count"]:
        return f"the field has a formation limit ({modes.limits_text(lim)})"
    if g["limit_array"]:
        return f"the field's LimitArray has {g['limit_array']} entries"
    if g["npcs"]:
        return "the field has NPC units"
    if g["camp_pet"]:
        return f"the default rule {g['rule']} uses the camp pet"
    return None


def floor_problem(cfg, raid, fid, schedules):
    """Why floor `fid` of `raid` does not resolve, or None. It resolves when its condition is read and names a
    schedule of the raid (`schedules`), its group is in the pack with the playable shape and an `EnemyLevel` above 0,
    and, where the field has effect 91, the field the script reads (`group * 10`) is the group's own."""
    _, _, group, cond = cfg["raids"][raid]["floors"][fid]
    try:
        sid = condition(cond)[0]
    except ValueError as e:
        return str(e)
    if sid not in schedules:
        return f"UnlockCondition names schedule {sid}, which is not a schedule of raid {raid}"
    g = cfg["groups"].get(group)
    if g is None:
        return f"BattleGroup {group} is not in the pack"
    why = shape_problem(g)
    if why:
        return f"BattleGroup {group}: {why}"
    if g["enemy_level"] <= 0:
        return f"BattleGroup {group}: the field has no EnemyLevel"
    if EFFECT in g["effects"] and g["field"] != group * 10:
        return (f"BattleGroup {group}: its field is {g['field']}, but the effect script reads EnemyLevel from "
                f"BattleField {group * 10}")
    return None


def std_limits(cfg, raid, day):
    """(StdLv id, LowerLimitEp, UpperLimitEp) of `raid` on `day`. ValueError naming the day when `StdLvIDs` has no
    entry for it, the row when the config lacks it, and the factor when a `*CompressFactorEp` is not 99999 or the
    limits are not in order (the level is then not a plain clamp)."""
    ids = cfg["raids"][raid]["std"]
    if day not in ids:
        raise ValueError(f"TowerRaid {raid} has no standard level for day {day} (StdLvIDs has {len(ids)} days)")
    sid = ids[day]
    row = cfg["std"].get(sid)
    if row is None:
        raise ValueError(f"StdLv {sid} (raid {raid}, day {day}) is not in the config")
    lower, upper, low_factor, up_factor = row
    for name, v in (("LowerCompressFactorEp", low_factor), ("UpperCompressFactorEp", up_factor)):
        if v != PLAIN_CLAMP:
            raise ValueError(f"StdLv {sid} (raid {raid}, day {day}): {name} {v} is not {PLAIN_CLAMP}, so the "
                             "standard level is not a plain clamp: not read here")
    if lower > upper:
        raise ValueError(f"StdLv {sid} (raid {raid}, day {day}): LowerLimitEp {lower} is above UpperLimitEp {upper}")
    return sid, lower, upper


# ---- floors ----

def floor_counts(cfg):
    """(lines, problems) of the `floors` command from `read_raid_config`'s dict: the lines to print and, in the order
    found, the reasons a count that must be full is not (each names its raid and floor)."""
    by_raid = {}
    for sid, raid in cfg["schedules"].items():
        by_raid.setdefault(raid, set()).add(sid)
    problems, raid_lines = [], []
    read = total = in_pack = shaped = days_ok = days_all = 0
    for raid in sorted(cfg["raids"]):
        r = cfg["raids"][raid]
        floors, phases = r["floors"], r["phases"]
        schedules = by_raid.get(raid, set())
        named = set()
        here = [fid for fid in sorted(floors) if floors[fid][2] in cfg["groups"]]
        resolved = effect = 0
        for fid in sorted(floors):
            total += 1
            where = f"raid {raid} floor {fid} (phase {floors[fid][0]}, floor {floors[fid][1]})"
            g = cfg["groups"].get(floors[fid][2])
            if g is not None:
                in_pack += 1
                shaped += shape_problem(g) is None
            try:
                sid = condition(floors[fid][3])[0]
            except ValueError:
                sid = None
            if sid in schedules:
                named.add(sid)
                read += 1
            why = floor_problem(cfg, raid, fid, schedules)
            if why is None:
                resolved += 1
                effect += EFFECT in g["effects"]
            elif sid not in schedules or here:
                # a condition must be read on every floor; a raid with one group in the pack must have them all
                problems.append(f"{where}: {why}")
        # the phase table against the unlock conditions, per day
        last = max((last_day(phases, p) for p in phases), default=0)
        for day in range(1, last + 1):
            days_all += 1
            why = None
            try:
                if len(named) != 1:
                    raise ValueError(f"the floors name {len(named)} schedules")
                got = open_floors(floors, day, next(iter(named)))
                p = phase_of(phases, day)
                if not got:
                    why = "no floor is open"
                elif got[0][2] != p:
                    why = f"the open floors are of phase {got[0][2]}, the phase table says {p}"
                elif {x[1] for x in got} != {fid for fid in floors if floors[fid][0] == p}:
                    why = f"not every floor of phase {p} is open"
                elif not phases[p][0] < day <= last_day(phases, p):
                    why = f"phase {p} runs from day {phases[p][0] + 1} to {last_day(phases, p)}"
            except ValueError as e:
                why = str(e)
            if why:
                problems.append(f"raid {raid} day {day}: {why}")
            else:
                days_ok += 1
        std_ok = 0
        for day in range(1, last + 1):
            try:
                std_limits(cfg, raid, day)
                std_ok += 1
            except ValueError as e:
                if here:
                    problems.append(f"raid {raid} day {day}: {e}")
        note = "" if here else " (no group in the pack)"
        raid_lines.append(f"raid {raid}: {resolved} of {len(floors)} floors resolve{note}, field effect {EFFECT} on "
                          f"{effect} of {resolved}, standard levels read {std_ok} of {last}")
    lines = [f"unlock conditions read: {read} of {total}",
             f"floors with a group in the pack: {in_pack} of {total}; playable shape (mode {RAID_MODE}, one field, "
             f"{SHAPE[0]} enemies, {SHAPE[1]} heroes, no limit, no NPC, default rule without camp pet): "
             f"{shaped} of {in_pack}",
             f"phase table agrees with the unlock conditions: {days_ok} of {days_all} raid-days"]
    return lines + raid_lines, problems


# ---- show ----

def pick_day(cfg, entries, date, now):
    """What `show` resolves before it reads the roster: {"schedule", "raid", "open_ts", "close_ts", "when" (00:00 UTC
    of the day played, epoch seconds), "day", "phase", "floors" (`open_floors`), "default" (no `date` was given)}.
    With `date` (a datetime.date) the day is that date's; without, the last day of the phase open at `now`.
    ValueError: no open schedule, a raid the config lacks, no open floor, or the unlock conditions and the phase
    table naming two phases."""
    default = date is None
    when = now if default else modes.day_ts(date)
    sid, raid, open_ts, close_ts = raid_schedule(cfg["schedules"], entries, when)
    r = cfg["raids"].get(raid)
    if r is None or not r["floors"]:
        raise ValueError(f"TowerRaidFloor has no raid {raid} (schedule {sid})")
    day = modes.day_of(open_ts, when)
    floors = open_floors(r["floors"], day, sid)
    if not floors:
        raise ValueError(f"no floor of raid {raid} is open on day {day} of schedule {sid}: give --date")
    phase = floors[0][2]
    if default:
        day = last_day(r["phases"], phase)
        when = (open_ts // modes.DAY + day - 1) * modes.DAY
        floors = open_floors(r["floors"], day, sid)
        if close_ts and when >= close_ts:
            raise ValueError(f"the last day of phase {phase} (day {day}) is after schedule {sid} closes: give --date")
    if not floors or floors[0][2] != phase or phase_of(r["phases"], day) != phase:
        raise ValueError(f"raid {raid} day {day}: the unlock conditions and the phase table name two phases: "
                         "give --date")
    return {"schedule": sid, "raid": raid, "open_ts": open_ts, "close_ts": close_ts, "when": when, "day": day,
            "phase": phase, "floors": floors, "default": default}


def floor_cuts(cfg, raid, floors, day, heroes):
    """((StdLv id, lower, upper), [(DisplayFloor, EnemyLevel, bonus, cut, has the effect)]) for the open `floors` on
    `day` and a roster `heroes` [(epLevel, quality)]: the roster after the day's clamp through `level_cut`. A floor
    without effect 91 has bonus and cut 0. ValueError for a floor that does not resolve (`floor_problem`)."""
    std = std_limits(cfg, raid, day)
    levels = [std_clamp(ep, std[1], std[2]) for ep, _ in heroes]
    qualities = [q for _, q in heroes]
    schedules = {s for s, r in cfg["schedules"].items() if r == raid}
    rows = []
    for disp, fid, _, group in floors:
        why = floor_problem(cfg, raid, fid, schedules)
        if why:
            raise ValueError(f"floor {disp}: {why}")
        g = cfg["groups"][group]
        on = EFFECT in g["effects"]
        bonus, cut = level_cut(g["enemy_level"], levels, qualities) if on else (0, 0)
        rows.append((disp, g["enemy_level"], bonus, cut, on))
    return std, rows


def show_lines(cfg, pick, heroes, count=None):
    """The lines of `show` for `pick_day`'s result and the roster's units `heroes` [(epLevel, quality)]
    (`effect_units`); `count` is how many heroes they are (default: every unit is a hero). With subordinate units
    the roster line counts both and a floor line names its two numbers as what they are, the least cut and the
    highest bonus any team of the roster can have (they may need different teams); without, the lines are as they
    were. ValueError for an empty roster and for what `floor_cuts` and `std_limits` refuse."""
    if not heroes:
        raise ValueError("the account's roster is empty")
    count = len(heroes) if count is None else count
    subs = len(heroes) > count
    raid, day, phase = pick["raid"], pick["day"], pick["phase"]
    phases = cfg["raids"][raid]["phases"]
    date = datetime.datetime.fromtimestamp(pick["when"], datetime.timezone.utc).date()
    std, rows = floor_cuts(cfg, raid, pick["floors"], day, heroes)
    levels = sorted((std_clamp(ep, std[1], std[2]) for ep, _ in heroes), reverse=True)[:2]
    qualities = sorted((q for _, q in heroes), reverse=True)[:2]
    close = f", closes {modes.date_text(pick['close_ts'])} UTC" if pick["close_ts"] else ""
    lines = [f"Stellar Ascent {date}" + (f", the last day of phase {phase} (default)" if pick["default"] else "")
             + f": schedule {pick['schedule']} (raid {raid}) opened {modes.date_text(pick['open_ts'])} UTC{close}, "
             f"day {day}, phase {phase}",
             f"  standard level {std[0]}: season level {std[1]} to {std[2]} (shown {std[1] + SHOWN_LEVEL} to "
             f"{std[2] + SHOWN_LEVEL})",
             f"  roster: {count} heroes" + (f", {len(heroes)} units with their subordinates" if subs else "")
             + "; after the clamp the highest season levels are "
             f"{', '.join(map(str, levels))} and the highest qualities {', '.join(map(str, qualities))}"]
    for disp, enemy, bonus, cut, on in rows:
        head = f"  floor {disp} (enemy level {enemy}): "
        if not on:
            lines.append(head + f"damage x1.000 (no field effect {EFFECT})")
        elif cut >= 1:
            lines.append(head + "the level cut is total")
        elif subs:
            lines.append(head + f"damage at most x{damage_factor(bonus, cut):.3f} (the least cut {cut:.2f} and the "
                                f"highest quality bonus {bonus:.2f} any team can have)")
        else:
            lines.append(head + f"damage x{damage_factor(bonus, cut):.3f} (cut {cut:.2f}, quality bonus {bonus:.2f})")
    for d in range(day, last_day(phases, phase) + 1):
        s, later = floor_cuts(cfg, raid, pick["floors"], d, heroes)
        can = [disp for disp, _, _, cut, _ in later if cut < 1]
        day_date = date + datetime.timedelta(days=d - day)
        lines.append(f"  day {d} ({day_date}), season level {s[1]} to {s[2]}: floors that can be damaged: "
                     f"{modes.floor_ranges(can) or 'none'} ({len(can)} of {len(later)})")
    lines.append(UNVERIFIED)
    return lines


# ---- the search (pure) ----

def stride(n):
    """The smallest integer at or above `n * 0.6180339887` that is coprime to `n`: its multiples visit every index of
    `range(n)` once before one comes again."""
    step = math.ceil(n * GOLDEN)
    while math.gcd(step, n) != 1:
        step += 1
    return step


def spread(n, m):
    """`m` distinct indices of `range(n)`: all of them in order when `m >= n`, else `(i * step) % n` for `i` in
    `range(m)`, `step` the `stride` of `n` (so no index comes twice, and a longer sample of the same `n` starts with a
    shorter one)."""
    if m >= n:
        return list(range(n))
    step = stride(n)
    return [(i * step) % n for i in range(m)]


def perm_at(free, units, index):
    """The tuple `itertools.permutations(free, units)` gives at position `index`, without listing the ones before."""
    left, out = list(free), []
    for j in range(units):
        q, index = divmod(index, math.perm(len(left) - 1, units - j - 1))
        out.append(left.pop(q))
    return tuple(out)


def placements(free, units, limit, extra=()):
    """The placements of `units` units on the squares `free` (unit i on square i of a tuple): all
    `itertools.permutations(free, units)` when their count is at most `limit`, else the `spread` sample of `limit` of
    them; then the `extra` placements not already in. No duplicate. ValueError when `units` is above `len(free)`."""
    if units > len(free):
        raise ValueError(f"{units} units for {len(free)} squares")
    count = math.perm(len(free), units)
    if count <= limit:
        out = list(itertools.permutations(free, units))
    else:
        out = [perm_at(free, units, i) for i in spread(count, limit)]
    seen = set(out)
    for p in map(tuple, extra):
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def score(entries):
    """The key of one (team, placement, artifact) over its seeds, `entries` [(result, damage, ms)]: (wins, minus the
    time summed over the won seeds, the damage summed). More wins, then less time, then more damage (maintainer
    decision 2026-12-19, item 1). A host failure (`result` None) is a loss with damage 0 and no time."""
    return (sum(1 for r, _, _ in entries if r == 1), -sum(ms for r, _, ms in entries if r == 1),
            sum(d for r, d, _ in entries if r is not None))


def by_screen(teams, screen):
    """`teams` by their score in `screen` {team: score}, best first; equal scores keep team order. The place stage
    takes the first `--top` of them."""
    return sorted(teams, key=screen.get, reverse=True)


def funnel(teams, screen_of, place_of, play, seeds, top, final, first=None):
    """Stages 1 to 3 of the search (module docstring) for one floor. `teams` in team order; `screen_of(team)` and
    `place_of(team)` give a team's placements of the screen and of the place stage; `play(tasks)` takes a list of
    (team, placement, seed) and returns one entry (result, damage, ms) each. A (team, placement, seed) is played
    once. The screen and the place stage play `seeds[0]`; a team's screen score is its best placement's; the `top`
    teams are placed; the `final` best (team, placement) entries, at most PER_TEAM a team, are played on every seed.
    Ties are broken by team order, then placement order (a team's place-stage placements, then those only its
    screen had). A dict given as `first` receives {(team, placement): entry} of every battle of the screen and the place
    stage, in the order played. Returns (the final entries ranked [(team, placement, score, entries by seed)], {team:
    screen score},
    {"screen", "place", "confirm": battles, "host_failures"})."""
    played, counts = {}, {"screen": 0, "place": 0, "confirm": 0, "host_failures": 0}

    def run(stage, wanted):
        tasks = [t for t in dict.fromkeys(wanted) if t not in played]
        got = [tuple(e) for e in play(tasks)] if tasks else []
        if len(got) != len(tasks):
            raise ValueError(f"{len(got)} entries for {len(tasks)} battles of the {stage} stage")
        played.update(zip(tasks, got))
        counts[stage] += len(tasks)
        counts["host_failures"] += sum(e[0] is None for e in got)
        if first is not None and stage != "confirm":
            first.update(((t, p), e) for (t, p, _), e in zip(tasks, got))

    lead = seeds[0]
    screens = {t: list(screen_of(t)) for t in teams}
    run("screen", [(t, p, lead) for t in teams for p in screens[t]])
    screen = {t: max((score([played[t, p, lead]]) for p in screens[t]), default=score([])) for t in teams}
    best = set(by_screen(teams, screen)[:top])
    places = {t: list(dict.fromkeys([*place_of(t), *screens[t]])) for t in teams if t in best}
    run("place", [(t, p, lead) for t in places for p in places[t]])
    finals, per = [], Counter()
    for t, p in sorted(((t, p) for t in places for p in places[t]),
                       key=lambda x: score([played[x[0], x[1], lead]]), reverse=True):
        if per[t] < PER_TEAM and len(finals) < final:
            finals.append((t, p))
            per[t] += 1
    run("confirm", [(t, p, s) for t, p in finals for s in seeds])
    where = {(t, p): i for i, (t, p) in enumerate((t, p) for t in places for p in places[t])}
    ranked = []
    for t, p in sorted(finals, key=where.get):
        entries = [played[t, p, s] for s in seeds]
        ranked.append((t, p, score(entries), entries))
    ranked.sort(key=lambda x: x[2], reverse=True)
    return ranked, screen, counts


def artifact_ranking(template, base, scored):
    """[((artifact id, level), score)] best first for the best entry: the template's artifact `template` with the
    entry's own score `base`, and the other artifacts' `scored` [((id, level), score)]. Equal scores go to the
    template's, then to the lower id, so another artifact leads only when it is strictly better."""
    return sorted([(template, base)] + sorted(scored, key=lambda x: x[0]), key=lambda x: x[1], reverse=True)


def link_classes(cells, free, units, twins):
    """The placements of `units` units on `free` that link a unit between the twins, by which units those are:
    [(key, strata)]. `twins` holds the (hero, subordinate) unit indices (e, l) of `lineup.twin_heroes`. The units linked
    are those on `lineup.line_between` of the twins' squares, so a gap in the line and a longer line with one square
    filled count as the client counts them. `key` is ("link", e, ascending tuple of the linked units' indices); a
    stratum is the class's placements with one ordered pair of twin squares. Classes, strata and the placements in them
    keep the order of `itertools.permutations(free, units)`. Without twins: []."""
    if not twins:
        return []
    between, out = {(a, b): frozenset(lineup.line_between(cells, a, b)) for a in free for b in free if a != b}, {}
    for p in itertools.permutations(free, units):
        for e, sub in twins:
            line = between[p[e], p[sub]]
            linked = tuple(i for i, q in enumerate(p) if q in line and i not in (e, sub))
            if linked:
                out.setdefault(("link", e, linked), {}).setdefault((p[e], p[sub]), []).append(p)
    return [(key, list(strata.values())) for key, strata in out.items()]


def cover(strata, rounds):
    """`rounds` placements of every stratum (all of a shorter one), none twice: round by round one of each, the
    position moving by the `stride` of the stratum's size from stratum to stratum and from round to round, so the
    units outside the line do not stand on the same squares each time."""
    return [s[((k + j) * stride(len(s))) % len(s)] for j in range(min(rounds, max(map(len, strata), default=0)))
            for k, s in enumerate(strata) if j < len(s)]


def team_lists(tpl, cells, free, team, screen, place_max, link_screen, cache=None):
    """(screen list, place list, link classes) of one team on the squares `free` (front to back; `cells` their
    coordinates). Its units are `lineup.team_units(tpl, team)`. The screen list is `placements` up to `screen` and then
    the `cover` of each class with `link_screen` rounds; the place list is `placements` up to `place_max` and then every
    placement of every class. `cache` (a dict) keeps the result by unit count, twin indices and the three sizes: teams
    of one shape share it."""
    units = len(lineup.team_units(tpl, team))
    twins = tuple((e, sub) for _, e, sub in lineup.twin_heroes(tpl, team))
    key = (units, twins, screen, place_max, link_screen)
    if cache is not None and key in cache:
        return cache[key]
    classes = link_classes(cells, free, units, twins)
    got = (placements(free, units, screen, [p for _, strata in classes for p in cover(strata, link_screen)]),
           placements(free, units, place_max, [p for _, strata in classes for s in strata for p in s]), classes)
    if cache is not None:
        cache[key] = got
    return got


def coverage(classes, screen_list, place_list, total):
    """What the screen and the place stage play of a team's `total` placements: {"placements": total, "screen": of the
    screen list, "place": of the two lists together, "classes": [{"key", "exist", "screen", "place"}]}, a class's
    counts being its placements, those in the screen list and those in the place list."""
    screened, placed = set(screen_list), set(place_list)
    rows = []
    for key, strata in classes:
        every = [p for s in strata for p in s]
        rows.append({"key": key, "exist": len(every), "screen": sum(p in screened for p in every),
                     "place": sum(p in placed for p in every)})
    return {"placements": total, "screen": len(screened), "place": len(screened | placed), "classes": rows}


def coverage_problem(cov):
    """None, or the first link class of `coverage`'s dict without a placement in the screen list or not whole in the
    place list, as text (units by their index in `lineup.team_units`)."""
    for c in cov["classes"]:
        if not c["screen"] or c["place"] < c["exist"]:
            return (f"the link class of units {list(c['key'][2])} ({c['screen']} of its {c['exist']} placements in the "
                    f"screen, {c['place']} in the place stage)")
    return None


def linked_by(classes):
    """{placement: the indices of the units linked between the twins} for every placement of `link_classes`' classes."""
    return {p: key[2] for key, strata in classes for s in strata for p in s}


def between_pairs(cells, free):
    """{"1", "2", "3", "more": ordered pairs of the squares `free` with so many squares between them
    (`lineup.line_between`)}: which numbers of heroes a board lets stand between the twins."""
    n = Counter(len(lineup.line_between(cells, a, b)) for a in free for b in free if a != b)
    return {"1": n[1], "2": n[2], "3": n[3], "more": sum(v for k, v in n.items() if k > 3)}


def best_entry(entries):
    """The best of `entries` [(what, (result, damage, ms))] by `score`, the first on a tie; a host failure only when
    there is nothing else. None for no entry."""
    return max(entries, key=lambda x: (x[1][0] is not None, score([x[1]])), default=None)


def twin_cases(first, classes_of, twin_teams, units_of):
    """The battles of `first` (`funnel`'s) by how many units the placement links between the twins: {"cases": [a row
    for 0, 1, 2 and 3 (3 or more)], "without": the row of the teams without the twins, "between" None}. A row:
    {"between", "exist", "battles", "best"}. `exist`: some team of `twin_teams` has a link class (`classes_of(team)`)
    of that many units, for 0 there is a twins team, for `without` a team without them was played. `best` is
    `best_entry` as {"team", "slots", "between": hero ids (`units_of(team)`: hero id by unit index; None without the
    twins), "result", "damage", "ms"}, or None."""
    linked = {t: linked_by(classes_of(t)) for t in twin_teams}
    groups = {k: [] for k in (0, 1, 2, 3, None)}
    for (t, p), e in first.items():
        groups[min(len(linked[t].get(p, ())), 3) if t in linked else None].append(((t, p), e))
    sizes = {min(len(key[2]), 3) for t in twin_teams for key, _ in classes_of(t)} | ({0} if linked else set())

    def row(k):
        best = best_entry(groups[k])
        if best is not None:
            (t, p), (result, damage, ms) = best
            best = {"team": list(t), "slots": list(p),
                    "between": None if k is None else [units_of(t)[i] for i in linked[t].get(p, ())],
                    "result": result, "damage": damage, "ms": ms}
        return {"between": k, "exist": bool(groups[k]) if k is None else k in sizes, "battles": len(groups[k]),
                "best": best}
    return {"cases": [row(k) for k in range(4)], "without": row(None)}


def left_out(teams, screen, top, first):
    """The teams the place stage did not take: {"teams": how many, "best": the first of them (`by_screen`) with its
    best entry of `first` as {"team", "result", "damage", "ms"}, or None}."""
    rest = by_screen(teams, screen)[top:]
    best = best_entry([(t, e) for (t, _), e in first.items() if t == rest[0]]) if rest else None
    return {"teams": len(rest),
            "best": {"team": list(best[0]), **dict(zip(("result", "damage", "ms"), best[1]))} if best else None}


def entry_text(result, damage, ms):
    """One battle: `a win in T s` or `damage D`."""
    return f"a win in {ms / 1000:.1f} s" if result == 1 else f"damage {damage}"


def played_lines(twins, cov, missed, n_teams):
    """The lines of a searched floor on what was played: `twin_cases`' dict `twins` (None: no line), then the best
    team's `coverage` `cov` and `left_out`'s dict `missed` of `n_teams` teams."""
    def text(row, none):
        if not row["exist"]:
            return none
        b = row["best"]
        if b is None:
            return "none, 0 battles"
        return (f"{b['team']} on {b['slots']} {entry_text(b['result'], b['damage'], b['ms'])}"
                + (f" with {b['between']} between" if b["between"] else "") + f", {row['battles']:,} battles")
    lines = []
    if twins:
        lines.append("  twins by heroes between, first seed: "
                     + "; ".join(f"{r['between']}: {text(r, 'no such squares')}" for r in twins["cases"])
                     + f"; without the twins: {text(twins['without'], 'no such team')}")
    links = sum(c["exist"] for c in cov["classes"])
    b = missed["best"]
    lines.append(f"  placed {n_teams - missed['teams']} of {n_teams} teams; placements of the best team played: "
                 f"{cov['place']:,} of {cov['placements']:,}"
                 + (f" (every one of its {links} link placements)" if links else "") + "; the best team not placed: "
                 + (f"{b['team']}, first seed {entry_text(b['result'], b['damage'], b['ms'])}" if b else "none"))
    return lines


def link_line(covs):
    """The plan's line on the link classes, from the `coverage` of every twins team."""
    linked = [sum(c["exist"] for c in cov["classes"]) for cov in covs]
    rest, of = min((cov["place"] - n, cov["placements"] - n) for cov, n in zip(covs, linked))
    return (f"    twins: {len(covs)} teams, {sum(len(cov['classes']) for cov in covs)} link classes, each with "
            f"{min((c['screen'] for cov in covs for c in cov['classes']), default=0)} or more placements in the screen "
            f"and all of its placements in the place stage (at most {max(linked)} a team); other placements of a twins "
            f"team: a sample of {rest:,} of {of:,}")


def search_floor(teams, screen_of, place_of, play, seeds, top, final, template=(None, None), arts=(), first=None):
    """The four stages for one floor: `funnel`, then the best entry with each artifact of `arts` [(id, level)] (the
    template's `template` left out by the caller) on every seed. `play` and `first` are `funnel`'s; an artifact battle's
    task has a fourth value, the (id, level). Returns {"ranked", "screen" (`funnel`'s), "counts" (with "artifact" and
    "total"), "artifacts" (`artifact_ranking`), "best": (team, placement, (id, level) or None when the template's
    artifact stays, score)}."""
    ranked, screen, counts = funnel(teams, screen_of, place_of, play, seeds, top, final, first)
    team, slots, base, _ = ranked[0]
    tasks = [(team, slots, s, a) for a in arts for s in seeds]
    got = [tuple(e) for e in play(tasks)] if tasks else []
    if len(got) != len(tasks):
        raise ValueError(f"{len(got)} entries for {len(tasks)} battles of the artifact stage")
    n = len(seeds)
    order = artifact_ranking(tuple(template), base, [(a, score(got[i * n:(i + 1) * n])) for i, a in enumerate(arts)])
    counts = dict(counts, artifact=len(tasks), host_failures=counts["host_failures"] + sum(e[0] is None for e in got))
    counts["total"] = counts["screen"] + counts["place"] + counts["confirm"] + counts["artifact"]
    lead, lead_score = order[0]
    return {"ranked": ranked, "screen": screen, "counts": counts, "artifacts": order,
            "best": (team, slots, None if lead == tuple(template) else lead, lead_score)}


def plan_counts(sizes, seeds, top, final, arts):
    """The battles of one floor before any is played, from `sizes` [(screen placements, placements the place stage
    adds)] per team: {"screen" (exact), "place", "confirm", "artifact", "total" (each at most)}. The place stage is
    bounded by the `top` teams that add the most, the confirm stage by `final` entries of PER_TEAM a team."""
    place = sum(sorted((p for _, p in sizes), reverse=True)[:top])
    out = {"screen": sum(s for s, _ in sizes), "place": place,
           "confirm": min(final, PER_TEAM * min(top, len(sizes))) * (seeds - 1), "artifact": arts * seeds}
    out["total"] = sum(out.values())
    return out


def pick_pool(heroes, hired, pool=None, with_=None, size=POOL_SIZE, option="--pool"):
    """The hero pool, in pool order. `heroes` [(tid, quality, gs)] is the roster with the expired hires out, `hired`
    their ids. `pool` (given with `option`): exactly those. Else the `with_` heroes (`--with`; None: the owned keys of
    `lineup.TWIN_HEROES`), then the others by quality, then `gs` (both highest first), then id, `size` in all.
    ValueError for a given hero whose hire has expired or that is not on the roster, for more `with_` heroes than
    `size`, and for a pool smaller than a team."""
    owned = {t for t, _, _ in heroes}

    def given(ids, option):
        for h in ids:
            if h in hired:
                raise ValueError(f"{option} hero {h} is a hired hero whose hire has expired")
            if h not in owned:
                raise ValueError(f"{option} hero {h} is not on the account's roster")
        return list(ids)

    if pool is not None:
        out = given(pool, option)
    else:
        first = [h for h in lineup.TWIN_HEROES if h in owned] if with_ is None else given(with_, "--with")
        if len(first) > size:
            raise ValueError(f"--with names {len(first)} heroes, more than --pool-size {size}")
        rest = [t for t, _, _ in sorted(heroes, key=lambda h: (-h[1], -h[2], h[0])) if t not in first]
        out = first + rest[:size - len(first)]
    if len(out) < SHAPE[1]:
        raise ValueError(f"the pool has {len(out)} heroes, fewer than a team of {SHAPE[1]}")
    return out


def parse_floors(text):
    """`A` or `A-B` -> (A, B), display floors from 1 to PHASE_FLOORS with A not above B; ValueError otherwise."""
    m = re.fullmatch(r"(\d+)(?:-(\d+))?", text or "")
    a, b = (int(m.group(1)), int(m.group(2) or m.group(1))) if m else (0, 0)
    if not 1 <= a <= b <= PHASE_FLOORS:
        raise ValueError(f"--floors {text!r}: expected A or A-B, floors from 1 to {PHASE_FLOORS}, A not above B")
    return a, b


def pick_floors(floors, wanted):
    """The floors of `open_floors`' list whose DisplayFloor is in `wanted` (A, B), or all of them for None.
    ValueError when the open phase has no floor B."""
    if wanted is None:
        return list(floors)
    have = [f[0] for f in floors]
    if wanted[1] not in have:
        raise ValueError(f"--floors {wanted[0]}-{wanted[1]}: the open phase has floors {modes.floor_ranges(have)}")
    return [f for f in floors if wanted[0] <= f[0] <= wanted[1]]


def seed_list(first, n):
    """`n` battle seeds: the template's own `first`, then `rng.battle_seeds` (as tools.lineup), none twice."""
    from gamelab.sim import rng
    return [first] + [s for s in rng.battle_seeds(n) if s != first][:n - 1]


def slots_problem(slots, cells, units):
    """Why `slots` (squares by unit) do not place `units` units on the board `cells`, or None."""
    if len(slots) != units:
        return (f"{len(slots)} squares for {units} units: expected {units}, heroes in --team order, then their "
                "subordinate units")
    off = [q for q in slots if q not in cells]
    return f"no square {off[0]} on the board (it has {sorted(cells)})" if off else None


def wins_text(wins, seeds, ms):
    """`W of S wins` and the mean time of the won seeds (`ms` is their sum)."""
    return f"{wins} of {seeds} wins, " + (f"mean winning time {ms / wins / 1000:.1f} s" if wins else "no winning time")


def artifact_text(template, swap):
    """Which artifact the best entry plays: the template's `template` (an id or None) or `swap` (id, level)."""
    if swap is not None:
        return f"artifact {swap[0]} (replaces the template's {template})" if template else f"artifact {swap[0]}"
    return f"artifact {template} (the template's)" if template else "no artifact"


def twin_lines(res, twin_teams, seeds):
    """The line that sets the best team with the twins beside the best without, or [] when no twins team was
    screened. Each side: its best final entry (all seeds), else its best team of the screen (first seed only)."""
    twin_teams = set(twin_teams)
    if not twin_teams:
        return []

    def side(wanted):
        entry = next((e for e in res["ranked"] if (e[0] in twin_teams) == wanted), None)
        if entry is not None:
            return f"{list(entry[0])} on {list(entry[1])}: {wins_text(entry[2][0], seeds, -entry[2][1])}"
        teams = [t for t in res["screen"] if (t in twin_teams) == wanted]
        if not teams:
            return "no such team"
        best = max(teams, key=res["screen"].get)
        return (f"{list(best)}: {'a win' if res['screen'][best][0] else 'no win'} on the first seed of the screen, "
                "not among the finalists")
    return [f"  best with the twins: {side(True)}; best without: {side(False)}"]


def first_failure(play, first):
    """`play(tasks)` with its entries cut to (result, damage, ms). A host failure's entry may have a fourth value, its
    error (type name, message) or None; the first failure in the tasks' order fills the empty dict `first`."""
    def run(tasks):
        got = [tuple(e) for e in play(tasks)]
        bad = next(((t, e) for t, e in zip(tasks, got) if e[0] is None), None)
        if bad and not first:
            (team, slots, seed, *_), entry = bad
            name, text = (entry[3] if len(entry) > 3 else None) or ("unknown error", "")
            first.update(team=list(team), slots=list(slots), seed=seed, type=name, message=text)
        return [e[:3] for e in got]
    return run


def failure_text(first):
    """One line for `first_failure`'s dict."""
    return (f"{first['team']} on {first['slots']}, seed {first['seed']}: {first['type']}"
            + (f": {first['message']}" if first["message"] else ""))


def _at(doc, *path):
    """The value at `path` in nested dicts, or `_MISSING`."""
    for k in path:
        if not isinstance(doc, dict) or k not in doc:
            return _MISSING
        doc = doc[k]
    return doc


def saved_differences(doc, inputs, run, group, arts):
    """The names of what decides a floor's result and is missing in the result file `doc` or not this run's:
    `DECIDING` against `inputs` and `run` (`floor_doc`'s), the engine (only LuaJIT is named), the artifacts tried against `arts` {(id, level)}, and
    `best` when the file has no wins to read. [] means the file is this run's own result."""
    want = {**inputs, "raid": run}
    pairs = [(name, _at(doc, "inputs", *path), _at(want, *path)) for name, path in DECIDING]
    off = [name for name, have, this in pairs if have is _MISSING or have != this]
    if _at(doc, "inputs", "engine") != _at(inputs, "engine"):
        off.append("engine")
    try:
        tried = {(a["artifact"], a["level"]) for a in doc["stages"][str(group)]["artifacts"][0]["ranking"]}
    except (KeyError, IndexError, TypeError):
        tried = None
    if tried != set(arts):
        off.append("artifacts")
    if not isinstance(_at(doc, "stages", str(group), "best", "wins"), int):
        off.append("best")
    return off


def floor_doc(inputs, run, floor, group, rule, enemy_level, cells, res, own, played, failure=None):
    """One floor's result file (the contract the site reads; module docstring). `inputs` holds what every floor of a
    run shares outside `inputs.raid` (battle, account, seed_list, seeds, size, pets, ults, key, pack_hash,
    captures), `run` the run's part of `inputs.raid` (raid, schedule, date, day, phase, baseline, cap, phase_floors,
    pool, funnel, screen, link_screen, top, place_max, final); `res` is `search_floor`'s and `own` the (bonus, cut) of
    the best team's own units. `slots`: one square per hero in `order`, then one per subordinate unit in
    `lineup.sub_units` order. `best.artifact` is None when the template's artifact stays. `played` is
    what was played: {"between_pairs", "twins" (`twin_cases`' dict with "heroes", or None), "not_placed"
    (`left_out`'s), "coverage" {team: `coverage`}, "between" {(team, slots): the hero ids between the twins, [] for
    nobody, None without the twins}, "units" {team: hero id by unit index}}. `failure` is `first_failure`'s dict or
    None."""
    n = inputs["seeds"]

    def row(sc):
        return {"wins": sc[0], "seeds": n, "damage": sc[2], "ms": -sc[1]}

    team, slots, swap, sc = res["best"]
    def covered(t):
        c = played["coverage"][t]
        return {"team": list(t), **{k: c[k] for k in ("placements", "screen", "place")},
                "classes": [{"between": [played["units"][t][i] for i in x["key"][2]],
                             **{k: x[k] for k in ("exist", "screen", "place")}} for x in c["classes"]]}

    teams = list(dict.fromkeys(e[0] for e in res["ranked"]))
    by_team = {t: next(e[2] for e in res["ranked"] if e[0] == t) for t in teams}
    stage = {"line": KIND, "name": str(group), "group": group, "rule": rule,
             "ranking": [{"team": list(t), **row(by_team[t])} for t in teams],
             "placed": [{"team": list(t), "order": list(t), "slots": list(p), **row(s), "pets": [],
                         "between": played["between"][t, p]}
                        for t, p, s, _ in res["ranked"]],
             "artifacts": [{"order": list(team),
                            "ranking": [{"artifact": a[0], "level": a[1], "wins": s[0], "damage": s[2], "ms": -s[1]}
                                        for a, s in res["artifacts"]]}],
             "best": {"team": list(team), "order": list(team), "slots": list(slots),
                      "artifact": swap[0] if swap else None, "level": swap[1] if swap else None, **row(sc),
                      "between": played["between"][team, slots]},
             "twins": played["twins"], "coverage": [covered(t) for t in teams], "not_placed": played["not_placed"]}
    counts = dict(res["counts"])
    failures = counts.pop("host_failures")
    part = {"raid": run["raid"], "schedule": run["schedule"], "date": run["date"], "day": run["day"],
            "phase": run["phase"], "floor": floor, "group": group, "enemy_level": enemy_level,
            "baseline": run["baseline"], "cap": run["cap"], "cut": own[1], "bonus": own[0],
            "factor": damage_factor(*own), "phase_floors": run["phase_floors"],
            "squares": {str(q): list(cells[q]) for q in sorted(cells)},
            "between_pairs": played["between_pairs"], "unverified": UNVERIFIED.split(": ", 1)[1],
            "pool": list(run["pool"]), "funnel": run["funnel"], "screen": run["screen"],
            "link_screen": run["link_screen"], "top": run["top"], "place_max": run["place_max"], "final": run["final"],
            "battles": counts, "host_failures": failures, "first_failure": failure or None}
    return {"inputs": {**inputs, "raid": part}, "stages": {str(group): stage}}


def report_lines(docs, date):
    """(lines, exit code) of `report` for `docs`, the result files of `date`: one line per floor of the phase,
    which is read from the files' `inputs.raid.phase_floors`, then the summary line. A floor without a file is
    `not played: the level cut is total` when its least cut is 1 or more in every file, else `not searched`. A file
    of another funnel version (`FUNNEL`) is named, not counted as searched, and gives exit 1. No file: `no
    result of <date>`, exit 1 (the phase's size is in the files)."""
    if not docs:
        return [f"no result of {date}"], 1
    parts = [d["inputs"]["raid"] for d in docs]
    if len({(r["raid"], r["phase"]) for r in parts}) > 1:
        return [f"the result files of {date} are of more than one raid or phase"], 1
    docs = {r["floor"]: d for r, d in zip(parts, docs)}   # after the check: two phases have the same floors
    lines, won, other = [], [], 0
    for floor, enemy, _ in parts[0]["phase_floors"]:
        head = f"floor {floor} (enemy level {enemy}): "
        doc = docs.get(floor)
        if doc is None:
            total = all(cut >= 1 for r in parts for f, _, cut in r["phase_floors"] if f == floor)
            lines.append(head + ("not played: the level cut is total; UNVERIFIED" if total else "not searched"))
            continue
        r = doc["inputs"]["raid"]
        if r.get("funnel") != FUNNEL:
            other += 1
            lines.append(f"floor {floor}: result file of another funnel version: search it again (--redo)")
            continue
        stage = doc["stages"][str(r["group"])]
        best = stage["best"]
        cov = next(c for c in stage["coverage"] if c["team"] == best["team"])
        if best["wins"]:
            won.append(floor)
        art = f"artifact {best['artifact']}" if best["artifact"] is not None else "the template's artifact"
        lines.append(head + f"damage x{r['factor']:.3f}, searched: best {best['order']} on {best['slots']}, {art}: "
                     f"{wins_text(best['wins'], best['seeds'], best['ms'])}; placements played "
                     f"{cov['place']} of {cov['placements']}; UNVERIFIED")
    lines.append(f"floors with a team that wins at least one seed: {len(won)} of {len(docs) - other} searched; "
                 f"highest: {max(won) if won else 'none'}")
    return lines, 1 if other else 0


def validate_lines(floor, teams, twin_teams, units_of, table, seed, sizes, links, lists_of, all_of, top, final):
    """The lines of `validate` for one floor. `table` {(team, placement, seed): entry} holds every placement
    `all_of(team)` of every team on `seed`; the exhaustive ranking is the teams by their best placement (`score`; equal
    scores keep team order). First the table's best entry; then for each screen size of `sizes`, and with teams in
    `twin_teams` for each value of `links`, the funnel on the table with `lists_of(team, size, link)` (`team_lists`):
    the rank of its best team in that ranking, whether it finds a win, and the rank of its placement among all of that
    team's (1 + those with a higher score); then for each twins team the heroes (`units_of(team)`: hero ids by unit
    index) between the twins in its best placement and the rank of its best placement with nobody between."""
    scores = {t: {p: score([table[t, p, seed]]) for p in all_of(t)} for t in teams}
    first = {t: max(scores[t], key=scores[t].get) for t in teams}   # equal scores: the first placement
    ranking = sorted(teams, key=lambda t: scores[t][first[t]], reverse=True)
    any_win = any(e[0] == 1 for e in table.values())

    def rank(t, p):
        return 1 + sum(v > scores[t][p] for v in scores[t].values())

    lead = ranking[0]
    result, damage, ms = table[lead, first[lead], seed]
    lines = [f"floor {floor}: the table's best: {list(lead)} on {list(first[lead])}: "
             + entry_text(result, damage, ms)]
    for m, j in itertools.product(sizes, links if twin_teams else links[:1]):
        ranked, _, _ = funnel(teams, lambda t: lists_of(t, m, j)[0], lambda t: lists_of(t, m, j)[1],
                              lambda tasks: [table[x] for x in tasks], [seed], top, final)
        team, slots, got, _ = ranked[0]
        found = "none exists" if not any_win else "yes" if got[0] else "no"
        lines.append(f"screen {m}{f', link {j}' if twin_teams else ''}: rank of the funnel's best team in the "
                     f"exhaustive ranking: {ranking.index(team) + 1} of {len(teams)}; the funnel finds a win: {found}; "
                     f"its best placement ranks {rank(team, slots)} of {len(scores[team])} of that team's")
    for t in twin_teams:
        linked = linked_by(lists_of(t, sizes[0], links[0])[2])
        ids = [units_of(t)[i] for i in linked.get(first[t], ())]
        alone = max((p for p in scores[t] if p not in linked), key=scores[t].get, default=None)
        lines.append(f"  team {list(t)}: best of {len(scores[t])} placements has {ids or 'nobody'} between the twins; "
                     + ("no placement has nobody between" if alone is None else
                        f"its best with nobody between ranks {rank(t, alone)} of {len(scores[t])}"))
    return lines


# ---- check ----

CHECK_TIDS = (1, 2, 3)    # plain heroes, as the other engine checks field them (tools.check_hits)
CHECK_LEVEL = 240         # their level, as OPT-60's check_hits run gives it; ASSUMED the level under a season level
CHECK_TEAMS = ("below", "inside", "above")

# The wrapper. `ed.override(old, new)` calls `new(old, unit, ...)` (READ IN CODE: the script's `InitSkill`, which reads
# `RunBattleStartLogic` from this table at every battle), so the table's function is replaced once and stays.
_PROBE = """function()
  local t = ed.battleSkill and ed.battleSkill.Tower_lvadddmgbuff
  if not t then return false end
  if not t.__raid_check then
    local orig = t.RunBattleStartLogic
    t.RunBattleStartLogic = function(base, unit, ...)
      local got = table.pack(orig(base, unit, ...))
      local units = {}
      for _, u in ipairs(ed.BattleEngine:ForEachAliveUnit(1)) do
        units[#units + 1] = {common = u:IsCommonUnit() and true or false, epLevel = u.epLevel, quality = u.quality}
      end
      RAID_CHECK_SEEN = {dmgadd = unit.dmgadd, dmglow = unit.dmglow, units = units}
      return table.unpack(got, 1, got.n)
    end
    t.__raid_check = true
  end
  return true
end"""


class CheckError(Exception):
    """`check` cannot go on: the warm-up battle failed or left no script to wrap."""


def check_heroes(kind, lower, upper):
    """The three plain heroes of one `check` battle under a standard level `lower`..`upper`: `below` (season level
    0, quality 13), `inside` (`lower + 10`, quality 15) or `above` (`upper + 50`, quality 17)."""
    ep, quality = {"below": (0, 13), "inside": (lower + 10, 15), "above": (upper + 50, 17)}[kind]
    return [{"tid": t, "level": CHECK_LEVEL, "quality": quality, "epLevel": ep} for t in CHECK_TIDS]


def check_floors(cfg, raid):
    """[(Phase, DisplayFloor, floor id, BattleGroupID, StdLv id, lower, upper)] of the floors of `raid` that have a
    group in the pack, by phase and floor, each with the standard level of the last day of its phase. ValueError
    for a raid the config lacks, a raid with no group in the pack, a floor that does not resolve (`floor_problem`)
    and what `std_limits` refuses."""
    r = cfg["raids"].get(raid)
    if r is None or not r["floors"]:
        raise ValueError(f"TowerRaidFloor has no raid {raid}")
    floors = r["floors"]
    schedules = {s for s, x in cfg["schedules"].items() if x == raid}
    plan = []
    for fid in sorted(floors, key=lambda f: (floors[f][0], floors[f][1], f)):
        phase, disp, group, _ = floors[fid]
        if group not in cfg["groups"]:
            continue
        why = floor_problem(cfg, raid, fid, schedules)
        if why:
            raise ValueError(f"raid {raid} phase {phase} floor {disp}: {why}")
        if phase not in r["phases"]:
            raise ValueError(f"raid {raid} phase {phase} floor {disp}: TowerRaidPhase has no phase {phase}")
        plan.append((phase, disp, fid, group, *std_limits(cfg, raid, last_day(r["phases"], phase))))
    if not plan:
        raise ValueError(f"raid {raid}: none of its {len(floors)} floors has a group in the pack")
    return plan


def effect_equal(has_effect, enemy_level, seen):
    """Whether what the wrapper stored in one battle is the rule's. `seen` is {"dmgadd", "dmglow", "units": [{"common",
    "epLevel", "quality"}]} or None when it stored nothing. On a floor with effect 91 both values equal `level_cut`
    of the units the engine listed as common units, compared with `==`, and nothing stored is not equal; on a floor
    without the effect only nothing stored is equal."""
    if not has_effect:
        return seen is None
    if seen is None:
        return False
    units = [u for u in seen["units"] if u["common"]]
    want = level_cut(enemy_level, [u["epLevel"] for u in units], [u["quality"] for u in units])
    return (seen.get("dmgadd"), seen.get("dmglow")) == want


def install_probe(lua):
    """Wrap the effect script's `RunBattleStartLogic` on runtime `lua` (once; a second call changes nothing). False
    when the script is not loaded yet: it loads in the first battle that uses it."""
    return bool(lua.eval(_PROBE)())


def _check_battle(lua, group, heroes, std, rule, seed):
    """One battle of plain `heroes` against `group` with `stdLvID` `std` (and `attrRuleID` `rule` when above 0):
    ((result, damage), what the wrapper stored or None). A host failure raises RuntimeError or ValueError."""
    from gamelab.sim import host
    msg = host.stage(lua, group, heroes, seed)
    msg["data"]["stdLvID"] = std
    if rule:
        msg["data"]["attrRuleID"] = rule
    lua.globals().RAID_CHECK_SEEN = None
    with modes.quiet():
        got = host.run(lua, msg, ults=host.default_ults(lua, group)[0])
    seen = lua.globals().RAID_CHECK_SEEN
    return (got.get("result", 0), got.get("damage", 0)), (host.to_py(seen) if seen is not None else None)


class _Player:
    """Plays `check`'s battles on one runtime that has the wrapper. `warm` (group, heroes, std, rule) is the warm-up
    battle that loads the script, or None for a raid none of whose floors has the effect (nothing is wrapped and
    nothing is ever stored). After a host error the runtime is rebuilt and the wrapper installed the same way."""

    def __init__(self, lua, warm, seed):
        self.warm, self.seed = warm, seed
        self._start(lua)

    def _start(self, lua=None):
        from gamelab.sim import host
        if lua is None:
            with modes.quiet():
                lua = host.new_runtime()
                host.load(lua)
        self.lua = lua
        if self.warm is None:
            return
        try:
            _check_battle(lua, *self.warm, self.seed)
        except (RuntimeError, ValueError) as e:
            raise CheckError(f"the warm-up battle (BattleGroup {self.warm[0]}) failed: {e}") from e
        if not install_probe(lua):
            raise CheckError(f"the warm-up battle (BattleGroup {self.warm[0]}) did not load the effect script: "
                             "nothing to wrap")

    def __call__(self, group, heroes, std, rule=0):
        try:
            return _check_battle(self.lua, group, heroes, std, rule, self.seed)
        except (RuntimeError, ValueError):
            self._start()   # a Lua error leaves the engine mid-battle
            raise


def check_rows(cfg, plan, play):
    """One row per battle of `check` for `check_floors`' `plan`: per floor the three teams of CHECK_TEAMS and `rule`,
    the `inside` team under the group's default rule. `play(group, heroes, std, rule)` gives ((result, damage), what
    the wrapper stored or None); its RuntimeError or ValueError is a host failure: `got` None and the text in
    `error`. A row: phase, floor, group, kind, rule, effect (the field has effect 91), enemy_level, want_ep (the
    heroes' season level after the clamp), heroes (how many), got, seen, error."""
    rows = []
    for phase, disp, _, group, std, lower, upper in plan:
        g = cfg["groups"][group]
        for kind in CHECK_TEAMS + ("rule",):
            heroes = check_heroes("inside" if kind == "rule" else kind, lower, upper)
            rule = g["rule"] if kind == "rule" else 0
            got = seen = error = None
            try:
                got, seen = play(group, heroes, std, rule)
            except (RuntimeError, ValueError) as e:
                error = str(e)
            rows.append({"phase": phase, "floor": disp, "group": group, "kind": kind, "rule": rule,
                         "effect": EFFECT in g["effects"], "enemy_level": g["enemy_level"],
                         "want_ep": std_clamp(heroes[0]["epLevel"], lower, upper), "heroes": len(heroes),
                         "got": got, "seen": seen, "error": error})
    return rows


def check_counts(rows):
    """(lines, problems) of `check` from `check_rows`' rows: the six lines, and one text per battle or floor that
    keeps a required line from being full (host failures first, then in line order). The partial-cut line is
    reported and never a problem."""
    def where(r):
        return f"phase {r['phase']} floor {r['floor']} (BattleGroup {r['group']}), {r['kind']}"

    battles = [r for r in rows if r["kind"] != "rule"]
    failed = [f"{where(r)}: host failure: {r['error']}" for r in rows if r["got"] is None]
    off, wrong, hit, differ = [], [], [], []
    played = at = units = unread = same = bare = total = total_zero = part = part_hit = 0
    for r in battles:
        seen = r["seen"]
        played += r["got"] is not None
        if r["effect"]:
            listed = seen["units"] if seen else []
            ok = sum(u["epLevel"] == r["want_ep"] for u in listed)
            at += ok
            units += max(len(listed), r["heroes"])
            if r["got"] is not None and (ok < len(listed) or len(listed) < r["heroes"]):
                off.append(f"{where(r)}: {ok} of {max(len(listed), r['heroes'])} units at season level "
                           f"{r['want_ep']}" + (f" (the engine has {sorted({u['epLevel'] for u in listed})})"
                                                if listed else " (nothing was stored)"))
        else:
            unread += 1
        if r["got"] is None:
            continue
        if effect_equal(r["effect"], r["enemy_level"], seen):
            same += 1
            bare += not r["effect"]
        elif seen is None:
            wrong.append(f"{where(r)}: the wrapper stored nothing on a floor with field effect {EFFECT}")
        elif not r["effect"]:
            wrong.append(f"{where(r)}: the wrapper stored a value on a floor without field effect {EFFECT}")
        else:
            common = [u for u in seen["units"] if u["common"]]
            want = level_cut(r["enemy_level"], [u["epLevel"] for u in common], [u["quality"] for u in common])
            wrong.append(f"{where(r)}: the engine has ({seen.get('dmgadd')}, {seen.get('dmglow')}), the rule gives "
                         f"{want}")
        cut = seen.get("dmglow") if seen else (None if r["effect"] else 0)
        if cut is None:
            continue
        if cut >= 1:
            total += 1
            total_zero += r["got"][1] == 0
            if r["got"][1] != 0:
                hit.append(f"{where(r)}: damage {r['got'][1]} under a cut of {cut}")
        else:
            part += 1
            part_hit += r["got"][1] > 0
    by_floor = {}
    for r in rows:
        by_floor.setdefault((r["phase"], r["floor"], r["group"]), {})[r["kind"]] = r
    equal = 0
    for (phase, disp, group), kinds in by_floor.items():
        a, b = kinds.get("inside"), kinds.get("rule")
        if a is None or b is None or a["got"] is None or b["got"] is None:
            continue   # a host failure, already a problem
        if a["got"] == b["got"]:
            equal += 1
        else:
            differ.append(f"phase {phase} floor {disp} (BattleGroup {group}): rule 0 gives result and damage "
                          f"{a['got']}, rule {b['rule']} gives {b['got']}")
    lines = [f"host: {played} of {len(battles)} battles played, {len(failed)} failures",
             f"standard level: {at} of {units} units at the clamp"
             + (f"; {unread} battles on floors without field effect {EFFECT}: units not read" if unread else ""),
             f"field effect {EFFECT}: {same} of {len(battles)} battles at the rule's two values"
             + (f" ({bare} on floors without the effect: no value stored)" if bare else ""),
             f"total cut: damage 0 in {total_zero} of {total} battles",
             f"partial or no cut: damage above 0 in {part_hit} of {part} battles",
             f"rule 0 equals the default rule: {equal} of {len(by_floor)} floors"]
    return lines, failed + off + wrong + hit + differ


# ---- reference ----

def data_differences(server, played):
    """The names, in field order, of the top-level fields in which two messages of one type differ. Names only."""
    return [f.name for f in server.DESCRIPTOR.fields if getattr(server, f.name) != getattr(played, f.name)]


def played_data(profile, d, heroes, roster, artifact):
    """The BtData `modes.rebuild` plays for the own battle `d`, from its `profile` (`lineup.battle_profile`): a copy
    with what `lineup._play` writes into it (READ IN CODE: `lineup._play`, the lines from `d.CopyFrom` to the
    artifact swap). shortcut: this re-states `_play` and nothing pins it to `_play`; it decides no
    count (it only names the fields of a battle that already differs). The first player's
    heroes are the login's (`roster` {tid: hero message}) for the server's team `heroes`; `seed` and `groupID` are
    the message's; with `artifact` (id, level) the player's `fairies` are that one. `attrRuleID` is the message's as
    well: when it is 0 the rebuild plays the default rule, which the engine takes by itself (10 of 10 battles
    equal), so that is not a difference of the profile."""
    p = type(profile).FromString(profile.SerializeToString())
    me = p.self.players[0]
    del me.heroes[:]
    for t in heroes:
        me.heroes.add().MergeFromString(roster[t].SerializeToString())
    p.seed, p.groupID, p.attrRuleID = d.seed, d.groupID, d.attrRuleID
    if artifact:
        del me.fairies[:]
        me.fairies.add(tid=artifact[0], level=artifact[1])
    return p


def profile_differences(acc, data0, out, d):
    """`data_differences` of the server's BtData `d` and what the rebuild played for it (`played_data`), for a battle
    `modes.rebuild` played: its heroes are in the login and its artifact is owned."""
    heroes, _, _, _, art = modes.recorded_team(out)
    owned = {f.tid: f.level for f in acc["user"].fairies}
    profile = lineup.battle_profile(data0, d.mode, d.stdLvID)
    return data_differences(d, played_data(profile, d, heroes, {h.tid: h for h in acc["user"].heroes},
                                           (art, owned[art]) if art else None))


# ---- the commands ----

def _now():
    return int(datetime.datetime.now(datetime.timezone.utc).timestamp())


def _config(fail):
    """(runtime, `read_raid_config`'s dict) on the hot-update pack; `fail(message)` refuses another pack."""
    lineup.need_hotupdate_pack("stellar-ascent", fail)  # before any runtime
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    with modes.quiet():
        lua = host.new_runtime()
        host.load(lua)
        cfg = read_raid_config(lua)
    return lua, cfg


def _account(args):
    """The account as `modes.dura` reads it (`accounts.read_account`, `modes.settle`); a refusal exits."""
    from gamelab.sim import host
    try:
        return modes.settle(args, accounts.read_account(args.captures, host.pool(), codec.request_key(),
                                                        acct=args.acct, uid=args.uid,
                                                        account_from=args.account_from or "auto"))
    except (ValueError, accounts.registry.AccountError) as e:
        modes.refuse(e)


def _read_day(lua, cfg, acc, date):
    """What `show` prints and what the commands after it start from: (`pick_day`'s result, the ids of the expired
    hires, which leave the roster, the roster [(tid, epLevel, quality)], `lineup.subordinate_tids`' function, `show`'s
    lines over the roster's units). ValueError as `pick_day` and `show_lines`."""
    user = acc["user"]
    pick = pick_day(cfg, {s.id: (s.openTs, s.closeTs) for s in user.schedules}, date, _now())
    hired = accounts.leave_out_expired_hires(acc, pick["when"], cfg=lua)
    subs_of = lineup.subordinate_tids(lua)
    roster = [(h.tid, h.epLevel, h.quality) for h in user.heroes]
    return pick, hired, roster, subs_of, show_lines(cfg, pick, effect_units(roster, subs_of), len(roster))


def floors(fail, out=print):
    """The `floors` command; returns the exit code."""
    _, cfg = _config(fail)
    lines, problems = floor_counts(cfg)
    for line in lines:
        out(line)
    if problems:
        print(f"raid: not full: {problems[0]}" + (f" ({len(problems) - 1} more)" if len(problems) > 1 else ""),
              file=sys.stderr)
        return 1
    return 0


def show(args, fail, out=print):
    """The `show` command after its arguments are parsed; returns the exit code. It plays nothing."""
    lua, cfg = _config(fail)
    acc = _account(args)
    try:
        pick, hired, _, _, lines = _read_day(lua, cfg, acc, args.date_value)
    except ValueError as e:
        print(f"raid: {e}", file=sys.stderr)
        return 1
    out(f"{acc['note']}; login of {Path(acc['user_dir']).name}, {modes.date_text(acc['user_ms'] // 1000)} UTC")
    modes.report_hires(acc, hired, out)
    for line in lines:
        out(line)
    return 0


def check(raid, seed, fail, out=print):
    """The `check` command; returns the exit code."""
    lua, cfg = _config(fail)
    try:
        plan = check_floors(cfg, raid)
        warm = next(((group, check_heroes("inside", lower, upper), std, 0)
                     for _, _, _, group, std, lower, upper in plan if EFFECT in cfg["groups"][group]["effects"]), None)
        rows = check_rows(cfg, plan, _Player(lua, warm, seed))
    except (ValueError, CheckError) as e:
        print(f"raid: {e}", file=sys.stderr)
        return 1
    lines, problems = check_counts(rows)
    out(f"raid {raid}: {len(plan)} floors, seed {seed}; a floor's battles: {', '.join(CHECK_TEAMS)}, and inside "
        "under the default rule")
    for line in lines:
        out(line)
    if problems:
        print(f"raid: not full: {problems[0]}" + (f" ({len(problems) - 1} more)" if len(problems) > 1 else ""),
              file=sys.stderr)
        return 1
    return 0


def reference(dirs, fail, out=print):
    """The `reference` command; returns the exit code."""
    lineup.need_hotupdate_pack("stellar-ascent", fail)  # before any runtime
    from google.protobuf import message_factory
    from gamelab.sim import host
    from tools import replay_battles
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    count, not_rebuilt = Counter(), Counter()
    cfg = srv = bt_msg = None
    for d in dirs:
        battles = list(modes.own_battles([d], pool, key, (RAID_MODE,)))
        if not battles:
            continue
        if cfg is None:
            bt_msg = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtMsg"))
            with modes.quiet():
                cfg = host.new_runtime()
                host.load(cfg)
        try:
            # a recorded battle is rebuilt with its own capture's login (as modes.check)
            acc = accounts.read_account([d], pool, key, account_from="none")  # a mixed folder: AccountError
            if acc["data"] is None:
                raise ValueError("no stage template")
            data0, _ = lineup.play_account(acc, "template")
            tpl_self = host.lua_shape(acc["up"].fields[0].self)
        except (ValueError, accounts.registry.AccountError):
            acc = None
        for _, _, i, _, data, o in battles:
            where = f"  {Path(d).name} #{i} group {data.groupID}"
            count["all"] += 1
            server, on_input = (o.result, o.damage), None
            try:
                if srv is None:
                    with modes.quiet():
                        srv = host.new_runtime()
                        host.load(srv)
                with modes.quiet():
                    got = host.run(srv, host.lua_shape(replay_battles.battle_msg(bt_msg, data, o)))
                on_input = (got.get("result", 0), got.get("damage", 0))
            except Exception:  # noqa: BLE001 - as modes.check: any failure is a battle the host does not reproduce
                srv = None  # a Lua error leaves the engine mid-battle: a fresh runtime for the next battle
            count["host"] += on_input == server
            if on_input != server:
                out(f"{where}: host on the server's input " + ("failed" if on_input is None else "differs"))
            if acc is None:
                verdict, rebuilt = "no template", None
            else:
                with modes.quiet():
                    verdict, rebuilt = modes.rebuild(acc, data0, cfg, tpl_self, o, data)
            if rebuilt is None:
                not_rebuilt[verdict] += 1
            elif rebuilt == server:
                count["rebuilt"] += 1
            else:
                names = profile_differences(acc, data0, o, data)
                out(f"{where}: rebuilt differs; BtData fields that differ from the profile: "
                    f"{', '.join(names) or 'none'}")
    if not count["all"]:
        out(f"mode {RAID_MODE} (Stellar Ascent): 0 own battles recorded: UNVERIFIED")
        return 0
    out(f"mode {RAID_MODE} (Stellar Ascent): host on the server's input equals the server in {count['host']} of "
        f"{count['all']}; rebuilt from the template and the login: {count['rebuilt']} of {count['all']}"
        + ("; not rebuilt: " + ", ".join(f"{k} {v}" for k, v in sorted(not_rebuilt.items())) if not_rebuilt else ""))
    return 0 if count["host"] == count["rebuilt"] == count["all"] else 1


# ---- the search (engine) ----

def _init_search(*args):
    """The pool's initializer: `lineup._init_worker` (no log: nothing reaches the history spool), then the output
    tap on the worker's host (`frontier._Tap`), which keeps a battle's output for its time. `_play` swallows a host
    error and starts a new runtime while it handles it (READ IN CODE: `lineup._play`, both `except` blocks), so the
    tap's `new_runtime` is where the error is kept: `error`, (type name, message on one line, cut to ERROR_CHARS)."""
    from tools import frontier
    lineup._init_worker(*args)
    tap = lineup._W["host"] = frontier._Tap(lineup._W["host"])

    def new_runtime():
        e = sys.exc_info()[1]
        if e is not None:
            tap.error = type(e).__name__, " ".join(str(e).split())[:ERROR_CHARS]
        return tap._host.new_runtime()
    tap.new_runtime = new_runtime


def _battle(task):
    """One battle in a worker: a `lineup._play` task (floor, group, rule, heroes, seed, (artifact id, level) or None,
    slots) -> (result, damage, the sum of `rounds[].battleMs` of the tap's last output). A host failure is
    (None, 0, 0, the tap's `error` or None). Nothing of `_play` is copied: its result and damage are `got[3]` and
    `got[4]`."""
    tap = lineup._W["host"]
    tap.error = None
    got = lineup._play(task)
    if got[3] is None:
        return None, 0, 0, tap.error
    return got[3], got[4], sum(r.get("battleMs") or 0 for r in (tap.last or {}).get("rounds") or ())


@contextlib.contextmanager
def _runner(init, workers):
    """A pool of `workers` processes, each with its own runtime (`_init_search` with `init`). Yields
    `play(floor, group, rule, tasks)`: the search's tasks (team, placement, seed[, (artifact id, level)]) as
    `lineup._play` tasks, one entry of `_battle` each, in the tasks' order."""
    with ProcessPoolExecutor(workers, initializer=_init_search, initargs=init) as ex:
        def play(floor, group, rule, tasks):
            jobs = [(floor, group, rule, t[0], t[2], t[3] if len(t) > 3 else None, t[1]) for t in tasks]
            return list(ex.map(_battle, jobs, chunksize=4))
        yield play


def _prepare(lua, acc, pool, groups, std):
    """What the battles need from the runtime, the login and the stage template, read once: {"init" (the workers'
    `lineup._init_worker` arguments: the work folder, the template as a mode-81 BtData with `stdLvID` `std`
    (`lineup.battle_profile`), the team template with the pool's subordinate units, the roster, the ults), "account"
    (`lineup.account_info`), "team" (that team template), "cells" {group: `lineup.group_cells`}, "ults", "owned"
    {artifact: level}, "template" (the template's artifact id and level, or (None, None)), "season_of" {artifact:
    SeasonType}, "seed" (the template's own)}. The player-wide parts are `lineup.play_account`'s default, as
    tools.lineup plays them. ValueError without a stage template and when the groups' default ults differ."""
    from gamelab.paths import work_dir
    from gamelab.sim import host
    if acc["data"] is None:
        raise ValueError(f"no stage.startBattleRound of {acc['note']} in the captures: the battles need a stage "
                         "template")
    data, parts = lineup.play_account(acc)
    tpl_self = host.lua_shape(acc["up"].fields[0].self)
    team = lineup.template_team(tpl_self, False)   # the default rule plays no camp pet (`shape_problem`)
    lineup.add_config_subs(team, lua, pool)
    ults = sorted({host.default_ults(lua, g)[0] for g in groups})
    if len(ults) != 1:
        raise ValueError(f"the floors' default ults differ ({ults}): run them separately (--floors)")
    owned = {f.tid: f.level for f in acc["user"].fairies}
    tpl_art = [f["fairyID"] for f in tpl_self.get("fairies", [])]
    level = {f.tid: f.level for f in data.self.players[0].fairies}
    rows = lineup.artifact_rows(lua, sorted(set(owned) | set(tpl_art)))
    init = (str(work_dir()), lineup.battle_profile(data, RAID_MODE, std).SerializeToString(), team,
            {h.tid: h.SerializeToString() for h in acc["user"].heroes}, ults[0])
    return {"init": init, "account": lineup.account_info(acc, parts, data), "team": team,
            "cells": {g: lineup.group_cells(lua, g) for g in groups}, "ults": ults[0], "owned": owned,
            "template": (tpl_art[0], level.get(tpl_art[0])) if tpl_art else (None, None),
            "season_of": {a: r[0] for a, r in rows.items()}, "seed": data.seed}


def _workers(given):
    """(workers, how they were chosen): `--workers`, else `run_cost.workers_why()` as tools.lineup uses it (a
    GAMELAB_WORKERS that is not a positive integer exits)."""
    from tools import run_cost
    if given is not None:
        return given, "--workers"
    try:
        return run_cost.workers_why()
    except run_cost.WorkersError as e:
        sys.exit(str(e))


def _write(path, doc, out):
    """Write a result file: `lineup.write_json` under a temporary name, then a rename, so a stopped run leaves no
    half file under the name a restart skips."""
    tmp = path.with_name(path.name + ".tmp")
    with contextlib.redirect_stdout(io.StringIO()):   # its `saved` line would name the temporary file
        lineup.write_json(tmp, doc)
    os.replace(tmp, path)
    out(f"saved {path}")


def _setup(args, fail, out):
    """What `search`, `validate` and `play` share before their own plan: the config, the account, the day
    (`show`'s lines, printed here), the pool, the chosen floors and the engine's inputs. Returns a dict, or
    the exit code 1 when the day, the template or the artifacts refuse. A pool or a floor the account or the phase does
    not have goes to `fail` (exit 2): they are known only once the login and the config are read, before any battle."""
    lua, cfg = _config(fail)
    acc = _account(args)
    try:
        pick, hired, roster, subs_of, lines = _read_day(lua, cfg, acc, args.date_value)
        std = std_limits(cfg, pick["raid"], pick["day"])
    except ValueError as e:
        print(f"raid: {e}", file=sys.stderr)
        return 1
    try:
        pool = pick_pool([(h.tid, h.quality, h.gs) for h in acc["user"].heroes], set(hired), args.pool_ids,
                         args.with_ids, args.pool_size, "--team" if args.cmd == "play" else "--pool")
        floors = pick_floors(pick["floors"], args.floor_range)
    except ValueError as e:
        fail(str(e))
    try:
        prep = _prepare(lua, acc, pool, [f[3] for f in floors], std[0])
        arts = [] if args.artifacts == "none" else lineup.artifact_candidates(
            prep["owned"], prep["season_of"], prep["template"][0], args.artifact_ids)
        by_tid = {t: (std_clamp(ep, std[1], std[2]), quality) for t, ep, quality in roster}
        units = effect_units([(t, *by_tid[t]) for t in pool], subs_of)
        _, cuts = floor_cuts(cfg, pick["raid"], pick["floors"], pick["day"], units)
    except ValueError as e:
        print(f"raid: {e}", file=sys.stderr)
        return 1
    out(f"{acc['note']}; login of {Path(acc['user_dir']).name}, {modes.date_text(acc['user_ms'] // 1000)} UTC")
    modes.report_hires(acc, hired, out)
    for line in lines:
        out(line)
    return {"cfg": cfg, "pick": pick, "std": std, "pool": pool, "floors": floors, "prep": prep, "arts": arts,
            "by_tid": by_tid, "units": len(units), "cuts": {disp: (enemy, cut) for disp, enemy, _, cut, _ in cuts},
            "date": datetime.datetime.fromtimestamp(pick["when"], datetime.timezone.utc).date()}


def _coverages(lists, free):
    """{team: `coverage`} of `lists` {team: `team_lists`}; teams that share their lists share the count."""
    seen, out = {}, {}
    for t, got in lists.items():
        if id(got) not in seen:
            screen, place, classes = got
            seen[id(got)] = coverage(classes, screen, place, math.perm(len(free), len(screen[0])))
        out[t] = seen[id(got)]
    return out


def _saved(path, inputs, run, group, arts):
    """(what keeps the result file `path` from standing for this run, as text, or None; its best entry's wins)."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return f"cannot be read ({type(e).__name__})", 0
    off = saved_differences(doc, inputs, run, group, arts)
    if off:
        return f"differs from this run in: {', '.join(off)}", 0
    return None, doc["stages"][str(group)]["best"]["wins"]


def search(args, fail, out=print):
    """The `search` command after its arguments are parsed; returns the exit code."""
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    from tools import run_cost
    s = _setup(args, fail, out)
    if isinstance(s, int):
        return s
    cfg, pick, std, pool, prep = s["cfg"], s["pick"], s["std"], s["pool"], s["prep"]
    tpl, level = prep["team"], {t: v[0] for t, v in s["by_tid"].items()}
    quality = {t: v[1] for t, v in s["by_tid"].items()}
    seeds = args.seed_list or seed_list(prep["seed"], args.seeds)
    others = [a for a in s["arts"] if a[0] != prep["template"][0]]
    teams = list(itertools.combinations(pool, SHAPE[1]))
    twin_teams = [t for t in teams if lineup.twin_heroes(tpl, t)]
    try:
        folder = ensure_outside_repo(args.out_dir if args.out_dir else modes.results_folder(args))
    except InsideRepoError as e:
        fail(str(e))
    workers, how = _workers(args.workers)
    out(f"pool: {len(pool)} heroes {pool}, {s['units']} units with their subordinates; {len(teams)} teams of "
        f"{SHAPE[1]}, {len(twin_teams)} with the twins; {len(seeds)} seeds {seeds}; {len(others)} other artifacts "
        f"{[a for a, _ in others]}")
    inputs = {"battle": {"kind": KIND, "std_level": std[0], "mode": RAID_MODE}, "account": prep["account"],
              "seed_list": list(seeds), "seeds": len(seeds), "size": SHAPE[1], "pets": False, "ults": prep["ults"],
              "key": "time", "pack_hash": lineup.pack_hash(), "captures": [str(c) for c in args.captures],
              **luajit.stamp()}
    run = {"raid": pick["raid"], "schedule": pick["schedule"], "date": str(s["date"]), "day": pick["day"],
           "phase": pick["phase"], "baseline": std[1], "cap": std[2],
           "phase_floors": [[f[0], *s["cuts"][f[0]]] for f in pick["floors"]], "pool": pool, "funnel": FUNNEL,
           "screen": args.screen, "link_screen": args.link_screen, "top": args.top, "place_max": args.place_max,
           "final": args.final}
    tried = {prep["template"], *others}
    plans, closed, saved, stale, total = [], [], {}, 0, 0
    try:
        for disp, _, _, group in s["floors"]:
            enemy, cut = s["cuts"][disp]
            cells = prep["cells"][group]
            free = lineup.front_to_back(cells, sorted(cells))
            head = f"floor {disp} (enemy level {enemy}): least cut of the pool {cut:.2f}"
            path = folder / f"{KIND}-{s['date']}-p{pick['phase']}-f{disp:02d}.json"
            if cut >= 1:
                closed.append((disp, group, head, free))
                total += 1
                out(f"  {head}: not searched, 1 battle to check that the level cut is total")
            elif path.exists() and not args.redo:
                why, wins = _saved(path, inputs, run, group, tried)
                if why:
                    stale += 1
                    out(f"floor {disp}: the result file {path.name} {why}")
                else:
                    saved[disp] = wins
                    out(f"floor {disp}: the result file {path.name} exists: skipped (--redo searches the floor again)")
            else:
                cache = {}
                lists = {t: team_lists(tpl, cells, free, t, args.screen, args.place_max, args.link_screen, cache)
                         for t in teams}
                covs = _coverages(lists, free)
                for t in teams:
                    problem = coverage_problem(covs[t])
                    if problem:
                        print(f"raid: floor {disp}: the funnel would not play {problem} of team {list(t)}",
                              file=sys.stderr)
                        return 1
                n = plan_counts([(c["screen"], c["place"] - c["screen"]) for c in covs.values()], len(seeds), args.top,
                                args.final, len(others))
                total += n["total"]
                plans.append((disp, group, enemy, path, cells, free, lists, covs))
                out(f"  {head}; screen {n['screen']:,}, place at most {n['place']:,}, confirm at most "
                    f"{n['confirm']:,}, artifact {n['artifact']:,}: at most {n['total']:,} battles")
                if twin_teams:
                    out(link_line([covs[t] for t in twin_teams]))
    except ValueError as e:   # a team with more units than the floor has squares
        print(f"raid: {e}", file=sys.stderr)
        return 1
    out(f"at most {total:,} battles: {len(plans)} floors to search, {len(closed)} to check; {workers} workers ({how}); "
        f"ults {prep['ults']}")
    if args.plan:
        out(run_cost.sleep_line_for_plan())
    if stale:
        print(f"raid: {stale} result files are not this run's (above): nothing was played; give another --out-dir, or "
              "--redo to search the floors again and replace their files", file=sys.stderr)
        return 2
    if args.plan:
        return 0
    failures, won = 0, []
    with contextlib.ExitStack() as stack:
        out(stack.enter_context(run_cost.keep_awake()))
        play = stack.enter_context(_runner(prep["init"], workers))
        # every floor the skip rule leaves out first: a wrong rule stops the command before any search
        high = tuple(sorted(pool, key=lambda t: -level[t])[:SHAPE[1]])   # a stable sort: ties by pool order
        for disp, group, head, free in closed:
            slots = tuple(free[:len(lineup.team_units(tpl, high))])
            first = {}
            res, damage, _ = first_failure(lambda tasks: play(disp, group, cfg["groups"][group]["rule"], tasks),
                                           first)([(high, slots, seeds[0])])[0]
            if res is None or damage != 0:
                print(f"raid: the skip rule is wrong on floor {disp}: "
                      + (f"the check battle failed in the host: {failure_text(first)}" if res is None else
                         f"damage {damage} under a least cut of {s['cuts'][disp][1]:.2f}"), file=sys.stderr)
                return 1
            out(f"{head}: the level cut is total (1 battle: damage 0)")
        for disp, group, enemy, path, cells, free, lists, covs in plans:
            g = cfg["groups"][group]
            first, seen = {}, {}
            start = time.monotonic()   # for the printed rate only
            res = search_floor(teams, lambda t: lists[t][0], lambda t: lists[t][1],
                               first_failure(lambda tasks: play(disp, group, g["rule"], tasks), first), seeds,
                               args.top, args.final, prep["template"], others, seen)
            secs = time.monotonic() - start
            team, slots, swap, sc = res["best"]
            units = lineup.team_units(tpl, team)   # a subordinate carries its hero's level and quality
            own = (level_cut(enemy, [level[t] for t in units], [quality[t] for t in units])
                   if EFFECT in g["effects"] else (0, 0))
            n = res["counts"]
            out(f"floor {disp}: best {list(team)} on {list(slots)}, {artifact_text(prep['template'][0], swap)}: "
                f"{wins_text(sc[0], len(seeds), -sc[1])}; teams with a winning placement in the screen: "
                f"{sum(1 for v in res['screen'].values() if v[0])} of {len(teams)}; host failures "
                f"{n['host_failures']}; battles {n['total']:,}, {n['total'] / max(secs, 1e-9):.1f} per second")
            if first:
                out(f"  host failures {n['host_failures']}, the first: {failure_text(first)}")
            for line in twin_lines(res, twin_teams, len(seeds)):
                out(line)
            by_index = {t: lineup.team_units(tpl, t) for t in teams}
            twins = twin_cases(seen, lambda t: lists[t][2], twin_teams, by_index.get) if twin_teams else None
            missed = left_out(teams, res["screen"], args.top, seen)
            for line in played_lines(twins, covs[team], missed, len(teams)):
                out(line)
            between = {(t, p): [by_index[t][i] for i in linked_by(lists[t][2]).get(p, ())] if t in twin_teams else None
                       for t, p, _, _ in res["ranked"]}   # the best entry is the first of them
            played = {"between_pairs": between_pairs(cells, free),
                      "twins": twins and {"heroes": [h for h, _, _ in lineup.twin_heroes(tpl, pool)], **twins},
                      "not_placed": missed, "coverage": covs, "between": between, "units": by_index}
            _write(path, floor_doc(inputs, run, disp, group, g["rule"], enemy, cells, res, own, played, first), out)
            failures += n["host_failures"]
            if sc[0]:
                won.append(disp)
    old = [disp for disp, wins in saved.items() if wins]
    out(f"floors with a team that wins at least one seed: {len(won)} of {len(plans)} searched now, {len(old)} of "
        f"{len(saved)} already saved; highest: {max(won + old, default='none')}")
    out(UNVERIFIED)
    return 1 if failures else 0


def validate(args, fail, out=print):
    """The `validate` command after its arguments are parsed; returns the exit code. It writes nothing."""
    from tools import run_cost
    s = _setup(args, fail, out)
    if isinstance(s, int):
        return s
    cfg, pool, prep = s["cfg"], s["pool"], s["prep"]
    tpl, seed = prep["team"], prep["seed"]
    teams = list(itertools.combinations(pool, SHAPE[1]))
    twin_teams = [t for t in teams if lineup.twin_heroes(tpl, t)]
    workers, how = _workers(args.workers)
    out(f"pool: {len(pool)} heroes {pool}; {len(teams)} teams of {SHAPE[1]}; seed {seed}; screens "
        f"{list(args.screen_sizes)}, {f'link screens {args.link_sizes}, ' if twin_teams else ''}top {args.top}, "
        f"final {FINAL}, place-max {PLACE_MAX}; {workers} workers ({how})")
    floors, over = [], None
    for disp, _, _, group in s["floors"]:
        cells = prep["cells"][group]
        free = lineup.front_to_back(cells, sorted(cells))
        try:
            size = sum(math.perm(len(free), len(lineup.team_units(tpl, t))) for t in teams)
        except ValueError as e:   # a team with more units than the floor has squares
            print(f"raid: floor {disp}: {e}", file=sys.stderr)
            return 1
        out(f"floor {disp} (enemy level {s['cuts'][disp][0]}): the table is {size:,} battles")
        over = over or ((disp, size) if size > args.table_max else None)
        floors.append((disp, group, cells, free))
    if over:
        fail(f"floor {over[0]}: the table is {over[1]:,} battles, above --table-max {args.table_max:,}")
    failures = 0
    with contextlib.ExitStack() as stack:
        out(stack.enter_context(run_cost.keep_awake()))
        play = stack.enter_context(_runner(prep["init"], workers))
        for disp, group, cells, free in floors:
            cache, every = {}, {}

            def all_of(t, free=free, every=every):
                units = len(lineup.team_units(tpl, t))
                if units not in every:
                    every[units] = placements(free, units, math.inf)
                return every[units]

            def lists_of(t, m, j, cells=cells, free=free, cache=cache):
                return team_lists(tpl, cells, free, t, m, PLACE_MAX, j, cache)

            tasks = [(t, p, seed) for t in teams for p in all_of(t)]
            start = time.monotonic()   # for the printed rate only
            got = [tuple(e)[:3] for e in play(disp, group, cfg["groups"][group]["rule"], tasks)]
            secs = time.monotonic() - start
            bad = sum(e[0] is None for e in got)
            failures += bad
            out(f"floor {disp}: {len(tasks):,} battles, host failures {bad}, {len(tasks) / max(secs, 1e-9):.1f} per "
                "second")
            for line in validate_lines(disp, teams, twin_teams, lambda t: lineup.team_units(tpl, t),
                                       dict(zip(tasks, got)), seed, args.screen_sizes, args.link_sizes, lists_of,
                                       all_of, args.top, FINAL):
                out(line)
    return 1 if failures else 0


def play_line(floor, team, slots, between, entries):
    """`play`'s line for one team on `slots` with its `entries` by seed; `between` holds the hero ids between the twins
    (None: a team without them). The mean battle time leaves host failures out."""
    wins, ms, damage = score(entries)
    times = [t for r, _, t in entries if r is not None]
    link = "" if between is None else f", between the twins {between or 'nobody'}"
    return (f"floor {floor}: {list(team)} on {list(slots)}{link}: {wins_text(wins, len(entries), -ms)}; "
            + (f"mean battle time {sum(times) / len(times) / 1000:.1f} s" if times else "no battle time")
            + f"; damage {damage} over {len(entries)} seeds; host failures {len(entries) - len(times)}")


def play(args, fail, out=print):
    """The `play` command after its arguments are parsed; returns the exit code. It writes nothing."""
    from tools import run_cost
    s = _setup(args, fail, out)
    if isinstance(s, int):
        return s
    tpl, team = s["prep"]["team"], tuple(s["pool"])
    units = lineup.team_units(tpl, team)
    twins = tuple((e, sub) for _, e, sub in lineup.twin_heroes(tpl, team))
    for disp, _, _, group in s["floors"]:
        for slots in args.slot_lists:
            problem = slots_problem(slots, s["prep"]["cells"][group], len(units))
            if problem:
                fail(f"--slots {','.join(map(str, slots))}: floor {disp}: {problem}")
    seeds = args.seed_list or seed_list(s["prep"]["seed"], args.seeds)
    workers, how = _workers(args.workers)
    out(f"team {list(team)}, {len(units)} units with their subordinates; {len(seeds)} seeds {seeds}; "
        f"{len(s['floors']) * len(args.slot_lists) * len(seeds)} battles; {workers} workers ({how})")
    failures = 0
    with contextlib.ExitStack() as stack:
        out(stack.enter_context(run_cost.keep_awake()))
        run = stack.enter_context(_runner(s["prep"]["init"], workers))
        for disp, _, _, group in s["floors"]:
            tasks = [(team, slots, seed) for slots in args.slot_lists for seed in seeds]
            got = run(disp, group, s["cfg"]["groups"][group]["rule"], tasks)
            for i, slots in enumerate(args.slot_lists):
                part, first = slice(i * len(seeds), (i + 1) * len(seeds)), {}
                entries = first_failure(lambda _, part=part: got[part], first)(tasks[part])
                linked = linked_by(link_classes(s["prep"]["cells"][group], slots, len(units), twins)).get(slots, ())
                out(play_line(disp, team, slots, [units[k] for k in linked] if twins else None, entries))
                bad = sum(e[0] is None for e in entries)
                if first:
                    out(f"  host failures {bad}, the first: {failure_text(first)}")
                failures += bad
    out(UNVERIFIED)
    return 1 if failures else 0


def report(folder, date, out=print):
    """The `report` command; returns the exit code. No engine and no account: the result files of `date` only."""
    docs = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(Path(folder).glob(f"{KIND}-{date}-p*-f*.json"))]
    lines, code = report_lines(docs, date)
    for line in lines:
        out(line)
    return code


def _ids(text, option):
    """A comma-separated list of ids (`--pool`, `--with`, `--artifacts`, `--screens`, `--link-screens`, `--team`,
    `--slots`) -> [int], an empty text is no id; ValueError naming the option for anything else and for an id given
    twice."""
    try:
        out = [int(x) for x in text.split(",") if x.strip()]
    except ValueError:
        raise ValueError(f"{option} {text!r}: expected whole numbers separated by commas") from None
    if len(set(out)) != len(out):
        raise ValueError(f"{option}: {next(x for x in out if out.count(x) > 1)} is given twice")
    return out


def _run_options(sp):
    """The options `search`, `validate` and `play` share: the account's, the date and the workers."""
    sp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    sp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="as tools.lineup: where the login comes from")
    sp.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(sp)
    sp.add_argument("--date", default=None, metavar="YYYY-MM-DD",
                    help="UTC date (default: the last day of the phase open now)")
    sp.add_argument("--workers", type=int, default=None, metavar="W",
                    help="worker processes (default: as tools.lineup, GAMELAB_WORKERS or the cores)")


def _seed_options(sp):
    """The seeds of `search` and `play` (`_check_seeds`)."""
    sp.add_argument("--seeds", type=int, default=None, metavar="S",
                    help=f"how many seeds: the template's, then rng.battle_seeds (default {SEEDS})")
    sp.add_argument("--seed", type=int, action="append", default=None, metavar="N",
                    help="a seed to play, 2 to 4294967295; repeat for more (instead of --seeds)")


def _check_seeds(ap, args):
    """The checks of `_seed_options`, each `ap.error` (exit 2); sets `seed_list` and the default of `--seeds`."""
    if args.seeds is not None and args.seeds < 1:
        ap.error("--seeds must be 1 or more")
    if args.seed and args.seeds is not None:
        ap.error("--seed names the seeds: it does not go with --seeds")
    for x in args.seed or ():
        if not 2 <= x < 2 ** 32:   # 0 and 1 are fixed points of ed.rand (rng)
            ap.error("--seed must be 2 to 4294967295")
        if args.seed.count(x) > 1:
            ap.error(f"--seed {x} is given twice")
    args.seed_list = list(args.seed) if args.seed else None
    if args.seeds is None:
        args.seeds = SEEDS


def _check_play(ap, args):
    """`play`'s own checks before any runtime, each `ap.error` (exit 2); sets `pool_ids`, `slot_lists` and the values
    `_setup` reads."""
    try:
        team, slots = _ids(args.team, "--team"), [tuple(_ids(x, "--slots")) for x in args.slots]
    except ValueError as e:
        ap.error(str(e))
    if len(team) != SHAPE[1]:
        ap.error(f"--team: {len(team)} heroes, a team has {SHAPE[1]}")
    twice = next((x for x in slots if slots.count(x) > 1), None)
    if twice is not None:
        ap.error(f"--slots {','.join(map(str, twice))} is given twice")
    args.top = args.pool = None
    _check_run(ap, args)
    _check_seeds(ap, args)
    args.pool_ids, args.slot_lists = team, slots
    args.with_ids, args.pool_size, args.artifacts, args.artifact_ids = None, POOL_SIZE, "none", None


def _check_run(ap, args):
    """The checks `search`, `validate` and `play` share, each `ap.error` (exit 2) before any runtime; sets `date_value`,
    `floor_range` and `pool_ids`."""
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    try:
        args.date_value = modes.parse_date(args.date) if args.date is not None else None
        lineup.check_account_from(args.account_from)
        args.floor_range = parse_floors(args.floors) if args.floors is not None else None
        args.pool_ids = _ids(args.pool, "--pool") if args.pool is not None else None
    except ValueError as e:
        ap.error(str(e))
    if args.pool_ids is not None and len(args.pool_ids) < SHAPE[1]:
        ap.error(f"--pool: {len(args.pool_ids)} heroes, fewer than a team of {SHAPE[1]}")
    for name in ("top", "workers"):
        if getattr(args, name) is not None and getattr(args, name) < 1:
            ap.error(f"--{name} must be 1 or more")


def _check_search(ap, args):
    """`search`'s own checks, each `ap.error` (exit 2) before any runtime; sets `with_ids`, `artifact_ids`,
    the default of `--pool-size` and the seeds (`_check_seeds`)."""
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    if args.pool is not None and (args.pool_size is not None or args.with_ is not None):
        ap.error("--pool names the whole pool: it does not go with --pool-size or --with")
    try:
        args.with_ids = _ids(args.with_, "--with") if args.with_ is not None else None
        args.artifact_ids = (_ids(args.artifacts, "--artifacts") or None
                             if args.artifacts not in (None, "none") else None)
    except ValueError as e:
        ap.error(str(e))
    if args.pool_size is None:
        args.pool_size = POOL_SIZE
    elif args.pool_size < SHAPE[1]:
        ap.error(f"--pool-size {args.pool_size}: fewer pool heroes than a team of {SHAPE[1]}")
    if args.with_ids is not None and len(args.with_ids) > args.pool_size:
        ap.error(f"--with names {len(args.with_ids)} heroes, more than --pool-size {args.pool_size}")
    for name in ("screen", "link_screen", "final", "place_max"):
        if getattr(args, name) is not None and getattr(args, name) < 1:
            ap.error(f"--{name.replace('_', '-')} must be 1 or more")
    _check_seeds(ap, args)
    if args.redo and args.plan:
        ap.error("--redo does not go with --plan: a plan plays nothing")
    if args.out_dir is not None:
        try:
            ensure_outside_repo(args.out_dir)
        except InsideRepoError as e:
            ap.error(str(e))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.raid", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("floors", help="count what the config holds: unlock conditions, floor groups, standard levels")
    sp = sub.add_parser("show", help="the account's open phase, the day's standard level and each floor's level cut")
    sp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    sp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="as tools.lineup: where the login comes from")
    sp.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(sp)
    sp.add_argument("--date", default=None, metavar="YYYY-MM-DD",
                    help="UTC date (default: the last day of the phase open now)")
    cp = sub.add_parser("check", help="count the engine facts on every floor of a raid, with plain heroes")
    cp.add_argument("--raid", type=int, required=True, metavar="R", help="the raid id (TowerRaid)")
    cp.add_argument("--seed", type=int, default=None, metavar="N",
                    help="the battle seed, 2 to 4294967295 (default: the first of rng.battle_seeds)")
    rp = sub.add_parser("reference", help="the own mode-81 battles of capture folders against the host")
    rp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    se = sub.add_parser("search", help="per floor of the open phase, a team of three and its squares")
    _run_options(se)
    se.add_argument("--floors", default=None, metavar="A[-B]", help="floors to search (default: the open phase's)")
    se.add_argument("--pool", default=None, metavar="IDS", help="exactly these heroes, separated by commas")
    se.add_argument("--pool-size", type=int, default=None, metavar="N",
                    help=f"heroes in the pool (default {POOL_SIZE}): the --with heroes, then the best owned")
    se.add_argument("--with", dest="with_", default=None, metavar="IDS",
                    help="heroes the pool must hold (default: the owned twins; '' for none)")
    se.add_argument("--screen", type=int, default=SCREEN, metavar="M",
                    help=f"placements a team is screened on (default {SCREEN})")
    se.add_argument("--link-screen", type=int, default=LINK_SCREEN, metavar="J",
                    help="for a twins team, screened placements more per link class and pair of twin squares (default "
                         f"{LINK_SCREEN})")
    se.add_argument("--top", type=int, default=TOP, metavar="K", help=f"teams that are placed (default {TOP})")
    se.add_argument("--place-max", type=int, default=PLACE_MAX, metavar="P",
                    help=f"most placements of a placed team; above it a spread sample (default {PLACE_MAX})")
    se.add_argument("--final", type=int, default=FINAL, metavar="F",
                    help=f"entries played on every seed, at most {PER_TEAM} a team (default {FINAL})")
    _seed_options(se)
    se.add_argument("--artifacts", default=None, metavar="IDS|none",
                    help="artifacts to try on the best entry (default: the owned ones of the template's season)")
    se.add_argument("--out-dir", default=None, metavar="DIR",
                    help="where the result files go (default: the account's modes folder); outside the repository")
    se.add_argument("--plan", action="store_true", help="print the battle counts and play nothing")
    se.add_argument("--redo", action="store_true",
                    help="search a floor again though its result file exists, and replace the file")
    va = sub.add_parser("validate", help="the funnel against every placement of every team of a small pool")
    _run_options(va)
    va.add_argument("--floors", required=True, metavar="A[-B]", help="the floors to play")
    va.add_argument("--pool", required=True, metavar="IDS", help="the heroes, separated by commas")
    va.add_argument("--screens", default=",".join(map(str, SCREENS)), metavar="M,M,..",
                    help=f"the screen sizes to compare (default {','.join(map(str, SCREENS))})")
    va.add_argument("--link-screens", default=str(LINK_SCREEN), metavar="J,J,..",
                    help=f"the --link-screen values to compare for a pool with the twins (default {LINK_SCREEN})")
    va.add_argument("--top", type=int, default=TOP, metavar="K", help=f"teams that are placed (default {TOP})")
    va.add_argument("--table-max", type=int, default=TABLE_MAX, metavar="N",
                    help=f"most battles of one floor's table (default {TABLE_MAX})")
    pl = sub.add_parser("play", help="one team on given squares: a controlled comparison")
    _run_options(pl)
    pl.add_argument("--floors", required=True, metavar="A[-B]", help="the floors to play")
    pl.add_argument("--team", required=True, metavar="IDS", help=f"the {SHAPE[1]} heroes, separated by commas")
    pl.add_argument("--slots", required=True, action="append", metavar="SQUARES",
                    help="a square per unit, separated by commas: the heroes in --team order, then their subordinate "
                         "units; repeat to compare placements")
    _seed_options(pl)
    pp = sub.add_parser("report", help="one line per floor of the phase from the result files of a date")
    pp.add_argument("folder", help="the folder of the result files")
    pp.add_argument("--date", required=True, metavar="YYYY-MM-DD", help="the UTC date the files were searched for")
    args = ap.parse_args(argv)
    if args.cmd == "report":
        try:
            date = modes.parse_date(args.date)
        except ValueError as e:
            ap.error(str(e))
        return report(args.folder, date)
    if args.cmd == "search":
        _check_run(ap, args)
        _check_search(ap, args)
        return search(args, ap.error)
    if args.cmd == "validate":
        _check_run(ap, args)
        try:
            args.screen_sizes = _ids(args.screens, "--screens")
            args.link_sizes = _ids(args.link_screens, "--link-screens")
        except ValueError as e:
            ap.error(str(e))
        if not args.screen_sizes or min(args.screen_sizes) < 1 or args.table_max < 1:
            ap.error("--screens needs sizes of 1 or more, and --table-max must be 1 or more")
        if not args.link_sizes or min(args.link_sizes) < 1:
            ap.error("--link-screens needs values of 1 or more")
        args.with_ids, args.pool_size, args.artifacts, args.artifact_ids = None, POOL_SIZE, "none", None
        return validate(args, ap.error)
    if args.cmd == "play":
        _check_play(ap, args)
        return play(args, ap.error)
    if args.cmd == "floors":
        return floors(ap.error)
    if args.cmd == "check":
        from gamelab.sim import rng
        if args.raid < 1:
            ap.error("--raid must be 1 or more")
        if args.seed is not None and not 2 <= args.seed < 2 ** 32:   # 0 and 1 are fixed points of ed.rand (rng)
            ap.error("--seed must be 2 to 4294967295")
        return check(args.raid, rng.battle_seeds(1)[0] if args.seed is None else args.seed, ap.error)
    if args.cmd == "reference":
        return reference(args.captures, ap.error)
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    try:
        args.date_value = modes.parse_date(args.date) if args.date is not None else None
        lineup.check_account_from(args.account_from)
    except ValueError as e:
        ap.error(str(e))
    return show(args, ap.error)


if __name__ == "__main__":
    sys.exit(main())
