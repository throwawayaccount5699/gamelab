"""The hero pages (WEB-2 step 4), read from the cache only: `/heroes`, `/hero/<id>` and `/stats` as plain data, `/glossary` as HTML.

Why: the cache (gamelab/web/build.py, the heroes part) holds the client's own numbers and text; these pages show them
and compute nothing about battles. The server process never loads lupa or the host. `heroes_doc`, `hero_doc` and `stats_doc` escape nothing;
webui/src/pages/ draws them (Heroes.jsx, Hero.jsx, Stats.jsx).

Rules (ours, each from the plan): a stored grid point is shown as stored, never interpolated. Text has a status
(`en`, `split`, `plain`, `empty`, `miss`, `placeholder`): `miss` and `placeholder` show "not translated in the language
table" and never the stored Chinese; a hero name that is not `en` shows the codename and id. Numbers follow the
client's `GetAttrChangeDisplay` (READ IN CODE `WORK/decompiled/hu_game_common1.lua` 391367-391470): floor to the row's
`Decimal` places (none when the key has no row: `%.6g`), then the row's `DisplayRule` template `${Value}%` if it has
one, and from 100,000 on the client's short form (`board.short`), with the full number beside it. An attribute without a name in the game
stands in the details of a page; one whose key is not `[A-Za-z0-9_]+` gets no anchor.
"""
import json
import math
import re
import struct
from urllib.parse import urlencode

from gamelab.web import art, board, pages, richtext, synergy_pages
from gamelab.web.pages import hosted, public

NOT_TRANSLATED = "not translated in the game"
SHOWN = ("en", "split", "plain")
KEY = re.compile(r"^[A-Za-z0-9_]+$")
BUILD = ".venv/bin/python -m tools.web build --part heroes"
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
        return f"{value:,.6g}"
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
    return "-" if value is None or not math.isfinite(value) else f"{round(value):,}"


def plain(t):
    """The text of a stored {"en", "status"}: the English, NOT_TRANSLATED, or None for an empty one."""
    if not t or t.get("status") == "empty" or not t.get("en"):
        return None
    return t["en"] if t["status"] in SHOWN else NOT_TRANSLATED


def hero_label(doc):
    """English name when its status is en, else the codename and id; never the stored Chinese text."""
    n = doc.get("name") or {}
    if n.get("status") == "en" and n.get("en"):
        return n["en"]
    return f"{doc.get('codename') or 'hero'} (id {doc['id']})"


def release(ts):
    """The day of a stored time, None when it is none."""
    if not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return None
    d = pages._when(ts)
    return d and f"{d.day} {pages.MONTHS[d.month - 1]} {d.year}"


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


def quality_names(db):
    """{quality: the name a player sees}: qualities of one name are told apart by their number in it ("Paragon 2")."""
    names = label_names(db, "quality")
    alike = {}
    for i in sorted(names):
        alike.setdefault(names[i], []).append(i)
    return {i: f"{name} {ids.index(i) + 1}" if len(ids) > 1 else name for name, ids in alike.items() for i in ids}


def attr_label(attrs, key):
    """(header text, title) of a key: the client's English name when it has one, else the engine key."""
    r = attrs.get(key)
    if r and (r.get("tips") or {}).get("status") in SHOWN and r["tips"].get("en"):
        return r["tips"]["en"], key
    return key, "no English client name" if r is None or not r.get("has_row") else NOT_TRANSLATED


def has_name(attrs, key):
    """Whether the game has an English name for the attribute; one without stands in the details of a page."""
    return attr_label(attrs, key)[1] == key


def anchor(key):
    """The id of the attribute's row on /stats, None for a key that is no identifier."""
    return f"attr-{key}" if KEY.match(key) else None


def attr_format(attrs, key, value):
    r = attrs.get(key)
    if r is None or not r.get("has_row"):
        return fmt_attr(value, None, None)
    return fmt_attr(value, r.get("decimal") if r.get("decimal") is not None else 0, r.get("display_rule"))


