"""Learned orders of teams: boosted trees and a small set net, judged by `tools.learn rank` (OPT-80).

Why: a search plays every team of a pool; a good order would find the best team in a fraction of the battles. The
model only orders teams; the simulator plays them and decides.

    WORK/learn/net-env/bin/python -m tools.learn_net train DATA --out MODEL [--part late] [--seed N]
    WORK/learn/net-env/bin/python -m tools.learn_net order MODEL DATA --out FILE [--stages 1-5,9] [--missing N]
    WORK/learn/net-env/bin/python -m tools.learn_net scores DATA --out FILE [--model speed|regression|lambdarank|net|live|trees]
                                                            [--variant A|B] [--parts block,lines,late] [--seed N]
    WORK/learn/net-env/bin/python -m tools.learn_net scores DATA --out FILE --mean FILE FILE...

An order file for a search, from the stored searches (every stage of `--stages` by its id):

    .venv/bin/python -m tools.learn export --out DATA
    WORK/learn/net-env/bin/python -m tools.learn_net train DATA --out MODEL
    WORK/learn/net-env/bin/python -m tools.learn_net order MODEL DATA --out FILE --stages 1-5,9

A stage won within its budget is not a complete search and adds no history. So refresh the file (`export`, `order`)
after new audits or searches played to the end, about every 10 stages. Retrain (`export`, `train`, `order`)
about every 20 new stages of a line, when `order` refuses the model, and for a new pool or season. `export` takes the main pool
of the newest season with a search. For another pool than the main one, take `speed`: it needs no file.

`train` learns from every search of DATA (`--part late`: from the training part of the late test alone, to judge it) and
writes the trees with the digest of the searches they learned from. LambdaRank or its mean with a regression, and the
settings of both, are chosen by `split.forward` inside the training searches. `order` writes the file that `tools.lineup
--search-order` reads: scores of every team for the stages asked for (a model of the late part: that test's stages),
searched or not. It reads the results of earlier stages of the line in its season only; a model whose own searches changed
in DATA is refused. The file says its model, the model's `part` (not null: made to judge the model, not for a search), its
`seasons` and the stages left out (`missing`). A warning says when the newest history is of an account state that the model did
not learn from. `--missing N` leaves out the newest N of the earlier
stages, to measure what an old file costs (`tools.learn rank --search-order FILE --missing N`).

`scores` is the back-test of all parts: FILE gets the scores of the test searches of each part, with the digest of the
split. `--mean` writes the mean of files of scores, each on the same scale within a search. The command needs numpy
with lightgbm or torch: a separate environment in the work folder, not the project's. On a graphics card `net` leaves out
the faulty cores (`gamelab/learn/card.py`, which needs `cuda-bindings`) and gives no result after an error of the others.

Every feature of a team that comes from other searches is a weighted mean of their results for that same team, so it is
one matrix of weights (search by search). Two kinds, and the difference is what a test search may know:
- `known`: from the training searches only, never one within `NEAR_BLOCK` stages of the searched one on its line, so
  that a training row looks like a test row. Weighted by likeness of the enemy units.
- `past`: from the searches on earlier stages of the same line, test part or not: a real search has them (variant B).
Variant A has the heroes, the enemy units and `known`; variant B also `past`.

`speed` is no model: the mean speed of a team on the previous 50 stages (B) or on every training search (A). A model that
does not beat it has learned nothing more than an average.

`live` starts with `lambdarank` and learns during the search: after 20, 40, 80 and 160 battles the results
so far reorder the rest.

The settings of `scores` (tree size, rounds, epochs) are chosen on an inner split of the training searches, never on the test.
"""
import argparse
import hashlib
import itertools
import json
import os
import sys
from pathlib import Path

import numpy as np

from gamelab import paths
from gamelab.learn import card, rank, split

NEAR_BLOCK = 10
STATS = ("HP", "ATK", "ARM", "MR", "CRIT", "RES", "PRFC", "HAST", "ATKHAST", "BLOCK", "HEAL", "PVEDebuffD")
KINDS = ("job", "tag", "damage_type", "melee", "rarity")
THREADS = 5
EPOCHS = 12
GAINS = ([0, 1, 3, 7, 15, 40], [0, 8, 10, 14, 20, 40])  # worth of a grade: the best team first, or any winner first
MIX = {"trees": ("lambdarank", "regression")}
LOOKS = (20, 40, 80, 160)  # battles after which a live search orders the rest again
ROUNDS = (50, 100, 200, 300, 400)
SAMPLE = (100, 200)  # training teams per search: its best, and others at random


