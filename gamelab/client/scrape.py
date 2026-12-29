"""One login that reads everything the server gives, as jobs (OPT-77).

Why: `SnapshotSession` sends each reviewed row once, with the one body the row holds. Most requests take an argument that a
config table, the login or an earlier reply holds (`gamelab.client.readings`, `Source`). This turns rows and sources into
jobs, in an order that is worth most when the login is cut short, and sends them under the same rules.

**What may be sent.** Only a request whose row is `read-only` with evidence that starts `READ IN CODE`; `ScrapeSession`
refuses to be made with any other. Each body is what the client's own sender gives for the argument set in the offline
probe (`Builder`): exactly one request, of the row's module and action, or nothing is sent (`builder failed`). The session
takes only bodies it built itself (`Forbidden`), and the transport only the wire ids of these rows and of the logins.
By default a row is sent only when the server's own replies speak for it too (`gamelab.client.readings.replies`).

**A reply that changes the account** (`cs.Dn.extra.override`) ends the run at once with `override` and names the request. It is
written down with its result `changed`, and no later run sends that request again (`tools.scrape.holder`).

**Order** (`TIERS`): `open`, what is open today (rows behind a `ScheduleType_*` gate); `own`, the account's state and battles;
`boards`, the rank boards, shared teams and battle records; `rest`. A row whose reply another one needs moves in front of it.

**Refusals** are `SnapshotSession._group`'s, called for every job and not written again here: a code on a list skips the
job, every other code ends the run at once, more than `max_refusals` in a row or `max_refused` in all end it too, and the
jobs refused in the stopped runs it goes on from count. Beside that a source ends after `SOURCE_REFUSALS` refusals in a row
with one code. That only cuts a source short: it never keeps a run going. There is no second login after any stop.

**Walk.** `Walk` holds which jobs there are and what became of each, and no connection: a session drives it with a function that
sends, a plan with one that does not. `hold(job, ttl_h, needed)` gives what is known without asking.

`Ctx` is the contract of `readings`. shortcut: its `now` is this machine's clock, as in `tools.snapshot.gate_reader`.
"""
import time
from collections import Counter
from typing import NamedTuple

from gamelab.client import readings, screens
from gamelab.client.ledger import body_sha
from gamelab.client.session import Forbidden, SnapshotSession, Stop, _sub

TIERS = ("open", "own", "boards", "rest")
BOARD_MODULES = frozenset({"rank", "share_lineup", "btrecord", "firstPass", "hero_vote"})   # the other modules of the
# batch `boards` are friends, other players' pages and chat: the last tier
BATCH_ORDER = ("pve", "pvp", "boards", "guild", "home", "account")   # inside a tier: battles first
SOURCE_REFUSALS = 3

CHANGED = "changed the account"   # an earlier answer did: never sent again
READ = frozenset({"fetched", "fetched earlier", "fresh", "planned"})
# What became of a request that was not read, the first that applies. The last two are no gap: nothing is there to read.
NOT_READ = ("not reached", CHANGED, "builder failed", "gate not read", "refused", "refused earlier", "waits for a reply",
            "no source for the argument", "state not met", "not open")
NO_GAP = frozenset({"state not met", "not open"})
GAPS = ("bound reached", *(w for w in NOT_READ if w not in NO_GAP))   # of single argument sets


class Job(NamedTuple):
    module: str
    action: str
    sha: str
    body: dict
    source: str   # "" for a row without one
    label: str

    @property
    def key(self):
        return self.module, self.action, self.sha


class Unit(NamedTuple):
    """A read-only row with one of its sources, or a row that has none."""
    row: screens.Row
    source: readings.Source | None

    @property
    def id(self):
        return self.row.key, self.source.name if self.source else ""


def tier(row, sources):
    batch = readings.batch_of(row.module, readings.batch_table())
    if batch == "boards":
        return "boards" if row.module in BOARD_MODULES else "rest"
    if any(g.startswith("ScheduleType_") for g in row.gate):
        return "open"
    return "own" if batch in ("pve", "pvp") or all(s.ttl_h == 0 for s in sources) else "rest"


