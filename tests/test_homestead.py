"""Homestead placeholder handlers (SRV-12, SRV-14): their replies, and a captured reply wins over them."""
import asyncio
import unittest

from gamelab import wire
from gamelab.framing import Framing
from gamelab.server import codec
from gamelab.server.offline import FRAMING, OfflineServer
from gamelab.server.registry import FALLBACKS, HANDLERS
from tests.test_server import KEY, SIGN_KEY, client_frame


def reply_to(frame, replayed=None):
    async def go():
        srv = OfflineServer(KEY, sign_key=SIGN_KEY, replayed=replayed or {})
        server = await srv.start("127.0.0.1", 0)
        reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
        f = Framing(FRAMING)
        writer.write(f.encode(frame))
        await writer.drain()
        frames = []
        while not frames:
            data = await asyncio.wait_for(reader.read(4096), 5)
            if not data:
                break
            frames += f.feed(data)
        writer.close()
        server.close()
        await server.wait_closed()
        return frames[0][1]
    _, _, data = codec.open_body(asyncio.run(go()), KEY)
    return {n: v for n, _, v in wire.parse(data)}


class Homestead(unittest.TestCase):
    def test_registered_as_fallbacks(self):
        for msg_id in ("1157/2", "1104/3"):
            self.assertIn(msg_id, HANDLERS)
            self.assertIn(msg_id, FALLBACKS)
        self.assertNotIn("1157/3", HANDLERS)  # an empty Dn_Query fails in the client; refused instead

    def test_query_visit_sends_an_empty_visit(self):
        dn = reply_to(client_frame(1104, 3, b"", 6))
        self.assertEqual(wire.parse(dn[1104]), [(3, 2, wire.f_bytes(1, b""))])  # Dn_QueryVisit {visit: {}}

    def test_empty_reply_without_a_capture(self):
        dn = reply_to(client_frame(1157, 2, wire.f_varint(1, 0), 7))
        self.assertEqual(dn[1], 7)
        self.assertEqual(wire.parse(dn[1157]), [(2, 2, b"")])  # homestead.enter, empty Dn_Enter

    def test_a_captured_reply_wins_over_the_placeholder(self):
        captured = wire.f_bytes(2, wire.f_varint(1, 5))  # a Dn_Enter with portalStoneLoc set
        dn = reply_to(client_frame(1157, 2, wire.f_varint(1, 0), 8), {"1157/2": ("1157/2", captured)})
        self.assertEqual(wire.parse(dn[1157]), [(2, 2, captured)])


if __name__ == "__main__":
    unittest.main()
