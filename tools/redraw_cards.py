"""Redraw the saved share pictures in design A without playing a battle (OPT-56 step 8).

    .venv/bin/python -m tools.redraw_cards --dry-run                  # count what would be drawn, write nothing
    .venv/bin/python -m tools.redraw_cards [--stage S ...] [--limit N] [--again] [--allow-missing-art] [--art DIR]
    .venv/bin/python -m tools.redraw_cards --verify                   # count the result from the files

Why: the pictures `tools.stage_pngs` saved before design A (one portrait for both units of a pair, no charm line) are
drawn again from what is stored, by the same card and drawer as a new result (`tools.card_rules.build_card`,
`tools.share_card.draw`). Nothing here plays a battle, writes `index.json`, `lineup/*.json` or the site cache.

Per `share/<stage>/index.json` (`key`, `files`): the result file is `lineup/<stage>-<key>.json`; its winners
(`tools.stage_pngs.winners`) are matched to the listed names by `png_name`. Where each part of a card comes from:
- units, squares: the stored battle's `units` (verdict `matched`, `gamelab.web.data.Site.match`; a square is a slot, its
  cell the site cache's `squares` row). Otherwise the heroes stand on the winner's own `slots`, else on `hero_slots[i]` of
  the template the result names by `inputs.template_hash` (found in the captures: `lineup.scan_captures`). Second units
  (every unit of a hero's `Unit.SubordinateID`) take the winner's `slots` entry for them when it holds one, else no square: they are
  drawn beside the board and marked "square not saved" (no file keeps it; no engine is started).
- camp pets: the pet the team played is `tools.card_rules.camp_pets` (WEB-14), and `_pet_rows` finds its squares: the
  stored battle, the winner's last `slots`, the squares a search starts a pet on, or the template's own pet squares.
- hero records: `gamelab.web.levels.team` (stored battle, the login the result names, the listed captures, else the
  newest login). The footer says which.
- enemies: the site cache's `enemies` row. Artifact: the winner's, else the stored run's, else the template's first.
A picture whose parts are not all there is skipped and counted by reason, never drawn wrong.
In place: the old file is first copied to `share-old/<acct>/<stage>/<name>` and never overwritten there (pictures are read from
`share/<acct>/<stage>`; `--acct NAME`, or the one registered account with a share folder). A picture whose backup
exists and whose file already carries the card manifest is done and skipped, so an interrupted run resumes; `--again`
draws it anew; a file whose manifest says its squares are the engine's (drawn from a real battle) is never touched
(reason `from_battle`). The tool refuses to draw when a referenced art file is absent (listing up to 10) unless
`--allow-missing-art`, because fallback shapes would replace good pictures.
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

REASONS = {
    "no_result": "no result file for the index key",
    "no_winner": "a listed name with no winner",
    "not_on_disk": "a listed file not on disk",
    "no_template": "a template hash not in the captures",
    "too_many_heroes": "more heroes than hero slots",
    "from_battle": "a picture drawn from a real battle (its manifest says the squares are the engine's)",
    "no_square": "a unit whose slot is not in the squares row",
    "no_enemies": "no enemies row",
    "no_record": "a hero without a record",
    "what_if": "a non-empty what_if",
    "pets_unknown": "the camp pet or its square is not known",
    "card_error": "a CardError",
}
CHARM_LABELS = (("set", "set"), ("mixed", "mixed"), ("plain", "plain"), ("partial", "fewer than three"), ("none", "no charms"))


class Skip(Exception):
    """A picture that cannot be drawn right; `reason` is a key of REASONS, `detail` says more."""

    def __init__(self, reason, detail=""):
        super().__init__(f"{REASONS[reason]}{': ' + detail if detail else ''}")
        self.reason, self.detail, self.heroes = reason, detail, 0


# ---- one card (pure: everything it needs is in `ctx`)

class Ctx:
    """What a card needs, all plain data: `tables` (tools.card_tables), `squares` {slot str: cell}, `lv` (a
    `gamelab.web.levels.Levels` or None), `enemies` {stage: [{tid, cell}]}, `stage_rows` {stage: (line, shown)},
    `templates` {hash: {"hero_slots", "pets": [(tid, slot)], "pet_start": [slot], "artifact": (id, level) | None}} (a
    callable `templates` is called once on first use), `hero_names` {tid str: name} overrides."""

    def __init__(self, tables, squares, lv, enemies, stage_rows, templates):
        self.tables, self.squares, self.lv = tables, squares, lv
        self.enemies, self.stage_rows, self._templates = enemies, stage_rows, templates

    @property
    def templates(self):
        if callable(self._templates):
            self._templates = self._templates()
        return self._templates


def footer(team):
    """The footer for a `levels.team` answer: the login's date, "Levels as played" for a stored battle that names no
    login, and a sentence saying so when the records are the newest login's."""
    import datetime
    ms = team.get("login_ms")
    date = None
    if isinstance(ms, int) and ms > 0:
        d = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc)
        date = f"{d.day} {d:%b} {d.year}"
    if team["source"] == "newest":
        return f"Levels of the newest login ({date or 'date unknown'}); the levels played were not saved"
    if date:
        return f"Levels as of {date}"
    return "Levels as played"


