"""Win probability of a saved winner, with an interval, and the expected attempts it implies (OPT-46).

    .venv/bin/python -m tools.winprob starts

Why: a saved winner's "k of 3" is not a win rate, because the search chose the team on those same seeds. The honest estimate plays the saved inputs on held-out seeds. That is only a model of a real attempt if the server's
seed is what decides an attempt, so step 1 (`starts`) checks it on the captures: every captured
`stage.startBattleRound` reply carries a `BtData` whose `seed` is new for each start (32 of 32 distinct; MEASURED), and the hosted engine on that seed, with the client's formation, should predict what followed: an
accepted `stage.endBattle` after a win, and no accepted end after a loss. That a start with no end is a lost attempt
is ASSUMED.

Steps of the item in this module: `starts` (the check above), the statistics and the seed scheme (pure functions),
and `teams` (the default command, one process): for each saved lineup result of `WORK/lineup` that the history store
can replay (`tools.recheck.select` and `team_rows`), the team is anchored (its stored battle is rebuilt through
`history_replay.replay_seeds` and must hash to its stored input), then played on `--seeds` fresh seeds, and the wins,
the Clopper-Pearson interval and the expected attempts are written to `WORK/winprob/<same stem>.json`. It is
report-only: nothing is written to `WORK/lineup`, `WORK/share` or the history store (opened `mode=ro`). The round is built with the call the stage handler makes
(`gamelab.server.battle.input_round` and `bt_msg`), from the start request's first formation and the config's field.
The streams, the key and the pack are read as `tools.check_stage.main` reads them (hot-update pack when
`GAMELAB_WORK_DIR` is unset, captures in the main work folder). Output is counts only: no uid, stage, seed or hero.
Exit code 0 when the counts are printed and something was counted, 1 otherwise (with the reason named).
"""
import argparse
import contextlib
import hashlib
import math
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from types import SimpleNamespace
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

WIN = 1  # `BtOutput.result` of a win (the saved winners' own score)


# ---- step 1: the host predicts captured attempts -------------------------------------------------------------------

def followed_by(ends):
    """{start `svr_ms`: "win" | "refused"} from `check_stage.End` tuples. An end with a reply (`reply` not None) is
    "win", one without is "refused"; with two ends for one start, "win" wins."""
    out = {}
    for e in ends:
        kind = "refused" if e.reply is None else "win"
        if out.get(e.start_ms) != "win":
            out[e.start_ms] = kind
    return out


def count_predictions(rows, play):
    """Counter over `rows`, a list of `(followed, backstage, item)`: `followed` is "win", "refused" or "none", and
    `backstage` whether the start's own `BtData` is backstage. `item` None is a start that cannot be played (no
    request or no `data`): counted in "apart", not played. `play(item, ults)` returns the engine's `result` (a win is
    `WIN`) and may raise; a raise counts as not agreeing ("error" for the "auto" setting).
    Keys: total (played rows), apart, win, refused, none, backstage, agree ("auto"), agree_backstage, agree_win,
    agree_loss, error. A start agrees when a predicted win followed an accepted end, or a predicted loss followed a
    refused end or none."""
    c = Counter()
    for followed, backstage, item in rows:
        if item is None:
            c["apart"] += 1
            continue
        c["total"] += 1
        c[followed] += 1
        c["backstage"] += bool(backstage)
        for ults, key in (("auto", "agree"), ("backstage", "agree_backstage")):
            try:
                won = play(item, ults) == WIN
            except Exception:  # a host error on one start is a count, not the end of the run
                c["error"] += ults == "auto"
                continue
            if won == (followed == "win"):
                c[key] += 1
                if ults == "auto":
                    c["agree_win" if won else "agree_loss"] += 1
    return c


def starts_text(c):
    """The three lines `starts` prints (plus a fourth when some starts were not played)."""
    t, a, r, n = c["total"], c["win"], c["refused"], c["none"]
    lines = [f"captured stage starts: {t}; followed by an accepted end {a}, a refused end {r}, no end {n}; "
             f"backstage {c['backstage']}",
             f"host on the start's own seed: {c['agree']} of {t} captured stage starts give what followed "
             f"(wins {c['agree_win']} of {a}, losses {c['agree_loss']} of {r + n}); errors {c['error']}",
             f"same result with ults backstage: {c['agree_backstage']} of {t}"]
    if c["apart"]:
        lines.insert(1, f"not played (no request or no data): {c['apart']}")
    return lines


