"""The facts of the Home screen as plain data (`model`), and the documents that React draws of them: `home_doc` for `/`, and `lines_doc` for
`/lines`, the table of the stage lines.

It reads what `/today` and `/upgrades` read, by their own functions, and computes nothing about the game. The website draws it with
React, so a value is a text, a number, a truth value, None, a list or a dict that `json.dumps` takes, and a text is never escaped here.

- **A step** (DESIGN.md, "Do now: one or two steps") is a target of the day that is not done and has a team that can be played, or floors to sweep.
  The order of the groups is `ORDER`; in one, the order of the panel. `more` counts the targets after the first `STEPS`. The plan's first purchase is
  no step: it stands in `upgrade` alone.
- **The panel** has one row a mode, a tower or a line, in the order of `MODES` and then by name, so a row never moves when its state changes.
- **The words** are `home_doc`'s: a day is a word on the live site ("5 days ago") and a date on a hosted copy, with the time beside it, from which
  static/when.js makes the age by the reader's clock. So a page of the copy never says "today" or "now" of its data.
- **A part that cannot be read** is empty, `broken` names it and stderr gets a line; the others stand.
"""
import datetime
import re
import sys

from gamelab.web import art, modes_pages, pages, today, upgrades

MODES = ("stage-line", "dura", "legend-trial", "stellar-ascent", "dream-realm", "dream-hunt", "primal-lord")  # the panel's order
TOWERS = {"dura": "dura", "legend": "legend-trial"}  # the first word of a tower's unit in the sheet
ORDER = (today.READY, today.SWEEP, today.UNFINISHED, today.STALE)
CLOSED = "closed"
STEPS, ENDS = 2, 6  # how many are shown
SOON = 4  # days: an end that is as near as this is marked
GROUPS = {"stage-line": "line", "dura": "dura", "legend-trial": "legend"}  # the parts of the panel; every other mode is in "other"
FACTIONS = {1: 1, 2: 3, 3: 2, 4: 4}  # a season tower's id: the number (`tag`) of the faction that may enter it, READ in the towers' and factions' names
COUNT = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")
# the reasons of `today.reasons` and `upgrades._reasons` in the words of Home. "reset" is not one here: a login from before the last reset is the usual morning
SAID = {"version": "Some teams may be called older although nothing changed for them.",
        "rows": "Some targets could not be shown.",
        "part": "Some facts of the day could not be read.",
        "plan-check": "The upgrade plan failed its own check, so no purchase is shown.",
        "plan-season": "The upgrade plan is not for this season, so no purchase is shown.",
        "plan-login": "Some steps of the upgrade plan may already be done.",
        "plan-pack": "Costs may have changed since the upgrade plan was made. Check the price in the game.",
        "plan-read": "The upgrade plan could not be read, so no purchase is shown."}
# the same reason after the line has named the old part; the whole sentence is in the fold
SHORT = {"plan-login": "Some steps may be done."}
# which reason the line at the head says, the first that holds; "version" stands in its fold only
GRAVEST = ("plan-read", "part", "rows", "plan-check", "plan-season", "old", "login", "plan-login", "plan-pack")
# the reasons of `today.WHY_NOT` that speak of its own page, in the words of this one
WHY_NOT = {"modes": "Its tested teams, if there are any, are on Modes.", "line": "Stages that this site does not know yet.",
           "card": "It comes to Today when your next login is read."}
REFRESH = 30  # seconds between two looks of static/live.js


def _label(name):
    return modes_pages._account_label(name) if re.fullmatch(r"acct\d+", name or "") else "Main account"  # the agent's words, until the maintainer names them


def _heroes(app, tids):
    return today.heroes(app, tids)


def _reason(day, row, state):
    """Why this team, in one or two short sentences: what its tests say, and whether they are older than the newest login."""
    if row["mode"] == "stage-line":
        got = row["ahead"][0][1]
        text, made = got["team"]["text"] + ("" if got["sure"] else ", not a sure win"), got["team"]["login_ms"]
        how = got["age"]
        if got["lost"]:
            return f"{_sentence(text)} The tests with your newest login found no winning team."
    else:
        text, made = row["team"]["text"], row["team"]["login_ms"]
        how = today.age(row["team"]["result"], day.newest, day.since) if "teams" in row or state == today.STALE else today.NEW
    if how == today.NEW:
        return _sentence(text)
    if how == today.UNKNOWN:
        return f"{_sentence(text)} It is not known which login it was tested with."
    return f"{_sentence(text)} Not tested since your login of {_date(made // 1000)}, but it may still win." if made else (
        f"{_sentence(text)} Not tested since your last login, but it may still win.")