class Data:
    """The searches as arrays; axis 0 is the search, axis 1 the team in key order. Each stage of `ask` is one more
    search at the end, without results: what is known before it is played."""

    def __init__(self, raw, ask=(), missing=0):
        self.pool = raw["pool"]
        self.teams = np.array(list(itertools.combinations(range(len(self.pool)), raw["k"])))
        none = dict.fromkeys(("win", "secs", "damage"), [0] * len(self.teams))
        self.searches = ss = raw["searches"] + [
            dict(raw["stages"][str(s)], stage=s, run="", asked=True, **none) for s in ask]
        self.hist = rank.history(ss, missing)
        for s, (_, window) in zip(ss, self.hist):
            if s.get("asked") and window:  # the account as it was in the newest search that the stage may know
                s["state"] = max((ss[j] for j in window), key=lambda p: (str(p.get("started")), p["stage"])).get("state")
        self.win = np.array([s["win"] for s in ss], np.float32)
        self.secs = np.array([s["secs"] for s in ss], np.float32)
        damage = np.array([s["damage"] for s in ss], np.float64)
        self.share = (damage / np.maximum(damage.max(1, keepdims=True), 1)).astype(np.float32)
        self.value = np.where(self.win > 0, 2 - self.secs / rank.BATTLE_SECS, 0).astype(np.float32)
        self.grade = np.zeros(self.win.shape, np.int8)
        for i, s in enumerate(ss):
            got = rank.levels(s)
            if got:
                fast = min(s["secs"][j] for j in got["Q0"])
                self.grade[i][list(got["Q0"])] = 1
                self.grade[i][(self.win[i] > 0) & (self.secs[i] <= fast * 1.3)] = 2
                for g, q in ((3, "Q1"), (4, "Q2"), (5, "Q3")):
                    self.grade[i][list(got[q])] = g
        fast = np.where(self.win > 0, self.secs, 999).min(1, keepdims=True)
        # 1 for the fastest winner of a search, less for a slower one, 0 for a loss
        self.speed = np.where(self.win > 0, np.exp(-np.maximum(self.secs - fast, 0) / 8), 0).astype(np.float32)
        self.member = np.zeros((len(self.teams), len(self.pool)), np.float32)
        np.put_along_axis(self.member, self.teams, 1, 1)
        self.season = np.array([s["season"] for s in ss])
        self.line = np.array([s["line"] for s in ss])
        self.number = np.array([s["number"] for s in ss])
        self.state = np.array([str(s.get("state")) for s in ss])
        self.targets = np.array(rank.targets(ss, self.hist), int)
        heroes = raw["heroes"]
        kinds = {k: {v: n for n, v in enumerate(sorted({str(h.get(k)) for h in heroes.values()}), 1)} for k in KINDS}

        def attrs(tid):  # a hero the files do not know: all 0
            h = heroes.get(str(tid)) or {}
            return [kinds[k].get(str(h.get(k)), 0) for k in KINDS]
        self.kind_sizes = [len(kinds[k]) + 1 for k in KINDS]
        self.kind_names = [list(kinds[k]) for k in KINDS]
        self.hero_attrs = np.array([attrs(t) for t in self.pool])
        most = max(len(s["enemies"]) for s in ss)
        self.enemy = np.zeros((len(ss), most), int)
        self.enemy_attrs = np.zeros((len(ss), most, len(KINDS)), int)
        self.enemy_stats = np.zeros((len(ss), most, len(STATS) + 3), np.float32)
        for i, s in enumerate(ss):
            for n, u in enumerate(s["enemies"]):
                self.enemy[i, n] = u["tid"]
                self.enemy_attrs[i, n] = attrs(u["tid"])
                self.enemy_stats[i, n] = [np.log1p(max(u["stats"].get(a, 0), 0)) for a in STATS] + [
                    u["cell"][0], u["cell"][1], u["level"] / 100]


def past_weights(d):
    """`{name: matrix}`: row i weights only searches on earlier stages of the line of search i."""
    n = len(d.searches)
    out = {k: np.zeros((n, n), np.float32) for k in ("near", "window", "decay5", "decay20", "same5", "last")}
    for i, (near, window) in enumerate(d.hist):
        if not window:
            continue
        w = np.array(window)
        gap = d.number[i] - d.number[w]
        same = np.where(d.state[w] == d.state[i], 1.0, 0.02)  # the account as it is now says more
        out["near"][i, near] = 1
        out["window"][i, w] = 1
        out["decay5"][i, w] = np.exp(-gap / 5)
        out["decay20"][i, w] = np.exp(-gap / 20)
        out["same5"][i, w] = np.exp(-gap / 5) * same
        out["last"][i, w] = np.exp(-gap / 1.5) * same
    return out


