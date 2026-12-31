"""The local stage browser's commands (WEB-1). `build`, `serve` and `check`.

    .venv/bin/python -m tools.web build [--dir DIR] [--rebuild] [--part stages|heroes|skills|synergy|lore|search|all] [--stage S ...] [--limit N] [--hero ID ...]
    .venv/bin/python -m tools.web check [--dir DIR] [--replay N]
    .venv/bin/python -m tools.web cards [--dir DIR]                 # what the stage and mode pages can show (WEB-13, WEB-14)
    .venv/bin/python -m tools.web export [--dir DIR] [--out DIR] [--jobs N]     # the hosted copy, into WORK/hosting/ (WEB-15)
    .venv/bin/python -m tools.web publish [--dry-run] [--new-key | --forget-old-keys]   # export, upload, probe (WEB-15)
    .venv/bin/python -m tools.web gate invite|list|remove ID|revoke | probe             # the hosted copy's passkeys; ask the real site
    .venv/bin/python -m tools.web takedown [--database]                                 # delete the hosted copy at Cloudflare
    .venv/bin/python -m tools.web account CAPTURES... [--dir DIR] [--uid N] [--account-from ...] [--rule R]
    .venv/bin/python -m tools.web serve [--dir DIR] [--port N] [--build]     # 127.0.0.1 only; GET, HEAD and the replay POST

`build` fills `<main work folder>/web/site.db` (gamelab/web/store.py): every Stage row, the enemy lineup the engine
builds for it (gamelab/web/probe.py) and the English names of every Unit and Fairy row (gamelab/names.py): the
`stages` part, with the `Season` table's names and times (WEB-13, meta key `seasons`). The `heroes` part (WEB-2) stores every hero's profile, its stat grid per quality (the client's own
calculator, gamelab/web/heroes.py) and the attribute rows. `--part` picks one (default all); `--stage` and `--limit`
imply stages, `--hero` implies heroes. It is resumable: stages with a stored lineup and heroes with every quality are
skipped. The `skills` part (WEB-2 step 8) stores every hero's skill rows (both text variants and the season skills) and
the keyword glossary, read from the cache's `heroes` part (`--hero` implies heroes; with `--part skills` it limits the
heroes). The `synergy` part (WEB-3) measures hero uplift and pair synergy from the complete searches in the
history store (`tools.synergy`, opened read-only; no pack or engine) and replaces the `synergy` table; it takes no
`--stage`, `--limit` or `--hero`. The `lore` part (WEB-4) stores the story spine, the dialogue, the hero stories and the
archive (gamelab/web/lore.py, read through the client's own code on a text runtime; it needs the language table) in
`lore_docs` and `lore_plots`, rebuilt whole in one transaction, and keeps its link keys in its own rows; it takes no
`--stage`, `--limit` or `--hero`. The `search` part (WEB-5) makes the full-text index of the site's English text
(gamelab/web/search.py) from the rows already in the cache and replaces the `search` table in one transaction; it reads no
pack or engine, so no staleness gate applies, and it takes no `--stage`, `--limit` or `--hero` (exit 2 before anything is
upgraded or cleared). Every other build that ends with exit 0 or 1 ends by rebuilding the index and printing
`search: D docs in T s`; if that fails it prints one line, keeps the old index and the exit code becomes at least 1.
`--part all` builds stages, heroes, skills, synergy, lore, then search (no history store: one
`synergy: no history store, skipped` line). It prints counts only.

`account` (WEB-2 step 9) probes each hero of the account's roster alone under attribute rule R (default: the stage
battle template's) on the lowest stage of that rule, as the engine builds it at the first tick, and replaces the `account`
table in one transaction (gamelab/web/account.py). The roster is the newest login among CAPTURES (as `tools.lineup`
reads it) and needs a stage battle of the same account there. It needs the `stages` part, and it stores the pack and
engine it ran on. It prints counts only: no uid, name or hero id. Exit 1 when a hero failed twice (the old rows stay); 2
for a usage error, with nothing changed; 3 when the rows were written and some hero's season power is two or more off the
login's (a line on standard error says how many; one off is the last digit of a ceil and no miss, WEB-17). Rows are version 2 (WEB-10): a row's level, season level and quality are the
login's, and `played` holds the unit's. The same transaction stores every login of the account found in CAPTURES and the
account folders (the `roster` command's: `_roster_folders`) as meta key `account_levels` (gamelab/web/levels.py), and the command
prints `levels:` (how often the engine played the login's values) and `logins:` (counts). Exit 1 too when the newest
stored login is not the one the probe used; exit 2 when `msg.Hero` lacks a field the levels reader needs; nothing is
written then. Run it again after a new capture.

`check` (WEB-1, WEB-9, WEB-10) renders every page in process and prints counts. Since WEB-10 it prints a `levels:` line between
`roster:` and `board:`: it renders every saved team's view, derives the expected hero records itself (the stored battle decoded
with the pack's `msg.Hero` class, else the login list) and fails when a tile's level or frame, a `data-levels` tag or a record
differs. It takes about 130 s on the real cache (87 s before). Without a login list it passes only when no tile shows a level.

Exit codes: 0 done; 3 `account` only: written, with a remark; 1 some stage's probe failed twice or a hero's grid raised (counted by error text, left unbuilt); 2 usage, a cache of
another pack, engine or probe version (move the file aside or give `--rebuild`), or a path inside the repository.
GAMELAB_WORK_DIR unset selects the hot-update pack when it exists, as tools/names.py does.
"""
import argparse
import json
import sqlite3
import os
import sys
import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _setup_work():
    global _SET_BY_SETUP
    if "GAMELAB_WORK_DIR" not in os.environ:
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = _SET_BY_SETUP = str(hot)


_SET_BY_SETUP = None  # the value `_setup_work` gave GAMELAB_WORK_DIR, so a user-set one can be told from ours


def _art_root():
    """The decoded pictures (`tools.hero_art`, which writes to `work_dir("art")`): `<GAMELAB_WORK_DIR>/art` when the user set
    it, else the main work folder's `art`, because `_setup_work` may point `work_dir` at the hot-update folder, which holds
    no art."""
    from gamelab.paths import WORK_DIR_NAME, main_checkout
    user = os.environ.get("GAMELAB_WORK_DIR")
    base = Path(user) if user and user != _SET_BY_SETUP else main_checkout().parent / WORK_DIR_NAME
    return base / "art"


def _files(name):
    from gamelab.paths import work_dir
    p = work_dir() / name
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _line(label, counts):
    return f"{label}: en {counts.get('en', 0)}, placeholder {counts.get('placeholder', 0)}, miss {counts.get('miss', 0)}"


def _build_part(args):
    """(part, error): the part to build, `stages`, `heroes`, `skills`, `synergy`, `lore` or `all`, from `--part` and the options that imply
    one."""
    stage_opts = bool(args.stage) or args.limit is not None
    hero_opts = bool(args.hero)
    part = args.part
    if part is None:
        if stage_opts and hero_opts:
            return None, "--stage/--limit and --hero together need --part (stages, heroes, skills, synergy or all)"
        part = "heroes" if hero_opts else "stages" if stage_opts else "all"
    if part in ("heroes", "skills") and stage_opts:
        return None, "--stage and --limit belong to the stages part"
    if part in ("synergy", "lore", "search") and (stage_opts or hero_opts):
        return None, f"the {part} part takes no --stage, --limit or --hero"
    if part == "stages" and hero_opts:
        return None, "--hero belongs to the heroes and skills parts"
    return part, None


