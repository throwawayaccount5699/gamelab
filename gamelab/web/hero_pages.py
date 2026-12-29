"""HTML of the hero pages (WEB-2 step 4): `/heroes`, `/hero/<id>` and `/stats`, read from the cache only.

Why: the cache (gamelab/web/build.py, the heroes part) holds the client's own numbers and text; these pages show them
and compute nothing about battles. The server process never loads lupa or the host.

Rules (ours, each from the plan): a stored grid point is shown as stored, never interpolated. Text has a status
(`en`, `split`, `plain`, `empty`, `miss`, `placeholder`): `miss` and `placeholder` show "not translated in the language
table" and never the stored Chinese; a hero name that is not `en` shows the codename and id. Numbers follow the
client's `GetAttrChangeDisplay` (READ IN CODE `WORK/decompiled/hu_game_common1.lua` 391367-391470): floor to the row's
`Decimal` places (none when the key has no row: `%.6g`), then the row's `DisplayRule` template `${Value}%` if it has
one. The client also abbreviates large numbers (K, M, B) and raises for a key with no row; this site writes the number
in full with thousands separators. Every cached string goes through `html.escape`; an attribute key that is not
`[A-Za-z0-9_]+` gets no anchor.
"""
import datetime
import json
import math
import re
import struct

from gamelab.web import richtext, synergy_pages
from gamelab.web.pages import e, hosted, layout

NOT_TRANSLATED = "not translated in the language table"
SHOWN = ("en", "split", "plain")
KEY = re.compile(r"^[A-Za-z0-9_]+$")
BUILD_HINT = "run `.venv/bin/python -m tools.web build --part heroes`"
FILTER_KINDS = (("faction", "faction"), ("job", "job"), ("rarity", "rarity"))
DEFAULT_LEVEL, LEVEL_CAP = 240, 300
BIG = 10 ** 9


def first(query, name):
    """The first value of query parameter `name`, or ''."""
    v = query.get(name) or [""]
    return v[0]


