"""What a share-picture hero card shows, as pure rules (OPT-56 step 2).

Why: the picture draws each hero as the client's hero icon does, with the charm line under it, and the same card must
come out of a live battle (`tools.share_image`) and of a saved result (`tools.redraw_cards`). The rules are small and
the client owns them in Lua; this module is a Python copy that runs on a bare runner and in the site server, which must
not load lupa. Nothing here imports lupa or PIL, and nothing is read at import: tables, records and units are arguments.
`tools.card_tables` (step 3) checks the copy against the client's own functions in the hosted runtime.

Where each rule comes from (READ IN CODE; `C1` = WORK/decompiled/hu_game_common1.lua, `M1` = hu_game_module1.lua,
`M2` = hu_game_module2.lua, `M3` = hu_game_module3.lua):
- Set. A hero wears a set when it has exactly 3 charms, the first has a non-zero `Gem.SeriesIndex` and all three share
  it: `HeroGemUtils.GetPotentialSeriesInfo2`, C1 402747-402795. Live callers: `HeroData:CheckGemHavePotentialSeriesInfo`
  (C1 388361-388370), called by `HeroIconGem.SetData` (C1 375541-375576), which `HeroIcon.ShowGem` attaches
  (C1 379933-379943) from `HeroIcon.TrySetGem` (C1 381381-381402, called at C1 377467); also
  `HeroGemMainView._setSuitEffectData` (M3 106098-106102, called at M3 105606). There is no 2-piece bonus: the rule is
  true only at a count of 3, and the gear-score code adds the set row only at 3 or more (M1 157577-157590).
  The client counts the charms that match the first one's series, and heroes wear at most 3 charms, so its rule and
  ours (exactly 3 charms, all one series) differ only for 4 or more.
- Mixed is not a client term. The charm screen shows the set's name when the set is active, else a lock text
  (M3 106103-106240). The word "Mixed" is ours, for 3 or more charms of which some wear a set that is not the
  client's one set (ASSUMED wording).
- Tier. The card's single charm icon stands for the suit quality: the lowest `GemQuality` of 3 or more charms, 0 below
  the hero's lowest `GemSuit` key (C1 400526-400565, 208225-208252). The icon follows thresholds 4, 6, 8, 10 and a
  full set swaps in one more icon (C1 375490-375600).
- Logo and name. The logo is `Gem.GemIcon`, the name `GemSeriesTeam.SeriesTeamName`, as the charm screen draws and
  words them (HeroGemWheelIcon.SetData, M3 98835-98890; set title, M3 106119-106127).
- Portrait: `Unit.IconInBattle` as it is, else the worn skin's `HeroSkinListIcon`, else `Unit.IconSquare` (M2
  88049-88061); the card's portrait is the worn skin's icon, else `IconSquare`.
- Tier art: background `QualityBg[q]`, strip `QualityIcon[q]` below 12, tips `QualityPlusIcon[q]` (3, 5, 7, 9, 11), the
  front frame from 12, the wing frame with `hasGloryWing` (C1 374076-374580, 376431-376900, 378396-378452).
- Stars: `ExclusiveCommonLevel[level]`, only when the exclusive is activated and the hero has an `Exclusive` row
  (C1 378596-378700, 382997-383016).
- Cells: the inverse of `gamelab.web.board.world` (odd-r lattice, `HEX_R`).
- Camp pet: the camp most units count for, at least the rule's number, ties to the lower camp, brings its pet and the
  pet's second unit (`ed.getCampPetActiveNum`, `ed.getCampPetActive`, `ed.getCampTalentActive`,
  WORK/decompiled/hu_game_base.lua 49324-49498; WEB-14). `tools.lineup.team_pets` asks the client itself; this copy is for
  the site server. Not copied: the Draft mode's own rule, and a standard level that bans pets.
shortcut: "in a season" (the level shown, the charms counted) is `epLevel > 0`, as `tools.formation_card.display_level`.

A charm icon the table does not hold (`charm_sprites` empty: the client's icon table was not found) is drawn as no icon
(`look["charm_sprite"]` None; `tools.card_parts` lists "charm icon <key>" as missing).

`tables` is a dict of plain JSON values (`tools.card_tables.read` builds it):
  unit {tid: {icon, battle_icon, tag, camp, sub: [tid]}}, camp_pet {camp: [pet, second unit or 0]},
  pets_num {rule: units of one camp needed, 0: no pets} (filled by the caller), skin {id: {unit, icon}}, tag_icon {tag: path},
  gem {id: [quality, series]}, gem_icon {id: path}, series_name {series: name}, gem_tier {quality: tier name},
  gem_suit_min {hero: lowest GemSuit key}, exclusive [hero ids], star {level: [count, sprite]},
  icon {bg, strip, plus}, frame_sprites {"12".."17"|"wing": path}, charm_sprites {"4", "6", "8", "10", "series": path},
  names {unit, artifact, quality: {id: text}}, fairy_icon {id: path}, knight_max.

`SCHEMA` below says what a card holds.
"""
import math
import re

