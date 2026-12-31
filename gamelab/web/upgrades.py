"""OPT-69: `/upgrades`, what to spend the season's upgrade materials on, read from the account's plan file.

Why. `tools.upgrades plan` works out what can be bought without taking anything from an upgrade one may still want, and
writes it to `upgrades/<account>/plan.json` of the hot-update work folder. The page says it in the game's words, for a
reader who knows the game and not the tool. It computes nothing about the game and loads no `tools`.

- **When there is a plan.** `app.upgrades_root` is set (`tools.web serve` sets it), the file is one `check_doc` passes and
  it is the site's account's. Else the page says that there is none, and stderr gets one line with the reason.
- **Only the list "Buy now" is numbered.** What waits, what is short and what is not decided stand in sections of their own,
  each opening with what it is, so none of them reads as advice.
- **An old plan is shown, never hidden.** `_reasons` says why a plan may be off: it failed its own check on a step, it is not of the
  account's newest login (the later of the site cache's and the roster file's, which a new login renews first) or season, or the tables it
  reads are another pack's. `fresh` makes one line of it with the gravest reason; its fold has them all. A plan that failed its check or is not
  of the running season is not to be followed (`follow`), and the page keeps its parts in a closed fold. A part that cannot be read is in `lost`.
- **What you hold** is what is left after the list: the plan's `balance` is taken after its steps (READ IN CODE tools/upgrades.py `build_plan`).
- **Income of an earlier login** is in the section "Not counted" and never in the list of what to do.
- **What-if battles** (`valued.json`, copied into the plan) are labelled so: the account does not have those upgrades.
- **Names** are the game's own, which the tool took from the language table into the file's `called`. A text with a Chinese
  character is never shown.
- `upgrades_doc` is the page as plain data, nothing escaped, and webui/src/pages/Upgrades.jsx draws it.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

from gamelab.web import art, levels

TITLE = "Upgrades"
CJK = re.compile("[⺀-鿿豈-﫿＀-￯]")
PHANTOM, ARTIFACT = "pet", "artifact"
FAMILY = {PHANTOM: ("Phantom", "Phantoms"), ARTIFACT: ("artifact", "artifacts")}
SOURCES = {"own push plan": "teams planned for the next stages", "own saved winners ahead": "saved winners on the stages ahead",
           "own Legend Trial winners": "saved Legend Trial winners"}
WHY = {"every source agrees, own teams of today's inputs": "{teams} use it, and so do most stored records",
       "every source agrees, own teams from an earlier login":
           "{teams} use it (they are from an earlier login), and so do most stored records",
       "own sources not read": "your saved teams were not read", "no own source names one": "no saved team of yours names one",
       "own sources name different targets": "your saved teams use different ones",
       "the records use another one most": "most stored records use another one than your teams",
       "the one own teams field has no levels to buy": "the one your teams use has no levels to buy this season"}
PROOF = {"won on today's inputs": "you have a saved win for it",
         "won on an earlier login or pack, needs a fresh run": "your saved win is from an earlier login, so it is not counted",
         "no saved win reaches it": "no saved win reaches it",
         "not counted: needs saving": "not counted, because you would have to save up for it",
         "not counted: it would spend what a chain needs": "not counted, because it costs what an upgrade below needs"}
VERDICT = {"confirmed": "holds up", "weak": "not sure enough", "not the upgrade": "winnable without it",
           "no flip": "does not win the stage", "not established": "not known: battles are missing", "not played": "not played",
           "out of date": "out of date: a later search beat the stage"}


def check_doc(doc, name):
    """The plan `doc` of the account `name`; ValueError says what is wrong with it."""
    if not isinstance(doc, dict) or doc.get("version") != 1:
        raise ValueError("not a version 1 plan")
    if doc.get("acct") != name:
        raise ValueError("another account's plan")
    want = {"timeline": list, "rounds": list, "held_back": list, "blocked": list, "not_offered": list, "earlier": list,
            "fronts": list, "valued": list, "stamp": dict, "checked": dict, "called": dict, "levels": dict, "balance": dict,
            "order": dict, "why": dict, "season_span": list}
    bad = [k for k, t in want.items() if not isinstance(doc.get(k), t)]
    if bad:
        raise ValueError(f"no {bad[0]}")
    return doc


NO_ROOT, NO_NAME, NO_FILE = NO_PLAN = ("no upgrades folder is set", "the site has no account name", "no plan file")


def load(root, name):
    """(plan, None) of `<root>/<name>/plan.json`, or (None, why there is none)."""
    if root is None:
        return None, NO_ROOT
    if not name or Path(str(name)).name != str(name) or str(name) == "..":
        return None, NO_NAME
    try:
        with open(Path(root) / str(name) / "plan.json", encoding="utf-8") as f:
            return check_doc(json.load(f), str(name)), None
    except FileNotFoundError:
        return None, NO_FILE
    except (OSError, ValueError, RecursionError) as err:  # ValueError: not JSON, not UTF-8, or refused by check_doc
        known = type(err) is ValueError  # the text of check_doc; another error may quote the file
        return None, str(err) if known else f"a file that cannot be read ({type(err).__name__})"


class _Words:
    """The plan's keys in the game's words, as plain text."""

    def __init__(self, app, doc):
        self.app, self.doc, self._factions = app, doc, None
        row = app.db.execute("SELECT value FROM meta WHERE key='mode_names'").fetchone()
        towers = (json.loads(row[0]).get("towers") if row else None) or []
        self.towers = {t.get("tid"): t["name"] for t in towers
                       if t.get("kind") == "legend-trial" and t.get("season") == doc.get("season") and t.get("name")}

    def plain(self, text):
        """`text`, or "" when it is no text or holds a Chinese character."""
        return "" if not isinstance(text, str) or CJK.search(text) else text

    def target(self, key):
        name = self.plain(self.doc["called"].get(key))
        return name or f"an unnamed {FAMILY.get(str(key).split(':')[0], ('upgrade',))[0]}"

    def icon(self, key):
        """The address of the picture of an artifact, or of the faction in a Phantom's name; None without one."""
        kind, _, ident = str(key).partition(":")
        amap, root = getattr(self.app, "art", None), getattr(self.app, "art_root", None)
        if kind == ARTIFACT and ident.isdecimal():
            return art.url(amap, root, "fairy", ident)
        faction = re.search(r" \((\w+)\)$", self.target(key)) if kind == PHANTOM and amap else None
        return faction and self.factions(amap, root).get(faction[1])

    def factions(self, amap, root):
        """{the name of a faction: the address of its picture}, by a hero of each."""
        if self._factions is None:
            from gamelab.web import hero_pages
            tags = dict(self.app.db.execute("SELECT json_extract(json, '$.tag'), min(id) FROM heroes GROUP BY 1"))
            self._factions = {name: art.url(amap, root, "faction", tags[tag]) for tag, name in hero_pages.label_names(self.app.db, "faction").items() if tag in tags}
        return self._factions

    def asset(self, key):
        return self.plain(self.doc["called"].get(key)) or "an unnamed item"

    def amount_rows(self, cost):
        """[(the name or "", the amount)] of `cost`; what has no name comes last."""
        rows = sorted(cost.items(), reverse=True)
        rows.sort(key=lambda kv: not self.plain(self.doc["called"].get(kv[0])))
        return [(self.plain(self.doc["called"].get(k)), f"{int(a):,}") for k, a in rows]

    def amounts(self, cost):
        """`30 Blue Dust and 3 Red Dust`."""
        return _and([f"{a} " + (name or "of an unnamed item") for name, a in self.amount_rows(cost)]) or "nothing"

    def tower(self, n):
        return self.plain(self.towers.get(n)) or f"Legend Trial tower {int(n)}"

    def place(self, text):
        """A line, a tower or a list of stage ranges, as the plan names them."""
        text = re.sub(r"\btower (\d+)", lambda m: self.tower(int(m[1])), str(text))
        text = self.plain(re.sub(r"\bregular (?=AFK|Phantimal)", "", text)) or "another place"
        return text[0].upper() + text[1:]

    def reward(self, row):
        where = (f"{self.tower(row['tower'])} floor {int(row['at'])}" if row["source"] == "tower" else
                 f"resonance level {int(row['at'])}" if row["source"] == "resonance" else
                 f"the reward for {int(row['at'])} season stages")
        return f"{where} ({int(row['ahead'])} away)"


