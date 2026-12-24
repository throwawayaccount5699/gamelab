"""Check the offline server's campaign-battle builders against the recorded exchanges (SRV-16).

    .venv/bin/python -m tools.check_stage

Why: the offline server must answer a campaign battle (`stage.startBattleRound`, `1143/2`) with the `msg.BtData` the
official server sent, and decide the result with the hosted engine on the round input the official server built. The
captures hold both, so each claim is counted over every recorded exchange ("N of M", never "it works"):

1. start replies: for every captured `stage.startBattleRound` reply, `gamelab.server.battle` rebuilds the `BtData`
   from the connection's latest login (`cs_common.Dn_User` with heroes seen earlier in it), the request's formation,
   the `Stage` row and the daily-buff rule at the reply's server time, with the reply's own seed, and compares the
   serialized bytes with the server's `roundData`. A difference names the top-level fields that differ.
2. input rounds: for every distinct recorded mode-17 battle (distinct by the bytes of its `BtData` and `BtOutput`),
   each round is rebuilt by `battle.input_round` from the server's echoed `Input` and the config (`oppoGs` of the
   server's round cleared before the comparison: MEASURED not to reach the outcome, and the count shows it again),
   and the engine's outcome on the rebuilt input is compared with its outcome on the server's own input.

3. end exchanges: for every captured `stage.endBattle`, the handlers of `gamelab.server.handlers.stage` run on a fake
   session whose account is the connection's latest login, the clock the latest start reply's `svrMs` and the seed
   its own. The exchange counts as answered as the server did when the start `roundData` equals the captured one and
   the end either raises the same error code (the server refused) or gives the same outcome, `data`, `arg`, `result`
   and `control` (the server accepted).
4. influenceID (LD-15): over the start replies that have a request and a `roundData` and are not errors, how many
   carry a non-zero `influenceID`, and how many of those, and of all such replies, are on a request with `isNewBattle`
   and not `isNoSaveFormation`. The gate is ASSUMED (LD-15): it is the guess the counts test, not a client fact.
5. influenceID by request (LD-15): the same replies split into cells of kind (new or retry battle) x formation (own, or
   record when `isNoSaveFormation`) x gap since the previous counted start of the same stage in the same connection
   (first, short or long against the campaign row's `DefeatTryTime`), each as non-zero of starts. "First" is the first
   start of that stage in that TCP stream (a reconnect or the next stage also counts as first); the gap is between the
   two start replies' server times (`svrMs`), so the unit of `DefeatTryTime` (seconds) and when the server's clock
   starts are ASSUMED.
6. request flags: whether the client's flags agree (`isNewBattle` with `attemptCnt == 1`, `isNoSaveFormation` with a
   non-empty `recordBtID`), whether a non-zero value is the row's `UpMax`, and where the reply carries a `RetryCD`.
   Neither line prints a config value. `--root DIR` counts the stream folders under DIR instead of the work folder's.

7. earlier starts (LD-15): the new own starts split by how many starts of the same uid and stage came before them (all
   connections, in `svr_ms` order), with stages first started inside the captures apart from the rest; and how many of
   those starts six rules for a defeat-try level (ASSUMED shapes) predict exactly. Rules and counts only, no stage.

It prints counts only: no uid, stage, seed or hero. The hosted engine needs the hot-update pack the device runs
(LD-12), so without `GAMELAB_WORK_DIR` it switches to `afk-work-hotupdate` as `tools.records` and `tools.stage_pngs`
do; the captures stay in the main work folder (`afk-work/captures/streams`, which the hot-update folder lacks).
Exit code 0 when no start reply differs in anything but `influenceID` and every outcome is the same; 1 otherwise, and
with a named reason when the pack, the key or the captures are missing.
"""
import hashlib
import os
import sys
from collections import Counter, namedtuple
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# One start reply: its request (`cs_common.Up_StartBattleRound`, None when none matches), the server's `roundData`,
# whether the reply is an error, the server's time in ms and whether the reply carries a `RetryCD`.
Start = namedtuple("Start", "up data error svr_ms retry_cd", defaults=(False,))