def units(rows, sources, tiers=(), only=()):
    """[Unit] in the order they are asked. `tiers` and `only` (row keys) narrow it; what their sources need stays in."""
    rows = {r.key: r for r in rows if r.kind == "read-only"}
    by = {}
    for s in sources:
        by.setdefault(s.key, []).append(s)
    table = readings.batch_table()
    rank = {k: (TIERS.index(tier(r, by.get(k, ()))), BATCH_ORDER.index(readings.batch_of(r.module, table)))
            for k, r in rows.items()}
    order, seen = [], set()

    def visit(key):
        if key in rows and key not in seen:
            seen.add(key)
            for s in by.get(key, ()):
                for need in s.needs:
                    visit(need)
            order.append(key)
    for key in sorted(rows, key=rank.get):
        if (not tiers or TIERS[rank[key][0]] in tiers) and (not only or key in only):
            visit(key)
    return [Unit(rows[k], s) for k in order for s in by.get(k) or (None,)]


class BuildError(Exception):
    pass


class Builder:
    """The body the client's own sender gives, from the offline probe. Each is built once: a sender may drop a repeat while
    its first request waits for a reply (`IdleArenaProxy._send`), and in the probe none ever comes."""

    def __init__(self, probe):
        self.probe, self._built = probe, {}

    def __call__(self, row, source, a):
        key = row.key, source.name, repr(a.args), a.prime
        if key not in self._built:
            self._built[key] = self._build(row, (row.prime, source.prime, a.prime), a.args)
        body = self._built[key]
        if body is None:
            raise BuildError
        return body

    def _build(self, row, primes, args):
        from lupa.lua54 import LuaError
        from gamelab.client.probe import ProbeError
        from gamelab.sim import host
        try:
            for lua in filter(None, primes):
                host.trusted(self.probe.lua, lua)
            sent = self.probe.emit(row.sender, args)
        except (ProbeError, LuaError):
            return None
        if len(sent) != 1 or sent[0].how == "Notify" or sent[0].module != row.module or list(sent[0].body) != [row.action]:
            return None
        return sent[0].body


class Ctx:
    """The contract of `readings` on a real login. `types`: {schedule id: type without its prefix} (`info.schedule_types`)."""

    # A config table answers `pairs` alone: its rows are behind a metatable that a plain walk from Python does not see.
    COPY = ("local function copy(t) if type(t) ~= 'table' then return t end "
            "local o = {} for k, v in pairs(t) do o[k] = copy(v) end return o end ")

    def __init__(self, probe, pool, types, login, svr, clock=time.time):
        self.login, self.uid, self.svr = login, login.user.uid, svr
        self._probe, self._pool, self._types, self._clock = probe, pool, types, clock
        self._tables, self._asked = {}, {}

    @property
    def now(self):
        return int(self._clock())

    def table(self, name):
        if name not in self._tables:
            from gamelab.sim import host
            self._tables[name] = _keyed(host.to_py(self._probe.lua.execute(
                self.COPY + f"return copy(ed.getDataTable({name!r}) or {{}})")))
        return self._tables[name]

    def enum(self, name):
        return {v.name: v.number for v in self._pool.FindEnumTypeByName("enumx." + name).values}

    def schedules(self, name):
        from tools import info
        now = self.now
        is_open = {s.id for s in self.login.user.schedules if self._types.get(s.id) == name and info.judge(s, now) == info.OPEN}
        return [r for i, r in sorted(self.table("Schedule").items()) if i in is_open]

    def asked(self, key):
        return self._asked.get(key, [])

    def replies(self, key):
        return [m for _, m in self.asked(key)]

    def add(self, key, args, message):
        self._asked.setdefault(key, []).append((args, message))


def _keyed(value):
    if isinstance(value, list):   # an array has the keys 1, 2, ...
        value = dict(enumerate(value, 1))
    return {k: _keyed(v) for k, v in value.items()} if isinstance(value, dict) else value