def cmd_build(args):
    from gamelab.paths import InsideRepoError
    from gamelab.web import build, store
    part, error = _build_part(args)
    if error:
        print(f"web: {error}", file=sys.stderr)
        return 2
    _setup_work()
    try:
        db = store.open_store(args.dir, upgrade=None)  # a usage error below must leave an older file as it is, whatever its version
    except (store.StoreError, InsideRepoError) as e:
        print(f"web: {e}", file=sys.stderr)
        return 2
    from tools import history, lineup
    want, bad = {}, []
    if part not in ("synergy", "search"):  # these parts stamp no pack or engine, so the staleness gate does not apply to them
        want = {"pack_hash": lineup.pack_hash(), "engine_digest": history.engine_digest()}
        if part in ("stages", "all"):
            want["probe_version"] = build.PROBE_VERSION
        bad = store.stale(db, **want)
    if bad and not args.rebuild:
        for k, have, now in bad:
            print(f"web: the cache was built with another {k} ({have}, now {now}): move the file aside, or --rebuild",
                  file=sys.stderr)
        db.close()
        return 2
    if part == "skills":  # a missing precondition is a usage error: it must clear nothing, so it is checked first
        error = _skills_precondition(args, db, bad, args.rebuild)
        if error:
            print(f"web: {error}", file=sys.stderr)
            db.close()
            return 2
    if part == "lore":  # asked for by name, a missing language table is a usage error: it must clear nothing
        from gamelab import names
        if names.load_table() is None:
            print(f"web: no language table at {names.lang_path()}: the lore part reads English text from it",
                  file=sys.stderr)
            db.close()
            return 2
    if part == "synergy" and _synergy_store() is None:  # a usage error clears nothing, so it is checked before --rebuild
        print(f"web: no history store at {_synergy_store_path()}: nothing to measure", file=sys.stderr)
        db.close()
        return 2
    error = _unknown_ids(args, part)  # --stage and --hero name game ids: a wrong one is a usage error, so it clears nothing
    if error:
        print(f"web: {error}", file=sys.stderr)
        db.close()
        return 2
    try:
        store.upgrade_file(db)  # the usage checks are over: from here the build writes, so an older file becomes version 7
    except store.StoreError as e:  # no FTS5 in this SQLite: nothing was changed (the upgrade is one transaction)
        print(f"web: {e}", file=sys.stderr)
        db.close()
        return 2
    lore_alone = part == "lore" and not any(k in ("pack_hash", "engine_digest") for k, _, _ in bad)
    if args.rebuild and (part in ("synergy", "search") or lore_alone):
        pass  # nothing to clear first: the part reads or measures, then replaces its rows in one transaction (the old rows stay on failure)
    elif args.rebuild:
        # All parts share one pack_hash and engine_digest. A partial clear on a cache of another pack would stamp the new
        # pack on the other part's old rows, so a stale pack or engine clears every part whatever --part says.
        other = [k for k, _, _ in bad if k in ("pack_hash", "engine_digest")]
        if other and part != "all":
            print(f"web: the cache was built with another {' and '.join(other)}: --rebuild clears every part, not only {part}",
                  file=sys.stderr)
        # The synergy rows stay until the measurement replaces them: a failed measurement must not leave an empty table.
        store.clear_build(db, None if part == "all" or other else part, keep_synergy=True, keep_account=not other)
    code = 0
    try:
        if part in ("stages", "all"):
            code = _stages_part(args, db, want)
            if code == 2:
                return 2
        if part in ("heroes", "all"):
            code = max(code, _heroes_part(args, db, want))
        if part in ("skills", "all"):
            code = max(code, _skills_part(args, db, want))
        if part in ("synergy", "all"):
            code = max(code, _synergy_part(args, db, want))
        if part in ("lore", "all"):
            code = max(code, _lore_part(args, db, want))
        if code in (0, 1):  # every build that was not a usage error ends by rebuilding the index
            code = max(code, _search_part(db))
    finally:
        db.close()
    return code


def _unknown_ids(args, part):
    """The error text when `--stage` or `--hero` names an id the game does not have (for the parts that use it), else None.
    It reads the game's tables only when one of the options is given."""
    from gamelab import names
    from gamelab.sim import host
    from gamelab.web import build, clientlua, heroes
    if args.stage and part in ("stages", "all"):
        lua = host.new_runtime()
        host.load(lua)
        stages, _, _ = build.read_sources(lua)
        missing = set(args.stage) - {s["id"] for s in stages}
        if missing:
            return f"no such stage: {sorted(missing)}"
    if args.hero and part in ("heroes", "all"):
        lua, _, _ = clientlua.open_text_runtime(names.load_table())
        missing = set(args.hero) - {h["id"] for h in heroes.hero_rows(lua)}
        if missing:
            return f"no such hero: {sorted(missing)}"
    return None