def _and(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1] if parts else ""


def _grouped(timeline):
    """The buys of one target in a row as one step with "frm"."""
    out = []
    for s in timeline:
        last = out[-1] if out else {}
        if s["kind"] == "buy" and last.get("kind") == "buy" and (last["target"], last["why"]) == (s["target"], s["why"]):
            last.update(to=s["to"], cost=Counter(last["cost"]) + Counter(s["cost"]), advance=last["advance"] or s["advance"])
        else:
            out.append({**s, "frm": s["to"] - 1} if s["kind"] == "buy" else s)
    return out


def claim_step(doc):
    """The step that claims the rewards the account has reached, or None."""
    steps = [s for s in doc["timeline"] if s["kind"] == "claim"]  # every step is read, so a broken one is said and not passed over
    return steps[0] if steps else None


def _claim(w, doc):
    s = claim_step(doc)
    return None if s is None else {"rewards": len(s["rows"]), "pays": w.amounts(s["pays"])}


def _teams_using(doc, target):
    """Who of the account's own teams uses `target`, which most teams of each source do: all of them, or the count of the source where
    the fewest do, as the table of the page gives it."""
    try:
        rows = [(s["counts"].get(target, 0), sum(s["counts"].values()), s["name"]) for f in doc["fronts"]
                if f["kind"] == target.split(":")[0] for s in f["sources"]]
        n, of, source = min((r for r in rows if r[0]), key=lambda r: r[0] / r[1])
    except (KeyError, TypeError, AttributeError, ValueError):  # no table or a broken one: the count is lost, not the list
        return "most of your saved teams"
    if all(n == of for n, of, _ in rows):
        return "all your saved teams"
    return f"{int(n):,} of {int(of):,} teams in your {SOURCES.get(source, 'saved teams')}"


