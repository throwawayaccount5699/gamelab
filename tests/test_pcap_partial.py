"""The cut-record rule of tools.pcap_streams (ENV-4 part 3, step 11): a capture read while tcpdump still writes it
can end inside a record, and that record is not a packet. Captures are built by hand here; the recorded
`part.pcap` files are read from the work folder when they are there."""
import contextlib
import io
import struct
import tempfile
import unittest
from pathlib import Path

from gamelab.paths import work_dir
from tools import pcap_streams
from tools.pcap_streams import packets, streams, write_streams

C, S = bytes([10, 0, 0, 2]), bytes([10, 0, 0, 1])
LINK = 101  # raw IP
HEADER = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, LINK)


def ip_tcp(src, dst, sport, dport, seq, flags, payload=b""):
    tcp = struct.pack(">HHIIBBHHH", sport, dport, seq, 0, 5 << 4, flags, 65535, 0, 0) + payload
    return struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0, src, dst) + tcp


def record(pkt):
    return struct.pack("<IIII", 0, 0, len(pkt), len(pkt)) + pkt


PKTS = [
    ip_tcp(C, S, 5000, 10000, 99, 0x02),
    ip_tcp(S, C, 10000, 5000, 499, 0x12),
    ip_tcp(C, S, 5000, 10000, 100, 0x18, b"hello"),
    ip_tcp(S, C, 10000, 5000, 500, 0x18, b"reply"),
    ip_tcp(C, S, 5000, 10000, 105, 0x18, b"world"),
]
WHOLE = HEADER + b"".join(record(p) for p in PKTS)
LAST = len(record(PKTS[-1]))


class CutRecord(unittest.TestCase):
    def earlier(self, data):
        """The capture reads as its first four packets: nothing of the cut fifth."""
        self.assertEqual(list(packets(data)), [(LINK, p) for p in PKTS[:4]])
        (key, rec), = streams(data, port=10000).items()
        self.assertEqual(key, (0, "10.0.0.2.5000", "10.0.0.1.10000"))
        self.assertEqual((rec["up"], rec["dn"], rec["gaps"]), (b"hello", b"reply", 0))

    def test_cut_inside_the_last_records_body(self):
        for cut in (1, 3, len(PKTS[-1]) - 1):  # one byte short, inside the payload, one byte of body left
            with self.subTest(cut=cut):
                self.earlier(WHOLE[:-cut])
        self.earlier(WHOLE[:len(WHOLE) - LAST + 16])  # the whole header and no body

    def test_cut_inside_the_last_records_header(self):
        for kept in (1, 8, 15):
            with self.subTest(kept=kept):
                self.earlier(WHOLE[:len(WHOLE) - LAST + kept])

    def test_cut_exactly_after_a_record(self):
        self.earlier(WHOLE[:len(WHOLE) - LAST])

    def test_cut_inside_the_first_record_is_no_packet(self):
        first = len(record(PKTS[0]))
        for size in (len(HEADER) + 1, len(HEADER) + 16, len(HEADER) + first - 1):
            with self.subTest(size=size):
                self.assertEqual(list(packets(WHOLE[:size])), [])
                self.assertEqual(streams(WHOLE[:size]), {})

    def test_header_only_is_no_packet(self):
        self.assertEqual(list(packets(HEADER)), [])
        self.assertEqual(streams(HEADER), {})

    def test_an_uncut_capture_reads_as_before(self):
        self.assertEqual(list(packets(WHOLE)), [(LINK, p) for p in PKTS])
        (_, rec), = streams(WHOLE, port=10000).items()
        self.assertEqual((rec["up"], rec["dn"], rec["gaps"]), (b"helloworld", b"reply", 0))
        big = struct.pack(">IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, LINK) + b"".join(
            struct.pack(">IIII", 0, 0, len(p), len(p)) + p for p in PKTS)
        self.assertEqual(list(packets(big)), [(LINK, p) for p in PKTS])
        self.assertEqual(list(packets(big[:-1])), [(LINK, p) for p in PKTS[:4]])


class WriteStreams(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name).resolve() / "streams"

    def test_writes_one_file_per_direction_and_returns_the_streams(self):
        found = write_streams(WHOLE, self.out, port=10000)
        self.assertEqual(found, streams(WHOLE, port=10000))
        self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()},
                         {"000_10.0.0.2.5000-10.0.0.1.10000_up.bin": b"helloworld",
                          "000_10.0.0.2.5000-10.0.0.1.10000_dn.bin": b"reply"})

    def test_main_prints_what_it_printed(self):
        cap = Path(self.tmp.name) / "c.pcap"
        cap.write_bytes(WHOLE)
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            self.assertEqual(pcap_streams.main([str(cap), "--port", "10000", "--out", str(self.out)]), 0)
        self.assertEqual(text.getvalue().splitlines(),
                         ["000 10.0.0.2.5000 -> 10.0.0.1.10000: up 10 bytes, dn 5 bytes",
                          f"1 connections written to {self.out}"])
        self.assertEqual(len(list(self.out.iterdir())), 2)


class RecordedPartials(unittest.TestCase):
    """The captures pulled while they ran (WORK/macros/shots/<play>/part.pcap)."""

    def test_cutting_the_end_loses_at_most_the_last_packet(self):
        files = sorted((work_dir("macros") / "shots").glob("*/part.pcap"))
        if not files:
            self.skipTest("no recorded part.pcap in the work folder")
        for i, f in enumerate(files):
            data = f.read_bytes()
            whole = sum(1 for _ in packets(data))
            self.assertGreater(whole, 0)
            for cut in (1, 7, 20):
                with self.subTest(file=i, cut=cut):
                    n = sum(1 for _ in packets(data[:-cut]))
                    self.assertIn(n, (whole, whole - 1))
                    streams(data[:-cut], port=10000)  # never raises


if __name__ == "__main__":
    unittest.main()
