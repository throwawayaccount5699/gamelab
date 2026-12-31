"""Game routes on the client (ENV-4 part 3): the screen matcher, `crop`, `check` (step 12b) and `run` (step 14b).

    .venv/bin/python -m tools.macro crop SHOT NAME X Y W H [--force]   # cut a template from a screenshot
    .venv/bin/python -m tools.macro check ROUTE [--labels FILE]        # do the templates tell the screens apart
    .venv/bin/python -m tools.macro run ROUTE --acct NAME [--attempts N] [--want FILE] [--config-dir DIR]
                                        [--seconds S] [--dry]          # walk the route on the account's client

Why: a route (`gamelab/macro.py`) taps only on a screen it has recognised, and it recognises a screen by template
images. Whether the templates tell the screens apart is a count, not an impression: every screenshot of the two
recorded plays has a label (`WORK/macros/shots/<route>/labels.txt`), and `check` matches every
screen of the route on every labelled shot and counts where the screens that show differ from the labels. It is the
command to run again after any new crop (AGENTS.md, "Scripts before agents"). `crop` and `check` touch no device:
no adb, no screenshot, no tap. `run` is the one command that does, and it is described last.

- **`Matcher`** starts the child `tools/macro_runner.py` under AdbAutoPlayer's interpreter
  (`tools.autoplay.interpreter()`, `PYTHONPATH=third_party`, `PYTHONNOUSERSITE=1`, as `tools/autoplay.py` `main`
  does), because OpenCV is not in the venv. The child matches PNG files with the vendored `TemplateMatcher` and does
  nothing else. `find(image_path, screens)` returns the image's size and, for every screen that shows, the centre
  of its best-matching template: what `gamelab.macro.run` asks of `screen.look`. A child that dies or answers
  `ok: false` raises `MatcherError`. Every wait on the child has a limit, `ANSWER_SECONDS` (the ready line, a
  request written and its answer read): a child that gives no answer in that time is killed and the wait raises
  `MatcherError`, so a child that hangs cannot hang a run. The limit is far above the work: one look of the
  recorded route costs about 0.9 s and one shot of `check` under 2 s (MEASURED, 1 run).
- **Templates** are `TEMPLATES/<name>.png`, with TEMPLATES = `adbautoplayer/games/afk_journey/templates` in the main
  work folder (`tools.capture_coverage.main_work`): AdbAutoPlayer's own crops, and ours under `gamelab/`. They are
  crops of the game's screen, so they are never in the repository; `crop` refuses a SHOT or an output inside it.
- **`crop`** cuts the rectangle X, Y, W, H (pixels, from the top left) out of a 1080x1920 screenshot with Pillow and
  writes `TEMPLATES/gamelab/NAME.png`. It prints `template gamelab/NAME: WxH from SHOT`.
- **`check`**: ROUTE is a name under `tools/macros/` or a path to a `.toml`. The labels file has one line per
  screenshot, `<path under WORK/macros/shots> <label> [<label> ...]`; a label is a screen of the route, or `none`
  alone (no screen of the route may show), or `skip` alone (not a screenshot of the client); `#` starts a comment.
  For every labelled shot that is not `skip`: one `find` with every screen of the route. It prints

      recognised: N of M labelled shots; wrong hits: W; missed: X

  A shot is recognised when the set of screens that show equals its labels; W sums the screens that show and are not
  labelled, X the labelled ones that do not show. Then, only when not zero, `screens with no shot: K (names)` (a
  screen that shows on no shot labelled with it) and `unlabelled shots in the labelled folders: U` (a `*.png` beside
  a labelled one with no line; the `.s.png` small copies and dot files are not shots); then at most 10 lines
  `  <path>: shows a, b; labelled b`, and `+K more`.

Exit codes of `check`: 0 when N equals M, U is 0 and every screen of the route shows on at least one shot labelled
with it; 1 otherwise; 2 for a usage problem (below). A screen with no shot that is in `forbidden` is printed and does
not fail: no purchase prompt was ever recorded. Every other screen fails without one: the
screens a step names in `expect`, `need`, `then` or `on`, the `halt` screens, and a screen no step names. So a
screen a step needs (`need`) is proven on a shot like the one it waits for.

Usage problems (exit 2, nothing matched): a route that does not load, or has a screen called `none` or `skip`; a
template file missing (every missing one is named); no labels file, or one with no shot; a line with an unknown
screen, a path twice, `none` or `skip` beside another label, a path outside `WORK/macros/shots/`, a file that does
not exist, a shot that is not of the route's size and not `skip`; AdbAutoPlayer's interpreter missing; the matcher
child refusing a request (a template larger than its region) or dying. For `crop`: NAME not `[a-z0-9_]+`, a
rectangle outside the image or of zero size, SHOT missing or not 1080x1920, an existing template without `--force`,
SHOT or the output inside the repository.

A path argument may start with `WORK/`: the main work folder, whatever `GAMELAB_WORK_DIR` says (`_work_arg`).

**`run`** walks a route with `gamelab.macro.run`, which holds every stop rule; this file supplies the real screen,
input, capture reader and clock, and the checks that come before the first input. Run it from the repository root.
ROUTE is as for `check`. It does these in order, and sends nothing to the device before D has passed:

- **A. Usage (exit 2), no adb call.** The route loads; its mode is 94 and its `reply` signals are `panel` or
  `battle` (the capture reader below reads those two); a step that spends has a non-empty `need` (the
  Battle button shows over a field with no team, so a later edit of the route file must not drop
  the field check silently); when a step spends, the `again` step is `guarded` (each attempt
  begins at a button where the client offers to buy an attempt when none is left); `start` is "" or names a
  destination of `tools.autoplay_nav.DESTINATIONS`, and then the route has a screen for the buttons that navigation
  presses ("The look before the navigation"); every template file exists,
  reads as an image and has more than one colour (a one-colour template matches anything:
  MEASURED in tools/macro_runner.py's docstring; checked here with Pillow on the three colour channels the child
  decodes, so no child is needed); AdbAutoPlayer's interpreter exists; `--attempts` is a whole number 0 to 10
  (default 0) and `--seconds`, when given, a number 1 to 3600 (its default: "The time budget"); `--want` is outside
  the repository and reads with
  `tools.played.want_teams`; `GAMELAB_WORK_DIR` is unset or names the main work folder (the device tools read
  and write there); `--acct` resolves; `tools.emu.serial_refusal()` is None; the account has a serial in
  `accounts.json` and it is the one `tools.emu` uses (`GAMELAB_ADB_SERIAL`); the AdbAutoPlayer settings folder
  names that device (`--config-dir`: `tools.capture_run.config_problem`; else `WORK/adbautoplayer/config` with
  `tools.autoplay.target_mismatch`).
- **`--dry` ends here**: it prints the route (one line per step), the guards and the attempts asked, then
  `dry: no adb command was run`, exit 0. It starts no child and takes no lock.
- **B. Lock (exit 14).** An exclusive `flock` on `locks/live-<name>.lock` beside `keys/`, the file
  `tools.accounts.live_guard` uses, held to the end.
- **C. Device (exit 24).** `tools.accounts.client_state` says `running` (a route never starts an emulator or the
  client), and `tools.emu.isolated` says off. Redirect needs isolation: `tools.emu redirect on` refuses without it
  and `isolate off` refuses while redirect is on (READ IN CODE, tools/emu.py `cmd_redirect`, `cmd_isolate`).
- **D. Data.** A capture runs (`tools.emu.capture_pid`, else 22); one `tools.emu.peek("<route>-<acct>")`, read
  with `tools.macro_stream.read`: a login or a battle of another account is 13, no login 22.
- **The look before the navigation (exit 21), only for a `nav:` start.** One screenshot, `before-nav.png`, on which
  the matcher child looks for the navigation's screens and nothing else: the screens of the route that hold a
  template of `NAV_PRESSES`. Why: AdbAutoPlayer's navigation presses the confirm button of a dialog whatever it asks:
  after an unknown text, after the purchase texts it marks `ignore`, and for `navigation/confirm_text` with no text
  read (READ IN CODE, third_party/adb_auto_player/games/afk_journey/navigation.py:115-168, 192-199, and
  popup_message_handler.py). It presses one only where one of those two templates matches, so this look, on the whole
  screen and below AdbAutoPlayer's thresholds, refuses the start where the child would press. A bundle or purchase
  screen does not refuse: the child closes those with BACK, and the engine's first look stops on one that stays. Not
  covered: a dialog that opens while the child runs. A failed screenshot, another size or a matcher error is 24.
- **E. Start (exit 20).** `tools.autoplay nav <destination> --online` through `tools.srv_run.py`'s `py`, 300 s; its
  output goes to `nav.txt` in the run folder. The matcher child is started before it, so a matcher that does not
  start (24) costs no navigation.
- **F. The engine.** The screen is `tools.emu.screencap()` written to the run folder and matched by the `Matcher`
  (another size than the route's: 24; a matcher that dies or gives no answer: 24). The input is
  `adb shell input` through `tools.emu.input_args` and `tools.emu.adb`. A capture count is one peek, read for the
  account. For every tap the order is: the screen is seen, the capture count is read, before a guarded tap
  (Begin Hunt) and the spending tap (Battle) the gate is asked, then a new screenshot must still show the screen,
  and the tap goes out within 3 s of asking for that
  screenshot (`gamelab.macro.Limits.look_age`; an older one: 24). The gate is `guard`: a new peek; another account
  in it stops with 13; a panel reply or battle with no server time stops with 22 (their order, and the time the rule
  is asked for, would be a guess); then `tools.macro_stream.gate` with the client's own counter rule (below). With
  `--want`, after each battle `tools.played.report` runs on the peek folder: 25 when the formation sent differs.
  With no free attempt left the run therefore stops with 22 at Begin Hunt, whatever `--attempts` says: the client opens
  the formation screen only with an attempt left, and else offers to buy one.
  The input budget is what the route can send for the attempts asked (`input_budget`).
- **The time budget.** `--seconds` when given, else 300 s plus 300 s for each attempt asked (at least one): 600 for
  0 or 1, 900 for 2, 3300 for 10. MEASURED: about 2 minutes from the Battle tap to the next
  panel reply; with a made-up battle of that length, 5 attempts took 740 s and 10 did not fit 900 s (1 run).
  ASSUMED: the device adds 30 to 50 s an attempt for looks, peeks and two counter children. A smaller
  `--seconds` is a limit the operator chose: it is not refused, and `--dry` and the log's first line say that the run
  may stop inside an attempt.
- **SIGINT, SIGTERM, SIGHUP (exit 130):** no further input; the children are stopped and the lock is released. While
  the engine works the signal is a stop like any other, with the lines below, and after the Battle tap the reason
  ends with `the attempt may have been used` (no battle reply seen yet) or `the attempt was used` (seen).
- **No time limit on adb.** The adb calls of `tools.emu` have none, and a hang there cannot lead to an unjustified
  input. A hang in a screenshot makes the look old, and the age rule stops the run; a hang in a peek or in the
  counter child comes before the screenshot that justifies the tap. A hang in the tap's own call only delays that one
  tap, which no limit here could call back, and the checks after it run as before.

**The pack the counter rule runs on.** The device's client runs the hot-update pack, not the pack shipped in the
build (LD-12: MEASURED, Android 1.8.22 in the emulator; gamelab/paths.py
`hotupdate_work_dir`), and its decoded copy is `afk-work-hotupdate` beside the main work folder. The rule's child
(`tools.macro_stream shown`) chooses that pack only when `GAMELAB_WORK_DIR` is unset (READ IN CODE,
tools/mode_smoke.py `use_hotupdate_pack`), and step A lets the variable name the main work folder, where the child
would run the rule on the base pack. So `rule_child` starts the child without the variable, and refuses an answer
whose `pack` is not the hot-update folder's name (no decoded hot-update pack: the gate then stops with 22).
ASSUMED: the decoded hot-update pack is the patch the device's client has today (`tools.emu pull-pack` fetches it).

**No serial is printed.** Every line for stdout, stderr and `log.txt` goes through `clean`: a registered serial reads
`the device of NAME`, any other `host:port` or `emulator-N` reads `<device>`; a time (`10:11:12`) stays. `nav.txt` is
AdbAutoPlayer's own output;
it stays in the work folder and is never printed.

Output of `run`, at most 4 lines, then with `--want` the lines of `tools.played`:

    route R on NAME: K of T steps, I inputs, B battles
    stopped at <step>: <reason> (exit C); screenshot: PATH
    free attempts shown by the client's rule: S of M
    log: PATH

K counts the steps before the one the run stopped at, in the last pass. The second line is printed for a stop,
also the one asked for (`--attempts 0` stops before the spending tap with exit 0, while a free attempt is left); the
third when the gate got a
count. A stop before the engine (B to E) prints one line `tools.macro: <reason> (exit C)` on stderr. The run folder
is `WORK/macros/runs/<UTC>-<route>-<acct>/`: `log.txt` (first the attempts asked, then one line per look, input and
stop, with the seconds since the
start, and after the engine `timing: looks N, slowest A s; peeks M, slowest B s; rule child K, slowest C s`: a look is
the screenshot and its matching, a peek is the pull and its reading), `before-nav.png`, `nav.txt`,
`<step>.png` (the last screenshot of
each step: the engine's log line `look <step>:` names it, gamelab/macro.py `_Run.look`) and `stop.png`.

Exit codes of `run`: 0 done, or stopped before the spending tap as asked; 2 usage (A); 13 another account's login
or battle in the capture; 14 the live lock is held; 20 a screen expected was not seen, or the navigation failed;
21 a purchase screen or a confirm dialog, before the navigation too; 22 a data stop (no capture, no login, no
panel reply, no free attempt by the client's rule);
23 a budget (seconds, inputs); 24 the device or the matcher, or a look too old to tap on; 25 the formation sent
differs from `--want`; 130 a signal. A route never buys, never restarts and never sends a second tap for one step
(gamelab/macro.py). The route's own steps never press BACK; the `nav:` start runs AdbAutoPlayer's navigation, which
does (docs/emulator.md, "Routes").
"""
import argparse
import contextlib
import json
import os
import queue
import re
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import accounts as registry  # noqa: E402
from gamelab import macro as routes  # noqa: E402
from gamelab import paths  # noqa: E402
from tools import (accounts, autoplay, capture_coverage, capture_run, emu, macro_stream, modes, played,  # noqa: E402
                   srv_run)