def _why(doc, step):
    if step.get("valued"):
        return "what-if battles confirm it"
    if step["why"] == "safe":
        return "it puts no undecided upgrade out of reach"
    return WHY.get(step["why"], "").format(teams=_teams_using(doc, step["target"]))


def now_items(w, doc):
    """The steps of "Buy now" in order as plain data, no HTML: `kind`, `name`, `from`, `to`, `cost`, `pays` and `why`. What a step does not have is
    None, `why` then ""."""
    out = []
    for s in _grouped(doc["timeline"]):
        x = {"kind": s["kind"], "name": "", "from": None, "to": None, "cost": None, "pays": None, "why": ""}
        if s["kind"] == "buy":
            out.append({**x, "name": w.target(s["target"]), "from": int(s["frm"]), "to": int(s["to"]), "cost": w.amounts(s["cost"]),
                        "why": _why(doc, s)})
        elif s["kind"] == "resonance":
            out.append({**x, "name": "Resonance", "from": int(s["from"]), "to": int(s["to"]), "cost": w.amounts(s["cost"]),
                        "pays": w.amounts(s["pays"])})
        elif s["kind"] == "play":
            out.append({**x, "name": w.place(s["name"]), "pays": w.amounts(s["pays"])})
    return out


def _now_facts(w, doc):
    """`now_items` with the `icon` of each and its `costs` one by one."""
    b, steps = doc.get("set_back"), [s for s in _grouped(doc["timeline"]) if s["kind"] in ("buy", "resonance", "play")]
    items = [{**x, "icon": w.icon(s.get("target")), "costs": [{"name": name or "An unnamed item", "amount": a} for name, a in w.amount_rows(s.get("cost") or {})]}
             for x, s in zip(now_items(w, doc), steps)]
    return {"items": items, "set_back": {
        "name": w.target(b["target"]), "from": int(b["frm"]), "to": int(b["to"]), "need": int(b["need"]), "material": w.asset(b["material"]),
        "short": int(b["short"]), "without": int(b["without"] or 0)} if b else None}


