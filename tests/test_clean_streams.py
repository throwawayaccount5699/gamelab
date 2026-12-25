"""tools/clean_streams.py: login tokens leave a stream, nothing else does (ENV-9).

The frames are built by hand with a made-up key and made-up tokens. RealDataTest reads the work folder and skips
without it; it asserts counts and equalities, and its messages hold no value and no folder name."""
import base64
import contextlib
import hashlib
import importlib
import io
import json
import shutil
import struct
import tempfile
import unittest
import urllib.parse
import zlib
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab import packs, paths, wire
from gamelab.framing import FrameError, Framing
from gamelab.server import codec
from tests import clean_streams_readers
from tools import clean_streams as cs

KEY = b"0123456789abcdef"
TOKEN, OTHER = b"made-up/platform+token \"1\"", b"made-up-session-token-2"
SIG = b"5" * 32
REQUEST, NOTIFY, REPLY, PUSH = 0x00, 0x02, 0x04, 0x06
f_bytes, f_varint = wire.f_bytes, wire.f_varint


def frame(data, flag=REQUEST | codec.SIGNED | codec.ENCRYPTED):
    """One frame body as the game sends it: zlib, signature, AES, each when the flag says so."""
    data = zlib.compress(data) if flag & codec.COMPRESSED else data
    data = SIG + data if flag & codec.SIGNED else data
    return bytes([flag]) + (codec.encrypt(KEY, data) if flag & codec.ENCRYPTED else data)


def stream(*bodies):
    return b"".join(struct.pack(">I", len(b)) + b for b in bodies)


def bodies(data):
    return [b for _, b in Framing("len:u32be").feed(data)]


def message(path, value, seq=7, before=b"", after=b""):
    """An envelope with `value` at `path`, other fields on both sides of it at every level."""
    data = before + f_bytes(path[-1], value) + after
    for num in reversed(path[:-1]):
        data = f_bytes(num, data)
    return f_varint(1, seq) + data + f_varint(2, 9)


def sdk_login(token=TOKEN):
    return message((11, 1, 3), token, 1, f_varint(1, 5) + f_bytes(2, b"app-user"), f_bytes(4, b"device"))


def login(token=OTHER):
    return message((11, 12, 4), token, 2, f_varint(1, 5), f_varint(9, 1))


def reconnect(token=OTHER):
    return message((11, 10, 6), token, 3, f_varint(1, 5), f_bytes(7, b"1.2.3"))


def aoi_login(token=OTHER):
    """What ed.CrowdManager:ReconnectMsg fills: uid, appID, appUID, iToken, hostUrl of aoi.Up_Login."""
    return message((10, 4), token, 1, f_varint(1, 5) + f_varint(2, 6) + f_bytes(3, b"app-user"), f_varint(5, 1))


OTHER_REQUEST = message((1005, 3), b"\x08\x01", 4)


class Case(unittest.TestCase):
    def cleaned(self, data, direction="up", key=KEY, fields=None, blanked=False):
        """clean(), with the properties that hold for every stream."""
        new, values = cs.clean(data, direction, key)
        self.assertEqual(cs.clean(data, direction, key), (new, values))
        self.assertEqual(cs.clean(new, direction, key), (new, []))
        if fields is not None:
            self.assertEqual(len(values), fields)
        if values:
            old_bodies, new_bodies = bodies(data), bodies(new)
            self.assertEqual(len(old_bodies), len(new_bodies))
            texts = [new, *(codec.open_body(b, key)[2] for b in new_bodies)]
            self.assertFalse([1 for v in values for t in texts if v in t])
            for old, body in zip(old_bodies, new_bodies):
                self.assertEqual(old[0] & ~codec.COMPRESSED, body[0] & ~codec.COMPRESSED)
                self.assertEqual(codec.open_body(old, key)[1], codec.open_body(body, key)[1])  # the signature
        elif blanked:
            self.assertEqual(len(new), len(data))
        else:
            self.assertEqual(new, data)
        return new, values

    def refused(self, data, direction="up", key=KEY):
        with self.assertRaises(cs.Unsure) as caught:
            cs.clean(data, direction, key)
        for value in (TOKEN, OTHER):
            self.assertNotIn(value.decode(), str(caught.exception))
        return str(caught.exception)


