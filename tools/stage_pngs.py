"""PNGs of every winning team of a stage, from one command, without playing again what is already saved (OPT-15).

How to run (from the repository root; GAMELAB_WORK_DIR unset uses `afk-work-hotupdate` beside the work folder, the
pack the client runs, as scripts/pr_gate.py does):

    .venv/bin/python -m tools.stage_pngs STAGE [STAGE ...] [--captures DIR ...] [--rerun] [--min-wins N]
        [--extra N] [--seeds N] [--ults backstage|auto] [--top N] [--place N] [--artifacts none|ID,ID]
        [--buff-date auto|now|template|YYYY-MM-DD] [--workers N] [--fit MINUTES]

1. The captures are every folder of `WORK/captures/streams` that holds a login reply or a
   `stage.startBattleRound`, unless `--captures` names them. tools.lineup takes the newest login and the newest
   template of its uid by the server's time of the reply (OPT-17), so a login captured after the last battle
   counts; `--uid` and `--account` are passed on. The captures live in `afk-work/` even when the work folder is the
   hot-update one.
2. Per stage the team search (tools.lineup, `--json`) is saved to `WORK/lineup/<stage>-<key>.json`. The key is a
   short hash of every input that changes the result: the options, the daily buff played (id, level; a new day
   gives a new key, and `now` shares the key of today's date), the template's BtData, the roster and the stage
   records of the captures, the account played (uid, where each player-wide part came from and a hash of those
   parts; OPT-17; not the login's or the template's server time or folder, OPT-36), the igame pack (hash of its manifest) and the code that decides results
   (the bytes of gamelab/sim/**/*.py, tools/lineup.py, share_image.py, phase_buff.py, formation_card.py; no git
   needed). With `--seed-from records` the key also holds the stage's group's record formations (a digest of their
   teams and units), `--seed-max` and the digest of tools/records.py and tools/lineup_seeds.py (OPT-26); a group with
   no formation keeps the key of `none`. The search stops early by default (`default_search`, OPT-80); `--search-order speed` without
   `--search-budget` plays every team. A saved full result of the same inputs serves both, and goes before a saved part unless
   the options ask for the part; a saved part serves only the early stop (`full_opts`). With `--pool` every team is played. With that file present the search is not run (`--rerun` runs it again). `now` is read once per run and each stage gets the
   buff of its own season.
3. Every team of the saved ranking with wins >= `--min-wins` (default 1) of the seeds is drawn: in its best slot
   order when the search placed it, else in pool order, with the best artifact when the artifact phase ran, else
   the template's. The file is `WORK/share/<stage>/<rank>-<wins>of<seeds>-<team>.png` (rank by wins, then the lower
   battle time when the file holds it (OPT-65, `gamelab.sim.search_key.row_key`), then damage, of the order and
   artifact drawn). `WORK/share/<stage>/index.json` holds the key the PNGs belong to and lists
   exactly the PNGs on disk: PNGs of the same key that are still selected are kept (`--rerun` draws them again), any
   other PNG of the folder (an older key, a team that `--min-wins` or a new ranking no longer selects) is removed,
   also when nothing is selected.
4. A table lists rank, team in slot order, artifact, wins, secs (the mean seconds of a won battle; blank for a file
   saved without the time), damage and the PNG.
5. OPT-28 step 5: a first pass over all stages on one runtime computes each stage's buff, pets, key and saved path
   (any stage error stops the run before a search), prints `N stages: S saved, T to search`, and the time range of the
   T searches (the plan lineup.main prints for the first searched stage, times T; one call, `--plan` makes its own) with a finish time. `--plan` prints that and stops:
   nothing is searched, drawn or written. Workers are resolved once and passed on; one keep-awake hold covers the
   command (lineup.main's own is then a no-op). Per stage: awake time (monotonic), i of T and the time left at the
   mean. The `asleep` total is a run_cost.Progress of this module, ticked between stages: a sleep inside a stage
   shows at the tick after it (the lineup run's own Progress detects it too but does not hand it back).

6. OPT-28 step 6: `--fit MINUTES` picks the effort (not with `--effort` or a placement option): for `quick` and `standard`
   (never `thorough`) the stages to search are counted under that effort's own keys; its total is that count times
   the per-stage estimate; `standard` runs when its total fits MINUTES (0 s when all are saved), else `quick` (also
   when it does not fit either). The choice is passed to lineup as `--effort`; `--fit` is
   in no key.

Why: tools.lineup prints results only and tools.share_image draws one team given by hand. A stage's winners change
with the day's buff (tools.phase_buff), so the way to "all PNGs for stage N" is to find the teams once per key and
draw them all (the maintainer's request, 2026-12-03). The drawing is tools.share_image.render, the same code path
and seeds as the search, so a drawn team's wins are checked against the saved ones (a difference is printed).
Game art and text stay in the work folder (docs/data-policy.md).
"""
import argparse
import contextlib
import copy
import hashlib
import io
import json
import os
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import luajit  # noqa: E402
from gamelab.learn import budget  # noqa: E402
from gamelab.sim import search_key  # noqa: E402
from tools import accounts, lineup, lineup_seeds, record_file, run_cost  # noqa: E402


