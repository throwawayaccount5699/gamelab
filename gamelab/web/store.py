"""The site cache: one SQLite file `site.db` in the work folder's `web/` folder (WEB-1 step 5).

Why: the enemy lineup of a stage needs the engine (about 6 minutes for every stage) and the English names need the
language table; both are built once per pack and read by every page. `PRAGMA user_version` is 1 and the journal mode
is WAL, so a reader (`serve`) and the builder run at once. Every path goes through `ensure_outside_repo`.

Tables: `meta` (key, value: pack_hash, engine_digest, probe_version, built_at, language), `stages`, `enemies`
(stage, json), `names` (kind `unit`, `artifact`, or for heroes `faction`, `job`, `rarity`, `quality`; id, name,
status, codename), `coverage` (kind, status, n) and `replays` (battle_key, engine_digest, pack_hash, kind, result,
damage, battle_secs, at). `replays` is never cleared by `clear_build`: replay outcomes are not rebuilt from the pack.
Version 2 (WEB-2) adds the hero tables `heroes` (id, json), `hero_stats` (hero, quality, json) and `attrs` (key, json);
`open_store` upgrades a version-1 file in place, in one transaction, and every existing row stays.
Version 3 (WEB-2 step 8) adds `hero_skills` (hero, json: the skill rows of a hero, both text variants, and its season
skills) and `glossary` (key, json: kind, table, pic, text). The cache holds the client's rich text, never HTML.
Version 4 (WEB-3 step 4) adds `synergy` (key, json: `summary`, and one `pool/<12 hex of sha256 of the sorted hero ids>`
per pool, as `tools.synergy` computed them from the history store, which is read-only). It depends on no pack or engine.
Version 5 (WEB-4 step 6) adds the lore part: `lore_docs` (kind, id, parent, ord, json: kinds `chapter`, `line`, `hero`,
`group`, `text`, `item`, `case`) and `lore_plots` (plot, chapter, kind, json: the head, dialogue lines and choices of a
plot). Both are rebuilt whole in one transaction by `tools.web build --part lore`; the lore link keys are `lore_docs`
rows of kind `link` (the part never writes `glossary`).
Version 6 (WEB-2 step 9) adds `account` (hero, json: one probed roster hero of the account, see gamelab/web/account.py) and
its meta keys `account_*`. It is written by `tools.web account`, not by `build`; it depends on the pack and the engine, so
a rebuild of another pack clears it with the rest, and a `--rebuild` of the same pack keeps it (`clear_build(keep_account)`).
Version 7 (WEB-5 step 1) adds `search`, one FTS5 table (kind, url, title, body) over the site's English text, and its meta
keys `search_*`. `tools.web build` rebuilds it whole at the end (gamelab/web/search.py); it depends on no pack or engine.
A SQLite without FTS5 makes the upgrade (and the creation of a new file) raise `StoreError` and leave an existing file as it was.
A version 1 to 6 file is upgraded in place only by a command that writes (`build`; `account` once it has measured);
`serve`, `check` and the usage checks open it with `upgrade=False` and leave it as it is (a version 1 to 4 file still becomes
5, a file at 5, 6 or 7 is not touched). A version above 7 is refused.
"""
import sqlite3
from pathlib import Path

from gamelab.paths import ensure_outside_repo

VERSION = 7
SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE stages (stage INTEGER PRIMARY KEY, season INTEGER, line INTEGER, number INTEGER, kind TEXT, side TEXT,
                     side_tag TEXT, grp INTEGER, rule INTEGER, chapter INTEGER);
CREATE TABLE enemies (stage INTEGER PRIMARY KEY, json TEXT NOT NULL);
CREATE TABLE names (kind TEXT, id INTEGER, name TEXT, status TEXT, codename TEXT, PRIMARY KEY (kind, id));
CREATE TABLE coverage (kind TEXT, status TEXT, n INTEGER, PRIMARY KEY (kind, status));
CREATE TABLE replays (battle_key TEXT, engine_digest TEXT, pack_hash TEXT, kind TEXT, result INTEGER, damage REAL,
                      battle_secs REAL, at TEXT);
