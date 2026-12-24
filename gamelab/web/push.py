"""OPT-68: the "Push plan" panel of the line page and of the stage page, read from the account's plan file.

Why. `tools.push run` finds the fewest of our own lineups that win the stages ahead and writes them to
`<main work folder>/push/<account>/plan.json` (its shape and its check are `gamelab/push.py`). A line's
page says which lineup to use from which stage to which, and a stage's page shows the lineup that holds the stage, on the
hex board. Nothing else of either page changes, and no saved result or status does.

- **When there is a panel.** Only when `app.push_root` is set (`tools.web serve` sets it), the file passes
  `gamelab.push.check_doc` and is the site's account's, and the file holds the line, or the stage; else the panel is ""
  and the page is what it was. `tools.web check` builds an App without the attribute, as for the "Copied teams" panel.
- **A page never fails because of a plan file.** What `check_doc` lets through and a panel still cannot draw gives no
  panel and one line on stderr with the error's type.
- **What a lineup is said to do.** Only stages the plan holds are named: `gamelab.push.runs` cuts a segment where the
  stage numbers are not consecutive. "This lineup from stage A to stage B", and what was counted: the test battles of
  `seeds`, and the held-out battles, on seeds no search used, with the lower end of their exact 95% interval. The
  report of `tools.push` prints the same count and bound. Its bound is `tools.winprob.estimate`; this module, like
  `gamelab/web/ladder.py`, loads no `tools`, so `lower_bound` computes that end itself, and a test holds the two equal.
- **An earlier login.** As in `gamelab/web/ladder.py` `_stale`: a file whose `inputs.login_ms` is below the cache's
  `account_login_ms`, or of another pack than the site's, gets a line saying so and the rows stay. The line is absent,
  never "up to date": the site holds no digest of the hero records, and `tools.push run` judges what it plays again.
- **Names, tiles, chips and the artifact** are drawn by the functions that draw the "Copied teams" panel. A lineup's file
  row holds the ids of its extra units and pets, so each is named. It holds no artifact level, so none is shown.
- Every string from the file or the cache goes through `html.escape`; no `style=` and no script (the server's
  Content-Security-Policy forbids them).
"""
import html
import json
import math
import sys
from pathlib import Path

from gamelab import push
from gamelab.web import board, ladder, levels

e = html.escape
RUN = "Run the push plan again (<code>python -m tools.push run</code>)."
# the line page loads neither: the chips' size and the panel's look (the stage page has both already)
CSS = '<link rel="stylesheet" href="/static/stage.css"><link rel="stylesheet" href="/static/board.css">'
BARE = {"open": "No lineup tried here wins every test battle: a full search is needed.",
        "unknown": "Not searched yet, and no lineup reaches across."}


def load(root, name):
    """The checked plan file `<root>/<name>/plan.json`, or None: no root, no name (or one that is not a single folder
    name), no file, an unreadable or truncated one, one that fails `gamelab.push.check_doc`, or another account's."""
    if root is None or not name or Path(str(name)).name != str(name) or str(name) == "..":
        return None
    try:
        with open(Path(root) / str(name) / "plan.json", encoding="utf-8") as f:
            doc = push.check_doc(json.load(f))
    except (OSError, ValueError, RecursionError):  # ValueError: not JSON, not UTF-8, or not a version 1 plan file
        return None
    return doc if doc["inputs"]["acct"] == str(name) else None


def lower_bound(wins, n):
    """The lower end of the exact two-sided 95% interval for `wins` of `n` battles: the chance a battle at which
    `wins` or more of `n` has probability 2.5%. The same as `tools.winprob.clopper_pearson(wins, n)[0]`."""
    if wins == 0:
        return 0.0
    if wins == n:
        return 0.025 ** (1 / n)
    low, high = 0.0, 1.0
    for _ in range(60):
        p = (low + high) / 2
        lp, lq = math.log(p), math.log1p(-p)
        tail = math.fsum(math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp
                                  + (n - i) * lq) for i in range(wins, n + 1))
        low, high = (p, high) if tail < 0.025 else (low, p)
    return (low + high) / 2


