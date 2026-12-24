"""Game routes (ENV-4 part 3): the route file's loader, and the engine that walks a route on the client.

Why: a route through the game's screens was played by hand, one screenshot and one tap per tool call (ENV-4).
AGENTS.md, "Scripts before agents", asks for a command instead, and sets its rules: a script stops when it is
unsure, every tap has a check before it and after it, a script never buys, hires or spends, and
plays free attempts only. Those rules are all in this module, so it is pure: no adb, no subprocess, no device and no
file but the one `load` is handed. The screenshot matcher, the adb input, the capture reader and the clock are passed
to `run` as objects, and the tests pass fakes (tests/test_macro.py).

What the module enforces:

- **A check before every tap** (`expect`) **and after it** (`then`, a screen, or `reply`, a count read from the
  capture that must rise). The loader refuses a tap with neither ("a blind tap"). `then` must be false before the
  tap, or the check after it could not fail: the loader refuses a `then` screen that is in the step's own `expect`
  or `need`, and a look before the tap that already shows a `then` screen stops the run.
- **The look that justifies an input is the last thing done before it.** A tap step first looks until its screens
  show (the sighting), then makes its slow calls (the capture count, the guard), and then takes one more look: the
  tap look. Why: a tap on the sighting alone can land on a purchase screen that came up while the counter child
  ran (3.7 s, MEASURED, 2 runs), and nothing has seen that screen. The tap look is one look, not a wait: a screen that
  changed with no input from the route stops the run.
- **That look is fresh.** It may be at most `Limits.look_age` seconds old when the tap or the swipe goes out,
  counted from before the screenshot was asked for; an older one stops with `DEVICE`, so a screenshot that hangs
  cannot justify an input.
- **`settle` is a wait and proves nothing.** It is the time before the first look after a tap or a swipe; no rule
  rests on it. What says that a tap worked is `then` or `reply`.
- **More than one thing on the screen before an input** (`need`, ENV-4 part 3 step 13b). A step counts as seen only
  when one of its `expect` screens and every one of its `need` screens show in the same look; until then it keeps
  looking, and at `timeout` it stops with `SCREEN` and no input. Why: a button can show whether or not the screen
  behind it is ready (the Battle button shows over a field with no team as well), and a halt on "the bad sign
  shows" cannot see a state that has no sign of its own. `need` asks for the good sign instead.
- **Never a second tap for one step.** When `then` does not show or the count does not rise, the run stops: a
  second tap can land on a screen that has already changed.
- **Stops wherever they show.** Every look also asks for the route's `forbidden` screens (purchase prompts: exit
  `PURCHASE`) and `halt` screens (exit `SCREEN`); either stops the run before the next input, also when the expected
  screen shows in the same look, and also in the looks made while a tap's reply or `then` screen is awaited.
- **Nothing is spent unless asked.** At most one step may carry `spends = true`. Between its sighting and its tap
  look the engine asks `guard`, and with `Limits.attempts` below 1 (the default is 0) it returns `OK` after the tap
  look without tapping.
- **A tap that spends nothing may need the gate too** (`guarded = true`, ENV-4 part 3 step 19). The engine asks `guard`
  for a guarded step as for the one that spends, between its sighting and its tap look, with `Limits.attempts` 0 too.
  Why: the client decides before the Battle button. The button that opens the formation screen offers to buy an
  attempt when the client's count is 0 (READ IN CODE, the hot-update pack's `hu_game_module8.lua`:
  `TryEnterPrepareView`, `TryBuyTicketsThenEnterPrepare`), and a run without this gate leaves that offer on the
  screen.
- **A stop says what became of the attempt.** From just before the spending tap is sent a stop's reason ends with
  "the attempt may have been used", and from its reply to the end of the pass with "the attempt was used".
  `Result.battles` counts the replies seen, not the passes that ended.
- **A signal is a stop like any other.** The caller's signal handler may raise `Halt` at any moment; `run` turns it
  into a `Result`, so the reason, the attempt note and the log's last line are there too. It is a `BaseException`, so
  no `except Exception` on the way swallows it.
- **A screen is not proof.** A step that spends needs `reply`: only the capture's count says the battle was sent.
- **Budgets.** `Limits.seconds` at every look and `Limits.inputs` before every tap or swipe stop with `BUDGET`.

The default waits follow AdbAutoPlayer's own defaults (READ IN CODE,
third_party/adb_auto_player/models/pydantic/app_settings.py:109-128: `template_timeout` 10 s, `action_delay` 1 s).
The route format and the names below are the contract between the modules (ENV-4 part 3);
`tools/macro.py` supplies the real screen, device and stream.

Route file (hand-written; names, numbers and points only, never an image):

    route = "name"                 # equals the file stem
    mode = 94                      # battle mode whose battles the capture counts
    size = [1080, 1920]
    start = "nav:battle_modes_screen"   # optional: "" or nav:<destination>
    forbidden = ["purchase"]       # screens that stop with PURCHASE; not empty when a step taps or scrolls
    halt = ["field_empty"]         # optional: screens that stop with SCREEN
    again = "begin"                # the step a further attempt starts from; "" or absent when no step spends

    [screen.mode_card]
    any = ["gamelab/dream_hunt_card"]   # template names; the screen shows when any hits
    threshold = 0.9                # optional, 0.5 to 1.0
    region = [0.0, 0.1, 1.0, 0.9]  # optional: x0, y0, x1, y1 as fractions of the screen

    [[step]]
    id = "card"
    expect = ["mode_card"]         # screens, any of; `timeout` (1 to 600 s, default 10)
    need = ["team_shown"]          # optional, on any step: screens that must all show in the same look as expect
    tap = "match"                  # or [x, y]; "match" is the centre of the first screen of expect that shows
    then = ["hunt_main"]           # screens, any of, after the tap, none of them in expect or need; `then_timeout`
    reply = "panel"                # a capture signal whose count must rise; `reply_timeout` (default 20)
    # also for a tap: settle (0 to 10 s before the first look after the tap, default 1), spends = true,
    # guarded = true (the caller's guard is asked before this tap, as before the one that spends)
    # a seek instead of a tap: scroll = [x1, y1, x2, y2, ms], on = [screens], repeat = 1..10
    # neither: the step only waits for expect
"""
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

