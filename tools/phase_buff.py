"""The Apex stage's daily buff for a date, and its replacement in a battle template (OPT-15).

Why: the template tools.lineup and tools.share_image play is a captured `stage.startBattleRound` reply, whose
`BtPlayerSet.buffs` carries the daily buff (98 or 97) at the level of the capture day. The level rises by one a
day, so a template played a day later is one level below what the formation screen shows.

The client's rule, READ IN CODE (decompiled hot-update game_common3, `GetSeasonEndlessBuffData`, with game_base
`ed.Time.DaysBetween` and `GetSeasonPhaseTS`):
- phase = the player's current season phase (`ed.GetSeasonPhase`, READ IN CODE, decompiled game_common2 lines
  45856-45915): the ipairs index of the first `SeasonPhase[season]` row with `now >= OpenTs and (now <= CloseTs or
  index == #rows)`, so the last phase has no end (`phase_at` does the same);
- start = max(`SeasonPhase[season][phase].OpenTs`, the server's season open time);
- day = `DaysBetween(start, now) + 1`;
- row = the last row of `StageEpEndlessBuff[phase]` (sorted by `Days`) with `Days <= day`, none before the first;
- buff = `{id row.Buffid, params [row.BuffParam]}`.
`ed.Time.DaysBetween(a, b)` turns both times into calendar dates with `os.date("!*t")` (UTC), rebuilds each as that
date at 00:00:00 (`ed.date2UTCTime`) and divides the difference by 86400: whole UTC calendar days
(READ IN CODE, game_base). Season 108 (config as decoded from the hot-update pack): phase 1 opens 2026-09-23 07:00
UTC, phase 2 2026-11-01 00:00, phase 3 2026-12-06 00:00; `StageEpEndlessBuff` phases 1 and 2 use buff 98, phase 3
uses 97, `BuffParam` 1 at day 17, plus one a day, then the cap repeats: phase 1 has 22 rows (days 17-38) capped at
20, phase 2 has 19 rows (days 17-35) capped at 18 from day 34, phase 3 has 39 rows (days 17-55) capped at 35
(MEASURED, the hot-update config).
MEASURED (18 of 18 recorded stage battles): `btrecord.queryBtRecord` mode 17 records (other players' stage battles,
own captures; each has a `ts`) carry the daily buff the rule gives at `ts`, including a day
with no buff and times near midnight UTC; tests/test_phase_buff.py checks it on real data.

ASSUMED: the server's season open time is not later than the phase's `OpenTs`, so start = `OpenTs` (it is unknown
offline; a later server open would make the day, and the level, lower).
Applying the current phase's buff to a stage of another phase's line is the client's display rule (the formation
screen shows the player's current phase's buff whichever line is picked); that the server's battle does the same is
ASSUMED. `line_warning` says so, and says what is played when no row is due (from 2026-12-06 the default `now` on a
phase-2 line is phase 3 day 1: no daily buff).

Regular lines (OPT-16): line 2 (EpBaseNormal, "regular AFK", stages 80001-80900, BattleAttrRule 4) and line 3
(EpBaseSpecial, "regular Phantimal", 800001-801800, rule 9) are in no `SeasonPhase` row (those hold lines 7-12,
MEASURED, season 108). READ IN CODE (decompiled hu_game_common3 `GetSeasonEndlessBuffData` line 2738, `IsInSeasonEndless`
hu_game_common3:3796 / hu_game_module3:165543, `GetEndlessBuffInfo` hu_game_module3:162296-162500, built only for
`IsEpEndlessStageLineType`, lines 7-12): the daily endless buff shows only while the player is in the season's endless
state (phase point >= the phase's StageLimit), when the client offers the Apex lines instead of the regular ones, and
regular lines get no field skill. So a regular stage is played with no daily buff by default (`--buff-date auto`).
An explicit date, `now` or epoch still applies the current phase's buff to it, `template` keeps the template's. What
the server sends in `BtPlayerSet.buffs` for a regular-line battle is ASSUMED.

    .venv/bin/python -m tools.phase_buff [--season 108] [--when now|YYYY-MM-DD|<epoch>]
"""
import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple, Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

REGULAR_LINES = (2, 3)  # Stage.StageLineType of regular AFK (EpBaseNormal) and regular Phantimal (EpBaseSpecial)
DAILY_BUFFS = (97, 98)  # StageEpEndlessBuff.Buffid across the phases of season 108
DAY = 86400


class Buff(NamedTuple):
    season: int
    phase: int
    day: int
    id: Optional[int]  # None: no row is due yet (before the first row's day)
    param: Optional[int]