def second_units(order, slots, tables):
    """[(sub tid, slot or None)]: every subordinate unit of the heroes in order, in the order of `lineup.team_units` (the
    heroes, then each hero's units in team order, then config order: one per `Unit.SubordinateID` entry,
    `lineup.add_config_subs`, OPT-58), each on the winner's `slots` entry after the heroes' when it holds one (heroes,
    then their subordinates, then the pet squares: `lineup.full_slots`), else None. The units come from the config
    entries of `tables` through `lineup.sub_units`."""
    from tools import lineup
    tpl = {"subs": {h: [{"unitKey": {"subordinate": {"tid": t}}} for t in dict.fromkeys(tables["unit"][str(h)]["sub"])]
                    for h in order if tables["unit"][str(h)]["sub"]}}
    out = []
    for i, (_h, u) in enumerate(lineup.sub_units(tpl, order)):
        k = len(order) + i
        out.append((u["unitKey"]["subordinate"]["tid"], slots[k] if slots is not None and k < len(slots) else None))
    return out


def _pets_played(tables, entry, tids):
    """The camp-pet units the engine played for the units `tids` under the entry's rule. Raises Skip when the tables cannot
    say (`card_rules.CardError`: a rule or unit they do not hold, or tables from before WEB-14)."""
    from tools import card_rules
    try:
        return card_rules.camp_pets(tables, entry["doc"].get("rule"), tids)
    except card_rules.CardError as e:
        raise Skip("pets_unknown", str(e)) from None


def _pet_rows(want, inputs, own, n, tpl):
    """(source, [(tid, slot)]) of the pet units `want` of a team without a stored battle, whose heroes and second units are
    `n`; raises Skip when no square is known. A file with `inputs.pet_search` (OPT-27) was searched with the rule's own pet
    on `pet_start`; an older one sent the template's pets."""
    if not want:
        return "none", []
    if own is not None and len(own) == n + len(want):  # `lineup.full_slots`: the pet squares come last
        return "result", list(zip(want, own[n:]))
    battle = inputs.get("battle") or {}
    if battle.get("npcs") or battle.get("crystals"):  # `lineup.clear_npc_squares` moved the template's units
        raise Skip("pets_unknown", "the field has units of its own, which move the pet's starting square")
    if "pet_search" in inputs:
        if len(tpl.get("pet_start") or ()) < len(want):
            raise Skip("pets_unknown", "the templates hold no pet start squares: run `tools.web build --part stages`")
        return "rule", list(zip(want, tpl["pet_start"]))
    if sorted(t for t, _s in tpl["pets"]) != sorted(want):
        raise Skip("pets_unknown", "the formation the search started from holds another pet")
    return "template", list(tpl["pets"])


