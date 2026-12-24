"""Which of the listed arena opponents is worth the most expected points (OPT-48).

    python -m tools.arena advise DIR [DIR ...] [--acct NAME] [--seeds K] [--show]
    python -m tools.arena advise --backtest [DIR ...] [--acct NAME] [--seeds K]

Why: a ticket is spent when the three opponents are drawn, so the only choice left is whom to attack. A win against a
stronger opponent pays more, so the answer is the highest expected points: chance x win points + (1 - chance) x loss
points. Each listed opponent is rebuilt from its list entry (`tools.arena`) and played, as listed, against the attack
team the account has saved for that opponent's map; the hosted engine plays it on held-out seeds (`tools.arena_odds`).
It is a comparison, not a search: the tool chooses no hero, square or artifact.

- The points: `gamelab.arena_points` (MEASURED, 64 of 64 recorded changes, `tools.arena census`).
- The team sent is the saved attack team of the map in 14 of 14 captured challenges (MEASURED, census). The login is the
  account's newest at or before the list, from every folder it owns; none before: the earliest after, and the line says so.
- A hero on two squares: which one is the subordinate is not known (`tools.arena`), so both placements are played on the
  same seeds and the lower chance is used.
- A DIR that holds another account's login, connection or battle is refused (exit 2) before any battle: its list and
  score would be mixed with the chosen account's team. One with no account evidence is used as given, with a line.
- An opponent that cannot be played keeps its line, with the reason by name and the chance it would need.
- Not modelled: resets, tier thresholds, weekly rewards, a buff week, the hall and promotion matches. The warning at the
  promotion limit rests on an assumption: that promotion matches open at that score is ASSUMED from the parameter's name.

The screen shows positions, relative scores, unit counts and points; `--show` adds names and the own score, for local use.
Results go to `<main work>/arena/results/advise-<UTC>.json`.

`--backtest` says whether to trust it, on every own attack with a recorded battle and every captured list: does each
attack replay on its own seed, does the chance on held-out seeds agree with the recorded result, and what were the picks
made and the advised picks worth. Nothing is fitted to these battles. Each battle has its own block of seeds, and no
seed of a recorded battle is played. Results: `backtest-<UTC>.json` beside the others.
"""
import contextlib
import datetime
import json
import sys
import time
from collections import Counter, namedtuple
from functools import lru_cache
from pathlib import Path

from gamelab import arena_points
from gamelab.paths import InsideRepoError, ensure_outside_repo
from tools import accounts, arena, arena_events, arena_odds, winprob

SEEDS, BACKTEST_SEEDS = 30, 10
EXPIRED = "saved team holds an expired hired hero"
HOST_ERROR = "host error"
Option = namedtuple("Option", "position rel units win loss p low high n errors placements reason error",
                    defaults=(None,))  # error: the type of its first host error
NOT_PLAYED, NOT_MATCHED, NO_ATTACK = ("no own score or login", "the attack matches no listed user (a robot or unknown)",
                                      "no attack recorded")  # why a list is left out of the back-test's points
Setup = namedtuple("Setup", "pool key name uid dirs results")
Side = namedtuple("Side", "reason msgs")  # msgs: [(placement label, serialized msg.BtMsg)]


def add_arguments(p):
    """The arguments of `tools.arena advise`."""
    p.add_argument("dirs", nargs="*", metavar="DIR", help="folders that hold the opponent list and the arena panel")
    p.add_argument("--seeds", type=winprob._range(1, 1000), metavar="K",
                   help=f"held-out seeds per battle (default {SEEDS}; {BACKTEST_SEEDS} with --backtest)")
    p.add_argument("--workers", type=winprob._range(1, 1024), metavar="N", help="processes (default: by cores and memory)")
    p.add_argument("--confidence", type=winprob._confidence, default=0.95, metavar="C",
                   help="of the chance's interval (default 0.95)")
    p.add_argument("--show", action="store_true", help="print opponent names and the own score (local use only)")
    p.add_argument("--backtest", action="store_true", help="check the advice against the recorded battles instead")
    accounts.add_argument(p)


