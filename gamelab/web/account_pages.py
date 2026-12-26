"""HTML of the account view (WEB-2 step 9): `/account` and the "My account" section of `/hero/<id>`, from the cache only.

Why: `tools.web account` stores each roster hero as the engine builds it at the first tick of a one-hero battle under one
attribute rule (gamelab/web/account.py). These pages show those rows. They compute nothing and never load lupa or the
host. Every sentence follows the stored rows and meta: the rule, the counts of equal and compared powers, the login time.
The page labels the numbers "at battle start under rule R" and shows `fixed_attribs` beside `attribs`. An account row
holds no uid and no name; the hero name comes from the `heroes` table.
"""
import datetime

from gamelab.web import account, hero_pages
from gamelab.web.pages import e, layout

COMMAND = "`.venv/bin/python -m tools.web account CAPTURES...`"


def load(db):
    """({hero: row dict}, meta dict of the `account_*` keys); no rows for a missing table or rows of another version
    (`account.read_rows`)."""
    state, rows, meta = account.read_rows(db)
    return rows, meta


def old_rows(app, title, meta):
    """The page for rows of another version: one sentence naming the version and the command, no table."""
    have = e(meta.get("account_version") or "unknown")
    return layout(title, f'<p class="muted">The cache\'s account rows are of version {have}; this code reads version '
                  f'{account.ACCOUNT_VERSION}: run {e(COMMAND)}.</p>', app.banners)


def played_text(rows, meta):
    """The sentence on whether the engine played each hero at the login's level, season level and quality. A value that
    is missing on either side counts as different."""
    def differs(r, key):
        a, b = r.get(key), (r.get("played") or {}).get(key)
        return a is None or b is None or a != b
    n_l, n_e, n_q = (sum(1 for r in rows.values() if differs(r, k)) for k in ("level", "epLevel", "quality"))
    n = sum(1 for r in rows.values() if any(differs(r, k) for k in ("level", "epLevel", "quality")))
    if not n:
        return "The engine played every hero at the login's level, season level and quality."
    return (f"Under rule {e(meta.get('account_rule', '?'))} the engine played {n} of {len(rows)} heroes at another level, season "
            f"level or quality than the login's (level {n_l}, season level {n_e}, quality {n_q} differ); power and attributes "
            "are for the played values.")