def file_units(order, own, tpl, tables):
    """[(kind, tid, slot or None)]: the heroes and second units of a team without a stored battle, on the winner's own slots
    `own`, else the heroes on the template's; raises Skip when there are more heroes than squares."""
    slots = list(own) if own is not None else list(tpl["hero_slots"])
    if len(order) > len(slots):
        raise Skip("too_many_heroes", f"{len(order)} heroes, {len(slots)} squares")
    return ([("hero", t, slots[i]) for i, t in enumerate(order)]
            + [("sub", sub, slot) for sub, slot in second_units(order, own, tables)])


def played_pets(tables, squares, entry, winner, match, tpl):
    """(source, [(tid, slot)]): the camp-pet units one saved winner played (WEB-14), the one decision of the picture and of the
    stage page's board. `tpl`: the entry's template (not needed for a matched team). Raises Skip when the pet or its square
    is not known. The sources are `picture`'s."""
    inputs = entry["inputs"]
    if match["verdict"] == "matched":
        want = _pets_played(tables, entry, [u[1] for u in match["units"] if u[0] != "pet"])
        logged = [(u[1], u[2]) for u in match["units"] if u[0] == "pet"]
        if not want and "pet_search" not in inputs:  # the request held the template's pet and the engine removed it
            logged = []
        elif sorted(t for t, _s in logged) != sorted(want):
            raise Skip("pets_unknown", "the stored battle's pet is not the one the rule gives")
        return ("battle" if logged else "none"), logged
    own = winner.get("slots")
    units = file_units(winner["order"], own, tpl, tables)
    source, placed = _pet_rows(_pets_played(tables, entry, [u[1] for u in units]), inputs, own, len(units), tpl)
    if any(str(s) not in squares for _t, s in placed):
        raise Skip("no_square", "a pet square is not in the squares row")
    if {s for _t, s in placed} & {u[2] for u in units}:
        raise Skip("pets_unknown", "another unit stands on the pet's square")
    return source, placed


def picture(ctx, stage, entry, winner, match):
    """(card, info) for one saved winner; raises Skip. `info`: squares source, whether there are second units and how
    many have no square, pets source (`battle`, `result`: the winner's own squares, `rule`: the rule's pet on a search's
    start squares, `template`, `none`), records source, charm kinds."""
    from tools import card_rules
    inputs = entry["inputs"]
    if inputs.get("what_if"):
        raise Skip("what_if")
    order = list(winner["order"])
    tables, squares = ctx.tables, ctx.squares
    from gamelab.web import levels
    team = levels.team(ctx.lv, inputs, order, match.get("hero_blobs"))
    if any(t not in team["heroes"] for t in order):
        raise Skip("no_record", ",".join(str(t) for t in order if t not in team["heroes"]))
    if stage not in ctx.stage_rows:
        raise Skip("card_error", f"stage {stage} is not in the stage config")
    line, shown = ctx.stage_rows[stage]
    tpl = None
    if match["verdict"] == "matched":
        src, rows = "battle", []
        pets, placed = played_pets(tables, squares, entry, winner, match, None)
        for kind, tid, slot in match["units"]:
            if kind == "pet" and not placed:  # logged, but the engine removed it
                continue
            rows.append((kind, tid, slot, squares.get(str(slot))))
            if str(slot) not in squares:
                raise Skip("no_square", f"{kind} {tid}: slot {slot} is not in the squares row")
    else:
        tpl = ctx.templates.get(inputs.get("template_hash"))
        if tpl is None:
            raise Skip("no_template", str(inputs.get("template_hash")))
        own = winner.get("slots")
        src = "winner" if own is not None else "template"
        rows = [(kind, t, slot, squares.get(str(slot)) if slot is not None else None)
                for kind, t, slot in file_units(order, own, tpl, tables)]
        if any(r[0] == "hero" and r[3] is None for r in rows):
            raise Skip("no_square", "a hero square is not in the squares row")
        pets, placed = played_pets(tables, squares, entry, winner, match, tpl)
        rows += [("pet", tid, slot, squares[str(slot)]) for tid, slot in placed]
    foes = ctx.enemies.get(stage)
    if not foes:
        raise Skip("no_enemies")
    if winner.get("artifact") is not None:
        art = (winner["artifact"], winner["level"])
    else:
        art = match.get("template") or (tpl or {}).get("artifact")
        if art is None and inputs.get("template_hash") in ctx.templates:
            art = ctx.templates[inputs["template_hash"]]["artifact"]
    try:
        card = card_rules.build_card(
            rows, team["heroes"], tables, foes, f"Stage {shown}",
            {"line": line, "wins": winner["wins"], "seeds": winner["seeds"], "damage": winner["damage"]},
            tuple(art) if art else None, {"squares": src, "records": team["source"]}, footer(team))
    except card_rules.CardError as e:
        raise Skip("card_error", str(e)) from None
    card["squares"] = [tuple(c) for c in squares.values()]
    subs = [u for u in card["units"] if u["kind"] == "sub"]
    info = {"squares": src, "subs": len(subs), "subs_unsaved": sum(u["cell"] is None for u in subs), "pets": pets,
            "records": team["source"], "heroes": len(order),
            "charm": [(u["look"]["set"]["kind"]) for u in card["units"] if u["kind"] == "hero"]}
    return card, info


