"""Coverage of the English names layer, and a stdout filter that puts English in tool output (WEB-1).

Why: `gamelab.names` applies the client's text rules (exact, ignore list, `;` lists). `coverage` counts, per config
table and field, how many Chinese strings each rule explains and how many are still misses, so a gap is a number and
not a guess. `filter` and `FilterStream` replace runs of Chinese text in a stream by their English, so tools whose
output must not change (their bytes are in the result key) can still be read in English: `... | python -m tools.names
filter`.

    .venv/bin/python -m tools.names coverage [--tables T ...] [--misses PATH]
    .venv/bin/python -m tools.names filter [--stats]

`coverage` prints counts and field names only, so the output can be posted; `--misses PATH` writes the missed
strings to a file outside the repository. It reads the hot-update pack when GAMELAB_WORK_DIR is unset, as
`tools.recheck` does. Exit 2 means a usage or input error.
"""
import argparse
import collections
import os
import re
import sys

DEFAULT_TABLES = ("Unit", "Fairy", "Stage", "Chapter", "ChapterStoryDes", "Equip", "EquipEp", "EquipSuit",
                  "EquipSuitEffect", "CampTalentPoint", "CampTalentCamp", "UnitTag", "Job", "SkillKeywords")
COLUMNS = ("en", "split", "placeholder", "miss")
# A maximal run of characters at or above U+2E80, surrogates excluded (surrogateescape bytes are not text).
RUN = re.compile("[⺀-퟿-\U0010ffff]+")


def replace_runs(text, line, stats=None):
    """`line` with each run of CJK-range characters replaced by its English when the rules translate it."""
    def sub(m):
        run = m.group(0)
        out, status = text.tr(run)
        ok = status in ("en", "split") and not RUN.search(out)
        if stats is not None:
            stats["replaced" if ok else "left"] += 1
        return out if ok else run
    return RUN.sub(sub, line)


class FilterStream:
    """A write/flush wrapper that applies `replace_runs` per line. Buffers until a newline or carriage return;
    `flush` emits pending text; other attributes pass through to `stream`, except `buffer` (it would bypass the
    filter, so it raises AttributeError). A forked child does not own the held partial line it inherited: it drops
    it on its first call, so `lineup._init_worker`'s `sys.stdout.flush()` cannot print it a second time."""

    def __init__(self, stream, text, stats=None):
        self._stream, self._text, self._stats, self._buf = stream, text, stats, ""
        self._pid = os.getpid()

    def _own(self):
        if self._pid != os.getpid():
            self._pid, self._buf = os.getpid(), ""

    def write(self, s):
        self._own()
        self._buf += s
        cut = max(self._buf.rfind("\n"), self._buf.rfind("\r")) + 1
        if cut:
            head, self._buf = self._buf[:cut], self._buf[cut:]
            self._stream.write(replace_runs(self._text, head, self._stats))
        return len(s)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        self._own()
        if self._buf:
            self._stream.write(replace_runs(self._text, self._buf, self._stats))
            self._buf = ""
        self._stream.flush()

    def __getattr__(self, name):
        if name == "buffer":
            raise AttributeError("buffer: writing to it would skip the filter")
        return getattr(self._stream, name)


def coverage(lua, text, tables):
    """({"Table.field": Counter(status)}, {"Table.field": [missed strings]}) over the Han strings of `tables`.
    `LookupError` for a table that does not load."""
    from gamelab.names import config_strings
    counts, misses = {}, {}
    for t in tables:
        for field, s in config_strings(lua, t):
            out, status = text.tr(s)
            if status in ("empty", "plain"):
                continue
            key = f"{t}.{field}"
            counts.setdefault(key, collections.Counter())[status] += 1
            if status == "miss":
                misses.setdefault(key, []).append(s)
    return counts, misses


def _setup_work():
    if "GAMELAB_WORK_DIR" not in os.environ:
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)


def _table_or_exit():
    from gamelab import names
    path = names.lang_path()
    table = names.load_table(path)
    if table is None:
        print(f"names: no language table at {path}", file=sys.stderr)
        raise SystemExit(2)
    return table


def _check_out(path):
    from pathlib import Path
    from gamelab.paths import InsideRepoError, ensure_outside_repo
    try:
        p = ensure_outside_repo(path)
    except InsideRepoError as e:
        print(f"names: {e}", file=sys.stderr)
        raise SystemExit(2)
    if p.is_dir() or not Path(p).parent.is_dir():
        print(f"names: cannot write {p}: it is a folder, or its parent folder is missing", file=sys.stderr)
        raise SystemExit(2)
    return p


def cmd_coverage(args, lua=None):
    _setup_work()
    out_path = _check_out(args.misses) if args.misses else None
    from gamelab import names
    table = _table_or_exit()
    if lua is None:
        from gamelab.sim import host
        lua = host.new_runtime()
        host.load(lua)
    text = names.Text(table, names.ignored(lua))
    try:
        counts, misses = coverage(lua, text, args.tables or DEFAULT_TABLES)
    except LookupError as e:
        print(f"names: {e}", file=sys.stderr)
        return 2
    total = collections.Counter()
    for key in sorted(counts):
        c = counts[key]
        total.update(c)
        print(key + "  " + "  ".join(f"{k} {c[k]:,}" for k in COLUMNS))
    print("total  " + "  ".join(f"{k} {total[k]:,}" for k in COLUMNS))
    print("fields with misses: " + (", ".join(sorted(misses)) or "none"))
    if out_path:
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            for key in sorted(misses):
                for s in misses[key]:
                    f.write(f"{key}\t{s}\n")
    return 0


def cmd_filter(args):
    _setup_work()
    from gamelab import names
    text = names.Text(_table_or_exit())
    stats = collections.Counter()
    # bytes out with surrogateescape, so non-UTF-8 input comes back unchanged
    out = FilterStream(_Bytes(sys.stdout.buffer), text, stats)
    for raw in sys.stdin.buffer:
        out.write(raw.decode("utf-8", "surrogateescape"))
        out.flush()
    if args.stats:
        print(f"replaced {stats['replaced']}, left {stats['left']}", file=sys.stderr)
    return 0


class _Bytes:
    def __init__(self, raw):
        self._raw = raw

    def write(self, s):
        self._raw.write(s.encode("utf-8", "surrogateescape"))

    def flush(self):
        self._raw.flush()


def main(argv=None, lua=None):
    ap = argparse.ArgumentParser(prog="tools.names", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("coverage", help="counts per table and field by status")
    c.add_argument("--tables", nargs="+", metavar="T", help="default: the tables of the plan's Outcome table")
    c.add_argument("--misses", metavar="PATH", help="write the missed strings here (outside the repository)")
    f = sub.add_parser("filter", help="stdin to stdout, Chinese runs replaced by English")
    f.add_argument("--stats", action="store_true", help="replaced and left counts on stderr")
    args = ap.parse_args(argv)
    return cmd_coverage(args, lua) if args.cmd == "coverage" else cmd_filter(args)


if __name__ == "__main__":
    sys.exit(main())
