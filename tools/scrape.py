"""One login that reads everything the server gives, and the ledger of every request the client can send (OPT-77).

    .venv/bin/python -m tools.scrape ledger [--batch NAME] [--names]
    .venv/bin/python -m tools.scrape plan --acct NAME [--tier TIER ...] [--only MODULE.ACTION ...] [--no-with-messages]
                                          [--with-few] [--with-marks] [--with-unseen] [--retry-refused] [--pace S]
                                          [--max-requests N] [--names]
    .venv/bin/python -m tools.scrape run --acct NAME (--live | --to 127.0.0.1:PORT) [the same]
                                         [--max-refusals N] [--max-refused N]
    .venv/bin/python -m tools.scrape evidence [--names]
    .venv/bin/python -m tools.scrape lift MODULE.ACTION --reason TEXT
    .venv/bin/python -m tools.scrape where --acct NAME MODULE.ACTION

Why: one login should read everything the server gives, and "everything" has to be counted against the schemas, not
against the requests somebody thought of. `ledger` gives each request of `cs.Up` exactly one class and counts what is
still open. It is offline: it reads the schemas and runs the client's Lua on a transport that reaches nothing.

- The classes are `screens.classify`'s: the kind of the request's row (`screens.ROWS`, with the rows of the review batches in
  `gamelab.client.readings` laid over them), else a rule for the requests nobody read. No rule says `read-only`: only a
  row does, and a row needs its evidence from the client's code. `changes` by the schema means that the reply can hold a
  reward or a cost. That is a reason not to send the request, and can be wrong for one that only reads.
- `unclear` (a row without an answer) and `not classified` (no row and no rule) are unexplained. The size of each batch is
  what is unexplained without the batch's own module, so `unclear 3 of 24` says how much of the batch is left.
- Each row is held against the schemas and the client's code first, as `tools.snapshot check` does it; a stale or invalid
  row is printed and is a failure, whatever its kind.
- `changes` with an ASSUMED row is a request of unknown effect: the client's code does not show that it only reads. It is never
  sent, on any account.
- `--batch` counts one batch, `--names` prints the unexplained requests and those of unknown effect.
  `WORK/snapshot/ledger-<schema set>.json` always holds every request with its batch, class, evidence tag and reward types.

`run` logs in once and sends every read-only request with every argument set that the config, the login or an earlier reply
gives (`gamelab.client.scrape`: what may be sent, the order, the refusals). `plan` is offline: it walks the same jobs over the
newest login and replies on disk and prints how many requests that is.

- **What is never sent**: a request of any other class than `read-only`, `changes` of unknown effect included.
- **What is sent by default**: the read-only rows that the server's own replies speak for (`gamelab.client.readings.replies`).
  `--with-few` (`replies.OPTIONS`, the same for `tools.snapshot`) adds those with fewer than 3 stored replies, `--with-marks`
  those whose module has a mark that the server may delete and nothing clears, `--with-unseen` those whose reply nobody has
  seen yet. Each names what it adds before the login. For all of them the server may pay out or clear something with the
  reply: that is not known. A handler that only draws a mark or a window says nothing about it: the server can pay a reward
  with the reply to a request whose handler does no more than that (MEASURED for `localArena.openPanel`).
- **A change of the account** by a reply, by a push that comes while a request is open, or by one that removes a mark at any time
  after the first request stops the run (exit 16) and names the request sent last (for a push only the likely cause; one that
  came while a request was open may be late, so the request before it is written down too), with every option. It is
  written down first, also when something else ends the run, and that request is not sent again, in no later run
  of any account: its row must be read again. `lift` takes the block (or a hold, below) away after that, on all accounts, with the written reason
  kept beside the old entries (`lifts` in `scrape.db`); a new change blocks again. It refuses a request that is no read-only
  row, one whose own stored reply changed the account, and a blocked one that only `--with-marks` or `--with-unseen` sends: there
  nothing speaks for it. The stop comes after the change: it prevents the next one, not the first. A block that cannot be written down
  is named, kept as a file in `WORK/snapshot/NAME/unrecorded/`, and no run starts before it is in the index.
- `evidence` holds the stored replies against those lists, and prints for each request how many replies there are and before how
  many a mark was set. It is what was seen, not a proof: `tools.scrape_evidence` has the limits.
- **Stops** are those of `tools.snapshot run` with the same exit codes, limits and defaults (its module docstring, Refusals). One
  class more: a code that says that what we named does not exist (`session.ARGUMENT_CODES`) skips the job and counts in neither
  limit, but the third in a run ends it (exit 3), or an earlier one where a limit allows fewer.
  There is no second login after any stop: a dropped connection may be the player's own client taking the session.
- **After a stop** the same command goes on, for 6 hours from the first of these runs and on the same pack: nothing that is on
  disk is asked again, and the job refused is not. The job that ended the run is asked again and named in the last line, when its
  answer had a code (`ended by`).
- **Held** jobs are left out, so that a run goes on behind them, and are named by `plan` and the last line (`held: code N`): one whose
  answer had a code that nobody has read (on none of the lists of `session`), until the code is on a list; one with a wrong argument;
  and one whose last two answers were a fault of the server (`session.SERVER_CODES`) or `ParamInvalid`, which each ended a run and which
  the request itself may cause. A run between them that ended without an answer to it is not counted. A code about a kick, a ban, a
  second login, the session, the sign or the rate never holds: it ends every run.
  A hold after a fault of the server ends 24 hours after the second one: in an outage the job may be innocent, and then it is asked
  again. Two times `ParamInvalid`, a wrong argument and an unread code have no such end. Each hold ends when the client's code of
  the row, a gate of the row or of the argument set, or what its source was read from is another
  (`gamelab.client.scrape.basis_of`), or by `lift` once its row was read again. `--retry-refused` ends none.
- `--max-refused` is one allowance for the account: every job refused in the last 6 hours counts, whatever `--tier`, `--only` or option its run had. When nothing is
  left to ask there is no login, and the last line still says what was read and what was not.
- **Fresh**: beside that, an answer is not asked for again within its source's `ttl_h` (a board 20 hours, a record by its id
  never). A job refused with a code of a closed feature waits for `--retry-refused`, one with another listed code 24 hours.
- `--tier` and `--only` ask for a part, and what its sources need; such a run goes on only from one with the same part.
- `--no-with-messages` leaves out the requests whose replies hold what players wrote.
- The **last line** says `finished` only when nothing readable was left out; otherwise it counts each reason.
- `where` prints the folder of the newest answer to a request.

On disk: the streams as `tools.snapshot run` writes them (`WORK/snapshot/streams/<session>/`, of a `--to` run
`WORK/snapshot/local/`), the index `WORK/snapshot/NAME/scrape.db` (`gamelab.client.ledger`) and, for each login,
`WORK/snapshot/NAME/scrape-<session>.json` with what became of every request. After a live run the battle records and shared
lineups go to the records store (`tools.records.harvest`). Counts and request names are printed. Some lines, error lines above
all, also hold a path, a session's folder name or the account's name: do not paste output in public before reading it.

Exit codes of `ledger`: 0 every request (of the batch) is explained, 1 not, or a row is stale or invalid. Of all: 1 something is
missing or refused, 2 bad arguments. Of `run` also the stop rules' (`tools.snapshot`), 9 at `--max-requests`, 16 a reply that
changed the account. Of `evidence`: 1 when a list and the stored replies disagree.
"""
import argparse
import hashlib
import json
import math
import sqlite3
import sys
import time
from collections import Counter