def run(ap, args):
    """The `advise` command after parsing; returns the exit code."""
    if args.backtest:
        return backtest(args)
    if not args.dirs:
        ap.error("advise needs at least one DIR (or --backtest)")
    return advise(args)


# ---- pure: one opponent, and the screen ------------------------------------------------------------------------------

def option(position, own, entry, results, reason, confidence, error=None):
    """The `Option` of one list entry. `results` {placement label: [1 | 0 | None]}; the lowest chance counts. `reason`:
    why it was not played (then `results` is not read). `error`: the type of its first host error, for the screen."""
    user = entry.WhichOneof("body") == "user"
    score = entry.user.score if user else entry.robot.score
    formations = entry.user.formations if user else ()
    units = len(formations[0].slotUnits) if formations else None
    win, loss = arena_points.points(own, score)
    p = low = high = None
    n, errors, placements = 0, 0, []
    if reason is None:
        found = [(label, arena_odds.estimate(r, confidence)) for label, r in results.items()]
        errors = sum(e["errors"] for _, e in found)
        if len(found) == 2:
            placements = [(label, e["p"]) for label, e in found]
        if any(e["n"] == 0 for _, e in found):
            reason = HOST_ERROR
        else:
            worst = min((e for _, e in found), key=lambda e: (e["p"], e["low"]))
            p, low, high, n = worst["p"], worst["low"], worst["high"], worst["n"]
    return Option(position, score - own, units, win, loss, p, low, high, n, errors, placements, reason, error)


def worth(o, p=None):
    """The expected points of a simulated option, at its chance or at `p`."""
    return arena_points.worth(o.p if p is None else p, o.win, o.loss)


def choose(options):
    """`arena_points.choose` over the options."""
    return arena_points.choose([None if o.reason else (worth(o), worth(o, o.low), worth(o, o.high), o.p)
                                for o in options])


def _signed(x):
    return f"{round(x, 1) + 0.0:+.1f}"  # + 0.0: no "-0.0"


def _option_line(o, target, name):
    rel = f"{o.rel} above" if o.rel > 0 else f"{-o.rel} below" if o.rel < 0 else "level"
    head = f"{o.position}:" + (f" [{name}]" if name else "")
    pay = f"win {o.win:+d}, loss {o.loss:+d}"
    kind = f": {o.error}" if o.error else ""
    if o.reason:
        line = f"{head} {rel}; {pay}; not simulated ({o.reason}{kind})"
        if target is None:
            return line
        need = arena_points.needed_chance(o.win, o.loss, target)
        return line + ("; cannot match the pick" if need is None else f"; needs {need:.0%} to match the pick")
    line = (f"{head} {rel}; {o.units} units; {pay}; chance {o.p:.0%} ({o.low:.0%} to {o.high:.0%}, {o.n} battles); "
            f"worth {_signed(worth(o))}")
    if o.placements:
        a, b = (p for _, p in o.placements)
        line += f" [two squares possible: {a:.0%} and {b:.0%}; the lower is used]"
    if o.errors:
        line += f" [{o.errors} host errors{kind}]"
    return line


def advise_lines(header, options, pick, clear, warnings, show=None):
    """The screen, without the `battles:` line. `header`: `ms`, `tickets`, `resets` of the list, `login_ms` and
    `login_before`; `pick`: the index in `options` or None; `show`: ({position: name}, own score) or None."""
    names, own = show or ({}, None)
    drawn = datetime.datetime.fromtimestamp(header["ms"] / 1000, datetime.timezone.utc)
    first = f"list: {len(options)} opponents, drawn {drawn:%H:%M:%S} UTC"
    if header["tickets"] is not None:
        first += f"; tickets left {header['tickets']}"
    if header["resets"] is not None:
        first += f"; resets left {header['resets']}"
    if show:
        first += f"; own score {own}"
    minutes = abs(header["ms"] - header["login_ms"]) // 60000
    when = "before the list" if header["login_before"] else "after the list (none before)"
    out = [first, f"own team: saved attack team per map, login {minutes} min {when}"]
    target = None if pick is None else worth(options[pick])
    out += [_option_line(o, target, names.get(o.position)) for o in options]
    if pick is None:
        out.append("no opponent could be simulated")
    else:
        o = options[pick]
        out.append(f"attack {o.position}: expected {_signed(target)} points ({_signed(worth(o, o.low))} to "
                   f"{_signed(worth(o, o.high))})")
        if clear:
            out.append("clear: no other simulated opponent reaches that")
        else:
            high, j = max(((worth(x, x.high), -x.position) for i, x in enumerate(options)
                           if i != pick and not x.reason))
            out.append(f"close: {-j} could be worth up to {_signed(high)}; rerun with more --seeds")
    return out + [f"warning: {w}" for w in warnings]


