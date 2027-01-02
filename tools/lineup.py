"""Find teams that win a campaign stage for one player, by playing the hosted engine on all cores (OPT-5).

    GAMELAB_WORK_DIR=<work folder whose igame/ is the pack the client runs> \\
        python -m tools.lineup <capture streams dir> [...] --stage 8200100 [--extra 5] [--workers 8]

Why: the optimizer (gamelab.sim.optimize) plays one battle at a time and spends most of its budget on the greedy
start over the whole roster. The players who clear a stage use few heroes, so the
pool is the heroes that the stage records deploy (`btrecord.queryBtRecord`, mode 17, any stage) and that the player
owns, every team of five from it is played, and the pool grows by the player's `--extra` strongest other heroes
(by `Hero.gs`) when that is not enough. Exhaustive on a small pool is also simpler than the local search and gives
the same answer every run.

Inputs, all from own-session captures (streams from tools.pcap_streams):
- the player: the newest `cs_common.Dn_User` (login reply): `heroes` is the roster, `stages` the progress;
- the battle template: the newest `stage.startBattleRound` of the same uid (request = the team with its pets in
  slots, reply = the server's BtData with the player-wide parts and buffs). Each team replaces the heroes and the
  hero slots only;
- the stage: `Stage.BattleGroupID` and `Stage.BattleAttrRuleID` from the config.
OPT-17: "newest" is by the server time of the reply (`cs.Dn.svrMs`), whatever the order of the folders on the command
line, and the account is chosen by `--acct` (ENV-2; `--uid` also picks one); a template of another uid is never used. With
`--account newest` (default) the template's player-wide parts come from the login (ACCOUNT_PARTS: equipment,
ep equipment, camp talents, camp pets, magic talents, avatars, the template artifact's level) only when the login's
server time is later than the template's, so an account upgraded after the last battle capture plays as it is now
and a login followed by battles keeps the battle's newer state; MEASURED: rebuilt from the login, each part equals
the server's BtData in 28 of 28 templates. `--account login` / `--account template` force one source. The run prints the account name, the time and
capture of the login and of the template, and where each part came from.

OPT-27: camp pets. The team's own pet units (the camp with the most heroes, at least 3, when the rule's `UseCampPet`
is true: `team_pets`, asked of the engine) are fielded by `_play` through `slot_units`; the engine does not add a pet
that the request lacks. After the hero phase of `--place-search squares`, `--pet-search squares` (default) places the
pet and its subordinate too: a screen of their squares, then local searches over all units and all 13 squares from the
hero phase's result and the `--pet-top` best screened. A placement of n squares leaves the pets on their start squares
(`pet_start`), n + p squares places them; the final score is never below the hero phase's.
The pet stage runs on the whole pool (`search_rounds`, with progress) and only for stages that `--place-when` leaves to
place: under `needed`, a stage whose placed team wins every seed after the hero phase gets no pet search.

OPT-29: a team with no camp pet may put its heroes on the pet start squares (maintainer decision 2026-12-06; the
client's stage formation screen fields the active camp's pet by itself, so a team that has a pet always plays with it
and only teams with no camp pet gain squares). In the hero phase of `--place-search squares`
such a team searches every square of the stage (`open_squares`, `search_squares` `free_of`). OPT-31: a team whose
camp pet is one unit uses only `pet_start[0]`, so its heroes may also use `pet_start[1]`; the others keep the squares
without the pet starts.

OPT-26: `--seed-from records` (with `--place-search squares`) adds the formations of the stages' groups in the history
store (`--seed-max`, tools.lineup_seeds; the store is `GAMELAB_HISTORY_DIR` or the work folder's `history`) as placement
candidates. After phase 2 each candidate is played on its own squares (site `record`), the best `--seed-max` per stage
get a local square search (`record-search`), and the best candidate of each team is merged into the placed rows and the
ranking (`record-team` plays a team the ranking lacks on the template's squares). Under `needed` a stage where a
candidate wins every seed gets no hero or pet search. `none` (default) reads no store and changes nothing.

OPT-82: under `--place-when needed` (the default effort) a stage ends at the first placement that wins every seed and then holds: it plays
up to 10 more battles on seeds of its own (site `confirm`, class `Held`) and wins 8. So the winner is the first found and not the fastest;
`--effort thorough` still looks for the fastest. A full win that does not hold ends nothing; where none holds
the result is that of the whole search, and `unconfirmed` of the stage lists those of the screen and of `lower` that are no row. A placed row
that played them has `confirm`: {wins, seeds}. A team that wins every seed in the ranking still needs no placement and plays none. A `--stage`
run that needs placement first plays the formations of this account that won every seed on lower stages of the line (site `lower`,
`--lower-formations off` for none).

`--ults` says how the battle is driven (passed to `host.run`), i.e. which button the player presses:
- `backstage` (default): sets `isBackstage`, the game's offline stage battle, in which ultimates fire by themselves
  (READ IN CODE: `IsOfflineBattle` turns `tapUlt` off; without it the player's ults need `ops`, the client's taps,
  and a battle with no `ops` plays the heroes with no ults). This is the
  formation screen's auto-battle button: `HandleStartStageBattleBack` -> `BattleAutopilotController:
  GetBattleFormation` -> `StageProxy:ReqBattleBackStage` (READ IN CODE, decompiled hot-update game_module3).
- `auto`: `isBackstage` off and the client's auto-ult button on, the battle played in the client after the Battle
  button.
The in-game
battle speed (1x-4x) is view only; the engine runs without a view.

Phase 1 plays every team on `--phase1-seeds` seeds (default 1: the captured battle's); phase 2 replays the `--top`
best on `--seeds` seeds. Score (OPT-65, gamelab.sim.search_key.Score): wins, then the lower battle time of the won
seeds (the engine's `rounds[].battleMs`), then damage; `--score damage` (or `kills`, `survival`, OPT-76) plays every battle as a win with no time, so
its order is by damage. A team can lose the capture's seed and win
most others (SIM-6), so one
phase-1 seed can drop it before phase 2; `--phase1-seeds 3` plays every team on all three.
The stage's phase buffs: the line's field skill (e.g. skill 152 of caster 4005) is in `BattleField.EffectList`,
which the engine casts itself (docs/sim/rules.md, "Apex stage buffs"). The daily buff (98, or 97 in phase 3) is in
the template's BtData at the level of the capture day, and it rises one a day: `--buff-date` (default `auto`: `now` on Apex lines, no daily
buff on the regular lines 2 and 3, OPT-16: tools.phase_buff) replaces it with the level the client shows on that date (tools.phase_buff: the client's rule and its source);
`template` plays the capture's own, as before OPT-15. The run prints the buff it plays.
`--json PATH` (OPT-15) also saves the run: its inputs (options, the buff, a hash of the template BtData, of the
captures' roster and of the igame pack) and, per stage, the phase-2 ranking, the placed orders with their scores
and the artifact ranking of each, so tools.stage_pngs can draw them later without playing them again.
WEB-14: it says what each team was played on. A ranking row has `slots` (the template's squares for the heroes, their
subordinates, then the pets) and `pets` ([{tid, slot, row}]), as a placed row has; a team from the records that was
ranked on its record's own squares has neither (its placed row does). A stage has `start`: `artifact` ([id, level] of
the template's artifact as played, null for none) and `cells` ({square: [x, y]} of its field).
SIM-23: `--search-order` plays the teams of phase 1 in an order (gamelab.learn.budget), which changes no result; `--search-budget N`
plays only the first N of it. A stage with a budget has `searched`: `played` teams `of` those that fit, the `order`, the
`budget`, whether it was an `audit` (played in full to judge the order), and in `full` why it was played in full when the
store knows too little. Where no team wins every seed the search goes on, N teams at a time, until one does or all are played:
`played` says how far, and a stage played to the end is a complete search with the same result as one without a budget. With `--search-further off`
it stops after N, and such a stage is under `partial`, not under `stages`: no reader of `stages` can take it for a stage that no team wins.
OPT-70: a stage has `left_out` when teams of the pool do not fit its field: `teams` counts those with more units (heroes,
their subordinates and the team's own pets) than the field has squares, none of which was played there, `of` all teams of
the pool, `reason` names the first.
`--what-if SPEC` and `--flip` (OPT-20, tools.what_if): play upgraded roster heroes, and rank the single upgrade steps of a
team.
Phase 3 (OPT-8) searches the slot order of the `--place` best teams of phase 2 (heroes take the template's hero slots
in list order, and the order changes the result, OPT-2), each order scored like phase 2 on the same seeds. Default
`--place-search all`: every order (n!, 120 for five heroes), as battles spread over the workers. `--place-search
swap`: gamelab.sim.optimize.place(), pairwise swaps from the pool order, first improvement; one team is one task, so a
worker runs place() on its own runtime.
Why all orders by default: at the default 3 teams the swap search leaves most workers idle (one per team) and the
slowest team sets the time.
OPT-18, `--place-search squares` (default): the squares are free too. READ IN CODE (hu_game_module1.lua:97326-98236
`ed.BattleMapData`): `InitMapData` loads `Src.Battle.Logic.Map.MapData.<DesignID>_design` (the BattleScene's DesignID,
overridden by the BattleField's), `InitPosData` collects its BATTLE_AREA tiles of type BattleArea_Ourside that are not
in `BattleField.BanHexPos`, sorted by `slotId`, into `desList[i]` / `cellConfig[i]`; the spawn reads `desList[slotId]`
(:80171-80180), so a slot ID is valid from 1 to #desList and a missing one fails. `squares()` asks the host for that
list (`ed.BattleMapData.Create({battleID, battleSceneID}):GetPlayerSlotConfig()`, the field and scene from the
stage's BattleGroup). MEASURED (host, season 108): all 10,825 single-field stages of the config have the same 13 squares,
slots 1-13 (cells y=-12: 1,2,4; y=-13: 3,5,7,9; y=-14: 6,8,10,12; y=-15: 11,13); slot 14 fails in the host and
two heroes on one square both spawn (stacked), so the search forbids duplicates. Camp pets and subordinates take
squares of the same 13, so their squares are reserved. The
squares and their order both matter. Search per team of the `--place` best: (a) screen: every `size`-subset of the free
squares (C(13,5) = 1,287; C(13,6) = 1,716 with a subordinate), the team's heroes in pool order onto the squares sorted front to back, one seed (the
capture's); (b) local search from the `--place-top` best of the screen and from the template's squares: moves are
swapping two heroes' squares or moving one hero to a free square, first improvement in a fixed order, scored on the
phase-2 seeds by the same score, until no move improves or `--place-moves` placements are scored. One start is one
task (a worker runs its search on its own runtime), the screen is one battle a task. The result codes, as the other
phases: `result == 1` is a win (`_rank`), a host error counts as a loss with no damage. Restarts are the
screen's top, never random: the search is deterministic.
A hero's subordinate (hero 84's 5016: the player chooses its square) is one more unit on a
square, placed after the heroes in the screen and the moves, and dropped when its hero is not in the team (the engine
drops an orphan, MEASURED); it is not a pet, and only camp pets reserve squares (`template_team`).
shortcut: the screen assigns heroes to squares in pool order (front squares first), so a subset is scored with one of its
5! orders; the local search then reorders. It can miss a subset that wins only with another order.
Workers are processes, each with its own Lua runtime (the engine is single-threaded); tasks are independent battles.
shortcut: composition is ranked in pool order (phases 1-2) and only then placed; a team that wins only in another
order can be missed before phase 3.
ASSUMED: the template's pets and player-wide parts stay right for another stage of the same line.
Regular lines (OPT-16): lines 2 (regular AFK, rule 4) and 3 (regular Phantimal, rule 9) play like Apex ones. READ IN CODE
(decompiled hu_game_module3.lua:155166-155257 `StageProxy:ReqStageStartBattle`, 153282-153545 `ReqBattleBackStage`, line-
agnostic): the same `stage.startBattleRound` / `battleBackstage`; the BtData differs by `attrRuleID` only, which comes
from the Stage row. MEASURED (season 108 config via the host): `BattleAttrRule` UseCampPet is false for rule 4 and 14,
true for 9 and 15; UsePVEAttr false for 4 and 9, true for 14/15. The engine itself removes the camp pets when UseCampPet
is false (MEASURED with share_image.units_on_field on a rule 4 and a rule 14 stage: same units on field and same
damage with or without pets in slotUnits). The team still
drops the template's camp-pet units when the rule has no UseCampPet, to match the client's request (READ IN CODE
decompiled hu_game_base.lua:50066 `fixCampPetData`, which marks isCampPet), not because that decides the battle. The daily buff follows `--buff-date auto` (tools.phase_buff). One
run does not mix regular lines (2/3) with other lines (the daily buff differs); left and right Apex run together. ASSUMED: what the server sends for a regular-line battle.

Phase 4 (OPT-12): the artifact. A formation also equips one artifact, a team-wide skill: the config calls it a
fairy. READ IN CODE (hot-update game_module1): the formation (`msg.FormationTeam.fairies`, `{uid, fairyID}`) names
it, and the player's `msg.BtPlayerSet.fairies` (`{tid, level, arg}`) in BtData gives its level;
`ed.BattleFieldTeam:_BuildSelfTeam` -> `_GetTeamFairies` (level from `_GetFairyDetail`, then
`ed.CalculateStdFairyLevel`) -> `selfFairiesList`, and `ed.BattleEngine:_CreateSelfBattleCommander` makes one
`ed.BattleCommanderUnit` per entry, whose skill is `FairySkill[fairyID][level].SkillID` (`_GetSkillId`). The
template carries both parts, so phases 1-3 play every team with the template's artifact at its level. Phase 4
replays the placed teams (best order each) with each candidate artifact on the same seeds: by default the owned
ones (`Dn_User.fairies`, `{tid, level}`) of the template artifact's `Fairy.SeasonType`, since the formation offers
only the client season's artifacts (READ IN CODE, game_module6: `ed.FairyUtil.CheckSeasonTypeIsValid` compares
`Fairy.SeasonType` with `ed.getClientSeasonType()`; ASSUMED: the template artifact is of the client season), or
`--artifacts`. ASSUMED: `arg` 0 for a swapped-in artifact (the template's is 0) and no player-wide buff in the
template depends on the artifact.
shortcut: the slot order is searched with the template's artifact only; another artifact may favour another order.
"""
import argparse
import contextlib
import functools
import hashlib
import io
import itertools
import json
import math
import os
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import hotfix, luajit  # noqa: E402
from gamelab.framing import Framing  # noqa: E402
from gamelab.learn import budget  # noqa: E402
from gamelab.server import codec  # noqa: E402
from gamelab.sim import search_key  # noqa: E402
from gamelab.sim.search_key import Score  # noqa: E402
from tools import confirm, history, run_cost, what_if  # noqa: E402

PUSH = 0x06


def _messages(stream, pool, key, type_name):
    from google.protobuf import message_factory
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName(type_name))
    push = message_factory.GetMessageClass(pool.FindMessageTypeByName("push.Push"))
    try:
        frames = Framing("len:u32be").feed(Path(stream).read_bytes())
    except ValueError:
        return
    for _, body in frames:
        try:
            flag, _, data = codec.open_body(body, key)
            yield (push if type_name == "cs.Dn" and flag & PUSH == PUSH else cls).FromString(data)
        except Exception:  # not a gate frame of this direction (other hosts in the same capture)
            continue


def _down(desc, type_name, _plans={}):
    """{number of a field of `desc` that can lead to a message of `type_name`: whether it is repeated}, from the schemas."""
    plan = _plans.get((desc, type_name))
    if plan is None:
        from tools.replay_battles import can_hold, message_fields
        plan = _plans[(desc, type_name)] = {
            f.number: f.label == f.LABEL_REPEATED for f in message_fields(desc)
            if can_hold(f.message_type, type_name, lambda d: d.full_name == type_name)}
    return plan


def _find(m, type_name):
    desc = m.DESCRIPTOR
    if desc.full_name == type_name:
        yield m
        return
    down = _down(desc, type_name)
    if not down:
        return
    for f, v in m.ListFields():
        repeated = down.get(f.number)
        if repeated is None:
            continue
        for x in (v if repeated else [v]):
            yield from _find(x, type_name)


def scan_captures(dirs, pool, key):
    """Every login reply and battle template of `dirs`, with the server's time of the reply (`cs.Dn.svrMs`, ms):
    ([(ms, n, dir, Dn_User)], [(ms, n, dir, uid, startBattleRound request, reply BtData)], Counter of heroes
    deployed in stage records). `n` is the read order, the tie-break when two replies carry the same time. A login
    is a `cs_common.Dn_User` with heroes in a reply (push frames and partial updates are not account state)."""
    from tools.replay_battles import find_battles
    logins, templates, n = [], [], 0
    deployed, seen = Counter(), set()
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            up = dn.with_name(dn.name.replace("_dn", "_up"))
            ups = {}
            for m in _messages(up, pool, key, "cs.Up"):
                if m.WhichOneof("req") == "stage" and m.stage.WhichOneof("body") == "startBattleRound":
                    ups[m.cliSeq] = m.stage.startBattleRound
            for m in _messages(dn, pool, key, "cs.Dn"):
                n += 1
                reply = m.DESCRIPTOR.full_name == "cs.Dn"
                for u in (_find(m, "cs_common.Dn_User") if reply else ()):
                    if len(u.heroes):
                        logins.append((m.svrMs, n, str(d), u))
                if (reply and m.WhichOneof("reply") == "stage"
                        and m.stage.WhichOneof("body") == "startBattleRound" and m.cliSeq in ups):
                    data = m.stage.startBattleRound.roundData
                    uid = data.self.players[0].uid if len(data.self.players) else None
                    templates.append((m.svrMs, n, str(d), uid, ups[m.cliSeq], data))
                for path, data, out in find_battles(m):
                    k = data.SerializeToString()
                    if "btrecord" not in path or data.mode != 17 or k in seen:
                        continue
                    seen.add(k)
                    deployed.update({u.unitKey.player.hid for r in out.rounds for u in r.Input.self.slotUnits
                                     if u.unitKey.WhichOneof("body") == "player"})
    return logins, templates, deployed


def choose(logins, templates, uid=None):
    """(login, template, note) of scan_captures rows: the newest login of `uid` and the newest template of that uid, by
    the reply's server time, not by the order of the folders on the command line (OPT-17: `captures/streams/*` sorts
    by name). Default uid: the newest login's if it has a template, else the uid of the newest login that has one
    (a login-only capture of a second account must not stop the run); the note says which was chosen and lists the
    other uids with their newest login times, so `--uid` is found. A template of another uid is never taken.
    `template` is None when that uid has none (only when
    no uid has one, or `uid` was given); raises ValueError when there is no login (of `uid`). Rows without a server
    time (svrMs 0) rank oldest: a warning on stderr names their folders."""
    newest = lambda rows: max(rows, key=lambda r: (r[0], r[1]))  # noqa: E731
    if not logins:
        raise ValueError("no login reply (Dn_User) in the captures")
    uids = sorted({r[3].uid for r in logins} | {r[3] for r in templates if r[3] is not None})
    with_tpl = {r[3] for r in templates}
    if uid is None:
        ranked = sorted(logins, key=lambda r: (r[0], r[1]), reverse=True)
        pick = next((r for r in ranked if r[3].uid in with_tpl), ranked[0])
        uid = pick[3].uid
    mine = [r for r in logins if r[3].uid == uid]
    if not mine:
        raise ValueError(f"no login of uid {uid} in the captures (uids seen: {uids})")
    tpls = [r for r in templates if r[3] == uid]
    other = len(templates) - len(tpls)
    note = f"uid {uid}"
    if len(uids) > 1:
        seen = ", ".join(f"{u} (login {ms_text(max((r[0] for r in logins if r[3].uid == u), default=0))})"
                         if any(r[3].uid == u for r in logins) else f"{u} (no login)" for u in uids)
        note += f" (uids seen: {seen}; --uid picks another)"
    if other:
        note += f"; {other} templates of other uids not used"
    untimed = sorted({Path(r[2]).name for r in mine + tpls if not r[0]})
    if untimed:
        print(f"warning: replies without a server time (svrMs 0) in {untimed}: they rank oldest, so the newest"
              f" login and template may not be the newest in fact", file=sys.stderr)
    return newest(mine), (newest(tpls) if tpls else None), note




def is_offline_run(folder):
    """True when a stream file name of `folder` (`NNN_<src>-<dst>_dn.bin`) carries a loopback server: a run against
    the offline server (`gamelab.server`), whose login is synthetic, not the maintainer's account."""
    from gamelab.client.transport import LOOPBACK  # the hosts TcpTransport treats as the offline server
    for f in Path(folder).glob("*_dn.bin"):
        name = f.name.partition("_")[2].rpartition("_")[0]
        # each endpoint is `<host>.<port>`: compare the parsed host exactly (an IPv6 address may end in "::1b")
        if any(end.rpartition(".")[0] in LOOPBACK for end in name.split("-")):
            return True
    return False


def account_folders(dirs, account_from="auto"):
    """The folders read for login replies only (OPT-36), beside the captures `dirs`: `auto` = the folders under
    `<base>/records/sessions/` and `<base>/modes/state/` of each `<base>/captures/streams/<name>` (the live fetch,
    OPT-30, writes every frame of its session there, the login reply included; tools.records finds sessions the same
    way), minus offline-server runs; `none` = no folder; a list = those folders (an offline-server run, a missing
    folder, or `auto`/`none` mixed with a folder is a ValueError)."""
    if isinstance(account_from, str):
        account_from = [account_from]
    kinds = {a for a in account_from if a in ("auto", "none")}
    if kinds and len(account_from) > 1:
        raise ValueError(f"--account-from {' '.join(account_from)}: auto and none stand alone, they are not mixed"
                         " with a folder or each other")
    if kinds == {"none"}:
        return []
    have = {str(Path(d).resolve()) for d in dirs}
    if kinds == {"auto"}:
        bases = []
        for d in map(Path, dirs):
            if d.parent.name == "streams" and d.parent.parent.name == "captures" and d.parents[2] not in bases:
                bases.append(d.parents[2])
        out = []
        for b in bases:
            for sub in (b / "records" / "sessions", b / "modes" / "state"):
                if sub.is_dir():
                    out += [p for p in sorted(sub.iterdir())
                            if p.is_dir() and str(p.resolve()) not in have and not is_offline_run(p)]
        return out
    out = []
    for a in account_from:
        if not Path(a).is_dir():
            raise ValueError(f"--account-from {a}: not a folder")
        if is_offline_run(a):
            raise ValueError(f"--account-from {a}: an offline-server run (loopback), not the account's own session")
        out.append(Path(a))
    return out


def check_account_from(values):
    """Validate `--account-from` values at argument parsing (OPT-36): raises ValueError with its own message; the
    folder list is account_folders' (it raises the same errors, with captures not needed for explicit folders)."""
    if values:
        account_folders([], values)


def resolve_account_folders(dirs, account_from="auto"):
    """The account folders of one run as the explicit `--account-from` list (folders, or ["none"]), resolved once:
    a stage_pngs run hands it to its lineup children and its drawings, so a fetch finishing mid-run cannot switch the
    login the result key was made for."""
    return [str(f) for f in account_folders(dirs, account_from)] or ["none"]


def read_account(dirs, pool, key, uid=None, account_from="auto", acct=None, table=None):
    """{"user", "user_ms", "user_dir", "up", "data", "template_ms", "template_dir", "uid", "deployed", "note", "name"}
    from the captures (choose); `up`/`data` None when the account has no template. The account folders
    (account_folders) add their login replies to the ones `choose` ranks, nothing else: their battle templates and
    btrecord heroes are dropped, so `deployed` and the template are the captures'. ENV-2: the account is chosen by
    `acct` (a registered name) or `uid`; with neither, the one uid in the folders read, and two refuse
    (`gamelab.accounts.pick`) with the refusal between scan and choose. `name` is the registered name or None; `note`
    never holds a uid. Raises `AccountError` (a ValueError): a refusal, an unknown name, no login of the account."""
    from gamelab import accounts as registry
    table = registry.load() if table is None else table
    extra = account_folders(dirs, account_from)
    logins, templates, deployed = scan_captures(dirs, pool, key)
    if extra:
        # n continues after the captures' read order: equal server times rank the account folder newer
        n0 = max([r[1] for r in logins + templates], default=0)
        logins += [(ms, n0 + n, d, u) for ms, n, d, u in scan_captures(extra, pool, key)[0]]
    if not logins:
        raise registry.AccountError("no login reply (Dn_User) in the captures")
    chosen = registry.pick(table, sorted({r[3].uid for r in logins}), acct, uid)
    if not any(r[3].uid == chosen for r in logins):
        raise registry.AccountError(f"no login of {'account ' + acct if acct else 'the chosen uid'} in the captures")
    login, tpl, _ = choose(logins, templates, chosen)
    other = sum(1 for r in templates if r[3] != chosen)
    note = f"account {registry.label(table, chosen)}"
    if other:
        note += f"; {other} templates of other accounts not used"
    out = {"user": login[3], "user_ms": login[0], "user_dir": login[2], "uid": login[3].uid, "deployed": deployed,
           "note": note, "up": None, "data": None, "template_ms": None, "template_dir": None,
           "name": registry.name_of(table, chosen)}
    if extra:
        kind = "fetch session" if login[2] in {str(e) for e in extra} else "capture"
        out["note"] += f"; login from a {kind}"
    if tpl:
        out.update(up=tpl[4], data=tpl[5], template_ms=tpl[0], template_dir=tpl[2])
    return out


# BtPlayerSet part -> its Dn_User source (OPT-17). MEASURED: rebuilt from the login before each battle, every part
# matched the server's BtData byte for byte in 28 of 28 templates. The client
# builds no BtPlayerSet from user data (the server does; the only builders, hu_game_module1.lua ed.RunBattleSimulator
# and GenerateBattleInputDataByInputData, take their input's values), so the map is the proto types checked against
# the data (docs/sim/optimizer.md, "Account state").
ACCOUNT_PARTS = {
    "uid": "uid",
    "curAvatarSet": "avatar (gender; avatars of the slotSets entry of curSlotID)",
    "jobEquips": "jobEquips",
    "epJobEquips": "epEquip.jobEquips",
    "campTalents": "campTalent.campTalents (ASSUMED for a non-empty list)",
    "campPets": "campPet.campPets",
    "magicTalents": "magicTalent.talents",
    "fairies": "fairies (the level of the template's artifact)",
}
# parts that stay the template's, and why
TEMPLATE_PARTS = {
    "heroes": "per team from Dn_User.heroes (28 of 28 templates byte-identical)",
    "buffs": "the daily buff: tools.phase_buff",
    "isLeader": "not account state",
    "duelArtifacts": "no Dn_User source",
    "fixLevelUp": "map-object battles only (READ IN CODE hu_game_module3.lua:214191-214216 isNeedFixLevelByMonster;"
                  " 0 in every template)",
}


