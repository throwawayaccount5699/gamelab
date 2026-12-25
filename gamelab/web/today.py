"""The day sheet of an account joined to its saved teams, and the page `/today` that draws it (SRV-19).

Why: `python -m tools.today sheet` resolves which boss, week and floors a day has, and `gamelab.web.modes` ranks every
team that was saved for one. Neither says "this is the team for today". `join` lays one on the other by the read model's
own group keys, so a team is only ever named for the very battle it was tested on: the same boss at another standard
level is another battle.

The sheet holds ids only and the results folder is read at the time of the join, so a result that has just been saved
counts at once. No lupa, no `tools`, nothing computed about the game.

A row (made by `tools/today_sheet.py`): `mode`, `date` and either the key of its battle (`dream-realm`: `boss`,
`std_level`; `dream-hunt`: `group`, `std_level`; `dura`: `floors` as [[floor, battle group], ...], which begin after
the floors of `sweep`, [first, last] or None: those need no battle) or `why`, the reason it was not
resolved, with `step`, the part that refused (`NOT_KNOWN`), and `closed` for a mode that is not open.

The page:
- **When there is a sheet.** `app.today_root` is set (`tools.web serve` sets it), `NAME-sheet.json` is one `check_doc` passes
  and it is the site's account's. Else the page holds only the command that makes one, and stderr gets one line with the
  reason. The same when something in the file cannot be drawn.
- **Today is the UTC date of the request**, and the sheet has rows per date. A sheet without that date is old: the page says so
  in one sentence and shows none of its rows.
- **A login from before the last daily reset** (00:00 UTC): a banner says that the counts are what the reset refills. A
  count whose own reset has passed since the sheet was made is not shown.
- **Only a count that was `seen` is exact.** One in the state `refilled` was full at its reset and nothing is known since, so
  the page says "up to" and why. A card whose target was read before the newest login says when; what is older than the last
  reset only, the banner says once.
- **A team is judged on the day it is for**: as of that day's 00:00 UTC, or now when that is later, so a hire that ends
  tonight does not put a team under Tomorrow. A floor has a team from one won battle on, Dream Hunt from one beaten boss on.
- **Words** are those a player knows, as on `/modes`: the names come from the cache, and every id, file name and standard
  level is in the closed Details fold. A text with a Chinese character is never shown.
- "Upgrade now" is the head of `/upgrades`: its first steps, or the sentence that refuses the plan.
- Every string from a file goes through `html.escape`; no `style=` and no script of its own (the server's
  Content-Security-Policy). It refreshes itself as `/modes` does.
"""
import datetime
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

from gamelab.names import CJK
from gamelab.web import levels, modes, modes_pages, pages, upgrades

e = html.escape
TITLE = "Today"
CSS = '<link rel="stylesheet" href="/static/today.css">'
DAY = 86400
FLOOR_MODES = ("dura",)
UNSAVED = ("unsaved", "no saved team")
REFILLED = "refilled at the reset, not seen since"


def group_key(row):
    """The key of `gamelab.web.modes.classify` for a row that is one battle: an entry's `group_key`."""
    if row["mode"] == "dream-realm":
        return row["mode"], modes.dream_key(row["boss"], row["std_level"])
    return row["mode"], (row["group"], row["std_level"])


def floor_key(mode, group):
    """The same for a floor: the `key` of a result file that holds this one battle group."""
    return mode, (str(group),), None


def _unplayable(problems):
    """(code, text) for saved teams that the account cannot play; `problems` are `team_problem_list`s of them."""
    kinds = {kind for rows in problems for kind, _hero in rows}
    if "expired" in kinds:
        return "expired", "the saved team has a hired hero whose hire has expired"
    return "missing", "the saved team has a hero the account does not own"


def _team(file, which, text, fields, res):
    return {"file": file, "name": res["name"], "which": which, "text": text, "fields": fields, "login_ms": res["login_ms"],
            "result": res}


