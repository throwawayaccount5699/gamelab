# Live testing on the Android emulator (LDPlayer)

LDPlayer 14 on the PC's Windows side runs the Android build of the game, and it is driven from Linux (WSL) over `adb` as root.
It lets us capture the maintainer's own play passively, for the catalog (PROTO) and for recorded battles (SIM). This page
holds the setup and the rules.

**The emulator is the exception.** Recorded captures come first, then our own read-only client; the emulator is for what
neither of them can answer.

**Offline mode is not available on LDPlayer**: its `iptables` cannot tell the game's packets from the rest
([below](#offline-mode-on-ldplayer)). Own-session mode is. No daily game login from the PC until the maintainer says so,
and every other login needs their yes each time.

LDPlayer replaced MuMuPlayer on a Mac, which is no longer used. `MEASURED` below is LDPlayer on the PC, 1 run each
unless said; what was measured on the Mac says so. `MEASURED (removed instance)` is a second instance of the same LDPlayer
version, with root on, that no longer exists.

## Rules for the emulator (on top of AGENTS.md, section 1)

There are two modes. A tool or session always says which one it is in.

| | **Offline mode** (not on LDPlayer) | **Own-session mode** |
|---|---|---|
| What the client talks to | only the offline server on the emulator's host (`10.0.2.2` / `adb reverse`), with every other address dropped for the game's UID | the official servers, as in normal play by the maintainer |
| What we do | anything: redirect, isolate, `adb shell input` taps, logcat, in-VM `tcpdump`, as many runs as needed | in-VM `tcpdump` and logcat, and adb input to the client (`tools.emu launch --online`, `tap`, `swipe`, `key`) to automate warm starts and test runs (maintainer decision 2026-12-01, SRV-8); AdbAutoPlayer commands, Arena included, inside a capture (`tools.capture_run`, maintainer decision 2026-12-02, SRV-15); adb taps that open a stage's records screen inside a capture (maintainer decision 2026-12-04, OPT-23); game routes on free attempts inside a capture (`tools.macro run`, maintainer decision 2026-12-22, ENV-4 part 3; see [Routes](#routes)) |
| Never | let a single packet reach the official servers (check the isolation rule before the first launch) | change what the client itself sends. Requests sent by our own tools to the official servers are allowed since 2026-12-06, built with the client's own code path (AGENTS.md, section 1; OPT-30) |

- Own-session captures rest on the maintainer's decision of 2026-12-01 (design.md, "Order of work", step 3): the
  maintainer's own session, kept in `WORK/captures/`, quoting only counts and flags.
- The app is never modified: no repackaging, no patched APK, no Frida or other injection, no pinning bypass. Only the
  emulator's network (`/etc/hosts`, `iptables`, `adb reverse`) and the files the app already reads change. If the
  client refuses to run offline without one of those, record it in LD-11 and stop. The maintainer decides.
- Data policy as for the IPA. Pulled APKs, hot-update packs, captures, logcat and screenshots stay in the game or
  work folder. Never post the device identifiers (IMEI, Android ID, the account ID or the app's installation ID).

## Setup

| What | Value | Evidence |
|---|---|---|
| Emulator | LDPlayer 14 on Windows, version v14.0.41.1. On v14.0.25.1 game 1.8.22 hung at its start in 8 of 8 starts; on v14.0.41.1 it started in 2 of 2, once to its main screen and once to its terms page | MEASURED (removed instance) |
| Instance | one: instance 0, `emulator-5554`. It is the maintainer's own. Its settings are the maintainer's: change none without their word. Root is on: after `connect`, `adb shell` is uid 0 | maintainer decisions 2026-12-31; MEASURED |
| Open and close | `ldplayer start\|stop 0`, a helper in the tools folder of the machine (`~/.local/gamelab-tools`, not in this repository). A Windows program started from WSL has no desktop, so it uses a one-time task on the Windows desktop. Do not close the emulator while the maintainer plays | MEASURED |
| adb | `ldplayer-adb`, a second helper there, around LDPlayer's Windows adb: `connect SERIAL` waits for the emulator and makes adb root where the instance has root on, `pull` translates the target path. Linux's own adb does not reach the emulator. `tools.emu` calls `connect` first in each command | MEASURED; READ IN CODE (`tools/emu.py` `connect`) |
| Which adb `tools.emu` takes | `GAMELAB_ADB`, else on Linux the adb of `scripts/setup_linux.sh`, else `adb` on PATH; an `adb.exe` of Windows only when `GAMELAB_ADB` names it. So on the PC both variables under [Start](#start) are needed | READ IN CODE (`tools/emu.py` `adb_path`) |
| Android | 14, abilist `x86_64,arm64-v8a,x86,...`: the game's ARM code runs through a translator (libhoudini). SELinux permissive. `/` is read-only, so `/etc/hosts` cannot be written | MEASURED (removed instance) |
| On-device tools | `tcpdump` 4.99.3, `iptables`/`ip6tables` 1.8.7 (legacy, without `-m owner`), `nc`. No `busybox`, no `monkey`. No `frida-server` (and none is to be installed, see rules) | MEASURED (removed instance) |
| Network | `wlan0` is `172.16.1.4/24`, its gateway `172.16.1.1`; `10.0.2.2` does not answer | MEASURED (removed instance) |
| Capture | `tcpdump -i wlan0` captured 5 packets on the one instance. On the removed one 12 seconds of `wlan0`, the copy to Linux and a screenshot worked. Captures use `-i wlan0` (link type 1), not `-i any`: that writes Linux SLL/SLL2 link types (113/276), which `tools.pcap_streams.ip_payload` does not read | MEASURED; the link types on the Mac |
| The game's UID | `dumpsys package` on Android 14 prints it as `appId=`, Android 12 as `userId=`; `tools.emu` reads both, only in the game's own block, which starts with `  Package [com.farlightgames.igame.gp] (...)`. `game_uid()` returned the right number | MEASURED; READ IN CODE (`parse_uid`) |
| Accounts (ENV-2) | `tools.accounts set NAME --serial SERIAL` gives an account its emulator, `HOST:PORT` or `emulator-N` (N even, 5554 to 5682); `tools.accounts list` shows which have one. With two or more registered serials and `GAMELAB_ADB_SERIAL` unset, every `tools.emu` command exits 2 asking for it; `status` prints `account: NAME` for the serial in use (`none registered for this serial` when it has none, and the serial is then used as given). `tools.capture_run` and `tools.autoplay` take the serial from the same variable (`tools.emu.SERIAL`), and the `tools.emu` commands `capture_run` starts inherit the environment, so set it once for the whole run. The offline server takes `--acct NAME` with `--replay`; two accounts in the replay folders and no `--acct` turns stage battles off, with the reason in the `stage battles: off (...)` line | READ IN CODE (`tools/emu.py` `serial_refusal`; `tools/accounts.py` `cmd_list`; `gamelab/accounts.py` `is_serial`) |
| Game | `com.farlightgames.igame.gp` 1.8.22 (versionCode 10899), base + 3 split APKs | MEASURED (`dumpsys package`, on the Mac) |
| Game folder copy | `afk-game/AFKJourney-1.8.22-android.apks`: an uncompressed zip of `base.apk`, `split_BinaryAssets.apk`, `split_UnityDataAssetPack.apk`, `split_config.arm64_v8a.apk` and their `SHA256SUMS`, pulled with `adb pull`. `tools.inventory` reads it as is | MEASURED (on the Mac) |
| Hot update on the device | `files/data/igame.pkg` (145,094,928 bytes, sha256 `fe21c638974f`) + `igame.pkg.bin` (`836f7f48a3f0`), patch 1463096. The shipped pack is 143,583,384 bytes. Copied to `WORK/android/hotupdate-1463096/` | MEASURED (LD-12, on the Mac) |

**Register the emulator for its account**, `tools.accounts set NAME --serial emulator-5554`: a [route](#routes) refuses to
start without it, and a tool that logs in by itself refuses while the game is open there: nothing logs in to an account while
the maintainer plays (maintainer decision 2026-12-31). That check asks through `GAMELAB_ADB`, so set it for those tools too.
It also refuses, with exit 14, when the emulator cannot be asked: `GAMELAB_ADB` unset or naming a program of Linux, no adb,
an adb server that does not start, or a device that is offline or unauthorized. That adb says "not found" does not prove that
the emulator is closed: adb says so too while the device's adbd restarts, and when it cannot reach LDPlayer at all. So the
check starts adb's server and then waits 10 seconds for a missing device. Only when it stayed away all that time and adb
still says "not found" does the tool print `client not checked` and go on (READ IN CODE, `tools/accounts.py` `client_state`,
`live_guard`).

Register LDPlayer as `emulator-N`, not as `HOST:PORT`: on Linux a `HOST:PORT` that does not answer is always refused, also when
the emulator is closed. The same holds for `emulator-5586` and above, because adb looks by itself only up to 5584.

**A script around the wrong adb still gets through.** The check sees that `GAMELAB_ADB` is Linux's own adb, not that a script
calls it: such a script says "not found" while the game is open, and the login goes on. Name only `ldplayer-adb`. A script of
your own should start adb with `exec`: else the check still ends at its time limit, but the waiting adb stays behind.

**Open:** whether AdbAutoPlayer, which talks to a local adb server, reaches LDPlayer is not known. Routes use it.

### Start

```sh
export GAMELAB_ADB=~/.local/gamelab-tools/ldplayer-adb GAMELAB_ADB_SERIAL=emulator-5554
~/.local/gamelab-tools/ldplayer start 0
.venv/bin/python -m tools.emu status
~/.local/gamelab-tools/ldplayer stop 0     # when done, and never while the maintainer plays
```

The other commands are listed at the top of `tools/emu.py`.

- **LDPlayer's advert.** At the start LDPlayer shows an advert of its own shop over the game. Close it with its X, then "Got
  it"; never "Top Up" (MEASURED).
- **The terms page.** The first start of a fresh install shows the game's terms. The maintainer decides on that: stop there
  and ask.
- **`adb shell input` in a piped script** swallows the script lines after it: give each call its own `</dev/null` (MEASURED).

### Root

Root is on (maintainer decision 2026-12-31). `connect` has to make adb root after each start of the emulator; `tools.emu` calls
it first in every command. Without root `capture start` exits 1 with tcpdump's reason, `status` calls the isolation
`unknown`, and `pull-pack` exits 1 (READ IN CODE, `tools/emu.py` `cmd_capture`, `iptables_readable`, `_device_pack`).

### Offline mode on LDPlayer

`iptables -m owner --uid-owner N` fails there with "Couldn't find match `owner'", for IPv4 and IPv6 (MEASURED, removed
instance, with root), so the rule that
holds the game back cannot be made. `redirect` would also need a writable `/etc/hosts` and `10.0.2.2`, and has neither.

The tools fail closed: nothing counts as isolated unless the rule for the game's UID is read back from the device in both
families (READ IN CODE, `tools/emu.py` `isolated`, `is_isolated`, `output_ok`; tested with a made-up device,
`tests/test_emu.py` `test_without_the_owner_match_offline_mode_refuses`).

| Command | What it does without the rule | Where |
|---|---|---|
| `tools.emu isolate on` | prints `off` and exits 1 | `cmd_isolate` |
| `tools.emu redirect on` | refuses before it changes anything | `cmd_redirect` |
| `tools.emu launch` without `--online` | refuses before the client starts | `cmd_launch` |
| `tools.autoplay` without `--online` | refuses | `tools/autoplay.py` `allowed` |

Do not try `isolate on` there: the attempt still adds its DNS rejects, for every app, and `launch --online` does not notice
them. `tools.emu isolate off` removes them (READ IN CODE, `isolate_commands`).

**What offline mode needs from an emulator**, as measured on the Mac (1 run each): `iptables` with `-m owner`, a writable
`/etc/hosts`, and a way to the host's loopback (there `10.0.2.2:<port>` reached the host's `127.0.0.1:<port>`, so the
offline server needed no `--lan`; `adb reverse tcp:P tcp:P` also connected). `su` could not switch to the game's UID, so
isolation is checked on a launch instead: rejected-packet counters and `/proc/net/tcp` (both shown by `status`).

## Routes

A route walks the client through a mode's screens with one command (ENV-4 part 3), in own-session mode. The only route
so far is `dream-hunt-replay`: one Dream Hunt attempt with the teams the client already shows; it places no hero. Built
and checked offline; it has not run on a device yet.

Order, with `GAMELAB_ADB_SERIAL` naming the account's emulator, which the maintainer has opened:

1. **Capture:** `python -m tools.emu capture start NAME`, before the client, so that the capture holds the login.
2. **Launch:** `python -m tools.emu launch --online`.
3. **Run:** `python -m tools.macro run dream-hunt-replay --acct NAME`. `--dry` prints the route and the guards and runs no
   adb command. The default, `--attempts 0`, walks to the Battle button and stops before it when a free attempt is left;
   with none left the run stops at Begin Hunt with 22 and has pressed the mode's card only. `--attempts N` (1 to 10)
   plays. `--want FILE` compares each formation sent with the file. `--config-dir DIR` names the AdbAutoPlayer settings
   folder of the account's device when the default folder names another one. Its navigation is a `tools.autoplay --online`
   run, which exits 2 when those settings can spend (`python -m tools.autoplay --check-settings`, ENV-10).
   It also takes its own look at the screen and exits 21 while a dialog's confirm button shows, 24 when it cannot look; the
   route then ends with 20. Neither check sees a command that spends without a setting, or a dialog that opens while the
   command runs ("Not covered" in [tools/autoplay.py](../tools/autoplay.py)). The likeliest gap is a `tools.autoplay`
   command with the client closed: a pass on the home screen proves nothing, because AdbAutoPlayer starts the game itself
   and presses a dialog the login brings up. Start the game with `AFKJStartGame` first, then run the command.
4. **Stop:** `python -m tools.emu capture stop NAME`, then `python -m tools.played` on the split capture.

Guards, all in the command:

- Before any input: the account's own device, the live lock, a running client with isolation off, a running capture whose
  login is the account's. A route never starts an emulator or the client.
- Before every tap, a screenshot taken after the capture was read and the free-attempt rule was asked, that shows the
  screen the step waits for and is at most 3 s old when the tap goes out; after it, a screen or a capture reply that was
  not there before the tap. A screen that changed while the rule was asked stops the run. It never sends a second
  tap for one step, never presses BACK and never restarts.
- The way to Battle Modes before the first step is AdbAutoPlayer's own navigation (`tools.autoplay nav`). Before it
  starts, one screenshot must show neither of the two buttons it presses in a dialog (screen `nav_confirm`), else the
  run stops with 21 and nothing was sent. While it runs it is AdbAutoPlayer's own loop: it presses BACK, exit buttons
  and the confirm button of a dialog, whatever the dialog asks (READ IN CODE,
  `third_party/adb_auto_player/games/afk_journey/navigation.py` 62-199). It never restarts the client: where that loop
  would, after 20 rounds with no overview or when the game is not running (`navigation.py` 69-78),
  `tools/autoplay_nav.py` refuses (`Nav.restart_game` raises `RestartRefused`, 63-64), the navigation ends with exit 3
  (87-89) and the route stops with 20 (READ IN CODE). Not covered: a dialog that opens while the navigation runs.
  ASSUMED: no dialog that spends opens by itself. So close a dialog and let a battle end before a run.
- On each field and before Battle, a team with a large power must show, in the same screenshot as the ring of
  that field's tab; after Next the next field's ring must show. That proves a team, not the wanted one. ASSUMED: the
  power shown belongs to the tab whose ring shows, within one look of the ring changing. ASSUMED: the ring's template
  matches in another week.
- Before Begin Hunt, and again before Battle, a panel reply newer than the last battle whose count, by the client's own
  rule, is at least 1. Begin Hunt needs it because the client offers to buy an attempt there when its count is 0, and
  the count it reads is the one the panel reply set (docs/sim/rules.md, "Dream Hunt attempts").
- In the route's own looks, a purchase or bundle screen stops the run wherever it shows; while the navigation runs
  nothing of ours looks. No purchase prompt was ever recorded, so only the quick purchase template is backed by a
  recorded screen.
- Every dialog that shows AdbAutoPlayer's confirm button (its template `dream_realm/buy`, on the whole screen) stops the
  run with 21, `forbidden: confirm_dialog`, in every look of the route. The route cannot read what a dialog asks: one
  offers to buy an attempt, and the Battle button can ask three questions (the last field's team is not full, another
  team is not full, no artifact) whose OK starts the battle. With "do not remind me" set for one of those three the
  client starts the battle without asking. The client has more than one dialog view. ASSUMED: the offer to buy
  shows the same button; it was never recorded.
- After such a stop the stop line names the screen and the screenshot. The route pressed nothing in the dialog, and the
  next run stops before its navigation while the dialog still shows.
- Time: without `--seconds` the budget is 300 s plus 300 s for each attempt asked (at least one): 600 s for 0 or 1, 3300 s
  for 10. A `--seconds` that is given is kept, and `--dry` and the log say when it is below that. ASSUMED: ten real
  attempts fit; in a test with a made-up client they do, with a result screen that takes 115 looks, one a second.
- SIGINT, SIGTERM and SIGHUP (a closed terminal) stop the run with 130 and stop the navigation child too. A stop after
  the Battle tap says `the attempt may have been used` (no battle reply seen yet) or `the attempt was used`. Known
  limit: two different signals within the instant in which the navigation child has just been started could leave that
  child running (`tools/srv_run.py` `signals_held`).

| Exit | Meaning |
|---|---|
| 0 | done, or stopped before the spending tap as asked |
| 2 | usage, a bad route, a serial or settings problem; no adb command was run |
| 13 | another account's login or battle is in the capture |
| 14 | the live lock is held |
| 20 | an expected screen or team was not seen, the screen changed before the tap, a `then` screen already shows before the tap, or the navigation failed |
| 21 | a purchase or bundle screen, or a confirm dialog (the route cannot read what it asks, and one of them offers to buy an attempt), in a look of the route; or a confirm dialog in the one look before the navigation |
| 22 | a data stop: no capture, no login, no panel reply, no free attempt (it stops before Begin Hunt) |
| 23 | a budget: the seconds (default 300 plus 300 for each attempt asked; a `--seconds` given is kept as it is), or the inputs the route can send for the attempts asked |
| 24 | the device or the template matcher, or the look before the input is too old (the limit is 3 s) |
| 25 | the formation sent differs from `--want` |
| 130 | stopped by SIGINT, SIGTERM or SIGHUP; after the Battle tap the stop line says `the attempt may have been used` or `the attempt was used` |

After any new template: `python -m tools.macro check dream-hunt-replay` (about 15 minutes for 227 screenshots, no device).

## A new script pack

At a patch the client downloads a new script pack, and with it the events ahead. This routine reads it for the calendar
(`tools.almanac`, SIM-20) and leaves the pack that the simulator plays as it is. Run it from the root of the checkout
with `GAMELAB_WORK_DIR` unset; in a temporary worktree write the work folder as an absolute path. `<patch>` is the number
in the folder name that step 1 prints.

1. `.venv/bin/python -m tools.emu pull-pack` copies the pack from the emulator, which the maintainer has opened, to
   `WORK/android/hotupdate-<patch>/`. It reads two files over adb and taps nothing. With two emulators registered, set
   `GAMELAB_ADB_SERIAL`. A `<patch>` that is decoded already is no new pack: stop here. It never writes over an older
   pack, and its exit code says what happened:

   | Exit | Meaning |
   |---|---|
   | 0 | the pack is in `hotupdate-<patch>/`; `already there` when the same bytes were |
   | 1 | adb failed, or there is no asset key to check the pack with; nothing kept |
   | 3 | `hotupdate-<patch>/` holds other bytes: the new pack is beside it, in `hotupdate-<patch>-<sha8>/` |
   | 4 | the device has no pack, is between two patches, or changed it during the copy: nothing kept, let the client finish its update and run it again. Or the index does not fit the pack or an entry does not decode: kept as `hotupdate-<patch>.rejected/` |

   `<patch>` is the highest `igame_patch_<n>.kv` on the device, where the markers of earlier patches stay, and the
   highest `FullFileHash.Android.<n>.*` must name the same one.
2. `.venv/bin/python -m tools.decode_pkg ../afk-work/android/hotupdate-<patch> --out ../afk-work/packscope/<patch>/igame`
   decodes it into a folder of its own. Never decode over `WORK/igame-hotupdate-*` or a folder of `WORK/packs/`: recorded
   battles are replayed on those.
3. `ln -sfn ../../keys ../afk-work/packscope/<patch>/keys`: with `--pack`, the request key is read from the pack's folder.
   Keep the `n`: without it a second run follows the link and writes into the real keys folder.
4. `.venv/bin/python -m tools.almanac diff ../afk-work-hotupdate ../afk-work/packscope/<patch>` prints what the new pack
   adds or moves, and how many days it looks ahead, counted from the time of step 2.
5. `.venv/bin/python -m tools.almanac forecast --acct NAME --pack ../afk-work/packscope/<patch>`, once per account, writes
   what is ahead to the ledger, while it is ahead. `list` takes the same `--pack`. Later
   `.venv/bin/python -m tools.almanac score --acct NAME --pack ../afk-work/packscope/<patch>` judges those forecasts: it
   must read the same pack as the forecast.

Whether stored battles carry over to the new pack is said by the commands of the row "A new script pack, decoded" in
[design.md](design.md#repeated-work-and-its-command-env-4); their FOLDER is `../afk-work/packscope/<patch>`. A pack moves to
`WORK/packs/` only when the simulator is to play it, which is the maintainer's decision.

## Not in scope

- The EXE build stays shelved.
- Anything that changes the app or its protection (see the rules above).