def known_weights(d, train, far=False):
    """`{name: matrix}`: row i weights only searches of `train`, none within NEAR_BLOCK stages of search i on its line.
    `far`: none of its line at all, so that a training row looks like a search on a line never seen."""
    n = len(d.searches)
    allowed = np.zeros((n, n), bool)
    for i, js in enumerate(split.known(d.searches, train, NEAR_BLOCK, far)):
        allowed[i, list(js)] = True
    ids = sorted(set(d.enemy.ravel()) - {0})
    bag = np.stack([(d.enemy == t).any(1) for t in ids], 1).astype(np.float32)
    idf = np.log(len(train) / np.maximum(bag[train].sum(0), 1))
    vec = bag * idf
    vec /= np.maximum(np.linalg.norm(vec, axis=1, keepdims=True), 1e-9)
    like = vec @ vec.T
    count = np.maximum((d.enemy > 0).sum(1), 1)[:, None]
    stats = d.enemy_stats[..., :4].sum(1) / count
    stats = (stats - stats[train].mean(0)) / np.maximum(stats[train].std(0), 1e-6)
    power = np.exp(-((stats[:, None] - stats[None]) ** 2).mean(-1) / 0.1)
    same = np.where(d.state[:, None] == d.state[None], 1.0, 0.1)
    out = {"all": np.ones((n, n)), "enemy": np.exp(8 * like), "power": power + 1e-6,
           "both": np.exp(8 * like) * (power + 1e-3), "state": same * (power + 1e-3) * np.exp(4 * like)}
    return {k: (v * allowed).astype(np.float32) for k, v in out.items()}


def features(d, train, variant, far=False):
    """`(array search x team x feature, names)`."""
    weights = {f"known {k}": v for k, v in known_weights(d, train, far).items()}
    if variant == "B":
        weights.update({f"past {k}": v for k, v in past_weights(d).items()})
    cols, names = [], []

    def add(name, a):
        names.append(name)
        cols.append(np.broadcast_to(a, d.win.shape).astype(np.float32))
    member = d.member
    for k, w in weights.items():
        w = w / np.maximum(w.sum(1, keepdims=True), 1e-12)
        for what, a in (("win", d.win), ("fast", d.speed), ("share", d.share)):
            if what == "share" and k not in ("known both", "past decay5"):
                continue
            m = np.round(w @ a, 5)  # the last digits change with the number of searches, and would part equal teams
            add(f"{k} {what}", m)
            if what == "fast":
                add(f"{k} place", (-m).argsort(1, kind="stable").argsort(1, kind="stable") / m.shape[1])
        if k in ("known both", "past decay5", "past same5"):  # the team's heroes one by one, smoother than the team
            m = w @ d.speed
            hero = (m @ member) / member.sum(0)
            add(f"{k} heroes", hero @ member.T - hero.sum(1, keepdims=True) * member.sum(1).mean() / len(d.pool))
        add(f"{k} rate", (w @ d.win.mean(1))[:, None])
    for h in range(len(d.pool)):
        add(f"hero {h}", member[None, :, h])
    there = d.enemy > 0
    for n, a in enumerate(STATS[:6]):
        add(f"enemy {a}", ((d.enemy_stats[..., n] * there).sum(1) / there.sum(1))[:, None])
    for n, k in enumerate(KINDS[:4]):
        for v in range(1, d.kind_sizes[n]):
            add(f"enemy {k} {d.kind_names[n][v - 1]}", ((d.enemy_attrs[..., n] == v) & there).sum(1)[:, None])
    x = np.stack(cols, -1)
    bad = [name for name, ok in zip(names, np.isfinite(x).all((0, 1))) if not ok]
    if bad:  # trees read NaN as "missing" and would give an order all the same
        raise ValueError(f"features that are no number: {', '.join(bad)}")
    return x, names


def scale(s):
    """Scores (search x team) with mean 0 and spread 1 within each search."""
    return (s - s.mean(1, keepdims=True)) / (s.std(1, keepdims=True) + 1e-9)


def mean_of(files, digest):
    """One file of scores from several: the parts that all of them hold."""
    if {f["split"] for f in files} != {digest}:
        raise ValueError(f"the files of scores are not all of split {digest}")
    out = {"split": digest, "name": "mean of " + ", ".join(f["name"] for f in files), "scores": {}}
    for part in set.intersection(*(set(f["scores"]) for f in files)):
        names = sorted(files[0]["scores"][part])
        total = sum(scale(np.array([f["scores"][part][n] for n in names])) for f in files)
        out["scores"][part] = {n: [round(float(v), 6) for v in s] for n, s in zip(names, total)}
    return out


