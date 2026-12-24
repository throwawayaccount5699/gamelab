# Second machine: a run-only Windows PC (OPT-37)

Why: the optimizer scales with cores. A Windows PC runs
`tools.stage_pngs` searches offline on a snapshot of the Mac's work folder. The Mac keeps everything that talks to the
game's servers and everything that draws.

Transport is macOS File Sharing (SMB) on the LAN; the run-only PC session does not
load REA (AGENTS.md section 3); the PC's battles are logged into the history store.

## Rules

- **Same commit on both machines.** `tools.stage_pngs` keys every saved result with a digest of its code files
  (`code_digest`). The PC checks out the commit the snapshot was made at (`git switch --detach <commit>`, the commit is
  in the snapshot's COMMIT file). Check: `.venv/bin/python -c "from tools import stage_pngs, history;
  print(stage_pngs.code_digest(), history.engine_digest())"` prints the same two values on both machines.
- **Stage work stays on the snapshot's COMMIT even after main moves** (the PC, and the Mac's stage hand-back). A change to those code files re-keys every saved stage_pngs result, so a run on newer code would not find them.
- **No fetch on the PC.** Live requests (`tools.fetch_records`, fetch sessions, login) are the Mac's. The PC runs with
  the files it was given and never opens a connection to the game's servers.
- **No drawing on the PC** (fonts and art are the Mac's); the PC only searches and saves results.
- Never copy the live `battles.db` (SQLite in use); use the snapshot's backup copy.

## PC setup (once)

1. Install Git for Windows and `uv` (not older than the version CI uses). Set `PYTHONUTF8=1` for the user. `gh` is
   not needed: the PC fetches code with git's credential manager and never commits or pushes (its hooks refuse a commit:
   `WORK/keys` holds account ids there and no local list). `python` on PATH may be
   the Microsoft Store stub: run everything through `.venv\Scripts\python` or `uv run`.
2. Choose a short ASCII root without spaces, called PCROOT here (for example a top-level folder on a fast drive).
   Lay out `PCROOT/gamelab/` (the clone), `PCROOT/afk-work/` (WORK) and `PCROOT/afk-work-hotupdate/` beside it.
3. `git clone` into `PCROOT/gamelab/`, then `git switch --detach <commit of the snapshot>`, then `uv sync --locked`. Run everything through
   `.venv\Scripts\python`.
4. Copy from the Mac's snapshot by need (real copies, never symlinks, never the live files):
   - `WORK/history/battles.db` from the snapshot's backup copy;
   - the hot-update igame (decoded Lua and configs), as a real copy;
   - `WORK/captures/streams`;
   - `afk-work-hotupdate/lineup` (saved results, so the PC does not search what is saved);
   - `WORK/records/sessions` and `WORK/modes/state`;
   - `WORK/keys` (read at run time; never committed or posted).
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
its own lock, appends a `finish` line with `finished_at` to the run's `-0` file (the Mac's merge sets `runs.finished_at` from it, so shipped runs count as finished) and leaves every spool file; the summary line reads `history: spool kept for another machine (N files)`.

A run that ends on an exception appends no `finish` line, so the Mac's merge leaves its `finished_at` NULL (OPT-38). A PC on a
snapshot commit older than OPT-38 still writes the line: correct such a run on the Mac with
`.venv/bin/python -m tools.history mark-unfinished <run_id>`. Re-adopting that run's `-0` file from the PC's outbox sets
`finished_at` again.

On Windows `history._alive` uses `OpenProcess` / `GetExitCodeProcess` (`os.kill(pid, 0)` would send Ctrl+C there), and
there is no `fcntl`, so runs are lockless: live only when the header's host is this host and the process exists.

## What does not work on Windows

- `scripts/pr_gate.py` and the git hooks (they assume a POSIX shell and macOS paths): run the pytest suite by hand.
- `.mcp.json` (it starts REA through `sh`) and `scripts/setup_machine.sh`.
- Drawing: the fonts the drawings use are the Mac's. That is why the Mac draws.