"""
HERO_SCHEMA = """
CREATE TABLE heroes (id INTEGER PRIMARY KEY, json TEXT NOT NULL);
CREATE TABLE hero_stats (hero INTEGER, quality INTEGER, json TEXT NOT NULL, PRIMARY KEY (hero, quality));
CREATE TABLE attrs (key TEXT PRIMARY KEY, json TEXT NOT NULL);
"""
SKILLS_SCHEMA = """
CREATE TABLE hero_skills (hero INTEGER PRIMARY KEY, json TEXT NOT NULL);
CREATE TABLE glossary (key TEXT PRIMARY KEY, json TEXT NOT NULL);
"""
SYNERGY_SCHEMA = """
CREATE TABLE synergy (key TEXT PRIMARY KEY, json TEXT NOT NULL);
"""
LORE_SCHEMA = """
CREATE TABLE lore_docs (kind TEXT, id TEXT, parent TEXT, ord INTEGER, json TEXT NOT NULL, PRIMARY KEY (kind, id));
CREATE INDEX lore_docs_parent ON lore_docs (kind, parent, ord);
CREATE TABLE lore_plots (plot INTEGER PRIMARY KEY, chapter INTEGER, kind TEXT, json TEXT NOT NULL);
"""
ACCOUNT_SCHEMA = """
CREATE TABLE account (hero INTEGER PRIMARY KEY, json TEXT NOT NULL);
"""
SEARCH_SCHEMA = """
CREATE VIRTUAL TABLE search USING fts5(kind UNINDEXED, url UNINDEXED, title, body,
                                       tokenize='unicode61 remove_diacritics 2', prefix='1 2 3');