# ---- art

def art_path(path):
    """The file a config path or Common sprite name is read from, relative to the art folder (as `Parts.get`)."""
    from tools.card_parts import COMMON
    p = path if path.lower().startswith("ui/") else COMMON + path
    return (p if p.lower().endswith(".png") else p + ".png").lower()


def art_refs(card, frames_present=True):
    """The distinct art paths a card draws (lower case, relative to the art folder), plus `card_frames.json` when the
    frames file is absent (a front frame cannot then be drawn)."""
    out = set()
    for u in card["units"]:
        out |= {u.get("portrait"), u.get("card_portrait"), u.get("faction")}
        look = u.get("look") or {}
        if u["kind"] == "hero":
            out |= {look.get("bg"), look.get("strip"), look.get("charm_sprite"), *(look.get("plus") or ())}
            if look.get("stars"):
                out.add(look.get("star_sprite"))
            if look.get("frame") and frames_present:
                out.add(look.get("frame_sprite"))
            if (look.get("set") or {}).get("kind") == "set":
                out.add(look["set"].get("logo"))
    for e in card["enemies"]:
        out |= {e.get("portrait"), e.get("faction")}
    if card.get("artifact"):
        out.add(card["artifact"].get("icon"))
    return {art_path(p) for p in out if p}


# ---- the run

def _sort_key(s):
    return (0, int(s)) if str(s).isdigit() else (1, str(s))


def plan(ctx, site, share_dir, stages=None, limit=None):
    """[(stage, name, path, card | None, info | None, Skip | None)] for every indexed picture (of `stages`, the first
    `limit` pictures), in stage order. Reads index files and the saved results; writes nothing."""
    from tools import stage_pngs
    by_stage = site._index()["by_stage"]
    out = []
    folders = sorted((d for d in (Path(share_dir).iterdir() if Path(share_dir).is_dir() else ()) if (d / "index.json").is_file()), key=lambda d: _sort_key(d.name))
    for d in folders:
        if stages and d.name not in stages:
            continue
        with open(d / "index.json", encoding="utf-8") as f:
            idx = json.load(f)
        stage = int(d.name) if d.name.isdigit() else d.name
        file = f"{stage}-{idx['key']}.json"
        entry = next((e for e in by_stage.get(stage, []) if e["file"] == file), None)
        wins = {}
        if entry is not None:
            try:
                wins = {stage_pngs.png_name(w): w for w in stage_pngs.winners(entry["doc"], 1)}
            except (KeyError, TypeError, AttributeError):
                wins = {}
        for name in idx["files"]:
            if limit is not None and len(out) >= limit:
                return out
            path = d / name
            try:
                if entry is None:
                    raise Skip("no_result", file)
                if name not in wins:
                    raise Skip("no_winner", name)
                if not path.is_file():
                    raise Skip("not_on_disk", name)
                if squares_source(path) == "engine":
                    raise Skip("from_battle", name)
                card, info = picture(ctx, stage, entry, wins[name], site.match(entry, wins[name]))
                out.append((stage, name, path, card, info, None))
            except Skip as s:
                s.heroes = len(wins[name]["order"]) if name in wins else 0  # counted in the hero-records total
                out.append((stage, name, path, None, None, s))
    return out