class NoTemplate(ValueError):
    """The account has no stage template: the captures hold a login of it and no own `stage.startBattleRound`
    (`read_account`'s `data` is None). A ValueError, so a caller's `except ValueError` still catches it (OPT-65)."""


def refresh_account(data, user):
    """(copy of BtData `data` whose player-wide parts (ACCOUNT_PARTS) of `self.players[0]` come from Dn_User `user`,
    {part: "changed" | "same" | "template (<why>)"}). The rest stays the template's (TEMPLATE_PARTS). Raises
    NoTemplate when `data` is None."""
    if data is None:
        raise NoTemplate("no stage.startBattleRound in the captures")
    d = type(data).FromString(data.SerializeToString())
    p = d.self.players[0]
    status = {}

    def put(name, values):
        field = getattr(p, name)
        old = [x.SerializeToString() for x in field]
        del field[:]
        field.extend(values)
        status[name] = "same" if old == [x.SerializeToString() for x in field] else "changed"

    status["uid"] = "same" if p.uid == user.uid else "changed"
    p.uid = user.uid
    a = user.avatar
    slot = next((s for s in a.slotSets if s.slotID == a.curSlotID), None)
    if slot is None:
        status["curAvatarSet"] = f"template (no avatar slot set {a.curSlotID} in the login)"
    else:
        old = p.curAvatarSet.SerializeToString()
        p.curAvatarSet.gender = a.gender
        del p.curAvatarSet.curAvatars[:]
        p.curAvatarSet.curAvatars.extend(slot.avatars)
        status["curAvatarSet"] = "same" if old == p.curAvatarSet.SerializeToString() else "changed"
    put("jobEquips", user.jobEquips)
    put("epJobEquips", user.epEquip.jobEquips)
    put("campTalents", user.campTalent.campTalents)
    put("campPets", user.campPet.campPets)
    put("magicTalents", user.magicTalent.talents)
    owned = {f.tid: f.level for f in user.fairies}
    missing = [f.tid for f in p.fairies if f.tid not in owned]
    if missing:
        status["fairies"] = f"template (artifact {missing} not in the login's fairies)"
    else:
        old = [(f.tid, f.level) for f in p.fairies]
        for f in p.fairies:
            f.level = owned[f.tid]
        status["fairies"] = "same" if old == [(f.tid, f.level) for f in p.fairies] else "changed"
    return d, status


def play_account(acc, mode="newest"):
    """(BtData to play, {part: source}) from read_account's `acc` (with a template). `mode`: "newest" (default) takes
    the player-wide parts from the login only when its server time is later than the template's (the template, a
    battle reply, is then the server's newer state); "login" always, "template" never. Raises NoTemplate when the
    account has no template (`acc["data"]` None), whatever the mode."""
    if acc["data"] is None:
        raise NoTemplate(f"no stage.startBattleRound of {acc['note']} in the captures")
    if mode == "login" or (mode == "newest" and (acc["user_ms"] or 0) > (acc["template_ms"] or 0)):
        return refresh_account(acc["data"], acc["user"])
    why = {"template": "--account template", "newest": "template newer than login"}.get(mode, mode)
    return acc["data"], {k: f"template ({why})" for k in ACCOUNT_PARTS}


def battle_profile(data, mode, std_level):
    """A copy of BtData `data` (a stage template) as a mode battle's BtData: `mode` and `stdLvID` set, `influenceID` 0 and
    the player's `buffs` empty, nothing else changed (OPT-32). MEASURED (7 of 7 mode battles): a Dream
    Realm (14), Dura's Trials (73) and Legend Trial (20) BtData equals the same capture's stage template in those
    four fields; the heroes equal the login roster. The input is not changed."""
    d = type(data).FromString(data.SerializeToString())
    d.mode, d.stdLvID, d.influenceID = mode, std_level, 0
    del d.self.players[0].buffs[:]
    return d


def account_state(data):
    """A hash of the player-wide parts of `data` (everything of its first player but the heroes and the buffs)."""
    p = type(data.self.players[0])()
    p.CopyFrom(data.self.players[0])
    del p.heroes[:]
    del p.buffs[:]  # the daily buff is keyed on its own
    return hashlib.sha256(p.SerializeToString(deterministic=True)).hexdigest()[:16]


def account_info(acc, status, data):
    """The account state a run plays, for its output, its --json and tools.stage_pngs's key: uid, the server times
    (ms) of the login and the template, where each part came from, and a hash of the player-wide parts played."""
    return {"uid": acc["uid"], "login_ms": acc["user_ms"], "login_capture": Path(acc["user_dir"]).name,
            "template_ms": acc["template_ms"], "template_capture": Path(acc["template_dir"]).name,
            "parts": dict(sorted(status.items())),
            "state": account_state(data)}


def print_account(account, note=""):
    """The run output's lines on the account played (account_info; `note` from choose)."""
    print(f"{note or 'account unknown'}; login {ms_text(account['login_ms'])}"
          f" ({account['login_capture']}),"
          f" template {ms_text(account['template_ms'])} ({account['template_capture']})")
    src = {}
    for part, how in account["parts"].items():
        src.setdefault("login" if how in ("same", "changed") else how, []).append(
            part + ("*" if how == "changed" else ""))
    for how, names in src.items():
        print(f"  parts from {how}: {', '.join(names)}"
              + (" (* = differs from the template)" if how == "login" else ""))
    print(f"  heroes from the login (per team); template's own: {', '.join(p for p in TEMPLATE_PARTS if p != 'heroes')}"
          f" (daily buff: below)")


def ms_text(ms):
    """Server time (ms) as UTC text."""
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if ms else "no time"


def template_hash(data):
    """Short hash of the template BtData as captured (before any buff replacement)."""
    return hashlib.sha256(data.SerializeToString()).hexdigest()[:16]


def captures_digest(user, template, deployed):
    """Short hash of what the pool and the roster come from: the player's heroes and artifacts, the template and
    the heroes the stage records deploy. Any of them changing can change the result."""
    h = hashlib.sha256()
    for m in sorted([x.SerializeToString() for x in user.heroes]) + sorted(x.SerializeToString() for x in user.fairies):
        h.update(m)
    h.update(template[0].SerializeToString() + template[1].SerializeToString())
    h.update(json.dumps(sorted(deployed.items())).encode())
    return h.hexdigest()[:16]


def pack_hash():
    """Short hash of what the engine plays: the decoded pack's manifest (tools.decode_pkg writes it), with the pack's
    startup hotfix file when it has one (gamelab.hotfix); '' without a manifest."""
    from gamelab.paths import work_dir
    return hotfix.pack_hash(work_dir())


def hero_pool(deployed, roster_gs, extra, pool=None):
    """Heroes the stage records deploy that the player owns, most used first, then the `extra` strongest others.
    `--pool`: exactly those heroes, in that order (the caller has checked them against the roster)."""
    if pool:
        return list(pool)
    pool = [h for h, _ in sorted(deployed.items(), key=lambda x: (-x[1], x[0])) if h in roster_gs]
    rest = sorted((h for h in roster_gs if h not in pool), key=lambda h: (-roster_gs[h], h))
    return pool + rest[:extra]


def hire_list(text):
    """The value of `--ended-hires`: `none`, or hero ids, sorted and each once. ValueError for anything else."""
    return text if text == "none" else ",".join(map(str, sorted({int(x) for x in text.split(",")})))


def unknown_hires(user, given):
    """The line that counts the heroes of `given` (`--ended-hires`) that are not on the roster, or None. They are no error: `tools.push climb`
    passes every hire that has ended, also of a hero that the account no longer holds. It names none, because the climb hides them."""
    gone = {int(h) for h in (given or "none").split(",") if h != "none"} - {h.tid for h in getattr(user, "heroes", ())}
    return f"--ended-hires: {len(gone)} not on the roster of this account, so left out" if gone else None


def ended_hires(user, buff_date, lua, given=None):
    """[hero id] of the roster whose hire has ended: those of `given` (`--ended-hires`, as `hire_list`), which the caller has judged,
    else those that ended by the date of the run (`--buff-date`), by the rule that `tools.push climb` uses too
    (`accounts.expired_hires`). A date counts from its 00:00 UTC, as in tools.modes; `template` names none and is now."""
    from tools import accounts, phase_buff
    if given is not None:
        return sorted({int(h) for h in given.split(",") if h != "none"} & {h.tid for h in getattr(user, "heroes", ())})
    when = phase_buff.split_auto(buff_date)[1]
    now = phase_buff.parse_when("now" if when == "template" else when)
    if "-" in when:
        now -= now % accounts.HIRE_DAY_SECONDS
    if not len(getattr(getattr(user, "voidRent", None), "heroes", ())):
        return []
    return sorted(set(accounts.expired_hires(user, now, accounts.hire_days(lua))) & {h.tid for h in user.heroes})


# ---- worker side: one Lua runtime per process ----
_W = {}


def use_camp_pet(lua, rule):
    """BattleAttrRule.UseCampPet of `rule` as a bool (READ IN CODE: the config via ed.lookupBattleConfig; MEASURED,
    season 108: false for rules 4 and 14, true for 9 and 15)."""
    return bool(lua.eval("function(r) return ed.lookupBattleConfig('BattleAttrRule', 'UseCampPet', r) end")(rule))


def stage_kind(line, pets):
    """(regular line?, the rule's UseCampPet): what decides the daily buff and the pet units of a stage (OPT-16)."""
    from tools import phase_buff
    return line in phase_buff.REGULAR_LINES, bool(pets)


def mixed_kinds(kinds):
    """None when every stage of `kinds` ({stage: stage_kind}) is a regular line or none is, else the message that stops
    the run: the daily buff differs. UseCampPet may differ: the engine removes camp pets itself when it is false."""
    if len({k[0] for k in kinds.values()}) <= 1:
        return None
    return (f"stages need different handling (stage: (regular line, UseCampPet)) {dict(kinds)}: regular and other"
            f" lines get a different daily buff; run them separately")


def team_pets(lua, heroes, rule, subs=()):
    """The camp-pet unit tids the engine plays for a team: () , (pet,) or (pet, subordinate). READ IN CODE
    (hu_game_base.lua:49353-49367 `ed.getCampPetActive(unit tids, rule)` -> `getCampTalentActive` :49369-49498, the camp
    with most heroes, at least BattleAttrRule.CampRuleNum or 3, ties the lower camp; the pet is
    `ed.getUnitIDByCampPetID(camp)` :49596-49613, its subordinate the CampPet row's CampPetSubUnitID when not 0;
    fixCampPetData :49696-50066 plays them only when the rule's UseCampPet). `heroes` and `subs` (hero subordinate
    unit tids; they count like the heroes in the engine's own call, ASSUMED: tids passed are heroes plus subs)."""
    if not use_camp_pet(lua, rule):
        return ()
    camp = lua.eval("""function(rule, ...)
      for _, n in ipairs({'Unit', 'UnitTag', 'CampPet'}) do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      return ed.getCampPetActive({...}, rule)
    end""")(rule, *heroes, *subs)
    if camp is None:
        return ()
    pet, sub = lua.eval("""function(camp)
      local pet = ed.getUnitIDByCampPetID(camp)
      local sub = 0
      for _, r in pairs(ed.getDataTable('CampPet') or {}) do
        if r.Camp == camp then sub = r.CampPetSubUnitID or 0 break end
      end
      return pet, sub
    end""")(camp)
    if pet is None:
        return ()
    return (int(pet), int(sub)) if sub else (int(pet),)


def template_team(tpl_self, pets):
    """The team template of `_play` from the template's `self` (host.lua_shape): the hero slots, and the template's
    camp-pet units (unitKey.campPet) only when `pets` (the rule's UseCampPet). Dropping them when it is false matches
    the client's request (fixCampPetData); the engine removes them itself (OPT-16). OPT-18: a subordinate of a player
    hero (hero 84's 5016: unitKey.subordinate.superior.player.hid; the player picks its
    square) is not a pet: `subs` {superior hero ID: [its units]} (OPT-58: a hero can
    have several, hero 90's 5021 and 5027; in `slotUnits` order, a second unit of the same tid dropped). It is played
    only when its hero is in the team (the engine drops an orphan, MEASURED) and is placed like a hero (`team_units`); only
    the pet start squares `pet_start` reserve squares; the pet units themselves come from the engine's rule
    (`team_pets`, `slot_units`; OPT-27)."""
    def superior(u):
        k = u["unitKey"].get("subordinate")
        return k["superior"]["player"]["hid"] if k and "player" in k.get("superior", {}) else None

    def of_pet(u):  # a subordinate of a camp pet (5078 under pet 5120) goes with the pets
        k = u["unitKey"].get("subordinate")
        return bool(k) and "campPet" in k.get("superior", {})
    units = tpl_self["slotUnits"]
    uids = [u["unitKey"]["player"].get("uid") for u in units if "player" in u["unitKey"]]
    pet_start = None
    if pets:  # OPT-27: (pet square, subordinate square); a missing unit takes the highest free square (ASSUMED)
        have = {u["slotID"] for u in units}
        free = [s for s in range(13, 0, -1) if s not in have]
        pet = next((u["slotID"] for u in units if "campPet" in u["unitKey"]), None)
        sub = next((u["slotID"] for u in units if of_pet(u)), None)
        if pet is None:
            pet = free.pop(0)
        if sub is None:
            sub = free.pop(0)
        pet_start = (pet, sub)
    subs = {}
    for u in units:
        h = superior(u)
        if h is not None and all(x["unitKey"]["subordinate"]["tid"] != u["unitKey"]["subordinate"]["tid"]
                                 for x in subs.get(h, ())):
            subs.setdefault(h, []).append(u)
    return {"self": tpl_self, "uid": uids[0] if uids else None, "pet_start": pet_start,
            "hero_slots": [u["slotID"] for u in units if "player" in u["unitKey"]],
            "subs": subs}


def subordinate_tids(lua):
    """A function `hero -> tuple of int`: every entry of `Unit.SubordinateID` of the hero in config order, `()` for none
    (OPT-58). The Lua side returns the ids joined by commas (an empty string for none)."""
    look = lua.eval("""function(h)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Unit') end)
      local v = ed.lookupBattleConfig('Unit', 'SubordinateID', h)
      local out = {}
      for _, x in ipairs(v or {}) do out[#out + 1] = tostring(math.tointeger(x) or x) end
      return table.concat(out, ',')
    end""")
    return lambda h: tuple(int(x) for x in str(look(h) or "").split(",") if x)


def sub_units(tpl, heroes):
    """[(hero, unit)]: every subordinate unit in `tpl["subs"]` ({hero: [unit, ...]}) of the heroes of `heroes`, in team
    order and each hero's list order (OPT-58)."""
    return [(h, u) for h in heroes for u in tpl["subs"].get(h, ())]


def sub_tids(tpl, heroes):
    """The tids of the units `sub_units` gives (OPT-58)."""
    return [u["unitKey"]["subordinate"]["tid"] for _, u in sub_units(tpl, heroes)]


def add_config_subs(tpl, lua, heroes):
    """Give every hero of `heroes` one subordinate unit per `Unit.SubordinateID` entry in `tpl["subs"]` (OPT-18,
    OPT-58). The template holds only the subordinates its own team had (hero 84's 5016 only in the template that
    fielded 84), so another template gave 84 no unit and the engine put 5016 on an empty square next to 84 (READ IN CODE
    hu_game_module1.lua:80470-80480 GetEmptySlotId with GetSubordinateRecommendSlot :136988-137100; the client's own
    placement of a hero's subordinates :82357-82648): unoptimised. The hero's list becomes one unit per config tid in
    config order (MEASURED: 84 -> [5016], 90 -> [5021, 5027], the other heroes of the pool -> []): the template's unit
    when it has that tid (same object, same square), else a new unit that copies the template's structure
    (unitKey.subordinate {uid, tid, superior.player {uid, hid}}); then the template's units whose tid the config does
    not list. shortcut: a new unit's default square is the lowest of 1-13 that no hero, pet start square or subordinate
    of the template holds (only the start of the local search and the template check use it; ASSUMED). No free square
    raises ValueError. Mutates `tpl`; returns the heroes that got a new unit."""
    uids = [u["unitKey"]["player"]["uid"] for u in tpl["self"]["slotUnits"] if "player" in u["unitKey"]]
    if not uids:
        return []
    uid = uids[0]
    taken = set(tpl["hero_slots"]) | set(tpl["pet_start"] or ()) | {u["slotID"] for us in tpl["subs"].values() for u in us}
    got = []
    look = subordinate_tids(lua)
    for h in heroes:
        want = list(dict.fromkeys(look(h)))
        if not want:
            continue
        have = tpl["subs"].get(h, [])
        by_tid = {}
        for u in have:
            by_tid.setdefault(u["unitKey"]["subordinate"]["tid"], u)
        units, added = [], False
        for tid in want:
            if tid in by_tid:
                units.append(by_tid[tid])
                continue
            slot = next((s for s in range(1, 14) if s not in taken), None)
            if slot is None:
                raise ValueError(f"no free square of 1-13 for the subordinate {tid} of hero {h}")
            taken.add(slot)
            units.append({"slotID": slot, "unitKey": {"subordinate": {
                "uid": uid, "tid": int(tid), "superior": {"player": {"uid": uid, "hid": h}}}}})
            added = True
        units += [u for u in have if u["unitKey"]["subordinate"]["tid"] not in want]
        if added or units != have:
            tpl["subs"][h] = units
        if added:
            got.append(h)
    return got


def clear_npc_squares(tpl, squares):
    """Move the template's units off the squares of the field's NPCs (OPT-47 step 9d); mutates `tpl` and returns the
    moves, a list of (what, old square, new square) in the order hero slots, pet start squares, subordinates. A hero
    slot, pet start square or subordinate unit on a square of `squares` goes to the lowest square of 1-13 that no hero
    slot, pet start square, subordinate or NPC holds; a unit off them stays, and with no NPC square the template is
    equal. A moved subordinate is a new dict (the template's own unit is shared with its source). No free square
    raises ValueError. shortcut: the client asks `GetEmptySlotId` for a unit's default square (hu_game_common2
    240226-240240, body in hu_game_module1); the lowest free square stands in for it, and only a default
    square (the start of a search, the `--team` default) uses it. ASSUMED."""
    npc = set(squares)
    if not npc:
        return []
    taken = (set(tpl["hero_slots"]) | set(tpl["pet_start"] or ()) | {u["slotID"] for us in tpl["subs"].values() for u in us}
             | npc)
    moves = []

    def to_free(what, old):
        new = next((q for q in range(1, 14) if q not in taken), None)
        if new is None:
            raise ValueError(f"no free square of 1-13 for the {what} on square {old}, an NPC's square")
        taken.add(new)
        moves.append((what, old, new))
        return new
    tpl["hero_slots"] = [to_free("hero slot", q) if q in npc else q for q in tpl["hero_slots"]]
    if tpl["pet_start"]:
        tpl["pet_start"] = tuple(to_free("pet start square", q) if q in npc else q for q in tpl["pet_start"])
    for h, us in list(tpl["subs"].items()):
        if any(u["slotID"] in npc for u in us):
            tpl["subs"][h] = [dict(u, slotID=to_free(f"subordinate {u['unitKey']['subordinate']['tid']}", u["slotID"]))
                              if u["slotID"] in npc else u for u in us]
    return moves


def fit_to_field(tpl, lua, group, cells, npc=(), field=1):
    """(template, moves) for BattleGroup `group`'s field. The template is a stage battle's team and stage fields have 13
    squares, but a field has the squares of its own map, numbered from 1 without a gap (`cells`, `group_cells`), and it
    can have fewer. With every unit on a square of the field the template itself comes back, nothing is asked and nothing
    moves. Else a copy comes back (`tpl` is not changed; `self` and `subs` are shared) with the hero slots, then the pet
    start squares, each on its own square or the nearest free one, after the squares `npc`; `moves` lists them as
    `clear_npc_squares` does. Its key `near` holds, per wanted square of the field (index 0 unused), the squares nearest
    first: `default_slots` puts the subordinates of the team it is asked for on them, and of no other hero.
    The order is the game's own function's, `BattleMapData:GetEmptySlotId(camp, the squares taken so far, the wanted
    one)`: that square, else, from the last square when the wanted one is beyond it, the nearest free one (READ IN CODE
    hu_game_module1 98280-98356). The client uses it for a formation from another field (hu_game_common1 361504-361582
    `FixSlotByFormation`, hu_game_common2 209936-210156 `ConvertFormationSlot`). ASSUMED: that it gives the start of a
    player's own team. `FixSlotByFormation` asks for the enemy camp and `ConvertFormationSlot` mirrors the number
    (n - slot + 1); here the player camp is asked and nothing is mirrored. The player's prepare screen opens empty
    (hu_game_common2 236097-236152) and lets the player choose any square."""
    n = len(cells)
    subs = [u["slotID"] for us in tpl["subs"].values() for u in us]
    if max([*tpl["hero_slots"], *(tpl["pet_start"] or ()), *subs], default=0) <= n:
        return tpl, []
    order = lua.eval("""function(group, field, npc, n)
      local L = ed.lookupBattleConfig
      local f = L('BattleGroup', 'FieldIDs', group)[field]
      local md = ed.BattleMapData.Create({battleID = f, battleSceneID = L('BattleField', 'BattleSceneID', f)})
      local out = {}
      for want = 1, n do
        local used, got = {}, {}
        for q in string.gmatch(npc, '%d+') do used[#used + 1] = math.tointeger(tonumber(q)) end
        for _ = 1, n do
          local q = md:GetEmptySlotId(ed.BattleCamp.player, used, want)
          if not q then break end
          used[#used + 1], got[#got + 1] = q, math.tointeger(q)
        end
        out[want] = table.concat(got, ',')
      end
      return table.concat(out, ';')
    end""")(group, field, ",".join(map(str, sorted(npc))), n)
    near = [[]] + [[int(q) for q in x.split(",") if q] for x in str(order).split(";")]
    taken, moves = set(), []

    def fit(what, old):
        new = nearest_free(near, taken, old, what)
        taken.add(new)
        if new != old:
            moves.append((what, old, new))
        return new
    out = dict(tpl, near=near, hero_slots=[fit("hero slot", q) for q in tpl["hero_slots"]])
    if tpl["pet_start"]:
        out["pet_start"] = tuple(fit("pet start square", q) for q in tpl["pet_start"])
    return out, moves


def nearest_free(near, taken, want, what):
    """The first square not in `taken` of `near` (`fit_to_field`) for the square `want`, a square beyond the field's last
    one counting as the last; ValueError when there is none."""
    new = next((q for q in near[min(want, len(near) - 1)] if q not in taken), None)
    if new is None:
        raise ValueError(f"no free square of 1-{len(near) - 1} for the {what} on square {want}")
    return new


class NoTeamFits(SystemExit):
    """No team of the pool fits the field of a stage: the run ends before any battle. A command of several floors
    (tools.modes) catches it and goes on."""


class TemplateError(ValueError):
    """The template of `run_templates` has no square for one of its units. `lines` were made before it, `code` is the
    exit code `main` ends with."""
    def __init__(self, text, lines=(), code=1):
        super().__init__(text)
        self.lines, self.code = list(lines), code


def run_templates(lua, tpl_self, rows, heroes, pets, npc_squares, cells, field=None):
    """(team, fits, lines): the templates a run plays its teams on (WEB-14; `main` and whoever asks later on which squares
    a saved run played). `team` is `template_team` of the template's `self` with the subordinates of `heroes` from the
    config, off the squares of the NPCs and the crystal; `fits` {stage: its own template} holds the stages whose field lacks a square of it
    (OPT-70, `fit_to_field`); `lines` is what `main` prints about the units it moved. `rows` {stage: (group, ...)}, `pets`
    whether the rule plays camp pets, `npc_squares` {stage: [square]}, `cells` {stage: `group_cells`}, `field` the
    `--battle-field` of the run or None. TemplateError when a unit has no square; so a field with fewer than 7 free squares
    (5 without camp pets) ends the run: the 5 hero slots and 2 pet start squares are placed before any team. No battle."""
    team, fits, lines = template_team(tpl_self, pets), {}, []
    if (field or 0) > 1:
        team["field"] = field  # OPT-47: the field index rides in the template (history replays it)
    try:
        add_config_subs(team, lua, heroes)
        moved = clear_npc_squares(team, set().union(*npc_squares.values()))
    except ValueError as e:
        raise TemplateError(str(e), code=2) from None
    if moved:
        lines.append("template units moved off the square of an NPC or the crystal: " + "; ".join(f"{w} {a} -> {b}" for w, a, b in moved))
    for s, r in rows.items():
        try:
            fit, moved = fit_to_field(team, lua, r[0], cells[s], npc_squares[s], field or 1)
        except ValueError as e:
            raise TemplateError(f"stage {s}: {e}", lines) from None
        if fit is not team:
            fits[s] = fit
            lines.append(f"stage {s}: template units moved to the {len(cells[s])} squares of the field: "
                         + "; ".join([f"{w} {a} -> {b}" for w, a, b in moved] + ["subordinates per team"]))
    return team, fits, lines


def start_json(tpl, team, pets, cells):
    """`slots` and `pets` of a ranking row (WEB-14): the squares `_battle` plays a team on when it is given none, and the
    team's pet units, in the shape of a placed row's."""
    slots = default_slots(tpl, team, len(pets))
    return {"slots": full_slots(tpl, team, slots, pets), "pets": pets_json(tpl, cells, team, slots, pets)}


def team_units(tpl, heroes):
    """The heroes of a team followed by their subordinate units in the template (team order, each hero's list order):
    a placement has len(heroes) + len(subordinate units) squares (OPT-18, OPT-58)."""
    return list(heroes) + [h for h, _ in sub_units(tpl, heroes)]


