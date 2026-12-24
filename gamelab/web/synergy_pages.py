"""`/synergy` and the "Works with" section of a hero page (WEB-3 step 5): hero uplift, pair synergy and the teams that won
most, read from the `synergy` table of `site.db` (written by `tools.web build --part synergy` from `tools.synergy`).

Why: the optimizer's phase 1 plays every five-hero team of a pool, so a stored search is a full design and the numbers
need no new battle. The page shows them with their intervals and says what they are: points of win share beyond what
the two heroes' own averages predict, never a "bonus". With n heroes there are n(n-1)/2 pair intervals and about 5% of
them would exclude zero by chance; the page says so for a pool of n heroes. Only the pools that were searched are in
it, and the page says that too.

Every game-derived string (a hero name, a line label) goes through `html.escape`; no JavaScript, no inline style
(the server's Content-Security-Policy forbids them). This module never imports lupa or the engine host.
"""
import html
import itertools
import json
import re

from gamelab.web import pages

e = html.escape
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


def _hero_link(app, labels, hid, linked):
    text = e(labels[hid])
    return f'<a href="/hero/{int(hid)}">{text}</a>' if hid in linked else text


def _linked(app, ids):
    marks = ",".join("?" * len(ids))
    return {r[0] for r in app.db.execute(f"SELECT id FROM heroes WHERE id IN ({marks})", sorted(ids))} if ids else set()


def _line_label(app, line, link=True):
    if line == "":
        return "no line"
    if not str(line).isdigit():
        return f"line {e(str(line))}"
    r = app.db.execute("SELECT kind, side, side_tag FROM stages WHERE line=? LIMIT 1", (int(line),)).fetchone()
    link = f'<a href="/line/{int(line)}">line {int(line)}</a>' if link else f"line {int(line)}"
    return f"{link}: {e(pages.line_label(*r))}" if r and r[0] else link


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


def _changed_banner(app):
    return [CHANGED] if store_changed(app) else []


def no_build(app, title):
    return pages.layout(title, f'<p class="muted">The cache has no synergy rows: run <code>{e(BUILD)}</code>.</p>',
                        app.banners)


