"""OPT-69: the season's upgrade materials (where they come from, what is held, do the tables explain it) and what to buy.

    .venv/bin/python -m tools.upgrades ledger --acct NAME [--out DIR]   # held, earned, left, the next row that pays
    .venv/bin/python -m tools.upgrades check --acct NAME                # is the config all the income? one line answers
    .venv/bin/python -m tools.upgrades plan --acct NAME [--out DIR]     # buy now, undecided, blocked; no battle
    .venv/bin/python -m tools.upgrades value --acct NAME --plan         # the battles that would decide, and the PC command
    .venv/bin/python -m tools.upgrades value --acct NAME                # read what the PC played into valued.json
    .venv/bin/python -m tools.upgrades all --acct NAME [--out DIR]      # ledger, check, record counts, plan: after a login

Why: every pet level costs the catalyst and every advance a vestige, so an order of upgrades is only as good as the list
of what pays them. The rules are in `gamelab/upgrade.py` (pure); this module reads the tables through the hosted runtime
and the logins through `tools.frontier` (`load_context`, `uid_logins`). It plays no battle and sends nothing.

- `ledger` writes `<work>/upgrades/<account>/ledger.json` (`--out DIR`: into that folder) and prints it. "Other" is held +
  spent - earned: what came from elsewhere, or a loss.
- `check` prints `closed: N of N materials; claim pointer: L of L logins; login pairs explained: K of P`. Closed: the
  income of every row equals the cost of every level. A claim pointer counts when it names a row at or below the login's
  points; rows reached and not claimed are said on the next line. A pair is explained when every balance changed by
  exactly the rows taken minus the levels bought. Then the pairs in which something moved, and the search below.
- The search looks for the material ids in every config table by name, so that an income the ledger does not know shows.
  Tables that do not load are counted, not hidden. MEASURED (pack 1463096): they are the variants of a table for other
  server groups (`_early`, `_gray`, `_official`) and a few split-table indexes. `*_Index` files belong to the client's
  index manager and hold row keys only; files in sub-folders are parts of split tables (maps, skills, texts) and are
  counted, not searched.
- DISPLAY names the fields that only list an icon: amounts are 1, and they are the tower's portal and season page and the
  resource bar of the pet view (READ IN CONFIG, `Portal` EntranceType Tower, `TowerSeason`, `Param`
  CampTalentResourceBarAssets).
- `plan` writes `plan.json` beside the ledger. Its rules are in `gamelab/upgrade.py` ("the plan"); gates and prices come from
  `tools.levers`, one level at a time and cumulatively. `gamelab/upgrade_verify.py` and `recheck_gates` then check the file
  with code of their own; the first line has their counts. It reads two files of the same folder:
  - `popular.json`, the counts of `tools.upgrade_records` as `all` writes and stamps them, with today's `stamp` (login, pack,
    account state);
  - `valued.json`, the battles of a value round: {"inputs", "pairs"}. `inputs` are those of `rank-levers.json`
    (docs/sim/optimizer.md, "Explicit levers"); the file is ignored when the account, login, pack, a digest, the season, the
    phase or a played buff is not today's. A pair has "front", "stage", "lever" ("pet:CAMP=+N" or "artifact:TID=+N" from the
    login's level), "flipped", "advanced" (stages) and "verdict"; only "confirmed" that advances a stage counts, and not on a
    blocker that a later search beat.
  The site's page `/upgrades` (`gamelab/web/upgrades.py`) reads `plan.json`: `version`, `called` (the game's own names of the
  upgrades and materials), `valued` (the pairs above), each front's `rows` (the record counts), `season_span` (the season's
  first and last second) and `newer_tables` (are the rows a plan reads the same in a newer pack: equal, differ or unknown) are
  there for it.
- `value` asks which upgrade beats a blocker. The levers are those of the plan without `valued.json`, so that a round does not
  change its own question: of each pet a stage line fields the plain run, through the advance, to the level below the next one
  and to the cap; of the first artifact the levels bought now and through its next skill level. `--plan` sizes them with
  `tools.frontier rank --plan`, plays nothing and prints the command for the PC and the one that reads the result. Both name the
  day the round was sized on (`now` is today's UTC day), because the clock decides the phase and the daily buffs. `plan` on a
  later day needs that `--when` too, else it leaves the round out when the phase or a buff has changed. Without it, it reads
  `frontier/<account>/rank-levers.json`, refuses one of other inputs or options by name, and writes `valued.json`; the
  verdicts are in `gamelab/upgrade.py` (`judge_pairs`). `rank` plays no tower floor. Exit 1: no such document, or a round
  that is not complete.
- When the work folder holds a newer hot-update pack than the one in use, the first line says so: "today's inputs" are
  then those of the pack in use, not of the game.
- Income of the plan is what saved wins of today's inputs reach without a gap: a stage counts with one winning team (as
  `tools.frontier`), a tower floor with a team that wins every seed (as `tools.modes legend-trial`). Wins of an earlier login
  or pack are listed and pay nothing. A stage is one point (MEASURED: `Stage.Point` is 1 on the season's lines).
- The fronts of a pet are the stage lines whose rule reads a pet and, for camp N, tower N; `popular.json` counts a source
  over all its lines, so its teams under a rule that reads no pet are left out.
- Exit codes: 0 done, 1 no login, a table row not understood or a check that failed (not closed, a pointer refused, a field
  the ledger does not know), 2 usage. Unexplained pairs do not fail the check: other income is what they measure.
"""
import argparse
import contextlib
import dataclasses
import io
import json
import re
import shlex
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import upgrade as up  # noqa: E402
from gamelab import upgrade_verify  # noqa: E402

LEDGER_FIELDS = ("StagePointReward.FirstReward", "KnightEpLevel.CampTalentLevelReward", "TowerFloor.Rewards",
                 "CampPetLevel.UpToCost", "FairyLevel.UpToCost", "Item.ID", "Item.key")
DISPLAY = ("Param.AsrValue", "Portal.EpReward", "Portal.EpKeyReward", "TowerSeason.RewardDisplay")

_LUA_TABLES = """function(season)
  for _, n in ipairs{'StagePointReward', 'KnightEpLevel', 'TowerFloor', 'CampPetLevel', 'Fairy', 'FairyLevel'} do
    ed.ConfigMgr:LoadConfigFile(n)
  end
  local o = {}
  local function csv(a)
    local c = {}
    for i = 1, #(a or {}) do c[i] = tostring(a[i]) end
    return table.concat(c, ',')
  end
  local function put(...) o[#o + 1] = table.concat({...}, '\\t') end
  local function rows(t, f)
    for k, r in pairs(t or {}) do if type(k) == 'number' and type(r) == 'table' then f(k, r) end end
  end
  rows(config.StagePointRewardTable[season], function(id, r)
    put('P', id, r.Point, csv(r.FirstReward), csv(r.SecondReward)) end)
  rows(config.KnightEpLevelTable, function(l, r)
    if r.SeasonID == season then put('K', r.KnightLevel, csv(r.CampTalentLevelReward)) end end)
  rows(config.TowerFloorTable[season], function(t, fl) rows(fl, function(n, r)
    put('T', t, n, csv(r.Rewards), tostring(r.UnlockCondition)) end) end)
  rows(config.CampPetLevelTable, function(c, ls) rows(ls, function(l, r)
    put('C', c, l, csv(r.UpToCost), csv(r.SkillID)) end) end)
  rows(config.FairyTable, function(t, r)
    if r.SeasonType == season then
      put('F', t, r.MaxLevel, csv(r.ComposeASR), csv(r.SkillUnlockFairyLevel))
      rows(config.FairyLevelTable[t], function(l, x) put('L', t, l, csv(x.UpToCost)) end)
    end end)
  put('S', csv(ed.IdleConfig.SeasonLineTypes_Ep))
  return table.concat(o, '\\n')
end"""

_LUA_SEARCH = """function(names, ids)
  local want, out, bad = {}, {}, 0
  for i in string.gmatch(ids, '%d+') do want[tonumber(i)] = true end
  for n in string.gmatch(names, '[^,]+') do
    local ok = pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
    local tb = rawget(config, n .. 'Table')
    if not ok or type(tb) ~= 'table' then bad = bad + 1 else
      local seen, cnt = {}, {}
      local function hit(f) cnt[f] = (cnt[f] or 0) + 1 end
      local function walk(v, f)
        if seen[v] then return end
        seen[v] = true
        for k, x in pairs(v) do
          if want[k] then hit('key') end
          local g = type(k) == 'string' and k or f
          if type(x) == 'table' then walk(x, g) elseif want[x] then hit(g or '?') end
        end
      end
      walk(tb, nil)
      for f, c in pairs(cnt) do out[#out + 1] = n .. '.' .. f .. '=' .. c end
    end
  end
  table.sort(out)
  return table.concat(out, '\\n'), bad
end"""


def _csv(s):
    return [x for x in s.split(",") if x]


def parse_tables(text, season):
    """`up.Tables` from the lines of `_LUA_TABLES`. Values stay text where a list is judged later (`up.triples`)."""
    tb = up.Tables(season, {}, {}, {}, {}, {}, {}, {})
    for line in text.splitlines():
        k, *v = line.split("\t")
        if k == "P":
            tb.points[int(v[0])] = (int(v[1]), _csv(v[2]), _csv(v[3]))
        elif k == "K":
            tb.resonance[int(v[0])] = _csv(v[1])
        elif k == "T":
            tb.floors.setdefault(int(v[0]), {})[int(v[1])] = (_csv(v[2]), v[3])
        elif k == "C":
            tb.pet_costs.setdefault(int(v[0]), {})[int(v[1])] = _csv(v[2])
            tb.pet_skills.setdefault(int(v[0]), {})[int(v[1])] = bool(_csv(v[3]))
        elif k == "F":
            tb.artifacts[int(v[0])] = (int(v[1]), _csv(v[2]), sorted(int(x) for x in _csv(v[3])))
        elif k == "L":
            tb.artifact_costs.setdefault(int(v[0]), {})[int(v[1])] = _csv(v[2])
        else:
            tb.lines = tuple(int(x) for x in _csv(v[0]))
    return tb


def read_tables(lua, season):
    return parse_tables(str(lua.eval(_LUA_TABLES)(season)), season)


