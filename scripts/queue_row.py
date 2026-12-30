"""Read and edit one row of the task queue, `queue.md` in the private notes folder (ENV-7).

Why: the open items are a file of the notes, no longer an issue. Reading all of it for one row costs thousands of tokens,
and two sessions that edit it by hand overwrite each other. These commands edit one row and print one line.

    .venv/bin/python scripts/queue_row.py show ID
    .venv/bin/python scripts/queue_row.py list                         # ID, section and status of every row
    .venv/bin/python scripts/queue_row.py next PREFIX                  # the next free ID
    .venv/bin/python scripts/queue_row.py set ID STATUS [--since TEXT]
    .venv/bin/python scripts/queue_row.py claim ID [TITLE] [--mine]    # TITLE adds a row for an unknown ID
    .venv/bin/python scripts/queue_row.py done ID                      # the row goes; git keeps it

The file holds several tables. A cell is found by the header of the row's own table: `ID`, `Item`, `Status`, `Since then`.
`claim` keeps the old text: the status becomes `claiming; OLD`, and `claimed DATE` (UTC) goes before "Since then". A row
whose status starts with `claiming` (or `**claiming**`) is taken; `--mine` says the claim is yours, and changes nothing.
A new row goes last in the table under `## Accepted, not started`.

Every command refuses a queue with a table that it cannot read whole, and names the line: a row without its closing `|`,
without a header or with another number of cells, text directly under a table, an ID cell with more than the ID, an ID in
a table without the column `ID`, a table in a `>` quote or without its outer bars, a line that begins with an ID and a
`|` or ends with a `|`, a code fence that never closes. Other text may hold a `|`. The content of a fence is not read.

An ID in two rows, whichever it is, stops every command that writes, with both line numbers; `list` and `show` of
another ID go on and name it on stderr.

`next` is one above the highest number of PREFIX in the table, in the rows that git saw in it before, in the file names
of `docs/plans`, `docs/reviews` and `docs/leads` of the notes, and in this repository's commit subjects on every branch.

Writing commands take turns with each other and with `scripts/notes.py add` (its lock; none on native Windows).
A write needs a notes checkout that `scripts/notes.py` accepts: on `main`, with no change but its own. The new file
replaces the old one in one step and is recorded, so that `scripts/notes.py push -m TEXT` commits it. Nothing here uses
the network.

Exit codes: 0 done; 1 the ID is absent, an ID is in two rows, a table lacks a column or a heading, or a table cannot be read;
2 refused or bad use (`|` or a control character in a cell, an empty TITLE, a hand edit in the notes checkout, no
queue.md); 3 no notes folder, or the row is claimed already (stop and tell the user); 5 another command was writing to
the notes for 10 seconds, nothing written: run it again.
"""
import argparse
import collections
import datetime
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
import notes  # noqa: E402
from notes import Stop  # noqa: E402

QUEUE = "queue.md"
NEW_ROWS = "Accepted, not started"
CELL_SPLIT = re.compile(r"(?<!\\)\|")
ROW_END = re.compile(r"(?<!\\)\|$")
ID = re.compile(r"[A-Z]+-[0-9]+")
# A cell that is an ID with marks around it: `**ENV-7**`, `[ENV-7](x)`.
MARKED_ID = re.compile(r"[\W_]*([A-Z]+-[0-9]+)[\W_]*(\(.*\)\W*)?")
# The line under the column names of a table without a bar at the start: `---|---`.
BARE_MARKS = re.compile(r"(?=.*\|)\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*")
CLAIMED = re.compile(r"[\W_]*claiming(?![A-Za-z0-9])", re.I)
FENCE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})")
NOTE_FOLDERS = ("plans", "reviews", "leads")
WIDTH = 300
LIST_WIDTH = 120

# A table row: the index of its line, its cells, its table's column names in lower case, the heading above it.
Row = collections.namedtuple("Row", "line cells columns section")
# A table: the heading above it, its column names, the index of its last line.
Table = collections.namedtuple("Table", "section columns last")


# ---- pure functions on the text ------------------------------------------------------------------------------