def _next(w, row):
    """An open reward: what it is and how far away, its amount and whether a win for it is saved."""
    return {"reward": w.reward(row), "amount": int(row["amount"]), "proof": PROOF.get(row["proof"], "not counted")}


def _trade(w, doc):
    """How many of each undecided family can be raised together, and what raising all of them would cost."""
    out = []
    runs = next((r["runs"] for r in doc["rounds"] if r["runs"]), {})
    for kind, r in runs.items():
        n, k = int(r["n"]), int(r["k"])
        x = {"family": FAMILY[kind][0], "why": WHY.get(doc["why"].get(kind), "").format(teams="most of your saved teams"), "count": n, "can": k,
             "any": False, "level": None, "names": [], "pick": [], "trade": None}
        out.append(x)
        if not n:
            continue
        ends = {y["to"] for y in r["runs"]}
        x.update(level=int(min(ends)) if len(ends) == 1 else None, names=[w.target(y["target"]) for y in r["runs"]],
                 pick=[w.target(t) for t in r["pick"]], any=k not in (0, n) and bool(r["any"]))
        t = r.get("trade")
        if t:
            x["trade"] = {"material": w.asset(t["material"]), "left": int(t["left"]), "short": int(t["short"]), "need": int(t["need"]),
                          "name": None if any(y["target"] == t["target"] for y in r["runs"]) else w.target(t["target"]),
                          "level": int(t["cap"]), "before": int(t["before"] or 0), **_facts(w, doc, r, t)}
    return out or None


def _facts(w, doc, run, t):
    """The next reward with the material of a trade, None when the season has none left, and what else its last level takes."""
    row, also = t.get("row"), []
    chain = next((c for r in doc["rounds"] for x in r["chains"].values() for c in x if c["target"] == t["target"]), None)
    spent = {k for r in run["runs"] for k in r["cost"]}
    for k, need in sorted((chain or {"needs": {}})["needs"].items()):
        if k not in spent:
            later = None  # "Rewards not counted" says that it cannot be drawn
            if all("pays" in p for p in doc["earlier"]):
                later = int(sum(p["pays"].get(k, 0) for p in doc["earlier"]))
            also.append({"material": w.asset(k), "need": int(need), "have": int(doc["balance"].get(k, 0)), "later": later})
    return {"next": None if row is None else {**_next(w, row), "covers": bool(row["covers"])}, "also": also}


def _lever(w, text):
    m = re.fullmatch(r"(pet:\d+|artifact:\d+)=\+(\d+)", str(text))
    return f"{w.target(m[1])}, {int(m[2])} level{'' if m[2] == '1' else 's'} more" if m else "another upgrade"


def _what_if(w, doc):
    rows = []
    for v in doc["valued"]:
        h = v.get("held_out") or {}
        won = [{"wins": int(h[k]["wins"]), "of": int(h[k]["n"])} if h.get(k) else None for k in ("lever", "none")]
        said = VERDICT.get(v["verdict"], "not known")
        if v["verdict"] == "confirmed" and not v["advanced"]:
            said += ", but an earlier stage still stops you, so it is not in the list"
        rows.append({"stage": int(v["stage"]), "name": f"{w.place(v['front'])} {w.plain(str(v['shown']))}", "upgrade": _lever(w, v["lever"]),
                     "verdict": v["verdict"] if v["verdict"] in VERDICT else "not known", "said": said, "with": won[0], "without": won[1]})
    if not rows:
        return None
    late = []
    for p in doc.get("pending") or ():
        if p["short"]:
            why = f"you cannot pay the whole now, {w.amounts(p['short'])} short"
        elif p["why"] == "waits":
            why = f"you can pay it, but it would spend what {w.target(p['behind']) if p['behind'] else 'a better one'} needs"
        else:
            why = _gate(p["why"])
        late.append({"name": w.target(p["target"]), "to": int(p["to"]), "why": why})
    return {"rows": rows, "whole": late}


