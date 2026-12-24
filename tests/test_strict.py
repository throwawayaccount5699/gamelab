"""gamelab.strict on hand-built schemas (one proto3 file, one proto2 file); bytes written with gamelab.wire.
No game schema or data. Each case names what it pins."""
import unittest
from unittest import mock

from google.protobuf.internal import api_implementation

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from gamelab import strict
from gamelab.wire import encode_varint, f_bytes, f_fixed32, f_fixed64, f_str, f_varint, key

F = descriptor_pb2.FieldDescriptorProto
OPT, REP = F.LABEL_OPTIONAL, F.LABEL_REPEATED


def fld(msg, name, num, typ, label=OPT, type_name=None, oneof=None):
    f = msg.field.add(name=name, number=num, type=typ, label=label)
    if type_name:
        f.type_name = type_name
    if oneof is not None:
        f.oneof_index = oneof
    return f


def map_field(msg, name, num, vtype, vtype_name=None):
    entry = msg.nested_type.add(name=name.capitalize() + "Entry")
    entry.options.map_entry = True
    fld(entry, "key", 1, F.TYPE_STRING)
    fld(entry, "value", 2, vtype, type_name=vtype_name)
    fld(msg, name, num, F.TYPE_MESSAGE, REP, type_name="." + msg_scope(msg) + "." + entry.name)


_scope = {}


def msg_scope(msg):
    return _scope[id(msg)]


def build3():
    fd = descriptor_pb2.FileDescriptorProto(name="t3.proto", package="t3", syntax="proto3")
    e = fd.enum_type.add(name="E")
    e.value.add(name="Z", number=0)
    e.value.add(name="A", number=1)
    sel = fd.enum_type.add(name="Sel")
    sel.value.add(name="S0", number=0)
    sel.value.add(name="SA", number=1)
    sel.value.add(name="SB", number=2)
    leaf = fd.message_type.add(name="Leaf")
    fld(leaf, "a", 1, F.TYPE_INT32)
    mid = fd.message_type.add(name="Mid")
    mid.oneof_decl.add(name="body")
    fld(mid, "ml", 1, F.TYPE_MESSAGE, type_name=".t3.Leaf", oneof=0)
    fld(mid, "mn", 2, F.TYPE_INT32, oneof=0)
    outer = fd.message_type.add(name="Outer")
    _scope[id(outer)] = "t3.Outer"
    map_field(outer, "m", 1, F.TYPE_MESSAGE, ".t3.Mid")
    m = fd.message_type.add(name="Msg")
    _scope[id(m)] = "t3.Msg"
    m.oneof_decl.add(name="body")
    fld(m, "i", 1, F.TYPE_INT32)
    fld(m, "s", 2, F.TYPE_STRING)
    fld(m, "b", 3, F.TYPE_BYTES)
    fld(m, "leaf", 4, F.TYPE_MESSAGE, type_name=".t3.Leaf")
    fld(m, "leaves", 5, F.TYPE_MESSAGE, REP, ".t3.Leaf")
    map_field(m, "lmap", 6, F.TYPE_MESSAGE, ".t3.Leaf")
    fld(m, "ol", 7, F.TYPE_MESSAGE, type_name=".t3.Leaf", oneof=0)
    fld(m, "on", 8, F.TYPE_INT32, oneof=0)
    map_field(m, "smap", 9, F.TYPE_INT32)
    fld(m, "rep", 10, F.TYPE_INT32, REP)
    fld(m, "e", 11, F.TYPE_ENUM, type_name=".t3.E")
    fld(m, "res", 12, F.TYPE_ENUM, REP, ".t3.E")
    map_field(m, "emap", 13, F.TYPE_ENUM, ".t3.E")
    fld(m, "f32", 15, F.TYPE_FIXED32)
    fld(m, "f64", 16, F.TYPE_FIXED64)
    fld(m, "rb", 17, F.TYPE_BYTES, REP)
    fld(m, "outers", 18, F.TYPE_MESSAGE, REP, ".t3.Outer")
    fld(m, "d", 19, F.TYPE_DOUBLE)
    map_field(m, "bmap", 20, F.TYPE_BYTES)
    pay = fd.message_type.add(name="Pay")
    fld(pay, "deep", 1, F.TYPE_BYTES)
    fld(pay, "plain", 2, F.TYPE_BYTES)
    fld(pay, "mid", 3, F.TYPE_MESSAGE, type_name=".t3.Mid")
    box = fd.message_type.add(name="Box")
    _scope[id(box)] = "t3.Box"
    fld(box, "sel", 1, F.TYPE_ENUM, type_name=".t3.Sel")
    fld(box, "data", 2, F.TYPE_BYTES)
    fld(box, "n", 3, F.TYPE_INT32)
    fld(box, "items", 4, F.TYPE_BYTES, REP)
    map_field(box, "bm", 5, F.TYPE_BYTES)
    fld(box, "bits", 6, F.TYPE_BYTES)
    fld(box, "s", 7, F.TYPE_STRING)
    wrap = fd.message_type.add(name="Wrap")
    wrap.oneof_decl.add(name="o")
    fld(wrap, "boxes", 1, F.TYPE_MESSAGE, REP, ".t3.Box")
    fld(wrap, "one", 2, F.TYPE_MESSAGE, type_name=".t3.Box", oneof=0)
    return fd