def lines_of(text):
    """The lines with their ends. Only `\\n` ends one: `splitlines` also cuts at characters a cell may hold."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def _split(line):
    """(eol, cells) of a table row line; cells keep their spacing, the empty ends outside the bars are dropped."""
    eol = line[len(line.rstrip("\r\n")):]
    return eol, CELL_SPLIT.split(line.rstrip("\r\n").strip())[1:-1]


def _join(cells, eol):
    return "|" + "|".join(cells) + "|" + eol


def check_text(text, escape_pipe=False):
    """`text` safe for a cell: a control character, a newline or half a surrogate pair is refused (exit 2); an unescaped
    `|` is refused, or escaped as `\\|` with `escape_pipe`."""
    if any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in text):
        raise Stop(2, "a cell must not hold a newline, a control character or text that is not valid Unicode")
    if CELL_SPLIT.search(text):
        if not escape_pipe:
            raise Stop(2, "a cell must not hold `|` (write `\\|`)")
        text = CELL_SPLIT.sub(lambda m: "\\|", text)
    return text


def unreadable(at, why):
    return Stop(1, f"line {at + 1}: {why}; correct {QUEUE} there first")


def read_block(block, section):
    """(rows, Table) of the lines [(index, line)] of one table; Stop(1) when one of them is not a whole row of it."""
    cells = [_split(line)[1] for _, line in block]
    if len(block) < 2 or not all(re.fullmatch(r"\s*:?-+:?\s*", c) for c in cells[1]):
        raise unreadable(block[0][0], "a table row without a header above it")
    columns = tuple(c.strip().lower() for c in cells[0])
    for (at, _), row in zip(block[1:], cells[1:]):
        if len(row) != len(columns):
            raise unreadable(at, f"{len(row)} cells under {len(columns)} column names")
    rows = [Row(at, row, columns, section) for (at, _), row in zip(block[2:], cells[2:])]
    if "id" in columns:
        for row in rows:
            if not ID.fullmatch(id_of(row)):
                raise unreadable(row.line, "its ID cell is not a plain ID like ENV-7")
    else:
        for (at, _), row in zip(block, cells):  # the header too: a row may stand in its place
            if MARKED_ID.fullmatch(row[0].strip()):
                raise unreadable(at, "an ID in a table without a column `ID`")
    return rows, Table(section, columns, block[-1][0])


def refuse_loose_row(at, bare):
    """Stop(1) when the text line `bare`, which does not begin with `|`, is a part of a table all the same."""
    inner = bare.lstrip("> \t")
    if bare.startswith(">") and inner.startswith("|"):
        raise unreadable(at, "a table in a `>` quote")
    if BARE_MARKS.fullmatch(inner):
        raise unreadable(at, "a table without its outer bars")
    first, *others = CELL_SPLIT.split(inner)
    if others and (ROW_END.search(inner) or MARKED_ID.fullmatch(first.strip())):
        raise unreadable(at, "a table row without its first `|`")


def read_tables(text):
    """(every Row, every Table) of the text. Stop(1) with the line number when a table cannot be read whole: a row that
    is passed over in silence is claimed twice, or its ID is given out again. The content of a code fence is no table."""
    rows, tables, section, block, fence = [], [], "", [], None

    def close():
        if block:
            found, table = read_block(block, section)
            rows.extend(found)
            tables.append(table)
            block.clear()

    for i, line in enumerate(lines_of(text)):
        bare = line.strip()
        if fence:
            mark = fence[1]
            if len(bare) >= len(mark) and not bare.strip(mark[0]):
                fence = None
        elif bare.startswith("|"):
            if len(bare) < 2 or not ROW_END.search(bare):
                raise unreadable(i, "a table row without its closing `|`")
            block.append((i, line))
        else:
            heading, opening = re.match(r"#+\s+(.*?)\s*$", line), FENCE.match(line.rstrip("\r\n"))
            if block and bare and not heading and not opening:
                raise unreadable(i, "text directly under a table (a row begins with `|`; other text needs a blank line)")
            close()
            if heading:
                section = heading[1]
            elif not opening:
                refuse_loose_row(i, bare)
            if opening:
                fence = (i, opening[1])
    if fence:
        raise unreadable(fence[0], "a code fence that never closes")
    close()
    return rows, tables


def id_of(row):
    return row.cells[row.columns.index("id")].strip() if "id" in row.columns else ""


def column(row, name):
    """The index of the row's cell in the column `name`; Stop(1) when its table has none."""
    if name.lower() not in row.columns:
        raise Stop(1, f"line {row.line + 1}: its table has no column `{name}`")
    return row.columns.index(name.lower())


