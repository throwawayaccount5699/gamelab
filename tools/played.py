"""After-battle check: did the battle just played send the formation of a result file? (ENV-4 part 2, step P2-1)

    .venv/bin/python -m tools.played FOLDER [FOLDER ...] --acct NAME [--want FILE] [--mode 94]

Why: after a formation is played in the client, a session used to answer three questions by hand from the capture:
was the battle NAME's, did the client send the teams of the result file, and what did the server record. This reads
the capture folders once and prints the answers in at most 6 lines plus one per differing field. It reads the work
folder only, sends nothing, and never prints a uid, a hero id or an artifact id.

How (each READ IN CODE at the named place):
- A battle is a reply that holds a `msg.BtData` beside a `msg.BtOutput` (`tools.replay_battles.find_battles`), outside
  a `btrecord` path (another player's record), of `--mode`, with at least one own player; its account is the uid of
  `data.self.players[0]` (as `tools.modes.own_battles`). A battle with no own player is counted and skipped.
- The formation sent is what the server echoes in each round's `Input.self` (`tools.modes.recorded_team`). `--want`
  names a result file or a `--teams` file of `tools.modes`: its top-level `teams` list, one team per field.
- Mode 94 (Dream Hunt): the server's record of the attempt is `bossRace.autoBattle.record` of the same reply
  (`tools/modes.py` `hunt_play_battle`); the rounds' own entries are `out.ext.bossRace.entries`.
- `battleCD.leftTimes` of a `bossRace.openPanel` reply is the count as of `battleCD.lastRefreshTs`, not as of the
  reply. MEASURED: the stamp is the reply's UTC day start in
  replies after a battle of that day, and one day older in replies before the day's first battle. So the count
  is printed only when the stamp is 00:00 UTC of the reply's own day; else `not known`, with the reason.
- A panel reply carries no account. It gets the account of its stream (one `*_dn.bin`, one connection): the uid of
  the login reply read in that stream (`tools.accounts.reply_uid`) or of its own battles of `--mode`, when those name
  one uid. Only a reply of a stream that is NAME's counts for the attempts line; a stream of another account, or one
  with no login and no own battle, gives `not known` (as `tools.modes.newest_reply` reads only the account's folders).

The comparison, per field (round k against team k), gives problems from this fixed list:
- `heroes differ`: the hero sets differ;
- `hero squares differ`: a hero that both sides hold stands on another square;
- `extra-unit squares differ`: the squares after the heroes in the file against the recorded subordinate squares, as
  sorted lists;
- `artifact differs`: 0 and none are equal;
- `no round in the battle` (the file has more teams), `no team in the file` (the battle has more rounds).
A file team without `squares` is compared on heroes and artifact only.

ASSUMED: for a mode with a camp pet the pet squares are not compared (no pair of a result file and a battle of such a
mode was measured).

Schema: the newest hot-update schema set, else the base pack's (`gamelab.client.hosted.hot_update_pool`: some captured
modules exist only in the hot update). Key: `WORK/keys/request.key`. No environment variable is set. A path argument
may start with `WORK/`: `WORK/` is the main work folder, whatever `GAMELAB_WORK_DIR` says (`_work_arg`).

Exit codes: 0 the formation sent equals the file, or no `--want`; 1 no battle of the mode in the folders, or no
request key or pack; 2 usage, a missing or bad `--want`, a folder that is not a directory, a path inside the
repository, `--acct` missing or unknown; 13 the newest battle of the mode is not NAME's (the line names the other
account, or says `an unregistered account`); 25 the formation sent differs from the file.
"""
import argparse
import json
import sys
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import accounts as registry  # noqa: E402
from gamelab import paths  # noqa: E402
from tools import accounts, capture_coverage, lineup, modes, replay_battles  # noqa: E402

EXIT_NONE, EXIT_OTHER, EXIT_DIFFERS = 1, 13, 25
DAY = 86400
HEROES, HERO_SQ, SUB_SQ, ARTIFACT = ("heroes differ", "hero squares differ", "extra-unit squares differ",
                                     "artifact differs")
NO_ROUND, NO_TEAM = "no round in the battle", "no team in the file"

Battle = namedtuple("Battle", "ms order uid data out record")
Panel = namedtuple("Panel", "ms order left stamp uid name", defaults=(0,))


def _body(m, module, body):
    """`m.<module>.<body>` when the reply `m` is that one, else None."""
    if m.WhichOneof("reply") != module:
        return None
    inner = getattr(m, module)
    return getattr(inner, body) if inner.WhichOneof("body") == body else None