class AcceptTest(Case):
    def test_three_up_messages_and_a_later_request(self):
        later = frame(OTHER_REQUEST)
        new, values = self.cleaned(stream(frame(sdk_login()), frame(login()), frame(reconnect()), later))
        self.assertEqual(values, [TOKEN, OTHER, OTHER])
        got = bodies(new)
        self.assertEqual(got[3], later)
        for body, want in zip(got, (sdk_login(b""), login(b""), reconnect(b""))):
            self.assertEqual(codec.open_body(body, KEY), (0x30, SIG, want))  # cliSeq and all other fields as before

    def test_sdk_reply_cleaned_and_login_reply_untouched(self):
        after = frame(message((11, 12, 2), b"user", 2), REPLY | 0x30)
        new, values = self.cleaned(stream(frame(message((11, 1, 2), OTHER), REPLY | 0x30), after), "dn")
        self.assertEqual((values, bodies(new)[1]), ([OTHER], after))
        self.assertEqual(codec.open_body(bodies(new)[0], KEY)[2], message((11, 1, 2), b""))

    def test_world_map_login_in_clear(self):
        """Also its reconnect, which sends the same message (test_every_token_field_has_a_rule: it is the only one)."""
        beat = frame(f_varint(1, 2) + f_bytes(11, b""), REQUEST)
        note = frame(f_bytes(10, f_bytes(4, b"no token")), NOTIFY)  # member 10 of another envelope
        for key in (KEY, None):
            new, values = self.cleaned(stream(frame(aoi_login(), REQUEST), beat, note), key=key)
            self.assertEqual((values, bodies(new)), ([OTHER], [frame(aoi_login(b""), REQUEST), beat, note]))

    def test_world_map_reconnect_later_in_the_stream(self):
        beat = frame(f_varint(1, 2) + f_bytes(11, b""), REQUEST)
        new, _ = self.cleaned(stream(beat, frame(aoi_login(), REQUEST)), fields=1)
        self.assertEqual(bodies(new), [beat, frame(aoi_login(b""), REQUEST)])

    def test_token_in_a_cached_reply(self):
        """conn.Dn_CachedMsg {type, bin}: a whole cs.Dn for type 1, a push.Push for type 2 (member 11 is a number)."""
        def reconnected(token):
            replies = [f_varint(1, 1) + f_bytes(2, message((11, 1, 2), token)),
                       f_varint(1, 1) + f_bytes(2, OTHER_REQUEST),
                       f_varint(1, 2) + f_bytes(2, f_varint(11, 77) + f_bytes(22, b"\x08\x01"))]
            return f_varint(1, 3) + f_bytes(11, f_bytes(10, b"".join(f_bytes(2, r) for r in replies) + f_varint(3, 1)))
        new, values = self.cleaned(stream(frame(reconnected(OTHER), REPLY | 0x30)), "dn")
        self.assertEqual(values, [OTHER])
        self.assertEqual(codec.open_body(bodies(new)[0], KEY), (REPLY | 0x30, SIG, reconnected(b"")))
        self.cleaned(stream(frame(reconnected(b""), REPLY | 0x30)), "dn", fields=0)

    def test_risk_member_still_set(self):
        from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
        file = descriptor_pb2.FileDescriptorProto(name="made_up.proto", package="t", syntax="proto3")
        risk = file.message_type.add(name="Risk")
        risk.oneof_decl.add(name="body")
        risk.field.add(name="token", number=2, type=9, label=1, oneof_index=0)
        up = file.message_type.add(name="Up")
        up.oneof_decl.add(name="req")
        up.field.add(name="risk", number=1153, type=11, type_name=".t.Risk", label=1, oneof_index=0)
        pool = descriptor_pool.DescriptorPool()
        pool.Add(file)
        new, _ = self.cleaned(stream(frame(message((1153, 2), TOKEN))), fields=1)
        got = message_factory.GetMessageClass(pool.FindMessageTypeByName("t.Up")).FromString(
            codec.open_body(bodies(new)[0], KEY)[2])
        self.assertEqual((got.WhichOneof("req"), got.risk.WhichOneof("body"), got.risk.token), ("risk", "token", ""))

    def test_push_with_the_reply_path_untouched(self):
        self.cleaned(stream(frame(message((11, 1, 2), OTHER), PUSH | 0x30)), "dn", fields=0)

    def test_paths_of_the_other_direction_untouched(self):
        self.cleaned(stream(frame(message((11, 1, 2), OTHER))), "up", fields=0)
        for path in ((11, 1, 3), (11, 12, 4), (11, 10, 6), (10, 4), (1153, 2)):
            self.cleaned(stream(frame(message(path, OTHER), REPLY | 0x30)), "dn", fields=0)

    def test_control_frame_untouched(self):
        self.cleaned(stream(frame(sdk_login(), codec.CONTROL), frame(b"\xff", codec.CONTROL)), fields=0)

    def test_field_twice_and_two_members(self):
        twice = f_bytes(11, f_bytes(1, f_bytes(3, TOKEN) + f_bytes(3, OTHER)) + f_bytes(12, f_bytes(4, OTHER)))
        new, values = self.cleaned(stream(frame(twice + sdk_login())))
        self.assertEqual(values, [TOKEN, OTHER, OTHER, TOKEN])
        want = f_bytes(11, f_bytes(1, f_bytes(3, b"") * 2) + f_bytes(12, f_bytes(4, b""))) + sdk_login(b"")
        self.assertEqual(codec.open_body(bodies(new)[0], KEY)[2], want)

    def test_empty_field_byte_identical(self):
        self.cleaned(stream(frame(sdk_login(b""))), fields=0)
        long_form = f_bytes(11, f_bytes(1, wire.key(3, wire.LEN) + b"\x80\x00"))  # a length of 0 in two bytes
        self.cleaned(stream(frame(long_form)), fields=0)

    def test_other_fields_keep_an_unusual_encoding(self):
        odd = wire.key(1, wire.VARINT) + b"\x85\x00"  # 5 in two bytes
        new, _ = self.cleaned(stream(frame(odd + f_bytes(11, f_bytes(1, odd + f_bytes(3, TOKEN))))), fields=1)
        self.assertEqual(codec.open_body(bodies(new)[0], KEY)[2],
                         odd + f_bytes(11, f_bytes(1, odd + f_bytes(3, b""))))

    def test_compressed_frame_comes_out_uncompressed(self):
        copied = frame(OTHER_REQUEST, 0x31)
        new, _ = self.cleaned(stream(frame(sdk_login(), 0x31), copied), fields=1)
        self.assertEqual(codec.open_body(bodies(new)[0], KEY), (0x30, SIG, sdk_login(b"")))
        self.assertEqual(bodies(new)[1], copied)

    def test_frame_that_falls_below_a_block(self):
        new, _ = self.cleaned(stream(frame(f_bytes(10, f_bytes(4, TOKEN)), codec.ENCRYPTED)), fields=1)
        self.assertEqual(bodies(new), [bytes([codec.ENCRYPTED]) + f_bytes(10, f_bytes(4, b""))])

    def test_short_encrypted_frame_needs_no_key(self):
        self.cleaned(stream(frame(f_bytes(10, f_bytes(4, b"secret")), codec.ENCRYPTED)), key=None, fields=1)

    def test_token_as_the_only_field(self):
        new, _ = self.cleaned(stream(frame(f_bytes(11, f_bytes(1, f_bytes(3, TOKEN))))), fields=1)
        self.assertEqual(codec.open_body(bodies(new)[0], KEY)[2], f_bytes(11, f_bytes(1, f_bytes(3, b""))))

    def test_empty_file(self):
        self.cleaned(b"", key=None, fields=0)


HEAD = b"POST /a HTTP/1.1\r\nHost: x\r\nContent-Length: 40\r\n\r\n"
REPLY_HEAD = b"HTTP/1.1 200 OK\r\nContent-Length: 40\r\n\r\n"
BODY = bytes((i * 197 + 91) % 256 for i in range(400)) + TOKEN


