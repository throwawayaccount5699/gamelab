# Design notes

## Ground rules

- Everything runs from **your own copy** of the game and stays on **your machine**. Game files, derived data,
  captures and reports that quote game data are never committed, uploaded or shared ([data-policy.md](data-policy.md)).
- Live servers: allowed since the maintainer decision of 2026-12-06 below (earlier: offline only). FairPlay decryption and certificate-pinning
  are out of scope (the IPA is `cryptid 0`). If something is encrypted, record it below under "Open blockers" and
  stop: the maintainer decides. Exception: the game's asset encryption (see "Imported work").

## Builds and where things are

Unity's standard IL2CPP layouts. These are `ASSUMED` until `tools/inventory.py` confirms them on each build;
replace each cell with what the inventory measured.

| | `.apk` (Android) | `.ipa` (iOS) | `.exe` (Windows) |
|---|---|---|---|
| IL2CPP binary | `lib/arm64-v8a/libil2cpp.so` | `Payload/AFKJourney.app/Frameworks/UnityFramework.framework/UnityFramework`, arm64, **`cryptid 0` (not encrypted)**; main `AFKJourney` also `cryptid 0`. MEASURED (otool -l, 1 run) | `GameAssembly.dll` |
| Metadata | `assets/bin/Data/Managed/Metadata/global-metadata.dat` | `Payload/AFKJourney.app/Data/Managed/Metadata/global-metadata.dat`, magic `0xFAB11BAF`, **version 29**, string table readable. MEASURED (1 run) | `<Name>_Data/il2cpp_data/Metadata/global-metadata.dat` |
| Lua scripts | `split_BinaryAssets.apk!/assets/igame.pkg`, **identical to the IPA's** (sha256 `6a3f934b25c2`; LD-8). On a device the client also has a hot-updated pack in its data folder (LD-12) | Runtime: PUC **Lua 5.4.7** (version string in UnityFramework) behind a **tolua** bridge (`toluaL_ref`, `tolua_addlstring` in metadata). No loose `.lua` files. The scripts are **11,197 Lua 5.4 bytecode chunks in `Data/Raw/igame.pkg`** (143,583,384 bytes; index `igame.pkg.bin`), each Blowfish-encrypted around an LZ4 container; `python -m tools.decode_pkg` writes them to `WORK/igame/` (11,198 entries, 0 failed; MEASURED, 1 run; LD-7). The key is read from `WORK/keys/asset.key`. The 10,871 UnityFS bundles (10,869 packed back to back in the 116 `Data/Raw/aa/iOS/*.lpak` files, plus 2 catalog bundles; engine version blanked to `0.0.0`), 930,985 objects, hold no Lua and no schemas (`tools.scan_bundles`, MEASURED, 1 run; an earlier run read only the first bundle of each file) | |
| Schemas | `<inventory + find_descriptors: C# descriptors in metadata, .pb/.proto in assets>` | Loaded at run time by **lua-protobuf** (`pb` modules in UnityFramework). 0 descriptors in the IPA's 754 files and in the 930,985 objects of its 10,871 bundles; no C# protobuf library. They are `Pb/igame.pbe` inside `igame.pkg`: 214 files, 3,224 messages, 577 top-level enums, extracted to `WORK/protos` by `tools.find_descriptors` after `tools.decode_pkg` (LD-3). The C++ protobuf-lite in UnityFramework is the LIM chat SDK's (`im.v2.*`) | |
| Language text | Downloaded, not in the APK: `files/data/Config/AutoGenConfigBytes/LanguageDb{CN,EN}.bytes` in the app data (unencrypted; key = XXH64 of the Chinese source string; `gamelab.langdb`), plus an older `Config/LanguageDb{CN,EN}.luae` (game container, Lua table keyed by the Chinese text). Copied to `WORK/android/device-files/files-data/` (LD-14) | not in the IPA (LD-14) | |
| Measured | `com.farlightgames.igame.gp` 1.8.22 (10899; Android's numbering of the iOS 1.8.21 release, per the maintainer), split APKs bundled as `afk-game/AFKJourney-1.8.22-android.apks` (sha256 `dec81f8a9db2`), metadata v29, metadata sha256 `f9bfcd58ae0e`, `libil2cpp.so` `1a494ade6871` | Unity 2021.3.48f1, `com.farlightgames.igame.ios` 1.8.21 (2179), metadata v29, metadata sha256 `53bea571c518`, ipa sha256 `2c1d1f464342` | |

Reference build for binary work: **iOS IPA 1.8.21**. Maintainer decision (2026-12-01): the project works on the IPA only;
the APK and EXE are shelved, and LD-8 with them, until the maintainer reopens them. **Changed later on 2026-12-01:**
the APK is reopened for live testing on the maintainer's emulator ([emulator.md](emulator.md)), and LD-8 with it; the
EXE stays shelved. Its binaries are not FairPlay-encrypted (`cryptid 0`; the project did not decrypt them), so it can be read
directly.

**The IPA is a modified build.** `UnityFramework` and `global-metadata.dat` match the hashes above, and every fact about
the game itself comes from them, from `Data/Raw/` or from the game's own scripts.

### SIM-10 device natives

The client runs its hex, map, path and vector helpers for battles as native C++ behind Lua wrappers. The hosted engine
stands in for them in Lua by default; `gamelab/sim/native.py` instead maps the game's own library into a CPU emulator
(unicorn, ARM64) and calls its functions there. `tools.replay_battles --natives device` replays battles with them.

Device mode reads the library `lib/arm64-v8a/libigame.so` from `split_config.arm64_v8a.apk` in memory (never extracted) and
registers the six battle modules through its exported `igame_module_register`. It refuses the IPA's `UnityFramework`, which
is modified. The IPA stays the reference build for everything else, and the Mach-O path stays for
`tools.check_native selfcheck` and the synthetic tests.

Device mode runs only on macOS: the natives call Apple's libm, which other platforms round differently (READ IN CODE
`load_device`). So it does not run on the PC, where the project lives now; losing this check is accepted (maintainer decision
2026-12-31).

## Imported work

The imported notes and tools (in `afk-work/completed-work/`) are earlier work on the same build (the IPA,
`global-metadata.dat` and `UnityFramework` match the hashes above; MEASURED, 1 run). They are read-only input. Their
claims carry the tag `IMPORTED (<file>)` until they are measured again, and then take the usual tags. Comments that
mention "the other group" mean earlier work by this project's own author; it is covered by the same licence.

- **Maintainer decision (2026-12-01), replacing "no key search" (LD-7):** the imported decoded output may be used, and a
  decoder for the game's asset encryption (`.jsone`, `igame.pkg`) may live in `tools/`. The key is read at run time
  from `WORK/keys/`; it is never committed, posted or quoted, and tests use a synthetic key.
- **Maintainer decision (2026-12-01), request encryption (SRV):** the key and mode of the client's request
  encryption (`encrypt.aes_encode` in `UnityFramework`) may be read from the binary, so the offline server can
  decrypt requests on loopback. Same rules as the asset key: kept in `WORK/keys/`, read at run time, never
  committed, posted or quoted; tests use a synthetic key. Tracked as LD-9.
- **Maintainer decision (2026-12-01), startup pipeline (SRV, LD-11):** the offline server may answer the client's
  startup pipeline: the publisher calls and downloads the client makes before it opens the gate connection
  (`ed.VersionControlStep`: mystical code, SDK login, server list...). Scope as recorded: over **plain HTTP** to the
  addresses the emulator's network redirects to the offline server, on loopback or `--lan` only, never forwarding
  to the official services. Answering the HTTPS entries would mean the emulator trusting a certificate of ours,
  which the protection scope leaves out (AGENTS.md, hard rules): not covered by this decision; record and stop if
  a step needs it. Content that comes from an own-session capture stays in `WORK/`, never committed.
- **Maintainer decision (2026-12-01), replies and automation (SRV-8, given in session):** (1) the offline server
  may answer requests that have no handler with the official server's reply from the maintainer's own captures
  (`gamelab/server/replay.py`, built from `WORK/captures` at run time, never committed; hand-written handlers
  take precedence). (2) adb input to the maintainer's own client on the emulator may run while it talks to the
  official servers, to automate warm starts and test runs (`tools.emu launch --online`, `tap`, `swipe`, `key`).
  Still forbidden then: sending, crafting or replaying messages to the official servers, and simulator-driven live PvP
  (lifted by the decision of 2026-12-06 below).
- **Maintainer decision (2026-12-02), automated play online (SRV-15, given in session):** any AdbAutoPlayer command,
  Arena and Supreme Arena included, may drive the maintainer's own client on the emulator while it talks to the
  official servers, so that captures record the server's replies (for the replay store, SRV-8) and battles (SIM-2):
  `tools.capture_run <name> <command>...`, which runs `tools.autoplay <command> --online` inside `tools.emu capture`.
  The traffic is the client's own, driven by taps; the rest of decision (2) above stands.
