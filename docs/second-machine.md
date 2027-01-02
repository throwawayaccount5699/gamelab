# The PC: where the project lives, and its run root (OPT-37, ENV-16)

The project lives on the PC, in Ubuntu under WSL: agents work there, and the keys are there (maintainer decision
2026-12-31). The PC was first a run-only second machine, driven from a Mac. From that decision too:

- Nothing is signed or published from the Mac any more.
- The check that runs the game's own code directly works only on macOS (READ IN CODE `gamelab/sim/native.py`
  `load_device`). Losing it is accepted.
- No daily game login from the PC until the maintainer says so. With `login: null` in its settings the
  [daily runner](#the-daily-runner) never logs in.

| For | Command |
|---|---|
| The outside tools, in `~/.local/gamelab-tools` | `sh scripts/setup_linux.sh` ([design.md](design.md#external-tools)) |
| The tokens that publish, encrypted; the maintainer runs it | `scripts/vault.py` ([design.md](design.md#external-tools)) |
| The gate of a finished tree, whole in the checkout | `scripts/gate.py` ([On the PC itself](#on-the-pc-itself)) |
| The tests of one step, in the checkout | `scripts/pr_gate.py --changed` ([On the PC itself](#on-the-pc-itself)) |
| Runs | `scripts/pc.py` with `"here": true` ([On the PC itself](#on-the-pc-itself)) |
| Keeping WSL up, and the proof | `scripts/windows_startup.ps1`, `scripts/heartbeat.py` ([When WSL or the PC stops](#when-wsl-or-the-pc-stops)) |
| Whether a second machine holds everything of the first | `scripts/move_manifest.py` |

**Two words.** *Home* is the project: its checkout and the work folders. *The PC*, where a rule or a verb of `pc.py` names it,
is the run root, PCROOT. Both are on one machine now. `pc.py` can also drive the PC over SSH from another machine, which is
then home. Where a printed line says `the Mac`, it means home.

Which simulations the PC runs stays the maintainer's decision. The native Windows root and the share are an older
[fallback](#the-fallback-the-native-windows-root).

## Rules

- **Same commit on both sides.** `tools.stage_pngs` keys every saved result with a digest of its code files
  (`code_digest`). `pc.py` sends the commit itself and compares the digests (R9). On the native root the PC checks out the
  commit the snapshot was made at (`git switch --detach <commit>`, the commit is
  in the snapshot's COMMIT file). Check: `.venv/bin/python -c "from tools import stage_pngs, history;
  print(stage_pngs.code_digest(), history.engine_digest())"` prints the same two values on both sides.
- **Stage work stays on its commit even after main moves**, at home too. A change to those code files re-keys every saved stage_pngs result, so a run on newer code would not find them.
- **No fetch in a run.** Live requests (`tools.fetch_records`, fetch sessions, login) are made at home. A run has
  the files it was given and never opens a connection to the game's servers.
- **No drawing in a run**; it only searches and saves results. Home draws. On Linux `find_fonts` in
  `tools/formation_card.py` looks for `/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf` (serif) and
  `/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc` (sans). Install the second before you draw: without it the sans text
  falls back to the first, which has no Chinese characters: each is drawn as the same box, and nothing warns.
- Never copy the live `battles.db` (SQLite in use); use a backup copy.

## PC setup (once)

This sets up the native Windows root, the fallback, as it was done from the Mac. For WSL see "Set up WSL" in [Over SSH](#over-ssh-env-8).

1. Install Git for Windows and `uv` (not older than the version CI uses). Set `PYTHONUTF8=1` for the user. `gh` is
   not needed: the PC fetches code with git's credential manager and never commits or pushes (its hooks refuse a commit:
   `WORK/keys` holds account ids there and no local list). `python` on PATH may be
   the Microsoft Store stub: run everything through `.venv\Scripts\python` or `uv run`.
2. Choose a short ASCII root without spaces, called PCROOT here (for example a top-level folder on a fast drive).
   Lay out `PCROOT/afk-simulator/` (the clone; only the PC's folder has that name, `CLONE` in `scripts/pc_remote.py`),
   `PCROOT/afk-work/` (WORK) and `PCROOT/afk-work-hotupdate/` beside it.
3. `git clone` into `PCROOT/afk-simulator/`, then `git switch --detach <commit of the snapshot>`, then
   `uv sync --locked`. Run everything through
   `.venv\Scripts\python`.
4. Copy from the Mac's snapshot by need (real copies, never symlinks, never the live files):
   - `WORK/history/battles.db` from the snapshot's backup copy;
   - the hot-update igame (decoded Lua and configs), as a real copy;
   - `WORK/captures/streams`;
   - `afk-work-hotupdate/lineup` (saved results, so the PC does not search what is saved);
   - `WORK/records/sessions` and `WORK/modes/state`;
   - `WORK/keys` (read at run time; never committed or posted).
   **No stream file (`*_up.bin`, `*_dn.bin`) goes as captured**, from whatever folder: `captures/streams`,
   `records/sessions`, `modes/state` and `arena/sessions` all hold some. Take the cleaned copies, as "Files: single
   archives with checksums" says. `WORK/snapshot` does not go at all: its sessions hold other players' data.
   Build `afk-work-hotupdate` with real folders (no links into the Mac's tree). On the Mac it is not inside the
   `afk-work` share (it sits beside it), and its `igame`, `keys`, `android` and the two names JSONs are macOS
   symlinks that do not resolve on Windows: on the PC make `igame` (a copy of the verified hot-update igame), `keys`
   and `lineup` as real folders.
   Copy over SMB as described in "Reading the share from Windows": single files only. Each snapshot ships
   `igame.tar`, `lineup.tar` (and captures if needed) with a `SHA256SUMS` file; check the hashes after the copy.
5. Make the history folder spool-only: create an empty file `WORK/history/SPOOL_ONLY` (the folder's own marker; the
   variable `GAMELAB_HISTORY_SPOOL_ONLY=1` also works but a later run in a new shell would not have it, and would merge
   the files into the PC's replica store and delete them). Then check after the checkout:
   `uv run python -c "from tools import history; print(history._spool_only())"` prints `False` (no folder given); with
   the marker, `history._spool_only(<WORK/history>)` prints `True`. A snapshot commit without this change silently
   ignores spool-only, so also read the first run's summary line: it must read `history: spool kept for another
   machine`. If it does not, stop.
6. Turn idle sleep off while a batch runs (power settings), and keep the PC on mains power.

## Over SSH (ENV-8)

`scripts/pc.py` drives the PC, from the PC itself or from another machine over SSH, through Tailscale; its other half,
`scripts/pc_remote.py`, runs inside the PC's WSL distro.
Every question about the PC is one verb. This section is procedure
and contract. "Real run" below means that it was also run on a real PC. A test name is a test of `tests/test_pc.py`, or
of `tests/test_pc_remote.py` where that is said.

`<user>` and `<pc>` stand for the PC's Windows user and its Tailscale name, PCROOT for the run root. Their real values
are in the work folder; never commit them.

### What of an account goes to the PC

- **Sent:** the recorded streams of `captures/streams`, both directions, without their login tokens (below),
  `request.key`, the key that decrypts the client's requests, and the `*.uid` files. A search needs them: it takes the
  battle request from the client's stream (`*_up.bin`) and decodes the two directions with the key (READ IN CODE
  `tools/lineup.py` `scan_captures`). A capture's account is read from the first request of each `*_up.bin` (READ IN CODE
  `tools/accounts.py`).
- **Never sent:** a password or e-mail, the account registry (`accounts.json`), the signing key, the asset key and a
  capture as recorded (`*.pcap`, `*.pcapng`). No manifest holds them (`test_private_files_are_in_no_manifest`), and R12
  refuses a commit with a key file.
- **Treat the run root as you treat the work folders.** The streams there still hold the account and platform user ids, the device
  description and address of the login request, and the first head of each plain HTTP side.
- No module with a row opens a connection to the game, and R2 refuses every other module. That is a rule of `pc.py`; it
  does not make a file unreadable.

**Streams travel without login tokens** (ENV-9). Whoever has the platform's token and user id can log in, and nothing that
reads streams on the PC needs a token. So a stream file (`*_up.bin`, `*_dn.bin`, in any case) leaves home only as
`tools/clean_streams.py` makes it; home's own files stay as captured. Test names here are of
`tests/test_clean_streams.py`.

- **A game stream** keeps every frame, with the value of these fields emptied (`RULES`; READ IN CODE, the game's schemas):

  | Direction | Field numbers | Field |
  |---|---|---|
  | up | 11, 1, 3 | `conn.Up_SDKLogin.pToken` (the platform's token) |
  | up | 11, 12, 4 | `conn.Up_Login.iToken` (the session's token) |
  | up | 11, 10, 6 | `conn.Up_Reconnect.iToken` |
  | up | 10, 4 | `aoi.Up_Login.iToken` |
  | up | 1153, 2 | `risk.Up_Union.reportYiDunToken` (a risk check, no login) |
  | down | 11, 1, 2 | `conn.Dn_SDKLogin.iToken` |
  | down | 11, 10, 2, 2, 11, 1, 2 | the same, in a reply cached in a reconnect (`conn.Dn_CachedMsg.bin`, a whole `cs.Dn`) |

  Every other field, the order of the frames and the signature bytes stay. The readers of streams see the same.
  (`test_every_token_field_has_a_rule`, `test_three_up_messages_and_a_later_request`,
  `test_sdk_reply_cleaned_and_login_reply_untouched`, `test_token_in_a_cached_reply`,
  `test_bytes_fields_that_hold_an_envelope`, `test_every_frame_stays`; `test_readers_see_the_same` in
  `tests/clean_streams_readers.py`, which `tests/test_clean_streams_readers_<n>.py` run in parts)
- **Any other stream** travels as filler (0xFF) of the same length. The client also gives the platform's token to the
  chat SDK and puts it into web links (READ IN CODE, game scripts), and those bodies cannot be read, so no search can
  say what they hold. Only what a reader uses is kept: of an HTTP side the head up to the first blank line (`\n\n`
  or `\r\n\r\n`, whichever comes first; without one the first line, without a line end the method), with the query of a
  request's target, everything after `?`, filled; of a TLS side 2 bytes; of anything else nothing.
  A test that needs the query skips on a filled one, so that `scripts/gate.py` runs it on home's originals
  (`test_real_heads` in `tests/test_mystical.py`).
  (`test_http_body_filled_and_head_kept`, `test_query_of_the_target_filled`, `test_first_blank_line_of_either_kind`,
  `test_second_request_filled`, `test_head_without_a_blank_line`,
  `test_tls_and_other_protocols`, `test_every_pair_keeps_its_kind`)
- **A stream that cannot be judged**, such as one cut inside a frame, does not travel, and nothing else does until it is
  dealt with (R15). The same holds for a stream under another name: a copy or a hard link with the bytes of a stream that
  travels changed, a file that begins with a frame of a game stream (also when the file ends inside that frame or the
  end of the frame is damaged: what is left of it can be decrypted), a recorded capture (pcap, pcapng, by its first
  bytes), or a link to a stream. In a game pack only the first is looked for.
  (`test_a_stream_under_another_name`, `test_a_link_of_another_name_to_a_stream`,
  `test_a_recorded_capture_or_a_cut_stream_under_another_name` in `tests/test_pc.py`;
  `test_disguised`, `test_disguised_when_the_first_frame_is_cut`,
  `test_disguised_when_the_end_of_the_first_frame_is_damaged`, `test_recorded_captures`, `test_not_disguised`,
  `test_cut_inside_a_frame`, `test_later_frame_that_does_not_open`,
  `test_kinds_that_the_direction_does_not_have`)
- **The limit.** `python -m tools.clean_streams check` and `pc.py sweep` search what travels for the values that were
  emptied. A token whose login was never captured is not among those values: in a game frame only its field finds it, in
  an HTTP head only a field name: both commands print the heads that have one and exit 1. Look at each. A reconnect
  cached inside a cached reconnect is not followed. A copy of an HTTP or TLS stream under another name is told only by
  the sha256 of a stream that home has cleaned; a packed copy, and a game stream without its first bytes, not at all.
  (`test_check_leaves_nothing`, `test_value_in_another_message`, `test_value_in_another_file_in_every_form`,
  `test_kept_head_is_searched_and_a_body_does_not_travel`)

### Turn SSH on (once, on the PC, as administrator)

A project on another machine needs it: with `"here": true` nothing of `pc.py` uses SSH. A project on the PC wants it too, to
bring WSL back from another machine after a Windows restart with nobody logged on (`schtasks /run /tn gamelab-wsl-stay-up`,
[When WSL or the PC stops](#when-wsl-or-the-pc-stops)). "The other machine" below is the one that connects. In PowerShell opened as Administrator. Not tested on Windows in this form: the order (firewall before the server), the
`-InterfaceAlias`, the SIDs in `icacls`, and the second block.

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -Profile Any -RemoteAddress '<tailscale-range>' -InterfaceAlias 'Tailscale'
Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' | Get-NetFirewallInterfaceFilter
Set-Service sshd -StartupType Automatic; Start-Service sshd
$k = 'C:\ProgramData\ssh\administrators_authorized_keys'
Add-Content $k '<public key of the other machine>'
icacls $k /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F'
whoami
```

- The first line installs Windows' built-in SSH server; the installation makes the firewall rule. The rule is narrowed
  **before** the server starts, so that the server is never open to the local network. If the firewall line fails, stop
  there. The `Set-Service` line starts the server, now and at every boot.
- The rule lets in what comes from a Tailscale address, on any network profile. `<tailscale-range>` is the IPv4 range
  Tailscale gives its devices, in CIDR form (Tailscale's documentation names it). An address alone does not prove
  Tailscale: that range is shared carrier-NAT space, which an internet provider may use too. `-InterfaceAlias` therefore
  also ties the rule to Tailscale's network adapter; `Get-NetAdapter` shows its name, and the third line prints what the
  rule holds.
- The key lines put the other machine's public key in the file Windows reads for an administrator account, and `icacls` leaves
  only administrators (`S-1-5-32-544`) and the system (`S-1-5-18`) with access to that file. The SIDs are the same in every
  language of Windows; the group's name is not.
- **Whoever holds the other machine's private key is administrator on the PC.** Keep it under a passphrase, held by the SSH
  agent (`pc.py` cannot type one), and take its line out of `$k` when that machine is lost.
- `whoami` prints the user name for `<user>`.

Once `ssh -o BatchMode=yes <user>@<pc> whoami` works from the other machine, turn passwords off:

```powershell
$c = 'C:\ProgramData\ssh\sshd_config'
(Get-Content $c) -replace '^\s*#?\s*PasswordAuthentication\s.*', 'PasswordAuthentication no' | Set-Content -Encoding ascii $c
Select-String '^PasswordAuthentication no' $c
Restart-Service sshd
```

`Select-String` must print the line; if it prints nothing, write `PasswordAuthentication no` above the first `Match` line by
hand. Then `ssh -o BatchMode=yes -o PubkeyAuthentication=no <user>@<pc>` from there must be refused, and the refusal must
not name `password`. Keep the PowerShell window open until the key has worked once more.

### Set up WSL (once)

1. One WSL 2 distro of the release CI runs on (`runs-on` in `.github/workflows/ci.yml`), with an ordinary user.
   Everything of ours belongs to that user.
2. In it: `git`, `python3` (3.11 to 3.13), and `uv` for that user. `uv` installs to `~/.local/bin`, which is not on
   PATH in the shell that SSH reaches; `pc.py` calls it by its path (the config's `uv`). `uv python install 3.11` gives
   the gate its second compile line.
3. PCROOT: a folder **inside the WSL file system**, not under `/mnt`: reading many files across that border is slow.
4. WSL's memory share decides what is left for the Windows side. A start needs 12 GB free inside WSL and 20 GB of disk
   (R11). If somebody wants the desktop during a run, cap the processors ("A cap on the processors").
5. Idle sleep off in Windows, and mains power. Nothing here holds sleep off.
6. At home, `WORK/pc-sync/pc.json` (`GAMELAB_PC_CONFIG` names another file). On the PC itself it is the shorter one of the
   next section; over SSH:

   | Key | Value |
   |---|---|
   | `ssh` | the destination, `<user>@<pc>` |
   | `distro`, `user` | the WSL distro and its user |
   | `wsl_root` | PCROOT, an absolute path |
   | `wsl_python`, `uv` | optional: `python3` and `~/.local/bin/uv`. With a cap, `wsl_python` is `<wsl_root>/staging/capped-python`, which starts the python that was named here before |
   | `tests_root` | optional: the root of `pc.py test`, by default `<wsl_root>-tests` |

   A value may hold only letters, digits and `_.@/~-`, and no dash at its start, else exit 2: these values, a run's
   name and its attempt number are all that goes on a command line.
7. `pc.py init` (the folders and the `SPOOL_ONLY` marker; changes nothing that exists), `pc.py code` (the first call
   makes the clone, `PCROOT/afk-simulator/`; only the PC's folder has that name), `pc.py inputs --push --limit MB`
   (the first push is far over the default limit), then
   `pc.py check` and `pc.py parity`.

### On the PC itself

The project lives in the WSL distro, and the same commands work there without SSH. `WORK/pc-sync/pc.json` is
`{"here": true, "wsl_root": "PCROOT"}`, with `wsl_python`, `uv` and `tests_root` as above. `distro` and `user` are
ignored; `ssh` beside `here` is exit 2. Home is the project's checkout and work folders,
and "the PC" the run root: both are on one machine, and all rules, checks and records stay. (`HereTest`, `HereRunTest`)

- **PCROOT stays a folder of its own.** A run writes below it, and results come home through `fetch`, `live` and `spool`
  only, which never lose a win. A root that is, holds or lies in the checkout, a work folder, the game
  folder or the private notes is exit 2; links in its path are followed first. So is a root in a place
  that a link of the project leads to. Each command that asks the helper first looks below the root, once, and refuses
  (exit 2) a link that leads to a folder outside or into the project, a file of the work folders with a second hard link, a
  clone whose `.git` is a file, a link to itself and a folder that cannot be read. The record of an attempt
  (`runs/NAME/attempt-N.json`) is the exception: a link or a closed folder in its place is no reason to refuse, because the
  helper never writes through it, and `drop NAME --keep` puts a new record there. Only `stop` ends a run all the
  same, says what is wrong and moves no broken result away, so no run starts or resumes until that one is fetched with
  `--partial` or dropped. When the fault is at `runs`, `staging` or the run's own folder, or the run's record cannot be
  read, `stop` is refused and says how to end the run by hand. Processes that outlived the leader of a run are named, exit 1,
  and never ended. (`test_the_run_root_is_no_folder_of_the_project`, `test_the_other_folders_of_the_project`,
  `test_a_linked_root_is_checked_and_used_as_what_it_is`, `test_init_refuses_a_link_that_leads_out`,
  `test_the_places_that_the_project_links_to`, `test_a_file_with_another_name_elsewhere`, `test_the_look_is_once_a_command`,
  `test_stop_ends_a_run_while_something_is_wrong`, `test_stop_is_refused_when_it_would_go_through_the_link`,
  `test_stop_with_a_link_of_the_project_into_the_run_root`, `test_no_run_begins_while_a_half_result_may_lie_there`,
  `test_stop_names_what_outlived_the_leader_of_its_run`, `test_stop_with_a_record_that_cannot_be_read`,
  `test_what_stop_advises_for_something_else_in_the_place_of_a_record_works`, `test_a_fetch_that_would_lose_a_win_is_refused`)
- **A run is a unit of the user's systemd** (`systemd-run --user`), so a restart of the program that started it does not
  end it. The unit ends with the user's last login unless `loginctl enable-linger` was given once. Without `systemd-run`,
  or when it refuses (the log says why), the run gets only a session of its own, and `start` says that it may end with the
  program that started it.
  (`test_the_anchor_is_a_unit_of_the_user`, `test_the_anchor_when_systemd_refuses_is_a_new_session_and_the_log_says_why`)
- **`pc.py` does not keep WSL up here.** Over SSH a `wsl.exe` that Windows made holds the run; here some session of the distro has
  to stay open. The task of `scripts/windows_startup.ps1` is one ([below](#when-wsl-or-the-pc-stops)).
- **`scripts/gate.py` runs `scripts/pr_gate.py --sim --base` whole**, at each call and without a record, and `--changed`
  runs every chosen test in the checkout. No gate starts while a run is queued or live (exit 5). A skipped test runs nowhere
  else, so it fails the gate, unless its reason is one of the platform (`PLATFORM` in `scripts/gate.py`); a game file or a
  capture that is missing is none. A test file without a collected test fails it, whatever its reason. The last line has the number skipped. `scripts/pr_gate.py` starts itself under the cap of `threads`, which also moves
  and counts one that is at work. (`test_on_the_pc_itself_the_whole_gate_runs_here`,
  `test_on_the_pc_itself_a_skipped_test_needs_a_reason_of_the_platform`, `test_on_the_pc_itself_a_test_file_without_a_collected_test`,
  `test_on_the_pc_itself_no_gate_starts_on_top_of_a_run`,
  `test_on_the_pc_itself_the_command_starts_again_under_the_cap`)

### The verbs

All are `.venv/bin/python scripts/pc.py VERB`. A long one (`parity`, `gate`, `wait`) goes under `scripts/q.py`.

| Verb | What it does |
|---|---|
| `init` | Make the run folders and the `SPOOL_ONLY` marker on the PC |
| `check [--link]` | Reachable, processors, free memory and disk, inputs in step, runs. Under a cap also how many processors the call had and how many of our processes are outside the cap; exit 2 when the call itself ran on more. `--link` times 4 MB each way and says whether Tailscale's path is direct or relayed |
| `threads [N]` | Hold everything of ours to N processors, live runs too; 0 lifts the cap; without N it only prints it ("A cap on the processors") |
| `code [--tree PATH]` | Send the commit of a clean tree as a git bundle. `start`, `parity` and `gate` do it themselves |
| `inputs [--push [--limit MB]] [--prune]` | Compare the files a run reads, by sha256. `--push` sends what is missing or differs (over the limit, 200 MB by default, nothing is sent: exit 4). Files only the PC has are named: the first five on the line, all of them in the log. Look, then `--prune`: it moves them to `PCROOT/trash/<n>/`. `--scope gate`, `--needs PATTERN`, `--rehash` |
| `sweep [--scope sim\|gate] [--local] [--root PATH ...]` | Is a login token left? Reads only; run it after every push of captures. Line 1: what travels, searched for the emptied values and for HTTP heads that name a token field. Line 2: the PC's run root, and each `--root`, searched for full captures (any name, the trash too; every file with `.pcap` in its name or ending in `.cap`, in any case, is one) and for streams that are not an input in step (empty ones do not count); it also counts the archives, which it does not look into, and what it cannot read. Names go to the log. `--local` prints line 1 only and does not ask the PC. Exit 1 when any of these is found, an archive too; 6 before it looks at the PC, with `--local` too, while a stream cannot be cleaned (R15). It deletes nothing. (`test_sweep_before_and_after_the_push`, `test_sweep_of_other_folders`, `test_sweep_local_asks_nothing`, `test_sweep_is_scrubbed`, `test_sweep_of_an_unreadable_folder`, `test_sweep_without_an_answer`, `test_sweep_says_when_a_head_names_a_token_field`; `SweepTest` in `tests/test_pc_remote.py`) |
| `start NAME [options] -- MODULE [ARG...]` | Check the rules, make a run tree at the commit with its own `.venv`, start the run detached. `--dry` makes every check, R13 too, and ends there: no ticket, run tree, process, code or input is sent or made. It may do the bookkeeping on the PC that `look` and `inputs` do as well: install the helper, rewrite the comparison's cache, and mark a run that is dead already as `died` and set its half-written result aside. (`test_a_dry_start_only_keeps_books`, `test_a_dry_start_leaves_a_live_run_alone`) |
| `look NAME`, `wait NAME [--every S] [--max S]` | State, processes, new files, the last five log lines; now, or when the run is over |
| `stop NAME`, `resume NAME` | End a run with everything it started; one more attempt of a run that did not end well |
| `runs [--local]` | Every run with its state (`fetched, partial (exit C)`, `(stopped)` or `(died)` for one that was taken unfinished; `fetched, check failed` for any other whose fetch at home did not exit 0), the words it was decided with, and the gap before it. `--local` lists what is not fetched without asking the PC; `scripts/session_start.py` prints that count |
| `live NAME [--every S] [--once] [--max S] [--tree PATH]` | Put the finished results of a search in their place while it goes on, every 90 s, until it is over ("A live run") |
| `fetch NAME [--tree PATH] [--partial]` | Bring back what a run wrote, verified, and put it in its place. `--partial` takes what a search finished that did not end with exit 0 |
| `spool NAME [--plan]` | Bring its battles into home's history store; again after a `resume`, for the new attempt's. Then say what the PC's cross-check of the run found (below). With nothing new on the PC it repeats its last lines. `--plan` only says how much it is |
| `test [--tree PATH] [--jobs N] [--max S] [--wait S] [-k EXPR] [-m EXPR] [-x] [PATH\|ID ...]` | Run chosen tests of the tree as it is now on the PC, uncommitted changes included, and wait for them ("A worker's tests"). No gate and no record |
| `drop NAME [--keep\|--withdraw]` | Be done with a run without its results. After live rounds one of the two is asked for: do the files that came live stay, or go |
| `parity [--tree PATH] [--after RUN]` | `tools.replay_all` on the PC; every recorded battle exact there writes the record R13 asks for. This machine plays none |
| `gate [--tree PATH] [--base BRANCH] [--after RUN] [--beside] [--busy-ok] [--recorded] [--scope sim\|gate]` | `scripts/pr_gate.py --sim --base` on the PC, and its verdict. `--recorded` refuses a gate whose pass could not be recorded. `--scope` names the inputs that must be in step (default `gate`) |

Exit codes:

| Code | Meaning |
|---|---|
| 0 | done |
| 1 | a run did not end with exit 0, or a count is not full: a file held, broken, not verified or not allowed to leave the PC; the tree is not at the run's code; the run was resumed during its fetch; a battle or a field differs; a gate line fails or a test is missing; `sweep` found something or could not look into it |
| 2 | bad use, no usable config, or no such run |
| 3 | the PC did not answer, or the helper failed |
| 4 | refused by a rule, or by `gate --recorded` |
| 5 | busy: a run is queued, live or not fetched, or another start, push, prune or drop is at work on the PC |
| 6 | out of step: a tree with changes, a run tree that cannot be used, inputs that differ (`check` and `inputs` too), a stream that cannot be cleaned, no record that the machines agree |
| 10, 11, 12 | `look`, `wait`, `live`: running or queued; ended with another code than 0; no exit code (died or stopped). An unfinished gate also says 10 or 12 |

In every printed line, and in the detail of a failure (`WORK/logs/pc-*.log`), the SSH destination and each part of it
print as `<pc>`, the root as `PCROOT`, and the WSL user's home path as `HOME`. The bare name of the WSL user and the
distro's name are not replaced: the name may be part of any word. (`test_every_printed_line_is_scrubbed`,
`test_the_home_path_is_scrubbed_and_the_user_word_is_not`)

### A search, step by step

1. `pc.py check`. Files to send: `pc.py inputs --push`. Files only the PC has (`N pc-only`): look at the
   names it prints, then `pc.py inputs --prune`. Both may be given at once.
2. `pc.py parity --tree TREE` once for each state of the code. TREE is the clean tree the results are for; the same
   `--tree` goes to `start` and `fetch`. Its line: `parity: digests 3 of 3 equal; N of N recorded battles exact on the PC;
   this machine played none`.
3. The first unit as the canary:

   ```sh
   .venv/bin/python scripts/pc.py start NAME --tree TREE --decided "<the maintainer's words>" --decided-on YYYY-MM-DD \
     --canary spool --audit -- tools.stage_pngs <one stage> --acct ACCOUNT --effort quick --top 3 --min-wins 99 \
     --buff-date auto@YYYY-MM-DD
   ```

   Write options inline: zsh does not split an unquoted variable into words. Name files of the work folders as home's
   shell names them; `pc.py` rewrites them to the PC's, in the same order. Leave `--captures` out when the stage tool
   should see every capture.
4. `pc.py wait NAME`, `pc.py fetch NAME`. A canary that did not end with exit 0 is not fetched:
   `pc.py resume NAME`, or `pc.py drop NAME`.
5. **Check the first adopted unit in its consumer before queueing a chain behind it**: the frontier report's count of
   fresh verdicts, the stage's page. The canary shows that its battles come out the same again, not that the arguments are right.
6. The batch, and what the maintainer named after it, with `--after`. Then `wait`, `fetch` and `spool` for each.
7. The tool's own `--plan` at home shows the units as saved. Home draws.

### Allowed runs

The table is `MODULES` in `scripts/pc.py`; any other module is refused (R2).

| Module | Kind | Canary | Pack it plays | Argument rules, and why | Confirmed by |
|---|---|---|---|---|---|
| `tools.replay_all` | check | none | its own: it sets the pack of each battle's version | no arguments, or exactly `--streams records` | `test_r2_only_what_the_table_allows`, `test_replay_all_takes_one_option`, `test_what_a_run_gets`; real run (parity) |
| `scripts/pr_gate.py` | gate | none | its own | only through `pc.py gate` | `test_r2_only_what_the_table_allows`, `test_all_pass`; real run |
| `tools.stage_pngs` | search | `spool` or `overlap=FILE` | hot-update | `--acct`; `--plan` or `--min-wins 99`, because the PC does not draw; `--buff-date auto@YYYY-MM-DD`; no `--fit` without `--plan`; the file of the record formations as the store gives it (R16) | `test_r2_only_what_the_table_allows`, `test_r2_the_buff_date_is_the_tools_own_rule`, `test_battle_runs_and_fit`, `test_what_a_run_gets`; real run |
| `tools.lineup` | search | `spool` or `overlap=FILE` | hot-update | `--buff-date auto@YYYY-MM-DD`, but none with `--battle`; no `--fit` without `--plan`; the file of the record formations as the store gives it (R16). A result may go below `lineup/` or, for the site's Modes page, to `modes/ACCT/FILE.json`; `--score damage`, `kills` and `survival` place with `always` | `test_r2_the_buff_date_is_the_tools_own_rule`, `test_battle_runs_and_fit`, `test_what_a_run_gets`, `test_an_overlap_of_a_value_score`, `test_a_lineup_result_is_adopted_from_an_accounts_modes_folder` |
| `tools.raid` | search | `overlap=FILE` (it logs no battles) | hot-update | subcommand `search` only; `--date YYYY-MM-DD` | `test_raid_needs_a_date`, `test_r2_only_what_the_table_allows`, `test_what_a_run_gets` |
| `tools.packdiff` | check | none | its own: each side's child gets the pack of `--a` or `--b` | subcommand `compare` only: `sample`, `audit`, `control` and `carry` read the history store, which the PC does not have; `--needs` for the pack and the sample (below) | `test_packdiff_only_compare_may_run`, `test_packdiff_out_leads_out`, `test_packdiff_needs_name_the_pack_and_the_sample`, `test_packdiff_compare_runs_without_words` |
| `tools.frontier rank` | search | `twice` (it logs no battles) | hot-update | subcommand `rank` only; one `--acct` or `--uid`; one `--when`, a day or an epoch; `--held-out` only with `--lever`; no `--results`; `--json` only with `--plan` or `--show`, which make it a check; never beside or behind a run whose results are not fetched (below) | `test_frontier_only_rank_may_run`, `test_frontier_needs_a_fixed_day`, `test_frontier_arguments`, `test_frontier_plan_and_show_are_checks`, `test_frontier_waits_for_no_run` |
| `tools.modes dura` | search | `spool` | hot-update | subcommand `dura`; `union-campaign` and the others of `tools.modes` without a line here have no row, and `fetch` talks to the game's servers; one `--acct`; one `--date YYYY-MM-DD`; at most one `--`, and after it only `--plan` and the options for the size of the search (`SIZE_OPTIONS`), `--fit` only with `--plan`; one `--tower T` for a run that plays; `--searches N` and `--records` only with `--carry`; with `--records` the file of the record formations as the store gives it (R16); `--show`, or `--plan` after the `--`, makes it a check | `test_floor_ladder_options`, `test_dura_other_subcommands_have_no_row`, `test_dura_needs_one_day`, `test_dura_options_in_full_on_both_sides`, `test_dura_only_the_size_of_the_search_goes_to_lineup`, `test_dura_a_state_outside_the_inputs` |
| `tools.modes dream-realm` | search | none: `tools.score_pool check` makes its record | hot-update | one `--search climb` or `--search charms` (`enumerate`, the default, has no row); one `--acct`; one `--date YYYY-MM-DD`; one `--out FILE`, a new name below `modes/` or, for the charm study, `studies/`; a climb with one `--teams FILE`; `--show`, or `--back-test`, which needs no account and no day, makes it a check | `test_dream_realm_plays_climb_and_charms_only`, `test_dream_realm_climb_needs_a_team_file`, `test_dream_realm_needs_an_account`, `test_dream_realm_needs_one_day_and_one_out`, `test_dream_realm_where_the_result_goes`, `test_dream_realm_show_and_back_test_are_checks`, `test_dream_realm_files_outside_the_inputs` |
| `tools.modes legend-trial` | search | `spool` | hot-update | as `tools.modes dura`; always one `--tower T`; `--report` is refused, because it plays nothing | `test_legend_needs_an_account_a_day_and_a_tower`, `test_legend_options_in_full_on_both_sides`, `test_floor_ladder_options`, `test_legend_checks_and_the_report`, `test_legend_a_state_outside_the_inputs` |
| `tools.primal climb` | search | none: `tools.score_pool check` makes its record | hot-update | one `--acct`; one `--date YYYY-MM-DD`; one `--out FILE`, a new name below `modes/`; at most one `--start own` or `--start FILE`, not `share:K` | `test_primal_climb_arguments`, `test_primal_climb_where_the_result_goes`, `test_primal_climb_from_the_record_to_the_result` |
| `tools.modes dream-hunt` | search | none: `tools.score_pool check` makes its record | hot-update | one `--acct`; one `--date YYYY-MM-DD`; one `--out FILE`, a new name below `modes/`; at most one `--teams FILE`, not `share:K`, and no `share:K` in `--starts`; `--show`, or `--back-test`, makes it a check | `test_dream_hunt_arguments`, `test_dream_hunt_checks`, `test_dream_hunt_where_the_result_goes`, `test_dream_hunt_from_the_record_to_the_result` |
| `tools.floor_teams` | search | `twice` (it logs no battles) | hot-update | first `legend-trial` or `dura`; one `--acct`; one `--date YYYY-MM-DD`; one `--tower T`; one `--floors A` or `A-B`; at most one `--out-dir DIR`; `--plan`, or `--verify`, which plays saved rows again and writes no file, makes it a check; the file of the record formations as the store gives it (R16) | `test_floor_teams_arguments`, `test_floor_teams_checks`, `test_floor_teams_a_canary_is_one_floor`, `test_floor_teams_from_the_canary_to_the_result`, `test_floor_teams_a_floor_with_host_errors_is_replaced`, `test_floor_teams_a_floor_waits_for_the_fetch` |
| `tools.score_pool` | check | none | its own: each climb chooses the hot-update pack | `check` only; one `--acct`; one `--date YYYY-MM-DD` | `test_score_pool_arguments` |
| `tools.verdict check` | check | none | its own: it sets the pack of each start's version | exactly `check --play`: without `--play` it plays nothing, `list` and `levels` neither, and `play` is its child. It connects to nothing, writes no file, logs no battle, names no machine and no capture in its rows, and follows no clock. `fetch` brings its log, which holds the rows; `python -m tools.verdict check --run NAME` at home reads them there | `test_verdict_check_takes_play_alone`, `test_verdict_check_without_play`, `test_verdict_other_subcommands_have_no_row`, `test_verdict_from_the_start_to_the_log`, `test_verdict_with_a_wrong_start_is_fetched` |

- **`--buff-date auto@DATE`.** `auto` is the tool's own rule for each line: no daily buff on the regular lines, the day's
  buff on the others. `@DATE` puts a fixed day in place of the clock, so a run that waits in a chain or is resumed plays
  the same day. A plain date or `now` forces the phase's daily buff on regular lines too, which is a what-if and not
  the stage as the account meets it (READ IN CODE `tools/phase_buff.py` `resolve`). `now` and a bare `auto` also follow
  the clock. All of these are refused, `template` too.
- **`--battle`** (`tools.lineup`) plays a recorded battle's side with no daily buff, and the tool refuses a date with it.
- **`--date`** (`tools.raid search`): its default is the last day of the open phase and so follows the clock; the day
  sets the standard level. Today is not that day. Read it from `python -m tools.raid show CAPTURES` at home.
- **`--fit`** picks the effort from the speed of the machine it runs on, so it would be another search than home's.
  Name `--effort`. With `--plan` nothing is played and `--fit` is allowed.
- **`--plan`** makes any of the three a check: no words, no records needed and none written. The other argument rules
  still hold.
- **`tools.packdiff compare`** plays battles of a sample file that home wrote, so it needs no store. A pack that is
  in no scope and the sample travel by `--needs`, the same patterns for `inputs --push` and for `start`. Name the pack's whole
  folder: with patterns for its `igame` and `keys` alone the folder itself is outside the scope (R10). A `keys` link
  in it is followed and arrives as a folder with `request.key` and the `*.uid` files, as every `keys` folder does.
  It is a check, so `fetch` brings its log (`WORK/pc-runs/NAME/log.txt`), which has the tables, and leaves `report.json`,
  the only full report, on the PC. Give each run a new `--out` folder, outside every folder that `--needs` names: inside
  one, the leftover `report.json` is a file that only the PC has, so the next start with the same `--needs` is refused
  (R10), and the `inputs --prune` that this asks for moves the report to the PC's trash.
  Exit 4 of the tool: battles fail on the new pack only. Exit 5: battles fail on both packs and none on the new one
  only, so they could not be compared, which is no pack difference. A run that has played has its tables in the log before it exits; for one that did
  not end with exit 0, `fetch NAME` and `fetch NAME --partial` both bring the log, and the line names the exit code.
- **`tools.frontier rank`** plays the blockers of the stage lines with upgrades the account does not have. It is a
  what-if: its files go to the account's `frontier` folder of the hot-update work folder and nowhere else, and the rows whose
  results count as real ones hold such files. (`test_what_ifs_and_studies_are_no_stage_results`)
  - The clock decides the season's phase and each blocker's daily buff, so `--when` names a day, and `tools.upgrades value`
    reads the round with the same day; `value --plan` prints both commands.
  - It chooses the blockers from the saved stage results, and R10 leaves out what a run that is not fetched has written.
    So it does not start with `--after`, nor while such a run has written files (R5).
  - It reads the stored pairs, `rank-levers.json` and `closeness.json` of that folder: they are inputs of this row alone. When
    they differ, R10's line has the whole command, patterns included. (`test_frontier_reads_the_stored_pairs_in_step`)
  - `keys/accounts.json` never travels, and it may say whose the saved results without an account are. When it marks another
    account than the one named, the row does not start (R10): the PC would count them for the named one.
    (`test_frontier_the_owner_of_the_results_without_an_account`)
  - A `--lever` value is never taken for a path. (`test_frontier_a_lever_is_no_path`)
  - What `--plan` writes stays on the PC, where the next gate counts it as pc-only: `inputs --scope gate --prune`.
- **`tools.modes dura`** plays the floors of one tower through `tools.lineup` and writes one file a floor to the account's
  `modes` folder, where the site's page of the modes reads them. The day decides the open tower and the hired heroes, and its
  default follows the clock. What follows the `--` goes to `tools.lineup` for every floor: with upgrades the account does
  not have, another level or another account the file would lie there as the floor's real result, so only the options that say
  how much is searched may stand there. A floor played again on the same `--date` has the same file name: its file is replaced by
  the rules of `legend-trial` below, and a run claims its floors as described there, so it names one `--tower`.
  (`test_dura_a_win_takes_the_place_of_a_blocker`, `test_dura_a_win_is_not_replaced_by_a_loss`,
  `test_dura_a_file_changed_here_since_the_start_stays`, `test_dura_a_floor_waits_for_the_fetch_of_the_run_before`)
- **`tools.modes legend-trial`** plays the floors of one tower and writes one file a floor, as Dura does. With `--carry` a
  floor may first be left open and won by a later run of the same day, so here a floor's file is replaced: when it is still
  the file that was there when the run began, `fetch` and `live` put the run's file in its place and keep the old one in
  `WORK/pc-runs/NAME/replaced/`. A file with a team that wins every seed is not replaced by one without, on as many seeds
  or fewer and of the same login, account state and pack: that one is held. (`test_legend_a_win_takes_the_place_of_a_blocker`,
  `test_legend_a_win_is_not_replaced_by_a_loss`, `test_legend_a_newer_login_takes_the_place_of_a_win`,
  `test_legend_a_file_changed_here_since_the_start_stays`)
  - The number of seeds counts, for the same login, account state and pack: a win stays against a loss on as many seeds or
    fewer and against a win on fewer; a loss on more seeds takes its place, because it is the better evidence. A result
    that parses and has another shape never takes the place of a saved result, a loss included. (`test_which_floor_file_is_better`)
  - The runs share one work folder on the PC, so a second run would write over a floor that nobody has fetched. While a run
    of the same account, day and tower with a floor in common is queued or live, or has written files and is not fetched,
    another does not start, not with `--after` either, and none is resumed (R5): wait for the first and fetch it, or stop it,
    then `fetch --partial` or `drop`.
    (`test_legend_a_floor_waits_for_the_fetch_of_the_run_before`, `test_legend_no_chain_on_the_same_floors`,
    `test_legend_a_resume_waits_for_the_fetch_of_the_same_floors`)
  - A run with `--carry` that is killed hard leaves `<floor>.json.carry` beside the floor's file. `fetch --partial` holds it
    (`held 1`, exit 1), and the next start says `1 pc-only` (R10): look, then `inputs --prune`.
    (`test_legend_what_a_killed_carry_leaves`)
  `--carry` may play nothing on a floor that has a file of the day, so a canary with `--carry` on such a floor is refused
  (R13), for Dura too. (`test_legend_a_canary_on_a_saved_floor`, `test_dura_a_canary_on_a_saved_floor`)
- **`tools.modes dream-hunt`** searches the five teams of the week. Without `--teams` it starts from the newest own battle of
  the captures. Its record comes from `tools.score_pool check --climb dream-hunt` (a `--converge` search), or from the check
  of all climbs, and is tied to `tools/modes.py`, `tools/team_split.py` and `tools/score_pool.py` too, which the three
  digests do not cover: a change of one needs a new check (`test_dream_hunt_record_is_of_the_search_code`,
  `test_each_file_of_the_search_code_changes_the_key_of_the_record`). The row and
  the check also read the hero briefs, `afk-work/learn/briefs`, which are pushed with `--needs`. `fetch`
  brings the team library `x.teams.jsonl` home with its result `x.json`; `live` brings the result alone.
  (`test_dream_hunt_brings_the_team_library_home`)
- **`tools.primal climb`** searches the team against the open Primal Lord. Its record comes from `tools.score_pool check
  --climb primal`, or from the check of all climbs, and is tied to `tools/primal.py`, `tools/primal_starts.py`,
  `tools/modes.py`, `tools/score_pool.py`, `tools/team_split.py`, `gamelab/learn/order.py` and `gamelab/learn/ridge.py` too
  (`test_primal_climb_record_is_of_the_search_code`). The PC has no history store, so without `--bench-heroes` the bench is
  the roster by power and not first the heroes of the shared lineups; the run's output says so. `show` and `back-test`
  have no row.
- **`tools.modes dream-realm`** climbs to a better team for the day's boss, or plays the charm sets of one team. The other
  starts of a climb, the shared lineups and the example teams, come from the history store, which the PC does not have, and the
  climb would go on without them and not say so: name the team with `--teams FILE`. The charm study without `--teams` takes the newest
  own battle of the captures. A climb's own file name is the same for every run, and `fetch` never puts a result over another
  one, so `--out` is a new name. A charm study plays charms that the account may not have: its file is refused below `modes/`,
  where it would count as a real result.
- **A canary is one unit**, checked from the argument list before the start (`one_unit()`; exit 4). Without `--canary`
  the same module takes several units, as a batch. (`test_r2_a_canary_is_one_unit`,
  `test_a_stage_after_an_option_does_not_parse`)

  | Module | The form of one unit |
  |---|---|
  | `tools.stage_pngs` | the arguments begin with one whole number, and an option or nothing follows it |
  | `tools.lineup` | one `--stage N` or one `--battle GROUP`, not both, and an option or nothing after the value |
  | `tools.raid search` | one `--floors N`, N a whole number and no range |
  | `tools.frontier rank` | at least one `--lever`, a value round; or `--blockers 1` without `--hero-levers` |
  | `tools.modes dura` | before the `--`: one `--tower T`, one `--from-floor F` and one `--to-floor F`, with the same F |
  | `tools.modes legend-trial` | as `tools.modes dura` |
  | `tools.floor_teams` | one `--floors N`, N a whole number and no range |
- **The pack.** Of `GAMELAB_*` a run gets only what its ticket says: `GAMELAB_WORKERS` with `--workers`, and
  `GAMELAB_WORK_DIR` on the hot-update folder for a hot-update row. R9 asks the run tree which pack that is.
- Options are written in full, and `--` is not one of the arguments, but for the one of `tools.modes dura` and `legend-trial`.

**How a module gets a row.** Read its source for: what it connects to (nothing online may run), what it writes and
where, whether it logs battles, which fields of its results name the machine, which defaults follow the clock or the
machine's speed, and which pack it plays with `GAMELAB_WORK_DIR` unset and on the hot-update folder. Add the row to
`MODULES`, named `MODULE SUBCOMMAND` when only some subcommands may run, its argument rules to a function in `RULES`, a test for each, and the row here. Its first run has `--audit`.

### What is refused

| # | Refused | Exit | Confirmed by |
|---|---|---|---|
| R1 | a search without `--decided TEXT` (10 characters or more) and `--decided-on YYYY-MM-DD`. A `spool` canary needs them too; a `--plan` run does not. Nor does `--canary overlap=FILE` without `--unchecked` that computes again what FILE holds: overlap canaries run without asking (maintainer decision), and the ticket and `runs` say `standing decision`. Any other overlap canary needs them, and the line says which parts do not match ("What the standing decision covers", below) | 4 | `test_r1_a_search_needs_words_and_a_day`, `test_r1_an_overlap_canary_runs_under_the_standing_decision`, `test_r1_what_the_standing_decision_does_not_cover`, `test_an_overlap_of_a_stage`, `test_an_overlap_of_a_battle`, `test_an_overlap_of_a_floor` |
| R2 | a module or an argument that "Allowed runs" does not allow, or a canary of more than one unit | 4 | `test_r2_only_what_the_table_allows`, `test_r2_a_canary_is_one_unit` and the tests of that table |
| R3 | an argument that leads out of the run tree and the work folders | 4 | `test_r3_no_argument_leads_out`, `test_what_is_rewritten`, `test_a_path_behind_an_equals_sign` |
| R4 | a name that is used on either side, or is not 3 to 41 of `a-z`, `0-9` and `-` | 4 | `test_r4_a_name_is_used_once` |
| R5 | a run while another is queued or live, unless `--after` names the last of the chain, or it is a gate with `--beside` and there is no other gate; a `resume` while another run is queued or live; `tools.frontier rank` with `--after` (exit 4), or while a run that is not fetched has written files; a start or a `resume` of `tools.modes legend-trial`, `tools.modes dura` or `tools.floor_teams` while another run on the same floors is not fetched. The lock below makes it hold for two starts at once | 5 | `test_r5_one_run_at_a_time`, `test_frontier_waits_for_no_run`, `test_legend_no_chain_on_the_same_floors`, `test_two_starts_at_once`, `test_resume_while_another_run_is_active`, `test_one_search_and_one_gate`, `test_beside_another_gate` |
| R6 | `inputs --push` or `--prune` while a run is queued, live or not fetched | 5 | `test_r6_inputs_stay_while_a_run_is_open` |
| R7 | a start or a gate while the PC's load is above 8 and no run of ours is active (`--busy-ok` starts anyway). The processes that `pc.py test` holds are taken off the load first | 5 | `test_r7_a_busy_pc`, `test_a_busy_pc`, `test_slots_are_taken_off_the_load` |
| R8 | a tree at home with changes, or whose HEAD moves during the checks | 6 | `test_r8_the_tree_is_the_commit` |
| R9 | a run tree that cannot be used: `uv sync --locked` or the import fails, a digest is not home's, no hot-update pack, or the run's environment plays another pack | 6 | `test_r9_the_run_tree_is_not_usable`, `test_no_hot_update_pack`, `test_a_tree_that_plays_another_pack` |
| R10 | a scope with files to send or files only the PC has, for a start and a gate (the line names `inputs --push`, `--prune` or both), or an argument that names an existing file of the work folders outside the scope (`--needs PATTERN` adds it). Compared again when the run is made; and a link of the scope that leads outside the work folders, to what never travels or in a loop (both: see Inputs) | 6 | `test_r10_inputs_out_of_step`, `test_r10_a_file_that_only_the_pc_has`, `test_a_file_that_only_the_pc_has` (gate), `test_what_is_named_must_be_in_step`, `test_the_inputs_are_compared_again_under_the_lock`, `test_r10_links_that_a_run_here_reads_through`, `test_r10_links_to_what_never_travels`, `test_a_gate_with_a_link_out_of_the_work_folders`; real run |
| R11 | no `SPOOL_ONLY` marker, less than 20 GB of disk or 12 GB of memory free | 6 | `test_r11_marker_disk_and_memory` |
| R12 | a key file in the commit, or in an earlier one that the PC has not yet. No manifest holds a key other than `request.key` and `*.uid`, or a capture as recorded (`*.pcap`, `*.pcapng`) | 4 | `test_r12_no_key_file_in_the_commit`, `test_r12_no_key_file_in_an_earlier_commit`, `test_private_files_are_in_no_manifest` |
| R13 | a search, a canary too, with no parity record for its state of the code (the PC replayed every recorded battle exactly); a batch with no canary record of its row for it (not with `--unchecked`; for `tools.modes dream-realm`, `dream-hunt` and `tools.primal climb` the record of `tools.score_pool check`) | 6 | `test_r13_a_search_needs_its_records`, `test_r13_records`, `test_dream_realm_unchecked` |
| R14 | at `fetch`: the tree is no longer at the run's code. Nothing is adopted, all is in the inbox; fetch again with `--tree` | 1 | `test_r14_the_tree_has_other_code` |
| R15 | every command that compares the inputs (`inputs`, `check`, `start`, `gate`, `sweep`, `scripts/gate.py`), while a stream of the scope cannot be cleaned of login tokens, or a file or link of another name holds one. Nothing is sent; the line has the count, the log the names and reasons. The cure: look up the name in the log. A stream cut inside a frame is what a live session leaves that still runs or was cut off: wait until the session is over, or move that one file out of the folders of the scope. A stream under another name: move it out too. Nothing is deleted. When `keys/request.key` is missing, the line says so | 6 | `test_r15_a_stream_that_cannot_be_cleaned`, `test_a_link_of_another_name_to_a_stream`, `test_a_stream_under_another_name`, `test_no_request_key`, `test_a_stream_that_cannot_be_cleaned` (`tests/test_gate.py`) |
| R16 | a start of `tools.stage_pngs`, `tools.lineup` or `tools.floor_teams`, or of `tools.modes dura` or `legend-trial` with `--records`, `--plan` too, on a machine with the history store, while `modes/state/record-formations.json` is missing or not what the store gives now: records were fetched or harvested since the last `inputs --push`. That push is the cure. A machine without the store is refused nothing here. Such a start and `inputs --push` are also refused where the store is while `GAMELAB_HISTORY_SPOOL_ONLY=1` is set, which would hide it | 6 | `test_r16_a_start_after_new_record_formations`, `test_r16_the_floor_ladder_with_records`, `test_r16_the_variable_on_the_machine_with_the_store`, `test_r16_no_store_no_refusal`, `test_r16_other_rows_are_not_held` |

`pc.py` cannot know whether the maintainer said the words of `--decided`. It keeps the claim, and `runs` prints it.

**The lock.** What changes the runs or the inputs on the PC holds one lock there from its first check to its last write:
the helper's `prepare` (a start or a gate), `resume`, `apply` (`inputs --push`), `prune`, `drop` and `shipped` (the end of
a fetch). A second caller waits up to 30 s and is then refused (exit 5); give the command again. The kernel frees the lock
when its holder dies, so a lock file that is there means nothing. Looking, comparing and `stop` take no lock.
(`test_every_writer_takes_the_lock_and_no_reader`, `test_inputs_wait_for_a_start`, `test_a_start_waits_for_a_push`,
`test_the_wait_ends`, `test_a_holder_that_was_killed`)

### Equality checks

A record holds for one state of the code: the three digests (code, engine, pack) and `uv.lock`. The records are in
`WORK/pc-runs/records/`.

| When | Check | Confirmed by |
|---|---|---|
| every start and gate | digests of home's tree and the PC's run tree; the inputs, file by file, both ways: none to send, none that only the PC has, before the code is sent and again when the run is made | `test_r9_the_run_tree_is_not_usable`, `test_r10_inputs_out_of_step`, `test_r10_a_file_that_only_the_pc_has`, `test_the_inputs_are_compared_again_under_the_lock`; real run |
| once per state of the code | `parity`: `tools.replay_all` on the PC ends with exit 0, each of its counts is full, and its three total lines (exact, equal in every number, played) are there, of the same N and with more than 0 numbers compared. The outcomes that the game's server recorded are the second machine, so home plays none. An output that home kept from before must be identical | `test_parity`, `test_parity_that_is_not_full`, `test_parity_with_a_kept_output`, `test_parity_with_one_other_line`, `test_parity_with_two_equal_digests` |
| once per module and state of the code | `--canary spool`: the first unit's battles are merged, and the PC's cross-check of the run (below) must pass before anything is adopted | `test_canary_spool`, `test_canary_spool_with_a_difference` |
| the same, for any search module | `--canary overlap=FILE`: the PC computes a unit again that home holds; every field but the machine's must be equal. Nothing is adopted, and `spool` refuses it (exit 4): its battles are never merged | `test_overlap`, `test_overlap_with_one_other_field`, `test_the_battles_of_an_overlap_canary_are_not_kept` |
| the same, for a search that logs no battles | `--canary twice`: after exit 0 the PC plays the whole unit again with 5 workers, or 4 when the first pass had 5; every field of every result but the machine's must be equal. Then the results are adopted | `test_twice_equal`, `test_twice_with_one_other_field`, `test_twice_with_a_file_of_one_pass` |
| every fetch | sha256 of each piece and file, each `.json` parses, R14 | `test_a_member_with_another_sha256`, `test_classes`, `test_r14_the_tree_has_other_code`; real run |
| every search of a module that logs battles, when it ended with exit 0 | the cross-check: the PC plays up to 32 of its battles again in a new process; `spool` and `fetch` read what came out. A difference marks the run `suspect`: exit 1, `fetch` places none of its files (they go to the inbox; the PC's own go with `inputs --prune`), it moves what `live` or an earlier `fetch` had placed, and nobody has changed since, to `WORK/pc-runs/NAME/withdrawn/`, and a line names those that are still here (all of them: `suspect.txt` there). A suspect run never passes, not after a `resume` either | `test_spool_tells_the_cross_check`, `test_the_fetch_of_a_batch_tells_the_cross_check`, `test_the_fetch_of_a_batch_with_a_difference`, `test_live_results_of_a_suspect_run_are_withdrawn`, `test_the_files_that_live_placed_are_named`, `test_a_spool_that_differs_is_suspect`, `test_a_suspect_canary_never_passes` |

- The machine's fields, left out of the comparison: `inputs/captures` and `inputs/cost` for the lineup modules
  and `tools.modes dura` and `legend-trial`, `inputs/captures` for `tools.raid` and `tools.floor_teams`, `run_at` for `tools.frontier rank`.
- **The second pass** (`--canary twice`) shows that no outcome depends on which worker played a battle or on what that worker
  had played before. The runner moves the results of the first pass to `runs/NAME/first-<n>/`, runs the same command again and
  compares. What was stored before the run stays for both passes and is not compared; when the run wrote no pair of its own,
  no battle was played twice and the canary has not passed (`test_twice_with_every_pair_stored_before`,
  `test_twice_with_another_number_of_workers`). A field that differs, or a file that only
  one pass wrote, marks the run `suspect`: nothing is adopted and it never passes. A second pass that fails gives no
  verdict: the canary has not passed, and can only be dropped. After a `stop`, `resume` plays both passes from nothing. The output is
  `twice-<n>.log`, and at home `WORK/pc-runs/NAME/twice.txt`. (`test_twice_after_a_module_that_failed`,
  `test_twice_when_the_second_pass_fails`, `test_twice_stopped_and_resumed`, `test_twice_without_a_result`,
  `test_twice_in_a_tree_with_other_code`)
- **The record of `tools.modes dream-realm`** comes from `tools.score_pool check --acct NAME --date D` on the PC: it runs the
  climb and the charm study with 1 worker and with N and compares the bytes of the result files and the printed lines. Its
  `fetch` writes the record when the run ended with exit 0, all its climbs are equal and `dream-realm` and `charms` are among
  them (`--climb` may leave others out) with at least the default budget, and says why when it does not. That the scorer gives the recorded damage is
  another check: `tools.modes dream-realm CAPTURES --back-test`, once for each pack. The result of a single climb is checked by
  nothing else, so give the climb `--validate V`, which plays its start and its best team again on V fresh seeds.
  The record is tied to `tools/modes.py`, `tools/team_split.py`, `tools/score_pool.py`, `tools/charms.py` and, for
  `--order model`, `gamelab/learn/order.py` and `gamelab/learn/ridge.py` too
  (`test_dream_realm_record_is_of_the_search_code`).
  (`test_dream_realm_climb_and_study_from_the_record_to_the_result`, `test_score_pool_below_the_total`,
  `test_score_pool_with_another_exit_code`, `test_score_pool_with_a_budget_below_the_default`, `test_score_pool_that_leaves_a_climb_out`,
  `test_score_pool_with_an_output_that_is_cut`, `test_score_pool_in_a_tree_with_other_code`)
- The record of `tools.floor_teams` is tied to `tools/floor_teams.py`, `tools/lineup_seeds.py`, `tools/modes.py` and
  `tools/winprob.py` too, as they were when the canary began. (`test_each_file_of_the_search_code_changes_the_key_of_the_record`,
  `test_floor_teams_the_canary_shows_the_code_it_began_with`)
- A record is one row's, not one module's. (`test_frontier_needs_its_own_record`)
- **The cross-check** (ENV-12) is the PC's alone; home plays nothing. `start` writes `"cross": 32` into the ticket. When
  the module ended with exit 0, the runner copies the spool files of the run's history runs, by run id, to a scratch
  store, `runs/NAME/cross-<n>/`, until 32 battles with a result are in it. It starts `tools.history sweep` and
  `tools.history_replay --key ...` on it, with the run's code and environment. The files of all attempts count, also those
  that `spool` has taken already. Of the 32, up to 8 are battles that ended with an error: a result on the second try is a
  difference. The run counts as running until that is done. The output is `cross-<n>.log`, and at home
  `WORK/pc-runs/NAME/cross.txt`; the scratch store is removed; the module's exit code stays.
  (`test_a_cross_check_goes_through_the_history_runs`, `test_battles_that_ended_with_an_error_are_played_again`,
  `test_the_scratch_store_of_a_cross_check_is_no_file_of_the_run`,
  `test_no_replay_is_started_here`; `CrossTest` in `tests/test_pc_remote.py`)
- What it says besides the count: `the PC's cross-check did not run (exit C)`, `none, NAME did not end with exit 0`,
  `K of another pack than the run's`: `spool` exits 1 and a canary does not pass. Exit 125 is the check's own failure, also
  when battles were logged and the sweep merged none. `no battle was logged` (no file of the run holds one) and `none, the run is older than the PC's own replay`: `spool` exits 0, and a canary does not pass.
  A batch's `fetch` still places its files when the check did not run: it exits 1, and `runs` says `check failed`.
  `N battles are merged here and not checked`: `spool` exits 1 until a check has passed.
  A `stop` during it leaves no answer; `resume` starts one more attempt.
  (`test_a_cross_check_that_did_not_run`, `test_the_fetch_of_a_batch_whose_check_did_not_run`,
  `test_a_merge_that_is_cut_owes_each_battle_once`, `test_battles_that_no_sweep_can_merge`,
  `test_battles_that_are_here_and_never_checked_are_owed`, `test_canary_spool_with_no_battle_logged`,
  `test_a_ticket_from_before_the_cross_check`, `test_stop_during_the_cross_check`)
- A battle that `tools.history_replay` cannot rebuild is counted and is no difference.
  (`test_canary_spool_with_rows_that_are_not_rebuilt`)
- The canary record is written only when the run ended with exit 0 and there was something to compare: for `spool` at
  least one result file of the unit, at least one replayed battle the same, none different and none of another pack; for
  `overlap` exactly one file of that name, equal in every field. It keeps the exit code and the number of files.
  (`test_a_canary_that_did_not_end_well`, `test_a_canary_without_a_result`, `test_a_canary_with_battles_of_another_pack`,
  `test_a_canary_that_failed_fails_again`, `test_overlap_with_no_file_or_two`)
- An overlap canary of `tools.raid` writes to a scratch folder: `--out-dir WORK/canary/NAME` (not existing at home),
  `--date` the date in the name of home's file, `--floors N`. A canary whose comparison fails stays open: `fetch` compares
  an overlap again, `drop` ends it; a spool canary's answer stays the same, so it can only be dropped. One that did not end with exit 0 is not compared: `resume` or `drop`.
- **What the standing decision covers** (`not_covered()`, R1): a unit that home holds, computed again. FILE must be a
  finished result of the module for the same unit, account, captures (by folder name) and pack, and every setting must
  be the one FILE has; a setting left out counts with the tool's default. An option or an input of FILE without a rule,
  and a setting that FILE does not have, need the words. So write out:
  - all: `--acct` or `--uid`, and the captures (`--captures` for `tools.stage_pngs`);
  - `tools.stage_pngs`, `tools.lineup --stage`, under `--place-when needed` (the default): `--ended-hires` (the `ended_hires` of FILE's
    inputs, or `none`: FILE was made with the clock of its day, the run judges a date from 00:00 UTC), and `--lower-formations off`
    where the squares are searched (not with `--place 0`, `--place-search swap` or `all`);
  - `tools.lineup --battle`: `--ults`;
  - `tools.raid`: `--pool`, and `--artifacts` (`none`, or the ones in FILE without the template's own).

  A stage with a daily buff always needs the words: FILE has the buff, not the date that `--buff-date` gives. So does
  a file from before a setting was written down, and a tree in which a file that the defaults come from
  (`DEFAULTS_FROM`) differs from the checkout of the `pc.py` that is run.
  (`test_r1_the_tree_has_other_defaults_than_this_checkout`)

  FILE is believed: one that somebody edited passes at the start and fails at the comparison. So does one from before
  the account's last login. There is no limit on how many held units are compared one after another.
- `WORK/pc-runs/records/<key>.mac.txt` is only read, never written.
  When `parity` differs only because battles were recorded since, delete the file it names.

### Inputs

- **The rule for the scope `sim`** (`SIM_INPUTS`): what a module with a row reads, and nothing that only home's
  reports write. The row `tools.frontier rank` adds the files it reads itself. The other reports of `tools.frontier` stay at home: they are in the scope `gate` (`GATE_INPUTS`), whose
  tests read them, and hold no start. So does `afk-work/test-captures.json`, the list of the captures that the tests on
  recorded battles play. (`test_gate_inputs_hold_the_list_of_test_captures`)
- **The hotfix folders**, `afk-work-hotupdate/hotfix` and `afk-work/packs/*/hotfix`, are inputs of `sim` as soon as they are
  there. (`test_a_hotfix_folder_is_an_input_once_it_is_there`)
- **Streams are compared as they travel.** The PC's copy of a stream differs from home's file, so home's list has the
  size and sha256 of the cleaned bytes, and `--push` sends those with the file's own time. `in step` therefore means that
  the PC has the cleaned file; a full one there counts as `to send` and is replaced. A stream that differs only in a
  token's value is the same input and leaves a gate's record valid. The results are kept in
  `WORK/pc-sync/clean-cache.json` by the full file's sha256; other rules or another request key empty it, and `--rehash`
  does not use it. It also keeps which files of other names hold a game stream (`test_the_cache_of_the_other_files`). A
  push sends only bytes that the list has (`test_only_what_was_judged_is_packed`).
  (`test_streams_have_the_entries_of_their_cleaned_bytes`, `test_a_push_places_the_cleaned_bytes`,
  `test_a_token_value_does_not_change_the_gate_key`, `test_the_cache_of_cleaned_streams`,
  `test_the_cache_with_another_request_key`, `test_a_stream_changed_while_packing`)
- `battles.db` is in no scope: a search writes spool files, and no search on the PC reads a store.
- **The stored record formations travel as one file**, `afk-work/modes/state/record-formations.json`
  (`tools.record_file`, ENV-13), because `tools.stage_pngs` and `tools.lineup` play them as candidates. Where the history
  folder is spool-only they read this file and never a `battles.db` that lies there; a file that is missing, cut or of
  another version ends the run with the command to give. `inputs --push` writes it anew from home's store when the
  store gives other bytes, and says so; a start is refused while it is not what the store gives (R16). A fetch of records
  changes it, also one that brings no new formation, because it holds the time of the newest fetch. `tools.stage_pngs`
  prints what it read; `python -m tools.record_file check --since DAY` counts the results that used an older state.
  (`test_a_push_writes_the_record_formations_first`, `test_the_record_formations_stay_the_macs`,
  `tests/test_record_file.py`)
- What a run not yet fetched has written is left out of the comparison: it is a result on its way back, not an old input.
  So the earlier runs of a chain do not block the next. (`test_what_an_unfetched_run_wrote_is_in_no_list`,
  `test_r10_what_a_run_of_the_chain_wrote`)
- **Compared twice.** A start and a gate compare the inputs first, and once more under the lock when the run is made,
  because another session may have dropped a run or pushed files in between. Then the line is `the inputs changed since
  they were compared: M to send, P pc-only (R10)` (exit 6) and nothing was made: run `inputs`, do what its line asks
  for, and give the command again. A start that was cut after its run was made does not compare again: the run freezes
  the inputs (R6). (`test_the_inputs_are_compared_again_under_the_lock`,
  `test_a_start_that_was_cut_does_not_compare_again`, `test_prepare_needs_the_manifest_of_its_patterns`)
- **Files only the PC has block a start**, because a run reads whole folders: an old capture there could choose the
  account's state, and an old result would count as saved. The PC's own files of the class `local` (a lock file, a
  rates file) are not counted and not pruned. What stays counted is a held file, a file that does not parse, a key
  file: `inputs` names it; look, then `--prune`. (`test_the_names_of_what_only_the_pc_has`,
  `test_r10_the_pcs_own_files_hold_nothing`, `test_a_held_result_is_pruned_before_the_next_start`; real run: none left
  in either scope)
- **Links.** A path must lie inside `afk-work` or `afk-work-hotupdate` once its links are followed, on both machines; a
  link from one of the two into the other is fine. At home, a link that leads elsewhere is not sent: `inputs` says
  how many were left out, with their names in the log. A start and a gate are refused while there is one that leads
  outside, to a place or a file that never travels, or in a loop (R10): a run at home reads through it and the PC cannot. Bring the folder into the work
  folder, or remove the link. A link that nobody can follow does not count. On the PC, a file whose folder leads
  elsewhere, or to a place that never travels (`keys`, `env7`), is not written and `--push` names it; the other files
  are placed, and the exit code is 6. On the way back such a result is held.
  (`test_a_link_to_a_folder_beside_the_work_folders`, `test_a_link_on_the_pc_to_a_folder_beside_the_work_folders`,
  `test_a_result_that_would_leave_the_work_folders_is_held`, `test_r10_links_that_a_run_here_reads_through`,
  `test_r10_links_to_what_never_travels`, `test_a_link_on_the_pc_to_a_folder_that_never_travels`,
  `test_a_result_behind_a_link_to_a_folder_that_never_travels_is_held`; real run: the rule left the number of inputs as
  it was)
- **`--audit`** notes every file of the work folders that the run opens. `fetch` prints
  `inputs read: R files, S in scope, X outside`, and with X above 0 writes the names (at most 200) to
  `WORK/pc-runs/NAME/read-outside.txt`. The run's own files, spool files and local files are not counted as outside.
  Each name there needs an answer: a file that decides results joins `SIM_INPUTS`; a file that belongs to the machine
  joins the class `local`. Until then the run's results may rest on an old or missing file. (`test_what_a_run_read_outside`)

### Result paths

What a run wrote falls into the first class that names it (`CLASSES` in `scripts/pc_remote.py`).

| Class | Paths | What happens | Confirmed by |
|---|---|---|---|
| spool | `afk-work/history/spool/*.jsonl` | stays, counted with its size; `spool NAME` brings it, and a spool canary's `fetch` does | `test_classes`, `test_spool`; real run |
| local | `run_cost`, `logs`, `__pycache__` and `.pytest_cache` folders, `*.lock`, the `SPOOL_ONLY` marker, `history/outbox-*`, and `share/**/index.json` (it lists what this machine drew; home writes its own) | stays, not counted | `test_classes`, `test_the_share_index_stays_on_the_pc`; real run |
| never | anything in a `keys` folder, `*.db`, `*.db-wal`, `*.db-shm` | stays, named; exit 1 | `test_classes` |
| adopt | the row's paths (`afk-work*/lineup/*.json` and `afk-work*/modes/*/*.json`; for `tools.raid`, `tools.floor_teams`, `tools.primal climb` and `tools.modes dura`, `legend-trial` and `dream-hunt` `afk-work*/modes/**/*.json`, for `dream-hunt` also `afk-work*/modes/**/*.teams.jsonl`; for `tools.modes dream-realm` the `.json` files and `afk-work*/studies/**/*.json`; for `tools.frontier rank` `rank.json` and `rank-*.json` in `afk-work*/frontier/*/`) and each `--adopt GLOB` | to the same place at home if nothing is there; `same` when the bytes are equal; a file that the row may replace (`tools.frontier rank`, `tools.modes dura` and `legend-trial`, `tools.floor_teams` for a floor saved with host errors) takes the place of the one that was there when the run began, which goes to `WORK/pc-runs/NAME/replaced/`; else held | `test_classes`; real run |
| held | everything else | to `WORK/pc-runs/NAME/inbox/`; exit 1 | `test_classes`, `test_the_share_index_stays_on_the_pc`; real run |

- **`fetch` asks first how the run ended.** A search that did not end with exit 0 (another code, `died`, `stopped`) is not
  fetched and not closed: exit 1, and the line names `resume` or `fetch --partial` (`resume` or `drop` for a canary). A
  check or a gate is fetched however it ended, because its log is its result; a check that failed exits 1.
  (`test_a_run_that_failed_is_not_fetched`, `test_a_check_that_failed_is_fetched`)
- **`fetch` exits 0** when the run ended with exit 0 and every file is verified and adopted or the same. It exits 1 when
  one is held, broken (a `.json` that does not parse), never, or not verified, when a canary or the cross-check fails, or at R14; 5 while the
  run is not over; 4 when it was dropped; for a gate see below.
- **`fetch --partial`** ends a search that will not be resumed. It adopts the units that were finished by the usual
  rules and counts a file that was cut as broken. Its first line begins `fetch NAME (partial, ended with exit C)`,
  `(partial, stopped)` or `(partial, died)`, and it always exits 1. When every file is verified and the tree is at the
  run's code it closes the run, which cannot be resumed after that; otherwise the run stays open for another fetch.
  Exit 2 for a canary and for a run that ended with exit 0; 5 for one that is queued or live. (`test_fetch_partial`,
  `test_fetch_partial_of_a_run_that_was_cut`, `test_partial_is_for_a_run_that_did_not_end_well`)
- **Resumed during its fetch.** When another session resumes the run while it is fetched, the fetch keeps what it
  adopted and does not close the run: `NAME: resumed since this fetch began: not closed; fetch again when it has
  ended`, exit 1. The next fetch counts those files as the same. (`test_a_run_that_is_resumed_during_its_fetch`,
  `test_a_run_that_is_resumed_and_not_over_when_its_fetch_ends`)
- **`spool` after a resume** brings and merges what the new attempt logged; with nothing new on the PC it prints its
  last lines again. It asks the PC each time. The cross-check is that of the last attempt, over the battles of all
  attempts.
  (`test_spool_after_a_resume`, `test_a_spool_canary_after_a_resume`, `test_spool_after_a_resume_that_logged_nothing`)
- **What a run owns**: what changed since its first attempt began, up to the end of its last attempt that really ran, and
  not what other runs wrote in between. An attempt that was only queued or reserved does not count. A run that never ran
  owns nothing: `look` says 0 new files and `drop` moves nothing. (`test_an_attempt_that_never_ran_does_not_widen_the_run`,
  `test_three_attempts_and_the_last_never_ran`, `test_a_run_that_never_ran_owns_nothing`,
  `test_a_run_found_dead_after_another_ran`)
- **A result with a fixed name** (`replace` of a row: `rank-levers.json`, `rank.json` and `rank-baseline.json` of
  `tools.frontier rank`) takes the place of the file that was at home when the run began. `start` writes that file's sha256
  to `WORK/pc-runs/NAME/replace.json`; the old file is kept in `replaced/` there, and `drop --withdraw` puts it back when
  nobody has written that name since (`test_replace_is_undone_by_a_withdraw`, `test_replace_is_not_undone_over_a_later_file`). One that changed since stays, and the
  result is held. (`test_replace_what_was_here_at_the_start`, `test_replace_leaves_what_changed_since`,
  `test_replace_only_the_names_of_the_row`, `test_replace_what_live_brings`)
- **A held file means the row is incomplete**: it does not say yet where something the module writes belongs. Decide
  the class, and do not get used to the 1.
- A `tools.raid` or `tools.floor_teams` run with an `--out-dir` outside `modes` needs `--adopt` for it, or its files are held.
- A download that is cut goes on after the last piece that arrived when `fetch` or `spool` is given again. The way from
  the PC home can be slow: `spool --plan` says how long at the rate of the last `check --link`.
- **`drop NAME`** moves what the run wrote (spool, adopt, held) to `PCROOT/trash/<n>/` and removes its tree. Local files
  stay; a file written again since stays and is counted (`K kept: changed since`). `fetch X first` (exit 5) means that
  the run was resumed after X ran, and which files are whose is only known once X is fetched or dropped. A dropped run
  may have replaced a file of the scope, so run `inputs` afterwards, and what its line asks for.
  (`test_drop_moves_what_the_run_wrote`, `test_drop_keeps_what_changed_since`,
  `test_a_dropped_rerun_is_sent_again`; real run)

### A live run

`pc.py live NAME` brings the finished results of a batch home, and so to the website, while the run goes on. It is
no proof of anything: `fetch NAME` still brings the whole run and verifies it, and only that closes it.

- **What comes**: `.json` files of the class adopt. A file is ready when nobody wrote to it while it was read, its last
  change is 2 s old and it parses; one that is not is counted `being written` and comes later. Spool files, held files,
  a canary, a check and a gate do not come live. (`test_live_what_is_ready`, `test_live_is_for_the_results_of_a_batch`)
- **Where it goes**: to the same place as with `fetch`, never over another file. When the run writes a file again
  after a `resume`, the one that `live` had placed is replaced while nobody else has changed it, and the old one is kept in
  `WORK/pc-runs/NAME/replaced/`. What finds another file in its place goes to `live-held/` there and is counted; exit 1
  at the end. (`test_live_what_is_here_already`, `test_live_after_a_resume`)
- **Its state** is `WORK/pc-runs/NAME/live.json` at home, with `live-placing.jsonl` beside it while a round places
  files. The PC keeps none, and its verb takes no lock and writes nothing. It does not read a file again that home
  has seen with the same size, time and inode. (`test_live_writes_nothing_in_any_state`,
  `test_live_in_parts_under_the_lock_of_another`, `test_live_reads_no_file_again_that_was_sent`)
- **When it is cut**: after a call that failed or a home that slept, the next round asks again for what is not noted. After
  a `live` that was killed, the next `live`, `fetch` or `drop` finishes what it had begun: it knows the files that were
  placed as its own, and puts back one that was moved aside for a newer one. Until then such a file may be missing from
  its place. A power cut may lose the last notes; a file placed then counts as somebody else's: it stays, `fetch`
  counts it as the same, `--withdraw` leaves it. (`test_live_a_reply_that_is_cut_and_a_link_that_is_down`,
  `test_live_killed_after_a_file_was_placed`, `test_live_killed_while_it_replaces`,
  `test_live_killed_and_then_dropped_or_fetched`)
- One `live` for a run at a time, and no `drop` beside it (exit 5). (`test_two_live_of_one_run`,
  `test_drop_beside_a_first_live_round`)
- **An older copy of `pc.py`** (one without the verb `live`) must not be used for `drop` after live rounds: it does not ask
  about the files that came live, and leaves them. Nor for `fetch` when the run was resumed after a live round: it holds
  each file that the run wrote again, and the old one stays in its place.
- **Any run** can be followed, also one that another tree started, with `--tree` naming a tree at the run's code (R14: at
  other code nothing is placed, exit 1). (`test_live_r14_a_tree_at_other_code`)
- **Its end**: exit 0 when the run ended with exit 0 and everything is here; 10 while it goes on (`--once`, `--max`); 11
  and 12 as `look`. The results of a run that failed or was stopped come too. `runs` says how many are on
  the disk, and how many of those noted are gone since (exit 1 at the end). (`test_live_counts_what_is_on_the_disk`,
  `test_live_until_the_end_and_the_fetch`, `test_live_of_a_run_that_was_cut`)
- **Afterwards** `fetch` counts them as the same (`L were here from live fetches`), and names one that the finished run
  does not have (exit 1). `drop` needs `--keep`, or `--withdraw`, which moves them to `WORK/pc-runs/NAME/withdrawn/`.
  (`test_fetch_names_a_live_file_that_the_run_does_not_have`, `test_drop_after_live_rounds`)
- **When the run turns out suspect**: `live` places nothing more (exit 1), and `fetch` moves its files to `withdrawn/`, also
  those that an earlier `fetch` placed (`fetched` in `live.json`; `fetch-placing.jsonl` until they are noted), but for those
  that somebody changed since; they stay and are named. `spool` says how to move them away. While a `live` is at work `fetch` says so (exit 5).
  `drop NAME --withdraw` does the same for a suspect run that is fetched already. The results of any other fetched run
  stay. (`test_live_results_of_a_suspect_run_are_withdrawn`, `test_a_suspect_run_and_a_live_at_work`,
  `test_withdraw_of_a_suspect_run_that_is_fetched`, `test_what_a_cut_fetch_placed_is_withdrawn`,
  `test_what_a_cut_fetch_placed_and_somebody_changed_is_named`,
  `test_what_a_fetch_put_in_the_place_of_a_live_file_is_withdrawn`, `test_a_cut_fetch_of_a_run_that_is_not_suspect`)
- A run that was resumed after another run ran is refused (exit 5) until that one is fetched: which files are whose
  is not known before.

### Chains, and a gate beside a search

- `start NAME --after PREV` passes every check now, waits on the PC as `queued`, and begins when PREV is over, whatever
  PREV's exit code was. PREV must be the last of the chain. Every run of a chain is one the maintainer named (R1).
  The inputs stay frozen until the chain is fetched (R6). (`test_chain_of_three`, `test_stop_of_a_queued_run`)
- `gate --beside` begins next to one live search; one gate at a time. It is off by default, and its effect on the
  search is not measured. (`test_beside_a_search`, `test_one_search_and_one_gate`)

### The daily runner

`scripts/daily.py --acct NAME run` plays the day's plan (`tools.today plan`), one run after another, until it is stopped
(OPT-75). It calls the verbs above and skips no rule. What may run, and how large, is in `WORK/today/NAME-daily.json`, as
recipes (docs/web/README.md, "The plan of the runs"), with the maintainer's words for each. Its other files are named in the script's docstring. `run --detach` starts it as a process that
outlives the terminal and the session. `once` is one pass, `--dry` prints the commands, `check` makes a dry start of the first run of
each recipe and tree (with no run planned it only sends the inputs; a tree whose `pc.py` has no `--dry` is `not checked`), `hold --why TEXT` and `release` stop and allow new runs, `status` is one
line. (`tests/test_daily.py`)

Each run of the plan names its tree, the options of its `start` (`--unchecked`, `--audit`, `--canary V`, `--needs P`, `--adopt G`; a plan with
another one is refused) and whose `scripts/pc.py` it goes through, for `inputs --push`, `start`, `look`, `wait`, `resume` and `fetch`: this checkout's, or
with `"pc": "tree"` its tree's, for a command that only that one knows. The ledger keeps that for a runner that begins anew. The settings
and a run that is going on are refused (exit 2) when a tree of theirs has no `scripts/pc.py`.

| What happens | What it does |
|---|---|
| no answer (exit 3) | asks again each minute; after 30 min its state says so and it asks every 5, for as long as it takes (`once`: 12 h). When the PC is back it leaves one line, `OUTAGE: ...`, and goes on by itself. A run that died meanwhile is resumed, or, when its day is over, fetched in part and planned anew |
| a `start` or `resume` without an answer | looks before it does anything else. When `pc.py` took the attempt back itself (no runner showed up), that is a failed try and not somebody's stop: it resumes, four attempts in all, with the reason in the log |
| busy (exit 5) | asks again each minute, after 30 min every 15, for as long as it takes (`once`: 12 h), with one line in the log. It makes a new plan every half hour and when the day turns. A run that is over and that nobody fetched is named, with the command. It never stops, drops, fetches or resumes a run that is not its own |
| the PC was waited for (no answer, busy, changing files) and takes the inputs now | nothing begins from the old plan: a new one is made first, because another run may have played the target meanwhile. One new plan for each wait, also when only the start is refused each minute |
| inputs out of step (R10) | one more `inputs --push`, with each `--needs` that the refusal names, and one more start; then it is a refusal, unless login files changed meanwhile (a long fetch, of any account): then push and start are tried each minute |
| the file of the record formations is not the history store's any more (R16) | one more `inputs --push`, which writes it anew, and one more start; then it is a refusal |
| any other refusal | ends with that exit code. The state holds the last lines and the command that `pc.py` names |
| its run died | `resume`, three times; then it ends (12) |
| a run with `"cut": "next"` died or failed | never `resume`, for a tool that goes on from a cut run's files only in a new run: `fetch --partial`, the ledger says `cut`, and the next plan gives a new run under a new name. It is no failure in a row; `runs` of the recipe is its limit. Also under a hold, which keeps the new run from beginning |
| its run was stopped | that was somebody's decision: it ends (12) |
| its run failed (exit 11) | `fetch --partial`, and the next plan; two in a row end it (11) |
| a fetch that is not through | ends with that exit code |
| the newest login is in a folder that never travels (`WORK/snapshot`) | plays the day with the newest that does, and says so. It ends (4) only when there is none and no daily login will come |
| somebody made a login by hand | the next sheet sees it (every 15 min when nothing runs, after every run), the next push sends it, and the day is planned from it. A live session of the account that is going on is waited for, 5 min at most, and the log says so; one of another account is not |
| a hold (`hold --why TEXT`) | begins nothing and resumes nothing; a run that is live is followed and fetched |
| the log of a fetched run names another login folder than the one the run was given (`login_folder`) | it ends (1) and names both. A recipe may give a run an older login than the plan's: only the folder counts then |
| the log of a run that was given no folder names another login than the plan | a newer one was made after the plan and sent with the inputs: it is noted in the ledger and the day is planned anew. An older one ends the runner (1). A log that names none is noted |
| `fetch` left `read-outside.txt` for the run (`--audit`) | it ends (1): the run read files that the PC may have in an older state. The ledger keeps how many (`outside`) and how the run ended |
| `tools.starts write` fails | the plan is made without new start files; `starts` in the state and a line in the log say why |

With `"starts": {"share": K}` in the settings, `tools.starts write` runs between each sheet and its plan: up to K start files for each score
target (more when a newer list came in that day), from the stored shared lineups, in `WORK/modes/NAME/starts-DATE/`. For a Dream Realm level
the stored examples (`-example-`) fill up to K, and one without any file gets one of the account's strongest heroes (`-strongest`). A recipe finds them all with
`"each": "modes/{acct}/starts-{date}/dream-realm-L{level}-*.json"`. Without the key there is no such call.

A run that a person started with `scripts/pc.py` from this machine counts too (`tools/today_plan.py`, "Runs made by hand"): while it is not
fetched, the recipe that it is a run of gives that target nothing (`no run: ... NAME plays it and is not fetched`), and once it is fetched, its start
counts as played, unless the run failed or was cut. A ticket does not say of which login it was, so when the roster changes later that day, such a
start is not searched again: play it by hand, or set `runs` one higher. A run that was started from another machine is not seen; the busy PC is
waited for all the same.

With `login` set in the settings it opens the mode panels once a game day (`tools.modes fetch run`), unless a login that
travels is newer than the reset or `WORK/today/NAME.nologin` is there. The day's marker is written before the try, so a
failed login is not tried again that day. In the quarter of an hour before it, and while it is due, nothing begins: a run would keep it waiting. That is asked at each try of a start too. With
`login: null` it never logs in.

A signal (a closed terminal too) ends the runner and not the run on the PC: the next `run` finds it in the ledger. Every end leaves
one line that begins with `ENDED` in `WORK/today/NAME-daily.log`: why, and what a person has to do. `status` says the same, and calls
a runner that was killed `stopped`.

### A cap on the processors

It is a switch, and `pc.py check` says how it stands. No document or tool sets a limit beside it:

```sh
.venv/bin/python scripts/pc.py threads 0     # no limit: runs, gates and tests may use every processor
.venv/bin/python scripts/pc.py threads 16    # hold all of it to 16, live runs too
```

`pc.py threads N` holds everything of ours on the PC to the first N processors, by CPU affinity, and prints
`cap N of P processors; K of K processes of ours on them`. A process on fewer of these processors counts as on them, one
with a thread on any other does not (`test_a_process_on_fewer_processors_is_on_them`). Exit 1 when that count is not
full, or when the config does not name the wrapper.

- **What starts now.** Each command that `pc.py` gives the PC, a run's too, begins with the config's `wsl_python`. With a
  cap that is `PCROOT/staging/capped-python`, a script that reads the number in `PCROOT/staging/threads` and starts
  python on that many processors; every child inherits them. It is the python that the config named when `threads` wrote
  the script (`test_the_wrapper_starts_the_python_that_was_named`). So the cap holds for runs of older trees and for `resume`
  too, without a word in a ticket. (`test_every_launch_goes_through_the_python_of_the_config`,
  `test_a_call_and_its_children_run_on_the_cap`)
- **What is live.** The command moves every thread of the processes that run from the run root or the tests root (current
  folder or command line) and of their descendants, and looks again after 2 seconds, for what was just starting. Other
  processes of the WSL user stay as they are. (`test_live_processes_are_moved_and_let_go`,
  `test_a_process_of_the_tests_root_is_ours`, `test_threads_looks_again_after_a_while`)
- **The first time:** `pc.py threads N` writes the script and says which line the config needs. From then on a call
  that runs on more processors than the cap is refused with exit 2 and names that line; only `check` and `threads` answer.
  (`test_a_call_outside_the_cap_is_refused`)
- **The script is gone**, or it does not start its python: every verb, `threads` too, ends with exit 3 and says which.
  Set `wsl_python` back to a python of the PC (`python3`), run `pc.py threads N`, which writes the script again, and set
  `wsl_python` to the script again. To change the python, do the same with the new one.
  (`test_a_missing_wrapper_is_named_with_the_way_out`, `test_the_way_out_of_a_missing_wrapper`)
- **Workers.** A run gets the smaller of its `--workers` and the cap as `GAMELAB_WORKERS`, read when its attempt begins.
  A live run keeps the workers it has when the number is raised, until a `resume`. A gate sizes itself.
  (`test_the_workers_of_a_run_are_no_more_than_the_cap_of_now`)
- Runs, gates and tests that go on together share the N processors, and each is slower.
- Affinity is no lock: a program that sets its own processors leaves the cap. Nothing of ours does
  (`test_only_the_helper_sets_processors`), and `check` counts what is outside.

### The clock of WSL is set back

The wall clock of WSL can be set back while a run goes on. What
a run wrote is told by time stamps, so a file written just before the end could be later than the end and was then left out of
the run's results. The start and the end of an attempt and the snapshot before it are therefore stamped later than
everything that is already there (`clock()` in `scripts/pc_remote.py`;
`test_the_clock_is_set_back_while_a_run_ends`, `test_the_clock_is_set_back_while_a_deaf_run_is_stopped`).

### When WSL or the PC stops

- WSL stops its machine when the last session ends. Over SSH each run is therefore held by a `wsl.exe` that Windows itself
  creates, which outlives the SSH connection and keeps the machine up (`test_anchor_asks_windows_for_the_process`;
  real run). [On the PC itself](#on-the-pc-itself) a run does not keep it up. A program started over SSH by hand has no such protection.
- After a Windows restart, or when WSL stops anyway, a run shows as `died` (exit 12), and the queued ones behind it
  too. `.json` files cut in the middle are set aside in the run's folder. `resume NAME` starts one more attempt with the
  same ticket; the tools skip the units that are saved. `resume` cannot chain: resume the first, wait, then the next.
  (`test_killed_from_outside`, `test_exit_3_and_resume`)
- When a run that began later wrote files and is not fetched, `resume` answers `fetch OTHER first` (exit 5) and starts
  nothing. (`test_a_run_resumed_after_another_waits_for_it`, `test_a_run_resumed_after_another_without_files`)
- `resume` reserves its attempt under the lock: the run shows as `queued` from then on, and no other start or push comes
  between. If the command was cut before a runner took the attempt, the run stays `queued`: give `resume` again (it is the
  same attempt), or end it with `stop`. (`test_a_start_between_the_answer_and_the_anchor`,
  `test_a_resume_that_was_cut_goes_on`, `test_stop_of_a_reserved_attempt`)
- `scripts/windows_startup.ps1 -Distro DISTRO -User USER` registers the task that keeps Linux up: at Windows start it opens
  WSL with a program that never ends, as the present Windows user (logon type S4U, no stored password). It starts before a
  logon: MEASURED (1 restart, nobody logged on). A second trigger starts it every minute, because
  Windows does not restart it when its `wsl.exe` ended: MEASURED (1 incident, last result 9). That this trigger brings
  Linux back within about a minute, and does nothing while the task runs, is ASSUMED until a run shows it;
  `schtasks /run /tn gamelab-wsl-stay-up` over SSH starts the task by hand.
- The same command given again updates the task in place, without `-Remove`. `-DryRun` shows the definition, `-Status` the
  triggers, the next run and the last result (ASSUMED: while the task runs, that can be the result of a start that Windows
  refused, 0x800710E0), `-Remove` takes the task away. After `wsl --shutdown` Linux comes back
  by itself: to keep it down, disable or remove the task.
- What happened is told by `scripts/heartbeat.py`: after `install` in Linux it writes one line each minute, and
  `report --hours 24` counts the minutes, the restarts, the gaps and the changes of the clock (exit 0 only when no minute is
  missing, nothing restarted and the clock was not changed).

### The gate on the PC

On the PC itself the whole gate runs in the checkout ([above](#on-the-pc-itself)). This section is the gate as another machine asks for it over SSH, which is then home. There `scripts/gate.py [--tree TREE]` is the command for a tree, after `pc.py inputs --scope gate --push` (and `--prune`, see R10).
It runs `pc.py gate` unless this tree with these inputs has a record (below), then at home `scripts/pr_gate.py --after-pc`: the tests the PC
skipped, the data check and the personal check with the private list. Only `gate: PASS; tests M of M ran and passed, ...` as
its last line says that both parts passed. When the PC does not answer (exit 3), ask again later. `--again` asks the PC although there is a record. Nobody may edit the checkout
while it runs: it ends with FAIL when the tree changed, so other work goes in a worktree. (`tests/test_gate.py`)

**The tests that play battles run on the PC.** They find their captures through `afk-work/test-captures.json`, which is in
the gate's scope: a changed list is a change to send and gives the gate another key. Without the file they skip on the
PC and are left for home. A test that fails on the PC gets a skip condition of its own, never a place on a list.
(`test_gate_inputs_changed_list_is_another_key`, `test_gate_inputs_without_the_list`)
One that is left for home and would play a battle there fails: `gate: TEST would play a battle here: it belongs on the
PC`, also when the test caught the error (`gamelab/no_battle.py`; a runtime without a battle and the browser's first-tick
probes may run). A process that a test starts without the `GAMELAB_*` variables is not covered.
(`test_a_battle_refused_here_fails_the_gate`, `test_a_tree_without_the_guard`,
`test_a_tree_that_has_the_guard_and_does_not_install_it`, `tests/test_no_battle.py`)

While the PC works, `pc.py look gate-<n>` shows the gate's live lines among the last five of its log: `now: <step> started`,
and at least every 30 s of the tests `now: pytest D of M done: ...` with the names of the first failed ones.

The PC's part alone is `pc.py gate --tree TREE`. It is a run `gate-<n>`; when home's side is cut,
`wait` and `fetch` do the rest. It ends with
`gate: L of N lines PASS on the PC; tests P passed, S skipped of M collected`. M is counted at home. Exit 0 needs no
FAIL line and P + S = M. L counts the lines that say PASS only: a SKIPPED line is among the lines and not among the passes.

**The record of a gate.** The fetch that closes a gate with exit 0 writes `WORK/pc-runs/records/gate-<key>.json`, so that
the same tree need not run there again. A gate that ends with a verdict and another exit code removes the record of its
key; one that died or was stopped leaves it. The key holds what decides the result: the tree and the base's tree (not their
commits, so a new message or a squash has the same key), every input file of the scope by size and sha256, the gate's
arguments and the scope. A tree with changes that are not committed is refused, so it never has a record. A gate that may
read files on the PC which home's list does not describe gets no record: with `--beside` or `--after`, and while a run that
is not fetched has written files there (all its new files count, also those outside the scope). It says
`no record will be kept: ...` with the reason when it starts: its pass writes nothing and leaves an older record alone, and
its failure removes the record of the key like any other. With `--recorded`, which `scripts/gate.py` passes, such a gate is
refused before it begins (exit 4). What home
runs itself, the skipped tests and the checks that need its files, is never in a record, because what it reads cannot be
listed. (`test_the_record_of_a_gate`, `test_a_gate_that_did_not_pass_has_no_record`,
`test_a_gate_that_fails_removes_the_record`, `test_what_the_key_of_a_gate_holds`,
`test_busy_ok_does_not_change_the_key`, `test_no_record_beside_a_search`, `test_no_record_behind_a_search`,
`test_no_record_while_a_run_is_not_fetched`, `test_a_gate_that_is_not_recorded`,
`test_recorded_refuses_before_the_run`)

**The personal check on the PC.** `pc.py gate` starts `scripts/pr_gate.py` with `--on-pc`; nothing else passes that option.
The check is started all the same. Exit 0 is PASS, and a finding (exit 1) or an error (exit 2) is FAIL, with the
option as without it. Exit 3 means that the check has nothing to compare with: the PC holds account ids and by design no
private list. Where it ends with exit 3 no pattern was compared, the generic ones included. With the
option that line reads `personal check: SKIPPED, left for the Mac` and does not fail the gate; without it, it is FAIL.
Run the check at home before the change goes out. A `--tree` whose `pr_gate.py` lacks the option is refused (exit 6)
before the PC is asked. (`test_a_personal_check_that_is_left_for_the_mac_is_no_pass`,
`test_a_tree_whose_gate_lacks_the_option`, and in `tests/test_pr_gate.py` `test_on_the_pc_only_exit_3_is_left_for_the_mac`)

Gate lines by machine:

| Line | Where | Confirmed by |
|---|---|---|
| `compileall`, `compileall 3.11` | PC | real run |
| `data check` | PC, and again at home: it looks for every key of `WORK/keys/`, and the PC has only `request.key` and the `*.uid` files | real run; `test_all_pass` |
| `pytest` | PC; the tests skipped there at home, with the command the gate prints (their ids are in `WORK/pc-runs/gate-<n>/skipped.txt`) | `test_skipped_tests`, `test_pytest_reads_the_file_of_skipped_tests`; real run |
| `coverage` | PC | real run |
| `replay_battles`, branch and base | PC | real run |
| `personal check` | PC: `SKIPPED, left for the Mac` when it has no private list. With the list: home, which it never leaves | `test_a_personal_check_that_is_left_for_the_mac_is_no_pass`, `test_all_pass`; not run on a real PC |
| the report lines (`pr_gate.py --report`) | home | `test_all_pass` |

- `--base` takes the name of a branch (default `origin/main`), not a commit: a bundle carries refs. (`test_the_base`)
- `pr_gate.py` fetches `origin` by itself. On the PC `origin` is therefore the clone itself, with one refspec that can
  only write the gate's base again; a gate cannot fetch from anywhere else. (`test_the_gates_own_fetch_keeps_the_base`)
- `drop` of a gate that began beside a search moves nothing: the files may be the search's
  (`test_dropping_a_gate_leaves_the_files_of_the_search`). A gate that ran alone writes no file in the work folders
  (real run), so its `drop` has nothing to move; a file that a test leaked would go to the trash.

### A worker's tests

`pc.py test tests/test_x.py` runs these tests on the PC, of the current worktree as it is: changed, staged, deleted and new
files count, ignored ones do not. It is for the tests of one step. **It is not a gate**: it writes no record, and
`scripts/gate.py` stays the check of a finished tree.

- **What to give.** Paths and ids from the top of the tree, or `-k EXPR`; `-m EXPR` and `-x` beside them. Give the paths
  together, not on both sides of an option. Any other pytest option is refused with exit 2. With `-x` each part (a file, or a
  class of a large file) stops at its first failure, and the tests after it are counted as not reported.
  (`test_verb_arguments`, `test_verb_chooses`, `test_verb_x_stops_a_part`)
- **How the tree travels.** As a commit on HEAD, made with a copy of the index in a temporary repository: the worktree, its
  index, the refs and the stored objects stay as they are, also when the snapshot is refused. The same content is sent once.
  (`test_snapshot_content`, `test_snapshot_sent_once`, `test_snapshot_sends_only_what_changed`,
  `test_snapshot_leaves_the_worktree_alone`)
- **What does not travel.** The call names the files that go along and are not in HEAD. It sends nothing, exit 4, when such a
  file, staged or not, lies outside `gamelab/`, `tools/`, `tests/`, `scripts/` and `docs/`; when the tree holds a key file
  (R12) or something that `scripts/check_no_game_data.py` refuses; when a commit that the PC has not yet held a key file;
  when a changed file looks like a capture; when a changed file, or one of any commit that the PC has not yet, holds a login
  token of the captures here, raw or in another spelling (R15); or when the snapshot is over 20 MB. Not recognised: a token
  of a login that is in no capture of the gate scope, one that is split over two literals, one in UTF-16, one inside a packed
  or encrypted file, and a renamed copy of an HTTP or TLS stream. (`test_snapshot_refuses_a_known_token`,
  `test_snapshot_refuses_a_known_token_in_a_commit`, `test_snapshot_refuses_a_key_file_in_an_earlier_commit`,
  `test_snapshot_refuses_what_nobody_named`, `test_snapshot_refuses_a_capture_and_game_data`,
  `test_snapshot_with_a_key_file`, `test_snapshot_too_large`)
- **Where it runs.** In a second root, `tests_root`, with a clone and no work folder, so the tests find what CI's runner finds.
  The first call makes it, in a new or empty folder, and writes the mark `TESTS_ROOT` there before anything else; a folder
  without the mark is refused and left as it is. It may not be PCROOT, inside it or around it, no link may lead out of
  it, and no work folder may lie in it: move one away that a test made. Nothing of PCROOT is read, written or
  locked, so a live search and its results are left alone but for the processors.
  (`test_verb_tests_root`, `test_verb_only_in_a_marked_root`, `test_verb_a_link_out_of_the_tests_root`, `test_verb_beside_the_run_root`, `test_verb_environment`)
- **How much it takes.** All calls together have as many processes as `threads` allows, every processor without a cap, and one call takes
  half of them (`--jobs N` for another number), at normal priority. A call waits
  up to 120 s (`--wait`) for room, and as long for another call of the same worktree, then exits 5. Different worktrees run
  at once. (`test_the_tests_take_what_the_cap_allows_and_everything_without_one`, `test_slots_used_up`, `test_verb_same_worktree_twice`, `test_verb_two_worktrees_at_once`)
- **How it ends.** After 900 s (`--max`) the tests are ended, exit 1. When the connection is cut they end too, and the call is
  given again. Processes that a test put in a session of their own end with it: they are known by a TMPDIR that is
  the call's or lies below it, which no run has. What a killed call left ends with the next call of any worktree. (`test_verb_time_limit`,
  `test_verb_cut_connection_ends_the_tests`, `test_verb_a_process_in_a_session_of_its_own_ends`,
  `test_verb_second_signal_during_the_clean_up`, `test_verb_ends_what_a_killed_call_of_another_tree_left`)
- **Old trees.** A call removes the test trees that no call used for 7 days, and names them with their size. One whose lock is
  held stays, and so does everything else on the PC. (`test_verb_removes_unused_trees`)
- **What it says.** The compile lines that did not pass, at most 20 failed ids, how many tests were skipped, and the count. The log
  is `WORK/logs/pc-test-<key>.log`, the skipped ids with their reasons `pc-test-<key>-skipped.txt` beside it, and the ids alone, one a line,
  `pc-test-<key>-skipped-ids.txt`, which `scripts/pr_gate.py --changed` runs at home when it drives the PC over SSH; the next call of
  the worktree replaces all three. Exit 0 needs a test that passed and none that failed. (`test_verb_failures`,
  `test_verb_skips`, `test_verb_test_without_a_status`, `test_verb_compile_failure`)

**What a pass does not show.** Tests on game data, keys or captures skip there, and so do the macOS-only ones. The macOS side
of tests that do run (`ps`, file names that differ only in case, the Tailscale path) is not exercised either, and nothing runs
on native Windows. `scripts/gate.py` covers the tests on game data, keys and captures. It covers the macOS part only when home is a
Mac; on the PC nothing does.

### The fallback: the native Windows root

A second root on a Windows drive, from before WSL. This section and those after it, to "Spool shipping", describe it as it
was used while the project was on a Mac; "the Mac" there is that machine. `pc.py` does not touch this root. It gives the Mac's results too, but
spends much longer per stage, because Windows starts its worker processes anew where Linux forks them. Use it only when WSL is not available, by hand, with "PC setup" above and:

- Code: a git bundle of `origin/main` sent with `scp`, then `git init`, `git fetch <bundle> refs/remotes/origin/main` and
  `git switch --detach FETCH_HEAD`. `git clone` of such a bundle gives an empty clone.
- `uv sync --locked --python PCPY`, where PCPY is the real folder of a Python 3.12 that `uv` installed
  (`cpython-3.12.<n>-...\python.exe`), not the `cpython-3.12-...` link beside it, and `UV_PYTHON_INSTALL_DIR` is set to
  another folder. Windows does not follow that link in an SSH session, and a `.venv` built on it does not start
  (`uv venv --clear --python PCPY` first, if one was).
- A long run needs a process created by the Windows management service (`Invoke-CimMethod -ClassName Win32_Process
  -MethodName Create`), not by the SSH session, which would take it along when it ends.

### Files: single archives with checksums

For the native root, and to fill a new root without the slow first push. On the Mac, in the snapshot folder
("Snapshot on the Mac" below), from the folder that holds `afk-work`:
`COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --exclude .DS_Store -L -cf <snapshot>/NAME.tar PATHS`. `-L`
archives what a link points to. The paths start at `afk-work/` or `afk-work-hotupdate/`, so every archive extracts in
the root.

| Archive | Holds |
|---|---|
| `igame-hotupdate.tar` | `afk-work-hotupdate/igame` |
| `igame.tar` | `afk-work/igame`, and `Pb` of each `afk-work/igame-hotupdate-*` |
| `pack-<version>.tar` | `afk-work/packs/<version>/igame`, for recorded battles of an older server version |
| `work.tar` | `afk-work`: `protos`, `captures/streams`, `records/sessions`, `modes`, `ladder`, `arena`, `learn/examples`, `frontier`, `stage_lines.json`; `afk-work-hotupdate`: `run_cost`, `frontier`; in both: `hero_names.json`, `artifact_names.json`, the English language table (`gamelab.names.LANG_FILE`) |
| `lineup.tar` | `lineup` of both folders (saved results) |
| `keys.tar` | `keys/request.key` and `keys/*.uid`, for both folders and the pack |
| `history/battles.db` | the history store, through the backup API; only `tools.history_replay` on the PC needs it |

An account's e-mail, password, signing key, asset key and emulator list are left out: no simulation reads them.
**`tar` takes the streams as captured, login tokens included**, so give it `--exclude '*_up.bin' --exclude '*_dn.bin'`. For
the WSL root `pc.py inputs --push` then brings them cleaned. For the native root write cleaned copies with
`python -m tools.clean_streams mirror DIR` and archive only the `*_up.bin` and `*_dn.bin` files of DIR: the rest of it is
links to the Mac's real folders, the keys too. Send the archives with `SHA256SUMS`, check
every hash on the PC, extract only when all are right, create `afk-work/history/SPOOL_ONLY` and delete the copy of `keys.tar`. For the WSL root, `pc.py inputs` then says what
is still missing or differs.

## Snapshot on the Mac

Never while a fetch runs (a fetch writes sessions and the store). Write into one new folder, with READY last:

1. `battles.db`: SQLite online backup (the backup API, `sqlite3.Connection.backup`), not a file copy.
2. Text files: STATS (`tools.history stats`), SESSIONS (the session folders' names), STAGES (the stage IDs to run),
   PLAN (`stage_pngs --plan` output for STAGES on the Mac), COMMIT (the checked-out commit), REPLAY (the replay count).
3. `igame.tar`, `lineup.tar` (and a captures tar if needed), and `SHA256SUMS` for every file of the snapshot, so the
   PC reads single files only (next section).
4. READY, written after everything else. The PC copies only a folder that has READY.

## Reading the share from Windows

Windows 11 requires signed SMB. Listing a large folder on the Mac's share fails partway with "Invalid Signature"
(robocopy, Explorer,
`Get-ChildItem` and `os.scandir` all fail). Single-file reads work, and small
listings work. After an error the connection refuses requests for about 1 s: wait before retrying. Do not turn off
signing (the maintainer's call).

- **Supported route:** copy the snapshot's `igame.tar`, `lineup.tar` and `SHA256SUMS` as single files, check sha256,
  then extract locally.
- **Fallback for igame:** copy file by file from the names in `manifest.json` (no listing) and verify each sha256. In
  the manifest `size` is the encrypted container's size; the decoded length is `payload`
  (`.DS_Store` files are not copied).
- **Other folders:** list with server-side name filters (`80*`, `81*`, ...; case-insensitive) and split a filter that
  still fails by one more character. Use only letters, digits and `_-.`: a `(` makes the server fail with "Not enough
  memory resources".
- **UNC paths:** Git Bash rewrites UNC arguments passed to Python. Run Python with `\\<mac-ip>\...` paths from
  PowerShell or cmd. A mapped drive letter may not exist; the UNC path works.

## PC smoke check (before the first batch)

1. Keys: `stage_pngs --plan <STAGES>` prints a PLAN identical to the snapshot's PLAN (same saved and to-search counts).
2. The replay count the PC reports equals REPLAY (command: `tools.replay_battles <capture>/<stream>_dn.bin` with
   `GAMELAB_WORK_DIR` set to the hot-update work folder).
3. One stage rerun. First copy the Mac's saved JSON for that stage out of `afk-work-hotupdate/lineup` to a side folder
   (for example `WORK/pc-smoke/`), since `--rerun` overwrites it. Then `stage_pngs --min-wins 99 --rerun <one stage>`;
   its `stages` block in the saved JSON is identical to the Mac's copy (`--min-wins 99` draws nothing).
   Only `inputs.captures` (the paths) and `inputs.cost` differ. Put the Mac's saved JSON back afterwards.

Captures: `--captures` takes folder paths, not capture names (for example
`../afk-work/captures/streams/<capture>`); names fail with "no login reply (Dn_User) in the captures". The
result key does not depend on the path (OPT-36), so Windows paths keep the Mac's keys.

If any of the three differs, stop and tell the Mac side: the inputs are not the same.

## Running a batch

- Worker count: `--workers N`. The default uses every logical core on Windows: start with the default (all logical
  cores), measure seconds per stage on the first batch, and lower `--workers` if the PC is in use.
- Batches of 50 stages: `stage_pngs --effort quick --top 3 --min-wins 99 <50 stages>` (`--min-wins 99` keeps the PC from drawing) (flags as the maintainer's run asks).
- With the folder spool-only (setup step 5), the run leaves its spool files and merges nothing into the PC's store (see
  "Spool shipping"). Without it, the PC merges into its own copy of the store, which is never shipped back.

## Hand-back

1. When a batch is done, the PC copies the new saved results from `afk-work-hotupdate/lineup` to
   `WORK/pc-inbox/<batch>/`, and writes DONE there last.
2. The Mac: for each inbox folder with DONE, `cp -n` (no overwrite) its files into `afk-work-hotupdate/lineup`, then
   `stage_pngs --plan <batch stages>` shows N saved (N = the batch's stage count), then the Mac draws.

## Spool shipping (history)

The PC's battles go into the Mac's store through the spool files, not through the PC's database.

PC (with no run in progress): rename `WORK/history/spool` to `WORK/history/outbox-<stamp>`, copy that folder to
`WORK/history/incoming/<stamp>/` on the Mac share, and write an empty `SHIPPED` file there last.

Mac: only when `incoming/<stamp>/SHIPPED` exists, move the `*-0.jsonl` files first, then the rest, out of `incoming/<stamp>/` into `WORK/history/spool/`. Use a
rename on one volume (`mv`), never a copy into `spool/`: a sweep must not see a half-written file. Then run
`.venv/bin/python -m tools.history sweep`. Header lines carry the PC's host name, so the Mac's sweep merges them
(liveness of another host's run cannot be known). Counts: worker files that arrive before their `-0` file are counted
as orphans and merge at the sweep after it arrives; a file adopted twice counts as `already` and adds no row; a cut
last line counts as `truncated`.

Spool-only is on when the history folder holds `SPOOL_ONLY` or `GAMELAB_HISTORY_SPOOL_ONLY` is exactly `1`: `sweep()` does nothing and `Run.finish()` merges nothing, removes only
its own lock, appends a `finish` line with `finished_at` to the run's `-0` file (the merge at home sets `runs.finished_at` from it, so shipped runs count as finished) and leaves every spool file; the summary line reads `history: spool kept for another machine (N files)`.

A run that ends on an exception appends no `finish` line, so the merge at home leaves its `finished_at` NULL (OPT-38). A PC on a
snapshot commit older than OPT-38 still writes the line: correct such a run at home with
`.venv/bin/python -m tools.history mark-unfinished <run_id>`. Re-adopting that run's `-0` file from the PC's outbox sets
`finished_at` again.

On native Windows `history._alive` uses `OpenProcess` / `GetExitCodeProcess` (`os.kill(pid, 0)` would send Ctrl+C there), and
there is no `fcntl`, so runs are lockless: live only when the header's host is this host and the process exists.

After a store was copied to another machine, `.venv/bin/python -m tools.history --dir COPY compare ORIGINAL` checks the
copy and writes to neither file. Exit 0 says: SQLite's `integrity_check` finds no damage in either file, the copy has every
key and every column of the original, every shared battle has the same result, damage and time, and the original has no spool
file that is not merged. Not compared are the other columns of a shared row, such as a battle's units or the bytes of a
blob. Exit 1 names up to 20 keys per table, exit 2 says that nothing could be compared.

## What does not work on native Windows

- `scripts/pr_gate.py` and the git hooks on native Windows (they assume a POSIX shell). The gate runs on the PC
  under WSL ([The gate on the PC](#the-gate-on-the-pc)).
- The `reverser` agent's REA server (it starts through `sh`) and `scripts/setup_machine.sh`.
- Drawing: `tools/formation_card.py` looks for its fonts where macOS and Linux keep them, not where Windows does.