from gamelab.client import readings, screens
from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir

SCRAPE_MAX = 3000       # requests of one login, the logins included; MAX_REQUESTS of the other fetches is 600
SCRAPE_DEFAULT = 2000   # about 78 minutes at the pace floor
ANSWER_S = 0.33         # from one reply to the next beside the pace, on average (MEASURED, 8,970 gaps of live sessions)


def build(uni, pool, rows, base=None):
    """[entry] of every request, in ID order. `base`: the rows without the batch modules (default `screens.ROWS`)."""
    from tools.snapshot import reward_types
    table = readings.batch_table()
    now = screens.classify(uni, pool, rows)
    before = screens.classify(uni, pool, screens.ROWS if base is None else base)
    return [{**r._asdict(), "batch": readings.batch_of(r.module, table), "class": now[key][0], "tag": now[key][1],
             "before": before[key][0], "reward_types": reward_types(pool, r.reply)}
            for key, r in sorted(uni.items(), key=lambda kv: tuple(map(int, kv[1].id.split("/"))))]


def count_line(entries):
    n = Counter(e["class"] for e in entries)
    return (f"requests {len(entries)}: read-only {n['read-only']}, changes {n['changes']}, never {n['never']}, "
            f"no data {n['no data']}; unclear {n['unclear']}, not classified {n['not classified']}")


def changes_line(entries):
    n = Counter(e["tag"] for e in entries if e["class"] == "changes")
    return (f"changes: read in code {n['READ IN CODE']}, by the schema alone {n['schema']}, unknown effect {n['ASSUMED']}; "
            "none is sent")


def batch_line(entries, name):
    mine = [e for e in entries if e["batch"] == name]
    left, size = Counter(e["class"] for e in mine), Counter(e["before"] for e in mine)
    return (f"batch {name}: unclear {left['unclear']} of {size['unclear']}; "
            f"not classified {left['not classified']} of {size['not classified']}")


def write(entries, folder, schema_set):
    folder = ensure_outside_repo(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"ledger-{schema_set}.json"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"schema_set": schema_set, "requests": entries}, f, indent=1)
        f.write("\n")
    return path


