"""Strict decode detector: where a parsed protobuf message holds something its schema does not name.

Why: PROTO-8 turns the catalog's status column into a measured fact. A frame "decodes with no unknown field"
when the protobuf runtime parses it and no message at any depth holds an entry in the runtime's unknown-field set.
The runtime is the parser; this module only walks the parsed tree, so there is no second wire parser to keep right.

Definition (docs: plan PROTO-8, "What decodes with no unknown field means", item 5):
- `unknown_sites(msg)`: one `(message full name, sorted field numbers)` per message holding unknown entries.
  The runtime puts these there: an unknown number of any wire type, a known number with the wrong wire type, a
  group, a proto2 closed-enum value outside its enum, an undeclared number inside an extension range, and a map
  entry with an extra field (reported on the parent message).
- `open_enum_sites(msg)`: one `(message full name, field name, enum full name)` per proto3 (open) enum value that
  is outside its enum. The runtime keeps these as plain numbers, so `unknown_sites` cannot see them; they are
  counted apart. Map values and packed repeated values are covered.
- `opaque_bytes(msg)`: the number of `bytes` values. Their content is not looked into. Kept for the tests and as a
  cross-check of `bytes_sites` (with no rules the two counts agree).
- `bytes_sites(msg, rules, cls)`: one `(site, verdict, sites)` per `bytes` value, in walk order, where `rules` says
  what a bytes field holds (`("message", inner)`, `("message_by", sibling_enum_field, {enum_value_name: inner})`,
  `("bits", sibling_count_field)`) and `cls(name)` gives the inner message class or None. Inner messages that parse
  are walked for their own bytes values under the same rules. Verdicts: no rule, no class, type, parse, unknown,
  count, depth, clean. Nesting of rule levels stops at MAX_DEPTH with verdict `depth`. A `bits` field that is empty
  while its sibling count is non-zero is a `count` verdict (an empty proto3 bytes value is not listed by the runtime).
- All four recurse through everything `ListFields()` returns: singular, repeated, map values that are messages,
  oneof members and extensions.

shortcut: out-of-enum numbers inside inner messages are not reported by `bytes_sites` (only unknown fields are), and
inner IDs add no rows.

Measured backend (MEASURED, 1 run): `google.protobuf.internal.api_implementation.Type()` is `upb`, protobuf
5.29.3 (the version `uv.lock` pins). The synthetic matrix in tests/test_strict.py passes on it. MEASURED (1 run): the python
backend misses an extra field inside a map entry (3 tests of tests/test_strict.py fail on it); upb flags them. On
the captures in hand both give the same counts. So the detector runs on upb only: `require_upb()` refuses the rest.
"""
from google.protobuf.internal import api_implementation
from google.protobuf.descriptor import FieldDescriptor as FD
from google.protobuf.message import DecodeError
from google.protobuf.unknown_fields import UnknownFieldSet


def require_upb():
    """Raise RuntimeError unless the protobuf backend is upb (the python backend misses map-entry extra fields)."""
    t = api_implementation.Type()
    if t != "upb":
        raise RuntimeError(f"the strict detector needs the upb protobuf backend, this one is {t!r}")


def _is_map(field):
    return field.type == FD.TYPE_MESSAGE and field.message_type.GetOptions().map_entry


def _values(field, value):
    """The values of one listed field: a list for repeated, map values for a map, else the value itself."""
    if _is_map(field):
        return list(value.values())
    if field.label == FD.LABEL_REPEATED:
        return list(value)
    return [value]


def _walk(msg):
    """Yield every message at every depth, msg first."""
    yield msg
    for field, value in msg.ListFields():
        if field.type != FD.TYPE_MESSAGE and field.type != FD.TYPE_GROUP:
            continue
        sub = field.message_type.fields_by_name["value"] if _is_map(field) else field
        if sub.type != FD.TYPE_MESSAGE and sub.type != FD.TYPE_GROUP:
            continue
        for v in _values(field, value):
            yield from _walk(v)


def unknown_sites(msg):
    out = []
    for m in _walk(msg):
        nums = sorted({u.field_number for u in UnknownFieldSet(m)})
        if nums:
            out.append((m.DESCRIPTOR.full_name, tuple(nums)))
    return out


