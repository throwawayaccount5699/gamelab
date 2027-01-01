"""OPT-68: the plan for the stages ahead, on the line page and on the stage page, as plain data read from the account's plan file.

Why. `tools.push run` finds the fewest of our own lineups that win the stages ahead and writes them to
`<main work folder>/push/<account>/plan.json` (its shape and its check are `gamelab/push.py`). A line's
page says which lineup to use from which stage to which, and a stage's page shows the lineup that holds the stage, on the
board. Nothing else of either page changes, and no saved result or status does.

- **When there are facts.** Only when `app.push_root` is set (`tools.web serve` sets it), the file passes
  `gamelab.push.check_doc` and is the site's account's, and the file holds the line, or the stage; else they are None.
  `tools.web check` builds an App without the attribute, as for the copied teams.
- **A page never fails because of a plan file.** What `check_doc` lets through and this module still cannot read gives None
  and one line on stderr with the error's type.
- **What a lineup is said to do.** Only stages the plan holds are named: `gamelab.push.runs` cuts a segment where the
  stage numbers are not consecutive. "This lineup from stage A to stage B", and what was counted: the test battles of
  `seeds`, and the held-out battles, on seeds no search used, with the lower end of their exact 95% interval. The
  report of `tools.push` prints the same count and bound. Its bound is `tools.winprob.estimate`; this module, like
  `gamelab/web/ladder.py`, loads no `tools`, so `lower_bound` computes that end itself, and a test holds the two equal.
- **One battle.** A stage that `tools.push climb` accepted on one battle (the pair's key `accept`, by `seconds`) is not said to
  have won its test battles: `one` is its sentence, with the seconds and the chance to win again, and a line's row leaves
  it out of `won`, `of` and `secs`, until it has won every search seed: then its numbers say more. The file does not name a wall or a stage that only a search passed, so neither do the pages.
- **An earlier login.** As in `gamelab/web/ladder.py` `_stale`: a file whose `inputs.login_ms` is below the cache's
  `account_login_ms`, or of another pack than the site's, has a `stale` state and the rows stay. No state is not
  "up to date": the site holds no digest of the hero records, and `tools.push run` judges what it plays again.
- **Names, units and the artifact** come from the functions that serve the copied teams. A lineup's file
  row holds the ids of its extra units and pets, so each is named. It holds no artifact level, so none is shown.
"""
import json
import math
import sys
from pathlib import Path

from gamelab import push
from gamelab.web import ladder, levels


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


def _by_one(pair, seeds):
    """Whether the stage was accepted on one battle, and has not won each of the line's `seeds` since (an audit, `tools.push run`)."""
    return pair.get("accept", {}).get("by") == "seconds" and sum(b["result"] == 1 for b in pair["battles"]) < len(seeds)


def _one(pairs, seeds, stages=1):
    """The sentence on those of `pairs` that were accepted on one battle, on the first of the line's `seeds`; None without one."""
    mine = [p for p in pairs if _by_one(p, seeds)]
    if not mine:
        return None
    secs = [b["secs"] for p in mine for b in p["battles"] if b["seed"] == seeds[0] and b["secs"] is not None]
    time, chance = f" in {max(secs):.1f} s" if secs else "", f"{min(p['accept']['chance'] for p in mine):.1%}"
    if stages == 1:
        return f"Carried here from another stage and accepted on one battle: won{time}, with a chance of {chance} to win again."
    return (f"A carried team, accepted on one battle a stage, on {len(mine)} of {stages} stages: won{time}{' at the most' if secs else ''}, "
            f"with a chance of {chance} or more to win again.")


def _pairs(doc, lineup):
    return {p["stage"]: p for p in doc["played"] if p["lineup"] == lineup}


def _age(app, name, doc):
    """(`login` for a file of an earlier login than the cache's, when the cache's `account_*` meta are this account's, `pack` for one of
    another pack than the site's, else None; the cache's login in ms for the first)."""
    inputs = doc["inputs"]
    meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
    ms = str(meta.get("account_login_ms"))
    if meta.get("account_name") in (None, "", str(name)) and ms.isdigit() and inputs["login_ms"] < int(ms):
        return "login", int(ms)
    return ("pack" if app.site.pack and inputs["pack_hash"] != app.site.pack else None), None


def _open(app):
    """(account name, plan file) of the site's account, or None."""
    name = getattr(app.site, "name", None)
    doc = load(getattr(app, "push_root", None), name)
    return None if doc is None else (name, doc)


def _or_nothing(draw, *args):
    """What `draw` returns, or None when it fails: the page is worth more than its panel."""
    try:
        return draw(*args)
    except Exception as err:  # noqa: BLE001 - whatever a plan file can cause
        print(f"web: no push plan panel ({type(err).__name__})", file=sys.stderr)
        return None


def line_facts(app, line):
    """What the line page says of the plan, or None without a valid plan file that holds stages of `line`."""
    return _or_nothing(_line_facts, app, line)


def _held_facts(c):
    """{"won", "of", "least"}: the extra battles and the chance a battle that they prove, `94.0%`; None without one."""
    if not c["held"]:
        return None
    return {"won": c["held_won"], "of": c["held"], "least": f"{math.floor(lower_bound(c['held_won'], c['held']) * 1000) / 10:.1f}%"}


