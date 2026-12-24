import asyncio
import unittest
import zlib

from gamelab import wire
from gamelab.framing import Framing, FrameError
from gamelab.paths import work_dir
from gamelab.server import codec
from gamelab.server.offline import FRAMING, OfflineServer, check_host

KEY = b"0123456789abcdef"  # synthetic, not the game's
SIGN_KEY = b"fedcba9876543210"  # synthetic, not the game's


def client_frame(module, action, payload, cli_seq, signed=False, compress=False, key=KEY):
    """A request body built the way the client's SendMsg does (transport.md, send order)."""
    up = wire.f_varint(1, cli_seq) + wire.f_bytes(module, wire.f_bytes(action, payload))
    flag = 0
    data = up
    if compress:
        data, flag = zlib.compress(data), flag | codec.COMPRESSED
    if signed:
        data, flag = b"S" * codec.SIGN_LEN + data, flag | codec.SIGNED
    if key:
        data, flag = codec.encrypt(key, data), flag | codec.ENCRYPTED
    return bytes([flag]) + data


def parse_dn(body):
    """(flag, {field: value}) of a cs.Dn body; the module field holds the parsed Dn_Union."""
    data = body[1 + codec.SIGN_LEN:] if body[0] & codec.SIGNED else body[1:]
    fields = {n: v for n, _, v in wire.parse(data)}
    return body[0], fields


def check_sign(body, token):
    """What the client's PerformDnMsg does on a signProto reply: recompute and compare (LD-10)."""
    sign, dn = body[1:1 + codec.SIGN_LEN], body[1 + codec.SIGN_LEN:]
    return sign == codec.sign(dn, token, SIGN_KEY)


class CodecTests(unittest.TestCase):
    def test_decode_every_flag_combination(self):
        payload = wire.f_str(2, "account") + wire.f_str(3, "x" * 40)
        for signed in (False, True):
            for compress in (False, True):
                for key in (None, KEY):
                    body = client_frame(11, 1, payload, 7, signed, compress, key)
                    req = codec.decode_request(body, KEY)
                    self.assertEqual((req["id"], req["cliSeq"], req["payload"]), ("11/1", 7, payload))
                    self.assertEqual(req["sign"], b"S" * codec.SIGN_LEN if signed else b"")

    def test_scalar_action(self):
        # mail.read (1001/3) carries a bare uint32, so the action field is a varint
        up = wire.f_varint(1, 5) + wire.f_bytes(1001, wire.f_varint(3, 42))
        req = codec.decode_request(bytes([codec.ENCRYPTED]) + codec.encrypt(KEY, up), KEY)
        self.assertEqual((req["id"], req["payload"]), ("1001/3", 42))
        _, dn = parse_dn(codec.encode_reply("1001/3", 7, 5, 1, 0))
        self.assertEqual(wire.parse(dn[1001]), [(3, 0, 7)])

    def test_sign_matches_reference_formula(self):
        # LD-10: md5_hex( md5_hex(body)[:-1] + key + token[:-1] ), last char of hash and token dropped
        import hashlib
        body, token = b"\x08\x01\x12\x03abc", b"tok123"
        want = hashlib.md5(hashlib.md5(body).hexdigest().encode()[:-1] + KEY + token[:-1]).hexdigest().encode()
        self.assertEqual(codec.sign(body, token, KEY), want)
        self.assertEqual(len(codec.sign(body, token, KEY)), 32)
        self.assertEqual(codec.sign(body, "tok123", KEY), codec.sign(body, b"tok123", KEY))  # str or bytes token

    def test_error_only_reply_and_encrypted_reply(self):
        # a refusal: cs.Dn with cliSeq, svrSeq and error (field 4) only; servers encrypt replies with the same key
        dn = wire.f_varint(1, 640) + wire.f_varint(2, 26) + wire.f_bytes(4, wire.f_varint(1, 3))
        m = codec.decode_request(bytes([codec.KIND_RESPONSE | codec.ENCRYPTED]) + codec.encrypt(KEY, dn), KEY)
        self.assertEqual((m["id"], m["cliSeq"], m["svrSeq"]), ("error", 640, 26))

    def test_short_tail_stays_clear(self):
        data = bytes(range(37))
        enc = codec.encrypt(KEY, data)
        self.assertNotEqual(enc[:32], data[:32])
        self.assertEqual(enc[32:], data[32:])
        self.assertEqual(codec._ecb(KEY, enc, decrypt=True), data)

    def test_encrypted_without_key_is_an_error(self):
        body = client_frame(11, 12, wire.f_str(4, "t" * 20), 1)
        with self.assertRaises(codec.CodecError):
            codec.decode_request(body, None)

    def test_reply_envelope(self):
        flag, dn = parse_dn(codec.encode_reply("1001/3", b"\x08\x05", 9, 2, 1234))
        self.assertEqual(flag, codec.KIND_RESPONSE)
        self.assertEqual((dn[1], dn[2], dn[3]), (9, 2, 1234))
        self.assertEqual(wire.parse(dn[1001]), [(3, 2, b"\x08\x05")])

    def test_signed_reply(self):
        body = codec.encode_reply("11/12", b"\x08\x01", 3, 0, 1234, "tok", SIGN_KEY)
        self.assertEqual(body[0], codec.KIND_RESPONSE | codec.SIGNED)
        self.assertTrue(check_sign(body, "tok"))
        self.assertFalse(check_sign(body, "other"))
        # the client's receive path splits the signature off the same way (flag 0x10, no AES, no zlib)
        flag, sign, data = codec.open_body(body, None)
        self.assertEqual((sign, data), (body[1:33], body[33:]))


