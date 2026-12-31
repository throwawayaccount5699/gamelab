"""The documents of the lore pages (webui/src/pages/Lore*.jsx) and the "Stories" section of `/hero/<id>` (`stories_facts`), read from the cache
only (`lore_docs` and `lore_plots`, written by `tools.web build --part lore`).

Why: the lore part stores the client's own English text (gamelab/web/lore.py); these pages show it. The server process
never loads lupa or the host. Rules (ours): a document holds plain data, and a text of the client is nodes of
`richtext.to_nodes`. Visitors of the hosted copy read these pages: a document holds only what its page draws, and for a
`public` app nothing of a closed page. A text whose status is not `en`, `split` or `plain` shows "not translated", never its
source. `?g=f` shows the female text where the client's text differs by gender; anything else shows male. Every link carries
the choice; the switch stands only on a page with a text that differs. Every number is counted from the stored rows.
The unlock of a hero story is the client's own rule (READ IN CODE `hu_game_common3.lua` 72983-73004, 73255-73320):
open at once when `IsDefaultUnlock`, else at the `Trust` of the `TrustReward` row whose `UnlockStoryID` is the story's
position in the hero's list (0 when no row names it).
"""
import json
import re
from urllib.parse import quote

from gamelab.web import build, hero_pages, pages, richtext
from gamelab.web.pages import hosted, public

BUILD_LORE = ".venv/bin/python -m tools.web build --part lore"
SHOWN = hero_pages.SHOWN
NOT_TRANSLATED = hero_pages.NOT_TRANSLATED  # on a hero's page
UNTRANSLATED = "not translated"  # on the lore pages


def gender(query):
    """`f` for `?g=f`, else `m`."""
    return "f" if hero_pages.first(query, "g") == "f" else "m"


def picked(t, g):
    """The English of a stored text for gender `g` (`f` only when the client's text differs)."""
    return t.get("f", t["en"]) if g == "f" else t["en"]


def rich(app, t, g, empty="-", miss=NOT_TRANSLATED):
    """The nodes (`richtext.to_nodes`) of a stored lore text {"en", "f", "status"}: the client's rich text, `miss` for one that is
    not translated, or `empty` for an empty text (an empty title is not a miss)."""
    if t and t.get("status") != "empty":
        if t["status"] not in SHOWN:  # the cache stores no text for a miss or a placeholder
            empty = miss
        elif picked(t, g):
            entries, labels = links(app)
            return _useful_links(richtext.to_nodes(picked(t, g), labels)[0], entries)
    return [{"kind": "muted", "nodes": [empty]}]


def _useful_links(nodes, entries):
    """The nodes where a link whose entry explains nothing (`hero_pages.explains`) is its text alone."""
    out = []
    for n in nodes:
        if not isinstance(n, str):
            n = {**n, "nodes": _useful_links(n["nodes"], entries)}
            if n["kind"] == "link" and not hero_pages.explains(entries[n["key"]]):
                out += n["nodes"]
                continue
        out.append(n)
    return out


def links(app):
    """({key: entry}, {key: label}) of the link keys on the lore pages: the lore part's own rows win a shared key. Read
    once per `App`; the label is the entry's English tip text (empty for a picture-only key)."""
    got = getattr(app, "lore_links_cache", None)
    if got is None:
        entries = build.load_lore_links(app.db)
        labels = {k: (v["en"] if v["status"] in SHOWN else "") for k, v in entries.items()
                  if v["kind"] != "none" and hero_pages.KEY.match(k)}
        got = app.lore_links_cache = (entries, labels)
    return got


def is_shown(t):
    return bool(t) and t.get("status") in SHOWN and bool(t.get("en"))


def differs_by_gender(texts):
    """Whether any of these stored texts is shown with other words for `?g=f` than for male."""
    return any(bool(t) and t.get("status") in SHOWN and picked(t, "f") != picked(t, "m") for t in texts)


def docs(app, kind, parent=None):
    """[(id, parent, ord, doc)] of a kind in stored order."""
    if parent is None:
        got = app.db.execute("SELECT id, parent, ord, json FROM lore_docs WHERE kind=? ORDER BY ord, id", (kind,))
    else:
        got = app.db.execute("SELECT id, parent, ord, json FROM lore_docs WHERE kind=? AND parent=? ORDER BY ord, id",
                             (kind, parent))
    return [(r[0], r[1], r[2], json.loads(r[3])) for r in got]


