"""Every message the client can send or receive, as rows for docs/protocol/messages.md (PROTO-4).

Why: the game has no message-ID header (LD-4, docs/protocol/transport.md). A request is `cs.Up`, whose `req` oneof
has one field per module (an `<module>.Up_Union`), whose `body` oneof has one field per action; a response is
`cs.Dn` with `reply` / `Dn_Union` the same way; a push is `push.Push`, whose `body` oneof has one field per push.
So the full list of message IDs is those three oneofs, read from the schemas recovered in WORK/protos (LD-3).
READ IN CODE (schemas `cs/cs.proto`, `cs/push/push.proto`, iOS 1.8.21).

    python -m tools.catalog [WORK/protos] > rows.md     # rows, then a count summary on stderr
    python -m tools.catalog WORK/protos-hotupdate-1463096 --base WORK/protos --note "hot update 1463096 only"
                                                        # only the rows the base schemas lack (PROTO-7)

Rows hold names, IDs and directions only, which docs/data-policy.md allows in the catalog. Each row's status is
SCHEMA: the ID maps to a schema message; nothing here is seen on the wire.

A push whose body field is a module's own message with a `body` oneof (`guild.Push`) also gets one row per field of
that inner oneof, `push/<n>/<m>` (PROTO-6): the outer number picks the module, the inner one the action, the same
two-level shape as requests. The outer row stays, since some of those messages carry fields outside the oneof.
`card_game.Dn_CardGame` (`push/49`) has a oneof named `ext`, which is not a list of actions, and is not expanded.
"""
import argparse
import sys
from pathlib import Path

from gamelab import descriptor
from gamelab.paths import work_dir


def load(protos_dir):
    """{full message name: (Message, schema file name)} over every .pb file (one FileDescriptorProto each)."""
    out = {}
    for pb in sorted(Path(protos_dir).glob("*.pb")):
        f = descriptor.parse_file(pb.read_bytes())
        for full, m in f.all_messages():
            out[full] = (m, f.name)
    return out


def oneof_fields(msg, oneof):
    i = msg.oneofs.index(oneof)
    return [f for f in msg.fields if f.oneof_index == i]


def _type(f):
    return f.type_name.lstrip(".") if f.type_name else descriptor.TYPES[f.type]


def rows(msgs):
    """[(module no, action no, dir, action name, payload type, module, schema file of the union)].

    dir is 'C→S', 'S→C' or 'push'. The action's field name names the message: payloads are often shared types
    (`msg.Empty`, `uint32`)."""
    out = []
    for envelope, oneof, d in (("cs.Up", "req", "C→S"), ("cs.Dn", "reply", "S→C")):
        for mod in oneof_fields(msgs[envelope][0], oneof):
            union, file = msgs[_type(mod)]
            pkg = _type(mod).rsplit(".", 1)[0]
            for act in oneof_fields(union, "body"):
                out.append((mod.number, act.number, d, f"{pkg}.{act.name}", _type(act), pkg, file))
    push, file = msgs["push.Push"]
    for f in oneof_fields(push, "body"):
        pkg = _type(f).split(".")[0] if f.type_name else "push"
        out.append(("push", f.number, "push", f"push.{f.name}", _type(f), pkg, file))
        inner = msgs.get(_type(f)) if f.type_name else None
        if inner and "body" in inner[0].oneofs:
            for act in oneof_fields(inner[0], "body"):
                out.append(("push", f"{f.number}/{act.number}", "push", f"{pkg}.{act.name}", _type(act), pkg,
                            inner[1]))
    return sorted(out, key=_order)


def _order(r):
    if r[0] == "push":
        outer, _, inner = str(r[1]).partition("/")
        return (1, 0, int(outer), int(inner or 0), False)
    return (0, r[0], r[1], 0, r[2] != "C→S")


def _pairs(rs):
    """{(module no, action name, dir): action no}. A response is paired with its request by action name: the numbers
    usually match, but not always (iOS 1.8.21: `therapy`, `guild_vault`)."""
    return {(r[0], r[3], r[2]): r[1] for r in rs if r[2] != "push"}


def render(rs, note=None):
    by_name = _pairs(rs)
    lines = []
    for mod, act, d, name, typ, pkg, file in rs:
        other = by_name.get((mod, name, {"C→S": "S→C", "S→C": "C→S"}.get(d)))
        pair = f"`{mod}/{other}`" if other is not None else "none"
        extra = f" ({note})" if note else ""
        lines.append(f"| `{mod}/{act}` | `{name}` (`{typ}`) | {d} | {pair} | {pkg} | SCHEMA | `{file}`{extra} |")
    return lines


def summary(rs):
    by_name = _pairs(rs)
    up = {(m, n): a for (m, n, d), a in by_name.items() if d == "C→S"}
    dn = {(m, n): a for (m, n, d), a in by_name.items() if d == "S→C"}
    paired = up.keys() & dn.keys()
    inner = [r for r in rs if r[2] == "push" and not isinstance(r[1], int)]
    moved = sorted(f"{n} {m}/{up[m, n]}→{m}/{dn[m, n]}" for m, n in paired if up[m, n] != dn[m, n])
    return (f"{len(rs)} rows: {len(up)} requests in {len({k[0] for k in up})} modules, {len(dn)} responses in "
            f"{len({k[0] for k in dn})} modules, {sum(r[2] == 'push' and isinstance(r[1], int) for r in rs)} "
            f"pushes, {len(inner)} inner push actions in {len({str(r[1]).split('/')[0] for r in inner})} module "
            f"push messages. {len(paired)} of "
            f"{len(up)} requests have a response with the same action name, {len(paired) - len(moved)} of them at "
            f"the same numbers; different numbers: {', '.join(moved) or 'none'}. Requests without a response: "
            f"{len(up.keys() - dn.keys())}; responses without a request: {len(dn.keys() - up.keys())}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("protos", nargs="?", help="folder of .pb files (default WORK/protos)")
    ap.add_argument("--base", help="another schema folder: print only the rows it does not have")
    ap.add_argument("--note", help="appended to each row's evidence, e.g. the build the rows come from")
    a = ap.parse_args(argv)
    rs = rows(load(a.protos or work_dir("protos")))
    print(summary(rs), file=sys.stderr)
    lines = render(rs, a.note)  # all rows give the pair context, even when only some are printed
    if a.base:
        known = {(r[0], r[1], r[2]) for r in rows(load(a.base))}
        lines = [line for r, line in zip(rs, lines) if (r[0], r[1], r[2]) not in known]
        print(f"{len(lines)} rows not in {a.base}", file=sys.stderr)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
