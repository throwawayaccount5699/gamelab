"""The stage-ID catalog of a season: which Stage IDs make up each stage line, and what to call them (OPT-16).

Why: the optimizer tools (tools.lineup, tools.stage_pngs) take Stage IDs, and the player talks of
"stage 100 of the Phantimal Apex". The two are related by the config only; this tool prints the relation once, from
the config, so nobody works it out by hand again.

What it reads (hosted runtime, `gamelab.sim.host`; READ IN CONFIG, the decoded hot-update pack):
- `StageLine[line]`: StageLineCategory (1 regular, 2 endless/Apex) and SeasonType;
- `Stage[id]`: SeasonType, StageLineType, BattleAttrRuleID, DisplayName;
- `BattleAttrRule.EnemySwapCampPet` through `ed.lookupBattleConfig` (a boolean per rule);
- `SeasonPhase[season][phase]`: `StageLineType` (the lines the phase lists) and `StageLineLimit`, a flat list
  `name, stageID, name, stageID` (e.g. EpBaseNormal 80300, EpBaseSpecial 800600): the per-phase cap Stage ID. The
  name belongs to the line that holds the cap's Stage ID (derived here, not assumed).
A stage's number is `ID - first ID of its line + 1`; the table checks that equals DisplayName for every Stage row
and lists the rows where it does not (`mismatches`), and whether each line's IDs are one unbroken run.

Labels. The side (left or right on the formation screen) of an Apex stage: left = rule 14 (no camp pets), right =
rule 15 (EnemySwapCampPet), MEASURED (OPT-5). So a category-2
line is "Season Apex" when none of its rules swaps camp pets and "Phantimal Apex" when one does. For the regular
lines the kind follows the StageLineLimit name (EpBaseNormal "regular AFK", EpBaseSpecial "regular Phantimal"); that
AFK is the left and Phantimal the right line, as for Apex, is ASSUMED by analogy (the rule check agrees: line 3's
rule 9 swaps camp pets, line 2's rule 4 does not, but which side the client shows is not read).

    .venv/bin/python -m tools.stage_lines [--season 108] [--json PATH]
"""
import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

KIND_BY_NAME = {"EpBaseNormal": "regular AFK", "EpBaseSpecial": "regular Phantimal"}
SIDE_NOTE = "regular sides ASSUMED by analogy with Apex (left 14, right 15, MEASURED)"


def parse_limits(flat):
    """[(name, stage_id)] from SeasonPhase.StageLineLimit's flat list `name, id, name, id`."""
    if len(flat) % 2:
        raise ValueError(f"StageLineLimit has an odd number of entries: {flat!r}")
    return [(str(flat[i]), int(flat[i + 1])) for i in range(0, len(flat), 2)]


def parse_display(v):
    """DisplayName as a number (the config stores it as a string such as '355'); anything else is returned as is."""
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


def kind_side(category, name, swap):
    """(kind, side, side_tag) of a line: `name` its StageLineLimit name or None, `swap` whether a rule swaps camp pets."""
    if category == 2:
        return ("Phantimal Apex", "right", "MEASURED") if swap else ("Season Apex", "left", "MEASURED")
    kind = KIND_BY_NAME.get(name) or ("regular Phantimal" if swap else "regular AFK")
    return kind, ("right" if kind == "regular Phantimal" else "left"), "ASSUMED"


