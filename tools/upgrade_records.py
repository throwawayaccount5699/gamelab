"""Which camp pet and which artifact the stored winners field, and which our own planned teams field (OPT-69).

    .venv/bin/python -m tools.upgrade_records --acct NAME [--dir DIR] [--json PATH]

Why: the upgrade planner orders the advances of pets and season artifacts without a battle, so it needs to know which
of them the teams ahead use. This counts them over every stored record (`tools.records`) and over the account's own
teams. It plays no battle, contacts no server, opens the store read-only and writes nothing but `--json`. Printed
output holds counts, levels, camp names and artifact names: no uid, no record ID, no hero ID.

Records. The counts are over teams: a record of several rounds counts once per round's team
(`output.rounds[].Input.self`).
- The pet is the team's `unitKey.campPet` unit; its camp is the one whose `ed.getUnitIDByCampPetID` gives that unit
  (READ IN CODE, tools/lineup.py `team_pets`). Its level is the `lv` of the camp's row in
  `data.self.players[0].campPets`; a team whose record holds no such row counts as `no level`, and so does each team of
  a record with more than one player (which of them owns the pet is not decided here).
- `lowest pet` is the smallest `lv` of the player's rows, for the teams with a pet.
- The artifact is the team's first `fairies[].fairyID`, its level the player's `fairies` row. A season artifact is one
  whose `Fairy.SeasonType` is not the default season (tools/levers.py).
- `the rule reads no pet`: `BattleAttrRule.UseCampPet` of the record's rule is false; a record that names no rule is
  judged by the mode's default one (`tools.modes.default_rule`).
- A record whose blob is missing, does not parse, or holds no data or output is `unreadable` and in no other count.
- Quartiles are values of the list (the lower one between two), never an average.

Own teams. The pet is what `lineup.team_pets` gives for the heroes and their config subordinates under the stage's
rule: `rule reads no pet` when its `UseCampPet` is false, `no pet` when no camp has enough heroes. Three sources:
- the push plan (`push/<account>/plan.json`): the lineup of each covered segment, once per stage it covers;
- the stages ahead: every stage from the player's position to the end of a line in progress with a saved winner; the
  best winner of the newest login's result, results of today's inputs first (`frontier.is_fresh`);
- the tower: the `legend-trial-*` files of the newest date, the best winner of each floor.
A result that names no artifact was played with its template's, which `inputs.template_hash` finds in the captures;
one whose template is not found counts as `not named`.
"""
import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab.accounts import result_is_of  # noqa: E402

CAMPS = {1: "Lightbearer", 2: "Wilder", 3: "Mauler", 4: "Graveborn", 5: "Celestial/Hypogean"}  # enumx.UnitCamp
# enumx.BattleMode: Stage_Normal_Single, Tower_Normal_Single, IdolTowerPro_Normal_Single and _Defend_Single
MODES = {17: "stages", 20: "Legend Trial", 73: "Dura's Trials", 75: "Dura's Trials"}
NO_PET, NO_RULE, NOT_NAMED, NONE = "no pet", "rule reads no pet", "not named", "none"
TOWER_FILE = re.compile(r"legend-trial-(\d{4}-\d{2}-\d{2})-t(\d+)-f(\d+)\.json")


def mode_name(mode):
    return MODES.get(mode, f"mode {mode}")


def camp_name(camp):
    return CAMPS.get(camp, "unknown camp")


