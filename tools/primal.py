"""Primal Lord (MegaBoss, battle mode 36): the mode's inputs, its scorer, the back test, `show` and the climb from
the top players' shared lineups with its pet pass (OPT-59 steps B1, B3 and B4).

    python -m tools.primal back-test <captures> [...]
    python -m tools.primal show <captures> [...] --acct NAME [--state DIR ...] [--account-from ...] [--uid N]
        [--boss ID] [--date YYYY-MM-DD] [--pool-share X | --hp-left N]
    python -m tools.primal climb <captures> [...] --acct NAME [--start own|share:K|FILE] [--budget B]
        [--seeds S | --seed N ...] [--bench N] [--bench-heroes ID,ID,...] [--artifacts ID ...] [--moves LIST]
        [--order fixed|model] [--validate V] [--attempts K] [--no-pet-pass] [--workers N] [--out FILE]
        [the options of show]

Why: the mode had no adapter (docs/sim/optimizer.md row "Primal Lord"), and the existing ones do not fit it for three
reasons. The mode brief is in docs/sim/optimizer.md, "Primal Lord (OPT-59)"; "brief section N" below is a section of its
full text, which is game-derived and stays in the work folder.

- **The boss's HP is a server input.** All accounts of a district attack one boss whose HP pool the server keeps. The
  server writes the pool into the battle as `BtData.oppo.dyns`: one `msg.BtUnitDynSet` for the monster of the field's
  first wave, slot 1, with `dyn.hpLeft` (the pool now) and `dyn.hpMax` (`MegaBossDisplay.DisplayHP`). MEASURED
  (4 recorded battles): with that entry the battles rebuild to the recorded damage 4 of 4; `boss_dyn` writes
  it into the profile BtData, which `lineup._play` copies for every battle (READ IN CODE tools/lineup.py `_play`), so
  no shared file changes. The pool share does change the damage at low shares (1 team, 1 seed: 99% and 60% differ by
  under 1e-8, 10% is 7.4% higher), so a search plays the account's newest reading (`readings`, `newest_reading`).
- **The mode plays a camp pet.** Its group names no rule, so the category's default applies (rule 11, `UseCampPet`
  true: brief section 3). `modes.HuntScorer` refuses such a rule, so `LordScorer` is its own class over the same
  pieces: one engine start, the damage of `lineup._play` as the score. A team is `(heroes, squares, artifact)` with
  squares for the heroes and their second units only; the pet and its own unit stand on two reserved squares that
  `LordScorer.set_pets` writes into the template's `pet_start` (`lineup.split_slots` puts the pets there when the
  squares tuple has no pet entry).
  shortcut: two squares are reserved even for a team with no pet or a one-unit pet.
- **The window, the attempts and the pool come from the login**, not from a panel: the `Schedule` row of Type 6 with
  the login's schedule entry (`open_boss`), the `battleCD` counter (`attempts`), and the pool readings in the login
  push, `loadBossHp` and panel replies.

Runtime: Lua, in the hosted engine on the hot-update pack (`lineup.need_hotupdate_pack`). Nothing of the boss is
ported; Python builds the battle input and compares.

`back-test` rebuilds every own mode-36 battle of the folders from the account as of the battle (the newest login and
the newest stage template of the battle's own uid at or before the battle's `svrMs`, from one
`lineup.scan_captures`), the recorded team, squares, pet squares and artifact, the record's seed, group and rule, and
the record's own `hpLeft` with the config's `hpMax`. It prints one line per battle (no uid, no hero id) and then
`primal-lord: damage equal to the recorded battle: N of M; boss HP input equal to the recorded: K of M`, with
`; not rebuilt: {reason: count}` for the battles it could not rebuild and the `unreadable stream`s. Exit 0 only when
every battle is rebuilt with equal damage and an equal boss HP input, else 1. It reads no `--acct`.
`back-test CAPTURES --records` takes the stored records of the account's own battles instead (`tools.fetch_records run
--own`), with the login nearest in time from the folders and the fetch sessions (`tools.own_records.rebuild`); exit 0 only
when each has the server's damage, at least with the record's own hero rows, and an equal boss HP input.

`show` plays no battle. It prints the open boss (or `--boss`), its group, rule and ultimates, the fields and the team
size, the window with the day number, the pool share with its source and time, the boss's state, the free attempts
(today, until the end), the number of reward thresholds, the account's own recorded battles of the boss, and the
stored shared lineups of the boss's group as starts: `shared lineups: N distinct stored; mapped on the roster: M of N`
and one line per entry (`share:K`, best damage first) with its replacements and whether its pet is kept.

`climb` plays a start and, with `--budget` above 0, climbs from it (`tools.team_split.improve`, first improvement) on
one `LordScorer`: hero changes from the bench, artifact changes, square moves (`--moves`; `swap` needs two fields).

- **Starts.** `own`: the account's newest own battle of the mode, an expired hire replaced (`modes.hunt_swap_hired`).
  `share:K`: the K-th stored shared lineup of the group (`primal_starts.share_entries`: type 3, best damage first),
  mapped by `share_start`: `modes.hunt_share_spec`, then `primal_starts.keep_pet`, because a replacement by
  power alone changes the camps and so the pet. `FILE`: a result file of this
  command, with its team, reserved pet squares and seeds. Each goes through `modes.hunt_place`.
- **The usable roster** is the account's heroes the field allows, without its NPC and the expired hires. With
  `--bench-heroes` only the listed heroes and the start's own are used: the list is the bench in the order given and
  the only source of a replacement (docs/sim/optimizer.md, "The hero brief": the search fields briefed heroes only).
  Without it the bench is the heroes of the other stored entries (in most entries first, then power), then the
  roster by power. `--bench` cuts either.
- **The pet squares.** `primal_starts.reserve_pets` picks two squares from the start's listed pet squares; they leave
  the climb's free squares, so no hero stands on them.
- **The pet pass** (after the climb, unless `--no-pet-pass` or an interrupt; `pet_pass`). The climb never moves the
  pet, so afterwards every other placement of the best team's pet units (`primal_starts.pet_candidates`: the squares
  the team leaves free, ordered pairs for a pet with a unit) is played on the climb's seeds, in order, while the
  budget holds one more placement, and the best strictly higher sum is adopted. After an adoption, with budget left,
  one round of square moves runs on the free squares without the new pair (a hero may then take the pet's old
  square), and then a second and last pet pass. A team with no pet plays nothing. Scores are kept by (team, pet
  squares): a placement already played is compared without a battle.
  shortcut: no round of square moves follows the second pass.
- **The key** is the damage summed over the seeds (`modes.dream_sum`), a mean. The game ranks the best single battle,
  so every result also carries the best seed and the expected best of `--attempts` tries (`primal_starts.stats`).
  shortcut: the climb does not key on it: an upper statistic over 2 or 3 seeds would chase lucky seeds. `--validate V`
  plays the start and the best on V held-out seeds (`winprob.fresh_seeds`) and reports the same three numbers there.
- **Output.** `primal-lord: damage per seed: start X -> best Y over S seeds; battles N of budget B; stopped: ...;
  accepted A; host failures F` (after the pet pass: the best is the final team on its final pet squares, the battles
  are every battle after the start), a line per accepted move (an adopted placement is the move `pet squares (a, b)
  -> (c, d)`), a line per pet pass (`pet pass: tried T placements, adopted a, b (+x%)`, `..., none better` or `pet
  pass: no pet in this team`; `; the budget ended the pass with N placements not tried` follows when it did), the
  best team's damage and battle seconds per seed, the validation line (the start on
  the start's pet squares, the best on its own), `against:` (the account's own best recorded battle of the boss, the
  lowest stored shared lineup, the reward thresholds the mean passes; the held-out mean when validated), a line per
  hired hero in the best team,
  and `result: <path>`. With `--budget` 0 the line says `stopped: no search was asked for` and there is no pet pass
  (the file's `stop` is `budget`). The file (`--out`, else `<results folder>/primal-lord-<boss>-<start>.json`, written
  by `modes.hunt_write`; a name the site would not serve is refused before any battle, `served_name`) carries `mode: primal-lord`, the boss with its unit id (`boss_unit`, from the config:
  `boss_unit`; the site names the boss from it), the boss HP played and its source, the team with its `pets` as
  played and its `pet_squares` (the two reserved squares, also where the team fields one pet unit or none: `--start
  FILE` reserves them again; `squares` never holds a pet square), per-seed `damage` and `secs`, `stats`, the start,
  and `validation`;
  `pet_battles` are the battles of the pet passes (part of `battles`), `stop` is `budget` when a pet pass ran out,
  and each `evaluated` entry names the reserved pair it was played on (`pet_squares`).
  Exit 0; 2 for a bad argument or an unusable start, before any battle; 1 when the start scores nothing (nothing
  written); 130 after Ctrl-C (the best so far is written with `stop` `interrupted`).

ASSUMED, each named where it is used: a push carries no server time, so its reading takes the time of the nearest
reply in its stream (`reading_time`); the window's end is `DebriefDays` (brief section 1: it fits the one boss
measured); the free attempts refresh at 00:00 UTC with none carried over (`ParamCD[61]`: `RefreshHour` 0, `AccMax`
equal to `PeriodAdd`, READ IN CONFIG; MEASURED on 4 panel replies, brief section 3).

Offline: local files and local engine battles only. `back-test` and `show` write nothing; `climb` writes its result
file outside the repository and no battle history (`lineup._init` is started without a log).
"""
import argparse
import datetime
import json
import math
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.learn.order import MoveOrder  # noqa: E402
from gamelab.server import codec  # noqa: E402
from gamelab.web import modes as web_modes  # noqa: E402
from tools import accounts, lineup, modes, primal_starts, replay_battles, score_pool, team_split  # noqa: E402

MODE = 36            # enumx BattleMode_MegaBoss_Boss_Single (brief section 1)
SCHEDULE_TYPE = 6    # enumx ScheduleType_MegaBoss: `Schedule.ParamID` is the boss id
TICKET_CD = 61       # enumx ParamCD MegaBossDailyTicket: the free attempts
STATE_DEAD = 3       # enumx MegaBossState_Dead
STATES = {0: "none", 1: "not created", 2: "alive", 3: "dead"}   # enumx MegaBossState
TEAM_MAX = 5         # READ IN CONFIG: `BattleField.MaxHeroNumber` of the one boss field read (brief section 3)
DAY = 86400
KINDS = {"login": "login push", "hp": "loadBossHp reply", "panel": "panel reply"}
READ = ("cs_common.Dn_MegaBoss", "mega_boss.Dn_LoadBossHp", "mega_boss.Dn_OpenPanel")


