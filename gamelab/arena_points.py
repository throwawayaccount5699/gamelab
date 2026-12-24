"""The arena's score step, and the choice among the listed opponents, as pure numbers (OPT-48).

Why: an arena win against a stronger opponent pays more than one against a weaker opponent, so "which one to attack" is
the highest expected points, not the highest chance. The rule is the server's; the client holds no formula: its
`LocalArena_RankEloK1` and `LocalArena_PointCoefficientK1` are 0 (READ IN CONFIG, `Param`), and its arena model copies the
`scoreChange` of the reply (READ IN CODE, hu_game_module2.lua 67441-67499). So it is arithmetic from measurement:
- own change = floor(K x (S - E) + 0.5), S 1 for a win and 0 for a loss, E = 1 / (1 + 10^((other - own) / SCALE)):
  MEASURED, 64 of 64 recorded score changes (challenges and history entries), 1 run; `tools.arena census` counts it.
- the other side's change is minus the own: MEASURED, 64 of 64.
Other tiers, the hall ranking and promotion matches are ASSUMED not covered, and
the rounding at an exact half is ASSUMED (no recorded change lands on one).
"""
import math

K = 20
SCALE = 400


def _score(name, x):
    if isinstance(x, bool) or not isinstance(x, int) or x < 0:
        raise ValueError(f"{name} must be a whole number of 0 or more, not {x!r}")


def expected(own, other):
    """The share of a win the rule expects of `own` against `other`, 0 to 1."""
    _score("own", own)
    _score("other", other)
    try:
        return 1 / (1 + 10 ** ((other - own) / SCALE))
    except OverflowError:
        return 0.0


def round_half_up(x):
    return math.floor(x + 0.5)


def score_delta(own, other, won):
    """The change of the own score after a win (`won` True) or a loss."""
    if not isinstance(won, bool):
        raise ValueError(f"won must be True or False, not {won!r}")
    return round_half_up(K * ((1 if won else 0) - expected(own, other)))


def points(own, other):
    """(change for a win, change for a loss)."""
    return score_delta(own, other, True), score_delta(own, other, False)


def worth(p, win, loss):
    """The expected points at a chance `p` of a win."""
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 <= p <= 1:  # NaN fails the range
        raise ValueError(f"p must be a number from 0 to 1, not {p!r}")
    return p * win + (1 - p) * loss


def needed_chance(win, loss, target):
    """The chance of a win at which an opponent is worth `target` points; None when no chance reaches it."""
    if win == loss:
        return None
    x = (target - loss) / (win - loss)
    if x > 1:
        return None
    return 0.0 if x <= 0 else x


def choose(rows):
    """(index, clear) of the opponent worth the most. A row is None (not simulated) or `(worth, worth_low, worth_high,
    p)`; ties go to the higher `p`, then to the lower index. `clear`: no other row's `worth_high` is above the chosen
    row's `worth_low`. No row to choose from: `(None, False)`."""
    known = [i for i, r in enumerate(rows) if r is not None]
    if not known:
        return None, False
    best = max(known, key=lambda i: (rows[i][0], rows[i][3], -i))
    return best, all(rows[i][2] <= rows[best][1] for i in known if i != best)
