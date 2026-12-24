import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.inventory import classify, inventory, macho_encrypted


def fake_macho(cryptid):
    """A minimal 64-bit Mach-O header with one LC_ENCRYPTION_INFO_64 command (synthetic)."""
    cmd = struct.pack("<IIIIII", 0x2C, 24, 0x4000, 0x1000, cryptid, 0)
    return struct.pack("<IiiIIIII", 0xFEEDFACF, 0x0100000C, 0, 2, 1, len(cmd), 0, 0) + cmd


class Inventory(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify("x/global-metadata.dat", b"\xaf\x1b\xb1\xfa\x1d\x00\x00\x00"),
                         ("il2cpp-metadata", {"metadata_version": 29}))
        self.assertEqual(classify("a/b.lua", b"\x1bLua\x53")[0], "lua-bytecode")
        self.assertEqual(classify("lib/arm64-v8a/libil2cpp.so", b"\x7fELF")[0], "il2cpp-binary")

    def test_fairplay_detection(self):
        self.assertTrue(macho_encrypted(fake_macho(1)))
        self.assertFalse(macho_encrypted(fake_macho(0)))
        self.assertIsNone(macho_encrypted(b"\x7fELF" + b"\0" * 60))

    def test_ipa_shaped_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Payload/Demo.app/Frameworks/UnityFramework.framework/UnityFramework", fake_macho(1))
            z.writestr("Payload/Demo.app/Data/Managed/Metadata/global-metadata.dat", b"\xaf\x1b\xb1\xfa\x1f\0\0\0")
            z.writestr("Payload/Demo.app/Data/Raw/lua/main.lua", b"print('hi')")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "demo.ipa")
            p.write_bytes(buf.getvalue())
            rows = {r["path"].rsplit("/", 1)[-1]: r for r in inventory(p)}
        self.assertTrue(rows["UnityFramework"]["fairplay_encrypted"])
        self.assertEqual(rows["global-metadata.dat"]["metadata_version"], 31)
        self.assertEqual(rows["main.lua"]["kind"], "lua-file")


if __name__ == "__main__":
    unittest.main()
