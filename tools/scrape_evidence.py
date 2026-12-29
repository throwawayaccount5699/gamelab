"""`tools.scrape evidence`: hold what `gamelab.client.readings.replies` says about the read-only rows against every stored session.

Why: a request can change the account without a trace in the client's code; only the server's replies show it. Offline: it reads
the streams of the captures and of the fetch sessions, and prints counts and request names,
and the folder name of a session with a message that does not parse: do not paste that in public.

A clean reply says something about a mark only when the mark was set at that moment. So the marks of each session are followed
from its login through every later override, of replies and pushes alike (`flags` sets one, `rmFlags` removes one), and a reply
counts for the marks set just before it. All marks that the server deletes by itself are followed, whatever their name.

It is a problem (exit 1) when a reply to a read-only row carries any state override, when a row of `SEEN` has no stored reply,
or fewer than `MIN_SET` and is not in `TOO_FEW`, and when a mark of `CLEARED` was set before fewer than `MIN_SET` replies, or at
no next login still there. A row that was answered and is not in `SEEN`, or that can leave `TOO_FEW`, is named.

Limits: which marks belong to a panel is taken from their names; an override shows only the changes the server reports; some rows
have few stored replies, which is why the count is printed for each; a push that follows a reply is not counted against it.
"""
from collections import Counter, defaultdict
from typing import NamedTuple

from gamelab import wire
from gamelab.client.readings import replies
from gamelab.client.scrape import overridden

FOLDERS = ("captures/streams", "captures/partial/streams", "snapshot/streams", "records/sessions", "modes/state", "modes/sessions",
           "arena/sessions")
MIN_SET = 3   # replies to a row, and replies with a mark set before them


class Event(NamedTuple):
    """A login, a reply or a push of a session, in the order they came."""
    kind: str                        # login, reply or push; damaged: a message that does not parse
    key: tuple = ()                  # of a reply; of a damaged one (its module, or "" when that cannot be read; its session)
    fields: tuple = ()               # the parts of the account it overrides
    removed: frozenset = frozenset()   # {(mark type, id)}
    added: frozenset = frozenset()     # the same; of a login every mark that is set
    uid: int = 0                     # of a login
    at: int = 0                      # of a login, the server's ms


def session_folders(work):
    return [p for f in FOLDERS if (work / f).is_dir() for p in sorted((work / f).iterdir()) if p.is_dir()]


def _flags(message):
    """(marks removed, marks set) by the override of a reply or a push."""
    flag = message.extra.override.flag
    return frozenset((f.type, f.id) for f in flag.rmFlags), frozenset((f.key.type, f.key.id) for f in flag.flags)


def _module(message, data):
    """The module of a `cs.Dn` that does not parse, from the fields before the damage; "" when they do not say."""
    try:
        for n, *_ in wire.iter_fields(data):
            f = message.fields_by_number.get(n)
            if f and f.containing_oneof and f.containing_oneof.name == "reply":
                return f.name
    except wire.WireError:
        pass
    return ""


def read_session(folder, key, parse, parse_push):
    """[Event] of a folder's connections to the official game server, by time."""
    from google.protobuf.message import DecodeError
    from gamelab.server import codec, replay
    from tools import capture_run, fetch_records
    out = []
    for path in capture_run.gate_dn_streams(folder, key):
        if any(s in path.name for s in replay.OWN_SERVER):
            continue
        first, events = 0, []
        for body in fetch_records.frames(path):
            kind = body[0] & 0x0E
            if kind not in (0x04, 0x06):
                continue
            data = codec.open_body(body, key)[2]
            try:
                m = (parse if kind == 0x04 else parse_push)(data)
            except DecodeError:
                module = "push" if kind == 0x06 else _module(parse.__self__.DESCRIPTOR, data)
                events.append(Event("damaged", (module, folder.name)))
                continue
            if kind == 0x06:
                removed, added = _flags(m)
                if removed or added:
                    events.append(Event("push", removed=removed, added=added))
            else:
                first = first or m.svrMs
                module = m.WhichOneof("reply")
                if not module or m.HasField("error"):
                    continue
                k = module, getattr(m, module).WhichOneof("body")
                if k == ("conn", "login"):
                    user = m.conn.login.user
                    events.append(Event("login", uid=user.uid, at=m.svrMs,
                                        added=frozenset((f.key.type, f.key.id) for f in user.flags)))
                else:
                    events.append(Event("reply", k, tuple(overridden(m)), *_flags(m)))
        out.append((first, path.name, events))
    return [e for _, _, events in sorted(out, key=lambda c: c[:2]) for e in events]


