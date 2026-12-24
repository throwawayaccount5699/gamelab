"""The result table of one saved game-mode result file, as a few lines of text (ENV-4).

Why: to say what a search of `tools.modes` or `tools.lineup` found, a session wrote a scratch script each time that read
the JSON again and named the units by hand, a little differently from the site every time. This prints the teams of one
file with the site's own reader and names: `gamelab.web.modes.read` reads every result shape (a Dream Hunt file, a Dream
Realm climb, a Dream Realm or tower lineup) and the functions of `gamelab/web/modes_pages.py` name the bosses, the units
and the artifacts from the site cache, so the text says what the `/modes` page says. It reads the file and the cache
(`site.db`, opened read-only) and writes nothing.

    .venv/bin/python -m tools.show FILE [--start] [--db DIR]

FILE and DIR may start with `WORK/`: `WORK/` is the main work folder, whatever `GAMELAB_WORK_DIR` says (`_work_arg`).
`--start` shows the team a search started from instead of the one it found. `--db` is the folder of `site.db`; the
default is `gamelab.web.store.site_dir` (`web/` in the main work folder), built by
`.venv/bin/python -m tools.web build`.

Output:
1. The heading (`modes_pages.heading`).
2. One line per team: `<title> | <unit> sq <square>, ... | artifact <name> | <result>`. A hero's name carries its
   faction in brackets, an extra unit is named after its hero (`extra_units.describe`), and `sq ?` is a square the file
   does not hold. The result of a Dream Hunt field is its entry at the best seed, `kills K, T s, P points`, read from
   the file itself (`scores[field][seeds.index(best_of.seed)]` of the shown block; left out when any part is missing).
   Every other shape prints the reader's
   `result` text of the team.
3. `total:` and `held-out:` (the shown team's own numbers and its held-out ones) for a file with variants, else the
   file's score text. A file with several variants of the shown kind prints neither line (below).
4. `unnamed: N` when the cache does not know N of the names printed (a hero or pet, an artifact, a team title, or a
   saved square with no unit), then each note of `modes_pages._units` once.

A Dream Realm lineup file of several bosses holds one variant per boss (`gamelab.web.modes._lineup`). It prints every
boss's team with its own result on its line, and no `total:` or `held-out:` line: no single number is the total of
several bosses.

Exit codes: 0 printed; 1 the result cannot be read, no cache (or one that cannot be read), no start team in the file;
2 usage, a missing file, a file or `--db` inside the repository.
"""
import argparse
import json
import sqlite3
import sys
import types
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.paths import InsideRepoError, ensure_outside_repo  # noqa: E402
from gamelab.web import extra_units, hero_pages, modes, modes_pages, pages, store  # noqa: E402
from tools import capture_coverage  # noqa: E402

BUILD = ".venv/bin/python -m tools.web build"


def _work_arg(text):
    """`text` as a path. A leading `WORK/` is the main work folder (`tools.capture_coverage.main_work`), whatever
    `GAMELAB_WORK_DIR` says: with the variable on the hot-update pack, `tools.accounts._folder_arg` names the pack.
    shortcut: one copy each in this module, tools/played.py and tools/info.py;
    `_folder_arg` keeps its meaning for the tools that use it."""
    p = Path(text)
    return capture_coverage.main_work().joinpath(*p.parts[1:]) if p.parts and p.parts[0] == "WORK" else p


def _unknown(name):
    """True for the text the page functions give a unit, an artifact or a title the cache has no name for."""
    return modes_pages.UNKNOWN in name or name == pages.tile_name({}, 0)


def _hunt_result(block, seeds, field):
    """`kills K, T s, P points` of one Dream Hunt field at the best seed of `block` (the file, or its `start`), else ""."""
    try:
        entry = block["scores"][field - 1][seeds.index(block["best_of"]["seed"])]
        kills, ms, points = (modes.num(entry.get(k)) for k in ("kills", "cost_ms", "points"))
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return ""
    if None in (kills, ms, points):
        return ""
    return f"kills {kills:g}, {ms / 1000:.1f} s, {points:.0f} points"


