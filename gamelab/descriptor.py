"""Parse a serialized FileDescriptorProto and render it back as .proto text.

protoc-generated code embeds each .proto file's FileDescriptorProto: C# (Google.Protobuf) as a base64 string in
the `Descriptor` static constructor, which IL2CPP keeps as string literals in global-metadata.dat; lua-protobuf
loads a binary FileDescriptorSet (.pb); other runtimes keep the raw bytes. tools/find_descriptors.py finds them,
this module turns them into readable schemas. Field numbers follow google/protobuf/descriptor.proto. Standard
library only, so it runs before anything is installed.
"""
from dataclasses import dataclass, field

from .wire import VARINT, parse, to_signed32

TYPES = {
    1: "double", 2: "float", 3: "int64", 4: "uint64", 5: "int32", 6: "fixed64", 7: "fixed32", 8: "bool",
    9: "string", 10: "group", 11: "message", 12: "bytes", 13: "uint32", 14: "enum", 15: "sfixed32",
    16: "sfixed64", 17: "sint32", 18: "sint64",
}
LABELS = {1: "optional", 2: "required", 3: "repeated"}

# FileDescriptorProto field number -> allowed wire types (used to find where an embedded descriptor ends).
FILE_FIELDS = {1: {2}, 2: {2}, 3: {2}, 4: {2}, 5: {2}, 6: {2}, 7: {2}, 8: {2}, 9: {2}, 10: {0, 2}, 11: {0, 2},
               12: {2}, 14: {0}}


@dataclass
class Field:
    name: str = ""
    number: int = 0
    label: int = 1
    type: int = 0
    type_name: str = ""
    default: str = None
    oneof_index: int = None
    proto3_optional: bool = False
    extendee: str = ""  # set on an extension: the message it extends


@dataclass
class Enum:
    name: str = ""
    values: list = field(default_factory=list)  # (name, number)


@dataclass
class Message:
    name: str = ""
    fields: list = field(default_factory=list)
    nested: list = field(default_factory=list)
    enums: list = field(default_factory=list)
    oneofs: list = field(default_factory=list)
    map_entry: bool = False


@dataclass
class Method:
    name: str = ""
    input_type: str = ""
    output_type: str = ""


@dataclass
class Service:
    name: str = ""
    methods: list = field(default_factory=list)


@dataclass
class File:
    name: str = ""
    package: str = ""
    syntax: str = ""
    dependencies: list = field(default_factory=list)
    messages: list = field(default_factory=list)
    enums: list = field(default_factory=list)
    services: list = field(default_factory=list)
    extensions: list = field(default_factory=list)  # top-level `extend` fields (custom options)

    def plausible(self):
        # a file of custom options defines only extensions (gogo.proto, the game's optx.proto)
        return self.name.endswith(".proto") and bool(self.messages or self.enums or self.services or self.extensions)

    def all_messages(self):
        """(full name, Message) for every message, nested ones included."""
        def walk(prefix, msgs):
            for m in msgs:
                full = f"{prefix}.{m.name}" if prefix else m.name
                yield full, m
                yield from walk(full, m.nested)
        yield from walk(self.package, self.messages)


def _s(v):
    return v.decode("utf-8")


def parse_field(b):
    f = Field()
    for num, wt, v in parse(b):
        if num == 1:
            f.name = _s(v)
        elif num == 2:
            f.extendee = _s(v)
        elif num == 3:
            f.number = v
        elif num == 4:
            f.label = v
        elif num == 5:
            f.type = v
        elif num == 6:
            f.type_name = _s(v)
        elif num == 7:
            f.default = _s(v)
        elif num == 9:
            f.oneof_index = v
        elif num == 17:
            f.proto3_optional = bool(v)
    return f


def parse_enum(b):
    e = Enum()
    for num, wt, v in parse(b):
        if num == 1:
            e.name = _s(v)
        elif num == 2:
            name, number = "", 0
            for n2, w2, v2 in parse(v):
                if n2 == 1:
                    name = _s(v2)
                elif n2 == 2 and w2 == VARINT:
                    number = to_signed32(v2)
            e.values.append((name, number))
    return e


def parse_message(b):
    m = Message()
    for num, wt, v in parse(b):
        if num == 1:
            m.name = _s(v)
        elif num == 2:
            m.fields.append(parse_field(v))
        elif num == 3:
            m.nested.append(parse_message(v))
        elif num == 4:
            m.enums.append(parse_enum(v))
        elif num == 7:
            m.map_entry = any(n2 == 7 and v2 for n2, w2, v2 in parse(v))
        elif num == 8:
            m.oneofs.append(next((_s(v2) for n2, w2, v2 in parse(v) if n2 == 1), ""))
    return m


def parse_service(b):
    s = Service()
    for num, wt, v in parse(b):
        if num == 1:
            s.name = _s(v)
        elif num == 2:
            meth = Method()
            for n2, w2, v2 in parse(v):
                if n2 == 1:
                    meth.name = _s(v2)
                elif n2 == 2:
                    meth.input_type = _s(v2)
                elif n2 == 3:
                    meth.output_type = _s(v2)
            s.methods.append(meth)
    return s


