"""The search index of the local site (WEB-5 step 2): the site's English text as documents in the `search` FTS5 table.

Why: the site holds about 14,000 pages of the client's English text and no way to find a word in them. Every text is made
by the helpers the pages use (`richtext.to_nodes` through `hero_pages.nodes` and `lore_pages.rich`,
the documents of the guide and synergy pages) and then taken as plain text, so what is indexed is what the page shows; a text
the page hides (a miss, a placeholder, an empty text) is not indexed, and a stored text is never read from the table
without the page's own rule for it. The `account` table is never read here.

One document is `(kind, url, title, body)`; `url` is the page (with `#anchor`) that holds the text. A text that differs
by gender (`?g=f`) or by season state (`?text=mn`) goes into a second document at the variant URL, holding only the texts
that differ, so no text is in two documents. The index depends on no pack or engine (it reads only `site.db`), so no
staleness gate applies: every build ends by replacing the whole table in one transaction (`build_index`).

Rules: control characters are removed and whitespace collapsed; a document with a CJK character (`gamelab.names.CJK`, the one the site's check uses) in its title or body
refuses the whole build (the rows already in the table stay). A document needs a body, except a hero (its name is on its
page). The chapter's own name is only in its document's title: the chapter page does not show it (READ IN CODE
`lore_pages.chapter_page`), the story table does.

Pure: no lupa, no engine, no files but `site.db`.
"""
import datetime
import html
import json
import re
import sqlite3
from types import SimpleNamespace

from gamelab.names import CJK
from gamelab.web import hero_pages, lore_pages, pages, richtext, store, synergy_pages

KINDS = ("hero", "skill", "glossary", "stat", "guide", "chapter", "line", "story", "archive", "dialogue", "unlisted", "stage")
SEARCH_VERSION = 3
UNLISTED_SUFFIX = " " + lore_pages.UNLISTED_NOTE
SOURCE_TABLES = ("stages", "enemies", "names", "heroes", "hero_stats", "attrs", "hero_skills", "glossary", "synergy",
                 "lore_docs", "lore_plots")
SHOWN = hero_pages.SHOWN
_CONTROL = re.compile("[\x00-\x08\x0e-\x1f\x7f-\x9f\xad]")
_BREAK = re.compile(r"<br\s*/?>|</(?:p|div|h[1-6]|li|tr|td|th|ul|ol|table|details|summary|pre)>", re.I)
_TAG = re.compile(r"<[^>]*>")


class SearchError(Exception):
    """The index was not replaced: the message says why. `cjk` is the number of documents that hold a CJK character."""

    def __init__(self, message, cjk=0):
        super().__init__(message)
        self.cjk = cjk


def clean(text):
    """Plain `text` without control characters and soft hyphens and with its whitespace collapsed to single spaces."""
    return " ".join(_CONTROL.sub("", text or "").split())


def from_html(markup):
    """The text of a piece of the site's own HTML (block ends and line breaks are word breaks; entities are decoded)."""
    return clean(html.unescape(_TAG.sub("", _BREAK.sub(" ", markup or ""))))


def shown(t):
    """True when a stored text {"en", "status"} is shown by the pages: English, split or plain, and not empty."""
    return bool(t) and t.get("status") in SHOWN and bool(t.get("en"))


def _hero_text(t):
    return clean(t["en"]) if shown(t) else None


def _rich(app, t):
    return clean(richtext.to_text(hero_pages.nodes(app, t))) if shown(t) else None


def _lore(app, t):
    """(male, female) plain texts of a stored lore text, or None when the pages show none."""
    if not lore_pages.is_shown(t):
        return None
    m = clean(richtext.to_text(lore_pages.rich(app, t, "m")))
    f = clean(richtext.to_text(lore_pages.rich(app, t, "f"))) if lore_pages.picked(t, "f") else m
    return m, f


def _emit(kind, url, title, units, variant=None, allow_empty=False):
    """The default document of `units` [(default, other)] and, when some `other` text differs from its default and `variant`
    (a query like `g=f`) is given, a second document at the variant URL with only the differing texts. A text is in a body
    once."""
    first, second = [], []
    seen, seen2 = set(), set()
    for m, o in units:
        if m and m not in seen:
            seen.add(m)
            first.append(m)
        if variant and o and o != m and o not in seen2:
            seen2.add(o)
            second.append(o)
    title = clean(title)
    if first or allow_empty:
        yield kind, url, title, "\n".join(first)
    if second:
        page, mark, part = url.partition("#")
        yield kind, page + ("&" if "?" in page else "?") + variant + mark + part, title, "\n".join(second)


