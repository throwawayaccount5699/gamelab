"""Ridge regression on indicator features, in the standard library (OPT-53).

Why: the boss searches (Dream Realm, Dream Hunt) order their climb's moves by what the run's own battles say
about each hero. MEASURED (probe, one run on the three stored Dream Realm tables, 90 climbs with a refit per pass):
a pure-Python solve took 1.2 s in all, so no numeric package is needed, and pure Python floats give the same bytes
on the Mac and the PC, which a BLAS does not promise.

A row is `(keys, y)`: the keys present (each worth 1) and the value. The model is `intercept + sum of the weights of
the keys present`. The intercept is not penalised; each weight is penalised by `lam`. The normal equations are
solved by Gaussian elimination with partial pivoting; keys are numbered in first-seen order, so the same rows in
the same order give the same bytes.
"""

import math


def _solve(a, b):
    n = len(a)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for i in range(n):
        p = i
        for r in range(i + 1, n):
            if abs(m[r][i]) > abs(m[p][i]):
                p = r
        m[i], m[p] = m[p], m[i]
        d = m[i][i]
        for j in range(i, n + 1):
            m[i][j] /= d
        for r in range(n):
            if r != i and m[r][i]:
                f = m[r][i]
                for j in range(i, n + 1):
                    m[r][j] -= f * m[i][j]
    return [m[i][n] for i in range(n)]


def fit(rows, lam=1.0):
    """Fit `rows` (a list of `(keys, y)`). Returns `{"intercept": float, "weights": {key: float}}`, the weights in
    first-seen key order. Raises ValueError for no rows, a `lam` that is not finite and above 0, a y that is not
    finite, or a key repeated within a row."""
    if not isinstance(lam, (int, float)) or isinstance(lam, bool) or not math.isfinite(lam) or lam <= 0:
        raise ValueError(f"lam must be finite and above 0, got {lam!r}")
    rows = list(rows)
    if not rows:
        raise ValueError("no rows to fit")
    index = {}
    prepared = []
    for keys, y in rows:
        if not math.isfinite(y):
            raise ValueError(f"y is not finite: {y!r}")
        keys = list(keys)
        seen = []
        for k in keys:
            if k in seen:
                raise ValueError(f"key {k!r} repeated in a row")
            seen.append(k)
            if k not in index:
                index[k] = len(index)
        prepared.append(([index[k] for k in keys], float(y)))
    n = len(index)
    a = [[0.0] * (n + 1) for _ in range(n + 1)]
    b = [0.0] * (n + 1)
    for idx, y in prepared:
        f = idx + [n]
        for i in f:
            b[i] += y
            for j in f:
                a[i][j] += 1.0
    for i in range(n):
        a[i][i] += lam
    w = _solve(a, b)
    return {"intercept": w[n], "weights": {k: w[i] for k, i in index.items()}}


def predict(model, keys):
    """The model's value for `keys`; a key the fit never saw counts 0."""
    weights = model["weights"]
    return model["intercept"] + sum(weights.get(k, 0.0) for k in keys)
