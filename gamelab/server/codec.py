"""The game's message body: flag byte, AES, signature, zlib, then a `cs.Up` / `cs.Dn` envelope.

Why: requests are routed by the oneof numbers inside the protobuf (module, then action), not by a header ID, and
every request of 16 bytes or more is AES-encrypted (docs/protocol/transport.md). Evidence:

- flag bits: `ParseFlag`, game_base 11023-11120. READ IN CODE. 0x04 set with 0x02 clear is a response, both set
  is a push.
- receive order (AES, then signature, then zlib): `PerformMsg`, game_base 13481-13581. READ IN CODE.
- AES-128-ECB over the whole 16-byte blocks only, short tail in clear, fixed key: LD-9. READ IN CODE; MEASURED (1 run,
  `tools.fetch_records check`): 390 of 390 captured requests re-emitted byte-identical (transport.md, "Sending as the client").
- envelopes `cs.Up {1 cliSeq, 2 svrSeq, <module> = Up_Union}` and `cs.Dn {1 cliSeq, 2 svrSeq, 3 svrMs, 4 error,
  5 extra, <module> = Dn_Union}`: schemas (LD-3). Module fields start at 11 (`conn`), so 1-5 are never a module.

Replies go out with the AES bit clear, so the server needs no key to answer (transport.md).
"""
import hashlib
import zlib

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from gamelab import wire
from gamelab.paths import work_dir

COMPRESSED, SIGNED, ENCRYPTED, CONTROL = 0x01, 0x10, 0x20, 0x08
KIND_RESPONSE = 0x04
SIGN_LEN = 32
ENVELOPE_FIELDS = range(1, 6)  # cliSeq, svrSeq, svrMs, error, extra; oneof modules start at 11


class CodecError(ValueError):
    pass


def request_key():
    """The client's request key from WORK/keys/request.key (LD-9). None if absent: then only short or clear
    requests can be read."""
    path = work_dir("keys") / "request.key"
    return path.read_bytes().strip() if path.is_file() else None


def sign_key():
    """The message signing key from WORK/keys/sign.key (LD-10). None if absent: then signed conn replies cannot
    be produced."""
    path = work_dir("keys") / "sign.key"
    return path.read_bytes().strip() if path.is_file() else None


def sign(body, token, key):
    """The 32-char signature the client checks on conn replies (LD-10, `igame::Sign::getSign`):
    md5_hex( md5_hex(body)[:-1] + key + token[:-1] ). body and key are bytes; token is bytes (the iToken the
    server issued, or the platform app token). The last character of the body hash and of the token is dropped,
    exactly as the client does. Returns the signature as 32 ASCII bytes."""
    token = token.encode() if isinstance(token, str) else token
    inner = hashlib.md5(body).hexdigest().encode()[:-1]
    return hashlib.md5(inner + key + token[:-1]).hexdigest().encode()


def _ecb(key, data, decrypt):
    c = Cipher(algorithms.AES(key), modes.ECB())
    op = c.decryptor() if decrypt else c.encryptor()
    whole = len(data) - len(data) % 16
    return op.update(data[:whole]) + op.finalize() + data[whole:]


def encrypt(key, data):
    """What the client does: whole blocks encrypted, tail in clear. Used by tests."""
    return _ecb(key, data, decrypt=False)


def open_body(body, key):
    """Flag byte, AES, signature, zlib -> (flag, sign, protobuf bytes). Same layout both ways: server replies and
    pushes are AES-encrypted with the same key as requests (MEASURED, 1 capture: 75 of 75 server frames)."""
    if not body:
        raise CodecError("empty body")
    flag, data = body[0], body[1:]
    if flag & ENCRYPTED:
        if len(data) >= 16 and key is None:
            raise CodecError(f"encrypted frame but no key in {work_dir('keys') / 'request.key'} (LD-9)")
        data = _ecb(key, data, decrypt=True) if key else data
    sign = b""
    if flag & SIGNED:
        sign, data = data[:SIGN_LEN], data[SIGN_LEN:]
    if flag & COMPRESSED:
        try:
            data = zlib.decompress(data)
        except zlib.error as e:  # a damaged or misread frame: the caller counts it as not decoded
            raise CodecError(f"zlib: {e}") from e
    return flag, sign, data


