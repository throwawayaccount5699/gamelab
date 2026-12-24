"""The world-map (aoi) channel: hand-built aoi.Up_Union frames, unit and end to end through the server."""
import asyncio
import unittest

from gamelab import wire
from gamelab.framing import Framing
from gamelab.server import aoi, codec
from gamelab.server.offline import FRAMING, OfflineServer
from tests.test_server import KEY, SIGN_KEY, client_frame


def up(cli_seq, field, body=b""):
    return wire.f_varint(1, cli_seq) + wire.f_bytes(field, body)


def frame(data, flag=0x00):
    return bytes([flag]) + data


class AoiReplies(unittest.TestCase):
    def test_detects_the_aoi_login_not_the_gate(self):
        self.assertTrue(aoi.is_aoi(up(101, 10, wire.f_varint(1, 5))))
        self.assertFalse(aoi.is_aoi(up(101, 11, b"")))  # cs.Up conn (field 11) opens every gate session
        self.assertFalse(aoi.is_aoi(b"\xff\xff"))

    def test_login_change_map_heartbeat(self):
        state = {}
        dn = {n: v for n, _, v in wire.parse(aoi.reply(state, 0x00, up(101, 10, wire.f_varint(1, 5))))}
        self.assertEqual(dn[1], 101)
        self.assertEqual(wire.parse(dn[3]), [(1, 0, aoi.SESSION_ID)])
        hb = {n: v for n, _, v in wire.parse(aoi.reply(state, 0x00, up(102, 11)))}
        self.assertEqual((hb[1], hb[4]), (102, b""))  # no map yet: an empty Dn_Heartbeat
        cm = {n: v for n, _, v in wire.parse(aoi.reply(state, 0x00, up(103, 12, wire.f_varint(1, 77))))}
        self.assertEqual((cm[1], cm[5]), (103, b""))
        hb = {n: v for n, _, v in wire.parse(aoi.reply(state, 0x00, up(104, 11)))}
        self.assertEqual(wire.parse(hb[4]), [(2, 0, 77)])  # heartbeat reports the map entered

    def test_notify_gets_no_reply(self):
        self.assertIsNone(aoi.reply({}, 0x02, up(0, 11, b"")))


class AoiThroughTheServer(unittest.TestCase):
    def run_session(self, bodies, n_replies):
        async def go():
            srv = OfflineServer(KEY, sign_key=SIGN_KEY)
            server = await srv.start("127.0.0.1", 0)
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            f = Framing(FRAMING)
            writer.write(b"".join(f.encode(b) for b in bodies))
            await writer.drain()
            frames = []
            while len(frames) < n_replies:
                frames += f.feed(await asyncio.wait_for(reader.read(4096), 5))
            writer.close()
            server.close()
            await server.wait_closed()
            return [b for _, b in frames]
        return asyncio.run(go())

    def test_aoi_session(self):
        bodies = [frame(up(101, 10, wire.f_varint(1, 5))), frame(up(0, 12, b""), flag=0x02),
                  frame(up(102, 12, wire.f_varint(1, 9))), frame(up(103, 11))]
        replies = self.run_session(bodies, 3)  # the notify is not answered
        self.assertEqual([r[0] for r in replies], [0x04, 0x04, 0x04])
        seqs = [dict((n, v) for n, _, v in wire.parse(r[1:]))[1] for r in replies]
        self.assertEqual(seqs, [101, 102, 103])
        self.assertEqual(wire.parse(dict((n, v) for n, _, v in wire.parse(replies[2][1:]))[4]), [(2, 0, 9)])

    def test_gate_session_is_unchanged(self):
        replies = self.run_session([client_frame(11, 11, b"", 5)], 1)  # conn.heartbeat, the gate's codec
        _, _, data = codec.open_body(replies[0], KEY)
        self.assertEqual(dict((n, v) for n, _, v in wire.parse(data))[1], 5)  # cs.Dn cliSeq echoed


if __name__ == "__main__":
    unittest.main()