def read_rows(dns, pool, key):
    """`(followed, backstage, item)` rows, in capture order, for `count_predictions`: the starts of `dns` from
    `check_stage.read_events` that are not errors, and what followed from `check_stage.read_ends`. `item` is the
    start `(data, up)` or None when the start has no request or no `data`."""
    from tools import check_stage
    evs, ends = [], []
    for dn in dns:
        up = dn.with_name(dn.name.replace("_dn", "_up"))
        evs.extend(check_stage.read_events(dn, up, pool, key))
        ends.extend(x for k, x in check_stage.read_ends(dn, up, pool, key) if k == "end")
    after = followed_by(ends)
    rows = []
    for kind, s in evs:
        if kind != "start" or s.error:
            continue
        ok = s.up is not None and s.data is not None
        rows.append((after.get(s.svr_ms, "none"), bool(s.data.isBackstage) if s.data is not None else False,
                     (s.data, s.up) if ok else None))
    return rows


def starts(argv_root=None, out=print, err=None):
    """Run `starts`. Returns the exit code."""
    from tools import check_stage
    err = err or (lambda m: print(m, file=sys.stderr))
    check_stage._switch_to_hotupdate()
    from gamelab.paths import WORK_DIR_NAME, main_checkout
    from gamelab.server import battle, codec
    from gamelab.sim import host
    if not host.available():
        err(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
        return 1
    key = codec.request_key()
    if key is None:
        err("no request key in the work folder's keys/ (LD-9)")
        return 1
    root = Path(argv_root) if argv_root else main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
    dns = sorted(d for s in sorted(root.glob("*")) if s.is_dir() for d in s.glob("*_dn.bin"))
    if not dns:
        err(f"no captures: {root} holds no *_dn.bin")
        return 1
    eng = battle.Engine()
    cls = eng.cls
    rows = read_rows(dns, host.pool(), key)

    def play(item, ults):
        data, up = item
        look = eng.field(data.groupID)
        if look is None or look[0] != 1 or not len(up.fields):
            raise ValueError("start cannot be rebuilt")
        rnd = battle.input_round(cls, cls("msg.BtInputRound")(roundID=1), up.fields[0].self, look[1], look[2], look[3])
        try:
            return host.run(eng._runtime(), host.lua_shape(battle.bt_msg(cls, data, [rnd])), ults=ults).get("result", 0)
        except Exception:
            eng._lua = None  # a Lua error leaves the engine mid-battle: load a new runtime next time
            raise

    c = count_predictions(rows, play)
    if not c["total"]:
        err("no captured stage start could be played")
        return 1
    for line in starts_text(c):
        out(line)
    return 0


# ---- step 2: statistics and seeds (pure) ---------------------------------------------------------------------------

def _check_count(k, n):
    if isinstance(k, bool) or isinstance(n, bool) or not isinstance(k, int) or not isinstance(n, int):
        raise ValueError("k and n must be integers")
    if n < 1 or k < 0 or k > n:
        raise ValueError(f"need 0 <= k <= n and n >= 1, got k={k}, n={n}")


def _terms(n, p, lo, hi):
    """math.fsum of the binomial probabilities of lo..hi at success probability p (0 < p < 1)."""
    lp, lq = math.log(p), math.log1p(-p)
    base = math.lgamma(n + 1)
    return math.fsum(math.exp(base - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq)
                     for i in range(lo, hi + 1))


def _bisect(f, target, increasing):
    """The p in (0, 1) at which monotone `f` crosses `target`."""
    a, b = 0.0, 1.0
    for _ in range(60):
        m = (a + b) / 2
        if (f(m) < target) == increasing:
            a = m
        else:
            b = m
    return (a + b) / 2


def clopper_pearson(k, n, confidence=0.95):
    """Exact two-sided interval (low, high) for `k` wins in `n` fixed trials. Closed forms at k = 0 and k = n,
    otherwise bisection on the binomial tail (the lower bound has P(X >= k) = alpha/2, the upper P(X <= k) = alpha/2)."""
    _check_count(k, n)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 < confidence < 1:
        raise ValueError(f"confidence must be strictly between 0 and 1, got {confidence!r}")
    half = (1 - confidence) / 2
    low = 0.0 if k == 0 else half ** (1 / n) if k == n else _bisect(lambda p: _terms(n, p, k, n), half, True)
    high = 1.0 if k == n else 1 - half ** (1 / n) if k == 0 else _bisect(lambda p: _terms(n, p, 0, k), half, False)
    return low, high


def attempts(k, n, low, high):
    """(expected attempts n/k or None at k = 0, the lower end 1/high, the upper end 1/low or None at low = 0)."""
    return (n / k if k else None, 1 / high if high else None, 1 / low if low else None)


def fresh_seeds(n, exclude=()):
    """The first `n` seeds of the scheme: seed i is the first 4 bytes, big-endian, of sha256("winprob:<i>"), skipping
    values below 2, repeats and `exclude`. Deterministic, no `random`, no clock; a longer list starts with a shorter."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        raise ValueError(f"n must be a non-negative integer, got {n!r}")
    seen, out, i = set(exclude), [], 0
    while len(out) < n:
        s = int.from_bytes(hashlib.sha256(f"winprob:{i}".encode()).digest()[:4], "big")
        i += 1
        if s >= 2 and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def estimate(results, confidence=0.95):
    """The estimate from per-seed `results`: a win is `WIN`, an error is None (left out of n and counted), anything
    else a loss. Returns a dict with n, wins, errors and, when n >= 1, p, low, high and attempts; p, low, high and
    attempts are None when n is 0."""
    errors = sum(r is None for r in results)
    played = [r for r in results if r is not None]
    n, k = len(played), sum(r == WIN for r in played)
    out = dict(n=n, wins=k, errors=errors, p=None, low=None, high=None, attempts=None)
    if n:
        low, high = clopper_pearson(k, n, confidence)
        out.update(p=k / n, low=low, high=high, attempts=attempts(k, n, low, high))
    return out


# ---- step 4: the teams command, one process ------------------------------------------------------------------------

SCHEME = "sha256(winprob:i) first 4 bytes big-endian, skipping values below 2, repeats and the result's own seeds"
OK_KINDS = ("same", "differ", "result")  # anchor verdicts after which a seed may be played
BANDS = ((0, 0.25), (0.25, 0.5), (0.5, 0.75), (0.75, 1.0))


def identity(w):
    """A team's identity in a result file (order, slots, artifact, level) as a JSON-ready dict."""
    return {"order": list(w["order"]), "slots": None if w["slots"] is None else list(w["slots"]),
            "artifact": w["artifact"], "level": w["level"]}


def band_counts(estimates):
    """Counter-like dict over the estimates with a p: "0", the four quarters (low inclusive) and "1"."""
    out = {"0": 0, "0-0.25": 0, "0.25-0.5": 0, "0.5-0.75": 0, "0.75-1": 0, "1": 0}
    for e in estimates:
        if e["p"] is None:
            continue
        if e["p"] == 0:
            out["0"] += 1
        elif e["p"] == 1:
            out["1"] += 1
        else:
            lo, hi = next(b for b in BANDS if b[0] <= e["p"] < b[1])
            out[f"{lo:g}-{hi:g}"] += 1
    return out


def team_record(w, anchor, recorded, confidence, server=()):  # noqa: D417
    """The file record of one team: identity, saved wins, anchor, per-seed results `recorded` ([[seed, result,
    damage]], all of them) and the estimate over all of them. `server` (the results on server-issued seeds, kept apart
    and never in the estimate) is added as `server_seeds` when there are any."""
    e = estimate([r[1] for r in recorded], confidence)
    rec = {**identity(w), "saved_wins": w["wins"], "anchor": anchor, "seeds": recorded, "n": e["n"], "wins": e["wins"],
           "errors": e["errors"], "confidence": confidence, "p": e["p"], "low": e["low"], "high": e["high"],
           "attempts": None if e["attempts"] is None else list(e["attempts"])}
    if server:
        rec["server_seeds"] = sorted(server)
    return rec


def file_confidence(doc, default):
    """The file-level `confidence`: the one value every team record carries, "mixed" when they differ (a record the
    run did not select keeps its own), `default` when there is no record."""
    seen = {r.get("confidence") for st in doc["stages"].values() for r in st.get("teams", []) if isinstance(r, dict)}
    return default if not seen else next(iter(seen)) if len(seen) == 1 else "mixed"


def recorded_server(rec):
    """The `[seed, result, damage]` list a record holds under `server_seeds` ([] when missing or malformed)."""
    got = rec.get("server_seeds") if isinstance(rec, dict) else None
    ok = isinstance(got, list) and all(isinstance(r, list) and len(r) == 3 for r in got)
    return got if ok else []


def team_key(x):
    """A hashable key of a team's identity, from a winner or from a record of a result file."""
    return (tuple(x.get("order") or ()), None if x.get("slots") is None else tuple(x["slots"]), x.get("artifact"),
            x.get("level"))


def _same_identity(rec, w):
    return all(rec.get(k) == v for k, v in identity(w).items())


def write_json(path, doc):
    """Write `doc` to `path` atomically (temp file in the folder, then os.replace), utf-8, `\n` newlines. Returns False
    without writing when the file already holds exactly these bytes."""
    import json
    import os
    text = json.dumps(doc, indent=1) + "\n"
    path = Path(path)
    if path.is_file() and path.read_bytes() == text.encode("utf-8"):
        return False
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
    return True


def load_doc(path, engine, pack):
    """(doc, why): the saved record of one result file when it can be reused (same engine digest, pack hash and seed
    scheme), else (None, "missing" | "corrupt" | "engine or pack")."""
    import json
    if not Path(path).is_file():
        return None, "missing"
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict) or not isinstance(doc["stages"], dict):
            raise TypeError("stages")
    except (OSError, ValueError, KeyError, TypeError):
        return None, "corrupt"
    if (doc.get("engine_digest"), doc.get("pack_hash"), doc.get("seed_scheme")) != (engine, pack, SCHEME):
        return None, "engine or pack"
    return doc, None


