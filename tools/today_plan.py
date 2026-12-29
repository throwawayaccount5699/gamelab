"""Which open target of the day sheet gets which run on the PC, in the order they are to be played (OPT-75).

Why: the sheet says which targets have no current team; until now a person turned that into runs, with dates, floors and file names
typed by hand. `plan` does it from the joined rows (`gamelab.web.today.join`), so a run is never of a passed day. How a mode is
searched changes from day to day, so no mode is known here: it stands in the settings file as recipes, which a person writes from
what the maintainer decided. The planner fills in what nobody should type and decides no size, no start and no stop rule.

It adds no state: it reads `row["state"]` and the floor in `row["stop"]`.

- **A target** is `DATE/MODE/UNIT`. A Dream Realm row is two, its level and the one that a kill opens (`L1`, `L2`).
- **A recipe** (settings version 2, `_check_recipe`) is one command line of `scripts/pc.py start`, for the targets of its `mode`, its
  `unit` pattern and the states in `when`: `stale`, `missing`, `unfinished`, and for the class `long` `ready` too, which is an improvement
  run. An element of `argv` that is `{folders}` or `{login}` becomes the folders, or `--account-from FOLDER` when the login is in a
  session folder. In any other, `{key}` is `acct`, `date`, `name`, `out_root`, `best` (the target's saved team), `budget` (`rate` x 60 x
  minutes, down to a hundred), `file` and `stem` (of `each`), `from` and `to` (the floor it stops at, else its first open one, and the last
  one, `span` floors at most), or a number or text of the row. A key that has no value is no run, with the reason.
- An element `{files:PATTERN}` becomes every file that PATTERN (with keys) finds below the work folder, in name order. With no file it is left
  out, and so is an option that had nothing but such lists: `--library {files:...}` is gone, not empty. A flag without a value
  right before a list is taken for its option, so a list goes right after its own.
- `login` pins a session folder below the work folder: `{login}` names it instead of the plan's, whatever login is newer. `cut` says what the
  runner does with a run that died: `resume` it, or fetch what it has and let the `next` attempt, under a new name, find its files.
- `each` is a pattern below the work folder: one run for each file it finds. `after` names a recipe that needs a `done` run first, of the
  same target; or of the same day when that one has `"mode": null`, a check of no target, which is planned only when it is needed.
- **The order**: a run already begun; today before tomorrow, which waits until today has none left; improvement runs last; the earlier close;
  `must` before `long`; the shorter one; the settings' order. A target closes at the row's `closes`, or at the coming 00:00 UTC when
  tomorrow's rows do not have it (`_close`). A run of today ends 10 minutes before that: else it is shortened, down to `min_minutes`, when it
  has a `rate`, or not begun. A `long` run that would still be going at the next daily login waits.
- **Again** only when it can help: the ledger's runs are counted by target, recipe, start file and roster (without a roster key, login), those of a pinned
  recipe by its login folder instead of the roster.
  None when they reach `runs`, when the last one changed nothing, failed or was stopped; one that was cut only counts. So a start that
  gave nothing stops no other.
- **Runs made by hand** are tickets of `scripts/pc.py` (`WORK/pc-runs/NAME`) that the ledger does not have. One plays a target of a recipe when
  it has the recipe's module, words before the first option and account, the same value for each option that the recipe fills from the
  date and the row alone, the recipe's own words (`--search climb`; its numbers say only how long), and a budget that is not 0 (`_plays`).
  One without such an option (a climb of the default level) is not recognized. While it is not fetched, the recipe gives the target no run.
  When it is fetched, ended well and had the same start as a file of `each`, whatever the file's name, it counts as one run of that file.
  A ticket does not say of which login it was, so after a change of the roster that start is not searched again on that day.

Standard library only, no clock. The files are read by `read_settings` and `read_ledger`, which raise ValueError with a sentence.
"""
import datetime
import fnmatch
import hashlib
import json
import math
import pathlib
import re

