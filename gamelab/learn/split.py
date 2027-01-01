"""Which searches a model trains on and which it is judged on (OPT-80). Fixed before the first training. Pure.

Why: neighbouring stages are nearly the same fight, so a random split would let a model copy the answer from next door.

- `block0` to `block4`: a stage is in fold `(number // 20) % 5` of its line; each fold is the test once.
- `lines`: lines 9 and 10 are the test, the other lines train.
- `late`: the last fifth of the stages of each line is the test, the earlier ones train.

A training search is never within three stages of a test stage of its line. `twins` are the test searches whose enemy
units (their ids) also stand in a search outside the test: a model may have seen that fight, so they are counted apart.
`digest` names the split and all that the searches hold, results too; a model holds the digest it was trained on.

`known` and `hold_out` say what a model may read within its training part.

A line of the same name in another season is another line. A search is a dict with `season`, `line`, `number`
(the stage's place on its line), `stage`, `run` and `enemies` (dicts with `tid`).
"""
import hashlib
import json

BLOCK, FOLDS, MARGIN, LAST = 20, 5, 3, 5
HELD_LINES = (9, 10)


def fold(number):
    return number // BLOCK % FOLDS


def name(s):
    """The id of a search in a file of scores."""
    return f"{s['run']}/{s['stage']}"


def line_of(s):
    return s.get("season"), s["line"]


def need_season(data):
    """ValueError when the file of `tools.learn export` is of before it held the season."""
    if not all("season" in s for s in (*data["searches"], *data.get("stages", {}).values())):
        raise ValueError("the data does not say the season of each stage; write it anew: "
                         ".venv/bin/python -m tools.learn export --out FILE")


def enemy_ids(s):
    return tuple(sorted(e["tid"] for e in s["enemies"]))


def parts(searches):
    """`{part: {"train", "test", "twins"}}`, lists of indices into `searches`."""
    cut = {}
    for line in {line_of(s) for s in searches}:
        numbers = sorted({s["number"] for s in searches if line_of(s) == line})
        cut[line] = numbers[len(numbers) - len(numbers) // LAST] if len(numbers) >= LAST else numbers[-1] + 1
    tests = {f"block{f}": lambda line, n, f=f: n > 0 and fold(n) == f for f in range(FOLDS)}
    tests["lines"] = lambda line, n: line[1] in HELD_LINES
    tests["late"] = lambda line, n: n >= cut[line]
    out = {}
    for part, held in tests.items():
        test = [i for i, s in enumerate(searches) if held(line_of(s), s["number"])]
        outside = {enemy_ids(s) for s in searches if not held(line_of(s), s["number"])}
        out[part] = {
            "train": [i for i, s in enumerate(searches)
                      if not any(held(line_of(s), s["number"] + d) for d in range(-MARGIN, MARGIN + 1))],
            "test": test,
            "twins": [i for i in test if enemy_ids(searches[i]) in outside]}
    return out


def hold_out(searches, train, held):
    """The searches of `train` that are more than MARGIN stages away from each of `held` on its line."""
    places = {(line_of(searches[i]), searches[i]["number"] + m) for i in held for m in range(-MARGIN, MARGIN + 1)}
    return [i for i in train if (line_of(searches[i]), searches[i]["number"]) not in places]


def forward(searches, train):
    """`[(fit, check)]`, to choose settings as a climb would use them: the stages of each line in `train` are cut in FOLDS
    equal pieces, and each piece after the first is checked with only the pieces before it to learn from."""
    lines = {}
    for i in train:
        lines.setdefault(line_of(searches[i]), set()).add(searches[i]["number"])
    piece = {(line, n): k * FOLDS // len(ns) for line, ns in lines.items() for k, n in enumerate(sorted(ns))}
    at = {i: piece[line_of(searches[i]), searches[i]["number"]] for i in train}
    out = []
    for p in range(1, FOLDS):
        check = [i for i in train if at[i] == p]
        out.append((hold_out(searches, [i for i in train if at[i] < p], check), check))
    return out


def known(searches, train, near, far=False):
    """Per search the set of the training searches it may read: none within `near` stages of it on its line, so never
    itself. `far`: none of its line at all, in any season."""
    lines = {}
    for j in train:
        lines.setdefault(line_of(searches[j]), []).append(j)
    return [{j for line, js in lines.items() for j in js if line[1] != s["line"] or (
        not far and (line != line_of(s) or abs(searches[j]["number"] - s["number"]) > near))} for s in searches]


def digest(searches):
    # without the season, which the stage's id implies: a model of before the searches held it stays valid
    bare = [{k: v for k, v in s.items() if k != "season"} for s in searches]
    text = json.dumps([bare, parts(searches)], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]
