"""gamelab.client.session: the records session against a fake server (OPT-30, step 5). Synthetic keys and ids; the
parts that run the game's Lua skip without WORK/igame. `parse_list` needs nothing."""
import unittest

from gamelab import wire
from gamelab.client import session as sess
from gamelab.client.transport import MemoryTransport
from gamelab.server import codec
from gamelab.sim import host

KEY, SIGN_KEY = b"0123456789abcdef", b"fedcba9876543210"
PTOKEN, ITOKEN = "p" * 31 + "A", "i" * 31 + "B"
CFG = {"host": {"gate": ["127.0.0.1:1"], "aoi": []},
       "protoFilter": {"ignoreProto": ["conn.heartbeat"], "checkedProto": ["conn.login"],
                       "signProto": ["conn.sdkLogin", "conn.login", "conn.reconnect", "land_battle"]}}
TEMPLATE = {"sdk": {"appID": 1, "appUID": "u", "pToken": PTOKEN, "isDebug": False, "svrLang": 1},
            "login": {"appID": 1, "appUID": "u", "lang": 1, "cliVersion": "1.0.0"}}
LOGIN_UID = 424242   # the made-up uid of the fake server's login reply
A, B, C = ("a" * 35 + "1", "b" * 35 + "2", "c" * 35 + "3")


def list_reply(ids, svr_ms=777):
    """A cs.Dn of btrecord.recommendBtRecord with one record per id (cs.proto 1019, btrecord 3, records 1, entry 2, btID 1)."""
    recs = b"".join(wire.f_bytes(1, wire.f_bytes(2, wire.f_str(1, i))) for i in ids)
    return wire.f_varint(3, svr_ms) + wire.f_bytes(1019, wire.f_bytes(3, recs))


class ParseListTests(unittest.TestCase):
    def test_ids_in_order_with_duplicates_and_svr_ms(self):
        self.assertEqual(sess.parse_list(list_reply([A, B, A])), (777, [A, B, A]))

    def test_empty_list_and_missing_body(self):
        self.assertEqual(sess.parse_list(list_reply([])), (777, []))
        self.assertEqual(sess.parse_list(wire.f_varint(3, 5)), (5, []))


OTHER_FLAGS = ("BossRace_WeeklyEntry",)   # any flag but the arena's: a real login always lists some


def add_flags(login, names):
    types = login.DESCRIPTOR.file.pool.FindEnumTypeByName("enumx.FlagType").values_by_name
    for n in names:
        login.user.flags.add().key.type = types["FlagType_" + n].number