def synergy_page(app, query):
    from gamelab.web.hero_pages import first
    pools, summary = load(app)
    if not pools:
        return no_build(app, "Hero synergy")
    pid = chosen(pools, query)
    t = pools[pid]
    ids = t["heroes_ids"]
    n = len(ids)
    pairs = list(itertools.combinations(range(n), 2))
    raw = first(query, "line")
    line = "" if raw == "-" else raw
    lines = {k: v for k, v in (t.get("lines") or {}).items() if v["informative"] >= MIN_LINE}
    if raw == "" or line not in lines:
        line = "all"
    src = t if line == "all" else lines[line]
    labels = names_of(app, ids)
    linked = _linked(app, ids)
    informative = src["informative"] if line != "all" else t["informative"]
    counts = (summary or {}).get("counts", {})
    out = [
        '<p class="muted">Numbers are <b>points of win share beyond what the two heroes\' own averages predict</b>. '
        "Every stored search plays every team of its pool on one seed, so each number comes from battles already played; "
        f"none is played for this page. The measurement is from {int(counts.get('searches', 0))} complete searches over "
        f"{int(counts.get('stages', 0))} stages. Only the heroes of these pools were searched, one account's, one seed, "
        "older engines; it does not say what a hero does on a stage nobody searched. Synergy is small next to hero "
        "strength.</p>"]
    switch = " | ".join(
        (f"<b>pool of {len(pools[k]['heroes_ids'])}</b>" if k == pid else
         f'<a href="/synergy?pool={e(k)}">pool of {len(pools[k]["heroes_ids"])}</a>') +
        f' <span class="muted">({int(pools[k]["informative"])} informative stages)</span>' for k in sorted(pools, key=lambda k: (-pools[k]["informative"], k)))
    out.append(f'<p class="filters">Pool: {switch}</p>')
    lswitch = ['<b>all lines</b>' if line == "all" else f'<a href="/synergy?pool={e(pid)}">all lines</a>']
    for ln in sorted(lines, key=line_key):
        label = _line_label(app, ln, link=False)
        lswitch.append(f"<b>{label}</b>" if ln == line else
                       f'<a href="/synergy?pool={e(pid)}&amp;line={e(line_token(ln))}">{label}</a>')
    out.append(f'<p class="filters">Line (at least 10 informative stages): {" | ".join(lswitch)}</p>')
    out.append(f"<p>Pool of {n} heroes: {int(t['stages'])} stages searched, {int(t['winning'])} with a winning team, "
               f"{int(t['informative'])} informative (at least 20 winning and 20 losing teams). "
               f"Shown here: {int(informative)} informative stages.</p>")
    # heroes
    order = sorted(range(n), key=lambda i: (-src["heroes"][i]["value"], ids[i]))
    rows = "".join(
        f'<tr><td>{_hero_link(app, labels, ids[i], linked)}</td><td class="n">{points(src["heroes"][i]["value"])}</td>'
        f'<td class="n">{e(interval(src["heroes"][i]))}</td><td>{e(_word(src["heroes"][i]))}</td></tr>' for i in order)
    out.append("<h2>Heroes by uplift</h2><p class=\"muted\">Uplift: the mean win share of the teams with the hero minus the "
               "mean of all teams, in points. The interval is a delete-one-block jackknife (1.96 standard errors).</p>"
               f'<table><tr><th>Hero</th><th class="n">Uplift</th><th class="n">Interval</th><th>vs zero</th></tr>{rows}</table>')
    # matrix
    head = "".join(f'<th class="n">{e(labels[h])}</th>' for h in ids)
    mrows = []
    pos = {p: k for k, p in enumerate(pairs)}
    for i in range(n):
        cells = []
        for j in range(n):
            if i == j:
                cells.append('<td class="syn-diag"></td>')
            else:
                c = src["pairs"][pos[(min(i, j), max(i, j))]]
                cells.append(f'<td class="n {_cell_class(c)}">{points(c["value"])}</td>')
        mrows.append(f"<tr><th>{e(labels[ids[i]])}</th>{''.join(cells)}</tr>")
    chance = 0.05 * len(pairs)
    out.append(f"<h2>Pair synergy</h2><p>Points of win share beyond what the two heroes' own averages predict. Green: the "
               f"interval is above zero; red: below; grey: not different from zero. With {len(pairs)} pairs, about "
               f"{chance:.1f} of {len(pairs)} intervals would exclude zero by chance alone.</p>"
               f'<table class="matrix"><tr><th></th>{head}</tr>{"".join(mrows)}</table>')
    ex = sorted((k for k in range(len(pairs)) if _excludes(src["pairs"][k])), key=lambda k: (-src["pairs"][k]["value"], pairs[k]))
    above = sum(src["pairs"][k]["value"] > 0 for k in ex)
    if not ex:
        out.append("<p>No pair differs from zero here.</p>")
    else:
        sign = _line_signs(t, pos)
        prow = "".join(
            f'<tr><td>{_hero_link(app, labels, ids[pairs[k][0]], linked)} and {_hero_link(app, labels, ids[pairs[k][1]], linked)}</td>'
            f'<td class="n">{points(src["pairs"][k]["value"])}</td><td class="n">{e(interval(src["pairs"][k]))}</td>'
            f'<td>{e(sign(k) or "-")}</td></tr>' for k in ex)
        out.append(f"<h3>Pairs that differ from zero: {len(ex)} of {len(pairs)} (above {above}, below {len(ex) - above})</h3>"
                   f'<table><tr><th>Pair</th><th class="n">Synergy</th><th class="n">Interval</th><th>Lines with the same sign</th></tr>{prow}</table>')
    ag = t.get("agree")
    if ag:
        out.append(f"<p class=\"muted\">The sign of a pair agrees between the two lines with most informative stages "
                   f"for {int(ag['agree'])} of {int(ag['of'])} pairs.</p>")
    # teams
    bt = t.get("backtest")
    won = (t.get("won_most") or {}).get(line if line != "all" else "all") or {"stages": 0, "teams": []}
    trows = []
    for team, w in won["teams"][:TOP_TEAMS]:
        members = [int(h) for h in team.split("-")]
        lab = names_of(app, members)
        lk = _linked(app, members)
        trows.append(f'<tr><td>{", ".join(_hero_link(app, lab, h, lk) for h in members)}</td><td class="n">{int(w)}</td></tr>')
    bt_text = ""
    if bt:
        h = bt["hits"]
        bt_text = (f'<p class="muted">Back-test, top {int(bt["top"])} teams ranked from the other lines, over '
                   f'{int(bt["targets"])} stages with a winning team: uplift {int(h["uplift"])}, uplift and pairs {int(h["pairs"])}, '
                   f"teams that won most {int(h['won'])}. {e(verdict(bt)[0])}</p>")
    out.append(f"<h2>Teams that won most</h2><p>Out of {int(won['stages'])} stages searched.</p>"
               f'<table><tr><th>Team</th><th class="n">Stages won</th></tr>{"".join(trows)}</table>{bt_text}')
    return pages.layout("Hero synergy", "".join(out), list(app.banners) + _changed_banner(app))