def counts(pictures, tables, art_root, frames_present, folders=None):
    """The dry-run block as a list of lines, and the set of referenced art files that are absent. `folders`: how many
    stage folders with an index were read (default: those that hold a picture)."""
    drawn = [p for p in pictures if p[3] is not None]
    skipped = [p for p in pictures if p[3] is None]
    n = lambda x: f"{x:,}"  # noqa: E731
    src = lambda key, val: sum(p[4][key] == val for p in drawn)  # noqa: E731
    folders = len({p[0] for p in pictures}) if folders is None else folders
    heroes = sum(p[4]["heroes"] for p in drawn)
    heroes_all = heroes + sum(p[5].heroes for p in skipped)  # a shortfall shows: skipped pictures' heroes are in the total
    charm = {k: sum(c == k for p in drawn for c in p[4]["charm"]) for k, _ in CHARM_LABELS}
    refs = set().union(*(art_refs(p[3], frames_present) for p in drawn)) if drawn else set()
    present = {r for r in refs if (Path(art_root) / r).is_file()} if art_root else set()
    logos = {art_path(v) for v in (tables.get("series_logo") or {}).values()}
    sub_pics = [p for p in drawn if p[4]["subs"]]
    lines = [
        f"pictures: {n(len(pictures))} indexed in {n(folders)} stage folders; drawable {n(len(drawn))}; skipped {n(len(skipped))}",
        f"squares: stored battle {n(src('squares', 'battle'))}, winner's own {n(src('squares', 'winner'))}, "
        f"template {n(src('squares', 'template'))}, none {n(len(skipped))}",
        f"second units: {n(len(sub_pics))} pictures; on a square {n(sum(not p[4]['subs_unsaved'] for p in sub_pics))}, "
        f"square not saved {n(sum(bool(p[4]['subs_unsaved']) for p in sub_pics))}",
        f"pets: from the stored battle {n(src('pets', 'battle'))}, winner's own squares {n(src('pets', 'result'))}, by the "
        f"rule {n(src('pets', 'rule'))}, from the template {n(src('pets', 'template'))}, none {n(src('pets', 'none'))}",
        f"hero records: {n(heroes)} of {n(heroes_all)}; battle {n(src('records', 'battle'))}, captures {n(src('records', 'captures'))}, "
        f"login {n(src('records', 'login'))}, newest {n(src('records', 'newest'))}",
        "charm line: " + ", ".join(f"{label} {n(charm[k])}" for k, label in CHARM_LABELS),
        f"art: {n(len(present))} of {n(len(refs))} referenced files present; set logos "
        f"{len([x for x in logos if (Path(art_root) / x).is_file()]) if art_root else 0} of {len(logos)}"]
    for reason, label in REASONS.items():
        k = sum(p[5] is not None and p[5].reason == reason for p in pictures)
        if k:
            lines.append(f"skipped: {label}: {n(k)}")
    return lines, refs - present


