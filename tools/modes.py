"""Rebuild the game-mode battles of a capture from its stage template and the login (OPT-32).

    GAMELAB_WORK_DIR=<work folder whose igame/ is the pack the battles ran on> \\
        python -m tools.modes check <capture dir> [...]
    python -m tools.modes fetch plan|run --panel dream-realm|legend-trial|dura|charms [...] [--pace S] [--max-requests N]
        (--live | --to 127.0.0.1:PORT)

Why: the optimizer plays a team against a stage's own monsters from a stage template. A mode battle (Dream Realm 14,
Dura's Trials 73, Legend Trial 20) needs the same inputs, so the question is whether a mode battle's server BtData
can be rebuilt without asking the server. MEASURED (7 of 7 mode battles): it equals
the same capture's stage template with `mode` and `stdLvID` set, `influenceID` 0 and the player's `buffs` empty
(`lineup.battle_profile`); its heroes equal the login roster; the artifact entry is the only other difference
(`lineup._play` swaps it).

A BtData with no rule (mode 96) is played with the mode's default rule (`default_rule`): `lineup._play` writes that rule
into the copy of the BtData it plays; the server's own object is unchanged.

`check` handles each capture directory on its own (one uid, one day's login and template). For each own battle of
the modes in `MODES` (a reply holding a `msg.BtData` beside a `msg.BtOutput` outside `btrecord`) it takes the heroes,
their squares, their subordinates' squares, the camp-pet squares and the artifact from the server's own
`output.rounds[0].Input.self`, plays that team with the profiled template through `lineup._play`, and compares
result and damage with the server's. It also runs the server's own BtData with `host.run`, so a gap between
the server and the host is told apart from a gap in the rebuilt input. Prints one line per battle with no player
data (no uid, no names) and, per mode, the counts. Cases that stop a rebuild are counted by name: `no template`
(no login or no stage template in the capture), `no roster hero`, `no artifact level`, `no sub unit`, `multi-round`
and `error` (the host failed; a fresh runtime follows).

`limits <captures>` (OPT-47 step 4) counts every recorded battle of modes 14, 20, 73 and 75 (the player's own and the
records of others, once per distinct BtData and BtOutput) whose team of each round is inside its group's formation
limits (`team_limits`, `allowed`, `size_ok`) and prints the counts per mode and group. It reads no login: only the
recorded teams and the config.

`fetch` (OPT-32 step 6) opens the mode panels the way the client does and keeps the server's replies: logins as
`tools.fetch_records` does them, then one `{openPanel = {}}` per panel, in the order given, each once
(`gamelab.client.session.PanelSession`; modules and code places in `session.PANELS`). `plan` touches no network and
prints the request count. `run` takes the Lua and the schemas of the pack in use, as `tools.snapshot` does, prints its
number and refuses (exit 1) one with a file that is changed, missing or not in its manifest. It needs `--live` (the
official server, on the maintainer's say-so) or `--to 127.0.0.1:PORT`; the stream files go to `WORK/modes/state/fetch-<UTC>/` (an empty folder is removed). Pace, budget,
stop rules and exit codes are `tools.fetch_records`' (3 refusal ... 10 error); only counts are printed. Bad arguments
exit 2 before any file or socket is touched: no `--panel`, an unknown panel, `--pace` under 2, `--max-requests` above
600 or under the plan's count (2 logins + panels), both or neither of `--live` / `--to`, a `--to` that is not loopback.

`fetch plan|run --records union-campaign|dura|legend-trial [--ahead N]` and `--share dream-hunt|dream-realm [--per-id N]`
(OPT-47 F2 step 17a) take exactly one of `--panel`, `--records`, `--share` and need `--acct`; `run` verifies the pack as for `--panel`. They resolve the ids from the
account's newest login and the state folders, then call `tools.fetch_records` (the fetch, the store, the freshness
rule `--max-age`, the pace and the stop rules are its): Union Campaign the next stage and the `ahead - 1` after it
(`pick_stage`), Dura per tower the floors after the finished one, Legend Trial per open tower of the newest tower panel
reply the floors after the finished one (`legend_open`), Dream Hunt the `BossRaceShare` key of the week's group
(`hunt_battle`), Dream Realm the date's boss group (`pick_group`). `plan` prints the item count and the request upper
bound; a bound above `--max-requests`, or a record group the client shows no records button for, is exit 2.

`dream-realm` (OPT-32 step 4) plays the Dream Realm boss of a date for the account: `python -m tools.modes dream-realm
<captures> [--state DIR ...] [--account-from ...] [--date YYYY-MM-DD] [--boss-group G] [--level L] [--std-level S]
[--extra N] [--show] [-- lineup options]`. It resolves the boss and its inputs as the client does, then calls
`tools.lineup` (`--battle <BossID> --battle-kind dream-realm --score damage --std-level S --pool ...`).
- Group: the `bossCalendars` entry of the newest `openPanel` reply (by `svrMs`, over the captures and the `--state`
  folders; default `--state`: the folders of `<base>/modes/state/` for captures shaped `<base>/captures/streams/<name>`)
  whose `startTs` is the date's 00:00 UTC (MEASURED: every entry of every reply starts at 00:00 UTC). Past the last
  entry the calendar is read as a cycle (`ASSUMED: cycle`: entry `days since the first mod entry count`; the one reply
  seen has 8 entries for 8 groups). A date before the first entry needs `--boss-group`.
- Level, READ IN CODE (WORK/decompiled/hu_game_module6.lua:210800-210938, 211330-211390): the reply's `groups` entry of
  the group holds the server `level` (1 when there is none); when every `DreamBossDamageReward` row of that level's
  BossID is in the entry's `recvdDamageRewardIDs` and the level is below the group's row count (`GetEndlessLevel`),
  the client plays level + 1. At the endless level the client sets no level; this tool plays the server level there
  (ASSUMED).
- BtData group: `DreamBoss[group][level].BossID` (MEASURED 6 of 6 recorded battles: BtData.groupID is that BossID).
- Std level, READ IN CODE (hu_game_common3.lua:33666-33800): the day is the number of UTC calendar days from the
  season's open time to the date, inclusive (`ed.Time:SpanOfDaysInclusive`, "!*t" dates); the row is
  `DreamBossStdLevel[min(day, rows)][season]` when its `DisplayCondition` is `true`, else the tool stops. The season is
  the reply's `seasonType`. The open time is `ed.getSeasonOpenTsByTable` = `Season.OpenTs`, which the login's
  `base.enterSeasonTs` (`LoginModel:GetEnterSeasonTs`, hu_game_common2.lua:44638) equalled in 4 of 4 logins read
  (MEASURED); the tool reads the login field, as the plan did.
- Pool: heroes of the own Dream Realm battles (most used first), then `lineup.hero_pool` (record heroes, `--extra`
  strongest others), owned only, no repeats.

`dura` (OPT-33 step 7) plays the open floors of Dura's Trials (IdolTower, mode 73): `python -m tools.modes dura
<captures> [--state DIR ...] [--account-from ...] [--date] [--utc-offset H] [--tower T] [--from-floor A] [--to-floor B]
[--extra N] [--show] [-- lineup options]`; one `tools.lineup` run per floor (`--battle <BattleGroupID>:0 --battle-kind
dura --score win`).
- Day, READ IN CODE (game_common1.lua:82078-82099): ScheduleOpenedDays = passed days + 1; the open time is the login's
  `schedules` entry of the Schedule row of Type 17 (IdolTower; 968 opened 2026-09-23 00:00 UTC, MEASURED). The day
  counts midnights of the zone `--utc-offset` (default 0; the rotation flips at 00:00 UTC, MEASURED).
- Tower = IdolTowerPeriod[day].OpenTower (hu_game_common2.lua:19788-19870). Cap = floors whose UnlockCondition is `true`
  or whose UnlockDescParam[2] <= day (game_common2.lua:22022-22030). Hero limits (OPT-47 step 5):
  `team_limits` reads each floor's BattlePrLimit rows (job, race, allowed ids, count; READ IN CODE hu_game_common2.lua
  213600-214520), the pool is cut per floor, a floor with fewer allowed owned heroes than `--size` is reported and
  skipped, a `--pool` after `--` with a hero outside the floor's limits is refused naming the hero, and a floor of a
  mode-75 (Defend) tower prints `UNVERIFIED: mode 75 has no reference battle`. `dream-realm` reads the boss group's limits the same way: it cuts the pool and applies the
  count limit as the team size.
- Progress: maxFinishedFloor of the newer of the login and an idolTower openPanel reply.
`legend-trial` (OPT-35 step 8) plays the open floors of the Legend Trial (the client's `Tower` feature, mode 20):
`python -m tools.modes legend-trial <captures> [--state DIR ...] [--account-from ...] [--date] [--tower TYPE]
[--from-floor A] [--to-floor B] [--extra N] [--show] [-- lineup options]`; one `tools.lineup` run per floor
(`--battle <BattleGroupID>:<BattleAttrRuleID> --battle-kind legend-trial --score win`).
- Floors, READ IN CONFIG (hot-update pack): `TowerFloor[season][type][floor]` holds BattleGroupID, BattleAttrRuleID and
  UnlockCondition (the newest season of the table; types 1-4). Nothing is computed from the floor number.
- Unlock, evaluated with the season phase of `tools.phase_buff` at the date (phase 3 opened 2026-12-06 00:00 UTC):
  `true`; `ed.ConditionX.IsSeasonPhase(n)` terms joined by ` or `; `ed.ConditionX.EpActiveDays()>=N` for any N (OPT-63): the season day
  at the date (`season_days`: the client's `GetCurrentPassedDay(Season[season].OpenTs)`, READ IN CODE hu_game_common1.lua:75947,
  hu_game_base.lua:62241; the open day is day 1, the count flips at 00:00 UTC) is at least N; with no open time the term is
  closed and the floors are counted as undecided. Any other string stops the command with the string named; the run
  prints `read N of M` over every TowerFloor row. The cap is the highest floor of the unbroken run of open floors from
  floor 1. Hired heroes whose hire has expired at the date leave the pool (`accounts.leave_out_expired_hires`).
- Hero restriction, READ IN CONFIG: the floor's BattleGroup `FieldIDs[1]` -> BattleField `PrLimitArray` -> BattlePrLimit
  `RaceParam` (`Proc_LimitHeroRaces`, hu_game_common2.lua:214320, READ IN CODE: `IsTagCanUse` is true only for the
  listed values when the limit is set); a hero's tag is `Unit.UnitRace` (`HeroData.GetTag` is column `UnitRace`,
  hu_game_module1.lua:58228, READ IN CODE; values are `enum.UnitRace`: 1 Human, 2 Elf, 3 Orc, 4 Undead, 5 God ...).
  MEASURED: the column is `UnitRace`, and Rolan (133) is 5 (God), not 1. The pool is filtered per floor.
- Progress, the newest `tower` `openPanel` reply (by `svrMs`, over the captures and the `--state` folders; its source is
  printed): `towerEntries` give `tower.level` (finished floors) and `isOpen`; the open towers are the entries with
  `isOpen`. `--tower TYPE` plays that type instead (progress from its entry, else 0). Floors run from level + 1 to
  the cap.
- Pool: the owned roster cut to the floor's races first, then heroes of the own mode-20 battles (most used first), then
  `lineup.hero_pool` of the cut roster (the stage-record heroes, then the `--extra` strongest, 20 when `--extra` is not given). A floor with fewer heroes than `--size` is reported "not enough heroes of <race>: N"
  and skipped. A BattlePrLimit of any FormationType but `LimitHeroRaces` stops the command with the type named.
- Inputs: `tools.modes check` rebuilds a mode-20 battle from the stage template and the login. "Outcome" means the (result,
  damage) pair: the host's outcome on the rebuilt input equals its outcome on the server's own input (MEASURED, 2 of 2
  mode-20 battles).
- `--carry [--records] [--searches N]` (OPT-63, OPT-73; `dura` too) plays a saved team of the floor or of a lower one alone first,
  then the owned heroes of the floor's stored records, and searches where both fail (docs/sim/optimizer.md, "Floor ladder (OPT-73)");
  `--report` counts the open floors with a saved winner and plays nothing (docs/sim/optimizer.md, "Legend Trial (OPT-63)").
- Floor config: MEASURED (3 of 3 mode-20 battles): stdLvID 0, influenceID 0, and group and rule equal the floor's
  TowerFloor row, which is what `legend-trial` builds.

`rounds` (OPT-47 step 9b): `python -m tools.modes rounds <capture folders of one day>` plays every round of the own Dream
Hunt (mode 94) battles alone through `lineup._play` with the round's field (`tpl["field"]`) and its recorded team and
squares, and prints `mode 94 (Dream Hunt): rounds equal to the recorded round's damage: N of M, in B of T battles`, with
a count of the battles not rebuilt by name ("no login", "no template", "no roster hero", "no artifact level", "no sub
unit"). The team comes from the rule, not from the recorded slot units: the field's NPC units (`lineup.field_npcs`) are
added by `_play`. MEASURED (hot-update pack): 55 of 55 rounds of the battles that could be rebuilt. Each battle reads its own uid's login from all
the folders, so give the folders of the day it was played; an as-of-battle account is not built.

`dream-hunt` (OPT-47 D): `python -m tools.modes dream-hunt <capture folders> [--acct NAME] [--date YYYY-MM-DD] [--show |
--back-test | search options]`. It resolves the open Dream Hunt week from the login (`hunt_week`: the span, the start and
the week from the schedule's start time), reads the five fields, builds the start from the newest own battle or
`--teams`, and runs `tools.team_split.improve` over the split of heroes and artifacts, scoring each field on one hosted
engine start (`HuntScorer`). `--back-test` checks the week rule, the scorer and the server's record against every
recorded battle. The rules, the counts and what is not done are in docs/sim/rules.md ("Dream Hunt week (OPT-47)",
"Dream Hunt score (OPT-47)") and docs/sim/optimizer.md ("Dream Hunt (OPT-47)").
"""
import argparse
import contextlib
import datetime
import hashlib
import inspect
import json
import math
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import luajit  # noqa: E402
from gamelab.learn import examples as learn_examples  # noqa: E402
from gamelab.learn.order import MoveOrder  # noqa: E402
from gamelab.paths import work_dir  # noqa: E402
from gamelab.server import codec  # noqa: E402
from gamelab.sim import search_key  # noqa: E402
from gamelab.web.build import read_mode_names  # noqa: E402
from tools import accounts, briefs, fetch_records, hunt_mix, lineup, replay_battles, score_pool, team_split  # noqa: E402

MODES = (14, 73, 20, 96)
MODE_NAMES = {14: "Dream Realm", 73: "Dura's Trials", 20: "Legend Trial", 96: "Union Campaign"}


def default_rule(cfg, group, mode):
    """The attribute rule a battle of `group` and `mode` plays when its BtData names none: the game's own
    `ed.getDefaultAttrRuleID(group, mode, category)` with `category = ed.GetBattleModeCategory(mode)`, then the fallback
    `GetAttrRuleID` applies: 1 when the call gives nothing above 0. READ IN CODE: hu_game_module1.lua 43735-43792
    (`BattleGroup.AttrRuleID` when above 0, else `BattleModeCategory.BattleAttrRuleID` of the category given) and
    77964-78016 (`GetAttrRuleID`; `GetModeCategory` 77640-77662)."""
    return int(cfg.eval("""function(g, m)
        local c = ed.GetBattleModeCategory(m)
        local r = ed.getDefaultAttrRuleID(g, m, c)
        if r and r > 0 then return r end
        return 1
    end""")(group, mode))


def own_battles(dirs, pool, key, modes, uid=None):
    """(dir, stream, frame, path, BtData, BtOutput) for every own battle of `modes` in the `_dn.bin` streams of `dirs`:
    a reply that holds a BtData beside a BtOutput, outside `btrecord` (the other players' records); with `uid` only
    those whose first own player (`self.players[0].uid`) is that account's."""
    for d in dirs:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            try:
                found = list(replay_battles.battles_in(stream, pool, key))
            except Exception:  # not a gate stream (other hosts in the same capture; as lineup._messages)
                continue
            for i, path, data, out in found:
                if "btrecord" not in path and data.mode in modes and (
                        uid is None or not len(data.self.players) or data.self.players[0].uid == uid):
                    yield str(d), stream, i, path, data, out


def recorded_team(out, k=0):
    """(heroes, {hero: square}, {(hero, subordinate tid): square}, [pet squares: pet, pet subordinate], artifact id or
    None) from round `k`'s (default the first) `Input.self` of the server's BtOutput. The pet squares come in that order."""
    team = out.rounds[k].Input.self
    heroes, hero_sq, sub_sq, pet_sq = [], {}, {}, [None, None]
    for u in team.slotUnits:
        k = u.unitKey
        body = k.WhichOneof("body")
        if body == "player":
            heroes.append(k.player.hid)
            hero_sq[k.player.hid] = u.slotID
        elif body == "campPet":
            pet_sq[0] = u.slotID
        elif body == "subordinate":
            sup = k.subordinate.superior
            if sup.HasField("player"):
                sub_sq.setdefault((sup.player.hid, k.subordinate.tid), u.slotID)
            elif sup.HasField("campPet"):
                pet_sq[1] = u.slotID
    art = team.fairies[0].fairyID if len(team.fairies) else None
    return heroes, hero_sq, sub_sq, pet_sq, art


@contextlib.contextmanager
def quiet():
    """fd 1 to /dev/null: the game's Lua prints about 200 lines a battle (as lineup._init_worker)."""
    sys.stdout.flush()
    saved = os.dup(1)
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.close(null)
    try:
        yield
    finally:
        os.dup2(saved, 1)
        os.close(saved)


def rebuild(acc, data0, cfg, tpl_self, out, d):
    """(verdict, (result, damage) or None) of one own battle rebuilt from the template `data0`, the login in `acc` and
    the server's team in `out`. verdict: "ok" (played), "multi-round", "no roster hero", "no artifact level", "no sub unit",
    "error"."""
    from gamelab.paths import work_dir
    from gamelab.sim import host
    if len(out.rounds) != 1:
        return "multi-round", None
    heroes, hero_sq, sub_sq, pet_sq, art = recorded_team(out)
    roster = {h.tid: h.SerializeToString() for h in acc["user"].heroes}
    if any(h not in roster for h in heroes):
        return "no roster hero", None
    level = None
    if art:
        owned = {f.tid: f.level for f in acc["user"].fairies}
        if art not in owned:
            return "no artifact level", None
        level = owned[art]
    rule, group = d.attrRuleID, d.groupID
    if not rule:  # the BtData names no rule (mode 96): the game plays the mode's default rule
        rule = default_rule(cfg, group, d.mode)  # `lineup._play` writes it into the BtData it plays, a copy
    tmpl = lineup.template_team(tpl_self, lineup.use_camp_pet(cfg, rule))
    lineup.add_config_subs(tmpl, cfg, heroes)
    slots = [hero_sq[h] for h in heroes]
    for h, x in lineup.sub_units(tmpl, heroes):
        key = (h, x["unitKey"]["subordinate"]["tid"])
        if key not in sub_sq:
            return "no sub unit", None
        slots.append(sub_sq[key])
    profile = lineup.battle_profile(data0, d.mode, d.stdLvID)
    try:
        lineup._init(str(work_dir()), profile.SerializeToString(), tmpl, roster,
                     host.default_ults(cfg, group)[0])
        pets = lineup._team_pets(heroes, rule) if tmpl["pet_start"] else ()
        if pets:
            slots += [s for s in pet_sq[:len(pets)] if s is not None]
            if len(slots) != len(lineup.team_units(tmpl, heroes)) + len(pets):
                slots = slots[:len(lineup.team_units(tmpl, heroes))]  # a pet square not recorded: its start square
        task = (d.stdLvID, group, rule, tuple(heroes), d.seed, (art, level) if art else None, tuple(slots))
        *_, res, dmg = lineup._play(task)
    except Exception:
        return "error", None
    return ("ok", (res, dmg)) if res is not None else ("error", None)


def check(dirs):
    from google.protobuf import message_factory
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    bt_msg = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtMsg"))
    total = {m: Counter() for m in MODES}
    cfg = host.new_runtime()
    host.load(cfg)
    srv = None
    for d in dirs:
        name = Path(d).name
        battles = list(own_battles([d], pool, key, MODES))
        if not battles:
            print(f"{name}: 0 battles")
            continue
        try:
            # a recorded battle is rebuilt with its own capture's login, not today's fetch-session one
            acc = accounts.read_account([d], pool, key, account_from="none")  # a mixed folder: AccountError
            if acc["data"] is None:
                raise ValueError("no stage template")
            data0, _ = lineup.play_account(acc, "template")
            tpl_self = host.lua_shape(acc["up"].fields[0].self)
        except (ValueError, accounts.registry.AccountError):
            acc = None
        for _, stream, i, path, data, out in battles:
            c = total[data.mode]
            c["all"] += 1
            host_on_server = None
            try:
                if srv is None:
                    srv = host.new_runtime()
                    host.load(srv)
                with quiet():
                    o = host.run(srv, host.lua_shape(replay_battles.battle_msg(bt_msg, data, out)))
                host_on_server = (o.get("result", 0), o.get("damage", 0))
            except Exception:
                srv = None  # a Lua error leaves the engine mid-battle: a fresh runtime for the next battle
            server = (out.result, out.damage)
            if acc is None:
                verdict, got = "no template", None
            else:
                with quiet():
                    verdict, got = rebuild(acc, data0, cfg, tpl_self, out, data)
            c[verdict] += 1
            if got is not None:
                c["server"] += got == server
                c["host"] += host_on_server is not None and got == host_on_server
                word = "match" if got == server else "differs"
                if host_on_server is not None:
                    word += "; host-on-input " + ("same" if got == host_on_server else "other")
            else:
                word = verdict
            c["host_ok"] += host_on_server == server
            print(f"  {name} #{i} mode {data.mode} group {data.groupID}: {word}"
                  f"; host on the server's input {'matches' if host_on_server == server else 'differs'}")
    for m in MODES:
        c = total[m]
        print(f"mode {m} ({MODE_NAMES[m]}): rebuilt {c['server']} of {c['all']} own battles give the server's result"
              f" and damage; {c['host']} of {c['all']} give the host's outcome on the server's own input"
              + (f"; not rebuilt: { {k: v for k, v in c.items() if k not in ('all', 'server', 'host', 'host_ok', 'ok')} }"
                 if c['all'] - c['ok'] else "")
              + f"; host on the server's input equals the server in {c['host_ok']}")
    return total


def panel_list(names):
    """The panels asked for, in first-appearance order, each once."""
    return list(dict.fromkeys(names))


def validate_fetch(ap, args):
    """Argument errors exit 2 before any file or socket is touched; returns (panels, (host, port) of --to or None).
    Exactly one of `--panel`, `--records`, `--share` is given; with `--records` or `--share` the panels are None."""
    from gamelab.client.session import PANELS
    given = [n for n, v in (("--panel", args.panel), ("--records", args.records), ("--share", args.share)) if v]
    if len(given) != 1:
        ap.error("give exactly one of --panel, --records, --share" + (f" (got {', '.join(given)})" if given else ""))
    if args.panel:
        for opt, v, goes in (("--ahead", args.ahead, "--records"), ("--per-id", args.per_id, "--share"),
                             ("--max-age", args.max_age, "--records or --share")):
            if v is not None:
                ap.error(f"{opt} goes with {goes}")
    panels = None
    if args.panel:
        names = [n for group in args.panel for n in group]
        unknown = sorted({n for n in names if n not in PANELS})
        if unknown:
            ap.error(f"unknown panel(s): {', '.join(unknown)} (choose from {', '.join(PANELS)})")
        panels = panel_list(names)
    floor = fetch_records.PACE_FLOOR
    if not math.isfinite(args.pace) or args.pace < floor:
        ap.error(f"--pace must be at least {floor:g} seconds")
    if panels is not None:
        need = 2 + len(panels)
        if not need <= args.max_requests <= fetch_records.MAX_REQUESTS:
            ap.error(f"--max-requests must be from {need} (2 logins + {len(panels)} panels) to {fetch_records.MAX_REQUESTS}")
    else:
        if not 1 <= args.max_requests <= fetch_records.MAX_REQUESTS:
            ap.error(f"--max-requests must be from 1 to {fetch_records.MAX_REQUESTS}")
        if args.ahead is not None and not args.records:
            ap.error("--ahead goes with --records")
        if args.ahead is not None and args.ahead < 1:
            ap.error("--ahead must be 1 or more")
        if args.per_id is not None and not args.share:
            ap.error("--per-id goes with --share")
        if args.per_id is not None and not 0 <= args.per_id <= fetch_records.PER_ID_MAX:
            ap.error(f"--per-id is 0 to {fetch_records.PER_ID_MAX}")
        if args.max_age is None:
            args.max_age = 24.0
        if not math.isfinite(args.max_age) or args.max_age < 0:
            ap.error("--max-age must not be negative")
    if args.fetch_cmd == "plan":
        return panels, None
    if args.live and args.to:
        ap.error("--live and --to exclude each other")
    if not args.live and not args.to:
        ap.error("give --to 127.0.0.1:PORT or --live")
    if args.live:
        return panels, None
    host_, _, port = args.to.rpartition(":")
    if host_ not in fetch_records.LOOPBACK:
        ap.error("--to takes only 127.0.0.1:PORT; use --live for the official server")
    if not port.isdigit() or not 0 < int(port) < 65536:
        ap.error("--to needs a port: 127.0.0.1:PORT")
    return panels, (host_, int(port))


def fetch_plan(args, panels, out=print):
    out(f"panels: {len(panels)} ({', '.join(panels)}); requests: {2 + len(panels)} (2 logins + {len(panels)} panels), "
        f"budget {args.max_requests}")
    secs = (2 + len(panels)) * args.pace
    out(f"at {args.pace:g} s per request: {secs:.0f} s ({secs / 60:.1f} min)")
    return 0


def fetch(args, rk, sk, cfg, roots, panels, base, pool, out=print, *, uid):
    """The `fetch run` command after the arguments and inputs are checked and the pack is chosen; returns the exit code.
    `base` is where the session folder goes, `pool` the pack's schemas. `uid` is the account (`--acct`): its template,
    and with `--live` the uid the login reply must carry (ENV-2)."""
    from gamelab.client.session import PanelSession, panel_wire_ids
    try:
        tpl = fetch_records.template(roots, rk, pool, uid=uid)
    except fetch_records.Missing as e:
        print(f"cannot run, missing: {e}", file=sys.stderr)
        return 1
    gate = fetch_records.first_gate(cfg, rk, sk, pool) if args.live else args.to
    cfg = {**cfg, "host": {**cfg["host"], "gate": [gate], "aoi": []}}
    folder = fetch_records.session_folder(base)
    transport = fetch_records.make_transport(folder, args.live, panel_wire_ids(panels), rk)
    outcome = PanelSession(transport, rk, sk, cfg, tpl, panels, pool=pool, pace=args.pace,
                           max_requests=args.max_requests, expect_uid=uid if args.live else None).run()
    if not any(folder.iterdir()):
        folder.rmdir()
    out(f"requests sent: {outcome.requests} of {args.max_requests}; panels opened: {len(outcome.groups)} of {len(panels)}")
    out("stopped: " + (f"{outcome.stop} ({outcome.detail})" if outcome.stop and outcome.detail
                       else outcome.stop or "no, finished"))
    return outcome.code


# ---- fetch --records / --share (OPT-47 F2 step 17a) ----
FETCH_RECORDS = ("union-campaign", "dura", "legend-trial")
FETCH_SHARES = {"dream-hunt": 6, "dream-realm": 1}   # enumx.ShareLineupType: BossRace 6, DreamBoss 1 (fetch_records.SHARE_TYPES)
FETCH_AHEAD = 9    # floors or stages ahead of the account's progress (the plan's F-union/F-dura/F-legend runs)
FETCH_PER_ID = 10  # records queried per share list, as `tools.fetch_records`


def floors_ahead(done, groups, ahead):
    """The battle groups of the `ahead` floors after floor `done` that exist in `groups` {floor: group}, floor order."""
    return [groups[f] for f in range(done + 1, done + ahead + 1) if f in groups]


def union_ahead(stage_id, wave_id, groups, ahead):
    """The groups of the stage the client opens next (`pick_stage`) and the `ahead - 1` after it, cut at the last stage;
    none when every stage is cleared. `groups`: BattleGroupId of stage 1..last."""
    stage, _, cleared = pick_stage(stage_id, wave_id, UNION_WAVES, len(groups))
    return [] if cleared else list(groups[stage - 1:stage - 1 + ahead])


def dura_ahead(done, floors, ahead):
    """The groups of the `ahead` floors after each tower's finished floor, every tower of `floors` {tower: {floor:
    (group, ...)}} (`read_idol_config`), each group once. `done` {tower: finished floor}; a tower not in it is at 0."""
    out = []
    for tower in sorted(floors):
        out += floors_ahead(done.get(tower, 0), {f: v[0] for f, v in floors[tower].items()}, ahead)
    return list(dict.fromkeys(out))


def legend_ahead(entries, towers, ahead):
    """The groups of the `ahead` floors after the finished floor of each open tower of the newest `tower` panel reply
    (`legend_open`); `entries` None is no reply. `towers` {tower: {floor: (group, rule, condition)}}
    (`read_legend_config`). ValueError: no reply (naming `--panel legend-trial`) or an open tower the config lacks."""
    if entries is None:
        raise ValueError("no tower openPanel reply of the account in the captures or state folders: fetch the panel "
                         "first (python -m tools.modes fetch run --panel legend-trial)")
    out = []
    for tower, done in legend_open(entries):
        if tower not in towers:
            raise ValueError(f"tower {tower} is not in the game's TowerFloor config")
        out += floors_ahead(done, {f: v[0] for f, v in towers[tower].items()}, ahead)
    return list(dict.fromkeys(out))


def hunt_share_id(shares, group):
    """The `BossRaceShare` key whose BattleGroupID is `group` (`shares` {key: BattleGroupID}; READ IN CODE
    `GetShareIDByBattleGroupID`, hu_game_module8.lua 121500-121530). ValueError when there is none, or more than one
    (the client takes the first in table order, which is not defined)."""
    ids = sorted(i for i, g in shares.items() if g == group)
    if not ids:
        raise ValueError(f"BossRaceShare has no row for the week's battle group {group}: the list cannot be named")
    if len(ids) > 1:
        raise ValueError(f"BossRaceShare has {len(ids)} rows for the week's battle group {group}: the client takes the "
                         "first in table order, which is not defined")
    return ids[0]


def realm_share_group(calendar, date):
    """The boss group of `date` from the panel's calendar for a share list (`pick_group`), only when a calendar entry
    starts that day. A group read as `ASSUMED: cycle` would request a guessed id: ValueError naming `--panel dream-realm`."""
    group, note = pick_group(calendar, date)
    if note != "calendar":
        raise ValueError(f"the Dream Realm calendar has no entry for {date} ({note}): the group would be a guess; "
                         "fetch a newer panel first (python -m tools.modes fetch run --panel dream-realm)")
    return group