from tools.autoplay_nav import DESTINATIONS  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
RUNNER = REPO / "tools" / "macro_runner.py"
ROUTES = REPO / "tools" / "macros"
SIZE = (1080, 1920)   # the screenshots `crop` cuts from: every shot of the two recorded plays has this size
SHOWN_LINES = 10
ANSWER_SECONDS = 60.0   # the limit of every wait on the matcher child: its ready line, and a request with its answer
_CROP_NAME = re.compile(r"[a-z0-9_]+")


def templates_dir():
    """TEMPLATES: AdbAutoPlayer's template folder in the main work folder; our own crops are under `gamelab/`."""
    return capture_coverage.main_work() / "adbautoplayer" / "games" / "afk_journey" / "templates"


def shots_dir():
    """The folder the paths of a labels file are under."""
    return capture_coverage.main_work() / "macros" / "shots"


def _work_arg(text):
    """`text` as a path. A leading `WORK/` is the main work folder (`tools.capture_coverage.main_work`), whatever
    `GAMELAB_WORK_DIR` says.
    shortcut: a fourth copy, after tools/played.py, tools/show.py and tools/info.py."""
    p = Path(text)
    return capture_coverage.main_work().joinpath(*p.parts[1:]) if p.parts and p.parts[0] == "WORK" else p