def quality(d, scores, idx):
    """Mean over the searches `idx` of log2 battles to the best team plus log2 battles to any winner; lower is better."""
    places = [(rank_places(s), d.grade[i]) for s, i in zip(scores, idx)]
    return float(np.mean([np.log2(p[g == 5].min()) + np.log2(p[g > 0].min()) for p, g in places]))


def rank_places(score):
    """Place of every team, from 1; ties go to the team key."""
    out = np.empty(len(score), int)
    out[np.argsort(-score, kind="stable")] = np.arange(1, len(score) + 1)
    return out


def hold_out(d, train, f):
    """`(held, rest)`: the searches of `train` in block fold `f`, and those at least a margin away from it."""
    held = [i for i in train if split.fold(d.number[i]) == f]
    return np.array(held, int), np.array(split.hold_out(d.searches, train, held), int)


def inner(d, train):
    """`(fit, check)`: the first block fold of the training searches with a fair number of targets is held out, to
    choose settings on."""
    folds = [np.intersect1d(hold_out(d, train, f)[0], d.targets) for f in range(split.FOLDS)]
    f = next(f for f in range(split.FOLDS) if len(folds[f]) >= max(len(x) for x in folds) / 2)
    return hold_out(d, train, f)[1], folds[f]


def won(d, idx):
    return np.array([i for i in idx if d.win[i].any()], int)


def sample(d, idx, seed):
    """Row indices `(search, team)` to train on: each search's best teams and some others, search by search."""
    rng = np.random.default_rng(seed)
    out = []
    for i in idx:
        by = np.lexsort((-d.share[i], d.secs[i], -d.win[i]))
        out.append(np.sort(np.concatenate([by[:SAMPLE[0]], rng.choice(by[SAMPLE[0]:], min(
            SAMPLE[1], len(by) - min(SAMPLE[0], len(by))), replace=False)])))
    return out


def boost(d, x, train, objective, seed, leaves, aim, rounds):
    """Trees on the features `x` of the searches `train` that somebody won."""
    idx = won(d, train)
    teams = sample(d, idx, seed)
    rows = np.concatenate([x[i][t] for i, t in zip(idx, teams)])
    y = np.concatenate([d.grade[i][t] for i, t in zip(idx, teams)])
    return train_trees(rows, y, [len(t) for t in teams], objective, seed, leaves, aim, rounds)


def predict(booster, x, idx, rounds=None):
    """Scores (search x team) of the searches `idx`."""
    return booster.predict(x[idx].reshape(-1, x.shape[-1]), num_iteration=rounds,
                           num_threads=THREADS).reshape(len(idx), -1)


def train_trees(rows, y, groups, objective, seed, leaves, aim, rounds):
    import lightgbm as lgb
    if objective == "regression":
        y, groups = np.log2(1 + np.array(GAINS[aim]))[y], None
    params = {"objective": objective, "num_leaves": leaves, "learning_rate": 0.05, "min_data_in_leaf": 200,
              "feature_fraction": 0.5, "bagging_fraction": 0.7, "bagging_freq": 1, "lambda_l2": 5, "seed": seed,
              "deterministic": True, "force_row_wise": True, "num_threads": THREADS, "verbose": -1,
              "lambdarank_truncation_level": 100, "label_gain": GAINS[aim]}
    return lgb.train(params, lgb.Dataset(rows, y, group=groups), rounds)


def choose(d, folds, variant, objective, seed, log, far=False):
    """`((leaves, aim, rounds), scores)`: the settings that are best on the inner `folds` [(fit, check)], and their scores
    of all the checked searches."""
    tried = {}
    for fit, check in folds:
        x, _ = features(d, fit, variant, far)
        for leaves, aim in itertools.product((7, 31), range(len(GAINS))):
            booster = boost(d, x, fit, objective, seed, leaves, aim, ROUNDS[-1])
            for r in ROUNDS:
                tried.setdefault((leaves, aim, r), []).append(predict(booster, x, check, r))
    checks = np.concatenate([check for _, check in folds])
    tried = {k: np.concatenate(v) for k, v in tried.items()}
    worth = {k: quality(d, v, checks) for k, v in tried.items()}
    best = min(worth, key=worth.get)
    log(f"inner {worth[best]:.3f} on {len(checks)}: {objective}, {best[0]} leaves, gains {best[1]}, {best[2]} rounds")
    return best, tried[best]