def doubles(text):
    """{ID: what to say about it} for every ID that is in more than one row."""
    lines = collections.defaultdict(list)
    for row in read_tables(text)[0]:
        if id_of(row):
            lines[id_of(row)].append(str(row.line + 1))
    return {i: f"{i}: in {len(at)} rows (lines {', '.join(at)})" for i, at in lines.items() if len(at) > 1}


def find_row(text, row_id):
    """The one Row of `row_id`, or None; Stop(1) when it is in two rows."""
    if row_id in (double := doubles(text)):
        raise Stop(1, double[row_id])
    return next((row for row in read_tables(text)[0] if id_of(row) == row_id), None)


def need_row(text, row_id):
    row = find_row(text, row_id)
    if row is None:
        raise Stop(1, f"{row_id}: no such row")
    return row


def set_cells(text, row, values):
    """`text` with the cells of `row` in the columns of `values` replaced; (new text, the row's new line)."""
    lines, cells = lines_of(text), list(row.cells)
    for name, value in values.items():
        cells[column(row, name)] = f" {value} " if value else "  "
    lines[row.line] = _join(cells, _split(lines[row.line])[0])
    return "".join(lines), lines[row.line]


def claimed_status(old):
    """The status after a claim: `claiming; ` before the old text."""
    return f"claiming; {old}" if old else "claiming"


def claim_row(text, row_id, title, mine, day):
    row, stamp = find_row(text, row_id), f"claimed {day.isoformat()}"
    if row is None:
        if not title:
            raise Stop(2, f"{row_id}: no such row; give a TITLE to add one")
        return add_row(text, {"id": row_id, "item": title, "status": "claiming", "since then": stamp})
    status, since = (row.cells[column(row, name)].strip() for name in ("Status", "Since then"))
    if CLAIMED.match(status):
        if not mine:
            raise Stop(3, f"{row_id} is claimed already ({since[:80] or 'no date'}): stop and tell the user "
                          "(--mine if the claim is yours)")
        return text, lines_of(text)[row.line]
    return set_cells(text, row, {"Status": claimed_status(status), "Since then": f"{stamp}; {since}" if since else stamp})


def add_row(text, values):
    """`text` with a new row at the end of the table under the heading NEW_ROWS; (new text, the row's line)."""
    if not ID.fullmatch(values["id"]):
        raise Stop(2, "an ID looks like ENV-7")
    table = next((t for t in read_tables(text)[1] if t.section == NEW_ROWS), None)
    if table is None or not set(values) <= set(table.columns):
        raise Stop(1, f"no table with the columns ID, Item, Status and Since then under `## {NEW_ROWS}`")
    lines = lines_of(text)
    cells = [f" {values[c]} " if c in values else "  " for c in table.columns]
    eol = _split(lines[table.last])[0]
    if not eol:  # the table ends the file without a newline: end that line, and keep the file's own ending
        lines[table.last] += "\r\n" if "\r\n" in text else "\n"
    lines.insert(table.last + 1, _join(cells, eol))
    return "".join(lines), lines[table.last + 1]


def remove_row(text, row_id):
    row, lines = need_row(text, row_id), lines_of(text)
    line = lines.pop(row.line)
    return "".join(lines), line


# ---- the notes folder ----------------------------------------------------------------------------------------

def read_queue(folder):
    try:
        return (folder / QUEUE).read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise Stop(2, f"the notes folder has no {QUEUE}") from None
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(2, f"cannot read {QUEUE} ({type(e).__name__})") from None


def change(folder, edit):
    """Write what `edit(text) -> (new text, line)` makes of the queue, and print the line."""
    with notes.locked(folder):
        ours = notes.pending(folder)
        old = read_queue(folder)
        if double := doubles(old):
            raise Stop(1, f"{'; '.join(double.values())}: nothing written; correct {QUEUE} there first")
        new, line = edit(old)
        if new == old:
            print(short(line))
            return 0
        notes.write(folder, ours, QUEUE, old.encode("utf-8"), new.encode("utf-8"))
        print(short(line))
        print("next: scripts/notes.py push -m TEXT")
        return 0


