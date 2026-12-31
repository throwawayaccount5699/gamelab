"""`/synergy` and the "Works with" section of a hero page (WEB-3 step 5): hero uplift, pair synergy and the teams that won
most, read from the `synergy` table of `site.db` (written by `tools.web build --part synergy` from `tools.synergy`).

Why: the optimizer's phase 1 plays every five-hero team of a pool, so a stored search is a full design and the numbers
need no new battle. The page shows them with their ranges and says what they are: points of win share beyond what
the two heroes' own averages predict, never a "bonus". With n heroes there are n(n-1)/2 pairs and about 5% of
their ranges would not touch zero by chance; the page says so. A pool is a group of heroes that were searched together. Only the pools that were searched are in
it, and the page says that too.

The documents of both pages escape nothing; webui/src/pages/Synergy.jsx and Guide.jsx draw them. This module never imports lupa or the engine host.
"""
import itertools
import json
import re

from gamelab.web import art, pages

BUILD = ".venv/bin/python -m tools.web build --part synergy"
POOL_ID = re.compile(r"^[0-9a-f]{12}$")
TOP_TEAMS = 20
HERO_PAIRS = 3
MIN_POOL = 20  # a pool is offered with at least this many informative stages, as `tools.synergy measure` prints it
MIN_LINE = 10  # a line is offered with at least this many informative stages


def line_key(line):
    """Sort key of a line: numbers first, in numeric order, then the text lines."""
    return (0, int(line), "") if str(line).isdigit() else (1, 0, str(line))


def line_token(line):
    """The `line=` value of a line in a link: a search with no line is `-`."""
    return "-" if line == "" else line


def _cell_class(c):
    if c["lo"] is None or c["hi"] is None:
        return "syn-none"
    return "syn-above" if c["lo"] > 0 else "syn-below" if c["hi"] < 0 else "syn-none"


def _excludes(c):
    return _cell_class(c) != "syn-none"


def points(v):
    """A win-share difference as signed points (hundredths): +1.25."""
    return f"{v * 100:+.2f}"


def interval(c):
    if c["lo"] is None:
        return "no interval"
    return f"{points(c['lo'])} to {points(c['hi'])}"


def load(app):
    """({pool id: pool doc}, summary doc) from the `synergy` table; ({}, None) when it holds no rows. A pool with fewer than
    MIN_POOL informative stages (the "other pools" line of `tools.synergy measure`) is not offered: its numbers are noise."""
    pools, _, summary = _load_all(app)
    return pools, summary


def _load_all(app):
    """(offered pools, heroes only in pools too small to be offered, summary)."""
    rows = dict(app.db.execute("SELECT key, json FROM synergy"))
    docs = {k[5:]: json.loads(v) for k, v in rows.items() if k.startswith("pool/")}
    pools = {k: d for k, d in docs.items() if d["informative"] >= MIN_POOL}
    shown = {h for d in pools.values() for h in d["heroes_ids"]}
    small = {h for k, d in docs.items() if k not in pools for h in d["heroes_ids"]} - shown
    return pools, small, (json.loads(rows["summary"]) if "summary" in rows else None)


def _squares(app):
    """The stored squares counts, or None (an older build)."""
    row = app.db.execute("SELECT json FROM synergy WHERE key = 'squares'").fetchone()
    return json.loads(row[0]) if row else None


def default_pool(pools):
    """The pool id with the most informative stages (ties by id)."""
    return min(pools, key=lambda k: (-pools[k]["informative"], k)) if pools else None


def chosen(pools, query):
    from gamelab.web.hero_pages import first
    pid = first(query, "pool")
    return pid if POOL_ID.match(pid) and pid in pools else default_pool(pools)


