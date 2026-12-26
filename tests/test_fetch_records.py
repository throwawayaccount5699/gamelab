"""tools.fetch_records `check`: replay captured gate connections through the hosted client (OPT-30, step 3).

Synthetic only: keys are made up, and the "captures" are streams a hosted client wrote itself with those keys, so
nothing here reads game data or the work folder's captures. The parts that run the game's Lua skip without WORK/igame.
"""
import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gamelab import wire
from gamelab.framing import Framing
from gamelab.server import codec, replay
from gamelab.sim import host
from tools import fetch_records as fr
from tools.fetch_records import frames

KEY, SIGN_KEY = b"0123456789abcdef", b"fedcba9876543210"
PTOKEN, ITOKEN = "p" * 31 + "A", "i" * 31 + "B"
FILTER = {"ignoreProto": ["conn.heartbeat"], "checkedProto": ["conn.login"],
          "signProto": ["conn.sdkLogin", "conn.login", "conn.reconnect", "land_battle"]}
CFG = {"host": {"gate": ["10.0.0.1:10000"], "aoi": []}, "protoFilter": FILTER}
ID36 = "0123456789abcdef0123456789abcdef0123"
UID, OTHER_UID = 777000111, 888000222   # made-up uids of two accounts


def up_frame(module, action, cli_seq=1):
    """A clear cs.Up frame body (flag 0) of an empty action."""
    return bytes([0]) + wire.f_varint(1, cli_seq) + wire.f_bytes(module, wire.f_bytes(action, b""))


def write_stream(folder, name, bodies):
    framing = Framing("len:u32be")
    Path(folder, name).write_bytes(b"".join(framing.encode(b) for b in bodies))


class FrameDiffTests(unittest.TestCase):
    def frame(self, flag=0x30, cli=5, svr=2, sign=b"s" * 32, tail=b"x"):
        pb = wire.f_varint(1, cli) + wire.f_varint(2, svr) + wire.f_bytes(11, wire.f_bytes(1, tail))
        body = sign + pb
        return bytes([flag]) + codec.encrypt(KEY, body)

    def test_equal_frames_have_no_difference(self):
        self.assertIsNone(fr.diff_part(self.frame(), self.frame(), KEY))

    def test_each_part_is_named(self):
        base = self.frame()
        self.assertEqual(fr.diff_part(self.frame(flag=0x20, sign=b""), base, KEY), "flag")
        self.assertEqual(fr.diff_part(self.frame(cli=6), base, KEY), "seq")
        self.assertEqual(fr.diff_part(self.frame(svr=3), base, KEY), "seq")
        self.assertEqual(fr.diff_part(self.frame(sign=b"t" * 32), base, KEY), "signature")
        self.assertEqual(fr.diff_part(self.frame(tail=b"y"), base, KEY), "body")


class ConnectionSelectionTests(unittest.TestCase):
    def test_fresh_reconnect_other_and_own_server(self):
        with tempfile.TemporaryDirectory() as d:
            write_stream(d, "000_10.0.2.15.1-1.2.3.4.10000_up.bin", [up_frame(11, 1, 101), up_frame(11, 12, 102)])
            write_stream(d, "001_10.0.2.15.2-1.2.3.4.10000_up.bin", [up_frame(11, 10, 1)])
            write_stream(d, "002_10.0.2.15.3-1.2.3.4.10000_up.bin", [up_frame(11, 11, 1), up_frame(1019, 1, 2)])
            write_stream(d, "003_10.0.2.15.4-10.0.2.2.10000_up.bin", [up_frame(11, 1, 101)])   # our own server
            write_stream(d, "004_10.0.2.15.5-1.2.3.4.443_up.bin", [b"\x16\x03\x01 not a request"])
            for p in list(Path(d).glob("*_up.bin")):
                p.with_name(p.name.replace("_up", "_dn")).write_bytes(b"")
            fresh, reconnects, others = fr.connections([Path(d)], KEY)
        self.assertEqual((len(fresh), reconnects, others), (1, 1, 1))
        self.assertTrue(fresh[0][0].name.startswith("000_"))