def refuse_message(absent, art_root, allow):
    """Why the run stops before its first write (a referenced art file is absent: fallback shapes would replace good
    pictures; up to 10 are listed), or None."""
    if not absent or allow:
        return None
    return (f"{len(absent)} referenced art files are absent from {art_root}; nothing was written (--allow-missing-art "
            f"draws with fallbacks): " + ", ".join(sorted(absent)[:10]))


def backup_and_draw(pic, art_root, frames, tables, again, acct=None):
    """Draw one picture in place: the old file is copied to `share-old/<stage>/<name>` first (never overwritten); done
    pictures (a backup and a manifest in the file) are skipped unless `again`; a picture whose manifest says it was drawn
    from a real battle is never touched. With `acct` the picture is in `share/<acct>/<stage>` and the backup in `share-old/<acct>/<stage>`.
    Returns "drawn", "done" or "from_battle"."""
    from tools import share_card
    stage, name, path, card = pic[0], pic[1], pic[2], pic[3]
    base = path.parents[2 if acct else 1].parent / "share-old"
    backup = (base / acct if acct else base) / path.parent.name / name
    if squares_source(path) == "engine":  # drawn from a real battle: never redrawn, even with --again
        return "from_battle"
    if backup.exists() and not again and _has_manifest(path):
        return "done"
    if not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        tmp = backup.with_name(backup.name + ".tmp")
        shutil.copy2(path, tmp)
        os.replace(tmp, backup)
    share_card.draw(card, path, art_root, frames, tables)
    return "drawn"


def squares_source(path):
    """`sources.squares` of the picture's manifest ("engine": drawn from a real battle), or None."""
    from tools import share_card
    try:
        m = share_card.read_manifest(path)
    except Exception:  # noqa: BLE001 - an unreadable file has no source
        return None
    return ((m or {}).get("sources") or {}).get("squares")


def _has_manifest(path):
    from tools import share_card
    try:
        m = share_card.read_manifest(path)
    except Exception:  # noqa: BLE001 - an unreadable file is not done
        return False
    return bool(m) and m.get("design") == "A"


def verify(pictures_all, site):
    """The `--verify` lines from the embedded manifests and `Site.card`."""
    from tools import share_card, stage_pngs
    n = lambda x: f"{x:,}"  # noqa: E731
    total = len(pictures_all)
    design = pairs = pair_ok = placed = beside = served = 0
    for stage, name, path, *_ in pictures_all:
        m = share_card.read_manifest(path) if path.is_file() else None
        if m and m.get("design") == "A":
            design += 1
            subs = [u for u in m["units"] if u["kind"] == "sub"]
            if subs:
                pairs += 1
                heroes = {u["portrait"] for u in m["units"] if u["kind"] == "hero"}
                pair_ok += all(u["portrait"] not in heroes for u in subs)
                placed += all(u["placed"] for u in subs)
                beside += any(not u["placed"] for u in subs)
        idx = json.loads((path.parent / "index.json").read_text(encoding="utf-8"))
        file = f"{stage}-{idx['key']}.json"
        # the site's own candidates of the stage: the picture counts when `Site.card` of the candidate that names this
        # file and this picture serves exactly this file
        cand = next((c for c in site.stage(stage)["candidates"]
                     if c["file"] == file and stage_pngs.png_name(c["winner"]) == name), None)
        served += cand is not None and site.card(stage, cand["winner"]) == path
    return [f"design A: {n(design)} of {n(total)} indexed pictures",
            f"pair heroes: {n(pair_ok)} of {n(pairs)} pictures show two different portraits; second unit on its square "
            f"{n(placed)}, beside the board {n(beside)}",
            f"site: {n(served)} of {n(total)} are the file `Site.card` serves for the site's own candidate of that file and name"]


