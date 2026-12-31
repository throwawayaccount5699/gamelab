"""The account view (WEB-2 step 9): `/account` and what `/heroes` and `/hero/<id>` say of the account, as plain data from the cache.

Why: `tools.web account` stores each roster hero as the engine builds it at the first tick of a one-hero battle under one
attribute rule (gamelab/web/account.py). These pages show those rows. They compute nothing and never load lupa or the
host. Every sentence follows the stored rows and meta: the rule, the counts of equal and compared powers, the login time.
The hero page shows `fixed_attribs` beside `attribs`, at battle start under rule R. An account row
holds no uid and no name; the hero name comes from the `heroes` table.

`account_doc` escapes nothing; webui/src/pages/Account.jsx draws it. What changed comes from the login list of the cache (`levels.load`), the
hired heroes from the account's roster file (`modes.read_roster`), which can be of a newer login than the cache.
"""
import datetime

from gamelab.web import account, board, hero_pages, levels, modes, upgrades

TITLE = "My roster"
COMMAND = "`.venv/bin/python -m tools.web account CAPTURES...`"
# the columns: `?sort=`, the heading and the key of a stored row; a name is sorted from A, a number from the highest
COLUMNS = (("name", "Hero", None), ("quality", "Quality", "quality"), ("level", "Level", "level"), ("season", "Season level", "epLevel"),
           ("power", "Power", "power"))
STRONGEST = 5  # as many as a team has
SORTS = {name: key for name, _label, key in COLUMNS}


def load(db):
    """({hero: row dict}, meta dict of the `account_*` keys); no rows for a missing table or rows of another version
    (`account.read_rows`)."""
    state, rows, meta = account.read_rows(db)
    return rows, meta


def played_facts(rows):
    """How many heroes the engine played at another level, season level or quality than the login's: `differ` in any, then in each. A
    value that is missing on either side counts as different."""
    def differs(r, key):
        a, b = r.get(key), (r.get("played") or {}).get(key)
        return a is None or b is None or a != b
    keys = {"level": "level", "season_level": "epLevel", "quality": "quality"}
    return {"differ": sum(any(differs(r, k) for k in keys.values()) for r in rows.values()),
            **{name: sum(differs(r, k) for r in rows.values()) for name, k in keys.items()}}


def time_text(ms):
    return "unknown" if ms is None else datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def stored_ms(meta, key="account_login_ms"):
    """A stored server time in ms, None when there is none or it is no time."""
    try:
        ms = int(meta[key])
        time_text(ms)
        return ms
    except (KeyError, ValueError, OverflowError, OSError):
        return None


def login_time(meta):
    return time_text(stored_ms(meta))


def is_stale(app, meta):
    """Whether the rows were made on another pack or engine than the cache's."""
    have = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('pack_hash', 'engine_digest')"))
    return any(meta.get(mine) and have.get(key) not in (None, meta[mine])
               for mine, key in (("account_pack", "pack_hash"), ("account_engine", "engine_digest")))


def match(row):
    """How the engine's season power stands to the login's recorded value. A difference of one is read from the two values: a row stored by
    older code calls only some of them `boundary`."""
    if row["equal"] is None:
        return "not compared"
    if row["equal"]:
        return "equal"
    return "off by one" if row["power"] is not None and abs(round(row["power"]) - row["epGs"]) == 1 else "differs"


def match_text(word):
    return "off by one at a ceil boundary" if word == "off by one" else word


def _named(names, hero):
    """The id, the name and whether there is a page of it."""
    return {"id": int(hero), "name": hero_pages.hero_label(names[hero]) if hero in names else f"hero {int(hero)}", "page": hero in names}


def _ordered(rows, names, sort, desc):
    """The rows in the order asked for; equal ones by id, and a hero without the value last in both directions."""
    if sort == "name":
        found = sorted(rows, key=lambda r: r["hero"])
        return sorted(found, key=lambda r: _named(names, r["hero"])["name"].casefold(), reverse=desc)
    key = SORTS[sort]
    return sorted(rows, key=lambda r: (not r[key], -(r[key] or 0) if desc else r[key] or 0, r["hero"]))


def columns(sort, desc):
    """The heads of the table. A press on the sorted one turns it round; any other starts in its own direction."""
    def link(name):
        turned = not desc if name == sort else name != "name"
        return f"/account?sort={name}&desc={int(turned)}#heroes"
    return [{"key": name, "label": label, "order": ("descending" if desc else "ascending") if name == sort else None, "href": link(name)}
            for name, label, _key in COLUMNS]