class FakeServer(MemoryTransport):
    """A MemoryTransport that answers each request; replies are delivered by `pump`, never inside `send`."""

    def __init__(self, clock, lists=None, stored=(), **opts):
        super().__init__()
        self.clock, self.lists, self.opts = clock, lists or {}, opts
        self.seen, self.times, self.queue, self.svr = [], [], [], 0

    def send(self, body):
        super().send(body)
        req = codec.decode_request(body, KEY)
        self.seen.append((req["id"], req["payload"]))
        self.times.append(self.clock())
        if self.opts.get("yidun_push") == req["id"]:   # push.Push needReportYiDunToken (22), just before the reply
            self.queue.append(bytes([0x06]) + wire.f_varint(1, 1) + wire.f_varint(22, 1))
        self.answer(req)

    def reply(self, msg_id, payload, req, token=None, svr_ms=1000):
        self.svr += 1
        self.queue.append(codec.encode_reply(msg_id, payload, req["cliSeq"], self.svr, svr_ms, token, SIGN_KEY))

    def answer(self, req):
        o, pool = self.opts, host.pool()
        cls = lambda n: __import__("google.protobuf.message_factory", fromlist=["x"]).GetMessageClass(  # noqa: E731
            pool.FindMessageTypeByName(n))
        if req["id"] == "11/1":
            m = cls("conn.Dn_SDKLogin")(svrID=7, iToken=ITOKEN, isNewAccount=o.get("new_account", False))
            self.reply("11/1", m.SerializeToString(), req, o.get("sdk_token", PTOKEN))
        elif req["id"] == "11/12":
            if o.get("close_after_sdk"):
                self.queue.append("close")
                return
            m = cls("conn.Dn_Login")(startCliSeq=500, needReportYiDunToken=o.get("yidun", False))
            m.user.uid = o.get("login_uid", LOGIN_UID)
            add_flags(m, o.get("flags", OTHER_FLAGS))
            self.reply("11/12", m.SerializeToString(), req, ITOKEN)
        elif req["id"] == "1019/3":
            grp = next(v for n, w, v in wire.parse(req["payload"]) if n == 1)
            if o.get("silent_list"):
                return
            if o.get("refuse_list"):
                self.svr += 1
                self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000,
                                                     1002 if o["refuse_list"] is True else o["refuse_list"]))
                return
            ids = self.lists.get(grp, [])
            recs = b"".join(wire.f_bytes(1, wire.f_bytes(2, wire.f_str(1, i))) for i in ids)
            self.reply("1019/3", recs, req, None, svr_ms=900 + grp)
        elif req["id"] == "1019/1":
            if o.get("control"):
                self.queue.append(bytes([0x0C]) + b"bye")
            elif req["payload"].decode() in o.get("refuse_one", {}):   # {record id: code}
                self.svr += 1
                self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, o["refuse_one"][req["payload"].decode()]))
            elif o.get("refuse_query"):
                self.svr += 1
                self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, 1002))
            else:
                self.reply("1019/1", wire.f_str(1, req["payload"].decode()), req, None)

    def pump(self, timeout=0):
        n = 0
        while self.queue:
            item = self.queue.pop(0)
            if item == "close":
                self._drop()
            else:
                self.on_message(item)
            n += 1
        return n


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class SessionTests(unittest.TestCase):
    def run_session(self, groups, known=(), lists=None, max_requests=600, reply_timeout=None, transport=None, **opts):
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = (transport or FakeServer)(clock, lists, **opts)
        kw = {} if reply_timeout is None else {"reply_timeout": reply_timeout}   # None: the session's default
        s = sess.RecordsSession(t, KEY, SIGN_KEY, CFG, TEMPLATE, groups, known, pace=2.0, max_requests=max_requests,
                                clock=clock, expect_uid=None, **kw)
        return s.run(), t

    def queried(self, t):
        return [p.decode() for i, p in t.seen if i == "1019/1"]

    def test_lists_then_queries_only_what_is_not_stored_and_once(self):
        out, t = self.run_session([10, 20], known={B}, lists={10: [A, B, A], 20: []})
        self.assertIsNone(out.stop)
        self.assertEqual(self.queried(t), [A])                    # B is stored, A is listed twice
        self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12", "1019/3", "1019/1", "1019/3"])
        self.assertEqual(out.groups, [{"grp": 10, "svr_ms": 910, "listed": 3, "queried": 1},
                                      {"grp": 20, "svr_ms": 920, "listed": 0, "queried": 0}])
        self.assertEqual((out.requests, out.queried, out.skipped_stored), (5, 1, 1))

    def test_list_request_shape(self):
        out, t = self.run_session([10])
        payload = next(p for i, p in t.seen if i == "1019/3")
        self.assertEqual([(n, v) for n, w, v in wire.parse(payload)], [(1, 10), (2, 1)])   # btGroupID, checkOwnedLineup

    def test_requests_are_at_least_pace_apart(self):
        out, t = self.run_session([10], lists={10: [A, B]})
        gaps = [b - a for a, b in zip(t.times, t.times[1:])]
        self.assertTrue(all(g >= 2.0 for g in gaps), gaps)

    def test_budget_mid_group_stops_cleanly_and_the_group_is_not_finished(self):
        out, t = self.run_session([10], lists={10: [A, B]}, max_requests=4)   # sdk, login, list, one query
        self.assertEqual((out.stop, out.code, out.requests, out.queried), ("budget", 9, 4, 1))
        self.assertEqual(out.groups, [])
        self.assertEqual(self.queried(t), [A])

    def test_refusal(self):
        out, _ = self.run_session([10], refuse_list=True)
        self.assertEqual((out.stop, out.code), ("refusal", 3))
        out, t = self.run_session([10], lists={10: [A]}, refuse_query=True)
        self.assertEqual((out.stop, out.code, out.groups), ("refusal", 3, []))

    def test_a_record_that_is_gone_is_counted_and_the_run_goes_on(self):
        out, t = self.run_session([10, 20], lists={10: [A, B], 20: [C]}, refuse_one={A: sess.RECORD_GONE})
        self.assertEqual((out.stop, out.code, out.gone, out.gone_in, out.queried), (None, 0, 1, {10: 1}, 2))
        self.assertEqual(self.queried(t), [A, B, C])
        self.assertEqual([(g["listed"], g["queried"]) for g in out.groups], [(2, 1), (1, 1)])

    def test_another_code_of_a_record_and_a_gone_list_stop(self):
        for code in (sess.RECORD_GONE - 1, sess.RECORD_GONE + 1, 5001, 1002):
            with self.subTest(code=code):
                out, t = self.run_session([10, 20], lists={10: [A, B], 20: [C]}, refuse_one={A: code})
                self.assertEqual((out.stop, out.code, out.gone, self.queried(t)), ("refusal", 3, 0, [A]))
        out, t = self.run_session([10, 20], refuse_list=sess.RECORD_GONE)     # the code answers a list, not a record
        self.assertEqual((out.stop, out.gone, [i for i, _ in t.seen].count("1019/3")), ("refusal", 0, 1))

    def test_a_kick_and_another_account_stop_as_before(self):
        out, _ = self.run_session([10], lists={10: [A, B]}, control=True)
        self.assertEqual((out.stop, out.gone), ("control", 0))

    def test_signature_failure(self):
        out, _ = self.run_session([10], sdk_token="x" * 32)
        self.assertEqual((out.stop, out.code), ("signature", 4))

    def test_disconnect(self):
        out, _ = self.run_session([10], close_after_sdk=True)
        self.assertEqual((out.stop, out.code), ("disconnect", 5))

    def test_control_frame(self):
        out, _ = self.run_session([10], lists={10: [A]}, control=True)
        self.assertEqual((out.stop, out.code), ("control", 6))

    def test_yidun_token_wanted(self):
        out, t = self.run_session([10], yidun=True)
        self.assertEqual((out.stop, out.code), ("yidun", 7))
        self.assertNotIn("1019/3", [i for i, _ in t.seen])

    def test_a_push_that_wants_a_yidun_token_stops_every_class_at_once(self):
        def run(cls, server, args, **opts):
            now = [0.0]

            def clock():
                now[0] += 0.05
                return now[0]
            t = server(clock, {10: [A, B]}, **opts)
            return cls(t, KEY, SIGN_KEY, CFG, TEMPLATE, *args, pace=2.0, clock=clock, expect_uid=None).run(), t
        for cls, server, args, first in (
                (sess.RecordsSession, FakeServer, ([10],), "1019/3"),
                (sess.PanelSession, PanelServer, (["dura", "charms"],), "1083/1"),
                (sess.ArenaSession, ArenaServer, (), "1032/1"),
                (sess.ShareSession, ShareServer, ([(6, 900001), (6, 900002)],), "1116/2")):
            for at in ("11/1", "11/12", first):
                with self.subTest(cls=cls.__name__, at=at):
                    out, t = run(cls, server, args, yidun_push=at)
                    self.assertEqual((out.stop, out.code), ("yidun", 7))
                    self.assertEqual(t.seen[-1][0], at)     # nothing after it
            self.assertIsNone(run(cls, server, args)[0].stop)   # the control: the same run without the push

    def test_a_new_account_stops_before_the_game_login(self):
        out, t = self.run_session([10], new_account=True)
        self.assertEqual((out.stop, out.code, out.detail), ("account", 13, "NewAccount"))
        self.assertEqual([i for i, _ in t.seen], ["11/1"])

    def test_a_request_the_lua_makes_by_itself_ends_a_records_run_and_is_not_sent(self):
        class Rogue(sess.RecordsSession):
            def _logged_in(self, login):
                self.rpc.send("gem", {"openPanel": {}}, lambda d, c: None)   # straight into the client's queue
        for ids, stop, sent in ((sess.RECORDS_WIRE_IDS, ("error", "Refused"), False), (None, (None, None), True)):
            now = [0.0]

            def clock():
                now[0] += 0.05
                return now[0]
            t = PanelServer(clock, {10: [A]})
            t.allowed_ids, t.request_key = ids, KEY
            out = Rogue(t, KEY, SIGN_KEY, CFG, TEMPLATE, [10], pace=2.0, clock=clock, expect_uid=None).run()
            self.assertEqual(((out.stop, out.detail), "1084/1" in [i for i, _ in t.seen]), (stop, sent))
            self.assertEqual(len(t.sent), len(t.seen))

    def test_reply_timeout(self):
        out, _ = self.run_session([10], silent_list=True, reply_timeout=5.0)
        self.assertEqual((out.stop, out.code), ("timeout", 8))

    def test_silent_server_is_a_timeout_at_the_default_not_the_clients_own_disconnect(self):
        """Failing before the fix: the default (30 s) let the client's TickReconnect (20 s) close first: exit 5."""
        out, _ = self.run_session([10], silent_list=True)
        self.assertEqual((out.stop, out.code), ("timeout", 8))
        self.assertLess(sess.RecordsSession.__init__.__kwdefaults__["reply_timeout"], 20)

    def test_a_refused_connect_is_a_disconnect_with_the_class_name(self):
        class Refusing(FakeServer):
            def connect(self, host_, port):
                raise ConnectionRefusedError("10.9.8.7 secret host")
        out, _ = self.run_session([10], transport=Refusing)
        self.assertEqual((out.stop, out.code, out.detail), ("disconnect", 5, "ConnectionRefusedError"))
        self.assertNotIn("secret", str(vars(out)))

    def test_a_send_that_raises_is_an_error_stop(self):
        class Breaking(FakeServer):
            def send(self, body):
                if len(self.seen) >= 2:
                    raise BrokenPipeError("gone")
                super().send(body)
        out, _ = self.run_session([10], transport=Breaking)
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "BrokenPipeError"))

    def test_a_protocol_error_from_the_transport_is_an_error_stop_and_closes(self):
        from gamelab.client.transport import ProtocolError

        class Bad(FakeServer):
            def pump(self, timeout=0):
                if len(self.seen) >= 3:
                    raise ProtocolError("empty body")
                return super().pump(timeout)
        out, t = self.run_session([10], transport=Bad)
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "ProtocolError"))
        self.assertFalse(t.is_connected())

    def test_a_lua_error_from_a_reply_is_an_error_stop(self):
        from unittest import mock
        from lupa.lua54 import LuaError
        from gamelab.client import hosted
        with mock.patch.object(hosted.HostedRpc, "deliver", mock.Mock(side_effect=LuaError("boom"))):
            out, _ = self.run_session([10])
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "LuaError"))

    def test_an_undecodable_reply_is_an_error_stop_long_before_the_reply_timeout(self):
        class BadQuery(FakeServer):
            def answer(self, req):
                if req["id"] == "1019/1":   # a field that runs past its end: the decode stand-in raises DecodeError
                    self.queue.append(bytes([0x04]) + wire.f_varint(1, req["cliSeq"]) + wire.f_bytes(1019, b"\x0a\x05ab"))
                else:
                    super().answer(req)
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = BadQuery(clock, {10: [A]})
        s = sess.RecordsSession(t, KEY, SIGN_KEY, CFG, TEMPLATE, [10], (), pace=2.0, clock=clock, expect_uid=None)
        out = s.run()
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "DecodeError"))
        self.assertLess(now[0], 8.0 + s.reply_timeout / 3)   # sdk, login, list, pace: the 15 s wait never ran

    def test_a_record_reply_with_a_uint64_of_2_63_or_more_is_delivered_unchanged(self):
        """OPT-57: stat.heal = 2^64-1 used to raise OverflowError in the stand-in and the session waited out its timeout."""
        from unittest import mock
        from google.protobuf import message_factory
        from gamelab.client import hosted

        def heal_reply(cli_seq):
            m = message_factory.GetMessageClass(host.pool().FindMessageTypeByName("cs.Dn"))(cliSeq=cli_seq)
            m.btrecord.queryBtRecord.output.rounds.add().selfDyns.add().stat.heal = 2**64 - 1
            return bytes([0x04]) + m.SerializeToString()

        class HealQuery(FakeServer):
            def answer(self, req):
                if req["id"] == "1019/1":
                    self.sent_reply = heal_reply(req["cliSeq"])
                    self.queue.append(self.sent_reply)
                else:
                    super().answer(req)
        got = []
        orig = hosted.HostedRpc.send

        def send(self, module, body, cb):
            return orig(self, module, body, (lambda d, c: (got.append((module, d, c)), cb(d, c))[1]))
        with mock.patch.object(hosted.HostedRpc, "send", send):
            out, t = self.run_session([10], lists={10: [A]}, transport=HealQuery)
        self.assertIsNone(out.stop)
        self.assertEqual((out.requests, out.queried), (4, 1))
        queried = [d for module, d, c in got if c is None][-1]
        self.assertEqual(queried, t.sent_reply[1:])   # the cs.Dn bytes as the server sent them, flag byte off

    def test_a_reply_that_missed_the_decode_table_stops_the_run(self):
        from unittest import mock
        from gamelab.client import hosted
        orig = hosted.HostedRpc._reply
        calls = []

        def reply(self, key, h):
            calls.append(key)
            return orig(self, key, "" if len(calls) == 1 else h)   # the list reply of the first group
        with mock.patch.object(hosted.HostedRpc, "_reply", reply):
            out, _ = self.run_session([10], lists={10: [A]})
        self.assertEqual((out.stop, out.code, out.detail, out.groups), ("error", 10, "MissingDecode", []))

    def test_closes_the_transport_and_never_reports_its_own_close_as_a_disconnect(self):
        out, t = self.run_session([10])
        self.assertIsNone(out.stop)
        self.assertFalse(t.is_connected())


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class AccountCheckTests(unittest.TestCase):
    """ENV-2 step 3: the login reply's uid is compared with the account the run was started for."""

    def start(self, expect_uid, cls=sess.RecordsSession, args=([10],), transport=None, **opts):
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = (transport or FakeServer)(clock, {10: [A]}, **opts)
        kw = {} if expect_uid is Ellipsis else {"expect_uid": expect_uid}
        return cls(t, KEY, SIGN_KEY, CFG, TEMPLATE, *args, pace=2.0, clock=clock, **kw), t

    def test_a_matching_uid_continues(self):
        s, t = self.start(LOGIN_UID)
        out = s.run()
        self.assertIsNone(out.stop)
        self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12", "1019/3", "1019/1"])

    def test_a_mismatch_stops_after_two_requests_with_code_13_and_closes(self):
        s, t = self.start(LOGIN_UID + 1)
        out = s.run()
        self.assertEqual((out.stop, out.code, out.requests), ("account", 13, 2))
        self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12"])
        self.assertTrue(t._closed)

    def test_a_reply_without_a_user_is_a_mismatch(self):
        s, t = self.start(LOGIN_UID, login_uid=0)
        self.assertEqual(s.run().stop, "account")

    def test_the_mismatch_comes_before_the_captcha_check(self):
        s, t = self.start(LOGIN_UID + 1, yidun=True)
        self.assertEqual(s.run().stop, "account")

    def test_an_omitted_expect_uid_is_a_type_error_in_all_three_classes(self):
        for cls, args in ((sess.RecordsSession, ([10],)), (sess.PanelSession, (["dura"],)),
                          (sess.ArenaSession, ())):
            with self.subTest(cls=cls.__name__), self.assertRaises(TypeError):
                self.start(Ellipsis, cls, args)

    def test_none_is_allowed_on_a_loopback_transport_and_means_no_check(self):
        s, t = self.start(None, login_uid=5)
        self.assertIsNone(s.run().stop)

    def test_none_on_a_live_transport_is_refused_before_connecting(self):
        class Live(FakeServer):
            live = True
        for cls, args in ((sess.RecordsSession, ([10],)), (sess.PanelSession, (["dura"],)), (sess.ArenaSession, ())):
            with self.subTest(cls=cls.__name__), self.assertRaises(ValueError):
                self.start(None, cls, args, transport=Live)
        s, t = self.start(LOGIN_UID, transport=Live)   # a uid on a live transport is accepted
        self.assertEqual(t.sent, [])

    def test_the_hosted_login_result_carries_the_uid(self):
        for login_uid, want in ((LOGIN_UID, LOGIN_UID), (0, 0)):
            with self.subTest(login_uid=login_uid):
                s, t = self.start(None, login_uid=login_uid)
                got, orig = [], s.rpc.game_login
                s.rpc.game_login = lambda fields, cb, orig=orig: orig(fields, lambda r, e: (got.append(r), cb(r, e))[1])
                s.run()
                self.assertEqual([r["uid"] for r in got], [want])   # the result `run` compares with expect_uid