def _templates_reader(work, captures_dir):
    """A function that scans the captures once and returns {template hash: {"hero_slots", "pets", "pet_start", "artifact"}}.
    `pet_start`: the squares a search starts the team's own pet and its second unit on (`lineup.template_team`)."""
    def read():
        from gamelab.server import codec
        from gamelab.sim import host
        from tools import lineup
        dirs = sorted(str(d) for d in Path(captures_dir).iterdir() if d.is_dir()) if Path(captures_dir).is_dir() else []
        _logins, templates, _ = lineup.scan_captures(dirs, host.pool(), codec.request_key())
        out = {}
        for _ms, _n, _dir, _uid, up, data in templates:
            h = lineup.template_hash(data)
            if h in out:
                continue
            tpl = host.lua_shape(up.fields[0].self)
            units = tpl["slotUnits"]
            # the pet, then its subordinate: the order of the pet squares at the end of a winner's `slots`
            pets = [(u["unitKey"]["campPet"]["tid"], u["slotID"]) for u in units if "campPet" in u["unitKey"]]
            pets += [(u["unitKey"]["subordinate"]["tid"], u["slotID"]) for u in units
                     if "subordinate" in u["unitKey"] and "campPet" in u["unitKey"]["subordinate"].get("superior", {})]
            fairy = next(((f.tid, f.level) for f in data.self.players[0].fairies), None)
            out[h] = {"hero_slots": [u["slotID"] for u in units if "player" in u["unitKey"]], "pets": pets,
                      "pet_start": lineup.template_team(tpl, True)["pet_start"], "artifact": fairy}
        return out
    return read