VERSION = 1  # of the ledger and the plan
SETTINGS = 2
RUNS = ("stale", "missing", "unfinished")
LIVE = ("starting", "running")
OUTCOMES = (*LIVE, "done", "failed", "stopped", "cut")  # cut: it died, and what it had was fetched
CLASSES = ("must", "long")
TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
KEY = re.compile(r"\{([a-z_]+)\}")
WHOLE = ("{folders}", "{login}")  # they become several elements
FILES = re.compile(r"\{files:(.*)\}", re.DOTALL)  # so does an element of this form
NUMBER = re.compile(r"-?[0-9.]+")
OPTION = re.compile(r"--?[A-Za-z]")
LONGEST = 41  # characters of a run's name, a rule of scripts/pc.py
PER_RUN = {"name", "out_root", "best", "budget", "file", "stem", "from", "to"}  # keys that say how a target is played, not which one it is
MARGIN = 10  # minutes between a run's end and its target's close
START = {"--unchecked": False, "--audit": False, "--canary": True, "--needs": True, "--adopt": True}  # of pc.py start: takes a value
NEEDED = {"id", "mode", "argv", "decided", "class", "minutes", "runs"}
OPTIONAL = {"unit", "when", "each", "after", "rate", "min_minutes", "span", "tree", "pc", "start", "cut", "login"}


class _NoRun(Exception):
    """Why a recipe gives a target no run."""