def fit_trees(d, train, test, variant, objective, seed, log, far):
    best, _ = choose(d, [inner(d, train)], variant, objective, seed, log, far)
    x, names = features(d, train, variant, far)
    booster = boost(d, x, train, objective, seed, *best)
    gain = booster.feature_importance("gain")
    log("gain: " + ", ".join(names[i] for i in np.argsort(-gain)[:6]))
    return predict(booster, x, test)


def learn(d, train, seed, log):
    """The model that `train` saves, from the searches `train`: LambdaRank with history, or its mean with the regression,
    whichever is better on the inner split; the test is never read."""
    folds = [(np.array(fit, int), np.intersect1d(check, d.targets)) for fit, check in split.forward(d.searches, train)]
    folds = [(fit, check) for fit, check in folds if len(check) and len(won(d, fit))]
    if not folds:
        raise ValueError("too few searches to choose the settings on")
    checks = np.concatenate([check for _, check in folds])
    got = {o: choose(d, folds, "B", o, seed, log) for o in MIX["trees"]}
    worth = {"lambdarank": quality(d, got["lambdarank"][1], checks),
             "trees": quality(d, sum(scale(s) for _, s in got.values()), checks)}
    name = min(worth, key=worth.get)
    log(f"inner, lower is better: {', '.join(f'{k} {v:.3f}' for k, v in worth.items())}; taken: {name}")
    train = np.array(train, int)
    x, names = features(d, train, "B")
    return {"model": name, "seed": seed, "pool": d.pool, "size": d.teams.shape[1], "features": names,
            "settings": {o: got[o][0] for o in MIX.get(name, (name,))},
            "trees": {o: boost(d, x, train, o, seed, *got[o][0]).model_to_string() for o in MIX.get(name, (name,))},
            "digest": split.digest([d.searches[i] for i in train]), "searches": [split.name(d.searches[i]) for i in train]}


def order_stages(model, raw, stages, missing=0, log=print):
    """`{stage: a score for every team}` from a saved model and the results on earlier stages in `raw`."""
    import lightgbm as lgb
    if (model["pool"], model["size"]) != (raw["pool"], raw["k"]):
        raise ValueError("the model is of another pool or team size")
    lack = [s for s in stages if str(s) not in raw.get("stages", {})]
    if lack:
        raise ValueError(f"stages without enemy units in the data: {lack}")
    names = set(model["searches"])
    train = [i for i, s in enumerate(raw["searches"]) if split.name(s) in names]
    if split.digest([raw["searches"][i] for i in train]) != model["digest"]:
        raise ValueError("the searches that the model learned from are not the same in this data: train it again")
    d = Data(raw, stages, missing)
    x, columns = features(d, np.array(train, int), "B")
    if columns != model["features"]:
        raise ValueError("the heroes' attributes are not those the model learned from: train it again")
    idx = np.arange(len(raw["searches"]), len(d.searches))
    scores = sum(scale(predict(lgb.Booster(model_str=text), x, idx)) for text in model["trees"].values())
    for season, line in sorted({split.line_of(d.searches[i]) for i in idx}):
        on = [i for i in idx if (d.season[i], d.line[i]) == (season, line)]
        gaps = [int(d.number[i] - d.number[d.hist[i][1]].max()) for i in on if d.hist[i][1]]
        log(f"season {season}, line {line}: {len(on)} stages, {sum(len(d.hist[i][0]) < rank.NEAR for i in on)} of them with fewer than "
            f"{rank.NEAR} earlier searches" + (f"; the newest one is up to {max(gaps)} stages before" if gaps else ""))
    learned = {str(raw["searches"][i].get("state")) for i in train}
    other = [i for i in idx if d.hist[i][1] and d.state[i] not in learned]
    if other:
        log(f"warning: the newest history of {len(other)} of {len(idx)} stages comes from an account state that the model "
            "did not learn from")
    return {s: [round(float(v), 6) for v in row] for s, row in zip(stages, scores)}


