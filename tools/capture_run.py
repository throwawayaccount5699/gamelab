"""Record what AdbAutoPlayer's commands make the client exchange with the official servers (SRV-15).

    python -m tools.capture_run <name> <command> [<command> ...] [--timeout 900] [--config-dir DIR]
    python -m tools.capture_run my-capture AFKJStartGame AssistDailies Arena

Why: the offline server answers what no handler covers from the maintainer's own captures (SRV-8), and the
simulator is checked against the battles in them (SIM-2). One capture that visited the homestead made the homestead
open offline (SRV-14). AdbAutoPlayer already walks the client through every mode, so running its commands while a
capture records fills the replay store and the battle set without hand play. Maintainer decision 2026-12-02
(docs/design.md): any of its commands, Arena included, may drive the maintainer's own client online for this.

Steps: `tools.emu capture start <name>`, then `tools.autoplay <command> --online` for each command in order (each
with a time limit, then a screenshot), then, whatever happened, `capture stop`, `tools.pcap_streams` on the capture,
and a report: the request IDs the replay store gains, and the gate streams to give `tools.replay_battles`. The
capture, streams and screenshots stay in WORK (game traffic, never committed). Nothing here sends messages of its
own: the client does, driven by taps.

A command may also be `sleep:N` (N whole seconds, 1 to 900: a wait inside the capture) or `tap:X,Y` (one tap, run
through `tools.emu tap`), so a run can space starts apart (LD-15). `nav:<destination>` runs `tools.autoplay nav
<destination> --online` (a destination of `tools/autoplay_nav.py`). `abandon:X,Y` taps once (5 s limit), waits 2 s and force-stops
the app (`tools.emu stop`, then `pidof` through adb: a client still running ends the run with exit 1, the capture still
stopped; it prints `abandon: stop confirmed N.N s after tap (upper bound on tap-to-force-stop)`) with no screenshot between: the server gets the start and no end, which is all it gets after
a defeat; it must directly follow `nav:season_afk_prepare` (the formation screen, LD-15). Every step's syntax and the config folder are checked before the capture starts (autoplay command names are not).
`--config-dir DIR` is passed to every `tools.autoplay` call: a settings folder outside the repository.

Spending (ENV-10): AdbAutoPlayer is started only through `tools.autoplay ... --online` here (command and `nav:` steps),
which refuses with exit 2 when a setting can spend, with 21 when a dialog's confirm button shows on the screen before the
step and with 24 when it cannot look; the run then ends at that step, with the capture stopped. Check the settings first
with `python -m tools.autoplay --check-settings [--config-dir DIR]`. What neither check sees: the docstring of
`tools/autoplay.py`, "Not covered".
"""
import argparse
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import work_dir  # noqa: E402
from tools.srv_run import exit_on_signal, py  # noqa: E402


def parse_step(command):
    """('sleep', (N,)), ('tap', (X, Y)), ('abandon', (X, Y)), ('nav', (destination,)) or ('autoplay', command);
    ValueError says what is wrong with the step."""
    kind, sep, value = command.partition(":")
    if not sep:
        return "autoplay", command
    if kind == "sleep":
        if not re.fullmatch(r"\d{1,4}", value) or not 1 <= int(value) <= 900:
            raise ValueError(f"{command!r}: sleep takes whole seconds, 1 to 900")
        return "sleep", (int(value),)
    if kind in ("tap", "abandon"):
        parts = value.split(",")
        if len(parts) != 2 or not all(re.fullmatch(r"\d{1,4}", p) for p in parts):
            raise ValueError(f"{command!r}: {kind} takes X,Y, two whole numbers 0 to 9999")
        return kind, tuple(int(p) for p in parts)
    if kind == "nav":
        from tools.autoplay_nav import DESTINATIONS
        if value not in DESTINATIONS:
            raise ValueError(f"{command!r}: nav takes one of {', '.join(DESTINATIONS)}")
        return "nav", (value,)
    raise ValueError(f"{command!r}: unknown step kind {kind!r} (only sleep:N, tap:X,Y, nav:DEST and abandon:X,Y)")


