"""One emulator test cycle against the offline server, start to cleanup, and what the client reached (SRV-11).

    python -m tools.srv_run [--routes battle_modes_screen afk_stages_screen] [--no-replay]
    python -m tools.srv_run --cold [--startup-file FILE]

Why: AGENTS.md section 6 asks every server change to report how far the client gets. On the emulator that takes a
dozen steps (SRV-3 to SRV-9): run the offline server, warm start the client online, isolate it and redirect it to
the server, walk it through some screens, read the server log, and undo it all. Done by hand, a step is easily
forgotten, and a forgotten cleanup leaves the client offline or redirected. This runs the steps in order and
always cleans up.

Steps:
1. `gamelab.server.offline --refuse-unhandled` on loopback, with `--replay` over every capture folder in
   `WORK/captures/streams/` (the store keeps only the official server's replies; SRV-8), logging to
   `WORK/srv-runs/<time>/`.
2. Warm start (maintainer decision 2026-12-01, docs/design.md): `tools.autoplay AFKJStartGame --online`, then one
   tap on the title screen's "Tap to begin" (ASSUMED position for the 1080x1920 portrait screen), then a wait.
3. `tools.emu isolate on`, `tools.emu redirect on`.
4. `tools.autoplay nav <route>` for each route, then `tools.autoplay <name>` for each `--command`, with a
   screenshot after each.
5. Cleanup, whatever happened: `tools.emu stop`, `redirect off`, `isolate off`, server stopped. A kill signal
   (SIGTERM, SIGHUP, SIGINT) becomes a normal exit so the cleanup still runs: Python skips `finally` on a signal it
   does not handle, and a first run killed mid-route left the client isolated and redirected (MEASURED). Each route
   has a time limit (`--route-timeout`), so one that never arrives does not stop the cycle.
Then it prints the server log's counts (`summary`).

`--cold` (SRV-3) starts the client cold instead, with no online start: the server gets `--startup-file` (default
`WORK/mystical/mystical.codee`), then `tools.emu stop`, `isolate on`, `redirect on`, `tools.emu launch`, a wait, a
screenshot, one tap, a wait, a screenshot and the logcat. Routes run only if `--routes` is given. The cleanup is the
warm cycle's. It prints the three count lines (startup file requests, gate requests, last message exchanged) and
exits 0 only if the startup file was served at least once and every given route was reached.
A request in the counts is a log line with a parsed message: `http <METHOD> <target> -> ...` for the startup file
(only targets whose path before the first `?` ends with `.codee`, answered = status 200; a bad head has no method
and is not counted; other HTTP requests get their own count) and one gate line per request ID (answered = by a
handler or from a capture; unhandled, refused, failed, no-reply, unsigned-reply and undecodable ones are requests
that went unanswered). The server's stdout and stderr go to `server-output.txt` in the run folder; a server that
exited before the cleanup makes the run exit 1. A listener already on the port ends the run with exit 2 before any
emulator command.
"""
import argparse
import contextlib
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import work_dir  # noqa: E402
from gamelab.server import startup  # noqa: E402

TAP_TO_BEGIN = (540, 1580)  # ASSUMED: the title screen's "Tap to begin your journey", 1080x1920 portrait
DEFAULT_ROUTES = ("battle_modes_screen", "afk_stages_screen")


HEARTBEAT = "11/11"
# One gate line per request that reached a handler or failed to: answered (by a handler or from a capture) or not
# (refused, handler failed or returned nothing, reply sent unsigned, unhandled, frame undecodable).
GATE_LINE = re.compile(r"session \d+: (?:(\d+/\d+) (?:answered from a capture|answered by a handler|refused:|"
                       r"handler failed:|handler returned no reply|reply sent unsigned)|UNHANDLED (\d+/\d+)|"
                       r"(undecodable) gate frame)")
HTTP_LINE = re.compile(r"session \d+: http [A-Z]+ (\S+) -> (\d+ \(|closed \(no startup file\)|client reset)")


