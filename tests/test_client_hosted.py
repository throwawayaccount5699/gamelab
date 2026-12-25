"""The hosted network client (gamelab/client/hosted.py): the game's own Lua sends one request and reads its reply.

Needs WORK/igame (the decoded Lua and schemas) and skips without it. Keys are synthetic: the frame under test is
compared with `bytes([0x20]) + codec.encrypt(key, protobuf)`, so no game key is read. Nothing here opens a socket:
`FakeTransport` records what the client asks of the C# socket.
"""
import unittest
import zlib
from unittest import mock

from gamelab import wire
from gamelab.sim import host

KEY, SIGN_KEY = b"0123456789abcdef", b"fedcba9876543210"
ID36 = "0123456789abcdef0123456789abcdef0123"


class FakeTransport:
    def __init__(self):
        self.calls, self.frames, self.up = [], [], False

    def connect(self, h, p):
        self.calls.append(("connect", h, p))

    def send(self, body):
        self.frames.append(body)

    def close(self):
        self.calls.append(("close",))

    def is_connected(self):
        return self.up


class HotfixTests(unittest.TestCase):
    def test_the_client_never_runs_the_startup_hotfix_file(self):
        from gamelab.client.hosted import HostedRpc
        with mock.patch.object(host, "new_runtime", side_effect=KeyboardInterrupt) as new, \
                self.assertRaises(KeyboardInterrupt):
            HostedRpc(FakeTransport(), KEY, SIGN_KEY, lambda: 0.0, pool=object())
        new.assert_called_once_with(hotfix="off")


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class HostedRpcTests(unittest.TestCase):
    def setUp(self):
        from google.protobuf import message_factory
        from gamelab.client.hosted import HostedRpc
        self.mf, self.pool = message_factory, host.pool()
        self.now = [0.0]
        self.t = FakeTransport()
        self.rpc = HostedRpc(self.t, KEY, SIGN_KEY, lambda: self.now[0])
        self.rpc.set_hosts(["10.0.0.1:10000"])
        self.replies = []

    def cls(self, name):
        return self.mf.GetMessageClass(self.pool.FindMessageTypeByName(name))

    def tick(self, seconds=1.0, step=0.1):
        for _ in range(int(round(seconds / step))):
            self.now[0] += step
            self.rpc.tick()

    def ask(self, rid=ID36):
        self.rpc.send("btrecord", {"queryBtRecord": rid}, lambda dn, code: self.replies.append((dn, code)))

    def open_up(self, body):
        from gamelab.server import codec
        flag, _, pb = codec.open_body(body, KEY)
        return flag, self.cls("cs.Up").FromString(pb)

    def connect(self):
        """Send is queued; the connect timer runs; the socket reports connected: the first frame goes out."""
        self.tick(1.0)
        self.t.up = True
        self.rpc.deliver_connected()

    def dn(self, cli_seq, svr_seq=0, error=None, record=None):
        m = self.cls("cs.Dn")(cliSeq=cli_seq, svrSeq=svr_seq)
        if error is not None:
            m.error.code = error
        if record is not None:
            m.btrecord.queryBtRecord.id = record
        return m.SerializeToString()

    def clear(self, pb, flag=0x04):
        return bytes([flag]) + pb

    def test_36_char_id_gives_one_encrypted_frame(self):
        from gamelab.server import codec
        self.ask()
        self.assertEqual(self.t.frames, [])  # nothing before the connection opens
        self.connect()
        self.assertEqual(len(self.t.frames), 1)
        up = self.cls("cs.Up")(cliSeq=101)
        up.btrecord.queryBtRecord = ID36
        pb = up.SerializeToString()
        self.assertGreaterEqual(len(pb), 16)
        self.assertEqual(self.t.frames[0], bytes([0x20]) + codec.encrypt(KEY, pb))
        flag, m = self.open_up(self.t.frames[0])
        self.assertEqual((flag, m.cliSeq, m.svrSeq, m.btrecord.queryBtRecord), (0x20, 101, 0, ID36))

    def test_short_protobuf_is_clear(self):
        self.ask("abc")
        self.connect()
        self.assertEqual(len(self.t.frames), 1)
        self.assertEqual(self.t.frames[0][0], 0x00)
        up = self.cls("cs.Up").FromString(self.t.frames[0][1:])
        self.assertEqual((up.cliSeq, up.btrecord.queryBtRecord), (101, "abc"))
        self.assertLess(len(self.t.frames[0]) - 1, 16)

    def test_one_request_in_flight(self):
        self.ask()
        self.connect()
        self.ask("second-request-id")
        self.tick(1.0)
        self.assertEqual(len(self.t.frames), 1)  # the second waits for the first reply
        self.rpc.deliver(self.clear(self.dn(101, record=ID36)))
        self.tick(0.5)
        self.assertEqual(len(self.replies), 1)
        self.assertEqual(len(self.t.frames), 2)
        self.assertEqual(self.open_up(self.t.frames[1])[1].cliSeq, 102)

    def test_clear_and_encrypted_compressed_reply_give_the_same_bytes(self):
        from gamelab.server import codec
        pb = self.dn(101, record=ID36)
        self.ask()
        self.connect()
        self.rpc.deliver(self.clear(pb, 0x04))
        self.ask()
        self.tick(0.5)
        self.assertEqual(self.open_up(self.t.frames[1])[1].cliSeq, 102)
        pb2 = self.dn(102, record=ID36)
        self.rpc.deliver(bytes([0x25]) + codec.encrypt(KEY, zlib.compress(pb2)))
        self.assertEqual([c for _, c in self.replies], [None, None])
        self.assertEqual(self.replies[0][0], pb)
        self.assertEqual(self.replies[1][0], pb2)
        # the same message through both paths: equal bytes
        self.assertEqual(self.cls("cs.Dn").FromString(self.replies[0][0]).btrecord.queryBtRecord.id,
                         self.cls("cs.Dn").FromString(self.replies[1][0]).btrecord.queryBtRecord.id)

    def test_same_reply_both_ways_equal_bytes(self):
        from gamelab.server import codec
        out = []
        for flag_body in (lambda pb: bytes([0x04]) + pb,
                          lambda pb: bytes([0x25]) + codec.encrypt(KEY, zlib.compress(pb))):
            self.setUp()
            self.ask()
            self.connect()
            self.rpc.deliver(flag_body(self.dn(101, record=ID36)))
            self.assertEqual(len(self.replies), 1)
            out.append(self.replies[0])
        self.assertEqual(out[0], out[1])

    def test_error_only_reply_gives_the_code(self):
        code = self.pool.FindEnumTypeByName("errorx.Code").values[1].number
        self.ask()
        self.connect()
        self.rpc.deliver(self.clear(self.dn(101, error=code)))
        self.assertEqual(len(self.replies), 1)
        self.assertEqual(self.replies[0][1], code)
        self.assertEqual(self.cls("cs.Dn").FromString(self.replies[0][0]).error.code, code)

    def test_push_svr_seq_rides_on_the_next_request(self):
        push = self.cls("push.Push")(svrSeq=7).SerializeToString()
        self.ask()
        self.connect()
        self.rpc.deliver(bytes([0x06]) + push)
        self.assertEqual(self.replies, [])
        self.rpc.deliver(self.clear(self.dn(101, record=ID36)))
        self.ask()
        self.tick(0.5)
        self.assertEqual(self.open_up(self.t.frames[1])[1].svrSeq, 7)

    def test_unknown_cli_seq_and_one_byte_body_do_not_crash(self):
        self.ask()
        self.connect()
        self.rpc.deliver(self.clear(self.dn(999, record=ID36)))
        self.rpc.deliver(b"\x04")
        self.rpc.deliver(b"")
        self.tick(0.5)
        self.assertEqual(self.replies, [])

    def test_empty_host_list_raises_before_connect(self):
        from gamelab.client.hosted import HostedRpc
        t = FakeTransport()
        rpc = HostedRpc(t, KEY, SIGN_KEY, lambda: 0.0)
        with self.assertRaises(ValueError):
            rpc.set_hosts([])
        with self.assertRaises(ValueError):
            rpc.send("btrecord", {"queryBtRecord": ID36}, lambda *a: None)
        self.assertEqual(t.calls, [])

    def test_connect_once_with_int_port(self):
        self.ask()
        self.tick(5.0)
        self.assertEqual(self.t.calls, [("connect", "10.0.0.1", 10000)])
        self.assertIs(type(self.t.calls[0][2]), int)

    def test_two_instances_share_nothing(self):
        from gamelab.client.hosted import HostedRpc
        t2 = FakeTransport()
        rpc2 = HostedRpc(t2, KEY, SIGN_KEY, lambda: self.now[0])
        rpc2.set_hosts(["10.0.0.2:10001"])
        self.ask()
        self.connect()
        self.assertEqual(len(self.t.frames), 1)
        self.assertEqual((t2.calls, t2.frames), ([], []))
        got = []
        rpc2.send("btrecord", {"queryBtRecord": ID36}, lambda dn, c: got.append(c))
        for _ in range(10):
            self.now[0] += 0.1
            rpc2.tick()
        t2.up = True
        rpc2.deliver_connected()
        self.assertEqual(len(t2.frames), 1)
        self.assertEqual(self.open_up(t2.frames[0])[1].cliSeq, 101)  # its own counter
        self.assertEqual(t2.calls, [("connect", "10.0.0.2", 10001)])

    def test_a_connect_or_send_that_raises_is_kept_as_a_failure_by_class_name(self):
        """The tick runs the connect under pcall, so the exception would otherwise vanish."""
        class Refusing(FakeTransport):
            def connect(self, h, p):
                raise ConnectionRefusedError("10.0.0.1 secret")
        from gamelab.client.hosted import HostedRpc
        rpc = HostedRpc(Refusing(), KEY, SIGN_KEY, lambda: self.now[0])
        rpc.set_hosts(["10.0.0.1:10000"])
        rpc.send("btrecord", {"queryBtRecord": ID36}, lambda dn, code: None)
        for _ in range(12):
            self.now[0] += 0.1
            rpc.tick()
        self.assertEqual(rpc.failure, ("disconnect", "ConnectionRefusedError"))

        class Breaking(FakeTransport):
            def send(self, body):
                raise BrokenPipeError("x")
        t = Breaking()
        rpc = HostedRpc(t, KEY, SIGN_KEY, lambda: self.now[0])
        rpc.set_hosts(["10.0.0.1:10000"])
        rpc.send("btrecord", {"queryBtRecord": ID36}, lambda dn, code: None)
        for _ in range(12):
            self.now[0] += 0.1
            rpc.tick()
        t.up = True
        try:
            rpc.deliver_connected()   # the first frame leaves here, outside any pcall: the error may also surface
        except Exception:
            pass
        for _ in range(12):
            self.now[0] += 0.1
            rpc.tick()
        self.assertEqual(rpc.failure, ("error", "BrokenPipeError"))

    BAD_BTRECORD = wire.f_bytes(1019, b"\x0a\x05ab")   # a length-delimited field that runs past its end: DecodeError

    def test_an_undecodable_reply_is_an_error_failure_and_the_client_calls_no_callback(self):
        self.ask()
        self.connect()
        self.rpc.deliver(self.clear(wire.f_varint(1, 101) + self.BAD_BTRECORD))
        self.assertEqual(self.rpc.failure, ("error", "DecodeError"))
        self.assertEqual(self.replies, [])
        self.assertTrue(any("proto decode failed" in m for m in self.rpc.logs()))

    def test_an_undecodable_push_does_the_same(self):
        self.ask()
        self.connect()
        self.rpc.deliver(bytes([0x06]) + wire.f_varint(1, 7) + wire.f_bytes(14, b"\x0a\x05ab"))
        self.assertEqual(self.rpc.failure, ("error", "DecodeError"))
        self.assertEqual(self.replies, [])
        self.assertTrue(any("proto decode failed" in m for m in self.rpc.logs()))

    def test_an_unknown_action_is_a_value_error_failure_and_nothing_is_sent(self):
        self.rpc.send("btrecord", {"noSuchAction": {}}, lambda dn, code: self.replies.append((dn, code)))
        self.tick(1.0)
        self.t.up = True
        self.rpc.deliver_connected()
        self.tick(1.0)
        self.assertEqual(self.rpc.failure, ("error", "ValueError"))
        self.assertEqual(self.t.frames, [])

    def test_a_good_run_keeps_failure_none(self):
        self.ask()
        self.connect()
        self.rpc.deliver(self.clear(self.dn(101, record=ID36)))
        self.assertEqual(len(self.replies), 1)
        self.assertIsNone(self.rpc.failure)

    def test_the_first_failure_is_not_overwritten_by_a_second(self):
        self.ask()
        self.connect()
        self.rpc.deliver(self.clear(wire.f_varint(1, 101) + self.BAD_BTRECORD))
        self.rpc._fail("error", "Second")
        self.assertEqual(self.rpc.failure, ("error", "DecodeError"))

    def test_a_reply_without_a_decode_is_a_failure_and_never_calls_back(self):
        self.ask()
        self.rpc._reply(1, "")
        self.assertEqual(self.rpc.failure, ("error", "MissingDecode"))
        self.assertEqual(self.replies, [])

    def test_ei_reporter_sinks_are_listed_as_ui_and_analytics(self):
        from gamelab.client.hosted import stand_ins
        s = stand_ins()
        for n in ("ed.EventReporter.SendEvent", "ed.EventReporter.ReportUA"):
            self.assertIn(n, s["UI"])
            self.assertNotIn(n, s["app-config"])

    def test_stand_ins_are_grouped(self):
        from gamelab.client.hosted import stand_ins
        s = stand_ins()
        self.assertEqual(sorted(s), ["UI", "app-config", "native"])
        self.assertIn("network.sign", s["native"])


