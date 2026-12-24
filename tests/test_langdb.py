"""gamelab.langdb on hand-built tables (invented strings, no game data); XXH64 on the reference test vectors."""
import unittest

from gamelab.langdb import LangDbError, build, parse, text_key, translate, xxh64


class Hash(unittest.TestCase):
    def test_reference_vectors(self):
        # xxHash's published values for XXH64, seed 0 (short input, and one over 32 bytes for the 4-lane path)
        self.assertEqual(xxh64(b""), 0xEF46DB3751D8E999)
        self.assertEqual(xxh64(b"a"), 0xD24EC4F1A98C6E5B)
        self.assertEqual(xxh64(b"abc"), 0x44BC2CF5AD770999)
        self.assertEqual(xxh64(b"Nobody inspects the spammish repetition"), 0xFBCEA83C8A378BF1)

    def test_key_is_signed(self):
        for s in ("甲", "乙丙", "x" * 40):
            k = text_key(s)
            self.assertTrue(-(1 << 63) <= k < (1 << 63))
            self.assertEqual(k % (1 << 64), xxh64(s.encode("utf-8")))


class Table(unittest.TestCase):
    def test_round_trip_and_translate(self):
        rows = [(text_key("甲"), "Quuxa"), (text_key("乙"), ""), (12345, "context row")]
        table = parse(build(rows, slots=7))
        self.assertEqual(table, dict(rows))
        self.assertEqual(translate(table, "甲"), "Quuxa")
        self.assertIsNone(translate(table, "乙"))  # empty text: untranslated
        self.assertIsNone(translate(table, "丁"))
        self.assertIsNone(translate(table, ""))

    def test_rejects_bad_files(self):
        good = build([(1, "a")])
        with self.assertRaises(LangDbError):
            parse(b"\x01" + good[1:])  # header
        with self.assertRaises(LangDbError):
            parse(good[:-1])  # text runs past the end
        with self.assertRaises(LangDbError):
            parse(good[:20])  # rows missing
        import struct
        _, _, count, slots = struct.unpack_from("<4I", good, 0)
        row = 16 + slots * 16
        for off in (0, (1 << 64) - 1):  # into the header; past any file (was an uncaught OverflowError)
            bad = bytearray(good)
            struct.pack_into("<Q", bad, row + 8, off)
            with self.assertRaises(LangDbError):
                parse(bytes(bad))


if __name__ == "__main__":
    unittest.main()