def _team_line(app, doc, res, team, subs, heroes, factions, result):
    """(line, unnamed count, notes) of one team."""
    units, notes, _tech = modes_pages._units(app, team, subs)
    who = modes_pages._who(app, [tid for _kind, tid, _slot, _parent in units if tid])
    title = modes_pages._team_title(app, doc, res, team)
    unnamed = int(_unknown(title))
    cells = []
    for kind, tid, slot, parent in units:
        if tid:  # the page's rule (`modes_pages._team_section`): the unit's own label, else the cache's name
            name = extra_units.describe(tid, who.get(parent), kind == "sub")["name"] or who[tid]
            unnamed += int(kind != "sub" and _unknown(name))
        else:  # a saved square beyond the heroes with no unit the cache knows of
            name, unnamed = "extra unit", unnamed + 1
        if kind == "hero":
            faction = factions.get(heroes.get(tid, {}).get("tag"))
            if faction:
                name += f" [{faction}]"
        cells.append(f"{name} sq {'?' if slot is None else slot}")
    parts = [title, ", ".join(cells)]
    artifact = modes_pages._artifact(app, team)
    if artifact is not None:
        unnamed += int(_unknown(artifact["name"]))
        parts.append(artifact["name"] if not team["artifact"] else f"artifact {artifact['name']}")
    parts.append(result)
    return " | ".join(p for p in parts if p), unnamed, notes


def table(db, res, raw, start=False):
    """The lines of one read result (`modes.read`, no error), or None when `start` is asked and the file has no start
    team. `raw` is the file's own JSON (used for a Dream Hunt file only)."""
    app = types.SimpleNamespace(db=db)
    doc, subs = modes_pages.names_doc(app), modes_pages._subs(app)
    heroes, factions = hero_pages.load_heroes(db), hero_pages.label_names(db, "faction")
    shown = [v for v in res["variants"] if v["which"] == ("start" if start else "teams")]
    variant = shown[0] if shown else None
    if start and variant is None:
        return None
    teams = variant["teams"] if start else res["teams"]
    block = (raw.get("start") if start else raw) if isinstance(raw, dict) else None
    lines, unnamed, notes = [modes_pages.heading(app, doc, res, variant)], 0, []
    for team in teams:
        result = _hunt_result(block, raw.get("seeds"), team.get("field")) if res["mode"] == "dream-hunt" else team["result"]
        line, n, said = _team_line(app, doc, res, team, subs, heroes, factions, result)
        lines.append(line)
        unnamed += n
        notes += said
    if res["variants"]:
        if len(shown) == 1:  # several of one kind (one per boss): every team is printed and no number is the total
            for key, word in (("own", "total"), ("held", "held-out")):
                if variant[key]:
                    lines.append(f"{word}: {variant[key]['short']}")
    elif res["score_text"]:
        lines.append(res["score_text"])
    if unnamed:
        lines.append(f"unnamed: {unnamed}")
    return lines + [f"note: {n}" for n in dict.fromkeys(notes)]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m tools.show", description="The result table of one saved result file.")
    ap.add_argument("file", metavar="FILE",
                    help="a result file of WORK/modes/<account>/ (`WORK/` is the main work folder)")
    ap.add_argument("--start", action="store_true", help="show the team the search started from")
    ap.add_argument("--db", metavar="DIR", help="the folder of site.db (default: web/ in the main work folder)")
    args = ap.parse_args(argv)
    try:
        path = ensure_outside_repo(_work_arg(args.file))
        cache = store.site_dir(_work_arg(args.db) if args.db else None) / "site.db"
    except InsideRepoError:
        print("FILE and --db must be outside the repository (docs/data-policy.md)", file=sys.stderr)
        return 2
    if not path.is_file():
        print(f"no such file: {path}", file=sys.stderr)
        return 2
    res = modes.read(path.parent.parent, path.parent.name, path.name)
    if res["error"]:
        print(f"{path.name}: {res['error']}", file=sys.stderr)
        return 1
    if not cache.is_file():
        print(f"no site cache at {cache}: run `{BUILD}`", file=sys.stderr)
        return 1
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as ex:  # it was read a moment ago: a file being rewritten
        print(f"{path.name}: cannot be read ({type(ex).__name__})", file=sys.stderr)
        return 1
    db = sqlite3.connect(f"{cache.as_uri()}?mode=ro", uri=True)
    try:
        lines = table(db, res, raw, args.start)
    except (sqlite3.Error, ValueError) as ex:  # not a site cache, or a `heroes` row that is not JSON
        print(f"the site cache at {cache} cannot be read ({type(ex).__name__}): run `{BUILD}`", file=sys.stderr)
        return 1
    finally:
        db.close()
    if lines is None:
        print("no start team in the file", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