"""
STAGE_TABLES = ("stages", "enemies")
HERO_TABLES = ("heroes", "hero_stats", "attrs")
SKILLS_TABLES = ("hero_skills", "glossary")
SYNERGY_TABLES = ("synergy",)
LORE_TABLES = ("lore_docs", "lore_plots")
ACCOUNT_TABLES = ("account",)
SEARCH_TABLES = ("search",)
BUILT = STAGE_TABLES + HERO_TABLES + SKILLS_TABLES + SYNERGY_TABLES + LORE_TABLES + ACCOUNT_TABLES + SEARCH_TABLES + ("names", "coverage")  # what `clear_build` empties; never `replays`
STAGE_KINDS = ("unit", "artifact")  # `names` and `coverage` kinds of the stages part
HERO_KINDS = ("faction", "job", "rarity", "quality")  # and of the heroes part
HERO_META = ("heroes_version", "heroes_grid")
SKILLS_META = ("skills_version", "skills_season")
SYNERGY_META = ("synergy_version", "synergy_store")
LORE_META = ("lore_version",)
ACCOUNT_META = ("account_version", "account_rule", "account_use_ep", "account_login_ms", "account_state", "account_pack",
                "account_engine", "account_template_ms", "account_parts_from", "account_built_at",
                "account_levels")
SEARCH_META = ("search_version", "search_source", "search_built_at")
PARTS = ("stages", "heroes", "skills", "synergy", "lore", "account", "search")


class StoreError(Exception):
    """The file is not ours, or is of another version: the message says what to do."""


def site_dir(path=None):
    """`path`, else `web/` beside the history store (the main work folder's, `tools.history.history_dir`)."""
    if path:
        return ensure_outside_repo(Path(path))
    from tools import history
    return ensure_outside_repo(history.history_dir(cli=True).parent / "web")


def open_store(path=None, create=True, check_same_thread=True, upgrade=True):
    """The open connection to `<site_dir>/site.db`, created with its schema when new. With `upgrade` (the default; the
    commands that write: `build`, and `account` on success) a version 1 to 6 file is upgraded to 7 in place (`upgrade_file`).
    Without it (serve, check, the replay recorder, the usage checks of `build` and `account`) only the steps up to
    version 5 are taken, as before WEB-2 step 9 (a version 1 to 4 file still becomes 5, a new file is created at 5), and
    the steps to 6 and 7 wait for the writer (`upgrade_file`), so a version 5 or 6 file stays as it is and the code of an
    older branch still opens it; the pages treat the tables an older file lacks as no rows. `upgrade=None` (`build`, until its usage checks are
    over) leaves an existing older file exactly as it is; a new file is still created at 5. `StoreError` for any other user_version ("move the file aside"). Callers commit; the journal mode is WAL."""
    folder = site_dir(path)
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    file = folder / "site.db"
    if not create and not file.is_file():
        raise StoreError(f"no site cache at {file}")
    db = sqlite3.connect(str(file), check_same_thread=check_same_thread)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    tables = db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
    if version not in (1, 2, 3, 4, 5, 6, VERSION) and (version or tables):
        db.close()
        raise StoreError(f"{file} has user_version {version}, this code writes {VERSION}: move the file aside")
    db.execute("PRAGMA journal_mode=WAL")
    if not tables:
        try:
            db.executescript("BEGIN;" + SCHEMA + HERO_SCHEMA + SKILLS_SCHEMA + SYNERGY_SCHEMA + LORE_SCHEMA
                             + (ACCOUNT_SCHEMA + SEARCH_SCHEMA if upgrade else "")
                             + f"PRAGMA user_version={VERSION if upgrade else 5};COMMIT;")
        except sqlite3.OperationalError as e:
            if db.in_transaction:
                db.execute("ROLLBACK")
            db.close()
            raise _fts5_error(file, e)
    elif upgrade is not None:
        upgrade_file(db, VERSION if upgrade else 5)
    return db


def upgrade_file(db, to=VERSION):
    """Upgrade an open version 1 to 6 file to version `to` (5, 6 or 7) in one transaction (the DDL and the version go in
    together or not at all); a file already at `to` or above is left alone. Without FTS5 the step to 7 raises `StoreError`
    and the file stays as it was."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (1, 2, 3, 4, 5, 6) or version >= to:
        return
    try:
        db.execute("BEGIN IMMEDIATE")
        for stmt in ((HERO_SCHEMA if version == 1 else "") + (SKILLS_SCHEMA if version <= 2 else "")
                     + (SYNERGY_SCHEMA if version <= 3 else "") + (LORE_SCHEMA if version <= 4 else "")
                     + (ACCOUNT_SCHEMA if to >= 6 and version <= 5 else "")
                     + (SEARCH_SCHEMA if to >= 7 else "")).strip().split(";"):
            if stmt.strip():
                db.execute(stmt)
        db.execute(f"PRAGMA user_version={to}")
        db.execute("COMMIT")
    except BaseException as e:
        if db.in_transaction:
            db.execute("ROLLBACK")
        if isinstance(e, sqlite3.OperationalError):
            raise _fts5_error("the site cache", e) from e
        raise


FTS5_PROBE = "CREATE VIRTUAL TABLE temp._fts5_probe USING fts5(x)"


def require_fts5(db):
    """Raise `StoreError` when this SQLite has no FTS5 module, without touching the file (the probe table is a temp one).
    A command that will write a file of an older version calls it before it does any work, so it fails at once."""
    try:
        db.execute(FTS5_PROBE)
    except sqlite3.OperationalError as e:
        raise _fts5_error("the site cache", e) from e
    db.execute("DROP TABLE temp._fts5_probe")


def _fts5_error(where, error):
    """`StoreError` for a missing FTS5 module (the search table cannot be made); the original error for anything else."""
    if "no such module" in str(error):
        return StoreError(f"{where}: this SQLite has no FTS5 module ({error}), which the search table of version {VERSION} needs")
    return error


def get_meta(db):
    return dict(db.execute("SELECT key, value FROM meta"))


def set_meta(db, **values):
    db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [(k, str(v)) for k, v in values.items()])


def stale(db, **want):
    """[(key, stored, wanted)] for the pack, engine and probe version that differ from the stored ones; [] for a new
    file (no meta) or a match. A key that is not stored yet (the other part has not been built) is not stale."""
    have = get_meta(db)
    return [(k, have[k], str(v)) for k, v in want.items() if k in have and have[k] != str(v)]


def clear_build(db, part=None, keep_synergy=False, keep_account=False):
    """Empty what a build wrote; `replays` stays. `part` `heroes`: the three hero tables, the four hero kinds of `names`
    and `coverage`, and the heroes meta keys. `stages`: `stages`, `enemies`, the `unit` and `artifact` kinds and every
    other meta key except the heroes, skills and synergy ones. `skills`: the two skills tables and the skills meta keys.
    `synergy`: its table and its two meta keys. `lore`: its two tables and its meta key (its `link` rows are in `lore_docs`;
    `glossary` is the skills part's). None:
    everything built, as before; with `keep_synergy` the synergy table and its meta keys stay (the measurement depends on
    no pack or engine, so a rebuild of the other parts keeps it until a new measurement replaces it); likewise `keep_account`
    keeps the `account` table and its `account_*` meta (`build` cannot remake them; the caller passes it only when the pack
    and the engine are unchanged). `account`: its table and its meta keys. `search`: its table and its three meta keys
    (the `stages` clear keeps those keys, like the other parts' ones; the table is no pack's)."""
    if part not in (None, *PARTS):
        raise ValueError(f"unknown part {part!r}")
    with db:
        if part in (None, "heroes"):
            for t in HERO_TABLES:
                db.execute(f"DELETE FROM {t}")
        if part in (None, "skills"):
            for t in SKILLS_TABLES:
                db.execute(f"DELETE FROM {t}")
        if part in (None, "lore"):
            for t in LORE_TABLES:
                db.execute(f"DELETE FROM {t}")
        if part in (None, "search"):
            for t in SEARCH_TABLES:
                db.execute(f"DELETE FROM {t}")
        if part == "account" or (part is None and not keep_account):
            for t in ACCOUNT_TABLES:
                db.execute(f"DELETE FROM {t}")
        if part in (None, "synergy") and not keep_synergy:
            db.execute("DELETE FROM synergy")
        if part in (None, "stages"):
            for t in STAGE_TABLES:
                db.execute(f"DELETE FROM {t}")
        if part is None:
            db.execute("DELETE FROM names")
            db.execute("DELETE FROM coverage")
            keep = (SYNERGY_META if keep_synergy else ()) + (ACCOUNT_META if keep_account else ())
            if keep:
                db.execute(f"DELETE FROM meta WHERE key NOT IN ({','.join('?' * len(keep))})", keep)
            else:
                db.execute("DELETE FROM meta")
            return
        if part == "synergy":
            db.execute(f"DELETE FROM meta WHERE key IN ({','.join('?' * len(SYNERGY_META))})", SYNERGY_META)
            return
        if part == "skills":
            db.execute(f"DELETE FROM meta WHERE key IN ({','.join('?' * len(SKILLS_META))})", SKILLS_META)
            return
        if part == "lore":
            db.execute(f"DELETE FROM meta WHERE key IN ({','.join('?' * len(LORE_META))})", LORE_META)
            return
        if part == "account":
            db.execute(f"DELETE FROM meta WHERE key IN ({','.join('?' * len(ACCOUNT_META))})", ACCOUNT_META)
            return
        if part == "search":
            db.execute(f"DELETE FROM meta WHERE key IN ({','.join('?' * len(SEARCH_META))})", SEARCH_META)
            return
        kinds = HERO_KINDS if part == "heroes" else STAGE_KINDS
        marks = ",".join("?" * len(kinds))
        db.execute(f"DELETE FROM names WHERE kind IN ({marks})", kinds)
        db.execute(f"DELETE FROM coverage WHERE kind IN ({marks})", kinds)
        if part == "heroes":
            db.execute(f"DELETE FROM meta WHERE key IN ({','.join('?' * len(HERO_META))})", HERO_META)
        else:
            keep = HERO_META + SKILLS_META + SYNERGY_META + LORE_META + ACCOUNT_META + SEARCH_META
            db.execute(f"DELETE FROM meta WHERE key NOT IN ({','.join('?' * len(keep))})", keep)
