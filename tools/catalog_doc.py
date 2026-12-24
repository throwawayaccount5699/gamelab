"""The message catalog (docs/protocol/messages.md) read and edited as data (PROTO-8).

Why: the catalog table is hand-written evidence plus generated rows, so nothing may regenerate it (`tools.catalog`
would drop the evidence of the IMPLEMENTED rows). Statuses, evidence markers and the Totals paragraph are edited in
place instead, and every other byte of the text stays as it was. Needs no game files.

    python -m tools.catalog_doc [PATH]                          # prints the counts, exit 1 if Totals disagrees
    python -m tools.catalog_doc [PATH] --fix-totals --as-of YYYY-MM-DD

A table row is a line that starts with "| `" and has seven cells (ID, Name, Dir, Pair, Feature, Status, Evidence);
both tables of the doc (gate, world-map) qualify. The statuses are the five of docs/protocol/README.md.
Writes: the only file written is the catalog doc, whose content is counts (no game data), and
the target is fixed to docs/protocol/messages.md or a path outside the repo (`check_target`), so there is no
`ensure_outside_repo()` call.
The evidence marker is the text after "; " at the end of the Evidence cell, "decoded: yes" (older texts: "decoded: 3 frames
in 1 captures"): `promote` appends it, or replaces an existing one of either form.
"""
import argparse
import re
import sys
from collections import namedtuple
from pathlib import Path

STATUSES = ("SEEN", "SCHEMA", "DECODED", "IMPLEMENTED", "VERIFIED")
DIRECTIONS = ("C→S", "S→C", "push")
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "docs" / "protocol" / "messages.md"

def check_target(path):
    """Refuse a write target inside the repo other than the committed catalog doc (which has no game data: counts
    only). A path outside the repo (tests) passes. Raises ValueError."""
    p = Path(path).resolve()
    if p != DEFAULT_PATH.resolve() and p.is_relative_to(DEFAULT_PATH.parent.parent.parent.resolve()):
        raise ValueError(f"refusing to write {path}: inside the repo and not docs/protocol/messages.md")


Row = namedtuple("Row", "line id direction status cells")

_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_MARKER = re.compile(r"; decoded: .*$")
_AS_OF = re.compile(r"recounted from the table on (\d{4}-\d{2}-\d{2})")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def _cells(line):
    return [c.strip() for c in _CELL_SPLIT.split(line.rstrip("\n").strip())[1:-1]]


def rows(text):
    """One Row per table row of both tables; ValueError naming the line for a bad row, status or duplicate key."""
    out, seen = [], {}
    for n, line in enumerate(text.split("\n"), 1):
        if not line.startswith("| `"):
            continue
        cells = _cells(line)
        if len(cells) != 7:
            raise ValueError(f"line {n}: {len(cells)} cells, expected 7")
        rid, direction, status = cells[0].strip("`"), cells[2], cells[5]
        if status not in STATUSES:
            raise ValueError(f"line {n}: status {status!r} is not one of {', '.join(STATUSES)}")
        key = (rid, direction)
        if key in seen:
            raise ValueError(f"line {n}: duplicate row {key}, first at line {seen[key]}")
        seen[key] = n
        out.append(Row(n, rid, direction, status, tuple(cells)))
    return out


def counts(rs):
    """{"rows": n, "dir": {direction: n}, "status": {status: n}}."""
    c = {"rows": len(rs), "dir": {}, "status": {}}
    for r in rs:
        c["dir"][r.direction] = c["dir"].get(r.direction, 0) + 1
        c["status"][r.status] = c["status"].get(r.status, 0) + 1
    return c


def _n(v):
    return f"{v:,}"


def totals_paragraph(c, as_of):
    """The Totals paragraph, with the committed wording and line breaks (no trailing newline)."""
    d, s = c["dir"], c["status"]
    sts = [x for x in STATUSES if s.get(x, 0) or x != "SEEN"]
    parts = [f"{_n(s.get(x, 0))} {x}" for x in sts]
    return (f"Totals: {_n(c['rows'])} table rows ({_n(d.get('C→S', 0))} C→S, {_n(d.get('S→C', 0))} S→C, "
            f"{_n(d.get('push', 0))} push), {', '.join(parts[:2])},\n"
            f"{', '.join(parts[2:])} (recounted from the table on {as_of}; the rows come from the "
            "shipped and hot-update schema sets).")


def _span(text):
    m = re.search(r"^Totals:.*?(?=\n\s*\n|\Z)", text, re.S | re.M)
    if not m:
        raise ValueError("no 'Totals:' paragraph")
    return m


def set_totals(text, c, as_of):
    if not _DATE.match(as_of or ""):
        raise ValueError(f"as_of {as_of!r} is not YYYY-MM-DD")
    m = _span(text)
    return text[:m.start()] + totals_paragraph(c, as_of) + text[m.end():]


def totals_agree(text):
    """True when the committed Totals paragraph is exactly what the table produces (date taken from it)."""
    m = _span(text)
    d = _AS_OF.search(m.group(0))
    return bool(d) and m.group(0) == totals_paragraph(counts(rows(text)), d.group(1))


def promote(text, decoded):
    """SCHEMA/SEEN rows named in `decoded` {(ID, direction): marker} become DECODED; IMPLEMENTED and VERIFIED keep
    their status; all gain or replace the Evidence marker. Every other byte is unchanged."""
    by_key = {(r.id, r.direction): r for r in rows(text)}
    for key in decoded:
        if key not in by_key:
            raise ValueError(f"decoded key {key} matches no row")
    lines = text.split("\n")
    for key, marker in decoded.items():
        r = by_key[key]
        cells = list(r.cells)
        if cells[5] in ("SEEN", "SCHEMA"):
            cells[5] = "DECODED"
        ev = _MARKER.sub("", cells[6]) + "; " + marker
        old = lines[r.line - 1]
        # Rebuild only the touched cells, keeping the line's own spacing.
        parts = _CELL_SPLIT.split(old)
        parts[7] = " " + ev + " "
        parts[6] = " " + cells[5] + " "
        lines[r.line - 1] = "|".join(parts)
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("path", nargs="?", default=str(DEFAULT_PATH))
    ap.add_argument("--fix-totals", action="store_true")
    ap.add_argument("--as-of")
    a = ap.parse_args(argv)
    p = Path(a.path)
    text = p.read_text(encoding="utf-8")
    c = counts(rows(text))
    if a.fix_totals:
        if not a.as_of:
            ap.error("--fix-totals needs --as-of YYYY-MM-DD")
        try:
            check_target(p)
        except ValueError as e:
            ap.error(str(e))
        try:
            new = set_totals(text, c, a.as_of)
        except ValueError as e:
            ap.error(str(e))
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
        text = new
    d, s = c["dir"], c["status"]
    ok = totals_agree(text)
    print(f"{_n(c['rows'])} rows ({_n(d.get('C→S', 0))} C→S, {_n(d.get('S→C', 0))} S→C, {_n(d.get('push', 0))} push): "
          + ", ".join(f"{_n(s.get(x, 0))} {x}" for x in STATUSES if s.get(x, 0) or x != "SEEN")
          + ("; the Totals paragraph agrees" if ok else "; the Totals paragraph DISAGREES"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
