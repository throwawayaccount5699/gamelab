"""gamelab.server.replay on hand-built streams: pairing by cliSeq, what is skipped, and the server answering."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from gamelab import wire
from gamelab.framing import Framing
from gamelab.server import codec, replay
from gamelab.server.offline import FRAMING, OfflineServer
from tests.test_server import KEY, SIGN_KEY, client_frame


def stream(bodies):
    f = Framing(FRAMING)
    return b"".join(f.encode(b) for b in bodies)


class Replay(unittest.TestCase):
    def write(self, d, name, up, dn):
        (d / f"{name}_up.bin").write_bytes(stream(up))
        (d / f"{name}_dn.bin").write_bytes(stream(dn))

    def test_load(self):
        panel = wire.f_varint(1, 42)
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            up = [client_frame(11, 12, b"", 1), client_frame(1015, 1, b"", 7), client_frame(1132, 3, b"", 8)]
            dn = [codec.encode_reply("11/12", b"", 1, 0, 0), codec.encode_reply("1015/1", panel, 7, 3, 0),
                  codec.encode_reply("1132/4", 9, 8, 4, 0),  # reply at its own number, scalar payload
                  codec.encode_error(9, 5, 0, 1002)]
            self.write(d, "054_10.0.2.15.1-1.2.3.4.10000", up, dn)
            # the same request answered by the offline server itself: skipped
            self.write(d, "060_10.0.2.15.2-10.0.2.2.10000", [client_frame(11, 12, b"", 1),
                       client_frame(1015, 1, b"", 7)], [codec.encode_reply("1015/1", b"\x08\x01", 7, 1, 0)])
            store = replay.load([d], KEY)
        self.assertEqual(store, {"1015/1": ("1015/1", panel), "1132/3": ("1132/4", 9)})  # no conn, no refusal

    def test_server_answers_from_the_store(self):
        panel = wire.f_varint(1, 42)

        async def go():
            srv = OfflineServer(KEY, sign_key=SIGN_KEY, replayed={"1015/1": ("1015/1", panel)})
            server = await srv.start("127.0.0.1", 0)
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            f = Framing(FRAMING)
            writer.write(f.encode(client_frame(1015, 1, b"", 7)))
            await writer.drain()
            frames = []
            while not frames:
                frames += f.feed(await asyncio.wait_for(reader.read(4096), 5))
            writer.close()
            server.close()
            await server.wait_closed()
            return frames[0][1]

        _, _, data = codec.open_body(asyncio.run(go()), KEY)
        fields = {n: v for n, _, v in wire.parse(data)}
        self.assertEqual(fields[1], 7)  # the request's cliSeq, not the captured one
        self.assertEqual(wire.parse(fields[1015]), [(1, 2, panel)])


if __name__ == "__main__":
    unittest.main()