def entry_for(row, entries):
    """(the best playable entry of the row's battle or None, (code, text) of why there is none)."""
    key = group_key(row)
    same = [x for x in entries if x["group_key"] == key]
    best = next((x for x in same if x["best"]), None)
    if row["mode"] == "dream-hunt" and any(x["score"] for x in same):  # a team counts from one beaten boss on
        def rank(x):  # the order of `gamelab.web.modes._hunt_entries`
            return x["basis"] == "held", x["score"], x["login"], x["mtime"]
        won = [x for x in same if x["score"] and x["score"][0] >= 1]
        if not won:
            near = max((x for x in same if x["score"]), key=rank)
            return None, ("nokill", f"no team with a kill yet (closest try: {near['score_text']}, {near['res']['name']})")
        best = max((x for x in won if not x["problems"]), key=rank, default=None)
        same = won
    if best is not None:
        file, which = best["source"]
        return _team(file, which, best["score_text"], best["variant"]["teams"], best["res"]), None
    if any(x["problems"] for x in same):
        return None, _unplayable(x["problem_list"] for x in same)
    if same:
        return None, ("noscore", "a saved team without a result")
    battle, _std = key[1][-2:]
    others = {x["group_key"][1][-1] for x in entries if x["mode"] == row["mode"] and x["group_key"][1][-2] == battle}
    if others:
        return None, ("level", f"saved at another standard level only ({len(others)})")
    return None, UNSAVED


def floor_for(mode, group, results):
    """`entry_for` for one floor, over the result files."""
    same = [r for r in results if r["key"] == floor_key(mode, group)]
    won = [r for r in same if r["score"][0] >= 1]
    best = next((r for r in won if r["best"]), None)
    if best is not None:
        return _team(best["file"], "teams", best["score_plain"], best["teams"], best), None
    if won:
        return None, _unplayable(r["problem_list"] for r in won)
    if same:
        near = max(same, key=lambda r: r["score"])
        return None, ("nowin", f"no winning team yet (closest try: {near['score_plain']}, {near['name']})")
    return None, UNSAVED


def floors_text(first, last):
    return f"floor {first}" if first == last else f"floors {first} to {last}"


def old_source(row, now, login):
    """Whether the row was read from a reply older than the last daily reset before `now` or than the newest `login` (seconds).
    Never for Dream Hunt: its week follows from the schedule."""
    return "source_ms" in row and row["mode"] != "dream-hunt" and row["source_ms"] // 1000 < max(now // DAY * DAY, login)


def join(rows, results, roster, now):
    """`results` are `gamelab.web.modes.read_all`'s, not classified: each date's rows are joined to the teams that can be
    played on that day, as of its 00:00 UTC or `now` when that is later. Per row of the sheet a copy with `team` (or None) and `none`, the (code, text) of why there is none. A row of floors
    gets `teams`: [(floor, battle group, team or None, why)], and its `team` is that of the first floor, the one to
    play next. A row that is not resolved, or has no open floor, has neither a team nor a reason."""
    out, days = [], {}
    for date in {r["date"]: None for r in rows}:
        start = datetime.datetime.fromisoformat(date).replace(tzinfo=datetime.timezone.utc).timestamp()
        mine = [dict(r) for r in results]  # classify marks them in place
        days[date] = mine, modes.classify(mine, roster, max(now, start))
    for row in rows:
        row = {**row, "team": None, "none": None}
        results, entries = days[row["date"]]
        if "why" not in row:
            if row["mode"] in FLOOR_MODES:
                row["teams"] = [(floor, group, *floor_for(row["mode"], group, results)) for floor, group in row["floors"]]
                if row["teams"]:
                    row["team"], row["none"] = row["teams"][0][2:]
            else:
                row["team"], row["none"] = entry_for(row, entries)
        out.append(row)
    return out


# ---- the sheet file
def check_doc(doc, name):
    """The sheet `doc` of the account `name`; ValueError says what is wrong with it."""
    if not isinstance(doc, dict) or doc.get("version") != 1:
        raise ValueError("not a version 1 sheet")
    if doc.get("account") != name:
        raise ValueError("another account's sheet")
    bad = [k for k, t in {"rows": list, "counters": list, "events": dict, "newest_login": int, "now": int}.items()
           if not isinstance(doc.get(k), t)]
    if bad:
        raise ValueError(f"no {bad[0]}")
    if any(not isinstance(r, dict) or r.get("mode") not in modes.LABEL or not isinstance(r.get("date"), str)
           for r in doc["rows"]):
        raise ValueError("a row without a mode and a date")
    return doc