def build2():
    fd = descriptor_pb2.FileDescriptorProto(name="t2.proto", package="t2")
    e = fd.enum_type.add(name="E2")
    e.value.add(name="A", number=1)
    e.value.add(name="B", number=2)
    m = fd.message_type.add(name="M2")
    fld(m, "e", 1, F.TYPE_ENUM, type_name=".t2.E2")
    fld(m, "res", 2, F.TYPE_ENUM, REP, ".t2.E2")
    fld(m, "x", 3, F.TYPE_INT32)
    m.extension_range.add(start=100, end=200)
    fd.extension.add(name="ext", number=100, type=F.TYPE_INT32, label=OPT, extendee=".t2.M2")
    return fd


POOL = descriptor_pool.DescriptorPool()
POOL.Add(build3())
POOL.Add(build2())
Msg = message_factory.GetMessageClass(POOL.FindMessageTypeByName("t3.Msg"))
Box = message_factory.GetMessageClass(POOL.FindMessageTypeByName("t3.Box"))
Wrap = message_factory.GetMessageClass(POOL.FindMessageTypeByName("t3.Wrap"))
M2 = message_factory.GetMessageClass(POOL.FindMessageTypeByName("t2.M2"))


def parse(cls, data):
    m = cls()
    m.ParseFromString(data)
    return m


def entry(k, *fields):
    return f_str(1, k) + b"".join(fields)


def group(num, inner=b""):
    return key(num, 3) + inner + key(num, 4)


NEEDS_UPB = unittest.skipUnless(api_implementation.Type() == "upb",
                                "the strict detector needs the upb protobuf backend (the python one misses map-entry extra fields)")


class Backend(unittest.TestCase):
    def test_require_upb_raises_on_the_python_backend(self):
        with mock.patch.object(api_implementation, "Type", return_value="python"):
            with self.assertRaisesRegex(RuntimeError, "upb"):
                strict.require_upb()