def built(app):
    return app.db.execute("SELECT 1 FROM lore_docs LIMIT 1").fetchone() is not None


def _text(app, t, g, empty="no text"):
    return rich(app, t, g, empty, UNTRANSLATED)


def present(t):
    """True when a stored text exists in the cache: any status but `empty`. A miss or a placeholder is present (the page
    says that it is not translated); an empty text, or a shown one with no English, is not."""
    return bool(t) and t.get("status") != "empty" and not (t.get("status") in SHOWN and not t.get("en"))


def _texts(v):
    """Every stored text {"en", "status"} inside `v`."""
    if isinstance(v, dict):
        if "en" in v and "status" in v:
            yield v
        else:
            for x in v.values():
                yield from _texts(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _texts(x)


def _toggle(path, g, stored, page=None):
    """The switch between the male and the female text for a page made of `stored`; None where no text differs."""
    if not differs_by_gender(_texts(stored)):
        return None
    return {"path": path, "shown": g, **({"page": page} if page and page > 1 else {})}


def _doc(page, title, heading, **props):
    return {"page": page, "title": title, "banners": [], "props": {"heading": heading, **{k: v for k, v in props.items() if v is not None}}}


def no_build(app, title):
    return _doc("LoreList", title, [title], note="Nothing is stored here yet.", command=None if public(app) else BUILD_LORE, sections=[])


def _count(n, one, many=None):
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def lore_doc(app, query):
    """The document of `/lore`, the front of the open side: each part that has a page, with a sentence."""
    if not built(app):
        return no_build(app, "Lore")
    g = gender(query)
    parts = [("/lore/story", "Story", "The chapters in order, and the conversations beside them."),
             ("/lore/archive", "Archive", "Texts and item stories, by zone."),
             ("/lore/cases", "Investigation log", "The cases of the log by name.")]
    entries = [{"href": f"{to}?g={g}", "name": [name], "note": note} for to, name, note in parts]
    entries.append({"href": "/glossary", "name": ["Glossary"], "note": "What the words in skill texts mean."})
    if not public(app):  # what only closed pages show is not named for visitors
        entries += [{"href": "/heroes", "name": ["Hero stories"], "note": "On the page of each hero."},
                    {"href": f"/lore/unlisted?g={g}", "name": [UNLISTED_TITLE],
                     "note": "Conversations in the game's files that the game does not show."}]
    return _doc("LoreList", "Lore", ["Lore"], texts=[["Stories and terms from the game, open to read." + (
        " The rest of this site is private and by invitation." if public(app) else "")]], sections=[{"sentences": True, "entries": entries}])


def _anchor(key):
    """The `id` of a group's row; a key may hold any character, so it is the same quoted text in the row and in the link."""
    return "group-" + quote(key, safe="")


def _zones(app):
    """[(zone name or None, [(group id, group)])] in the order of the zones' first groups."""
    by_zone = {}
    for gid, _, _, d in docs(app, "group"):
        by_zone.setdefault(d["zone"], []).append((gid, d))
    first = lambda groups: min(d["order"] if isinstance(d["order"], (int, float)) else 0 for _, d in groups)
    return [(groups[0][1].get("zone_name"), groups) for _, groups in sorted(by_zone.items(), key=lambda kv: first(kv[1]))]


def _zone(app, name, number, g):
    return _text(app, name, g) if is_shown(name) else [f"Zone {number}"]


def archive_doc(app, query):
    if not built(app):
        return no_build(app, "Archive")
    g, sections, stored = gender(query), [], []
    for number, (zone, groups) in enumerate(_zones(app), 1):
        entries = []
        for i, (gid, d) in enumerate(groups, 1):
            texts = [t for _, _, _, t in docs(app, "text", gid)]
            pages, items = sum(len(t["pages"]) for t in texts), sum(i["has_row"] for _, _, _, i in docs(app, "item", gid))
            note = [_count(len(texts), "text") + (f" on {pages} pages" if pages != len(texts) else "")] if pages else []
            note += [_count(items, "item story", "item stories")] if items else []
            entries.append({"id": _anchor(gid), "name": _text(app, d["name"], g) if is_shown(d["name"]) else [f"Group {i}"],
                            "note": ", ".join(note) or "no text", **({"href": f"/lore/archive/{quote(gid, safe='')}?g={g}"} if note else {})})
            stored.append(d)
        sections.append({"id": f"zone-{number}", "heading": _zone(app, zone, number, g), "entries": entries})
    return _doc("LoreList", "Archive", ["Archive"], back=[{"href": f"/lore?g={g}", "name": ["Lore"]}],
                toggle=_toggle("/lore/archive", g, stored), sections=sections)


def group_doc(app, key, query):
    """The page of one gallery group, or None when there is none."""
    found = next(((number, zone, i, d) for number, (zone, groups) in enumerate(_zones(app), 1)
                  for i, (gid, d) in enumerate(groups, 1) if gid == key), None)
    if found is None:
        return None
    number, zone, i, d = found
    g, stored, texts = gender(query), [d], []
    for n, (_, _, _, t) in enumerate(docs(app, "text", key), 1):
        stored.append(t)
        pages = [{"title": _text(app, p["title"], g) if present(p["title"]) else None, "text": _text(app, p["content"], g)} for p in t["pages"]]
        # the title of the first page is the name of the text
        name = (pages[0].pop("title") if pages else None) or [f"Text {n}"]
        texts.append({"name": name, "pages": [{k: v for k, v in p.items() if v} for p in pages]})
    items = [row for _, _, _, row in docs(app, "item", key)]
    stored += items
    name = _text(app, d["name"], g) if is_shown(d["name"]) else [f"Group {i}"]
    zone = _zone(app, zone, number, g)
    path = f"/lore/archive/{quote(key, safe='')}"
    return _doc("LoreGroup", f"{richtext.to_text(name)}, {richtext.to_text(zone)}", name, zone=zone,
                back=[{"href": f"/lore/archive?g={g}#{quote(_anchor(key))}", "name": ["Archive"]}], toggle=_toggle(path, g, stored), texts=texts,
                items=[_text(app, row["content"], g) if row["has_row"] else [{"kind": "muted", "nodes": ["no text"]}] for row in items])


def cases_doc(app, query):
    """The document of webui/src/pages/LoreCases.jsx."""
    title = "Investigation log"
    if not built(app):
        return no_build(app, title)
    g, stored = gender(query), [c for _, _, _, c in docs(app, "case")]
    cases = [{"name": _text(app, c["name"], g) if is_shown(c["name"]) else [f"Case {n}"], "text": _text(app, c["text"], g)}
             for n, c in enumerate(stored, 1)]
    return {"page": "LoreCases", "title": title, "banners": [], "props": {"back": [{"href": f"/lore?g={g}", "name": ["Lore"]}], "toggle": _toggle("/lore/cases", g, stored),
                                                          "cases": cases, "note": None if cases else "No case is stored."}}


def unlock_text(story):
    """The client's unlock rule for one story as a phrase."""
    if story.get("default"):
        return "open from the start"
    trust = int(story.get("trust") or 0)
    return f"opens at trust {trust}" + ("" if trust else " (no reward row names it)")


def stories_facts(app, hero_id, g, link):
    """The stories of one hero for `/hero/<id>` in the text of gender `g`: `state` is `ok`, `none` or `no-lore`. `options` is the switch between the
    male and the female text, None where the two do not differ; `link(g)` is the address of the page with the other one."""
    out = {"state": "none" if built(app) else "no-lore", "options": None, "stories": [], "command": BUILD_LORE}
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='hero' AND id=?", (str(int(hero_id)),)).fetchone()
    stories = json.loads(row[0]) if row else []
    if not stories:
        return out
    if differs_by_gender(s["story"] for s in stories):
        out["options"] = [{"label": label, "on": g == code, "href": link(None if code == "m" else code)} for code, label in (("m", "Male"), ("f", "Female"))]
    return {**out, "state": "ok", "stories": [{"unlock": unlock_text(s), "text": rich(app, s["story"], g)} for s in stories]}


# ---- the story pages (WEB-4 step 9): chapters, story parts (the client's lines), conversations (its plots) -------------------

# READ IN CODE hu_game_common2.lua 75246-75541 (the task history lists these two); the other types have no name in the client
LINE_TYPES = {1: "Main story", 2: "Branch stories"}
OTHER_TYPES = "Other parts"
ORDER_NOTE = "The lines stand in the order of their numbers. The game may play them in another order."
BRANCH_NOTE = "After a choice, each answer is followed by what it leads to."
ELSEWHERE = "This answer goes on in another conversation."
RETURNS = "This leads back to a line above."


def _chapter_name(app, cid, g):
    """The chapter's name, else "Chapter N" as counted on `/lore/story`."""
    chapters = docs(app, "chapter")
    number, c = next((n, d) for n, (i, _, _, d) in enumerate(chapters, 1) if i == cid)
    return _text(app, c["name"], g) if is_shown(c["name"]) else [f"Chapter {number}"]


def _part_name(app, lid, cid, d, g):
    """The part's name, else "Chapter N, part M" as counted in the stored order."""
    if is_shown(d["name"]):
        return _text(app, d["name"], g)
    number = [i for i, _, _, _ in docs(app, "chapter")].index(cid) + 1
    part = app.db.execute("SELECT COUNT(*) FROM lore_docs AS a, lore_docs AS b WHERE b.kind='line' AND b.id=? AND a.kind='line' "
                          "AND a.parent=b.parent AND (a.ord, a.id) <= (b.ord, b.id)", (lid,)).fetchone()[0]
    return [f"Chapter {number}, part {part}"]


def _plot(app, plot):
    row = app.db.execute("SELECT json FROM lore_plots WHERE plot=?", (plot,)).fetchone()
    return json.loads(row[0]) if row else {"lines": [], "choices": {}, "skip": None}


def _part_state(app, d):
    """`text` when a part has something to read, `miss` when nothing of it is translated, else `empty`."""
    texts = [t for s in d["steps"] for t in (s["story"], s["detail"], *(p[k] for p in s["plots"] for k in ("des", "outline")))]
    if any(map(is_shown, texts)):
        return "text"
    for p in (p for s in d["steps"] for p in s["plots"]):
        doc = _plot(app, p["id"])
        if doc["lines"] or is_shown(doc["skip"]):
            return "text"
        texts.append(doc["skip"])
    return "miss" if any(map(present, texts)) else "empty"


def _rows(app, plot, doc, g):
    """The dialogue rows of a stored plot in id order: [{"row": id, "speaker", "text", "options"}]. A choice stands at the row that
    names it; the rows of an answer's branch (the statements that are rows of this plot) are under that answer only."""
    by_n = {r["n"]: r for r in doc["lines"]}
    shown_choices = {str(r["choice"]) for r in doc["lines"] if r["choice"] and doc["choices"].get(str(r["choice"]))}
    branch = {s % 100 for c in shown_choices for o in doc["choices"][c] for s in o["statements"]
              if s // 100 == plot and s % 100 in by_n}
    done = set()

    def one(r, stack):
        """The row with the answers of the choice it names; an answer holds its branch rows (which may name choices of
        their own). `stack` guards a branch that leads back to a row above it."""
        done.add(r["n"])
        out = {"row": plot * 100 + r["n"], "text": _text(app, r["text"], g)}
        if present(r["speaker"]):
            out["speaker"] = rich(app, r["speaker"], g, miss="speaker not translated")
        options = []
        for o in (doc["choices"].get(str(r["choice"])) or []) if r["choice"] else []:
            # a statement id is a dialogue row id; only the rows of this plot are on hand
            mine = [by_n[s % 100] for s in o["statements"] if s // 100 == plot and s % 100 in by_n]
            fresh = [m for m in mine if m["n"] not in stack and m["n"] != r["n"]]
            note = ELSEWHERE if o["statements"] and not mine else RETURNS if len(fresh) < len(mine) else None
            options.append({"text": _text(app, None if o["empty"] else o["text"], g), "rows": [one(m, stack | {r["n"]}) for m in fresh],
                            **({"note": note} if note else {})})
        return {**out, "options": options} if options else out

    out = [one(r, frozenset()) for r in doc["lines"] if r["n"] not in branch]
    # a branch that no row above reaches (a loop of branches) is still shown
    return out + [one(r, frozenset()) for r in doc["lines"] if r["n"] not in done]


def _conversation(app, plot, doc, g, step=None, name=None, href=None):
    """One plot as the pages draw it: `id`, its summary (of the story step `step`), the text shown when it is skipped, its rows.
    A plot without dialogue is no conversation: it has no name and no page to go to."""
    out = {"id": plot, "summary": [_text(app, step[k], g) for k in ("des", "outline") if present(step[k])] if step else [],
           "rows": _rows(app, plot, doc, g)}
    if present(doc.get("skip")):
        out["skip"] = _text(app, doc["skip"], g)
    if out["rows"] or "skip" in out:
        out.update({k: v for k, v in (("name", name), ("href", href)) if v})
    return out


def _empty(c):
    return not c["rows"] and not c["summary"] and "skip" not in c


def _reading(conversations):
    """What has to be known to read these conversations, None for none with dialogue."""
    if not any(c["rows"] for c in conversations):
        return None
    stack, choice = [r for c in conversations for r in c["rows"]], False
    while stack and not choice:
        choice = bool(stack.pop().get("options"))
    return f"{ORDER_NOTE} {BRANCH_NOTE}" if choice else ORDER_NOTE


def story_doc(app, query):
    if not built(app):
        return no_build(app, "Story")
    g, count, entries = gender(query), {}, []
    for _, parent, _, _ in docs(app, "line"):
        count[parent] = count.get(parent, 0) + 1
    chapters = docs(app, "chapter")
    for number, (cid, _, _, c) in enumerate(chapters, 1):
        entries.append({"id": f"chapter-{cid}", "href": f"/lore/chapter/{cid}?g={g}", "note": _count(count.get(cid, 0), "part"),
                        "name": _text(app, c["name"], g) if is_shown(c["name"]) else [f"Chapter {number}"]})
    sections = [{"note": f"{_count(len(chapters), 'chapter')}, {_count(sum(count.values()), 'story part')}.", "entries": entries}]
    groups = talk_groups(app)
    if groups:
        sections.append({
            "id": "other", "heading": ["Other conversations"],
            "note": f"{_count(sum(map(len, groups.values())), 'conversation')} that no story part lists.",
            "entries": [{"id": f"talk-{ch}-{quote(kind, safe='')}", "href": f"/lore/talk/{ch}/{quote(kind, safe='')}?g={g}", "name": [_talk_name(ch, kind)],
                         "note": _count(len(ids), "conversation")}
                        for (ch, kind), ids in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] == NO_KIND, kv[0][1]))]})
    return _doc("LoreList", "Story", ["Story"], back=[{"href": f"/lore?g={g}", "name": ["Lore"]}],
                toggle=_toggle("/lore/story", g, [c["name"] for _, _, _, c in chapters]), sections=sections)