def read_share_config(lua):
    """{BossRaceShare key: BattleGroupID} through the client's table (as `read_hunt_config`)."""
    f = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('BossRaceShare') end)
      local rows = {}
      for id, r in pairs(ed.getDataTable('BossRaceShare') or {}) do rows[#rows + 1] = {id, r.BattleGroupID or 0} end
      return rows
    end""")
    return {int(v[1]): int(v[2]) for v in f().values()}


def fetch_items(args, name, rk, roots, now):
    """The ids a `fetch --records|--share` names, from the account's newest login and the state folders: the battle
    groups (records) or [(type, id)] (shares), in order, each once. ValueError (a stop, naming the missing input): no
    login of the account, no panel reply, no `BossRaceShare` row. Reads only local files."""
    from gamelab.sim import host
    pool, key = host.pool(), rk
    dirs = [str(r) for r in roots]
    state = dirs + [str(s) for s in default_state(dirs)]
    acc = accounts.read_account(dirs, pool, key, acct=name, account_from="auto")
    lua = host.new_runtime()
    host.load(lua)
    ahead = args.ahead or FETCH_AHEAD
    user = acc["user"]
    if args.share == "dream-hunt":
        rows, weeks = read_hunt_config(lua)
        group = hunt_battle(rows, weeks, hunt_entries(user), now)[3]
        return [(FETCH_SHARES["dream-hunt"], hunt_share_id(read_share_config(lua), group))]
    if args.share == "dream-realm":
        reply = newest_reply(state, "dreamBoss", "openPanel", pool, key, usable=lambda r: len(r.bossCalendars) > 0,
                             uid=acc["uid"])
        if reply is None:
            raise ValueError("no dreamBoss openPanel reply of the account in the captures or state folders: fetch the "
                             "panel first (python -m tools.modes fetch run --panel dream-realm)")
        return [(FETCH_SHARES["dream-realm"], realm_share_group(
            [(c.startTs, c.bossGroup) for c in reply[0].bossCalendars],
            datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()))]
    if args.records == "union-campaign":
        _, _, groups = read_union_config(lua)
        events = [(acc["user_ms"], 0, (user.magicTalentTower.stageID, user.magicTalentTower.waveID)
                   if user.HasField("magicTalentTower") else None, "login")]
        events += union_events(state, pool, key, acc["uid"])[0]
        (sid, wid), _ = union_progress(events)
        return union_ahead(sid, wid, groups, ahead)
    if args.records == "dura":
        _, floors, _ = read_idol_config(lua)
        done = {b.id: b.maxFinishedFloor for b in user.idolTower.baseInfos}
        reply = newest_reply(state, "idolTower", "openPanel", pool, key, uid=acc["uid"])
        if reply and reply[1] > acc["user_ms"]:
            done = {b.id: b.maxFinishedFloor for b in reply[0].trialBaseInfos}
        return dura_ahead(done, floors, ahead)
    reply = newest_reply(state, "tower", "openPanel", pool, key, uid=acc["uid"])
    entries = None if reply is None else [(e.tower.typ, e.tower.level, e.isOpen) for e in reply[0].towerEntries]
    return legend_ahead(entries, read_legend_config(lua)[1], ahead)


def fetch_named(args, name, uid, now=None, out=print):
    """`fetch plan|run --records|--share` after the arguments are checked; returns the exit code. Resolves the ids
    (`fetch_items`), checks them as `tools.fetch_records` does (record groups need `group_failures`), prints the item
    count and the request upper bound, exits 2 when the bound is above `--max-requests`, and for `run` hands the items
    to `tools.fetch_records.run` (one live session per account: `accounts.guarded`). `run` chooses and verifies the pack
    as `--panel` does, before the ids are read from it: a process holds the schemas of one pack."""
    from gamelab.paths import InsideRepoError
    from tools import mode_smoke, snapshot
    share, base, pack = args.share is not None, None, None
    try:
        rk, sk, cfg, roots = fetch_records.inputs(need_keys=True)
        if args.fetch_cmd == "run":
            base = work_dir("records") / "sessions"  # in the main work folder: before the pack is chosen
            mode_smoke.use_hotupdate_pack()
            pack = snapshot.open_pack()
            out(f"pack {pack.number}")
    except fetch_records.Missing as e:
        print(f"cannot {args.fetch_cmd}, missing: {e}", file=sys.stderr)
        return 1
    except (InsideRepoError, snapshot.PackError) as e:
        print(f"cannot {args.fetch_cmd}: {e}", file=sys.stderr)
        return 1
    now = int(datetime.datetime.now(datetime.timezone.utc).timestamp()) if now is None else now
    try:
        items = fetch_items(args, name, rk, roots, now)
    except ValueError as e:
        print(f"cannot {args.fetch_cmd}: {e}", file=sys.stderr)
        return 1
    items = list(dict.fromkeys(items))
    if not share:
        bad = fetch_records.group_failures(items)
        for g, why in bad.items():
            print(f"group {g} {why}", file=sys.stderr)
        if bad:
            return 2
    args.shares = items if share else []
    per_id = FETCH_PER_ID if args.per_id is None else args.per_id
    args.per_id = per_id
    db = fetch_records.open_store(base).db if fetch_records.records._store_exists() else None
    fresh = (fetch_records.fresh_shares if share else fetch_records.fresh_groups)(
        db, set(items), args.max_age, now * 1000, uid)
    per = 1 + per_id if share else fetch_records.PER_GROUP
    todo, bound, secs = fetch_records.plan_numbers(items, fresh, args.pace, per)
    out(f"items: {len(items)}, fetched within {args.max_age:g} h: {len(fresh)}, to fetch: {todo}")
    if not todo:
        out("requests: 0")
    elif share:
        out(f"requests: {'' if per_id == 0 else 'at most '}{bound} (2 logins + {todo} list{'s' * (todo != 1)}"
            + (f" + up to {todo * per_id} record queries)" if per_id else ")"))
    else:
        out(f"requests: at most {bound} (2 logins + {todo} group{'s' * (todo != 1)} x up to {per} requests)")
    out(f"request upper bound: {bound} (budget {args.max_requests}, {'within' if bound <= args.max_requests else 'OVER'}"
        f"); at {args.pace:g} s per request: {secs:.0f} s ({secs / 60:.1f} min)")
    if bound > args.max_requests:
        print(f"the bound {bound} is above --max-requests {args.max_requests}", file=sys.stderr)
        return 2
    if args.fetch_cmd == "plan" or not todo:
        return 0
    return accounts.guarded(args.live, name, lambda: fetch_records.run(args, rk, sk, cfg, roots, items, uid=uid,
                                                                       pool=pack.pool, base=base))


# ---- dream-realm (OPT-32 step 4) ----
DAY = 86400


def parse_date(text):
    """A `YYYY-MM-DD` date (nothing else: `date.fromisoformat` takes more forms) -> datetime.date; ValueError."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text or "")
    if not m:
        raise ValueError(f"--date {text!r}: expected YYYY-MM-DD")
    try:
        return datetime.date(*map(int, m.groups()))
    except ValueError:
        raise ValueError(f"--date {text!r}: not a calendar date") from None


def day_ts(date):
    """00:00 UTC of `date` as seconds."""
    return int(datetime.datetime(date.year, date.month, date.day, tzinfo=datetime.timezone.utc).timestamp())


def date_text(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")


def base_of(dirs):
    """`<base>` of the first captures folder shaped `<base>/captures/streams/<name>`, else None."""
    for d in map(Path, dirs):
        if d.parent.name == "streams" and d.parent.parent.name == "captures":
            return d.parents[2]
    return None


def default_state(dirs):
    """The folders under `<base>/modes/state/` of each captures folder's base, without the runs against a server on this
    machine (`lineup.is_offline_run`): their replies are made up."""
    out, seen = [], []
    for d in map(Path, dirs):
        b = base_of([d])
        if b is not None and b not in seen:
            seen.append(b)
            sub = b / "modes" / "state"
            if sub.is_dir():
                out += [p for p in sorted(sub.iterdir()) if p.is_dir() and not lineup.is_offline_run(p)]
    return out


def account_dirs(dirs, pool, key, uid):
    """The folders of `dirs` that belong to account `uid` (`accounts.split_folders`): those whose connections all carry
    `uid`, by the three kinds of evidence of `accounts.folder_uids` (ENV-3): login or reconnect, continued connection, own battle. Folders with no such evidence are kept
    only when the folders read hold one account, and are counted in a printed line otherwise; a folder of another
    uid, or mixed, is left out. `uid` None: all."""
    return accounts.account_dirs(dirs, uid, pool, key)


def settle(args, acc):
    """After `accounts.read_account` of a play command: refuse an unregistered account when a registry exists (the
    results folder needs a name), set `args.uid` (always passed on to tools.lineup) and `args.area` (the name)."""
    registry = accounts.registry
    if acc["name"] is None and registry.load():
        raise registry.AccountError(f"{acc['note']} is not registered: python -m tools.accounts add NAME")
    if registry.load():  # the results folder is `<base>/modes/<name>`: refuse while the flat files are not moved
        base = base_of(args.captures)
        registry.require_adopted(base if base else work_dir())
    args.uid, args.area = acc["uid"], acc["name"]
    return acc


def refuse(e):
    """Exit for a failed account read: an AccountError prints without a uid and exits 2, a ValueError as before. An
    account with no stage template (`lineup.NoTemplate`) prints its line and exits 1, as `tools.lineup` does."""
    if isinstance(e, accounts.registry.AccountError):
        print(f"modes: {e}", file=sys.stderr)
        sys.exit(2)
    if isinstance(e, lineup.NoTemplate):
        print(f"modes: {e}", file=sys.stderr)
        sys.exit(1)
    sys.exit(str(e))


def results_folder(args):
    """`<base>/modes/<name>` (or the work folder's `modes/<name>`); no name (no registry): `modes/` as before."""
    base = base_of(args.captures)
    folder = base / "modes" if base else work_dir("modes")
    return folder / args.area if getattr(args, "area", None) else folder


def newest_reply(dirs, module, body, pool=None, key=None, usable=None, uid=None):
    """(reply message of `module`.`body`, svrMs, folder) of the newest reply (by `svrMs`, then read order) in the
    `_dn.bin` streams of `dirs` whose `cs.Dn` reply is `module` with oneof `body` (`dreamBoss`, `openPanel`) and for
    which `usable(message)` holds (default: any); None when there is none. With `uid`, only the folders of that
    account (`account_dirs`): the reply carries no uid, its capture's login does."""
    return newest_replies(dirs, {module: (body, usable)}, pool, key, uid)[module]


def newest_replies(dirs, wanted, pool=None, key=None, uid=None):
    """{module: `newest_reply`'s result} for `wanted` {module: (body, usable or None)}, in one reading of the streams."""
    from gamelab.sim import host
    pool, key = pool or host.pool(), key or codec.request_key()
    dirs = account_dirs(dirs, pool, key, uid)
    found, n = dict.fromkeys(wanted), 0
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                n += 1
                module = m.WhichOneof("reply") if m.DESCRIPTOR.full_name == "cs.Dn" else None
                if module not in wanted:
                    continue
                inner, (body, usable), best = getattr(m, module), wanted[module], found[module]
                if inner.WhichOneof("body") != body or (usable and not usable(getattr(inner, body))):
                    continue
                if best is None or (m.svrMs, n) > best[:2]:
                    found[module] = (m.svrMs, n, getattr(inner, body), str(d))
    return {k: b and (b[2], b[0], b[3]) for k, b in found.items()}


def pick_group(calendar, date):
    """(boss group, note) of the calendar entry `(startTs, bossGroup)` of `date`: the entry that starts at its 00:00
    UTC; past the last entry the cycle (entry `days since the first mod count`, noted `ASSUMED: cycle`). ValueError
    for an empty calendar, a date before the first entry or a gap between entries."""
    cal = sorted(calendar)
    if not cal:
        raise ValueError("the openPanel reply has no calendar: give --boss-group")
    t = day_ts(date)
    if t < cal[0][0]:
        raise ValueError(f"{date} is before the first calendar entry ({date_text(cal[0][0])}): give --boss-group")
    for start, group in cal:
        if start == t:
            return group, "calendar"
    if t > cal[-1][0]:
        return cal[((t - cal[0][0]) // DAY) % len(cal)][1], "ASSUMED: cycle"
    raise ValueError(f"{date} is inside the calendar but starts no entry: give --boss-group")


def pick_level(server_level, received, rewards, n_rows):
    """(level played, server level, note) from the entry's `level` (None or 0 when the group has no entry),
    its received reward IDs, the IDs of the rewards of every level (list indexed from level 1) and the group's row count
    (READ IN CODE hu_game_module6.lua:210858-210886: +1 when all of the server level's rewards are received and the
    level is below `GetEndlessLevel`)."""
    if not server_level:
        return 1, None, "no entry for the group: level 1"
    if not 1 <= server_level <= len(rewards):
        raise ValueError(f"server level {server_level} is outside the group's rows (1..{len(rewards)})")
    got = set(received)
    if all(r in got for r in rewards[server_level - 1]):
        if server_level < n_rows:
            return server_level + 1, server_level, "all rewards received: +1"
        return server_level, server_level, "all rewards received at the endless level: no +1"
    return server_level, server_level, "rewards open: server level"


def day_number(open_ts, ts):
    """UTC calendar days from `open_ts` to `ts`, inclusive (`ed.Time:SpanOfDaysInclusive`, "!*t" dates)."""
    return (ts // DAY - open_ts // DAY) + 1


def pick_std_level(rows, day, season):
    """(StdLevelID, row number) of `rows` {day: (StdLevelID, DisplayCondition)} of the season: row `min(day, len)`
    (READ IN CODE hu_game_common3.lua:33766-33797). ValueError for a row that is missing or whose condition is not
    `true` (the client runs `ed.ConditionX.Run` on it: not read here)."""
    if not rows:
        raise ValueError(f"DreamBossStdLevel has no rows for season {season}: give --std-level")
    n = min(max(day, 1), len(rows))
    if n not in rows:
        raise ValueError(f"DreamBossStdLevel season {season} has no row {n}: give --std-level")
    std, cond = rows[n]
    if cond != "true":
        raise ValueError(f"DreamBossStdLevel season {season} row {n}: DisplayCondition {cond!r} is not 'true' (the "
                         "client runs it as a condition; not read here): give --std-level")
    return std, n


def read_dream_config(lua, group, season):
    """({level: (BossID, [reward IDs])} as lists indexed from 1, {row: (StdLevelID, str(DisplayCondition))} of
    `season` or None) read through the game's config tables (the client's `getDataTable`/`getIndexTable`); the first
    is None when `group` is not in DreamBoss."""
    from gamelab.sim import host
    f = lua.eval("""function(group, season)
      for _, n in ipairs{'DreamBoss', 'DreamBossDamageReward', 'DreamBossStdLevel'} do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      local rows = ed.getDataTable('DreamBoss')[group]
      local boss, rew = nil, {}
      if rows then
        boss = {}
        local idx = ed.getIndexTable('DreamBossDamageReward').BossID
        for i, r in ipairs(rows) do
          boss[i] = r.BossID
          local ids = {}
          for _, id in ipairs(idx[r.BossID] or {}) do ids[#ids + 1] = id end
          rew[i] = ids
        end
      end
      local std = {}
      for day, byseason in pairs(ed.getDataTable('DreamBossStdLevel')) do
        local r = byseason[season]
        if r then std[day] = {r.StdLevelID, tostring(r.DisplayCondition)} end
      end
      return boss, rew, std
    end""")
    boss, rew, std = f(group, season)
    std = {k: (v[1], v[2]) for k, v in std.items()}
    if boss is None:
        return None, std
    return list(zip(host.to_py(boss), host.to_py(rew))), std


def own_pools(dirs, acc, pool, key, extras, modes=(14,), keep=None):
    """`own_pool` for each of `extras` (None: every hero of the roster), the captures read once. All are one order: a pool with fewer
    extra heroes is the beginning of one with more."""
    roster = {h.tid: h.gs for h in acc["user"].heroes if keep is None or keep(h.tid)}
    used = Counter()
    for *_, out in own_battles(dirs, pool, key, modes, acc.get("uid")):
        used.update(recorded_team(out)[0])
    first = [h for h, _ in sorted(used.items(), key=lambda x: (-x[1], x[0]))]
    return [[h for h in dict.fromkeys(first + lineup.hero_pool(acc["deployed"], roster, extra)) if h in roster] for extra in extras]


def own_pool(dirs, acc, pool, key, extra, modes=(14,), keep=None):
    """Hero IDs to try: heroes of the own battles of `modes` (default Dream Realm 14; most used first, then by ID),
    then `lineup.hero_pool`; the account's own heroes only, each once. `keep(tid)`: the roster is cut to the heroes it
    accepts first (the race limit of a floor), so the ranking and the `extra` limit act on the allowed heroes."""
    return own_pools(dirs, acc, pool, key, (extra,), modes, keep)[0]


def compare_recorded(best, recorded):
    """The back-test line (OPT-32): the best found damage per seed against the best recorded damage of the same boss
    in the captures (one seed each), or a note that none was recorded."""
    if not recorded:
        return "no recorded own battle of this boss in the captures to compare with"
    top = max(recorded)
    return (f"best recorded {top:,} of {len(recorded)} own battles: best found {'>=' if best >= top else '<'} "
            f"best recorded")


def dream_realm(args, lineup_args, out=print):
    """The `dream-realm` command after its arguments are parsed; returns the exit code."""
    search = getattr(args, "search", None)
    if search in ("climb", "charms"):   # as dream-hunt: the pack is chosen before any runtime or pool exists
        lineup.need_hotupdate_pack(f"dream-realm --search {search}", lambda msg: sys.exit(f"modes: {msg}"))
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    try:
        mine = user_pool(lineup_args)
    except ValueError as e:
        sys.exit(str(e))
    date = args.date_value
    pool, key = host.pool(), codec.request_key()
    if getattr(args, "back_test", False):
        cfg = host.new_runtime()
        host.load(cfg)
        _, _, failed, _ = dream_back_test(list(args.captures), pool, key, cfg, out)
        return 1 if failed else 0
    state = [Path(s) for s in args.state] if args.state else default_state(args.captures)
    try:
        acc = settle(args, accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                                 account_from=args.account_from or "auto"))
    except (ValueError, accounts.registry.AccountError) as e:
        refuse(e)
    when = getattr(args, "when", None)
    hired = accounts.leave_out_expired_hires(acc, int(time.time()) if when is None else when)
    report_hires(acc, hired, out, getattr(args, "date", None) is not None)
    try:
        refuse_hired(lineup_args, hired)
    except ValueError as e:
        sys.exit(str(e))
    reply = newest_reply(list(args.captures) + [str(s) for s in state], "dreamBoss", "openPanel", pool, key,
                         usable=lambda r: len(r.bossCalendars) > 0, uid=acc.get("uid"))
    if reply is None and args.boss_group is None:
        sys.exit("no dreamBoss openPanel reply in the captures or --state folders: give --boss-group "
                 "(or fetch one: tools.modes fetch run --panel dream-realm)")
    src = f"{Path(reply[2]).name}, reply of {date_text(reply[1] // 1000)} UTC" if reply else "none"
    panel = reply[0] if reply else None
    try:
        if args.boss_group is not None:
            group, how = args.boss_group, "--boss-group"
        else:
            group, how = pick_group([(c.startTs, c.bossGroup) for c in panel.bossCalendars], date)
    except ValueError as e:
        sys.exit(str(e))
    season = panel.dreamBoss.seasonType if panel else 0
    lua = host.new_runtime()
    host.load(lua)
    # the group is looked up with the season of the reply, or 0 (no std rows) when there is no reply
    bosses, std_rows = read_dream_config(lua, group, season)
    if bosses is None:
        sys.exit(f"BossGroup {group} is not in the game's DreamBoss config")
    entry = next((g for g in panel.dreamBoss.groups if g.bossGroup == group), None) if panel else None
    try:
        if args.level is not None:
            if not 1 <= args.level <= len(bosses):
                raise ValueError(f"--level {args.level}: group {group} has levels 1..{len(bosses)}")
            level, server, why = args.level, entry.level if entry else None, "--level"
        else:
            level, server, why = pick_level(entry.level if entry else None,
                                            entry.recvdDamageRewardIDs if entry else (),
                                            [r for _, r in bosses], len(bosses))
    except ValueError as e:
        sys.exit(str(e))
    boss_id = bosses[level - 1][0]
    if args.std_level is not None:
        std, std_src = args.std_level, "--std-level"
    else:
        open_ts = acc["user"].base.enterSeasonTs
        if not open_ts:
            sys.exit("the login has no base.enterSeasonTs (the season's open time): give --std-level")
        if not season:
            sys.exit("no season (the openPanel reply's seasonType): give --std-level")
        day = day_number(open_ts, day_ts(date))
        try:
            std, row = pick_std_level(std_rows, day, season)
        except ValueError as e:
            sys.exit(str(e))
        std_src = (f"day {day} of season {season}, row {row}, season opened {date_text(open_ts)} UTC (login of "
                   f"{Path(acc['user_dir']).name}, {date_text(acc['user_ms'] // 1000)} UTC)")
    out(f"Dream Realm {date}: group {group} ({how}; {src})")
    out(f"  server level {server}, level played {level} ({why}); {len(bosses)} levels")
    out(f"  BossID {boss_id}")
    out(f"  std level {std} ({std_src})")
    units = read_units(lua)
    try:
        lim = team_limits(lua, boss_id)
    except ValueError as e:
        sys.exit(str(e))
    size = size_of(lineup_args)
    size_args = []
    if not size_ok(size, lim):
        n, cmp = lim["count"]
        if any(a == "--size" or a.startswith("--size=") for a in lineup_args):
            sys.exit(f"--size {size} is outside the count limit of BossID {boss_id} ({cmp.replace('_', ' ')} {n})")
        size, size_args = n, ["--size", str(n)]  # the limit is the team size
    out(f"  team limits: {limits_text(lim)}; team size {size}")
    if mine is not None:
        try:
            check_user_pool(mine, lim, units, f"BossID {boss_id}")
        except ValueError as e:
            sys.exit(str(e))
    if args.show and args.search == "climb" and (args.teams is None or args.teams == "examples"
                                                  or hunt_share_k(args.teams) is not None):
        try:
            roster = round_state(acc)[2]
        except lineup.NoTemplate as e:
            refuse(e)
        except ValueError as e:
            sys.exit(f"modes: no account template to build teams from: {e}")
        if args.teams is None or args.teams == "examples":
            rows = dream_example_rows(args, lua, boss_id, out)
            if rows:
                fields = hunt_fields(lua, boss_id)
                allowed_roster = {h: v for h, v in roster.items() if allowed(h, lim, units) and h not in fields[1]["npc"]}
                for e in dream_example_entries(rows, roster, allowed_roster)[:5]:
                    out(f"  {e['label']}")
        dream_show_shares(args, dream_share_list([b for b, _ in bosses], boss_id), roster, out)
    if args.show:
        return 0
    if args.search == "climb":
        return dream_climb(args, lua, acc, pool, key, boss_id, std, lim, units, [b for b, _ in bosses],
                           list(args.captures) + [str(s) for s in state], hired, out)
    if args.search == "charms":
        from tools import charms
        return charms.study(args, lua, acc, pool, key, boss_id, std, lim, units,
                            list(args.captures) + [str(s) for s in state], hired, out)
    heroes = own_pool(list(args.captures) + [str(s) for s in state], acc, pool, key, args.extra,
                      keep=lambda h: allowed(h, lim, units))
    if len(heroes) < size and mine is None:
        out(f"Dream Realm {date}: not enough allowed heroes: {len(heroes)} of {size} ({limits_text(lim)})")
        return 0
    path = results_folder(args) / f"dream-realm-{date}.json"
    argv = [*args.captures, "--battle", str(boss_id), "--battle-kind", "dream-realm", "--score", "damage",
            "--std-level", str(std), "--pool", ",".join(map(str, heroes)), "--json", str(path)]
    for a in args.account_from or ():
        argv += ["--account-from", a]
    argv += ["--uid", str(args.uid)]
    code = lineup.main(argv + size_args + list(lineup_args))
    if code or "--plan" in lineup_args:
        return code  # a failed run, or a plan only (nothing is written)
    doc = json.loads(path.read_text(encoding="utf-8"))
    st = doc["stages"][str(boss_id)]
    seeds = len(doc["inputs"]["seed_list"])
    teams = st["ranking"] + st["placed"]
    best = max(t["damage"] for t in teams)
    out(f"Dream Realm {date}: best of {len(st['ranking'])} teams: {best // max(seeds, 1):,} per seed over {seeds} seeds")
    # the battle has no timestamp: the day is in the std level (it follows the schedule day), so boss and std level must match
    recorded = [o.damage for *_, d, o in own_battles(list(args.captures), pool, key, (14,), acc.get("uid"))
                if d.groupID == boss_id and d.stdLvID == std]
    out(f"Dream Realm {date}: " + compare_recorded(best // max(seeds, 1), recorded))
    return 0


# ---- dura (OPT-33 step 7) ----
IDOL_SCHEDULE_TYPE = 17  # enumx ScheduleType_IdolTower; Schedule 968 is Type 17 (MEASURED: config row)
DURA_MODE = 73
DURA_EXTRA = 20   # strongest allowed heroes added when --extra is not given (an explicit 0 adds none)


def day_of(open_ts, when, offset=0):
    """Schedule day (1 on the open day): the midnights of the zone `offset` hours from UTC between `open_ts` and
    `when` (epoch seconds), plus 1. READ IN CODE (game_common1.lua:82078-82099): ScheduleOpenedDays =
    GetSchedulePassedDay + 1, whole days. Offset 0 is `phase_buff.days_between(open, when) + 1`."""
    z = offset * 3600
    return (when + z) // DAY - (open_ts + z) // DAY + 1


def tower_cap(floors, day):
    """Highest open floor count of a tower on `day`: the floors of `floors` {floor: (group, condition, param2)}
    whose UnlockCondition is `true` or whose UnlockDescParam[2] (the schedule day) is at most `day`."""
    return sum(1 for _, cond, p2 in floors.values() if cond == "true" or (p2 is not None and p2 <= day))


def next_unlock(floors, day):
    """Smallest schedule day above `day` that opens a floor of `floors`, or None."""
    later = [p2 for _, cond, p2 in floors.values() if cond != "true" and p2 is not None and p2 > day]
    return min(later) if later else None


def idol_schedule(ids, entries, when):
    """(schedule ID, openTs) of the login's `entries` {id: (openTs, closeTs)} that are IdolTower schedules (`ids`):
    one open at `when` (closeTs 0 is no end), else ValueError; the latest open time when several are."""
    have = {i: entries[i] for i in ids if i in entries}
    if not have:
        raise ValueError("the login has no IdolTower schedule (Schedule Type 17): give the account a login that has "
                         "one (--account-from)")
    live = {i: e for i, e in have.items() if e[0] <= when and (not e[1] or when < e[1])}
    if not live:
        raise ValueError(f"no IdolTower schedule of the login is open at {date_text(when)} UTC "
                         f"(schedules {sorted(have)}): pick another --date")
    i = max(live, key=lambda k: (live[k][0], k))
    return i, live[i][0]


def read_idol_config(lua):
    """({day: OpenTower} of IdolTowerPeriod, {tower: {floor: (BattleGroupID, str(UnlockCondition), UnlockDescParam[2]
    or None)}} of IdolTowerFloor, [IdolTowerSchedule IDs: Schedule rows of Type 17]) through the client's tables."""
    f = lua.eval("""function(stype)
      for _, n in ipairs{'IdolTowerPeriod', 'IdolTowerFloor', 'Schedule'} do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      local per, fl, ids = {}, {}, {}
      for d, r in pairs(ed.getDataTable('IdolTowerPeriod')) do per[#per + 1] = {d, r.OpenTower} end
      for t, rows in pairs(ed.getDataTable('IdolTowerFloor')) do
        for n, r in pairs(rows) do
          local p = r.UnlockDescParam
          fl[#fl + 1] = {t, n, r.BattleGroupID, tostring(r.UnlockCondition), p and p[2] or false}
        end
      end
      for id, r in pairs(ed.getDataTable('Schedule')) do
        if r.Type == stype then ids[#ids + 1] = id end
      end
      return per, fl, ids
    end""")
    per, fl, ids = f(IDOL_SCHEDULE_TYPE)
    period = {v[1]: v[2] for v in per.values()}
    floors = {}
    for v in fl.values():
        floors.setdefault(v[1], {})[v[2]] = (v[3], v[4], v[5] or None)
    return period, floors, sorted(ids.values())


def pick_range(done, cap, last, from_floor, to_floor, tower, floors):
    """(first, last, notes) floors to play: from `from_floor` (default `done` + 1) to `to_floor` (default `cap`).
    ValueError for both given with from above to, or a floor that is not in IdolTowerFloor (`floors`, the tower's
    rows). first > last is no floor to play."""
    if from_floor is not None and to_floor is not None and from_floor > to_floor:
        raise ValueError(f"--from-floor {from_floor} is above --to-floor {to_floor}")
    a = from_floor if from_floor is not None else done + 1
    b = to_floor if to_floor is not None else cap
    for name, v in (("--from-floor", from_floor), ("--to-floor", to_floor)):
        if v is not None and v not in floors:
            raise ValueError(f"{name} {v}: tower {tower} has no such floor (1..{last})")
    return a, b, (["beyond the cap"] if b > cap else [])


def best_team(stage):
    """(team, wins, damage) of the best entry of a saved stage's ranking and placed lists, by `search_key.row_key`:
    wins, then less time when the file holds it (OPT-65), then damage. A file without `ms`: wins, then damage."""
    t = max(stage["ranking"] + stage["placed"], key=search_key.row_key)
    return t["team"], t["wins"], t["damage"]


def dura(args, lineup_args, out=print):
    """The `dura` command after its arguments are parsed; returns the exit code."""
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    try:
        mine = user_pool(lineup_args)
    except ValueError as e:
        sys.exit(str(e))
    date, when, off = args.date_value, args.when, args.utc_offset
    pool, key = host.pool(), codec.request_key()
    state = [Path(s) for s in args.state] if args.state else default_state(args.captures)
    dirs = list(args.captures) + [str(s) for s in state]
    try:
        acc = settle(args, accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                                 account_from=args.account_from or "auto"))
    except (ValueError, accounts.registry.AccountError) as e:
        refuse(e)
    hired = accounts.leave_out_expired_hires(acc, when)
    report_hires(acc, hired, out, args.date is not None)
    try:
        refuse_hired(lineup_args, hired)
    except ValueError as e:
        sys.exit(str(e))
    lua = host.new_runtime()
    host.load(lua)
    period, floors, sched_ids = read_idol_config(lua)
    user = acc["user"]
    try:
        sid, open_ts = idol_schedule(sched_ids, {s.id: (s.openTs, s.closeTs) for s in user.schedules}, when)
    except ValueError as e:
        sys.exit(str(e))
    day = day_of(open_ts, when, off)
    if args.tower is not None:
        tower, tower_src = args.tower, "--tower"
    else:
        if day not in period:
            sys.exit(f"IdolTowerPeriod has no row for day {day} (schedule {sid} opened {date_text(open_ts)} UTC): "
                     "give --tower")
        tower, tower_src = period[day], f"IdolTowerPeriod day {day}"
    rows = floors.get(tower)
    if not rows:
        sys.exit(f"tower {tower} is not in IdolTowerFloor")
    cap = tower_cap(rows, day)
    # progress: the newer of the login and an idolTower openPanel reply
    done = next((b.maxFinishedFloor for b in user.idolTower.baseInfos if b.id == tower), 0)
    prog = f"login of {Path(acc['user_dir']).name}, {date_text(acc['user_ms'] // 1000)} UTC"
    reply = newest_reply(dirs, "idolTower", "openPanel", pool, key, uid=acc.get("uid"))
    if reply and reply[1] > acc["user_ms"]:
        done = next((b.maxFinishedFloor for b in reply[0].trialBaseInfos if b.id == tower), 0)
        prog = f"idolTower openPanel reply in {Path(reply[2]).name}, {date_text(reply[1] // 1000)} UTC"
    try:
        a, b, notes = pick_range(done, cap, max(rows), args.from_floor, args.to_floor, tower, rows)
    except ValueError as e:
        sys.exit(str(e))
    out(f"Dura's Trials {date}: schedule {sid} opened {date_text(open_ts)} UTC, day {day} (UTC{off:+d})")
    out(f"  tower {tower} ({tower_src}), cap {cap} floors")
    out(f"  finished floor {done} of tower {tower} ({prog})")
    if a > b:
        later = next_unlock(rows, day)
        out(f"0 floors open: tower {tower} is at its cap until day {later}" if later is not None
            else f"0 floors open: tower {tower} has no floor beyond {cap}")
        return 0
    out(f"  floors {a}-{b}" + (f" ({', '.join(notes)})" if notes else ""))
    units = read_units(lua)
    size = size_of(lineup_args)
    lims, floor_mode = {}, {}
    for fl in range(a, b + 1):
        try:
            lims[fl] = team_limits(lua, rows[fl][0])
        except ValueError as e:
            sys.exit(str(e))
        floor_mode[fl] = group_mode(lua, rows[fl][0])
    if mine is not None:   # a user pool is checked against every floor of the range before any search or listing
        for fl in range(a, b + 1):
            try:
                check_user_pool(mine, lims[fl], units, f"floor {fl}")
            except ValueError as e:
                sys.exit(str(e))
    pools, orders = {}, {}

    def pool_of(lim):   # the owned roster cut to the floor's limits first, then ranked (own_pool)
        k = limit_key(lim)
        if k not in pools:
            pools[k] = own_pool(dirs, acc, pool, key, DURA_EXTRA if args.extra is None else args.extra,
                                (DURA_MODE,),
                                keep=lambda h, lm=lim: allowed(h, lm, units))
        return pools[k]

    if args.show:
        if any(m == 75 for m in floor_mode.values()):
            out("UNVERIFIED: mode 75 has no reference battle")
        for k in dict.fromkeys(limit_key(lims[fl]) for fl in range(a, b + 1)):
            fls = [fl for fl in range(a, b + 1) if limit_key(lims[fl]) == k]
            out(f"  floors {floor_ranges(fls)} ({len(fls)}): {limits_text(lims[fls[0]])}; "
                f"{len(pool_of(lims[fls[0]]))} allowed owned heroes: {pool_of(lims[fls[0]])}")
        return 0
    folder = results_folder(args)
    by_group = read_record_forms([rows[fl][0] for fl in range(a, b + 1)], out) if args.records else {}

    def records_of(fl):   # with --records: the floor's `record_pools`, from every allowed owned hero in the order of pool_of
        k = limit_key(lims[fl])
        if k not in orders:
            orders[k] = own_pools(dirs, acc, pool, key, (None, DURA_EXTRA if args.extra is None else args.extra), (DURA_MODE,),
                                  keep=lambda h, lm=lims[fl]: allowed(h, lm, units))
        return record_pools(*orders[k], by_group.get(rows[fl][0], ()), size)

    def note(fl):
        if floor_mode[fl] == 75:
            out("UNVERIFIED: mode 75 has no reference battle")

    def heroes_of(fl):   # the floor's pool, or None after the message why the floor is skipped
        try:
            heroes, why = floor_team(lims[fl], units, records_of(fl).heroes if args.records else pool_of(lims[fl]), size, mine,
                                     f"floor {fl}")
        except ValueError as e:
            sys.exit(str(e))
        if heroes is None:
            out(f"  floor {fl}: {why} ({limits_text(lims[fl])})")
        return heroes

    def argv_of(fl, heroes, path):
        argv = [*args.captures, "--battle", f"{rows[fl][0]}:0", "--battle-kind", "dura", "--score", "win",
                "--pool", ",".join(map(str, heroes)), "--json", str(path)]
        for x in args.account_from or ():
            argv += ["--account-from", x]
        return argv + ["--uid", str(args.uid)]

    if args.carry:
        run = carry_run(args, acc, lineup_args, size, "dura", "Dura's Trials", False, out)
        run.group, run.heroes, run.argv, run.note = (lambda fl: rows[fl][0]), heroes_of, argv_of, note
        run.owned = lambda fl: [h.tid for h in user.heroes if allowed(h.tid, lims[fl], units)]
        if args.records:
            run.records, run.any_records = records_of, bool(by_group)
        return legend_carry(run, tower, a, b, lineup_args, out)
    results, unfit = [], []
    for fl in range(a, b + 1):
        group = rows[fl][0]
        note(fl)
        heroes = heroes_of(fl)
        if heroes is None:
            continue
        path = folder / f"dura-{date}-t{tower}-f{fl}.json"
        try:
            code = lineup.main(argv_of(fl, heroes, path) + list(lineup_args))
        except lineup.NoTeamFits as e:
            out(f"  floor {fl}: not played, {e}")
            unfit.append(fl)
            continue
        if code:
            return code
        if "--plan" in lineup_args:
            continue  # a plan only (nothing is written)
        doc = json.loads(path.read_text(encoding="utf-8"))
        results.append((fl, doc["inputs"]["seed_list"], best_team(doc["stages"][str(group)])))
    if "--plan" in lineup_args or not (results or unfit):
        return 0
    won = [r for r in results if r[2][1] == len(r[1])]
    first = next((r[0] for r in results if r[2][1] < len(r[1])), None)
    out(f"Dura's Trials {date}: tower {tower} floors {a}-{b}: {len(won)} of {len(results)} floors have a team that wins "
        f"every seed; first floor without one: {first if first is not None else 'none'}{unfit_text(unfit)}")
    for fl, seeds, (team, w, d) in results:
        out(f"  floor {fl}: {w} of {len(seeds)} wins, damage {d / max(len(seeds), 1) / 1e9:,.1f}B: {team}")
    return 0


# ---- legend-trial (OPT-35 step 8) ----
LEGEND_MODE = 20
LEGEND_EXTRA = 20   # as DURA_EXTRA; the stage records deploy 5 to 11 heroes
RACE_NAMES = {1: "Human", 2: "Elf", 3: "Orc", 4: "Undead", 5: "God", 6: "Devil", 7: "Cross", 8: "Other", 9: "Void"}
_PHASE_TERM = re.compile(r"ed\.ConditionX\.IsSeasonPhase\((\d+)\)")
_ACTIVE_DAYS = re.compile(r"ed\.ConditionX\.EpActiveDays\(\)>=(\d+)")


def season_days(open_ts, when):
    """`ed.ConditionX.EpActiveDays()` at `when` (epoch seconds): the client's `GetCurrentPassedDay(openTs)`, READ IN CODE
    (hu_game_common1.lua:75947 -> hu_game_base.lua:62241): the next UTC midnight after `when` minus the next one after
    the season's open time, in days, plus 1; 0 when the season opens later. The open day is day 1 and the count
    flips at 00:00 UTC. `GetNextTime` splits the time in UTC and adds the device zone back, so the zone cancels
    (MEASURED: the client's function in the hosted runtime equals this on 2160 of 2160 times in each of
    3 zones). None when `open_ts` is unknown (missing or 0)."""
    if not open_ts:
        return None
    a, b = (int(open_ts) // 86400 + 1) * 86400, (int(when) // 86400 + 1) * 86400
    return 0 if a > b else (b - a) // 86400 + 1


def unlocked(cond, phase, days=None):
    """Whether a TowerFloor `UnlockCondition` holds in season phase `phase` on season day `days` (`season_days`): `true`
    and terms joined by ` or `: `IsSeasonPhase(n)` and `EpActiveDays()>=N` (any N). `days` None (season open time
    unknown): an `EpActiveDays` term is closed, never guessed open. ValueError naming any other string."""
    text = str(cond).strip()
    if text == "true":
        return True
    ok = False
    for term in text.split(" or "):
        term = term.strip()
        m = _PHASE_TERM.fullmatch(term)
        d = _ACTIVE_DAYS.fullmatch(term)
        if m is None and d is None:
            raise ValueError(f"unknown TowerFloor UnlockCondition {cond!r}: not read here")
        if m is not None:
            ok = ok or int(m.group(1)) == phase
        else:
            ok = ok or (days is not None and days >= int(d.group(1)))
    return ok


def legend_cap(floors, phase, days=None):
    """Highest floor of the unbroken run of open floors from floor 1 in `floors` {floor: (group, rule, condition)}."""
    cap = 0
    for n in sorted(floors):
        if n != cap + 1 or not unlocked(floors[n][2], phase, days):
            break
        cap = n
    return cap


def count_conditions(towers, days):
    """(read, total, undecided, error) over every floor row of `towers` {type: {floor: (group, rule, condition)}}: a row
    is read when `unlocked` accepts its string; `error` is the first ValueError of one it does not (None when all are
    read); undecided = read floors with an `EpActiveDays` term while `days` is None."""
    read = total = undecided = 0
    error = None
    for rows in towers.values():
        for _, _, cond in rows.values():
            total += 1
            try:
                unlocked(cond, 0, days)
            except ValueError as e:
                error = error or e
                continue
            read += 1
            undecided += days is None and "EpActiveDays" in str(cond)
    return read, total, undecided, error


def read_season_open(lua, season):
    """`Season[season].OpenTs` as `ed.SeasonUtils.GetSeasonOpenTs` reads it (hu_game_common2.lua:47920, table `Season`);
    0 when the row or the column is missing."""
    return int(lua.eval("""function(s)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Season') end)
      local r = config.SeasonTable and config.SeasonTable[s]
      return r and r.OpenTs or 0
    end""")(season) or 0)


def legend_open(entries, tower=None):
    """[(type, finished floors)] of the panel reply's `entries` [(type, level, isOpen)]: the open ones, or only
    `tower` (its entry's level, 0 without one) when given."""
    if tower is not None:
        return [(tower, next((lv for t, lv, _ in entries if t == tower), 0))]
    return [(t, lv) for t, lv, o in entries if o]


def group_mode(lua, group):
    """`BattleGroup.Mode` of `group` (0 when the group is not in the config): 73 Dura attack, 75 Dura defend."""
    return int(lua.eval("function(g) return ed.lookupBattleConfig('BattleGroup', 'Mode', g) or 0 end")(group))


def limits_text(lim):
    """One line for `team_limits`' result: the races, jobs, allowed ids and count, or `no formation limit`."""
    parts = [f"{name} {sorted(lim[k])}" for name, k in (("races", "races"), ("jobs", "jobs"), ("allowed ids", "allow"))
             if lim[k]]
    if lim["count"]:
        parts.append(f"count {lim['count'][1].replace('_', ' ')} {lim['count'][0]}")
    return ", ".join(parts) or "no formation limit"


def user_pool(lineup_args):
    """The hero ids of a `--pool A,B,..` (or `--pool=A,B`) in the pass-through lineup options, or None. ValueError
    naming the item for one that is not a whole number."""
    for i, a in enumerate(lineup_args):
        raw = (lineup_args[i + 1] if a == "--pool" and i + 1 < len(lineup_args)
               else a[7:] if a.startswith("--pool=") else None)
        if raw is not None:
            try:
                return [int(x) for x in raw.split(",") if x.strip()]
            except ValueError:
                bad = next(x for x in raw.split(",") if x.strip() and not x.strip().lstrip("-").isdigit())
                raise ValueError(f"--pool: {bad.strip()!r} is not a hero id (a whole number)") from None
    return None


def report_hires(acc, hired, out, dated=True):
    """Print the left-out line and a line per hire that ends later on the run's date (`accounts.hired_ending_lines`)."""
    if accounts.hired_line(hired):
        out(accounts.hired_line(hired))
    for line in accounts.hired_ending_lines(acc, dated):
        out(line)


class _Probe(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def strip_option(args, dest):
    """`args` without the option whose argparse `dest` is `dest` (as `lineup_probe` resolves abbreviations and `=`),
    and without its value."""
    acts = lineup_probe()._option_string_actions
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        name = a.split("=", 1)[0]
        hits = [acts[o] for o in acts if o == name] or [acts[o] for o in acts if name.startswith("--") and o.startswith(name)]
        if len(hits) >= 1 and hits[0].dest == dest and len({id(x) for x in hits}) == 1:
            skip = "=" not in a
            continue
        out.append(a)
    return out


def lineup_probe():
    """A parser with every option string of `tools.lineup`'s parser (`_main`: `--stage`, `--battle`, `--battle-kind`,
    `--std-level`, `add_run_options`, `--json`, `--plan`, `what_if.add_options`), so a pass-through argument resolves
    abbreviations (`--poo`) and prefix clashes the way lineup's own `parse_args` does. Only the names matter here."""
    from tools import what_if
    ap = _Probe(add_help=True)
    for name in ("--stage", "--battle", "--battle-kind", "--std-level", "--json"):
        ap.add_argument(name)
    ap.add_argument("--plan", action="store_true")
    lineup.add_run_options(ap)
    what_if.add_options(ap)
    return ap


def refuse_hired(lineup_args, hired):
    """ValueError naming the first hero of a pass-through `--pool A,B,..` or `--team A,B,..` that is in `hired` (ids of
    expired hires): the run would play a hero the client locks. The arguments are read with `lineup_probe`, so a
    shortened option (`--poo`, `--te=`) counts as lineup counts it and ids are read with `int` as lineup does (`+901`,
    `9_01`). An argument lineup itself would reject (ambiguous or unknown) is left to lineup."""
    try:
        ns, _ = lineup_probe().parse_known_args(list(lineup_args))
    except (ValueError, SystemExit):
        return
    for opt, text in (("--pool", ns.pool), ("--team", ns.team)):
        for x in (text or "").split(","):
            try:
                h = int(x)
            except ValueError:
                continue
            if h in hired:
                raise ValueError(f"{opt} hero {h} is a hired hero whose hire has expired")


def check_user_pool(heroes, lim, units, where):
    """ValueError naming the first hero of the user's `--pool` that `lim` does not allow."""
    for h in heroes:
        if not allowed(h, lim, units):
            raise ValueError(f"--pool hero {h} is outside the limits of {where} ({limits_text(lim)})")


def floor_team(lim, units, pool, size, user=None, where="the floor"):
    """(heroes, None) to play with, or (None, reason) when the floor is skipped. `pool` is the owned roster already cut
    by `lim` (`own_pool` with `keep`); `user` is a `--pool` from the user (refused with ValueError when a hero is
    outside `lim`, else used as given); the reason names a pool shorter than `size` or a size the count limit refuses."""
    if not size_ok(size, lim):
        n, cmp = lim["count"]
        return None, f"team size {size} is outside the count limit ({cmp.replace('_', ' ')} {n})"
    if user is not None:
        check_user_pool(user, lim, units, where)
        pool = user
    if len(pool) < size:
        return None, f"not enough allowed heroes: {len(pool)} of {size}"
    return pool, None


def unfit_text(floors):
    """The end of a summary line for the `floors` that were not played because no team fits their field ("" for none)."""
    return f"; not played, no team fits: {len(floors)} (floor {floor_ranges(floors)})" if floors else ""


def floor_ranges(floors):
    """`[1, 3, 4, 5, 7]` as `1, 3-5, 7`."""
    runs, fl = [], sorted(floors)
    for f in fl:
        if runs and f == runs[-1][1] + 1:
            runs[-1][1] = f
        else:
            runs.append([f, f])
    return ", ".join(str(x) if x == y else f"{x}-{y}" for x, y in runs)


def limit_key(lim):
    return (tuple(sorted(lim["races"])), tuple(sorted(lim["jobs"])), tuple(sorted(lim["allow"])), lim["count"])


def race_pool(heroes, races, allowed):
    """`heroes` (IDs) whose race in `races` {id: race} is in `allowed`; all of them when `allowed` is empty."""
    return [h for h in heroes if not allowed or races.get(h) in allowed]


COMPARES = ("equal", "less", "less_equal", "greater", "greater_equal")  # ed.CompareTypeMap keys (READ IN CODE)
LIMIT_TYPES = ("LimitHeroRaces", "LimitHeroJobs", "AllowHeroIDs", "HeroCnt")  # enum.FormationPrLimit 2, 3, 11, 12 (MEASURED)


def team_limits(lua, group, field=1):
    """The formation limits of field `field` (1-based) of BattleGroup `group`, read the client's way: BattleGroup
    `FieldIDs[field]` -> BattleField `PrLimitArray` -> BattlePrLimit rows. Returns {"races": frozenset of `UnitRace`
    (type LimitHeroRaces, `RaceParam`), "jobs": frozenset of `UnitJob` (LimitHeroJobs, `JobParam`), "allow": frozenset
    of hero ids (AllowHeroIDs, `UnitParam`: allowed despite a race or job limit), "count": None or (n, compare)
    (HeroCnt, `UnitParam[1]` and `Compare`; `less_equal`, a maximum, when `Compare` is missing; a value outside `COMPARES` raises), "types": the type names read}. Two rows
    of one type are a union (the client's Proc_* functions add to one map; a later HeroCnt row replaces the earlier).
    READ IN CODE: hu_game_common2.lua 214290-214520 (`Proc_*`), 213600-213840 (`IsHeroCanUse`), `IsTagCanUse` (a race
    limit lets through only the listed races). A BattlePrLimit of any other type, a group not in the config and a field
    beyond the group's fields raise ValueError (the type is named by its enum name)."""
    status, rows = lua.eval("""function(g, field)
      local ids = ed.lookupBattleConfig('BattleGroup', 'FieldIDs', g)
      if not ids then return 'no group', nil end
      local fid = ids[field]
      if not fid then return 'no field', nil end
      local out = {}
      for _, pid in ipairs(ed.lookupBattleConfig('BattleField', 'PrLimitArray', fid) or {}) do
        local ft = ed.lookupBattleConfig('BattlePrLimit', 'FormationType', pid)
        local name = tostring(ft)
        for k, v in pairs(enum.FormationPrLimit) do
          if v == ft then name = (tostring(k):gsub('^FormationPrLimit_', '')) end
        end
        local function list(col)
          local t = {}
          for _, x in ipairs(ed.lookupBattleConfig('BattlePrLimit', col, pid) or {}) do t[#t + 1] = x end
          return t
        end
        out[#out + 1] = {name, list('RaceParam'), list('JobParam'), list('UnitParam'),
                         tostring(ed.lookupBattleConfig('BattlePrLimit', 'Compare', pid) or '')}
      end
      return 'ok', out
    end""")(group, field)
    if status == "no group":
        raise ValueError(f"BattleGroup {group} is not in the config")
    if status == "no field":
        raise ValueError(f"BattleGroup {group} has no field {field}")
    out = {"races": set(), "jobs": set(), "allow": set(), "count": None, "types": set()}
    for _, row in sorted(rows.items()):
        name, races, jobs, units, compare = row[1], row[2], row[3], row[4], row[5]
        if name not in LIMIT_TYPES:
            raise ValueError(f"BattleGroup {group}: BattlePrLimit FormationType {name!r}, not read here")
        out["types"].add(name)
        ints = lambda t: [int(x) for _, x in sorted(t.items())]  # noqa: E731
        if name == "LimitHeroRaces":
            out["races"].update(ints(races))
        elif name == "LimitHeroJobs":
            out["jobs"].update(ints(jobs))
        elif name == "AllowHeroIDs":
            out["allow"].update(ints(units))
        else:
            if compare and compare not in COMPARES:
                raise ValueError(f"BattleGroup {group}: BattlePrLimit Compare {compare!r} is not read here "
                                 f"(known: {', '.join(COMPARES)})")
            out["count"] = (ints(units)[0], compare or "less_equal")
    return {"races": frozenset(out["races"]), "jobs": frozenset(out["jobs"]), "allow": frozenset(out["allow"]),
            "count": out["count"], "types": tuple(sorted(out["types"]))}


def read_units(lua):
    """{unit id: (UnitRace, UnitJob)} of the `Unit` table (READ IN CODE: hu_game_module1.lua 58220 `GetTag`, 58300
    `GetJob`; MEASURED: the columns are `UnitRace` and `UnitJob`)."""
    f = lua.eval("""function()
      pcall(function() ed.ConfigMgr:LoadConfigFile('Unit') end)
      local t = {}
      for id, r in pairs(ed.getDataTable('Unit')) do t[#t + 1] = {id, r.UnitRace or 0, r.UnitJob or 0} end
      return t
    end""")
    return {int(r[1]): (int(r[2]), int(r[3])) for r in f().values()}


def allowed(hero, limits, units):
    """Whether `hero` (a unit id; `units` is `read_units`) may stand in a team under `limits` (`team_limits`), as the
    client's `IsHeroCanUse`: an id on the allow list passes; with an allow list and no race or job limit every other
    hero fails; otherwise the hero's race must be in a race limit and its job in a job limit."""
    if hero in limits["allow"]:
        return True
    if limits["allow"] and not (limits["races"] or limits["jobs"]):
        return False
    race, job = units.get(hero, (None, None))
    return not ((limits["races"] and race not in limits["races"]) or (limits["jobs"] and job not in limits["jobs"]))


def size_ok(n, limits):
    """Whether a team of `n` heroes meets the count limit (HeroCnt, as the client's `CheckFormationSpecialHeroCount` and
    `Compare`, READ IN CODE: a limit of 0 or less always passes; `less_equal` is `n <= limit`, `less` `n < limit`,
    `equal`, `greater`, `greater_equal` the same way round); none: always."""
    if limits["count"] is None or limits["count"][0] <= 0:
        return True
    k, cmp = limits["count"]
    return {"equal": n == k, "less": n < k, "less_equal": n <= k, "greater": n > k, "greater_equal": n >= k}[cmp]


def read_legend_config(lua):
    """(season, {type: {floor: (BattleGroupID, BattleAttrRuleID, str(UnlockCondition))}}, {group: [race, ...]},
    {unit ID: UnitRace}) of the newest season of TowerFloor, the race lists read per floor through `team_limits`
    (empty: no limit). Only FormationType `LimitHeroRaces` is accepted here; any other type raises ValueError naming
    it."""
    f = lua.eval("""function()
      for _, n in ipairs{'TowerFloor', 'Unit'} do pcall(function() ed.ConfigMgr:LoadConfigFile(n) end) end
      local all, season = ed.getDataTable('TowerFloor'), 0
      for s in pairs(all) do if s > season then season = s end end
      local fl, units = {}, {}
      for t, rows in pairs(all[season]) do
        for n, r in pairs(rows) do
          fl[#fl + 1] = {t, n, r.BattleGroupID, r.BattleAttrRuleID or 0, tostring(r.UnlockCondition)}
        end
      end
      for id, r in pairs(ed.getDataTable('Unit')) do units[#units + 1] = {id, r.UnitRace or 0} end
      return season, fl, units
    end""")
    season, fl, units = f()
    floors = {}
    for v in fl.values():
        floors.setdefault(int(v[1]), {})[int(v[2])] = (int(v[3]), int(v[4]), v[5])
    races = {}
    for g in sorted({v[0] for rows in floors.values() for v in rows.values()}):
        lim = team_limits(lua, g)
        bad = [t for t in lim["types"] if t != "LimitHeroRaces"]
        if bad:
            raise ValueError(f"BattleGroup {g}: BattlePrLimit FormationType {bad[0]!r}, not LimitHeroRaces: "
                             "not read here")
        races[g] = sorted(lim["races"])
    return int(season), floors, races, {int(u[1]): int(u[2]) for u in units.values()}


LIMIT_MODES = (14, 20, 73, 75)


def limit_battles(dirs, pool, key, modes=LIMIT_MODES):
    """(dir, stream, frame, path, BtData, BtOutput) of every recorded battle of `modes`, the player's own and the
    records of others (`btrecord` replies), once per distinct BtData and BtOutput."""
    seen = set()
    for d in dirs:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            try:
                found = list(replay_battles.battles_in(stream, pool, key))
            except Exception:  # not a gate stream (other hosts in the same capture)
                continue
            for i, path, data, out in found:
                dig = replay_battles.battle_digest(data, out)
                if data.mode in modes and dig not in seen:
                    seen.add(dig)
                    yield str(d), stream, i, path, data, out


def round_heroes(inp):
    """The hero ids of one round's `Input.self` team (`unitKey.player.hid` of its slot units, in slot order)."""
    return [u.unitKey.player.hid for u in inp.self.slotUnits if u.unitKey.WhichOneof("body") == "player"]


def limits_check(dirs):
    """Count every recorded battle of `LIMIT_MODES` whose every round's team is inside its group's limits (race, job and
    allow list, and the count); prints `recorded teams inside the group's limits: a of b` and the counts per mode and
    group. Returns {(mode, group): [inside, all]}."""
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    lua = host.new_runtime()
    host.load(lua)
    units = read_units(lua)
    cache, rows, why, kinds = {}, {}, Counter(), {}
    for _, _, _, path, data, out in limit_battles(dirs, pool, key):
        c = rows.setdefault((data.mode, data.groupID), [0, 0])
        c[1] += 1
        ok = bool(out.rounds)
        kind = set()
        for r, rd in enumerate(out.rounds):
            if (data.groupID, r + 1) not in cache:
                try:
                    cache[data.groupID, r + 1] = team_limits(lua, data.groupID, r + 1)
                except ValueError as e:
                    cache[data.groupID, r + 1] = str(e)
            lim = cache[data.groupID, r + 1]
            if isinstance(lim, str):
                why[lim] += 1
                ok = False
                kind.add("unreadable")
                continue
            kind.update(lim["types"])
            team = round_heroes(rd.Input)
            if not (size_ok(len(team), lim) and all(allowed(h, lim, units) for h in team)):
                why["a team outside the limits"] += 1
                ok = False
        c[0] += ok
        k = kinds.setdefault("+".join(sorted(kind)) or "no limit", [0, 0])
        k[0] += ok
        k[1] += 1
    for (m, g), (a, b) in sorted(rows.items()):
        print(f"  mode {m} group {g}: {a} of {b}")
    for name, (a, b) in sorted(kinds.items()):
        print(f"  limit {name}: {a} of {b}")
    for k, v in sorted(why.items()):
        print(f"  not inside: {v} x {k}")
    print(f"recorded teams inside the group's limits: {sum(c[0] for c in rows.values())} of "
          f"{sum(c[1] for c in rows.values())}")
    return rows


def size_of(lineup_args):
    """The team size in the pass-through lineup options (`--size N`, `--size=N`), default 5."""
    for i, a in enumerate(lineup_args):
        if a == "--size" and i + 1 < len(lineup_args):
            return int(lineup_args[i + 1])
        if a.startswith("--size="):
            return int(a[7:])
    return 5


# ---- --carry of dura and legend-trial, legend-trial --report (OPT-63, OPT-73) ----
# What --carry passes on to tools.lineup, besides --plan: how much is searched, never what is played or for whom. The same list
# as SIZE_OPTIONS of scripts/pc.py, which is not imported (it is a script that changes sys.path); a test holds them equal.
SIZE_OPTIONS = ("--workers", "--seeds", "--phase1-seeds", "--top", "--effort", "--fit", "--place-when", "--place",
                "--place-search", "--place-top", "--place-moves", "--pet-search", "--pet-top",
                "--search-order", "--search-budget", "--search-further")
# READ IN CODE (tools/lineup.py `_main`, tools/learn.py `stage_orders`)
ORDER_HELP = ("After --, --search-order, --search-budget and --search-further go to the search of a floor alone, not to the call that plays "
              "carried teams or record heroes. tools.lineup still refuses --search-order for a battle that is no stage, so such a search "
              "ends with exit 2. The order speed has no history for tower floors: it reads the searches of stages.")
LEGEND_FILE = re.compile(r"(dura|legend-trial)-(\d{4}-\d{2}-\d{2})-t(\d+)-f(\d+)\.json")


def not_size(lineup_args):
    """The first argument that is neither `--plan` nor one of SIZE_OPTIONS in full with its value, without what follows an
    `=`; None when all are. `-- --score damage`, for one, counts every battle as a win."""
    value = False   # whether the argument may be the value of the option before it
    for a in lineup_args:
        name, eq, _ = a.partition("=")
        if not (value and not a.startswith("-") or a == "--plan" or name in SIZE_OPTIONS):
            return name
        value = name in SIZE_OPTIONS and not eq
    return None


def floor_result(doc, owned=None):
    """(team, wins, seeds) of the best team of a saved floor, of the teams whose heroes are all in `owned` when given; no
    team and 0 wins when there is none. A document of another shape raises KeyError, TypeError, ValueError or
    AttributeError."""
    (stage,) = doc["stages"].values()
    seeds = len(doc["inputs"]["seed_list"])
    fit = {k: [r for r in stage[k] if owned is None or set(r["team"]) <= set(owned)] for k in ("ranking", "placed")}
    if not fit["ranking"] and not fit["placed"]:
        return [], 0, seeds
    team, wins, _ = best_team(fit)
    return team, wins, seeds


def wins_all(result, seeds):
    """Whether the team of `floor_result` won every seed, on at least `seeds` of them."""
    return result[1] >= result[2] >= max(seeds, 1)


def legend_files(folder, uid=None, owned=None, prefix="legend-trial"):
    """(saved floors, names of the files that cannot be read) of the `<prefix>-*` files of `folder` (`dura` or `legend-trial`). A saved floor is
    {file, date, tower, floor, group, doc, result (`floor_result` with `owned`: a team with a hero
    the account does not have today, or whose hire has expired, is nobody's winner)}. A what-if run, another account's file and one
    saved with another `--score` than win (every battle counts as a win there) are left out."""
    files, bad = [], []
    for p in sorted(Path(folder).glob(f"{prefix}-*.json")):
        m = LEGEND_FILE.fullmatch(p.name)
        if m is None:
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            result, (group,) = floor_result(doc, owned), doc["stages"]
            inputs, account = doc["inputs"], doc["inputs"].get("account") or {}
            if inputs.get("what_if") or inputs.get("score", "win") != "win" or (uid is not None and account.get("uid", uid) != uid):
                continue
            files.append({"file": p.name, "date": m[2], "tower": int(m[3]), "floor": int(m[4]), "group": int(group),
                          "doc": doc, "result": result})
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            bad.append(p.name)
    return files, bad


def floor_state(entry, today, seeds):
    """What a floor's saved file (`legend_files`) says about a run of `seeds` seeds for `today`, (login_ms, account state,
    pack): `none` (no file), `other` (of another login, state, pack or engine; no stamp is the stock engine, and one of LuaJIT must be confirmed), `won`, `few` (a team wins every seed, but of fewer
    seeds) or `lost`. The login is compared as well because the state leaves the heroes out (`lineup.account_state`)."""
    if entry is None:
        return "none"
    inputs = entry["doc"]["inputs"]
    account = inputs.get("account") or {}
    if (account.get("login_ms"), account.get("state"), inputs.get("pack_hash")) != tuple(today) \
            or not luajit.may_reuse(inputs):
        return "other"
    if wins_all(entry["result"], seeds):
        return "won"
    return "few" if wins_all(entry["result"], 1) else "lost"


def carry_source(files, tower, floor, owned, size=5, lost=()):
    """The saved floors (`legend_files`) whose best teams are tried on `floor`, at most two: a file of the floor itself, then
    the nearest lower floor of the tower. The newest file of a floor first; its best team is taken also when it lost there.
    A team counts when it has `size` heroes that are all in `owned` (without expired hires, inside the floor's race limit)
    and is not in `lost` (the teams, as tuples, that already lost on `floor` today); one that does not is passed over. The
    order of the heroes decides their squares, so two teams are the same only in the same order."""
    mine = sorted((e for e in files if e["tower"] == tower and e["floor"] <= floor),
                  key=lambda e: (e["floor"], e["date"]), reverse=True)
    fit = [e for e in mine if len(e["result"][0]) == size and set(e["result"][0]) <= set(owned)
           and tuple(e["result"][0]) not in lost]
    own = next((e for e in fit if e["floor"] == floor), None)
    low = next((e for e in fit if e["floor"] < floor), None)
    if own and low and own["result"][0] == low["result"][0]:
        low = None
    return [e for e in (own, low) if e]


def searched_pool(doc):
    """The hero ids of the `--pool` a saved run searched (empty when the file names none)."""
    return {int(x) for x in str(doc["inputs"].get("pool") or "").split(",") if x.strip().isdigit()}


def host_errors(doc):
    """The battles of a saved floor's first phase that the host could not finish (0 for a file that does not say)."""
    (stage,) = doc["stages"].values()
    return int((stage.get("phase1") or {}).get("host_errors") or 0)


def report_lines(towers, files, login_ms, seeds):
    """The lines of `--report`. `towers`: [(tower, label, first, last, {floor: battle group})], first > last when nothing is
    open. A file counts for a floor only with the floor's battle group of today (a new season reuses the numbers), and as won
    only with at least `seeds` seeds."""
    lines, total, done = [], 0, 0
    for tower, label, a, b, groups in towers:
        if a > b:
            lines.append(f"  tower {tower} ({label}): 0 floors open")
            continue
        tries = {fl: [e for e in files if (e["tower"], e["floor"], e["group"]) == (tower, fl, groups[fl]) and e["result"][0]]
                 for fl in range(a, b + 1)}
        won = {fl: [e for e in es if wins_all(e["result"], seeds)] for fl, es in tries.items()}
        n = sum(1 for es in won.values() if es)
        new = sum(1 for es in won.values()
                  if any((e["doc"]["inputs"].get("account") or {}).get("login_ms") == login_ms for e in es))
        total, done = total + b - a + 1, done + n
        first = next((fl for fl, es in won.items() if not es), None)
        text = "none"
        if first is not None:
            text = f"floor {first}, no saved try"
            if tries[first]:
                e = max(tries[first], key=lambda e: (e["result"][1] / max(e["result"][2], 1), e["date"]))
                text = f"floor {first}, closest try {e['result'][1]} of {e['result'][2]} ({e['file']})"
        lines.append(f"  tower {tower} ({label}): floors {a}-{b}: {n} of {b - a + 1} with a saved team that wins every seed, "
                     f"{new} of them of the newest login; first without one: {text}")
    return lines + [f"open floors with a saved team that wins every seed: {done} of {total} ({seeds} seeds or more)"]


def read_record_forms(groups, out):
    """{battle group: [the one-team `records.formations` rows]} of the stored records of `groups`; exits, before any battle, when
    this machine's formations cannot be used."""
    from gamelab.paths import InsideRepoError
    from tools import lineup_seeds, record_file
    try:
        forms = lineup_seeds.load_formations(groups)
        out(f"  {record_file.line(forms)}")
    except (InsideRepoError, RuntimeError) as e:
        sys.exit(f"modes: {e}")
    by_group = {}
    for f in forms:
        if f[3] == 1:
            by_group.setdefault(f[2], []).append(f)
    return by_group


def record_pools(order, default, forms, size):
    """What `--records` plays on a floor: heroes (the pool of its full search: `default` and the owned heroes of the records
    `forms`), cut (those record heroes alone), teams (of the cut), formations, forms (their digest), added (the heroes the records
    added to `default`) and of (the allowed owned heroes, all in `order`, whose beginning `default` is)."""
    from tools import floor_records, lineup_seeds
    cut, counts = floor_records.pool_cut(order, forms, size)
    heroes = floor_records.search_pool(order, default, forms)
    return argparse.Namespace(heroes=heroes, cut=cut, teams=counts["teams"], formations=len(forms), used=counts["heroes"],
                              forms=lineup_seeds.forms_digest(forms) if forms else None, added=len(heroes) - len(default),
                              of=len(order))


def carry_run(args, acc, lineup_args, size, prefix, label, stop_at_blocker, out):
    """What `legend_carry` needs for every tower of a run, without the functions of a floor; exits when there is no template."""
    files, unread = legend_files(results_folder(args), acc.get("uid"), {h.tid for h in acc["user"].heroes}, prefix)
    for name in unread:
        out(f"  unreadable, treated as absent: {name}")
    try:   # the state tools.lineup will write into the files of this run
        opts = lineup_probe().parse_known_args(list(lineup_args))[0]
        data, _ = lineup.play_account(acc, opts.account)
    except lineup.NoTemplate as e:
        refuse(e)
    except ValueError as e:
        sys.exit(f"modes: {e}")
    return argparse.Namespace(files=files, today=(acc["user_ms"], lineup.account_state(data), lineup.pack_hash()),
                              seeds=opts.seeds, battles=max(opts.phase1_seeds, opts.seeds), size=size, planned=False,
                              phase1_seeds=opts.phase1_seeds, top=opts.top, records=None, any_records=False,
                              searches=args.searches or 0, folder=results_folder(args), date=args.date_value, prefix=prefix,
                              label=label, stop_at_blocker=stop_at_blocker, note=lambda fl: None)


def legend_carry(run, tower, a, b, lineup_args, out=print):
    """Floors `a` to `b` of one tower with `--carry`: a floor saved today is skipped, then at most two saved
    teams are played alone (`carry_source`), then, with `--records`, the teams of the floor's owned record heroes
    (`record_pools`), then, while `run.searches` lasts, the full search. The last two are left out when a search of a pool that
    holds this one, of the same team size and seeds, already failed today without a host error. One with host errors is made again
    on every run, and uses up a search each time. A floor left open ends the tower with `run.stop_at_blocker` (Legend Trial);
    else the next floor is tried (Dura's Trials, whose sweep passes floors without a battle). Returns the exit code of
    `tools.lineup` when it is not 0, else 0. `run`: prefix and label of the mode, stop_at_blocker, files,
    today (`floor_state`), seeds, battles (of one carried team), searches, folder, date, size, planned, and the functions
    group(floor), heroes(floor) (the search's pool, or None after its message), owned(floor), argv(floor, heroes, path),
    note(floor), which prints what is to be said first about a floor, and records(floor) (`record_pools`; None without
    `--records`). A file placed here says how in `inputs.ladder`: step (`carry`, `records` or `search`), pool (the size of
    the full search's pool), of (the allowed owned heroes) and what the records gave."""
    counts, left, stop = Counter(), [], None   # left: the floors without a winner, stop: the one that ended the tower
    alone = lineup_args   # what a carried team and the record heroes are played with: --fit would choose --place
    for dest in ("fit", "place", "search_order", "search_budget", "search_further"):
        alone = strip_option(alone, dest)
    alone = [*alone, "--place", "0"]

    def keep(path, fl):
        doc = json.loads(path.read_text(encoding="utf-8"))
        return {"file": f"{run.prefix}-{run.date}-t{tower}-f{fl}.json", "date": str(run.date), "tower": tower, "floor": fl,
                "group": run.group(fl), "doc": doc, "result": floor_result(doc)}

    def place(entry, path, step, pool, rec, **more):   # the marker is written beside the file and moved, so no half file is seen
        entry["doc"]["inputs"]["ladder"] = {"step": step, "pool": len(pool), "of": rec.of if rec else len(run.owned(entry["floor"])),
                                            **more}
        beside = path.with_name(path.name + ".ladder")
        try:
            beside.write_text(json.dumps(entry["doc"], indent=1), encoding="utf-8", newline="\n")
            os.replace(beside, path)
        finally:
            beside.unlink(missing_ok=True)

    def tried(fl, k, rec, errors):   # never "impossible": heroes that were not tried may win
        if rec:
            out(f"  floor {fl}: no winner with {k} of {rec.of} owned heroes tried"
                + (f"; {errors} battles ended with a host error, so not every team has a result" if errors else ""))

    plans = []   # --plan with --records: (battles of the cut, floor, pool of the search)
    def play_cut(fl, path, heroes, rec):
        """(the entry of the played cut or None, the exit code) of the record heroes' step; a winner is placed."""
        if not rec.formations:
            out(f"  floor {fl}: no stored record, the default pool of {len(heroes)}")
            return None, 0
        what = f"  floor {fl}: {rec.formations} stored records, {len(rec.cut)} of their {rec.used} heroes owned and allowed"
        if len(rec.cut) < run.size:
            out(f"{what}: too few for a team")
            return None, 0
        if len(rec.cut) == len(heroes):
            out(f"{what}: the whole pool of the search, not played twice")
            return None, 0
        out(f"{what}: {rec.teams} teams")
        tmp = path.with_name(path.name + ".records")
        try:
            code = lineup.main(run.argv(fl, rec.cut, tmp) + alone)
            if code:
                return None, code
            new = keep(tmp, fl)
            if wins_all(new["result"], run.seeds):
                place(new, path, "records", heroes, rec, heroes=len(rec.cut), formations=rec.formations, forms=rec.forms)
        except lineup.NoTeamFits as e:
            out(f"  floor {fl}: the record heroes are not played, {e}")
            return None, 0
        finally:
            tmp.unlink(missing_ok=True)
        out(f"  floor {fl}: the best team of the record heroes wins {new['result'][1]} of {new['result'][2]}")
        return new, 0

    n = b - a + 1
    out(f"  carry: at most 2 teams a floor, {2 * run.battles} battles a floor, {2 * run.battles * n} for {n} floors; "
        f"full searches left: {run.searches}")
    for fl in range(a, b + 1):
        if stop is not None:
            break
        run.note(fl)
        path = run.folder / f"{run.prefix}-{run.date}-t{tower}-f{fl}.json"
        old = next((e for e in run.files if e["file"] == path.name and e["group"] == run.group(fl)), None)
        today = floor_state(old, run.today, run.seeds)
        if today == "won":
            out(f"  floor {fl}: saved, {old['result'][1]} of {old['result'][2]} wins: {old['result'][0]}")
            counts["saved"] += 1
            continue
        heroes = run.heroes(fl)
        if heroes is None:   # too few heroes: open, but in no mode the end of the tower
            left.append(fl)
            continue
        lost = {tuple(r["team"]) for (st,) in [old["doc"]["stages"].values()] for r in st["ranking"]} if today == "lost" else ()
        rec = run.records(fl) if run.records else None
        # a battle with a host error gave no result, so that search did not try the whole pool and is made again
        known = (today == "lost" and not host_errors(old["doc"]) and old["result"][2] == run.seeds and old["doc"]["inputs"].get("size") == run.size
                 and set(heroes) <= searched_pool(old["doc"]))
        if "--plan" in lineup_args and not known:   # the size of one search; nothing is played
            if rec:
                n_cut = rec.teams if len(rec.cut) < len(heroes) else 0
                plans.append((n_cut * run.phase1_seeds + min(run.top, n_cut) * max(0, run.seeds - run.phase1_seeds), fl, heroes))
                continue
            run.planned = True
            return lineup.main(run.argv(fl, heroes, path) + list(lineup_args))
        new = None
        sources = [] if "--plan" in lineup_args else carry_source(run.files, tower, fl, run.owned(fl), run.size, lost)
        for src in sources:
            out(f"  floor {fl}: carrying the team of {src['file']}: {src['result'][0]}")
            tmp = path.with_name(path.name + ".carry")   # no .json: neither the site nor a fetch takes it for a result
            try:
                code = lineup.main(run.argv(fl, src["result"][0], tmp) + alone)
                if code:
                    return code
                new = keep(tmp, fl)
                if wins_all(new["result"], run.seeds):
                    place(new, path, "carry", heroes, rec)
            except lineup.NoTeamFits as e:
                out(f"  floor {fl}: the carried team is not played, {e}")
                continue
            except lineup.CrystalSquare as e:   # OPT-76: a loss, not the end of the run
                out(f"  floor {fl}: the carried team counts as lost, {e}")
                continue
            finally:
                tmp.unlink(missing_ok=True)
            out(f"  floor {fl}: the carried team wins {new['result'][1]} of {new['result'][2]}")
            if wins_all(new["result"], run.seeds):
                break
        if new is None or not wins_all(new["result"], run.seeds):
            if known:
                out(f"blocker: floor {fl}, closest try {old['result'][1]} of {old['result'][2]} (searched before: {old['file']})")
                tried(fl, len(searched_pool(old["doc"])), rec, 0)
                left.append(fl)
                stop = fl if run.stop_at_blocker else None
                continue
            if rec and run.any_records:
                new, code = play_cut(fl, path, heroes, rec)
                if code:
                    return code
        if new is not None and wins_all(new["result"], run.seeds):
            how = new["doc"]["inputs"]["ladder"]["step"]
        else:
            if run.searches < 1:
                out(f"floor {fl} needs a search")
                left.append(fl)
                stop = fl if run.stop_at_blocker else None
                continue
            how = "search"
            try:
                code = lineup.main(run.argv(fl, heroes, path) + list(lineup_args))
            except lineup.NoTeamFits as e:   # no battle, so no search is used up
                out(f"blocker: floor {fl}, {e}")
                left.append(fl)
                stop = fl if run.stop_at_blocker else None
                continue
            run.searches -= 1
            if code:
                return code
            new = keep(path, fl)
            place(new, path, "search", heroes, rec, record_heroes=rec.added if rec else 0)
        run.files = [e for e in run.files if e["file"] != new["file"]] + [new]
        if not wins_all(new["result"], run.seeds):
            out(f"blocker: floor {fl}, closest try {new['result'][1]} of {new['result'][2]}")
            tried(fl, len(heroes), rec, host_errors(new["doc"]))
            left.append(fl)
            stop = fl if run.stop_at_blocker else None
            continue
        counts[how] += 1
    if plans:
        battles, fl, heroes = max(plans, key=lambda p: p[0])   # the first of the largest
        out(f"  record heroes: at most {battles} battles a floor (floor {fl}); one full search of floor {fl}:")
        run.planned = True
        return lineup.main(run.argv(fl, heroes, run.folder / f"{run.prefix}-{run.date}-t{tower}-f{fl}.json") + list(lineup_args))
    end = (f"stopped at floor: {stop if stop is not None else 'none'}" if run.stop_at_blocker else
           f"floors left open: {floor_ranges(left) if left else 'none'}")
    out(f"{run.label} {run.date}: tower {tower} floors {a}-{b}: {sum(counts.values())} of {n} floors have a team that "
        f"wins every seed ({counts['saved']} saved before, {counts['carry']} carried, "
        + (f"{counts['records']} record heroes, " if run.records else "") + f"{counts['search']} searched); {end}")
    return 0


def legend_trial(args, lineup_args, out=print):
    """The `legend-trial` command after its arguments are parsed; returns the exit code."""
    from gamelab.sim import host
    from tools import phase_buff
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    date = args.date_value
    pool, key = host.pool(), codec.request_key()
    state = [Path(s) for s in args.state] if args.state else default_state(args.captures)
    dirs = list(args.captures) + [str(s) for s in state]
    try:
        acc = settle(args, accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                                 account_from=args.account_from or "auto"))
    except (ValueError, accounts.registry.AccountError) as e:
        refuse(e)
    lua = host.new_runtime()
    host.load(lua)
    try:
        season, towers, races, unit_race = read_legend_config(lua)
    except ValueError as e:
        sys.exit(str(e))
    ph = phase_buff.phase_at(phase_buff.load_config(lua, season)["phases"], args.when)
    if ph is None:
        sys.exit(f"no phase of season {season} is open at {date_text(args.when)} UTC: pick another --date")
    phase = ph["phase"]
    days = season_days(read_season_open(lua, season), args.when)
    n_read, n_rows, n_undecided, bad = count_conditions(towers, days)
    if bad is not None:
        sys.exit(f"{bad} (read {n_read} of {n_rows} conditions)")
    out(f"unlock conditions: read {n_read} of {n_rows}; season {season} day "
        f"{days if days is not None else 'unknown (no open time)'}"
        + (f"; {n_undecided} floors with an EpActiveDays term undecided, treated as closed" if n_undecided else ""))
    hired = accounts.leave_out_expired_hires(acc, args.when, cfg=lua)
    report_hires(acc, hired, out, args.date is not None)
    try:
        refuse_hired(lineup_args, hired)
    except ValueError as e:
        sys.exit(str(e))
    reply = newest_reply(dirs, "tower", "openPanel", pool, key, uid=acc.get("uid"))
    entries, src = [], "no tower openPanel reply"
    if reply:
        entries = [(e.tower.typ, e.tower.level, e.isOpen) for e in reply[0].towerEntries]
        src = f"tower openPanel reply in {Path(reply[2]).name}, {date_text(reply[1] // 1000)} UTC"
    out(f"Legend Trial {date}: season {season} phase {phase}; progress from {src}")
    opened = legend_open(entries, args.tower)
    if args.report and args.tower is None:   # every tower of the season, open today or not
        opened = sorted((t, lv) for t, lv, _ in entries if t in towers)
    if not opened:
        out("0 floors open: no open tower in the reply (give --tower)")
        return 0
    pools, orders, by_group = {}, {}, {}
    size = size_of(lineup_args)
    run, report = None, []
    if args.report:
        files, unread = legend_files(results_folder(args), acc.get("uid"), {h.tid for h in acc["user"].heroes})
        for name in unread:
            out(f"  unreadable, treated as absent: {name}")
    if args.carry and not args.show:
        run = carry_run(args, acc, lineup_args, size, "legend-trial", "Legend Trial", True, out)
        if args.records:   # read once, for every floor the loop below may play
            groups = set()
            for rows, done in ((towers[t], done) for t, done in opened if t in towers):
                try:
                    last = legend_cap(rows, phase, days) if args.to_floor is None else args.to_floor
                except ValueError as e:
                    sys.exit(str(e))
                groups |= {r[0] for fl, r in rows.items() if (done + 1 if args.from_floor is None else args.from_floor) <= fl <= last}
            by_group = read_record_forms(sorted(groups), out)
    for tower, done in opened:
        rows = towers.get(tower)
        if not rows:
            sys.exit(f"tower {tower} is not in TowerFloor season {season}")
        try:
            cap = legend_cap(rows, phase, days)
        except ValueError as e:
            sys.exit(str(e))
        a = args.from_floor if args.from_floor is not None else done + 1
        b = args.to_floor if args.to_floor is not None else cap
        for name, v in (("--from-floor", args.from_floor), ("--to-floor", args.to_floor)):
            if v is not None and v not in rows:
                sys.exit(f"{name} {v}: tower {tower} has no such floor (1..{max(rows)})")
        allowed = races.get(rows[min(max(a, 1), max(rows))][0], [])
        label = "/".join(RACE_NAMES.get(r, str(r)) for r in allowed) or "no race limit"
        if args.report:
            report.append((tower, label, a, b, {fl: row[0] for fl, row in rows.items()}))
            continue
        out(f"  tower {tower} ({label}): finished floor {done}, cap {cap}")
        if a > b:
            out(f"0 floors open: tower {tower} has no floor from {a} to {cap}")
            continue
        out(f"  floors {a}-{b}" + (" (beyond the cap)" if b > cap else ""))
        if args.show:
            continue
        folder = results_folder(args)
        results, unfit = [], []

        def records_of(fl, rows=rows):   # with --records: `record_pools`, from every owned hero of the floor's races in one order
            races_ = tuple(races.get(rows[fl][0], []))
            if races_ not in orders:
                orders[races_] = own_pools(dirs, acc, pool, key, (None, LEGEND_EXTRA if args.extra is None else args.extra),
                                           (LEGEND_MODE,), keep=lambda h, al=races_: bool(race_pool([h], unit_race, al)))
            return record_pools(*orders[races_], by_group.get(rows[fl][0], ()), size)

        def heroes_of(fl, rows=rows):   # the floor's pool, or None after the message that it is too small
            allowed = tuple(races.get(rows[fl][0], []))
            if args.records:
                heroes = records_of(fl).heroes
            elif allowed not in pools:   # the owned roster cut to the floor's races first, then ranked (own_pool)
                pools[allowed] = own_pool(dirs, acc, pool, key, LEGEND_EXTRA if args.extra is None else args.extra,
                                          (LEGEND_MODE,),
                                          keep=lambda h, al=allowed: bool(race_pool([h], unit_race, al)))
            if not args.records:
                heroes = pools[allowed]
            if len(heroes) < size:
                out(f"  floor {fl}: not enough heroes of "
                    f"{'/'.join(RACE_NAMES.get(r, str(r)) for r in allowed) or 'any race'}: {len(heroes)}")
                return None
            return heroes

        def argv_of(fl, heroes, path, rows=rows):
            group, rule, _ = rows[fl]
            argv = [*args.captures, "--battle", f"{group}:{rule}", "--battle-kind", "legend-trial", "--score", "win",
                    "--pool", ",".join(map(str, heroes)), "--json", str(path)]
            for x in args.account_from or ():
                argv += ["--account-from", x]
            return argv + ["--uid", str(args.uid)]

        if run is not None:
            run.group, run.heroes, run.argv = (lambda fl, rows=rows: rows[fl][0]), heroes_of, argv_of
            run.owned = lambda fl, rows=rows: race_pool([h.tid for h in acc["user"].heroes], unit_race,
                                                        races.get(rows[fl][0], []))
            if args.records:
                run.records, run.any_records = records_of, bool(by_group)
            code = legend_carry(run, tower, a, b, lineup_args, out)
            if code or run.planned:
                return code
            continue
        for fl in range(a, b + 1):
            group = rows[fl][0]
            heroes = heroes_of(fl)
            if heroes is None:
                continue
            path = folder / f"legend-trial-{date}-t{tower}-f{fl}.json"
            argv = argv_of(fl, heroes, path)
            try:
                code = lineup.main(argv + list(lineup_args))
            except lineup.NoTeamFits as e:
                out(f"  floor {fl}: not played, {e}")
                unfit.append(fl)
                continue
            if code:
                return code
            if "--plan" in lineup_args:
                continue
            doc = json.loads(path.read_text(encoding="utf-8"))
            results.append((fl, doc["inputs"]["seed_list"], best_team(doc["stages"][str(group)])))
        if "--plan" in lineup_args or not (results or unfit):
            continue
        won = [r for r in results if r[2][1] == len(r[1])]
        first = next((r[0] for r in results if r[2][1] < len(r[1])), None)
        out(f"Legend Trial {date}: tower {tower} ({label}) floors {a}-{b}: {len(won)} of {len(results)} floors have a "
            f"team that wins every seed; first floor without one: {first if first is not None else 'none'}"
            f"{unfit_text(unfit)}")
        for fl, seeds, (team, w, d) in results:
            out(f"  floor {fl}: {w} of {len(seeds)} wins, damage {d / max(len(seeds), 1) / 1e9:,.1f}B: {team}")
    if args.report:
        for line in report_lines(report, files, acc["user_ms"], lineup_probe().get_default("seeds")):
            out(line)
    return 0


# ---- union-campaign (OPT-47 step 6) ----
UNION_MODE = 96
UNION_WAVES = 3   # MagicTalentTowerModel's `WaveCount` (READ IN CODE: hu_game_common3.lua 338580)


def pick_stage(stage_id, wave_id, waves, last):
    """(current stage, waves finished in it, all cleared) from the progress the server reports (`stageID`, `waveID`:
    the last stage and wave passed), as the client's `_normalizePassedProgress` then `_resolveProgress` (READ IN CODE:
    hu_game_common3.lua 339151-339379; the live caller `RequestChallenge` 342356-342447 fights `BattleGroupId[stage]`):
    a negative counts as 0, a stage past the last is the last with every wave, a wave past `waves` is `waves`, a stage
    with wave 0 is the stage before it with every wave. No stage reported (0): stage 1, nothing finished. A stage with
    fewer than `waves` passed is played again from its start (the battle is the whole stage: the group has all
    waves); only the last stage with every wave passed is all cleared. `last` 0 (no stage count in the config):
    (0, 0, False)."""
    if last <= 0:
        return 0, 0, False
    s, w = max(0, stage_id), max(0, wave_id)
    if s > last:
        s, w = last, waves
    else:
        w = min(w, waves)
        if s == 0:
            w = 0
        elif w == 0:
            s, w = s - 1, (waves if s > 1 else 0)
    if s == 0:
        return 1, 0, False
    if w < waves:
        return s, w, False
    if s < last:
        return s + 1, 0, False
    return last, waves, True


def read_union_config(lua):
    """(stage count, std level, [BattleGroupId of stage 1..count]) from the game's config, read as the client's
    MagicTalentTowerModel does (`ed.lookupDataTable("MagicTalentTower", "Level" | "StdLv", 1)` and
    `("MagicTalentTowerBattle", "BattleGroupId", stage)`; READ IN CODE: hu_game_common3.lua 338700-338790, 339765).
    ValueError when the stage count or a group is missing."""
    from gamelab.sim import host
    f = lua.eval("""function()
      for _, n in ipairs{'MagicTalentTower', 'MagicTalentTowerBattle'} do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      local count = ed.lookupDataTable('MagicTalentTower', 'Level', 1)
      local std = ed.lookupDataTable('MagicTalentTower', 'StdLv', 1)
      local groups = {}
      for i = 1, count or 0 do groups[i] = ed.lookupDataTable('MagicTalentTowerBattle', 'BattleGroupId', i) or false end
      return count, std, groups
    end""")
    count, std, groups = f()
    count, groups = int(count or 0), host.to_py(groups)
    if count < 1 or not std:
        raise ValueError("the game's MagicTalentTower config has no stage count or std level")
    groups = [groups[i] for i in range(1, count + 1)] if isinstance(groups, dict) else list(groups)
    if len(groups) != count or not all(groups):
        raise ValueError("the game's MagicTalentTowerBattle config misses a stage's BattleGroupId")
    return count, int(std), [int(g) for g in groups]


def union_events(dirs, pool, key, uid):
    """(events, battles) of the account's streams (the sorted `*_dn.bin` of each folder of `account_dirs`) in read order `n`. Events `(svrMs, n, (stageID,
    waveID) or None, kind)`: every login reply of that uid (a Dn_User with heroes; `None` when it has no
    `magicTalentTower` field), every `magicTalentTower` `openPanel` reply and every `autoBattle` reply (the client
    applies the stage and wave of both: `InitLoginData` and `HandleMagicTalentTowerStartBattle`). Battles `(svrMs, n,
    BtData, BtOutput)`: the own mode-96 battles of that uid."""
    from tools.replay_battles import find_battles
    events, battles, n = [], [], 0
    for dn in (s for d in account_dirs(dirs, pool, key, uid) for s in sorted(Path(d).glob("*_dn.bin"))):
        for m in lineup._messages(dn, pool, key, "cs.Dn"):
            n += 1
            if m.DESCRIPTOR.full_name != "cs.Dn":
                continue
            for u in lineup._find(m, "cs_common.Dn_User"):
                if len(u.heroes) and u.uid == uid:
                    t = u.magicTalentTower
                    events.append((m.svrMs, n, (t.stageID, t.waveID) if u.HasField("magicTalentTower") else None,
                                   "login"))
            if m.WhichOneof("reply") == "magicTalentTower":
                body = m.magicTalentTower.WhichOneof("body")
                if body in ("openPanel", "autoBattle"):
                    r = getattr(m.magicTalentTower, body)
                    events.append((m.svrMs, n, (r.stageID, r.waveID), body + " reply"))
            for path, data, out in find_battles(m):
                if ("btrecord" not in path and data.mode == UNION_MODE and len(data.self.players)
                        and data.self.players[0].uid == uid):
                    battles.append((m.svrMs, n, data, out))
    return events, battles


def union_progress(events, before=None):
    """((stageID, waveID), source text) of the newest of `events` (`union_events`) strictly before `before` (a
    `(ms, n)`; default: all). Newest is by `(svrMs, read order)`: at equal server time the reply handled later wins
    (the client takes whichever it handled last), so a panel after a login beats it. A login with no
    `magicTalentTower` field, and no state at all, give (0, 0): the client's own start (stage 1, nothing finished)."""
    rows = [e for e in events if before is None or e[:2] < before]
    if not rows:
        return (0, 0), "no login or panel"
    ms, n, progress, kind = max(rows, key=lambda e: e[:2])
    if progress is None:
        return (0, 0), "login with no magicTalentTower field"
    return progress, kind


def union_back_test(dirs, pool, key, uid, groups, std, lua, out=print):
    """Print each own battle's progress before it, the stage it picks, the waves it reached and the recorded group; then
    the count line. Group compared over every own battle with a state (login or panel) before it; std level over
    every own battle. Returns (groups equal, battles with a state, std equal, battles)."""
    events, battles = union_events(dirs, pool, key, uid)
    last = len(groups)
    g_ok = g_n = s_ok = 0
    for ms, n, data, o in sorted(battles, key=lambda b: b[:2]):
        (sid, wid), src = union_progress(events, (ms, n))
        stage, done, all_cleared = pick_stage(sid, wid, UNION_WAVES, last)
        reached = o.ext.magicTalentTower.waveID if o.ext.WhichOneof("body") == "magicTalentTower" else None
        has_state = src != "no login or panel"
        group = None if all_cleared else groups[stage - 1]
        g_n += has_state
        g_ok += has_state and group == data.groupID
        s_ok += data.stdLvID == std
        out(f"  battle at {date_text(ms // 1000)} UTC: progress before it {sid}/{wid} ({src}); "
            f"stage {stage} wave {done} finished{', all cleared' if all_cleared else ''}; "
            f"recorded stage {groups.index(data.groupID) + 1 if data.groupID in groups else None}, "
            f"result {int(o.result)}, wave reached {reached}; group {'equal' if group == data.groupID else 'differs'}")
    out(f"stage chosen from the state before each own battle equals the recorded group: {g_ok} of {g_n}; "
        f"std level equals the recorded one: {s_ok} of {len(battles)}")
    return g_ok, g_n, s_ok, len(battles)


def union_campaign(args, lineup_args, out=print):
    """The `union-campaign` command after its arguments are parsed; returns the exit code. Plays the stage the client
    would open next (`pick_stage`), as one team of 5 with no limit: the group and std level come from the config,
    the rule is the mode's default (`default_rule`), the score is the win. shortcut: no assist hero is fielded (the
    recorded BtData has none either: no `buffs`, `ext` or `mercenaries`)."""
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    try:
        mine = user_pool(lineup_args)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
    pool, key = host.pool(), codec.request_key()
    state = [Path(s) for s in args.state] if args.state else default_state(args.captures)
    dirs = list(args.captures) + [str(s) for s in state]
    try:
        acc = settle(args, accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                                 account_from=args.account_from or "auto"))
    except (ValueError, accounts.registry.AccountError) as e:
        refuse(e)
    # no --date here: the hires are judged at the time of the run
    hired = accounts.leave_out_expired_hires(acc, int(time.time()))
    report_hires(acc, hired, out, False)
    try:
        refuse_hired(lineup_args, hired)
    except ValueError as e:
        sys.exit(str(e))
    lua = host.new_runtime()
    host.load(lua)
    try:
        last, std, groups = read_union_config(lua)
    except ValueError as e:
        sys.exit(str(e))
    if args.std_level is not None:
        std = args.std_level
    if args.back_test:
        union_back_test(dirs, pool, key, acc["uid"], groups, std, lua, out)
        return 0
    u = acc["user"]
    # the chosen login first (n 0: any reply of the same server time was handled after it), then every reply of the account
    events = [(acc["user_ms"], 0, (u.magicTalentTower.stageID, u.magicTalentTower.waveID)
               if u.HasField("magicTalentTower") else None, "login")]
    events += union_events(dirs, pool, key, acc["uid"])[0]
    (sid, wid), src = union_progress(events)
    if args.stage is not None:
        if not 1 <= args.stage <= last:
            sys.exit(f"--stage {args.stage}: the campaign has stages 1..{last}")
        stage, done, all_cleared, how = args.stage, 0, False, "--stage"
    else:
        stage, done, all_cleared = pick_stage(sid, wid, UNION_WAVES, last)
        how = f"progress {sid}/{wid} from the {src}"
    if all_cleared:
        out(f"Union Campaign: all cleared ({last} stages, {how}): nothing to play")
        return 0
    group = groups[stage - 1]
    rule = default_rule(lua, group, UNION_MODE)
    out(f"Union Campaign: stage {stage} of {last}, group {group} ({how}; {done} waves finished in it)")
    out(f"  std level {std}, attribute rule {rule} (the mode's default); one team of 5, no limit")
    if args.show:
        return 0
    path = results_folder(args) / f"union-campaign-{stage}.json"
    argv = [*args.captures, "--battle", f"{group}:{rule}", "--battle-kind", "union-campaign", "--score", "win",
            "--std-level", str(std), "--json", str(path)]
    for a in args.account_from or ():
        argv += ["--account-from", a]
    argv += ["--uid", str(args.uid)]
    if hired and mine is None:
        more, lineup_args = union_pool_args(acc, hired, lineup_args)
        argv += more
    return lineup.main(argv + list(lineup_args))


def union_pool_args(acc, hired, lineup_args):
    """(extra lineup arguments, lineup arguments to pass) for a run that left out expired hires (`hired`, ids) and has no
    user `--pool`. Lineup builds its default pool from the login: the stage records' heroes, then the `--extra`
    strongest. When a left-out hire was in that pool, give lineup the same pool without it as `--pool` and drop
    `--extra` (lineup refuses both together); when none was, give nothing and lineup's own default is right."""
    extra = lineup_probe().parse_known_args(list(lineup_args))[0].extra
    cut = {h.tid: h.gs for h in acc["user"].heroes}
    full = cut | {h.tid: h.gs for h in acc.get("hired_removed", ())}
    if not set(lineup.hero_pool(acc["deployed"], full, extra)) & set(hired):
        return [], list(lineup_args)
    heroes = lineup.hero_pool(acc["deployed"], cut, extra)
    return ["--pool", ",".join(map(str, heroes))], strip_option(lineup_args, "extra")


def round_state(acc):
    """(template BtData, its `self` as a plain table, roster {tid: bytes}, owned artifacts {tid: level}) of `rounds`."""
    from gamelab.sim import host
    data0, _ = lineup.play_account(acc, "newest")
    return (data0, host.lua_shape(acc["up"].fields[0].self),
            {h.tid: h.SerializeToString() for h in acc["user"].heroes}, {f.tid: f.level for f in acc["user"].fairies})


def play_rounds(state, cfg, out, d):
    """(verdict, [round numbers that differ], rounds equal) of one own battle: each round of `out` is played alone
    through `lineup._play` as `rebuild` plays one (the account's template and roster, the round's recorded team and
    squares, the artifact at its owned level) with the template's `field` set to the round's field, and its damage is
    compared with the recorded round's. verdict: "ok", "no roster hero", "no artifact level" or "no sub unit"; a round
    the host fails counts as differing."""
    from gamelab.paths import work_dir
    from gamelab.sim import host
    data0, tpl_self, roster, owned = state
    rule, group = d.attrRuleID, d.groupID
    if not rule:
        rule = default_rule(cfg, group, d.mode)
    plans = []
    for k in range(len(out.rounds)):
        heroes, hero_sq, sub_sq, pet_sq, art = recorded_team(out, k)
        if any(h not in roster for h in heroes):
            return "no roster hero", [], 0
        if art and art not in owned:
            return "no artifact level", [], 0
        tmpl = lineup.template_team(tpl_self, lineup.use_camp_pet(cfg, rule))
        lineup.add_config_subs(tmpl, cfg, heroes)
        slots = [hero_sq[h] for h in heroes]
        for h, x in lineup.sub_units(tmpl, heroes):
            key = (h, x["unitKey"]["subordinate"]["tid"])
            if key not in sub_sq:
                return "no sub unit", [], 0
            slots.append(sub_sq[key])
        if k > 0:
            tmpl["field"] = k + 1
        # no `fairies` entry (art None): the template's artifact, as `rebuild`; only a recorded fairyID 0 is "no artifact"
        plans.append((tmpl, heroes, slots, pet_sq, None if art is None else ((art, owned[art]) if art else (0, 0))))
    profile = lineup.battle_profile(data0, d.mode, d.stdLvID)
    differ = []
    for k, (tmpl, heroes, slots, pet_sq, artifact) in enumerate(plans):
        try:
            lineup._init(str(work_dir()), profile.SerializeToString(), tmpl, roster, host.default_ults(cfg, group)[0])
            pets = lineup._team_pets(heroes, rule) if tmpl["pet_start"] else ()
            if pets:
                slots += [s for s in pet_sq[:len(pets)] if s is not None]
                if len(slots) != len(lineup.team_units(tmpl, heroes)) + len(pets):
                    slots = slots[:len(lineup.team_units(tmpl, heroes))]
            *_, res, dmg = lineup._play((d.stdLvID, group, rule, tuple(heroes), d.seed, artifact, tuple(slots)))
        except Exception:
            res = dmg = None
        if res is None or dmg != out.rounds[k].damage:
            differ.append(k + 1)
    return "ok", differ, len(plans) - len(differ)


def rounds(dirs, fail=sys.exit):
    """`rounds <captures>` (OPT-47 step 9b): for every own battle of mode 94 (Dream Hunt) in `dirs`, play each recorded
    round alone through `lineup._play` with the round's field (`play_rounds`) and count the rounds whose damage equals
    the recorded round's. The account is read per battle from all of `dirs` by the battle's own uid
    (`accounts.read_account(..., uid=..., account_from="none")`, once per uid): give the folders of the day the
    battles were played. Verdicts when a battle is not played: "no login" (the uid has none in `dirs`), "no template"
    (a login but no stage template), "no roster hero", "no artifact level", "no sub unit". Returns (equal, rounds,
    battles played, battles, {verdict: count})."""
    from gamelab.sim import host
    lineup.need_hotupdate_pack("rounds", fail)  # mode 94 reproduces only on the hot-update pack; before any runtime
    if not host.available():
        fail(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    cfg = host.new_runtime()
    host.load(cfg)
    accs, equal, total, whole, n_all, skipped = {}, 0, 0, 0, 0, Counter()
    for d in dirs:
        for folder, stream, i, path, data, out in own_battles([d], pool, key, (94,)):
            n_all += 1
            uid = data.self.players[0].uid
            if uid not in accs:
                try:
                    acc = accounts.read_account(list(dirs), pool, key, uid=uid, account_from="none")
                    with quiet():
                        accs[uid] = round_state(acc) if acc["data"] is not None else "no template"
                except accounts.registry.AccountError:
                    accs[uid] = "no login"
                except ValueError:
                    accs[uid] = "no template"
            state = accs[uid]
            name = f"  {Path(folder).name} #{i} mode 94 group {data.groupID}:"
            if isinstance(state, str):
                skipped[state] += 1
                print(f"{name} {state}")
                continue
            with quiet():
                verdict, differ, ok = play_rounds(state, cfg, out, data)
            if verdict != "ok":
                skipped[verdict] += 1
                print(f"{name} {verdict}")
                continue
            equal += ok
            total += len(out.rounds)
            whole += 1
            print(f"{name} rounds equal {ok} of {len(out.rounds)}"
                  + (f" (differ: {', '.join(map(str, differ))})" if differ else ""))
    print(f"mode 94 (Dream Hunt): rounds equal to the recorded round's damage: {equal} of {total}, "
          f"in {whole} of {n_all} battles" + (f"; not rebuilt: {dict(skipped)}" if skipped else ""))
    return equal, total, whole, n_all, dict(skipped)


# ---- dream-hunt (OPT-47 D step 12): the week's battle ----
HUNT_SCHEDULE_TYPE = 71  # enumx ScheduleType of the BossRace schedules (MEASURED: Schedule rows named for Dream Hunt)
HUNT_MODE = 94           # BattleMode of Dream Hunt (as `rounds`)
WEEK = 7 * DAY


def read_hunt_config(lua):
    """({schedule id: (ParamID, ActiveDays, DebriefDays)} of the `Schedule` rows of Type 71, {span: {week: (BattleGroupID,
    StdLvID, SystemBuffID)}} of `BossRaceSchedule`), through the client's tables (as `read_idol_config`)."""
    f = lua.eval("""function(stype)
      for _, n in ipairs{'BossRaceSchedule', 'Schedule'} do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      local rows, weeks = {}, {}
      for id, r in pairs(ed.getDataTable('Schedule')) do
        if r.Type == stype then rows[#rows + 1] = {id, r.ParamID or 0, r.ActiveDays or 0, r.DebriefDays or 0} end
      end
      for s, ws in pairs(ed.getDataTable('BossRaceSchedule')) do
        for w, r in pairs(ws) do
          weeks[#weeks + 1] = {s, w, r.BattleGroupID or 0, r.StdLvID or 0, r.SystemBuffID or 0}
        end
      end
      return rows, weeks
    end""")
    rows, weeks = f(HUNT_SCHEDULE_TYPE)
    out = {}
    for v in weeks.values():
        out.setdefault(int(v[1]), {})[int(v[2])] = (int(v[3]), int(v[4]), int(v[5]))
    return {int(v[1]): (int(v[2]), int(v[3]), int(v[4])) for v in rows.values()}, out


def hunt_schedule(rows, entries, when):
    """(schedule id, entry) of the login's `entries` {id: (openTs, closeTs, modifiedActiveTs, modifiedDebriefTs[, spanID])}
    that has a config row in `rows` and is open at `when` (closeTs 0 is no end, as `idol_schedule`). ValueError: no such
    entry, none open, or more than one open (the client takes the first in table order, which is not defined: READ IN
    CODE hu_game_common3.lua 39380-39469, so the tool does not pick). An entry with no row is ignored."""
    have = {i: entries[i] for i in rows if i in entries}
    if not have:
        raise ValueError("the login has no Dream Hunt schedule (Schedule Type 71): give the account a login that has "
                         "one (--account-from)")
    live = {i: e for i, e in have.items() if e[0] <= when and (not e[1] or when < e[1])}
    if not live:
        raise ValueError(f"no Dream Hunt schedule of the login is open at {date_text(when)} UTC "
                         f"(schedules {sorted(have)}): pick another --date")
    if len(live) > 1:
        raise ValueError(f"more than one Dream Hunt schedule is open at {date_text(when)} UTC ({sorted(live)}): the "
                         "client takes the first in table order, which is not defined; give a login with one")
    (i, e), = live.items()
    return i, e


def hunt_week(open_ts, close_ts, mod_active, mod_debrief, active_days, debrief_days, n_weeks, when, span=None):
    """The week number of `when` (epoch seconds). READ IN CODE: hu_game_module8.lua 121019-121172, hu_game_common3.lua
    38306-38360 and 40037-40050. Start is `mod_active` when nonzero, else the open time plus `active_days` days when
    above 0, else the open time. Debrief is `mod_debrief` when nonzero, else the open time plus `debrief_days` days when
    above 0, else the close time (0: none). Before start: ValueError. At or after debrief: `n_weeks`, the span's last
    week. Otherwise `(when - start) // one week + 1`, a ValueError when above `n_weeks` (`span` names it)."""
    start = mod_active or (open_ts + active_days * DAY if active_days > 0 else open_ts)
    debrief = mod_debrief or (open_ts + debrief_days * DAY if debrief_days > 0 else close_ts)
    if when < start:
        raise ValueError(f"Dream Hunt has not started at {date_text(when)} UTC: it starts {date_text(start)} UTC")
    if debrief and when >= debrief:
        return n_weeks
    week = (when - start) // WEEK + 1
    if week > n_weeks:
        raise ValueError(f"Dream Hunt span {span} has {n_weeks} weeks, and {date_text(when)} UTC is in week {week} "
                         "(not in the debrief)")
    return week


def hunt_battle(cfg_rows, weeks, entries, when):
    """(schedule id, span, week, group, std level) of the week open at `when`: `hunt_schedule`, the span from the
    row's ParamID, `hunt_week`, then `weeks[span][week]`. ValueError: an entry `spanID` that is nonzero and differs
    from the row's ParamID, a span or week with no row, or a nonzero SystemBuffID (named: `BtData.ext.bossRace` is not
    built here and no recorded battle has one)."""
    sid, e = hunt_schedule(cfg_rows, entries, when)
    span, active_days, debrief_days = cfg_rows[sid]
    if len(e) > 4 and e[4] and e[4] != span:
        raise ValueError(f"schedule {sid}: the entry's spanID {e[4]} differs from the row's ParamID {span}")
    if span not in weeks:
        raise ValueError(f"BossRaceSchedule has no span {span} (schedule {sid})")
    week = hunt_week(e[0], e[1], e[2], e[3], active_days, debrief_days, max(weeks[span]), when, span)
    if week not in weeks[span]:
        raise ValueError(f"BossRaceSchedule span {span} has no week {week}")
    group, std, buff = weeks[span][week]
    if buff:
        raise ValueError(f"span {span} week {week} has SystemBuffID {buff}: the tool does not build it")
    return sid, span, week, group, std


def hunt_entries(user):
    """`hunt_schedule`'s entries of a login's `schedules`."""
    return {s.id: (s.openTs, s.closeTs, s.modifiedActiveTs, s.modifiedDebriefTs, s.spanID) for s in user.schedules}


HUNT_POINT_SCALE = 10000  # a round's `point` is the damage share of the boss on this scale (MEASURED: full share 10000)


def hunt_fields(cfg, group):
    """{field (1-based): {"free": its player squares without the NPCs' (sorted), "npc": the NPC unit ids, "npc_squares":
    their squares, "limits": `team_limits`}} for every field of BattleGroup `group` (OPT-47 D step 13a). The squares are
    `lineup.group_cells`, the NPCs `lineup.field_npcs`."""
    n = int(cfg.eval("function(g) local f = ed.lookupBattleConfig('BattleGroup', 'FieldIDs', g) return f and #f or 0 end")(group))
    if n < 1:
        raise ValueError(f"BattleGroup {group} has no fields")
    out = {}
    for k in range(1, n + 1):
        npcs = lineup.field_npcs(cfg, group, k)
        taken = {sq for _, _, sq in npcs}
        out[k] = {"free": tuple(sorted(q for q in lineup.group_cells(cfg, group, k) if q not in taken)),
                  "npc": tuple(uid for _, uid, _ in npcs), "npc_squares": tuple(sorted(taken)),
                  "limits": team_limits(cfg, group, k)}
    return out


def hunt_templates(cfg, tpl_self, rule, group, heroes):
    """{field: team template} for every field of `group` (OPT-47 D step 13a): `lineup.template_team` of the account's
    template, `lineup.add_config_subs` for all of `heroes`, the units moved off the field's NPC squares
    (`lineup.clear_npc_squares`), and `field` set when above 1."""
    out = {}
    for k, f in hunt_fields(cfg, group).items():
        tm = lineup.template_team(tpl_self, lineup.use_camp_pet(cfg, rule))
        lineup.add_config_subs(tm, cfg, list(heroes))
        lineup.clear_npc_squares(tm, f["npc_squares"])
        if k > 1:
            tm["field"] = k
        out[k] = tm
    return out


def hunt_entry(point, killed, ms):
    """The entry `(kills, cost ms, points, reach)` of one played round; the one formula of `HuntScorer.score` and
    `hunt_validate`."""
    return (int(bool(killed)), int(ms), int(point),
            ms if killed else ms * (1 + max(0.0, 1 - point / HUNT_POINT_SCALE)))


class HuntScorer(score_pool.PooledScorer):
    """Plays one field of the week's group at a time on one engine start (OPT-47 D step 13a). `lineup._init` runs once;
    each battle sets `lineup._W["team"]` to the field's template (MEASURED: 66 of 66 plays equal with
    one start and the template switched). The score is the engine's own `ext.bossRace.entries[0]`, read through a
    `tools.frontier._Tap` on the host. A team is `(heroes, squares, artifact id)` (squares for the heroes, then their
    subordinates in `lineup.sub_units` order; artifact 0 for none); `state` is `round_state`'s tuple. A rule with
    `UseCampPet` raises ValueError before any battle (the pet cache is keyed without the field). `MODE` is the
    BattleMode its engine start profiles (`DreamScorer` overrides it)."""
    MODE = HUNT_MODE
    PARTS = ("work", "profile", "ults", "templates", "roster", "owned", "group", "std", "rule", "seeds")

    def __init__(self, state, cfg, group, std, rule, heroes, seeds):
        from gamelab.paths import work_dir
        from gamelab.sim import host
        if lineup.use_camp_pet(cfg, rule):
            raise ValueError(f"attribute rule {rule} plays a camp pet: the pet cache is keyed without the field")
        data0, tpl_self, self.roster, self.owned = state
        self.group, self.std, self.rule, self.seeds = group, std, rule, tuple(seeds)
        self.templates = hunt_templates(cfg, tpl_self, rule, group, heroes)
        self.battles = self.failures = 0
        self.work, self.ults = str(work_dir()), host.default_ults(cfg, group)[0]
        self.profile = lineup.battle_profile(data0, self.MODE, std).SerializeToString()
        self._start_engine()

    def _start_engine(self):
        from tools.frontier import _Tap
        with quiet():
            lineup._init(self.work, self.profile, self.templates[1], self.roster, self.ults)
        lineup._W["host"] = self.tap = _Tap(lineup._W["host"])

    def play(self, field, team, seed):
        """(point, killed, cost ms) of `team` on `field` with `seed`, or None when the host fails or the output has no
        `ext.bossRace` entry. A ValueError of `lineup._play` (stacked squares, an NPC square) propagates."""
        if team[2] and team[2] not in self.owned:
            raise ValueError(f"artifact {team[2]} is not owned")
        self.battles += 1
        got = self._outcome(field, team, seed)
        self.failures += got is None
        return got

    def _battle(self, field, team, seed):
        heroes, squares, art = team
        lineup._W["team"] = self.templates[field]
        if not isinstance(lineup._W["host"], type(self.tap)):
            lineup._W["host"] = self.tap = type(self.tap)(lineup._W["host"])  # a rebuilt `_W` keeps the tap
        task = (self.std, self.group, self.rule, tuple(heroes), seed, (art, self.owned[art]) if art else (0, 0),
                tuple(squares))
        self.tap.last = None
        with quiet():
            got = lineup._play(task)
        last = self.tap.last if got[3] is not None else None
        entries = (((last or {}).get("ext") or {}).get("bossRace") or {}).get("entries") if isinstance(last, dict) else None
        if not entries:
            return None
        e = entries[0]
        return e.get("point", 0), bool(e.get("isKilled")), e.get("costMs", 0)

    def score(self, field, team):
        """One entry `(kills, cost ms, points, reach)` per seed, in `self.seeds` order (kills 0 or 1, cost and points
        integers), or None when any seed failed: a missing seed would misalign the attempts. `reach` (a heuristic of
        this tool, ASSUMED): per battle the time when killed, else the time plus the missing damage share of that
        time; lower is better."""
        entries = []
        for seed in self.seeds:
            r = self.play(field, team, seed)
            if r is None:
                return None
            point, killed, ms = r
            entries.append(hunt_entry(point, killed, ms))
        return tuple(entries)


def hunt_swap_hired(out, hired, roster, gs, fields, units):
    """({field: {hero: replacement}}, [(field, note)]): the heroes of the recorded BtOutput `out` that are in `hired` (ids of
    expired hires, left out of `roster`) each replaced by the strongest (`gs`, then id) roster hero that no team of the
    battle holds, that is not the field's NPC and that the field's limits allow, as `hunt_share_spec` fills a team. Pure.
    ValueError, naming the hero and the field, when none is left.
    shortcut: field by field, strongest first; it can run out of heroes in a late field although another assignment
    over all fields exists (no matching is searched)."""
    n = len(out.rounds)
    held = {h for k in range(n) for h in recorded_team(out, k)[0] if h not in hired}
    swaps, notes = {}, []
    for k in range(n):
        f = k + 1
        for h in recorded_team(out, k)[0]:
            if h not in hired:
                continue
            cand = sorted((c for c in roster if c not in held and c not in fields[f]["npc"]
                           and allowed(c, fields[f]["limits"], units)), key=lambda c: (-gs.get(c, 0), c))
            if not cand:
                raise ValueError(f"expired hire: hero {h} (field {f}) is a hired hero whose hire has expired and no "
                                 "roster hero is left to take its place")
            held.add(cand[0])
            swaps.setdefault(f, {})[h] = cand[0]
            notes.append((f, f"hero {h} is a hired hero whose hire has expired: replaced by hero {cand[0]}"))
    return swaps, notes


class DreamScorer(HuntScorer):
    """The Dream Realm scorer (OPT-53 step 1): `HuntScorer`'s one engine start per boss, scored by the damage of
    `lineup._play` (the field is the boss's one field; a Dream Realm battle has `rounds` of 1)."""
    MODE = 14

    def play(self, field, team, seed):
        """The damage of `team` on `field` with `seed`, or None when the host fails (`lineup._play` gives no result).
        A ValueError of `lineup._play` (stacked squares, an NPC square) propagates."""
        return super().play(field, team, seed)

    def _battle(self, field, team, seed):
        heroes, squares, art = team
        lineup._W["team"] = self.templates[field]
        task = (self.std, self.group, self.rule, tuple(heroes), seed, (art, self.owned[art]) if art else (0, 0),
                tuple(squares))
        with quiet():
            got = lineup._play(task)
        return None if got[3] is None else got[4]

    def score(self, field, team):
        """One damage per seed, in `self.seeds` order, or None when any seed failed."""
        damages = []
        for seed in self.seeds:
            d = self.play(field, team, seed)
            if d is None:
                return None
            damages.append(d)
        return tuple(damages)


def dream_play_battle(state, cfg, data, out, fields, share=None):
    """(verdict, damage equal, host failed) of one own mode-14 battle: its recorded team (`hunt_start` of the one
    round) played with the battle's own seed, group, std level and rule through a `DreamScorer`, the damage compared
    with `out.damage`. verdict "ok" or the leading words of a refusal (`hunt_start`, the camp pet rule). A team that
    needed a repair (`hunt_start` notes) counts as differing. With a `share` list, the verdict of `hunt_share_roundtrip`
    (the recorded team written as a shared entry and mapped back) is appended to it for every battle that was rebuilt."""
    group = data.groupID
    rule = data.attrRuleID or default_rule(cfg, group, DreamScorer.MODE)
    if group not in fields:
        fields[group] = hunt_fields(cfg, group)
    heroes = list(dict.fromkeys(recorded_team(out, 0)[0])) if len(out.rounds) else []
    try:
        scorer = DreamScorer(state, cfg, group, data.stdLvID, rule, heroes, [data.seed])
        teams, notes = hunt_start(out, scorer.templates, fields[group], scorer.roster, scorer.owned)
    except ValueError as e:
        return str(e).split(":")[0], False, False
    if share is not None:
        share.append(hunt_share_roundtrip(out, teams, scorer.templates, fields[group], scorer.roster, scorer.owned))
    got = scorer.play(1, teams[1], data.seed)
    return "ok", got is not None and got == out.damage and not notes, got is None


def dream_back_test(dirs, pool, key, cfg, out=print):
    """Play each own mode-14 battle with a login and a template (`round_state` of its uid's login, read from all
    `dirs`) through a `DreamScorer` and compare its damage with the recorded one (OPT-53 step 1). One line per
    battle, then `scorer: damage equal to the recorded battle: N of M`. Returns (equal, played, host failures,
    {reason: count} of battles not rebuilt)."""
    states, fields, share = {}, {}, []
    equal = played = failed = 0
    not_rebuilt = Counter()
    for d, _, i, _, data, bt in own_battles(list(dirs), pool, key, (14,)):
        name = f"  {Path(d).name} #{i} group {data.groupID}:"
        uid = data.self.players[0].uid if len(data.self.players) else None
        if uid not in states:
            try:
                with quiet():
                    acc = accounts.read_account(list(dirs), pool, key, uid=uid, account_from="none")
                    states[uid] = round_state(acc) if acc["data"] is not None else "no template"
            except accounts.registry.AccountError:   # first: it is a ValueError too
                states[uid] = "no login"
            except ValueError:
                states[uid] = "no template"
        if isinstance(states[uid], str):
            not_rebuilt[states[uid]] += 1
            out(f"{name} scorer: {states[uid]}")
            continue
        verdict, same, fail = dream_play_battle(states[uid], cfg, data, bt, fields, share)
        if verdict != "ok":
            not_rebuilt[verdict] += 1
            out(f"{name} scorer: {verdict}")
            continue
        played += 1
        failed += fail
        equal += same
        out(f"{name} scorer: " + ("host failed" if fail else f"damage {'equal' if same else 'differs'}"))
    out(f"scorer: damage equal to the recorded battle: {equal} of {played}"
        + (f"; host failures: {failed}" if failed else "")
        + (f"; not rebuilt: {dict(not_rebuilt)}" if not_rebuilt else ""))
    out(f"share mapping: starts equal to the recorded start: {sum(share)} of {len(share)}")
    return equal, played, failed, dict(not_rebuilt)


def dream_newest_battle(dirs, pool, key, uid):
    """(svrMs, BtData, BtOutput, reply message) of the account's newest own mode-14 battle over `dirs` (by `svrMs`, a
    later read winning a tie), or None. Own: the battle's first player is `uid`; outside `btrecord`. The mode-14 twin of
    `hunt_newest_battle`."""
    best = None
    for d in dirs:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            try:
                msgs = list(lineup._messages(stream, pool, key, "cs.Dn"))
            except Exception:  # not a gate stream (as `own_battles`)
                continue
            for m in msgs:
                if m.DESCRIPTOR.full_name != "cs.Dn":
                    continue
                for path, data, bt in replay_battles.find_battles(m):
                    if ("btrecord" in path or data.mode != DreamScorer.MODE or not len(data.self.players)
                            or (uid is not None and data.self.players[0].uid != uid)):
                        continue
                    if best is None or m.svrMs >= best[0]:
                        best = (m.svrMs, data, bt, m)
    return best


def dream_sum(scores):
    """The climbing key and rank of `dream_climb`: the damage summed over the fields and seeds of `scores` (one tuple of
    per-seed damages per field)."""
    return sum(sum(s) for s in scores)


def dream_value(score):
    """What `--order model` learns in Dream Realm: the log of the mean damage (at least 1, so no damage has no log 0)."""
    return math.log(max(sum(score) / len(score), 1))


def dream_validate(scorer, start, best, seeds):
    """The `validation` block of a climb: `start` and `best` (one team each) played on the held-out `seeds`. A seed where
    either side fails is dropped and listed. `start`/`best` hold the summed and mean damage of the kept seeds; `verdict`
    is better, equal or worse by the sum, `same teams` when the two are equal, `not played` when no seed was kept."""
    kept, failed, a, b, battles = [], [], [], [], 0
    for sd in seeds:
        battles += 1
        x = scorer.play(1, start, sd)
        if best != start:
            battles += 1
            y = scorer.play(1, best, sd)
        else:
            y = x
        if x is None or y is None:
            failed.append(sd)
            continue
        kept.append(sd)
        a.append(x)
        b.append(y)
    doc = {"seeds": list(seeds), "failed_seeds": failed, "battles": battles, "start": None, "best": None,
           "verdict": "not played"}
    if not kept:
        return doc
    doc["start"] = {"total": sum(a), "mean": sum(a) / len(a)}
    doc["best"] = {"total": sum(b), "mean": sum(b) / len(b)}
    doc["verdict"] = ("same teams" if best == start else
                      "better" if sum(b) > sum(a) else "worse" if sum(b) < sum(a) else "equal")
    return doc


def dream_share_list(levels, boss_id, path=None):
    """The stored shared lineups (`FETCH_SHARES["dream-realm"]`, one team each) of the levels of one boss group
    (`levels`: BossIDs, level 1 first) as `hunt_share_entries` reads them, each with its `level`: the entries of
    `boss_id` first in list order, then those of the other levels by damage (descending), level, then list order. A level
    with no stored list adds nothing; no list at all gives []. READ IN CODE (tools/records.py `_store_share`): `grp` is
    the BossID and `damage` the entry's damage."""
    mine, other = [], []
    for lv, bid in enumerate(levels, 1):
        try:
            got = hunt_share_usable(hunt_share_entries(path, FETCH_SHARES["dream-realm"], bid), 1)
        except ValueError:
            continue
        (mine if bid == boss_id else other).extend(dict(e, level=lv) for e in got)
    other.sort(key=lambda e: (-e["damage"], e["level"], e["pos"]))
    return mine + other


def dream_show_shares(args, shares, roster, out):
    """The `--show` lines of a climb: the start's source and up to five listed entries with level, damage and owned
    heroes. `share:K` names the K-th entry."""
    k = hunt_share_k(args.teams or "")
    if k is not None:
        if not shares:
            sys.exit(f"modes: --teams {args.teams}: no shared lineup list in the history store")
        if not 1 <= k <= len(shares):
            sys.exit(f"modes: --teams {args.teams}: the list holds {len(shares)} entries")
        e = shares[k - 1]
        got, of = hunt_share_owned(e, roster)
        out(f"start: shared lineup {k} of {len(shares)} listed (level {e['level']}, damage {e['damage']:,}, owned heroes "
            f"{got} of {of})")
    for j, e in enumerate(shares[:5], 1):
        got, of = hunt_share_owned(e, roster)
        out(f"  share {j}: level {e['level']}, damage {e['damage']:,}, owned heroes {got} of {of}")


def dream_examples_path():
    """The collected example rows (`tools.examples`), in the MAIN work folder: the climb points `work_dir` at the
    hot-update pack, so, as `gamelab.web.store.site_dir`, take the folder beside the history store."""
    from tools import history
    return history.history_dir(cli=True).parent / "learn" / "examples" / "dream-realm.jsonl"


def dream_example_rows(args, cfg, boss_id, out):
    """The rows of the examples file (`--examples-file`, else `dream_examples_path`) of the boss unit of `boss_id`, newest
    date only (`learn_examples.for_unit`). [] without the default file or with no row of this boss; a file that fails
    `read` (a missing `--examples-file` too) stops by name. The unit is the `unit` of the BossID in `read_mode_names`."""
    given = getattr(args, "examples_file", None)
    path = Path(given) if given else dream_examples_path()
    if not given and not path.exists():
        return []
    try:
        rows = learn_examples.read(path)
    except ValueError as e:
        sys.exit(f"modes: examples: {e}")
    if not rows:
        return []
    names = read_mode_names(cfg)
    if names is None:
        out("the examples are not used: the boss's unit cannot be read from the config")
        return []
    unit = next((r["unit"] for r in names["realm"] if r["boss"] == boss_id), None)
    if unit is None:
        out(f"the examples are not used: BossID {boss_id} is not in the boss table")
        return []
    return learn_examples.for_unit(rows, unit)


def dream_example_entries(rows, roster, pool_roster):
    """The rows as shared entries (`learn_examples.entry`) with their `label` and `tag`, ordered by the listed heroes the
    allowed roster (`pool_roster`) holds (most first), then board."""
    out = []
    for r in sorted(rows, key=lambda r: (-hunt_share_owned(learn_examples.entry(r), pool_roster)[0], r["board"])):
        e = learn_examples.entry(r)
        got, of = hunt_share_owned(e, roster)
        tag = f"example board {r['board']} of {r['date']}"
        out.append(dict(e, tag=tag, label=f"{tag} ({r['phase']}; owned heroes {got} of {of})"))
    return out


def dream_example_heroes(rows, gs, pool_roster):
    """The heroes of the rows that the allowed roster holds, by rows holding them (most first), power, id."""
    held = Counter(u[1] for r in rows for u in r["units"] if u[0] == "hero" and u[1] in pool_roster)
    return sorted(held, key=lambda h: (-held[h], -gs.get(h, 0), h))


def dream_climb(args, cfg, acc, pool, key, boss_id, std, lim, units, levels, dirs, hired=(), out=print):
    """`dream-realm --search climb` (OPT-53 step 2): one field, one boss. The start is `--teams FILE` or the account's
    newest own mode-14 battle; the bench is the allowed roster by power; `tools.team_split.improve` climbs on the summed
    damage over the seeds on one `DreamScorer`. The roster is `round_state`'s, the one `dream-hunt` uses. Writes a
    `--teams` file with the engine digest and pack hash (no timestamp). Returns the exit code: 0, 130 on Ctrl-C."""
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    from gamelab.sim import rng
    from tools import history
    path = Path(args.out) if args.out else results_folder(args) / f"dream-realm-climb-{boss_id}-{std}.json"
    try:
        ensure_outside_repo(path)
    except InsideRepoError as e:
        sys.exit(f"modes: {e}")
    try:
        state = round_state(acc)
    except lineup.NoTemplate as e:
        refuse(e)
    except ValueError as e:
        sys.exit(f"modes: no account template to build teams from: {e}")
    roster, owned = state[2], state[3]
    gs = {h.tid: h.gs for h in acc["user"].heroes}
    rule = default_rule(cfg, boss_id, DreamScorer.MODE)
    fields = hunt_fields(cfg, boss_id)
    if len(fields) != 1:
        sys.exit(f"modes: BossID {boss_id} has {len(fields)} fields: the climb plays one")
    kinds = tuple(k for k in team_split.KINDS if k in args.moves)
    share_k = hunt_share_k(args.teams or "")
    mode = "share" if share_k is not None else "file" if args.teams not in (None, "examples") else "examples"
    battle, spec, entries, own_err, skipped = None, None, [], None, 0
    swaps, swap_notes = None, []
    shares = dream_share_list(levels, boss_id) if mode != "file" else []
    rows = dream_example_rows(args, cfg, boss_id, out) if mode == "examples" else []
    pool_roster = {h: b for h, b in roster.items() if allowed(h, lim, units) and h not in fields[1]["npc"]}

    def own_heroes():
        nonlocal swaps, swap_notes
        if battle is None:
            return []
        if len(battle[2].rounds) != 1:
            raise ValueError(f"the newest own battle has {len(battle[2].rounds)} rounds, Dream Realm plays 1")
        swaps, swap_notes = hunt_swap_hired(battle[2], set(hired), roster, gs, fields, units)
        hs = [swaps.get(1, {}).get(h, h) for h in recorded_team(battle[2], 0)[0]]
        for h in hs:
            if h not in roster:
                raise ValueError(f"no roster hero: hero {h} is not in the account's roster")
            if not allowed(h, lim, units):
                raise ValueError(f"start hero {h} is not allowed by the team limits of BossID {boss_id}")
        return hs
    try:
        if mode == "file":
            spec = hunt_read_teams(args.teams, 1, roster, owned, [fields[1]["npc"]], hired)
            start_heroes = list(spec[0][0])
            for h in start_heroes:
                if not allowed(h, lim, units):
                    raise ValueError(f"start hero {h} is not allowed by the team limits of BossID {boss_id}")
        elif mode == "share":
            if not shares:
                raise ValueError(f"--teams {args.teams}: no shared lineup list of BossID {boss_id}'s group in the "
                                 f"history store (python -m tools.modes fetch plan --share dream-realm)")
            if not 1 <= share_k <= len(shares):
                raise ValueError(f"--teams {args.teams}: the list holds {len(shares)} entries")
            start_heroes = []
        else:
            battle = dream_newest_battle(dirs, pool, key, acc["uid"])
            if not shares and not rows:
                out("no shared lineup list in the history store: the start is the newest own battle")
                if battle is None:
                    raise ValueError("no own Dream Realm battle in the folders and no shared list: give --teams FILE")
            start_heroes = []
        if mode != "file":
            listed = [dict(e, tag=f"shared lineup {i}",
                           label=f"shared lineup {i} of {len(shares)} (level {e['level']}, damage {e['damage']:,}, owned "
                                 f"heroes {hunt_share_owned(e, roster)[0]} of {hunt_share_owned(e, roster)[1]})")
                      for i, e in enumerate(shares, 1)]
            entries = ([listed[share_k - 1]] if mode == "share" else
                       dream_example_entries(rows, roster, pool_roster) + listed)
        if mode != "file":
            try:
                start_heroes = own_heroes() if mode == "examples" else []
            except ValueError as e:
                if not entries:
                    raise
                own_err, battle, start_heroes = str(e), None, []
        # the entries as teams: a shared lineup is mapped on the account's heroes (`hunt_share_spec`); `examples` keeps the
        # first N that map, and counts the others
        mapped, unused = [], 0
        for e in entries:
            if mode == "examples" and len(mapped) >= args.examples:
                break
            try:
                sp, notes = hunt_share_spec(e, pool_roster, gs, owned, fields, units)
            except ValueError as ex:
                if mode == "share":
                    raise ValueError(f"--teams {args.teams}: {ex}") from None
                if "level" in e:
                    skipped += 1
                else:
                    unused += 1
                continue
            mapped.append((e, sp[0], notes))
            start_heroes += list(sp[0][0])
        if mode != "file" and not mapped and battle is None:
            raise ValueError("no usable start: no own battle and no shared lineup that maps on the roster")
        file_seeds = hunt_file_seeds(args.teams) if mode == "file" and not args.seed and args.seeds is None else None
    except ValueError as e:
        sys.exit(f"modes: {e}")
    if file_seeds:
        seeds = file_seeds
        out(f"seeds: {len(seeds)} from {args.teams}")
    else:
        seeds = list(args.seed) if args.seed else rng.battle_seeds(args.seeds or 3)
    start_heroes = list(dict.fromkeys(start_heroes))
    first = hunt_bench(gs, pool_roster, set(), args.bench + len(start_heroes))   # a superset of any start's bench
    ex_heroes = dream_example_heroes(rows, gs, pool_roster)
    heroes_all = list(dict.fromkeys(start_heroes + ex_heroes[:args.bench + len(start_heroes)] + first))
    cands = []                                                                    # (label, team)
    try:
        try:
            scorer = DreamScorer(state, cfg, boss_id, std, rule, heroes_all, seeds)
        except KeyboardInterrupt:
            print("dream-realm: interrupted while the engine started: nothing written", file=sys.stderr)
            return 130
        if mode == "file":
            h, sq, a = spec[0]
            cands.append((str(args.teams), ((h, sq if sq is not None else lineup.default_slots(scorer.templates[1], h), a),)))
        if battle is not None:
            by_field, notes = hunt_start(battle[2], scorer.templates, fields, scorer.roster, scorer.owned, swaps)
            label = f"the newest own battle ({date_text(battle[0] // 1000)} UTC)"
            cands.append((label, (by_field[1],)))
            for f, t in swap_notes:
                out(f"  {t}")
            for f, t in notes:
                out(f"  {t} (repaired)")
        for e, (h, hq, sq, a), notes in mapped:
            t, more = hunt_place(scorer.templates, fields, 1, h, hq, sq, a)
            cands.append((e["label"], (t,)))
            for f, note in notes:
                out(f"  {e['tag']}: {note}")
            for f, note in more:
                out(f"  {e['tag']}: {note} (repaired)")
    except ValueError as e:
        sys.exit(f"modes: {e}")
    if own_err:
        out(f"the newest own battle is not used: {own_err}")
    if skipped:
        out(f"shared lineups skipped (they do not map on the roster): {skipped}")
    if unused:
        out(f"examples skipped (they do not map on the roster): {unused}")
    seen, flag, count = {}, {"stop": False}, [0]
    ahead = score_pool.attach(scorer, args.pool)
    start_from, start = cands[0]
    if len(cands) > 1:   # `examples`: the start battles pick the start
        best_i, best_v = None, None
        for i, (label, t) in enumerate(cands):
            try:
                if ahead and i == 0:
                    ahead([(0, c[0]) for _, c in cands])
                sc = scorer.score(1, t[0])
            except KeyboardInterrupt:
                print("dream-realm: interrupted while the start was chosen: nothing written", file=sys.stderr)
                return 130
            out(f"start candidate {i + 1}: {label}: " + ("host failed" if sc is None else f"damage {sum(sc) // len(sc):,} per seed"))
            if sc is None:
                continue
            seen[(0, t[0])] = sc
            if best_v is None or sum(sc) > best_v:
                best_i, best_v = i, sum(sc)
        if best_i is None:
            sys.exit("modes: no start candidate scores")
        start_from, start = cands[best_i]
        out(f"start: candidate {best_i + 1} ({scorer.battles} battles played to choose it)")
    else:
        out(f"start: {cands[0][0]}")
    start_heroes = list(start[0][0])
    from_rows = [h for h in ex_heroes if h not in start_heroes][:args.bench]
    bench = from_rows + hunt_bench(gs, pool_roster, set(start_heroes + from_rows), args.bench - len(from_rows))
    if rows:
        out(f"bench: {len(from_rows)} of {len(bench)} heroes from the examples")
    in_art = {t[2] for t in start if t[2]}
    if args.artifacts:
        for a in args.artifacts:
            if a not in owned:
                sys.exit(f"modes: --artifacts {a}: not owned")
            if a in in_art:
                sys.exit(f"modes: --artifacts {a}: already in a team")
        spare = list(dict.fromkeys(args.artifacts))
    else:
        spare = sorted(a for a in owned if a not in in_art)
    free = (fields[1]["free"],)
    max_heroes = [min(hunt_max_heroes(fields[1]["limits"]) or HUNT_TEAM_MAX, HUNT_TEAM_MAX)]
    min_heroes = [hunt_min_heroes(fields[1]["limits"])]
    subs = {h: len(scorer.templates[1]["subs"].get(h, ())) for h in heroes_all}

    def ok(i, hero):
        return hero not in fields[1]["npc"] and allowed(hero, lim, units)
    k = len(start[0][0])
    from math import comb
    out(f"enumerating the same pool ({len(heroes_all)} heroes, teams of {k}) would play {comb(len(heroes_all), k)} teams, "
        f"{comb(len(heroes_all), k) * len(seeds)} battles over {len(seeds)} seeds")

    def score(f, team):
        if flag["stop"]:
            return None
        if seen.get((f, team)) is not None:   # the start battles of `examples` are not played twice
            return seen[(f, team)]
        try:
            s = scorer.score(1, team)
        except KeyboardInterrupt:
            flag["stop"] = True  # every later move scores None: the search ends at once with the best so far
            return None
        seen[(f, team)] = s
        count[0] += 1
        if count[0] % 100 == 0:
            print(f"dream-realm: {count[0]} evaluations, {scorer.battles} battles", file=sys.stderr)
        return s
    model = MoveOrder(dream_value) if getattr(args, "order", None) == "model" else None
    try:
        if ahead:
            ahead([(0, start[0])])
        res = team_split.improve(start, bench, spare, free, subs, score, ok, dream_sum, dream_sum, args.budget,
                                 len(seeds), kinds, max_heroes, min_heroes, lambda: flag["stop"],
                                 model.order if model else None, ahead)
    except (ValueError, KeyboardInterrupt) as e:
        if flag["stop"] or isinstance(e, KeyboardInterrupt):
            print("dream-realm: interrupted before the start was scored: nothing written", file=sys.stderr)
            return 130
        sys.exit(f"modes: {e}")
    stop = "interrupted" if flag["stop"] else res["stop"]
    start_sc, best_sc = seen[(0, start[0])], res["best"]["scores"][0]
    n = len(seeds)
    out(f"dream-realm: damage per seed: start {sum(start_sc) // n:,} -> best {sum(best_sc) // n:,} over {n} seeds; "
        f"battles {res['battles']} of budget {args.budget}; stopped: {stop}; accepted {len(res['accepted'])}; "
        f"host failures {scorer.failures}" + ("" if args.validate else "; not validated"))
    for i, a in enumerate(res["accepted"], 1):
        out(f"  move {i}: {a['move']} (damage {a['key'][0]:,} -> {a['key'][1]:,})")
    if model:
        m = model.info()
        out(f"model order: {m['passes']} passes ordered by the model, which had seen "
            f"{sum(n for _, n in m['observed'])} teams" if m["passes"] else
            f"model order: never became active (fewer than {model.min_obs} scored teams or no accepted move), "
            "so the moves were tried in the fixed order")
    validation, note = None, None
    if args.validate and stop == "interrupted":
        note = "validation: skipped, the search was interrupted"
    elif args.validate:
        from tools import winprob
        try:
            held = winprob.fresh_seeds(args.validate, exclude=seeds)
            if ahead:
                ahead([(0, start[0]), (0, res["best"]["teams"][0])], held)
            validation = dream_validate(scorer, start[0], res["best"]["teams"][0], held)
            v = validation
            note = (f"validation: {len(v['seeds']) - len(v['failed_seeds'])} of {args.validate} held-out seeds: "
                    + ("not played" if v["start"] is None else
                       f"start {v['start']['mean']:,.0f} -> best {v['best']['mean']:,.0f} per seed: {v['verdict']}")
                    + f"; {v['battles']} battles")
        except KeyboardInterrupt:
            flag["stop"] = True
            stop = "interrupted during validation"
            note = "validation: interrupted, left null in the result"
    if note:
        out(note)
    best_team = res["best"]["teams"][0]
    doc = {"boss": boss_id, "std_level": std, "attribute_rule": rule, "budget": args.budget, "moves": list(kinds),
           "seeds": seeds, "engine_digest": history.engine_digest(), "pack_hash": lineup.pack_hash(),
           "battles": res["battles"], "start_battles": res["start_battles"], "stop": stop,
           "host_failures": scorer.failures, "failed_moves": res["failed"],
           "lost_battles": args.pool.lost_doc(),
           "teams": [_team_json(best_team)], "damage": list(best_sc),
           "start": {"teams": [_team_json(start[0])], "damage": list(start_sc)},
           "bench": list(res["best"]["bench"]), "spare": list(res["best"]["spare"]),
           "accepted": res["accepted"], "validation": validation, "start_from": start_from}
    doc["order"] = {"kind": "model", **model.info()} if model else {"kind": "fixed"}
    doc["evaluated"] = [{"field": f + 1, "team": _team_json(t), "damage": None if sc is None else list(sc)}
                        for f, t, sc in res["evaluated"]]
    out(f"result: {hunt_write(path, doc)}")
    return args.pool.end(130 if flag["stop"] or stop == "interrupted" else 0, out)


def hunt_start(out, templates, fields, roster, owned, swaps=None):
    """({field: (heroes, squares, artifact id)}, [(field, note)]) from the rounds of the recorded BtOutput `out`
    (`recorded_team`): the squares of the heroes, then of their subordinates in `lineup.sub_units` order. A unit on an
    NPC square, or a subordinate with no recorded square, goes to the lowest free square, with a note. ValueError, by
    name, for a hero not in `roster`, an artifact not in `owned`, and a hero that is the field's NPC."""
    teams, notes = {}, []
    for k in range(len(out.rounds)):
        field = k + 1
        heroes, hero_sq, sub_sq, _, art = recorded_team(out, k)
        for old, new in ((swaps or {}).get(field) or {}).items():   # an expired hire: its replacement takes its square
            heroes = [new if h == old else h for h in heroes]
            hero_sq = {(new if h == old else h): q for h, q in hero_sq.items()}
            sub_sq = {w: q for w, q in sub_sq.items() if w[0] != old}
        for h in heroes:
            if h not in roster:
                raise ValueError(f"no roster hero: hero {h} (field {field}) is not in the account's roster")
            if h in fields[field]["npc"]:
                raise ValueError(f"NPC hero: hero {h} is the NPC of field {field}")
        if art and art not in owned:
            raise ValueError(f"no artifact level: artifact {art} (field {field}) is not owned")
        teams[field], more = hunt_place(templates, fields, field, heroes, hero_sq, sub_sq, art)
        notes += more
    return teams, notes


def hunt_place(templates, fields, field, heroes, hero_sq, sub_sq, art):
    """((heroes, squares, artifact id), [(field, note)]) of one field: the squares of `heroes` (`hero_sq` {hero: square}),
    then of their subordinates in `lineup.sub_units` order (`sub_sq` {(hero, tid): square}). A unit on an NPC square, or a
    subordinate with no square, goes to the lowest free square, with a note. The one repair routine of a recorded battle
    (`hunt_start`) and a shared lineup (`hunt_share_spec`). ValueError when no square is free."""
    wanted = [(h, x["unitKey"]["subordinate"]["tid"]) for h, x in lineup.sub_units(templates[field], heroes)]
    slots = [hero_sq[h] for h in heroes] + [sub_sq.get(w) for w in wanted]
    npc = set(fields[field]["npc_squares"])
    used = {q for q in slots if q is not None and q not in npc}
    notes = []
    for i, q in enumerate(slots):
        if q is not None and q not in npc:
            continue
        new = next((c for c in fields[field]["free"] if c not in used), None)
        if new is None:
            raise ValueError(f"no free square on field {field} for unit {i}")
        used.add(new)
        what = "on an NPC square" if q is not None else "with no recorded square"
        notes.append((field, f"unit {i} {what}: square {new}"))
        slots[i] = new
    return (tuple(heroes), tuple(slots), art or 0), notes


HUNT_SHARE_TYPE = 6   # enumx.ShareLineupType BossRace (WORK/protos; the `share_lineups.type` of a Dream Hunt list)
SHARE_PREFIX = "share:"


def hunt_share_k(text):
    """K of a `--teams share:K` text, None for any other text (a file path). ValueError for a K that is not a whole
    number of 1 or more."""
    if not text.startswith(SHARE_PREFIX):
        return None
    k = text[len(SHARE_PREFIX):]
    if not k.isascii() or not k.isdigit() or int(k) < 1:
        raise ValueError(f"--teams {text}: K must be a whole number of 1 or more")
    return int(k)


def hunt_time_limit(lua, span):
    """`BossRace[span].BattleTimeLimit` in ms, through the client's table. READ IN CODE: the client shows an entry's time as
    this minus its `damage` (`GetShareCostMs`, hu_game_common1.lua 225060-225135). ValueError when the span has no row."""
    f = lua.eval("""function(span)
      pcall(function() ed.ConfigMgr:LoadConfigFile('BossRace') end)
      local r = ed.getDataTable('BossRace')[span]
      return r and r.BattleTimeLimit or nil
    end""")
    v = f(span)
    if v is None:
        raise ValueError(f"BossRace has no row for span {span}")
    return int(v)


def hunt_share_time(entry, limit):
    """The time the client shows for a shared entry, in ms: `max(0, limit - damage)` (`hunt_time_limit`)."""
    return max(0, limit - entry["damage"])


def hunt_share_entries(path, type_, group):
    """The entries of the newest list of (`type_`, `group`) in the history store `path` (default: `<history>/battles.db`),
    read-only, in the server's list order (`pos`): [{"pos", "param", "damage", "std_lv", "units": [[teamID, [[kind, id,
    square, superior], ...]], ...], "artifacts": [fairy id or 0 per team, in `units` order]}, ...]. The newest list is the
    sighting (capture, stream, frame) with the greatest `svr_ms` that holds an entry of the group. ValueError when there
    is no store, no table or no entry: the fetch that fills it is the maintainer's decision. No uid or record id is read."""
    import sqlite3
    from urllib.parse import quote
    from tools import history
    db = Path(path) if path else history.history_dir(cli=True) / "battles.db"
    why = (f"no Dream Hunt list of group {group} in the history store: fetching one is a live run, which the "
           f"maintainer decides (python -m tools.modes fetch plan --share dream-hunt)")
    if not db.is_file():
        raise ValueError(f"{why} (no store at {db.name})")
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        rows = con.execute(
            "SELECT s.capture, s.stream, s.frame, s.svr_ms, s.pos, l.param, l.damage, l.std_lv, l.units, l.artifacts "
            "FROM share_sightings s JOIN share_lineups l USING (entry_sha) WHERE l.type=? AND l.grp=?",
            (type_, group)).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            raise ValueError(f"{why} (no share tables)") from None
        raise
    finally:
        con.close()
    if not rows:
        raise ValueError(why)
    newest = max((r[3] or 0, r[0], r[1], r[2]) for r in rows)
    keep = sorted((r for r in rows if (r[3] or 0, r[0], r[1], r[2]) == newest), key=lambda r: r[4])
    return [{"pos": r[4], "param": r[5], "damage": r[6], "std_lv": r[7], "units": json.loads(r[8]),
             "artifacts": json.loads(r[9])} for r in keep]


def hunt_share_usable(entries, n_fields):
    """The entries that hold one team per field, in list order (the others are skipped and counted by the caller)."""
    return [e for e in entries if len(e["units"]) == n_fields]


def hunt_share_owned(entry, roster):
    """(listed heroes the account owns, listed heroes) of an entry."""
    heroes = [u[1] for _, us in entry["units"] for u in us if u[0] == "hero"]
    return sum(h in roster for h in heroes), len(heroes)


def hunt_outranks(kills, cost_ms, entries, limit):
    """How many of `entries` a result of `kills` and `cost_ms` outranks by (kills, time): more kills, or as many kills in
    less time (an equal one does not). An entry's kills are its `param`, its time `hunt_share_time`."""
    return sum((kills, -cost_ms) > (e["param"], -hunt_share_time(e, limit)) for e in entries)


def hunt_share_spec(entry, roster, gs, owned, fields, units):
    """([(heroes, {hero: square}, {(hero, tid): square}, artifact id)] per field, [(field, note)]) from a shared Dream
    Hunt entry (`hunt_share_entries`), the same four things `recorded_team` reads from a battle, to go through `hunt_place`.
    Pure. `roster` is the account's heroes, `gs` {hero: power}, `owned` its artifacts, `fields` `hunt_fields`, `units`
    `read_units`. The team ids must be the fields 1..n. ValueError, by name, for other team ids, a hero in two teams, and a
    team below its field's minimum after the fill.
    Rules (the fill is a heuristic of this tool, ASSUMED): a hero the account owns, and is not the field's NPC, stays on
    its listed square, with the listed squares of its subordinates (a listed subordinate of another hero is dropped). Every
    other hero is replaced, after all kept heroes of all teams are reserved, by the strongest (`gs`, then id) roster hero no
    team holds that the field's limits allow and that is not the field's NPC, on the same square; with none left the team
    is shorter. A unit that is not a hero or a subordinate is not taken: on a square of the field's NPC it is that NPC
    (MEASURED: a `staticUnitID` on the NPC square of field 5, 2 of 2 captured entries), anywhere else a note names its kind.
    An artifact not owned, or held by an earlier team: none."""
    n = len(fields)
    ids = [t[0] for t in entry["units"]]
    if sorted(ids) != list(range(1, n + 1)):
        raise ValueError(f"share entry: team ids {ids} are not the fields 1-{n}")
    arts = {t[0]: (entry["artifacts"][i] if i < len(entry["artifacts"]) else 0) for i, t in enumerate(entry["units"])}
    listed = {t[0]: t[1] for t in entry["units"]}
    seen, notes = {}, []
    for f in range(1, n + 1):
        for u in listed[f]:
            if u[0] == "hero":
                if u[1] in seen:
                    raise ValueError(f"share entry: hero {u[1]} is in teams {seen[u[1]]} and {f}" if seen[u[1]] != f
                                     else f"share entry: hero {u[1]} is twice in team {f}")
                seen[u[1]] = f
    per = {}
    for f in range(1, n + 1):
        heroes, sq, sub_sq, npc_sq = [], {}, {}, set(fields[f]["npc_squares"])
        for u in listed[f]:
            if u[0] == "hero":
                heroes.append(u[1])
                sq[u[1]] = u[2]
            elif u[0] == "sub":
                if u[3] is not None:
                    sub_sq.setdefault((u[3], u[1]), u[2])
            elif u[2] in npc_sq:
                notes.append((f, f"unit on square {u[2]} is the field's NPC: not taken"))
            else:
                notes.append((f, f"unit of kind {u[0]} on square {u[2]}: not taken"))
        per[f] = (heroes, sq, sub_sq)
    reserved = {h for f in per for h in per[f][0] if h in roster and h not in fields[f]["npc"]}
    out, used_art = [], set()
    for f in range(1, n + 1):
        heroes, sq, sub_sq = per[f]
        kept = []
        for h in heroes:
            if h in reserved:
                kept.append(h)
                continue
            why = "is the field's NPC" if h in fields[f]["npc"] else "not owned"
            cand = sorted((c for c in roster if c not in reserved and c not in fields[f]["npc"]
                           and allowed(c, fields[f]["limits"], units)), key=lambda c: (-gs.get(c, 0), c))
            if cand:
                reserved.add(cand[0])
                sq[cand[0]] = sq[h]
                kept.append(cand[0])
                notes.append((f, f"hero {h} {why}: replaced by hero {cand[0]} on square {sq[h]}"))
            else:
                notes.append((f, f"hero {h} {why}: no replacement left, the team is shorter"))
        need = hunt_min_heroes(fields[f]["limits"]) or 1
        if len(kept) < need:
            raise ValueError(f"share entry: field {f} holds {len(kept)} heroes after the fill, the field needs {need}")
        art = arts[f] or 0
        if art and (art not in owned or art in used_art):
            notes.append((f, "artifact " + ("not owned" if art not in owned else "already in an earlier team") + ": none"))
            art = 0
        if art:
            used_art.add(art)
        out.append((tuple(kept), {h: sq[h] for h in kept}, {k: v for k, v in sub_sq.items() if k[0] in kept}, art))
    return out, notes


def hunt_share_roundtrip(bt_out, teams, templates, fields, roster, owned):
    """Whether the five teams of the recorded BtOutput `bt_out`, written as a shared entry and mapped back
    (`hunt_share_spec`, `hunt_place`), equal `teams` (what `hunt_start` made of the same rounds)."""
    entry = {"units": [], "artifacts": []}
    for k in range(len(bt_out.rounds)):
        heroes, hero_sq, sub_sq, _, art = recorded_team(bt_out, k)
        units = [["hero", h, hero_sq[h], None] for h in heroes] + [["sub", tid, q, h] for (h, tid), q in sub_sq.items()]
        entry["units"].append([k + 1, units])
        entry["artifacts"].append(art or 0)
    try:
        spec, _ = hunt_share_spec(entry, roster, {}, owned, fields, {})
        return {f: hunt_place(templates, fields, f, *spec[f - 1])[0] for f in fields} == teams
    except ValueError:
        return False


def hunt_play_battle(state, cfg, m, data, out, fields, share=None):
    """(verdict, [fields equal], [notes], record equal) of one own battle: `hunt_start` of the recorded rounds, each
    field played once with the battle's own seed, group, std level and rule through a `HuntScorer`, and its engine entry
    (point, kill, time) compared with the recorded one; the five entries' sums compare with `bossRace.autoBattle.record`
    of the same reply `m`. verdict "ok" or a `hunt_start` refusal (its leading words). A round that needed a repair, a
    host failure and a missing record count as differing. With a `share` list, the verdict of `hunt_share_roundtrip` is
    appended to it for every battle that was rebuilt."""
    group = data.groupID
    rule = data.attrRuleID or default_rule(cfg, group, HUNT_MODE)
    if group not in fields:
        fields[group] = hunt_fields(cfg, group)
    heroes = list(dict.fromkeys(h for k in range(len(out.rounds)) for h in recorded_team(out, k)[0]))
    scorer = HuntScorer(state, cfg, group, data.stdLvID, rule, heroes, [data.seed])
    try:
        teams, notes = hunt_start(out, scorer.templates, fields[group], scorer.roster, scorer.owned)
    except ValueError as e:
        return str(e).split(":")[0], [], [], False
    if share is not None:
        share.append(hunt_share_roundtrip(out, teams, scorer.templates, fields[group], scorer.roster, scorer.owned))
    repaired = {f for f, _ in notes}
    same, kills, ms, points = [], 0, 0, 0
    for field, team in teams.items():
        got = scorer.play(field, team, data.seed)
        e = out.ext.bossRace.entries[field - 1]
        if got is not None:
            kills += got[1]
            ms += got[2]
            points += got[0]
        same.append(got == (e.point, e.isKilled, e.costMs) and field not in repaired)
    rec = m.bossRace.autoBattle.record if m.WhichOneof("reply") == "bossRace" and m.bossRace.WhichOneof("body") == "autoBattle" else None
    return "ok", same, notes, rec is not None and (rec.killCount, rec.totalCostMs, rec.totalPoint) == (kills, ms, points)


def hunt_back_test(dirs, pool, key, cfg, out=print):
    """Apply the week rule at each own mode-94 battle's reply time (`svrMs // 1000`) with the battle uid's login (read
    from all `dirs`, once per uid) and compare with the recorded group and std level. Then (step 13a) rebuild the battle
    from the login's stage template (`round_state`) and play each field once (`hunt_play_battle`). One line per battle
    (no uid), then the count lines: week rule, scorer, record, and the share mapping (each battle's recorded teams written
    as a shared entry and mapped back, `hunt_share_roundtrip`). Returns (equal, battles checked, {reason: count} of battles not checked)."""
    rows, weeks = read_hunt_config(cfg)
    accs, states, fields = {}, {}, {}
    equal, total, skipped = 0, 0, Counter()
    f_equal = f_total = played = n_all = rec_equal = 0
    not_rebuilt, share = Counter(), []
    for d in dirs:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            try:
                msgs = list(lineup._messages(stream, pool, key, "cs.Dn"))
            except Exception:  # not a gate stream (as `own_battles`)
                continue
            for m in msgs:
                if m.DESCRIPTOR.full_name != "cs.Dn":
                    continue
                for path, data, bt in replay_battles.find_battles(m):
                    if "btrecord" in path or data.mode != HUNT_MODE or not len(data.self.players):
                        continue
                    n_all += 1
                    uid, when = data.self.players[0].uid, m.svrMs // 1000
                    if uid not in accs:
                        try:
                            with quiet():
                                acc = accounts.read_account(list(dirs), pool, key, uid=uid, account_from="none")
                            accs[uid] = hunt_entries(acc["user"])
                            try:
                                with quiet():
                                    states[uid] = round_state(acc) if acc["data"] is not None else "no template"
                            except ValueError:
                                states[uid] = "no template"
                        except (accounts.registry.AccountError, ValueError):
                            accs[uid] = None
                            states[uid] = "no login"
                    name = f"  {Path(d).name} {date_text(when)} UTC:"
                    if accs[uid] is None:
                        skipped["no login"] += 1
                        not_rebuilt["no login"] += 1
                        print(f"{name} no login")
                        continue
                    total += 1
                    try:
                        _, span, week, group, std = hunt_battle(rows, weeks, accs[uid], when)
                    except ValueError as e:
                        print(f"{name} week rule fails: {e}")
                        continue
                    same = (group, std) == (data.groupID, data.stdLvID)
                    equal += same
                    print(f"{name} span {span} week {week}: group and std level "
                          f"{'equal' if same else 'differ'} (recorded group {data.groupID}, std {data.stdLvID})")
                    if isinstance(states[uid], str):
                        not_rebuilt[states[uid]] += 1
                        print(f"{name} scorer: {states[uid]}")
                        continue
                    verdict, same_f, notes, rec_ok = hunt_play_battle(states[uid], cfg, m, data, bt, fields, share)
                    if verdict != "ok":
                        not_rebuilt[verdict] += 1
                        print(f"{name} scorer: {verdict}")
                        continue
                    played += 1
                    f_equal += sum(same_f)
                    f_total += len(same_f)
                    rec_equal += rec_ok
                    print(f"{name} scorer: fields equal {sum(same_f)} of {len(same_f)}"
                          + (f" (differ: {', '.join(str(i + 1) for i, x in enumerate(same_f) if not x)})" if not all(same_f) else "")
                          + f"; record {'equal' if rec_ok else 'differs'}"
                          + "".join(f"; field {f}: {t}" for f, t in notes))
    out(f"week rule: group and std level equal to the recorded ones: {equal} of {total}"
        + (f"; not checked: {dict(skipped)}" if skipped else ""))
    out(f"scorer: fields equal to the recorded entry (point, kill, time): {f_equal} of {f_total}, in {played} of {n_all} "
        f"battles" + (f"; not rebuilt: {dict(not_rebuilt)}" if not_rebuilt else ""))
    out(f"record: battles whose totals equal the server's record (kills, time, points): {rec_equal} of {played}")
    out(f"share mapping: starts equal to the recorded start: {sum(share)} of {len(share)}")
    return equal, total, dict(skipped)


def hunt_newest_battle(dirs, pool, key, uid):
    """(svrMs, BtData, BtOutput, reply message) of the account's newest own mode-94 battle over `dirs` (by `svrMs`, a
    later read winning a tie), or None. Own: the battle's first player is `uid`; outside `btrecord`."""
    best = None
    for d in dirs:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            try:
                msgs = list(lineup._messages(stream, pool, key, "cs.Dn"))
            except Exception:  # not a gate stream (as `own_battles`)
                continue
            for m in msgs:
                if m.DESCRIPTOR.full_name != "cs.Dn":
                    continue
                for path, data, bt in replay_battles.find_battles(m):
                    if ("btrecord" in path or data.mode != HUNT_MODE or not len(data.self.players)
                            or (uid is not None and data.self.players[0].uid != uid)):
                        continue
                    if best is None or m.svrMs >= best[0]:
                        best = (m.svrMs, data, bt, m)
    return best


def hunt_bench(gs, roster, in_team, n):
    """The bench: the roster heroes not in a team, by `gs` (`gs` is {hero: power}) descending then id, cut to `n`."""
    rest = sorted((h for h in roster if h not in in_team), key=lambda h: (-gs.get(h, 0), h))
    return rest[:n]


HUNT_TEAM_MAX = 5  # the most heroes a Dream Hunt team holds: MEASURED, 110 of 110 fields (OPT-47 D plan)


def hunt_min_heroes(limits):
    """The fewest heroes a field's `team_limits` demands (an `equal` HeroCnt), or None."""
    if limits is None or limits["count"] is None or limits["count"][0] <= 0 or limits["count"][1] != "equal":
        return None
    return limits["count"][0]


def hunt_file_seeds(path):
    """The `seeds` of a `--teams` file as a list, or None when it holds none. ValueError for a bad list. A file that
    cannot be read gives None (`hunt_read_teams` refuses it by name)."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sd = doc.get("seeds") if isinstance(doc, dict) else None
    if sd is None:
        return None
    if not isinstance(sd, list) or not sd or not all(isinstance(x, int) and not isinstance(x, bool) for x in sd) \
            or len(set(sd)) != len(sd):
        raise ValueError(f"--teams {path}: seeds must be a list of distinct integers")
    return sd


def hunt_max_heroes(limits):
    """The most heroes a field's `team_limits` allows (HeroCnt), or None when it sets no maximum."""
    if limits is None or limits["count"] is None or limits["count"][0] <= 0:
        return None
    k, cmp = limits["count"]
    return {"less_equal": k, "equal": k, "less": k - 1}.get(cmp)


def hunt_pass_size(start, bench, spare, free, subs, allowed_fn, kinds):
    """(evaluations, moves) of one full pass from `start`: the distinct (field, team) pairs the moves touch that the
    start does not already hold, and the number of moves."""
    seen = {(f, t) for f, t in enumerate(start)}
    n = 0
    for _, nt, _, _, changed in team_split.moves(start, tuple(bench), tuple(spare), free, subs, allowed_fn, kinds):
        n += 1
        seen.update((f, nt[f]) for f in changed)
    return len(seen) - len(start), n


def hunt_read_teams(path, n_fields, roster, owned, npcs, hired=()):
    """[(heroes tuple, squares tuple or None, artifact)] of a `--teams` file, in field order. ValueError, naming the
    reason: missing file, not JSON, a wrong shape, the wrong number of teams, a hero not in the roster or an NPC of its
    field, a hero whose hire has expired (`hired`, ids), an artifact not owned."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"--teams {path}: no such file")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError(f"--teams {path}: not JSON") from None
    rows = doc.get("teams") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("heroes"), list) for r in rows):
        raise ValueError(f"--teams {path}: expected {{\"teams\": [{{\"heroes\": [...]}}, ...]}}")
    if len(rows) != n_fields:
        raise ValueError(f"--teams {path}: {len(rows)} teams for {n_fields} fields")
    out = []
    for i, r in enumerate(rows):
        heroes, art = tuple(r["heroes"]), r.get("artifact", 0) or 0
        sq = r.get("squares")
        if not all(isinstance(x, int) for x in heroes + tuple(sq or ())) or not isinstance(art, int):
            raise ValueError(f"--teams {path}: field {i + 1}: ids and squares must be integers")
        for h in heroes:
            if h in hired:
                raise ValueError(f"--teams {path}: hero {h} (field {i + 1}) is a hired hero whose hire has expired")
            if h not in roster:
                raise ValueError(f"--teams {path}: hero {h} (field {i + 1}) is not in the account's roster")
            if h in npcs[i]:
                raise ValueError(f"--teams {path}: hero {h} is the NPC of field {i + 1}")
        if art and art not in owned:
            raise ValueError(f"--teams {path}: artifact {art} (field {i + 1}) is not owned")
        out.append((heroes, tuple(sq) if sq is not None else None, art))
    return out


def _team_json(t):
    return {"heroes": list(t[0]), "squares": list(t[1]), "artifact": t[2]}


_ENTRY_NAMES = ("kills", "cost_ms", "points", "reach_ms")


def _scores_json(scores):
    """One list per field of per-seed entries, each with the four names."""
    return [[dict(zip(_ENTRY_NAMES, e)) for e in field] for field in scores]


def _totals(scores, seeds):
    """One object per seed, in seed order: the entries of every field summed (the attempt of that seed)."""
    cols = team_split._columns(scores)
    return [{"seed": sd, "kills": sum(e[0] for e in c), "cost_ms": sum(e[1] for e in c),
             "points": sum(e[2] for e in c), "reach_ms": sum(e[3] for e in c)} for sd, c in zip(seeds, cols)]


def _state_json(teams, scores, seeds, n):
    """A state's result block: teams, per-field scores, per-seed totals and the best-of-`n` total."""
    totals = _totals(scores, seeds)
    return {"teams": [_team_json(t) for t in teams], "scores": _scores_json(scores), "totals": totals,
            "best_of": totals[team_split.ranked(scores)[team_split.best_of_index(len(totals), n)]]}


def _key_text(k):
    """A climbing key as text: a number as `:g`, a tuple as its values."""
    return "(" + ", ".join(f"{x:g}" for x in k) + ")" if isinstance(k, (tuple, list)) else f"{k:g}"


def hunt_write(path, doc):
    """Write `doc` as JSON (utf-8, `\n`, sorted keys, no timestamp) to `path` outside the repository."""
    from gamelab.paths import ensure_outside_repo
    p = ensure_outside_repo(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    return p


def hunt_library_path(path):
    """The side file of the result file `path`: `x.teams.jsonl` beside `x.json` (OPT-64)."""
    path = Path(path)
    return path.with_name(path.name.removesuffix(".json") + ".teams.jsonl")


def hunt_inputs(scorer, tpl_self):
    """The one digest in the header of a version 1 library, to compare such a file with: the values the scorer was built
    from, the decoded pack and the engine code. It covers the whole roster, so one level-up changes it (`hunt_state`)."""
    from tools import history
    doc = {"profile": scorer.profile, "ults": scorer.ults, "self": tpl_self, "roster": scorer.roster, "owned": scorer.owned,
           "group": scorer.group, "std": scorer.std, "rule": scorer.rule, "pack": lineup.pack_hash(),
           "engine": history.engine_digest()}
    return hashlib.sha256(history.canon(doc).encode("utf-8")).hexdigest()[:16]


# The code beside `history.engine_digest`'s that makes an entry of a battle: all of tools/lineup.py and these.
_ENTRY_CODE = (hunt_entry, HuntScorer, hunt_fields, hunt_templates, str(HUNT_POINT_SCALE))


def _entry_code():
    """A digest of the code that makes an entry of a battle beside `history.engine_digest`'s."""
    text = [Path(lineup.__file__).read_text(encoding="utf-8"),
            *(x if isinstance(x, str) else inspect.getsource(x) for x in _ENTRY_CODE)]
    return hashlib.sha256("\0".join(text).encode("utf-8")).hexdigest()[:16]


# The `_entry_code` that version 1 libraries were written with: their digest does not cover that code, so such a file is of
# this run's state only while the code is still that one.
_ENTRY_CODE_1 = "2bbdfa9f70b279fd"


def hunt_state(scorer, state, login_ms=None):
    """The account state in a library's header, which says whether a line is fresh. READ IN CODE `lineup._battle`: a battle
    reads the profile without its heroes and artifacts, the template's `self` without `slotUnits` and `fairies`, the
    messages of the team's own heroes and the level of its artifact. So `common` is a digest of the first two, the pack and
    the code, `heroes` {id: a digest of its message}, `artifacts` {id: level}. `state` names the three together, and
    `login_ms`, the time of the login, only orders two states. `state` (the argument) is `round_state`'s."""
    from tools import history

    def digest(doc):
        return hashlib.sha256(history.canon(doc).encode("utf-8")).hexdigest()[:16]
    d = type(state[0]).FromString(scorer.profile)
    for p in d.self.players[:1]:
        del p.heroes[:]
        del p.fairies[:]
    d.seed = d.groupID = d.attrRuleID = 0
    doc = {"common": digest({"profile": d.SerializeToString(), "ults": scorer.ults, "pack": lineup.pack_hash(),
                             "code": _entry_code(), "engine": history.engine_digest(),
                             "self": {k: v for k, v in state[1].items() if k not in ("slotUnits", "fairies")}}),
           "heroes": {str(h): digest(scorer.roster[h]) for h in sorted(scorer.roster)},
           "artifacts": {str(a): scorer.owned[a] for a in sorted(scorer.owned)}}
    return {**doc, "state": digest(doc), **({"login_ms": login_ms} if login_ms else {})}


def hero_ids(text):
    """The ids of `--bench-heroes ID,ID,...`, in that order, none twice."""
    ids = [int(x) for x in text.split(",") if x.isascii() and x.isdigit()]
    if len(ids) != len(text.split(",")) or len(set(ids)) != len(ids):
        raise argparse.ArgumentTypeError(f"{text!r}: hero ids separated by commas, each once")
    return ids


def hunt_line(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


class HuntLibrary:
    """The team library of a running search. It is `x.part.teams.jsonl` until `finish` gives it its name, so the library of
    an earlier result stays with that result. A part with the same `header`, left by a run that was killed, is kept and gone
    on from; one with another header is put aside as `x.part-<digest of that header>.teams.jsonl`. Unbuffered: each line is
    one write, so a killed run leaves whole lines."""

    def __init__(self, path, header):
        from gamelab.paths import ensure_outside_repo
        self.path = ensure_outside_repo(hunt_library_path(path))
        self.part = hunt_library_path(Path(path).with_name(Path(path).name.removesuffix(".json") + ".part.json"))
        self.part.parent.mkdir(parents=True, exist_ok=True)
        old = self.part.read_bytes() if self.part.is_file() else b""
        if old and not old.startswith(hunt_line(header)):
            other = hashlib.sha256(old.split(b"\n")[0]).hexdigest()[:16]
            os.replace(self.part, self.part.with_name(self.path.name.removesuffix(".teams.jsonl") + f".part-{other}.teams.jsonl"))
            old = b""
        old = old[:old.rfind(b"\n") + 1]  # without a line that was cut
        self.lines, self.kept = set(old.splitlines(keepends=True)), bool(old)
        self.file = open(self.part, "r+b" if old else "wb", buffering=0)
        self.file.truncate(len(old))
        self.file.seek(len(old))
        self.add(header)

    def add(self, doc):
        """Write `doc` as a line, unless the same line is there."""
        line = hunt_line(doc)
        if line not in self.lines:
            self.file.write(line)
            self.lines.add(line)

    def drop(self):
        """Close and remove what this run began; a part that was there stays."""
        self.file.close()
        if not self.kept:
            self.part.unlink()

    def finish(self):
        """Give the file its name, in place of an earlier one; its number of lines."""
        self.file.close()
        os.replace(self.part, self.path)
        return self.path.read_bytes().count(b"\n")


def briefed_heroes():
    """The hero ids with a brief (`tools.briefs`), from the MAIN work folder: this command points `work_dir` at the
    hot-update pack, whose folder has none. ValueError when there is no brief at all: then nothing says who has none."""
    from tools import capture_coverage
    folder = capture_coverage.main_work() / briefs.BRIEFS
    ids = briefs.briefed(folder)[0]
    if not ids:
        raise ValueError(f"none in {folder}")
    return ids


def hunt_load(files, week, seeds, label, inputs, out):
    """({(field from 0, team): score} of this account state, the same of an older one, [{name, fresh, older}] per file) of
    team libraries for `team_split.converge`. `label` is the run's `hunt_state` and `inputs` its `hunt_inputs`, which a
    version 1 file is held against as a whole. A file of another week or seed list gives nothing. The first file named wins."""
    ref, fresh, older, counts = {"state": label["state"], "label": label}, {}, {}, []
    for f in files:
        n = {"name": f["name"], "fresh": 0, "older": 0}
        counts.append(n)
        if f["week"] != week or f["seeds"] != tuple(seeds):
            out(f"library {f['name']}: 0 teams, it is of another {'week' if f['week'] != week else 'seed list'}")
            continue
        whole = not f["label"] and f["state"] == inputs and _entry_code() == _ENTRY_CODE_1   # version 1: all of it or nothing
        for field, team, entries in f["rows"]:
            now = hunt_mix.fresh(f, team, ref) if f["label"] else whole
            n["fresh" if now else "older"] += 1
            (fresh if now else older).setdefault((field, team), tuple(tuple(e) for e in entries))
        out(f"library {f['name']}: {n['fresh']} teams of this account state, {n['older']} of an older one")
    return fresh, older, counts


def hunt_validate(scorer, start, best, seeds, n):
    """Play `start` and `best` on the held-out `seeds` and return the `validation` block (`seeds`, `failed_seeds`,
    `battles`, `index`, `start`, `best`, `verdict`). Per seed: every field of the start through `scorer.play`, then
    only the fields of `best` whose team differs. A seed where any play fails is dropped for both states and listed.
    The attempts of each state are the kept seeds' sums; `index` is `best_of_index(kept, n)`. The verdict compares the
    best-of-`n` rank of the two: better, equal or worse, `same teams` when no field differs, `not played` when no
    seed was kept. The battles are counted here, never charged to the search budget. KeyboardInterrupt goes up."""
    changed = [f for f in range(len(start)) if best[f] != start[f]]
    kept, failed, battles = [], [], 0
    cols = {"start": [[] for _ in start], "best": [[] for _ in start]}
    for sd in seeds:
        got, bad = {"start": {}, "best": {}}, False
        for tag, fields in (("start", range(len(start))), ("best", changed)):
            for f in fields:
                battles += 1
                r = scorer.play(f + 1, (start if tag == "start" else best)[f], sd)
                if r is None:
                    bad = True
                    break
                point, killed, ms = r
                got[tag][f] = hunt_entry(point, killed, ms)
            if bad:
                break
        if bad:
            failed.append(sd)
            continue
        kept.append(sd)
        for f in range(len(start)):
            cols["start"][f].append(got["start"][f])
            cols["best"][f].append(got["best"].get(f, got["start"][f]))
    doc = {"seeds": list(seeds), "failed_seeds": failed, "battles": battles, "index": None, "start": None,
           "best": None, "verdict": "not played"}
    if not kept:
        return doc
    doc["index"] = team_split.best_of_index(len(kept), n)
    for tag in ("start", "best"):
        sc = [tuple(c) for c in cols[tag]]
        totals = _totals(sc, kept)
        doc[tag] = {"totals": totals, "best_of": totals[team_split.ranked(sc)[doc["index"]]]}
    if not changed:
        doc["verdict"] = "same teams"
    else:
        rank = team_split.best_rank(n)
        a, b = rank([tuple(c) for c in cols["start"]]), rank([tuple(c) for c in cols["best"]])
        doc["verdict"] = "better" if b > a else "worse" if b < a else "equal"
    return doc


def _validation_line(v, requested, n):
    """The one printed line of a `validation` block."""
    kept = len(v["seeds"]) - len(v["failed_seeds"])
    if v["verdict"] == "not played":
        return f"validation: {kept} of {requested} held-out seeds played: not played; {v['battles']} battles"
    s, b = v["start"]["best_of"], v["best"]["best_of"]
    head = f"validation: {kept} of {requested} held-out seeds, best of {n} = attempt {v['index'] + 1}: "
    if v["verdict"] == "same teams":
        return head + f"start ({s['kills']} kills, {s['cost_ms']} ms), same teams; {v['battles']} battles"
    return (head + f"start ({s['kills']} kills, {s['cost_ms']} ms), best ({b['kills']} kills, {b['cost_ms']} ms): "
            f"best is {v['verdict']}; {v['battles']} battles")


HUNT_SECONDS_PER_BATTLE = 0.55  # MEASURED earlier on this machine (plan, step 13c)


def dream_hunt(args, out=print):
    """The `dream-hunt` command after its arguments are parsed; returns the exit code. `--back-test` reads no account
    argument; otherwise it resolves the week, builds the start (the newest own battle, or `--teams`), prints it, and
    with `--budget` above 0 climbs from it (`tools.team_split.improve`, or `converge` with `--converge`) on one
    `HuntScorer`. `--show` stops after the
    start and the size of one pass. Offline: local engine battles only."""
    from gamelab.sim import host, rng

    def bad_use(text):
        print(f"modes: {text}", file=sys.stderr)
        sys.exit(2)
    lineup.need_hotupdate_pack("dream-hunt", lambda msg: sys.exit(f"modes: {msg}"))  # before any runtime
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    cfg = host.new_runtime()
    host.load(cfg)
    if args.back_test:
        hunt_back_test(list(args.captures), pool, key, cfg, out)
        return 0
    try:
        acc = settle(args, accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                                 account_from=args.account_from or "auto"))
    except (ValueError, accounts.registry.AccountError) as e:
        refuse(e)
    hired = accounts.leave_out_expired_hires(acc, args.when, cfg=cfg)
    report_hires(acc, hired, out, args.date is not None)
    rows, weeks = read_hunt_config(cfg)
    try:
        sid, span, week, group, std = hunt_battle(rows, weeks, hunt_entries(acc["user"]), args.when)
    except ValueError as e:
        sys.exit(str(e))
    rule = default_rule(cfg, group, HUNT_MODE)
    out(f"Dream Hunt: schedule {sid}, span {span}, week {week} at {date_text(args.when)} UTC")
    out(f"  group {group}, std level {std}, attribute rule {rule} (the mode's default)")
    path = None
    if not args.show:
        from gamelab.paths import InsideRepoError, ensure_outside_repo
        path = Path(args.out) if args.out else results_folder(args) / f"dream-hunt-{group}.json"
        try:
            ensure_outside_repo(path)
        except InsideRepoError as e:
            sys.exit(f"modes: {e}")
    try:
        state = round_state(acc)
    except lineup.NoTemplate as e:
        refuse(e)
    except ValueError as e:
        sys.exit(f"modes: no account template to build teams from: {e}")
    roster, owned = state[2], state[3]
    gs = {h.tid: h.gs for h in acc["user"].heroes}
    fields = hunt_fields(cfg, group)
    n = len(fields)
    units = read_units(cfg)
    kinds = tuple(k for k in team_split.KINDS if k in args.moves)
    # the start's heroes, before any engine start (the scorer needs every hero it may field)
    spec, battle, shared = None, None, None
    try:
        share_k = hunt_share_k(args.teams) if args.teams else None
        if share_k is not None:
            listed = hunt_share_entries(None, HUNT_SHARE_TYPE, group)
            usable = hunt_share_usable(listed, n)
            if not 1 <= share_k <= len(usable):
                raise ValueError(f"--teams {args.teams}: the list holds {len(usable)} entries with {n} teams "
                                 f"({len(listed) - len(usable)} of {len(listed)} listed skipped)")
            limit = hunt_time_limit(cfg, span)
            shared = {"k": share_k, "entry": usable[share_k - 1], "listed": listed, "usable": usable, "limit": limit}
            share_spec, share_notes = hunt_share_spec(shared["entry"], roster, gs, owned, fields, units)
            start_heroes = [h for t in share_spec for h in t[0]]
        elif args.teams:
            spec = hunt_read_teams(args.teams, n, roster, owned, [fields[f]["npc"] for f in sorted(fields)], hired)
            start_heroes = [h for t in spec for h in t[0]]
        else:
            state_dirs = [Path(s) for s in args.state] if args.state else default_state(args.captures)
            battle = hunt_newest_battle(list(args.captures) + [str(s) for s in state_dirs], pool, key, acc["uid"])
            if battle is None:
                raise ValueError("no own Dream Hunt battle in the folders: give --teams FILE")
            if len(battle[2].rounds) != n:
                raise ValueError(f"the newest own battle has {len(battle[2].rounds)} rounds, this week's group {n} "
                                 f"fields: give --teams FILE")
            swaps, swap_notes = hunt_swap_hired(battle[2], set(hired), roster, gs, fields, units)
            start_heroes = [swaps.get(k + 1, {}).get(h, h) for k in range(n) for h in recorded_team(battle[2], k)[0]]
        file_seeds = (hunt_file_seeds(args.teams)
                      if args.teams and shared is None and not args.seed and args.seeds is None else None)
    except ValueError as e:
        sys.exit(f"modes: {e}")
    if file_seeds:
        seeds = file_seeds
        out(f"seeds: {len(seeds)} from {args.teams}")
    else:
        seeds = list(args.seed) if args.seed else rng.battle_seeds(args.seeds or 3)
    more, files = [], []   # the other starts and the team libraries of --converge
    for path_ in args.starts or ():
        try:
            more.append((path_, hunt_read_teams(path_, n, roster, owned, [fields[f]["npc"] for f in sorted(fields)], hired)))
        except ValueError as e:
            bad_use(str(e).replace("--teams", "--starts", 1))
    left = Counter()
    for path_ in args.library or ():
        found = hunt_mix.read_library(Path(path_), left) if Path(path_).is_file() else None
        if found is None:
            bad_use(f"--library {path_}: no such team library")
        files.append(found)
    for reason, count_ in left.items():
        out(f"left out of the libraries: {count_} {reason}")
    start_heroes = [*start_heroes, *(h for _, s in more for t in s for h in t[0])]
    known = dict.fromkeys(h for f in files if (f["week"], f["seeds"]) == ((group, std, rule), tuple(seeds))
                          for _, t, _ in f["rows"] for h in t[0] if h in roster and h not in start_heroes)
    size, unread = 10 if args.bench is None else args.bench, []
    if known or args.converge and not args.bench_heroes and size:   # AGENTS.md section 5: no search with a hero whose
        try:                                                        # skills nobody has read
            have = briefed_heroes()
        except (OSError, ValueError) as e:
            bad_use(f"the hero briefs: {e}")
        unread = [h for h in known if h not in have]
        start_heroes += [h for h in known if h in have]
    for h in args.bench_heroes or ():
        if h not in roster:
            bad_use(f"--bench-heroes: hero {h} is " + ("a hired hero whose hire has expired" if h in hired else
                                                       "not in the account's roster"))
    if args.bench_heroes:
        bench = [h for h in args.bench_heroes if h not in start_heroes][:args.bench]
        unread = [h for h in unread if h not in bench]   # named, so fielded without a brief
    else:
        bench = hunt_bench(gs, roster, set(start_heroes), size)
        if args.converge and size:
            bench = hunt_bench(gs, [h for h in roster if h in have], set(start_heroes), size)
            over = hunt_bench(gs, roster, set(start_heroes), len(roster))   # every hero down to the bench's last one
            over = over[:over.index(bench[-1])] if len(bench) == size else over
            unread += [h for h in over if h not in have and h not in unread]
    if known:
        lost = sum(h in unread for h in known)
        out(f"library heroes outside the starts: {len(known) - lost} joined the bench, {lost} left out, without a hero brief")
    if unread:
        out("left out, without a hero brief, strongest first: "
            + ",".join(map(str, sorted(unread, key=lambda h: (-gs.get(h, 0), h)))))
    heroes_all = list(dict.fromkeys(start_heroes + bench))
    try:
        try:
            scorer = HuntScorer(state, cfg, group, std, rule, heroes_all, seeds)
        except KeyboardInterrupt:
            print("dream-hunt: interrupted while the engine started: nothing written", file=sys.stderr)
            return 130
        if battle is not None:
            by_field, notes = hunt_start(battle[2], scorer.templates, fields, scorer.roster, scorer.owned, swaps)
            out(f"start: the newest own battle ({date_text(battle[0] // 1000)} UTC)")
            for f, t in swap_notes:
                out(f"  field {f}: {t}")
            for f, t in notes:
                out(f"  field {f}: {t} (repaired)")
            start = tuple(by_field[f] for f in sorted(by_field))
        elif shared is not None:
            e = shared["entry"]
            out(f"start: shared lineup {shared['k']} of {len(shared['usable'])} listed (kills {e['param']}, time "
                f"{hunt_share_time(e, shared['limit']) / 1000:.1f} s, owned heroes "
                f"{hunt_share_owned(e, roster)[0]} of {hunt_share_owned(e, roster)[1]})")
            for f, t in share_notes:
                out(f"  field {f}: {t}")
            placed = []
            for i, (h, hq, sq, a) in enumerate(share_spec):
                t, more = hunt_place(scorer.templates, fields, i + 1, h, hq, sq, a)
                placed.append(t)
                for f, note in more:
                    out(f"  field {f}: {note} (repaired)")
            start = tuple(placed)
        else:
            start = tuple((h, sq if sq is not None else lineup.default_slots(scorer.templates[i + 1], h), a)
                          for i, (h, sq, a) in enumerate(spec))
            out(f"start: {args.teams}")
    except ValueError as e:
        sys.exit(f"modes: {e}")
    in_art = {t[2] for t in start if t[2]}
    # shortcut: the spare list is every owned artifact not in a team. `FairyUtil.MatchBattle` (hu_game_common2
    # 263600-263700) is unread, so whether a fairy has to match the battle (a season, a mode) is not applied.
    if args.artifacts:
        for a in args.artifacts:
            if a not in owned:
                sys.exit(f"modes: --artifacts {a}: not owned")
            if a in in_art:
                sys.exit(f"modes: --artifacts {a}: already in a team")
        spare = list(dict.fromkeys(args.artifacts))
    else:
        spare = sorted(a for a in owned if a not in in_art)
    free = tuple(fields[f]["free"] for f in sorted(fields))

    def ok(i, hero):
        f = fields[i + 1]
        return hero not in f["npc"] and allowed(hero, f["limits"], units)
    max_heroes = [min(hunt_max_heroes(fields[f]["limits"]) or HUNT_TEAM_MAX, HUNT_TEAM_MAX) for f in sorted(fields)]
    min_heroes = [hunt_min_heroes(fields[f]["limits"]) for f in sorted(fields)]
    subs = {h: len(scorer.templates[1]["subs"].get(h, ())) for h in heroes_all}
    starts = [start]
    for path_, spec in more:
        starts.append(tuple((h, sq if sq is not None else lineup.default_slots(scorer.templates[i + 1], h), a)
                            for i, (h, sq, a) in enumerate(spec)))
        try:
            team_split.check_start(starts[-1], free, subs, ok, max_heroes, (), (), min_heroes)
        except ValueError as e:
            bad_use(f"--starts {path_}: {e}")
    rank = team_split.best_rank(args.attempts)
    climb = team_split.best_reach(args.attempts) if args.climb == "reach" else rank
    pick = team_split.best_of_index(len(seeds), args.attempts)
    if args.show:
        try:
            team_split.check_start(start, free, subs, ok, max_heroes, bench, spare, min_heroes)
            evals, n_moves = hunt_pass_size(start, bench, spare, free, subs, ok, kinds)
        except ValueError as e:
            sys.exit(f"modes: {e}")
        battles = evals * len(seeds)
        out(f"one pass: {n_moves} moves, {evals} evaluations, {battles} battles, about "
            f"{battles * HUNT_SECONDS_PER_BATTLE / 60:.1f} min at {HUNT_SECONDS_PER_BATTLE} s a battle "
            f"({len(seeds)} seeds, {len(bench)} bench heroes, {len(spare)} spare artifacts)")
        out(f"best of {args.attempts}: attempt {pick + 1} of {len(seeds)} seeds")
        if shared is not None:
            for j, e in enumerate(shared["usable"][:5], 1):
                got, of = hunt_share_owned(e, roster)
                out(f"  share {j}: kills {e['param']}, time {hunt_share_time(e, shared['limit']) / 1000:.1f} s, "
                    f"owned heroes {got} of {of}")
        if args.validate:
            out(f"validation: at most {2 * n * args.validate} battles, outside the budget")
        return 0
    seen, flag, count = {}, {"stop": False}, [0]
    ahead = score_pool.attach(scorer, args.pool)

    def score(f, team):
        # f is 0-based here; the scorer's fields are 1-based
        if flag["stop"]:
            return None
        try:
            s = scorer.score(f + 1, team)
        except KeyboardInterrupt:
            flag["stop"] = True  # every later move scores None: the search ends at once with the best so far
            return None
        library.add({"field": f + 1, **_team_json(team), "entries": s})
        seen[(f, team)] = s
        count[0] += 1
        if count[0] % 100 == 0:
            print(f"dream-hunt: {count[0]} evaluations, {scorer.battles} battles", file=sys.stderr)
        return s
    label = hunt_state(scorer, state, acc["user_ms"])
    fresh, older, loaded = hunt_load(files, (group, std, rule), seeds, label, hunt_inputs(scorer, state[1]) if files else None, out)
    library = HuntLibrary(path, {"library": 2, "mode": "dream-hunt", "group": group, "std_level": std,
                                 "attribute_rule": rule, "seeds": seeds, **label})
    try:
        if args.converge:
            res = team_split.converge(starts, heroes_all, [*spare, *sorted({t[2] for s in starts for t in s})], free, subs,
                                      score, ok, climb, rank, args.budget, len(seeds), kinds, max_heroes, min_heroes,
                                      lambda: flag["stop"], ahead,
                                      args.patience, args.field_budget, cache=fresh, stale=older)
            start, start_sc = res["start"]["teams"], res["start"]["scores"]
        else:
            if ahead:
                ahead(list(enumerate(start)))
            res = team_split.improve(start, bench, spare, free, subs, score, ok, climb, rank, args.budget, len(seeds),
                                     kinds, max_heroes, min_heroes, lambda: flag["stop"], ahead=ahead)
            start_sc = [seen[(f, start[f])] for f in range(n)]
    except (ValueError, KeyboardInterrupt) as e:
        if (any((f, t) not in seen and (f, t) not in fresh for s in starts for f, t in enumerate(s)) if args.converge
                else any(seen.get((f, t)) is None for f, t in enumerate(start))):
            library.drop()  # else the scored teams stay, though there is no result
        if flag["stop"] or isinstance(e, KeyboardInterrupt):
            print("dream-hunt: interrupted before the start was scored: nothing written", file=sys.stderr)
            return 130
        sys.exit(f"modes: {e}")
    stop = "interrupted" if flag["stop"] else res["stop"]

    best_sc, final_sc = res["best"]["scores"], res["final"]["scores"]

    def field_line(tag, f, entries):
        ms = [x[1] for x in entries]
        return (f"  field {f + 1} {tag}: kills {sum(x[0] for x in entries)} of {len(entries)}, time mean "
                f"{sum(ms) / len(ms) / 1000:.1f} s (min {min(ms) / 1000:.1f}, max {max(ms) / 1000:.1f}), points mean "
                f"{sum(x[2] for x in entries) / len(entries):.0f}")

    def attempts_line(tag, sc):
        tot = _totals(sc, seeds)
        return f"  attempts {tag}: " + "; ".join(
            f"{tot[i]['kills']} kills {tot[i]['cost_ms']} ms seed {tot[i]['seed']}" for i in team_split.ranked(sc))
    for f in range(n):
        out(field_line("start", f, start_sc[f]))
        out(field_line("best ", f, best_sc[f]))
    out(attempts_line("start", start_sc))
    out(attempts_line("best ", best_sc))
    for i, a in enumerate(res["accepted"], 1):
        out(f"  move {i}: {a['move']} (key {_key_text(a['key'][0])} -> {_key_text(a['key'][1])})")
    st_json = _state_json(start, start_sc, seeds, args.attempts)
    best_json = _state_json(res["best"]["teams"], best_sc, seeds, args.attempts)
    b0, b1 = st_json["best_of"], best_json["best_of"]
    validation, note = None, None
    if args.validate and stop == "interrupted":
        note = "validation: skipped, the search was interrupted"
    elif args.validate:
        from tools import winprob
        try:
            held = winprob.fresh_seeds(args.validate, exclude=seeds)
            if ahead:
                ahead([*enumerate(start), *enumerate(res["best"]["teams"])], held)
            validation = hunt_validate(scorer, start, tuple(res["best"]["teams"]), held, args.attempts)
            note = _validation_line(validation, args.validate, args.attempts)
        except KeyboardInterrupt:
            flag["stop"] = True
            stop = "interrupted during validation"
            note = "validation: interrupted, left null in the result"
    stopped = stop
    if args.converge:
        out(f"converge: {res['restarts']} restarts, {len(res['optima'])} optima; freshened: {res['freshened']} teams, "
            f"{res['freshened_changed']} changed; library teams that break a rule: {res['unusable']}; starts' teams that failed: "
            f"{res['failed_starts']}")
        what = f"{res['teams_scored']} teams scored; bound {res['bound']:.0f} ms"
        stopped = (f"converged ({res['idle']} restarts without a better split; {what})" if stop == "converged"
                   else f"{stop} (not converged; {what})")
    out(f"dream-hunt: best of {args.attempts} = attempt {pick + 1} of {len(seeds)} by rank: start "
        f"({b0['kills']} kills, {b0['cost_ms']} ms) -> best ({b1['kills']} kills, {b1['cost_ms']} ms); "
        f"battles {res['battles']} of budget {args.budget}; stopped: {stopped}; accepted {len(res['accepted'])}; "
        f"host failures {scorer.failures}" + ("" if args.validate else "; not validated"))
    if note:
        out(note)
    share_doc = None
    if shared is not None:
        lst, lim = shared["listed"], shared["limit"]
        x, y = (hunt_outranks(b["kills"], b["cost_ms"], lst, lim) for b in (b0, b1))
        out(f"listed entries the best found outranks by (kills, time): {y} of {len(lst)} (the start: {x}); each side is "
            f"its best of {args.attempts} = attempt {pick + 1} of {len(seeds)} seeds, an entry is one recorded battle")
        share_doc = {"k": shared["k"], "listed": len(lst), "start_outranks": x, "best_outranks": y}
    doc = {"group": group, "std_level": std, "attribute_rule": rule, "climb": args.climb, "budget": args.budget,
           "attempts": args.attempts, "best_of_index": pick,
           "seeds": seeds, "moves": list(kinds), "battles": res["battles"], "start_battles": res["start_battles"],
           "stop": stop, "host_failures": scorer.failures, "failed_moves": res["failed"],
           "lost_battles": args.pool.lost_doc(),
           "teams": best_json["teams"], "scores": best_json["scores"], "totals": best_json["totals"],
           "best_of": best_json["best_of"],
           "bench": list(res["best"]["bench"]), "spare": list(res["best"]["spare"]),
           "start": st_json, "final": _state_json(res["final"]["teams"], final_sc, seeds, args.attempts),
           "accepted": res["accepted"], "validation": validation,
           # without its name, which is the result's own: `tools.score_pool check` compares results of two names
           "library": {"lines": library.finish(), "state": label["state"]}}
    if share_doc is not None:
        doc["share"] = share_doc
    if args.converge:
        doc.update({k: res[k] for k in ("restarts", "idle", "bound", "field_best", "proven", "teams_scored", "failed_starts",
                                        "unusable", "freshened", "freshened_changed")},
                   patience=args.patience, field_budget=args.field_budget, loaded=loaded,
                   starts=[Path(p).name for p in ([args.teams] if args.teams else []) + (args.starts or [])],
                   optima=[{"teams": [_team_json(t) for t in o["teams"]], "key": o["key"], "value": o["value"]} for o in res["optima"]])
    out(f"result: {hunt_write(path, doc)}")
    return args.pool.end(130 if flag["stop"] or stop == "interrupted" else 0, out)


def check_carry(ap, args, rest):
    """The argument rules of `--carry`, `--searches` and `--records` (`dura`, `legend-trial`)."""
    if args.records and (not args.carry or getattr(args, "report", False)):
        ap.error("--records goes with --carry, not with --report")
    if args.searches is not None and not args.carry:
        ap.error("--searches goes with --carry")
    if args.searches is not None and args.searches < 0:
        ap.error("--searches must be 0 or more")
    bad = not_size(rest) if args.carry else None
    if bad is not None:
        ap.error(f"{bad} after -- does not go with --carry: only --plan and, in full, {', '.join(SIZE_OPTIONS)}; another "
                 "one changes what is played or for whom, and the file would count as the floor's own result")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("check", help="rebuild every own mode battle of the captures and compare")
    ck.add_argument("dirs", nargs="+", help="capture directories (one account each)")
    rp = sub.add_parser("rounds", help="play every round of the own Dream Hunt battles alone and count those equal to the "
                                       "recorded damage (the count before the NPC rule)")
    rp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output): give the folders of "
                                                "the day the battles were played; each battle reads its own uid's "
                                                "login from all of them")
    lp = sub.add_parser("limits", help="count the recorded teams (own and records) inside their group's formation limits")
    lp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    fp = sub.add_parser("fetch", help="open the mode panels through the client's own path (plan: no network)")
    fp.add_argument("fetch_cmd", choices=("plan", "run"))
    fp.add_argument("--panel", action="append", nargs="+", help="dream-realm, legend-trial, dura or charms (repeatable)")
    fp.add_argument("--records", choices=FETCH_RECORDS, default=None,
                    help="the records of the stages or floors ahead of the account's progress (needs --acct)")
    fp.add_argument("--ahead", type=int, default=None, metavar="N",
                    help=f"with --records: stages or floors to fetch (default {FETCH_AHEAD})")
    fp.add_argument("--share", choices=tuple(FETCH_SHARES), default=None,
                    help="the shared-lineup list of this week's Dream Hunt or today's Dream Realm (needs --acct)")
    fp.add_argument("--per-id", type=int, default=None, metavar="N",
                    help=f"with --share: records queried per list, 0-{fetch_records.PER_ID_MAX} (default {FETCH_PER_ID})")
    fp.add_argument("--max-age", type=float, default=None, help="with --records or --share: skip items fetched within "
                                                                 "this many hours (default 24)")
    fp.add_argument("--pace", type=float, default=fetch_records.PACE_FLOOR, help="seconds between requests (at least 2)")
    fp.add_argument("--max-requests", type=int, default=fetch_records.MAX_REQUESTS,
                    help="request budget, logins included; heartbeats are not counted")
    fp.add_argument("--to", help="a server on this machine, 127.0.0.1:PORT")
    fp.add_argument("--live", action="store_true", help="the official server (the maintainer's decision)")
    accounts.add_argument(fp)   # required for `fetch run`
    dp = sub.add_parser("dream-realm", help="play a date's Dream Realm boss: resolve it, then tools.lineup (lineup "
                                            "options after --)")
    dp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    dp.add_argument("--state", action="append", metavar="DIR",
                    help="folder of a fetched session (repeatable; default: the folders of <base>/modes/state/)")
    dp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="as tools.lineup: where the login comes from")
    dp.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(dp)
    dp.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="UTC date (default: today)")
    dp.add_argument("--boss-group", type=int, default=None, metavar="G", help="BossGroup (default: the calendar's)")
    dp.add_argument("--level", type=int, default=None, metavar="L", help="boss level (default: as the client picks)")
    dp.add_argument("--std-level", type=int, default=None, metavar="S", help="stdLvID (default: DreamBossStdLevel)")
    dp.add_argument("--extra", type=int, default=0, help="add the N strongest owned heroes to the pool")
    dp.add_argument("--show", action="store_true", help="print what was resolved and stop")
    dp.add_argument("--search", choices=("enumerate", "climb", "charms"), default="enumerate",
                    help="enumerate: every team of the pool through tools.lineup (default); climb: a one-field climb "
                         "from a start team (tools.team_split), on the hot-update pack; charms: one team with every "
                         "charm set (tools.charms), on the hot-update pack")
    dp.add_argument("--teams", metavar="FILE", default=None, help="climb: the start: a JSON file "
                    '{"teams": [{"heroes": [...], "squares": [...], "artifact": id}]}, share:K (the K-th stored shared '
                    'lineup: this level first, then the other levels of the group by damage) or examples (the default: '
                    'the newest own battle and the first --examples usable example rows, then shared lineups, each '
                    'scored; the best starts); charms: a FILE with the one team, squares included (default: the newest '
                    'own battle)')
    dp.add_argument("--examples", type=int, default=None, metavar="N",
                    help="climb with --teams examples: the example rows and shared lineups tried as starts (default 3)")
    dp.add_argument("--examples-file", metavar="FILE", default=None,
                    help="climb with --teams examples: the example rows (default: learn/examples/dream-realm.jsonl in "
                         "the work folder)")
    dp.add_argument("--bench", type=int, default=None, metavar="N", help="climb: bench size (default 20)")
    dp.add_argument("--artifacts", type=int, nargs="+", default=None, metavar="ID",
                    help="climb: the spare artifacts (default: all owned and unused)")
    dp.add_argument("--seeds", type=int, default=None, metavar="S", help="climb: seeds per evaluation (default 3); charms: seeds per variant (default 8)")
    dp.add_argument("--seed", type=int, action="append", default=None, metavar="N",
                    help="climb, charms: an explicit seed (repeatable; replaces --seeds)")
    dp.add_argument("--fresh", type=int, default=None, metavar="K",
                    help="charms: play the base and the K best variants again on new engine starts (default 3)")
    dp.add_argument("--budget", type=int, default=None, metavar="B",
                    help="climb: battles the search may play (default 0: the start only)")
    dp.add_argument("--moves", default=None, metavar="LIST",
                    help="climb: move kinds, comma separated: " + ",".join(team_split.KINDS) + " (default all)")
    dp.add_argument("--order", choices=("fixed", "model"), default=None,
                    help="climb: the order moves are tried in: fixed (default) or model (predicted gain, learned from "
                         "this run's own battles)")
    dp.add_argument("--validate", type=int, default=None, metavar="V",
                    help="climb: play the start and the best on V held-out seeds after the search (default 0)")
    dp.add_argument("--out", metavar="FILE", default=None, help="climb: result path (default: the results folder); "
                    "charms: result path (default: studies/ beside it)")
    score_pool.add_argument(dp, "climb, charms: ")
    dp.add_argument("--back-test", action="store_true",
                    help="play each recorded own battle through the scorer and count the damage equal to the recorded "
                         "one; reads no --acct")
    up = sub.add_parser("dura", help="play the open floors of Dura's Trials: day, tower, cap, then tools.lineup per "
                                     "floor (lineup options after --)", epilog=ORDER_HELP)
    up.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    up.add_argument("--state", action="append", metavar="DIR",
                    help="folder of a fetched session (repeatable; default: the folders of <base>/modes/state/)")
    up.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="as tools.lineup: where the login comes from")
    up.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(up)
    up.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="UTC date (default: now)")
    up.add_argument("--utc-offset", type=int, default=0, metavar="H", help="zone of the day count, -12..14 (default 0)")
    up.add_argument("--tower", type=int, default=None, metavar="T", help="tower (default: IdolTowerPeriod's)")
    up.add_argument("--from-floor", type=int, default=None, metavar="A", help="first floor (default: finished + 1)")
    up.add_argument("--to-floor", type=int, default=None, metavar="B", help="last floor (default: the cap)")
    up.add_argument("--extra", type=int, default=None,
                    help="add the N strongest allowed owned heroes to the pool (default 20; 0 adds none)")
    up.add_argument("--show", action="store_true", help="print what was resolved and stop")
    up.add_argument("--carry", action="store_true",
                    help="per floor: skip it when a file of this date has a winner, else play alone the best team "
                         "of its older file and of the nearest lower floor's (also when that file has no winner), else search it "
                         "if --searches allows; a floor left open does not end the run")
    up.add_argument("--searches", type=int, default=None, metavar="N",
                    help="with --carry: full searches the run may play (default 0)")
    up.add_argument("--records", action="store_true",
                    help="with --carry: before a full search play the teams of the owned heroes of the floor's stored server "
                         "records (no search is used up), and add those heroes to the pool of the search")
    lp = sub.add_parser("legend-trial", help="play the open floors of the Legend Trial: open towers, cap, race limit, "
                                             "then tools.lineup per floor (lineup options after --)", epilog=ORDER_HELP)
    lp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    lp.add_argument("--state", action="append", metavar="DIR",
                    help="folder of a fetched session (repeatable; default: the folders of <base>/modes/state/)")
    lp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="as tools.lineup: where the login comes from")
    lp.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(lp)
    lp.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="UTC date (default: now)")
    lp.add_argument("--tower", type=int, default=None, metavar="TYPE", help="tower type (default: the open ones)")
    lp.add_argument("--from-floor", type=int, default=None, metavar="A", help="first floor (default: finished + 1)")
    lp.add_argument("--to-floor", type=int, default=None, metavar="B", help="last floor (default: the cap)")
    lp.add_argument("--extra", type=int, default=None,
                    help="add the N strongest allowed owned heroes to the pool (default 20; 0 adds none)")
    lp.add_argument("--show", action="store_true", help="print what was resolved and stop")
    lp.add_argument("--carry", action="store_true",
                    help="per floor: skip it when a file of this date has a winner, else play alone the best team "
                         "of its older file and of the nearest lower floor's (also when that file has no winner), else search it if --searches allows; the tower stops at the first floor left open")
    lp.add_argument("--searches", type=int, default=None, metavar="N",
                    help="with --carry: full searches the run may play, over all its towers (default 0)")
    lp.add_argument("--records", action="store_true",
                    help="with --carry: before a full search play the teams of the owned heroes of the floor's stored server "
                         "records (no search is used up), and add those heroes to the pool of the search")
    lp.add_argument("--report", action="store_true",
                    help="play nothing: count, per tower, the open floors with a saved team that wins every seed")
    cp = sub.add_parser("union-campaign", help="play the stage the Union Campaign opens next: progress from the login "
                                               "or the panel, then tools.lineup (lineup options after --)")
    cp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    cp.add_argument("--state", action="append", metavar="DIR",
                    help="folder of a fetched session (repeatable; default: the folders of <base>/modes/state/)")
    cp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="as tools.lineup: where the login comes from")
    cp.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(cp)
    cp.add_argument("--stage", type=int, default=None, metavar="N", help="play stage N instead of the next one")
    cp.add_argument("--std-level", type=int, default=None, metavar="N", help="std level (default: the config's)")
    cp.add_argument("--show", action="store_true", help="print what was resolved and stop")
    cp.add_argument("--back-test", action="store_true",
                    help="for each recorded own battle: the stage chosen from the state before it against the recorded "
                         "group and std level; plays nothing")
    hp = sub.add_parser("dream-hunt", help="Dream Hunt: the open week's group and std level and the start (--show), the "
                                           "search over the five teams (--budget), or the week rule against the "
                                           "recorded battles (--back-test)")
    hp.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    hp.add_argument("--state", action="append", metavar="DIR",
                    help="folder of a fetched session (repeatable; default: the folders of <base>/modes/state/)")
    hp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="as tools.lineup: where the login comes from")
    hp.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    accounts.add_argument(hp)
    hp.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="UTC date (default: now)")
    hp.add_argument("--show", action="store_true", help="print the week, the start and the size of one pass, then stop")
    hp.add_argument("--teams", metavar="FILE", default=None,
                    help='start teams: JSON {"teams": [{"heroes": [...], "squares": [...], "artifact": id}, ...]} in '
                         'field order, or share:K for the K-th usable entry of the newest Dream Hunt list in the history '
                         'store (the account\'s own heroes and artifacts kept, the rest filled by strength; default: the '
                         'newest own battle)')
    hp.add_argument("--bench", type=int, default=None, metavar="N", help="bench size (default 10, or all of --bench-heroes)")
    hp.add_argument("--bench-heroes", type=hero_ids, default=None, metavar="ID,ID,...",
                    help="the bench, in this order, instead of the strongest heroes")
    hp.add_argument("--converge", action="store_true",
                    help="search until nothing helps: each field alone, the best join of all teams scored, a climb from it, "
                         "restarts (tools.team_split.converge); --budget is the cap")
    hp.add_argument("--starts", nargs="+", default=None, metavar="FILE", help="converge: more starts, files as --teams takes")
    hp.add_argument("--library", nargs="+", default=None, metavar="FILE",
                    help="converge: team libraries (x.teams.jsonl) of earlier runs of this week and these seeds; a team of an "
                         "older account state is played again before it counts")
    hp.add_argument("--patience", type=int, default=3, metavar="R",
                    help="converge: stop after R restarts in a row without a better split (default 3)")
    hp.add_argument("--field-budget", type=int, default=None, metavar="B",
                    help="converge: battles per field and start in the first phase (default: an equal share of half --budget)")
    hp.add_argument("--artifacts", type=int, nargs="+", default=None, metavar="ID",
                    help="the spare artifacts (default: all owned and unused)")
    hp.add_argument("--seeds", type=int, default=None, metavar="S", help="seeds per evaluation (default 3)")
    hp.add_argument("--seed", type=int, action="append", default=None, metavar="N",
                    help="an explicit seed (repeatable; replaces --seeds)")
    hp.add_argument("--budget", type=int, default=0, metavar="B", help="battles the search may play (default 0: the start only)")
    hp.add_argument("--attempts", type=int, default=10, metavar="N",
                    help="N of best of N: the day's attempts a state is ranked by (default 10)")
    hp.add_argument("--validate", type=int, default=0, metavar="V",
                    help="after the search, play the start and the best on V held-out seeds, outside --budget (default 0)")
    hp.add_argument("--climb", choices=("reach", "rank"), default="reach", help="climbing key (default reach)")
    hp.add_argument("--moves", default=",".join(team_split.KINDS), metavar="LIST",
                    help="move kinds, comma separated: " + ",".join(team_split.KINDS) + " (default all)")
    hp.add_argument("--out", metavar="FILE", default=None, help="result path (default: the results folder)")
    score_pool.add_argument(hp)
    hp.add_argument("--back-test", action="store_true",
                    help="the week rule at each recorded own battle against its group and std level; reads no --acct")
    argv = list(sys.argv[1:] if argv is None else argv)
    rest = []
    if argv[:1] in (["dream-realm"], ["dura"], ["legend-trial"], ["union-campaign"]) and "--" in argv:
        i = argv.index("--")
        argv, rest = argv[:i], argv[i + 1:]
    if argv[:1] == ["dream-hunt"] and "--" in argv:
        ap.error("dream-hunt does not call tools.lineup: no lineup options after --")
    args = ap.parse_args(argv)
    if args.cmd in ("dream-realm", "dura", "legend-trial", "union-campaign", "dream-hunt") and args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    if any(a == "--json" or a.startswith("--json=") for a in rest):
        ap.error("--json after --: the command sets the result path itself")
    if args.cmd == "dream-realm":
        if args.show and args.back_test:
            ap.error("--show and --back-test are exclusive")
        climb_only = [n.replace("_", "-") for n in ("teams", "examples", "examples_file", "bench", "artifacts", "seeds",
                                                    "seed", "budget", "moves", "order", "validate", "out", "workers")
                      if getattr(args, n) is not None]
        if args.search == "enumerate" and climb_only:
            ap.error(f"--{climb_only[0]} goes with --search climb")
        if args.search != "charms" and args.fresh is not None:
            ap.error("--fresh goes with --search charms")
        if args.search == "charms":
            for name in climb_only:
                if name not in ("teams", "seeds", "seed", "out", "workers"):
                    ap.error(f"--{name} is not used with --search charms")
            if args.teams is not None and (args.teams == "examples" or args.teams.startswith(SHARE_PREFIX)):
                ap.error(f"--teams {args.teams}: --search charms takes a file with one team")
            args.fresh = 3 if args.fresh is None else args.fresh
            if args.fresh < 0:
                ap.error("--fresh must be 0 or more")
        args.workers = score_pool.workers_of(ap, args.workers) if args.search != "enumerate" else 1
        if args.search in ("climb", "charms"):
            if rest:
                ap.error(f"{rest[0]}: lineup options after -- are not used with --search {args.search}")
            if args.extra:
                ap.error("--extra goes with --search enumerate")
            try:
                hunt_share_k(args.teams or "")
            except ValueError as e:
                ap.error(str(e))
            if args.examples is not None and args.teams not in (None, "examples"):
                ap.error("--examples goes with --teams examples")
            if args.examples_file is not None and args.teams not in (None, "examples"):
                ap.error("--examples-file goes with --teams examples")
            args.examples = 3 if args.examples is None else args.examples
            if args.examples < 0:
                ap.error("--examples must be 0 or more")
            args.bench = 20 if args.bench is None else args.bench
            args.budget = 0 if args.budget is None else args.budget
            args.validate = 0 if args.validate is None else args.validate
            if args.budget < 0:
                ap.error("--budget must be 0 or more")
            if args.seeds is not None and args.seeds < 1:
                ap.error("--seeds must be 1 or more")
            if args.seed is not None and args.seeds is not None:
                ap.error("--seed and --seeds are exclusive")
            if args.seed is not None and len(set(args.seed)) != len(args.seed):
                ap.error("--seed given twice with the same value: "
                         + ", ".join(str(x) for x in dict.fromkeys(a for a in args.seed if args.seed.count(a) > 1)))
            if args.validate < 0:
                ap.error("--validate must be 0 or more")
            if args.bench < 0:
                ap.error("--bench must be 0 or more")
            args.moves = (args.moves if args.moves is not None else ",".join(team_split.KINDS)).split(",")
            if any(x not in team_split.KINDS for x in args.moves) or len(set(args.moves)) != len(args.moves):
                ap.error(f"--moves: names from {','.join(team_split.KINDS)}, each once")
            if args.out is not None:
                from gamelab.paths import InsideRepoError, ensure_outside_repo
                try:
                    ensure_outside_repo(args.out)
                except InsideRepoError as e:
                    ap.error(str(e))
        try:
            args.date_value = (parse_date(args.date) if args.date is not None
                               else datetime.datetime.now(datetime.timezone.utc).date())
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
        args.when = (day_ts(args.date_value) if args.date is not None
                     else int(datetime.datetime.now(datetime.timezone.utc).timestamp()))
        if args.extra < 0:
            ap.error("--extra must be 0 or more")
        for name in ("boss_group", "level", "std_level"):
            if getattr(args, name) is not None and getattr(args, name) < 1:
                ap.error(f"--{name.replace('_', '-')} must be 1 or more")
        with score_pool.Pool(args.workers) as args.pool:
            return dream_realm(args, rest)
    if args.cmd == "dura":
        try:
            args.date_value = (parse_date(args.date) if args.date is not None
                               else datetime.datetime.now(datetime.timezone.utc).date())
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
        args.when = (day_ts(args.date_value) if args.date is not None
                     else int(datetime.datetime.now(datetime.timezone.utc).timestamp()))
        if not -12 <= args.utc_offset <= 14:
            ap.error("--utc-offset must be -12..14")
        if args.extra is not None and args.extra < 0:
            ap.error("--extra must be 0 or more")
        for name in ("tower", "from_floor", "to_floor"):
            if getattr(args, name) is not None and getattr(args, name) < 1:
                ap.error(f"--{name.replace('_', '-')} must be 1 or more")
        if args.from_floor is not None and args.to_floor is not None and args.from_floor > args.to_floor:
            ap.error(f"--from-floor {args.from_floor} is above --to-floor {args.to_floor}")
        check_carry(ap, args, rest)
        return dura(args, rest)
    if args.cmd == "legend-trial":
        try:
            args.date_value = (parse_date(args.date) if args.date is not None
                               else datetime.datetime.now(datetime.timezone.utc).date())
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
        args.when = (day_ts(args.date_value) if args.date is not None
                     else int(datetime.datetime.now(datetime.timezone.utc).timestamp()))
        if args.extra is not None and args.extra < 0:
            ap.error("--extra must be 0 or more")
        for name in ("tower", "from_floor", "to_floor"):
            if getattr(args, name) is not None and getattr(args, name) < 1:
                ap.error(f"--{name.replace('_', '-')} must be 1 or more")
        if args.from_floor is not None and args.to_floor is not None and args.from_floor > args.to_floor:
            ap.error(f"--from-floor {args.from_floor} is above --to-floor {args.to_floor}")
        if args.report and args.carry:
            ap.error("--report and --carry are exclusive: --report plays nothing")
        if args.report and rest:
            ap.error(f"{rest[0]}: --report plays nothing and takes no lineup options after --")
        check_carry(ap, args, rest)
        return legend_trial(args, rest)
    if args.cmd == "union-campaign":
        try:
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
        if args.stage is not None and args.stage < 1:
            ap.error("--stage must be 1 or more")
        if args.std_level is not None and args.std_level < 1:
            ap.error("--std-level must be 1 or more")
        return union_campaign(args, rest)
    if args.cmd == "dream-hunt":
        if args.show and args.back_test:
            ap.error("--show and --back-test are exclusive")
        try:
            args.when = (day_ts(parse_date(args.date)) if args.date is not None
                         else int(datetime.datetime.now(datetime.timezone.utc).timestamp()))
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
        if args.budget < 0:
            ap.error("--budget must be 0 or more")
        if args.seeds is not None and args.seeds < 1:
            ap.error("--seeds must be 1 or more")
        if args.seed is not None and args.seeds is not None:
            ap.error("--seed and --seeds are exclusive")
        if args.seed is not None and len(set(args.seed)) != len(args.seed):
            ap.error("--seed given twice with the same value: "
                     + ", ".join(str(x) for x in dict.fromkeys(a for a in args.seed if args.seed.count(a) > 1)))
        if args.attempts < 1:
            ap.error("--attempts must be 1 or more")
        try:
            hunt_share_k(args.teams or "")
        except ValueError as e:
            ap.error(str(e))
        if args.validate < 0:
            ap.error("--validate must be 0 or more")
        if args.bench is not None and args.bench < 0:
            ap.error("--bench must be 0 or more")
        if not args.converge and (args.starts or args.library or args.field_budget is not None or args.patience != 3):
            ap.error("--starts, --library, --patience and --field-budget go with --converge")
        if args.patience < 0 or (args.field_budget or 0) < 0:
            ap.error("--patience and --field-budget must be 0 or more")
        if any(s.startswith("share:") for s in args.starts or ()):
            ap.error("--starts takes files; --teams takes share:K")
        args.moves = [x for x in args.moves.split(",")]
        if not args.moves or any(x not in team_split.KINDS for x in args.moves) or len(set(args.moves)) != len(args.moves):
            ap.error(f"--moves: names from {','.join(team_split.KINDS)}, each once")
        with score_pool.Pool(score_pool.workers_of(ap, args.workers)) as args.pool:
            return dream_hunt(args)
    if args.cmd == "rounds":
        rounds(args.captures, ap.error)
        return 0
    if args.cmd == "limits":
        limits_check(args.captures)
        return 0
    if args.cmd == "fetch":
        panels, _ = validate_fetch(ap, args)
        if panels is None:
            return fetch_named(args, *accounts.resolve(ap, args.acct))
        if args.fetch_cmd == "plan":
            return fetch_plan(args, panels)
        name, uid = accounts.resolve(ap, args.acct)
        from gamelab.paths import InsideRepoError
        from tools import mode_smoke, snapshot
        try:
            # both in the main work folder: before the pack is chosen, and a folder inside the repository is refused here
            base = work_dir("modes") / "state"
            rk, sk, cfg, roots = fetch_records.inputs(need_keys=True)
            mode_smoke.use_hotupdate_pack()
            pack = snapshot.open_pack()
        except fetch_records.Missing as e:
            print(f"cannot run, missing: {e}", file=sys.stderr)
            return 1
        except (InsideRepoError, snapshot.PackError) as e:
            print(f"cannot run: {e}", file=sys.stderr)
            return 1
        print(f"pack {pack.number}")
        return accounts.guarded(args.live, name,
                                lambda: fetch(args, rk, sk, cfg, roots, panels, base, pack.pool, uid=uid))
    check(args.dirs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