def login_time(meta, key="account_login_ms"):
    try:
        return datetime.datetime.fromtimestamp(int(meta[key]) / 1000, datetime.timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC")
    except (KeyError, ValueError, OverflowError, OSError):
        return "unknown"


def label_of(rule, meta):
    return f"at battle start under rule {e(meta.get('account_rule', '?'))}"


def stale_note(app, meta):
    """A sentence when the rows were made on another pack or engine than the cache's."""
    have = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('pack_hash', 'engine_digest')"))
    if (meta.get("account_pack") and have.get("pack_hash") not in (None, meta["account_pack"])) or (
            meta.get("account_engine") and have.get("engine_digest") not in (None, meta["account_engine"])):
        return '<p class="muted">These rows were made with another pack or engine than the cache\'s: run the command again.</p>'
    return ""


def no_rows(app, title):
    return layout(title, f'<p class="muted">The cache has no account rows: run {e(COMMAND)}.</p>', app.banners)


def equal_text(row, use_ep):
    if row["equal"] is None:
        return "not compared" if use_ep else "-"
    if row["equal"]:
        return "equal"
    return "off by one at a ceil boundary" if row.get("boundary") else "differs"


def source_text(meta):
    """Where the parts of the battle came from: the stored server times and which one the parts follow."""
    login, tpl = login_time(meta), login_time(meta, "account_template_ms")
    if meta.get("account_parts_from") == "login":
        return f"The levels, equipment, camp talents and camp pets come from the login of {e(login)}."
    return (f"The levels come from the login of {e(login)}; the equipment, camp talents, camp pets, magic talents and "
            f"artifacts come from the account's stage battle template of {e(tpl)}.")


def account_page(app, query):
    state, rows, meta = account.read_rows(app.db)
    if state == "old":
        return old_rows(app, "My roster", meta)
    if state == "none":
        return no_rows(app, "My roster")
    heroes = hero_pages.load_heroes(app.db)
    use_ep = meta.get("account_use_ep") == "1"
    compared = [r for r in rows.values() if r["equal"] is not None]
    equal = sum(1 for r in compared if r["equal"])
    if use_ep:
        season = (f"Season power: the engine equals the login's recorded value for {equal} of {len(compared)} compared heroes"
                  f" ({len(rows) - len(compared)} not compared: no recorded value).")
        edge = sum(1 for r in compared if r.get("boundary"))
        if edge:
            season += f" {edge} of the differences are one, with the value before the ceil within 0.01 of an integer."
    else:
        season = "Season power is not compared: this rule does not use season growth."
    sort = hero_pages.first(query, "sort")
    key = {"level": lambda r: r["level"] or 0, "season": lambda r: r["epLevel"] or 0,
           "quality": lambda r: r["quality"] or 0}.get(sort, lambda r: r["power"] or 0)
    ordered = sorted(rows.values(), key=lambda r: (-key(r), r["hero"]))
    body_rows = []
    for r in ordered:
        h = heroes.get(r["hero"])
        name = f'<a href="/hero/{int(r["hero"])}">{e(hero_pages.hero_label(h))}</a>' if h else e(f"hero {int(r['hero'])}")
        body_rows.append(
            f'<tr data-hero="{int(r["hero"])}"><td>{name}</td><td class="n">{int(r["quality"] or 0)}</td><td class="n">{int(r["level"] or 0)}</td>'
            f'<td class="n">{int(r["epLevel"] or 0)}</td><td class="n">{e(hero_pages.fmt_power(r["power"]))}</td>'
            f'<td class="n">{e(hero_pages.fmt_power(r["epGs"] or None))}</td><td>{e(equal_text(r, use_ep))}</td></tr>')

    def head(text, name):
        return f'<a href="/account?sort={name}">{e(text)}</a>'
    named = f'<p>Account: {e(meta["account_name"])}.</p>' if meta.get("account_name") else ""
    body = (f'{named}<p>{len(rows)} heroes of the account, each played alone {label_of(None, meta)}. '
            f'{e(season)}</p><p>{source_text(meta)} {played_text(rows, meta)}</p>{stale_note(app, meta)}'
            '<p class="muted">Power and attributes are the engine\'s, for the levels the engine played, equipment, camp talents, '
            'camp pets, magic talents and artifacts; they are not the grid of the hero pages. Recorded season power is the '
            'login\'s <code>epGs</code>.</p>'
            f'<table><tr><th>Hero</th><th class="n">{head("Quality", "quality")}</th><th class="n">{head("Level", "level")}</th>'
            f'<th class="n">{head("Season level", "season")}</th><th class="n">{head("Power", "power")} (engine)</th>'
            f'<th class="n">Recorded season power</th><th>Match</th></tr>{"".join(body_rows)}</table>')
    return layout("My roster", body, app.banners)


def account_section(app, h):
    """The "My account" section of the hero page of profile `h`: '' when the hero has no account row."""
    state, rows, meta = account.read_rows(app.db)  # a version 5 file has no account table; rows of another version are not shown
    if state == "old":
        return (f'<h2>On my account</h2><p class="muted">The cache\'s account rows are of another version than this code reads: run '
                f"{e(COMMAND)}.</p>")
    r = rows.get(h["id"]) if state == "ok" else None
    if r is None:
        return ""
    attrs = hero_pages.load_attrs(app.db)
    keys = sorted({k for k in list(r["fixed_attribs"]) + list(r["attribs"])
                   if r["fixed_attribs"].get(k) or r["attribs"].get(k)}, key=lambda k: hero_pages.order_key(attrs, k))
    lines = "".join(
        f'<tr><td>{hero_pages.attr_link(attrs, k)}</td>'
        f'<td class="n">{e(hero_pages.attr_format(attrs, k, r["fixed_attribs"].get(k)))}</td>'
        f'<td class="n">{e(hero_pages.attr_format(attrs, k, r["attribs"].get(k)))}</td></tr>' for k in keys)
    use_ep = meta.get("account_use_ep") == "1"
    recorded = f", recorded season power {e(hero_pages.fmt_power(r['epGs'] or None))} ({e(equal_text(r, use_ep))})" if use_ep else ""
    return (f'<h2>On my account</h2><p>Quality {int(r["quality"] or 0)}, level {int(r["level"] or 0)}, season level '
            f'{int(r["epLevel"] or 0)} at the login of {e(login_time(meta))}: power {e(hero_pages.fmt_power(r["power"]))} {label_of(None, meta)}{recorded}. '
            f'<a href="/account">All heroes</a>.</p>{stale_note(app, meta)}'
            f'<table><tr><th>Attribute</th><th class="n">fixed_attribs</th><th class="n">attribs {label_of(None, meta)}</th></tr>'
            f'{lines}</table>')