def _usage(message):
    print(f"tools.macro: {message}", file=sys.stderr)
    return 2


def _png_size(path):
    """(width, height) of the image file, or None when it cannot be read as one."""
    from PIL import Image
    try:
        with Image.open(path) as image:
            return image.size
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------------------------------------- matcher

class MatcherError(Exception):
    """The matcher child died, or answered `ok: false`."""


class Matcher:
    """The child `tools/macro_runner.py`: `find` matches the templates of screens on one PNG file."""

    def __init__(self, templates=None, python=None, seconds=ANSWER_SECONDS):
        self.templates = Path(templates) if templates is not None else templates_dir()
        self.seconds = seconds
        env = {**os.environ, "PYTHONPATH": str(REPO / "third_party"), "PYTHONNOUSERSITE": "1"}
        # cwd outside the repository: the vendored matcher writes debug images under the current folder on an error
        self.child = subprocess.Popen([python or autoplay.interpreter(), str(RUNNER)], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env,
                                      cwd=tempfile.gettempdir())
        try:
            first = self._within(self._read)
            if first != {"ready": True}:
                raise MatcherError(f"the matcher child did not say ready: {first!r}")
        except MatcherError:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _within(self, work):
        """`work()`, given up after `self.seconds`. It runs on a helper thread, so a read or a write that blocks on
        a child that hangs cannot block the caller; the child is then killed, which also ends the helper's wait."""
        box = queue.Queue(1)

        def helper():
            try:
                box.put((work(), None))
            except Exception as exc:
                box.put((None, exc))

        threading.Thread(target=helper, daemon=True).start()
        try:
            value, error = box.get(timeout=self.seconds)
        except queue.Empty:
            self.child.kill()
            raise MatcherError(f"the matcher child gave no answer in {self.seconds:g} s") from None
        if error is not None:
            raise error
        return value

    def _read(self):
        line = self.child.stdout.readline()
        if not line:
            code = self.child.poll()
            raise MatcherError("the matcher child ended" + (f" (exit {code})" if code is not None else ""))
        try:
            return json.loads(line)
        except ValueError:
            raise MatcherError(f"the matcher child wrote a line that is not JSON: {line.strip()[:200]!r}") from None

    def _exchange(self, request):
        try:
            self.child.stdin.write(json.dumps(request) + "\n")
            self.child.stdin.flush()
        except (OSError, ValueError):
            code = self.child.poll()
            raise MatcherError("the matcher child ended" + (f" (exit {code})" if code is not None else "")) from None
        return self._read()

    def ask(self, request):
        """The child's answer to one request. Raises MatcherError when the child is gone, answers `ok: false`, or
        gives no answer in `self.seconds`."""
        answer = self._within(lambda: self._exchange(request))
        if not isinstance(answer, dict) or answer.get("ok") is not True:
            error = answer.get("error") if isinstance(answer, dict) else None
            raise MatcherError(str(error) if error else f"the matcher child answered {answer!r}")
        return answer

    def template_path(self, name):
        return Path(self.templates, name + ".png")

    def find(self, image_path, screens):
        """(size, {screen name: (x, y)}) for the PNG file: the screens of `screens` (`gamelab.macro.Screen`) that
        show, each with the centre of its best-matching template in pixels of the image."""
        entries, owner = [], {}
        for screen in dict.fromkeys(screens):
            for template in screen.any:
                name = f"{screen.name} {template}"
                owner[name] = screen.name
                entries.append({"name": name, "path": str(self.template_path(template)),
                                "threshold": screen.threshold,
                                "region": list(screen.region) if screen.region is not None else None})
        answer = self.ask({"op": "find", "image": str(image_path), "templates": entries})
        best = {}
        for name, hit in answer["hits"].items():
            screen = owner[name]
            if hit is not None and (screen not in best or hit["confidence"] > best[screen]["confidence"]):
                best[screen] = hit
        return tuple(answer["size"]), {screen: (hit["x"], hit["y"]) for screen, hit in best.items()}

    def close(self):
        """End the child (end of its input) and return its exit code."""
        try:
            self.child.stdin.close()
        except OSError:
            pass
        try:
            code = self.child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.child.kill()
            code = self.child.wait()
        self.child.stdout.close()
        return code


def missing_templates(route, templates):
    """The template names of the route's screens with no file under `templates`, in file order, each once."""
    names = dict.fromkeys(name for screen in route.screens for name in screen.any)
    return [name for name in names if not Path(templates, name + ".png").is_file()]


# ------------------------------------------------------------------------------------------------------------ crop