@NEEDS_UPB
class MustFlag(unittest.TestCase):
    def flagged(self, cls, data, expect):
        self.assertEqual(strict.unknown_sites(parse(cls, data)), expect)

    def test_unknown_varint(self):
        self.flagged(Msg, f_varint(99, 1), [("t3.Msg", (99,))])

    def test_unknown_length_delimited(self):
        self.flagged(Msg, f_bytes(99, b"x"), [("t3.Msg", (99,))])

    def test_unknown_fixed32(self):
        self.flagged(Msg, f_fixed32(99, 1), [("t3.Msg", (99,))])

    def test_unknown_fixed64(self):
        self.flagged(Msg, f_fixed64(99, 1), [("t3.Msg", (99,))])

    def test_nested_singular(self):
        self.flagged(Msg, f_bytes(4, f_varint(9, 1)), [("t3.Leaf", (9,))])

    def test_repeated_second_element(self):
        self.flagged(Msg, f_bytes(5, f_varint(1, 1)) + f_bytes(5, f_varint(1, 2) + f_varint(9, 1)),
                     [("t3.Leaf", (9,))])

    def test_map_message_value(self):
        self.flagged(Msg, f_bytes(6, entry("k", f_bytes(2, f_varint(9, 1)))), [("t3.Leaf", (9,))])

    def test_oneof_member(self):
        self.flagged(Msg, f_bytes(7, f_varint(9, 1)), [("t3.Leaf", (9,))])

    def test_map_entry_third_field_message_value(self):
        data = f_bytes(6, entry("k", f_bytes(2, f_varint(1, 1)), f_varint(3, 1)))
        self.assertEqual([n for n, _ in strict.unknown_sites(parse(Msg, data))], ["t3.Msg"])

    def test_map_entry_third_field_scalar_value(self):
        data = f_bytes(9, entry("k", f_varint(2, 1), f_varint(3, 1)))
        self.assertEqual([n for n, _ in strict.unknown_sites(parse(Msg, data))], ["t3.Msg"])

    def test_map_entry_site_is_parent(self):
        for data in (f_bytes(6, entry("k", f_bytes(2, f_varint(1, 1)), f_varint(3, 1))),
                     f_bytes(9, entry("k", f_varint(2, 1), f_varint(3, 1)))):
            self.assertEqual([n for n, _ in strict.unknown_sites(parse(Msg, data))], ["t3.Msg"])

    def test_int32_sent_length_delimited(self):
        self.flagged(Msg, f_bytes(1, b"\x01"), [("t3.Msg", (1,))])

    def test_message_sent_as_varint(self):
        self.flagged(Msg, f_varint(4, 1), [("t3.Msg", (4,))])

    def test_string_sent_as_varint(self):
        self.flagged(Msg, f_varint(2, 1), [("t3.Msg", (2,))])

    def test_group_on_unknown_number(self):
        self.flagged(Msg, group(99, f_varint(1, 1)), [("t3.Msg", (99,))])

    def test_group_on_known_number(self):
        self.flagged(Msg, group(4, f_varint(1, 1)), [("t3.Msg", (4,))])

    def test_proto2_closed_enum_singular(self):
        self.flagged(M2, f_varint(1, 7), [("t2.M2", (1,))])

    def test_proto2_closed_enum_repeated(self):
        self.flagged(M2, f_varint(2, 1) + f_varint(2, 7), [("t2.M2", (2,))])

    def test_proto2_undeclared_in_extension_range(self):
        self.flagged(M2, f_varint(150, 1), [("t2.M2", (150,))])

    def test_three_levels_reported_once_innermost(self):
        mid = f_bytes(1, f_varint(9, 1))                         # Mid body.ml = Leaf with unknown 9
        outer = f_bytes(1, entry("k", f_bytes(2, mid)))          # Outer.m["k"] = Mid
        self.flagged(Msg, f_bytes(18, outer), [("t3.Leaf", (9,))])