def login_of(ms, user, tb):
    """`up.Login` of a login reply (`Dn_User`)."""
    st = next((s for s in user.stages if int(s.season) == tb.season), None)
    points = {}
    for i in (st.stageLineInfos if st is not None else ()):
        points.setdefault(int(i.type), int(i.point))
    items = Counter()
    for i in user.items:
        items[int(i.tid)] += int(i.amount)
    return up.Login(ms, sum(points.get(l, 0) for l in tb.lines),
                    None if st is None else (int(st.lastRewardID), int(st.rewardIndex)), int(user.knight.epLv),
                    {int(t.typ): int(t.level) for t in user.tower.towers} if int(user.tower.seasonType) == tb.season
                    else {}, {int(p.camp): int(p.lv) for p in user.campPet.campPets},
                    {int(f.tid): int(f.level) for f in user.fairies}, dict(items))


def search(lua, config_dir, ids):
    """({"Table.Field": hits} of the ids over the config tables by name, tables, not loaded, files in sub-folders)."""
    names = sorted(p.stem for p in Path(config_dir).glob("*.luae") if "_Index" not in p.stem)
    found, bad = lua.eval(_LUA_SEARCH)(",".join(names), ",".join(map(str, ids)))
    hits = {f: int(n) for f, n in (x.rsplit("=", 1) for x in str(found).splitlines())}
    return hits, len(names), int(bad), sum(1 for _ in Path(config_dir).glob("*/**/*.luae"))


def _at(n):
    if n["gate"] == "claim now":
        return f"{n['source']} {n['at']} (claim now): {n['amount']:,}"
    name = {up.POINTS: "point", up.RESONANCE: "resonance level"}.get(n["source"], f"tower {n['tower']} floor")
    gate = "" if n["gate"] == "no condition" else f", {n['gate']}"
    return f"{name} {n['at']} (+{n['ahead']}{gate}): {n['amount']:,}"


def ledger_lines(doc):
    out = [f"ledger: season {doc['season']}, {doc['points']:,} stage points, resonance {doc['resonance']}, "
           f"{doc['unclaimed_rows']} point rewards reached and not claimed"]
    for m in doc["materials"]:
        out.append(f"{m['label']}: held {m['held']:,}; earned {m['earned']:,} of {m['total']:,}, left {m['left']:,}; "
                   f"spent {m['spent']:,}; other {m['other']:+,}")
        for s, v in m["sources"].items():
            out.append(f"  {s}: {v['rows']} rows, {v['total']:,} in all, {v['earned']:,} earned, {v['left']:,} left")
        out.append("  next: " + ("; ".join(_at(n) for n in m["next"]) or "nothing left"))
    return out


def check_doc(tb, logins, hits, tables, not_loaded, sub_files):
    """The counts of `check`."""
    pay = up.closed(tb)
    refused, behind = [], 0
    for x in logins:
        try:
            behind += up.check_login(tb, x) > 0
        except up.LedgerError as e:
            refused.append(str(e))
    return {"closed": {str(i): list(v) for i, v in pay.items()}, "logins": len(logins), "refused": refused,
            "behind": behind, "pairs": up.pairs(tb, logins), "hits": hits, "tables": tables, "not_loaded": not_loaded,
            "sub_files": sub_files, "unknown": sorted(set(hits) - set(LEDGER_FIELDS) - set(DISPLAY))}


def check_lines(doc, labels):
    ps = doc["pairs"]
    ok = sum(a == b for a, b in doc["closed"].values())
    out = [f"closed: {ok} of {len(doc['closed'])} materials; claim pointer: {doc['logins'] - len(doc['refused'])} of "
           f"{doc['logins']} logins; login pairs explained: {sum(p['status'] == 'explained' for p in ps)} of {len(ps)}"]
    out += [f"  not closed: {labels[int(i)]}: income {a:,}, cost {b:,}" for i, (a, b) in doc["closed"].items() if a != b]
    out += [f"  refused: {why} (x{n})" for why, n in Counter(doc["refused"]).items()]
    out.append(f"  point rewards reached and not claimed: at {doc['behind']} logins")
    moved = [(n, p) for n, p in enumerate(ps, 1) if p["moved"]]
    resets = sum(p["status"] == "reset seen" for p in ps)
    out.append(f"pairs in which a material moved: {len(moved)}, explained "
               f"{sum(p['status'] == 'explained' for _, p in moved)}; reset seen {resets}")
    for n, p in moved:
        out.append(f"  pair {n}: {p['status']}")
        out += [f"    {labels[i]}: change {m['change']:+,} = income {m['income']:,} - spend {m['spend']:,}, residual "
                f"{m['residual']:+,}" for i, m in p["materials"].items() if any(m.values())]
    out.append(f"tables searched for the materials: {doc['tables'] - doc['not_loaded']:,} of {doc['tables']:,}, "
               f"{doc['not_loaded']} did not load; {doc['sub_files']:,} files in sub-folders not searched")
    out.append("  fields the ledger does not know: " + (", ".join(f"{f} ({doc['hits'][f]})" for f in doc["unknown"])
                                                       or "none"))
    return out


def failed(doc):
    return bool(doc["refused"] or doc["unknown"] or any(a != b for a, b in doc["closed"].values()))


def out_folder(args):
    from tools import accounts
    return Path(args.out) if args.out else accounts.area(args.area_name, "upgrades")


def write_doc(args, name, doc):
    from gamelab.paths import ensure_outside_repo
    out = ensure_outside_repo(out_folder(args) / name)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")


def floor_gate(ctx, season):
    """`gate(cond)` of a TowerFloor UnlockCondition as `tools.modes.unlocked` judges it; None (not evaluated) for a string
    it does not read and for a term whose phase or season day is not known."""
    days = []

    def gate(cond):
        from tools import modes
        text = str(cond)
        if "EpActiveDays" in text and not days:
            days.append(modes.season_days(modes.read_season_open(ctx["lua"], season), ctx["now"]))
        day = days[0] if days else None
        try:
            if modes.unlocked(text, ctx["phase"], day):
                return True
        except ValueError:
            return None
        unknown = ("EpActiveDays" in text and day is None) or ("IsSeasonPhase" in text and ctx["phase"] is None)
        return None if unknown else False
    return gate


# ---- the plan ----------------------------------------------------------------------------------------------------------

PUSH, WINNERS, TRIAL = "own push plan", "own saved winners ahead", "own Legend Trial winners"
LINES_RECORDS, TOWER_RECORDS = "stages", "Legend Trial"  # the mode names of tools.upgrade_records
STAMP = ("login_ms", "pack_hash", "state")
PACK = r"(\d+)(?:-([0-9a-f]{8}))?"  # a patch number, with the sha8 of a second pack of the patch


def patches(work):
    """{patch number: {pack: [where]}} of the hot-update packs in a work folder: a pulled `android/hotupdate-N/igame.pkg` is
    raw; `igame-hotupdate-*` and `packscope/*/igame` are decoded, by the `build` of their manifest, else (only parts of the pack
    decoded) by an `igame-hotupdate-N` name whose raw pack is there: some folders are named after a date. `pack` is "" for the
    first one of a patch and the sha8 of `hotupdate-N-<sha8>` for another (`keep_pack` of tools/emu.py)."""
    out = {}
    for p in sorted(Path(work, "android").glob("hotupdate-*/igame.pkg")):
        m = re.fullmatch("hotupdate-" + PACK, p.parent.name)
        if m:
            out.setdefault(int(m[1]), {})[m[2] or ""] = ["raw"]
    for d in sorted([*Path(work).glob("igame-hotupdate-*"), *Path(work, "packscope").glob("*/igame")]):
        n, pack = pack_of(d)
        m = re.fullmatch("igame-hotupdate-" + PACK, d.name)
        if n is None and m and int(m[1]) in out and any(d.iterdir()):
            n, pack = int(m[1]), m[2] or ""
        if n is not None and "decoded" not in out.setdefault(n, {}).setdefault(pack, []):
            out[n][pack].append("decoded")
    return out