def _segments(ln):
    """[(segment, its runs of (Stage ID, number), `gamelab.push.runs`)] of a file's line; neighbours without a lineup
    and of one status are one segment."""
    stages = [(s["stage"], s["number"]) for s in ln["stages"]]
    merged = []
    for s in ln["segments"]:
        if s["lineup"] is None and merged and merged[-1]["status"] == s["status"]:
            merged[-1] = {**merged[-1], "last": s["last"]}
        else:
            merged.append(s)
    return [(s, push.runs(push.Segment(s["lineup"] or s["status"], s["first"], s["last"]), stages)) for s in merged]


def _count(pairs):
    """The counts of played pairs: {"won", "battles", "errors", "secs" (the won battles' average, None without one),
    "held_won", "held" (held-out battles without the host errors), "all" (test and held-out battles)}."""
    battles = [b for p in pairs for b in p["battles"]]
    held = [b["result"] for p in pairs for b in p["held_out"] if b["result"] is not None]
    secs = [b["secs"] for b in battles if b["result"] == 1 and b["secs"] is not None]
    return {"won": sum(b["result"] == 1 for b in battles), "battles": len(battles),
            "errors": sum(b["result"] is None for p in pairs for b in p["battles"] + p["held_out"]),
            "all": sum(len(p["battles"]) + len(p["held_out"]) for p in pairs),
            "secs": sum(secs) / len(secs) if secs else None, "held_won": sum(r == 1 for r in held), "held": len(held)}


def _held(c):
    """The held-out count and bound in the words of `tools.push report`, "" with no held-out battle."""
    if not c["held"]:
        return ""
    return (f"{c['held_won']} of {c['held']} won; at least "
            f"{math.floor(lower_bound(c['held_won'], c['held']) * 1000) / 10:.1f}% a battle (95%)")


def _secs(c):
    return "-" if c["secs"] is None else f"{c['secs']:.1f}"


def _link(stage, number):
    return f'<a href="/stage/{int(stage)}">{int(number)}</a>'


def _ranges(runs):
    """`stage 5, stage 8 to stage 9`, with links."""
    return ", ".join(f"stage {_link(*r[0])}" + (f" to stage {_link(*r[-1])}" if len(r) > 1 else "") for r in runs)


def _held_lost(stages, pairs):
    """`lost a held-out battle on stage 5, 7`, or "". A host error is no loss."""
    lost = [_link(s, n) for s, n in stages if s in pairs
            and any(b["result"] not in (1, None) for b in pairs[s]["held_out"])]
    return f"lost a held-out battle on stage {', '.join(lost)}" if lost else ""


def _pairs(doc, lineup):
    return {p["stage"]: p for p in doc["played"] if p["lineup"] == lineup}


def _stale(app, name, doc):
    """One line for a file of an earlier login than the cache's (when the cache's `account_*` meta are this account's),
    else for one of another pack than the site's, else ""."""
    inputs = doc["inputs"]
    meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
    ms = str(meta.get("account_login_ms"))
    if meta.get("account_name") in (None, "", str(name)) and ms.isdigit() and inputs["login_ms"] < int(ms):
        return ('<p data-stale="login">This plan is of an earlier login than the newest the site holds '
                f"({e(levels.ms_text(int(ms)))}). {RUN}</p>")
    if app.site.pack and inputs["pack_hash"] != app.site.pack:
        return f'<p data-stale="pack">Out of date: this plan was played with another pack than the site holds. {RUN}</p>'
    return ""


