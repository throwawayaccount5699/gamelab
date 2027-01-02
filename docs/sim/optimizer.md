# Formation optimizer (OPT)

Given an enemy formation and a hero pool, find teams with a high win rate by running the simulator. PvE only and
offline: it plays the game's own config monsters in the hosted engine, never another player's team and never
against a live server ([../../AGENTS.md](../../AGENTS.md), hard rules).

## Before a search (maintainer decisions 2026-12-19)

The work folder holds the
game's code. From now on the agent finds out how a mode or a mechanic works, works out the best approach, and brings
the maintainer a recommendation with evidence. [AGENTS.md](../../AGENTS.md) section 5 has the short rules; this is the
full text.

### How to work

- **Sources**, all local: decoded Lua and configs (`WORK/igame`, `WORK/decompiled`), the hot-update pack, the IL2CPP
  dump, REA with Ghidra, the hosted battle engine, captures, stored battle records, other players' shared lineups, and
  collected lineup pictures in `WORK/top-lineups`.
- **What the maintainer says about the game is a lead to verify.** If the files disagree, show both.
- **Ask the maintainer only for decisions**: priorities, spending, scope, account use. Never for a fact the files hold.
- **Test what you read** in the engine with a small controlled comparison: the same team and seeds, one thing changed.
- **Compare with top players before showing a result.** If ours is worse or looks odd, find out why first.

### The mode brief (required, one per mode)

No search for a mode is built or run until the mode has a row in the mode table with every field below, each with its
source (file and line, config table and column, or rule-screen key) and a tag (READ IN CODE, READ IN CONFIG, MEASURED,
ASSUMED):

1. **Score and rank.** What one battle records, what the ranking or the reward sorts by, the tie-breaks, and whether
   the server keeps the best attempt or a sum.
2. **Time limit**, and what a timeout means (a loss, or the score so far).
3. **Teams.** How many, how large, whether heroes and artifacts are shared between teams, race and job limits, hired
   or borrowed heroes, camp pets.
4. **Attempts.** Free per day or week, and bought ones. Live play uses the free ones only.
5. **Buffs and special rules**: mode and season buffs, std level, weekly modifiers, boss phases.
6. **Which heroes are allowed.**
7. **Top players.** What they field in this mode, and how our best compares.
8. **What our search optimises**, and the gap to item 1.

The search's key is the mode's ranking rule from item 1. A win alone is the aim only where the game ranks nothing else.

### The hero brief (required before a hero is searched)

Before a search fields a hero, know what the hero's skills reward: position, allies, timing, enemy type. Read the
hero's script and skill rows, then confirm the effect in the engine. A hero whose value depends on squares or on
partners is evaluated with those in place, never only on default squares ("Position and partners" below).

### What each search aims for

The maintainer's stated aims, to be confirmed in the files: PvP, campaign stages and Union Campaign win, then the
fastest time; Dream Hunt all bosses, then the fastest total time; Dream Realm and other damage modes the highest damage,
and the faster kill when teams tie on a kill; kill-count modes the most kills.

Read on the hot-update pack (1 read each; Lua line numbers are of `WORK/decompiled/hu_*.lua`, rule keys are
rows of the config table `Rule`, rank boards are rows of `RankBoard`, whose columns the client shows as the server
sorted them). Shared by every mode: the battle limit is 90 s (`ed.DefaultBattleTimeLimit`, hu_game_base.lua 37884; no
mode, group or field column changes it, READ IN CODE), and the engine's result judge (hu_game_module1.lua 85050-85306)
turns a timeout into a loss unless the mode's category has `RealFail` off or the group's pattern is endless.