def build_net(d, width, n_features, ids):
    import torch
    from torch import nn

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.unit = nn.Embedding(len(ids) + 1, width)  # 0: a hero not seen in training
            self.kinds = nn.ModuleList(nn.Embedding(s, width) for s in d.kind_sizes)
            self.stats = nn.Linear(len(STATS) + 3, width)
            layer = dict(d_model=width, nhead=4, dim_feedforward=2 * width, dropout=0.1, batch_first=True)
            self.enemies = nn.TransformerEncoder(nn.TransformerEncoderLayer(**layer), 1, enable_nested_tensor=False)
            self.meet = nn.TransformerDecoder(nn.TransformerDecoderLayer(**layer), 1)
            self.pair = nn.Linear(width, width)
            self.norm = nn.LayerNorm(3 * width)  # without it the pair term grew until the loss was no number
            self.body = nn.Sequential(nn.Linear(3 * width + n_features, 2 * width), nn.GELU(), nn.Dropout(0.1),
                                      nn.Linear(2 * width, width), nn.GELU())
            self.heads = nn.Linear(width, 4)  # place, win, time, damage share

        def forward(self, own, own_attrs, enemy, attrs, stats, teams, x):
            there = enemy >= 0
            e = self.unit(enemy.clamp(min=0)) + sum(k(attrs[..., n]) for n, k in enumerate(self.kinds)) + self.stats(stats)
            e = self.enemies(e, src_key_padding_mask=~there)
            h = self.unit(own) + sum(k(own_attrs[:, n]) for n, k in enumerate(self.kinds))
            h = self.meet(h.expand(len(e), -1, -1), e, memory_key_padding_mask=~there)
            t = h[:, teams]  # search x team x hero x width
            p = self.pair(t)
            pairs = (p.sum(2) ** 2 - (p ** 2).sum(2)) / 2  # the sum over pairs of heroes
            m = ((e * there[..., None]).sum(1) / there.sum(1, keepdim=True))[:, None].expand(-1, len(teams), -1)
            return self.heads(self.body(torch.cat([self.norm(torch.cat([t.mean(2), pairs / 10, m], -1)), x], -1)))
    return Net()


def fit_net(d, train, test, variant, seed, log, far=False, epochs=EPOCHS, width=48):
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    import torch
    from torch.nn import functional as F
    torch.use_deterministic_algorithms(True)

    def run(train, n_epochs, check=None):
        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)
        x, _ = features(d, train, variant, far)
        mean, std = x[train].mean((0, 1)), x[train].std((0, 1)) + 1e-6
        # everything moves to the card once: a copy of a temporary array per batch gave other numbers in each run, and NaN
        x = torch.tensor(np.clip((x - mean) / std, -5, 5), device=dev)
        ids = {t: n for n, t in enumerate(sorted({d.pool[i] for i in range(len(d.pool))} | set(
            d.enemy[train].ravel()) - {0}), 1)}
        s_mean = d.enemy_stats[train].mean((0, 1))
        s_std = d.enemy_stats[train].std((0, 1)) + 1e-6
        to = lambda a, **k: torch.tensor(a, device=dev, **k)
        stats = to((d.enemy_stats - s_mean) / s_std, dtype=torch.float32)
        enemy = to(np.where(d.enemy > 0, np.vectorize(lambda t: ids.get(t, 0))(d.enemy), -1))
        attrs, own_attrs, teams = to(d.enemy_attrs), to(d.hero_attrs), to(d.teams)
        own = to([ids[t] for t in d.pool])
        win, secs, share = to(d.win), to(d.secs / rank.BATTLE_SECS), to(d.share)
        gain = to(np.array(GAINS[0], np.float32)[d.grade])
        net = build_net(d, width, x.shape[-1], ids).to(dev)
        opt = torch.optim.AdamW(net.parameters(), weight_decay=0.05)
        rows = won(d, train)
        batch = 8
        steps = n_epochs * -(-len(rows) // batch)
        sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=max(steps, 2))

        def forward(b):
            hide = enemy[b]
            if net.training:  # some enemies are unknown in training, as a new one will be
                hide = torch.where((torch.rand(hide.shape, device=dev) < 0.15) & (hide >= 0), 0, hide)
            return net(own, own_attrs, hide, attrs[b], stats[b], teams, x[b])

        def predict(idx):
            net.eval()
            with torch.no_grad():
                return np.concatenate([forward(to(np.array(idx[n:n + 16])))[..., 0].cpu().numpy()
                                       for n in range(0, len(idx), 16)])
        best = None
        for epoch in range(1, n_epochs + 1):
            net.train()
            perm = to(rng.permutation(rows))
            for n in range(0, len(perm), batch):
                b = perm[n:n + batch]
                o = forward(b)
                aim = gain[b] / gain[b].sum(1, keepdim=True)
                loss = -(aim * F.log_softmax(o[..., 0], 1)).sum(1).mean()
                loss = loss + F.binary_cross_entropy_with_logits(o[..., 1], win[b])
                loss = loss + ((o[..., 2] - secs[b]) ** 2 * win[b]).sum() / win[b].sum()
                loss = loss + ((o[..., 3] - share[b]) ** 2).mean()
                if not torch.isfinite(loss):  # seen on a card that misreads a word now and then: never a result
                    raise RuntimeError(f"the loss is no number in epoch {epoch}; run it again")
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
                sched.step()
            if check is not None and epoch % 2 == 0:
                q = quality(d, predict(check), check)
                if best is None or q < best[0]:
                    best = (q, epoch)
        return predict, best
    with card.sound(log) as dev:
        torch.set_num_threads(1 if dev == "cuda" else THREADS)
        fit, check = inner(d, train)
        _, best = run(fit, epochs, check)
        log(f"inner {best[0]:.3f}: epoch {best[1]} of {epochs} on {dev}")
        # shortcut: the final fit runs the chosen number of epochs with its own schedule, not a stopped one
        predict, _ = run(train, best[1])
        return predict(test)