def _lore_pair(app, t):
    got = _lore(app, t)
    return got if got else (None, None)


# ---- the kinds ------------------------------------------------------------------------------------------------------

def _hero_docs(app, heroes):
    for hid, h in heroes.items():
        units = [(x, None) for x in (_hero_text(h.get("title")), _hero_text(h.get("desc"))) if x]
        yield from _emit("hero", f"/hero/{int(hid)}", hero_pages.hero_label(h), units, allow_empty=True)


def _skills(app, heroes):
    for hid, j in app.db.execute("SELECT hero, json FROM hero_skills ORDER BY hero"):
        h = heroes.get(hid)
        if h is None:  # the page of a hero not in `heroes` is a 404
            continue
        doc = json.loads(j)
        units = []
        for r in doc["skills"]:
            if shown(r.get("name")):
                units.append((_hero_text(r["name"]), None))
            units.append((_rich(app, r.get("ep")), _rich(app, r.get("mn"))))
        for key in sorted(doc["season"], key=lambda k: (len(k), k)):
            for r in doc["season"][key]:
                units.append((_hero_text(r.get("name")), None))
                units.append((_rich(app, r.get("text")), None))
        yield from _emit("skill", f"/hero/{int(hid)}#skills", f"{hero_pages.hero_label(h)} (skills)", units, "text=mn")


def _glossary(app):
    entries = hero_pages.load_glossary(app)[0]
    for k in sorted(entries):
        v = entries[k]
        if v.get("kind") in ("picture", "none"):
            continue
        text = _rich(app, v)
        if text:
            url = f"/glossary#k-{k}" if hero_pages.KEY.match(k) else "/glossary"
            yield "glossary", url, clean(v.get("word") or "A word without a name in the game"), text


def _stats(app):
    attrs = hero_pages.load_attrs(app.db)
    for k in sorted(attrs):
        r = attrs[k]
        if not r.get("has_row") or not shown(r.get("tips")):
            continue
        units = [(x, None) for x in (_hero_text(r["tips"]), _hero_text(r.get("description"))) if x]
        url = f"/stats#attr-{k}" if hero_pages.KEY.match(k) else "/stats"
        yield from _emit("stat", url, r["tips"]["en"], units)


def _guide(app):
    pools, _ = synergy_pages.load(app)
    if not pools:
        return
    guide, syn = (doc(app, {})["props"] for doc in (synergy_pages.guide_doc, synergy_pages.synergy_doc))  # undrawn: no Node here

    def names(heroes, join):
        return join.join(h["name"] for h in heroes)
    for s in guide["sections"]:
        units = [s["finding"], *s["says"]]
        for x in s["lists"]:
            units += [x["title"], *(f"{names(r['heroes'], r['join'])}: {r['text']}" for r in x["rows"])]
        yield from _emit("guide", f"/guide#{s['id']}", s["title"], [(clean(u), None) for u in units])
    units = [syn["says"], syn["chance"], *(names(r["heroes"], " and ") for r in syn["together"] + syn["apart"]),
             *(h["hero"]["name"] for h in syn["heroes"]), *(names(r["heroes"], ", ") for r in syn["teams"]["rows"]), *syn["details"]]
    yield from _emit("guide", "/synergy", "Hero synergy", [(clean(u), None) for u in units])


def _lore_built(app):
    return lore_pages.built(app)


def _label(app, t, word, ident):
    """Plain title of a lore name: its English when shown, else `<word> <id>` (as `lore_pages.label` shows it)."""
    got = _lore(app, t)
    return got[0] if got else f"{word} {ident}"


def _chapters(app):
    for cid, _, _, c in lore_pages.docs(app, "chapter"):
        units = [_lore_pair(app, c.get(k)) for k in ("text", "tip")]
        yield from _emit("chapter", f"/lore/chapter/{cid}", _label(app, c.get("name"), "chapter", cid), units, "g=f",
                         allow_empty=_lore(app, c.get("name")) is not None)  # a shown name is findable without a body


def _lines(app):
    for lid, _, _, d in lore_pages.docs(app, "line"):
        units = []
        for s in d["steps"]:
            units += [_lore_pair(app, s.get(k)) for k in ("story", "detail")]
            for p in s["plots"]:
                units += [_lore_pair(app, p.get(k)) for k in ("des", "outline")]
        yield from _emit("line", f"/lore/line/{lid}", _label(app, d["name"], "line", lid), units, "g=f",
                         allow_empty=_lore(app, d["name"]) is not None and lore_pages._part_state(app, d) == "text")  # a part with nothing to read has no link on the site


