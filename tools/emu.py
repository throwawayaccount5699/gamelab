"""Drive the Android build in an Android emulator over adb: status, network isolation, capture, logs (SRV-2).

    python -m tools.emu status
    python -m tools.emu isolate on|off           # offline mode: the game's UID reaches only loopback and the Mac
    python -m tools.emu redirect on|off [--server-port 10000]  # gate + world-map -> the Mac; needs isolation
    python -m tools.emu launch [--online]        # cold start; without --online it refuses unless isolated
    python -m tools.emu tap X Y | swipe X1 Y1 X2 Y2 [MS] | key NAME   # adb input (screen pixels, keycodes)
    python -m tools.emu stop
    python -m tools.emu capture start|stop <name>  # passive tcpdump in the VM -> WORK/captures/android-<name>.pcap
    python -m tools.emu capture peek <name>      # the running capture so far -> WORK/captures/partial/streams/<name>/
    python -m tools.emu logcat <name>            # the game's log so far -> WORK/emu-logs/<name>.txt
    python -m tools.emu screenshot <name>        # -> WORK/emu-logs/<name>.png
    python -m tools.emu pull-pack                # the hot-update igame.pkg + .bin -> WORK/android/hotupdate-<patch>/

Why: the real client runs in an Android emulator with root adb, and live testing needs the same few adb steps again
and again (LD-11, LD-12, SRV-3, PROTO-5). The emulator is LDPlayer 14 on the PC (Android 14): `tcpdump -i wlan0`,
its pull and a screenshot work, but its `iptables` has no `owner` match, so `isolate on` ends with exit 1 and
`redirect on` and a `launch` without `--online` refuse (MEASURED, 1 run, for the match; READ IN CODE, `isolated`, for
the refusals). Offline mode was measured with the emulator before it, MuMuPlayer 1.4.11 on a Mac (1 run each):
`10.0.2.2:<port>` in the VM reached the host's `127.0.0.1:<port>`, and with the isolation below the launched client
made no outside connection and held `files/data/igame.pkg` open (LD-12). `wlan0` gives link type 1 (Ethernet), which
`tools.pcap_streams` reads. Setup and facts: docs/emulator.md.

Rules (AGENTS.md, section 1, and the maintainer's capture decision in docs/design.md):
- Offline mode = `isolate on`. The game's UID gets an iptables chain that lets through loopback and `10.0.2.2`
  (the Mac) and rejects everything else, IPv4 and IPv6, and DNS (53, 853) is rejected for every UID, so no
  packet reaches the official servers.
- Own-session mode (isolation off): passive capture and logs, and, by maintainer decision (2026-12-01, SRV-8),
  adb input to the maintainer's own client (`launch --online`, `tap`, `swipe`, `key`) to automate warm starts
  and test runs. The tool never sends, crafts or replays messages to the official servers.
- The app is never modified. Everything the tool writes goes to the work folder.

`capture peek` (ENV-4 part 3) reads a capture while it runs, so a route can check the login, the panel replies and
the battles before it taps: `tcpdump -U` writes each packet as it arrives (READ IN CODE, `cmd_capture`), and a
capture pulled mid-run decodes (MEASURED, 2 of 2 pulled captures: both end on a whole record and give
the login of the right account). It leaves the capture running and writes only under `captures/partial/`, never
`captures/streams/` or `captures/*.pcap`, which other tools read as "every capture".

Settings: GAMELAB_ADB (on the PC the `ldplayer-adb` helper of docs/emulator.md, because Linux's own adb does not reach
LDPlayer; default on Linux: the one scripts/setup_linux.sh installs, never an adb.exe of Windows; on a Mac: the adb
bundled with MuMuPlayer.app in ~/Applications, then /Applications; else `adb` on PATH),
GAMELAB_ADB_SERIAL (on the PC emulator-5554; default 127.0.0.1:16384, the Mac's VM 0),
GAMELAB_PACKAGE (default com.farlightgames.igame.gp).
"""
import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import work_dir  # noqa: E402
from tools import pcap_streams  # noqa: E402

if sys.platform.startswith("linux"):  # the folder of scripts/setup_linux.sh
    MUMU_ADBS = (str(Path(os.environ.get("GAMELAB_TOOLS_DIR") or Path.home() / ".local/gamelab-tools")
                     / "platform-tools/adb"),)