def reusable(rec, w, anchor_key, exclude):
    """The recorded `[seed, result, damage]` list of the record `rec` when it is this team's, anchored on the same
    battle and made of the first seeds of the scheme (a prefix of what `fresh_seeds` gives), else None."""
    if not isinstance(rec, dict) or not _same_identity(rec, w) or (rec.get("anchor") or {}).get("key") != anchor_key:
        return None
    seeds = rec.get("seeds")
    if not isinstance(seeds, list) or any(not (isinstance(r, list) and len(r) == 3) for r in seeds):
        return None
    if [r[0] for r in seeds] != fresh_seeds(len(seeds), exclude):
        return None
    return seeds


def _range(lo, hi, kind=int):
    def conv(text):
        try:
            n = kind(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"not a number: {text}")
        if not (lo <= n <= hi):
            raise argparse.ArgumentTypeError(f"must be {lo} to {hi}")
        return n
    return conv


def _confidence(text):
    try:
        c = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text}")
    if not 0 < c < 1:
        raise argparse.ArgumentTypeError("must be strictly between 0 and 1 (0.95, not 95)")
    return c


def compare(pairs):
    """Generated against server-issued seeds. `pairs` is [(wins_s, n_s, wins_g, n_g)], one per team. Per team p is the
    pooled rate and z = (g rate - s rate) / sqrt(p (1 - p) (1/n_s + 1/n_g)); a team with p of 0 or 1 says nothing and is
    left out. The pooled z is sum(wins_g - n_g p) / sqrt(sum(n_s n_g p (1 - p) / (n_s + n_g))). Returns (teams compared,
    pooled z, chi-square = sum of z squared, teams with |z| > 2)."""
    num = den = chi = 0.0
    used = outside = 0
    for ws, ns, wg, ng in pairs:
        if not ns or not ng:
            continue
        p = (ws + wg) / (ns + ng)
        if p <= 0 or p >= 1:
            continue
        v = p * (1 - p)
        z = (wg / ng - ws / ns) / math.sqrt(v * (1 / ns + 1 / ng))
        num += wg - ng * p
        den += ns * ng * v / (ns + ng)
        chi += z * z
        outside += abs(z) > 2
        used += 1
    return used, (num / math.sqrt(den) if used else 0.0), chi, outside