class PanelServer(FakeServer):
    """Answers the openPanel requests (module field numbers 1129, 1137, 1083, 1084, action 1) with an empty reply."""

    def answer(self, req):
        if req["id"] in ("1129/1", "1137/1", "1083/1", "1084/1"):
            if self.opts.get("refuse") == req["id"]:
                self.svr += 1
                self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, 1002))
            else:
                self.reply(req["id"], b"", req, None)
        else:
            super().answer(req)


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class PanelSessionTests(unittest.TestCase):
    def run_panels(self, panels, **opts):
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = PanelServer(clock, **opts)
        s = sess.PanelSession(t, KEY, SIGN_KEY, CFG, TEMPLATE, panels, pace=2.0, clock=clock, expect_uid=None)
        return s.run(), t

    def test_order_is_sdk_login_then_the_panels_in_the_order_given_at_least_pace_apart(self):
        out, t = self.run_panels(["dura", "dream-realm", "legend-trial"])
        self.assertIsNone(out.stop)
        self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12", "1083/1", "1129/1", "1137/1"])
        self.assertTrue(all(p == b"" for i, p in t.seen[2:]))   # `{openPanel = {}}`: an empty action message
        self.assertTrue(all(b - a >= 2.0 for a, b in zip(t.times, t.times[1:])), t.times)
        self.assertEqual([g["grp"] for g in out.groups], ["dura", "dream-realm", "legend-trial"])
        self.assertEqual(out.requests, 5)

    def test_a_refusal_on_the_first_panel_stops_and_later_panels_are_not_sent(self):
        out, t = self.run_panels(["dream-realm", "dura"], refuse="1129/1")
        self.assertEqual((out.stop, out.code, out.groups), ("refusal", 3, []))
        self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12", "1129/1"])

    def test_charms_sends_one_empty_gem_open_panel(self):
        out, t = self.run_panels(["charms"])
        self.assertIsNone(out.stop)
        self.assertEqual(t.seen[2:], [("1084/1", b"")])   # one frame after the two logins
        self.assertEqual((out.requests, [g["grp"] for g in out.groups]), (3, ["charms"]))


