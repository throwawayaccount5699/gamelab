#!/usr/bin/env python3
"""Prove that Linux stayed up: one line each minute, and a report of the minutes, restarts and gaps.

    python3 scripts/heartbeat.py install             # a systemd user timer that beats each minute
    python3 scripts/heartbeat.py report --hours 24   # minutes present, restarts, gaps
    python3 scripts/heartbeat.py uninstall           # removes the timer; the record stays
    python3 scripts/heartbeat.py beat                # one line now (what the timer runs)

Why: under WSL the Linux side ends when Windows restarts, or when WSL shuts it down, and afterwards nothing in Linux
says for how long it was gone. A line is the time (seconds since 1970), the uptime, the kernel's boot id and a checksum.
The boot id is another one after every start, so a new one is a restart, whatever the clock says. The clock can be set;
the uptime cannot. Between two beats of one boot, a clock that moved by CLOCK_STEP seconds more or less than the uptime
was changed (or, when it moved ahead, the PC slept: the two look alike here, and the lost minutes are a gap).

The record is `$XDG_STATE_HOME/gamelab/heartbeat` (`~/.local/state/...`), or `--file`. It keeps the newest KEEP_LINES
lines, counted and not dated, so that a wrong clock cannot empty it. A line whose checksum is wrong is counted as damaged
and used for nothing.

`report` looks at the N hours before the current minute, told from now back by the uptime alone.
The uptime does not tell how long a sleep or a restart took: what may be older than the N hours because of that still
counts, and the report says that the counts are not certain.
Exit codes: 0 every minute is there, nothing restarted and the clock was not changed; 1 not so, or `install` is not
finished; 2 no record, or this machine cannot do it.

`install` names this checkout's script and this Python in the timer: after moving either, install again. A user timer
runs without a session only when lingering is on; `install` says so when it is off. Standard library only.
"""
import argparse
import getpass
import math
import os
import re
import subprocess
import sys
import time
import zlib
from pathlib import Path

BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
UPTIME = Path("/proc/uptime")
WHOLE_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
KEEP_LINES = 45_000  # 31 days
LINE_BYTES = 72  # a time of 13 digits, an uptime of up to 10, a boot id of 36, a checksum of 8, and what parts them
CLOCK_STEP = 1  # seconds
UNIT = "gamelab-heartbeat"


def default_file():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "gamelab" / "heartbeat"


def beat(file, now, uptime, boot):
    if not WHOLE_ID.fullmatch(boot):
        raise ValueError(f"not a boot id: {boot!r}")
    text = f"{now:.2f} {uptime:.2f} {boot}".encode("ascii")
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(file, "a+b") as f:
        size = f.seek(0, os.SEEK_END)
        cut = False
        if size:
            f.seek(size - 1)
            cut = f.read(1) != b"\n"  # a power loss cut the last line: do not write on behind it
        f.write(b"\n" * cut + text + b" %08x\n" % zlib.crc32(text))
        f.flush()
        os.fsync(f.fileno())
    if size > KEEP_LINES * LINE_BYTES * 1.05:  # not at every beat: the file is written anew about each second day
        trim(file)


def trim(file):
    lines = file.read_bytes().splitlines(keepends=True)[-KEEP_LINES:]
    new = file.with_name(file.name + ".new")
    with open(new, "wb") as f:
        f.writelines(lines)
        f.flush()
        os.fsync(f.fileno())
    os.replace(new, file)


def read(file):
    """([(time, uptime, boot id)] in the order written, damaged lines)."""
    beats, bad = [], 0
    for line in file.read_bytes().split(b"\n"):
        text, _, check = line.rpartition(b" ")
        if text and check == b"%08x" % zlib.crc32(text):
            now, uptime, boot = text.decode("ascii").split()
            beats.append((float(now), float(uptime), boot))
        elif line:
            bad += 1
    return beats, bad


def clock(minute):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(minute * 60))


