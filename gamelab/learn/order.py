"""Move order for `tools.team_split.improve`, learned from the run's own lookups (OPT-53).

Why: a first-improvement climb takes the first move that beats the current team, so trying the likely moves first
saves lookups. This module only reorders the moves `improve` would try anyway; every accepted move is still an
engine result, so the answer is never the model's guess.

Evidence (MEASURED, probe on the three stored Dream Realm tables, 90 climbs of 30 starts each, one-hero swaps from
the bench):
- This ordering (a ridge on one indicator per hero, refit on the run's scored teams, `lam` 1, `min_obs` 8, value
  log mean damage) reached the table's best within 150 lookups in 85 of 90 climbs, against 30 of 90 for the fixed
  bench order. With `lam` and `min_obs` chosen on the other two tables: 85 of 90.
- Hero effects do not carry between bosses (rank correlation between tables -0.40, 0.08, 0.67; a pooled prior
  reached the best within 150 in 3 of 30 climbs, the run-only model in 30 of 30), so nothing is stored: one model
  is fitted per field from this run's lookups.

A candidate is `(text, teams, bench, spare, changed fields)` as `team_split.moves` yields it; a team is
`(heroes, squares, artifact)`; the first word of `text` is the move's kind. Features of a team are its heroes and a
nonzero artifact. Squares are not features (OPT-49 owns placement).

Moves are reordered only inside their kind, and the kinds stay in the order `moves` yields them. A square move's gain
is always 0, so a sort over all kinds put every square move ahead of each hero change predicted to lose, which is most
of them: on the stored tables that was worse than the sort inside kinds (MEASURED, `python -m tools.learn backtest`).

The gain is predicted new minus predicted current, never minus the current team's measured score: the difference of
those is the current team's residual, which differs between fields and would push all moves of one field back.
"""

import math

from gamelab.learn import ridge


class MoveOrder:
    """`value(score)` maps a cached score (never None) to the number to learn, for example log mean damage.
    `order(cands, teams, cache)` returns the candidates grouped by kind (first appearance), each group sorted by
    predicted gain, best first, ties in their original order; moves with a cached None score go last. `cache` is `improve`'s `{(field, team): score}` in the order the scores were taken."""

    def __init__(self, value, lam=1.0, min_obs=8):
        self.value = value
        self.lam = lam
        self.min_obs = min_obs
        self._observed = {}
        self._passes = 0

    @staticmethod
    def features(team):
        keys = [("h", h) for h in team[0]]
        if team[2]:
            keys.append(("a", team[2]))
        return keys

    def _value(self, score):
        v = self.value(score)
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"value returned {v!r}, not a finite number")
        return float(v)

    def order(self, cands, teams, cache):
        cands = list(cands)
        fields = {}
        observed = {}
        for (f, team), score in cache.items():
            if score is None:
                continue
            fields.setdefault(f, []).append((self.features(team), self._value(score)))
        models = {}
        for f in sorted(fields):
            observed[f] = len(fields[f])
            if len(fields[f]) >= self.min_obs:
                models[f] = ridge.fit(fields[f], self.lam)
        self._observed = observed
        self._passes += bool(models)

        kinds = []
        scored = []
        for i, c in enumerate(cands):
            text, nt, changed = c[0], c[1], c[4]
            kind = text.split(" ", 1)[0]
            if kind not in kinds:
                kinds.append(kind)
            if any((f, nt[f]) in cache and cache[(f, nt[f])] is None for f in changed):
                scored.append((1, 0, 0.0, i, c))
                continue
            gain = 0.0
            for f in changed:
                if f in models:
                    gain += (ridge.predict(models[f], self.features(nt[f])) -
                             ridge.predict(models[f], self.features(teams[f])))
            scored.append((0, kinds.index(kind), -round(gain, 9), i, c))
        scored.sort(key=lambda x: x[:4])
        return [x[4] for x in scored]

    def info(self):
        """The settings, the passes a fitted model ordered, and the scored teams per field at the last `order` call."""
        return {"lam": self.lam, "min_obs": self.min_obs, "passes": self._passes,
                "observed": [[f, n] for f, n in sorted(self._observed.items())]}