def discover_captures(streams, pool, key):
    """Folders of `streams` that hold a login reply or a battle template, by name: tools.lineup picks the newest of
    each by the reply's server time, not by folder order (OPT-17). Returns (used, skipped)."""
    used, skipped = [], []
    for d in sorted(p for p in Path(streams).iterdir() if p.is_dir()):
        logins, templates, _ = lineup.scan_captures([d], pool, key)
        (used if logins or templates else skipped).append(d)
    return used, skipped


ROOT = Path(__file__).resolve().parent.parent
CODE_FILES = ("tools/lineup.py", "tools/share_image.py", "tools/phase_buff.py", "tools/formation_card.py",
              "tools/what_if.py")


def code_digest(root=ROOT):
    """Short hash of the code that decides results: every gamelab/sim/**/*.py and CODE_FILES under `root`, by
    relative path and bytes in sorted order (not git: the work folder may be used without it)."""
    files = sorted({*(root / "gamelab" / "sim").rglob("*.py"), *(root / f for f in CODE_FILES)})
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes() + b"\0")
    h.update(luajit.digest())  # nothing for the stock engine
    return h.hexdigest()[:16]


# the account's own fields that name when and where the login was read, not what it holds (OPT-36): two logins of
# one uid with the same heroes, artifacts and played parts give one key, whatever their server time or folder
ACCOUNT_KEY_SKIP = ("login_ms", "login_capture", "template_ms", "template_capture")


def result_key(stage, opts, buff, template_hash, digest, pack, code="", pets=True, account=None, seed=None, ended=()):
    """Short hash of everything that changes a stage's search result: `opts` (the result options of tools.lineup,
    {attribute: value}), `buff` ((id, level, mode) played: mode `none` is a regular line's removed buff, OPT-16), `pets` (the team has the
    template's pet units: the stage rule's UseCampPet), the template, the captures' roster digest, the pack and the
    `code` digest (code_digest) and `account` (tools.lineup.account_info: uid, the source and hash of the player-wide
    parts; OPT-17; without its login and template times and folders, ACCOUNT_KEY_SKIP, OPT-36: the heroes and
    artifacts are in `digest`), so saved results do not mix accounts or stale account state, and a fetch whose login
    changes nothing played keeps them. `seed` (OPT-26, `seed_key`) is the record formations
    and their code under `--seed-from records`; None or {} leaves the key as it was. `ended` (OPT-82, `lineup.ended_hires`): the
    heroes whose hire has ended, which decide the result under `--place-when needed` only."""
    doc = {"stage": stage, "opts": {k: opts[k] for k in sorted(opts)}, "buff": list(buff),
           "template": template_hash, "captures": digest, "pack": pack, "code": code,
           "account": account if not account else {k: v for k, v in account.items() if k not in ACCOUNT_KEY_SKIP}}
    if seed:
        doc["seed"] = seed
    if ended and opts.get("place_when") == "needed":
        doc["ended"] = list(ended)
    if not pets:  # the request differs (no camp pets, as the client's), though the engine ignores them: kept in the key
        doc["pets"] = False
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()[:12]