def _sentence(text):
    return text[:1].upper() + text[1:].rstrip(".") + "."


def _date(seconds):
    return today._day_text(today._date_of(seconds))


def _meter(done, cap, reach=None):
    """How far a tower or a line is as numbers that can be drawn, or None when they do not fit together."""
    if type(done) is not int or type(cap) is not int or not 0 <= done <= cap <= 10**6 or not cap:
        return None
    return {"done": done, "cap": cap, "reach": min(reach, cap) if type(reach) is int and reach > done else None}


def _boss(day, row):
    """(the boss or the week of a joined row in words, the unit ids of its bosses)."""
    mode, label = row["mode"], modes_pages.mode_label(day.names, row["mode"])
    text = day.title(row).removeprefix(label).removeprefix(": ")
    if mode == "dream-realm":
        units = [((day.names.get("realm") or {}).get(str(row["boss"])) or {}).get("unit")]
    elif mode == "dream-hunt":
        units = (day.names.get("hunt") or {}).get(str(row["group"])) or []
    else:
        units = [row.get("boss_unit")]
    return text, [u for u in units if type(u) is int and u]


def _step(day, row):
    """The step of a joined row, or None for a target that is done or has no team to play."""
    state = day.state(row)
    team, state = row["team"], state if state == today.DONE else row.get("now", state)  # `now`: of the battle itself, without the level above
    out = {"kind": "play", "mode": row["mode"], "title": day.title(row), "state": state, "reason": None, "teams": [], "sweep": None,
           "closes": row.get("closes") or None, "link": "/today", "tower": _short(day, row["mode"], row), "meter": _meter(row.get("done"), row.get("cap"), _reach(row)),
           "of": pages.line_names(day.app).get((row.get("season"), row.get("line")), (None,))[0] if row["mode"] == "stage-line" else None,
           "next": row["floors"][0][0] if row.get("floors") else row["done"] + 1 if row["mode"] == "stage-line" and "done" in row else None}
    if today.shown_state(row, state) == today.SWEEP:
        state = out["state"] = today.SWEEP
        return {**out, "kind": "sweep", "title": _name(day, row["mode"], row), "sweep": list(row["sweep"]),
                "meter": _meter(row.get("done"), row.get("cap"), row["sweep"][1])}
    if team is None or state == today.DONE:
        return None
    line = row["mode"] == "stage-line"
    return {**out, "reason": _reason(day, row, state), "link": f"/stage/{row['first'] + row['done']}" if line else day.link(team),
            "teams": [_heroes(day.app, t) for t in ([team["team"]] if line else [f["heroes"] for f in team["fields"]])]}


def _group(day, row, state):
    """The place of a step's state in `ORDER`. A blocked or missing target with a team goes by that team: it is of the newest login or older."""
    if state in ORDER:
        return ORDER.index(state)
    age = row["ahead"][0][1]["age"] if row["mode"] == "stage-line" else today.age(row["team"]["result"], day.newest, day.since)
    return ORDER.index(today.UNFINISHED if age == today.NEW else today.STALE)


def _name(day, mode, row):
    """The name of a panel row, the same whatever its floor or boss is."""
    label = modes_pages.mode_label(day.names, mode)
    if mode == "stage-line":
        return f"{row['kind']} stages" if row.get("kind") else "Stages"
    unit, _, tid = str(row.get("unit")).partition("-")
    tower = next((t["name"] for t in day.names.get("towers") or () if TOWERS.get(unit) == mode == t["kind"] and str(t.get("tid")) == tid
                  and t.get("season") in (None, row.get("season")) and t.get("name")), None)
    return f"{label}: {tower}" if tower else label


def _short(day, mode, row):
    """The name of a tower without its mode, which stands over it; None for a mode without towers."""
    label, name = modes_pages.mode_label(day.names, mode), _name(day, mode, row)
    return name[len(label) + 2:].removeprefix("Season ") if mode in TOWERS.values() and name != label else None


def _reach(row):
    """The last stage or floor up to which there are teams without a gap, None when there is none."""
    if row["mode"] == "stage-line":
        return row["done"] + row["walk"] if row.get("walk") else None
    if not row.get("floors"):
        return None
    last = None
    for floor, _group, team, _why in row["teams"]:  # an older team reaches too, as on a stage line
        if team is None:
            break
        last = floor
    return last