else:  # MuMuPlayer's bundled adb, where the app may be (scripts/setup_machine.sh links ~/Applications to the tools drive)
    MUMU_ADBS = tuple(str(apps / "MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb")
                      for apps in (Path.home() / "Applications", Path("/Applications")))
SERIAL = os.environ.get("GAMELAB_ADB_SERIAL", "127.0.0.1:16384")
PACKAGE = os.environ.get("GAMELAB_PACKAGE", "com.farlightgames.igame.gp")
HOST_GW = "10.0.2.2"  # the Mac's loopback as seen from the VM (MEASURED, 1 run)
CHAIN = "AFK_ISO"
DNS_PORTS = (53, 853)
CAPTURE_FILTER = "tcp and not port 5555 and not port 17408 and not port 18432"  # adbd, MuMu services (MEASURED)
DEVICE_PCAP = "/data/local/tmp/gamelab-capture.pcap"
DEVICE_PID = "/data/local/tmp/gamelab-capture.pid"
DEVICE_LOG = "/data/local/tmp/gamelab-capture.log"  # what tcpdump says, for a start that fails
PACK_FILES = ("igame.pkg", "igame.pkg.bin")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class NoCapture(Exception):
    """`peek`: no capture is running on the device, or its tcpdump is gone."""


class AdbRefused(SystemExit):
    """There is an adb or a setting for one, and it cannot be used: not the same as a machine without adb."""


def adb_path():
    """The adb to use, by the rules of the head of this file. Exits when there is none, with `AdbRefused` when
    GAMELAB_ADB names no program or the only adb is one of Windows."""
    named = os.environ.get("GAMELAB_ADB")
    if named:
        if not shutil.which(named):
            raise AdbRefused(f"GAMELAB_ADB names no program that can be run: {named}")
        return named
    for c in MUMU_ADBS:
        if Path(c).is_file():
            return c
    found = shutil.which("adb")
    if sys.platform.startswith("linux"):
        windows = found and Path(found).resolve().suffix.lower() == ".exe"
        if windows or not found:
            raise (AdbRefused if windows else SystemExit)(
                "no adb: run scripts/setup_linux.sh, or set GAMELAB_ADB (the only way to use an adb.exe of Windows)")
    if not found:
        sys.exit("no adb: set GAMELAB_ADB")
    return found