def placed_units(tpl, heroes, pets):
    """`team_units` followed by the tids of the team's `pets` (pet, then its subordinate): the units of a full placement."""
    return team_units(tpl, heroes) + list(pets)


def split_slots(tpl, heroes, slots, pets):
    """(squares of `team_units`, squares of `pets`) for a placement. `slots` None = the template's squares and the pet
    start squares (`tpl["pet_start"]`); length n = len(team_units) puts the pets on their start squares; length n + p
    (p = len(pets)) takes its last p squares as pet, then pet subordinate. Any other length, and any square used twice
    across all units, raises ValueError (before any battle; a stacked pair both spawn, MEASURED, OPT-18). OPT-27."""
    n, p = len(team_units(tpl, heroes)), len(pets)
    start = tuple(tpl["pet_start"] or ())[:p]
    if len(start) < p:
        raise ValueError(f"{p} pets but the template has pet start squares {tpl['pet_start']}")
    slots = default_slots(tpl, heroes, p) if slots is None else tuple(slots)
    if len(slots) == n:
        sq, ps = slots, start
    elif p and len(slots) == n + p:
        sq, ps = slots[:n], slots[n:]
    else:
        raise ValueError(f"{len(slots)} squares for {n} units (or {n + p} with the {p} pets)")
    if len(set(sq + ps)) != len(sq + ps):
        raise ValueError(f"a square is used twice in {sq + ps}")
    return sq, ps


def slot_units(tpl, uid, heroes, slots, pets):
    """The request's `slotUnits` for a team: the pet units first (pet, then its subordinate; keys of the template's
    shape, campPet {uid, tid} and subordinate {uid, tid, superior.campPet {uid, tid}}), then the heroes, then the
    heroes' subordinates (their template unit on the chosen square). `slots` as in `split_slots`; `pets` the tids of
    `team_pets`. OPT-27. A template logged before OPT-27 carries its pet units as `tpl["pets"]` (stored order); they
    lead the list as the old `_play` sent them, so the rebuilt input hashes as logged (SIM-9). Both that and rule
    `pets` is a ValueError: the units would be sent twice."""
    if tpl.get("pets") and pets:
        raise ValueError("the template carries pet units and the rule adds pets")
    sq, ps = split_slots(tpl, heroes, slots, pets)
    n = len(heroes)
    out = list(tpl.get("pets") or [])
    if pets:
        pet = {"uid": uid, "tid": pets[0]}
        out.append({"slotID": ps[0], "unitKey": {"campPet": dict(pet)}})
        if len(pets) > 1:
            out.append({"slotID": ps[1], "unitKey": {"subordinate": {
                "uid": uid, "tid": pets[1], "superior": {"campPet": dict(pet)}}}})
    out += [{"slotID": s, "unitKey": {"player": {"uid": uid, "hid": t}}} for s, t in zip(sq, heroes)]
    out += [dict(u, slotID=s) for s, (_, u) in zip(sq[n:], sub_units(tpl, heroes))]
    return out


def default_slots(tpl, heroes, n_pets=None):
    """The template's squares for `team_units(tpl, heroes)`: its hero slots in order, each subordinate on its own slot. In
    a template of `fit_to_field` (key `near`) a subordinate takes the nearest square that the hero slots, the pet start
    squares and the subordinates before it in this team leave free. When none is left, it takes the nearest one that this
    team does not use: a hero slot beyond its heroes, or a pet start square beyond its `n_pets` pet units (None: not
    known, both stay reserved). ValueError when there is none either: the team has more units than the field squares."""
    n = len(heroes)
    subs = [u for _, u in sub_units(tpl, heroes)]
    if "near" not in tpl:
        return tuple(tpl["hero_slots"][:n]) + tuple(u["slotID"] for u in subs)
    pets, out = tuple(tpl["pet_start"] or ()), []
    for u in subs:
        want, what = u["slotID"], f"subordinate {u['unitKey']['subordinate']['tid']}"
        try:
            out.append(nearest_free(tpl["near"], {*tpl["hero_slots"], *pets, *out}, want, what))
        except ValueError:
            out.append(nearest_free(tpl["near"], {*tpl["hero_slots"][:n], *pets[:n_pets], *out}, want, what))
    return tuple(tpl["hero_slots"][:n]) + tuple(out)


def square_cells(lua, stage):
    """{slot ID: (x, y)}: the player's squares of `stage`'s field from the map design (OPT-18): `group_cells` of the
    stage's BattleGroup."""
    return group_cells(lua, stage_group(lua, stage))


def stage_group(lua, stage):
    return lua.eval("""function(stage)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
      return config.StageTable[stage].BattleGroupID
    end""")(stage)


def group_cells(lua, group, field=1):
    """{slot ID: (x, y)}: the player's squares of BattleGroup `group`'s field from the map design (OPT-18, OPT-32). READ
    IN CODE (hu_game_module1 `ed.BattleMapData.GetPlayerSlotConfig`: `cellConfig[i]` is square i = slot ID i). The same
    13 in every single-field stage of season 108 (MEASURED, 10,825 stages). `field` (1-based) picks the field of a
    multi-field group (OPT-47 step 9)."""
    cells = lua.eval("""function(group)
      local L = ed.lookupBattleConfig
      local f = L('BattleGroup', 'FieldIDs', group)[@K@]
      local md = ed.BattleMapData.Create({battleID = f, battleSceneID = L('BattleField', 'BattleSceneID', f)})
      local c, out = md:GetPlayerSlotConfig().cellConfig, {}
      for i = 1, #c do out[i] = {c[i][1], c[i][2]} end
      return out
    end""".replace("@K@", str(int(field))))(group)
    return {i: (cells[i][1], cells[i][2]) for i in range(1, len(cells) + 1)}


def field_npcs(lua, group, field=1):
    """((static unit id, unit id, square), ...) in list order: the units the client fields on its own for BattleGroup
    `group`'s `field`-th field (OPT-47 step 9c). READ IN CODE (hu_game_common2 `GetNpcData` 223515-223563: `NPCList`
    holds pairs of BattleStaticUnit id and square; `CompleteNpcFormation` 240149-240380 adds each to every team;
    `checkHeroCanRemove` 238662-238740). No list gives (). ValueError, naming the field, for a shape the recordings
    do not show: an odd-length list, a static unit id not in the config, a square below 1, two NPCs on one square, and
    `NPCNotCount` false or `NPCChangeSlot` true (those fields change the hero limit or let the player move the unit)."""
    got = lua.eval("""function(gid)
      local L = ed.lookupBattleConfig
      local f = L('BattleGroup', 'FieldIDs', gid)[@K@]
      if f == nil then return nil end
      local l = L('BattleField', 'NPCList', f)
      if l == nil then return nil end
      local ids, units = {}, {}
      for i = 1, #l do
        ids[i] = l[i]
        if i % 2 == 1 then units[l[i]] = (L('BattleStaticUnit', 'UnitID', l[i])) or false end
      end
      return f, ids, (L('BattleField', 'NPCNotCount', f)) or false, (L('BattleField', 'NPCChangeSlot', f)) or false, units
    end""".replace("@K@", str(int(field))))(group)
    if got is None or got[0] is None:
        return ()
    f, ids, not_count, change_slot, units = got
    ids = [ids[i] for i in range(1, len(ids) + 1)]
    where = f"BattleGroup {group} field {field} (BattleField {f})"
    if len(ids) % 2:
        raise ValueError(f"{where}: NPCList has an odd length {len(ids)}")
    if ids and not not_count:
        raise ValueError(f"{where}: NPCNotCount is false; the unit would count against the hero limit")
    if ids and change_slot:
        raise ValueError(f"{where}: NPCChangeSlot is true; the player may move the unit")
    out, taken = [], set()
    for i in range(0, len(ids), 2):
        sid, sq = int(ids[i]), int(ids[i + 1])
        uid = units[ids[i]]
        if not uid:
            raise ValueError(f"{where}: NPC static unit {sid} is not in the config")
        if sq < 1:
            raise ValueError(f"{where}: NPC {sid} is on square {sq}")
        if sq in taken:
            raise ValueError(f"{where}: two NPCs on square {sq}")
        taken.add(sq)
        out.append((sid, int(uid), sq))
    return tuple(out)


class CrystalSquare(ValueError):
    """A unit of a team stands on the square of a Defend group's crystal (`defend_squares`): the battle is not played."""


def defend_squares(lua, group):
    """(square,) where the engine itself puts the unit a Defend group protects (its crystal), or () for a group of another
    pattern (OPT-76). READ IN CODE hu_game_module1 33903-34047: pattern Defend adds an NPC with id `PatternParam[1]` on
    slot `PatternParam[3]`, and BattleLimit 15 ends the battle when a unit of that slot dies; another pattern keeps other
    things in `PatternParam`. No caller adds the unit, and none may put its own there: the engine takes both, and the
    death of either ends the battle. The recorded battles agree: 300 of 300 of mode 75, on 30 groups, hold no hero, second
    unit or pet on it (MEASURED). ASSUMED: the formation screen refuses the square.
    ValueError for a Defend group without that parameter (none of the 635 in the config)."""
    got = lua.eval("""function(g)
      local L = ed.lookupBattleConfig
      if L('BattleGroup', 'PatternType', g) ~= ed.EBattlePattern.Defend then return nil end
      local p = L('BattleGroup', 'PatternParam', g)
      return p and p[3] or 0
    end""")(group)
    if got is None:
        return ()
    if got < 1:
        raise ValueError(f"BattleGroup {group}: pattern Defend without the square of its crystal (PatternParam[3])")
    return (int(got),)


def squares(lua, stage, reserved=(), cells_of=None):
    """Slot IDs a hero of `stage` can stand on, ascending: the map design's squares (square_cells) minus `reserved`
    (the squares of the template's pet units when the stage plays pets). OPT-18. `cells_of(lua, key)` reads the map
    (default `square_cells`; `group_cells` for a battle run, OPT-32)."""
    return [s for s in sorted((cells_of or square_cells)(lua, stage)) if s not in set(reserved)]


def cube_of(cell):
    """Cube coordinates (q, r, s) of an odd-r offset square (x, y). READ IN CODE (hu_game_base.lua:46858-46890
    `ConvertCoordinateOddRToCube`, which `ed.edcHexToCubeNoTable` calls): q = x - (y - (y & 1)) // 2, r = y, s = -q - r.
    MEASURED: equals the host's `edcHexToCubeNoTable` for all 13 squares of season 108."""
    x, y = cell
    q = x - (y - (y & 1)) // 2
    return q, y, -q - y


def line_between(cells, a, b):
    """The squares strictly between squares `a` and `b` on their line, ordered from `a` to `b` ([] when they are
    adjacent or on no line). `cells` is `square_cells`. Port of the client's `func_GetSameLineAllyList` (OPT-19; READ IN
    CODE igame/Src/Battle/Logic/Heroes/twinssis.luae, unluac, lines ~710-996): the twins are on a line when some cube
    component i is equal for both (the first i of 1-3 that is), and a unit is between them when its component i is
    that value and its component j = i % 3 + 1 (1-based) lies within the twins' two values (inclusive; the unit is not
    one of the twins); the list is sorted by component j in the direction from the first twin to the second. The client
    takes only alive hero units of the twins' camp: the caller keeps those of the returned squares that hold one."""
    ca, cb = cube_of(cells[a]), cube_of(cells[b])
    for i in range(3):
        if ca[i] == cb[i]:
            j = (i + 1) % 3
            lo, hi = sorted((ca[j], cb[j]))
            hit = [z for z in cells if z not in (a, b) and cube_of(cells[z])[i] == ca[i]
                   and lo <= cube_of(cells[z])[j] <= hi]
            return sorted(hit, key=lambda z: cube_of(cells[z])[j], reverse=ca[j] > cb[j])
    return []


def no_unit_reason(cells, a, b):
    """Why twins on `a` and `b` link only each other: "adjacent", "on a line, no unit between" (squares between them,
    none holding a unit; `line_between` is non-empty) or "off a line" (no cube component is equal)."""
    if line_between(cells, a, b):
        return "on a line, no unit between"
    ca, cb = cube_of(cells[a]), cube_of(cells[b])
    return "adjacent" if any(x == y for x, y in zip(ca, cb)) else "off a line"


# hero tid -> the tid of its subordinate unit that builds the link. READ IN CODE (OPT-19): hero 84 (twinsbro, Elijah)
# runs Src/Battle/Logic/Heroes/twinsbro and its subordinate 5016 (twinssis, Lailah) the link builder
# `func_InitLinkAllyList`; `Unit.SubordinateID` of 84 is [5016] (MEASURED, `add_config_subs`). No config column marks
# the twins, so the pair is named here; `twin_heroes` keeps only those whose unit the template/config really gave.
TWIN_HEROES = {84: 5016}


def twin_heroes(tpl, heroes):
    """The heroes of `heroes` that are twins with a subordinate unit in `tpl["subs"]` (a unit of the hero's list has the
    tid of TWIN_HEROES): [(hero, index of the hero's unit, index of its subordinate's unit)] in `team_units(tpl,
    heroes)`."""
    units, out = team_units(tpl, heroes), []
    subs = sub_units(tpl, heroes)
    for h in heroes:
        i = next((k for k, (x, u) in enumerate(subs)
                  if x == h and u["unitKey"]["subordinate"]["tid"] == TWIN_HEROES.get(h)), None)
        if i is not None:
            out.append((h, units.index(h), len(heroes) + i))
    return out


def twin_placements(cells, free, size, elijah, lailah):
    """OPT-19 starting placements that put the twins on one line with 1 or 2 squares between them: for every ordered
    pair (a, b) of free squares with 1 or 2 squares between (`line_between`), Elijah (unit index `elijah`) on a and
    Lailah (`lailah`) on b, the other units in unit order on the free between squares (a to b), then on the rest of
    `free` front to back (`free` is that order). A between square that is not free holds a camp pet, which joins the
    link in the client (the bonus is lower), so the pair stays a start. Each placement is a tuple of `size` squares,
    unit i on square i. Elijah-Lailah is not symmetric (READ IN CODE: the ult is Elijah's, the link is built from the
    pair as the client lists it), so both orientations are generated."""
    others = [i for i in range(size) if i not in (elijah, lailah)]
    out = []
    for a in free:
        for b in free:
            if a == b:
                continue
            between = line_between(cells, a, b)
            mine = [z for z in between if z in free]  # the others' squares between the twins
            if not 1 <= len(between) <= 2 or len(mine) > len(others):
                continue
            slots = [None] * size
            slots[elijah], slots[lailah] = a, b
            rest = [z for z in free if z not in between and z not in (a, b)]
            for i, z in zip(others, mine + rest):
                slots[i] = z
            out.append(tuple(slots))
    return out


def link_of(tpl, order, slots, cells, ratios=None, pets=()):
    """`twin_link` of the first twin of `order` as a dict ({} without twins): {"elijah": square, "lailah": square,
    "linked": [tids between, Elijah to Lailah], "between": [their squares], "n": chain length, "atk": the linked
    units' ATK_x or None}. READ IN CODE (twinssis `func_InitLinkAllyList`; AliveHeroUnitIterator(camp) skips only
    summoned units): every unit standing between the twins joins, heroes, subordinates and the camp pets (and their
    subordinates) of `pets` (the team's, `team_pets`; none when the stage plays none). The twins link each other even when
    adjacent or off a line (n = 2). `ratios` = (atk2_atkUpRatio, atk2_atkDownPerAlly), Elijah's atk2 skill SArg0/SArg1
    as played (`twin_ratios`); ATK_x = max(up - down * max(0, n - 2), 0.05), n counting the twins. Without `ratios`
    "atk" is None."""
    for _, e, lai in twin_heroes(tpl, order):
        got = twin_link(cells, slots, team_units(tpl, order), e, lai, tpl_units(tpl, order, slots, pets))
        a, b, linked, between = got
        n = len(linked) + 2  # the twins always link each other, on a line or not
        atk = round(max(ratios[0] - ratios[1] * max(0, n - 2), 0.05), 2) if ratios else None
        return {"elijah": a, "lailah": b, "linked": linked, "between": between, "n": n, "atk": atk}
    return {}


def tpl_units(tpl, order, slots, pets=()):
    """{square: tid} of every unit the client counts in a link besides the twins themselves: the heroes of `order`, the
    subordinates of `tpl["subs"]` (their own tid), and the camp pets `pets` with their subordinates, on the squares `split_slots` gives."""
    units = team_units(tpl, order)
    sq, ps = split_slots(tpl, order, slots, pets)
    held = {}
    subs = sub_units(tpl, order)
    for i, (h, s) in enumerate(zip(units, sq)):
        held[s] = h if i < len(order) else subs[i - len(order)][1]["unitKey"]["subordinate"]["tid"]
    for t, s in zip(pets, ps):
        held[s] = t
    return held


def slots_error(slots, n_units, pet_counts):
    """The message for `--slots` of a `--team` when `slots` fits no stage ({stage: pets of the team}): n_units squares, or
    n_units + pets. None when it fits every stage."""
    for s_, n_p in pet_counts.items():
        if len(slots) not in {n_units, n_units + n_p}:
            return (f"--slots: {len(slots)} squares for stage {s_}, which needs {n_units} (heroes, then subordinates)"
                    f" or {n_units + n_p} with the team's {n_p} pets (pet, then its subordinate)")
    return None


def pets_json(tpl, cells, order, slots, pets):
    """`placed[].pets` of the JSON: [{"tid", "slot", "row"}], pet first, on the squares `split_slots` gives."""
    if not pets:
        return []
    _, ps = split_slots(tpl, order, slots, pets)
    return [{"tid": t, "slot": q, "row": row_of(cells, q) if cells else None} for t, q in zip(pets, ps)]


def full_slots(tpl, order, slots, pets):
    """The whole placement of the JSON: `slots` (n squares, or n + p) as n + p squares, the pets on the squares
    `split_slots` gives; just `slots` without pets."""
    if not pets:
        return list(slots)
    sq, ps = split_slots(tpl, order, slots, pets)
    return list(sq) + list(ps)


def pet_search_json(info, timed):
    """`placed[].pet_search` of the JSON from `search_pets`' info of one team: None when the pet stage did not run.
    `start` is the base's Score as `search_key.row` writes it (with `ms` when `timed`), without the seed count, which
    this row never held."""
    if not info:
        return None
    start = search_key.row(info["start"], 0, timed)
    del start["seeds"]
    return {"start": start, "from": info["from"], "placements": info["placements"], "battles": info["battles"]}


def mean_text(sc, n, score):
    """The mean a battle of the number a printed Score `sc` over `n` battles holds under `--score score`: kills, seconds
    survived, or damage in billions."""
    if score == "kills":
        return f"{sc.damage / n:,.1f} kills"
    return f"{sc.damage / n / 1000:,.1f} s survived" if score == "survival" else f"{sc.damage / n / 1e9:,.1f}B"


def secs_text(score, timed):
    """`, 41.2 s` after the wins and damage of a printed score: the mean seconds of a won battle (`search_key.secs`).
    Nothing for a run not ranked by time, and nothing for a score without a win."""
    secs = search_key.secs(search_key.row(score, 0, timed))
    return "" if secs is None else f", {secs:.1f} s"


def held_text(row):
    """What a printed placement says of its confirmation (`confirm` of a saved row), if it played one."""
    c = row.get("confirm")
    return f", {'held' if search_key.held(row) else 'did not hold'} on {c['wins']} of {c['seeds']} fresh battles" if c else ""


def fastest_line(stage, scores, n_seeds):
    """The line that says what the time key changed on `stage`, or None. `scores` are the Scores of its scored teams
    (a placed row in place of the team's ranking row). With two or more that win every seed: the mean seconds a battle
    of the fastest, and of the one with the most damage (the first of equals). That one is the most-damage team among
    the teams the time key let into the later phases (and any added from records), not the best of a run ranked by
    (wins, damage)."""
    won = [sc for sc in scores if n_seeds > 0 and sc.wins >= n_seeds]
    if len(won) < 2:
        return None
    fast = min(sc.ms for sc in won) / 1000 / n_seeds  # every one of `won` has n_seeds wins
    most = max(won, key=lambda sc: sc.damage).ms / 1000 / n_seeds
    return (f"stage {stage} fastest win: {fast:.1f} s a battle; the team with the most damage wins in"
            f" {most:.1f} s")


def twin_link(cells, slots, units, elijah, lailah, held=None):
    """The link of a placement (OPT-19): (Elijah's square, Lailah's square, [the tids on the between squares],
    their squares) with `units` the tids by unit index (`held` {square: tid} instead says who stands where, pets
    included); the last two are empty when adjacent or on no line."""
    a, b = slots[elijah], slots[lailah]
    if held is None:
        held = {s: u for u, s in zip(units, slots)}
    between = [z for z in line_between(cells, a, b) if z in held]
    return a, b, [held[z] for z in between], between


def front_to_back(cells, slots):
    """`slots` sorted front to back: by cell y descending (the row nearest the field's middle first: y=-12 before
    y=-15; MEASURED: the player's units stand at world y -19.8 to -24.75, the enemies' at -19.8 and up, so
    the larger y is the front), then by slot ID."""
    return sorted(slots, key=lambda s: (-cells[s][1], s))


def row_of(cells, slot):
    """1-based row of `slot` counted from the front (1 = y -12 in the season-108 grid)."""
    ys = sorted({c[1] for c in cells.values()}, reverse=True)
    return ys.index(cells[slot][1]) + 1


def check_slots(slots, free, size=None):
    """Raise ValueError unless `slots` are `size` distinct squares of `free` (a duplicate would stack two heroes,
    MEASURED: the engine accepts it; a square outside the grid fails in the host). Called before any battle."""
    if size is not None and len(slots) != size:
        raise ValueError(f"{len(slots)} squares for {size} heroes: {list(slots)}")
    dup = sorted(s for s, n in Counter(slots).items() if n > 1)
    if dup:
        raise ValueError(f"squares used twice: {dup}")
    bad = sorted(s for s in slots if s not in set(free))
    if bad:
        raise ValueError(f"squares {bad} are not free squares of the formation {list(free)}")


def screen_placements(free, size):
    """Every way to choose `size` of the free squares (C(n, size), in combination order of the front-to-back list).
    The screen puts the team's heroes onto each, in the team's order."""
    return list(itertools.combinations(free, size))


def local_moves(slots, free):
    """The neighbours of a placement (`slots[i]` is hero i's square) in the fixed order of the search: the swaps of
    two heroes' squares (i < j), then each hero to each free square not in use (hero order, then square order):
    n(n-1)/2 + n * (len(free) - n) of them."""
    out = []
    for i in range(len(slots)):
        for j in range(i + 1, len(slots)):
            c = list(slots)
            c[i], c[j] = c[j], c[i]
            out.append(tuple(c))
    unused = [s for s in free if s not in slots]
    for i in range(len(slots)):
        for sq in unused:
            c = list(slots)
            c[i] = sq
            out.append(tuple(c))
    return out


def local_search_steps(start, free, budget=None, known=None, prior=None, ends=None):
    """The steps of `local_search` as a generator: it yields each placement to score, receives its score through
    `send`, and returns (best slots, {slots: score}) as its StopIteration value. This lets a caller score the next
    placements of many searches together (`search_squares` plays them as one round on the pool). `prior` {slots:
    score} holds scores already played on the same seeds and rule: a placement in it is taken from it instead of being
    yielded, but counts against `budget` and enters the returned scores exactly as a played one, so the path and the
    result do not change (OPT-27, the pet search reuses the hero phase's scores). `ends(slots)`: the search also ends at the first
    scored placement for which it is true, and that is the best (OPT-82)."""
    from gamelab.sim.optimize import BudgetSpent
    scores, found = {}, None
    if known is not None:
        scores[tuple(start)] = known

    def score(p):
        nonlocal found
        if p not in scores:
            if budget is not None and len(scores) >= budget:
                raise BudgetSpent
            scores[p] = prior[p] if prior and p in prior else (yield p)
            if ends and ends(p):
                found = p
                raise BudgetSpent
        return scores[p]

    best = tuple(start)
    try:
        improved = True
        while improved:
            improved, current = False, (yield from score(best))
            for cand in local_moves(best, free):
                if (yield from score(cand)) > current:
                    best, improved = cand, True
                    break
    except BudgetSpent:
        best = found or max(scores, key=lambda p: scores[p], default=best)
    return best, scores


def local_search(start, free, evaluate, budget=None, known=None):
    """First-improvement search over `local_moves` from `start`: restart the move list after each improving move, stop
    when none improves or `budget` placements are scored. `evaluate(slots)` -> a comparable score; `known` is the
    start's score when already known. Returns (best slots, {slots: score}); on a spent budget the best scored (the
    first of equals). Ties never move. Deterministic. A driver over `local_search_steps`."""
    steps = local_search_steps(start, free, budget, known)
    try:
        p = next(steps)
        while True:
            p = steps.send(evaluate(p))
    except StopIteration as done:
        return done.value


def _init(work, data_bytes, team, roster_bytes, ults="backstage", log=None, score="win", fits=None):
    """`fits` {BattleGroup: template}: the groups whose field does not have every square of `team` (`fit_to_field`)."""
    os.environ["GAMELAB_WORK_DIR"] = work
    from google.protobuf import message_factory
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    pool = host.pool()
    _W.update(lua=lua, host=host,
              data=message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtData")).FromString(data_bytes),
              hero=message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.Hero")),
              team=team, roster=roster_bytes, look=None, ults=ults, pets={}, npcs={}, score=score,
              fits=fits or {})
    _close_log()
    _W["site"] = "team"
    if log:
        _open_log(log)


def _init_worker(*args, played=None):
    """The pools' initializer (OPT-28 step 4): `_init` after fd 1 goes to /dev/null, because the game's Lua prints about
    200 `CLCHECK` lines a battle (MEASURED: no CPU cost, but they bury the progress). GAMELAB_ENGINE_STDOUT keeps them.
    `_init` itself is unchanged: tools.records and tools.share_image call it in-process. `played`: the folder where a worker
    on LuaJIT keeps its battles for `tools.confirm`."""
    if not os.environ.get("GAMELAB_ENGINE_STDOUT"):
        try:
            sys.stdout.flush()
        except Exception:
            pass
        fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(fd, 1)
        os.close(fd)
    _init(*args)
    if played:
        luajit.may_play = True  # they are kept for the stock engine
        # unbuffered: a worker ends without closing it
        _W.update(own=_W["roster"], played=open(Path(played) / str(os.getpid()), "ab", buffering=0))


