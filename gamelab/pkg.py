"""The game's asset container: the `.jsone` configs and the `igame.pkg` script pack (LD-7).

Why: the game's Lua scripts, config tables and protobuf schemas ship only inside these (iOS 1.8.21). The layers
come from the imported notes (IMPORTED, docs/design.md "Imported work") and are
re-measured with this module over the whole pack (LD-7). Decoding is allowed by maintainer decision
(docs/design.md, "Imported work"). The key is never in this repository: callers pass it in, and tools read it
from WORK/keys/.

Layers, outermost first (all integers u32 little-endian):
  entry      FF FF FF FF | plaintext size | Blowfish-ECB ciphertext. The game's Blowfish reads each 32-bit half
             of a block little-endian, standard Blowfish reads big-endian, so each 4-byte word is byte-swapped
             before and after the cipher.
  container  header size | "#$" | n + build path | n + hash (16 hex chars) | payload size | LZ4 block (no frame)
  index      igame.pkg.bin, not encrypted: size | LZ4 block -> unknown | count | count x (n + name, size, offset)
"""
import struct
from array import array

import lz4.block
from cryptography.hazmat.decrepit.ciphers.algorithms import Blowfish
from cryptography.hazmat.primitives.ciphers import Cipher, modes

MAGIC = b"\xff\xff\xff\xff"
CONTAINER_MAGIC = b"#$"


class PkgError(ValueError):
    pass


def swap_words(data):
    """Reverse the bytes of every 4-byte word (len(data) must be a multiple of 4)."""
    words = array("I", data)
    words.byteswap()
    return words.tobytes()


def decrypt(blob, key):
    """An encrypted entry (.jsone file or igame.pkg slice) -> its plaintext container."""
    if blob[:4] != MAGIC:
        raise PkgError(f"no FF FF FF FF header (starts {blob[:4].hex()})")
    size, = struct.unpack_from("<I", blob, 4)
    body = blob[8:]
    if len(body) % 8 or size > len(body):
        raise PkgError(f"{len(body)} ciphertext bytes cannot hold {size} plaintext bytes in 8-byte blocks")
    d = Cipher(Blowfish(key), modes.ECB()).decryptor()
    return swap_words(d.update(swap_words(body)) + d.finalize())[:size]


def unpack(plain):
    """A plaintext container -> (build path, hash, payload). Raises PkgError unless every header field adds up."""
    try:
        header, magic, n = struct.unpack_from("<I2sI", plain, 0)
        if magic != CONTAINER_MAGIC:
            raise PkgError(f"container magic {magic!r}, expected {CONTAINER_MAGIC!r}")
        path = plain[10:10 + n]
        p = 10 + n
        n, = struct.unpack_from("<I", plain, p)
        digest = plain[p + 4:p + 4 + n]
        p += 4 + n
        if header != p - 4:
            raise PkgError(f"container header size {header}, fields add up to {p - 4}")
        size, = struct.unpack_from("<I", plain, p)
        payload = lz4.block.decompress(plain[p + 4:], uncompressed_size=size)
        path, digest = path.decode("utf-8"), digest.decode("ascii")
    except (struct.error, lz4.block.LZ4BlockError, UnicodeDecodeError) as e:
        raise PkgError(f"container: {e}") from e
    if len(payload) != size:
        raise PkgError(f"payload is {len(payload)} bytes, header says {size}")
    return path, digest, payload


def decode(blob, key):
    """Encrypted entry -> (build path, hash, payload)."""
    return unpack(decrypt(blob, key))


def read_index(blob):
    """igame.pkg.bin -> (unknown header field, [(name, offset, size)]). Raises PkgError on any leftover byte."""
    try:
        size, = struct.unpack_from("<I", blob, 0)
        index = lz4.block.decompress(blob[4:], uncompressed_size=size)
        unknown, count = struct.unpack_from("<II", index, 0)
        entries, p = [], 8
        for _ in range(count):
            n, = struct.unpack_from("<I", index, p)
            name = index[p + 4:p + 4 + n].decode("utf-8")
            length, offset = struct.unpack_from("<II", index, p + 4 + n)
            entries.append((name, offset, length))
            p += 12 + n
    except (struct.error, lz4.block.LZ4BlockError, UnicodeDecodeError) as e:
        raise PkgError(f"index: {e}") from e
    if p != len(index):
        raise PkgError(f"index: {len(index) - p} bytes left after {count} entries")
    return unknown, entries
