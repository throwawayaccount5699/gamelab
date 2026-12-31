"""Where a cell of the battle board stands, and the client's short number form (WEB-9 step 1). webui/src/parts/Board.jsx draws the board.

- **Positions.** A cell is odd-r `(col, row)`: world x = sqrt(3) * HEX_R * (col + 0.5 * (row & 1)), world y = 1.5 * HEX_R *
  row, as the lineup's stored `pos` (MEASURED: 54,316 of 54,316 tiles). Python's
  `&` makes a negative odd row odd, as the lattice needs. MEASURED 1 run: 50 of 50 pet units of 25
  saved winning battles stand at the first tick on their slot's cell (the history store, current pack, the engine's own
  first tick); heroes 155 of 155, subordinate heroes 6 of 6.
- **Short numbers.** `short` follows the client's `ed.numberFormat35`, English branch (READ IN CODE
  WORK/decompiled/hu_game_base.lua 39497-39533): checked from the top, T (divide by 1e12) from 1e14, B (1e9) from 1e11,
  M (1e6) from 1e8, K (1e3) from 1e5; math.floor of the scaled value, with the thousands separator kept (`99,999K`);
  below 1e5 the client uses `addThousandsSeparator`, which adds no separator under 10,000 (`1250M`, `9999`), (hu_game_base.lua 39925-39952) and we floor to an integer. The
  client's battle-statistics damage label (`HeroDataItem`, WORK/decompiled/hu_game_module2.lua 282058, with the pet's
  282516) and the hero detail's attribute values (`HeroDetailAttributesView`, hu_game_module3.lua 97076) call
  `ed.numberFormat35`; the other formats (24 on combat power and guild screens, 46 on guild bosses) are not used here.
  The sign is kept by working on the magnitude (ours; the client's floor would round -99.5 to -100).
"""
import math

from tools.formation_card import HEX_R


def _sep(n):
    """The client's `addThousandsSeparator`: a number under 10,000 in magnitude comes back unchanged (hu_game_base.lua 39925-39952)."""
    return f"{n:,}" if n >= 10000 else str(n)


def short(v):
    """The client's short number (module docstring); `-` for None, NaN and infinity."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(v):
        return "-"
    a, sign = abs(v), "-" if v < 0 else ""
    for limit, div, suffix in ((1e14, 1e12, "T"), (1e11, 1e9, "B"), (1e8, 1e6, "M"), (1e5, 1e3, "K")):
        if a >= limit:
            return f"{sign}{_sep(math.floor(a / div))}{suffix}"
    n = math.floor(a)
    return f"{sign if n else ''}{_sep(n)}"


def full(v):
    """Thousands separators, at most 2 decimals, trailing zeros dropped; `-` for None, NaN and infinity."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    if not math.isfinite(v):
        return "-"
    text = f"{v:,.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def world(cell):
    """World (x, y) of an odd-r cell (col, row), larger y further up the screen."""
    col, row = cell
    return HEX_R * math.sqrt(3) * (col + 0.5 * (row & 1)), HEX_R * 1.5 * row