def seed_key(args, group, forms):
    """The `seed` part of the key of a stage of BattleGroup `group`: None unless `--seed-from records`, and None when
    no formation of the group is stored (the key of `none`); else `lineup_seeds.key_part` over the group's formations."""
    if getattr(args, "seed_from", "none") != "records":
        return None
    return lineup_seeds.key_part([f for f in forms if f[2] == group], args.seed_max)


def _same_team(a, b):
    return sorted(a) == sorted(b)


def _take(w, row, **more):
    """`w` gets the score of the saved row it is drawn with: wins, damage, and `ms` when the row has it (a run that
    ranked by time, OPT-65), plus `more`. A row without `ms` leaves `w` without one."""
    w.pop("ms", None)
    w.pop("confirm", None)
    w.update(more, wins=row["wins"], damage=row["damage"], **{k: row[k] for k in ("ms", "confirm") if k in row})


def _pets(row):
    """{"pets": [{tid, slot, row}]} of a saved row that has them (WEB-14), else {}."""
    return {"pets": row["pets"]} if "pets" in row else {}


def winners(stage_doc, min_wins=1):
    """Winning teams of one stage of a tools.lineup `--json` file, best first, as dicts of rank, team (pool order),
    order (the slot order drawn), slots (its squares, OPT-18: the placed row's, else the ranking row's; None = the
    template's, in a file saved before WEB-14), pets (the same row's [{tid, slot, row}], only when it has the key),
    artifact (id, or None for the template's), level, wins, seeds, damage,
    and `ms` (the milliseconds of the won seeds) when the row drawn has it (OPT-65). Each team
    is drawn in its placed order when the search placed it, else in pool order, with the best of the template's own
    placed score and the artifact phase's ranking (the template's on a tie), so a losing artifact is not drawn. The
    score is that of what is drawn, and a team qualifies when it has wins >= `min_wins`. Rows compare and sort by
    `search_key.row_key`: wins, then less `ms` when the rows have it, then damage; a file saved without `ms` ranks by
    wins, then damage, as it always did. A row that held on fresh seeds (OPT-82) has `confirm`, comes before the others with its wins
    and keeps its artifact."""
    out = []
    for r in stage_doc["ranking"]:
        w = {"team": r["team"], "order": r["team"], "slots": r.get("slots"), "artifact": None, "level": None,
             "wins": r["wins"], "seeds": r["seeds"], "damage": r["damage"], **_pets(r)}
        _take(w, r)
        p = next((p for p in stage_doc.get("placed", []) if _same_team(p["team"], r["team"])), None)
        if p:
            w.pop("pets", None)
            _take(w, p, order=p["order"], slots=p.get("slots"), **_pets(p))
            a = next((a for a in stage_doc.get("artifacts", []) if a["order"] == p["order"]), None)
            for c in (a["ranking"] if a else []):
                if search_key.row_key(c) > search_key.row_key(w):
                    _take(w, c, artifact=c["artifact"], level=c["level"])
        if w["wins"] >= min_wins:
            out.append(w)
    out.sort(key=search_key.row_key, reverse=True)
    for i, w in enumerate(out, 1):
        w["rank"] = i
    return out


def png_name(w):
    return f"{w['rank']}-{w['wins']}of{w['seeds']}-{'-'.join(map(str, w['order']))}.png"