# ---- config ----

def read_config(lua):
    """The mode's config through the client's tables (`ed.ConfigMgr:LoadConfigFile`, `ed.getDataTable`, as
    `modes.read_hunt_config`): {"bosses": {boss: {"group": `MegaBoss.BossGroupID`, "type": `MegaBossType` (1 server,
    2 district), "season": `SeasonType`, "hp_max": `MegaBossDisplay.DisplayHP` (0 with no row), "thresholds": the
    sorted `Damage` values of `MegaBossBattleReward[boss]`}}, "schedules": {schedule id: (ParamID, ActiveDays,
    DebriefDays)} of the `Schedule` rows of Type 6, "cd": {"init", "max", "add", "hour"} of `ParamCD[61]`}. Whole
    numbers come back as Python `int`: the pool is above 2^53, so the Lua side hands over its integer subtype."""
    f = lua.eval("""function(stype, cd)
      for _, n in ipairs{'MegaBoss', 'MegaBossDisplay', 'MegaBossBattleReward', 'Schedule', 'ParamCD'} do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      local function whole(x)
        if type(x) ~= 'number' then return 0 end
        return math.tointeger(x) or x
      end
      local bosses, hps, rewards, rows = {}, {}, {}, {}
      for id, r in pairs(ed.getDataTable('MegaBoss') or {}) do
        bosses[#bosses + 1] = {whole(id), whole(r.BossGroupID), whole(r.MegaBossType), whole(r.SeasonType)}
      end
      for id, r in pairs(ed.getDataTable('MegaBossDisplay') or {}) do
        hps[#hps + 1] = {whole(id), whole(r.DisplayHP)}
      end
      for id, rs in pairs(ed.getDataTable('MegaBossBattleReward') or {}) do
        for _, r in pairs(rs) do rewards[#rewards + 1] = {whole(id), whole(r.Damage)} end
      end
      for id, r in pairs(ed.getDataTable('Schedule') or {}) do
        if r.Type == stype then
          rows[#rows + 1] = {whole(id), whole(r.ParamID), whole(r.ActiveDays), whole(r.DebriefDays)}
        end
      end
      local c = (ed.getDataTable('ParamCD') or {})[cd] or {}
      return bosses, hps, rewards, rows, {whole(c.InitTimes), whole(c.AccMax), whole(c.PeriodAdd), whole(c.RefreshHour)}
    end""")
    bosses, hps, rewards, rows, cd = f(SCHEDULE_TYPE, TICKET_CD)
    out = {int(v[1]): {"group": int(v[2]), "type": int(v[3]), "season": int(v[4]), "hp_max": 0, "thresholds": []}
           for v in bosses.values()}
    for v in hps.values():
        if int(v[1]) in out:
            out[int(v[1])]["hp_max"] = int(v[2])
    for v in rewards.values():
        if int(v[1]) in out:
            out[int(v[1])]["thresholds"].append(int(v[2]))
    for b in out.values():
        b["thresholds"].sort()
    return {"bosses": out,
            "schedules": {int(v[1]): (int(v[2]), int(v[3]), int(v[4])) for v in rows.values()},
            "cd": {"init": int(cd[1]), "max": int(cd[2]), "add": int(cd[3]), "hour": int(cd[4])}}


def first_wave(cfg, group):
    """The first entry of `BattleField.MonsterWaveIDs` of field 1 of BattleGroup `group`, read as `lineup._play` reads
    the waves it sends (tools/lineup.py `_play`): the `waveID` of the boss's unit key. ValueError when there is none."""
    w = cfg.eval("""function(gid)
      local L = ed.lookupBattleConfig
      local f = L('BattleGroup', 'FieldIDs', gid)
      local w = f and f[1] and L('BattleField', 'MonsterWaveIDs', f[1])
      return w and w[1] and (math.tointeger(w[1]) or w[1]) or nil
    end""")(group)
    if w is None:
        raise ValueError(f"BattleGroup {group} has no monster wave on its first field")
    return int(w)


def boss_unit(cfg, group):
    """The boss's unit id, which `climb` writes into its result file as `boss_unit` so that the site can name the boss
    (`gamelab/web/modes_pages.py` `lord_boss`; the site cache has no table from a MegaBoss id to a unit): the first
    non-zero entry of `BattleMonsterWave.MonsterIDList` of the field's first wave (`first_wave`). That is the monster
    whose HP `boss_dyn` writes (that wave, slot 1), found as `gamelab/web/build.py` finds the boss of a Dream Realm or
    Dream Hunt group. READ IN CONFIG (hot-update pack, 2026-12-23): each of the 22 `MegaBoss` groups lists exactly one
    monster there, equal to its field's `BattleField.MonsterIDList`. None when the wave lists none."""
    u = cfg.eval("""function(wave)
      local ok, ids = pcall(ed.lookupBattleConfig, 'BattleMonsterWave', 'MonsterIDList', wave)
      if not ok or type(ids) ~= 'table' then return nil end
      for i = 1, #ids do
        if type(ids[i]) == 'number' and ids[i] ~= 0 then return math.tointeger(ids[i]) or ids[i] end
      end
      return nil
    end""")(first_wave(cfg, group))
    return int(u) if u else None


def team_size(cfg, group, limits):
    """The most heroes of a team on field 1 of `group`: `BattleField.MaxHeroNumber` (READ IN CONFIG, brief section 3:
    5 for the boss read), cut to the formation limit's maximum (`modes.hunt_max_heroes`); `TEAM_MAX` with no row."""
    n = cfg.eval("""function(gid)
      local f = ed.lookupBattleConfig('BattleGroup', 'FieldIDs', gid)
      local n = f and f[1] and ed.lookupBattleConfig('BattleField', 'MaxHeroNumber', f[1])
      return type(n) == 'number' and (math.tointeger(n) or n) or nil
    end""")(group)
    n = int(n) if n and n > 0 else TEAM_MAX
    cap = modes.hunt_max_heroes(limits)
    return min(n, cap) if cap else n


# ---- the window and the attempts (pure) ----

def open_boss(schedules, entries, when):
    """(boss, schedule id, start, end) of the boss open at `when` (epoch seconds). `schedules` is `read_config`'s
    {schedule id: (ParamID, ActiveDays, DebriefDays)}, `entries` the login's `schedules` as {schedule id: (openTs,
    closeTs)}. A boss is open when `openTs + ActiveDays * 86400 <= when < openTs + DebriefDays * 86400` (READ IN CONFIG
    `Schedule` rows of Type 6; MEASURED on the one boss seen, brief section 1: `openPanel.openTs` equals the start in
    6 of 6 panel replies; that the end is `DebriefDays` is ASSUMED). `closeTs` is not read: the rows are `IsEndless`
    and the entry's `closeTs` is 0. A schedule with no login entry is ignored. ValueError (naming `--boss`) when no
    boss is open, and when more than one is."""
    live = []
    for sid in sorted(schedules):
        if sid not in entries:
            continue
        boss, active, debrief = schedules[sid]
        start, end = entries[sid][0] + active * DAY, entries[sid][0] + debrief * DAY
        if start <= when < end:
            live.append((boss, sid, start, end))
    if not live:
        have = sorted(s for s in schedules if s in entries)
        raise ValueError(f"no Primal Lord boss is open at {modes.date_text(when)} UTC (schedules of the login: "
                         f"{have}): give --boss ID, or another --date")
    if len(live) > 1:
        raise ValueError(f"more than one Primal Lord boss is open at {modes.date_text(when)} UTC (bosses "
                         f"{sorted(b[0] for b in live)}): give --boss ID")
    return live[0]


def boss_window(schedules, entries, boss):
    """(schedule id, start, end) of `boss` by the rule of `open_boss`, whether open or not; the row with the latest
    start when several name the boss; None when the login has no entry for it."""
    rows = [(entries[sid][0] + a * DAY, entries[sid][0] + d * DAY, sid)
            for sid, (b, a, d) in schedules.items() if b == boss and sid in entries]
    if not rows:
        return None
    start, end, sid = max(rows)
    return sid, start, end