def report(entries, problems, batch=None, names=False, out=print):
    """Print the ledger, or one batch of it. Returns the exit code."""
    shown = [e for e in entries if batch in (None, e["batch"])]
    table = readings.batch_table()
    problems = [p for p in problems if batch in (None, readings.batch_of(p.key[0], table))]
    for p in problems:
        out(f"{p.kind}: {'.'.join(p.key)}: {p.why}")
    left = [e for e in shown if e["class"] in screens.UNEXPLAINED]
    if names:
        for e in left:
            out(f"{e['id']} {e['module']}.{e['action']} ({e['request']} -> {e['reply'] or 'no reply'}): {e['class']}")
        unknown = [f"{e['module']}.{e['action']}" for e in shown if (e["class"], e["tag"]) == ("changes", "ASSUMED")]
        if unknown:
            out(f"not sent, unknown effect {len(unknown)}: {', '.join(unknown)}")
    if batch:
        out(batch_line(entries, batch))
    else:
        for name in readings.BATCHES:
            out(batch_line(entries, name))
        out(changes_line(entries))
        out(count_line(entries))
    return 1 if left or problems else 0


def ledger(args):
    try:
        folder = ensure_outside_repo(work_dir("snapshot"))   # before the pack is chosen: the caller's work folder
        rows, read = readings.rows()
        sourced = {s.key for s in readings.sources()}
    except (InsideRepoError, readings.ReadingsError) as e:
        print(e, file=sys.stderr)
        return 1
    from tools import mode_smoke
    mode_smoke.use_hotupdate_pack()
    from gamelab.client.hosted import pool_from
    from gamelab.client.probe import Probe
    from gamelab.sim import host
    if not host.available():
        print("no decoded pack in the work folder (tools.decode_pkg)", file=sys.stderr)
        return 1
    pbe = host.igame_dir() / "Pb" / "igame.pbe"
    pool = pool_from(pbe)
    uni = screens.universe(pool)
    problems = screens.validate(rows, uni, screens.gates(pool), read, sourced) + screens.drift(rows, Probe(pool))
    entries = build(uni, pool, rows)
    write(entries, folder, f"{host.igame_dir().name}-{hashlib.sha256(pbe.read_bytes()).hexdigest()[:12]}")
    return report(entries, problems, args.batch, args.names)


# ---- plan and run

class Stored:
    """The replies in the stream files of the sessions below `base`: {cliSeq: the reply's bytes} of a session."""

    def __init__(self, base, key):
        self.base, self.key, self._read = base, key, {}

    def session(self, name):
        if name not in self._read:
            from gamelab import wire
            from gamelab.server import codec
            from tools import fetch_records
            out = {}
            for path in sorted((self.base / name).glob("*_dn.bin")):
                for body in fetch_records.frames(path):
                    if body[0] & 0x0E == 0x04:   # a reply: no push, no control frame
                        dn = codec.open_body(body, self.key)[2]
                        seq = next((v for n, wt, v in wire.parse(dn) if n == 1 and wt == 0), 0)
                        out.setdefault(seq, dn)
            self._read[name] = out
        return self._read[name]

    def reply(self, ask, module_id):
        """The reply an index row stands for, or None when the files do not hold it any more."""
        from gamelab.client.scrape import reply_bytes
        dn = self.session(ask.session).get(ask.cli_seq)
        if dn is None or hashlib.sha256(reply_bytes(dn, module_id)).hexdigest() != ask.reply_sha:
            return None
        return dn


def waits(asks, lifted, codes, now):
    """Whether the newest answers of a request (`Index.answers`) hold it back: a code nobody has read, a wrong argument, or two answers
    in a row that each ended a run and that the request may have caused. With a fault of the server among those two the hold ends
    after `REFUSED_AGE`: the next run after an outage begins with the job that the outage hit. An entry up to `lifted` counts no more."""
    from gamelab.client.scrape import ENDED, STOPPED
    from tools.snapshot import REFUSED_AGE
    asks = [a for a in asks if a.n > lifted]
    if not asks:
        return False
    if asks[0].result == STOPPED:
        return asks[0].code not in codes.read
    if asks[0].result == ENDED:
        return (len(asks) == 2 and all(a.result == ENDED and a.code in codes.fault | codes.request for a in asks)
                and (now - asks[0].at < REFUSED_AGE or all(a.code in codes.request for a in asks)))
    return asks[0].result == "refused" and asks[0].code in codes.argument


def holder(index, chain, stored, uni, now, retry_refused=False, changed=(), codes=None):
    """`hold` of a `Walk`: what the index says about a job, or None when it must be asked. `changed`: `ledger.changed`'s; `codes`:
    `session.read_codes`'s."""
    from gamelab.client.scrape import CHANGED, ENDED, HELD, STOPPED
    from gamelab.client.session import FEATURE_CODES, Codes
    from tools.snapshot import REFUSED_AGE

    codes = codes or Codes()

    def hold(job, ttl_h, needed):
        if (job.module, job.action) in changed:
            return CHANGED, None, None
        asks = index.answers(*job.key)
        ask = asks[0] if asks else None
        if ask is None or ask.result == "changed":   # `changed`: the block was lifted
            return None
        if ask.result in (STOPPED, ENDED) or ask.result == "refused" and ask.code in codes.argument:
            held = ask.digest == job.basis and waits(asks, index.lifted(job.module, job.action), codes, now)
            return (HELD, None, ask.code) if held else None
        if ask.result == "refused":
            left_out = not retry_refused and (ask.code in FEATURE_CODES or now - ask.at < REFUSED_AGE)
            return ("refused earlier", None, ask.code) if left_out else None
        earlier = ask.session in chain.sessions
        if not (earlier or ttl_h is None or now - ask.at < ttl_h * 3600):
            return None
        dn = stored.reply(ask, module_id(uni, job)) if needed else None
        if needed and dn is None:
            return None
        return "fetched earlier" if earlier else "fresh", dn, None
    return hold


