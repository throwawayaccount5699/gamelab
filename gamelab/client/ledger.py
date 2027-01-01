"""What the scrape sessions of one account have asked, in a small sqlite file beside the account's reports (OPT-77).

Why: a run that stopped is gone on from, and must not ask again what it already has. The stream files of a session stay the
only store of the replies; this index says which reply answers which request: the session folder and the `cliSeq` in it.

- `asks`: one row per answer, written before the next request is sent: the request, the sha of its body, the source and its
  label (no player's id), the result (`fetched`, `refused` with its code, `stopped` with a code that nobody has read,
  `ended` with another code that ended the run, or `changed` when
  the reply, or a push after the request, changed the account), when, the sha and the length of the reply's own message
  without the envelope, and in `digest` what a hold waits for a change of (`scrape.basis_of`). A run that ended without a code (a
  dropped connection, no answer) leaves no row. `changed` holds for every account. Code from before the results
  `stopped` and `ended` must not run on this file: it takes such a row for an answer, and the request for read.
- A block that the index does not take (locked, full disk) is kept as an empty file in `unrecorded/`; it blocks from there, and
  no run starts before `settle` has moved it into the index.
- `lifts`: one row per block or hold lifted by hand (`tools.scrape lift`) with its reason. It covers the entries up to `upto`.
- `runs`: one row per login, written before the login with the stop `unfinished`, so a run that was killed counts as
  stopped. `chain` is the first session of the runs that go on from one another.
- Live runs and `--to` runs are kept apart by `live`: a local server never hides anything from a live run.

A run goes on from the newest run of the same scope (what was asked for) when that one stopped, is of the same pack, and its
chain began less than `GO_ON_AGE` ago: the rule of `tools.snapshot` (After a stop).
"""
import contextlib
import hashlib
import json
import sqlite3
from typing import NamedTuple

UNFINISHED = "unfinished"
UNRECORDED = "unrecorded"   # the folder beside an index with the blocks it did not take
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (session TEXT PRIMARY KEY, chain TEXT, since INTEGER, at INTEGER, scope TEXT, live INTEGER,
    pack TEXT, svr INTEGER, stop TEXT, detail TEXT, requests INTEGER);
CREATE TABLE IF NOT EXISTS asks (n INTEGER PRIMARY KEY, session TEXT, live INTEGER, module TEXT, action TEXT, sha TEXT,
    source TEXT, label TEXT, at INTEGER, result TEXT, code INTEGER, cli_seq INTEGER, svr_ms INTEGER, reply_sha TEXT,
    reply_len INTEGER, digest TEXT);
