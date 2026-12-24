"""Bad input must not end a session or crash a decoder (SRV-10)."""
import asyncio
import unittest

from gamelab import wire
from gamelab.framing import Framing
from gamelab.server import codec
from gamelab.server.offline import FRAMING, OfflineServer
from tests.test_server import KEY, SIGN_KEY, client_frame


def run(bodies, n_replies):
    async def go():
        srv = OfflineServer(KEY, sign_key=SIGN_KEY)
        server = await srv.start("127.0.0.1", 0)
        reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
        f = Framing(FRAMING)
        writer.write(b"".join(f.encode(b) for b in bodies))
        await writer.drain()
        frames = []
        while len(frames) < n_replies:
            data = await asyncio.wait_for(reader.read(4096), 5)
            if not data:  # the server closed the connection
                break
            frames += f.feed(data)
        writer.close()
        server.close()
        await server.wait_closed()
        return [b for _, b in frames]
    return asyncio.run(go())


class Robust(unittest.TestCase):
    def test_corrupt_compressed_frame_is_a_codec_error(self):
        with self.assertRaises(codec.CodecError):
            codec.open_body(bytes([0x01]) + b"not zlib at all", KEY)

    def test_gate_session_survives_a_failing_handler(self):
        bad_sdk_login = client_frame(11, 1, b"\x0a\xff", 1)  # Up_SDKLogin whose field 1 runs past the end
        replies = run([bad_sdk_login, client_frame(11, 11, b"", 2)], 1)  # then a heartbeat
        _, _, data = codec.open_body(replies[0], KEY)
        self.assertEqual({n: v for n, _, v in wire.parse(data)}[1], 2)  # the heartbeat's reply

    def test_world_map_session_survives_a_bad_frame(self):
        login = bytes([0x00]) + wire.f_varint(1, 101) + wire.f_bytes(10, wire.f_varint(1, 5))
        bad = bytes([0x00]) + wire.f_varint(1, 102) + b"\x5a\xff"  # field 11 with a length past the end
        heartbeat = bytes([0x00]) + wire.f_varint(1, 103) + wire.f_bytes(11, b"")
        replies = run([login, bad, heartbeat], 2)
        self.assertEqual([{n: v for n, _, v in wire.parse(r[1:])}[1] for r in replies], [101, 103])


    def test_world_map_session_stays_aoi_after_a_corrupt_compressed_frame(self):
        login = bytes([0x00]) + wire.f_varint(1, 101) + wire.f_bytes(10, wire.f_varint(1, 5))
        corrupt = bytes([0x01]) + b"not zlib at all"  # compressed flag, junk body
        heartbeat = bytes([0x00]) + wire.f_varint(1, 103) + wire.f_bytes(11, b"")
        replies = run([login, corrupt, heartbeat], 2)
        self.assertEqual([r[0] for r in replies], [0x04, 0x04])  # both aoi replies, not gate frames
        self.assertEqual([{n: v for n, _, v in wire.parse(r[1:])}[1] for r in replies], [101, 103])


if __name__ == "__main__":
    unittest.main()