def _team_pets(heroes, rule):
    """`team_pets` of the worker's runtime for `heroes` and their subordinates in the team template, cached."""
    key = (tuple(sorted(heroes)), rule)
    cache = _W.setdefault("pets", {})
    if key not in cache:
        subs = sub_tids(_W["team"], heroes)
        cache[key] = team_pets(_W["lua"], heroes, rule, subs)
    return cache[key]


def _pets_of(task):
    """(rule, heroes) -> the unit tids of `_team_pets` (for `ex.map`)."""
    rule, heroes = task
    return _team_pets(heroes, rule)


def _warn(what, e):
    print(f"warning: battle history {what}: {type(e).__name__}: {e}", file=sys.stderr)


def _open_log(log):
    """Start this process's history spool (`log`: the `history.Spool` arguments) and write the blobs every battle row
    names: the template's BtData and its team template. A failure turns the log off with one warning."""
    from tools import phase_buff
    _W["log"] = None
    spool = None
    try:
        spool = history.Spool(**log)
        data = _W["data"]
        buff = phase_buff.template_buff(data.self.players[0].buffs)
        _W["log_ctx"] = {
            "data_blob": spool.blob("btdata_base", data.SerializeToString(deterministic=True)),
            "team_blob": spool.blob("team_template", history.canon(_W["team"]).encode()),
            "uid": data.self.players[0].uid, "state": account_state(data),
            "buff": (buff[0], buff[1][0]) if buff else (None, None)}
        _W["log"] = spool
    except Exception as e:
        _warn("is off", e)
        if spool is not None:
            spool.close()


def _close_log():
    spool, _W["log"] = _W.get("log"), None
    if spool is not None:
        spool.close()


class _site:
    """Context manager: the battles played inside carry this site (history row), the previous one comes back after."""
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.old = _W.get("site", "team")
        _W["site"] = self.name

    def __exit__(self, *exc):
        _W["site"] = self.old


def _log(stage, group, rule, seed, heroes, slots, d, self_team, msg, ults, swap, out, err):
    """One battle row into this process's spool (nothing when the history is off). It never fails a battle."""
    spool = _W.get("log")
    if spool is None or _W.get("site") == "confirm":  # OPT-82: `frontier` and `nearby` read the wins of every seed, and would pick others
        return
    try:
        ctx, tpl = _W["log_ctx"], _W["team"]
        fit = (_W.get("fits") or {}).get(group)  # its pet start squares are the ones a replay needs
        n = len(heroes)
        units = [["hero", t, s] for t, s in zip(heroes, slots)]
        units += [["sub", u["unitKey"]["subordinate"]["tid"], s]
                  for s, (_, u) in zip(slots[n:], sub_units(tpl, heroes))]
        for u in self_team["slotUnits"]:  # the pets as played (pet, then its subordinate)
            k = u["unitKey"]
            if "campPet" in k or "campPet" in k.get("subordinate", {}).get("superior", {}):
                units.append(["pet", (k.get("campPet") or k["subordinate"])["tid"], u["slotID"]])
        art_id = self_team["fairies"][0]["fairyID"] if self_team.get("fairies") else None
        art_level = next((f.level for f in d.self.players[0].fairies if f.tid == art_id), None)
        spool.battle({
            "stage": stage, "site": _W.get("site", "team"), "group": group, "rule": rule, "seed": seed, "ults": ults,
            "uid": ctx["uid"], "state": ctx["state"], "buff_id": ctx["buff"][0], "buff_level": ctx["buff"][1],
            "artifact_id": art_id, "artifact_level": art_level, "artifact_swap": swap, "heroes": list(heroes),
            "units": units, "hero_blobs": [spool.blob("hero", _W["roster"][t]) for t in heroes],
            "data_blob": ctx["data_blob"],
            "team_blob": spool.blob("team_template", history.canon(fit).encode()) if fit else ctx["team_blob"],
            "input_hash": history.input_hash(d.SerializeToString(deterministic=True),
                                             msg["input"] if msg else None, ults),
            "result": None if err else out.get("result", 0), "damage": 0 if err else out.get("damage", 0),
            "battle_secs": None if err else out.get("battleSecs", 0), "error": err})
    except Exception as e:
        _W["log"] = None
        _warn("is off", e)
        spool.close()


# The scores that rank by one number of the battle (OPT-76): every played battle counts as a win with no time, and the
# number stands in the place of the damage.
VALUE_SCORES = ("damage", "kills", "survival")


def kills(out):
    """The battle's kill count, which the engine puts in the output of a Heroic Gauntlet and a Relentless Rumble battle
    (READ IN CODE hu_game_module1 51925-51941 and 51701-51724). ValueError for the output of another mode."""
    ext = out.get("ext") or {}
    for part in ("eliteChallenge", "gymChallenge"):
        count = (ext.get(part) or {}).get("kill")
        if isinstance(count, int):
            return count
    raise ValueError("--score kills: the battle's output has no kill count")


def score_refusal(lua, score, mode):
    """Why battles of `mode` cannot be ranked by `score`, or None. Kills need a mode whose output counts them; survival one
    whose battles do not end as a loss (`BattleModeCategory.RealFail` off), where the time a team lasts is what is sought."""
    if score not in ("kills", "survival"):
        return None
    names, real_fail = lua.eval("""function(mode)
      local c = ed.GetBattleModeCategory(mode)
      local E, r = enum.BattleModeCategory, ed.lookupDataTable('BattleModeCategory', nil, c)
      return c == E.EliteChallenge or c == E.GymChallenge, not r or r.RealFail
    end""")(mode)
    if score == "kills" and not names:
        return f"--score kills: battles of mode {mode} have no kill count (only the Heroic Gauntlet's and Relentless Rumble's do)"
    if score == "survival" and real_fail:
        return f"--score survival: a battle of mode {mode} is won or lost, so a longer one is not a better one"
    return None


def _battle(task):
    """`_battle_once`; on LuaJIT the battle is kept for the stock engine (`tools.confirm`)."""
    done = _battle_once(task)
    if _W.get("played"):
        confirm.keep(_W, task, done)
    return done


def _battle_once(task):
    """(stage, group, rule, team, seed[, (artifact id, level)[, slots]]) -> (stage, team, seed, result, damage, ms);
    result None when the host fails. Without an artifact the template's is played; `slots` (one square per hero, OPT-18)
    replaces the template's hero slots. `ms` (OPT-65) is the battle's time, the engine's `rounds[].battleMs` summed:
    0 on a host error, and 0 under a score of `VALUE_SCORES` (no time in it, and `damage` is that score's value). The engine's output of this battle stays
    in `_W["out"]`: None while the battle runs and after a host error; its input in `_W["msg"]`."""
    _W["out"] = _W["msg"] = None
    stage, group, rule, heroes, seed, *artifact = task
    slots = artifact[1] if len(artifact) > 1 else None
    tpl = (_W.get("fits") or {}).get(group, _W["team"])
    pets = _team_pets(heroes, rule) if tpl["pet_start"] else ()
    if slots is not None:
        split_slots(tpl, heroes, slots, pets)  # before any battle: a wrong count or a stacked square raises
    host, lua = _W["host"], _W["lua"]
    d = type(_W["data"])()
    d.CopyFrom(_W["data"])
    del d.self.players[0].heroes[:]
    for t in heroes:
        d.self.players[0].heroes.add().CopyFrom(_W["hero"].FromString(_W["roster"][t]))
    d.seed, d.groupID, d.attrRuleID = seed, group, rule
    uid = d.self.players[0].uid
    self_team = dict(tpl["self"])
    slots = tuple(slots) if slots else default_slots(tpl, heroes, len(pets))
    self_team["slotUnits"] = slot_units(tpl, uid, heroes, slots, pets)
    k = tpl.get("field") or 1
    npcs = _W.setdefault("npcs", {})
    if (group, k) not in npcs:
        try:
            npcs[group, k] = field_npcs(lua, group, k), defend_squares(lua, group)
        except Exception as e:  # a config miss or a refused field shape fails this battle as any host failure does
            _W["lua"] = host.new_runtime()
            host.load(_W["lua"])
            _log(stage, group, rule, seed, heroes, slots, d, self_team, None, _W.get("ults", "backstage"),
                 bool(artifact and artifact[0]), None, f"{type(e).__name__}: {e}"[:500])
            return stage, tuple(heroes), seed, None, 0, 0
    taken = {u["slotID"]: u for u in self_team["slotUnits"]}
    units, held = npcs[group, k]
    for sq in held:
        if sq in taken:
            raise CrystalSquare(f"square {sq} of the crystal is also a square of the team (BattleGroup {group})")
    for sid, _, sq in units:  # before any battle: the client keeps heroes off an NPC's square (OPT-47 step 9c)
        if sq in taken:
            raise ValueError(f"square {sq} of NPC {sid} is also a square of the team (BattleGroup {group} field {k})")
    self_team["slotUnits"] = self_team["slotUnits"] + [
        {"slotID": sq, "unitKey": {"staticUnitID": sid}} for sid, _, sq in units]
    swap = bool(artifact and artifact[0])
    if swap:
        fid, level = artifact[0]
        del d.self.players[0].fairies[:]
        if fid:
            d.self.players[0].fairies.add(tid=fid, level=level)
        self_team["fairies"] = [{"uid": uid, "fairyID": fid}]
    msg = None
    ults = _W.get("ults", "backstage")
    try:
        k = tpl.get("field") or 1  # OPT-47 step 9: round k of a multi-field group; roundID and both teamIDs are k
        if k > 1:
            self_team["teamID"] = k
        field, scene, waves = lua.eval("""function(gid)
          local L = ed.lookupBattleConfig
          local f = L('BattleGroup', 'FieldIDs', gid)[@K@]
          local w, out = L('BattleField', 'MonsterWaveIDs', f), {}
          for i = 1, #w do out[i] = w[i] end
          return f, L('BattleField', 'BattleSceneID', f), out
        end""".replace("@K@", str(k)))(group)
        msg = {"data": host.lua_shape(d), "input": {"rounds": [{
            "roundID": k, "fieldTid": field, "sceneID": scene, "self": self_team,
            "oppo": {"monster": {"teamID": k, "monsterWaveIDs": [waves[i] for i in range(1, len(waves) + 1)]}}}]}}
        _W["msg"] = msg
        out = host.run(lua, msg, ults=ults)
        score = _W.get("score")
        value = kills(out) if score == "kills" else out.get("damage", 0)  # before the log: a missing count is a failed battle
        _log(stage, group, rule, seed, heroes, slots, d, self_team, msg, ults, swap, out, None)
        res = out.get("result", 0)
        ms = sum(r.get("battleMs") or 0 for r in out.get("rounds") or ())
        if score in VALUE_SCORES:
            # shortcut: these battles have no loss that matters, the score is one number; every played battle counts
            # as a win with no time, so ranking by (wins, time, damage) ranks by that number (the history row above
            # keeps the true result and damage)
            if score == "survival":
                value = ms
            res, ms = 1, 0
        done = stage, tuple(heroes), seed, res, value, ms
        _W["out"] = out
        return done
    except Exception as e:  # a Lua error leaves the runtime mid-battle: start a new one
        _W["lua"] = host.new_runtime()
        host.load(_W["lua"])
        _log(stage, group, rule, seed, heroes, slots, d, self_team, msg, ults, swap, None,
             f"{type(e).__name__}: {e}"[:500])
        return stage, tuple(heroes), seed, None, 0, 0


def _play(task):
    """`_battle` without the time: (stage, team, seed, result, damage), what every caller outside the search reads."""
    return _battle(task)[:5]


def _play_hero(task):
    """(hero id, its msg.Hero bytes or None, a `_play` task) -> the `_play` result with that roster hero replaced for
    this one battle (OPT-20 flip; None = the roster as is)."""
    tid, blob, play = task
    with _site("flip"):
        if blob is None:
            return _play(play)
        old = _W["roster"]
        _W["roster"] = {**old, tid: blob}
        try:
            return _play(play)
        finally:
            _W["roster"] = old


_RATIOS_HOOK = """
TWIN_RATIOS = nil
local t = ed.battlehero and ed.battlehero.twinssis
if t and not t.__ratios then
  t.__ratios = true
  local o = t.func_InitLinkAllyList
  t.func_InitLinkAllyList = function(u, ...)
    if not TWIN_RATIOS then TWIN_RATIOS = {u.atk2_atkUpRatio or 0.35, u.atk2_atkDownPerAlly or 0.05} end
    return o(u, ...)
  end
end
"""


def _twin_ratios(task):
    """A `_play` task -> (atk2_atkUpRatio, atk2_atkDownPerAlly) the twins' link list reads in that battle, or None.
    READ IN CODE (twinssis `func_InitLinkAllyList`: the unit's value or the fallbacks 0.35 / 0.05; twinsbro copies
    them from the hero's atk2 skill `info.SArg0` / `SArg1`). The scripts load on the first battle of a runtime, so a
    runtime without the hook plays once to load them, hooks the link list, and plays again."""
    with _site("twin"):
        return _twin_ratios_at(task)


def _twin_ratios_at(task):
    host, lua = _W["host"], _W["lua"]
    for _ in range(2):
        if lua.eval("function() return ed.battlehero ~= nil and ed.battlehero.twinssis ~= nil end")():
            lua.execute(_RATIOS_HOOK)
            if _play(task)[3] is None:
                return None
            got = _W["lua"].eval("function() return TWIN_RATIOS end")()
            return (float(got[1]), float(got[2])) if got else None
        if _play(task)[3] is None:
            return None
        lua = _W["lua"]
    return None


def _play_slots(task):
    """(stage, group, rule, team, slots, seed) -> (stage, team, slots, seed, result, damage, ms): one battle of the
    screen."""
    stage, group, rule, heroes, slots, seed, *site = task
    with _site(site[0] if site else "screen"):
        st, t, sd, res, dmg, ms = _battle((stage, group, rule, heroes, seed, None, slots))
    return st, t, slots, sd, res, dmg, ms


def _play_search(task):
    """`_play_slots` for the local search: (stage, group, rule, team, slots, seed[, history site]) -> the same tuple;
    the site defaults to `search`."""
    stage, group, rule, heroes, slots, seed, *site = task
    with _site(site[0] if site else "search"):
        st, t, sd, res, dmg, ms = _battle((stage, group, rule, heroes, seed, None, slots))
    return st, t, slots, sd, res, dmg, ms


class Held:
    """OPT-82: which placements that win every test seed `seeds` also hold: `search_key.HOLD_WINS` of at most `HOLD_BATTLES` battles on
    seeds that no other battle of a search uses (only `--flip-seeds` of 16 or more shares some of them). `got` {(stage, order, squares): [won, or None while it is played]}; a host error is a
    loss. `lucky` {stage: [(team, squares, Score)]}: the full wins of the screen that did not hold."""
    need = search_key.HOLD_WINS

    def __init__(self, seeds):
        from gamelab.sim.rng import battle_seeds
        n, skip = search_key.HOLD_BATTLES, search_key.HOLD_SKIP
        self.seeds = [x for x in battle_seeds(skip + n + len(seeds))[skip:] if x not in seeds][:n]
        self.got, self.lucky = {}, {}

    def next(self, key):
        """The places in `seeds` that `key` plays now: as many as it needs in any case, so how many it plays depends on no timing. [] when
        it is decided or some are still played."""
        got = self.got.setdefault(key, [])
        if None in got or self.over(key):
            return []
        n = len(got)
        got += [None] * min(self.need - sum(got), len(self.seeds) - self.need + 1 - got.count(False))
        return list(range(n, len(got)))

    def add(self, key, k, result):
        self.got[key][k] = result == 1

    def over(self, key):
        """Whether it is decided, once `next` was asked."""
        got = self.got[key]
        return None not in got and (sum(got) >= self.need or got.count(False) > len(self.seeds) - self.need)

    def sure(self, key):
        got = self.got.get(key)
        return got is not None and None not in got and sum(got) >= self.need

    def forget(self):
        """Without the battles that were cancelled: a later search may ask again."""
        for got in self.got.values():
            if None in got:
                del got[got.index(None):]

    def row(self, key):
        """What a saved row says of it: {"confirm": {"wins", "seeds"}}, or {} when it played none."""
        got = self.got.get(key)
        return {"confirm": {"wins": sum(got), "seeds": len(got)}} if got else {}


def first_wins(ex, order, seeds, progress, held, site="screen"):
    """OPT-82: the placements `order` [(stage, group, rule, team, slots)] up to the first of each stage that wins every seed and holds
    (`held`, a `Held`). Each plays the first seed, one that wins it at once the others too, and one that wins all its confirmation (with no
    `seeds` every one does: they have won them). The battles go to the pool in this order, and what comes after
    a known winner of its stage is cancelled. Returns ({(stage, team, slots): [(result, damage, ms) per seed played]}, {stage:
    the key of its winner}) with nothing that comes after the winner, so neither the workers nor the time a battle takes change it."""
    todo, rest, got, won, flying, had = iter(range(len(order))), [], {}, {}, {}, set(held.got)  # won: {stage: the winner's place in `order`}
    room = 2 * getattr(ex, "_max_workers", 1)  # as many wait as play, so that no worker does
    key = [(s, tuple(t), tuple(sl)) for s, _, _, t, sl in order]
    every = [*seeds, *held.seeds]

    def late(i):
        return i > won.get(order[i][0], i)

    def go_on(i):
        """Queue what placement i plays next. One that holds ends its stage."""
        nonlocal rest
        r, ks = got[i], ()
        if None in r:
            return
        if len(r) < len(seeds):
            if not r or r[0][0] == 1:
                ks = range(len(r), len(seeds) if r else 1)
                r += [None] * len(ks)
        elif all(x[0] == 1 for x in r):
            ks = [len(seeds) + k for k in held.next(key[i])]
            if held.sure(key[i]):
                won[order[i][0]] = i
                rest = [x for x in rest if not late(x[0])]
                for f in [f for f, (j, _) in flying.items() if late(j)]:
                    f.cancel()
                    del flying[f]
        rest += [(i, k) for k in ks]
    try:
        while True:
            while len(flying) < room:
                if rest:
                    i, k = rest.pop(0)
                    flying[ex.submit(_play_slots, (*order[i], every[k], site if k < len(seeds) else "confirm"))] = i, k
                    continue
                i = next((i for i in todo if not late(i)), None)
                if i is None:
                    break
                got[i] = []
                go_on(i)
            if not flying:
                break
            for f in wait(flying, return_when=FIRST_COMPLETED).done:
                if f not in flying:  # cancelled meanwhile
                    continue
                i, k = flying.pop(f)
                _, _, _, _, res, dmg, ms = f.result()
                if k < len(seeds):
                    progress.tick()
                    got[i][k] = res, dmg, ms
                else:
                    progress.tick(site="confirm")
                    held.add(key[i], k - len(seeds), res)
                go_on(i)
    finally:
        for f in flying:
            f.cancel()
        held.forget()
        for i in got:
            if late(i) and key[i] not in had:  # whether it was judged depends on the workers
                held.got.pop(key[i], None)
    return {key[i]: r for i, r in got.items() if not late(i)}, {s: key[i] for s, i in won.items()}


def in_turns(screen):
    """OPT-82: the placements `screen` [(stage, group, rule, team, slots)] in the order of `first_wins`: stage by stage, the teams take
    turns, and the squares of each come by a hash (as `gamelab.learn.budget` draws: no state, the same on every machine)."""
    teams = {}
    for x in screen:
        teams.setdefault(x[0], {}).setdefault(tuple(x[3]), []).append(x)
    lot = lambda x: hashlib.sha256(f"{x[0]} {[*x[3]]} {[*x[4]]}".encode()).digest()  # noqa: E731
    return [x for of in teams.values() for turn in itertools.zip_longest(*(sorted(xs, key=lot) for xs in of.values()))
            for x in turn if x is not None]


def search_rounds(ex, starts, progress, site=None, first=False):
    """The local searches of `starts` ((stage, group, rule, team, start slots, free, seeds, budget, known score[, prior scores]))
    side by side on the pool: the next placement of each is played on all its seeds (`_play_search`, history site `site` or
    `search`), scored like phase 2 (`_rank`; a host error is a loss), and its score is sent to that start's `local_search_steps`.
    No start waits for another. A worker with nothing to do plays ahead (SIM-23): the placement that a start asks for next when
    the ones being played do not improve it. So the battles played depend on the workers, and the result does not: each start's
    path reads only its own scores. Returns [(best slots, {slots: score})] in the order of `starts`. `progress` counts the
    battles (the caller sets the phase).
    `first` (OPT-82, a `Held`): the searches of a stage end at its first full win that holds, the one with the fewest scored placements,
    then of the earlier start. A start waits for the confirmation of its full win; what plays ahead takes it as not held. Every other start
    of the stage returns its path up to there, so this does not depend on the workers either; a later start whose first placement would
    already be too late has no scores."""
    given = [0] * len(starts)  # placements given to the pool
    workers = getattr(ex, "_max_workers", 0)  # an executor does not say it otherwise; without it nothing is played ahead
    most = [math.inf if st[7] is None else st[7] for st in starts]  # the placements each may score

    def at(i, p):
        return starts[i][0], tuple(starts[i][3]), tuple(p)

    def steps_of(i):
        st = starts[i]
        return local_search_steps(st[4], st[5], most[i], st[8], st[9] if len(st) > 9 else None,
                                  (lambda p: first.sure(at(i, p))) if first else None)
    runs = [steps_of(i) for i in range(len(starts))]
    done, want, results, flying = {}, {}, {}, {}  # results: {(start, slots): [a result or None per seed]}; flying: {future: its place there, or
    # (key, place) of a confirmation, which belongs to every start that waits for it}

    def play(i, p):
        given[i] += 1
        results[i, p] = [None] * len(starts[i][6])
        for k, seed in enumerate(starts[i][6]):
            flying[ex.submit(_play_search, (*starts[i][:4], p, seed, *([site] if site else [])))] = i, p, k

    def score(i, p):
        got = results.get((i, p), [None])
        return None if None in got else _rank([(st, t, sd, res, dmg, ms) for st, t, _, sd, res, dmg, ms in got])[0][1]

    def judged(i, p):
        """`score`, but None and its battles given out while a full win is not confirmed or refused."""
        sc = score(i, p)
        if sc is None or not first or sc.wins < len(starts[i][6]):
            return sc
        for k in first.next(at(i, p)):
            flying[ex.submit(_play_search, (*starts[i][:4], p, first.seeds[k], "confirm"))] = at(i, p), k
        return sc if first.over(at(i, p)) else None

    def go_on(i):
        """Send start i the scores that are there, up to a placement whose battles are not over."""
        try:
            sc = judged(i, want[i]) if i in want else None
            while i not in want or sc is not None:
                want[i] = runs[i].send(sc)
                sc = judged(i, want[i])
        except StopIteration as fin:
            done[i] = fin.value
            want.pop(i, None)
            if first:
                end_stage(i)
        else:
            if (i, want[i]) not in results:
                play(i, want[i])

    def end_stage(i):
        """After a full win of start i that holds: the other starts of its stage go through their scores again, but not past that win."""
        best, scores = done[i]
        if best not in scores or not first.sure(at(i, best)):
            return
        again = [j for j, st in enumerate(starts) if j != i and st[0] == starts[i][0] and len(scores) - (j > i) < most[j]]
        for j in again:
            most[j] = len(scores) - (j > i)
            runs[j] = steps_of(j)
            done.pop(j, None)
            want.pop(j, None)
        for j in again:
            if j not in done and j not in want:  # else an earlier win, found in this loop, has dealt with it
                go_on(j)
        for f in [f for f, where in flying.items() if where[0] in done]:
            f.cancel()
            del flying[f]

    def ahead(i):
        steps, last = steps_of(i), None
        with contextlib.suppress(StopIteration):
            while given[i] < most[i]:  # so a start plays at most twice its budget
                p = steps.send(last)
                if (i, p) not in results:
                    yield p
                last = score(i, p) or Score()  # still being played: taken as no better
    try:
        for i in range(len(starts)):
            go_on(i)
        while want:
            coming = {i: ahead(i) for i in want} if len(flying) < workers else {}
            while coming and len(flying) < workers:
                for i in list(coming)[:workers - len(flying)]:
                    p = next(coming[i], None)
                    if p is None:
                        del coming[i]
                    else:
                        play(i, p)
            over = wait(flying, return_when=FIRST_COMPLETED).done
            for f in [f for f in flying if f in over]:  # in the order they were given out: a set has none
                if f not in flying:  # cancelled meanwhile
                    continue
                where = flying.pop(f)
                if len(where) == 2:
                    first.add(*where, f.result()[4])
                    progress.tick(site="confirm")
                    for i in [i for i, p in want.items() if at(i, p) == where[0]]:
                        if i in want and at(i, want[i]) == where[0]:  # else the win of an earlier one has dealt with it
                            go_on(i)
                    continue
                i, p, k = where
                results[i, p][k] = f.result()
                progress.tick()
                if want.get(i) == p and score(i, p) is not None:
                    go_on(i)
    finally:
        for f in flying:
            f.cancel()
        if first:
            first.forget()
    return [done[i] for i in range(len(starts))]


def open_squares(to_place, pets_of, free_all, pet_start=()):
    """OPT-29/31: {(stage, team): squares front to back} for the teams of `to_place` ((stage, group, rule, team, _)).
    A team whose `pets_of[(stage, team)]` is empty has no camp pet: every square of `free_all[stage]` is theirs. A team
    with fewer pet units than `pet_start` squares (a pet of one unit) holds only the first `len(pets)` squares of
    `pet_start`; its heroes may use the others. READ IN CODE (hu_game_module5.lua AddSelectHero): a one-unit pet takes
    one square and none is held for a missing subordinate. shortcut: putting that pet on `pet_start[0]` is this
    simulator's convention (the client puts it on the lowest empty square or its old one); harmless, because the pet
    phase searches the pet's square. Any other team gets no key."""
    out = {}
    for s, _, _, t, _ in to_place:
        pets = pets_of[(s, tuple(t))]
        if not pets:
            out[(s, tuple(t))] = free_all[s]
        elif len(pets) < len(pet_start):
            out[(s, tuple(t))] = [q for q in free_all[s] if q not in pet_start[:len(pets)]]
    return out


