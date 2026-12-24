import unittest

from gamelab import wire
from gamelab.server import codec
from tools.decode_frames import push_frame


class PushFrameTests(unittest.TestCase):
    def test_push_body_scalar_and_extra_only(self):
        body = bytes([0x06]) + wire.f_varint(1, 116) + wire.f_varint(11, 42)  # newFriendID-style scalar body
        m = push_frame(body, None)
        self.assertEqual((m["id"], m["svrSeq"], m["payload"]), ("push/11", 116, 42))
        extra_only = bytes([0x06]) + wire.f_varint(1, 10) + wire.f_bytes(2, b"\x0a\x00")
        self.assertEqual(push_frame(extra_only, None)["id"], "push/extra-only")

    def test_encrypted_push(self):
        key = b"0123456789abcdef"
        plain = wire.f_varint(1, 1) + wire.f_bytes(23, wire.f_str(1, "x" * 30))
        m = push_frame(bytes([0x06 | codec.ENCRYPTED]) + codec.encrypt(key, plain), key)
        self.assertEqual((m["id"], m["svrSeq"]), ("push/23", 1))


if __name__ == "__main__":
    unittest.main()