def attr_number(attrs, key, value):
    """The facts of webui/src/parts/Num.jsx: the value as the game writes it, in its short form from 100,000 on, and then the full one too."""
    full = fmt_power(value) if key == "power" else attr_format(attrs, key, value)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) < 1e5:
        return {"text": full, "full": None}
    if key != "power" and not (attrs.get(key) or {}).get("has_row"):
        return {"text": full, "full": None}  # a key the game has no rule for
    short = board.short(round(value) if key == "power" else value)
    rule = attrs[key].get("display_rule") if key != "power" else None
    return {"text": rule.replace("${Value}", short) if isinstance(rule, str) and "${Value}" in rule else short, "full": full}


def order_key(attrs, key):
    r = attrs.get(key)
    o = r.get("display_order") if r else None
    return (o if isinstance(o, (int, float)) and not isinstance(o, bool) else BIG, key)


def no_build(what):
    """The document of a page whose hero rows are not in the cache."""
    return {"page": "NotBuilt", "title": what, "props": {
        "name": what, "says": "The heroes have not been read from the game yet. They appear here when that is done.", "command": BUILD}}


def address(path, params, part=""):
    """`path` with the choices of `params` that are not None; `part` is the section to land in."""
    asked = urlencode([(k, v) for k, v in params.items() if v is not None])
    return path + ("?" + asked if asked else "") + ("#" + part if part else "")


def pager(page, last, link):
    """The facts of webui/src/parts/Pager.jsx, None for a single page. `link(n)` is the address of page n."""
    if last < 2:
        return None
    return {"page": page, "last": last, "previous": link(page - 1) if page > 1 else None, "next": link(page + 1) if page < last else None,
            "jumps": [{"page": n, "href": link(n)} for n in pages.page_links(last)]}


# ---- /heroes
PER_PAGE = 50
FILTERS = (("faction", "Faction", "tag"), ("job", "Class", "job"), ("rarity", "Rarity", "rarity"))
OWNED = {"owned": "Owned", "not": "Not owned"}