def sync_folder(out_dir, key, keep):
    """Remove every PNG of `out_dir` not in `keep` (names), and write index.json with `key` and exactly `keep`."""
    for f in out_dir.glob("*.png"):
        if f.name not in keep:
            f.unlink()
    with open(out_dir / "index.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump({"key": key, "files": sorted(keep)}, f, indent=1)


ORDER, BUDGET = "speed", 200  # the default search: so many teams in this order, then on while none wins every seed (OPT-80)
FULL_SEARCH = (f"By default a stage is searched with --search-order {ORDER} --search-budget {BUDGET}: it stops after "
               f"{BUDGET} teams when one wins every seed, else it plays the next {BUDGET}, up to all; with --pool it plays every team. "
               f"--search-order {ORDER} without --search-budget plays every team.")


def default_search(args):
    """Give `args` the early stop, unless an order, a budget, `--search-further off` or a `--pool` was given: a named pool is small
    or new, and has few earlier searches to order its teams by. Then `args.part_asked` is False: nobody asked for a part. It is set here and not in
    tools.lineup, whose results name an order and a budget only when they are not its defaults. Without the history store, or beside a
    copy of it that only spools (`scripts/pc.py`), there is no order: the search stays the full one, and a line says so."""
    from gamelab.paths import InsideRepoError
    from tools import history
    if args.search_order is not None or args.search_budget is not None or args.search_further != "on" or args.pool is not None:
        return
    try:
        known = record_file.has_store(history.history_dir(cli=True))
    except InsideRepoError:
        known = False
    if known:
        args.search_order, args.search_budget, args.part_asked = ORDER, BUDGET, False
    else:
        print("search: no history store here to order the teams by, so every team is played")


def _opts(args):
    """The options that go into the result key (`--fit` is none of them: the effort it chose is already five values)."""
    opts = {a: getattr(args, a) for a in lineup.RESULT_OPTIONS if a not in lineup.NON_DEFAULTS}
    opts.update(lineup.non_default_options(args))  # --score damage / --pool: in the key only when given (OPT-32)
    del opts["what_if"]  # rejected above; the result key stays as before OPT-20
    if opts["place_when"] == "always":  # the behaviour before OPT-28: those keys stay
        del opts["place_when"]
    return opts


def full_opts(opts):
    """The options of the full searches whose saved result also serves a run with `opts`: in the same order, and in none. An order
    alone changes no result, and a full search holds every team of a part. None for a run without an order."""
    if "search_order" not in opts:
        return []
    plain = {k: v for k, v in opts.items() if k not in ("search_order", "search_budget", "search_further")}
    return [{**plain, "search_order": opts["search_order"]}, plain]


def fit_effort(args, ctx, infos, todo):
    """`--fit MINUTES` (OPT-28 step 6): for each effort the stages to search are counted under that effort's own keys
    (saved results differ per effort); its total is that count times the per-stage estimate of lineup's plan for the
    first stage to search (`--plan`, nothing played); `run_cost.choose` picks with those totals against MINUTES. Sets
    the options to the chosen effort, then the keys and the searched set are made again. Returns the new infos.
    Drawings are not in the allowance."""
    left = {}  # effort -> stages to search under its keys
    for name in run_cost.FIT_CANDIDATES:
        a, c = copy.copy(args), dict(ctx)
        lineup.set_effort(a, name)
        c["opts"] = _opts(a)
        left[name] = infos if name == args.effort else stage_infos(args.stages, a, c)
        left[name] = [i for i in left[name] if not i["saved"]]
    first = next((left[n][0] for n in (args.effort, *run_cost.FIT_CANDIDATES) if n in left and left[n]), None)
    if first is None:
        print(f"fit {args.fit:g} min: no stage to search, nothing to choose (effort {args.effort})")
        return infos
    plans = []
    with contextlib.redirect_stdout(io.StringIO()):
        lineup.main(_lineup_argv(args, ctx, first, plan=True), on_plan=plans.append)
    plan = plans[0] if plans else {"seconds": None}
    if plan["seconds"] is None:
        print(f"fit {args.fit:g} min: no estimate (nothing to count), effort {args.effort}")
        return infos
    per = {args.effort: tuple(plan["seconds"]["total"]),
           **{n: tuple(o["seconds"]) for n, o in plan["others"].items()}}
    totals = {n: (len(left[n]) * lo, len(left[n]) * hi) for n, (lo, hi) in per.items() if n in left}
    note = " in all, stages to search: " + ", ".join(f"{n} {len(left[n])}" for n in run_cost.FIT_CANDIDATES)
    chosen, text = lineup.fit_lines(args.fit, totals, plan["rates_source"], note)
    for line in text:
        print(line)
    lineup.set_effort(args, chosen)
    ctx["opts"] = _opts(args)
    return stage_infos(args.stages, args, ctx)


def _context(args):
    """Everything the stages share: the work folder, the pool, the account the captures give and the key inputs."""
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)
    from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
    from gamelab.server import codec
    from gamelab.sim import host
    from gamelab import accounts as registry
    from tools import accounts, phase_buff
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    print(f"work folder: {work_dir()}")
    pool, key = host.pool(), codec.request_key()
    if args.captures:
        caps = args.captures
    else:
        streams = work_dir("captures") / "streams"
        if not streams.is_dir():  # the hot-update work folder has no captures: they are in afk-work
            streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        if not streams.is_dir():
            sys.exit(f"no captures: {streams} does not exist; pass --captures")
        caps, skipped = discover_captures(streams, pool, key)
        print(f"captures used ({len(caps)} of {len(caps) + len(skipped)} in {streams}): {[d.name for d in caps]}")
    try:
        # one account per run: the folders are resolved here, once, and the children and the drawings get this list
        args.account_from = lineup.resolve_account_folders(caps, getattr(args, "account_from", None) or "auto")
        acc = accounts.read_account(caps, pool, key, acct=getattr(args, "acct", None), uid=args.uid,
                                    account_from=args.account_from)
        if acc["name"] is None and registry.load():  # a registry exists: the share folder needs the account's name
            raise registry.AccountError(f"{acc['note']} is not registered: python -m tools.accounts add NAME")
        registry.require_adopted(work_dir())  # nothing is planned into an empty per-account folder before `adopt`
    except registry.AccountError as e:
        print(f"stage_pngs: {e}", file=sys.stderr)
        sys.exit(2)
    except ValueError as e:
        sys.exit(f"{e}: need a login reply (Dn_User) and a stage.startBattleRound in the captures")
    if acc["data"] is None:
        sys.exit(f"no stage.startBattleRound of {acc['note']} in the captures")
    args.uid = acc["uid"]  # every lineup child and share_image call gets the one uid
    user, template, deployed = acc["user"], (acc["up"], acc["data"]), acc["deployed"]
    data = template[1]
    played_data, parts = lineup.play_account(acc, args.account)
    account = lineup.account_info(acc, parts, played_data)
    lineup.print_account(account, acc["note"])
    if line := lineup.unknown_hires(user, getattr(args, "ended_hires", None)):
        print(line)
        # the searches get the others only, so that none says it again; the result key holds no unknown hero anyway
        args.ended_hires = ",".join(map(str, lineup.ended_hires(user, args.buff_date, None, args.ended_hires))) or "none"
    tpl_daily = phase_buff.template_buff(data.self.players[0].buffs)
    if args.buff_date == "now":  # one clock reading for the keys, the search and every drawing (an epoch is accepted)
        args.buff_date = str(int(time.time()))
    elif args.buff_date == "auto":  # the same for auto: regular lines (2, 3) get no daily buff, others `now`
        args.buff_date = f"auto@{int(time.time())}"
    opts = _opts(args)
    tpl_hash, digest, pack, code = lineup.template_hash(data), lineup.captures_digest(user, template, deployed), \
        lineup.pack_hash(), code_digest()
    forms = []
    if args.seed_from == "records":  # once: every stage's key takes the formations of its own group
        from gamelab.paths import InsideRepoError
        try:
            forms = lineup_seeds.load_formations(None)
            print(record_file.line(forms))
        except (InsideRepoError, RuntimeError) as e:
            sys.exit(str(e))
    return {"caps": caps, "account": account, "data": data, "tpl_daily": tpl_daily, "opts": opts,
            "tpl_hash": tpl_hash, "digest": digest, "pack": pack, "code": code, "record_forms": forms,
            "name": acc["name"], "user": user}


