"""The chance that the attacker wins a battle, as a share of seeds in the hosted engine (OPT-48; OPT-51 calls it too).

Why: the arena advice needs the chance of a win against each listed opponent. The battle is Lua, so the game's own engine
plays it (`gamelab.sim.host`): in go serialized `msg.BtMsg` and seeds, out comes per seed 1 (the side in `BtData.self`
won), 0, or None (host error). Nothing here knows about opponent lists or points. A caller that wants the chance that a
defence holds reads 1 minus it.

The chance has no parameter and nothing is fitted: it is a frequency on seeds of `tools.winprob.fresh_seeds`, a count
fixed before play, never a recorded seed (`exclude`). `seed_block` gives each battle of a back-test its own seeds, so two
battles against one opponent are independent draws.

Evidence: the 64 recorded arena battles replay on their own seed to the recorded result, and none carries input
operations, so a new seed needs only the seed changed (MEASURED, 1 run). That a generated seed stands in
for the server's rests on OPT-46 (stage battles) and is ASSUMED beyond it.

The caller sets the pack (`tools.mode_smoke.use_hotupdate_pack()`) before the first call; worker processes inherit it.
"""
from concurrent.futures import ProcessPoolExecutor

from tools import run_cost, winprob

CHUNK = 10  # seeds a task: one runtime load (about 4 s) is shared by the tasks of a process
_LUA = None  # this process's hosted runtime


def seed_block(index, k, exclude=()):
    """The `index`-th block (from 0) of `k` held-out seeds; blocks of one `k` and `exclude` share no seed."""
    for name, x in (("index", index), ("k", k)):
        if isinstance(x, bool) or not isinstance(x, int) or x < 0:
            raise ValueError(f"{name} must be a non-negative integer, got {x!r}")
    return winprob.fresh_seeds((index + 1) * k, exclude)[index * k:]


def _play(task):
    """([1 | 0 | None], [text of each error]) of one task `(msg_bytes, seeds)` on this process's runtime."""
    global _LUA
    from google.protobuf import message_factory
    from gamelab.sim import host
    from tools import modes
    data, seeds = task
    pool = host.pool()
    win = pool.FindEnumTypeByName("enumx.BattleResult").values_by_name["BattleResult_Victory"].number
    msg = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtMsg")).FromString(data)
    out, errors = [], []
    for seed in seeds:
        msg.data.seed = seed
        if _LUA is None:
            lua = host.new_runtime()
            host.load(lua)
            _LUA = lua
        try:
            with modes.quiet():
                result = host.run(_LUA, host.lua_shape(msg)).get("result", 0)
            out.append(int(result == win))
        except Exception as e:
            out.append(None)
            errors.append(f"{type(e).__name__}: {e}")
            _LUA = None  # a Lua error leaves the engine mid-battle
    return out, errors


def chances(msgs, seed_lists, workers=None, run=None, errors=None):
    """One list of 1, 0 or None per message of `msgs` (serialized `msg.BtMsg`), in the order of its seeds in
    `seed_lists`. `workers` processes (default `run_cost.default_workers()`), at most one per task; one plays in this
    process. `run` replaces the player (it returns the results alone) and runs in this process. `errors`: a dict to
    fill with {message index: [text of each host error]}."""
    msgs, seed_lists = list(msgs), [list(s) for s in seed_lists]
    if len(msgs) != len(seed_lists):
        raise ValueError(f"{len(msgs)} messages but {len(seed_lists)} seed lists")
    owners, tasks = [], []
    for i, (msg, seeds) in enumerate(zip(msgs, seed_lists)):
        for at in range(0, len(seeds), CHUNK):
            owners.append(i)
            tasks.append((msg, seeds[at:at + CHUNK]))
    out = [[] for _ in msgs]
    if not tasks:
        return out
    size = 1 if run else min(run_cost.default_workers() if workers is None else workers, len(tasks))
    if run:
        results = ((run(t), []) for t in tasks)
    elif size == 1:
        results = map(_play, tasks)
    else:
        with ProcessPoolExecutor(max_workers=size) as pool:
            results = list(pool.map(_play, tasks))
    for i, (r, texts) in zip(owners, results):
        out[i] += r
        if texts and errors is not None:
            errors.setdefault(i, []).extend(texts)
    return out


def estimate(results, confidence=0.95):
    """`tools.winprob.estimate`: n, wins, errors, p and its Clopper-Pearson interval."""
    return winprob.estimate(results, confidence)