def attempts(left, stamp, when, end, per_day):
    """(free attempts today, free attempts until the end) at `when` for a counter reading `left` stamped `stamp` (its
    `lastRefreshTs`): today's are `per_day` when the stamp is before 00:00 UTC of the day of `when` (the counter has
    refreshed since), else `left`; until the end: today's plus `per_day` for each later UTC day that starts before
    `end`. (0, 0) at or after `end`. Brief section 3: 3 a day, refreshed at 00:00 UTC, none carried over."""
    if when >= end:
        return 0, 0
    day = when // DAY * DAY
    today = per_day if stamp < day else left
    return today, today + per_day * max(0, (end - day - 1) // DAY)


# ---- the pool readings ----

_HOLDS = {}


def _holds(desc):
    """Whether a message of descriptor `desc` can hold one of the reading types (`READ`) at any depth; cached per
    type. It only spares `lineup._find` the messages that cannot hold one (nearly all of a stream)."""
    name = (id(desc.file.pool), desc.full_name)
    if name not in _HOLDS:
        seen, stack, found = set(), [desc], False
        while stack and not found:
            d = stack.pop()
            if d.full_name in seen:
                continue
            seen.add(d.full_name)
            found = d.full_name in READ
            stack.extend(f.message_type for f in d.fields if f.message_type is not None)
        _HOLDS[name] = found
    return _HOLDS[name]


def _rows_of(m):
    """The pool readings one message holds, without their time."""
    if not _holds(m.DESCRIPTOR):
        return
    parts = [m] if m.DESCRIPTOR.full_name in READ else [
        x for f, v in m.ListFields() if f.message_type is not None and not f.message_type.GetOptions().map_entry
        and _holds(f.message_type) for x in (v if f.label == f.LABEL_REPEATED else [v])]
    for part in parts:
        for x in lineup._find(part, READ[0]):   # the login push: every boss, one counter
            cd = x.battleCD if x.HasField("battleCD") else None
            for b in x.bosses:
                yield {"kind": "login", "boss": b.bossID, "hp": b.hp, "state": b.state, "dead": b.state == STATE_DEAD,
                       "left": cd.leftTimes if cd else None, "stamp": cd.lastRefreshTs if cd else None}
        for x in lineup._find(part, READ[1]):
            for b in x.bosses:
                yield {"kind": "hp", "boss": b.bossID, "hp": b.hp, "state": None, "dead": bool(b.isDead),
                       "left": None, "stamp": None}
        for x in lineup._find(part, READ[2]):
            cd = x.battleCD if x.HasField("battleCD") else None
            yield {"kind": "panel", "boss": x.bossID, "hp": x.hp, "state": None, "dead": x.killedTs > 0,
                   "left": cd.leftTimes if cd else None, "stamp": cd.lastRefreshTs if cd else None}


def readings(dirs, pool, key):
    """Every pool reading in the `_dn.bin` streams of `dirs`, in read order, as rows {"kind": "login" | "hp" | "panel",
    "boss", "hp", "state" (the push's `MegaBossState`, else None), "dead", "left", "stamp" (the free-attempt counter
    `battleCD.leftTimes` and `lastRefreshTs`; None in a `loadBossHp` reply), "ms", "before", "after", "dir"}. Found with
    `lineup._messages` and `lineup._find`: `cs_common.Dn_MegaBoss` (the login push: `bosses[].bossID`, `hp`, `state`),
    `mega_boss.Dn_LoadBossHp` (`bosses[].hp`, `isDead`) and `mega_boss.Dn_OpenPanel` (`bossID`, `hp`, `killedTs`).
    `ms` is the reply's `svrMs`. A push has none (`push.Push` has no `svrMs` field): its `ms` is None, `before` the
    `svrMs` of the last reply before it in its stream and `after` that of the first reply after it (None when there is
    none); `reading_time` picks. Give only the folders of the account (`modes.account_dirs`): a reading names no uid."""
    rows = []
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            before, waiting = None, []
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                reply = m.DESCRIPTOR.full_name == "cs.Dn"
                ms = (m.svrMs or None) if reply else None
                if ms:
                    for r in waiting:
                        r["after"] = ms
                    before, waiting = ms, []
                for r in _rows_of(m):
                    r.update(ms=ms, before=None if reply else before, after=None, dir=str(d))
                    rows.append(r)
                    if not reply:
                        waiting.append(r)
    return rows


def reading_time(row):
    """The time (ms) of a reading: its reply's `svrMs`; for a push the `svrMs` of the last reply before it in its
    stream, or of the first reply after it when none came before (ASSUMED: a push has no time of its own, and the
    login push arrives beside the login reply); 0 when the stream holds no timed reply."""
    return row.get("ms") or row.get("before") or row.get("after") or 0


def newest_reading(rows, boss, counter=False):
    """The newest reading of `boss` in `rows` (`readings`), with `ms` set to its `reading_time`; None when there is
    none. Newest wins, the later read on a tie; a reading of another boss is ignored. `counter`: only the readings
    that carry the free-attempt counter (a `loadBossHp` reply has none)."""
    best = None
    for r in rows:
        if r["boss"] != boss or (counter and r.get("left") is None):
            continue
        t = reading_time(r)
        if best is None or t >= best[0]:
            best = (t, r)
    return None if best is None else dict(best[1], ms=best[0])


def pool_input(reading, hp_max, share=None, hp_left=None):
    """(hpLeft to play, its share of `hp_max`, source text or None) of a run: `--pool-share` (`int(hp_max * share)`),
    else `--hp-left`, else the reading's pool, else the full pool (source None: nothing was read). A reading that is
    dead, 0 or above `hp_max` cannot be played and raises ValueError."""
    if share is not None:
        return int(hp_max * share), share, "--pool-share"
    if hp_left is not None:
        return hp_left, hp_left / hp_max, "--hp-left"
    if reading is None:
        return hp_max, 1.0, None
    where = f"{KINDS[reading['kind']]} in {Path(reading['dir']).name}"
    if reading["dead"] or not 0 < reading["hp"] <= hp_max:
        what = "of a dead boss" if reading["dead"] else str(reading["hp"])
        raise ValueError(f"the newest pool reading ({where}) is {what}: no battle can be played; give --pool-share "
                         "or --hp-left to play a pool anyway")
    at = f"{modes.date_text(reading['ms'] // 1000)} UTC" if reading["ms"] else "no time"
    if reading["kind"] == "login" and reading["ms"]:
        at = "about " + at   # a push: the time of the nearest reply
    return reading["hp"], reading["hp"] / hp_max, f"{where}, {at}"


# ---- the battle input ----

def _whole(x):
    return isinstance(x, int) and not isinstance(x, bool)


def boss_dyn(profile, wave, hp_left, hp_max):
    """Write the boss's HP into the BtData `profile` and return it: `oppo.dyns` is emptied and gets the one entry the
    server sends, `{unitKey.monster {teamID 1, waveID wave, waveCnt 1, slotIdx 1}, dyn {hpLeft, hpMax}}` (schema
    `msg.BtUnitDynSet`, `msg.UnitKeyMonster`, `msg.UnitDyn`; MEASURED: 4 of 4 recorded battles carry exactly this,
    brief section 4). `hp_left` must be a whole number with `0 < hp_left <= hp_max`: ValueError otherwise (a dead
    boss takes no battle). Mutates `profile`."""
    if not (_whole(hp_left) and _whole(hp_max)) or not 0 < hp_left <= hp_max:
        raise ValueError(f"boss HP {hp_left!r} of {hp_max!r}: expected whole numbers with 0 < hpLeft <= hpMax")
    del profile.oppo.dyns[:]
    entry = profile.oppo.dyns.add()
    key = entry.unitKey.monster
    key.teamID, key.waveID, key.waveCnt, key.slotIdx = 1, wave, 1, 1
    entry.dyn.hpLeft, entry.dyn.hpMax = hp_left, hp_max
    return profile


class LordScorer(score_pool.PooledScorer):
    """Plays the boss's one field on one engine start, scored by the damage of `lineup._play`. What `modes.HuntScorer`
    does at its start, without the camp-pet refusal (one field: the pet cache needs no field key) and with the boss's
    HP in the profile (`boss_dyn`) before `lineup._init`; std level 0 (no recorded battle names one). A team is
    `(heroes, squares, artifact id)`: squares for the heroes, then their second units in `lineup.sub_units` order,
    never a pet's; artifact 0 for none. `state` is `modes.round_state`'s tuple. `boss_input` is the profile's
    `oppo.dyns` as bytes, one per entry (the back test compares it with the record's)."""
    MODE = MODE
    PARTS = ("work", "profile", "ults", "templates", "roster", "owned", "group", "std", "rule", "seeds")

    def __init__(self, state, cfg, group, rule, heroes, seeds, hp_left, hp_max):
        from gamelab.paths import work_dir
        from gamelab.sim import host
        data0, tpl_self, self.roster, self.owned = state
        self.cfg, self.group, self.std, self.rule, self.seeds = cfg, group, 0, rule, tuple(seeds)
        self.hp_left, self.hp_max = hp_left, hp_max
        self.templates = modes.hunt_templates(cfg, tpl_self, rule, group, heroes)
        self.battles = self.failures = 0
        self.last_secs = self.score_secs = None
        profile = boss_dyn(lineup.battle_profile(data0, self.MODE, self.std), first_wave(cfg, group), hp_left, hp_max)
        self.boss_input = [d.SerializeToString(deterministic=True) for d in profile.oppo.dyns]
        self.work, self.ults = str(work_dir()), host.default_ults(cfg, group)[0]
        self.profile = profile.SerializeToString()
        self._start_engine()

    def _start_engine(self):
        from tools.frontier import _Tap
        with modes.quiet():
            lineup._init(self.work, self.profile, self.templates[1], self.roster, self.ults)
        lineup._W["host"] = self.tap = _Tap(lineup._W["host"])

    def set_pets(self, squares):
        """Reserve the two squares `(pet, its unit)` of the camp pet: they become the template's `pet_start`, where
        `lineup._play` puts the team's pets when the squares tuple has no pet entry. ValueError unless two distinct
        squares."""
        a, b = (int(q) for q in squares)
        if a == b:
            raise ValueError(f"pet squares {a}, {b}: two distinct squares")
        self.templates[1]["pet_start"] = (a, b)

    def pets_of(self, heroes):
        """The camp-pet unit tids the engine plays for `heroes`: `()`, `(pet,)` or `(pet, its unit)`."""
        return lineup.team_pets(self.cfg, heroes, self.rule, lineup.sub_tids(self.templates[1], heroes))

    def play(self, field, team, seed):
        """The damage of `team` on `field` with `seed`, or None when the host fails (`lineup._play` gives no result);
        the battle's `battleSecs` is kept in `last_secs` (None after a failure). A ValueError of `lineup._play`
        (stacked squares, a hero on a pet square) propagates."""
        if team[2] and team[2] not in self.owned:
            raise ValueError(f"artifact {team[2]} is not owned")
        self.battles += 1
        self.last_secs = None
        got = self._outcome(field, team, seed)
        if got is None:
            self.failures += 1
            return None
        self.last_secs = got[1]
        return got[0]

    def key(self, field, team, seed, pets=None):
        """The battle on the pet squares `pets`, or on the ones reserved now."""
        return pets or self.templates[1].get("pet_start"), field, team, seed

    def run_key(self, key):
        if key[0]:
            self.set_pets(key[0])
        return self._battle(*key[1:])

    def _battle(self, field, team, seed):
        heroes, squares, art = team
        lineup._W["team"] = self.templates[field]
        if not isinstance(lineup._W["host"], type(self.tap)):
            lineup._W["host"] = self.tap = type(self.tap)(lineup._W["host"])  # a rebuilt `_W` keeps the tap
        task = (self.std, self.group, self.rule, tuple(heroes), seed, (art, self.owned[art]) if art else (0, 0),
                tuple(squares))
        self.tap.last = None
        with modes.quiet():
            got = lineup._play(task)
        if got[3] is None:
            return None
        last = self.tap.last
        return got[4], last.get("battleSecs") if isinstance(last, dict) else None

    def score(self, field, team):
        """One damage per seed, in `self.seeds` order, or None when any seed failed. `score_secs` keeps the battles'
        `battleSecs` in the same order (None after a failed seed)."""
        damages, secs = [], []
        self.score_secs = None
        for seed in self.seeds:
            d = self.play(field, team, seed)
            if d is None:
                return None
            damages.append(d)
            secs.append(self.last_secs)
        self.score_secs = tuple(secs)
        return tuple(damages)


# ---- the back test ----

def own_battles(dirs, pool, key, unreadable=None):
    """(svrMs, folder, number in the stream, BtData, BtOutput) of every own mode-36 battle in the `_dn.bin` streams of
    `dirs`: a reply that holds a BtData beside a BtOutput outside `btrecord` (the other players' records), with
    `data.mode == 36`; the time is the reply's `svrMs` (iterated as `modes.dream_newest_battle`). A
    stream that cannot be read is left out and its path appended to the list `unreadable`; a stream of another host is
    readable and holds no message (`lineup._messages`)."""
    for d in dirs:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            try:
                msgs = list(lineup._messages(stream, pool, key, "cs.Dn"))
            except Exception:
                if unreadable is not None:
                    unreadable.append(stream)
                continue
            for i, m in enumerate(msgs):
                if m.DESCRIPTOR.full_name != "cs.Dn":
                    continue
                for path, data, bt in replay_battles.find_battles(m):
                    if "btrecord" not in path and data.mode == MODE:
                        yield m.svrMs, str(d), i, data, bt


def account_at(logins, templates, uid, ms):
    """(login row, template row) of `lineup.scan_captures` for the account as of a battle: the newest login of `uid`
    with a server time at or before `ms`, and the newest stage template of `uid` at or before `ms` (by time, then read
    order); None for a missing one."""
    newest = lambda rows: max(rows, key=lambda r: (r[0], r[1]), default=None)  # noqa: E731
    return (newest([r for r in logins if r[3].uid == uid and r[0] <= ms]),
            newest([r for r in templates if r[3] == uid and r[0] <= ms]))


def account_state(login, template):
    """`modes.round_state`'s tuple for a login row and a template row of `lineup.scan_captures`: the template's BtData
    with the login's player-wide parts (`lineup.refresh_account`), the template request's own team as a plain table,
    the login's heroes as {tid: bytes} and its artifacts as {tid: level}."""
    from gamelab.sim import host
    user, up, data = login[3], template[4], template[5]
    return (lineup.refresh_account(data, user)[0], host.lua_shape(up.fields[0].self),
            {h.tid: h.SerializeToString() for h in user.heroes}, {f.tid: f.level for f in user.fairies})


def play_recorded(state, cfg, data, bt, hp_max):
    """(verdict, damage equal, boss HP input equal, host failed) of one own mode-36 battle: the recorded team of its
    one round (`modes.recorded_team`: heroes, squares, second units' squares in `lineup.sub_units` order, the artifact
    at its owned level), the recorded pet squares through `LordScorer.set_pets` (a missing one: the highest square of
    1-13 the team does not use), the record's seed, group and rule (`attrRuleID`, else `modes.default_rule`), and the
    record's own `hpLeft` with the config's `hp_max` (the full pool when the record holds no entry: its input then
    counts as differing). verdict "ok", or why the battle is not rebuilt: "rounds", "no roster hero",
    "no artifact level", "boss HP" (a recorded `hpLeft` of 0 or above the max), "no sub unit"."""
    if len(bt.rounds) != 1:
        return "rounds", False, False, False
    heroes, hero_sq, sub_sq, pet_sq, art = modes.recorded_team(bt)
    roster, owned = state[2], state[3]
    if any(h not in roster for h in heroes):
        return "no roster hero", False, False, False
    if art and art not in owned:
        return "no artifact level", False, False, False
    group = data.groupID
    rule = data.attrRuleID or modes.default_rule(cfg, group, MODE)
    recorded = [d.SerializeToString(deterministic=True) for d in data.oppo.dyns]
    hp_left = data.oppo.dyns[0].dyn.hpLeft if recorded else hp_max
    if not 0 < hp_left <= hp_max:
        return "boss HP", False, False, False
    scorer = LordScorer(state, cfg, group, rule, heroes, [data.seed], hp_left, hp_max)
    squares = [hero_sq[h] for h in heroes]
    for h, x in lineup.sub_units(scorer.templates[1], heroes):
        k = (h, x["unitKey"]["subordinate"]["tid"])
        if k not in sub_sq:
            return "no sub unit", False, False, False
        squares.append(sub_sq[k])
    taken = set(squares) | {q for q in pet_sq if q is not None}
    spare = [q for q in range(13, 0, -1) if q not in taken]
    scorer.set_pets([q if q is not None else spare.pop(0) for q in pet_sq])
    got = scorer.play(1, (tuple(heroes), tuple(squares), art or 0), data.seed)
    return "ok", got is not None and got == bt.damage, scorer.boss_input == recorded, got is None


def back_test(dirs, pool, key, cfg, out=print):
    """Rebuild every own mode-36 battle of `dirs` and compare its damage with the recorded one (the module docstring
    says from what). One line per battle with no uid and no hero id, then the count line. Verdicts of a battle that is
    not rebuilt: `no login` (none of its uid at or before the battle), `no template`, `no boss` (its group is no
    `MegaBoss` group of the config), and `play_recorded`'s. `unreadable stream` counts the streams `own_battles` could
    not read; their folders give no login or template either. Returns (damage equal, boss HP input equal, rebuilt, host
    failures, {reason: count})."""
    unreadable = []
    battles = list(own_battles(list(dirs), pool, key, unreadable))
    bad = {p.parent for p in unreadable}   # `scan_captures` would stop on the same stream
    logins, templates = (lineup.scan_captures([d for d in dirs if Path(d) not in bad], pool, key)[:2] if battles
                         else ([], []))
    hp_of = {b["group"]: b["hp_max"] for b in read_config(cfg)["bosses"].values()} if battles else {}
    states = {}
    equal = same_hp = played = failed = 0
    not_rebuilt = Counter()
    for p in unreadable:
        not_rebuilt["unreadable stream"] += 1
        out(f"  {p.parent.name} {p.name}: unreadable stream")
    for ms, d, i, data, bt in battles:
        name = f"  {Path(d).name} #{i} group {data.groupID}:"
        uid = data.self.players[0].uid if len(data.self.players) else None
        login, template = account_at(logins, templates, uid, ms)
        verdict = "no login" if login is None else "no template" if template is None else None
        if verdict is None and not hp_of.get(data.groupID):
            verdict = "no boss"
        if verdict is None:
            k = (login[1], template[1])
            if k not in states:
                with modes.quiet():
                    states[k] = account_state(login, template)
            verdict, same, hp_same, fail = play_recorded(states[k], cfg, data, bt, hp_of[data.groupID])
        if verdict != "ok":
            not_rebuilt[verdict] += 1
            out(f"{name} {verdict}")
            continue
        played += 1
        failed += fail
        equal += same
        same_hp += hp_same
        out(f"{name} " + ("host failed" if fail else f"damage {'equal' if same else 'differs'}")
            + f"; boss HP input {'equal' if hp_same else 'differs'}")
    out(f"primal-lord: damage equal to the recorded battle: {equal} of {played}; boss HP input equal to the recorded: "
        f"{same_hp} of {played}" + (f"; host failures: {failed}" if failed else "")
        + (f"; not rebuilt: {dict(not_rebuilt)}" if not_rebuilt else ""))
    return equal, same_hp, played, failed, dict(not_rebuilt)


def back_test_records(captures):
    """`back-test --records`: the exit code. The store and the fetch sessions lie in the main work folder, so they are
    found before the engine's pack is chosen."""
    from tools import fetch_records, mode_smoke, own_records
    db = own_records.open_db()
    rows = own_records.stored(db, "megaBoss") if db else []
    if not rows:
        _fail("no own Primal Lord record stored; fetch them with tools.fetch_records run --own")
    dirs = _unique([*captures, *fetch_records.session_roots()])
    mode_smoke.use_hotupdate_pack()
    _, pool, key, cfg = _engine()
    n, _, same, same_hp = own_records.rebuild([r for _, _, r in own_records.parse(rows, pool)], dirs, pool, key, cfg)
    return 0 if n == same == same_hp else 1


# ---- the commands ----

def _fail(message):
    print(f"primal: {message}", file=sys.stderr)
    sys.exit(2)


def _engine():
    """(host, descriptor pool, request key, config runtime), after the pack is chosen and before any other runtime."""
    lineup.need_hotupdate_pack("tools.primal", _fail)
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    cfg = host.new_runtime()
    host.load(cfg)
    return host, pool, key, cfg


def _unique(paths):
    out, seen = [], set()
    for p in paths:
        k = str(Path(p).resolve())
        if k not in seen:
            seen.add(k)
            out.append(str(p))
    return out


def _sci(x):
    return f"{x:.3e}"


def _setup(args, out):
    """What `show` and `climb` share, as a namespace: the engine (`pool`, `key`, `cfg`), the config (`conf`), the
    account without its expired hires (`acc`, `hired`), its folders (`mine`: every one that can hold a login, for the
    pool and the counter; `played`: the captures and state folders, for its own battles), and the boss (`--boss`, else
    the open one) with its `window`, `hp_max`, `group`, `rule`, `ults` and `fields`. Exits 2 by name."""
    host, pool, key, cfg = _engine()
    conf = read_config(cfg)
    bosses = conf["bosses"]
    if args.boss is not None:
        if args.boss not in bosses:
            _fail(f"--boss {args.boss}: not a boss of the MegaBoss config (bosses {min(bosses)}..{max(bosses)})"
                  if bosses else f"--boss {args.boss}: the MegaBoss config holds no boss")
        if args.hp_left is not None and args.hp_left > bosses[args.boss]["hp_max"]:
            _fail(f"--hp-left {args.hp_left}: above the max HP of boss {args.boss} ({bosses[args.boss]['hp_max']})")
    state = [Path(s) for s in args.state] if args.state else modes.default_state(args.captures)
    try:
        acc = modes.settle(args, accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                                       account_from=args.account_from or "auto"))
    except (ValueError, accounts.registry.AccountError) as e:
        modes.refuse(e)
    hired = accounts.leave_out_expired_hires(acc, args.when, cfg=cfg)
    modes.report_hires(acc, hired, out, args.date is not None)
    # the account's folders: every one that can hold a login (captures, state, fetch sessions) for the pool and the
    # counter; the captures and state folders among them for its own battles
    try:
        extra = lineup.account_folders(args.captures, args.account_from or "auto")
    except ValueError as e:
        _fail(str(e))
    played = _unique(list(args.captures) + [str(s) for s in state])
    mine = modes.account_dirs(_unique(played + [str(p) for p in extra]), pool, key, acc["uid"])
    entries = {s.id: (s.openTs, s.closeTs) for s in acc["user"].schedules}
    if args.boss is not None:
        boss, window = args.boss, boss_window(conf["schedules"], entries, args.boss)
    else:
        try:
            boss, *window = open_boss(conf["schedules"], entries, args.when)
        except ValueError as e:
            _fail(str(e))
    hp_max = bosses[boss]["hp_max"]
    if args.hp_left is not None and args.hp_left > hp_max:
        _fail(f"--hp-left {args.hp_left}: above the max HP of boss {boss} ({hp_max})")
    group = bosses[boss]["group"]
    try:
        rule = modes.default_rule(cfg, group, MODE)
        ults = host.default_ults(cfg, group)[0]
        fields = modes.hunt_fields(cfg, group)
    except ValueError as e:
        _fail(str(e))
    return SimpleNamespace(pool=pool, key=key, cfg=cfg, conf=conf, acc=acc, hired=hired, played=played, mine=mine,
                           boss=boss, window=window, hp_max=hp_max, group=group, rule=rule, ults=ults, fields=fields)