def to_int(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


def fmt_attr(value, decimal, rule):
    """One attribute value as the client's panel writes it, in full: None is "-"; a key with no row (`decimal` None) is
    `%.6g`; else floor to `decimal` places, thousands separators, and the `${Value}` template of `rule` if it has one."""
    if value is None:
        return "-"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    if decimal is None:
        return "%.6g" % value
    if not math.isfinite(value):
        return "-"
    if decimal > 0:
        scale = 10 ** decimal
        text = f"{math.floor(value * scale) / scale:,.{decimal}f}"
    else:
        text = f"{math.floor(value):,}"
    if isinstance(rule, str) and "${Value}" in rule:
        text = rule.replace("${Value}", text)
    return text


def fmt_power(value):
    return "-" if value is None else f"{round(value):,}"


def text_html(t, empty="-"):
    """HTML text of a stored {"en", "status"}: the English, or "not translated in the language table"."""
    if not t or t.get("status") == "empty" or not t.get("en"):
        return e(empty)
    if t["status"] in SHOWN:
        return e(t["en"])
    return f'<span class="muted">{NOT_TRANSLATED}</span>'


def hero_label(doc):
    """English name when its status is en, else the codename and id; never the stored Chinese text."""
    n = doc.get("name") or {}
    if n.get("status") == "en" and n.get("en"):
        return n["en"]
    return f"{doc.get('codename') or 'hero'} (id {doc['id']})"


def release(ts):
    if not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return "-"
    try:
        return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d UTC")
    except (OverflowError, OSError, ValueError):
        return "-"


def load_heroes(db):
    """{id: profile dict} of the `heroes` table."""
    return {r[0]: json.loads(r[1]) for r in db.execute("SELECT id, json FROM heroes ORDER BY id")}


def load_attrs(db):
    """{key: attribute row dict}."""
    return {r[0]: json.loads(r[1]) for r in db.execute("SELECT key, json FROM attrs")}


def label_names(db, kind):
    """{id: display text}: the name when the status shows English, else "<kind> <id>"."""
    out = {}
    for i, name, status in db.execute("SELECT id, name, status FROM names WHERE kind=?", (kind,)):
        out[i] = name if status in SHOWN and name else f"{kind} {i}"
    return out


def attr_label(attrs, key):
    """(header text, title) of a key: the client's English name when it has one, else the engine key."""
    r = attrs.get(key)
    if r and (r.get("tips") or {}).get("status") in SHOWN and r["tips"].get("en"):
        return r["tips"]["en"], key
    return key, "no English client name" if r is None or not r.get("has_row") else NOT_TRANSLATED


def attr_link(attrs, key):
    text, title = attr_label(attrs, key)
    if KEY.match(key):
        return f'<a href="/stats#attr-{e(key)}" title="{e(title)}">{e(text)}</a>'
    return f'<span title="{e(title)}">{e(text)}</span>'


def attr_format(attrs, key, value):
    r = attrs.get(key)
    if r is None or not r.get("has_row"):
        return fmt_attr(value, None, None)
    return fmt_attr(value, r.get("decimal") if r.get("decimal") is not None else 0, r.get("display_rule"))


def order_key(attrs, key):
    r = attrs.get(key)
    o = r.get("display_order") if r else None
    return (o if isinstance(o, (int, float)) and not isinstance(o, bool) else BIG, key)


def no_build(app, what):
    return layout(what, f'<p class="muted">The cache has no hero data: {e(BUILD_HINT)}.</p>', app.banners)


# ---- /heroes
def heroes_page(app, query):
    db = app.db
    heroes = load_heroes(db)
    if not heroes:
        return no_build(app, "Heroes")
    labels = {kind: label_names(db, kind) for _, kind in FILTER_KINDS}
    field = {"faction": "tag", "job": "job", "rarity": "rarity"}
    chosen = {}
    for name, kind in FILTER_KINDS:
        v = to_int(first(query, name))
        if v is not None and any(h[field[kind]] == v for h in heroes.values()):
            chosen[name] = v  # an id no hero has is ignored

    def link(name, value, text):
        params = {k: v for k, v in chosen.items() if k != name}
        if value is not None:
            params[name] = value
        qs = "&amp;".join(f"{k}={int(v)}" for k, v in sorted(params.items()))
        on = ' class="on"' if chosen.get(name) == value else ""
        return f'<a{on} href="/heroes{"?" + qs if qs else ""}">{e(text)}</a>'

    filters = []
    for name, kind in FILTER_KINDS:
        ids = sorted({h[field[kind]] for h in heroes.values() if h[field[kind]] is not None})
        opts = [link(name, None, "all")] + [link(name, i, labels[kind].get(i, f"{kind} {i}")) for i in ids]
        filters.append(f'<p class="filters">{e(name.capitalize())}: {" ".join(opts)}</p>')
    shown = [h for h in heroes.values()
             if all(h[field[kind]] == chosen[name] for name, kind in FILTER_KINDS if name in chosen)]
    rows = "".join(
        f'<tr><td><a href="/hero/{int(h["id"])}">{e(hero_label(h))}</a></td><td class="n">{int(h["id"])}</td>'
        f'<td>{e(labels["faction"].get(h["tag"], "-"))}</td><td>{e(labels["job"].get(h["job"], "-"))}</td>'
        f'<td>{e(labels["rarity"].get(h["rarity"], "-"))}</td><td>{e(str(h["damage_type"] or "-"))}</td>'
        f'<td class="n">{int(h["max_quality"])}</td></tr>' for h in sorted(shown, key=lambda h: (hero_label(h).lower(), h["id"])))
    body = ("".join(filters) + f'<p class="muted">{len(shown)} of {len(heroes)} heroes.</p>'
            '<table><tr><th>Name</th><th class="n">ID</th><th>Faction</th><th>Class</th><th>Rarity</th>'
            f'<th>Damage</th><th class="n">Max quality</th></tr>{rows}</table>')
    return layout("Heroes", body, app.banners)


# ---- /hero/<id>
def grid_point(level, ep):
    return f"Level {int(level)}" if not ep else f"Season level {int(ep)} (hero level {int(level)})"


def hero_page(app, hero_id, query):
    db = app.db
    row = db.execute("SELECT json FROM heroes WHERE id=?", (hero_id,)).fetchone()
    if row is None:
        return None
    h = json.loads(row[0])
    mq = int(h["max_quality"])
    q = to_int(first(query, "q"))
    if q is None or not 1 <= q <= mq:
        q = mq
    attrs = load_attrs(db)
    labels = {kind: label_names(db, kind) for _, kind in FILTER_KINDS}
    labels["quality"] = label_names(db, "quality")
    subs = ", ".join(str(int(s)) for s in h.get("subs") or []) or "-"
    profile = (
        f'<p>{text_html(h.get("title"))}</p><p>{text_html(h.get("desc"))}</p>'
        f'<table><tr><th>ID</th><td>{int(h["id"])}</td><th>Codename</th><td>{e(h.get("codename") or "-")}</td></tr>'
        f'<tr><th>Faction</th><td>{e(labels["faction"].get(h["tag"], "-"))}</td><th>Class</th>'
        f'<td>{e(labels["job"].get(h["job"], "-"))}</td></tr>'
        f'<tr><th>Rarity</th><td>{e(labels["rarity"].get(h["rarity"], "-"))}</td><th>Damage</th>'
        f'<td>{e(str(h.get("damage_type") or "-"))}</td></tr>'
        f'<tr><th>Range</th><td>{"melee" if h.get("melee") else "ranged"}</td><th>Gallery</th>'
        f'<td>{"yes" if h.get("gallery") else "no"}</td></tr>'
        f'<tr><th>Release</th><td>{e(release(h.get("enable_time")))}</td><th>Max quality</th><td>{mq}'
        f' ({e(labels["quality"].get(mq, "-"))})</td></tr>'
        f'<tr><th>Subordinates</th><td colspan="3">{e(subs)}</td></tr></table>')
    form = (f'<form method="get" action="/hero/{int(hero_id)}"><label>Quality (1 to {mq}) '
            f'<input type="number" name="q" min="1" max="{mq}" value="{q}"></label> <button type="submit">Show</button>'
            f'</form><p class="muted">Showing quality {q}: {e(labels["quality"].get(q, "-"))}.</p>')
    got = db.execute("SELECT json FROM hero_stats WHERE hero=? AND quality=?", (hero_id, q)).fetchone()
    if got is None:
        stats = '<p class="muted">no stats in the cache: run the build.</p>'
    else:
        g = json.loads(got[0])
        keys = sorted(g["keys"], key=lambda k: order_key(attrs, k))
        idx = {k: 4 + g["keys"].index(k) for k in keys}
        head = ('<tr><th>Point</th><th class="n">Power</th>' + "".join(
            f'<th class="n">{attr_link(attrs, k)}</th>' for k in keys) + "</tr>")
        lines = []
        for r in g["rows"]:
            lines.append(f'<tr><td>{e(grid_point(r[0], r[1]))}</td><td class="n">{e(fmt_power(r[2]))}</td>' + "".join(
                f'<td class="n">{e(attr_format(attrs, k, r[idx[k]]))}</td>' for k in keys) + "</tr>")
        const = [(k, v) for k, v in sorted(g["base"].items(), key=lambda kv: order_key(attrs, kv[0]))
                 if k not in g["keys"] and v not in (None, 0)]
        const_html = ('<h3>Fixed values (the same at every point)</h3><table>' + "".join(
            f'<tr><td>{attr_link(attrs, k)}</td><td class="n">{e(attr_format(attrs, k, v))}</td></tr>'
            for k, v in const) + "</table>") if const else ""
        every = "".join(f'<tr><td>{attr_link(attrs, k)}</td><td class="n">{e(attr_format(attrs, k, v))}</td></tr>'
                        for k, v in sorted(g["base"].items(), key=lambda kv: order_key(attrs, kv[0])))
        stats = (f'<h2>Stats at quality {q}</h2><p class="muted">Computed by the client\'s own hero-panel calculator at '
                 f'these stored points (hero level 1 to 300, then season level at level 300; not interpolated). '
                 f'Numbers are written in full: the client abbreviates large ones.</p><table>{head}{"".join(lines)}</table>'
                 f'{const_html}<details><summary>All {len(g["base"])} attributes at level 1</summary>'
                 f'<table>{every}</table></details>')
    from gamelab.web import account_pages, lore_pages
    return layout(hero_label(h), profile + form + stats + account_pages.account_section(app, h) + skills_section(app, h, query)
                  + lore_pages.stories_section(app, int(h["id"]), query)
                  + synergy_pages.works_with(app, int(h["id"])), app.banners)


# ---- /stats
def glossary(attrs):
    rows = []
    for k in sorted(attrs, key=lambda k: order_key(attrs, k)):
        r = attrs[k]
        anchor = f'<a id="attr-{e(k)}"></a>' if KEY.match(k) else ""
        if not r.get("has_row"):
            name = '<span class="muted">no client name</span>'
        else:
            name = text_html(r.get("tips"), empty="no client name")
        group = text_html(r.get("label")) if r.get("has_row") else "-"
        desc = text_html(r.get("description")) if r.get("has_row") else "-"
        rule = r.get("display_rule")
        rows.append(f'<tr><td>{anchor}{name}</td><td>{group}</td><td>{desc}</td><td>{e(k)}</td>'
                    f'<td>{"yes" if r.get("is_display") else "no" if r.get("has_row") else "-"}</td>'
                    f'<td class="n">{e("-" if r.get("decimal") is None else str(r["decimal"]))}</td>'
                    f'<td>{e(str(rule)) if rule else "-"}</td></tr>')
    return ('<table><tr><th>Name</th><th>Group</th><th>Description</th><th>Engine key</th><th>Shown</th>'
            f'<th class="n">Decimals</th><th>Rule</th></tr>{"".join(rows)}</table>')


def point_value(g, key, level, ep):
    """The stored value of `key` at (level, ep) of one grid, or None."""
    for r in g["rows"]:
        if r[0] == level and r[1] == ep:
            if key == "power":
                return r[2]
            if key in g["keys"]:
                return r[4 + g["keys"].index(key)]
            return g["base"].get(key)
    return None


def stats_page(app, query):
    db = app.db
    heroes = load_heroes(db)
    attrs = load_attrs(db)
    if not heroes or not attrs:
        return no_build(app, "Stats")
    top = max(h["max_quality"] for h in heroes.values())
    q = to_int(first(query, "q"))
    pts = db.execute("SELECT json FROM hero_stats WHERE quality=? LIMIT 1", (1,)).fetchone()
    points = [(r[0], r[1]) for r in json.loads(pts[0])["rows"]] if pts else []
    lv, ep = to_int(first(query, "lv")), to_int(first(query, "ep"))
    if q is None or not 1 <= q <= top:
        q = top
    if (lv, ep if ep is not None else 0) not in points:
        lv, ep = DEFAULT_LEVEL, 0
    ep = ep or 0
    grids = {}
    for hid, j in db.execute("SELECT hero, json FROM hero_stats WHERE quality=?", (q,)):
        grids[hid] = json.loads(j)
    cols = sorted({k for g in grids.values() for k in g["keys"]}, key=lambda k: order_key(attrs, k))
    sort = first(query, "sort")
    if sort != "power" and sort not in cols:
        sort = "power"
    desc = first(query, "desc") != "0"

    def value(hid, key):
        g = grids.get(hid)
        return None if g is None else point_value(g, key, lv, ep)
    ids = sorted(heroes)
    have = [i for i in ids if value(i, sort) is not None]
    missing = [i for i in ids if value(i, sort) is None]
    have.sort(key=lambda i: (-value(i, sort) if desc else value(i, sort), i))
    levels = sorted({p[0] for p in points if p[1] == 0})
    eps = sorted({p[1] for p in points if p[0] == LEVEL_CAP and p[1]})

    def sort_link(key, text):
        nxt = "0" if (sort == key and desc) else "1"
        return (f'<a href="/stats?q={q}&amp;lv={lv}&amp;ep={ep}&amp;sort={e(key)}&amp;desc={nxt}">{text}</a>')
    head = ('<tr><th>Hero</th><th class="n">' + sort_link("power", "Power") + "</th>" + "".join(
        f'<th class="n">{sort_link(k, e(attr_label(attrs, k)[0]))}</th>' for k in cols) + "</tr>")
    lines = []
    for i in have + missing:
        h = heroes[i]
        absent = i not in grids
        cells = "".join(f'<td class="n">{e("-" if absent else attr_format(attrs, k, value(i, k)))}</td>' for k in cols)
        lines.append(f'<tr><td><a href="/hero/{int(i)}">{e(hero_label(h))}</a></td><td class="n">'
                     f'{e("-" if absent else fmt_power(value(i, "power")))}</td>{cells}</tr>')
    form = ('<form method="get" action="/stats">'
            f'<label>Quality <input type="number" name="q" min="1" max="{top}" value="{q}"></label> '
            f'<label>Level <input type="number" name="lv" value="{lv}"></label> '
            f'<label>Season level <input type="number" name="ep" value="{ep}"></label> '
            f'<button type="submit">Compare</button></form>'
            f'<p class="muted">Stored points: level {", ".join(map(str, levels))} (season level 0); season level '
            f'{", ".join(map(str, eps))} (hero level {LEVEL_CAP}). A point that is not stored shows level {DEFAULT_LEVEL}.</p>')
    if hosted(app):  # WEB-15: a copy holds the default level only
        form = '<p class="muted">Other levels and qualities can be compared on the Mac\'s site.</p>'
    body = (f'<h2>Compare heroes</h2>{form}<p>Quality {q}, {e(grid_point(lv, ep))}. A hero below this quality shows "-".</p>'
            f'<table>{head}{"".join(lines)}</table><h2>Attributes</h2>'
            '<p class="muted">The client abbreviates large numbers (K, M, B); this site writes them in full.</p>'
            + glossary(attrs))
    return layout("Stats", body, app.banners)


# ---- skills and the glossary (step 8) ------------------------------------------------------------------------
SLOT_NAMES = {4: "mastery", 5: "exclusive weapon", 6: "awakening", 7: "season"}  # ed.HeroConfig, hu_game_common1.lua 392209
NO_TEXT = "the client shows a picture here and no text"
BUILD_SKILLS = "run `.venv/bin/python -m tools.web build --part skills`"


def load_glossary(app):
    """({key: stored entry}, {key: label}) of the `glossary` table, read once per `App`. The label of a link with no inner
    text is the entry's English tip text (empty for a picture-only key, which the rich text rules accept as a key)."""
    got = getattr(app, "glossary_cache", None)
    if got is None:
        from gamelab.web import build
        entries = build.load_site_links(app.db)  # the skills glossary, plus the lore link keys it lacks
        labels = {k: (v["en"] if v["status"] in SHOWN else "") for k, v in entries.items()
                  if v["kind"] != "none" and KEY.match(k)}
        got = app.glossary_cache = (entries, labels)
    return got


def rich(app, t):
    """HTML of a stored skill text {"en", "status"}: the client's rich text made safe, or the not-translated note."""
    if not t or t.get("status") == "empty" or not t.get("en"):
        return "-"
    if t["status"] not in SHOWN:
        return f'<span class="muted">{NOT_TRANSLATED}</span>'
    return richtext.to_html(t["en"], load_glossary(app)[1])[0]


def unlock_text(r):
    """The unlock conditions of a skill row, from the fields `ed.Unit` compares (READ IN CODE hu_game_module1.lua
    134042-134075): level, exclusive weapon level, mastery level, awakening level, season level, and the imba flag."""
    out = []
    if r.get("UnlockLevel") is not None:
        out.append(f"level {int(r['UnlockLevel'])}")
    for field, label, floor in (("UnlockExclusive", "exclusive weapon level", 0), ("UnlockMastery", "mastery level", 0),
                                ("UnlockAwakenLevel", "awakening level", 1), ("UnlockSeasonLevel", "season level", 1)):
        v = r.get(field)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= floor:
            out.append(f"{label} {int(v)}")
    if r.get("UnlockByImba"):
        out.append("imba")
    return ", ".join(out) or "-"


def skill_table(app, rows, field):
    """Groups of rows by display slot, rows by skill level then id; `field` names the text column (`ep`, `mn`, `text`)."""
    groups = {}
    for r in rows:
        groups.setdefault(r.get("DisplaySlot"), []).append(r)
    out = []
    for slot in sorted(groups, key=lambda x: (x is None, x if isinstance(x, (int, float)) else 0)):
        label = "no slot" if not isinstance(slot, (int, float)) else (
            f"Slot {int(slot)}" + (f" ({SLOT_NAMES[int(slot)]})" if int(slot) in SLOT_NAMES else ""))
        body = "".join(
            f'<tr><td class="n">{e(str(r.get("SkillLevel", "-")))}</td><td>{e(unlock_text(r))}</td>'
            f'<td>{text_html(r.get("name"))}</td><td>{rich(app, r.get(field))}</td></tr>'
            for r in sorted(groups[slot], key=lambda r: (r.get("SkillLevel") or 0, r.get("SkillID") or 0)))
        out.append(f'<h3>{e(label)}</h3><table><tr><th class="n">Level</th><th>Unlock</th><th>Name</th><th>Text</th></tr>'
                   f'{body}</table>')
    return "".join(out)


def skills_section(app, h, query):
    """The Skills section of `/hero/<id>`: `?text=mn|ep` picks the variant (default `ep`), then one group per display slot
    and a group per season."""
    row = app.db.execute("SELECT json FROM hero_skills WHERE hero=?", (h["id"],)).fetchone()
    if row is None:
        return f'<h2>Skills</h2><p class="muted">no skills in the cache: {e(BUILD_SKILLS)}.</p>'
    doc = json.loads(row[0])
    variant = first(query, "text")
    if variant not in ("mn", "ep"):
        variant = "ep"
    other = "mn" if variant == "ep" else "ep"
    note = ("Text as the client writes it with the season (EP) state on" if variant == "ep"
            else "Text as the client writes it outside the season (EP) state")
    body = (f'<h2>Skills</h2><p class="muted">{note}. <a href="/hero/{int(h["id"])}?text={other}">Show the '
            f'{"season-off" if other == "mn" else "season-on"} text</a>.</p>' + skill_table(app, doc["skills"], variant))
    for key in sorted(doc["season"], key=lambda k: (len(k), k)):
        body += f'<h2>Season {e(key)} skills</h2>' + skill_table(app, doc["season"][key], "text")
    return body


NO_PIC = "the picture is not in the local art folder"
REFUSED_PIC = "the picture file in the local art folder was refused (not a PNG, too large or outside the folder)"


def picture_html(app, key, entry):
    """The `<img>` of glossary keyword `key` (width and height from the PNG header), or "" when the entry has no picture path
    or the file is not served (WEB-6, `server.pic_file`)."""
    from gamelab.web import server
    f = server.pic_file(app, key) if entry.get("pic") else None
    if f is None:
        return ""
    with open(f, "rb") as fh:
        w, h = struct.unpack(">II", fh.read(24)[16:24])
    return f'<img class="kwpic" src="/pic/{e(key)}" alt="picture of keyword {e(key)}" width="{w}" height="{h}">'


def glossary_page(app):
    from gamelab.web import server
    entries = load_glossary(app)[0]
    if not entries:
        return layout("Glossary", f'<p class="muted">The cache has no glossary: {e(BUILD_SKILLS)}.</p>', app.banners)
    rows = []
    for k in sorted(entries):
        v = entries[k]
        anchor = f'<a id="k-{e(k)}"></a>' if KEY.match(k) else ""
        img = picture_html(app, k, v) if KEY.match(k) else ""
        why = "" if img or not v.get("pic") else (REFUSED_PIC if server.pic_state(app, k)[0] == "refused" else NO_PIC)
        note = f'<span class="muted">{why}</span>' if why else ""
        if v["kind"] == "picture":
            text = (img + '<span class="muted">the client shows this picture and no text</span>' if img
                    else f'<span class="muted">{NO_TEXT}; {why}</span>')
        elif v["kind"] == "none":
            text = '<span class="muted">no text in the client</span>'
        else:
            text = rich(app, v) + img + (f" {note}" if note else "")
        rows.append(f'<tr><td>{anchor}{e(k)}</td><td>{e(v["kind"])}</td><td>{e(v.get("table") or "-")}</td>'
                    f'<td>{text}</td></tr>')
    body = ('<p class="muted">The keywords and attributes the client explains in a popup when a skill text links to them. '
            'A picture-only keyword has a picture in the client and no text.</p><table><tr><th>Key</th><th>Kind</th>'
            f'<th>Source</th><th>Text</th></tr>{"".join(rows)}</table>')
    return layout("Glossary", body, app.banners)