def config_problem(config_dir):
    """None if `config_dir` is a usable AdbAutoPlayer settings folder, else why not."""
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    from tools import autoplay, emu
    path = Path(config_dir)
    if not path.is_dir():
        return f"--config-dir {path} is not a folder"
    for name in ("ADB.toml", "AFKJourney.toml"):
        if not (path / name).is_file():
            return f"--config-dir {path} has no {name}"
    try:
        ensure_outside_repo(path)
    except InsideRepoError as e:
        return str(e)
    return autoplay.target_mismatch(path / "ADB.toml", emu.SERIAL)


SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
TAP_TIMEOUT = 5  # seconds for the abandon tap: a win can come 7 s after the start (LD-15)


CHECK_TIMEOUT = 10  # seconds for each adb call of `client_running`


def client_running():
    """True unless the game's process is known to be gone. Fails closed: `adb get-state` must print `device`, then
    `pidof` through adb gives exit 0 with a pid (running) or exit 1 with no output (gone); anything else (no device,
    another exit status, output with exit 1, a timeout of `CHECK_TIMEOUT` seconds, a missing adb) counts as running.
    `tools.emu`'s `sh` cannot tell: it ignores adb's exit status and returns empty output for an unreachable device."""
    from tools import emu

    def adb(*args):
        return subprocess.run([emu.adb_path(), "-s", emu.SERIAL, *args], capture_output=True, text=True,
                              timeout=CHECK_TIMEOUT)
    try:
        state = adb("get-state")
        if state.returncode != 0 or state.stdout.strip() != "device":
            return True
        pid = adb("shell", f"pidof {emu.PACKAGE}")
        return not (pid.returncode == 1 and not pid.stdout.strip())
    except (Exception, SystemExit):  # includes subprocess.TimeoutExpired
        return True


def stop_client():
    """Force-stop the client and confirm it is gone: (exit code of `tools.emu stop` or None, still running). A signal
    during the stop is recorded, not acted on (it would kill the child before `am force-stop` went out:
    `tools.srv_run.py` kills a child whose wait is interrupted); once the handlers are back, the run ends with the
    exit it uses for a signal. `tools.emu stop` returns 0 even when it prints "still running", so the check is made
    here."""
    got = []
    old = {sig: signal.signal(sig, lambda signum, _frame: got.append(signum)) for sig in SIGNALS}
    try:
        code = py("tools.emu", "stop", timeout=60)
        result = code, client_running()
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
    if got:
        exit_on_signal(got[0], None)
    return result


def gate_ids(stream_dirs, key):
    """The replay store's request IDs over the given tools.pcap_streams folders."""
    from gamelab.server import replay
    return set(replay.load(stream_dirs, key))