def summary(log_text):
    """Counts from an offline server log: sessions, world-map sessions, requests answered from captures, unhandled,
    refused, and failed handlers, each with the request IDs involved; startup-file requests and gate requests."""
    gate_ids = [a or b or c for a, b, c in GATE_LINE.findall(log_text)]
    not_heartbeat = [i for i in gate_ids if i != HEARTBEAT]
    # the redirect sends all of the client's port-80 traffic here: only `.codee` targets are startup file requests
    http_all = HTTP_LINE.findall(log_text)
    http = [status.startswith("200 ") for target, status in http_all if target.split("?", 1)[0].endswith(".codee")]
    def ids(pattern):
        return sorted(set(re.findall(pattern, log_text)))
    counts = {
        "sessions": len(re.findall(r"^\[[\d:]+\] session \d+ connected", log_text, re.M)),
        "world_map_sessions": log_text.count("world-map (aoi) channel"),
        "from_captures": len(re.findall(r"\d+/\d+ answered from a capture", log_text)),
        "unhandled": len(re.findall(r": UNHANDLED \d+/\d+", log_text)),
        "refused": len(re.findall(r"\d+/\d+ refused:", log_text)),
        "handler_failed": len(re.findall(r"\d+/\d+ handler failed:", log_text)),
        "no_reply": len(re.findall(r"\d+/\d+ handler returned no reply", log_text)),
        "unsigned": len(re.findall(r"\d+/\d+ reply sent unsigned", log_text)),
        "undecodable": len(re.findall(r"undecodable gate frame", log_text)),
        "stage_started": len(re.findall(r"stage battle \d+ started", log_text)),
        "stage_accepted": len(re.findall(r"stage battle \d+ ended: accepted", log_text)),
        "stage_refused": len(re.findall(r"stage battle \d+ ended: refused", log_text)),
        "unhandled_ids": ids(r": UNHANDLED (\d+/\d+)"),
        "from_capture_ids": ids(r"(\d+/\d+) answered from a capture"),
    }
    counts["from_handlers"] = len(re.findall(r"\d+/\d+ answered by a handler", log_text))
    counts["http_requests"] = len(http)
    counts["http_served"] = sum(http)
    counts["http_other"] = len(http_all) - len(http)
    counts["requests"] = len(gate_ids)
    counts["answered"] = counts["from_handlers"] + counts["from_captures"]
    counts["last_request"] = gate_ids[-1] if gate_ids else None
    counts["last_request_not_heartbeat"] = not_heartbeat[-1] if not_heartbeat else None
    return counts


def count_lines(counts):
    """The three lines SRV-3 reports, from `summary`."""
    last, other = counts["last_request"] or "none", counts["last_request_not_heartbeat"] or "none"
    lines = [f"startup file requests: answered {counts['http_served']} of {counts['http_requests']}",
             f"gate requests: answered {counts['answered']} of {counts['requests']} sent",
             f"last message exchanged: {last} (other than heartbeat: {other})"]
    if counts["http_other"]:
        lines.append(f"other http requests (not the startup file): {counts['http_other']}")
    return lines


def port_in_use(port):
    """True if something already accepts connections on loopback `port`."""
    import socket
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True


def wait_for_port(server, port, timeout=60, step=0.5, output=None):
    """Wait until the offline server accepts a connection on loopback `port` (it binds after the stage battle engine
    is warmed, about 3 s). Exits with a message when the server process ends first or `timeout` seconds pass."""
    import socket
    waited = 0.0
    while True:
        if server.poll() is not None:
            where = f"; its output is in {output}" if output else ""
            sys.exit(f"the offline server exited ({server.returncode}) while starting{where}")
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return
        except OSError:
            pass
        if waited >= timeout:
            sys.exit(f"the offline server did not listen on port {port} within {timeout} s")
        time.sleep(step)
        waited += step