def build_catalog(season, stages, lines, phases, swaps):
    """The catalog of `season` from plain rows.
    stages: [{"id", "season", "line", "rule", "display"}]; lines: {line: {"category", "season"}};
    phases: [{"phase", "lines": [line], "limits": [(name, stage_id)]}]; swaps: {rule: bool}.
    Returns {"season", "lines": [row...], "phases": [...], "unassigned": [stage ids of the season on a line the
    StageLine table does not list for it]}, each line row with line, category, name, kind, side, side_tag, first,
    last, count, contiguous, rules [{"rule", "swap"}], phases [phase], caps {phase: stage_id}, first_name,
    last_name (DisplayName of first and last), mismatches [(id, display, expected)]."""
    mine = sorted((s for s in stages if s["season"] == season), key=lambda s: s["id"])
    by_line = {}
    for s in mine:
        by_line.setdefault(s["line"], []).append(s)
    line_of = {s["id"]: s["line"] for s in mine}
    out = []
    for line in sorted(l for l, v in lines.items() if v["season"] == season):
        rows = by_line.get(line, [])
        info = {"line": line, "category": lines[line]["category"], "count": len(rows), "name": None, "caps": {},
                "phases": [p["phase"] for p in phases if line in p["lines"]]}
        for p in phases:
            for name, cap in p["limits"]:
                if line_of.get(cap) == line:
                    info["name"] = info["name"] or name
                    info["caps"][p["phase"]] = cap
        rules = sorted({r["rule"] for r in rows})
        info["rules"] = [{"rule": r, "swap": bool(swaps.get(r))} for r in rules]
        info["kind"], info["side"], info["side_tag"] = kind_side(info["category"], info["name"],
                                                                 any(r["swap"] for r in info["rules"]))
        if rows:
            first = rows[0]["id"]
            info.update(first=first, last=rows[-1]["id"], first_name=rows[0]["display"], last_name=rows[-1]["display"],
                        contiguous=[r["id"] for r in rows] == list(range(first, first + len(rows))),
                        mismatches=[(r["id"], r["display"], r["id"] - first + 1) for r in rows
                                    if r["display"] != r["id"] - first + 1])
        else:
            info.update(first=None, last=None, first_name=None, last_name=None, contiguous=True, mismatches=[])
        out.append(info)
    listed = {r["line"] for r in out}
    return {"season": season, "lines": out, "phases": phases,
            "unassigned": [s["id"] for s in mine if s["line"] not in listed]}


def _find(catalog, line_or_name):
    for r in catalog["lines"]:
        if line_or_name == r["line"] or (isinstance(line_or_name, str) and line_or_name == r["name"]):
            return r
    raise KeyError(f"no stage line {line_or_name!r} in season {catalog['season']}")


def catalog_stage_id(catalog, line_or_name, n):
    """Stage ID of stage `n` (1-based) of a line, given by its StageLineType or its StageLineLimit name."""
    r = _find(catalog, line_or_name)
    if r["first"] is None or not 1 <= n <= r["count"]:
        raise ValueError(f"stage {n} is outside line {r['line']} (1..{r['count']})")
    return r["first"] + n - 1


def catalog_stage_number(catalog, stage_id):
    """(line, n) of a Stage ID: its StageLineType and its 1-based number on that line."""
    for r in catalog["lines"]:
        if r["first"] is not None and r["first"] <= stage_id <= r["last"]:
            return r["line"], stage_id - r["first"] + 1
    raise ValueError(f"Stage {stage_id} is on no line of season {catalog['season']}")


_CACHE = {}


def default_catalog(season=108, lua=None):
    if season not in _CACHE:
        _CACHE[season] = load_catalog(season, lua)
    return _CACHE[season]


def stage_id(line_or_name, n, season=108, catalog=None):
    """Stage ID of stage `n` of a line (StageLineType or name such as 'EpBaseSpecial'); loads the config once."""
    return catalog_stage_id(catalog or default_catalog(season), line_or_name, n)


def stage_number(stage_id, season=108, catalog=None):
    """The 1-based number of a Stage ID on its line (`catalog_stage_number` also returns the line)."""
    return catalog_stage_number(catalog or default_catalog(season), stage_id)[1]