OK = 0
SCREEN = 20    # a screen expected was not seen, or a halt screen showed
PURCHASE = 21  # a forbidden screen showed
DATA = 22      # the capture did not say what the route needs
BUDGET = 23    # seconds or inputs
DEVICE = 24    # the screenshot or the input failed, or the look before an input is too old


class RouteError(ValueError):
    """A route file that breaks a loader rule. The message names the step or key."""


class DeviceError(Exception):
    """The screenshot or the input failed. `run` stops with DEVICE."""


class StreamError(Exception):
    """The capture could not be read. `run` stops with DATA."""


class Halt(BaseException):
    """Raised by the caller's signal handler while `run` works: `run` stops with this code and reason."""

    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass(frozen=True)
class Screen:
    name: str
    any: tuple                 # template names
    threshold: float = 0.9
    region: tuple | None = None   # (x0, y0, x1, y1) as fractions of the screen


@dataclass(frozen=True)
class Step:
    id: str
    expect: tuple
    timeout: float = 10.0
    need: tuple = ()           # screens that must all show in the look that shows an expect screen
    tap: object = None         # None, "match" or (x, y)
    then: tuple = ()
    reply: str = ""
    settle: float = 1.0
    then_timeout: float = 10.0
    reply_timeout: float = 20.0
    spends: bool = False
    guarded: bool = False      # the guard is asked before this tap too
    scroll: tuple | None = None   # (x1, y1, x2, y2, ms)
    on: tuple = ()
    repeat: int = 0

    @property
    def kind(self):
        return "tap" if self.tap is not None else "seek" if self.scroll is not None else "wait"


@dataclass(frozen=True)
class Route:
    name: str
    mode: int
    size: tuple
    start: str
    forbidden: tuple
    halt: tuple
    again: str
    screens: tuple             # of Screen, in file order
    steps: tuple               # of Step, in file order


