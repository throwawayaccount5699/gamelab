"""conn.reconnect signs its reply with the iToken the client sends (a warm start onto this server, SRV-3)."""
import unittest
from types import SimpleNamespace

from gamelab import wire
from gamelab.server.handlers import conn


class Reconnect(unittest.TestCase):
    def session(self):
        return SimpleNamespace(sign_token=None, svr_seq=7)

    def test_signs_with_the_clients_itoken(self):
        s = self.session()
        payload = wire.f_varint(1, 42) + wire.f_str(6, "issued-elsewhere")
        reply = conn.reconnect(s, {"payload": payload, "cliSeq": 10})
        self.assertEqual(s.sign_token, b"issued-elsewhere")
        fields = {n: v for n, _, v in wire.parse(reply)}
        self.assertEqual(fields, {3: 1, 4: 11})  # canRetry, startCliSeq; no dnLogin (field 1)

    def test_resume_continues_the_clients_svr_seq(self):
        s = self.session()
        conn.reconnect(s, {"payload": wire.f_varint(4, 500) + wire.f_str(6, "t"), "cliSeq": 3})
        self.assertEqual(s.svr_seq, 500)
        conn.reconnect(s, {"payload": wire.f_varint(4, 2), "cliSeq": 3})  # never steps back
        self.assertEqual(s.svr_seq, 500)

    def test_falls_back_to_our_token(self):
        s = self.session()
        conn.reconnect(s, {"payload": wire.f_varint(1, 42), "cliSeq": 1})
        self.assertEqual(s.sign_token, conn.TOKEN.encode())
        conn.reconnect(s, {"payload": b"", "cliSeq": 1})
        self.assertEqual(s.sign_token, conn.TOKEN.encode())


if __name__ == "__main__":
    unittest.main()