def build_of(folder):
    """The `build` of a decoded pack's manifest, or ""."""
    try:
        with open(Path(folder) / "manifest.json", encoding="utf-8") as f:
            return str(json.load(f)["build"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def pack_of(folder):
    """(patch number, pack) as `patches` has them, from the `build` of a decoded pack's manifest (`hotupdate-N`,
    `hotupdate-N-<sha8>`, either with `+...` for a mixed one), or (None, "")."""
    m = re.match(f"hotupdate-{PACK}(?:\\+|$)", build_of(folder))
    return (int(m[1]), m[2] or "") if m else (None, "")


def patch_of(folder):
    """The hot-update number of a decoded pack, or None."""
    return pack_of(folder)[0]


def newer_pack(in_use, work):
    """One line when `work` holds a newer pack than the decoded folder `in_use`, or a second one of the same patch, which may be
    newer; else None."""
    now, have = patch_of(in_use), patches(work)
    top = max(have, default=0)
    packs = have.get(top, {})
    if top < (now or 0) or top == (now or 0) and len(packs) < 2:
        return None
    if top == now:
        return (f"NEWER PACK: the work folder holds {len(packs)} packs of hot-update {top}, which this run reads: \"today's "
                "inputs\" below may be of the older one")
    where = " and ".join(w for w in ("raw", "decoded") if any(w in x for x in packs.values()))
    many = f", {len(packs)} packs" if len(packs) > 1 else ""
    return (f"NEWER PACK: the work folder holds hot-update {top} ({where}{many}), this run reads "
            f"{now or 'a pack without a hot-update number'}: \"today's inputs\" below are of the older pack")


def decoded_dir(work, patch):
    """The folder with the config tables of a hot-update pack that is decoded in `work`, None when there is none."""
    for d in sorted([*Path(work).glob("igame-hotupdate-*"), *Path(work, "packscope").glob("*/igame")]):
        if patch_of(d) == patch and (d / "Config").is_dir():
            return d
    return None


def tables_digest(folder, season):
    """A digest of the rows that a plan of `season` reads in the decoded pack `folder`: costs, income, gates and phases. For a
    process of its own: the engine host keeps the first pack it reads."""
    from gamelab.sim import host
    from tools import frontier, levers, modes
    host.igame_dir = lambda: Path(folder)
    lua = host.new_runtime()
    host.load(lua)
    tb, r = read_tables(lua, season), levers.load_rules(lua)
    ours = lambda table: {k: v for k, v in table.items() if k in tb.artifacts}  # noqa: E731  no other artifact is planned

    def canon(x):
        if isinstance(x, dict):
            return sorted((repr(k), canon(v)) for k, v in x.items())
        return [canon(v) for v in x] if isinstance(x, (list, tuple)) else repr(x)
    return frontier.sha(json.dumps(canon([dataclasses.asdict(tb), r.phases.get(season), r.ep_total, r.knight_max_ep, r.knight_gap,
                                          r.pet_levels, r.pet_phases, ours(r.fairy_info), ours(r.fairy_levels),
                                          modes.read_season_open(lua, season)])).encode())


def newer_tables(in_use, work, season):
    """"equal", "differ" or "unknown": the rows that a plan reads, in the newest pack of `work` against the pack in use. Of two
    packs of one patch the names do not say which is newer: "unknown"."""
    have = patches(work)
    top = max(have, default=0)
    if len(have.get(top, {})) > 1:
        return "unknown"
    new, out = decoded_dir(work, top), []
    for folder in (in_use, new) if new else ():
        code = "import sys; from tools import upgrades; print(upgrades.tables_digest(sys.argv[1], int(sys.argv[2])))"
        got = subprocess.run([sys.executable, "-c", code, str(folder), str(season)], capture_output=True, text=True,
                             cwd=str(Path(__file__).resolve().parent.parent))
        out.append(got.stdout.split()[-1] if got.returncode == 0 and got.stdout.split() else None)
    return "unknown" if None in out or not out else "equal" if out[0] == out[1] else "differ"


def stamp_of(today):
    return {k: today[k] for k in STAMP}


def read_stamped(path, today):
    """(the document of a file of today's login, pack and state, why not)."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, RecursionError) as e:
        return None, f"not readable ({type(e).__name__})"
    if not isinstance(doc, dict) or doc.get("stamp") != stamp_of(today):
        return None, "of another login, pack or account state"
    return doc, None


def valued_differs(inputs, ctx, season):
    """The names of the `inputs` of `valued.json` that are not today's."""
    from tools import frontier, history, levers, stage_pngs
    now = {**ctx["today"], "engine": history.engine_digest(), "code": stage_pngs.code_digest(), "season": season,
           "phase": ctx["phase"]}
    for name, module in (("levers_py", levers), ("frontier_py", frontier)):
        now[name] = frontier.sha(Path(module.__file__).read_bytes())[:16]
    out = [k for k in ("uid", "state", "login_ms", "pack_hash", "engine", "code", "levers_py", "frontier_py", "season", "phase")
           if inputs.get(k) != now[k]]
    for stage, b in sorted(inputs["buffs"].items()):
        if (b["id"], b["level"], b["mode"]) != tuple(ctx["buff_for"](int(stage))):
            return out + ["buffs"]
    return out


def read_valued(path, ctx, season):
    """(pairs of a `valued.json` of today's inputs, note or None)."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        differs = valued_differs(doc["inputs"], ctx, season)
        pairs = doc["pairs"]
    except FileNotFoundError:
        return [], None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        return [], f"valued.json is not readable ({type(e).__name__}): its rows are ignored"
    if differs:
        return [], f"valued.json is of other inputs ({', '.join(differs)}): its rows are ignored"
    return pairs, None


def valued_rows(pairs, levels, tb):
    """The confirmed levers as rows for `up.Planner`: {"target", "to", "flips", "advanced"}, one a lever over its blockers. A
    pair that advances nothing, because an earlier blocker still stands, is no reason to buy. LedgerError for a pair it does
    not understand, and for a lever that goes to a level without a cost row in `tb`."""
    from tools import levers
    out = {}
    try:
        for p in pairs:
            if p["verdict"] != "confirmed" or int(p["advanced"]) <= 0:
                continue
            lever = levers.parse(p["lever"])
            t = (lever.kind, lever.target)
            if t not in levels or not lever.amount:
                continue
            row = out.setdefault(levers.text(lever), {"target": t, "to": levels[t] + lever.amount, "flips": 0, "advanced": 0})
            row["flips"] += 1
            row["advanced"] += int(p["advanced"])
    except (KeyError, TypeError, ValueError) as e:
        raise up.LedgerError(f"valued.json: a pair not understood ({type(e).__name__}: {e})") from None
    for row in out.values():
        kind, n = row["target"]
        costs = (tb.pet_costs if kind == up.PET else tb.artifact_costs).get(n, {})
        gone = [x for x in range(levels[row["target"]] + 1, row["to"] + 1) if x not in costs]
        if gone:
            raise up.LedgerError(f"valued.json: {kind}:{n} to level {row['to']}: level {gone[0]} is not in the cost table")
    return list(out.values())


def own_sources(doc, trial_fresh):
    """[(PUSH, WINNERS or TRIAL, of today's inputs, counts)] of `popular.json`. The labels are those `tools.upgrade_records`
    prints; `trial_fresh(date)` judges the tower files of a date, which the label does not say."""
    out = []
    for label, r in doc["own"].items():
        name = next((n for n in (PUSH, WINNERS, TRIAL) if label.startswith(n)), None)
        if name is None or not r["teams"]:
            continue
        if name == PUSH:
            fresh = "(the newest login and this pack)" in label
        elif name == WINNERS:
            m = re.search(r"\((\d+) of today's inputs\)", label)
            fresh = m is not None and int(m[1]) == r["teams"]
        else:
            m = re.search(r"\((\d{4}-\d{2}-\d{2}),", label)
            fresh = m is not None and trial_fresh(m[1])
        out.append((name, fresh, r))
    return sorted(out, key=lambda s: (PUSH, WINNERS, TRIAL).index(s[0]))


def art_target(key):
    """The target of an artifact key of `popular.json` (an id as text); "none" and "not named" stay text."""
    return (up.ARTIFACT, int(key)) if key.isdigit() else key


def fronts_of(doc, trial_fresh, line_name, towers, camps):
    """[`up.Front`] from `popular.json`. `camps` {camp name: camp}, `towers` the tower numbers; `line_name` names the stage lines whose rule reads a pet."""
    from tools.upgrade_records import NO_PET, NO_RULE
    line, trial, arts = [], {}, {"stage lines": [], TOWER_RECORDS: []}
    for name, fresh, r in own_sources(doc, trial_fresh):
        pets = {(up.PET, camps[k]) if k in camps else None if k == NO_PET else k: n
                for k, n in r["pets"].items() if k != NO_RULE}
        if name == TRIAL:
            for t in towers:
                if pets.get((up.PET, t)):
                    trial[t] = [up.Source(name, fresh, {(up.PET, t): pets[(up.PET, t)]})]
        elif pets:
            line.append(up.Source(name, fresh, pets))
        if r["artifacts"]:
            arts[TOWER_RECORDS if name == TRIAL else "stage lines"].append(up.Source(
                name, fresh, {art_target(k): n for k, n in r["artifacts"].items()}))

    def top(mode, field, target):
        table = doc["modes"].get(mode, {}).get(field)
        return target(max(table, key=lambda k: (table[k]["teams"], k))) if table else None
    tower_pets = doc["modes"].get(TOWER_RECORDS, {}).get("pets", {})
    fielded = {camps.get(k) for k in tower_pets}
    return ([up.Front(line_name, up.PET, line, top(LINES_RECORDS, "pets", lambda k: (up.PET, camps.get(k))))] if line else []
            ) + [up.Front(f"tower {t}", up.PET, s, (up.PET, t) if t in fielded else None) for t, s in sorted(trial.items())
                 ] + [up.Front(n, up.ARTIFACT, s, top(TOWER_RECORDS if n == TOWER_RECORDS else LINES_RECORDS, "artifacts",
                                                     art_target)) for n, s in arts.items() if s]


def benchmark_rows(doc, front, camps, levels):
    """The records of a front's mode, at most the three most fielded: [{"target", "name", "teams", "of", "levels" (the
    quartiles), "own"}], None when the mode has none. Never a vote."""
    m = doc["modes"].get(LINES_RECORDS if front.name != TOWER_RECORDS and not front.name.startswith("tower ")
                         else TOWER_RECORDS)
    if m is None:
        return None
    table, of = (m["pets"], m["with_pet"]) if front.kind == up.PET else (m["artifacts"], m["teams"])
    if front.name.startswith("tower "):  # a tower fields its own camp's pet: only that row is this front's
        table = {k: v for k, v in table.items() if (up.PET, camps.get(k)) in front.sources[0].counts}
        of = sum(r["teams"] for r in table.values())
    out = []
    for k, r in sorted(table.items(), key=lambda kv: -kv[1]["teams"])[:3]:
        t = (up.PET, camps.get(k)) if front.kind == up.PET else art_target(k)
        out.append({"target": t, "name": k if front.kind == up.PET else doc["artifact_names"].get(k, k), "teams": r["teams"],
                    "of": of, "levels": r["levels"], "own": levels.get(t)})
    return out


def benchmark(doc, front, camps, levels):
    """`benchmark_rows` as one text, ours beside."""
    rows = benchmark_rows(doc, front, camps, levels)
    if rows is None:
        return "no records"
    return "; ".join(f"{r['name']} {r['teams']:,} of {r['of']:,}" + (
        " (level quartiles {}/{}/{}".format(*r["levels"]) if r["levels"] else " (level not known")
        + (f", ours {r['own']})" if r["own"] is not None else ")") for r in rows) or "none fielded"


def offerer(rules):
    """`offer` of `up.Planner` over `tools.levers`; the state is (BtData, LeverContext, roster)."""
    from tools import levers

    def offer(state, target):
        data, lctx, roster = state
        kind, i = target
        table = rules.pet_levels[i] if kind == up.PET else rules.fairy_levels[i]
        level = next(p.lv for p in data.self.players[0].campPets if p.camp == i) if kind == up.PET else lctx.fairies[i]
        if level + 1 not in table or (kind == up.ARTIFACT and level >= rules.fairy_info[i][0]):
            return state, None
        after, _, res = levers.apply(data, {}, levers.parse(f"{kind}:{i}=+1"), rules, lctx)
        missing = [] if table[level + 1][1] else [f"level {level + 1} has no cost row"]
        if res.artifact:
            lctx = dataclasses.replace(lctx, fairies={**lctx.fairies, **res.artifact})
        return (after, lctx, roster), up.Priced(res.gate, dict(res.cost), [*res.unresolved, *missing])
    return offer


def raise_resonance(rules, state, to):
    """(state after it, `up.Priced`) of raising the resonance to level `to`."""
    from tools import levers
    data, lctx, roster = state
    try:
        after, new, res = levers.apply(data, roster, levers.parse(f"resonance=+{to - lctx.knight_ep}"), rules, lctx)
    except levers.LeverError as e:
        return state, up.Priced(f"locked ({e})", {}, [])
    return (after, dataclasses.replace(lctx, knight_ep=to), new), up.Priced(res.gate, dict(res.cost), list(res.unresolved))


def recheck_gates(doc, state, rules, tb, login, held, gate):
    """[(step index or None, what is wrong)] of a plan file: every buy and resonance step applied again with `tools.levers`,
    cumulatively, must be open and cost what the file says; at every round each chain must end where the gates, the table
    and the season's open income (`gate(cond)` of a floor) end it, no level sooner or later."""
    from tools import levers
    data, lctx, roster = state
    fails, rounds = [], {r["at"]: r for r in doc["rounds"]}
    have = Counter({f"{k[0]}:{k[1]}": a for k, a in held.items()})  # held, and what the open rows not taken still pay
    for r in up.income_rows(tb):
        if not up.taken(r, login) and (r.cond is None or gate(r.cond) is True):
            have.update({f"{up.ITEM}:{i}": a for i, a in r.pays.items()})

    def level_of(t):
        kind, i = t.split(":")
        return lctx.fairies[int(i)] if kind == up.ARTIFACT else next(
            p.lv for p in data.self.players[0].campPets if p.camp == int(i))

    def ends(caps):
        """{target: the last level of its chain}, found again for the targets of `caps`."""
        rows, plain = {}, {}
        for t in caps:
            kind, i = t.split(":")
            costs, at = (tb.pet_costs if kind == up.PET else tb.artifact_costs)[int(i)], level_of(t)
            skills = ({l for l, x in tb.pet_skills[int(i)].items() if x} if kind == up.PET else set(tb.artifacts[int(i)][2]))
            last = max(costs) if kind == up.PET else tb.artifacts[int(i)][0]
            rows[t] = []
            for level in range(at + 1, last + 1):
                if not costs.get(level):
                    break
                res = lever(f"{t}=+{level - at}")[2]
                if res.gate != "open" or res.unresolved:
                    break
                cost = {f"{k[0]}:{k[1]}": a for k, a in up.assets(costs[level], t).items()}
                rows[t].append((level, cost))
                if level not in skills:
                    plain.setdefault(kind, set()).update(cost)
        out = {}
        for t, levels_ in rows.items():
            need, out[t] = Counter(), level_of(t)
            for level, cost in levels_:
                need.update({k: a for k, a in cost.items() if k not in plain.get(t.split(":")[0], ())})
                if any(a > have[k] for k, a in need.items()):
                    break
                out[t] = level
        return out

    def lever(text):
        return levers.apply(data, roster, levers.parse(text), rules, lctx)
    for n, s in enumerate([*doc["timeline"], None]):
        caps = rounds.get(n, {"caps": {}})["caps"]
        fails += [(None, f"round at step {n + 1}: the chain of {t} ends at {end}, the file says {caps[t]}")
                  for t, end in ends(caps).items() if end != caps[t]]
        if s is None:
            continue
        have.subtract(s.get("cost", {}))
        if s["kind"] not in ("buy", "resonance"):  # a claim or a play turns income that was coming into balance
            continue
        after, new, res = lever(f"{s['target']}=+1" if s["kind"] == "buy" else f"resonance=+{s['to'] - s['from']}")
        if res.gate != "open" or res.unresolved:
            fails.append((n, f"step {n + 1}: {res.gate}" + (f"; {res.unresolved}" if res.unresolved else "")))
        elif {f"{k[0]}:{k[1]}": a for k, a in res.cost.items()} != s["cost"]:
            fails.append((n, f"step {n + 1}: the lever's cost is not the file's"))
        data, roster = after, new
        lctx = dataclasses.replace(lctx, fairies={**(lctx.fairies or {}), **res.artifact},
                                   knight_ep=s["to"] if s["kind"] == "resonance" else lctx.knight_ep)
    return fails


def proofs(entries, key, won, ctx, buff_for):
    """{position: (won, of today's inputs, file)} of saved results. `key(entry)` gives the position or None; results of
    today's inputs decide a position when it has any, as `frontier.stage_verdicts`; what-if results and other accounts'
    are left out."""
    from gamelab.accounts import result_is_of
    from tools import frontier
    rows = {}
    for e in entries:
        k, inputs = key(e), e["inputs"]
        acc = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
        if k is None or inputs.get("what_if") or not result_is_of(acc, ctx["uid"], ctx["unlabelled"]):
            continue
        try:
            w = bool(won(e))
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
        rows.setdefault(k, []).append((frontier.is_fresh(inputs, ctx["today"], buff_for, e["stage"]), w, e["file"]))
    out = {}
    for k, rs in rows.items():
        fresh, w, name = max(rs)  # today's before earlier, then a win, then the newest name
        out[k] = (w, fresh, name)
    return out


def tower_proofs(entries, ctx):
    """({tower: {floor: proof}}, {date: every file of the date is of today's inputs}) of the `legend-trial-*` files."""
    from tools import modes
    from tools.upgrade_records import TOWER_FILE

    def won(e):
        return modes.best_team(e["doc"])[1] >= len(e["inputs"]["seed_list"]) > 0

    def key(e):
        m = TOWER_FILE.fullmatch(e["file"])
        return m and (int(m[2]), int(m[3]))
    buff = lambda _: (None, None, "none")  # noqa: E731  a battle run plays no daily buff
    out, dates = {}, {}
    for (t, f), v in proofs(entries, key, won, ctx, buff).items():
        out.setdefault(t, {})[f] = v
    for v in proofs(entries, lambda e: e["file"] if key(e) else None, won, ctx, buff).values():
        d = TOWER_FILE.fullmatch(v[2])[1]
        dates[d] = dates.get(d, True) and v[1]
    return out, dates


def most_wins(doc):
    """The most seeds one team wins in a saved stage document, by the rule that decides a blocker (`frontier.saved_winners`):
    `ranking` alone holds the default squares, a team can win on its own squares in `placed` or with another artifact."""
    from tools import frontier
    return max((w["wins"] for w in frontier.saved_winners(doc, 0)), default=0)


def read_reach(ctx, tb, login, gate):
    """([{kind, name, tower, at, last, today, earlier, stop, files}] of the point lines and the towers, tower_fresh)."""
    from gamelab.web.data import saved_entries
    from tools import capture_coverage, frontier
    out = []
    live = [x for x in frontier.classify_lines(ctx["progress"], ctx["catalog"], ctx["phase"])[0] if x[0]["line"] in tb.lines]
    entries = [e for d in frontier.lineup_dirs() for e in saved_entries(d)[0]] if live else []
    for row, cur, point in live:
        at = frontier.line_position(row, cur, point)[0] - 1
        last = min(row["last"], row["caps"].get(ctx["phase"]) or row["last"])
        got = proofs(entries, lambda e: e["stage"] if isinstance(e["stage"], int) and at < e["stage"] <= last else None,
                     lambda e: most_wins(e["doc"]) >= 1, ctx, ctx["buff_for"])
        out.append({"kind": up.POINTS, "name": row["kind"], "tower": None, **up.reach(at, last, got), "got": got,
                    "base": row["first"] - 1})
    got, dates = tower_proofs(saved_entries(capture_coverage.main_work() / "modes" / (ctx["name"] or ""))[0], ctx)
    for t, floors in sorted(tb.floors.items()):
        r = up.reach(login.floors.get(t, 0), max(floors), got.get(t, {}), lambda n: gate(floors[n][1]) is True)
        out.append({"kind": up.TOWER, "name": f"tower {t}", "tower": t, **r, "got": got.get(t, {}), "base": 0})
    for r in out:
        got = r.pop("got")
        r["files"] = sorted({got[n][2] for n in range(r["at"] + 1, r["today"] + 1)})
        r["earlier_files"] = sorted({got[n][2] for n in range(r["today"] + 1, r["earlier"] + 1)})
    return out, lambda date: dates.get(date, False)


def income_of(tb, login, reaches):
    """(play entries, Counter they pay, stages, floors) of the wins of today's inputs, and the same entries for what only an
    earlier login or pack won: ([...], Counter, S, F, [...])."""
    plays, later, total = [], [], Counter()
    stages = floors = 0
    points, points2 = login.points, login.points
    lines = [r for r in reaches if r["kind"] == up.POINTS]
    if lines:
        s = sum(r["today"] - r["at"] for r in lines)
        s2 = sum(r["earlier"] - r["today"] for r in lines)
        points, points2, stages = login.points + s, login.points + s + s2, s
        for out, a, b, x, y, k in ((plays, login.points, points, "at", "today", "files"),
                                   (later, points, points2, "today", "earlier", "earlier_files")):
            if b > a:
                got = up.pays(tb, up.POINTS, a, b)
                out.append({"source": up.POINTS, "name": "; ".join(
                    f"{r['name']} {r[x] - r['base'] + 1} to {r[y] - r['base']}" for r in lines if r[y] > r[x]),
                    "from": a, "to": b, "files": sorted({f for r in lines for f in r[k]}), "pays": got})
    for r in reaches:
        if r["kind"] != up.TOWER:
            continue
        floors += r["today"] - r["at"]
        for out, a, b, k in ((plays, r["at"], r["today"], "files"), (later, r["today"], r["earlier"], "earlier_files")):
            if b > a:
                out.append({"source": up.TOWER, "name": f"{r['name']} floors {a + 1} to {b}", "tower": r["tower"], "from": a,
                            "to": b, "files": r[k], "pays": up.pays(tb, up.TOWER, a, b, r["tower"])})
    for p in plays:
        total.update(p["pays"])
    return plays, total, stages, floors, later


def nearest(rows, login, key, gate, reaches):
    """The nearest row that pays a material, open ones first, and what saved wins say about it; None when none is left."""
    if key[0] != up.ITEM:
        return None
    got = up.next_rows(rows, login, key[1], gate)
    if not got:
        return None
    n = min(got, key=lambda n: (n["gate"] not in ("open", "no condition", "claim now"), n["ahead"]))
    if n["source"] == up.TOWER:
        r = next((r for r in reaches if r["tower"] == n["tower"]), None)
        today, earlier = (r["today"], r["earlier"]) if r else (0, 0)
    elif n["source"] == up.POINTS:
        lines = [r for r in reaches if r["kind"] == up.POINTS]
        today = login.points + sum(r["today"] - r["at"] for r in lines)
        earlier = login.points + sum(r["earlier"] - r["at"] for r in lines)
    else:
        return {**n, "proof": "not a battle"}
    return {**n, "proof": "won on today's inputs" if n["at"] <= today else
            "won on an earlier login or pack, needs a fresh run" if n["at"] <= earlier else "no saved win reaches it"}


def covering_row(rows, login, trade, gate, reaches, resonance_why):
    """The next income row that would cover the shortfall of a `trade`, else the largest of the next rows: `nearest`'s
    entry with "covers" and why it is not counted."""
    got = [n for n in up.next_rows(rows, login, trade["material"][1], gate) if n["gate"] != "claim now"]
    if not got:
        return None
    n = min(got, key=lambda n: (n["amount"] < trade["short"], n["gate"] not in ("open", "no condition"), n["ahead"]
                                if n["amount"] >= trade["short"] else -n["amount"]))
    one = [r for r in rows if r.source == n["source"] and r.tower == n["tower"] and r.at == n["at"]]
    proof = resonance_why if n["source"] == up.RESONANCE else nearest(one, login, trade["material"], gate, reaches)["proof"]
    return {**n, "covers": n["amount"] >= trade["short"], "proof": proof}


def value_levers(target, level, advances, cap, bought):
    """The +N a value round should play for a target at `level`: a pet's plain run, through the next advance, to the level
    below the one after, to the cap; an artifact's levels bought now and through its next skill level."""
    first = next((a for a in sorted(advances) if level < a <= cap), cap)
    second = next((a for a in sorted(advances) if first < a <= cap), cap + 1)
    to = {first - 1, first, second - 1, cap} if target[0] == up.PET else {bought, first}
    return sorted(x - level for x in to if x > level)


def build_plan(tb, login, state, held, offer, gate, reaches, valued=(), fronts=None, resonance=None):
    """The plan as data. The timeline is the claim, the resonance steps that are open and covered (`resonance(state, to)` ->
    (state, `up.Priced`)), the buys, then each play of today's wins with the buys that become safe behind it."""
    rows = up.income_rows(tb)
    levels = {(up.PET, c): lv for c, lv in login.pets.items() if c in tb.pet_costs}
    levels.update({(up.ARTIFACT, t): lv for t, lv in login.artifacts.items() if t in tb.artifacts})
    advances = {t: {l for l, s in tb.pet_skills[t[1]].items() if s} if t[0] == up.PET else set(tb.artifacts[t[1]][2])
                for t in levels}

    def share(row):
        cost = Counter()
        for level in range(levels[row["target"]] + 1, row["to"] + 1):
            cost.update(up.pet_cost(tb, row["target"][1], level) if row["target"][0] == up.PET else
                        up.artifact_cost(tb, row["target"][1], level))
        return up._share({(up.ITEM, i): a for i, a in cost.items()}, Counter(held))
    valued = up.valued_order(valued, share)
    coming = Counter()
    for r in rows:
        if not up.taken(r, login) and (r.cond is None or gate(r.cond) is True):
            coming.update({(up.ITEM, i): a for i, a in r.pays.items()})
    p = up.Planner(offer, state, levels, held, advances, coming, {}, valued)
    up.check_login(tb, login)
    ids, claim = up.unclaimed(tb, login)
    if ids:
        p.collect({"kind": "claim", "rows": ids, "pays": dict(claim)})
    leaders = p.leaders()
    choices = p.choices = {k: up.decide(k, fronts, list(dict.fromkeys(t for t in leaders if t[0] == k))) for k in up.KINDS}
    for c in choices.values():
        if c.order and not any(t in levels for t in c.order):
            c.order, c.why = [], up.NO_LEVELS
    at, why = login.resonance, "not counted: its cost was not read"
    for to in sorted(l for l in tb.resonance if l > at and up.items(tb.resonance[l], "KnightEpLevel")) if resonance else ():
        after, price = resonance(p.state, to)
        pay = up.pays(tb, up.RESONANCE, at, to)
        if price.gate != "open" or price.unresolved:
            why = f"not counted: {price.gate if price.gate != 'open' else 'its cost is not resolved'}"
            break
        p.look()
        short = {k: a - p.held[k] for k, a in price.cost.items() if a > p.held[k]}
        if short or not p.safe({}, price.cost, pay):
            why = ("not counted: needs saving" if short else "not counted: it would spend what a chain needs")
            break
        p.collect({"kind": "resonance", "from": at, "to": to, "cost": price.cost, "pays": dict(pay)})
        p.state, at = after, to
    p.run()
    plays, _, stages, floors, later = income_of(tb, login, reaches)
    for play in plays:
        p.collect({"kind": "play", **play, "tower": play.get("tower"), "pays": dict(play["pays"])})
        p.run()
    held_back, blocked, idle = p.rest()
    for e in blocked:
        e["nearest"] = {k: nearest(rows, login, k, gate, reaches) for k in e["short"]}
    reached = dataclasses.replace(login, resonance=at)
    for r in p.rounds:
        for run in r["runs"].values():
            if run.get("trade"):
                run["trade"]["row"] = covering_row(rows, reached, run["trade"], gate, reaches, why)
    asked = {(up.ITEM, i) for i in up.materials(tb)}
    asked.update(k for e in [*p.timeline, *held_back, *blocked] for k in e.get("cost", ()))
    caps = p.rounds[0]["caps"]
    contenders = [c for k in up.KINDS for c in dict.fromkeys(x["target"] for x in p.rounds[0]["chains"][k])]
    return {"timeline": p.timeline, "rounds": p.rounds, "fielded": {
                k: [t for t in p.rank(k) if t in c.fielded] for k, c in choices.items()},
            "no_levels": {k: sorted(t for t in c.fielded if t not in levels) for k, c in choices.items()},
            "set_back": p.set_back(), "pending": p.pending(),
            "order": {k: c.order for k, c in choices.items()}, "why": {k: c.why for k, c in choices.items()},
            "held_back": held_back, "blocked": blocked, "not_offered": idle, "ends": p.ends, "earlier": later,
            "stages": stages, "floors": floors, "levels": levels, "after": p.levels, "reach": reaches,
            "balance": {k: p.held[k] for k in sorted(asked)},
            "value": {c: value_levers(c, levels[c], advances[c], caps[c], p.levels[c]) for c in contenders}}


def round_size(value, fronts):
    """The battles of a value round at most: on every front that reads a pet the baseline and each lever of the pets fielded
    there, and each artifact lever once, on `frontier.MAX_FORMATIONS` formations and `frontier.SEEDS` seeds."""
    from tools import frontier
    n = sum(len(v) for t, v in value.items() if t[0] == up.ARTIFACT)
    for f in fronts or ():
        on = [len(v) for t, v in value.items() if any(up.named(s) == t for s in f.sources)] if f.kind == up.PET else []
        n += 1 + sum(on) if on else 0
    return n * frontier.MAX_FORMATIONS * frontier.SEEDS


def grouped(timeline):
    """The timeline with the levels of one target bought in a row as one entry {"target", "frm", "to", "cost", "why"}."""
    out = []
    for s in timeline:
        last = out[-1] if out else {}
        if s["kind"] == "buy" and last.get("target") == s["target"] and last["why"] == s["why"]:
            last.update(to=s["to"], cost=Counter(last["cost"]) + Counter(s["cost"]), advance=last["advance"] or s["advance"])
        else:
            out.append({**s, "frm": s["to"] - 1} if s["kind"] == "buy" else s)
    return out


def trade_lines(run, plan, name, label):
    """The plain runs of an undecided family: how many are safe, the trade, and up to two facts."""
    names = ", ".join(f"{name(r['target'])} {r['frm']} -> {r['to']}" for r in run["runs"])
    n, k, t = run["n"], run["k"], run.get("trade")
    if not n:
        return ["  no plain run to buy: every contender stands before an advance"]
    pick = ", then ".join(name(x) for x in run["pick"])
    out = [f"  safe now: none of the {n} runs {names}" if not k else f"  safe now: all {n} runs {names}" if k == n else
           f"  safe now: any {k} of the {n} runs {names}; the tool's pick: {pick}" if run["any"] else
           f"  safe now: {k} of the {n} runs {names}: {pick}"]
    if not t:
        return out
    m = label(t["material"])
    caps = {c["cap"] for c in plan["rounds"][0]["chains"][run["runs"][0]["target"][0]]}
    goal = f"level {t['cap']}" if len(caps) == 1 else "the end of its chain"
    what = f"would leave {t['left']:,} {m}" if t["left"] >= 0 else f"would cost {-t['left']:,} {m} more than there is"
    whole = "one of them" if any(r["target"] == t["target"] for r in run["runs"]) else name(t["target"])
    end = (f"{k} of them can be bought and every one can still reach {goal}" if not t["before"] else
           f"the balance is {t['before']:,} short of the dearest whole chain already, so {k or 'none'} of them can be bought")
    out.append(f"  Buying all {n} now {what}, {t['short']:,} short of the {t['need']:,} that takes {whole} to level "
               f"{t['cap']}; {end}.")
    row = t["row"]
    if row is None:
        out.append(f"  no income row of {m} is left")
    else:
        out.append(f"  the next row that would cover it: {_at(row)}; {row['proof']}" if row["covers"] else
                   f"  no next row covers it alone; the largest is {_at(row)}; {row['proof']}")
    chain = next(c for r in plan["rounds"] for x in r["chains"].values() for c in x if c["target"] == t["target"])
    spent = {k for r in run["runs"] for k in r["cost"]}
    for k, need in sorted(chain["needs"].items()):
        if k not in spent:
            later = sum(p["pays"].get(k, 0) for p in plan["earlier"])
            out.append(f"  {label(k)} for that chain: {plan['balance'].get(k, 0):,} of {need:,} held; wins of an earlier login "
                       f"would pay {later:,} (not counted)")
    return out


def plan_lines(plan, checked, notes, fronts, bench, name, label, days):
    """The printed plan. `checked` is `upgrade_verify.verify`'s count, `name(target)`, `label(asset)`; `notes` say which
    inputs were not read, `bench(front)` is the records' text."""
    def cost(c):
        return ", ".join(f"{label(k)} {a:,}" for k, a in sorted(c.items(), reverse=True)) or "nothing"

    def says(k):
        return "no pet" if k is None else name(k) if isinstance(k, tuple) else str(k)

    def pay(p):
        return cost({k: a for k, a in p["pays"].items() if k in plan["balance"]})
    n, tested = checked["buys"], checked["buys"] - checked["valued"]
    runs = [r["runs"] for r in plan["rounds"] if r["runs"]]
    first = runs[0] if runs else {}
    out = [f"upgrade plan: {checked['ok']} of {n} steps inside their gate and balance; {checked['safe']} of {tested} leave "
           f"every contender's whole chain as payable as before; safe runs {sum(r['k'] for r in first.values())} of "
           f"{sum(r['n'] for r in first.values())}" + (f"; {checked['valued']} valued, not tested" if checked["valued"] else "")]
    out += [f"CHECK FAILED: {f}" for f in checked["fails"]]
    out += [f"note: {x}" for x in notes]
    out.append(f"season ends in {days} days" if days is not None else "season end: not in the config")
    out.append("now, in this order (a step is one level):")
    for i, s in enumerate(grouped(plan["timeline"]), 1):
        if s["kind"] == "buy":
            text = (f"{name(s['target'])} {s['frm']} -> {s['to']}" + (" (with an advance)" if s["advance"] else "")
                    + f": {cost(s['cost'])}; {s['why']}")
        elif s["kind"] == "claim":
            text = f"claim it: {len(s['rows'])} stage point rewards reached and not claimed; costs nothing, pays {pay(s)}"
        elif s["kind"] == "resonance":
            text = f"resonance {s['from']} -> {s['to']}: {cost(s['cost'])}; pays {pay(s)}"
        else:
            text = f"play {s['name']}: pays {pay(s)}; won on today's inputs ({len(s['files'])} files)"
        out.append(f"  {i}. {text}")
    if not plan["timeline"]:
        out.append("  nothing")
    for kind in up.KINDS:
        chains = plan["rounds"][0]["chains"][kind]
        if not chains:
            continue
        state = f"decided, {plan['why'][kind]}" if plan["order"][kind] else f"undecided ({plan['why'][kind]})"
        out.append(f"{kind}s: {state}; " + ("the contender" if len(chains) == 1 else f"{len(chains)} contenders") + ": "
                   + ", ".join(f"{name(c['target'])} {c['frm']} to {c['cap']}" for c in chains))
        if plan["no_levels"][kind]:
            out.append(f"  own teams field {', '.join(map(name, plan['no_levels'][kind]))}, with no levels to buy this season")
        if kind == up.ARTIFACT and plan["set_back"]:
            e = plan["set_back"]
            out.append(f"  the artifact steps close off {name(e['target'])} {e['frm']} -> {e['to']}, the nearest other skill "
                       f"level: it needs {label(e['material'])} {e['need']:,}, short {e['short']:,} after them, "
                       + (f"{e['without']:,} without them" if e["without"] else "covered without them"))
        if kind in first:
            out += trade_lines(first[kind], plan, name, label)
    out.append("held (covered, but another chain needs it):")
    out += [f"  {name(e['target'])} {e['to'] - 1} -> {e['to']}" + (" (advance)" if e["advance"] else "")
            + f": {cost(e['cost'])}; {e['why']}" for e in plan["held_back"]] or ["  nothing"]
    if plan["value"]:
        out.append("  a value round decides (`python -m tools.upgrades value --plan`): " + "; ".join(
            f"{name(t)} " + " ".join(f"+{x}" for x in v) for t, v in plan["value"].items())
            + f"; at most {round_size(plan['value'], fronts):,} battles before held-out, on the PC, the towers included (`rank` does not play them)")
    out += [f"confirmed by a value round, not bought as such: {name(e['target'])} {plan['after'][e['target']]} -> {e['to']}: "
            + (f"it still needs {cost(e['short'])}" if e["short"] else e["why"] if e["why"] != "waits" else
               "it is covered, but would spend what a better one needs" + (f": {name(e['behind'])}" if e["behind"] else ""))
            for e in plan["pending"]]
    out.append("blocked:")
    same = {}
    for e in plan["blocked"]:
        text = e["why"]
        if e["short"]:
            text = f"short of {cost(e['short'])}"
            for k, x in e["nearest"].items():
                text += f"; {label(k)}: " + (f"nearest {_at(x)}, {x['proof']}" if x else "no row left that pays it")
        same.setdefault(text, []).append(f"{name(e['target'])} {e['to'] - 1} -> {e['to']}")
    out += [f"  {', '.join(who)}: {text}" for text, who in same.items()] or ["  nothing"]
    idle = {}
    for e in plan["not_offered"]:
        idle.setdefault(tuple(e["for"]), []).append(name(e["target"]))
    out += [f"not offered, no own source fields them most: {', '.join(who)}; the material is held for {', '.join(map(name, t))}"
            for t, who in idle.items()]
    ends = {t: w for t, w in plan["ends"].items() if not any(e["target"] == t and e["why"] == w for e in plan["blocked"])}
    out += [f"chain ends early: {name(t)}: {w}" for t, w in ends.items()]
    out.append(f"income counted: {plan['stages']} stages and {plan['floors']} floors on today's inputs")
    out += [f"  not counted, earlier login or pack, needs a fresh run: {p['name']}: would pay {pay(p)}" for p in plan["earlier"]]
    if not plan["stages"] and not plan["floors"]:
        out.append("  reach is not known on today's inputs")
    out += [f"  {r['name']}: at {r['at'] - r['base']}, today's wins reach {r['today'] - r['base']}, then: {r['stop']}"
            for r in plan["reach"]]
    out.append("fronts (what the own teams field, and what the records use):")
    for f in fronts or ():
        parts = [f"{s.name}: " + ", ".join(f"{says(k)} {c} of {sum(s.counts.values())}" for k, c in sorted(
            s.counts.items(), key=lambda kv: -kv[1])[:3]) + (" (today's inputs)" if s.fresh else " (earlier login or pack)")
            for s in f.sources]
        text = f"  {f.name}, {f.kind}s: " + "; ".join(parts)
        if f.kind == up.PET and any(s.name == PUSH and set(s.counts) == {None} for s in f.sources):
            text += "; the push plan fields no pet here: an advance changes no battle of that lineup"
        out += [text, f"    records: {bench(f)}"]
    if not fronts:
        out.append("  not read")
    out.append(f"left after the steps: {cost({k: a for k, a in plan['balance'].items() if a})}; what is left at the season end "
               "is lost (ASSUMED, not read)")
    return out


def plain(x):
    """A plan as JSON: ("pet", 1) and (1, id) become "pet:1" and "1:id", counters dicts."""
    if isinstance(x, dict):
        return {":".join(map(str, k)) if isinstance(k, tuple) else str(k): plain(v) for k, v in x.items()}
    if isinstance(x, tuple) and len(x) == 2 and x[0] in (up.PET, up.ARTIFACT, up.ITEM, 1001):
        return f"{x[0]}:{x[1]}"
    return [plain(v) for v in x] if isinstance(x, (list, tuple)) else x


_LUA_NAME = """function(q, i) local r = ed.lookupDataTable(q, nil, i)
  return r and (r.DisplayName or r['Display Name'] or r.Name) or nil end"""
_LUA_PET = "function(c) return ed.getUnitIDByCampPetID(c) end"


def game_names(lua, tb, assets):
    """{"1:ID", "1001:ID" or "pet:CAMP": the game's English name} for the plan's page; what the language table has no text
    for is left out. The names of items are in the table `Item/Item_Main` (READ IN CONFIG: `Item` itself has none)."""
    from gamelab import names
    from tools import upgrade_records as ur
    text, of = names.Text(names.load_table(), names.ignored(lua)), lua.eval(_LUA_NAME)
    out = {}
    for kind, i in assets:
        table = {up.ITEM: "Item/Item_Main", 1001: "AssetCurrency"}.get(kind)
        said = of(table, i) if table else None
        out[f"{kind}:{i}"] = text.en(said) if isinstance(said, str) else ""
    for camp in tb.pet_costs:
        said = of("Unit", int(lua.eval(_LUA_PET)(camp)))
        said = text.en(said) if isinstance(said, str) else ""
        out[f"{up.PET}:{camp}"] = f"{said} ({ur.camp_name(camp)})" if said else ""
    return {k: v for k, v in out.items() if v}


def make_plan(args, ctx, tb, use_valued=True):
    """The plan of the newest login with what `cmd_plan` prints and checks it with. `use_valued` False: as if no value round
    had been played, which is the plan a round answers."""
    from tools import frontier, levers, lineup, records
    from tools import upgrade_records as ur
    user, src = ctx["acc"]["user"], ctx["data"].self.players[0]
    login = login_of(ctx["today"]["login_ms"], user, tb)
    rules = levers.load_rules(ctx["lua"])
    lctx = levers.context_of(user, rules, args.season, ctx["now"])
    data = type(ctx["data"])()  # only what a pet or artifact lever reads: every step copies it
    p = data.self.players.add()
    p.campPets.extend(src.campPets)
    p.fairies.extend(src.fairies)
    roster = {int(h.tid): h for h in user.heroes}
    state = (data, lctx, roster)
    gate = floor_gate(ctx, args.season)
    reaches, trial_fresh = read_reach(ctx, tb, login, gate)
    notes, folder = [], out_folder(args)
    doc, why = read_stamped(folder / "popular.json", ctx["today"])
    if doc is None:
        notes.append(f"popular.json is {why}: own teams and records are not read (`all` writes it)")
    pairs, why = read_valued(folder / "valued.json", ctx, args.season) if use_valued else ([], None)
    if why:
        notes.append(why)
    pairs, old = still_open(pairs, ctx)
    if old:
        notes.append(f"valued.json: a later search beat {', '.join(old)} on every seed, so its rows are out of date; `value` reads "
                     "the round again")
    levels = {**{(up.PET, c): lv for c, lv in login.pets.items()}, **{(up.ARTIFACT, t): lv for t, lv in login.artifacts.items()
                                                                     if t in tb.artifacts}}
    art_name = ur._names()
    names = {(up.PET, c): f"pet {ur.camp_name(c)}" for c in tb.pet_costs}
    names.update({(up.ARTIFACT, t): f"artifact {art_name(t)}" for t in tb.artifacts})
    camps = {ur.camp_name(c): c for c in tb.pet_costs}

    def name(target):
        return names.get(target) or f"artifact {art_name(target[1])}"
    live = frontier.classify_lines(ctx["progress"], ctx["catalog"], ctx["phase"])[0]
    fronts = None
    if doc is not None:
        rule = {r[0]: r[1] for rs in records.stage_map(ctx["lua"]).values() for r in rs}
        reads = [row["kind"] for row, cur, point in live
                 if lineup.use_camp_pet(ctx["lua"], rule.get(frontier.line_position(row, cur, point)[0]) or 0)]
        fronts = fronts_of(doc, trial_fresh, " and ".join(reads) or "stage lines", sorted(tb.floors),
                           camps)
    plan = build_plan(tb, login, state, lctx.balances, offerer(rules), gate, reaches, valued_rows(pairs, levels, tb), fronts,
                      lambda st, to: raise_resonance(rules, st, to))
    end = rules.phases.get(args.season)
    days = max(0, (end[-1][1] - int(ctx["now"])) // 86400) if end else None
    return argparse.Namespace(plan=plan, doc=doc, notes=notes, pairs=pairs, fronts=fronts, camps=camps, name=name, names=names, rules=rules,
                              lctx=lctx, roster=roster, state=state, login=login, days=days,
                              span=[int(end[0][0]), int(end[-1][1])] if end else None)


def cmd_plan(args, ctx, tb):
    m = make_plan(args, ctx, tb)
    plan, doc, fronts, name, rules, lctx, roster, days = (m.plan, m.doc, m.fronts, m.name, m.rules, m.lctx, m.roster, m.days)
    mats = up.materials(tb)

    def label(k):
        return mats.get(k[1], f"item {k[1]}") if k[0] == up.ITEM else f"currency {k[1]}"

    def bench(front):
        return benchmark(doc, front, m.camps, plan["levels"])
    doc_out = json.loads(json.dumps(plain(plan)))
    knights = [int(roster[t].epLevel) for t in lctx.knight_heroes or () if t in roster]
    checked = upgrade_verify.verify(doc_out, tb, m.login, {f"{k[0]}:{k[1]}": a for k, a in lctx.balances.items()},
                                    rules.ep_total, knights, m.pairs)
    bad = recheck_gates(doc_out, m.state, rules, tb, m.login, lctx.balances, floor_gate(ctx, args.season))
    checked["ok"] -= len({n for n, _ in bad if n is not None and doc_out["timeline"][n]["kind"] == "buy"})
    checked["fails"] += [text for _, text in bad]
    print("\n".join(plan_lines(plan, checked, m.notes, fronts, bench, name, label, days)))
    compared = None
    if ctx["newer_pack"]:
        from gamelab.sim import host
        from tools import capture_coverage
        compared = newer_tables(host.igame_dir(), capture_coverage.main_work(), args.season)
        print("newer pack: the tables this plan reads are " + {"equal": "the same in it", "differ": "NOT the same in it"}.get(
            compared, "not compared (it is not decoded, cannot be read, or is one of two packs of its patch)"))
    paid = {k for s in plan["timeline"] for k in (*s.get("pays", ()), *s.get("cost", ()))} | set(plan["balance"])
    arts = {*((up.ARTIFACT, t) for t in tb.artifacts),
            *(k for f in fronts or () for s in f.sources for k in s.counts if isinstance(k, tuple))}
    called = {**{f"{t[0]}:{t[1]}": name(t).removeprefix("artifact ") for t in arts if t[0] == up.ARTIFACT},
              **game_names(ctx["lua"], tb, sorted(paid))}
    write_doc(args, "plan.json", {**doc_out, "version": 1, "called": called, "valued": m.pairs, "checked": checked,
                                  "stamp": stamp_of(ctx["today"]), "acct": args.area_name,
                                  "season": args.season, "days_left": days, "season_span": m.span, "notes": m.notes,
                                  "newer_pack": ctx["newer_pack"], "newer_tables": compared,
                                  "labels": {":".join(map(str, k)): label(k) for k in plan["balance"]},
                                  "names": plain(m.names),
                                  "fronts": [{"name": f.name, "kind": f.kind, "records": bench(f),
                                              "rows": plain(benchmark_rows(doc, f, m.camps, plan["levels"])),
                                              "sources": [{"name": s.name, "fresh": s.fresh, "counts": plain(s.counts)}
                                                          for s in f.sources]} for f in fronts or ()]})
    return int(bool(checked["fails"]))


HELD_OUT = 10  # fresh seeds a winner of a flipped pair is played on, under the lever and without it


def rank_levers_asked(plan, fronts):
    """(the levers of a value round on the stage lines, the pets left out because only a tower fields them)."""
    line = {up.named(s) for f in fronts or () if f.kind == up.PET and not f.name.startswith("tower ") for s in f.sources} - {None}
    out = [t for t in plan["value"] if t[0] == up.PET and line and t not in line]
    return [f"{t[0]}:{t[1]}=+{n}" for t, ns in plan["value"].items() if t not in out for n in ns], out


def rank_options(args):
    """The options of `tools.frontier rank` a round is asked with, as `rank-levers.json` names them."""
    from tools import frontier
    return {"season": args.season, "seeds": frontier.SEEDS, "min_wins": 1, "held_out": HELD_OUT, "blockers": frontier.BLOCKERS,
            "horizon": frontier.HORIZON, "max_formations": frontier.MAX_FORMATIONS, "results": None}


def fixed_day(when):
    """The clock of a value round: `now` becomes today's UTC day, which `--when` reads as its noon. The PC plays the round at
    another time than it was sized and read, and the clock decides the phase and every blocker's daily buff."""
    return time.strftime("%Y-%m-%d", time.gmtime()) if when == "now" else when


def round_argv(args):
    """The options that `rank` and `value` share, with the day of the round always there."""
    from tools import frontier
    out = [*args.captures] + (["--acct", args.acct] if args.acct else [])
    out += ["--season", str(args.season)] if args.season != frontier.SEASON else []
    out += ["--when", fixed_day(args.when)]
    for x in args.account_from or ():
        out += ["--account-from", x]
    return out


def rank_argv(args, asked):
    """`rank` with the levers of a round; an option other than the day is there when it is not `rank`'s default."""
    out = ["rank", *round_argv(args)]
    for x in asked:
        out += ["--lever", x]
    return [*out, "--held-out", str(HELD_OUT)]


def pc_judges(line):
    """(why `scripts/pc.py start` would not run what `line` has after its `--`, by its own rule, None when it would; the ways
    its table has to check the module's first run)."""
    folder = str(Path(__file__).resolve().parent.parent / "scripts")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import pc
    words = shlex.split(line)
    module, *argv = words[words.index("--") + 1:]
    try:
        pc.module_kind(module, argv, None)
    except pc.PcError as e:
        return str(e), ()
    return None, pc.MODULES[pc.row_of(module, argv)]["canary"]


def pc_lines(args, asked):
    """The command that plays a round on the PC, with a line first when the PC refuses it and one after it when the module's
    first run is checked by playing it twice, and the commands that read its result and plan with it on the same day's clock."""
    line = ("  .venv/bin/python scripts/pc.py start value-round --decided \"<the maintainer's words>\" --decided-on YYYY-MM-DD "
            f"-- tools.frontier {shlex.join(rank_argv(args, asked))}")
    why, canary = pc_judges(line)
    head = f"THE PC REFUSES THIS COMMAND: {why}:" if why else "on the PC:"
    twice = ["  the first run of `tools.frontier` on the PC also needs `--canary twice` before the `--`"] if "twice" in canary else []
    return [head, line, *twice,
            "then read it with the same day:", same_day(args, "value"),
            "then plan with it, on another day with the day of the round:", same_day(args, "plan")]


def same_day(args, command):
    """The line that runs `command` of this module with the options and the day of the round."""
    argv = [command, *round_argv(args)] + (["--out", args.out] if getattr(args, "out", None) else [])
    return f"  .venv/bin/python -m tools.upgrades {shlex.join(argv)}"


def value_plan(args, ctx, asked, towers):
    """`value --plan`: the size by `rank --plan`, and the command."""
    from gamelab.paths import ensure_outside_repo
    from tools import frontier
    size = {"blockers": [], "bound": 0, "held_out_bound": 0, "skipped": {}}
    if asked:
        path = ensure_outside_repo(out_folder(args) / "value-plan.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        argv = [*rank_argv(args, asked), "--plan", "--json", str(path)] + ([] if args.acct else ["--uid", str(ctx["uid"])])
        with contextlib.redirect_stdout(io.StringIO()):
            rc = frontier.main(argv)
        if rc:
            print(f"value round: `rank --plan` ended with exit {rc}, no size")
            return 1
        with open(path, encoding="utf-8") as f:
            size = json.load(f)
    pairs, blockers = sum(b["levers"] for b in size["blockers"]), len(size["blockers"])
    print(f"value round: {pairs} pairs on {blockers} blockers, at most {size['bound']:,} battles, held-out at most "
          f"{size['held_out_bound']:,}")
    print(f"day: {args.when}, for the phase and the daily buffs of the round")
    print(f"levers: {', '.join(asked) or 'none: no contender has a level left to value'}")
    if size["skipped"]:
        print("pairs not played: " + "; ".join(f"{k} {n}" for k, n in sorted(size["skipped"].items())))
    if towers:
        print(f"left out, only a tower fields them and `rank` plays no tower floor: {', '.join(towers)}")
    if asked and not blockers:
        print("pairs: 0; no stage line has a blocker in sight, so the reach is not known on today's inputs")
    elif pairs:
        print("\n".join(pc_lines(args, asked)))
    return 0


def rank_doc_path(args):
    from tools import accounts
    return accounts.area(args.area_name, "frontier") / "rank-levers.json"


# As `frontier.lever_pairs` writes them; `shown` is the config's DisplayName, a text.
PAIR_FIELDS = {"kind": str, "stage": int, "shown": str, "prize": int, "lever": str, "asked": list, "played": bool,
               "winners": list}
ROW_FIELDS = {"front": str, "stage": int, "lever": str, "verdict": str, "advanced": int}  # of `valued.json`


def check_fields(rows, fields, where):
    """LedgerError that names the field of `rows` that is missing or of another type."""
    if not isinstance(rows, list):
        raise up.LedgerError(f"{where}: `pairs` is no list")
    for n, p in enumerate(rows, 1):
        for k, kind in fields.items():
            if not isinstance(p, dict) or type(p.get(k)) is not kind:
                raise up.LedgerError(f"{where}: pair {n}: `{k}` is missing or not {kind.__name__}")


def check_pairs(pairs, where="rank-levers.json"):
    """LedgerError that names the field of a pair that `up.judge_pairs` could not read, or that contradicts itself: the lower
    end of a side follows from its wins and battles, and it is what decides."""
    from tools import levers, winprob
    check_fields(pairs, PAIR_FIELDS, where)

    def bad(field):
        raise up.LedgerError(f"{where}: pair {n}: `{field}` is not understood")
    for n, p in enumerate(pairs, 1):
        try:
            levers.parse(p["lever"])
        except ValueError:
            bad("lever")
        if not all(isinstance(x, str) for x in p["asked"]):
            bad("asked")
        if not isinstance(p.get("reason"), (str, type(None))):
            bad("reason")
        for w in p["winners"]:
            h = w.get("held_out") if isinstance(w, dict) else bad("winners")
            if not isinstance(h, (dict, type(None))):
                bad("held_out")
            for side in ("lever", "none"):
                s = (h or {}).get(side)
                if s is not None and not (isinstance(s, dict) and type(s.get("wins")) is int and type(s.get("n")) is int
                                          and 0 <= s["wins"] <= s["n"] and type(s.get("low")) in (int, float, type(None))):
                    bad(f"held_out.{side}")
                if s is not None:
                    low = winprob.clopper_pearson(s["wins"], s["n"])[0] if s["n"] else None
                    if (low is None) != (s["low"] is None) or low is not None and abs(low - s["low"]) > 1e-9:
                        raise up.LedgerError(f"{where}: pair {n}: `held_out.{side}.low` is {s['low']}, and {s['wins']} wins of "
                                             f"{s['n']} give {low}")


def read_round(path, ctx, options):
    """(the `rank-levers.json` of today's inputs and these options, why there is none). What is compared is in
    docs/sim/optimizer.md, "Explicit levers"; `now`, `run_at` and `when` are not."""
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if doc.get("what_if") is not True:
            return None, "refused: it does not say `what_if`, so it is not the document of a run of given levers"
        inputs = doc["inputs"]
        differs = valued_differs(inputs, ctx, options["season"])
        differs += [k for k, v in options.items() if k != "season" and (k not in inputs or inputs[k] != v)]
        doc["status"], doc["pairs"], doc["blockers"], list(inputs["levers"])  # noqa: B018
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as e:
        return None, f"refused: not readable ({type(e).__name__})"
    if differs:
        clock = {"phase", "buffs"} & set(differs) and inputs.get("when")
        return None, (f"refused: of other inputs ({', '.join(differs)})"
                      + (f"; it was played with --when {clock}, read it with the same" if clock else ""))
    check_pairs(doc["pairs"])
    return doc, None


def value_lines(rows, unvalued, extra):
    """What `value` prints of a round that was played."""
    played = [r for r in rows if r["flipped"] is not None]
    flips = [r for r in played if r["flipped"]]
    out = [f"valued: {len(flips)} of {len(played)} pairs flip; {sum(r['verdict'] == up.CONFIRMED for r in flips)} of "
           f"{len(flips)} confirmed"]
    for r in flips:
        h = r["held_out"]
        text = "" if h is None else "; held-out " + ", ".join(
            f"{n} {h[k]['wins']} of {h[k]['n']} (low {h[k]['low']:.2f})" for k, n in (("lever", "with it"), ("none", "without")))
        out.append(f"  {r['front']} stage {r['shown']}: {r['lever']}: {r['verdict']}, advances {r['advanced']}{text}")
    open_ = [r for r in rows if r["verdict"] in (up.NOT_ESTABLISHED, up.OUT_OF_DATE)]
    if played and not flips and not open_ and not unvalued:
        out.append("no bundle flips the first blocker")
    other = Counter(r["reason"] or "a winner's held-out battles are not established" for r in rows
                    if r["flipped"] is None or r["verdict"] == up.NOT_ESTABLISHED)
    out += [f"  {n} pairs: {why}" for why, n in sorted(other.items())]
    if unvalued:
        out.append(f"not valued, the document has no pair of them: {', '.join(unvalued)}")
    if extra:
        out.append(f"left out, not a lever of today's plan: {', '.join(extra)}")
    return out


def beaten(ctx, stages):
    """Those of `stages` that a saved team of today's inputs wins on every seed of its search."""
    from gamelab.web.data import saved_entries
    from tools import frontier
    entries = [e for d in frontier.lineup_dirs() for e in saved_entries(d)[0] if e["stage"] in stages]
    sure = proofs(entries, lambda e: e["stage"], lambda e: most_wins(e["doc"]) >= len(e["inputs"]["seed_list"]) > 0, ctx,
                  ctx["buff_for"])
    return {s for s, (won, fresh, _) in sure.items() if won and fresh}


def still_open(pairs, ctx):
    """(the pairs of `valued.json` with those of a blocker that was beaten since as "out of date", the blockers' names)."""
    if not pairs:
        return pairs, []
    check_fields(pairs, ROW_FIELDS, "valued.json")
    won = beaten(ctx, {p["stage"] for p in pairs})
    old = {f"{p['front']} stage {p.get('shown', p['stage'])}": None for p in pairs if p["stage"] in won}
    return [{**p, "verdict": up.OUT_OF_DATE, "flipped": None, "advanced": 0} if p["stage"] in won else p for p in pairs], list(old)


def cmd_value(args, ctx, tb):
    m = make_plan(args, ctx, tb, use_valued=False)
    for x in m.notes:
        print(f"note: {x}")
    asked, towers = rank_levers_asked(m.plan, m.fronts)
    if args.plan:
        return value_plan(args, ctx, asked, [m.name(t) for t in towers])
    doc, why = read_round(rank_doc_path(args), ctx, rank_options(args))
    status = "refused" if doc is None else doc["status"]
    if status in ("ok", "stale", "empty"):
        rows, unvalued = up.judge_pairs(doc["pairs"], asked, beaten(ctx, {p["stage"] for p in doc["pairs"]}),
                                        doc["inputs"]["held_out"])
        if status != "ok":  # its battles do not answer today's question, so nothing in it may steer a purchase
            rows = [r for r in rows if r["verdict"] != up.CONFIRMED]
        if status == "ok" and not rows:
            status, why = "refused", "refused: it answers none of the levers of today's plan"
        else:  # a stale or empty round takes the rows of an earlier one away: its blockers are no longer the question
            write_doc(args, "valued.json", {"inputs": doc["inputs"], "run_at": doc.get("run_at"), "status": status,
                                            "pairs": rows, "not_valued": unvalued})
    if status == "empty":
        print("pairs: 0; no stage line has a blocker in sight, so the reach is not known on today's inputs")
        return 0
    if status == "stale":
        print("stale: the baseline already wins half or more of the blockers, with no upgrade. Refresh the reach first (a "
              "fresh search of these stages), then value; no lever is valued")
        return 1
    if status == "ok":
        used = {t for r in rows for t in (r["lever"], *r["asked"])}
        print("\n".join(value_lines(rows, unvalued, sorted(set(doc["inputs"]["levers"]) - used))))
        if args.when != fixed_day("now"):
            print("the round is of another day; plan with that day, or `plan` leaves it out when the phase or a buff has changed:\n"
                  + same_day(args, "plan"))
        if not unvalued and not any(r["verdict"] in (up.NOT_ESTABLISHED, up.OUT_OF_DATE) for r in rows):
            return 0
    elif status == "undecided":
        print("undecided: baselines are not established (host errors, or not played), so no lever was played. Run it again; "
              "it goes on from what is stored")
    elif status == "unplayed":
        print("unplayed: nothing is stored for today's inputs; no lever is valued")
    else:
        print(f"rank-levers.json is {why or f'refused: its status is {status!r}'}; no lever is valued")
    if asked:
        print("\n".join(pc_lines(args, asked)))
    return 1


def cmd_records(args, ctx):
    """`tools.upgrade_records --json popular.json`, then today's stamp in the file. A failure leaves the plan without
    sources; it does not stop `all`."""
    from gamelab.paths import ensure_outside_repo
    from tools import upgrade_records
    path = ensure_outside_repo(out_folder(args) / "popular.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    argv = [*args.captures, "--season", str(args.season), "--when", args.when, "--json", str(path)]
    argv += ["--acct", args.acct] if args.acct else ["--uid", str(ctx["uid"])]
    for x in args.account_from or ():
        argv += ["--account-from", x]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = upgrade_records.main(argv)
    if rc:
        print(f"records: not counted (exit {rc})")
        return
    print(out.getvalue().splitlines()[0])
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    write_doc(args, "popular.json", {**doc, "stamp": stamp_of(ctx["today"])})


def cmd_ledger(args, ctx, tb):
    now = login_of(ctx["today"]["login_ms"], ctx["acc"]["user"], tb)
    doc = up.ledger(tb, now, floor_gate(ctx, args.season))
    doc["pack_hash"] = ctx["today"]["pack_hash"]
    write_doc(args, "ledger.json", doc)
    print("\n".join(ledger_lines(doc)))
    return 0


def cmd_check(args, ctx, tb):
    from gamelab.sim import host
    from tools import frontier
    logins = [login_of(ms, u, tb) for ms, u in frontier.uid_logins(ctx, args)]
    labels = up.materials(tb)
    doc = check_doc(tb, logins, *search(ctx["lua"], host.igame_dir() / "Config", labels))
    print("\n".join(check_lines(doc, labels)))
    return int(failed(doc))


def run(args):
    from tools import frontier
    if args.command == "value":
        args.when = fixed_day(args.when)
    ctx = frontier.load_context(args, lambda m: print(m, file=sys.stderr))
    if ctx is None:
        return 1
    from gamelab.sim import host
    from tools import capture_coverage
    ctx["newer_pack"] = newer_pack(host.igame_dir(), capture_coverage.main_work())
    if ctx["newer_pack"]:
        print(ctx["newer_pack"])
    tb = read_tables(ctx["lua"], args.season)
    if args.command != "all":
        return {"ledger": cmd_ledger, "check": cmd_check, "plan": cmd_plan, "value": cmd_value}[args.command](args, ctx, tb)
    cmd_ledger(args, ctx, tb)
    if cmd_check(args, ctx, tb):
        print("upgrades: the check failed, so no plan is made", file=sys.stderr)
        return 1
    cmd_records(args, ctx)
    return cmd_plan(args, ctx, tb)


def main(argv=None):
    from tools import accounts, frontier, lineup
    ap = argparse.ArgumentParser(prog="tools.upgrades", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    for name, text in (("ledger", "held, earned and left of each material, and the next row that pays it"),
                       ("check", "does the config explain the materials? closed, claim pointer, login pairs"),
                       ("plan", "what to buy now, what is undecided and what is blocked; plays no battle"),
                       ("value", "read the battles of given levers (rank-levers.json) into valued.json; --plan: size and command"),
                       ("all", "ledger, check, the record counts (popular.json) and plan, in that order")):
        p = sub.add_parser(name, help=text)
        p.add_argument("captures", nargs="*", help="capture stream folders (default: every folder of the work folder's "
                                                   "captures/streams)")
        accounts.add_argument(p)
        p.add_argument("--season", type=int, default=frontier.SEASON)
        p.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                       help="where the login reply comes from besides the captures, as tools.lineup")
        p.add_argument("--when", default="now", help="the clock for the season phase: now, YYYY-MM-DD or epoch (value: now is "
                                                      "today's UTC day)")
        if name == "value":
            p.add_argument("--plan", action="store_true", help="print the size of the round and the PC command; play nothing")
        if name != "check":
            p.add_argument("--out", metavar="DIR", help="folder of ledger.json, popular.json, valued.json and plan.json "
                                                        "(default <work>/upgrades/<account>)")
    args = ap.parse_args(argv)
    args.uid = None
    if args.account_from:
        try:
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
    try:
        return run(args)
    except up.LedgerError as e:
        print(f"upgrades: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
