# Local stage browser (WEB-1)

A site on `127.0.0.1` that shows, for every stage of the hot-update pack, the enemy lineup the engine builds, the saved
optimizer results, the best team with its stored battles, and a button that replays that team on the current engine.
It holds no game data in the repository: the cache and every page are built at run time from the work folder, and this
page quotes counts only. Items: WEB-1 (names layer, probe, cache, read model, server, replay jobs, check).

## Run it

All commands from the repository root. `GAMELAB_WORK_DIR` unset selects the hot-update pack folder when it exists.

```sh
.venv/bin/python -m tools.web build            # fills <main work folder>/web/site.db; resumable; about 7.5 minutes
.venv/bin/python -m tools.web check --replay 5  # renders every page, replays 5 best teams, prints one line per area
.venv/bin/python -m tools.web cards            # what the stage and mode pages can show; draws nothing
.venv/bin/python -m tools.web serve [--port N] [--build]   # http://127.0.0.1:8765/, loopback only
.venv/bin/python -m tools.web account CAPTURES... [--rule R] [--acct NAME] # WEB-2 step 9: the account's roster, `/account` (rows version 2, WEB-10); ENV-2: the cache holds one named account
.venv/bin/python -m tools.names coverage       # counts of the English names layer
```

- `build` exit codes: 0 done, 1 a probe failed twice (counted by error text, the stage stays unbuilt), 2 usage, a cache of
  another pack, engine or probe version (move the file aside or `--rebuild`), or a path inside the repository.
  `--stage S ...` and `--limit N` build part of it; `--part stages|heroes|all` picks the part (WEB-2); `--rebuild` clears
  what the chosen part built, never `replays`.
- `check` exits 0 only when every pack stage renders with a lineup, no page holds a CJK character, the best team is shown
  on every stage that has one, and every sampled replay job is done and equals the newest recheck report of the current
  engine (a sample with no such report prints `compared 0` and still needs its jobs done). The other lines have their own
  conditions, each in its section (`formation cards:` under Stage page). It judges the saved results and recheck
  reports as listed at its start; a file saved later is seen by the next check. The mode result files and the history
  store are read live.
- **After an update of the engine code or the pack.** `build --part stages` refuses a cache of another engine or pack, and
  `--rebuild --limit 0` clears it and builds no stage, so the site would be empty. In this order:
  1. `scripts/site_rebuild.py CAPTURES... --acct NAME [--copy DIR] [--dry-run]` builds a copy, COPY (default `WORK/web-next`): the
     copy, `build --rebuild`, `account`, `card_tables --check`, `starts` (which writes the live `mode_starts.json` too).
     Rows that the live site writes between the copy and the swap are not in COPY. An account name that is not registered is
     refused before the copy.
  2. Only when the script ended with exit code 0 and COPY holds the file `rebuild-ready`, swap the two folders and restart the site at once
     (`scripts/site_restart.py --force`). The script writes that file last; a stopped or failed run leaves a COPY without it.
     The file alone is not enough: a folder that was live before still holds the one of its own build.
  3. `tools.web cards`, then `tools.web check`. Both read the card files of `WORK/web` even with `--dir`, so they come after
     the swap.

  When neither the engine digest nor the pack changed, `tools.web build --part stages --limit 0` (new keys and card files, no
  stage played again) and then a restart are enough. Build before the restart: the server reads `stage_fields` when it starts.
- `serve` exits 2 for a host other than `127.0.0.1`/`localhost`, a port in use, or a missing cache (it names the build
  command). `--build` runs the build in a child process first and does not serve when it fails. Stop it with Ctrl-C or
  SIGTERM: both kill and reap a running replay child.

## Pages in React

React draws every page of the site. Python builds a page's data, a long-lived Node child draws it (`gamelab/web/ui.py`), and the
browser gets plain HTML without React. No page is written as HTML in Python; `tests/test_web_ui.py` refuses a tag there.

Each machine that serves, exports, checks or tests runs `scripts/webui_build.py --install` once; after that `ui.py` builds by itself
when it starts its child, so a changed page shows after a restart of the server. `scripts/site_restart.py` installs, builds and asks
for a drawn page. An export builds once, before its processes start. The build of the cache draws nothing and needs no Node: the
search index reads the facts of `/guide` and `/synergy` (`synergy_pages.guide_doc`, `synergy_doc`), not a drawing. Without the bundle a page is a 500, an export ends
with exit 2, tests that draw skip by one rule of `tests/conftest.py`, and the gate's `web ui` line fails.

The painted scenery is game art, so it is not in the repository: `/art/scene/<name>.webp` comes from `art/scene/` in the work folder,
whose `SOURCES.md` says how each file was made. Copy that folder to each machine that serves or exports; without it a page shows plain
dusk colours.

To add a page:

1. `webui/src/pages/Name.jsx` exports the component as default and its `shape` (the types are listed in
   `webui/src/shape.mjs`). Astryx parts come from `webui/src/astryx.js` alone.
2. `webui/test/fixtures/Name.json` holds one whole document with made-up data; the Node tests draw every page from its fixture.
3. The page function returns the document `{"page": "Name", "title": ..., "props": {...}}`, and `server._route` returns it as the
   body: `server.route` tells the renderer the request and draws. Tests read facts from the document (`lore_pages.cases_doc`).

- Rules stay in Python: a page gets a state word of a fixed list (`oneOf`) and never works one out.
- `render` gives a whole page or raises `RenderError`, which names the page and the path of the wrong key
  (`Name: doc.props.steps[2].href is missing`). A missing key, an unknown key, a wrong type and markup in a `text` are errors.
- The shell draws one plain line when the app has banners, with their sentences in its fold; a document with `banners` of its own
  shows those instead. A title and a banner may hold
  a tag as text, as React escapes it.
- Rich text of the client is `richtext.to_nodes`, drawn by `webui/src/parts/Rich.jsx`, which names the kinds.
- React adds `<link rel="preload" as="image">` for each picture of a component without `loading="lazy"`, and the export follows it.
- The export takes a visitor's page only with the navigation of `export.PUBLIC_LINKS`, compared as a whole; the shell's list
  (`webui/src/parts/Nav.jsx`) and that one change together. Of all links, only those outside the navigation are rewritten.
- A page with a style attribute, a style tag, an inline script, an event handler or an address of another site is refused.
  Every address starts with `/`, `?` or `#`.
- The passkey gate's pages (`webui/src/gate/`: sign in, add this device, this device, and their style) have no data and no shell.
  After a change run `scripts/webui_build.py --gate` and commit `hosting/worker/src/pages.gen.mjs`; a stale one fails
  `tests/test_webui.py`. Their script is in `hosting/worker/src/signin.mjs`.
- An address with a slash too many or a capital letter leads on to the page (308); any other unknown one is a 404 that links the list it
  would be in, or the page without the part that is not there (`server._lost`). A page that raises is a 500 with "Try again". The Worker
  does the first with a session only, and answers a failing database or store with its own page (`webui/src/gate/Trouble.jsx`).
- A page with the line on age (`parts/Fresh*.jsx`) gives `"banners": []`: the site's own reasons are in the fold of that line.
- The navigation marks the entry that a page belongs to: `ui.section` finds it from the path. A new page family gets its place there.
- Styles: `ui.css` holds the colours, type and control heights over Astryx's theme, and the shared parts.
- The lore and the glossary are the pages that visitors of the hosted copy read, so their documents hold only what is drawn, and for a
  `public` app no word of a closed page. No word of ours stands in one text with a word of the game, because the export clears a text of
  the game by whole lines (`hosting.allow`).
- `/` and `/lines` (`gamelab/web/home.py`): `model` is the facts, `home_doc` the words. On a hosted copy the page holds dates with their time
  (`data-at`), and `static/when.js` makes ages of them by the reader's clock; `parts/When.jsx` draws such a text. The copy of `/` differs from day to
  day, as `/today` does, and is the same bytes at one fixed time. `home._fit` keeps the first upgrade on a phone's first screen.
- Tables come from `webui/src/parts/DataTable.jsx`: up to four columns restack on a phone, more scroll in a `.wide` box, and no head
  sticks to the window.
- `node --test 'webui/test/*.test.mjs'` runs the Node tests alone, after a build; `tests/test_webui.py` runs them in the gate.

## What the site shows and what owns each number