# ---- reading and building --------------------------------------------------------------------------------------------

def _roots(work):
    """Every folder of the captures and the arena sessions of the work folder `work`."""
    return [p for root in (work / "captures" / "streams", work / "arena" / "sessions") if root.is_dir()
            for p in sorted(root.iterdir()) if p.is_dir()]


def setup(args):
    """The pack, the folders, the account and the results folder: a `Setup`, or the exit code after its message."""
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import capture_coverage, mode_smoke
    mode_smoke.use_hotupdate_pack()
    dirs = [Path(d) for d in args.dirs]
    missing = [str(d) for d in dirs if not d.is_dir()]
    if missing:
        print(f"not a folder: {', '.join(missing)}", file=sys.stderr)
        return 1
    work = capture_coverage.main_work()
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    try:
        results = ensure_outside_repo(work / "arena" / "results")
        with contextlib.redirect_stdout(sys.stderr):  # its line on folders left out is not part of the answer
            name, uid, dirs = arena.choose_account(args, dirs or _roots(work), pool, key, explicit=bool(args.dirs))
    except accounts.registry.AccountError as e:
        print(f"arena: {e}", file=sys.stderr)
        return 2
    except InsideRepoError as e:
        print(f"arena: {e}", file=sys.stderr)
        return 1
    if uid is None:
        print("no login (Dn_User) in the folders", file=sys.stderr)
        return 1
    if args.dirs and not arena_events.own_folders(dirs, uid, name, pool, key):
        return 2
    return Setup(pool, key, name, uid, dirs, results)