def names_of(app, ids):
    """{id: label}: the hero's English name, else its codename and id, else "hero <id>"."""
    from gamelab.web.hero_pages import hero_label
    ids = sorted({int(i) for i in ids})
    out = {i: f"hero {i}" for i in ids}
    if not ids:
        return out
    marks = ",".join("?" * len(ids))
    for _, j in app.db.execute(f"SELECT id, json FROM heroes WHERE id IN ({marks})", ids):
        d = json.loads(j)
        out[int(d["id"])] = hero_label(d)
    got = pages.names_of(app.db, "unit", [i for i in ids if out[i] == f"hero {i}"])
    for i, row in got.items():
        out[i] = pages.unit_label({i: row}, i)
    return out


def _linked(app, ids):
    marks = ",".join("?" * len(ids))
    return {r[0] for r in app.db.execute(f"SELECT id FROM heroes WHERE id IN ({marks})", sorted(ids))} if ids else set()


def _line_names(app):
    """{line as a stored search names it: the name the stage lines have on every page, and its season}."""
    return {str(line): ", ".join(filter(None, both)) for (_season, line), both in pages.line_names(app).items()}


def _line_label(names, line):
    return "no line" if line == "" else names.get(str(line), f"line {line}")


CHANGED = "The history store changed since this was measured: run the build again to refresh these numbers."


def store_changed(app):
    """True when the stored `synergy_store` (size and mtime of the history store the numbers were read from) differs from
    the file now. False when nothing is stored or the site has no history folder (a test site)."""
    from pathlib import Path
    meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key='synergy_store'"))
    folder = getattr(app.site, "history_dir", None)
    path = Path(folder) / "battles.db" if folder else None
    if not meta or path is None or not path.is_file():
        return False
    st = path.stat()
    return meta["synergy_store"] != f"{st.st_size}:{st.st_mtime_ns}"


NEWER = "Newer searches are not counted here yet."


def no_build(title):
    return {"page": "NotBuilt", "title": title, "props": {
        "name": title, "says": "Nothing is measured yet. It needs searches in which many teams of the same heroes were tested.", "command": BUILD}}


def _team(app, team):
    links = hero_links(app, [int(h) for h in team.split("-")])
    return [links[int(h)] for h in team.split("-")]


def _pair_rows(app, t, src):
    """The pairs of `src` whose range does not touch zero, the clearest first in both directions: (together, apart). `same`: on how many of the
    lines the pair has the same sign."""
    ids, sign = t["heroes_ids"], _line_signs(t)
    links, pairs = hero_links(app, ids), list(itertools.combinations(range(len(ids)), 2))
    found = sorted((k for k in range(len(pairs)) if _excludes(src["pairs"][k])), key=lambda k: (-abs(src["pairs"][k]["value"]), pairs[k]))
    rows = [(src["pairs"][k]["value"], {"heroes": [links[ids[i]] for i in pairs[k]], **_measured(src["pairs"][k]), "same": sign(k)}) for k in found]
    return [r for v, r in rows if v > 0], [r for v, r in rows if v < 0]


def _by_points(src, ids):
    return sorted(range(len(ids)), key=lambda i: (-src["heroes"][i]["value"], ids[i]))


def explained(stages, heroes):
    """What the points are and what they were measured over: the same words on both pages."""
    return ("Points say how much more often teams win with both heroes than each hero's own results would give. "
            f"Measured over {int(stages)} stages with {int(heroes)} of your heroes.")