def _intro(name, doc, ln):
    date = levels.ms_text(doc["inputs"]["login_ms"])
    login = "a login of unknown date" if date == "unknown" else f"the login of {date}"
    return (f"played with the heroes of {e(str(name))} as they were at {e(login)}. A test battle is one of "
            f"{len(ln['seeds'])} seeds, not the game's seed; a held-out battle is on a seed no search used.</p>")


def _open(app):
    """(account name, plan file) of the site's account, or None."""
    name = getattr(app.site, "name", None)
    doc = load(getattr(app, "push_root", None), name)
    return None if doc is None else (name, doc)


def _or_nothing(draw, *args):
    """What `draw` returns, or "" when it fails: the page is worth more than its panel."""
    try:
        return draw(*args)
    except Exception as err:  # noqa: BLE001 - whatever a plan file can cause
        print(f"web: no push plan panel ({type(err).__name__})", file=sys.stderr)
        return ""


def line_html(app, line):
    """The line page's panel, or "" without a valid plan file that holds stages of `line`."""
    return _or_nothing(_line_html, app, line)


def _line_html(app, line):
    got = _open(app)
    ln = next((x for x in got[1]["lines"] if x["line"] == line and x["stages"]), None) if got else None
    if ln is None:
        return ""
    from gamelab.web import pages  # it imports this module, inside `line_page`
    name, doc = got
    by_id = {r["id"]: [u[1] for u in r["units"] if u[0] == "hero"] for r in doc["lineups"]}
    names = pages.names_of(app.db, "unit", [t for team in by_id.values() for t in team])
    covered = push.covered_by(doc)
    mine = [covered[s["stage"]] for s in ln["stages"] if s["stage"] in covered]
    rows, used = [], 0
    for s, runs in _segments(ln):
        stages = [x for r in runs for x in r]
        where = _ranges(runs)
        where = where[0].upper() + where[1:] + (f" ({len(stages)} stages)" if len(stages) > 1 else "")
        if s["lineup"] is None:
            rows.append(f'<tr data-status="{e(s["status"])}"><td>{where}</td><td colspan="5">{e(BARE[s["status"]])}</td></tr>')
            continue
        used += 1
        pairs = _pairs(doc, s["lineup"])
        held = [pairs[x] for x, _ in stages if x in pairs]
        done = sum(x in covered for x, _ in stages)
        c = _count(held)
        notes = [f"not played yet on {len(stages) - done} of {len(stages)} stages" if done < len(stages) else "",
                 "carried into stages without a search of today's account" if s["source"] == "carried" else "",
                 _held_lost(stages, pairs), f"engine errors: {c['errors']} of {c['all']} battles did not finish" if c["errors"] else ""]
        rows.append(f'<tr data-status="covered"><td>{where}</td><td>{ladder._chips(app, pages, names, by_id[s["lineup"]])}</td>'
                    f'<td class="n" data-label="Won">{c["won"]} of {c["battles"]}</td>'
                    f'<td class="n" data-label="Seconds">{_secs(c)}</td>'
                    f'<td data-label="Held-out">{e(_held(c)) or "-"}</td><td>{"; ".join(x for x in notes if x)}</td></tr>')
    lineups = len(set(mine))
    body = (f"<p>The fewest of our own lineups for the stages ahead, {_intro(name, doc, ln)}{_stale(app, name, doc)}"
            f"<p>{len(mine)} of {len(ln['stages'])} stages covered by {lineups} lineup{'' if lineups == 1 else 's'}.</p>"
            '<table class="teams push"><tr><th>Stages</th><th>Use this lineup</th><th class="n">Won</th>'
            '<th class="n">Seconds</th><th>Held-out</th><th></th></tr>' + "".join(rows) + "</table>")
    return CSS + pages.panel("push", "Push plan", body, used)