class Builder:
    """Builds the battles of list entries on one hosted runtime, which reads the config and plays nothing."""

    def __init__(self, pool):
        from gamelab.sim import host
        self.lua = host.new_runtime()
        host.load(self.lua)
        self.pool, self.cls = pool, arena.classes(pool)
        self.sub_of = arena.sub_lookup(self.lua)
        self.config_of = lru_cache(maxsize=None)(lambda group: arena.group_config(self.lua, group))
        self.days = accounts.hire_days(self.lua)

    def sides(self, listing, login):
        """[Side] of the entries of `listing` against the saved attack teams of `login`."""
        gone = set(accounts.expired_hires(login.user, listing.ms // 1000, self.days))
        cache = {}
        return [self._side(e, login.user, gone, cache) for e in listing.oppos]

    def _side(self, entry, user, gone, cache):
        try:
            u, (mode, field, scene, std), team, side, teams = arena.prepare(
                entry, user, self.pool, self.cls, self.config_of, self.sub_of, cache)
        except arena.Rebuild as r:
            return Side(r.reason, [])
        if any(s.unitKey.WhichOneof("body") == "player" and s.unitKey.player.hid in gone for s in team.slotUnits):
            return Side(EXPIRED, [])
        player = arena.oppo_player(u.btUser, self.cls)
        data = arena.arena_data(self.cls, mode, u.battleGroup, std, user.uid, 0, side, player)  # arena_odds sets the seed
        return Side(None, [(label, arena.arena_msg(self.cls, data, field, scene, team, t).SerializeToString())
                           for label, t in teams])


def write_result(folder, kind, doc):
    """`<kind>-<UTC>.json` in the results folder; returns its path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kind}-{datetime.datetime.now(datetime.timezone.utc):%Y%m%dT%H%M%SZ}.json"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, indent=1)
    return path


# ---- the advice for one list -----------------------------------------------------------------------------------------

def _with_account_logins(ev, s):
    """`ev` with the logins of every other folder the account owns."""
    from tools import capture_coverage
    have = {Path(d).resolve() for d in s.dirs}
    mine = accounts.account_dirs(_roots(capture_coverage.main_work()), s.uid, s.pool, s.key, out=lambda *a: None)
    more = [d for d in mine if Path(d).resolve() not in have]
    return ev._replace(logins=ev.logins + arena_events.read(more, s.pool, s.key).logins)


def _warnings(ev, li, own, login, before, limit):
    at, out = (li.ms, li.order), []
    if any((a.ms, a.order) > at for a in ev.attacks):
        out.append("a challenge follows this list: it was already played")
    panels = [p for p in ev.panels if (p.ms, p.order) < at]
    if panels and panels[-1].buffs:
        out.append(f"an arena buff is active ({panels[-1].buffs}): it was never captured and the chances ignore it")
    age = li.ms - login.ms
    if before and age > 24 * 3600 * 1000:
        out.append(f"the login is {age // 3600000} hours older than the list")
    if limit is not None and own >= limit:
        out.append("the own score is at or above the promotion limit: the point rule is ASSUMED there (and so is that "
                   "promotion matches open at that score)")
    return out


def advise(args):
    """The advice for the newest list of the DIRs; returns the exit code."""
    t0, k = time.monotonic(), args.seeds or SEEDS
    s = setup(args)
    if isinstance(s, int):
        return s
    ev = arena_events.read(s.dirs, s.pool, s.key)
    if not ev.lists:
        print("no opponent list in the folders", file=sys.stderr)
        return 1
    li = ev.lists[-1]
    own = arena_events.own_score_before(ev, li.ms, li.order)
    if own is None:
        print("no own score before the list (the capture must hold the arena panel)", file=sys.stderr)
        return 1
    ev = _with_account_logins(ev, s)
    login, before = arena_events.login_before(ev, s.uid, li.ms)
    if login is None:
        print("no login (Dn_User) for the account", file=sys.stderr)
        return 1
    b = Builder(s.pool)
    sides = b.sides(li, login)
    seeds = arena_odds.seed_block(0, k)
    msgs = [m for side in sides for _, m in side.msgs]
    failed = {}
    played = iter(enumerate(arena_odds.chances(msgs, [seeds] * len(msgs), workers=args.workers, errors=failed)))
    options = []
    for i, (e, side) in enumerate(zip(li.oppos, sides), 1):
        mine = [(label, *next(played)) for label, _ in side.msgs]
        texts = [text for _, at, _ in mine for text in failed.get(at, ())]
        options.append(option(i, own, e, {label: r for label, _, r in mine}, side.reason, args.confidence,
                              texts[0].split(":")[0] if texts else None))
    pick, clear = choose(options)
    warnings = _warnings(ev, li, own, login, before, arena_events.rules_config(b.lua)["promotion_limit"])
    header = dict(ms=li.ms, tickets=li.tickets, resets=li.resets, login_ms=login.ms, login_before=before)
    show = None
    if args.show:
        show = {i: e.user.uSummary.name for i, e in enumerate(li.oppos, 1) if e.WhichOneof("body") == "user"}, own
    for line in advise_lines(header, options, pick, clear, warnings, show):
        print(line)
    battles, seconds = len(msgs) * k, time.monotonic() - t0
    path = write_result(s.results, "advise", {
        "account": s.name, "seeds": seeds, "confidence": args.confidence, "list": header,
        "options": [o._asdict() for o in options], "pick": None if pick is None else options[pick].position,
        "clear": clear, "warnings": warnings, "host errors": sorted({t for ts in failed.values() for t in ts}), "battles": battles, "seconds": round(seconds, 1)})
    print(f"battles: {battles} in {seconds:.0f} s; result: {path}")
    return 0 if pick is not None and not any(o.errors for o in options) else 1


# ---- the back-test ---------------------------------------------------------------------------------------------------

def _battles(o, k):
    """The held-out battles behind an option: `k` per placement, none when it could not be built."""
    return k * max(1, len(o.placements)) if o.reason in (None, HOST_ERROR) else 0


def backtest_lines(score_ok, score_all, attacks, lists, k, rereads=0):
    """The eight lines, then one each, when not 0, for the picks made that could not be simulated, the lists left out of
    the points with the reasons, and the re-reads of an open list (`rereads`). `attacks`: dicts of `won`, `anchor_ok` and
    `results` (held-out, 1, 0 or None); `lists`: dicts of `played`, `login_before`, `options`, `pick` and `made` (1-based
    positions or None), `attacked` (a challenge followed) and `earned` (points of the pick made). The three sums of points are over the same lists: those
    played that have a pick made."""
    shares = []  # (recorded win, share of held-out wins or None)
    for a in attacks:
        seen = [r for r in a["results"] if r is not None]
        shares.append((a["won"], sum(seen) / len(seen) if seen else None))
    known = [(won, p) for won, p in shares if p is not None]
    sure = [(won, p) for won, p in known if p in (0, 1)]
    contested = [(won, p) for won, p in known if p not in (0, 1)]
    n, wins = len(attacks), sum(a["won"] for a in attacks)
    played = [li for li in lists if li["played"]]
    options = [o for li in played for o in li["options"]]
    battles = sum(len(a["results"]) for a in attacks) + sum(_battles(o, k) for o in options)
    errors = sum(r is None for a in attacks for r in a["results"]) + sum(o.errors for o in options)
    simulated = sum(not o.reason for o in options)
    picked = [li for li in played if li["made"] is not None]

    def value(li, which):
        o = li["options"][li[which] - 1] if li[which] is not None else None
        return worth(o) if o and not o.reason else 0
    at = [sum(li["pick"] == i for li in played) for i in (1, 2, 3)]
    out = [
        f"score rule: {score_ok} of {score_all} recorded score changes",
        f"own attacks with a recorded result: {n} ({wins} won); replayed on their own seed to the recorded result: "
        f"{sum(a['anchor_ok'] for a in attacks)} of {n}",
        f"held-out seeds: {k} a battle, {battles} battles, {errors} host errors",
        f"predicted favourite won {sum((p >= 0.5) == won for won, p in known)} of {n} (always-win guess: {wins} of {n})",
        f"sure calls: {len(sure)}, right {sum((p == 1) == won for won, p in sure)}; contested: {len(contested)}, won "
        f"{sum(won for won, _ in contested)}, expected {sum(p for _, p in contested):.1f}",
        f"captured lists: {len(lists)}, played {len(played)} ({len(options)} opponents: {simulated} simulated, "
        f"{len(options) - simulated} not); login before the list {sum(li['login_before'] for li in lists)} of "
        f"{len(lists)}",
        f"points: earned {sum(li['earned'] for li in picked):+d}; picks made expected "
        f"{_signed(sum(value(li, 'made') for li in picked))}; advised picks expected "
        f"{_signed(sum(value(li, 'pick') for li in picked))}; advised pick was the pick made in "
        f"{sum(li['pick'] == li['made'] for li in picked)} of {len(picked)}",
        f"advised position: 1st {at[0]}, 2nd {at[1]}, 3rd {at[2]}",
    ]
    lost = sum(bool(li["options"][li["made"] - 1].reason) for li in picked)
    if lost:
        out.append(f"picks made that could not be simulated: {lost}")
    why = Counter(NOT_PLAYED if not li["played"] else NOT_MATCHED if li["attacked"] else NO_ATTACK
                  for li in lists if not li["played"] or li["made"] is None)
    if why:
        out.append(f"lists left out of the points: {why.total()} ("
                   + ", ".join(f"{reason}: {n}" for reason, n in sorted(why.items())) + ")")
    if rereads:
        out.append(f"re-reads of an open list, counted once: {rereads}")
    return out


def _own_attacks(ev):
    """[(BtData, BtOutput)] of the own attacks with a recorded battle: the challenges, then the history's records. The
    seed names the battle, so one that is in both counts once."""
    found = {}
    for data, output in ([(a.data, a.output) for a in ev.attacks]
                         + [ev.records[p.battle_id] for p in ev.history if p.attack and p.battle_id in ev.records]):
        found.setdefault(data.seed, (data, output))
    return list(found.values())


def backtest(args):
    """The advice against every recorded own attack and every captured list; returns the exit code."""
    from tools import replay_battles
    t0, k = time.monotonic(), args.seeds or BACKTEST_SEEDS
    s = setup(args)
    if isinstance(s, int):
        return s
    ev, rereads = arena_events.without_rereads(arena_events.read(s.dirs, s.pool, s.key))
    win = arena_events.victory(s.pool)
    own_attacks = _own_attacks(ev)
    if not own_attacks and not ev.lists:
        print("nothing to back-test in the folders", file=sys.stderr)
        return 1
    b = Builder(s.pool)
    recorded = {d.seed for d, _ in own_attacks} | {d.seed for d, _ in ev.records.values()}
    msgs, seeds = [], []

    def add(msg, block):
        msgs.append(msg)
        seeds.append(block)
    for data, output in own_attacks:
        add(replay_battles.battle_msg(b.cls("msg.BtMsg"), data, output).SerializeToString(), [data.seed])
    for j in range(len(own_attacks)):
        add(msgs[j], arena_odds.seed_block(j, k, recorded))
    entry, plans = len(own_attacks), []  # the number of the next seed block; per list what was built
    for li in ev.lists:
        own = arena_events.own_score_before(ev, li.ms, li.order)
        login, before = arena_events.login_before(ev, s.uid, li.ms)
        sides = b.sides(li, login) if own is not None and login is not None else None
        plans.append((own, before, sides, [arena_odds.seed_block(entry + i, k, recorded) for i in range(len(li.oppos))]))
        entry += len(li.oppos)
        for side, block in zip(sides or (), plans[-1][3]):
            for _, m in side.msgs:
                add(m, block)
    failed = {}
    results = iter(arena_odds.chances(msgs, seeds, workers=args.workers, errors=failed))
    anchors = [next(results) for _ in own_attacks]
    attacks = [{"won": o.result == win, "anchor_ok": a == [int(o.result == win)], "results": next(results)}
               for (_, o), a in zip(own_attacks, anchors)]
    picks = {}  # id of a list -> (position, change) of the attack made from it
    for a in ev.attacks:
        found = arena_events.entry_of(ev, a)
        if found:
            picks[id(found[0])] = found[1], a.change.selfNewScore - a.change.selfOldScore
    lists, rows = [], []
    edges = [(li.ms, li.order) for li in ev.lists[1:]] + [(float("inf"), 0)]  # where the next list begins
    for li, edge, (own, before, sides, blocks) in zip(ev.lists, edges, plans):
        raw = [{label: next(results) for label, _ in side.msgs} for side in sides or ()]
        options = [option(i, own, e, r, side.reason, args.confidence)
                   for i, (e, side, r) in enumerate(zip(li.oppos, sides or (), raw), 1)]
        pick, _ = choose(options)
        made, earned = picks.get(id(li), (None, 0))
        lists.append({"played": sides is not None, "login_before": before, "options": options,
                      "pick": None if pick is None else pick + 1, "made": made, "earned": earned,
                      "attacked": any((li.ms, li.order) < (a.ms, a.order) < edge for a in ev.attacks)})
        rows.append({**lists[-1], "options": [o._asdict() for o in options], "ms": li.ms, "seeds": blocks,
                     "results": raw})
    c = arena_events.counts(ev, win)
    lines = backtest_lines(c["score_ok"], c["score_all"], attacks, lists, k, rereads)
    for line in lines:
        print(line)
    write_result(s.results, "backtest", {
        "account": s.name, "seeds": k, "confidence": args.confidence, "lines": lines,
        "not simulated": Counter(o.reason for li in lists for o in li["options"] if o.reason),
        "attacks": [{**a, "own seed": d.seed, "seeds": block}
                    for a, (d, _), block in zip(attacks, own_attacks, seeds[len(own_attacks):])],
        "lists": rows, "host errors": sorted({t for ts in failed.values() for t in ts}), "seconds": round(time.monotonic() - t0, 1)})
    errors = any(None in a["results"] for a in attacks) or any(o.errors for li in lists for o in li["options"])
    return 0 if c["score_ok"] == c["score_all"] and all(a["anchor_ok"] for a in attacks) and not errors else 1