def synergy_doc(app, query):
    """`/synergy` for one group of searched heroes (`?pool=`) and all its stages or those of one line (`?line=`)."""
    from gamelab.web.hero_pages import address, first
    pools, summary = load(app)
    if not pools:
        return no_build("Hero synergy")
    pid, asked = chosen(pools, query), first(query, "line")

    def offered(k):
        return {ln: v for ln, v in (pools[k].get("lines") or {}).items() if v["informative"] >= MIN_LINE}

    def link(k, token):
        """A line that the other group does not have is not carried to it."""
        have = token and ("" if token == "-" else token) in offered(k)
        return address("/synergy", {"pool": None if k == default_pool(pools) else k, "line": token if have else None})
    t, lines = pools[pid], offered(pid)
    line = "" if asked == "-" else asked
    token = asked if asked and line in lines else None
    src = lines[line] if token else t
    ids = t["heroes_ids"]
    n, links, names = len(ids), hero_links(app, ids), _line_names(app)
    npairs = n * (n - 1) // 2
    together, apart = _pair_rows(app, t, src)
    won = (t.get("won_most") or {}).get(line if token else "all") or {"stages": 0, "teams": []}
    at = {p: k for k, p in enumerate(itertools.combinations(range(n), 2))}

    def cell(i, j):
        c = src["pairs"][at[min(i, j), max(i, j)]] if i != j else None
        return {"points": points(c["value"]) if c else "", "clear": bool(c) and _excludes(c)}
    counts, ag, bt = (summary or {}).get("counts", {}), t.get("agree"), t.get("backtest")
    details = [f"The numbers are from {int(counts.get('searches', 0))} complete searches over {int(counts.get('stages', 0))} stages. A search plays every team "
               "of its heroes once, so each number comes from battles already played; none is played for this page.",
               f"Of these {n} heroes: {int(t['stages'])} stages searched, {int(t['winning'])} with a winning team, {int(t['informative'])} that count. A stage counts "
               "with at least 20 winning and 20 losing teams.",
               "A hero's points are the share of wins of the teams with the hero less that of all teams. A pair's points are what is left of its share when the "
               "two heroes' own points are taken off. A range is a delete-one-block jackknife over blocks of ten stages (1.96 standard errors).",
               "One set of heroes and levels, one try for each team, older versions of the simulator. Nothing is said of a stage that nobody searched, and a pair counts for little next to the strength of a hero."]
    if ag:
        details.append(f"The two lines with most stages agree on the direction of {int(ag['agree'])} of {int(ag['of'])} pairs.")
    if bt:
        details += backtest_texts(bt)
    return {"page": "Synergy", "title": "Hero synergy", "props": {
        "says": explained(src["informative"], n), "newer": NEWER if store_changed(app) else None,
        "groups": [{"label": f"{len(pools[k]['heroes_ids'])} heroes, {int(pools[k]['informative'])} stages", "on": k == pid, "href": link(k, token)}
                   for k in sorted(pools, key=lambda k: (-pools[k]["informative"], k))],
        "lines": [{"label": "All", "on": not token, "href": link(pid, None)}] + [
            {"label": _line_label(names, ln), "on": bool(token) and ln == line, "href": link(pid, line_token(ln))} for ln in sorted(lines, key=line_key)],
        "chance": f"Of {npairs} pairs, about {0.05 * npairs:.1f} would stand here by chance.", "together": together, "apart": apart,
        "heroes": [{"hero": links[ids[i]], **_measured(src["heroes"][i]), "clear": _excludes(src["heroes"][i])} for i in _by_points(src, ids)],
        "teams": {"stages": int(won["stages"]), "rows": [{"heroes": _team(app, team), "won": int(w)} for team, w in won["teams"][:TOP_TEAMS]]},
        "all": {"heroes": [links[i]["name"] for i in ids], "rows": [{"hero": links[ids[i]], "cells": [cell(i, j) for j in range(n)]} for i in range(n)]},
        "details": details}}


RANKINGS = (("uplift", "ranking teams by their single heroes"), ("pairs", "ranking them by heroes and pairs"),
            ("won", "taking the teams that won most"))
CEILING = 0.95  # every ranking holds a winner on at least this share of the stages: the test cannot tell them apart


def verdict(bt):
    """(sentence, leaders): which ranking did best in the back-test `bt`, said from its figures. When every ranking is at
    least CEILING of the stages, or they tie, it says so plainly. `leaders` is the list of ranking keys at the top."""
    h, total = bt["hits"], int(bt["targets"])
    top = max(h[k] for k, _ in RANKINGS)
    leaders = [k for k, _ in RANKINGS if h[k] == top]
    name = dict(RANKINGS)
    if total and min(h[k] for k, _ in RANKINGS) >= CEILING * total:
        return (f"Every way found a winner on at least {int(CEILING * 100)}% of the stages, so this test cannot tell them apart.", leaders)
    if len(leaders) == len(RANKINGS):
        return ("All three ways tie, so this test does not favour one.", leaders)
    words = " and ".join(name[k] for k in leaders)
    return (f"{words[0].upper()}{words[1:]} {'did best' if len(leaders) == 1 else 'tie for best'} ({top} of {total}).", leaders)