def _held(w, doc, name):
    return {"items": [{"name": w.target(h["target"]), "icon": w.icon(h["target"]), "from": int(h["to"]) - 1, "to": int(h["to"]), "skill": bool(h["advance"]),
                       "cost": w.amounts(h["cost"])} for h in doc["held_back"]],
            "command": f"python -m tools.upgrades value --acct {name} --plan"} if doc["held_back"] else None


def _gate(why):
    why = str(why)
    if why.startswith("locked"):
        return "locked in the game for now"
    if why.startswith("unresolved cost"):
        return "its price is not known"
    if "last level" in why:
        return "this season has no such level"
    if why.startswith("the season's open rows"):
        return "this season's open rewards do not pay enough of what the next skill level costs"
    return "whether it is open is not known"


def _blocked(w, doc):
    items = []
    for b in doc["blocked"]:
        x = {"name": w.target(b["target"]), "icon": w.icon(b["target"]), "from": int(b["to"]) - 1, "to": int(b["to"]), "short": None, "why": None, "next": []}
        items.append(x)
        if not b["short"]:
            x["why"] = _gate(b["why"])
            continue
        x["short"], near = w.amounts(b["short"]), b.get("nearest") or {}
        x["next"] = [{"material": w.asset(k), "reward": _next(w, near[k]) if near.get(k) else None} for k in b["short"]]
    said = {b["target"] for b in doc["blocked"]}
    ends = [{"name": w.target(t), "why": _gate(why)} for t, why in (doc.get("ends") or {}).items() if t not in said]
    idle = {}
    for x in doc["not_offered"]:
        idle.setdefault(tuple(x["for"]), []).append(w.target(x["target"]))
    out = {"items": items, "ends": ends, "idle": [{"names": who, "for": [w.target(t) for t in top]} for top, who in idle.items()],
           "no_levels": [[w.target(t) for t in ts] for ts in (doc.get("no_levels") or {}).values() if ts]}
    return out if any(out.values()) else None


def _income(w, doc):
    wanted = set(doc["balance"])
    return [{"name": w.place(p["name"]), "pays": w.amounts({k: a for k, a in p["pays"].items() if k in wanted})} for p in doc["earlier"]] or None


def _holds(w, doc):
    """What is left of each material the plan counts: its `balance` is taken after every step of the list, not at the login."""
    return [{"name": w.asset(k), "left": int(n)} for k, n in doc["balance"].items()] or None


def _teams(w, source):
    """What the teams of one own source use, the two most used; `name` None for teams without one."""
    counts, total = source["counts"], sum(source["counts"].values())
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:2]
    return {"source": SOURCES.get(source["name"], "saved teams"), "fresh": bool(source["fresh"]),
            "uses": [{"name": w.target(k) if ":" in k else None, "teams": int(n), "of": int(total)} for k, n in top]}


def _records(w, doc):
    rows = []
    for f in doc["fronts"]:
        got = [{"name": w.target(r["target"]) if r["target"] in doc["called"] else w.plain(r["name"]) or "an unnamed one",
                "teams": int(r["teams"]), "of": int(r["of"]), "levels": [int(x) for x in r["levels"] or ()],
                "own": None if r["own"] is None else int(r["own"])} for r in f.get("rows") or ()]
        rows.append({"where": w.place(f["name"]), "family": FAMILY[f["kind"]][0], "teams": [_teams(w, s) for s in f["sources"]], "records": got})
    return rows


def _roster_login(app, name):
    """The login of the account's roster file in ms, 0 when there is no usable file."""
    from gamelab.web import modes
    try:
        return int(modes.read_roster(app.modes_root, name)["login_ms"])
    except Exception:  # noqa: BLE001 - no folder, no file or a broken one: the site's own login stands
        return 0


def latest_login(app, name):
    """The newest login of the account in ms, the later of the site cache's and the roster file's; None when the cache is not its."""
    meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
    ms = str(meta.get("account_login_ms"))
    return max(int(ms), _roster_login(app, name)) if meta.get("account_name") == name and ms.isdigit() else None