def differing_fields(a, b):
    """Sorted names of the top-level fields in which messages `a` and `b` differ ("(unknown fields)" when only the
    bytes do)."""
    fa, fb = {f.name: v for f, v in a.ListFields()}, {f.name: v for f, v in b.ListFields()}
    names = sorted(n for n in set(fa) | set(fb) if fa.get(n) != fb.get(n))
    return names or ["(unknown fields)"]


def count_starts(events, build):
    """Counter of the start replies in `events`, in order: ("connection", None) resets the login, ("login", user)
    sets it, ("start", Start) is compared. `build(user, up, svr_ms, seed)` returns the rebuilt `BtData` or None.
    Keys: total, equal, influence (differs only in `influenceID`), other (anything else, also no `build`), error,
    no_request, no_login. The second value is the Counter of differing field names over the "other" ones."""
    c, names, user = Counter(), Counter(), None
    for kind, x in events:
        if kind == "connection":
            user = None
        elif kind == "login":
            user = x
        elif kind == "start":
            c["total"] += 1
            if x.error:
                c["error"] += 1
            elif x.up is None:
                c["no_request"] += 1
            elif user is None:
                c["no_login"] += 1
            else:
                mine = build(user, x.up, x.svr_ms, x.data.seed)
                if mine is not None and mine.SerializeToString(deterministic=True) == x.data.SerializeToString(deterministic=True):
                    c["equal"] += 1
                elif mine is not None and differing_fields(mine, x.data) == ["influenceID"]:
                    c["influence"] += 1
                else:
                    c["other"] += 1
                    names.update(["(not built)"] if mine is None else differing_fields(mine, x.data))
    return c, names


def count_influence(events):
    """Counter over the ("start", Start) events in `events` that are not errors and have a request and a `roundData`.
    Keys: replies (every one counted), nonzero (`influenceID` != 0), gate (`up.isNewBattle` and not
    `up.isNoSaveFormation`; ASSUMED, LD-15), nonzero_gate (both)."""
    c = Counter()
    for kind, x in events:
        if kind != "start" or x.error or x.up is None or x.data is None:
            continue
        nz = x.data.influenceID != 0
        gate = bool(x.up.isNewBattle and not x.up.isNoSaveFormation)
        c["replies"] += 1
        c["nonzero"] += nz
        c["gate"] += gate
        c["nonzero_gate"] += nz and gate
    return c


def influence_text(c):
    return (f"influenceID: {c['nonzero']} of {c['replies']} start replies non-zero; {c['nonzero_gate']} of "
            f"{c['nonzero']} of those on a new battle that saves its formation; {c['gate']} of {c['replies']} "
            f"starts are such")


CELL_ORDER = [(k, f, g) for k in ("new", "retry") for f in ("own", "record") for g in ("first", "short", "long", "later")]


def count_cells(events, try_time, up_max=None):
    """Counter over the same replies as `count_influence`. Keys: ("cell", (kind, formation, gap)) starts and ("nz",
    cell) non-zero ones; n (replies), flag_new (`isNewBattle` equals `attemptCnt == 1`), flag_save
    (`isNoSaveFormation` equals a non-empty `recordBtID`), nonzero, at_max (non-zero and `up_max`), new, new_cd,
    retry, retry_cd (replies with a `RetryCD`). Gap: first when no earlier counted start of the stage since the last
    ("connection", None); then short when the `svr_ms` difference is under `try_time` seconds, long when not or, with
    `try_time` None, later."""
    c, last = Counter(), {}
    for kind, x in events:
        if kind == "connection":
            last = {}
            continue
        if kind != "start" or x.error or x.up is None or x.data is None:
            continue
        up, stage = x.up, x.up.arg.stageID
        if stage not in last:
            gap = "first"
        elif try_time is None:
            gap = "later"
        else:
            gap = "short" if x.svr_ms - last[stage] < try_time * 1000 else "long"
        last[stage] = x.svr_ms
        cell = ("new" if up.isNewBattle else "retry", "record" if up.isNoSaveFormation else "own", gap)
        nz = x.data.influenceID != 0
        c["n"] += 1
        c[("cell", cell)] += 1
        c[("nz", cell)] += nz
        c["flag_new"] += bool(up.isNewBattle) == (getattr(up, "attemptCnt", 0) == 1)
        c["flag_save"] += bool(up.isNoSaveFormation) == bool(getattr(up, "recordBtID", ""))
        c["nonzero"] += nz
        c["at_max"] += nz and up_max is not None and x.data.influenceID == up_max
        c["new" if up.isNewBattle else "retry"] += 1
        c["new_cd" if up.isNewBattle else "retry_cd"] += bool(x.retry_cd)
    return c