def _stories(app, heroes):
    for hid, _, _, stories in lore_pages.docs(app, "hero"):
        h = heroes.get(int(hid))
        if h is None or not stories:
            continue
        units = [_lore_pair(app, s.get("story")) for s in stories]
        yield from _emit("story", f"/hero/{int(hid)}#stories", f"{hero_pages.hero_label(h)} (stories)", units, "g=f")


def _archive(app):
    from urllib.parse import quote
    for gid, _, _, g in lore_pages.docs(app, "group"):
        name = _label(app, g["name"], "archive", gid)
        url = f"/lore/archive/{quote(gid, safe='')}"
        for n, (_, _, _, t) in enumerate(lore_pages.docs(app, "text", gid), 1):  # `n` as in the page's own ids
            units = []
            for p in t["pages"]:
                units += [_lore_pair(app, p.get("title")), _lore_pair(app, p.get("content"))]
            yield from _emit("archive", f"{url}#text-{n}", f"{name}: {_label(app, t['pages'][0]['title'] if t['pages'] else None, 'text', n)}", units, "g=f")
        for n, (_, _, _, i) in enumerate(lore_pages.docs(app, "item", gid), 1):
            if i["has_row"]:
                yield from _emit("archive", f"{url}#items", f"{name}: item {n}", [_lore_pair(app, i.get("content"))], "g=f")
    zones, seen = [], set()
    for gid, _, _, g in lore_pages.docs(app, "group"):  # the headings of `/lore/archive`: the first group's zone name of each zone
        if g["zone"] not in seen:
            seen.add(g["zone"])
            zones.append(_lore_pair(app, g.get("zone_name")))
    yield from _emit("archive", "/lore/archive", "Archive zones", zones, "g=f")
    for n, (_, _, _, c) in enumerate(lore_pages.docs(app, "case"), 1):
        units = [_lore_pair(app, c.get(k)) for k in ("name", "text")]
        yield from _emit("archive", f"/lore/cases#case-{n}", _label(app, c.get("name"), "Case", n), units, "g=f")


def plot_units(app, doc):
    """[(male, female)] of the dialogue rows of a stored plot document that the page shows, then the options of the choices
    its rows name, then the skip text; a row is "Speaker: text"."""
    units = []
    for r in doc["lines"]:
        text = _lore(app, r["text"])
        if text is None:
            continue
        sp = _lore(app, r["speaker"]) if r.get("speaker") else None
        units.append((f"{sp[0]}: {text[0]}" if sp else text[0], f"{sp[1]}: {text[1]}" if sp else text[1]))
    for r in doc["lines"]:
        options = doc["choices"].get(str(r["choice"])) if r.get("choice") else None
        for o in options or []:
            if not o.get("empty"):
                units.append(_lore_pair(app, o["text"]))
    units.append(_lore_pair(app, doc.get("skip")))
    return units


def _has_row(app, doc):
    return any(_lore(app, r["text"]) for r in doc["lines"])


def _dialogue(app):
    for pid, j in app.db.execute("SELECT plot, json FROM lore_plots ORDER BY plot"):
        doc = json.loads(j)
        if _has_row(app, doc):
            yield from _emit("dialogue", f"/lore/plot/{int(pid)}", f"Conversation {int(pid)}", plot_units(app, doc), "g=f")


def _unlisted(app):
    if lore_pages.unlisted_summary(app) is None:
        return
    for pid in lore_pages.unlisted_ids(app):
        row = app.db.execute("SELECT json FROM lore_docs WHERE kind='unlisted' AND id=?", (pid,)).fetchone()
        doc = json.loads(row[0])
        if _has_row(app, doc):
            yield from _emit("unlisted", f"/lore/unlisted/{int(pid)}", f"Conversation {int(pid)}{UNLISTED_SUFFIX}",
                             plot_units(app, doc), "g=f")


def _stages(app):
    zones = pages.zone_groups(app) or {}
    names = {r[0]: (r[1], r[2], r[3]) for r in app.db.execute("SELECT id, name, status, codename FROM names WHERE kind='unit'")}
    lines = {}
    for stage, season, line, number, kind, side, tag, chapter in app.db.execute(
            "SELECT stage, season, line, number, kind, side, side_tag, chapter FROM stages ORDER BY line, number, stage"):
        label = pages.line_label(kind, side, tag)
        z = (zones.get(str(int(chapter))) or {}).get("name") if chapter is not None else None
        got = app.db.execute("SELECT json FROM enemies WHERE stage=?", (stage,)).fetchone()
        tids = sorted({u["tid"] for u in json.loads(got[0])["units"]}) if got else []
        body = [label] + ([f"stage {int(number)}"] if number is not None else []) \
            + [pages.unit_label(names, t) for t in tids] + ([z] if z else [])
        yield "stage", f"/stage/{int(stage)}", f"Stage {int(stage)}", "\n".join(clean(b) for b in body)
        d = lines.setdefault(line, [label, []])
        if z and z not in d[1]:
            d[1].append(z)
    for line, (label, zs) in sorted(lines.items()):
        yield "stage", f"/line/{int(line)}", f"Line {int(line)}", "\n".join(clean(b) for b in [label] + zs)