class OfflineServerTests(unittest.TestCase):
    def exchange(self, bodies, n_replies, sign_key=SIGN_KEY):
        async def go():
            srv = OfflineServer(KEY, sign_key=sign_key)
            server = await srv.start("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            f = Framing(FRAMING)
            writer.write(b"".join(f.encode(b) for b in bodies))
            await writer.drain()
            frames = []
            while len(frames) < n_replies:
                frames += f.feed(await asyncio.wait_for(reader.read(4096), 5))
            writer.close()
            server.close()
            await server.wait_closed()
            return [body for _, body in frames]

        return asyncio.run(go())

    def test_connection_sequence(self):
        sdk = wire.f_varint(1, 1) + wire.f_str(2, "player") + wire.f_str(3, "platform-token")
        bodies = [
            client_frame(11, 1, sdk, 1, signed=True),
            client_frame(1001, 99, b"", 2),  # unhandled: logged, no reply
            client_frame(11, 12, wire.f_varint(3, 1) + wire.f_str(4, "offline"), 3, signed=True),
            client_frame(11, 11, b"", 4),
        ]
        raw = self.exchange(bodies, 3)
        replies = [parse_dn(b) for b in raw]
        self.assertEqual([d[1] for _, d in replies], [1, 3, 4])  # cliSeq echoed
        self.assertEqual([d[2] for _, d in replies], [0, 0, 1])  # sdkLogin, login: svrSeq 0; then counting
        self.assertEqual([f for f, _ in replies], [0x14, 0x14, codec.KIND_RESPONSE])
        self.assertTrue(check_sign(raw[0], "platform-token"))  # sdkLogin: the request's pToken
        self.assertTrue(check_sign(raw[1], "offline"))  # login: the iToken the server issued
        conn = [wire.parse(d[11])[0] for _, d in replies]
        self.assertEqual([a for a, _, _ in conn], [1, 12, 11])
        sdk_dn = {n: v for n, _, v in wire.parse(conn[0][2])}
        self.assertEqual((sdk_dn[1], sdk_dn[2]), (1, b"offline"))
        login_dn = {n: v for n, _, v in wire.parse(conn[1][2])}
        self.assertEqual(login_dn[6], 4)  # startCliSeq

    def logged_exchange(self, bodies, sign_key=SIGN_KEY):
        """Send `bodies` then a heartbeat; return the server's log lines once the heartbeat is answered."""
        logs = []

        async def go():
            srv = OfflineServer(KEY, sign_key=sign_key)
            srv._log = logs.append
            server = await srv.start("127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            f = Framing(FRAMING)
            writer.write(b"".join(f.encode(b) for b in bodies + [client_frame(11, 11, b"", 99)]))
            await writer.drain()
            seen = []
            while not any(parse_dn(b)[1].get(1) == 99 for b in seen):
                seen += [b for _, b in f.feed(await asyncio.wait_for(reader.read(4096), 5))]
            writer.close()
            server.close()
            await server.wait_closed()
        asyncio.run(go())
        return "\n".join(logs)

    def test_unsigned_reply_is_sent_but_not_counted_as_answered(self):
        from tools import srv_run
        sdk = wire.f_str(3, "platform-token")
        log = self.logged_exchange([client_frame(11, 1, sdk, 1, signed=True)], sign_key=None)
        self.assertIn("11/1 reply sent unsigned", log)
        self.assertNotIn("11/1 answered by a handler", log)
        s = srv_run.summary(log)
        self.assertEqual((s["requests"], s["answered"], s["unsigned"]), (2, 1, 1))  # sdkLogin and the heartbeat

    def test_undecodable_frame_and_silent_handler_count_as_sent_not_answered(self):
        from gamelab.server.registry import HANDLERS
        from tools import srv_run
        HANDLERS["1001/97"] = lambda session, req: None
        try:
            log = self.logged_exchange([client_frame(1001, 97, b"", 1),
                                        bytes([codec.ENCRYPTED]) + b"\x01" * 40])  # not what the key opens
        finally:
            del HANDLERS["1001/97"]
        self.assertIn("1001/97 handler returned no reply", log)
        s = srv_run.summary(log)
        self.assertEqual((s["requests"], s["answered"], s["no_reply"], s["undecodable"]), (3, 1, 1, 1))
        self.assertIn("last message exchanged: 11/11 (other than heartbeat: undecodable)", srv_run.count_lines(s))

    def test_reconnect_is_signed_and_sequenced(self):
        up = wire.f_varint(1, 1) + wire.f_str(2, "offline") + wire.f_varint(3, 0)
        raw = self.exchange([client_frame(11, 10, up, 100, signed=True)], 1)
        flag, dn = parse_dn(raw[0])
        self.assertEqual((flag, dn[1], dn[2]), (0x14, 100, 1))
        self.assertTrue(check_sign(raw[0], "offline"))

    def test_without_sign_key_replies_unsigned(self):
        sdk = wire.f_str(3, "platform-token")
        flag, dn = parse_dn(self.exchange([client_frame(11, 1, sdk, 1, signed=True)], 1, sign_key=None)[0])
        self.assertEqual((flag, dn[1]), (codec.KIND_RESPONSE, 1))

    def test_reply_goes_out_at_the_responses_number(self):
        from gamelab.server.registry import HANDLERS
        HANDLERS["1132/3"] = lambda session, req: b""  # guild_vault.dice; its Dn_Union number is 4
        try:
            async def go():
                srv = OfflineServer(KEY, replies={"1132/3": "1132/4"})
                server = await srv.start("127.0.0.1", 0)
                reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
                f = Framing(FRAMING)
                writer.write(f.encode(client_frame(1132, 3, b"", 5)))
                await writer.drain()
                frames = []
                while not frames:
                    frames += f.feed(await asyncio.wait_for(reader.read(4096), 5))
                writer.close()
                server.close()
                await server.wait_closed()
                return frames[0][1]
            _, dn = parse_dn(asyncio.run(go()))
        finally:
            del HANDLERS["1132/3"]
        self.assertEqual((dn[1], wire.parse(dn[1132])[0][0]), (5, 4))

    def test_reply_ids_from_schemas(self):
        import tempfile
        from pathlib import Path
        from gamelab.server.replies import reply_ids
        from tests.test_catalog import schemas
        with tempfile.TemporaryDirectory() as d:
            for name, b in schemas().items():
                (Path(d) / name).write_bytes(b)
            self.assertEqual(reply_ids(d), {"1001/2": "1001/3"})  # shop.refresh: request 2, response 3
            self.assertEqual(reply_ids(Path(d) / "missing"), {})

    def test_error_reply_shape(self):
        body = codec.encode_error(7, 3, 1234, codec.UNKNOWN_REQUEST, "nope")
        m = codec.decode_request(body, None)  # the decoder reads a refusal as id "error" (capture shape)
        self.assertEqual((m["id"], m["cliSeq"], m["svrSeq"]), ("error", 7, 3))
        err = {n: v for n, _, v in wire.parse(m["payload"])}
        self.assertEqual((err[1], err[3]), (1002, b"nope"))

    def serve(self, bodies, n_replies, **kw):
        async def go():
            srv = OfflineServer(KEY, **kw)
            server = await srv.start("127.0.0.1", 0)
            reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
            f = Framing(FRAMING)
            writer.write(b"".join(f.encode(b) for b in bodies))
            await writer.drain()
            frames = []
            while len(frames) < n_replies:
                frames += f.feed(await asyncio.wait_for(reader.read(4096), 5))
            writer.close()
            server.close()
            await server.wait_closed()
            return [b for _, b in frames]
        return asyncio.run(go())

    def test_refuse_unhandled_and_handler_refusal(self):
        from gamelab.server.registry import HANDLERS, Refuse

        def refuse(session, req):
            raise Refuse(25003, "closed")  # errorx ModuleNotOpen
        HANDLERS["1001/98"] = refuse
        try:
            out = self.serve([client_frame(1001, 99, b"", 4), client_frame(1001, 98, b"", 5),
                              client_frame(11, 11, b"", 6)], 3, refuse_unhandled=True)
        finally:
            del HANDLERS["1001/98"]
        msgs = [codec.decode_request(b, None) for b in out]
        self.assertEqual([(m["id"], m["cliSeq"], m["svrSeq"]) for m in msgs[:2]], [("error", 4, 1), ("error", 5, 2)])
        self.assertEqual([dict((n, v) for n, _, v in wire.parse(m["payload"]))[1] for m in msgs[:2]], [1002, 25003])
        self.assertEqual(parse_dn(out[2])[1][2], 3)  # the heartbeat reply takes the next svrSeq

    def test_refusal_of_a_signed_request_is_signed(self):
        from gamelab.server.registry import HANDLERS, Refuse
        original = HANDLERS["11/1"]

        def refuse(session, req):
            raise Refuse(1018)
        HANDLERS["11/1"] = refuse
        try:
            sdk = wire.f_str(3, "platform-token")
            out = self.serve([client_frame(11, 1, sdk, 1, signed=True)], 1, sign_key=SIGN_KEY)
        finally:
            HANDLERS["11/1"] = original
        self.assertEqual(out[0][0], codec.KIND_RESPONSE | codec.SIGNED)
        self.assertTrue(check_sign(out[0], "platform-token"))

    def test_refuses_non_loopback_without_lan(self):
        check_host("127.0.0.1", False)
        check_host("::1", False)
        with self.assertRaises(SystemExit):
            check_host("0.0.0.0", False)
        check_host("0.0.0.0", True)


# The token field of each signed conn request: sdkLogin pToken, login iToken, reconnect iToken (conn.proto).
TOKEN_FIELD = {1: 3, 12: 4, 10: 6}


class CaptureSignTests(unittest.TestCase):
    """Every signed frame in the work folder's captures reproduces with codec.sign and the token of its request
    (LD-10). Needs WORK/captures/streams and both keys; skips otherwise. Asserts counts, quotes nothing."""

    def test_every_signed_frame(self):
        key, skey = codec.request_key(), codec.sign_key()
        streams = sorted(work_dir("captures").glob("streams/*/*.bin")) if work_dir("captures").is_dir() else []
        if not (key and skey and streams):
            self.skipTest("needs WORK/captures/streams/ and WORK/keys/request.key, sign.key")
        signed, tokens = [], {}
        for path in streams:
            try:
                frames = Framing(FRAMING).feed(path.read_bytes())
            except FrameError:
                continue  # not a game stream (HTTP, or a partial capture)
            conn_id = (path.parent.name, path.name.split("_")[0])
            for _, body in frames:
                try:
                    flag, sign, data = codec.open_body(body, key)
                except (codec.CodecError, ValueError):
                    continue
                if not flag & codec.SIGNED:
                    continue
                top = {n: v for n, _, v in wire.parse(data)}
                signed.append((conn_id, top.get(1, 0), sign, data))
                if not flag & codec.KIND_RESPONSE:
                    action, _, up = wire.parse(top[11])[0]
                    tokens[conn_id, top.get(1, 0)] = {n: v for n, _, v in wire.parse(up)}.get(TOKEN_FIELD[action], b"")
        if not signed:
            self.skipTest("no signed frames in the captures")
        matched = sum(codec.sign(data, tokens.get((c, seq), b""), skey) == sign for c, seq, sign, data in signed)
        self.assertEqual(matched, len(signed), f"matched {matched} of {len(signed)} signed frames")


if __name__ == "__main__":
    unittest.main()