def stage_infos(stages, args, ctx, shared=True):
    """The first pass (OPT-28 step 5): per stage its buff, pets, result key, saved path and whether it is saved, all on
    one runtime (`shared`; False = a new runtime per stage, as before, for the test that the keys do not change). A
    stage the config does not know stops the run (SystemExit) before anything is searched."""
    from gamelab.paths import ensure_outside_repo, work_dir
    from gamelab.sim import host
    from tools import phase_buff
    lua = None
    out = []
    for stage in stages:
        if lua is None or not shared:
            lua = host.new_runtime()  # the buff follows each stage's own season: resolve takes the stage
            host.load(lua)
        try:
            mode, buff, buff_text, _ = phase_buff.resolve(lua, args.buff_date, stage, ctx["tpl_daily"])
            group, rule, line, _ = lineup.stage_rows([stage], lua)[stage]
            pets = lineup.use_camp_pet(lua, rule)
            ended = lineup.ended_hires(ctx.get("user"), args.buff_date, lua, getattr(args, "ended_hires", None))
        except ValueError as e:
            sys.exit(str(e))
        played = phase_buff.played(mode, buff, ctx["tpl_daily"])
        seed, found = seed_key(args, group, ctx.get("record_forms", [])), []
        for opts in (ctx["opts"], *full_opts(ctx["opts"])):
            k = result_key(stage, opts, played, ctx["tpl_hash"], ctx["digest"], ctx["pack"], ctx["code"], pets, ctx["account"], seed, ended)
            found.append((k, ensure_outside_repo(work_dir("lineup") / f"{stage}-{k}.json")))
        first = found if getattr(args, "part_asked", True) else [*found[1:], found[0]]  # a full result hides no part that was asked for
        k, path = next((f for f in first if f[1].is_file() and not args.rerun), found[0])
        out.append({"stage": stage, "buff_text": buff_text, "played": played, "line": line, "key": k, "path": path,
                    "saved": path.is_file() and not args.rerun})
    del lua
    return out