def show(args, out=print):
    """The `show` command after its arguments are parsed; returns the exit code. No battle is played."""
    s = _setup(args, out)
    pool, key, cfg, conf, acc, played, mine = s.pool, s.key, s.cfg, s.conf, s.acc, s.played, s.mine
    boss, window, hp_max, group, rule, ults, fields = s.boss, s.window, s.hp_max, s.group, s.rule, s.ults, s.fields
    bosses = conf["bosses"]
    kind = {1: "server", 2: "district"}.get(bosses[boss]["type"], f"type {bosses[boss]['type']}")
    out(f"Primal Lord: boss {boss} ({kind} boss, season {bosses[boss]['season']}), group {group}, attribute rule "
        f"{rule}, ultimates {ults}")
    lim = fields[1]["limits"]
    out(f"  fields {len(fields)}, team size {team_size(cfg, group, lim)} ({modes.limits_text(lim)}), "
        f"squares {len(fields[1]['free'])}")
    end = None
    if window is None:
        out(f"  window: the login has no schedule entry for boss {boss}")
    else:
        sid, start, end = window
        days = (end - start) // DAY
        where = (f"day {(args.when - start) // DAY + 1} of {days}" if start <= args.when < end
                 else "not open") + f" at {modes.date_text(args.when)} UTC"
        out(f"  window: {modes.date_text(start)} to {modes.date_text(end)} UTC (schedule {sid}), {where}")
    rows = readings(mine, pool, key)
    reading = newest_reading(rows, boss)
    try:
        hp_left, share, source = pool_input(reading, hp_max, args.pool_share, args.hp_left)
    except ValueError as e:
        hp_left, share, source = None, None, None
        out(f"  pool: {e}")
    if hp_left is not None and source is None:
        out("  pool: no reading, the full pool is played")
    elif hp_left is not None:
        out(f"  pool: {share * 100:.2f}% ({hp_left} of {hp_max}), {source}")
    if reading is not None:
        st = STATES.get(reading["state"], str(reading["state"])) if reading["state"] is not None else (
            "dead" if reading["dead"] else "alive")
        out(f"  boss state: {st} ({KINDS[reading['kind']]})")
    # shortcut: nothing is carried over to the next day, which holds while AccMax equals PeriodAdd (3 and 3)
    per_day = min(conf["cd"]["add"], conf["cd"]["max"])
    counter = newest_reading(rows, boss, counter=True)
    if end is None:
        out(f"  attempts: {per_day} free a day; no window, so none counted")
    elif counter is None:
        today, total = attempts(per_day, 0, args.when, end, per_day)
        out(f"  attempts: no counter reading; at most {today} today, {total} until the end ({per_day} free a day)")
    else:
        today, total = attempts(counter["left"], counter["stamp"], args.when, end, per_day)
        out(f"  attempts: {today} today, {total} until the end ({per_day} free a day; the counter read "
            f"{counter['left']} left, stamped {modes.date_text(counter['stamp'])} UTC)")
    th = bosses[boss]["thresholds"]
    out(f"  reward thresholds: {len(th)}" + (f" (first {_sci(th[0])}, last {_sci(th[-1])})" if th else ""))
    battles = modes.own_battles([d for d in mine if d in played], pool, key, (MODE,), acc["uid"])
    own = [bt.damage for _, _, _, _, data, bt in battles if data.groupID == group]
    out(f"  own recorded battles of the boss: {len(own)}" + (f", best damage {_sci(max(own))}" if own else ""))
    for line in share_lines(cfg, acc, group, rule, fields):
        out(line)
    return 0


