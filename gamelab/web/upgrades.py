"""OPT-69: `/upgrades`, what to spend the season's upgrade materials on, read from the account's plan file.

Why. `tools.upgrades plan` works out what can be bought without taking anything from an upgrade one may still want, and
writes it to `upgrades/<account>/plan.json` of the hot-update work folder. The page says it in the game's words, for a
reader who knows the game and not the tool. It computes nothing about the game and loads no `tools`.

- **When there is a plan.** `app.upgrades_root` is set (`tools.web serve` sets it), the file is one `check_doc` passes and
  it is the site's account's. Else the page holds only the command that makes one, and stderr gets one line with the
  reason.
- **Only the list "Buy now" is numbered.** What waits, what is short and what is not decided stand in sections of their own,
  each opening with what it is, so none of them reads as advice.
- **An old plan is shown, never hidden.** `_reasons` says why a plan
  may be off: it failed its own check on a step, it is not of the account's newest login (the later of the site cache's and
  the roster file's, which a new login renews first) or season, or the tables it reads are another pack's. Each reason is a
  sentence in one banner above the plan, with the login the plan is from and the command that makes a new one. A
  part that cannot be drawn is a sentence in its place and a reason in the banner; the other parts stand.
- **Income of an earlier login** is in the section "Not counted" and never in the list of what to do.
- **What-if battles** (`valued.json`, copied into the plan) are labelled so: the account does not have those upgrades.
- **Names** are the game's own, which the tool took from the language table into the file's `called`. A text with a Chinese
  character is never shown.
- Every string from the file goes through `html.escape`; no `style=` and no script (the server's Content-Security-Policy
  forbids them).
"""
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path

from gamelab.web import levels

e = html.escape
TITLE = "Upgrades"
CSS = '<link rel="stylesheet" href="/static/upgrades.css">'
CJK = re.compile("[⺀-鿿豈-﫿＀-￯]")
PHANTOM, ARTIFACT = "pet", "artifact"
FAMILY = {PHANTOM: ("Phantom", "Phantoms"), ARTIFACT: ("artifact", "artifacts")}
SOURCES = {"own push plan": "push plan", "own saved winners ahead": "saved winners on the stages ahead",
           "own Legend Trial winners": "saved Legend Trial winners"}
WHY = {"every source agrees, own teams of today's inputs": "all your saved teams use it, and so do most stored records",
       "every source agrees, own teams from an earlier login":
           "all your saved teams use it (they are from an earlier login), and so do most stored records",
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


def load(root, name):
    """(plan, None) of `<root>/<name>/plan.json`, or (None, why there is none)."""
    if root is None:
        return None, "no upgrades folder is set"
    if not name or Path(str(name)).name != str(name) or str(name) == "..":
        return None, "the site has no account name"
    try:
        with open(Path(root) / str(name) / "plan.json", encoding="utf-8") as f:
            return check_doc(json.load(f), str(name)), None
    except FileNotFoundError:
        return None, "no plan file"
    except (OSError, ValueError, RecursionError) as err:  # ValueError: not JSON, not UTF-8, or refused by check_doc
        known = type(err) is ValueError  # the text of check_doc; another error may quote the file
        return None, str(err) if known else f"a file that cannot be read ({type(err).__name__})"


class _Words:
    """The plan's keys in the game's words, escaped."""

    def __init__(self, app, doc):
        self.doc = doc
        row = app.db.execute("SELECT value FROM meta WHERE key='mode_names'").fetchone()
        towers = (json.loads(row[0]).get("towers") if row else None) or []
        self.towers = {t.get("tid"): t["name"] for t in towers
                       if t.get("kind") == "legend-trial" and t.get("season") == doc.get("season") and t.get("name")}

    def plain(self, text):
        """`text` escaped, or "" when it is no text or holds a Chinese character."""
        return "" if not isinstance(text, str) or CJK.search(text) else e(text)

    def target(self, key):
        name = self.plain(self.doc["called"].get(key))
        return name or f"an unnamed {FAMILY.get(str(key).split(':')[0], ('upgrade',))[0]}"

    def asset(self, key):
        return self.plain(self.doc["called"].get(key)) or "an unnamed item"

    def amounts(self, cost):
        """`30 Blue Dust and 3 Red Dust`; what has no name comes last."""
        rows = sorted(cost.items(), reverse=True)
        rows.sort(key=lambda kv: not self.plain(self.doc["called"].get(kv[0])))
        return _and([f"{int(a):,} " + (self.plain(self.doc["called"].get(k)) or "of an unnamed item") for k, a in rows]) or "nothing"

    def tower(self, n):
        return self.plain(self.towers.get(n)) or f"Legend Trial tower {int(n)}"

    def place(self, text):
        """A line, a tower or a list of stage ranges, as the plan names them."""
        text = re.sub(r"\btower (\d+)", lambda m: html.unescape(self.tower(int(m[1]))), str(text))
        text = self.plain(re.sub(r"\bregular (?=AFK|Phantimal)", "", text)) or "another place"
        return text[0].upper() + text[1:]

    def reward(self, row):
        where = (f"{self.tower(row['tower'])} floor {int(row['at'])}" if row["source"] == "tower" else
                 f"resonance level {int(row['at'])}" if row["source"] == "resonance" else
                 f"the reward for {int(row['at'])} season stages")
        return f"{where} ({int(row['ahead'])} away)"


def _and(parts):
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1] if parts else ""