def english_text():
    """`gamelab.names.Text` over the English language table, or None when the work folder has none (WEB-1)."""
    from gamelab import names
    table = names.load_table()
    return None if table is None else names.Text(table)


@contextlib.contextmanager
def english(text):
    """Run a block with stdout passed through `tools.names.FilterStream`, so Chinese runs in lineup's lines (artifact
    names) print in English. The tool's bytes are untouched: only what reaches the terminal changes. Worker processes
    are not affected: their fd 1 is /dev/null (READ IN CODE tools/lineup.py `_init_worker`). `text` None: no filter."""
    if text is None:
        yield
        return
    from tools.names import FilterStream
    fs = FilterStream(sys.stdout, text)
    try:
        with contextlib.redirect_stdout(fs):
            yield
    finally:
        fs.flush()


def english_names():
    """({tid: name}, {artifact id: name}) from WORK/hero_names.json and WORK/artifact_names.json (empty when absent)."""
    from gamelab.paths import work_dir
    return tuple(json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
                 for f in (work_dir() / "hero_names.json", work_dir() / "artifact_names.json"))


def names_line(w, heroes, artifacts):
    """The line under a winner's table row: its order in English (a tid with no name prints its id), and the
    artifact's English name (its id when it has none). None when `heroes` is empty (no names file: nothing to say)."""
    if not heroes:
        return None
    line = "order: " + ", ".join(heroes.get(str(t)) or str(t) for t in w["order"])
    if w["artifact"]:
        line += f"; artifact: {artifacts.get(str(w['artifact'])) or w['artifact']}"
    return line


def _lineup_argv(args, ctx, info, plan=False):
    return [*map(str, ctx["caps"]), "--stage", str(info["stage"]), *lineup.run_argv(args),
            *(["--effort", args.effort] if args.effort != "custom" else []),
            *(["--plan"] if plan else ["--json", str(info["path"])])]