def quartiles(values):
    """(lower quartile, median, upper quartile) as values of the list, None for an empty one."""
    v = sorted(values)
    return tuple(v[(len(v) - 1) * q // 4] for q in (1, 2, 3)) if v else None


# ---- the records -----------------------------------------------------------------------------------------------

class NoStore(Exception):
    pass


def store_rows(path):
    """Yields (mode, group, rule, blob bytes or None) of every stored record, by record ID. The file is opened with
    `mode=ro`; each blob is its own query, so no lock is held while a record is counted. NoStore: no file or no record
    table."""
    if not Path(path).is_file():
        raise NoStore("no battle store: run tools.records harvest")
    con = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True, timeout=60)
    try:
        try:
            rows = con.execute("SELECT mode, grp, rule, blob FROM records ORDER BY record_id").fetchall()
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                raise NoStore("the battle store holds no records: run tools.records harvest") from None
            raise
        for mode, grp, rule, sha in rows:
            got = con.execute("SELECT data FROM blobs WHERE sha256=?", (sha,)).fetchone()
            yield mode, grp, rule, got[0] if got else None
    finally:
        con.close()


def _new_mode():
    return {"records": 0, "won": 0, "teams": 0, "with_pet": 0, "no_pet_rule": 0, "pets": {}, "lowest": [],
            "lowest_no_level": 0, "artifacts": {}, "no_artifact": 0}


def _add(table, key, level):
    row = table.setdefault(key, {"teams": 0, "levels": [], "no_level": 0})
    row["teams"] += 1
    if level is None:
        row["no_level"] += 1
    else:
        row["levels"].append(level)


def count_records(rows, parse, camp_of, reads_pet):
    """{"records", "unreadable", "modes": {name: counts}} over `rows` ((mode, group, rule, blob)). `parse(bytes)` gives a
    `msg.BtRecord`, `camp_of` is {pet unit tid: camp}, `reads_pet(rule, group, mode)` the rule's UseCampPet."""
    out = {"records": 0, "unreadable": 0, "modes": {}}
    for mode, grp, rule, blob in rows:
        out["records"] += 1
        try:
            rec = parse(blob)
            if not rec.HasField("data") or not rec.HasField("output"):
                raise ValueError("no data or output")
        except Exception:  # None, or the message library's own DecodeError
            out["unreadable"] += 1
            continue
        m = out["modes"].setdefault(mode_name(mode), _new_mode())
        m["records"] += 1
        m["won"] += int(rec.output.result) == 1
        players = rec.data.self.players
        me = players[0] if len(players) == 1 else None
        pets = {int(p.camp): p.lv for p in me.campPets} if me is not None else {}
        fairies = {f.tid: f.level for f in me.fairies} if me is not None else {}
        reads = reads_pet(rule, grp, mode)
        for r in rec.output.rounds:
            team = r.Input.self
            m["teams"] += 1
            m["no_pet_rule"] += not reads
            tid = next((u.unitKey.campPet.tid for u in team.slotUnits if u.unitKey.WhichOneof("body") == "campPet"), None)
            if tid is not None:
                m["with_pet"] += 1
                camp = camp_of.get(tid)
                _add(m["pets"], camp, pets.get(camp))
                if pets:
                    m["lowest"].append(min(pets.values()))
                else:
                    m["lowest_no_level"] += 1
            art = team.fairies[0].fairyID if len(team.fairies) else 0
            if art:
                _add(m["artifacts"], art, fairies.get(art))
            else:
                m["no_artifact"] += 1
    return out


# ---- the account's own teams -------------------------------------------------------------------------------------

def push_teams(doc, rule_of):
    """The teams of a checked plan file: one per stage of a covered segment. `rule_of(stage)` -> BattleAttrRuleID."""
    lineups = {r["id"]: r for r in doc["lineups"]}
    out = []
    for ln in doc["lines"]:
        ids = [s["stage"] for s in ln["stages"]]
        for seg in ln["segments"]:
            if seg["lineup"] is None:
                continue
            row = lineups[seg["lineup"]]
            heroes = tuple(u[1] for u in row["units"] if u[0] == "hero")
            for stage in ids[ids.index(seg["first"]):ids.index(seg["last"]) + 1]:
                out.append({"heroes": heroes, "rule": rule_of(stage), "artifact": row["artifact"], "template": None})
    return out


def _winner(doc, inputs):
    """The best winner of a saved stage document as a team, None for one without a winner or malformed."""
    from tools.frontier import saved_winners
    try:
        won = saved_winners(doc)
        return {"heroes": tuple(won[0]["order"]), "rule": doc["rule"], "artifact": won[0]["artifact"],
                "template": inputs.get("template_hash")} if won else None
    except (KeyError, TypeError, AttributeError):
        return None


def ahead_teams(entries, spans, uid, fresh, unlabelled=None):
    """(teams, how many of them are of today's inputs) of the stages in `spans` ([(first, last)] Stage IDs) with a
    saved winner. `entries` are `saved_entries` rows, `fresh(inputs, stage)` tells today's inputs. A stage with a fresh
    result is judged by its fresh results only, as `frontier.stage_verdicts` does."""
    by_stage = {}
    for e in entries:
        inputs = e["inputs"] if isinstance(e["inputs"], dict) else {}
        acc = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
        if (not isinstance(e["stage"], int) or not any(a <= e["stage"] <= b for a, b in spans) or inputs.get("what_if")
                or not result_is_of(acc, uid, unlabelled)):
            continue
        by_stage.setdefault(e["stage"], []).append((fresh(inputs, e["stage"]), acc.get("login_ms") or 0, e["file"],
                                                    _winner(e["doc"], inputs)))
    teams, n = [], 0
    for _, rows in sorted(by_stage.items()):
        new = [r for r in rows if r[0]]
        won = [r for r in new or rows if r[3] is not None]
        if won:
            teams.append(max(won, key=lambda r: r[1:3])[3])
            n += bool(new)
    return teams, n


def tower_teams(entries, uid, unlabelled=None):
    """(teams, date, floors read) of the newest date's tower files: the best winner of each floor that has one."""
    found = [(TOWER_FILE.fullmatch(e["file"]), e) for e in entries]
    found = [(m, e) for m, e in found if m and result_is_of(e["inputs"].get("account"), uid, unlabelled)]
    date = max((m[1] for m, _ in found), default=None)
    now = [e for m, e in found if m[1] == date]
    teams = [_winner(e["doc"], e["inputs"]) for e in now]
    return [t for t in teams if t is not None], date, len(now)


def count_own(teams, reads_pet, pets_of, camp_of, template_art):
    """{"teams", "pets": {camp, NO_PET or NO_RULE: n}, "artifacts": {id, NONE or NOT_NAMED: n}}. `pets_of(heroes,
    rule)` gives the pet unit tids, `template_art` is {template hash: artifact id or None}."""
    pets, arts = Counter(), Counter()
    for t in teams:
        if not reads_pet(t["rule"]):
            pets[NO_RULE] += 1
        else:
            got = pets_of(t["heroes"], t["rule"])
            pets[camp_of.get(got[0]) if got else NO_PET] += 1
        if t["artifact"] is not None:
            arts[t["artifact"]] += 1
        elif t["template"] in template_art:
            arts[template_art[t["template"]] or NONE] += 1
        else:
            arts[NOT_NAMED] += 1
    return {"teams": len(teams), "pets": dict(pets), "artifacts": dict(arts)}


# ---- the output --------------------------------------------------------------------------------------------------

def _pct(n, of):
    return f"{n:,} of {of:,} ({100 * n / of:.1f}%)" if of else "0 of 0"


def _levels(levels, no_level):
    q = quartiles(levels)
    return (f"level quartiles {q[0]}/{q[1]}/{q[2]}" if q else "no level known") + f", no level {no_level}"


def _by_count(table, count=lambda v: v):
    return sorted(table.items(), key=lambda kv: (-count(kv[1]), str(kv[0])))


def record_lines(res, art_name, seasonal):
    """The printed lines of `count_records`; the first says how many records were read."""
    n, bad = res["records"], res["unreadable"]
    out = [f"records read: {n - bad} of {n}, {bad} unreadable"]
    for name, m in _by_count(res["modes"], lambda m: m["records"]):
        t = m["teams"]
        out.append(f"{name}: {m['records']:,} records, {m['won']:,} won, {t:,} teams; with a pet {_pct(m['with_pet'], t)}; "
                   f"the rule reads no pet: {m['no_pet_rule']:,}")
        for camp, r in _by_count(m["pets"], lambda r: r["teams"]):
            out.append(f"  pet {camp_name(camp)}: {_pct(r['teams'], m['with_pet'])}, {_levels(r['levels'], r['no_level'])}")
        if m["with_pet"]:
            out.append(f"  lowest pet: {_levels(m['lowest'], m['lowest_no_level'])}")
        for art, r in _by_count(m["artifacts"], lambda r: r["teams"]):
            out.append(f"  artifact {art_name(art)}{'' if seasonal(art) else ' (not seasonal)'}: {_pct(r['teams'], t)}, "
                       f"{_levels(r['levels'], r['no_level'])}")
        if m["no_artifact"]:
            out.append(f"  no artifact: {_pct(m['no_artifact'], t)}")
    return out


def own_lines(name, res, pet_levels, art_levels, art_name):
    """The printed lines of `count_own`; the account's own level stands beside each pet and artifact it holds."""
    def level(table, key):
        return f", own level {table[key]}" if key in table else ""
    out = [f"{name}: {res['teams']:,} teams"]
    for k, n in _by_count(res["pets"]):
        label = k if k in (NO_PET, NO_RULE) else f"pet {camp_name(k)}"
        out.append(f"  {label}: {_pct(n, res['teams'])}{level(pet_levels, k)}")
    for k, n in _by_count(res["artifacts"]):
        label = {NONE: "no artifact", NOT_NAMED: "artifact not named"}.get(k) or f"artifact {art_name(k)}"
        out.append(f"  {label}: {_pct(n, res['teams'])}{level(art_levels, k)}")
    return out


def document(res, own, pet_levels, art_levels, art_name):
    """The `--json` document: the printed counts, by camp name and artifact id. Two ids can have one name, so the names are
    a table of their own, `artifact_names`."""
    ids = {t for m in res["modes"].values() for t in m["artifacts"]} | set(art_levels) | {
        t for r in own.values() for t in r["artifacts"] if t not in (NONE, NOT_NAMED)}
    def table(rows, name):
        return {name(k): {"teams": r["teams"], "levels": quartiles(r["levels"]), "no_level": r["no_level"]}
                for k, r in rows.items()}

    def camp(k):
        return k if k in (NO_PET, NO_RULE) else camp_name(k)
    modes = {n: {**m, "pets": table(m["pets"], camp_name), "lowest": quartiles(m["lowest"]),
                 "artifacts": table(m["artifacts"], str)} for n, m in res["modes"].items()}
    return {"records": res["records"], "unreadable": res["unreadable"], "modes": modes,
            "own": {n: {"teams": r["teams"], "pets": {camp(k): v for k, v in r["pets"].items()},
                        "artifacts": {str(k): v for k, v in r["artifacts"].items()}} for n, r in own.items()},
            "own_pet_levels": {camp_name(k): v for k, v in pet_levels.items()},
            "own_artifact_levels": {str(k): v for k, v in art_levels.items()},
            "artifact_names": {str(t): art_name(t) for t in sorted(ids)}}


# ---- the command -------------------------------------------------------------------------------------------------

def _names():
    from gamelab.paths import work_dir
    try:
        with open(work_dir() / "artifact_names.json", encoding="utf-8") as f:
            names = json.load(f)
    except (OSError, ValueError):
        names = {}
    return lambda tid: names.get(str(tid)) or f"artifact {tid}"


def _push_doc(path, uid):
    """(checked plan file or None, why not)."""
    from gamelab import push
    try:
        with open(path, encoding="utf-8") as f:
            doc = push.check_doc(json.load(f))
    except FileNotFoundError:
        return None, "no file"
    except (OSError, ValueError, RecursionError) as e:
        return None, f"not readable ({type(e).__name__})"
    return (doc, None) if doc["inputs"]["uid"] == uid else (None, "another account's")


def _own(ctx, args, reads, camp_of):
    """[(source label, `count_own` result)] of the account's three sources."""
    from gamelab.sim import host
    from gamelab.web.data import saved_entries
    from tools import capture_coverage, frontier, lineup, records
    lua, uid, unlabelled = ctx["lua"], ctx["uid"], ctx["unlabelled"]
    subs = lineup.subordinate_tids(lua)
    template_art = {}
    for *_, data in lineup.scan_captures(ctx["dirs"], host.pool(), ctx["key"])[1]:
        fairies = data.self.players[0].fairies if len(data.self.players) else ()
        template_art[lineup.template_hash(data)] = fairies[0].tid if len(fairies) else None

    def pets_of(heroes, rule):
        return lineup.team_pets(lua, heroes, rule, [s for h in heroes for s in subs(h)])

    def count(teams):
        return count_own(teams, lambda rule: reads(rule, 0, 0), pets_of, camp_of, template_art)
    main, area, out = capture_coverage.main_work(), ctx["name"] or "", []
    doc, why = _push_doc(main / "push" / area / "plan.json", uid)
    rules = {r[0]: r[1] for rows in records.stage_map(lua).values() for r in rows}
    if doc is not None and any(s["stage"] not in rules for ln in doc["lines"] for s in ln["stages"]):
        doc, why = None, "names a stage this pack does not have"
    if doc is None:
        out.append((f"own push plan ({why})", count([])))
    else:
        new = all(doc["inputs"][k] == ctx["today"][k] for k in ("login_ms", "pack_hash"))
        out.append((f"own push plan ({'the newest login and this pack' if new else 'an earlier login or another pack'})",
                    count(push_teams(doc, rules.__getitem__))))
    live = frontier.classify_lines(ctx["progress"], ctx["catalog"], ctx["phase"])[0]
    spans = [(frontier.line_position(row, cur, point)[0], row["last"]) for row, cur, point in live]
    entries = [e for d in frontier.lineup_dirs() for e in saved_entries(d)[0]]
    teams, fresh = ahead_teams(entries, spans, uid,
                               lambda i, s: frontier.is_fresh(i, ctx["today"], ctx["buff_for"], s), unlabelled)
    out.append((f"own saved winners ahead on {len(spans)} lines ({fresh} of today's inputs)", count(teams)))
    teams, date, floors = tower_teams(saved_entries(main / "modes" / area)[0], uid, unlabelled)
    out.append((f"own Legend Trial winners ({date or 'no files'}, {floors} floors read)", count(teams)))
    return out


def main(argv=None):
    from tools import accounts, frontier, history
    ap = argparse.ArgumentParser(prog="tools.upgrade_records", description=__doc__.splitlines()[0])
    ap.add_argument("captures", nargs="*", help="capture stream folders (default: every folder of the work folder's "
                                                "captures/streams)")
    accounts.add_argument(ap)
    ap.add_argument("--uid", type=int, help="the account (default: the uid of the newest login)")
    ap.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR", help="as tools.frontier")
    ap.add_argument("--season", type=int, default=frontier.SEASON)
    ap.add_argument("--when", default="now", help="the clock for the phase and the daily buff: now, YYYY-MM-DD or epoch")
    ap.add_argument("--dir", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    ap.add_argument("--json", metavar="PATH", help="also write the counts to PATH (default: write no file)")
    args = ap.parse_args(argv)
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    from gamelab.paths import ensure_outside_repo
    target = ensure_outside_repo(Path(args.json)) if args.json else None
    store = history.history_dir(args.dir, cli=True) / "battles.db"
    if not store.is_file():
        print("no battle store: run tools.records harvest", file=sys.stderr)
        return 1
    ctx = frontier._common(args, ap)
    if ctx is None:
        return 1
    from google.protobuf import message_factory
    from gamelab.sim import host
    from tools import levers, lineup, modes
    lua = ctx["lua"]
    rules = levers.load_rules(lua)
    pet_tid = lua.eval("function(c) return ed.getUnitIDByCampPetID(c) end")
    camp_of = {int(pet_tid(c)): c for c in rules.pet_levels if pet_tid(c) is not None}
    parse = message_factory.GetMessageClass(host.pool().FindMessageTypeByName("msg.BtRecord")).FromString
    flags = {}

    def reads(rule, grp, mode):
        key = rule or (grp, mode)
        if key not in flags:
            flags[key] = lineup.use_camp_pet(lua, rule or modes.default_rule(lua, grp, mode))
        return flags[key]
    try:
        res = count_records(store_rows(store), parse, camp_of, reads)
    except NoStore as e:
        print(e, file=sys.stderr)
        return 1
    art_name = _names()
    print("\n".join(record_lines(res, art_name, lambda t: rules.fairy_info.get(t, (0, rules.default_season))[1]
                                 != rules.default_season)))
    own = _own(ctx, args, reads, camp_of)
    pet_levels = {int(p.camp): p.lv for p in ctx["data"].self.players[0].campPets}
    art_levels = {f.tid: f.level for f in ctx["acc"]["user"].fairies}
    print("own pet levels: " + (", ".join(f"{camp_name(c)} {lv}" for c, lv in sorted(pet_levels.items())) or "none"))
    for name, r in own:
        print("\n".join(own_lines(name, r, pet_levels, art_levels, art_name)))
    if target is not None:
        with open(target, "w", encoding="utf-8", newline="\n") as f:
            json.dump(document(res, dict(own), pet_levels, art_levels, art_name), f, indent=1, sort_keys=True)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