def _faction(app, row):
    """The address of the picture of the faction that a season tower is for, or None."""
    unit, _, tid = str(row.get("unit")).partition("-")
    tag, amap = FACTIONS.get(int(tid)) if unit == "legend" and tid.isdecimal() else None, getattr(app, "art", None)
    one = app.db.execute("SELECT id FROM heroes WHERE json_extract(json, '$.tag') = ? ORDER BY id LIMIT 1", (tag,)).fetchone() if tag and amap else None
    return one and art.url(amap, getattr(app, "art_root", None), "faction", one[0])


def _shown_team(day, row):
    """The heroes of the team that a row goes by when it is one team, else none."""
    if row["mode"] == "stage-line":
        team = (row.get("ahead") or [(0, {"team": None})])[0][1]["team"]
        return _heroes(day.app, team["team"]) if team else []
    team = row.get("team")
    return _heroes(day.app, team["fields"][0]["heroes"]) if team and len(team["fields"]) == 1 else []


def _panel_row(day, mode, row, state):
    known = {k: row[k] if type(row.get(k)) is int else None for k in ("done", "cap")}
    here = "team" in row and state != CLOSED  # a joined row of the day, so it has a card
    joined, shown = here and "why" not in row, today.shown_state(row, state)
    boss, foes = _boss(day, row) if joined and mode not in GROUPS else (None, [])
    return {"mode": mode, "name": _name(day, mode, row), "target": day.title(row) if here else None, "state": shown, **known,
            "reach": _reach(row) if joined else None, "link": "/today" if here else "/modes", "tower": _short(day, mode, row), "icon": _faction(day.app, row),
            "sweep": list(row["sweep"]) if joined and shown == today.SWEEP else None, "team": _shown_team(day, row) if joined else [],
            "boss": boss, "foes": _heroes(day.app, foes) if foes else [], "text": row["team"]["text"] if boss and row["team"] else None,
            "closes": row.get("closes") if boss and today._seconds((row.get("closes") or 0) * 1000) and row["closes"] < day.now + today.FAR else None,
            "attempts": today._count(row["attempts"], day.newer == 0) if boss and row.get("attempts") and day.counted else None}


def _panel(day, rows, units):
    """The rows of the panel: those of the day, the towers of the sheet that are not among them, and a mode the day does not have as closed."""
    out = []
    for mode in MODES:
        mine = [r for r in rows if r["mode"] == mode]
        seen = {r["unit"] for r in mine if r.get("unit")}
        rest = [u for k, u in units.items() if TOWERS.get(k.partition("-")[0]) == mode and k not in seen]
        bare = [r for r in mine if not r.get("unit")]
        # a row that names no tower speaks for every tower without a row
        state = (day.state(bare[0]) or CLOSED) if bare else CLOSED if not day.lost else today.UNRESOLVED
        got = [(r, day.state(r) or CLOSED) for r in mine if r.get("unit") or not rest]
        got += [(u if u.get("done") is None else today.pass_floors(u, day.stated), state) for u in rest]
        out += sorted((_panel_row(day, mode, *x) for x in got or [({"mode": mode}, state)]), key=lambda r: r["name"])
    return out


def _targets(day, date):
    """(the steps in order, the rows that can be shown) of the day `date`."""
    steps, good = [], []
    for row in day.of(date):
        try:
            step = _step(day, row)
            _panel_row(day, row["mode"], row, day.state(row) or CLOSED)
            key = step and (_group(day, row, step["state"]), MODES.index(step["mode"]), _name(day, step["mode"], row))
        except Exception:  # noqa: BLE001 - whatever a sheet file can cause: as on /today it is left out and not counted
            day.lost += 1
            continue
        good.append(row)
        steps += [(key, {**step, "state": ORDER[key[0]]})] if step else []  # the word for its own team, whatever stops the target further up
    return [step for _key, step in sorted(steps, key=lambda x: x[0])], good