# ---- the starts ----

def start_kind(text):
    """("own", None), ("share", K) or ("file", path) of a `--start` text. ValueError for a `share:K` whose K is not a
    whole number of 1 or more."""
    if text == "own":
        return "own", None
    if text.startswith(modes.SHARE_PREFIX):
        k = text[len(modes.SHARE_PREFIX):]
        if not k.isascii() or not k.isdigit() or int(k) < 1:
            raise ValueError(f"--start {text}: K must be a whole number of 1 or more")
        return "share", int(k)
    return "file", text


def entry_heroes(entry):
    """The hero ids a stored shared entry lists, in its order."""
    return [u[1] for u in entry["units"][0][1] if u[0] == "hero"]


def config_pets(cfg, rule):
    """`LordScorer.pets_of` without an engine start, for `show`: the camp-pet tids of a team from the config alone,
    the heroes' second units being `Unit.SubordinateID` (`lineup.subordinate_tids`), which is what the scorer's
    template holds for them (READ IN CODE tools/lineup.py `add_config_subs`: one unit per config tid)."""
    subs = lineup.subordinate_tids(cfg)
    return lambda heroes: lineup.team_pets(cfg, heroes, rule, [t for h in heroes for t in subs(h)])


def share_start(entry, usable, gs, owned, fields, units, pets_of):
    """One stored shared entry (`primal_starts.share_entries`) mapped on the account, as {"spec": (heroes, {hero:
    square}, {(hero, tid): square}, artifact id), "pets": the entry's listed pet squares, "notes": [text], "pet": text}.
    `modes.hunt_share_spec` maps it on `usable` ({hero: ...}: an owned hero keeps its square, a missing one is replaced
    by the strongest free hero on that square, `gs` {hero: power}); then, when the entry fields a pet and the mapped
    team's differs, `primal_starts.keep_pet` swaps one replacement for the strongest free hero that brings the pet back
    (`pets_of(heroes)`: the team's pet tids). The swapped-in hero takes the square of the hero it replaces, whose
    second-unit squares are dropped. `notes` holds every replacement and every `hunt_share_spec` note; `pet` says
    whether the entry's pet is kept. ValueError as `hunt_share_spec` (an entry that does not map)."""
    spec, notes = modes.hunt_share_spec(primal_starts.entry_for_mapping(entry), usable, gs, owned, fields, units)
    heroes, hero_sq, sub_sq, art = spec[0]
    hero_sq, sub_sq, notes = dict(hero_sq), dict(sub_sq), [t for _, t in notes]
    want, pet_sq = primal_starts.entry_pets(entry["units"])
    listed = set(entry_heroes(entry))
    free = sorted((h for h in usable if h not in heroes), key=lambda h: (-gs.get(h, 0), h))
    replaced = [i for i, h in enumerate(heroes) if h not in listed]
    team, swap = primal_starts.keep_pet(heroes, replaced, free, pets_of, want)
    if isinstance(swap, tuple):
        _, old, new = swap
        hero_sq[new] = hero_sq.pop(old)
        sub_sq = {k: q for k, q in sub_sq.items() if k[0] != old}
        notes.append(f"hero {old} replaced by hero {new} on square {hero_sq[new]}: it brings back the entry's pet "
                     f"{want}")
    have = tuple(pets_of(team))[:1]
    if want is None:
        pet = "no pet listed"
    elif have == (want,):
        pet = "pet kept"
    else:
        pet = f"{primal_starts.PET_NOT_KEPT} (the entry fields pet {want}, the team " \
              f"{'pet ' + str(have[0]) if have else 'no pet'})"
    return {"spec": (tuple(team), hero_sq, sub_sq, art), "pets": [q for q in pet_sq if q is not None],
            "notes": notes, "pet": pet}


def share_label(k, entry, roster):
    """`share:K: entry <short sha>, damage D, owned heroes n of m`: how `show` and `climb` name a stored entry."""
    have, listed = modes.hunt_share_owned(entry, roster)
    return f"share:{k}: entry {entry['sha']}, damage {_sci(entry['damage'] or 0)}, owned heroes {have} of {listed}"


def share_lines(cfg, acc, group, rule, fields):
    """The `shared lineups:` lines of `show`: the count line, then one line per stored entry of the group, best damage
    first: its label, its replacements and notes, and whether its pet is kept; an entry that does not map is listed
    with its reason and not counted as mapped. No battle is played: the pets come from the config (`config_pets`)."""
    try:
        entries, skipped = primal_starts.share_entries(None, group)
    except ValueError as e:
        return [f"  shared lineups: 0 distinct stored ({e})"]
    user = acc["user"]
    roster = {h.tid for h in user.heroes}
    gs = {h.tid: h.gs for h in user.heroes}
    owned = {f.tid: f.level for f in getattr(user, "fairies", ())}
    units = modes.read_units(cfg) if entries else {}
    lim, npc = fields[1]["limits"], fields[1]["npc"]
    usable = {h: None for h in sorted(roster) if h not in npc and modes.allowed(h, lim, units)}
    pets_of = config_pets(cfg, rule) if entries else None
    lines, mapped = [], 0
    for k, e in enumerate(entries, 1):
        label = share_label(k, e, roster)
        try:
            m = share_start(e, usable, gs, owned, fields, units, pets_of)
        except ValueError as ex:
            lines.append(f"    {label}, not mapped: {ex}")
            continue
        mapped += 1
        lines.append(f"    {label}, {'; '.join(m['notes']) or 'no replacement'}; {m['pet']}")
    head = f"  shared lineups: {len(entries)} distinct stored; mapped on the roster: {mapped} of {len(entries)}"
    if skipped:
        head += f"; {skipped} stored with another number of teams left out"
    return [head] + lines


def bench_order(listed, start, usable, gs, others, n):
    """The climb's bench, never a hero of `start`, cut to `n`. With `listed` (`--bench-heroes`): its heroes in the
    order given. Else the heroes of `usable` that the other stored shared entries list (`others`: one hero list per
    entry), the ones in most entries first, then by power (`gs`), then id; then the rest of `usable` by power
    (`modes.hunt_bench`). Pure."""
    start = set(start)
    if listed is not None:
        return [h for h in listed if h not in start][:n]
    count = Counter(h for hs in others for h in set(hs) if h in usable and h not in start)
    first = sorted(count, key=lambda h: (-count[h], -gs.get(h, 0), h))[:n]
    return first + modes.hunt_bench(gs, usable, start | set(first), n - len(first))