class Evidence:
    """The counts over `sessions` ([[Event]]). `marks`: the types of the marks the server deletes."""

    def __init__(self, sessions, marks):
        self.answers = Counter()                  # row key: its replies
        self.with_mark = Counter()                # row key: its replies with any such mark set before them
        self.changed = defaultdict(Counter)       # row key: {part of the account overridden: replies}
        self.set_before = defaultdict(Counter)    # row key: {mark type: replies with it set before them}
        self.removed = defaultdict(Counter)       # row key: {mark type: replies that removed it}
        self.kept = defaultdict(set)              # row key: {mark type that the next login still had}
        self.damaged = []                         # [(module or "", session)] of the messages that do not parse
        logins = []                               # [(uid, ms, marks, rows asked)]
        for events in sessions:
            now = None                            # not known before a login
            for e in events:
                if e.kind == "login":
                    now = {f for f in e.added if f[0] in marks}
                    logins.append((e.uid, e.at, frozenset(now), set()))
                    continue
                if e.kind == "damaged":
                    self.damaged.append(e.key)
                    now = None                    # what it did to the marks is not known, up to the next login
                    continue
                if e.kind == "reply":
                    self.answers[e.key] += 1
                    self.changed[e.key].update(e.fields)
                    self.removed[e.key].update({t for t, _ in e.removed})
                    if now is not None:
                        logins[-1][3].add(e.key)
                        self.with_mark[e.key] += bool(now)
                        self.set_before[e.key].update({t for t, _ in now})
                if now is not None:
                    now = (now - e.removed) | {f for f in e.added if f[0] in marks}
        logins.sort(key=lambda x: x[:2])
        for (uid, at, had, asked), (uid2, at2, has, _) in zip(logins, logins[1:]):
            if uid and uid == uid2 and at2 > at:
                still = {t for t, _ in had if {f for f in had if f[0] == t} <= has}
                for key in asked:
                    self.kept[key] |= still


def report(rows, found, by_module, number, out=print, names=False):
    """Print the evidence; the exit code. `by_module`: `replies.marks`'; `number`: {mark name: its type}."""
    keys, dot, problems = [r.key for r in rows if r.kind == "read-only"], ".".join, []
    name = {n: m for m, n in number.items()}
    for k in keys:
        if found.changed[k]:
            what = ", ".join(f"{f} {n}" for f, n in found.changed[k].items())
            gone = ", ".join(name.get(t, str(t)) for t in found.removed[k])
            problems.append(f"{dot(k)}: a reply changes the account: {what}" + (f"; marks removed: {gone}" if gone else ""))
        if k in replies.SEEN and not found.answers[k]:
            problems.append(f"{dot(k)}: listed as seen, and no stored session here holds a reply")
        elif k in replies.SEEN - replies.TOO_FEW and found.answers[k] < MIN_SET:
            problems.append(f"{dot(k)}: fewer than {MIN_SET} stored replies, and not in replies.TOO_FEW")
        for mark in replies.CLEARED.get(k, ((), ""))[0]:
            had = found.set_before[k][number[mark]]
            if had < MIN_SET or number[mark] not in found.kept[k]:
                problems.append(f"{dot(k)}: {mark} is not shown to be left alone (set before {had} replies, "
                                f"still there at a next login: {'yes' if number[mark] in found.kept[k] else 'no'})")
    problems += [f"{dot(k)}: in replies.SEEN and not a read-only row" for k in sorted(replies.SEEN - set(keys))]
    if by_module.get(""):
        problems.append("marks of no module: " + ", ".join(by_module[""]))
    for p in problems:
        out(p)
    for module, session in found.damaged:
        out(f"left out: a message of {module or 'an unknown module'} in session {session} does not parse")
    new = sorted(k for k in keys if found.answers[k] and k not in replies.SEEN)
    if new:
        out("answered, and not listed yet: " + ", ".join(map(dot, new)))
    enough = sorted(k for k in keys if k in replies.TOO_FEW and found.answers[k] >= MIN_SET)
    if enough:
        out("can leave replies.TOO_FEW: " + ", ".join(map(dot, enough)))
    groups = {k: replies.group(k, by_module) for k in keys}
    for g in (replies.CLEAN, replies.FEW, replies.MARK):
        out(f"{g} (replies / of them with a mark set before): "
            + ", ".join(f"{dot(k)} {found.answers[k]}/{found.with_mark[k]}" for k in sorted(keys) if groups[k] == g))
    if names:
        out(f"{replies.NO_REPLY}: " + ", ".join(dot(k) for k in sorted(keys) if groups[k] == replies.NO_REPLY))
        for k in sorted(replies.CLEARED):
            out(f"{dot(k)}: " + ", ".join(f"{m} set before {found.set_before[k][number[m]]} replies" for m in replies.CLEARED[k][0]))
    n = Counter(groups.values())
    out(f"replies to read-only rows: {sum(found.answers[k] for k in keys)}, of {sum(bool(found.answers[k]) for k in keys)} rows; "
        f"rows with a state override {sum(bool(found.changed[k]) for k in keys)}")
    out(f"read-only {len(keys)}: {replies.CLEAN} {n[replies.CLEAN]}, {replies.FEW} {n[replies.FEW]}, {replies.MARK} {n[replies.MARK]}, "
        f"{replies.NO_REPLY} {n[replies.NO_REPLY]}; problems {len(problems)}")
    return 1 if problems else 0