def _upgrade(app, plan, about):
    """The first purchase of the plan, what is to be won and claimed before it, or the sentence that stands there instead."""
    out = {"first": None, "after": [], "claim": 0, "said": None, "link": "/upgrades"}
    if plan is None:
        return {**out, "said": "No upgrade plan yet."}
    if set(about) & set(today.NO_FOLLOW):
        return {**out, "said": "No purchase to follow until a new plan is made."}
    words = upgrades._Words(app, plan)
    items, claim = upgrades.now_items(words, plan), upgrades.claim_step(plan)
    at = next((n for n, x in enumerate(items) if x["cost"] is not None), None)
    out["claim"] = len(claim["rows"]) if claim else 0
    if at is None:
        return {**out, "said": "Nothing to buy now."}
    step = next(s for s in upgrades._grouped(plan["timeline"]) if s["kind"] in ("buy", "resonance"))  # the same one, with its parts
    kind, _, ident = str(step.get("target")).partition(":")
    icon = art.url(getattr(app, "art", None), getattr(app, "art_root", None), "fairy", ident) if kind == upgrades.ARTIFACT and ident.isdecimal() else None
    return {**out, "first": {**items[at], "costs": [list(x) for x in words.amount_rows(step["cost"])], "icon": icon}, "after": [x["name"] for x in items[:at]]}


def _others(day, doc, now):
    """The modes that are open and have no simulation: `name`, `text` why, and when they open and close."""
    got = today._others(day.read(doc, "others", (dict, type(None)), None, "list of other modes"), now)
    said = {today.WHY_NOT[k]: text for k, text in WHY_NOT.items()}
    return [{**x, "text": said.get(x["text"], x["text"])} for x in got["rows"]] if got else []


def _sheet_reasons(day, date, shown):
    out = []
    for about, _text in today.reasons(day, date, shown):
        if about == "old":
            text = "Today's targets are not known yet." + (f" These are from {today._day_text(shown)}." if shown else "")
        elif about == "login":
            text = ("You have logged in since." if day.login and day.newer else "Your newest login is not known.") + " Some of it may be done."
        else:
            text = SAID.get(about)
        out += [{"about": about, "text": text}] if text else []
    return out


def model(app, now):
    """Everything Home shows at `now` (seconds)."""
    name, date, broken = str(getattr(app.site, "name", None) or ""), today._date_of(now), []

    def part(what, make, instead=None):
        try:
            return make()
        except Exception as err:  # noqa: BLE001 - whatever a file can cause: the other parts stand
            print(f"web: a part of Home cannot be read: {what} ({type(err).__name__})", file=sys.stderr)
            broken.append(what)
            return instead

    doc, why = today.load(getattr(app, "today_root", None), name)
    day = None
    if doc is not None:
        try:
            day = today._Day(app, name, doc, now)
        except Exception as err:  # noqa: BLE001 - the same
            why = f"a sheet that cannot be read ({type(err).__name__})"
    if day is None:
        print(f"web: no day sheet: {why}", file=sys.stderr)
    out = {"account": _label(name), "date": None, "today": False, "said": None, "freshness": {"login": None, "newest": None, "plan": None, "has_plan": False, "made": None, "reasons": []},
           "steps": [], "more": 0, "next": False, "ready": 0, "open": 0, "panel": [], "others": [], "ends": None, "reset": None}
    steps = []
    if day is None:
        out["said"] = "Today's targets are not known yet. They appear after the next login is read."
    else:
        shown = today.shown_day(day, date)
        steps, rows = _targets(day, shown) if shown else ([], [])
        units = doc.get("units") if isinstance(doc.get("units"), dict) else {}
        out["panel"] = part("panel", lambda: _panel(day, rows, units), [])
        out["ready"], out["open"], _rest = today.tally(rows, day.counted)
        if not steps:
            out["said"] = ("Today's targets are not known yet." if not shown else "Nothing left to play today." if out["ready"] == out["open"] else
                           "No team to play yet.")
        out["others"] = part("others", lambda: _others(day, doc, now), [])
        ends = part("ends", lambda: today.ends(doc, now, out["others"]))
        out["ends"] = ends and [{"text": text, "time": at, "days": days} for text, at, days in ends[:ENDS]]
        out.update(date=shown and shown.isoformat(), today=shown == date, reset=now + today._reset_in(day.reset, now),
                   next=bool(shown and day.of(shown + datetime.timedelta(days=1))))
        out["freshness"].update(login=day.login or None, made=today.made(doc), reasons=_sheet_reasons(day, date, shown))
    newest = part("login", lambda: upgrades.latest_login(app, name))
    out["freshness"]["newest"] = newest and newest // 1000
    plan, why = upgrades.load(getattr(app, "upgrades_root", None), name)
    if plan is not None:
        out["freshness"].update(has_plan=True, plan=today._seconds(plan["stamp"].get("login_ms")))
    elif why != "no plan file" and getattr(app, "upgrades_root", None) is not None:
        out["freshness"]["reasons"].append({"about": "plan-read", "text": SAID["plan-read"]})
    about = part("upgrade", lambda: list(dict(upgrades._reasons(app, name, plan, now)))) if plan else []
    out["freshness"]["reasons"] += [{"about": f"plan-{x}", "text": SAID[f"plan-{x}"]} for x in about or ()]
    out["upgrade"] = None if about is None else part("upgrade", lambda: _upgrade(app, plan, about))
    left = part("days_left", lambda: upgrades.days_left(plan, now)) if plan else None
    out["days_left"], out["season_ends"] = left, None if left is None else upgrades._season(plan)[1]
    out["runner"] = today.runner(getattr(app, "today_root", None), name) if getattr(app, "today_root", None) else None
    return {**out, "steps": steps[:STEPS], "more": max(len(steps) - STEPS, 0), "broken": broken}


