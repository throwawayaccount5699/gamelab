"""Drive the Android client with AdbAutoPlayer's AFK Journey automation (vendored in third_party/, MIT) (SRV-9).

    python -m tools.autoplay --list                    # the commands it offers
    python -m tools.autoplay <command> --online        # on the official servers (maintainer's own client)
    python -m tools.autoplay <command>                 # against the offline server: only while isolated
    python -m tools.autoplay nav <destination>         # one navigation route (battle_modes_screen, ...); isolated
    python -m tools.autoplay <command> --config-dir DIR   # settings from DIR (LD-15: one start per command)

Why: the emulator tests (SRV-3 to SRV-8) need the client walked through its screens: log in, close popups, open
Battle Modes, Arena, AFK Stages. AdbAutoPlayer (github.com/AdbAutoPlayer/AdbAutoPlayer, MIT, by yulesxoxo and
Vale) already does that with template matching and has the navigation and popup handling for every screen. It is
vendored unchanged in `third_party/adb_auto_player/` (see third_party/README.md). Its template images are crops of
the game's screen, so they live in the work folder, `WORK/adbautoplayer/games/afk_journey/templates/` (copied from
a local install of the app), with its settings in `WORK/adbautoplayer/config/` (ADB.toml, AFKJourney.toml).

Rules (maintainer decisions 2026-12-01 and 2026-12-02, docs/design.md): any AdbAutoPlayer command, Arena included,
may drive the maintainer's own client while it is online, so that captures (`tools.capture_run`) record the
official server's replies and battles. `--online` says the run is meant for the official servers and requires
isolation off; without it a command runs only while `tools.emu isolate` is on, where it exercises the offline server,
so a run never reaches the servers by accident. Nothing here sends messages of its own: the game client does, as
when played by hand. Isolation is checked on `tools.emu`'s device, so WORK's ADB.toml must name that same device with
no fallback to another (`target_mismatch`).

Interpreter: its dependencies (opencv, numpy, pydantic, adbutils, ...) are not in pyproject.toml. Set
GAMELAB_AUTOPLAY_PYTHON to a Python that has them; by default the one bundled with AdbAutoPlayer.app in
~/Applications, then /Applications, is used, which has them all (MEASURED: the vendored package
imports with it, Python 3.13.9).
"""
import argparse
import os
import subprocess
import sys
import tomllib
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import work_dir  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
BUNDLED_PYTHON = tuple(str(apps / "AdbAutoPlayer.app/Contents/Resources/bin/python3")
                       for apps in (Path.home() / "Applications", Path("/Applications")))


def interpreter():
    chosen = os.environ.get("GAMELAB_AUTOPLAY_PYTHON")
    for py in (chosen,) if chosen else BUNDLED_PYTHON:
        if Path(py).is_file():
            return py
    sys.exit("no Python with AdbAutoPlayer's dependencies: set GAMELAB_AUTOPLAY_PYTHON (docs in tools/autoplay.py)")


def command_line(py, command, resource_dir, config_dir, log_level="INFO"):
    """The argv that runs the vendored package's CLI with our work folder."""
    return [py, "-m", "adb_auto_player.main_cli", "--app-config-dir", str(config_dir),
            "--resource-dir", str(resource_dir), "--log-level", log_level, command]


def target_mismatch(adb_toml, serial, server_port=None, env=None):
    """None if AdbAutoPlayer's ADB.toml drives exactly `serial` (the device tools.emu checked), else why not.

    Why: the guard reads isolation through tools.emu, but the vendored CLI connects to the
    device its own ADB.toml names, and when that one is missing it looks for others (`auto_resolve_device`,
    wireless debugging, common ports; adb_client.py). A different target would get input with no isolation check.
    So the config must name the same serial on the local adb server, with both fallbacks off. Missing keys take the
    vendored defaults (adb_settings.py), which fail the check: fail closed.
    """
    try:
        with open(adb_toml, "rb") as f:
            cfg = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        return f"cannot read {adb_toml}: {e}"
    device, advanced = cfg.get("device", {}), cfg.get("advanced", {})
    wireless = cfg.get("wireless_debugging", {})
    port = server_port or int(os.environ.get("ANDROID_ADB_SERVER_PORT", "5037"))
    problems = []
    # adb prefers these over host and port (system/adb commandline.cpp), so tools.emu could check another server
    # than the one ADB.toml names. Refuse rather than work out the effective endpoint.
    for var in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS"):
        if (env if env is not None else os.environ).get(var):
            problems.append(f"{var} is set: unset it, so tools.emu and ADB.toml use the same local adb server")
    if device.get("id", "127.0.0.1:5555") != serial:
        problems.append(f"[device] id = {device.get('id', '127.0.0.1:5555')!r}, tools.emu checks {serial!r}")
    if advanced.get("auto_resolve_device", True):
        problems.append("[advanced] auto_resolve_device must be false (it would pick another device)")
    if wireless.get("enabled", False):
        problems.append("[wireless_debugging] enabled must be false (it would look for another device)")
    if advanced.get("adb_host", "127.0.0.1") not in ("127.0.0.1", "localhost"):
        problems.append(f"[advanced] adb_host = {advanced.get('adb_host')!r}, must be the local adb server")
    if int(advanced.get("adb_port", 5037)) != port:
        problems.append(f"[advanced] adb_port = {advanced.get('adb_port')}, the local adb server is on {port}")
    return f"{adb_toml} does not target the checked device: " + "; ".join(problems) if problems else None


def allowed(command, online, isolated):
    """None if the command may run now, else the reason it may not."""
    if online:
        if isolated:
            return "--online but isolation is on: `tools.emu redirect off` and `isolate off` first"
        return None
    if not isolated:
        return "isolation is off: `python -m tools.emu isolate on` first, or --online for the official servers"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", nargs="?")
    ap.add_argument("destination", nargs="?", help="for `nav`: where to go (tools/autoplay_nav.py DESTINATIONS)")
    ap.add_argument("--online", action="store_true", help="the client talks to the official servers (needs isolation off)")
    ap.add_argument("--list", action="store_true", help="list the commands")
    ap.add_argument("--config-dir", type=Path, help="settings folder (ADB.toml, AFKJourney.toml) instead of "
                    "WORK/adbautoplayer/config; templates still come from WORK/adbautoplayer")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)
    resource = work_dir("adbautoplayer")
    config = args.config_dir or resource / "config"
    if not (resource / "games" / "afk_journey" / "templates").is_dir() or not (config / "ADB.toml").is_file():
        sys.exit(f"no templates or config in {resource}: copy games/afk_journey/ and the app's ADB.toml and "
                 "AFKJourney.toml there (third_party/README.md)")
    env = {**os.environ, "PYTHONPATH": str(REPO / "third_party"), "PYTHONNOUSERSITE": "1"}
    py = interpreter()
    if args.list or not args.command:
        return subprocess.call(command_line(py, "--help", resource, config), env=env)
    from tools import emu
    emu.connect()
    reason = (target_mismatch(config / "ADB.toml", emu.SERIAL)
              or allowed(args.command, args.online, emu.isolated(emu.game_uid())))
    if reason:
        sys.exit(reason)
    if args.command == "nav":
        nav = [py, str(REPO / "tools" / "autoplay_nav.py"), str(resource), str(config), args.destination or ""]
        return subprocess.call(nav, env=env)
    return subprocess.call(command_line(py, args.command, resource, config, args.log_level), env=env)


if __name__ == "__main__":
    sys.exit(main())