def load(root, name):
    """(sheet, None) of `<root>/<name>-sheet.json`, or (None, why there is none)."""
    if root is None:
        return None, "no folder of day sheets is set"
    if not modes.ACCOUNT.match(str(name or "")):
        return None, "the site has no account name"
    try:
        with open(Path(root) / f"{name}-sheet.json", encoding="utf-8") as f:
            return check_doc(json.load(f), name), None
    except FileNotFoundError:
        return None, "no sheet file"
    except (OSError, ValueError, RecursionError) as err:  # ValueError: not JSON, not UTF-8, or refused by check_doc
        known = type(err) is ValueError  # the text of check_doc; another error may quote the file
        return None, str(err) if known else f"a file that cannot be read ({type(err).__name__})"


# ---- words
# what the page says for a row that is not resolved, by the part that refused; its own text is in Details
NOT_KNOWN = {"panel": "Your saved sessions do not hold this mode's screen yet, so the boss is not known.",
             "calendar": "The boss calendar in your saved sessions does not hold this day.",
             "season": "Your saved sessions do not say when the season began, so the strength of the boss is not known.",
             "standard": "The game does not show the strength of the boss for this day."}
NO_TEAM = {"unsaved": "No saved team yet.",
           "level": "No saved team yet at this strength. The saved teams for this boss were tested at another one.",
           "expired": "The saved team has a hired hero whose hire has run out.",
           "missing": "The saved team has a hero that is not on your roster.",
           "noscore": "A team is saved, but without a result.",
           "nowin": "No winning team yet.",
           "nokill": "No team with a kill yet."}
SOURCE = {"dream-realm": "This boss", "dura": "Your progress"}  # what a card's reply told
# the row of scripts/pc.py that searches a team for the mode
PC_ROWS = {"dream-realm": "tools.modes dream-realm", "dura": "tools.modes dura"}
ENDS = ("closes", "expires", "season ends", "phase ends")  # the kinds of `tools/almanac_rows.py` that are an end
_IDS = re.compile(r" \((?:id|item) [0-9, ]+\)| - (?:parameter [0-9]+|enemy in the pack: [0-9]+ of [0-9]+ groups?)"
                  r"| \(condition not evaluated\)")


def _date_of(now):
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()


def _day_text(date):
    return f"{date.day} {pages.MONTHS[date.month - 1]}"


def _span(seconds):
    hours, minutes = int(seconds) // 3600, int(seconds) % 3600 // 60
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _count(row):
    """The markup of a counter's count: exact only when it was seen since its last refresh."""
    said = f'{int(row["left"])} of {int(row["max"])}'
    if row["state"] == "refilled":
        return f"<b>up to {said}</b> ({REFILLED})"
    return f'<b>{"" if row["state"] == "seen" else "at most "}{said}</b>'


def event_words(row):
    """An event in a player's words, not escaped: without its ids, and without its name when that is not in English."""
    text = _IDS.sub("", str(row.get("text", ""))).removeprefix("closes: ")
    if CJK.search(text):
        return "An event whose name is not in English"
    return re.sub(r"^item [0-9]+ expires$", "An item in your bag expires", text)