- **Maintainer decision (2026-12-04), records screens (OPT-23, given in session):** adb taps may open the battle
  records screen of a stage on the maintainer's own client while it talks to the official servers and a capture
  records, so that captures hold the stage records the client asks for (`btrecord`, for the optimizer's history
  store). The requests are the client's own, driven by taps, with a
  pause between taps and a cap per run; the rest of decision (2) above stands.
- **Maintainer decision (2026-12-06), live servers (given in session):** the "offline only" rule is lifted.
  Tools may send requests to the official servers as the maintainer's own account, for example to fetch stage
  records directly instead of tapping the records screen (OPT-30, which supersedes OPT-23). Requests are built
  with the client's own code path from the game files: the Lua send order, `network.sign` (LD-10) and the AES
  layer (LD-9), with the keys read from `WORK/keys/` at run time and never committed.
- **Where things go:** decoded scripts, config tables, schemas and dumps stay in the work folder. Facts move into
  `docs/` in our own words, and code moves into `gamelab/` and `tools/` once it carries no key and no game data.

## Order of work

1. **Inventory** the IPA (`python -m tools.inventory ../afk-game/<game>.ipa`: name it, since the bare command
   inventories every build in `afk-game/`). Record metadata versions, where Lua lives and in what
   form (LD-7), and whether any binary is encrypted. Comparing builds (LD-8):
   `python -m tools.inventory ../afk-game/<apk>.apks`.
   Then `python -m tools.scan_bundles` looks inside the Unity bundles for Lua and schema TextAssets (LD-7, LD-3),
   and `python -m tools.decode_pkg` decodes the script pack and `.jsone` configs into `WORK/igame/` (needs the key
   in `WORK/keys/asset.key`).
   `python -m tools.mix_pkg` builds a pack that is one decoded pack with named entries from another (SIM-11: a record is
   replayed on the scripts of its battle-server version; the result lives in `WORK/packs/`).
   `python -m tools.replay_all` replays every recorded battle on its version's pack (the mapping is `gamelab/packs.py`, SIM-13).
   `python -m tools.record_deep all` does the same for the stored records and compares every number of the output (SIM-19).
2. **Schemas** (`python -m tools.find_descriptors`), plus your own Il2CppDumper or
   Cpp2IL run into `WORK/il2cpp/` for class names, message ID tables and the network layer (LD-2, LD-3).
3. **Transport** (LD-4): capture one session (your own traffic, on your own device), find the frame header with
   `tools/decode_frames.py`, and record it in [protocol/transport.md](protocol/transport.md). An iPhone capture over
   USB is split per connection by `python -m tools.pcap_streams <capture>` and read with
   `python -m tools.decode_frames <stream> --game` (flag, AES with the LD-9 key, signature, zlib, catalog IDs).
   Maintainer decision 2026-12-01: passive captures of the maintainer's own session are allowed (they were
   shelved before); they stay in `WORK/captures/` and only counts and flags are quoted.
4. **Catalog**: fill [protocol/messages.md](protocol/messages.md) from IDs, schemas and captures (PROTO items).
   - `python -m tools.capture_coverage` (PROTO-8): decodes every capture in `WORK/captures/streams`, `WORK/records/sessions` and `WORK/modes/state` under the schemas with
     the strict detector (`gamelab/strict.py`), counts frames by channel, compares the IDs with the catalog, and with
     `--update --as-of DATE` writes the statuses and `decoded:` markers into `docs/protocol/messages.md`. It is the
     only writer of those cells; `scripts/pr_gate.py` prints its summary.
   - `python -m tools.scrape ledger [--batch NAME] [--names]` (OPT-77): gives every request the client can send one class
     (`read-only`, `changes`, `never`, `no data`, `unclear`, `not classified`) from the reviewed rows of
     `gamelab/client/screens.py` and of the review batches in `gamelab/client/readings/`, prints the counts and the size of each
     batch, and exits 1 while a request is unexplained. Offline; the full list goes to `WORK/snapshot/`.
   - `python -m tools.scrape plan --acct NAME`, `run --acct NAME (--live | --to 127.0.0.1:PORT)`, `where --acct NAME
     MODULE.ACTION` (OPT-77): one login that sends every request whose row is read-only by the client's code, with each argument
     the config, the login or an earlier reply gives (`gamelab/client/scrape.py`), what is open today first. It stops as
     `tools.snapshot run` does and never logs in again by itself; the same command goes on where a stopped run ended.
     An answer with an error does not stop later runs at the same request. A wrong argument costs only that request (the third in
     a row ends the run), and later runs leave it out. A code that nobody has read ends the run, and later runs leave that request
     out. A fault of the server ends the run too; that request is asked once more, and is left out after the second time. A code
     about the session, a ban or the rate ends every run and holds nothing. `plan` and the last line name what is left out (`held`);
     the docstring of `tools/scrape.py` says when a hold ends.
     `WORK/snapshot/NAME/scrape.db` (`gamelab/client/ledger.py`) says what is on disk already. A reply that changes the account,
     or a push that does while a request is open or that removes a mark, ends the run (exit 16), and that request is sent no more,
     on any account, until `tools.scrape lift MODULE.ACTION --reason TEXT` after its row was read again.
   - `python -m tools.scrape evidence [--names]` (OPT-77): the handler of a request shows what the client does, not what the
     server does. This holds `gamelab/client/readings/replies.py` against every stored reply: no state override, and the marks
     the server deletes by itself (`RedDotFlag.FlagDelType` 2) left alone by replies that came while they were set; it prints
     how many replies each request has. Limits: a mark is matched to its panel by name, a clean reply proves little when the
     mark was not set, and an override shows only what the server reports. `tools.scrape` and `tools.snapshot` send by this
     one definition: what is not shown is sent only with `--with-few`, `--with-marks` or `--with-unseen`: the server may pay
     out or clear something with those replies, that is not known. Run it after every pack update and every live run.
   - `python -m tools.catalog_doc` (PROTO-8): parses the catalog table (no game files), prints the totals and exits 1
     when the Totals paragraph disagrees with the table; `--fix-totals --as-of DATE` rewrites the paragraph.
   - `python -m tools.battle_catalog` (PROTO-11): `actions` lists the C->S, S->C and push actions whose payload reaches a
     battle type, with a role read off the types (`204` on the hot-update 1463096 schemas); `measured` counts every
     `msg.BtData` in the official gate streams by module, action and mode; `tables` lists the config columns that hold
     `BattleGroup` ids with their modes, in the hosted runtime; `rows` writes the table of
     [protocol/battles.md](protocol/battles.md) and `check` checks that doc against itself and, with `--protos`,
     against the schemas (`97 of 97` rows). `rows` also writes its counts to `catalog/battle-seen.tsv` in
     the work folder; the other commands write only to stdout.
   - `python -m tools.plain_streams` (PROTO-9): attributes the plain `http` and `other` streams of the same captures
     to the chat SDK, the publisher's startup call or the Android Java stack, prints counts by label and port
     (`35 of 35 plain streams attributed`), exits 1 when a stream is unattributed. It writes nothing and is not in the
     gate. Rules and evidence: [protocol/transport.md](protocol/transport.md), "Traffic that is not the game protocol".
