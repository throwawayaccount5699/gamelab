import unittest

from gamelab import descriptor
from tests.protobuf_samples import battle_proto

try:
    from google.protobuf import descriptor_pb2
except ImportError:  # optional cross-check
    descriptor_pb2 = None


class Descriptor(unittest.TestCase):
    def setUp(self):
        self.f = descriptor.parse_file(battle_proto())

    def test_structure(self):
        f = self.f
        self.assertEqual((f.name, f.package, f.syntax), ("battle.proto", "demo", "proto3"))
        self.assertTrue(f.plausible())
        self.assertEqual(f.enums[0].values, [("NONE", 0), ("FIRE", 1), ("BAD", -1)])
        self.assertEqual([n for n, _ in f.all_messages()],
                         ["demo.Unit", "demo.BattleResult", "demo.BattleResult.DamageEntry", "demo.BattleResult.Turn"])
        self.assertEqual(f.services[0].methods[0].output_type, ".demo.BattleResult")

    def test_render(self):
        text = descriptor.render(self.f)
        for line in ('syntax = "proto3";', "package demo;", "BAD = -1;", "int64 uid = 1;", "repeated string tags = 4;",
                     "optional string nick = 5;", "map<int64, int32> damage = 2;", "oneof outcome {",
                     "bool win = 3;", "repeated .demo.BattleResult.Turn turns = 5;",
                     "rpc Fight(.demo.Unit) returns (.demo.BattleResult);"):
            self.assertIn(line, text)
        self.assertNotIn("message DamageEntry", text)  # map entries are rendered as map<>
        self.assertNotIn("oneof _nick", text)  # synthetic oneof of a proto3 optional

    @unittest.skipIf(descriptor_pb2 is None, "google.protobuf not installed")
    def test_matches_the_official_parser(self):
        official = descriptor_pb2.FileDescriptorProto.FromString(battle_proto())
        self.assertEqual(official.name, self.f.name)
        ours = {name: m for name, m in self.f.all_messages()}
        for m in official.message_type:
            mine = ours[f"demo.{m.name}"]
            self.assertEqual([(x.name, x.number, x.type, x.label) for x in m.field],
                             [(x.name, x.number, x.type, x.label) for x in mine.fields])

    @unittest.skipIf(descriptor_pb2 is None, "google.protobuf not installed")
    def test_official_serializer_output_parses(self):
        fd = descriptor_pb2.FileDescriptorProto(name="x.proto", package="p", syntax="proto2")
        m = fd.message_type.add(name="M")
        m.field.add(name="a", number=1, type=5, label=2)
        m.field.add(name="b", number=2, type=9, label=1, default_value='say "hi"')
        m.field.add(name="c", number=3, type=5, label=1, default_value="-7")
        m.field.add(name="d", number=4, type=9, label=1, default_value="a\x00b\tc")
        f = descriptor.parse_file(fd.SerializeToString())
        text = descriptor.render(f)
        self.assertIn("required int32 a = 1;", text)
        self.assertIn('optional string b = 2 [default = "say \\"hi\\""];', text)  # protoc reads strings only quoted
        self.assertIn("optional int32 c = 3 [default = -7];", text)
        self.assertIn('optional string d = 4 [default = "a\\000b\\011c"];', text)  # control characters as octal

    def test_file_set(self):
        from gamelab.wire import f_bytes
        files = descriptor.parse_file_set(f_bytes(1, battle_proto()) * 2)
        self.assertEqual([x.name for x in files], ["battle.proto", "battle.proto"])


if __name__ == "__main__":
    unittest.main()