def fewest_pets(lua, teams, rows, tpl):
    """OPT-31: {stage: the smallest number of camp pet units (`team_pets`) any team of `teams` has} for the stages of
    `rows` ({stage: (group, rule, ...)}); 0 where some team has none (as on every stage whose rule plays none), also
    for no teams. The plan's upper screen count follows it. Asked of the engine."""
    out = {}
    for s, r in rows.items():
        least = 0 if not teams else None
        for t in teams:
            subs = sub_tids(tpl, t)
            n = len(team_pets(lua, t, r[1], subs))
            least = n if least is None else min(least, n)
            if not least:
                break
        out[s] = least
    return out


def open_summary(free_of, to_place, pet_stages):
    """OPT-29: (K, M) of the "pet start squares" line: placed teams of the stages in `pet_stages` (rules that play camp
    pets) that got every square (`free_of` keys, (stage, team)), and all placed teams of those stages."""
    return (sum(1 for s, _ in free_of if s in pet_stages), sum(1 for p in to_place if p[0] in pet_stages))


def search_squares(ex, to_place, free, tpl, known, seeds, top, budget, cells=None, progress=None, scores_out=None, after=0,
                   free_of=None, fits=None, pets_of=None, first=False):
    """OPT-18 placement of the teams `to_place` ((stage, group, rule, team, _)): the screen over every subset of the free
    squares (one battle each, the first seed), then `local_search` from the `top` best of it and from the template's
    squares (its score in `known` {(stage, team): score}); `free` {stage: front-to-back free squares}; `tpl` the
    team template (`template_team`: the subordinates are placed like heroes). With `cells` {stage: `square_cells`} a team
    with twins (`twin_heroes`) adds `twin_placements` to the screen (one battle each, the first seed) so they compete for
    the `top` starts (OPT-19). Returns [(stage, team, order, score,
    placements scored, slots, battles)], the order the team's own. `progress` (run_cost.Progress) counts the battles
    of the screen and of each search round. `scores_out`, when given, receives {(stage, team): {slots: score}} of the
    winning start's search (played on all `seeds`), for the pet stage to reuse. `after` the battles (at most) still to
    come after this search, for the progress estimate (the pet stage's). `free_of` {(stage, team tuple): squares front to
    back} replaces `free[stage]` for those teams (OPT-29/31, `open_squares`). `fits` {stage: template} replaces `tpl` for
    those stages (OPT-70, `fit_to_field`), and `pets_of` {(stage, team tuple): its pet units} says which pet start squares
    a team there leaves to its subordinates (`default_slots`).
    `first` (OPT-82, `--place-when needed`, a `Held`): a stage ends at its first full win that holds. The screen is `first_wins` of `in_turns`;
    where it finds one, the stage has no local search, and its other teams keep their best full win of the screen, or the template's
    squares. Else the searches (`search_rounds` with `first`) start from the same placements as without it, and the full wins that did not
    hold are in `first.lucky`, not in the rows. The winner is the first found, not the fastest."""
    progress = progress or run_cost.Progress(interval=0)
    fits = fits or {}
    free_of = free_of or {}
    own = {(s, tuple(t)): free_of.get((s, tuple(t)), free[s]) for s, _, _, t, _ in to_place}
    units = {(s, tuple(t)): len(team_units(tpl, t)) for s, _, _, t, _ in to_place}
    start = {(s, tuple(t)): default_slots(fits.get(s, tpl), t, None if pets_of is None else len(pets_of[(s, tuple(t))]))
             for s, _, _, t, _ in to_place}
    for k, sl in start.items():  # before any battle: the template's squares are free squares
        check_slots(sl, own[k], units[k])
    screen = [(s, g, r, t, sl) for s, g, r, t, _ in to_place
              for sl in screen_placements(own[(s, tuple(t))], units[(s, tuple(t))])]
    for s, g, r, t, _ in to_place:
        seen = {sl for s2, _, _, t2, sl in screen if (s2, t2) == (s, t)}
        extra = []
        for _, e, lai in (twin_heroes(tpl, t) if cells else ()):
            for sl in twin_placements(cells[s], own[(s, tuple(t))], units[(s, tuple(t))], e, lai):
                if sl not in seen:
                    seen.add(sl)
                    extra.append(sl)
        screen += [(s, g, r, t, sl) for sl in extra]
    later = len(to_place) * len(seeds) * (1 + top) * budget  # the search to come, at most
    progress.phase("screen", len(screen) * (len(seeds) if first else 1), later + after, len(screen))
    if first:
        got, won = first_wins(ex, in_turns(screen), seeds, progress, first)
    else:
        got, won = {(s, t, sl): [(res, dmg, ms)] for s, t, sl, _, res, dmg, ms in
                    progress.over(ex.map(_play_slots, [(*x, seeds[0]) for x in screen], chunksize=4))}, {}
    shot = {k: Score().add(*got[k][0]) for k in ((s, tuple(t), sl) for s, _, _, t, sl in screen) if k in got}
    for (s, t, sl), r in got.items() if first else ():
        if len(r) == len(seeds) and all(x[0] == 1 for x in r) and won.get(s) != (s, t, sl):
            first.lucky.setdefault(s, []).append((t, sl, search_key.total(r)))
    starts, out = [], {}
    for s, g, r, t, _ in to_place:
        if s in won:
            _, team, slots = won[s]
            mine = [x[1:] for x in first.lucky.get(s, ()) if x[0] == tuple(t)]
            out[(s, tuple(t))] = ([slots, search_key.total(got[won[s]]), 0] if team == tuple(t) else
                                  [*max(mine, key=lambda x: x[1], default=(start[(s, tuple(t))], known[(s, tuple(t))])), 0])
            continue
        tpl_slots = start[(s, tuple(t))]
        best = sorted((k for k in shot if k[:2] == (s, tuple(t))), key=lambda k: shot[k], reverse=True)
        # sorted is stable: ties keep the subset order
        slots = [tpl_slots] + [k[2] for k in best[:top] if k[2] != tpl_slots]
        starts += [(s, g, r, t, sl, own[(s, tuple(t))], seeds, budget, known[(s, tuple(t))] if sl == tpl_slots else None)
                   for sl in slots]
    progress.phase("search", len(starts) * budget * len(seeds), after, len(starts) * len(seeds))
    done = search_rounds(ex, starts, progress, first=first)
    for i, (s, _, _, t, _, _, _, _, kn) in enumerate(starts):
        sl, scores = done[i]
        if not scores:  # its first placement came after the win of its stage
            continue
        p = out.setdefault((s, tuple(t)), [sl, scores[sl], 0])
        p[2] += len(scores) - (kn is not None)
        if worth(first, s, t, sl, scores[sl]) > worth(first, s, t, *p[:2]):
            p[:2] = sl, scores[sl]
        if scores_out is not None and p[0] == sl:
            scores_out[(s, tuple(t))] = scores
    placed = []
    for s, _, _, t, _ in to_place:
        shown = [r for k, r in got.items() if k[:2] == (s, tuple(t))]
        slots, score, local = out[(s, tuple(t))]
        placed.append((s, tuple(t), tuple(t), score, len(shown) + local, slots,
                       sum(map(len, shown)) + local * len(seeds)))
    return placed


def worth(held, stage, order, slots, score):
    """What decides between two placements: a full win that holds (`held`, a `Held` or None) comes first, then the score."""
    return bool(held and held.sure((stage, tuple(order), tuple(slots)))), score


def pet_placements(slots, n_pets, squares):
    """Every ordered assignment of `n_pets` pet units (pet, then its subordinate) to the squares of `squares` that
    `slots` (the other units') do not hold, as long tuples `slots + pet squares`, in `itertools.permutations` order of
    the `squares` list (front to back). OPT-27."""
    spare = [q for q in squares if q not in slots]
    return [tuple(slots) + p for p in itertools.permutations(spare, n_pets)]


def search_pets(ex, placed, tpl, pets_of, free_all, seeds, top, budget, rows, progress=None, later=0, hero_scores=None,
                fits=None, first=False):
    """OPT-27 pet stage of the squares search. For each team of `placed` ((stage, team, order, score, placements, slots,
    battles), the hero-phase result with short `slots`) whose `pets_of[(stage, order)]` has pet units: the base is the
    hero squares plus the pets' start squares (score known); every other `pet_placements` over `free_all[stage]`
    is screened on `seeds[0]` (site pet-screen; none when `top` is 0), then `local_search` over all squares starts
    from the base and from the `top` best screened, on all `seeds` with `budget` placements each (site pet-search).
    Only a strictly better score replaces the base. `rows` {stage: (group, rule, ...)}. Returns (placed with long
    squares for these teams and their placements and battles added, {(stage, order): {"start": the base's score,
    "final": the result's score, "from": the winning start's squares or None for the base, "placements",
    "battles", "reused"}}). `hero_scores` {(stage, order): {short slots: score}} (`search_squares` `scores_out`; same
    seeds, rule and template) are known for the base search, re-keyed as `slots + start` squares: such a placement is
    not played again ("reused"; "placements" and "battles" count only what this stage played, the hero phase counted
    the rest; the path and result are unchanged). `progress` (run_cost.Progress) counts the screen (phase pet-screen) and the search rounds
    (`search_rounds`, phase pet-search); `later` the battles still to come after this stage. `fits` as in
    `search_squares`, `first` as in `search_rounds`: where a team of the stage came with a full win, which has not held, only one that holds
    takes the place of a base, so that the result is else the one of a search that ended there. Deterministic."""
    progress = progress or run_cost.Progress(interval=0)
    jobs = []
    for s, t, order, sc, n, sl, b in placed:
        pets = tuple(pets_of.get((s, order), ()))
        if not pets:
            continue
        start = tuple((fits or {}).get(s, tpl)["pet_start"])[:len(pets)]
        base = tuple(sl) + start
        check_slots(base, free_all[s], len(sl) + len(pets))
        prior = {tuple(k) + start: v for k, v in (hero_scores or {}).get((s, tuple(order)), {}).items()}
        jobs.append((s, rows[s][0], rows[s][1], tuple(order), tuple(sl), base, pets, sc, prior))
        if first:  # the same placements, now with the squares of the pets
            first.got.update({(s, k[1], k[2] + start): v for k, v in first.got.items() if k[:2] == (s, tuple(order)) and len(k[2]) == len(sl)})
    won = {p[0] for p in placed if first and p[3].wins >= len(seeds)}
    screen = [(s, g, r, o, c, seeds[0], "pet-screen") for s, g, r, o, sl, base, pets, _, _ in jobs if top > 0
              for c in pet_placements(sl, len(pets), free_all[s]) if c != base]
    shot = {}
    # the search to come, at most: run_cost's bound, len(jobs) x (1 + top) starts x budget x seeds
    progress.phase("pet-screen", len(screen), later + len(jobs) * (1 + top) * budget * len(seeds))
    for s, t, c, _, res, dmg, ms in progress.over(ex.map(_play_slots, screen, chunksize=4)):
        shot[(s, t, c)] = Score().add(res, dmg, ms)
    starts, info, out = [], {}, {}
    for s, g, r, o, sl, base, pets, known, prior in jobs:
        best = sorted((k for k in shot if k[:2] == (s, o)), key=lambda k: shot[k], reverse=True)  # stable: ties keep order
        n_screen = sum(k[:2] == (s, o) for k in shot)
        info[(s, o)] = {"start": known, "from": None, "placements": n_screen, "battles": n_screen, "reused": 0}
        out[(s, o)] = (base, known)
        starts += [(s, g, r, o, c, free_all[s], seeds, budget, known if c == base else None, prior if c == base else None)
                   for c in [base] + [k[2] for k in best[:top]]]
    bases = {(j[0], j[3]): j[5] for j in jobs}
    progress.phase("pet-search", len(starts) * budget * len(seeds), later, len(starts) * len(seeds))
    for st, (c, scores) in zip(starts, search_rounds(ex, starts, progress, "pet-search", first)):
        s, t = st[0], st[3]
        if not scores:  # its first placement came after the win of its stage
            continue
        i, sc = info[(s, t)], scores[c]
        reused = sum(1 for k in scores if st[9] and k in st[9] and not (st[8] is not None and k == st[4]))
        n = len(scores) - (st[8] is not None) - reused
        i["reused"] += reused
        i["placements"] += n
        i["battles"] += n * len(seeds)
        new = worth(first, s, t, c, sc)
        if new > worth(first, s, t, *out[(s, t)]) and (new[0] or s not in won):
            out[(s, t)], i["from"] = (c, sc), (None if st[4] == bases[(s, t)] else st[4])
    new = []
    for s, t, order, sc, n, sl, b in placed:
        if (s, tuple(order)) not in info:
            new.append((s, t, order, sc, n, sl, b))
            continue
        c, best = out[(s, tuple(order))]
        i = info[(s, tuple(order))]
        i["final"] = best
        new.append((s, t, order, best, n + i["placements"], c, b + i["battles"]))
    return new, info


def _evaluate(stage, group, rule, seeds):
    """Order -> its Score over `seeds` on this worker's runtime, scored like phase 2 (_rank)."""
    def evaluate(order):
        return _rank(_battle((stage, group, rule, order, seed)) for seed in seeds)[0][1]
    return evaluate


def _place(task):
    """(stage, group, rule, team, seeds) -> (stage, team, best order, its score, orders played)."""
    from gamelab.sim.optimize import place
    stage, group, rule, team, seeds = task
    with _site("swap"):
        order, scores = place(team, _evaluate(stage, group, rule, seeds))
    return stage, tuple(team), order, scores[order], len(scores)


def _play_artifact(task):
    """(artifact, stage, group, rule, team, seed[, slots]) -> (artifact, stage, team, seed, result, damage, ms)."""
    with _site("artifact"):
        return (task[0], *_battle(task[1:6] + (task[0],) + task[6:]))


def artifact_candidates(owned, season_of, template_id, given=None):
    """[(artifact id, level)] to try: `given` ids (each must be owned), else the owned ones of the template
    artifact's season (the formation offers only the client season's; module docstring). Sorted by id."""
    if given:
        missing = [a for a in given if a not in owned]
        if missing:
            raise ValueError(f"artifacts not owned: {missing}")
        return [(a, owned[a]) for a in sorted(set(given))]
    season = season_of.get(template_id)
    return sorted((a, lv) for a, lv in owned.items() if season is not None and season_of.get(a) == season)


def best_artifacts(results, prefer=None):
    """_play_artifact results -> {(stage, order): [(artifact, Score, host errors)]}, best first, scored like
    phase 2 (a host error is a loss with no damage, counted apart so it is not read as one). Ties go to `prefer`
    (the template's artifact), then to the lower id: when no candidate changes the result (e.g. a group with
    `NoLeaderSkill`, where _GetTeamFairies skips the artifact), the template's stays first instead of the lowest id."""
    score, errors = {}, Counter()
    for art, stage, order, _, res, dmg, ms in results:
        score[(stage, order, art)] = score.get((stage, order, art), Score()).add(res, dmg, ms)
        errors[(stage, order, art)] += res is None
    out = {}
    for (stage, order, art), sc in sorted(score.items(), key=lambda x: x[0][2]):
        out.setdefault((stage, order), []).append((art, sc, errors[(stage, order, art)]))
    for v in out.values():
        v.sort(key=lambda x: (x[1], x[0][0] == prefer), reverse=True)  # stable: then the lower id
    return out


def best_orders(results):
    """_battle results of every order of each team -> {(stage, frozenset(team)): (best order, Score, orders)},
    scored like phase 2 (_rank); ties keep the order played first (permutations start at the pool order)."""
    score = {}
    for stage, order, _, res, dmg, ms in results:
        score[(stage, order)] = score.get((stage, order), Score()).add(res, dmg, ms)
    best = {}
    for (stage, order), sc in score.items():
        key = (stage, frozenset(order))
        o, b, n = best.get(key, (order, sc, 0))
        best[key] = (order, sc, n + 1) if sc > b else (o, b, n + 1)
    return best


def artifact_rows(lua, ids):
    """{artifact id: (SeasonType, config DisplayName)} from the `Fairy` config (absent ids are left out)."""
    get = lua.eval("""function(id)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Fairy') end)
      local r = ed.getDataTable('Fairy')[id]
      if not r then return nil end
      return r.SeasonType, r.DisplayName or ''
    end""")
    rows = {}
    for i in ids:
        r = get(i)
        if r is not None:
            rows[i] = r
    return rows


def stage_rows(stage_ids, lua=None):
    from gamelab.sim import host
    if lua is None:
        lua = host.new_runtime()
        host.load(lua)
    get = lua.eval("""function(id)
      pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
      local r = config.StageTable[id]
      if not r then return nil end
      local f = ed.lookupBattleConfig('BattleGroup', 'FieldIDs', r.BattleGroupID)
      return r.BattleGroupID, r.BattleAttrRuleID, r.StageLineType, r.DisplayName, f and #f or 0
    end""")
    rows = {}
    for s in stage_ids:
        r = get(s)
        if r is None:
            sys.exit(f"stage {s} is not in the Stage config")
        if r[4] != 1:  # each field is its own round (host.stage rejects these too); one round is played here
            sys.exit(f"stage {s}: BattleGroup {r[0]} has {r[4]} fields; only single-field groups are supported")
        rows[s] = r[:4]
    return rows


def parse_battle(spec):
    """`--battle GROUP[:RULE]` -> (group, rule), rule 0 when left out; ValueError on anything else (`1:`, `:0`, `a:b`,
    `1:2:3`)."""
    parts = spec.split(":")
    if len(parts) > 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f"--battle {spec!r}: expected GROUP or GROUP:RULE, two whole numbers")
    return int(parts[0]), int(parts[1]) if len(parts) == 2 else 0


DREAM_HUNT_MODE = 94


def need_hotupdate_pack(what, fail):
    """Mode 94 (Dream Hunt) reproduces only on the hot-update pack: on the default work folder's pack a recorded round
    alone differs from the recording and one round raises in the engine (MEASURED; docs/sim/rules.md
    "Scripts by battle-server version"). Follows `tools.multi_field` and `tools.mode_smoke`: `GAMELAB_WORK_DIR` unset
    is pointed at the hot-update folder (`use_hotupdate_pack`), and a folder that is not the hot-update pack's refuses
    through `fail(message)` (`ap.error` or exit 2), naming the pack. `what` names the option or mode."""
    from gamelab import packs
    from gamelab.paths import work_dir
    from tools import capture_coverage as cc
    from tools.mode_smoke import use_hotupdate_pack
    use_hotupdate_pack()
    want = packs.folder(packs.DEFAULT, cc.main_work())
    if work_dir().resolve() != want.resolve():
        fail(f"{what} plays only on the {packs.DEFAULT} pack: set GAMELAB_WORK_DIR to its folder "
             f"({want.name}) or leave it unset")


def group_info(lua, group):
    """(BattleGroup.Mode or None when the group is not in the config, how many fields it has) (OPT-32)."""
    mode, n = lua.eval("""function(g)
      local f = ed.lookupBattleConfig('BattleGroup', 'FieldIDs', g)
      return ed.lookupBattleConfig('BattleGroup', 'Mode', g), f and #f or 0
    end""")(group)
    return mode, n


def battle_rows(lua, specs, kind, field=None):
    """(rows {group: (group, rule, kind, str(group))}, the groups' common Mode) for `--battle` specs (the stage rows'
    shape: the group stands where a stage ID does); sys.exit on a repeated or unknown group, a group of more than one
    field (unless `field`, `--battle-field K`, is given: every group then needs K fields, else exit 2 naming the group),
    or groups of different Mode, before any battle."""
    rows, modes = {}, {}
    for spec in specs:
        group, rule = parse_battle(spec)
        if group in rows:
            sys.exit(f"--battle: group {group} is given twice")
        mode, n = group_info(lua, group)
        if mode is None:
            sys.exit(f"--battle: BattleGroup {group} is not in the game's config")
        if field is not None and field > n:
            print(f"--battle-field {field}: BattleGroup {group} has {n} fields", file=sys.stderr)
            sys.exit(2)
        if n != 1 and field is None:
            sys.exit(f"--battle: BattleGroup {group} has {n} fields; only single-field groups are supported"
                     " (--battle-field K plays field K of a multi-field group)")
        rows[group], modes[group] = (group, rule, kind, str(group)), mode
    if len(set(modes.values())) > 1:
        sys.exit(f"--battle: groups of different BattleGroup.Mode {modes}: run them separately")
    return rows, next(iter(modes.values()))


# (option, attribute) of the options that decide the result, in the order run_argv writes them; `workers` only
# decides how fast, so it is not in RESULT_OPTIONS; `buff_date` is not either: what it resolves to (the buff played)
# is in tools.stage_pngs's key instead, so `now` and today's date share one
RUN_OPTIONS = (("--extra", "extra"), ("--seeds", "seeds"), ("--ults", "ults"), ("--phase1-seeds", "phase1_seeds"),
               ("--top", "top"), ("--size", "size"), ("--place-when", "place_when"), ("--place", "place"),
               ("--place-search", "place_search"),
               ("--place-top", "place_top"), ("--place-moves", "place_moves"),
               ("--pet-search", "pet_search"), ("--pet-top", "pet_top"),
               ("--buff-date", "buff_date"), ("--artifacts", "artifacts"), ("--account", "account"), ("--uid", "uid"),
               ("--account-from", "account_from"), ("--what-if", "what_if"), ("--score", "score"), ("--pool", "pool"),
               ("--workers", "workers"), ("--history", "history"), ("--battle-field", "battle_field"),
               ("--search-order", "search_order"), ("--search-budget", "search_budget"), ("--search-further", "search_further"),
               ("--lower-formations", "lower_formations"), ("--ended-hires", "ended_hires"), ("--seed-from", "seed_from"), ("--seed-max", "seed_max"))
# `score` and `pool` decide the result but are left out of the result key and the --json inputs at their defaults
# (`win`, no pool: `NON_DEFAULTS`), so the option part of the key is unchanged. Results saved before OPT-32 do NOT keep
# their key: `result_key` hashes `code_digest()`, which changed with OPT-32's code
# `history` neither: whether battles are logged (OPT-21) changes no result
# `uid` neither: the account played (its uid and parts; the login and template times and folders are not) is in tools.stage_pngs's key; `account_from` too
RESULT_OPTIONS = tuple(a for _, a in RUN_OPTIONS if a not in ("workers", "buff_date", "uid", "account_from", "history", "seed_from", "seed_max",
                                                            "lower_formations", "ended_hires"))
# `lower_formations` neither: with and without them a stage ends at a team that wins every seed, and both results are valid (OPT-82)
# `ended_hires` neither: the key holds the heroes that it comes to, `ended` of tools.stage_pngs.result_key
# `seed_from`/`seed_max` neither: the key holds what they resolve to (the record formations, tools.lineup_seeds.key_part)

NON_DEFAULTS = {"score": "win", "pool": None, "battle_field": None, "search_order": None, "search_budget": None,
                "search_further": "on"}


def non_default_options(args):
    """The options of NON_DEFAULTS where `args` differs from the defaults (for the result key and the --json inputs; the history
    options hold all of RESULT_OPTIONS). An order of teams is named by its hash (`budget.label`), never by its path."""
    out = {a: getattr(args, a) for a, d in NON_DEFAULTS.items() if getattr(args, a, d) != d}
    if "search_order" in out:
        out["search_order"] = budget.label(out["search_order"])
    return out


# OPT-28: a named effort is a bundle of the five placement options; it is expanded (resolve_effort) before any key or
# run_argv, so `--effort` is not a result option and the key holds only the resolved values. `thorough` is what the
# options defaulted to before OPT-28.
EFFORTS = {
    "quick": {"place_when": "needed", "place_search": "squares", "place": 1, "place_top": 2, "place_moves": 20},
    "standard": {"place_when": "needed", "place_search": "squares", "place": 3, "place_top": 10, "place_moves": 100},
    "thorough": {"place_when": "always", "place_search": "squares", "place": 3, "place_top": 10, "place_moves": 100},
}
DEFAULT_EFFORT = "standard"


def resolve_effort(ns):
    """Fill every placement option left at None from `ns.effort`, and set `ns.effort` to the effort's name, or
    `custom` when an explicitly given value differs from the effort's."""
    ns.effort = ns.effort or DEFAULT_EFFORT
    base = EFFORTS[ns.effort]
    custom = False
    for k, v in base.items():
        cur = getattr(ns, k)
        if cur is None:
            setattr(ns, k, v)
        elif cur != v:
            custom = True
    if custom:
        ns.effort = "custom"
    return ns


def damage_place_when(ns, after_fit=False):
    """A score of `VALUE_SCORES` with `--place-when` left unset: `always` (every battle counts as a win, so
    `needed` would place nothing). With --fit the chosen effort sets it: called again after `set_effort`."""
    if ns.score in VALUE_SCORES and (ns.fit is None or after_fit) and (ns.place_when is None or after_fit):
        ns.place_when = "always"
        print(f"--score {ns.score}: --place-when resolves to always")


def check_fit(ap, ns):
    """`--fit MINUTES` (OPT-28 step 6) is a usage error with 0 or less, and with `--effort` or any of the five placement
    options: the allowance picks the effort, so nothing else may. Call it before `resolve_effort`."""
    if ns.fit is None:
        return
    if ns.fit <= 0:
        ap.error("--fit must be more than 0 minutes")
    given = [f"--{a.replace('_', '-')}" for a in ("effort", *PLAN_OPTIONS) if getattr(ns, a) is not None]
    if given:
        ap.error(f"--fit picks the effort: it cannot be combined with {', '.join(given)}")


def resolve_seed_from(ns):
    """OPT-30 step 7: `--seed-from auto` (the default) becomes `records` when the squares search places 1 or more teams
    and there is no --flip, else `none`; call it after `resolve_effort`. `ns.seed_from_default` says whether the value
    came from the default. Everything downstream sees only `records` or `none`."""
    if hasattr(ns, "seed_from_default"):  # already resolved
        return ns
    ns.seed_from_default = ns.seed_from == "auto"
    if ns.seed_from_default:
        ok = ns.place_search == "squares" and ns.place >= 1 and not getattr(ns, "flip", False)
        ns.seed_from = "records" if ok else "none"
    return ns