def read_events(folders, pool, key, mode, messages=lineup._messages, battles_of=replay_battles.find_battles):
    """(battles, panels, skipped) of one pass over each `*_dn.bin` of `folders`: the own battles of `mode` as `Battle`
    (reply time `svrMs`, read order, uid of the first own player, BtData, BtOutput, and `bossRace.autoBattle.record`
    when the reply is that one, else None), the `bossRace.openPanel` replies as `Panel` (reply time, read order,
    `battleCD.leftTimes`, `battleCD.lastRefreshTs`, the uid of its stream: the one uid of the stream's login
    replies and own battles of `mode`, None when it holds none or more than one; and last `battleCD.name`, the
    counter's `ParamCD` number, 0 when the reply has none), and the count of battles of the
    mode with no own player. A stream that does not read as a gate stream gives nothing."""
    battles, panels, skipped, n = [], [], 0, 0
    for d in folders:
        for stream in sorted(Path(d).glob("*_dn.bin")):
            got_b, got_p, got_s, k, uids = [], [], 0, n, set()
            try:
                for m in messages(stream, pool, key, "cs.Dn"):
                    if m.DESCRIPTOR.full_name != "cs.Dn":  # a push
                        continue
                    k += 1
                    uids.add(accounts.reply_uid(m))
                    auto, panel = _body(m, "bossRace", "autoBattle"), _body(m, "bossRace", "openPanel")
                    if panel is not None:
                        got_p.append((m.svrMs, k, panel.battleCD.leftTimes, panel.battleCD.lastRefreshTs,
                                      getattr(panel.battleCD, "name", 0)))
                    for path, data, out in battles_of(m):
                        if "btrecord" in path or data.mode != mode:
                            continue
                        if not len(data.self.players):
                            got_s += 1
                            continue
                        k += 1
                        record = auto.record if auto is not None and auto.HasField("record") else None
                        got_b.append(Battle(m.svrMs, k, data.self.players[0].uid, data, out, record))
            except Exception:  # not a gate stream (other hosts in the same capture; as `tools.modes.own_battles`)
                continue
            uids = {u for u in uids | {b.uid for b in got_b} if u}
            who = uids.pop() if len(uids) == 1 else None
            battles += got_b
            panels += [Panel(*p[:4], who, p[4]) for p in got_p]
            skipped += got_s
            n = k
    return battles, panels, skipped