PANEL_IDS = ("1032/1", "1032/7", "1032/8")


def panel_bytes(ticket=3, challenging=True, refresh=1, weekly=False):
    """A `Dn_OpenPanel` (3 ticketCnt, 5 isChallenging, 6 refreshCnt, 14 weeklyReport)."""
    return (wire.f_varint(3, ticket) + wire.f_varint(5, int(challenging)) + wire.f_varint(6, refresh)
            + (wire.f_bytes(14, wire.f_varint(1, 1)) if weekly else b""))


class ArenaServer(FakeServer):
    """Answers the arena requests: `panels` (a list consumed per openPanel, the last one repeats), `users`/`robots`
    in the queryOppo reply, `his` (battleIDs, "" for an entry without one); `refuse` an id or `no_panel_body`."""

    def answer(self, req):
        o = self.opts
        if req["id"] in o.get("refuse", ()) or (req["id"] == "1019/1" and req["payload"].decode() in o.get("refuse_ids", ())):
            self.svr += 1
            self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, 1002))
        elif req["id"] == "1032/1":
            if o.get("no_panel_body"):   # a reply that carries a different module's body
                self.queue.append(codec.encode_reply("1019/3", b"", req["cliSeq"], self.svr + 1, 1000))
                return
            seq = o.get("panels", [{}])
            self.reply("1032/1", panel_bytes(**seq[min(self.panel_calls(), len(seq) - 1)]), req, None)
        elif req["id"] == "1032/8":
            e = b"".join(wire.f_bytes(1, wire.f_bytes(1, b"")) for _ in range(o.get("users", 2)))
            e += b"".join(wire.f_bytes(1, wire.f_bytes(2, b"")) for _ in range(o.get("robots", 1)))
            self.reply("1032/8", e, req, None)
        elif req["id"] == "1032/7":
            h = b"".join(wire.f_bytes(1, wire.f_str(9, i) if i else b"") for i in o.get("his", []))
            self.reply("1032/7", h, req, None)
        else:
            super().answer(req)

    def panel_calls(self):
        return sum(1 for i, _ in self.seen if i == "1032/1") - 1


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class ArenaSessionTests(unittest.TestCase):
    def run_arena(self, what=("oppos", "history"), known=(), max_records=20, max_requests=600, **opts):
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = ArenaServer(clock, **opts)
        s = sess.ArenaSession(t, KEY, SIGN_KEY, CFG, TEMPLATE, what, known, max_records, pace=2.0,
                              max_requests=max_requests, clock=clock, expect_uid=None)
        return s.run(), t

    def ids(self, t):
        return [i for i, _ in t.seen]

    def test_request_order_and_the_state_check(self):
        out, t = self.run_arena(his=[A, B])
        self.assertIsNone(out.stop)
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1032/1", "1032/8", "1032/7", "1019/1", "1019/1", "1032/1"])
        self.assertEqual((out.users, out.robots, out.history_listed, out.fetched, out.state_after),
                         (2, 1, 2, 2, "unchanged"))
        self.assertTrue(all(b - a >= 2.0 for a, b in zip(t.times, t.times[1:])), t.times)   # pace
        out, t = self.run_arena(his=[A])
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1032/1", "1032/8", "1032/7", "1019/1", "1032/1"])

    def test_bodies_are_one_action_each(self):
        out, t = self.run_arena(his=[A])
        self.assertTrue(all(p == b"" for i, p in t.seen if i in PANEL_IDS))
        self.assertEqual([p for i, p in t.seen if i == "1019/1"], [A.encode()])

    def connected_session(self, **opts):
        """A session whose fake transport is connected and ticking, so a frame the session queued would reach `t.sent`."""
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = ArenaServer(clock, **opts)
        s = sess.ArenaSession(t, KEY, SIGN_KEY, CFG, TEMPLATE, clock=clock, expect_uid=None)
        t.connect("127.0.0.1", 1)

        def tick(n=60):
            for _ in range(n):
                now[0] += 0.25
                s.rpc.tick()
                t.pump()
                while s._connected:
                    s._connected.pop()
                    s.rpc.deliver_connected()
        return s, t, tick

    def test_forbidden_requests_never_reach_the_transport(self):
        s, t, tick = self.connected_session()
        s._challenging = True
        for module, body in (("localArena", {"refreshOppo": {}}), ("localArena", {"challenge": {}}),
                             ("localArena", {"buyTickets": {}}), ("localArena", {"openPanel": {}, "queryHis": {}}),
                             ("localArena", {}), ("flag", {"rmFlag": {}}), ("localArena", {"queryBtRecord": "x"})):
            with self.assertRaises(sess.Forbidden):
                s._send(module, body, lambda d, c: None)
        tick()
        self.assertEqual((t.seen, t.sent), ([], []))
        s._send("localArena", sess.ARENA_BODIES["openPanel"], lambda d, c: None)   # the control: an allowed one is queued
        tick()
        self.assertEqual([i for i, _ in t.seen], ["1032/1"])

    def test_a_refused_request_is_not_counted(self):
        from unittest import mock
        with mock.patch.object(sess, "ARENA_ALLOWED", frozenset()):
            out, t = self.run_arena()
        self.assertEqual(out.requests, 2)   # the two logins only

    def test_the_transport_refuses_a_frame_the_session_never_asked_for(self):
        """The hosted Lua sends 1032/2 on its own (as a push handler or timer could): the guard on the wire stops it."""
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = ArenaServer(clock)
        t.allowed_ids, t.request_key = sess.ARENA_WIRE_IDS, KEY

        class Rogue(sess.ArenaSession):
            def _group(self, g):
                self.rpc.send("localArena", {"refreshOppo": {}}, lambda d, c: None)   # straight into the client's queue
                super()._group(g)
        out = Rogue(t, KEY, SIGN_KEY, CFG, TEMPLATE, clock=clock, pace=2.0, expect_uid=None).run()
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "Refused"))
        self.assertNotIn("1032/2", self.ids(t))
        self.assertEqual(len(t.sent), len(t.seen))
        self.assertTrue(all(codec.decode_request(b, KEY)["id"] in sess.ARENA_WIRE_IDS for b in t.sent))

    def test_the_transport_check_is_off_without_allowed_ids(self):
        s, t, tick = self.connected_session()
        s.rpc.send("localArena", {"refreshOppo": {}}, lambda d, c: None)
        tick()
        self.assertEqual([i for i, _ in t.seen], ["1032/2"])

    def test_a_forbidden_request_inside_a_run_is_an_error_stop_and_sends_no_arena_frame(self):
        from unittest import mock
        with mock.patch.object(sess, "ARENA_ALLOWED", frozenset()):
            out, t = self.run_arena()
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "Forbidden"))
        self.assertEqual(self.ids(t), ["11/1", "11/12"])
        self.assertEqual(sess.EXIT["state"], 11)

    def test_not_challenging_sends_no_queryOppo(self):
        out, t = self.run_arena(panels=[{"challenging": False}], his=[A])
        self.assertIsNone(out.stop)
        self.assertNotIn("1032/8", self.ids(t))
        self.assertFalse(out.open_challenge)

    def test_empty_opponent_list_and_robots_are_counted(self):
        out, _ = self.run_arena(users=0, robots=3)
        self.assertEqual((out.stop, out.users, out.robots), (None, 0, 3))
        out, _ = self.run_arena(users=0, robots=0)
        self.assertEqual((out.stop, out.users, out.robots), (None, 0, 0))

    def test_empty_and_repeated_battle_ids(self):
        out, t = self.run_arena(his=[A, "", A, B, ""])
        self.assertEqual((out.history_listed, out.fetched), (2, 2))
        self.assertEqual([p.decode() for i, p in t.seen if i == "1019/1"], [A, B])

    def test_max_records_zero_and_a_cap(self):
        out, t = self.run_arena(his=[A, B], max_records=0)
        self.assertEqual((out.fetched, "1019/1" in self.ids(t), out.history_listed), (0, False, 2))
        out, t = self.run_arena(his=[A, B, C], max_records=2)
        self.assertEqual(out.fetched, 2)

    def test_a_known_id_is_skipped_and_counted(self):
        out, t = self.run_arena(his=[A, B], known={A})
        self.assertEqual((out.skipped_known, out.fetched), (1, 1))
        self.assertEqual([p.decode() for i, p in t.seen if i == "1019/1"], [B])

    def test_a_refused_record_stops_the_run_like_any_refusal(self):
        out, t = self.run_arena(his=[A, B], refuse_ids={A})
        self.assertEqual((out.stop, out.code, out.fetched), ("refusal", 3, 0))
        self.assertEqual(self.ids(t).count("1019/1"), 1)
        self.assertEqual(self.ids(t).count("1032/1"), 1)
        self.assertIsNone(out.state_after)   # the state was not read

    def test_a_refusal_on_queryOppo_stops_and_history_is_not_sent(self):
        out, t = self.run_arena(his=[A], refuse=("1032/8",))
        self.assertEqual((out.stop, out.code), ("refusal", 3))
        self.assertNotIn("1032/7", self.ids(t))
        self.assertEqual(self.ids(t).count("1032/1"), 1)

    def test_a_panel_reply_with_no_body_is_an_error_stop_and_nothing_follows(self):
        out, t = self.run_arena(no_panel_body=True)
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "NoPanelBody"))
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1032/1"])

    def test_budget_mid_history(self):
        out, t = self.run_arena(his=[A, B], max_requests=6)   # sdk, login, panel, oppo, his, one record
        self.assertEqual((out.stop, out.code, out.fetched), ("budget", 9, 1))
        self.assertEqual(self.ids(t).count("1032/1"), 1)

    def test_history_only_still_sends_the_second_panel(self):
        out, t = self.run_arena(what=("history",), his=[A])
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1032/1", "1032/7", "1019/1", "1032/1"])

    def test_a_changed_panel_stops_with_state(self):
        out, t = self.run_arena(panels=[{"ticket": 3}, {"ticket": 2}])
        self.assertEqual((out.stop, out.code, out.state_after), ("state", 11, "changed"))
        out, _ = self.run_arena(panels=[{"challenging": True}, {"challenging": False}])
        self.assertEqual(out.stop, "state")
        out, _ = self.run_arena(panels=[{"refresh": 1}, {"refresh": 2}])
        self.assertEqual(out.stop, "state")

    def test_a_login_that_holds_the_report_flag_or_no_flag_stops_before_any_panel(self):
        for flags in (("LocalArena_WeeklyReport",), ("BossRace_WeeklyEntry", "LocalArena_WeeklyReport"), ()):
            with self.subTest(flags=flags):
                out, t = self.run_arena(his=[A], flags=flags)
                self.assertEqual((out.stop, out.code, out.detail), ("mark", 17, "LocalArena_WeeklyReport"))
                self.assertEqual(self.ids(t), ["11/1", "11/12"])

    def test_a_weekly_report_on_the_first_panel_stops_right_after_it(self):
        out, t = self.run_arena(panels=[{"weekly": True}], his=[A])
        self.assertEqual((out.stop, out.code, out.weekly_report), ("weekly", 12, True))
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1032/1"])

    def test_a_weekly_report_appearing_on_the_second_panel_is_a_state_change(self):
        out, _ = self.run_arena(panels=[{}, {"weekly": True}])
        self.assertEqual((out.stop, out.state_after), ("state", "changed"))


