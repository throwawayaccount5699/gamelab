import io
import unittest
import zipfile
from types import SimpleNamespace as NS

from tests.protobuf_samples import battle_proto
from unittest import mock

from tools.scan_bundles import bundles_in, scan_build, scan_env, split_bundles


def obj(path_id, type_name, data=None, raw=b""):
    return NS(path_id=path_id, type=NS(name=type_name), read=lambda: data, get_raw_data=lambda: raw)


class ScanBundles(unittest.TestCase):
    def test_scan_env_classifies_text_assets(self):
        # synthetic stand-in for a UnityPy environment: a Lua chunk by container path, a schema by name
        env = NS(container={"assets/lua/main.lua.bytes": obj(1, "TextAsset")}, objects=[
            obj(1, "TextAsset", NS(m_Name="main.lua", m_Script=b"\x1bLua\x54\x00")),
            obj(2, "TextAsset", NS(m_Name="login.proto", m_Script='syntax = "proto3";')),
            obj(3, "Texture2D"),
            obj(4, "MonoBehaviour", raw=b"\x07\x00\x00\x00schemas" + battle_proto() + b"\x00\x00"),
        ])
        rows = list(scan_env("b", env))
        self.assertEqual([r.get("kind") for r in rows], ["lua-bytecode", "proto-text", None, None])
        self.assertEqual([r.get("descriptors") for r in rows], [None, None, None, ["battle.proto"]])
        self.assertEqual(rows[0]["name"], "assets/lua/main.lua.bytes")
        self.assertEqual(rows[1]["size"], 18)

    def test_unreadable_object_is_reported_and_the_rest_scanned(self):
        def boom():
            raise ValueError("bad object")
        bad = NS(path_id=1, type=NS(name="MonoBehaviour"), get_raw_data=boom)
        env = NS(container={}, objects=[bad, obj(2, "MonoBehaviour", raw=battle_proto())])
        rows = list(scan_env("b", env))
        self.assertEqual(rows[0]["error"], "ValueError: bad object")
        self.assertEqual(rows[1].get("descriptors"), ["battle.proto"])

    @staticmethod
    def fake_bundle(body):
        """A UnityFS header (format 8, blanked versions) whose size field covers the header and body."""
        head = b"UnityFS\0" + (8).to_bytes(4, "big") + b"5.x.x\0" + b"0.0.0\0"
        return head + (len(head) + 8 + len(body)).to_bytes(8, "big") + body

    def test_split_bundles_packed_back_to_back(self):
        a, b = self.fake_bundle(b"first"), self.fake_bundle(b"second one")
        self.assertEqual(split_bundles(a + b), [(0, a), (len(a), b)])
        self.assertEqual(split_bundles(a), [(0, a)])

    def test_split_bundles_refuses_a_chain_that_does_not_end_at_eof(self):
        a = self.fake_bundle(b"first")
        for bad in (a + b"junk", a[:-1], a + a[:20]):
            with self.assertRaises(ValueError):
                split_bundles(bad)

    def test_older_bundle_formats_are_scanned_whole(self):
        # UnityWeb/UnityRaw have no back-to-back packing; they must reach UnityPy as one bundle, not fail the split
        old = b"UnityWeb\0" + b"\0" * 40
        packed = self.fake_bundle(b"one") + self.fake_bundle(b"two")
        loaded = []
        fake_unitypy = mock.MagicMock()
        fake_unitypy.load.side_effect = lambda data: loaded.append(data) or NS(container={}, objects=[])
        with mock.patch.dict("sys.modules", {"UnityPy": fake_unitypy}), \
                mock.patch("tools.scan_bundles.bundles_in", return_value=[("old.bundle", old), ("x.lpak", packed)]):
            rows, errors = scan_build("build")
        self.assertEqual(errors, [])
        self.assertEqual(loaded, [old, self.fake_bundle(b"one"), self.fake_bundle(b"two")])

    def test_bundles_found_by_magic(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Payload/A.app/Data/x.lpak", b"UnityFS\0rest")
            z.writestr("Payload/A.app/Data/y.lpak", b"not a bundle")
        buf.seek(0)
        self.assertEqual([n for n, _ in bundles_in(buf)], ["Payload/A.app/Data/x.lpak"])


if __name__ == "__main__":
    unittest.main()