# ---- the words of the page
def _ago(days):
    """A day by its distance: `days` after it, or before it when negative."""
    if days < 0:
        return "tomorrow" if days == -1 else f"in {-days} days"
    return {0: "today", 1: "yesterday"}.get(days, f"{days} days ago")


class _Say:
    """How a page says a day: by its distance on the live site, by its date on a copy."""

    def __init__(self, app, now):
        self.hosted, self.now = bool(pages.hosted(app)), now
        self.later = now // today.DAY * today.DAY if self.hosted else None  # the copy's day, after which when.js says that it may be old

    def day(self, seconds, before="on "):
        if self.hosted:
            return {"text": f"{before}{_date(seconds)}", "at": int(seconds)}
        days = (today._date_of(self.now) - today._date_of(seconds)).days
        return {"text": _ago(days) if days >= 0 else f"{before}{_date(seconds)}"}  # a login that is not over yet: one of the two clocks is wrong

    def date(self, seconds):
        """The date and how far away it is."""
        away = _ago((today._date_of(self.now) - today._date_of(seconds)).days)
        return {"text": _date(seconds), "at": int(seconds)} if self.hosted else {"text": f"{_date(seconds)} ({away})"}


ROWS = (("The day's targets", "They are made again after each login that is read."),
        ("Upgrade plan", "The login it is from. It changes when a new plan is made."))


def age_line(say, known):
    """The one line on age of an account page in pieces (DESIGN.md, "The freshness line"): `known` is [(source, its login in seconds or None)]. It
    names the newest login and then the oldest by its source; one that does not say its login is the oldest."""
    dated = sorted((x for x in known if x[1]), key=lambda x: -x[1])
    line = [{"text": "Copy of "}, {"text": _date(say.now), "at": say.later}, {"text": ". "}] if say.hosted else []
    if not dated:
        return [*line, {"text": "It is not known which login this is from."}]
    line += [{"text": "From your login "}, say.day(dated[0][1])]
    silent, (name, last) = [n for n, at in known if not at], dated[-1]
    if silent:
        return [*line, {"text": f"; {silent[0]} {'do not say their' if silent[0].endswith('targets') else 'does not say its'} login."}]
    if last == dated[0][1]:
        return [*line, {"text": "."}]
    if today._date_of(last) == today._date_of(dated[0][1]):
        return [*line, {"text": f", {name} from an earlier one that day."}]
    return [*line, {"text": f", {name} "}, say.day(last), {"text": "."}]


def _fresh(say, facts, banners, runner=None, sources=("the day's targets", "the upgrade plan"), rows_of=ROWS):
    """The line on age and its fold, from the model's `freshness`. `sources` names what the page shows data from, `rows_of` its two rows
    in the fold and what renews each."""
    known = [(name, facts[key]) for key, name, there in zip(("login", "plan"), sources, (facts["made"], facts["has_plan"])) if there]
    line = age_line(say, known)
    said = {x["about"]: x["text"] for x in reversed(facts["reasons"]) if not (say.hosted and x["about"] == "old")}
    amber = next((SHORT.get(x, said[x]) for x in GRAVEST if x in said), None)
    rows = []

    def row(name, when, renew):
        rows.append({"name": name, "when": when, "renew": renew})
    unknown = {"text": "Not known"}
    row("Your newest login", say.day(facts["newest"], "") if facts["newest"] else unknown, "A new one counts here as soon as it is read.")
    if facts["made"]:
        row(rows_of[0][0], say.day(facts["made"], ""), rows_of[0][1])
    if facts["has_plan"]:
        row(rows_of[1][0], say.day(facts["plan"], "") if facts["plan"] else unknown, rows_of[1][1])
    if banners:
        row("Game data", {"text": "Older"}, "It was read before the last change of the game or the simulator. It changes when the site is built again.")
    if runner:
        row("Team searches", {"text": today.RUNNER[runner["state"]]}, "Better teams come from these searches.")
    return {"line": line, "amber": amber, "later": say.later,
            "also": [text for about, text in said.items() if text != amber], "rows": [{**x, "when": [x["when"]]} for x in rows]}