CREATE TABLE IF NOT EXISTS lifts (live INTEGER, module TEXT, action TEXT, at INTEGER, reason TEXT, upto INTEGER);
CREATE INDEX IF NOT EXISTS asks_by_request ON asks (module, action, sha, n);
"""


def body_sha(body):
    """16 hex characters over a request's body (`Probe.emit`'s: dicts, lists, numbers, text, bytes)."""
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=lambda b: b.hex()).encode()).hexdigest()[:16]


class Chain(NamedTuple):
    """The stopped runs that the next one goes on from; empty when there is none."""
    name: str = ""
    since: int = 0
    sessions: tuple = ()     # newest first
    svr: int = 0             # the game server of the newest login


class Ask(NamedTuple):
    session: str
    at: int
    result: str
    code: int | None
    cli_seq: int | None
    reply_sha: str | None
    digest: str | None = None
    n: int = 0


def _kept(folder, live):
    """[(file, (module, action))] of the blocks of an account that could not be written into its index."""
    side = "live-" if live else "local-"
    files = sorted((folder / UNRECORDED).glob(f"{side}*.*"))
    return [(f, tuple(f.name.removeprefix(side).split(".", 1))) for f in files]


def keep(folder, live, module, action):
    """Keep a block that the index did not take as an empty file, which needs next to no space; the words for it."""
    path = folder / UNRECORDED / f"{'live' if live else 'local'}-{module}.{action}"
    try:
        path.touch()
    except OSError as e:
        return f"nor kept ({type(e).__name__}): create the empty file {path} by hand before the next run"
    return "kept as a file, and no run starts before it is in the index"


def settle(folder, live, now):
    """Before a run: write the kept blocks of every account into their indexes, and see that this account's index can be written.
    Raises sqlite3.Error or OSError when that fails: then no run may start."""
    (folder / UNRECORDED).mkdir(parents=True, exist_ok=True)
    with Index(folder / "scrape.db", live) as index:
        index.db.executescript("CREATE TABLE IF NOT EXISTS probe (x); DROP TABLE probe;")
    for other in sorted(p for p in folder.parent.iterdir() if (p / UNRECORDED).is_dir()):
        for path, key in _kept(other, live):
            with Index(other / "scrape.db", live) as index:
                index.block(*key, now)
            path.unlink()


def changed(paths, live):
    """{(module, action)} of the requests whose answer changed an account, with any argument, in the index files `paths`: what a
    request does on the server is no matter of the account. Without those that were lifted since (`Index.lift`)."""
    out = set()
    for path in paths:
        with contextlib.closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            last = {(m, a): n for m, a, n in db.execute(
                "SELECT module, action, MAX(n) FROM asks WHERE live = ? AND result = 'changed' GROUP BY module, action",
                (int(bool(live)),))}
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'lifts'").fetchone():   # an older file has none
                for m, a, upto in db.execute("SELECT module, action, MAX(upto) FROM lifts WHERE live = ? GROUP BY module, action",
                                             (int(bool(live)),)):
                    if last.get((m, a), 0) <= upto:
                        last.pop((m, a), None)
        out.update(last)
        out.update(key for _, key in _kept(path.parent, live))
    return frozenset(out)


class Index:
    def __init__(self, path, live):
        self.db, self.live = sqlite3.connect(path), int(bool(live))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if "digest" not in {r["name"] for r in self.db.execute("PRAGMA table_info(asks)")}:   # a file of an earlier version
            self.db.execute("ALTER TABLE asks ADD COLUMN digest TEXT")
            self.db.commit()

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def chain(self, scope, pack, now, go_on_age):
        last = self.db.execute("SELECT * FROM runs WHERE live = ? AND scope = ? ORDER BY rowid DESC LIMIT 1",
                               (self.live, scope)).fetchone()
        if last is None or last["stop"] is None or last["pack"] != pack or not 0 <= now - last["since"] < go_on_age:
            return Chain()
        runs = self.db.execute("SELECT session, svr FROM runs WHERE chain = ? ORDER BY rowid DESC", (last["chain"],)).fetchall()
        sessions = tuple(r["session"] for r in runs)
        return Chain(last["chain"], last["since"], sessions, next((r["svr"] for r in runs if r["svr"]), 0))

    def refused(self, since, but=()):
        """{(module, action, sha)} whose newest answer is a refusal, not older than `since`, in runs of every scope: the account has
        one allowance. Without the codes `but`."""
        return frozenset((r[0], r[1], r[2]) for r in self.db.execute(
            "SELECT module, action, sha, result, at, code, MAX(n) FROM asks WHERE live = ? GROUP BY module, action, sha", (self.live,))
            if r["result"] == "refused" and r["at"] >= since and r["code"] not in but)

    def begin(self, session, chain, scope, pack, now):
        self.db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, 0)",
                        (session, chain.name or session, chain.since or now, now, scope, self.live, pack, UNFINISHED))
        self.db.commit()

    def logged_in(self, session, svr):
        self.db.execute("UPDATE runs SET svr = ? WHERE session = ?", (svr, session))
        self.db.commit()

    def end(self, session, stop, detail, requests):
        self.db.execute("UPDATE runs SET stop = ?, detail = ?, requests = ? WHERE session = ?", (stop, detail, requests, session))
        self.db.commit()

    def record(self, session, job, now, result, *, code=None, cli_seq=None, svr_ms=None, reply=None):
        """One answer, on disk when this returns. `reply`: the bytes of the reply's own message."""
        self.db.execute(
            "INSERT INTO asks (session, live, module, action, sha, source, label, at, result, code, cli_seq, svr_ms, reply_sha,"
            " reply_len, digest) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session, self.live, job.module, job.action, job.sha, job.source, job.label, now, result, code, cli_seq, svr_ms,
             None if reply is None else hashlib.sha256(reply).hexdigest(), None if reply is None else len(reply), job.basis))
        self.db.commit()

    def block(self, module, action, now):
        """A block without its answer (`keep`)."""
        self.db.execute("INSERT INTO asks (session, live, module, action, sha, source, label, at, result) VALUES "
                        "('', ?, ?, ?, '', '', 'kept', ?, 'changed')", (self.live, module, action, now))
        self.db.commit()

    def lift(self, module, action, reason, now):
        """Let a request that changed the account, or that is held, be sent again; the entries that say so stay, and a new one
        counts again."""
        self.db.execute("INSERT INTO lifts SELECT ?, ?, ?, ?, ?, MAX(n) FROM asks", (self.live, module, action, now, reason))
        self.db.commit()

    def answers(self, module, action, sha):
        """The two newest `Ask`s of this very request, the newest first."""
        rows = self.db.execute("SELECT session, at, result, code, cli_seq, reply_sha, digest, n FROM asks WHERE live = ? AND "
                               "module = ? AND action = ? AND sha = ? ORDER BY n DESC LIMIT 2",
                               (self.live, module, action, sha)).fetchall()
        return [Ask(*r) for r in rows]

    def last(self, job):
        """The newest `Ask` of this very request, or None."""
        return next(iter(self.answers(*job.key)), None)

    def lifted(self, module, action):
        """The number of the last entry that a lift of the request covers, or 0."""
        return self.db.execute("SELECT COALESCE(MAX(upto), 0) FROM lifts WHERE live = ? AND module = ? AND action = ?",
                               (self.live, module, action)).fetchone()[0]

    def bodies(self, module, action):
        """The shas of the bodies the request was asked with."""
        return [r[0] for r in self.db.execute("SELECT DISTINCT sha FROM asks WHERE live = ? AND module = ? AND action = ?",
                                              (self.live, module, action))]

    def newest(self, module, action):
        """The newest answered row of a request, with any argument, or None."""
        return self.db.execute("SELECT session, label, at, cli_seq, reply_len FROM asks WHERE live = ? AND module = ? AND "
                               "action = ? AND result = 'fetched' ORDER BY n DESC LIMIT 1",
                               (self.live, module, action)).fetchone()
