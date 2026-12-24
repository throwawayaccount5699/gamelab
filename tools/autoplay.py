"""Drive the Android client with AdbAutoPlayer's AFK Journey automation (vendored in third_party/, MIT) (SRV-9).

    python -m tools.autoplay --list                    # the commands it offers
    python -m tools.autoplay <command> --online        # on the official servers (maintainer's own client)
    python -m tools.autoplay <command>                 # against the offline server: only while isolated
    python -m tools.autoplay nav <destination>         # one navigation route (battle_modes_screen, ...); isolated
    python -m tools.autoplay <command> --config-dir DIR   # settings from DIR (LD-15: one start per command)
    python -m tools.autoplay --check-settings [--config-dir DIR]   # can these settings spend? no device needed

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

Spending (ENV-10): a script never buys, hires or spends (maintainer decision 2026-12-19), but AdbAutoPlayer does when
its settings say so. `SPENDS` lists every key of its settings model that buys, spends or pulls, with the line that
reads it; `--check-settings` prints those that are set and `settings that can spend: N of M keys` (exit 0 when N is 0,
1 when not, 2 when the file cannot be judged). Every `--online` command runs the same check before any adb command of
`tools.autoplay` (its caller may already have started a capture) and refuses with exit 2 unless N is 0; an offline
command prints the line and runs. It fails closed: a missing file, a key
of the model or of the file that is not classified, and a value the model would not take all refuse. The value of a
key that is absent is the model's default, and "Mystical House" and "Buy Discount Affinity" default to true (READ IN
CODE, settings.py 297, 316). One bad value anywhere makes AdbAutoPlayer drop the whole file and use those defaults
(READ IN CODE, models/pydantic/toml_settings.py 28-39), so every key's type is checked, not only the spending ones.

The look (ENV-10, maintainer decision 2026-12-24): after the settings and the device checks, and before AdbAutoPlayer
starts, every `--online` command takes one screenshot and looks for a dialog's confirm button: the two templates that
navigation presses and the one the fallback of `_click_confirm_on_popup` adds (`confirm_text`, base.py 561-564), on the
whole screen. It uses `tools.macro`'s matcher, screenshot reader and threshold. MEASURED (1 run, the recorded
screenshots in WORK): it shows on all 22 recorded dialogs and on none of the other shots; only `navigation/confirm` ever
matched, the two text templates have no recorded hit. A look costs 1.0 to 1.5 s (MEASURED, 3 shots) plus the screenshot,
so the second one after `tools.macro`'s own is accepted. Exit codes, as in `tools.macro run`: 21 when a button shows
(the line names the template; nothing is pressed, close the dialog by hand), 24 when the look cannot be made (no
screenshot, another size than 1080x1920, a matcher error, an unusable template). AFKJStartGame is looked at too, but a
screen of another size does not refuse it: that is not the game's screen (the emulator's home screen may be
landscape: ASSUMED), and the command only starts the client and taps nothing (READ IN CODE,
mixins/start_afk_journey.py 11-23, device/adb/adb_controller.py 291-314). Offline commands do not look. Not tried on a
device.
What the look does not see:
- A dialog that opens while the command runs. The likeliest case is a closed client: a pass on the home screen proves
  nothing, because AdbAutoPlayer then starts the game itself (READ IN CODE, game/_lifecycle_mixin.py 30-32) and presses
  a dialog the login brings up. So start the game with AFKJStartGame first, then run the command.
- Another display. The look reads the default one (a plain `screencap`); AdbAutoPlayer may use another on some emulator
  images (READ IN CODE, device/adb/adb_controller.py 230-280). `tools.macro`'s look has the same limit.

Not covered (ENV-10): the check reads settings, not the command: a command that spends with no setting is not refused.
N = 0 does not mean that a run cannot spend. Known cases (READ IN CODE, under games/afk_journey/):
- Navigation presses Confirm on any popup it meets (navigation.py 145-148, 192-199), and so does
  `_click_confirm_on_popup` (base.py 551-569), also on one AdbAutoPlayer marks `ignore=True`, such as "Confirm to use
  Diamonds?" (popup_message_handler.py 113-117): an ignored popup counts as not handled, and the fallback taps the
  button. The look refuses a dialog that shows before the command; one that opens while it runs is pressed.
- The start of a battle confirms whatever popups are left after its spend check (base.py 542-548), so also a spend
  prompt that the two templates of line 534 miss.
- Sunlit and Frostfire Showdown use event tokens and confirm a prompt the source calls "consumables"
  (mixins/sunlit_showdown.py 77, 97; mixins/frostfire_showdown.py 159, 179). Whether that is spending is ASSUMED
  either way.
- RunQuests presses Confirm after a skip and after an outfit change (mixins/quests.py 358, 461-463).
- Ravaged Realm taps Skip and confirms (mixins/ravaged_realm.py 90-93).
- Arcane Labyrinth buys up to 2 items at a time in the shop of its run (mixins/arcane_labyrinth.py 541-593).
- Homestead crafting uses Stamina (mixins/homestead_helper.py 142-144) and, ASSUMED, materials; its settings only
  limit it.

Interpreter: its dependencies (opencv, numpy, pydantic, adbutils, ...) are not in pyproject.toml. Set
GAMELAB_AUTOPLAY_PYTHON to a Python that has them; by default the one bundled with AdbAutoPlayer.app in
~/Applications, then /Applications, is used, which has them all (MEASURED: the vendored package
imports with it, Python 3.13.9).
"""
import argparse
import ast
import os
import struct
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir  # noqa: E402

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