THRESHOLDS = (4, 6, 8, 10)
SET_SIZE = 3

SCHEMA = """card: {design "A", title, result, artifact: {id, level, name, icon} | null, footer, sources: {squares, records},
  heroes: [tid] (card order), units: [{tid, kind hero|sub|pet, hero (superior tid), slot, cell [col, row] | null, name,
  label, portrait, card_portrait (heroes only), faction, look (heroes; a sub carries its superior's)}],
  enemies: [{tid, cell, name, portrait, faction}]}
look: {level, quality, tier, bg, strip, plus [top, bottom], frame '12'..'17' | 'wing' | null, frame_sprite, suit, charm
  4|6|8|10|'series'|null, charm_sprite, stars, star_sprite, gems [quality], set}
set: {kind none|partial|set|mixed|plain, series, name, logo, tier, gems}"""


class CardError(ValueError):
    """A case where no card can be built: the message names the id or unit at fault."""


def _row(table, key, what):
    try:
        return table[str(key)]
    except KeyError:
        raise CardError(f"{what} {key} is not in the tables") from None


# ---- charms

def tier_word(name):
    """The last word of a charm tier name when it is a numeral with plus signs ("... VI++" gives "VI++"), else ""."""
    words = str(name or "").split()
    return words[-1] if words and re.fullmatch(r"[IVXLC]+\+*", words[-1]) else ""


def charm_set(gem_ids, tables):
    """What the line under a hero card shows for these charm ids: {kind, series, name, logo, tier, gems}.

    none: no charm. partial: 1 or 2. set: exactly 3, one non-zero series on the first, all three equal (the client's
    rule). mixed: 3 or more, some charm of a series, not the set rule. plain: 3 or more, every series 0. `tier` is the
    last word of the lowest charm's tier name ("" for none and partial, or a name with no numeral), `logo` the set's
    `Gem.GemIcon` path (None when empty). An id not in the Gem table raises CardError."""
    ids = list(gem_ids or [])
    rows = [_row(tables["gem"], g, "charm") for g in ids]
    qualities = [r[0] for r in rows]
    out = {"kind": "none", "series": None, "name": None, "logo": None, "tier": "", "gems": qualities}
    if not ids:
        return out
    if len(ids) < SET_SIZE:
        return {**out, "kind": "partial"}
    series = [r[1] for r in rows]
    out["tier"] = tier_word(tables.get("gem_tier", {}).get(str(min(qualities))))
    if len(ids) == SET_SIZE and series[0] != 0 and series.count(series[0]) == SET_SIZE:
        name = tables.get("series_name", {}).get(str(series[0]))
        if not name:
            raise CardError(f"series {series[0]} has no name in the tables")
        return {**out, "kind": "set", "series": series[0], "name": name,
                "logo": tables.get("gem_icon", {}).get(str(ids[0])) or None}
    return {**out, "kind": "mixed" if any(series) else "plain"}


def suit_quality(rec, tables):
    gems = list(rec.get("gemIDs") or [])
    if (rec.get("epLevel") or 0) <= 0 or len(gems) < SET_SIZE:  # shortcut: season = epLevel > 0
        return 0
    low = min(_row(tables["gem"], g, f"charm of hero {rec['tid']}:")[0] for g in gems)
    need = tables["gem_suit_min"].get(str(rec["tid"]))
    return low if need is not None and low >= need else 0


