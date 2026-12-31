"""Which searches a model trains on and which it is judged on (OPT-80). Fixed before the first training. Pure.

Why: neighbouring stages are nearly the same fight, so a random split would let a model copy the answer from next door.

- `block0` to `block4`: a stage is in fold `(number // 20) % 5` of its line; each fold is the test once.
- `lines`: lines 9 and 10 are the test, the other lines train.
- `late`: the last fifth of the stages of each line is the test, the earlier ones train.

A training search is never within three stages of a test stage of its line. `twins` are the test searches whose enemy
units (their ids) also stand in a search outside the test: a model may have seen that fight, so they are counted apart.
`digest` names the split and the searches it was made for; a model holds the digest it was trained on.

A search is a dict with `line`, `number` (the stage's place on its line), `stage`, `run` and `enemies` (dicts with `tid`).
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


def enemy_ids(s):
    return tuple(sorted(e["tid"] for e in s["enemies"]))


def parts(searches):
    """`{part: {"train", "test", "twins"}}`, lists of indices into `searches`."""
    cut = {}
    for line in {s["line"] for s in searches}:
        numbers = sorted({s["number"] for s in searches if s["line"] == line})
        cut[line] = numbers[len(numbers) - len(numbers) // LAST] if len(numbers) >= LAST else numbers[-1] + 1
    tests = {f"block{f}": lambda line, n, f=f: n > 0 and fold(n) == f for f in range(FOLDS)}
    tests["lines"] = lambda line, n: line in HELD_LINES
    tests["late"] = lambda line, n: n >= cut[line]
    out = {}
    for part, held in tests.items():
        test = [i for i, s in enumerate(searches) if held(s["line"], s["number"])]
        outside = {enemy_ids(s) for s in searches if not held(s["line"], s["number"])}
        out[part] = {
            "train": [i for i, s in enumerate(searches)
                      if not any(held(s["line"], s["number"] + d) for d in range(-MARGIN, MARGIN + 1))],
            "test": test,
            "twins": [i for i in test if enemy_ids(searches[i]) in outside]}
    return out


def digest(searches):
    names = [name(s) for s in searches]
    text = json.dumps([names, [enemy_ids(s) for s in searches], parts(searches)], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]