def chapter_doc(app, cid, query):
    """The page of one chapter, or None when there is none."""
    cid = str(cid)
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='chapter' AND id=?", (cid,)).fetchone()
    if row is None:
        return None
    g, c = gender(query), json.loads(row[0])
    groups, silent, stored = {}, [], [c]
    for lid, _, _, d in docs(app, "line", cid):
        stored.append(d["name"])
        state, name = _part_state(app, d), _part_name(app, lid, cid, d, g)
        if state == "text":
            groups.setdefault(LINE_TYPES.get(d["type"], OTHER_TYPES), []).append(
                {"id": f"line-{lid}", "href": f"/lore/line/{lid}?g={g}", "name": name, "note": _count(len(d["steps"]), "step")})
        else:
            silent.append({"name": name, "note": UNTRANSLATED if state == "miss" else "no text"})
    sections = [{"id": f"type-{n}", "heading": [kind], "entries": groups[kind]}
                for n, kind in enumerate((*LINE_TYPES.values(), OTHER_TYPES), 1) if kind in groups]
    name = _chapter_name(app, cid, g)
    return _doc("LoreList", richtext.to_text(name), name, back=[{"href": f"/lore/story?g={g}#chapter-{cid}", "name": ["Story"]}],
                toggle=_toggle(f"/lore/chapter/{cid}", g, stored), texts=[_text(app, c[k], g) for k in ("text", "tip") if present(c[k])],
                note=_count(len(stored) - 1, "story part") + "." if len(stored) > 1 else "No story parts.", sections=sections,
                silent=silent or None)