PTOKEN, ITOKEN = "p" * 31 + "A", "i" * 31 + "B"   # synthetic app token and iToken
SYNTH_FILTER = {"ignoreProto": ["conn.heartbeat"], "checkedProto": ["conn.login"],
                "signProto": ["conn.sdkLogin", "conn.login", "conn.reconnect", "land_battle"]}   # same shape as Game.json


def game_filter():
    """The real protoFilter of Game.json when the work folder has it, a synthetic one of the same shape otherwise."""
    import json
    path = host.igame_dir() / "jsone" / "Game.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))["protoFilter"]
    return SYNTH_FILTER


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class HostedLoginTests(unittest.TestCase):
    """sdkLogin and login through the client's own LoginProxy, the heartbeat, the proto filter (OPT-30 step 2)."""

    def setUp(self):
        from google.protobuf import message_factory
        from gamelab.client.hosted import HostedRpc
        self.mf, self.pool = message_factory, host.pool()
        self.now = [0.0]
        self.t = FakeTransport()
        self.rpc = HostedRpc(self.t, KEY, SIGN_KEY, lambda: self.now[0])
        self.cfg = {"host": {"gate": ["10.0.0.1:10000"], "aoi": ["10.0.0.2:10001"]}, "protoFilter": game_filter()}
        self.rpc.configure(self.cfg)
        self.out = []

    def cls(self, name):
        return self.mf.GetMessageClass(self.pool.FindMessageTypeByName(name))

    def tick(self, seconds, step=0.5):
        for _ in range(int(round(seconds / step))):
            self.now[0] += step
            self.rpc.tick()

    def up(self, i=-1):
        from gamelab.server import codec
        flag, sign, pb = codec.open_body(self.t.frames[i], KEY)
        return flag, sign, pb, self.cls("cs.Up").FromString(pb)

    def dn_body(self, token, **kw):
        """A clear signed reply (flag 0x14): sign(pb) in front of the cs.Dn bytes, like codec.encode_reply."""
        from gamelab.server import codec
        m = self.cls("cs.Dn")(cliSeq=kw.pop("cli_seq"))
        if "sdk" in kw:
            m.conn.sdkLogin.iToken, m.conn.sdkLogin.isNewAccount = kw.pop("sdk")
        if "login" in kw:
            m.conn.login.startCliSeq, m.conn.login.needReportYiDunToken = kw.pop("login")
        pb = m.SerializeToString()
        if token is None:
            return bytes([0x04]) + pb
        return bytes([0x14]) + codec.sign(pb, token, SIGN_KEY) + pb

    def connect(self):
        self.tick(1.0)
        self.t.up = True
        self.rpc.deliver_connected()

    def sdk(self, reply_token=PTOKEN):
        self.rpc.sdk_login({"appID": 1, "appUID": "u", "pToken": PTOKEN, "isDebug": False, "svrLang": 1},
                           lambda r, e: self.out.append(("sdk", r, e)))
        if not self.t.up:
            self.connect()
        self.rpc.deliver(self.dn_body(reply_token, cli_seq=101, sdk=(ITOKEN, True)))

    def game(self, start=500, yidun=True, cli_seq=102):
        self.rpc.game_login({"appID": 1, "appUID": "u", "lang": 1, "timeZone": 0, "svrID": 1, "iToken": ITOKEN,
                             "cliVersion": "1.0.0"}, lambda r, e: self.out.append(("game", r, e)))
        self.tick(0.5)
        self.rpc.deliver(self.dn_body(ITOKEN, cli_seq=cli_seq, login=(start, yidun)))

    def test_host_data_is_the_clients_own_pick(self):
        self.assertEqual(self.rpc.host_data(), ("10.0.0.1", 10000))

    def test_sdk_reply_keeps_svr_id_and_itoken(self):
        self.sdk()
        self.assertEqual(self.rpc.sdk_reply, (0, ITOKEN))

    def test_send_async_queues_the_request_like_send(self):
        self.rpc.send_async("btrecord", {"queryBtRecord": ID36}, lambda dn, code: None)
        self.tick(1.0)
        self.t.up = True
        self.rpc.deliver_connected()
        self.tick(1.0)
        self.assertEqual(len(self.t.frames), 1)
        _, up = self.up_msg(0)
        self.assertEqual(up.btrecord.queryBtRecord, ID36)

    def up_msg(self, i):
        from gamelab.server import codec
        flag, _, pb = codec.open_body(self.t.frames[i], KEY)
        return flag, self.cls("cs.Up").FromString(pb)

    def test_a_push_handler_that_raises_is_counted_and_a_reply_error_still_raises(self):
        from lupa.lua54 import LuaError
        self.rpc._lua.execute("NETS.rpc.handlers[IGame.NetworkHandler.OnMsg] = function() error('boom') end")
        self.rpc.deliver(bytes([0x06]) + b"")
        self.assertEqual(self.rpc.push_errors, 1)
        with self.assertRaises(LuaError):
            self.rpc.deliver(bytes([0x04]) + b"")
        self.assertEqual(self.rpc.push_errors, 1)

    def test_an_explicit_pool_is_the_one_the_stand_ins_use(self):
        from gamelab.client.hosted import HostedRpc
        marker = object()
        self.assertIs(HostedRpc(self.t, KEY, SIGN_KEY, lambda: 0.0, pool=marker)._pool, marker)

    def test_sdk_login_is_signed_with_the_app_token_and_flagged_0x30(self):
        from gamelab.server import codec
        self.rpc.sdk_login({"appID": 1, "appUID": "u", "pToken": PTOKEN, "isDebug": False, "svrLang": 1},
                           lambda r, e: self.out.append((r, e)))
        self.assertEqual(self.t.frames, [])
        self.connect()
        self.assertEqual(len(self.t.frames), 1)
        flag, sign, pb, up = self.up()
        self.assertEqual(flag, 0x30)
        self.assertEqual(sign, codec.sign(pb, PTOKEN, SIGN_KEY))
        self.assertEqual((up.cliSeq, up.conn.sdkLogin.pToken), (101, PTOKEN))

    def test_login_is_signed_with_the_reply_itoken(self):
        from gamelab.server import codec
        self.sdk()
        self.assertEqual(self.out, [("sdk", {"isNewAccount": True}, None)])
        self.assertEqual(self.rpc.login_state(), "sdk")
        self.game()
        flag, sign, pb, up = self.up(1)
        self.assertEqual(flag, 0x30)
        self.assertEqual(sign, codec.sign(pb, ITOKEN, SIGN_KEY))
        self.assertNotEqual(sign, codec.sign(pb, PTOKEN, SIGN_KEY))
        self.assertEqual((up.cliSeq, up.conn.login.iToken), (102, ITOKEN))

    def test_wrong_or_missing_signature_is_refused_and_nothing_more_is_sent(self):
        for reply_token in ("w" * 31 + "Z", None):
            self.setUp()
            self.rpc.sdk_login({"appID": 1, "appUID": "u", "pToken": PTOKEN, "isDebug": False, "svrLang": 1},
                               lambda r, e: self.out.append((r, e)))
            self.connect()
            self.rpc.deliver(self.dn_body(reply_token, cli_seq=101, sdk=(ITOKEN, False)))
            code = self.rpc._lua.eval("enum.Code.SignCheckFailed")
            self.assertEqual(self.out, [(None, code)])
            self.assertEqual(self.rpc.login_state(), "none")
            n = len(self.t.frames)
            self.tick(30.0)
            self.assertEqual(len(self.t.frames), n)
            logs = self.rpc.logs()
            self.assertTrue(any("signature verify failed" in m for m in logs))
            self.assertIn("U showNetConfirm", logs)   # the client's own error dialog

    def test_login_before_sdk_login_is_refused(self):
        with self.assertRaises(ValueError):
            self.rpc.game_login({"appID": 1, "appUID": "u"}, lambda r, e: None)
        self.assertEqual((self.t.calls, self.t.frames), ([], []))

    def test_start_cli_seq_sets_the_next_request(self):
        self.sdk()
        self.game(start=500)
        login = self.out[1][1].pop("login")   # the message itself (OPT-72); the other keys are as before
        self.assertEqual((login.DESCRIPTOR.full_name, login.startCliSeq), ("conn.Dn_Login", 500))
        self.assertEqual(self.out[1], ("game", {"needReportYiDunToken": True, "startCliSeq": 500, "uid": 0}, None))
        self.assertEqual(self.rpc.login_state(), "game")
        self.rpc.send("btrecord", {"queryBtRecord": ID36}, lambda dn, c: None)
        self.tick(0.5)
        flag, sign, pb, up = self.up()
        self.assertEqual(up.cliSeq, 501)

    def test_need_report_yidun_token_false_is_reported_false(self):
        self.sdk()
        self.game(yidun=False)
        self.assertFalse(self.out[1][1]["needReportYiDunToken"])

    def test_btrecord_is_unsigned_under_the_real_filter(self):
        self.assertNotIn("btrecord", self.cfg["protoFilter"].get("signProto", []))
        self.sdk()
        self.game()
        self.rpc.send("btrecord", {"queryBtRecord": ID36}, lambda dn, c: None)
        self.tick(0.5)
        flag, sign, pb, up = self.up()
        self.assertEqual((flag, sign), (0x20, b""))
        self.assertEqual(up.btrecord.queryBtRecord, ID36)

    def test_the_filter_comes_from_the_config_not_a_constant(self):
        from gamelab.server import codec
        self.setUp()
        self.rpc.configure({**self.cfg, "protoFilter": {**self.cfg["protoFilter"],
                                                         "signProto": self.cfg["protoFilter"]["signProto"] + ["btrecord"]}})
        self.sdk()
        self.game()
        self.rpc.send("btrecord", {"queryBtRecord": ID36}, lambda dn, c: None)
        self.tick(0.5)
        flag, sign, pb, up = self.up()
        self.assertEqual(flag, 0x30)
        self.assertEqual(sign, codec.sign(pb, ITOKEN, SIGN_KEY))

    def heartbeats(self):
        n = 0
        for i in range(len(self.t.frames)):
            up = self.up(i)[3]
            n += int(up.HasField("conn") and up.conn.HasField("heartbeat"))
        return n

    def test_one_heartbeat_per_interval_and_none_sooner(self):
        self.sdk()
        self.game()
        interval = self.rpc._lua.eval("ed.Rpc:GetHeart()._heart_check_interval")
        self.assertGreater(interval, 0)
        self.tick(interval - 1.0)
        self.assertEqual(self.heartbeats(), 0)
        self.tick(2.0)
        self.assertEqual(self.heartbeats(), 1)
        self.assertEqual(self.t.frames[-1][0] & 0x30, 0)   # conn.heartbeat is in ignoreProto, and no flag bit of sign
        self.tick(0.5)
        self.assertEqual(self.heartbeats(), 1)

    def test_no_heartbeat_before_the_game_login(self):
        self.sdk()
        self.tick(60.0)
        self.assertEqual(self.heartbeats(), 0)

    def test_configure_refuses_an_empty_gate_and_a_missing_filter(self):
        with self.assertRaises(ValueError):
            self.rpc.configure({"host": {"gate": [], "aoi": []}, "protoFilter": {}})
        with self.assertRaises(ValueError):
            self.rpc.configure({"host": {"gate": ["1.2.3.4:1"]}})


if __name__ == "__main__":
    unittest.main()