def verdict_advice(bt):
    """What follows from it for picking a team, from the same figures."""
    sentence, leaders = verdict(bt)
    if sentence.startswith(("Every way", "All three")):
        return "In our test no way of picking teams was better than another."
    if leaders == ["won"]:
        return "In our test the teams that keep winning were the best guide, better than the numbers of heroes and pairs."
    if leaders == ["pairs"]:
        return "In our test heroes and pairs together were the best guide, better than the list of past winners."
    if leaders == ["uplift"]:
        return "In our test the single heroes were the best guide; pairs or past winners did not help."
    return "In our test the best two ways of picking teams tie."


def backtest_texts(bt):
    h = bt["hits"]
    return [f"The test of the rankings: every team was ranked from the other stage lines only, and we looked whether the top {int(bt['top'])} held a winner of a "
            f"stage. Over {int(bt['targets'])} stages that some team wins, ranking by single heroes found one on {int(h['uplift'])}, by heroes and pairs on "
            f"{int(h['pairs'])}, and taking the teams that won most on the other lines on {int(h['won'])}.", verdict(bt)[0]]


def _line_signs(t):
    """k -> "n of m" for pair k: lines (>= 10 informative stages) whose value has the sign of the pooled one; None when the
    pool has no such line."""
    lines = t.get("lines") or {}

    def f(k):
        if not lines:
            return None
        v = t["pairs"][k]["value"]
        same = sum(1 for d in lines.values() if d["pairs"][k]["value"] * v > 0)
        return f"{same} of {len(lines)}"
    return f


def _measured(c):
    """The facts of one stored cell: its points and the range they lie in, None when none could be worked out."""
    return {"points": points(c["value"]), "range": None if c["lo"] is None else interval(c)}


def works_with(app, hero_id):
    """The pairs of one hero for its page. `state`: `in` a measured group, only in a `small` one, `not` searched, or `none` measured at all. A
    hero in two groups shows the one with most stages; at most HERO_PAIRS each way, of the pairs whose range does not touch zero."""
    pools, small, _ = _load_all(app)
    mine = [k for k, t in pools.items() if hero_id in t["heroes_ids"]]
    out = {"state": "none" if not pools else "in" if mine else "small" if hero_id in small else "not", "command": BUILD, "least": MIN_POOL, "group": None}
    if not mine:
        return out
    pid = min(mine, key=lambda k: (-pools[k]["informative"], k))
    t = pools[pid]
    ids = t["heroes_ids"]
    me = ids.index(hero_id)
    found = [(t["pairs"][k], ids[p[1] if p[0] == me else p[0]]) for k, p in enumerate(itertools.combinations(range(len(ids)), 2)) if me in p]
    found = [(c, other) for c, other in found if _excludes(c)]
    heroes = hero_links(app, [other for _c, other in found])

    def block(together):
        rows = sorted((x for x in found if (x[0]["value"] > 0) == together), key=lambda x: (-abs(x[0]["value"]), x[1]))
        return [{"hero": heroes[other], **_measured(c)} for c, other in rows[:HERO_PAIRS]]
    return {**out, "group": {"heroes": len(ids), "stages": int(t["informative"]), "href": f"/synergy?pool={pid}", **_measured(t["heroes"][me]),
                             "together": block(True), "apart": block(False)}}


def hero_links(app, ids):
    """{id: `name`, `href`, the address of the hero's page or None, and `face`, that of the portrait or None}."""
    names, linked = names_of(app, ids), _linked(app, ids)
    return {i: {"name": names[i], "href": f"/hero/{i}" if i in linked else None, "face": art.of(app, "unit", i)} for i in names}