def _search_part(db):
    """Rebuild the search index (`gamelab.web.search.build_index`) and print `search: D docs in T s`. 0 when done; 1 with one
    line on stderr when it fails: the old index stays unless a rebuild or another pack emptied it first (the build replaces it in one transaction) and so does everything
    the build itself stored (it was committed before this ran)."""
    import time
    from gamelab.web import search
    t = time.perf_counter()
    try:
        counts = search.build_index(db)
    except Exception as e:  # SearchError (CJK), sqlite3.Error, or a stored row a page rule cannot read
        try:
            left = db.execute("SELECT COUNT(*) FROM search").fetchone()[0]
        except sqlite3.Error:
            left = 0
        what = (f"the old index ({left} docs) stays" if left else
                "there is no index now (a rebuild or another pack emptied it first): run `.venv/bin/python -m tools.web build --part search`")
        print(f"search: not rebuilt, {what}: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    print(f"search: {sum(counts.values())} docs in {time.perf_counter() - t:.1f} s")
    return 0


def _synergy_store_path():
    from tools import history
    return history.history_dir(cli=True) / "battles.db"


def _synergy_store():
    """The history store file the synergy part reads, or None when there is none."""
    p = _synergy_store_path()
    return p if p.is_file() else None


def _synergy_part(args, db, want):
    """The synergy part: `tools.synergy` over the history store, read-only. It stamps no pack or engine (it depends on
    neither), so `want` is not stored. Exit 1 when the measurement fails (the old rows stay); no store: skipped."""
    import sqlite3
    from gamelab.web import build
    path = _synergy_store()
    if path is None:
        print("synergy: no history store, skipped")
        return 0
    try:
        n = build.build_synergy(db, [path], out=lambda t: print(t, flush=True))
    except (sqlite3.Error, OSError) as e:
        print(f"web: the synergy measurement failed, the old rows stay: {str(e)[:200]}", file=sys.stderr)
        return 1
    print(f"synergy: {n} pools stored")
    return 0


def _lore_part(args, db, want):
    """The lore part: read the whole story through the client's code (`lore.read_all`), resolve the link keys of the
    texts, then replace the lore tables in one transaction (`build.build_lore`). Reading comes first, so a failure
    leaves the old rows. Prints the `lore --count` lines and the stored row counts. Exit 1 when the client's code or
    a config fails or the text runtime cannot be opened. A missing language table is exit 2 under `--part lore` and one
    skipped line (exit code unchanged) under `all`."""
    from gamelab.web import build, clientlua, lore, skills, store
    from gamelab.names import lang_path
    try:
        lua, text = lore.open_runtime()
    except lore.LoreError as e:
        if args.part != "lore":  # under `all` (or the default) a missing table skips the part, as a missing history store does
            print(f"lore: {e} ({lang_path()}), skipped")
            return 0
        print(f"web: {e} ({lang_path()})", file=sys.stderr)
        return 2
    except (clientlua.ClientError, FileNotFoundError, OSError) as e:
        print(f"web: the client's text runtime could not be opened: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
        return 1
    try:
        data = lore.read_all(lua, text)
        keys = build.lore_link_keys(data)
        found = skills.glossary(lua, text, keys)
        links = {k: skills.glossary_doc(found[k]) for k in keys}
    except (lore.LoreError, clientlua.ClientError, OSError) as e:
        print(f"web: the lore could not be read, the old rows stay: {str(e)[:200]}", file=sys.stderr)
        return 1
    build.reset_lore_if_stale(db, lambda d: store.clear_build(d, "lore"))
    for line in lore.summarize(data):
        print(line, flush=True)
    got = build.build_lore(db, data, links, {**want, "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    print("lore_docs: " + ", ".join(f"{k} {n}" for k, n in sorted(got["docs"].items())) + f" ({sum(got['docs'].values())} rows)")
    print(f"lore_plots: {got['plots']} rows; choice ids no dialogue row names (not stored): {got['choices_unused']}; "
          f"link keys {len(keys)}, stored {got['links']}")
    if "unlisted_summary" in got["docs"]:
        print(f"unlisted: {got['docs'].get('unlisted', 0)} plots stored outside the index (lore_docs kinds unlisted, unlisted_summary)")
    return 0


def _skills_precondition(args, db, bad, rebuild):
    """The error text when `--part skills` cannot run: the cache has no heroes (or the rebuild would clear them because the
    pack or engine changed), or `--hero` names a hero that is not in the cache; None when it can."""
    from gamelab.web import store
    try:
        ids = {r[0] for r in db.execute("SELECT id FROM heroes")}
    except sqlite3.OperationalError:  # a version 1 file has no heroes table (it is not upgraded before the checks)
        ids = set()
    if rebuild and any(k in ("pack_hash", "engine_digest") for k, _, _ in bad):
        ids = set()  # the rebuild of another pack clears every part, the heroes too
    if not ids:
        return ("the skills part reads the heroes part, which has no rows" +
                (" (this rebuild would clear them: the cache is of another pack or engine)" if rebuild and bad else "") +
                ": run `.venv/bin/python -m tools.web build --rebuild --part all` first")
    if args.hero and set(args.hero) - ids:
        return f"no such hero in the cache: {sorted(set(args.hero) - ids)}"
    return None


def _skills_part(args, db, want):
    """The skills part: for each hero of the cache, its skill rows (both text variants) and season skills through the
    client's own helpers on a text runtime; then the glossary of every link key found. Exit 1 when a hero raised or the
    client's code failed."""
    from gamelab import names
    from gamelab.web import build, clientlua, heroes, skills, store
    path = names.lang_path()
    table = names.load_table(path)
    if table is None:
        print(f"web: no language table at {path}: every Han text is status miss")
    lua, ignored, _ = clientlua.open_text_runtime(table)
    text = names.Text(table, ignored)
    try:
        rows = [h for h in heroes.hero_rows(lua)]
        season = skills.pack_season(lua)
        keys = skills.season_keys(lua)
    except clientlua.ClientError as e:
        print(f"web: the client's code failed while reading the heroes and seasons: {str(e)[:200]}", file=sys.stderr)
        return 1
    in_cache = {r[0] for r in db.execute("SELECT id FROM heroes")}
    rows = [h for h in rows if h["id"] in in_cache]
    only = set(args.hero) if args.hero else None
    if only and only - {h["id"] for h in rows}:  # a usage error must not change the cache: nothing is cleared yet
        print(f"web: no such hero: {sorted(only - {h['id'] for h in rows})}", file=sys.stderr)
        return 2
    build.reset_skills_if_stale(db, lambda d: store.clear_build(d, "skills"), season)
    store.set_meta(db, **want, **build.skills_meta(season))
    db.commit()

    def doc_of(h):
        return skills.hero_doc(skills.hero_skills(lua, text, h["id"], season),
                               skills.season_skills(lua, text, h["id"], keys))
    built, total, errors = build.build_skills(db, rows, doc_of, only=only, out=lambda t: print(t, flush=True))
    print(f"skills: {built} of {total} heroes (errors {sum(errors.values())})")
    for msg, n in sorted(errors.items()):
        print(f"  {n} x {msg}")
    docs, _ = build.load_skill_docs(db)
    try:
        texts = skills.doc_texts(docs)
        found, words = skills.link_keys(texts), skills.link_words(texts)
        gl = {k: skills.glossary_doc(v) | ({"word": words[k]} if k in words else {}) for k, v in skills.glossary(lua, text, found).items()}
    except clientlua.ClientError as e:
        print(f"web: the client's code failed while reading the glossary: {str(e)[:200]}", file=sys.stderr)
        return 1
    kinds = build.store_glossary(db, gl)
    print(f"glossary: {len(gl)} entries (tip {kinds.get('tip', 0)}, picture only {kinds.get('picture', 0)}, "
          f"none {kinds.get('none', 0)})")
    store.set_meta(db, built_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    db.commit()
    return 1 if errors else 0


def pack_board(lua, stages, units, fairies):
    """What the pack says the board needs, the one place both the build and the check read it: "art" the parsed meta key
    `art` (`art.art_meta(*build.read_art(...))`), "squares" the one set of squares as {slot text: [col, row]} or None when the
    groups have several sets ("sets" says how many)."""
    from gamelab.web import art, build
    from tools import lineup
    sets = {tuple(sorted(lineup.group_cells(lua, g).items())) for g in sorted({x["grp"] for x in stages})}
    squares = {str(k): list(v) for k, v in next(iter(sets))} if len(sets) == 1 else None
    return {"art": json.loads(art.art_meta(*build.read_art(lua, [u["id"] for u in units], [f["id"] for f in fairies]))),
            "squares": squares, "sets": len(sets)}


def _card_inputs(lua, stages, table):
    """What the two card documents (`card_tables.json`, `card_templates.json`) are read from: the build writes them and
    `check` compares them with the cache's files (WEB-13). `table` is the language table or None."""
    from gamelab import names
    from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
    text = names.Text(table, names.ignored(lua)) if table is not None else None
    captures = work_dir("captures") / "streams"
    if not captures.is_dir():  # as `tools.redraw_cards.main`: the hot-update folder holds no captures
        captures = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
    return {"text": text, "work": work_dir(), "rules": sorted({s["rule"] for s in stages}), "captures": captures}


def _stages_part(args, db, want):
    from gamelab import names
    from gamelab.web import build, probe, store
    from gamelab.sim import host
    from tools import lineup, stage_lines
    from tools.modes import quiet

    def new_runtime():
        lua = host.new_runtime()
        host.load(lua)
        probe.install(lua)
        return lua

    def run_probe(lua, grp, rule):
        with quiet():
            return probe.enemies(lua, grp, rule)

    lua = host.new_runtime()
    host.load(lua)
    stages, units, fairies = build.read_sources(lua)
    known = {s["id"] for s in stages}
    only = None
    if args.stage:
        only = set(args.stage)
        if only - known:  # `cmd_build` has checked this already (`_unknown_ids`); kept for a direct caller
            print(f"web: no such stage: {sorted(only - known)}", file=sys.stderr)
            return 2
    catalogs = {s: stage_lines.load_catalog(s, lua) for s in sorted({x["season"] for x in stages})}
    store.set_meta(db, **want)
    db.commit()
    stored, total, errors = build.build_stages(db, stages, catalogs, run_probe, new_runtime, only=only, limit=args.limit,
                                               out=lambda t: print(t, flush=True))
    print(f"enemy lineups: {stored} of {total} stages (errors {sum(errors.values())})")
    for text, n in sorted(errors.items()):
        print(f"  {n} x {text}")
    pack = pack_board(lua, stages, units, fairies)
    if pack["squares"] is not None:  # MEASURED 2026-12-16: one set of 13 squares for all 10,825 groups; the board draws it
        store.set_meta(db, squares=json.dumps(pack["squares"]))
    else:
        store.set_meta(db, squares="")
        print(f"web: the groups have {pack['sets']} sets of squares, not one: the board draws none")
    path = names.lang_path()
    table = names.load_table(path)
    if table is None:
        print(f"web: no language table at {path}: every Han name is status miss")
    text = names.Text(table, names.ignored(lua) if table is not None else ())
    for kind, rows, files, label in (("unit", units, _files("hero_names.json"), "unit names"),
                                     ("artifact", fairies, _files("artifact_names.json"), "artifact names")):
        counts = build.store_names(db, kind, build.name_rows(kind, rows, text if table is not None else None, files))
        print(_line(label, counts))
        other = sum(n for s, n in counts.items() if s not in ("en", "placeholder", "miss"))
        if other:
            print(f"  ({other} {kind}s with no Han name: empty or plain)")
    zones = build.read_zone_groups(lua)
    zones_ok = build.store_zone_groups(db, zones, text if table is not None else None)
    season_rows, main_season = build.read_seasons(lua)
    seasons_ok = build.store_seasons(db, season_rows, main_season, text if table is not None else None)
    mode_rows = build.read_mode_names(lua)
    build.store_mode_names(db, mode_rows, text if table is not None else None)  # WEB-12: failure keeps the old key
    stage_fields = build.read_stage_fields(lua, mode_rows, pack["squares"])
    if stage_fields is not None:  # as the mode names
        store.set_meta(db, stage_fields=json.dumps(stage_fields, sort_keys=True))
    got = _card_inputs(lua, stages, table)  # WEB-12: the config tables of the card pictures, for a server that loads no lupa
    build.store_card_tables(store.site_dir(args.dir) / "card_tables.json", lua, got["text"], got["work"], rules=got["rules"])
    build.store_card_templates(store.site_dir(args.dir) / "card_templates.json", got["work"], got["captures"])
    from gamelab.web import art
    store.set_meta(db, art=json.dumps(pack["art"], sort_keys=True))
    stored_art = json.loads(store.get_meta(db)["art"])
    print("art: " + ", ".join(f"{kind} {sum(1 for v in stored_art[kind].values() if v)} of {len(stored_art[kind])}"
                              for kind in art.KINDS) + f", level base {pack['art']['level_base']}")
    store.set_meta(db, language=str(path) if table is not None else "",
                   built_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    db.commit()
    return 1 if errors or not zones_ok or not seasons_ok else 0


def _heroes_part(args, db, want):
    """The heroes part: profiles, labels and attribute rows on a text runtime, stat grids on a plain one."""
    from gamelab import names
    from gamelab.web import build, clientlua, heroes, store
    path = names.lang_path()
    table = names.load_table(path)
    if table is None:
        print(f"web: no language table at {path}: every Han text is status miss")
    mine = {"heroes_version": str(build.HEROES_VERSION), "heroes_grid": build.heroes_grid_meta()}
    lua, ignored, _ = clientlua.open_text_runtime(table)
    text = names.Text(table, ignored)
    rows = heroes.hero_rows(lua)
    only = None
    if args.hero:  # `cmd_build` has checked this already (`_unknown_ids`); kept for a direct caller
        only = set(args.hero)
        if only - {h["id"] for h in rows}:
            print(f"web: no such hero: {sorted(only - {h['id'] for h in rows})}", file=sys.stderr)
            return 2
    build.reset_if_stale(db, lambda d: store.clear_build(d, "heroes"))
    store.set_meta(db, **want, **mine)
    db.commit()
    plain = heroes.new_runtime()

    def text_of(src):
        return heroes._text(lua, text, src)
    try:  # the client's code raised or logged an error: say so and exit 1, not a traceback
        labels = heroes.label_rows(lua, text)
        first = rows[0]
        keys = heroes.calc(plain, first["id"], 300, 500, min(9, first["max_quality"]))["attribs"]
        attr_list = heroes.attr_rows(lua, text, keys)
    except clientlua.ClientError as e:
        print(f"web: the client's code failed while reading labels and attributes: {str(e)[:200]}", file=sys.stderr)
        return 1
    for kind in store.HERO_KINDS:
        build.store_names(db, kind, build.label_name_rows([r for r in labels if r["kind"] == kind]))
    attr = build.store_attrs(db, attr_list)
    built, total, errors = build.build_heroes(
        db, rows, lambda h: build.hero_profile(h, text_of), lambda h, q: heroes.stat_grid(plain, h["id"], q),
        only=only, out=lambda t: print(t, flush=True))
    print(f"heroes: {built} of {total} built (errors {sum(errors.values())})")
    for msg, n in sorted(errors.items()):
        print(f"  {n} x {msg}")
    n_rows, stat = build.hero_totals(db)
    print(f"hero stat rows: {n_rows}")
    print("hero text: " + ", ".join(f"{label} en {stat[f]['en']}" for label, f in
                                    (("name", "name"), ("title", "title"), ("description", "desc"))))
    print(f"attributes: {attr[0]} keys, named {attr[1]}, not translated {attr[2]}, no client row {attr[3]}")
    store.set_meta(db, built_at=datetime.datetime.now(datetime.timezone.utc).isoformat())
    db.commit()
    return 1 if errors else 0


def cmd_account(args):
    from gamelab.paths import InsideRepoError
    from gamelab.web import account, store
    _setup_work()
    try:
        db = store.open_store(args.dir, create=False, upgrade=False)  # the file is upgraded only once there is something to write
    except (store.StoreError, InsideRepoError) as e:
        print(f"web: {e}", file=sys.stderr)
        return 2
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] < store.VERSION:  # it will be upgraded once measured: find out now, not after the measurement
            try:
                store.require_fts5(db)
            except store.StoreError as e:
                print(f"web: {e}", file=sys.stderr)
                return 2
        return _account(args, db, account, store)
    finally:
        db.close()


def _account(args, db, account, store):
    from gamelab.sim import host
    from tools import history, lineup
    from gamelab.server import codec
    if not host.available():
        print(f"web: no decoded pack in {host.igame_dir()}: the account probe runs the game's engine", file=sys.stderr)
        return 2
    pack, engine = lineup.pack_hash(), history.engine_digest()
    bad = store.stale(db, pack_hash=pack, engine_digest=engine)
    if bad:  # the account rows belong to the pack and engine like the heroes: a cache of another pack is rebuilt first
        for k, have, now in bad:
            print(f"web: the cache was built with another {k} ({have}, now {now}): run `build --rebuild` first", file=sys.stderr)
        return 2
    from gamelab import accounts as registry
    from gamelab.web.data import resolve_account
    from tools import accounts
    folders = _roster_folders(args)  # the roster command's: both children of the site's refresh read the same logins (WEB-17)
    try:
        acc = accounts.read_account(args.captures, host.pool(), codec.request_key(), acct=args.acct, uid=args.uid,
                                    account_from=folders)
        if acc["name"] is None and registry.load():  # a registry exists: the cache names its account
            raise registry.AccountError(f"{acc['note']} is not registered: python -m tools.accounts add NAME")
    except registry.AccountError as e:  # the wrapper's texts carry no uid
        print(f"web: {e}", file=sys.stderr)
        return 2
    except ValueError as e:  # the text of `read_account`'s errors carries uids: map each to a fixed message
        print(f"web: {account.read_error(e)}", file=sys.stderr)
        return 2
    if acc["data"] is None:
        print("web: the account has no stage battle in the captures: a stage battle of the account is needed "
              "(its template carries the equipment, camp talents and pets)", file=sys.stderr)
        return 2
    data, _ = lineup.play_account(acc, "newest")
    rule = args.rule if args.rule is not None else data.attrRuleID
    try:
        stage, group = account.lowest_stage(db, rule)
    except account.AccountError as e:
        print(f"web: {e}", file=sys.stderr)
        return 2
    player = host.lua_shape(data.self.players[0])
    parts = {k: player[k] for k in account.PART_NAMES if k in player}
    roster = [host.lua_shape(h) for h in acc["user"].heroes]
    if not roster:
        print("web: the login has no heroes: nothing to probe", file=sys.stderr)
        return 2
    from gamelab.web import levels
    try:
        numbers = levels.field_numbers(host.pool().FindMessageTypeByName("msg.Hero"))
    except levels.LevelsError:
        print("web: the hero message of the pack does not have the fields the levels reader needs", file=sys.stderr)
        return 2
    rules = [r[0] for r in db.execute("SELECT DISTINCT rule FROM stages WHERE rule IS NOT NULL ORDER BY rule")]
    ep_map = account.use_ep_map(rules)
    use_ep = ep_map[rule]
    extra = lineup.account_folders(args.captures, folders)
    scanned = lineup.scan_captures(args.captures, host.pool(), codec.request_key())[0]
    scanned_extra = lineup.scan_captures(extra, host.pool(), codec.request_key())[0] if extra else []
    logins = account.account_logins(scanned, scanned_extra, acc["uid"])
    if not logins or logins[-1][0] != acc["user_ms"]:
        print("web: the newest login of the account in the folders read is not the login the probe uses: nothing written",
              file=sys.stderr)
        return 1
    levels_doc = levels.doc(logins, numbers, ep_map)
    play, reset = account.make_play(group, rule, acc["uid"], parts)
    from tools.modes import quiet
    with quiet():
        got, errors = account.measure(roster, play, reset)
    docs = [account.hero_doc(h, u, use_ep) for h, u in got]
    for line in account.summary(docs, use_ep, rule, len(roster), errors):
        print(line)
    if not errors and docs:
        print(f"logins: {len(logins)} logins of the account in {len(args.captures) + len(extra)} folders read; "
              f"{len(levels_doc['rosters'])} distinct rosters; {len(logins[-1][2])} heroes in the newest")
    for text, n in sorted(errors.items()):
        print(f"  {n} x {text}")
    if errors or not docs:
        print("web: some heroes failed twice: the old account rows stay", file=sys.stderr)
        return 1
    meta = account.meta_of(rule, use_ep, acc["user_ms"], acc["template_ms"], lineup.account_state(data), pack, engine,
                           acc["name"])
    before = store.get_meta(db)
    meta[levels.KEY] = json.dumps(levels_doc, sort_keys=True)
    try:
        store.upgrade_file(db)  # measured, so there is something to write: only now does an older file become version 7
    except store.StoreError as e:
        print(f"web: {e}", file=sys.stderr)
        return 2
    account.store_rows(db, docs, meta)
    had = resolve_account(before)[0] if "account_login_ms" in before else None
    if "account_login_ms" in before and had != acc["name"]:
        print(f"replaced the account rows of {had or 'an unnamed account'}")
    misses = account.other_misses(docs)
    if misses:  # written all the same: a remark, not a failure (WEB-17)
        print(f"web: written, with a remark: the season power of {misses} of {len(docs)} heroes is not the login's", file=sys.stderr)
        return 3
    return 0


def _roster_folders(args):
    """The folders the roster and account commands read login replies from (beside CAPTURES): `--account-from` when given, else the `auto`
    folders (`tools.lineup.account_folders`) plus every session folder under `<work>/modes/state/` (the live fetches, OPT-30)
    and `<work>/snapshot/streams/` (the live sessions of `tools.snapshot`, which the day sheet reads too, SRV-19), minus offline-server runs, so a fetch made after the last capture is read without naming it."""
    from tools import lineup
    if getattr(args, "account_from", None):
        return args.account_from
    out = list(lineup.account_folders(args.captures, "auto"))
    work = _art_root().parent
    have = {str(Path(p).resolve()) for p in out} | {str(Path(c).resolve()) for c in args.captures}
    for sub in (work / "modes" / "state", work / "snapshot" / "streams"):
        if sub.is_dir():
            out += [p for p in sorted(sub.iterdir())
                    if p.is_dir() and str(p.resolve()) not in have and not lineup.is_offline_run(p)]
    return out or "none"


def _tower_progress(args, acc, user, folders):
    """{"legend-trial": {tower type: finished floors}, "dura": {tower id: finished floor}} of the account, the way
    `tools.modes` reads them (READ IN CODE tools/modes.py: the newest `tower` openPanel reply's `towerEntries`, and Dura's
    `maxFinishedFloor` of the login, replaced by the newest `idolTower` openPanel reply when that is newer than the login).
    A kind that cannot be read is left out: the pages then fold no floors for it."""
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import modes as tm
    out = {}
    dirs = list(args.captures) + ([str(f) for f in folders] if isinstance(folders, list) else [])
    try:
        pool, key = host.pool(), codec.request_key()
        reply = tm.newest_reply(dirs, "tower", "openPanel", pool, key, uid=acc.get("uid"))
        if reply:
            out["legend-trial"] = {"season": int(reply[0].seasonType),  # the panel is the newest season's: older seasons' floors are not in it
                                   "levels": {str(e.tower.typ): int(e.tower.level) for e in reply[0].towerEntries}}
        done = {str(b.id): int(b.maxFinishedFloor) for b in user.idolTower.baseInfos}
        reply = tm.newest_reply(dirs, "idolTower", "openPanel", pool, key, uid=acc.get("uid"))
        if reply and reply[1] > acc["user_ms"]:
            done = {str(b.id): int(b.maxFinishedFloor) for b in reply[0].trialBaseInfos}
        out["dura"] = done
    except Exception as ex:  # noqa: BLE001 - progress is a courtesy of the pages
        print(f"roster: tower progress not read ({type(ex).__name__})")
    return out


def cmd_roster(args):
    """`roster --acct NAME CAPTURES...` (WEB-12): write the account's roster, hires and artifacts from its newest login to
    `<work>/modes/state/roster-NAME.json`, which `/modes` reads to keep a team with a hero the account does not own, or whose
    hire has expired, from being "best". Only hero ids, artifact ids and times go in: no uid, no name."""
    from gamelab import accounts as registry
    from gamelab.paths import ensure_outside_repo
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import accounts
    if not args.acct:
        print("web: roster needs --acct NAME", file=sys.stderr)
        return 2
    _setup_work()
    if not host.available():
        print(f"web: no decoded pack in {host.igame_dir()}", file=sys.stderr)
        return 2
    folders = _roster_folders(args)
    try:
        acc = accounts.read_account(args.captures, host.pool(), codec.request_key(), acct=args.acct, uid=args.uid,
                                    account_from=folders)
    except (registry.AccountError, ValueError) as e:
        print("web: no login of the account in the captures" if isinstance(e, ValueError) else f"web: {e}", file=sys.stderr)
        return 2
    user = acc["user"]
    hired = {str(int(r.heroID)): int(r.ts) for r in getattr(getattr(user, "voidRent", None), "heroes", ())}
    days = None
    if hired:  # RentDurationDays of VoidRent row 1 (READ IN CODE: the OPT-47 hired-heroes work, tools.accounts.hire_days)
        try:
            cfg = host.new_runtime()
            host.load(cfg)
            f = cfg.eval("""function()
              pcall(function() ed.ConfigMgr:LoadConfigFile('VoidRent') end)
              local r = ed.lookupDataTable('VoidRent', nil, 1)
              return r and r.RentDurationDays or false
            end""")
            days = int(f()) or None
        except Exception:  # noqa: BLE001 - unknown: every hire counts as expired
            days = None
    doc = {"version": 1, "login_ms": acc["user_ms"], "heroes": sorted(int(h.tid) for h in user.heroes), "hired": hired,
           "hire_days": days, "artifacts": sorted(int(a.tid) for a in user.fairies)}
    doc["progress"] = _tower_progress(args, acc, user, folders)
    out = ensure_outside_repo(_art_root().parent / "modes" / "state")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"roster-{args.acct}.json"
    tmp = path.with_name(path.name + ".tmp")  # written beside the file, then renamed: a reader never sees half of it
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)
    print(f"roster: {len(doc['heroes'])} heroes, {len(hired)} hired, hire length {days} days, {len(doc['artifacts'])} artifacts: {path}")
    return 0


def _open_app(args, need_jobs=False):
    """(app, db) over the cache and the work folder, or an exit code."""
    from gamelab.paths import InsideRepoError, work_dir
    from gamelab.web import server, store
    from gamelab.web.data import Site
    _setup_work()
    try:
        folder = store.site_dir(args.dir)
        if not (folder / "site.db").is_file():
            print(f"web: no site cache at {folder / 'site.db'}: run `.venv/bin/python -m tools.web build` first",
                  file=sys.stderr)
            return 2, None
        db = store.open_store(args.dir, create=False, check_same_thread=False, upgrade=False)
    except (store.StoreError, InsideRepoError) as e:
        print(f"web: {e}", file=sys.stderr)
        return 2, None
    try:
        site = Site.from_work(db)
    except ValueError as e:  # gamelab.accounts.AccountError: the registry is bad or `adopt` has not run
        print(f"web: {e}", file=sys.stderr)
        db.close()
        return 2, None
    return server.App(db, site, site.share_dir, art_root=_art_root(), modes_root=_art_root().parent / "modes"), db


def cmd_check(args):
    from gamelab import names
    from gamelab.paths import WORK_DIR_NAME, main_checkout
    from gamelab.web import build, check, heroes, jobs
    app, db = _open_app(args)
    if db is None:
        return app
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    pack_stages, pack_units, pack_fairies = build.read_sources(lua)
    stages = [s["id"] for s in pack_stages]
    pack_heroes = [{"id": h["id"], "max_quality": h["max_quality"]} for h in heroes.hero_rows(lua)]
    from google.protobuf import message_factory
    from gamelab.web import account
    hero_cls = message_factory.GetMessageClass(host.pool().FindMessageTypeByName("msg.Hero"))
    got = _card_inputs(lua, pack_stages, names.load_table(names.lang_path()))
    pack_cards = {"tables": None, "templates": None}  # a document that cannot be read is a failed line of the check
    for key, read in (("tables", lambda: build.card_tables_doc(lua, got["text"], got["work"], got["rules"])),
                      ("templates", lambda: build.card_templates_doc(got["work"], got["captures"]))):
        try:
            pack_cards[key] = read()
        except Exception as ex:  # noqa: BLE001
            print(f"web: card {key} not read from the pack: {type(ex).__name__}: {ex}", file=sys.stderr)
    runner = None
    if args.replay:
        runner = jobs.JobRunner(app.site.history_dir, jobs.default_pack_folder(main_checkout().parent / WORK_DIR_NAME),
                                timeout=args.job_timeout, cwd=str(Path(__file__).resolve().parent.parent)).start()
    try:
        return check.run_check(app, stages, args.replay, runner, out=lambda t: print(t, flush=True),
                               pack_heroes=pack_heroes, pack_board=pack_board(lua, pack_stages, pack_units, pack_fairies),
                               hero_decode=lambda blob: account.hero_levels(hero_cls.FromString(blob)),
                               use_ep=account.use_ep_map(sorted({s["rule"] for s in pack_stages})), pack_cards=pack_cards)
    finally:
        if runner:
            runner.stop()
        app.site.close()
        db.close()


def _clean_commit():
    """The commit of this checkout, None when a tracked or new file differs from it (the lore pages are then rendered again)."""
    import subprocess
    root = str(Path(__file__).resolve().parent.parent)
    try:
        head, status = (subprocess.run(["git", "-C", root, *cmd], capture_output=True, text=True, check=True).stdout.strip()
                        for cmd in (("rev-parse", "HEAD"), ("status", "--porcelain")))
    except (OSError, subprocess.CalledProcessError):
        return None
    return head if head and not status else None


def cmd_export(args):
    import shutil
    import signal
    import time

    def stop(*_):  # the processes and the copy of the cache must go too
        raise KeyboardInterrupt
    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
    from gamelab.paths import InsideRepoError, WORK_DIR_NAME, ensure_outside_repo, main_checkout, work_dir
    from gamelab.web import export, store, ui
    _setup_work()
    work, main_work, now = _art_root().parent, main_checkout().parent / WORK_DIR_NAME, int(time.time())
    try:
        source, out = store.site_dir(args.dir) / "site.db", ensure_outside_repo(Path(args.out) if args.out else work / "hosting")
        export.read_prefix(work)
        export.read_cipher(work)
        if not source.is_file():
            raise store.StoreError(f"no site cache at {source}: run `.venv/bin/python -m tools.web build` first")
        live = export.open_ro(source)  # never written: the live site may be running on it
        try:
            version = live.execute("PRAGMA user_version").fetchone()[0]
            if version != store.VERSION:
                raise store.StoreError(f"{source} has user_version {version}, this code reads {store.VERSION}")
            out.mkdir(parents=True, exist_ok=True)
            copy = out / "site.db"  # one state for every process, whatever the live site stores meanwhile
            copy.unlink(missing_ok=True)
            db = sqlite3.connect(copy)
            live.backup(db)
        finally:
            live.close()
        db.execute("PRAGMA journal_mode=DELETE")
    except (store.StoreError, InsideRepoError, OSError, ValueError, sqlite3.Error) as e:
        print(f"web: {e}", file=sys.stderr)
        return 2
    try:
        art = _art_root()
        export.seed_cards(work / "share-modes", out / "cards")
        spec = {"db": str(copy), "art": str(art), "modes": str(work / "modes"), "cards": str(out / "cards"), "now": now,
                "hosted": export.date_text(now), "ladder": str(main_work / "ladder"), "push": str(main_work / "push"),
                "today": str(main_work / "today"), "upgrades": str(work_dir("upgrades"))}
        try:
            banners = export.site_apps(spec).app.banners
        except ValueError as e:  # gamelab.accounts.AccountError: the registry is bad or `adopt` has not run
            print(f"web: {e}", file=sys.stderr)
            return 2
        return export.export(export.site_apps, spec, db, out, work, jobs=args.jobs, commit=_clean_commit(), banners=banners,
                             say=lambda t: print(t, flush=True), note=lambda t: print(t, file=sys.stderr, flush=True))
    except ui.RenderError as e:  # raised before anything is rendered: the bundle is missing or cannot be built
        print(f"web: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        shutil.rmtree(out / "assets.new", ignore_errors=True)
        print("web: export stopped, nothing written", file=sys.stderr)
        return 1
    finally:
        db.close()
        copy.unlink(missing_ok=True)


def cmd_hosted(args):
    """`publish`, `gate`, `probe` and `takedown` (gamelab/web/publish.py)."""
    from gamelab.web import publish
    _setup_work()
    work = _art_root().parent
    try:
        if args.cmd == "gate":
            publish.gate(work, args.action, args.id)
            return 0
        if args.cmd == "takedown":
            publish.takedown(work, database=args.database)
            return 0
        if args.cmd == "publish":
            publish.Settings(work)  # what is missing is said before the long part, and before a key is made
            if not args.dry_run:
                publish.stored_token()  # so is the passphrase asked for
            if args.new_key:
                print(f"key {publish.add_key(work)} made in WORK/keys/: it writes every file from now on")
            if not args.forget_old_keys:
                code = cmd_export(args)
                if code:
                    return code
            publish.publish(work, dry_run=args.dry_run, forget=args.forget_old_keys)
            if args.dry_run:
                return 0
        return 0 if publish.probe(work, note=lambda t: print(t, file=sys.stderr)) else 1
    except publish.PublishError as e:
        print(f"web: {e}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        print("web: stopped", file=sys.stderr)
        return 1


def cmd_cards(args):
    from gamelab.web import battle_facts, mode_cards, modes_pages, stage_cards
    app, db = _open_app(args)
    if db is None:
        return app
    try:
        lines, ok = stage_cards.count(app)
        # the stored battles' answers as `serve` left them: with no store to ask, nothing is looked up or written
        app.facts = battle_facts.Facts(mode_cards.tables_path(app).parent / battle_facts.FILE, os.devnull)
        rows, rows_ok = modes_pages.count_rows(app)
        print("\n".join(lines + modes_pages.count_played(app) + rows))
        return 0 if ok and rows_ok else 1
    finally:
        app.site.close()
        db.close()


def make_record(app, site_dir):
    """The `on_done` callback of the replay jobs: write the outcome to `replays` (own connection), then drop the
    cached "now" layer of the read model."""
    from gamelab.web import server, store

    def record(job):
        rec = store.open_store(site_dir, create=False, upgrade=False)
        try:
            server.record_outcome(rec, job["result"])
        finally:
            rec.close()
        app.site.invalidate()
    return record


def cmd_serve(args):
    import signal
    from gamelab.paths import InsideRepoError, work_dir
    from gamelab.web import server, store
    if args.host not in ("127.0.0.1", "localhost"):
        print(f"web: --host {args.host}: the server binds to 127.0.0.1 only", file=sys.stderr)
        return 2
    try:
        from gamelab.web.server import parse_allow_hosts
        env = os.environ.get("GAMELAB_WEB_ALLOW_HOST", "")
        allow = parse_allow_hosts(list(args.allow_host or []) + ([x.strip() for x in env.split(",")] if env.strip() else []))
    except ValueError as e:
        print(f"web: {e}", file=sys.stderr)
        return 2
    _setup_work()
    if args.build:  # a child process: the build loads lupa and the host, the server process must not
        import subprocess
        cmd = [sys.executable, "-m", "tools.web", "build"] + (["--dir", args.dir] if args.dir else [])
        rc = subprocess.run(cmd, cwd=Path(__file__).resolve().parent.parent).returncode
        if rc:
            print(f"web: the build exited {rc}: not serving", file=sys.stderr)
            return rc
    _setup_work()
    try:
        folder = store.site_dir(args.dir)
        if not (folder / "site.db").is_file():
            print(f"web: no site cache at {folder / 'site.db'}: run `.venv/bin/python -m tools.web build` first",
                  file=sys.stderr)
            return 2
        db = store.open_store(args.dir, create=False, check_same_thread=False, upgrade=False)
    except (store.StoreError, InsideRepoError) as e:
        print(f"web: {e}", file=sys.stderr)
        return 2
    from gamelab.web.data import Site
    from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
    from gamelab.web import jobs
    try:
        site = Site.from_work(db)
    except ValueError as e:  # gamelab.accounts.AccountError: the registry is bad or `adopt` has not run
        print(f"web: {e}", file=sys.stderr)
        db.close()
        return 2
    app = server.App(db, site, site.share_dir, art_root=_art_root(), modes_root=_art_root().parent / "modes")
    work = main_checkout().parent / WORK_DIR_NAME
    folder_of = jobs.default_pack_folder(work)

    from gamelab.web import refresh
    from gamelab.web import battle_facts, mode_cards
    app.facts = battle_facts.Facts(mode_cards.tables_path(app).parent / battle_facts.FILE, site.history_dir / "battles.db")
    import functools
    env = dict(os.environ)
    if _SET_BY_SETUP and env.get("GAMELAB_WORK_DIR") == _SET_BY_SETUP:
        del env["GAMELAB_WORK_DIR"]  # ours, not the user's: the child sets it up the same way itself
    app.refresher = refresh.Refresher(_art_root().parent, run=functools.partial(refresh.default_run, env=env), site_dir=args.dir,
                                      today_root=work / "today")  # a newer login in the saved sessions refreshes the roster by itself
    app.ladder_root = work / "ladder"  # OPT-66: the stage files of `tools.ladder` in the main work folder; the stage page's "Copied teams" panel reads them
    app.push_root = work / "push"  # OPT-68: the plan files of `tools.push`, for the "Push plan" panel of the line and stage pages
    app.upgrades_root = work_dir("upgrades")  # OPT-69: the plans of `tools.upgrades`, in the same work folder that tool writes to
    app.today_root = work / "today"  # SRV-19: the sheet files of `tools.today sheet`, for `/today`
    app.jobs = jobs.JobRunner(site.history_dir, folder_of, timeout=args.job_timeout, on_done=make_record(app, args.dir),
                              cwd=str(Path(__file__).resolve().parent.parent)).start()
    try:
        srv = server.make_server(app, args.port, allow)
    except OSError as e:
        print(f"web: cannot listen on 127.0.0.1:{args.port}: {e.strerror or e}", file=sys.stderr)
        return 2

    def stop(*_):
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, stop)
        if hasattr(signal, "SIGHUP"):  # a closed terminal must stop the children too
            signal.signal(signal.SIGHUP, stop)
        print(f"serving http://127.0.0.1:{srv.server_port}/", flush=True)
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.jobs.stop()
        srv.server_close()
        app.site.close()
        server.close_cache(app, db)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.web", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="fill site.db: stages, enemy lineups, names")
    b.add_argument("--dir", help="folder of site.db (default: web/ beside the history store)")
    b.add_argument("--rebuild", action="store_true", help="clear what the chosen part built first (never replays)")
    b.add_argument("--part", choices=("stages", "heroes", "skills", "synergy", "lore", "search", "all"), help="what to build (default: all; --stage "
                   "and --limit imply stages, --hero implies heroes)")
    b.add_argument("--hero", type=int, nargs="+", metavar="ID", help="only these heroes")
    b.add_argument("--stage", type=int, nargs="+", metavar="S", help="only these stages")
    b.add_argument("--limit", type=int, metavar="N", help="build at most N lineups")
    v = sub.add_parser("serve", help="serve the site on 127.0.0.1 (GET only)")
    v.add_argument("--dir", help="folder of site.db (default: web/ beside the history store)")
    v.add_argument("--host", default="127.0.0.1", help="127.0.0.1 (or localhost) only")
    v.add_argument("--allow-host", action="append", metavar="NAME", help="also accept this Host name (repeatable; env "
                   "GAMELAB_WEB_ALLOW_HOST, comma separated), for `tailscale serve`; the socket stays on 127.0.0.1")
    v.add_argument("--port", type=int, default=8765, help="0 picks a free port (default 8765)")
    v.add_argument("--job-timeout", type=int, default=300, metavar="S", help="kill a replay child after S seconds")
    v.add_argument("--build", action="store_true", help="run `build` first (a child process); not serving if it fails")
    c = sub.add_parser("check", help="render every page and print the check lines (five stage lines, three hero lines, the skills line)")
    c.add_argument("--dir", help="folder of site.db (default: web/ beside the history store)")
    c.add_argument("--replay", type=int, default=0, metavar="N", help="replay N stages' best teams and compare (default 0)")
    c.add_argument("--job-timeout", type=int, default=300, metavar="S")
    k = sub.add_parser("cards", help="count the saved teams whose design A card builds from the cache files, and the mode results shown as played; draws nothing")
    k.add_argument("--dir", help="folder of site.db (default: web/ beside the history store)")
    x = sub.add_parser("export", help="render the hosted copy into WORK/hosting/assets and check it; uploads nothing (WEB-15)")
    x.add_argument("--dir", help="folder of site.db (default: web/ beside the history store)")
    x.add_argument("--out", metavar="DIR", help="write there instead of WORK/hosting")
    x.add_argument("--jobs", type=int, default=6, metavar="N", help="processes that render and check (default 6; 0: this one)")
    u = sub.add_parser("publish", help="export the hosted copy, upload it with its Worker and probe the site (WEB-15)")
    u.add_argument("--dir", help="folder of site.db (default: web/ beside the history store)")
    u.add_argument("--jobs", type=int, default=6, metavar="N", help="processes that render and check (default 6; 0: this one)")
    how = u.add_mutually_exclusive_group()
    how.add_argument("--dry-run", action="store_true", help="export, then print what would be uploaded; wrangler is not started")
    how.add_argument("--new-key", action="store_true", help="make a new key first and write every file with it")
    how.add_argument("--forget-old-keys", action="store_true", help="no export: drop the older keys, when no published file needs one")
    u.set_defaults(out=None)
    g = sub.add_parser("gate", help="the passkeys of the hosted copy (WEB-15)")
    g.add_argument("action", choices=("invite", "list", "remove", "revoke"))
    g.add_argument("id", nargs="?", help="for remove: the first characters of a passkey's id")
    sub.add_parser("probe", help="ask the hosted copy without a session: everything private must be refused (WEB-15)")
    t = sub.add_parser("takedown", help="delete the hosted copy's Worker at Cloudflare, at once; it asks for the passphrase of the token only (WEB-15)")
    t.add_argument("--database", action="store_true", help="delete the database of its passkeys too")
    r = sub.add_parser("roster", help="write the account's roster and hires for /modes (WEB-12)")
    r.add_argument("captures", nargs="+", help="capture folders holding a login reply of the account")
    r.add_argument("--uid", type=int, help="the account when the captures hold several")
    from tools import accounts as _accounts_r
    _accounts_r.add_argument(r)
    r.add_argument("--account-from", nargs="+", metavar="DIR", help="folders whose login replies count (default: the fetch folders of the work folder)")
    a = sub.add_parser("account", help="probe the account's roster heroes under one attribute rule (WEB-2 step 9)")
    a.add_argument("captures", nargs="+", help="capture folders holding a login reply and a stage battle of the account")
    a.add_argument("--dir", help="folder of site.db (default: web/ beside the history store)")
    a.add_argument("--uid", type=int, help="the account when the captures hold several")
    from tools import accounts as _accounts
    _accounts.add_argument(a)
    a.add_argument("--account-from", nargs="+", metavar="DIR", help="folders whose login replies count (as tools.lineup)")
    a.add_argument("--rule", type=int, help="attribute rule (default: the stage battle template's)")
    args = ap.parse_args(argv)
    if args.cmd in ("account", "roster"):
        if args.acct is not None and args.uid is not None:
            ap.error("--acct and --uid are exclusive: give an account name or a uid")
        from tools import lineup
        try:
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
    return {"build": cmd_build, "serve": cmd_serve, "check": cmd_check, "account": cmd_account, "roster": cmd_roster, "cards": cmd_cards, "export": cmd_export,
            "publish": cmd_hosted, "gate": cmd_hosted, "probe": cmd_hosted, "takedown": cmd_hosted}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