def crop(args):
    from PIL import Image
    if not _CROP_NAME.fullmatch(args.name):
        return _usage(f"NAME must match [a-z0-9_]+, not {args.name!r}")
    shot = _work_arg(args.shot)
    out = templates_dir() / "gamelab" / (args.name + ".png")
    for path in (shot, out):
        if paths.repo_root_of(path.resolve()) is not None:
            return _usage(f"{path} is inside the repository: screenshots and templates live in the work folder")
    if not shot.is_file():
        return _usage(f"{args.shot}: no such file")
    try:
        with Image.open(shot) as image:
            image.load()
            if image.size != SIZE:
                return _usage(f"{args.shot} is {image.size[0]}x{image.size[1]}, not a "
                              f"{SIZE[0]}x{SIZE[1]} screenshot")
            x, y, w, h = args.x, args.y, args.w, args.h
            if w <= 0 or h <= 0:
                return _usage(f"the rectangle {w}x{h} has no area")
            if x < 0 or y < 0 or x + w > SIZE[0] or y + h > SIZE[1]:
                return _usage(f"the rectangle {x}, {y}, {w}x{h} is outside the {SIZE[0]}x{SIZE[1]} image")
            if out.exists() and not args.force:
                return _usage(f"{out} exists: --force replaces it")
            piece = image.crop((x, y, x + w, y + h))
    except (OSError, ValueError) as exc:
        return _usage(f"{args.shot} cannot be read as an image: {exc}")
    out = paths.ensure_outside_repo(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    piece.save(out, format="PNG")
    print(f"template gamelab/{args.name}: {w}x{h} from {args.shot}")
    return 0


# ----------------------------------------------------------------------------------------------------------- check

class LabelsError(ValueError):
    """A labels file that breaks a rule. The message names the line."""


def route_file(text):
    """The route file of ROUTE: a path when it ends in `.toml`, else the name under `tools/macros/`."""
    return _work_arg(text) if text.endswith(".toml") else ROUTES / (text + ".toml")


def read_labels(path, route, shots):
    """[(path as written, file, labels)] in file order: `labels` is None for `skip`, else the frozenset of screen
    names (empty for `none`). Raises LabelsError for every rule of the labels file."""
    known = {screen.name for screen in route.screens}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise LabelsError(f"no labels file {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise LabelsError(f"{path} cannot be read: {exc}") from None
    root = Path(shots).resolve()
    rows, listed = [], set()
    for number, line in enumerate(text.splitlines(), 1):
        words = line.split("#", 1)[0].split()
        if not words:
            continue
        where = f"{Path(path).name} line {number}"
        rel, labels = words[0], words[1:]
        if not labels:
            raise LabelsError(f"{where}: {rel} has no label")
        file = (root / rel).resolve()
        if Path(rel).is_absolute() or root not in file.parents:
            raise LabelsError(f"{where}: {rel} is outside {shots}")
        if file in listed:
            raise LabelsError(f"{where}: {rel} is listed twice")
        listed.add(file)
        for label in labels:
            if label not in known and label not in ("none", "skip"):
                raise LabelsError(f"{where}: {label!r} is not a screen of the route {route.name}")
        for word in ("none", "skip"):
            if word in labels and len(labels) > 1:
                raise LabelsError(f"{where}: {word} stands alone, not beside another label")
        if not file.is_file():
            raise LabelsError(f"{where}: {rel} does not exist under {shots}")
        if labels == ["skip"]:
            rows.append((rel, file, None))
            continue
        size = _png_size(file)
        if size != tuple(route.size):
            found = f"{size[0]}x{size[1]}" if size else "not an image"
            raise LabelsError(f"{where}: {rel} is {found}, not {route.size[0]}x{route.size[1]}, and not skip")
        rows.append((rel, file, frozenset() if labels == ["none"] else frozenset(labels)))
    if not rows:
        raise LabelsError(f"{path} lists no shot")
    return rows


def unlabelled(rows):
    """How many `*.png` of the folders that hold a labelled file have no line. The `.s.png` small copies and dot
    files are not shots (the shell's `*.png` counts them the same way)."""
    listed = {file for _, file, _ in rows}
    count = 0
    for folder in dict.fromkeys(file.parent for _, file, _ in rows):
        for path in folder.glob("*.png"):
            if not path.name.endswith(".s.png") and not path.name.startswith(".") and path.resolve() not in listed:
                count += 1
    return count


def report(route, rows, shown, extra):
    """Print the count of `check` and return its exit code. `shown`: path as written -> the screens that show."""
    names = [screen.name for screen in route.screens]

    def words(screens, empty):
        return ", ".join(name for name in names if name in screens) or empty

    scored = [(rel, labels, frozenset(shown[rel])) for rel, _, labels in rows if labels is not None]
    wrong = [(rel, labels, shows) for rel, labels, shows in scored if labels != shows]
    with_shot = set()
    for _, labels, shows in scored:
        with_shot |= labels & shows
    no_shot = [name for name in names if name not in with_shot]
    print(f"recognised: {len(scored) - len(wrong)} of {len(scored)} labelled shots; "
          f"wrong hits: {sum(len(shows - labels) for _, labels, shows in scored)}; "
          f"missed: {sum(len(labels - shows) for _, labels, shows in scored)}")
    if no_shot:
        print(f"screens with no shot: {len(no_shot)} ({', '.join(no_shot)})")
    if extra:
        print(f"unlabelled shots in the labelled folders: {extra}")
    for rel, labels, shows in wrong[:SHOWN_LINES]:
        print(f"  {rel}: shows {words(shows, 'nothing')}; labelled {words(labels, 'none')}")
    if len(wrong) > SHOWN_LINES:
        print(f"+{len(wrong) - SHOWN_LINES} more")
    fails = [name for name in no_shot if name not in route.forbidden]
    return 1 if wrong or extra or fails else 0


def check(args):
    path = route_file(args.route)
    try:
        route = routes.load(path)
    except FileNotFoundError:
        return _usage(f"no route file {path}")
    except OSError as exc:
        return _usage(f"{path} cannot be read: {exc}")
    except routes.RouteError as exc:
        return _usage(f"{path.name}: {exc}")
    for word in ("none", "skip"):
        if any(screen.name == word for screen in route.screens):
            return _usage(f"{path.name}: a screen is called {word!r}, which is a word of the labels file")
    templates = templates_dir()
    missing = missing_templates(route, templates)
    if missing:
        return _usage(f"template file missing under {templates}: " + ", ".join(missing))
    shots = shots_dir()
    labels = _work_arg(args.labels) if args.labels is not None else shots / route.name / "labels.txt"
    try:
        rows = read_labels(labels, route, shots)
    except LabelsError as exc:
        return _usage(str(exc))
    try:
        python = autoplay.interpreter()
    except SystemExit as exc:
        return _usage(str(exc.code))
    shown = {}
    rel = ""
    try:
        with Matcher(templates, python) as matcher:
            for rel, file, wanted in rows:
                if wanted is not None:
                    shown[rel] = frozenset(matcher.find(file, route.screens)[1])
    except MatcherError as exc:
        return _usage(f"matcher{' at ' + rel if rel else ''}: {exc}")
    return report(route, rows, shown, unlabelled(rows))


# ------------------------------------------------------------------------------------------------------------- run

EXIT_OTHER, EXIT_LOCK, EXIT_WANT, EXIT_SIGNAL = 13, 14, 25, 130
MAX_ATTEMPTS = 10
MAX_SECONDS = 3600
SECONDS_BASE, SECONDS_EACH = 300, 300   # the default time budget: the base, and for each attempt ("The time budget")
NAV_SECONDS = 300                 # the limit of the navigation child
# What the navigation child presses in a dialog, and the threshold the look before it asks at: 0.1 below the lowest the
# child uses for them, 0.8 (module docstring, "The look before the navigation")
NAV_PRESSES = ("navigation/confirm", "navigation/confirm_text")
NAV_REFUSE = 0.7
# The templates of the navigation's loop and what it does on each (READ IN CODE, third_party/adb_auto_player/games/
# afk_journey/navigation.py:93-168). A test compares the names with that file, so a new vendored version is read again.
NAV_TEMPLATES = {
    "navigation/homestead/homestead_enter": "homestead", "navigation/homestead/homestead_invaded": "homestead",
    "navigation/homestead/world": "homestead", "popup/quick_purchase": "back", "navigation/confirm": "confirm",
    "navigation/notice": "centre", "navigation/confirm_text": "tap", "navigation/dotdotdot": "back",
    "battle/copy": "tap", "guide/close": "tap", "guide/next": "tap", "login/claim": "tap",
    "arcane_labyrinth/back_arrow": "tap", "battle/exit_door": "tap", "arcane_labyrinth/select_a_crest": "two taps",
    "navigation/resonating_hall_back": "tap", "navigation/time_of_day": "done",
    "navigation/resonating_hall_shortcut": "done"}
SIGNALS = ("panel", "battle")     # the capture counts `Capture.count` can read


class Stop(Exception):
    """The run ends before the engine starts: an exit code and one line."""

    def __init__(self, code, reason):
        super().__init__(reason)
        self.code, self.reason = code, reason


class Interrupted(routes.Halt):
    """SIGINT, SIGTERM or SIGHUP. The engine turns it into its Result; anywhere else it reaches `run_route`."""

    def __init__(self, signum):
        super().__init__(EXIT_SIGNAL, f"stopped by signal {signum}: no further input is sent")


@contextlib.contextmanager
def signals_stop():
    """SIGINT, SIGTERM and SIGHUP raise `Interrupted` in the block; the handlers are put back after it."""
    old = {}

    def on_signal(signum, _frame):
        for sig in old:   # one signal ends the run; a second one must not cut the cleanup short
            signal.signal(sig, signal.SIG_IGN)
        raise Interrupted(signum)

    try:
        if threading.current_thread() is threading.main_thread():
            for name in ("SIGINT", "SIGTERM", "SIGHUP"):
                if hasattr(signal, name):   # no SIGHUP on Windows
                    sig = getattr(signal, name)
                    old[sig] = signal.signal(sig, on_signal)
        yield
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


# host:port, the port not the start of a longer address ("tcp:10.0.0.1:5555"), or an emulator's own name. A time is
# neither: the host has a dot or a letter ("9:05"), and no other `:digits` follows the port ("2030-01-01T10:11:12Z")
_DEVICE = re.compile(r"(?<![\w.-])(?:(?=[\w.-]*[A-Za-z.])[A-Za-z0-9][\w.-]*:[0-9]{1,5}(?![0-9]|[.:][0-9])"
                     r"|emulator-[0-9]+)")


def device_names():
    """{serial: account name} of the registry, for `clean`; {} when it does not read."""
    try:
        return {entry["serial"]: name for name, entry in registry.settings().items() if entry.get("serial")}
    except (registry.AccountError, OSError):
        return {}


def clean(text, names):
    """`text` with no device serial in it: a registered one (`names`) becomes `the device of NAME`, any other
    `host:port` and any `emulator-N` becomes `<device>`; a time stays as it is."""
    for serial, name in names.items():
        text = re.sub(rf"(?<![\w.-]){re.escape(serial)}(?![0-9])", f"the device of {name}", text)
    return _DEVICE.sub("<device>", text)


def tell(line, names, stream="stdout", quiet=False):
    """Print one line, cleaned. `quiet` (after a signal): a stream that is gone, as after a closed terminal, is
    replaced by the null device, so neither this line nor the interpreter's last flush can change the exit code."""
    try:
        print(clean(line, names), file=getattr(sys, stream), flush=quiet)
    except OSError:
        if not quiet:
            raise
        setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))