# ---- /guide ---------------------------------------------------------------------------------------------------

SECTIONS = ("What decides a win", "The heroes that carry", "Pairs to keep together and apart", "Teams that keep winning",
            "Where composition did not help", "Limits", "Squares")
GUIDE_TOP = 5


NOTHING = "The searches do not show this."


def _range(cells):
    vs = [c["value"] for c in cells]
    return min(vs), max(vs)


def squares_facts(sq):
    """(finding, sentences, details) of the guide's section 7 from the stored squares counts (`tools.synergy squares_counts`); every sentence
    follows the figures, and nothing is claimed that they do not show."""
    if not sq:
        return "The squares have not been counted yet.", [], [f"The counts are made by {BUILD}."]
    front, chance, total = sq["front"], sq["chance"], sum(sq["front"])
    pct, ok, one = round(sq["share"] * 100), int(sq["heroes_ok"]), int(sq["one_row"])
    details = [f"A search can also place its five heroes on the 13 squares. A complete screen plays every set of free squares for one team, once for each set, in one "
               f"order of its heroes and with no second unit. {int(sq['complete'])} complete screens are stored; {int(sq['other'])} groups were not used (another "
               "size, a second unit, or more battles than square sets)."]
    says = []
    if ok:
        says.append(f"One row was best on at least {pct}% of the screens for {one} of {ok} heroes.")
        details.append(f"The best row of a hero on a screen is the one with the lowest mean damage rank, among rows that held the hero at least {int(sq['min_placed'])} times. "
                       f"Heroes with fewer than {int(sq['min_screens'])} screens are left out. A hero fills the squares in its place in the order, front to back, so its row is "
                       f"tied to that place and the two cannot be told apart here. By place in the order alone, {int(sq['one_pos'])} of {int(sq['positions_ok'])} places had one "
                       f"best row on at least {pct}% of their screens.")
    else:
        says.append(f"No hero stood in {int(sq['min_screens'])} complete screens.")
    if total:
        says.append("The best number of heroes in the front row was " + ", ".join(f"{c} on {int(v)}" for c, v in enumerate(front)) + f", of {total} screens.")
        gap = max(range(4), key=lambda c: (abs(front[c] - chance[c]), -c))
        details.append("The front row is the three squares nearest the enemy. If the damage ranks of each screen were shuffled, the expected split is "
                       + ", ".join(f"{c} on {x:.0f}" for c, x in enumerate(chance)) + " (a fixed-seed shuffle, because the four counts cover different numbers of placements). "
                       f"The largest gap is {front[gap] - chance[gap]:+.0f} screens at count {gap}. No test of that gap is made here, so the spread is not offered as a finding.")
    else:
        says.append("No complete screen has a best front row to report.")
    details.append("This does not say which squares suit a given enemy, other tries, other versions or other levels. It ranks battles by damage, which is not the same as winning.")
    return "Most heroes had one row that was best on most of their screens, in these screens only." if ok and one * 2 > ok else NOTHING, says, details