def parse_file(b):
    f = File()
    for num, wt, v in parse(b):
        if num == 1:
            f.name = _s(v)
        elif num == 2:
            f.package = _s(v)
        elif num == 3:
            f.dependencies.append(_s(v))
        elif num == 4:
            f.messages.append(parse_message(v))
        elif num == 5:
            f.enums.append(parse_enum(v))
        elif num == 6:
            f.services.append(parse_service(v))
        elif num == 7:
            f.extensions.append(parse_field(v))
        elif num == 12:
            f.syntax = _s(v)
    return f


def parse_file_set(b):
    """A FileDescriptorSet (what `protoc -o` and lua-protobuf's .pb files hold): field 1 repeated."""
    return [parse_file(v) for num, wt, v in parse(b) if num == 1]


# Rendering

def _type_of(f, map_entries):
    if f.type in (11, 14) and f.type_name:
        return f.type_name
    return TYPES.get(f.type, f"/*type {f.type}*/bytes")


def _render_enum(e, ind):
    pad = "  " * ind
    lines = [f"{pad}enum {e.name} {{"]
    lines += [f"{pad}  {n} = {v};" for n, v in e.values]
    lines.append(f"{pad}}}")
    return lines


def _field_line(f, syntax, map_entries):
    short = f.type_name.rsplit(".", 1)[-1]
    if f.type == 11 and f.label == 3 and short in map_entries:
        entry = map_entries[short]
        k = next(x for x in entry.fields if x.number == 1)
        val = next(x for x in entry.fields if x.number == 2)
        return f"map<{_type_of(k, {})}, {_type_of(val, {})}> {f.name} = {f.number};"
    label = LABELS.get(f.label, "")
    if syntax == "proto3":
        label = "repeated" if f.label == 3 else ("optional" if f.proto3_optional else "")
    default = f" [default = {_default_text(f)}]" if f.default is not None else ""
    prefix = f"{label} " if label else ""
    return f"{prefix}{_type_of(f, map_entries)} {f.name} = {f.number}{default};"


def _default_text(f):
    """A default as .proto text. descriptor.proto keeps a bytes default C-escaped and a string default as is, and
    protoc reads either only in quotes; numbers, bools and enum names go bare."""
    if f.type == 12:
        return f'"{f.default}"'
    if f.type == 9:
        esc = {"\\": "\\\\", '"': '\\"', "\n": "\\n"}
        return '"' + "".join(esc.get(c) or (f"\\{ord(c):03o}" if ord(c) < 32 or ord(c) == 127 else c)
                             for c in f.default) + '"'
    return f.default


def _render_message(m, ind, syntax):
    pad = "  " * ind
    map_entries = {n.name: n for n in m.nested if n.map_entry}
    lines = [f"{pad}message {m.name} {{"]
    for e in m.enums:
        lines += _render_enum(e, ind + 1)
    for n in m.nested:
        if not n.map_entry:
            lines += _render_message(n, ind + 1, syntax)
    done_oneofs = set()
    for f in m.fields:
        real_oneof = f.oneof_index is not None and not f.proto3_optional
        if not real_oneof:
            lines.append(f"{pad}  {_field_line(f, syntax, map_entries)}")
        elif f.oneof_index not in done_oneofs:
            done_oneofs.add(f.oneof_index)
            name = m.oneofs[f.oneof_index] if f.oneof_index < len(m.oneofs) else f"oneof_{f.oneof_index}"
            lines.append(f"{pad}  oneof {name} {{")
            for g in m.fields:
                if g.oneof_index == f.oneof_index and not g.proto3_optional:
                    line = _field_line(g, "proto3", map_entries)  # oneof members take no label
                    lines.append(f"{pad}    {line}")
            lines.append(f"{pad}  }}")
    lines.append(f"{pad}}}")
    return lines


def render(f):
    """.proto text for a parsed File."""
    syntax = f.syntax or "proto2"
    lines = [f"// {f.name}: rebuilt from an embedded descriptor by gamelab.descriptor", f'syntax = "{syntax}";']
    if f.package:
        lines.append(f"package {f.package};")
    lines += [f'import "{d}";' for d in f.dependencies]
    for e in f.enums:
        lines.append("")
        lines += _render_enum(e, 0)
    for m in f.messages:
        lines.append("")
        lines += _render_message(m, 0, syntax)
    for s in f.services:
        lines.append("")
        lines.append(f"service {s.name} {{")
        lines += [f"  rpc {x.name}({x.input_type}) returns ({x.output_type});" for x in s.methods]
        lines.append("}")
    extendees = list(dict.fromkeys(x.extendee for x in f.extensions))  # first-seen order, no set: stable output
    for target in extendees:
        lines += ["", f"extend {target} {{"]
        lines += [f"  {_field_line(x, syntax, {})}" for x in f.extensions if x.extendee == target]
        lines.append("}")
    return "\n".join(lines) + "\n"