def gate_dn_streams(stream_dir, key):
    """The downstream files of the gate connections in one streams folder (the ones tools.replay_battles reads)."""
    from gamelab.framing import Framing
    from gamelab.server import codec
    out = []
    for up in sorted(Path(stream_dir).glob("*_up.bin")):
        try:  # the same test as gamelab.server.replay.load: a gate connection carries a conn request
            ids = [codec.decode_request(body, key)["id"] for _, body in Framing("len:u32be").feed(up.read_bytes())]
        except ValueError:
            continue  # another protocol (world map, HTTP, TLS)
        if any(i.startswith("11/") for i in ids):
            out.append(up.with_name(up.name.replace("_up.bin", "_dn.bin")))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", help="capture name: WORK/captures/android-<name>.pcap")
    ap.add_argument("commands", nargs="+", help="AdbAutoPlayer commands (`python -m tools.autoplay --list`)")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per command before it is stopped")
    ap.add_argument("--config-dir", help="AdbAutoPlayer settings folder for every command (outside the repository)")
    args = ap.parse_args(argv)
    steps = []
    for command in args.commands:
        try:
            steps.append((command, *parse_step(command)))
        except ValueError as e:
            sys.exit(f"step {len(steps) + 1}: {e}")
        if steps[-1][1] == "abandon" and (len(steps) < 2 or steps[-2][1:] != ("nav", ("season_afk_prepare",))):
            sys.exit(f"step {len(steps)}: {command!r} must directly follow nav:season_afk_prepare")
    if args.config_dir is not None and not args.config_dir.strip():
        sys.exit("--config-dir is empty: give a settings folder or leave the option out")
    if args.config_dir is not None and (problem := config_problem(args.config_dir)):
        sys.exit(problem)
    extra = ["--config-dir", args.config_dir] if args.config_dir is not None else []
    pcap = work_dir("captures") / f"android-{args.name}.pcap"
    streams_root = work_dir("captures") / "streams"
    mine = streams_root / pcap.stem
    if pcap.exists() or mine.exists():  # pcap_streams adds to a folder: old streams would count as new
        sys.exit(f"{pcap.name} or its streams folder already exists: pick another name")
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, exit_on_signal)
    if py("tools.emu", "capture", "start", args.name):
        sys.exit("could not start the capture (one already running? `tools.emu capture stop <name>`)")
    results = []
    try:
        for n, (command, kind, value) in enumerate(steps, 1):
            if kind == "sleep":
                time.sleep(value[0])
                how = f"slept {value[0]}s"
            elif kind == "abandon":
                code, tapped = None, None
                try:
                    code = py("tools.emu", "tap", *map(str, value), timeout=TAP_TIMEOUT)
                    tapped = time.monotonic()
                    if code == 0:
                        time.sleep(2)
                finally:  # the stop runs even when the tap failed or a signal came: the start must not finish
                    stop, running = stop_client()
                    gap = time.monotonic() - tapped if tapped is not None else None
                if gap is not None:
                    print(f"abandon: stop confirmed {gap:.1f} s after tap (upper bound on tap-to-force-stop)")
                bad = code if code != 0 else stop  # the tap's result first, else the stop's
                how = ("timed out" if bad is None else f"exit {bad}") if bad != 0 else "exit 0"
                if running:
                    how = "client still running after the stop"
            elif kind == "nav":
                code = py("tools.autoplay", "nav", value[0], "--online", *extra, timeout=args.timeout)
                how = "timed out" if code is None else f"exit {code}"
            elif kind == "tap":
                code = py("tools.emu", "tap", *map(str, value), timeout=60)
                how = "timed out" if code is None else f"exit {code}"
            else:
                code = py("tools.autoplay", command, "--online", *extra, timeout=args.timeout)
                how = "timed out" if code is None else f"exit {code}"
            label = re.sub(r"[^A-Za-z0-9_-]+", "-", command)
            py("tools.emu", "screenshot", f"capture-{args.name}-{n:02d}-{label}")
            results.append((command, how))
            if how != "exit 0" and not how.startswith("slept"):
                break  # a failed or timed-out step: no taps, sleeps or commands after it
    finally:
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, signal.SIG_IGN)
        py("tools.emu", "capture", "stop", args.name, timeout=120)
    subprocess.run([sys.executable, "-m", "tools.pcap_streams", str(pcap)], check=True,
                   stdout=subprocess.DEVNULL)
    from gamelab.server import codec
    key = codec.request_key()
    others = [p for p in sorted(streams_root.iterdir()) if p.is_dir() and p != mine]
    before, after = gate_ids(others, key), gate_ids([*others, mine], key)
    for command, how in results:
        print(f"  {command}: {how}")
    print(f"replay store: {len(before)} -> {len(after)} request IDs; new: {' '.join(sorted(after - before)) or 'none'}")
    dn = gate_dn_streams(mine, key)
    if dn:
        print("battles: python -m tools.replay_battles " + " ".join(str(p) for p in dn))
    return 0 if all(how == "exit 0" or how.startswith("slept") for _, how in results) else 1


if __name__ == "__main__":
    sys.exit(main())
