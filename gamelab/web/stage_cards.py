"""The design A card of one saved stage team, from the cache files (WEB-13 part 2).

Why: the stage page shows the formation as the share picture of `tools.share_card`. A share file on disk is named by rank,
wins and hero order, so it cannot be shown to be today's team; the card is built again from what the server holds and the
picture is named by its content. `tools.redraw_cards.picture` is the one rule (it drew the share pictures); this module only
hands it the cache's rows and two files the build writes beside `site.db`: `card_tables.json` (with the camp-pet rule) and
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


NO_PET = "Which camp pet this team played is not known, so the board shows none."


def board_units(app, cand, match):
    """(units, note) for the board of one saved team (WEB-14): `match["units"]` with the pets the picture draws
    (`redraw_cards.played_pets`), which are not always the ones a stored battle logged. A team whose heroes have no saved
    square gets its pet without one too: the board does not place the search's starting formation. `note`: `NO_PET` when the
    pet or its square is not known, else None; the units then hold no pet. Never raises."""
    from tools import redraw_cards
    units = [list(u) for u in match["units"] if u[0] != "pet"]
    try:
        tables = mode_cards._maker(app).tables(mode_cards.tables_path(app), app.art_root)
        tpl = None if match["verdict"] == "matched" else templates(app)[cand["entry"]["inputs"].get("template_hash")]
        _source, pets = redraw_cards.played_pets(tables, app.squares or {}, cand["entry"], cand["winner"], match, tpl)
    except Exception:  # noqa: BLE001 - a page never breaks for a pet: a Skip, or files that are missing or of another shape
        return units, NO_PET
    placed = match["verdict"] == "matched" or cand["winner"].get("slots") is not None
    return units + [["pet", tid, slot if placed else None] for tid, slot in pets], None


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
    row = app.db.execute("SELECT line, number FROM stages WHERE stage=?", (stage,)).fetchone()
    got = app.db.execute("SELECT json FROM enemies WHERE stage=?", (stage,)).fetchone()
    foes = {stage: json.loads(got[0]).get("units")} if got else {}
    stored = templates(app)
    if match["verdict"] != "matched" and stored is None:
        raise CardUnavailable(BUILD)
    stage_rows = {stage: (row[0], row[1])} if row else {}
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
    return card, dict(info, artifact=card["artifact"], looks=mode_cards.looks(card), footer=card.get("footer"))


def _pets(units):
    return sorted((u["tid"], u["slot"]) for u in units if u["kind"] == "pet")


def _removed(match, drawn):
    """Whether the stored battle logged a pet and the card, by the rule, draws none."""
    return match["verdict"] == "matched" and not drawn and any(u[0] == "pet" for u in match["units"])


def _other_pets(app, stage, cand, match, removed):
    """{source: [(tid, slot)]}: what else says which pets a team played (WEB-14), to hold its card against. `battle`, for a
    team drawn from its stored battle: the card from the files alone, when they can give one; not for a battle whose logged
    pet the rule removed (`_removed`), because the files alone drop it by the same rule. `file`: the row's own `pets`."""
    out = {}
    if match["verdict"] == "matched" and not removed:
        try:
            out["battle"] = _pets(card_for(app, stage, cand, dict(match, verdict="no run"), "x")[0]["units"])
        except CardUnavailable:
            pass
    if "pets" in cand["winner"]:
        out["file"] = sorted((p["tid"], p["slot"]) for p in cand["winner"]["pets"])
    return out


def _board_pets(app, cand, match):
    return sorted((t, s) for kind, t, s in board_units(app, cand, match)[0] if kind == "pet")


def count(app):
    """([lines], every best team builds and no pet is contradicted) for `tools.web cards`: a card for every saved team,
    nothing drawn. The pets line counts the teams with a card whose pets agree with each source of `_other_pets`; the next one holds the board's pets (`board_units`)
    against the picture's: the same units, and on its square each one the board places."""
    best, teams, squares, why = [0, 0], [0, 0], Counter(), Counter()
    from tools import redraw_cards
    held_boards, apart, no_pet = 0, [], redraw_cards.REASONS["pets_unknown"]
    pets, alone, dropped, held, wrong = 0, 0, 0, {"battle": [0, 0], "file": [0, 0]}, []
    for stage in app.site.stages_saved():
        for i, cand in enumerate(app.site.stage(stage)["candidates"]):
            teams[1] += 1
            best[1] += i == 0
            match = app.site.match(cand["entry"], cand["winner"])
            try:
                card, info = card_for(app, stage, cand, match, "x")
            except CardUnavailable as ex:
                why[re.sub(r"\d+", "N", str(ex))] += 1
                if str(ex).startswith(no_pet):  # then the board stands without one; any other reason leaves nothing to compare
                    held_boards += 1
                    if _board_pets(app, cand, match):
                        apart.append((stage, cand["file"], i))
                continue
            teams[0] += 1
            if i == 0:
                best[0] += 1
                squares[info["squares"]] += 1
            drawn = _pets(card["units"])
            removed = _removed(match, drawn)
            others = _other_pets(app, stage, cand, match, removed)
            held_boards += 1
            if _board_pets(app, cand, match) != ([(t, None) for t, _s in drawn] if info["squares"] == "template" else drawn):
                apart.append((stage, cand["file"], i))
            for source, played in others.items():
                held[source][0] += played == drawn
                held[source][1] += 1
            if all(played == drawn for played in others.values()):
                pets += 1
            else:
                wrong.append((stage, cand["file"], i))
            dropped += removed and not others
            alone += not others and not removed
    lines = [f"stage cards: {best[0]} of {best[1]} best teams and {teams[0]} of {teams[1]} saved teams build a design A card "
             f"from the cache files; best teams' squares: stored battle {squares['battle']}, the result's own "
             f"{squares['winner']}, the search's starting formation {squares['template']}"]
    lines += [f"  not built: {n} x {reason}" for reason, n in sorted(why.items())]
    lines.append(f"pets drawn as played: {pets} of {teams[1]} saved teams (stored battle against the files alone "
                 f"{held['battle'][0]} of {held['battle'][1]}, the result's own pets {held['file'][0]} of {held['file'][1]}, "
                 f"by the rule with nothing to compare {alone}, stored battle's pet removed by the rule and not compared {dropped})")
    if wrong:
        lines.append(f"  failed: {len(wrong)} teams whose pets are not the ones another source gives: {wrong[:5]}")
    lines.append(f"board and picture agree on the pets, which one shared rule decides: {held_boards - len(apart)} of {held_boards} "
                 "saved teams")
    if apart:
        lines.append(f"  failed: {len(apart)} teams whose board shows other pets than their picture: {apart[:5]}")
    return lines, best[0] == best[1] and not wrong and not apart