class BlankTest(Case):
    """A file that is not a game stream: same length, and only what a reader of it uses."""

    def kept(self, data, keep):
        for direction in ("up", "dn"):
            new, _ = self.cleaned(data, direction, key=None, fields=0, blanked=True)
            self.assertEqual(new, data[:keep] + b"\xff" * (len(data) - keep))
            self.assertEqual(self.cleaned(new, direction, fields=0)[0], new)  # already blanked: as it is

    def test_http_body_filled_and_head_kept(self):
        self.kept(HEAD + BODY, len(HEAD))
        self.kept(HEAD, len(HEAD))
        self.kept(REPLY_HEAD + BODY, len(REPLY_HEAD))

    def test_second_request_filled(self):
        self.kept(HEAD + b"x" * 40 + HEAD + BODY, len(HEAD))

    def test_head_without_a_blank_line(self):
        for first in (b"GET /a HTTP/1.1\r\n", b"GET /a HTTP/1.1\n"):
            self.kept(first + b"Host: x\r\nAuthorization: " + TOKEN, len(first))
        self.kept(b"GET /a?token=" + TOKEN, 4)
        self.kept(b"GET ", 4)

    def test_first_blank_line_of_either_kind(self):
        for first, second in ((b"\n\n", b"\r\n\r\n"), (b"\r\n\r\n", b"\n\n"), (b"\n\r\n", b"\n\n")):
            head = b"POST /a HTTP/1.1\nHost: x" + first
            self.kept(head + b"token=" + TOKEN + second + BODY, len(head))

    def test_query_of_the_target_filled(self):
        """The path, the `?` and the rest of the head stay, so that the head still parses."""
        from tools.plain_streams import _head
        query = b"app_token=" + OTHER + b"&a=b?c"
        for before, after in ((b"GET /x.codee?", b" HTTP/1.1\r\nHost: x?y\r\n\r\n"), (b"GET /x?", b" HTTP/1.1\n\n"),
                              (b"GET /x?", b" HTTP/1.1\r\n"), (b"GET /x?", b"\r\n"), (b"GET /x?a b", b" HTTP/1.1\r\n\r\n")):
            new, _ = self.cleaned(before + query + after, key=None, fields=0, blanked=True)
            start = before.index(b"?") + 1
            self.assertEqual(new, before[:start] + b"\xff" * (len(before) - start + len(query)) + after)
        new, _ = self.cleaned(b"GET /x.codee?" + query + b" HTTP/1.1\r\nHost: x\r\n\r\n", key=None, blanked=True)
        method, target, headers = _head(new)
        self.assertEqual((method, target.split("?")[0], headers), ("GET", "/x.codee", {"host": "x"}))
        for head in (b"GET /x HTTP/1.1\r\nReferer: a?b\r\n\r\n", b"HTTP/1.1 200 why?yes\r\n\r\n", b"GET /x? HTTP/1.1\r\n\r\n"):
            self.kept(head, len(head))

    def test_every_http_token(self):
        from tools.capture_coverage import HTTP_TOKENS
        for token in HTTP_TOKENS:
            self.kept(token + BODY.replace(b"\n", b""), len(token))

    def test_tls_and_other_protocols(self):
        for first in (0x14, 0x15, 0x16, 0x17):
            self.kept(bytes([first, 3, 1]) + BODY, 2)
        self.kept(b"\x18\x03\x01" + BODY, 0)
        self.kept(b"\x16\x04\x01" + BODY, 0)
        self.kept(b"\xf0" + BODY, 0)

    def test_files_shorter_than_a_header(self):
        for data, keep in ((b"\x16", 0), (b"\x16\x03", 2), (b"\x16\x03\x01", 2), (b"G", 0), (b"GE", 0), (b"GET", 0),
                           (b"\xf0", 0), (b"\xf0\0", 0), (b"\xf0\0\0", 0)):
            self.kept(data, keep)

    def test_a_game_stream_is_not_blanked(self):
        self.cleaned(stream(frame(OTHER_REQUEST), frame(b"GET / HTTP/1.1\r\n\r\n", codec.CONTROL)), fields=0)