def want_teams(path):
    """[(heroes tuple, squares tuple or None, artifact)] of the top-level `teams` list of a result or `--teams` file.
    ValueError, naming the reason and no id: a missing file, not JSON, no `teams` list, a team that is no object with
    a `heroes` list, a value that is not an integer, a hero listed twice, fewer `squares` than `heroes`."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"--want {path}: no such file")
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"--want {path}: not JSON") from None
    rows = doc.get("teams") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        raise ValueError(f"--want {path}: no top-level `teams` list")

    def whole(x):
        return isinstance(x, int) and not isinstance(x, bool)

    out = []
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict) or not isinstance(r.get("heroes"), list):
            raise ValueError(f"--want {path}: team {i}: expected an object with a `heroes` list")
        heroes, sq, art = r["heroes"], r.get("squares"), r.get("artifact", 0) or 0
        if sq is not None and not isinstance(sq, list):
            raise ValueError(f"--want {path}: team {i}: `squares` must be a list")
        if not all(whole(x) for x in heroes + (sq or [])) or not whole(art):
            raise ValueError(f"--want {path}: team {i}: ids and squares must be integers")
        if len(set(heroes)) != len(heroes):
            raise ValueError(f"--want {path}: team {i}: a hero is listed twice")
        if sq is not None and len(sq) < len(heroes):
            raise ValueError(f"--want {path}: team {i}: {len(sq)} squares for {len(heroes)} heroes")
        out.append((tuple(heroes), tuple(sq) if sq is not None else None, art))
    return out


def compare(rounds, teams):
    """One list of problems per field (empty: equal), for `rounds` the `tools.modes.recorded_team` tuples of the
    battle and `teams` the `want_teams` rows; as many fields as the longer of the two. The problems are the module's
    fixed list (docstring)."""
    fields = []
    for i in range(max(len(rounds), len(teams))):
        if i >= len(rounds):
            fields.append([NO_ROUND])
            continue
        if i >= len(teams):
            fields.append([NO_TEAM])
            continue
        heroes, hero_sq, sub_sq, _pets, art = rounds[i]
        want, squares, want_art = teams[i]
        problems = []
        if set(want) != set(heroes):
            problems.append(HEROES)
        if squares is not None:
            if any(h in hero_sq and hero_sq[h] != q for h, q in zip(want, squares)):
                problems.append(HERO_SQ)
            if sorted(squares[len(want):]) != sorted(sub_sq.values()):
                problems.append(SUB_SQ)
        if (art or 0) != (want_art or 0):
            problems.append(ARTIFACT)
        fields.append(problems)
    return fields


def _utc(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if ms else "time not known"


def _seconds(ms):
    return f"{ms / 1000:.3f}".rstrip("0").rstrip(".")


def result_lines(battle, mode):
    """The result line of `battle`, and for mode 94 the note line when its record and the sum of its rounds differ."""
    out = battle.out
    if mode != modes.HUNT_MODE:
        return [f"result {out.result}, damage {out.damage}"]
    entries = list(out.ext.bossRace.entries)
    summed = (sum(1 for e in entries if e.isKilled), sum(e.costMs for e in entries), sum(e.point for e in entries))
    rec = battle.record
    got = summed if rec is None else (rec.killCount, rec.totalCostMs, rec.totalPoint)
    mark = " (sum of the rounds)" if rec is None else ""
    lines = [f"result: {got[0]} kills, {_seconds(got[1])} s, {got[2]} points{mark}; seed {battle.data.seed}"]
    if rec is not None and entries and got != summed:
        lines.append("note: the record differs from the sum of its rounds")
    return lines


def attempts_line(battle, panels):
    """`free attempts left: L` from the newest panel reply after `battle` in a stream of the battle's account, when
    its counter's stamp is 00:00 UTC of that reply's day; else `not known`, with the reason."""
    after = [p for p in panels if (p.ms, p.order) > (battle.ms, battle.order)]
    if not after:
        return "free attempts left: not known (no panel reply after the battle)"
    after = [p for p in after if p.uid == battle.uid]
    if not after:
        return "free attempts left: not known (no panel reply after the battle is known to be the account's)"
    p = max(after, key=lambda p: (p.ms, p.order))
    day = p.ms // 1000 // DAY * DAY
    if p.stamp == day:
        return f"free attempts left: {p.left}"
    why = "an earlier day" if p.stamp < day else "not the reply's day start"
    return f"free attempts left: not known (the counter's stamp is {why})"


def report(battles, panels, skipped, n_folders, mode, name, uid, table, teams=None, out=print):
    """Print the lines of the check and return its exit code. `teams` is None without `--want`."""
    tail = f"; {skipped} with no own player skipped" if skipped else ""
    own = sum(b.uid == uid for b in battles)
    head = f"battles of mode {mode}: {len(battles)} in {n_folders} folders, {own} of {name}"
    if not battles:
        out(head + tail)
        return EXIT_NONE
    newest = max(battles, key=lambda b: (b.ms, b.order))
    out(f"{head}; newest {_utc(newest.ms)}{tail}")
    if newest.uid != uid:
        out(f"the newest battle of mode {mode} was played by {registry.label(table, newest.uid)}, not by {name}")
        return EXIT_OTHER
    code = 0
    if teams is not None:
        rounds = [modes.recorded_team(newest.out, k) for k in range(len(newest.out.rounds))]
        fields = compare(rounds, teams)
        out(f"sent = file: {sum(not f for f in fields)} of {len(fields)} fields")
        for i, problems in enumerate(fields, 1):
            if problems:
                out(f"  field {i}: {', '.join(problems)}")
        if any(fields):
            code = EXIT_DIFFERS
    for line in result_lines(newest, mode):
        out(line)
    if mode == modes.HUNT_MODE:
        out(attempts_line(newest, panels))
    return code


def _pool_key():
    from gamelab.client import hosted
    from gamelab.server import codec
    from gamelab.sim import host
    return hosted.hot_update_pool() or host.pool(), codec.request_key()


def _work_arg(text):
    """`text` as a path. A leading `WORK/` is the main work folder (`tools.capture_coverage.main_work`), whatever
    `GAMELAB_WORK_DIR` says: with the variable on the hot-update pack, `tools.accounts._folder_arg` names the pack.
    shortcut: one copy each in this module, tools/show.py and tools/info.py;
    `_folder_arg` keeps its meaning for the tools that use it."""
    p = Path(text)
    return capture_coverage.main_work().joinpath(*p.parts[1:]) if p.parts and p.parts[0] == "WORK" else p


def build_parser():
    ap = argparse.ArgumentParser(prog="python -m tools.played", description=__doc__.split("\n\n")[0])
    ap.add_argument("folders", metavar="FOLDER", nargs="+", type=_work_arg,
                    help="capture folders with *_dn.bin streams (WORK/captures/streams/<name>)")
    accounts.add_argument(ap)
    ap.add_argument("--want", metavar="FILE", type=_work_arg, default=None,
                    help='a result file or --teams file: {"teams": [{"heroes": [...], "squares": [...], '
                         '"artifact": id}]}')
    ap.add_argument("--mode", type=int, default=modes.HUNT_MODE, help="the battle mode (default 94, Dream Hunt)")
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    name, uid = accounts.resolve(ap, args.acct)
    for p in args.folders + ([args.want] if args.want is not None else []):
        if paths.repo_root_of(p.resolve()) is not None:
            ap.error(f"{p} is inside the repository: captures and result files live in the work folder")
    for d in args.folders:
        if not d.is_dir():
            ap.error(f"{d} is not a directory")
    teams = None
    if args.want is not None:
        try:
            teams = want_teams(args.want)
        except ValueError as e:
            ap.error(str(e))
    try:
        pool, key = _pool_key()
    except OSError:
        print("no decoded pack in the work folder (python -m tools.decode_pkg)", file=sys.stderr)
        return EXIT_NONE
    if key is None:
        print("no request key in the work folder (keys/request.key)", file=sys.stderr)
        return EXIT_NONE
    battles, panels, skipped = read_events(args.folders, pool, key, args.mode)
    return report(battles, panels, skipped, len(args.folders), args.mode, name, uid, registry.load(), teams)


if __name__ == "__main__":
    sys.exit(main())