def _card(app, pages, row, lineup, enemy_names):
    """The lineup's card, as the "Copied teams" pick is drawn: the board with the enemy lineup and the lineup's units
    on their squares (no board when the cache has no squares), then the artifact and the team row."""
    squares = {str(k): tuple(v) for k, v in app.squares.items()} if app.squares else None
    heroes = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    names = pages.names_of(app.db, "unit", [u[1] for u in row["units"]])
    # a pet's own extra unit is ["sub", id, square, None] in a formation row
    units = [("pet" if u[0] == "sub" and len(u) == 4 and u[3] is None else u[0], u[1], str(u[2])) for u in row["units"]]
    cards = [pages._tile(app, names, tid, None, heroes, pet=kind != "hero") for kind, tid, _ in units]
    out = ['<section class="stagecard push">']
    team = [pages._tile(app, names, tid, squares[slot], heroes, pet=kind == "pet") for kind, tid, slot in units
            if slot in squares] if squares else []
    if squares:
        foes = [pages._tile(app, enemy_names, u["tid"], u["cell"], heroes) for u in (lineup["units"] if lineup else [])]
        out.append(board.field_svg(foes, squares, team))
    out.append(board.team_html(cards, ladder._artifact(app, pages, {"artifact": row["artifact"], "artifact_level": None})))
    if squares and len(team) < len(units):
        out.append(f'<p class="muted">This cache has no square for {len(units) - len(team)} of {len(units)} units of '
                   'this lineup: they are not drawn on the board.</p>')
    return "".join(out) + "</section>"


def stage_html(app, stage, lineup, enemy_names):
    """The stage page's panel, or "" without a valid plan file that holds `stage`. `lineup` is the stage's enemy lineup
    (None: none in the cache) and `enemy_names` its `pages.names_of` rows, as `pages.stage_page` holds them."""
    return _or_nothing(_stage_html, app, stage, lineup, enemy_names)


def _stage_html(app, stage, lineup, enemy_names):
    got = _open(app)
    ln = next((x for x in got[1]["lines"] if any(s["stage"] == stage for s in x["stages"])), None) if got else None
    if ln is None:
        return ""
    from gamelab.web import pages  # it imports this module, inside `stage_page`
    name, doc = got
    s, runs = next((s, x) for s, x in _segments(ln) if any(i == stage for r in x for i, _ in r))
    stages = [x for r in runs for x in r]
    run = next(r for r in runs if any(i == stage for i, _ in r))
    others = [r for r in runs if r is not run]
    plan = f' <a href="/line/{int(ln["line"])}">The whole plan of this line</a>.'
    head = f"<p>From the plan with the fewest of our own lineups for the stages ahead, {_intro(name, doc, ln)}"
    if s["lineup"] is None:
        return pages.panel("push", "Push plan", f'{head}{_stale(app, name, doc)}<p>{e(BARE[s["status"]])}{plan}</p>',
                           open_=False)
    pairs = _pairs(doc, s["lineup"])
    here = _count([pairs[stage]] if stage in pairs else [])
    if here["battles"]:
        said = f"On this stage it won {here['won']} of {here['battles']} test battles, {_secs(here)} s on average."
    else:
        said = "It has not been played on this stage yet."
    if s["source"] == "carried":
        said += " It was carried into stages without a search of today's account."
    if here["errors"]:
        said += f" Engine errors on this stage: {here['errors']} of {here['all']} battles did not finish."
    body = [head, _stale(app, name, doc), f"<p>This lineup {'from' if len(run) > 1 else 'for'} {_ranges([run])}. "
            + (f"The plan also has it for {_ranges(others)}. " if others else "") + f"{said}{plan}</p>"]
    held = _held(_count([pairs[x] for x, _ in stages if x in pairs]))
    if held:
        lost = _held_lost(stages, pairs)
        body.append(f"<p>Held-out battles over these stages: {e(held)}{'; ' + lost if lost else ''}.</p>")
    row = next(r for r in doc["lineups"] if r["id"] == s["lineup"])
    body.append(_card(app, pages, row, lineup, enemy_names))
    return pages.panel("push", "Push plan", "".join(body))