# ---- the parts of the page
class _Day:
    """What the cards of one request share: the app, the account, the names and the saved results."""

    def __init__(self, app, name, doc, now):
        self.app, self.name, self.now, self.names = app, name, now, modes_pages.names_doc(app)
        root = getattr(app, "modes_root", None)
        results = modes.read_all(root, name) if root else []
        self.newest = max(modes_pages._newest_result_login(app, name, results) or 0, doc["newest_login"] * 1000)
        self.roster, self.roster_text, _cmd = modes_pages._roster(app, name)
        self.reset = doc.get("next_daily") or 0  # the counts beside the rows hold until then
        self.login = doc["newest_login"]
        self.rows = join(doc["rows"], results, self.roster, now)
        if getattr(app, "facts", None) is not None:
            app.facts.ensure(results)  # the stored battles' times, filled in the background

    def of(self, date):
        return [r for r in self.rows if r["date"] == date.isoformat()]

    def title(self, row):
        label = modes_pages.mode_label(self.names, row["mode"])
        if "why" in row:
            return label
        if row["mode"] == "dream-realm":
            return f"{label}: {modes_pages.boss_label(self.app, self.names, row['boss']) or modes_pages.UNKNOWN}"
        if row["mode"] == "dream-hunt":
            return f"{label}: week {row['week']} of {row['weeks']}"
        if not row["floors"]:
            return label
        at = modes_pages.tower_floor(self.names, row["mode"], row["floors"][0][1])
        floors = modes_pages._floors_text([f for f, _group in row["floors"]])
        return f"{label}: {at[0] if at else modes_pages.UNKNOWN}, {floors}"

    def link(self, team):
        page = f"/modes/{quote(self.name, safe='')}/{quote(team['name'], safe='')}"
        return page + ("?team=start" if team["which"] == "start" else "")

    def team(self, row):
        """The best saved team of a row that is one battle."""
        team = row["team"]
        if team is None:
            extra = ""
            if row["mode"] == "dream-hunt":
                bosses = modes_pages.hunt_bosses(self.app, self.names, row["group"])
                extra = f"<p>Bosses: {e(', '.join(b or modes_pages.UNKNOWN for b in bosses))}.</p>" if bosses else ""
            return f'{extra}<p class="none">{e(NO_TEAM[row["none"][0]])}</p>'
        out = [f'<p><a href="{e(self.link(team))}">Best saved team</a>: {e(team["text"])}.</p>']
        for field in team["fields"]:
            if row["mode"] == "dream-hunt":
                out.append(f"<h4>{e(modes_pages._team_title(self.app, self.names, team['result'], field))}</h4>")
            out.append(modes_pages._mini_team(self.app, field["heroes"]))
        if modes.stale(team["result"], self.newest):
            out.append('<p class="muted" data-stale="1">Made before your last level-up.</p>')
        return "".join(out)

    def floors(self, row):
        swept = row.get("sweep")
        head = f"<p>Sweep {floors_text(*map(int, swept))} in the game, no battle needed.</p>" if swept else ""
        if not row["floors"]:
            later = row.get("next_unlock")
            after = f" The next floor opens on {_day_text(datetime.date.fromisoformat(later))}." if later else ""
            return f"{head}<p>{'There is no other open floor' if swept else 'You have passed every open floor'}.{after}</p>"
        best = [t[2]["result"] for t in row["teams"] if t[2] is not None]
        out = (modes_pages._tower_table(self.app, self.names, row["mode"], self.name, best, self.roster, self.newest)
               if best else "")
        floor, _group, team, _why = row["teams"][0]
        if team is not None:  # a run of floors shows its heroes, one floor alone does not
            _other, runs = modes_pages._group_floors(self.app, self.names, row["mode"], best, self.roster)
            if not any(kind == "group" and any(x[2] is team["result"] for x in run) for _passed, (kind, run) in runs):
                out += f"<h4>Floor {int(floor)}</h4>" + "".join(modes_pages._mini_team(self.app, t["heroes"]) for t in team["fields"])
        lacking = {}
        for floor, _group, team, why in row["teams"]:
            if team is None:
                lacking.setdefault(why[0], []).append(floor)
        for code, floors in lacking.items():
            where = modes_pages._floors_text(floors)
            out += f'<p class="none">{e(where[0].upper() + where[1:])}: {e(NO_TEAM[code])}</p>'
        return head + out

    def card(self, row):
        """The card of one row; "" for a mode that is not open."""
        if row.get("closed"):
            return ""
        body = f"<h3>{e(self.title(row))}</h3>"
        if "why" in row:
            said = NOT_KNOWN.get(row["step"], "This could not be worked out (see Details).")
            return f'<section class="day" data-mode="{e(row["mode"])}">{body}<p class="none">{e(said)}</p></section>'
        left = row.get("attempts")
        if left and self.reset > self.now:
            body += f"<p>Free attempts left today: {_count(left)}.</p>"
        if old_source(row, 0, self.login):  # one older than the last reset only is what the banner says
            at = row["source_ms"] // 1000
            days = (_date_of(self.now) - _date_of(at)).days
            ago = {0: "today", 1: "yesterday"}.get(days, f"{days} days ago")
            body += (f'<p data-source="old">{SOURCE[row["mode"]]} was read from the game on {_day_text(_date_of(at))}, '
                     f"{pages.utc_text(at)[11:]} ({ago}). It may have changed since.</p>")
        if row.get("note"):
            body += ('<p class="muted">The calendar that was read ends before this day. We assume that it starts again from '
                     "the front.</p>")
        body += self.floors(row) if "teams" in row else self.team(row)
        return f'<section class="day" data-mode="{e(row["mode"])}">{body}</section>'

    def cards(self, date):
        return "".join(self.card(r) for r in self.of(date)) or "<p>None of these modes is open.</p>"