def module_id(uni, job):
    return int(uni[job.module, job.action].id.split("/")[0])


class Setup:
    """The rows, the sources and the pack of a plan or a run, checked offline."""

    def __init__(self, args, pack):
        from gamelab.client import scrape
        from gamelab.client.probe import Probe
        from gamelab.client.readings import replies
        from google.protobuf import message_factory
        from tools import info, snapshot
        self.pack, self.rows, sources = pack, readings.rows()[0], readings.sources()
        read = readings.rows()[1]
        self.uni = screens.universe(pack.pool)
        self.gate_names = screens.gates(pack.pool)
        bad = {p.key for p in screens.validate(self.rows, self.uni, self.gate_names, read, {s.key for s in sources})
               + screens.drift(self.rows, pack.probe)}
        self.classes = screens.classify(self.uni, pack.pool, self.rows)
        readable = {r.key: r for r in self.rows if r.kind == "read-only"}
        groups = replies.groups(readable, pack.probe.lua, pack.pool, {m for m, _ in self.uni})
        off = replies.off(args)
        why = {k: "stale" if k in bad else "player text" if r.text and not args.with_messages
               else groups[k] if groups[k] in off else "" for k, r in readable.items()}
        self.units = scrape.units([r for k, r in readable.items() if not why[k]], sources, args.tier, args.only)
        chosen = {u.row.key for u in self.units}
        self.left = {k: why[k] or "not asked for" for k in readable if k not in chosen}
        self.added = replies.added(chosen, groups)
        # a second probe: a sender called by the check above may hold its request to be still on its way
        self.build = scrape.Builder(Probe(pack.pool))
        types, self.gates_of = info.schedule_types(pack.probe.lua, pack.pool), snapshot.gate_reader(pack)
        self.ctx_of = lambda login, svr: scrape.Ctx(pack.probe, pack.pool, types, login, svr)
        self.parse = message_factory.GetMessageClass(pack.pool.FindMessageTypeByName("cs.Dn")).FromString

    def walk(self, hold):
        from gamelab.client.scrape import Walk
        return Walk(self.units, self.build, self.ctx_of, self.gate_names, self.parse, hold, self.left)

    def print_added(self, out):
        """What an option adds to the default, by name."""
        for line in self.added:
            out(line)


def stored_login(stored, sessions, setup):
    """(the `conn.Dn_Login` of the first of `sessions` that holds one, its time in seconds), or None."""
    for name in sessions:
        for dn in stored.session(name).values():
            m = setup.parse(dn)
            if m.WhichOneof("reply") == "conn" and m.conn.WhichOneof("body") == "login":
                return m.conn.login, m.svrMs // 1000
    return None


def offline(setup, hold, login, svr, ask):
    """A walk without a connection; `ask` answers for the server."""
    walk = setup.walk(hold)
    walk.start(login, svr, setup.gates_of(login))
    for u in walk.units:
        walk.unit(u, ask)
    return walk


class _Needed(Exception):
    pass


def _would_ask(job):
    raise _Needed


def scope(args):
    from gamelab.client.readings import replies
    parts = [*sorted(args.tier), *sorted(".".join(k) for k in args.only), *([] if args.with_messages else ["no messages"]),
             *replies.asked(args)]
    return " ".join(parts) or "all"


def print_names(out, done):
    """The requests that were left out, by reason; the classes that are never sent only counted (`ledger` has them)."""
    from gamelab.client import scrape
    for what in sorted(set(done.values()) - {"changes", "never", "no data", *scrape.READ}):
        out(f"{what}: " + ", ".join(".".join(k) for k in sorted(done) if done[k] == what))


def print_ledger(out, stop, detail, done, gaps, names=False, held=(), ended_by=None):
    from gamelab.client import scrape
    if names:
        print_names(out, done)
    if stop:
        n = Counter("read" if w in scrape.READ else w for w in done.values())
        out("so far: " + ", ".join(f"{w} {n[w]}" for w in sorted(n)))
    out(scrape.last_line(stop, detail, done, gaps, held, ended_by))


