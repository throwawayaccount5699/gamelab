"""The client's downloaded language tables, `Config/AutoGenConfigBytes/LanguageDb<LANG>.bytes` (LD-14).

Why: the decoded `igame.pkg` holds Chinese text only (`Unit.DisplayName`, `Fairy.DisplayName`, ...). The client
translates a Chinese source string at run time by looking it up in the language table it downloaded into its data
folder (`files/data/Config/AutoGenConfigBytes/` on Android). These files are not encrypted.

Format (MEASURED on LanguageDbCN/EN.bytes of Android 1.8.22 + patch 1463096; the field list KEY Int64, TEXT String
is READ IN CODE, `Src/Tools/AutoGenNativeConfig/LanguageDbENReader`; the layout below is measured, every row of
both files parses and both end exactly where the strings begin):
  header   u32 0 | u32 slot size (16) | u32 row count | u32 slot count            (little-endian throughout)
  slots    slot count x (i64 key, u32 row offset, u32 next slot or 0xFFFFFFFF)    hash index, not needed here
  rows     row count x (i64 KEY, u64 absolute offset of TEXT)
  strings  u16 byte length | UTF-8 bytes
Every language file has the same keys. The key of a translatable string is XXH64 (seed 0) of its Chinese UTF-8
bytes, read as a signed int64 (MEASURED: 163,362 of the 308,918 keys equal XXH64 of their own CN text; the other
keys are not plain-text hashes, ASSUMED to carry a context, and share CN text with a hashed key in some cases with a
different English text). So `translate(cn)` reads the row whose key is XXH64(cn), as the client's
`NativeConfig.ByStringID` does (ASSUMED: that lookup is native code; the hash is the measured match).
"""
import struct

_M = (1 << 64) - 1
_P1, _P2, _P3, _P4, _P5 = (11400714785074694791, 14029467366897019727, 1609587929392839161,
                           9650029242287828579, 2870177450012600261)


class LangDbError(ValueError):
    pass


def _rotl(x, r):
    return ((x << r) | (x >> (64 - r))) & _M


def _round(acc, lane):
    return (_rotl((acc + lane * _P2) & _M, 31) * _P1) & _M


def xxh64(data, seed=0):
    """XXH64 of `data` (bytes), unsigned. Pure Python: the stdlib has no xxHash."""
    n, p = len(data), 0
    if n >= 32:
        v = [(seed + _P1 + _P2) & _M, (seed + _P2) & _M, seed & _M, (seed - _P1) & _M]
        while p + 32 <= n:
            lanes = struct.unpack_from("<4Q", data, p)
            v = [_round(a, b) for a, b in zip(v, lanes)]
            p += 32
        h = (_rotl(v[0], 1) + _rotl(v[1], 7) + _rotl(v[2], 12) + _rotl(v[3], 18)) & _M
        for a in v:
            h = (((h ^ _round(0, a)) * _P1) + _P4) & _M
    else:
        h = (seed + _P5) & _M
    h = (h + n) & _M
    while p + 8 <= n:
        h = (_rotl(h ^ _round(0, struct.unpack_from("<Q", data, p)[0]), 27) * _P1 + _P4) & _M
        p += 8
    if p + 4 <= n:
        h = (_rotl(h ^ ((struct.unpack_from("<I", data, p)[0] * _P1) & _M), 23) * _P2 + _P3) & _M
        p += 4
    while p < n:
        h = (_rotl(h ^ ((data[p] * _P5) & _M), 11) * _P1) & _M
        p += 1
    h ^= h >> 33
    h = (h * _P2) & _M
    h ^= h >> 29
    h = (h * _P3) & _M
    return h ^ (h >> 32)


def text_key(cn):
    """The row key of a Chinese source string: XXH64 of its UTF-8 bytes as a signed int64."""
    h = xxh64(cn.encode("utf-8"))
    return h - (1 << 64) if h >> 63 else h


def parse(blob):
    """A LanguageDb<LANG>.bytes file -> {key: text}. Raises LangDbError on anything out of bounds."""
    try:
        zero, slot, count, slots = struct.unpack_from("<4I", blob, 0)
        if zero != 0 or slot != 16:
            raise LangDbError(f"header {zero}, {slot}: expected 0, 16")
        base = 16 + slots * slot
        strings = base + 16 * count  # texts follow the rows
        out = {}
        for i in range(count):
            key, off = struct.unpack_from("<qQ", blob, base + 16 * i)
            if not strings <= off <= len(blob) - 2:
                raise LangDbError(f"row {i}: text offset {off} outside the text area")
            size, = struct.unpack_from("<H", blob, off)
            if off + 2 + size > len(blob):
                raise LangDbError(f"row {i}: text at {off} runs past the end")
            out[key] = blob[off + 2:off + 2 + size].decode("utf-8")
    except (struct.error, UnicodeDecodeError) as e:
        raise LangDbError(str(e)) from e
    return out


def translate(table, cn):
    """The table's text for a Chinese source string, or None (not in the table, or empty there)."""
    if not cn:
        return None
    return table.get(text_key(cn)) or None


def build(rows, slots=None):
    """Inverse of parse() for tests: [(key, text)] -> file bytes (slot area zero-filled; parse does not read it)."""
    slots = len(rows) if slots is None else slots
    head = struct.pack("<4I", 0, 16, len(rows), slots) + bytes(16 * slots)
    strings, offs = b"", []
    start = len(head) + 16 * len(rows)
    for _, text in rows:
        offs.append(start + len(strings))
        raw = text.encode("utf-8")
        strings += struct.pack("<H", len(raw)) + raw
    return head + b"".join(struct.pack("<qQ", k, o) for (k, _), o in zip(rows, offs)) + strings