def load_catalog(season, lua=None):
    """build_catalog over the hosted runtime's configs."""
    if lua is None:
        from gamelab.sim import host
        lua = host.new_runtime()
        host.load(lua)
    t = lua.eval("""function(season)
      for _, n in ipairs{'Stage', 'StageLine', 'SeasonPhase'} do
        pcall(function() ed.ConfigMgr:LoadConfigFile(n) end)
      end
      local stages, lines, phases, rules = {}, {}, {}, {}
      for id, r in pairs(config.StageTable) do
        if r.SeasonType == season then
          stages[#stages + 1] = {id, r.StageLineType, r.BattleAttrRuleID, r.DisplayName}
          rules[r.BattleAttrRuleID] = ed.lookupBattleConfig('BattleAttrRule', 'EnemySwapCampPet', r.BattleAttrRuleID) and 1 or 0
        end
      end
      for id, r in pairs(config.StageLineTable) do lines[#lines + 1] = {id, r.StageLineCategory, r.SeasonType} end
      for i, r in ipairs(config.SeasonPhaseTable[season] or {}) do
        local ls, lim = {}, {}
        for _, l in ipairs(r.StageLineType) do ls[#ls + 1] = l end
        for _, v in ipairs(r.StageLineLimit or {}) do lim[#lim + 1] = v end
        phases[#phases + 1] = {i, ls, lim}
      end
      local rl = {}
      for k, v in pairs(rules) do rl[#rl + 1] = {k, v} end
      return stages, lines, phases, rl
    end""")(season)

    def rows(tbl):
        return [tbl[i] for i in range(1, len(tbl) + 1)]

    def lst(tbl):
        return [tbl[i] for i in range(1, len(tbl) + 1)]
    stages = [{"id": int(r[1]), "season": season, "line": int(r[2]), "rule": int(r[3]), "display": r[4]}
              for r in rows(t[0])]
    for s in stages:
        s["display"] = parse_display(s["display"])
    lines = {int(r[1]): {"category": int(r[2]), "season": int(r[3])} for r in rows(t[1])}
    phases = [{"phase": int(r[1]), "lines": [int(x) for x in lst(r[2])], "limits": parse_limits(lst(r[3]))}
              for r in rows(t[2])]
    swaps = {int(r[1]): bool(r[2]) for r in rows(t[3])}
    return build_catalog(season, stages, lines, phases, swaps)


def format_catalog(cat):
    rows = [("line", "cat", "name", "kind", "side", "first", "last", "count", "DisplayName", "rules (swap pets)",
             "phases", "cap Stage ID per phase")]
    for r in cat["lines"]:
        rows.append((str(r["line"]), str(r["category"]), r["name"] or "-", r["kind"],
                     f"{r['side']} ({r['side_tag']})", str(r["first"] or "-"), str(r["last"] or "-"), str(r["count"]),
                     f"{r['first_name']}..{r['last_name']}" if r["count"] else "-",
                     ",".join(f"{x['rule']}({'yes' if x['swap'] else 'no'})" for x in r["rules"]) or "-",
                     ",".join(map(str, r["phases"])) or "-",
                     ",".join(f"p{p}:{c}" for p, c in sorted(r["caps"].items())) or "-"))
    w = [max(len(x[i]) for x in rows) for i in range(len(rows[0]))]
    text = ["  ".join(c.ljust(w[i]) for i, c in enumerate(x)).rstrip() for x in rows]
    text.append(f"season {cat['season']}: stage n = first ID + n - 1; {SIDE_NOTE}")
    bad = [r for r in cat["lines"] if r["mismatches"]]
    for r in bad:
        text.append(f"MISMATCH line {r['line']}: {len(r['mismatches'])} rows where DisplayName != ID - first + 1, "
                    f"first {r['mismatches'][0]}")
    if not bad:
        text.append("DisplayName == ID - first + 1 on every row of every line")
    for r in cat["lines"]:
        if not r["contiguous"]:
            text.append(f"NOT CONTIGUOUS: line {r['line']} IDs are not one unbroken run from {r['first']}")
    if cat["unassigned"]:
        text.append(f"{len(cat['unassigned'])} Stage rows of the season are on a line StageLine does not list")
    return "\n".join(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--season", type=int, default=108)
    ap.add_argument("--json", metavar="PATH", help="also write the catalog as JSON (outside the repository)")
    args = ap.parse_args(argv)
    cat = load_catalog(args.season)
    print(format_catalog(cat))
    if args.json:
        from gamelab.paths import ensure_outside_repo
        path = Path(args.json)
        ensure_outside_repo(path)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cat, f, indent=1, sort_keys=True)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
