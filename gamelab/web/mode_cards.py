"""The team pictures of the mode pages, in design A (WEB-12, point 3).

Why: a mode page shows each team as the OPT-56 share picture (`tools.share_card.draw`: the board, the artifact tab, the team
as hero cards with tier, stars, level and charm line), the same card a stage's saved winner has. The page builds the card
from the result file, the site cache and the account's stored hero records (`gamelab.web.levels`, as `tools.redraw_cards` does
for a saved result): no battle, no lupa, no host at request time. The config tables the card rules read are a JSON file the
build writes beside `site.db` (`card_tables.json`, `build.store_card_tables`), so this process never loads lupa.

The picture is made once, named by a digest of everything it shows (the card, the hero records, the design version), written to
`WORK/share-modes/<account>/<digest>.webp` (`ensure_outside_repo`, a temporary name and a rename) and served by
`/modes-card/<account>/<digest>.webp` (the account must be a listed folder, the digest 16 hex digits). A stage page's picture
(WEB-13) goes the same way to `share-modes/_stage/` and `/stage-card/<digest>.webp`; no account name starts with `_`
(`gamelab.accounts.NAME_RE`). WebP, because it is a fifth of the PNG (MEASURED, median of 12: 140 KB against 741 KB).
A drawing runs on one background thread: the page says "drawing" and asks for a quick refresh until the file exists, or
waits for it up to `wait` seconds.

A team the card cannot be built for (no hero records of this account, a unit the tables do not know, no tables file, no art)
gets `None` here and the page draws its HTML board instead, saying why in Details.
"""
import hashlib
import json
import re
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait as wait_for
from pathlib import Path

DESIGN_VERSION = 2
DIGEST = re.compile(r"^[0-9a-f]{16}$")
MAX_WIDTH = 720  # the card's width on the page, in px (the file is 1080 wide)
STAGE_FOLDER = "_stage"


class CardUnavailable(Exception):
    """The card cannot be built; the message is for Details."""


def tables_path(app):
    return getattr(app, "card_tables_path", None) or Path(app.art_root).parent / "web" / "card_tables.json"


def out_root(app):
    return getattr(app, "cards_root", None) or Path(app.art_root).parent / "share-modes"


def _maker(app):
    m = getattr(app, "mode_cards", None)
    if m is None:
        m = app.mode_cards = _Maker()
    return m