def changes(app, names):
    """What the newest stored login has that the one before had not, one row for each step from one value to another; None without a login list.
    `before` is None when there is only one login."""
    lv = levels.load(app.db)
    if lv is None:
        return None
    at, new = lv.logins[-1][0], lv.newest
    if len(lv.logins) < 2:
        return {"before": None, "at": upgrades._day(at / 1000), "heroes": 0, "new": [], "steps": []}
    before, _folder, old = lv.logins[-2]
    steps, moved = {}, set()
    for hero in sorted(set(new) & set(old)):
        for key in ("quality", "level", "epLevel"):
            a, b = old[hero][key], new[hero][key]
            if a != b:
                steps.setdefault((key, a, b), []).append(_named(names, hero))
                moved.add(hero)
    words, tiers = {key: label for _name, label, key in COLUMNS}, hero_pages.quality_names(app.db)
    said = lambda key, v: tiers.get(v, str(v)) if key == "quality" else str(v)  # noqa: E731
    return {"before": upgrades._day(before / 1000), "at": upgrades._day(at / 1000), "heroes": len(moved),
            "new": [_named(names, h) for h in sorted(set(new) - set(old))],
            "steps": [{"what": words[key], "from": said(key, a), "to": said(key, b), "heroes": who} for (key, a, b), who in sorted(steps.items(), key=lambda x: (
                [k for _name, _label, k in COLUMNS].index(x[0][0]), x[0]))]}


def hired(roster, names, now):
    """The hired heroes of the roster file, the first to go first; None without a file. `until` is None when the length of a hire is not known."""
    if roster is None:
        return None
    ends = {h: roster["hire_days"] and start + roster["hire_days"] * modes.HIRE_DAY_SECONDS for h, start in roster["hired"].items()}
    over = {h for _kind, h in modes.team_problem_list(roster["hired"], roster, now)}  # the client's own rule
    return [{**_named(names, h), "until": end and upgrades._day(end), "over": h in over} for h, end in sorted(ends.items(), key=lambda x: (x[1] or 0, x[0]))]


def _file(app, meta):
    """The roster file of the cache's account, or None."""
    root, name = getattr(app, "modes_root", None), meta.get("account_name")
    return modes.read_roster(root, name) if root and name else None


def _age(app, meta, file, now, more=()):
    """`upgrades.fresh` of a page that shows the hero list and, with a `file`, the hired heroes; `more` are further reasons."""
    login, newest = stored_ms(meta), upgrades.latest_login(app, meta.get("account_name"))
    sources = [("hero list", login, "Read anew after a login, when Upgrades or Modes is opened.")]
    warning = ("Your newest login is not known, so your heroes may have changed." if newest is None or login is None else
               "You have logged in since, so your heroes may have changed." if login < newest else None)
    login_said, warning = warning, warning and "Your heroes may have changed."  # the fold says why
    if not file:
        more = [("hired", "The list of hired heroes could not be read, so a hired hero may stand here as your own."), *more]
        warning = warning or more[0][1]
    else:
        sources.append(("list of hired heroes", file["login_ms"], "Read anew after a login, when Upgrades or Modes is opened."))
    return upgrades.fresh(app, sources, now, warning, ([("login", login_said)] if login_said else []) + list(more))


NOT_OWNED = {"state": "not", "text": "Not owned"}


def known(app, names):
    """What the pages of the heroes say of the account: its `label`, how `fresh` that is, and `own`, {hero: `state` (`owned` or `hired`), `text`,
    and of an owned one `quality`, `level`, `season_level`}. None while no hero row of an account can be read."""
    from gamelab.web import home, modes_pages
    state, rows, meta = account.read_rows(app.db)
    if state != "ok":
        return None
    now, file = modes_pages._now(app), _file(app, meta)
    own = {h["id"]: NOT_OWNED if h["over"] else {"state": "hired", "text": f"Hired until {h['until']}" if h["until"] else "Hired"}
           for h in hired(file, names, now) or []}
    tiers = hero_pages.quality_names(app.db)
    for hero, r in rows.items():
        q, level = int(r["quality"] or 0), int(r["level"] or 0)
        own[hero] = own.get(hero) or {"state": "owned", "text": f"{tiers.get(q, f'Quality {q}')}, level {level}", "quality": q, "level": level,
                                      "season_level": int(r["epLevel"] or 0)}
    return {"label": home._label(meta.get("account_name") or None), "fresh": _age(app, meta, file, now), "own": own}