def seen_features(d, i, weights, score, played):
    """What the results of the teams `played` on search `i` say of every team (team x feature). It reads no other result
    of search `i`. `weights`: how much each other search counts; one whose results agree counts more."""
    use = np.flatnonzero(weights)
    got = d.value[i][played]
    apart = ((d.value[use][:, played] - got) ** 2).mean(1)
    cols = [score, rank_places(score) / len(score)]
    for width in (0.03, 0.2):
        w = weights[use] * np.exp(-(apart - apart.min()) / width)
        w /= w.sum()
        fast = w @ d.speed[use]
        cols += [fast, rank_places(fast) / len(fast), w @ d.win[use]]
    usual = w @ d.value[use]
    shared = d.member @ d.member[played].T  # heroes in common: team x played
    k = 4.0 ** shared
    k /= k.sum(1, keepdims=True)
    cols += [k @ got, k @ (got - usual[played]), (shared * (got > 0)).max(1), (shared * (got <= 0)).max(1),
             np.full(len(score), got.max()), np.full(len(score), (got > 0).mean()), np.full(len(score), len(played))]
    return np.stack(cols, 1).astype(np.float32)


def live_order(d, i, weights, score, booster):
    """The order in which search `i` plays its teams: the first by `score`, and after each count of LOOKS the rest by
    what `booster` makes of the results so far."""
    played = np.argsort(-score, kind="stable")[:LOOKS[0]]
    for n in (*(n for n in LOOKS[1:] if n < len(score)), len(score)):
        guess = booster.predict(seen_features(d, i, weights, score, played), num_threads=THREADS)
        guess[played] = -np.inf
        played = np.concatenate([played, np.argsort(-guess, kind="stable")[:n - len(played)]])
    return played


def fit_live(d, train, test, variant, seed, log, far):
    """Trees for the first battles, then trees that also see the results so far. Those learn from training searches
    whose first scores come from trees that did not train on them, as it will be in the test."""
    settings, _ = choose(d, [inner(d, train)], variant, "lambdarank", seed, log, far)

    def first_scores(train, idx):
        x, _ = features(d, train, variant, far)
        return scale(predict(boost(d, x, train, "lambdarank", seed, *settings), x, idx))
    weights = known_weights(d, train, far)["state"]
    weights /= np.maximum(weights.sum(1, keepdims=True), 1e-12)
    if variant == "B":
        past = past_weights(d)["decay20"]
        weights += 2 * past / np.maximum(past.sum(1, keepdims=True), 1e-12)
    rng = np.random.default_rng(seed)
    rows, y, groups = [], [], []
    for f in range(split.FOLDS):
        held, rest = hold_out(d, train, f)
        held = won(d, held)
        if not len(held) or not len(rest):
            continue
        for i, score in zip(held, first_scores(rest, held)):
            order = np.argsort(-score, kind="stable")
            for n in LOOKS:
                if d.grade[i][order[:n]].max() == 5:  # found: the rest of the order no longer matters
                    break
                left = order[n:]
                take = np.unique(np.concatenate([left[:150], left[d.grade[i][left] >= 3][:100],
                                                 rng.choice(left, min(100, len(left)), replace=False)]))
                rows.append(seen_features(d, i, weights[i], score, order[:n])[take])
                y.append(d.grade[i][take])
                groups.append(len(take))
    first = first_scores(train, test)
    if not rows:  # the first battles always find the best team: nothing to learn from
        return first
    booster = train_trees(np.concatenate(rows), np.concatenate(y), groups, "lambdarank", seed, 15, settings[1], 200)
    out = np.empty(first.shape, np.float32)
    for n, i in enumerate(test):
        out[n][live_order(d, i, weights[i], first[n], booster)] = -np.arange(first.shape[1])
    return out


