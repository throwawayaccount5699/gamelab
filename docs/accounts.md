# Game accounts (ENV-2)

A tool that picks "the newest login" follows whichever account logged in last. ENV-2 makes the account an explicit
choice; this page is the contract each tool is held to. Which account is used for what is in `NOTES/AGENTS.md`.

## Registry

- One private file per account, `WORK/keys/<name>.uid`, holding the uid and nothing else (mode 0600). The name is the
  file stem: lower case letters and digits, starting with a letter, 2 to 16 characters, not one of `newest login
  template auto none all`. One value per file because the commit check treats each file's whole content as a
  forbidden string; a map of uids would guard none of them (READ IN CODE `scripts/check_no_game_data.py`).
- Non-secret settings by name in `WORK/keys/accounts.json`: `serial` (`host:port` of the emulator) and `unlabelled`
  (true for at most one account: saved results with no account recorded belong to it).
- `gamelab/accounts.py` is the pure part (`load`, `settings`, `pick`, `result_is_of`); `tools/accounts.py` reads the
  captures and has the commands. Messages name accounts, never uids.

## Choosing

- `--acct NAME` on a tool (`tools.accounts.add_argument`). It is not `--account`, which means which player-wide parts
  in `tools/lineup.py`, `share_image.py` and `records.py`. `--acct` with `--uid` is an error.
- No default account and no environment variable. With no choice, the uids in the folders actually read decide: one
  uid is used, several are refused (exit 2) naming the registered accounts and counting the rest.
- An account's folders are told from their frames, never their names: per gate connection, one of three kinds of
  evidence (section "Folder evidence (ENV-3)"): the login or reconnect that opens it, the connection it continues
  from an earlier capture folder, or the player of its own battles. READ IN CODE: work-folder schema
  `cs/conn/conn.proto`.

## Commands

```sh
.venv/bin/python -m tools.accounts list
.venv/bin/python -m tools.accounts add NAME --from DIR      # DIR: a capture or session folder of that account; `WORK/` means the work folder
.venv/bin/python -m tools.accounts set NAME [--serial HOST:PORT|emulator-N] [--unlabelled]
.venv/bin/python -m tools.accounts check
.venv/bin/python -m tools.accounts audit
.venv/bin/python -m tools.accounts adopt NAME [--dry-run]
```

`add` registers from a login or reconnect only (never from a continued connection or a battle), and refuses a folder with no login or with two accounts, a name held by another uid and a uid held under another
name; the same name and uid prints "already registered". `check` counts the capture folders and the session folders
(`lineup.account_folders`, `auto`) that carry exactly one registered account and exits 1 on `mixed` or
`unregistered` folders or a bad registry; "no account evidence" is a folder with none of the three kinds of evidence. `audit` counts the calls of `lineup.read_account`, `arena.newest_login`
and `fetch_records.template`: resolved is `accounts.read_account`, or `uid=` for the other two.

## Contract per tool