def roster_facts(app, rows, meta, sort, desc):
    """The heroes in the order of `sort`, how old they are, and what is known of how their numbers were made. `strongest`: the team of the
    `STRONGEST` with the most power, whatever the order."""
    from gamelab.web import home, modes_pages, today
    now, name, file = modes_pages._now(app), meta.get("account_name") or None, _file(app, meta)
    names, labels = hero_pages.load_heroes(app.db), hero_pages.quality_names(app.db)
    hires = hired(file, names, now)
    rows = {hero: r for hero, r in rows.items() if hero not in {h["id"] for h in hires or () if h["over"]}}  # as `known`: an ended hire is not owned
    matches = {hero: match(r) for hero, r in rows.items()}
    count = list(matches.values()).count
    drawn = {h["id"]: h for h in today.heroes(app, sorted({int(h) for h in rows} | {h["id"] for h in hires or ()}))}
    best = [r["hero"] for r in _ordered(rows.values(), names, "power", True) if r["power"]][:STRONGEST]
    stale, login = is_stale(app, meta), stored_ms(meta)
    old = [("made", "The power was worked out with another version of the game or of the simulator than the site holds.")] if stale else []
    return {"account": name, "label": home._label(name), "rule": str(meta.get("account_rule", "?")), "sort": sort, "desc": desc,
            "columns": columns(sort, desc), "fresh": _age(app, meta, file, now, old),
            "login": time_text(login), "template": time_text(stored_ms(meta, "account_template_ms")),
            "parts_from": "login" if meta.get("account_parts_from") == "login" else "template",
            "season": {"equal": count("equal"), "compared": len(rows) - count("not compared"), "not_compared": count("not compared"),
                       "off_by_one": count("off by one")} if meta.get("account_use_ep") == "1" else None,
            "played": played_facts(rows), "stale": stale, "changes": changes(app, names),
            "hired": hires and [{**h, "face": drawn[h["id"]]["face"]} for h in hires],
            "strongest": [{**drawn[h], "name": _named(names, h)["name"]} for h in best], "heroes": [{
                **_named(names, r["hero"]), "face": drawn[r["hero"]]["face"], "hired": r["hero"] in {h["id"] for h in hires or ()}, "quality": int(r["quality"] or 0), "quality_name": labels.get(r["quality"]),
                "level": int(r["level"] or 0), "season_level": int(r["epLevel"] or 0),
                "power": None if r["power"] is None else round(r["power"]), "power_text": None if r["power"] is None else board.short(round(r["power"])),
                "recorded": round(r["epGs"]) if r["epGs"] else None, "match": matches[r["hero"]]} for r in _ordered(rows.values(), names, sort, desc)]}


def account_doc(app, query):
    """The document of `/account`: `roster` is None unless `state` is `ok`; `sort` and `desc` are the order that is shown, whatever was asked for."""
    state, rows, meta = account.read_rows(app.db)
    sort, asked = hero_pages.first(query, "sort"), hero_pages.first(query, "desc")
    sort = sort if sort in SORTS else "power"
    desc = asked == "1" if asked in ("0", "1") else sort != "name"
    return {"page": "Account", "title": TITLE, "banners": [] if state == "ok" else app.banners, "props": {
        "state": state, "command": COMMAND.strip("`"),
        "version": {"stored": meta.get("account_version") or "unknown", "read": str(account.ACCOUNT_VERSION)} if state == "old" else None,
        "roster": roster_facts(app, rows, meta, sort, desc) if state == "ok" else None}}


def hero_facts(app, attrs, hero, known):
    """The account's copy of `hero` for its page. `state`: `owned`, `hired`, `not`, `unknown` (no rows of an account) or `old` (rows of another
    version than this code reads). `copy` is what the row holds, None without one; `known` is `known(app, ...)`."""
    state, rows, meta = account.read_rows(app.db)  # a version 5 file has no account table; rows of another version are not shown
    if state != "ok":
        return {"state": "old" if state == "old" else "unknown", "text": None, "copy": None, "command": COMMAND.strip("`")}
    r, own, names = rows.get(hero), known["own"].get(hero, NOT_OWNED), hero_pages.quality_names(app.db)
    copy = None
    if r is not None and own["state"] != "not":
        keys = sorted({k for k in [*r["fixed_attribs"], *r["attribs"]] if r["fixed_attribs"].get(k) or r["attribs"].get(k)},
                      key=lambda k: hero_pages.order_key(attrs, k))
        values = [{"name": hero_pages.attr_label(attrs, k)[0], "id": hero_pages.anchor(k), "own": hero_pages.attr_number(attrs, k, r["fixed_attribs"].get(k)),
                   "battle": hero_pages.attr_number(attrs, k, r["attribs"].get(k)), "named": hero_pages.has_name(attrs, k)} for k in keys]
        copy = {"quality": int(r["quality"] or 0), "quality_name": names.get(r["quality"]), "level": int(r["level"] or 0), "season_level": int(r["epLevel"] or 0),
                "power": hero_pages.attr_number(attrs, "power", r["power"]), "login": login_time(meta), "rule": str(meta.get("account_rule", "?")),
                "recorded": hero_pages.fmt_power(r["epGs"] or None) if meta.get("account_use_ep") == "1" else None, "match": match_text(match(r)),
                "stale": is_stale(app, meta), "values": [{k: v for k, v in x.items() if k != "named"} for x in values if x["named"]],
                "unnamed": [{k: v for k, v in x.items() if k != "named"} for x in values if not x["named"]]}
    return {"state": own["state"], "text": own["text"], "copy": copy, "command": COMMAND.strip("`")}