def plan(args, setup, index, chain, stored, sessions, out=print):
    """Walk the jobs over the newest login on disk. A reply that no session holds makes the estimate a range."""
    from gamelab.client import scrape
    setup.print_added(out)
    fixed = sum(u.source is None for u in setup.units)
    found = stored_login(stored, sessions, setup)
    if found is None:
        most = sum(u.source.limit if u.source else 1 for u in setup.units)
        out(f"jobs: fixed {fixed}, from sources at most {most - fixed}; no login of this account is on disk")
        return 0
    login, at = found
    replies = {}
    for name in reversed(sessions):   # the newest one last
        for dn in stored.session(name).values():
            m = setup.parse(dn)
            module = m.WhichOneof("reply")
            if module and not m.HasField("error"):
                replies[module, getattr(m, module).WhichOneof("body")] = dn

    to_ask = {}

    def ask(job):
        to_ask.setdefault(f"{job.module}.{job.action}", []).append(job.label)
        return "planned", replies.get((job.module, job.action)), None
    hold = holder(index, chain, stored, setup.uni, int(time.time()), args.retry_refused, setup.changed, setup.codes)
    walk = offline(setup, hold, login, chain.svr or 1, ask)
    n, by_tier = Counter(), Counter()
    tiers = {k: scrape.tier(r, [u.source for u in setup.units if u.row.key == k and u.source])
             for k, r in {u.row.key: u.row for u in setup.units}.items()}
    for key, name, what, k in walk.notes:
        n[what] += k
        if what == "planned":
            n["fixed" if not name else "sourced"] += k
            by_tier[tiers[key]] += k
    waiting = {(k, s) for k, s, what, _ in walk.notes if what == "waits for a reply"}
    more = sum(u.source.limit for u in setup.units if u.source and (u.row.key, u.source.name) in waiting)
    least, most = n["planned"] + 2, n["planned"] + 2 + more
    out(f"jobs: fixed {n['fixed']}, from sources {n['sourced']}; on disk already {n['fetched earlier'] + n['fresh']}; "
        f"up to {more} more from {len(waiting)} sources whose replies no session holds yet")
    out(f"by the login of {(time.time() - at) / 3600:.0f} h ago; what is open is judged at the time of the run")
    out("order: " + ", ".join(f"{t} {by_tier[t]}" for t in scrape.TIERS))
    each = args.pace + ANSWER_S
    out(f"requests: {least} to {most}, the two logins included; {least * each / 60:.0f} to {most * each / 60:.0f} min at "
        f"{args.pace:g} s and the server's answers; budget {args.max_requests}")
    if walk.failures:
        out(f"builder failed: {len(walk.failures)}: " + ", ".join(sorted({".".join(f[:3]) for f in walk.failures})))
    if walk.held:
        out(scrape.held_words(walk.held))
    done = scrape.results(setup.classes, walk)
    if args.names:
        for name, labels in to_ask.items():   # in the order of the first of each
            out(f"to ask: {name} {len(labels)}" + (f": {', '.join(labels)}" if any(labels) else ""))
        print_names(out, done)
    left = Counter(w for w in done.values() if w not in scrape.READ)
    out(f"requests of the client {len(done)}: to read {len(done) - sum(left.values())}; left out: "
        + ", ".join(f"{w} {left[w]}" for w in sorted(left)))
    return 0


def run(args, setup, index, chain, stored, rk, sk, cfg, roots, folder, *, uid, out=print):
    """The `run` command after its arguments and inputs are read; returns the exit code."""
    from gamelab.client import scrape, session as sess
    from gamelab.client.ledger import keep
    from tools import fetch_records
    from tools.snapshot import GO_ON_AGE
    now, base = int(time.time()), stored.base
    out(f"pack {setup.pack.number}")
    setup.print_added(out)
    hold = holder(index, chain, stored, setup.uni, now, args.retry_refused, setup.changed, setup.codes)
    if chain.sessions:
        out(f"goes on from {len(chain.sessions)} stopped run{'s' * (len(chain.sessions) > 1)}")
        found = stored_login(stored, chain.sessions, setup)
        if found:
            try:
                walk = offline(setup, hold, found[0], chain.svr, _would_ask)
            except _Needed:
                pass
            else:
                out("nothing to send: no login")
                print_ledger(out, None, None, scrape.results(setup.classes, walk), walk.gaps(), args.names, walk.held)
                return 0
    if not setup.units:
        out("nothing to send: no login")
        return 0
    try:
        tpl = fetch_records.template(roots, rk, setup.pack.pool, uid=uid)
    except fetch_records.Missing as e:
        print(f"cannot run, missing: {e}", file=sys.stderr)
        return 1
    gate = fetch_records.first_gate(cfg, rk, sk, setup.pack.pool) if args.live else args.to
    cfg = {**cfg, "host": {**cfg["host"], "gate": [gate], "aoi": []}}
    streams = fetch_records.session_folder(base)
    walk = setup.walk(hold)
    rows = {u.row.key: u.row for u in setup.units}.values()
    transport = fetch_records.make_transport(streams, args.live, sess.snapshot_wire_ids(rows), rk)

    def record(job, what, code, dn):
        if dn is None:
            return index.record(streams.name, job, int(time.time()), what, code=code)
        m = setup.parse(dn)
        index.record(streams.name, job, int(time.time()), what, cli_seq=m.cliSeq, svr_ms=m.svrMs,
                     reply=scrape.reply_bytes(dn, module_id(setup.uni, job)))
    session = scrape.ScrapeSession(
        transport, rk, sk, cfg, tpl, walk, record=record, on_login=lambda svr: index.logged_in(streams.name, svr),
        gates_of=setup.gates_of, max_refusals=args.max_refusals, max_refused=args.max_refused,
        refused_before=index.refused(now - GO_ON_AGE, setup.codes.argument), arguments=setup.codes.argument, ending=setup.codes.ending,
        on_unwritten=lambda job: keep(folder, args.live, job.module, job.action),
        skip=setup.codes.skip, pool=setup.pack.pool, pace=args.pace, max_requests=args.max_requests, expect_uid=uid if args.live else None)
    index.begin(streams.name, chain, scope(args), setup.pack.number, now)
    outcome = session.run()
    if outcome.unwritten:   # said first: what comes below needs the same disk
        print(f"stopped: {outcome.stop} ({outcome.detail})", file=sys.stderr)
        return outcome.code
    if outcome.stop == "server":
        code = setup.pack.pool.FindEnumTypeByName("errorx.Code").values_by_number.get(session.refusal_code)
        outcome.detail += f" {code.name}" if code else ", a code the schemas do not hold"
    index.end(streams.name, outcome.stop, outcome.detail, outcome.requests)
    done, gaps = scrape.results(setup.classes, walk), walk.gaps()
    write_report(folder / f"scrape-{streams.name}.json", {
        "session": streams.name, "pack": setup.pack.number, "live": bool(args.live), "scope": scope(args), "at": int(time.time()),
        "stop": outcome.stop, "detail": outcome.detail, "requests": outcome.requests,
        "rows": {".".join(k): v for k, v in sorted(done.items())}, "left_out_sets": dict(gaps),
        "failures": sorted({".".join(f) for f in walk.failures})})
    code = outcome.code
    if not any(streams.iterdir()):
        streams.rmdir()
    elif args.live:   # a local server's replies are no records
        code = harvest(streams, base, rk, out) or code
    n = Counter(what for _, _, what, _ in walk.notes)
    out(f"requests sent: {outcome.requests} of {args.max_requests}; answered {n['fetched']}, refused {len(outcome.refused)}, "
        f"on disk already {n['fetched earlier'] + n['fresh']}")
    print_ledger(out, outcome.stop, outcome.detail, done, gaps, args.names, walk.held, walk.ended_by)
    return code