RANKINGS = (("uplift", "ranking by hero uplift alone"), ("pairs", "ranking by uplift and pair synergy"),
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
        return (f"Every ranking holds a winner on at least {int(CEILING * 100)}% of these stages, so this pool is at the "
                f"ceiling and the test cannot tell them apart.", leaders)
    if len(leaders) == len(RANKINGS):
        return ("All three rankings tie, so this test does not favour one.", leaders)
    if len(leaders) == 1:
        return (f"{name[leaders[0]].capitalize()} did best ({top} of {total}).", leaders)
    return (f"{' and '.join(name[k] for k in leaders).capitalize()} tie for best at {top} of {total}.", leaders)


def verdict_advice(bt):
    """The guide's closing sentence of section 1, from the same figures."""
    sentence, leaders = verdict(bt)
    if sentence.startswith(("Every ranking", "All three")):
        return "So in this pool the test gives no reason to prefer one guide over another."
    if leaders == ["won"]:
        return "So here the teams that keep winning are the best guide, and the pair numbers explain more than they recommend."
    if leaders == ["pairs"]:
        return "So here ranking by uplift and pair synergy did best, ahead of the list of past winners."
    if leaders == ["uplift"]:
        return "So here hero uplift alone did best; adding pair synergy or past winners did not help."
    return "So the best rankings tie here, and the test does not pick one."


def _word(c):
    cl = _cell_class(c)
    return {"syn-above": "above zero", "syn-below": "below zero"}.get(cl, "not different" if c["lo"] is not None else "no interval")


def _line_signs(t, pos):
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


def works_with(app, hero_id):
    """The "Works with" section of a hero page: html. A hero in no pool: "not in any complete search"; no rows: the build
    command. A hero in two pools shows the pool with most informative stages."""
    pools, small, _ = _load_all(app)
    if not pools:
        return f'<h2>Works with</h2><p class="muted">The cache has no synergy rows: run <code>{e(BUILD)}</code>.</p>'
    mine = [k for k, t in pools.items() if hero_id in t["heroes_ids"]]
    if not mine and hero_id in small:
        return ('<h2>Works with</h2><p class="muted">This hero was searched only in pools too small to measure (fewer than '
                f'{MIN_POOL} informative stages), so nothing is known about its pairs.</p>')
    if not mine:
        return ('<h2>Works with</h2><p class="muted">This hero is not in any complete search, so nothing is known '
                'about its pairs.</p>')
    pid = min(mine, key=lambda k: (-pools[k]["informative"], k))
    t = pools[pid]
    ids = t["heroes_ids"]
    n = len(ids)
    me = ids.index(hero_id)
    up = t["heroes"][me]
    pairs = list(itertools.combinations(range(n), 2))
    mine_pairs = [(k, p[1] if p[0] == me else p[0]) for k, p in enumerate(pairs) if me in p]
    ex = [(k, o) for k, o in mine_pairs if _excludes(t["pairs"][k])]
    partners = names_of(app, [ids[o] for _, o in ex])
    linked = _linked(app, [ids[o] for _, o in ex])

    def block(sign, title):
        rows = sorted((x for x in ex if (t["pairs"][x[0]]["value"] > 0) == sign),
                      key=lambda x: (-abs(t["pairs"][x[0]]["value"]), ids[x[1]]))[:HERO_PAIRS]
        if not rows:
            return ""
        li = "".join(f'<li>{_hero_link(app, partners, ids[o], linked)}: {points(t["pairs"][k]["value"])} '
                     f'({e(interval(t["pairs"][k]))})</li>' for k, o in rows)
        return f"<h3>{title}</h3><ul>{li}</ul>"
    body = block(True, "Pairs above zero") + block(False, "Pairs below zero")
    if not body:
        body = "<p>No pair of this hero differs from zero.</p>"
    return ('<h2>Works with</h2>'
            f"<p>In the pool of {n} heroes ({int(t['informative'])} informative stages): uplift {points(up['value'])} points of "
            f"win share ({e(interval(up))}). Pair synergy is points of win share beyond what the two heroes' own averages "
            f'predict; about 5% of intervals exclude zero by chance. <a href="/synergy?pool={e(pid)}">All pairs of the pool</a>.</p>'
            f"{body}")


# ---- /guide ---------------------------------------------------------------------------------------------------

SECTIONS = ("What decides a win", "The heroes that carry", "Pairs to keep together and apart", "Teams that keep winning",
            "Where composition did not help", "Limits", "Squares")
GUIDE_TOP = 5


def _range(cells):
    vs = [c["value"] for c in cells]
    return min(vs), max(vs)


def squares_text(sq):
    """The guide's section 7 from the stored squares counts (`tools.synergy squares_counts`); every sentence follows the
    figures, and nothing is claimed that they do not show."""
    if not sq:
        return "<p>The squares counts are not built: run <code>.venv/bin/python -m tools.web build --part synergy</code>.</p>"
    front, chance, total = sq["front"], sq["chance"], sum(sq["front"])
    pct = round(sq["share"] * 100)
    head = (f"<p>A search can also place its five heroes on the 13 squares. A complete screen plays every set of free squares "
            f"for one team, one seed and one order of its heroes, with one battle for each set and no subordinate unit. The store "
            f"holds {int(sq['complete'])} complete screens; {int(sq['other'])} groups were not used (another size, a subordinate "
            f"unit, or more battles than square sets).</p>")
    if total == 0:
        return head + "<p>No complete screen has a best front-row count to report.</p>"
    best = ", ".join(f"{c} on {int(v)}" for c, v in enumerate(front))
    exp = ", ".join(f"{c} on {x:.0f}" for c, x in enumerate(chance))
    gap = max(range(4), key=lambda c: (abs(front[c] - chance[c]), -c))
    spread = (f"The best number of heroes in the front row (the three squares nearest the enemy) was {best}, of {total} "
              f"screens. If the damage ranks of each screen were shuffled, the expected split is {exp} (a fixed-seed shuffle, "
              f"because the four counts cover different numbers of placements). The largest gap is {front[gap] - chance[gap]:+.0f} "
              f"screens at count {gap}. No test of that gap is made here, so the spread is not offered as a finding.")
    ok, one = int(sq["heroes_ok"]), int(sq["one_row"])
    if ok == 0:
        hero = f"<p>No hero stood in {int(sq['min_screens'])} complete screens, so no per-hero figure is given.</p>"
    else:
        verdict = ("so no row is claimed for any hero." if one * 2 <= ok else
                   "so most heroes had one row that was best on most of their screens; that is a measurement of these "
                   "screens only, not a rule.")
        hero = (f"<p>For each hero, the best row was found on each screen (the row with the lowest mean damage rank, among rows "
                f"holding it at least {int(sq['min_placed'])} times). One row was best on at least {pct}% of the screens for "
                f"{one} of {ok} heroes with at least {int(sq['min_screens'])} screens, {verdict} A hero fills the squares in "
                f"its place in the order, front to back, so its row is tied to that place and the two cannot be told apart "
                f"here. By place in the order alone, {int(sq['one_pos'])} of {int(sq['positions_ok'])} places had one best "
                f"row on at least {pct}% of their screens.</p>")
    left = ("<p>This does not say which squares suit a given enemy, other seeds, other engine versions or other levels. "
            "It ranks battles by damage, which is not the same as winning.</p>")
    return f"{head}<p>{e(spread)}</p>{hero}{left}"


def guide_page(app, query):
    """`/guide`: seven sections of our own text with every number read from the main pool of the `synergy` table."""
    pools, summary = load(app)
    if not pools:
        return no_build(app, "Formation guide")
    pid = default_pool(pools)
    t = pools[pid]
    ids = t["heroes_ids"]
    n = len(ids)
    pairs = list(itertools.combinations(range(n), 2))
    labels = names_of(app, ids)
    linked = _linked(app, ids)
    link = lambda h: _hero_link(app, labels, h, linked)  # noqa: E731
    bt = t.get("backtest")
    hmin, hmax = _range(t["heroes"])
    pmin, pmax = _range(t["pairs"])
    chance = 0.05 * len(pairs)
    out = [f'<p class="muted">Every number here is read from stored searches of {n} heroes ({int(t["informative"])} informative '
           f'stages, the pool with the most). See <a href="/synergy">the tables</a> for all of them.</p>']

    def section(i, body):
        out.append(f'<h2 id="s{i}">{i}. {e(SECTIONS[i - 1])}</h2>{body}')
    # 1
    if bt:
        h = bt["hits"]
        test = (f"To see which numbers help, we ranked every team from the other stage lines only and asked whether the top "
                f"{int(bt['top'])} held a winner of a stage. Over {int(bt['targets'])} stages that some team wins: ranking by hero "
                f"uplift alone held a winner on {int(h['uplift'])}; adding pair synergy, {int(h['pairs'])}; simply taking the teams that "
                f"won most on the other lines, {int(h['won'])}. {verdict(bt)[0]} {verdict_advice(bt)}")
    else:
        test = "There is only one stage line in this pool, so the ranking test was not run."
    section(1, f"<p>Single heroes matter more than pairs. Uplift (the mean win share of teams with a "
               f"hero, minus the mean of all teams) runs from {points(hmin)} to {points(hmax)} points. Pair synergy (points of win "
               f"share beyond what the two heroes' own averages predict) runs from {points(pmin)} to {points(pmax)}.</p><p>{e(test)}</p>")
    # 2
    order = sorted(range(n), key=lambda i: (-t["heroes"][i]["value"], ids[i]))
    above = [i for i in order if _cell_class(t["heroes"][i]) == "syn-above"]
    rows = "".join(f'<li>{link(ids[i])}: {points(t["heroes"][i]["value"])} ({e(interval(t["heroes"][i]))})</li>'
                   for i in above[:GUIDE_TOP])
    section(2, f"<p>{len(above)} of {n} heroes have an uplift interval above zero. The strongest:</p><ul>{rows}</ul>"
               if above else "<p>No hero has an uplift interval above zero here.</p>")
    # 3
    ex = [k for k in range(len(pairs)) if _excludes(t["pairs"][k])]
    sign = _line_signs(t, None)
    no_lines = not t.get("lines")

    def plist(sel, title):
        ks = sorted((k for k in ex if sel(t["pairs"][k]["value"])), key=lambda k: (-abs(t["pairs"][k]["value"]), pairs[k]))
        if not ks:
            return ""
        li = "".join(f'<li>{link(ids[pairs[k][0]])} and {link(ids[pairs[k][1]])}: {points(t["pairs"][k]["value"])} '
                     f'{"" if no_lines else f"({e(sign(k))} lines with the same sign)"}</li>' for k in ks[:GUIDE_TOP])
        return f"<h3>{title}</h3><ul>{li}</ul>"
    body = plist(lambda v: v > 0, "Keep together") + plist(lambda v: v < 0, "Keep apart")
    section(3, f"<p>Only pairs whose interval excludes zero are listed: {len(ex)} of {len(pairs)}. With {len(pairs)} pairs, about "
               f"{chance:.1f} would do so by chance alone, so a single pair is a hint, not a rule.</p>"
               + (body or "<p>No pair differs from zero.</p>"))
    # 4
    won = t.get("won_most") or {}
    lines = sorted((k for k, v in (t.get("lines") or {}).items() if v["informative"] >= MIN_LINE), key=line_key)
    parts = []
    for key in (lines or ["all"]):
        w = won.get(key) or won.get("all") or {"stages": 0, "teams": []}
        li = ""
        for team, wins in w["teams"][:3]:
            members = [int(h) for h in team.split("-")]
            lab = names_of(app, members)
            lk = _linked(app, members)
            li += f'<li>{", ".join(_hero_link(app, lab, m, lk) for m in members)}: won {int(wins)} of {int(w["stages"])} stages</li>'
        name = "all stages" if key == "all" else _line_label(app, key, link=False)
        parts.append(f"<h3>{name}</h3><ul>{li}</ul>")
    section(4, "<p>These teams won the most stages of their line. Try them first.</p>" + "".join(parts))
    # 5
    nowin = int(t["stages"]) - int(t["winning"])
    section(5, f"<p>{nowin} of {int(t['stages'])} searched stages have no winning team among the teams of these {n} heroes, on "
               f"the one seed and the one placement of squares each search used, on the engine of its time. That is all that "
               f"was measured. It does not rule out a win on other seeds, on other squares, on the current engine, or with "
               f"other heroes or levels.</p><p>Only the {n} heroes searched are covered. The cache and the history store do not "
               f"record how many heroes the account owns, so no share of the roster is given. A hero in no pool here was "
               f"either searched only in pools too small to measure (fewer than {MIN_POOL} informative stages) or never "
               f"searched.</p>")
    # 6
    section(6, "<p>One account, one seed per team, and battles recorded on earlier engine versions. Intervals come from a "
               f"jackknife over blocks of ten stages. With {len(pairs)} pair intervals, about {chance:.1f} would exclude zero by "
               "chance. Synergy is a measure of the searched teams; it is not a rule of the game. Nothing here ran a new "
               "battle.</p>")
    # 7
    section(7, squares_text(_squares(app)))
    return pages.layout("Formation guide", "".join(out), list(app.banners) + _changed_banner(app))