def cells_text(c, try_time):
    parts = [f"{' '.join(cell)} {c[('nz', cell)]} of {c[('cell', cell)]}" for cell in CELL_ORDER if c[("cell", cell)]]
    text = "influenceID by request (non-zero of starts): " + ("; ".join(parts) if parts else "none")
    return text + ("" if try_time is not None else " (no campaign row: gaps not split)")


def flags_text(c, has_row=True):
    n = c["n"]
    upmax = (f"{c['at_max']} of {c['nonzero']}" if has_row else "no campaign row")
    return (f"request flags: isNewBattle equals attemptCnt == 1 in {c['flag_new']} of {n}; isNoSaveFormation equals a "
            f"non-empty recordBtID in {c['flag_save']} of {n}; non-zero influenceID equals the campaign row's UpMax in "
            f"{upmax}; RetryCD on {c['new_cd']} of {c['new']} new-battle replies and "
            f"{c['retry_cd']} of {c['retry']} retries")


def influence_row(eng):
    """(`DefeatTryTime` in seconds (ASSUMED unit), `UpMax`) of the `RedInfluenceModeParam` row of the campaign mode, read
    from the runtime of `eng` (a `battle.Engine`); None when the table or the row is missing."""
    from gamelab.server import battle
    try:
        r = eng._runtime().eval("""function(mode)
          local ok, t = pcall(ed.getDataTable, 'RedInfluenceModeParam')
          if not ok or t == nil then return nil end
          for _, row in pairs(t) do
            if row.BattleMode == mode then return row.DefeatTryTime, row.UpMax end
          end
          return nil
        end""")(battle.STAGE_MODE)
    except Exception as e:  # a Lua error leaves the engine mid-call: start a new runtime next time
        if type(e).__name__ != "LuaError":
            raise
        eng._lua = None
        return None
    return (r[0], r[1]) if r and r[0] is not None and r[1] is not None else None

def influence_params(eng):
    """`DefeatTryNum`, `DefeatTryTime`, `DefeatTryUpMax` and `UpMax` of the campaign mode's `RedInfluenceModeParam` row
    as a dict, read from the runtime of `eng`; None when the table or the row is missing or a column is."""
    from gamelab.server import battle
    names = ("DefeatTryNum", "DefeatTryTime", "DefeatTryUpMax", "UpMax")
    try:
        r = eng._runtime().eval("""function(mode)
          local ok, t = pcall(ed.getDataTable, 'RedInfluenceModeParam')
          if not ok or t == nil then return nil end
          for _, row in pairs(t) do
            if row.BattleMode == mode then return row.DefeatTryNum, row.DefeatTryTime, row.DefeatTryUpMax, row.UpMax end
          end
          return nil
        end""")(battle.STAGE_MODE)
    except Exception as e:  # a Lua error leaves the engine mid-call: start a new runtime next time
        if type(e).__name__ != "LuaError":
            raise
        eng._lua = None
        return None
    if not r or any(v is None for v in r) or r[0] <= 0:
        return None
    return dict(zip(names, r))


RULES = ("no level", "per try (floor)", "per try (nearest)", "per try (ceil)", "all at DefeatTryNum",
         "one step per DefeatTryNum")