def heroes_doc(app, query):
    """`/heroes`: the filters with the count each value would give beside the others, then the heroes by name, PER_PAGE a page."""
    from gamelab.web import account_pages
    heroes = load_heroes(app.db)
    if not heroes:
        return no_build("Heroes")
    known = account_pages.known(app, heroes)
    labels = {name: label_names(app.db, name) for name, _title, _key in FILTERS}

    def value(h, name):
        if name == "account":
            return "owned" if known["own"].get(h["id"], {}).get("state") == "owned" else "not"
        return h[next(key for n, _title, key in FILTERS if n == name)]
    names = [name for name, _title, _key in FILTERS] + (["account"] if known else [])
    chosen = {}
    for name in names:
        v = first(query, name) if name == "account" else to_int(first(query, name))
        if v is not None and any(value(h, name) == v for h in heroes.values()):
            chosen[name] = v  # an id no hero has is ignored

    def found(choice):
        return [h for h in heroes.values() if all(value(h, name) == v for name, v in choice.items())]

    def link(choice, page=None):
        return address("/heroes", {**{name: choice.get(name) for name in names}, "page": page if page != 1 else None})

    def options(name, values):
        out = []
        for v, label in [(None, "All"), *values]:
            choice = {k: x for k, x in chosen.items() if k != name} | ({} if v is None else {name: v})
            n = len(found(choice))
            out.append({"label": label, "on": chosen.get(name) == v, "count": str(n), "href": link(choice) if n else None})
        return out
    filters = [{"name": title, "options": options(name, [(i, labels[name].get(i, f"{title} {i}")) for i in sorted(
        {h[key] for h in heroes.values() if h[key] is not None})])} for name, title, key in FILTERS]
    of_faction = {h["tag"]: h["id"] for h in heroes.values()}  # the picture of a faction is stored by hero
    for o, v in zip(filters[0]["options"][1:], sorted(t for t in of_faction if t is not None), strict=True):
        o["icon"] = art.of(app, "faction", of_faction[v])
    if known:
        filters.append({"name": "On your account", "options": options("account", OWNED.items())})
    shown = sorted(found(chosen), key=lambda h: (hero_label(h).lower(), h["id"]))
    last = max(1, -(-len(shown) // PER_PAGE))
    page = min(max(to_int(first(query, "page")) or 1, 1), last)
    part = shown[(page - 1) * PER_PAGE:page * PER_PAGE]
    return {"page": "Heroes", "title": "Heroes" + (f", page {page}" if page > 1 else ""), "banners": [] if known else app.banners, "props": {
        "account": known and {"label": known["label"], "fresh": known["fresh"]}, "filters": filters, "count": len(shown), "of": len(heroes),
        "clear": "/heroes" if chosen else None, "pager": pager(page, last, lambda n: link(chosen, n)), "heroes": [{
            "id": h["id"], "name": hero_label(h), "face": art.of(app, "unit", h["id"]), "icon": art.of(app, "faction", h["id"]),
            "faction": labels["faction"].get(h["tag"], "-"),
            "job": labels["job"].get(h["job"], "-"),
            "own": known and {k: known["own"].get(h["id"], account_pages.NOT_OWNED)[k] for k in ("state", "text")}} for h in part]}}


# ---- /hero/<id>
DAMAGE = {"AD": "Physical", "AP": "Magic"}


def grid_point(level, ep):
    return f"Level {int(level)}" if not ep else f"Season level {int(ep)} (hero level {int(level)})"


def near(rows, level, ep):
    """The rows of a stored grid around (level, season level): up to two not above it and up to two above it."""
    at = sum((r[1], r[0]) <= (ep, min(level, LEVEL_CAP) if not ep else LEVEL_CAP) for r in rows)
    return rows[max(at - 2, 0):at + 2]


def _stats_facts(app, attrs, hero_id, q, own):
    """The stored numbers of one hero at quality `q`; None when the cache has none. An attribute without a name in the game is in the
    `unnamed` parts, which stand in the details of the page."""
    got = app.db.execute("SELECT json FROM hero_stats WHERE hero=? AND quality=?", (hero_id, q)).fetchone()
    if got is None:
        return None
    g = json.loads(got[0])
    at = {k: 4 + i for i, k in enumerate(g["keys"])}
    named = [k for k in sorted(at, key=lambda k: order_key(attrs, k)) if has_name(attrs, k)]
    base = sorted(g["base"].items(), key=lambda kv: order_key(attrs, kv[0]))

    def table(keys, rows, power=True):
        return {"head": ["Power"] * power + [attr_label(attrs, k)[0] for k in keys], "rows": [{"point": grid_point(r[0], r[1]), "cells": (
            [attr_number(attrs, "power", r[2])] if power else []) + [attr_number(attrs, k, r[at[k]]) for k in keys]} for r in rows]}

    def values(want):
        return [{"name": attr_label(attrs, k)[0], "id": anchor(k), "value": attr_number(attrs, k, v)} for k, v in base if want(k, v)]
    return {"near": table(named, near(g["rows"], own.get("level", DEFAULT_LEVEL), own.get("season_level", 0))), "all": table(named, g["rows"]),
            "fixed": values(lambda k, v: k not in at and v not in (None, 0) and has_name(attrs, k)), "first": values(lambda k, _v: has_name(attrs, k)),
            "unnamed": {"grid": table([k for k in sorted(at) if k not in named], g["rows"], power=False), "first": values(lambda k, _v: not has_name(attrs, k))}}


def hero_doc(app, hero_id, query):
    """`/hero/<id>`: my copy, then the skills, the numbers, the stories and the pairs. None when there is no such hero. What is chosen (`q`,
    `text`, `g`) is in the address, each link carries the others along and lands in its own section."""
    from gamelab.web import account_pages, lore_pages
    db = app.db
    row = db.execute("SELECT json FROM heroes WHERE id=?", (hero_id,)).fetchone()
    if row is None:
        return None
    h, attrs = json.loads(row[0]), load_attrs(db)
    top, known = int(h["max_quality"]), account_pages.known(app, load_heroes(db))
    own = account_pages.hero_facts(app, attrs, hero_id, known)
    mine = (known or {"own": {}})["own"].get(hero_id, {})
    default = mine["quality"] if 1 <= mine.get("quality", 0) <= top else top
    raw, q, asked = first(query, "q"), to_int(first(query, "q")), None
    if q is None or not 1 <= q <= top:
        asked = f"Quality {raw[:20]} is not stored. This is {quality_names(db).get(default, f'quality {default}')}." if raw else None
        q = default
    variant = "mn" if first(query, "text") == "mn" else "ep"
    chosen = {"q": None if q == default else q, "text": None if variant == "ep" else variant, "g": "f" if lore_pages.gender(query) == "f" else None}

    def link(part, **change):
        return address(f"/hero/{int(hero_id)}", {**chosen, **change}, part)
    labels = {kind: label_names(db, kind) for kind in ("faction", "job", "rarity")} | {"quality": quality_names(db)}
    name = hero_label(h)
    return {"page": "Hero", "title": name, "banners": [] if known else app.banners, "props": {
        "id": int(hero_id), "name": name, "face": art.of(app, "unit", hero_id), "title": plain(h.get("title")), "text": plain(h.get("desc")),
        "account": known and {"label": known["label"], "fresh": known["fresh"]}, "own": own,
        "facts": [[k, v] for k, v in (
            ("Faction", labels["faction"].get(h["tag"])), ("Class", labels["job"].get(h["job"])), ("Rarity", labels["rarity"].get(h["rarity"])),
            ("Damage", DAMAGE.get(h.get("damage_type"), h.get("damage_type"))), ("Range", "Melee" if h.get("melee") else "Ranged"),
            ("Released", release(h.get("enable_time"))), ("Highest quality", labels["quality"].get(top, str(top)))) if v],
        "asked": asked, "quality": {"shown": q, "name": labels["quality"].get(q), "options": [
            {"label": labels["quality"].get(i, str(i)), "on": i == q, "href": link("stats", q=None if i == default else i)} for i in range(1, top + 1)]},
        "stats": _stats_facts(app, attrs, hero_id, q, mine), "stats_command": BUILD,
        "skills": skills_facts(app, h, variant, lambda text: link("skills", text=text)), "skills_command": BUILD_SKILLS,
        "stories": lore_pages.stories_facts(app, hero_id, "f" if chosen["g"] else "m", lambda g: link("stories", g=g)),
        "pairs": synergy_pages.works_with(app, hero_id),
        "made": {"codename": h.get("codename") or "-", "units": ", ".join(str(int(x)) for x in h.get("subs") or []) or "-", "gallery": bool(h.get("gallery"))}}}


# ---- /stats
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


def _asked_level(query):
    """((level, season level) asked for or None, its words). `lv` is a hero level or `s` and a season level; an address of before has `ep` too."""
    lv, ep = first(query, "lv"), first(query, "ep")
    if lv.startswith("s"):
        lv, ep = str(LEVEL_CAP), lv[1:]
    if not lv and not ep:
        return None, ""
    words = f"Season level {ep}" + (f" at hero level {lv}" if lv != str(LEVEL_CAP) else "") if ep not in ("", "0") else f"Level {lv}"
    return (to_int(lv), to_int(ep or "0")), words[:60]


def stats_doc(app, query):
    """`/stats`: every hero at one stored level and quality, in the order of one column; then what each attribute is."""
    db = app.db
    heroes, attrs = load_heroes(db), load_attrs(db)
    if not heroes or not attrs:
        return no_build("Compare heroes")
    top, tiers = max(h["max_quality"] for h in heroes.values()), quality_names(db)
    got = db.execute("SELECT json FROM hero_stats WHERE quality=? LIMIT 1", (1,)).fetchone()
    points = [(r[0], r[1]) for r in json.loads(got[0])["rows"]] if got else []
    asked, q = [], to_int(first(query, "q"))
    if q is None or not 1 <= q <= top:
        if first(query, "q"):
            asked.append(f"Quality {first(query, 'q')[:20]} is not stored. This is {tiers.get(top, f'quality {top}')}.")
        q = top
    want, words = _asked_level(query)
    lv, ep = want if want in points else (DEFAULT_LEVEL, 0)
    if want is not None and want not in points:
        asked.append(f"{words} is not stored. This is level {DEFAULT_LEVEL}.")
    grids = {hid: json.loads(j) for hid, j in db.execute("SELECT hero, json FROM hero_stats WHERE quality=?", (q,))}
    cols = sorted({k for g in grids.values() for k in g["keys"]}, key=lambda k: order_key(attrs, k))
    sort = first(query, "sort")
    sort = sort if sort in cols else "power"
    desc = first(query, "desc") != "0"
    values = {(i, k): point_value(grids[i], k, lv, ep) for i in grids for k in ("power", *cols)}
    have = [i for i in sorted(heroes) if values.get((i, sort)) is not None]
    ids = sorted(have, key=lambda i: (-values[i, sort] if desc else values[i, sort], i)) + [i for i in sorted(heroes) if i not in have]
    level = f"s{ep}" if ep else str(lv)

    def head(key, label):
        turned = "0" if sort == key and desc else None
        return {"label": label, "order": ("descending" if desc else "ascending") if sort == key else None, "href": address("/stats", {
            "q": None if q == top else q, "lv": None if level == str(DEFAULT_LEVEL) else level, "sort": None if key == "power" else key, "desc": turned})}

    def table(keys):
        return {"head": [head(k, "Power" if k == "power" else attr_label(attrs, k)[0]) for k in keys], "rows": [{
            "id": i, "name": hero_label(heroes[i]), "face": art.of(app, "unit", i), "cells": [attr_number(attrs, k, values.get((i, k))) for k in keys]} for i in ids] if keys else []}
    named = [k for k in cols if has_name(attrs, k)]
    known = sorted(attrs, key=lambda k: order_key(attrs, k))
    point = grid_point(lv, ep)
    return {"page": "Stats", "title": "Compare heroes", "props": {
        "point": f"{tiers.get(q, f'Quality {q}')}, {point[0].lower()}{point[1:]}", "asked": asked, "quality": str(q), "level": level, "sort": sort, "desc": desc,
        "choose": None if hosted(app) else {  # WEB-15: a copy holds the default level only
            "qualities": [{"value": str(i), "label": tiers.get(i, str(i))} for i in range(top, 0, -1)],
            "levels": [{"value": str(a), "label": str(a)} for a, b in points if not b], "seasons": [{"value": f"s{b}", "label": str(b)} for _a, b in points if b]},
        "heroes": table(["power", *named]), "unnamed": table([k for k in cols if k not in named]),
        "attributes": [{"id": anchor(k), "name": attrs[k]["tips"]["en"], "group": plain(attrs[k].get("label")), "text": plain(attrs[k].get("description"))}
                       for k in known if has_name(attrs, k)],
        "keys": [{"id": None if has_name(attrs, k) else anchor(k), "key": k, "name": "no client name" if not attrs[k].get("has_row") else
                  plain(attrs[k].get("tips")) or "no client name", "shown": "yes" if attrs[k].get("is_display") else "no" if attrs[k].get("has_row") else "-",
                  "decimals": "-" if attrs[k].get("decimal") is None else str(attrs[k]["decimal"]), "rule": str(attrs[k].get("display_rule") or "-")} for k in known]}}


# ---- skills and the glossary (step 8) ------------------------------------------------------------------------
SLOT_NAMES = {4: "mastery", 5: "exclusive weapon", 6: "awakening", 7: "season"}  # ed.HeroConfig, hu_game_common1.lua 392209
BUILD_SKILLS = ".venv/bin/python -m tools.web build --part skills"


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


def nodes(app, t):
    """The nodes (`richtext.to_nodes`) of a stored skill text {"en", "status"}, or the not-translated note; None for an empty one."""
    if not t or t.get("status") == "empty" or not t.get("en"):
        return None
    if t["status"] not in SHOWN:
        return [{"kind": "muted", "nodes": [NOT_TRANSLATED]}]
    return richtext.to_nodes(t["en"], load_glossary(app)[1])[0]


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
    return ", ".join(out) or None


def _slot(slot):
    if not isinstance(slot, (int, float)):
        return "no slot"
    return f"Slot {int(slot)}" + (f" ({SLOT_NAMES[int(slot)]})" if int(slot) in SLOT_NAMES else "")


def skill_groups(app, rows, field):
    """The rows by display slot, in a slot by skill level then id; `field` names the text (`ep`, `mn`, `text`). A name that all rows of a slot
    share is the group's `name`, else each row has its own."""
    groups = {}
    for r in rows:
        groups.setdefault(r.get("DisplaySlot"), []).append(r)
    out = []
    for slot in sorted(groups, key=lambda x: (x is None, x if isinstance(x, (int, float)) else 0)):
        found = sorted(groups[slot], key=lambda r: (r.get("SkillLevel") or 0, r.get("SkillID") or 0))
        names = [plain(r.get("name")) for r in found]
        one = len(set(names)) == 1
        out.append({"name": names[0] if one else None, "slot": _slot(slot), "rows": [{
            "level": str(r.get("SkillLevel", "-")), "unlock": unlock_text(r), "name": None if one else n, "text": nodes(app, r.get(field))}
            for r, n in zip(found, names)]})
    return out


def skills_facts(app, h, variant, link):
    """The skills of one hero: a group for each display slot in the texts of `variant` (`ep`: as in the season, `mn`: outside it), then those
    of each season. `link(text)` is the address of this page with the other texts. None when the cache has no skills of it."""
    row = app.db.execute("SELECT json FROM hero_skills WHERE hero=?", (h["id"],)).fetchone()
    if row is None:
        return None
    doc, seasons = json.loads(row[0]), pages.seasons(app) or {}

    def title(key):
        s = seasons.get(key) or {}
        return s.get("title") or s.get("name") or f"season {key}"
    return {"shown": variant, "options": [{"label": label, "on": v == variant, "href": link(None if v == "ep" else v)} for v, label in (
                ("ep", "In the season"), ("mn", "Outside the season"))],
            "groups": skill_groups(app, doc["skills"], variant),
            "seasons": [{"name": title(k), "groups": skill_groups(app, doc["season"][k], "text")} for k in sorted(doc["season"], key=lambda k: (len(k), k))]}


def explains(entry):
    """Whether a glossary entry says more than a title: it has a picture, or a text of more than three words. A link on the lore
    pages to one that does not is plain text."""
    return bool(entry.get("pic")) or entry["status"] in SHOWN and len(richtext.to_text(richtext.to_nodes(entry["en"], {})[0]).split()) > 3


def picture(app, key, entry):
    """{"width", "height"} of the picture of glossary entry `key` (from the PNG header), or None when the entry has no picture path
    or the file is not served (WEB-6, `server.pic_file`)."""
    from gamelab.web import server
    f = server.pic_file(app, key) if entry.get("pic") else None
    if f is None:
        return None
    with open(f, "rb") as fh:
        w, h = struct.unpack(">II", fh.read(24)[16:24])
    return {"width": w, "height": h}


def glossary_doc(app):
    """The document of webui/src/pages/Glossary.jsx. Visitors read this page: an entry's key is in it only as the address of the
    entry, never as its name, and its kind and source are not in it. `word` is the word that skill texts link to the entry with;
    the skills build stores it in the entry's own row, because an open page may read no hero table."""
    entries, labels = load_glossary(app)
    if not entries:
        return {"page": "Glossary", "title": "Glossary", "props": {
            "note": "Nothing is stored here yet.", "command": None if public(app) else BUILD_SKILLS, "words": [], "nameless": []}}
    words, nameless = [], []
    for k in sorted(entries):
        v, out = entries[k], {}
        if KEY.match(k):
            out["key"] = k
        if v["status"] in SHOWN and v["en"]:
            out["text"] = richtext.to_nodes(v["en"], labels)[0]
        if v.get("pic") and "key" in out:
            pic = picture(app, k, v)
            out.update({"picture": pic} if pic else {"missing": True})
        if not out.keys() - {"key"}:  # neither text nor picture
            continue
        word = v.get("word")
        if word:
            words.append({**out, "word": word[0].upper() + word[1:]})
        else:
            nameless.append(out)
    words.sort(key=lambda w: (w["word"].casefold(), w.get("key", "")))
    return {"page": "Glossary", "title": "Glossary", "banners": [], "props": {"words": words, "nameless": nameless}}