def report(file, hours, now, uptime, boot):
    """`now`, `uptime` and `boot` are this moment's: it ends the row of beats without being one."""
    beats, bad = read(file) if file.is_file() else ([], 0)
    if not beats:
        print(f"no record at {file}" + (f" (damaged lines: {bad})" if bad else ""))
        return 2
    end = int(now) // 60  # the current minute is not over: it does not count
    start = end - hours * 60
    window = now - start * 60
    points = beats + [(now, uptime, boot)]

    # each step from a beat to the next: (a new boot, how far the clock was moved, the seconds that passed by the uptime
    # alone, the most that may have passed). The two differ over a sleep, a clock set ahead and the time Linux was off
    steps, offset = [], beats[0][0] - beats[0][1]
    for (t1, u1, b1), (t2, u2, b2) in zip(points, points[1:]):
        if b1 != b2:  # the uptime began anew: before the last beat of the boot before only if the clock is wrong
            moved, least = min(0, t2 - u2 - t1), u2
        else:  # against the offset at the last change, so that small steps add up
            moved, least = t2 - u2 - offset, u2 - u1
        if abs(moved) < CLOCK_STEP:
            moved = 0
        if moved or b1 != b2:
            offset = t2 - u2
        steps.append((b1 != b2, moved, least, math.inf if moved and b1 != b2 else max(t2 - t1, least)))
    ages, oldest = [0.0], [0.0]  # seconds before now, of each point: by the uptime, and at most
    for _, _, least, most in reversed(steps):
        ages.append(ages[-1] + least)
        oldest.append(oldest[-1] + most)
    ages.reverse()
    oldest.reverse()

    present = {int(t) // 60 for (t, _, _), age in zip(beats, ages) if age <= window} & set(range(start, end))
    gaps, changes, restarts, unsure = [], [], 0, None
    for n, (restarted, moved, least, _) in enumerate(steps):
        room = window - ages[n + 1]  # the seconds of the window before the later beat
        if room < 0:
            continue
        t1, t2 = points[n][0], points[n + 1][0]
        at = clock(int(t2) // 60)
        why = ("Linux was restarted" if restarted else "no beat since" if n == len(steps) - 1
               else "same boot: no timer, or asleep")
        restarts += restarted
        by_uptime = max(0, math.ceil(min(least, room) / 60 - 1.5))  # beats that the uptime had room for
        if moved:
            changes.append(f"  at {at} the clock went {'ahead' if moved > 0 else 'back'} by {abs(moved) / 60:.4g} min"
                           + (" (it was set, or the PC slept)" if moved > 0 else ""))
        # two beats that follow each other have nothing between them, whatever older beats say of the same clock times
        missing = [m for m in range(max(int(t1), int(t2 - room) - 60) // 60 + 1, int(t2) // 60)
                   if t2 - (m * 60 + 30) <= room]
        if moved < 0:
            if by_uptime:
                gaps.append(f"  before {at}, {by_uptime} min by the uptime: {why}")
        elif missing:
            if moved and by_uptime < len(missing):
                why = "the PC slept, or the clock was set ahead" + (
                    f" ({by_uptime} min of it by the uptime: no timer)" if by_uptime else "")
            gaps.append(f"  {clock(missing[0])} to {clock(missing[-1] + 1)}, {len(missing)} min: {why}")
        if (restarted or moved or missing) and oldest[n + 1] > window:
            unsure = n  # it counts, but may be older than the window
    if unsure is not None:  # because of the newest step after it whose length the uptime does not tell
        unsure = max((n for n, (_, _, least, most) in enumerate(steps) if n > unsure and most - least >= CLOCK_STEP),
                     default=None)  # none: only the hundredths of a second between reading the clock and the uptime

    print(f"minutes present: {len(present)} of {end - start} ({clock(start)} to {clock(end)})")
    print(f"restarts: {restarts}")
    print(f"gaps: {len(gaps)}", *gaps, sep="\n")
    print(f"clock changes: {len(changes)}", *changes, sep="\n")
    if unsure is not None:
        print(f"the counts before {clock(int(points[unsure + 1][0]) // 60)} are not certain: the uptime does not tell "
              "how long the PC slept or was off, or whether the clock was set")
    if bad:
        print(f"damaged lines: {bad}")
    if ages[0] <= window and int(beats[0][0]) // 60 > start:
        print(f"the record starts inside the window, at {clock(int(beats[0][0]) // 60)}")
    return 0 if len(present) == end - start and not (restarts or gaps or changes) else 1


def unit_files(args):
    """{name: text} of the service and its timer; `args` are the words before `beat`."""
    words = " ".join('"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'
                     for a in args)
    return {
        f"{UNIT}.service": f"[Unit]\nDescription=One line that Linux is up\n\n"
                           f"[Service]\nType=oneshot\nExecStart={words} beat\n",
        # second 30: a beat that comes a little early or late still falls into its own minute
        # AccuracySec: by default systemd may move a beat by up to a minute, so that one minute had two and the next none
        f"{UNIT}.timer": "[Unit]\nDescription=A heartbeat each minute\n\n"
                         "[Timer]\nOnCalendar=*-*-* *:*:30\nAccuracySec=1s\n\n[Install]\nWantedBy=timers.target\n"}


def units_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"


def systemctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True)


def install(file):
    units_dir().mkdir(parents=True, exist_ok=True)
    for name, text in unit_files([sys.executable, str(Path(__file__).resolve()), "--file", str(file)]).items():
        (units_dir() / name).write_text(text, encoding="utf-8")
    systemctl("daemon-reload")
    systemctl("enable", "--now", f"{UNIT}.timer")
    print(f"beats each minute into {file}")
    user = getpass.getuser()
    p = subprocess.run(["loginctl", "show-user", user, "--property=Linger", "--value"], capture_output=True, text=True)
    if p.stdout.strip() != "yes":
        print(f"not finished: the timer ends with your session. Run: sudo loginctl enable-linger {user}")
        return 1
    return 0


def uninstall():
    files = [units_dir() / name for name in unit_files([])]
    if not any(f.exists() for f in files):
        print("no timer installed")
        return 0
    systemctl("disable", "--now", f"{UNIT}.timer")
    for f in files:
        f.unlink(missing_ok=True)
    systemctl("daemon-reload")
    print("timer removed; the record stays")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Prove that Linux stayed up")
    ap.add_argument("--file", type=lambda p: Path(p).expanduser().absolute(), help="the record")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("beat", help="write one line")
    sub.add_parser("install", help="beat each minute through a systemd user timer")
    sub.add_parser("uninstall", help="remove the timer")
    rp = sub.add_parser("report", help="minutes present, restarts and gaps")
    rp.add_argument("--hours", type=int, default=24)
    args = ap.parse_args(argv)
    file = args.file or default_file()
    if args.cmd == "report" and args.hours < 1:
        ap.error("--hours must be 1 or more")
    try:
        if args.cmd in ("beat", "report"):
            boot = BOOT_ID.read_text(encoding="ascii").strip()
            now, uptime = time.time(), float(UPTIME.read_text(encoding="ascii").split()[0])
            if args.cmd == "report":
                return report(file, args.hours, now, uptime, boot)
            beat(file, now, uptime, boot)
            return 0
        return install(file) if args.cmd == "install" else uninstall()
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"heartbeat: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