class ArenaParseTests(unittest.TestCase):
    def test_parsers(self):
        dn = wire.f_bytes(1032, wire.f_bytes(1, panel_bytes(7, True, 2, True)))
        self.assertEqual(sess.parse_panel(dn), {"ticketCnt": 7, "isChallenging": True, "refreshCnt": 2,
                                                "weeklyReport": True})
        self.assertIsNone(sess.parse_panel(wire.f_varint(3, 5)))
        self.assertEqual(sess.parse_opponents(b""), (0, 0))
        h = wire.f_bytes(1032, wire.f_bytes(7, wire.f_bytes(1, wire.f_str(9, A)) + wire.f_bytes(1, b"")))
        self.assertEqual(sess.parse_history(h), [A, ""])


def share_reply(entries, uids=(), svr_ms=777):
    """A `Dn_QueryLineup` body: `entries` are (record id or "", uid) pairs, one `msg.LineupEntry` each (uid 1, btRecordID 5)."""
    out = b"".join(wire.f_bytes(1, (wire.f_varint(1, u) if u else b"") + (wire.f_str(5, r) if r else b""))
                   for r, u in entries)
    return out + b"".join(wire.f_varint(2, u) for u in uids)


class ShareParseTests(unittest.TestCase):
    def dn(self, body, svr_ms=777):
        return wire.f_varint(3, svr_ms) + wire.f_bytes(1116, wire.f_bytes(2, body))

    def test_ids_in_order_with_duplicates_empties_dropped_entries_and_uids(self):
        body = share_reply([(A, 5), ("", 6), (B, 7), (A, 8)], uids=[11, 12])
        svr_ms, ids, entries, uids = sess.parse_share_list(self.dn(body))
        self.assertEqual((svr_ms, ids, uids), (777, [A, B, A], [11, 12]))
        self.assertEqual(len(entries), 4)
        self.assertEqual(entries[1], wire.f_varint(1, 6))

    def test_packed_uids(self):
        body = wire.f_bytes(2, wire.encode_varint(3) + wire.encode_varint(300))
        self.assertEqual(sess.parse_share_list(self.dn(body))[3], [3, 300])

    def test_empty_list_and_missing_body_count_as_empty(self):
        self.assertEqual(sess.parse_share_list(self.dn(b"")), (777, [], [], []))
        self.assertEqual(sess.parse_share_list(wire.f_varint(3, 5)), (5, [], [], []))

    def test_the_body_and_the_allow_lists(self):
        self.assertEqual(sess.share_body(6, 99), {"queryLineup": {
            "type": 6, "id": 99, "includeHeroIDs": [], "excludeHeroIDs": [], "pageID": 1, "orderByMatchDegree": False}})
        self.assertEqual(sess.SHARE_ALLOWED, {("share_lineup", "queryLineup"), ("btrecord", "queryBtRecord")})
        self.assertEqual(sess.SHARE_WIRE_IDS, {"11/1", "11/12", "11/11", "1116/2", "1019/1"})