class NameTest(Case):
    def test_side_ignores_case(self):
        for name, want in (("1_up.bin", "up"), ("a/2_UP.BIN", "up"), ("3_Dn.Bin", "dn"), ("1_up.bin.bak", None),
                           ("up.bin", None), ("1_up.txt", None)):
            self.assertEqual(cs.side(name), want)

    def test_disguised(self):
        """Every kind of game stream, whole or cut after its first frame."""
        for first in (frame(sdk_login()), frame(aoi_login(), REQUEST), frame(OTHER_REQUEST, 0x31),
                      frame(message((11, 1, 2), OTHER), REPLY | 0x30), frame(OTHER_REQUEST, PUSH | 0x20),
                      frame(b"", codec.CONTROL)):
            for rest in (b"", frame(login()), b"\0", b"\0\0\1\0cut", b"\xff" * 40):
                self.assertIs(cs.disguised(stream(first) + rest, KEY), True)
        self.assertIs(cs.disguised(stream(frame(sdk_login())), None), True)  # nobody can tell: it must not travel

    def test_not_disguised(self):
        login_frame = frame(sdk_login())
        for data in (b"", b"\0", b"\0\0\0\0", b"\0\0\0\0abc", b"{}", b'{"a": [1, 2]}', b"\x1f\x8b\x08\0abcdefgh",
                     b"SQLite format 3\0", b"\0\0\0\x09short", HEAD + BODY, b"\xff" * 60, BODY,
                     stream(b"\xc0" + sdk_login()), stream(b"\0\xff\xff"), stream(b"\0"),
                     stream(bytes([codec.COMPRESSED]) + b"no zlib"), b"\0\0\1\0" + bytes([codec.COMPRESSED]) + b"no zlib",
                     b"\0\0\1\0" + bytes([codec.CONTROL]) + b"abc", b"\0\0\1\0\0", b"\0\0\1\0\0\xff\xff",
                     b"\0\0\1\0\0" + wire.key(2001, wire.LEN) + b"\1a", b"\0\0\1\0\0" + wire.key(1, wire.SGROUP) + b"abc",
                     b"\0\0\0\x20\0" + wire.key(11, wire.LEN) + b"\x30abc",  # longer than its frame
                     b"\xa1\xb2\xc3", b"\x0a\x0d\x0a\x0d" + bytes(20)):
            self.assertIs(cs.disguised(data, KEY), False)
        self.assertIs(cs.disguised(stream(login_frame), b"short"), False)
        self.assertIs(cs.disguised(stream(login_frame)[:-1], b"short"), False)

    def test_disguised_when_the_first_frame_is_cut(self):
        """As soon as a field of the message can be read; before that there is nothing to read, so no token either."""
        def told(first, key=KEY):
            whole = stream(first)
            return [cs.disguised(whole[:n], key) for n in range(len(whole))]
        head = 4 + 1  # length and flag byte
        signed = frame(sdk_login())
        block = head + len(SIG) + 16
        self.assertLess(16, sdk_login().index(TOKEN))  # the first block of the message ends before the token
        self.assertEqual(told(signed), [n >= block for n in range(4 + len(signed))])
        plain = frame(aoi_login(), REQUEST)
        self.assertEqual(told(plain), [n >= head + 2 for n in range(4 + len(plain))])  # cliSeq is 2 bytes
        self.assertEqual(told(frame(aoi_login(), codec.ENCRYPTED)),
                         [n >= head + 16 for n in range(4 + len(plain))])
        only = frame(f_bytes(11, f_bytes(1, f_bytes(3, TOKEN))), REQUEST)
        self.assertEqual(told(only), [n >= head + 2 for n in range(4 + len(only))])
        self.assertEqual(told(signed, None), [n >= head for n in range(4 + len(signed))])  # nobody can tell
        for flag in (0x31, codec.COMPRESSED):  # as far as it inflates
            packed = told(frame(sdk_login(), flag))
            self.assertEqual(packed, sorted(packed))
            self.assertTrue(packed[-1] and packed[-len(TOKEN)])

    def test_disguised_when_the_end_of_the_first_frame_is_damaged(self):
        """The file has its full length, but from some byte of its first frame on it holds zeros (space reserved, copy
        interrupted) or ones. Told wherever the undamaged bytes give the first field's tag and number."""
        def readable(first, n):
            """What the first `n` bytes of the frame body `first` give a reader who has the key."""
            flag = first[0]
            clear = codec.open_body(bytes([flag & codec.ENCRYPTED]) + first[1:], KEY)[2]
            whole = len(clear) // 16 * 16 if flag & codec.ENCRYPTED else 0
            rest = clear[:(n - 1) // 16 * 16 if n - 1 < whole else n - 1]
            rest = rest[len(SIG):] if flag & codec.SIGNED else rest
            return zlib.decompressobj().decompress(rest) if flag & codec.COMPRESSED else rest

        def field(data):
            try:
                tag, at = wire.read_varint(data, 0)
                wire.read_varint(data, at)  # every first field here is a number or has a length
            except wire.WireError:
                return False
            return True
        noise = b"".join(hashlib.sha256(bytes([n])).hexdigest().encode() for n in range(8))
        messages = [(sdk_login(), 0), (login(), 0), (reconnect(), 0), (aoi_login(), 0),
                    (message((11, 1, 2), OTHER), REPLY), (f_bytes(11, f_bytes(1, f_bytes(3, TOKEN))), 0),
                    (sdk_login(TOKEN + noise), 0)]
        with_token = 0
        for plain, kind in messages:
            for bits in range(8):
                flag = kind | sum(b for n, b in enumerate((codec.COMPRESSED, codec.SIGNED, codec.ENCRYPTED))
                                  if bits >> n & 1)
                first = frame(plain, flag)
                for n in range(1, len(first)):
                    left = readable(first, n)
                    token = TOKEN in left or OTHER in left
                    with_token += token
                    for fill in (b"\0", b"\xff"):
                        data = stream(first[:n] + fill * (len(first) - n))
                        for rest in (b"", bytes(40), stream(frame(login()))):
                            told = cs.disguised(data + rest, KEY)
                            self.assertIsInstance(told, bool)
                            if field(left) or token:
                                self.assertTrue(told, (flag, n, len(first)))
                            elif not flag & (codec.COMPRESSED | codec.ENCRYPTED) and not left and fill == b"\0":
                                self.assertFalse(told, (flag, n, len(first)))  # nothing of the message is there
        self.assertGreater(with_token, 100)

    def test_recorded_captures(self):
        for magic in ("a1b2c3d4", "d4c3b2a1", "a1b23c4d", "4d3cb2a1", "0a0d0d0a"):
            for rest in (b"", bytes(20), stream(frame(sdk_login()))):
                for key in (KEY, None):
                    self.assertIs(cs.disguised(bytes.fromhex(magic) + rest, key), True)

    def test_disguised_never_raises(self):
        noise = b"".join(hashlib.sha256(bytes([n])).digest() for n in range(256))
        for flag in range(256):
            for size in (1, 2, 17, 40, 300, 1 << 24):
                for n in (0, 1, 15, 16, 31, 32, 33, 48, 90):
                    data = struct.pack(">I", size) + bytes([flag]) + noise[flag * 8:flag * 8 + n]
                    for key in (KEY, None, b"", b"short"):
                        self.assertIsInstance(cs.disguised(data, key), bool)


class RefuseTest(Case):
    def test_cut_inside_a_frame(self):
        whole = stream(frame(sdk_login()), frame(login()))
        for cut in (whole[:-1], whole[:-len(frame(login())) - 1], whole[:20], whole[:3], whole[:1]):
            self.assertIn("cut", self.refused(cut))

    def test_first_header_implausible_is_blanked_and_a_later_one_refused(self):
        bad = b"\x7f\xff\xff\xff" + b"x" * 50
        self.assertEqual(self.cleaned(bad, fields=0, blanked=True)[0], b"\xff" * len(bad))
        self.assertIn("later frame header", self.refused(stream(frame(sdk_login())) + bad))

    def test_later_frame_that_does_not_open(self):
        self.refused(stream(frame(sdk_login()), bytes([codec.COMPRESSED]) + b"no zlib"))

    def test_no_key_or_a_bad_one(self):
        self.assertIn("request.key", self.refused(stream(frame(sdk_login())), key=None))
        self.refused(stream(frame(sdk_login())), key=b"short")

    def test_zero_length_body(self):
        self.refused(stream(frame(sdk_login()), b""))

    def test_frame_that_is_not_wire(self):
        self.refused(stream(frame(b"\xff\xff")))
        self.refused(stream(frame(f_bytes(11, f_bytes(1, b"\xff\xff")))))
        self.refused(stream(frame(b"\xff\xff", REPLY)), "dn")

    def test_kinds_that_the_direction_does_not_have(self):
        for direction, flags in (("up", (0x04, 0x06)), ("dn", (0x00, 0x02))):
            for flag in flags:
                self.assertIn("kind", self.refused(stream(frame(OTHER_REQUEST, flag)), direction))

    def test_unknown_direction(self):
        with self.assertRaises(ValueError):
            cs.clean(b"", "down", KEY)


class Folder(Case):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve() / "base"
        self.streams = "afk-work/captures/streams/one/"
        self.found = {}

    def put(self, rel, data):
        path = self.base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.found[rel] = path

    def game(self):
        self.put(self.streams + "001_10.0.0.1.5-10.0.0.2.900_up.bin", stream(frame(sdk_login()), frame(login())))
        self.put(self.streams + "001_10.0.0.1.5-10.0.0.2.900_dn.bin",
                 stream(frame(message((11, 1, 2), OTHER), REPLY | 0x30)))


class CheckTest(Folder):
    def check(self):
        return cs.check(self.found, KEY)

    def test_counts(self):
        self.game()
        self.put("afk-work/modes/a.json", b"{}")
        c = self.check()
        self.assertEqual((c.streams, c.cleaned, c.fields, c.values, c.files), (2, 2, 3, 2, 3))
        self.assertEqual((c.fields_left, c.values_left, c.files_left, c.unsure, c.hits), (0, 0, 0, {}, Counter()))

    def test_value_in_another_message(self):
        self.game()
        self.put(self.streams + "002_10.0.0.1.6-10.0.0.2.900_up.bin", stream(frame(message((1005, 3), OTHER))))
        c = self.check()
        self.assertEqual((c.values_left, c.files_left, c.hits), (1, 1, {("game", "raw"): 1}))

    def test_value_in_another_file_in_every_form(self):
        self.game()
        text = TOKEN.decode()
        forms = [urllib.parse.quote(text, safe=""), urllib.parse.quote(text, safe="").replace("%2F", "%2f")
                 .replace("%2B", "%2b"), urllib.parse.quote_plus(text), json.dumps(text),
                 json.dumps(text).replace("/", "\\/"), TOKEN.hex(), TOKEN.hex().upper()]
        for before in range(3):
            whole = b"x" * before + TOKEN + b"tail"
            forms += [base64.b64encode(whole).decode(), base64.urlsafe_b64encode(whole).decode()]
        for form in forms:
            with self.subTest(forms.index(form)):
                self.put("afk-work/modes/a.json", b'{"x": "' + form.encode() + b'"}')
                c = self.check()
                self.assertEqual((c.values_left, c.files_left, c.hits), (1, 1, {("file", "encoded"): 1}))
        self.put("afk-work/modes/a.json", TOKEN)
        self.assertEqual(self.check().hits, {("file", "raw"): 1})

    def test_the_token_of_a_live_snapshot_is_looked_for_though_its_stream_does_not_travel(self):
        name = "001_10.0.0.1.5-10.0.0.2.900_up.bin"
        self.put(f"afk-work/snapshot/streams/fetch-a/{name}", stream(frame(sdk_login())))
        self.put(f"afk-work/snapshot/local/fetch-b/{name}", stream(frame(login())))   # a server of this machine
        self.put("afk-work/modes/a.json", TOKEN)
        self.put("afk-work/keys/request.key", KEY)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cs.cmd_check(self.base), 1)
        self.assertIn(" 0 streams, ", out.getvalue())
        self.assertIn("1 of 1 values", out.getvalue())

    def test_game_packs_are_searched_for_the_value_itself(self):
        self.game()
        self.put("afk-work/igame/a.lua", OTHER.hex().encode())
        self.assertEqual(self.check().values_left, 0)
        self.put("afk-work/igame/a.lua", b"--" + OTHER)
        self.assertEqual(self.check().hits, {("file", "raw"): 1})

    def test_kept_head_is_searched_and_a_body_does_not_travel(self):
        self.game()
        name = self.streams + "003_10.0.0.1.7-10.0.0.3.80_up.bin"
        self.put(name, HEAD + b'{"sdk_token": "' + OTHER + b'"}')
        c = self.check()
        self.assertEqual((c.values_left, c.words, c.blanked, c.heads), (0, {}, 1, 1))
        for sent, form in ((OTHER, "raw"), (OTHER.hex().encode(), "encoded")):
            self.put(name, b"GET / HTTP/1.1\r\nApp_Token: " + sent + b"\r\n\r\n")
            c = self.check()
            self.assertEqual((c.values_left, c.hits, c.blanked, c.heads), (1, {("http", form): 1}, 0, 1))
            self.assertEqual(c.words, {"app_token": 1, "token": 1})
            self.put(name, b"GET /?app_token=" + sent + b" HTTP/1.1\r\n\r\n")
            c = self.check()
            self.assertEqual((c.values_left, c.hits, c.blanked, c.words), (0, {}, 1, {}))

    def test_a_stream_under_another_name(self):
        self.game()
        full = stream(frame(sdk_login()))
        self.put(self.streams + "1_up.bin.bak", full)
        self.put("afk-work/modes/cut", full[:-1])
        self.put("afk-work/modes/a.json", b"{}")
        self.assertEqual(self.check().disguised, 2)
        self.assertEqual(self.check().hits, {})  # the token is encrypted there: no search finds it
        self.put(self.streams + "2_UP.BIN", full)
        self.assertEqual((self.check().streams, self.check().disguised), (3, 2))
        only = {rel: path for rel, path in self.found.items() if rel.endswith(".bak")}
        self.assertEqual(cs.check(only, KEY).disguised, 1)  # also when there is no value to look for

    def test_unframed_streams_by_kind_and_port(self):
        self.game()
        self.put(self.streams + "004_10.0.0.1.8-10.0.0.3.443_up.bin", b"\x16\x03\x01 token=")
        self.put(self.streams + "005_10.0.0.1.9-10.0.0.3.80_up.bin",
                 b"POST / HTTP/1.1\r\nAUTHORIZATION: x\r\nContent-Length: 4\r\n\r\n\x00\x01\x02\x03")
        self.put(self.streams + "006_10.0.0.1.9-10.0.0.3.900_up.bin", b"\xf0\xf1\xf2\xf3 access_token")
        self.put(self.streams + "007_10.0.0.1.9-127.0.0.1.80_up.bin", b"GET /?app_token=1 HTTP/1.1\r\n\r\n")
        self.put(self.streams + "008_10.0.0.1.9-10.0.0.3.900_up.bin", b"")
        c = self.check()
        self.assertEqual(c.unframed, {("tls", False): 1, ("http", False): 1, ("other", False): 1, ("http", True): 1})
        self.assertEqual((c.game_port, c.blanked, c.heads), ({"other": 1}, 4, 2))
        self.assertEqual(c.words, {"authorization": 1})

    def test_command(self):
        def run():
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cs.cmd_check(self.base)
            for value in (TOKEN, OTHER, b"10.0.0.1", b"one"):
                self.assertNotIn(value.decode(), out.getvalue().replace("none", "") + err.getvalue())
            return code, out.getvalue().splitlines()[-1], err.getvalue()
        self.game()
        self.put("afk-work/keys/request.key", KEY + b"\n")
        code, line, _ = run()
        self.assertEqual(code, 0)
        self.assertIn("2 streams, 2 cleaned (3 fields)", line)
        self.assertTrue(line.endswith("left: 0 fields, 0 of 2 values"))
        self.put("afk-work/modes/a.json", OTHER)
        code, line, _ = run()
        self.assertEqual((code, line.endswith("left: 0 fields, 1 of 2 values")), (1, True))
        self.put("afk-work/modes/a.json", b"")
        self.assertEqual(run()[0], 0)
        for name, data in (("8_up.bin", b"GET / HTTP/1.1\r\nAuthorization: x\r\n\r\n"),
                           ("1_up.bin.bak", stream(frame(OTHER_REQUEST)))):
            self.put(self.streams + name, data)
            code, line, _ = run()
            self.assertEqual((code, line.endswith("left: 0 fields, 0 of 2 values")), (1, True))
            self.found.pop(self.streams + name).unlink()
        self.put(self.streams + "009_a_up.bin", stream(frame(login()))[:-1])
        code, line, err = run()
        self.assertEqual((code, "1 not judged" in line, "cut inside a frame" in err), (1, True, True))