def _section(ident, title, body, wait=False):
    return f'<section class="up{" wait" if wait else ""}" id="{ident}"><h2>{e(title)}</h2>{body}</section>'


def _list(items, tag="ul"):
    return f"<{tag}>" + "".join(f"<li>{x}</li>" for x in items) + f"</{tag}>"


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


def _claim(w, doc):
    steps = [s for s in doc["timeline"] if s["kind"] == "claim"]
    if not steps:
        return ""
    s = steps[0]
    n = len(s["rows"])
    return _section("claim", "Claim first", f"<p>{n} season stage reward{'' if n == 1 else 's'} you have reached and not "
                    f"claimed: {w.amounts(s['pays'])}. The list below counts on {'it' if n == 1 else 'them'}.</p>")


def _why(step):
    if step.get("valued"):
        return "what-if battles confirm it"
    if step["why"] == "safe":
        return "it puts no undecided upgrade out of reach"
    return WHY.get(step["why"], "")


def _now(w, doc):
    items = []
    for s in _grouped(doc["timeline"]):
        if s["kind"] == "buy":
            why = _why(s)
            items.append(f'<b>{w.target(s["target"])}</b> {int(s["frm"])} &rarr; {int(s["to"])}, <strong>stop at level '
                         f'{int(s["to"])}</strong>. Costs {w.amounts(s["cost"])}.'
                         + (f' <span class="muted">Why: {e(why)}.</span>' if why else ""))
        elif s["kind"] == "resonance":
            items.append(f"<b>Resonance</b> {int(s['from'])} &rarr; {int(s['to'])}. Costs {w.amounts(s['cost'])}, "
                         f"pays {w.amounts(s['pays'])}.")
        elif s["kind"] == "play":
            items.append(f"<b>Play {w.place(s['name'])}</b>: you have saved wins with today's account. Pays {w.amounts(s['pays'])}.")
    body = _list(items, "ol") if items else "<p>Nothing.</p>"
    b = doc.get("set_back")
    if b:
        without = (f"instead of {int(b['without']):,}" if b["without"] else "and you could pay it now")
        body += (f"<p>This puts one other upgrade further off: {w.target(b['target'])} {int(b['frm'])} &rarr; {int(b['to'])} (its "
                 f"next skill level) needs {int(b['need']):,} {w.asset(b['material'])}. After this list you are "
                 f"{int(b['short']):,} short, {without}.</p>")
    return _section("now", "Buy now, in this order", body)