class Walk:
    """The jobs of `units` and what became of them. `ctx_of(login, svr)` makes the context; `gate_names`: every gate the
    schemas know. `parse(dn)`: the `cs.Dn` message of a reply's bytes. After it: `notes` [(row key, source name, what, how
    many)]."""

    def __init__(self, units_, build, ctx_of, gate_names, parse, hold=lambda job, ttl_h, needed: None, left=()):
        self.units, self.build, self.ctx_of, self.parse, self.hold = list(units_), build, ctx_of, parse, hold
        self.gate_names = frozenset(gate_names) | {screens.ALWAYS}
        self.needed = {n for u in self.units if u.source for n in u.source.needs}
        self.left = dict(left)   # {row key: why it is not among the units}
        self.notes, self.failures = [], []
        self._ended, self._jobs, self._got = set(), set(), set()
        self.ctx, self.gates = None, frozenset()

    def start(self, login, svr, gates):
        self.ctx, self.gates = self.ctx_of(login, svr), frozenset(gates) | {screens.ALWAYS}

    def note(self, unit, what, n=1):
        self.notes.append((*unit.id, what, n))

    def unit(self, u, ask):
        """Ask everything of one unit. `ask(job)` gives (what, the reply's bytes or None, code or None), or raises."""
        before = len(self.notes)
        if u.source is None:
            if self._open(u, u.row.gate or ("",)):   # a row without a gate and without a source is never sent
                self._job(u, readings.Args(u.row.args), u.row.body, ask)
        elif self._open(u, u.row.gate):
            self._source(u, ask)
            if len(self.notes) == before:
                self.note(u, "state not met")
        self._ended.add(u.id)

    def _open(self, u, gate):
        if not set(gate) <= self.gate_names:
            self.note(u, "gate not read")
        elif not set(gate) <= self.gates:
            self.note(u, "not open")
        else:
            return True
        return False

    def _source(self, u, ask):
        s, asked, seen, last, in_a_row = u.source, 0, set(), None, 0
        if not s.limit:
            return self.note(u, "no source for the argument")
        if s.kind == "reply" and s.needs and not any(k in self._got for k in s.needs):
            return self.note(u, self._why_not(s.needs))
        while True:
            try:
                sets = s.expand(self.ctx)
            except Exception as e:   # a reply or a table of another shape: nothing of it is sent
                self.failures.append((*u.row.key, s.name, type(e).__name__))
                return self.note(u, "builder failed")
            left = [a for a in sets if (repr(a.args), a.prime) not in seen]
            for i, a in enumerate(left):
                if asked == s.limit:
                    return self.note(u, "bound reached", len(left) - i)
                seen.add((repr(a.args), a.prime))
                if not self._open(u, a.gate):
                    continue
                asked += 1
                try:
                    body = self.build(u.row, s, a)
                except BuildError:
                    self.failures.append((*u.row.key, s.name, "BuildError"))
                    self.note(u, "builder failed")
                    continue
                code = self._job(u, a, body, ask)
                in_a_row = 0 if code is None else in_a_row + 1 if code == last else 1
                last = code
                if in_a_row == SOURCE_REFUSALS:
                    if i + 1 < len(left):
                        self.note(u, "refused", len(left) - i - 1)
                    return None
                if u.row.key in s.needs:
                    break   # its own reply may name the next one
            else:
                return None

    def _job(self, u, a, body, ask):
        """The refusal code, or None."""
        job = Job(*u.row.key, body_sha(body), body, u.id[1], a.label)
        if job.key in self._jobs:   # another source gave the same request
            return None
        self._jobs.add(job.key)
        needed = u.row.key in self.needed
        what, dn, code = self.hold(job, u.source.ttl_h if u.source else 0, needed) or ask(job)
        self.note(u, what)
        if dn is not None and needed:
            self.ctx.add(u.row.key, a, getattr(getattr(self.parse(dn), job.module), job.action))
            self._got.add(u.row.key)
        return code

    def _why_not(self, needs):
        """Why no reply of `needs` is there: nothing to read when all of them are closed, else the first gap."""
        whys = [self.became(k) for k in needs]
        return next(("waits for a reply" if w in READ or w in self.left.values() else w for w in whys if w not in NO_GAP), "state not met")

    def became(self, key):
        """What became of a request of `units`: one of `READ`, else the first of `NOT_READ` that applies; of another row
        why it is not among them."""
        if key in self.left:
            return self.left[key]
        whats = [w for k, _, w, _ in self.notes if k == key]
        if CHANGED in whats:
            return CHANGED   # also when a push told it after the reply was read
        read = next((w for w in whats if w in READ), None)
        if read:
            return read
        if any(u.id not in self._ended for u in self.units if u.row.key == key):
            return "not reached"
        return next((w for w in NOT_READ if w in whats), "not reached")

    def gaps(self):
        """Counter of the argument sets that were left out of requests that were read (a source not reached counts as one)."""
        read = {u.row.key for u in self.units if self.became(u.row.key) in READ}
        out = Counter()
        for key, _, what, n in self.notes:
            if key in read and what in GAPS:
                out[what] += n
        out["not reached"] += sum(u.id not in self._ended for u in self.units if u.row.key in read)
        return +out