def choose_share(acct, share_root, table):
    """(name, share folder) of the account to redraw. `acct` is validated against the registry. Without it, exactly one
    registered account with a folder under `share_root` is used; no registry gives (None, share_root) as before.
    Raises AccountError otherwise."""
    from gamelab import accounts as registry
    if acct is not None:
        registry.pick(table, [], acct=acct)
        return acct, Path(share_root) / acct
    if not table:
        return None, Path(share_root)
    have = sorted(n for n in table if (Path(share_root) / n).is_dir())
    if len(have) != 1:
        raise registry.AccountError(f"{len(have)} registered accounts have a share folder ({', '.join(have) or 'none'}): "
                                    "choose one with --acct NAME")
    return have[0], Path(share_root) / have[0]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="count what would be drawn; write nothing")
    mode.add_argument("--verify", action="store_true", help="count the result from the embedded manifests")
    ap.add_argument("--stage", action="append", default=[], metavar="S", help="only this stage folder (repeatable)")
    ap.add_argument("--limit", type=int, help="at most N pictures (1 or more)")
    ap.add_argument("--again", action="store_true", help="draw pictures that are already done")
    ap.add_argument("--allow-missing-art", action="store_true", help="draw even when a referenced art file is absent")
    ap.add_argument("--art", type=Path, help="art folder (default: WORK/art, else afk-work/art beside the main checkout)")
    from tools import accounts
    accounts.add_argument(ap)
    args = ap.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        ap.error("--limit must be 1 or more")
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        if hotupdate_work_dir().is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hotupdate_work_dir())
    from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
    from gamelab import accounts as registry
    try:
        acct, share_dir = choose_share(args.acct, work_dir("share"), registry.load())
    except registry.AccountError as e:
        ap.error(str(e))
    for s in args.stage:
        if not (share_dir / str(s)).is_dir():
            ap.error(f"--stage {s}: no folder {share_dir / str(s)}")
    from gamelab.sim import host
    from gamelab.web import levels
    from gamelab.web.data import Site
    from tools import card_tables, lineup, share_card
    from tools.share_image import default_art
    from tools.stage_pngs import english_text
    cache = share_card._site_cache()
    if not cache.is_file():
        print(f"redraw_cards: {share_card.NO_CACHE.format(path=cache)}", file=sys.stderr)
        return 2
    db = sqlite3.connect(f"file:{cache}?mode=ro", uri=True)
    try:
        lv = levels.load(db)
        if lv is None:
            print("redraw_cards: the site cache has no login list (`account_levels`): run `.venv/bin/python -m tools.web "
                  "account <captures>` first", file=sys.stderr)
            return 2
        squares = json.loads(dict(db.execute("SELECT key, value FROM meta")).get("squares") or "null") or {}
        enemies = {r[0]: json.loads(r[1]).get("units") for r in db.execute("SELECT stage, json FROM enemies")}
        site = Site.from_work(db)
        if args.verify:
            allp = plan_files(share_dir, args.stage, args.limit)
            if not allp:
                print("no pictures to verify: 0 indexed")
                return 0
            print("\n".join(verify(allp, site)))
            return 0
        art_root = args.art or default_art()
        lua = host.new_runtime()
        host.load(lua)
        tables = card_tables.read(lua, english_text())
        for fname, key in (("hero_names.json", "unit"), ("artifact_names.json", "artifact")):
            f = work_dir() / fname
            if f.is_file():
                names = json.loads(f.read_text(encoding="utf-8"))
                tables["names"][key].update({k: v for k, v in names.items() if k in tables["names"][key] or key == "artifact"})
        frames = card_tables.frames(art_root)
        card_tables.attach_frames(tables, frames)
        if frames is None:
            tables["frame_sprites"] = {k: "" for k in [*map(str, range(12, 18)), "wing"]}
        stages = sorted({p.parent.name for p in share_dir.glob("*/index.json")} if not args.stage else set(map(str, args.stage)),
                        key=_sort_key)
        rows = lineup.stage_rows([int(s) if s.isdigit() else s for s in stages], lua)
        tables["pets_num"] = {str(rule): card_tables.pets_num(lua, rule) for rule in {r[1] for r in rows.values()}}
        stage_rows = {s: (line, shown) for s, (_group, _rule, line, shown) in rows.items()}
        captures = work_dir("captures") / "streams"
        if not captures.is_dir():
            captures = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        ctx = Ctx(tables, squares, lv, enemies, stage_rows, _templates_reader(work_dir(), captures))
        pictures = plan(ctx, site, share_dir, set(args.stage) or None, args.limit)
        folders = [d for d in share_dir.glob("*/index.json") if not args.stage or d.parent.name in set(map(str, args.stage))]
        lines, absent = counts(pictures, tables, art_root, frames is not None, len(folders))
        if frames is None:
            absent = absent | {"card_frames.json"}
        print("\n".join(lines))
        if args.dry_run:
            return 0
        refusal = refuse_message(absent, art_root, args.allow_missing_art)
        if refusal:
            print(f"redraw_cards: {refusal}", file=sys.stderr)
            return 2
        done = drawn = battle = 0
        for pic in pictures:
            if pic[3] is None:
                continue
            got = backup_and_draw(pic, art_root, frames, tables, args.again, acct)
            drawn += got == "drawn"
            done += got == "done"
            battle += got == "from_battle"
        print(f"drew {drawn:,} pictures, {done:,} already done, {len([p for p in pictures if p[3] is None]) + battle:,} skipped; "
              f"backups in {share_dir.parents[1 if acct else 0] / 'share-old' / (acct or '')}")
        return 0
    finally:
        db.close()


def plan_files(share_dir, stages, limit):
    """[(stage, name, path)] of every indexed picture (of `stages`), for `--verify`."""
    out = []
    folders = sorted((d for d in (Path(share_dir).iterdir() if Path(share_dir).is_dir() else ()) if (d / "index.json").is_file()), key=lambda d: _sort_key(d.name))
    for d in folders:
        if stages and d.name not in map(str, stages):
            continue
        idx = json.loads((d / "index.json").read_text(encoding="utf-8"))
        stage = int(d.name) if d.name.isdigit() else d.name
        for name in idx["files"]:
            if limit is not None and len(out) >= limit:
                return out
            out.append((stage, name, d / name))
    return out


if __name__ == "__main__":
    sys.exit(main())