def _season(doc):
    """(start, end) of the plan's season in seconds, or None when the plan does not say."""
    span = doc["season_span"]
    return tuple(span) if len(span) == 2 and all(isinstance(x, (int, float)) and 0 <= x < 1e11 for x in span) else None  # a time that a calendar has


def _reasons(app, name, doc, now):
    """[(what it is about, one sentence)] of why the plan may be off, the gravest first; [] for a plan to follow as it is.
    What an old plan lacks is a reason too."""
    out = []
    c, buys = doc["checked"], sum(isinstance(s, dict) and s.get("kind") == "buy" for s in doc["timeline"])
    if c.get("fails") != [] or not c.get("ok") == c.get("buys") == buys:
        out.append(("check", "Warning: this plan failed its own check, so a step in it can be wrong. Do not buy from it before you "
                             "have made a new one."))
    newest, made, bought = latest_login(app, name), doc["stamp"].get("login_ms"), "so some steps may already be bought."
    if newest is None:
        out.append(("login", f"The site does not know the newest login of {name}, {bought}"))
    elif not isinstance(made, int):
        out.append(("login", f"This plan does not say which login it is from, {bought}"))
    elif made < newest:
        out.append(("login", f"You have logged in since this plan was made ({levels.ms_text(newest)}), {bought}"))
    season = _season(doc)
    if season is None:
        out.append(("season", "This plan does not say which season it is for, so its levels, costs and rewards may not hold."))
    elif not season[0] <= now < season[1]:
        out.append(("season", "The season of this plan is not running now, so its levels, costs and rewards may not hold."))
    pack = doc["stamp"].get("pack_hash")
    if not pack:
        out.append(("pack", "This plan does not say which game version it was made with, so its costs and rewards may differ."))
    elif app.site.pack and pack != app.site.pack:
        out.append(("pack", "This plan was made with another game version than the site holds, so its costs and rewards may differ."))
    if doc.get("newer_pack") and doc.get("newer_tables") != "equal":
        out.append(("pack", "A newer game version is downloaded, and it changes the costs, rewards or rules this plan reads."
                    if doc.get("newer_tables") == "differ" else
                    "A newer game version is downloaded, and its costs and rewards could not be compared with this plan."))
    return out


