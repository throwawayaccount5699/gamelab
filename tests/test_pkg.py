import struct
import unittest
import zipfile

import lz4.block
from cryptography.hazmat.decrepit.ciphers.algorithms import Blowfish
from cryptography.hazmat.primitives.ciphers import Cipher, modes

from gamelab import pkg
from gamelab.paths import game_dir, work_dir
from tools.decode_pkg import raw_members, safe_target, tiling_gaps

KEY = b"synthetic-key-for-tests"  # not the game's key: that one lives only in WORK/keys/


def container(payload, path=b"./luac_tmp/a_1.lua", digest=b"0123456789abcdef"):
    head = b"#$" + struct.pack("<I", len(path)) + path + struct.pack("<I", len(digest)) + digest
    return struct.pack("<I", len(head)) + head + struct.pack("<I", len(payload)) + lz4.block.compress(payload, store_size=False)


def encrypt(plain, key=KEY):
    """The inverse of pkg.decrypt, for tests only: pad to 8, little-endian Blowfish words, FF FF FF FF header."""
    padded = plain + b"\0" * (-len(plain) % 8)
    e = Cipher(Blowfish(key), modes.ECB()).encryptor()
    return pkg.MAGIC + struct.pack("<I", len(plain)) + pkg.swap_words(e.update(pkg.swap_words(padded)) + e.finalize())


def index(entries, unknown=7):
    body = struct.pack("<II", unknown, len(entries))
    for name, offset, size in entries:
        body += struct.pack("<I", len(name)) + name.encode() + struct.pack("<II", size, offset)
    return struct.pack("<I", len(body)) + lz4.block.compress(body, store_size=False)


class Pkg(unittest.TestCase):
    def test_swap_words_reverses_each_word(self):
        self.assertEqual(pkg.swap_words(b"abcdefgh"), b"dcbahgfe")

    def test_round_trip(self):
        payload = b"\x1bLuaT\x00" + bytes(range(256)) * 5
        self.assertEqual(pkg.decode(encrypt(container(payload)), KEY), ("./luac_tmp/a_1.lua", "0123456789abcdef", payload))

    def test_word_order_matters(self):
        # standard big-endian Blowfish on the same bytes must not decode: the game reads words little-endian
        plain = container(b"x" * 40)
        padded = plain + b"\0" * (-len(plain) % 8)
        e = Cipher(Blowfish(KEY), modes.ECB()).encryptor()
        wrong = pkg.MAGIC + struct.pack("<I", len(plain)) + e.update(padded) + e.finalize()
        with self.assertRaises(pkg.PkgError):
            pkg.decode(wrong, KEY)

    def test_bad_headers_are_refused(self):
        good = encrypt(container(b"payload"))
        for bad in (b"\0\0\0\0" + good[4:], good[:-1], good[:4] + struct.pack("<I", 10 ** 6) + good[8:]):
            with self.assertRaises(pkg.PkgError):
                pkg.decode(bad, KEY)
        with self.assertRaises(pkg.PkgError):
            pkg.decode(good, b"another-synthetic-key")

    def test_container_fields_must_add_up(self):
        plain = bytearray(container(b"payload"))
        plain[0] += 1
        with self.assertRaises(pkg.PkgError):
            pkg.unpack(bytes(plain))
        with self.assertRaises(pkg.PkgError):
            pkg.unpack(container(b"payload").replace(b"#$", b"$#"))

    def test_undecodable_names_are_a_pkg_error(self):
        # tools.decode_pkg catches PkgError per entry: anything else would stop the whole run
        for kw in ({"path": b"\xff\xfe.lua"}, {"digest": b"\xff" * 16}):
            with self.assertRaises(pkg.PkgError):
                pkg.unpack(container(b"payload", **kw))

    def test_index(self):
        entries = [("Src/a.luae", 0, 40), ("Pb/b.pbe", 40, 8)]
        self.assertEqual(pkg.read_index(index(entries)), (7, entries))
        blob = index(entries)
        size, = struct.unpack_from("<I", blob)
        body = lz4.block.decompress(blob[4:], uncompressed_size=size) + b"\0"
        with self.assertRaises(pkg.PkgError):
            pkg.read_index(struct.pack("<I", len(body)) + lz4.block.compress(body, store_size=False))

    def test_tiling_and_safe_names(self):
        self.assertEqual(tiling_gaps([("a", 8, 4), ("b", 0, 8)], 12), 0)
        self.assertEqual(tiling_gaps([("a", 0, 8)], 12), 4)
        self.assertEqual(tiling_gaps([("a", 0, 8), ("b", 6, 6)], 12), 2)
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            out = Path(d).resolve()
            self.assertEqual(safe_target(out, "Src/a.luae"), out / "Src" / "a.luae")
            with self.assertRaises(pkg.PkgError):
                safe_target(out, "../escape.luae")


class RealPack(unittest.TestCase):
    """On the game's IPA, if present: the index tiles the pack, and its first and last entries decode."""

    def test_pack(self):
        ipas = sorted(game_dir().glob("*.ipa")) if game_dir().is_dir() else []
        key_path = work_dir("keys") / "asset.key"
        if not ipas or not key_path.is_file():
            self.skipTest("needs an .ipa in the game folder and WORK/keys/asset.key")
        key = key_path.read_bytes().strip()
        with zipfile.ZipFile(ipas[0]) as zf:
            raw = raw_members(zf)
            _, entries = pkg.read_index(zf.read(raw["igame.pkg.bin"]))
            blob = zf.read(raw["igame.pkg"])
        self.assertEqual(tiling_gaps(entries, len(blob)), 0)
        for _, offset, size in (entries[0], entries[-1]):
            self.assertTrue(pkg.decode(blob[offset:offset + size], key)[2])


if __name__ == "__main__":
    unittest.main()