@dataclass(frozen=True)
class Limits:
    attempts: int = 0          # battles the run may send; 0 stops before the spending tap
    seconds: float = 900.0
    inputs: int = 40
    poll: float = 1.0          # between two looks
    stream_poll: float = 2.0   # between two reads of a capture count
    look_age: float = 3.0      # the greatest age of the look before an input, from before its screenshot


@dataclass(frozen=True)
class Result:
    code: int
    step: str                  # the step the run stopped at; "" when every step ran
    reason: str
    inputs: int
    battles: int               # battle replies seen


# ---------------------------------------------------------------------------------------------------------- loader

_TOP = ("route", "mode", "size", "start", "forbidden", "halt", "again", "screen", "step")
_NEEDED = ("route", "mode", "size", "forbidden", "screen", "step")
_SCREEN_KEYS = ("any", "threshold", "region")
_STEP_KEYS = ("id", "expect", "timeout", "need", "tap", "then", "reply", "settle", "then_timeout", "reply_timeout",
              "spends", "guarded", "scroll", "on", "repeat")
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_TEMPLATE = re.compile(r"[a-z0-9_]+(/[a-z0-9_]+)*")
_WORD = re.compile(r"[a-z_]+")
_START = re.compile(r"nav:[a-z_]+")


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _no_other_key(table, allowed, where):
    for key in table:
        if key not in allowed:
            raise RouteError(f"{where}: unknown key {key!r}")


def _screen_list(value, where, key, known, may_be_empty=False):
    if not isinstance(value, list) or not all(isinstance(name, str) for name in value):
        raise RouteError(f"{where}: {key} must be a list of screen names")
    if not value and not may_be_empty:
        raise RouteError(f"{where}: {key} is empty")
    for name in value:
        if name not in known:
            raise RouteError(f"{where}: {key} names the screen {name!r}, which is not defined")
    return tuple(value)


def _seconds(table, key, default, low, high, where):
    value = table.get(key, default)
    if not _number(value) or not low <= value <= high:
        raise RouteError(f"{where}: {key} must be a number from {low} to {high}, not {value!r}")
    return float(value)


def _inside(x, y, size):
    return 0 <= x < size[0] and 0 <= y < size[1]


def _screen(name, table):
    where = f"screen {name!r}"
    if not _NAME.fullmatch(name):
        raise RouteError(f"{where}: the name must match [a-z][a-z0-9_]*")
    if not isinstance(table, dict):
        raise RouteError(f"{where}: must be a table")
    _no_other_key(table, _SCREEN_KEYS, where)
    templates = table.get("any")
    if not isinstance(templates, list) or not templates:
        raise RouteError(f"{where}: any must be a non-empty list of template names")
    for template in templates:
        if not isinstance(template, str) or not _TEMPLATE.fullmatch(template):
            raise RouteError(f"{where}: any names the template {template!r}; "
                             "a name is [a-z0-9_]+ parts joined by /")
    threshold = table.get("threshold", 0.9)
    if not _number(threshold) or not 0.5 <= threshold <= 1.0:
        raise RouteError(f"{where}: threshold must be a number from 0.5 to 1.0, not {threshold!r}")
    region = table.get("region")
    if "region" in table:
        if not isinstance(region, list) or len(region) != 4 or not all(_number(v) for v in region):
            raise RouteError(f"{where}: region must be four numbers x0, y0, x1, y1")
        x0, y0, x1, y1 = region
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            raise RouteError(f"{where}: region needs 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1, not {region!r}")
        region = tuple(float(v) for v in region)
    return Screen(name, tuple(templates), float(threshold), region)