def _span(sweep):
    return sweep[1] - sweep[0] + 1


def _headline(steps, said):
    """What to do in one sentence: the title of the page."""
    def part(step):
        if step["kind"] == "sweep":
            n = _span(step["sweep"])
            return f"sweep {COUNT[n] if n < len(COUNT) else n} floor{'' if n == 1 else 's'}"
        return "play " + _what(step)
    if not steps:
        return (said or "Nothing to do now").split(". ")[0].rstrip(".")
    parts = [part(s) for s in steps]
    kinds = [_what(s).partition(" ")[0] if s["kind"] == "play" and s["mode"] in GROUPS and s["next"] is not None else i for i, s in enumerate(steps)]
    if len(steps) == 2 and kinds[0] == kinds[1]:  # two floors or two stages: the numbers alone would not say of what
        parts = [f"{'' if i else 'play '}{_what(s)} of {s['tower'] or s['of'] or s['title'].partition(',')[0].partition(':')[0]}" for i, s in enumerate(steps)]
    text = parts[0] if len(parts) == 1 else (
        f"{parts[0]}, then {parts[1].partition(' ')[2] + ' more' if all(s['kind'] == 'sweep' for s in steps) and _span(steps[1]['sweep']) == 1 else parts[1]}")
    return text[0].upper() + text[1:]


def _what(step):
    """The battle of a step in short: `stage 1`, `floor 1`, `Dream Realm`."""
    group = GROUPS.get(step["mode"])
    return step["title"].partition(":")[0] if group is None or step["next"] is None else f"{'stage' if group == 'line' else 'floor'} {step['next']}"


def _step_doc(step):
    """A step as it is drawn."""
    sweep, teams, meter = step["kind"] == "sweep", step["teams"], step["meter"]
    mode, _, rest = step["title"].partition(": ")
    if sweep:
        title, sub = f"Sweep {step['tower'] or mode}", (f"{mode}, " if step["tower"] else "") + today.floors_text(*step["sweep"])
    elif step["mode"] == "stage-line":
        title, sub = f"Play {_what(step)}", mode.partition(",")[0] + (f", {meter['done']} of {meter['cap']} done" if meter else "")
    else:
        title, sub = f"Play {_what(step)}", f"{mode}, {step['tower']}" if step["tower"] else rest or mode
    note = f" This is team 1 of {len(teams)}." if len(teams) > 1 else ""
    return {"kind": step["kind"], "title": title, "sub": sub[0].upper() + sub[1:], "state": step["state"], "href": step["link"], "meter": meter,
            "button": "See it on Today" if sweep else "See the formation", "reason": None if sweep else step["reason"] + note, "team": teams[0] if teams else []}


def _upgrade_doc(got, about):
    """The first purchase in its parts."""
    out = dict.fromkeys(("said", "name", "from", "to", "icon", "after", "claim", "note")) | {"href": "/upgrades", "costs": [], "changed": False}
    if got is None:
        return {**out, "said": "This part could not be shown."}
    first, claim = got["first"], got["claim"]
    out.update(said=got["said"], href=got["link"], claim=f"Claim {claim} reward{'' if claim == 1 else 's'} first" if claim else None)
    if first is None:
        return out
    return {**out, "name": first["name"], "from": first["from"], "to": first["to"], "icon": first["icon"],
            "costs": [{"name": name or "An unnamed item", "amount": amount} for name, amount in first["costs"]],
            "after": f"After you win {upgrades._and(got['after'])}" if got["after"] else None,
            "note": _sentence(first["why"]) if first["why"] else None, "changed": "plan-pack" in about}