class _Parser(argparse.ArgumentParser):
    """argparse quotes the words it refuses, and a serial may be one of them."""

    def exit(self, status=0, message=None):
        super().exit(status, clean(message, device_names()) if message else message)


class Clock:
    now = staticmethod(time.monotonic)
    sleep = staticmethod(time.sleep)


def _attempts(text):
    if not re.fullmatch(r"[0-9]{1,2}", text) or int(text) > MAX_ATTEMPTS:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number from 0 to {MAX_ATTEMPTS}")
    return int(text)


def _seconds(text):
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not 1 <= value <= MAX_SECONDS:   # false for nan too
        raise argparse.ArgumentTypeError(f"{text!r} is not a number from 1 to {MAX_SECONDS}")
    return value


def input_budget(route, attempts):
    """The most inputs the route can send for `attempts`: every tap once and every seek `repeat` times, and the same
    from the step `again` for each attempt after the first."""
    def most(steps):
        return sum(step.repeat if step.kind == "seek" else step.kind == "tap" for step in steps)
    total = most(route.steps)
    if route.again and attempts > 1:
        first = [step.id for step in route.steps].index(route.again)
        total += (attempts - 1) * most(route.steps[first:])
    return total


def default_seconds(attempts):
    """The time budget of a run with no `--seconds` (module docstring, "The time budget")."""
    return SECONDS_BASE + SECONDS_EACH * max(attempts, 1)


def flat_templates(route, templates):
    """The template names of the route's screens whose image has one colour only, or does not read as an image
    (named with the reason). The colours are the three channels the matcher child decodes (tools/macro_runner.py:
    `IMREAD_COLOR`), so a template that differs in its alpha channel alone is one colour."""
    from PIL import Image
    flat = []
    for name in dict.fromkeys(name for screen in route.screens for name in screen.any):
        try:
            with Image.open(Path(templates, name + ".png")) as image:
                extrema = image.convert("RGB").getextrema()
        except (OSError, ValueError):
            flat.append(f"{name} (not an image)")
            continue
        if all(low == high for low, high in extrema):
            flat.append(name)
    return flat


def rule_child(argv, seconds):
    """`run` of `tools.macro_stream.client_shown` for a route: the counter child on the pack the device's client
    runs (module docstring, "The pack the counter rule runs on"). The child gets no `GAMELAB_WORK_DIR`, so its
    `use_hotupdate_pack` chooses the hot-update pack; an answer that names another pack is turned into a failure
    with the reason, which `client_shown` raises and the gate stops on."""
    env = {key: value for key, value in os.environ.items() if key != paths.WORK_DIR_ENV}
    done = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, timeout=seconds, env=env)
    if done.returncode == 0:
        want = paths.hotupdate_work_dir(capture_coverage.main_work()).name
        try:
            answer = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            answer = None
        if isinstance(answer, dict) and answer.get("pack") != want:   # else no count either: `client_shown` says so
            ran = f"the pack {answer['pack']}" if answer.get("pack") else "a pack it does not name"
            return 1, "", f"the counter rule ran on {ran}, not on the hot-update pack {want}"
    return done.returncode, done.stdout, done.stderr


def nav_screens(route):
    """(the names of the route's screens that hold a template of `NAV_PRESSES`, what is missing or wrong with them)."""
    screens = [screen for screen in route.screens if set(screen.any) & set(NAV_PRESSES)]
    names = [screen.name for screen in screens]
    missing = [name for name in NAV_PRESSES if not any(name in screen.any for screen in screens)]
    wrong = [f"no screen holds {' and '.join(missing)}"] if missing else []
    for screen in screens:
        if screen.region is not None:
            wrong.append(f"{screen.name} has a region")
        if screen.threshold > NAV_REFUSE:
            wrong.append(f"{screen.name} has the threshold {screen.threshold:g}")
        wrong += [f"step {step.id!r} names {screen.name}" for step in route.steps
                  if screen.name in step.expect + step.need + step.then + step.on]
    return names, wrong


