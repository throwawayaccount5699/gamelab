"""Start files from stored lineups, for the score targets of the day sheet (OPT-75): `python -m tools.starts write`.

Why: a climb on the PC takes one start FILE. `share:K` is refused there (`scripts/pc.py`), because the shared lineups are in the history
store, which does not travel. Dream Realm has another boss every day, so somebody would have to make these files every day.

For each target of the sheet's first two days (a Dream Realm level and the level after it, the Dream Hunt week, the Primal Lord) this
sees to it that each of the first K stored lineups that can be used has its file, `WORK/modes/NAME/starts-DATE/MODE-UNIT-share-ID.json`:
UNIT is `L<level>`, `W<week>` or `B<boss>`, DATE the date of the sheet's row, and ID the start of a hash of the lineup. A place in the
list would not do as a name: a newer list moves the places, and the planner tells start files apart by their names. The file holds the
team that `--teams share:N` (Primal Lord: `--start share:N`) starts from, N being `place`, where the lineup stood when the file was
made: the lists, the mapping on the roster and the squares are the functions of `tools.modes` and `tools.primal`. A lineup that does not
map on the roster, or that becomes the team of another file of its target once the missing heroes are replaced, is passed over and the
next one taken. `passed-over` in the folder keeps their IDs for the login, so that not every call reads every capture again.

The roster is the one of the sheet's `login_ms`, the newest login that goes to the PC, because the run there refuses a file with a hero
that its login lacks. When a capture holds a newer login than the sheet knows, the teams are of that one, and a line says so. A hire
counts as in a run of that day: judged now, for tomorrow at 00:00 UTC.

A Dream Realm level gets a start in any case, or its boss would have no run. With fewer than K shared lineups the examples
(`gamelab.learn.examples`: teams of other players, of the newest day with this boss) fill up to K, as
`MODE-UNIT-example-ID.json`, those with the most heroes that the account owns first. Their file names the `board` and the `date` in place
of `place`. A target without any file, one made by hand included, gets `MODE-UNIT-strongest.json`: the strongest heroes that its field
allows, on the lowest free squares and without an artifact. `kind` in each file is share, example or strongest.

A file that is there is kept: a run may have begun from it. So a newer list can bring a target to more than K files. It loads the hosted engine
for the configs, plays nothing and logs in nowhere. The last line is
`starts: W written, K kept; targets without a stored shared lineup: Z`, and when a target has no file from a shared lineup, of whatever
reason, ` (from examples E, the strongest heroes S, no start N)`; one that has only a file made by hand is in none of the three.
Exit 0 with that line; 1 without a sheet of today, a decoded pack or a battle of the account to build teams from; 2 bad use, an account that is not
registered or has no login in the captures, or a folder inside the repository.
"""
import argparse
import datetime
import hashlib
import itertools
import json
import sys
import time

from gamelab import accounts as registry
from gamelab.learn import examples as learn_examples
from gamelab.paths import InsideRepoError, ensure_outside_repo
from gamelab.server import codec
from gamelab.web import today as web_today
from tools import accounts, capture_coverage, info, lineup, modes, primal, primal_starts, today_sheet

SHARES = 3
STRONGEST = "strongest"
PASSED = "passed-over"  # without .json, so that no pattern for start files finds it
DAY = 86400


