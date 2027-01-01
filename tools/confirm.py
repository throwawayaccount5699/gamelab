"""The stock engine plays again what a search on LuaJIT rests on, before anyone sees its result (SIM-23).

Why: LuaJIT (`gamelab.luajit`) plays the game's code in less time, but it is not the engine the results are defined by. So when it is
selected, `tools.lineup` keeps every battle that its workers play (`keep`), and `check` has a part of them played again on the stock engine:

- every battle behind a row that the result reports, on all its seeds: the ranked teams, the placed ones on their final squares and on the
  start squares of their pets, their artifacts, and the flips that are printed (the others are in the --json only);
- of all other battles, placements and flips that were rejected included, one in `SAMPLE`, at least `LEAST`, drawn with a fixed seed (from what was
  played, which can differ between two runs of one search), and
  at least `FEW` of each kind there is (a team as it is, a placement, a flip).

A battle is confirmed when result, damage, seconds, milliseconds and the value it is ranked by are equal. The first that is not raises
`Differs`, which names it; its whole input and both outcomes are in WORK/luajit/differences/ for a report. The search then saves nothing.

The stock engine plays in other processes, started without `GAMELAB_SIM_ENGINE`, because the engine is chosen when `gamelab` is imported.
They write no history: the battles are in the store once, as LuaJIT's, and only after `check` has returned (`history.Run.confirmed`).
A replay that ends without an answer, or takes longer than `limit`, raises `Unanswered`. It ends when the search does, however that ends.

    python -m tools.confirm FOLDER     # that process; only `on_stock` starts it
"""
import hashlib
import math
import multiprocessing
import os
import pickle
import random
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from gamelab import luajit
from gamelab.paths import REPO_ROOT, work_dir

SAMPLE, LEAST, FEW, SEED = 200, 20, 3, 1


class Differs(Exception):
    """The two engines do not agree on a battle, or a reported row has none."""


class Unanswered(Exception):
    """The stock engine has not played the battles again."""


def limit(battles, workers):
    """Seconds the replay may take: far above what it needs (seconds to start, about one a battle), so only one that hangs reaches it."""
    return 300 + 30 * math.ceil(battles / workers)


def outcome(done, out):
    """What must be equal: `done`, the `lineup._battle` result, and the engine's own output `out` (None: the battle failed)."""
    return out and (*done[3:], out.get("result"), out.get("damage"), out.get("battleSecs"),
                    sum(r.get("battleMs") or 0 for r in out.get("rounds") or ()))


def keep(worker, task, done):
    """In a worker of the search: one battle into this process's file. `worker` is `lineup._W`, `task` a `lineup._battle` task."""
    stage, group, rule, heroes, seed, artifact, slots = (*task, None, None)[:7]
    changed = tuple((t, worker["roster"][t]) for t in heroes if worker["roster"][t] is not worker["own"][t])  # a flip
    battle = (stage, group, rule, tuple(heroes), seed, artifact and tuple(artifact), slots and tuple(slots), changed)
    worker["played"].write(pickle.dumps((battle, outcome(done, worker["out"]))))


def read(folder):
    """{battle: the outcomes it had} of the files of `keep`."""
    battles = {}
    for path in Path(folder).iterdir():
        with open(path, "rb") as f:
            while f.peek(1):
                battle, got = pickle.load(f)
                if got not in battles.setdefault(battle, []):
                    battles[battle].append(got)
    return battles


def again(task):
    """In a worker on the stock engine: ((battle, LuaJIT's outcomes)) -> None when they agree, else (the outcome here, the input)."""
    from tools import lineup
    (*play, changed), theirs = task
    own = lineup._W["roster"]
    lineup._W["roster"] = {**own, **dict(changed)}
    try:
        done = lineup._battle(tuple(play))
    finally:
        lineup._W["roster"] = own
    mine = outcome(done, lineup._W["out"])
    return None if theirs == [mine] else (mine, {"ults": lineup._W["ults"], "input": lineup._W["msg"]})


def on_stock(init, tasks, workers):
    """`again` for each task, in a process without LuaJIT and its workers. `init`: the arguments of `lineup._init`."""
    env = {k: v for k, v in os.environ.items() if k != luajit.VARIABLE}
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "tasks").write_bytes(pickle.dumps((init, tasks, workers)))
        seconds = limit(len(tasks), workers)
        child = subprocess.Popen([sys.executable, "-m", "tools.confirm", tmp], env=env, cwd=REPO_ROOT, stdin=subprocess.PIPE)
        try:
            code = child.wait(seconds)
        except subprocess.TimeoutExpired:
            code = f"no end after {seconds} s"
        finally:
            child.stdin.close()  # `_end_with_parent` ends it and its workers, if it still runs
            child.wait()
        if code:
            raise Unanswered(f"the stock engine did not play the battles of this search again ({code if isinstance(code, str) else f'exit {code}, its error is above'}), so nothing "
                             "of this search is saved")
        engine, answers = pickle.loads((Path(tmp) / "answers").read_bytes())
    if engine or len(answers) != len(tasks):
        raise Unanswered(f"the stock engine answered for {len(answers)} of {len(tasks)} battles, engine {engine or 'stock'}, so nothing of "
                         "this search is saved")
    return answers