def file_pets(path):
    """The pet squares of the one team of a result file, as the listed squares `primal_starts.reserve_pets` takes: its
    `pet_squares` (the two reserved squares of the run that wrote it, OPT-59 step B4a) when the team has the key, else
    the squares of its `pets` (`[[unit id, square], ...]`: the pet, then its unit; a file written before the key, where
    the square of a unit the team did not field is not kept and is picked again); [] for a file with neither.
    ValueError for another shape. Call after `modes.hunt_read_teams` accepted the file."""
    team = json.loads(Path(path).read_text(encoding="utf-8"))["teams"][0]
    if "pet_squares" in team:
        pair = team["pet_squares"]
        if not isinstance(pair, list) or len(pair) != 2 or not all(_whole(q) for q in pair) or pair[0] == pair[1]:
            raise ValueError(f"--start {path}: pet_squares must be two distinct squares")
        return list(pair)
    pets = team.get("pets")
    if pets is None:
        return []
    if not isinstance(pets, list) or len(pets) > 2 or not all(
            isinstance(p, list) and len(p) == 2 and all(_whole(x) for x in p) for p in pets):
        raise ValueError(f"--start {path}: pets must be at most two [unit id, square] pairs")
    return [p[1] for p in pets]


def team_doc(team, pets, reserved):
    """A team of the result file: `squares` holds the heroes' and their second units' squares, never a pet's; `pets`
    the pet units as played, `[[tid, square], ...]`; `pet_squares` the two squares reserved for the pet and its unit
    (`LordScorer.set_pets`), which `pets` shows only as far as the team fields the units (`file_pets` reads them back,
    so a run from the file reserves the same pair)."""
    return {"heroes": list(team[0]), "squares": list(team[1]), "artifact": team[2], "pets": [list(p) for p in pets],
            "pet_squares": list(reserved)}


def lord_validate(scorer, start, start_pets, best, best_pets, seeds, attempts):
    """The `validation` block of a climb: `start` and `best`, each on its own pet squares, played on the held-out
    `seeds`. A seed where either side fails is dropped and listed. Per side the damage list of the kept seeds and
    `primal_starts.stats(list, attempts)`; `verdict` is better, equal or worse by the sum, `same teams` when the two
    sides are one team on the same pet squares, `not played` when no seed was kept (both sides then None). The
    scorer is left on `best_pets`. KeyboardInterrupt goes up."""
    same = best == start and tuple(best_pets) == tuple(start_pets)
    kept, failed, a, b, battles = [], [], [], [], 0
    for sd in seeds:
        scorer.set_pets(start_pets)
        battles += 1
        x = y = scorer.play(1, start, sd)
        if not same:
            scorer.set_pets(best_pets)
            battles += 1
            y = scorer.play(1, best, sd)
        if x is None or y is None:
            failed.append(sd)
            continue
        kept.append(sd)
        a.append(x)
        b.append(y)
    scorer.set_pets(best_pets)
    doc = {"seeds": list(seeds), "failed_seeds": failed, "battles": battles, "start": None, "best": None,
           "verdict": "not played"}
    if kept:
        doc["start"] = {"damage": a, "stats": primal_starts.stats(a, attempts)}
        doc["best"] = {"damage": b, "stats": primal_starts.stats(b, attempts)}
        doc["verdict"] = ("same teams" if same else
                          "better" if sum(b) > sum(a) else "worse" if sum(b) < sum(a) else "equal")
    return doc


def pet_pass(score_at, seen, team, current, cands, left, cost, stopped):
    """One pet pass for `team`: every placement of `cands` (`primal_starts.pet_candidates`, in its order) against the
    pair in place, `current`, whose score is `seen[(team, current)]`. `seen` {(team, pair): one damage per seed, or
    None for a failed battle} is the climb's score cache: a placement it holds is compared without a battle; any other
    is played by `score_at(pair)`, which writes it into `seen`, while `left` (the budget's remaining battles) holds
    `cost` (the seeds) more, so a placement is played on every seed or not at all. A failed placement is skipped and
    counted. `stopped()` true (an interrupt, checked before and after each placement) ends the pass; the placement it
    cut short is neither kept nor charged. Returns {"pets": the placement with the highest damage summed over the
    seeds (the climb's key, `modes.dream_sum` of one field) when strictly above the current one's, the earliest on a
    tie, else None, "scores": its score (the current one's with None), "tried": placements compared, "skipped": the
    placements not compared (the budget or an interrupt ended the pass before them), "battles": charged, "failed",
    "ran_out": the budget ended the pass, "played": [(pair, score)] of the ones this pass played, in order}."""
    cands = list(cands)
    best, best_sc = None, seen[(team, current)]
    tried = used = failed = 0
    ran_out, played = False, []
    for pair in cands:
        if stopped():
            break
        if (team, pair) not in seen:
            if left - used < cost:
                ran_out = True
                break
            sc = score_at(pair)
            if stopped():
                break
            used += cost
            failed += sc is None
            played.append((pair, sc))
        sc = seen[(team, pair)]
        tried += 1
        if sc is not None and sum(sc) > sum(best_sc):
            best, best_sc = pair, sc
    return {"pets": best, "scores": best_sc, "tried": tried, "skipped": len(cands) - tried, "battles": used,
            "failed": failed, "ran_out": ran_out, "played": played}


def _stats_text(st, k):
    return f"mean {_sci(st['mean'])}, best seed {_sci(st['best'])}, expected best of {k} {_sci(st['expected_best'])}"


# ---- the climb ----

def served_name(path):
    """`path`, or a ValueError when the site would not serve a result file of that name (`gamelab.web.modes`: `files`
    lists names ending in `.json`, `read` refuses a stem outside `STEM`)."""
    name = Path(path).name
    if not name.endswith(".json") or not web_modes.STEM.match(name[:-5]):
        raise ValueError(f"output name {name!r}: the site would not serve it. Before `.json` a name holds only letters, "
                         "digits, `_` and `-`, starts with a letter or digit and has at most 101 characters: give "
                         "another --out")
    return path


