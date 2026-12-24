"""gamelab.client.transport on a local socket server (127.0.0.1 only) with synthetic bytes."""
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path

from gamelab.client.transport import MemoryTransport, ProtocolError, TcpTransport, TransportError
from gamelab.paths import InsideRepoError, REPO_ROOT


def frame(body):
    return struct.pack(">I", len(body)) + body


class Peer:
    """Listens on 127.0.0.1, accepts one connection; tests write to `conn`."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.conn = None
        self.got = bytearray()

    def accept(self):
        self.srv.settimeout(5)
        self.conn, _ = self.srv.accept()

    def close(self):
        if self.conn:
            self.conn.close()
        self.srv.close()


class T(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "streams"
        self.peer = Peer()
        self.addCleanup(self.peer.close)
        self.events, self.bodies = [], []
        self.t = TcpTransport(self.folder)
        self.t.register(lambda: self.events.append("c"), self.bodies.append, lambda: self.events.append("d"))
        self.addCleanup(self.t.close)

    def connect(self):
        self.t.connect("127.0.0.1", self.peer.port)
        self.peer.accept()

    def pump_until(self, n, tries=50):
        for _ in range(tries):
            if len(self.bodies) >= n:
                break
            self.t.pump(0.1)

    def test_split_and_coalesced_frames(self):
        self.connect()
        data = frame(b"hello") + frame(b"w")
        self.peer.conn.sendall(data[:2])
        self.t.pump(0.2)
        self.assertEqual(self.bodies, [])
        self.peer.conn.sendall(data[2:7])
        self.t.pump(0.2)
        self.assertEqual(self.bodies, [])
        self.peer.conn.sendall(data[7:])
        self.pump_until(2)
        self.assertEqual(self.bodies, [b"hello", b"w"])

    def test_two_frames_in_one_recv(self):
        self.connect()
        self.peer.conn.sendall(frame(b"ab") + frame(b"cde"))
        self.pump_until(2)
        self.assertEqual(self.bodies, [b"ab", b"cde"])

    def test_empty_body_is_protocol_error(self):
        self.connect()
        self.peer.conn.sendall(frame(b"ok") + struct.pack(">I", 0))
        with self.assertRaises(ProtocolError):
            for _ in range(20):
                self.t.pump(0.1)
        self.assertEqual(self.bodies, [b"ok"])
        self.assertEqual(self.events, ["c", "d"])
        self.assertFalse(self.t.is_connected())

    def test_len_above_16mib_is_error(self):
        self.connect()
        self.peer.conn.sendall(struct.pack(">I", 16 * 1024 * 1024 + 1))
        with self.assertRaises(ProtocolError):
            for _ in range(20):
                self.t.pump(0.1)
        self.assertEqual(self.events, ["c", "d"])

    def test_close_mid_frame_one_disconnect(self):
        self.connect()
        self.peer.conn.sendall(frame(b"abcdef")[:6])
        self.peer.conn.close()
        for _ in range(5):
            self.t.pump(0.1)
        self.t.close()
        self.assertEqual(self.events, ["c", "d"])
        self.assertEqual(self.bodies, [])

    def test_second_connect_raises(self):
        self.connect()
        with self.assertRaises(TransportError):
            self.t.connect("127.0.0.1", self.peer.port)

    def test_non_loopback_refused_before_socket(self):
        orig = socket.create_connection
        socket.create_connection = lambda *a, **k: self.fail("socket opened")
        self.addCleanup(setattr, socket, "create_connection", orig)
        for host in ("example.com", "10.0.0.1", "127.0.0.2", "0.0.0.0"):
            with self.assertRaises(TransportError):
                TcpTransport(self.folder).connect(host, 1)

    def test_send_after_close_raises(self):
        self.connect()
        self.t.close()
        with self.assertRaises(TransportError):
            self.t.send(b"x")
        with self.assertRaises(TransportError):
            TcpTransport(self.folder).send(b"x")

    def test_stream_files_equal_wire(self):
        self.connect()
        self.t.send(b"req1")
        self.t.send(b"req2")
        up = frame(b"req1") + frame(b"req2")
        self.peer.conn.settimeout(5)
        got = b""
        while len(got) < len(up):
            got += self.peer.conn.recv(100)
        self.assertEqual(got, up)
        dn = frame(b"resp") + frame(b"more")
        self.peer.conn.sendall(dn)
        self.pump_until(2)
        self.t.close()
        ups = list(self.folder.glob("000_*_up.bin"))
        dns = list(self.folder.glob("000_*_dn.bin"))
        self.assertEqual(len(ups), 1)
        self.assertEqual(ups[0].name.replace("_up.bin", ""), dns[0].name.replace("_dn.bin", ""))
        self.assertIn(f"-127.0.0.1.{self.peer.port}", ups[0].name)
        self.assertEqual(ups[0].read_bytes(), up)
        self.assertEqual(dns[0].read_bytes(), dn)

    def test_folder_inside_repo_raises(self):
        with self.assertRaises(InsideRepoError):
            TcpTransport(REPO_ROOT / "tests" / "transport_out")

    def test_memory_transport(self):
        m = MemoryTransport()
        got, ev = [], []
        m.register(lambda: ev.append("c"), got.append, lambda: ev.append("d"))
        with self.assertRaises(TransportError):
            m.send(b"x")
        m.connect("h", 1)
        m.send(b"a")
        m.push(b"r")
        m.close()
        m.close()
        self.assertEqual((m.sent, got, ev), ([b"a"], [b"r"], ["c", "d"]))
        with self.assertRaises(TransportError):
            m.connect("h", 1)


class Guard(unittest.TestCase):
    """TcpTransport with `allowed_ids` on a loopback listener: a refused frame writes 0 bytes, an allowed one arrives."""
    KEY = b"0123456789abcdef"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "streams"
        self.peer = Peer()
        self.addCleanup(self.peer.close)
        self.t = TcpTransport(self.folder, allowed_ids={"1032/1", "11/11"}, request_key=self.KEY)
        self.addCleanup(self.t.close)

    def connect(self):
        self.t.connect("127.0.0.1", self.peer.port)
        self.peer.accept()

    def up(self, *modules, encrypted=False):
        """A cs.Up body: cliSeq, svrSeq and the (module, action) fields given, each with an empty action message."""
        from gamelab import wire
        from gamelab.server import codec
        pb = wire.f_varint(1, 1234567) + wire.f_varint(2, 7654321)
        for module, action in modules:
            pb += wire.f_bytes(module, wire.f_bytes(action, b""))
        return bytes([0x20]) + codec.encrypt(self.KEY, pb) if encrypted else bytes([0x00]) + pb

    def read_peer(self):
        self.peer.conn.settimeout(0.3)
        try:
            return self.peer.conn.recv(65536)
        except socket.timeout:
            return b""

    def test_an_allowed_frame_arrives_and_a_forbidden_one_writes_nothing(self):
        from gamelab.client.transport import Refused
        self.connect()
        for enc in (False, True):
            with self.assertRaises(Refused):
                self.t.send(self.up((1032, 2), encrypted=enc))   # refreshOppo
        self.assertEqual(self.read_peer(), b"")
        self.assertEqual(sum(f.stat().st_size for f in self.folder.glob("*_up.bin")), 0)
        ok = self.up((1032, 1))
        self.t.send(ok)
        self.assertEqual(self.read_peer(), frame(ok))

    def test_two_module_fields_are_refused_in_clear_and_encrypted(self):
        from gamelab.client.transport import Refused
        self.connect()
        for enc in (False, True):
            body = self.up((1032, 2), (1032, 1), encrypted=enc)   # `1032{2}` then `1032{1}`: decodes as 1032/1
            with self.assertRaises(Refused):
                self.t.send(body)
        self.assertEqual(self.read_peer(), b"")

    def test_an_unreadable_frame_is_refused(self):
        from gamelab.client.transport import Refused
        self.connect()
        with self.assertRaises(Refused):
            self.t.send(b"\x20" + b"\x01" * 20)
        self.assertEqual(self.read_peer(), b"")


if __name__ == "__main__":
    unittest.main()