def harvest(streams, base, rk, out):
    """The battle records and shared lineups of a live session into the records store; 1 when that failed."""
    from gamelab.sim import host
    from tools import fetch_records, records
    try:
        with fetch_records.open_store(base) as store:
            h = records.harvest(store, [streams], host.pool(), rk)
    except Exception as e:   # the replies are safe in the stream files: say so, and go on to the last line
        out(f"harvest failed ({type(e).__name__}): the replies are in the session folder")
        return 1
    out(f"stored: records {h['records_new']} new, lineups {h['lineups_new']} new, shares {h['share_new']} new")
    return 0


def write_report(path, data):
    path = ensure_outside_repo(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1)
        f.write("\n")


def validate_fetch(ap, args):
    """Argument errors exit 2 before any file or socket is touched."""
    from tools import fetch_records
    rows = {".".join(r.key): r for r in readings.rows()[0]}
    for name in args.only:
        if name not in rows or rows[name].kind != "read-only":
            why = f"it is {rows[name].kind}, not read-only" if name in rows else "no such reviewed request"
            ap.error(f"--only {name}: {why}")
    args.only = {rows[n].key for n in args.only}
    if not math.isfinite(args.pace) or args.pace < fetch_records.PACE_FLOOR:
        ap.error(f"--pace must be at least {fetch_records.PACE_FLOOR:g} seconds")
    if not 1 <= args.max_requests <= SCRAPE_MAX:
        ap.error(f"--max-requests must be from 1 to {SCRAPE_MAX}")
    if args.cmd == "plan":
        return
    if not 0 <= args.max_refusals <= 50:
        ap.error("--max-refusals is 0 to 50")
    if not 0 <= args.max_refused <= 100:
        ap.error("--max-refused is 0 to 100")
    if bool(args.live) == bool(args.to):
        ap.error("give exactly one of --to 127.0.0.1:PORT and --live")
    if args.to:
        host_, _, port = args.to.rpartition(":")
        if host_ not in fetch_records.LOOPBACK:
            ap.error("--to takes only 127.0.0.1:PORT; use --live for the official server")
        if not port.isdigit() or not 0 < int(port) < 65536:
            ap.error("--to needs a port: 127.0.0.1:PORT")