@NEEDS_UPB
class MustNotFlag(unittest.TestCase):
    def clean(self, cls, data):
        m = parse(cls, data)
        self.assertEqual(strict.unknown_sites(m), [])
        return m

    def test_every_field_kind(self):
        data = (f_varint(1, 5) + f_str(2, "s") + f_bytes(3, b"b") + f_bytes(4, f_varint(1, 1))
                + f_bytes(5, f_varint(1, 1)) + f_bytes(6, entry("k", f_bytes(2, f_varint(1, 1))))
                + f_bytes(7, f_varint(1, 1)) + f_bytes(9, entry("k", f_varint(2, 1)))
                + f_varint(10, 1) + f_varint(11, 1) + f_varint(12, 1) + f_bytes(13, entry("k", f_varint(2, 1)))
                + f_fixed32(15, 1) + f_fixed64(16, 1) + f_bytes(17, b"r") + f_bytes(18, b"")
                + f_bytes(20, entry("k", f_bytes(2, b"v"))))
        self.clean(Msg, data)

    def test_repeated_unpacked_and_packed(self):
        m = self.clean(Msg, f_varint(10, 1) + f_varint(10, 2))
        self.assertEqual(list(m.rep), [1, 2])
        m = self.clean(Msg, f_bytes(10, b"\x03\x04"))
        self.assertEqual(list(m.rep), [3, 4])

    def test_declared_extension(self):
        m = self.clean(M2, f_varint(100, 5))
        self.assertEqual(len(m.ListFields()), 1)

    def test_negative_int32_ten_byte_varint(self):
        data = key(1, 0) + encode_varint((1 << 64) - 1)
        self.assertEqual(len(encode_varint((1 << 64) - 1)), 10)
        self.assertEqual(self.clean(Msg, data).i, -1)

    def test_singular_scalar_twice(self):
        self.assertEqual(self.clean(Msg, f_varint(1, 1) + f_varint(1, 2)).i, 2)

    def test_singular_message_twice(self):
        self.assertEqual(self.clean(Msg, f_bytes(4, f_varint(1, 1)) + f_bytes(4, f_varint(1, 2))).leaf.a, 2)

    def test_empty_message(self):
        self.clean(Msg, b"")
        self.assertEqual(strict.open_enum_sites(Msg()), [])
        self.assertEqual(strict.opaque_bytes(Msg()), 0)


@NEEDS_UPB
class OpenEnum(unittest.TestCase):
    def test_outside_singular_repeated_packed_map(self):
        data = (f_varint(11, 5) + f_bytes(12, b"\x01\x06\x00") + f_bytes(13, entry("k", f_varint(2, 9))))
        m = parse(Msg, data)
        self.assertEqual(strict.unknown_sites(m), [])
        self.assertEqual(sorted(strict.open_enum_sites(m)),
                         [("t3.Msg", "e", "t3.E"), ("t3.Msg", "emap", "t3.E"), ("t3.Msg", "res", "t3.E")])

    def test_inside_is_not_reported(self):
        m = parse(Msg, f_varint(11, 1) + f_bytes(12, b"\x00\x01") + f_bytes(13, entry("k", f_varint(2, 1))))
        self.assertEqual(strict.open_enum_sites(m), [])


@NEEDS_UPB
class Opaque(unittest.TestCase):
    def test_counts_singular_and_repeated(self):
        m = parse(Msg, f_bytes(3, b"a") + f_bytes(17, b"b") + f_bytes(17, b"c"))
        self.assertEqual(strict.opaque_bytes(m), 3)

    def test_ignores_strings(self):
        self.assertEqual(strict.opaque_bytes(parse(Msg, f_str(2, "x"))), 0)


def cls(name):
    d = POOL.FindMessageTypeByName(name) if name.startswith("t3.") else None
    return message_factory.GetMessageClass(d) if d else None


def verdicts(m, rules):
    return [(a, b) for a, b, _ in strict.bytes_sites(m, rules, cls)]


LEAF_OK = f_varint(1, 5)
LEAF_BAD = f_varint(1, 5) + f_varint(9, 1)
MSG = {("t3.Box", "data"): ("message", "t3.Leaf")}