class MissingInputsTests(unittest.TestCase):
    def test_no_captures_and_no_keys_exit_1_and_say_what_is_missing(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = fr.main(["check"])
        self.assertEqual(code, 1)
        for what in ("request.key", "sign.key", "captures/streams"):
            self.assertIn(what, err.getvalue())

    def test_no_fresh_connection_is_missing_not_a_crash(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(fr.Missing):
                fr.check([Path(d)], KEY, SIGN_KEY, CFG, out=lambda s: None)


@unittest.skipUnless(host.available(), "needs WORK/igame (tools.decode_pkg)")
class ReplayTests(unittest.TestCase):
    """A fresh-login connection written by a hosted client, replayed by `check` through another one."""

    def make_streams(self, folder, keep_down=None, host_part="203.0.113.9.10000", uid=UID, svr_ms=0, app_uid="u", share=False):
        from google.protobuf import message_factory
        from gamelab.client.hosted import HostedRpc
        from gamelab.client.transport import MemoryTransport
        pool = host.pool()
        cls = lambda n: message_factory.GetMessageClass(pool.FindMessageTypeByName(n))
        now = [0.0]
        t = MemoryTransport()
        rpc = HostedRpc(t, KEY, SIGN_KEY, lambda: now[0])
        rpc.configure(CFG)
        connected = []
        t.register(on_connected=lambda: connected.append(1))

        def tick(n):
            for _ in range(n):
                now[0] += 0.25
                rpc.tick()
                if connected:
                    connected.clear()
                    rpc.deliver_connected()

        def dn(token, cli, **kw):
            m = cls("cs.Dn")(cliSeq=cli, svrMs=svr_ms)
            if "sdk" in kw:
                m.conn.sdkLogin.iToken, m.conn.sdkLogin.isNewAccount = kw["sdk"]
            if "login" in kw:
                m.conn.login.startCliSeq, m.conn.login.needReportYiDunToken = kw["login"]
                m.conn.login.user.uid = uid
            if "record" in kw:
                m.btrecord.queryBtRecord.id = kw["record"]
            if "share" in kw:
                m.share_lineup.queryLineup.lineups.add().btRecordID = kw["share"]
            pb = m.SerializeToString()
            return bytes([0x14]) + codec.sign(pb, token, SIGN_KEY) + pb if token else bytes([0x04]) + pb

        replies = []
        rpc.sdk_login({"appID": 1, "appUID": app_uid, "pToken": PTOKEN, "isDebug": False, "svrLang": 1}, lambda r, e: None)
        tick(8)
        replies.append(dn(PTOKEN, 101, sdk=(ITOKEN, True)))
        rpc.deliver(replies[-1])
        rpc.game_login({"appID": 1, "appUID": app_uid, "lang": 1, "timeZone": 0, "svrID": 1, "iToken": ITOKEN,
                        "cliVersion": "1.0.0"}, lambda r, e: None)
        tick(2)
        replies.append(dn(ITOKEN, 102, login=(500, True)))
        rpc.deliver(replies[-1])
        rpc.send("btrecord", {"queryBtRecord": ID36}, lambda d, c: None)
        tick(2)
        replies.append(dn(None, 501, record=ID36))
        if share:
            rpc.deliver(replies[-1])   # the client's Send waits for the reply to the request before it
            # made-up type and id; the empty filter lists are the client's own body
            rpc.send("share_lineup", {"queryLineup": {"type": 6, "id": 900001, "includeHeroIDs": [],
                                                      "excludeHeroIDs": [], "pageID": 1, "orderByMatchDegree": False}},
                     lambda d, c: None)
            tick(2)
            replies.append(dn(None, 502, share=ID36))
        ups = list(t.sent)
        self.assertEqual(len(ups), 4 if share else 3)
        name = f"000_10.0.2.15.1-{host_part}"
        write_stream(folder, f"{name}_up.bin", ups)
        write_stream(folder, f"{name}_dn.bin", replies if keep_down is None else replies[:keep_down])
        return ups

    def run_check(self, folder):
        lines = []
        c = fr.check([Path(folder)], KEY, SIGN_KEY, CFG, out=lines.append)
        return c, lines

    def test_a_connection_the_client_wrote_is_re_emitted_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            c, lines = self.run_check(d)
        self.assertEqual(c.requests, 3)   # sdkLogin, login and the btrecord request
        self.assertEqual(c.identical, c.requests)
        self.assertEqual((c.pairs_ok, c.pairs), (1, 1))
        self.assertEqual((c.btrecord_ok, c.btrecord), (1, 1))
        self.assertEqual(c.diffs, [])
        self.assertIn("login pairs rebuilt from the template: 1 of 1", lines)
        self.assertIn("connections: 1", lines)
        self.assertIn("login replies whose uid the hosted client reported as the capture's: 1 of 1", lines)

    def test_share_requests_are_compared_as_messages_on_the_last_line(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d, share=True)
            c, lines = self.run_check(d)
        self.assertEqual((c.shares_ok, c.shares), (1, 1))
        self.assertEqual(c.requests, 4)   # the share request is also pinned, and byte-identical
        self.assertEqual(c.identical, c.requests)
        self.assertEqual(c.diffs, [])
        self.assertEqual(lines[-1], "share requests equal as messages: 1 of 1")

    def test_no_share_request_gives_0_of_0(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            c, lines = self.run_check(d)
        self.assertEqual(lines[-1], "share requests equal as messages: 0 of 0")

    def test_a_down_stream_that_ends_before_the_login_reply_has_no_uid_line_entry(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d, keep_down=1)
            c, lines = self.run_check(d)
        self.assertEqual((c.uids, c.uids_ok), (0, 0))
        self.assertIn("login replies whose uid the hosted client reported as the capture's: 0 of 0", lines)

    STREAM = "000_10.0.2.15.1-203.0.113.9.10000"

    def replace_down(self, folder, fn, name=None):
        path = Path(folder, f"{name or self.STREAM}_dn.bin")
        write_stream(folder, path.name, fn(frames(path)))

    def test_the_last_reply_is_delivered_and_counted(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            c, lines = self.run_check(d)
        self.assertEqual((c.answered, c.on_file), (3, 3))
        self.assertIn("replies on file delivered to their callback: 3 of 3", lines)

    def test_a_down_stream_cut_after_two_replies_gives_two_of_two(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d, keep_down=2)
            c, lines = self.run_check(d)
        self.assertEqual((c.answered, c.on_file), (2, 2))
        self.assertEqual(c.diffs, [])

    def test_a_reply_the_client_cannot_decode_is_a_diff_and_exit_1(self):
        bad = bytes([0x04]) + wire.f_varint(1, 501) + wire.f_bytes(1019, b"\x0a\x05ab")
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs[:2] + [bad])
            c, lines = self.run_check(d)
            self.assertEqual((c.answered, c.on_file), (2, 3))
            self.assertEqual(c.diffs, [(1, 2, "1019/1", "reply on file, callback not called (error: DecodeError)")])
            self.assertIn("MISMATCH connection 1 request 2 (1019/1): reply on file, callback not called "
                          "(error: DecodeError)", lines)

    def test_a_last_reply_with_a_uint64_of_2_63_or_more_is_delivered_and_counted(self):
        """OPT-57: stat.heal = 2^64-1 raised OverflowError in the decode stand-in; the reply is now delivered."""
        from google.protobuf import message_factory
        m = message_factory.GetMessageClass(host.pool().FindMessageTypeByName("cs.Dn"))(cliSeq=501)
        m.btrecord.queryBtRecord.output.rounds.add().selfDyns.add().stat.heal = 2**64 - 1
        heal = bytes([0x04]) + m.SerializeToString()
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs[:2] + [heal])
            c, lines = self.run_check(d)
        self.assertEqual((c.answered, c.on_file), (3, 3))
        self.assertEqual(c.diffs, [])
        self.assertIn("replies on file delivered to their callback: 3 of 3", lines)

    def test_a_refused_sdk_login_reply_leaves_requests_unsent_with_replies_on_file(self):
        """A bad signature on the sdkLogin reply: the client never sends the login, though its reply is on file."""
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            def corrupt(fs):
                b = bytearray(fs[0])
                b[3] ^= 0x01   # inside the signature of the signed reply (one bit: the client logs the bytes as text)
                return [bytes(b)] + fs[1:]
            self.replace_down(d, corrupt)
            c, lines = self.run_check(d)
        self.assertEqual((c.answered, c.on_file), (0, 3))
        self.assertTrue(c.diffs)
        self.assertEqual(sorted(i for _, i, _, _ in c.diffs), [0, 1, 2])
        self.assertTrue(any(l.startswith("MISMATCH connection 1 request 1") for l in lines))
        self.assertIn("requests not sent: 2", lines)

    def test_an_error_reply_in_place_of_the_sdk_login_reply_is_a_diff(self):
        from google.protobuf import message_factory
        m = message_factory.GetMessageClass(host.pool().FindMessageTypeByName("cs.Dn"))(cliSeq=101)
        m.error.code = 7
        err = bytes([0x04]) + m.SerializeToString()
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: [err] + fs[1:])
            c, lines = self.run_check(d)
        self.assertEqual((c.answered, c.on_file), (0, 3))
        self.assertTrue(c.diffs)
        self.assertEqual(c.diffs[0][:2], (1, 0))

    def test_an_undecodable_push_is_a_diff_once(self):
        bad = bytes([0x06]) + wire.f_varint(1, 7) + wire.f_bytes(14, b"\x0a\x05ab")   # a push that cannot be decoded
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs + [bad])
            c, lines = self.run_check(d)
        fails = [x for x in c.diffs if "DecodeError" in x[3]]
        self.assertEqual(len(fails), 1)
        self.assertIn("(error: DecodeError)", fails[0][3])

    def test_a_missed_callback_with_a_failure_is_reported_once(self):
        bad = bytes([0x04]) + wire.f_varint(1, 501) + wire.f_bytes(1019, b"\x0a\x05ab")
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs[:2] + [bad])
            c, _ = self.run_check(d)
        self.assertEqual(len([x for x in c.diffs if "DecodeError" in x[3]]), 1)

    def test_a_control_frame_after_the_last_request_is_counted_not_delivered(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs + [bytes([0x08]) + b"x"])
            c, lines = self.run_check(d)
        self.assertEqual(c.control, 1)
        self.assertEqual((c.answered, c.on_file), (3, 3))
        self.assertIn("control frames after the last request, not delivered: 1", lines)

    def test_a_control_frame_between_replies_is_skipped_and_counted(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs[:1] + [bytes([0x08]) + b"x"] + fs[1:])
            c, lines = self.run_check(d)
        self.assertEqual(c.control_skipped, 1)
        self.assertEqual(c.control, 0)
        self.assertEqual((c.answered, c.on_file), (3, 3))
        self.assertFalse(c.diffs)
        self.assertIn("control frames skipped by the replay: 1", lines)

    def test_a_push_after_the_last_request_is_delivered_and_the_count_unchanged(self):
        push = bytes([0x06]) + wire.f_varint(2, 9)
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs + [push])
            c, _ = self.run_check(d)
        self.assertEqual((c.answered, c.on_file), (3, 3))
        self.assertEqual(c.diffs, [])

    def test_two_replies_with_one_cli_seq_count_once(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            self.replace_down(d, lambda fs: fs + [fs[-1]])
            c, _ = self.run_check(d)
        self.assertEqual((c.answered, c.on_file), (3, 3))

    def test_session_roots_print_the_session_line(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as s:
            self.make_streams(d)
            self.make_streams(s)
            lines = []
            c = fr.check([Path(d)], KEY, SIGN_KEY, CFG, out=lines.append, session_roots=[Path(s)])
        self.assertIn("fetch sessions: connections 1, requests byte-identical 3 of 3, "
                      "replies on file delivered to their callback: 3 of 3", lines)
        self.assertEqual(c.session.diffs, [])

    def test_a_session_miss_is_a_session_mismatch_line(self):
        bad = bytes([0x04]) + wire.f_varint(1, 501) + wire.f_bytes(1019, b"\x0a\x05ab")
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as s:
            self.make_streams(d)
            self.make_streams(s)
            self.replace_down(s, lambda fs: fs[:2] + [bad])
            lines = []
            c = fr.check([Path(d)], KEY, SIGN_KEY, CFG, out=lines.append, session_roots=[Path(s)])
        self.assertIn("MISMATCH session connection 1 request 2 (1019/1): reply on file, callback not called "
                      "(error: DecodeError)", lines)
        self.assertIn("replies on file delivered to their callback: 2 of 3", lines[-2])
        self.assertEqual(c.diffs, [])

    def test_check_command_exits_1_when_only_a_fetch_session_has_a_diff(self):
        class Fake:
            diffs = []
            session = mock.Mock(diffs=[(1, 2, "1019/1", "x")])
        with tempfile.TemporaryDirectory() as w:
            (Path(w) / "captures" / "streams" / "a").mkdir(parents=True)
            (Path(w) / "jsone").mkdir()
            (Path(w) / "jsone" / "Game.json").write_text("{}", encoding="utf-8")
            with mock.patch.object(fr.codec, "request_key", return_value=KEY), \
                    mock.patch.object(fr.codec, "sign_key", return_value=SIGN_KEY), \
                    mock.patch.object(fr, "work_dir", return_value=Path(w) / "captures"), \
                    mock.patch.object(host, "available", return_value=True), \
                    mock.patch.object(host, "igame_dir", return_value=Path(w)), \
                    mock.patch.object(fr, "session_roots", return_value=[]), \
                    mock.patch.object(fr, "check", return_value=Fake()):
                self.assertEqual(fr.check_command(), 1)
                Fake.session = mock.Mock(diffs=[])
                self.assertEqual(fr.check_command(), 0)

    def test_the_session_roots_are_of_every_tool_that_logs_in(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}), \
                mock.patch("tools.arena.sessions_dir", lambda: Path(d).resolve() / "arena" / "sessions"):
            for sub in ("records/sessions", "modes/state", "arena/sessions", "snapshot/streams", "snapshot/local"):
                (Path(d) / sub / "fetch-a").mkdir(parents=True)
            got = [p.relative_to(Path(d).resolve()).as_posix() for p in fr.session_roots()]
        self.assertEqual(got, [f"{sub}/fetch-a" for sub in ("records/sessions", "modes/state", "arena/sessions", "snapshot/streams")])

    def test_no_session_roots_print_connections_0(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            _, lines = self.run_check(d)
        self.assertIn("fetch sessions: connections 0, requests byte-identical 0 of 0, "
                      "replies on file delivered to their callback: 0 of 0", lines)

    def test_a_session_stream_to_our_own_server_is_skipped(self):
        own = replay.OWN_SERVER[0]
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as s:
            self.make_streams(d)
            self.make_streams(s, host_part=own + "10000")
            lines = []
            fr.check([Path(d)], KEY, SIGN_KEY, CFG, out=lines.append, session_roots=[Path(s)])
        self.assertTrue(lines[-2].startswith("fetch sessions: connections 0,"))

    def test_session_output_has_no_host_or_token(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as s:
            self.make_streams(d)
            self.make_streams(s)
            lines = []
            fr.check([Path(d)], KEY, SIGN_KEY, CFG, out=lines.append, session_roots=[Path(s)])
        for secret in (PTOKEN, ITOKEN, ID36, "203.0.113.9", "10.0.0.1"):
            self.assertNotIn(secret, "\n".join(lines))

    def test_a_changed_signature_prints_its_index_and_part(self):
        with tempfile.TemporaryDirectory() as d:
            ups = self.make_streams(d)
            bad = bytearray(ups[0])
            bad[1] ^= 0xFF   # the first AES block holds the first 16 signature bytes
            ups[0] = bytes(bad)
            write_stream(d, "000_10.0.2.15.1-203.0.113.9.10000_up.bin", ups)
            c, lines = self.run_check(d)
        self.assertEqual(c.diffs[0], (1, 0, "11/1", "signature"))
        self.assertIn("MISMATCH connection 1 request 0 (11/1): signature", lines)
        self.assertEqual(c.identical, c.requests - 1)

    def test_a_down_stream_that_ends_early_is_counted_not_raised(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d, keep_down=0)
            c, lines = self.run_check(d)
        self.assertGreaterEqual(c.ended_early, 1)
        self.assertGreaterEqual(c.not_sent, 1)
        self.assertIn(f"down streams that ended early: {c.ended_early}", lines)


    def test_template_comes_from_android_folders_only(self):
        with tempfile.TemporaryDirectory() as d:
            ios, android = Path(d, "ios-1"), Path(d, "android-x")
            ios.mkdir(), android.mkdir()
            self.make_streams(ios)
            with self.assertRaises(fr.Missing):
                fr.template([ios], KEY, uid=UID)
            self.make_streams(android)
            t = fr.template([ios, android], KEY, uid=UID)
        self.assertEqual(t["sdk"], {"appID": 1, "appUID": "u", "pToken": PTOKEN, "isDebug": False, "svrLang": 1})
        self.assertEqual(t["login"], {"appID": 1, "appUID": "u", "lang": 1, "cliVersion": "1.0.0"})
        self.assertNotIn("iToken", t["login"])   # the live sdk reply gives iToken and svrID
        self.assertEqual(t["uid"], UID)

    def two_accounts(self, d, mine_ms, other_ms):
        a, b = Path(d, "android-a"), Path(d, "android-b")
        a.mkdir(), b.mkdir()
        self.make_streams(a, uid=UID, svr_ms=mine_ms, app_uid="mine")
        self.make_streams(b, uid=OTHER_UID, svr_ms=other_ms, app_uid="other")
        return [a, b]

    def test_the_named_accounts_newest_pair_is_taken_when_the_other_ones_is_newer(self):
        with tempfile.TemporaryDirectory() as d:
            roots = self.two_accounts(d, 100, 900)
            mine, other = fr.template(roots, KEY, uid=UID), fr.template(roots, KEY, uid=OTHER_UID)
        self.assertEqual((mine["sdk"]["appUID"], mine["svr_ms"], mine["uid"]), ("mine", 100, UID))
        self.assertEqual((other["sdk"]["appUID"], other["svr_ms"]), ("other", 900))

    def test_no_pair_of_the_account_is_missing_by_label_and_never_a_uid(self):
        with tempfile.TemporaryDirectory() as d:
            roots = self.two_accounts(d, 1, 2)
            with mock.patch("gamelab.accounts.load", return_value={"acct7": 999000333}):
                with self.assertRaises(fr.Missing) as cm:
                    fr.template(roots, KEY, uid=999000333)
                with self.assertRaises(fr.Missing) as cm2:
                    fr.template(roots, KEY, uid=999000444)
        self.assertIn("acct7", str(cm.exception))
        self.assertIn("an unregistered account", str(cm2.exception))
        for m in (cm, cm2):
            for u in (UID, OTHER_UID, 999000333, 999000444):
                self.assertNotIn(str(u), str(m.exception))

    def test_a_connection_that_ends_before_the_login_reply_is_not_eligible(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d, "android-a"), Path(d, "android-b")
            a.mkdir(), b.mkdir()
            self.make_streams(a, uid=UID, svr_ms=100, app_uid="whole")
            self.make_streams(b, uid=UID, svr_ms=900, keep_down=1, app_uid="cut")   # newer, but no login reply
            self.assertEqual(fr.template([a, b], KEY, uid=UID)["sdk"]["appUID"], "whole")

    def test_equal_server_times_keep_the_first(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d, "android-a"), Path(d, "android-b")
            a.mkdir(), b.mkdir()
            self.make_streams(a, uid=UID, svr_ms=500, app_uid="first")
            self.make_streams(b, uid=UID, svr_ms=500, app_uid="second")
            self.assertEqual(fr.template([a, b], KEY, uid=UID)["sdk"]["appUID"], "first")
            self.assertEqual(fr.template([b, a], KEY, uid=UID)["sdk"]["appUID"], "second")

    def test_uid_is_required(self):
        with self.assertRaises(TypeError):
            fr.template([], KEY)
        with self.assertRaises(ValueError):   # present but None: an account is always chosen
            fr.template([], KEY, uid=None)

    def test_first_gate_is_the_clients_own_pick(self):
        self.assertEqual(fr.first_gate(CFG, KEY, SIGN_KEY, None), "10.0.0.1:10000")

    def test_output_has_no_host_or_token(self):
        with tempfile.TemporaryDirectory() as d:
            self.make_streams(d)
            _, lines = self.run_check(d)
        text = "\n".join(lines)
        for secret in (PTOKEN, ITOKEN, ID36, "203.0.113.9", "10.0.0.1"):
            self.assertNotIn(secret, text)


class _FakeSession:
    """Stands in for RecordsSession: no Lua, no socket. `script` is the Outcome the run should end with."""
    script = None
    calls = []

    def __init__(self, transport, rk, sk, cfg, tpl, groups, known, **kw):
        type(self).calls.append({"transport": transport, "groups": list(groups), "known": set(known), "cfg": cfg, **kw})
        self.transport = transport

    def run(self):
        from pathlib import Path as P
        P(self.transport, "000_1.1-2.2_dn.bin").write_bytes(b"x")
        return type(self).script


class _FakeShare(_FakeSession):
    """Stands in for ShareSession (keywords `per_id` and `known_ids`); its calls are its own."""
    calls = []

    def __init__(self, transport, rk, sk, cfg, tpl, items, per_id=10, known_ids=(), **kw):
        type(self).calls.append({"transport": transport, "items": list(items), "per_id": per_id,
                                 "known": set(known_ids), **kw})
        self.transport = transport

    def run(self):
        from pathlib import Path as P
        P(self.transport, "000_1.1-2.2_dn.bin").write_bytes(b"x")
        return _FakeSession.script


GOOD_GROUPS = {10, 20, 4210001}              # made-up groups whose mode has records
NO_RECORDS = {30: "is of mode 94, whose BattleMode.IsRecordRecommend is false",
              31: "has BattleGroup.IsBtCheckEnabled false"}


def fake_failures(groups):
    return {g: NO_RECORDS.get(g, "is not in the config") for g in groups if g not in GOOD_GROUPS}


def outcome(stop=None, requests=5, queried=1, groups=()):
    from gamelab.client.session import Outcome
    o = Outcome()
    o.stop, o.requests, o.queried, o.groups = stop, requests, queried, list(groups)
    return o


class CommandTests(unittest.TestCase):
    """`plan` and `run` as commands, with the game files, the session and the transport replaced."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {"GAMELAB_WORK_DIR": self.tmp.name, "GAMELAB_HISTORY_DIR": str(Path(self.tmp.name) / "history")}
        patches = [mock.patch.dict(os.environ, env),
                   mock.patch.object(fr, "inputs", lambda need_keys: (KEY, SIGN_KEY, CFG, [])),
                   mock.patch.object(fr, "stage_groups", lambda: {1: 10, 2: 10, 3: 20, 4: 30}),
                   mock.patch.object(fr, "template", lambda roots, rk, pool=None, uid=None: {"sdk": {}, "login": {}, "svr_ms": 1}),
                   mock.patch.object(fr, "hot_update_pool", lambda: None),
                   mock.patch.object(fr, "RecordsSession", _FakeSession),
                   mock.patch.object(fr, "make_transport", self.make_transport),
                   mock.patch.object(fr, "ShareSession", _FakeShare),
                   mock.patch.object(fr, "group_failures", fake_failures),
                   mock.patch.object(host, "pool", lambda: None),
                   mock.patch("socket.create_connection", side_effect=AssertionError("a socket was opened"))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        keys = Path(self.tmp.name) / "keys"
        keys.mkdir()
        (keys / "acct1.uid").write_text(f"{UID}\n")
        (keys / "acct2.uid").write_text(f"{OTHER_UID}\n")
        self.harvested = []
        self.harvest_result = {"records_new": 2, "lineups_new": 3, "records_conflicts": 0, "lineups_conflicts": 0,
                               "not_gate": 0, "bad_streams": 0, "share_new": 4, "share_unpaired": 0,
                               "share_other_action": 0}
        p = mock.patch.object(fr.records, "harvest", lambda store, dirs, pool, key: (
            self.harvested.append(list(dirs)) or dict(self.harvest_result)))
        p.start()
        self.addCleanup(p.stop)
        _FakeSession.calls = []
        _FakeShare.calls = []
        self.transports = []
        _FakeSession.script = outcome()

    def test_the_pool_and_the_session_folder_of_the_caller_are_used(self):
        """`tools.modes fetch run --records` has chosen the hot-update pack: WORK is then another folder."""
        given, main = object(), Path(self.tmp.name) / "main" / "records" / "sessions"
        args = mock.Mock(live=False, to="127.0.0.1:9", pace=2.0, max_requests=600, max_age=24.0, shares=[])
        with mock.patch.object(fr, "migrate_uids") as migrate, mock.patch.object(fr, "RecordsSession") as session, \
                mock.patch.object(fr, "template", return_value={}) as template:
            session.return_value.run.return_value = outcome()
            self.assertEqual(fr.run(args, KEY, SIGN_KEY, CFG, [], [10], out=lambda *a: None, uid=UID, pool=given, base=main), 0)
        self.assertIs(session.call_args.kwargs["pool"], given)
        self.assertIs(template.call_args.args[2], given)
        self.assertEqual(migrate.call_args.args[1], main)
        self.assertEqual(session.call_args.args[0].parent, main)
        self.assertFalse((Path(self.tmp.name) / "records").exists())

    def make_transport(self, folder, live, allowed_ids=None, request_key=None):
        self.transports.append({"live": live, "allowed": allowed_ids, "key": request_key})
        return folder

    def main(self, *argv, acct="acct1"):
        """`fr.main` with `--acct acct1` added (every plan and run needs one); `acct=None` leaves it out."""
        if acct and argv and argv[0] in ("plan", "run") and "--acct" not in argv:
            argv = (*argv, "--acct", acct)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = fr.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def rows(self):
        st = fr.open_store()
        with st:
            return st.db.execute("SELECT grp, listed, queried FROM record_fetches ORDER BY grp").fetchall()

    def test_bad_arguments_exit_2(self):
        for argv in (["plan"], ["run", "--to", "127.0.0.1:9"], ["plan", "1", "--max-requests", "0"],
                     ["run", "1", "--to", "127.0.0.1:9", "--max-requests", "0"],
                     ["run", "1", "--to", "127.0.0.1:9", "--pace", "1.9"], ["plan", "1", "--pace", "0.5"],
                     ["run", "1", "--to", "10.0.0.1:9"], ["run", "1", "--to", "example.com:9"],
                     ["run", "1", "--to", "::1:9"], ["run", "1", "--to", "localhost:9"],
                     ["run", "1", "--to", "127.0.0.1:9", "--pace", "nan"], ["run", "1", "--to", "127.0.0.1:9", "--pace", "inf"],
                     ["plan", "1", "--pace", "nan"], ["plan", "1", "--max-age", "nan"],
                     ["run", "1", "--live", "--to", "127.0.0.1:9"], ["run", "1"], ["run", "1", "--to", "127.0.0.1"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.main(*argv)[0], 2)
        self.assertEqual(_FakeSession.calls, [])

    def test_acct_missing_unknown_or_on_check_exits_2_before_any_file_or_socket(self):
        for argv in (["plan", "1"], ["run", "1", "--to", "127.0.0.1:9"], ["run", "1", "--live"],
                     ["plan", "1", "--acct", "nobody"], ["run", "1", "--to", "127.0.0.1:9", "--acct", "nobody"],
                     ["check", "--acct", "acct1"], ["plan", "1", "--acct", "acct1", "--acct", "acct2"],
                     ["plan", "1", "--acct", "ACCT1"], ["plan", "1", "--acct", "12345678"]):
            with self.subTest(argv=argv):
                code, out, err = self.main(*argv, acct=None)
                self.assertEqual(code, 2)
                self.assertNotIn(str(UID), out + err)
        self.assertEqual(_FakeSession.calls, [])
        self.assertFalse(any(Path(self.tmp.name).glob("*.db")) or (Path(self.tmp.name) / "records").exists())

    # ---- OPT-47 F1 step 15b: --group, --share, --per-id
    def shares_db(self):
        st = fr.open_store()
        with st:
            return st.db.execute("SELECT type, id, listed, queried, live FROM share_fetches ORDER BY type, id").fetchall()

    def test_stages_with_share_or_group_with_share_or_nothing_exit_2(self):
        for argv in (["plan", "1", "--share", "6:5"], ["plan", "--group", "10", "--share", "6:5"],
                     ["run", "1", "--share", "6:5", "--to", "127.0.0.1:9"], ["plan", "--per-id", "3"],
                     ["plan", "--group", "10", "1", "--share", "1:2"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.main(*argv)[0], 2)
        self.assertEqual(_FakeSession.calls + _FakeShare.calls, [])

    def test_a_records_run_guards_the_wire(self):
        from gamelab.client.session import RECORDS_WIRE_IDS
        self.main("run", "1", "--to", "127.0.0.1:9")
        self.assertEqual(self.transports, [{"live": False, "allowed": RECORDS_WIRE_IDS, "key": KEY}])
        self.assertEqual(RECORDS_WIRE_IDS, {"11/1", "11/12", "11/11", "1019/1", "1019/3"})

    def test_a_repeated_group_and_a_stage_with_its_own_group_count_once(self):
        _FakeSession.script = outcome(groups=[{"grp": 10, "svr_ms": 5, "listed": 1, "queried": 1},
                                              {"grp": 4210001, "svr_ms": 5, "listed": 1, "queried": 1}])
        code, out, _ = self.main("run", "1", "--group", "10", "--group", "4210001", "--group", "10", "--to", "127.0.0.1:9")
        self.assertEqual(code, 0)
        self.assertEqual(_FakeSession.calls[0]["groups"], [10, 4210001])   # stage 1 is in group 10
        self.assertIn("groups: 2", out)
        self.assertIn("groups: 1,", self.main("plan", "--group", "20", "--group", "20")[1])

    def test_a_group_without_records_exits_2_naming_the_failed_test_before_any_file(self):
        for g, word in ((30, "IsRecordRecommend"), (31, "IsBtCheckEnabled"), (99, "not in the config")):
            for argv in (["plan", "--group", str(g)], ["run", "--group", "10", "--group", str(g), "--to", "127.0.0.1:9"]):
                with self.subTest(g=g, argv=argv):
                    code, out, err = self.main(*argv)
                    self.assertEqual(code, 2)
                    self.assertIn(word, err)
        self.assertEqual(_FakeSession.calls + _FakeShare.calls, [])
        self.assertFalse((Path(self.tmp.name) / "records").exists())

    def test_share_forms_and_types_outside_1_3_6_exit_2(self):
        for bad in ("6", "6:", ":3", "x:1", "6:0", "0:1", "2:5", "7:5", "6:-1", "-6:5", "6:1:2", "6:1.5", "6: 1", ""):
            with self.subTest(share=bad):
                self.assertEqual(self.main("plan", "--share", bad)[0], 2)
        self.assertEqual(_FakeShare.calls, [])
        for good in ("1:1", "3:9", "6:900001"):
            with self.subTest(share=good):
                self.assertEqual(self.main("plan", "--share", good)[0], 0)

    def test_a_share_id_above_uint32_exits_2_before_any_socket(self):
        for bad in ("6:4294967296", "6:99999999999", "6:0"):
            with self.subTest(share=bad):
                self.assertEqual(self.main("run", "--share", bad, "--to", "127.0.0.1:9")[0], 2)
        self.assertEqual(self.main("plan", "--share", "6:4294967295")[0], 0)
        self.assertEqual(_FakeShare.calls, [])

    def test_a_repeated_share_pair_counts_once(self):
        self.assertIn("items: 2,", self.main("plan", "--share", "6:5", "--share", "6:5", "--share", "1:5")[1])
        code, out, _ = self.main("run", "--share", "6:5", "--share", "6:5", "--to", "127.0.0.1:9")
        self.assertEqual(_FakeShare.calls[0]["items"], [(6, 5)])

    def test_per_id_outside_0_to_20_exits_2(self):
        for n in ("-1", "21", "x"):
            with self.subTest(n=n):
                self.assertEqual(self.main("plan", "--share", "6:5", "--per-id", n)[0], 2)
        for n in (0, 20):
            self.assertEqual(self.main("plan", "--share", "6:5", "--per-id", str(n))[0], 0)

    def test_share_plan_and_group_plan_bounds(self):
        code, out, _ = self.main("plan", "--share", "6:5", "--per-id", "1")
        self.assertEqual(code, 0)
        self.assertIn("request upper bound: 4 ", out)
        self.assertIn("request upper bound: 13 ", self.main("plan", "--group", "4210001")[1])
        self.assertIn("request upper bound: 24 ", self.main("plan", "--share", "6:5", "--share", "1:2")[1])   # 2 x 11 + 2
        self.assertIn("request upper bound: 3 ", self.main("plan", "--share", "6:5", "--per-id", "0")[1])   # list + logins

    def test_a_share_run_sends_the_items_to_the_share_session_over_the_share_wire_ids(self):
        from gamelab.client.session import SHARE_WIRE_IDS
        _FakeSession.script = outcome(groups=[{"grp": (6, 5), "svr_ms": 7, "listed": 4, "queried": 2}])
        code, out, _ = self.main("run", "--share", "6:5", "--per-id", "2", "--to", "127.0.0.1:9")
        self.assertEqual(code, 0)
        call = _FakeShare.calls[0]
        self.assertEqual((call["items"], call["per_id"], call["expect_uid"]), ([(6, 5)], 2, None))
        self.assertEqual(self.transports, [{"live": False, "allowed": SHARE_WIRE_IDS, "key": KEY}])
        self.assertEqual(_FakeSession.calls, [])
        self.assertIn("items: 1,", out)
        self.assertIn("items finished: 1 of 1", out)

    def test_share_rows_are_per_account_live_only_and_skip_fresh_items(self):
        now = int(time.time() * 1000)
        _FakeSession.script = outcome(groups=[{"grp": (6, 5), "svr_ms": now, "listed": 4, "queried": 2}])
        with mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            self.assertEqual(self.main("run", "--share", "6:5", "--live", acct="acct1")[0], 0)
            self.assertEqual(self.shares_db(), [(6, 5, 4, 2, 1)])
            self.assertIn("fetched within 24 h: 1", self.main("plan", "--share", "6:5", acct="acct1")[1])
            self.assertIn("fetched within 24 h: 0", self.main("plan", "--share", "6:5", acct="acct2")[1])
            _FakeShare.calls = []
            code, out, _ = self.main("run", "--share", "6:5", "--share", "1:3", "--live", acct="acct1")
        self.assertEqual(_FakeShare.calls[0]["items"], [(1, 3)])
        self.assertEqual(_FakeShare.calls[0]["expect_uid"], UID)
        self.assertIn("fetched within 24 h: 1", out)
        st = fr.open_store()
        with st:
            self.assertEqual(st.db.execute("SELECT COUNT(*) FROM record_fetch_accounts WHERE uid = ?", (UID,)).fetchone(), (2,))
            self.assertEqual(st.db.execute("SELECT COUNT(*) FROM record_fetches").fetchone(), (0,))

    def test_a_share_to_run_takes_no_lock_and_writes_live_0(self):
        _FakeSession.script = outcome(groups=[{"grp": (6, 5), "svr_ms": 7, "listed": 1, "queried": 1}])
        with mock.patch.object(fr.accounts, "live_guard", side_effect=AssertionError("guard")):
            self.assertEqual(self.main("run", "--share", "6:5", "--to", "127.0.0.1:9")[0], 0)
        self.assertEqual(self.shares_db(), [(6, 5, 1, 1, 0)])
        self.assertFalse((Path(self.tmp.name) / "locks").exists())
        self.assertIn("fetched within 24 h: 0", self.main("plan", "--share", "6:5")[1])   # not live: not fetched
        self.assertEqual(self.main("run", "--share", "6:5", "--live", "--to", "127.0.0.1:9")[0], 2)

    def test_a_share_row_is_written_only_after_the_harvest_kept_the_stream(self):
        grp = [{"grp": (6, 5), "svr_ms": 5, "listed": 1, "queried": 1}]
        _FakeSession.script = outcome(groups=grp)
        with mock.patch.object(fr.records, "harvest", mock.Mock(side_effect=ValueError("secret"))):
            code, out, err = self.main("run", "--share", "6:5", "--to", "127.0.0.1:9")
        self.assertEqual((code, self.shares_db()), (1, []))
        self.assertNotIn("secret", out + err)
        for key in ("not_gate", "bad_streams"):
            with self.subTest(key=key):
                self.harvest_result[key] = 1
                _FakeSession.script = outcome(groups=grp)
                code, out, _ = self.main("run", "--share", "6:5", "--to", "127.0.0.1:9")
                self.assertEqual((code, self.shares_db()), (1, []))
                self.assertIn("no fetch rows written", out)
                self.harvest_result[key] = 0
        _FakeSession.script = outcome("refusal", groups=[])
        self.assertEqual(self.main("run", "--share", "6:5", "--to", "127.0.0.1:9")[0], 3)   # a stop: finished items only

    def test_records_that_are_gone_are_named_by_list_and_in_the_last_line(self):
        for argv, grp, name in ((("--share", "6:5"), (6, 5), "share 6:5"), (("--group", "10"), 10, "group 10")):
            o = outcome(groups=[{"grp": grp, "svr_ms": 5, "listed": 3, "queried": 1}])
            o.gone, o.gone_in = 2, {grp: 2}
            _FakeSession.script = o
            code, out, err = self.main("run", *argv, "--to", "127.0.0.1:9")
            self.assertEqual(code, 0, err)
            self.assertIn(f"gone from the server, not stored: 2 listed records ({name}: 2)\n", out)
            self.assertEqual(out.splitlines()[-1], "stopped: no, finished; 2 gone")
        _FakeSession.script = outcome(groups=[])
        self.assertNotIn("gone", self.main("run", "--share", "6:6", "--to", "127.0.0.1:9")[1])

    def test_a_share_item_whose_list_reply_had_no_body_leaves_no_row_and_exits_nonzero(self):
        o = outcome(groups=[])
        o.failed = 1
        _FakeSession.script = o
        code, out, _ = self.main("run", "--share", "6:5", "--to", "127.0.0.1:9")
        self.assertEqual((code, self.shares_db()), (1, []))
        self.assertIn("items failed", out)
        self.assertIn("items finished: 0 of 1", out)

    def test_a_share_list_reply_that_did_not_pair_leaves_no_row_and_exits_nonzero(self):
        _FakeSession.script = outcome(groups=[{"grp": (6, 5), "svr_ms": 5, "listed": 1, "queried": 1}])
        for key in ("share_unpaired", "share_other_action"):
            with self.subTest(key=key):
                self.harvest_result[key] = 1
                code, out, _ = self.main("run", "--share", "6:5", "--to", "127.0.0.1:9")
                self.assertEqual((code, self.shares_db()), (1, []))
                self.assertIn("did not pair", out)
                self.harvest_result[key] = 0

    def test_the_stored_line_of_a_share_run_shows_the_share_counts(self):
        _FakeSession.script = outcome(groups=[{"grp": (6, 5), "svr_ms": 5, "listed": 1, "queried": 1}])
        self.harvest_result.update(share_new=7, share_unpaired=0)
        out = self.main("run", "--share", "6:5", "--to", "127.0.0.1:9")[1]
        self.assertIn("shares 7 new, unpaired 0", out)
        _FakeSession.script = outcome(groups=[{"grp": 10, "svr_ms": 5, "listed": 1, "queried": 1}])
        self.assertNotIn("shares", self.main("run", "1", "--to", "127.0.0.1:9")[1].split("stored:")[1].split("\n")[0])

    def test_a_store_made_before_the_share_table_opens_and_gets_it(self):
        st = fr.records.open_store()
        with st:
            st.db.execute(fr.FETCHES)
            st.db.execute(fr.FETCH_ACCOUNTS)
            st.db.commit()
        self.assertEqual(self.shares_db(), [])
        st = fr.open_store()   # again: nothing to create
        with st:
            self.assertEqual([r[1] for r in st.db.execute("PRAGMA table_info(share_fetches)")],
                             ["type", "id", "session", "svr_ms", "listed", "queried", "live"])

    def test_a_share_run_prints_counts_only(self):
        _FakeSession.script = outcome(groups=[{"grp": (6, 900001), "svr_ms": 5, "listed": 3, "queried": 3}])
        code, out, err = self.main("run", "--share", "6:900001", "--to", "127.0.0.1:9")
        self.assertEqual(code, 0)
        for secret in ("900001", "127.0.0.1", PTOKEN, str(UID)):
            self.assertNotIn(secret, out + err)

    def test_unknown_stage_exits_2(self):
        code, _, err = self.main("plan", "1", "999")
        self.assertEqual(code, 2)
        self.assertIn("999", err)
        self.assertEqual(self.main("run", "999", "--to", "127.0.0.1:9")[0], 2)
        self.assertEqual(_FakeSession.calls, [])

    def test_repeated_stages_and_stages_of_one_group_give_one_fetch(self):
        _FakeSession.script = outcome(groups=[{"grp": 10, "svr_ms": 5, "listed": 3, "queried": 3},
                                              {"grp": 20, "svr_ms": 6, "listed": 1, "queried": 1}])
        code, out, _ = self.main("run", "1", "1", "2", "3", "--to", "127.0.0.1:9")
        self.assertEqual(code, 0)
        self.assertEqual(_FakeSession.calls[0]["groups"], [10, 20])   # stages 1 and 2 share group 10
        self.assertIn("groups: 2", out)

    def test_plan_counts(self):
        code, out, _ = self.main("plan", "1", "2", "3", "--pace", "3")
        self.assertEqual(code, 0)
        self.assertIn("stages: 3, groups: 2, fetched within 24 h: 0, to fetch: 2", out)
        self.assertIn("request upper bound: 24 (budget 600, within)", out)
        self.assertIn("72 s", out)

    def test_zero_records_is_a_fetched_group_with_no_queries_and_a_fresh_one_is_skipped(self):
        _FakeSession.script = outcome(requests=3, queried=0,
                                      groups=[{"grp": 10, "svr_ms": int(time.time() * 1000), "listed": 0, "queried": 0}])
        with mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            self.assertEqual(self.main("run", "1", "--live")[0], 0)
            self.assertEqual(self.rows(), [(10, 0, 0)])
            _FakeSession.calls = []
            code, out, _ = self.main("run", "1", "3", "--live")   # group 10 is fresh now
        self.assertEqual(_FakeSession.calls[0]["groups"], [20])
        self.assertIn("fetched within 24 h: 1", out)
        self.assertIn("fetched within 24 h: 1", self.main("plan", "1", "3")[1])

    def test_budget_stop_stores_what_was_done_and_exits_9(self):
        _FakeSession.script = outcome("budget", groups=[{"grp": 10, "svr_ms": 5, "listed": 2, "queried": 2}])
        code, out, _ = self.main("run", "1", "3", "--to", "127.0.0.1:9", "--max-requests", "7")
        self.assertEqual(code, 9)
        self.assertEqual(self.rows(), [(10, 2, 2)])           # group 20 was not finished: no row
        self.assertEqual(len(self.harvested), 1)               # the replies it did get are stored
        self.assertIn("stopped: budget", out)
        self.assertIn("groups finished: 1 of 2", out)

    def test_every_stop_rule_gives_its_exit_code(self):
        from gamelab.client.session import EXIT
        for reason, want in EXIT.items():
            with self.subTest(reason=reason):
                _FakeSession.script = outcome(reason)
                self.assertEqual(self.main("run", "1", "--to", "127.0.0.1:9")[0], want)
        self.assertEqual(sorted(EXIT.values()), [*range(3, 14), 15, 17])   # 14: live_guard, 16: OPT-77

    def live_rows(self):
        st = fr.open_store()
        with st:
            return st.db.execute("SELECT grp, live FROM record_fetches ORDER BY grp").fetchall()

    def test_a_local_run_never_counts_as_fetched_live(self):
        """Failing before the fix: `run --to` rows hid the group from a later `run --live` and inflated lineup's count."""
        from tools import lineup_seeds
        now = int(time.time() * 1000)
        _FakeSession.script = outcome(groups=[{"grp": 10, "svr_ms": now, "listed": 2, "queried": 2}])
        self.assertEqual(self.main("run", "1", "--to", "127.0.0.1:9")[0], 0)
        self.assertEqual(self.live_rows(), [(10, 0)])
        self.assertIn("fetched within 24 h: 0", self.main("plan", "1")[1])
        self.assertEqual(lineup_seeds.fetched_groups({10}, UID), set())
        _FakeSession.calls = []
        with mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            code, out, _ = self.main("run", "1", "--live")
        self.assertEqual(_FakeSession.calls[0]["groups"], [10])
        self.assertIn("to fetch: 1", out)
        self.assertEqual(self.live_rows(), [(10, 0), (10, 1)])
        self.assertEqual(lineup_seeds.fetched_groups({10}, UID), {10})

    def test_a_table_without_the_live_column_is_migrated_and_its_rows_are_not_live(self):
        from tools import lineup_seeds
        st = fr.records.open_store()
        with st:
            st.db.execute("CREATE TABLE record_fetches (grp, session, svr_ms, listed, queried)")
            st.db.execute("INSERT INTO record_fetches VALUES (10, 's', ?, 1, 1)", (int(time.time() * 1000),))
            st.db.commit()
        self.assertEqual(lineup_seeds.fetched_groups({10}, UID), set())   # read-only, not migrated: no column, no count
        self.assertIn("fetched within 24 h: 0", self.main("plan", "1")[1])
        self.assertEqual(self.live_rows(), [(10, 0)])

    def test_harvest_that_raises_or_drops_the_stream_writes_no_rows(self):
        grp = [{"grp": 10, "svr_ms": 5, "listed": 1, "queried": 1}]
        _FakeSession.script = outcome(groups=grp)
        with mock.patch.object(fr.records, "harvest", mock.Mock(side_effect=ValueError("secret"))):
            code, out, err = self.main("run", "1", "--to", "127.0.0.1:9")
        self.assertEqual(code, 1)
        self.assertIn("harvest failed (ValueError)", out)
        self.assertNotIn("secret", out + err)
        self.assertEqual(self.live_rows(), [])
        for key in ("not_gate", "bad_streams"):
            with self.subTest(key=key):
                self.harvest_result[key] = 1
                _FakeSession.script = outcome(groups=grp)
                code, out, _ = self.main("run", "1", "--to", "127.0.0.1:9")
                self.assertEqual(code, 1)
                self.assertIn("no fetch rows written", out)
                self.assertEqual(self.live_rows(), [])
                self.harvest_result[key] = 0

    def test_error_stop_prints_the_class_name_and_still_writes_finished_groups(self):
        grp = [{"grp": 10, "svr_ms": 5, "listed": 1, "queried": 1}]
        o = outcome("error", groups=grp)
        o.detail = "BrokenPipeError"
        _FakeSession.script = o
        code, out, _ = self.main("run", "1", "3", "--to", "127.0.0.1:9")
        self.assertEqual(code, 10)
        self.assertIn("stopped: error (BrokenPipeError)", out)
        self.assertEqual(len(self.harvested), 1)
        self.assertEqual(self.live_rows(), [(10, 0)])

    def test_fetch_rows_are_per_account(self):
        now = int(time.time() * 1000)
        _FakeSession.script = outcome(groups=[{"grp": 10, "svr_ms": now, "listed": 1, "queried": 1}])
        with mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            self.assertEqual(self.main("run", "1", "--live", acct="acct1")[0], 0)
            self.assertIn("fetched within 24 h: 1", self.main("plan", "1", acct="acct1")[1])
            self.assertIn("fetched within 24 h: 0", self.main("plan", "1", acct="acct2")[1])
            _FakeSession.calls = []
            code, out, _ = self.main("run", "1", "--live", acct="acct2")   # still to fetch for the other account
        self.assertEqual(_FakeSession.calls[0]["groups"], [10])
        st = fr.open_store()
        with st:
            self.assertEqual(st.db.execute(
                "SELECT f.live, a.uid FROM record_fetches f JOIN record_fetch_accounts a ON a.session = f.session "
                "ORDER BY a.uid").fetchall(), [(1, UID), (1, OTHER_UID)])
            self.assertEqual([r[1] for r in st.db.execute("PRAGMA table_info(record_fetches)")],
                             ["grp", "session", "svr_ms", "listed", "queried", "live"])   # main's six columns

    def test_the_session_gets_the_accounts_uid_only_on_a_live_run(self):
        with mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            self.main("run", "1", "--live", acct="acct2")
        self.main("run", "1", "--to", "127.0.0.1:9", acct="acct2")
        self.assertEqual([c["expect_uid"] for c in _FakeSession.calls], [OTHER_UID, None])

    def test_the_template_is_asked_for_the_named_account(self):
        asked = []
        with mock.patch.object(fr, "template", lambda roots, rk, pool=None, uid=None: asked.append(uid) or
                               {"sdk": {}, "login": {}, "svr_ms": 1}):
            self.main("run", "1", "--to", "127.0.0.1:9", acct="acct2")
        self.assertEqual(asked, [OTHER_UID])

    def test_a_to_run_takes_no_lock_and_no_adb_check(self):
        with mock.patch.object(fr.accounts, "live_guard", side_effect=AssertionError("guard")):
            self.assertEqual(self.main("run", "1", "--to", "127.0.0.1:9")[0], 0)
        self.assertFalse((Path(self.tmp.name) / "locks").exists())

    def test_a_live_run_is_refused_with_exit_14_when_the_guard_refuses(self):
        def refuse(name):
            raise fr.accounts.GuardError(f"the game client of {name} is running on its emulator: close it first")
        with mock.patch.object(fr.accounts, "live_guard", refuse), \
                mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            code, out, err = self.main("run", "1", "--live", acct="acct2")
        self.assertEqual(code, 14)
        self.assertIn("acct2", err)
        self.assertNotIn(str(OTHER_UID), out + err)
        self.assertEqual(_FakeSession.calls, [])

    def test_a_live_run_prints_the_name_and_never_a_uid(self):
        with mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            code, out, err = self.main("run", "1", "--live", acct="acct2")
        self.assertEqual(code, 0)
        self.assertIn("client not checked", out)
        for u in (UID, OTHER_UID):
            self.assertNotIn(str(u), out + err)

    def seed_rows(self, sessions, folders=()):
        st = fr.records.open_store()
        with st:
            st.db.execute(fr.FETCHES)
            for s in sessions:
                st.db.execute("INSERT INTO record_fetches VALUES (10, ?, 1, 1, 1, 1)", (s,))   # main's 6-value INSERT
            st.db.commit()
        for f in folders:
            (Path(self.tmp.name) / "records" / "sessions" / f).mkdir(parents=True)

    def test_the_migration_places_rows_by_their_folders_frames_and_runs_twice_without_change(self):
        ev = {"fetch-a": [UID, UID], "fetch-b": [OTHER_UID], "fetch-c": [UID, OTHER_UID], "fetch-d": []}
        self.seed_rows(["fetch-a", "fetch-b", "fetch-c", "fetch-d", "fetch-gone"], folders=list(ev))
        with mock.patch.object(fr.accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(fr.accounts, "folder_uids", lambda d, p, k: ev[Path(d).name]):
            for _ in range(2):
                st = fr.open_store()
                with st:
                    got = dict(st.db.execute("SELECT session, uid FROM record_fetch_accounts").fetchall())
        self.assertEqual(got, {"fetch-a": UID, "fetch-b": OTHER_UID})   # no row: two accounts, no evidence, folder gone

    def test_a_store_written_by_mains_six_value_insert_still_works_and_is_placed_by_the_migration(self):
        """An older checkout INSERTs 6 positional values and never knows the side table; its rows are placed at open."""
        self.seed_rows(["fetch-a"], folders=["fetch-a", "fetch-b"])
        ev = {"fetch-a": [UID], "fetch-b": [OTHER_UID]}
        with mock.patch.object(fr.accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(fr.accounts, "folder_uids", lambda d, p, k: ev[Path(d).name]):
            st = fr.open_store()
            with st:
                self.assertEqual(st.db.execute("SELECT session, uid FROM record_fetch_accounts").fetchall(),
                                 [("fetch-a", UID)])
                now = int(time.time() * 1000)
                st.db.execute("INSERT INTO record_fetches VALUES (20, 'fetch-b', ?, 1, 1, 1)", (now,))   # main, later
                st.db.commit()
            st = fr.open_store()
            with st:
                self.assertEqual(sorted(st.db.execute("SELECT session, uid FROM record_fetch_accounts").fetchall()),
                                 [("fetch-a", UID), ("fetch-b", OTHER_UID)])
                self.assertEqual(fr.fresh_groups(st.db, {10, 20}, 24, now + 1000, UID), set())   # svr_ms 1: stale
                self.assertEqual(fr.fresh_groups(st.db, {10, 20}, 24, now + 1000, OTHER_UID), {20})

    def test_the_migration_reads_no_folder_when_every_row_has_an_account(self):
        self.seed_rows([], folders=["fetch-a"])
        with mock.patch.object(fr.accounts, "_pool_key", side_effect=AssertionError("pool")):
            st = fr.open_store()   # no row without an account: nothing to place
            st.close() if hasattr(st, "close") else None

    def test_session_folders_are_outside_captures_streams_and_named_by_time(self):
        self.main("run", "1", "--to", "127.0.0.1:9")
        folder = Path(_FakeSession.calls[0]["transport"])
        self.assertEqual(folder.parent, Path(self.tmp.name).resolve() / "records" / "sessions")
        self.assertRegex(folder.name, r"^fetch-\d{8}T\d{6}Z$")
        self.assertEqual(self.harvested, [[folder]])

    def test_a_taken_session_name_gets_a_suffix(self):
        import datetime
        now = datetime.datetime(2026, 12, 7, 1, 2, 3, tzinfo=datetime.timezone.utc)
        base = Path(self.tmp.name) / "s"
        names = [fr.session_folder(base, now).name for _ in range(3)]
        self.assertEqual(names, ["fetch-20261207T010203Z", "fetch-20261207T010203Z-2", "fetch-20261207T010203Z-3"])

    def test_live_run_resolves_the_host_through_the_client_and_never_a_socket_here(self):
        with mock.patch.object(fr, "first_gate", lambda cfg, rk, sk, pool: "203.0.113.5:443"):
            self.main("run", "1", "--live")
        call = _FakeSession.calls[0]
        self.assertEqual(call["cfg"]["host"]["gate"], ["203.0.113.5:443"])

    def test_missing_template_and_keys_are_named(self):
        with mock.patch.object(fr, "template", mock.Mock(side_effect=fr.Missing("an official Android pair"))):
            code, _, err = self.main("run", "1", "--to", "127.0.0.1:9")
        self.assertEqual(code, 1)
        self.assertIn("an official Android pair", err)
        with mock.patch.object(fr, "inputs", mock.Mock(side_effect=fr.Missing("WORK/keys/request.key; WORK/keys/sign.key"))):
            code, _, err = self.main("run", "1", "--to", "127.0.0.1:9")
        self.assertEqual(code, 1)
        self.assertIn("request.key", err)
        self.assertEqual(_FakeSession.calls, [])

    def test_output_holds_counts_only(self):
        _FakeSession.script = outcome(groups=[{"grp": 10, "svr_ms": 5, "listed": 3, "queried": 3}])
        _, out, err = self.main("run", "1", "--to", "127.0.0.1:9")
        self.assertNotIn("127.0.0.1", out + err)
        self.assertNotIn(PTOKEN, out + err)


class GroupRuleGameFiles(unittest.TestCase):
    """`group_failures` against the real config (skips without WORK/igame): the group of Union Campaign stage 1 shows
    the records button, an id not in the config and a group with IsBtCheckEnabled false do not."""

    def test_union_group_passes_and_the_others_name_their_failed_test(self):
        if not host.available():
            self.skipTest("no WORK/igame")
        from tools import modes
        lua = host.new_runtime()
        host.load(lua)
        try:
            _, _, groups = modes.read_union_config(lua)
        except Exception:
            self.skipTest("no Union Campaign config")
        got = fr.group_failures([groups[0], 999999999])
        self.assertEqual(list(got), [999999999])
        self.assertIn("not in the config", got[999999999])
        every = fr.group_failures(sorted(set(fr.stage_groups().values())))   # stage groups: some have no check
        why = next((w for w in every.values() if "IsBtCheckEnabled" in w), None)
        if why is None:
            self.skipTest("no stage group with IsBtCheckEnabled false in this config")
        self.assertEqual(why, "has BattleGroup.IsBtCheckEnabled false")

    def test_a_mode_94_group_is_refused_for_IsRecordRecommend(self):
        """A group of the BossRaceShare config (mode 94), read as the client's table is, passes the check flag and is
        refused by its mode; the ids are derived at run time."""
        if not host.available():
            self.skipTest("no WORK/igame")
        lua = host.new_runtime()
        host.load(lua)
        rows = lua.eval("""function()
          pcall(function() ed.ConfigMgr:LoadConfigFile('BossRaceShare') end)
          local gs = {}
          for _, r in pairs(ed.getDataTable('BossRaceShare')) do gs[#gs + 1] = r.BattleGroupID end
          return gs
        end""")()
        groups = sorted({int(g) for g in host.to_py(rows) if g})
        if not groups:
            self.skipTest("no BossRaceShare rows")
        got = fr.group_failures(groups[:1])
        self.assertEqual(list(got), groups[:1])
        self.assertIn("IsRecordRecommend", got[groups[0]])
        self.assertIn("mode 94", got[groups[0]])


class InputsTests(unittest.TestCase):
    def test_a_bare_work_folder_names_every_missing_input(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}):
            with self.assertRaises(fr.Missing) as cm:
                fr.inputs(True)
        for what in ("request.key", "sign.key", "WORK/igame", "captures/streams"):
            self.assertIn(what, str(cm.exception))


if __name__ == "__main__":
    unittest.main()