def fit(d, train, test, model, variant, seed, log, far=False):
    """The scores (search x team) of the searches `test` from a model trained on `train`."""
    train = np.array(train, int)
    if model in MIX:  # the mean of the models' scores, each on the same scale within a search
        return sum(scale(fit(d, train, test, m, variant, seed, log, far)) for m in MIX[model])
    if model == "speed":  # no training: the mean speed on the previous 50 stages (A: on the training searches)
        w = past_weights(d)["window"] if variant == "B" else known_weights(d, train)["all"]
        return w[test] @ d.speed / w[test].sum(1, keepdims=True)
    if model == "live":
        return fit_live(d, train, test, variant, seed, log, far)
    if model == "net":
        return fit_net(d, train, test, variant, seed, log, far)
    return fit_trees(d, train, test, variant, model, seed, log, far)


def saved_model(a, raw):
    d = Data(raw)
    train = split.parts(d.searches)[a.part]["train"] if a.part else list(range(len(d.searches)))
    model = learn(d, train, a.seed, lambda t: print(t, flush=True))
    print(f"{model['model']} of {len(train)} searches, digest {model['digest']}")
    return dict(model, part=a.part, split=split.digest(d.searches))


def order_file(a, raw):
    text = Path(a.model).read_bytes()
    model = json.loads(text)
    stages = a.stages
    if stages is None:
        if not model["part"]:
            raise ValueError("say which stages: --stages")
        stages = sorted({raw["searches"][i]["stage"] for i in split.parts(raw["searches"])[model["part"]]["test"]})
    return {"pool": model["pool"], "size": model["size"], "scores": order_stages(model, raw, stages, a.missing),
            "model": hashlib.sha256(text).hexdigest()[:16], "part": model["part"], "split": model["split"],
            "seasons": sorted({raw["stages"][str(s)]["season"] for s in stages}), "missing": a.missing}


def stage_list(text):
    """`1-5,9` as a list of stages."""
    out = []
    for part in text.split(","):
        first, _, last = part.partition("-")
        out += range(int(first), int(last or first) + 1)
    return sorted(set(out))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.learn_net", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train", help="learn from every search and save the model")
    t.add_argument("data")
    t.add_argument("--part", choices=("late",), help="only the training part of this test, to judge the model on the rest")
    o = sub.add_parser("order", help="write the scores of all teams for given stages, for a search")
    o.add_argument("model", help="a file by `train`")
    o.add_argument("data")
    o.add_argument("--stages", type=stage_list, help="such as 1-5,9 (a model of the late part: that test's stages)")
    o.add_argument("--missing", type=int, default=0, help="leave out the newest N of the earlier stages")
    s = sub.add_parser("scores", help="the back-test of all parts")
    s.add_argument("data")
    s.add_argument("--model", choices=("speed", "regression", "lambdarank", "net", "live", *MIX), default="lambdarank")
    s.add_argument("--variant", choices=("A", "B"), default="B")
    s.add_argument("--parts", default="block,lines,late")
    s.add_argument("--mean", nargs="+", help="files of scores to take the mean of; nothing is trained")
    for p in (t, o, s):
        p.add_argument("--out", required=True, help="the file to write (outside the repo)")
    for p in (t, s):
        p.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    if a.cmd == "order" and a.missing < 0:
        ap.error("--missing counts stages, 0 or more")
    try:
        out = paths.ensure_outside_repo(a.out)
    except paths.InsideRepoError as e:
        print(e, file=sys.stderr)
        return 2
    with open(a.data, encoding="utf-8") as f:
        raw = json.load(f)
    try:
        split.need_season(raw)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    if a.cmd != "scores":
        try:
            result = saved_model(a, raw) if a.cmd == "train" else order_file(a, raw)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        out.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
        print(f"{out}: {hashlib.sha256(out.read_bytes()).hexdigest()[:16]}")
        return 0
    if a.mean:
        try:
            result = mean_of([json.loads(Path(p).read_text(encoding="utf-8")) for p in a.mean],
                             split.digest(raw["searches"]))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
        out.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
        return 0
    d = Data(raw)
    result = {"split": split.digest(d.searches), "name": f"{a.model} {a.variant}", "seed": a.seed, "scores": {}}
    goal = set(d.targets.tolist())
    for part, p in split.parts(d.searches).items():
        kind = "block" if part.startswith("block") else part
        test = [i for i in p["test"] if i in goal]
        if kind not in a.parts.split(",") or not test:
            continue
        scores = fit(d, p["train"], test, a.model, a.variant, a.seed, lambda t: print(f"{part}: {t}", flush=True),
                     far=part == "lines")
        result["scores"].setdefault(kind, {}).update(
            {split.name(d.searches[i]): [round(float(v), 6) for v in s] for i, s in zip(test, scores)})
        with open(out, "w", encoding="utf-8", newline="\n") as f:  # after each part, so that a stopped run keeps its parts
            json.dump(result, f, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