def charm_key(rec, tables):
    """(suit quality, icon key): the largest of 4, 6, 8, 10 not above it (None: no icon); 'series' on a full set."""
    suit = suit_quality(rec, tables)
    fit = max((t for t in THRESHOLDS if t <= suit), default=0)
    if not fit:
        return suit, None
    gems = [_row(tables["gem"], g, "charm")[1] for g in rec["gemIDs"]]
    if gems[0] != 0 and gems.count(gems[0]) == SET_SIZE:
        return suit, "series"
    return suit, fit


def stars(rec, tables):
    if not rec.get("exclusiveActivated") or rec["tid"] not in tables["exclusive"]:
        return 0, None
    rows = tables["star"]
    lv = min(max(rec.get("exclusiveLevel") or 0, 0), max(int(k) for k in rows))
    return rows[str(lv)][0], rows[str(lv)][1]


# ---- the camp pet

def camp_pets(tables, rule, tids):
    """The camp-pet units a team plays under attribute rule `rule`: (), (pet,) or (pet, its second unit). `tids` are the
    team's unit ids, heroes and their second units. Raises CardError for a rule or unit the tables do not hold, and for
    tables written before WEB-14."""
    if any(k not in tables for k in ("pets_num", "camp_pet")):
        raise CardError("the card tables hold no camp-pet rule: run `tools.web build --part stages`")
    need = _row(tables["pets_num"], rule, "rule")
    camps = [_row(tables["unit"], t, "unit").get("camp") for t in tids]
    if None in camps:
        raise CardError(f"unit {tids[camps.index(None)]} has no camp in the tables")
    camps = [c for c in camps if c]
    if not need or not camps:
        return ()
    camp = min(set(camps), key=lambda c: (-camps.count(c), c))
    if camps.count(camp) < need or str(camp) not in tables["camp_pet"]:
        return ()
    pet, second = tables["camp_pet"][str(camp)]
    return (pet, second) if second else (pet,)


# ---- the hero icon

def portraits(tid, skin_id, tables):
    """(unit portrait, card portrait) of unit `tid` wearing skin `skin_id` (0: none)."""
    u = _row(tables["unit"], tid, "unit")
    skin = tables["skin"].get(str(skin_id)) if skin_id else None
    if skin and skin["unit"] != tid:
        skin = None
    card = skin["icon"] if skin else u["icon"]
    return (u["battle_icon"] or card), card


def look(rec, tables):
    """What the hero icon shows for one hero record (the Dn_User fields) on `tables`."""
    from tools.formation_card import display_level
    q = rec["quality"]
    cfg, names = tables["icon"], tables["names"]["quality"]
    if str(q) not in cfg["bg"]:
        raise CardError(f"hero {rec['tid']}: quality {q} has no HeroIconConfig row")
    peak = q >= 12  # IsPeakQuality
    frame = None
    if peak:
        frame = "wing" if rec.get("hasGloryWing") else str(q)
        if frame not in tables["frame_sprites"]:
            raise CardError(f"hero {rec['tid']}: quality {q} has no frame sprite")
    suit, charm = charm_key(rec, tables)
    n, star = stars(rec, tables)
    qn = names.get(str(q), f"quality {q}")
    cset = charm_set(rec.get("gemIDs"), tables)
    return {
        "level": display_level(rec["level"], rec.get("epLevel") or 0, tables["knight_max"]),
        "quality": q, "tier": f"{qn} {q - 13}" if q >= 14 else qn,
        "bg": cfg["bg"][str(q)], "strip": None if peak else cfg["strip"].get(str(q)),
        "plus": None if peak else cfg["plus"].get(str(q)),
        "frame": frame, "frame_sprite": tables["frame_sprites"][frame] if frame else None,
        "suit": suit, "charm": charm, "charm_sprite": tables["charm_sprites"].get(str(charm)) if charm else None,  # None: the table has none, drawn without
        "stars": n, "star_sprite": star if n else None, "gems": cset["gems"], "set": cset}


def unit_label(tid, kind, superior, tables):
    names = tables["names"]["unit"]
    name = names.get(str(tid)) or str(tid)
    if kind == "hero":
        has_sub = bool(tables["unit"][str(tid)]["sub"])
        return name.split(" & ")[0] if has_sub and " & " in name else name
    if kind == "sub":
        from gamelab.web import extra_units  # WEB-12: the site's own labels for units the game text cannot tell apart
        sup = names.get(str(superior)) or name
        if tid in extra_units.TURRETS:
            return extra_units.TURRETS[tid]
        if tid in extra_units.ILLUSIONS:
            return f"{sup.split(' & ')[0]}'s illusion"
        subs = list(dict.fromkeys(tables["unit"].get(str(superior), {}).get("sub") or ()))
        if len(subs) > 1 and tid in subs:  # OPT-58: a hero with several units: one label each
            return f"{sup.split(' & ')[0]} (sub {subs.index(tid) + 1})"
        if " & " in sup:
            return sup.split(" & ")[1]
        return f"{sup} (sub)"
    return name