def _step(table, number, size, known, ids):
    where = f"step {number}"
    if not isinstance(table, dict):
        raise RouteError(f"{where}: must be a table")
    step_id = table.get("id")
    if not isinstance(step_id, str) or not _NAME.fullmatch(step_id):
        raise RouteError(f"{where}: id must match [a-z][a-z0-9_]*, not {step_id!r}")
    where = f"step {step_id!r}"
    if step_id in ids:
        raise RouteError(f"{where}: the id is used twice")
    _no_other_key(table, _STEP_KEYS, where)
    if "expect" not in table:
        raise RouteError(f"{where}: expect is missing")
    fields = {
        "id": step_id,
        "expect": _screen_list(table["expect"], where, "expect", known),
        "timeout": _seconds(table, "timeout", 10.0, 1, 600, where),
        "then_timeout": _seconds(table, "then_timeout", 10.0, 1, 600, where),
        "reply_timeout": _seconds(table, "reply_timeout", 20.0, 1, 600, where),
        "settle": _seconds(table, "settle", 1.0, 0, 10, where),
    }
    if "need" in table:
        fields["need"] = _screen_list(table["need"], where, "need", known)
        for name in fields["need"]:
            if name in fields["expect"]:
                raise RouteError(f"{where}: need names {name!r}, which is in expect too")
    if "tap" in table and "scroll" in table:
        raise RouteError(f"{where}: scroll with tap; a step taps or seeks, not both")
    if "tap" not in table:
        for key in ("then", "reply", "spends", "guarded", "settle"):
            if key in table:
                raise RouteError(f"{where}: {key} without tap")
    if "scroll" not in table:
        for key in ("on", "repeat"):
            if key in table:
                raise RouteError(f"{where}: {key} without scroll")

    if "tap" in table:
        tap = table["tap"]
        if tap != "match":
            if not isinstance(tap, list) or len(tap) != 2 or not all(_whole(v) for v in tap):
                raise RouteError(f"{where}: tap must be \"match\" or two whole numbers [x, y], not {tap!r}")
            if not _inside(tap[0], tap[1], size):
                raise RouteError(f"{where}: tap {tap!r} is outside the size {list(size)!r}")
            tap = tuple(tap)
        fields["tap"] = tap
        if "then" not in table and "reply" not in table:
            raise RouteError(f"{where}: a blind tap; it needs then or reply")
        if "then" in table:
            fields["then"] = _screen_list(table["then"], where, "then", known)
            for name in fields["then"]:
                for key in ("expect", "need"):
                    if name in fields.get(key, ()):
                        raise RouteError(f"{where}: then names {name!r}, which is in {key} too; the check after a tap "
                                         "must be able to fail")
        if "reply" in table:
            reply = table["reply"]
            if not isinstance(reply, str) or not _WORD.fullmatch(reply):
                raise RouteError(f"{where}: reply must be a word of [a-z_]+, not {reply!r}")
            fields["reply"] = reply
        if "spends" in table:
            spends = table["spends"]
            if not isinstance(spends, bool):
                raise RouteError(f"{where}: spends must be true or false, not {spends!r}")
            if spends and "reply" not in table:
                raise RouteError(f"{where}: spends needs reply; a screen is not proof that the battle was sent")
            fields["spends"] = spends
        if "guarded" in table:
            guarded = table["guarded"]
            if not isinstance(guarded, bool):
                raise RouteError(f"{where}: guarded must be true or false, not {guarded!r}")
            fields["guarded"] = guarded

    if "scroll" in table:
        scroll = table["scroll"]
        if not isinstance(scroll, list) or len(scroll) != 5 or not all(_whole(v) for v in scroll):
            raise RouteError(f"{where}: scroll must be five whole numbers x1, y1, x2, y2, ms")
        if not _inside(scroll[0], scroll[1], size) or not _inside(scroll[2], scroll[3], size):
            raise RouteError(f"{where}: scroll {scroll!r} has a point outside the size {list(size)!r}")
        if not 100 <= scroll[4] <= 3000:
            raise RouteError(f"{where}: the scroll time must be 100 to 3000 ms, not {scroll[4]!r}")
        fields["scroll"] = tuple(scroll)
        if "on" not in table or "repeat" not in table:
            raise RouteError(f"{where}: a seek needs on and repeat")
        fields["on"] = _screen_list(table["on"], where, "on", known)
        repeat = table["repeat"]
        if not _whole(repeat) or not 1 <= repeat <= 10:
            raise RouteError(f"{where}: repeat must be a whole number from 1 to 10, not {repeat!r}")
        fields["repeat"] = repeat
    return Step(**fields)