def guide_doc(app, query):
    """`/guide`: seven sections. Each has one `finding` chosen by the stored numbers of the main group, at most two sentences in `says` and its
    `lists`; `details` says how each was measured."""
    pools, _summary = load(app)
    if not pools:
        return no_build("Formation guide")
    t = pools[default_pool(pools)]
    ids = t["heroes_ids"]
    n, links, names, bt = len(ids), hero_links(app, ids), _line_names(app), t.get("backtest")
    npairs = n * (n - 1) // 2
    chance, sections, details = f"{0.05 * npairs:.1f}", [], []

    def section(finding, says, lists=(), how=()):
        i = len(sections)
        sections.append({"id": f"s{i + 1}", "title": f"{i + 1}. {SECTIONS[i]}", "finding": finding, "says": list(says), "lists": [
            {"title": title, "rows": [{"heroes": heroes, "join": join, "text": text} for heroes, join, text in rows]} for title, rows in lists if rows]})
        details.extend({"title": SECTIONS[i], "text": text} for text in how)

    def told(c, more=""):
        m = _measured(c)
        return f"{m['points']} points" + (f" ({m['range']})" if m["range"] else "") + more
    # 1
    (hmin, hmax), (pmin, pmax) = _range(t["heroes"]), _range(t["pairs"])
    hero, pair = max(abs(hmin), abs(hmax)), max(abs(pmin), abs(pmax))
    section("Which heroes you take matters more than which pairs they make." if hero > pair else
            "Which pairs you take matters more than which single heroes." if pair > hero else NOTHING,
            [f"One hero moves the result by {points(hmin)} to {points(hmax)} points, one pair by {points(pmin)} to {points(pmax)}.",
             verdict_advice(bt) if bt else "Which way of picking teams is best was not tested: these heroes were searched on one stage line only."],
            how=backtest_texts(bt) if bt else ())
    # 2
    above = [i for i in _by_points(t, ids) if _cell_class(t["heroes"][i]) == "syn-above"]
    section(f"{len(above)} of {n} heroes clearly help the teams they are in." if above else NOTHING, [], [
        ("The strongest", [([links[ids[i]]], "", told(t["heroes"][i])) for i in above[:GUIDE_TOP]])])
    # 3
    together, apart = _pair_rows(app, t, t)

    def pairs(rows):
        return [(r["heroes"], " and ", f"{r['points']} points" + (f", the same way on {r['same']} lines" if r["same"] else "")) for r in rows[:GUIDE_TOP]]
    found = len(together) + len(apart)
    section(f"{found} of {npairs} pairs are clearly better or worse than their two heroes alone." if found else NOTHING,
            [f"About {chance} would stand here by chance, so a single pair is a hint, not a rule."], [("Keep together", pairs(together)), ("Keep apart", pairs(apart))])
    # 4
    won, lists, best = t.get("won_most") or {}, [], None
    for key in sorted((k for k, v in (t.get("lines") or {}).items() if v["informative"] >= MIN_LINE), key=line_key) or ["all"]:
        w = won.get(key) or won.get("all") or {"stages": 0, "teams": []}
        for _team_key, wins in w["teams"][:1]:
            best = max(best or (0, 0, 0), (wins / max(w["stages"], 1), int(wins), int(w["stages"])))
        lists.append(("All stages" if key == "all" else _line_label(names, key), [
            (_team(app, team), ", ", f"won {int(wins)} of {int(w['stages'])} stages") for team, wins in w["teams"][:3]]))
    section(f"One team won {best[1]} of {best[2]} stages. Try the teams that win most first." if best else NOTHING, [], lists)
    # 5
    nowin, searched = int(t["stages"]) - int(t["winning"]), int(t["stages"])
    section(f"On {nowin} of {searched} searched stages no team of these {n} heroes won." if nowin else f"Each of the {searched} searched stages has a winning team.",
            ["That does not rule out a win on another try, on other squares, with other heroes or at other levels."], how=[
                f"Each search made one try for each team, with one placement of squares, on the version of its time. Only the {n} heroes searched are covered, and no share of the "
                f"roster is given. Any other hero was searched only in groups with fewer than {MIN_POOL} stages that count, or never."])
    # 6
    section("Nothing here is known of heroes and stages that were not searched.",
            ["It is one set of heroes and levels, one try for each team, and older versions of the simulator.", "The points are a measure of the searched teams, not a rule of the game."],
            how=[f"A range is a jackknife over blocks of ten stages. Of {npairs} pairs about {chance} would have a range that does not touch zero by chance. No battle was played for this page."])
    # 7
    finding, says, how = squares_facts(_squares(app))
    section(finding, says, how=how)
    return {"page": "Guide", "title": "Formation guide", "props": {
        "says": explained(t["informative"], n), "newer": NEWER if store_changed(app) else None, "sections": sections, "details": details}}