def text(battle):
    stage, _, _, heroes, seed, artifact, slots, changed = battle
    return (f"stage {stage}, team {list(heroes)}, seed {seed}" + (f", squares {list(slots)}" if slots else "")
            + (f", artifact {artifact[0]} level {artifact[1]}" if artifact and artifact[0] else "")
            + (f", changed heroes {[t for t, _ in changed]}" if changed else ""))


def _said(got):
    return "a failed battle" if got is None else f"result {got[3]}, {got[5]} s ({got[6]} ms), damage {got[4]}"


def draw(rest, teams):
    """The sample of the battles `rest` that no reported row shows. A battle of one of `teams`, in that order and without squares, is a team's."""
    kinds = {}
    for b in rest:
        kinds.setdefault("flip" if b[7] else "placement" if b[6] or b[3] not in teams else "team", []).append(b)
    rng = random.Random(SEED)
    few = [b for _, of in sorted(kinds.items()) for b in rng.sample(of, min(len(of), FEW))]
    n = min(len(rest), max(LEAST, math.ceil(len(rest) / SAMPLE)))
    had = set(few)
    return few + rng.sample([b for b in rest if b not in had], n - len(few))


def check(init, folder, row, reported, teams, workers):
    """Has the stock engine play a search's battles again: `folder` has them (`keep`), `reported` is the set of what the result reports, each
    as `row(stage, heroes, squares, artifact, changed heroes)` gives it for a battle; `teams` as in `draw`.
    Returns {"battles": confirmed, "of": played, "sampled": of those, "sampled_of": the battles that no reported row shows}."""
    from tools.history import canon  # lazy: only a difference is written
    battles = read(folder)
    ours, rest, found = [], [], set()
    for b in sorted(battles, key=repr):  # the files of the workers come in any order
        r = row(b[0], b[3], b[6], b[5], b[7])
        (ours if r in reported else rest).append(b)
        found.add(r)
    for stage, heroes, slots, artifact, changed in sorted(reported - found, key=repr):
        raise Differs(f"no battle of this search stands behind a row of its result, so nothing of it is saved: "
                      f"{text((stage, 0, 0, heroes, 'any', artifact, slots, changed))}: no battle")
    drawn = draw(rest, teams)
    due = [*ours, *drawn]
    for b, answer in zip(due, on_stock(init, [(b, battles[b]) for b in due], workers) if due else ()):
        if answer is None:
            continue
        mine, played = answer
        doc = canon({"battle": b[:7], "changed_heroes": [t for t, _ in b[7]], **luajit.stamp(), "luajit": battles[b], "stock": mine, **played})
        path = work_dir("luajit") / "differences" / f"{hashlib.sha256(doc.encode()).hexdigest()[:16]}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(doc, encoding="utf-8")
        raise Differs(f"LuaJIT and the stock engine differ, so this search is stopped and nothing of it is saved: {text(b)}: LuaJIT "
                      f"{' and '.join(map(_said, battles[b]))}; stock {_said(mine)}. The input of the battle: {path}")
    return {"battles": len(due), "of": len(battles), "sampled": len(drawn), "sampled_of": len(rest)}


def _end_with_parent():
    """Ends this process and its workers when the search closes our stdin, or is gone."""
    os.read(0, 1)  # not sys.stdin: a forked worker closes that, and would wait for its lock
    for worker in multiprocessing.active_children():
        worker.kill()
    os._exit(1)


def _end_with_main():
    """In a worker of the replay: ends it when the replay's main process is gone, however that ended."""
    multiprocessing.parent_process().join()
    os._exit(1)


def _init_worker(*init):
    from tools import lineup
    threading.Thread(target=_end_with_main, daemon=True).start()
    lineup._init_worker(*init)


def main(folder):
    threading.Thread(target=_end_with_parent, daemon=True).start()
    from tools import confirm, lineup  # noqa: F401  lineup once, before the workers; `again` by its real name: this module is `__main__`
    init, tasks, workers = pickle.loads((Path(folder) / "tasks").read_bytes())
    answers = []
    if tasks:
        with ProcessPoolExecutor(workers, initializer=confirm._init_worker, initargs=init) as ex:
            answers = list(ex.map(confirm.again, tasks, chunksize=4))
    (Path(folder) / "answers").write_bytes(pickle.dumps((luajit.stamp(), answers)))


if __name__ == "__main__":
    main(sys.argv[1])