AAP = REPO / "third_party" / "adb_auto_player"
MODEL_FILES = ("games/afk_journey/settings.py", "games/afk_journey/heroes.py",
               "models/pydantic/my_custom_routine_settings.py")
ROUTINES = ("Custom Routine 1", "Custom Routine 2", "Custom Routine 3")
# (section, key) -> the line under third_party/adb_auto_player/games/afk_journey/ that acts on it.
SPENDS = {
    ("AFK Stages", "Spend Gold"): "base.py:500",  # also the value for every mode without a section (base.py:117)
    ("Dura's Trials", "Spend Gold"): "base.py:500",
    ("Legend Trial", "Spend Gold"): "base.py:500",
    ("Union Campaign", "spend_gold"): "base.py:500",  # no alias: the file can still set it by the field's name
    ("Ravaged Realm", "Spend Gold"): "mixins/ravaged_realm.py:155",
    ("Dream Realm", "Spend Gold"): "mixins/dream_realm.py:60",
    ("Dailies", "Mystical House"): "mixins/dailies.py:59",
    ("Dailies", "Single Pull"): "mixins/dailies.py:306",
    ("Dailies", "Buy Discount Affinity"): "mixins/dailies.py:207",
    ("Dailies", "Buy All Affinity"): "mixins/dailies.py:208",
    ("Dailies", "Buy Temporal Essences"): "mixins/dailies.py:261",
    ("Dailies", "Essence Buy Count"): "mixins/dailies.py:262",  # at least 1, read only with the key above on
    **{(routine, "Task List"): "custom_routine/my_custom_routine.py:39" for routine in ROUTINES},
}
_BATTLE = ("Attempts", "Formations", "Suggested Formations", "Start with current Formation", "Skip Manual Formations",
           "Run Manual Formations Last")