def climb(args, out=print):
    """The `climb` command after its arguments are parsed; returns the exit code: 0, 1 when the start scores nothing
    (nothing is written), 130 after Ctrl-C (the file is written with `stop` `interrupted`, unless the start was not
    yet scored); a bad argument or an unusable start exits 2 before any battle. The module docstring says what it
    does: the start, the climb, the pet pass (`pet_pass`), the validation, the file."""
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    from gamelab.sim import rng
    from tools import history
    s = _setup(args, out)
    cfg, acc, boss, group, rule, hp_max, hired = s.cfg, s.acc, s.boss, s.group, s.rule, s.hp_max, set(s.hired)
    if len(s.fields) != 1:
        _fail(f"boss {boss} (group {group}) has {len(s.fields)} fields: the climb plays one")
    field = s.fields[1]
    kind, arg = args.start_kind
    name = {"own": "own", "share": f"share{arg}"}.get(kind) or Path(arg).stem
    path = Path(args.out) if args.out else modes.results_folder(args) / f"primal-lord-{boss}-{name}.json"
    try:
        ensure_outside_repo(served_name(path))
    except (InsideRepoError, ValueError) as e:
        _fail(str(e))
    try:
        hp_left, share, source = pool_input(newest_reading(readings(s.mine, s.pool, s.key), boss), hp_max,
                                            args.pool_share, args.hp_left)
    except ValueError as e:
        _fail(str(e))
    if hp_left < 1:
        _fail(f"--pool-share {args.pool_share}: less than 1 HP of the boss's {hp_max}")
    try:
        unit = boss_unit(cfg, group)   # for the result file: the site names the boss from it
    except ValueError as e:
        _fail(str(e))
    out(f"Primal Lord: boss {boss}, group {group}, attribute rule {rule}, ultimates {s.ults}")
    out("  pool: no reading, the full pool is played" if source is None
        else f"  pool: {share * 100:.2f}% ({hp_left} of {hp_max}), {source}")
    try:
        state = modes.round_state(acc)
    except ValueError as e:
        _fail(f"no account template to build teams from: {e}")
    roster, owned = state[2], state[3]
    gs = {h.tid: h.gs for h in acc["user"].heroes}
    units = modes.read_units(cfg)
    lim, npc = field["limits"], field["npc"]
    pool_roster = {h: b for h, b in roster.items() if h not in npc and modes.allowed(h, lim, units)}
    listed = args.bench_heroes
    for h in listed or ():
        if h in hired:
            _fail(f"--bench-heroes: hero {h} is a hired hero whose hire has expired")
        if h not in roster:
            _fail(f"--bench-heroes: hero {h} is not in the account's roster")
        if h not in pool_roster:
            _fail(f"--bench-heroes: hero {h} may not stand on the boss's field (its team limits, or its NPC)")
    for a in args.artifacts or ():
        if a not in owned:
            _fail(f"--artifacts {a}: not owned")

    def usable_with(start_listed):   # the usable roster: with --bench-heroes only its heroes and the start's own
        keep = None if listed is None else set(listed) | set(start_listed)
        return {h: b for h, b in pool_roster.items() if keep is None or h in keep}

    def fits(h, where):
        if h not in roster:
            raise ValueError(f"no roster hero: hero {h} of {where} is not in the account's roster")
        if h not in pool_roster:
            raise ValueError(f"start hero {h} of {where} may not stand on the boss's field (its team limits, or its "
                             "NPC)")

    # the account's own battles of the mode (one read): the newest is the `own` start, the best of this boss a yardstick
    mine = [b for b in own_battles([d for d in s.mine if d in s.played], s.pool, s.key)
            if len(b[3].self.players) and b[3].self.players[0].uid == acc["uid"]]
    own_best = max((bt.damage for _, _, _, data, bt in mine if data.groupID == group), default=None)
    battle = entry = spec = swaps = file_seeds = None
    swap_notes, pet_listed, store_note = [], [], None
    try:
        try:
            entries, _ = primal_starts.share_entries(None, group)
        except ValueError as e:
            if kind == "share":
                raise ValueError(f"--start {args.start}: {e}") from None
            entries, store_note = [], str(e)
        if kind == "own":
            where = "the newest own battle"
            battle = max(((b[0], i, b) for i, b in enumerate(mine)), key=lambda r: r[:2], default=(None, None, None))[2]
            if battle is None:
                raise ValueError("--start own: no own Primal Lord battle of the account in the folders: give --start "
                                 "share:K or --start FILE")
            if len(battle[4].rounds) != 1:
                raise ValueError(f"--start own: {where} has {len(battle[4].rounds)} rounds, Primal Lord plays 1")
            recorded = modes.recorded_team(battle[4])[0]
            usable = usable_with(h for h in recorded if h not in hired)
            swaps, swap_notes = modes.hunt_swap_hired(battle[4], hired, usable, gs, s.fields, units)
            start_heroes = [swaps.get(1, {}).get(h, h) for h in recorded]
            for h in start_heroes:
                fits(h, where)
        elif kind == "share":
            if arg > len(entries):
                raise ValueError(f"--start {args.start}: the store holds {len(entries)} entries of group {group}")
            entry = entries[arg - 1]
            usable = usable_with(entry_heroes(entry))
            start_heroes = []   # mapped below: the pet rule needs the scorer
        else:
            spec = modes.hunt_read_teams(arg, 1, roster, owned, [npc], hired)[0]
            start_heroes = list(spec[0])
            for h in start_heroes:
                fits(h, f"--start {arg}")
            pet_listed = file_pets(arg)
            usable = usable_with(start_heroes)
            if not args.seed and args.seeds is None:
                file_seeds = modes.hunt_file_seeds(arg)
    except ValueError as e:
        _fail(str(e).replace("--teams ", "--start ", 1))
    if file_seeds:
        seeds = file_seeds
        out(f"seeds: {len(seeds)} from {arg}")
    else:
        seeds = list(args.seed) if args.seed else rng.battle_seeds(args.seeds or 3)
    others = [entry_heroes(e) for e in entries if e is not entry]

    def bench_of(start):
        return bench_order(listed, start, usable, gs, others, args.bench)
    # every hero the scorer may field: the start and the bench; for a shared entry every usable hero, because the
    # replacement that keeps the pet is chosen with the scorer's own `pets_of`
    by_power = sorted(usable, key=lambda h: (-gs.get(h, 0), h))
    heroes_all = list(dict.fromkeys(by_power if kind == "share" else start_heroes + bench_of(start_heroes)))
    try:
        scorer = LordScorer(state, cfg, group, rule, heroes_all, seeds, hp_left, hp_max)
    except KeyboardInterrupt:
        print("primal: interrupted while the engine started: nothing written", file=sys.stderr)
        return 130
    except ValueError as e:
        _fail(str(e))
    tpl = scorer.templates[1]
    lines = []
    try:
        if kind == "own":
            teams, notes = modes.hunt_start(battle[4], scorer.templates, s.fields, roster, owned, swaps)
            team = teams[1]
            pet_listed = [q for q in modes.recorded_team(battle[4])[3] if q is not None]
            start_from = f"{where} ({modes.date_text(battle[0] // 1000)} UTC)"
            lines = [t for _, t in swap_notes]
        elif kind == "share":
            try:
                m = share_start(entry, usable, gs, owned, s.fields, units, scorer.pets_of)
            except ValueError as e:
                raise ValueError(f"--start {args.start}: {e}") from None
            team, notes = modes.hunt_place(scorer.templates, s.fields, 1, *m["spec"])
            pet_listed = m["pets"]
            start_from = share_label(arg, entry, roster)
            lines = m["notes"] + [m["pet"]]
        else:
            heroes, sq, art = spec
            wanted = [(h, x["unitKey"]["subordinate"]["tid"]) for h, x in lineup.sub_units(tpl, heroes)]
            sq = lineup.default_slots(tpl, heroes) if sq is None else sq
            if len(sq) != len(heroes) + len(wanted):
                raise ValueError(f"--start {arg}: {len(sq)} squares for {len(heroes)} heroes and {len(wanted)} second "
                                 "units")
            team, notes = modes.hunt_place(scorer.templates, s.fields, 1, heroes, dict(zip(heroes, sq)),
                                           dict(zip(wanted, sq[len(heroes):])), art)
            start_from = str(arg)
        lines += [f"{t} (repaired)" for _, t in notes]
        pets = primal_starts.reserve_pets(pet_listed, team[1], field["free"])
        scorer.set_pets(pets)
        free = tuple(q for q in field["free"] if q not in pets)
        bench = bench_of(team[0])
        if args.artifacts and team[2] in args.artifacts:
            raise ValueError(f"--artifacts {team[2]}: already in the team")
        spare = list(dict.fromkeys(args.artifacts)) if args.artifacts else sorted(a for a in owned if a != team[2])
        subs = {h: len(tpl["subs"].get(h, ())) for h in heroes_all}
        max_heroes, min_heroes = [team_size(cfg, group, lim)], [modes.hunt_min_heroes(lim)]

        def ok(i, hero):
            return hero in pool_roster
        team_split.check_start((team,), (free,), subs, ok, max_heroes, bench, spare, min_heroes)
    except ValueError as e:
        _fail(str(e))
    out(f"start: {start_from}")
    for t in lines:
        out(f"  {t}")
    dropped = [h for h in listed or () if h in team[0]]
    if dropped:
        out(f"  --bench-heroes: {', '.join(f'hero {h}' for h in dropped)} in the start: not on the bench")
    out(f"bench: {len(bench)} heroes"
        + (f" of the {len(listed) - len(dropped)} listed (cut by --bench {args.bench})"
           if listed is not None and len(bench) < len(listed) - len(dropped) else "")
        + (f"; by power only: {store_note}" if store_note and listed is None else ""))
    kinds = tuple(k for k in team_split.KINDS if k in args.moves)
    seen, secs, flag, count, now = {}, {}, {"stop": False}, [0], {"pets": pets}

    def score(f, t):
        if flag["stop"]:
            return None
        at = (t, now["pets"])   # the scores are kept by (team, pet squares)
        if at in seen:          # the start of the squares round after a pet pass: no battle
            return seen[at]
        try:
            sc = scorer.score(1, t)
        except KeyboardInterrupt:
            flag["stop"] = True   # every later move scores None: the search ends at once with the best so far
            return None
        seen[at], secs[at] = sc, scorer.score_secs
        count[0] += 1
        if count[0] % 100 == 0:
            print(f"primal: {count[0]} evaluations, {scorer.battles} battles", file=sys.stderr)
        return sc
    model = MoveOrder(modes.dream_value) if args.order == "model" else None
    ahead = score_pool.attach(scorer, args.pool)

    def search(start, on_bench, on_spare, open_squares, budget, move_kinds):
        return team_split.improve((start,), on_bench, on_spare, (open_squares,), subs, score, ok, modes.dream_sum,
                                  modes.dream_sum, budget, len(seeds), move_kinds, max_heroes, min_heroes,
                                  lambda: flag["stop"], model.order if model else None, ahead)
    try:
        if ahead:
            ahead([(0, team)])
        res = search(team, bench, spare, free, args.budget, kinds)
    except (ValueError, KeyboardInterrupt) as e:
        if flag["stop"] or isinstance(e, KeyboardInterrupt):
            print("primal: interrupted before the start was scored: nothing written", file=sys.stderr)
            return 130
        print(f"primal: {e} (host failures {scorer.failures}): nothing written", file=sys.stderr)
        return 1
    stop = "interrupted" if flag["stop"] else res["stop"]
    best, best_pets = res["best"]["teams"][0], pets
    start_sc, best_sc = seen[(team, pets)], res["best"]["scores"][0]
    on_bench, on_spare = res["best"]["bench"], res["best"]["spare"]
    accepted, battles, failed, pet_battles = list(res["accepted"]), res["battles"], res["failed"], 0
    start_battles = res["start_battles"]
    evaluated = [(t, pets, sc) for _, t, sc in res["evaluated"]]
    pet_lines = []

    def score_at(pair):
        scorer.set_pets(pair)
        now["pets"] = pair
        return score(0, best)
    # the pet pass (module docstring): at most two, the second after a round of square moves on the new free squares
    for last in (False, True) if args.budget and not args.no_pet_pass and stop != "interrupted" else ():
        units = len(scorer.pets_of(best[0]))
        if not units:
            pet_lines.append("pet pass: no pet in this team")
            break
        placements = primal_starts.pet_candidates(field["free"], best[1], units, best_pets)
        if ahead:   # the placements the pass will play, on the climb's seeds
            placements = list(placements)
            new = [p for p in placements if (best, p) not in seen][:(args.budget - battles) // len(seeds)]
            try:
                args.pool.ahead([scorer.key(1, best, sd, p) for p in new for sd in seeds])
            except KeyboardInterrupt:
                flag["stop"] = True
        got = pet_pass(score_at, seen, best, best_pets, placements,
                       args.budget - battles, len(seeds), lambda: flag["stop"])
        battles, pet_battles, failed = battles + got["battles"], pet_battles + got["battles"], failed + got["failed"]
        evaluated += [(best, pair, sc) for pair, sc in got["played"]]
        text = "none better"
        if got["pets"] is not None:
            was, new = sum(best_sc), sum(got["scores"])
            accepted.append({"move": f"pet squares {best_pets} -> {got['pets']}", "key": [was, new],
                             "rank": [was, new]})
            text = f"adopted {got['pets'][0]}, {got['pets'][1]}" + (f" (+{(new / was - 1) * 100:.2f}%)" if was else "")
            best_pets, best_sc = got["pets"], got["scores"]
        if got["ran_out"]:   # `none better` of a pass the budget cut short says nothing about the rest
            text += f"; the budget ended the pass with {got['skipped']} placements not tried"
        scorer.set_pets(best_pets)
        now["pets"] = best_pets
        pet_lines.append(f"pet pass: tried {got['tried']} placements, {text}")
        if flag["stop"]:
            stop = "interrupted"
        elif got["ran_out"] or (got["pets"] is not None and not last and args.budget - battles < len(seeds)):
            stop = "budget"
        if got["pets"] is None or last or stop in ("interrupted", "budget"):
            break
        res = search(best, on_bench, on_spare, tuple(q for q in field["free"] if q not in best_pets),
                     args.budget - battles, ("squares",))
        battles, failed, accepted = battles + res["battles"], failed + res["failed"], accepted + res["accepted"]
        evaluated += [(t, best_pets, sc) for _, t, sc in res["evaluated"][1:]]   # its start was played by the pass
        best, best_sc = res["best"]["teams"][0], res["best"]["scores"][0]
        on_bench, on_spare = res["best"]["bench"], res["best"]["spare"]
        stop = "interrupted" if flag["stop"] else res["stop"]
        if stop == "interrupted":
            break
    k = args.attempts
    why = stop if args.budget or stop == "interrupted" else "no search was asked for"
    out(f"primal-lord: damage per seed: start {_sci(sum(start_sc) / len(seeds))} -> best "
        f"{_sci(sum(best_sc) / len(seeds))} over {len(seeds)} seeds; battles {battles} of budget {args.budget}; "
        f"stopped: {why}; accepted {len(accepted)}; host failures {scorer.failures}")
    for i, a in enumerate(accepted, 1):
        out(f"  move {i}: {a['move']} (damage per seed {_sci(a['key'][0] / len(seeds))} -> "
            f"{_sci(a['key'][1] / len(seeds))})")
    for t in pet_lines:
        out(t)
    out(f"  best team per seed: damage {', '.join(_sci(x) for x in best_sc)}; battle seconds "
        f"{', '.join('?' if x is None else f'{x:.1f}' for x in secs[(best, best_pets)])}")
    validation, note = None, None
    if args.validate and stop == "interrupted":
        note = "validation: skipped, the search was interrupted"
    elif args.validate:
        from tools import winprob
        try:
            held_out = winprob.fresh_seeds(args.validate, exclude=seeds)
            if ahead:
                args.pool.ahead([scorer.key(1, t, sd, p) for sd in held_out for t, p in ((team, pets), (best, best_pets))])
            v = validation = lord_validate(scorer, team, pets, best, best_pets, held_out, k)
            note = (f"validation: {len(v['seeds']) - len(v['failed_seeds'])} of {args.validate} held-out seeds: "
                    + ("not played" if v["start"] is None else
                       f"start {_stats_text(v['start']['stats'], k)} -> best {_stats_text(v['best']['stats'], k)}: "
                       f"{v['verdict']}") + f"; {v['battles']} battles")
        except KeyboardInterrupt:
            flag["stop"] = True
            stop = "interrupted during validation"
            note = "validation: interrupted, left null in the result"
    if note:
        out(note)
    stats = primal_starts.stats(best_sc, k)
    held = validation is not None and validation["best"] is not None
    mean = validation["best"]["stats"]["mean"] if held else stats["mean"]
    lowest = min((e["damage"] or 0 for e in entries), default=None)
    th = s.conf["bosses"][boss]["thresholds"]
    out("against: " + (f"own best recorded {_sci(own_best)} ({mean / own_best:.2f} times)" if own_best
                       else "no own recorded battle of the boss")
        + "; " + (f"lowest stored shared lineup {_sci(lowest)} ({mean / lowest * 100:.1f}%)" if lowest
                  else "no stored shared lineup")
        + f"; reward thresholds passed {sum(mean >= t for t in th)} of {len(th)}"
        + (" (by the held-out mean)" if held else ""))
    rent = {int(r.heroID): r for r in getattr(getattr(acc["user"], "voidRent", None), "heroes", ())}
    if any(h in rent for h in best[0]):
        days = accounts.hire_days(cfg)
        for h in best[0]:
            if h in rent:
                out(f"hired hero in the best team: hero {h}" + (
                    f" (the hire ends {modes.date_text(rent[h].ts + days * accounts.HIRE_DAY_SECONDS)} UTC)"
                    if days else ""))

    def played(t, pair):
        return list(zip(scorer.pets_of(t[0]), pair))
    doc = {"mode": "primal-lord", "boss": boss, "boss_unit": unit, "group": group, "attribute_rule": rule,
           "hp_left": hp_left, "hp_max": hp_max, "pool_share": share,
           "pool_source": source or "no reading: the full pool",
           "login_ms": acc.get("user_ms"), "seeds": seeds, "attempts": k, "budget": args.budget, "moves": list(kinds),
           "order": {"kind": "model", **model.info()} if model else {"kind": "fixed"},
           "battles": battles, "start_battles": start_battles, "pet_battles": pet_battles, "stop": stop,
           "host_failures": scorer.failures, "failed_moves": failed, "lost_battles": args.pool.lost_doc(),
           "engine_digest": history.engine_digest(), "pack_hash": lineup.pack_hash(), "start_from": start_from,
           "teams": [team_doc(best, played(best, best_pets), best_pets)], "damage": list(best_sc),
           "secs": list(secs[(best, best_pets)]), "stats": stats,
           "start": {"teams": [team_doc(team, played(team, pets), pets)], "damage": list(start_sc),
                     "secs": list(secs[(team, pets)]), "stats": primal_starts.stats(start_sc, k)},
           "bench": list(on_bench), "spare": list(on_spare), "accepted": accepted,
           "evaluated": [{"field": 1, "team": {"heroes": list(t[0]), "squares": list(t[1]), "artifact": t[2]},
                          "pet_squares": list(pair), "damage": None if sc is None else list(sc)}
                         for t, pair, sc in evaluated],
           "validation": validation}
    out(f"result: {modes.hunt_write(path, doc)}")
    return args.pool.end(130 if flag["stop"] or stop == "interrupted" else 0, out)


def _share(text):
    try:
        x = float(text)
    except ValueError:
        x = math.nan
    if not 0 < x <= 1:
        raise argparse.ArgumentTypeError(f"{text!r}: the pool share is a number above 0 and at most 1")
    return x


def _positive(text):
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r}: a whole number of 1 or more")
    return int(text)