def _neighbours(app, lid, cid, g):
    """The parts with a text before and after this one, in the order of the chapter's page."""
    order = [r[0] for r in sorted(app.db.execute(
        "SELECT id, ord, json_extract(json, '$.type') FROM lore_docs WHERE kind='line' AND parent=?", (cid,)),
        key=lambda r: (r[2] if r[2] in LINE_TYPES else len(LINE_TYPES) + 1, r[1], r[0]))]
    at, out = order.index(lid), {}
    for key, ids in (("previous", reversed(order[:at])), ("next", order[at + 1:])):
        for other in ids:
            d = json.loads(app.db.execute("SELECT json FROM lore_docs WHERE kind='line' AND id=?", (other,)).fetchone()[0])
            if _part_state(app, d) == "text":
                out[key] = {"href": f"/lore/line/{other}?g={g}", "name": _part_name(app, other, cid, d, g)}
                break
    return out


def line_doc(app, lid, query):
    """The page of one story part (its steps, their text and conversations), or None when there is none. A step or a plot that
    holds nothing is left out."""
    lid = str(lid)
    row = app.db.execute("SELECT parent, json FROM lore_docs WHERE kind='line' AND id=?", (lid,)).fetchone()
    if row is None:
        return None
    g, cid, d = gender(query), row[0], json.loads(row[1])
    stored, steps = [d], []
    for s in d["steps"]:
        talks = []
        for p in s["plots"]:
            doc = _plot(app, p["id"])
            stored.append(doc)
            talks.append(_conversation(app, p["id"], doc, g, p, f"Conversation {p['id']}", f"/lore/plot/{p['id']}?g={g}"))
        step = {"name": f"Step {s['task']}.{s['step']}", "texts": [_text(app, s[k], g) for k in ("story", "detail") if present(s[k])],
                "conversations": [c for c in talks if not _empty(c)]}
        if step["texts"] or step["conversations"]:
            steps.append(step)
    name, chapter = _part_name(app, lid, cid, d, g), _chapter_name(app, cid, g)
    title = richtext.to_text(name) + (f", {richtext.to_text(chapter)}" if is_shown(d["name"]) else "")
    return _doc("LoreLine", title, name, back=[{"href": f"/lore/chapter/{cid}?g={g}#line-{lid}", "name": chapter}],
                toggle=_toggle(f"/lore/line/{lid}", g, stored), note=_reading([c for s in steps for c in s["conversations"]]), steps=steps,
                **_neighbours(app, lid, cid, g))