class MirrorTest(Folder):
    def mirror(self, folder):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cs.cmd_mirror(folder, self.base)

    def setUp(self):
        super().setUp()
        self.game()
        self.put(self.streams + "002_x_up.bin", HEAD + BODY)
        self.put("afk-work/modes/a.json", b"{}")
        self.put("afk-work/keys/request.key", KEY)
        for name in ("igame", "igame-hotupdate-1", "protos", "packs/v1/igame"):
            self.put(f"afk-work/{name}/f", b"")
        self.put("afk-work-hotupdate/igame/f", b"")
        self.out = self.base.parent / "out"

    def test_cleaned_copies_and_links(self):
        before = {rel: path.read_bytes() for rel, path in self.found.items()}
        self.assertEqual(self.mirror(self.out), 0)
        self.assertEqual(before, {rel: path.read_bytes() for rel, path in self.found.items()})
        names = [rel for rel in self.found if cs.side(rel)]
        for rel in names:
            self.assertEqual((self.out / rel).read_bytes(), cs.clean(before[rel], cs.side(rel), KEY)[0])
            self.assertEqual((self.out / rel).stat().st_mtime, self.found[rel].stat().st_mtime)
        self.assertEqual(len([p for p in self.out.rglob("*.bin")]), len(names))
        links = {p.relative_to(self.out).as_posix(): p.resolve()
                 for d in (self.out, self.out / "afk-work") for p in d.iterdir() if p.is_symlink()}
        want = ["afk-work-hotupdate", *(f"afk-work/{n}" for n in ("keys", "igame", "igame-hotupdate-1", "protos",
                                                                  "packs"))]
        self.assertEqual(links, {n: self.base / n for n in want})
        self.assertFalse((self.out / "afk-work" / "modes").exists())

    def test_packs_are_where_replay_all_looks(self):
        self.assertEqual(self.mirror(self.out), 0)
        for name in packs.names():
            there = packs.folder(name, self.out / "afk-work").parent.resolve()
            self.assertEqual(there, packs.folder(name, self.base / "afk-work").parent if name != packs.DEFAULT
                             else self.out)
        self.assertTrue((packs.folder(packs.DEFAULT, self.out / "afk-work") / "igame" / "f").is_file())

    def test_what_does_not_exist_is_not_linked(self):
        for name in ("afk-work-hotupdate", "afk-work/packs"):
            shutil.rmtree(self.base / name)
        self.assertEqual(self.mirror(self.out), 0)
        self.assertFalse([p for p in (self.out / "afk-work-hotupdate", self.out / "afk-work/packs")
                          if p.is_symlink() or p.exists()])

    def test_folder_must_be_new_or_empty_and_outside(self):
        self.out.mkdir()
        self.assertEqual(self.mirror(self.out), 0)
        self.assertEqual(self.mirror(self.out), 2)
        with self.assertRaises(paths.InsideRepoError):
            self.mirror(paths.REPO_ROOT / "mirror")
        self.assertFalse((paths.REPO_ROOT / "mirror").exists())

    def test_nothing_written_when_one_is_refused(self):
        self.put(self.streams + "009_a_up.bin", b"\0\0\0\x09x")
        self.assertEqual(self.mirror(self.out), 1)
        self.assertFalse(self.out.exists())

    def test_main_takes_both_forms(self):
        with mock.patch.object(cs, "cmd_check", return_value=0) as check, \
                mock.patch.object(cs, "cmd_mirror", return_value=0) as mirror:
            self.assertEqual((cs.main(["check"]), cs.main(["mirror", "x"])), (0, 0))
        check.assert_called_once_with()
        mirror.assert_called_once_with("x")