def prepare(ap, args):
    """Step A: every check that needs no device. Returns the settings of the run; raises `Stop(2, reason)`."""
    path = route_file(args.route)
    try:
        route = routes.load(path)
    except FileNotFoundError:
        raise Stop(2, f"no route file {path}") from None
    except OSError as exc:
        raise Stop(2, f"{path} cannot be read: {exc}") from None
    except routes.RouteError as exc:
        raise Stop(2, f"{path.name}: {exc}") from None
    unread = sorted({step.reply for step in route.steps if step.reply} - set(SIGNALS))
    if route.mode != modes.HUNT_MODE or unread:
        what = f"mode {route.mode}" if route.mode != modes.HUNT_MODE else f"reply {', '.join(unread)}"
        raise Stop(2, f"{path.name}: no capture reader for this route ({what}; the reader counts "
                      f"{' and '.join(SIGNALS)} of mode {modes.HUNT_MODE})")
    for step in route.steps:
        if step.spends and not step.need:
            raise Stop(2, f"{path.name}: step {step.id!r}: the spending tap needs a screen that shows the team "
                          "(need)")
    if any(step.spends for step in route.steps) and not next(s for s in route.steps if s.id == route.again).guarded:
        raise Stop(2, f"{path.name}: step {route.again!r}: each attempt begins here, and the tap must be guarded "
                      "(guarded = true): the client offers to buy an attempt when none is left")
    destination = route.start.removeprefix("nav:")
    if destination and destination not in DESTINATIONS:
        raise Stop(2, f"{path.name}: start {route.start!r} names no destination of tools/autoplay_nav.py "
                      f"({', '.join(DESTINATIONS)})")
    before_nav, wrong = nav_screens(route) if destination else ([], [])
    if wrong:
        raise Stop(2, f"{path.name}: a route that starts with AdbAutoPlayer's navigation needs a screen for the "
                      f"buttons that navigation presses, on the whole screen at {NAV_REFUSE:g} or less "
                      f"({'; '.join(wrong)})")
    templates = templates_dir()
    missing = missing_templates(route, templates)
    if missing:
        raise Stop(2, f"template file missing under {templates}: " + ", ".join(missing))
    flat = flat_templates(route, templates)
    if flat:
        raise Stop(2, f"a template of one colour matches anything, under {templates}: " + ", ".join(flat))
    try:
        python = autoplay.interpreter()
    except SystemExit as exc:
        raise Stop(2, str(exc.code)) from None
    teams = None
    if args.want is not None:
        if paths.repo_root_of(args.want.resolve()) is not None:
            raise Stop(2, f"--want {args.want} is inside the repository: result files live in the work folder")
        try:
            teams = played.want_teams(args.want)
        except ValueError as exc:
            raise Stop(2, str(exc)) from None
    work = capture_coverage.main_work()
    named = os.environ.get(paths.WORK_DIR_ENV)
    if named and Path(named).expanduser().resolve() != work.resolve():
        raise Stop(2, f"{paths.WORK_DIR_ENV} names {Path(named).name}, not the main work folder: unset it (the "
                      "device tools read and write the main work folder)")
    name, uid = accounts.resolve(ap, args.acct)
    why = emu.serial_refusal()
    if why:
        raise Stop(2, why)
    try:
        serial = registry.settings().get(name, {}).get("serial")
        table = registry.load()
    except registry.AccountError as exc:
        raise Stop(2, str(exc)) from None
    if not serial:
        raise Stop(2, f"{name} has no emulator serial in accounts.json "
                      f"(python -m tools.accounts set {name} --serial HOST:PORT|emulator-N)")
    if serial != emu.SERIAL:
        raise Stop(2, f"GAMELAB_ADB_SERIAL is not the serial of {name} (python -m tools.accounts list)")
    peek_name = f"{route.name}-{name}"
    if not emu.NAME.fullmatch(peek_name) or ".." in peek_name:
        raise Stop(2, f"{path.name}: the route's name cannot name a peek folder ({peek_name!r})")
    if args.config_dir is not None:
        config = args.config_dir.resolve()
        problem = capture_run.config_problem(config)
    else:
        config = work / "adbautoplayer" / "config"
        problem = autoplay.target_mismatch(config / "ADB.toml", emu.SERIAL)
    if problem:
        raise Stop(2, problem)
    attempts = args.attempts or 0
    return SimpleNamespace(route=route, name=name, uid=uid, table=table, serial=serial, peek_name=peek_name,
                           templates=templates, python=python, teams=teams, destination=destination,
                           before_nav=before_nav,
                           config=config if args.config_dir is not None else None, work=work,
                           limits=routes.Limits(attempts=attempts, seconds=default_seconds(attempts)
                                                if args.seconds is None else args.seconds,
                                                inputs=input_budget(route, attempts)))


def _step_line(step):
    waits = "waits for " + " or ".join(step.expect)
    if step.need:
        waits += "; needs " + " and ".join(step.need)
    if step.kind == "tap":
        point = "the match" if step.tap == "match" else f"{step.tap[0]}, {step.tap[1]}"
        follows = ([" or ".join(step.then)] if step.then else []) + ([f"a {step.reply} reply"] if step.reply else [])
        does = f"taps {point}; then " + " and ".join(follows) + ("; spends an attempt" if step.spends else "")
    elif step.kind == "seek":
        does = f"swipes on {' or '.join(step.on)}, at most {step.repeat} times"
    else:
        does = "goes on"
    if step.guarded:
        does += "; asks the gate first"
    return f"  {step.id}: {step.kind}; {waits}; {does}"


def asked_line(plan):
    """The attempts asked: a line of `--dry`, and the first line of the log."""
    limits = plan.limits
    spender = next((step for step in plan.route.steps if step.spends), None)
    line = f"attempts asked: {limits.attempts}"
    if spender is not None and limits.attempts < 1:
        line += f" (the run stops before the tap of {spender.id})"
    enough = default_seconds(limits.attempts)
    if limits.seconds < enough:      # only a `--seconds` that was given can be below it
        line += (f" (--seconds {limits.seconds:g} is below the default for {limits.attempts} attempts, {enough} s: the "
                 "run may stop with 23 inside an attempt)")
    return line


def dry_lines(plan):
    """What `--dry` prints: the route, one line per step, the guards, the attempts asked, and the last line."""
    route, limits = plan.route, plan.limits
    spender = next((step for step in route.steps if step.spends), None)
    lines = [f"route {route.name} on {plan.name}: mode {route.mode}, {route.size[0]}x{route.size[1]}, "
             f"start {route.start or 'none'}, {len(route.steps)} steps"]
    lines += [_step_line(step) for step in route.steps]
    first = (f"guards before any input: the live lock of {plan.name} (14); its client running and isolation off "
             f"(24); a running capture with the login of {plan.name} and of no other account (22, 13)")
    if plan.destination:
        first += (f"; one look with no {' or '.join(plan.before_nav)} (21); the navigation to {plan.destination} "
                  "(20)")
    lines.append(first)
    lines.append(f"guards at every look: {', '.join(route.forbidden)} stop the run (21)"
                 + (f"; {', '.join(route.halt)} stop it (20)" if route.halt else "")
                 + f"; a screenshot of {route.size[0]}x{route.size[1]} (24); {limits.seconds:g} s and "
                   f"{limits.inputs} inputs (23)")
    gate = ("no other account in the capture (13); a panel reply since the start and after the last battle, with a "
            "free attempt by the client's rule on the hot-update pack (22)")
    lines += [f"guards before the tap of {step.id}: {gate}" for step in route.steps if step.guarded and not step.spends]
    if spender is not None:
        lines.append(f"guards before the tap of {spender.id}: {' and '.join(spender.need)} on the screen (20); {gate}"
                     + ("; after each battle the formation sent equals --want (25)" if plan.teams is not None
                        else ""))
    return lines + [asked_line(plan), "dry: no adb command was run"]


@contextlib.contextmanager
def live_lock(name):
    """B: the account's live lock, held for the block. `Stop(14)` when another session holds it.
    shortcut: a second copy of the lock lines of `tools.accounts.live_guard`. `live_guard` itself also refuses a
    running client, which a route needs."""
    try:
        import fcntl
    except ImportError:
        raise Stop(EXIT_LOCK, "no fcntl on this platform: the live lock cannot be taken") from None
    # beside the registry, so both work folders (the hot-update one links `keys`) share one lock
    folder = paths.ensure_outside_repo(paths.work_dir("keys").resolve().parent / "locks")
    folder.mkdir(parents=True, exist_ok=True)
    handle = open(folder / f"live-{name}.lock", "a")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Stop(EXIT_LOCK, f"another live session of {name} holds its lock") from None
        yield
    finally:
        handle.close()   # closing the file drops the flock


def _exit_text(exc):
    """The text a `tools.emu` function gave `sys.exit` (adb failed, the emulator is not booted)."""
    return str(exc.code) if exc.code not in (None, 0) else "tools.emu stopped"


def check_device(plan):
    """C: the client runs on the account's emulator and reaches the official servers."""
    state = accounts.client_state(plan.serial)
    if state == "unreachable":
        raise Stop(routes.DEVICE, f"the emulator of {plan.name} is not reachable: the maintainer starts it, a route "
                                  "never starts or stops an emulator")
    if state == "stopped":
        raise Stop(routes.DEVICE, f"the game client of {plan.name} is not running: `python -m tools.emu capture "
                                  "start NAME`, then `python -m tools.emu launch --online`")
    if state == "unasked":
        raise Stop(routes.DEVICE, accounts.UNASKED.format(plan.name))
    if state != "running":
        raise Stop(routes.DEVICE, f"adb answered something unexpected for {plan.name}")
    try:
        isolated = emu.isolated(emu.game_uid())
    except SystemExit as exc:
        raise Stop(routes.DEVICE, _exit_text(exc)) from None
    if isolated:
        raise Stop(routes.DEVICE, "isolation is on (offline mode): a route plays the account's own session")