5. **Server**: implement messages in the order the client sends them, up to the features in scope (SRV items).
6. **Simulator**: find the battle code (LD-1), the RNG (LD-5) and the number type (LD-6); write the rules; validate
   them against recorded battles (SIM items). `python -m tools.check_hits` checks
   the ported hit formulas (`gamelab/sim/rules_hit.py`) call by call against the game's own engine run headless.
   Since that host exists, it is the simulator; port further only for a named need (AGENTS.md, "Read the game
   before you record it").
   `python -m tools.opt_bench` measures the formation search (`tools.optimize`) and `tools.lineup`'s ranking against
   exhaustive search on fixed benchmark cases, exhaustive battles cached in `WORK/opt-bench/` (OPT-9).
   `python -m tools.share_image` draws a team on a stage the way the game's formation screen does
   (`tools.formation_card`), with the art `python -m tools.hero_art` decodes into `WORK/art/`: the device's
   downloaded `data/ui/icon/` files (an LZ4 + ASTC container) and the APK's `Common` sprite atlas (OPT-14).
   OPT-56: the picture is design A (`tools.share_card`, pieces in `tools.card_parts`, rules in `tools.card_rules`, config
   tables in `tools.card_tables`; none is in `stage_pngs.CODE_FILES`), `python -m tools.hero_art frames` writes the card geometry
   and tier frames to `WORK/art/card_frames.json`, `python -m tools.redraw_cards` redraws the saved pictures from what is
   stored with no battle (backups in `share-old/`), and `python -m tools.share_card sample` draws the charm cases; see
   [sim/optimizer.md](sim/optimizer.md#share-picture-opt-56).
   `python -m tools.stage_pngs <stage> [...]` (OPT-15) is the one command from a stage ID to a PNG of every winning
   team: it runs `tools.lineup` (saved to `WORK/lineup/<stage>-<key>.json`, not rerun while the key, a hash of the
   options, the day's buff, the template and the pack, is unchanged) and draws each winner with `tools.share_image`
   into `WORK/share/<stage>/`. `tools.phase_buff` gives the daily Apex buff for a date (`--buff-date` of all three).
   `python -m tools.records` (OPT-22) harvests the server's stage records (1019/1, 1019/3) from the captures into the history store, replays them (`check`) and plays their formations with this account's heroes (`transfer`); see [optimizer.md](sim/optimizer.md#server-records-opt-22).
   `gamelab/client/` and `tools/fetch_records.py` (OPT-30) run the game's own Lua network layer in the hosted runtime and fetch stage records from the server (`plan`, `run`, `check`); see [protocol/transport.md](protocol/transport.md#sending-as-the-client) and [sim/optimizer.md](sim/optimizer.md#record-formations-as-candidates-opt-26).
   `python -m tools.modes` (OPT-32) plays the game modes through `tools.lineup`: `check <capture folders>` rebuilds every own
   Dream Realm, Dura's Trials and Legend Trial battle from its capture's template and login and compares it with
   the server's result and damage; `fetch plan|run --panel dream-realm|legend-trial|dura|charms` opens the mode panels through the
   client's own path (plan sends nothing); `dream-realm <captures> --date D [--account-from none] [--boss-group G --level L] -- <lineup options>`
   resolves the day's boss (group, level and std level as the client picks them) and searches teams for the most damage, then
   prints the best found per seed against the best recorded own battle of that boss; `dura <captures> [--date D --tower T
   --from-floor A --to-floor B] -- <lineup options>` finds, per open floor of the day's tower (cap from IdolTowerPeriod), a team
   that wins; `legend-trial <captures> [--date D --tower TYPE --from-floor A --to-floor B] -- <lineup options>` (OPT-35) does the same for
   the open Legend Trial towers (floors, unlock phase and race limit read from TowerFloor/BattlePrLimit; pool filtered by `Unit.UnitRace`). Results go to `WORK/modes/`.
   `python -m tools.starts` (WEB-14) derives on which squares, with which pets and artifact, a mode result saved without them
   was played, with `tools.lineup`'s own template code and no battle, and proves it against the stored battles, the PC's run
   logs and the results that say it themselves (exit 1 when one differs), and counts the teams by what they were held against.
   A file of another shape is named and skipped. It writes `WORK/web/mode_starts.json`.
   `python -m tools.raid` (OPT-60) is the adapter of Stellar Ascent (TowerRaid, mode 81), beside `tools.modes`: `floors` counts
   what the config holds, `check --raid R` counts the engine facts on every floor with plain heroes, `reference <captures>`
   compares own battles of the mode with the host, `show <captures> --acct NAME` prints the day's level cut per floor, `search`
   finds a team of three and its squares per floor (`--plan` plays nothing), `validate` measures the search against every
   placement of a small pool, `play --team IDS --slots SQUARES` plays one team on given squares (a controlled comparison;
   it writes no file), and `report FOLDER --date D` prints one line per floor from the result files. Every result is
   UNVERIFIED: no battle of the mode is recorded. See [sim/optimizer.md](sim/optimizer.md#stellar-ascent-opt-60).
   `python -m tools.arena` (OPT-42) rebuilds a local-arena battle from the opponent list the client was shown: `check [DIR ...]` counts how many of the captured challenges the builders reproduce (BtData, opponent team, own player and team, replay); `play [DIR ...] [--account-from DIR] [--list newest|all] [--seeds K]` plays each distinct list entry against the saved attack formation through the hosted engine (both placements of a hero on two squares); `fetch plan|run [--what oppos history]` reads the open challenge and the arena history through `ArenaSession`, which sends only `openPanel`, `queryOppo`, `queryHis` and `queryBtRecord` (never `refreshOppo`, which spends a ticket); `--live` is the maintainer's to order. `census [DIR ...] --acct NAME` (OPT-48) counts how the captured arena messages follow the score and ticket rules and plays nothing; `advise DIR --acct NAME` prints which opponent of the newest list is worth the most expected points, and `advise --backtest` checks that advice against the recorded battles. Sessions and results go to `<main work>/arena/`. See [sim/optimizer.md](sim/optimizer.md#arena-opponents-opt-42) and [Arena advice](sim/optimizer.md#arena-advice-opt-48).
   `python -m tools.nearby` (OPT-44) finds a winner for a stage from the nearest winners (lower or higher, lower first on a tie) of its line: `plan STAGE...` prints the sources and the 21- and 126-team rungs and starts nothing; `run STAGE... [--fallback full|none] [common options] [-- fallback options]` plays each rung as `tools.stage_pngs <stage> --pool <heroes> --place 0` and falls back to the plain command; `backtest` counts, over the history store opened read-only, how often the pool holds a winner. It changes no existing file. See [sim/optimizer.md](sim/optimizer.md#nearby-winners-first-opt-44).
   `python -m tools.ladder` (OPT-66) plays the stored record formations of the stages ahead with the account's newest login and says how far copying climbs: `plan` prints the stages in scope and the battles a run would play and starts nothing; `run` (`--ahead N`, default 30, `--all`, `--lines`, `--stage`, `--rerun`) plays every formation that fits on 3 seeds, one stage a worker task, and writes `<main work>/ladder/<acct>/stages/<Stage ID>.json` (`--out-dir` for another folder), skipping stages whose file is fresh; `report` (`--verbose`) prints the reach of each line from those files; `check` compares the pooled play with `tools.records transfer`. The pick in a file is what `tools.played --want` reads. See [sim/optimizer.md](sim/optimizer.md#record-ladder-opt-66).
   `python -m tools.synergy measure` (WEB-3) reads the history store read-only and prints, from the complete searches in it, how many hero uplift and pair synergy intervals exclude zero and a back-test of three team rankings (uplift, uplift and pairs, teams that won most); it plays no battle and prints counts only (hero ids with `--verbose` or in `--json`, in the work folder). See [sim/optimizer.md](sim/optimizer.md#hero-uplift-and-pair-synergy-web-3).
   `python -m tools.winprob` (OPT-46) estimates the win probability of each saved winner on seeds the search did not use, with an exact interval and the expected attempts: `starts` checks that the host on each captured start's own seed gives what followed; the default command anchors each team's stored battle, plays `--seeds` fresh seeds (`--workers`, `--plan`, `--partial`, `--server-seeds`) and writes `WORK/winprob/<file>.json`, report-only (nothing in `WORK/lineup`, `WORK/share` or the store); see [optimizer.md](sim/optimizer.md#win-probability-of-a-saved-winner-opt-46). `python -m tools.verdict` (SIM-21) does what `starts` does for every module that sends a start, each start on the pack of its version: `list` counts the captured starts and what followed them, `levels` their influence levels (LD-15), and `check` compares the engine's results, played on the PC (`check --play`) and read from the run's log (`check --run NAME`).
   `python -m tools.frontier` (OPT-45) ranks account-wide upgrades by whether they flip the first blockers of the stage lines in progress: `report` counts the blockers and how stale the saved verdicts are, `levers` and `check` test the lever catalog (`tools/levers.py`) against the config and the logins, `rank` and `cheapest` (`--plan` prints the size, `--show` the stored pairs) play a fixed list of saved formations and write only the `frontier/` folder of the hot-update work folder; see [optimizer.md](sim/optimizer.md#frontier-and-account-wide-what-ifs-opt-45).
   `python -m tools.upgrades` (OPT-69) says what to spend the season's upgrade materials on: `ledger` (held, earned, left, the next row that pays), `check` (does the config explain every material, claim and login pair), `plan` (what is safe to buy now, what is undecided, held or blocked; the file is checked by `gamelab/upgrade_verify.py`), `value` (reads the battles of `tools.frontier rank --lever` into `valued.json`; `--plan` prints their size and the PC command) and `all` (ledger, check, record counts, plan). It plays no battle, sends nothing and writes only the `upgrades/` folder of the hot-update work folder; see [optimizer.md](sim/optimizer.md#upgrade-planner-opt-69).
   `python -m tools.upgrade_records` (OPT-69) counts which pets and season artifacts the stored record teams and our own teams field, and at which levels, per mode; `--json PATH` writes the counts that `tools.upgrades plan` reads as `popular.json`. Counts only, no battle.
   `tools/run_cost.py` (OPT-28) is what `tools.lineup` and `tools.stage_pngs` use to size a run: battle counts and a time estimate from the options (`--plan`, `--fit`), the default worker count, progress lines, sleep detection and the keep-awake hold; see [optimizer.md](sim/optimizer.md#run-size-and-cost-opt-28).
   Every battle `tools.lineup`, `tools.stage_pngs` and the `tools.share_image` command line (OPT-24) play is logged
   to the battle history store (OPT-21, [optimizer.md](sim/optimizer.md#battle-history-opt-21)); the store has no cap
   (maintainer decision 2026-12-04).
   `python -m tools.mode_smoke` (SIM-15) asks, per single-field battle mode, whether the hosted engine plays a fight (own waves, else a team opponent) and names the cause for every group that does not: `--per-mode N`, `--all`, `--mode M`, `--seed S`, `--no-pending`, `--json PATH`; the rule is the "Battle modes in the host" row of [sim/rules.md](sim/rules.md).
   `python -m tools.multi_field` (SIM-16) builds a multi-field group's rounds from the config (one team per round: `fields`, `rounds`, `message`) and checks the rule against every recorded battle of the loaded pack; `tools.mode_smoke --fields multi` plays those groups; the rule is the "Multi-field battles" row of [sim/rules.md](sim/rules.md).
   `python -m tools.check_subs --acct NAME --stage S` (OPT-58) plays each roster hero that has a `Unit.SubordinateID` with every subordinate unit on a square of its own and counts the units the engine puts on the squares the request gave; counts only, no uid.
   `python -m tools.check_stage` (SRV-16) checks the offline server's campaign-battle builders against the captures: start replies, rebuilt input rounds and end exchanges, counts only (docs/server/README.md "Campaign battle").
   `python -m tools.mystical check [FILE]` (SRV-3) tests the client's startup file before the client sees it: container decodes, header digest equals XXH64 of the payload, payload compiles as Lua (never run); counts and yes/no only, exit 0 only when 3 of 3. A pass shows a valid container holding Lua, not that the file is the startup file. `python -m tools.mystical fetch` (SRV-3, route A, maintainer-approved 2026-12-18) obtains the file with exactly one plain-HTTP GET to the single `http://` entry of `cdn_list` in `Game.json`, the head built as the client's own (path from `startup.code_path`, `?v=floor(now/900)?t=<ms>`, Host, `Accept: */*`, `Accept-Encoding: deflate, gzip`; equal to 7 of 7 captured heads). It needs `--yes-live` (`--dry-run` prints the request with the host masked and sends nothing), never retries or follows a redirect, refuses to replace an existing file without `--force`, and installs the file in `WORK/mystical/` only when `check` is 3 of 3 (otherwise it keeps `mystical.codee.rejected`). The host is read from the client's config at run time and is never printed or committed. `python -m tools.srv_run --cold` is the unattended cold start against the offline server (docs/server/README.md "Cold start").

## External tools

Programs outside Python that the work uses. They are never committed. Agents ask the user before installing one
(AGENTS.md, section 3) and add a row once it has been used.

The project lives on the PC (Ubuntu under WSL), whose tools `scripts/setup_linux.sh` installs ("On Linux", below the table).

**On a Mac they live on the tools drive** (ENV-1, 2026-12-04). Its tools folder (`GAMELAB_TOOLS_DIR`, else the link `~/.local/gamelab-tools`) holds
self-contained arm64 builds, none linked against Homebrew (`otool -L` shows system libraries only):

| Path in the tools folder | What | Linked from |
|---|---|---|
| `node-v22.23.4-darwin-arm64/` | official nodejs.org tarball build (`process.release.sourceUrl`) | `~/.local/node`, `~/.local/bin/{node,npm,npx}` |
| `java/jdk-25.0.5.1.jdk/` | Oracle's `jdk-25.0.5.1`, the whole bundle (`Contents/Home` is `JAVA_HOME`) | `~/Library/Java/JavaVirtualMachines/` (so `/usr/libexec/java_home` finds it) |
| `ghidra/ghidra_12.1.4_PUBLIC/`, `ghidra/ghidra_12.2_PUBLIC/` | the release folders as they were: 12.1.4, which REA runs, with its self-built macOS decompiler; 12.2, which opens the imported analysed project | `~/ghidra` |
| `bin/gh`, `bin/cpp2il` | release binaries (cpp2il ad-hoc signed) | `~/.local/bin/` |
| `npm-cache/` | npm cache (`npm_config_cache`) holding `rea-agents@6.8.0`, so `npx` starts REA offline | set by `scripts/rea_mcp.sh` |
| none: `hosting/wrangler/` in the repository | Cloudflare's deploy tool, `wrangler` 4.177.0 with a lockfile, installed by `npm ci --ignore-scripts --prefix hosting/wrangler` (WEB-15) | started by `gamelab/web/publish.py` |
| `claude-memory/` | Claude Code's memory for a main checkout (worktrees keep theirs per Mac) | `~/.claude/projects/<the checkout's path, every character but letters and digits as ->/memory` |

**On Linux** (x86-64, WSL2 too) `sh scripts/setup_linux.sh` fills `~/.local/gamelab-tools` itself, with no sudo and no change to a
shell profile: `ghidra/ghidra_12.1.4_PUBLIC/` (for REA), `ghidra/ghidra_12.2_PUBLIC/` (for the imported project),
`java/jdk-25.0.5.1+2/` (Eclipse Temurin), `gh/gh_2.108.0_linux_amd64/` and `platform-tools/` (adb 37.0.3). Each version's sha256 and its source stand in the script; Google gives none for
platform-tools, only a SHA-1. It fetches 1306 MB, once; `--print` shows what is missing and changes nothing. Node is not among them: `scripts/rea_mcp.sh`
takes the one on `PATH`, which must be `^22.23.4 || ^24.22.1 || >=26.12.1` (`engines` of rea-agents 6.8.0) and not that of Windows.

**On a Mac** `sh scripts/setup_machine.sh TOOLS_DIR` makes the links (once per Mac, safe to run again; a real file in a link's place is
renamed `<name>.local-backup-<timestamp>`, never deleted; `--print` shows them and changes nothing). TOOLS_DIR may be
left out when `GAMELAB_TOOLS_DIR` or the link `~/.local/gamelab-tools`, which it also makes, names the folder. It links
MuMuPlayer and AdbAutoPlayer into `~/Applications` from `GAMELAB_APPS_DIR`, else from `Applications` beside the tools
folder (a real app there is kept), runs the MuMuPlayer and AdbAutoPlayer data linker if
needed (it copies a Mac's emulator data onto the drive's `Applications/Portable Data` when the drive has none),
`uv sync` (needs the network once per Mac: Python 3.12 and the wheels go to uv's cache in `$HOME`, and `.venv` is
rebuilt when the Mac's username differs) and `git config core.hooksPath .githooks`, then lists what is left by
hand: `gh auth login`, `gh auth setup-git`, the `gamelab-ship` keychain (no longer needed: nothing is published from the Mac
any more, see below), restart Claude Code. No credential is on the drive (`gh` keeps its
login in the Mac's keychain).

**The tokens that publish** belong on the PC: nothing is signed or published from the Mac any more (maintainer decision
2026-12-31). There are two, each a fine-grained one with an entry of its own:

- for the public repository only, with write access to contents, pull requests and workflows; its login is in
  `WORK/keys/publish.login`;
- for `scripts/ship.py private`, for the private repository only, with write access to contents and workflows, of the login
  that owns it. Write that login to `WORK/keys/private.login`. The checkout needs the remote, with one address, the plain
  `https` one that GitHub shows for cloning (no login or token in it, not ssh):

```sh
git remote add private ADDRESS
```

The command also needs `WORK/keys/publish.login`, the login that owns the public repository, and `origin` must be the plain
`https` address of a repository of that login.

Each of the two tokens is in `~/.config/gamelab-ship/LOGIN.token`, encrypted
(scrypt, AES-256-GCM) under a passphrase that the maintainer types at the terminal for each use; nothing remembers it. Once per
machine and login, `put` asks for the passphrase twice and then for the token, and `check` asks GitHub whose it is:

```sh
.venv/bin/python scripts/vault.py put LOGIN
.venv/bin/python scripts/vault.py check LOGIN
```

The hosted deploy has a third one, stored with `put cloudflare`; `check` is not for it and refuses that name.

The passphrase has at least 16 characters, 8 of them different, because whoever copies the file can guess at it without end:
take five or more random words. The store protects a
token at rest. It does not stop a program that runs as the same user while the token is in use, or one that changes the scripts.

On macOS the scripts read the same two from a keychain instead. It was made once per Mac, with a password of its own. It locks
after five minutes and on sleep, and `-T ""` makes macOS ask at every read (answer Allow, not Always Allow). `read` waits for the
token and does not show it. Run the lines one at a time: pasted whole, a line can be taken as the password or as the token. The
second login needs the `K=`, `read` and `printf` lines again.

```sh
K="$HOME/Library/Keychains/gamelab-ship.keychain-db"
security create-keychain "$K" && security set-keychain-settings -l -u -t 300 "$K"
read -rs T
printf 'add-generic-password -a LOGIN -s gamelab-ship -T "" -w %s "%s"\n' "$T" "$K" | security -i; unset T
```

On both systems, while git or `gh` has the token, `scripts/publish.py` lets it follow no setting of the user: not `~/.gitconfig`,
not the settings of `gh`, and only the hooks of the project. A proxy that only `~/.gitconfig` names is not used either: name it
in the variable `https_proxy`. A setting in the checkout itself that is not in the list `ALLOWED` there stops the push by name.

| Tool | Used for | Version used | Install | Output goes to |
|---|---|---|---|---|
| Python | everything | 3.11+ (3.12.16 used; 3.11.18 for the gate's second compile) | `uv sync` installs the version in `.python-version` if missing (AGENTS.md, section 3); `scripts/setup_machine.sh` adds 3.11 with `uv python install 3.11` for `scripts/pr_gate.py` | |
| `uv` | builds `.venv` from `pyproject.toml` and `uv.lock` (`uv sync`), and the Python it needs; CI pins the same version | 0.13.10 | release tarball into `~/.local/bin` | |
| `gh` | pull requests; `scripts/session_start.py` | 2.106.0 | release binary in the tools folder's `bin/`, linked into `~/.local/bin`; `gh auth login` and `gh auth setup-git` per Mac | |
| Chrome or `chrome-headless-shell`, and Node | `scripts/web_look.py`: what a page looks like in a browser (policy violations, side scroll, small targets and texts, covered table heads) | chrome-headless-shell 159.0.8154.112 (linux64), Node 22.23.4 | already on the PC; `GAMELAB_CHROME` names the file, and `LD_LIBRARY_PATH` its libraries where the system lacks them. Without it the browser cases of the tests skip | its lines only; the browser's profile is temporary |
| UnityPy (pip, pinned) | `tools.scan_bundles`: TextAssets inside Unity bundles, and descriptors in any bundle object (LD-3, LD-7); `tools.hero_art`: atlas sprites (OPT-14). texture2ddecoder (1.0.6, pinned in `pyproject.toml`) decodes the device's ASTC icons there | 1.25.4 | `pyproject.toml` | `afk-work/bundles/` |
| cryptography, lz4 (pip, pinned) | `gamelab/pkg.py`: Blowfish and LZ4 blocks of the game's asset container (LD-7) | 50.0.2, 4.4.5 | `pyproject.toml` | `afk-work/igame/` |
| macOS `unzip`, `otool`/`nm`/`c++filt` (Xcode CLT), `ar`/`tar`, `strings` | IPA listing, Mach-O `cryptid`, exported native symbols (LD-1, LD-2, LD-7) | macOS 27.2 stock | built in | `afk-work/ios-ipa/` |
| Cpp2IL | class and method names from the IL2CPP binary + metadata (LD-1, LD-2) | 2022.1.0-pre-release.21 (OSX-ARM64) | release binary in the tools folder's `bin/`, linked into `~/.local/bin`; on macOS it is killed at launch until ad-hoc signed (`codesign -s - -f`). Run: `--force-binary-path <UnityFramework> --force-metadata-path <global-metadata.dat> --force-unity-version 2021.3.48f1 --output-as diffable-cs`; add `--use-processor attributeinjector` for method addresses (LD-4) | `afk-work/il2cpp/` |
| Il2CppDumper | `dump.cs` with method RVAs, `script.json` (every method address, string-literal slots), `stringliteral.json`, `il2cpp.h` struct layouts (LD-1, LD-2) | 6.7.46 on .NET 6.0.36 (imported, run on iOS 1.8.21) | maintainer-supplied | `afk-work/il2cpp/il2cpp_dump/` |
| Ghidra | the imported analysed project of `UnityFramework` (601,467 functions, named from Il2CppDumper's method addresses) | 12.2 (`ghidra_12.2_PUBLIC_20261016`, zip SHA-256 `2c2cd776…a7be67` as published), JDK 25, for that project; 12.1.4 (`ghidra_12.1.4_PUBLIC_20260921`, zip SHA-256 `ddac49f9…d2d4db` as published) for REA | official release zip, unpacked in the tools folder's `ghidra/` | `ghidra_project/` in the imported project folder |
| unluac | translates the game's Lua 5.4 bytecode to readable Lua (the imported `lua_source/`) | jar sha256 `98be0fa84ac7` (no version in its manifest) | imported copy | `tools/` in the imported project folder |
| REA (MCP server) | `inspect_il2cpp_metadata` with the binary: types, methods and method addresses as an evidence bundle; `inspect_analysis_view` to query it (LD-2) | as connected to the session, provider version not recorded | MCP server `rea` in Claude Code; the default route for binary questions (AGENTS.md section 5). Ghidra-backed queries need the settings in [REA with Ghidra](#rea-with-ghidra). CLI for one-off commands only: `npx -y rea-agents@6.8.0 <command> --json` | `afk-work/rea/` |
| `llvm-objdump` (Xcode) | method bodies in `UnityFramework`'s separate `il2cpp` code section, which `otool -tV` (only `__text`) skips (LD-1, LD-4, LD-5); its output feeds `tools.il2cpp_xref` (which methods load a string literal) | Xcode stock | `xcrun llvm-objdump -d --no-show-raw-insn --section=il2cpp` (about 20M lines, 50 s) | scratch, not kept |
| `rvictl` + `tcpdump` | passive capture of your own iPhone's traffic over USB (LD-4): `rvictl -s <UDID>` adds `rvi0`, then `sudo tcpdump -i rvi0 -s 0 -U -w <WORK>/captures/<name>.pcap 'tcp port 10000 or tcp port 80'`. The file is a classic pcap header followed by pcapng blocks, which `tools.pcap_streams` reads | tcpdump 4.99.1 (Apple 161), macOS 27.2.1 stock; device UDID from `xcrun devicectl list devices` | built in; tcpdump needs root | `afk-work/captures/` |
| LDPlayer (Windows) + its bundled `adb`, in-VM `tcpdump` 4.99.3 and `iptables` 1.8.7 | Android client for live testing: passive own-session captures; no offline mode. Before it MuMuPlayer Pro 1.4.11 on a Mac: offline runs against the server, pulling the APK (LD-11, LD-12, SRV-2) | v14.0.41.1, Android 14 x86_64 VM, root | installed on the PC's Windows side; setup in [emulator.md](emulator.md) | `afk-game/` (APK), `afk-work/android/`, `afk-work/captures/` |
| `<Wireshark>` | your own traffic captures (LD-4) | `<version>` | `<how>` | `afk-work/captures/` |

### REA with Ghidra

REA drives our own **Ghidra 12.1.4** (`ghidra/ghidra_12.1.4_PUBLIC` in the tools folder, JDK 25) headless for decompilation, xrefs,
callers and data types. REA 6.8.0 runs Ghidra 12.1.x only: READ IN CODE (rea-agents 6.8.0
`dist/ghidra/GhidraReleasePolicy.js`, `SUPPORTED_GHIDRA_VERSION = "12.1.4"`, other 12.1 builds "compatible",
anything else "unsupported"). Ghidra 12.2 stays installed beside it for the imported project, which 12.1.4
cannot open ("created with a newer version of Ghidra", MEASURED 1 run on a copy).

Only the `reverser` agent has REA: `.claude/agents/reverser.md` starts it through `scripts/rea_mcp.sh`, which sets the settings below for the
machine it runs on (`scripts/rea_mcp.sh --print-env` shows them; any already set in the environment win), and
`.claude/settings.json` sets `MCP_TOOL_TIMEOUT`. The server reads them once at start, so restart the client after
a change. Check from a session with `binary_session` `{}` (`result.tool_availability`), and from a terminal with
`scripts/rea_mcp.sh doctor --provider ghidra --json`.

| Setting | Value here | Why |
|---|---|---|
| `GHIDRA_INSTALL_DIR` | the tools folder's `ghidra/ghidra_12.1.4_PUBLIC`, else `~/ghidra/ghidra_12.1*` | without it REA searches `PATH` for a launcher and may find none |
| `JAVA_HOME` | the tools folder's `java/jdk-25*.jdk/Contents/Home`, else `/usr/libexec/java_home -v 25`; on Linux its `java/jdk-25*` | GUI-started clients do not inherit the shell's `PATH` Java |
| `PATH`, `npm_config_cache` | the tools folder's Node for this platform (else `~/.local/node`, else the one on `PATH`) first; the tools folder's `npm-cache/`, else npm's default cache | `npx` needs Node, and the cache lets it start `rea-agents@6.8.0` with no network |
| `REA_GHIDRA_SEED_FILE` | `afk-work/rea/UnityFramework.seeds`, written by `tools.rea_seeds` from Il2CppDumper's `script.json` (341,252 method names) | REA applies the names before auto-analysis, so a fresh 12.1.4 analysis comes up named. REA 6.8.0 reads no project-path or checkpoint setting (READ IN CODE: no `REA_GHIDRA_PROJECT_PATH` or `REA_GHIDRA_CHECKPOINT_DIR` anywhere in its `dist/`; an earlier version of this table listed them as ASSUMED). Format rules in `tools/rea_seeds.py`; REA's own parser accepts all 341,252 lines |
| `GHIDRA_HEADLESS_MAXMEM` | `8G` | `UnityFramework` is far larger than the 2G default in `support/analyzeHeadless`, which reads this variable |
| `REA_GHIDRA_STARTUP_TIMEOUT_MS` | `86400000` (24 h) | default 330 s covers import plus auto-analysis; a fresh analysis of this binary needs much more (maintainer decision 2026-12-08: no time limit for the first Ghidra import of UnityFramework, which exceeded 3600 s). Changeable live with `update_analysis_settings` `ghidra.startup_timeout_ms` |
| `REA_GHIDRA_DECOMPILE_TIMEOUT_SECONDS` | e.g. `120` | without it, one function whose decompile outlasts the tool call cancels the whole session |
| `MCP_TOOL_TIMEOUT` (Claude Code's, ms) | `86400000` in `.claude/settings.json`, equal to the startup timeout | the earlier "times out at 30 s" was this client deadline hitting the first, lazily started Ghidra query |

Other points:

- Pass `provider_id: "ghidra"` to `open_binary` when another provider (Hopper) could also take the target.
- macOS: the official release zip has no macOS native decompiler. Built for 12.1.4 in
  `Ghidra/Features/Decompiler/src/decompile/cpp` with `make ghidra_opt` and `make sleigh_opt` as separate goals
  (together, or `decomp_opt`, they pull in BFD sources that need `bfd.h`), each with
  `ARCH_TYPE="-arch arm64" ADDITIONAL_FLAGS="-mmacosx-version-min=11.0 -w"` (the Makefile defaults to x86_64), then
  copied to `build/os/mac_arm_64/decompile` and `sleigh`. Ask the user before installing (AGENTS.md, section 3).
- REA 6.8.0 keeps each session's Ghidra project in a private folder under `$TMPDIR` (`rea-ghidra-*`: `project/`,
  `home/`, `cache/`) and removes it at `close_binary`; it reads no setting for that location (READ IN CODE,
  rea-agents 6.8.0 `dist/mcp/binary-*.js`, `ghidraSessionRoot`, `ghidraRuntimePaths`). So there is no analysis
  cache to keep on the drive; the seed file in `afk-work/rea/` is what saves the naming work.
- The first `open_binary` of `UnityFramework` runs a full analysis (no reuse of the 12.2 project); keep the
  startup timeout, and prefer one long session over reopening the binary.
- A Ghidra session holds one program; `close_binary` before switching targets, and export evidence first.
- The startup cost stays with whichever query comes first: open the binary and run one cheap query
  (`search_procedures`) before the question you care about.

## Architecture

```
gamelab/wire.py, descriptor.py, framing.py      shared, no game knowledge
        │                    │
        ▼                    ▼
gamelab/server/        gamelab/sim/
 offline.py             engine.py  (fixed loop, pluggable Rules, digest)
 registry.py            rng.py     (candidate generators, f32)
 startup.py             (plain-HTTP answer for the startup file)
 handlers/<feature>.py  rules_<name>.py (the game's formulas, once known)
```

The game itself (LD-1, iOS 1.8.21, provisional): C# owns the socket and framing and hands Lua raw `(Id, bytes)`
messages (READ IN CODE). Lua (tolua bridge, lua-protobuf) decodes them and runs the battle rules (by elimination:
the scripts are unreadable, LD-7), calling native C++ helpers for hex geometry, pathfinding, rounding and a map RNG.
C#'s battle classes only handle presentation.

The local stage browser (WEB-1, [web/README.md](web/README.md)) is a read side beside both: `gamelab/names.py` (English
text rules), `gamelab/web/` (`probe.py` reads the enemy lineup from the engine's first tick, `build.py` and `store.py`
fill the cache, `data.py` the read model, `pages.py` and `server.py` the loopback site, `jobs.py` and `replay_child.py`
the replay in a child process, `check.py` the counts; WEB-2: `clientlua.py` the client's text in a build runtime,
`heroes.py` the stat grid, `hero_pages.py` the hero pages) and `tools/names.py`, `tools/web.py` (`build`, `check`, `serve`).
It writes one folder, `WORK/web/` (`site.db`, SQLite in WAL mode, `user_version` 2; built per pack, about 7.5 minutes for the stages and 50 s for the heroes,
resumable), and imports nothing from `gamelab/sim/` beyond the hosted runtime's public functions.

Learning helpers for the optimizer (OPT-53, [sim/optimizer.md](sim/optimizer.md#learned-move-order-opt-53)):
`gamelab/learn/` (pure Python: the learned move order, the stored damage tables, the example rows and the picture
reader; `card.py` runs torch on a graphics card without its faulty cores), `tools/learn.py` (the move-order back-test; `export` and `rank`: how many battles an order of teams needs to find the best one, OPT-80; `order`: that order as a file; `audit`), `tools/learn_net.py` (learned orders of teams: `train` saves boosted trees, `order` writes the file of `tools.lineup --search-order`, `scores` is the back-test, also of a set net; in a separate environment of the work folder) and `tools/examples.py` (lineup pictures to example rows).

The climb (OPT-81, [sim/optimizer.md](sim/optimizer.md#push-plan-opt-68)) is a subcommand of `tools/push.py`, not a tool of its own: it uses the
same plan file, battles and seeds as `run`. `gamelab/push.py` `accept` is the one rule of when a stage is passed, and the file's key
`accept` says on how many battles; the website reads that key. A search is a process of `tools.stage_pngs`, so the climb holds no search code.

Primal Lord (OPT-59, [sim/optimizer.md](sim/optimizer.md#primal-lord-opt-59)): `tools/primal.py` rebuilds the recorded
battles of the mode (`back-test`), prints the open boss, its pool and the starts (`show`) and searches a team from a shared
lineup (`climb`). `tools/primal_starts.py` is the pure part: the stored entries, the pet squares, the expected best of k
tries. Neither sends a request.

The daily list (OPT-67): `tools/today.py` reads every counter of the account's replies on disk, runs the client's own
counter manager on them in the hosted runtime of `tools.info`, and prints the free daily and weekly counters of the modes
that are open (`list`) or tests the counter rule on every state (`check`). `tools/today_rows.py` is the pure part: finding
the counters, the row states, the tables of roles and entrances. The rule is in [sim/rules.md](sim/rules.md), "Period and
interval counters". Neither sends a request. The day sheet (SRV-19): `sheet` resolves each day's battle in Dream Realm,
Dura's Trials and Dream Hunt with the helpers of `tools.modes` (`tools/today_sheet.py`; `--verify` compares the two) and
names the saved team for exactly that battle (`gamelab/web/today.py`, which also draws the page `/today`).

The simulator's second engine (SIM-23): `GAMELAB_SIM_ENGINE=luajit` plays the battles on LuaJIT, off by default. `gamelab/luajit` holds the
translator of Lua 5.4 bytecode (Rust), the patches for LuaJIT, Lua 5.4's library on it, and the switch; its docstring says how
they fit together. `tools/luajit_build.py` builds it into the work folder. A missing or stale build is refused.
`tools/confirm.py` has the stock engine play a search's battles again before its result is shown.

Game routes (ENV-4 part 3, [emulator.md](emulator.md#routes)): a route is a file of screens and steps,
`tools/macros/<name>.toml`. `gamelab/macro.py` loads it and holds every stop rule (pure Python, no device);
`tools/macro.py` is the command (`crop` cuts a template, `check` counts the screens recognised on the labelled
screenshots, `run` walks the route); `tools/macro_runner.py` is its child that matches templates under AdbAutoPlayer's
interpreter; `tools/macro_stream.py` reads the login, panel replies and battles from a capture and asks the client's own
counter rule (`seen`, `check`, `shown`); `tools.emu capture peek` pulls a capture while it runs. Templates, labelled
screenshots and run logs stay in the work folder.

The server loads its schemas from `WORK/protos` at run time, so no game-derived schema is committed. Each handler
reads and writes messages by field number, using the catalog.

## Repeated work and its command (ENV-4)

One row per chore; `scripts/cmds.py --chores` counts the rows whose command exists. A planned command is listed before it
is built and counts as missing until its file exists.

| Chore | Command |
|---|---|
| Session start | `scripts/session_start.py` |
| Gate of a tree (PC first, then here; once per tree; on the PC itself whole) | `scripts/gate.py` |
| A step's check: only the tests a change can affect | `scripts/pr_gate.py --changed`; `scripts/affected.py --list` names them |
| Where a command's time goes, as a flame graph | `scripts/flame.py run DIR -- CMD`, then `scripts/flame.py svg DIR OUT.svg` |
| Make or renew the LuaJIT engine of the simulator (after a game update, too); is it usable | `python -m tools.luajit_build`, `python -m tools.luajit_build --status` |
| Is the simulator faster than before a change, and are its battles the same (one recorded battle at a time, or one small search) | `scripts/sim_bench.py engine --base REV`, `scripts/sim_bench.py search CAPTURE --base REV` |
| The map of what each test file uses, for the step's check (again after a full run, when it has grown old) | `scripts/flame.py run DIR --no-samples -- .venv/bin/python scripts/pytest_parts.py`, then `scripts/affected.py --learn DIR` |
| Gate of this machine | `scripts/pr_gate.py` |
| Tests in parts | `scripts/pytest_parts.py` |
| Find a command | `scripts/cmds.py WORD` |
| Which requests of the client nobody has read yet, after a pack update or for a review batch | `python -m tools.scrape ledger --names` |
| Read everything the server gives an account in one login; how long that takes (`plan`) | `python -m tools.scrape run --acct NAME --live` |
| Whether a request the client only stores from changes the account on the server | `python -m tools.scrape evidence` |
| Quiet run | `scripts/q.py` |
| A live battle gave another damage than the search | `tools.fetch_records run --own`, then `tools.own_records` (the engine) and `tools.primal back-test CAPTURES --records` (our input) |
| One row of the task queue in the private notes: read it, claim it, set its status, remove it, or the next free ID (then `scripts/notes.py commit -m TEXT`) | `scripts/queue_row.py claim ID` |
| Publish a batch of finished items (or one) as one commit with its pull request, and merge it (the maintainer runs it) | `scripts/ship.py BRANCH` |
| Send unfinished branches, checked, to the private repository (the maintainer runs it) | `scripts/ship.py private BRANCH... [--replace]` |
| The steps that `ship.py` uses, one by one (`item`, `land PR`), and a comment there | `scripts/publish.py comment PR FILE` |
| Store, check, list or use a token that publishes, on Linux (the maintainer runs it) | `scripts/vault.py put LOGIN` |
| Which logins with write rights lie outside the token store of this machine: reads only, needs no passphrase | `scripts/machine_check.py` |
| Open, edit or comment a pull request of a private repository | `scripts/pr_open.py` |
| CI wait | `scripts/land.py PR` |
| Report block | `scripts/pr_gate.py --report` |
| Personal check of a text before it is posted (the hooks check commits and pushes) | `scripts/check_personal.py --text FILE` |
| Personal check of the hosted texts | `scripts/check_personal.py --github` |
| Local list of personal strings, for a new machine, account or contributor | `scripts/check_personal.py --seed` |
| A measurement, a fix, a lead's result, a plan or review findings into the private notes (then `scripts/notes.py commit -m TEXT`) | `scripts/notes.py add KIND FILE` |
| Does a second machine hold everything of this one, by content (`make` on each, then `compare`); `delta` packs what is missing | `scripts/move_manifest.py make ROOT... -o FILE` |
| Archive branch carried over as one commit | `scripts/carry.py start BRANCH --base-ref REF` |
| Is a repository's past on GitHub clean before it goes public (branches, tags, runs, replaced commits, features) | `scripts/flip_check.py all --ids FILE` |
| Something private was published: back to private at once (`--drill` changes nothing, `status` counts who may have it) | `scripts/incident.py private --repo OWNER/NAME` |
| After-battle check | `python -m tools.played FOLDER --want FILE --acct NAME` |
| Result table | `python -m tools.show FILE` |
| Login diff | `python -m tools.info diff --acct NAME` |
| Open schedules | `python -m tools.info schedules --acct NAME` |
| Boss names | `python -m tools.info bosses --acct NAME` |
| What is open today | `python -m tools.today list --acct NAME` |
| Counter rule check | `python -m tools.today check --acct NAME` |
| State how far the account is in a tower, for the hours since its newest saved login (`/today` drops the passed floors) | `python -m tools.today at --acct NAME legend-1=5` |
| Day sheet: today's and tomorrow's targets, the saved team for each, the floors to sweep, what ends soon (writes the file `/today` draws) | `python -m tools.today sheet --acct NAME` |
| Which open target gets which run on the PC, and why the others get none (writes the plan that `scripts/daily.py` plays; starts nothing) | `python -m tools.today plan --acct NAME` |
| Start files from the stored shared lineups (Dream Realm also from examples or the strongest heroes), for the score targets of the day sheet (the PC takes no `share:K`; `scripts/daily.py` calls it when its settings have `starts`) | `python -m tools.starts write --acct NAME` |
| The day's runs on the PC, one after another, from the plan (`check` the evening before, `status` in the morning, `hold` and `release`) | `scripts/daily.py --acct NAME run` |
| Which heroes of a list have no hero brief yet, before every search (`--out FILE` writes them one a line) | `python -m tools.briefs covered --file FILE` |
| Re-score a saved lineup | `python -m tools.modes dream-hunt --teams FILE --budget 0` |
| The best Dream Hunt split over all teams scored so far, without a battle (after each climb; then re-score each `mix-K.json`) | `python -m tools.hunt_mix best FILE... --top 5 --out-dir DIR [--undated]` |
| The week's Dream Hunt search, on until nothing helps (from every start and every team library of the week) | `python -m tools.modes dream-hunt <captures> --acct NAME --date DAY --converge --teams FILE --starts FILE... --library FILE... --budget B --validate 10 --workers N --out FILE` |
| Dream Hunt starts with one to three allies between the twins, and without the twins (each week, before the climb) | `python -m tools.hunt_starts twins --teams FILE --group G --out-dir DIR --carry-hero H [--without A] [--keep H:SQUARE]` |
| Record ladder (after a new login) | `python -m tools.ladder run --acct NAME` |
| The stages ahead with the fewest lineup changes, from our own stored battles: `plan` plays nothing, `run` plays the plan (after a new login), `report` prints it, `extend` carries the lineups into stages without a winner of today's inputs, `climb` goes up each line with the last winner to the first wall, `played FOLDER` counts what a capture holds of it | `python -m tools.push plan\|run\|report\|extend\|climb\|played --acct NAME` |
| The part of the history store that the push plan and the climbs of `tools.primal` and `tools.modes` read (not all that `tools.push climb` reads), as files that travel to the PC: `sync` writes them, `build` makes a store from them there, `check --acct NAME` compares the readers on both. `history/slice` is in no scope of `scripts/pc.py`, because nothing there runs `build` | `python -m tools.store_slice sync\|build\|check` |
| The stored record formations as one file, which a stage search on the PC reads instead of the store: `write` brings it in line with the store (`scripts/pc.py inputs --push` does so by itself), `check` counts the saved results that used an older state | `python -m tools.record_file write`, `python -m tools.record_file check --since DAY` |
| Which charms add the most damage to one Dream Realm team, and which the account can equip or craft now (every full set per hero, on all heroes, and none). It plays about a thousand battles, depending on the team, so it belongs on the PC (`scripts/pc.py start`, [second-machine.md](second-machine.md#allowed-runs)), with a new `--out` file below `studies/` | `python -m tools.modes dream-realm CAPTURES --acct NAME --date D --search charms [--teams FILE] [--out FILE]` |
| Stellar Ascent, the day's search (then `python -m tools.raid report FOLDER --date D`) | `python -m tools.raid search CAPTURES --acct NAME --date D` |
| Controlled comparison of one team on given squares in Stellar Ascent | `python -m tools.raid play CAPTURES --acct NAME --date D --floors A-B --team IDS --slots SQUARES --slots SQUARES` |
| The game's calendar, from the tables of a decoded pack: `check` tests its rules on every login, `list` prints what is ahead, `forecast` writes that to a ledger and `score` judges the ledger by later logins, `diff OLD NEW` prints what a newer pack adds. For a new pack see [emulator.md](emulator.md#a-new-script-pack) | `python -m tools.almanac check\|list\|forecast\|score --acct NAME` |
| A new script pack, decoded: does it play stored battles as the pack in use does. In this order: this scan (what the engine opens), `python -m tools.packdiff key --pack hotupdate --register` (the pack in use goes into the table first, and while it is there this changes nothing), `python -m tools.packdiff key --pack FOLDER --register` (verifies the files, notes the key; refused while the table lacks the pack in use), all before FOLDER becomes the pack in use, `python -m tools.packdiff report --a hotupdate --b FOLDER`, `python -m tools.packfine fine --a hotupdate --b FOLDER` (what differs, finer), and when the keys are equal `python -m tools.packdiff audit --a hotupdate --b FOLDER --sample 20`. A test pack belongs in `WORK/packscope/`, not in `WORK/packs/`, which the gate compares with the PC | `python -m tools.packtrace scan --pack FOLDER --battles 20` |
| What a new script pack changes in stored battles: `sample` writes stored battles of the pack in use with all their inputs (it plays nothing), `compare` plays them on both packs and writes `report.json` with winner flips, damage and time by line and hero. `compare` runs on the PC through `scripts/pc.py` | `python -m tools.packdiff sample --pack hotupdate --out FILE`, then `python -m tools.packdiff compare --sample FILE --a hotupdate --b FOLDER --out DIR` |
| A startup hotfix file for the engine (SIM-22): keep a fetched one, then find out which pack it is for, without a battle and in a child process without network. That is no proof that the file is harmless. No command gives a pack a new hotfix file yet: `adopt` refuses for now. The engine plays a file that lies in a pack's `hotfix/` folder, whoever put it there, with the rights of this user, as it does the pack | `python -m tools.packwatch import FILE`, then `python -m tools.packwatch describe --pack hotupdate` |
| Which packs have a hotfix file, of how many | `python -m tools.packwatch status` |
| Make a new pack the pack in use and keep the one before it ([below](#making-a-new-pack-the-pack-in-use)) | `python -m tools.packwatch use --pack FOLDER --keep-as v126 --plan`, then without `--plan` |
| What to upgrade (after every login and every PC run) | `python -m tools.upgrades all --acct NAME` |
| Which upgrade beats a blocker (after a fresh reach): the size and the PC command, then without `--plan` the result, then `all` | `python -m tools.upgrades value --acct NAME --plan` |
| Legend Trial: how many open floors have a saved team that wins every seed, and where each tower stops (plays nothing; `--carry` fills the floors) | `python -m tools.modes legend-trial CAPTURES --acct NAME --date D --report` |
| Tower floors: play the stored teams of the server's records on their own squares (after every fetch of records; `--plan` counts, `--verify` proves the setup on saved floors) | `python -m tools.floor_teams legend-trial CAPTURES --acct NAME --date D --tower T --floors A-B` |
| Tower floors (Dura's Trials, Legend Trial): how often the heroes of a floor's own records, or the team of the floor below, hold a winner of the full search, and how many records the account can play (after every batch of floors; plays nothing) | `python -m tools.floor_records check --acct NAME` |
| The squares, pets and artifact of mode results saved without them, derived and proven (after every batch of fetched results; `--prove-stages` widens the proof) | `python -m tools.starts` |
| Fetch queue | `python -m tools.fetch_queue plan QUEUE` |
| Site build in a copy, after an update of the engine code or the pack (the swap stays by hand) | `scripts/site_rebuild.py CAPTURES... --acct NAME` |
| Site restart | `scripts/site_restart.py` |
| The website's React pages: fetch the packages (once a machine), build after a change, is the build current | `scripts/webui_build.py --install`, then `scripts/webui_build.py`, `scripts/webui_build.py --check` |
| Hosted copy: render and check, upload, a new device, ask the real site (WEB-15) | `python -m tools.web export`, `publish`, `gate invite`, `probe` |
| Mode play by AdbAutoPlayer | `python -m tools.capture_run` |
| Can AdbAutoPlayer's settings spend? (settings only: every `--online` run also refuses while a dialog's confirm button shows; what neither catches, see "Not covered" in [tools/autoplay.py](../tools/autoplay.py)) | `python -m tools.autoplay --check-settings` |
| Capture peek | `python -m tools.emu capture peek NAME` |
| Game route | `python -m tools.macro run ROUTE --acct NAME` |
| Stages not yet passed, again | `python -m tools.rerun plan --acct NAME` |
| Every stored record, every number | `python -m tools.record_deep all --jobs N` |
| Record check progress | `python -m tools.record_deep summary` |
| Arena advice | `python -m tools.arena advise DIR --acct NAME` |
| Arena back-test | `python -m tools.arena advise --backtest --acct NAME` |
| PC status, over SSH or on the PC itself | `scripts/pc.py check` |
| PC processors that our runs, gates and tests may use, live ones too | `scripts/pc.py threads N`; 0 lifts the limit |
| PC inputs | `scripts/pc.py inputs --push` |
| Is a login token left in what the PC gets or has (after every push of captures) | `scripts/pc.py sweep` |
| PC parity | `scripts/pc.py parity` |
| PC run (then `scripts/pc.py wait NAME`, `scripts/pc.py fetch NAME`) | `scripts/pc.py start NAME` |
| PC results while the run goes on | `scripts/pc.py live NAME` |
| PC gate | `scripts/pc.py gate` |
| After a capture with client-played battles, an engine change, a new pack or a new hotfix file: does the engine give what followed each captured start (first `scripts/pc.py start NAME --tree TREE --audit -- tools.verdict check --play`, `wait NAME`, `fetch NAME`) | `python -m tools.verdict check --run NAME` |
| After a capture: how many battle starts carry an influence level, and which (LD-15; plays nothing) | `python -m tools.verdict levels` |
| Test files of one step, on the PC, with what is not committed (no gate) | `scripts/pc.py test PATH` |
| Was the Linux side up all day: minutes present, restarts and gaps (`install` once starts the beat of each minute, `uninstall` ends it) | `scripts/heartbeat.py report --hours 24` |
| Keep WSL up from the start of Windows on, with one scheduled task (on the PC, as administrator; `-DryRun` first, then `-Status` and `-Remove`) | `scripts/windows_startup.ps1 -Distro DISTRO -User USER` |
| Does another history store hold a battle that this one lacks (after a store was copied or moved; reads only, exit 1 when it does) | `python -m tools.history compare OTHER` |

### Making a new pack the pack in use

`python -m tools.packwatch use --pack WORK/packscope/N --keep-as v126 --plan` prints the steps and changes nothing; the same
command without `--plan` does them. Do it when no run is live here and every run of the PC is fetched: it refuses
otherwise, and when a file of either pack is not the one of its manifest.

1. The pack in use becomes `WORK/packs/v126`: links to its files and the keys, and a copy of its hotfix folder. Recorded
   battles of its version lines play there from then on (`gamelab.packs.BY_LINE`).
2. The new pack moves to `WORK/igame-hotupdate-N`, and a link stays where it was.
3. The target before is noted in `WORK/packscope/in-use.json`.
4. `afk-work-hotupdate/igame` points to the new pack. When that has a hotfix file, the file is in place before; when it has
   none, the old one leaves after. In between, the engine refuses to play the pack in use, because its file is for another
   patch. For the same reason two packs of one patch are refused when either has a file. For now a new pack with a hotfix
   file is refused before anything is changed, because not every reader of pack hashes knows such a pack.

One `use` runs at a time: a second one ends at once with exit code 5. The lock ends with its process.

A run that stopped is started again with the same arguments. It counts a step as done when its result is there with the
right content, and goes on from the first that is not.

**Then send the new pack to the PC.** It is about 439 MB, over the usual limit of a push, and the PC still has files of the old
one: `scripts/pc.py inputs --push --limit 500 --prune`. No search and no gate starts there before that. A result made on
the pack before is stale, because its key holds the pack's hash.

## Analysis contract

Rules that the shared parsers rely on, each with how it was confirmed. Protocol rules are in
[protocol/transport.md](protocol/transport.md) and battle rules in [sim/rules.md](sim/rules.md).

| Rule | Contract | Confirmed by |
|---|---|---|
| Descriptor boundaries | An embedded FileDescriptorProto starts with field 1 (name ending in `.proto`) and is extended field by field while it parses | Synthetic tests (`tests/test_find_descriptors.py`) and the official parser (`tests/test_descriptor.py`). On the game (iOS 1.8.21): 214 of 214 in `Pb/igame.pbe` recovered byte-exact, and all build in one official descriptor pool (LD-3) |
| Framed descriptor sets | A file that splits exactly into (u32le length, FileDescriptorSet) records is read by that framing, not scanned; a scan lets a descriptor run on into the next record's length bytes | Synthetic test with a length byte that parses as field 9 (`tests/test_find_descriptors.py`). On the game: `Pb/igame.pbe`, 214 records, ends exactly; the scan overshot on 10 and lost 1 |
| Extension-only files | A FileDescriptorProto that defines only extensions (custom options) is a schema file too | Synthetic test; on the game `gogo.proto` and `optx/optx.proto` |
| Cut last record of a capture | In a classic pcap, a record whose captured length runs past the end of the file is not a packet, and reading stops there: a capture pulled while tcpdump still writes it can end inside a record (`tools.pcap_streams.packets`) | Synthetic test (`tests/test_pcap_partial.py`). On the game: 39 of 39 finished captures and 2 of 2 partial ones end on a whole record |

## Open blockers

- **Chat SDK payloads (PROTO-9) look encrypted.** 46 of 46 payload lengths are multiples of 8 (30 HTTP bodies, 16 link
  sides; MEASURED), which fits a block cipher of 8-byte blocks; the cipher is ASSUMED. Recorded and stopped: whether chat
  is in scope is the maintainer's decision.
- **Client requests are AES-encrypted** (iOS 1.8.21,
  LD-4, LD-9, protocol/transport.md). Every client message of 16
  bytes or more is encrypted by the native `encrypt.aes_encode`, with a key fixed in `UnityFramework`; Lua passes no
  key. The server must decrypt requests to answer them, under the
  request-encryption decision ("Imported work"). Replies need no key (the client decrypts only frames flagged encrypted).
- **Maintainer decision (2026-12-16), automated input for captures:** the maintainer allowed automated adb input (taps, screen control) to take captures on their own client; the hosted client sending campaign starts itself is not approved.
- **Maintainer decision (2026-12-17), startup file (SRV-3, LD-11):** the offline server may serve the client's own downloaded startup file (`mystical.codee`) from `WORK/mystical/` at run time, unchanged, over plain HTTP on loopback (`--startup-file`, `gamelab/server/startup.py`). The file stays in `WORK/`, never committed or posted; no chunk of our own and no edit of the file (LD-11, 2026-12-01). `tools.mystical check` (SRV-3) tests a file before the client sees it.
