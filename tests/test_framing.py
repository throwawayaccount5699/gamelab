import unittest

from gamelab.framing import FrameError, Framing


class FramingTests(unittest.TestCase):
    def test_round_trip_split_across_reads(self):
        tx = Framing("len:u32be,id:u16be")
        stream = tx.encode(b"abc", id=7) + tx.encode(b"", id=8) + tx.encode(b"x" * 1000, id=9)
        rx = Framing("len:u32be,id:u16be")
        frames = []
        for i in range(0, len(stream), 5):
            frames += rx.feed(stream[i:i + 5])
        self.assertEqual([(h["id"], len(b)) for h, b in frames], [(7, 3), (8, 0), (9, 1000)])
        self.assertEqual(rx.pending, 0)

    def test_length_including_header(self):
        f = Framing("id:u32le,len:u32le,seq:u16le", len_includes_header=True)
        frame = f.encode(b"hello", id=1, seq=2)
        self.assertEqual(int.from_bytes(frame[4:8], "little"), 10 + 5)
        self.assertEqual(Framing("id:u32le,len:u32le,seq:u16le", True).feed(frame), [({"id": 1, "seq": 2}, b"hello")])

    def test_game_client_spec_len_only(self):
        # LD-4 (READ IN CODE, SocketClient.Send/OnReceive): 4-byte big-endian body length, then the body
        f = Framing("len:u32be")
        frame = f.encode(b"\x08\x01")
        self.assertEqual(frame, b"\x00\x00\x00\x02\x08\x01")
        for tail in (frame[:3], frame[:5]):  # partial header, then partial body: both wait for more bytes
            rx = Framing("len:u32be")
            self.assertEqual(rx.feed(frame + tail), [({}, b"\x08\x01")])
            self.assertEqual(rx.pending, len(tail))

    def test_wrong_spec_is_reported(self):
        with self.assertRaises(FrameError):
            Framing("len:u32be", max_body=100).feed(b"\xff\xff\xff\xff")
        with self.assertRaises(ValueError):
            Framing("id:u16be")


if __name__ == "__main__":
    unittest.main()