@NEEDS_UPB
class BytesSites(unittest.TestCase):
    def test_1_clean(self):
        self.assertEqual(strict.bytes_sites(parse(Box, f_bytes(2, LEAF_OK)), MSG, cls),
                         [("t3.Box.data", "clean", [])])

    def test_2_unknown(self):
        r = strict.bytes_sites(parse(Box, f_bytes(2, LEAF_BAD)), MSG, cls)
        self.assertEqual(r, [("t3.Box.data", "unknown", [("t3.Leaf", (9,))])])

    def test_3_two_levels_down(self):
        rules = {("t3.Box", "data"): ("message", "t3.Pay")}
        inner = f_bytes(3, f_bytes(1, LEAF_BAD))
        r = strict.bytes_sites(parse(Box, f_bytes(2, inner)), rules, cls)
        self.assertEqual(r, [("t3.Box.data", "unknown", [("t3.Leaf", (9,))])])

    def test_4_truncated(self):
        rules = {("t3.Box", "data"): ("message", "t3.Pay")}
        self.assertEqual(verdicts(parse(Box, f_bytes(2, b"\x12\x05ab")), rules),
                         [("t3.Box.data", "parse")])

    def test_5_message_by(self):
        rules = {("t3.Box", "data"): ("message_by", "sel", {"SA": "t3.Leaf", "SB": "t3.Pay"})}
        a = parse(Box, f_varint(1, 1) + f_bytes(2, LEAF_OK))
        b = parse(Box, f_varint(1, 2) + f_bytes(2, LEAF_OK))
        self.assertEqual(verdicts(a, rules), [("t3.Box.data", "clean")])
        self.assertEqual(verdicts(b, rules), [("t3.Box.data", "unknown")])

    def test_6_type(self):
        rules = {("t3.Box", "data"): ("message_by", "sel", {"SA": "t3.Leaf"})}
        for sel in (b"", f_varint(1, 7), f_varint(1, 2)):
            self.assertEqual(verdicts(parse(Box, sel + f_bytes(2, LEAF_OK)), rules), [("t3.Box.data", "type")])

    def test_7_no_class(self):
        rules = {("t3.Box", "data"): ("message", "nope.X")}
        self.assertEqual(verdicts(parse(Box, f_bytes(2, LEAF_OK)), rules), [("t3.Box.data", "no class")])

    def test_8_bits(self):
        rules = {("t3.Box", "bits"): ("bits", "n")}
        v = lambda n, b: verdicts(parse(Box, (f_varint(3, n) if n else b"") + f_bytes(6, b)), rules)
        self.assertEqual(v(3, b"\x07"), [("t3.Box.bits", "clean")])
        self.assertEqual(v(4, b"\x07"), [("t3.Box.bits", "count")])
        self.assertEqual(v(2, b"\x07"), [("t3.Box.bits", "count")])
        self.assertEqual(v(0, b"\x00\x00"), [("t3.Box.bits", "clean")])
        self.assertEqual(v(16, b"\xff\xff"), [("t3.Box.bits", "clean")])

    def test_9_no_rule(self):
        self.assertEqual(verdicts(parse(Box, f_bytes(2, b"x")), {}), [("t3.Box.data", "no rule")])

    def test_10_empty_rules_match_opaque(self):
        m = parse(Msg, f_bytes(3, b"a") + f_bytes(17, b"b") + f_bytes(17, b"c") + f_bytes(20, entry("k", f_bytes(2, b"d"))))
        r = strict.bytes_sites(m, {}, cls)
        self.assertEqual(len(r), strict.opaque_bytes(m))
        self.assertEqual(len(r), 4)
        self.assertTrue(all(v == "no rule" for _, v, _ in r))

    def test_11_repeated(self):
        rules = {("t3.Box", "items"): ("message", "t3.Leaf")}
        m = parse(Box, f_bytes(4, LEAF_OK) + f_bytes(4, LEAF_BAD))
        self.assertEqual(verdicts(m, rules), [("t3.Box.items", "clean"), ("t3.Box.items", "unknown")])

    def test_12_map(self):
        rules = {("t3.Box", "bm"): ("message_by", "sel", {"SA": "t3.Leaf"})}
        m = parse(Box, f_varint(1, 1) + f_bytes(5, entry("k", f_bytes(2, LEAF_BAD))))
        r = strict.bytes_sites(m, rules, cls)
        self.assertEqual(r, [("t3.Box.bm", "unknown", [("t3.Leaf", (9,))])])

    def test_13_nested(self):
        rules = {("t3.Box", "data"): ("message", "t3.Pay"), ("t3.Pay", "deep"): ("message", "t3.Leaf")}
        m = parse(Box, f_bytes(2, f_bytes(1, LEAF_OK)))
        self.assertEqual(verdicts(m, rules), [("t3.Box.data", "clean"), ("t3.Pay.deep", "clean")])
        m = parse(Box, f_bytes(2, f_bytes(2, b"x")))
        self.assertEqual(verdicts(m, rules), [("t3.Box.data", "clean"), ("t3.Pay.plain", "no rule")])

    def test_clean_outer_holds_failing_nested_value(self):
        rules = {("t3.Box", "data"): ("message", "t3.Pay"), ("t3.Pay", "deep"): ("message", "t3.Leaf")}
        m = parse(Box, f_bytes(2, f_bytes(1, LEAF_BAD)))
        r = strict.bytes_sites(m, rules, cls)
        self.assertEqual([(a, b) for a, b, _ in r], [("t3.Box.data", "clean"), ("t3.Pay.deep", "unknown")])

    @staticmethod
    def chain(n):
        data = f_varint(3, 1)
        for _ in range(n):
            data = f_bytes(2, data)
        return data

    def test_chain_at_the_cap_is_clean(self):
        rules = {("t3.Box", "data"): ("message", "t3.Box")}
        r = verdicts(parse(Box, self.chain(strict.MAX_DEPTH)), rules)
        self.assertEqual(r, [("t3.Box.data", "clean")] * strict.MAX_DEPTH)

    def test_chain_beyond_the_cap_gives_one_depth_verdict(self):
        rules = {("t3.Box", "data"): ("message", "t3.Box")}
        for n in (strict.MAX_DEPTH + 1, 800):
            r = verdicts(parse(Box, self.chain(n)), rules)
            self.assertEqual(r, [("t3.Box.data", "clean")] * strict.MAX_DEPTH + [("t3.Box.data", "depth")])

    def test_bits_absent_with_count_is_count(self):
        rules = {("t3.Box", "bits"): ("bits", "n")}
        self.assertEqual(verdicts(parse(Box, f_varint(3, 3)), rules), [("t3.Box.bits", "count")])
        self.assertEqual(verdicts(parse(Box, f_str(7, "x")), rules), [])
        self.assertEqual(verdicts(parse(Box, f_bytes(6, b"")), rules), [])

    def test_14_deep(self):
        box = f_bytes(2, b"x")
        m = parse(Wrap, f_bytes(1, box) + f_bytes(2, box))
        self.assertEqual(verdicts(m, {}), [("t3.Box.data", "no rule")] * 2)

    def test_15_strings_and_empty(self):
        self.assertEqual(strict.bytes_sites(parse(Box, f_str(7, "x") + f_bytes(2, b"")), {}, cls), [])

    def test_16_bad_rules(self):
        m = parse(Box, f_bytes(2, LEAF_OK))
        for rule in (("bogus", "sel"), ("bits", "missing"), ("message_by", "n", {})):
            with self.assertRaises(ValueError):
                strict.bytes_sites(m, {("t3.Box", "data"): rule}, cls)

    def test_17_outer_unknown_fields(self):
        m = parse(Box, f_bytes(2, LEAF_OK) + f_varint(99, 1))
        self.assertEqual(verdicts(m, MSG), [("t3.Box.data", "clean")])


if __name__ == "__main__":
    unittest.main()