def _trade(w, doc):
    """How many of the undecided family can be raised together, and what raising all of them would cost."""
    out = []
    runs = next((r["runs"] for r in doc["rounds"] if r["runs"]), {})
    for kind, r in runs.items():
        one, many = FAMILY[kind]
        n, k = int(r["n"]), int(r["k"])
        why = WHY.get(doc["why"].get(kind), "")
        out.append(f"<p>Which {one} to raise furthest is <b>not decided</b>{': ' + e(why) if why else ''}.</p>")
        if not n:
            continue
        ends = {x["to"] for x in r["runs"]}
        to = f"level {int(min(ends))}" if len(ends) == 1 else "the level before their next skill"
        names, pick = _and([w.target(x["target"]) for x in r["runs"]]), _and([w.target(t) for t in r["pick"]])
        if k == n:
            out.append(f"<p>{names}: all of them can go to {to} now.</p>")
        elif not k:
            out.append(f"<p>{names}: none of them can go to {to} now without giving something up.</p>")
        else:
            out.append(f"<p>{'Any ' if r['any'] else ''}{k} of these {n} can go to {to} now: {names}. The list above takes "
                       f"{pick}.</p>")
        t = r.get("trade")
        if t:
            m, cap = w.asset(t["material"]), int(t["cap"])
            left = f"leave {t['left']:,} {m}" if t["left"] >= 0 else f"cost {-t['left']:,} {m} more than you have"
            who = f"one {one}" if any(x["target"] == t["target"] for x in r["runs"]) else w.target(t["target"])
            end = (f"You are {t['before']:,} short of that before buying any." if t["before"] else
                   f"With {k or 'none'} of them every {one} can still reach its last level.")
            out.append(f"<p><b>Buying all {n} now would {left}, {t['short']:,} short of the {t['need']:,} that then takes {who} to "
                       f"level {cap}.</b> {end}</p>")
            out.append(_list(_facts(w, doc, r, t)))
    return _section("trade", "Not decided", "".join(out), wait=True) if out else ""


def _facts(w, doc, run, t):
    row, facts = t.get("row"), []
    if row is None:
        facts.append(f"No reward with {w.asset(t['material'])} is left this season.")
    else:
        facts.append(f"{'The next reward that would cover it' if row['covers'] else 'No single reward covers it. The largest next one'}"
                     f": {w.reward(row)}, {row['amount']:,} {w.asset(t['material'])}; {e(PROOF.get(row['proof'], 'not counted'))}.")
    chain = next((c for r in doc["rounds"] for x in r["chains"].values() for c in x if c["target"] == t["target"]), None)
    spent = {k for r in run["runs"] for k in r["cost"]}
    for k, need in sorted((chain or {"needs": {}})["needs"].items()):
        if k not in spent:
            text = f"Level {int(t['cap'])} also needs {need:,} {w.asset(k)}: you have {doc['balance'].get(k, 0):,}."
            if all("pays" in p for p in doc["earlier"]):  # else "Rewards not counted" says that it cannot be drawn
                later = sum(p["pays"].get(k, 0) for p in doc["earlier"])
                text += f" Stages and floors you won with an earlier login would pay {later:,}, not counted."
            facts.append(text)
    return facts


def _lever(w, text):
    m = re.fullmatch(r"(pet:\d+|artifact:\d+)=\+(\d+)", str(text))
    return f"{w.target(m[1])}, {int(m[2])} level{'' if m[2] == '1' else 's'} more" if m else "another upgrade"


def _what_if(w, doc):
    rows = []
    for v in doc["valued"]:
        h = v.get("held_out") or {}
        won = [f"{int(h[k]['wins'])} of {int(h[k]['n'])}" if h.get(k) else "-" for k in ("lever", "none")]
        said = VERDICT.get(v["verdict"], "not known")
        if v["verdict"] == "confirmed" and not v["advanced"]:
            said += ", but an earlier stage still stops you, so it is not in the list"
        rows.append(f'<tr><td><a href="/stage/{int(v["stage"])}">{w.place(v["front"])} {w.plain(str(v["shown"]))}</a></td>'
                    f'<td>{_lever(w, v["lever"])}</td><td>{e(said)}</td>'
                    f'<td class="n">{won[0]}</td><td class="n">{won[1]}</td></tr>')
    if not rows:
        return ""
    late = []
    for p in doc.get("pending") or ():
        text = f"{w.target(p['target'])} to level {int(p['to'])}: "
        if p["short"]:
            text += f"you cannot pay the whole now, {w.amounts(p['short'])} short"
        elif p["why"] == "waits":
            text += "you can pay it, but it would spend what " + (w.target(p["behind"]) if p["behind"] else "a better one") + " needs"
        else:
            text += _gate(p["why"])
        late.append(text)
    after = ("<p>These hold up, but only as a whole: a part of one is not proven. They are not in the list for this reason:</p>"
             + _list(late)) if late else ""
    return _section("whatif", "What if", "<p><b>What-if battles</b>, played with upgrades you do not have. They are not results of "
                    "your account. A result holds up when the team wins at least half the time with the upgrade, and no team does "
                    'without it.</p><table><tr><th>Stage</th><th>With this upgrade</th><th>Answer</th><th class="n">Won with it'
                    '</th><th class="n">Won without</th></tr>' + "".join(rows) + "</table>" + after, wait=True)


