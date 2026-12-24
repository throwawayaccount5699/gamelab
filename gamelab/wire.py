"""Protocol Buffers wire format without a schema: decode, pretty-print, encode.

Used three ways: to read captured frames before any schema is known (docs/protocol/README.md, step 3), to parse
embedded FileDescriptorProto blobs (gamelab.descriptor), and by the offline server to build replies while a
message's schema is still being worked out. Follows the public encoding spec
(https://protobuf.dev/programming-guides/encoding/). Groups (wire types 3 and 4) are deprecated and rejected.
"""
import struct

VARINT, I64, LEN, SGROUP, EGROUP, I32 = 0, 1, 2, 3, 4, 5
MAX_FIELD = (1 << 29) - 1


class WireError(ValueError):
    pass


def read_varint(buf, pos):
    result = shift = 0
    while True:
        if pos >= len(buf):
            raise WireError("truncated varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift >= 70:
            raise WireError("varint longer than 10 bytes")


def encode_varint(n):
    if n < 0:
        n &= (1 << 64) - 1  # negative int32/int64 are sent as 10-byte two's complement
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def read_field(buf, pos):
    """Read one field at `pos`: return (number, wire_type, value, next_pos)."""
    key, pos = read_varint(buf, pos)
    num, wt = key >> 3, key & 7
    if num == 0 or num > MAX_FIELD:
        raise WireError(f"bad field number {num}")
    if wt == VARINT:
        value, pos = read_varint(buf, pos)
    elif wt == I64:
        if pos + 8 > len(buf):
            raise WireError("truncated fixed64")
        value, pos = int.from_bytes(buf[pos:pos + 8], "little"), pos + 8
    elif wt == I32:
        if pos + 4 > len(buf):
            raise WireError("truncated fixed32")
        value, pos = int.from_bytes(buf[pos:pos + 4], "little"), pos + 4
    elif wt == LEN:
        n, pos = read_varint(buf, pos)
        if pos + n > len(buf):
            raise WireError("truncated length-delimited field")
        value, pos = bytes(buf[pos:pos + n]), pos + n
    else:
        raise WireError(f"unsupported wire type {wt}")
    return num, wt, value, pos


def iter_fields(buf):
    pos = 0
    while pos < len(buf):
        num, wt, value, pos = read_field(buf, pos)
        yield num, wt, value


def parse(buf):
    """All fields of a message as (number, wire_type, value); raises WireError if `buf` is not one."""
    return list(iter_fields(buf))


def try_parse(buf):
    try:
        return parse(buf)
    except WireError:
        return None


def to_signed64(v):
    return v - (1 << 64) if v >= 1 << 63 else v


def to_signed32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v >= 1 << 31 else v


def zigzag_decode(v):
    return (v >> 1) ^ -(v & 1)


def zigzag_encode(v):
    return (v << 1) ^ (v >> 63)


def _printable(s):
    return all(c.isprintable() or c in "\t\r\n" for c in s)


def decode_raw(buf, max_depth=8):
    """Best-effort typed view of a message with no schema: a list of (number, kind, value).

    A length-delimited field is shown as a string when it is printable UTF-8, else as a nested message when it
    parses as one, else as hex bytes. These are guesses (an ASCII string can parse as a message too); a schema
    settles them.
    """
    out = []
    for num, wt, v in parse(buf):
        if wt == VARINT:
            out.append((num, "varint", v))
        elif wt == I64:
            out.append((num, "fixed64", v))
        elif wt == I32:
            out.append((num, "fixed32", v))
        else:
            try:
                s = v.decode("utf-8")
                if v and _printable(s):
                    out.append((num, "string", s))
                    continue
            except UnicodeDecodeError:
                pass
            sub = try_parse(v) if max_depth > 0 and v else None
            if sub is not None:
                out.append((num, "message", decode_raw(v, max_depth - 1)))
            else:
                out.append((num, "bytes", v.hex()))
    return out


def format_raw(items, indent=0):
    """Text form of decode_raw() output, one field per line, like `protoc --decode_raw`."""
    pad = "  " * indent
    lines = []
    for num, kind, value in items:
        if kind == "message":
            lines.append(f"{pad}{num} {{")
            lines.append(format_raw(value, indent + 1))
            lines.append(f"{pad}}}")
        elif kind == "string":
            lines.append(f"{pad}{num}: {value!r}")
        elif kind == "varint":
            signed = to_signed64(value)
            extra = f"  (signed {signed}, zigzag {zigzag_decode(value)})" if signed < 0 or value > 1 else ""
            lines.append(f"{pad}{num}: {value}{extra}")
        elif kind == "fixed32":
            f = struct.unpack("<f", value.to_bytes(4, "little"))[0]
            lines.append(f"{pad}{num}: 0x{value:08x}  (float {f:g})")
        elif kind == "fixed64":
            d = struct.unpack("<d", value.to_bytes(8, "little"))[0]
            lines.append(f"{pad}{num}: 0x{value:016x}  (double {d:g})")
        else:
            lines.append(f"{pad}{num}: bytes {value}")
    return "\n".join(line for line in lines if line)


# Encoding helpers: build messages by hand (tests, server replies before a schema exists).

def key(num, wt):
    return encode_varint((num << 3) | wt)


def f_varint(num, v):
    return key(num, VARINT) + encode_varint(v)


def f_sint(num, v):
    return key(num, VARINT) + encode_varint(zigzag_encode(v))


def f_bytes(num, b):
    return key(num, LEN) + encode_varint(len(b)) + bytes(b)


def f_str(num, s):
    return f_bytes(num, s.encode("utf-8"))


def f_fixed32(num, v):
    return key(num, I32) + (v & 0xFFFFFFFF).to_bytes(4, "little")


def f_fixed64(num, v):
    return key(num, I64) + (v & (1 << 64) - 1).to_bytes(8, "little")


def f_float(num, x):
    return key(num, I32) + struct.pack("<f", x)


def f_double(num, x):
    return key(num, I64) + struct.pack("<d", x)