def next_id(folder, prefix):
    if not re.fullmatch("[A-Z]+", prefix):
        raise Stop(2, "PREFIX is capital letters, like ENV")
    ids = [id_of(row) for row in read_tables(read_queue(folder))[0]]
    for line in notes.must(folder, "log", "-p", "--no-color", "--no-ext-diff", "--format=", "--", QUEUE).split("\n"):
        if line[:1] in ("-", "+") and "|" in line:  # any cell, of a broken row too: a wrong hit only raises the number
            ids += [m[1] for c in CELL_SPLIT.split(line[1:]) if (m := MARKED_ID.fullmatch(c.strip()))]
    for name in NOTE_FOLDERS:
        path = folder / "docs" / name
        ids += [m[0] for f in (path.iterdir() if path.is_dir() else ()) if (m := ID.match(f.name))]
    subjects = notes.git(ROOT, "log", "--all", "--format=%s")
    if subjects.returncode:
        raise Stop(2, "git log failed in this repository: the IDs of its commits are not known")
    ids += re.findall(r"(?<![A-Za-z])[A-Z]+-[0-9]+", subjects.stdout)
    numbers = [int(i.split("-")[1]) for i in ids if ID.fullmatch(i) and i.split("-")[0] == prefix]
    return f"{prefix}-{max(numbers, default=0) + 1}"


def short(line, width=WIDTH):
    line = line.strip()
    return line if len(line) <= width else line[:width - 3] + "..."


def warn_doubles(text):
    if double := doubles(text):
        print(f"warning: {'; '.join(double.values())}: no command writes until {QUEUE} is corrected", file=sys.stderr)


def list_rows(text):
    rows = [row for row in read_tables(text)[0] if id_of(row)]
    for row in rows:
        status = row.cells[column(row, "Status")].strip() if "status" in row.columns else "(no status)"
        print(short(f"{id_of(row)} | {row.section} | {status}", LIST_WIDTH))
    print(f"queue: {len(rows)} rows")
    warn_doubles(text)
    return 0


def run(args, day):
    if args.cmd == "claim" and args.title is not None:
        args.title = check_text(args.title, True).strip()
        if not args.title:
            raise Stop(2, "the TITLE is empty")
    folder = notes.find_notes()
    if args.cmd == "list":
        return list_rows(read_queue(folder))
    if args.cmd == "next":
        print(next_id(folder, args.prefix))
        return 0
    if args.cmd == "show":
        text = read_queue(folder)
        print(short(lines_of(text)[need_row(text, args.id).line]))
        warn_doubles(text)
        return 0
    if args.cmd == "set":
        values = {"Status": check_text(args.status)}
        if args.since is not None:
            values["Since then"] = check_text(args.since)
        return change(folder, lambda text: set_cells(text, need_row(text, args.id), values))
    if args.cmd == "claim":
        return change(folder, lambda text: claim_row(text, args.id, args.title, args.mine, day))
    return change(folder, lambda text: remove_row(text, args.id))


def parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show", help="print one row").add_argument("id", metavar="ID")
    sub.add_parser("list", help="print ID, section and status of every row")
    sub.add_parser("next", help="print the next free ID").add_argument("prefix", metavar="PREFIX")
    p = sub.add_parser("set", help="replace the status")
    p.add_argument("id", metavar="ID")
    p.add_argument("status", metavar="STATUS")
    p.add_argument("--since", metavar="TEXT", help="replace the `Since then` cell too")
    p = sub.add_parser("claim", help="take a row, or add one")
    p.add_argument("id", metavar="ID")
    p.add_argument("title", metavar="TITLE", nargs="?")
    p.add_argument("--mine", action="store_true", help="the claim in the row is yours")
    sub.add_parser("done", help="remove a finished row").add_argument("id", metavar="ID")
    return ap


def main(argv=None, today=None):
    args = parser().parse_args(argv)
    try:
        return run(args, today or datetime.datetime.now(datetime.timezone.utc).date())
    except Stop as e:
        print(e, file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # a row may hold a character that the console's encoding lacks
    sys.exit(main())
