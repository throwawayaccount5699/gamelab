"""The frontier of the stage lines in progress: where the player stands and what the saved results say (OPT-45, step 1).

    .venv/bin/python -m tools.frontier report [--account-from none|auto|DIR] [--horizon 30] [--verbose]

Why: the optimizer saved a result per stage (`<work>/lineup/*.json`), and the player advances along a stage line one
stage at a time. Which upgrade is worth testing depends on how far a line can advance, not on how many stages in the
whole season have no winner. `report` answers that with zero battles: for each line in progress it reads the player's
position from the newest login, looks up each stage's saved verdict, and counts the blockers (a stage with a saved
result and no saved winner) in front of the player and how stale the verdicts are. It plays no battle, contacts no
server and writes nothing but its own `report.json` under `<work>/frontier/` (`ensure_outside_repo`).

Sources, all READ IN CODE:
- the position: `cs_common.Dn_User.stages[].stageLineInfos` (`type` = StageLineType, `curStageID`, `point`) of the
  season. `curStageID` is `first Stage ID of the line + point` on a line in progress; a line where it is
  not is counted and printed (`curStageID` is then not trusted: the position is `first + point`);
- the stage lines: `tools.stage_lines.load_catalog` (first and last Stage ID, category, the phase cap Stage ID);
- the current phase: `tools.phase_buff.phase_at` over the `SeasonPhase` rows, as the client's `ed.GetSeasonPhase`;
- the saved results: `gamelab.web.data.saved_entries` and `saved_winners` over `lineup/` of the work folder and of the
  hot-update work folder (the decoded pack the client runs, `gamelab.paths.hotupdate_work_dir`);
- the account today: `tools.lineup.read_account`, `play_account`, `account_state`, `pack_hash`, exactly as a lineup
  run reads it (the newest login by server time; `--account-from none` reads the capture folders only).

Definitions (ours; each is a rule of this tool, not a client fact):
- a stage's verdict comes from its eligible results. A result with a non-empty `what_if`, or of another uid, is left
  out and counted; a result with no `uid` (saved before OPT-17) is eligible. Fresh results (below) decide a stage
  when it has any; else the stale ones. Within the deciding results one winner makes the stage won, and a disagreement
  is counted (`conflicts`; `overruled` is a stale result the fresh ones contradict);
- a winner is a team with at least `--min-wins` saved wins (default 1, `saved_winners(doc, 1)`, the site's `winners`; the
  results play 3 seeds, so `--min-wins 3` asks for a team that won on every seed);
- a blocker has a saved result and no saved winner; a stage with no saved result is unknown and ends the playable
  run, so nothing behind it is counted. A blocker's prize is the run of won stages right after it;
- a cleared stage is one before a line's position (`first + point`); `report` counts the cleared stages that have a
  saved verdict over every line with points, the endless lines of earlier phases too, to check the verdicts against the
  game;
- a verdict is fresh when the result's uid, account state, `login_ms`, pack hash, engine and played daily buff equal today's
  (`tools.lineup.account_info` and `tools.phase_buff.played`, the same values the result key hashes);
- a line is in progress when its points are above 0 and it is a regular line (category 1) or a line of the current
  phase. An endless line of an earlier phase with points is listed, not counted;
- the horizon is the number of stages from the player's position, cut at the line's last stage or the current
  phase's cap Stage ID (`StageLineLimit`), whichever comes first.

Output is counts only (no uid, name, token, hero id or absolute Stage ID); `--verbose` adds line-relative stage
numbers. Exit code 0 when the counts are printed (all zero for no saved results), 1 when there is no login or no
template (the reason on stderr), 2 for a bad option (`--horizon 0`). The lupa host and the captures are loaded only
by `report` itself, so the pure functions below run with no game data.

Step 2, `closeness [--sets 40] [--plan]`: does "how close a lost battle came" rank near-wins? The engine reports, per
enemy unit, the HP left (`rounds[-1].oppoDyns[].dyn`), and the store drops it. `closeness` takes, per stage, one lost
battle of a team that also has a stored win (the positive) and up to 30 losses of teams that never won (the
negatives), replays them on today's engine, and counts how often the positive ranks in the top 3 by enemy HP share
left (A), by damage (B) and by seconds (C). Scale of `hpPct` (READ IN CODE, `hu_game_module1.lua:89456-89462`, the
unit dynamics builder): `math.ceil(hp / attribs.HP * 10000)`, so 10000 is a full unit and 0 a dead one; `hp` is
`max(1, ceil(hp))` for an alive unit, else 0 (89440-89455). The `UseHpLeft` modes send `dyn.hpLeft` instead (89501) and
`dyn.hpMax` (89508, `GetMaxHp`) either way; `stat.hpLoss` is `round(init_hp - hp)` floored at 0 (89482-89533).
shortcut: the HP-weighted share weights each unit by `hpMax` while `hpPct` is relative to `attribs.HP` (the two agree
unless a buff changes the maximum). A win is `result == 1`, a loss any other stored result (the store holds 1 and 2).
`closeness` without `--plan` plays up to 1,280 battles and is run only when the maintainer asks (R1); `--plan` opens
the store read-only and plays nothing. The pass line is a rule of this tool. Writes `<work>/frontier/closeness.json`.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace


if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import luajit  # noqa: E402
from gamelab.accounts import result_is_of  # noqa: E402

SEASON = 108  # the season of the plan's measurements (tools.stage_lines default)
HORIZON = 30
NEG_MAX, NEG_MIN, TOP = 30, 25, 3  # negatives a set takes, fewest it keeps after replay, ranks that count as a hit
WON, BLOCKER, UNKNOWN = "W", ".", "?"  # the marks of a line's stage string


# ---- pure: progress, verdicts, one line, the report ----------------------------------------------------------------

def read_progress(user, season=SEASON):
    """{StageLineType: {"cur": curStageID, "point": point}} of `season` from a Dn_User (the first entry of a line
    wins when a login lists it twice)."""
    out = {}
    for st in user.stages:
        if int(st.season) != season:
            continue
        for info in st.stageLineInfos:
            out.setdefault(int(info.type), {"cur": int(info.curStageID), "point": int(info.point)})
    return out


def is_fresh(inputs, today, buff_for, stage):
    """True when a result's `inputs` carry today's uid, account state, login time, pack hash and played buff, and
    the engine of this process (`gamelab.luajit.may_reuse`; no stamp is the stock engine).
    `today` is {"uid", "state", "login_ms", "pack_hash"}; `buff_for(stage)` gives today's (buff id, level, mode)
    for the stage and is called only when the other four match. A missing field is not equal to today's."""
    a = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
    saved = (a.get("uid"), a.get("state"), a.get("login_ms"), inputs.get("pack_hash"))
    if saved != (today["uid"], today["state"], today["login_ms"], today["pack_hash"]) \
            or not luajit.may_reuse(inputs):
        return False
    b = inputs.get("buff") if isinstance(inputs.get("buff"), dict) else {}
    return (b.get("id"), b.get("level"), b.get("mode")) == tuple(buff_for(stage))


def saved_winners(doc, min_wins=1):
    """`gamelab.web.data.winners` with the placed teams that have no row in `ranking` counted too, each by its best row, with
    its own order, squares and artifact. `winners` starts from `ranking` and would drop them. MEASURED (1,146 stage documents,
    1,298 placed rows): every placed team has a ranking row, because `lineup_seeds.merge` adds one; this holds for a file that
    does not."""
    from gamelab.sim import search_key
    from gamelab.web.data import winners
    ranked, best = {tuple(sorted(r["team"])) for r in doc["ranking"]}, {}
    for p in sorted(doc.get("placed") or (), key=search_key.row_key, reverse=True):
        team = tuple(sorted(p["team"]))
        if team not in ranked:
            best.setdefault(team, {"seeds": None, **p})
    if not best:
        return winners(doc, min_wins)
    more = list(best.values())  # first in `placed` too: `winners` takes a team's first row there
    return winners({**doc, "ranking": [*doc["ranking"], *more], "placed": [*more, *doc["placed"]]}, min_wins)


def stage_verdicts(entries, uid, today, buff_for, min_wins=1, unlabelled=None):
    """({stage: verdict}, Counter of left-out results) from `saved_entries` rows. A verdict is {"won", "fresh",
    "results", "conflict", "overruled"}. Left out (counted by reason): "what_if" (a what-if run), "other uid", "malformed"
    (no stage document with a ranking), "no stage number"."""
    skipped, by_stage = Counter(), {}
    for e in entries:
        if not isinstance(e["stage"], int):
            skipped["no stage number"] += 1
            continue
        inputs = e["inputs"] if isinstance(e["inputs"], dict) else {}
        if inputs.get("what_if"):
            skipped["what_if"] += 1
            continue
        acc = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
        if not result_is_of(acc, uid, unlabelled):
            skipped["other uid"] += 1
            continue
        try:
            won = bool(saved_winners(e["doc"], min_wins))
        except (KeyError, TypeError, AttributeError):
            skipped["malformed"] += 1
            continue
        by_stage.setdefault(e["stage"], []).append((is_fresh(inputs, today, buff_for, e["stage"]), won))
    out = {}
    for stage, rows in sorted(by_stage.items()):
        fresh = [r for r in rows if r[0]]
        use = fresh or rows
        won = any(w for _, w in use)
        out[stage] = {"won": won, "fresh": bool(fresh), "results": len(rows),
                      "conflict": len({w for _, w in use}) > 1,
                      "overruled": bool(fresh) and any(not f and w != won for f, w in rows)}
    return out, skipped


def line_position(row, cur, point):
    """(Stage ID of the next stage to play, whether `curStageID` differs from `first + point`). A `curStageID` off
    the line is not trusted: the position is then `first + point`."""
    expected = row["first"] + point
    on_line = row["first"] <= cur <= row["last"]
    return (cur if on_line else expected), cur != expected


def line_view(row, cur, point, verdicts, horizon, cap=None):
    """The view of one line from the player's position: {"number" (1-based stage number of the position), "marks" (a
    string of W won, '.' blocker, '?' unknown, one per stage from the position, ending at the first unknown),
    "stages" (the stages the horizon reaches), "cut" (the horizon was cut by the line's end or the cap), "blockers",
    "prizes" (per blocker, the run of won stages right after it, to the line's end or cap), "next_won",
    "mismatch", and the verdict counts "ahead" (saved stages at or past the position), "ahead_fresh", "cleared"
    (saved stages before it) and "cleared_won"}. `cap` is the phase cap Stage ID or None."""
    pos, mismatch = line_position(row, cur, point)
    end = min(row["last"], cap) if cap else row["last"]
    reach = min(end, pos + horizon - 1)
    marks, blockers = "", []
    for s in range(pos, reach + 1):
        v = verdicts.get(s)
        if v is None:
            marks += UNKNOWN
            break
        marks += WON if v["won"] else BLOCKER
        if not v["won"]:
            blockers.append(s)
    prizes = []
    for s in blockers:
        n = 0
        while s + n + 1 <= end and verdicts.get(s + n + 1, {}).get("won"):
            n += 1
        prizes.append(n)
    ahead = [v for s, v in verdicts.items() if pos <= s <= row["last"]]
    cleared = [v for s, v in verdicts.items() if row["first"] <= s < pos]
    return {"number": pos - row["first"] + 1, "marks": marks, "stages": max(0, reach - pos + 1),
            "cut": pos + horizon - 1 > end, "blockers": len(blockers), "prizes": prizes,
            "next_won": marks[:1] == WON, "mismatch": mismatch, "ahead": len(ahead),
            "ahead_fresh": sum(v["fresh"] for v in ahead), "cleared": len(cleared),
            "cleared_won": sum(v["won"] for v in cleared)}


def classify_lines(progress, catalog, phase):
    """Split the lines of `progress` ({line: {"cur", "point"}}) for a report: ([(row, cur, point)] in progress,
    {"at 0 points", "earlier phase", "not in the catalog"} counts, [(line, point)] of the earlier-phase lines).
    `phase` is the current phase number or None; `catalog` as tools.stage_lines.build_catalog."""
    rows = {r["line"]: r for r in catalog["lines"]}
    mine = {r["line"] for r in catalog["lines"] if phase in r["phases"]}
    live, other, earlier = [], Counter(), []
    for line, p in sorted(progress.items()):
        row = rows.get(line)
        if row is None or row["first"] is None:
            other["not in the catalog"] += 1
        elif p["point"] <= 0:
            other["at 0 points"] += 1
        elif row["category"] == 1 or line in mine:
            live.append((row, p["cur"], p["point"]))
        else:
            other["earlier phase"] += 1
            earlier.append((line, p["point"]))
    return live, other, earlier


def cleared_counts(progress, catalog, verdicts):
    """(stages with a saved verdict that the player has cleared, how many of them had a saved winner), over every line
    of `progress` with points, the endless lines of earlier phases included: a cleared stage is one before the line's
    position (`first + point`). It checks the saved verdicts against the game, so it is not limited to the lines in
    progress."""
    rows = {r["line"]: r for r in catalog["lines"] if r["first"] is not None}
    seen = won = 0
    for line, p in progress.items():
        row = rows.get(line)
        if row is None or p["point"] <= 0:
            continue
        for s, v in verdicts.items():
            if row["first"] <= s < min(row["first"] + p["point"], row["last"] + 1):
                seen += 1
                won += v["won"]
    return seen, won


def build_report(progress, catalog, phase, verdicts, skipped, horizon=HORIZON, files=0, unreadable=0):
    """The report as a dict: the counts the output line prints, the left-out counts, and "lines" (one `line_view`
    per line in progress, with its kind and `earlier`'s lines). Pure: no game data."""
    live, other, earlier = classify_lines(progress, catalog, phase)
    cleared = cleared_counts(progress, catalog, verdicts)
    views = []
    for row, cur, point in live:
        cap = row["caps"].get(phase)
        views.append(dict(line_view(row, cur, point, verdicts, horizon, cap), kind=row["kind"], line=row["line"]))
    return {"horizon": horizon, "lines_in_progress": len(views),
            "next_won": sum(v["next_won"] for v in views),
            "blockers": sum(v["blockers"] for v in views),
            "verdicts_fresh": sum(v["ahead_fresh"] for v in views), "verdicts": sum(v["ahead"] for v in views),
            "cleared": cleared[0], "cleared_won": cleared[1],
            "lines_not_counted": dict(sorted(other.items())), "earlier_phase": earlier,
            "mismatch_lines": sum(v["mismatch"] for v in views),
            "unknown_in_horizon": sum(v["marks"].endswith(UNKNOWN) for v in views),
            "cut_lines": sum(v["cut"] for v in views),
            "results_left_out": dict(sorted(skipped.items())),
            "conflicts": sum(v["conflict"] for v in verdicts.values()),
            "overruled": sum(v["overruled"] for v in verdicts.values()),
            "files": files, "unreadable_files": unreadable, "lines": views}


def report_lines(rep, verbose=False):
    """The report's output lines. The first is the plan's Outcome line; the rest are the counts behind it."""
    h = rep["horizon"]
    out = [f"lines in progress {rep['lines_in_progress']}; next stage has a saved winner on {rep['next_won']} of "
           f"{rep['lines_in_progress']}; blockers within {h} stages: {rep['blockers']}; saved verdicts from today's "
           f"login: {rep['verdicts_fresh']} of {rep['verdicts']}; cleared stages that had a saved winner: "
           f"{rep['cleared_won']} of {rep['cleared']}"]
    other = ", ".join(f"{k} {v}" for k, v in rep["lines_not_counted"].items()) or "none"
    out.append(f"lines not counted: {other}")
    left = ", ".join(f"{k} {v}" for k, v in rep["results_left_out"].items()) or "none"
    out.append(f"saved results read: {rep['files']} files ({rep['unreadable_files']} unreadable); left out: {left}")
    out.append(f"stages with opposite verdicts in their deciding results: {rep['conflicts']}; stale results a fresh "
               f"one overruled: {rep['overruled']}")
    out.append(f"curStageID differs from first + point on {rep['mismatch_lines']} of {rep['lines_in_progress']} lines;"
               f" horizon ends in an unknown stage on {rep['unknown_in_horizon']}, cut by the line's end or the phase"
               f" cap on {rep['cut_lines']}")
    if verbose:
        for v in rep["lines"]:
            out.append(f"  {v['kind']}: at stage {v['number']}, next {len(v['marks'])} stages {v['marks'] or '-'}"
                       f" (W won, . blocker, ? unknown); prizes {v['prizes']}"
                       + ("; curStageID differs from first + point" if v["mismatch"] else ""))
        for line, point in rep["earlier_phase"]:
            out.append(f"  earlier-phase line {line}: {point} points (listed, not counted)")
    return out


def public(rep, verbose=False):
    """The report as written to JSON: counts only; with `verbose`, the line-relative views too."""
    out = {k: v for k, v in rep.items() if k not in ("lines", "earlier_phase")}
    out["earlier_phase_lines"] = len(rep["earlier_phase"])
    if verbose:
        out["lines"] = [{k: v for k, v in x.items() if k != "line"} for x in rep["lines"]]
        out["earlier_phase"] = [p for _, p in rep["earlier_phase"]]
    return out


# ---- closeness: the output tap, detail, the sets, the ranking (step 2) ----------------------------------------------

def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def unit_share(unit):
    """(hp share left 0..1 or None, hpMax or 0, hpLoss) of one `oppoDyns` entry. `dyn.hpLeft` (the UseHpLeft modes) is
    clamped at 0 and divided by `hpMax`; else `dyn.pct.hpPct` (10000 = full, see the module docstring; an omitted
    `hpPct` is 0, as `tools.replay_battles` reads it). A share needs `hpMax` above 0."""
    dyn = unit.get("dyn") if isinstance(unit.get("dyn"), dict) else {}
    stat = unit.get("stat") if isinstance(unit.get("stat"), dict) else {}
    hp_max = _num(dyn.get("hpMax")) or 0
    loss = max(0, _num(stat.get("hpLoss")) or 0)
    share = None
    if hp_max > 0:
        if "hpLeft" in dyn and _num(dyn["hpLeft"]) is not None:
            share = max(0, dyn["hpLeft"]) / hp_max
        elif isinstance(dyn.get("pct"), dict):
            share = max(0, _num(dyn["pct"].get("hpPct")) or 0) / 10000
    return share, max(0, hp_max), loss


def detail(out):
    """From the last round's `oppoDyns`, over units with a `monster` key (a summon, `spawnMonster`, is not one):
    {"units", "alive", "share", "loss"}. `share` is the HP share left weighted by `hpMax`, `loss` the `hpLoss` over
    `hpMax`; both None when no unit has a share. A unit with no share is counted in `units` and never `alive`; alive
    means a share above 0. Returns None for an output that is not a dict with a list of rounds (never raises)."""
    try:
        rounds = out.get("rounds") if isinstance(out, dict) else None
        if not isinstance(rounds, list) or not rounds or not isinstance(rounds[-1], dict):
            return None
        dyns = rounds[-1].get("oppoDyns") or []
        units = alive = 0
        weight = left = lost = 0.0
        for u in dyns:
            key = u.get("unitKey") if isinstance(u, dict) else None
            if not isinstance(key, dict) or "monster" not in key:
                continue
            units += 1
            share, hp_max, loss = unit_share(u)
            if share is None:
                continue
            alive += share > 0
            weight += hp_max
            left += share * hp_max
            lost += min(loss, hp_max)
        return {"units": units, "alive": alive, "share": left / weight if weight else None,
                "loss": lost / weight if weight else None}
    except (AttributeError, TypeError):
        return None