def _held(w, doc, name):
    if not doc["held_back"]:
        return ""
    items = [f"{w.target(h['target'])} {int(h['to']) - 1} &rarr; {int(h['to'])}{' (skill level)' if h['advance'] else ''}: "
             f"{w.amounts(h['cost'])}" for h in doc["held_back"]]
    return _section("wait", "Wait with these", "<p><b>Do not buy these yet.</b> You could pay each one, but it takes material that "
                    "another upgrade may need more.</p>" + _list(items) + "<p>What-if battles can settle it: "
                    f"<code>python -m tools.upgrades value --acct {e(name)} --plan</code> prints how many.</p>", wait=True)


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
        text = f"{w.target(b['target'])} {int(b['to']) - 1} &rarr; {int(b['to'])}: "
        if not b["short"]:
            items.append(text + _gate(b["why"]) + ".")
            continue
        text += f"{w.amounts(b['short'])} short."
        for k in b["short"]:
            row = (b.get("nearest") or {}).get(k)
            text += (f" Next reward with {w.asset(k)}: {w.reward(row)}, {row['amount']:,}; {e(PROOF.get(row['proof'], 'not counted'))}."
                     if row else f" No reward with {w.asset(k)} is left this season.")
        items.append(text)
    said = {b["target"] for b in doc["blocked"]}
    items += [f"{w.target(t)} cannot reach its last level: {_gate(why)}." for t, why in (doc.get("ends") or {}).items() if t not in said]
    idle = {}
    for x in doc["not_offered"]:
        idle.setdefault(tuple(x["for"]), []).append(w.target(x["target"]))
    rest = "".join(f"<p>Left alone: {_and(who)}. None of your saved teams use them most, so their material is kept for "
                   f"{_and([w.target(t) for t in top])}.</p>" for top, who in idle.items())
    for kind, ts in (doc.get("no_levels") or {}).items():
        if ts:
            rest += f"<p>Your teams use {_and([w.target(t) for t in ts])}, which has no levels to buy this season.</p>"
    return _section("blocked", "Not possible yet", (_list(items) if items else "<p>Nothing.</p>") + rest, wait=True) if items or rest else ""


def _income(w, doc):
    if not doc["earlier"]:
        return ""
    wanted = set(doc["balance"])
    items = [f"{w.place(p['name'])}: {w.amounts({k: a for k, a in p['pays'].items() if k in wanted})}" for p in doc["earlier"]]
    return _section("notcounted", "Rewards not counted", "<p>Your saved wins here are from an earlier login or game version. Search "
                    "these stages again with today's account before you rely on them.</p>" + _list(items), wait=True)


def _teams(w, source, kind):
    counts, total = source["counts"], sum(source["counts"].values())
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:2]
    said = _and([f"{w.target(k) if ':' in k else 'no ' + FAMILY[kind][0]} {int(n)} of {int(total)}" for k, n in top])
    return f"{e(SOURCES.get(source['name'], 'saved teams'))}{'' if source['fresh'] else ' (earlier login)'}: {said}"