def epoch(when):
    """Seconds since the epoch for a datetime (naive = UTC) or a number of seconds."""
    if isinstance(when, datetime):
        return int((when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp())
    return int(when)


def days_between(start, when):
    """`ed.Time.DaysBetween`: whole UTC calendar days from `start` to `when` (both epoch seconds)."""
    return epoch(when) // DAY - epoch(start) // DAY


def pick_row(rows, day):
    """The last of `rows` ({"days", "id", "param"}), sorted by days, whose days <= `day`; None before the first."""
    row = None
    for r in sorted(rows, key=lambda r: r["days"]):
        if r["days"] <= day:
            row = r
        else:
            break
    return row


def phase_at(phases, when):
    """The row of `phases` ({"phase", "open", "close", "lines"}) that `ed.GetSeasonPhase` picks for `when`: the first,
    in phase order, with `open <= t` and (`t <= close` or it is the last phase, which has no end); else None."""
    t = epoch(when)
    rows = sorted(phases, key=lambda p: p["phase"])
    return next((p for i, p in enumerate(rows, 1) if t >= p["open"] and (t <= p["close"] or i == len(rows))), None)


def phase_buff(config, when, season=None, server_open=None):
    """Buff(season, phase, day, id, param) for `when` (datetime or epoch seconds), or None when no phase of the
    season is open then. `config` is load_config's; `server_open` the server's season open time when known."""
    p = phase_at(config["phases"], when)
    if p is None:
        return None
    start = max(p["open"], server_open or 0)
    day = days_between(start, when) + 1
    row = pick_row(config["buffs"].get(p["phase"], []), day)
    return Buff(season if season is not None else config.get("season", 0), p["phase"], day,
                row["id"] if row else None, row["param"] if row else None)


def line_warning(config, buff, line):
    """A sentence when stage line `line` is not one of the buff's phase's lines, else ''."""
    if buff is None or line is None:
        return ""
    if line in REGULAR_LINES:
        played = f"buff {buff.id} level {buff.param}" if buff.id is not None else f"no daily buff (none due on day {buff.day})"
        return (f"stage line {line} is a regular line, in no season phase (the phases hold lines 7-12): played with the"
                f" current phase {buff.phase}'s {played} because it was asked for; the client shows no daily buff on"
                f" regular lines and what the server sends is ASSUMED")
    own = next((p for p in config["phases"] if p["phase"] == buff.phase), None)
    if own is None or line in own["lines"]:
        return ""
    owner = [p["phase"] for p in config["phases"] if line in p["lines"]]
    played = f"buff {buff.id} level {buff.param}" if buff.id is not None else f"no daily buff (none due on day {buff.day})"
    return (f"stage line {line} belongs to phase {owner[0] if owner else '?'}, not the current phase {buff.phase}: "
            f"played with the current phase's {played}, the client's display rule (ASSUMED for the server)")


def load_config(lua, season):
    """{"season", "phases": [{phase, open, close, lines}], "buffs": {phase: [{days, id, param}]}} for `season`
    from the hosted runtime's `SeasonPhase` and `StageEpEndlessBuff` configs."""
    table = lua.eval("""function(season)
      pcall(function() ed.ConfigMgr:LoadConfigFile('SeasonPhase') end)
      pcall(function() ed.ConfigMgr:LoadConfigFile('StageEpEndlessBuff') end)
      local phases, buffs = {}, {}
      for i, r in ipairs(config.SeasonPhaseTable[season] or {}) do
        local lines = {}
        for _, l in ipairs(r.StageLineType) do lines[#lines + 1] = l end
        phases[#phases + 1] = {i, r.OpenTs, r.CloseTs, lines}
      end
      for phase, rows in pairs(config.StageEpEndlessBuffTable or {}) do
        for _, r in pairs(rows) do buffs[#buffs + 1] = {phase, r.Days, r.Buffid, r.BuffParam} end
      end
      return phases, buffs
    end""")(season)
    phases = [{"phase": int(p[1]), "open": int(p[2]), "close": int(p[3]), "lines": [int(p[4][i]) for i in range(1, len(p[4]) + 1)]}
              for p in (table[0][i] for i in range(1, len(table[0]) + 1))]
    buffs = {}
    for b in (table[1][i] for i in range(1, len(table[1]) + 1)):
        buffs.setdefault(int(b[1]), []).append({"days": int(b[2]), "id": int(b[3]), "param": int(b[4])})
    return {"season": season, "phases": phases, "buffs": buffs}


def stage_season_line(lua, stage):
    """(SeasonType, StageLineType) of a `Stage` row, or (None, None)."""
    r = lua.eval("""function(id)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
      local r = config.StageTable[id]
      if not r then return nil end
      return r.SeasonType, r.StageLineType
    end""")(stage)
    return (int(r[0]), int(r[1])) if r else (None, None)


def template_buff(buffs):
    """(id, params) of the first daily buff (97 or 98) in `buffs` (BtBuff entries), else None."""
    return next(((b.id, list(b.params)) for b in buffs if b.id in DAILY_BUFFS), None)


def played(mode, buff, tpl):
    """(buff id, level, mode) of the daily buff a run plays, as tools.stage_pngs keys it and the history logs it.
    `mode`, `buff` and `tpl` are what `resolve` and `template_buff` return: `template` plays the template's own
    buff (level None when its params are empty), `none` plays none, `computed` plays `buff` (None: none due)."""
    if mode == "template":
        return (tpl[0], tpl[1][0] if tpl[1] else None, mode) if tpl else (None, None, mode)
    return (buff.id, buff.param, mode) if buff and mode == "computed" else (None, None, mode)


def apply_buff(buffs, buff):
    """Replace the daily buffs (id 97 or 98) of `buffs` (the repeated `BtPlayerSet.buffs` field) with `buff`: the
    first one is rewritten in place, any others dropped, and the entry is appended when the template had none; the
    entry goes when no row is due (`buff.id` None) or `buff` is None. Other buffs keep their order."""
    entries, placed = [], False
    for b in buffs:
        if b.id in DAILY_BUFFS:
            if buff is not None and buff.id is not None and not placed:
                entries.append((buff.id, [buff.param]))
                placed = True
        else:
            entries.append((b.id, list(b.params)))
    if buff is not None and buff.id is not None and not placed:
        entries.append((buff.id, [buff.param]))
    del buffs[:]
    for i, params in entries:
        buffs.add(id=i, params=params)


def parse_when(text):
    """'now' -> the clock, 'YYYY-MM-DD' -> that day's 12:00 UTC, an integer -> epoch seconds. (Noon: any time of the
    day gives the same day number, and a date has no more meaning than the day.)"""
    if text == "now":
        return int(time.time())
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return int(datetime.strptime(text, "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc).timestamp())
    except ValueError:
        raise ValueError(f"--buff-date: auto, now, template or YYYY-MM-DD, not {text!r}") from None


def describe(buff, tpl):
    """One line for what a tool plays: the computed buff against the template's `tpl` ((id, params) or None)."""
    had = f"template had {tpl[0]} level {tpl[1][0] if tpl[1] else '?'}" if tpl else "template had none"
    if buff is None:
        return f"no season phase is open on that date: daily buff removed ({had})"
    if buff.id is None:
        return f"phase {buff.phase} day {buff.day}: no daily buff due yet, removed ({had})"
    return f"phase {buff.phase} day {buff.day}: buff {buff.id} level {buff.param} ({had})"


def split_auto(spec):
    """(auto, when) for a `--buff-date` spec: `auto` (the default) and `auto@<epoch>` are auto with `now` or that
    clock reading; any other spec is not auto and is its own `when`."""
    if spec == "auto":
        return True, "now"
    if spec.startswith("auto@"):
        return True, spec[5:]
    return False, spec


def resolve(lua, spec, stage, tpl):
    """(mode, Buff or None, text, config) for `--buff-date` `spec` and the stage whose season picks the config.
    mode 'template' keeps the template's buff (text names it, config None); 'none' removes the daily buff (`auto` on
    a regular line, see the docstring: config is None, apply_buff(buffs, None) does it); else 'computed' (the text
    then ends with `line_warning` when the stage's line is not the current phase's). `auto` on any other line is
    `now`. `tpl` as template_buff."""
    if spec == "template":
        return ("template", None,
                "template's own daily buff: " + (f"{tpl[0]} level {tpl[1][0] if tpl[1] else '?'}" if tpl else "none"),
                None)
    auto, when = split_auto(spec)
    season, line = stage_season_line(lua, stage)
    if season is None:
        raise ValueError(f"stage {stage} is not in the Stage config")
    if auto and line in REGULAR_LINES:
        had = f"template had {tpl[0]} level {tpl[1][0] if tpl[1] else '?'}" if tpl else "template had none"
        return ("none", None,
                f"stage line {line} is a regular line: no daily buff, removed ({had}); the client shows the endless"
                f" buff only in the endless state, which offers the Apex lines (what the server sends is ASSUMED;"
                f" --buff-date now or a date applies it)", None)
    config = load_config(lua, season)
    buff = phase_buff(config, parse_when(when), season)
    warn = line_warning(config, buff, line)
    return "computed", buff, describe(buff, tpl) + (f"; warning: {warn}" if warn else ""), config


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--season", type=int, default=108)
    ap.add_argument("--when", default="now", help="now, YYYY-MM-DD or epoch seconds")
    args = ap.parse_args(argv)
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    cfg = load_config(lua, args.season)
    print(describe(phase_buff(cfg, parse_when(args.when), args.season), None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
