"""TCP transport for the hosted client: the socket side that stands in for C# `IGame.Network`.

Why: the OPT-30 tool sends requests built by the client's own Lua; the Lua hands finished bodies to the network
object and gets bodies back. This module moves those bodies over TCP and keeps the raw bytes, so a run can be
harvested later like a capture (`tools.records harvest`).

Evidence:
- Framing is `len:u32be` then the body, `len` counting the body only: READ IN CODE (C# `SocketClient.Send`,
  `OnReceive`), MEASURED (every captured frame parses; docs/protocol/transport.md). Frames are built by
  `gamelab.framing.Framing("len:u32be")`.
- `len <= 0` makes the client drop its receive buffer (docs/protocol/transport.md "Empty body"); here it stops the
  run as a protocol error. A length above 16 MiB (`Framing.max_body`) is an error as well.
- Stream files are named like `tools/pcap_streams.py`: `<n>_<client>-<server>_<up|dn>.bin` with `n` a 3-digit
  connection number, endpoints as `ip.port`, up = client to server. Like the pcap streams they hold the raw TCP
  bytes, so every frame keeps its length prefix.

Safety (AGENTS.md section 1): a non-loopback destination needs `live=True`. The check reads the literal host string
(only "127.0.0.1", "::1", "localhost" count as loopback) and runs before any socket or DNS call.
"""
import select
import socket

from gamelab.framing import FrameError, Framing
from gamelab.paths import ensure_outside_repo

LOOPBACK = ("127.0.0.1", "::1", "localhost")


class TransportError(Exception):
    pass


class ProtocolError(TransportError):
    pass


class Refused(TransportError):
    """An outgoing frame whose (module ID, action) is not in the transport's `allowed_ids`: nothing was written."""


class _Base:
    """Callbacks the hosted Rpc registers: on_connected(), on_message(body), on_disconnected().

    `allowed_ids` (a set of "module/action" strings, default None = no check) guards the wire: every frame the client
    sends is decoded with `request_key` (default `codec.request_key()`) and refused with `Refused` before it is
    written unless its id is in the set. The logins, heartbeats and anything the client's own Lua sends from a push
    handler or a timer pass through here, not only what a session asks for (OPT-42)."""

    allowed_ids = None
    request_key = None

    def __init__(self, allowed_ids=None, request_key=None):
        self.allowed_ids, self.request_key = allowed_ids, request_key
        self.on_connected = lambda: None
        self.on_message = lambda body: None
        self.on_disconnected = lambda: None
        self._connected = False
        self._closed = False

    def register(self, on_connected=None, on_message=None, on_disconnected=None):
        if on_connected:
            self.on_connected = on_connected
        if on_message:
            self.on_message = on_message
        if on_disconnected:
            self.on_disconnected = on_disconnected

    def is_connected(self):
        return self._connected

    def _check_connect(self):
        if self._connected or self._closed:
            raise TransportError("connect called twice: use a new transport")

    def _check_send(self, body=None):
        if not self._connected:
            raise TransportError("send on a transport that is not connected")
        if self.allowed_ids is not None:
            from gamelab import wire
            from gamelab.server import codec
            try:
                key = self.request_key or codec.request_key()
                rid = codec.decode_request(bytes(body), key)["id"]
                # decode_request keeps the last module field: a cs.Up with two (`1032{2}` then `1032{1}`) would pass as
                # the second. The guard refuses any frame that holds more than one.
                modules = [n for n, wt, _ in wire.parse(codec.open_body(bytes(body), key)[2])
                           if wt == 2 and n not in codec.ENVELOPE_FIELDS]
            except Exception as e:   # a frame that cannot be read is not on the list
                raise Refused(f"unreadable outgoing frame ({type(e).__name__})") from e
            if len(modules) > 1:
                raise Refused(f"outgoing frame holds {len(modules)} module fields")
            if rid not in self.allowed_ids:
                raise Refused(f"outgoing request {rid} is not allowed")

    def _drop(self):
        """Mark disconnected and call on_disconnected exactly once."""
        if self._connected:
            self._connected = False
            self._closed = True
            self.on_disconnected()


class MemoryTransport(_Base):
    """Same interface without a socket: `sent` records bodies, `push(body)` delivers one as if received."""

    def __init__(self, allowed_ids=None, request_key=None):
        super().__init__(allowed_ids, request_key)
        self.sent = []

    def connect(self, host, port):
        self._check_connect()
        self._connected = True
        self.on_connected()

    def send(self, body):
        self._check_send(body)
        self.sent.append(bytes(body))

    def push(self, body):
        if not self._connected:
            raise TransportError("push on a transport that is not connected")
        self.on_message(bytes(body))

    def pump(self, timeout=0):
        return 0

    def close(self):
        self._drop()
        self._closed = True


class TcpTransport(_Base):
    def __init__(self, folder, live=False, allowed_ids=None, request_key=None):
        super().__init__(allowed_ids, request_key)
        self.folder = ensure_outside_repo(folder)
        self.live = live
        self._sock = None
        self._framing = Framing("len:u32be")
        self._up = self._dn = None

    def connect(self, host, port):
        self._check_connect()
        if not self.live and host not in LOOPBACK:
            raise TransportError(f"{host!r} is not loopback and live=False: refusing to connect")
        self.folder.mkdir(parents=True, exist_ok=True)
        sock = socket.create_connection((host, port))
        local = sock.getsockname()
        peer = sock.getpeername()
        stem = f"000_{local[0]}.{local[1]}-{peer[0]}.{peer[1]}"
        self._up = open(self.folder / f"{stem}_up.bin", "ab")
        self._dn = open(self.folder / f"{stem}_dn.bin", "ab")
        self._sock = sock
        self._connected = True
        self.on_connected()

    def send(self, body):
        self._check_send(body)
        data = self._framing.encode(bytes(body))
        self._sock.sendall(data)
        self._up.write(data)
        self._up.flush()

    def pump(self, timeout=0.0):
        """Wait up to `timeout` s for data, read once, deliver every complete body; returns the bodies delivered.

        Raises ProtocolError (after closing, with one on_disconnected) on len 0 or above 16 MiB."""
        if not self._connected:
            return 0
        ready, _, _ = select.select([self._sock], [], [], timeout)
        if not ready:
            return 0
        try:
            data = self._sock.recv(65536)
        except OSError:
            data = b""
        if not data:
            self.close()
            return 0
        self._dn.write(data)
        self._dn.flush()
        try:
            frames = self._framing.feed(data)
        except FrameError as e:
            self.close()
            raise ProtocolError(str(e)) from e
        n = 0
        for _, body in frames:
            if not body:
                self.close()
                raise ProtocolError("empty body (len 0): the client drops its buffer here")
            n += 1
            self.on_message(body)
        return n

    def close(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
            for f in (self._up, self._dn):
                if f:
                    f.close()
            self._up = self._dn = None
        self._drop()
        self._closed = True