def launch_server(args, output_path):
    """Start `python -u <args>` with stdout and stderr in `output_path`. Unbuffered: a block-buffered child writes
    to a file only when its buffer fills or it exits cleanly, so a killed server left the file empty."""
    with open(output_path, "w", encoding="utf-8", newline="\n") as f:  # the child keeps its own copy
        return subprocess.Popen([sys.executable, "-u", *args], stdout=f, stderr=subprocess.STDOUT)


@contextlib.contextmanager
def signals_held():
    """A signal with a Python handler that comes in the block reaches that handler right after the block. `py` starts
    its child in one: a handler that raises while `subprocess.Popen` has started the child and not returned it yet
    would leave the child running with nobody who knows its pid (seen once in the tests, ENV-4 part 3).

    shortcut: the handlers are put back one after the other. A signal that lands in that loop, just after its own
    handler is back, runs it there; a handler that sets every signal to SIG_IGN before it raises (`tools.macro.signals_stop`)
    then has the signals still to come put back to itself (MEASURED, 1 run: SIGTERM ignored, SIGINT and
    SIGHUP handled again). A second, different signal could then interrupt the cleanup of `py` before its `killpg`, and
    the navigation child could stay alive (READ IN CODE). It takes two different signals, the first within the loop."""
    held = []
    try:
        with contextlib.ExitStack() as handlers:
            if threading.current_thread() is threading.main_thread():   # the one thread handlers are set and run in
                for sig in signal.valid_signals():
                    handler = signal.getsignal(sig)
                    if callable(handler):   # an ignored or default signal stays as it is, for the child too
                        handlers.callback(signal.signal, sig, handler)
                        signal.signal(sig, lambda signum, _frame: held.append(signum))
            yield
    finally:
        for signum in held:
            signal.raise_signal(signum)


def py(*args, timeout=None):
    """Run one of our modules with this interpreter; returns its exit code, or None if it ran out of time.
    Each run gets its own process group, and a run that times out, or whose wait is interrupted (a signal turned into
    SystemExit by `exit_on_signal`), is killed with all its children: `tools.autoplay` starts AdbAutoPlayer, which
    would otherwise keep tapping into the next step or after the cleanup."""
    proc = None
    try:
        with signals_held():
            proc = subprocess.Popen([sys.executable, "-m", *args], start_new_session=True)
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    finally:
        if proc is not None and proc.returncode is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()


def command_name(value):
    if value.startswith("-"):
        raise argparse.ArgumentTypeError(f"{value!r} starts with '-': give a tools.autoplay command name")
    return value