# Bytes fields by (message, number). ENVELOPE_IN: they hold a whole envelope (READ IN CODE, game script: DecodeMsg on
# conn.Dn_CachedMsg.bin; as push.Push it has no token field). OTHER_BYTES: aoi.Action.details (aoi_client.DetailAction),
# msg.ZoneFog.fogs (bits), msg.BtOutputRound.briefMsg and btrecord.Up_ReportClientRawResult.raw (of a battle).
ENVELOPE_IN = {(".conn.Dn_CachedMsg", 2): ".cs.Dn"}
OTHER_BYTES = {(".aoi.Action", 5), (".msg.ZoneFog", 2), (".msg.BtOutputRound", 8), (".btrecord.Up_ReportClientRawResult", 3)}


def measured(folders, key):
    """(plain_streams.measure of `folders`, [(name, classify)] of its pairs). Requests count as distinct by method and
    path here: a query travels as filler, so two of one length on one path become the same."""
    from tools import plain_streams
    seen, classify, read_head = [], plain_streams.classify, plain_streams._head

    def noted(up, dn, name, key):
        seen.append((name, classify(up, dn, name, key)))
        return seen[-1][1]

    def without_query(up):
        head = read_head(up)
        return head and (head[0], head[1].split("?", 1)[0], head[2])
    with mock.patch.object(plain_streams, "classify", noted), mock.patch.object(plain_streams, "_head", without_query):
        return plain_streams.measure(folders, key), seen


