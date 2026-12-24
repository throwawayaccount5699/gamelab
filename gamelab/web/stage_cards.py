"""The design A card of one saved stage team, from the cache files (WEB-13 part 2).

Why: the stage page shows the formation as the share picture of `tools.share_card`. A share file on disk is named by rank,
wins and hero order, so it cannot be shown to be today's team; the card is built again from what the server holds and the
picture is named by its content. `tools.redraw_cards.picture` is the one rule (it drew the share pictures); this module only
hands it the cache's rows and two files the build writes beside `site.db`: `card_tables.json` (with `pets_rule`) and
`card_templates.json`, so a server request loads no lupa, host or protobuf.

The web layer changes the card in four places: the title is the page's heading, there is no result line (it prints a line id,
and a new win count would redraw the picture), a unit with no English name is `an unnamed unit`, and levels are the board's
when the caller gives them.
"""
import json
import re
from collections import Counter

from gamelab.names import CJK
from gamelab.web import levels, mode_cards
from gamelab.web.mode_cards import CardUnavailable

TEMPLATES_VERSION = 1
BUILD = "run .venv/bin/python -m tools.web build --part stages"


def templates(app):
    """The `templates` dict of `card_templates.json` beside the card tables, read again when the file changes; None when the
    file is missing, unreadable or of another version."""
    try:
        path = mode_cards.tables_path(app).with_name("card_templates.json")
        stamp = (str(path), path.stat().st_mtime_ns)
        got = getattr(app, "card_templates", None)
        if got is None or got[0] != stamp:
            doc = json.loads(path.read_text(encoding="utf-8"))
            ok = doc["version"] == TEMPLATES_VERSION and isinstance(doc["templates"], dict)
            got = app.card_templates = (stamp, doc["templates"] if ok else None)
        return got[1]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def card_for(app, stage, cand, match, title, levels=None):
    """(card, info) for one saved team (`cand` of `Site.stage`, `match` of `Site.match`); `levels` {hero tid: level or None}
    replaces those heroes' levels. `info` is `redraw_cards.picture`'s plus `artifact`. Raises only `CardUnavailable`."""
    try:
        return _card(app, stage, cand, match, title, levels)
    except CardUnavailable:
        raise
    except Exception as ex:  # noqa: BLE001 - a page never breaks for its picture
        raise CardUnavailable(type(ex).__name__) from None


def shown(app, stage, cand, match, title, levels, ident, wait):
    """The picture of one saved team for its page: {"state": `ready`, `drawing` or `none`, "url", "why" (for `none`),
    "info" (of `card_for`, None when the card was not built)}. Never raises."""
    info = None
    try:
        if app.art_root is None:
            raise CardUnavailable("there is no art folder")
        card, info = card_for(app, stage, cand, match, title, levels)
        state, url = mode_cards.stage_picture(app, card, ident, wait)
    except CardUnavailable as ex:
        state, url = "failed", str(ex)
    except Exception as ex:  # noqa: BLE001 - a page never breaks for its picture
        state, url = "failed", type(ex).__name__
    if state == "failed":
        return {"state": "none", "url": None, "why": url, "info": info}
    return {"state": state, "url": url, "why": None, "info": info}


def _card(app, stage, cand, match, title, own_levels):
    from gamelab.web import pages  # it imports this module
    from tools import redraw_cards
    tables = mode_cards._maker(app).tables(mode_cards.tables_path(app), app.art_root)
    squares = {str(k): tuple(v) for k, v in app.squares.items()} if app.squares else None
    if not squares:
        raise CardUnavailable("this cache has no squares row")
    lv = levels.load(app.db)
    if lv is None:
        raise CardUnavailable("the cache has no login list")
    row = app.db.execute("SELECT line, number, rule FROM stages WHERE stage=?", (stage,)).fetchone()
    got = app.db.execute("SELECT json FROM enemies WHERE stage=?", (stage,)).fetchone()
    foes = {stage: json.loads(got[0]).get("units")} if got else {}
    stored = templates(app)
    pets = None if row is None else (tables.get("pets_rule") or {}).get(str(row[2]))
    if match["verdict"] != "matched" and (stored is None or (row is not None and pets is None)):
        raise CardUnavailable(BUILD)
    stage_rows = {stage: (row[0], row[1], pets)} if row else {}
    ctx = redraw_cards.Ctx(tables, squares, lv, foes, stage_rows, stored or {})
    try:
        card, info = redraw_cards.picture(ctx, stage, cand["entry"], cand["winner"], match)
    except redraw_cards.Skip as skip:
        raise CardUnavailable(str(skip)) from None
    card["title"], card["result"] = title, None
    names = pages.names_of(app.db, "unit", [u["tid"] for u in card["units"] + card["enemies"]])
    for enemy in card["enemies"]:
        enemy["name"] = pages.plain_name(names, enemy["tid"])
    for unit in card["units"]:
        for key in ("name", "label"):
            text = unit[key]
            if not text or text.isdigit() or CJK.search(text):
                unit[key] = pages.plain_name(names, unit["tid"])
        if own_levels is not None and unit["kind"] == "hero" and unit["tid"] in own_levels:
            unit["look"]["level"] = own_levels[unit["tid"]]
    return card, dict(info, artifact=card["artifact"])


def count(app):
    """([lines], every best team builds) for `tools.web cards`: a card for every saved team, nothing drawn."""
    best, teams, squares, why = [0, 0], [0, 0], Counter(), Counter()
    for stage in app.site.stages_saved():
        for i, cand in enumerate(app.site.stage(stage)["candidates"]):
            teams[1] += 1
            best[1] += i == 0
            try:
                _, info = card_for(app, stage, cand, app.site.match(cand["entry"], cand["winner"]), "x")
            except CardUnavailable as ex:
                why[re.sub(r"\d+", "N", str(ex))] += 1
                continue
            teams[0] += 1
            if i == 0:
                best[0] += 1
                squares[info["squares"]] += 1
    lines = [f"stage cards: {best[0]} of {best[1]} best teams and {teams[0]} of {teams[1]} saved teams build a design A card "
             f"from the cache files; best teams' squares: stored battle {squares['battle']}, the result's own "
             f"{squares['winner']}, the search's starting formation {squares['template']}"]
    lines += [f"  not built: {n} x {reason}" for reason, n in sorted(why.items())]
    return lines, best[0] == best[1]
