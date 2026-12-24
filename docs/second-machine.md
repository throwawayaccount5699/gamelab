# Second machine: a run-only Windows PC (OPT-37)

Why: the optimizer scales with cores. A Windows PC runs
`tools.stage_pngs` searches offline on a snapshot of the Mac's work folder. The Mac keeps everything that talks to the
game's servers and everything that draws.

Transport is macOS File Sharing (SMB) on the LAN; the run-only PC session does not
load REA (AGENTS.md section 3); the PC's battles are logged into the history store.

The PC needs no agent of its own: the Mac can operate it headless over SSH, through Tailscale
([Over SSH](#over-ssh-env-8)). Code and files go over SSH too, and the SMB route below is then the fallback. Which
simulations the PC runs stays the maintainer's decision.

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

Over SSH, use the commands of [Over SSH](#over-ssh-env-8) for steps 3 to 5.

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

## Over SSH (ENV-8)

MEASURED on Windows 11, except where it says ASSUMED. Replace the placeholders: `<user>` and
`<pc>` are the PC's Windows user and its Tailscale name, PCROOT is the folder of setup step 2 (`scp` wants it with
forward slashes), PCPY is explained under the code step. Never commit their real values.

### Turn SSH on (once, on the PC, as administrator)

Run this block in PowerShell opened as Administrator:

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Set-Service sshd -StartupType Automatic; Start-Service sshd
Set-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -Profile Any -RemoteAddress '<tailscale-range>'
$k = 'C:\ProgramData\ssh\administrators_authorized_keys'
Add-Content $k '<public key of the Mac>'
icacls $k /inheritance:r /grant 'Administrators:F' /grant 'SYSTEM:F'
whoami
```

- The first two lines install Windows' built-in SSH server and start it, now and at every boot.
- The firewall line lets only Tailscale addresses reach it, on any network profile. `<tailscale-range>` is the IPv4
  range Tailscale gives its devices, in CIDR form (Tailscale's documentation names it).
- The key lines put the Mac's public key in the file Windows reads for an administrator account, and `icacls` leaves
  only administrators and the system with access to that file.
- `whoami` prints the user name for `<user>`.

### Send a command, start a long run, read it back

Shell functions for the Mac (paste them; the remote shell is cmd, so scripts go encoded and need no quoting):

```sh
PC='<user>@<pc>'
pc() {   # run the PowerShell script on standard input on the PC
  ssh -o BatchMode=yes "$PC" powershell -NoProfile -EncodedCommand \
    "$( (echo '$ProgressPreference="SilentlyContinue"'; cat) | iconv -t UTF-16LE | base64 | tr -d '\n')"
}
pcrun() {   # pcrun NAME MODULE [ARG...]: start a module detached on the PC
  local name=$1; shift
  pc <<E
\$n = '$name'; \$r = 'PCROOT\runs'
if (Test-Path "\$r\\\$n.cmd") { 'name already used'; exit 1 }
New-Item -ItemType Directory -Force \$r | Out-Null
@"
@echo off
cd /d PCROOT\gamelab
set PYTHONUTF8=1
.venv\Scripts\python -u -m $* > \$r\\\$n.log 2>&1
echo %ERRORLEVEL% > \$r\\\$n.exit
"@ | Set-Content -Encoding ascii "\$r\\\$n.cmd"
\$p = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine = "cmd /c \$r\\\$n.cmd"}
"started, pid \$(\$p.ProcessId), return \$(\$p.ReturnValue)"
E
}
pclook() {   # pclook NAME: the last lines and the exit code
  pc <<E
Get-Content 'PCROOT\runs\\$1.log' -Tail 5 -Encoding utf8
if (Test-Path 'PCROOT\runs\\$1.exit') { "exit " + (Get-Content 'PCROOT\runs\\$1.exit') } else { 'still running' }
E
}
```

- One short command: `pc <<'E'`, then `Set-Location PCROOT\gamelab` and
  `.venv\Scripts\python -m tools.history stats`, then `E`.
- A long run: `pcrun NAME tools.<module> ARGS`, later `pclook NAME`. The process is created by the Windows management
  service, not by the SSH session, so it goes on when the session ends and leaves its exit code (MEASURED).
- To stop a run: `taskkill /T /F /PID <pid>` with the pid `pcrun` printed; it ends the whole process tree.
- Idle sleep must be off on the PC (setup step 6); nothing here holds it off.

### Code: a git bundle

The PC needs no GitHub login this way: the Mac sends the commits. The same commands update the PC later.

```sh
git fetch origin && git bundle create gamelab.bundle origin/main
scp -q gamelab.bundle "$PC:PCROOT/staging/"
pc <<'E'
if (-not (Test-Path PCROOT\gamelab)) { git init -q -b main PCROOT\gamelab }
Set-Location PCROOT\gamelab
git fetch -q PCROOT\staging\gamelab.bundle refs/remotes/origin/main
git switch -q --detach FETCH_HEAD
git rev-parse HEAD
$env:UV_CACHE_DIR = 'PCROOT\uv-cache'; $env:UV_PYTHON_INSTALL_DIR = 'PCROOT\uv-python'
cmd /c "uv sync --locked --python PCPY 2>&1"
E
```

`git clone` of this bundle gives an empty clone, because it holds only the remote-tracking name; hence init and fetch.
**PCPY is the real folder of a Python 3.12 that `uv` installed** (`cpython-3.12.<n>-...\python.exe`), not the
`cpython-3.12-...` link beside it. Windows refuses to follow that link in an SSH session (`untrusted mount point`, os
error 448), and a `.venv` built on it fails with `uv trampoline failed to spawn Python child process`.
`UV_PYTHON_INSTALL_DIR` set to another folder makes `uv` keep the real path. If `.venv` was already built on the link,
run `uv venv --clear --python PCPY` first, with the same two variables.

### Files: single archives with checksums

On the Mac, into the snapshot folder ("Snapshot on the Mac" below), from the folder that holds `afk-work`:
`COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata --exclude .DS_Store -L -cf <snapshot>/NAME.tar PATHS`. `-L` archives what a link
points to. The paths start at `afk-work/` or `afk-work-hotupdate/`, so every archive extracts in PCROOT.

| Archive | Holds |
|---|---|
| `igame-hotupdate.tar` | `afk-work-hotupdate/igame` |
| `igame.tar` | `afk-work/igame`, and `Pb` of each `afk-work/igame-hotupdate-*` |
| `pack-<version>.tar` | `afk-work/packs/<version>/igame`, one per older pack that recorded battles need |
| `work.tar` | `afk-work`: `protos`, `captures/streams`, `records/sessions`, `modes`, `ladder`, `arena`, `learn/examples`, `frontier`, `stage_lines.json`; `afk-work-hotupdate`: `run_cost`, `frontier`; in both: `hero_names.json`, `artifact_names.json`, the English language table (`gamelab.names.LANG_FILE`) |
| `lineup.tar` | `lineup` of both folders (saved results) |
| `keys.tar` | `keys/request.key` and `keys/*.uid`, for both folders and the packs |
| `history/battles.db` | the history store, through the backup API |

The set comes from the files that `tools.replay_all` and `stage_pngs --plan` open (MEASURED with an audit hook)
and from the paths the other simulation tools name (READ IN CODE). An account's e-mail, password, signing key,
asset key and emulator list are left out: no simulation reads them, and the PC never logs in.

```sh
scp -q *.tar *.txt SHA256SUMS history/battles.db "$PC:PCROOT/staging/"
pc <<'E'
Set-Location PCROOT\staging
$ok = 0; $n = 0
foreach ($l in Get-Content SHA256SUMS) { $h, $f = $l -split '  ', 2; $n++; $p = Split-Path $f -Leaf
  if ((Get-FileHash -Algorithm SHA256 $p).Hash.ToLower() -eq $h) { $ok++ } else { "BAD $f" } }
"$ok of $n files verified"
E
```

Only when all are verified: `C:\Windows\System32\tar.exe -xf staging\NAME.tar -C PCROOT` for each archive, move
`battles.db` to `afk-work\history\`, create `afk-work\history\SPOOL_ONLY` (setup step 5) and delete
`staging\keys.tar`.

### Smoke check over SSH

Run each line on both machines, on the same commit (on the PC through `pc`, the long ones through `pcrun`). The PC is
ready when it prints what the Mac prints:

| Command | What must be the same |
|---|---|
| `python -c "from tools import stage_pngs, history; print(stage_pngs.code_digest(), history.engine_digest())"` | both digests |
| `python -c "from tools import lineup; print(lineup.pack_hash())"` | the hash of the pack |
| `python -m tools.replay_all` | the whole output, with its line `M of N recorded battles reproduce exactly` |
| `python -m tools.stage_pngs --plan --effort quick --top 3 --min-wins 99 <stage>` | the line `1 stages: S saved, T to search` and the battle counts; workers and times differ |

`tools.replay_all` is what `scripts/pr_gate.py --sim` runs; the gate itself does not run on Windows. With more than
one account registered, `stage_pngs` needs `--acct NAME`.

To measure the PC's speed, run one stage without `--plan` and with `--history off`, then move its output out of the
folders the hand-back reads (for example to `afk-work\pc-smoke\`).

### Results back

ASSUMED (not run over SSH): "Hand-back" and "Spool shipping" below hold, with `scp` of one archive and its sha256 in
place of the share.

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
