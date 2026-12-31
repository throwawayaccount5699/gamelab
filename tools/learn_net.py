"""Learned orders of teams: boosted trees and a small set net, judged by `tools.learn rank` (OPT-80).

Why: a search plays every team of a pool; a good order would find the best team in a fraction of the battles. The
model only orders teams; the simulator plays them and decides.

    WORK/learn/net-env/bin/python -m tools.learn_net DATA --out FILE [--model speed|regression|lambdarank|net|live|trees]
                                                     [--variant A|B] [--parts block,lines,late] [--seed N]
    WORK/learn/net-env/bin/python -m tools.learn_net DATA --out FILE --mean FILE FILE...

DATA is the file of `tools.learn export`; FILE gets the scores of the test searches of each part, with the digest of
the split. `--mean` writes the mean of files of scores, each on the same scale within a search. The command needs numpy
with lightgbm or torch: a separate environment in the work folder, not the project's.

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

Settings (tree size, rounds, epochs) are chosen on an inner split of the training searches, never on the test.
"""
import argparse
import itertools
import json
import os
import sys
from pathlib import Path

import numpy as np

from gamelab import paths
from gamelab.learn import rank, split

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
    """The searches as arrays; axis 0 is the search, axis 1 the team in key order."""

    def __init__(self, raw):
        self.searches = ss = raw["searches"]
        self.pool = raw["pool"]
        self.teams = np.array(list(itertools.combinations(range(len(self.pool)), raw["k"])))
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
        self.line = np.array([s["line"] for s in ss])
        self.number = np.array([s["number"] for s in ss])
        self.state = np.array([str(s.get("state")) for s in ss])
        self.hist = rank.history(ss)
        self.targets = np.array(rank.targets(ss, self.hist), int)
        heroes = raw["heroes"]
        kinds = {k: {v: n for n, v in enumerate(sorted({str(h.get(k)) for h in heroes.values()}), 1)} for k in KINDS}

        def attrs(tid):  # a hero the files do not know: all 0
            h = heroes.get(str(tid)) or {}
            return [kinds[k].get(str(h.get(k)), 0) for k in KINDS]
        self.kind_sizes = [len(kinds[k]) + 1 for k in KINDS]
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
    allowed[:, train] = True
    near = (d.line[:, None] == d.line[None]) & (abs(d.number[:, None] - d.number[None]) <= NEAR_BLOCK)
    allowed &= ~near
    if far:
        allowed &= d.line[:, None] != d.line[None]
    ids = sorted(set(d.enemy.ravel()) - {0})
    bag = np.stack([(d.enemy == t).any(1) for t in ids], 1).astype(np.float32)
    idf = np.log(n / np.maximum(bag.sum(0), 1))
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
            m = w @ a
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
            add(f"enemy {k} {v}", ((d.enemy_attrs[..., n] == v) & there).sum(1)[:, None])
    return np.stack(cols, -1), names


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
    places = {(d.line[i], d.number[i] + m) for i in held for m in range(-split.MARGIN, split.MARGIN + 1)}
    return np.array(held, int), np.array([i for i in train if (d.line[i], d.number[i]) not in places], int)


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


def boost(d, train, variant, objective, seed, far, leaves, aim, rounds):
    """`(booster, feature names, predict)`: trees on the searches `train` that somebody won."""
    x, names = features(d, train, variant, far)
    idx = won(d, train)
    teams = sample(d, idx, seed)
    rows = np.concatenate([x[i][t] for i, t in zip(idx, teams)])
    y = np.concatenate([d.grade[i][t] for i, t in zip(idx, teams)])
    booster = train_trees(rows, y, [len(t) for t in teams], objective, seed, leaves, aim, rounds)

    def predict(idx, rounds=None):
        return booster.predict(x[idx].reshape(-1, x.shape[-1]), num_iteration=rounds,
                               num_threads=THREADS).reshape(len(idx), -1)
    return booster, names, predict


def train_trees(rows, y, groups, objective, seed, leaves, aim, rounds):
    import lightgbm as lgb
    if objective == "regression":
        y, groups = np.log2(1 + np.array(GAINS[aim]))[y], None
    params = {"objective": objective, "num_leaves": leaves, "learning_rate": 0.05, "min_data_in_leaf": 200,
              "feature_fraction": 0.5, "bagging_fraction": 0.7, "bagging_freq": 1, "lambda_l2": 5, "seed": seed,
              "deterministic": True, "force_row_wise": True, "num_threads": THREADS, "verbose": -1,
              "lambdarank_truncation_level": 100, "label_gain": GAINS[aim]}
    return lgb.train(params, lgb.Dataset(rows, y, group=groups), rounds)


def choose(d, train, variant, objective, seed, log, far):
    """`(leaves, aim, rounds)` that are best on the inner split."""
    fit, check = inner(d, train)
    tried = {}
    for leaves, aim in itertools.product((7, 31), range(len(GAINS))):
        _, _, predict = boost(d, fit, variant, objective, seed, far, leaves, aim, ROUNDS[-1])
        tried.update({(leaves, aim, r): quality(d, predict(check, r), check) for r in ROUNDS})
    best = min(tried, key=tried.get)
    log(f"inner {tried[best]:.3f}: {best[0]} leaves, gains {best[1]}, {best[2]} rounds")
    return best


def fit_trees(d, train, test, variant, objective, seed, log, far):
    booster, names, predict = boost(d, train, variant, objective, seed, far,
                                    *choose(d, train, variant, objective, seed, log, far))
    gain = booster.feature_importance("gain")
    log("gain: " + ", ".join(names[i] for i in np.argsort(-gain)[:6]))
    return predict(test)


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
    torch.set_num_threads(1 if torch.cuda.is_available() else THREADS)
    dev = "cuda" if torch.cuda.is_available() else "cpu"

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
    settings = choose(d, train, variant, "lambdarank", seed, log, far)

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
        for i, score in zip(held, scale(boost(d, rest, variant, "lambdarank", seed, far, *settings)[2](held))):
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
    first = scale(boost(d, train, variant, "lambdarank", seed, far, *settings)[2](test))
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


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.learn_net", description=__doc__.split("\n")[0])
    ap.add_argument("data")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", choices=("speed", "regression", "lambdarank", "net", "live", *MIX), default="lambdarank")
    ap.add_argument("--variant", choices=("A", "B"), default="B")
    ap.add_argument("--parts", default="block,lines,late")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--mean", nargs="+", help="files of scores to take the mean of; nothing is trained")
    a = ap.parse_args(argv)
    try:
        out = paths.ensure_outside_repo(a.out)
    except paths.InsideRepoError as e:
        print(e, file=sys.stderr)
        return 2
    with open(a.data, encoding="utf-8") as f:
        raw = json.load(f)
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