def docs(app):
    """Every `(kind, url, title, body)` of the cache behind `app` (an object with `db`, `banners` and `site`), in a fixed
    order: the kinds of `KINDS`, each in the order of its table. Nothing is written."""
    heroes = hero_pages.load_heroes(app.db)
    yield from _hero_docs(app, heroes)
    yield from _skills(app, heroes)
    yield from _glossary(app)
    yield from _stats(app)
    yield from _guide(app)
    if _lore_built(app):
        yield from _chapters(app)
        yield from _lines(app)
        yield from _stories(app, heroes)
        yield from _archive(app)
        yield from _dialogue(app)
        yield from _unlisted(app)
    yield from _stages(app)


def source(db):
    """The JSON that says what the index was made from: the row counts of the source tables, the cache's `built_at` and its
    `synergy_store`. The check compares it with the cache now."""
    meta = store.get_meta(db)
    counts = {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in SOURCE_TABLES}
    return json.dumps({"rows": counts, "built_at": meta.get("built_at"), "synergy_store": meta.get("synergy_store")},
                      sort_keys=True)


def build_index(db, now=None):
    """Make every document first, then replace the `search` table and its three meta keys in one transaction; returns
    `{kind: documents}` for every kind. A failure while making a document leaves the old index; a document with a CJK
    character in its title or body raises `SearchError` (`cjk` is how many) and leaves it too."""
    app = SimpleNamespace(db=db, banners=[], site=None)
    rows = list(docs(app))
    bad = [r for r in rows if CJK.search(r[2]) or CJK.search(r[3])]
    if bad:
        raise SearchError(f"{len(bad)} of {len(rows)} search documents hold a CJK character (first: {bad[0][0]} {bad[0][1]}); "
                          "the index was not replaced", cjk=len(bad))
    counts = dict.fromkeys(KINDS, 0)
    for r in rows:
        counts[r[0]] += 1
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db:
        db.execute("DELETE FROM search")
        db.executemany("INSERT INTO search (kind, url, title, body) VALUES (?, ?, ?, ?)", rows)
        store.set_meta(db, search_version=SEARCH_VERSION, search_source=source(db), search_built_at=stamp)
    return counts


# ---- the query (WEB-5 step 3) ---------------------------------------------------------------------------------------

MAX_QUERY, MAX_TERMS, PER_PAGE = 200, 8, 50
MARK_OPEN, MARK_CLOSE = "\x02", "\x03"  # the snippet markers; no indexed text holds them (`clean` removes control characters)


def parse_query(q):
    """`(match, terms, notes)` of a user's text: its first 200 characters split on whitespace, terms with no letter or digit
    dropped, a term repeated (in any case) dropped, the first 8 kept. Each term becomes a quoted word prefix (`"term"*`, a `"`
    doubled; an exact phrase, with no `*`, when the term holds punctuation inside) and the terms are joined by
    spaces, so all are required and no user character is ever FTS5 syntax. `match` is "" when no term is left."""
    notes = []
    q = clean(q)  # control characters (a NUL breaks the match, the snippet markers must not be typed) go
    if len(q) > MAX_QUERY:
        notes.append(f"only the first {MAX_QUERY} characters of the query were used")
        q = q[:MAX_QUERY]
    terms, seen = [], set()
    for t in q.split():
        if any(c.isalnum() for c in t) and t.casefold() not in seen:  # a repeated word adds nothing and costs a join each
            seen.add(t.casefold())
            terms.append(t)
    if len(terms) > MAX_TERMS:
        notes.append(f"only the first {MAX_TERMS} words of the query were used")
        terms = terms[:MAX_TERMS]
    return " ".join(_match_term(t) for t in terms), terms, notes