def _ends(doc, now):
    events = doc["events"]
    if not events.get("read"):
        return "<p>The list of events could not be read.</p>"
    again = {(x["type"], x["id"], x["time"]) for x in events["rows"] if x["kind"] == "opens"}
    items = {}
    for row in events["rows"]:
        if row["kind"] == "closes" and (row["type"], row["id"], row["time"]) in again:
            continue  # it goes on: the next round opens as this one closes
        if row["kind"] in ENDS and now < row["time"] <= now + int(events["days"]) * DAY:
            items.setdefault((row["time"], event_words(row)), row)
    out = []
    for at, text in items:
        date = _date_of(at)
        days = (date - _date_of(now)).days
        when = {0: "today", 1: "tomorrow"}.get(days, f"in {days} days")
        out.append(f"<li><b>{e(text[:1].upper() + text[1:])}</b>: {_day_text(date)}, {pages.utc_text(at)[11:]} ({when})</li>")
    return f"<ul>{''.join(out)}</ul>" if out else f"<p>Nothing ends in the next {int(events['days'])} days.</p>"


def _upgrade(app, name, now):
    """The first steps of the upgrade plan, or why there are none."""
    link = '<p><a href="/upgrades">The whole upgrade plan</a></p>'
    plan, _why = upgrades.load(getattr(app, "upgrades_root", None), name)
    if plan is None:
        return "<p>There is no upgrade plan yet.</p>" + link
    try:
        no = upgrades._refusal(app, name, plan, now)
        if no and no[1].startswith("You have logged in since"):
            made = levels.ms_text(plan["stamp"]["login_ms"])
            no = "login", f"This plan is from an older login ({made}). It will be made again after the next upgrade run."
        if no:
            return f'<p data-refused="{e(no[0])}">{e(no[1])}</p>' + link
        steps = re.findall("<li>(.*?)</li>", upgrades._now(upgrades._Words(app, plan), plan), re.S)[:3]
    except Exception:  # noqa: BLE001 - whatever a plan file can cause; /upgrades says what
        return "<p>The upgrade plan could not be read.</p>" + link
    return (f"<ol>{''.join(f'<li>{s}</li>' for s in steps)}</ol>" if steps else "<p>Nothing to buy now.</p>") + link


