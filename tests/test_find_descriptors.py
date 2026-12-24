import base64
import random
import unittest

from gamelab import descriptor
from gamelab.wire import f_bytes, f_str, f_varint
from tests.protobuf_samples import battle_proto
from tools.find_descriptors import read_framed_sets, scan_base64, scan_binary, scan_bytes


def junk(n, seed):
    r = random.Random(seed)
    return bytes(r.randrange(256) for _ in range(n))


class FindDescriptors(unittest.TestCase):
    def test_raw_descriptor_inside_junk(self):
        raw = battle_proto()
        hits = scan_binary(junk(5000, 1) + raw + junk(5000, 2))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][2].name, "battle.proto")
        # it may extend over junk that happens to parse, but never stops short of the real end
        self.assertTrue(hits[0][1].startswith(raw))

    def test_descriptor_set_like_lua_protobuf_pb(self):
        hits = scan_binary(f_bytes(1, battle_proto()))
        self.assertEqual([h[2].name for h in hits], ["battle.proto"])

    def test_base64_in_a_string_literal_pool(self):
        # IL2CPP stores literals back to back; the descriptor's base64 sits between other literals.
        pool = b"Assets/Scripts/Net.csUnityEngine.Debug" + base64.b64encode(battle_proto()) + b"OnClickhello"
        hits = scan_base64(pool)
        self.assertEqual([h[2].name for h in hits], ["battle.proto"])

    def test_a_decoy_length_byte_before_the_descriptor(self):
        # 0x0A then a length that also ends at the ".proto" name, over bytes that are not UTF-8 (as the u32 record
        # lengths in igame.pbe happen to be): the scanner must go on to the real start, not give up
        desc = battle_proto()
        name_len = desc[1]
        data = b"\x0a" + bytes([name_len + 3]) + b"\xff" + desc
        hits = scan_binary(data)
        self.assertEqual([(off, f.name) for off, _, f in hits], [(3, "battle.proto")])
        self.assertEqual(hits[0][1], desc)

    def test_extension_only_options_file(self):
        # a custom-options file (like gogo.proto or the game's optx.proto) defines only extensions
        ext = (f_str(1, "moduleCheck") + f_str(2, ".google.protobuf.OneofOptions") + f_varint(3, 50001)
               + f_varint(4, 1) + f_varint(5, 9))
        desc = (f_str(1, "opts.proto") + f_str(2, "opts") + f_str(3, "google/protobuf/descriptor.proto")
                + f_bytes(7, ext) + f_str(12, "proto3"))
        hits = scan_binary(b"\x00junk" + desc + b"\x00")
        self.assertEqual([f.name for _, _, f in hits], ["opts.proto"])
        text = descriptor.render(hits[0][2])
        self.assertIn("extend .google.protobuf.OneofOptions {\n  string moduleCheck = 50001;\n}", text)

    def test_length_prefixed_descriptor_sets_are_read_exactly(self):
        # the game's igame.pbe: (u32le length, FileDescriptorSet) records. Tune the second record so its length
        # starts with 0x4a, which reads as descriptor field 9: a scan would run the first descriptor on into it
        first = battle_proto()
        pad = 0
        while True:
            second = f_str(1, "b.proto") + f_str(3, "x" * pad) + f_bytes(5, f_str(1, "E") + f_bytes(2, f_str(1, "A") + f_varint(2, 0)))
            rec2 = f_bytes(1, second)
            if len(rec2) % 256 == 0x4A:
                break
            pad += 1
        rec1 = f_bytes(1, first)
        stream = len(rec1).to_bytes(4, "little") + rec1 + len(rec2).to_bytes(4, "little") + rec2
        self.assertEqual([raw for _, raw, _ in scan_bytes(stream)], [first, second])
        self.assertNotEqual([raw for _, raw, _ in scan_binary(stream)][:1], [first])  # the scan overshoots here
        self.assertIsNone(read_framed_sets(stream + b"\x00"))  # not exactly framed: falls back to scanning

    def test_nothing_in_plain_junk(self):
        self.assertEqual(scan_bytes(junk(20000, 3) + b"see config.proto here"), [])


if __name__ == "__main__":
    unittest.main()