class ScrapeSession(SnapshotSession):
    """The login, then every unit of `walk`. `record(job, what, code, dn)` puts an answer on disk before the next request;
    `on_login(svr)` is told the game server. Stops, pace, budget, account check and limits are `SnapshotSession`'s."""

    def __init__(self, transport, request_key, sign_key, game_config, template, walk, *, record, on_login=lambda svr: None, **kw):
        rows = list({u.row.key: u.row for u in walk.units}.values())
        for r in rows:
            if not r.evidence.startswith("READ IN CODE"):
                raise Forbidden(f"{r.module}.{r.action} is not read in the client's code")
        super().__init__(transport, request_key, sign_key, game_config, template, rows, **kw)
        self.walk, self.record, self.on_login = walk, record, on_login
        self.groups = list(walk.units)
        self._bodies = {r.module: [] for r in rows}   # filled with the bodies built, one by one
        self._unit_of = {}   # job key: its unit

    def _logged_in(self, login):
        self.walk.start(login, self.rpc.sdk_reply[0], self.gates_of(login))
        self.out.gates_read = True
        self.on_login(self.walk.ctx.svr)

    def _group(self, unit):
        self.walk.unit(unit, lambda job: self._ask(unit, job))

    def _ask(self, unit, job):
        self._bodies[job.module].append(job.body)
        self._unit_of[job.key] = unit
        try:
            SnapshotSession._group(self, job)
        except BaseException:
            if not self._changes and job.key in self.out.refused:   # the refusal that was one too many: written down too
                self.record(job, "refused", self.out.refused[job.key], None)
                self.walk.note(unit, "refused")
            raise
        code = self.out.refused.get(job.key)
        self.record(job, "refused" if code is not None else "fetched", code, None if code is not None else self._dn)
        return ("refused", None, code) if code is not None else ("fetched", self._dn, None)

    def _changed(self, job, dn):
        self.record(job, "changed", self.out.refused.get(job.key), dn)
        self.walk.note(self._unit_of[job.key], CHANGED)


def overridden(dn):
    """The names of the parts of the account that a `cs.Dn` changes by itself; [] for a reply that changes nothing."""
    if not dn.HasField("extra") or not dn.extra.override.ByteSize():
        return []
    return [f.name for f, _ in dn.extra.override.ListFields()] or ["unknown"]


def reply_bytes(dn, module_id):
    """The bytes of the reply's own message union in a `cs.Dn`, without the envelope; b"" when it has none."""
    return _sub(dn, module_id) or b""


# ---- the ledger of a run

EXPECTED = frozenset({"changes", "unknown effect", "never", "no data"}) | NO_GAP   # what a finished run may leave out


def results(classes, walk):
    """{request key: what became of it} of every request. `classes`: `screens.classify`'s."""
    out = {}
    for key, (kind, tag) in classes.items():
        if kind == "changes":
            out[key] = "unknown effect" if tag == "ASSUMED" else "changes"
        elif kind == "read-only":
            out[key] = walk.became(key)
        else:
            out[key] = kind
    return out


def last_line(stop, detail, done, gaps):
    if stop:
        return "stopped: " + (f"{stop} ({detail})" if detail else stop)
    n = Counter(done.values())
    read = sum(n.pop(w, 0) for w in READ)
    word = "finished" if set(n) <= EXPECTED and not gaps else "not finished"
    line = f"stopped: no; {word}: read {read} of {len(done)} requests"
    if n:
        line += "; left out: " + ", ".join(f"{w} {n[w]}" for w in sorted(n))
    if gaps:
        line += "; argument sets left out of what was read: " + ", ".join(f"{w} {gaps[w]}" for w in sorted(gaps))
    return line