# ---- the other conversations (WEB-4 step 10): plots no step lists --------------------------------------------------

PER_PAGE = 50
NO_KIND = "-"  # the path segment of a plot whose stored kind is empty
NO_CHAPTER = 0  # a plot gets its chapter from the first story line that lists it, so a plot no step lists has none


def listed_plots(app):
    """{plot id: [line ids that list it]}, from the stored line documents. Read once for a hosted copy (WEB-15): its cache
    does not change, and it has a page per plot."""
    out = getattr(app, "listed_plots_cache", None)
    if out is not None:
        return out
    out = {}
    for lid, _, _, d in docs(app, "line"):
        for s in d["steps"]:
            for p in s["plots"]:
                if lid not in out.setdefault(p["id"], []):
                    out[p["id"]].append(lid)
    if hosted(app):
        app.listed_plots_cache = out
    return out


def talk_groups(app):
    """{(chapter, kind segment): [plot ids in id order]} of the stored plots that no step lists. A plot with no stored
    chapter is under chapter 0 ("no chapter")."""
    listed = listed_plots(app)
    out = {}
    for pid, ch, kind in app.db.execute("SELECT plot, chapter, kind FROM lore_plots ORDER BY plot"):
        if pid not in listed:
            out.setdefault((ch or NO_CHAPTER, kind or NO_KIND), []).append(pid)
    return out


