import struct
import unittest

from tools.pcap_streams import streams

C, S = bytes([10, 0, 0, 2]), bytes([10, 0, 0, 1])


def ip_tcp(src, dst, sport, dport, seq, flags, payload=b""):
    tcp = struct.pack(">HHIIBBHHH", sport, dport, seq, 0, 5 << 4, flags, 65535, 0, 0) + payload
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0, src, dst)
    return ip + tcp


def pcap(pkts, link=101):
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, link)
    for p in pkts:
        out += struct.pack("<IIII", 0, 0, len(p), len(p)) + p
    return out


class PcapStreamsTests(unittest.TestCase):
    def test_reorder_retransmit_and_direction(self):
        pkts = [
            ip_tcp(C, S, 5000, 10000, 99, 0x02),            # SYN from the client
            ip_tcp(S, C, 10000, 5000, 499, 0x12),           # SYN-ACK
            ip_tcp(C, S, 5000, 10000, 105, 0x18, b"world"),  # out of order
            ip_tcp(C, S, 5000, 10000, 100, 0x18, b"hello"),
            ip_tcp(C, S, 5000, 10000, 100, 0x18, b"hello"),  # retransmission
            ip_tcp(S, C, 10000, 5000, 500, 0x18, b"reply"),
            ip_tcp(C, S, 5001, 443, 1, 0x18, b"other port"),
        ]
        found = streams(pcap(pkts), port=10000)
        self.assertEqual(len(found), 1)
        (key, rec), = found.items()
        self.assertEqual(key, (0, "10.0.0.2.5000", "10.0.0.1.10000"))
        self.assertEqual((rec["up"], rec["dn"], rec["gaps"]), (b"helloworld", b"reply", 0))

    def test_direction_without_syn(self):
        pkts = [ip_tcp(S, C, 10000, 50000, 7, 0x10), ip_tcp(C, S, 50000, 10000, 3, 0x18, b"late")]
        (key, rec), = streams(pcap(pkts)).items()
        self.assertEqual(key, (0, "10.0.0.2.50000", "10.0.0.1.10000"))
        self.assertEqual(rec["up"], b"late")

    def test_midstream_out_of_order_first(self):
        # capture starts after SYN; the later segment is seen before the earlier one (no gap must be dropped)
        pkts = [ip_tcp(C, S, 5000, 10000, 200, 0x18, b"cd"), ip_tcp(C, S, 5000, 10000, 198, 0x18, b"ab")]
        rec = next(iter(streams(pcap(pkts), port=10000).values()))
        self.assertEqual((rec["up"], rec["gaps"]), (b"abcd", 0))

    def test_pktap_reads_inner_link_type(self):
        def pktap(p):  # 108-byte header: length, type_next = 1 (packet), dlt = 12 (raw IP), then padding
            return struct.pack("<III", 108, 1, 12) + bytes(96) + p
        pkts = [pktap(ip_tcp(C, S, 5000, 10000, 99, 0x02)), pktap(ip_tcp(C, S, 5000, 10000, 100, 0x18, b"x"))]
        rec = next(iter(streams(pcap(pkts, link=149)).values()))
        self.assertEqual(rec["up"], b"x")

    def test_gap_stops_stream(self):
        pkts = [ip_tcp(C, S, 5000, 10000, 99, 0x02), ip_tcp(C, S, 5000, 10000, 100, 0x18, b"ab"),
                ip_tcp(C, S, 5000, 10000, 110, 0x18, b"later")]
        rec = next(iter(streams(pcap(pkts)).values()))
        self.assertEqual((rec["up"], rec["gaps"]), (b"ab", 1))


if __name__ == "__main__":
    unittest.main()