@contextlib.contextmanager
def timed(seconds):
    """Append what the block took, also when it raises."""
    began = Clock().now()
    try:
        yield
    finally:
        seconds.append(Clock().now() - began)


class Capture:
    """`stream` of `gamelab.macro.run`: every count is one peek of the running capture, read for the account.
    `seconds` and `rule_seconds` hold what each peek and each counter child took."""

    def __init__(self, plan, pool, key):
        self.plan, self.pool, self.key = plan, pool, key
        self.folder = self.seen = None
        self.seconds, self.rule_seconds = [], []

    def read(self):
        """Peek and read: the `tools.macro_stream.Seen` of the account, also kept as `self.seen`."""
        with timed(self.seconds):
            return self._read()

    def _read(self):
        try:
            self.folder = emu.peek(self.plan.peek_name)[0]
        except emu.NoCapture as exc:
            raise routes.StreamError(str(exc)) from None
        except SystemExit as exc:
            raise routes.DeviceError(_exit_text(exc)) from None
        except (OSError, ValueError, struct.error) as exc:   # the pulled file, or a record in it, does not read
            raise routes.StreamError(f"the peek failed: {type(exc).__name__}: {exc}") from None
        try:
            self.seen = macro_stream.read([self.folder], self.pool, self.key, self.plan.route.mode, self.plan.uid)
        except (OSError, ValueError) as exc:
            raise routes.StreamError(f"the peek cannot be read: {exc}") from None
        return self.seen

    def count(self, signal_name):
        seen = self.read()
        return len(seen.panels if signal_name == "panel" else seen.battles)

    def shown(self, cd, left, stamp, now):
        """The client's counter rule for the gate, in its child."""
        with timed(self.rule_seconds):
            return macro_stream.client_shown(cd, left, stamp, now, run=rule_child)

    def other_account(self):
        """Why the newest read is not the account's alone, or None. It names accounts, never a uid."""
        plan = self.plan
        names = sorted({registry.label(plan.table, uid) for uid in self.seen.logins if uid != plan.uid})
        if names:
            return f"the capture holds a login of {', '.join(names)}, not of {plan.name} alone"
        if self.seen.others:
            battles = played.read_events([self.folder], self.pool, self.key, plan.route.mode)[0]
            names = sorted({registry.label(plan.table, b.uid) for b in battles if b.uid != plan.uid})
            return f"the capture holds a battle of {', '.join(names) or 'another account'}, not of {plan.name} alone"
        return None


def open_capture(plan):
    """D: (the capture reader, the panel replies it holds now). Nothing was sent to the device before this."""
    try:
        running = emu.capture_pid()
    except SystemExit as exc:
        raise Stop(routes.DEVICE, _exit_text(exc)) from None
    if running is None:
        raise Stop(routes.DATA, "no capture is running: `python -m tools.emu capture start NAME`, and before the "
                                "client is launched (a later capture holds no login)")
    try:
        pool, key = played._pool_key()
    except OSError:
        raise Stop(routes.DATA, "the capture cannot be read: no decoded pack in the work folder "
                                "(python -m tools.decode_pkg)") from None
    if key is None:
        raise Stop(routes.DATA, "the capture cannot be read: no request key in the work folder (keys/request.key)")
    stream = Capture(plan, pool, key)
    try:
        seen = stream.read()
    except routes.StreamError as exc:
        raise Stop(routes.DATA, str(exc)) from None
    except routes.DeviceError as exc:
        raise Stop(routes.DEVICE, str(exc)) from None
    why = stream.other_account()
    if why:
        raise Stop(EXIT_OTHER, why)
    if not seen.logins:
        raise Stop(routes.DATA, "the capture holds no login: start the capture before the client")
    return stream, len(seen.panels)


class Shots:
    """`screen` of `gamelab.macro.run`: one `tools.emu.screencap()` per look, written to the run folder and matched
    by the matcher child. `png` is the newest screenshot, None before the first; `seconds` is what each look took."""

    def __init__(self, route, matcher, folder, name="look.png"):
        self.route, self.matcher = route, matcher
        self.by_name = {screen.name: screen for screen in route.screens}
        self.file = folder / name
        self.png = None
        self.seconds = []

    def look(self, names):
        with timed(self.seconds):
            return self._look(names)

    def _look(self, names):
        try:
            self.png = emu.screencap()
            self.file.write_bytes(self.png)
        except SystemExit as exc:
            raise routes.DeviceError(_exit_text(exc)) from None
        except OSError as exc:
            raise routes.DeviceError(f"the screenshot cannot be written: {exc}") from None
        try:
            size, shown = self.matcher.find(self.file, [self.by_name[name] for name in names])
        except MatcherError as exc:
            raise routes.DeviceError(f"matcher: {exc}") from None
        if tuple(size) != tuple(self.route.size):
            raise routes.DeviceError(f"the screenshot is {size[0]}x{size[1]}, not the route's "
                                     f"{self.route.size[0]}x{self.route.size[1]}")
        return shown


class Inputs:
    """`device` of `gamelab.macro.run`: `adb shell input` with the arguments `tools.emu.input_args` lets through."""

    @staticmethod
    def _send(command, values):
        try:
            argv = emu.input_args(command, [str(int(value)) for value in values])
        except ValueError as exc:
            raise routes.DeviceError(f"{exc}: nothing was sent") from None
        try:
            emu.adb("shell", "input", *argv)
        except SystemExit as exc:
            raise routes.DeviceError(f"{_exit_text(exc)} (the {command} may still have reached the client)") from None

    def tap(self, x, y):
        self._send("tap", (x, y))

    def swipe(self, x1, y1, x2, y2, ms):
        self._send("swipe", (x1, y1, x2, y2, ms))


