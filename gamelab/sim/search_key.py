"""OPT-65: the one score every formation search ranks by: more wins, then less battle time, then more damage.

Why. Maintainer decision 2026-12-19: a battle is 90 s, and where the most damage is not the mode's score the best
formation is the one that wins the fastest. The key was (wins, damage), which can show a slower team on a stage that is
already won.

`ms` is the engine's `rounds[].battleMs` (steps of 125 ms; READ IN CODE tests/test_rules_time.py), summed over the
**won** seeds only. Not `battleSecs`: whole seconds tie too often and would hand most decisions back to damage.
Why the won seeds only: time is compared only between equal win counts, so the time of a loss adds nothing, and a
fast loss must not look good.

Why damage stays as the third key: below one win every team ties on time (`ms` 0), and the placement search needs a
gradient to reach its first win (docs/sim/optimizer.md, "Placement (OPT-2)").

A damage mode passes `ms` 0 for every battle, so its order is by (wins, damage) as before.

`Score` is a frozen dataclass and not a tuple: it cannot be unpacked or indexed and it compares only with another
`Score`, so code that still treats a score as `(wins, damage)` raises instead of reading the time as damage.

Saved rows: `row` writes one, with `ms` only for a timed run (`KEY_TIME` names the key in the file's inputs);
`row_key` ranks one. A row without `ms` (every file saved before this key) ranks as it did, by (wins, damage).

The module lives in `gamelab/sim/` because the key decides results (`tools.stage_pngs.code_digest` hashes this
folder), and it imports only the standard library, so the site server can use it without the engine.
"""
import dataclasses
import functools

KEY_TIME = "time"
# OPT-82: a full win holds with so many wins of at most so many battles on fresh seeds, none of them one of the first `HOLD_SKIP` of
# `rng.battle_seeds` (the test seeds and the measurements use those)
HOLD_WINS, HOLD_BATTLES, HOLD_SKIP = 8, 10, 14


@functools.total_ordering
@dataclasses.dataclass(frozen=True)
class Score:
    """Wins, the milliseconds of the won battles, and the damage of every battle, over the seeds played."""
    wins: int = 0
    ms: int = 0
    damage: int = 0

    def key(self):
        """Larger is better: more wins, then less time, then more damage."""
        return (self.wins, -self.ms, self.damage)

    def __lt__(self, other):
        if not isinstance(other, Score):
            return NotImplemented
        return self.key() < other.key()

    def add(self, result, damage, ms):
        """This score plus one battle. A win is `result == 1`; anything else (a loss, a draw, None for a host error)
        is no win. `ms` counts only for a win; damage (None counts 0) always."""
        win = result == 1
        return Score(self.wins + win, self.ms + (ms if win else 0), self.damage + (damage or 0))


def total(results):
    """The Score of an iterable of (result, damage, ms), one per battle."""
    score = Score()
    for result, damage, ms in results:
        score = score.add(result, damage, ms)
    return score


def row(score, seeds, timed):
    """A Score as a saved row: wins, seeds and damage, plus `ms` when the run ranked by time."""
    out = {"wins": score.wins, "seeds": seeds, "damage": score.damage}
    if timed:
        out["ms"] = score.ms
    return out


def held(row):
    """Whether a saved row won its battles on fresh seeds (`confirm`: {"wins", "seeds"}, OPT-82). A row without them did not."""
    return row.get("confirm", {}).get("wins", 0) >= HOLD_WINS


def row_key(row):
    """What a saved row ranks by, larger is better. A row without `ms` ranks by (wins, damage), as it was saved. Between equal wins one
    that `held` comes first, so a faster one that only won the test seeds, or the same team with another artifact, does not pass it."""
    return (row["wins"], held(row), -row["ms"] if "ms" in row else 0, row["damage"])


def secs(row):
    """Mean seconds of a won battle of a saved row; None for a row without `ms` or without a win."""
    if "ms" not in row or not row["wins"]:
        return None
    return row["ms"] / 1000 / row["wins"]