def _ids(text):
    """The hero ids of `--bench-heroes ID,ID,...`, in the order given; each a whole number above 0, none twice."""
    out = []
    for part in text.split(","):
        if not part.isascii() or not part.isdigit() or int(part) < 1:
            raise argparse.ArgumentTypeError(f"{part!r} is not a hero id: whole numbers separated by commas")
        if int(part) in out:
            raise argparse.ArgumentTypeError(f"hero {int(part)} is listed twice")
        out.append(int(part))
    return out


CLIMB_MOVES = tuple(k for k in team_split.KINDS if k != "swap")   # `swap` trades heroes between two fields


def _account_options(p):
    """The options `show` and `climb` share."""
    p.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    p.add_argument("--state", action="append", metavar="DIR",
                   help="folder of a fetched session (repeatable; default: the folders of <base>/modes/state/)")
    p.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                   help="as tools.lineup: where the login comes from")
    p.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(p)
    p.add_argument("--boss", type=_positive, default=None, metavar="ID", help="boss id (default: the open one)")
    p.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="UTC date (default: now)")
    p.add_argument("--pool-share", type=_share, default=None, metavar="X",
                   help="play the boss at this share of its max HP, above 0 and at most 1 (default: the newest "
                        "reading)")
    p.add_argument("--hp-left", type=_positive, default=None, metavar="N",
                   help="play the boss with this HP left (default: the newest reading)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.primal", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    bp = sub.add_parser("back-test", help="rebuild every own Primal Lord battle of the captures and compare the damage")
    bp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output): the battles, and "
                                                "the logins and stage templates of their accounts")
    bp.add_argument("--records", action="store_true", help="the battles are the stored records of the account's own "
                                                           "battles, not those of the captures")
    sp = sub.add_parser("show", help="the open boss, its window, pool and attempts for the account, and the stored "
                                     "shared lineups as starts; plays nothing")
    _account_options(sp)
    cp = sub.add_parser("climb", help="play a start (the newest own battle, a stored shared lineup or a result file) "
                                      "and, with --budget, climb from it")
    _account_options(cp)
    cp.add_argument("--start", default="own", metavar="own|share:K|FILE",
                    help="the start: the account's newest own battle (default), the K-th stored shared lineup as "
                         "`show` lists them, or a result file of this command")
    cp.add_argument("--budget", type=int, default=0, metavar="B",
                    help="battles the search may play after the start (default 0: the start only)")
    cp.add_argument("--seeds", type=int, default=None, metavar="S", help="seeds per evaluation (default 3)")
    cp.add_argument("--seed", type=int, action="append", default=None, metavar="N",
                    help="one seed (repeatable; instead of --seeds)")
    cp.add_argument("--bench", type=int, default=20, metavar="N", help="bench size (default 20)")
    cp.add_argument("--bench-heroes", type=_ids, default=None, metavar="ID,ID,...",
                    help="the only heroes the climb may field beside the start's own, in bench order (default: the "
                         "heroes of the other stored shared lineups, then the roster by power)")
    cp.add_argument("--artifacts", type=int, nargs="+", default=None, metavar="ID",
                    help="the spare artifacts (default: every owned one not in the team)")
    cp.add_argument("--moves", default=",".join(CLIMB_MOVES), metavar="LIST",
                    help=f"move kinds, comma separated (default {','.join(CLIMB_MOVES)})")
    cp.add_argument("--order", choices=("fixed", "model"), default="fixed",
                    help="the order a pass tries its moves in (default fixed; model: gamelab.learn.order)")
    cp.add_argument("--validate", type=int, default=0, metavar="V",
                    help="play the start and the best on V held-out seeds (default 0)")
    cp.add_argument("--attempts", type=int, default=3, metavar="K",
                    help="tries the expected best is taken over (default 3, a day's free attempts)")
    cp.add_argument("--no-pet-pass", action="store_true",
                    help="leave the pet on the start's squares (default: after the climb, try its other squares)")
    cp.add_argument("--out", metavar="FILE", default=None, help="result path (default: the results folder)")
    score_pool.add_argument(cp)
    args = ap.parse_args(argv)
    if args.cmd == "back-test":
        if args.records:
            return back_test_records(args.captures)
        _, pool, key, cfg = _engine()
        equal, same_hp, played, failed, not_rebuilt = back_test(args.captures, pool, key, cfg)
        return 1 if failed or not_rebuilt or equal != played or same_hp != played else 0
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    if args.pool_share is not None and args.hp_left is not None:
        ap.error("--pool-share and --hp-left are exclusive")
    try:
        args.when = (modes.day_ts(modes.parse_date(args.date)) if args.date is not None
                     else int(datetime.datetime.now(datetime.timezone.utc).timestamp()))
        lineup.check_account_from(args.account_from)
        if args.cmd == "climb":
            args.start_kind = start_kind(args.start)
    except ValueError as e:
        ap.error(str(e))
    if args.cmd == "show":
        return show(args)
    for name, least in (("budget", 0), ("validate", 0), ("bench", 0), ("attempts", 1)):
        if getattr(args, name) < least:
            ap.error(f"--{name} must be {least} or more")
    if args.seeds is not None and args.seeds < 1:
        ap.error("--seeds must be 1 or more")
    if args.seed is not None and args.seeds is not None:
        ap.error("--seed and --seeds are exclusive")
    if args.seed is not None and len(set(args.seed)) != len(args.seed):
        ap.error("--seed given twice with the same value: "
                 + ", ".join(str(x) for x in dict.fromkeys(a for a in args.seed if args.seed.count(a) > 1)))
    args.moves = args.moves.split(",")
    if "swap" in args.moves:
        ap.error("--moves swap: the mode plays one field, and a swap trades heroes between two")
    if any(x not in CLIMB_MOVES for x in args.moves) or len(set(args.moves)) != len(args.moves):
        ap.error(f"--moves: names from {','.join(CLIMB_MOVES)}, each once")
    if args.out is not None:
        from gamelab.paths import InsideRepoError, ensure_outside_repo
        try:
            ensure_outside_repo(served_name(args.out))
        except (InsideRepoError, ValueError) as e:
            ap.error(str(e))
    with score_pool.Pool(score_pool.workers_of(ap, args.workers)) as args.pool:
        return climb(args)


if __name__ == "__main__":
    sys.exit(main())