def fetch_command(ap, args):
    """`plan` and `run`: the arguments, then what lies in the caller's work folder, then the pack in use."""
    from gamelab.client import session as sess
    from gamelab.client.ledger import Index, changed, settle
    from gamelab.server import codec
    from tools import accounts, fetch_records, mode_smoke, snapshot
    validate_fetch(ap, args)
    name, uid = accounts.resolve(ap, args.acct)
    live = args.cmd == "plan" or bool(args.live)
    try:
        folder = ensure_outside_repo(work_dir("snapshot")) / name
        base = work_dir("snapshot") / ("streams" if live else "local")
        # before the pack is chosen: the keys, the captures and Game.json are in the main work folder only
        got = fetch_records.inputs(need_keys=True) if args.cmd == "run" else (codec.request_key(),)
        mode_smoke.use_hotupdate_pack()
        pack = snapshot.open_pack()
        codes = sess.read_codes(pack.probe.lua, pack.pool)
        setup = Setup(args, pack)
        setup.codes = codes
        if args.cmd == "run":
            settle(folder, live, int(time.time()))
        setup.changed = changed(sorted(folder.parent.glob("*/scrape.db")), live)   # of every account
        held = {setup.left[k] for k in args.only if k in setup.left}
        if held:
            raise ValueError("--only names a request that is left out: " + ", ".join(sorted(held)))
    except (InsideRepoError, snapshot.PackError, readings.ReadingsError, fetch_records.Missing, ValueError, OSError,
            sqlite3.Error) as e:
        print(f"cannot {args.cmd}: {e}", file=sys.stderr)
        return 1

    def go():
        folder.mkdir(parents=True, exist_ok=True)
        stored = Stored(base, got[0])
        with Index(folder / "scrape.db", live) as index:
            chain = index.chain(scope(args), pack.number, int(time.time()), snapshot.GO_ON_AGE)
            if args.cmd == "run":
                return run(args, setup, index, chain, stored, *got, folder, uid=uid)
            sessions = sorted({p.stem.removeprefix("scrape-") for p in folder.glob("*fetch-*.json")
                               if json.loads(p.read_text(encoding="utf-8"))["live"]}, reverse=True)
            return plan(args, setup, index, chain, stored, [s for s in sessions if (base / s).is_dir()])
    return accounts.guarded(args.cmd == "run" and args.live, name, go)


def stored_evidence(pack, folders, key, marks):
    """(`scrape_evidence.Evidence` of the sessions in `folders`, {mark name: its type})."""
    from google.protobuf import message_factory
    from tools import scrape_evidence
    parse, parse_push = (message_factory.GetMessageClass(pack.pool.FindMessageTypeByName(n)).FromString
                         for n in ("cs.Dn", "push.Push"))
    number = {v.name.removeprefix("FlagType_"): v.number for v in pack.pool.FindEnumTypeByName("enumx.FlagType").values}
    return scrape_evidence.Evidence([scrape_evidence.read_session(f, key, parse, parse_push) for f in folders],
                                    {number[m] for m in marks if m in number}), number


def evidence_command(args):
    from gamelab.client.readings import replies
    from gamelab.server import codec
    from tools import mode_smoke, scrape_evidence, snapshot
    folders, key = scrape_evidence.session_folders(work_dir()), codec.request_key()   # before the pack is chosen
    if key is None or not folders:
        print("needs WORK/keys/request.key and stored sessions", file=sys.stderr)
        return 1
    mode_smoke.use_hotupdate_pack()
    try:
        pack = snapshot.open_pack()
        marks = replies.server_marks(pack.probe.lua, pack.pool)
    except (snapshot.PackError, ValueError) as e:
        print(f"cannot check: {e}", file=sys.stderr)
        return 1
    found, number = stored_evidence(pack, folders, key, marks)
    by_module = replies.marks(marks, {m for m, _ in screens.universe(pack.pool)})
    return scrape_evidence.report(readings.rows()[0], found, by_module, number, names=args.names)


LIFT_FIRST = ("Look at the detail of the stop first: 'a push:' there means that a push told the change, anything else was the "
              "reply itself, and then the block is right. An error reply that changed the account is not found by this command. "
              "A held request ('held: code N') is released the same way, with every argument it is held for.")


def lift_command(ap, args):
    """Take the block, or the holds, away from one request on every account, after its row was read again. Not when a stored reply to it changes
    the account: that is no false alarm. A push leaves no such reply."""
    from gamelab.client.ledger import Index, changed, settle
    from gamelab.client.readings import replies
    from gamelab.client.session import read_codes
    from gamelab.server import codec
    from tools import mode_smoke, scrape_evidence, snapshot
    key, reason = tuple(args.request.split(".")), args.reason.strip()
    if not reason:
        ap.error("--reason: say what was read, and why the request may be sent again")
    if key not in {r.key for r in readings.rows()[0] if r.kind == "read-only"}:
        ap.error(f"{args.request} is no read-only request")
    paths = sorted(work_dir("snapshot").glob("*/scrape.db"))   # before the pack is chosen: in the main work folder only
    folders, request_key = scrape_evidence.session_folders(work_dir()), codec.request_key()
    if request_key is None or not folders:
        print("cannot lift: needs WORK/keys/request.key and stored sessions, to see what its replies did", file=sys.stderr)
        return 1
    mode_smoke.use_hotupdate_pack()
    try:
        ensure_outside_repo(work_dir("snapshot"))
        pack = snapshot.open_pack()
        group = replies.groups([key], pack.probe.lua, pack.pool, {m for m, _ in screens.universe(pack.pool)})[key]
        codes, held = read_codes(pack.probe.lua, pack.pool), []
        blocked = [p for p in paths if key in changed([p], True)]
        for path in blocked:
            settle(path.parent, True, int(time.time()))
        for path in paths:
            with Index(path, True) as index:
                if any(waits(index.answers(*key, sha), index.lifted(*key), codes, int(time.time()))
                       for sha in index.bodies(*key)):
                    held.append(path)
        found = stored_evidence(pack, folders, request_key, ())[0]
    except (InsideRepoError, snapshot.PackError, ValueError, OSError, sqlite3.Error) as e:
        print(f"cannot lift: {e}", file=sys.stderr)
        return 1
    if blocked and group in (replies.MARK, replies.NO_REPLY):
        print(f"not lifted: {args.request} is '{group}'", file=sys.stderr)
        return 1
    if not blocked and not held:
        print(f"not lifted: {args.request} is not blocked and not held", file=sys.stderr)
        return 1
    if found.changed[key]:
        print(f"not lifted: a stored reply to {args.request} changes the account itself: {', '.join(found.changed[key])}",
              file=sys.stderr)
        return 1
    damaged = sorted({session for module, session in found.damaged if module in ("", key[0])})
    if damaged:
        print(f"not lifted: a reply that may be of {args.request} does not parse, in session {', '.join(damaged)}",
              file=sys.stderr)
        return 1
    lift = sorted({*blocked, *held})
    for path in lift:
        with Index(path, True) as index:
            index.lift(*key, reason, int(time.time()))
    print(f"lifted: {args.request}, on {len(lift)} account{'s' * (len(lift) > 1)}; the old entries stay")
    return 0