def loads(text, name):
    """The route in `text`, which must call itself `name`. Raises RouteError for every rule it breaks."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise RouteError(f"route {name!r}: not TOML: {exc}") from None
    for key in data:
        if key not in _TOP:
            raise RouteError(f"unknown top-level key {key!r}")
    for key in _NEEDED:
        if key not in data:
            raise RouteError(f"key {key!r} is missing")
    if data["route"] != name:
        raise RouteError(f"key 'route': {data['route']!r} is not the name {name!r}")
    mode = data["mode"]
    if not _whole(mode):
        raise RouteError(f"key 'mode': must be a whole number, not {mode!r}")
    size = data["size"]
    if not isinstance(size, list) or len(size) != 2 or not all(_whole(v) and v > 0 for v in size):
        raise RouteError(f"key 'size': must be two whole numbers above 0, not {size!r}")
    size = tuple(size)
    start = data.get("start", "")
    if not isinstance(start, str) or (start and not _START.fullmatch(start)):
        raise RouteError(f"key 'start': must be \"\" or nav: and a word of [a-z_]+, not {start!r}")

    tables = data["screen"]
    if not isinstance(tables, dict):
        raise RouteError("key 'screen': must be a table of screens")
    screens = tuple(_screen(screen_name, table) for screen_name, table in tables.items())
    known = {screen.name for screen in screens}

    rows = data["step"]
    if not isinstance(rows, list):
        raise RouteError("key 'step': must be a list of steps")
    if not rows:
        raise RouteError("key 'step': the list is empty")
    steps = []
    ids = []
    for number, table in enumerate(rows, 1):
        steps.append(_step(table, number, size, known, ids))
        ids.append(steps[-1].id)

    forbidden = _screen_list(data["forbidden"], "key 'forbidden'", "forbidden", known, may_be_empty=True)
    halt = _screen_list(data.get("halt", []), "key 'halt'", "halt", known, may_be_empty=True)
    for screen_name in forbidden:
        if screen_name in halt:
            raise RouteError(f"key 'halt': the screen {screen_name!r} is in forbidden too")
    if not forbidden and any(step.kind != "wait" for step in steps):
        raise RouteError("key 'forbidden': is empty, and a route that taps or scrolls must name its purchase screens")
    for step in steps:
        for key in ("expect", "need", "then", "on"):
            for screen_name in getattr(step, key):
                if screen_name in forbidden or screen_name in halt:
                    raise RouteError(f"step {step.id!r}: {key} names {screen_name!r}, a forbidden or halt screen")

    spenders = [index for index, step in enumerate(steps) if step.spends]
    if len(spenders) > 1:
        raise RouteError(f"step {steps[spenders[1]].id!r}: spends, and so does step {steps[spenders[0]].id!r}; "
                         "at most one step may")
    again = data.get("again", "")
    if not isinstance(again, str):
        raise RouteError(f"key 'again': must be a step id, not {again!r}")
    if not spenders:
        if again:
            raise RouteError("key 'again': must be \"\" when no step spends")
    elif again not in ids:
        raise RouteError(f"key 'again': {again!r} is not a step")
    elif ids.index(again) > spenders[0]:
        raise RouteError(f"key 'again': step {again!r} comes after the step that spends, {ids[spenders[0]]!r}")
    return Route(name, mode, size, start, forbidden, halt, again, screens, tuple(steps))


def load(path):
    """The route in the file `path`; its name is the file stem."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise RouteError(f"route {path.stem!r}: not TOML: {exc}") from None
    return loads(text, path.stem)


# ---------------------------------------------------------------------------------------------------------- engine

_MAYBE_USED = "the attempt may have been used"
_USED = "the attempt was used"