def _reset_in(doc, now):
    """The seconds to the next daily reset: the sheet's, carried on by whole days, else 00:00 UTC."""
    at = doc.get("next_daily") or (now // DAY + 1) * DAY
    return at - now if at > now else DAY - (now - at) % DAY


def _claims(doc, now):
    items = []
    for c in doc["counters"]:
        if c["role"] not in ("claim", "chore"):
            continue
        what = f"{c['mode']}: {c['noun']}" if c["mode"][:1].isupper() else c["noun"][:1].upper() + c["noun"][1:]
        what += " (this week)" if c["kind"] == "weekly" else ""
        if c["next_refresh"] <= now:
            items.append(e(what))  # its count was refilled since the sheet was made
        elif c["left"]:
            unsure = "" if c["open"] == "open" else ", if it is open for you"
            items.append(f"{e(what)}: {_count(c)}{unsure}")
    return f"<ul>{''.join(f'<li>{x}</li>' for x in items)}</ul>" if items else "<p>Nothing left to claim.</p>"


def _tech(day, doc):
    """The Details fold: the file, the ids and the texts of what was not resolved."""
    head = (f"<p>Sheet of {e(pages.utc_text(doc['now']))}, newest login {e(pages.utc_text(doc['newest_login']))}: "
           f"<code>today/{e(day.name)}-sheet.json</code>. Make it again: <code>{e(_command(day.name))}</code>. {e(day.roster_text)}</p>")
    rows = ["<tr><th>Date</th><th>Mode</th><th>Ids</th><th>Saved team</th></tr>"]
    for r in day.rows:
        ids = ", ".join(f"{k} {json.dumps(v)}" for k, v in sorted(r.items())
                        if k not in ("mode", "date", "team", "none", "teams", "note", "step", "closed") and v is not None)
        files = [t[2]["file"] for t in r.get("teams", ()) if t[2]] if "teams" in r else [r["team"]["file"]] if r["team"] else []
        tries = [f"floor {t[0]}: {t[3][1]}" for t in r.get("teams", ()) if t[3] and t[3][0] == "nowin"]
        said = ", ".join(files + tries) or (r["none"][1] if r["none"] else "")
        if r["none"] and r["mode"] in PC_ROWS:
            said += f" (searched by the row {PC_ROWS[r['mode']]} of scripts/pc.py)"
        rows.append(f"<tr><td>{e(r['date'])}</td><td>{e(r['mode'])}</td><td>{e(ids)}</td><td>{e(said)}</td></tr>")
    events = [f"<li>{e(pages.utc_text(x['time']))} {e(x['text'])}</li>" for x in doc["events"].get("rows", ())
              if not CJK.search(str(x["text"]))]
    why = f"<p>Events: {e(str(doc['events'].get('why')))}</p>" if doc["events"].get("why") else ""
    table = f'<table class="modes-list">{"".join(rows)}</table>'
    return modes_pages._details("today-details", f'{head}{table}{why}<ul>{"".join(events)}</ul>')


def _command(name):
    return f"python -m tools.today sheet --acct {name or 'NAME'}"


def _part(ident, title, body):
    return f'<section class="part" id="{ident}"><h2>{e(title)}</h2>{body}</section>'


def _body(app, name, doc, now):
    day, today = _Day(app, name, doc, now), _date_of(now)
    if not day.of(today):
        return (f'<p class="banner" data-old="1">This sheet has no row for today ({_day_text(today)}). Make a new one: '
                f"<code>{e(_command(name))}</code>.</p>")
    old = ('<p class="banner" data-login="old">Your newest saved login is from before the last daily reset. The counts here are what the '
           "reset refills, not what you have used since.</p>") if doc["newest_login"] < now // DAY * DAY else ""
    if day.roster is None or day.roster["source"] == "the cache":  # no roster file: `/modes` says the same sentence
        old += f'<p class="banner" data-roster="none">{e(day.roster_text)}</p>'
    tomorrow = today + datetime.timedelta(days=1)
    more = (f'<details class="tomorrow" data-key="today-tomorrow"><summary>Tomorrow ({_day_text(tomorrow)})</summary>'
            f"{day.cards(tomorrow)}</details>") if day.of(tomorrow) else ""
    return (f'{old}<p class="muted">{_day_text(today)}, as of your login of {e(levels.ms_text(doc["newest_login"] * 1000))}.</p>'
            + _part("play", "Play today", day.cards(today) + more) + _part("ends", "Ends soon", _ends(doc, now))
            + _part("upgrade", "Upgrade now", _upgrade(app, name, now))
            + _part("resets", f"Resets in {_span(_reset_in(doc, now))}", _claims(doc, now)) + _tech(day, doc))


def today_page(app):
    name = str(getattr(app.site, "name", None) or "")
    doc, why = load(getattr(app, "today_root", None), name)
    body = None
    if doc is not None:
        try:
            body = CSS + _body(app, name, doc, modes_pages._now(app))
        except Exception as err:  # noqa: BLE001 - whatever a sheet file can cause
            why = f"a sheet that cannot be drawn ({type(err).__name__})"
    if body is None:
        print(f"web: no day sheet: {why}", file=sys.stderr)
        body = f"<p>There is no sheet for today to show. Run <code>{e(_command(name))}</code>.</p>"
    note = modes_pages.refresh_note(app, name)  # asking starts the refresh; it says that the page updates by itself
    return pages.layout(TITLE, modes_pages._live(note[0] + body, 4 if note[1] else modes_pages.REFRESH_SECONDS), app.banners)