# ---- cells

def cell_of(x, y):
    """(cell, distance): the odd-r cell (col, row) whose centre is nearest world point (x, y), and the world distance
    to that centre. The inverse of `gamelab.web.board.world`: x = sqrt(3) R (col + 0.5 (row & 1)), y = 1.5 R row."""
    from tools.formation_card import HEX_R
    dx, dy = math.sqrt(3) * HEX_R, 1.5 * HEX_R
    r0 = round(y / dy)
    best = None
    for row in range(r0 - 1, r0 + 2):
        c0 = round(x / dx - 0.5 * (row & 1))
        for col in range(c0 - 1, c0 + 2):
            d = math.hypot(x - dx * (col + 0.5 * (row & 1)), y - dy * row)
            if best is None or d < best[1]:
                best = ((col, row), d)
    return best


# ---- the card

def build_units(units, records, tables):
    """(heroes, unit dicts) from `(kind, tid, slot, cell or None)` rows; raises CardError for a hero with no record or a
    sub with no hero among the rows. A pet gets no record and no look. A unit with `cell None` is kept."""
    rows = [tuple(u) for u in units]
    heroes = [r[1] for r in rows if r[0] == "hero"]
    looks, out = {}, []
    for kind, tid, slot, cell in rows:
        sup = rec = lk = None
        if kind in ("hero", "sub"):
            sup = tid if kind == "hero" else next((h for h in heroes if tid in _row(tables["unit"], h, "unit")["sub"]), None)
            if sup is None:
                raise CardError(f"sub unit {tid} belongs to none of the heroes {heroes}")
            if sup not in records:
                raise CardError(f"hero {sup} has no record")
            if sup not in looks:
                looks[sup] = look(records[sup], tables)
            rec, lk = records[sup], looks[sup]
        pic, card = portraits(tid, rec.get("skinID", 0) if kind == "hero" else 0, tables)
        out.append({"tid": tid, "kind": kind, "hero": sup, "slot": slot, "cell": None if cell is None else list(cell),
                    "name": tables["names"]["unit"].get(str(tid)) or str(tid),
                    "label": unit_label(tid, kind, sup, tables), "portrait": pic,
                    "card_portrait": card if kind == "hero" else None,
                    "faction": tables["tag_icon"].get(str(tables["unit"][str(tid)]["tag"])), "look": lk})
    return heroes, out


def _enemy(e, tables):
    tid, cell = (e["tid"], e.get("cell")) if isinstance(e, dict) else (e[0], e[1])
    u = _row(tables["unit"], tid, "unit")
    return {"tid": tid, "cell": None if cell is None else list(cell),
            "name": tables["names"]["unit"].get(str(tid)) or str(tid), "portrait": u["battle_icon"] or u["icon"],
            "faction": tables["tag_icon"].get(str(u["tag"]))}


def build_card(units, records, tables, enemies=(), title="", result=None, artifact=None, sources=None, footer=""):
    """The card both callers draw (SCHEMA). `units`: `(kind, tid, slot, cell or None)` rows, kind hero, sub or pet;
    `records`: {hero tid: Dn_User field dict}; `enemies`: dicts or `(tid, cell)`; `artifact`: `(id, level)` or None;
    `sources`: {"squares", "records"} tags. Raises CardError rather than drawing a wrong card."""
    heroes, rows = build_units(units, records, tables)
    art = None
    if artifact is not None:
        aid, level = artifact
        art = {"id": aid, "level": level, "name": tables["names"].get("artifact", {}).get(str(aid)),
               "icon": tables.get("fairy_icon", {}).get(str(aid))}
    return {"design": "A", "title": title, "result": result, "artifact": art, "footer": footer,
            "sources": {"squares": (sources or {}).get("squares"), "records": (sources or {}).get("records")},
            "heroes": heroes, "units": rows, "enemies": [_enemy(e, tables) for e in enemies]}