class MeasuredTest(unittest.TestCase):
    def results(self, targets, clean):
        """The Result for chat SDK requests of these targets, and that of plain_streams.measure itself."""
        from tools import plain_streams
        with tempfile.TemporaryDirectory() as tmp:
            for n, target in enumerate(targets):
                data = b"GET " + target + b" HTTP/1.1\r\nUser-Agent: lim-x\r\n\r\n"
                (Path(tmp) / f"{n:03}_10.0.0.1.{n + 5}-10.0.0.2.80_up.bin").write_bytes(
                    cs.clean(data, "up", KEY)[0] if clean else data)
            return measured([Path(tmp)], KEY)[0], plain_streams.measure([Path(tmp)], KEY)

    def test_queries_of_one_length_on_one_path(self):
        targets = (b"/a?x=1", b"/a?x=2", b"/b?x=1")
        full, itself = self.results(targets, clean=False)
        cleaned, cleaned_itself = self.results(targets, clean=True)
        self.assertEqual((itself.distinct, cleaned_itself.distinct), (3, 2))  # why the two cannot be compared
        self.assertEqual(full, cleaned)
        self.assertEqual(full.distinct, 2)
        self.assertEqual(sum(full.labels.values()), 3)
        self.assertNotEqual(self.results((b"/a", b"/c", b"/c"), clean=True)[0].distinct,
                            self.results((b"/a", b"/c", b"/d"), clean=True)[0].distinct)


class ReadersPartsTest(unittest.TestCase):
    def test_one_file_for_each_part(self):
        files = sorted(Path(__file__).parent.glob("test_clean_streams_readers_*.py"))
        parts = [importlib.import_module(f"tests.{file.stem}").ReadersTest.part for file in files]
        self.assertEqual(parts, list(range(clean_streams_readers.PARTS)))

    def test_shares(self):
        """Every folder once, the largest apart, the same on every call; more parts than folders is fine."""
        with tempfile.TemporaryDirectory() as tmp:
            found = {}
            for n in range(11):
                game, tls = Path(tmp) / f"{n}_up.bin", Path(tmp) / f"{n}_dn.bin"
                game.write_bytes(stream(b"\0" * (100 + n)))
                tls.write_bytes(b"\x16\x03\x01" + bytes(5000 - n))  # does not count
                found[f"f{n}"] = [game, tls]
            shares = clean_streams_readers.shares(found)
            self.assertEqual(sorted(rel for share in shares for rel in share), sorted(found))
            self.assertEqual([share[0] for share in shares], ["f10", "f9", "f8", "f7"])
            self.assertEqual(sorted(map(len, shares)), [2, 3, 3, 3])
            self.assertEqual(clean_streams_readers.shares(dict(reversed(found.items()))), shares)
            few = clean_streams_readers.shares({"f1": found["f1"]})
        self.assertEqual(few, [["f1"], [], [], []])