# Every other key of the model: limits, choices, free claims, free attempts and scans.
SAFE = {
    "General": ("Assist Limit", "OCR Engine", "Exclude Heroes"),
    "Dailies": ("Claim Daily Rewards", "Dream Realm", "Arena Battle", "Claim Friend/Mail/Quest Rewards",
                "Collect Affinity", "Run Dura's Trials", "Run Legend Trials", "AFK Stages"),
    "AFK Stages": _BATTLE,
    "Dura's Trials": _BATTLE,
    "Union Campaign": _BATTLE,
    "Legend Trial": (*_BATTLE, "Towers"),
    "Ravaged Realm": ("Squads", "Attempts", "Suggested Formations"),
    "Arcane Labyrinth": ("Difficulty", "Key Quota"),
    "Guild Manager Scan": (
        "Guild Members API URL", "Days to Scan", "Scan Supreme Arena", "Scan Guild Activeness",
        "Scan AFK Stages Rankings", "AFK Stage Phases to Scan", "Ignore Day Restrictions", "Scan DR Today on Sunday",
        "Use Qwen2-VL (GPU)", "Confirm Qwen2-VL Download (~2.2 GB)", "Debug OCR Output"),
    "Homestead": ("Craft Stop Condition", "Craft Item Limit", "Craft Stamina Target"),
    "Claim AFK Rewards": ("Claim Stage Rewards",),
    "Titan Reaver Proxy Battles": ("Titan Reaver Proxy Battle Limit",),
    "Supreme Arena": ("Attempts", "Opponent Position"),
    **{routine: ("Display Name", "Repeat") for routine in ROUTINES},
}
# A custom routine's task (`@register_custom_routine_choice`) -> the sections whose spending keys it obeys. None: the
# task spends by itself (custom_routine/level_up_all.py 28-34 taps Level Up All; that this uses up resources is ASSUMED).
TASKS = {
    "Dailies": ("Dailies", "Dream Realm", "Dura's Trials", "Legend Trial", "AFK Stages"),
    "AFK Stages": ("AFK Stages",), "Season AFK Stages": ("AFK Stages",), "Dura's Trials": ("Dura's Trials",),
    "Season Legend Trial": ("Legend Trial",), "Union Campaign": ("Union Campaign",),
    "Ravaged Realm": ("Ravaged Realm",), "Dream Realm": ("Dream Realm",), "Level Up All Heroes": None,
    "Arcane Labyrinth": (), "Arena": (), "Supreme Arena": (), "Sunlit Showdown": (), "Frostfire Showdown": (),
    "Auto-Progress Quests": (), "Homestead Orders Helper": (), "Equip new Equipment": (), "Claim AFK Rewards": (),
}


NOT_COVERED = "not covered: commands that spend without a setting (list: the docstring of tools/autoplay.py)"


class SettingsProblem(ValueError):
    """The settings cannot be judged, so nothing may run on them."""


def read_model(package=AAP):
    """{section: {key: (type, default)}} of AdbAutoPlayer's settings model, read from its source with `ast`.

    Why not import it: pydantic is not in this project's venv, and the check must also run where AdbAutoPlayer's
    interpreter is missing. A type is ("bool",), ("str",), ("tasks",), ("int", low, high), ("enum", values) or
    ("list", type). A construct this does not know raises `SettingsProblem`.
    """
    classes, names = {}, {}
    try:
        for name in MODEL_FILES:
            for node in ast.parse((Path(package) / name).read_text(encoding="utf-8")).body:
                if isinstance(node, ast.ClassDef):
                    classes[node.name] = node
                elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                    names[node.targets[0].id] = node.value
    except (OSError, SyntaxError, ValueError) as e:
        raise SettingsProblem(f"cannot read AdbAutoPlayer's settings model: {e}") from e

    def options(call):
        return {k.arg: k.value for k in call.keywords}

    def enum_values(name):
        out = {}
        for node in classes[name].body:
            if isinstance(node, ast.Assign):
                member = node.targets[0].id
                out[member] = (node.value.value if isinstance(node.value, ast.Constant)
                               else member.replace("_and_", " & ").replace("_", " "))  # heroes.py:9
        return out

    def type_of(node):
        if isinstance(node, ast.Name):
            if node.id in ("bool", "str"):
                return (node.id,)
            if node.id == "int":
                return ("int", None, None)
            if node.id in names:
                return type_of(names[node.id])
            if [base.id for base in classes[node.id].bases] == ["StrEnum"]:
                return ("enum", tuple(enum_values(node.id).values()))
        if isinstance(node, ast.Subscript):
            if node.value.id == "SkipJsonSchema":
                return type_of(node.slice)
            if node.value.id == "Annotated":
                return bounded(type_of(node.slice.elts[0]), options(node.slice.elts[1]))
            if node.value.id == "list":
                return ("tasks",) if getattr(node.slice, "id", "") == "TaskItem" else ("list", type_of(node.slice))
        raise ValueError(f"unknown type {ast.unparse(node)}")

    def bounded(kind, opts):
        if kind[0] != "int":
            return kind
        low, high = (ast.literal_eval(opts[k]) if k in opts else old for k, old in (("ge", kind[1]), ("le", kind[2])))
        return ("int", low, high)

    def default_of(opts, kind):
        if "default" not in opts:
            if "default_factory" not in opts or kind[0] not in ("list", "tasks"):
                raise ValueError("a key without a plain default")
            return []  # what a list's factory puts in it is not read: Task List starts empty, no other list spends
        node = opts["default"]
        return enum_values(node.value.id)[node.attr] if isinstance(node, ast.Attribute) else ast.literal_eval(node)

    def keys_of(name):
        out = {}
        for base in classes[name].bases:
            if base.id in classes:
                out.update(keys_of(base.id))
        for node in classes[name].body:
            if isinstance(node, ast.AnnAssign):
                opts = options(node.value)
                alias = ast.literal_eval(opts["alias"]) if "alias" in opts else node.target.id
                kind = bounded(type_of(node.annotation), opts)
                out[node.target.id] = (alias, kind, default_of(opts, kind))
        return out

    try:
        model = {}
        for node in classes["Settings"].body:
            if isinstance(node, ast.AnnAssign):
                section = ast.literal_eval(options(node.value)["alias"])
                model[section] = {alias: (kind, default) for alias, kind, default in
                                  keys_of(node.annotation.id).values()}
        return model
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        raise SettingsProblem(f"cannot read AdbAutoPlayer's settings model: {type(e).__name__}: {e}") from e