def totals(plan, n, top, seeds, rates):
    """Seconds for `n` searched stages from one stage's lineup plan: (low, high, drawings). low = the plan's low (every
    stage already won: team battles only under `--place-when needed`), high = its high (none won). Drawings play at
    most top x seeds battles a stage in one process, at the team rate."""
    lo, hi = plan["seconds"]["total"]
    return n * lo, n * hi, n * top * seeds * rates["team"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog=FULL_SEARCH)
    ap.add_argument("stages", type=int, nargs="+", help="Stage IDs")
    ap.add_argument("--captures", type=Path, nargs="+", help="capture stream folders (default: every readable one in"
                                                              " WORK/captures/streams)")
    ap.add_argument("--rerun", action="store_true", help="search and draw again even when saved")
    ap.add_argument("--min-wins", type=int, default=1, help="draw teams that win at least this many seeds")
    ap.add_argument("--art", type=Path, help="art folder (tools.share_image)")
    ap.add_argument("--no-pictures", action="store_true",
                    help="list the winners and draw nothing; the same command without it draws them from the saved file")
    ap.add_argument("--plan", action="store_true",
                    help="print the stage-set totals (stages saved and to search, battles, time) and stop: plays,"
                         " draws and writes nothing")
    lineup.add_run_options(ap)
    args = ap.parse_args(argv)
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    try:
        lineup.check_account_from(args.account_from)
    except ValueError as e:
        ap.error(str(e))
    if args.score != "win":
        ap.error("--score damage is for tools.lineup: the drawings and the winner selection of tools.stage_pngs rank by wins")
    lineup.check_fit(ap, args)
    lineup.resolve_effort(args)  # with --fit: the default effort, to find the stages to search; fit_effort chooses
    lineup.check_seed_options(ap, args)
    if args.what_if:  # the drawings (share_image) replay the capture's roster, not the upgraded one
        ap.error("--what-if is for tools.lineup: the drawn cards would not play the upgrade")
    if args.workers is not None and args.workers < 1:
        ap.error("--workers must be 1 or more")
    if args.workers is None:  # resolved once and passed on to every lineup.main
        try:
            args.workers = run_cost.default_workers()
        except run_cost.WorkersError as e:
            sys.exit(str(e))
    default_search(args)
    ctx = _context(args)
    ctx["text"] = english_text()
    if ctx["text"] is None:
        from gamelab import names
        print(f"names: no language table at {names.lang_path()}: lineup output stays as the game has it")
    infos = stage_infos(args.stages, args, ctx)
    todo = [i for i in infos if not i["saved"]]
    if args.fit is not None:
        infos = fit_effort(args, ctx, infos, todo)
        todo = [i for i in infos if not i["saved"]]
    print(f"{len(infos)} stages: {len(infos) - len(todo)} saved, {len(todo)} to search")
    show = None
    if todo:
        def show(plan):  # the first searched stage's plan stands for every stage
            if plan["seconds"] is None:
                return
            from gamelab.paths import work_dir
            rates, source = run_cost.load_rates(work_dir("run_cost") / "rates.json", run_cost.host_key())
            top = 0 if args.no_pictures else args.top
            lo, hi, draw = totals(plan, len(todo), top, args.seeds, rates)
            now = time.time()
            clock = lambda sec: time.strftime("%H:%M", time.localtime(now + sec))
            print(f"all {len(todo)} stages to search: {run_cost._dur(lo)} to {run_cost._dur(hi)} (every stage "
                  f"already won to none won), then drawings of up to {top} x {args.seeds} battles a stage in "
                  f"one process, about {run_cost._dur(draw)}; finish {clock(lo + draw)} to {clock(hi + draw)} "
                  f"(local clock; rates: {source})")
    if args.plan:  # a plan only: lineup.main plays nothing and hands its plan to `show`
        if todo:
            with english(ctx["text"]):
                lineup.main(_lineup_argv(args, ctx, todo[0], plan=True), on_plan=show)
        return 0
    with contextlib.ExitStack() as stack:
        if todo:  # one hold for the whole command; lineup.main's own is then a nested no-op
            stack.enter_context(run_cost.keep_awake())
        _run(args, ctx, infos, argv, show)
    return 0


def _run(args, ctx, infos, argv, show=None):
    total = sum(not i["saved"] for i in infos)
    prog = run_cost.Progress(interval=0)  # stage_pngs' own: ticked between stages, so a sleep shows in `asleep`
    spent, done = [], 0
    for info in infos:
        stage, k, path = info["stage"], info["key"], info["path"]
        print(f"stage {stage}: daily buff: {info['buff_text']}")
        if info["saved"]:
            print(f"stage {stage}: results reused from {path}")
        else:
            print(f"stage {stage}: searching teams -> {path}")
            prog.tick(0)
            t0 = time.monotonic()
            with english(ctx.get("text")):
                lineup.main(_lineup_argv(args, ctx, info), on_plan=show if not spent else None)  # the first search's plan
            prog.tick(0)
            spent.append(time.monotonic() - t0)
            done += 1
            mean = sum(spent) / len(spent)
            print(f"stage {stage}: {run_cost.mmss(spent[-1])} awake; {done} of {total} searched; "
                  f"{run_cost._dur(mean * (total - done))} left at the mean of {run_cost._dur(mean)}")
        _draw(args, ctx, info, argv)
    if total:
        print(f"searched {total} stages: {run_cost._dur(sum(spent))} awake, asleep {run_cost.mmss(prog.asleep)} in "
              f"{prog.gaps} gaps (seen between stages)")


