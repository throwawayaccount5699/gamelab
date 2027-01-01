"""A stage search that plays a part of its teams (SIM-23): which teams, in which order, and which stages are audited.
Pure but for `read_scores` and `label`, which read a file.

Why: a complete search plays every team of a pool, and an order (`gamelab.learn.rank`) finds the best team early. The
order can be wrong in a way that no stored search shows: a team it always puts last would never be played again. So a
fixed share of each round is drawn at random, and one stage in ten is still played in full, as an audit.

`sequence` is the whole order of play. A budget of N teams is its first N, so an audit, which plays all of it, says
exactly what the budget would have found. The draw and the choice of audited stages are hashes: no state, the same on
every machine and Python version.

The file of scores (`--search-order FILE` of `tools.lineup`): `{"pool": [hero ids], "size": 5, "scores": {"<stage>": [one
number per team]}}`, larger is better, the teams being the combinations of the sorted pool in order, as in `tools.learn
export`. A file of another pool or size is refused; a stage it does not hold is played in full. A search also wants `part` null and
`missing` 0 (else the file was made to judge a model), and `seasons`: a stage of another season is not held (`read_order`). `model`, when it is
there, is the digest of the model that made it. With `"checked": true` (`tools.learn order`) each of its stages had enough earlier searches in the store, so a budget goes with it where there is no store.
"""
import hashlib
import json
import math
from pathlib import Path

from gamelab.learn import rank

ROUND, DRAWN = 20, 2  # teams of a round, and how many of them, its last, are drawn at random
AUDIT = 10            # one stage in so many is played in full
SEED = 1


def _hash(*parts):
    return hashlib.sha256("/".join(map(str, parts)).encode()).hexdigest()


def sequence(ordered, stage):
    """Every team of `ordered` once, in rounds: the best teams left, then `DRAWN` teams by lot."""
    lot = iter(sorted(ordered, key=lambda t: _hash("draw", SEED, stage, "-".join(map(str, sorted(t))))))
    led, out = iter(ordered), {}
    while len(out) < len(ordered):
        source = led if len(out) % ROUND < ROUND - DRAWN else lot
        out[next(t for t in source if t not in out)] = None
    return list(out)


def audited(stage):
    return int(_hash("audit", stage), 16) % AUDIT == 0


def label(order):
    """The name of an order in results and keys: a built-in one with the hash of its code, a file as its hash (its path is
    private) and its model: `file HASH model DIGEST`."""
    if order in rank.ORDERS:
        code = b"".join(Path(f).read_bytes() for f in (__file__, rank.__file__))
        return f"{order} {hashlib.sha256(code).hexdigest()[:16]}"
    data = Path(order).read_bytes()
    try:
        model = json.loads(data).get("model")
    except (ValueError, AttributeError):  # `read_scores` refuses it
        model = None
    return f"file {hashlib.sha256(data).hexdigest()[:16]}" + (f" model {model}" if model else "")


def played(searched):
    """"25 of 56 teams played" of a stage's `searched` in a result; "" when every team was, or when it has none."""
    s = searched or {}
    return f"{s['played']} of {s['of']} teams played" if s.get("played", 0) < s.get("of", 0) else ""


def note(searched):
    """What a person must read beside the teams of a stage that was played in part; "" when every team was played."""
    return played(searched) and (f"{played(searched)} (order {searched.get('order') or 'of the pool'}, "
                                 f"{'an' if searched.get('audit') else 'no'} audit): a better team may be among the others")


def read_scores(path, pool, size):
    """`{stage: team indices, best first}` of a file of scores. ValueError when it is none, or not of this pool and size."""
    doc = json.loads(Path(path).read_bytes())
    if not isinstance(doc, dict) or not isinstance(doc.get("scores"), dict):
        raise ValueError("no file of scores")
    if doc.get("pool") != sorted(pool) or doc.get("size") != size:
        raise ValueError("its scores are of another pool or team size")
    teams, out = math.comb(len(doc["pool"]), size), {}
    for stage, scores in doc["scores"].items():
        if not isinstance(scores, list) or len(scores) != teams or not all(
                type(v) in (int, float) and math.isfinite(v) for v in scores):
            raise ValueError(f"stage {stage}: not one number for each of {teams} teams")
        out[int(stage)] = rank.order(scores)
    return out


def read_order(path, pool, size):
    """(`read_scores`, the seasons it is for, whether the store was asked for each stage) of a file that a search may use.
    ValueError for one that was made to judge a model, or that does not say."""
    scores, doc = read_scores(path, pool, size), json.loads(Path(path).read_bytes())
    if not {"part", "missing", "seasons"} <= doc.keys():
        raise ValueError("the file does not say its part, seasons and missing stages: write it anew with `tools.learn_net order MODEL "
                         "DATA --out FILE --stages N` or `tools.learn order`")
    if doc["part"] is not None:
        raise ValueError(f"the file was made to judge a model of the part {doc['part']}: train one without --part for a search")
    if doc["missing"]:
        raise ValueError(f"the file was made to judge an order without the newest {doc['missing']} stages: write it without --missing")
    if not isinstance(doc["seasons"], list) or not all(type(s) is int for s in doc["seasons"]):
        raise ValueError(f"its seasons are no list of whole numbers: {doc['seasons']!r}")
    return scores, set(doc["seasons"]), doc.get("checked") is True