def exit_on_signal(signum, _frame):
    raise SystemExit(f"stopped by signal {signum}; cleaning up")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--routes", nargs="+", default=None, help="tools.autoplay nav destinations "
                    f"(default {' '.join(DEFAULT_ROUTES)}; none with --cold)")
    ap.add_argument("--command", action="append", default=[], type=command_name, metavar="NAME",
                    help="tools.autoplay command to run after the routes (repeatable)")
    ap.add_argument("--port", type=int, default=10000)
    ap.add_argument("--no-replay", action="store_true", help="answer only from handlers")
    ap.add_argument("--login-wait", type=int, default=45, help="seconds from launch to the title screen")
    ap.add_argument("--begin-wait", type=int, default=40, help="seconds from the tap to the world")
    ap.add_argument("--cold", action="store_true", help="cold start against the offline server (SRV-3), no online start")
    ap.add_argument("--startup-file", metavar="FILE", help="with --cold: the file served over HTTP "
                    "(default WORK/mystical/mystical.codee)")
    ap.add_argument("--route-timeout", type=int, default=180, help="seconds before a route counts as not reached")
    args = ap.parse_args(argv)
    if args.cold:
        startup_file = Path(args.startup_file) if args.startup_file else work_dir("mystical") / "mystical.codee"
        try:  # the server's own checks, before any emulator command (gamelab.server.startup.load_startup)
            startup.load_startup(startup_file)
        except (OSError, ValueError) as e:
            print(f"--cold cannot serve the startup file: {e}", file=sys.stderr)
            sys.exit(2)
    if port_in_use(args.port):  # else the cycle would isolate the client and point it at some other process
        print(f"port {args.port} on 127.0.0.1 is already in use: stop what listens there or pass --port",
              file=sys.stderr)
        sys.exit(2)
    routes = args.routes if args.routes is not None else ([] if args.cold else list(DEFAULT_ROUTES))

    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, exit_on_signal)
    run_dir = work_dir("srv-runs") / time.strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["-m", "gamelab.server.offline", "--port", str(args.port), "--refuse-unhandled",
           "--log-dir", str(run_dir)]
    if args.cold:
        cmd += ["--startup-file", str(startup_file)]
    streams = work_dir("captures") / "streams"
    if not args.no_replay and streams.is_dir():
        folders = sorted(str(p) for p in streams.iterdir() if p.is_dir())
        if folders:
            cmd += ["--replay", *folders]
    server = launch_server(cmd, run_dir / "server-output.txt")
    reached = []
    exited = None
    try:
        wait_for_port(server, args.port, output=run_dir / "server-output.txt")
        if args.cold:
            if py("tools.emu", "stop") or py("tools.emu", "isolate", "on") \
                    or py("tools.emu", "redirect", "on", "--server-port", str(args.port)) \
                    or py("tools.emu", "launch"):
                sys.exit("could not stop, isolate, redirect and launch the client")
            time.sleep(args.login_wait)
            py("tools.emu", "screenshot", "srv-run-cold-title")
            py("tools.emu", "tap", *map(str, TAP_TO_BEGIN))
            time.sleep(args.begin_wait)
            py("tools.emu", "screenshot", "srv-run-cold-world")
            py("tools.emu", "logcat", "srv-run-cold")
        else:
            if py("tools.autoplay", "AFKJStartGame", "--online"):
                sys.exit("the warm start failed (tools.autoplay AFKJStartGame --online)")
            time.sleep(args.login_wait)
            py("tools.emu", "tap", *map(str, TAP_TO_BEGIN))
            time.sleep(args.begin_wait)
            if py("tools.emu", "isolate", "on") or py("tools.emu", "redirect", "on", "--server-port", str(args.port)):
                sys.exit("could not isolate and redirect the client")
        for route in routes:
            ok = py("tools.autoplay", "nav", route, timeout=args.route_timeout) == 0
            py("tools.emu", "screenshot", f"srv-run-{route}")
            reached.append((f"route {route}", ok))
        for name in args.command:
            ok = py("tools.autoplay", name, timeout=args.route_timeout) == 0
            py("tools.emu", "screenshot", f"srv-run-{name}")
            reached.append((f"command {name}", ok))
    finally:
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):  # finish the cleanup even if signalled again
            signal.signal(sig, signal.SIG_IGN)
        py("tools.emu", "stop", timeout=60)
        py("tools.emu", "redirect", "off", timeout=60)
        py("tools.emu", "isolate", "off", timeout=60)
        exited = server.poll()  # not None: it ended before this cleanup, on its own
        server.terminate()
        server.wait(10)
    logs = sorted(run_dir.glob("*.log"))
    counts = summary(logs[-1].read_text(encoding="utf-8")) if logs else {}
    print(f"run folder: {run_dir}")
    for label, ok in reached:
        print(f"  {label}: {'reached' if ok else 'NOT reached'}")
    for key, value in counts.items():
        print(f"  {key}: {value}")
    if args.cold:
        for line in count_lines(counts or summary("")):
            print(line)
    if exited is not None:
        print(f"the offline server exited by itself ({exited}) before the cleanup; its output is in "
              f"{run_dir / 'server-output.txt'}")
        return 1
    if args.cold:
        return 0 if counts.get("http_served", 0) >= 1 and all(ok for _, ok in reached) else 1
    return 0 if reached and all(ok for _, ok in reached) else 1


if __name__ == "__main__":
    sys.exit(main())