class _Stop(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def _refuse(text):
    raise _Stop(2, text)


def targets(rows):
    """[(date, mode, unit, battle group, row)] of the first two days; a row that is not worked out has none."""
    days, out = list(dict.fromkeys(r["date"] for r in rows))[:2], []
    for r in rows:
        if r["date"] not in days or "why" in r:
            continue
        if r["mode"] == "dream-realm":
            out += [(r["date"], r["mode"], f"L{b['level']}", b["boss"], r) for b in (r, r.get("next")) if b]
        elif r["mode"] == "dream-hunt":
            out.append((r["date"], r["mode"], f"W{r['week']}", r["group"], r))
        elif r["mode"] == "primal-lord":
            out.append((r["date"], r["mode"], f"B{r['boss']}", r["group"], r))
    return out


def stored(cfg, mode, group, row, fields):
    """The mode's list of stored shared lineups, whose N-th entry is `share:N`; [] when the store has none."""
    try:
        if mode == "dream-realm":
            bosses, _std = modes.read_dream_config(cfg, row["group"], 0)  # the season is asked for the levels' strength only
            return modes.dream_share_list([boss for boss, _rewards in bosses or ()], group)
        if mode == "dream-hunt":
            return modes.hunt_share_usable(modes.hunt_share_entries(None, modes.HUNT_SHARE_TYPE, group), len(fields))
        return primal_starts.share_entries(None, group)[0]
    except ValueError:  # its loaders' word for: no list
        return []


def examples(cfg, mode, group, out):
    """The rows of other players' teams for a Dream Realm boss; [] for another mode, without rows, and, with a line, when they cannot be read."""
    if mode != "dream-realm":
        return []
    try:
        return modes.dream_example_rows(argparse.Namespace(examples_file=None), cfg, group, out)
    except SystemExit as e:  # its word for a file that is no list of examples
        out(str(e.code))
        return []


def usable(field, roster, units):
    """The heroes of the roster that a field takes."""
    return {h: b for h, b in roster.items() if h not in field["npc"] and modes.allowed(h, field["limits"], units)}


def strongest(field, roster, gs, units):
    """The strongest heroes that the field takes, as a stored entry; without squares, so that `modes.hunt_place` gives them the lowest."""
    most = min(modes.hunt_max_heroes(field["limits"]) or modes.HUNT_TEAM_MAX, modes.HUNT_TEAM_MAX)
    heroes = sorted(usable(field, roster, units), key=lambda h: (-gs.get(h, 0), h))[:most]
    return {"units": [[1, [["hero", h, None, None] for h in heroes]]], "artifacts": [0]}


def start_doc(cfg, state, gs, mode, group, entry, fields, units):
    """The start file of one stored entry, with what was replaced in `notes`. ValueError when it does not map on the roster."""
    _data, tpl_self, roster, owned = state
    rule = modes.default_rule(cfg, group, {"dream-realm": modes.DreamScorer.MODE, "dream-hunt": modes.HUNT_MODE, "primal-lord": primal.MODE}[mode])
    if mode != "dream-hunt":  # one field: its limits hold for every hero, as in the mode's own climb
        roster = usable(fields[1], roster, units)
    if mode == "primal-lord":
        mapped = primal.share_start(entry, roster, gs, owned, fields, units, primal.config_pets(cfg, rule))
        spec, notes = [mapped["spec"]], [*mapped["notes"], mapped["pet"]]
    else:
        spec, notes = modes.hunt_share_spec(entry, roster, gs, owned, fields, units)
        notes = [f"field {f}: {text}" for f, text in notes]
    templates = modes.hunt_templates(cfg, tpl_self, rule, group, [h for heroes, *_rest in spec for h in heroes])
    teams = []
    for f, team in enumerate(spec, 1):
        (heroes, squares, artifact), more = modes.hunt_place(templates, fields, f, *team)
        teams.append({"heroes": list(heroes), "squares": list(squares), "artifact": artifact})
        notes += [f"field {f}: {text} (repaired)" for _f, text in more]
    if mode == "primal-lord":
        teams[0]["pet_squares"] = list(primal_starts.reserve_pets(mapped["pets"], teams[0]["squares"], fields[1]["free"]))
    return {"teams": teams, "notes": notes}


def ident(entry):
    """The ID of a stored lineup: its units on their squares and its artifacts, whatever its place in the list."""
    return hashlib.sha256(json.dumps([entry["units"], entry["artifacts"]]).encode()).hexdigest()[:8]


def same_start(doc):
    """What two files of one search start have in common: per field who stands where, in any order, the artifact, and the pet's squares."""
    def one(t):
        n = len(t["heroes"])
        return frozenset(zip(t["heroes"], t["squares"])), tuple(sorted(t["squares"][n:])), t["artifact"], tuple(t.get("pet_squares", ()))
    return [one(t) for t in doc["teams"]]


def there(path):
    """`same_start` of a file that is there; None when a person made it in a shape that cannot be compared."""
    try:
        return same_start(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def read_passed(path, login):
    """{MODE-UNIT: [the IDs of the lineups that were passed over]} for the login, {} without a usable file."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return {k: list(v) for k, v in doc["passed"].items()} if doc["login_ms"] == login else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def read_sheet(name, now):
    """The account's sheet of today. _Stop without one."""
    again = f"python -m tools.today sheet --acct {name}"
    doc, why = web_today.load(capture_coverage.main_work() / "today", name)
    if doc is None or doc["now"] < now // DAY * DAY:
        raise _Stop(1, f"{why or 'the sheet is of an earlier day'}: {again}")
    if doc["version"] != web_today.VERSION or "login_ms" not in doc:
        raise _Stop(1, f"the sheet is of an older version: {again}")
    return doc


def sheet_account(name, sheet, pool, out):
    """`tools.accounts.read_account` with the login that the sheet's plan is made for; with the newest one when none goes to the PC."""
    folder = sheet["login_folder"]
    try:
        acc = accounts.read_account(info.default_folders(), pool, codec.request_key(), acct=name,
                                    account_from="auto" if sheet["login_ms"] is None else [folder] if folder else "none")
    except ValueError as e:  # AccountError is one
        raise _Stop(2, str(e)) from None
    if sheet["login_ms"] not in (None, acc["user_ms"]):
        out(f"the teams are of the login of {lineup.ms_text(acc['user_ms'])}, not of the one that goes to the PC")
    return acc


def write(name, share, now, out=print):
    """Write the missing start files; the numbers of the last line: written, kept, targets without a stored lineup, and of the targets
    without a file from one (from examples, from the strongest heroes, without any file)."""
    sheet = read_sheet(name, now)
    root = ensure_outside_repo(capture_coverage.main_work() / "modes" / name)

    def file(target, end):
        date, mode, unit, _group, _row = target
        return root / f"starts-{date}" / f"{mode}-{unit}-{end}.json"

    def example_rows(target, over):
        return [r for r in examples(cfg, target[1], target[3], out) if ident(learn_examples.entry(r)) not in over]

    def there_are(target, end="*"):
        return sorted(file(target, "").parent.glob(file(target, end).name))
    todo = targets(sheet["rows"])
    if not todo:
        return 0, 0, 0, (0, 0, 0)
    lineup.need_hotupdate_pack("tools.starts write", _refuse)
    from gamelab.sim import host
    if not host.available():
        raise _Stop(1, "no decoded pack in the work folder (python -m tools.decode_pkg)")
    cfg = host.new_runtime()
    host.load(cfg)
    login = sheet["login_ms"] or sheet["newest_ms"]
    passed = {date: read_passed(root / f"starts-{date}" / PASSED, login) for date, *_rest in todo}
    written = kept = none = 0
    open_ = []  # [(target, its fields, [(ID, place, entry)], the example rows, None when not read)] that lack a file
    for t in todo:
        fields = modes.hunt_fields(cfg, t[3])
        entries, over = {}, passed[t[0]].get(f"{t[1]}-{t[2]}", ())
        for n, entry in enumerate(stored(cfg, t[1], t[3], t[4], fields), 1):
            entries.setdefault(ident(entry), (n, entry))
        none += not entries
        listed = [(key, *x) for key, x in entries.items() if key not in over]
        first = listed[:share]
        rows = example_rows(t, over) if len(first) < share else None
        fill = min(share - len(first), len({ident(learn_examples.entry(r)) for r in rows or ()}))
        filled = len({key for key in (ident(learn_examples.entry(r)) for r in rows or ()) if file(t, f"example-{key}").exists()})
        bare = t[1] == "dream-realm" and STRONGEST not in over and not there_are(t)
        if all(file(t, f"share-{key}").exists() for key, _n, _entry in first) and filled >= fill and not bare:
            kept += len(first) + fill + (not first and not fill and file(t, STRONGEST).exists())
        else:
            open_.append((t, fields, listed, rows))
    acc = sheet_account(name, sheet, host.pool(), out) if open_ else None  # it reads every capture
    units = modes.read_units(cfg)
    for t, fields, listed, rows in sorted(open_, key=lambda x: x[0][0]):  # by day: a hire that is over stays over
        date, mode, unit, group, _row = t
        accounts.leave_out_expired_hires(acc, max(now, modes.day_ts(datetime.date.fromisoformat(date))), cfg=cfg)
        try:
            state = modes.round_state(acc)
        except ValueError as e:  # NoTemplate is one
            raise _Stop(1, f"no battle of the account to build teams from: {e}") from None
        gs, got, over = {h.tid: h.gs for h in acc["user"].heroes}, 0, []
        seen = [there(p) for p in there_are(t)]
        tries = [("share", key, f"share:{n}", {"place": n}, entry) for key, n, entry in listed]

        def fillers():
            """The examples, read only when the shared lineups gave too few files."""
            found = [] if got == share else example_rows(t, passed[date].get(f"{mode}-{unit}", ())) if rows is None else rows
            more = [("example", ident(e), e["tag"], {"board": e["pos"], "date": found[0]["date"]}, e)
                    for e in (modes.dream_example_entries(found, state[2], usable(fields[1], state[2], units)) if found else ())]
            # another roster has another order: what is there counts first
            yield from sorted(more, key=lambda x: not file(t, f"example-{x[1]}").exists())
        for kind, key, words, where, entry in itertools.chain(tries, fillers()):
            if got == share:
                break
            path = file(t, f"{kind}-{key}")
            if path.exists():
                got, kept = got + 1, kept + 1
                continue
            try:
                doc = start_doc(cfg, state, gs, mode, group, entry, fields, units)
                if same_start(doc) in seen:
                    raise ValueError("its team is the one of another file")
            except ValueError as e:
                out(f"{date} {mode} {unit}: {words} is passed over: {e}")
                over.append(key)
                continue
            today_sheet.write(path, {**doc, "kind": kind, **where})
            seen.append(same_start(doc))
            got, written = got + 1, written + 1
        if mode == "dream-realm" and not there_are(t):
            try:
                doc = start_doc(cfg, state, gs, mode, group, strongest(fields[1], state[2], gs, units), fields, units)
                today_sheet.write(file(t, STRONGEST), {**doc, "kind": STRONGEST})
                written += 1
            except ValueError as e:
                out(f"{date} {mode} {unit}: no start from the strongest heroes: {e}")
                over.append(STRONGEST)
        if over:
            passed[date].setdefault(f"{mode}-{unit}", []).extend(over)
            today_sheet.write(root / f"starts-{date}" / PASSED, {"login_ms": login, "passed": passed[date]})
    rest = [t for t in todo if not there_are(t, "share-*")]
    from_examples = sum(bool(there_are(t, "example-*")) for t in rest)
    from_strongest = sum(file(t, STRONGEST).exists() and not there_are(t, "example-*") for t in rest)
    return written, kept, none, (from_examples, from_strongest, sum(not there_are(t) for t in rest))


def _number(text):
    if not (text.isascii() and text.isdigit() and int(text)):
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number of 1 or more")
    return int(text)


def main(argv, now=None, out=print):
    ap = argparse.ArgumentParser(prog="python -m tools.starts write", description=__doc__.splitlines()[0])
    accounts.add_argument(ap)
    ap.add_argument("--share", metavar="K", type=_number, default=SHARES, help=f"how many start files for each target (default {SHARES})")
    args = ap.parse_args(argv)
    if args.acct is None:
        ap.error("write needs --acct NAME")
    try:
        if args.acct not in registry.load():
            raise _Stop(2, f"{args.acct} is not registered: python -m tools.accounts list")
        written, kept, none, others = write(args.acct, args.share, int(time.time()) if now is None else now, out)
    except (_Stop, InsideRepoError, registry.AccountError) as e:
        print(f"starts: {e}", file=sys.stderr)
        return getattr(e, "code", 2)
    out(f"starts: {written} written, {kept} kept; targets without a stored shared lineup: {none}"
        + (" (from examples {}, the strongest heroes {}, no start {})".format(*others) if any(others) else ""))
    return 0