def _panel_doc(row):
    group = GROUPS.get(row["mode"], "other")
    what, mode = "stage" if group == "line" else "floor", row["name"].partition(": ")[0]
    out = {"group": group, "name": row["tower"] or row["name"], "href": row["link"], "state": row["state"], "team": row["team"], "foes": row["foes"], "icon": row["icon"],
           "meter": _meter(row["done"], row["cap"], row["sweep"][1] if row["sweep"] else row["reach"]), "reach": None, "figure": None, "note": None}
    if row["sweep"]:
        out["reach"] = f"Sweep {today.floors_text(*row['sweep']).removeprefix('floors ')}"
    elif row["reach"] is not None:
        out["reach"] = f"Your teams reach {what} {row['reach']}" if group == "line" else f"Teams to {what} {row['reach']}"
    if not row["boss"]:
        return out
    boss, _, level = row["boss"].partition(", ")
    notes = []
    if row["mode"] == "dream-hunt":
        notes.append(row["boss"])
    else:
        out["name"] = f"{mode}: {boss}"
        notes += [level] if level else []
    figure = today.figure(row["text"])
    if figure:
        out["figure"] = {"value": figure["value"], "unit": figure["unit"]}
        notes += [figure["note"]] if figure["note"] else []
    elif row["text"]:
        notes.append(row["text"])
    if row["attempts"]:
        said = {"exact": "", "up to": "up to ", "at most": "at most "}[row["attempts"]["said"]]
        notes.append(f"{said}{row['attempts']['left']} of {row['attempts']['max']} free attempts left")
    notes += [f"open until {_date(row['closes'])}"] if row["closes"] else []
    return {**out, "note": " ".join(map(_sentence, notes)) or None}


def home_doc(app):
    """The page `/` as the document that React draws."""
    now = modes_pages._now(app)
    got, say, name = model(app, now), _Say(app, now), str(getattr(app.site, "name", None) or "")
    about = [x["about"] for x in got["freshness"]["reasons"]]
    date = got["date"] and datetime.date.fromisoformat(got["date"])
    at, on = date and int(datetime.datetime.combine(date, datetime.time(), datetime.timezone.utc).timestamp()), date and today._day_text(date)
    dated = say.hosted or not got["today"]  # the page may be read on another day than the one it speaks of
    said = got["said"]
    if said and date and dated:
        said = said.replace(" today.", f" on {on}.")
    if said and not date and say.hosted:
        said = "The day's targets are not known yet. They appear after the next login is read."
    upgrade = _upgrade_doc(got["upgrade"], about)
    if say.hosted and upgrade["said"] == "Nothing to buy now.":
        upgrade["said"] = "Nothing to buy."
    panel, near = None, lambda x: not say.hosted and x["days"] <= SOON  # a copy holds no distance to a day
    if got["panel"]:
        reset, counts = got["reset"] % today.DAY, [r["state"] for r in got["panel"] if r["state"] != CLOSED]
        panel = {"summary": f"{got['ready']} of {got['open']} ready{f' on {on}' if dated else ''}. Resets at {reset // 3600:02d}:{reset % 3600 // 60:02d} UTC."
                 + (" All teams were tested before something changed." if counts and set(counts) == {today.STALE} else ""),
                 "closed": f"Closed on {on}" if dated else "Closed today", "rows": [_panel_doc(r) for r in sorted(got["panel"], key=lambda r: r["mode"] not in GROUPS)]}
    season = None
    if got["season_ends"]:
        season = {"when": [{"text": "The season ends on "}, say.date(got["season_ends"]) if say.hosted else {"text": _date(got["season_ends"])}, {"text": "."}],
                  "days": None if say.hosted else got["days_left"]}
    props = {
        "hosted": say.hosted, "refresh": REFRESH, "headline": _headline(got["steps"], said), "account": got["account"], "fresh": _fresh(say, got["freshness"], app.banners, got["runner"]),
        "day": {"title": f"Planned for {on}" if dated else "Do now", "at": at if say.hosted else None, "next": say.hosted and got["next"]} if date else None,
        "waiting": got["more"], "steps": [_step_doc(x) for x in got["steps"]], "said": said, "upgrade": upgrade, "panel": panel,
        "panel_broken": "panel" in got["broken"], "others": [
            {"name": x["name"], "text": _sentence(x["text"]), "opens": [{"text": "Opens on "}, say.date(x["opens"]), {"text": "."}] if x["opens"] else None,
             "closes": [{"text": "Closes on "}, say.date(x["closes"]), {"text": "."}] if x["closes"] else None} for x in got["others"]],
        "ends": None if not date else [{"name": x["text"], "when": [say.date(x["time"])], "near": near(x)} for x in got["ends"] or ()],
        "ends_broken": bool(date) and got["ends"] is None, "season": season,
        "details": {"notes": [*app.banners, *(f"A part of this page cannot be read: {x}." for x in got["broken"])],
                    "commands": [{"text": "Make the day's targets again", "code": today._command(name)},
                                 {"text": "Make a new upgrade plan", "code": f"python -m tools.upgrades all --acct {name or 'NAME'}"}]}}
    return {"page": "Home", "title": got["account"], "banners": [], "props": props}