def fits(value, kind):
    """True if `value` has exactly the model's type (pydantic also converts some others: those are refused here)."""
    if kind[0] == "bool":
        return type(value) is bool
    if kind[0] == "str":
        return type(value) is str
    if kind[0] == "int":
        return (type(value) is int and (kind[1] is None or value >= kind[1])
                and (kind[2] is None or value <= kind[2]))
    if kind[0] == "enum":
        return type(value) is str and value in kind[1]
    if type(value) is not list:
        return False
    if kind[0] == "list":
        return all(fits(v, kind[1]) for v in value)
    return all(type(v) is str or (type(v) is dict and {"name"} <= set(v) <= {"name", "repeat"}
                                  and type(v["name"]) is str and type(v.get("repeat", True)) is bool) for v in value)


def spending(config_dir, package=AAP):
    """The lines for the keys of `config_dir`'s AFKJourney.toml that can spend; `SettingsProblem` if it cannot tell."""
    path = Path(config_dir) / "AFKJourney.toml"
    try:
        ensure_outside_repo(path)
        with open(path, "rb") as f:
            given = tomllib.load(f)
    except InsideRepoError as e:
        raise SettingsProblem(str(e)) from e
    except (OSError, ValueError) as e:  # ValueError: not TOML, not UTF-8
        raise SettingsProblem(f"cannot read {path}: {e}") from e
    model = read_model(package)
    known = set(SPENDS) | {(section, key) for section, keys in SAFE.items() for key in keys}
    have = {(section, key) for section, keys in model.items() for key in keys}
    problems = [f"[{s}] {k!r} of AdbAutoPlayer's model is not classified in tools/autoplay.py"
                for s, k in sorted(have - known)]
    problems += [f"[{s}] {k!r} is classified in tools/autoplay.py but not in AdbAutoPlayer's model"
                 for s, k in sorted(known - have)]
    for section, values in given.items():
        if section not in model:
            problems.append(f"[{section}] is not a section of AdbAutoPlayer's model")
        elif type(values) is not dict:
            problems.append(f"[{section}] is not a table")
        else:
            for key, value in values.items():
                if key not in model[section]:
                    problems.append(f"[{section}] {key!r} is not a key of AdbAutoPlayer's model")
                elif not fits(value, model[section][key][0]):
                    problems.append(f"[{section}] {key!r} = {value!r} is not a value the model takes")
    if problems:
        raise SettingsProblem("; ".join(problems))

    def value_of(section, key):
        return given.get(section, {}).get(key, model[section][key][1])

    on = {}
    for section, key in SPENDS:
        if section in ROUTINES:
            continue
        value = value_of(section, key)
        if key == "Essence Buy Count" and not value_of(section, "Buy Temporal Essences"):
            continue
        if value:
            on[section, key] = str(value).lower()
    for routine in ROUTINES:
        why = []
        for task in value_of(routine, "Task List"):
            name = task if type(task) is str else task["name"]
            if name not in TASKS:
                raise SettingsProblem(f"[{routine}] task {name!r} is not classified in tools/autoplay.py")
            if TASKS[name] is None or any(section in TASKS[name] for section, _ in on):
                why.append(name)
        if why:
            on[routine, "Task List"] = "runs " + ", ".join(why)
    return [f"  [{section}] {key} = {value}{'' if key in given.get(section, {}) else ' (default, not in the file)'}"
            f"  ({SPENDS[section, key]})" for (section, key), value in on.items()]