def open_enum_sites(msg):
    out = []
    for m in _walk(msg):
        for field, value in m.ListFields():
            if _is_map(field):
                vf = field.message_type.fields_by_name["value"]
                if vf.type != FD.TYPE_ENUM:
                    continue
                enum, vals = vf.enum_type, list(value.values())
            elif field.type == FD.TYPE_ENUM:
                enum, vals = field.enum_type, _values(field, value)
            else:
                continue
            for v in vals:
                if v not in enum.values_by_number:
                    out.append((m.DESCRIPTOR.full_name, field.name, enum.full_name))
    return out


def opaque_bytes(msg):
    n = 0
    for m in _walk(msg):
        for field, value in m.ListFields():
            if _is_map(field):
                field = field.message_type.fields_by_name["value"]
                vals = list(value.values())
            else:
                vals = _values(field, value)
            if field.type == FD.TYPE_BYTES:
                n += len(vals)
    return n


MAX_DEPTH = 32   # nested rule levels followed by bytes_sites; the value at this depth gets verdict `depth`
_KINDS = {"message": 2, "message_by": 3, "bits": 2}


def bytes_sites(msg, rules, cls, _depth=0):
    out = []
    for m in _walk(msg):
        holder = m.DESCRIPTOR.full_name
        for field, value in m.ListFields():
            if _is_map(field):
                vf = field.message_type.fields_by_name["value"]
            else:
                vf = field
            if vf.type != FD.TYPE_BYTES:
                continue
            rule = rules.get((holder, field.name))
            if rule is not None:
                kind = rule[0]
                if _KINDS.get(kind) != len(rule):
                    raise ValueError(f"bad rule for {holder}.{field.name}: {rule!r}")
                sib = m.DESCRIPTOR.fields_by_name.get(rule[1]) if kind != "message" else None
                if kind != "message":
                    if sib is None:
                        raise ValueError(f"{holder}.{field.name}: no sibling field {rule[1]!r}")
                    if kind == "message_by" and sib.type != FD.TYPE_ENUM:
                        raise ValueError(f"{holder}.{field.name}: sibling {rule[1]!r} is not an enum")
            for v in _values(field, value):
                out.extend(_one_bytes(m, f"{holder}.{field.name}", sib if rule else None, rule, v, rules, cls, _depth))
        listed = {f.name for f, _ in m.ListFields()}
        for (h, fname), rule in rules.items():
            if h != holder or fname in listed or rule[0] != "bits":
                continue
            f = m.DESCRIPTOR.fields_by_name.get(fname)
            if f is None or f.type != FD.TYPE_BYTES or f.label == FD.LABEL_REPEATED:
                continue
            if m.DESCRIPTOR.fields_by_name.get(rule[1]) is None:
                raise ValueError(f"{holder}.{fname}: no sibling field {rule[1]!r}")
            if getattr(m, rule[1]):
                out.append((f"{holder}.{fname}", "count", []))
    return out


def _one_bytes(m, site, sib, rule, v, rules, cls, depth=0):
    if rule is None:
        return [(site, "no rule", [])]
    kind = rule[0]
    if kind == "bits":
        n = sum(bin(b).count("1") for b in v)
        return [(site, "clean" if n == getattr(m, rule[1]) else "count", [])]
    if kind == "message":
        name = rule[1]
    else:
        enum_name = sib.enum_type.values_by_number.get(getattr(m, rule[1]))
        name = rule[2].get(enum_name.name) if enum_name is not None else None
        if name is None:
            return [(site, "type", [])]
    c = cls(name)
    if c is None:
        return [(site, "no class", [])]
    if depth >= MAX_DEPTH:
        return [(site, "depth", [])]
    inner = c()
    try:
        inner.ParseFromString(v)
    except DecodeError:
        return [(site, "parse", [])]
    unk = unknown_sites(inner)
    res = [(site, "unknown" if unk else "clean", unk)]
    res.extend(bytes_sites(inner, rules, cls, depth + 1))
    return res