def _read(path, what, version):
    """The JSON object of `version` in `path`, None without the file."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as e:
        raise ValueError(f"{what} cannot be read ({type(e).__name__})") from None
    if not isinstance(doc, dict) or doc.get("version") != version:
        raise ValueError(f"{what} is not of version {version}")
    return doc


def _strings(x):
    return isinstance(x, list) and all(isinstance(s, str) for s in x)


def _whole(x):
    return type(x) is int and x >= 0


def _text(x):
    return isinstance(x, str) and x != ""


def _keys(texts):
    return {key for text in texts for key in KEY.findall(text)}


def _check_start(options):
    """What is wrong with the options for `pc.py start`, "" when nothing is."""
    rest = iter(options)
    for option in rest:
        if option not in START:
            return f"`start` cannot hold {option}"
        if START[option]:
            value = next(rest, "")
            if not value or value.startswith("-"):
                return f"{option} in `start` needs a value"
    return ""


def _outside(path):
    parts = path.replace("\\", "/").split("/")
    return parts[0] == "" or ":" in parts[0] or ".." in parts


def _check_pattern(what, pattern):
    """What is wrong with a pattern below the work folder, "" when nothing is."""
    if not pattern.strip():
        return f"{what} has no pattern"
    if _outside(pattern):
        return f"{what} leads out of the work folder"
    if any("**" in part and part != "**" for part in pattern.replace("\\", "/").split("/")):
        return f"{what} has a ** that is not a whole part of the path"
    return ""


def _check_recipe(r):
    """What is wrong with a recipe, "" when it can be used. Its decision is looked at when it is needed (`_decided`)."""
    if not NEEDED <= set(r) <= NEEDED | OPTIONAL:
        wrong = sorted(NEEDED - set(r)) or sorted(set(r) - NEEDED - OPTIONAL)
        return f"{'it lacks' if NEEDED - set(r) else 'it has unknown keys:'} {', '.join(wrong)}"
    if not (r["mode"] is None or _text(r["mode"])) or r["class"] not in CLASSES or not _whole(r["minutes"]) or not _whole(r["runs"]):
        return "it needs `mode` (a name or null), `class` (must or long), `minutes` and `runs`"
    if r["mode"] is None:
        if {"unit", "when", "each"} & set(r):
            return "a check (`mode` null) has no `unit`, `when` or `each`"
    elif not _strings(r.get("when")) or not r["when"] or not set(r["when"]) <= {*RUNS, "ready"}:
        return f"`when` is a list of {', '.join(RUNS)} and ready"
    elif "ready" in r["when"] and r["class"] != "long":
        return "only a recipe of the class long may be for `ready`"
    if not all(_text(r[k]) for k in ("unit", "each", "after", "tree") if k in r) or r.get("pc", "own") not in ("own", "tree"):
        return "`unit`, `each`, `after` and `tree` are texts, and `pc` is own or tree"
    if not _strings(r["argv"]) or not r["argv"] or not re.fullmatch(r"[a-z_][a-z0-9_.]*", r["argv"][0]) or not _strings(r.get("start", [])):
        return "`argv` is a list of texts that begins with a module, and `start` one of options"
    if _check_start(r.get("start", [])):
        return _check_start(r["start"])
    if r.get("cut", "resume") not in ("resume", "next"):
        return "`cut` is resume or next"
    if "login" in r and (not _text(r["login"]) or _outside(r["login"])):
        return "`login` is a folder below the work folder"
    if "login" in r and "{login}" not in r["argv"]:
        return "it has a `login`, and `argv` has no {login}"
    lists = [m[1] for m in map(FILES.fullmatch, r["argv"]) if m]
    filled = [a for a in r["argv"] if a not in WHOLE and not FILES.fullmatch(a)] + r.get("start", []) + lists
    if any(whole in text for whole in (*WHOLE, "{files:") for text in [*filled, r.get("each", "")]):
        return "{folders}, {login} and {files:PATTERN} stand alone, as an element of `argv`"
    if any(c in KEY.sub("", text) for text in [*filled, r.get("each", "")] for c in "{}"):
        return "a brace that is not part of a {key}"
    for pattern in lists:
        if _check_pattern("{files:}", pattern):
            return _check_pattern("{files:}", pattern)
    if "each" in r:
        if _check_pattern("`each`", r["each"]):
            return _check_pattern("`each`", r["each"])
        if _keys([r["each"]]) & {"name", "budget", "file", "stem"}:
            return "`each` cannot be made from the run it is to give"
    elif _keys(filled) & {"file", "stem"}:
        return "{file} and {stem} need `each`"
    if "span" in r and (not _whole(r["span"]) or not r["span"]):
        return "`span` is a number of floors"
    if "budget" not in _keys(filled):
        return "`rate` and `min_minutes` are for a {budget}, and `argv` has none" if {"rate", "min_minutes"} & set(r) else ""
    if type(r.get("rate")) not in (int, float) or not math.isfinite(r["rate"]) or r["rate"] <= 0:
        return "{budget} needs a `rate`, in battles a second"
    if not _whole(r.get("min_minutes", 0)) or r.get("min_minutes", 0) > r["minutes"]:
        return "`min_minutes` is a number up to `minutes`"
    if not _budget(r, r.get("min_minutes", r["minutes"])):  # 0 is a budget with a meaning of its own
        return "its `rate` gives a {budget} below 100 in the time it may have"
    return ""


def read_settings(path):
    """The settings file, None without one."""
    doc = _read(path, "the settings file", SETTINGS)
    if doc is None:
        return None
    more = sorted(set(doc) - {"version", "tree", "folders", "workers", "login", "recipes", "starts"})
    if more:
        raise ValueError(f"the settings file has unknown keys: {', '.join(more)}")
    if not _strings(doc.get("folders")) or not doc["folders"] or not _text(doc.get("tree")) or not isinstance(doc.get("recipes"), list):
        raise ValueError("the settings file needs `tree`, `folders`, a list of names, and `recipes`, a list")
    if doc.get("login") is not None and not (isinstance(doc["login"], str) and TIME.fullmatch(doc["login"])):
        raise ValueError("the settings file's `login` is not HH:MM")
    starts = doc.get("starts")
    if starts is not None and not (isinstance(starts, dict) and set(starts) == {"share"} and _whole(starts["share"]) and starts["share"]):
        raise ValueError("the settings file's `starts` is not {\"share\": K} with K of 1 or more")
    known = {}
    for r in doc["recipes"]:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not re.fullmatch(r"[a-z0-9]{1,8}", r["id"]):
            raise ValueError("a recipe of the settings file has no `id` of 1 to 8 of a-z and 0-9")
        if r["id"] in known:
            raise ValueError(f"the settings file has two recipes {r['id']}")
        if _check_recipe(r):
            raise ValueError(f"recipe {r['id']} of the settings file: {_check_recipe(r)}")
        known[r["id"]] = r
    for r in doc["recipes"]:
        seen, at = [r["id"]], r
        while "after" in at:
            before = known.get(at["after"])
            if before is None:
                raise ValueError(f"recipe {at['id']} of the settings file is `after` {at['after']}, which is not there")
            if before["id"] in seen:
                raise ValueError(f"the settings file has recipes that wait for each other: {', '.join(seen)}")
            if before["mode"] != at["mode"] and before["mode"] is not None:
                raise ValueError(f"recipe {at['id']} of the settings file is `after` {before['id']}, which never has its target")
            seen, at = [*seen, before["id"]], before
    return doc


def read_ledger(path):
    """The runs of the ledger file, [] without one."""
    doc = _read(path, "the ledger", VERSION)
    if doc is None:
        return []
    runs = doc.get("runs")
    if not isinstance(runs, list) or not all(
            isinstance(r, dict) and isinstance(r.get("name"), str) and isinstance(r.get("target"), str) and r.get("outcome") in OUTCOMES
            and (r.get("login_ms") is None or _whole(r["login_ms"])) for r in runs):
        raise ValueError("the ledger has a run that cannot be used")
    return runs


def _decided(s):
    """What is wrong with the decision of a recipe, "" when it can be passed on."""
    try:
        text, date = s["decided"]
        datetime.date.fromisoformat(date)
        return "" if len(text.strip()) >= 10 else "its decision is shorter than 10 characters"
    except (KeyError, TypeError, ValueError, AttributeError):
        return "its decision is not a text and a date"


def _targets(rows):
    """[(the target's entry, its row, its battle)] of the first two days."""
    out = []
    for day, date in zip(("today", "tomorrow"), dict.fromkeys(r["date"] for r in rows)):
        for row in (r for r in rows if r["date"] == date and r["state"] is not None):
            battles = [(row, row["state"])]
            if row["mode"] == "dream-realm" and "why" not in row:
                battles = [(row, row.get("now", row["state"]))] + ([(row["next"], row["next"]["state"])] if row.get("next") else [])
            for battle, state in battles:
                unit = f"L{battle['level']}" if row["mode"] == "dream-realm" and "level" in battle else str(row.get("unit") or row.get("kind") or row["mode"])
                out.append(({"id": f"{date}/{row['mode']}/{unit}", "date": date, "day": day, "mode": row["mode"], "unit": unit,
                             "label": f"{row['mode']} {unit}", "state": state, "stop": (row.get("stop") or {}).get("floor"), "why": row.get("why", "")},
                            row, battle))
    return out


def _close(row, rows, now):
    """When (s) today's `row` closes, None when nothing says so: its `closes`, or the coming 00:00 UTC when tomorrow has no row of the same
    tower or phase (`unit`), or of the same battle group. For a tower of the day `closes` is the end of its season, so the earlier one
    counts. A sheet of one day, or a tomorrow that is not worked out, cannot say that the row goes on: then it counts as closing."""
    same = "unit" if row.get("unit") else "group"
    if any(r["date"] > row["date"] and r["mode"] == row["mode"] and "why" not in r and r.get(same) == row.get(same) for r in rows):
        return row.get("closes")
    midnight = (now // 86400 + 1) * 86400
    return min(row.get("closes") or midnight, midnight)


def _next_login(login, now):
    """The next time (s) of the daily login `HH:MM` (UTC) after `now`, None without one."""
    if login is None:
        return None
    at = now // 86400 * 86400 + int(login[:2]) * 3600 + int(login[3:]) * 60
    return at if at > now else at + 86400


def _tried(target, mine, limit):
    """Why the runs that a recipe had for a target leave it no further one, "" when they do not."""
    if not mine:
        return "" if limit else "0 of 0 runs used"
    last, at = mine[-1], f"stopped at floor {target['stop']}" if target["stop"] is not None else target["state"]
    if last["outcome"] in ("failed", "stopped"):
        return f"the last run {'failed' if last['outcome'] == 'failed' else 'was stopped'}, {at}"
    if len(mine) >= limit:
        return f"{len(mine)} of {limit} runs used, {at}"
    if last["outcome"] == "cut":  # the next one goes on from what it left
        return ""
    if last.get("after") is not None and last["after"] == last.get("before"):
        return f"the last run changed nothing, {at}"
    return ""


def _budget(recipe, minutes):
    return int(recipe["rate"] * 60 * minutes) // 100 * 100


def _fit(recipe, now, close, behind):
    """The minutes a run may have before `close`, when a run of `behind` minutes comes after it."""
    if close is None or now + (recipe["minutes"] + behind + MARGIN) * 60 <= close:
        return recipe["minutes"]
    left = (close - now) // 60 - MARGIN - behind
    if "rate" in recipe and left >= recipe.get("min_minutes", recipe["minutes"]):
        return left
    raise _NoRun(f"too late for its close at {datetime.datetime.fromtimestamp(close, datetime.timezone.utc):%H:%M} UTC")


def _fill(text, values):
    def one(m):
        if values.get(m[1]) is None:
            raise _NoRun("it has no usable saved team" if m[1] == "best" else f"its row has no `{m[1]}`")
        return str(values[m[1]])
    return KEY.sub(one, text)


def _command(argv):
    """(the words before the first option, {option: its values}) of a command line."""
    words, options = [], {}
    values = words
    for text in argv:
        if OPTION.match(text):
            option, given, text = text.partition("=")
            values = options.setdefault(option, [])
            if not given:
                continue
        values.append(text)
    return words, options


def _plays(ticket, recipe, values):
    """Whether a ticket is a run of the recipe for the target that `values` are of. Paths are not compared: a ticket has them relative to its tree."""
    def plain(texts):
        return [text for text in texts if "/" not in text and text != "--"]
    words, options = _command([a for a in recipe["argv"][1:] if a not in WHOLE and not FILES.fullmatch(a)])
    given, has = _command(ticket["arguments"])
    wanted = {o: texts for o, texts in options.items() if texts and not _keys(texts) & PER_RUN
              and (_keys(texts) or not any("/" in text or NUMBER.fullmatch(text) for text in texts))}
    if any("budget" in _keys(texts) and has.get(o) == ["0"] for o, texts in options.items()):
        return False  # it searched nothing
    try:
        return (ticket["module"] == recipe["argv"][0] and has.get("--acct") == [values["acct"]] and plain(given) == plain([_fill(w, values) for w in words])
                and all(o in has and plain(has[o]) == plain([_fill(text, values) for text in texts]) for o, texts in wanted.items()))
    except _NoRun:  # then the recipe has no run for the target either
        return False


def _name(target, recipe, stem, first, attempt):
    """`d<MMDD>-<id>-<unit>[-<stem>][-f<from>]-a<attempt>`, the day from the row. What is too long, or has other characters than a name may
    have, is cut and gets a digest."""
    head = f"d{target['date'][5:7]}{target['date'][8:10]}-{recipe['id']}"
    tail = (f"-f{first}" if first is not None else "") + f"-a{attempt}"
    whole = "".join(f"-{part.lower()}" for part in (target["unit"], stem) if part)
    plain = re.sub(r"[^a-z0-9]+", "-", whole)
    room = LONGEST - len(head) - len(tail)
    if plain != whole or stem != stem.lower() or len(whole) > room:
        plain = plain[:room - 5].rstrip("-") + "-" + hashlib.sha256(f"{target['unit']}/{stem}".encode()).hexdigest()[:4]
    return head + plain + tail


class _Planner:
    """The parts of one call of `plan` that every target needs."""

    def __init__(self, rows, settings, ledger, now, fixed, login, usable, find, roster_key, session, tickets, same):
        self.rows, self.settings, self.ledger, self.now, self.fixed, self.usable, self.find = rows, settings, ledger, now, fixed, usable, find
        self.login_ms, self.folder, _newest = login
        self.roster_key, self.session, self.same = roster_key, session, same
        self.by_hand = [t for t in tickets if t["name"] not in {r["name"] for r in ledger}]
        self.known = {r["id"]: r for r in settings["recipes"]}
        self.runs = []  # [(order, run)]
        self.checks = {}  # {target ID: its entry}, of the recipes without a mode

    def same_roster(self, entry):
        """Whether a run was made for the account as it is now: with the same login, or with another one of the same roster key."""
        return entry["login_ms"] == self.login_ms or bool(self.roster_key) and entry.get("roster_key") == self.roster_key

    def tries(self, target, recipe, variant=None):
        """The ledger's runs of the target by the recipe, and by one start file. An entry that names no recipe counts for each."""
        def same(entry):
            return entry.get("login_folder") == self.session(recipe["login"])[0] if "login" in recipe else self.same_roster(entry)
        return [r for r in self.ledger if r["target"] == target["id"] and same(r) and r.get("recipe", recipe["id"]) == recipe["id"]
                and (variant is None or r.get("variant", variant) == variant)]

    def wait(self, recipe, target, key):
        """Raise when the recipe that `recipe` is `after` has no `done` run yet. A check that is needed is planned here."""
        before = self.known[recipe["after"]]
        check = before["mode"] is None
        if check:
            target = self.check(before, target)
        if any(r["outcome"] == "done" and r.get("recipe") == before["id"] for r in self.tries(target, before)):
            return
        if not check:
            raise _NoRun(f"it waits for a run of {before['id']}")
        *place, behind = key  # a check that leaves no time for the run is of no use
        reasons = self.recipe(before, target, {}, {}, (*place, behind + recipe.get("min_minutes", recipe["minutes"])))
        raise _NoRun(f"its check {before['id']}: {reasons[0]}" if reasons else f"it waits for its check {before['id']}")

    def check(self, recipe, target):
        """The entry of a check of the target's day. The plan has it as a target, or the runner would take its day for over."""
        name = f"{target['date']}/check/{recipe['id']}"
        entry = {"id": name, "date": target["date"], "day": target["day"], "mode": "check", "unit": "", "label": f"check {recipe['id']}",
                 "state": "missing", "stop": None, "why": ""}
        if any(r["outcome"] == "done" for r in self.tries(entry, recipe)):
            entry["state"] = "done"
        return self.checks.setdefault(name, entry)

    def recipe(self, recipe, target, row, battle, key):
        """Plan the runs of one recipe for one target; the reasons of those that it does not get. `key` is (day, improvement,
        close, minutes of what waits for this run)."""
        if _decided(recipe):
            return [f"the settings cannot be used: {_decided(recipe)}"]
        floors = [f for f, _group in row.get("floors") or ()] or ([row["done"] + 1, row["cap"]] if {"done", "cap"} <= set(row) else [])
        values = {k: v for part in (row, battle) for k, v in part.items() if isinstance(v, str) or type(v) in (int, float)}
        values.update(self.fixed, date=target["date"])
        if floors:
            values["from"] = target["stop"] if target["stop"] is not None else floors[0]
            values["to"] = min(floors[-1], values["from"] + recipe["span"] - 1) if "span" in recipe else floors[-1]
        team = battle["team"].get("file") if isinstance(battle.get("team"), dict) else None  # a stage line has a list of heroes
        if team and self.usable(team):
            values["best"] = f"{self.fixed['out_root']}/{team}"
        files = [None]
        if "each" in recipe:
            try:
                files = self.find(_fill(recipe["each"], values))
            except _NoRun as e:
                return [str(e)]
            if not files:
                return ["its start file is not there"]
        by_hand = [t for t in self.by_hand if recipe["mode"] is not None and _plays(t, recipe, values)]
        reasons, stems = [], set()
        for file in files:
            stem = "" if file is None else pathlib.PurePath(file).stem
            try:
                if stem in stems:
                    raise _NoRun(f"two of its start files are called {stem}")
                stems.add(stem)
                self.one(recipe, target, {**values, "file": file, "stem": stem}, stem, key, by_hand)
            except _NoRun as e:
                reasons.append(str(e))
        return reasons

    def one(self, recipe, target, values, stem, key, by_hand):
        mine = self.tries(target, recipe, stem)
        taken = {run["name"] for _key, run in self.runs if run["target"] != target["id"] or run["kind"] != "check"}  # several may wait for a check
        live = next((r for r in reversed(mine) if r["outcome"] in LIVE and r["name"] not in taken), None)
        day, better, close, behind = key
        if live:
            minutes = live["minutes"] if _whole(live.get("minutes")) else recipe["minutes"]
        else:
            if target["state"] != "ready" and target["state"] not in RUNS:  # it had a run that has ended meanwhile
                raise _NoRun(self.nothing(target))
            waits = next((t["name"] for t in by_hand if t["fetched"] is None), None)
            if waits:
                raise _NoRun(f"{waits} plays it and is not fetched")
            mine = [{"outcome": "done"} for t in by_hand if t["fetched"] == "fetched" and self.started(t, recipe, values["file"])] + mine
            if _tried(target, mine, recipe["runs"]):
                raise _NoRun(_tried(target, mine, recipe["runs"]))
            minutes, end = _fit(recipe, self.now, close, behind), _next_login(self.settings.get("login"), self.now)
            if recipe["class"] == "long" and end is not None and self.now + minutes * 60 >= end:
                raise _NoRun("it would still be going at the next daily login")
        folder, wrong = self.session(recipe["login"]) if "login" in recipe else (self.folder, "")
        if wrong and not live:
            raise _NoRun(f"its login {recipe['login']} {wrong}")
        if "rate" in recipe:
            values["budget"] = _budget(recipe, minutes)
        attempt = 1 + sum(r["target"] == target["id"] for r in self.ledger)
        first = values.get("from") if "from" in _keys(recipe["argv"]) else None
        values["name"] = live["name"] if live else _name(target, recipe, stem, first, attempt)
        argv = self.arguments(recipe["argv"], values, folder)
        start = [_fill(text, values) for text in recipe.get("start", [])]
        if "after" in recipe and not live:
            self.wait(recipe, target, key)
        order = (not live, day, better, math.inf if close is None else close, CLASSES.index(recipe["class"]), minutes,
                 self.settings["recipes"].index(recipe))
        run = {"target": target["id"], "name": values["name"], "kind": target["mode"], "recipe": recipe["id"], "variant": stem, "class": recipe["class"],
               "minutes": minutes, "decided": list(recipe["decided"]), "tree": recipe.get("tree", self.settings["tree"]),
               "pc": recipe.get("pc", "own"), "start": start, "argv": argv,
               "cut": recipe.get("cut", "resume"), "login_folder": folder if "{login}" in recipe["argv"] else None}
        twin = next((x for x in self.runs if x[1]["name"] == run["name"]), None)  # a check that several recipes need
        if twin:
            order = min(order, twin[0])
            self.runs.remove(twin)
        self.runs.append((order, run))

    def started(self, ticket, recipe, file):
        """Whether a ticket had the start of `file`, in the option where the recipe has its `{file}`."""
        _words, has = _command(ticket["arguments"])
        return any(self.same(file, value) for option, texts in _command(recipe["argv"][1:])[1].items() if "file" in _keys(texts)
                   for value in has.get(option, ()))

    def arguments(self, texts, values, folder):
        """The command line of a recipe's `argv`."""
        argv, option, only_lists = [], None, False  # `option`: where the last one stands in `argv`; `only_lists`: it had nothing but empty lists
        for text in [*texts, None]:
            files = text and FILES.fullmatch(text)
            if files:
                found = self.find(_fill(files[1], values))
                argv += found
                only_lists = option is not None and not found and (only_lists or option == len(argv) - 1)
                continue
            if only_lists and (text is None or text == "{login}" or OPTION.match(text)):
                del argv[option]
            only_lists = False
            if text == "{folders}":
                argv += self.settings["folders"]
            elif text == "{login}":
                argv += ["--account-from", folder] if folder else []
                option = None
            elif text is not None:
                option = len(argv) if OPTION.match(text) else option
                argv.append(_fill(text, values))
        return argv

    @staticmethod
    def nothing(target):
        """Why no run is made for a target in its state, "" when one can be."""
        if target["state"] == "blocked":
            return "a full round of tests with this login found no sure team"
        return f"not worked out: {target['why']}" if target["state"] == "unresolved" else ""


def plan(rows, settings, ledger, now, account, login=(None, None, None), out_root="", usable=lambda file: True, find=lambda pattern: [], roster_key=None,
         session=lambda folder: (folder, ""), tickets=(), same=lambda file, path: False):
    """The plan document, without the printed lines. `rows` are joined rows, `settings` and `ledger` what the readers give, `now` seconds.
    `login`: the newest login (ms) in a folder that travels to the PC, its session folder or None, and the newest login anywhere.
    `out_root` is the account's results folder, `usable(file)` whether a saved file there can be a start, `find(pattern)` the files below
    the work folder in name order, `roster_key` the sheet's (`tools.today_roster`), which is of the newest login; `session(folder)` the whole path of a
    folder below the work folder and what is wrong with it as a login for the PC, "" when nothing is.
    `tickets`: the runs of `scripts/pc.py` on this machine, {name, module, arguments, fetched: its word or None, `partial` for one that did not end well}; `same(file, path)` whether
    a start file and a path of a ticket hold the same start."""
    if login[0] != login[2]:
        roster_key = None  # it is the key of a login that stays here, and the PC does not play that one
    targets, held, bare = _targets(rows), [], 0
    p = _Planner(rows, settings or {"recipes": []}, ledger, now, {"acct": account, "out_root": out_root}, login, usable, find, roster_key, session, tickets, same)
    for target, row, battle in targets:
        state = target["state"]
        if state == "unresolved":
            held.append({"target": target["id"], "why": p.nothing(target)})
            continue
        if state not in (*RUNS, "blocked", "ready"):
            continue
        fitting = [r for r in p.known.values() if r["mode"] == target["mode"] and fnmatch.fnmatchcase(target["unit"], r.get("unit", "*"))]
        going = [r for r in fitting if any(e["outcome"] in LIVE for e in p.tries(target, r))] if state != "ready" else []
        chosen = [r for r in fitting if state in r["when"] or r in going]
        if not chosen:
            if state != "ready":
                bare += not fitting or state != "blocked"
                held.append({"target": target["id"], "why": p.nothing(target) if fitting and state == "blocked" else "no settings" if settings is None
                             else f"no recipe is for {state}" if fitting else "no recipe for it"})
            continue
        today = target["day"] == "today"
        key = (not today, state == "ready", _close(row, rows, now) if today else None, 0)
        reasons = {r["id"]: p.recipe(r, target, row, battle, key) for r in chosen}
        if not any(run["target"] == target["id"] for _order, run in p.runs):
            said = [(name, why) for name, whys in reasons.items() for why in dict.fromkeys(whys)]
            held.append({"target": target["id"], "why": said[0][1] if len(said) == 1 else "; ".join(f"{name}: {why}" for name, why in said)})
    for e in ledger:  # a check that is going on stays a target when nothing needs it any more
        date, _, name = e["target"].partition("/check/")
        day = next((t["day"] for t, _row, _battle in targets if t["date"] == date), None)
        if e["outcome"] in LIVE and day and name in p.known:
            p.check(p.known[name], {"date": date, "day": day})
    every = [t for t, _row, _battle in targets] + list(p.checks.values())
    days = {t["id"]: t["day"] for t in every}
    chosen = sorted(p.runs, key=lambda x: x[0])
    if any(days[run["target"]] == "today" for _order, run in chosen):
        later = [run for order, run in chosen if days[run["target"]] != "today" and order[0]]
        held += [{"target": target, "why": "today's targets go first"} for target in dict.fromkeys(run["target"] for run in later)]
        chosen = [x for x in chosen if x[1] not in later]
    return {"version": VERSION, "account": account, "made": now * 1000, "login_ms": login[0], "login_folder": login[1], "newest_ms": login[2],
            "roster_key": roster_key, "targets": every, "runs": [run for _order, run in chosen], "not_run": held, "without_recipe": bare}


def lines(doc):
    """The lines after the count line: each open target without a run, then how many runs, the next one and the open targets without a recipe."""
    first = f", next {doc['runs'][0]['name']}" if doc["runs"] else ""
    return [*(f"  no run: {x['target']}: {x['why']}" for x in doc["not_run"]),
            f"runs: {len(doc['runs'])} planned{first}; open targets without a recipe: {doc['without_recipe']}"]