def where_command(ap, args):
    from gamelab.client.ledger import Index
    from tools import accounts
    module, _, action = args.request.partition(".")
    name, _ = accounts.resolve(ap, args.acct)
    path = work_dir("snapshot") / name / "scrape.db"
    if not path.is_file():
        print("no scrape run of this account yet", file=sys.stderr)
        return 1
    with Index(path, True) as index:
        r = index.newest(module, action)
    if r is None:
        print(f"no answer to {args.request} on disk", file=sys.stderr)
        return 1
    print(work_dir("snapshot") / "streams" / r["session"])
    return 0


def fetch_arguments(p):
    from gamelab.client.readings import replies
    p.add_argument("--acct", required=True, help="the account (tools.accounts)")
    p.add_argument("--tier", action="append", default=[], choices=("open", "own", "boards", "rest"), help="only this part")
    p.add_argument("--only", action="append", default=[], metavar="MODULE.ACTION", help="only this read-only request")
    p.add_argument("--with-messages", action=argparse.BooleanOptionalAction, default=True, help="also what players wrote")
    replies.add_options(p)
    p.add_argument("--retry-refused", action="store_true", help="ask again what was refused before")
    p.add_argument("--pace", type=float, default=2.0, help="seconds between requests (default and least 2)")
    p.add_argument("--max-requests", type=int, default=SCRAPE_DEFAULT, help=f"budget of the login (default {SCRAPE_DEFAULT})")
    p.add_argument("--names", action="store_true", help="also name the requests that were left out, by reason; `plan`: and what it "
                   "would ask, in order")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.scrape", description="One login that reads everything, and the ledger of requests")
    sub = ap.add_subparsers(dest="cmd", required=True)
    lp = sub.add_parser("ledger", help="count the requests by class (offline); exit 1 while one is unexplained")
    lp.add_argument("--batch", choices=tuple(readings.BATCHES), help="only this review batch")
    lp.add_argument("--names", action="store_true", help="print the requests that are not explained")
    fetch_arguments(sub.add_parser("plan", help="how many requests a run would send (offline)"))
    rp = sub.add_parser("run", help="log in once and read everything")
    fetch_arguments(rp)
    rp.add_argument("--live", action="store_true", help="the official server")
    rp.add_argument("--to", metavar="127.0.0.1:PORT", help="a server on this machine")
    rp.add_argument("--max-refusals", type=int, default=10, help="refusals in a row before the run stops (0 to 50, default 10)")
    rp.add_argument("--max-refused", type=int, default=20, help="refusals in all before the run stops (0 to 100, default 20)")
    ep = sub.add_parser("evidence", help="hold the lists of answered requests against every stored reply (offline)")
    ep.add_argument("--names", action="store_true", help="name the requests of each group")
    wp = sub.add_parser("where", help="the folder of the newest answer to a request")
    wp.add_argument("--acct", required=True)
    wp.add_argument("request", metavar="MODULE.ACTION")
    bp = sub.add_parser("lift", help="let a request that changed the account, or is held, be sent again, once its row "
                        "was read again",
                        epilog=LIFT_FIRST)
    bp.add_argument("request", metavar="MODULE.ACTION")
    bp.add_argument("--reason", required=True, help="what was read, and why the request may be sent again")
    args = ap.parse_args(argv)
    if args.cmd == "lift":
        return lift_command(ap, args)
    if args.cmd == "ledger":
        return ledger(args)
    if args.cmd == "evidence":
        return evidence_command(args)
    return where_command(ap, args) if args.cmd == "where" else fetch_command(ap, args)


if __name__ == "__main__":
    sys.exit(main())