class ShareServer(FakeServer):
    """Answers `queryLineup` from `shares` {id: [(record id, uid), ...]}; `refuse_share`, `silent`, `no_body` options."""

    def answer(self, req):
        o = self.opts
        if req["id"] == "1116/2":
            self.shared = getattr(self, "shared", 0) + 1
            if o.get("refuse_share"):
                self.svr += 1
                self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, 1002))
                return
            if o.get("no_body"):
                self.queue.append(codec.encode_reply("1019/3", b"", req["cliSeq"], self.svr + 1, 1000))
                return
            sid = next(v for n, w, v in wire.parse(req["payload"]) if n == 2)   # Up_QueryLineup.id
            self.reply("1116/2", share_reply(o.get("shares", {}).get(sid, [])), req, None, svr_ms=800 + sid)
        elif req["id"] == "1019/1" and req["payload"].decode() in o.get("refuse_ids", ()):
            self.svr += 1
            self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, 1002))
        else:
            super().answer(req)


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class ShareSessionTests(unittest.TestCase):
    def run_share(self, items=((6, 900001),), per_id=10, known=(), max_requests=600, cls=sess.ShareSession, **opts):
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = ShareServer(clock, **opts)
        s = cls(t, KEY, SIGN_KEY, CFG, TEMPLATE, items, per_id, known, pace=2.0, max_requests=max_requests,
                clock=clock, expect_uid=None)
        return s.run(), t

    def ids(self, t):
        return [i for i, _ in t.seen]

    def test_one_list_then_one_query_per_distinct_new_record(self):
        out, t = self.run_share(shares={900001: [(A, 1), ("", 2), (B, 3), (A, 4), (C, 5)]}, known=[C])
        self.assertIsNone(out.stop)
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1116/2", "1019/1", "1019/1"])
        self.assertEqual([p for i, p in t.seen if i == "1019/1"], [A.encode(), B.encode()])
        self.assertEqual(out.groups, [{"grp": (6, 900001), "svr_ms": 800 + 900001, "listed": 4, "queried": 2}])
        self.assertEqual((out.queried, out.skipped_stored), (2, 1))

    def test_per_id_caps_the_queries_and_zero_sends_the_list_only(self):
        shares = {900001: [(A, 1), (B, 2), (C, 3)]}
        out, t = self.run_share(per_id=2, shares=shares)
        self.assertEqual(self.ids(t).count("1019/1"), 2)
        self.assertEqual(out.groups[0]["queried"], 2)
        out, t = self.run_share(per_id=0, shares=shares)
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1116/2"])
        self.assertEqual((out.groups[0]["listed"], out.groups[0]["queried"]), (3, 0))

    def test_a_gone_record_is_counted_for_its_list_and_towards_per_id(self):
        shares = {900001: [(A, 1), (B, 2), (C, 3)], 900002: [(C, 1)]}
        gone = {A: sess.RECORD_GONE}
        out, t = self.run_share(items=((6, 900001), (1, 900002)), shares=shares, refuse_one=gone)
        self.assertEqual((out.stop, out.gone, out.gone_in, out.queried), (None, 1, {(6, 900001): 1}, 2))
        self.assertEqual([g["queried"] for g in out.groups], [2, 0])
        out, t = self.run_share(per_id=2, shares=shares, refuse_one=gone)
        self.assertEqual([p.decode() for i, p in t.seen if i == "1019/1"], [A, B])
        out, t = self.run_share(shares=shares, refuse_one={A: 5001})
        self.assertEqual((out.stop, out.code, out.gone), ("refusal", 3, 0))

    def test_an_empty_list_and_a_reply_without_a_body(self):
        out, t = self.run_share()
        self.assertEqual((out.stop, out.groups[0]["listed"], self.ids(t)[-1]), (None, 0, "1116/2"))
        out, t = self.run_share(no_body=True)   # not a finished item: nothing may mark it fresh
        self.assertEqual((out.stop, out.groups, out.failed), (None, [], 1))

    def test_an_entry_without_a_record_id_is_listed_nowhere(self):
        out, t = self.run_share(shares={900001: [("", 1), ("", 2)]})
        self.assertEqual((out.groups[0]["listed"], self.ids(t).count("1019/1")), (0, 0))

    def test_two_items_in_order(self):
        out, t = self.run_share(items=((6, 900001), (1, 900002)), shares={900001: [(A, 1)], 900002: [(B, 1)]})
        self.assertEqual([g["grp"] for g in out.groups], [(6, 900001), (1, 900002)])
        self.assertEqual(self.ids(t), ["11/1", "11/12", "1116/2", "1019/1", "1116/2", "1019/1"])

    def test_a_refusal_on_the_list_stops_the_run(self):
        out, t = self.run_share(refuse_share=True)
        self.assertEqual((out.stop, out.code, out.groups), ("refusal", 3, []))

    def test_a_refusal_on_a_record_stops_the_run_and_the_item_is_not_finished(self):
        out, t = self.run_share(shares={900001: [(A, 1), (B, 2)]}, refuse_ids=[A])
        self.assertEqual((out.stop, out.code, out.groups), ("refusal", 3, []))
        self.assertEqual(self.ids(t).count("1019/1"), 1)

    def test_the_budget_between_two_records_leaves_the_item_out_of_groups(self):
        out, t = self.run_share(shares={900001: [(A, 1), (B, 2)]}, max_requests=4)   # 2 logins + list + 1 record
        self.assertEqual((out.stop, out.code, out.groups), ("budget", 9, []))
        self.assertEqual(self.ids(t).count("1019/1"), 1)

    def test_a_forbidden_request_raises_before_anything_is_counted_or_queued(self):
        now = [0.0]
        t = ShareServer(lambda: now[0])
        s = sess.ShareSession(t, KEY, SIGN_KEY, CFG, TEMPLATE, [], clock=lambda: now[0], expect_uid=None)
        called = []
        s.rpc.send = lambda *a: called.append(a)
        bad = [("share_lineup", {"queryLineup": {}, "topX": {}}),            # two actions
               ("share_lineup", {"queryByUIDs": {"type": 6, "id": 1, "uids": []}}),
               ("share_lineup", {"share": {}}), ("share_lineup", {"cancel": {}}),
               ("btrecord", {"recommendBtRecord": {"btGroupID": 1}}),
               ("localArena", {"openPanel": {}}), ("btrecord", [])]
        for module, body in bad:
            with self.subTest(module=module, body=body), self.assertRaises(sess.Forbidden):
                s._ask(module, body)
        self.assertEqual((called, s.out.requests), ([], 0))

    def test_a_rogue_request_inside_a_run_is_an_error_stop_with_no_frame(self):
        class Rogue(sess.ShareSession):
            def _group(self, g):
                self._ask("share_lineup", {"queryByUIDs": {}})
        out, t = self.run_share(cls=Rogue)
        self.assertEqual((out.stop, out.code, out.detail), ("error", 10, "Forbidden"))
        self.assertEqual(self.ids(t), ["11/1", "11/12"])

    def test_expect_uid_none_on_a_live_transport_raises(self):
        class Live(ShareServer):
            live = True
        with self.assertRaises(ValueError):
            sess.ShareSession(Live(lambda: 0.0), KEY, SIGN_KEY, CFG, TEMPLATE, [], expect_uid=None)
        with self.assertRaises(TypeError):
            sess.ShareSession(ShareServer(lambda: 0.0), KEY, SIGN_KEY, CFG, TEMPLATE, [])


if __name__ == "__main__":
    unittest.main()