class _Tap:
    """A stand-in for `lineup._W["host"]`: `run` keeps the battle's output in `last` (None while it runs and after a
    host error) and every other attribute is the host's (`lua_shape`, `new_runtime`, `load`, ...)."""

    def __init__(self, host):
        self._host = host
        self.last = None

    def run(self, *args, **kwargs):
        self.last = None
        self.last = self._host.run(*args, **kwargs)
        return self.last

    def __getattr__(self, name):
        return getattr(self._host, name)


CONFIG_COLS = ("data_blob", "team_blob", "units", "artifact_id", "artifact_level", "artifact_swap", "ults")
_ROW_SQL = ("SELECT b.battle_key, b.result, b.seed, b.data_blob, b.team_blob, b.units, b.artifact_id, "
            "b.artifact_level, b.artifact_swap, b.ults, s.site, b.engine_digest FROM sightings s JOIN battles b "
            "ON b.battle_key = s.battle_key WHERE s.stage = ? AND b.pack_hash = ? AND b.error IS NULL "
            "AND b.result IS NOT NULL")


def stage_rows(db, stage, pack):
    """The stage's played battles of `pack` on this process's engine, the stock one or LuaJIT, of any version, as dicts, one
    per battle key ("team" is True when any sighting at the stage was site `team`), in key order. Error rows are left out.
    A battle's `engine_digest` is that of its run, and a run on LuaJIT says so in its options (`lineup.history_run`)."""
    jit = {d for (d,) in db.execute("SELECT DISTINCT engine_digest FROM runs WHERE json_extract(options, '$.engine') IS NOT NULL")}
    rows = {}
    cur = db.execute(_ROW_SQL, (str(stage), pack))
    names = [c[0] for c in cur.description]
    for r in cur:
        d = dict(zip(names, r))
        if (d.pop("engine_digest") in jit) != bool(luajit.stamp()):
            continue
        site = d.pop("site")
        d["key"] = d.pop("battle_key")
        d["team"] = rows.get(d["key"], {}).get("team", False) or site == "team"
        rows[d["key"]] = d
    for d in rows.values():
        d["cfg"] = tuple(d[c] for c in CONFIG_COLS)
    return [rows[k] for k in sorted(rows)]


def pick_set(rows, neg_max=NEG_MAX, neg_min=NEG_MIN):
    """(set or None, reason) from one stage's `stage_rows`. Groups are (data blob, seed) of the site-`team` losses, in
    that order; the first group with a positive (its lowest-key loss whose configuration has a stored win, on any
    seed) and at least `neg_min` negatives wins. Negatives are the `neg_max` lowest-key losses of the group whose
    configuration has no stored win. The witness is the positive configuration's lowest-key win. Reasons when None:
    "no positive", "few negatives"."""
    first_win = {}
    for r in rows:
        if r["result"] == 1:
            first_win.setdefault(r["cfg"], r)
    groups = {}
    for r in rows:
        if r["team"] and r["result"] != 1:
            groups.setdefault((r["data_blob"], r["seed"]), []).append(r)
    reason = "no positive"
    for g in sorted(groups, key=lambda g: (str(g[0]), str(g[1]))):
        pos = next((r for r in groups[g] if r["cfg"] in first_win), None)
        if pos is None:
            continue
        negs = [r for r in groups[g] if r["cfg"] not in first_win][:neg_max]
        if len(negs) >= neg_min:
            return {"positive": pos, "witness": first_win[pos["cfg"]], "negatives": negs}, ""
        reason = "few negatives"
    return None, reason


def stage_ids(db):
    """The numeric stage ids with an optimizer sighting at site `team`, ascending."""
    q = "SELECT DISTINCT stage FROM sightings WHERE source = 'optimizer' AND site = 'team'"
    return sorted(int(s) for (s,) in db.execute(q) if s is not None and str(s).isdigit())


def select_sets(db, pack, sets=40, neg_max=NEG_MAX, neg_min=NEG_MIN):
    """([set + {"stage"}], Counter of stages passed over by reason), walking `stage_ids` ascending until `sets`."""
    out, skipped = [], Counter()
    for stage in stage_ids(db):
        got, reason = pick_set(stage_rows(db, stage, pack), neg_max, neg_min)
        if got is None:
            skipped[reason] += 1
            continue
        out.append({"stage": stage, **got})
        if len(out) == sets:
            break
    return out, skipped


def battles_in(sets):
    """The most battles `sets` play: witness, positive and the negatives of each."""
    return sum(2 + len(s["negatives"]) for s in sets)


def replay_battles(db, rows):
    """{battle key: {"result", "damage", "secs", "detail"}} for `rows` played on today's engine, as
    `tools.history_replay.replay` plays them (`history.rebuild`, `lineup._init` once per team, `lineup._play`) with no
    spool and the host wrapped in a `_Tap`. A host error or an exception gives result None. Writes nothing."""
    from tools import history, lineup
    from tools.modes import quiet
    store, out, key = SimpleNamespace(db=db), {}, None
    for row in sorted(rows, key=lambda r: (r["data_blob"], r["team_blob"], r["ults"], r["key"])):
        try:
            r = history.rebuild(store, row["key"])
        except Exception:  # LookupError for a blob; anything else is a template the code rejects
            out[row["key"]] = {"result": None, "damage": None, "secs": None, "detail": None}
            continue
        try:
            with quiet():
                if (row["data_blob"], row["team_blob"], row["ults"]) != key:
                    from gamelab.paths import work_dir
                    lineup._init(str(work_dir()), r["data"], r["team"], r["roster"], r["ults"], log=None)
                    key = (row["data_blob"], row["team_blob"], row["ults"])
                if not isinstance(lineup._W["host"], _Tap):
                    lineup._W["host"] = _Tap(lineup._W["host"])
                lineup._W["roster"] = r["roster"]
                got = lineup._play(r["task"])
            tap = lineup._W["host"]
            res = got[3]
            last = tap.last if res is not None else None
            out[row["key"]] = {"result": res, "damage": got[4] if res is not None else None,
                               "secs": _num(last.get("battleSecs")) if isinstance(last, dict) else None,
                               "detail": detail(last)}
        except Exception:
            key = None
            out[row["key"]] = {"result": None, "damage": None, "secs": None, "detail": None}
    return out


def metric_keys(b):
    """(A, B, C) sort keys of one played battle, smaller is closer: enemy HP share left, then damage and seconds
    negated (more is closer). A missing value is infinity, so it ranks last."""
    inf = float("inf")
    share = (b.get("detail") or {}).get("share")
    dmg, secs = _num(b.get("damage")), _num(b.get("secs"))
    return (inf if share is None else share, inf if dmg is None else -dmg, inf if secs is None else -secs)


def rank_of(pos, negs):
    """(rank A, rank B, rank C) of `pos` among `negs`, 1 = closest. A tie counts against the positive."""
    pk = metric_keys(pos)
    nk = [metric_keys(n) for n in negs]
    return tuple(1 + sum(1 for k in nk if k[i] <= pk[i]) for i in range(3))


def score_sets(sets, played, neg_min=NEG_MIN, top=TOP):
    """Judge `sets` against `played` ({key: replay_battles entry}). A set counts when today the witness wins and the
    positive loses; negatives that do not lose today are dropped; fewer than `neg_min` left drops the set. Returns
    {"sets", "counted", "dropped": {...}, "negatives_dropped", "A", "B", "C", "pass"} with A, B, C the sets whose
    positive ranks in the top `top`; pass: A >= 0.6 P and A >= B + 0.1 P (P = counted, at least 1)."""
    dropped, neg_dropped, hits, counted = Counter(), 0, [0, 0, 0], 0
    for s in sets:
        w, p = played.get(s["witness"]["key"]), played.get(s["positive"]["key"])
        if not w or w["result"] != 1:
            dropped["witness not winning today"] += 1
            continue
        if not p or p["result"] is None or p["result"] == 1:
            dropped["positive not losing today"] += 1
            continue
        negs = [played[n["key"]] for n in s["negatives"] if n["key"] in played]
        keep = [n for n in negs if n["result"] is not None and n["result"] != 1]
        neg_dropped += len(s["negatives"]) - len(keep)
        if len(keep) < neg_min:
            dropped["too few negatives"] += 1
            continue
        counted += 1
        for i, r in enumerate(rank_of(p, keep)):
            hits[i] += r <= top
    a, b, c = hits
    ok = counted > 0 and a >= 0.6 * counted and a >= b + 0.1 * counted
    return {"sets": len(sets), "counted": counted, "dropped": dict(dropped), "negatives_dropped": neg_dropped,
            "A": a, "B": b, "C": c, "pass": ok}


def closeness_lines(res):
    d = res["dropped"]
    return [f"sets {res['sets']}, counted {res['counted']}; dropped {sum(d.values())} sets "
            f"({', '.join(f'{k} {v}' for k, v in sorted(d.items())) or 'none'}), "
            f"{res['negatives_dropped']} negatives",
            f"top {TOP} by HP share left (A): {res['A']} of {res['counted']}; by damage (B): {res['B']} of "
            f"{res['counted']}; by seconds (C): {res['C']} of {res['counted']}",
            "PASS" if res["pass"] else "FAIL"]


# ---- the commands: read the account and the saved results, print ---------------------------------------------------

def lineup_dirs(work=None):
    """The `lineup/` folders of the work folder and of its hot-update sibling, existing ones only, no repeats."""
    from gamelab.paths import hotupdate_work_dir, work_dir
    base = work_dir() if work is None else Path(work)
    out, seen = [], set()
    for d in (base / "lineup", hotupdate_work_dir(base) / "lineup"):
        if d.is_dir() and d.resolve() not in seen:
            seen.add(d.resolve())
            out.append(d)
    return out