class RealDataTest(unittest.TestCase):
    """On the Mac the files are full, on the PC they are clean already: both must pass."""

    @classmethod
    def setUpClass(cls):
        cls.work = paths.main_checkout().parent / paths.WORK_DIR_NAME
        cls.found = cs._scope(cls.work.parent)[1] if cls.work.is_dir() else {}
        cls.streams = {rel: path for rel, path in cls.found.items() if cs.side(rel)}
        cls.key = cs._key(cls.work.parent)
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.mirrored = Path(tmp.name).resolve() / "mirror"

    def mirror(self):
        """The folder of `tools.clean_streams mirror`, written by the first test that asks for it; and
        [(folder of the files, its copy)]."""
        self.needs_streams()
        if not self.mirrored.exists():
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cs.cmd_mirror(self.mirrored, self.work.parent), 0)
        parents = {rel.rpartition("/")[0]: path.parent for rel, path in self.streams.items()}
        return [(path, self.mirrored / rel) for rel, path in sorted(parents.items())]

    def needs_streams(self):
        if not self.streams or self.key is None:
            self.skipTest("needs stream files and keys/request.key in the work folder")

    def schemas(self):
        """[{".package.Message": {field number: field}}] of each schema set."""
        from google.protobuf import descriptor_pb2
        sets = {p.read_bytes() for rel, p in self.found.items() if rel.endswith("/Pb/igame.pbe")}
        if not sets:
            self.skipTest("needs an igame.pbe schema set in the work folder")

        def add(messages, prefix, items):
            for m in items:
                messages[prefix + m.name] = {f.number: f for f in m.field}
                add(messages, f"{prefix}{m.name}.", m.nested_type)
        out = []
        for data in sets:
            messages, pos = {}, 0
            while pos < len(data):
                n, = struct.unpack_from("<I", data, pos)
                for file in descriptor_pb2.FileDescriptorSet.FromString(data[pos + 4:pos + 4 + n]).file:
                    add(messages, f".{file.package}." if file.package else ".", file.message_type)
                pos += 4 + n
            out.append(messages)
        return out

    def test_every_token_field_has_a_rule(self):
        """Each string or bytes field with `token` in its name is a row of RULES, and the row's path leads to it."""
        kinds = (9, 12)  # FieldDescriptorProto.TYPE_STRING and TYPE_BYTES
        rules = {(name, path[-1], field) for _, path, name, field in cs.RULES}
        for messages in self.schemas():
            found = {(name[1:], f.number, f.name) for name, fields in messages.items() for f in fields.values()
                     if "token" in f.name.lower() and f.type in kinds}
            self.assertEqual(found, rules)
            for direction, path, name, _ in cs.RULES:
                at = ".cs.Dn" if direction == "dn" else ".aoi.Up_Union" if name.startswith("aoi.") else ".cs.Up"
                for num in path[:-1]:
                    at = ENVELOPE_IN.get((at, num)) or messages[at][num].type_name
                self.assertEqual(at[1:], name)

    def test_bytes_fields_that_hold_an_envelope(self):
        """Each bytes field that a frame can hold is known: a new one fails here until somebody has read what it holds.
        For one that holds an envelope, each rule of that envelope has a row that goes through it, on every way to it."""
        roots = {".cs.Up": "up", ".aoi.Up_Union": "up", ".aoi.Notify_Union": None, ".cs.Dn": "dn", ".aoi.Dn_Union": "dn",
                 ".push.Push": None, ".aoi.Push_Union": None}
        rows = {(direction, path) for direction, path, *_ in cs.RULES}
        for messages in self.schemas():
            users, reached, todo = {}, set(roots), list(roots)
            while todo:
                name = todo.pop()
                for num, field in messages[name].items():
                    if field.type == 11:
                        users.setdefault(field.type_name, []).append((name, num))
                        if field.type_name not in reached:
                            reached.add(field.type_name)
                            todo.append(field.type_name)
            found = {(name, num) for name in reached for num, field in messages[name].items() if field.type == 12}
            self.assertEqual(found, set(ENVELOPE_IN) | OTHER_BYTES)

            def ways(name, path):
                if name in roots:
                    yield roots[name], path
                for user, num in users.get(name, ()):
                    yield from ways(user, (num, *path))
            for (name, num), envelope in ENVELOPE_IN.items():
                inner = [p for way, p in rows if way == roots[envelope] and not any(
                    p[:len(outer)] == outer for _, outer in ways(name, (num,)))]
                self.assertTrue(inner)
                for direction, path in ways(name, (num,)):
                    self.assertLessEqual({(direction, path + p) for p in inner}, rows)

    def test_parts_of_the_readers_hold_every_folder_once(self):
        """tests/test_clean_streams_readers_<n>.py: one file for each part, and together the folders of the scope."""
        self.needs_streams()
        found = clean_streams_readers.folders()
        want = {}
        for rel, path in self.streams.items():
            want.setdefault(rel.rpartition("/")[0], []).append(path)
        self.assertTrue(found == want, "the parts do not see the streams of the scope")
        held = Counter(rel for share in clean_streams_readers.shares(found) for rel in share)
        self.assertTrue(held == Counter(want.keys()), "a folder is in no part, or in two")

    def test_every_pair_keeps_its_kind(self):
        """capture_coverage.classify for every pair, and the Result of plain_streams.measure, which calls it."""
        folders = self.mirror()
        (full, kinds), (copy, copied) = (measured([pair[side] for pair in folders], self.key) for side in (0, 1))
        self.assertEqual(len(kinds), len({rel[:-len("_up.bin")] for rel in self.streams}))
        self.assertEqual(sum(a != b for a, b in zip(kinds, copied, strict=True)), 0, f"of {len(kinds)} pairs")
        self.assertTrue(full == copy, "plain_streams.measure differs")

    def test_check_leaves_nothing(self):
        """Without the game packs, which only the command reads: they are most of the bytes."""
        self.needs_streams()
        c = cs.check({rel: path for rel, path in self.found.items() if not cs._is_pack(rel)}, self.key)
        self.assertEqual((c.streams, len(c.unsure)), (len(self.streams), 0))
        self.assertEqual((c.fields_left, c.values_left, c.files_left, sum(c.words.values()), c.disguised), (0,) * 5)

    def test_disguised_tells_the_real_streams(self):
        """True for each game stream if it had another name, False for each file that is not one."""
        self.needs_streams()
        wrong = Counter()
        for rel, path in self.found.items():
            if not cs._is_pack(rel):
                data = path.read_bytes()
                game = bool(cs.side(rel) and cs._split(data))
                wrong[game] += cs.disguised(data, self.key) is not game
                size = int.from_bytes(data[:4], "big")
                if game and size >= 64 and not data[4] & codec.CONTROL:
                    wrong["cut"] += not (cs.disguised(data[:4 + size - 1], self.key)
                                         and cs.disguised(data[:4 + size * 7 // 8], self.key))
        self.assertEqual((wrong[True], wrong[False], wrong["cut"]), (0, 0, 0))

    def test_every_frame_stays(self):
        self.needs_streams()

        def count(data):
            try:
                return len(bodies(data))
            except FrameError:
                return None
        for path in self.streams.values():
            data = path.read_bytes()
            new = cs.clean(data, cs.side(path.name), self.key)[0]
            self.assertTrue(count(new) == count(data), "a file lost a frame")


if __name__ == "__main__":
    unittest.main()