| Mode (internal name, battle mode) | Real rule | Source | Our search today | Gap |
|---|---|---|---|---|
| Campaign stages: AFK, Season and Phantimal Apex (Stage, 17) | Win or lose; a timeout loses. Ranked by the number of stages cleared. **No clear time is recorded or ranked.** A stage record's list entry carries wins of total, power and a date and no time; the full record holds the battle's seconds (9,017 of 9,017 stored stage records, MEASURED). Unlimited tries | Judge 85155-85303; rule keys `StagePhaseRankBoard`, `StageSeasonRankBoard`; `BtRecordEntry` (msg schema) has no time field. READ IN CODE and CONFIG | `tools.lineup --score win`: (wins, lower battle time of the won seeds, damage) over the seeds (`_rank`). Every team of the pool is ranked, so it does not stop at the first win. Under `needed` (quick and standard effort) no placement is searched once a team wins every seed. `tools.push` (OPT-68, [Push plan](#push-plan-opt-68)) carries the winners of the stages below to the stages ahead without a search | Decided 2026-12-19: the fastest win is the best formation (below). Built by OPT-65 part 1: the lower battle time is the second key, damage the third. A team that wins every seed is never placed or improved |
| Arena (LocalArena, 11 and 12) | Win or lose; a timeout loses for the attacker; no time is recorded. A ticket draws three opponents and is spent at the draw; the player attacks one, resets the three (5 a ticket, more with a privilege) or gives up. A result moves both scores by an Elo step (K 20, scale 400, zero-sum). The score sets the tier, and the tier the daily, weekly and season rewards; the battle reward is the same for a win and a loss. One team a side; the attack team is saved per map and the defender picks the map (6 maps); levels are standardised. Above the hall threshold the ranking uses hall points, and the config has a score limit for promotion matches below that threshold; that a match opens at the limit is ASSUMED | Rule key `LocalArena`; judge; choose view hu_game_module2.lua 76807-76873, 76966-76996; `Param` `LocalArena_*`; `LocalArenaReward`, `LocalArenaDefendMap`, `LocalArenaRankPoint`, `LocalArenaTopPoint`. READ IN CODE and CONFIG. Elo step, ticket at the draw, no buff in the battle data: MEASURED (`tools.arena census`). A reset has no cost in the client: READ IN CODE. A buff week, hall and promotion rules: ASSUMED | No search. `tools.arena advise` (OPT-48) compares the three listed opponents against the saved attack team of each one's map: chance of a win on held-out seeds, points for a win and a loss, expected points | The aim is the expected points of one ticket. Not modelled: resets, tier thresholds, weekly rewards, hall and promotion rules, a buff week. No team is chosen: a team for another map, or a new one, needs the hero briefs first |
| Supreme Arena (WzArena, 38) | Best of three rounds with three teams; rank swap; no time | Rule key `WzArena`. READ IN CONFIG | None | Three teams, one objective: rounds won |
| Supreme League (Championship, 89 and 90) | Swiss stage: wins, then surviving heroes in won matches, **then the shortest total battle time in won matches**. Knockout: at a timeout the side with more survivors, then HP share | Rule keys `ChampionshipQualificationR2`, `ChampionshipKnockout`; the engine records survivors and seconds (module1 52316-52338). READ IN CODE and CONFIG | None | The one PvP mode where time counts, as the third key |
| Union Campaign (MagicTalentTower, 96) | Clear the waves of a stage; guild ranking by progress and highest wave; no time. One borrowed ally hero a day | Rule key `MagicTalentTower`; rank board 110. READ IN CONFIG | `--score win`: (wins, lower battle time of the won seeds, damage) | Time earns nothing. The borrowed hero is not fielded (`shortcut:` in "Union Campaign") |
| Dream Hunt (BossRace, 94) | Per boss: kill, time (the full limit when not killed), damage share. Rank: bosses killed, then total time, then damage share on the unkilled. The week's best record counts | Rule key `BossRace` items 2 to 4; rank board 108. READ IN CONFIG; kills before time is ASSUMED: rule order 4 names kills, total time, damage share, order 5 ranks by the week's shortest total time. An unkilled boss costs 90 s, so four fast kills can beat five slow ones on time | `rank` = (kills, lower total time, points), best of N attempts; the climb uses `reach`, and `--converge` adds joins of scored teams and restarts | The rank key matches order 4; that kills come before time is ASSUMED. The split search has no placement seeds for the twins (below) |
| Dream Realm (DreamBoss, 14 and 28) | Every battle counts as a victory (`RealFail` off). Rank: highest difficulty, then highest damage. A kill on a normal level opens the next level. **The top level of every boss is endless: the boss cannot die** (66 of 66 bosses, MEASURED in config). The record holds damage only, no kill time | Rule key `DreamBoss`; rank boards 4 and 22; module1 51573-51594. READ IN CODE and CONFIG | `--score damage`: damage only, every battle forced to a win. `--search climb` (OPT-53): the same score summed over seeds. Full brief below the table | On the endless level the key is right and no tie on a kill exists. Below it, a kill is a step up in difficulty, not a tie; the faster kill is our own tie-break and is not in the key |
| Primal Lord (MegaBoss, 36) | Every account of a district (older bosses: of a server) attacks one boss whose HP pool the server keeps. The pool comes in with each battle's data and the engine starts the boss from it (4 of 4 recorded battles, MEASURED). Rank: **the highest damage of one battle** (READ IN CONFIG; the reply's best is a maximum, not a sum, MEASURED). `RealFail` is off, so a wipe or a timeout keeps the damage. Rage: the group's pattern script gives the boss stacks for the damage it has taken in this battle, and the stacks raise its ATK, armour and resistance and divide the damage it takes (READ IN CODE; not measured). 3 free tries a day, none carried over (READ IN CONFIG; MEASURED in 4 panel replies); the server picks the seed (MEASURED 4 of 4). The server also cuts the pool daily (table `MegaBossAutoWeak`, which the client never reads; how it is applied is ASSUMED). Tie-break: none readable (ASSUMED) | Rule keys `MegaBoss` (server bosses) and `WzMegaBoss` (district bosses), item 4; rank boards 18 and 41; counter `MegaBossDailyTicket`; the pattern script; module1 134598-134697. READ IN CODE and CONFIG. | `tools.primal climb` (OPT-59): from a shared lineup or an own battle, one change at a time, keyed on the damage summed over the seeds (a mean), with the boss's pool in the battle input; then a pass over the pet's squares. `back-test` rebuilds the recorded battles from the login, 4 of 4 (MEASURED, 1 run). Details: ["Primal Lord (OPT-59)"](#primal-lord-opt-59) | The climb keys on the mean, the game ranks the best single battle: the report ranks finalists by the expected best of 3 tries on held-out seeds. Bought attempts and the tie-break are not modelled. The engine's parity with the server at high rage stacks is ASSUMED |
| Titan Reaver (BossRush, 54) | Two bosses in a row, two teams; the damage on both is summed; three phases, ranked by damage per phase and in total | Rule key `BossRush`; module1 51802-51831. READ IN CODE and CONFIG | None | No adapter. Aim: the sum over both teams |
| Legend Trial and its season towers (Tower, 20 and 21) | Win a floor; ranked by floor; one faction per tower; no time | Rule keys `Tower`, `EpTower`; rank board 26. READ IN CONFIG | `--score win` per floor: (wins, lower battle time of the won seeds, damage); with `--carry` the [floor ladder](#floor-ladder-opt-73) ends at the first team that wins every seed | None in the key |
| Dura's Trials (IdolTowerPro, 73 and 75) | Win a floor; mode 75 is the Defend pattern: a unit alive at the limit wins, and the battle ends when the unit on the crystal's square dies: **no unit may stand on that square**, `PatternParam[3]` of the floor's group (`docs/sim/rules.md`, "Defend groups"). No ranking | Rule keys `IdolTower1`, `IdolTower2`; judge 85170-85181. READ IN CODE and CONFIG | `--score win`: (wins, lower battle time of the won seeds, damage); with `--carry` the [floor ladder](#floor-ladder-opt-73); mode 75 prints UNVERIFIED | Mode 75 has no reference battle |
| Stellar Ascent (TowerRaid, 81) | A season event tower: 3 phases of 7 days, 12 floors each, played solo or in a live team of 2 or 3 players. **A floor is won or lost and nothing else is recorded**; a timeout loses; one first-clear reward per floor and player. No ranking: none in the rule screen or the client (that the server keeps none is ASSUMED). 3 heroes each when solo or in a pair, 2 each in a trio, against 5 enemies (the trio rule was not found in the client: ASSUMED enforced by the server). **The server plays the battle** and pushes the result with the battle's data, so the seed is the server's. Heroes are clamped to a standard level whose baseline rises every day: a hero below the day's baseline is raised to it, one above the cap is cut to it (the English rule text says the opposite of the config, which the code reads). The open raid's floors carry a field effect (36 of 36 floors, none in the two raids before it, MEASURED): the player side's damage is cut for each level its two highest heroes are below the floor's enemy level, and raised for each quality step of its two best (READ IN CODE; MEASURED in the host, `tools.raid check --raid 9`: 108 of 108 battles at the rule's two values; not confirmed against the server). No attempt counter in the client; unlimited tries is ASSUMED | Rule key `TowerRaid`; tables `TowerRaid`, `TowerRaidFloor`, `TowerRaidPhase`, `StdLv`; the team battle model, hu_game_module5.lua 174729-175521 and 176391-176438; the field effect's skill script. READ IN CODE and CONFIG. | `tools.raid search` (OPT-60): per floor a team of 3 and its squares, by wins of seeds, then the faster win. Full brief below the table | No reference battle: every result is UNVERIFIED. Solo only: a team of 2 or 3 players is not searched |
| Treasure Rush (IdleArena, 95 and 97) | A 14-day event: 1 day to prepare, 12 battle days, 1 day of results. The player saves the teams; **the server plays every battle**, 20 a day per team, against random teams of the same tier. 2 to 5 teams by tier; no hero or artifact in two teams (READ IN CODE, the generic multi-team screen; that the server enforces it here is ASSUMED); both sides are set to one standard level. A battle records win or loss and the points after it, no time and no damage; ranked by points. A timeout loses for the attacking side. The client has no battle request: it shows replays of battles the server played | Rule key `IdleArena`; tables `IdleArena`, `IdleArenaRank`, `IdleArenaRankScore`, `StdLv`; rank board 109; the feature's 6 requests in the schema, none a battle. READ IN CODE, CONFIG and SCHEMA. **The points formula is the server's**: the client reads none of its columns (0 reads, MEASURED). | None. `tools.arena`, `tools.team_split` and `tools.multi_field` hold reusable parts; `tools.fetch_records` refuses the mode's share type | No adapter, no reference battle. Aim: the most wins over all the tier's teams together, then the wins of the weakest team (our own tie-break); ASSUMED until the points formula is fitted |
| Winter Hunt, an event on Bounty Contract (GuildHuntRally, 98) | **Not a Dream Hunt variant**: a one-week event on the guild mode Bounty Contract. A member saves one team of five; a hunt is a guild rally, and when it ends the server fights each member's saved team against one boss and stores each member's damage (that the server runs the battle is ASSUMED from the client holding no battle request, view or record for it). Every battle ends as a victory (`RealFail` off); **a hunt fails on too little damage**. That it succeeds when the members' damage together reaches the level's clear HP is ASSUMED: the client never reads that column. No ranking. The event adds special creatures and quests that count hunts and medals, not damage | Rule keys `GuildHuntRally` and `GuildHuntRallyAct`; tables `GuildHuntRallyThiefLevel`, `GuildHuntRallyAct`; the feature's 8 requests, none a battle, hu_game_common3.lua 141253-141556. READ IN CODE and CONFIG. | None. **The host stops on the group's script log line**, which only `tools.mode_smoke` lists as pending; with it treated as handled 42 of 42 groups fight (MEASURED, SIM-15) | No adapter. **No battle can be replayed**: no reply carries battle data. Aim: the saved team's damage as a share of the level's clear HP (ASSUMED); above it more damage earns nothing |
| Heroic Gauntlet (EliteChallenge, 47 and 76) | Defend the crystal for 90 s while enemies keep coming; three levels, one fixed group each. `RealFail` is off, so every battle ends as a victory, but it **ends early when the crystal or the whole team dies**. Per level the server keeps the highest kill count and the longest survival time, not a sum (READ IN SCHEMA). The reward is thresholds: three quests a level, each for one battle that finished one challenge (a kill count, or the seconds survived on a level of type Survival). The rank board shows kills; no rank reward was found (ASSUMED from the missing table). One team of 5 a level, no race or class limit, a hero may fight on all three levels; **no unit may stand on the crystal's square** (`docs/sim/rules.md`, "Defend groups"). Attempts: no counter in the state or the client, so unlimited (ASSUMED). Heroes, artifacts and quality are set by the std level, camp pets are banned (rule 2 fields none), one field effect; the player may use auto | Rule key `EliteChallenge`; tables `EliteChallenge`, `EliteChallengeQuest`, `Counter`, `BattleLimit`, `StdLv`, `BattleModeCategory` 23; rank board 81; module1 33903-34047, 51925-51941, 52517-52547. READ IN CODE and CONFIG | `tools.lineup --battle GROUP:2 --std-level N --ults auto` with `--score kills`, or `--score survival` on a Survival level: every battle counts as a win and the number alone decides (OPT-76) | The reward is thresholds and the server keeps the best try; we rank the mean over the seeds (a mean at a threshold proves that one seed reaches it). Ties stay unbroken. No recorded battle of mode 76 to check against |
| Battle Drills (GRaid, 15, 16 and 33) | A guild map of strongholds, paths and a final boss, in rounds. The client plays the path battles, which are won or lost. **The server plays the stronghold (33) and boss (16) battles** from one request and records damage; the enemies' health carries over between the members' battles, and a stronghold falls when its guards are dead. The guild board sorts by round, then total damage. `RealFail` is off, so a timeout keeps the damage (3 of 3 recorded battles, MEASURED). 5 heroes a battle; each hero pays 1 stamina, gets 1 back a day and banks 3 days. Heroes sent out before any stamina is spent start full, a later one starts at 0, so the first heroes are a commitment and a day's teams share no hero. Camp pets are allowed; the server adds player buffs whose table is not read | Rule keys `GuildRaid`, `GraidHeroBag`; tables `GRaidArea`, `GRaidAreaBattle`, `GRaidPath`, `GRaidMap`, `GRaidRankReward`; rank boards 6 and 33; `BattleModeCategory` 7; the feature's requests in the schema. READ IN CONFIG and SCHEMA | `tools.lineup --battle GROUP:19 --std-level N --score damage` on a stronghold's group, then a second team from the heroes left | Our battle has no server buffs and full-health enemies, so it ranks teams and does not predict the number. Parity: 3 of 3 recorded mode-33 battles replay exactly |
| Relentless Rumble (GymChallenge, 48) | A new enemy appears at each kill; ranked by enemies defeated within the 90 s. The engine records the kill count | Rule key `GymChallenge`; rank boards 59 and 60; module1 51701-51724. READ IN CODE and CONFIG | `--score kills` takes its groups (OPT-76) | No adapter; whether the best battle or a sum ranks is unread |

Other damage modes read in one line each: Ravaged Realm (difficulty, then damage), Guild Supremacy, Horn Rally, Harvest
God (damage). Not determined: every board is sorted by the server, so an order is READ only where a
rule screen states it (Supreme League, Primal Lord, Ravaged Realm) and ASSUMED from the column order
elsewhere (for Dream Hunt two lines of the rule screen differ, see its row); the Titan Reaver total; attempt
counters for Relentless Rumble (Stellar Ascent: the client holds none, see its row); whether heroes are shared between teams outside Dream Hunt and Treasure Rush. Native code was not needed
for these rows.

#### Dream Realm mode brief (OPT-53)

Config and rule screens are of the hot-update pack (1 read each).

| Field | What the files say | Source and tag |
|---|---|---|
| 1. Score and rank | A battle records damage. Each normal level pays rewards for the damage of one battle, and a kill opens the next level. Daily rewards go by the highest level reached and by rank; rank is by level, then damage. The level of a boss is kept when the day's boss changes. That the server keeps the best single battle, not a sum, is ASSUMED | rule screen `Rule` `DreamBoss` orders 2 to 4, rank boards 4 and 22 (READ IN CONFIG); module1 51573-51594 and `IsDreamBossLastBattleTodayNewDamage`, hu_game_module6.lua 81650 (READ IN CODE) |
| 2. Time limit | 90 s. A timeout is not a loss (`RealFail` off): the damage so far counts | `ed.DefaultBattleTimeLimit` and the result judge, above (READ IN CODE) |
| 3. Teams | One team of five heroes and one artifact, so nothing is shared between teams. A hired hero whose hire expired is left out; an active hire is ASSUMED usable; no borrowed hero (ASSUMED). The level's default rule fields no camp pet (396 of 396 levels). Two boss groups field an NPC. Race limits come from the field's `BattlePrLimit` rows | `tools/modes.py` `team_limits`, `leave_out_expired_hires` (READ IN CODE); `lineup.use_camp_pet` over the levels (MEASURED, 1 run); [rules.md](rules.md) "Field NPCs" |
| 4. Attempts | 5 free a day and 10 that can be bought a day, both refreshed at 00:00 UTC, none carried over. One purchase giving one attempt is ASSUMED, and so is the count without effects: the free row names an effect key that was not read | `ParamCD` rows 15 (`DreamBossDailyTicket`) and 57 (`DreamBossDailyPurchaseTicket`), READ IN CONFIG |
| 5. Buffs and special rules | Std level from `DreamBossStdLevel[min(day, rows)][season]`; the level's default `BattleAttrRule`; HP an own hero loses to an ally's effect (not its own) is cut to 1; the last level is endless and its boss cannot die. No season or weekly hero buff was looked for (ASSUMED none) | hu_game_common3.lua 33766-33797 (READ IN CODE); rule screen orders 5, 7, 8 (READ IN CONFIG) |
| 6. Which heroes are allowed | Every owned hero that passes the field's `BattlePrLimit`; only race limits are read, any other type stops the run | `tools/modes.py` `team_limits`, `allowed` (READ IN CODE) |
| 7. Top players | Collected pictures, read by `tools.examples`. How our best compares is not known | `tools.examples stats` and `--search climb --show` |
| 8. What our search optimises, and the gap | `tools.lineup --score damage` and `--search climb`: damage of the account's own team, the climb summed over its seeds (mean). Gap: the game counts one battle (ASSUMED the best), so a mean is not the best attempt; a level's reward thresholds are not read, and a kill below the endless level is not in the key | `tools/modes.py` `dream_sum` (READ IN CODE) |

**Where the files disagree with the stated aims.** (1) Campaign stages, Arena and Union Campaign record no time: the
fastest win is a preference of ours, not a game rule. (2) Dream Realm teams do not tie on a kill where it matters: the
top level cannot be killed, and below it a kill moves the player up a level. (3) Dream Hunt has the
damage share as a third key, and kills before time is ASSUMED. (4) Kill-count modes exist: two, neither with an adapter.

**Campaign searches and speed** (READ IN CODE, `tools/lineup.py`): the key is (wins, lower battle time of the
won seeds, damage) (`_rank`, OPT-65); under `--score damage` the damage alone decides. `teams_to_place` returns no team under `needed`
when the best team wins every seed. So a campaign search does not stop at the first win and ranks the winners by speed,
but a stage with a sure winner gets no placement search at all. `gamelab/sim/optimize.py` (the older
`tools.optimize`) has time as its third key, after damage. `tools.nearby run` stops at the first rung with a winner
and places nothing.

#### Legend Trial mode brief (OPT-63)

Config and Lua are of the hot-update pack (1 read each); the counts are over the 800 floors of the season towers (1 run).

| Field | What the files say | Source and tag |
|---|---|---|
| 1. Score and rank | A floor is won or lost, and the next floor opens after it. The board has one column, the floor. No time and no damage is shown or kept in the tower's state. The tie-break is the server's: ASSUMED unknown. One reward per floor | `TowerModel`, hu_game_common2.lua 16505-16552 and 17248 (READ IN CODE); rank board 26, `TowerFloor.Rewards` (READ IN CONFIG) |
| 2. Time limit | 90 s. A timeout is a loss (`RealFail` on) | `ed.DefaultBattleTimeLimit` and the judge, hu_game_module1.lua 85155 (READ IN CODE); `BattleModeCategory[10]` (READ IN CONFIG) |
| 3. Teams | One battle, one enemy wave, one team of at most five heroes. Each tower lets in one race (800 of 800 floors, no other limit), so no hero fits two towers and nothing is shared. The floors' attribute rule allows camp pets. A hired hero whose hire expired is refused by the formation code; no rule for this mode was found that refuses an active hire, so that it may play is ASSUMED | `BattleField.PrLimitArray` and `MaxHeroNumber`, `BattleAttrRule` (MEASURED, 1 run); hu_game_common2.lua 213168-213200 (READ IN CODE) |
| 4. Attempts | No counter found in the model, the messages or the rule screens: unlimited tries is ASSUMED. Each tower is open on three days a week and all four on Sunday. The days are in the display text, and the server's flag decides: the towers that the text names equal the flags of 116 of 116 saved replies (MEASURED, 1 run; `tests/test_today_sheet.py` counts again). That the day starts at 00:00 UTC is ASSUMED. The client plays the battle; the server gives the seed with the battle's data and can check the result. **Sweep**: on an open day floors can be passed without a battle, see [rules.md](rules.md) "Legend Trial sweep" | rule keys `Tower`, `EpTower`, `Tower.DisplayRule` (READ IN CONFIG); `isOpen` and `openTypes`, hu_game_common2.lua 16049-16200 and 16530; the message schema (READ IN CODE) |
| 5. Buffs and special rules | None on the field: no field effect, no field NPC, no pattern (800 of 800 floors). Season growth counts and no standard level is set. Floors open in three blocks, one per season phase. The season towers open once all four base towers are finished | `BattleField`, `BattleGroup` (MEASURED, 1 run); `TowerFloor.UnlockCondition`, `TowerSeason`, rule key `EpTower` (READ IN CONFIG) |
| 6. Which heroes are allowed | Every owned hero of the tower's race. Celestial and Hypogean heroes fit no tower | `BattlePrLimit` (READ IN CONFIG); `tools/modes.py` `team_limits`, `allowed` (READ IN CODE) |
| 7. Top players | - | - |
| 8. What our search optimises, and the gap | A win on every search seed. The mode ranks nothing else, so carrying the team of the floor below stops at the first team that wins every seed; a full search also ranks by battle time, which is our own tie-break. The engine reproduces 17 of 17 recorded battles of the mode (MEASURED, `tools.replay_all`). Gap: a team that wins some seeds could still pass a floor by retrying, and the search does not count that as solved | `tools/lineup.py` `_rank` (READ IN CODE) |

#### Dream Hunt mode brief (OPT-47, OPT-63)

Config and Lua are of the hot-update pack (1 read each); the counts are over the 110 fields of the 22 weeks in the config
(1 run). The command is described in ["Dream Hunt (OPT-47)"](#dream-hunt-opt-47).

| Field | What the files say | Source and tag |
|---|---|---|
| 1. Score and rank | A battle records, summed over its five bosses: kills, time (the full limit for a boss that lives) and damage share. The rule screen builds the result from kills, total time and damage share, in that order, and the board shows kills, then total time. Another line of the same screen ranks by the week's shortest total time alone. The two differ when fewer kills take less time; that kills come first is ASSUMED. The server keeps the week's best single battle. The first kill of each boss in a week pays a reward | rule key `BossRace` orders 3 to 5 and 12, rank board 108 (READ IN CONFIG); `GenBossRaceOutputExt`, hu_game_module1.lua 52356-52495 (READ IN CODE); [rules.md](rules.md) "Dream Hunt score" (MEASURED) |
| 2. Time limit | 90 s per boss. A timeout is not a loss (`RealFail` off): it costs the full limit and keeps the damage share. No challenge starts in the last 30 s before the weekly refresh | `ed.DefaultBattleTimeLimit`, `time_init_limit` (READ IN CODE); `BattleModeCategory[61]`, `BossRace.ChallengeFreezeSeconds` (READ IN CONFIG) |
| 3. Teams | Five teams of at most five heroes, one artifact each. Heroes and artifacts move between teams and are not shared. The standard level bans camp pets. A hire that expired is left out; an active hire is ASSUMED usable | [rules.md](rules.md) "Dream Hunt score" (READ IN CODE); `BattleField.MaxHeroNumber`, `StdLv` (READ IN CONFIG) |
| 4. Attempts | 10 free a day, none carried over, and 10 more can be bought. One attempt plays all five bosses | [rules.md](rules.md) "Dream Hunt attempts" (READ IN CODE, MEASURED) |
| 5. Buffs and special rules | The week's standard level sets every hero to one level, raises lower qualities and never cuts a higher one, and fixes artifact level and charm quality; the rule text of one week says season spirits do not count. One boss leaves and one enters each week; the new one is the last field, the only one with a field effect (22 of 22 weeks). A few fields add an NPC on the player's side (10 of 110). Damage of one own hero to another is cut to 1. The boss: see field 8 and [rules.md](rules.md) "Dream Hunt boss" | rule key `BossRace` orders 7 and 8, `BossRaceSchedule`, `StdLv` (READ IN CONFIG); `BattleField.EffectList`, `NPCList` (MEASURED, 1 run); the script `commonbossraceevent` (READ IN CODE) |
| 6. Which heroes are allowed | Every owned hero: no field has a race, job or count limit (110 of 110) | `tools.modes` `hunt_fields` (MEASURED, 1 run) |
| 7. Top players | - | - |
| 8. What our search optimises, and the gap | `rank`: kills, then lower total time, then points, over the best of N attempts; the climb steps by `reach`, a heuristic. `--converge` goes on until no move, no join of scored teams and no restart helps. Gaps: the split search has no placement seeds for the twins; the order of kills and time is ASSUMED (field 1). What the boss means for heroes: it is immune to control and to being moved and cannot be healed, and most bosses do not walk, so a hero whose value is a stun or a knock-up loses it here | `tools/modes.py` `HuntScorer` (READ IN CODE); [rules.md](rules.md) "Dream Hunt boss" |

#### Stellar Ascent mode brief (OPT-60)

Config and Lua are of the hot-update pack (1 read each); the counts are of `tools.raid` (1 run each). The command is described in
["Stellar Ascent (OPT-60)"](#stellar-ascent-opt-60).

| Field | What the files say | Source and tag |
|---|---|---|
| 1. Score and rank | A floor is won or lost; the record holds the highest finished floor and the rewards received, no time, damage or score. One first-clear reward per floor and player; clearing a higher floor also clears and pays the skipped ones below it. Solo clears of floors 8 and 12 have quests. No ranking in the client; that the server keeps none is ASSUMED | `msg.TowerRaid` and the model's `SetData`, hu_game_module8.lua 146263-146301 (READ IN CODE); rule key `TowerRaid`, `LineQuest` (READ IN CONFIG) |
| 2. Time limit | 90 s. A timeout is a loss (`RealFail` on) | `ed.DefaultBattleTimeLimit` (MEASURED, 1 run); `BattleModeCategory[51].RealFail` (READ IN CONFIG) |
| 3. Teams | One battle on one field against 5 enemies. 3 heroes when solo, one artifact, the default rule 2, which fields no camp pet. The mode has squares of its own, not the stage board's: on raid 9 10, 11 and 10 in phases 1, 2 and 3. That the formation offers the client season's artifacts is ASSUMED | `tools.raid floors`: 108 of 108 floors in the pack have this shape (MEASURED); `lineup.group_cells` over raid 9's 36 floors (MEASURED); `PlayerSetFairy`, hu_game_module5.lua 175368-175424 (READ IN CODE) |
| 4. Attempts | No counter found: no ticket or count in the mode's message, the counter tables or the rule screen. Unlimited tries is ASSUMED. The server plays the battle and picks the seed | the message schema, hu_game_module5.lua 176391-176438 (READ IN CODE); `Param`, `ParamCD` (READ IN CONFIG) |
| 5. Buffs and special rules | **Standard level**, one per day of the raid: a clamp of each hero's season level to the day's lower and upper limit. **Field effect 91**, on raid 9 only. At battle start, `E` = mean season level and `Q` = mean quality of the two highest units of the player side; every player unit gets `MakeHpLossMulti` = `max(0, 0.1 x (Q - 13))` (more damage) and `MakeHpLossDivision` = `max(0, 0.02 x (EnemyLevel - (E + 240)))` (less damage; at 1 or more, none). A subordinate unit counts as a unit with its hero's level and quality | `CalculateStdHeroLevel`, hu_game_module1.lua 42792-42922, and the script `Tower_lvadddmgbuff` (READ IN CODE); `tools.raid floors`: effect on 36 of 36 floors of raid 9, 0 of 72 of raids 7 and 8 (MEASURED); `tools.raid check --raid 9`: 324 of 324 units at the clamp, 108 of 108 battles at the two values (MEASURED in the host) |
| 6. Which heroes are allowed | Every owned hero: the fields have no race, job or hero limit. An expired hire is left out | 108 of 108 fields (MEASURED); `tools/raid.py` (READ IN CODE) |
| 7. Top players | No shared lineup of the mode is at hand, so there is nothing to compare ours with | - |
| 8. What our search optimises, and the gap | Per floor: more wins over the seeds, then less time over the won seeds, then more damage. The game records only the win, so time and damage are our own tie-breaks. Gap: no recorded battle of the mode, so every result is UNVERIFIED against the server; solo only | `tools/raid.py` `score` (READ IN CODE) |

**Where the English rule text and the config disagree on the standard level.** The English rule screen describes the
day's level as a cut for heroes above it (READ IN CONFIG). The config and the client's code raise a hero below the day's
baseline to it, and cut only a hero above a separate, higher cap (READ IN CODE and CONFIG). The hosted engine does what
the code says: 324 of 324 units, below, inside and above the two limits, stood at the clamp (MEASURED, 1 run). Which of
the two the server applies is not confirmed until a battle of the mode is captured.

### Position and partners: the twins first

The twins (Elijah and Lailah) exist to amplify other heroes: allies on the line between the two are linked.
Read on the hot-update pack; line numbers are of an unluac copy of
the pack's `Heroes/twinssis.luae` and `twinsbro.luae`. "Twins (OPT-19)" below is the earlier read and still holds.

**What the skill rewards** (READ IN CODE unless tagged):

- **Between** is one row of hexes: the twins' start squares share one cube component, and a unit is between when it
  has that component and lies inside the twins' span on the next one (`func_GetSameLineAllyList`, 862-996). Own side
  only; heroes, subordinate units and camp pets count, summons do not. Built once before the first tick from start
  squares (MEASURED: tick 0 in 69 of 69 battles) and never recomputed: a linked unit that dies loses the buff and the
  others keep their value.
- **The ATK bonus** goes to every unit of the chain, the twins included: 25% with the twins alone, 20% each with one
  ally between, 15% each with two (MEASURED 69 of 69: the two ratios are 0.25 and 0.05;
  the skill text gives the same at every level).
- **More than ATK rides on the chain**: an energy pulse and a heal that hop along it, control immunity and haste for
  linked allies during the ultimate, a stat share between chain members that grows with the strongest member
  (awakening), and a "resonance" (the exclusive-item skill) that turns on only when every ally between the twins has
  the same tag (`func_CheckLineSameRace`, 998-1041; the skill text says faction). With one ally between it is always
  on. Whether the tag is the faction is ASSUMED from the text.
- So the pair rewards **one** ally between them, the team's main damage dealer. A second ally lowers everyone's bonus
  and can switch the resonance off.

**Limits of the search for twins teams** (READ IN CODE):

- Compositions are screened on template squares (`_play`, `default_slots`), where a chain forms only by accident, so a
  twins team can be dropped before any placement is tried.
- The seeds put "the other units in unit order" between the twins: pool order, not the damage dealers
  (`twin_placements`).
- Dream Hunt's split search and the OPT-53 climb use `local_moves` only: no twin seeds.
- Per-unit damage is saved nowhere, so which hero is the main damage dealer needs a battle.

**Other heroes like this** (sweep of the 137 roster scripts of the hot-update pack, every hero skill row and the camp
pet tables; 134 of 134 enabled heroes have a script). The mechanisms go through a small set of engine helpers and config
selectors (`battleStart_hexgonPosition`, the cube-distance helpers, the `front_start` and `back_start` target
selectors, own-side `TargetCamp` rows):

| Class | What a search must vary | Heroes |
|---|---|---|
| A. A relation to an ally's square at battle start: on the line between two units, one tile behind or in front, within 1 or 2 tiles, the same row, no ally adjacent | Squares of the hero and its partner, moved together | 29 |
| B. The team's front or rear at start (some harm the ally chosen) | Which ally is frontmost or rearmost | 11 |
| C. A named partner, or a count of a kind of ally | Composition | about 16 |
| D. A buff to the ally with the highest damage or the lowest HP | Composition (who carries) | about 25 |
| E. Extra units that take a square | How many units are placed, and where | 3, plus one camp pet |
| F. The camp pet's power squares: the ally on one of three squares beside the pet gets its buff (`CampPet.PowerPlayerCubeOffsets`) | The pet's and one ally's squares | every team with a pet of level 80 or more |

Most of these sit in skills that unlock late, so a rule applies only when the account's latest capture has the skill.
A grep sweep can miss effects in shared skill scripts: 33 of them read the start square and one was read.

### Fastest win as the key (OPT-65)

Where damage is not the mode's score, a formation search ranks by more wins, then less battle time, then more damage.
This holds for the four searches that run `tools.lineup --score win`: campaign stages, Union Campaign, Legend Trial and
Dura's Trials. The cell "Our search today" of those four rows in the
[mode table](#what-each-search-aims-for) states it.

| Item | Rule | Confirmed by |
|---|---|---|
| Key | `gamelab.sim.search_key.Score(wins, ms, damage)`: more wins, then less `ms`, then more damage. Damage stays third because every team without a win ties on time, and the placement search needs a gradient to its first win. A `Score` cannot be unpacked or compared with a tuple, so code that still expects `(wins, damage)` raises | READ IN CODE (`Score.key`, `lineup._rank`); `tests/test_search_key.py`. MEASURED (1 run, 3 stages, 3 seeds a team): on 3 of 3 the first team wins faster than the ranked team with the most damage |
| Time | `ms` is the engine's `rounds[].battleMs`, summed over the won seeds only. A loss or a host error adds no time. Printed as the mean seconds of a won battle | READ IN CODE (`lineup._battle`, `Score.add`). MEASURED (1 group, 3 seeds): above 0 and within 1 s of `battleSecs` on 3 of 3 |
| Damage mode | `--score damage` counts every battle as a win with `ms` 0, so the order is by damage, as before | READ IN CODE (`lineup._battle`). MEASURED (1 run before and 1 after, pet search and artifacts off): the saved `stages` objects are equal |
| File format | A `--score win` file has `inputs.key: "time"` and `ms` on every scored row (`ranking`, `placed`, `artifacts[].ranking`, `placed[].pet_search.start`). A damage file has neither | READ IN CODE (`search_key.row`, `lineup.pet_search_json`); `tests/test_lineup_main.py` |
| Reading a saved row | `search_key.row_key`: wins, then less `ms` when the row has it, then damage. A file saved before the key has no `ms` and ranks as it did. Used by `winners` (`tools.stage_pngs` and its copy in `gamelab/web/data.py`) and `modes.best_team` | READ IN CODE. MEASURED (1 run): 997 of 997 saved stage documents rank as before (`tests/test_saved_rank.py`) |
| Several files of one stage (the site) | Win rate, then a candidate with a "now" figure, then one with `ms` before one without, then the lower time of a won battle (`search_key.secs`: `ms` over the saved wins, also when a "now" figure sets the rate), then more damage, then the file name | READ IN CODE (`gamelab/web/data.py` `_candidates`); `tests/test_web_data.py` |

Left alone:

- Dream Realm, enumerate and climb: damage is its score. Dream Hunt: its rank already had the time (kills, lower total
  time, points). PvP has no search to switch.
- Saved results: none is ranked again with times from the history store.
- `--place-when needed`: a stage that a team wins on every seed still gets no placement search.
- `lineup._play` still returns five values, without the time, for its callers outside the search.
- `tools.optimize` keeps (wins, damage, time), which its OPT-9 and OPT-13 benchmark counts rest on. The what-if flips,
  `tools.frontier` and `tools.levers` report on a named change and keep (wins, damage).
- The site's mode pages (`gamelab/web/modes.py`) still rank the files of a floor by wins, then damage.

## Use

```sh
.venv/bin/python -m tools.optimize --group <BattleGroup> --pool 1-20 [--seeds 5] [--level 100] [--budget 300]
```

It prints how many heroes the field deploys, the best team (wins out of the seeds, damage, average battle time) and
the next best teams. Needs `WORK/igame` (`tools.decode_pkg`). Nothing is written.

## Method (`gamelab/sim/optimize.py`)

| Item | What it does | Confirmed by |
|---|---|---|
| Scoring | A team plays the group once per seed from `rng.battle_seeds(n)` (spread over uint32; seeds 1..n start `ed.rand` near 0 and 0/1 are fixed points) in `gamelab.sim.host` (the game's own engine). Score = (wins, total damage, minus total battle time), compared in that order | Engine: SIM-1 rows in [rules.md](rules.md). Damage reaches the same total on every win (MEASURED, group 102105), so time breaks ties between winners. This holds for that one group only |
| Team size | The field deploys at most `#playerPosConfig.desList` heroes, after sorting the team by slot. `capacity()` plays one battle and counts the placed heroes (`rounds[1].Input.self.slotUnits`); teams are searched at that size | READ IN CODE (game_module1 81699-81990). MEASURED over the 194 check groups with team 1-5, counting units that fought (`selfDyns`, summons included): 169 show 5, 11 show 1, 1 shows 2, 3 show 6 |
| Why size matters | Heroes in the battle message that do not deploy still change the result. So by default only heroes that will deploy are sent; `--keep-roster` searches teams of `--size` anyway, keeping the rest in the message, since whether the game sends undeployed heroes is not established | MEASURED (1 group, 1 seed). Mechanism not traced (team-wide bonuses ASSUMED); what the game sends ASSUMED |
| Roster (OPT-4) | `--roster FILE`: a JSON list of `msg.Hero` objects, each hero with its own level, quality and other fields, checked against the game's descriptor before any battle (a misspelt field is refused). Without `--pool` the pool is the roster in file order. A roster is the player's own data: keep it in the work folder | Tests: per-hero levels reach the battle (a higher level beats the default one on group 102105), a bad field raises |
| Search (OPT-13) | Starts: the pool's cyclic windows of team size (every hero in `size` starts), all played. Steepest ascent over single swaps from the best start, then from the next `--restarts` (default 2) best starts. Seeds are played in order and a team stops once it cannot reach the wins of the best team so far, resuming at its next seed if asked again (bounded; same result, fewer battles, no battle played twice). Deterministic: ties go to the earlier hero in the pool, each team is played at most once. Until OPT-13: greedy build from partial teams, then first-improvement swaps | Synthetic tests (`tests/test_optimize.py`) |
| Placement (OPT-2) | Slot order matters. `place()` swaps two slots at a time (first improvement) on the `--place` best teams after the composition search | MEASURED. Against all 120 orders (3 cases, 3 spread seeds): reached the best win count in 3 of 3 |
| Quality of the search | Local search. On the OPT-9 benchmark (7 cases, 5 seeds, pools of 10 and 15) the OPT-13 search reaches the best win count in **7 of 7** and the best team in **5 of 7** (`--restarts 3`: 6 of 7), against 5 of 7 and 3 of 7 for the greedy search, at about the same battle count (3,343 against 3,195, of 36,330 exhaustive). Over 12 pool orders per case: best win count 64 of 64. The greedy start misled because partial teams never win there and the best teams' heroes deal little damage alone | MEASURED (OPT-9 and OPT-13) |

Shortcuts: composition is searched in pool order and placed afterwards (a team that wins only in another order can be missed); both searches are local (a better team
that needs two members changed at once can be missed); without `--roster`, hero level and quality are one value for the whole pool.

## Stage lines (season 108)

Stage IDs are not stage numbers: each stage line has its own ID range, and stage n of a line is `first ID + n - 1`
(`Stage.DisplayName` equals n on every row of every line). Print the ID range and
the cap Stage IDs of every line with `GAMELAB_WORK_DIR=<work folder> .venv/bin/python -m tools.stage_lines [--season 108] [--json PATH]`; other tools
use `tools.stage_lines.stage_id(line_or_name, n)` and `stage_number(stage_id)`.

| Line | Category | Kind (side) | Count | BattleAttrRule (EnemySwapCampPet) | Phase |
|---|---|---|---|---|---|
| 2 | 1 | regular AFK (left) `EpBaseNormal` | 900 | 4 (no) | none lists it |
| 3 | 1 | regular Phantimal (right) `EpBaseSpecial` | 1800 | 9 (yes) | none lists it |
| 7 | 2 | Season Apex (left) | 334 | 14 (no) | 1 |
| 8 | 2 | Phantimal Apex (right) | 666 | 15 (yes) | 1 |
| 9 | 2 | Season Apex (left) | 334 | 14 (no) | 2 |
| 10 | 2 | Phantimal Apex (right) | 666 | 15 (yes) | 2 |
| 11 | 2 | Season Apex (left) | 600 | 14 (no) | 3 |
| 12 | 2 | Phantimal Apex (right) | 1200 | 15 (yes) | 3 |

Lines 1, 5 and 6 are SeasonType 1 (not this season; line 6 has no Stage rows). READ IN CONFIG (hosted runtime,
`StageLine`, `Stage`, `SeasonPhase`, `BattleAttrRule`; 8 of 8 season lines, 6,500 Stage rows, each ID in exactly one
line). The caps are `SeasonPhase.StageLineLimit` (flat list `name, stageID, name, stageID`); the name belongs to the
line that holds the cap ID. Apex sides: left rule 14, right rule 15, MEASURED (OPT-5). Regular lines:
AFK left and Phantimal right is ASSUMED by analogy (the rules agree, 4 without and 9 with `EnemySwapCampPet`, but
which side the client shows is not read).

## Regular lines (OPT-16)

`tools.lineup` and `tools.stage_pngs` play line 2 (regular AFK, 80001-80900, rule 4) and line 3 (regular Phantimal,
800001-801800, rule 9). `--buff-date auto` (the default) plays no daily buff on them (READ IN CODE: the client shows
the endless buff only in the endless state, which offers the Apex lines); `now`, a date or an epoch applies it anyway,
`template` keeps the template's. `BattleAttrRule.UseCampPet` is false for rules 4 and 14, true for 9 and 15 (MEASURED, read from the config at run time).
The engine itself removes camp pets when it is false (MEASURED with `share_image.units_on_field`). The
team still drops the template's camp-pet units (not a hero's subordinate) then, to match the client's request (READ IN
CODE hu_game_base.lua:50066 `fixCampPetData`), not because that decides
the battle. One run does not mix regular lines (2/3) with other lines (the daily buff differs); left and right Apex
run together. ASSUMED: what the server sends for a
regular-line battle.

## Account state (OPT-17)

`tools.lineup`, `tools.share_image` and `tools.stage_pngs` take the account from the newest login reply
(`cs_common.Dn_User`) and the battle template from the newest `stage.startBattleRound` reply of the same uid. "Newest"
is the reply's server time (`cs.Dn.svrMs`), not the order of the folders on the command line (before OPT-17,
`captures/streams/*` took the alphabetically last folder). The uid is the newest login's; `--uid` picks another, and a
template of another uid is never used. `tools.stage_pngs`
reads every folder with a login or a template, so a login captured after the last battle counts.

**Fetch sessions (OPT-36, maintainer decision 2026-12-07: simulations play the live account).** The live fetch
(OPT-30) writes every frame of its session, the login reply included, to `WORK/records/sessions/fetch-<UTC>/`.
`read_account` scans those folders (and the folders under `WORK/modes/state/`) for login replies only
(`--account-from auto`, default) and ranks them with the captures' by server time, so a login fetched after the last
capture is the one played and its parts refresh the template. Their battle templates and `btrecord` heroes are
dropped: the template and `deployed` (the hero pool) are the captures'. `--account-from none` plays the captures
only; `--account-from DIR` (repeatable) names folders. A folder of an offline-server run (a loopback server in the
stream file names) is skipped by `auto` and refused by name. The run line says "login from a fetch session" or "login
from a capture". Do not pass a session folder as a capture: its fetched records would enter the hero pool. The result key of
`tools.stage_pngs` holds the uid, the state hash and the parts played, plus the captures digest (heroes and artifacts),
not the login's or the template's server time or folder: a fetch whose login plays the same heroes, artifacts and
parts keeps the saved results, and one that changes any of them makes them stale.

With `--account newest` (default) the template's player-wide parts (`msg.BtPlayerSet`) come from the login only when
the login's server time is later than the template's; a template newer than the login (a login followed by battles in
the same capture) is the server's newer state and is kept, and the run says "template newer than login".
`--account login` always takes the login's, `--account template` always keeps the template's. The default uid is the
newest login's that has a battle template; a login-only capture of another account does not stop the run, and the
run lists the other uids with their login times (`--uid` picks one). Replies without a server time (`svrMs` 0) rank
oldest and the run warns with their folder. Each run prints the uid, the time and capture of the login and the
template, and which parts came from where. `tools.stage_pngs` puts the same information, plus a hash of the parts, in
its result key.

| BtPlayerSet part | Taken from | Confirmed by |
|---|---|---|
| `heroes` | `Dn_User.heroes`, per team (as before) | MEASURED: 28 of 28 templates byte-identical to the login's heroes |
| `uid` | `Dn_User.uid` | MEASURED 28 of 28 |
| `curAvatarSet` | `Dn_User.avatar`: `gender`, and the avatars of the `slotSets` entry whose `slotID` is `curSlotID` | MEASURED 28 of 28 |
| `jobEquips` | `Dn_User.jobEquips` | MEASURED 28 of 28 |
| `epJobEquips` | `Dn_User.epEquip.jobEquips` | MEASURED 28 of 28 |
| `campTalents` | `Dn_User.campTalent.campTalents` | ASSUMED |
| `campPets` | `Dn_User.campPet.campPets` | MEASURED 28 of 28 |
| `magicTalents` | `Dn_User.magicTalent.talents` | MEASURED 28 of 28. No effect on the stage lines: `BattleAttrRule.UseMagicTalents` is false for rules 4, 9, 14 and 15 (MEASURED from the config; READ IN CODE hu_game_module1.lua:77886 sets `useMagicTalents` from it) |
| `fairies` | the template artifact's level from `Dn_User.fairies` | MEASURED 28 of 28 |
| `buffs` | the template, then `--buff-date` (tools.phase_buff) | not account state |
| `isLeader`, `duelArtifacts`, `fixLevelUp` | the template | `duelArtifacts` has no `Dn_User` source. `fixLevelUp` is for map-object battles (READ IN CODE hu_game_module3.lua:214191-214216, `isNeedFixLevelByMonster`) |

Each of the 28 templates was rebuilt from the newest login before it. The client builds no `BtPlayerSet` from its user data: the
server does. The only builders in the hot update (hu_game_module1.lua `ed.RunBattleSimulator`, lines 54163-54724,
and `GenerateBattleInputDataByInputData`, ending at line 40108) take hero data and levels given as input
(`selfHeroDatas`, `selfCampPetLevel`, `selfMagicTalents`), not the user's. So the map comes from the proto types and was checked
against the data; `tests/test_lineup_account.py` repeats the check when the captures are present.

shortcut: in-session updates after the login (push frames, partial `Dn_User`s) are not applied. Upgrades made after
a login need a new login capture.

## Squares of the formation (OPT-18)

A hero's `slotID` is a square of the map design, so a formation is a choice of squares as well as an order.
READ IN CODE (hu_game_module1.lua:97326-98236 `ed.BattleMapData`): `InitMapData` requires
`Src.Battle.Logic.Map.MapData.<DesignID>_design` (the BattleScene's DesignID, overridden by the BattleField's);
`InitPosData` takes its BATTLE_AREA tiles of type BattleArea_Ourside that are not in `BattleField.BanHexPos`, sorted by
`slotId`, into `desList[i]` / `cellConfig[i]`; the spawn reads `desList[slotIndex]` (:80171-80180). `tools.lineup.squares()`
asks the host (`ed.BattleMapData.Create({battleID, battleSceneID}):GetPlayerSlotConfig()`). MEASURED (host):
all 10,825 single-field stages have this grid, slots 1-13; slot 14 fails; two heroes on one square both spawn.

| Row (1 = front, y) | Squares (slot: x) |
|---|---|
| 1 (y -12) | 1: -9, 2: -10, 4: -11 |
| 2 (y -13) | 3: -9, 5: -10, 7: -11, 9: -12 |
| 3 (y -14) | 6: -8, 8: -9, 10: -10, 12: -11 |
| 4 (y -15) | 11: -9, 13: -10 |

Front = the larger y (MEASURED). Camp pets and subordinates take squares of the same grid.
The hero phase leaves them on their start squares, so 11 squares are left for heroes
on the Apex lines; the pet stage then moves them over all 13 (OPT-27, "Camp pet squares" below). A hero's subordinate (hero 84's 5016, which the player places on a square of its own, MEASURED in
the captures) is one more unit of the placement and is dropped when its hero is not in the team; it is not a pet. OPT-58: a hero has one unit per `Unit.SubordinateID` entry (hero 90: 5021 and 5027), so a team of 5 with hero 90 places 7 units.

`tools.lineup --place-search squares` (default; `all` and `swap` keep their orders on the template's squares):
(a) a screen plays every subset of the free squares (C(13,5) = 1,287 without pets, which also holds for a team with no camp pet on a pet stage ("Teams without a camp pet", OPT-29); C(12,5) = 792 for a team whose camp pet is one unit ("One-unit camp pets", OPT-31); C(11,5) = 462 with the pets' start squares held; a team with a hero's subordinate, 84's 5016, places 6 units: C(13,6) = 1,716, C(11,6) = 462) for each of the `--place`
best teams on the first seed, the heroes in pool order onto the squares sorted front to back (shortcut: one of the 5!
orders); (b) a first-improvement local search from the `--place-top` best of the screen (default 10) and from the
template's squares scores the neighbours (10 swaps of two heroes' squares, then each hero to each unused square, 5 x 6
or 5 x 8; with a subordinate 15 swaps, then 6 x 5 or 6 x 7) on the phase-2 seeds by the run's score (wins, lower battle time, damage; under `--score damage` the damage decides), until nothing improves or `--place-moves` (default 100) placements
are scored. Deterministic: the restarts are the screen's best, there is no random choice; duplicate squares are refused
before any battle (`check_slots`). Results and the options are in the OPT-15 key, and `--json` has each placed team's
`slots` and `rows`; tools.stage_pngs draws the team on those squares.

**First full win (OPT-82).** The above is `--place-when always` (`--effort thorough`), which looks for the fastest placement. Under
`needed` (the default effort) a stage ends at the first placement that wins every seed and then holds (below): the winner is the first
found, not the fastest. In order, for a stage where no ranked team wins every seed and no record candidate does and holds:
1. Site `lower`: the formations of this account that won every search seed on a lower stage of the same line and season, on the
   squares where they won, nearest stage first, then the fastest; at most 300, of the 10 nearest stages that have some. Left out and
   counted: an unowned hero, a square that the stage lacks, other subordinates or pets than the team has there. They play with the
   template's artifact (shortcut). Only with `--stage` and a history store that does not only spool. `--lower-formations off` plays
   none; it is in no result key, because both results are valid. `tools.push climb` passes it: it has just played them.
2. The screen, where the teams take turns and the squares of each come in the order of a hash. A placement that wins the first seed
   plays the others at once. Without a full win that holds the local searches start where they always did.
3. The local searches, also of the pets and of the record candidates: the full win that holds with the fewest scored placements counts,
   then the earlier start.

**It has to hold.** With 3 test seeds some full wins are luck. MEASURED (12 searches of real stages with a winner): 3 of the 12 winners then won only 3 or 4
of 10 fresh seeds, where the full search finds a team that wins all 10. So a placement that wins every test seed plays up to 10 more
battles (site `confirm`, `lineup.Held`; the numbers are in `gamelab/sim/search_key.py`) and holds with 8 wins. It stops at the 8th win or the
3rd loss, and gives out only battles that it needs in any case, so how many it plays depends on no timing. Its seeds are of
`rng.battle_seeds` after the first 14, and none is a test seed; the fresh seeds of `tools.push climb` are of another list (`winprob.fresh_seeds`).
- It holds: the stage ends. A faster full win that did not hold, and the same team with another artifact, rank after it
  (`search_key.row_key`), in `tools.stage_pngs` and on the website.
- It does not hold: the search goes on as if the stage had no full win there, also through the pet search and, after a record
  candidate, the hero search. When nothing holds in the end, every placement of the full search was played, and its rows and
  artifacts are the result. A full win of a lower formation or of the screen that did not hold and is no row there is in `unconfirmed` of the
  stage ({order, slots, wins, seeds, ms, damage, confirm}, best first) and in a printed line. It ranks nowhere, and the search plays
  no more battles with it: not the template's squares, no artifact. On LuaJIT the stock engine plays its battles again (below).
- A placed row that played them has `confirm`: {wins, seeds}; `lower` has `unconfirmed`. They are in the run's cost, but not in the history
  store: `tools.frontier` and `tools.nearby` read a win of any seed, and would pick other battles.
- A team of the ranking that wins every seed still ends its stage without them, as before OPT-82.

A team with a hero whose hire has ended on the run's date (`lineup.ended_hires`: `--buff-date`, a date from its 00:00 UTC; `template`
is now; `--ended-hires` names them instead, and `tools.push climb` passes those that it refuses itself; one that is not on the roster is counted in a line and left out) ends none of this: it stays in the ranking, because the learned orders compare searches by their pool, but it counts for no
full win there, is not placed, and is neither a lower formation nor a record candidate. The result key holds these heroes under `needed`. Only for
`--stage`: `tools.modes` leaves such heroes out itself. `always` is unchanged.

What comes after the winner in these orders is cancelled and not counted, so the result does not depend on the workers or on timing
(`lineup.first_wins`, `search_rounds` with `first`). On a stage with a placed row that holds the artifacts are played only for the rows
that win every seed; on every other stage for every placed row, because the winner may need another artifact. The
JSON of a stage that needed placement has `lower` (formations, left_out, tried, won, unconfirmed, battles).

**Subordinate units (OPT-58).** `tpl["subs"]` is `{hero: [unit, ...]}`: one unit per `SubordinateID` tid in config order,
the template's own unit (same square) when it has that tid, else a new one on the lowest free square of 1-13 (`shortcut:`,
`add_config_subs`). `lineup.subordinate_tids`, `sub_units` and `sub_tids` are the only readers of the shape. The units
follow the heroes in a placement (team order, then config order), so a team of one-unit heroes reads as before. The engine
creates every subordinate the request lacks on a square it chooses (READ IN CODE hu_game_module1.lua:82357-82648
`_GenerateSelfUnitList`, `GetEmptySlotId` :136988-137100); the request now names every unit, so the search places all of
them. The screen count of a stage is the largest C(free, u) over the team sizes. Other players' formations match a
subordinate by (hero, tid) (`records.fit`, `modes.recorded_team`). `python -m tools.check_subs --acct NAME --stage S`
asks the engine for the units on the field. Old team blobs (`{hero: unit}`) read as one-item lists (`history.rebuild`).
Not done: the default square of a unit the template lacks is still the lowest free one.

## Camp pet squares (OPT-27)

Facts (READ IN CODE and MEASURED; the rule is the "Camp pets" row of [rules.md](rules.md)): every camp pet and a
pet's subordinate can stand on any of the 13 squares; which pet plays follows from the team (the camp with the most
heroes, at least 3, rule `UseCampPet`); the engine does not add a pet that the request does not carry, so the placement
fields the team's own pet units (`team_pets`, `slot_units`) and a template from a no-pet rule no longer plays pet
stages without pets.

Placement: one tuple of squares, the heroes, then the hero subordinates, then optionally the pet and its subordinate
(n or n + p squares). A tuple of n puts the pets on their start squares (the template's, else the highest free ones,
ASSUMED).

Options (only with `--place-search squares`; `all` and `swap` print that pet squares are not searched):
- `--pet-search {squares,off}`, default `squares`. `off` leaves the pets on their start squares.
- `--pet-top N`, default 2: the best N of the pet screen are start points of the joint searches besides the hero
  phase's result. 0 skips the screen. Below 0 is an argument error. Both options are in the result key and in
  `run_argv`.

Method: after the unchanged hero phase, each placed team with pets gets a one-seed screen of every assignment of its pet
units to the squares its other units leave, then first-improvement local searches over all units and all 13 squares from
the hero-phase result (score known) and from the `--pet-top` best screened, on the phase-2 seeds, with the
`--place-moves` budget. The best wins; a tie keeps the hero-phase result, so a final score is never below the score
with the pets on their start squares.

Cost per placed team (PLAN, counted from the neighbourhood sizes): pet screen 55 battles for a camp-5 team (P(8,2) - 1), 7 for
camps 1-4, 0 with no pet, 41 for a camp-5 team with hero 84; joint searches (`--pet-top` + 1) x at most `--place-moves`
placements x seeds. At the defaults (`--pet-top 2`, 100 moves, 3 seeds): at least 628 and at most 955 battles per placed
team, 21% to 32% more than the hero phase (about 3,000, ASSUMED for the 3-seed count). `--pet-top 0` adds at most 300;
`--pet-search off` adds 0.

Output:
- `--json`: `placed[].slots` is long (n + p squares), new `placed[].pets` `[{"tid", "slot", "row"}]` (pet first),
  `placed[].pet_search` `{"start": {"wins", "damage"}, "from", "placements", "battles"}` or null, and
  `inputs.pet_search`, `inputs.pet_top`. `tools.stage_pngs` draws the pets where the battle snapshot puts them.
- `--team ... --slots` takes n or n + p squares; otherwise it exits with a message naming both counts.
- Printed, per placed team: the pet squares with rows, the start squares and score, the final score and the battles;
  per run: "pet squares: improved K of M placed teams with pets; B battles".
- Records: `records.fit` keeps a formation's own pet squares (see "Server records").

Cost per effort (PLAN, counted from the neighbourhood sizes; camp-5 team, 3 seeds, at most): `quick` 235 battles
(55 screen + 3 searches x 20 moves x 3 seeds), `standard` and `thorough` 2,865 (3 x 955). A team of a smaller camp
screens 7 and a team with no pet 0, so these are bounds.

`needed` rule (`--place-when needed`, the `standard` and `quick` default): the pet stage runs only for a stage whose
placed teams include none that wins every seed after the hero phase (`pets_to_search` in `tools/lineup.py`, the same
test `teams_to_place` applies to placement). A stage skipped this way prints one line saying so. `always`
(`--effort thorough`) searches pets for every placed team. READ IN CODE (tools/lineup.py `pets_to_search`).

## Teams without a camp pet (OPT-29)

Rule (maintainer decision 2026-12-06): on a `UseCampPet` stage, a placed team that
has no camp pet (no camp reaches `CampRuleNum` heroes, for example 2+2+1) has nothing standing on the pet start
squares, so its heroes may use every square. Before OPT-29 the hero phase reserved those squares for every team.
Route: `search_squares(free_of=...)` takes, per (stage, team), the squares front to back that replace the stage's
free list, and `open_squares` builds them from the placed teams' pets. Teams with a pet keep the reserved squares. A run prints
`pet start squares: K of M placed teams have no camp pet; ...` only when K > 0; K and M count only the placed teams of
stages whose rule plays camp pets. Side effect: a stage whose rule has no `UseCampPet`, run together with a pet stage,
also searches all squares, because every team there has no pet (not counted in K and M). A team whose camp pet is a
single unit is handled in "One-unit camp pets (OPT-31)" below.

The screen is a range because which teams have a pet is known only after phase 2, and it appears only when some team
of the pool has fewer than two camp pet units on a stage (`fewest_pets`, asked of the engine: the smallest pet-unit count
of any team; see "One-unit camp pets (OPT-31)" below, where a pool in which every team has a pet but one has a one-unit
pet also prints a range, `0, or 792`; only stages where every team has two pet units keep the plain count). The plan prints, for example,
`screen: 0, or 1,287 battles` (was `0, or 462`) and `0, or 78` with `--size 2`
(was `0, or 55`); `plan_shape` gives `screen_open` and `run_cost.count` uses it for the upper count.

Not built: trying each pet-eligible team also without its pet. The client cannot send such a team (the stage
formation screen fields the active camp's pet by itself; see the "Camp pets" row of [rules.md](rules.md)).
`python -m tools.records pets` counts, in the stored server formations, the
teams that have a camp pet and were sent without it: `pet check: K of N formations whose team has a camp pet were sent
without it`. A K above 0
means some client sent a pet-eligible team without its pet.

## One-unit camp pets (OPT-31)

Rule: a camp pet of one unit (camps 1-4; camp 5 has a subordinate) uses one square, which the simulator holds as
`pet_start[:1]` (shortcut: its convention; the client puts the pet on the lowest empty square or its old one, and the pet
phase searches the pet's square). The client's formation screen holds no square for a subordinate the pet lacks
([rules.md](rules.md), "Camp pets" row), so the other start square is free and the team's heroes may stand on it
(`split_slots` already used `pet_start[:1]`). Route: `open_squares(to_place, pets_of, free_all, pet_start)` gives a team
with fewer pet units than `pet_start` squares every square except the first `len(pets)` of `pet_start` (13, 12 and 11
squares for 0, 1 and 2 pet units); `fewest_pets` gives the plan's screen range its upper end from the smallest pet-unit
count on the stage. Screens: C(12,5) = 792 battles per placed team instead of 462 (924 with a hero's subordinate,
C(12,6)); about 58 s more per placed one-unit team.

A run prints `pet start squares: K of M placed teams have a camp pet of one unit; ...` only when K > 0 (M counts the
placed teams of stages whose rule plays camp pets). Unchanged: teams with 0 or 2 pet units, record candidates, and the
`all` and `swap` orders.

Known limit: the local search is first-improvement from screened starts, so a larger screen is not guaranteed to end at
least as high (OPT-29 has the same property); ASSUMED rare.

## Twins (OPT-19)

Hero 84 (twinsbro, Elijah) has a subordinate unit 5016 (twinssis, Lailah) that stands on a square of its own. The two
build a link whose reach depends on the squares, so the square search seeds placements for it.

- **The link** (READ IN CODE, unluac of `igame/Src/Battle/Logic/Heroes/twinssis.luae`, `func_InitLinkAllyList` and
  `func_GetSameLineAllyList`): from the twins' `battleStart_hexgonPosition` converted to cube coordinates
  (`ed.edcHexToCube`, odd-r: q = x - (y - (y&1))//2, r = y, s = -q-r; hu_game_base.lua:46858-46890) they are on a line when
  some cube component i is equal for both (the first such i). The units between are the alive hero units of their camp
  whose component i is that value and whose component j = i%3+1 lies between the twins' two values (every unit but the
  summoned ones: heroes, subordinates, and camp pets with their subordinates when the stage plays pets; MEASURED in
  the host); the chain is
  Elijah, those sorted along the line, Lailah. Every unit of the chain gets buff 8403 (`twinsbro_atk2_linkBuff`) with
  `ATK_x = max(up - down * max(0, n - 2), 0.05)`, n the chain length with the twins, built once at tick 0. `up` and
  `down` are `atk2_atkUpRatio` and `atk2_atkDownPerAlly`, which twinsbro copies from the SArg0/SArg1 of the hero's atk2
  skill (twinsbro `Init`, twinssis `func_InitLinkAllyList`); 0.35 and 0.05 are only the fallbacks when the skill has
  none. MEASURED in the host: up 0.25, down 0.05 (`tools.lineup._twin_ratios` reads them from a
  battle). The twins link each other (n = 2, `up`: +25% here) even adjacent. Elijah has the ult (haste to the linked allies, control immunity); Lailah
  builds the link and shares HP and MP.
- **Between squares** (`tools.lineup.line_between(cells, a, b)`, a port of the geometry as a pure function, tested on all
  78 pairs of the 13 squares): 17 pairs have squares between them, 13 with one and 4 with two. 1-4:2, 1-6:3, 1-10:5,
  2-8:5, 2-11:5 and 8, 2-12:7, 3-7:5, 3-9:5 and 7, 3-13:8, 4-10:7, 4-13:7 and 10, 5-9:7, 5-11:8, 6-10:8, 6-12:8 and 10,
  7-13:10, 8-12:10 (the others are adjacent or on no line).
- **Which hero is a twin**: `TWIN_HEROES = {84: 5016}`; `twin_heroes()` keeps a team hero whose unit in the template's
  `subs` has that tid (`add_config_subs` takes it from `Unit.SubordinateID`). No config column marks the pair. ASSUMED:
  84 is the only twin in the client's roster (the Heroes scripts `twinsbro`, `twinssis`, `twinboth` are the only ones
  that carry the link).
- **Seeding** (`twin_placements`, used by `search_squares` when the team has a twin): for each ordered pair of free squares
  with one or two free squares between them, both orientations (Elijah on a, Lailah on b, and swapped), the other units
  in unit order on the between squares (a to b) and then on the remaining free squares front to back. At most 34
  placements (2 x 17; a pet on a between square joins the link with a lower bonus, so those pairs stay starts), one battle each on the first seed, added to the screen, so they
  compete for the `--place-top` starts like any screened placement. Without a twin the screen is unchanged.
- **Output**: the best placement prints `twin link: Elijah (84) on a, Lailah (5016) on b: n linked (with [heroes] on
  [squares]), ATK +x%` (the units between include camp pets; adjacent twins print "adjacent", twins on a line with nothing between "on a line, no unit between", twins on no line "off a line"), and `--json` has the same as `placed[].twin` (`elijah`, `lailah`, `linked`, `between`, `n`,
  `atk`). Left and right: the link's order is from Elijah to Lailah, so which twin is on which square is in the entry.

## Upgrade what-ifs (OPT-20)

Which upgrade would win a stage the team loses? `tools/what_if.py` (imported by `tools.lineup`) plays a roster hero as
if it were upgraded, with the config's rules, and ranks the single steps of a team. Source of each rule: the Lua of
the hosted engine (READ IN CODE) and host runs (MEASURED, 4 seeds).

| Lever (`msg.Hero` field) | Rule | Source |
|---|---|---|
| `level` | no effect above 300 (UnitLevel AddBase is flat from 300): not offered | MEASURED |
| `epLevel` | 1 to 3000 (UnitEpLevel); the client trains it only while `epLevel - Knight.epLv < Knight_KnightLevelLimit (10)`, so past `Knight.epLv + 10` is a warning, not a rejection; cost `UnitEpLevel[n].UpToCost` per level | MEASURED; READ IN CODE game_common1.lua:395730-395807, hu_game_module1.lua:154929 |
| `exclusiveActivated`, `exclusiveLevel` | level 0-29 (`Exclusive.MaxLevel`; 30 has no stat row: rejected); activation needs quality >= 11 (`QualityUnlock_Exclusive`); stats read only when activated, so a level without activation warns; cost `ExclusiveHeroLevel[hero][n]` `UpgradeCosts` + `CommonMaterialCost` (activation = the level-0 row: ASSUMED) | READ IN CODE hu_game_module1.lua:155364-155443, 47440-47448 |
| `gemIDs` (charms) | 0-3 gems; id = `<hero><position 1-3><quality, 2 digits><series*10+8, 3 digits>`, qualities 2,4,5,6,8,9 (series 0) and 10-12 (series 1/8/9/16/30); the id must be an enabled `Gem` row (series 99 is `GemEnable=false`: rejected); the quality is forgeable when `GemForging[job][q].Condition` (Idol Tower max floor 11/16/21/31/36/41/51/56 for q4..q12) holds: not forgeable is a warning; cost `GemForging.Cost` once per changed position (ASSUMED; recycling and `NeedPrev` not counted); set bonus `GemSeriesTeam` when all three share a series > 0 | READ IN CODE hu_game_module1.lua:155451-155574; Gem, GemForging, GemHero configs |
| `quality` | 1 to `Unit.MaxQuality`; cost not resolved | READ IN CODE Unit, UnitQuality |
| `awakenLevel` | 0-2, needs quality >= 13 (`QualityUnlock_AwakeSkill`); skills only; cost not resolved | READ IN CODE Param |
| `masteryLevel` | 0-3, needs quality >= 9 (`QualityUnlock_MasterySkill`); skills only (MasteryAttribs is empty); cost not resolved | READ IN CODE Param |

Costs are flat `[asset type, id, amount]` triples: type 1001 a currency (balance `Dn_User.currencies`, by `type`),
1 an item (`Dn_User.items`, by `tid`), 29 a CostGroup (not resolved; printed as "not resolved").

**`--what-if SPEC`** (repeatable), applied to the roster hero before the search, so every phase plays it:

```
7:epLevel=+10              7:exclusiveActivated=1,exclusiveLevel=20
7:gems=12:8                7:gems=12:8/12:8/10:1      7:gems=none
7:quality=13,awakenLevel=1,masteryLevel=3
```

Each applied change prints with its cost against the account's balance and its warnings. An invalid spec (series 99, an
id not in `Gem`, EX above 29, activation under quality 11, awakening under 13, mastery under 9, quality over MaxQuality,
a hero outside the roster) stops the run before any battle. The specs are part of the OPT-15 result key (canonical
text, sorted; a run without them keeps its old key) and of `--json` (`inputs.what_if`: changes, warnings, cost).

**`--flip`** plays every single-step candidate of each hero of a team on `--flip-seeds` seeds (default 4, the capture's
seed first) and prints a table sorted by (wins, damage). The team is each stage's best placed team and squares, or
`--team 1,2,3,4,5 [--slots ...]`, which skips the search. Candidates per hero (counts for quality 11, nothing activated,
no gems: 3 + 1 + 6 + 9 + 1 + 1 = 21; fewer as the hero has more): `epLevel` +2, +5, +10 (three steps instead of
+1..+10 to save battles); EX activation and levels 5/10/15/20/25/29 above the current; gems at every higher quality
(series 0 up to 9, the hero's `GemHero.Recommend` series at 10-12); quality +1 up to 13 (with awakening 1 at 13), awakening
+1 from 13, mastery 3 from quality 9. `--flip-down` adds gems removed and one quality lower. `--flip-top N` prints N
rows (all are in `--json` as `stages.<id>.flip`, or `flip` for `--team`). Flags: `F` gem quality not forgeable at the
account's floor, `G` past the Knight gap, `$` a resolved cost exceeds a balance, `?` cost not fully resolved. The battles
spread over the workers (`tools.lineup._play_hero` replaces the roster hero for one battle).

Reading it: a candidate is a single step from the placed team, so a +2% damage step is within what four seeds can tell
apart only when the wins move; use the wins column first, then damage, and re-run the interesting rows with `--what-if`
and more `--seeds`. Not covered: skins, glory wings, magic talents, equipment (only the hero's own fields), and the
cost of quality, awakening and mastery.

## Battle history (OPT-21)

Every battle `tools.lineup` plays is logged as a labelled example (a team, a stage, a win or a loss) for later
candidate ranking (OPT-22). Code: `tools/history.py`; the hook is in `tools/lineup.py`.

- **Location** (`history_dir`): the path the caller passes, else `GAMELAB_HISTORY_DIR`, else (command line only)
  `history/` in the work folder that holds the captures, so hot-update and base runs share one store. Every path
  passes `ensure_outside_repo()`. The store is `battles.db` (SQLite, schema version in `PRAGMA user_version`).
- **Spool and merge.** Workers cannot share a SQLite file: each process appends JSON lines to
  `spool/<run_id>-<pid>.jsonl`. The run's parent is the one SQLite writer and merges every spool file after the
  worker pool closes (`Run.finish`). The parent holds an exclusive `flock` on `spool/<run_id>.lock` from the start of
  the run until `finish` has merged. `python -m tools.history sweep` probes each run's lock with a non-blocking
  shared lock: held means the run is live and is left alone; free means the writer is gone, so the run is merged and
  its lock file removed. The kernel drops a lock when its process dies, so another computer's run on a moved drive is
  merged because its lock died with its process. A run with no lock file (written before OPT-25, or a platform
  without `fcntl` or `flock`) is judged by the old rule: same `host` and a live pid means live. On Linux
  a pid that a later process has taken over means dead: the header's `process` (boot id, start ticks, PID and time
  namespace) has another boot id, or other ticks in the same two namespaces; or, in a
  header without it, the process began over a day after `started_at`
  (a finished run younger than that is held back while the process lives). Where the namespaces differ, cannot be read or
  are not in the header, other ticks show nothing and the run stays live. A pid of another PID namespace says nothing
  here even when no process has it, so that run stays live until the machine restarts. Where nothing of this can be
  read, the pid decides. `machine` is no
  longer written (NULL in new rows) or read: `uuid.getnode()` can be random per process,
  so it called live runs dead. An `os.register_at_fork` handler closes a forked child's copies
  of the lock, so a forked worker cannot keep a dead run looking live (MEASURED, 1 run each way). A pass also removes
  free `<hex>.lock` files that have no spool files. Sweeps may run at the same time: a file another sweep merged first is
  skipped (`gone`), and nothing is counted twice.
- **Key.** `battle_key = sha256(input_hash, pack_hash, engine_digest)`; the stage is not in it, so the same inputs
  met on two stages are one battle with two sightings. The first row of a key stays. Same key and same
  `(result, damage, battle_secs)` is a duplicate; any other outcome goes to `conflicts`. `engine_digest` covers
  `host.py`, `rng.py` and the lupa and protobuf versions.
  `pack_hash` is the manifest's hash, so a pack that changed view code only is another pack here; `tools.packdiff`
  says whether two packs give a battle the same files (SIM-20, [rules.md](rules.md) "Pack battle key"). That pack key is not part of `battle_key`.
- **Tables:** `runs`, `battles`, `sightings` (one per time a run met a battle: site, stage, line), `blobs` (the
  hero, data and team blobs a battle is rebuilt from), `conflicts`, `past_results` (backfill, team candidates only,
  not battles).
- **Sites** (where in the tool the battle was played): `team` (phase 1 and the top teams' seeds), `screen`,
  `search`, `swap` (placement), `artifact`, `twin`, `flip`, `draw` (`tools.share_image` drawings, from its command
  line or through `tools.stage_pngs`).
- **`--history on|off`** on `tools.lineup`, `tools.stage_pngs` and `tools.share_image`: default on; `tools.lineup`
  and `tools.share_image` (OPT-24) log one run per call, `tools.stage_pngs` one per stage, started at its first drawing (a stage with nothing to draw logs no run); not part of the result key (a saved result is reused either way).
- **`finished_at`** is set only when a run ends without an exception (OPT-38); an interrupted run keeps it NULL. Detection reads `sys.exc_info()` in `finish`, so it misses a swallowed exception, a re-raise of the exception the run was created under, and `finish()` from another thread (recorded finished), and counts `sys.exit(0)` after the work as unfinished (MEASURED on 3.9, 3.11, 3.12; no caller does these).
- **Commands:** `python -m tools.history stats` (counts only, no uid, no hero IDs), `sweep`, `mark-unfinished <run_id>` (clears `finished_at`), `backfill` (the old
  `lineup/*.json` into `past_results`; a second or concurrent run inserts nothing; default folders: `lineup/` of the base work folder, the
  hot-update folder and `GAMELAB_WORK_DIR`). `history.rebuild` rebuilds a logged battle from
  its blobs so it can be replayed.
  `python -m tools.history_replay [--dir DIR] [--sample N | --key PREFIX ...] [--verbose]` replays the rows with an `error` (or a
  sample of those with a result) read-only and prints counts: rebuilt to the stored hash, now a result, same error (SIM-9).
- **`tools.share_image` command line** (OPT-24): a run has no `options` column (it has no search options). It
  rejects a team it could not label before any run starts: empty, a repeated hero, a hero the login does not own,
  or more heroes than the template's hero slots (fewer is allowed); a `--team` that is not comma-separated integers
  is a usage error.
- **Not logged:** `tools.optimize`, `tools.opt_bench`.
- **No cap** (maintainer decision 2026-12-04): the store is never pruned and logging stays on by default.

## Re-checking saved results (OPT-41)

`tools.recheck` replays the winners saved in `WORK/lineup/*.json` on the current engine and reports how their wins
change. It is report-only.

    .venv/bin/python -m tools.recheck [--plan] [--dir DIR] [--history DIR] [--min-wins N] [--stage S ...]
                                      [--limit N] [--json PATH] [--verbose]

`--plan` prints four selection lines and plays nothing; without it the matched battles are replayed with
`history_replay.replay` after them. `--min-wins` (default 1; 0 takes every ranked team), `--stage` (repeatable),
`--limit N` (the first N selected results that have a team), `--json PATH` (verdicts per result, team and battle with
stored and new result, damage and seconds; not with `--plan`; refused, exit 2, for a path in the repository, in the
saved-results or history folder, a directory, or a folder that does not exist), `--verbose` (one line per result). Exit 0 when every selected team matched and was re-checked, 1 when
not, 2 for a usage error, a missing store or folder, or a `--stage` with no saved result. A stage document without a usable ranking is counted as `stage documents unreadable`,
neither with nor without a team.

**Matching** (the store is opened read-only; the saved file carries no battle, only the winners):
1. A saved file links to the newest finished `lineup` run whose argv holds `--json <path>` with that file name as the
   path's last component, split on `/` and `\` (some runs carry Windows paths).
2. A team's battle for each seed of the file's `seed_list` is a battle sighted in that run with the team's sorted hero
   ids as `team_key`, sighted for the entry's own stage (`sightings.stage`), the winner's hero order, the seed, the artifact pair (the winner's own, or for `artifact: null`
   the run's single template pair) and, when the winner has `slots`, squares equal to the hero and sub squares or to
   the hero, sub and pet squares. Exactly one distinct input hash per seed: none is `missing`, several `ambiguous`; a
   count of wins or damage that differs from the saved team's is `stored outcome differs`.

**Why it only reports.** The result key (`tools/stage_pngs.py` `result_key`) holds the buff, account, captures and
options besides the code digest. A file written under the current key would tell stage_pngs that the stage was
searched on the current engine, and it would never be searched again. So nothing is written to `WORK/lineup` or to
the store.

**Verdicts.** A battle is replayed when its kind is `same` (a stored error that errors again with the same text
included), `differ` or `result` (a stored error row now returns a result); `other pack` (not played), `not rebuilt`,
`not logged`, `hash differs` and `raises` (also `other error`) are failures. The not-`same` replayed battles are split
into result differs (with win->loss and loss->win among them), damage only and seconds only, which add up to them.
The teams line also counts `flips`: kept teams with a seed whose win changed in either direction. A team is re-checked when every battle replayed; with W
stored and W' replayed wins: kept W'=W, fewer 0<W'<W, lost W'=0<W, more W'>W. A result takes its best W and best W'
over its teams: still won (both at least 1), no longer won (saved at least 1, now 0), newly won (saved 0, now at least
1), never won (both 0), incomplete (a selected team not matched or not re-checked).

## Running again the stages not yet passed (OPT-65)

`tools.rerun` (tests in `tests/test_rerun.py`) selects the saved stages the account has not yet passed and hands the
list to `tools.stage_pngs`. The results of stages already passed are left as they are (maintainer decision
2026-12-19). It owns no search, key or file format, and edits none of
`tools/frontier.py`, `tools/stage_pngs.py` and `tools/lineup.py`, so no saved result is re-keyed by it.

    .venv/bin/python -m tools.rerun plan|run|report --acct NAME [--lines L[,L]] [--next N] [-- stage_pngs options]

| Rule | Source |
|---|---|
| A stage is saved when a result file of the account holds it: an integer stage, the account's uid (`gamelab.accounts.result_is_of`), no `inputs.what_if`, no `inputs.battle`. A stage in several files counts once | ours; the rows are `gamelab.web.data.saved_entries` over `tools.frontier.lineup_dirs()` |
| A stage is passed when it is before `first + point` of its line; a line the login does not list is at its first stage. `curStageID` is not read, so a finished line gives no stage; a line with points where it is not `first + point` is counted on a line of the output | the rule of `tools.frontier.cleared_counts`, mirrored (READ IN CODE). ASSUMED: a finished line keeps `curStageID` at its last stage, which `frontier.line_position` would hand over again |
| The scope is the lines in progress, or the lines `--lines` names by StageLineType (a line not in progress is allowed and marked). `--next N` takes the first N not-passed saved stages of each line in scope | `tools.frontier.classify_lines`; ours |
| Not-passed saved stages of the other lines are counted and listed, never run. A saved stage on no line of the season's catalog is counted apart | ours |
| A passed stage never reaches `tools.stage_pngs`: a Stage ID after `--` is refused, as are `--acct` and `--uid` there | tests with a fake `stage_pngs.main` |
| A new search does not overwrite a saved file: the file name holds the result key, which hashes the code | READ IN CODE `tools/stage_pngs.py` `result_key`, `code_digest` |

- `plan` prints the counts, one line per line (line-relative stage numbers), then `tools.stage_pngs --plan` for the
  stage list: how many are saved under today's key, how many it would search and the time range. It plays, draws and
  writes nothing. `--rerun` after `--` is refused here. Result files that cannot be read are counted
  (`unreadable files: k`, printed when k is above 0); a stage whose only file is unreadable is not saved.
- `run` makes the same selection and calls `tools.stage_pngs` without `--plan`. It searches: the maintainer decides
  each run (AGENTS.md, "The maintainer decides runs"). A restart skips what is saved under the key.
- **Effort.** With no `--effort` after `--`, `tools.stage_pngs` searches at its default effort (standard);
  `-- --effort quick` gives a smaller pass. `plan`
  and `run` print one line when the effort is left to the default, with the number of selected stages whose result
  files of the account are all of a lower effort (`inputs.effort`; a file with no effort recorded, or `custom`, is
  not counted as lower).
- `report` reads only. Per stage in scope it takes the newest result file of the account with `inputs.key == "time"`
  (the key of OPT-65 part 1) and counts: stages with such a file, with a winner, won on every seed; on the stages
  where two or more teams win every seed, how often the fastest is not the team with the most damage and the median
  seconds a battle it saves. These counts read the same rows: per ranked team its `placed` row (else its `ranking`
  row) and the artifact rows of its placed order, the rows `gamelab.web.data.winners` chooses from, so a team that
  wins every seed only with an artifact counts in each. And, once placed rows carry `twin_cases` (OPT-65 part 2), on
  which case's squares the best twins team stands and how often the best team has no twins. ASSUMED: the
  `twin_cases` shape is the one planned for part 2; that part is tested on synthetic rows only.

Exit codes: 0 with the counts (also `nothing to run`), 1 for no login or no template, 2 for a bad option, an unknown
account or a line the catalog does not hold. The output is counts, line numbers and line-relative stage numbers.

## Win probability of a saved winner (OPT-46)

`tools.winprob` estimates how often a saved winner wins a fresh attempt, with an interval and the expected number of
attempts. It is report-only, like `tools.recheck`: it reads `WORK/lineup` and the history store (opened `mode=ro`) and
writes only `WORK/winprob/<same file name>.json`.

    .venv/bin/python -m tools.winprob starts
    .venv/bin/python -m tools.winprob [--plan] [--dir DIR] [--history DIR] [--out DIR] [--min-wins N] [--stage S ...]
                                      [--limit N] [--teams N] [--seeds N] [--confidence C] [--workers N] [--rerun]
                                      [--partial] [--server-seeds] [--root DIR] [--verbose]

**What a seed is.** Each `stage.startBattleRound` reply carries a new `BtData.seed`, and the battle's generator is
seeded from it plus the retry count (READ IN CODE `hu_game_module1.lua` 91579-91590 and 91701-91710, `gamelab/sim/rng.py`
`EdRand`). One real attempt is therefore one draw of a server seed, and the win probability is the share of seeds on
which the saved inputs win. `starts` checks this on the captures: the hosted engine on each captured start's own seed,
with the client's formation, gives what followed (an accepted end after a win, no accepted end after a loss). That a
start with no end is a lost attempt is ASSUMED.

**Held-out seeds only.** The search chose the team on its own seeds, so a saved "k of 3" is not a win rate. The tool
plays `--seeds` generated seeds (default 30, at most 10,000) that are not the result's search seeds. The seed scheme is
the first 4 bytes, big-endian, of `sha256("winprob:<i>")`, skipping values below 2, repeats and the result's own seeds
(`fresh_seeds`: deterministic, a longer list starts with a shorter one). The count is fixed before play (no adaptive
stopping).

**Interval and attempts.** Clopper-Pearson, exact and two-sided (`--confidence`, default 0.95): closed forms at 0 and n
wins, bisection on the binomial tail otherwise. Expected attempts are n/k with the interval (1/high, 1/low), assuming
independent seeds and unchanged inputs; they are absent at 0 wins (and the upper end at a lower bound of 0).

**Each team is anchored first.** Its stored battle is rebuilt through `history_replay.replay_seeds` and must hash to the
stored input hash (`same`, `differ` or `result`); only then are fresh seeds played in the same runtime. A row of another
pack, a stored outcome that differs from the saved one, and any other anchor verdict are counted and not estimated.

**The result file.** Per stage and team: identity (order, slots, artifact, level), saved wins, the anchor (battle key
and kind), the per-seed results, n, wins, errors, p, low, high and attempts. Recorded seeds are reused when the engine
digest, the pack hash, the seed scheme and the anchor key are equal (a larger `--seeds` plays only the new ones, a
smaller one keeps the file); a file of another engine or pack, or a corrupt one, is replaced and counted. `--rerun`
plays the selected teams again and keeps every other record of the file. Each team record carries its own
`confidence`; the file-level `confidence` is that value when every record agrees and `"mixed"` when not. Files are written atomically and only when their bytes change, in task order, so two runs and 1 or 2
workers give identical files. Nothing is written to `WORK/lineup`, `WORK/share` or the store, and `--out` is refused,
exit 2, inside the repository or any of those folders.

**Generated against server-issued seeds.** `--server-seeds` also plays every distinct `BtData.seed` found in the gate
streams of the main work folder's captures (recorded battles and start replies), kept under `server_seeds` and never in
the estimate; a server-issued seed equal to a seed of the result's own search is left out of that result (the search
chose the team on it, so it is not held out; the run prints how many); `--partial` keeps the teams whose saved wins are below their search seeds. `compare` gives the pooled z and
the chi-square of the per-team differences. The bar is |pooled z| at most 2.58 and chi-square at most D + 2.58 sqrt(2D)
for D teams. The design assumes generated uint32 seeds stand in for the server's, whose distribution is unknown.

**Cost.** `--workers` runs one saved result per task; `--plan` prints the battle count (seeds, server seeds and one
anchor per team) and a time from the `team` rate of `rates.json` (or the reference rate, named), and a run ends with
`cost: B battles in S s, W worker-seconds a battle`. The rates file is never written.

The estimate is for the inputs as searched (that day's buff and account) with backstage ults.

## Server records (OPT-22)

The server's own stage records (`queryBtRecord`, 1019/1, a full battle; `recommendBtRecord`, 1019/3, formations
without a battle) harvested from the captures into the history store, replayed in the hosted engine, and played again
with this account's heroes. Code: `tools/records.py`. Counts only are
printed (no uid, record ID or hero ID).

- **Tables** (added to the history store's `battles.db`): `records` (one per record ID: time, battle-server version,
  backstage flag, mode, group, rule, seed, teams, ops, units, artifact, result, damage, the record's bytes),
  `lineups` (formations from 1019/3 with the group of the paired request), `record_sightings` (every time a capture
  showed one, with a lineup sighting's win and total counts), `record_checks` (a verdict per record, engine digest
  and pack hash), `record_meta`. A record whose list entry is also stored as a lineup has equal `units` in both. A
  lineup's win and total counts differ between sightings (the server keeps counting): `lineups`
  holds those of the sighting with the highest `svr_ms` (a tie keeps the stored ones), and `svr_ms` says which.
  Different counts are not a conflict; a different group or units is.
- **`python -m tools.records harvest [folders]`**: reads the gate streams of the capture folders (default: all in
  `captures/streams`), pairs each btrecord reply with its request by `cliSeq`, skips streams of our own offline server
  (its replay store answers 1019/1 with the last captured record), de-duplicates by ID. A second run inserts 0 and updates 0.
  It also prints `not_gate` (up streams the gate test dropped: other protocols, the login server, or a gate stream
  with a frame `decode_request` rejects) and `cliseq_reused` (a request's `cliSeq` seen twice in one stream; the
  later request wins).
- **`python -m tools.records check [--rerun]`**: replays each record with `host.run` and stores a verdict:
  `exact` (same outcome as the record), `winner` (same winner), `unverifiable` (differs, and the record is on another
  battle-server version than today's, so the engine changed, not the record), `no` (differs on the same version),
  `error`. Today's version is the highest `btSvrVersion` of the account's own battle replies in the captures
  (`record_meta.max_bt_version`; the btrecord replies are other players' and are left out). ASSUMED: the hosted pack
  plays the newest captured server version; the engine's own `btSvrVersion` (`engine_version` in `record_checks`,
  126004) is a different number and is not comparable. A stored verdict made against another `max_version` than
  today's is checked again (`stale`). Also prints the counts by `same_version` and by backstage flag.
- **`python -m tools.records transfer [--buff-date D] [--stage S] [--seeds N]`**: plays each stored formation with
  this account's heroes through `lineup._init`/`_play`, with a `transfer` sighting, `fit` first (below).
  `--history off` does not log.
- **`python -m tools.records stats`**: table counts, sightings by kind, formations per group, verdicts.
- **`records.fit` cases**: not a stage battle or not exactly one Stage row for the group (`no_stage`, not played);
  a hero the account does not own (`unowned`); more heroes than the template has hero slots (`too_many`); subordinates
  added with `add_config_subs` on the record's square, else the lowest free one; the formation's pet squares kept for
  the team's own pets (OPT-27; with none, the lowest free squares), and no unit is moved off a pet square (`moved` is 0);
  a result that fails `check_slots` (`bad_squares`); otherwise `ok`.
- **Verdicts** are about the engine, not the record: a record on an old battle-server version that does not
  reproduce says nothing about the record, and stays a transfer candidate.

## Record ladder (OPT-66)

The question: how far does the account climb today by copying a stored record formation, and with which team? Saved
search verdicts age with the account, and
a fresh verdict costs about 30 battles a stage when it only copies (10 formations on 3 seeds), against about 3,000
for a search. Code: `tools/ladder.py` (the command), `gamelab/ladder.py` (order, file, report),
`gamelab/web/ladder.py` (the site's panel). This is not the
"ladder" of 21- and 126-team rungs of `tools.nearby` ([below](#nearby-winners-first-opt-44)), which searches.

- **`python -m tools.ladder plan --acct NAME [scope]`** plays and writes nothing: per line the stages in scope and
  how many have stored formations, then how many stages are saved with today's inputs, how many of those files are
  of an earlier login, and what a run would play.
- **`python -m tools.ladder run --acct NAME [scope] [--rerun] [--history off]`** plays the stages that are not saved,
  one stage a worker task, and ends with the report. A restart resumes; `--rerun` plays the saved stages too.
  A saved stage is not played. When its file is of an earlier login, another position or another saved verdict, `run`
  rewrites those three fields and nothing else (`updated without play: N files`). A run with an earlier login than
  the file's (an older `--captures` folder) leaves the file as it is.
- **`python -m tools.ladder report --acct NAME [--verbose]`** reads the stage files only; `--verbose` adds one line a
  stage. It loads no game: its first line names the newest login a run has seen, and a file that no run of that login
  played or kept is counted as older and left out. After a new login, run the same scope again.
- **`python -m tools.ladder check --acct NAME`** plays the current stage's formations in the pool and as `tools.records
  transfer` does, and compares wins and damage. Run it after a change of `tools/lineup.py`.
- **Scope**: the next `--ahead N` stages (default 30) of each line in progress, or `--all` to the line's end or phase
  cap; `--lines L[,L]` names the lines, `--stage ID` (repeatable) single stages. `--out-dir DIR` replaces the ladder
  folder; it must be outside the repository.

**The file.** One a stage, `WORK/ladder/<acct>/stages/<Stage ID>.json` (version 1): the stage's place on its line, the
`inputs` its battles ran with (their `login_ms` is the newest login a run checked the file with), `status`,
`formations` (ranked rows with squares, artifact, score and battles; a formation that was not played keeps its row and
the reason in `case`), `teams` (the pick, or `[]`) and `saved` (the saved search's verdict and whether it is fresh).
The full shape is the docstring of `gamelab/ladder.py`.
A file is fresh while these are the same: the account state (the player-wide parts), the pack, the engine, the code,
ults, the buff, the seeds, the stored formations (not their copy counts), the expired hires among the heroes they
field, and `played`, a digest of what the stage's worker gets and shows: the template battle data and team, each
played formation's heroes, squares and artifact with its level, the whole hero record of every hero a played
formation fields, and each row's fit facts. The digest takes the formations in id order, not play order: play order
follows the copy rates, and every formation plays the same seeds, so the order decides no battle (READ IN CODE
`tools/ladder.py`, the loop over `task["seeds"]` inside the loop over the formations). A hero that no played
formation of the stage fields does not count. A file with a host error in any battle is never fresh. `run` replays a stage whose file
is not fresh. `inputs.login_ms` is the newest login a run found these inputs in; `inputs.played_at` is when the
battles ran.

**The order.** Every formation that fits plays every seed; nothing stops early. Best first is OPT-65's key: more wins,
then less battle time over the won battles, then more damage. Ties go to the higher win rate of other players' copies.
The pick is the first row, when it won at least one battle.

**The account** is the newest login's and nothing else, with no upgrade:

- a hired hero whose hire has expired is not owned, so a formation that fields one is not played (`expired_hire`); a
  played row names the active hired heroes it fields and when the first hire ends;
- a formation plays the record's own artifact when the account owns it, at the account's level, else the template's.
  ASSUMED: the client's "use this formation" copies the artifact.

**What the report's marks mean**, one a stage from the account's position upward, ending before the first stage with no
file:

| Mark | Best formation of the stage |
|---|---|
| `W` | wins every test battle |
| `w` | wins some |
| `.` | wins none |
| `!` | every test battle was a host error |
| `-` | no stored formation fits the account |

`host errors` in the report counts every stage with a host error in any battle, whatever its mark.

`reach` is the unbroken run of `W` from the position (in brackets: of `W` or `w`), and `first stage without one` is
where it breaks.

**Hero brief.** A copied formation is another player's tested team on that stage, with their squares and partners in
place. Nothing is searched, so no hero is fielded on squares we chose. The report and the panel say so, and the report
counts the picks that are not exact copies (a unit moved, a stored unit not played, a played unit on a square the
record did not give, or the artifact replaced): only there could a hero whose value depends on squares have been moved.

**The ladder and a re-run of the searches.** No code couples them: a search reads the same record store and has the
same formations as candidates ([Record formations as candidates](#record-formations-as-candidates-opt-26)). The ladder
shows where a search is the only way forward: each line's first stage where no record formation wins every test battle.
A ladder result is not a saved search result. It does not change the stage's status on the site or the verdicts
`tools.frontier` reads; the stage page shows it in the "Copied teams" panel.

**After a played pick**: `python -m tools.played FOLDER --acct NAME --mode 17 --want WORK/ladder/<acct>/stages/<Stage
ID>.json` compares the formation sent with the pick. A stage without a pick has `teams: []`, which it reports as a
difference.

**Limits.**

- The 3 test seeds are not the game's seed: `W` is not a promise of a win.
- The owner's hero builds, pets and artifact level are not copied.
- The stored record lists age; `run` plays what is stored and fetches nothing.
- It says nothing beyond the copying frontier and finds no team that nobody else used.
- A finished line whose current-stage value still sits on its last stage has that stage played again.
- A hire that ends between runs is seen by the next `run` and by the count in `report`, not by the file.
- ASSUMED: an active hired hero can be fielded on a stage (the client's expiry check names no mode).
- The site's panel does not judge whether a file is out of date by the account: it says when no run has checked the
  file against the login the site shows. For a stage behind the account's position, as the last run saw it, it says that
  instead, because a run of the stages ahead does not touch that file.
- `played` hashes the whole hero record, which also holds the skin and the pin (`skinID`, `isPinned`; READ IN CODE the
  `Hero` message of the work folder's `msg_msg.proto`), so changing one replays every stage that fields the hero, 30
  battles a stage (ASSUMED: not tested for these two fields singly).

## Push plan (OPT-68)

The question: which of our own lineups win the stages ahead, and how few of them are enough? A search plays every team of a
stage and forgets them at the next one, while a lineup that won the stage below often wins the next stages too. The push
plan carries whole lineups, with their squares and artifact, from the stored battles of the stages below to the stages
ahead, and reports the fewest that cover them. Code: `tools/push.py` (the command), `gamelab/push.py` (the cover and the
file), `gamelab/web/push.py` (the panel of the line page and the stage page).

The store only proposes. Every lineup of the plan is played with today's account through the record ladder's path
([above](#record-ladder-opt-66)), so a stale stored row costs battles and cannot put a lineup in the plan. That path gives a
stored search battle again: result, damage and seconds equal in 400 of 400 (MEASURED, `push check`).

| Command | What it does | Exit codes |
|---|---|---|
| `python -m tools.push plan --acct NAME [scope]` | The plan from the stored battles. Plays and writes nothing | 0; 1 no store, login or line in progress; 2 usage |
| `python -m tools.push run --acct NAME [scope] [--held-out N] [--max-battles N]` | Plays the plan on every search seed and on `N` held-out seeds (default 1), and writes the plan file. The same command again plays only what is missing | 0; 1 as `plan`, a login older than the plan file's (nothing is played, the file stays), or stopped at the battle limit (default 1,000, the battles of a failed stage included; what was played is kept, and a limit below one stage's battles names the least that works); 2 usage; 3 a host error or a failed stage; 130 interrupted, what was played is kept |
| `python -m tools.push extend --acct NAME [scope] [--follow K] [--plan]` | Carries the lineups below into the stages without a winner of today's inputs, then does what `run` does. `--plan` prints the counts and plays nothing | As `run`; 0 also when there is no such stage; 1 also when there is no lineup to carry |
| `python -m tools.push climb --acct NAME [scope] [--accept P] [--searches N] [--max-battles N]` | Goes up each line with the last winner and plays as little as it can; see "The climb" below | As `run`, but the default limit is 10,000 battles; a failing search ends it with the search's own code |
| `python -m tools.push report --acct NAME [--show]` | The plan file, without loading the game; `--show` names the lineups and their squares | 0; 1 no valid plan file, a site cache that cannot be read (also without `--show`: it holds the newest login), or none with `--show`; 2 usage |
| `python -m tools.push played --acct NAME FOLDER` | How many stages of the plan a capture of the account's own play holds with the plan's lineup, and how many of them were won on the first try | 0, also when none was; 1 no valid plan file, pack, key or streams; 2 usage; 13 the capture holds another account |
| `python -m tools.push backtest --engine DIGEST [--follow K]` | The cover of every line the store holds for one engine, from the newest finished search of each stage; with `--follow`, how many stages would still have been searched | 0; 1 no such run; 2 usage |
| `python -m tools.push check --acct NAME [--sample N]` | Plays stored battles again and compares them. Run it after a change of `tools/lineup.py` or `tools/ladder.py` | 0 all equal; 1 one differs or none could be compared; 2 usage; 3 a host error |

**Scope** is the ladder's: `--ahead N`, `--all`, `--lines L[,L]` or `--stage ID` (not for `extend`, which follows a line).

**The rule of the cover.** A segment is a run of stages played with one lineup. Fewest segments first, then fewest stages
without a lineup, then least battle time, then the lineup's id. `--change-cost SECONDS` minimises battle time plus that cost
a change instead; 0 gives the fastest lineup of each stage. A lineup that loses one search seed of a stage has lost it: the
cover is made again and only what is new in it is played. A held-out loss ends no segment; the report names its stage. A
stage without a winner is `open` when a finished search holds it, else `unknown`. A lineup may cross an `unknown` stage when
it won on both sides, and is then played there too. Nothing crosses a stage of several fields. "Covered by L lineups" in the
last line of `run` and `report` counts only stages won on every search seed, and only their lineups.

**The stored rows of a stage.** The rows of today's inputs count from all searches together, on each search's first seed: a
battle is decided by its inputs. Two such rows that disagree all the same are counted in the output, and a loss among them
counts. That a search is finished does not say that it played every team. So until a finished search of today's inputs has a
winner on the stage, the newest finished earlier search adds its winners as candidates, but not a lineup that has a row of
today there. The whole rule, one row a case, is the table in the docstring of `tools/push.py`.

Fewest changes is the aim because the client keeps a formation by the stage's attribute rule, not by the stage (READ IN CODE
`IdleUtils.LookupFormationId`, `BattleFormationModel.GetBattleFormation`), and a stage line has one rule over all its stages
(MEASURED on the config, 10 of 10 lines). That the prepare screen then shows the lineup of the stage before is ASSUMED.

**What `extend` targets.** The stages in scope, of one field, without a winner of today's inputs, in the store or on every
search seed in the plan file: never searched, or searched without a winner, also by a finished search of today, which may have
been a small one. Such a stage stays a target until every lineup `extend` would carry there has lost there with today's inputs;
a full search without a winner has played those of its own pool, so only others are left to carry. `plan` and `run` count the same targets in
their hint to `extend`; `plan` does not read the plan file, so it still counts stages that only the file has won. A stored host error is no result. Per line it
carries the lineup the cover ends with below the first target and the `K` fastest winners (default 5) of the last stage in
scope below it that has a winner of today's inputs, in the store or in the plan file. So it goes on from the file's lineups
once play has passed the last searched stage. Each plays one seed on every target, also past a stage it lost; what wins is
then played on every seed. A stage where every carried lineup lost is named, with the command of its search. No search
is started. "This team lost the stage below" is no reason to skip it on the next stage.

**The climb** (OPT-81) is `climb`. It goes up each line with one lineup, the last winner, and stops where nothing wins.

- **When a stage is passed.** The last winner plays one battle. A fast win is enough: the chance to win another seed
  falls with the seconds of the first win (`BANDS` in `gamelab/push.py`, counted over stored searches), and at `--accept 0.95`, the default,
  one battle is enough below 30 seconds. A slower win also plays the other search seeds and one fresh seed, and passes only when it wins them
  all. A lost battle loses the stage; a host error decides nothing.
- **Where the last winner loses**, up to 20 lineups that won before are tried: first those that won this stage, then those of the nearest stage below, and so on
  down. Such a lineup always plays every seed, because it was picked for winning the first one.
- **Record teams.** In the same pass up to 15 teams of the stage's own server records play, those that the account can field, each on
  its record's squares. They pass by the same rule as the other lineups.
- **Winning squares of lower stages.** Where all of these lose, one more pass plays the formations that won every search seed on a stage
  below, each on the squares where it won, also those of a square search. It takes at most 1,000, the nearest stages first. Each alone rarely
  wins, so many are tried. Those that win the first seed play the other search seeds, and the fastest winner then plays 10 fresh
  battles. One that wins fewer than 5 of the 10 is "weak", and the next one is tried. When all are weak, the best one is kept and the
  output names it as weak. A climb that was cut first plays what is left of this pass. A task that fails leaves its formations undecided; the
  output says so, the climb goes on, and the stage is not called a wall.
- **The battle limit** (`--max-battles`) is 10,000 by default for `climb`, because that one pass can take 1,000, and 1,000 for `run` and `extend`.
- **`--searches N`** (default 0) lets the climb search up to N stages where all of these lose, with `tools.stage_pngs`: first the short search, then,
  when that decides nothing, the full one. It goes on with what the search found. A stage that is won only on searched squares,
  with another artifact or by a record's team is passed and counted, but that lineup is not carried on. Without searches the line stops and
  names the stage.
- **A wall** is a stage where a search played or ruled out every team, without a host error, and placed the best ones, and no team wins every seed. A
  search that was interrupted, failed or played in part is never a wall. At a wall the line stops, and the output gives the best team and the
  commands that can still be tried. The other lines go on.
- **Audit.** One stage in ten that passed on one battle plays the other seeds and ten fresh ones. A lost search seed loses the stage; lost fresh
  ones are counted in the output.
- **The same command again** plays nothing that is decided. LuaJIT is refused, because one battle decides.
- **On the website** a stage passed on one battle says so, with its seconds and its chance to win again, until it has won every search seed
  (in an audit or in `run`). The plan file does not name
  the walls or the stages that only a search passed, so the website does not say which they are.
- **Towers** have no climb; they use `--carry` ([Floor ladder](#floor-ladder-opt-73)).

**The file** is `WORK/push/<acct>/plan.json`; its shape is the docstring of `gamelab/push.py`. `run` keeps nothing of it when the
uid, the account state, the pack, the engine, the code or `--ults` changed, nor of a line whose daily buff or search seeds
did. Else it keeps each stage whose `played` digest is the same: the battle data, the squares and the whole hero records of the
lineups played there. A new login that changes none of this plays nothing. A run with a smaller scope keeps the rest of the
file while its inputs are today's.

**After play**, run `played` before the next `run`: a new plan drops the stages passed since. The lineup counts as the plan's
when the units, their squares and the artifact are the same, whatever their order.

**Hero brief.** No hero is put on a square we chose: a carried lineup stands where the search played it, and one that today's
account cannot field exactly so is not played.

**Limits.**

- The seeds are not the game's seed. The lower bound the report gives comes from the held-out seeds and is pooled over a
  segment's stages.
- The plan finds no new team. An `open` stage needs a search, and starting one is a decision.
- `extend` picks its candidates on the stages in scope below its targets, so not on stages already passed: when the account
  stands on a stage without a winner of today's inputs, in the store or in the file, there is nothing to carry. On the hardest
  stages a lineup can still win, a carried lineup loses often, and the stage is then searched as before.
- `played` counts a start without an accepted end as a lost try (ASSUMED, as `tools.winprob`), also when the end came on
  another connection.
- A hire that ends after the run is seen by the next `run`, not by the file.

## Run size and cost (OPT-28)

Why: when OPT-18's square search became the default, a default `tools.lineup` stage grew from about 3,250 to about
12,700 battles. Code: `tools/run_cost.py` (counts, estimate, workers, progress, sleep),
`tools/lineup.py` (`EFFORTS`, `resolve_effort`, `make_plan`), `tools/stage_pngs.py`.

**Efforts** (`--effort`; `standard` is the default; `thorough` is what the options defaulted to before OPT-28):

| Effort | `--place-when` | `--place-search` | `--place` | `--place-top` | `--place-moves` |
|---|---|---|---|---|---|
| `quick` | needed | squares | 1 | 2 | 20 |
| `standard` (default) | needed | squares | 3 | 10 | 100 |
| `thorough` | always | squares | 3 | 10 | 100 |

An explicit placement option overrides the effort's value (the effort then shows as `custom` in the plan).

- **`--place-when always|needed`.** `needed` places a stage's teams only when no team of the phase-2 ranking wins every
  seed; `always` places them as before. It cannot change whether a stage has an all-seed winner (that is decided before
  placement), only whether placement is played for a stage that already has one. Under `needed` a stage's placement also ends at its
  first full win that holds ("Squares of the formation"), so the counts of its sites are `at most`; the screen's is times the seeds. The
  count of `confirm` is ten for every placement, which no run comes near, so it is in no total and no time and `--fit` does not see it.
- **Pet options.** `--pet-search {squares,off}` and `--pet-top N` (OPT-27, "Camp pet squares") are not set by
  `--effort`; the effort only sets the placement options, so `quick` and `standard` differ in the pet stage through
  `--place-moves` (20 vs 100). The plan shows two sites, `pet-screen` and `pet-search`, both `at most`: which pet a team
  has is known only after phase 2, so the count cannot be exact before it.
- **The plan's screen is a range (OPT-29).** On a pet stage a team without a camp pet screens every square, and which
  teams have a pet is known only after phase 2, so the plan's screen reads `0, or N battles` with N from
  `plan_shape`'s `screen_open`. The range also
  appears when the fewest pet units on a stage is 1 (OPT-31: upper end 792).
- **`--plan`** (`tools.lineup` and `tools.stage_pngs`) prints the battles and the time estimate per site (team,
  lower, screen, search, all, swap, pet-screen, pet-search, record, record-search, record-team, artifact; the pet, record and lower
  sites only when the options give them) for the options, the same for the other efforts, the workers and why, where the
  rates come from, and a warning when the machine is busy, then stops without playing. Counts follow from the options
  and the account alone; a site with an unknown count shows `at most`.
- **`--fit MINUTES`** (opt-in, `tools.lineup` and `tools.stage_pngs`) picks `standard` when its upper time
  estimate fits the allowance (0 s counts, as when every stage is saved), else `quick`, and prints its choice and both
  estimates; `thorough` is never chosen by `--fit` (it is the settings before OPT-28 and its keys never match
  standard's), only by `--effort thorough`. With nothing fitting it runs `quick` anyway and says so. It cannot be combined with `--effort`
  or the five placement options. The estimate uses this machine's measured rates, so the same command can choose
  differently on different machines and on different days (a busy machine, new rates).
- **Workers.** Default `GAMELAB_WORKERS` if set (a bad value is an error), else min(cores, half the physical memory /
  256 MiB). `--workers N` overrides it; the plan says which one applied. Workers are not part of any result key.
- **Rates file** `WORK/run_cost/rates.json`: worker-seconds a battle per site, per machine (key `arch:cores:GiB`, not
  the host name, which changes with the network, and with `:luajit` behind it for that engine: a key without it is the stock engine's, and the
  stock engine's replay of a LuaJIT search is in no estimate; entries under the old `name:cores` keys are ignored and the reference
  rate applies until a new run saves), each new measurement averaged with the old one. A run that slept or was interrupted does not save its rates. Without an entry the estimate uses
  `REFERENCE_WS` (1.1, MEASURED) and says so.
- **Progress.** One stderr line every 15 s (`GAMELAB_PROGRESS_SECS`, 0 = off).
- **Engine stdout.** The Lua debug print (about 200 `CLCHECK` lines a battle) goes to `/dev/null` in pool workers;
  `GAMELAB_ENGINE_STDOUT=1` keeps it. Measured to cost no CPU, but it buried the progress line.
- **What is in the `tools.stage_pngs` key.** The five resolved placement options are (`place_when`, `place_search`,
  `place`, `place_top`, `place_moves`). The effort name, `--workers`, `--fit` and `--plan` are not. `place_when` is
  dropped from the key when it is `always`, so `--effort thorough` keeps the old options.

- **Record formations (OPT-26).** `--seed-from records` is not set by `--effort`: it would put the history store's
  content into every default key. Its plan adds the sites `record`, `record-search` and
  `record-team` and one line `record candidates: ...`; each is `at most` or `0, or N battles` under `needed`. The
  artifact site becomes a range, because appended teams play the artifacts too. See "Record formations as candidates".

### Sleep

- Idle sleep is held for the run with `caffeinate -i -w <pid>` (`GAMELAB_KEEP_AWAKE=0` turns it off). One hold covers
  a whole `tools.stage_pngs` set.
- Closing the lid still sleeps the Mac and pauses the run (MEASURED); the hold cannot prevent it,
  and the plan says so. Keep the lid open or use clamshell mode with power and a display.
- The run reports it: a final line such as `asleep 12:00 in 2 gaps` (made up), and the estimate line shows `asleep m:ss`. Times
  come from `time.monotonic()`, which does not advance in sleep, so a run's elapsed time excludes the sleep; the gap
  is found as the wall clock running ahead of the monotonic clock between two progress ticks.

## Record formations as candidates (OPT-26)

Why: a stage can have no winner among thousands of searched teams while the server's own record formations win.
`--seed-from records` plays the stored formations of a stage's group as placement
candidates, on their own squares. Code: `tools/lineup_seeds.py` (read, fit, score, merge), wired into `tools/lineup.py`
`_main`, with the key part in `tools/stage_pngs.py`. The hosted engine plays every battle; no battle rule changes
(no `docs/sim/rules.md` row).

**Options.** `--seed-from {none,records,auto}` (default `auto` since OPT-30: `records` when `place_search` is `squares`, `place` is at least 1 and there is no `--flip`, else `none`) and `--seed-max N` (default 3: how many of the best
candidates per stage get a local square search; 0 = none). Neither is set by `--effort` and neither is in `PLAN_OPTIONS`
or `RESULT_OPTIONS`. Rejected with exit code 2: `--seed-max` below 0; `records` with `--place 0`, `--place-search all`
or `swap`, or `--flip`. Accepted: `--seed-max 0`, every effort, `--fit`, `--pet-search off`. `tools.stage_pngs` runs the
same check before it touches the work folder. **Records first (OPT-30).** `python -m tools.fetch_records plan|run|check` pulls a stage group's records from the server
with the client's own network code (transport.md, "Sending as the client") and stores them before the stage is
simulated. `plan` prints what would be sent and `records fetched for K of N stages`. `run --live` needs the
maintainer's go-ahead. Exit codes: 0 done, 1 missing input, 2 bad args, 3 refusal, 4
signature, 5 disconnect (a refused connect too), 6 control frame, 7 needReportYiDunToken, 8 reply timeout (15 s, below the client's own 20 s `TickReconnect`), 9 budget (default 600 requests; heartbeats are not counted), 10 transport or client error (the exception class name is printed). `--to` takes only `127.0.0.1:PORT`; `--pace` must be finite and at least 2.
Session streams go to `WORK/records/sessions/fetch-<UTC>/` (not `captures/streams`, which would put the fetched
records in the hero pool; their login replies are read for the account since OPT-36, "Account state": a fetch that changes no hero, artifact or played part keeps saved results), and a `record_fetches` table in the store keeps each fetch (rows are written after the harvest of the session succeeded and kept the stream, with `live` 1 for `--live` and 0 for `--to`; only live rows count as fetched, here and in `records fetched for K of N stages`); `tools.records harvest`
reads the sessions by default. Saved results go stale for a stage whenever a fetch adds a new distinct formation to its group
(`forms_digest`).

The word "seed" stays in these two option names and the module name;
sites, JSON keys and printed lines say "record" (`inputs.seed` next to `inputs.seeds` would be misread).

**On a machine without the store (ENV-13).** Where the history folder is spool-only (the PC), the formations and the
fetched groups come from `WORK/modes/state/record-formations.json`, which `python -m tools.record_file write` makes from the
store and `scripts/pc.py inputs --push` keeps in line ([second-machine.md](../second-machine.md#inputs)). The rows are the
store's own, so candidates, digests and result keys are equal on both machines. A file that is missing or cannot be used
ends the run; an old store there is never read instead.

**A candidate.** `lineup_seeds.load_formations` reads the store's record and lineup formations (a record wins over a
lineup for one id; a store inside the repository raises `InsideRepoError`; no store creates nothing). Each single-team
formation of the stage's group is fitted with `records.fit(units, tpl, free_all, cells, owned, pets)`, the call
`tools.records transfer` makes since OPT-27. Heroes outside the pool are allowed when owned, with
`add_config_subs` run over them. Cases counted, not returned: `multi_team`, `bad_units`, `unowned`, `too_many`,
`bad_squares`. Candidates with equal (order, slots) collapse and keep their sources.
- **Pet squares.** On a pet stage a formation keeps its own pet squares (`pets` from `lineup.team_pets` for its heroes,
  no reserved squares), so a candidate has n + p slots. Without pet units in the formation the pet squares are the
  lowest free ones; pet units on a team that has no camp pet drop the formation. A pet tid other than this account's is
  matched by role. A candidate's search covers every square, with or without a pet (OPT-29). No `search_pets` runs on candidates: the record search starts from the full placement over all squares, so the
  pets move there.

**Order under `--place-when needed`: candidates before placement.** A stage whose best ranked team already wins every
seed plays no candidates. Otherwise the candidates play their own squares (`seeds` battles each), and the record search
runs only if none wins every seed and holds ("It has to hold"). A stage where one does skips its placement and pet stage (the
line reads `skipped, a record candidate wins every seed`). A candidate costs `seeds` battles and a placed team hundreds.
Under `always` everything plays and `to_place` equals the `none` run's.

**Merge.** One placed row per (stage, team); the team's best candidate counts (first of equals).
- A candidate replaces a regular row only with a strictly greater score (wins, lower battle time, damage; under
  `--score damage` the damage decides); placements and battles are added
  either way.
- A team without a regular row is appended only when its best candidate wins at least 1 seed, otherwise it is counted
  `lost` (an appended row costs artifacts x seeds battles to score; `stage_pngs.winners` draws only rows with wins).
- An appended team not yet ranked plays its pool-order ranking row on the template's squares (site `record-team`), so
  `winners`, which iterates `ranking`, finds it.

**Key and reuse.** `stage_pngs.result_key(..., seed=None)` hashes the seed part only when given. The part
(`lineup_seeds.key_part`: `--seed-max`, a digest of the group's formations, a digest of the module's code) is `None` when the
stage's group has no formation, so a `records` run reuses `none` results on every stage without records and its JSON is
identical to `none`. A duplicate formation keeps the key, a new one changes it.

**JSON and history.** `stages[s].records` (counts: formations, cases, candidates, duplicates, played, won, won_all,
searched, search_better, new, replaced, kept, lost, ranking_rows, battles, orders) and `inputs.records` (the key part),
present only with `records` and a formation. The run metadata's `options` gains `seed_from` and `seed_max` only for
`records`. History sites: `record` (own-square battles), `record-search` (the local searches, one `search_rounds`
call) and `record-team` (ranking rows of appended teams); they are not folded into `team` or `search`, because
`RealRunsTest` requires `team` to equal the count exactly.

**Trap: `__main__`.** Under `python -m tools.lineup` a second `tools.lineup` module object (imported by
`lineup_seeds`) has an empty `_W` (the worker state), so battles played through it fail. `lineup_seeds` therefore takes
`_play_slots` and `search_rounds` as arguments, as `what_if.flip` takes `_play_hero`.

## Arena opponents (OPT-42)

Goal: play the opponents of the local arena (Arena of Heroes) offline, so a team can be tried against them without spending a ticket. The only request that draws an opponent list, `local_arena.refreshOppo`, spends one, so this item never sends it. It reads what the client already holds.

**Rebuild** (`python -m tools.arena check`, MEASURED, hot-update pack, 14 captured challenges): a list entry (`OppoUser`) holds the opponent's whole battle input. The server's `BtData` is its `btUser` copied field for field, with mode = `BattleGroup.Mode` of the entry's group, stdLvID = Param `LocalArena_StdLevelID`, realUID = own uid, and the round team `formations[0]` sorted by slot descending. Opponent player byte-equal 14 of 14, whole BtData 14 of 14, opponent team 14 of 14 (11 with one placement, 3 with exactly one of two placements byte-equal), own player from the login 7 of 7, own team equal to the login's saved attack formation 7 of 7, rebuilt battle replays to the recorded outcome 14 of 14. The host plays these battles; there is no Python arena simulation. Contract row: [rules.md](rules.md) "Arena battle input".

**A hero on two squares.** In 3 of the 14 entries one hero key sits on two squares; the server keys one of them as that hero's subordinate, the higher square in 1 and the lower in 2. The client does it on the square whose formation entry carries `extra.superior` (READ IN CODE, hu_game_common2.lua 239933-239938); which square that is was not found. `play` plays both placements and prints how many seeds disagree. The placement the server did not use replays to the recorded outcome in 0 of 3.

**Play** (`python -m tools.arena play [DIR ...] [--account-from DIR] [--list newest|all] [--seeds K] [--show]`): every distinct list entry (by `btUser`, `formations` and `battleGroup`) is played against the account's saved attack formation of its battle group on K seeds per placement. Output is counts and list positions; `--show` adds names, for local use. Entries it cannot play are counted by name: robot, multi-team, group not single-field, no saved attack formation, or a builder's reason. A host error is counted and the exit code is 1. Then every arena-mode record in the folders is replayed as recorded. Results go to `<main work>/arena/results/play-<UTC>.json`.

**Fetch** (`python -m tools.arena fetch plan|run`): `ArenaSession` (`gamelab/client/session.py`) logs in as the client does and sends only an allow list: `openPanel`, `queryOppo` (only after a panel that says `isChallenging`: the client's own condition), `queryHis`, and `btrecord.queryBtRecord` for history records not yet stored; anything else raises `Forbidden` before the client's Lua is called. `openPanel` is sent before and after, and if the ticket count, the challenge flag, the refresh count or the presence of a weekly report differs the run stops (exit 11); a run that stops early (a refusal, the budget) leaves the state after unread. The first panel of a week pays the weekly reward and uses up its report, so the run stops before any panel when the login still holds the flag of that report or lists no flag at all (exit 17), and right after the first panel if that one carries a report all the same (exit 12). A live run also needs `--open-panel`. Operating rule: after the weekly reset, open the arena in the game first, then run the fetch. Every other frame is refused on the wire: the transport takes `allowed_ids` (the logins, the heartbeat and the four requests), so the client's own Lua cannot send anything else by itself; a frame holding more than one module field is refused too. A refused record, like any refusal, stops the run. The default plan is at most 26 requests (2 logins, panel, `queryOppo`, `queryHis`, 20 records, panel). The three bodies equal the client's own 3 of 3 and the hosted client emits every captured `1032/1` request byte-equal 16 of 16 (MEASURED, 1 run). Sessions go to `<main work>/arena/sessions/fetch-<UTC>/`, where `play` reads them. Evidence for each request: [transport.md](../protocol/transport.md#sending-as-the-client).

**Live runs are the maintainer's to order.** `fetch run --live` talks to the official server as the maintainer's own account and drops the game session. `queryOppo` and `queryHis` are in no capture, so their replies are read by field number only, and that they change nothing is ASSUMED. The open challenge can be read only after the maintainer starts a challenge in their own client (it spends their ticket) and closes the game.

## Arena advice (OPT-48)

Goal: which of the listed opponents is worth the most expected points. `python -m tools.arena advise DIR --acct NAME` reads the newest opponent list in DIR (a folder that also holds the arena panel) and prints one line per opponent and `attack N: expected +x points`. It is a comparison, not a search: it plays each opponent as listed against the attack team the account has saved for that opponent's map, and chooses no hero, square or artifact. It sends nothing.

**The choice.** A ticket is spent when the three opponents are drawn (MEASURED, `tools.arena census`, 14 of 14). The choose screen then offers three things: attack one, reset the three, or give up (READ IN CODE, hu_game_module2.lua 76807-76873, 76966-76996). `advise` answers the first and prints the resets left.

**The points.** Own change = floor(20 x (S - E) + 0.5), S 1 for a win and 0 for a loss, E = 1 / (1 + 10^((other - own) / 400)); the other side's change is minus the own (`gamelab/arena_points.py`). The rule is the server's and was measured, not read: the client's K parameters are 0 (READ IN CONFIG) and it copies the change from the reply (READ IN CODE, hu_game_module2.lua 67441-67499). MEASURED: `python -m tools.arena census --acct NAME` counts it on 64 of 64 recorded changes (challenges and history entries). An opponent's worth is chance x win points + (1 - chance) x loss points.

**The chance.** The share of held-out seeds on which the hosted engine gives the attacker the win, with its Clopper-Pearson interval (`tools/arena_odds.py`, 30 seeds by default). The count is fixed before play and no seed comes from a recorded battle in the back-test. Nothing is fitted: there is no parameter, so the recorded attacks are a pure test.

**The own side.** A DIR that holds another account's login, connection or battle is refused before any battle (exit 2); one with no account evidence is used as given, with a line on stderr. The login is the account's newest at or before the list, from every folder it owns; with none before, the earliest after, and the line says so. The own score is the newest panel or challenge result before the list; without one the command stops. An opponent with a hero on two squares is played in both placements on the same seeds, and the lower chance is used; both are printed.

**What is printed.** Per opponent: the score relative to the own, units, points for a win and a loss, the chance with its interval, the worth. Then the pick with its range, and `clear` or `close` (another opponent's upper bound passes the pick's lower bound). `--show` adds names and the own score, for local use. An opponent that cannot be played keeps its line with the reason by name (`robot`, `multi-team`, `group not single-field`, `no saved attack formation`, `saved team holds an expired hired hero`, `host error`, or a builder's reason) and the chance it would need to match the pick. Warnings: the list was already played, a buff is active, the login is over a day older than the list, the own score is at the promotion limit (that promotion matches open at that score is ASSUMED). Results go to `<main work>/arena/results/advise-<UTC>.json`. One advice is 90 battles, 30 more per opponent with two placements: 38 and 40 s on a loaded machine (MEASURED, 2 runs, 90 battles each).

**The back-test.** `python -m tools.arena advise --backtest --acct NAME` checks the advice against every own attack with a recorded battle and every captured list. It prints, in this order:
- the score rule: how many recorded score changes it gives;
- the own attacks with a recorded result, and how many replay on their own seed to that result;
- the held-out seeds a battle, the battles played and the host errors;
- how often the side that wins at least half of the held-out seeds is the recorded winner, beside the guess that the attacker always wins;
- the sure and the contested calls;
- the captured lists, how many could be played, and whether a login before the list was found;
- the points: earned, expected of the picks made, and expected of the advised picks;
- the position of the advised pick in its list.

The score rule holds for 64 of 64 recorded changes, and 42 of 42 recorded attacks replay on their own seed to the recorded result (MEASURED, hot-update pack). The exit code is 0 only when both are complete and no battle ends in a host error.

**How to read it.**
- A share of exactly one half counts as a predicted win.
- The attacks are played with the recorded inputs, the team that was sent. They check the engine and the seeds, not the advice's own prediction, which rebuilds the opponent from the list and takes the lower of two placements.

A sure call is an attack whose 10 held-out seeds all agree; the others are contested, and `expected` is the sum of their chances.

**Limits.**
- Chances in the middle range are hardly tested. That a generated seed stands in for the server's rests on OPT-46 (stage battles) and on the recorded attacks; beyond that it is ASSUMED.
- The three opponents of a list are not independent draws: they meet the same account, login and own score.
- The points are the measured rule, not the client's. Other tiers, the hall ranking, promotion matches and the rounding at an exact half are ASSUMED not covered.
- The expected points of the advised picks are biased upward: the pick is the largest of three estimates, and its worth comes from the same seeds. A share of 10 of 10 can only overstate the chance; with a uniform prior it is about 92%. The advised picks were not played either.
- Not modelled: whether to reset, tier thresholds, weekly rewards, a buff week.
- The list must be on disk while the choose screen is open. Today that means stopping the capture first.

**What is counted once.** A battle that is both a captured challenge and a history entry (the record has the challenge's seed) is one own attack and one score change; a history entry without a record cannot be matched and is counted, and the census prints how many there are. A `queryOppo` re-read of an open list is that list. The back-test prints three more lines when they are not 0: picks made that could not be simulated, lists left out of the points with the reasons (no own score or login, the attack matches no listed user, no attack recorded), and re-reads.

## Nearby winners first (OPT-44)

Goal: a winner for a stage in about a quarter of the phase-1 battles, by first playing only the heroes that won the nearest lower stages of the same line. `python -m tools.nearby plan|run|backtest` (`tools/nearby.py`, tests in `tests/test_nearby.py`) is a wrapper: it changes no file of `tools/lineup.py`, `tools/stage_pngs.py` or `gamelab/sim/`, so `stage_pngs.code_digest()` is unchanged and no saved result is re-keyed. It is opt-in, and a reduced-pool result draws only winners inside that pool.

**The rule.** For a stage S on line L (the config line, `lineup.stage_rows`, the value lineup stores in `sightings.line`; READ IN CODE tools/lineup.py `stage_rows`):
1. Sources are up to 3 stages of line L within 10 ids, lower or higher, with a win at site `team`, nearest first, lower before higher on a tie (the back-test uses lower stages only). Any number of teams played there counts.
2. The shortlist is up to 20 hero sets: nearest source first, within a source by highest damage, then the team key as text.
3. A rung's pool is the 7 (then 9) heroes most frequent in the shortlist, ties by hero id, ordered by majority pairwise precedence in the played orders. A pool that is empty or equals the one before is dropped.
4. Each rung is `tools.stage_pngs <stage> --pool <heroes in order> --place 0`: 21 or 126 teams, then phase 2. `--place 0` keeps a failed rung from paying the square search (READ IN CODE tools/lineup.py: `--pool` makes the pool exactly the heroes given, in that order; `--seed-from auto` resolves to `none` because `--place` is 0, READ IN CODE tools/lineup.py:1678).
5. A rung has won when its child exits 0 and `WORK/share/<stage>/index.json` was rewritten and lists a file (READ IN CODE tools/stage_pngs.py `sync_folder`, called after the drawings). No rung: `--fallback full` runs today's command (plus the options after `--`), `none` stops.
6. The next stage sees the win because the child merges its spool before exiting (READ IN CODE tools/lineup.py `history_finish`). On a spool-only history folder nothing is merged, so `run` refuses there (READ IN CODE tools/history.py `_spool_only`).

**Why site `team` only.** A rung plays pool order on the template's squares, which is site `team` (READ IN CODE tools/lineup.py `_W["site"]`); a win at `search`, `record` or `draw` was won on other squares. Why no "played at least 1,500 teams" test on live sources: a rung-won stage plays 21 or 126 teams and would never be a source, so the chain would stop. Note that 1,500 is not "searched in full". The docs say "played at least 1,500 distinct teams at site `team`".

**The back-test** (`python -m tools.nearby backtest`, store read-only, 9 s): targets are stages that played at least 1,500 distinct teams at site `team`, have a team-site win and a source; sources are lower stages by the rule above; a hit is a target winner whose heroes all lie in the pool.
- `chained`: stages walk upward and each sees only what the ladder leaves behind (the winners inside the winning pool), which is what `run` does.

**Limits.** The back-test is hindsight, not a live win rate. A failed ladder costs about 267 battles before the full search (81 + 186; phase 2 replays the top teams whether or not any won, READ IN CODE tools/lineup.py:2349-2353). Drawings dominate a rung-won stage (up to 20 x 3 battles in one process). `run` refuses on a spool-only history folder.

## Hero uplift and pair synergy (WEB-3)

`python -m tools.synergy measure [--history-dir DIR]... [--json PATH] [--verbose] [--top N]` reads the history store
read-only (`tools.nearby.open_ro`) and measures, with no new battle, how much a hero adds to a team and how much a pair
adds beyond its two heroes' own averages. Phase 1 plays every five-hero team of a pool on one seed, so a stored search is
a full factorial design: every two-hero test among the pool's heroes is already in the store.

Definitions (ASSUMED as definitions; the algebra is MEASURED exact on hand-made cases in `tests/test_synergy.py`):
- A group is the sightings of one stage and run with source `optimizer`, site `team`, no error and a result. A battle
  wins when `result == 1` (READ IN CODE, `tools/history.py` docstring; `result == 2` is a loss, MEASURED on the store).
- A search is a group with a complete seed: its teams are every k-subset of the group's n heroes, one team size, n at
  least k + 2. A team's outcome y is its mean win over the complete seeds. Per stage the newest search is kept
  (`runs.started_at`, then `run_id`).
- With m the mean of y, m_i the mean over teams with hero i and m_ij over teams with both: uplift of i is m_i - m;
  synergy of (i, j) is (m_ij - m) - ((n-1)/(n-2)) x ((m_i - m) + (m_j - m)). An additive outcome gives zero synergy
  (below 1e-12); a bonus b on one pair gives b/15 at n=7, k=5 and 6b/13 at n=14, k=5; a hero's synergies sum to 0.
- A stage is informative when at least 20 teams win and 20 lose. A pool's value is the mean over its informative
  stages; its interval is value +- 1.96 standard errors of a delete-one-block jackknife over blocks (line, stage // 10)
  (`shortcut:` 1.96, not a t quantile). With 91 pairs about 4.5 intervals exclude zero by chance.
- Back-test: for each line, rank every team from the pool's stages of the other lines (stages with no winner count as
  zeros) by summed uplift, by uplift plus pair synergies, and by stages won; a stage is a hit when one of the top 20
  teams wins it. Ties go to the ascending tuple of hero ids.

## Frontier and account-wide what-ifs (OPT-45)

`tools.frontier` answers, with the hosted engine and the saved results, which account-wide upgrade would let a stage line
advance. It sits outside `gamelab/sim/` and `stage_pngs.CODE_FILES`, so no saved result is re-keyed (READ IN CODE,
`tools/stage_pngs.py` `CODE_FILES`). `tools/what_if.py` is imported and never edited. It writes only under
the `frontier/` folder of the hot-update work folder: not `WORK/lineup`, the share folder or the history store.

    .venv/bin/python -m tools.frontier report    [--account-from none|auto|DIR] [--horizon N] [--min-wins N] [--verbose]
    .venv/bin/python -m tools.frontier closeness [--sets N] [--plan]
    .venv/bin/python -m tools.frontier levers    [--account-from ...]
    .venv/bin/python -m tools.frontier check     [--account-from ...]
    .venv/bin/python -m tools.frontier rank      [--plan | --show] [--lever SPEC ... [--held-out N] | [--hero-levers] [--include-saving]] [--baseline] [--blockers N] [--seeds N] [--min-wins N] [--verbose]
    .venv/bin/python -m tools.frontier cheapest  --stage ID [--plan | --show] [--hero-levers] [...as rank]

What each command answers:

| Command | Question | Plays battles |
|---|---|---|
| `report` | Where does each line in progress stand, how many blockers (a stage with a saved result and no saved winner) lie ahead, and how stale are the saved verdicts? | no |
| `closeness` | Does the enemy HP share left in a lost battle rank near-wins better than damage or seconds? It replays stored battles, nothing is written to the store. `--plan` prints the size. | only without `--plan` |
| `levers` | Of the catalog's single steps on today's account, how many are open, priced, buyable now, needing saving or locked? | no |
| `check` | Does the catalog reproduce the upgrades the logins show, and does each lever move the first tick of a battle? | first tick only |
| `rank` | Per blocker and lever, does a fixed list of saved formations flip it? Sorted by stages advanced. `--plan` prints the size, `--show` the stored results, `--baseline` plays only `none`. | without `--plan` and `--show` |
| `cheapest` | For one blocker, what is the smallest step of each lever family that wins? `--stage` takes a config Stage ID; `rank --plan --verbose` prints each blocker's line, position, stage id and displayed stage number. | without `--plan` and `--show` |

`rank` and `cheapest` store one file per (blocker, lever) pair in the `frontier/` folder of the hot-update work folder
(`WORK-hotupdate/frontier/`, the folder `load_context` switches to; READ IN CODE, `tools/frontier.py`). Older output in
`WORK/frontier/` is stale and is not read.

**The key** covers the engine and code digests, the pack hash, the uid, the account state, the stage, the played buff,
the lever text, the formation list (heroes, squares, artifact and level), the seeds, the hash of the team template, the
hash of the applied battle input and the hash of the hero records. The login time is not in it. `RANK_VERSION` is 2.
Three things follow. A newer login with the same account state, battle input and hero records reuses every stored pair.
A login that changes the state, the battle input or a hero record is another key and replays what
it touches. A changed team template changes the key too, so two templates never share a stored pair. MEASURED (1 run): the template hash and 82 of 82 pair keys are equal in two processes with different hash
seeds. An unchanged rerun plays 0 battles, an interrupted run resumes after the finished pairs, and a pair one command
played is reused by the other. A row keeps the wins per formation and seed, so `--min-wins` can change without replaying.

**A pair with a host error is neither stored nor used.** If any battle of a pair errors, its row is `None`, it is listed
as `host errors: E battles in P pairs`, a rerun plays it again, and `rank` and `cheapest` exit 1. Its lever is "not
established", never "lost"; a blocker whose baseline errors is not established and nothing after it is ranked. A stored
row with errors, or from version 1, is ignored. Not done: a real win standing beside an error elsewhere in the pair
(pair-level only). **The stale rule counts what it does not know.** The total is every ranked blocker. A baseline with host errors, or not
played, counts in the total and never as won. If won alone is half or more, `rank` prints that the saved verdicts are too
stale to rank against and plays no lever. Otherwise, if won plus the baselines not established could reach half, the rule
is undecided: no lever is played, a line says so and that a rerun is needed, and the exit is 1 (also for
`rank --baseline`, and for `--show` with baselines not played, which prints no verdict). If even all of them winning would
stay below half (for example lost, lost, errored of 3) the rule is decided and the run goes on.

**A dead worker breaks the pool.** One worker process that dies makes the executor refuse every later task
(`BrokenProcessPool`). The run then stops cleanly: pairs that had finished stay stored, the table prints what is known,
one line says the pool broke and that a rerun resumes after the stored pairs, nothing more is submitted on any pool of the
run, and the exit is 1. Battles never played are not counted as played, and the crash is not counted as host errors. It
applies to `rank`, `rank --baseline` and `cheapest` (its next probe is not played). Tested with a real
`ProcessPoolExecutor` whose worker calls `os._exit`.

**Size and time.** `rank --baseline` plays or reads `none` on every ranked blocker and stops.
Each formation is one pool task and one battle per seed. The time line is the sum over batches of
`ceil(tasks / workers) x seeds x rate`, where a batch is the tasks of one `fetch` call and the rate is the measured
worker-seconds a battle (`tools/run_cost.py`). For `rank --plan` a batch is each line's baseline, then each blocker's
levers times formations, and the baselines are one batch for the whole line because one call plays them;
for `cheapest --plan` one batch per probe. A real run holds `run_cost.keep_awake()` and prints
progress.

**Explicit levers.** `rank --lever SPEC` (repeatable, the grammar below) replaces the default candidates; `--plan` and
`--show` take it too. A spec that does not parse, or `--hero-levers` or `--include-saving` beside it, exits 2. A repeated
spec is played once, and `--lever none` alone is `--baseline`. It writes `rank-levers.json` (`--plan`:
`rank-levers-plan.json`), never the `rank.json` and `rank-plan.json` of a default run. A pet or artifact lever is played
only on the formations that field it (a formation with no artifact plays the account's own); the others keep their
baseline result, because the lever changes no battle of theirs. `artifact:played=+N` becomes one lever `artifact:ID=+N`
for each artifact the blockers' formations play: each is valued and priced alone, since they are bought apart.
When every formation fields a lever, its stored pair is the one a default run plays, if the default run offers the same
spec. An artifact lever is never shared: the spec is in the key, and a default run's is `artifact:played=+N`. A lever whose
gate is not open, or that no formation of a blocker fields ("not fielded"), is listed with its reason and plays no battle there.
A lever the balances do not cover is played and marked "needs saving".

`rank-levers.json` is a what-if, not a stage result: it says `what_if: true`, and nothing of it goes to the history
store, `WORK/lineup` or the share folder. `run_at` is the epoch second its command began. `inputs` has the account (`uid`,
`state`, `login_ms`), the `pack_hash`, the digests (`engine`, `code`, `levers_py`, `frontier_py`), the clock (`when` as
given, `now`, `season`, `phase`, and `buffs`: the played buff `id`, `level` and `mode` by Stage ID) and what was asked
(`levers`: the canonical specs, `seeds`, `min_wins`, `held_out`, `blockers`, `horizon`, `max_formations`, `results`: null
for the default folders). **A reader compares** `uid`, `state`, `login_ms`, `pack_hash`, the four digests, `phase`, `buffs`,
the options (`season`, `seeds`, `min_wins`, `held_out`, `blockers`, `horizon`, `max_formations`, `results`) and the asked
`levers` as a set with its own, and refuses the document when one differs
(`tools.upgrades value` takes the pairs of the levers it shares with the document and names the others): an interrupted run
writes none, so the file may be the answer to an earlier question. `now` and `run_at` differ on every run and are for information, as is `when` (what
it decides is in `phase` and `buffs`). `status` is `ok`, `empty` (no blocker), `stale` or `undecided` (the stale rule: no
lever is played), or `unplayed` (`--show` with nothing stored for today's inputs).
`pairs` has one entry for every (blocker, given lever), played or not:

| Field | Meaning |
|---|---|
| `kind`, `stage`, `shown`, `prize` | the line's kind, the config Stage ID, the displayed stage number, the won stages right after the blocker |
| `lever`, `asked`, `artifact` | the spec played, the given specs it stands for (`artifact:played=+N` or itself), the artifact ID (null for another kind) |
| `gate`, `cost`, `covered` | its gate (null when the config or the account rules the step out), the priced assets `[type, id, amount]` and what is not resolved, whether the balances cover it (null: not resolved) |
| `played`, `reason` | whether there is a usable result, else why not; "not established: ..." is never a loss |
| `formations`, `fielded`, `wins` | how many formations, the indexes that field the lever, the wins per formation and seed (the others' are the baseline's) |
| `winners` | at most 3 formations that won at least `--min-wins` seeds, most wins first, then list order: `formation` (its index), `wins`, `order`, `slots`, `artifact` and `level` (the one the team plays, the account's own when the formation names none, at the account's level before the lever), `source` |

`--held-out N` (default 0, only with `--lever`) then plays each winner of each flipped pair on N seeds the run did not use
(`winprob.fresh_seeds`), under the lever and under `none`. The winner's `held_out` has the `seeds` and, for `lever` and
`none`, the wins, `n` and `low`, the lower end of `winprob.estimate`; null is "not established" (a host error, not
played, or not stored). Each is a stored pair of its own, because the seeds are in the key. `--plan` prints the upper bound: every played
pair times 3 winners times 2N. Only a run that plays writes `rank-levers.json`. `--show` prints, and
writes the same document from the stored pairs only where `--json PATH` says so, a pair that is not stored with that
reason. It exits 1 and names what is missing when a pair asked for, held-out ones included, is not stored.

### Levers (`tools/levers.py`)

Spec grammar: `none`, `resonance=+N`, `gear:JOB|all=+N|max`, `basegear:JOB=+N|max`, `pet:CAMP=+N`,
`artifact:TID|played=+N`, `days=+N`, `hero:<what_if spec>`. `apply` returns changed copies of the battle input and the
roster, the gate and the cost; it never changes its inputs. `gear:JOB=max` is the lever; `gear:JOB=+N` is a probe only
(its gate is open only when every moved slot lands on the forging level).

Rule for the table: a gate or a cost is cited together with a live caller (a function something calls). "Request" is
what the client sends when the player buys the step (catalog, `docs/protocol/messages.md`).

| Lever | Field the engine reads | Request the client sends | Gate | Cost | Live caller that prices or gates it | How confirmed |
|---|---|---|---|---|---|---|
| Resonance | every hero's `epLevel` | `hero.epLevelUp` 1057/12, `hero.allEpLevelUp` 1057/17 (`ReqKnightUp`, `hu_game_module3.lua` ~43440) | knight heroes only: up to the lowest other knight hero plus the gap, under the phase cap and `Knight_MaxEpLevel`; rule `UseEpGrowth` | `UnitEpLevel` `UpToTotalCost` difference, per knight hero | phase cap 7 callers, knight gap 2 callers (MEASURED grep); `hu_game_module3.lua` 63346-63365, `hu_game_common1.lua` 396378-396393 | READ IN CODE; first tick moves 2 of 2 probes (MEASURED) |
| Season gear | `epJobEquips[].slotEquips[].equipID` | `ep_equip.forgeAndWear` 1114/3, argument the target piece id | `max` moves only slots below the forging level L; each lands on the slot's own chain row at L | the target row's whole `ForgingCost`, once per slot, however many rows it jumps | `GetForgingEquip` (target), `CastingEnoughToForging` (reads the target's `ForgingCost`), `_showForging` (price button), all `hu_game_common2.lua` 80440-80668, 84906-84972, 179856-179894; the send, 180108-180122 | READ IN CODE; every forging level has a priced row in each of the 36 chains, 3,492 of 3,492 (MEASURED, config); `UpToTotalCost` equals `ForgingCost` on 6,948 of 6,948 rows |
| Base gear | `jobEquips` | `equip.forgeAndWear` 1107/3 | not read: "not evaluated" | the target row's `ForgingCost` | same functions (`GetForgingEquip` serves both tables) | not probed |
| Camp pet | `campPets[].lv` and the pet units | `camp_pet.levelUp` 1131/1 | `PhaseUnlockCondition`, the gap to the lowest pet, rule `UseCampPet` | `CampPetLevel.UpToCost` | pet cost 3 callers, pet gap 2 callers (MEASURED grep); `hu_game_common1.lua` 255988-256042, 257328-257385 | READ IN CODE; moves the first tick only for a team that fields that camp's pet (MEASURED) |
| Artifact | `fairies[].level` | `fairy.levelUp` 1058/1 | `UnlockKnightLevel` against the knight's level | `FairyLevel.UpToCost` | artifact gate 6 callers (MEASURED grep); `hu_game_module6.lua` 185526-185593 | READ IN CODE; first tick moves 2 of 2 probes (MEASURED) |
| Days waited | `buffs` | none (time passes) | Apex lines only | free | `tools/phase_buff.py` | READ IN CODE; a regular line has no buff, so it is not offered |
| Hero fields | `Hero` | the hero requests of `tools/what_if.py` | as `what_if`, plus the knight rule for `epLevel` and the Idol Tower floor for gems | resonance, exclusive and gem costs from `what_if`; quality, mastery and awakening from `tools/levers.py` | `hu_game_common1.lua` 386880-386941, 390562-390624, 394029-394087 | 15 of 15 observed hero-field changes reproduced |

**Season gear is the client's forge.** The forge offers the piece at the account's forging level L, not the next chain row
(READ IN CODE, `GetForgingEquip`: the target is `EquipIndexEp.ID[job][position][L]`). About every second chain row is one
the forge never offers (MEASURED: 97 distinct forging levels against 193 rows a chain).
`NextLevelInnerKnightLimit`, `CanEnhanceMaxLevel` and `EnoughToEnhance` have 0 live callers (MEASURED, grep
over every `hu_*.lua`). The server's own charge for a forge is ASSUMED to be what the client checks.

**The knight rule (hero `epLevel`).** READ IN CODE (`hu_game_module3.lua` 63346-63365; `hu_game_common1.lua`
396378-396393) and MEASURED (non-knight heroes sit at `Knight.epLv`; knight
heroes are within the gap; `Knight.epLv` is the lowest knight hero). A hero's `epLevel` can
rise only if it is a knight hero (otherwise `locked (not a knight hero)`), up to the lowest other knight hero plus the
gap (otherwise `locked (gap)`; the client tests the level before the step, so the level reached may equal that limit),
and under the phase cap and `Knight_MaxEpLevel` (otherwise `locked (cap)`). Unknown knight heroes or an unknown cap give
"not evaluated".

Cost arithmetic: a cost is a vector against the balances, never a currency conversion. The four account-wide cost tables
hold only asset types 1 and 1001 (MEASURED from config). A hero quality, mastery or awakening rise is the sum of its step
rows (each step is charged separately; no batch discount is ASSUMED). A missing row, an empty `ForgingCost`, a quality row
that is not one triple, and a CostGroup row stay unresolved, never free. "Buyable now" is a gate that is open and a cost
that is resolved and covered by the login's balances. By default `rank` offers only that, and prints how many levers were
left out as needing saving or with a cost not resolved; `--include-saving` ranks the ones that need saving too. An open
step that changes something and costs nothing is left out as "priced at nothing". `--hero-levers`
adds the single hero-field steps of the formations' heroes that are open and buyable now. The artifact lever is on the
artifact most formations play (a formation with none counts as the template's, a tie goes to the lowest id), and
`rank --plan` prints how many formations play it.

### Parts that are not levers

| Part | Why | How confirmed |
|---|---|---|
| Camp talents | `UseCampTalent` is false in every `BattleAttrRule` row | MEASURED from config, 21 of 21 rows |
| Magic talents | `UseMagicTalents` is false for the stage rules | MEASURED, 5 of 5 stage rules; removing them changes 0 of 5 units |
| Avatars | removing them changes no unit | MEASURED, 0 of 5 units |
| Hero level, duel artifacts, fix-level-up | as the upgrade what-ifs section above | see "Upgrade what-ifs (OPT-20)" |

### Known limits

- **Fixed formation list, so flips are "at least".** `rank` plays saved formations (the stage's own, the nearest stages'
  winners, its own ranking rows), not a search.
- **Forge price: the server's charge is ASSUMED** to be the target row's `ForgingCost`.
- **Refund not priced.** Recycling is its own request, and the forge reply is a `msg.CostReward`, so any refund is the
  server's (READ IN CODE, `hu_game_module3.lua` ~15940-16026, `hu_game_common2.lua` 83860-83930). Affordability is the
  gross price either way.
- **Lower-section fallback not modelled.** When the target at L is not affordable the client offers the top piece of a
  lower section above the worn level (READ IN CODE, `GetForgingEquip`). The lever assumes the piece at L (`shortcut:` in
  `tools/levers.py`).
- **Gear `+N` is a probe only.** It lands on a row the forge may not offer; the lever the ranking uses is `max`.
- **`check` confirms prices less than it first looked.** The line is per kind, `price confirmed by an exact balance match`.
  Gear is not comparable (a slot can also change by a free wear). Artifact, hero fields and resonance are read in code
  only. A CostGroup cost depends on
  the items held, so it stays unpriced. The real confirmation is the server's `CostReward` reply, which needs a recorded
  forge or level-up.
- **`cheapest` assumes more of an upgrade never hurts.** It bisects, then plays one step lower. It cannot see a dip in the
  middle of a range, only a win at step 0 (`none`) or an inconsistent probe set. A family whose range never closes is
  counted and not searched; a family with one step prints "single step".
- **The days family is bounded by the days left in the current phase** (READ IN CODE, `tools/phase_buff.py`: a phase ends
  at its close time, and the last phase has none), and +1 day need not change the buff, since the buff rises only from
  the 17th day of a phase. A regular line offers none. An unknown phase end (the last phase, no clock, no open phase) is
  not evaluated and `cheapest` prints it. MEASURED on the config (1 run), a line of the endless phases, bound by phase day
  (1, 4, 20, 34, 38): phase 1 (38 days) 38, 35, 19, 5, 1; phase 2 (35 days; 34 are left on its day 1) 34, 31, 15, 1 and none for day 38 (that day
  is phase 3); phase 3 (the last) not evaluated on every day.
- **In a season's last phase the phase end is unknown**, so `cheapest` does not evaluate the `days` family there; it
  counts it as not evaluated.
- **The pool.** Rows are equal when the formations are submitted forward and reversed (MEASURED, first ticks only).
  State left over between full battles in a pool process is untested.
- The closeness column of `rank` appears only after a `closeness.json` that says PASS.

## Upgrade planner (OPT-69)

`tools.upgrades` says what to spend the season's upgrade materials on. It plays no battle.

    .venv/bin/python -m tools.upgrades ledger|check|plan|all --acct NAME [--out DIR]
    .venv/bin/python -m tools.upgrades value --acct NAME [--plan] [--out DIR]

**The income, as the contract.** The season's materials are the catalyst of the pet levels, the vestiges of the pet advances
and the materials of the season artifacts. They come from three tables and nothing else:

| Source | Row | Taken when |
|---|---|---|
| Stage points | `StagePointReward.FirstReward` | claimed: the login's claim pointer names the last row taken |
| Resonance | `KnightEpLevel.CampTalentLevelReward` | the resonance level is reached |
| Legend Trial | `TowerFloor.Rewards`, behind `UnlockCondition` | the floor is won |

MEASURED (pack 1463096, 1 run): the rows of each of the 7 materials add up to the cost of every level of every pet and season
artifact, 7 of 7. So the planner decides the order, not the split. `check` counts this again, with the claim pointers and the
pairs of logins that the rows explain.

**What is bought now** (`gamelab/upgrade.py`). A chain is every level of a pet or artifact up to its cap: the last level whose
gate is open and whose advance materials are held or still to come from open rows. A buy is safe when no contender's shortfall
for its whole chain is larger after it than before. The balance holds only what is collected at that point: claims, then a
resonance step that is open and covered, then plays that saved wins of today's inputs prove.

**What decides an order**, the first that applies:

1. Confirmed rows of a value round of today's inputs that advance the reach. Their levels are bought first, whatever they take
   from another chain, and only when the balance covers the whole lever: a part of it was not played. Else those levels pass the
   ordinary test like any other, and the plan says what the lever still needs. A covered row that goes through an advance also
   makes its target the only contender; past the row's end the test holds again. The rows are taken in order, each with what the
   ones before it leave, and behind the first that is not covered no other target is bought or decided this way.
2. Our own teams, when every own source that names a target names the same one and the records use it most on those fronts.
   The label says whether those teams are of today's inputs. A source names what most of its teams that field a pet (or an
   artifact) field.
3. Nothing: the family is undecided and every fielded target contends. The plan then says how many whole runs of plain levels
   are safe together, and what buying all of them would cost.

**Records never decide.** They are printed beside our level, as a benchmark: they show what others field, not what an upgrade
is worth to our teams.

**The check.** `gamelab/upgrade_verify.py` shares no code with the planner. It replays the file from the raw rows and the
login; the command finds the gates, prices and the end of each chain again. The module's docstring lists what stays on trust.
A failed check is printed and exits 1.

**The value round.** `value --plan` asks, for each pet a stage line fields, for its plain run, through the next advance, to the
level below the one after and to the cap; and for the first artifact, for the levels bought now and through its next skill
level. It prints the size and the command for the PC, and says so when `scripts/pc.py` refuses that command. The clock
decides the phase and the daily buffs, so that command and the `value` line under it both name the day the round was sized on;
a round read on a day with another phase or buff is refused by name. **On another day than the round's, `plan` needs the same
`--when DAY`**; the steps end with that line, and without it `plan` leaves the round out when the phase or a buff has changed.
`value` reads the `rank-levers.json` of that run ("Explicit levers", above) and writes `valued.json`. A pair whose lower end (`low`) is not the one its wins and battles give is
refused. One verdict a pair:

| Verdict | When |
|---|---|
| `confirmed` | the lower end of the held-out wins is at least one half with the lever, and every winner of that blocker, in any lever's pair, is known to win fewer than half of its held-out seeds without one |
| `weak` | that end is under one half for every winner |
| `not the upgrade` | some team of that blocker, in any lever's pair, wins half or more of its held-out seeds without a lever (5 of 10, 5 of 9): the stage was winnable without spending |
| `no flip` | no formation won with it |
| `not established` | a battle that decides is missing, or a side was not played on every held-out seed that was asked (10 at least); never a loss |
| `out of date` | a saved team of today's inputs wins that blocker on every seed of its search: a later search beat it |
| `not played` | with the reason `rank` gives |

A lever of today's plan that the document lacks is listed as not valued, one the plan does not ask for is left out, and either
way the pairs in both are used. Blockers count in stage order, and a confirmed one behind a blocker that stands advances
nothing. `plan` looks again for a later search that beat a blocker, so an old `valued.json` does not steer it. A stage is won
when a team wins in any place of its saved result: `ranking`, `placed` (squares of its own) or a placed team's artifact rows
(`frontier.saved_winners`, which decides the blockers too). A `ranking` row alone says nothing: it holds the default squares. `value` exits 1 when there is no usable document or the round is not complete. A `stale` one
means that the saved verdicts are wrong, not the upgrades: refresh the reach first.

**A newer pack.** When the work folder holds a newer pack than the run reads, `plan` reads the season's costs, income, gates and
phases from both and says whether they are the same (`newer_tables` in `plan.json`: `equal`, `differ` or `unknown`).
With two packs of the newest patch (`hotupdate-N` and `hotupdate-N-<sha8>`) it is `unknown`: their names do not say which is newer.

**Limits.**

- A tower floor is taken to pay once, at its first clear (ASSUMED).
- What a reset pays back is not read, so the plan never proposes one.
- Whether what is left carries over to the next season is not read; the plan counts it as lost (ASSUMED).
- `rank` plays no tower floor, so a pet that only a tower fields has no value round.

## Formation limits in the mode adapters (OPT-47)

Goal: an adapter must not recommend a team the game refuses. `tools.modes.team_limits(lua, group, field=1)` reads BattleGroup `FieldIDs` -> BattleField `PrLimitArray` -> BattlePrLimit rows (`LimitHeroRaces`, `LimitHeroJobs`, `AllowHeroIDs`, `HeroCnt`; any other type stops with its name), `allowed(hero, limits, units)` applies the client's `IsHeroCanUse` (an id on the allow list passes despite a race or job limit; a race or job limit lets through only the listed values; `Unit.UnitRace` and `Unit.UnitJob`), and `size_ok` the count. READ IN CODE: hu_game_common2.lua 213600-214520.

- **`dura`:** the pool is the owned roster cut to the floor's limits first, then ranked (as `legend-trial` does). A floor with fewer allowed owned heroes than `--size` is reported and skipped. A floor whose BattleGroup is mode 75 prints `UNVERIFIED: mode 75 has no reference battle` before it (and once in `--show`). A `--pool` after `--` is checked against every floor of the range before any search or listing, and refused naming the hero and the floor; a malformed one (`12x`) stops with a message. `--show` lists the allowed owned heroes per set of floors with the same limits (`floors 2, 4` for alternating limits). `--extra N` adds the N strongest allowed heroes; when it is not given, `dura` and `legend-trial` both add 20 (`DURA_EXTRA`, `LEGEND_EXTRA`), and an explicit `--extra 0` adds none.
- **`dream-realm`:** the boss group's limits cut the pool, and a count limit is the team size (`--size` is set to it; a `--size` the limit refuses stops the command).
- **Not done:** modes 75, 36, 16/33, 9/10 and 43 have no recorded battle, so their inputs are not rebuilt.
- MEASURED (`python -m tools.modes limits`): 23 of 23 limited recorded teams are inside their limits (race limit: 17 mode-20 teams; job limit: 6 mode-73 teams).
- READ IN CODE, no recorded team: the `AllowHeroIDs` rule (a listed id passes despite a race or job limit; `IsHeroCanUse`) and the `HeroCnt` count (`Compare`, `CheckFormationSpecialHeroCount`; `less_equal` when `Compare` is missing, a limit of 0 never refuses). No recorded team has either limit, so neither is confirmed against a battle.

## Legend Trial (OPT-63)

`python -m tools.modes legend-trial CAPTURES --acct NAME --date D --tower T --from-floor A --to-floor B --carry [--records] [--searches N]`
finds one team per open floor with few battles. The mode ranks by floor and records no time, so the first team that wins every
seed is enough. Without `--carry` the command searches every floor in full, as before. Per floor of a tower, in order:

| Step | When | Battles |
|---|---|---|
| Saved | The floor's file of this date is of the same login, account state, pack and battle group, and a team wins every seed, on at least the run's `--seeds`: skipped, so a run that died is started again at little cost | 0 |
| Carry | Else at most two saved teams are played alone (`--pool` with the team, `--place 0`): the one of the floor's own older file (another date, login or pack), then the one of the nearest lower floor. The same team in the same order is played once; another order puts the heroes on other squares and is another try. The first that wins every seed is the floor's result | (`--phase1-seeds` + `--seeds`) per team, 8 a floor with the defaults |
| Record heroes | Only with `--records`, and only on a floor with stored formations of the server: a full search over the owned heroes of those formations. It does not count against `--searches`; a win ends the floor. See [Floor ladder](#floor-ladder-opt-73) | C(k, 5) teams for k record heroes |
| Search | Else the full search of the floor, while `--searches N` lasts (over all towers of the run; default 0) | the whole pool, with `--records` widened by the floor's record heroes; `-- --plan` prints the size |

- **Stops.** With no search left the tower ends with `floor F needs a search` (exit 0). A search with no team that wins every
  seed is the tower's blocker: `blocker: floor F, closest try w of s`. The run goes on with its next tower. A new start does not repeat a search that failed for
  the same date, login, pack and seeds with the same team size and a pool that held every hero of this one: after the carries it prints that blocker
  and stops the tower. The effort is not compared; run the floor without `--carry` to search it harder on the same day.
- **A carried team** must be owned on `--date` (no expired hire), be inside the floor's race limit and have `--size` heroes; else
  the next older or lower file is taken. A file without a winner gives its best team too.
  A team that today's saved search of the floor names as lost is not played on it again. A saved winner counts, for the skip
  and for `--report`, only when the account has all its heroes on `--date`.
- **A failed carry leaves no file**: it is played into `NAME.json.carry`, which is moved into place on a win and removed otherwise.
- **Limit.** A carry plays the heroes on the template's squares with the template's artifact. A team that won only on squares of its
  own or with another artifact can fail as a carry; the floor then needs a search.
- With `--carry` only `--plan` and the options for the size of the search (`modes.SIZE_OPTIONS`, those that the second machine
  allows too), written in full, may follow `--`. Another one changes what is played or for whom: `--score damage`, for
  example, counts every battle as a win. `-- --plan` prints the most the carries can cost and the plan of one search, of
  the first floor that is not saved, and plays nothing.
- **The stored teams on their own squares** (OPT-73): `python -m tools.floor_teams legend-trial CAPTURES --acct NAME --date D --tower T
  --floors A-B` (or `dura`) plays the teams of the server's records of a floor with the account's heroes, each unit on the square it
  had in the record. The battle is that of `tools.lineup --battle`, with the template's artifact; `--verify` proves it on saved
  floors. Each team plays the 3 seeds of a search; one that wins them all plays 10 fresh ones, and it is `sure` when it wins those
  too. A formation with a hero the account lacks, or one that is the unit of an NPC of the floor, is counted and not played. The
  result is a file of its own, `floor-teams-legend-trial-D-tT-fF.json`. The steps above do not read it yet.
- **`--report`** plays nothing. Per tower of the season, open today or not, it prints the open floors, those with a saved team that
  wins every seed (of any login and pack, on at least 3 seeds, the default of `--seeds`), how many of those are of the newest login, and the first floor without one with its
  closest try. The last line is the total. The floors start after the finished one of the newest tower panel reply: give the
  folder of the newest fetch with `--state`, else an older reply may count.
- What-if results, files saved with another `--score` than win, files of another account and files of another battle group (an earlier season) do not count. A file that cannot
  be read is named and treated as absent.

## Floor ladder (OPT-73)

`tools.modes legend-trial` and `tools.modes dura` take the same options: `--carry`, `--records` (with `--carry`) and `--searches N`.
The steps are those of the table above. READ IN CODE (`tools/modes.py` `legend_carry`, `own_pools`; `tools/floor_records.py`).

- **One order.** The owned heroes that the floor allows stand in one order: own-battle heroes, stage-record heroes, the rest by
  power. The default pool is its first part (`--extra` moves the end), and every pool below is the same order with heroes left out.
  So a team has the same hero order, and with it the same squares, in every step, and its row is the same battles.
- **The cut** is the order without the heroes that no stored formation of the floor uses. With k of them the step plays C(k, 5)
  teams. A cut smaller than a team, or equal to the search pool, is skipped with a line.
- **The search pool** is the default pool plus the floor's owned record heroes: C(d + j, 5) teams for a default pool of d and j
  heroes added, against C(n, 5) for all n allowed owned heroes. A floor without stored formations keeps the default pool and has no cut step.
- **Checked by count.** `python -m tools.floor_records check --acct NAME CAPTURES` plays nothing: every stored record that the
  account's own heroes can field must lie inside the search pool, and it says how many lie inside the default pool alone.
- **The file** of a floor the ladder won, or searched, names the step in `inputs.ladder`: `step` (`carry`, `records` or `search`),
  `pool` (the size of the pool a search plays), `of` (the allowed owned heroes) and what the records gave. It holds no record ID.
- **Dura.** Without `--tower` the day of `--date` decides which towers are played. A floor without a winner does not end a
  Dura tower's run: the next floors are tried. In Legend Trial it does. On towers 1 and 6 (battle mode 75, pattern Defend) the square of the
  protected unit stays free (`lineup.defend_squares`).
- **Order and budget.** `--search-order`, `--search-budget` and `--search-further` may follow `--`. They go to the search of a floor, never to the carried
  team or the record heroes. They bring nothing yet: `tools.lineup` refuses `--search-order` for a battle that is no stage, so the search ends with
  exit 2, and the order `speed` has no history for tower floors (READ IN CODE, `tools/lineup.py`, `tools/learn.py` `stage_orders`).
- A floor that stays open is not shown to be lost: "no winner with N of M owned heroes tried".

## Union Campaign (OPT-47 step 6)

`python -m tools.modes union-campaign CAPTURES --acct NAME` plays the stage the client would open next. Mode 96; the enemy is `MagicTalentTowerBattle.BattleGroupId[stage]` (50 stages, 3 waves, one 90 s budget), the std level `MagicTalentTower.StdLv` row 1, the rule the mode's default (`default_rule`, 19 in the measured case; never `--battle GROUP:0`, which gives no camp pet), the score the win, one team of 5 with no limit. It ends in `lineup --battle GROUP:RULE --battle-kind union-campaign --score win --std-level S`; `--show` prints the choice and stops, `--plan` after `--` prints lineup's plan and plays nothing, `--stage N` plays stage N, `--back-test` plays nothing.

- **`pick_stage(stageID, waveID, waves, last)`** is the client's progress read: normalise the pair (negatives are 0; a stage past the last is the last with every wave; a wave past the count is the count; wave 0 is the stage before it with every wave), then resolve it: stage 0 gives stage 1; fewer than 3 waves passed plays the same stage again; all 3 passed gives the next stage; the last stage with all 3 is "all cleared" (exit 0, nothing played). READ IN CODE: hu_game_common3.lua `_normalizePassedProgress` 339151-339240, `_resolveProgress` 339340-339379, `InitLoginData` 338835-338880, `GetCurrentBattleInfo` 339765-339781, live caller `RequestChallenge` 342356-342447; config `MagicTalentTowerModel` constructor 338700-338790.
- **Progress source:** the newest of the login's `magicTalentTower` (`stageID`, `waveID`), a `magicTalentTower` `openPanel` reply and an `autoBattle` reply (`Dn_AutoBattle` `stageID`, `waveID`), by `(server time, read order)`: at equal server time the one handled later wins. The client applies each the same way: `ApplyBattleResult` (hu_game_common3.lua 339471-339510, called from the `autoBattle` handler 342725-342731) normalises and resolves the pair as `InitLoginData` does. A login with no field and no other reply is stage 1.
- **Back-test (`--back-test`):** for each own mode-96 battle, the stage chosen from the events before it. MEASURED: the group equals the recorded one in 3 of 3 battles with a state before them, the std level in 3 of 3.
- **Folder rule:** the folders of an account are those of `accounts.account_dirs`; a folder's account evidence (the three kinds: login or reconnect, continued connection, own battle) and the left-out line live in `tools.accounts` (ENV-3, [docs/accounts.md](../accounts.md)).
- **Waves (ASSUMED, all three):** `BtData` has no start-wave field. The command plays all three waves.
- **`shortcut:` no assist hero is fielded.** The client asks for assist heroes (`ReqQueryAssistHeroes`) before the challenge; none is fielded here.

## Field NPCs and `--battle-field` (OPT-47)

`--battle GROUP:RULE --battle-field K` plays field K of a multi-field group as one battle (no option plays field 1 of a single-field group; a multi-field group without K stops and names the option). A BattleField with an `NPCList` makes the client field a static unit on a fixed square in every team (rules.md "Field NPCs (OPT-47)"); the run does the same:

- **Reserved square.** The NPC's square is not offered to a hero. `--plan` prints one `NPC, group ...: static unit ... on square ..., not counted in the team` line and one free square less (12 free squares of 13 on the recorded field; 13 on a field without an NPC). The template's default squares are cleared of it.
- **Dropped hero.** A hero whose unit is the NPC's unit leaves the pool (the client marks that hero unusable) and the run prints which; `--team` naming such a hero exits 2. A `--pool` left with fewer heroes than `--size` exits 2.
- **Pack.** `--battle-field` K of 2 or more always runs on the hot-update pack (the runtime pack is chosen before the group's mode is known); mode 94 is only correct there, and other multi-field modes are untested on the default pack. K of 1 is the same as no option: it is normalised away, so both command lines give the same inputs.
- **Not stored.** The NPC is a function of group, field and pack, so a replay derives it again; a row's `units` stay `hero|sub|pet`, and no history column or `units` kind was added.
- **`--json`.** `battle.field` appears only with K, `inputs` holds `battle_field` only when given, and `battle.npcs` (group to its NPC list) appears only when a group has one. The result key without K is the key before; K of 2 and K of 3 differ.
- **Refused shapes.** A field with `NPCNotCount` false or `NPCChangeSlot` true, an odd-length list, a static unit not in the config, two NPCs on one square: exit 2 naming the group and field.
- **Not drawn.** The share picture, the formation card and the web pages do not draw a field NPC yet.
- **Unverified.** An NPC whose unit is a hero (mode-73 groups outside the tower floors, and mode 75's tower 6) is fielded but no recorded battle has one; `dura` keeps its `UNVERIFIED` line for mode 75.
- **Check.** `python -m tools.modes rounds CAPTURES` (module docstring; the counts are in rules.md "Multi-field: one field per run (OPT-47)").

## Dream Hunt (OPT-47)

`python -m tools.modes dream-hunt CAPTURES [--acct NAME] [--date YYYY-MM-DD] [options]` splits an account's heroes and
artifacts over the five fields of the open Dream Hunt week and plays the hosted engine for each candidate. The best
team per field is not separable: heroes and artifacts move between teams (rules.md "Dream Hunt score (OPT-47)"), and
the server ranks the whole battle, so the search is over the split. Nothing is ported; the engine plays every battle.

- **Week.** The login's open BossRace schedule gives the span and the week, and the week gives the group and the std
  level (rules.md "Dream Hunt week (OPT-47)"). `--show` prints them, the start, the default rule and the size of one
  pass in evaluations and battles, then stops. `--back-test` reads no account and checks the week rule, the scorer and
  the record against every recorded own battle in the folders.
- **Start.** The account's newest own mode-94 battle (by server time, over the captures and the state folders), or
  `--teams FILE`: JSON `{"teams": [{"heroes": [...], "squares": [...] (optional), "artifact": id or 0}, ...]}` in field
  order. A recorded unit on an NPC square or a subordinate with no recorded square is repaired to the lowest free square
  and printed. A start hero that is a field's NPC, a hero not in the roster, an artifact not owned and a start that
  scores nothing each stop by name before the search.
- **Share start (OPT-47 F2).** `--teams share:K` starts from the K-th lineup of the week's shared list (type 6, the
  `BossRaceShare` key of the week's group), in the server's own list order, read from the history store once a list has
  been fetched (`python -m tools.modes fetch plan|run --share dream-hunt`, which is the maintainer's decision: it is a
  live request). It keeps every hero and artifact the account owns on the listed square. The fill is ASSUMED, a
  heuristic of this tool and `shortcut:`: each hero the account lacks is replaced, after all owned listed heroes of all
  teams are reserved, by the strongest unused roster hero the field's limits allow (never the field's NPC), on the same
  square; with none left the team is shorter, and below the field's minimum the command stops by name. A missing artifact
  becomes none, and so does one an earlier team already holds; the climb's artifact moves fill it. A listed unit on the
  field's NPC square is the NPC and is not taken. The result is a normal start, so `--budget 0` scores it and a budget
  climbs from it, and the output file is a valid `--teams FILE`. `--show` lists up to five entries with kills, time
  (`BossRace.BattleTimeLimit` minus the entry's `damage`) and owned heroes; a run prints how many listed entries the
  best found outranks by (kills, time). Entries without one team per field are skipped and counted. `--back-test` adds
  `share mapping: starts equal to the recorded start`, which writes each recorded battle's five teams as an entry and
  maps it back (rules.md "Dream Hunt shared lineup fields (OPT-47)").
- **Twins starts (OPT-63).** The climb moves one unit at a time and has no placement seeds for the twins, so
  `python -m tools.hunt_starts twins --teams FILE --group G --out-dir DIR --carry-hero H` writes them as `--teams`
  files, without a battle: the base with one, two and three allies between the twins on their field, `H` always among
  them, and with `--without A` the base with hero `A` in the twins' place. The twins are one hero of the team, so
  `--without A,B` needs a team with room for one more. `G` is the group `--show` prints; the base must be in this
  week's field order. Of the placements with that many allies between, the one that moves the fewest units is taken. A
  count the field has no line for is skipped by name; the 13-square field has no line with three squares between, so
  that file is never made there (MEASURED, 110 of 110 fields). `--keep HERO:SQUARE` (repeatable) holds an ally
  of the twins on a square in every file, for a mirror skill: there an ally next to the caster stands on square 10, the
  boss's mirror, not the caster ([rules.md](rules.md) "Dream Hunt boss"). It is refused when the square is not free or
  when a twin or an ally between needs it. The base and every start pass the start check of `dream-hunt`; a hero in two
  teams or twice in one, or six heroes, ends with exit 2 and nothing written. Score each file with `--budget 0`, then climb from the best.
- **Bench and spare.** The bench is the roster heroes not in a team, by strength then id, cut to `--bench` (default
  10). The spare list is every owned artifact not in a team, or `--artifacts`. shortcut: the client's own offered list
  (`FairyUtil.MatchBattle`) is unread, so what the client offers is ASSUMED.
- **Keys.** An attempt is one seed played on all five fields; the server keeps the week's best single battle, so a
  state is ranked by its best of N attempts, `--attempts N` (default 10, one day's free attempts: rules.md "Dream Hunt
  attempts (OPT-47)"). `rank` is the server's order on one attempt's sums over the five fields: kills, then lower total
  time, then points (kills before time is ASSUMED, the ranking is sorted by the server). `reach` is the default climbing
  key: per battle the time when killed, else the time plus the missing damage share of that time, lower is better; a
  heuristic of this tool, not a game rule (ASSUMED), there because `rank` is flat between kills and refuses every step
  toward a second kill that first raises time. A field's score is one entry per seed, so column s over the fields is
  attempt s; the best field per seed is never taken, because that joins five different attempts into a battle the
  server never sees. **The index.** The attempts are sorted best first and the key is the one at
  `best_of_index(S, N) = min(S - 1, int(S * (1 - 0.5 ** (1 / N))))`, the place of the median best-of-N result among S
  sampled attempts. At N = 10 it is 0 (the sample's best) below 15 seeds, so with the usual 3 to 10 seeds the seed count
  matters more than N; at N = 1 it is the median attempt. The estimator is a design choice (ASSUMED to be a fair reading
  of best of N); `--validate` tests it. `--climb rank` climbs on the server's order instead, to shave time from a given
  split. The result reports the best state by `rank` over every state it scored.
- **Moves, in fixed order.** A hero swapped between two teams; a hero replaced from the bench; artifacts swapped
  between two teams or replaced from the spare list; squares, through `lineup.local_moves` over the field's free
  squares. `--moves` picks kinds. The search takes the first move whose key is strictly greater and restarts from the
  first kind; a full pass with no accept is a local optimum. shortcut: a swapped-in hero's subordinates take the lowest
  free squares and the `squares` moves fix placement afterwards.
- **Budget.** `--budget B` is battles after the start; the start is scored first and not counted. Scores are cached per
  (field, team), a cache miss costs `--seeds` battles (default 3; `--seed N` repeated gives explicit seeds). A move
  whose misses do not fit in what remains ends the search with stop reason `budget`. The cost is as before: attempts
  change the key, not the number of battles. `--validate V` (default 0) plays the start and the best on V held-out seeds
  (`tools.winprob.fresh_seeds`, excluding the search seeds) after the search, outside `--budget`: at most 2 x fields x V
  battles, fewer for each field where the best keeps the start's team. It prints and writes the best-of-N attempt of each
  and a verdict: better, equal, worse, `same teams` or `not played`. It is skipped when the search was interrupted. The default budget 0 plays the
  start only. A move that scores nothing is rejected and counted. The same input writes the same bytes.
- **Until nothing helps (OPT-64).** `--converge` runs `team_split.converge` in place of the one climb, with `--budget` as a
  cap. Each field's team of each start climbs alone against everything usable, with at most `--field-budget` battles
  (default: an equal share of half the cap); the best join of all teams scored ("Recombination" below) then climbs with every
  move kind and is joined again until the join brings nothing; then it restarts from the best join that differs in two or
  more fields from every optimum so far. `--patience R` restarts in a row (default 3) without a better `reach` end it with
  stop `converged`; a search the cap ended says `budget (not converged; ...)`. `--starts FILE...` gives more starts beside
  the usual one, and `--library FILE...` the team libraries of earlier runs of the same week and seeds: a team of this account state
  enters with no battle, one of an older state is a candidate of a join only and is played again before the join is
  used (`freshened`). A version 1 library counts as this state when its one digest is the run's own and the entry code is
  that of the commit that wrote it. The bench of a climb is every hero of the starts and the bench that the split does not
  hold, and the heroes of the libraries that have a hero brief (`tools.briefs`); the run prints how many joined and how many
  were left out, and a team with one of those is not used. The strongest heroes that `--bench N` adds under
  `--converge` have a brief too; the ones passed over are named, so that briefs can be written.
  `--bench-heroes ID,...` names the bench, with or without `--converge`. The result gains
  `restarts`, `idle`, `optima`, `bound`, `field_best`, `starts`, `loaded` and the counts.
- **Result.** `WORK/modes/<account>/dream-hunt-<group>.json`, or `--out` (outside the repository). Its top-level
  `teams` is the best by `rank`, so the file is a valid `--teams` input; it also holds start, final, seeds, climb,
  budget, battles, stop reason, the accepted moves and no timestamp. New keys: `attempts` (N), `best_of_index`, and
  `validation` (null without `--validate`). The best (top level), `start` and `final` each hold `scores` (one list per
  field of per-seed entries `kills`, `cost_ms`, `points`, `reach_ms`), `totals` (one object per seed, the attempt of
  that seed) and `best_of` (the `totals` object at the index by rank). A `--teams` file in the old shape is still read. Ctrl-C writes the best so far
  with stop reason `interrupted` and exits 130. Field numbers in every message count from 1.
  Beside a result `x.json` lies the team library `x.teams.jsonl` (OPT-64), written while the search runs: a header (`library`
  2, `mode`, `group`, `std_level`, `attribute_rule`, `seeds` and the account state), then one line per (field, team) scored:
  `field`, `heroes`, `squares`, `artifact` and `entries`, per seed `[kills, cost_ms, points, reach_ms]`, or null for a score
  that failed. Validation battles are not in it. The
  state is what a battle reads of the account (READ IN CODE `lineup._battle`): `common`, a digest of the player-wide parts, the
  pack and the code; `heroes`, a digest per roster hero; `artifacts`, their levels; `state`, a name for the three; `login_ms`
  for the order of two states. A line is fresh for another state when `common`, the digests of its heroes and its artifact's
  level are equal, so a level-up makes only that hero's teams stale. A version 1 file has one digest, `inputs`, for all of it.
  The result's `library` holds its number of `lines`, the header included, and its `state`. While the run is on the file is
  `x.part.teams.jsonl` and takes its name with the result, so an earlier result keeps its library until then; a killed run
  leaves the part, and the next run with the same header and `--out` adds to that file (with another header it is put aside).
  The search itself starts again; `--converge --library` with the part, copied to another name, spares its battles.
- **Not done.** shortcut: no worker pool (the climb is sequential; a pool needs speculative batches and a budget rule of
  its own); no history rows are written. A nonzero `SystemBuffID`, a
  rule that fields a camp pet, an unread limit type and an NPC shape the tools refuses each stop by name.
- **Checks.** MEASURED (hot-update pack): week rule 12 of 12; scorer 60 of 60
  fields in 12 of 12 battles; record 12 of 12; `share mapping: starts equal to the recorded start: 12 of 12`. A start
  replayed with `--budget 0` and the battle's seed equals the server's record, and two runs are byte-identical (2 of 2).
- **Recombination (OPT-64).** A split scores as a sum over fields of a number of one field and one team, so the best split
  over teams that are scored already is an exact selection, one team per field with no hero and no nonzero artifact twice,
  and costs no battle (`team_split.recombine`, a branch and bound that first cuts teams no best split can hold; `proven` unless its node cap
  cut it). `python -m
  tools.hunt_mix best FILE...` runs it over result files and their team libraries. A team's value is its mean `reach_ms`
  over the seeds. It prints the bound (the best team of each field, conflicts ignored), the best split, whether that beats
  every split the files hold, and with `--top K --out-dir DIR` writes the K best as `mix-K.json`, `--teams` files. Re-score
  each with `--budget 0`: every field must give the entries in its `source.scores`, else a field's score depends on the
  other teams and the selection is unsound. Two weeks exit 2, and teams on another seed list are left out. Libraries of
  different account states are joined: the state of the newest login is the reference (`--inputs STATE` names another), and a
  team that is stale for it is a candidate only. Each split says how many of its teams are stale (`source.older_fields` in
  its file names their fields), and needs a re-score when any is; `--fresh-only` leaves them out. A result without a library
  counts only with `--undated`, and what is left out is counted by reason.

## Share picture (OPT-56)

The share picture is design A: the board with the team on its squares, the enemy strip, the artifact tab, and the team as
the client's hero icons with a charm line under each (the set, "Mixed", "Charm" or "N of 3 charms", and the charm tier). One
drawer (`tools.share_card.draw`) draws a new result (`tools.share_image.render`, from the battle's first tick) and a saved
one (`tools.redraw_cards`, from what is stored, no battle). Both build the same card (`tools.card_rules.build_card`) and the
PNG carries its manifest (text chunk `gamelab-card`: design, version, size, the count of own squares on the board, units with kind, slot, placed and a portrait hash,
cards with frame, charm, stars and set kind, sources, a count of art files not found; no path, uid or login time).

    .venv/bin/python -m tools.redraw_cards --acct NAME --dry-run  # count; writes nothing (pictures in share/NAME/; --acct may be left out when one account has a share folder)
    .venv/bin/python -m tools.redraw_cards --acct NAME [--stage S ...] [--limit N] [--again] [--allow-missing-art] [--art DIR]
    .venv/bin/python -m tools.redraw_cards --acct NAME --verify
    .venv/bin/python -m tools.share_card sample [--out PATH]  # the charm cases on one sheet
    .venv/bin/python -m tools.card_tables --check             # the rules against the client's own functions
    .venv/bin/python -m tools.hero_art frames [--apk PATH]    # the card geometry and tier frames, from the prefabs

| What the picture shows | Rule | Where it was read | How it was confirmed |
|---|---|---|---|
| A hero wears a set | Exactly 3 charms, the first with a non-zero `Gem.SeriesIndex`, all three equal | READ IN CODE `HeroGemUtils.GetPotentialSeriesInfo2`, `hu_game_common1.lua` 402747-402795. Live callers: `HeroData:CheckGemHavePotentialSeriesInfo` (388361-388370) from `HeroIconGem.SetData` (375541-375576), attached by `HeroIcon.ShowGem` (379933-379943) from `HeroIcon.TrySetGem` (381381-381402, called at 377467); `HeroGemMainView._setSuitEffectData` (`hu_game_module3.lua` 106098-106102, called at 105606) | The Python copy equals the client's function on 3,000 of 3,000 sampled triples (3 heroes, 1,000 each, 1,522 true cases; MEASURED, `card_tables --check`). The client counts the charms that match the first one and heroes wear at most 3, so the two differ only for 4 or more (not tested) |
| No 2-piece bonus | The rule is true only at a count of 3 | The gear-score code adds the set row only at 3 or more (`hu_game_module1.lua` 157577-157590); `GemSeriesTeam` has one row per set, no piece-count column | MEASURED (1 run) |
| "Mixed", "Charm" | 3 or more charms, some of a set but not the set rule: "Mixed"; none of a set: "Charm" | Not client terms: the charm screen shows the set's name when active, else a lock text (`hu_game_module3.lua` 106103-106240) | ASSUMED wording, ours |
| Charm tier word | The last word of the lowest charm's `GemQuality.IdolTowerShow`, when it is a numeral with plus signs | Config | 12 of 12 tier names end in one (MEASURED) |
| The card's charm icon | Suit quality: the lowest charm quality of 3 or more charms, 0 below the hero's lowest `GemSuit` key; the icon is the largest of 4, 6, 8, 10 not above it, and a full set swaps in a fifth | READ IN CODE `hu_game_common1.lua` 400526-400565, 375490-375600; the icon paths are the upvalues of `ed.HeroIconGem.SetData`, read at run time | The suit quality equals `ed.HeroGemUtils.GetGemSuitQualityByID` on 3,000 of 3,000 triples; the icon table has 5 of 5 entries (MEASURED) |
| Set logo and name | `Gem.GemIcon` and `GemSeriesTeam.SeriesTeamName` | `hu_game_module3.lua` 98835-98890 (`HeroGemWheelIcon.SetData`), 106119-106127 (the set title); the logos are loose downloaded files (`docs/web/README.md`, glossary pictures) | 31 of 31 sets have a name and a logo path (30 distinct logos); 30 of 30 logo files decode (MEASURED) |
| Hero icon layers and tier art | Background, portrait, strip and tips below quality 12, the front frame from 12 (the wing frame with the glory wing); stars from `ExclusiveCommonLevel` | READ IN CODE `hu_game_common1.lua` 374076-374580, 376431-376900, 378396-378452, 378596-378700, 382997-383016 | Geometry read from the prefabs (`hero_art frames`): 10 of 10 card children, 7 of 7 frames resolved; the card prefab occurs only nested, in 126 instances of 3 variants (84, 31, 11), the majority variant is used; colour curve, portrait and star placement MEASURED on 1 client screenshot |
| A unit's square | `cell_of(x, y)`, the inverse of the odd-r lattice `gamelab.web.board.world`; a unit farther than 0.25 from the centre is counted and printed | `gamelab/web/board.py` `world` | Tested on every cell of a 7 by 9 lattice (0 distance) |
| Unit kinds | `hero` for a tid of the team, `sub` for a hero's `Unit.SubordinateID`, else `pet` | `Unit` config; today's drawer called a pair's second unit a pet | Tested on a pair, a camp pet and its subordinate |
| Squares, stored battle | The stored battle's `units` (slot to cell by the site cache's `squares` row) | `Site.match`, verdict `matched` | Counted by `redraw_cards --dry-run` |
| Squares, winner's own | The winner's `slots` as `lineup.full_slots` lays them out: heroes, then every subordinate unit of each hero (one per `Unit.SubordinateID` entry, `lineup.add_config_subs`, OPT-58), then the pet and its subordinate | `tools.stage_pngs.winners` | Counted by `redraw_cards --dry-run` |
| Squares, template | `hero_slots[i]` of the template the result names by `inputs.template_hash`, found in the captures | `tools.lineup.template_team`; the rule of the code when the old results were written | 1,943 of 1,943 pictures without a stored battle find their template; for the 719 of 719 matched pictures whose squares can be compared, the rule equals the stored squares (MEASURED) |
| Second unit without a square | Drawn beside the board, marked "square not saved"; no engine is started | The results written before `add_config_subs` existed fielded a template with no such unit, and no file kept the engine's choice | Counted by `redraw_cards --dry-run` |
| Camp pets, no stored battle | The template's pet units on their template squares when the stage rule has `UseCampPet` | `tools.lineup.use_camp_pet`, `template_team` | ASSUMED for the results written after the rule check began |
| Hero records | `gamelab.web.levels.team`: the stored battle's, else the named login's, else the listed captures', else the newest login (the footer says which) | WEB-10 | Every hero record found, 14,145 of 14,145 (MEASURED) |
| In place | The old file is first copied to `share-old/<acct>/<stage>/<name>`, never overwritten; a picture with a backup and a manifest is done, so a run resumes; a picture that cannot be drawn right is skipped and counted by reason; the tool refuses to draw when an art file is absent | `tools/redraw_cards.py` | Tested; one picture drawn in a copy of the work folder with its manifest equal to a fresh battle's in units, squares and cards |

One board for both callers: the own squares are the player's squares of the stage's map (`lineup.group_cells`, which the site cache's `squares` row is built from through `tools.web pack_board`); a new picture and a redraw of the same team draw the same board. A file whose manifest says its squares are the engine's (drawn from a real battle) is never redrawn.

Result keys: `stage_pngs.code_digest()` covers `tools/share_image.py` and `tools/formation_card.py`;
picture changes no longer re-key: the new modules are not in `CODE_FILES`.

Not done: the site board (`gamelab/web/board.py`) still draws one portrait for both units of a pair; a second unit without a
saved square is not placed by the engine; no plate art from the game (the plate is drawn).

## Dream Realm climb (OPT-53)

`dream-realm --search climb` starts from a good team and improves it with one change at a time (`tools.team_split`),
in place of enumerating every team of a pool. One boss, one field, on the hot-update pack. The default search is still
`enumerate`.

```sh
.venv/bin/python -m tools.modes dream-realm <captures> --acct NAME --date D --search climb --show
.venv/bin/python -m tools.modes dream-realm <captures> --acct NAME --date D --search climb --budget B [--order model]
.venv/bin/python -m tools.modes dream-realm <captures> --back-test
```

- **Score.** The damage of one hosted engine start (`DreamScorer`), summed over the seeds (`--seeds`, default 3).
  `--budget` is in battles and defaults to 0, which scores the start only. `--validate V` plays the start and the best
  on V held-out seeds.
- **Starts** (`--teams`). The default, `examples`, scores the account's newest own battle and the first `--examples`
  (default 3) usable entries, and the best begins the climb. Entries are the collected example rows first (below), by
  owned heroes then board order, then the stored shared lineups. A hero the account lacks is replaced by the strongest
  free hero on the same square (a heuristic, ASSUMED good). `share:K` and a JSON file name one start.
- **Bench** (`--bench`, default 20). Owned heroes that the boss's example rows hold come first, by how many rows hold
  them, then the rest by power.
- **Result.** A file `--teams` reads again, with `start_from`, `order`, `evaluated` (every scored team and its damage
  per seed), the engine digest and the pack hash. The modes page draws it as the starting and the improved team.
- `--back-test` plays each own recorded battle through the same scorer and counts equal damage.

Limits: example rows come before the stored shared lineups, and only the first `--examples` entries are scored, so
enough examples keep every shared lineup out of the start. Local moves only, so a team that needs two changes at once can be missed, and there are no twin seeds. The score
is a mean over seeds (see the brief above).

**Charm study** (`--search charms`, `tools/charms.py`, ENV-12). One fixed team (`--teams FILE`, else the newest own battle)
against the boss of the date; only the charms change. It plays every full set that is enabled for each hero, whether the
game recommends its series or not, the sets on all heroes at once, none, and each hero's best single set together, all on
the same seeds (default 8). The column `now` says what the account can do with a set: `worn`, `take off`, `equip`, `craft`, `short` (a
cost is not covered), `after qN` (a missing charm needs the owned charm of quality N of its position), `floor N` (Idol
Tower); READ IN CODE hu_game_common1.lua:402130-402413 (`CheckHeroGemPosForg`). The last table ranks the single changes that
can be made now. `--fresh K` plays the base and the K best variants again on new engine starts. The result is a
what-if (`kind`) with the time of the login and of the charm panel it reads; it goes to `studies/<account>/` in the work
folder, one file per team, login and seed list, not to the folder the modes page lists.

## Learned move order (OPT-53)

`--order model` (climb only; default `fixed`) tries the moves of each kind in the order of their predicted gain; the
kinds stay in the fixed sequence (bench, artifact, squares). The model is a ridge
regression on one indicator per hero and one for the artifact, fitted on the log mean damage of the teams this run has
scored (`gamelab/learn/order.py`, `lam` 1, at least 8 scored teams). It only reorders: every accepted move is still an
engine result. Square moves have no feature and keep their place. The command says after the climb how many passes the
model ordered, or that it never became active. Nothing is stored between runs, because hero effects
did not carry from one boss to another (MEASURED, three tables).

`python -m tools.learn backtest` measures it with no battle, on the complete damage tables of the history store: 30
starts per table, climbed once with hero changes from the bench only and once with the climb's default moves (bench,
artifact, squares, 5 made-up spare artifacts).
Limits: three tables, all Dream Realm. The tables know neither squares nor artifacts, so those moves never pay off
there; it is not tested on a live climb, and Dream Hunt has no `--order`. No learned ranker is built
for campaign stages: the bar is the won-most list.

## Order of teams and budget (SIM-23, OPT-80)

Phase 1 of `tools.lineup` plays every team of the pool. Options, off by default there, let it play the likely teams first and
stop early (`gamelab/learn/budget.py`, `gamelab/learn/rank.py`).

**`tools.stage_pngs` stops early by default** (the maintainer's decision, 2027-01-01), and so do `tools.rerun`, `tools.nearby` and the first
search of `tools.push climb`, which start it. Without options it searches with `--search-order speed --search-budget 200`
(`stage_pngs.default_search`).

- **The full search** is `--search-order speed` without `--search-budget`: every team, in that order. `climb` starts it after a
  first search that decided nothing.
- **No store, no early stop.** On a machine without the history store, or whose history folder is spool-only, the default is the
  full search without an order, and one line says so. So a job of `scripts/pc.py` needs no option and runs as before.
- **Saved results.** A saved full result of the same inputs, with or without an order, is used in place of a new search, also by
  the default. A saved part never serves the full search. `--rerun` without an order writes a file of its own beside a full one.

- **`--search-order speed|simple|FILE`** plays the teams in an order and changes no result: equal scores still rank by the order of the
  pool. `speed` is the mean speed of a team on the previous 50 stages, `simple` its wins on the nearby ones. Both read the complete
  searches of the same pool on earlier stages of the line, in the same season. FILE holds scores (its format is in `budget.py`); the
  result names it by its hash.
- **`--search-budget N`** (with `--score win` alone: every other score counts each battle as won) plays the first N teams of that order. Two of every 20 are drawn at random, always the same ones for a stage, so that a
  team which the order puts last is still tried now and then.
- **`--search-further on|off`** (on): while no team wins every seed, a search with a budget plays the next N teams, up to all of them. So the
  budget saves time where a team wins and never hides one that does. Played to the end it is a complete search: the same result as without a
  budget, and history for later stages.
- **Audit.** One stage in ten, chosen by a hash of its id, is played in full. `python -m tools.learn audit` says in how many of them the
  budget, going on until a winner when `--search-further` is on, would have missed the best team, and by how many seconds.
- **On a machine without the store** (`scripts/pc.py`) no stage has history, so a budget would never apply. `python -m tools.learn order`
  writes the order of the stages it is given to `afk-work/learn/orders/<hash>.json`; `scripts/pc.py inputs --push` sends it, and
  `--search-order` takes the file. `scripts/pc.py start` refuses the names `speed` and `simple`.
- **In full without an audit:** a stage whose line has fewer than three searches on earlier stages of the season, and a stage that the file
  does not hold. The searches count only when they are complete and of the same pool. A stage that was never searched itself uses order and
  budget like any other: those are the stages being climbed.

**Where an order file comes from.** From the stored complete searches, in three steps. DATA, MODEL and FILE stay outside the repository;
`WORK/learn/net-env` is the environment with numpy and lightgbm.

```sh
.venv/bin/python -m tools.learn export --out DATA
WORK/learn/net-env/bin/python -m tools.learn_net train DATA --out MODEL
WORK/learn/net-env/bin/python -m tools.learn_net order MODEL DATA --out FILE --stages 1-5,9
```

- **Refresh** (`export`, `order`; under a minute) after new audits or searches played to the end, about every 10 stages. A stage won within
  its budget is not a complete search and adds no history, so a new file after such stages alone says the same.
- **Retrain** (`export`, `train`, `order`) about every 20 new stages of a line, when `order` refuses the model, and for a new pool or season.
- **New season.** A line of the same name in another season is another line: its history starts empty, and until it has three complete
  searches a search plays in full. `export` takes the pool with the most searches in the newest season that has one; `--season N` names
  another. An old model still orders the new season's stages if the pool is the same.
- For another pool than the main one, take `speed`: it needs no file, and a model knows only the pool it learned from.
- The file says the `part` of its model (not null: made to judge the model, not for a search), its `seasons` and how many of the newest stages
  were left out (`missing`). A search refuses a file with a `part`, with stages `missing`, or without these keys, and plays a stage of
  another season in full. Its result names file and model, `file HASH model DIGEST`, and `audit` judges the files of one model together.

**What the result says.** `searched` of a stage: teams `played`, `of` how many, the `order`, the `budget`, `audit`, and in `full` why
it was played in full. With `--search-further off`, a stage played in part where no team wins every seed stands under `partial`, not under `stages`, and is reported as
"not found in N of M teams". So the site, the frontier, the ladder and the reruns see a stage without a result, never one without a
winner. A saved result also names its engine (`inputs.engine`; none is the stock engine).
Where a team of a stage played in part is shown (the end of a search, `tools.stage_pngs` also for a result used again, the stage page and
the lists of today on the site), "N of M teams played" stands beside it. The stage page alone also reads `partial`: while the stage has no
other saved search it says how many teams were played and that no team that wins every test battle was found among them.

**On LuaJIT** (`GAMELAB_SIM_ENGINE=luajit`) the stock engine plays again, in processes of its own, every battle behind a row that the result
reports (all seeds of the ranked teams, of the placed ones on their final squares, of their artifacts, of the flips that are printed, and
of the formations in `unconfirmed`) and one in 200 of all others, at least 20 and at least 3 of each kind (teams, placements, flips), drawn with a fixed seed (`tools/confirm.py`). They are drawn from the
battles that were played, and which placements are played ahead depends on the workers, so two runs of one search can confirm another sample. A
rejected placement of a reported team, and a flip that is in the `--json` only, are in the sample alone. One
difference in result, damage or time ends the run, and so does a reported row that no battle stands behind: it names the battle, writes its input to `afk-work/luajit/differences/`, and saves neither
result nor history. `inputs.confirmed` says how many battles were confirmed.

Until then the run's battles lie in `history/unconfirmed/`, which no merge reads. They go to the history only after the replay, so a run that is
interrupted, killed, or whose replay fails or takes too long (300 s, and 30 s for each battle of a worker) leaves none there; the next sweep deletes
the folder of a killed run. A kill while they are moved to the history keeps only a part of the confirmed battles. If the disk is full then, the result is
shown and saved all the same, and the run says how many battles are missing. Only `tools.lineup` searches on LuaJIT, alone, in `tools.stage_pngs` or in
`tools.modes`, whose searches through `lineup.main` are confirmed like any other. Every other command that plays battles (`tools.raid`,
`tools.share_image` and others), and what `tools.modes` plays itself (`check`, `rounds`, its own climb, charm and team searches), refuses it at its
first battle, but for the three that compare engines and store nothing: `tools.opt_bench`, `tools.check_sim` and `scripts/sim_bench.py`. So `tools.stage_pngs` on LuaJIT lists the teams and draws no picture.

**What it finds.** MEASURED (927 stored searches, one pool, no new battle), with the drawn teams: the best team is among the first 200 in 864
(`speed`) and 713 (`simple`), any winner in 908 and 907; among the first 100 in 800 and 619, any winner in 888 and 897.

A stage that both engines searched counts once as history, with the stock engine's search.

Limits: a partial search is no history for later stages, so the history of a line ages while a budget is in use; only audits and
searches played to the end renew it. Going on looks at phase 2 alone: a placement or a record formation that would win is tried only after
the last round. A changed pool has no history. `--battle` runs have no budget. A partial result is used again under its key even when
the store has learned more since.

**Speed of a search, with the same result (SIM-23).** Phase 2 takes over the seeds that phase 1 has played; only a battle with a host error is
played again. The square searches (`search_rounds`) run side by side, none waits for another, and a worker with nothing to do plays the placement
that a search asks for next when nothing improves. So a search plays up to twice the battles of its budget, in less time; the extra ones are in the
history like any other, and which ones they are depends on the workers. MEASURED with `scripts/sim_bench.py search`, base and new by turns, equal
results: all sites 1.13 times faster with 8 workers (3 heroes a team, 5 starts for each of 3 teams; 2 pairs, 1.10 and 1.15), the hero search alone
1.08, the pet search 1.31. With 4 workers and 2 heroes: all sites 1.17 (1.14 and 1.20), the hero search 1.20. What phase 2 takes over, measured alone
with 8 workers: phases 1 and 2 1.17 (1.16 and 1.18) on a pool of 35 teams; it saves `--top` battles a stage, so 20 of 522 on a pool of 462.

**Speed of a search on LuaJIT, the replay included (SIM-23).** MEASURED (one stage, 8 workers, 2 runs of each engine by turns, equal results), whole
command: 1.66 times faster with 126 teams and one placed (5,214 battles, 95 s to 57 s), 1.61 with 2,002 teams and one placed (7,090 battles, 139 s
to 86 s), 1.06 with 462 teams and none placed (502 battles, 12.1 s to 11.4 s). What does not shrink is about the same for each search: 2.1 s
before the first battle (stock 1.7 s), 0.4 s a worker to load translated code in its first battle, and 2.2 to 2.5 s for the replay. The replay starts after the
search, because the search leaves its workers idle for 1 to 3% of the time only.

## Examples from pictures (OPT-53)

Collected lineup pictures (in `WORK/top-lineups`) hold boards of hero portraits and no hero name as text, in an art
style that is not the game's. A script finds the boards and groups equal portraits; each group is then named once.

```sh
.venv/bin/python -m tools.examples template PICTURE --at X,Y --pitch P --out PNG   # once: the logo that marks a board
.venv/bin/python -m tools.examples scan PICTURE... --template PNG --library DIR --out SCAN
.venv/bin/python -m tools.examples reference --out DIR                             # the game's portraits, with ids
.venv/bin/python -m tools.examples apply SCAN --labels A --second B [--resolved R] --out FILE
.venv/bin/python -m tools.examples check FILE
.venv/bin/python -m tools.examples stats FILE [--boards PICTURE]
```

1. `scan` finds each board by a logo in a fixed cell, takes the other cells from the game's squares, and groups the
   portraits. It writes group sheets and one overlay per picture: look at the overlays.
2. Two readers, neither seeing the other's file, name every group. `apply` takes a label they agree on; where they
   differ, the ruling in `--resolved`, else `unknown`.
3. A board becomes a row when it holds five heroes (a second unit counts with its hero), none twice, and nothing
   `unknown` or `mixed`. The others go to `doubtful.json` with a reason and a crop, and are never a start.
4. The climb reads `learn/examples/dream-realm.jsonl` in the main work folder by default, also when it runs on the
   hot-update pack (`--examples-file` names another). It uses the rows of the boss's unit from their newest date.
   `--show` lists up to five.

A row holds only the keys of `gamelab/learn/examples.py`, so no player name can enter. Pictures, sheets, labels and rows
stay in the work folder.

Limits:

- Only full-colour cells are read. Greyed optional squares, swap notes, scores and star ratings are not.
- Some scores in a picture belong to a swapped version of the team, so a score must not be taken as the drawn board's.
- Two reference portraits may look alike. The check is two readers plus a comparison of the output with the pictures.
- An empty cell is told from a portrait by the luminance spread inside its corners, with a narrow margin: 0.1 to 6.9
  empty, 9.3 and more occupied, limit 8.
- A picture whose hex pitch is under 24 px is not read.

## Stellar Ascent (OPT-60)

`python -m tools.raid` reads the season tower (TowerRaid, battle mode 81), counts what the hosted engine does with it,
and searches a team of three with its squares for each floor of the open phase. The rules are in the
[mode brief](#stellar-ascent-mode-brief-opt-60) and in two rows of [rules.md](rules.md) ("Stellar Ascent day, phase and
standard level", "Tower level field effect 91").

```sh
.venv/bin/python -m tools.raid floors                                        # the config as counts; no account
.venv/bin/python -m tools.raid check --raid R                                # the engine facts on every floor; no account
.venv/bin/python -m tools.raid reference CAPTURES                            # own battles of the mode against the host
.venv/bin/python -m tools.raid show CAPTURES --acct NAME [--date D]          # the day's level cut per floor; no battle
.venv/bin/python -m tools.raid search CAPTURES --acct NAME --date D --plan   # the battle counts; no battle
.venv/bin/python -m tools.raid search CAPTURES --acct NAME --date D [--floors A-B] [--screen M] [--link-screen J]
.venv/bin/python -m tools.raid validate CAPTURES --acct NAME --date D --floors A-B --pool IDS [--link-screens J,J]
.venv/bin/python -m tools.raid play CAPTURES --acct NAME --date D --floors A-B --team IDS --slots SQUARES [--slots ...]
.venv/bin/python -m tools.raid report FOLDER --date D
```

Without `--date` the day is the last day of the phase open now: the baseline rises every day, so the last day has the
smallest level cut. `play` plays one team on each `--slots` given (the heroes in `--team` order, then their subordinate
units) on every seed, prints one line each and writes no file: the controlled comparison of one relation.

**The search**, per floor:

1. **Screen.** Every team of three of the pool on `--screen` (12) placements spread over all its placements, one seed.
   A team with the twins has **link classes**: its placements grouped by which of its other units stand on the line
   between the twins, each class split by the twins' ordered pair of squares. The screen also plays `--link-screen` (1)
   placement of every such pair of every class. In phase 3 a twins team has two classes of 56 placements, and the screen
   plays 8 of each (MEASURED, `search --plan`). A team counts by its best placement.
2. **Place.** The `--top` (8) teams on every placement when there are at most `--place-max` (1,000), which holds for
   three units (720 or 990); above that on a spread sample plus every link placement.
3. **Confirm.** The `--final` (8) best entries, at most 2 per team, on every seed (`--seeds`, 5).
4. **Artifact.** The best entry with each other owned artifact of the template's season, on every seed. Another
   artifact replaces the template's only when it is strictly better.

**The twins' cases.** The engine linked the units `lineup.twin_link` names in 192 of 192 battles on this mode's board
(MEASURED, 1 run, one team, one seed). How many heroes can stand between depends on the board. Ordered pairs of squares
with one, two and three squares between on raid 9: 12, 4 and 0 in phase 1; 18, 4 and 0 in phase 2; 8, 0 and 0 in phase 3
(MEASURED, no battle). A solo team has two heroes besides the twins, so three between cannot be built in this mode, and
two between cannot be built in phase 3. The cases of phase 3 are nobody between, each of the two others alone between,
and the best team without the twins. `--plan` counts the classes per floor, and the command stops before any battle when
a class would be missing from the screen or not whole in the place stage. Each searched floor prints, and its file
keeps, every case with its battles and its best entry, and how many of a placed team's placements were played.

**The key** is more wins, then less time summed over the won seeds, then more damage. The game records only the win; the
other two are our tie-breaks (maintainer decision 2026-12-19). The pool is the owned twins, then the best owned heroes up
to `--pool-size` (14); `--pool` names it exactly.

**A floor under a total cut is not searched.** When the pool's least cut is 1 or more, one battle checks that the damage
is 0, before any search; anything else stops the command. A subordinate unit counts in the cut as its hero does.

**Results** go to one file per searched floor in the account's modes folder (`--out-dir` names another). A floor that
has its file is skipped, so a stopped run continues, when the file was made with this run's inputs: account, login,
template, pack, seeds, pool, the sizes, the funnel version and the artifacts. A file that differs or cannot be read
stops the command before any battle and names what differs; `--redo` searches the floor again and replaces the file.
`report` prints one line per floor of the phase and says why a floor has no file.

**Sizes.** A pool of 14 heroes has 364 teams of three, 78 of them with the twins; the default screen of a phase 3 floor
is then 5,616 battles (MEASURED, 1 run of `search --plan`). The place stage is bounded by `--top` and `--place-max`.
`--plan` prints the battles per floor and in all for the given pool and options, and each floor's least cut; run it
before a search. A search prints its rate.

**Restarting a stopped search.** The times of the login and of the stage template (`login_ms`, `template_ms`) are among the
compared inputs. A running search has read both and is not affected by a newer login or template of the account in the
capture folders. A restart takes the newest, and then stops with exit 2 on the floors already saved. So restart with the
same login through `--account-from` and with the same capture folders by name: `streams/*` would take in a newer folder, and
a newer login there wins over the one of `--account-from` (READ IN CODE: `DECIDING` in `tools/raid.py`; `choose` and
`read_account` in `tools/lineup.py`).

**How good the funnel is** (`validate`: every placement of every team of a small pool, 1 run each, 1 seed, 0 host failures):

- Six heroes without the twins, 20 teams of three, two floors, `--top 3`. On the floor where a win exists the funnel finds
  a win at every screen size; its best team ranks 3 of 20 at screens 6, 12 and 24 and 2 of 20 at 48. On the floor where
  none exists it ranks 1 of 20 at 6, 12 and 24 and 2 of 20 at 48. The rule set before the run (the smallest of 12, 24 and
  48 that finds the win and ranks 1 or 2) gives `--screen 48`.
- Four heroes with the twins, 4 teams, one floor, `--top 1`; no win exists, so the ranks are damage ranks of lost battles.
  With 7 link placements per pair of twin squares, which is all of them in phase 3, the funnel's best team ranks 1 of 4 at
  every screen size; with 1 or 2 it ranks first at none. Hence `--link-screen 7`. How well either value finds a win with the
  twins is not measured.

The defaults are still 12 and 1, so give both: `search CAPTURES --acct NAME --date D --screen 48 --link-screen 7`.

Known limits:

- `shortcut:` the screen uses one seed and a sample of placements, so a team whose sample holds no good placement is
  lost: at the default screen of 12 the best of the 20 teams was missed on one floor and found on the other (above; two
  floors, one pool).
- At `--screen 48 --link-screen 7` a twins team is screened on 160 placements in phase 3 and any team of three units on 48
  (MEASURED: `team_lists` on the phase's board, no battle; 28 and 12 at the defaults). A team counts by its best placement,
  so on a floor where no screen battle wins, the twins teams have more chances at the 8 places: a floor reported with no win is
  weaker evidence against teams without the twins. A floor with a win in the screen is not affected, because a win ranks above
  any damage.
- `shortcut:` a team with a subordinate unit has 5,040 placements on 10 squares. A placed twins team is played on all
  its link placements and on 986 of the 4,928 others. In the three twins teams of the four-hero pool (above) the best
  placement with nobody between ranked 1, 2 and 5 of 5,040, and at `--link-screen` 1 and 2 the best placement found for the funnel's
  team ranked 6 of 5,040 (at screen 48 with 1, that team was the one without the twins), so this sample can miss a
  team's best placement.
- Square relations of heroes other than the twins are in place only for placed teams of three units, which play all 720
  placements (990 in phase 2); the screen does not seek them. Nine relations (eight of squares, one of the
  partners' damage kind) were each played satisfied against broken (`play`, MEASURED, 1 run): every battle was lost, so the
  comparisons decide nothing and all nine stay ASSUMED.
- `shortcut:` `show` gives the most any team of the roster can have: its least cut and its highest bonus may need
  different teams. Whether a floor can be damaged at all depends on the cut alone, and that part is exact.
- Solo only: a team of 2 or 3 players needs the partners' heroes, which the player's own login does not hold.
- The site does not show these results yet.

**UNVERIFIED against the server.** No battle of the mode is recorded. One capture of opening the event and playing one
floor settles the standard level the server sends for the day, whether the server's battle data equals ours (rule,
levels, buffs), and whether the host reproduces a battle under field effect 91. A second try on a lost floor in the same
capture shows whether tries are limited. After it, `reference` prints the counts.

## Primal Lord (OPT-59)

`tools.primal` plays the open Primal Lord boss (battle mode 36) with the account's own heroes in the hosted engine, on the
hot-update pack. `tools/primal_starts.py` holds the pure parts: stored entries, pet squares, the expected best of k tries.

```sh
.venv/bin/python -m tools.primal back-test <captures>
.venv/bin/python -m tools.primal back-test <captures> --records                                         # the stored records of the own battles
.venv/bin/python -m tools.primal show <captures> --acct NAME
.venv/bin/python -m tools.primal climb <captures> --acct NAME --start share:K --seeds 3                  # the start only
.venv/bin/python -m tools.primal climb <captures> --acct NAME --start share:K --budget B --seeds 2 \
    --bench-heroes ID,ID,... --order model                                                               # the search
.venv/bin/python -m tools.primal climb <captures> --acct NAME --start FILE --validate 8 --attempts 3     # a finalist
```

- **Input.** The server keeps the boss's HP pool and writes it into each battle; so does the tool ([rules.md](rules.md),
  "Boss HP input (mode 36)"). It plays the account's newest reading. `--pool-share X` or `--hp-left N` plays another.
- **`show`** plays nothing. It prints the open boss and its window, the pool with its source, the free attempts left, the
  account's recorded battles and each stored shared lineup as mapped on the roster.
- **Starts** (`--start`). `own` is the account's newest own battle. `share:K` is the K-th stored shared lineup, best damage
  first, on the squares its player used; a hero the account lacks is replaced by the strongest free hero (a heuristic,
  ASSUMED good). `FILE` is a result file. The lists enter the store with `tools.records harvest`.
- **The pet rule.** The team's camps decide its pet, so a replacement chosen by power alone can change it. When it does, the
  tool takes the strongest replacement that brings the entry's pet back, or prints `pet not kept`. Two squares are
  reserved for the pet and its unit, and no hero moves onto them. After the climb the pet pass tries the other free
  squares. When it adopts one, a round of square moves and a second, last pass follow.
- **Bench** (`--bench-heroes`). Give the heroes of the hero brief: the climb then fields no hero without one.
- **Result.** `WORK/modes/<account>/primal-lord-<boss>-<start>.json`: the team with its pet and squares, damage and
  battle seconds per seed, the mean, best seed and expected best, the start, every scored team, the pool played with its
  source, and the held-out validation. `--start` reads it again, and the site's modes page draws it. A file name the site
  would not serve (a dot before `.json`, for example) stops the command before any battle.

Mode brief:

| Field | What the files say | Source and tag |
|---|---|---|
| 1. Score and rank | The highest damage of one battle. Each battle also pays by its own damage. Tie-break: none readable (ASSUMED) | Rule keys `MegaBoss` and `WzMegaBoss`, item 4; rank boards 18 and 41 (READ IN CONFIG); the reply's best is a maximum, not a sum (MEASURED) |
| 2. Time limit | 90 s. A timeout or a dead team keeps its damage (`RealFail` off) | The result judge and the mode's category (READ IN CODE and CONFIG) |
| 3. Teams | One team of five heroes, one artifact, a camp pet (default rule 11). An expired hire is left out; that an active hire may be fielded is ASSUMED (the client's expiry test looks at the time only) | The group, field and rule rows (READ IN CONFIG); `modes.default_rule` (READ IN CODE) |
| 4. Attempts | 3 free a day from 00:00 UTC, none carried over. Up to 10 more a day can be bought for a district boss; the tool counts free ones only | `ParamCD` rows 61 and 132 (READ IN CONFIG); the free counter in 4 panel replies (MEASURED) |
| 5. Buffs and special rules | The boss gains stacks for the damage it took in this battle; they raise its ATK, armour and resistance. An own unit's damage to another own unit is cut to 1. No mode buff, no standard level. The server cuts the pool daily (how is ASSUMED) | The group's pattern script (READ IN CODE); 4 recorded inputs without buffs (MEASURED); table `MegaBossAutoWeak` (READ IN CONFIG) |
| 6. Which heroes are allowed | Every owned hero: no race, job or hero limit, no field NPC | The field's row and `modes.team_limits` (READ IN CONFIG) |
| 7. Top players | The stored shared lineups of the boss, best damage first: `show` lists them as mapped on the roster, and the `against:` line of a `climb` names the lowest of them beside the result | `primal_starts.share_entries` (READ IN CODE) |
| 8. What our search optimises, and the gap | The mean damage over the seeds; finalists rank by the expected best of 3. Gap: bought attempts and the tie-break | `modes.dream_sum`, `primal_starts.expected_best` (READ IN CODE) |

Limits:

- **Engine parity at high rage stacks is ASSUMED.** Read the numbers of a strong team as a ranking of teams, not as the
  damage the server will record.
- `shortcut:` the climb keys on the mean. An upper statistic over 2 or 3 seeds would chase lucky seeds.
- `shortcut:` the expected best draws with replacement from the played seeds, so it never exceeds the best seed.
- `shortcut:` two squares are reserved even for a team with no pet or a pet without a unit.
- `shortcut:` no round of square moves follows the second pet pass.
- `shortcut:` the attempt count carries nothing over to the next day, which holds while the counter's maximum equals its
  daily refill.
- The pet pass gets only the budget the climb leaves. When that is none, no placement is tried.
- Local moves only, so a team that needs two changes at once can be missed.