def adb(*args, check=True):
    """Run adb against the emulator; returns stdout as text."""
    r = subprocess.run([adb_path(), "-s", SERIAL, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"adb {' '.join(args)} failed: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.replace("\r\n", "\n")


def sh(command, check=False):
    return adb("shell", command, check=check)


def connect():
    subprocess.run([adb_path(), "connect", SERIAL], capture_output=True, text=True)
    if sh("getprop sys.boot_completed").strip() != "1":
        sys.exit(f"emulator at {SERIAL} not booted: open it first, or name the open one in GAMELAB_ADB_SERIAL")


# --- pure helpers (unit-tested) ---

def parse_uid(dumpsys):
    """The game's UID from the whole `dumpsys package` output: `userId=` (Android 12) or `appId=` (Android 14), read
    only inside the game's own `Package [...]` block. Isolation rests on it, so no other number may pass for it."""
    block = re.search(rf"^  Package \[{re.escape(PACKAGE)}\].*\n((?: {{4}}.*\n?)*)", dumpsys, re.M)
    m = block and re.search(r"^    (?:userId|appId)=(\d+)", block.group(1), re.M)
    return int(m.group(1)) if m else None


def parse_version(dumpsys):
    name = re.search(r"\bversionName=(\S+)", dumpsys)
    code = re.search(r"\bversionCode=(\d+)", dumpsys)
    return (name.group(1) if name else None, int(code.group(1)) if code else None)


def isolate_commands(uid, on):
    """Shell commands that turn offline-mode isolation for `uid` on or off. Idempotent both ways."""
    cmds = []
    for ipt, extra in (("iptables", [f"iptables -A {CHAIN} -d {HOST_GW} -j RETURN"]), ("ip6tables", [])):
        jump = f"OUTPUT -m owner --uid-owner {uid} -j {CHAIN}"
        dns = [f"OUTPUT -p {p} --dport {port} -j REJECT" for p in ("udp", "tcp") for port in DNS_PORTS]
        if on:
            cmds += [f"{ipt} -N {CHAIN} 2>/dev/null", f"{ipt} -F {CHAIN}",
                     f"{ipt} -A {CHAIN} -o lo -j RETURN", *[e.replace("iptables", ipt) for e in extra],
                     f"{ipt} -A {CHAIN} -p tcp -j REJECT --reject-with tcp-reset",
                     f"{ipt} -A {CHAIN} -j REJECT",
                     f"{ipt} -C {jump} 2>/dev/null || {ipt} -I {jump.replace('OUTPUT', 'OUTPUT 1', 1)}"]
            cmds += [f"{ipt} -C {r} 2>/dev/null || {ipt} -I {r.replace('OUTPUT', 'OUTPUT 1', 1)}" for r in dns]
        else:
            cmds += [f"while {ipt} -D {jump} 2>/dev/null; do :; done",
                     f"{ipt} -F {CHAIN} 2>/dev/null", f"{ipt} -X {CHAIN} 2>/dev/null"]
            cmds += [f"while {ipt} -D {r} 2>/dev/null; do :; done" for r in dns]
    return cmds


def output_ok(rules, uid):
    """`iptables -S OUTPUT`: the UID's jump and the DNS rejects come before every other rule."""
    ours = [f"-A OUTPUT -m owner --uid-owner {uid} -j {CHAIN}"]
    ours += [f"-A OUTPUT -p {p} -m {p} --dport {port} -j REJECT" for p in ("udp", "tcp") for port in DNS_PORTS]
    lines = [line for line in rules.splitlines() if line.startswith("-A OUTPUT ")]
    head = lines[:len(ours)]
    return all(any(line.startswith(want) for line in head) for want in ours)


TCP_RESET = f"-A {CHAIN} -p tcp -j REJECT --reject-with tcp-reset"


def chain_ok(rules, allowed):
    """`iptables -S AFK_ISO`: only the allowed RETURN rules (and LOG rules, and the TCP reset, which is itself a
    reject), ending in REJECT. TCP is reset rather than refused with ICMP: an ICMP error is only a soft error to
    an open TCP socket, so a client cut off mid-session kept retransmitting on its dead connection instead of
    opening a new one (MEASURED, 1 run, SRV-3)."""
    lines = [line for line in rules.splitlines() if line.startswith(f"-A {CHAIN} ")]
    if not lines or not lines[-1].startswith(f"-A {CHAIN} -j REJECT"):
        return False
    return all(line in allowed or " -j LOG" in line or line == TCP_RESET for line in lines[:-1])


V4_ALLOWED = (f"-A {CHAIN} -o lo -j RETURN", f"-A {CHAIN} -d {HOST_GW}/32 -j RETURN")
V6_ALLOWED = (f"-A {CHAIN} -o lo -j RETURN",)


def is_isolated(output_v4, output_v6, uid, chain_v4="", chain_v6=""):
    """True only if, in both families, the UID's jump and the DNS rejects lead OUTPUT and the chain lets through
    nothing but loopback (and, for IPv4, the Mac) before it rejects."""
    return (output_ok(output_v4, uid) and output_ok(output_v6, uid)
            and chain_ok(chain_v4, V4_ALLOWED) and chain_ok(chain_v6, V6_ALLOWED))


def reject_count(chain_listing):
    """Packets counted by the final REJECT of `iptables -L AFK_ISO -n -v -x`; None if absent."""
    for line in chain_listing.splitlines():
        parts = line.split()
        if len(parts) > 2 and parts[2] == "REJECT":
            return int(parts[0])
    return None


def outside_connections(proc_net_tcp, uid):
    """Remote addresses of the UID's TCP sockets in /proc/net/tcp that are neither listening nor local."""
    out = []
    for line in proc_net_tcp.splitlines()[1:]:
        f = line.split()
        if len(f) < 8 or f[7] != str(uid) or f[3] == "0A":
            continue
        ip_hex = f[2].split(":")[0].upper()
        if ip_hex == "00000000000000000000000001000000":  # ::1 (tcp6 words are little-endian)
            continue
        if len(ip_hex) == 32 and ip_hex.startswith("0000000000000000FFFF0000"):  # ::ffff:a.b.c.d
            ip_hex = ip_hex[24:]
        if len(ip_hex) == 8:
            ip = ".".join(str(int(ip_hex[i:i + 2], 16)) for i in (6, 4, 2, 0))
            if ip.startswith("127.") or ip == HOST_GW:
                continue
        out.append(f[2])
    return out


# --- commands ---

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def safe_name(name):
    """Output names become file names in the work folder: letters, digits, '.', '_', '-' only, no path."""
    if not NAME.fullmatch(name) or ".." in name:
        sys.exit(f"bad name {name!r}: use letters, digits, '.', '_' or '-' (no path)")
    return name


HOSTS = "/system/etc/hosts"
HOSTS_BACKUP = "/data/local/tmp/gamelab-hosts.orig"
HOSTS_TAG = "# gamelab-offline"


def redirect_targets(game_json):
    """(hostnames, ports) of the gate and world-map entries in Game.jsone (`host.gate`, `host.aoi`, "host:port").
    Hostnames go to /etc/hosts; every port gets a DNAT rule, which also covers the literal-IP entries."""
    names, ports = set(), set()
    for entry in game_json["host"]["gate"] + game_json["host"]["aoi"]:
        host, port = entry.rsplit(":", 1)
        ports.add(int(port))
        if not re.fullmatch(r"[\d.]+", host):
            names.add(host)
    return sorted(names), sorted(ports)


def redirect_commands(uid, names, ports, on, server_port=10000):
    """Shell commands that send the game's gate and world-map connections to the offline server on the Mac
    (10.0.2.2:server_port, whatever port the config names: one unprivileged server takes them all), or undo it."""
    dnat = [f"OUTPUT -p tcp --dport {p} -m owner --uid-owner {uid} -j DNAT --to-destination {HOST_GW}:{server_port}"
            for p in ports]
    if not on:  # every DNAT rule of the UID, whatever port it was installed with
        return [f"iptables -t nat -S OUTPUT | grep -- '--uid-owner {uid} -j DNAT' | sed 's/^-A //' | "
                f"while read -r r; do iptables -t nat -D $r; done",
                f"test -f {HOSTS_BACKUP} && cp {HOSTS_BACKUP} {HOSTS} && rm {HOSTS_BACKUP}; true"]
    lines = "\\n".join(f"{HOST_GW} {n}  {HOSTS_TAG}" for n in names)
    return ([f"iptables -t nat -C {r} 2>/dev/null || iptables -t nat -I {r.replace('OUTPUT', 'OUTPUT 1', 1)}"
             for r in dnat]
            + [f"test -f {HOSTS_BACKUP} || cp {HOSTS} {HOSTS_BACKUP}",
               f"grep -v '{HOSTS_TAG}' {HOSTS_BACKUP} > {HOSTS}",
               f"printf '{lines}\\n' >> {HOSTS}"])


def game_uid():
    uid = parse_uid(sh(f"dumpsys package {PACKAGE}"))
    if uid is None:
        sys.exit(f"{PACKAGE} is not installed on {SERIAL}")
    return uid


def isolated(uid):
    return is_isolated(sh("iptables -S OUTPUT"), sh("ip6tables -S OUTPUT"), uid,
                       sh(f"iptables -S {CHAIN} 2>/dev/null"), sh(f"ip6tables -S {CHAIN} 2>/dev/null"))


def iptables_readable():
    """A listing of OUTPUT always names the chain's policy. Without root there is none, and "not isolated" is a guess."""
    return all("-P OUTPUT " in sh(f"{ipt} -S OUTPUT") for ipt in ("iptables", "ip6tables"))


def account_of_serial(serial=None, settings=None):
    """The registered account whose serial is `serial` (default SERIAL), or None. `settings` as
    `gamelab.accounts.settings()`."""
    from gamelab import accounts
    try:
        settings = accounts.settings() if settings is None else settings
    except accounts.AccountError:
        return None
    return next((n for n, e in sorted(settings.items()) if e.get("serial") == (serial or SERIAL)), None)


def serial_refusal(settings=None, env=None):
    """The reason every command exits 2, or None: two or more registered accounts have a serial and
    GAMELAB_ADB_SERIAL is unset, so VM 0 would be a guess. Never raises, never exits (the import stays safe)."""
    from gamelab import accounts
    env = os.environ if env is None else env
    if env.get("GAMELAB_ADB_SERIAL"):
        return None
    try:
        settings = accounts.settings() if settings is None else settings
    except accounts.AccountError as e:
        return str(e)
    named = sorted(n for n, e in settings.items() if e.get("serial"))
    if len(named) < 2:
        return None
    return (f"{len(named)} accounts have an emulator serial ({', '.join(named)}) and GAMELAB_ADB_SERIAL is unset: "
            "set it to the serial of the emulator to use (python -m tools.accounts list)")


def _capture_state():
    """(pid of the live capture or None, the pid file's text). The pid goes into a shell string only when it is all
    digits; it is live when `/proc/<pid>/cmdline` on the device names tcpdump."""
    text = sh(f"cat {DEVICE_PID} 2>/dev/null").strip()
    if not re.fullmatch(r"[0-9]+", text):
        return None, text
    return (text if "tcpdump" in sh(f"cat /proc/{text}/cmdline 2>/dev/null") else None), text


def capture_pid():
    """The pid of the tcpdump that `capture start` left running, or None (no pid file, a pid file that is not a
    number, or a process that is gone or is another program)."""
    return _capture_state()[0]


def peek(name):
    """Pull the running capture as it is now and split it, without stopping it. Returns (stream folder, packets,
    connections). Raises NoCapture when no capture runs. The pcap and the streams are swapped in by rename, so a
    reader never sees a half-written peek, and a second peek leaves no stream file of the first."""
    safe_name(name)
    connect()
    pid, text = _capture_state()
    if pid is None:
        if re.fullmatch(r"[0-9]+", text):
            raise NoCapture(f"the capture's tcpdump (pid {text}) is gone: `capture stop {name}` collects what it wrote")
        raise NoCapture("no capture running")
    base = work_dir("captures") / "partial"
    base.mkdir(parents=True, exist_ok=True)
    part, dest = base / f".{name}.pcap.part", base / f"{name}.pcap"
    adb("pull", DEVICE_PCAP, str(part))
    os.replace(part, dest)
    data = dest.read_bytes()
    new, folder, old = (base / "streams" / n for n in (f".{name}.new", name, f".{name}.old"))
    for leftover in (new, old):  # of a peek that was interrupted
        shutil.rmtree(leftover, ignore_errors=True)
    new.mkdir(parents=True)
    if len(data) < 24:  # tcpdump has not written the file header yet
        packets, found = 0, {}
    else:
        found = pcap_streams.write_streams(data, new)
        packets = sum(1 for _ in pcap_streams.packets(data))
    if folder.exists():
        os.rename(folder, old)
    os.rename(new, folder)
    shutil.rmtree(old, ignore_errors=True)
    return folder, packets, len(found)


def screencap():
    """The PNG bytes of the device's screen (`adb exec-out screencap -p`)."""
    r = subprocess.run([adb_path(), "-s", SERIAL, "exec-out", "screencap", "-p"], capture_output=True)
    if not r.stdout.startswith(PNG_SIGNATURE):
        why = r.stderr.decode("utf-8", "replace").strip() or f"{len(r.stdout)} bytes that are not a PNG"
        sys.exit(f"adb exec-out screencap -p failed: {why}")
    return r.stdout


def cmd_status(_):
    connect()
    uid = game_uid()
    name, code = parse_version(sh(f"dumpsys package {PACKAGE} | grep -m2 -E 'versionName|versionCode'"))
    pid = sh(f"pidof {PACKAGE}").strip()
    print(f"account: {account_of_serial() or 'none registered for this serial'}")
    print(f"device {SERIAL}: Android {sh('getprop ro.build.version.release').strip()}, root: "
          f"{'yes' if 'uid=0' in sh('id') else 'no'}")
    print(f"game {PACKAGE} {name} ({code}), uid {uid}, running: {pid or 'no'}")
    isolation = "ON" if isolated(uid) else "off" if iptables_readable() else "unknown (iptables cannot be read: no root?)"
    print(f"isolation (offline mode): {isolation}; "
          f"rejected so far: {reject_count(sh(f'iptables -L {CHAIN} -n -v -x 2>/dev/null'))}")
    live, pid_text = _capture_state()
    print(f"capture running: {'yes' if live else 'no (stale pid file)' if pid_text else 'no'}")
    if pid:
        conns = outside_connections(sh("cat /proc/net/tcp /proc/net/tcp6"), uid)
        print(f"game TCP connections outside loopback and the Mac: {len(conns)}")
    return 0


def cmd_isolate(args):
    connect()
    uid = game_uid()
    if args.state == "off" and sh(f"pidof {PACKAGE}").strip():
        sys.exit("the game is running: `python -m tools.emu stop` first, so it cannot go online")
    if args.state == "off" and (sh(f"test -f {HOSTS_BACKUP} && echo y").strip()
                                or f"--uid-owner {uid} -j DNAT" in sh("iptables -t nat -S OUTPUT")):
        sys.exit("redirect is on: `python -m tools.emu redirect off` first")
    sh("; ".join(isolate_commands(uid, args.state == "on")))
    state = isolated(uid)
    print(f"isolation for uid {uid}: {'ON' if state else 'off'}")
    return 0 if state == (args.state == "on") else 1


def cmd_redirect(args):
    import json
    connect()
    uid = game_uid()
    if args.state == "on" and not isolated(uid):
        sys.exit("isolation is off: run `python -m tools.emu isolate on` first (offline mode only)")
    config = work_dir("igame") / "jsone" / "Game.json"
    if not config.is_file():
        sys.exit(f"no {config}: run tools.decode_pkg first (the hosts come from the game's own config)")
    with open(config, encoding="utf-8") as f:
        names, ports = redirect_targets(json.load(f))
    sh("; ".join(redirect_commands(uid, names, ports, args.state == "on", args.server_port)))
    tagged = sh(f"grep -c '{HOSTS_TAG}' {HOSTS}").strip() or "0"
    rules = sh("iptables -t nat -S OUTPUT").count(f"--uid-owner {uid} -j DNAT")
    if args.state == "off":
        print(f"redirect off: {tagged} host entries and {rules} DNAT rules left for uid {uid}")
        return 0 if tagged == "0" and rules == 0 else 1
    print(f"redirect on: {tagged} host names -> {HOST_GW}; ports {ports} of uid {uid} -> "
          f"{HOST_GW}:{args.server_port} ({rules} DNAT rules). "
          f"Run `python -m gamelab.server.offline --port {args.server_port}`.")
    return 0


def cmd_launch(args):
    connect()
    uid = game_uid()
    if args.online:
        if isolated(uid) or sh(f"test -f {HOSTS_BACKUP} && echo y").strip() \
                or f"--uid-owner {uid} -j DNAT" in sh("iptables -t nat -S OUTPUT"):
            sys.exit("--online needs isolation and redirect off (`redirect off`, then `isolate off`), or the client "
                     "would reach only loopback and the offline server")
    elif not isolated(uid):
        sys.exit("isolation is off: `isolate on` first, or `launch --online` to start it against the official "
                 "servers (a warm start; maintainer decision 2026-12-01)")
    sh(f"am force-stop {PACKAGE}")  # always a cold start: a running client would only bring itself to the front
    activity = sh(f"cmd package resolve-activity --brief {PACKAGE}").strip().splitlines()[-1]
    print(sh(f"am start -n {activity}").strip())
    return 0


def input_args(cmd, values):
    """`adb shell input ...` arguments for tap/swipe/key, checked so nothing but numbers or a keycode name passes."""
    if cmd == "key":
        if len(values) != 1 or not re.fullmatch(r"[A-Z0-9_]{1,40}", values[0].upper()):
            raise ValueError("key takes one keycode name, e.g. BACK")
        return ["keyevent", "KEYCODE_" + values[0].upper().removeprefix("KEYCODE_")]
    want = {"tap": (2,), "swipe": (4, 5)}[cmd]
    if len(values) not in want or not all(re.fullmatch(r"\d{1,5}", v) for v in values):
        raise ValueError(f"{cmd} takes {' or '.join(map(str, want))} whole numbers")
    return [cmd, *values]


def cmd_input(args):
    connect()
    try:
        argv = input_args(args.cmd, args.values)
    except ValueError as e:
        sys.exit(str(e))
    adb("shell", "input", *argv)
    print(f"input {' '.join(argv)}")
    return 0


def cmd_stop(_):
    connect()
    sh(f"am force-stop {PACKAGE}")
    print("stopped" if not sh(f"pidof {PACKAGE}").strip() else "still running")
    return 0


def cmd_capture(args):
    if args.action == "peek":
        try:
            folder, packets, connections = peek(args.name)
        except NoCapture as e:
            print(e, file=sys.stderr)
            return 1
        print(f"peek {args.name}: {packets} packets, {connections} connections -> {folder}")
        return 0
    safe_name(args.name)
    connect()
    if args.action == "start":
        if sh(f"cat {DEVICE_PID} 2>/dev/null").strip():
            sys.exit("a capture is already running: `capture stop <name>` first")
        sh(f"rm -f {DEVICE_PCAP}; (setsid nohup tcpdump -i wlan0 -s 0 -U -w {DEVICE_PCAP} '{CAPTURE_FILTER}' >/dev/null 2>{DEVICE_LOG} & "
           f"echo $! > {DEVICE_PID})")
        time.sleep(1)
        pid = capture_pid()
        if pid is None:
            why = sh(f"cat {DEVICE_LOG} 2>/dev/null").strip() or "it said nothing"
            # it may run all the same, when only the reading of its /proc entry failed
            sh(f"kill $(cat {DEVICE_PID}) 2>/dev/null; rm -f {DEVICE_PID} {DEVICE_PCAP} {DEVICE_LOG}")
            sys.exit(f"no capture: tcpdump was not found running: {why}")
        print(f"capturing on wlan0 (pid {pid})")
        return 0
    pid, text = _capture_state()
    if not text:
        sys.exit("no capture running")
    sh(f"kill -INT {pid}; sleep 1; rm -f {DEVICE_PID}" if pid else f"rm -f {DEVICE_PID}")  # stale: only collect
    dest = work_dir("captures") / f"android-{safe_name(args.name)}.pcap"
    dest.parent.mkdir(parents=True, exist_ok=True)
    adb("pull", DEVICE_PCAP, str(dest))
    sh(f"rm -f {DEVICE_PCAP} {DEVICE_LOG}")
    print(f"-> {dest} ({dest.stat().st_size} bytes); split with `python -m tools.pcap_streams {dest}`")
    return 0


def cmd_logcat(args):
    connect()
    pid = sh(f"pidof {PACKAGE}").strip().split()
    text = adb("logcat", "-d", *(["--pid", pid[0]] if pid else []))
    dest = work_dir("emu-logs") / f"{safe_name(args.name)}.txt"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"-> {dest} ({len(text.splitlines())} lines{'' if pid else ', all processes: the game is not running'})")
    return 0


def cmd_screenshot(args):
    connect()
    dest = work_dir("emu-logs") / f"{safe_name(args.name)}.png"
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = screencap()
    dest.write_bytes(data)
    print(f"-> {dest} ({len(data)} bytes)")
    return 0


class PackRefused(Exception):
    """`pull-pack`: what the device holds cannot be named, or changed while it was copied (exit 4)."""


def pack_patch(names):
    """The patch the device's pack belongs to, from the names in the app's `files/`: the highest
    `igame_patch_<n>.kv`. The markers of earlier patches stay on the device (MEASURED, 1 patch), so the first one
    listed can be an old one. The client writes `FullFileHash.<platform>.<n>.*` for the patch it goes to (READ IN
    CODE, `App.luae`), so the highest of those must name the same patch."""
    def highest(pattern):
        return max((int(m.group(1)) for n in names if (m := re.fullmatch(pattern, n))), default=None)
    marker, hashed = highest(r"igame_patch_([0-9]+)\.kv"), highest(r"FullFileHash\.Android\.([0-9]+)\..+")
    if marker is None:
        raise PackRefused("no igame_patch_<n>.kv on the device: it has no hot-update pack")
    if hashed != marker:
        raise PackRefused(f"the device is between two patches: the highest igame_patch is {marker}, the highest "
                          f"FullFileHash is {hashed or 'missing'}. Let the client finish its update, then run this again")
    return marker


def _device_pack():
    """(patch, the size and mtime lines of the two pack files) as the device has them now."""
    patch = pack_patch(sh(f"ls /data/data/{PACKAGE}/files/", check=True).split())
    paths = " ".join(f"/data/data/{PACKAGE}/files/data/{name}" for name in PACK_FILES)
    return patch, sh(f"stat -c '%s %Y' {paths}", check=True).split("\n")


def pack_problem(folder, key):
    """Why the pair in `folder` is not a whole pack, or None: the index must tile the pack and every entry decode,
    the check of `tools.decode_pkg`. Writes nothing."""
    from gamelab import pkg
    from tools import decode_pkg
    broken = (ValueError, OverflowError, MemoryError, struct.error)  # PkgError is a ValueError; the rest: torn headers
    index, blob, _ = decode_pkg.read_inputs(folder)
    try:
        _, entries = pkg.read_index(index)
    except broken as e:
        return f"the index does not read: {e}"
    if not entries or decode_pkg.tiling_gaps(entries, len(blob)):
        return f"the index ({len(entries)} entries) does not tile the pack ({len(blob)} bytes)"
    for name, offset, size in entries:
        try:
            pkg.decode(blob[offset:offset + size], key)
        except broken as e:
            return f"entry {name} does not decode: {e}"
    return None


def _pack_digests(folder):
    return [hashlib.sha256((folder / n).read_bytes()).hexdigest() if (folder / n).is_file() else None
            for n in PACK_FILES]


def keep_pack(part, name, suffix=""):
    """Give the pulled folder `part` its name beside it: `<name><suffix>`, or `<name>-<sha8><suffix>` when that one
    holds other bytes (sha8: of the two files' digests). An empty folder is filled; a folder with content is never
    written to. Returns (folder, True when it was there already with these bytes)."""
    digests = _pack_digests(part)
    sha8 = hashlib.sha256("".join(digests).encode()).hexdigest()[:8]
    for dest in (part.with_name(name + suffix), part.with_name(f"{name}-{sha8}{suffix}")):
        if dest.is_dir() and not any(dest.iterdir()):
            dest.rmdir()
        if not dest.exists():
            os.rename(part, dest)
            return dest, False
        if _pack_digests(dest) == digests:
            return dest, True
    sys.exit(f"{dest} exists and holds other bytes: move it away, then run this again")


def cmd_pull_pack(_):
    """Exit 0: the pack is in `hotupdate-<n>/`. 1: adb failed or no key. 3: that folder holds other bytes, so the
    pack is beside it. 4: the device is between two patches, or the pair is not a whole pack."""
    from tools import decode_pkg
    key = decode_pkg.read_key()  # before the pull: without it the pair cannot be checked
    connect()
    part = None
    try:
        before = _device_pack()
        name = f"hotupdate-{before[0]}"
        part = work_dir("android") / f"{name}.part-{os.getpid()}"
        part.mkdir(parents=True, exist_ok=True)
        for f in PACK_FILES:
            adb("pull", f"/data/data/{PACKAGE}/files/data/{f}", str(part / f))
        if _device_pack() != before:
            raise PackRefused("the pack changed on the device during the pull: nothing kept, run this again")
        problem = pack_problem(part, key)
        if problem:
            dest, _ = keep_pack(part, name, ".rejected")
            raise PackRefused(f"{problem}; kept as {dest}")
        dest, there = keep_pack(part, name)
    except PackRefused as e:
        print(f"pull-pack: {e}", file=sys.stderr)
        return 4
    finally:
        if part is not None:
            shutil.rmtree(part, ignore_errors=True)
    beside = dest.name != name
    if beside:
        print(f"{dest.with_name(name)} holds other bytes and is left as it is")
    # a second pack of one patch gets a decode folder of its own too: the first one's may be in use
    print(f"{'already there' if there else '->'} {dest}; decode with `python -m tools.decode_pkg {dest} "
          f"--out <WORK>/packscope/{dest.name.removeprefix('hotupdate-')}/igame`")
    return 3 if beside else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    p = sub.add_parser("isolate")
    p.add_argument("state", choices=("on", "off"))
    p.set_defaults(fn=cmd_isolate)
    p = sub.add_parser("redirect")
    p.add_argument("state", choices=("on", "off"))
    p.add_argument("--server-port", type=int, default=10000, help="the offline server's port on the Mac")
    p.set_defaults(fn=cmd_redirect)
    p = sub.add_parser("launch")
    p.add_argument("--online", action="store_true", help="start against the official servers (warm start)")
    p.set_defaults(fn=cmd_launch)
    for name in ("tap", "swipe", "key"):
        p = sub.add_parser(name)
        p.add_argument("values", nargs="+")
        p.set_defaults(fn=cmd_input, cmd=name)
    sub.add_parser("stop").set_defaults(fn=cmd_stop)
    p = sub.add_parser("capture")
    p.add_argument("action", choices=("start", "stop", "peek"))
    p.add_argument("name", nargs="?", default="session")
    p.set_defaults(fn=cmd_capture)
    for name, fn in (("logcat", cmd_logcat), ("screenshot", cmd_screenshot)):
        p = sub.add_parser(name)
        p.add_argument("name")
        p.set_defaults(fn=fn)
    sub.add_parser("pull-pack").set_defaults(fn=cmd_pull_pack)
    args = ap.parse_args(argv)
    why = serial_refusal()
    if why:
        print(f"emu: {why}", file=sys.stderr)
        return 2
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