def check_settings(config_dir):
    """Print what in `config_dir` can spend. 0: nothing; 1: something; 2: it cannot be judged."""
    try:
        lines = spending(config_dir)
    except SettingsProblem as e:
        print(f"settings that can spend: unknown: {e}", flush=True)
        return 2
    print("\n".join([*lines, f"settings that can spend: {len(lines)} of {len(SPENDS)} keys"]), flush=True)
    if not lines:
        print(NOT_COVERED, flush=True)
    return 1 if lines else 0


START = "AFKJStartGame"        # starts the client and presses nothing
DIALOG, NO_LOOK = 21, 24       # the exit codes of `tools.macro run` for the same two findings


def look(command, templates, python, file):
    """0 when no confirm button shows on the client's screen, else the exit code, with one line that says why: `DIALOG`,
    or `NO_LOOK` when that cannot be told (module docstring, "The look"). One screenshot; nothing is pressed."""
    from gamelab import macro as routes
    from tools import macro   # it imports this module, so not at the top
    screens = [routes.Screen(name, (name,), macro.NAV_REFUSE) for name in (*macro.NAV_PRESSES, "confirm_text")]
    route = SimpleNamespace(screens=screens, size=macro.SIZE)
    shots, why = None, None
    flat = macro.flat_templates(route, templates)
    if flat:
        why = f"unusable templates under {templates}: {', '.join(flat)}"
    else:
        try:
            with macro.Matcher(templates, python) as matcher:
                shots = macro.Shots(route, matcher, file.parent, file.name)
                shown = shots.look([screen.name for screen in screens])
        except (macro.MatcherError, routes.DeviceError, OSError) as exc:
            why = str(exc)
    if why is None and not shown:
        return 0
    if why is None:
        print(f"refused: a dialog's confirm button shows ({', '.join(shown)}), and AdbAutoPlayer may press it whatever "
              f"the dialog asks. Nothing was pressed: close the dialog by hand, then run {command} again; "
              f"screenshot: {file}")
        return DIALOG
    if shots is not None and shots.png and struct.unpack(">2I", shots.png[16:24]) != macro.SIZE:
        if command == START:
            return 0   # not the game's screen (module docstring), and START taps nothing
        why += f"; start the game first: {START}"
    print(f"refused: cannot tell whether a dialog shows: {why}")
    return NO_LOOK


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
    ap.add_argument("--check-settings", action="store_true", help="print the settings that can spend and stop: "
                    "exit 0 none, 1 some, 2 cannot tell")
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)
    if args.check_settings and (args.command or args.list):
        ap.error("--check-settings takes no command")
    resource = work_dir("adbautoplayer")
    config = args.config_dir or resource / "config"
    if args.check_settings:
        return check_settings(config)
    if not (resource / "games" / "afk_journey" / "templates").is_dir() or not (config / "ADB.toml").is_file():
        sys.exit(f"no templates or config in {resource}: copy games/afk_journey/ and the app's ADB.toml and "
                 "AFKJourney.toml there (third_party/README.md)")
    env = {**os.environ, "PYTHONPATH": str(REPO / "third_party"), "PYTHONNOUSERSITE": "1"}
    py = interpreter()
    if args.list or not args.command:
        return subprocess.call(command_line(py, "--help", resource, config), env=env)
    if check_settings(config) and args.online:  # before any adb command of this tool
        print(f"refused: {args.command} --online needs settings that cannot spend ({config / 'AFKJourney.toml'})")
        return 2
    from tools import emu
    emu.connect()
    reason = (target_mismatch(config / "ADB.toml", emu.SERIAL)
              or allowed(args.command, args.online, emu.isolated(emu.game_uid())))
    if reason:
        sys.exit(reason)
    if args.online:
        file = work_dir("emu-logs") / "autoplay-look.png"
        file.parent.mkdir(parents=True, exist_ok=True)
        code = look(args.command, resource / "games" / "afk_journey" / "templates", py, file)
        if code:
            return code
    if args.command == "nav":
        nav = [py, str(REPO / "tools" / "autoplay_nav.py"), str(resource), str(config), args.destination or ""]
        return subprocess.call(nav, env=env)
    return subprocess.call(command_line(py, args.command, resource, config, args.log_level), env=env)


if __name__ == "__main__":
    sys.exit(main())