def _draw(args, ctx, info, argv):
    from gamelab.paths import ensure_outside_repo
    from tools import share_image
    stage, k, path, played, line = info["stage"], info["key"], info["path"], info["played"], info["line"]
    caps, account, data = ctx["caps"], ctx["account"], ctx["data"]
    tpl_hash, digest = ctx["tpl_hash"], ctx["digest"]
    doc = json.loads(path.read_text(encoding="utf-8"))
    found = doc.get("partial", {}).get(str(stage)) or doc["stages"][str(stage)]  # SIM-23: `partial`: no team wins every seed
    part = budget.note(found.get("searched"))
    if part:
        print(f"stage {stage}: {part}")
    win = winners(found, args.min_wins)
    on_luajit = bool(luajit.stamp())  # a picture plays its battles anew
    no_pictures = on_luajit or args.no_pictures  # the folder and its index stay as they are, so a later run draws
    if win and on_luajit:
        print(f"stage {stage}: no pictures: {luajit.UNCONFIRMED}")
    if not win:
        print(f"stage {stage}: " + (f"a team that wins {args.min_wins} or more of {args.seeds} seeds was {lineup.not_found(found['searched'])}"
                                    if part else f"no team wins {args.min_wins} or more of {args.seeds} seeds"))
    out_dir = ensure_outside_repo(accounts.area(ctx.get("name"), "share") / str(stage))
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {}
    rows = []
    from gamelab.sim.rng import battle_seeds
    run, started = None, False  # the history run starts at the first drawing, so a reused stage logs nothing
    try:
        for w in win:
            png = out_dir / png_name(w)
            note = "not drawn" if no_pictures else "kept"
            if not no_pictures and (args.rerun or index.get("key") != k or not png.is_file()):
                if not started:
                    started = True
                    run = lineup.history_run(
                        args, "stage_pngs", sys.argv[1:] if argv is None else list(argv),
                        lambda: lineup._history_meta(account, tpl_hash, digest, args.ults, played, args,
                                                     [data.seed, *battle_seeds(args.seeds - 1)]),
                        {stage: line})
                try:
                    _, runs, *_ = share_image.render(caps, stage, w["order"], png, w["artifact"], w["seeds"],
                                                     args.ults, args.buff_date, args.art, args.uid,
                                                     args.account, w["slots"], args.account_from,
                                                     run.log if run else None)
                except (ValueError, RuntimeError) as e:
                    print(f"  rank {w['rank']} {w['order']}: not drawn: {e}")
                    continue
                got = sum(r == 1 for _, r, _ in runs)
                note = "drawn" + ("" if got == w["wins"] else f" (WINS DIFFER: saved {w['wins']}, redrawn {got})")
            rows.append((w, png, note))
    finally:
        lineup.history_finish(run)
    if not no_pictures:
        sync_folder(out_dir, k, {png.name for _, png, _ in rows})
    print(f"stage {stage}: {len(rows)} winning teams (wins >= {args.min_wins} of {args.seeds} seeds)")
    print(f"  {'rank':>4}  {'order':<26} {'artifact':<12} {'wins':>6} {'secs':>6} {'damage':>9}  png")
    heroes, artifacts = english_names()
    for w, png, note in rows:
        art = f"{w['artifact']} lv {w['level']}" if w["artifact"] else "template's"
        secs = search_key.secs(w)
        print(f"  {w['rank']:>4}  {str(w['order']):<26} {art:<12} {w['wins']:>3}/{w['seeds']:<2} "
              f"{'' if secs is None else format(secs, '.1f'):>6} "
              f"{w['damage'] / w['seeds'] / 1e9:>8,.1f}B  {png} [{note}]")
        line = names_line(w, heroes, artifacts)
        if line:
            print(f"        {line}")


if __name__ == "__main__":
    sys.exit(main())