def check_seed_options(ap, ns):
    """Reject the combinations of --seed-from/--seed-max that cannot work (`ap.error`, exit code 2): records need the
    squares search with at least one placed team, and no --flip (a namespace without `flip` is tools.stage_pngs's).
    An `auto` seed-from is resolved first (`resolve_seed_from`), so only an explicit `records` can be rejected."""
    resolve_seed_from(ns)
    if ns.seed_max < 0:
        ap.error("--seed-max must be 0 or more")
    if ns.seed_from == "records":
        if ns.place_search != "squares" or ns.place < 1:
            ap.error("--seed-from records needs --place-search squares and --place 1 or more")
        if getattr(ns, "flip", False):
            ap.error("--seed-from records does not go with --flip")


def set_effort(ns, name):
    """Make `ns` the effort `name`: the five options and `effort` from EFFORTS (used by --fit once it chose)."""
    for k, v in EFFORTS[name].items():
        setattr(ns, k, v)
    ns.effort = name


def effort_totals(args, tpl, teams, stages, free, size, n_arts, rates_path, free_all=None, records=None, fewest=None,
                  left=None, further=0, lower=None):
    """(totals, source) for `run_cost.choose`: {effort: (low_seconds, high_seconds)} for every effort, by the same
    count and estimate the plan uses (rates from `rates_path` for this host, else the reference rates; `source` says
    which)."""
    rates, source = run_cost.load_rates(rates_path, run_cost.host_key())
    opts = {"seeds": args.seeds, "phase1_seeds": args.phase1_seeds, "top": args.top, "size": size,
            "pet_search": args.pet_search, "pet_top": args.pet_top, **record_opts(args, records), "further": further,
            "lower": [len(v) for v in (lower or {}).values()]}
    out = {}
    for name, eff in EFFORTS.items():
        o = {**opts, **eff}
        c = run_cost.count(plan_shape(tpl, teams, stages, free, args.top, o["place"], n_arts, free_all, records, fewest,
                                     left), o)
        out[name] = tuple(run_cost.estimate(c, rates, args.workers)["total"])
    return out, source


def fit_lines(minutes, totals, source, allowance_note=""):
    """The lines `--fit` prints: the choice and each effort's estimate."""
    name, why = run_cost.choose(minutes, totals)
    lines = [f"fit {minutes:g} min{allowance_note}: {why} (rates: {source})"]
    for n in run_cost.FIT_CANDIDATES:
        if n not in totals:
            continue
        lo, hi = totals[n]
        t = run_cost._dur(lo) if round(lo) == round(hi) else f"{run_cost._dur(lo)} to {run_cost._dur(hi)}"
        lines.append(f"  fit estimate, {n}: {t}")
    return name, lines


def teams_to_place(ranked, place, place_when, n_seeds):
    """The teams of one stage's phase-2 `ranked` ([(team, Score)], best first) whose slots are searched:
    the best `place`; with `needed`, none when the best team already wins every seed, whatever its time (a host error
    is a loss, as in _rank, so it never makes a team look won)."""
    if place <= 0:
        return []
    if place_when == "needed" and ranked and ranked[0][1].wins >= n_seeds:
        return []
    return [t for t, _ in ranked[:place]]


def pets_to_search(placed, place_when, n_seeds, first=None):
    """The stages (sorted) of `placed` whose pet stage runs. `always`: every stage in `placed`; `needed`: only the
    stages where no placed row wins every seed (row[3] is its Score), and holds when there is a `Held` `first`, as
    `teams_to_place` skips such a stage's placement."""
    stages = sorted({p[0] for p in placed})
    if place_when != "needed":
        return stages
    return [s for s in stages if not any(
        p[0] == s and p[3].wins >= n_seeds and (not first or first.sure((s, tuple(p[2]), tuple(p[5])))) for p in placed)]


def pet_later(counts):
    """The pet stage's battles still to come, at most, from the plan's `counts` (`run_cost.count`): its screen plus its
    search; 0 when the run has no pet sites. What the progress's "time left" adds while the hero phase runs."""
    return sum((counts.get(k) or {}).get("at_most") or 0 for k in ("pet-screen", "pet-search"))


def pet_skip_lines(placed, searched, pets_of):
    """One line per stage of `placed` that is not in `searched` (the stages `pets_to_search` returned) and where some
    placed team has pets (`pets_of[(stage, order)]` non-empty): a stage without pets has nothing to skip."""
    has = {p[0] for p in placed if pets_of.get((p[0], p[2]))}
    return [f"stage {s} pet squares: skipped, a placed team wins every seed (--place-when always searches them)"
            for s in sorted(has) if s not in searched]


def add_run_options(ap):
    """The options of a run (everything but the captures, the stages and `--json`): tools.stage_pngs takes the same."""
    ap.add_argument("--extra", type=int, default=0, help="add the N strongest owned heroes outside the record pool")
    ap.add_argument("--workers", type=int, default=None,
                    help="worker processes (default: GAMELAB_WORKERS, else min(cores, half the memory / 256 MiB))")
    ap.add_argument("--history", choices=("on", "off"), default="on",
                    help="log every battle played to the history store (tools.history, OPT-21); off: log nothing")
    ap.add_argument("--seeds", type=int, default=3, help="seeds for the final ranking (phase 2)")
    ap.add_argument("--ults", choices=("backstage", "auto"), default="backstage",
                    help="backstage: the auto-battle button (server-run); auto: the Battle button with auto ults")
    ap.add_argument("--phase1-seeds", type=int, default=1,
                    help="seeds every team plays in phase 1 (the first of the phase-2 seeds; SIM-6: one seed misses"
                         " teams that win most seeds but lose the capture's)")
    ap.add_argument("--top", type=int, default=20, help="teams replayed in phase 2")
    ap.add_argument("--size", type=int, default=5)
    ap.add_argument("--fit", type=float, default=None, metavar="MINUTES",
                    help="pick standard when its upper time estimate fits MINUTES, else quick; never thorough (OPT-28; not with --effort or"
                         " the placement options; stage_pngs: minutes for all stages to search)")
    ap.add_argument("--effort", choices=tuple(EFFORTS), default=None,
                    help="how hard to search the placement (OPT-28): sets --place-when, --place-search, --place,"
                         " --place-top and --place-moves unless given (default standard); thorough = the settings before OPT-28")
    ap.add_argument("--seed-from", choices=("auto", "none", "records"), default="auto",
                    help="records (OPT-26): each server-record formation of the stage's group, fitted to this account,"
                         " is a placement candidate on its own squares; none: no record candidates; auto (default,"
                         " OPT-30): records when --place-search is squares, --place is 1 or more and there is no"
                         " --flip, else none. Not set by --effort")
    ap.add_argument("--seed-max", type=int, default=3,
                    help="with --seed-from records: how many of the best record candidates get a local square search."
                         " Not set by --effort")
    ap.add_argument("--lower-formations", choices=("on", "off"), default="on",
                    help="OPT-82: with --stage, --place-when needed and --place-search squares: on a stage that needs placement try first the"
                         " formations of this account that won every seed on lower stages of the line (default on); off: search at once")
    ap.add_argument("--ended-hires", type=hire_list, default=None, metavar="T1,T2,...|none",
                    help="OPT-82: with --stage and --place-when needed: the hired heroes whose hire has ended, so that no team with one"
                         " ends the search (default: those whose hire ended by --buff-date, a date from its 00:00 UTC)")
    ap.add_argument("--battle-field", type=int, default=None, metavar="K",
                    help="with --battle: play field K (1-based) of a multi-field group, one round with its own team "
                         "(OPT-47 step 9). K of 2 or more always runs on the hot-update pack (the runtime pack is chosen "
                         "before the group's mode is known); mode 94 (Dream Hunt) is only correct there, other "
                         "multi-field modes are untested on the default pack. K of 1 is the same as no option")
    ap.add_argument("--score", choices=("win", *VALUE_SCORES), default="win",
                    help="win (default): rank by wins, then the lower battle time of the won seeds, then damage"
                         " (OPT-65); damage: every played battle counts as a win with no time, so the ranking is by"
                         " damage (Dream Realm); kills and survival: the same by the kill count or the battle's"
                         " milliseconds (Heroic Gauntlet; with --battle only); --place-when then defaults to always")
    ap.add_argument("--pool", default=None, metavar="T1,T2,...",
                    help="the hero pool is exactly these heroes (tids of the roster) in this order; not with --extra")
    ap.add_argument("--search-order", default=None, metavar="speed|simple|FILE",
                    help="SIM-23: play the teams of phase 1 in this order: speed or simple, from the stored searches of earlier"
                         " stages of the line, or a file of scores (gamelab.learn.budget). It changes no result")
    ap.add_argument("--search-budget", type=int, default=None, metavar="N",
                    help="SIM-23: with --search-order, play only the first N teams of it, a tenth of them drawn at random. A stage"
                         " whose line has fewer than three complete searches on earlier stages, or drawn as an audit (one in"
                         " ten), is still played in full")
    ap.add_argument("--search-further", choices=("on", "off"), default="on",
                    help="with --search-budget: on (default) plays the next N teams, and so on up to all of them, while no team"
                         " wins every seed; off: stop after N, and a stage without such a team is no result (`partial`)")
    ap.add_argument("--place-when", choices=("always", "needed"), default=None,
                    help="always: place the best teams of every stage; needed: only a stage where no team wins every"
                         " seed (default from --effort)")
    ap.add_argument("--place", type=int, default=None,
                    help="search the slot order of the N best teams (0 = off; default from --effort)")
    ap.add_argument("--place-search", choices=("all", "swap", "squares"), default=None,
                    help="squares (default, OPT-18): screen every set of squares, then local search over squares and"
                         " order; all: every order on the template's squares; swap: pairwise-swap search (OPT-2"
                         " place())")
    ap.add_argument("--place-top", type=int, default=None,
                    help="squares search: screened placements (best first) the local search starts from")
    ap.add_argument("--place-moves", type=int, default=None,
                    help="squares search: placements one local search may score before it stops")
    ap.add_argument("--pet-search", choices=("squares", "off"), default="squares",
                    help="squares (default, OPT-27): after the squares search, place each team's camp pets too (a"
                         " screen of their squares, then a local search over all units); off: pets stay on their"
                         " start squares. Only with --place-search squares")
    ap.add_argument("--pet-top", type=int, default=2,
                    help="pet stage: screened pet placements (best first) the local search starts from, besides"
                         " the hero phase's result")
    ap.add_argument("--buff-date", default="auto", help="date of the phase's daily buff: auto (default: now on Apex"
                    " lines, none on regular lines 2 and 3), now, template (the capture's own) or YYYY-MM-DD"
                    " (tools.phase_buff)")
    ap.add_argument("--artifacts", help="artifact (Fairy) ids to try on the placed teams, comma-separated (default:"
                    " the owned ones of the template artifact's season; 'none' = keep the template's)")
    ap.add_argument("--account", choices=("newest", "login", "template"), default="newest",
                    help="newest (default): the player-wide battle parts (equipment, pets, talents, avatars, artifact"
                         " level) from the newest login reply when it is later (server time) than the battle"
                         " template, else the template's; login: always the login's; template: always the"
                         " template's (before OPT-17)")
    ap.add_argument("--uid", type=int, help="the account to play when the captures hold several (default: the one"
                                            " account in them); only templates of that account are used")
    from tools import accounts
    accounts.add_argument(ap)
    ap.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="OPT-36: where the login reply comes from besides the captures: auto (default) = the fetch"
                         " sessions under records/sessions and modes/state beside the captures' work folder (the"
                         " newest login by server time is played; their templates and records are not used); none ="
                         " the captures only; DIR (repeatable) = those folders. An offline-server run is refused")
    ap.add_argument("--what-if", action="append", metavar="SPEC",
                    help="OPT-20: play a roster hero upgraded, HERO:field=value[,...] (epLevel=+10, exclusiveLevel=20,"
                         " gems=12:8 or none, quality=13,awakenLevel=1,...); repeatable; tools.what_if says the rules")


def run_flips(ex, picks, rows, seeds, roster, rules, ctx, args, shown=None):
    """OPT-20: `picks` {stage: (team, slots or None)} -> {stage: flip document}; prints each table (tools.what_if.flip).
    `shown` gets the rows that are printed, as (stage, team, slots, None, changed heroes): `main`'s `row`."""
    docs = {}
    for s_, (order, slots) in picks.items():
        t0 = time.monotonic()
        base, ranked, battles = what_if.flip(ex, _play_hero, s_, rows[s_][0], rows[s_][1], order, slots, seeds[:args.flip_seeds],
                                             roster, rules, ctx, args.flip_down)
        what_if.print_flip(s_, order, base, ranked, len(seeds[:args.flip_seeds]), battles, time.monotonic() - t0,
                           args.flip_top)
        if shown is not None:
            shown += [(s_, order, slots, None, ()), *((s_, order, slots, None, ((r["hero"], r["new"]),)) for r in ranked[:args.flip_top])]
        docs[s_] = {"team": list(order), "slots": list(slots) if slots else None, "seeds": len(seeds[:args.flip_seeds]),
                    "base": {"wins": base[0], "damage": base[1]}, "battles": battles, "down": args.flip_down,
                    "candidates": [{k: v for k, v in r.items() if k not in ("cost", "new")} for r in ranked]}
    return docs


def what_if_doc(applied):
    return [{"spec": spec, "changes": ap_.changes, "warnings": ap_.warnings,
             "cost": [[t, i, a] for (t, i), a in sorted(ap_.cost.items())], "unresolved": ap_.unresolved}
            for spec, ap_ in applied]


def write_json(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1)
    print(f"saved {path}")


def parse_hero(spec):
    return int(spec.partition(":")[0])


def run_argv(ns):
    """The command line (without captures, stages and --json) that gives the options of `ns` back."""
    out = []
    for flag, attr in RUN_OPTIONS:
        v = getattr(ns, attr)
        if attr == "what_if":  # repeatable: one flag per spec, in the canonical order of the result key
            for spec in what_if.check_syntax(v or []):
                out += [flag, spec]
        elif attr == "account_from":  # repeatable (folders); not a result option
            for a in v or []:
                out += [flag, str(a)]
        elif v is not None and NON_DEFAULTS.get(attr, object()) != v:
            out += [flag, str(v)]
    return out


def history_run(args, tool, argv, meta, stages):
    """The battle history's run for this process (OPT-21): None when `--history off`; else the spools of earlier runs
    are swept in and a new run starts. A run on LuaJIT stores nothing before `Run.confirmed`. It names its engine in the run's options (`luajit.stamp`), because the engine
    digest of a stored battle is a hash that does not say which engine it is (`tools.frontier.stage_rows` asks). `meta` is the run's metadata dict or a function that builds it (called only
    when history is on). Any failure is one warning and None (no history, the run goes on)."""
    if args.history == "off":
        return None
    try:
        history.sweep()
        meta = meta() if callable(meta) else meta
        if luajit.stamp():
            meta = {**meta, "options": {**(meta.get("options") or {}), **luajit.stamp()}}
        return history.start_run(tool, argv, meta, stages, **({"unconfirmed": True} if luajit.stamp() else {}))
    except Exception as e:
        _warn("is off", e)
        return None


def history_finish(run):
    """Merge `run`'s spools into the store and print the counts. A failure is a warning; the spool stays for the next
    sweep."""
    if run is None:
        return
    try:
        print(history.summary(run.finish()))
    except Exception as e:
        _warn("merge failed (the spool stays for the next run)", e)


def _history_meta(account, tpl_hash, digest, ults, played, args, seeds, audit=None):
    """`audit`: {stage: its teams (their places in key order) in the order of the budget} of the stages played in full to
    judge it; `tools.learn audit` reads it."""
    from tools import stage_pngs  # lazy: stage_pngs imports this module
    return {"uid": account["uid"], "account_state": account["state"], "login_ms": account["login_ms"],
            "template_hash": tpl_hash, "captures_digest": digest, "pack_hash": pack_hash(),
            "code_digest": stage_pngs.code_digest(), "ults": ults, "buff": list(played),
            "seed_list": list(seeds), **({"options": {
                **{a: getattr(args, a) for a in RESULT_OPTIONS}, **non_default_options(args),
                **({"audit": audit} if audit else {}),
                # OPT-82: this run's placement ends at the first full win, so its battles are at most those that `run_cost.count` says
                **({"lower_formations": args.lower_formations} if getattr(args, "place_when", None) == "needed" else {}),
                **({"seed_from": "records", "seed_max": args.seed_max}
                   if getattr(args, "seed_from", "none") == "records" else {}),
                **({"battle_kind": args.battle_kind, "std_level": args.std_level}
                   if getattr(args, "battle", None) else {})}} if args else {})}


def confirmed(run, init, folder, *what):
    """`confirm.check` of a search on LuaJIT (`what`: its last arguments), {"confirmed": its counts}; {} on the stock engine (`folder` None). Only then may the
    battles reach the history. A difference, or a replay that does not answer, ends the run."""
    if not folder:
        return {}
    t0 = time.monotonic()
    try:
        got = confirm.check((*init[:5], None, *init[6:]), folder, *what)
    except (confirm.Differs, confirm.Unanswered) as e:
        sys.exit(str(e))
    if run:
        try:
            run.confirmed()
        except OSError as e:  # the result is confirmed all the same; `history_finish` counts what is missing
            _warn("does not get all battles of this search", e)
    print(f"confirmed on the stock engine: {got['battles']} of {got['of']} battles, all behind the reported rows and {got['sampled']} of "
          f"{got['sampled_of']} of the others, in {time.monotonic() - t0:.0f}s")
    return {"confirmed": got}


PLAN_OPTIONS = ("place_when", "place_search", "place", "place_top", "place_moves")


def record_opts(args, records):
    """The `run_cost.count` options of the record candidates (OPT-26 step 7): none without `records`."""
    if records is None:
        return {}
    return {"seed_from": "records", "seed_max": args.seed_max}


def plan_shape(tpl, teams, stages, free, top, place, n_arts, free_all=None, records=None, fewest=None, left=None):
    """The `run_cost.count` shape of a run (OPT-28 step 4), from what `main` computed: per placed team the screen is
    the largest C(free squares, units) over the `team_units` sizes of the teams (an upper bound where only some teams
    have a subordinate; C(11,7) = 330 is below C(11,5) = 462, so not the largest size), `place` teams a stage; twin teams: placed teams if any team has twins (`twin_heroes`). With pet start
    squares and `free_all` ({stage: every free square}), `pet_screen`: per placed team perm(squares left after the
    smallest team's units, pets) - 1, the pet placements the pet stage screens (OPT-27). `records` ({stage: [Candidate]},
    OPT-26, None = not seeding) gives `records` (candidates per stage) and `record_teams` (distinct teams per stage).
    `left` ({stage: (teams left out, reason)}, OPT-70) lowers those stages' teams and gives `stage_teams`."""
    fit = {s: len(teams) - len(left[s][0]) if left and s in left else len(teams) for s in stages}
    n = {s: min(place, top, k) for s, k in fit.items()}
    sizes = {len(team_units(tpl, t)) for t in teams}
    units = max(sizes, default=0)
    screen = [max((math.comb(len(free[s]), u) for u in sizes), default=1) for s in stages if free.get(s) for _ in range(n[s])]
    twin = sum(n[s] for s in stages) if any(twin_heroes(tpl, t) for t in teams) else 0
    shape = {"stages": len(stages), "teams": len(teams), "screen": screen, "artifacts": n_arts, "twin_teams": twin,
             "screen_bound": len(sizes) > 1}
    if left:
        shape["stage_teams"] = [fit[s] for s in stages]
    if free_all and tpl.get("pet_start"):
        small = min(sizes, default=0)
        p = len(tpl["pet_start"])
        def k(s):  # OPT-31: pet units of the team with the fewest; its heroes may use the other start squares
            return 0 if fewest is None else min(p, fewest.get(s, p))
        if any(k(s) < p for s in stages):
            shape["screen_open"] = [max(math.comb(min(len(free_all.get(s, free[s])), len(free[s]) + p - k(s)), u)
                                        for u in sizes) if k(s) < p else max((math.comb(len(free[s]), u) for u in sizes), default=1)
                                    for s in stages if free.get(s) for _ in range(n[s])]
        shape["pet_screen"] = [max(0, math.perm(max(0, len(free_all[s]) - small), p) - 1)
                               for s in stages if s in free_all for _ in range(n[s])]
    if records is not None:
        shape["records"] = [len(records.get(s, ())) for s in stages]
        shape["record_teams"] = [len({c.team for c in records.get(s, ())}) for s in stages]
    return shape


def make_plan(args, tpl, teams, stages, free, size, n_arts, why, sleep, rates_path, flip_only=False,
              environ=os.environ, free_all=None, pets=True, records=None, fewest=None, fetched=None,
              left=None, further=0, lower=None):
    """The plan of a run (OPT-28 step 4): battles and time per site for the options, the same for the other efforts, the
    workers and why, the rates' source, a busy-machine warning and the sleep line. Returns {"lines", "counts",
    "seconds", ...}; `counts` is empty for `--team` (a flip is not estimated). The "pet squares:" line is printed only
    when some stage has camp pets (`pets` and the template has pet start squares)."""
    place_text = ", ".join(f"{a.replace('_', '-')} {getattr(args, a)}" for a in PLAN_OPTIONS)
    lines = [f"plan: effort {args.effort} ({place_text})"]
    if pets and tpl.get("pet_start"):
        lines.append(f"pet squares: pet-search {args.pet_search}, pet-top {args.pet_top} (not set by --effort)")
    if records is not None:
        total = sum(len(v) for v in records.values())
        have = sum(1 for s in stages if records.get(s))
        lines.append(f"record candidates: seed-from records, seed-max {args.seed_max} (not set by --effort): "
                     f"{total} candidates in {have} of {len(stages)} stages")
        if getattr(args, "seed_from_default", False):
            lines.append("seed-from records: the default (--place-search squares, --place 1 or more, no --flip)")
        if fetched is not None:
            lines.append(f"records fetched for {fetched} of {len(stages)} stages")
    lines.append(f"workers: {args.workers} ({why})")
    plan = {"counts": {}, "seconds": None, "lines": lines, "workers": args.workers, "others": {}}
    rates, source = run_cost.load_rates(rates_path, run_cost.host_key())
    plan["rates_source"] = source
    opts = {"seeds": args.seeds, "phase1_seeds": args.phase1_seeds, "top": args.top, "size": size,
            "pet_search": args.pet_search, "pet_top": args.pet_top, **record_opts(args, records), "further": further,
            "lower": [len(v) for v in (lower or {}).values()]}
    if not flip_only:
        def counted(eff):
            o = {**opts, **eff}
            return run_cost.count(plan_shape(tpl, teams, stages, free, args.top, o["place"], n_arts, free_all,
                                             records, fewest, left), o)
        mine = {a: getattr(args, a) for a in PLAN_OPTIONS}
        counts = counted(mine)
        secs = run_cost.estimate(counts, rates, args.workers)
        plan.update(counts=counts, seconds=secs)
        lines += run_cost.format_plan(counts, secs, args.workers, source)
        for name, eff in EFFORTS.items():
            if name == args.effort:
                continue
            if eff["place"] and eff["place_search"] == "squares" and not any(free.get(s) for s in stages):
                lines.append(f"if {name}: not estimated (the squares were not read)")
                continue
            c = counted(eff)
            sec = run_cost.estimate(c, rates, args.workers)
            lo, hi = run_cost.total_battles(c)
            plan["others"][name] = {"battles": (lo, hi), "seconds": sec["total"]}
            t = run_cost._dur(sec["total"][0]) if round(sec["total"][0]) == round(sec["total"][1]) \
                else f"{run_cost._dur(sec['total'][0])} to {run_cost._dur(sec['total'][1])}"
            lines.append(f"if {name}: {lo:,} to {hi:,} battles, {t}")
    else:
        lines.append(f"rates: {source}")
    if args.flip:
        lines.append("flip: not estimated")
    warn = run_cost.load_warning(os.cpu_count() or 1)
    if warn:
        lines.append(warn)
    lines.append(sleep)
    return plan


def main(argv=None, on_plan=None):
    """Run `_main` with an exit stack that holds idle sleep off for its length and lets go when it returns or raises.
    `on_plan(plan)` is called with the plan after it is printed (tools.stage_pngs, OPT-28 step 5)."""
    with contextlib.ExitStack() as stack:
        return _main(argv, on_plan, stack)