@contextlib.contextmanager
def _output_to(path):
    """The process's own stdout and stderr (file descriptors 1 and 2) go to the file for the block, so a child
    started in it writes there: AdbAutoPlayer's navigation prints a line per screen it places."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(1), os.dup(2)
    try:
        with open(path, "ab") as sink:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
        yield
    finally:
        for descriptor, keep in zip((1, 2), saved):
            os.dup2(keep, descriptor)
            os.close(keep)


def look_before_nav(plan, matcher, folder, say):
    """No navigation while the client shows what it would press (module docstring): `Stop(21)`, or `Stop(24)` when the
    look cannot be made. Nothing for a route with no `nav:` start."""
    if not plan.destination:
        return
    screen = Shots(plan.route, matcher, folder, "before-nav.png")
    try:
        shown = screen.look(plan.before_nav)
    except routes.DeviceError as exc:
        raise Stop(routes.DEVICE, str(exc)) from None
    seen = [name for name in plan.before_nav if name in shown]
    say("look before nav: " + (", ".join(seen) or "nothing"))
    if seen:
        raise Stop(routes.PURCHASE, f"{seen[0]} shows before the navigation: AdbAutoPlayer's navigation presses such a "
                                    f"button whatever the dialog asks; nothing was sent; screenshot: {screen.file}")


def navigate(plan, folder, say):
    """E: AdbAutoPlayer's own navigation to the route's start. `Stop(20)` for any exit but 0."""
    if not plan.destination:
        return
    argv = ["tools.autoplay", "nav", plan.destination, "--online"]
    if plan.config is not None:
        argv += ["--config-dir", str(plan.config)]
    with _output_to(folder / "nav.txt"):
        code = srv_run.py(*argv, timeout=NAV_SECONDS)
    ended = f"gave no answer in {NAV_SECONDS} s" if code is None else f"ended with exit {code}"
    say(f"nav {plan.destination}: {ended}")
    if code != 0:
        raise Stop(routes.SCREEN, f"the navigation to {plan.destination} {ended}; its output: {folder / 'nav.txt'}")


def play(plan, stream, panels_at_start, matcher, folder, say):
    """F: the engine on the real screen, input and capture. Returns (the engine's Result, the (shown, maximum) the
    gate last got or None, the lines of `tools.played`, the newest screenshot or None)."""
    route = plan.route
    screen = Shots(route, matcher, folder)
    state = SimpleNamespace(shown=None, played=[])

    def log(line):
        say(line)
        kind, _, rest = line.partition(" ")
        if kind == "look" and screen.png is not None:   # the engine's line `look <step id>: <screens>`
            (folder / (rest.partition(":")[0] + ".png")).write_bytes(screen.png)

    def guard(step, _battles):
        seen = stream.read()
        why = stream.other_account()
        if why:
            return EXIT_OTHER, why
        if any(not event.ms for event in seen.panels + seen.battles):
            return routes.DATA, ("a panel reply or a battle in the capture has no server time: which is newest is "
                                 "not known")
        answer, shown, most = macro_stream.gate(seen, panels_at_start, stream.shown)
        state.shown = None if shown is None else (shown, most)
        say(f"gate {step.id}: " + (answer[1] if answer else f"shown {shown} of {most}"))
        return answer

    def after(_battles):
        try:
            stream.read()
            battles, panels, skipped = played.read_events([stream.folder], stream.pool, stream.key, route.mode)
            lines = []
            code = played.report(battles, panels, skipped, 1, route.mode, plan.name, plan.uid, plan.table,
                                 plan.teams, out=lines.append)
        except (routes.DeviceError, routes.StreamError):
            raise
        except Exception as exc:   # the attempt is used: a clean stop with the reason, not a traceback
            return routes.DATA, f"the battle could not be compared with --want ({type(exc).__name__}: {exc})"
        state.played = lines
        for line in lines:
            say("played: " + line)
        if code == played.EXIT_DIFFERS:
            return EXIT_WANT, "the formation sent differs from --want"
        if code == played.EXIT_OTHER:
            return EXIT_OTHER, f"the newest battle in the capture is not of {plan.name}"
        if code:
            return routes.DATA, "the battle is not in the capture"
        return None

    result = routes.run(route, screen, Inputs(), stream, Clock(), plan.limits, guard=guard,
                        after=after if plan.teams is not None else None, log=log)
    say("timing: " + "; ".join(
        f"{what} {len(took)}, slowest {max(took, default=0):.1f} s"
        for what, took in (("looks", screen.seconds), ("peeks", stream.seconds), ("rule child", stream.rule_seconds))))
    return result, state.shown, state.played, screen.png


def live(plan, names):
    """B to F, and the lines of the run. `names`: the serials `clean` knows."""
    route = plan.route
    with live_lock(plan.name):
        check_device(plan)
        stream, panels_at_start = open_capture(plan)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        folder = paths.ensure_outside_repo(plan.work / "macros" / "runs" / f"{stamp}-{route.name}-{plan.name}")
        folder.mkdir(parents=True, exist_ok=True)
        began = time.monotonic()
        with open(folder / "log.txt", "w", encoding="utf-8", newline="\n") as log_file:
            def say(line):
                log_file.write(f"{time.monotonic() - began:8.1f} {clean(line, names)}\n")
                log_file.flush()

            say(asked_line(plan))
            try:
                try:
                    matcher = Matcher(plan.templates, plan.python)
                except MatcherError as exc:
                    raise Stop(routes.DEVICE, f"matcher: {exc}") from None
                with matcher:
                    look_before_nav(plan, matcher, folder, say)
                    navigate(plan, folder, say)
                    result, shown, played_lines, png = play(plan, stream, panels_at_start, matcher, folder, say)
            except Interrupted as exc:
                say(exc.reason)
                tell(f"log: {folder / 'log.txt'}", names, quiet=True)
                raise
            except Stop as stop:
                say(f"stop: {stop.reason} (exit {stop.code})")
                raise
    ids = [step.id for step in route.steps]
    done = ids.index(result.step) if result.step else len(ids)
    quiet = result.code == EXIT_SIGNAL
    lines = [f"route {route.name} on {plan.name}: {done} of {len(ids)} steps, {result.inputs} inputs, "
             f"{result.battles} battles"]
    if result.step:
        line = f"stopped at {result.step}: {result.reason} (exit {result.code})"
        if png is not None:
            (folder / "stop.png").write_bytes(png)
            line += f"; screenshot: {folder / 'stop.png'}"
        lines.append(line)
    if shown is not None:
        lines.append(f"free attempts shown by the client's rule: {shown[0]} of {shown[1]}")
    lines.append(f"log: {folder / 'log.txt'}")
    for line in lines + played_lines:
        tell(line, names, quiet=quiet)
    return result.code


def run_route(args):
    names = device_names()
    try:
        plan = prepare(args.parser, args)
    except Stop as stop:
        return _usage(clean(stop.reason, names))
    if args.dry:
        for line in dry_lines(plan):
            tell(line, names)
        return 0
    with signals_stop():
        try:
            return live(plan, names)
        except Stop as stop:
            tell(f"tools.macro: {stop.reason} (exit {stop.code})", names, "stderr")
            return stop.code
        except Interrupted as exc:
            tell(f"tools.macro: {exc.reason} (exit {exc.code})", names, "stderr", quiet=True)
            return exc.code


# ------------------------------------------------------------------------------------------------------------ main

def build_parser():
    ap = _Parser(prog="python -m tools.macro", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    one = sub.add_parser("crop", help="cut a template from a screenshot into TEMPLATES/gamelab/")
    one.add_argument("shot", metavar="SHOT", help="a 1080x1920 screenshot in the work folder (may start with WORK/)")
    one.add_argument("name", metavar="NAME", help="the template's name, [a-z0-9_]+")
    for letter in "xywh":
        one.add_argument(letter, metavar=letter.upper(), type=int)
    one.add_argument("--force", action="store_true", help="replace an existing template")
    one.set_defaults(run=crop)
    two = sub.add_parser("check", help="match every screen of a route on every labelled screenshot")
    two.add_argument("route", metavar="ROUTE", help="a name under tools/macros/, or a path to a .toml")
    two.add_argument("--labels", metavar="FILE", default=None,
                     help="the labels file (default WORK/macros/shots/<route>/labels.txt)")
    two.set_defaults(run=check)
    three = sub.add_parser("run", help="walk a route on the account's client; --dry checks the usage and sends nothing")
    three.add_argument("route", metavar="ROUTE", help="a name under tools/macros/, or a path to a .toml")
    accounts.add_argument(three)
    three.add_argument("--attempts", metavar="N", type=_attempts, action=accounts._Once, default=None,
                       help=f"battles the run may send, 0 to {MAX_ATTEMPTS} (default 0: stop before the spending tap)")
    three.add_argument("--want", metavar="FILE", type=_work_arg, default=None,
                       help="a result file or --teams file the formation sent must equal (tools.played)")
    three.add_argument("--config-dir", metavar="DIR", type=_work_arg, default=None,
                       help="AdbAutoPlayer settings folder of the account's device (default WORK/adbautoplayer/config)")
    three.add_argument("--seconds", metavar="S", type=_seconds, action=accounts._Once, default=None,
                       help=f"the time budget of the engine, 1 to {MAX_SECONDS} (default {SECONDS_BASE} plus "
                            f"{SECONDS_EACH} for each attempt, at least one)")
    three.add_argument("--dry", action="store_true", help="stop after the usage checks: no adb, no child, no lock")
    three.set_defaults(run=run_route, parser=three)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
