# Live testing on the Android emulator (MuMuPlayer)

MuMuPlayer runs the Android build of the game, and it is driven over `adb` as root. This lets us
run the real client against our offline server and check how far it gets (SRV). It also lets us capture
the maintainer's own play passively, for the catalog (PROTO) and for recorded battles (SIM). This page holds the
setup and the rules.

## Rules for the emulator (on top of AGENTS.md, section 1)

There are two modes. A tool or session always says which one it is in.

| | **Offline mode** | **Own-session mode** |
|---|---|---|
| What the client talks to | only the offline server on the Mac (`10.0.2.2` / `adb reverse`), with every other address dropped for the game's UID | the official servers, as in normal play by the maintainer |
| What we do | anything: redirect, isolate, `adb shell input` taps, logcat, in-VM `tcpdump`, as many runs as needed | in-VM `tcpdump` and logcat, and adb input to the client (`tools.emu launch --online`, `tap`, `swipe`, `key`) to automate warm starts and test runs (maintainer decision 2026-12-01, SRV-8); AdbAutoPlayer commands, Arena included, inside a capture (`tools.capture_run`, maintainer decision 2026-12-02, SRV-15); adb taps that open a stage's records screen inside a capture (maintainer decision 2026-12-04, OPT-23) |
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
| Emulator | MuMuPlayer Pro for macOS, app version 1.4.11, at `~/Applications/MuMuPlayer.app` | MEASURED |
| Accounts (ENV-2) | `tools.accounts set NAME --serial HOST:PORT` gives an account its emulator. With two or more registered serials and `GAMELAB_ADB_SERIAL` unset, every `tools.emu` command exits 2 asking for it; `status` prints `account: NAME` for the serial in use (`none registered for this serial` when it has none, and the serial is then used as given). With fewer than two, VM 0 as before. `tools.capture_run` and `tools.autoplay` take the serial from the same variable (`tools.emu.SERIAL`), and the `tools.emu` commands `capture_run` starts inherit the environment, so set `GAMELAB_ADB_SERIAL` once for the whole run. The offline server takes `--acct NAME` with `--replay`; two accounts in the replay folders and no `--acct` turns stage battles off, with the reason in the `stage battles: off (...)` line | READ IN CODE (tools/emu.py `serial_refusal`) |
| VMs | each VM has its own adb port; `tools.accounts list` shows which accounts have a serial registered, not the port | MEASURED (`setting/vm.json`); READ IN CODE (tools/accounts.py `cmd_list`) |
| adb | the copy bundled with the emulator: `MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb` (1.0.41). `tools.emu` takes `GAMELAB_ADB`, else this copy in `~/Applications` or `/Applications`, else `adb` on PATH. `adb connect 127.0.0.1:16384` once the emulator is up | MEASURED |
| Android | 12, `arm64-v8a`, SELinux permissive, `adb shell` is already `uid=0`, `/system` mounted read-write | MEASURED |
| On-device tools | `tcpdump` 4.9.2, `iptables` (with `-m owner --uid-owner`), `ip`, `nc`, `busybox`. No `frida-server` (and none is to be installed, see rules) | MEASURED |
| Network | the VM is `10.0.2.15/24` and its gateway is `10.0.2.2`. **`10.0.2.2:<port>` reaches the Mac's `127.0.0.1:<port>`**, so the offline server needs no `--lan`. `adb reverse tcp:P tcp:P` also connects | MEASURED (1 run each, nc to a listener on the Mac) |
| Game | `com.farlightgames.igame.gp` 1.8.22 (versionCode 10899), installed from an `.xapk` as base + 3 split APKs | MEASURED (`dumpsys package`) |
| Game folder copy | `afk-game/AFKJourney-1.8.22-android.apks`: an uncompressed zip of `base.apk`, `split_BinaryAssets.apk`, `split_UnityDataAssetPack.apk`, `split_config.arm64_v8a.apk` and their `SHA256SUMS`, pulled with `adb pull`. `tools.inventory` reads it as is | MEASURED |
| Hot update on the device | `files/data/igame.pkg` (145,094,928 bytes, sha256 `fe21c638974f`) + `igame.pkg.bin` (`836f7f48a3f0`), patch 1463096. The shipped pack is 143,583,384 bytes. Copied to `WORK/android/hotupdate-1463096/` | MEASURED (LD-12) |

Start: `open -a ~/Applications/MuMuPlayer.app`, start VM 0 in the window if it does not autostart,
then poll `adb connect 127.0.0.1:16384` and `adb -s 127.0.0.1:16384 shell getprop sys.boot_completed` until it
prints `1` (about 10 s). In zsh, keep the adb path and `-s 127.0.0.1:16384` in a shell function, not a string
variable: zsh does not split variables into words.

The commands are listed at the top of `tools/emu.py` (`python -m tools.emu`). `su` cannot switch to the game's UID on
this emulator, so isolation is checked on a launch instead: rejected-packet counters and `/proc/net/tcp` (both shown by
`status`). Captures use `-i wlan0` (link type 1), not `-i any`: that writes Linux SLL/SLL2 link types (113/276), which
`tools.pcap_streams.ip_payload` does not read.

## Not in scope

- The EXE build stays shelved.
- Anything that changes the app or its protection (see the rules above).