def _match_term(term):
    """`"term"*` (a word prefix) for a word, and the exact phrase `"term"` when it holds punctuation between letters or digits
    (`valen's` is the tokens `valen s`, which must not match `Valen: Safe` as a prefix would)."""
    core = term.strip("".join(c for c in set(term) if not c.isalnum()))
    star = "*" if all(c.isalnum() for c in core) else ""
    return '"%s"%s' % (term.replace('"', '""'), star)


def stale_why(db):
    """None when the index was made by this code from the cache as it is; `"version"` when the stored `search_version` is not
    `SEARCH_VERSION`; `"source"` when the stored `search_source` is not what the cache's tables say now."""
    meta = store.get_meta(db)
    if meta.get("search_version") != str(SEARCH_VERSION):
        return "version"
    return None if meta.get("search_source") == source(db) else "source"


def built(db):
    """True when the cache has a search table and a stored index version (`build_index` ran at least once)."""
    try:
        has = db.execute("SELECT 1 FROM sqlite_master WHERE name='search'").fetchone()
        return bool(has) and "search_version" in store.get_meta(db)
    except Exception:  # sqlite3.Error: a file that is not ours
        return False


def find(db, q, kind=None, page=1, per=PER_PAGE):
    """Search the index. Returns a dict: `state` (`ok`, `empty` for a query with no searchable word, `not_built`, `error`),
    `terms`, `notes`, `counts` {kind: documents} for every kind with a hit, `total` (of `kind`, or all), `rows`
    [(kind, url, title, snippet)] of the page (`per` a page, best first: `bm25` with the title weighted 8 to 1, then rowid),
    and `message` for `error`. An unknown `kind` means all kinds. The snippet marks hits with `MARK_OPEN` and `MARK_CLOSE`
    and is the title when the document has no body. Never raises for a `sqlite3.Error`."""
    match, terms, notes = parse_query(q)
    out = {"state": "ok", "terms": terms, "notes": notes, "counts": {}, "total": 0, "rows": [], "message": ""}
    if not built(db):
        out["state"] = "not_built"
        return out
    if not match:
        out["state"] = "empty"
        return out
    kind = kind if kind in KINDS else None
    try:
        counts = dict(db.execute("SELECT kind, COUNT(*) FROM search WHERE search MATCH ? GROUP BY kind", (match,)))
        out["counts"] = {k: counts[k] for k in KINDS if k in counts}
        out["total"] = counts.get(kind, 0) if kind else sum(counts.values())
        where, args = ("AND kind=?", (kind,)) if kind else ("", ())
        got = db.execute(
            "SELECT kind, url, title, snippet(search, 3, char(2), char(3), ' ... ', 16) FROM search "
            f"WHERE search MATCH ? {where} ORDER BY bm25(search, 0, 0, 8.0, 1.0), rowid LIMIT ? OFFSET ?",
            (match, *args, max(1, int(per)), (max(1, int(page)) - 1) * max(1, int(per))))
        out["rows"] = [(k, u, t, s or t) for k, u, t, s in got]
    except sqlite3.Error as e:
        out.update(state="error", message=f"{type(e).__name__}: {e}", counts={}, total=0, rows=[])
    return out


def find_top(db, q, per=5):
    """`find` for all kinds at once with the best `per` rows of each kind in `groups` {kind: rows}, ranked in one pass
    (a window over the kinds) instead of one ranked query for each kind: a query that matches 30,000 documents is ranked
    once. `rows` is empty; the other keys are as in `find`."""
    out = find(db, q, per=1)
    out.update(rows=[], groups={})
    if out["state"] != "ok" or not out["total"]:
        return out
    match = parse_query(q)[0]
    try:
        ranked = db.execute(
            "SELECT rowid, kind, rn FROM (SELECT rowid, kind, row_number() OVER (PARTITION BY kind ORDER BY "
            "bm25(search, 0, 0, 8.0, 1.0), rowid) AS rn FROM search WHERE search MATCH ?) WHERE rn <= ?", (match, int(per))).fetchall()
        order = {r[0]: (KINDS.index(r[1]), r[2]) for r in ranked}
        got = []
        for rid in order:  # one seek for each of the few rows: a `rowid IN (...)` list scans every match
            got += db.execute("SELECT rowid, kind, url, title, snippet(search, 3, char(2), char(3), ' ... ', 16) FROM search "
                              "WHERE search MATCH ? AND rowid = ?", (match, rid)).fetchall()
        for rid, k, u, t, sn in sorted(got, key=lambda r: order[r[0]]):
            out["groups"].setdefault(k, []).append((k, u, t, sn or t))
    except sqlite3.Error as e:
        out.update(state="error", message=f"{type(e).__name__}: {e}", counts={}, total=0, groups={})
    return out