def predictions(k, params):
    """The six rules' predicted levels (ASSUMED shapes, LD-15) after `k` earlier starts, in the order of `RULES`, from
    exact fractions of the row's `DefeatTryNum` N, `DefeatTryUpMax` D and `UpMax` U."""
    from fractions import Fraction
    n, d, u = (Fraction(str(params[x])) for x in ("DefeatTryNum", "DefeatTryUpMax", "UpMax"))
    v = k * u * d / n
    return (0, min(u, v.__floor__()), min(u, (v + Fraction(1, 2)).__floor__()), min(u, v.__ceil__()),
            (u * d).__floor__() if k >= n else 0, min(u, ((k // n) * d).__floor__()))


def count_tries(events, params):
    """Counter over the counted starts (not an error, with a request and a `roundData`) of all connections, in order of
    `svr_ms`, ties by read order. A start's uid is its connection's latest login (`.uid`, else the login itself; None
    before one). k is the number of earlier counted starts of the same uid and stage, whatever their flags. A stage is
    entered in the captures when at its first counted start an earlier one of the uid is on `stageID - 1`. Only new
    battles that save their formation are put in a cell: ("cell", c) and ("nz", c) with c "before" (stage not entered
    in the captures) or k; K is the number on entered stages and ("fit", i) how many of them rule i of `RULES` (with
    `params`, else none) predicts."""
    user, rows = None, []
    for kind, x in events:
        if kind == "connection":
            user = None
        elif kind == "login":
            user = x
        elif kind == "start" and not x.error and x.up is not None and x.data is not None:
            rows.append((x.svr_ms, len(rows), getattr(user, "uid", user), x))
    c, seen = Counter(), {}
    for _, _, uid, x in sorted(rows, key=lambda r: r[:2]):
        stage = x.up.arg.stageID
        k = seen.get((uid, stage), 0)
        if not k:
            seen[(uid, "entered", stage)] = (uid, stage - 1) in seen
        seen[(uid, stage)] = k + 1
        if not (x.up.isNewBattle and not x.up.isNoSaveFormation):
            continue
        entered = seen[(uid, "entered", stage)]
        cell = k if entered else "before"
        c[("cell", cell)] += 1
        c[("nz", cell)] += x.data.influenceID != 0
        if entered:
            c["K"] += 1
            if params:
                for i, p in enumerate(predictions(k, params)):
                    c[("fit", i)] += p == x.data.influenceID
    return c


def tries_text(c):
    cells = ["before"] + sorted(k[1] for k in c if isinstance(k, tuple) and k[0] == "cell" and k[1] != "before")
    parts = [f"{'entered before the captures' if k == 'before' else f'{k} earlier'} {c[('nz', k)]} of {c[('cell', k)]}"
             for k in cells if c[("cell", k)]]
    return ("influenceID by earlier starts of the stage (new own starts, non-zero of starts): "
            + ("; ".join(parts) if parts else "none"))


def fit_text(c, has_row=True):
    if not has_row:
        return "rule fit: no campaign row"
    k = c["K"]
    return (f"rule fit over {k} new own starts on stages entered in the captures: "
            + "; ".join(f"{name} {c[('fit', i)]}" for i, name in enumerate(RULES)))


def start_text(c):
    n = c["influence"]
    text = (f"start replies: {c['equal']} of {c['total']} equal the server's roundData; "
            f"{n} {'differs' if n == 1 else 'differ'} only in influenceID; {c['other']} differ otherwise")
    for key, label in (("error", "with an error reply"), ("no_login", "with no login before them"),
                       ("no_request", "with no request")):
        if c[key]:
            text += f"; {c[key]} {label}"
    return text


def count_inputs(battles, rebuild, outcome):
    """Counter over the distinct `(key, data, output)` of `battles` (a repeated key is counted once; `seen` counts
    the repeats). `rebuild(data, output)` returns (rounds, all rounds equal the server's) or None when the config
    cannot rebuild it; `outcome(data, output, rounds)` is True when the engine gives the same outcome on the rebuilt
    input as on the server's, False when not, and may raise (counted in `error`, as not the same).
    Keys: total, rebuilt (equal), same, error, seen."""
    c, keys = Counter(), set()
    for key, data, out in battles:
        if key in keys:
            c["seen"] += 1
            continue
        keys.add(key)
        c["total"] += 1
        got = rebuild(data, out)
        if got is not None and got[1]:
            c["rebuilt"] += 1
        try:
            if got is not None and outcome(data, out, got[0]):
                c["same"] += 1
        except Exception:  # an engine error on one battle is a count, not the end of the run
            c["error"] += 1
    return c


def input_text(c):
    text = (f"input rounds: {c['rebuilt']} of {c['total']} rebuilt equal the server's (oppoGs cleared); "
            f"{c['same']} of {c['total']} same engine outcome as on the server's input")
    return text + (f"; {c['error']} engine errors" if c["error"] else "")


def failed(starts, inputs, ends):
    """True when the run is not clean. One rule for starts and ends: an exchange is replayed only with a login before
    it, so one with none is counted apart (`no_login`), is not a failure and is not an answered one. A start that is
    an error reply is `error`, never `no_login`; an end with no login is `no_login` even when the server refused it.
    Failed: a start that differs otherwise; an end with a login before it not answered as the server did
    (`same != total - no_login`); an end whose login was known and lost (`lost`); nothing replayed (no start, or no
    end with a login); an input round not rebuilt equal to the server's or with another engine outcome."""
    replayed = ends["total"] - ends["no_login"]
    return bool(starts["other"] or not starts["total"] or not replayed or ends["same"] != replayed or ends["lost"]
                or not inputs["total"] or inputs["same"] != inputs["total"] or inputs["rebuilt"] != inputs["total"])


_FOLDER_LOGINS = {}


def folder_logins(folder, pool, key):
    """[(svrMs, Dn_User)] of every login reply in the `*_dn.bin` of `folder`, by server time (the way
    `tools.lineup.scan_captures` pairs logins across connections; a login is a `Dn_User` with heroes in a reply)."""
    from tools import lineup
    if folder not in _FOLDER_LOGINS:
        rows = []
        for dn in sorted(Path(folder).glob("*_dn.bin")):
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                if m.DESCRIPTOR.full_name == "cs.Dn":
                    rows += [(m.svrMs, u) for u in lineup._find(m, "cs_common.Dn_User") if len(u.heroes)]
        _FOLDER_LOGINS[folder] = sorted(rows, key=lambda r: r[0])
    return _FOLDER_LOGINS[folder]


def open_connection(dn, pool, key):
    """(replies, carried, expects) of one downstream stream. `carried` is the login a connection that opens with a
    `conn:reconnect` reply inherits: the latest login of its capture folder with a server time not after that reply
    (None otherwise: a connection that opens with no login reply and no reconnect starts mid-connection). `expects` is
    true when a login is known for the connection: it has a `conn:login` or `conn:sdkLogin` reply, or `carried`."""
    from tools import lineup
    msgs = [m for m in lineup._messages(dn, pool, key, "cs.Dn") if m.DESCRIPTOR.full_name == "cs.Dn"]
    conn = [(m.conn.WhichOneof("body"), m.svrMs) for m in msgs if m.WhichOneof("reply") == "conn"]
    carried = None
    if conn and conn[0][0] == "reconnect":
        carried = next((u for ms, u in reversed(folder_logins(dn.parent, pool, key)) if ms <= conn[0][1]), None)
    return msgs, carried, bool(carried is not None or {"login", "sdkLogin"} & {k for k, _ in conn})


def read_events(dn, up, pool, key):
    """The events of `count_starts` for one connection (one `_dn.bin` and its `_up.bin`): frames that do not open or
    parse, control frames and pushes are skipped (tools.lineup._messages)."""
    from tools import lineup
    ups = {}
    for m in lineup._messages(up, pool, key, "cs.Up"):
        if m.WhichOneof("req") == "stage" and m.stage.WhichOneof("body") == "startBattleRound":
            ups[m.cliSeq] = m.stage.startBattleRound
    msgs, carried, expects = open_connection(dn, pool, key)
    yield "connection", expects
    if carried is not None:
        yield "login", carried
    for m in msgs:
        for u in lineup._find(m, "cs_common.Dn_User"):
            if len(u.heroes):
                yield "login", u
        if m.cliSeq not in ups:
            continue
        if m.HasField("error"):
            yield "start", Start(ups[m.cliSeq], None, True, m.svrMs)
        elif m.WhichOneof("reply") == "stage" and m.stage.WhichOneof("body") == "startBattleRound":
            yield "start", Start(ups[m.cliSeq], m.stage.startBattleRound.roundData, False, m.svrMs,
                                 m.stage.startBattleRound.HasField("RetryCD"))


# One end exchange: the latest start before it (its request, server time and `roundData`), the end request's payload,
# the server's error code (None when it accepted) and its inner `Dn_EndBattle` (None on an error).
End = namedtuple("End", "start_up start_ms start_data payload code reply")


def read_ends(dn, up, pool, key):
    """The events of `count_ends` for one connection: ("connection", whether a login is known for it, `open_connection`), ("login", user) and ("end", End) for each
    reply to a `stage.endBattle` that has a start reply before it (an end with none is skipped: nothing to replay)."""
    from tools import lineup
    ups, start_ups, latest = {}, {}, None
    for m in lineup._messages(up, pool, key, "cs.Up"):
        if m.WhichOneof("req") == "stage":
            kind = m.stage.WhichOneof("body")
            if kind == "endBattle":
                ups[m.cliSeq] = m.stage.endBattle.SerializeToString()
            elif kind == "startBattleRound":
                start_ups[m.cliSeq] = m.stage.startBattleRound
    msgs, carried, expects = open_connection(dn, pool, key)
    yield "connection", expects
    if carried is not None:
        yield "login", carried
    for m in msgs:
        for u in lineup._find(m, "cs_common.Dn_User"):
            if len(u.heroes):
                yield "login", u
        kind = m.stage.WhichOneof("body") if m.WhichOneof("reply") == "stage" else None
        if m.cliSeq in start_ups and kind == "startBattleRound" and not m.HasField("error"):
            latest = (start_ups[m.cliSeq], m.svrMs, m.stage.startBattleRound.roundData)
        elif m.cliSeq in ups and latest is not None:
            if m.HasField("error"):
                yield "end", End(*latest, ups[m.cliSeq], int(m.error.code), None)
            elif kind == "endBattle":
                yield "end", End(*latest, ups[m.cliSeq], None, m.stage.endBattle)


def count_ends(events, answer):
    """Counter over the end exchanges in `events` (as `count_starts`: "connection" resets the login). `answer(user,
    end)` returns "accepted" or "refused" when the handlers answered as the server did, None when not (it may
    raise: counted as not). An end with no login before it is `no_login` whether or not the server refused it (it is
    not answered); `lost` counts those on a connection whose login is known (the event's value is true): a login
    that was in the captures and did not reach the end. Keys: total, same, accepted, refused, no_login, lost."""
    c, user, expects = Counter(), None, False
    for kind, x in events:
        if kind == "connection":
            user, expects = None, bool(x)
        elif kind == "login":
            user = x
        elif kind == "end":
            c["total"] += 1
            if user is None:
                c["no_login"] += 1
                c["lost"] += expects
                continue
            try:
                got = answer(user, x)
            except Exception:  # a handler error on one exchange is a count, not the end of the run
                got = None
            if got:
                c["same"] += 1
                c[got] += 1
    return c


def end_text(c):
    text = (f"end exchanges: {c['same']} of {c['total']} answered as the server did "
            f"({c['accepted']} accepted with the server's outcome, {c['refused']} refused with the server's code)")
    if c["no_login"]:
        text += f"; {c['no_login']} with no login before them ({c['lost']} of them on a connection with a known login)"
    return text


def read_battles(dn, pool, key):
    """(key, BtData, BtOutput) of each recorded mode-17 battle of one downstream stream; a stream that cannot be read
    to the end gives what came before the failure."""
    from tools import replay_battles
    try:
        for _, _, d, o in replay_battles.battles_in(dn, pool, key):
            if d.mode == 17:
                yield hashlib.sha256(d.SerializeToString(deterministic=True) + b"\0"
                                     + o.SerializeToString(deterministic=True)).hexdigest(), d, o
    except Exception:  # a frame of another host in the same capture
        return


def _switch_to_hotupdate():
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)


def main(argv=None):
    argv = list(argv or [])
    if argv and (len(argv) != 2 or argv[0] != "--root"):
        print("tools.check_stage takes no arguments but --root DIR", file=sys.stderr)
        return 1
    _switch_to_hotupdate()
    from gamelab.paths import WORK_DIR_NAME, main_checkout
    from gamelab.server import battle, codec
    from gamelab.sim import host
    from tools import replay_battles
    if not host.available():
        print(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)", file=sys.stderr)
        return 1
    key = codec.request_key()
    if key is None:
        print("no request key in the work folder's keys/ (LD-9)", file=sys.stderr)
        return 1
    streams = Path(argv[1]) if argv else main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
    dns = sorted(d for s in sorted(streams.glob("*")) if s.is_dir() for d in s.glob("*_dn.bin"))
    if not dns:
        print(f"no captures: {streams} holds no *_dn.bin", file=sys.stderr)
        return 1
    pool, eng = host.pool(), battle.Engine()
    cls = eng.cls

    def build(user, up, svr_ms, seed):
        row = eng.stage(up.arg.stageID)
        if row is None or not len(up.fields):
            return None
        player = battle.player_set(cls, user, up.fields[0].self, eng.buffs(row, svr_ms // 1000))
        return battle.bt_data(cls, battle.STAGE_MODE, seed, row[0], row[1], user.uid, player)

    def events():
        for dn in dns:
            up = dn.with_name(dn.name.replace("_dn", "_up"))
            yield from read_events(dn, up, pool, key)

    evs = list(events())
    starts, fields = count_starts(evs, build)
    print(start_text(starts))
    if fields:
        print("fields that differ otherwise: " + ", ".join(f"{n} x{k}" for n, k in sorted(fields.items())))

    def rebuild(data, out):
        look = eng.field(data.groupID)
        if look is None or look[0] != 1:
            return None
        rounds, equal = [], True
        for r in out.rounds:
            mine = battle.input_round(cls, r.Input, r.Input.self, look[1], look[2], look[3])
            theirs = type(r.Input).FromString(r.Input.SerializeToString())
            theirs.ClearField("oppoGs")
            equal = equal and mine.SerializeToString(deterministic=True) == theirs.SerializeToString(deterministic=True)
            rounds.append(mine)
        return rounds, equal

    def outcome(data, out, rounds):
        mine = battle.bt_msg(cls, data, rounds)
        theirs = replay_battles.battle_msg(cls("msg.BtMsg"), data, out)
        return (replay_battles.outcome_of_engine(eng.run(mine))
                == replay_battles.outcome_of_engine(eng.run(theirs)))

    inputs = count_inputs((b for dn in dns for b in read_battles(dn, pool, key)), rebuild, outcome)
    print(input_text(inputs))

    from gamelab.server import registry
    from gamelab.server.handlers import stage

    team = Counter()  # handler-built input round from the client's own formation vs the server's echoed Input

    def team_round(end):
        upe = cls("cs_common.Up_EndBattle").FromString(end.payload)
        row = eng.stage(end.start_up.arg.stageID)
        look = eng.field(row[0])
        mine = battle.input_round(cls, upe.rounds[0], end.start_up.fields[0].self, look[1], look[2], look[3])
        for r in end.reply.endBattle.output.rounds:
            theirs = type(r.Input).FromString(r.Input.SerializeToString())
            theirs.ClearField("oppoGs")
            team["total"] += 1
            team["equal"] += mine.SerializeToString(deterministic=True) == theirs.SerializeToString(deterministic=True)

    def answer(user, end):
        if end.reply is not None:
            team_round(end)
        ses = type("Session", (), {})()
        ses.store = {"battles": stage.Battles(eng, {"user": user}, clock=lambda: end.start_ms / 1000,
                                              seed=lambda: end.start_data.seed, battle_id=lambda: "0" * 20)}
        start = cls("cs_common.Dn_StartBattleRound").FromString(
            stage.start_battle_round(ses, {"payload": end.start_up.SerializeToString()}))
        if start.roundData.SerializeToString(deterministic=True) != end.start_data.SerializeToString(deterministic=True):
            return None
        try:
            mine = cls("stage.Dn_EndBattle").FromString(stage.end_battle(ses, {"payload": end.payload})).endBattle
        except registry.Refuse as e:
            return "refused" if end.code is not None and e.code == end.code else None
        if end.code is not None:
            return None
        a, b = mine, end.reply.endBattle
        same = (replay_battles.outcome_of_proto(a.output) == replay_battles.outcome_of_proto(b.output)
                and a.data == b.data and a.arg == b.arg and a.result == b.result
                and a.output.control == b.output.control)
        return "accepted" if same else None

    def end_events():
        for dn in dns:
            yield from read_ends(dn, dn.with_name(dn.name.replace("_dn", "_up")), pool, key)

    ends = count_ends(end_events(), answer)
    print(end_text(ends) + f"; input round from the client's formation equal {team['equal']} of {team['total']}")
    print(influence_text(count_influence(evs)))
    row = influence_row(eng)
    cells = count_cells(evs, row[0] if row else None, row[1] if row else None)
    print(cells_text(cells, row[0] if row else None))
    print(flags_text(cells, row is not None))
    params = influence_params(eng)
    tries = count_tries(evs, params)
    print(tries_text(tries))
    print(fit_text(tries, params is not None))
    bad = failed(starts, inputs, ends)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