| What | Owner | How confirmed |
|---|---|---|
| Enemy lineup and stats of a stage | The engine, read at its first tick of a one-hero synthetic battle (`gamelab/web/probe.py`) | Equal to the real stored battle's lineup (unit type, cell, level, HP, 88 numeric attributes, suppression coefficient, influence ID) for 40 of 40 (group, rule) pairs and the hero on its map square for 40 of 40 (MEASURED, 1 run, `python -m gamelab.web.probe --compare 40`); a runtime reused after the probe equals a fresh one for 20 of 20 (test) |
| One field and one monster wave per stage | The engine's config | 10,825 of 10,825 stages (MEASURED) |
| The 13 player squares of the board | The engine's map (`group_cells`), stored once at build time | One identical set of 13 squares for all 10,825 battle groups (MEASURED, 1 run); if a build ever finds more than one set the board draws none |
| Names (English) | The client's own text rules and the downloaded language table (`gamelab/names.py`) | Table below |
| Stage-line label (kind, side) | Ours, from `tools.stage_lines` | The client has no one title per stage line (READ IN CODE): it writes a stage as one of two patterns by line category (`StageModel.GetStageName`, `hu_game_common3.lua` 5925-5976) under a banner text per screen (`StageBoostBattleEpSubView`, `hu_game_module9.lua` 118613-118620 and 118783-118791). The page's heading uses our kind and the stage number, and says in its About panel that the line title is our label; the side of the regular lines is ASSUMED by analogy with the Apex lines |
| Zone group (the stage row's `ChapterID`) | `Stage.ChapterID`, shown as "zone group NAME (id N)" with an ASSUMED note (WEB-7) | No client script reads `Stage.ChapterID` (READ IN CODE: the 37 `.ChapterID` reads in the decompiled hot-update Lua are 34 `MiniStory`, 1 `ChapterBranch` lookup on quest chapter data `hu_game_common2.lua` 76574, 1 `HeroHubPresets` 215389 and 1 `Chapter` `hu_game_module1.lua` 404434; the 3 `"ChapterID"` string lookups read `Zone`, where `ChapterID` and `ZoneGroupID` are separate columns, `hu_game_common1.lua` 54555, 55717, 62350; the string is in 6 of 5,379 script files and in none of the C# dump). Its 3 distinct values are all `ZoneGroup` keys, 27 of 27 zone group names English (MEASURED, 1 run), so "zone group" is our reading (ASSUMED). The zone group's `SeasonType` equals the stage's on only 4,325 of 10,825 stages: all 6,500 season-108 stages carry a season-101 zone group (MEASURED, 1 run), so the page says so where they differ. `GetChapterIdByLineId` is `lineId // 10000` on a quest-line id in `ed.TaskModel` (READ IN CODE `hu_game_common2.lua` 65488, 70328-70339): a quest-line rule that has nothing to do with stage lines; all 1,006 `ExplLine` ids land on one of the 13 `Chapter` rows (MEASURED), which is the lore index (below). None of the values is a key of `ChapterBranch` or `Chapter`. |
| Season name and title (WEB-13) | The `Season` table row of the stage's season, read at build into the `seasons` meta key (`gamelab/web/build.py` `read_seasons`): the client's `GetSeasonName` is the language-table text of the row's `Name` and `GetSeasonTitle` of its `SeasonTitle` (READ IN CODE `hu_game_common2.lua` 47868-47890) | MEASURED (1 run, hosted runtime): 10 rows keyed by season type, 10 of 10 names and titles translate; both seasons that have stages have a row; the number in a season's name is whatever the text says, never computed |
| Season start and end (WEB-13) | The same row's `OpenTs` and `CloseTs`; the client's start is the server's login value, its end is the table's `CloseTs` (READ IN CODE `hu_game_common2.lua` 44626-44638, 44088-44108, 44666-44679, 44994-45017) | MEASURED (4 logins): the login's open time of season 108 equals the table's `OpenTs` in 4 of 4; 9 of 10 rows have a start and an end (the main game's row has zeros) |
| Saved winners, wins, seeds | The saved result files (`<work>/lineup/*.json`) | The files, read at run time |
| Match of the best team to stored battles | `tools.recheck`'s rules over the battle history store, opened read-only | A best team without a match has no linked run (saved before the history store) or a missing, ambiguous or differing match; each page says which |
| "Now" wins | Every recheck report of the current engine and pack in the pack work folder and the main work folder, merged (per file, stage and team the newest report that covers the team wins, so a partial report hides no other stage), or `replays` rows of the current engine | Never the saved figure; shown as "not checked on this engine" when unknown |
| Hero uplift (WEB-3) | Ours, `tools.synergy` over the history store opened read-only; no battle is played | Definition ASSUMED, algebra exact on hand-made cases. Shown on `/synergy`, the hero pages ("Works with") and `/guide`, from the `synergy` table of `site.db` (store version 4, `tools.web build --part synergy`) |
| Pair synergy (WEB-3) | Ours, same module; points of win share beyond what the two heroes' own averages predict | As the row above |
| Teams that won most (WEB-3) | Ours, same module: stages won by a team, per line and overall | The back-test of `tools.synergy measure` |
| Glossary pictures (WEB-6) | The files the client downloads to its data folder (`UI/Icon/<folder>/<name>.png`, loaded when the path starts with `ui/icon/`), decoded by `tools.hero_art icons` into `<main work folder>/art/ui/icon/`; the server maps a keyword's stored path to the lower-case file there and serves it at `/pic/<key>` | Next-but-one section |
| Board geometry (WEB-9) | `tools.formation_card`'s own constants and projection (`HEX_R`, `PITCH_X`, `TILT`, `Projection`, `lattice`), imported by `gamelab/web/board.py`; enemies on their stored cell, the team on its slot's cell from the `squares` key | Every enemy `pos` equals the card's lattice for 54,316 of 54,316 tiles; a camp pet stands on its slot's cell at the first tick for 50 of 50 pet units of 25 winning battles, heroes 155 of 155, subordinate heroes 6 of 6 (MEASURED, 1 run) |
| Portraits (WEB-9) | The config paths of the share card (`tools.share_image.art_rows`, `quality_frames`, `fairy_icon`), stored in the `art` meta key by `build --part stages`, the files decoded into `<main work folder>/art`; served at `/art/<kind>/<id>` through the stored map, never a path from the request | `python -m gamelab.web.art --count`: enemy units 437 of 437 ids and 54,316 of 54,316 tiles, heroes 137 of 137, frames 18 of 18 (MEASURED, 1 run) |
| Short numbers (WEB-9) | The client's `ed.numberFormat35`, English branch (T from 1e14, B 1e11, M 1e8, K 1e5; floor; no separator under 10,000); the page floors under 1e5; the full value is in `title` | READ IN CODE `hu_game_base.lua` 39497-39556, 39925-39952; the battle-result damage label (`HeroDataItem`, `hu_game_module2.lua` 282058) and the hero detail attributes (`hu_game_module3.lua` 97076) call it. `ed.numberFormat35` in the hosted runtime against `board.short` on 31 values: 31 of 31 equal (the client's argument floored below 1e5) |
| Own hero level, season level, quality, charms and the other hero-record fields (WEB-10) | The records the team was simulated with, in this order: the stored battle's hero records (`battles.hero_blobs`), else the login the result file names (`inputs.account.login_ms`, found by server time in the login list), else the logins of the capture folders the file lists (only when they all hold the same record for each hero of the team), else the newest login, with the reason shown | See "Hero levels on the stage board (WEB-10)" |
| Formation picture (WEB-13) | `tools.redraw_cards.picture` (the one rule, the share cards' own) over the cache's rows, drawn by `tools.share_card` | See "Stage page (WEB-13)" |
| Camp-pet flag per rule, battle templates of the captures (WEB-13) | `BattleAttrRule.UseCampPet` (`tools.lineup.use_camp_pet`) as `pets_rule` in `card_tables.json`; `tools.redraw_cards`' template reader as `card_templates.json`; both written by `build --part stages` | `tools.web check` compares both files with what the pack and the captures give now |
| The pet a team plays, for pages that load no Lua (WEB-14) | `Unit.GsCalcType`, `UnitTag.ActiveCampTalent` (`unit[tid].camp`), `CampPet` (`camp_pet`), `ed.getCampPetActiveNum` (`pets_num` per rule, 0 without `UseCampPet`) in `card_tables.json`; the pet start squares (`tools.lineup.template_team`) as `pet_start` in `card_templates.json`; the count is `tools.card_rules.camp_pets` | `tools.card_tables --check` compares it with the client's own function; a file from before has no such keys and the function says which build to run |
| Upgrades (OPT-69) | `tools.upgrades`' plan file, read by `gamelab/web/upgrades.py`, drawn by `webui/src/pages/Upgrades.jsx`; the page computes nothing | See "Upgrades (OPT-69)" |
| Today (SRV-19) | `tools.today sheet`'s file of targets and counts, joined at the request to the saved results as `/modes` ranks them | See "Today (SRV-19)" |
| Replay | The hosted engine in a child process (`gamelab/web/replay_child.py`) on the pack folder of the battle's pack | Next section |

Not claimed: that saved winners replay to the stored result. They do not on the current engine; the button shows the new outcome next to the stored one.

## Replay

`POST /api/stage/<id>/replay` queues one job (one child process at a time, queue limit 20, timeout `--job-timeout`,
default 300 s); `GET /api/job/<id>` returns its state and, when done, one entry per seed with the stored outcome, the new
outcome and a verdict (`same`, `differ`, `result`, `hash differs`, `raises`, `not rebuilt`, `not logged`, `other pack`).
The child runs with `GAMELAB_WORK_DIR` set to the pack folder whose manifest hash is the battle's `pack_hash`. Finished
battles are written to the `replays` table of `site.db` only; nothing is written to the saved results or the history store.

- `check --replay 5` takes about 1 min 50 s.
- Stopping the server during a job leaves no child (test; the test reads an `flock` the fake child holds, not a pid).

## The check (`tools.web check --replay 5`)

The shape of its first lines (the winner and battle counts are made up):

```
stage pages: 10825 of 10825 render with the engine's enemy lineup (failed 0)
english: 0 of 10836 pages hold a CJK character
saved winners: best shown on 100 of 100 stages that have one
replayable: 50 of 100 best winners matched to stored battles
replay sample: 5 of 5 jobs finish; compared 15 battles, 15 equal
```

`check --replay N` fails (exit 1) when the sample compares 0 battles, or when a job replayed no battle of the current
pack (every battle `other pack`), as well as when a compared battle differs.

Page times (MEASURED, 1 run, over HTTP): first index page 0.24 s, warm 0.009 s, a stage page 0.05 s. The file index, the merged reports and the
per-stage statuses are cached once per server; the index page does not wait behind a job poll or a stage page.

## Text rules (English names, `gamelab/names.py`, `python -m tools.names coverage`)

| Rule | What | Count (MEASURED, 1 run, 308,918-row English table) |
|---|---|---|
| R1, exact | The language table's key is XXH64 (seed 0) of the Chinese UTF-8 text | Unit display names 849 of 974; artifact display names 129 of 129 non-empty. That XXH64 is the key for every input is ASSUMED (it holds for 163,362 keys) |
| R2, ignore list | The client hands 7 strings to `SetLanguageLocalizationIgnored`; a text holding one is a design placeholder the game never translates. Captured from the client's own `ed.setLanguageDb` at run time | Explains 421 of 421 misses in unit display name, title, description and artifact comment; unit display names: 125 placeholders, 0 misses |
| R3, `;` lists | Split on `;`, translate each Han part | 8 of 8 Han parts of the 4 chapter banner strings |
| R4, gender key (WEB-4) | A row read through `applyGenderMultilanguage` with `Gender` true (dialogue text and choices, quest line names and step texts, `TextDes` pages) is looked up by a rewritten key: each `<key:keyGenderX>` becomes `<key:maleX>` or `<key:femaleX>`; else a trailing `<key:dialogN>` becomes `<key:male_dialogN>`; else `<key:male>` is appended (`female` for the other gender). No plain-key fallback, no `;` split. `ItemStory` content has its own narrower rule: `<key:male>` or `<key:female>` appended and nothing rewritten (READ IN CODE `hu_game_common2.lua` 57058-57092). READ IN CODE `hu_game_base.lua` 43668-43680, 43760-43897 | The client's own `ed.applyGenderMultilanguage` and ours agree for 83,534 of 83,534 calls (every gendered dialogue row, both genders, MEASURED, 1 run, `python -m gamelab.web.clientlua --selftest`); `_T` of the key equals `names.Text.tr(cn, gender)` for 83,332 of 83,534 (99.76%): 126 calls (11 texts, two calls each for most) have no CJK character in the source while the table holds their gender key: `tr()` checks plain before the key, the client does not (the CJK class is kept as is); 76 calls (37 texts) are table texts holding a `<key:` token that `T` strips |

Not translated: `EquipSuit.Description` 18 and `Chapter.ChapterOrder` 2 (the CN table holds the text under
a key that is not its hash, with an empty English row); the four voice-actor fields of
`Unit` (not shown). `SkillKeywords.DisplayContent` (40 misses, 13 English, 1 placeholder; the
40 are this field, MEASURED): no client code shows it (below), so the site does not owe its text. A unit whose name status is not `en` is shown as "an unnamed unit" on the stage page (its codename and id are in the closed About panel), never by its
Chinese text. The cache build counts: unit names en 849, placeholder 125, miss 0; artifact names en 129, placeholder 0, miss 0.

## Heroes and stats (WEB-2)

Pages `/heroes`, `/hero/<id>` and `/stats` (nav: Heroes, Stats). Items: WEB-2 steps 1 to 5. Counts are MEASURED, 1 run,
hot-update pack `59d277f3558a9b98`, engine `6a507468c1e98ada`, unless a row says otherwise.

```sh
.venv/bin/python -m tools.web build --part heroes      # about 50 s; resumable; `--hero ID ...` builds some heroes
.venv/bin/python -m tools.web build --part stages      # the WEB-1 build; --stage and --limit imply it, --hero implies heroes
.venv/bin/python -m gamelab.web.heroes --grid          # the whole grid, not stored
.venv/bin/python -m gamelab.web.heroes --compare 12    # battle against calculator; stored battles against the roster
.venv/bin/python -m gamelab.web.clientlua --selftest   # the client's T against gamelab.names
```

- The store is `user_version` 2 (3 since the skills part, see below): `heroes`, `hero_stats`, `attrs` are new, and a version-1 file is upgraded in place in one
  transaction. Any other version is refused ("move the
  file aside"). `store.stale` changed: a meta key that is not stored yet counts as not stale, so a heroes-only build
  followed by a stages build does not report a stale cache.
  **`--rebuild` and the pack:** both parts share one `pack_hash` and `engine_digest`, so a partial clear on a cache of another
  pack would stamp the new pack on the other part's old rows and they would pass as current. When the stored pack or engine
  differs from the current one, `--rebuild` therefore clears every part whatever `--part` says (and says so on stderr),
  rather than refusing: the old rows are unusable anyway. A usage error (`--hero` with
  an unknown id) exits 2 before anything is cleared. `--rebuild --part heroes` clears the heroes tables, the four
  label kinds of `names` (faction, job, rarity, quality) and the heroes meta keys; a stored `heroes_version` or
  `heroes_grid` that differs from the code's clears the heroes part with one line and leaves the stages alone.
- `check` prints three lines after the five: `hero pages: 137 of 137 render with the engine's stats (failed 0)`, `hero
  stats: 206479 of 206479 grid rows in the cache`, `attributes: 88 engine keys; 62 with an English client name, 1 not
  translated, 25 with no client row`; the `english` line then counts 10975 pages. A CJK run is attributed to `heroes` or
  `attrs` when it comes from those tables. A hero not in the cache, or a hero page without a stats table, is a failed page.
  A "named" attribute row is one with a client `UnitAttr` row whose `Tips` text has status `en`, `split` or `plain`;
  "not translated" is a client row whose `Tips` is `miss` or `placeholder`; "no client row" is an engine key with no row.

| What | Owner | How confirmed |
|---|---|---|
| Hero stats and power at a level, season level and quality | The client's own hero-panel calculator `ed.calculateHeroAttributesAndGs`, run in the host with no battle (`gamelab/web/heroes.py`). It is `ed.unitCreate`, the battle engine's unit class | READ IN CODE (`hu_game_common1.lua` 383870-383940, `hu_game_base.lua` 40232-40390). `gamelab.web.heroes --grid` prints `206479 of 206479 rows (errors 0)` (every call through the client's error path, a logged error is a failure) in about 50 s |
| Engine power against the battle | The unit's `GetGs()` at the first tick of a one-hero battle on the lowest stage of each attribute rule | `--compare 12`: power equal for 120 of 120 (12 heroes, 2 builds, 5 rules), calculator called with the rule (`ed.calculateHeroUnit(hero, rule)`). Called with no rule it is 108 of 120: the 12 misses are rule 5 at level 300 with season level 500, where battle gives about 366 thousand and the calculator 159 million, because rule 5 has no season growth in battle. The grid is rule-less on purpose (it is what the panel shows) |
| Engine power against the server | `round(GetGs())` of a stored battle's hero against the roster blob's `Hero.epGs` | equal for 14 of 14 heroes (7 stored battles, rules with `UseEpGrowth`); a hero with `epGs` 0 or a rule without it is not compared |
| Start-of-battle attributes | Not claimed | `fixed_attribs` at the first tick equal the calculator's for 100 of 120 (reported, not gated): a battle's start scripts change some heroes' attributes. The pages show the calculator's numbers |
| Attribute names, groups, descriptions | `UnitAttr` through the client's `T`, as `HeroUtils.GetAttrDisplayName` does | 62 of 88 keys named, 1 not translated, 25 with no client row (those show the engine key) |
| Faction, class, rarity, quality labels | `UnitTag`, `Job`, `UnitRarity`, `UnitQualityLevel` `DisplayName` through `T` | stored as `names` kinds; a status other than `en` shows "faction 3" and so on |

- **The grid.** Level 1, 10, 20 ... 300 at season level 0 (31 points) and season level 50 ... 3000 at level 300 (60 more):
  91 points for each of 2,269 (hero, quality) pairs, 206,479 rows, stored as `[level, EP, power, base power, one value
  per key that varies]`. Pages show stored points only and never interpolate. Level is 1 to 800 (801 raises), season level
  0 to 3000 (3001 only logs an error and returns numbers without it, so a logged `E` or `A` line is a failure), quality 1
  to the hero's `MaxQuality`; stats are flat from level 300 for 137 of 137 heroes. The unit constructor writes back into the
  hero table it is given, so every call gets a fresh table.
- **The client's text in a build runtime** (`gamelab/web/clientlua.py`). `T` reads the table that `ed.setLanguageDb` stored,
  which is whatever `ed.reloadConfig(name)` returned (READ IN CODE `hu_Framework_Init.lua` 17092-17180, 17466-17582). The
  build swaps `ed.reloadConfig` for one call, so the client's own `T` answers from our table; nothing replaces `T`.
  **Order rule:** `names.ignored(lua)` calls `ed.setLanguageDb` itself and resets the reader, so it runs first and the install
  after (`open_text_runtime`). Equal to `gamelab.names` for 2,911 of 2,911 `Unit` strings (en 2,514, source text kept 397).
  A runtime that plays a battle gets none of this.
- **Not claimed.** The client abbreviates large numbers (K, M, B) and raises for the 25 keys with no `UnitAttr` row; the
  pages floor to the row's `Decimal` places, then its `${Value}%` rule, and write a number from 100,000 on short (`249K`) with the full one in its `title`.
- **The pages** are `webui/src/pages/Heroes.jsx`, `Hero.jsx` and `Stats.jsx`; `hero_pages.heroes_doc`, `hero_doc` and `stats_doc`
  give the facts. All state is in the address and each link carries the rest of it. `/heroes` filters by faction, class, rarity
  and owned, with counts. `/stats` has one choice of level (`lv=240`, or `lv=s500` for season level 500; an old `lv` with `ep` still
  works). `/hero/<id>` opens at the owner's quality when it is known, else at the highest, shows the stored levels next to the
  owner's, and has the anchors `#account`, `#skills`, `#stats`, `#stories` and `#pairs`.
  Skills are the next section; the account view is `/account`, below.

## Glossary pictures (WEB-6)

The pictures of the glossary are not in any asset bundle or pack catalog: a path under `UI/Icon/` is a loose file the
client downloads on first use into its data folder (READ IN CODE `hu_game_base.lua` 45887-45899 and 206440-206500, the
rule "starts with `ui/icon/`" is `ed.LDImageManager._IsBinaryAsset`). So they come from the emulator, after
the client has shown the keyword's popup once. Two commands, both re-runnable (a file downloaded later is added by the
same two commands, no code change):

```sh
adb -s 127.0.0.1:16384 pull /data/data/<the game's package>/files/data/ui/icon/<folder>/ <main work folder>/art/device-ui-icon/
.venv/bin/python -m tools.hero_art icons <main work folder>/art/device-ui-icon/<folder>
```

`<folder>` is the third segment of the stored paths (all glossary pictures share one). The pull is read-only (the bundled
`adb`, `docs/emulator.md`); the game is neither started nor stopped. `tools.hero_art` writes
`<main work folder>/art/ui/icon/<folder>/<name>.png` in lower case, and `tools.web serve` and `check` read that art root
(`<GAMELAB_WORK_DIR>/art` when you set that variable, else the main work folder: not the hot-update folder `tools.web` picks for itself). `hero_art` writes to `work_dir("art")`, so the pull/decode and the site must run with the same `GAMELAB_WORK_DIR`. `/pic/<key>` looks the key up in
the glossary and never builds a path from the request; it answers 404 for anything but a `.png` of at most 4 MiB, with the
PNG signature and an `IHDR` chunk (so at least 24 bytes), under the art root. `tools.web check` prints `glossary pictures: S of P keys with a picture show it (not in
the art folder M); picture-only S1 of P1; linked from hero skills S2 of P2`; a file that is not there is counted in `M` and does
not fail; a file that is there and refused (not a PNG, too large, a symlink out, a path not ending `.png`) or not shown fails.

The same two commands fetch the charm-set logos of the share picture (OPT-56): they are loose files in one of those folders, and
`tools.card_tables --check` counts them.

## Skills and the glossary (WEB-2)

`/hero/<id>` gains a Skills section, and `/glossary` lists what a link in skill text opens (nav: Glossary). Items: WEB-2
steps 6 to 8. Counts are MEASURED, 1 run, hot-update pack `59d277f3558a9b98`, engine `6a507468c1e98ada`.

```sh
.venv/bin/python -m tools.web build --part skills     # about 2 s after the heroes part; resumable; `--hero ID ...`
.venv/bin/python -m gamelab.web.skills --count        # the same line from memory, nothing stored (exit 0)
```

- **The cache** is `user_version` 3: `hero_skills` (hero, json) and `glossary` (key, json). A version-2 file is upgraded in
  place, in one transaction. The cache holds the client's rich text, never HTML; the server converts at render. Meta keys
  `skills_version` and `skills_season` (the pack season, 108, ASSUMED to be the client's current season): a stored value
  that differs from the code's clears the skills part and rebuilds it, nothing else. `--rebuild --part skills` clears the
  skills tables. On a cache of another pack or engine a rebuild would clear the heroes too and leave the skills part
  nothing to read, so it refuses with exit 2 and changes nothing, as it does for a cache with no heroes row or an
  unknown `--hero`; the message gives `tools.web build --rebuild --part all`. `--part all` builds stages, heroes, skills.
- **The page.** One group per display slot ("Slot N", with the name for 4 mastery, 5 exclusive weapon, 6 awakening, 7
  season: `ed.HeroConfig`, READ IN CODE `hu_game_common1.lua` 392209-392212), rows by skill level with the unlock (the
  fields `ed.Unit` compares: `UnlockLevel` the unit level, `UnlockExclusive` the exclusive weapon level, `UnlockMastery`
  the mastery level, `UnlockAwakenLevel` the awakening level, `UnlockSeasonLevel` the season level, `UnlockByImba` a flag;
  READ IN CODE `hu_game_module1.lua` 134042-134075, `hu_game_common1.lua` 387213-387300), name and text. `?text=mn|ep`
  picks the variant (default `ep`; anything else gives `ep`): `mn` is the client outside the season state, `ep` with it on
  in the pack season. A "Season N skills" group follows for a hero with a season row (62 heroes, season 101, 496 rows).
  A text with status `miss` or `placeholder` shows "not translated in the language table", never the stored Chinese; a hero
  with no `hero_skills` row shows "no skills in the cache".
- **The three server inputs.** The skill formatter needs `ed.isClientInEp`, `ed.getClientSeasonType` and
  `ed.getServerTime`, which the host lacks. Without them it raises on `isClientInEp`; with a small server time it returns
  one fixed sentence for every skill of a hero whose `EnableTime` is later (READ IN CODE `hu_game_common1.lua` 396458-396471).
  The build sets them (`clientlua.set_env`: no season, then the pack season with EP on; a far fixed time, no wall clock).
- **Rich-text rules** (`gamelab/web/richtext.py`; the cache holds the client's text, the server converts; the hero page gets the same
  marks as nodes, `richtext.to_nodes`):

| Client text | Page |
|---|---|
| text, newline | `html.escape`, `<br>` |
| `<style=highlight>` ... `</style>` | `<b class="hl">` |
| `<color=#hex6 or hex8>` ... `</color>` | `<span class="enh">` |
| `<link=KEY>` with KEY `[A-Za-z0-9_]+` in the glossary | anchor to `/glossary#k-KEY`; an empty link shows the glossary text |
| `<style="highlight">` or bare, `highlight` plus digits | the same `<b class="hl">`; `stress` gives `<b class="st">`, `highlight_dark` `<b class="hl dk">`; another value is counted unknown (the value never reaches the page) |
| `<player_name>` (WEB-4) | a fixed stand-in in `<span class="ours">`; its closing tag is dropped |
| `<s>` ... `</s>` (WEB-4) | `<s>` |
| `<b>` ... `</b>` (WEB-4) | `<b>` (Unity's standard bold tag) |
| `<align=...>`, `<quality_N>`, `<shk>`, `<hpy>`, `<sad>`, `<climate>` (WEB-4) | dropped, the inner text stays; no attribute value is kept |
| `<male>`, `<female>` | counted unknown: the lore build resolves them first (`HandleGenderRichText`) |
| `<link=KEY>` in lore text (WEB-4) | the same rule: the popup order is the glossary's (`HandleHyperlinkClick`, `hu_game_base.lua` 269773-269975) |
| `<u>`, `<sprite ...>` | dropped |
| any other tag, a link with another key | dropped and counted (`unknown`, `unknown_link`); the check fails on any |
| a keyword row with a picture and no tip | kind `picture`: the client shows the picture alone (`hu_game_base.lua` 269804-269943; the view hides the picture only when nil or empty, `hu_game_common2.lua` 144559-144607); `/glossary` shows the picture when the decoded file is in the art folder (WEB-6), else "Its picture is not stored here." The stored path never reaches the page; the image is served at `/pic/<key>` |

- **`/glossary`** (`hero_pages.glossary_doc`) lists a word and its meaning. The client stores no name for an entry, so the word is the `word` of its stored row: the one
  that skill texts link to the entry with. **The skills build does not store it yet**, so every entry stands under "Without a name in the game". The key is
  the entry's address (`#k-KEY`) and never its name; kind and source are not on the page. An entry with neither text nor picture is left out.
- **The glossary** follows the client's order for a link key: `SkillKeywords.DisplayTips`, `UnitAttr.SkillDesTips`,
  `HyperLink.Content` (`SimpleTips` or `Rule`), else `picture` when `SkillKeywords.DisplayPic` is a non-empty string, else
  `none`. Stored: 63 entries (tip 56: 52 keywords and 4 attributes, picture only 7, none 0). Of the 39 keys that skill
  text links, 34 are tips and 5 are picture only. **`SkillKeywords.DisplayContent` is never read:** its three readers in
  the client belong to `ChampionshipGuessQuestion` (`hu_game_module11.lua` 109473, 135213) and a grid reward cell
  (`hu_game_module10.lua` 189538); the other `SkillKeywords` readers only test that the row exists.
- **The check line** (`tools.web check`, after the three hero lines; `gamelab.web.skills.summarize` prints the same text
  for `--count`): `skills: 2887 of 2889 hero skill rows have English text (not translated 2); names 2889 of 2889; season
  skills 496 of 496 (62 heroes, season 101); fallback text 0 of 137 heroes; markup: 0 unknown tags; links: 39 of 39 keys
  resolve as the client's popup does (tip text 34, picture only 5, tip not translated 0)`. It fails on an unknown tag or
  link, a key with no tip and no picture, a hero whose `mn` or `ep` texts are mostly one sentence (the fallback; more than
  half identical, per hero), a link with no inner text and no label, a pack hero with no `hero_skills` row, or a season
  row or name that is not English. The `english` line counts 11121 pages (the glossary is one, each hero page is rendered twice, default and `?text=mn`, and WEB-3 adds `/synergy` for each offered pool and line, 7, and `/guide`).

## Synergy and the guide (WEB-3)

- Store version 4 adds `synergy` (`summary` and one `pool/<12 hex>` row per pool). `tools.web build --part synergy` measures
  the history store read-only (`tools.synergy`, no pack or engine) and replaces the table in one transaction; no history
  store is exit 2 for `--part synergy` and one skipped line for `--part all`. Meta keys `synergy_version` and `synergy_store`
  (size and mtime of the store); a changed store is said on the pages and on the check line.
- `/synergy?pool=<id>&line=<all|N>`: the pairs whose interval excludes zero with the lines that agree, the heroes by
  points (the uplift) with interval, the teams that won most, all pairs (folded), and the back-test (in Details). The default pool has the most informative stages; every
  other pool with at least 20 informative stages is a link (the pools `measure` lists as
  "other pools" are not offered). A line is offered at 10 informative stages. Every hero page ends with
  "Works with" (uplift and up to 3 pairs above and 3 below zero, or "not in any complete search").
- `/guide`: seven sections of our own text with every number read from the main pool: what decides a win (uplift and synergy sizes
  and the three back-test counts), the heroes that carry, pairs to keep together and apart (intervals that exclude zero only),
  teams that keep winning per line, where composition did not help (stages with no winning team and what that does not rule out, the heroes searched), limits, and squares (section 7: the counts of `tools.synergy squares`, no per-hero row claimed, and what the screens do not say).
  Neither the cache nor the history store records how many heroes the account owns, so the guide gives no share of the roster. Its figures decide its sentences: the back-test says which ranking did best, or that they tie or sit at the ceiling, and section 5 states only what was measured (no winner among these heroes' teams, on one seed and placement, on the engine of the time), not that composition cannot help.
- `tools.web check` adds one line: `synergy: P of P pairs and H of H heroes of the main pool shown with an interval; partners on
  A of B searched hero pages, C say not searched, M only in pools too small to measure; guide sections 7 of 7`. A hero searched only in pools below 20 informative stages gets its own wording on its page. No `synergy` rows: `synergy: not built`, exit 1 only
  when a history store exists.

### Squares (WEB-3)

- `.venv/bin/python -m tools.synergy squares [--json PATH]` reads the optimizer's `screen` sightings (about 4 s,
  read-only). A screen is one (stage, run, team, seed, hero order). It is complete with 1,287, 792 or 462 distinct
  hero-square sets, one battle for each set and no `sub` unit (a pet unit is allowed). A run whose battle keys equal another
  run's for the same screen only sighted the same battles again and is dropped; a run with other battles is its own screen.
  Stores merge by one rule, independent of order (largest damage per set, keys united).
- Per screen the battles are ranked by damage; the best front-row count has the lowest mean rank; a hero's best row is the row
  with the lowest mean rank among rows holding it at least 10 times; a hero counts with at least 10 screens. Ties take the lowest
  number; an all-equal screen has no best.
- Chance: the four counts cover different numbers of placements (1,287 sets: 252, 630, 360, 45), so equal shares are not the
  null. `squares` prints the split expected if each screen's ranks were shuffled (`random.Random` with a fixed seed, 2,000 per
  screen shape; a sample, not the exact probability).
- Confound: a hero fills the squares in its place in the order, front to back, so its row cannot be told from that place. The
  count is repeated by place (`positions`).
- The build stores the counts as one `squares` row of the `synergy` table (store `synergy_version` 2); `/guide` section 7 reads
  it. `tools.web check` prints `guide sections 6 of 7` and fails on a cache with no `squares` row or an older version.

## Lore (WEB-4)

`python -m gamelab.web.lore --count` reads the story spine through the client's own functions in the hosted text runtime
(one `clientlua.call` per reader) and prints counts only; it stores nothing. MEASURED, 1 run, hot-update pack, engine
`6a507468c1e98ada`. Gendered texts go through `gamelab.web.clientlua.gender_text` (R4); the avatar wrappers
(`getTaskLineName`, `GetTaskStory`) read the avatar model, which the host lacks, so they are never called.

```
chapters: 13 of 13 named; story lines 1006 of 1006 in a chapter (named 528)
steps: 10469; story text 9026 of 9121 in English; plot entries by the client's rule 6223 (6118 plots, 5327 with dialogue)
dialogue: 114956 of 115171 indexed lines in English for both genders (74595 without the gender rule); 3089 rows in no index
dialogue left out of that count: empty 8, plain 532 (of 115711 indexed lines)
dialogue not in English: miss 180, placeholder 35
order: 21123 of 21355 plots number their lines from 01; 113547 of 115711 rows in an indexed plot (544 plots in no plot table); choice branches ascending 6403 of 6405
choices: 18380 of 18508 options in English; 555 options in no index
hero stories: 1351 of 1351 in English (135 heroes); long story 0 of 45 heroes
archive: 426 texts, 456 of 456 pages in English, 69 of 69 groups named; item stories 28 of 34; cases 94 of 98 names, 90 of 98 texts
archive details: 66 pages with an empty title; 3 gallery items with no row; 0 gallery texts with no row; 406 of 832 text ids outside the gallery (not returned)
markup: align 100, b 24, color 24, link 96, s 22, sprite 57, style 14974, u 96, other 3339
shown text still holding <key: 0, holding CJK 3694 (of 303357 texts)
```

- **Denominator.** The dialogue index holds 115,711 keys. The English count is over lines that are neither empty (8) nor plain (532, no CJK
  character), as steps and choices are: 115,711 - 532 - 8 = 115,171. A line counts as
  English only when `make_text` says so: a `split` line, or a result that still holds CJK or `<key:`, is a miss. That holds with and without the
  gender rule. The 3,694 CJK-holding shown texts (of 303,357, every part) are all `miss` (3,642) or `placeholder` (52).
- **Indexed rows only.** Dialogue and choices are counted over the keys of `DialogueTextIndex`, as the client reads them. Rows in
  `DialogueText/*` files that the index does not list (3,089) and options in `DialogueChoice/*` files that it does not list (555) are counted and never
  returned. Over every file the choice figures are 18,915 of 19,025 in English and 6,560 of 6,562 ascending; over indexed rows they are 18,380 of
  18,508 and 6,403 of 6,405.
- **Plots and lines.** A plot is `ID // 100` of a dialogue row and a line is `ID % 100` (a reading of the numbers). An "indexed plot" is a key of
  `PlotIndex.Plot`. That table's values are config file suffixes, not chapters, so no chapter is read from it.
- **Branch order.** "Ascending" means the `StatementId` list of an option is non-decreasing, over the options that have one.
- **Plain texts the client translates.** 126 selftest calls (11 texts) have no CJK character in the source, yet the table holds their gender key.
  `Text.tr()` checks plain before the key; the client does not. Kept as is: they count as `plain` and are left out of the English count.
- **Markup line.** It prints a tag name only when it is in the fixed list `lore.KNOWN_TAGS`; every other tag is counted under `other`.
- **Play order is ASSUMED.** The dialogue graph is a NodeCanvas asset. `LpakCatalog.Android.bin` lists 25,654 entries under `NodeCanvas/DialogueTree/`
  (`.jsone` names), and none is a file in the work folder (no `.asset` anywhere; nothing was extracted or opened). No Lua or `dump.cs` line reads
  `StatementId`, `LastStatementId` or `DGender`. So lines are ordered by id and choices placed by id; that this is the play order is ASSUMED.
- **Task history.** It lists lines of two types, Main (1) and Branch (2) (READ IN CODE `hu_game_common2.lua` 75246-75541; values MEASURED in the host).
- **Hero stories and archive.** A trust story `i` is open at once when `IsDefaultUnlock`, else at the `Trust` of the `TrustReward` row whose
  `UnlockStoryID` is `i` (READ IN CODE `hu_game_common3.lua` 72983-73004, 73255-73320). A text id with several `TextDes` rows keeps all of them in
  list order: the client's full reader walks `GetTextDesConfig(id)` with `ipairs` and shows each title and content through
  `NCDialogueBase:GetText(text, Gender)` (the gender rewrite, then the gender tags; READ IN CODE `hu_game_base.lua` 270598-270700). Its other caller
  shows the first row only, for the icon (`hu_game_module6.lua` 159016-159017). `<player_name>` stays in the text. `ItemStory` content takes the
  append-only gender key.

### The lore part (WEB-4)

- Store version 5 adds `lore_docs` (kind, id, parent, ord, json; kinds `chapter`, `line`, `hero`, `group`, `text`, `item`, `case`) and `lore_plots`
  (plot, chapter, kind, json: the plot head, its dialogue lines in id order and the choices its lines name). A version 1 to 4 file is upgraded in place
  in one transaction (every other table keeps equal rows); a version above 5 is refused. A stored text is `{"en", "f" (only when it differs), "status"}`;
  no source string is kept, and a text that is not shown (a miss or a placeholder) is stored with an empty `en` so no Chinese reaches the cache.
- `.venv/bin/python -m tools.web build --part lore` reads everything through the client (`gamelab.web.lore.read_all`), prints the `--count` lines and the
  row counts, then replaces both tables and the meta key `lore_version` in one transaction: a failed read or insert leaves the old rows. It needs the
  language table (none: exit 2 under `--part lore` with nothing cleared; under `--part all` and the default build one `lore: ... skipped` line and the exit code unchanged) and takes no `--stage`, `--limit` or `--hero` (exit 2). Lore is pack-dependent: `--rebuild` clears nothing before the read (the part replaces its rows in one transaction, so a failed read keeps them), except on a cache
  of another pack or engine, where it clears every part, as for the others. A stored `lore_version` that differs clears the part with one line. `--part all`
  builds lore last. The server reads only `site.db` and never loads lupa.
- The link keys of the lore texts are resolved as the skills part does (`SkillKeywords`, `UnitAttr`, `HyperLink`: `HandleHyperlinkClick`,
  `hu_game_base.lua` 269773-269973) and stored as `lore_docs` rows of kind `link`. The lore part never writes `glossary`, and a skills rebuild
  (which replaces `glossary` whole) never touches `lore_docs`, so neither part removes the other's entries; `build.load_lore_links` (lore pages: the lore row wins a shared key) and
  `build.load_site_links` (skills pages and `/glossary`: the skills row wins) merge them for the pages.
- Choice ids that no dialogue row names are counted in the build output and not stored.
- **Hero stories read the unlock from the client.** A story's stored `trust` is `ed.TrustUtils.GetStoryUnlockTrustNeed(hero, position)`: the `Trust`
  of the `TrustReward` row whose `UnlockStoryID` is the story's position in the hero's list, 0 when no row names it (READ IN CODE
  `hu_game_common3.lua` 72983-73004). A story is open from the start when `IsDefaultUnlock`.

### The lore pages (WEB-4)

| Page | Shows |
|---|---|
| `/lore` | what this side of the site is, then each part that has a page, with a sentence and no count; a signed-in reader also gets the hero stories and the unlisted dialogue |
| `/lore/archive` | the gallery groups under their zone, with their text, page and item-story counts; a group that holds nothing says "no text" and is no link |
| `/lore/archive/<group>` | the group's name and zone; every text of the group, named by the title of its first page (in the client's list order), and its item stories; an unknown group is 404 |
| `/lore/cases` | the investigation log: case name and text |
| `/lore/story` | the chapters with the count of their story parts, then the groups of the other conversations |
| `/lore/chapter/<id>` | the chapter's name and texts, its parts by type (Main story, Branch stories, Other parts) in stored order, and in a closed fold the parts with nothing to read ("no text" or "not translated"), which are no links; an unknown chapter is 404 |
| `/lore/line/<id>` | a story part: its steps in stored order (texts, then each conversation with its summary, dialogue and the text shown when it is skipped), and the previous and next part that has a text; an unknown one is 404 |
| `/lore/talk/<chapter>/<kind>?page=N` | the conversations no story part lists, in plot-id order, 50 a page, with their dialogue; the chapter is `0` and kind `-` is "Without a kind"; a pair that holds no such plots, or a page that is not a whole number from 1 to the last page (`0`, `-1`, `x`, past the end), is 404 |
| `/lore/plot/<id>` | one stored conversation; a plot that is not stored is 404 |
| `/hero/<id>`, "Stories" | the hero's stories in the client's order, each with its unlock: "open from the start", or "opens at trust N" |

- `?g=f` shows the female text where the client's differs (`<male>` and `<female>` tags were resolved by the build); any other value shows male. Every link
  carries the choice; the switch stands only on a page with a text that differs (`lore_pages.differs_by_gender`).
- **Names.** Heading and tab hold the name of the chapter, part or group. Without one it is counted in stored order: "Chapter N, part M", "Text N", "Case N". A
  plot has no name in the client: it is "Conversation <plot id>". The words for the kinds of conversations are our reading (`lore_pages.KINDS`, ASSUMED).
- **The way back** opens the page that holds the row, at the row: `#line-<id>`, `#chapter-<id>`, `#group-<key>`, `#plot-<id>` with the page number of a list.
- A text whose status is not `en`, `split` or `plain` shows "not translated", never its source (on a hero's page "not translated in the language table"). An
  empty title is left out and is not a miss. A hero with no story row, or an empty list, shows "no stories in the cache". With no lore rows every page says that
  nothing is stored, and names `tools.web build --part lore` under Details, but not to visitors.
- Rich text is `richtext.to_nodes` (rules table above); `<link=KEY>` keys resolve against the glossary and the lore part's link rows. A link to an entry that
  is only a title (no picture, three words at most: `hero_pages.explains`) is its text alone.
- Sentences with a number take it from the stored rows and the rendered pages; none states a fixed count.
- **The check line**: `tools.web check` prints `lore: hero stories S of T on H of P hero pages; archive A of B pages of C texts; item stories I of N;
  cases K of M; markup: U unknown tags; links: R of L keys resolve`. S, A, I and K count texts in English (status `en`, `split` or `plain`); T, B, N and M
    are the stored totals; H is the hero pages (of the P heroes with stories) whose page holds every stored story in both genders. The pages, items and cases are
  counted from the documents of the drawn pages, the stories from the HTML, the link keys from the texts the lore pages show (the one link key of the lore texts is in dialogue, which the story pages show).
  Every lore page is rendered in both genders and scanned for CJK (counted in the `english` line, attributed to `lore_docs.<kind>`). With no lore rows the
  line is `lore: not built: ...` and the check exits 1; a failed page, a block count that differs from the cache, an unknown tag or an unresolved key fails it.

## Reaching the site from your own devices (Tailscale, WEB-12)

The server still binds `127.0.0.1` only. `tailscale serve` on the same machine proxies an https name of your tailnet to it
and keeps the original `Host` header, which the DNS-rebinding check refuses unless the name is allowed:

```sh
GAMELAB_WEB_ALLOW_HOST=box.example.ts.net .venv/bin/python -m tools.web serve   # or: serve --allow-host box.example.ts.net (repeatable)
tailscale serve --bg 8765        # https://box.example.ts.net/ -> http://127.0.0.1:8765, private to your tailnet
tailscale serve reset            # undo
```

- A request is accepted when its `Host` is exactly the name (any case, no port); a POST that sends `Origin` needs exactly
  `https://box.example.ts.net`. No wildcard, no CORS; the CSP and `no-store` are unchanged. `serve` exits 2 for an empty
  name or one with a scheme, slash, space, wildcard, port, or an IP address.
- Use your own name from `tailscale status`; never commit it.
- `scripts/site_restart.py` moves the site's worktree to `origin/main` and starts the site with this machine's Tailscale name, read at run time and never printed or stored; it replaces the hand start above. It builds the React pages there, and says that the site runs only after `/lore` was drawn. Between the stop and the start it waits until the port can be bound, at most `--wait` seconds: connections that were just closed hold it for about half a minute (WEB-17).
- **Do not use `tailscale funnel`.** It publishes to the open internet, and the site shows game data (docs/data-policy.md).
- The layout has a viewport meta tag, and below 40 rem a wide table scrolls inside itself, so a phone does not scroll the page sideways.

## Process safety

- The server binds `127.0.0.1` only; a request whose `Host` is not `127.0.0.1`, `localhost` or `[::1]` with the served port
  is refused 403 (DNS rebinding); no CORS header; `Cache-Control: no-store`; a content-security policy that allows only
  this origin; every game-derived string is HTML-escaped. Only GET, HEAD and the one replay POST (which also checks
  `Origin`, and needs `Content-Type: application/json` else 415; a negative `Content-Length` is 400) are answered.
  The listening socket does not reuse an address, so a port already held on `0.0.0.0` is refused as well as one on
  `127.0.0.1` (test with a `0.0.0.0` listener). SIGHUP stops the server like SIGTERM.
- **The server process never loads lupa or the host.** The engine runs only in the replay child and in `build` and
  `check`. `gamelab/web/data.py` holds pure copies of the functions it needs from `tools.recheck`,
  `tools.stage_pngs` and `tools.lineup` (those modules import lupa), and `tests/test_web_data.py` compares every copy with
  its original; `tests/test_web_server.py` starts a server in a subprocess, serves a stage page with a matched best team, a hero page with its skills and the glossary,
  and asserts that neither `lupa` nor `gamelab.sim.host` is in `sys.modules`. If an original changes, the parity test
  fails: change the copy too.
- Nothing is changed under `gamelab/sim/`, and none of the files whose bytes are in the result key
  (`tools.stage_pngs.code_digest`, `tools.history.engine_digest`).
- `site.db` lives under the main work folder's `web/`; every path goes through `ensure_outside_repo`.

### The story pages (WEB-4)

- **No new rows.** `lore_plots` already holds every plot a step lists, every plot with dialogue and every plot id of a dialogue row (22,146 rows in the
  hot-update cache; MEASURED, 1 run), so `lore_version` stays 1. 21,355 of them have dialogue lines, 791 have none (listed by a step; 25 of those have a shown outline, 6 an outline that is not translated, 760 neither), 545 are
  in no `PlotIndex` plot table; `PlotIndex` lists 25,059 plots, 3,458 of which have no step and no dialogue and are not stored.
- **Order is a reading of the ids.** Dialogue rows are in id order and a choice follows the row whose `ChoiceID` names it; its options list the statements
  that are rows of the same plot (a statement id is a dialogue row id) and omit the rest. No Lua reads `StatementId`, `LastStatementId` or `DGender`; the
  play order lives in the NodeCanvas tree, which the work folder does not hold (ASSUMED). Every page with dialogue says once that the game may play it in another order.
- A speaker whose text is a miss shows "speaker not translated"; an empty speaker shows none.
- Main lines group by chapter and Branch lines by `ZoneGroupID` in the client's task history (READ IN CODE `hu_game_common2.lua` 75246-75541); the cache
  keeps the chapter only, so a chapter page groups its lines by type.

### The other conversations and the story check line (WEB-4)

- A plot gets its chapter from the first story line whose step lists it, so a plot no step lists has none: every talk group is under chapter `0`,
  and the chapter segment is kept for the URL's sake. `/lore/story` lists the groups with their plot counts, so every talk page is linked from it.
- `tools.web check` prints `story: C of C chapters and L of L story lines render; P of P plots on a page; dialogue E of D lines in English` after the lore
  line. P counts **every stored plot** (`lore_plots`), reachable when it is in the document of a line page or talk page, or, for one that holds nothing and that a
  line page therefore leaves out, when its own page says that it has no text;
  the cache also stores the 791 plots a step lists that have no dialogue (25 with a shown outline, 6 with an untranslated one, 760 with neither). E and D are counted from the dialogue rows (`row`) in the documents of the drawn pages, the way `lore --count` counts them (not empty, not plain; English is `en` or `split` and the page shows no not-translated note); a stored row on no page fails the line. The line fails when a chapter or line page does not
  render (an exception in a story page is a `failed:` line), or a stored plot or dialogue row is on no page. `english:` grows by the story pages in both genders.
- The `lore:` line's `links:` now also reads the dialogue, the skip text, the choice options and the story-line texts (stored plots, `line` and `chapter`
  rows), since the story pages show them: the dialogue holds a link key that no other lore text holds.

### Missing texts, branches and outlines (WEB-4)

- A text that is a miss or a placeholder is shown as the not-translated note on the story pages (step story and detail, plot description and outline,
  chapter text and tip). A step or a plot that holds nothing is left out. A plot's outline shows above its dialogue when it has both
  (5,120 plots do, MEASURED); the skip text shows below it. A plot with neither dialogue nor skip text is its summary alone, without a heading or a page linked. Dialogue
  shows each branch row under its option only (nested choices recursively), and an option whose branch rows are all in another plot or missing says so.
- `/lore/talk/<chapter>/<kind>` answers only for a pair that holds plots no step lists; every other URL is 404. A list has its pager above and below: previous,
  next, first, last and every tenth page.

## Zone group and dialogue outside the index (WEB-7)

- **Zone group on every stage page.** `tools.web build --part stages` stores every `ZoneGroup` row as one JSON meta key, `zone_groups` (`{"<id>": {"name", "status", "season"}}`; the name only for status `en`, `split` or `plain`, so no Chinese is stored) and prints `zone groups: N rows, named K`. `store.py` does not change; `--rebuild --part stages` removes the key and `--part heroes` keeps it. A stage page and a line page show the stage row's `ChapterID` as:

  | Stored state | Shown |
  |---|---|
  | chapter is None | `no chapter id` |
  | meta key absent (older cache) | `chapter <id>`, as before |
  | id not in the dict | `chapter id <id> (not a zone group id)` |
  | in the dict, name shown | `zone group NAME (id N)` (name HTML-escaped) |
  | in the dict, name not shown | `zone group N (name not translated in the language table)` |
  | both seasons known and different | the above plus `; a zone group of season X, this stage is season Y` |

  The stage page has it in "About this stage" (`about.zone` in its document: the id and `same`, `other` or `unknown`), followed by the note: "our reading of the stage row's ChapterID (ASSUMED: no client script reads it)". The line page lists each distinct label once.
- **Dialogue outside the index.** `tools.web build --part lore` also reads the 3,089 dialogue rows (396 conversations) that sit in a config file but not in `DialogueTextIndex` (`gamelab.web.lore.read_unlisted`; the rows come from the file tables through the same `two`, `rich` and `make_text` steps as indexed rows, since the client's `GetDialogueTextConfig` logs an error and returns nil for an id the index lacks, READ IN CODE `hu_game_base.lua` 163384-163437). They are stored as `lore_docs` rows of kind `unlisted` (one per plot) and one `unlisted_summary` row, in the lore transaction; no schema or `LORE_VERSION` change, and never in `lore_plots` (so the talk pages, `/lore/plot/<id>` and the `story:` line do not change). That the season is unreleased is ASSUMED: the file's numeric suffix is the id of the `Chapter` row whose `SeasonType` is one above the pack season (MEASURED).
- **Pages.** `/lore/unlisted?page=N` (50 plots a page) and `/lore/unlisted/<plot>`, linked from `/lore`. Every `<h1>` begins "Not yet listed in the game" and on a list every heading ends "(not yet listed in the game)". A plot that also has indexed rows links to `/lore/plot/<id>`.
- **Check lines** (counted from the rendered pages): `regions: N of M stage pages name a zone group (I ids, K named); the zone group's season is the stage's on S of M` and `unlisted: R of R rows outside the index on a page (P of P conversations); English E, plain L, not translated N; marked on K of K pages`. Either line fails the check when its rows are not built (`regions: not built: ...`, `unlisted: not built: ...`).
- **Check strictness.** `regions` also fails on an empty `zone_groups` key, on groups with no shown name, and on a page whose `data-zone` is not the stage's stored chapter; the build prints `zone groups: 0 rows: ...`, exits 1 and keeps a good stored key. `unlisted` needs in the document of every page the expected plots (one on a plot page, the page's plots on a list page) and the stored rows of those plots, in both genders; the `lore:` line's markup and link counts now include the unlisted texts (unchanged on the real pack: 0 unknown tags). The `english:` line's page count rises by 808 (the unlisted pages in both genders: 15,031 on the real pack).

## Search (WEB-5)

Search over the site's English text: `/search?q=&kind=&page=`, a box in the nav of every page, built from the rows already
in the cache. Counts only below (MEASURED, 1 run, hot-update pack).

- **Store version 7.** It adds one FTS5 table, `search(kind UNINDEXED, url UNINDEXED, title, body)` (tokenizer `unicode61 remove_diacritics 2`, prefix
  indexes of 1, 2 and 3 characters), and the meta keys `search_version`, `search_source` and `search_built_at`. **Code from before this branch
  cannot open the cache once it is upgraded to 7** (it accepts versions up to 6 and refuses 7 with "move the file aside"); keep a copy of `site.db` if the
  older branch is still needed. A SQLite without FTS5 makes the upgrade raise `StoreError` naming FTS5 and leaves the file as it was (the `.venv` Python
  3.12 and uv's 3.11 both have SQLite 3.54.1 with FTS5).
- **Upgrade rule (as WEB-2).** Only a command that writes upgrades a file: `build` (any part) and `account` once it has measured. `serve`, `check` and the usage
  errors open it with `upgrade=False`, so a version 1 to 4 file still becomes 5, and a file at 5 or 6 is not touched; `/search` on such a file says the cache
  has no index and names `tools.web build --part search`, and `check` prints `search: not built: ...` and exits 1. `build --part search` upgrades an older file to 7.
- **Build.** `tools.web build --part search` makes only the index; it reads no pack or engine, so no staleness gate applies, and `--stage`, `--limit` or `--hero`
  exit 2 before anything is upgraded or cleared. Every other build that ends with exit 0 or 1 ends by rebuilding the index and printing `search: D docs in T s`
  (`--part all` builds it last). The whole table is replaced in one transaction, after every document is made; a failure (a stored row a page rule cannot read, or a
  document with a CJK character) prints one line, keeps the old index and what the build itself stored, and makes the exit code at least 1. `--rebuild --part search`
  clears nothing before the new rows exist. `tools.web account` writes no source of the index (`account` rows are never indexed), so it does not make it stale.
- **What is indexed.** One document is `(kind, url, title, body)`; each text goes through the helper its page uses and is stripped to plain text, so an indexed
  text is what its page shows (a miss, a placeholder or an empty text is not indexed; control characters are removed).

  | Kind | One document per | Page |
  |---|---|---|
  | `hero` | hero (title and description; a hero with no shown text has its name only) | `/hero/<id>` |
  | `skill` | hero: skill names and `ep` texts, each distinct text once, and the season skills | `/hero/<id>#skills` |
  | `glossary` | keyword with text (picture-only and no-text keys are not indexed) | `/glossary#k-KEY` |
  | `stat` | attribute with a shown name: name and description | `/stats#attr-KEY` |
  | `guide` | section of `/guide`, and the default `/synergy` | `/guide#sN`, `/synergy` |
  | `chapter` | chapter: its text and tip (its name is in the title only: the chapter page does not show it) | `/lore/chapter/<id>` |
  | `line` | story line: step stories and details, plot summaries (a line with a shown name and no body is a document of its title) | `/lore/line/<id>` |
  | `story` | hero with stories | `/hero/<id>#stories` |
  | `archive` | archive text, item story, case; one document of the zone headings | `/lore/archive/<group>#text-N` or `#items`, `/lore/cases#case-N`, `/lore/archive` |
  | `dialogue` | stored plot with a shown row: `Speaker: text` per row, the options of the choices its rows name, the skip text | `/lore/plot/<id>` |
  | `unlisted` | plot outside the index; the title ends "(not yet listed in the game)" | `/lore/unlisted/<id>` |
  | `stage` | stage and stage line: line label, stage number, each distinct enemy name, zone group name | `/stage/<id>`, `/line/<id>` |

  **Not indexed:** the labels of attribute groups and artifact names (no page of the index holds them as text of their own). A text that differs by gender (`?g=f`) or by season state (`?text=mn`) goes into a second document at the variant URL holding only the differing texts; no text is
  in two documents. The result page labels them "(female text)" and "(text outside the season)". A plot with only a skip text, or only hidden rows, has no document.
  Document counts: 35,111 in all (hero 137, skill 270, glossary 56, stat 62, guide 8, chapter 13, line 745, story 135, archive 550, dialogue 21,901 of which 702
  are female variants, unlisted 399, stage 10,835); 115,488 shown dialogue rows, all indexed. The CJK test is `gamelab.names.CJK`; full-width punctuation inside
  English text (`！`, `？`, `￥`) is not CJK, so those documents are indexed.
- **Query rules.** `parse_query`: the first 200 characters, split on whitespace, control characters removed, terms with no letter or digit dropped, the first 8 kept;
  terms repeated (any case) are dropped before the cut, so `a a a a a a a a` is the query `a`; each term becomes the quoted word prefix `"term"*` (a `"` doubled), but a term with punctuation inside it (`valen's`) is the exact quoted phrase with no `*`, so it does not match `Valen: Safe`; all terms are required, so no user character is FTS5 syntax. Ranking is `bm25` with the
  title weighted 8 to 1, then rowid; the snippet is FTS5's, 16 words, hits marked with two control characters, at which `search_pages.marked` cuts the text into pieces; React escapes each and draws a hit as `<mark>`.
  The kinds are links with their hit count, "All kinds" first; a kind with no hit says how many the others have. Without `kind` the page shows the best 5 of each (`find_top`, ranked in one pass); with `kind`, 50 a page. A page number that is not a whole
  number from 1 to the last page is a 404. The query is echoed escaped.
- **Lock.** `/search` runs under `app.lock` like every other page: it reads the one shared SQLite connection, which is opened for threads but not safe to use from
  two at once. A query takes about 13 ms on the real index (MEASURED, 3 runs, whole page): the fixed check queries at most 87 ms, but the worst a reader can ask is `t a s i w h o m` (eight one-letter prefixes) on the last page of `kind=dialogue`: 849 ms; its first page takes 130 ms. Repeated terms are dropped first (`a a a a a a a a` is the query `a`, 66 ms), so the cost is the number of different terms and how deep the page is.
- **A banner** says the index is older than the cache when the stored `search_source` (the row counts of the source tables, `built_at` and `synergy_store`) differs
  from the cache now, and another banner when the stored `search_version` is not the indexer's own; the check fails on either.
- **A failed index step** prints whether the old index stays (it has N docs) or is gone because a rebuild or another pack emptied it first. A cache without FTS5 makes `build` and `account` print `web: ...` and exit 2 with the file unchanged.
- **The check line.** `search: D docs (hero H, ..., stage N); dialogue rows indexed X of X shown; sample M of M results open a page that holds every line of their body; slowest of 8
  fixed queries T ms; docs holding CJK 0`. **X** counts the shown dialogue rows of the stored plots (the pages' own rule) that have their `Speaker: text` line in their
  plot's document (and their female line in the `?g=f` one). **M** is up to 25 documents of each kind, evenly spaced by rowid, with a body: `server.route` answers 200
  and the page's plain text holds every body line of the document (a dialogue line is also accepted without the colon the page does not print), and an `#anchor` is an `id`
  on the page. **T is the whole `/search` page** (the query, the top 5 of each kind and the stale check; what a reader waits for), not `find` alone, for 8 fixed queries
  (`the`, `and`, `you`, `with`, `will`, `not`, `a`, an invented word), the best of 3 runs of each so one busy moment does not fail the check. The line also rebuilds the documents from the cache (`search.docs`) and compares them, as `(kind, url, title, body)` rows, with the stored ones, and fails on a kind that has shown text in its source tables but no document (the check reads those tables on its own, not through the indexer's rules). The line passes when the index
  is built and made from the cache as it is now, with the version of the indexer, no document missing or extra, X equals its total, M equals its total, T is under 200 ms and no document holds CJK; otherwise it prints `failed: sample:
  <url>: <why>` lines, `search: not built: ...` or `search: the index is older than the cache: ...`, and `check` exits 1. The `english:` line does not count the search pages.
- **Sizes** (MEASURED, 1 run): the index is 14.8 million characters; the cache grew from 170.0 MB to 221.6 MB (+51.6 MB). Building it takes 3.4 s.

## Stage board (WEB-9)

Since WEB-13 the stage page shows a picture of the team first; this board is its `?view=board` view, and the default view when there is no picture ("Stage page (WEB-13)"). `pages.stage_doc` gives the facts and `webui/src/parts/Board.jsx` draws them as inline SVG: a square with a number is an own unit, a dashed one with a letter an enemy (A to Z, then AA). The list beside it (`parts/Formation.jsx`) has the portrait, the name, the square and the level of each, and the link to the hero's page, so no name has to be read on the board. The pieces:

- **Positions.** Enemies stand on the cell the engine's first tick stored; the team on the squares of its saved placement (`squares` key). A team saved without squares shows the list with "Square not saved"; nothing is guessed. The camp pets are the ones the picture draws (`stage_cards.board_units`, the decision of `tools.redraw_cards.played_pets`, WEB-14), on their square when the heroes stand on theirs, else in the list only. When the pet or its square is not known the list says so. A stage with no winner shows the enemy board and the 13 squares empty.
- **Portraits.** `build --part stages` stores the `art` key (`gamelab/web/art.py`: paths, version, level base); `/art/<kind>/<id>` (`unit`, `faction`, `fairy`, `frame`, `strip`) serves the PNG through `art.png_file`, which `/pic/<key>` shares: a file must be under the art root (a symlink out is refused), at most 4 MiB, at least 24 bytes, start with the PNG signature and have `IHDR`. A cache without the key draws frames without images, and "About this stage" names the build. The page modules import no PIL; the thread that draws the team pictures does (`tools.share_card`, WEB-13).
- **Which team.** `/stage/<id>?file=<name>&rank=<n>` (the replay API's keys) draws another saved team; both keys or none, else 404. A key with an empty value counts as not given (`?rank=` and `?file=&rank=` draw the best team; `?file=a.json&rank=` and `?file=&rank=1` are 404): the server drops blank values for every route. `/stage/<id>?team=<token>` stands alone (with `file` or `rank` it is 404): the token is 12 hex digits of a hash of the file name and rank (`pages.team_token`). The "Saved teams" table has no file name; a row links `?team=<token>`, and the drawn team says "Shown above" (`data-drawn="<token>"`). The replay button carries `data-stage` and the drawn team's `data-team` token, and the replay API takes `{"team": token}` (or `file` and `rank`). When a replay is done the script swaps the first card, its test battles and the Saved teams table from that team's own `?team=<token>` page, never from the page's own address (on the plain address the server draws the best team, which may have changed), and folds stay as the reader left them; if the best team is no longer the one on view, one line links to it ("Another team is now the best one: show it.").
- **Numbers.** Health, attack, damage and every other value from 1,000 use `board.short`. An enemy's line has its health and attack; its fold has the other stats that the cache has a name for, and one sentence names those that are 0.
- **The check's board line.** It compares the document of each page with a source the page did not compute (the cache rows, the saved winner, the art folder, and for two meta keys the pack), and draws every page once with the renderer. What React makes of a document (where a cell stands, the letters, the words for a screen reader) is tested in `webui/test/render.test.mjs`.
  - Enemies: each enemy's id and cell against the cache's lineup, in order, and the squares against the saved `squares` key.
  - Files: every enemy and every unit of a team needs both its portrait and its faction file in the art folder; portrait and faction URLs are compared with the art map, and names with the names table.
  - Teams: the units of the first card against the winner's units in order and against the saved squares (ids, places, portraits, factions, names), and the Saved teams rows against the candidates. A page with no saved winner must show no team. For each saved winner the read model's units must be the winner's (hero order, and the saved slots when there are any). A team counts as "squares not saved" only when it has no saved slots, no stored battle matched and no unit has a square; every other team must have a square for every unit, on the board.
  - Pack: `tools.web check` also passes the pack's art map and squares (`tools.web.pack_board`, the function the build stores them from) and compares the cache's `art` and `squares` keys with them. `run_check` called without a pack compares nothing (most tests call it so).
  - A team with no stored battle (the verdict is not `matched`) is read from its saved order and slots alone: the read model lists its heroes only, with the squares of the first slots, so the check compares them with the heroes' part of the slots (`slots[:heroes]`; the slots beyond are the subordinates' and pets'). Such a team shows its heroes and its camp pet, without second units, until its battle is in the store.
  - A cache without an `art` or `squares` key is named as not built.
- **Not read by the check.** The line makes no claim about these; a test covers an item only where one is named (tests opened, not guessed):
  - the first card's wins, latest check and damage (`StageCard.test_subline_shows_wins_now_and_short_damage_and_the_status_without_a_winner`);
  - the artifact ("No artifact" only when the record shows none, "Artifact not recorded" when it does not say: `StageCard.test_artifact_none_with_and_without_the_template`, `test_artifact_icon_only_when_its_file_exists`);
  - the replay button's team token (`Teams.test_both_keys_draw_that_team_and_the_button_carries_its_file_and_rank`); a hero without art as an empty frame (`Teams.test_a_candidate_with_no_run_has_no_button_and_a_chip_without_art_is_text`);
  - whether the `/art/` route answers: the check reads the art map and the files on disk, never the route (`ArtRoute.test_every_kind_is_served_as_png_with_its_bytes` and the other `ArtRoute` tests cover the route);
  - the `?file=&rank=` views for everything but levels and frames: the `board:` line draws the best team only (the `levels:` line of WEB-10 reads every saved team's view) (`Teams.test_both_keys_draw_that_team_and_the_button_carries_its_file_and_rank`, `Teams.test_blank_keys_count_as_not_given`);
  - a unit with no English name is "an unnamed unit", never its codename (`StageCard.test_a_unit_whose_status_is_not_en_shows_its_codename_never_han`);
  - pet ids, and the squares of a matched team without saved slots: both come from the stored battle through the read model, and the check has no second source for them;
  - no test found for: the Saved teams table's Now and Damage columns, chip pictures with art, hero links, a Saved teams table on a stage with no candidate, the enemy lineups against the pack (that is the build, which takes minutes), and whether a browser paints the markup (the screenshots are the check for that).
- **Levels and quality frames (WEB-10).** The list beside the picture or the board shows them for the heroes of the drawn team; see "Hero levels on the stage board (WEB-10)" below.
- **Check line** (counted from the rendered pages, printed last): `board: N of M stage pages draw every enemy of the lineup on the hex board; portraits X of Y enemy tiles (not in the art folder Z); team row on R of W pages with a saved winner; team on the board T of W (squares not saved S); own tokens on their cells P of Q; saved teams table on A of B stages with a candidate`. It exits 1, with a `failed:` line before it, on: a cache with no `art` or no `squares` key (`not built`); a page whose enemy tokens, hexes or squares differ from the cache (id or place); a unit whose image, faction image or name is not the unit's; a shown unit with no portrait or faction file in the art folder (so Z must be 0); a page with no saved winner that shows a team; a winner page whose team row is not the winner's units in order; a team whose own tokens differ from the units on saved squares; a saved team whose read-model units are not the winner's (order or squares); a team saved with squares that are not all on the board; a Saved teams table that is not the candidates; and, in `tools.web check`, an art map or squares that are not the pack's.

## Hero levels on the stage board (WEB-10)

What the page shows. Each own hero of the drawn team gets "level N" in the list of its units and a
quality frame around the portrait. Pets, subordinates and enemies get neither. `N` is `tools.formation_card.display_level`
(the share card's own function) of the record's level and season level and the art map's level base (the `art` key's
`level_base`); under an attribute rule whose season-growth flag is false the season level counts as 0, because the
engine plays it so (MEASURED; that the game's own screen shows the same number
there is ASSUMED). The frame is `/art/frame/<quality>` when the file exists, else none.
A hero with no record shows neither and the page does not guess one. A cache with no art map shows neither and no sentence.

Which records. `gamelab/web/levels.py` (`team`) picks, in this order, `battle`, `login`, `captures` or `newest`, and the
page prints one sentence in "About this stage" with the tag in `data-levels` (`none` when there is no login list or the rule has
no flag in it: the sentence then says so and no tile shows a level). The wording is in `pages._levels_text`. A stored
battle's hero records are read without protobuf (`gamelab.wire` with the field numbers stored in the login list), because
the server must not load the host. READ IN CODE: `levels.team`, `pages.team_levels`. When a team resolved to `newest`, its
own records are not held and the sentence says why (a what-if, no `account` key and no usable folder, a login not in the
list, a capture folder the file lists with no login in the list, logins that differ for a hero of the team). `captures`
needs a login in the list for every folder the result file names, because a login of one folder alone can hold other values
than the team was played with. When the team has a stored battle and the file has a non-empty `what_if`, the sentence says
the records are the login's roster with upgrades applied (`levels.team` returns `what_if`).

The login list. `tools.web account CAPTURES...` stores every login of the account in the capture folders and the account
folders as meta key `account_levels` (JSON, no uid; the rosters are stored once each) in the same transaction as the account
rows, and prints `levels:` (how often the engine played the login's level, season level and quality) and `logins:`
(counts). Account rows are now version 2: `level`, `epLevel` and `quality` are the login's and `played` holds what the
unit had. `/account` refuses rows of another version and names the command in Details; the hero page says
the same in place of its account section. Pass every capture folder on each run: the stored list is replaced, not added to, so a run with
fewer folders drops the logins of the others, and a team whose file lists a folder with no login then resolves to `newest`
(with the reason on the page) instead of showing another folder's values. Run it again after every new capture. A cache that still holds version 1 rows makes the check's `roster:` line fail until it is run once; a cache with
no `account_levels` key makes `levels:` print `no login list in the cache` and pass as long as no tile shows a level or a
frame. The store version is unchanged (7).

The folders and the exit code (WEB-17). Without `--account-from` the command reads the folders of `tools.web roster`
(`_roster_folders` in `tools/web.py`): the captures, `records/sessions`, `modes/state` and `snapshot/streams`, minus
offline-server runs. The season power is compared as two whole numbers, the engine's from a ceil (READ IN CODE) and the login's probably too (ASSUMED): a hero that is one off agrees with the login
to its last digit and is counted as `off by one`, however far the engine's value before its ceil is from the whole number
between the two (the largest distance is printed, and each row keeps its own as `gap`); two or more off is an `other miss`. How the server reaches its number is
not known, so no limit on the distance is set. Exit 0: written; 3: written, and some hero is two or more off (one line on
standard error); 1: not written (a hero failed twice, or the newest login is not the one probed); 2: bad use, or a cache that
cannot take it.

The check's `roster:` line (printed before `levels:`). `roster_lines` reads the document of `/account` (`roster.heroes`), draws it once and compares every row's quality,
level and season level with the newest roster of the login list, which the rows did not come from. The shape:

```
roster: N account rows of version 2 under rule R; the engine played the login's level A, season level B, quality C of N; /account lists D of N with the newest login's quality, level and season level
```

It exits 1 on: rows of another version; rows with no login list; a page that does not render or a check that raises; a row or cell
that cannot be read; a duplicate, missing or extra row; a value that is not the newest roster's; a name cell whose `/hero/<id>` link
is not the row's `data-hero` hero or whose text is not `hero_pages.hero_label` of it; the first four header texts not being Hero,
Quality, Level, Season level in the order the cells are read; and a newest login in the list whose time is not the cache's
`account_login_ms`. A, B and C are counted and do not fail. With no account rows it prints `no account rows` and passes when the
page lists none.

The check's `levels:` line (printed between `roster:` and `board:`). `gamelab/web/check.py` `levels_lines` renders the page of
every saved team of every stage with a saved winner (the default page for the best, `?file=&rank=` for the others; these
views are not added to the `english:` page count,
and the check switches the picture off while it renders them, so none is drawn for this line) and compares each tile with records it derives itself: the stored
battle's hero blobs through its own query on the history store, decoded by the pack's protobuf class (`tools.web check`
passes the decoder), else the login list by the rules above written out again in the check, then `display_level`. It reads
each unit's level and frame URL and the source of the sentence from the document. The shape:

```
levels: N saved teams on M stages: levels from the stored battle A, the login the file names B, the logins of the file's captures C, the newest login D; shown on X of Y team-row heroes and Z of U board heroes (no record R); quality frames F of G (no frame file H); stored hero records equal the pack schema's decode P of Q and the named login's S of T
```

It exits 1, with `  failed:` lines before the line, on: a view that does not render; a stage with a winner and no candidate; a card whose
units, levels or frames differ from the expected ones (the units read are compared with those the saved winner and the saved squares call
for, so an empty match is never "equal"); a source that is
not the expected one; an attribute rule with no flag in the login list; a stored hero record that the decoder cannot read,
that `levels.hero_record` reads differently from the decoder in any of the nine fields, or that differs from the login its file
names (no what-if) in any of the nine fields. With the pack's
season-growth flags (`tools.web check` passes `account.use_ep_map` of the pack's rules) a login list whose flag for any of them
differs or is missing fails, and the expected level uses the pack's flag; called without them (`use_ep` None) nothing is compared.
"The newest login", "no record" and "no frame file" are counted and do not fail.
No login list passes only when no tile shows a level or a frame; no art map prints `no portrait map` and passes only when none
does. The check takes about 130 s.

Not read by the check (tests opened, not guessed):
- that a person can read the level text on the picture (no test);
- the wording and dates of the levels sentence: `tests/test_web_server.py` `TeamLevels.test_each_source_draws_its_levels_and_its_one_paragraph` and `test_the_captures_sentence_for_several_logins` hold the text, the check reads only the tag;
- the picture's levels (the `formation cards:` line compares those of the best team);
- that the game's own screen shows the same number (ASSUMED);
- the `captures` and `login` teams are compared with the same stored login list the page uses, so wrong values inside that list for an older login are not seen (stored battles and the newest login do have a second source: the history store and the `account` rows);
- the account page's wording, and the `account` command's two output lines (`tests/test_web_account.py`).

## One named account (ENV-2 step 9)

- `account --acct NAME` reads the login through `tools.accounts.read_account` and stores `account_name` (the name, never a uid) with the rows, in the same transaction. A second account replaces the first one's rows and prints `replaced the account rows of NAME`. Two accounts and no choice, an unregistered account when a registry exists, and a capture with no stage battle of the account exit 2.
- `Site` resolves the account at run time from `account_name` and the registry (`gamelab.web.data.resolve_account`): a cache with no `account_name` belongs to the `unlabelled` account, and with no registry there is no filter. It drops saved results that fail `gamelab.accounts.result_is_of`, and its share folder is `share/<name>/` (flat with no name).
- `/account` says "Main account" or "Second account" under its heading, and `Account: NAME` in Details.
- `/account?sort=` takes `name`, `quality`, `level`, `season` and `power`, with `desc=0` or `desc=1`; the head of the sorted column turns it round. "Changes"
  compares the two newest logins of the stored list, "Hired" reads the account's roster file, and how the numbers compare with the game's is in Details.
- `check` prints `saved teams of another account on the board: 0 of N` before the `roster:` line (N is every winning team of the saved results the site holds) and fails on any other count.

## Stage page (WEB-13)

A React page: `pages.stage_doc` gives its document (its nav, dates and heading: `stage_nav`, `season_facts`, `stage_heading`),
`push.stage_facts` and `ladder.stage_facts` those of the plan and of the copied teams, and `webui/src/pages/Stage.jsx` draws them. Two files of
the browser stay: `static/site.js` (run a team again) and `static/stage.js` (arrow keys). The server still loads no Lua.

- **Two views of the formation.** `/stage/<id>` shows the drawn team as a picture (design A, the OPT-56 share card), with a
  "Show the board" link under it and its units beside it. `/stage/<id>?view=board` shows the board ("Stage board (WEB-9)"),
  with a "Show the picture" link; any other `view` value is 404. `?team=` and `?file=&rank=` work in both. The board is also
  what the default view shows when the stage has no winner, when no picture can be made (About: `No picture: <why>.`) and
  while one is being drawn. The page holds no `/share/` link; the route stays.
- **What is on the picture.** `gamelab/web/stage_cards.py` builds the card at request time from the cache files and hands it
  to `tools.redraw_cards.picture`, the one rule (it drew the share pictures); the server loads no lupa, host or protobuf.

  | Part | From |
  |---|---|
  | Units and squares | The stored battle; else the result's own squares; else the squares of the battle template the search started from (the page says so) |
  | Second units | The stored battle; else the card tables, on the result's own squares when it holds them |
  | Camp pet (WEB-14) | The pet the client's rule gives the team's units (`tools.card_rules.camp_pets`), whatever the file or the template holds. Squares: the stored battle's; else the result's own; else, for a file with `inputs.pet_search`, the squares a search starts a pet on (`pet_start`); else the template's, when its pet is that pet. A stored battle from before the rule check can log a pet the engine removed: it is not drawn. No picture when the pet or its square is not known (About says why) |
  | Hero records (tier, charms and the rest) | As the board picks them (`levels.team`); the login list in the cache |
  | Artifact | The winner's; else the stored battle's; else the template's (the line of the artifact says so) |
  | Enemies | The `enemies` row of the cache |
  | Card tables, names, tier frames | `card_tables.json` beside `site.db` and the art folder |

  `build --part stages` writes `card_tables.json` (with the camp-pet rule) and `card_templates.json` (the templates of the
  captures, with their pet start squares). A team with no stored battle needs both, every team the camp-pet rule, and without them the page shows the board and names
  the command.
- **What the web layer changes in the card.** The title is the page's heading and there is no result line (it prints a line
  id, and a new win count would redraw the picture). A unit with no English name is `an unnamed unit`. Hero levels are the
  board's (`pages.team_levels`, which applies the rule's season-growth flag), none where the board shows none.
- **Its name is its content.** `<digest>` is a hash of the whole card and the design version: units, squares, levels, tiers,
  charms, artifact, enemies, title, records source and footer (with the levels' date). Wins, damage, rank and "latest
  check" are not in it. The picture a team had before is removed once its new one exists (`_index.json`) unless another team still has the same picture.
- **Drawing.** On the one background thread of `gamelab/web/mode_cards.py`, when a page first needs the picture. The
  default view waits up to 1.5 s (`PICTURE_WAIT`), then shows the board, says it is drawing and asks for a look every
  2 s; the board view queues the drawing, does not wait, and links "Show the picture". Temporary files carry the process and
  drawer in their names, so two servers on one folder do not collide. Files go to `WORK/share-modes/_stage/<digest>.webp` (WebP quality 80, 1080 px) and are served by
  `/stage-card/<digest>.webp`, outside the page lock, with `Cache-Control: private, max-age=31536000, immutable`; every
  other response stays `no-store`, but for the fonts and the scenery (`/art/scene/`): `private, max-age=86400`, on the hosted copy too.
- **Live.** The body of the page is `<main id="live" data-refresh="30">` (2 while drawing); `static/live.js` fetches
  the page again and swaps it when it changed, keeping the scroll position and the open folds (`data-key`). Pressing "Run
  this team again" marks its output `data-live-hold`, and nothing is swapped from then until the page is left.
- **Check lines.** `tools.web check` renders each stage page as the board view for the older lines, and the default view of
  each stage with a winner for this one, printed after `board:`:
  `formation cards: N of M best teams show the design A picture (the board instead K); P of N pictures open as WebP 1080 px wide; C of N are the card of the page's team (units, squares, levels, artifact, enemies); live area on A of B stage pages`.
  It builds each card again and compares its digest with the URL. It then compares the card's units and their squares with
  the stored battle, else with the winner's squares or the pack's template, the pets by
  `card_rules.camp_pets`, the function the page itself uses (so the check does not test the pet rule; `tools.card_tables --check` does,
  against the client's own function), and the second units by the pack's card tables; every placed unit's cell with the `squares` row; the levels
  with the board view's; the artifact with the page's, else the template's; and the enemies with the cache's row. It fails when a count is not all, when
  a card file differs from what the pack gives, or when a page shows the board for a reason other than the saved result's
  own (a non-empty what-if, which is listed and passes). After `modes:` two lines that never fail count the mode pages'
  pictured teams (with why the others are not) and the files in the picture folder. Not read: how a picture looks, whether
  the scripts run, the cache header and the 1.5 s wait. `tools.web cards` builds the card of every saved team without
  drawing, and exits 1 when a best team's card cannot be built. Its line `pets drawn as played: N of M saved teams` holds the
  pets of each card against every other source the team has: a card drawn from the stored battle against the card the files
  alone give, and the result's own `pets` rows. It counts apart the teams with nothing to compare, and those whose logged pet
  the rule removed: the files alone drop it by the same rule, so nothing is compared. The line `board and picture agree on the
  pets, which one shared rule decides: N of M saved teams` compares the two views, not the rule. A team that differs fails the command and is listed.
- **Updated and old.** A stage re-checked by a new search can hold another search's team in another result file. The
  default view of `/stage/<id>` (no `team`, `file` or `rank`) shows it in a second card under the best, as its own `?team=`
  view draws it (picture loaded lazily; its board while there is no picture). The board view has one board.
  - **The date** of a result file is `runs.started_at` of the run that wrote it (`Site.searched_at`: the newest finished
    lineup run whose `--json` names the file). A file with no such run, or no history store, is undated. An undated file counts as older than a dated one.
    That is ASSUMED: those files were saved before the history store.
  - **The rule** (`data.other_search`): each other file speaks through its first team in the read model's order, unless
    that is the same team as the best (order, squares, artifact, level). The newest earlier one is shown, a dated one
    before an undated one; with none earlier, the oldest later one. Two undated files or two equal times give neither. Which
    team is best stays the read model's order; this code ranks nothing by wins or damage.
  - **Headings** of a card (`tag` in the document, the words in `Stage.jsx`; dates in UTC, and when both cards' searches fall on one date, each
    also says the time, `D Mon YYYY, HH:MM UTC`):

    | Card | `tag` | Heading, and the line under the result |
    |---|---|---|
    | best, the other is earlier | `updated` | Best team. Searched on DATE. |
    | best, the other is later | `best` | Best team. Searched on DATE. |
    | other, earlier | `earlier` | Earlier formation. Searched on DATE. Show this team alone |
    | other, later | `later` | Later search. Searched on DATE. Not better than the team above. Show this team alone |
    | a named view of a team that differs from the best | `saved` | Saved team. Not the best one. Show the best team |
    | one search only | `alone` | Best team |
    | a named view of the best team saved by another file | `same` | Best team |

    An undated search says "Saved before searches had a date."
  - **Check line**, after `formation cards:`: `second cards: N of M stages whose saved results hold another search's team
    show it under the best (earlier E, later L), each the picture of that team's own view; K other pages with a best team
    show one card`, with `(N of them
    has another team, but neither search is dated)` when such stages exist. It derives the expected card with its own query of the history store and its own copy of the rule, then
    reads the document's second card: its tag, its link and its picture's URL against the
    own view's. It fails on a missing, wrong or unexpected second card. A board in its place passes only when the own view
    shows the board for a reason that belongs to that result. Not read: the tags and dates, the second card's units against
    the team's (only the own view's picture), whether that file opens, and the lazy loading.
- **Known limit.** A picture drawn while an art file is missing keeps the fallback shape until the team's card changes.

- **Header.** The link up to the line (on the page of its list that holds the stage), the heading, how fresh the data is, the season and
  Previous, the line's position and Next. The season is the stored title and
  name (one text when only one is kept or both are equal; no line when neither is), plus the dates in
  UTC (`D Mon YYYY to D Mon YYYY`, `from D Mon YYYY` when there is no usable end, none when there is no start). The heading is
  our label (`Season Phantimal Stage 1234`):

  | Kind (`tools.stage_lines`) | Base | "Season " prefix |
  |---|---|---|
  | `regular AFK` | `AFK` | when the season is not the main game's |
  | `regular Phantimal` | `Phantimal` | when the season is not the main game's |
  | `Season Apex` | `Apex` | when the season is not the main game's |
  | `Phantimal Apex` | `Phantimal Apex` | never |
  | any other kind | the kind's text | never |

  A stage with no kind or no number is headed `Stage <stage id>`.
- **Next and back.** The nearest lower and higher stage ID of the same season and line (a stage's number is its ID minus the
  line's first ID plus 1, so ID order is number order; gaps are skipped; MEASURED, 1 query: 10 lines, 10,825 stages, 0 gaps).
  At the first or last stage the button is a disabled `span`. The left and right arrow keys follow the two links
  (`static/stage.js`; ignored with a modifier key, a repeat, focus in a field, a table or a box that scrolls, and while a team runs).
- **Order.** The best team (or the named one) with its result, "Its test battles" with the button that runs it again (where it cannot, the
  reason stands there: `again` in the document), the other search's team, then closed folds: Saved teams, Copied teams, Plan for the stages ahead,
  Enemies, Saved results, About this stage. The open page uses player words.
  "About this stage" holds every internal word: ids, battle group and attribute rule, the
  line label with its tag, the stored seed list, engine and file names, "Match to stored battles", cell coordinates,
  the season's `OpenTs`, `CloseTs` and `ClientCloseTs`, and the notes about missing cache keys.
- **Empty states.** No team: "No winning team yet", with "Not searched yet." or "Searched, and no team wins a test battle yet.", and the board
  with the enemies. No lineup row: the Enemies fold says so and the board has the empty squares. A cache with no `seasons` key: About says to
  run the stages build.
- **Check line** (`gamelab/web/check.py` `head_lines`, printed after `regions:`):
  `stage head: N of M stage pages show their season, line title and number and link the previous and next stage of their line;
  season named on A, dated on B; first or last of a line C`. It reads each page's `season`, `nav` and heading and compares them with the stored
  season row, the stage rows and the check's own copy of the heading table above. It fails on a page that does not match, a
  cache with no `seasons` key, and a key with no kept name.
- **Not read by the check.** The CSS, the arrow keys, the folds, the
  panel texts and the replay button's words. Tests cover the folds and texts (`tests/test_web_server.py` `Panels`, `StageHead`).
- **The `seasons` key.** `build --part stages` stores `{"<season type>": {name, name_status, title, title_status, open, close,
  client_close, main}}`; a table that does not load leaves the stored key as it was and the build exits 1.

## Game modes (WEB-12)

`/modes` and `/modes/<account>/<result>` show the saved results of the searches for Dream Hunt, Dream Realm, Dura's Trials, Legend Trial, the Union Campaign and Primal Lord, and the lineup to copy into the game. The nav has a "Modes" link. `gamelab/web/modes.py` lists `WORK/modes/<account>/*.json` and reads the files on every request (no build, no restart: a result a running search just saved shows on the next load); `gamelab/web/modes_pages.py` makes the documents (`modes_doc`, `result_doc`) that `webui/src/pages/Modes.jsx` and `ModeResult.jsx` draw. `/modes` is the first account and `/modes/<account>` another one: a line for each mode with its best team by name (of a tower the highest floor, else the newest result), and `?mode=KEY` opens one mode under the lines, with all its rows and pictures. So the page that is asked for again every 30 s is a few KB while no mode is open, and the refresh keeps the mode, since it is in the address. A result page has the drawn picture, or a board of numbered squares (`webui/src/parts/Board.jsx`), and under it the list with name, square and the link to each hero, and the artifact. Boss names: a Primal Lord result shows its boss's name, because its file saves the boss's unit id (below). The titles of the other modes are under "Words, not ids" below.

- **Shapes read**: a Dream Hunt file (`teams`, `group`, `best_of`, `scores`, `start`, `validation`), a Dream Realm climb file (`boss`, `teams`, `damage` per seed, `validation` with means), and a lineup file (`inputs.battle.kind`, `stages`: `ranking`, `placed`, `artifacts`, read with `data.winners` as the stage pages do). A Primal Lord file (OPT-59) is the one with `mode` `primal-lord`, checked before the other shapes, so a file without that key is read as before: `boss`, `boss_unit` (the boss's unit id), `pool_share`, `attempts`, `teams` (one team: `heroes`, `squares`, `artifact`, `pets` as `[unit id, square]` pairs), `damage` per seed, `stats.expected_best`, `start`, `validation` (`best` and `start`, each with `damage` and `stats`). MEASURED (1 run of `gamelab.web.modes.read`): 26 of 26 Primal Lord files that `tools.primal climb` wrote are read, 17 of them with a `boss_unit`. Its number is the typical best of the day's tries (`stats.expected_best` with `attempts` above 1, else the mean of `damage`), the held-out one when the file validated the team; the group is one boss at one pool share (three decimals), so runs against a boss with different health left are not ranked against each other. The pet's square follows the team's squares, so two placements of the pet are two teams and the pet is drawn on its own square. The title is `Primal Lord: <boss name>`: the file's `boss_unit` is looked up in the names table. A file without the key, or a unit the table lacks, says `name not known yet`. The ids, the pool share and the boss's health are in Details. Anything else, a file that is not JSON (a half-written one), one nested too deeply to read, a mode it does not know, a name outside `[A-Za-z0-9_-]` or a file over 16 MiB is listed in the Details of `/modes` under "Files that could not be used" with its reason; it never breaks a page.
- **Best.** Every team any file scored is one entry, whatever kind of run the file was (a Dream Hunt file holds the searched team and the start team; a Dream Realm climb file the same; a Dream Realm lineup file one team per boss). The same team in several files is one entry. Its numbers are the held-out ones (a validation on other seeds) when any file has them for that team, else the file's own; the row and the card say which ("checked on N other seeds", or "on the N search seeds, not checked on other seeds yet"). Seeds whose battles failed are not counted. Groups: Dream Hunt one week group at one standard level; Dream Realm one boss at one standard level, whatever the file kind (a lineup file's damage is a sum over its seeds and is shown and ranked as the mean per seed); a tower floor (its lineup files, ranked by wins, then mean damage per seed). **Within a group an entry with held-out numbers ranks above any entry without** (the sets of seeds are not comparable); each set ranks on its own numbers (kills then lower time; damage); only an exact tie goes to the later login, then the later file (a later login only has stronger heroes, so it never ranks by itself). An unchecked entry that looks better on the search seeds than the best is listed second with the sentence saying so. Never best: a team with no numbers, a team with a hero the account does not own, a team with a hero whose hire has expired. These are listed under "Other results" with the reason.
- **What a result was played on (WEB-14).** `modes_pages.played` takes the squares, pet and artifact from the first source that has them, and the page says in one sentence which it was: (1) the result file (a placement, or the squares every ranking row has since WEB-14, with the stage's `start`: artifact, level and the field's cells); (2) the stored winning battles of its run ("Stored battles" below); (3) `WORK/web/mode_starts.json`, which `.venv/bin/python -m tools.starts` derives without a battle and which counts only for the file with the same `mtime_ns`; a side file that is missing, half-written or of another version counts as no answer. With none of them the page says "The squares and the artifact of this result are not known yet", draws no board, lists the heroes and the second units the cache knows and, when the file's rule adds pets, names the camp pet that fought or says that none did, by the camp-pet rule of the card tables; it says one may have fought when they cannot tell (a rule no stage uses, tables from before WEB-14). Details gives the reason and the command. A second unit without a saved square on a placed team is named in a note too. The artifact is given by name and level in the text; a level no source holds reads "level not saved". The board and the picture stand on the cells of the result's own field, from the file or from `mode_starts.json` (which holds them for a result it refuses to derive too). Without cells they stand on the stage set only when the cache says that this field has it: the `stage_fields` meta key ({battle group: fields}, `build.read_stage_fields`, written by `build --part stages`), read per field from the pack's config for Dream Hunt, Dream Realm, Legend Trial, the Union Campaign and Primal Lord. A mode does not settle it: some Dream Realm bosses have a field of 10 squares ([sim/rules.md](../sim/rules.md), "Squares of a field"). Dura's Trials are not in the key: many of its fields differ, and `tools.starts` gives their cells. For any other field, and with a cache from before the key, the page draws no board and no picture, says so, and gives the reason and the command in Details. Pets that are not the ones `card_rules.camp_pets` gives the team (when the card tables hold the rule; none at a standard level whose `StdLv` row has `IsBanCampPet`, `std_rules` in the tables) are not drawn: no picture, a board without a pet, and the reason in Details. `.venv/bin/python -m tools.web cards` counts it over the results with a best team: `mode results: N of M results with a best team have every part on the page: squares, board, extra units, artifact, and no pet the rule contradicts; not known U` (it tests that the parts are there, and the pet against `card_rules.camp_pets` and the standard level), where U has squares from none of the three sources, then how many each source gave and the reasons. It reads the stored battles' answers as `serve` last wrote them.
- **Roster and hires.** `.venv/bin/python -m tools.web roster --acct NAME CAPTURES...` writes `WORK/modes/state/roster-NAME.json` (hero ids, hired heroes with their start ts, hire length, artifact ids; no uid or name) from the newest login. A hired hero is usable until `ts + RentDurationDays * 86400 < now`, and with the length unknown every hire counts as expired (READ IN CODE hu_game_common1.lua 282948-282962). The roster file's write is a temporary file renamed over it (a page never reads half of it). The page says which login the roster is from; a newer login is picked up by the refresh below, not warned about. Without the file the page checks ownership against the cache's newest login when the cache is that account's (hires not checked), else not at all, and says so under the account's name.
- **Older teams.** A login alone makes no team old. `today.age`, the rule of `/today`, compares the login of the result file with the time of the last change to each hero, to the artifact and to the parts that count for every team, which the day sheet holds. The state is `current`, `older` or `unknown`, shown as "Current team", "Older team" and "Not known if it is still current", and a note says that something the team uses "has changed", or "may have changed" when the sheet, the login or the artifact is not known. Dream Hunt plays standard levels and is never old. The page shows the day of the heroes; the full login time and the save time of the file are in Details.
- **Extra units.** The first squares of a team are its heroes'; the rest are the heroes' subordinates in hero order (`heroes.subs` in the cache; ASSUMED order) and the pets (each pet carries its own slot). A square with no known unit is drawn as "extra unit" with a sentence.
- **Safety.** GET and HEAD only, the loopback host check, the site's CSP. The URL never reaches the file system: account and result are looked up in the folder listing, and only a listed name is opened from the listing's own path (`../`, `%2f`, a name with `.json`, an unlisted name: 404). The pages refresh every 30 s through `static/live.js` (a same-origin `fetch` and `<script src>`, allowed by `default-src 'self'; script-src 'self'`): it swaps `<main id="live">` when it changed and keeps the scroll position and the open `<details>`. A `<meta refresh>` would lose the scroll position.
- **Roster refresh by itself.** When the saved sessions (`captures/streams/*`, `modes/state/fetch-*`, `records/sessions/*`) hold material newer than an account's roster file and than the last try, `serve` runs `tools.web roster --acct NAME` in a background child (`gamelab/web/refresh.py`, one child chain at a time for all accounts), and `tools.web account --acct NAME ...` after it, which reads the same folders, when the roster's login changed and the site cache is that account's. Local files only: no login, no adb. The page says "Updating your heroes from your latest login" and refreshes every 4 s while it runs; a failure is said in plain words and its stamp is kept in `modes/state/refresh-NAME.json`, so it is not retried until newer material arrives, with two exceptions for the account child (WEB-17): each new server process asks it once more for the same login, and its failure is not told any more once the cache holds that login. Its exit 3 counts as written: the remark stays in the state file and the server log. The server loads no lupa. `tools.web roster` also reads the fetch folders of the work folder by default (`--account-from` overrides), minus offline-server runs.
- **The crystal's square (OPT-76).** In a battle of pattern Defend the engine puts the crystal on one of the player's squares, and the battle ends when a unit of that square dies (`tools.lineup.defend_squares`). `tools.starts` writes the square of every such group of the config into `mode_starts.json` (`crystals`); `modes.read_all` holds every saved team against it. A result with a unit there is listed with the warning "wrong: a hero stands on the crystal's square; do not use this formation", one whose squares no file gives with "squares not known, may be wrong", and neither is ever the best team. A side file from before this key checks nothing: run `tools.starts` once.
- **Stored battles (battle times, recovered squares).** `gamelab/web/battle_facts.py` (evidence in its docstring) asks the history store, read only, through the index `battles_by_uid (uid, grp, rule, result)`: one query per floor, in a background thread, when a result file names a floor not asked about; the answer is folded per team (sorted hero ids) and account state into `WORK/web/battle_facts.json`, which the pages read (no page queries the store). A tower or Union Campaign row says "average winning battle X s" (the mean `battle_secs` of the stored winning battles of that team: more than the file's own test battles, so the number is a different sample; where damage is not the score the fastest win is the best team, but the ranking key in `tools/lineup.py` is unchanged). A result saved without squares gets its squares, pet and artifact back only when every stored winning battle of that team on that floor agrees on one arrangement and one artifact; the page says so, otherwise the answer of `tools.starts` is next (above). A floor is asked again when its result file is newer than the time it was last asked, so a rerun shows by itself.
- **The list (WEB-14).** Every row, also of one floor, of an "Other results" fold and of a multi-field entry, shows the portraits of its team: one line per distinct hero list. `tools.web cards` counts it on the facts of the page: `mode rows: N of N result rows with a team show its portraits`, exit 1 when one does not. A folder of `WORK/modes` is an account when `WORK/keys/<name>.uid` is a regular file (`gamelab/accounts.py`: one file per account; only the names are read, never a content), so `state` and folders of start teams are not listed; without a `keys` folder there are no accounts and the page says so. Under Dura's rows each of its towers in `mode_names` that has no saved result reads "<name>: not simulated yet", and one whose results are all under "Other results" reads "<name>: no saved result that can be played now; see Other results".
- **Floors of one tower in one row.** In Dura's Trials and Legend Trial, neighbouring floors of one tower are one row, with the team's portraits and a link to the first floor's page, only when the heroes, their squares, the pet and the artifact are the same on all of them and the team won every test battle on each. Every other floor has a row of its own with its own count: another square, pet or artifact, a lost test battle, too few fresh battles by the file's own word, or squares or an artifact that are not known. Floors at or below the account's finished floor (`progress` of the roster file, read by `tools.web roster` the way `tools.modes` reads it: the newest `tower` panel reply's `towerEntries`, Dura's `maxFinishedFloor`) go in a closed "Floors you've passed" fold; a run is cut where the finished floor falls; with no progress nothing is folded. The tower id of a range is the `tid` of the `mode_names` towers.
- **Towers are won by speed.** A Dura's Trials, Legend Trial or Union Campaign result says "won N of M test battles, average winning battle X s" (the time when the stored battles are known) in the list, the page head and the picture's line; the damage is in Details. Dream Realm keeps damage. A floor of a run says "The same team won every test battle on floors A to B"; a floor outside a run says nothing of the others. A later check of a floor's team counts instead of the floor's own test battles, whether it went better or worse (`modes.later_checks`): a file in `WORK/lineup` that `tools.lineup --team --slots --flip --json` wrote for the same stage, heroes, squares, login, account state, template and pack, with more battles. A floor that lost a test battle reads the same on `/today`, `/modes` and its own page: its count, "won 5 of 13 test battles". A grouped row shows 48 px portraits side by side (one line also at 390 px, where its cells stack).
- **Check line.** `tools.web check` prints `modes: N of M result files render`: each file is requested as a page (`check.modes_lines`); it renders when the file has no error of its own, the renderer takes its document, and each team has a picture that opens or its units and the reason it has none. A file that does not is named with its reason and the check exits 1; an account's files are read once, and a file that is not valid JSON and was saved less than 10 s ago (a search writing it) is left out and counted (`; S being written, skipped`). Numbers past 1e30 and ids past 2**31 count as not numbers, so no value can overflow a page. Tests: `tests/test_web_modes.py` (made-up ids in a temporary folder).
- **Words, not ids (WEB-12, round 3).** Outside one closed `Details` fold at the bottom of each page, every word is one a player knows: no file name, group, rule, seed, square number, standard level or unit id (a test renders every page from made-up files and fails on any of them). Titles read `Legend Trial: <tower name>, floor 999`, `Dura's Trials: <tower name>, floor 888`, `Dream Realm: <boss name>, Endless` (the top level of a boss) or `..., level 5`, and `Dream Hunt: <the five bosses>` with each field headed by its boss. Damage reads `123 billion damage (average of 10 fresh test battles)` (floors and damage made up). The names are built into the cache by `tools.web build` (the `mode_names` meta key, `build.read_mode_names` / `mode_names_meta`; READ IN CODE configs `DreamBoss`, `BattleGroupName`, `BossRaceSchedule` with the monster of each field via `BattleField` and `BattleMonsterWave`, `Tower` with `TowerFloor`, `IdolTower` with `IdolTowerFloor`; a tower stage id is its range's first id plus the floor offset), translated through `gamelab.names`; the server only reads the key. An id with no name says "name not known yet" and the id sits in `Details`. An account is shown by a label, never by its folder name.
- **Twins, turrets, illusions.** `gamelab/web/extra_units.py` (evidence in its docstring): unit 84 is Elijah (blue ring, left half of the shared portrait) and 5016 is Lailah (pink ring, right half; the rings are on the stage page alone), because the game's art map gives both the same file; Zanie's 5021 and 5027 are "Turret 1" and "Turret 2" with a line that the game does not show which is which; 5013 is "Phraesto's illusion"; any other extra unit is "<hero>'s second unit". The real portrait has blue hair on its left half and pink on its right (tested when the art is in the work folder).
- **Team pictures (WEB-12).** A team with saved squares is drawn as design A, the OPT-56 picture (`tools.share_card.draw` over `tools.card_rules.build_card`), not as the page's own board. `gamelab/web/mode_cards.py` builds the card from the result file, the field's cells and the account's stored hero records (`gamelab.web.levels`, as `tools.redraw_cards` does for a saved result): no battle, no lupa. The config tables come from `card_tables.json` beside `site.db`, which `tools.web build` writes (`build.store_card_tables`). The picture is a WebP named by a digest of the card and the design version, written once to `WORK/share-modes/<account>/` (atomic; `ensure_outside_repo`) on one background thread, and served by `/modes-card/<account>/<digest>.webp` (a listed account, 16 hex digits; outside the page lock and cacheable, as the stage pictures). While it is drawn the page says so and refreshes every 4 s. Shown at most 720 px wide; a fold under it has the file's 1080 px in a box that scrolls. A Dream Hunt page has one picture per field headed by its boss; the boss stands in the enemy strip. A result whose squares are not known draws the team row only, and a cache that is not this account's (the hero records would be another account's) gets the page's own board of numbers, with the reason in Details. MEASURED: the twins have separate battle icons (`Unit.IconInBattle`, `spui_child1_herohead_84` and `spui_child2_...`), so on the picture they are two portraits without cutting the shared one; `card_rules.unit_label` gives Zanie's turrets "Turret 1/2" and Phraesto's second unit "Phraesto's illusion" (`gamelab/web/extra_units.py`). A level the result file does not save draws no "+" on the artifact tab.

## Upgrades (OPT-69)

`/upgrades` says what to spend the season's upgrade materials on. It draws `upgrades/<account>/plan.json` of the hot-update
work folder, which `python -m tools.upgrades all --acct NAME` writes after a login
([docs/sim/optimizer.md](../sim/optimizer.md)). `tools.web serve` sets `app.upgrades_root`; `tools.web check` does not.

- **Order.** Days left, then what to claim, "Buy now, in this order" with the level to stop at, what is not decided and what buying
  everything would cost, what-if battles, what to wait with, what is short and of what, rewards not counted, what you hold, and in a fold the
  records beside your own levels. The commands stand in "Details" at the end and nowhere else.
- **Only "Buy now" is a numbered list.** What is undecided, held or short stands in sections of their own that say so.
- **What you hold** is what is left of each material after every step of the list: the plan's `balance` is taken after its steps (READ IN CODE
  `build_plan` in `tools/upgrades.py`). What the account held at the login is not in the plan.
- **How old it is** is one line under the heading (`upgrades.fresh`, which `/account` uses too): the login it is from, the gravest reason why it may
  be off, and a fold with every reason. The reasons: the plan failed its own check on a step, it is not of the account's newest login (the later of
  the site's `account_login_ms` and the roster file's `login_ms`; the page starts the roster refresh as `/modes` does), so some steps may already be
  bought, its season is not running at the request, or it was made with another pack than the site's. What the plan does not say (its login, season
  or pack) is a reason too. A part that cannot be read is a sentence in its place; the others stand.
- **A plan that failed its check or is of another season** is not to be followed: "No purchase to follow until a new plan is made.", and its parts are
  in one closed fold.
- **A newer downloaded pack** is a line in that fold when the rows a plan reads (costs, income, gates, phases) are the same in it;
  when they differ, or the pack is not decoded, it is one of the reasons above. The tool compares them when it makes the plan
  (`newer_tables`), so this covers packs downloaded before the plan was made, not one downloaded after it.
- **Days left** are counted at the request, from the season's end in the plan (`season_span`). A hosted copy
  says the day the season ends, since it is read on later days.
- **What if.** The rows of a value round are battles with upgrades the account does not have. Each shows its answer. A
  confirmed upgrade that cannot be paid whole is named there with what is short, and is not bought in part; one that
  can be paid but waits behind a better one says that.
- **No plan.** No root, no file, a file `check_doc` refuses, or another account's file: the page
  says that there is no plan, or that it could not be read, with the command in Details; stderr gets one line with the reason.
- **Names** are the game's own, from the language table, written into the plan by the tool. A name with a Chinese character is
  replaced by "an unnamed Phantom", "an unnamed artifact" or "an unnamed item".

## Today (SRV-19)

`/today` says what to play today and with which saved team. React draws it (`webui/src/pages/Today.jsx`) from `today.today_doc`, which reads `today/<account>-sheet.json` of the main work folder,
which `python -m tools.today sheet --acct NAME` writes. `tools.web serve` sets `app.today_root`. The site makes the sheet
again (`gamelab/web/refresh.py`) after a new login and when its first day is not today (UTC).

- **Order.** The line on age, how many targets are ready, jump links, then Play (a card per target, in the order of Home's panel, `today.KNOWN`), Tomorrow
  (a closed fold), Other open modes (a closed fold), Ends soon, Before the reset (what is left to claim), Upgrades (the first steps of `/upgrades`) and Details. A tower's card
  has the team of its first open floor; the teams of the later floors are in its fold. A plan that is not to be followed shows no purchase. Only a target
  without any team has a dashed edge. Every command, id and file name is in Details.
- **The countdown** stands outside `#live` and is `static/reset.js`'s, so a minute changes nothing in what `static/live.js` compares.
- **On a hosted copy** both days stand open under "Planned for DATE", the line on age begins with the copy's date, and no age is counted. `when.js` leads the
  reader on to the second day (DESIGN.md, section 7).
- **A team is for exactly that battle.** The file holds ids only; the teams are joined at the request, by the same boss or
  group and standard level, and only when the account can play them on that day. A floor needs one won battle and Dream Hunt
  one beaten boss; until then the closest try is in Details. In Dream Realm the damage is the score.
- **Old is shown as old.** A sheet without a row for today shows the rows of its last day before today, or of its first day when
  all its days are still to come. The line on age (`today._freshness`) names the login, and one sentence when the page may be off (`today.WARN` has the order);
  its fold names each source, what renews it and every reason (a login from before the last reset, a newer login since, rows or other parts that could not be read). After a newer login, and on
  a sheet of another day, a count is "at most"; of another day only the counts that a week holds are shown. A boss or week whose saved teams were tested at another standard level only shows the newest of them, labelled so.
- **Legend Trial (OPT-75).** A card per season tower that is open that day, with every open floor above the finished one. The
  server's flag tells today's towers; for a day it was not asked on, the weekdays in the tower's own rule text do.
- **Stellar Ascent (OPT-75).** One card for the open phase of the raid, with every floor above the finished one and the date it
  closes. The enemies' standard level changes daily, so only results made for that date count. The finished floor is not in a
  login: it comes from the raid's screen or a stated floor, and until one is there the card says so and holds the command. The card names
  the highest floor with a sure team first, because it also clears the floors below it, and says that no real battle of the mode was
  there to compare with. The search takes a part of the roster, so a lost floor is "not finished", unless the level rule leaves no damage.
- **Primal Lord (OPT-75).** One card for the boss that is open, with the best team over every share of its health it was tested at (one
  of the newest login first) and that share. Its last fighting day comes from the schedule (ASSUMED: counted from the opening day), and
  the card says that it is assumed and that the health left now is not shown.
- **Stage lines (OPT-75).** A card per line in progress: up to which stage there are teams without a gap, the team of the next stage, and
  the next 10 stages one by one with the battles won. A stage is sure by the rule of the towers: every one of at least 3 test battles won.
  Any other winning team is shown as "won x of y test battles, so not ready yet". A line is one target, and ready when the next 10 stages (ASSUMED, a
  day's play) have a sure team of the newest login. An older team stays visible with its login, also when the newest login found none.
  `tools.today at --acct NAME line-N=STAGE` states the last stage finished. A line that was not started is no target.
- **Other open modes (OPT-75).** Every other open entry of the login's schedule by its name, with why it has no card, until when it is
  open, and from when for one that opens before the last day of the sheet ends. Only the types whose own screens and requests start no battle are just
  counted (`tools.today_sheet.QUIET`, READ IN CODE there but for `WebPay`, which is ASSUMED from its name): shops, passes, notices, gifts, votes, pools and most quests. Side stories, the guild vault
  and a page of quests with a hero's trial stages do start battles, so they are listed, as is a type that is not known. An event that the pack in use does not know gets its name from the newest pack in `WORK/packscope/`; without one
  it is "a new event that has not been read yet". Lines of the phase that were not started, lines of an earlier phase, lines the pack does not know, Arena and Union Campaign are named too; no
  schedule entry opens the last two, so the page does not claim that Union Campaign is open.
- **Judged at the time (OPT-75).** The sheet judges every mode at the time it is made, and what has closed since is neither drawn nor counted.
- **A team that must not be used** (a unit on the crystal's square, squares that are not known in such a battle, a hire that ended, a hero that is not
  on the roster) is still shown, with that reason, and is never ready, sure or best; on floors, bosses and stage lines alike.
- **Two levels of a boss.** When the Dream Realm level is not the last, the card also holds the level that a kill opens.
- **Today: N of M ready.** One card is one target, and every other target is named with its state; the numbers are never added up.
  *Ready*: a playable team tested with the newest login, for a tower one per open floor that won every one of at least 3 test battles,
  for a boss one whose search ended by itself; no battle left or needed counts too. *Not finished*: the search ended on its limit of
  battles or before a floor, or it was not a full one. *Blocked*: a full search with the newest login found no sure team (for a stage line: no winning team at all; one that won some of its
  test battles is *not finished*). *Older
  team*: shown in full with its login and that it may still win, and the best team of the newest login beside it. *No team yet*: none, or none that can be played.
  Known limit: a full search whose search over the squares ran into its own limit is not told apart, because the file does not say so.
  Dream Hunt has standard levels, so its teams do not age. The newest login is the later of the sheet's and the result files'. A climb file names
  no login: it gets that of the second machine's run that wrote it, else the card says that the login is not known. `tools.today sheet` prints the
  same as `open targets ready`.
- **A login alone makes no team old (OPT-75).** A result counts as of the newest login while nothing that its team takes into a battle has
  changed since its own: the team's heroes, its artifact, and the player-wide parts that `tools.lineup.refresh_account` takes from a login.
  The sheet's `roster` says since when each of them is as it is (`tools/today_roster.py`: a hero by its whole entry, so a team may be called old
  too often, never too seldom), and its `key` stays the same over a login that changed none of them. A hero or an artifact that is gone
  makes the team old. *Blocked* rests on a search over the whole roster, so it holds only while no hero, artifact or part changed. A result of a login
  after the sheet's, or a sheet without a usable `roster`, brings the plain rule back: only the newest login counts. A result that names no login keeps
  its rule. Sheets are of version 2 since then: the site makes one of an older version again, and until it is there the page shows the old one with a note.
- **The PC's runner (OPT-75).** With a `today/<account>-run.json`, which `scripts/daily.py` writes, a row in the fold of the line on age says
  what the runs on the PC are doing and since when, the run and the last login try; the command that may help is in
  Details. A runner whose process is gone counts as stopped. Without the file, with a bad one, or without a sheet that can be drawn, there is no such row.
- **Where a search starts (OPT-75).** The card of a Dream Realm boss says so when the day's folder has no start file from a shared
  lineup (`tools.starts write`, by the names of its files): from example teams, or from the account's strongest heroes.
- **The plan of the runs (OPT-75).** `tools.today plan --acct NAME` turns the open targets into runs for the PC (`tools/today_plan.py`, its
  docstring has the rules) and ends with `runs: R planned, next NAME; open targets without a recipe: Z`. It knows no mode: how one is
  searched is a recipe in `today/<account>-daily.json`, version 2, which a person writes. A new start, tree or mode is an entry there:

  ```json
  {"id": "dura", "mode": "dura", "when": ["missing", "unfinished"], "class": "must", "minutes": 40, "runs": 3,
   "decided": ["who said that this may run, and what for", "2024-10-01"],
   "argv": ["tools.modes", "dura", "{folders}", "{login}", "--acct", "{acct}", "--date", "{date}",
            "--tower", "{tower}", "--from-floor", "{from}", "--to-floor", "{to}", "--extra", "4"]}
  ```

  | Key | What it does |
  |---|---|
  | `id`, `mode`, `unit`, `when` | 1 to 8 of a-z and 0-9; the row's mode; a pattern on its unit; the states it is for (`ready` only with the class `long`: an improvement run) |
  | `argv` | the command; `{folders}`, `{login}` and `{files:PATTERN}` stand alone, other keys are filled from the run (`acct`, `date`, `name`, `out_root`, `best`, `budget`, `file`, `stem`, `from`, `to`) or the row |
  | `each` | a pattern below the work folder: one run for each file, `{file}` and `{stem}` |
  | `{files:PATTERN}` | every file that the pattern (with keys, below the work folder) finds, in name order; with none it is left out, and so is an option that had only such lists. Put it right after its own option: a flag without a value before it would go with it |
  | `login` | a session folder below the work folder that `{login}` names whatever login is newer; no run when it is not there or does not go to the PC |
  | `cut` | what follows a run that died: `resume` (also without the key) goes on with it, `next` fetches what it has and gives the recipe a new attempt, whose `{files:...}` can find that |
  | `after` | the recipe that needs a `done` run first; with `"mode": null` it is a check, once a day and only when it is needed |
  | `minutes`, `rate`, `min_minutes`, `span` | the longest time; battles a second, for `{budget}`; the shortest time before a close; the most floors of one run |
  | `runs`, `class`, `decided` | the most runs for one target, start file and roster; `must` or `long`; the decision and its date |
  | `tree`, `pc`, `start` | the PC tree, else the file's; `own` or `tree`, whose `scripts/pc.py` is called; options of `pc.py start` (`--unchecked`, `--audit`, `--canary V`, `--needs P`, `--adopt G`) |

  A recipe that cannot be used ends the command with exit 2 and a sentence. A key without a value, a missing start file or a close that is too near is a line for
  the target. Runs are counted for one roster (the sheet's `roster.key`), or for one login when the sheet has none; those of a recipe
  with its own `login`, for that folder. In the plan file each run has `cut` and `login_folder`, the folder that it was given or null.
- **Progress.** A tower's finished floor is the newest of the login, the tower's screen and what the maintainer states with
  `python -m tools.today at --acct NAME UNIT=FLOOR`; the card names the source and its date, and Details has the command. A stated floor holds for its season
  and until a newer login. A higher stated floor
  takes the passed floors off at the next load. A sheet's row of a mode the page does not know is
  left out, and the banner counts it as one that could not be drawn.
- **Sweeps.** Dura's floors that can be swept are named first and need no team ([sim/rules.md](../sim/rules.md), "Dura's sweep").
- **What is not known is said.** A count that was not seen since its reset is "up to". A second banner tells a
  roster that was not read. A target read before the newest login says when.
- **Ends soon** leaves out an event whose next round opens at the same moment.
- **No sheet.** No root, no file, one `check_doc` refuses, or another account's: the page holds only the command, and stderr gets
  one line with the reason.

## Hosted copy (WEB-15)

A copy of the site on the internet, readable with this computer off. This machine renders and encrypts the pages; a Cloudflare Worker
(`hosting/worker/`) serves them. Visitors read the lore and the glossary, everything else needs a passkey. Nothing here holds
the domain: it is a file of `WORK/keys/`.

```sh
.venv/bin/python -m tools.web export [--out DIR]   # render, encrypt and check the copy in WORK/hosting/; uploads nothing
.venv/bin/python -m tools.web publish [--dry-run]  # export, upload, probe
.venv/bin/python -m tools.web gate invite          # a code for one new device, 10 minutes
.venv/bin/python -m tools.web gate list            # the passkeys; `gate remove ID` for a lost device, `gate revoke` ends every session
.venv/bin/python -m tools.web probe                # ask the real site without a session
.venv/bin/python -m tools.web takedown             # delete the site at Cloudflare, at once and without a question
```

| Rule | What | How confirmed |
|---|---|---|
| Format | `hosting/vectors.json`: addresses, packs, encryption. The export and the Worker both test against it | `tests/test_web_export.py`, `hosting/worker/test/` |
| What is in it | Every address reached by links from `/` and every search title, from the site's own router. No file of the work folder is copied | A search title without a page, a page that fails or one that is still drawing fails the export |
| Public pages | `PUBLIC_PAGES` of `gamelab/web/export.py`, rendered a second time by an app that can read three tables and raises for all else. `/lore/unlisted` stays closed: the client has no index for that dialogue | One private use, one link to a closed address, or any script but the date's or form fails the export |
| The check | Every stored file is opened and read, uncompressed, for each value of `WORK/keys/` and each entry of the personal list. No key file or no list: nothing is written | A planted hit is found in every part of the files |
| Two exceptions | A listed decimal inside a longer number, on game-data pages behind the login; a text of the game itself, on the lore pages: a line of `WORK/keys/hosting.allow` whose text is a whole entry of the language table | On any other or unknown page both still count |
| Signing out | `/auth/device`, answered by the Worker after the session check: without a session it is any closed address. The full copy may link it, a public page may not. `/auth/register` has the button too, as it works while the database does not | `hosting/worker/test/pages.test.mjs`, `tests/test_web_export.py` |
| Encryption | Every stored file, public ones too: AES-256-GCM under a key of `WORK/keys/site.cipher`. The nonce follows from name and content, so an unchanged file keeps its bytes and is not uploaded again | Byte-equal second export; a wrong key opens none |
| Folder name | 32 random hex characters in `WORK/keys/site.prefix`; `publish` refuses a copy without it or without a key | `export.deployable` |
| Date | Only in `/static/copy.js`; the reset on `/today` is counted by the reader's browser | One day later only that script and `/today` differ |

**The keys.** `site.cipher` holds a line per key, the last one writes. `publish --new-key` adds one and uploads every file once;
the first publish needs it. Do this when the key file, the token or the folder name may have been seen, not on a schedule.
When the probe is right, `publish --forget-old-keys` removes the older ones here and at Cloudflare; it refuses while a
published file still needs one. Versions kept at Cloudflare stay under their old key: after an exposure delete the Worker, then
publish.

**What encryption does not cover.** Cloudflare, the account and the token: the Worker holds the file keys. A fault in the gate: the
Worker opens files for whoever passes it. It covers files that are served or listed without the Worker. Sizes, and which files
did not change, can be seen.

**What is not printed.** Wrangler's output is captured. `WORK/hosting/publish.log` keeps the last call with every file name, the
domain, the folder name, the ids and the token replaced. The keys go to wrangler on standard input. One exception: a `takedown`
that cannot read `site.host` or `cloudflare.database` cannot replace that value in the log. It then prints wrangler's exit code and
the log's path only; the log is readable by this user alone.

**Files of `WORK/keys/`.** `site.host`, `site.prefix`, `site.cipher` (made by `--new-key`), `cloudflare.account`,
`cloudflare.database` (the id that `wrangler d1 create stage-browser-gate` prints). A missing one ends the
command with exit 2 and its name, except `site.prefix` and `site.cipher`: without one of them the export still runs, and `publish` then
refuses the copy with exit 1 and names the file. Any of them with wrong content: exit 2. Two are optional: `hosting.allow` (the rule
above) and `cloudflare.analytics` (a token that only section 3 of `hosting/after-deploy.md` reads).

**The token** is not among them. It is in the token store ([docs/design.md](../design.md#external-tools)) under the name `cloudflare`:
`scripts/vault.py put cloudflare`. `publish`, `gate` and `takedown` ask for its passphrase once each, `publish --dry-run` and `probe`
never. Exit 2: none is stored, or it has the wrong form; exit 5: a wrong passphrase, or no terminal. A token that is still in
`WORK/keys/cloudflare.token` is not read: store it with `put cloudflare`, then delete the file. `scripts/machine_check.py` names the
file until then, and each other file there with "cloudflare" in its name, such as `cloudflare.analytics`: a token that can only read may
be declared so, with the line that the script gives.

**Set up once.** Node 22.19 or newer. Put the account in `WORK/keys/` and the token in the store first; from the repository root,
where each `w` asks for the passphrase:

```sh
npm ci --ignore-scripts --prefix hosting/worker && npm ci --ignore-scripts --prefix hosting/wrangler
K=../afk-work/keys                        # WORK/keys
w() { CLOUDFLARE_ACCOUNT_ID=$(cat "$K/cloudflare.account") WRANGLER_SEND_METRICS=false WRANGLER_WRITE_LOGS=false \
  .venv/bin/python scripts/vault.py run cloudflare --env CLOUDFLARE_API_TOKEN -- hosting/wrangler/node_modules/.bin/wrangler "$@"; }
w d1 create stage-browser-gate            # the id it prints goes into WORK/keys/cloudflare.database
w d1 execute stage-browser-gate --remote --yes --file hosting/schema.sql    # the tables; again after a change of the file
```

Without the tables nobody can sign in: every sign-in request answers 503.

**The first publish is the switch-over.** Note the DNS records of both names before it (`hosting/after-deploy.md`, section 0). It takes the domain and its `www` name from any Worker that has them, and replaces DNS
records in the way, without asking (READ IN CODE: wrangler 4.177.0 does so when its output is not a terminal). The way back is in
the same file.

**What the copy lacks.** Replay and live updates, the text search (titles only), other levels on `/stats`, pictures of saved teams
other than the best and the other search's best.

**Take it down.** `tools.web takedown` deletes the Worker with its files, versions and secret; a probe that finds a private page
open prints this command. `takedown --database` deletes the passkeys and sessions too. After a deployment follow
`hosting/after-deploy.md`.