| Tool | How it takes the account | What it refuses | Confirmed |
|---|---|---|---|
| `tools.accounts read_account` | `acct`, `uid`, or the one uid in the folders | two accounts and no choice; a name or uid with no login in the folders read | synthetic tests: equals `lineup.read_account` with a uid, key by key |
| `tools.fetch_records plan\|run` | `--acct` required; the template is that account's pair; the session's account in `record_fetch_accounts` (a side table: `record_fetches` keeps main's six columns); `plan` counts only its rows | no or unknown `--acct` (exit 2, before the store or a socket); `--acct` on `check` | tests |
| `tools.fetch_records plan\|run --own` (OPT-74) | as above; a record gets an `own_records` row with the uid only when its first player is that account | as above; a record of another player is counted and never marked | tests with a fake server |
| `tools.fetch_records plan\|run --board` (OPT-74) | as above; the week comes from the login's own schedules, the account's own uid is left out of the lineup requests | as above; `board_entries` and `share_lineups` hold no uid, the record blobs and the raw streams of the work folder do | tests with a fake server |
| `tools.modes fetch run`, `tools.arena fetch run` | `--acct` required; template of that account; arena reads only that account's earlier sessions (`stored_ids(base, uid)`) | no or unknown `--acct` (exit 2); `fetch plan` and `check` need none | tests with fake servers |
| `tools.scrape plan\|run\|where` | `--acct` required; template of that account; its own index `WORK/snapshot/<name>/scrape.db` | no or unknown `--acct` (exit 2) | tests with fake servers |
| every `--live` run | `live_guard`: `locks/live-<name>.lock` beside `keys/`, then `adb connect` (`start-server` and, when it is missing, `wait-for-device` for an `emulator-N`), `get-state`, `shell pidof` when the account has a serial; `expect_uid` = the account's uid | the lock held, the client running, an unexpected adb answer, an emulator that could not be asked whether the game is open, or an adb that is set or found but cannot be used (exit 14); a login reply of another uid (exit 13, 2 requests sent). `--to` runs: no guard, no uid check | tests with a fake adb; `client not checked` when no serial, a `host:port` that is unreachable (not on Linux: refused), or an `emulator-N` that stayed away for the whole time limit |
| `tools.stage_pngs`, `tools.nearby` | `--acct` (exclusive with `--uid`); stage_pngs reads through `read_account` and sets `args.uid`, so every lineup child and `share_image` gets `--uid`; share folder `share/<name>/<stage>`; nearby's `winning_teams` and `read_all` filter `b.uid = ?` and its children get `--acct` | two accounts and no choice (exit 2, before any search); a uid not in a registry that exists (the folder needs a name); no registry: paths, keys and queries as before. The result key is unchanged (`uid` is not a result option) | 3 of 3 real stage keys equal by `--acct` and `--uid`; tests |
| `tools.frontier` (`report`, `levers`, `check`, `rank`, `cheapest`), `tools.modes` (`dream-realm`, `dura`, `legend-trial`, `check`) | `--acct` (exclusive with `--uid`); reads through `read_account`; outputs in `frontier/<name>/` and `modes/<name>/`; frontier's three eligibility rules use `result_is_of` (a result with no account belongs to the `unlabelled` account, to everyone when none is set); modes `account_dirs` uses `split_folders` (a folder with no evidence is kept only when the folders read hold one account, else counted in a printed line); modes always passes `--uid` to `lineup.main` | two accounts and no choice (exit 2); a uid not in a registry that exists; `modes check`: a folder that holds two accounts counts as `no template`; no registry: paths and results as before | tests |
| `tools.arena play`, offline server, `tools.emu` | `play --acct` (login via `newest_login(uid=)`, default folders = the account's own sessions, result JSON gains `account`); `offline.py --acct` goes to `stage.prepare(account=)`; `emu`: the serial of an account | `play`: explicit DIRs of two accounts without `--acct` exit 2; `prepare` never raises, it turns stage battles off with the reason; `emu`: two registered serials and `GAMELAB_ADB_SERIAL` unset exit 2 for every command (import never exits); a serial with no account is used as given; no registry: VM 0 | tests (status mocked) |
| `tools.web` | `account --acct` through `read_account`; `account_name` in the cache meta (no uid); `Site` resolves name, uid and the unlabelled uid at run time and filters saved results with `result_is_of`; share root `share/<name>/`; `/account` shows the name | two accounts and no choice, an unregistered account with a registry, no stage battle: exit 2; a cache with no `account_name` belongs to the `unlabelled` account; no registry: no filter; another account's `account` rows are replaced in one transaction and the run says which | tests |
| `tools.accounts adopt NAME [--dry-run]` | moves `share/<stage>/`, the `frontier/` entries and `modes/*.json` of the one-slot layout under `NAME/` in the work folder in use | an unregistered name (exit 2); a destination that exists is a conflict, not moved (exit 1); a history run holding its lock (exit 1, nothing moved); loose files in `share/` and `modes/state/` stay | tests |
| `tools.lineup`, `share_image`, `records transfer`, `lineup_seeds` | `--acct` (exclusive with `--uid`; `lineup.add_run_options` adds it, so `stage_pngs` and `nearby` take it from there); `lineup.read_account` holds the choosing logic (`pick` between scan and `choose`) and `tools.accounts.read_account` calls it; `print_account` and every error name the account; `share_image` resolves `--acct` to its uid and writes its default output under `share/<name>/`; `fetched_groups(groups, uid)` counts only the groups of that account's sessions (`record_fetch_accounts`); `FROZEN` is empty. `--account newest\|login\|template` is unchanged | two accounts and no choice (exit 2, names only); a named account with no login; `--acct` twice, empty, upper case or all digits (exit 2); `--acct` with `--uid` (exit 2); no registry: paths as before | `audit` prints `16 of 16`; `tests/test_lineup_acct.py` through `lineup.main`, `share_image.main` and `records.main` |
| `tools.check_subs` | `--acct` (required; `accounts.resolve`); the account through `read_account`; plays one battle per hero with a subordinate; no uid in the output, writes nothing | no `--acct` or an unknown one (exit 2); no template (exit 2) | subordinate units on the square the request gave: 4 of 4, MEASURED (OPT-58) |

## Folder evidence (ENV-3)

One TCP connection to the game gate is often cut into several capture folders, so a folder may hold a connection's
middle with no login in it. Evidence is per connection segment (a stream file pair `<n>_<client>-<server>_<up|dn>.bin`
with timed replies); a segment with a login or reconnect uses that alone, any other one uses the union of the other
two kinds. If they disagree the folder is mixed: left out for every account and `check` exits 1.

| Kind | Rule | Where it is read | Confirmed |
|---|---|---|---|
| Login or reconnect | the uid of the `sdkLogin` reply or of the `Up_Reconnect` request; authoritative when present | the segment's own streams | ENV-2; 58 connections (MEASURED) |
| Continued connection | the nearest earlier segment with the same endpoint pair, whose last `cliSeq` is below this one's first and whose last reply time is not after this one's first; its uid, followed back to a segment that opens a connection | the sibling folders (the folder's parent directory), not the `dirs` a command passed | 18 connections; `cliSeq` and `svrMs` never decrease inside a segment (37 of 37); agrees with own battles on 14 of 14 continued segments that hold them (MEASURED, 1 run) |
| Own battle | `self.players[0].uid` of a `msg.BtData` held by a `Dn_StartBattle`, `Dn_EndBattle`, `Dn_AutoBattle` or `Dn_StartBattleRound` reply | the segment's replies | agrees with the login on 10 of 10 login segments with battles, 103 of 103 `BtData` (MEASURED, 1 run); holder list READ IN CODE (work-folder schemas `cs_common_cs_common.proto`, `msg_battle_msg.proto`): 98 reply paths reach a `BtData` under the four holder types, 14 of them observed in captures (10 modules); "`players[0]` is the connection's player" is MEASURED for those 14 and ASSUMED for the other 84 (PvP or co-op paths such as duel, sparring or guild war could list an opponent first) |

- `msg.BtRecord` (another player's battles: 9,080 of its 9,108 `BtData`, MEASURED) and `msg.BtMsg` (pushes) hold other
  players' `BtData` and are not evidence. `Dn_TeamAutoBattle` is left out too: ASSUMED, a team battle may list a
  teammate first.
- ASSUMED: the same endpoint pair with a later time and a later `cliSeq`, with no opening in between, is the same
  connection. Accounts that connect from one client IP have the local port as
  the only thing telling connections apart, and `cliSeq` restarts at about 100 on every connection. A reused port
  whose opening was not captured would be assigned to the wrong account. The own-battle kind and the agreement line of
  `check` guard only the continued segments that hold a battle; 4 of 18 hold none (MEASURED, 1 run), and for those the
  rule above is ASSUMED, with nothing to check it against.
- The evidence is looked up beside the folder, never among the folders a command was given: a count for one account
  does not depend on which other folders were passed.

## Layout, folders and defaults

- **Transition:** with a registry, every reader or writer of a per-account area (`stage_pngs`, `nearby` with its default share folder, `frontier` and its `closeness`, the `modes` play commands, `Site.from_work` and so `tools.web serve` and `check`) refuses while the work folder still holds the one-account layout that `adopt` moves (`gamelab.accounts.require_adopted`): exit 2, naming `tools.accounts adopt NAME`; `Site.from_work` raises `AccountError`. Run `adopt` first.
- `tools.frontier closeness` takes `--acct` for the folder name only (it reads no account's data) and writes `frontier/<name>/closeness.json`, where `rank` reads.
- `tools.arena play` decides the account over the folders and the `--account-from` folders (then over the logins when no folder has gate evidence); `audit` counts a `newest_login` whose `uid` can be None (the literal, or a name with no `is None` guard in its function) as unresolved.
- Folders with no evidence of the three kinds: one rule for `tools.modes` and `tools.arena` (`tools.accounts.account_dirs`: kept only when the folders read hold no account but the chosen one).
- The offline server refuses `--acct` without `--replay` (exit 2); with it, the replay store and `stage.prepare` read only that account's folders. When the decoded pack is missing the filter cannot run: it prints that the store answers from every folder.

