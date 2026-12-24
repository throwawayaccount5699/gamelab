"""Split a TCP byte stream into frames, and build frames, from a header spec.

The game's frame header is not known yet (lead LD-4). Unity games commonly put a length and a message ID in front
of each protobuf body, but the field order, sizes, byte order, and whether the length counts the header all vary.
So the header is a spec string instead of code:

    "len:u32be,id:u16be"          4-byte big-endian length, then a 2-byte message ID
    "len:u32le,id:u32le,seq:u32le" with a sequence number

Exactly one field must be named `len`. With `len_includes_header`, `len` counts the header too. Fields other than
`len` are passed through as a dict. Once LD-4 is answered, record the spec in docs/protocol/transport.md.
"""
import struct

_TYPES = {
    "u8": "B", "i8": "b",
    "u16be": ">H", "u16le": "<H", "i16be": ">h", "i16le": "<h",
    "u32be": ">I", "u32le": "<I", "i32be": ">i", "i32le": "<i",
    "u64be": ">Q", "u64le": "<Q",
}


class FrameError(ValueError):
    pass


class Framing:
    def __init__(self, spec, len_includes_header=False, max_body=16 * 1024 * 1024):
        self.fields = []
        for part in spec.split(","):
            name, _, typ = part.strip().partition(":")
            if typ not in _TYPES:
                raise ValueError(f"unknown header type {typ!r} in {spec!r}; known: {sorted(_TYPES)}")
            self.fields.append((name, struct.Struct(_TYPES[typ])))
        if [n for n, _ in self.fields].count("len") != 1:
            raise ValueError("the header spec needs exactly one field named 'len'")
        self.header_size = sum(s.size for _, s in self.fields)
        self.len_includes_header = len_includes_header
        self.max_body = max_body
        self._buf = bytearray()

    def encode(self, body, **values):
        n = len(body) + (self.header_size if self.len_includes_header else 0)
        out = bytearray()
        for name, s in self.fields:
            out += s.pack(n if name == "len" else values.get(name, 0))
        return bytes(out) + bytes(body)

    def _header(self, data):
        values, pos = {}, 0
        for name, s in self.fields:
            values[name] = s.unpack_from(data, pos)[0]
            pos += s.size
        return values

    def feed(self, data):
        """Add received bytes; return every complete frame as (header dict without 'len', body)."""
        self._buf += data
        frames = []
        while len(self._buf) >= self.header_size:
            h = self._header(self._buf)
            body_len = h.pop("len") - (self.header_size if self.len_includes_header else 0)
            if body_len < 0 or body_len > self.max_body:
                raise FrameError(f"implausible body length {body_len}: wrong header spec? (LD-4)")
            end = self.header_size + body_len
            if len(self._buf) < end:
                break
            frames.append((h, bytes(self._buf[self.header_size:end])))
            del self._buf[:end]
        return frames

    @property
    def pending(self):
        return len(self._buf)
