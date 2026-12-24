import unittest

from gamelab import wire


class Wire(unittest.TestCase):
    def test_varint_round_trip(self):
        for n in (0, 1, 127, 128, 300, 2**32 - 1, 2**63):
            self.assertEqual(wire.read_varint(wire.encode_varint(n), 0)[0], n)

    def test_negative_int32_is_ten_bytes(self):
        b = wire.encode_varint(-1)
        self.assertEqual(len(b), 10)
        self.assertEqual(wire.to_signed64(wire.read_varint(b, 0)[0]), -1)

    def test_zigzag(self):
        for v in (0, -1, 1, -64, 63, -(2**31)):
            self.assertEqual(wire.zigzag_decode(wire.zigzag_encode(v)), v)

    def test_decode_raw_guesses_kinds(self):
        inner = wire.f_varint(1, 7) + wire.f_str(2, "hi")
        msg = wire.f_varint(1, 150) + wire.f_str(2, "player") + wire.f_bytes(3, inner) + wire.f_fixed32(4, 1)
        kinds = [(n, k) for n, k, _ in wire.decode_raw(msg)]
        self.assertEqual(kinds, [(1, "varint"), (2, "string"), (3, "message"), (4, "fixed32")])
        self.assertIn("150", wire.format_raw(wire.decode_raw(msg)))

    def test_truncated_is_an_error(self):
        with self.assertRaises(wire.WireError):
            wire.parse(wire.f_str(1, "abcdef")[:-2])

    def test_field_zero_is_an_error(self):
        with self.assertRaises(wire.WireError):
            wire.parse(b"\x00\x01")


if __name__ == "__main__":
    unittest.main()