class _Stop(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code
        self.reason = reason


class _Run:
    def __init__(self, route, screen, device, stream, clock, limits, guard, after, log):
        self.route, self.screen, self.device, self.stream, self.clock = route, screen, device, stream, clock
        self.limits, self.guard, self.after, self.log = limits, guard, after, log
        self.began = clock.now()
        self.inputs = 0
        self.battles = 0
        self.step = None
        self.attempt = ""        # this pass's attempt: "", _MAYBE_USED (the tap is sent) or _USED (its reply is seen)
        self.looked = self.began   # the clock just before the last look

    def say(self, line):
        if self.log is not None:
            self.log(line)

    def look(self, names):
        """One screenshot: which of `names` show. A forbidden or halt screen stops the run, whatever else shows."""
        if self.clock.now() - self.began > self.limits.seconds:
            raise _Stop(BUDGET, f"more than {self.limits.seconds:g} s since the start")
        asked = list(dict.fromkeys(tuple(names) + self.route.forbidden + self.route.halt))
        self.looked = self.clock.now()
        shown = self.screen.look(asked)
        self.say(f"look {self.step.id}: " + (", ".join(name for name in asked if name in shown) or "nothing"))
        for name in self.route.forbidden:
            if name in shown:
                raise _Stop(PURCHASE, f"forbidden: {name}")
        for name in self.route.halt:
            if name in shown:
                raise _Stop(SCREEN, f"halt: {name}")
        return shown

    def wait(self, names, timeout):
        """The first look within `timeout` seconds that shows one of `names`, or None."""
        since = self.clock.now()
        while True:
            shown = self.look(names)
            if any(name in shown for name in names):
                return shown
            if self.clock.now() - since >= timeout:
                return None
            self.clock.sleep(self.limits.poll)

    def before_input(self):
        """The budget, and the age of the last look: the one that justifies the input."""
        if self.inputs >= self.limits.inputs:
            raise _Stop(BUDGET, f"the limit of {self.limits.inputs} inputs is reached")
        age = self.clock.now() - self.looked
        if age > self.limits.look_age:
            raise _Stop(DEVICE, f"the look before the input of {self.step.id} is {age:g} s old; "
                                f"the limit is {self.limits.look_age:g} s")

    def not_yet(self, step, shown):
        """A `then` screen in a look that justifies the tap: the check after the tap could not fail."""
        for name in step.then:
            if name in shown:
                raise _Stop(SCREEN, f"{name} already shows before the tap of {step.id}")

    def wait_step(self, step):
        """The first look within the step's timeout that shows an `expect` screen and every `need` screen. For a tap
        step it is the sighting, and no `then` screen may show in it."""
        since = self.clock.now()
        while True:
            shown = self.look(step.expect + step.need + step.then)
            seen = any(name in shown for name in step.expect)
            missing = [name for name in step.need if name not in shown]
            if seen and not missing:
                self.not_yet(step, shown)
                return shown
            if self.clock.now() - since >= step.timeout:
                if seen:
                    raise _Stop(SCREEN, f"needs {', '.join(missing)}: not seen in {step.timeout:g} s")
                raise _Stop(SCREEN, f"none of {', '.join(step.expect)} showed in {step.timeout:g} s")
            self.clock.sleep(self.limits.poll)

    def seek_step(self, step):
        swipes = 0
        since = self.clock.now()
        while True:
            shown = self.look(step.expect + step.need + step.on)
            seen = any(name in shown for name in step.expect)
            missing = [name for name in step.need if name not in shown]
            if seen and not missing:
                return
            if not seen and any(name in shown for name in step.on):   # an expect screen without its need: no swipe
                if swipes == step.repeat:
                    raise _Stop(SCREEN, f"none of {', '.join(step.expect)} showed after {swipes} swipes")
                self.before_input()
                self.device.swipe(*step.scroll)
                self.inputs += 1
                swipes += 1
                self.say(f"swipe {step.id}: " + ", ".join(str(v) for v in step.scroll))
                self.clock.sleep(step.settle)
                since = self.clock.now()
                continue
            if self.clock.now() - since >= step.timeout:
                if seen:
                    raise _Stop(SCREEN, f"needs {', '.join(missing)}: not seen in {step.timeout:g} s")
                raise _Stop(SCREEN, f"none of {', '.join(step.expect + step.on)} showed in {step.timeout:g} s")
            self.clock.sleep(self.limits.poll)

    def tap_look(self, step):
        """One more look after the slow calls, not a wait: the screen must be as the sighting left it."""
        shown = self.look(step.expect + step.need + step.then)
        changed = f"the screen changed before the tap of {step.id}: "
        if not any(name in shown for name in step.expect):
            raise _Stop(SCREEN, changed + f"none of {', '.join(step.expect)} shows")
        missing = [name for name in step.need if name not in shown]
        if missing:
            raise _Stop(SCREEN, changed + f"needs {', '.join(missing)}")
        self.not_yet(step, shown)
        return shown

    def tap_step(self, step):
        shown = self.wait_step(step)
        asks = (step.spends or step.guarded) and self.guard is not None
        if step.reply:
            before = self.stream.count(step.reply)
        if asks:
            answer = self.guard(step, self.battles)
            if answer is not None:
                raise _Stop(answer[0], answer[1])
        if step.reply or asks:   # a slow call was made: the sighting is old
            shown = self.tap_look(step)
        self.before_input()
        if step.spends and self.limits.attempts < 1:
            raise _Stop(OK, f"stopped before {step.id} as asked")
        if step.tap == "match":
            x, y = next(shown[name] for name in step.expect if name in shown)
        else:
            x, y = step.tap
        if step.spends:
            self.attempt = _MAYBE_USED      # before the call: a tap that fails may still have reached the client
        self.device.tap(x, y)
        self.inputs += 1
        self.say(f"tap {step.id}: {x}, {y}")
        self.clock.sleep(step.settle)
        if step.reply:
            since = self.clock.now()
            while self.stream.count(step.reply) <= before:
                self.look(step.then)
                if self.clock.now() - since >= step.reply_timeout:
                    raise _Stop(DATA, f"the count of {step.reply} did not rise in {step.reply_timeout:g} s "
                                      "after the tap")
                self.clock.sleep(self.limits.stream_poll)
            if step.spends:
                self.battles += 1
                self.attempt = _USED
        if step.then and self.wait(step.then, step.then_timeout) is None:
            raise _Stop(SCREEN, f"none of {', '.join(step.then)} showed in {step.then_timeout:g} s after the tap")

    def play(self):
        steps = self.route.steps
        ids = [step.id for step in steps]
        first = 0
        while True:
            self.attempt = ""
            for step in steps[first:]:
                self.step = step
                {"tap": self.tap_step, "seek": self.seek_step, "wait": self.wait_step}[step.kind](step)
            if not self.attempt:
                return
            answer = self.after(self.battles) if self.after is not None else None
            if answer is not None:
                raise _Stop(answer[0], answer[1])
            if self.battles >= self.limits.attempts:
                return
            first = ids.index(self.route.again)


def run(route, screen, device, stream, clock, limits, guard=None, after=None, log=None):
    """Walk `route` once, or `limits.attempts` times from its `again` step when a step spends.

    `screen.look(names) -> {screen name: (x, y)}` takes one screenshot; `device.tap(x, y)` and
    `device.swipe(x1, y1, x2, y2, ms)` send one input; `stream.count(signal) -> int` reads the capture;
    `clock.now()` and `clock.sleep(seconds)` are the time. `guard(step, battles)` is asked between the
    sighting and the tap look of every step that spends or is guarded, and gets that step; `after(battles)` is asked
    after each pass that sent the spending tap and saw its reply; either stops the run by returning `(code, reason)`.
    `log`, when given, gets one line per look, input and stop. A DeviceError from any of them stops with DEVICE, a
    StreamError with DATA, a Halt with its own code. Returns a Result; never raises for a stop.
    """
    state = _Run(route, screen, device, stream, clock, limits, guard, after, log)
    try:
        state.play()
    except (_Stop, Halt) as stop:
        code, reason = stop.code, stop.reason
    except DeviceError as exc:
        code, reason = DEVICE, f"device: {exc}"
    except StreamError as exc:
        code, reason = DATA, f"capture: {exc}"
    else:
        state.say(f"done: {state.inputs} inputs, {state.battles} battles")
        return Result(OK, "", "done", state.inputs, state.battles)
    if state.attempt:
        reason += "; " + state.attempt
    step_id = state.step.id if state.step is not None else ""
    state.say(f"stop {step_id}: {reason} (code {code})")
    return Result(code, step_id, reason, state.inputs, state.battles)