# our reading of the client's own words for the kinds (ASSUMED); a kind that is not here shows its own word
KINDS = {NO_KIND: "Without a kind", "dialoguetree_story": "Dialogue trees", "env_story": "Surroundings", "gameplay_story": "Gameplay",
         "herohub_story": "Hero hub", "quest_story": "Quests", "timeline_story": "Scenes"}


def _talk_name(chapter, kind):
    return KINDS.get(kind, kind) + ("" if chapter == NO_CHAPTER else f", chapter {chapter}")


def parse_page(query):
    """The page number of `?page=N`: 1 when absent, None when it is not a whole number of 1 or more."""
    got = query.get("page")
    if not got:
        return 1
    v = got[0]
    return int(v) if re.fullmatch(r"[0-9]{1,9}", v) and int(v) >= 1 else None


def _paged(app, here, query, ids):
    """(the ids of this page, page, last, pager or None), or None for a page number that is not a whole number from 1 to the
    last page. 50 ids a page."""
    page, last = parse_page(query), max(1, -(-len(ids) // PER_PAGE))
    if page is None or page > last:
        return None
    at = lambda n: f"{here}?{f'page={n}&' if n > 1 else ''}g={gender(query)}"
    pager = {"page": page, "last": last, "jumps": [{"page": n, "href": at(n)} for n in pages.page_links(last)]}
    if page > 1:
        pager["previous"] = at(page - 1)
    if page < last:
        pager["next"] = at(page + 1)
    return ids[(page - 1) * PER_PAGE: page * PER_PAGE], page, last, pager if last > 1 else None


def _page_words(page, last):
    return f", page {page} of {last}" if last > 1 else ""


def _talk_href(chapter, kind, ids, pid, g):
    """The address of a plot on the list that holds it."""
    page = ids.index(pid) // PER_PAGE + 1
    return f"/lore/talk/{chapter}/{quote(kind, safe='')}?{f'page={page}&' if page > 1 else ''}g={g}#plot-{pid}"


def talk_doc(app, chapter, kind, query):
    """The page of the plots no step lists, for a chapter (0: none) and a kind (`-`: none), in id order. None (404) for a
    (chapter, kind) pair that holds no such plots and for a wrong page number."""
    if not built(app):
        return no_build(app, "Conversations")
    ids = talk_groups(app).get((chapter, kind))
    here = f"/lore/talk/{chapter}/{quote(kind, safe='')}"
    got = _paged(app, here, query, ids) if ids else None
    if got is None:
        return None
    mine, page, last, pager = got
    g, stored = gender(query), {pid: _plot(app, pid) for pid in mine}
    talks = [_conversation(app, pid, doc, g, None, f"Conversation {pid}", f"/lore/plot/{pid}?g={g}") for pid, doc in stored.items()]
    name = f"Conversations: {_talk_name(chapter, kind)}"
    return _doc("LoreTalk", name + _page_words(page, last), name, back=[{"href": f"/lore/story?g={g}#talk-{chapter}-{quote(quote(kind, safe=''))}", "name": ["Story"]}],
                toggle=_toggle(here, g, list(stored.values()), page), pager=pager, conversations=talks,
                notes=[f"{_count(len(ids), 'conversation')} that no story part lists.", *filter(None, [_reading(talks)])])


def plot_doc(app, pid, query):
    """The page of one stored plot, or None when it is not stored. The way back leads to the plot in each story part that lists
    it, else in its list of conversations."""
    row = app.db.execute("SELECT chapter, kind, json FROM lore_plots WHERE plot=?", (pid,)).fetchone()
    if row is None:
        return None
    g, doc, back = gender(query), json.loads(row[2]), []
    for lid in listed_plots(app).get(pid, []):
        cid, line = app.db.execute("SELECT parent, json FROM lore_docs WHERE kind='line' AND id=?", (lid,)).fetchone()
        back.append({"href": f"/lore/line/{lid}?g={g}#plot-{pid}", "name": _part_name(app, lid, cid, json.loads(line), g)})
    if not back:
        key = row[0] or NO_CHAPTER, row[1] or NO_KIND
        back = [{"href": _talk_href(*key, talk_groups(app)[key], pid, g), "name": [f"Conversations: {_talk_name(*key)}"]}]
    talk, name = _conversation(app, pid, doc, g), f"Conversation {pid}"
    return _doc("LoreTalk", name, name, back=back, toggle=_toggle(f"/lore/plot/{pid}", g, doc),
                notes=[_reading([talk]) or "This conversation has no text."] if not talk.get("skip") or talk["rows"] else [], conversations=[talk])


# ---- the dialogue outside the index (WEB-7): private pages ------------------------------------------------------------

UNLISTED_TITLE = "Not yet listed in the game"
UNLISTED_NOTE = "(not yet listed in the game)"


def unlisted_summary(app):
    """The stored `unlisted_summary` document, or None when the lore part was built without it."""
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='unlisted_summary' AND id='summary'").fetchone()
    return json.loads(row[0]) if row else None


def unlisted_ids(app):
    return [r[0] for r in app.db.execute("SELECT id FROM lore_docs WHERE kind='unlisted' ORDER BY ord, id")]


def _unlisted_details(sm):
    """How the rows outside the index are known, for the site's maker."""
    out = [f"Config file {f['stem']}: " + (f"a chapter row with the same number is of season {int(f['season'])}." if f.get("season") is not None
                                           else "no chapter row has the same number.") for f in sm.get("files", [])]
    if sm.get("pack_season") is not None:
        out.append(f"The pack's latest stage season is {int(sm['pack_season'])}. That these are of an unreleased season is ASSUMED.")
    out.append("The client reads a dialogue row only through its index, which lacks these rows.")
    if sm.get("choices_missing"):
        out.append(f"{_count(int(sm['choices_missing']), 'choice id')} that these rows name are in no config file and not in the index, so their "
                   "answers are not shown.")
    return out


def _unlisted_plot(app, pid, g, name=None):
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='unlisted' AND id=?", (str(pid),)).fetchone()
    doc = json.loads(row[0])
    out = _conversation(app, pid, doc, g, None, name, f"/lore/unlisted/{pid}?g={g}" if name else None)
    if app.db.execute("SELECT 1 FROM lore_plots WHERE plot=?", (pid,)).fetchone():
        out["other"] = f"/lore/plot/{pid}?g={g}"
    return out, doc


def unlisted_doc(app, query):
    """`/lore/unlisted?page=N`: the plots outside the index. None (404) for a wrong page number."""
    sm = unlisted_summary(app)
    if sm is None:
        return no_build(app, UNLISTED_TITLE)
    ids = [int(i) for i in unlisted_ids(app)]
    got = _paged(app, "/lore/unlisted", query, ids)
    if got is None:
        return None
    mine, page, last, pager = got
    g = gender(query)
    talks, stored = zip(*(_unlisted_plot(app, pid, g, f"Conversation {pid} {UNLISTED_NOTE}") for pid in mine)) if mine else ((), ())
    notes = [f"{_count(int(sm['rows']), 'line')} of dialogue in {_count(int(sm['plots']), 'conversation')} are in the game's files, but the game does not "
             "list them, so it cannot show them. They may be of a season that is not out yet.",
             f"{int(sm['english']):,} lines are in English, {int(sm['plain']):,} have nothing to translate, {int(sm['not_translated']):,} are not "
             "translated.", _reading(talks)] if ids else ["This version of the game has none."]
    return _doc("LoreTalk", UNLISTED_TITLE + _page_words(page, last), UNLISTED_TITLE, back=[{"href": f"/lore?g={g}", "name": ["Lore"]}],
                toggle=_toggle("/lore/unlisted", g, stored, page), pager=pager, notes=[n for n in notes if n], conversations=list(talks),
                details=_unlisted_details(sm))


def unlisted_plot_doc(app, pid, query):
    """`/lore/unlisted/<plot>`, or None when the plot is not stored as outside the index."""
    ids = [int(i) for i in unlisted_ids(app)] if unlisted_summary(app) is not None else []
    if pid not in ids:
        return None
    g = gender(query)
    talk, stored = _unlisted_plot(app, pid, g)
    page = ids.index(pid) // PER_PAGE + 1
    name = f"{UNLISTED_TITLE}: conversation {pid}"
    return _doc("LoreTalk", name, name, back=[{"href": f"/lore/unlisted?{f'page={page}&' if page > 1 else ''}g={g}#plot-{pid}", "name": [UNLISTED_TITLE]}],
                toggle=_toggle(f"/lore/unlisted/{pid}", g, stored), notes=[*filter(None, [_reading([talk])])], conversations=[talk])