class _Maker:
    """One background thread, and what it is doing: {path: "drawing" | "error: ..."}."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="modecards")
        self.state, self.lock = {}, threading.RLock()
        self.jobs = {}  # {path: the future of its drawing}
        self.failed_at = {}  # {path: when its drawing failed}
        self.tmp = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"  # in every temporary name: two processes may draw one picture
        self._tables = None

    def tables(self, path, art_root):
        """The card tables with the tier frames attached (`art_root/card_frames.json`); read again when a file changes."""
        from tools import card_tables
        frames = Path(art_root) / "card_frames.json"
        with self.lock:
            if not Path(path).is_file():
                raise CardUnavailable("no card_tables.json beside the site cache: run `tools.web build`")
            stamp = (Path(path).stat().st_mtime, frames.stat().st_mtime if frames.is_file() else None)
            if self._tables is None or self._tables[0] != stamp:
                tables = json.loads(Path(path).read_text(encoding="utf-8"))
                card_tables.attach_frames(tables, card_tables.frames(art_root))
                self._tables = (stamp, tables)
            return self._tables[1]


def _date(team):
    import datetime
    ms = team.get("login_ms")
    if isinstance(ms, int) and ms > 0:
        d = datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc)
        return f"{d.day} {d:%b} {d.year}"
    return None


def _footer(team):
    date = _date(team)
    if team["source"] == "newest":  # the result file names no login: say whose records these are, and that they may differ
        return (f"Levels, tiers and charms are from your login of {date or 'an unknown date'}, "
                "which may not be what the battle used.")
    return f"Levels as of {date}" if date else "Levels as played"


# What a standard-level mode changes to tiers and charms: the `std_rules` of card_tables.json, which `tools.web build` reads
# from config table StdLv (fields StdQuality, StdQualityThreshold, StdForceAttackingGemQuality: gamelab.web.build.read_std_rules).
# READ IN CODE: ed.CalculateStdHeroQuality (hu_game_module1.lua ~42722-42788): a row sets the mode's own tier for the heroes
# inside its threshold, and a tier of 0 leaves every hero's own. ed.CalculateStdGemIDs (~47103-47150): IsBanGem drops the
# charms, a gem quality above 0 replaces them with the mode's own set, 0 leaves them. Charms are left out in the first two
# cases.


def std_rule(tables, std):
    """The rule of a standard-level row from the tables, None for a real-level battle; CardUnavailable for a row that is not
    in them (a cache built before the rules were read, or an id the config does not have)."""
    if not std:
        return None
    row = (tables.get("std_rules") or {}).get(str(std))
    if row is None:
        raise CardUnavailable("this mode's rules for tiers and charms are not in the site cache: rebuild it")
    return dict(row, raises=row["quality"] > 0, no_charms=row["gem"] > 0 or row.get("ban", 0) > 0, footer=footer_text(row))


def footer_text(row):
    if row["gem"] > 0 or row.get("ban", 0) > 0:
        return "Levels and charms are set by the game in this mode, so they are not shown."
    return "Levels are set by the game in this mode, so they are not shown; tiers and charms are your own."


def tier_detail(app, std, newest=False):
    """The Details line of a mode's tier rule, in the tiers' own names, or None (real levels, or no rule in the tables).
    `newest`: the file names no login, so the tiers drawn are the newest login's and the line does not say they are the battle's."""
    try:
        tables = _maker(app).tables(tables_path(app), app.art_root)
        rule = std_rule(tables, std)
    except Exception:  # noqa: BLE001 - the line is a courtesy: a page never breaks for it
        return None
    if not rule:
        return None
    q = tables.get("names", {}).get("quality", {})

    def name(n):
        return q.get(str(n)) or f"tier {n}"
    if rule["raises"]:
        head = (f"In this mode the game raises every hero from {name(rule['low'])} up to {name(rule['high'])} to "
                f"{name(rule['quality'])} and never lowers one; ")
        return head + ("the picture applies that to the tiers of your latest login, which may not be what the battle used."
                       if newest else "the picture shows the tiers the battle used.")
    return ("This mode does not change hero tiers or charms, so the picture shows those of your latest login, which may not be "
            "what the battle used." if newest else "This mode does not change hero tiers or charms, so the picture shows yours.")


def rule_pets(app, rule, units, std=0):
    """The camp-pet units attribute rule `rule` and standard level `std` (0: real levels) give the heroes and second units of
    `units` (`modes_pages._units` rows; WEB-14): none when the level bans pets (`build.read_std_rules`). None when the card
    tables cannot say (no tables, a rule, level or unit they do not hold, tables from before the rule)."""
    from tools import card_rules
    try:
        tables = _maker(app).tables(tables_path(app), app.art_root)
        if std and tables["std_rules"][str(std)]["no_pet"]:
            return ()
        return None if rule is None else card_rules.camp_pets(tables, rule, [t for kind, t, _s, _p in units if kind in ("hero", "sub")])
    except Exception:  # noqa: BLE001 - not judged: a page never breaks for it
        return None


def pets_fit(app, rule, units, std=0):
    """Whether the pets of `units` are the ones attribute rule `rule` gives this team at standard level `std` (WEB-14); None
    when the card tables cannot say (`rule_pets`). A battle requested before OPT-27 logs the pet of the starting formation, which the game takes
    out of a team without enough heroes of one camp."""
    want = rule_pets(app, rule, units, std)
    return None if want is None else sorted(want) == sorted(t for kind, t, _s, _p in units if kind == "pet")


def build_card(app, account, team, units, title, note, boss=None, std=False, cells=None):
    """(card dict, records source) for one team, or raises CardUnavailable. `units`: `modes_pages._units` rows
    (kind, tid, slot, parent); `std`: the battle's standard-level id, 0 for real levels (an id draws no level); `cells`:
    {square: cell} of the field it stood on (`modes_pages._field_squares`; None: not known, no card). Reads the account's login list; no battle."""
    from gamelab.web import levels
    from tools import card_rules
    tables = _maker(app).tables(tables_path(app), app.art_root)
    squares = cells
    if not squares:
        raise CardUnavailable("this cache has no squares row" if not app.squares else "the squares of this field are not known")
    try:
        meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name')"))
    except Exception:  # noqa: BLE001 - a cache without a meta table
        meta = {}
    if meta.get("account_name") != account:
        raise CardUnavailable("the site cache's hero records are not this account's")
    lv = levels.load(app.db)
    if lv is None:
        raise CardUnavailable("the cache has no login list")
    order = list(team["heroes"])
    inputs = {"account": {"login_ms": team["login_ms"]}} if team.get("login_ms") else {}
    got = levels.team(lv, inputs, order)
    rule = std_rule(tables, std)
    if rule and rule["raises"]:  # the battle's tier: a tier in the rule's range is raised to its tier (never lowered)
        got["heroes"] = {t: dict(r, quality=rule["quality"] if rule["low"] <= r["quality"] <= rule["high"] else r["quality"])
                         for t, r in got["heroes"].items()}
    if rule and rule["no_charms"]:  # the mode sets the charms' quality: the account's own are not the battle's
        got["heroes"] = {t: dict(r, gemIDs=[]) for t, r in got["heroes"].items()}
    missing = [t for t in order if t not in got["heroes"]]
    if missing:
        raise CardUnavailable(f"no hero record for {missing}")
    rows = []
    for kind, tid, slot, _parent in units:
        if kind not in ("hero", "sub", "pet") or not tid:
            raise CardUnavailable("an extra unit the tables do not know")
        if str(tid) not in tables["unit"]:
            raise CardUnavailable(f"unit {tid} is not in the card tables")
        cell = squares.get(str(slot)) if slot is not None else None
        if slot is not None and cell is None:
            raise CardUnavailable(f"square {slot} is not on the saved board")
        rows.append((kind, tid, slot, cell))
    enemies = [(boss, None)] if boss and str(boss) in tables["unit"] else []
    art = (team["artifact"], team["artifact_level"]) if team.get("artifact") else None
    try:
        card = card_rules.build_card(rows, got["heroes"], tables, enemies, title, None, art,
                                     {"squares": "saved", "records": got["source"]}, _footer(got))
    except card_rules.CardError as ex:
        raise CardUnavailable(str(ex)) from None
    if std:  # a standard-level battle scales each hero's level (READ IN CODE ed.CalculateStdHeroLevel, hu_game_module1.lua
        # 42790-42880: levels above the upper limit are compressed): the account's own levels were not the battle's, so none is shown
        for u in card["units"]:
            if u.get("look"):
                u["look"]["level"] = None
        card["footer"] = rule["footer"]
        if got["source"] == "newest":  # no login in the file: the tiers shown are the newest login's, not known to be the battle's
            when = _date(got) or "an unknown date"
            if rule["no_charms"]:
                card["footer"] += f" Tiers are from your login of {when}, which may not be what the battle used."
            else:  # one sentence: the tiers and charms are the login's, not "your own"
                card["footer"] = ("Levels are set by the game in this mode, so they are not shown; tiers and charms are from "
                                  f"your login of {when}, which may not be what the battle used.")
    card["note"] = note
    card["squares"] = [tuple(c) for c in squares.values()]
    return card, got["source"]