def _main(argv, on_plan, stack):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    ap.add_argument("--stage", type=int, action="append", help="Stage ID (repeatable)")
    ap.add_argument("--battle", action="append", metavar="GROUP[:RULE]",
                    help="OPT-32: a mode battle instead of a stage: a BattleGroup ID and an optional BattleAttrRule ID"
                         " (default 0); repeatable. Exactly one of --stage and --battle")
    ap.add_argument("--battle-kind", default="battle", metavar="TEXT",
                    help="with --battle: the line name the history store files these battles under (default battle)")
    ap.add_argument("--std-level", type=int, default=None, metavar="N",
                    help="with --battle: the battle's stdLvID (default 0)")
    add_run_options(ap)
    ap.set_defaults(ults=None)  # backstage for --stage, the group's default for --battle (resolved below)
    ap.add_argument("--json", type=Path, help="also write the run's inputs and results here (the work folder)")
    ap.add_argument("--plan", action="store_true",
                    help="print what the run would cost (battles and time per site) and stop: plays nothing")
    what_if.add_options(ap)
    args = ap.parse_args(argv)
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    if bool(args.stage) == bool(args.battle):
        ap.error("give exactly one of --stage and --battle")
    if args.battle_field is not None:
        if args.stage:
            ap.error("--battle-field does not go with --stage: it picks a field of a --battle group")
        if args.battle_field < 1:
            ap.error("--battle-field must be 1 or more")
        if args.battle_field > 1:  # K of 1 is "no option" (normalised after `battle_rows`): no pack check
            need_hotupdate_pack("--battle-field", ap.error)
    if args.battle:
        for spec in args.battle:
            try:
                parse_battle(spec)
            except ValueError as e:
                ap.error(str(e))
        if args.buff_date != "auto":
            ap.error("--buff-date does not go with --battle: a battle run plays no daily buff")
        if args.seed_from == "records":
            ap.error("--seed-from records does not go with --battle")
        if args.seed_from == "auto":
            args.seed_from = "none"
        if args.std_level is None:
            args.std_level = 0
        if args.std_level < 0:
            ap.error("--std-level must be 0 or more")
    else:
        if args.std_level is not None:
            ap.error("--std-level goes with --battle")
        if args.ults is None:
            args.ults = "backstage"
    pool_tids = None
    if args.pool is not None:
        if args.extra > 0:
            ap.error("--pool does not go with --extra above 0: the pool is exactly the heroes given")
        try:
            pool_tids = [int(x) for x in args.pool.split(",")]
        except ValueError:
            ap.error(f"--pool {args.pool!r}: expected hero ids (tids) separated by commas")
        if len(set(pool_tids)) != len(pool_tids):
            ap.error("--pool: a hero is given twice")
        if len(pool_tids) < args.size:
            ap.error(f"--pool: {len(pool_tids)} heroes, fewer than --size {args.size}")
    if args.search_budget is not None and (args.search_order is None or args.search_budget < 1):
        ap.error("--search-budget must be 1 or more and goes with --search-order")
    if args.search_budget is not None and args.score != "win":
        ap.error(f"--search-budget does not go with --score {args.score}: every battle counts as won there, so the first teams would end it")
    if args.search_further == "off" and args.search_budget is None:
        ap.error("--search-further goes with --search-budget")
    if args.search_order is not None and (args.battle or args.team):
        ap.error("--search-order does not go with --battle or --team: the order is of a stage search")
    if args.score in ("kills", "survival") and not args.battle:
        ap.error(f"--score {args.score} goes with --battle: a stage is won or lost")
    if args.score in VALUE_SCORES and args.place_when == "needed":
        ap.error(f"--score {args.score} does not go with --place-when needed: every team wins, so nothing would be placed")
    check_fit(ap, args)
    damage_place_when(args)
    resolve_effort(args)  # with --fit: the default effort, only to run the checks; the choice is made before the plan
    check_seed_options(ap, args)  # resolves --seed-from auto first
    if args.workers is not None and args.workers < 1:
        ap.error("--workers must be 1 or more")
    try:
        default_n, workers_how = run_cost.workers_why()
    except run_cost.WorkersError as e:
        if args.workers is None:
            sys.exit(str(e))
        default_n = None
    if args.workers is None:
        args.workers = default_n
    else:
        workers_how = "--workers"
    try:
        specs = what_if.check_syntax(args.what_if or [])
    except what_if.WhatIfError as e:
        ap.error(f"--what-if: {e}")
    if args.team and not args.flip:
        ap.error("--team is for --flip")
    if args.slots and not args.team:
        ap.error("--slots goes with --team")
    if args.flip_seeds < 1:
        ap.error("--flip-seeds must be 1 or more")
    if args.json:
        from gamelab.paths import ensure_outside_repo
        ensure_outside_repo(args.json)
    if args.place < 0:
        ap.error("--place must be 0 or more")
    if args.place_top < 0 or args.place_moves < 1:
        ap.error("--place-top must be 0 or more and --place-moves 1 or more")
    if args.pet_top < 0:
        ap.error("--pet-top must be 0 or more")
    try:
        check_account_from(args.account_from)
    except ValueError as e:
        ap.error(str(e))
    if not 1 <= args.phase1_seeds <= args.seeds:
        ap.error("--phase1-seeds must be from 1 to --seeds")
    from gamelab.paths import work_dir
    from gamelab.sim import host
    from gamelab.sim.rng import battle_seeds
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    from gamelab.accounts import AccountError
    from tools import accounts
    try:
        acc = accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                    account_from=args.account_from or "auto")
    except AccountError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    except ValueError as e:
        sys.exit(f"{e}: need a login reply (Dn_User) and a stage.startBattleRound in the captures")
    if acc["data"] is None:
        sys.exit(f"no stage.startBattleRound of {acc['note']} in the captures")
    user, template, deployed = acc["user"], (acc["up"], acc["data"]), acc["deployed"]
    roster = {h.tid: h for h in user.heroes}
    if pool_tids is not None and not set(pool_tids) <= set(roster):
        sys.exit(f"--pool: not on the account's roster: {sorted(set(pool_tids) - set(roster))}")
    heroes = hero_pool(deployed, {t: h.gs for t, h in roster.items()}, args.extra, pool_tids)
    up, data = template
    tpl_hash = template_hash(data)  # of the template as captured
    data, parts = play_account(acc, args.account)
    account = account_info(acc, parts, data)
    print_account(account, acc["note"])
    tpl_self = host.lua_shape(up.fields[0].self)
    lua = host.new_runtime()
    host.load(lua)
    if args.battle:
        rows, battle_mode = battle_rows(lua, args.battle, args.battle_kind, args.battle_field)
        if args.battle_field == 1:  # field 1 is what no option plays: one battle, one set of inputs (kept to here so a
            args.battle_field = None  # multi-field group still accepts K of 1 in `battle_rows`)
        no_score = score_refusal(lua, args.score, battle_mode)
        if no_score:
            ap.error(no_score)
        if battle_mode == DREAM_HUNT_MODE:
            need_hotupdate_pack(f"mode {DREAM_HUNT_MODE} (Dream Hunt)", lambda m: (print(m, file=sys.stderr), sys.exit(2)))
        if args.ults is None:
            defaults = {host.default_ults(lua, g)[0] for g in rows}
            if len(defaults) > 1:
                sys.exit("--battle: the groups' default ults differ; pass --ults or run them separately")
            args.ults = defaults.pop()
        data = battle_profile(data, battle_mode, args.std_level)
        multi = args.battle_field is not None and any(group_info(lua, g)[1] > 1 for g in rows)
        print(f"battle run: mode {battle_mode}, stdLvID {args.std_level}, kind {args.battle_kind}, groups"
              f" {[(g, r_[1]) for g, r_ in rows.items()]}" + (f", field {args.battle_field}" if multi else ""))
    else:
        rows = stage_rows(args.stage, lua)
    cells_of = square_cells
    if args.battle:
        cells_of = ((lambda lua_, g_: group_cells(lua_, g_, args.battle_field)) if (args.battle_field or 1) > 1
                    else group_cells)
    kinds = {s_: stage_kind(r_[2], use_camp_pet(lua, r_[1])) for s_, r_ in rows.items()}
    if mixed_kinds(kinds):
        sys.exit(mixed_kinds(kinds))
    pets = any(k[1] for k in kinds.values())
    try:  # OPT-47 step 9d: before the history run starts and any battle is played
        npcs_of = {s_: field_npcs(lua, r_[0], args.battle_field or 1) for s_, r_ in rows.items()}
        held_of = {s_: defend_squares(lua, r_[0]) for s_, r_ in rows.items()}
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    npc_sq = {s_: sorted({q for _, _, q in n_} | set(held_of[s_])) for s_, n_ in npcs_of.items()}
    for s_, r_ in rows.items():
        for q in held_of[s_]:
            print(f"crystal, group {r_[0]}: on square {q}, which no unit of the team may take")
        for sid, unit, q in npcs_of[s_]:
            print(f"NPC, group {r_[0]}: static unit {sid} (unit {unit}) on square {q}, not counted in the team")
    npc_units = {unit: (r_[0], sid) for s_, r_ in rows.items() for sid, unit, _ in npcs_of[s_]}
    if args.team:
        try:
            held = sorted(set(what_if.parse_ints(args.team, "--team")) & set(npc_units))
        except ValueError:
            held = []  # the --team check below says what is wrong with it
        if held:
            print(f"--team: hero {held[0]} is the unit of NPC {npc_units[held[0]][1]} of BattleGroup"
                  f" {npc_units[held[0]][0]}: the client marks that hero unusable", file=sys.stderr)
            sys.exit(2)
    gone = [h for h in heroes if h in npc_units]
    for h in gone:
        print(f"hero {h} leaves the pool: it is the unit of NPC {npc_units[h][1]} of BattleGroup {npc_units[h][0]}"
              " (the client marks that hero unusable)")
    heroes = [h for h in heroes if h not in npc_units]
    if gone and pool_tids is not None and len(heroes) < args.size:
        print(f"--pool: {len(heroes)} heroes after dropping {gone}, fewer than --size {args.size}", file=sys.stderr)
        sys.exit(2)
    cells_all = {s_: cells_of(lua, s_) for s_ in rows}
    try:
        team, fits, lines_ = run_templates(lua, tpl_self, rows, heroes, pets, npc_sq, cells_all, args.battle_field)
    except TemplateError as e:
        for line_ in e.lines:
            print(line_)
        if e.code == 1:
            sys.exit(str(e))
        print(e, file=sys.stderr)
        sys.exit(e.code)
    for line_ in lines_:
        print(line_)
    rules = ctx = None
    applied = []
    if specs or args.flip:
        want = set(heroes) | {what_if.parse_spec(x)[0] for x in specs} | set(what_if.parse_ints(args.team, "--team") if args.team else ())
        rules = what_if.load_rules(lua, sorted(want))
        ctx = what_if.account_context(user)
        print(f"account for what-ifs: Idol Tower floor {ctx.floor}, Knight epLv {ctx.knight_ep}")
        try:
            applied = what_if.apply_specs(roster, specs, rules, ctx)
        except what_if.WhatIfError as e:
            sys.exit(f"--what-if: {e}")
        for spec, ap_ in applied:
            print(f"what-if {spec}: " + "; ".join(ap_.changes))
            print(f"  cost: {what_if.cost_text(ap_, ctx.balances)}")
            for w in ap_.warnings:
                print(f"  warning: {w}")
            if parse_hero(spec) not in heroes:
                print(f"  warning: hero {parse_hero(spec)} is not in the pool: no searched team plays it")
    size = min(args.size, len(team["hero_slots"]), len(heroes))
    pet_text = f"the team's own camp pets, start squares {team['pet_start']}" if pets else "none"
    print(f"pets: {pet_text} (BattleAttrRule"
          f" UseCampPet {'true' if pets else 'false'})")
    from tools import phase_buff
    tpl_daily = phase_buff.template_buff(data.self.players[0].buffs)
    if args.battle:
        mode, buff, buff_text, buff_cfg = "none", None, "none (a battle run plays no daily buff)", None
    else:
        seasons = {s_: phase_buff.stage_season_line(lua, s_)[0] for s_ in rows}
        if len(set(seasons.values())) > 1:  # one run plays one buff: the buff follows the stage's season
            sys.exit(f"stages of different seasons {seasons}: run them separately (the daily buff is per season)")
        try:
            mode, buff, buff_text, buff_cfg = phase_buff.resolve(lua, args.buff_date, next(iter(rows)), tpl_daily)
        except ValueError as e:
            sys.exit(str(e))
    if line_ := unknown_hires(user, args.ended_hires):
        print(line_)
    # OPT-82: a team with one of them cannot be played, so under `needed` it ends no search and is not placed. It stays in the
    # ranking, whose pool the stored searches and the learned orders are compared by. A mode leaves its own out (tools.modes).
    ended = set(ended_hires(user, args.buff_date, lua, args.ended_hires)) if args.stage and args.place_when == "needed" else set()
    if ended:
        print(f"{len(ended)} hired hero{'es' if len(ended) > 1 else ''} whose hire has ended: no team with one is placed")
    print(f"daily buff played: {buff_text}")
    for s_, r_ in list(rows.items())[1:]:  # the first stage's warning is in buff_text
        if mode == "computed" and buff_cfg and phase_buff.line_warning(buff_cfg, buff, r_[2]):
            print(f"  warning, stage {s_}: {phase_buff.line_warning(buff_cfg, buff, r_[2])}")
    if mode in ("computed", "none") and not args.battle:
        data = type(data).FromString(data.SerializeToString())
        phase_buff.apply_buff(data.self.players[0].buffs, buff)
    grid, free, free_all = {}, {}, {}
    if args.place_search == "squares" and args.place:
        for s_ in rows:
            tpl_ = fits.get(s_, team)
            reserved = list(tpl_["pet_start"] or ())
            grid[s_] = cells_of(lua, s_)
            free[s_] = front_to_back(grid[s_], squares(lua, s_, reserved + npc_sq[s_], cells_of))
            free_all[s_] = front_to_back(grid[s_], squares(lua, s_, npc_sq[s_], cells_of))
            try:  # before any battle: the template's own squares must be free squares, and there must be enough
                check_slots(tpl_["hero_slots"][:size], free[s_], size)
            except ValueError as e:
                sys.exit(f"stage {s_}: {e}")
            print(f"squares, stage {s_}: {len(grid[s_])} in the map design, {len(free[s_])} free after the pets'"
                  f" {sorted(reserved)}: front to back {free[s_]}; template's {list(tpl_['hero_slots'][:size])}")
    plan_free, plan_all = dict(free), dict(free_all)
    if not free:  # the squares of the other efforts' counts only: no check, nothing printed
        try:
            plan_free = {s_: front_to_back(cells_of(lua, s_), squares(
                lua, s_, list(fits.get(s_, team)["pet_start"] or ()) + npc_sq[s_], cells_of))
                         for s_ in rows}
            plan_all = {s_: front_to_back(cells_of(lua, s_), squares(lua, s_, npc_sq[s_], cells_of)) for s_ in rows}
        except Exception:
            plan_free, plan_all = {}, {}
    owned = {f.tid: f.level for f in user.fairies}
    tpl_art = [f["fairyID"] for f in tpl_self.get("fairies", [])]
    tpl_level = {f.tid: f.level for f in data.self.players[0].fairies}
    art_info = artifact_rows(lua, sorted(set(owned) | set(tpl_art)))
    flip_pets = {}  # --team --slots: {stage: how many pet units the team has there}, asked while the runtime lives
    if args.team and args.slots:
        t_ = tuple(what_if.parse_ints(args.team, "--team"))
        subs = sub_tids(team, t_)
        flip_pets = {s_: len(team_pets(lua, t_, r_[1], subs)) if team["pet_start"] else 0 for s_, r_ in rows.items()}
    cands = cases = rec_key = None
    if args.seed_from == "records":
        from gamelab.paths import InsideRepoError
        from tools import lineup_seeds
        try:
            cands, cases, rec_key = lineup_seeds.prepare(lua, rows, team, free_all, grid, set(roster) - ended, heroes, args.seed_max)
        except (InsideRepoError, RuntimeError) as e:
            sys.exit(str(e))
        if rec_key is None:
            print("records: no formation of these stages' groups in the history store")
    lower, lower_left = {}, {}
    if args.lower_formations == "on" and args.stage and args.place and args.place_when == "needed" and args.place_search == "squares" and not args.team:
        from gamelab.paths import InsideRepoError
        from tools import lineup_seeds
        try:
            lower, lower_left = lineup_seeds.lower_formations(
                lua, rows, team, free_all, set(roster) - set(npc_units) - ended, heroes, acc["uid"], args.seeds,
                lambda s_: phase_buff.stage_season_line(lua, s_)[0], fits)
        except InsideRepoError as e:
            sys.exit(str(e))
    fewest = pet_stages = None  # OPT-29/31: asked while the runtime lives (None: any stage may have pet-less teams)
    if team["pet_start"] and not args.team:
        fewest = fewest_pets(lua, list(itertools.combinations(heroes, size)), rows, team) if plan_all else None
        pet_stages = {s_ for s_, r_ in rows.items() if use_camp_pet(lua, r_[1])}
    if args.artifacts == "none":
        arts = []
    else:
        try:
            given = [int(a) for a in args.artifacts.split(",")] if args.artifacts else None
        except ValueError:
            sys.exit(f"--artifacts: comma-separated artifact ids or 'none', not {args.artifacts!r}")
        try:
            arts = artifact_candidates(owned, {a: r[0] for a, r in art_info.items()},
                                       tpl_art[0] if tpl_art else None, given)
        except ValueError as e:
            sys.exit(str(e))
    print(f"template artifact: {[(a, tpl_level.get(a), art_info.get(a, (None, ''))[1]) for a in tpl_art]};"
          f" {len(owned)} owned, {len(arts)} to try: {[a for a, _ in arts]}")
    seeds = [data.seed] + list(battle_seeds(args.seeds - 1))
    flip_seeds = [data.seed] + list(battle_seeds(args.flip_seeds - 1))
    teams = list(itertools.combinations(heroes, size))
    left = {}  # OPT-70: {stage: (its teams with a subordinate that has no square, the first one's reason)}
    for s_, fit in ({} if args.slots else fits).items():  # before any battle
        for t in ([tuple(what_if.parse_ints(args.team, "--team"))] if args.team else teams):
            try:
                try:
                    default_slots(fit, t)
                except ValueError:  # not beside two pet units: ask how many the team has
                    default_slots(fit, t, len(team_pets(lua, t, rows[s_][1], sub_tids(fit, t))) if fit["pet_start"] else 0)
            except ValueError as e:
                if args.team:
                    sys.exit(f"stage {s_}, team {list(t)}: {e}")
                left.setdefault(s_, (set(), f"team {list(t)}: {e}"))[0].add(t)
        if s_ in left:
            out_, why = left[s_]
            if len(out_) == len(teams):
                raise NoTeamFits(f"stage {s_}: none of the {len(teams)} teams fits the field; {why}")
            print(f"stage {s_}: {len(out_)} of {len(teams)} teams left out, no square for a subordinate; first: {why}")
    playing = {s_: [t for t in teams if s_ not in left or t not in left[s_][0]] for s_ in rows}
    # SIM-23: {stage: what a run with a budget says about its teams}, `_history_meta`'s `audit`, {stage: the teams to go on with}
    searched, audits, rest = {}, {}, {}
    if args.search_order:
        from tools import learn
        by_key = sorted(teams, key=sorted)
        try:
            orders = learn.stage_orders(args.search_order, {s_: r_[2] for s_, r_ in rows.items()}, heroes, size,
                                        lambda s_: phase_buff.stage_season_line(lua, s_)[0])
        except (OSError, ValueError) as e:
            sys.exit(f"--search-order: {e}")
        name = budget.label(args.search_order)
        for s_, (order, why) in orders.items():
            fit = set(playing[s_])
            if order:
                playing[s_] = budget.sequence([by_key[i] for i in order if by_key[i] in fit], s_)
            audit = not why and args.search_budget is not None and budget.audited(s_)
            if audit:
                place = {t: i for i, t in enumerate(by_key)}
                audits[str(s_)] = [place[t] for t in playing[s_]]
            elif not why and args.search_budget is not None:
                if args.search_further == "on":
                    rest[s_] = playing[s_][args.search_budget:]
                playing[s_] = playing[s_][:args.search_budget]
            note = f", in full: {why}" if why else ", in full: an audit of the budget" if audit else ""
            print(f"stage {s_}: {len(playing[s_])} of {len(fit)} teams, order {name if order else 'of the pool'}{note}")
            if args.search_budget is not None:
                searched[s_] = {"played": len(playing[s_]), "of": len(fit), "order": name if order else None,
                                "budget": args.search_budget, "audit": audit, **({"full": why} if why else {})}
    unplayed = {s_: (set(teams) - set(ts), "") for s_, ts in playing.items() if len(ts) < len(teams)}  # for the plan
    n_p1 = len(seeds[:args.phase1_seeds])
    further = sum(len(ts) * n_p1 + min(len(ts), math.ceil(len(ts) / args.search_budget) * args.top) * (len(seeds) - n_p1)
                  for ts in rest.values())
    del lua
    print(f"pool {len(heroes)} heroes ({len(deployed)} in stage records, {args.extra} extra): {heroes}")
    n_left = sum(len(out_) for out_, _ in left.values())
    print(f"{len(teams)} teams x {len(rows)} stages"
          + (f", {len(teams) * len(rows) - n_left} of {len(teams) * len(rows)} played" if left else "")
          + f"; {args.workers} workers; ults {args.ults}")
    init = (str(work_dir()), data.SerializeToString(), team,
            {t: h.SerializeToString() for t, h in roster.items()}, args.ults)
    played = phase_buff.played(mode, buff, tpl_daily)  # (buff id, level, mode) as tools.stage_pngs keys it
    sleep = (run_cost.sleep_line_for_plan() if args.plan else stack.enter_context(run_cost.keep_awake()))
    if args.fit is not None:
        if args.team:
            print(f"fit {args.fit:g} min: nothing to choose for --team (a flip is not estimated); effort {args.effort}")
        else:
            totals, source = effort_totals(args, team, teams, list(rows), plan_free, size, len(arts),
                                           work_dir("run_cost") / "rates.json", plan_all, cands, fewest, unplayed, further,
                                           lower)
            chosen, fit_text = fit_lines(args.fit, totals, source)
            for line in fit_text:
                print(line)
            set_effort(args, chosen)
            damage_place_when(args, True)
    fetched = None  # OPT-30: the stages whose group has a `record_fetches` row
    if cands is not None:
        got = lineup_seeds.fetched_groups({r_[0] for r_ in rows.values()}, acc["uid"])
        fetched = sum(1 for r_ in rows.values() if r_[0] in got)
    plan = make_plan(args, team, teams, list(rows), plan_free, size, len(arts), workers_how, sleep,
                     work_dir("run_cost") / "rates.json", flip_only=bool(args.team), free_all=plan_all, pets=pets,
                     records=cands, fewest=fewest, fetched=fetched, left=unplayed, further=further, lower=lower)
    for line in plan["lines"]:
        print(line)
    if on_plan:
        on_plan(plan)
    if args.plan:
        return 0
    prog = run_cost.Progress()
    kept = stack.enter_context(tempfile.TemporaryDirectory()) if luajit.stamp() else None  # the battles, for `confirmed`
    start = functools.partial(_init_worker, played=kept) if kept else _init_worker
    unseen = io.StringIO()  # on LuaJIT: what the search says of its battles, until they are confirmed
    shown = unseen if kept else None  # for `print`; the flips print themselves
    flipped, pets_of = [], {}  # the printed flips; {(stage, order): its pet tids}

    def row(s, order, slots=None, artifact=None, changed=()):
        """A row of the result or a battle, on LuaJIT: equal when the row stands on that battle, however its squares were given."""
        tpl_, pets_ = fits.get(s, team), pets_of.get((s, tuple(order)), ())
        return s, tuple(order), tuple(full_slots(tpl_, order, slots or default_slots(tpl_, order, len(pets_)), pets_)), artifact, changed

    def begin():  # after every check that can sys.exit: a run started earlier would never finish
        r = history_run(args, "lineup", sys.argv[1:] if argv is None else list(argv),
                        lambda: _history_meta(account, tpl_hash, captures_digest(user, template, deployed),
                                              args.ults, played, args, seeds, audits),
                        {s_: r_[2] for s_, r_ in rows.items()})  # the stage's StageLineType (a battle run: its kind)
        more = (args.score, {rows[s_][0]: t_ for s_, t_ in fits.items()}) if fits else (
            (args.score,) if args.score in VALUE_SCORES else ())
        return r, init + (r.log if r else None,) + more

    if args.team:  # OPT-20: no search, flip the given team
        order = tuple(what_if.parse_ints(args.team, "--team"))
        slots = tuple(what_if.parse_ints(args.slots, "--slots")) if args.slots else None
        if len(set(order)) != len(order) or not set(order) <= set(roster):
            sys.exit(f"--team {order}: distinct heroes of the account's roster")
        if len(order) > len(team["hero_slots"]):  # zip with the squares would drop the extra heroes
            sys.exit(f"--team: at most {len(team['hero_slots'])} heroes (the template's hero slots)")
        if slots is not None:
            for s_ in rows:
                on = sorted(set(slots) & set(npc_sq[s_]))
                if on:
                    sys.exit(f"--slots: square {on[0]} is an NPC's or the crystal's square in {s_} (BattleGroup {rows[s_][0]})")
            n_u = len(team_units(team, order))
            bad = slots_error(slots, n_u, flip_pets)
            if bad:
                sys.exit(bad)
        picks = {s_: (order, slots) for s_ in rows}
        run, init = begin()
        try:
            with ProcessPoolExecutor(args.workers, initializer=start, initargs=init) as ex, \
                    contextlib.redirect_stdout(unseen) if kept else contextlib.nullcontext():
                flips = run_flips(ex, picks, rows, flip_seeds, roster, rules, ctx, args, flipped)
            sure = confirmed(run, init, kept, row, {row(*f) for f in flipped}, {order}, args.workers)
            print(unseen.getvalue(), end="")
        finally:
            history_finish(run)
        if args.json:
            write_json(args.json, {"inputs": {"stages": list(rows) if args.battle else list(args.stage), "what_if": what_if_doc(applied),
                                              "seed_list": flip_seeds, "account": account,
                                              "template_hash": tpl_hash, "pack_hash": pack_hash(), **luajit.stamp(), **sure},
                                   "flip": {str(k): v for k, v in flips.items()}})
        return 0
    run, init = begin()
    rec_info, from_rec, rec_secs, rec_won = {}, {}, 0, set()  # from_rec: {(stage, order): whose squares they are}
    lower_info, lower_won, lower_lucky = {}, {}, {}
    first = Held(seeds) if args.place_when == "needed" and args.place_search == "squares" else None

    def to_come(*but):
        """The battles of the plan at the other sites, at most. Not the confirmations: their bound says nothing of what will be played."""
        return sum(c["at_most"] or 0 for k, c in plan["counts"].items() if k not in ("team", "confirm", *but))

    def sure_rows():
        """The stages with a placed row that holds."""
        return {p[0] for p in placed if first and first.sure((p[0], tuple(p[2]), tuple(p[5])))}
    n_open = n_one = n_to_place = 0
    try:
        with ProcessPoolExecutor(args.workers, initializer=start, initargs=init) as ex:
            n_team = plan["counts"]["team"]["battles"]
            prog.phase("team", n_team, to_come())
            place, phase1, known, now = {t: i for i, t in enumerate(teams)}, [], {}, playing

            def replay(pairs):  # phase 2: the teams on every seed that is not in `known` {(stage, team, seed): result}
                todo = [(s, t, seed) for s, t in pairs for seed in seeds if (s, t, seed) not in known]
                known.update(zip(todo, prog.over(ex.map(_battle, [(s, *rows[s][:2], t, seed) for s, t, seed in todo]))))
            while True:
                phase1 += prog.over(ex.map(_battle, [(s, r[0], r[1], t, seed) for s, r in rows.items() for t in now.get(s, ())
                                                     for seed in seeds[:args.phase1_seeds]], chunksize=4))
                known.update({(s, tuple(t), seed): r for r in phase1 for s, t, seed, res in [r[:4]] if res is not None})  # a host error is tried again
                if args.search_order:  # equal scores keep the order of the pool, whatever was played first
                    phase1.sort(key=lambda r: place[tuple(r[1])])
                ranked1 = {s: _rank(r for r in phase1 if r[0] == s)[:args.top] for s in rows}
                rest = {s: ts for s, ts in rest.items() if ts}
                maybe = [(s, t) for s in rest for t, sc in ranked1[s] if sc.wins == n_p1 and not ended & set(t)]  # no other wins every seed
                replay(maybe)
                won = {s for s, t in maybe if all(known[s, t, seed][3] == 1 for seed in seeds)}
                now = {s: ts[:args.search_budget] for s, ts in rest.items() if s not in won}
                if not now:
                    break
                for s, ts in now.items():
                    rest[s] = rest[s][len(ts):]
                    was, searched[s]["played"] = searched[s]["played"], searched[s]["played"] + len(ts)
                    print(f"stage {s}: no team wins every seed in {was} of {searched[s]['of']} teams, on to {searched[s]['played']}", file=shown)
                    if not rest[s]:
                        searched[s]["full"] = "no team of a part wins every seed"
            best = {s: [t for t, _ in ranked1[s]] for s in rows}
            replay([(s, t) for s in rows for t in best[s]])
            phase2 = [known[s, t, seed] for s in rows for t in best[s] for seed in seeds]
            ranked2 = {s: _rank(r for r in phase2 if r[0] == s) for s in rows}
            usable = {s: [(t, sc) for t, sc in ranked2[s] if not ended & set(t)] for s in rows}
            t0 = time.monotonic()
            scored, rec_won = {}, set()
            if cands is not None:  # OPT-26: the record candidates on their own squares, before the hero search
                scored, rec_info = lineup_seeds.score(
                    ex, _play_slots, functools.partial(search_rounds, first=first), prog, cands, cases,
                    lineup_seeds.stages_to_play(cands, usable, args.place_when, len(seeds)), rows, free_all, seeds,
                    args.seed_max, args.place_moves, args.place_when,
                    to_come("record", "record-search"), first, first_wins)
                rec_won = lineup_seeds.won_stages(scored, len(seeds), first)
                rec_secs = time.monotonic() - t0
            to_place = [(s, rows[s][0], rows[s][1], t, seeds) for s in rows
                        if not (args.place_when == "needed" and s in rec_won)
                        for t in teams_to_place(usable[s], args.place, args.place_when, len(seeds))]
            if first and args.lower_formations == "on" and args.stage and args.place:  # OPT-82
                open_ = [s for s in rows if any(p[0] == s for p in to_place) or not usable[s] and s not in rec_won]
                todo = [(s, *rows[s][:2], c.order, c.slots) for s in open_ for c in lower.get(s, ())]
                if todo:
                    prog.phase("lower", len(todo) * len(seeds), to_come("record", "record-search", "record-team", "lower"), len(todo))
                got, won = first_wins(ex, todo, seeds, prog, first, "lower")
                for s in open_:
                    tried = [r for k, r in got.items() if k[0] == s]
                    lower_info[s] = {"formations": len(lower.get(s, ())), "left_out": lower_left.get(s, 0), "tried": len(tried),
                                     "won": int(s in won), "unconfirmed": 0, "battles": sum(map(len, tried)), "orders": [],
                                     **dict.fromkeys(("new", "replaced", "kept", "lost", "ranking_rows"), 0)}
                    for cand in lower.get(s, ()):
                        r = got.get((s, cand.order, cand.slots), ())
                        if won.get(s) == (s, cand.order, cand.slots):
                            lower_won[s] = [(cand, cand.slots, search_key.total(r), len(tried), lower_info[s]["battles"])]
                        elif len(r) == len(seeds) and all(x[0] == 1 for x in r):
                            lower_lucky.setdefault(s, []).append((cand.order, cand.slots, search_key.total(r)))
                            lower_info[s]["unconfirmed"] += 1
                to_place = [p for p in to_place if p[0] not in won]
            skipped = {s: args.place > 0 and not any(p[0] == s for p in to_place) and bool(usable[s] or s in rec_won or s in lower_won)
                       for s in rows}
            have = {(p[0], p[3]) for p in to_place}
            appended = sum(1 for s, es in scored.items() for t in {e[0].team for e in es}
                           if (s, t) not in have and max(e[2].wins for e in es if e[0].team == t) >= 1)
            art_n = (len(to_place) + appended) * len(arts) * len(seeds)  # what the artifact phase will play
            if args.place_search == "all":
                tasks = [(s, g, r, o, seed) for s, g, r, t, _ in to_place
                         for o in itertools.permutations(t) for seed in seeds]
                prog.phase("all", len(tasks), art_n)
                placed = best_orders(prog.over(ex.map(_battle, tasks, chunksize=4)))
                placed = [(s, t, *placed[(s, frozenset(t))]) for s, _, _, t, _ in to_place]
            elif args.place_search == "swap":
                prog.phase("swap", plan["counts"]["swap"]["at_most"] if "swap" in plan["counts"] else 0, art_n,
                           len(to_place))
                placed = []
                for r_ in ex.map(_place, to_place):  # a result is one team's search: its battles are orders x seeds
                    placed.append(r_)
                    prog.tick(r_[4] * len(seeds))
            else:
                hero_scores = {}
                free_of = pre = None
                if team["pet_start"] and to_place:  # OPT-29: a team with no camp pet searches every square
                    pre = dict(zip([(s, tuple(t)) for s, _, _, t, _ in to_place],
                                   ex.map(_pets_of, [(r, t) for _, _, r, t, _ in to_place])))
                    free_of = {}
                    for s in rows:
                        free_of.update(open_squares([p for p in to_place if p[0] == s], pre, free_all,
                                                    fits.get(s, team)["pet_start"]))
                    n_open, n_to_place = open_summary({k: v for k, v in free_of.items() if not pre[k]},
                                                      to_place, pet_stages)
                    n_one = open_summary({k: v for k, v in free_of.items() if pre[k]}, to_place, pet_stages)[0]
                placed = search_squares(ex, to_place, free, team, {(s, t): sc for s in rows for t, sc in ranked2[s]},
                                        seeds, args.place_top, args.place_moves, grid, prog, hero_scores,
                                        pet_later(plan["counts"]), free_of, fits, pre, first)
            pet_info, pet_from = {}, []  # `pet_from`: the rows whose score `pet_info` starts from
            if team["pet_start"] and placed:  # the team's pet tids per placed team (JSON, twin link, pet search)
                keys = [(p[0], p[2]) for p in placed]
                pets_of.update(zip(keys, ex.map(_pets_of, [(rows[s][1], o) for s, o in keys])))
            if args.place_search == "squares" and args.pet_search == "squares" and team["pet_start"] and placed:
                pet_from = [(p[0], p[2], p[5]) for p in placed]
                pet_stages = pets_to_search(placed, args.place_when, len(seeds), first)
                for line in pet_skip_lines(placed, pet_stages, pets_of):
                    print(line, file=shown)
                placed, pet_info = search_pets(ex, placed, team, {k: v for k, v in pets_of.items() if k[0] in pet_stages},
                                               free_all, seeds, args.pet_top, args.place_moves, rows, prog, art_n, hero_scores,
                                               fits, first)
            sure = rec_won | set(lower_won) | sure_rows()
            if scored and first:  # where nothing holds, a candidate that won every seed is the result, as in the full search
                wins = lineup_seeds.won_stages(scored, len(seeds)) - sure
                pet_info = {k: v for k, v in pet_info.items() if k[0] not in wins}
                placed = [p for p in placed if p[0] not in wins]
            if cands is not None:
                t1 = time.monotonic()
                placed, ranked2, rec_info = lineup_seeds.merge(
                    ex, _play_slots, prog, scored, placed, ranked2, rows, team, seeds, rec_info,
                    plan["counts"].get("artifact", {}).get("at_most") or 0, free_all, fits, "record-team", first)
                rec_secs += time.monotonic() - t1
                from_rec = {(s, o): "the record's own" for s, i in rec_info.items() for o in i["orders"]}
                for k in from_rec:  # the record's own squares, not the pet search's
                    pet_info.pop(k, None)
                if team["pet_start"]:
                    for s, cs in cands.items():
                        for c in cs:
                            pets_of.setdefault((s, c.order), c.pets)
            if lower_won:  # the full wins that did not hold are no rows and play no more: they are in `unconfirmed` of the result
                placed, ranked2, lower_info = lineup_seeds.merge(
                    ex, _play_slots, prog, lower_won, placed, ranked2, rows, team, seeds, lower_info,
                    plan["counts"].get("artifact", {}).get("at_most") or 0, free_all, fits, "lower", first)
                for s, es in lower_won.items():
                    for cand, *_ in es:
                        if cand.order in lower_info[s]["orders"]:
                            from_rec[(s, cand.order)] = "those of the lower stage"
                            pets_of[(s, cand.order)] = cand.pets
            own_ranked = {(s, t) for s, i in (*rec_info.items(), *lower_info.items()) for t in i.pop("own_teams", ())}  # not saved
            if team["pet_start"]:  # WEB-14: the pets of the ranking rows too; asked of the engine, no battle
                keys = [(s, t) for s in rows for t, _ in ranked2[s] if (s, t) not in pets_of]
                pets_of.update(zip(keys, ex.map(_pets_of, [(rows[s][1], t) for s, t in keys])))
            if args.place_search != "squares":  # the template's squares, one per hero of the order
                placed = [(s, t, o, sc, n, default_slots(fits.get(s, team), o, len(pets_of.get((s, o), ()))),
                           n * len(seeds))
                          for s, t, o, sc, n in placed]
            place_time = time.monotonic() - t0
            t0 = time.monotonic()
            held = sure_rows()  # OPT-82: only a stage with a row that holds does without the artifacts of the rows that lost a seed
            art_rows = [p for p in placed if p[0] not in held or p[3].wins >= len(seeds)]
            art_tasks = [(a, s, rows[s][0], rows[s][1], order, seed, sl)
                         for s, _, order, _, _, sl, _ in art_rows for a in arts for seed in seeds] if arts else []
            prog.phase("artifact", len(art_tasks))
            by_art = best_artifacts(prog.over(ex.map(_play_artifact, art_tasks, chunksize=2)),
                                    prefer=tpl_art[0] if tpl_art else None) if arts else {}
            art_time = time.monotonic() - t0
            prog.end()
            ratios = {}  # (stage, order) -> the twins' (up, down) as played, one battle per team with twins
            if args.place_search == "squares":
                todo = [(s, order, sl) for s, _, order, _, _, sl, _ in placed if s in grid and twin_heroes(team, order)]
                for (s, order, _), r in zip(todo, ex.map(_twin_ratios, [(s, rows[s][0], rows[s][1], order, seeds[0], None, sl)
                                                                       for s, order, sl in todo])):
                    ratios[(s, order)] = r
            flips = {}
            if args.flip:
                picks = {}
                for s in rows:
                    mine = [p for p in placed if p[0] == s]
                    top = max(mine, key=lambda p: worth(first, s, p[2], p[5], p[3]), default=None)
                    picks[s] = (top[2], top[5]) if top else (ranked2[s][0][0], None)
                with contextlib.redirect_stdout(unseen) if kept else contextlib.nullcontext():
                    flips = run_flips(ex, picks, rows, flip_seeds, roster, rules, ctx, args, flipped)
        # OPT-82: the full wins of a lower formation or of the screen that did not hold and are no row, each once, the best first
        unsure = {s: sorted((x for x in {row(s, *x[:2]): x for x in (*lower_lucky.get(s, ()), *(first.lucky.get(s, ()) if first else ()))}.values()
                             if not any((p[0], p[2], tuple(p[5][:len(x[1])])) == (s, *x[:2]) for p in placed)), key=lambda x: x[2], reverse=True)
                  for s in rows}
        reported = {row(*r) for r in (
            *((s, *x[:2]) for s, xs in unsure.items() for x in xs),
            *((s, t) for s in rows for t, _ in ranked2[s] if (s, t) not in own_ranked), *pet_from, *flipped,
            *((p[0], p[2], p[5]) for p in placed), *((p[0], p[2], p[5], a) for p in art_rows for a in arts))} if kept else set()
        checked = confirmed(run, init, kept, row, reported, set(teams), args.workers)
        print(unseen.getvalue(), end="")
    finally:
        history_finish(run)
    cost = prog.cost()
    print(run_cost.cost_line(cost, plan["seconds"]))
    not_saved = run_cost.maybe_save(cost, args.workers, work_dir("run_cost") / "rates.json", run_cost.host_key(), True)
    if not_saved and not_saved.startswith("could not write"):
        print(f"warning: run cost rates not saved: {not_saved}", file=sys.stderr)
    saved, partial = {}, set()  # partial: the stages played in part where no team wins every seed
    timed = args.score == "win"  # OPT-65: the run ranked by time, so its rows carry `ms` and its lines the seconds
    if cands is not None:
        for line in lineup_seeds.summary_lines(rec_info, len(seeds), rec_secs):
            print(line)
    for s, i in lower_info.items():
        print(lineup_seeds.lower_line(s, i, len(seeds)))
    mean = functools.partial(mean_text, n=len(seeds), score=args.score)

    def named(sc):
        return mean(sc) if args.score in ("kills", "survival") else f"damage {mean(sc)}"

    def fresh(s, order, sl):
        return first.row((s, tuple(order), tuple(sl))) if first else {}

    for s, (group, rule, line, name) in rows.items():
        if args.place_when == "needed" and args.place > 0:
            print(f"stage {s} placement: " + (
                "skipped, a record candidate wins every seed" if s in rec_won else
                "skipped, a formation of a lower stage wins every seed" if s in lower_won else
                "skipped, a team wins every seed (--place-when always places it)" if skipped[s] else
                "needed" if usable[s] else "none, every ranked team has a hero whose hire has ended"))
        if budget.note(searched.get(s)):
            print(f"stage {s}: {budget.note(searched[s])}")
        p1 = [r for r in phase1 if r[0] == s]
        wins1 = sum(r[3] == 1 for r in p1)
        print(f"stage {s} (line {line}, {name}; group {group}, rule {rule}): phase 1 ({args.phase1_seeds} seeds)"
              f" wins {wins1} of {len(p1)} battles ({sum(r[3] is None for r in p1)} host errors)")
        for t, sc in ranked2[s][:10]:
            print(f"  {sc.wins} of {len(seeds)} wins, {named(sc)}"
                  f"{secs_text(sc, timed)}: {list(t)}")
        before = dict(ranked2[s])
        tpl_ = fits.get(s, team)
        saved[s] = {"line": line, "name": name, "group": group, "rule": rule, "place_skipped": skipped[s],
                    "phase1": {"battles": len(p1), "wins": wins1, "host_errors": sum(r[3] is None for r in p1)},
                    "start": {"artifact": [tpl_art[0], tpl_level.get(tpl_art[0])] if tpl_art and tpl_art[0] else None,
                              "cells": {str(q): list(xy) for q, xy in cells_all[s].items()}},
                    "ranking": [{"team": list(t), **search_key.row(sc, len(seeds), timed),
                                 **({} if (s, t) in own_ranked else
                                    start_json(tpl_, t, pets_of.get((s, t), ()), cells_all[s]))}
                                for t, sc in ranked2[s]],
                    "placed": [{"team": list(t), "order": list(order), **search_key.row(sc, len(seeds), timed), **fresh(s, order, sl),
                                "orders": n, "battles": b,
                                "slots": full_slots(tpl_, order, sl, pets_of.get((s, order), ())),
                                "rows": [row_of(grid[s], q) for q in full_slots(tpl_, order, sl,
                                                                                pets_of.get((s, order), ()))]
                                if s in grid else None,
                                "pets": pets_json(tpl_, grid.get(s), order, sl, pets_of.get((s, order), ())),
                                "pet_search": pet_search_json(pet_info.get((s, order)), timed),
                                "twin": link_of(tpl_, order, sl, grid[s], ratios.get((s, order)),
                                                pets_of.get((s, order), ())) if s in grid else {}}
                               for ps, t, order, sc, n, sl, b in placed if ps == s],
                    "artifacts": [{"order": list(order),
                                   "ranking": [{"artifact": a, "level": lv,
                                                **search_key.row(sc, len(seeds), timed), "host_errors": err}
                                               for (a, lv), sc, err in by_art[(s, order)]]}
                                  for ps, _, order, _, _, _, _ in placed if ps == s and (s, order) in by_art]}
        if s in left:  # the ranking does not cover these teams
            saved[s]["left_out"] = {"teams": len(left[s][0]), "of": len(teams), "reason": left[s][1]}
        if s in searched:
            saved[s]["searched"] = searched[s]
            if searched[s]["played"] < searched[s]["of"] and not any(
                    r["wins"] >= len(seeds) and not ended & set(r.get("team", ())) for r in (*saved[s]["ranking"], *saved[s]["placed"],
                                                      *(r for a in saved[s]["artifacts"] for r in a["ranking"]))):
                partial.add(s)
                print(f"stage {s}: a team that wins every seed was {not_found(searched[s])}")
        if s in rec_info:
            saved[s]["records"] = rec_info[s]
        if s in lower_info:
            saved[s]["lower"] = lower_info[s]
        if s in flips:
            saved[s]["flip"] = flips[s]
        if unsure[s]:  # shown, but not in a row: it ranks nowhere
            saved[s]["unconfirmed"] = [
                {"order": list(t), "slots": full_slots(tpl_, t, sl, pets_of.get((s, t), ())), **search_key.row(sc, len(seeds), timed), **fresh(s, t, sl)}
                for t, sl, sc in unsure[s]]
            top = saved[s]["unconfirmed"][0]
            print(f"stage {s}: {len(unsure[s])} more formation{'s' if len(unsure[s]) > 1 else ''} won every seed and did not hold on fresh ones (`unconfirmed`"
                  f" of the result); the best: {top['order']} on squares {top['slots']}{held_text(top)}")
        for _, t, order, sc, n, sl, b in (p for p in placed if p[0] == s):
            print(f"  placed ({n} {'placements' if args.place_search == 'squares' else 'orders'}, {b} battles):"
                  f" {sc.wins} of {len(seeds)} wins,"
                  f" {named(sc)}{secs_text(sc, timed)}{held_text(fresh(s, order, sl))} (pool order {before[t].wins},"
                  f" {mean(before[t])}{secs_text(before[t], timed)}):"
                  f" {list(order)}")
            if args.place_search == "squares":
                print(f"    squares {list(sl)} (row 1 = front, row {max(row_of(grid[s], z) for z in grid[s])} = back): "
                      + ", ".join(f"{h}{'' if i < len(order) else ' sub'}@{q} row {row_of(grid[s], q)}"
                                 for i, (h, q) in enumerate(zip(team_units(team, order), sl))))
                pi = pet_info.get((s, order))
                if pi:
                    n_u = len(team_units(team, order))
                    ps = sl[n_u:]
                    won = ("the hero phase's squares" if pi["from"] is None
                           else f"start {list(pi['from'][n_u:])}")
                    print("    pet squares: " + ", ".join(
                        f"pet {t}@{q} row {row_of(grid[s], q)}" for t, q in zip(pets_of[(s, order)], ps))
                          + f" (start squares {list(tpl_['pet_start'][:len(ps)])}, score {pi['start'].wins} of"
                          f" {len(seeds)} wins, {mean(pi['start'])}"
                          f"{secs_text(pi['start'], timed)}; final {sc.wins} of"
                          f" {len(seeds)} wins, {mean(sc)}{secs_text(sc, timed)} from {won};"
                          f" {pi['placements']} placements, {pi['battles']} battles)")
                elif (s, order) in from_rec and len(sl) > len(team_units(team, order)):
                    n_u = len(team_units(team, order))
                    print("    pet squares: " + ", ".join(
                        f"pet {t}@{q} row {row_of(grid[s], q)}" for t, q in zip(pets_of[(s, order)], sl[n_u:]))
                          + f" ({from_rec[(s, order)]})")
                tw = link_of(tpl_, order, sl, grid[s], ratios.get((s, order)), pets_of.get((s, order), ()))
                if tw:
                    bonus = f", ATK +{tw['atk']:.0%}" if tw["atk"] is not None else ""
                    what = (f"{tw['n']} linked (with {tw['linked']} on {tw['between']})" if tw["between"]
                            else "2 linked (" + no_unit_reason(grid[s], tw["elijah"], tw["lailah"]) + ")")
                    print(f"    twin link: Elijah (84) on {tw['elijah']}, Lailah (5016) on {tw['lailah']}: {what}{bonus}")
        if timed:
            line_ = fastest_line(s, {**before, **{p[1]: p[3] for p in placed if p[0] == s}}.values(), len(seeds))
            if line_:
                print(line_)
        for _, _, order, sc, _, _, _ in (p for p in placed if p[0] == s and (s, p[2]) in by_art):
            ranked = by_art[(s, order)]
            best, top, _ = ranked[0]
            print(f"  artifact for {list(order)} (template's: {sc.wins} of {len(seeds)} wins,"
                  f" {mean(sc)}{secs_text(sc, timed)}): best {best[0]} lv {best[1]}"
                  f" ({art_info.get(best[0], (0, ''))[1]}) {top.wins} of {len(seeds)} wins,"
                  f" {mean(top)}{secs_text(top, timed)}")
            for (a, lv), asc, err in ranked:
                print(f"    {a} lv {lv} ({art_info.get(a, (0, ''))[1]}): {asc.wins} of {len(seeds)} wins,"
                      f" {mean(asc)}{secs_text(asc, timed)}"
                      + (f" ({err} host errors: not a result)" if err else ""))
    if args.json:
        doc = {"inputs": {"stages": list(args.stage or ()), "captures": [str(c) for c in args.captures],
                          "ults": args.ults, "seeds": args.seeds, "phase1_seeds": args.phase1_seeds, "top": args.top,
                          "size": args.size, "place": args.place, "place_search": args.place_search,
                          "place_when": args.place_when, "effort": args.effort, "fit_minutes": args.fit,
                          "place_top": args.place_top, "place_moves": args.place_moves,
                          "pet_search": args.pet_search, "pet_top": args.pet_top,
                          "artifacts": args.artifacts, "extra": args.extra, "seed_list": seeds,
                          "what_if": what_if_doc(applied),
                          **({"records": rec_key} if rec_key else {}),
                          **non_default_options(args),
                          **({"ended_hires": sorted(ended)} if ended else {}),
                          **({"key": search_key.KEY_TIME} if timed else {}),
                          **({"battle": {"kind": args.battle_kind, "std_level": args.std_level, "mode": battle_mode,
                                         **({"field": args.battle_field} if args.battle_field else {}),
                                         **({"npcs": {str(rows[s_][0]): [list(n) for n in n_]
                                                      for s_, n_ in npcs_of.items() if n_}}
                                            if any(npcs_of.values()) else {}),
                                         # OPT-76: a Defend group without its entry was searched before the square was kept free
                                         **({"crystals": {str(rows[s_][0]): q_[0] for s_, q_ in held_of.items() if q_}}
                                            if any(held_of.values()) else {})},
                              "stages": list(rows)} if args.battle else {}),
                          "buff": {"mode": mode, "id": buff.id if buff else None, "level": buff.param if buff else None,
                                   "phase": buff.phase if buff else None, "day": buff.day if buff else None,
                                   "text": buff_text},
                          "pets": pets, "regular_line": next(iter(kinds.values()))[0],
                          "template_hash": tpl_hash, "pack_hash": pack_hash(), "account": account, **luajit.stamp(), **checked,
                          "cost": {**cost, "estimated_seconds": list(plan["seconds"]["total"]), "workers": args.workers}},
               "stages": {str(s): v for s, v in saved.items() if s not in partial},
               **({"partial": {str(s): saved[s] for s in sorted(partial)}} if partial else {})}
        write_json(args.json, doc)
    if n_open:
        print(f"pet start squares: {n_open} of {n_to_place} placed teams have no camp pet; their heroes were placed"
              " over every square of the stage")
    if n_one:
        print(f"pet start squares: {n_one} of {n_to_place} placed teams have a camp pet of one unit; their heroes were"
              " also placed over the start square it leaves empty")
    if args.place_search != "squares" and args.pet_search == "squares" and args.place and pets and team["pet_start"]:
        print("pet squares: not searched (--place-search all or swap leaves the pets on their start squares)")
    elif pet_info:
        better = sum(i["final"] > i["start"] for i in pet_info.values())
        print(f"pet squares: improved {better} of {len(pet_info)} placed teams with pets;"
              f" {sum(i['battles'] for i in pet_info.values())} battles")
    if by_art:
        print(f"artifacts: {len(by_art)} teams x {len(arts)} artifacts, {len(by_art) * len(arts) * len(seeds)}"
              f" battles, {art_time:.0f}s")
    if placed:
        print(f"placement ({ {'all': 'all orders', 'swap': 'swap search', 'squares': 'squares search'}[args.place_search] }):"
              f" {len(placed)} teams, {sum(p[6] for p in placed)} battles, {place_time:.0f}s")
    return 0


def not_found(searched):
    """What a partial search without a winner says (`searched` of its stage): never that there is none."""
    return f"not found in {searched['played']} of {searched['of']} teams: the others were not played"


def _rank(results):
    """_battle results (stage, team, seed, result, damage, ms) -> [(team, Score)], best first: more wins, then less
    time over the won seeds, then more damage (a host error counts as a loss with no damage and no time). Stable:
    equal scores keep the order played. A result without `ms` (a `_play` 5-tuple) raises."""
    score = {}
    for _, t, _, res, dmg, ms in results:
        score[t] = score.get(t, Score()).add(res, dmg, ms)
    return sorted(score.items(), key=lambda x: x[1], reverse=True)


if __name__ == "__main__":
    sys.exit(main())