# ---- the stage lines
def _places(app, now):
    """({line: `next`, the next stage or None when the line is passed, `reach`, how far the teams get or None, `meter` of both and `team`, the heroes
    for the next stage} of the lines of the day sheet, its login or None, when it was made)."""
    if getattr(app, "today_root", None) is None:  # `tools.web check` draws without the day sheets
        return {}, None, None
    name = str(getattr(app.site, "name", None) or "")
    doc, why = today.load(app.today_root, name)
    try:
        if doc is None:
            raise ValueError(why)
        day, out = today._Day(app, name, doc, now), {}
        shown = today.shown_day(day, today._date_of(now))
        for row in day.of(shown) if shown else ():
            if row["mode"] == "stage-line" and "why" not in row:
                day.state(row)
                passed, reach = row["done"] >= row["cap"], _reach(row)
                out[int(row["line"])] = {"next": None if passed else row["done"] + 1, "reach": reach, "meter": _meter(row["done"], row["cap"], reach),
                                         "team": [] if passed or "team" not in row else _shown_team(day, row)}
        return out, day.login or None, today.made(doc)
    except Exception as err:  # noqa: BLE001 - whatever a sheet file can cause: the lines stand without the owner's place
        print(f"web: no place on the stage lines: {err if type(err) is ValueError else type(err).__name__}", file=sys.stderr)
        return {}, None, None


def lines_doc(app):
    """The page `/lines`: a row for each stage line, with the counts of its stages by what the searches found."""
    now, status, lines, ids_of = modes_pages._now(app), app.site.statuses(), {}, {}
    for stage, season, line, kind, side, tag, number in app.db.execute(
            "SELECT stage, season, line, kind, side, side_tag, number FROM stages ORDER BY season, line, stage"):
        ids_of[line, number] = int(stage)
        x = lines.setdefault((season, line), {"kind": kind, "label": pages.line_label(kind, side, tag), "n": 0, "by": dict.fromkeys(pages.FILTERS.values(), 0)})
        x["n"] += 1
        x["by"][status.get(stage, "none")] += 1
    places, login, made = _places(app, now)
    names = pages.line_names(app)
    kinds = [*pages.HEAD_BASE]
    mine, others, ids = [], [], []
    for (season, line), x in sorted(lines.items(), key=lambda kv: (-kv[0][0], kinds.index(kv[1]["kind"]) if kv[1]["kind"] in kinds else len(kinds), kv[0][1])):
        name, title = names[season, line]
        got = {"name": name, "season": title, "href": f"/line/{int(line)}", "stages": f"{x['n']:,}",
               "counts": [f"{n:,}" for n in x["by"].values()]}
        if line in places:
            place = places[line]
            stage = ids_of.get((line, place["next"]))
            mine.append({**got, "passed": place["next"] is None, "next": stage and {"number": place["next"], "href": f"/stage/{stage}"},
                         **{k: place[k] for k in ("reach", "meter", "team")}})
        else:
            others.append(got)
        ids.append(f"{name}: line {int(line)}, season {int(season)}, {x['label']}")
    say = _Say(app, now)
    name_of = str(getattr(app.site, "name", None) or "")
    newest = upgrades.latest_login(app, name_of)
    fresh = _fresh(say, {"login": login, "newest": newest and newest // 1000, "plan": None, "has_plan": False, "made": made, "reasons": []}, app.banners, sources=("your place",))
    return {"page": "Lines", "title": "Stage lines", "banners": [], "props": {
        "hosted": say.hosted, "account": _label(name_of), "fresh": fresh, "mine": mine, "others": others, "details": [*app.banners, *ids]}}