def looks(card):
    """{hero: {`level`, `tier`, `charm`}} of a card: the words that its picture draws under each hero, for the page's own list. The charm line
    is worded as `tools.card_parts.Parts.set_line` draws it."""
    out = {}
    for u in card.get("units", ()):
        if u["kind"] != "hero":
            continue
        look = u.get("look") or {}
        gems = look.get("set") or {}
        kind, tier = gems.get("kind", "none"), gems.get("tier") or ""
        charm = {"none": "", "partial": f"{len(gems.get('gems') or [])} of 3 charms", "set": f"{gems.get('name') or ''} {tier}", "mixed": f"Mixed {tier}"}.get(kind, f"Charm {tier}")
        out[u["tid"]] = {"level": look.get("level"), "tier": look.get("tier") or None, "charm": charm.strip() or None}
    return out


def digest(card):
    blob = json.dumps({"v": DESIGN_VERSION, "card": card}, sort_keys=True, default=list)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


RETRY_SECONDS = 30  # a drawing that failed is tried again after this long


def _forget_old(app, account, ident, name):
    """Remove the picture that `ident` (a team of a result file) had before, now that `name` replaces it; the index of
    `<account>/_index.json` says which file that was, so it also works after a restart."""
    from gamelab.paths import ensure_outside_repo
    mk = _maker(app)
    with mk.lock:
        _forget(ensure_outside_repo, out_root(app) / account, ident, name, mk.tmp)