def _stage_link(stage, number):
    return {"number": int(number), "href": f"/stage/{int(stage)}"}


def _run(stages):
    return {"first": _stage_link(*stages[0]), "last": _stage_link(*stages[-1]) if len(stages) > 1 else None}


def _lost(stages, pairs):
    """The stages on which an extra battle was lost. A host error is no loss."""
    return [_stage_link(s, n) for s, n in stages if s in pairs and any(b["result"] not in (1, None) for b in pairs[s]["held_out"])]


def _common(app, name, doc, ln):
    """What both pages say of the plan's age, and the notes for their Details. `shown` puts the times in words."""
    stale, newest = _age(app, name, doc)
    return {"stale": stale, "newest_ms": newest, "login_ms": doc["inputs"]["login_ms"], "battles": len(ln["seeds"]),
            "details": [f"Plan for the stages ahead: account folder {name}, played at the login of {levels.ms_text(doc['inputs']['login_ms'])}. "
                        "A new one is made by: python -m tools.push run"]}


def login(plan):
    """The plan's login in seconds, None for a time that is no date."""
    return None if levels.ms_text(plan["login_ms"]) == "unknown" else plan["login_ms"] // 1000


def shown(plan, say):
    """The plan's facts as the page takes them: times are words (`home._Say`), and what only Python or Details needs is left out."""
    out = {k: v for k, v in plan.items() if k not in ("login_ms", "newest_ms", "details")}
    return {**out, "login": [say.date(login(plan))] if login(plan) is not None else None,
            "newest": [say.date(plan["newest_ms"] // 1000)] if plan["newest_ms"] else None}


def _line_facts(app, line):
    got = _open(app)
    ln = next((x for x in got[1]["lines"] if x["line"] == line and x["stages"]), None) if got else None
    if ln is None:
        return None
    from gamelab.web import pages  # it imports this module, inside `line_doc`
    name, doc = got
    by_id = {r["id"]: [u[1] for u in r["units"] if u[0] == "hero"] for r in doc["lineups"]}
    heroes = pages.hero_facts(app, [t for team in by_id.values() for t in team])
    covered = push.covered_by(doc)
    rows = []
    for s, runs in _segments(ln):
        stages = [x for r in runs for x in r]
        row = {"state": s["status"] if s["lineup"] is None else "covered", "runs": [_run(r) for r in runs], "stages": len(stages)}
        if s["lineup"] is not None:
            pairs = _pairs(doc, s["lineup"])
            here = [pairs[x] for x, _ in stages if x in pairs]
            c, full = _count(here), _count([p for p in here if not _by_one(p, ln["seeds"])])
            row["team"] = {
                "heroes": [heroes[t] for t in by_id[s["lineup"]]], "one": _one(here, ln["seeds"], len(stages)),
                "won": full["won"], "of": full["battles"], "secs": None if full["secs"] is None else f"{full['secs']:.1f}",
                "held": _held_facts(c), "lost": _lost(stages, pairs), "carried": s["source"] == "carried",
                "unplayed": sum(x not in covered for x, _ in stages), "errors": {"n": c["errors"], "of": c["all"]} if c["errors"] else None}
        rows.append(row)
    mine = [covered[s["stage"]] for s in ln["stages"] if s["stage"] in covered]
    return {**_common(app, name, doc, ln), "covered": len(mine), "stages": len(ln["stages"]), "teams": len(set(mine)), "rows": rows}


def stage_facts(app, stage):
    """What the stage page says of the plan, or None without a valid plan file that holds `stage`."""
    return _or_nothing(_stage_facts, app, stage)


def _stage_facts(app, stage):
    got = _open(app)
    ln = next((x for x in got[1]["lines"] if any(s["stage"] == stage for s in x["stages"])), None) if got else None
    if ln is None:
        return None
    from gamelab.web import pages  # it imports this module, inside `stage_doc`
    name, doc = got
    s, runs = next((s, x) for s, x in _segments(ln) if any(i == stage for r in x for i, _ in r))
    stages, run = [x for r in runs for x in r], next(r for r in runs if any(i == stage for i, _ in r))
    out = {**_common(app, name, doc, ln), "state": "covered" if s["lineup"] is not None else s["status"], "href": f"/line/{int(ln['line'])}#push", "team": None}
    if s["lineup"] is None:
        return out
    pairs = _pairs(doc, s["lineup"])
    here, row = _count([pairs[stage]] if stage in pairs else []), next(r for r in doc["lineups"] if r["id"] == s["lineup"])
    # a pet's own extra unit is ["sub", id, square, None] in a formation row
    units = [("pet" if u[0] == "sub" and len(u) == 4 and u[3] is None else u[0], u[1], u[2]) for u in row["units"]]
    return {**out, "team": {
        "run": _run(run), "others": [_run(r) for r in runs if r is not run], "one": _one([pairs[stage]] if stage in pairs else [], ln["seeds"]), "won": here["won"], "of": here["battles"],
        "secs": None if here["secs"] is None else f"{here['secs']:.1f}", "carried": s["source"] == "carried", "errors": {"n": here["errors"], "of": here["all"]} if here["errors"] else None,
        "held": _held_facts(_count([pairs[x] for x, _ in stages if x in pairs])), "lost": _lost(stages, pairs),
        "units": pages.unit_facts(app, units), "artifact": ladder.artifact(app, row["artifact"], None)}}