def load_context(args, err):
    """What `report` reads from the game files: {"today", "uid", "progress", "catalog", "phase", "buff_for"}, or None
    with the reason given to `err` (no pack, key, captures, login or template). The lupa host loads here, not on
    import."""
    from tools import check_stage
    check_stage._switch_to_hotupdate()
    from gamelab.paths import WORK_DIR_NAME, main_checkout
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import lineup, phase_buff, stage_lines
    if not host.available():
        err(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
        return None
    key = codec.request_key()
    if key is None:
        err("no request key in the work folder's keys/ (LD-9)")
        return None
    if args.captures:
        dirs = [Path(d) for d in args.captures]
    else:
        root = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        dirs = [d for d in sorted(root.glob("*")) if d.is_dir()]
    if not dirs:
        err("no capture folders: pass them or fill captures/streams in the work folder")
        return None
    from gamelab import accounts as registry
    from tools import accounts
    try:
        acc = accounts.read_account(dirs, host.pool(), key, acct=getattr(args, "acct", None), uid=args.uid,
                                    account_from=args.account_from or "auto")
        table = registry.load()
        if acc["name"] is None and table:  # a registry exists: the outputs need the account's name
            raise registry.AccountError(f"{acc['note']} is not registered: python -m tools.accounts add NAME")
        from gamelab.paths import work_dir
        registry.require_adopted(work_dir())  # no output into an empty per-account folder before `adopt`
        unlabelled = next((table[n] for n, e in registry.settings().items() if e.get("unlabelled")), None)
    except registry.AccountError as e:
        err(f"frontier: {e}")
        sys.exit(2)
    except ValueError as e:
        err(f"{e}: need a login reply (Dn_User) in the captures")
        return None
    args.area_name = acc["name"]
    if acc["data"] is None:
        err(f"no stage.startBattleRound of the uid in the captures ({acc['note']}): no template")
        return None
    data, parts = lineup.play_account(acc, "newest")
    account = lineup.account_info(acc, parts, data)
    today = {"uid": acc["uid"], "state": account["state"], "login_ms": acc["user_ms"],
             "pack_hash": lineup.pack_hash()}
    lua = host.new_runtime()
    host.load(lua)
    catalog = stage_lines.load_catalog(args.season, lua)
    cfg = phase_buff.load_config(lua, args.season)
    when = phase_buff.parse_when(args.when)
    phase = phase_buff.phase_at(cfg["phases"], when)
    tpl = phase_buff.template_buff(data.self.players[0].buffs)
    spec = "auto" if args.when == "now" else f"auto@{args.when}"
    cache = {}

    def buff_for(stage):
        if stage not in cache:
            mode, buff, _, _ = phase_buff.resolve(lua, spec, stage, tpl)
            cache[stage] = phase_buff.played(mode, buff, tpl)
        return cache[stage]
    return {"today": today, "uid": acc["uid"], "progress": read_progress(acc["user"], args.season),
            "catalog": catalog, "phase": phase["phase"] if phase else None, "buff_for": buff_for,
            "name": acc["name"], "unlabelled": unlabelled, "acc": acc, "dirs": dirs, "key": key, "lua": lua, "data": data, "buff_config": cfg, "now": when}


def cmd_report(args, ap):
    if args.horizon < 1:
        ap.error("--horizon must be 1 or more")
    if args.min_wins < 1:
        ap.error("--min-wins must be 1 or more")
    if args.account_from:
        from tools import lineup
        try:
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
    dirs = [Path(d) for d in args.results] if args.results else lineup_dirs()
    err = lambda m: print(m, file=sys.stderr)  # noqa: E731
    ctx = load_context(args, err)
    if ctx is None:
        return 1
    from gamelab.web.data import saved_entries
    entries, files, unreadable = [], 0, 0
    for d in dirs:
        e, f, u = saved_entries(d)
        entries += e
        files += f
        unreadable += u
    verdicts, skipped = stage_verdicts(entries, ctx["uid"], ctx["today"], ctx["buff_for"], args.min_wins, ctx.get("unlabelled"))
    rep = build_report(ctx["progress"], ctx["catalog"], ctx["phase"], verdicts, skipped, args.horizon, files, unreadable)
    print("\n".join(report_lines(rep, args.verbose)))
    _write(args, "report.json", public(rep, args.verbose))  # after load_context: the hot-update work folder
    return 0


def cmd_closeness(args, ap):
    if args.sets < 1:
        ap.error("--sets must be 1 or more")
    from tools import check_stage
    check_stage._switch_to_hotupdate()
    from gamelab.paths import ensure_outside_repo, work_dir
    from gamelab import accounts as registry
    from tools import accounts, history, lineup, nearby
    try:  # the name only: the result goes to frontier/<name>/, where `rank` reads
        table = registry.load()
        uid = registry.pick(table, sorted(table.values()), args.acct)
        args.area_name = registry.name_of(table, uid) if uid is not None else None
        registry.require_adopted(work_dir())
    except registry.AccountError as e:
        print(f"closeness: {e}", file=sys.stderr)
        return 2
    path = history.history_dir(args.history_dir, cli=True) / "battles.db"
    try:
        db = nearby.open_ro(path)
    except FileNotFoundError as e:
        print(f"closeness: {e}", file=sys.stderr)
        return 1
    try:
        pack = lineup.pack_hash()
        sets, skipped = select_sets(db, pack, args.sets)
        if args.plan:
            print(f"sets {len(sets)}, at most {battles_in(sets):,} battles, nothing played "
                  f"(stages passed over: {sum(skipped.values())})")
            return 0
        out = ensure_outside_repo(Path(args.json) if args.json else
                                  accounts.area(args.area_name, "frontier") / "closeness.json")
        rows = {r["key"]: r for s in sets for r in [s["witness"], s["positive"], *s["negatives"]]}
        res = score_sets(sets, replay_battles(db, list(rows.values())))
    finally:
        db.close()
    print("\n".join(closeness_lines(res)))
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(res, f, indent=1, sort_keys=True)
        f.write("\n")
    return 0


# ---- step 5: `levers` (the catalog on today's account) and `check` (the catalog against what the player did) --------

ACCOUNT_KINDS = ("resonance", "gear", "basegear", "pet", "artifact")
HERO_FIELDS = ("quality", "exclusiveActivated", "exclusiveLevel", "awakenLevel", "masteryLevel", "gems")
NO_LEVER_HERO = ("skinID", "hasGloryWing")  # Hero fields no lever and no what_if field writes (lookups 6 and 8 are open)
NO_LEVER_PARTS = ("campTalents", "magicTalents", "avatar")
PROBE_RESONANCE, PROBE_PET = 10, 5  # the sizes of the first-tick probes (steps, not a recommendation)
RULE_FLAGS = ("UseEpGrowth", "UseCampPet", "UseMagicTalents", "UseCampTalent")

_PROBE_LUA = """
if ALL_ORIG_TICK == nil then
  ALL_ORIG_TICK = ed.BattleEngine.Tick
  ALL_ON = false
  ed.BattleEngine.Tick = function(self, ...)
    if not ALL_ON then return ALL_ORIG_TICK(self, ...) end
    local out = {}
    for _, u in ipairs(self.unit_list) do
      local key = u.unitKey
      local kind = key and ((key.player and 'hero') or (key.campPet and 'pet') or (key.subordinate and 'sub')
                            or (key.monster and 'monster')) or 'other'
      local a = {}
      for k, v in pairs(u.fixed_attribs or {}) do if type(v) == 'number' then a[k] = v end end
      out[#out + 1] = {tid = u.tid, kind = kind, level = u.level, attribs = a}
    end
    ALL_OUT = out
    error('HOST_PROBE_STOP', 0)
  end
end
"""


def _ser(x):
    f = getattr(x, "SerializeToString", None)
    return f(deterministic=True) if f else repr(x)


def user_state(user):
    """What `check` compares of one login (a Dn_User): the resonance level and knight heroes, the gear slots
    {(job, slot): equip id}, the pets {camp: level}, the artifacts {tid: level}, the heroes' fields, the balances and the
    parts no lever writes (serialised). Read from the login exactly as `tools.lineup.refresh_account` does."""
    from tools import what_if
    heroes = {}
    for h in user.heroes:
        heroes[int(h.tid)] = {"quality": int(h.quality), "exclusiveActivated": bool(h.exclusiveActivated),
                              "exclusiveLevel": int(h.exclusiveLevel), "awakenLevel": int(h.awakenLevel),
                              "masteryLevel": int(h.masteryLevel), "gems": tuple(sorted(int(g) for g in h.gemIDs)),
                              "skinID": int(h.skinID), "hasGloryWing": bool(h.hasGloryWing)}

    def slots(jobs):
        return {(int(j.job), int(s.slot)): int(s.equipID) for j in jobs for s in j.slotEquips}
    return {"epLv": int(user.knight.epLv), "knights": tuple(int(t) for t in user.knight.heroTids),
            "gear": slots(user.epEquip.jobEquips), "basegear": slots(user.jobEquips),
            "pets": {int(c.camp): int(c.lv) for c in user.campPet.campPets},
            "fairies": {int(f.tid): int(f.level) for f in user.fairies}, "heroes": heroes,
            "balances": what_if.balances_of(user),
            "parts": {"campTalents": tuple(_ser(x) for x in user.campTalent.campTalents),
                      "magicTalents": tuple(_ser(x) for x in user.magicTalent.talents),
                      "avatar": _ser(user.avatar)}}


def diff_states(a, b):
    """-> ([(kind, key, old, new)], heroes new in `b`). Kinds: the five of ACCOUNT_KINDS (key: the slot (job, slot), the
    camp or the artifact tid, None for resonance), `hero:<field>` (key: the hero) and `noLever:<part or field>`. A part a
    state lacks counts as a change to None."""
    ch = []
    if a["epLv"] != b["epLv"]:
        ch.append(("resonance", None, a["epLv"], b["epLv"]))
    for part, kind in (("gear", "gear"), ("basegear", "basegear"), ("pets", "pet"), ("fairies", "artifact")):
        for k in sorted(set(a[part]) | set(b[part])):
            if a[part].get(k) != b[part].get(k):
                ch.append((kind, k, a[part].get(k), b[part].get(k)))
    new = 0
    for tid in sorted(b["heroes"]):
        if tid not in a["heroes"]:
            new += 1
            continue
        for f in HERO_FIELDS + NO_LEVER_HERO:
            x, y = a["heroes"][tid][f], b["heroes"][tid][f]
            if x != y:
                ch.append(("hero:" + f if f in HERO_FIELDS else "noLever:" + f, tid, x, y))
    for name in NO_LEVER_PARTS:
        if a["parts"][name] != b["parts"][name]:
            ch.append(("noLever:" + name, None, None, None))
    return ch, new


def _out(kind, reason=None, res=None):
    """One change's outcome: ok (the catalog reproduces it), the reason when not, and the catalog's cost. `costed` is
    False when the catalog could not price the step (no cost can be compared)."""
    return {"kind": kind, "ok": reason is None, "reason": reason, "costed": res is not None,
            "cost": dict(res.cost) if res else {}, "unresolved": list(res.unresolved) if res else []}


def _gate_reason(res):
    g = res.gate
    return "gate closed" if g.startswith("locked") else "gate not evaluated" if g.startswith("not evaluated") else None


def _check_resonance(a, b, data_e, roster_e, roster_l, rules, ctx_l):
    from dataclasses import replace
    from tools import levers as lv
    n = b["epLv"] - a["epLv"]
    if n < 1:
        return [_out("resonance", "no step up")]
    ctx = replace(ctx_l, knight_ep=a["epLv"], knight_heroes=a["knights"])
    try:
        _, new, res = lv.apply(data_e, roster_e, lv.Lever("resonance", amount=n), rules, ctx)
    except lv.LeverError:
        return [_out("resonance", "past the config table")]
    reason = _gate_reason(res)
    if reason is None:  # the lever raises every hero to the target; a hero the player took further is a difference
        gone = [new[t].epLevel - roster_l[t].epLevel for t in new if t in roster_l and new[t].epLevel != roster_l[t].epLevel]
        if gone:
            reason = ("result differs: a hero ends above max(own, target)" if all(g < 0 for g in gone)
                      else "result differs")
    return [_out("resonance", reason, res)]


def _check_gear(kind, changes, rules, ctx_l, roster_l):
    """Each slot change: the later row is reachable by the chain and its RequireLevel is at most the later login's
    forging level (the forge offers nothing above it). Never costed: a slot can also change by a free wear of a dropped
    piece (ASSUMED, `ep_equip.wearEquips`), so the balances say nothing about the change."""
    from tools import levers as lv
    base = kind == "basegear"
    chains = rules.base_gear if base else rules.ep_gear
    level = None if base else lv.forging_level(rules, ctx_l, roster_l)[0]  # the base gear gate is not read
    outs = []
    for _, _, old, new in changes:
        if old is None or new is None or old not in chains.rows or new not in chains.rows:
            outs.append(_out(kind, "equip not in config"))
            continue
        cur, n = old, 0
        while cur != new and cur is not None and n <= len(chains.rows):
            cur, n = chains.next(cur), n + 1
        if cur != new:
            outs.append(_out(kind, "not reachable by the chain"))
        elif level is None:
            outs.append(_out(kind, "gate not evaluated"))
        else:
            outs.append(_out(kind, "gate closed" if chains.rows[new].require > level else None))
    return outs


def _check_levels(kind, changes, data_e, roster_e, rules, ctx):
    """Pets and artifacts: each change as the lever `pet:CAMP=+N` or `artifact:TID=+N` applied to the earlier state, in
    key order, each on the result of the last."""
    from tools import levers as lv
    cur, outs = data_e, []
    for _, key, old, new in changes:
        if old is None or new is None or new <= old:
            outs.append(_out(kind, "no step up" if old is not None and new is not None else "not at the earlier login"))
            continue
        try:
            cur, _, res = lv.apply(cur, roster_e, lv.Lever(kind, key, new - old), rules, ctx)
        except lv.LeverError as e:
            outs.append(_out(kind, "not at the earlier login" if "has no" in str(e) else "past the config table"))
            continue
        outs.append(_out(kind, _gate_reason(res), res))
    return outs


def _gem_edit(ids):
    from tools import what_if
    if not ids:
        return ("gems", False, None)
    dec = sorted(what_if.decode_gem(g) for g in ids)
    if [d[1] for d in dec] != [1, 2, 3]:
        return None
    return ("gems", False, [(d[2], d[3]) for d in dec])


def _hero_reason(e):
    t = str(e)
    if "needs quality" in t:
        return "unlock quality gate"
    if "must be" in t:
        return "outside the config range"
    if "Gem row" in t or "series" in t:
        return "gem not enabled in config"
    return "other rule"


def _check_heroes(changes, a, b, roster_e, rules, ctx_l):
    """Hero fields: the fields one hero changed are applied together through `tools.what_if.apply` to its earlier state
    (each field counts as one change)."""
    from tools import what_if
    by = {}
    for c in changes:
        by.setdefault(c[1], []).append(c)
    outs = []
    wctx = what_if.Context(ctx_l.floor, ctx_l.knight_ep, {})
    for tid, cs in sorted(by.items()):
        fields = [c[0][5:] for c in cs]
        edits, bad = [], False
        for f in fields:
            if f == "gems":
                e = _gem_edit(b["heroes"][tid]["gems"])
                bad = bad or e is None
                edits += [e] if e else []
            else:
                edits.append((f, False, b["heroes"][tid][f]))
        reason, ap, new = None, None, None
        if tid not in roster_e or rules.what_if is None:
            reason = "not at the earlier login"
        elif bad:
            reason = "gems: not a spec-expressible set"
        else:
            try:
                new, ap = what_if.apply(roster_e[tid], edits, rules.what_if, wctx)
            except what_if.WhatIfError as e:
                reason = _hero_reason(e)
        for i, f in enumerate(fields):
            r = reason
            if r is None:
                got = tuple(sorted(new.gemIDs)) if f == "gems" else getattr(new, f)
                if got != b["heroes"][tid][f]:
                    r = "result differs"
                elif f == "gems" and ap.forgeable is False:
                    r = "gate closed"
            o = _out("hero:" + f, r)
            if ap is not None and i == 0:  # the hero's cost is carried once, by its first changed field
                from tools import levers as lv
                cost, unresolved = lv.price_hero(ap.cost, ap.unresolved, roster_e[tid], new, rules)
                o.update(costed=True, cost=cost, unresolved=unresolved)
            elif ap is not None:
                o["costed"] = True
            outs.append(o)
    return outs


def reproduce_pair(a, b, data_e, roster_e, roster_l, rules, ctx_l):
    """-> (outcomes, heroes new in `b`, the changes in parts with no lever) for the step from state `a` (the earlier
    login) to `b`: every change is tried as catalog steps on the earlier state, with the gates read at the later one
    (`ctx_l`: the phase cap, the knight level, the Idol Tower floor and the resonance of the later login)."""
    from dataclasses import replace
    changes, new_heroes = diff_states(a, b)
    outs, nolever = [], Counter()
    for kind, key, old, new in changes:
        if kind.startswith("noLever:"):
            nolever[kind[8:]] += 1
    if any(c[0] == "resonance" for c in changes):
        outs += _check_resonance(a, b, data_e, roster_e, roster_l, rules, ctx_l)
    for kind in ("gear", "basegear"):
        mine = [c for c in changes if c[0] == kind]
        outs += _check_gear(kind, mine, rules, ctx_l, roster_l)
    mine = [c for c in changes if c[0] == "pet"]
    outs += _check_levels("pet", mine, data_e, roster_e, rules, ctx_l)
    mine = [c for c in changes if c[0] == "artifact"]
    outs += _check_levels("artifact", mine, data_e, roster_e, rules, replace(ctx_l, fairies=dict(a["fairies"])))
    outs += _check_heroes([c for c in changes if c[0].startswith("hero:")], a, b, roster_e, rules, ctx_l)
    return outs, new_heroes, nolever


def cost_state(a, b, outs):
    """How one pair's balances compare with the catalog's cost: None (nothing to price), "unresolved" (a change the
    catalog cannot price, or a cost it does not resolve, or no balances), "consistent" (for every asset the cost uses,
    the balance fell by exactly the catalog's amount) or "differs". "differs" is not a mismatch: between two logins the
    balances also move by income and other spending, which no login shows, so only an exact match is evidence."""
    if not outs:
        return None
    if not a["balances"] or not b["balances"] or any(not o["costed"] or o["unresolved"] for o in outs):
        return "unresolved"
    total = {}
    for o in outs:
        for k, v in o["cost"].items():
            total[k] = total.get(k, 0) + v
    if not total:
        return "unresolved"
    ok = all(a["balances"].get(k, 0) - b["balances"].get(k, 0) == v for k, v in total.items())
    return "consistent" if ok else "differs"


def kind_group(kind):
    """The kind a price is confirmed under: the hero fields together, the two gears together."""
    return "hero fields" if kind.startswith("hero:") else "gear" if kind in ("gear", "basegear") else kind


def price_match(a, b, outs):
    """-> {group: exact} for each priced group with a change in the pair from `a` to `b`. A group is exact when every
    outcome of it is priced and resolved, there are balances at both logins, and for every asset it uses the balance fell
    by exactly the pair's catalog total of that asset (all groups together: the balances do not tell them apart, so two
    groups sharing an asset are both exact or neither). Gear is never in it: a slot can also change by a free wear."""
    groups = {}
    for o in outs:
        groups.setdefault(kind_group(o["kind"]), []).append(o)
    total = {}
    for o in outs:
        if o["costed"]:
            for k, v in o["cost"].items():
                total[k] = total.get(k, 0) + v
    out = {}
    for g, os in groups.items():
        if g == "gear":
            continue
        cost = {}
        for o in os:
            for k, v in o["cost"].items():
                cost[k] = v
        exact = (bool(a["balances"] and b["balances"]) and bool(cost)
                 and all(o["costed"] and not o["unresolved"] for o in os)
                 and all(a["balances"].get(k, 0) - b["balances"].get(k, 0) == total[k] for k in cost))
        out[g] = exact
    return out


def forge_levels(rules):
    """The RequireLevel values the forge can offer: the ForgingLevel of every EquipForgingLevelEp row."""
    return set(rules.forge_level.values())


def forge_targets(data, roster, rules, ctx):
    """-> [ok, slots] for today's account: after `gear:all=max`, how many season-gear slots hold a row the forge can
    request (its RequireLevel is a forging level). Today's `max` lands on the forging level or leaves the slot."""
    from tools import levers as lv
    levels = forge_levels(rules)
    try:
        d = lv.apply(data, roster, lv.Lever("gear", "all", maximum=True), rules, ctx)[0]
    except lv.LeverError:
        return [0, 0]
    ids = [int(x.equipID) for e in d.self.players[0].epJobEquips for x in e.slotEquips]
    return [sum(i in rules.ep_gear.rows and rules.ep_gear.rows[i].require in levels for i in ids), len(ids)]


def check_history(users, rules, ctx_of, data_of):
    """Part a over `users` [(server ms, Dn_User)] of one uid, oldest first. `ctx_of(user, ms)` is the LeverContext of a
    later login and `data_of(user)` the BtData of the earlier one. -> {"pairs", "account" {kind: [ok, total]}, "hero"
    {field: [ok, total]}, "mismatches" Counter {(kind, reason)}, "noLever" Counter, "new_heroes", "cost" Counter,
    "cost_pairs" [(state, n changes)]}."""
    res = {"pairs": 0, "account": {k: [0, 0] for k in ACCOUNT_KINDS}, "hero": {f: [0, 0] for f in HERO_FIELDS},
           "mismatches": Counter(), "noLever": Counter(), "new_heroes": 0, "cost": Counter(),
           "price": {}, "gear_pairs": 0, "forge_slots": [0, 0], "knight_rule": {"knight": [0, 0], "other": [0, 0]}}
    states = [(ms, u, user_state(u)) for ms, u in users]
    levels = forge_levels(rules)
    for _, u, st in states:
        for eid in st["gear"].values():  # a slot on a row the forge never offers is counted, not hidden
            res["forge_slots"][1] += 1
            res["forge_slots"][0] += eid in rules.ep_gear.rows and rules.ep_gear.rows[eid].require in levels
        if st["knights"]:  # the knight rule: knight heroes within the gap, the others at Knight.epLv
            gap = rules.knight_gap
            for h in u.heroes:
                k = res["knight_rule"]["knight" if int(h.tid) in st["knights"] else "other"]
                k[1] += 1
                k[0] += (int(h.epLevel) - st["epLv"] <= gap) if int(h.tid) in st["knights"] else int(h.epLevel) == st["epLv"]
    for (_, ue, a), (ms, ul, b) in zip(states, states[1:]):
        res["pairs"] += 1
        roster_e = {int(h.tid): h for h in ue.heroes}
        roster_l = {int(h.tid): h for h in ul.heroes}
        outs, new_heroes, nolever = reproduce_pair(a, b, data_of(ue), roster_e, roster_l, rules, ctx_of(ul, ms))
        res["new_heroes"] += new_heroes
        res["noLever"].update(nolever)
        for o in outs:
            bucket = res["hero"].get(o["kind"][5:]) if o["kind"].startswith("hero:") else res["account"][o["kind"]]
            bucket[1] += 1
            bucket[0] += o["ok"]
            if not o["ok"]:
                res["mismatches"][(o["kind"], o["reason"])] += 1
        state = cost_state(a, b, outs)
        if state:
            res["cost"][state] += 1
        for g, exact in price_match(a, b, outs).items():
            cnt = res["price"].setdefault(g, [0, 0])
            cnt[0] += exact
            cnt[1] += 1
        res["gear_pairs"] += any(kind_group(o["kind"]) == "gear" for o in outs)
    return res


def check_lines(res, rule_gates=None):
    acc = sum(v[0] for v in res["account"].values()), sum(v[1] for v in res["account"].values())
    hero = sum(v[0] for v in res["hero"].values()), sum(v[1] for v in res["hero"].values())
    parts = lambda d: ", ".join(f"{k} {v[0]} of {v[1]}" for k, v in d.items() if v[1]) or "none"  # noqa: E731
    out = [f"observed upgrades the catalog reproduces: {acc[0]} of {acc[1]} account-wide ({parts(res['account'])}), "
           f"{hero[0]} of {hero[1]} hero-field changes ({parts(res['hero'])}); {res['pairs']} login pairs",
           "mismatches: " + (", ".join(f"{k} / {r} {n}" for (k, r), n in sorted(res["mismatches"].items())) or "none")]
    nl = ", ".join(f"{k} {n}" for k, n in sorted(res["noLever"].items())) or "none"
    out.append(f"changes in parts with no lever: {nl}" + (f"; {rule_gates}" if rule_gates and res["noLever"] else "")
               + f"; heroes new at the later login: {res['new_heroes']}")
    f, kr = res["forge_slots"], res["knight_rule"]
    out.append(f"gear slots at a forging level: {f[0]} of {f[1]} slot-logins")
    if res.get("forge_today"):
        out.append(f"gear:all=max targets the forge can request: {res['forge_today'][0]} of {res['forge_today'][1]} slots")
    out.append(f"knight rule: knight heroes within the gap {kr['knight'][0]} of {kr['knight'][1]}; "
               f"other heroes at the resonance level {kr['other'][0]} of {kr['other'][1]}")
    pr = res["price"]
    exact = ", ".join(f"{g} {c[0]} of {c[1]}" for g, c in sorted(pr.items())) or "none observed"
    unconfirmed = [g for g, c in sorted(pr.items()) if not c[0]]
    line = f"price confirmed by an exact balance match, login pairs: {exact}"
    if res["gear_pairs"]:
        line += "; gear not comparable (a slot can also change by a free wear)"
    out.append(line + "; read in code only: " + (", ".join(unconfirmed) or "none"))
    return out


# ---- levers: the catalog's single steps on today's account ----------------------------------------------------------

def single_steps(data, ctx):
    """The spec of every single step the account has: resonance +1, the forge of each class's season gear (`max`), one
    level of each class's base gear, of each camp pet and of each artifact. (`days` is a free step that depends on the
    line, so it is not counted here.)"""
    from tools import levers as lv
    p = data.self.players[0]
    specs = ["resonance=+1"]
    specs += [f"gear:{lv.JOB_NAMES[j]}=max" for j in sorted({int(e.job) for e in p.epJobEquips})]
    specs += [f"basegear:{lv.JOB_NAMES[j]}=+1" for j in sorted({int(e.job) for e in p.jobEquips})]
    specs += [f"pet:{c}=+1" for c in sorted({int(x.camp) for x in p.campPets})]
    specs += [f"artifact:{t}=+1" for t in sorted(ctx.fairies or ())]
    return specs


def classify_steps(data, roster, rules, ctx, specs):
    """{kind: Counter of "steps", "open", "resolved", "buyable", "saving", "locked", "not evaluated", "none"} for each
    spec applied to today's account. open = the gate is open and a step changes something; resolved = open with every
    cost row priced; buyable = resolved and covered by the balances; saving = a priced cost the balances do not cover;
    none = the config has no such step (a past-the-table level, no step open)."""
    from tools import levers as lv
    from tools import what_if
    out = {}
    for spec in specs:
        lever = lv.parse(spec)
        c = out.setdefault(lever.kind, Counter())
        c["steps"] += 1
        try:
            _, _, res = lv.apply(data, roster, lever, rules, ctx)
        except lv.LeverError:
            c["none"] += 1
            continue
        if res.note:
            c["none"] += 1
        elif res.gate.startswith("locked"):
            c["locked"] += 1
        elif res.gate.startswith("not evaluated"):
            c["not evaluated"] += 1
        else:
            c["open"] += 1
            if not res.unresolved and not res.cost and lever.kind != "days":
                c["priced at nothing"] += 1
            if not res.unresolved:
                c["resolved"] += 1
                c["buyable" if what_if.affordable(res, ctx.balances) else "saving"] += 1
    return out


def levers_lines(table):
    keys = ("steps", "open", "resolved", "buyable", "saving", "locked", "not evaluated", "none")
    label = {"resolved": "cost fully resolved", "buyable": "buyable now", "saving": "needs saving",
             "none": "no step in the config"}
    tot = Counter()
    for c in table.values():
        tot.update(c)
    say = lambda c: "; ".join(f"{label.get(k, k)} {c[k]}" for k in keys)  # noqa: E731
    return ([f"single steps of the account: {say(tot)}"] + [f"  {k}: {say(table[k])}" for k in sorted(table)]
            + [f"open steps priced at nothing: {tot['priced at nothing']}"])


# ---- check part b: does each lever move the battle's first tick? ----------------------------------------------------

def unit_moves(base, new):
    """How many units of the first tick differ: a level or a stat. A unit list of another shape counts every unit."""
    if [(u["kind"], u["tid"]) for u in base] != [(u["kind"], u["tid"]) for u in new]:
        return max(len(base), len(new), 1)
    return sum(1 for x, y in zip(base, new) if x["level"] != y["level"] or x["attribs"] != y["attribs"])


def expect_move(spec_kind, res, flags, camp_fielded=True):
    """Whether the catalog says a lever should change the first tick. A lever the catalog's rule gate shuts (the stage's
    UseEpGrowth or UseCampPet) is expected not to move; so is a camp's pet the team does not field. The other gates are
    about whether the player can buy the step, not about what the engine reads, so they do not matter here.
    Everything else is expected to move when it changed something."""
    if res.gate.startswith("locked (rule"):
        return False
    if spec_kind in ("hero",):
        return bool(flags.get("UseEpGrowth"))
    if spec_kind == "pet":
        return bool(flags.get("UseCampPet")) and camp_fielded
    return bool(res.changes)


def probe_levers(targets, specs_of, build, probe):
    """Part b. For each target (a stage's rule with a saved winning team): `probe(target, None)` is the base first tick,
    `build(target, spec)` -> (probe input, Result, expected move) or None when the config has no such step, and
    `probe(target, input)` the units after it (`none` is built like any lever). -> {"targets", "base_failed", "none_moved", "kinds": {kind: Counter
    "expected", "expected_moved", "unexpected", "unexpected_moved", "not_probed"}, "deviations": Counter}."""
    out = {"targets": 0, "base_failed": 0, "none_moved": 0, "kinds": {}, "deviations": Counter()}
    for t in targets:
        base = probe(t, None)
        if base is None:
            out["base_failed"] += 1
            continue
        out["targets"] += 1
        none = build(t, "none")
        again = probe(t, none[0]) if none else None
        out["none_moved"] += again is None or unit_moves(base, again) > 0
        for spec in specs_of(t):
            kind = spec.split(":")[0].split("=")[0]
            c = out["kinds"].setdefault(kind, Counter())
            built = build(t, spec)
            if built is None:
                c["not_probed"] += 1
                continue
            inp, expected = built
            units = probe(t, inp)
            moved = units is not None and unit_moves(base, units) > 0
            c["expected" if expected else "unexpected"] += 1
            c["expected_moved" if expected else "unexpected_moved"] += moved
            if moved != expected:
                flags = ",".join(f"{k}={'T' if t['flags'].get(k) else 'F'}" for k in ("UseEpGrowth", "UseCampPet"))
                out["deviations"][(kind, "moved where not expected" if moved else "no move where expected", flags)] += 1
    return out


def probe_lines(res):
    exp = sum(c["expected"] for c in res["kinds"].values())
    mov = sum(c["expected_moved"] for c in res["kinds"].values())
    out = [f"levers that move the first tick: {mov} of {exp} (probes where the catalog expects a move; {res['targets']} "
           f"rules probed, {res['base_failed']} with no probe; the probe `none` moved a unit on {res['none_moved']})"]
    for k in sorted(res["kinds"]):
        c = res["kinds"][k]
        out.append(f"  {k}: expected to move {c['expected']}, moved {c['expected_moved']}; expected not to move "
                   f"{c['unexpected']}, moved {c['unexpected_moved']}; not probed (no step) {c['not_probed']}")
    for (k, what, flags), n in sorted(res["deviations"].items()):
        out.append(f"  deviation: {k} {what} on {n} rules with {flags}")
    return out


def rule_flags(lua, rule):
    """{flag: bool} of BattleAttrRule `rule` for RULE_FLAGS (READ IN CODE: the rows `ed.lookupBattleConfig` reads)."""
    get = lua.eval("function(r, f) return ed.lookupBattleConfig('BattleAttrRule', f, r) end")
    return {f: bool(get(rule, f)) for f in RULE_FLAGS}


def line_stage_ids(row, cur, point, horizon, cap=None):
    """The Stage IDs of one line's horizon from the player's position."""
    pos, _ = line_position(row, cur, point)
    end = min(row["last"], cap) if cap else row["last"]
    return list(range(pos, min(end, pos + horizon - 1) + 1))


def winning_teams(entries, uid, unlabelled=None):
    """{stage: hero order} of the first saved winning team of each stage (results of what-if runs and of other uids left
    out), in the order the results are read."""
    out = {}
    for e in entries:
        inputs = e["inputs"] if isinstance(e["inputs"], dict) else {}
        acc = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
        if not isinstance(e["stage"], int) or inputs.get("what_if") or e["stage"] in out:
            continue
        if not result_is_of(acc, uid, unlabelled):
            continue
        try:
            w = saved_winners(e["doc"])
        except (KeyError, TypeError, AttributeError):
            continue
        if w:
            out[e["stage"]] = tuple(int(t) for t in w[0]["order"])
    return out


def rule_targets(stage_ids_by_line, rows, teams, roster, flags_of):
    """One target per stage rule of the lines in progress: the first stage of the horizon with that rule that has a saved
    winning team whose heroes the account owns. -> (targets [{"rule", "stage", "group", "line", "team", "flags"}], rules
    seen, rules with no such stage). `rows` {stage: (group, rule, line, name)}."""
    seen, picked = [], {}
    for ids in stage_ids_by_line:
        for s in ids:
            rule = rows[s][1]
            if rule not in seen:
                seen.append(rule)
            team = teams.get(s)
            if rule not in picked and team and all(t in roster for t in team):
                picked[rule] = {"rule": rule, "stage": s, "group": rows[s][0], "line": rows[s][2], "team": team,
                                "flags": flags_of(rule)}
    return [picked[r] for r in seen if r in picked], len(seen), len(seen) - len(picked)


def rule_gate_text(rules_flags):
    """e.g. 'UseMagicTalents is false for 3 of 5 rules of the lines in progress' for the parts with no lever."""
    n = len(rules_flags)
    f = lambda flag: sum(not x.get(flag) for x in rules_flags)  # noqa: E731
    return (f"rule gates over the {n} rules of the lines in progress: UseCampTalent false for {f('UseCampTalent')}, "
            f"UseMagicTalents false for {f('UseMagicTalents')}")


def make_probe(env):
    """The real first-tick probe: `probe(target, input)` -> the units of the battle's first tick (None when the host
    fails), input None for the account as it is, else (BtData bytes, {tid: Hero bytes}). It plays through `lineup._play` with a Tick hook that records the units and stops the battle
    there (`HOST_PROBE_STOP`); no battle runs a tick further. `env`: {"tpl_self", "work", "data", "roster", "lua",
    "host"}."""
    from tools import lineup
    state = {}

    def probe(t, inp):
        key = (t["rule"], t["team"])
        if state.get("key") != key:
            tmpl = lineup.template_team(env["tpl_self"], lineup.use_camp_pet(env["lua"], t["rule"]))
            lineup.add_config_subs(tmpl, env["lua"], t["team"])
            lineup._init(env["work"], env["data"].SerializeToString(), tmpl, env["roster"], "backstage")
            state["key"] = key
        data, roster = (env["data"].SerializeToString(), env["roster"]) if inp is None else inp
        lineup._W["data"] = type(env["data"]).FromString(data)
        lineup._W["roster"] = roster
        lua = lineup._W["lua"]
        lua.execute(_PROBE_LUA)
        g = lua.globals()
        g.ALL_OUT = None
        g.ALL_ON = True
        try:
            from tools.modes import quiet
            with quiet():
                lineup._play((t["stage"], t["group"], t["rule"], t["team"], lineup._W["data"].seed, None, None))
        finally:
            g.ALL_ON = False
        out = g.ALL_OUT
        return None if out is None else env["host"].to_py(out)
    return probe


# ---- the commands ---------------------------------------------------------------------------------------------------

def _rules_of(lua, roster):
    from tools import levers as lv
    from tools import what_if
    rules = lv.load_rules(lua)
    rules.what_if = what_if.load_rules(lua, sorted(roster))
    return rules


def _today(ctx, args):
    """(roster {tid: Hero} of the newest login, the LeverContext of today's account)."""
    from tools import levers as lv
    user = ctx["acc"]["user"]
    roster = {int(h.tid): h for h in user.heroes}
    fairies = ctx["data"].self.players[0].fairies
    played = int(fairies[0].tid) if len(fairies) else None
    rules = _rules_of(ctx["lua"], roster)
    lctx = lv.context_of(user, rules, args.season, ctx["now"], None, played, ctx["buff_config"], None)
    return roster, rules, lctx


def _write(args, name, doc):
    """The JSON of a command: `--json`, or `frontier/<account>/<name>` (`frontier/<name>` with no registry)."""
    from gamelab.paths import ensure_outside_repo
    from tools import accounts
    path_arg = args.json
    out = ensure_outside_repo(Path(path_arg) if path_arg else accounts.area(getattr(args, "area_name", None), "frontier") / name)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")


def _common(args, ap):
    if args.account_from:
        from tools import lineup
        try:
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
    err = lambda m: print(m, file=sys.stderr)  # noqa: E731
    return load_context(args, err)


def cmd_levers(args, ap):
    ctx = _common(args, ap)
    if ctx is None:
        return 1
    roster, rules, lctx = _today(ctx, args)
    table = classify_steps(ctx["data"], roster, rules, lctx, single_steps(ctx["data"], lctx))
    print("\n".join(levers_lines(table)))
    _write(args, "levers.json", {k: dict(v) for k, v in table.items()})
    return 0


def uid_logins(ctx, args):
    """[(server ms, Dn_User)] of the account's uid, oldest first: the captures' login replies, and the account folders'
    unless `--account-from none`."""
    from tools import lineup
    from gamelab.sim import host
    pool = host.pool()
    logins = lineup.scan_captures(ctx["dirs"], pool, ctx["key"])[0]
    extra = lineup.account_folders(ctx["dirs"], args.account_from or "auto")
    if extra:
        n0 = max([r[1] for r in logins], default=0)
        logins += [(ms, n0 + n, d, u) for ms, n, d, u in lineup.scan_captures(extra, pool, ctx["key"])[0]]
    mine = sorted((r for r in logins if r[3].uid == ctx["uid"]), key=lambda r: (r[0], r[1]))
    return [(r[0], r[3]) for r in mine]


def cmd_check(args, ap):
    if args.horizon < 1:
        ap.error("--horizon must be 1 or more")
    ctx = _common(args, ap)
    if ctx is None:
        return 1
    from tools import levers as lv
    from tools import lineup
    roster, rules, lctx = _today(ctx, args)
    template = ctx["acc"]["data"]
    users = uid_logins(ctx, args)

    def ctx_of(user, ms):
        return lv.context_of(user, rules, args.season, ms // 1000, None, lctx.played_artifact, ctx["buff_config"], None)
    res = check_history(users, rules, ctx_of, lambda u: lineup.refresh_account(template, u)[0])
    res["forge_today"] = forge_targets(ctx["data"], roster, rules, lctx)
    # the rules of the lines in progress
    live, _, _ = classify_lines(ctx["progress"], ctx["catalog"], ctx["phase"])
    ids = [line_stage_ids(row, cur, point, args.horizon, row["caps"].get(ctx["phase"])) for row, cur, point in live]
    rows = lineup.stage_rows(sorted({s for i in ids for s in i}), ctx["lua"])
    flags = {r: rule_flags(ctx["lua"], r) for r in {v[1] for v in rows.values()}}
    print("\n".join(check_lines(res, rule_gate_text(list(flags.values())))))
    doc = {"part_a": {"pairs": res["pairs"], "account": res["account"], "hero": res["hero"],
                      "mismatches": {f"{k} / {r}": n for (k, r), n in sorted(res["mismatches"].items())},
                      "noLever": dict(res["noLever"]), "cost": dict(res["cost"]),
                      "price": res["price"], "gear_pairs": res["gear_pairs"], "forge_slots": res["forge_slots"],
                      "forge_today": res["forge_today"], "knight_rule": res["knight_rule"]}}
    # part b: one saved winning team per rule, the first tick only
    from gamelab.web.data import saved_entries
    from gamelab.sim import host
    entries = [e for d in (Path(x) for x in args.results) for e in saved_entries(d)[0]] if args.results else \
        [e for d in lineup_dirs() for e in saved_entries(d)[0]]
    teams = winning_teams(entries, ctx["uid"], ctx.get("unlabelled"))
    targets, nrules, missing = rule_targets(ids, rows, teams, roster, lambda r: flags[r])
    from gamelab.paths import work_dir
    data = ctx["data"]
    env = {"tpl_self": host.lua_shape(ctx["acc"]["up"].fields[0].self), "lua": ctx["lua"], "host": host,
           "work": str(work_dir()), "data": data, "roster": {t: h.SerializeToString() for t, h in roster.items()}}
    probe = make_probe(env)
    p = data.self.players[0]
    camps = sorted({int(x.camp) for x in p.campPets})
    jobs = sorted({int(x.job) for x in p.jobEquips})
    look = lineup.subordinate_tids(ctx["lua"])
    unit_of = ctx["lua"].eval("function(c) return ed.getUnitIDByCampPetID(c) end")

    def specs_of(t):
        s = [f"resonance=+{PROBE_RESONANCE}", "gear:all=max"] + [f"basegear:{lv.JOB_NAMES[j]}=+1" for j in jobs[:1]]
        return s + [f"pet:{c}=+{PROBE_PET}" for c in camps] + ["artifact:played=+1",
                                                              f"hero:{t['team'][0]}:epLevel=+{PROBE_RESONANCE}"]

    def build(t, spec):
        from dataclasses import replace
        lever = lv.parse(spec)
        try:
            d, r, res_ = lv.apply(data, roster, lever, rules, replace(lctx, rule=t["flags"], stage_line=t["line"]))
        except lv.LeverError:
            return None
        fielded = True
        if lever.kind == "pet":  # the pet unit of the camp must be one the team plays (team_pets, as the engine picks)
            subs = [x for h in t["team"] for x in look(h)]
            fielded = int(unit_of(lever.target)) in lineup.team_pets(ctx["lua"], t["team"], t["rule"], subs)
        return ((d.SerializeToString(), {x: h.SerializeToString() for x, h in r.items()}),
                expect_move(lever.kind, res_, t["flags"], fielded))
    pres = probe_levers(targets, specs_of, build, probe)
    print("\n".join(probe_lines(pres)))
    print(f"rules of the lines in progress: {nrules}; with a saved winning team to probe: {nrules - missing}")
    doc["part_b"] = {"targets": pres["targets"], "base_failed": pres["base_failed"], "none_moved": pres["none_moved"],
                     "kinds": {k: dict(v) for k, v in pres["kinds"].items()},
                     "deviations": {f"{k} / {w} / {f}": n for (k, w, f), n in sorted(pres["deviations"].items())},
                     "rules": nrules, "rules_without_team": missing}
    _write(args, "check.json", doc)
    return 0


# ---- step 6: formations and `rank --plan` ---------------------------------------------------------------------------

NEAR_STAGES, NEAR_WINNERS, MAX_FORMATIONS, SEEDS = 6, 2, 24, 3  # the plan's list sizes; the seeds a lineup run plays
BLOCKERS = 3  # blockers a line contributes (the first ones within the horizon)
SOURCES = ("own placed rows", "nearby winners", "own ranking rows")


def blocker_stages(row, cur, point, verdicts, horizon, cap=None):
    """The Stage IDs of a line's blockers within the horizon, in line order: `line_view`'s walk (it ends at the first
    stage with no saved result), with the stages themselves."""
    out = []
    for s in line_stage_ids(row, cur, point, horizon, cap):
        v = verdicts.get(s)
        if v is None:
            break
        if not v["won"]:
            out.append(s)
    return out


def stage_docs(entries, uid, unlabelled=None):
    """{stage: [stage document]} of the eligible saved results (what-if runs, other uids and results with no stage number
    left out; a result with no `uid` is eligible), in the order the results are read."""
    out = {}
    for e in entries:
        inputs = e["inputs"] if isinstance(e["inputs"], dict) else {}
        acc = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
        if not isinstance(e["stage"], int) or inputs.get("what_if") or not result_is_of(acc, uid, unlabelled):
            continue
        if isinstance(e["doc"], dict):
            out.setdefault(e["stage"], []).append(e["doc"])
    return out


def _slots(s):
    return tuple(int(x) for x in s) if s else None


def _best_artifact(doc, order):
    """(artifact id, level) of the best artifact result of `order` in a stage document, or (None, None)."""
    best = None
    for a in doc.get("artifacts", []) if isinstance(doc.get("artifacts"), list) else []:
        if a.get("order") != order:
            continue
        for c in a.get("ranking", []):
            if best is None or (c.get("wins", 0), c.get("damage", 0)) > (best.get("wins", 0), best.get("damage", 0)):
                best = c
    return (best.get("artifact"), best.get("level")) if best else (None, None)


def own_placed(docs):
    """[{"order", "slots", "artifact"}] of the `placed` rows of a stage's documents, best (wins, damage) first."""
    rows = []
    for doc in docs:
        for p in doc.get("placed", []) if isinstance(doc.get("placed"), list) else []:
            try:
                order = [int(t) for t in p["order"]]
            except (KeyError, TypeError, ValueError):
                continue
            rows.append(((-p.get("wins", 0), -p.get("damage", 0)),
                         {"order": order, "slots": _slots(p.get("slots")), "artifact": _best_artifact(doc, p["order"])[0]}))
    return [r for _, r in sorted(rows, key=lambda x: x[0])]


def own_ranking(docs):
    """[{"order", "slots": None, "artifact": None}] of the `ranking` rows of a stage's documents, best first."""
    rows = []
    for doc in docs:
        for r in doc.get("ranking", []) if isinstance(doc.get("ranking"), list) else []:
            try:
                rows.append(((-r.get("wins", 0), -r.get("damage", 0)),
                             {"order": [int(t) for t in r["team"]], "slots": None, "artifact": None}))
            except (KeyError, TypeError, ValueError):
                continue
    return [r for _, r in sorted(rows, key=lambda x: x[0])]


def near_winners(stage, row, docs_by_stage, near=NEAR_STAGES, per=NEAR_WINNERS):
    """The best `per` saved winners of each of the `near` stages of the line nearest to `stage` that have one, the lower
    stage first on a tie: [{"order", "slots", "artifact"}]. A winner is `saved_winners(doc)` of the stage's documents, best
    (wins, damage) first, one per distinct (order, squares). A winner that was not placed has `slots` None, as `own_ranking`
    gives it: the squares its ranking row names since WEB-14 are that run's default squares, no choice of a search."""
    cands = []
    for s in sorted(docs_by_stage):
        if s == stage or not row["first"] <= s <= row["last"]:
            continue
        ws = []
        for doc in docs_by_stage[s]:
            try:
                ranking = [{k: v for k, v in r.items() if k != "slots"} for r in doc["ranking"]]
                ws += saved_winners({**doc, "ranking": ranking})
            except (KeyError, TypeError, AttributeError):
                continue
        if ws:
            cands.append((abs(s - stage), s, ws))
    out = []
    for _, _, ws in sorted(cands, key=lambda c: c[:2])[:near]:
        seen = set()
        for w in sorted(ws, key=lambda w: (-w["wins"], -w["damage"])):
            key = (tuple(w["order"]), _slots(w["slots"]))
            if key in seen:
                continue
            seen.add(key)
            out.append({"order": [int(t) for t in w["order"]], "slots": _slots(w["slots"]), "artifact": w["artifact"]})
            if len(seen) == per:
                break
    return out


def formations(stage, row, docs_by_stage, fit, art_level=lambda a: None, cap=MAX_FORMATIONS):
    """The formations every lever of the blocker `stage` is played with, in the plan's order: its own `placed` rows, the
    best winners of the nearest stages of the line, its own `ranking` rows on default squares. Deduped by (order,
    squares), the first source wins, cut at `cap`. `fit(order, slots)` is None when the team can be played on this stage,
    else why not ("hero not owned", "squares do not fit"); `art_level(artifact)` is the account's level of an artifact
    or None when it has none (the formation then plays the template's artifact). -> (list of {"order", "slots",
    "artifact", "level", "source"}, Counter of kept per source and dropped per reason)."""
    mine = docs_by_stage.get(stage, [])
    pools = (own_placed(mine), near_winners(stage, row, docs_by_stage), own_ranking(mine))
    out, seen, count = [], set(), Counter()
    for source, rows in zip(SOURCES, pools):
        for f in rows:
            key = (tuple(f["order"]), f["slots"])
            if key in seen:
                count["dropped: duplicate"] += 1
                continue
            why = fit(f["order"], f["slots"])
            if why:
                count["dropped: " + why] += 1
                continue
            seen.add(key)
            if len(out) >= cap:
                count["dropped: over the cap"] += 1
                continue
            lvl = art_level(f["artifact"]) if f["artifact"] is not None else None
            if f["artifact"] is not None and lvl is None:
                count["artifact not owned: template's played"] += 1
            out.append({**f, "artifact": f["artifact"] if lvl is not None else None, "level": lvl, "source": source})
            count[source] += 1
    return out, count


def skip_reasons(skipped):
    """Counter of the reasons of `Candidates.skipped` with the numbers folded to N, so equal reasons count together."""
    import re
    return Counter(re.sub(r"\d+", "N", why) for _, why in skipped)


def played_artifact(fs, template):
    """-> (the artifact most formations play, how many play it): a formation with no artifact counts as `template`'s
    (the account's own), and a tie goes to the lowest id. (template, 0) when no formation plays one."""
    count = Counter(a for a in (f["artifact"] if f["artifact"] is not None else template for f in fs) if a is not None)
    if not count:
        return template, 0
    best = min(count, key=lambda a: (-count[a], a))
    return best, count[best]


def rank_levers(data, roster, rules, ctx, jobs, camps, tids, hero_levers=False, include_saving=False):
    """The levers of one blocker: -> (levers, skipped [(spec, why)], {kind: count}). Only levers the account can buy
    now, unless `include_saving` (then a lever that needs saving is offered too). The blocker's played artifact is
    `ctx.played_artifact`; one the account lacks gives no artifact lever and is counted in `skipped`."""
    from tools import levers as lv
    cand = lv.candidates(data, roster, rules, ctx, jobs, camps, buyable_only=not include_saving)
    if hero_levers:
        more = lv.hero_candidates(data, roster, rules, ctx, tids)
        cand.levers, cand.skipped = cand.levers + more.levers, cand.skipped + more.skipped
    art = ctx.played_artifact
    if art is not None and not (ctx.fairies and art in ctx.fairies and art in rules.fairy_info):
        cand.skipped.append(("artifact:played=+1", "the account has no such artifact"))
    return cand.levers, cand.skipped, Counter(x.kind for x in cand.levers)


def parse_levers(specs):
    """The Levers of `rank --lever SPEC ...` in the order given, each canonical text once (a repeated spec is played
    once) and without `none` (every run plays it). Raises LeverError for a spec that does not parse."""
    from tools import levers as lv
    by_text = {lv.text(x): x for x in map(lv.parse, specs)}
    return [x for t, x in by_text.items() if t != "none"]


def resolve_played(levers, ids):
    """[(lever, [the given specs it stands for])] with `artifact:played=+N` replaced by one `artifact:ID=+N` for each of
    `ids`, the artifacts the blockers' formations play. `played` is another artifact on another blocker, so as one lever
    it would sum upgrades that are bought apart; an ID is valued and priced alone. With no `ids` it stays as given."""
    from dataclasses import replace
    from tools import levers as lv
    out = {}
    for x in levers:
        each = [replace(x, target=i) for i in ids] if x.kind == "artifact" and x.target == "played" else []
        for y in each or [x]:
            out.setdefault(lv.text(y), (y, []))[1].append(lv.text(x))
    return list(out.values())


def explicit_levers(levers, data, roster, rules, ctx, fielded):
    """The given `levers` of one blocker, in the shape of `rank_levers`. A lever is played when its gate is open and
    `fielded(lever)`, the indexes of the formations it is played on, is not empty; any other goes to `skipped` with the
    reason. What the balances do not cover is played too: the caller asked for it, and the result says "needs saving"."""
    from tools import levers as lv
    out, skipped = [], []
    for x in levers:
        try:
            res = lv.apply(data, roster, x, rules, ctx)[2]
        except lv.LeverError as e:
            skipped.append((lv.text(x), str(e)))
            continue
        why = "not fielded" if not fielded(x) else res.note or (res.gate if res.gate != "open" else "")
        if why:
            skipped.append((lv.text(x), why))
        else:
            out.append(x)
    return out, skipped, Counter(x.kind for x in out)


WINNERS = 3  # formations of a flipped pair that are listed and played on the held-out seeds
NO_LEVER_PLAYED = {"stale": "no lever is played: the saved verdicts are too stale to rank against",
                   "undecided": "no lever is played: the stale rule is undecided",
                   "unplayed": "not established: not stored"}  # `--show` with no pair of today's inputs


def pair_row(got, status, i, text_, show=False):
    """(the row, None) of the pair (blocker `i`, lever `text_`) of one line of `rank_flow`'s result, or (None, why there
    is none). `got` is the line's entry; it is read only when `status` is "ok"."""
    if status != "ok":
        return None, NO_LEVER_PLAYED[status] + (": a baseline is not stored" if show and status == "undecided" else "")
    base, blockers = got["res"]["baseline"][i], got["res"]["blockers"]

    def unknown(t):
        return "host errors" if (base["stage"], t) in got["errored"] else "not stored" if show else "not played"
    if i < len(blockers) and text_ in blockers[i]["tested"]:
        row = blockers[i]["tested"][text_]
        return row, None if row is not None else "not established: " + unknown(text_)
    if base["none"] is None:
        return None, "not established: the baseline: " + unknown("none")
    if base["winnable"]:
        return None, "the blocker is winnable today, with no upgrade"
    return None, "not tested: no flip of the blocker before it is established"


def lever_pairs(line_info, inp, status, lines, min_wins, show=False):
    """The `pairs` of `rank-levers.json`: one entry for every (blocker, given lever), played or not (the fields are in
    docs/sim/optimizer.md, "Explicit levers"). `status` and `lines` are `rank_flow`'s. Plays nothing."""
    from tools import levers as lv
    out = []
    for n, ln in enumerate(x for x in line_info if x["stages"]):
        for i, s in enumerate(ln["stages"]):
            fs = inp.formations_of(s)[0]
            skipped = dict(inp.levers_of(s, fs)[1])
            for x, asked in inp.levers:
                t = lv.text(x)
                row, why = (None, skipped[t]) if t in skipped else \
                    pair_row(lines[n] if status == "ok" else None, status, i, t, show)
                wins = row["wins"] if row else None
                best = sorted((j for j, w in enumerate(wins or []) if sum(w) >= min_wins), key=lambda j: -sum(wins[j]))
                out.append({"kind": ln["kind"], "stage": s, "shown": inp.srows[s][3], "prize": ln["prizes"][i],
                            "lever": t, "asked": asked, "artifact": x.target if x.kind == "artifact" else None,
                            **inp.facts(s, x, fs), "played": row is not None, "reason": why,
                            "formations": len(fs), "fielded": inp.fielding(s, x, fs), "wins": wins,
                            "winners": [{"formation": j, "wins": sum(wins[j]), **fs[j],
                                         **(inp.own if fs[j]["artifact"] is None else {})} for j in best[:WINNERS]]})
    return out


def play_held_out(pairs, seeds, line_of, held_job, ranker, runner_for):
    """Play each winner of `pairs` on the held-out `seeds`, under its lever and under `none`, and set its `held_out`:
    {"seeds", "lever", "none"}, each side {"wins", "n", "low"} (`low`: the lower end of `winprob.estimate`) or None when
    it is not established (host errors, or not played). `held_job(stage, text, formation index, seeds)` -> Job. A line's
    battles are one batch, each key once: a team that wins under two levers plays its `none` battles once."""
    from tools.winprob import estimate
    todo, by_line = [], {}
    for p in pairs:
        for w in p["winners"]:
            js = {side: held_job(p["stage"], t, w["formation"], seeds) for side, t in (("lever", p["lever"]),
                                                                                      ("none", "none"))}
            by_line.setdefault(line_of[p["stage"]], {}).update({j.key: j for j in js.values()})
            todo.append((w, js))
    rows = {}
    for k, js in by_line.items():
        rows.update(zip(js, ranker.fetch(list(js.values()), runner_for(k))))

    def side(row):
        if row is None:
            return None
        e = estimate(row["wins"][0])
        return {"wins": e["wins"], "n": e["n"], "low": e["low"]}
    for w, js in todo:
        w["held_out"] = {"seeds": list(seeds), **{name: side(rows[j.key]) for name, j in js.items()}}


def held_out_line(pairs, n):
    """What `--held-out N` prints: counts only."""
    ws = [w["held_out"] for p in pairs for w in p["winners"]]
    done = sum(h["lever"] is not None and h["none"] is not None for h in ws)
    return (f"held-out: {len(ws)} winners of {sum(bool(p['winners']) for p in pairs)} flipped pairs on {n} fresh seeds, "
            f"under the lever and under `none`; established {done} of {len(ws)}")


def lever_lines(line_info, inp, verbose=False, plan=False):
    """One line per `--lever` that is not played on a blocker, with the reason; with `plan` also one per lever that is,
    with the formations it is played on. Lines and blockers are numbered as `rank_lines` numbers them. A hero lever is
    not named unless `verbose`."""
    from tools import levers as lv
    out = []
    for k, ln in enumerate((x for x in line_info if x["stages"]), 1):
        for i, s in enumerate(ln["stages"], 1):
            fs = inp.formations_of(s)[0]
            levers, skipped, _ = inp.levers_of(s, fs)
            rows = [(t, f"not played: {why}") for t, why in skipped]
            if plan:
                rows = [(lv.text(x), f"played on {len(inp.fielding(s, x, fs))} of {len(fs)} formations")
                        for x in levers] + rows
            for t, what in rows:
                name = "a hero lever (--verbose names it)" if t.startswith("hero:") and not verbose else t
                out.append(f"line {k}, blocker {i}: {name}: {what}")
    return out


def rank_plan(blockers, formations_of, levers_of, seeds=SEEDS, baseline=False, artifact_of=None, fielding=None):
    """The size of a `rank` run. `blockers` [(line kind, [blocker Stage IDs])] one entry per line in progress;
    `formations_of(stage)` -> (formations, Counter) and `levers_of(stage, formations)` -> (levers, skipped
    [(spec, why)], {kind: levers of that kind}). -> dict: "lines", "lines_without_blocker", "blockers" [{"kind",
    "formations", "levers"}], "sources" and "dropped" Counters, "skipped" Counter, "levers_by_kind", "seeds" and
    "bound". The bound is the most battles: per blocker, `none` and every lever once on every formation and seed
    (a lever is played on a later blocker only after it flips the one before, so a run plays fewer). "batches" are the
    formation tasks of each `fetch` call: the baselines (one call per line, all its blockers), then each blocker's
    levers times its
    formations (see `time_text`). With `baseline`
    only `none` is played on every blocker: no lever is looked up and the bound is formations times seeds. With
    `artifact_of(formations)` -> (artifact, how many formations play it) each blocker also says that. With
    `fielding(stage, lever, formations)` -> the indexes a lever is played on, only those count."""
    out = {"lines": len(blockers), "lines_without_blocker": sum(not b for _, b in blockers), "blockers": [],
           "sources": Counter(), "dropped": Counter(), "skipped": Counter(), "levers_by_kind": Counter(), "seeds": seeds,
           "bound": 0, "baseline": baseline, "batches": []}
    base, lever_batches = [], []  # a run fetches every line's baseline first, then each blocker's levers
    for kind, stages in blockers:
        line_tasks = 0
        for s in stages:
            fs, count = formations_of(s)
            levers, skipped, by_kind = ([], [], Counter()) if baseline else levers_of(s, fs)
            for k, v in count.items():
                (out["sources"] if k in SOURCES else out["dropped"])[k] += v
            out["skipped"].update(skip_reasons(skipped))
            out["levers_by_kind"].update(by_kind)
            out["blockers"].append({"kind": kind, "formations": len(fs), "levers": len(levers),
                                    "artifact": artifact_of(fs)[1] if artifact_of else None})
            tasks = sum(len(fielding(s, x, fs)) for x in levers) if fielding else len(levers) * len(fs)
            out["bound"] += (len(fs) + tasks) * seeds
            line_tasks += len(fs)
            lever_batches.append(tasks)
        base.append(line_tasks)  # one `fetch` call plays the baselines of the whole line
    out["batches"] = [x for x in base + lever_batches if x]
    return out


def rounds_seconds(batches, seeds, workers, rate):
    """Seconds of a run: a batch of `t` formation tasks (one `fetch` call; a task plays its formation on every seed, one
    after the other) takes ceil(t / workers) rounds of `seeds` battles at `rate` worker-seconds a battle, and the
    batches run one after the other. 0 for no battle."""
    import math
    return sum(math.ceil(t / max(1, workers)) * seeds * rate for t in batches if t > 0)


def time_text(batches, seeds, source, workers, rate, host):
    """The line that says what a run would take, and on what basis. Only a rate measured on this machine gives a time;
    the built-in reference rate does not (it is a guess for a first plan), so the line then says why there is none.
    `batches`: the formation tasks of each `fetch` call; the time is the sum over batches of ceil(tasks / workers) x
    seeds x rate, so a batch smaller than the pool leaves workers idle and the line says how many batches it adds."""
    from tools import run_cost
    basis = f"rates: {source}, machine {host}"
    if source != run_cost.SOURCE_MEASURED:
        return f"time: none (no rate measured on this machine; {basis})"
    sec = rounds_seconds(batches, seeds, workers, rate)
    n = sum(t > 0 for t in batches)
    return (f"time at most {run_cost._dur(sec)} on {workers} workers at {rate:.2f} worker-seconds a battle: {n} "
            f"{'batch' if n == 1 else 'batches'} of formation tasks, each ceil(tasks / workers) rounds of "
            f"{seeds} seeds ({basis})")


def rank_plan_lines(plan, time_line):
    lv_ = ", ".join(f"{k} {n}" for k, n in sorted(plan["levers_by_kind"].items())) or "none"
    src = ", ".join(f"{s} {plan['sources'][s]}" for s in SOURCES)
    drop = ", ".join(f"{k[9:]} {n}" for k, n in sorted(plan["dropped"].items()) if k.startswith("dropped")) or "none"
    other = ", ".join(f"{k} {n}" for k, n in sorted(plan["dropped"].items()) if not k.startswith("dropped"))
    sk = "; ".join(f"{k} {n}" for k, n in sorted(plan["skipped"].items())) or "none"
    nb = len(plan["blockers"])
    left = Counter()
    for k, n in plan["skipped"].items():
        why = "saving" if k.startswith("needs saving") else "unresolved" if k.startswith("cost not resolved") else "x"
        left[why] += n
    if plan.get("baseline"):
        return [f"lines {plan['lines']}, of them with no blocker within the horizon {plan['lines_without_blocker']}; "
                f"blockers to rank {nb}",
                f"formations: {sum(b['formations'] for b in plan['blockers'])} over {nb} blockers by source: {src}; "
                f"dropped: {drop}" + (f"; {other}" if other else ""),
                f"baseline only (`none` on every blocker, no lever): seeds {plan['seeds']}; most battles {plan['bound']:,} "
                f"(every formation on every seed)" if nb else "nothing to rank: no line has a blocker within the horizon",
                time_line]
    explicit = plan.get("explicit")
    which = ("given with --lever, in place of the default candidates" if explicit else
             "open, single steps of the line's own classes and camps; "
             + ("hero levers: the formations' heroes' single steps that are open and buyable now"
                if plan.get("hero_levers") else "hero levers not included"))
    out = [f"lines {plan['lines']}, of them with no blocker within the horizon {plan['lines_without_blocker']}; "
           f"blockers to rank {nb}",
           f"formations: {sum(b['formations'] for b in plan['blockers'])} over {nb} blockers by source: {src}; "
           f"dropped: {drop}" + (f"; {other}" if other else ""),
           f"levers ({which}): {sum(b['levers'] for b in plan['blockers'])} over {nb} blockers by kind: {lv_}",
           f"candidates skipped by reason: {sk}",
           "a pet or artifact lever is played only on the formations that field it; a lever that needs saving is "
           "played too"
           if explicit else
           f"levers left out as needing saving: {left['saving']}; with a cost not resolved: {left['unresolved']}"
           if not plan.get("include_saving") else "levers that need saving are included (--include-saving)"]
    out += [f"blocker {i}: " + (f"artifact lever on the artifact {b['artifact']} of {b['formations']} formations play"
                                if b["artifact"] else "no formation plays an artifact: no artifact lever")
            for i, b in enumerate(plan["blockers"], 1) if b.get("artifact") is not None]
    out += [f"seeds {plan['seeds']}; most battles {plan['bound']:,} (per blocker: `none` and each lever, on every "
           f"formation{' it is played on' if explicit else ''} and seed)" if nb else
           "nothing to rank: no line has a blocker within the horizon", time_line]
    return out


# ---- step 7: evaluation and `rank` ----------------------------------------------------------------------------------

RANK_VERSION = 2
ULTS = "backstage"  # how a stage battle is driven (tools.lineup default for --stage)
STALE_LINE = ("none wins {n} of {m} blockers (half or more): the saved verdicts are too stale to rank against; the next "
              "step is a fresh search of these stages, not a lever ranking")


UNDECIDED_LINE = ("the stale rule is undecided: {u} of {m} baselines are not established (not played, or host "
                  "errors) and {n} won; if they won, the no-upgrade baseline would win half or more. "
                  "No lever is played; rerun to play them")


SHOW_HINT = ("`--show` reads only the pairs of a run with the same options: pass the same --blockers (and --horizon, "
             "--seeds) as the run whose results you want")


def stale_verdict(won, unknown, total):
    """"stale" when `none` wins half or more of the blockers; "undecided" when it does not yet but the baselines not
    established (errored or not played) could bring it to half; else "ok". An unestablished baseline is never counted as
    won for the first, only as possible for the second."""
    if won * 2 >= total:
        return "stale"
    return "undecided" if (won + unknown) * 2 >= total else "ok"


def canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=list)


def sha(b):
    import hashlib
    return hashlib.sha256(b if isinstance(b, bytes) else b.encode()).hexdigest()


def rank_stamp(today, seeds, engine, code):
    """What every result of a run shares and that changes an outcome: the engine and code digests, the pack, the account
    (uid, state) and the seeds. The login time is not in it: a newer login with the same played data (the BtData, the
    roster and the state) must reuse the stored pairs; what the login changed is in the hashes of the pair's own key.
    A stored result is reused only when all of it, and the pair's own key parts, are equal."""
    return {"v": RANK_VERSION, "engine": engine, "code": code, "pack": today["pack_hash"], "uid": today["uid"],
            "state": today["state"], "seeds": list(seeds), "ults": ULTS}


def pair_key(stamp, stage, buff, lever, tasks, data_sha, roster_sha, template=""):
    """The key of one (blocker, lever) pair: the stamp, the stage, the played buff, the lever text, the battles (the
    formation list: heroes, squares, artifact and its level, for every seed), the hash of the BtData and heroes the
    lever produced (so a change of the lever code re-plays too) and the hash of the canonical team template the worker
    plays them with (the hero slots, pet squares and subordinates: another template is another battle)."""
    return sha(canon({"stamp": stamp, "stage": stage, "buff": list(buff), "lever": lever, "tasks": tasks,
                      "data": data_sha, "roster": roster_sha, "template": template}))[:24]


class Job:
    """One pair to play: `block` is what a worker plays ({"data", "roster", "tasks"}), `formations` how many teams."""

    def __init__(self, stage, lever, key, block, formations, seeds, info=None):
        self.stage, self.lever, self.key, self.block = stage, lever, key, block
        self.formations, self.seeds, self.info = formations, list(seeds), info or {}


class RankStore:
    """One file per pair, `rank-<key>.json`, under the frontier folder of the work folder (never the repository)."""

    def __init__(self, folder):
        self.dir = Path(folder)

    def path(self, key):
        return self.dir / f"rank-{key}.json"

    def get(self, key):
        try:
            with open(self.path(key), encoding="utf-8") as f:
                row = json.load(f)
        except (OSError, ValueError):
            return None
        ok = isinstance(row, dict) and row.get("v") == RANK_VERSION and row.get("key") == key
        # a row with host errors is never used (version 1 stored them, counted as losses)
        return row if ok and isinstance(row.get("wins"), list) and not row.get("errors") else None

    def put(self, key, row):
        from gamelab.paths import ensure_outside_repo
        path = ensure_outside_repo(self.path(key))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(row, f, sort_keys=True)
            f.write("\n")
        tmp.replace(path)  # whole or absent: an interrupted run never leaves half a pair


def build_row(job, results):
    """The stored row of a played pair: the wins and the enemy HP share left per formation and seed (so a threshold can
    change without replaying), the host errors (each also a loss) and the battles. `results` is formation-major."""
    s = len(job.seeds)
    chunks = [results[i * s:(i + 1) * s] for i in range(job.formations)]
    return {"v": RANK_VERSION, "key": job.key, "lever": job.lever, "seeds": job.seeds,
            "wins": [[int(r["win"]) for r in c] for c in chunks], "share": [[r["share"] for r in c] for c in chunks],
            "errors": sum(bool(r["err"]) for r in results), "battles": len(results)}


def flips(row, min_wins=1):
    """A team that won at least `min_wins` seeds. None for a pair not played."""
    return None if row is None else any(sum(w) >= min_wins for w in row["wins"])


def flips_on_all(row):
    """A team that won on every seed of the row."""
    return None if row is None else any(w and all(w) for w in row["wins"])


def with_baseline(none, row, fielded):
    """The full row of a lever played only on the formations `fielded` (indexes; None: on all of them): the other
    formations keep the results of the baseline row `none`, since the lever changes no battle of theirs."""
    if row is None or fielded is None:
        return row
    out = {**row, "wins": list(none["wins"]), "share": list(none["share"])}
    for i, wins, share in zip(fielded, row["wins"], row["share"]):
        out["wins"][i], out["share"][i] = wins, share
    return out


def closest(row):
    """The lowest enemy HP share left over the pair's battles, or None."""
    if row is None:
        return None
    s = [x for c in row["share"] for x in c if x is not None]
    return min(s) if s else None


class PoolBroken(Exception):
    """A runner's signal that its process pool broke (a worker process died): it yielded every pair that had finished,
    and the pairs it did not yield were never played."""


class Ranker:
    """Plays the pairs not yet stored, in one batch, and keeps what was played. `fetch(jobs)` returns the rows aligned with
    the jobs (None for a pair not played, and for a pair with a host error). `runner(blocks)` yields (index, results) as
    blocks finish; with no runner nothing is played (`--show`). A pair with any errored battle is not stored and not
    used: its battles count as played, it is recorded in `errored` and it is not played again in the same run (a rerun
    plays it again). If the runner raises `PoolBroken`, the pairs it had yielded stay stored, the others are not played
    (None, not an error and not counted as played), `broken` is set, and nothing more is given to a runner."""

    def __init__(self, store, runner=None):
        self.store, self.runner = store, runner
        self.broken = False
        self.played = self.reused = 0
        self.seconds = 0.0
        self.seen = {}  # key -> (battles, host errors) of every row handed out (rows with errors are never handed out)
        self.errored = {}  # key -> (errors, battles) of every pair played with a host error
        self.missing = {}  # key -> Job of every pair asked for with no runner (`--show`) that is not stored

    def fetch(self, jobs, runner=None):
        import time
        runner = runner or self.runner
        out, todo = {}, []
        for j in jobs:
            row = self.store.get(j.key)
            if row is not None:
                out[j.key] = row
                if j.key not in self.seen:  # a pair fetched twice in a run counts once
                    self.reused += row["battles"]
            elif runner is None or j.key in self.errored or self.broken:
                out[j.key] = None
                if runner is None:
                    self.missing[j.key] = j
            else:
                todo.append(j)
        if todo:
            t0 = time.perf_counter()
            try:
                for i, results in runner([j.block for j in todo]):
                    row = build_row(todo[i], results)
                    self.played += row["battles"]
                    if row["errors"]:
                        self.errored[row["key"]] = (row["errors"], row["battles"])
                        out[todo[i].key] = None
                        continue
                    self.store.put(todo[i].key, row)  # at once: an interrupted run resumes after the finished pairs
                    out[todo[i].key] = row
            except PoolBroken:
                self.broken = True
            for j in todo:
                out.setdefault(j.key, None)  # a pair the broken pool never finished: not played
            self.seconds += time.perf_counter() - t0
        for r in out.values():
            if r is not None:
                self.seen[r["key"]] = (r["battles"], r["errors"])
        return [out[j.key] for j in jobs]  # aligned with `jobs`

    def host_errors(self):
        """The errored battles of the pairs not used."""
        return sum(e for e, _ in self.errored.values())


def evaluate_line(stages, levers_for, fetch, prizes, min_wins=1):
    """Walk a line's blockers in order. `none` goes first at each: if it wins, the blocker is winnable today and counts
    as won for every lever. A lever is tested at a blocker only after it flipped the one before it (and none won that
    one not). `levers_for(stage)` -> lever texts; `fetch(stage, texts)` -> {text: row or None (not played)};
    `prizes[i]` the run of won stages right after blocker i. -> {"blockers": [{"none", "winnable", "tested", "flipped"}
    ...] (a line ends at the first blocker no lever flips), "cleared": {text: [blocker numbers it clears in a row]},
    "advance": {text: stages}} with "none" in both, and "baseline": [{"stage", "none", "winnable"}] for every stage of
    the line, also those after the point where the line ends (their `none` rows come from the store; None when not
    played or errored)."""
    entries, alive = [], None
    for stage in stages:
        none = fetch(stage, ["none"])["none"]
        e = {"stage": stage, "none": none, "winnable": bool(flips(none, min_wins)), "tested": {}, "flipped": set()}
        entries.append(e)
        if none is None or e["winnable"]:
            if none is None:
                break
            continue
        texts = [t for t in levers_for(stage) if t != "none" and (alive is None or t in alive)]
        e["tested"] = fetch(stage, texts) if texts else {}
        e["flipped"] = {t for t, r in e["tested"].items() if flips(r, min_wins)}
        alive = e["flipped"]
        if not alive:
            break
    base = [{"stage": e["stage"], "none": e["none"], "winnable": e["winnable"]} for e in entries]
    for stage in stages[len(entries):]:
        none = fetch(stage, ["none"])["none"]
        base.append({"stage": stage, "none": none, "winnable": bool(flips(none, min_wins))})
    names = {"none"} | {t for e in entries for t in e["tested"]}
    cleared, advance = {}, {}
    for t in sorted(names):
        run = []
        for i, e in enumerate(entries):
            if e["winnable"] or t in e["flipped"]:
                run.append(i)
            else:
                break
        cleared[t] = run
        advance[t] = sum(1 + (prizes[i] if i < len(prizes) else 0) for i in run)
    return {"blockers": entries, "cleared": cleared, "advance": advance, "baseline": base}


def lever_label(text, heroes, verbose=False):
    """A hero lever is named `hero #k` (k in the order met) unless `verbose`, which names the hero ids."""
    if not text.startswith("hero:") or verbose:
        return text
    return f"hero #{heroes.setdefault(text, len(heroes) + 1)}"


def afford_text(afford):
    return {True: "buyable now", False: "needs saving", None: "cost not resolved"}[afford]


def result_rows(res, info, min_wins, verbose=False, with_closeness=False):
    """The sorted rows of one line: [(label, cleared count, on all seeds, advance, afford rank, text, closest)] best
    first (stages advanced, then flips, then affordability, then the spec). Each lever of a blocker is listed once."""
    heroes, out = {}, []
    n = len(res["blockers"])
    for t, run in res["cleared"].items():
        if t == "none":
            continue
        every = 0
        for i in run:
            e = res["blockers"][i]
            every += bool(flips_on_all(e["none"] if e["winnable"] else e["tested"].get(t)))
        stuck = next((e for i, e in enumerate(res["blockers"]) if i not in run and t in e["tested"]), None)
        a = info.get(t, {}).get("afford")
        unsure = stuck is not None and stuck["tested"][t] is None  # stuck on a pair not played or with host errors
        out.append({"text": t, "label": lever_label(t, heroes, verbose), "flips": len(run), "all": every, "of": n,
                    "unsure": unsure,
                    "advance": res["advance"][t], "afford": a, "rank": {True: 0, None: 1, False: 2}[a],
                    "closest": closest(stuck["tested"][t]) if stuck and with_closeness else None})
    out.sort(key=lambda r: (-r["advance"], -r["flips"], r["rank"], r["text"]))
    return out


def not_established(stage, errored):
    return "host errors" if (stage, "none") in errored else "not played"


def rank_lines(lines, min_wins, seeds, verbose=False, with_closeness=False):
    """The printed table. `lines` [{"kind", "res", "info"}] (and "errored": {(stage, text)} of the pairs that had host
    errors). No stage id appears; flips are 'at least'. A pair with no row (not played, or host errors) is never read
    as a loss: a baseline without one ends the line, and a lever stuck on one is "not established"."""
    out = []
    for k, ln in enumerate(lines, 1):
        res, errored = ln["res"], ln.get("errored", set())
        n = len(res["blockers"])
        base = res.get("baseline") or res["blockers"]
        out.append(f"line {k} ({ln['kind']}): blockers ranked {n}")
        out.append(f"  none (today's account, no upgrade): winnable today {sum(bool(b['winnable']) for b in base)} of "
                   f"{len(base)} blockers; line advances +{res['advance']['none']} stages")
        for i, e in enumerate(res["blockers"], 1):
            if e["none"] is None:
                out.append(f"  baseline of blocker {i} not established: {not_established(e['stage'], errored)}")
        rows = result_rows(res, ln["info"], min_wins, verbose, with_closeness)
        hit = [r for r in rows if r["flips"]]
        for r in hit:
            extra = f"; enemy HP left in the closest battle {r['closest'] * 100:.0f}%" if r["closest"] is not None else ""
            out.append(f"  {r['label']}: flips at least {r['flips']} of {n} blockers ({r['all']} also hold on all "
                       f"{seeds} seeds); line advances +{r['advance']} stages; {afford_text(r['afford'])}{extra}")
        unsure = [r for r in rows if r["unsure"]]
        miss = [r for r in rows if not r["flips"] and not r["unsure"]]
        if miss:
            out.append(f"  levers tested that flip no blocker: {len(miss)}")
            if verbose:
                out += [f"    {r['label']}" for r in miss]
        if unsure:
            out.append(f"  not established (not played, or host errors): {len(unsure)}")
            if verbose:
                out += [f"    {r['label']}" for r in unsure]
        unplayed = sum(r is None and (e["stage"], t) not in errored
                       for e in res["blockers"] for t, r in [("none", e["none"]), *e["tested"].items()])
        if unplayed:
            out.append(f"  not played yet: {unplayed} pairs")
    return out


def baseline_lines(lines, min_wins):
    """What `rank --baseline` prints: for each line the winnable count over all its ranked blockers, the advance of the
    leading run, and each baseline not established. `lines` [{"kind", "stages", "prizes", "none" rows, "errored"}]."""
    out = []
    for k, ln in enumerate(lines, 1):
        won = [bool(flips(r, min_wins)) for r in ln["none"]]
        adv = 0
        for i, w in enumerate(won):
            if not w:
                break
            adv += 1 + (ln["prizes"][i] if i < len(ln["prizes"]) else 0)
        out.append(f"line {k} ({ln['kind']}): baseline: winnable today {sum(won)} of {len(won)} blockers; "
                   f"line advances +{adv} stages")
        out += [f"  baseline of blocker {i} not established: {not_established(st, ln['errored'])}"
                for i, (st, r) in enumerate(zip(ln["stages"], ln["none"]), 1) if r is None]
    return out


# ---- the worker: one lever's data and heroes swapped into the lineup worker -----------------------------------------

def _init_rank(*args):
    """The pool's initializer: `lineup._init_worker` (no log: nothing reaches the history spool) and the output tap."""
    from tools import lineup
    lineup._init_worker(*args)
    lineup._W["host"] = _Tap(lineup._W["host"])


def play_block(block):
    """Play a block's battles with its BtData and heroes in place of the worker's own, then put them back. Each result
    is {"win", "err", "share"}: a host error (or any error before the battle) is a loss and `err`."""
    from tools import lineup
    W = lineup._W
    keep = W["data"], W["roster"]
    W["data"], W["roster"] = type(keep[0]).FromString(block["data"]), block["roster"]
    out = []
    try:
        for task in block["tasks"]:
            host = W["host"]
            try:
                res = lineup._play(task)[3]
            except Exception:  # a wrong square count and the like: not a battle, counted as a host error
                res = None
            share = None
            if res is not None and isinstance(host, _Tap):
                d = detail(host.last)
                share = d["share"] if d else None
            out.append({"win": res == 1, "err": res is None, "share": share})
    finally:
        W["data"], W["roster"] = keep
    return out


def pool_runner(ex, progress=None):
    """The runner of `Ranker.fetch` on a process pool. A block is one pair; its tasks are formation-major with
    `block["seeds"]` tasks to a formation, and each formation is one pool task, so a pair with many formations uses
    every worker. A pair is yielded, as (index, results in formation-major order), only when all its formations are in,
    whatever order they finish in. A task that raises (a lost worker) makes its pair errored: every battle of that
    formation is a host error. A worker that dies breaks the whole pool (`BrokenProcessPool`): the pairs already
    complete are yielded, the rest are dropped (never played, not host errors), nothing more is submitted and
    `PoolBroken` is raised after the last yield. `progress` (a run_cost.Progress) ticks the battles of each finished
    task."""
    from concurrent.futures import as_completed
    from concurrent.futures.process import BrokenProcessPool

    def run(blocks):
        futures, parts, sizes = {}, {}, {}
        if progress is not None:
            progress.phase("rank", sum(len(b["tasks"]) for b in blocks))
        broken = False
        for i, b in enumerate(blocks):
            n = max(1, b["seeds"])
            chunks = [b["tasks"][j:j + n] for j in range(0, len(b["tasks"]), n)]
            parts[i] = [None] * len(chunks)
            for f, c in enumerate(chunks):
                sizes[i, f] = len(c)
                if broken:
                    continue
                try:
                    futures[ex.submit(play_block, {**b, "tasks": c})] = (i, f)
                except BrokenProcessPool:  # a worker died while the tasks were still being handed out
                    broken = True
        for fut in as_completed(futures):
            i, f = futures[fut]
            try:
                res = fut.result()
            except BrokenProcessPool:
                broken = True  # this task and every unfinished one: never played, not host errors
                continue
            except Exception:
                res = [{"win": False, "err": True, "share": None} for _ in range(sizes[i, f])]
            parts[i][f] = res
            if progress is not None:
                progress.tick(len(res))
            if i in parts and all(x is not None for x in parts[i]):
                yield i, [r for x in parts.pop(i) for r in x]
        if broken:
            raise PoolBroken()
    return run


def make_tasks(stage, group, rule, formations, seeds, art_of=lambda f: None):
    """The `lineup._play` tasks of one pair, formation-major then seed: (stage, group, rule, heroes, seed, artifact or
    None, squares or None). `art_of(formation)` -> (artifact id, level) or None (the template's)."""
    return [[stage, group, rule, list(f["order"]), seed, art_of(f), list(f["slots"]) if f["slots"] is not None else None]
            for f in formations for seed in seeds]


def make_job(stamp, stage, buff, lever, res_data, res_roster, formations, group, rule, seeds, artifact=None, info=None,
             ser=lambda m: m.SerializeToString(deterministic=True), template=""):
    """The Job of one pair from the applied lever: `res_data`, `res_roster` ({tid: Hero}) and `artifact` ({tid: level}
    the lever changed); `template` the hash of the line's team template (part of the key)."""
    artifact = artifact or {}
    tasks = make_tasks(stage, group, rule, formations, seeds,
                       lambda f: None if f["artifact"] is None else
                       (f["artifact"], artifact.get(f["artifact"], f["level"])))
    heroes = sorted({t for f in formations for t in f["order"]})
    data, roster = ser(res_data), {t: ser(res_roster[t]) for t in heroes}
    key = pair_key(stamp, stage, buff, lever, tasks, sha(data), sha(canon({str(t): sha(b) for t, b in roster.items()})),
                   template)
    block = {"data": data, "roster": roster, "tasks": tasks, "seeds": len(seeds)}
    return Job(stage, lever, key, block, len(formations), seeds, info)


def rank_flow(line_info, texts_for, job_of, ranker, runner_for, min_wins, show=False, baseline=False):
    """The baseline of every blocker of every line (`none`), the stop check, then each line's levers. `job_of(stage,
    text)` -> Job, `texts_for(stage)` -> lever texts, `runner_for(k)` the runner of line k (None: play nothing).
    -> (status, none wins, blockers, [{"kind", "info", "res", "errored"}]); status is "empty" (no blocker), "unplayed"
    (`show` and no stored pair), "baseline" (`baseline`: only `none` was played or read; the lines are {"kind", "stages",
    "prizes", "none", "errored"}), "stale" (`none` wins half or more of the blockers: no lever is played), "undecided"
    (`stale_verdict`: baselines not established could make it stale; no lever is played; its one "line" is
    {"unknown": how many}) or "ok".
    `errored` is the set of (stage, lever text) whose pair had host errors (its row is None, never a loss)."""
    total = won = 0
    errs, nones = {}, {}
    for k, ln in enumerate(line_info):
        errs[k] = set()
        if ln["stages"]:
            js = [job_of(s, "none") for s in ln["stages"]]
            rows = ranker.fetch(js, runner_for(k))
            nones[k] = rows
            errs[k] |= {(s, "none") for s, j in zip(ln["stages"], js) if j.key in ranker.errored}
            total += len(ln["stages"])
            won += sum(bool(flips(r, min_wins)) for r in rows)
    if not total:
        return "empty", 0, 0, []
    if show and not ranker.seen:
        return "unplayed", 0, total, []
    if baseline:
        return "baseline", won, total, [{"kind": ln["kind"], "stages": ln["stages"], "prizes": ln["prizes"],
                                         "none": nones[k], "errored": errs[k]}
                                        for k, ln in enumerate(line_info) if ln["stages"]]
    unknown = sum(r is None for rows in nones.values() for r in rows)
    verdict = stale_verdict(won, unknown, total)
    if verdict != "ok":  # "undecided" carries the baselines not established as its one "line"
        return verdict, won, total, [{"unknown": unknown}] if verdict == "undecided" else []
    lines = []
    for k, ln in enumerate(line_info):
        if not ln["stages"]:
            continue
        info = {}
        base = dict(zip(ln["stages"], nones[k]))

        def fetch(stage, texts, k=k, info=info, base=base):
            js = [job_of(stage, t) for t in texts]
            for j in js:
                info.setdefault(j.lever, j.info)
            rows = ranker.fetch(js, runner_for(k))
            errs[k] |= {(stage, t) for t, j in zip(texts, js) if j.key in ranker.errored}
            return {t: with_baseline(base[stage], r, j.info.get("fielded")) for t, r, j in zip(texts, rows, js)}
        lines.append({"kind": ln["kind"], "info": info, "errored": errs[k],
                      "res": evaluate_line(ln["stages"], texts_for, fetch, ln["prizes"], min_wins)})
    return "ok", won, total, lines


BROKEN_LINE = ("the process pool broke (a worker process died): pairs that had finished are stored, the others "
               "were not played and nothing more was submitted; a rerun resumes after the stored pairs")


def run_summary(ranker, show):
    return [f"pool time {ranker.seconds:.1f} s; battles actually played {ranker.played:,}, "
            f"reused from stored pairs {ranker.reused:,}",
            f"host errors: {ranker.host_errors()} battles in {len(ranker.errored)} pairs; those pairs are not stored and "
            f"not used; a rerun plays them again" + ("; nothing was played (--show)" if show else "")] + (
        [BROKEN_LINE] if ranker.broken else [])


def blocker_id_lines(line_info, srows):
    """What `rank --plan --verbose` adds: for each blocker its line number, how many stages it is from the player's
    position (0 = the next stage), its config Stage ID (what `cheapest --stage` takes) and the stage number the client
    displays (`Stage.DisplayName`)."""
    out = []
    for ln in line_info:
        for s in ln["stages"]:
            shown = srows[s][3] if s in srows else "?"
            out.append(f"blocker: line {ln['line']}, {s - ln['pos']} stages from the position, stage id {s}, "
                       f"displayed stage {shown}")
    return out


def accepted_ids(line_info):
    return ", ".join(str(s) for ln in line_info for s in ln["stages"]) or "none: no line has a blocker"


def cmd_rank(args, ap):
    if args.blockers < 1:
        ap.error("--blockers must be 1 or more")
    if args.horizon < 1:
        ap.error("--horizon must be 1 or more")
    if args.seeds < 1 or args.max_formations < 1:
        ap.error("--seeds and --max-formations must be 1 or more")
    if args.plan and args.show:
        ap.error("--plan and --show are two different commands")
    if not 1 <= args.min_wins <= args.seeds:
        ap.error("--min-wins must be from 1 to --seeds")
    if args.held_out < 0:
        ap.error("--held-out must be 0 or more")
    args.levers = []
    if args.lever:
        if args.hero_levers:
            ap.error("--lever replaces the default candidates: give hero steps as --lever hero:..., not --hero-levers")
        if args.include_saving:
            ap.error("--lever plays what needs saving anyway: --include-saving is for the default candidates")
        from tools.levers import LeverError
        try:
            args.levers = parse_levers(args.lever)
        except LeverError as e:
            ap.error(f"--lever {e}")
        args.baseline = args.baseline or not args.levers  # `--lever none` alone
        if args.baseline:
            args.levers = []
    if args.held_out and not args.levers:
        ap.error("--held-out confirms the flips of given levers: it needs --lever SPEC, and not --baseline")
    ctx = _common(args, ap)
    if ctx is None:
        return 1
    inp = _rank_inputs(args, ctx)
    explicit = bool(args.levers)
    if args.plan:
        from gamelab.paths import work_dir
        from tools import run_cost
        plan = rank_plan(inp.by_line, inp.formations_of, inp.levers_of, args.seeds, args.baseline,
                         None if explicit else inp.artifact_of, inp.fielding if explicit else None)
        if explicit:
            plan["explicit"] = True
        plan["include_saving"] = bool(args.include_saving)
        plan["hero_levers"] = bool(args.hero_levers) and not args.baseline
        rates_file = work_dir("run_cost") / "rates.json"
        host_ = run_cost.host_key()
        rates, source = run_cost.load_rates(rates_file, host_)
        workers = run_cost.default_workers()
        print("\n".join(rank_plan_lines(plan, time_text(plan["batches"], args.seeds, source, workers, rates["team"],
                                                     host_))))
        print(run_cost.sleep_line_for_plan())
        if explicit:
            print("\n".join(lever_lines(inp.line_info, inp, args.verbose, plan=True)))
            plan["held_out"] = args.held_out  # which pairs flip is not known: every pair, with the most winners
            plan["held_out_bound"] = sum(b["levers"] for b in plan["blockers"]) * WINNERS * 2 * args.held_out
        if args.held_out:
            print(f"held-out: at most {plan['held_out_bound']:,} more battles, not in the time above (every pair flips "
                  f"with {WINNERS} winners, each on {args.held_out} seeds under the lever and under `none`)")
        if args.verbose:
            print("\n".join(blocker_id_lines(inp.line_info, inp.srows)))
        doc = {k: (dict(v) if isinstance(v, Counter) else v) for k, v in plan.items()}
        doc["rates_source"] = source
        _write(args, "rank-levers-plan.json" if explicit else "rank-plan.json", doc)
        return 0
    return _rank_run(args, ctx, inp)


def _rank_inputs(args, ctx):
    """Everything `rank` reads: the lines and their blockers, the formations and the levers of each blocker. Plays
    nothing."""
    from dataclasses import replace
    from gamelab.web.data import saved_entries
    from tools import levers as lv
    from tools import lineup, what_if
    roster, rules, lctx = _today(ctx, args)
    dirs = [Path(d) for d in args.results] if args.results else lineup_dirs()
    entries = [e for d in dirs for e in saved_entries(d)[0]]
    verdicts, _ = stage_verdicts(entries, ctx["uid"], ctx["today"], ctx["buff_for"], args.min_wins, ctx.get("unlabelled"))
    docs = stage_docs(entries, ctx["uid"], ctx.get("unlabelled"))
    live, _, _ = classify_lines(ctx["progress"], ctx["catalog"], ctx["phase"])
    by_line, rows_of, line_info = [], {}, []
    for row, cur, point in live:
        cap = row["caps"].get(ctx["phase"])
        stages = blocker_stages(row, cur, point, verdicts, args.horizon, cap)[:args.blockers]
        prizes = line_view(row, cur, point, verdicts, args.horizon, cap)["prizes"][:len(stages)]
        by_line.append((row["kind"], stages))
        line_info.append({"kind": row["kind"], "stages": stages, "prizes": prizes, "line": row["line"],
                          "pos": line_position(row, cur, point)[0]})
        for s in stages:
            rows_of[s] = row
    lua = ctx["lua"]
    srows = lineup.stage_rows(sorted(rows_of), lua) if rows_of else {}
    levels = lctx.fairies or {}
    look = lineup.subordinate_tids(lua)
    unit_of = lua.eval("function(c) return ed.getUnitIDByCampPetID(c) end")
    p = ctx["data"].self.players[0]
    camp_unit = {int(c.camp): int(unit_of(int(c.camp))) for c in p.campPets}
    cache = {}

    def team_info(stage, order):
        """(units, pets) of a team on `stage`: the squares it needs (heroes then their subordinates) and its pet units."""
        key = (stage, tuple(order))
        if key not in cache:
            rule = srows[stage][1]
            subs = [x for h in order for x in look(h)]
            cache[key] = (len(order) + len(subs), lineup.team_pets(lua, list(order), rule, subs))
        return cache[key]

    def fit_for(stage):
        def fit(order, slots):
            if not all(t in roster for t in order):
                return "hero not owned"
            if slots is not None:
                units, pets = team_info(stage, order)
                if lineup.slots_error(slots, units, {stage: len(pets)}) or len(set(slots)) != len(slots):
                    return "squares do not fit"
            return None
        return fit
    fcache = {}

    def formations_of(stage):
        if stage not in fcache:
            fcache[stage] = formations(stage, rows_of[stage], docs, fit_for(stage), lambda a: levels.get(a),
                                       args.max_formations)
        return fcache[stage]

    def lctx_for(stage, fs):
        """The blocker's own stage decides the rule flags, the line type (the daily buff) and so the gates; its played
        artifact is the one most of its formations play (a formation with none plays the account's own)."""
        art = played_artifact(fs, lctx.played_artifact)[0]
        return replace(lctx, rule=rule_flags(lua, srows[stage][1]), stage_line=srows[stage][2], played_artifact=art)

    def fielded(stage, fs):
        """(classes, camps with a pet, hero ids) the formations of a blocker field."""
        jobs, camps, tids = set(), set(), set()
        hero_job = {t: rules.what_if.heroes[t].job for t in roster if t in rules.what_if.heroes}
        for f in fs:
            jobs |= {hero_job[t] for t in f["order"] if t in hero_job}
            tids |= set(f["order"])
            camps |= {c for c, u in camp_unit.items() if u in team_info(stage, f["order"])[1]}
        return jobs, camps, tids

    def plays(f):
        return lctx.played_artifact if f["artifact"] is None else f["artifact"]
    given = getattr(args, "levers", None) or []
    if given:
        given = resolve_played(given, sorted({plays(f) for s in rows_of for f in formations_of(s)[0]} - {None}))

    def fielding(stage, lever, fs):
        """The indexes of the formations whose battle `lever` can change: for a pet the teams that field it, for an
        artifact those that play it (a formation with none plays the account's own), else all."""
        if lever.kind == "pet":
            unit = camp_unit.get(lever.target)
            return [i for i, f in enumerate(fs) if unit in team_info(stage, f["order"])[1]]
        if lever.kind == "artifact":
            return [i for i, f in enumerate(fs) if plays(f) == lever.target]
        return list(range(len(fs)))

    def facts(stage, lever, fs):
        """The gate, cost and cover of a lever on a blocker; no gate when the config or the account rules it out."""
        try:
            c = lctx_for(stage, fs)
            res = lv.apply(ctx["data"], roster, lever, rules, c)[2]
        except lv.LeverError:
            return {"gate": None, "cost": {"assets": [], "unresolved": []}, "covered": None}
        return {"gate": res.gate, "covered": what_if.affordable(res, c.balances),
                "cost": {"assets": [[t, i, a] for (t, i), a in sorted(res.cost.items())],
                         "unresolved": sorted(set(res.unresolved))}}

    def levers_of(stage, fs):
        if given:
            return explicit_levers([x for x, _ in given], ctx["data"], roster, rules, lctx_for(stage, fs),
                                   lambda x: fielding(stage, x, fs))
        jobs, camps, tids = fielded(stage, fs)
        return rank_levers(ctx["data"], roster, rules, lctx_for(stage, fs), jobs, camps, tids,
                           getattr(args, "hero_levers", False), getattr(args, "include_saving", False))
    return SimpleNamespace(by_line=by_line, line_info=line_info, rows_of=rows_of, srows=srows, roster=roster,
                           rules=rules, lctx=lctx, formations_of=formations_of, levers_of=levers_of, lctx_for=lctx_for,
                           team_info=team_info, lua=lua, fielded=fielded, fielding=fielding, facts=facts, levers=given,
                           own={"artifact": lctx.played_artifact, "level": levels.get(lctx.played_artifact)},
                           artifact_of=lambda fs: played_artifact(fs, lctx.played_artifact))


def closeness_passed(folder):
    """True when `closeness.json` in the frontier folder says PASS (the closeness column is shown only then)."""
    try:
        with open(Path(folder) / "closeness.json", encoding="utf-8") as f:
            return json.load(f).get("pass") is True
    except (OSError, ValueError, AttributeError):
        return False


def _rank_session(args, ctx, inp, pools):
    """What `rank` and `cheapest` play with: {ranker, job_of(stage, lever text), texts_for(stage), runner_for(line),
    folder}. The pools are entered in the ExitStack `pools`; a pair is stored under the same key whichever command plays
    it, so the two reuse each other's results."""
    from concurrent.futures import ProcessPoolExecutor
    from gamelab.paths import work_dir
    from gamelab.sim import host
    from gamelab.sim.rng import battle_seeds
    from tools import accounts
    from tools import history, lineup, phase_buff, run_cost, stage_pngs, what_if
    from tools import levers as lv
    show = args.show
    folder = accounts.area(getattr(args, "area_name", None), "frontier")
    data0, today = ctx["data"], ctx["today"]
    seeds = [data0.seed] + list(battle_seeds(args.seeds - 1))
    stamp = rank_stamp(today, seeds, history.engine_digest(), stage_pngs.code_digest())
    store = RankStore(folder)
    ranker = Ranker(store)
    lua = inp.lua
    spec = "auto" if args.when == "now" else f"auto@{args.when}"
    tpl_daily = phase_buff.template_buff(data0.self.players[0].buffs)
    bases, jobs, by_text = {}, {}, {}

    def stage_data(stage):
        """The template with the daily buff of the stage, as a lineup run resolves it."""
        if stage not in bases:
            mode, buff, _, _ = phase_buff.resolve(lua, spec, stage, tpl_daily)
            d = type(data0).FromString(data0.SerializeToString())
            if mode in ("computed", "none"):
                phase_buff.apply_buff(d.self.players[0].buffs, buff)
            bases[stage] = d
        return bases[stage]

    def texts_for(stage):
        fs = inp.formations_of(stage)[0]
        if stage not in by_text:
            by_text[stage] = {lv.text(x): x for x in inp.levers_of(stage, fs)[0]}
        return list(by_text[stage])

    def build_job(stage, text_, only=None, on_seeds=None):
        """The Job of a pair; with `only` (a formation's index) that team alone, on `on_seeds`: a pair of its own, whose
        seeds are in its stamp."""
        fs = inp.formations_of(stage)[0]
        lever = lv.Lever("none") if text_ == "none" else by_text.get(stage, {}).get(text_) or lv.parse(text_)
        c = inp.lctx_for(stage, fs)
        d, new, res = lv.apply(stage_data(stage), inp.roster, lever, inp.rules, c)
        group, rule = inp.srows[stage][0], inp.srows[stage][1]
        info = {"afford": what_if.affordable(res, c.balances), "cost": what_if.cost_text(res, c.balances),
                "share": scarce_share(res.cost, c.balances)}
        played = fs if only is None else [fs[only]]
        if only is None and getattr(args, "levers", None):
            on = inp.fielding(stage, lever, fs)
            if len(on) < len(fs):  # with all of them the pair and its key are the default run's
                info["fielded"], played = on, [fs[i] for i in on]
        st = stamp if on_seeds is None else {**stamp, "seeds": list(on_seeds)}
        return make_job(st, stage, ctx["buff_for"](stage), text_, d, new, played, group, rule,
                        seeds if on_seeds is None else on_seeds, res.artifact, info,
                        template=template_of(line_of[stage])[1])

    def job_of(stage, text_):
        if (stage, text_) not in jobs:
            jobs[(stage, text_)] = build_job(stage, text_)
        return jobs[(stage, text_)]
    progress = run_cost.Progress()
    pools.callback(progress.end)  # closes a progress line left on a terminal, after the pools shut down
    templates, line_of = {}, {}
    for k, ln in enumerate(inp.line_info):
        for st in ln["stages"]:
            line_of.setdefault(st, k)

    def template_of(k):
        """(the team template of line k, its hash): built once per line, without a pool, so `--show` and a run key the
        pairs alike."""
        if k not in templates:
            stages = inp.line_info[k]["stages"]
            fs = [f for s in stages for f in inp.formations_of(s)[0]]
            heroes = sorted({t for f in fs for t in f["order"]})
            pets = any(lineup.use_camp_pet(lua, inp.srows[s][1]) for s in stages)
            team = lineup.template_team(host.lua_shape(ctx["acc"]["up"].fields[0].self), pets)
            lineup.add_config_subs(team, lua, heroes)
            templates[k] = (team, sha(canon(team)))
        return templates[k]
    runners = {}

    def runner_for(k):
        """One pool per line, started lazily with `lineup._init_worker` and no log."""
        if show:
            return None
        if k not in runners:
            team = template_of(k)[0]
            init = (str(work_dir()), data0.SerializeToString(), team,
                    {t: h.SerializeToString() for t, h in inp.roster.items()}, ULTS)
            ex = pools.enter_context(ProcessPoolExecutor(run_cost.default_workers(), initializer=_init_rank,
                                                         initargs=init))
            pools.callback(ex.shutdown, wait=True, cancel_futures=True)
            runners[k] = pool_runner(ex, progress)
        return runners[k]
    return SimpleNamespace(ranker=ranker, job_of=job_of, texts_for=texts_for, runner_for=runner_for, folder=folder,
                           jobs=jobs, progress=progress, template_of=template_of, held_job=build_job, line_of=line_of,
                           stamp=stamp)


def levers_inputs(args, ctx, stamp, stages):
    """The `inputs` of `rank-levers.json`: the account, the pack and the code, the clock with what it decides (the season
    phase and the daily buff played on each of `stages`), and what was asked. A reader compares them with its own."""
    from tools import levers as lv
    today = ctx["today"]
    return {"uid": today["uid"], "state": today["state"], "login_ms": today["login_ms"], "pack_hash": today["pack_hash"],
            "engine": stamp["engine"], "code": stamp["code"], "levers_py": sha(Path(lv.__file__).read_bytes())[:16],
            "frontier_py": sha(Path(__file__).read_bytes())[:16],
            "when": args.when, "now": ctx["now"], "season": args.season, "phase": ctx["phase"],
            "buffs": {str(s): dict(zip(("id", "level", "mode"), ctx["buff_for"](s))) for s in stages},
            "levers": [lv.text(x) for x in args.levers], "seeds": args.seeds, "min_wins": args.min_wins,
            "held_out": args.held_out, "blockers": args.blockers, "horizon": args.horizon,
            "max_formations": args.max_formations, "results": args.results}


def levers_doc(inputs, run_at, status, blockers, ranker, pairs):
    """`rank-levers.json`: what an explicit run was asked, on what inputs, and its `pairs`. It holds upgrades the account
    does not have (`what_if`), so nothing may read it as a stage result. `run_at`: the epoch second the command began."""
    return {"what_if": True, "run_at": run_at, "status": status, "blockers": blockers, "played": ranker.played,
            "reused": ranker.reused, "host_errors": ranker.host_errors(), "pairs_errored": len(ranker.errored),
            "pool_broken": ranker.broken, "inputs": inputs, "pairs": pairs}


def missing_line(missing):
    """What an explicit `--show` prints for the Jobs asked for that are not stored: lever, seeds and how many."""
    what = Counter((("a hero lever" if j.lever.startswith("hero:") else j.lever), len(j.seeds)) for j in missing)
    return "not stored: " + ", ".join(f"{t} on {n} seeds" + (f" ({c} pairs)" if c > 1 else "")
                                      for (t, n), c in sorted(what.items()))


def _rank_run(args, ctx, inp):
    """`rank` and `rank --show`: baseline of every blocker, the stop check, then the levers line by line."""
    import contextlib
    import time
    from tools import run_cost
    show, levers, pairs, run_at = args.show, getattr(args, "levers", None), [], int(time.time())
    pools = contextlib.ExitStack()
    with pools:
        ss = _rank_session(args, ctx, inp, pools)
        if not show:  # a real run holds idle sleep off and says so
            print(pools.enter_context(run_cost.keep_awake()))
        ranker, folder = ss.ranker, ss.folder
        texts_for, job_of, runner_for = ss.texts_for, ss.job_of, ss.runner_for
        status, won, total, lines = rank_flow(inp.line_info, texts_for, job_of, ranker, runner_for, args.min_wins, show,
                                              args.baseline)
        if levers:
            if status != "empty":
                pairs = lever_pairs(inp.line_info, inp, status, lines, args.min_wins, show)
            if args.held_out:
                from tools.winprob import fresh_seeds
                play_held_out(pairs, fresh_seeds(args.held_out, ss.stamp["seeds"]), ss.line_of, ss.held_job, ranker,
                              runner_for)
            if args.json or not show:  # the default document is only ever that of a run that plays
                _write(args, "rank-levers.json", levers_doc(levers_inputs(args, ctx, ss.stamp, sorted(inp.rows_of)),
                                                            run_at, status, total, ranker, pairs))
    # a pair with host errors was not stored and not used, or the pool broke: the run is not complete
    failed = 1 if ranker.errored or ranker.broken or (levers and ranker.missing) else 0
    if levers and ranker.missing:
        print(missing_line(ranker.missing.values()))
    if status == "empty":
        print("nothing to rank: no line has a blocker within the horizon")
        return 0
    if status == "unplayed":
        print("nothing played yet: no stored pair matches today's inputs (`rank --plan` prints the size of a run)",
              file=sys.stderr)
        return 1
    if status == "stale":
        print(STALE_LINE.format(n=won, m=total))
        print("\n".join(run_summary(ranker, show)))
        return failed
    if status == "undecided":
        print(UNDECIDED_LINE.format(u=lines[0]["unknown"], n=won, m=total))
        if show:
            print(SHOW_HINT)
        print("\n".join(run_summary(ranker, show)))
        return 1
    if status == "baseline":
        print("\n".join(baseline_lines(lines, args.min_wins)))
        unknown = sum(r is None for ln in lines for r in ln["none"])
        verdict = stale_verdict(won, unknown, total)
        if verdict == "stale":
            print(STALE_LINE.format(n=won, m=total))
        elif verdict == "undecided":
            print(UNDECIDED_LINE.format(u=unknown, n=won, m=total))
            failed = 1
        print("\n".join(run_summary(ranker, show)))
        _write(args, "rank-baseline.json", {"seeds": args.seeds, "played": ranker.played, "reused": ranker.reused,
                                                 "host_errors": ranker.host_errors(), "pairs_errored": len(ranker.errored),
                                                 "winnable": won, "blockers": total})
        return failed
    print("\n".join(rank_lines(lines, args.min_wins, args.seeds, args.verbose, closeness_passed(folder))
                    + (lever_lines(inp.line_info, inp, args.verbose) if levers else [])
                    + ([held_out_line(pairs, args.held_out)] if levers and args.held_out else [])))
    print("flips are 'at least': a fixed formation list finds fewer winners than a search")
    print("\n".join(run_summary(ranker, show)))
    if levers:
        return failed
    _write(args, "rank.json", {"min_wins": args.min_wins, "seeds": args.seeds, "played": ranker.played,
                                    "reused": ranker.reused, "host_errors": ranker.host_errors(),
                                    "pairs_errored": len(ranker.errored),
                                    "lines": [{"kind": ln["kind"], "advance": ln["res"]["advance"],
                                               "cleared": {t: len(v) for t, v in ln["res"]["cleared"].items()}}
                                              for ln in lines]})
    return failed


# ---- step 8: `cheapest` ---------------------------------------------------------------------------------------------

def scarce_share(cost, balances):
    """The largest share of any one balance a cost uses (1.0 = all of it; a cost on an asset the account has none of is
    infinite). 0 for a free cost."""
    worst = 0.0
    for k, a in cost.items():
        have = balances.get(k, 0)
        worst = max(worst, float("inf") if have <= 0 else a / have)
    return worst


def probe_bound(max_n):
    """The most probes of one family: the maximum, the bisection over 1..max_n, and one step lower (step 0, `none`, when
    the answer is +1)."""
    import math
    return 2 + (math.ceil(math.log2(max_n)) if max_n > 1 else 0)


def bisect_family(max_n, win, min_wins=1):
    """Search a family's smallest winning step. `win(n)` -> True, False, or None (the pair is not played: `--show`). The
    maximum is played first; bisection assumes that more of an upgrade never hurts; one step lower than the answer is
    then played to confirm the loss. -> {"max", "wins_at_max", "found", "lower_loses", "monotone", "probed": {n: bool},
    "complete"}. A result that breaks the assumption (a loss above a win, or a win one step below the answer) is
    reported as non-monotone, not smoothed: `found` stays the bisection's answer and `lower_loses` says whether one step
    lower (step 0 is `none`) lost."""
    probed = {}

    def w(n):
        if n not in probed:
            probed[n] = win(n)
        return probed[n]

    def out(found=None, lower=None, complete=True, at_max=None):
        wins = [n for n, v in probed.items() if v]
        loses = [n for n, v in probed.items() if v is False]
        mono = lower is not False and (not wins or not loses or max(loses) < min(wins))
        return {"max": max_n, "wins_at_max": at_max, "found": found, "lower_loses": lower, "monotone": mono,
                "probed": {n: v for n, v in sorted(probed.items()) if v is not None}, "complete": complete}
    top = w(max_n)
    if top is None:
        return out(complete=False)
    if not top:
        return out(at_max=False)
    lo, hi = 1, max_n
    while lo < hi:
        r = w((lo + hi) // 2)
        if r is None:
            return out(complete=False, at_max=True)
        lo, hi = (lo, (lo + hi) // 2) if r else ((lo + hi) // 2 + 1, hi)
    found = hi
    r = w(found - 1)  # step 0 is `none`, the blocker as it stands
    if r is None:
        return out(found, None, False, True)
    lower = not r
    return out(found, lower, True, True)


def cheapest_rows(families, probe, min_wins=1):
    """`families` [(text template with {n}, max open step)]; `probe(spec text)` -> a stored row or None. -> [{"family",
    "max", **bisect_family}] in the order given."""
    out = []
    for tmpl, top in families:
        r = bisect_family(top, lambda n, t=tmpl: flips(probe(t.format(n=n) if n else "none"), min_wins), min_wins)
        out.append({"family": tmpl, **r})
    return out


def cheapest_summary(rows):
    """(winning at the maximum, minimum found, one step lower loses, non-monotone, incomplete)."""
    win = [r for r in rows if r["wins_at_max"]]
    found = [r for r in win if r["found"] is not None and r["complete"]]
    return (len(win), len(found), sum(bool(r["lower_loses"]) for r in found), sum(not r["monotone"] for r in rows),
            sum(not r["complete"] for r in rows))


def order_winners(rows, info_of):
    """Winners first by affordability (buyable now, then cost not resolved, then needs saving), then by the share of the
    scarcest balance their cost uses (smaller first), then by name. `info_of(row)` -> {"afford", "share"}."""
    def key(r):
        i = info_of(r)
        return ({True: 0, None: 1, False: 2}[i.get("afford")], i.get("share", 0.0), r["family"])
    return sorted(rows, key=key)


def cheapest_lines(rows, info_of, verbose=False):
    """The printed result for one blocker: each winning family with its smallest winning step, then the totals."""
    heroes, out = {}, []
    win, found, lower, nonmono, incomplete = cheapest_summary(rows)
    won = [r for r in rows if r["wins_at_max"] and r["found"] is not None]
    for r in order_winners(won, info_of):
        i = info_of(r)
        name = lever_label(r["family"].format(n=r["found"]), heroes, verbose)
        low = {True: "one step lower loses", False: "one step lower ALSO WINS (non-monotone)",
               None: "one step lower not established"}[r["lower_loses"]]
        if not r["monotone"] and r["lower_loses"]:
            low += "; non-monotone: a loss above a win"
        share = i.get("share", 0.0)
        step = ("single step" if "{n}" not in r["family"]
                else f"smallest winning step found +{r['found']} of at most +{r['max']}")
        out.append(f"  {name}: {step}; {low}; "
                   f"{afford_text(i.get('afford'))}; largest share of one balance "
                   + ("more than the account has" if share == float("inf") else f"{share * 100:.1f}%"))
    lost = [r for r in rows if r["wins_at_max"] is False]
    out.append(f"families offered {len(rows)}; losing at their maximum {len(lost)}; winning at their maximum {win}")
    out.append(f"minimum found for {found} of {win} winning levers; one step lower loses in {lower} of {found}")
    if nonmono:
        out.append(f"non-monotone families (not smoothed): {nonmono}")
    if incomplete:
        out.append(f"not established: {incomplete} families (not played, or host errors)")
    return out


def cheapest_plan(stage_formations, families, seeds):
    """Size of a `cheapest` run: the most battles (every family's most probes on every formation and seed)."""
    probes = sum(probe_bound(top) for _, top in families)
    return {"families": len(families), "probes": probes, "formations": stage_formations, "seeds": seeds,
            "bound": probes * stage_formations * seeds, "batches": [stage_formations] * probes}  # one batch a probe


def cmd_cheapest(args, ap):
    if args.blockers < 1 or args.horizon < 1 or args.seeds < 1 or args.max_formations < 1:
        ap.error("--blockers, --horizon, --seeds and --max-formations must be 1 or more")
    if args.plan and args.show:
        ap.error("--plan and --show are two different commands")
    if not 1 <= args.min_wins <= args.seeds:
        ap.error("--min-wins must be from 1 to --seeds")
    ctx = _common(args, ap)
    if ctx is None:
        return 1
    inp = _rank_inputs(args, ctx)
    if args.stage not in inp.rows_of:
        ap.error("--stage is not one of the blockers `rank --plan` lists (the first --blockers of a line in progress, "
                 f"within --horizon); accepted: {accepted_ids(inp.line_info)}")
    from tools import levers as lv
    stage = args.stage
    k = next(i for i, ln in enumerate(inp.line_info) if stage in ln["stages"])
    fs = inp.formations_of(stage)[0]
    jobs, camps, tids = inp.fielded(stage, fs)
    c = inp.lctx_for(stage, fs)
    fams = [(t, lv.max_open(t, ctx["data"], inp.roster, inp.rules, c))
            for t in lv.family_templates(ctx["data"], c, jobs, camps, tids if args.hero_levers else ())]
    unbounded = [t for t, m in fams if m >= lv.MAX_OPEN_LIMIT]  # no end to the steps: not searched, counted
    fams = [(t, m) for t, m in fams if 0 < m < lv.MAX_OPEN_LIMIT]
    days_n, days_why = lv.days_left(c)  # a phase end that is not known: the days family is not evaluated, and counted
    not_evaluated = 1 if days_n is None else 0
    if args.plan:
        from gamelab.paths import work_dir
        from tools import run_cost
        plan = cheapest_plan(len(fs), fams, args.seeds)
        host_ = run_cost.host_key()
        rates, source = run_cost.load_rates(work_dir("run_cost") / "rates.json", host_)
        bound = plan["bound"]
        print(f"blocker {inp.line_info[k]['stages'].index(stage) + 1} of line {k + 1} ({inp.line_info[k]['kind']}): "
              f"formations {len(fs)}; families offered {plan['families']} (open steps only); most probes {plan['probes']}; "
              f"seeds {args.seeds}; most battles {bound:,} (the maximum, the bisection and one step lower, per family)")
        print(time_text(plan["batches"], args.seeds, source, run_cost.default_workers(), rates["team"], host_))
        print(run_cost.sleep_line_for_plan())
        if unbounded:
            print(f"families with no step limit, not searched: {len(unbounded)}")
        if not_evaluated:
            print(f"families not evaluated: {not_evaluated} (days: {days_why})")
        _write(args, "cheapest-plan.json", {**plan, "rates_source": source, "unbounded": len(unbounded),
                                                 "not_evaluated": not_evaluated})
        return 0
    import contextlib
    pools = contextlib.ExitStack()
    with pools:
        ss = _rank_session(args, ctx, inp, pools)
        if not args.show:
            from tools import run_cost
            print(pools.enter_context(run_cost.keep_awake()))
        runner = ss.runner_for(k)
        rows = cheapest_rows(fams, lambda spec: ss.ranker.fetch([ss.job_of(stage, spec)], runner)[0], args.min_wins)
    if args.show and not ss.ranker.seen:
        print("nothing played yet: no stored pair matches today's inputs (`cheapest --plan` prints the size of a run)",
              file=sys.stderr)
        return 1
    info = lambda r: ss.jobs[(stage, r["family"].format(n=r["found"]))].info  # noqa: E731
    print(f"blocker {inp.line_info[k]['stages'].index(stage) + 1} of line {k + 1} ({inp.line_info[k]['kind']}): "
          f"formations {len(fs)}, seeds {args.seeds}, a step wins when a team wins at least {args.min_wins} seeds")
    print("\n".join(cheapest_lines(rows, info, args.verbose)))
    if unbounded:
        print(f"families with no step limit, not searched: {len(unbounded)}")
    if not_evaluated:
        print(f"families not evaluated: {not_evaluated} (days: {days_why})")
    print("steps are 'at least': a fixed formation list finds fewer winners than a search")
    print("\n".join(run_summary(ss.ranker, args.show)))
    _write(args, "cheapest.json", {"min_wins": args.min_wins, "seeds": args.seeds, "played": ss.ranker.played,
                                        "reused": ss.ranker.reused, "host_errors": ss.ranker.host_errors(),
                                        "pairs_errored": len(ss.ranker.errored),
                                        "families": [{k_: v for k_, v in r.items() if k_ != "probed"} for r in rows]})
    return 1 if ss.ranker.errored or ss.ranker.broken else 0


def main(argv=None):
    from tools import accounts
    ap = argparse.ArgumentParser(prog="tools.frontier", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    rp = sub.add_parser("report", help="the lines in progress, their blockers and how fresh the saved verdicts are")
    rp.add_argument("captures", nargs="*", help="capture stream folders (default: every folder of the work folder's"
                                                " captures/streams)")
    rp.add_argument("--horizon", type=int, default=HORIZON, help="stages from the player's position to look at")
    rp.add_argument("--min-wins", type=int, default=1, help="saved wins a team needs to count as a winner")
    rp.add_argument("--season", type=int, default=SEASON)
    rp.add_argument("--uid", type=int, help="the account (default: the uid of the newest login)")
    accounts.add_argument(rp)
    rp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="where the login reply comes from besides the captures, as tools.lineup")
    rp.add_argument("--when", default="now", help="the clock for the phase and the daily buff: now, YYYY-MM-DD or epoch")
    rp.add_argument("--results", action="append", metavar="DIR",
                    help="a folder of saved results (default: lineup/ of the work folder and the hot-update one)")
    rp.add_argument("--json", metavar="PATH", help="the report's JSON (default <work>/frontier/report.json)")
    rp.add_argument("--verbose", action="store_true", help="add line-relative stage numbers")
    cp = sub.add_parser("closeness", help="does enemy HP left rank near-wins? replays stored battles (R1) or --plan; "
                                          "reads no account's data (the store of every account, by pack): --acct "
                                          "only names the folder the result goes to")
    accounts.add_argument(cp)
    cp.add_argument("--sets", type=int, default=40, help="stages to take one set from (up to 32 battles each)")
    cp.add_argument("--plan", action="store_true", help="print the size and play nothing")
    cp.add_argument("--history-dir", metavar="DIR", help="the history folder (default as tools.history)")
    cp.add_argument("--json", metavar="PATH", help="the result (default <work>/frontier/closeness.json)")
    for name, text_ in (("levers", "the catalog's single steps on today's account: open, priced, buyable, locked"),
                        ("check", "do the catalog's steps reproduce what the player upgraded, and do they move the "
                                  "first tick? (no battle is played past its first tick)")):
        xp = sub.add_parser(name, help=text_)
        xp.add_argument("captures", nargs="*", help="capture stream folders (default: every folder of the work "
                                                    "folder's captures/streams)")
        xp.add_argument("--season", type=int, default=SEASON)
        xp.add_argument("--uid", type=int, help="the account (default: the uid of the newest login)")
        accounts.add_argument(xp)
        xp.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                        help="where the login reply comes from besides the captures, as tools.lineup")
        xp.add_argument("--when", default="now", help="the clock for the gates and the phase: now, YYYY-MM-DD or epoch")
        xp.add_argument("--json", metavar="PATH", help=f"the counts (default <work>/frontier/{name}.json)")
        if name == "check":
            xp.add_argument("--horizon", type=int, default=HORIZON, help="stages of each line whose rules are probed")
            xp.add_argument("--results", action="append", metavar="DIR", help="a folder of saved results (default: "
                                                                              "lineup/ of the work folder)")
            checkp = xp
        else:
            leversp = xp
    kp = sub.add_parser("rank", help="which upgrade flips a blocker? plays battles; `--plan` prints the size, `--show` "
                                     "the stored pairs")
    cheap = sub.add_parser("cheapest", help="the smallest winning step of each upgrade family on one blocker (bisection); "
                                            "`--plan` prints the size, `--show` the stored pairs")
    for kp_ in (kp, cheap):
        kp_.add_argument("captures", nargs="*", help="capture stream folders (default: every folder of the work "
                                                     "folder's captures/streams)")
        kp_.add_argument("--plan", action="store_true", help="print the size and the time; play nothing")
        kp_.add_argument("--show", action="store_true", help="print the stored pairs that match today's inputs; play "
                                                             "nothing")
        kp_.add_argument("--verbose", action="store_true", help="name hero levers by id; with `rank --plan`, list each "
                                                                "blocker's line, position, stage id and displayed number")
        kp_.add_argument("--hero-levers", action="store_true", help="add the single hero-field steps (open and buyable "
                                                                    "now) of the formations' heroes")
        kp_.add_argument("--blockers", type=int, default=BLOCKERS, help="blockers of each line to rank (the first ones)")
        kp_.add_argument("--horizon", type=int, default=HORIZON, help="stages from the player's position to look at")
        kp_.add_argument("--seeds", type=int, default=SEEDS, help="seeds each formation is played on")
        kp_.add_argument("--max-formations", type=int, default=MAX_FORMATIONS, help="formations a blocker is played with")
        kp_.add_argument("--min-wins", type=int, default=1, help="saved wins a team needs to count as a winner")
        kp_.add_argument("--season", type=int, default=SEASON)
        kp_.add_argument("--uid", type=int, help="the account (default: the uid of the newest login)")
        accounts.add_argument(kp_)
        kp_.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                         help="where the login reply comes from besides the captures, as tools.lineup")
        kp_.add_argument("--when", default="now", help="the clock for the gates and the phase: now, YYYY-MM-DD or epoch")
        kp_.add_argument("--results", action="append", metavar="DIR", help="a folder of saved results (default: lineup/ of "
                                                                           "the work folder and the hot-update one)")
        kp_.add_argument("--json", metavar="PATH", help="the plan or the result (default under <work>/frontier/)")
    kp.add_argument("--include-saving", action="store_true", help="also offer the levers the balances do not cover yet "
                                                                  "(default: only levers buyable now)")
    kp.add_argument("--lever", action="append", metavar="SPEC", help="play this lever (tools.levers grammar, e.g. "
                                                                     "pet:2=+5) in place of the default candidates; "
                                                                     "repeatable; not with --hero-levers")
    kp.add_argument("--held-out", type=int, default=0, metavar="N", help="with --lever: play the winners of each flipped "
                                                                         "pair on N fresh seeds, under the lever and "
                                                                         "under `none` (default 0: none)")
    kp.add_argument("--baseline", action="store_true", help="play or read only `none` on every ranked blocker and stop "
                                                            "(with `--plan`, print that size)")
    cheap.add_argument("--stage", type=int, required=True, help="the config Stage ID of a blocker to search (`rank --plan --verbose` prints them)")
    args = ap.parse_args(argv)
    if getattr(args, "acct", None) is not None and getattr(args, "uid", None) is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    if args.command == "rank":
        return cmd_rank(args, kp)
    if args.command == "cheapest":
        return cmd_cheapest(args, cheap)
    if args.command == "closeness":
        return cmd_closeness(args, cp)
    if args.command == "levers":
        return cmd_levers(args, leversp)
    if args.command == "check":
        return cmd_check(args, checkp)
    return cmd_report(args, rp)


if __name__ == "__main__":
    sys.exit(main())