def _forget(ensure_outside_repo, folder, ident, name, unique):
    index_path = folder / "_index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
        index = index if isinstance(index, dict) else {}
    except (OSError, ValueError):
        index = {}
    old = index.get(ident)
    if old == name:
        return
    if isinstance(old, str) and DIGEST.match(old) and old not in [v for k, v in index.items() if k != ident]:
        for ext in ("webp", "png"):
            f = folder / f"{old}.{ext}"
            try:
                if f.is_file() and not f.is_symlink():
                    f.unlink()
            except OSError:
                pass
    index[ident] = name
    try:
        ensure_outside_repo(index_path)
        tmp = index_path.with_name(f"{index_path.name}.{unique}.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(index, f, sort_keys=True)
        os.replace(tmp, index_path)
    except OSError:
        pass


def picture(app, account, card, ident=None, wait=0):
    """(state, url): `ready` with the picture's URL, `drawing` (queued or running), or `failed` with the reason in url's place.
    `ident` names the team (result file and place): the picture it had before is removed once the new one exists. A failed
    drawing is tried again after RETRY_SECONDS. With `wait` above 0 it waits up to that many seconds for the drawing."""
    return _picture(app, account, f"/modes-card/{account}", card, ident, wait)


def stage_picture(app, card, ident, wait=0):
    """`picture` for a stage page (WEB-13): folder `_stage`, URL `/stage-card/<digest>.webp`."""
    return _picture(app, STAGE_FOLDER, "/stage-card", card, ident, wait)


def _picture(app, folder, url, card, ident, wait):
    import time
    from gamelab.paths import ensure_outside_repo
    name = digest(card)
    path = out_root(app) / folder / f"{name}.webp"
    mk = _maker(app)

    def ready():
        if ident:
            _forget_old(app, folder, ident, name)
        return "ready", f"{url}/{name}.webp"
    if path.is_file():
        return ready()
    with mk.lock:
        got = mk.state.get(str(path))
        if got is not None and got != "drawing" and time.time() - mk.failed_at.get(str(path), 0) > RETRY_SECONDS:
            got = None  # it failed a while ago: draw it again
        if got is None:
            if path.is_file():  # it was finished between the look above and the lock
                return ready()
            mk.state[str(path)] = got = "drawing"
            ensure_outside_repo(path)
            frames_art = Path(app.art_root)
            tables = mk.tables(tables_path(app), app.art_root)
            mk.jobs[str(path)] = mk.pool.submit(_draw, mk, card, path, frames_art, tables)
        job = mk.jobs.get(str(path))
    if got == "drawing" and wait > 0 and job is not None:
        wait_for([job], timeout=wait)  # outside the maker's lock: the drawing takes it to finish
        if path.is_file():
            return ready()
        with mk.lock:
            got = mk.state.get(str(path), "drawing")
    return ("drawing", None) if got == "drawing" else ("failed", got)


def _draw(mk, card, path, art_root, tables):
    """Runs on the background thread; the card and the tables are plain data (no database is touched here). The drawer
    writes a PNG beside `path`, which is saved as WebP and removed."""
    try:
        from PIL import Image
        from tools import card_tables, share_card
        frames = card_tables.frames(art_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        png, tmp = path.with_name(f"{path.stem}.{mk.tmp}.png"), path.with_name(f"{path.name}.{mk.tmp}.tmp")
        share_card.draw(card, png, art_root, frames, tables)
        try:
            with Image.open(png) as img:
                img.save(tmp, "WEBP", quality=80, method=4)
            os.replace(tmp, path)
            path.with_suffix(".png").unlink(missing_ok=True)  # the same team's picture from before WebP
        finally:
            png.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
        with mk.lock:
            mk.state.pop(str(path), None)
    except Exception as ex:  # noqa: BLE001 - the page says so; the next load may try again after the state is cleared
        with mk.lock:
            mk.state[str(path)] = f"error: {type(ex).__name__}: {ex}"
            mk.failed_at[str(path)] = __import__("time").time()


def served(app, account, name):
    """The file of `/modes-card/<account>/<name>.webp`, or None: the account must be a listed folder and the name a digest."""
    from gamelab.web import modes
    root = getattr(app, "modes_root", None)
    if root is None or account not in modes.accounts(root):
        return None
    return _served(app, account, name)


def served_stage(app, name):
    """The file of `/stage-card/<name>.webp`, or None."""
    if getattr(app, "cards_root", None) is None and app.art_root is None:
        return None
    return _served(app, STAGE_FOLDER, name)


def _served(app, folder, name):
    if not DIGEST.match(name):
        return None
    path = out_root(app) / folder / f"{name}.webp"
    return path if path.is_file() and not path.is_symlink() else None