def decode_request(body, key):
    """One frame body from the client -> dict(flag, cliSeq, svrSeq, id "module/action", payload, sign).

    payload is the action's value as gamelab.wire.parse gives it: bytes for a message, int for a scalar action
    such as `mail.read` (uint32)."""
    flag, sign, data = open_body(body, key)
    out = {"flag": flag, "cliSeq": 0, "svrSeq": 0, "id": None, "payload": b"", "sign": sign}
    if flag & CONTROL:
        out["id"] = "control"
        out["payload"] = data
        return out
    try:
        for num, wt, val in wire.parse(data):
            if num == 1:
                out["cliSeq"] = val
            elif num == 2:
                out["svrSeq"] = val
            elif wt == 2 and num not in ENVELOPE_FIELDS:
                inner = wire.parse(val)
                if len(inner) != 1:
                    raise CodecError(f"module {num}: Up_Union should hold one action, got {inner}")
                out["id"] = f"{num}/{inner[0][0]}"
                out["payload"] = inner[0][2]
    except wire.WireError as e:
        raise CodecError(f"cs.Up does not parse: {e}") from e
    if out["id"] is None:
        # a cs.Dn refusal has only `error` (field 4, errorx.Dn_Error) and no reply (MEASURED, 1 capture)
        err = [v for n, wt, v in wire.parse(data) if n == 4 and wt == 2]
        if not err:
            raise CodecError("cs.Up has no request")
        out["id"], out["payload"] = "error", err[0]
    return out


UNKNOWN_REQUEST = 1002  # errorx.Code.UnknownRequest (schemas, LD-3)


def encode_error(cli_seq, svr_seq, svr_ms, code, msg="", sign_token=None, sign_key=None):
    """A `cs.Dn` refusal, flag byte included, in clear: cliSeq, svrSeq, svrMs and `error` (field 4,
    `errorx.Dn_Error {1 code, 2 args, 3 msg}`) with no reply body, the shape of the one refusal recorded
    (MEASURED). The client then drops the pending request, gives the reply to its callback and, unless
    the callback handles it, calls HandleErrorCode(code) (READ IN CODE, game_base 13780-13900). A refusal of a
    signProto request is signed like its reply would be (sign_token, sign_key), or the client rejects it (LD-10)."""
    err = wire.f_varint(1, code) + (wire.f_str(3, msg) if msg else b"")
    dn = wire.f_varint(1, cli_seq) + wire.f_varint(2, svr_seq) + wire.f_varint(3, svr_ms) + wire.f_bytes(4, err)
    if sign_token is None:
        return bytes([KIND_RESPONSE]) + dn
    return bytes([KIND_RESPONSE | SIGNED]) + sign(dn, sign_token, sign_key) + dn


def encode_reply(msg_id, payload, cli_seq, svr_seq, svr_ms, sign_token=None, sign_key=None):
    """A `cs.Dn` response body, flag byte included, in clear. msg_id is "module/action" from messages.md;
    payload is the Dn_* message (bytes) or an int for a scalar action (varint; zigzag/fixed types not handled).

    With sign_token (and sign_key), the reply is signed the way the client checks it (LD-10): flag 0x10 and the
    32-character `sign(cs.Dn bytes, sign_token, sign_key)` in front of the protobuf. The real server sends these
    as `0x34` (encrypted too); clear `0x14` is our choice (transport.md, "Replies need no key").

    A refusal is encode_error. shortcut: never sets `extra`."""
    module, action = (int(x) for x in msg_id.split("/"))
    dn = (wire.f_varint(1, cli_seq) + wire.f_varint(2, svr_seq) + wire.f_varint(3, svr_ms)
          + wire.f_bytes(module, (wire.f_varint if isinstance(payload, int) else wire.f_bytes)(action, payload)))
    if sign_token is None:
        return bytes([KIND_RESPONSE]) + dn
    return bytes([KIND_RESPONSE | SIGNED]) + sign(dn, sign_token, sign_key) + dn