def read_server_seeds(root=None, err=None):
    """The distinct `BtData.seed` found in the gate streams of the main work folder's captures
    (`replay_battles.capture_streams`): the recorded battles (`battles_in`) and the `roundData` of the stage start
    replies (`check_stage.read_events`); 87 distinct on the plan's captures (MEASURED: 58 from battles, 32 from start
    replies, 3 in both), sorted; None, with the reason given to `err`, when the pack, the key or the captures are missing
    or a stream cannot be read. The pool is built only when there are gate streams."""
    from gamelab.paths import WORK_DIR_NAME, main_checkout
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import check_stage, replay_battles
    err = err or (lambda m: print(m, file=sys.stderr))
    if not host.available():
        err(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
        return None
    key = codec.request_key()
    if key is None:
        err("no request key in the work folder's keys/ (LD-9)")
        return None
    root = Path(root) if root else main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
    if not root.is_dir():
        err(f"no captures: {root} is not a folder of capture folders")
        return None
    try:
        gate = replay_battles.capture_streams(root, key)[0]
        pool, seeds = (host.pool() if gate else None), set()
        for folder, num, dn in gate:
            if dn.is_file():
                seeds.update(d.seed for _, _, d, _ in replay_battles.battles_in(dn, pool, key))
                up = dn.with_name(dn.name.replace("_dn", "_up"))  # and the `roundData` of the start replies
                seeds.update(x.data.seed for k, x in check_stage.read_events(dn, up, pool, key)
                             if k == "start" and x.data is not None)
    except SystemExit as e:
        err(str(e))
        return None
    except Exception as e:  # named, never swallowed
        err(f"reading the captures failed: {type(e).__name__}")
        return None
    if not seeds:
        err(f"no recorded battle in the gate streams under {root}")
        return None
    return sorted(seeds)


def teams_parser():
    ap = argparse.ArgumentParser(prog="tools.winprob", description="Win probability of saved winners (report only)")
    ap.add_argument("--dir", help="saved results folder (default: <work>/lineup)")
    ap.add_argument("--history", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    ap.add_argument("--out", help="folder of the result files (default: <work>/winprob)")
    ap.add_argument("--min-wins", type=_range(0, 10 ** 9), default=1, help="teams with at least this many saved wins (1)")
    ap.add_argument("--stage", type=int, action="append", default=[], help="only this stage (repeatable)")
    ap.add_argument("--limit", type=_range(1, 10 ** 9), help="only the first N selected results that have a team")
    ap.add_argument("--teams", type=_range(1, 10 ** 9), help="only the best N teams of each result")
    ap.add_argument("--seeds", type=_range(1, 10000), default=30, help="fresh seeds per team (default 30, at most 10000)")
    ap.add_argument("--confidence", type=_confidence, default=0.95, help="interval level, between 0 and 1 (0.95)")
    ap.add_argument("--partial", action="store_true",
                    help="only teams whose saved wins are below their number of search seeds")
    ap.add_argument("--server-seeds", action="store_true",
                    help="also play every distinct seed of the recorded battles; kept apart, never in the estimate")
    ap.add_argument("--root", help="with --server-seeds: folder of capture folders (default: the main work folder's)")
    ap.add_argument("--workers", type=_range(1, 1024), help="processes, one saved result per task (default: "
                    "GAMELAB_WORKERS, else cores and memory as tools.lineup)")
    ap.add_argument("--rerun", action="store_true", help="play again even when the file already has the seeds")
    ap.add_argument("--plan", action="store_true", help="count what would be played, play and write nothing")
    ap.add_argument("--verbose", action="store_true", help="one line per result")
    return ap


def play_result(db, t):
    """Estimate every matched team of one saved result (`t`, a plain dict so a worker process can take it): reuse what
    the result's record already holds, replay the anchors and the missing seeds through `replay_seeds`, and return the
    stage's new team records with the counts of this result: records, played, reused, errors, unmatched, not_replayed
    ({kind: n}), est (one estimate per team), pairs (`compare`'s input) and excluded (the server-issued seeds left out
    because they are the result's own search seeds)."""
    from tools import history_replay
    seed_list, pack, confidence = t["seed_list"], t["pack"], t["confidence"]
    own = set(seed_list)
    server = [s for s in t["server"] if s not in own]  # the search chose the team on its own seeds: not held out
    records = {team_key(r): r for r in t["records"] if isinstance(r, dict)}
    need = fresh_seeds(t["seeds"], exclude=seed_list)
    r = dict(played=0, reused=0, errors=0, unmatched=0, not_replayed={}, est=[], pairs=[],
             excluded=len(t["server"]) - len(server))
    todo_of, items, here = {}, [], []
    for w, verdict, rows in t["row"]:
        if verdict != "matched":
            r["unmatched"] += 1
            continue
        anchor = rows[0]
        old = records.get(team_key(w))
        have = None if t["rerun"] or old is None else reusable(old, w, anchor["battle_key"], seed_list)
        have = have or []
        srv_have = [x for x in recorded_server(old) if x[0] not in own] if have else []  # kept, the flag or not
        missing = [s for s in need if s not in {x[0] for x in have}]
        srv_missing = [s for s in server if s not in {x[0] for x in srv_have}]
        if not missing and have and not srv_missing:
            r["reused"] += len(need) + len(server)
            here.append((w, anchor, have, old["anchor"]["kind"], srv_have))
        elif anchor["pack_hash"] != pack:
            r["not_replayed"]["other pack"] = r["not_replayed"].get("other pack", 0) + 1
        else:
            items.append((anchor, missing + srv_missing))
            todo_of[anchor["battle_key"]] = (w, have, srv_have, len(missing))
    if items:
        for row, kind, _, _, outcomes in history_replay.replay_seeds(SimpleNamespace(db=db), items):
            w, have, srv_have, n_gen = todo_of[row["battle_key"]]
            r["played"] += 1 + len(outcomes)
            r["errors"] += sum(o[1] is None for o in outcomes)
            if kind not in OK_KINDS:
                r["not_replayed"][kind] = r["not_replayed"].get(kind, 0) + 1
                continue
            new = [[o[0], o[1], o[2]] for o in outcomes]
            here.append((w, row, have + new[:n_gen], kind, srv_have + new[n_gen:]))
    for w, anchor, recorded, kind, srv in here:
        by_seed = {x[0]: x for x in recorded}
        recorded = [by_seed[s] for s in fresh_seeds(len(by_seed), seed_list) if s in by_seed]
        srv_by = {x[0]: x for x in srv}
        records[team_key(w)] = team_record(w, {"key": anchor["battle_key"], "kind": kind}, recorded, confidence,
                                           srv_by.values())
        r["est"].append(estimate([by_seed[s][1] for s in need if s in by_seed], confidence))
        if t["server_seeds"]:
            s_res = [srv_by[s][1] for s in server if s in srv_by and srv_by[s][1] is not None]
            g_res = [by_seed[s][1] for s in need if s in by_seed and by_seed[s][1] is not None]
            r["pairs"].append((sum(x == WIN for x in s_res), len(s_res), sum(x == WIN for x in g_res), len(g_res)))
    r["records"] = list(records.values())
    return r


_DB = {}


def _work(t):
    """One task of the pool (or of the single process): `play_result` on a read-only connection to the store (one per
    process). A raise fails this result only: it comes back as {"error": the exception's type}."""
    import sqlite3
    try:
        if t["db"] not in _DB:
            _DB[t["db"]] = sqlite3.connect(t["db"], uri=True)
        return play_result(_DB[t["db"]], t)
    except Exception as e:
        return {"error": type(e).__name__}


def teams(argv=None, out=print, err=None):
    """Run `teams`. Returns the exit code (0 every selected team estimated; 1 a team not matched, anchor not replayed
    or without an estimate; 2 a usage error, a missing folder or store, a `--stage` with no saved result, an `--out`
    that is refused)."""
    import os
    import sqlite3
    err = err or (lambda m: print(m, file=sys.stderr))
    args = teams_parser().parse_args(argv)
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)
    from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir
    from tools import history, lineup, recheck, run_cost
    folder = ensure_outside_repo(Path(args.dir)) if args.dir else work_dir("lineup")
    if not folder.is_dir():
        err(f"no saved results folder: {folder}")
        return 2
    path = history.history_dir(args.history, cli=True) / "battles.db"
    if not path.is_file():
        err(f"no history store: {path}")
        return 2
    try:
        dest = ensure_outside_repo(Path(args.out).expanduser()) if args.out else work_dir("winprob")
    except InsideRepoError as e:
        err(str(e).splitlines()[0])
        return 2
    dest = dest.resolve()
    for label, base in (("saved results", folder.resolve()), ("history", path.parent.resolve()),
                        ("share", work_dir("share").resolve())):
        if dest == base or base in dest.parents:
            err(f"--out {dest} is inside the {label} folder {base}: refusing to write there")
            return 2
    if dest.exists() and not dest.is_dir():
        err(f"--out {dest} is not a folder")
        return 2
    server = []
    if args.server_seeds:
        server = read_server_seeds(args.root, err)
        if server is None:
            return 2
        out(f"server-issued seeds: {len(server)} distinct")
    engine, pack = history.engine_digest(), lineup.pack_hash()
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        sel = recheck.select(db, folder, args.min_wins, args.stage, object())
        have = {e["stage"] for e in sel["all_entries"]}
        for st in args.stage:
            if st not in have:
                err(f"--stage {st}: no saved result has that stage")
                return 2
        # group the selected teams by result, best first; --teams keeps the best N of each, --limit the first N results
        groups = []
        for e, run_id, w in sel["teams"]:
            if args.partial and w["wins"] >= len(e["inputs"].get("seed_list") or []):
                continue
            if groups and groups[-1][0] is e:
                groups[-1][2].append(w)
            else:
                groups.append((e, run_id, [w]))
        if args.limit:
            groups = groups[:args.limit]
        if args.teams:
            groups = [(e, r, ws[:args.teams]) for e, r, ws in groups]
        templates, matched, tally = {}, [], {"matched": 0, "missing": 0, "ambiguous": 0, "stored outcome differs": 0}
        for e, run_id, ws in groups:
            if run_id not in templates:
                templates[run_id] = recheck.template_artifact(db, run_id)
            seed_list = e["inputs"].get("seed_list") or []
            row = []
            for w in ws:
                verdict, rows = recheck.team_rows(db, run_id, w, seed_list, templates[run_id], e["stage"])
                tally[verdict] += 1
                row.append((w, verdict, rows))
            matched.append((e, run_id, row))
        total = sum(len(g[2]) for g in groups)
        out(f"selected: {len(groups)} results, {total} teams")
        out(f"teams matched to stored battles: {tally['matched']} of {total} (missing {tally['missing']}, ambiguous "
            f"{tally['ambiguous']}, stored outcome differs {tally['stored outcome differs']})")
        if not total:
            err("nothing selected: no saved result has a team under these options")
            return 1
        workers = args.workers
        if workers is None:
            try:
                workers = run_cost.default_workers()
            except run_cost.WorkersError as e:
                err(str(e))
                return 2
        if args.plan:
            extra = f" and {len(server)} server-issued seeds" if args.server_seeds else ""
            n_battles = sum(len(ws) * (args.seeds + 1 + len(set(server) - set(e["inputs"].get("seed_list") or [])))
                            for e, _, ws in groups)
            out(f"battles: {n_battles} ({args.seeds} seeds{extra} and the anchor for each team)")
            rates, source = run_cost.load_rates(work_dir("run_cost") / "rates.json", run_cost.host_key())
            counts = {"team": {"battles": n_battles, "at_most": n_battles, "tasks": len(groups)}}
            for line in run_cost.format_plan(counts, run_cost.estimate(counts, rates, workers),
                                             max(1, min(workers, len(groups))), source):
                out(line)
            return 0 if tally["matched"] == total else 1
        dest.mkdir(parents=True, exist_ok=True)
        stats = dict.fromkeys(("played", "reused", "errors", "estimated", "unmatched", "replaced_corrupt",
                               "replaced_version", "failed", "excluded"), 0)
        not_replayed, estimates, docs, best_lines, pairs, tasks = {}, [], {}, [], [], []
        for e, run_id, row in matched:
            fname = e["file"]
            if fname not in docs:
                doc, why = load_doc(dest / fname, engine, pack)  # --rerun also keeps the records it does not select
                stats["replaced_corrupt"] += why == "corrupt"
                stats["replaced_version"] += why == "engine or pack"
                docs[fname] = doc or {"file": fname, "engine_digest": engine, "pack_hash": pack,
                                      "seed_scheme": SCHEME, "stages": {}}
            stage_doc = docs[fname]["stages"].setdefault(str(e["stage"]), {"teams": []})
            tasks.append(dict(db=f"{path.as_uri()}?mode=ro", row=row, records=stage_doc["teams"],
                              seed_list=e["inputs"].get("seed_list") or [], seeds=args.seeds, server=server,
                              server_seeds=args.server_seeds, pack=pack, confidence=args.confidence,
                              rerun=args.rerun))
        pool_size = max(1, min(workers, len(tasks)))
        with run_cost.keep_awake() as sleep:
            out(sleep)
            started = time.perf_counter()
            if pool_size == 1:
                results = map(_work, tasks)
                pool = contextlib.nullcontext()
            else:
                pool = ProcessPoolExecutor(max_workers=pool_size)
                results = None
            with pool:
                if results is None:
                    results = pool.map(_work, tasks)  # in task order, so two runs write the same files
                for (e, _, row), r in zip(matched, results):
                    if "error" in r:
                        stats["failed"] += 1
                        if args.verbose:
                            best_lines.append(f"stage {e['stage']} {e['file']}: failed ({r['error']})")
                        continue
                    for k in ("played", "reused", "errors", "unmatched", "excluded"):
                        stats[k] += r[k]
                    for kind, n in r["not_replayed"].items():
                        not_replayed[kind] = not_replayed.get(kind, 0) + n
                    estimates += r["est"]
                    pairs += r["pairs"]
                    stats["estimated"] += sum(x["n"] > 0 for x in r["est"])
                    doc = docs[e["file"]]
                    doc["stages"][str(e["stage"])]["teams"] = r["records"]
                    doc["confidence"] = file_confidence(doc, args.confidence)
                    write_json(dest / e["file"], doc)
                    if args.verbose:
                        best = max((x["p"] for x in r["est"] if x["p"] is not None), default=None)
                        best_lines.append(f"stage {e['stage']} {e['file']}: teams estimated {len(r['est'])} of "
                                          f"{len(row)}; best p {'none' if best is None else format(best, '.3f')}")
            seconds = time.perf_counter() - started
    finally:
        db.close()
    out(f"teams estimated: {stats['estimated']} of {total} (not matched {stats['unmatched']}; anchor not replayed "
        f"{sum(not_replayed.values())}" + (" by kind: " + ", ".join(f"{k} {v}" for k, v in sorted(not_replayed.items()))
                                           if not_replayed else "") + ")")
    out(f"cost: {stats['played']} battles in {seconds:.1f} s" + (
        f", {seconds * pool_size / stats['played']:.2f} worker-seconds a battle" if stats["played"] else ""))
    out(f"battles played {stats['played']}, reused {stats['reused']}, errors {stats['errors']}; files replaced: "
        f"{stats['replaced_corrupt']} corrupt, {stats['replaced_version']} for another engine or pack")
    out("estimates by win probability: " + ", ".join(f"{k} {v}" for k, v in band_counts(estimates).items()))
    out(f"teams whose lower bound is at least 0.5: {sum(e['low'] is not None and e['low'] >= 0.5 for e in estimates)}")
    if args.server_seeds:
        out(f"server-issued seeds left out because they are the result's own search seed: {stats['excluded']} "
            f"(over {len(tasks)} results)")
        used, z, chi, outside = compare(pairs)
        cmp = [p for p in pairs if p[1] and p[3] and 0 < (p[0] + p[2]) / (p[1] + p[3]) < 1]
        out(f"generated vs server-issued: {used} teams compared ({len(pairs) - used} uninformative); wins "
            f"{sum(p[2] for p in cmp)} of {sum(p[3] for p in cmp)}, {sum(p[0] for p in cmp)} of "
            f"{sum(p[1] for p in cmp)}; pooled z {z:.2f}; chi-square {chi:.1f} on {used}; outside 2 SE {outside}")
    for line in best_lines:
        out(line)
    if stats["failed"]:
        out(f"results that failed: {stats['failed']}")
    return 0 if stats["estimated"] == total and not stats["failed"] else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "starts":
        ap = argparse.ArgumentParser(prog="tools.winprob starts",
                                     description="the host on each captured start's own seed against what followed")
        ap.add_argument("--root", help="folder of capture stream folders (default: the main work folder's)")
        return starts(ap.parse_args(argv[1:]).root)
    return teams(argv)


if __name__ == "__main__":
    sys.exit(main())