def _records(w, doc):
    rows = []
    for f in doc["fronts"]:
        got = []
        for r in f.get("rows") or ():
            name = w.target(r["target"]) if r["target"] in doc["called"] else w.plain(r["name"]) or "an unnamed one"
            q = " / ".join(str(int(x)) for x in r["levels"]) if r["levels"] else "not known"
            got.append(f'<div>{name}: {int(r["teams"]):,} of {int(r["of"]):,}, level {q}'
                       + (f', <b>yours {int(r["own"])}</b>' if r["own"] is not None else "") + "</div>")
        teams = "".join(f"<div>{_teams(w, s, f['kind'])}</div>" for s in f["sources"])
        rows.append(f'<tr><td><b>{w.place(f["name"])}</b></td><td>{FAMILY[f["kind"]][0].capitalize()}</td><td data-head="Your teams use">'
                    f'{teams or "-"}</td><td data-head="Records use">{"".join(got) or "-"}</td></tr>')
    if not rows:
        return _section("records", "Your teams and the records", "<p>Not read yet.</p>")
    return _section("records", "Your teams and the records", "<p>What your saved teams use, and what the stored records of other "
                    "players use. The three levels are those a quarter, half and three quarters of them are at or below. Records show what "
                    "others use, not what helps you most, so they do not decide.</p><table><tr><th>Where</th><th>What</th>"
                    "<th>Your teams use</th><th>Records use</th></tr>" + "".join(rows) + "</table>")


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
    return tuple(span) if len(span) == 2 and all(isinstance(x, (int, float)) for x in span) else None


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


def banner(name, doc, reasons):
    """The note above a plan that may be off: what it is from, every reason and the command; "" without a reason."""
    if not reasons:
        return ""
    return (f'<p class="banner" data-stale="{" ".join(dict(reasons))}">'
            f'This plan is from the login of {e(levels.ms_text(doc["stamp"].get("login_ms")))}. {e(" ".join(said for _, said in reasons))} '
            f"Make a new plan: <code>python -m tools.upgrades all --acct {e(name)}</code>.</p>")


def _days(doc, now):
    start, end = _season(doc) or (0, 0)
    days = int((end - now) // 86400)
    return _section("days", "Days left", f"<p>The season ends in <b>{days} day{'' if days == 1 else 's'}</b>. We assume that "
                    "materials you have not used by then are lost.</p>") if start <= now < end else ""


def _body(app, name, doc):
    from gamelab.web import modes_pages
    w, now = _Words(app, doc), modes_pages._now(app)  # a hosted copy has one time for all its pages
    top = f'<p>For {e(name)} as of the login of <b>{e(levels.ms_text(doc["stamp"].get("login_ms")))}</b>.</p>'
    reasons = _reasons(app, name, doc, now)
    newer = ('<p class="banner" data-stale="newer">A newer game version is downloaded than the one this plan was made with. The costs '
             "and rewards it uses are the same there.</p>" if doc.get("newer_pack") and "pack" not in dict(reasons) else "")
    plan, lost = "", False
    for title, draw, args in (("Claim first", _claim, (w, doc)), ("Buy now", _now, (w, doc)), ("Not decided", _trade, (w, doc)),
                              ("What if", _what_if, (w, doc)), ("Wait with these", _held, (w, doc, name)),
                              ("Not possible yet", _blocked, (w, doc)), ("Rewards not counted", _income, (w, doc)),
                              ("Your teams and the records", _records, (w, doc)), ("Days left", _days, (doc, now))):
        try:
            plan += draw(*args)
        except Exception as err:  # noqa: BLE001 - whatever a plan file can cause: the other parts stand
            print(f"web: a part of the upgrade plan cannot be drawn: {title} ({type(err).__name__})", file=sys.stderr)
            plan, lost = plan + f'<p class="muted">The part "{title}" of this plan cannot be drawn.</p>', True
    if lost:
        reasons.append(("part", "A part of it cannot be drawn."))
    return banner(name, doc, reasons) + newer + top + plan


def upgrades_page(app):
    from gamelab.web import modes_pages, pages
    name = str(getattr(app.site, "name", None) or "")
    doc, why = load(getattr(app, "upgrades_root", None), name)
    body = None
    if doc is not None:
        try:
            body = CSS + _body(app, name, doc)
        except Exception as err:  # noqa: BLE001 - whatever a plan file can cause
            why = f"a plan that cannot be drawn ({type(err).__name__})"
    if body is None:
        print(f"web: no upgrade plan: {why}", file=sys.stderr)
        body = f"<p>There is no upgrade plan to show. Run <code>python -m tools.upgrades all --acct {e(name or 'NAME')}</code>.</p>"
    note = modes_pages.refresh_note(app, name)  # asking starts the refresh; it says that the page updates by itself
    return pages.layout(TITLE, modes_pages._live(note[0] + body, 4 if note[1] else modes_pages.REFRESH_SECONDS, pages.hosted(app)), app.banners)