def days_left(doc, now):
    """The whole days left in the plan's season, None when it is not running or the plan does not say."""
    start, end = _season(doc) or (0, 0)
    return int((end - now) // 86400) if start <= now < end else None


def _day(seconds):
    from gamelab.web import today
    return today._day_text(today._date_of(seconds))


def _days(doc, now, hosted):
    """The end of the running season and the days left, which a hosted copy does not say: it is read on later days."""
    left = days_left(doc, now)
    end = left is not None and _season(doc)[1]
    return None if left is None else {"left": None if hosted else left, "date": [{"text": _day(end), "at": int(end)} if hosted else {"text": _day(end)}]}


SITE_OLD = "Some of this may be out of date."


def fresh(app, sources, now, warning=None, reasons=()):
    """How old a page is (DESIGN.md, "The freshness line"). `sources` is [(name, login in ms or None, what renews it)]. The line has the newest
    login and then the oldest by its name; `warning` is the one amber sentence, `reasons` is
    [(what it is about, one sentence)] of all there is to say. The site's own reasons (`app.banners`) come after them, so a page with this
    line has no banner."""
    from gamelab.web import home  # it imports this module
    say = home._Say(app, int(now))
    line = home.age_line(say, [(f"the {name}", ms // 1000 if levels.ms_text(ms) != "unknown" else None) for name, ms, _renew in sources])
    said = [{"about": about, "text": text} for about, text in reasons] + [{"about": "site", "text": text} for text in app.banners]
    return {"line": line, "later": say.later, "warning": warning or (SITE_OLD if app.banners else None), "reasons": said, "sources": [
        {"name": name[0].upper() + name[1:], "login": _day(ms / 1000) if levels.ms_text(ms) != "unknown" else None, "renew": renew} for name, ms, renew in sources]}


# the amber sentence of each reason of `_reasons`; the first that holds is on the line, and every reason is in its fold
SAID = (("check", "The upgrade plan failed its own check, so no purchase is shown."),
        ("season", "The upgrade plan is not for this season, so no purchase is shown."),
        ("part", "A part of the upgrade plan could not be shown."),
        ("login", "You have logged in since. Some of it may be done."),
        ("pack", "Costs may have changed since the upgrade plan was made. Check the price in the game."))


# the parts of a plan, and the names stderr has for them
PARTS = {"claim": "Claim first", "now": "Buy now", "trade": "Not decided", "what_if": "What if", "held": "Wait with these", "blocked": "Not possible yet",
         "income": "Rewards not counted", "holds": "Left after these steps", "records": "Your teams and the records", "days": "Days left"}


def _body(app, name, doc):
    """The facts of a plan: how old it is and why it may be off, whether it is to be followed, then every one of `PARTS`: None when it has
    nothing to say, or when it is in `lost` because its rows cannot be read."""
    from gamelab.web import modes_pages, pages, today
    w, now = _Words(app, doc), modes_pages._now(app)  # a hosted copy has one time for all its pages
    made, reasons, out = doc["stamp"].get("login_ms"), _reasons(app, name, doc, now), {"lost": []}
    facts = {"claim": lambda: _claim(w, doc), "now": lambda: _now_facts(w, doc), "trade": lambda: _trade(w, doc), "what_if": lambda: _what_if(w, doc),
             "held": lambda: _held(w, doc, name), "blocked": lambda: _blocked(w, doc), "income": lambda: _income(w, doc), "holds": lambda: _holds(w, doc),
             "records": lambda: _records(w, doc), "days": lambda: _days(doc, now, pages.hosted(app))}
    for part, title in PARTS.items():
        try:
            out[part] = facts[part]()
        except Exception as err:  # noqa: BLE001 - whatever a plan file can cause: the other parts stand
            print(f"web: a part of the upgrade plan cannot be drawn: {title} ({type(err).__name__})", file=sys.stderr)
            out[part] = None
            out["lost"].append(part)
    if out["lost"]:
        reasons.append(("part", "A part of it cannot be drawn."))
    about, said = dict(reasons), dict(SAID)
    if latest_login(app, name) is None or not isinstance(made, int):
        said["login"] = "Your newest login is not known. Some of it may be done."
    if doc.get("newer_pack") and "pack" not in about:
        reasons.append(("newer", "A newer game version is downloaded than the one this plan was made with. The costs and rewards it uses are the same there."))
    out["fresh"] = fresh(app, [("upgrade plan", made, "Made anew on the computer after a login.")], now, next((said[k] for k in said if k in about), None), reasons)
    out["login"] = levels.ms_text(made)
    out["follow"] = not set(about) & set(today.NO_FOLLOW)
    return out


def upgrades_doc(app):
    """The document of the page: plain data, nothing escaped. `plan` is None unless `state` is `shown`."""
    from gamelab.web import home, modes_pages, pages
    name = str(getattr(app.site, "name", None) or "")
    doc, why = load(getattr(app, "upgrades_root", None), name)
    plan, state = None, "none" if why in NO_PLAN else "unreadable"
    if doc is not None:
        try:
            plan, state = _body(app, name, doc), "shown"
        except Exception as err:  # noqa: BLE001 - whatever a plan file can cause
            why = f"a plan that cannot be drawn ({type(err).__name__})"
    if plan is None:
        print(f"web: no upgrade plan: {why}", file=sys.stderr)
    got = modes_pages._refresh_state(app, name) or {"state": "none", "text": None}  # asking starts the refresh; it says that the page updates by itself
    refresh = {"state": got["state"], "text": got["text"],
               "seconds": None if pages.hosted(app) else 4 if got["state"] == "running" else modes_pages.REFRESH_SECONDS}
    return {"page": "Upgrades", "title": TITLE, "banners": [] if plan else app.banners, "props": {
        "account": name, "label": home._label(name), "command": f"python -m tools.upgrades all --acct {name or 'NAME'}", "refresh": refresh, "state": state,
        "plan": plan}}
