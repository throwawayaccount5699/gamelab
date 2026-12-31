"""ENV-2 step 2: `tools.accounts`, the capture-reading wrapper, the folder attribution and the CLI.

Synthetic folders and made-up uids. The real-data part skips without the work folder and its request key."""
import contextlib
import importlib.util
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from gamelab import accounts as registry
from gamelab.accounts import AccountError
from tools import accounts, lineup

ROOT = Path(__file__).resolve().parent.parent
U1, U2, U3 = 11111111, 22222222, 33333333


def user(uid):
    return SimpleNamespace(uid=uid)


def rows(*specs):
    """scan_captures rows: logins (ms, n, dir, user) and templates (ms, n, dir, uid, up, data)."""
    logins = [(ms, n, d, user(u)) for ms, n, d, u in specs]
    templates = [(ms, 100 + n, d, u, f"up{n}", f"data{n}") for ms, n, d, u in specs]
    return logins, templates, {"hero": 1}


def run(argv, env=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = accounts.main(argv)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class Work(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        patch = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)})
        patch.start()
        self.addCleanup(patch.stop)
        self.keys = self.work / "keys"
        self.keys.mkdir()

    def register(self, **names):
        for name, uid in names.items():
            (self.keys / f"{name}.uid").write_text(f"{uid}\n")


class ReadAccount(unittest.TestCase):
    def read(self, scanned, *args, **kw):
        with mock.patch.object(lineup, "scan_captures", return_value=scanned), \
                mock.patch.object(lineup, "account_folders", return_value=[]):
            return accounts.read_account(["/x/a"], None, None, *args, **kw)

    def lineup_read(self, scanned, uid):
        with mock.patch.object(lineup, "scan_captures", return_value=scanned), \
                mock.patch.object(lineup, "account_folders", return_value=[]):
            return lineup.read_account(["/x/a"], None, None, uid, table={})

    def test_is_lineups_read_account_with_a_uid(self):
        """Step 10: the wrapper calls `lineup.read_account`, so the two give the same dict key by key."""
        scanned = rows((100, 1, "a", U1), (300, 2, "b", U2), (200, 3, "c", U1), (250, 4, "d", U2))
        for uid in (U1, U2):
            mine = self.read(scanned, uid=uid, table={})
            theirs = self.lineup_read(scanned, uid)
            self.assertEqual(mine, theirs)
            self.assertEqual(mine["uid"], uid)
            self.assertNotIn(str(uid), mine["note"])

    def test_two_accounts_and_no_choice(self):
        scanned = rows((100, 1, "a", U1), (300, 2, "b", U2))
        with self.assertRaises(AccountError) as cm:
            self.read(scanned, table={"acct1": U1, "acct2": U2})
        self.assertNotIn(str(U1), str(cm.exception))
        self.assertIn("acct1, acct2", str(cm.exception))

    def test_one_account_needs_no_registry(self):
        out = self.read(rows((100, 1, "a", U1), (200, 2, "b", U1)), table={})
        self.assertEqual((out["uid"], out["name"], out["user_dir"]), (U1, None, "b"))
        self.assertNotIn(str(U1), out["note"])

    def test_named_account_picks_its_login(self):
        scanned = rows((100, 1, "a", U1), (300, 2, "b", U2))
        out = self.read(scanned, acct="acct1", table={"acct1": U1, "acct2": U2})
        self.assertEqual((out["uid"], out["name"], out["user_dir"]), (U1, "acct1", "a"))
        self.assertIn("acct1", out["note"])
        self.assertIn("1 templates of other accounts", out["note"])

    def test_named_account_with_no_login(self):
        with self.assertRaises(AccountError) as cm:
            self.read(rows((100, 1, "a", U1)), acct="acct2", table={"acct1": U1, "acct2": U2})
        self.assertIn("acct2", str(cm.exception))
        self.assertNotIn(str(U2), str(cm.exception))

    def test_no_login_at_all(self):
        with self.assertRaises(AccountError):
            self.read(([], [], {}), table={})


class FolderEvidence(unittest.TestCase):
    def msg(self, kind, uid, which):
        """A fake cs.Up (which="req") or cs.Dn (which="reply") carrying a conn action."""
        conn = SimpleNamespace(WhichOneof=lambda _: kind, reconnect=SimpleNamespace(uid=uid),
                               login=SimpleNamespace(user=SimpleNamespace(uid=uid)))
        return SimpleNamespace(WhichOneof=lambda _: "conn", conn=conn, cliSeq=1, svrMs=0, ListFields=lambda: [],
                               DESCRIPTOR=SimpleNamespace(full_name="cs.Dn"))

    def test_request_and_reply_uid(self):
        self.assertEqual(accounts.request_uid(self.msg("reconnect", U1, "req")), ("reconnect", U1))
        self.assertEqual(accounts.request_uid(self.msg("sdkLogin", 0, "req")), ("sdkLogin", None))
        self.assertEqual(accounts.request_uid(self.msg("heartbeat", 0, "req")), (None, None))
        self.assertEqual(accounts.reply_uid(self.msg("login", U1, "reply")), U1)
        self.assertIsNone(accounts.reply_uid(self.msg("sdkLogin", U1, "reply")))
        self.assertIsNone(accounts.reply_uid(self.msg("login", 0, "reply")))
        other = SimpleNamespace(WhichOneof=lambda _: "stage")
        self.assertEqual(accounts.request_uid(other), (None, None))
        self.assertIsNone(accounts.reply_uid(other))

    def test_folder_uids_per_connection(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            names = ["1_a.1-b.2_up.bin", "2_a.1-b.2_up.bin", "3_a.1-b.2_up.bin", "4_a.1-127.0.0.1.9_up.bin",
                     "5_a.1-b.2_up.bin"]
            for n in names:
                (t / n).write_bytes(b"")
            by_up = {names[0]: self.msg("sdkLogin", 0, "req"), names[1]: self.msg("reconnect", U2, "req"),
                     names[2]: self.msg("sdkLogin", 0, "req"), names[3]: self.msg("reconnect", U3, "req"),
                     names[4]: self.msg("heartbeat", 0, "req")}
            dn_login = {names[0].replace("_up", "_dn"): U1}
            for n in dn_login:
                (t / n).write_bytes(b"")

            def fake(path, pool, key, type_name):
                name = Path(path).name
                if type_name == "cs.Up":
                    yield by_up[name]
                elif name in dn_login:
                    yield self.msg("heartbeat", 0, "reply")
                    yield self.msg("login", dn_login[name], "reply")

            with mock.patch.object(accounts, "_messages", fake):
                got = accounts.folder_uids(t, None, None)
        # sdkLogin with a reply, a reconnect; no reply, the offline server and a heartbeat give nothing
        self.assertEqual(got, [U1, U2])

    def test_gate_only_is_the_gate_uids(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "1_a.1-b.2_up.bin").write_bytes(b"")
            with mock.patch.object(accounts, "_messages",
                                   lambda path, pool, key, tn: iter([self.msg("reconnect", U1, "req")])):
                accounts._SEGMENTS.clear()
                self.assertEqual(accounts.folder_uids(t, None, None, gate_only=True), [U1])
                self.assertEqual(accounts.folder_uids(t, None, None), [U1])
            accounts._SEGMENTS.clear()

    def test_split_folders(self):
        uids = {"mine": [U1, U1], "none": [], "other": [U2], "mixed": [U1, U2]}
        with mock.patch.object(accounts, "folder_uids", lambda d, p, k: uids[d]):
            got = accounts.split_folders(["mine", "none", "other", "mixed"], U1, None, None)
        self.assertEqual(got, (["mine"], ["none"], ["other", "mixed"]))


# --- ENV-3 step 1: connection evidence ----------------------------------------------------------------------------

def _evidence_pool():
    """Hand-written descriptors with the real type names: `msg.BtData` (self.players[].uid), the four `cs_common`
    holders, `msg.BtRecord`, `msg.BtMsg` and a wrapper with repeated holders. Synthetic."""
    U32, I64, MSG = 13, 3, 11
    ONE, MANY = 1, 3
    pool = descriptor_pool.DescriptorPool()

    def add(name, package, deps, msgs):
        f = descriptor_pb2.FileDescriptorProto(name=name, package=package, syntax="proto3", dependency=deps)
        for mname, fields in msgs:
            m = f.message_type.add(name=mname)
            for i, (fname, typ, label, ref) in enumerate(fields, 1):
                kw = {"type_name": ref} if ref else {}
                m.field.add(name=fname, number=i, type=typ, label=label, **kw)
        pool.Add(f)

    add("msg.proto", "msg", [], [
        ("BtPlayerSet", [("uid", I64, ONE, None)]),
        ("BtSelf", [("players", MSG, MANY, ".msg.BtPlayerSet")]),
        ("BtData", [("mode", U32, ONE, None), ("self", MSG, ONE, ".msg.BtSelf")]),
        ("BtRecord", [("data", MSG, ONE, ".msg.BtData")]),
        ("BtMsg", [("data", MSG, ONE, ".msg.BtData")])])
    add("cs_common.proto", "cs_common", ["msg.proto"], [
        ("Dn_StartBattle", [("data", MSG, ONE, ".msg.BtData")]),
        ("Dn_EndBattle", [("data", MSG, ONE, ".msg.BtData")]),
        ("Dn_AutoBattle", [("data", MSG, ONE, ".msg.BtData")]),
        ("Dn_StartBattleRound", [("roundData", MSG, ONE, ".msg.BtData")]),
        ("Dn_Other", [("data", MSG, ONE, ".msg.BtData")]),
        ("Dn_Many", [("data", MSG, MANY, ".msg.BtData")])])
    add("wrap.proto", "wrap", ["msg.proto", "cs_common.proto"], [
        ("Reply", [("a", MSG, ONE, ".cs_common.Dn_StartBattle"), ("b", MSG, ONE, ".cs_common.Dn_EndBattle"),
                   ("rec", MSG, ONE, ".msg.BtRecord"), ("bm", MSG, ONE, ".msg.BtMsg"),
                   ("other", MSG, ONE, ".cs_common.Dn_Other"), ("many", MSG, ONE, ".cs_common.Dn_Many")])])
    return pool


EVIDENCE_POOL = _evidence_pool()


def new(name):
    return message_factory.GetMessageClass(EVIDENCE_POOL.FindMessageTypeByName(name))()


def bt(*uids, into=None):
    d = into if into is not None else new("msg.BtData")
    for u in uids:
        d.self.players.add(uid=u)
    d.mode = 1
    return d


class BattleUids(unittest.TestCase):
    def test_each_holder_counts_whatever_the_field_is_called(self):
        for name, field in (("Dn_StartBattle", "data"), ("Dn_EndBattle", "data"), ("Dn_AutoBattle", "data"),
                            ("Dn_StartBattleRound", "roundData")):
            m = new("cs_common." + name)
            bt(U1, into=getattr(m, field))
            self.assertEqual(list(accounts.battle_uids(m)), [U1], name)

    def test_other_holders_give_nothing(self):
        r = new("wrap.Reply")
        bt(U1, into=r.rec.data)
        bt(U2, into=r.bm.data)
        bt(U3, into=r.other.data)
        self.assertEqual(list(accounts.battle_uids(r)), [])
        solo = new("msg.BtRecord")
        bt(U1, into=solo.data)
        self.assertEqual(list(accounts.battle_uids(solo)), [])

    def test_repeated_field_of_a_holder_gives_nothing(self):
        m = new("cs_common.Dn_Many")
        bt(U1, into=m.data.add())
        self.assertEqual(list(accounts.battle_uids(m)), [])

    def test_no_players_and_uid_zero_give_nothing(self):
        m = new("cs_common.Dn_StartBattle")
        m.data.mode = 1
        self.assertEqual(list(accounts.battle_uids(m)), [])
        bt(0, into=m.data)
        self.assertEqual(list(accounts.battle_uids(m)), [])

    def test_only_the_first_player(self):
        m = new("cs_common.Dn_StartBattle")
        bt(U1, U2, into=m.data)
        self.assertEqual(list(accounts.battle_uids(m)), [U1])

    def test_two_battles_in_one_reply(self):
        r = new("wrap.Reply")
        bt(U1, into=r.a.data)
        bt(U2, into=r.b.data)
        self.assertEqual(sorted(accounts.battle_uids(r)), [U1, U2])

    def test_no_battle_is_empty(self):
        self.assertEqual(list(accounts.battle_uids(new("wrap.Reply"))), [])


def seg(pair="p", kind=None, gate=None, t0=100, t1=200, c0=1, c1=5, folder="f", battles=()):
    return accounts.Segment(folder, pair, kind, gate, tuple(battles), t0, t1, c0, c1)


class ContinuedUid(unittest.TestCase):
    def test_a_login_or_reconnect_before_it(self):
        for kind in ("sdkLogin", "reconnect"):
            first = seg(kind=kind, gate=U1, t0=10, t1=20, c0=1, c1=3)
            later = seg(t0=30, t1=40, c0=4, c1=6)
            self.assertEqual(accounts.continued_uid(later, [first, later]), U1)

    def test_a_chain_of_three_gives_the_first_uid(self):
        a = seg(kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=3)
        b = seg(t0=30, t1=40, c0=4, c1=6, folder="g")
        c = seg(t0=50, t1=60, c0=7, c1=9, folder="h")
        self.assertEqual(accounts.continued_uid(c, [a, b, c]), U1)

    def test_a_newer_login_wins_over_an_older_one(self):
        old = seg(kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=3)
        newer = seg(kind="sdkLogin", gate=U2, t0=30, t1=40, c0=1, c1=3, folder="g")
        later = seg(t0=50, t1=60, c0=4, c1=6, folder="h")
        self.assertEqual(accounts.continued_uid(later, [old, newer, later]), U2)

    def test_an_opening_without_a_uid_stops_the_search(self):
        old = seg(kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=3)
        bare = seg(kind="sdkLogin", gate=None, t0=30, t1=40, c0=1, c1=3, folder="g")
        later = seg(t0=50, t1=60, c0=4, c1=6, folder="h")
        self.assertIsNone(accounts.continued_uid(later, [old, bare, later]))

    def test_cliseq_must_advance(self):
        for c1 in (4, 9):
            first = seg(kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=c1)
            later = seg(t0=30, t1=40, c0=4, c1=6)
            self.assertIsNone(accounts.continued_uid(later, [first, later]))

    def test_reply_time_must_not_pass_the_start(self):
        first = seg(kind="sdkLogin", gate=U1, t0=10, t1=31, c0=1, c1=3)
        later = seg(t0=30, t1=40, c0=4, c1=6)
        self.assertIsNone(accounts.continued_uid(later, [first, later]))
        first = first._replace(t1=30)
        self.assertEqual(accounts.continued_uid(later, [first, later]), U1)

    def test_no_time_gives_none_and_untimed_predecessors_are_ignored(self):
        first = seg(kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=3)
        untimed = seg(t0=None, t1=None, c0=3, c1=4, folder="g")
        later = seg(t0=30, t1=40, c0=5, c1=6, folder="h")
        self.assertIsNone(accounts.continued_uid(untimed, [first, untimed]))
        self.assertEqual(accounts.continued_uid(later, [first, untimed, later]), U1)

    def test_other_pair_nothing_earlier_or_only_later(self):
        first = seg(pair="q", kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=3)
        later = seg(t0=30, t1=40, c0=4, c1=6)
        self.assertIsNone(accounts.continued_uid(later, [first, later]))
        self.assertIsNone(accounts.continued_uid(later, [later]))
        after = seg(kind="sdkLogin", gate=U1, t0=50, t1=60, c0=7, c1=9, folder="g")
        self.assertIsNone(accounts.continued_uid(later, [later, after]))

    def test_a_broken_link_in_the_chain(self):
        a = seg(kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=3)
        b = seg(t0=30, t1=40, c0=2, c1=6, folder="g")   # cliSeq starts before a ends
        c = seg(t0=50, t1=60, c0=7, c1=9, folder="h")
        self.assertIsNone(accounts.continued_uid(c, [a, b, c]))

    def test_equal_times_the_greater_folder_wins(self):
        a = seg(kind="sdkLogin", gate=U1, t0=10, t1=20, c0=1, c1=3, folder="a")
        b = seg(kind="sdkLogin", gate=U2, t0=10, t1=20, c0=1, c1=3, folder="b")
        later = seg(t0=30, t1=40, c0=4, c1=6, folder="c")
        self.assertEqual(accounts.continued_uid(later, [a, b, later]), U2)

    def test_a_long_chain_does_not_recurse(self):
        chain = [seg(kind="sdkLogin", gate=U1, t0=1, t1=1, c0=1, c1=1, folder="f0")]
        for i in range(1, 2001):
            chain.append(seg(t0=i + 1, t1=i + 1, c0=i + 1, c1=i + 1, folder=f"f{i}"))
        self.assertEqual(accounts.continued_uid(chain[-1], chain), U1)


class Segments(unittest.TestCase):
    """`segments` with `_messages` faked: a stream file's content is a list of (cliSeq or svrMs, ...) records."""
    def setUp(self):
        accounts._SEGMENTS.clear()
        self.addCleanup(accounts._SEGMENTS.clear)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve() / "cap"
        self.dir.mkdir()
        self.up = {}   # file name -> list of fake cs.Up
        self.dn = {}   # file name -> list of fake cs.Dn
        self.calls = []

    def stream(self, name, ups, dns=None, battle=None):
        self.up[name] = ups
        (self.dir / name).write_bytes(b"x")
        if dns is not None:
            dn = name.replace("_up.bin", "_dn.bin")
            self.dn[dn] = dns
            (self.dir / dn).write_bytes(b"y")

    def up_msg(self, kind, uid=0, seq=1):
        conn = SimpleNamespace(WhichOneof=lambda _: kind, reconnect=SimpleNamespace(uid=uid))
        return SimpleNamespace(WhichOneof=lambda _: "conn", conn=conn, cliSeq=seq)

    def dn_msg(self, ms, login=0):
        conn = SimpleNamespace(WhichOneof=lambda _: "login", login=SimpleNamespace(user=SimpleNamespace(uid=login)))
        return SimpleNamespace(WhichOneof=lambda _: "conn", conn=conn, svrMs=ms, cliSeq=0)

    def fake(self, path, pool, key, type_name):
        self.calls.append(Path(path).name)
        name = Path(path).name
        yield from (self.up if type_name == "cs.Up" else self.dn).get(name, [])

    def run_segments(self, folder=None, pool=None, key=None):
        with mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: getattr(m, "battle", ())):
            return accounts.segments(folder or self.dir, pool, key)

    def test_login_segment_fields(self):
        d = self.dn_msg(500, login=U1)
        d.battle = (U2, U1)
        self.stream("1_a.1-b.2_up.bin", [self.up_msg("sdkLogin", seq=3), self.up_msg("heartbeat", seq=7)],
                    [self.dn_msg(0), d, self.dn_msg(400)])
        (s,) = self.run_segments()
        self.assertEqual((s.pair, s.kind, s.gate, s.battles, s.t0, s.t1, s.c0, s.c1),
                         ("a.1-b.2", "sdkLogin", U1, (U1, U2), 400, 500, 3, 7))

    def test_offline_server_undecodable_and_missing_dn(self):
        self.stream("1_a.1-127.0.0.1.9_up.bin", [self.up_msg("reconnect", U1)], [self.dn_msg(5)])
        self.stream("2_a.1-b.2_up.bin", [])
        self.stream("3_a.1-b.3_up.bin", [self.up_msg("reconnect", U1)])
        got = self.run_segments()
        self.assertEqual([s.pair for s in got], ["a.1-b.3"])
        self.assertEqual((got[0].t0, got[0].t1, got[0].battles), (None, None, ()))

    def test_zero_times_login_without_reply_and_reconnect_zero(self):
        self.stream("1_a.1-b.2_up.bin", [self.up_msg("sdkLogin")], [self.dn_msg(0)])
        self.stream("2_a.1-b.3_up.bin", [self.up_msg("reconnect", 0)], [self.dn_msg(0)])
        a, b = self.run_segments()
        self.assertEqual((a.kind, a.gate, a.t0, a.t1), ("sdkLogin", None, None, None))
        self.assertEqual((b.kind, b.gate), ("reconnect", None))

    def test_empty_or_missing_folder_and_str_equals_path(self):
        self.assertEqual(self.run_segments(), [])
        self.assertEqual(self.run_segments(self.dir / "nope"), [])
        self.stream("1_a.1-b.2_up.bin", [self.up_msg("reconnect", U1)], [self.dn_msg(5)])
        self.assertEqual(self.run_segments(str(self.dir)), self.run_segments(self.dir))

    def test_cache(self):
        name = "1_a.1-b.2_up.bin"
        self.stream(name, [self.up_msg("reconnect", U1)], [self.dn_msg(5)])
        pool = object()
        first = self.run_segments(pool=pool, key="k")
        n = len(self.calls)
        self.assertGreater(n, 0)
        self.assertEqual(self.run_segments(pool=pool, key="k"), first)
        self.assertEqual(len(self.calls), n)              # a second call reads nothing
        (self.dir / name).write_bytes(b"xx")               # a changed size reads again
        self.run_segments(pool=pool, key="k")
        self.assertGreater(len(self.calls), n)
        n = len(self.calls)
        os.utime(self.dir / name, ns=(1, 1))               # a changed mtime reads again
        self.run_segments(pool=pool, key="k")
        self.assertGreater(len(self.calls), n)
        n = len(self.calls)
        self.stream("2_a.1-b.3_up.bin", [self.up_msg("reconnect", U1)])   # an added stream file reads again
        self.run_segments(pool=pool, key="k")
        self.assertGreater(len(self.calls), n)
        n = len(self.calls)
        self.run_segments(pool=object(), key="k")          # another pool object reads again
        self.assertGreater(len(self.calls), n)
        n = len(self.calls)
        self.run_segments(pool=pool, key="other")          # another key reads again
        self.assertGreater(len(self.calls), n)

    def test_two_pools_on_one_folder_leave_one_cache_entry(self):
        self.stream("1_a.1-b.2_up.bin", [self.up_msg("reconnect", U1)], [self.dn_msg(5)])
        self.run_segments(pool=object(), key="k")
        self.run_segments(pool=object(), key="k")
        self.run_segments(pool=None, key="other")
        self.assertEqual(len(accounts._SEGMENTS), 1)

    def test_unreadable_folder_raises_missing_folder_does_not(self):
        self.assertEqual(self.run_segments(self.dir / "nope"), [])
        with mock.patch.object(accounts, "_signature", side_effect=PermissionError("no")):
            with self.assertRaises(PermissionError):
                self.run_segments()
            self.stream("1_a.1-b.2_up.bin", [self.up_msg("reconnect", U1)], [self.dn_msg(5)])
            self.assertEqual(accounts.siblings(self.dir, None, None), [])  # an unreadable sibling is skipped

    def test_siblings_read_the_parent_folder(self):
        other = self.dir.parent / "cap2"
        other.mkdir()
        self.stream("1_a.1-b.2_up.bin", [self.up_msg("reconnect", U1)], [self.dn_msg(5)])
        with mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: ()):
            got = accounts.siblings(self.dir, None, None)
            self.assertEqual(accounts.siblings(self.dir / "nope", None, None), [])
        self.assertEqual([s.pair for s in got], ["a.1-b.2"])


class FolderUidsEvidence(unittest.TestCase):
    """ENV-3 step 2: `folder_uids` counts a login, a continued connection and own battles. `_messages` is faked
    per (folder name, file name); `battle_uids` reads a `battle` attribute of the fake reply."""
    def setUp(self):
        accounts._SEGMENTS.clear()
        self.addCleanup(accounts._SEGMENTS.clear)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.up, self.dn, self.seen = {}, {}, []

    def stream(self, folder, pair, kind, uid=0, login=0, seq=(1, 2), ms=(100, 200), battle=()):
        """One stream pair: requests `seq`, replies at `ms`; `kind` None gives a heartbeat opening-less segment."""
        d = self.root / folder
        d.mkdir(exist_ok=True)
        n = len([f for f in d.iterdir() if f.name.endswith("_up.bin")]) + 1
        name = f"{n}_{pair}_up.bin"
        (d / name).write_bytes(b"x")
        (d / name.replace("_up", "_dn")).write_bytes(b"y")
        conn = SimpleNamespace(WhichOneof=lambda _: kind or "heartbeat", reconnect=SimpleNamespace(uid=uid))
        self.up[(folder, name)] = [SimpleNamespace(WhichOneof=lambda _: "conn", conn=conn, cliSeq=q) for q in seq]
        replies = []
        for i, m in enumerate(ms):
            lc = SimpleNamespace(WhichOneof=lambda _: "login", login=SimpleNamespace(user=SimpleNamespace(
                uid=login if i == 0 else 0)))
            r = SimpleNamespace(WhichOneof=lambda _: "conn", conn=lc, svrMs=m, cliSeq=0)
            r.battle = tuple(battle) if i == 0 else ()
            replies.append(r)
        self.dn[(folder, name.replace("_up", "_dn"))] = replies
        return d

    def fake(self, path, pool, key, type_name):
        path = Path(path)
        self.seen.append((path.parent.name, path.name))
        yield from (self.up if type_name == "cs.Up" else self.dn).get((path.parent.name, path.name), [])

    def uids(self, folder, **kw):
        with mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: getattr(m, "battle", ())):
            return accounts.folder_uids(self.root / folder, None, None, **kw)

    def test_one_reading_asks_for_the_siblings_once(self):
        """And the next reading sees a folder that came meanwhile."""
        self.stream("a", "p", "sdkLogin", login=U1, seq=(1, 2), ms=(100, 200))
        dirs = [self.stream(f, "p", None, seq=(n, n), ms=(n * 100, n * 100)) for n, f in ((3, "b"), (4, "c"), (5, "d"))]
        real, asked = accounts._signature, []
        with mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: getattr(m, "battle", ())), \
                mock.patch.object(accounts, "_signature", lambda f: asked.append(f.name) or real(f)):
            first = accounts.account_dirs(dirs, U1, None, None, out=lambda line: None)
            self.assertEqual(max(asked.count(f) for f in "abcd"), 2)  # its own reading, and once for all as a sibling
            self.assertIsNone(accounts._SIBLINGS)
            new = self.stream("e", "q", "sdkLogin", login=U2, seq=(9, 9), ms=(900, 900))
            again = accounts.account_dirs([*dirs, new], U1, None, None, out=lambda line: None)
        self.assertEqual((first, again), (dirs, dirs))

    def test_own_battles_without_login(self):
        self.stream("a", "p", None, battle=(U1,))
        self.assertEqual(self.uids("a"), [U1])

    def test_continued_from_a_sibling_login(self):
        self.stream("a", "p", "sdkLogin", login=U1, seq=(1, 2), ms=(100, 200))
        self.stream("b", "p", None, seq=(3, 4), ms=(300, 400))
        self.assertEqual(self.uids("b"), [U1])

    def test_both_kinds_agree_or_differ(self):
        self.stream("a", "p", "sdkLogin", login=U1)
        self.stream("b", "p", None, seq=(3, 4), ms=(300, 400), battle=(U1,))
        self.assertEqual(self.uids("b"), [U1])
        self.stream("c", "p", None, seq=(5, 6), ms=(500, 600), battle=(U2,))
        self.assertEqual(self.uids("c"), [U1, U2])  # c continues b, which continues a's login
        self.stream("d", "q", "sdkLogin", login=U1, seq=(1, 2), ms=(100, 200))
        self.stream("e", "q", None, seq=(3, 4), ms=(300, 400), battle=(U2,))
        self.assertEqual(self.uids("e"), [U1, U2])
        with mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: getattr(m, "battle", ())):
            dirs = [self.root / "e"]
            for uid in (U1, U2):
                self.assertEqual(accounts.split_folders(dirs, uid, None, None), ([], [], dirs))

    def test_login_wins_over_a_battle_of_another_uid(self):
        self.stream("a", "p", "sdkLogin", login=U1, battle=(U2,))
        self.assertEqual(self.uids("a"), [U1])

    def test_opening_without_uid_gets_no_continuation_but_its_battles(self):
        self.stream("a", "p", "sdkLogin", login=U1)
        self.stream("b", "p", "sdkLogin", login=0, seq=(3, 4), ms=(300, 400), battle=(U2,))
        self.seen.clear()
        self.assertEqual(self.uids("b"), [U2])
        self.assertNotIn(("a", "1_p_up.bin"), self.seen)

    def test_gate_only_ignores_continued_and_battles(self):
        self.stream("a", "p", "sdkLogin", login=U1)
        self.stream("b", "p", None, seq=(3, 4), ms=(300, 400), battle=(U2,))
        self.assertEqual(self.uids("b", gate_only=True), [])
        self.assertEqual(self.uids("a", gate_only=True), [U1])

    def test_add_from_a_folder_with_only_other_evidence_writes_nothing(self):
        self.stream("a", "p", "sdkLogin", login=U1)
        self.stream("b", "p", None, seq=(3, 4), ms=(300, 400), battle=(U2,))
        work = self.root / "work"
        (work / "keys").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: getattr(m, "battle", ())):
            code, out, err = run(["add", "acct1", "--from", str(self.root / "b")])
        self.assertEqual(code, 1)
        self.assertIn("b: no login or reconnect of an account in it", err)
        self.assertEqual(list((work / "keys").iterdir()), [])

    def test_all_login_folder_reads_no_sibling(self):
        self.stream("a", "p", "sdkLogin", login=U1)
        self.stream("a", "q", "reconnect", uid=U1)
        self.stream("z", "p", "sdkLogin", login=U2)
        self.seen.clear()
        self.assertEqual(self.uids("a"), [U1, U1])
        self.assertEqual({f for f, _ in self.seen}, {"a"})

    def test_unreadable_sibling_is_skipped(self):
        self.stream("a", "p", "sdkLogin", login=U1)
        self.stream("b", "p", None, seq=(3, 4), ms=(300, 400))
        self.stream("c", "p", "sdkLogin", login=U2, seq=(1, 2), ms=(50, 60))
        real = accounts.segments

        def flaky(d, pool, key):
            if Path(d).name == "c":
                raise OSError("unreadable")
            return real(d, pool, key)
        with mock.patch.object(accounts, "segments", flaky):
            self.assertEqual(self.uids("b"), [U1])

    def test_account_dirs_on_real_folders(self):
        a = self.stream("A", "p", "sdkLogin", login=U1)
        b = self.stream("B", "p", None, seq=(3, 4), ms=(300, 400))
        c = self.stream("C", "q", "sdkLogin", login=U2)
        out = []
        with mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: getattr(m, "battle", ())):
            self.assertEqual(accounts.account_dirs([a, b, c], U1, None, None, out=out.append), [a, b])
            self.assertEqual(out, [])
            self.assertEqual(accounts.account_dirs([b, c], U1, None, None, out=out.append), [b])
            self.assertEqual(accounts.account_dirs([a, b, c], U2, None, None, out=out.append), [c])

    def test_no_evidence_folder_kept_beside_one_account_counted_beside_two(self):
        a = self.stream("A", "p", "sdkLogin", login=U1)
        n = self.stream("N", "r", None, seq=(1, 2), ms=(100, 200))  # no opening, no sibling of its pair
        c = self.stream("C", "q", "sdkLogin", login=U2)
        out = []
        with mock.patch.object(accounts, "_messages", self.fake), \
                mock.patch.object(accounts, "battle_uids", lambda m: getattr(m, "battle", ())):
            self.assertEqual(accounts.account_dirs([a, n], U1, None, None, out=out.append), [a, n])
            self.assertEqual(out, [])
            self.assertEqual(accounts.account_dirs([a, n, c], U1, None, None, out=out.append), [a])
        self.assertEqual(out, ["1 folders with no account evidence left out (the folders read hold more than one account)"])


class Argument(Work):
    def parse(self, argv):
        import argparse
        ap = argparse.ArgumentParser()
        accounts.add_argument(ap)
        return ap.parse_args(argv)

    def test_valid_and_absent(self):
        self.assertEqual(self.parse(["--acct", "acct2"]).acct, "acct2")
        self.assertIsNone(self.parse([]).acct)

    def test_rejected_with_exit_2(self):
        for argv in (["--acct", "a", "--acct", "b"], ["--acct", "acct1", "--acct", "acct1"], ["--acct", ""],
                     ["--acct", "ACCT1"], ["--acct", "12345678"], ["--acct", "newest"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    self.parse(argv)
                self.assertEqual(cm.exception.code, 2)

    def test_area(self):
        self.assertEqual(accounts.area("acct1", "share"), self.work / "share" / "acct1")
        self.assertEqual(accounts.area(None, "share"), self.work / "share")


class Add(Work):
    def add(self, name, uids, folder=None):
        folder = folder or self.work / "captures" / "streams" / "android-x"
        folder.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(accounts, "folder_uids", return_value=uids):
            return run(["add", name, "--from", str(folder)])

    def test_writes_a_private_file_and_prints_no_uid(self):
        code, out, err = self.add("acct1", [U1, U1])
        self.assertEqual(code, 0)
        path = self.keys / "acct1.uid"
        self.assertEqual(path.read_text(), f"{U1}\n")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn(str(U1), out + err)
        self.assertEqual(registry.load(), {"acct1": U1})

    def test_work_prefix_names_the_work_folder(self):
        (self.work / "captures" / "streams" / "android-y").mkdir(parents=True)
        with mock.patch.object(accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(accounts, "folder_uids", return_value=[U1]):
            code, _, _ = run(["add", "acct1", "--from", "WORK/captures/streams/android-y"])
        self.assertEqual(code, 0)

    def test_folder_without_login_or_with_two_uids(self):
        self.assertEqual(self.add("acct1", [])[0], 1)
        self.assertEqual(self.add("acct1", [U1, U2])[0], 1)
        self.assertEqual(registry.load(), {})

    def test_missing_folder_is_a_usage_error(self):
        with mock.patch.object(accounts, "_pool_key", return_value=(None, None)):
            self.assertEqual(run(["add", "acct1", "--from", str(self.work / "nope")])[0], 2)

    def test_name_taken_by_another_uid(self):
        self.register(acct1=U1)
        code, out, err = self.add("acct1", [U2])
        self.assertEqual(code, 1)
        self.assertEqual(registry.load(), {"acct1": U1})
        self.assertNotIn(str(U2), out + err)

    def test_uid_under_another_name(self):
        self.register(acct1=U1)
        code, out, err = self.add("acct2", [U1])
        self.assertEqual(code, 1)
        self.assertIn("acct1", err)
        self.assertEqual(registry.load(), {"acct1": U1})

    def test_same_name_and_uid(self):
        self.register(acct1=U1)
        code, out, _ = self.add("acct1", [U1])
        self.assertEqual((code, "already registered" in out), (0, True))

    def test_short_uid_warns(self):
        code, _, err = self.add("acct1", [1234567])
        self.assertEqual(code, 0)
        self.assertIn("cannot guard", err)
        self.assertNotIn("1234567", err)
        code, _, err = self.add("acct2", [U2])
        self.assertNotIn("cannot guard", err)

    def test_bad_name_is_a_usage_error(self):
        self.assertEqual(run(["add", "Acct1", "--from", "x"])[0], 2)


class SetAndList(Work):
    def setUp(self):
        super().setUp()
        self.register(acct1=U1, acct2=U2)

    def test_set_and_list(self):
        self.assertEqual(run(["set", "acct1", "--serial", "127.0.0.1:16384", "--unlabelled"])[0], 0)
        self.assertEqual(run(["set", "acct2", "--serial", "127.0.0.1:16416"])[0], 0)
        conf = registry.settings()
        self.assertEqual(conf["acct1"], {"serial": "127.0.0.1:16384", "unlabelled": True})
        self.assertEqual(conf["acct2"], {"serial": "127.0.0.1:16416"})
        code, out, _ = run(["list"])
        self.assertEqual(code, 0)
        self.assertIn("registered accounts: 2", out)
        self.assertIn("acct1", out)
        for u in (U1, U2):
            self.assertNotIn(str(u), out)

    def test_set_takes_an_emulators_own_name(self):
        self.assertEqual(run(["set", "acct1", "--serial", "emulator-5554"])[0], 0)
        self.assertEqual(registry.settings(), {"acct1": {"serial": "emulator-5554"}})
        self.assertEqual(run(["set", "acct1", "--serial", "emulator-5555"])[0], 2)
        self.assertEqual(registry.settings(), {"acct1": {"serial": "emulator-5554"}})

    def test_bad_serial_leaves_the_file_alone(self):
        run(["set", "acct1", "--serial", "127.0.0.1:16384"])
        before = (self.keys / "accounts.json").read_bytes()
        self.assertEqual(run(["set", "acct1", "--serial", "nonsense"])[0], 2)
        self.assertEqual((self.keys / "accounts.json").read_bytes(), before)

    def test_unlabelled_on_a_second_account_refused(self):
        run(["set", "acct1", "--unlabelled"])
        self.assertEqual(run(["set", "acct2", "--unlabelled"])[0], 1)

    def test_unknown_account_and_nothing_to_set(self):
        self.assertEqual(run(["set", "acct9", "--serial", "127.0.0.1:1"])[0], 2)
        self.assertEqual(run(["set", "acct1"])[0], 2)


class Check(Work):
    def check(self, per_folder, registered=True):
        if registered:
            self.register(acct1=U1, acct2=U2)
        caps = [self.work / n for n in per_folder if n.startswith("c")]
        sess = [self.work / n for n in per_folder if n.startswith("s")]
        with mock.patch.object(accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(accounts, "_all_folders", return_value=(caps, sess)), \
                mock.patch.object(accounts, "folder_uids", lambda d, p, k: per_folder[d.name]):
            return run(["check"])

    def test_clean(self):
        code, out, _ = self.check({"c1": [U1], "c2": [U2, U2], "s1": [U1], "s2": []})
        self.assertEqual(code, 0)
        self.assertIn("folders with exactly one registered account: 3 of 4 "
                      "(no account evidence 1, mixed 0, unregistered 0)", out)

    def test_mixed_and_unregistered_exit_1(self):
        code, out, _ = self.check({"c1": [U1, U2], "c2": [U3], "s1": [U1]})
        self.assertEqual(code, 1)
        self.assertIn("1 of 3 (no account evidence 0, mixed 1, unregistered 1)", out)
        self.assertIn("mixed: c1", out)
        for u in (U1, U2, U3):
            self.assertNotIn(str(u), out)

    def test_connection_lines_print_zeros_for_folders_that_do_not_exist(self):
        code, out, _ = self.check({"c1": [U1]})
        self.assertEqual(code, 0)
        self.assertIn("connections with evidence: login or reconnect 0, continued 0, own battle only 0", out)
        self.assertIn("connections where two kinds of evidence agree: 0 of 0", out)

    def test_disagreeing_evidence_exits_1_and_prints_no_uid(self):
        row = accounts.Segment(str(self.work / "c1"), "p", "reconnect", U1, (U2,), 1, 2, 1, 2)
        self.register(acct1=U1, acct2=U2)
        with mock.patch.object(accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(accounts, "_all_folders", return_value=([self.work / "c1"], [])), \
                mock.patch.object(accounts, "folder_uids", lambda d, p, k: [U1]), \
                mock.patch.object(accounts, "segments", lambda d, p, k: [row]), \
                mock.patch.object(accounts, "siblings", lambda d, p, k: [row]):
            code, out, _ = run(["check"])
        self.assertEqual(code, 1)
        self.assertIn("login or reconnect 1, continued 0, own battle only 0", out)
        self.assertIn("agree: 0 of 1", out)
        for u in (U1, U2):
            self.assertNotIn(str(u), out)

    def test_battles_held_but_nothing_to_compare_exits_1(self):
        gate = accounts.Segment(str(self.work / "c1"), "p", "reconnect", U1, (), 1, 2, 1, 2)
        battle = accounts.Segment(str(self.work / "c1"), "q", "heartbeat", None, (U1,), None, None, 1, 2)
        self.register(acct1=U1, acct2=U2)
        with mock.patch.object(accounts, "_pool_key", return_value=(None, None)), \
                mock.patch.object(accounts, "_all_folders", return_value=([self.work / "c1"], [])), \
                mock.patch.object(accounts, "folder_uids", lambda d, p, k: [U1]), \
                mock.patch.object(accounts, "segments", lambda d, p, k: [gate, battle]), \
                mock.patch.object(accounts, "siblings", lambda d, p, k: [gate, battle]):
            code, out, _ = run(["check"])
        self.assertEqual(code, 1)
        self.assertIn("no connection could be checked", out)
        self.assertIn("agree: 0 of 0", out)

    def test_bad_registry_exit_1(self):
        (self.keys / "acct1.uid").write_text("not a uid")
        code, _, err = self.check({"c1": [U1]}, registered=False)
        self.assertEqual(code, 1)
        self.assertIn("acct1.uid", err)


class LiveGuard(Work):
    """ENV-2 step 4: one live session per account (lock), and the game client of that account is not running (adb)."""

    SERIAL = "127.0.0.1:16384"

    def setUp(self):
        super().setUp()
        self.register(acct1=U1, acct2=U2)
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "%s"}}' % self.SERIAL)
        self.calls, self.lines = [], []

    def adb(self, *answers):
        """A fake `run`: answers (code, text) in order, or an exception to raise."""
        queue = list(answers)

        def run(argv):
            self.calls.append(argv)
            a = queue.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        return run

    def guard(self, name, run):
        return accounts.live_guard(name, run=run, out=self.lines.append, adb="adb")

    def test_a_stopped_client_proceeds(self):
        with self.guard("acct1", self.adb((0, "connected"), (0, "device"), (1, ""), (0, "812"))):
            pass
        self.assertEqual(self.lines, ["client not running"])
        self.assertEqual([c[-1] for c in self.calls], [self.SERIAL, "get-state", accounts.emu_package(), "system_server"])

    def test_only_harmless_commands_are_ever_issued_and_an_emulator_gets_no_connect(self):
        """LDPlayer's adb helper makes adb root on `connect`, and that can take the device away for a moment."""
        for serial, first in ((self.SERIAL, ["adb", "connect", self.SERIAL]),
                              ("emulator-5554", ["adb", "start-server"])):
            with self.subTest(serial=serial):
                self.calls.clear()
                (self.keys / "accounts.json").write_text('{"acct1": {"serial": "%s"}}' % serial)
                with self.guard("acct1", self.adb((0, ""), (0, "device"), (1, ""), (0, "812"))):
                    pass
                on = ["adb", "-s", serial]
                self.assertEqual(self.calls, [first, [*on, "get-state"],
                                              [*on, "shell", "pidof", accounts.emu_package()],
                                              [*on, "shell", "pidof", "system_server"]])

    def test_a_client_that_only_seems_stopped_is_refused(self):
        """`pidof` that may not see other programs' processes finds nothing: then it does not find Android's own either."""
        for serial in (self.SERIAL, "emulator-5554"):
            (self.keys / "accounts.json").write_text('{"acct1": {"serial": "%s"}}' % serial)
            for answer in ((1, ""), (0, ""), (0, "no number"), (1, "812"), subprocess.TimeoutExpired("adb", 1),
                           OSError("gone")):
                with self.subTest(serial=serial, answer=answer), self.assertRaises(accounts.GuardError):
                    with self.guard("acct1", self.adb((0, ""), (0, "device"), (1, ""), answer)):
                        self.fail("entered")
        self.assertEqual(self.lines, [])

    def test_a_running_client_is_refused_by_account_name(self):
        with self.assertRaises(accounts.GuardError) as cm:
            with self.guard("acct1", self.adb((0, ""), (0, "device"), (0, "4242"))):
                self.fail("entered")
        self.assertIn("acct1", str(cm.exception))
        for secret in (self.SERIAL, "4242", str(U1)):
            self.assertNotIn(secret, str(cm.exception))

    def test_an_unexpected_answer_is_refused(self):
        for answers in (((0, ""), (0, "device"), (2, "oops")), ((0, ""), (0, "device"), (0, "garbage x")),
                        ((0, ""), (0, "device"), subprocess.TimeoutExpired("adb", 1))):
            with self.subTest(answers=answers), self.assertRaises(accounts.GuardError):
                with self.guard("acct1", self.adb(*answers)):
                    self.fail("entered")

    def test_an_unreachable_device_is_not_checked_and_proceeds(self):
        self.machine("darwin")
        for answers in (((0, ""), (1, "error: device offline")), ((0, ""), (0, "offline")),
                        (OSError("no adb"),), (subprocess.TimeoutExpired("adb", 1),),
                        ((0, ""), subprocess.TimeoutExpired("adb", 1))):
            self.lines.clear()
            with self.subTest(answers=answers):
                with self.guard("acct1", self.adb(*answers)):
                    pass
                self.assertEqual(self.lines, ["client not checked"])

    def test_an_open_client_on_an_emulator_named_by_its_own_name_is_refused(self):
        """Also when the wait ran into the time limit and the device answers after all."""
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-5554"}}')
        for wait in ((0, ""), subprocess.TimeoutExpired("adb", 1)):
            with self.subTest(wait=wait), self.assertRaisesRegex(accounts.GuardError, "is running") as cm:
                with self.guard("acct1", self.adb((0, ""), self.GONE, wait, (0, "device"), (0, "4242"))):
                    self.fail("entered")
            self.assertNotIn("emulator-5554", str(cm.exception))
        self.assertEqual(self.calls[-1][:3], ["adb", "-s", "emulator-5554"])

    GONE = (1, "error: device 'emulator-5554' not found")

    def test_an_open_client_is_refused_although_connect_would_take_the_device_away(self):
        """The helper's `connect` runs `adb root`; adbd restarts and adb calls the open emulator `not found`."""
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-5554"}}')
        for cut_off in (True, False):
            away = False

            def run(argv):
                nonlocal away
                if argv[1] == "connect":
                    away = True
                    if cut_off:
                        raise subprocess.TimeoutExpired("adb", 10)
                    return 1, ""
                if argv[1] == "start-server":
                    return 0, ""
                if argv[3] == "wait-for-device":
                    away = False
                    return 0, ""
                return self.GONE if away else (0, "device") if argv[3] == "get-state" else (0, "4242")
            with self.subTest(cut_off=cut_off), self.assertRaisesRegex(accounts.GuardError, "is running"):
                with self.guard("acct1", run):
                    self.fail("entered")

    def test_an_emulator_that_stays_away_for_the_whole_limit_is_closed_and_proceeds(self):
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-5554"}}')
        with self.guard("acct1", self.adb((0, ""), self.GONE, subprocess.TimeoutExpired("adb", 1), self.GONE)):
            pass
        self.assertEqual(self.lines, ["client not checked"])
        self.assertEqual([c[-1] for c in self.calls], ["start-server", "get-state", "wait-for-device", "get-state"])

    def test_not_found_does_not_prove_an_emulator_closed(self):
        """The device was there a moment ago; the wait failed; adb's server only just started, which used up the wait;
        adb looks for no emulator above 5584 by itself."""
        late, started = subprocess.TimeoutExpired("adb", 1), "* daemon not running; starting now at tcp:5037\n"
        busy = subprocess.TimeoutExpired("adb", 1, stderr=started.encode())   # bytes, also with text=True
        for row, port, server, wait, prefix in (
                ("there again", 5554, (0, ""), (0, ""), ""), ("wait failed", 5554, (0, ""), (1, "error"), ""),
                ("get-state started it", 5554, (0, ""), late, started), ("the wait started it", 5554, (0, ""), busy, ""),
                ("no server", 5554, (1, "cannot start"), late, ""), ("server too slow", 5554, late, late, ""),
                ("port", 5586, (0, ""), late, "")):
            (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-%d"}}' % port)
            gone = f"error: device 'emulator-{port}' not found"
            with self.subTest(row), self.assertRaisesRegex(accounts.GuardError, "could not be asked"):
                with self.guard("acct1", self.adb(server, (1, gone), wait, (1, prefix + gone))):
                    self.fail("entered")
        self.assertEqual(self.lines, [])

    def test_an_emulator_that_was_offline_and_then_goes_away_is_refused(self):
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-5554"}}')
        for first in ((0, "offline"), (1, "error: device offline"), (1, "error: device unauthorized.")):
            with self.subTest(first=first), self.assertRaisesRegex(accounts.GuardError, "offline or unauthorized"):
                with self.guard("acct1", self.adb((0, ""), first, subprocess.TimeoutExpired("adb", 1), self.GONE)):
                    self.fail("entered")

    def test_a_host_and_port_that_cannot_be_asked_is_refused_on_linux(self):
        """LDPlayer's helper makes adb root on `connect` there too: `not found` proves nothing."""
        self.machine("linux")
        late, gone = subprocess.TimeoutExpired("adb", 1), (1, f"error: device '{self.SERIAL}' not found")
        for answers in ((late, gone), ((1, ""), gone), ((0, ""), gone), ((0, ""), (0, "offline")), (OSError("no adb"),)):
            with self.subTest(answers=answers), self.assertRaisesRegex(accounts.GuardError, "emulator-N"):
                with self.guard("acct1", self.adb(*answers)):
                    self.fail("entered")
        self.assertEqual(self.lines, [])

    def test_the_time_limit_holds_for_a_script_that_leaves_its_child_behind(self):
        with mock.patch.object(accounts, "ADB_TIMEOUT", 0.2):
            began = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                accounts._run(["sh", "-c", "sleep 3; :"])
        self.assertLess(time.monotonic() - began, 2)

    def test_an_emulator_that_cannot_be_asked_is_refused_and_the_refusal_says_what_to_set(self):
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-5554"}}')
        late = subprocess.TimeoutExpired("adb", 1)
        for answers in (((0, ""), (1, "error: device offline")), ((0, ""), (0, "offline")), ((0, ""), (1, "")),
                        ((0, ""), (1, "error: device 'emulator-5556' not found")), ((0, ""), late), (late, late),
                        (OSError("no adb"),)):
            with self.subTest(answers=answers), self.assertRaisesRegex(accounts.GuardError, "GAMELAB_ADB") as cm:
                with self.guard("acct1", self.adb(*answers)):
                    self.fail("entered")
            self.assertIn("acct1", str(cm.exception))
            self.assertNotIn("emulator-5554", str(cm.exception))
        self.assertEqual(self.lines, [])

    def test_an_emulator_without_an_adb_that_reaches_it_is_refused(self):
        """No adb at all; and on Linux an adb that nobody named: it answers `not found` for LDPlayer, open or not."""
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-5554"}}')
        for platform, found in (("darwin", None), ("linux", None), ("linux", "/usr/bin/adb")):
            with self.subTest(platform=platform, found=found):
                self.machine(platform, found=found)
                run = mock.Mock(return_value=self.GONE)
                with self.assertRaisesRegex(accounts.GuardError, "set GAMELAB_ADB"):
                    with accounts.live_guard("acct1", run=run, out=self.lines.append):
                        self.fail("entered")
                run.assert_not_called()
        self.assertEqual(self.lines, [])

    def test_linuxs_own_adb_in_the_setting_is_refused_for_an_emulator(self):
        """It cannot reach LDPlayer and calls it missing, open or not. A program that cannot be read may be one."""
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.keys / "accounts.json").write_text('{"acct1": {"serial": "emulator-5554"}}')
        late = subprocess.TimeoutExpired("adb", 1)
        for name, head, mode, asked in (("elf", b"\x7fELF\x02", 0o755, False), ("unreadable", b"#!/bin/sh\n", 0o311, False),
                                        ("script", b"#!/bin/sh\n", 0o755, True), ("adb.exe", b"MZ\x90", 0o755, True)):
            program = folder / name
            program.write_bytes(head)
            program.chmod(mode)
            with self.subTest(name):
                self.lines.clear()
                self.machine("linux", str(program))
                if asked:
                    with accounts.live_guard("acct1", run=self.adb((0, ""), self.GONE, late, self.GONE),
                                             out=self.lines.append):
                        pass
                    self.assertEqual(self.lines, ["client not checked"])
                    continue
                run = mock.Mock(side_effect=[late, self.GONE])
                with self.assertRaisesRegex(accounts.GuardError, "set GAMELAB_ADB"):
                    with accounts.live_guard("acct1", run=run, out=self.lines.append):
                        self.fail("entered")
                run.assert_not_called()

    def test_a_failed_adb_call_gives_its_reason(self):
        """adb prints `device ... not found` on stderr; a pidof that finds nothing prints nothing at all."""
        for script, want in (("echo out; echo err >&2; exit 0", (0, "out")), ("echo err >&2; exit 1", (1, "err")),
                             ("echo err >&2; exit 0", (0, "")), ("exit 1", (1, ""))):
            with self.subTest(script=script):
                self.assertEqual(accounts._run(["sh", "-c", script]), want)

    def test_no_serial_means_no_adb_call(self):
        with self.guard("acct2", self.adb()):
            pass
        self.assertEqual((self.calls, self.lines), ([], ["client not checked"]))

    def test_the_adb_is_the_one_of_tools_emu(self):
        from tools import emu
        calls = []
        run = lambda argv: calls.append(argv[0]) or (0, "device")
        with mock.patch.object(emu, "adb_path", return_value="/x/adb"):
            accounts.client_state("127.0.0.1:1", run=run)
        self.assertEqual(set(calls), {"/x/adb"})

    def machine(self, platform, setting=None, found=None):
        """`tools.emu` on a made-up machine: GAMELAB_ADB, and what `adb` on PATH is; no MuMuPlayer."""
        from tools import emu
        which = shutil.which
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("GAMELAB_ADB", None)
        if setting:
            os.environ["GAMELAB_ADB"] = setting
        self.enterContext(mock.patch.object(emu, "MUMU_ADBS", ()))
        self.enterContext(mock.patch.object(emu.sys, "platform", platform))
        self.enterContext(mock.patch.object(shutil, "which", lambda n, *a, **k: found if n == "adb" else which(n, *a, **k)))

    def test_an_adb_that_cannot_be_used_is_refused_while_the_game_may_be_open(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        link = folder / "adb"
        link.symlink_to("/mnt/c/platform-tools/adb.exe")
        (folder / "plain").touch()
        for platform in ("darwin", "linux"):
            for row, setting in (("missing", str(folder / "none")), ("folder", str(folder)), ("tilde", "~/adb"),
                                 ("not executable", str(folder / "plain"))):
                with self.subTest(platform=platform, row=row):
                    self.machine(platform, setting, found="/path/adb")
                    self.refused("GAMELAB_ADB")
        with self.subTest("only an adb.exe, on Linux"):
            self.machine("linux", found=str(link))
            self.refused("GAMELAB_ADB")
        with self.subTest("the same on a Mac, which knows no such rule: it is asked"):
            self.machine("darwin", found=str(link))
            with self.assertRaisesRegex(accounts.GuardError, "is running"):
                with accounts.live_guard("acct1", run=self.adb((0, ""), (0, "device"), (0, "4242")), out=self.lines.append):
                    self.fail("entered")
        self.assertEqual(self.lines, [])

    def refused(self, word):
        run = mock.Mock(return_value=(0, "device"))
        with self.assertRaisesRegex(accounts.GuardError, word) as cm:
            with accounts.live_guard("acct1", run=run, out=self.lines.append):
                self.fail("entered")
        self.assertNotIn(self.SERIAL, str(cm.exception))
        run.assert_not_called()

    def test_no_adb_at_all_is_not_checked_on_a_mac_and_no_serial_needs_none(self):
        for platform in ("darwin", "linux"):
            with self.subTest(platform):
                self.lines.clear()
                self.machine(platform)
                with contextlib.nullcontext() if platform == "darwin" else self.assertRaises(accounts.GuardError):
                    with accounts.live_guard("acct1", out=self.lines.append):
                        pass
                self.machine(platform, "/none/adb")
                with accounts.live_guard("acct2", out=self.lines.append):  # it has no serial
                    pass
                self.assertEqual(self.lines, ["client not checked"] * (2 if platform == "darwin" else 1))

    def test_a_refused_adb_stops_a_route(self):
        for platform, state in (("linux", "unasked"), ("darwin", "unreachable")):   # tools.macro stops at both
            self.machine(platform, "/none/adb")
            self.assertEqual(accounts.client_state(self.SERIAL, run=self.adb()), state)

    def test_no_adb_binary_is_not_checked(self):
        self.machine("darwin")
        with mock.patch.object(accounts, "_adb_binary", return_value=None):
            with accounts.live_guard("acct1", out=self.lines.append):
                pass
        self.assertEqual(self.lines, ["client not checked"])

    def test_a_held_lock_is_refused_and_a_released_one_is_free(self):
        import fcntl
        folder = self.work / "locks"
        folder.mkdir()
        other = open(folder / "live-acct2.lock", "a")
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with self.assertRaises(accounts.GuardError) as cm:
            with self.guard("acct2", self.adb()):
                self.fail("entered")
        self.assertIn("acct2", str(cm.exception))
        with self.guard("acct1", self.adb((0, ""), (0, "device"), (1, ""), (0, "812"))):   # another account's lock is separate
            pass
        other.close()
        with self.guard("acct2", self.adb()):
            pass

    def test_the_lock_is_released_when_the_session_raises(self):
        with self.assertRaises(RuntimeError):
            with self.guard("acct2", self.adb()):
                raise RuntimeError("boom")
        with self.guard("acct2", self.adb()):
            pass

    def test_without_fcntl_it_proceeds_with_a_note(self):
        with mock.patch.dict(sys.modules, {"fcntl": None}):
            with self.guard("acct2", self.adb()):
                pass
        self.assertIn("no fcntl on this platform: the live lock is not taken", self.lines)

    def test_guarded_gives_14_for_a_refusal_and_runs_a_to_run_unguarded(self):
        with mock.patch.object(accounts, "live_guard", side_effect=accounts.GuardError("held")):
            self.assertEqual(accounts.guarded(True, "acct1", lambda: 0), accounts.EXIT_GUARD)
            self.assertEqual(accounts.guarded(False, "acct1", lambda: 7), 7)
        self.assertEqual(accounts.EXIT_GUARD, 14)

    def test_resolve_needs_a_registered_name(self):
        import argparse
        ap = argparse.ArgumentParser()
        self.assertEqual(accounts.resolve(ap, "acct2"), ("acct2", U2))
        for acct in (None, "nobody"):
            with self.subTest(acct=acct), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    accounts.resolve(ap, acct)
                self.assertEqual(cm.exception.code, 2)


class Adopt(Work):
    """ENV-2 step 5: the one-slot result folders move under the account's name."""

    def setUp(self):
        super().setUp()
        self.register(acct1=U1, acct2=U2)
        w = self.work
        for s in ("800101", "800102"):
            (w / "share" / s).mkdir(parents=True)
            (w / "share" / s / "a.png").write_bytes(b"x")
        (w / "share" / "sample.png").write_bytes(b"loose")
        (w / "frontier").mkdir()
        (w / "frontier" / "report.json").write_text("{}")
        (w / "frontier" / "plans").mkdir()
        (w / "frontier" / "acct2").mkdir()           # an account folder: stays
        (w / "modes" / "state" / "fetch-x").mkdir(parents=True)
        for n in ("dura-1.json", "dream-2.json"):
            (w / "modes" / n).write_text("{}")

    def tree(self):
        return sorted(str(p.relative_to(self.work)) for p in self.work.rglob("*") if "keys" not in p.parts)

    def test_unregistered_name_is_a_usage_error(self):
        before = self.tree()
        code, _, err = run(["adopt", "acct9"])
        self.assertEqual(code, 2)
        self.assertIn("acct1, acct2", err)
        self.assertEqual(self.tree(), before)

    def test_dry_run_counts_and_changes_nothing(self):
        before = self.tree()
        code, out, _ = run(["adopt", "acct1", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("would move share 2 stage folders, frontier 2 entries, modes 2 files; conflicts 0", out)
        self.assertEqual(self.tree(), before)

    def test_the_move_and_a_second_run_that_moves_nothing(self):
        code, out, _ = run(["adopt", "acct1"])
        self.assertEqual(code, 0)
        self.assertIn("moved share 2 stage folders, frontier 2 entries, modes 2 files; conflicts 0", out)
        w = self.work
        self.assertTrue((w / "share" / "acct1" / "800101" / "a.png").is_file())
        self.assertTrue((w / "frontier" / "acct1" / "report.json").is_file())
        self.assertTrue((w / "frontier" / "acct1" / "plans").is_dir())
        self.assertTrue((w / "modes" / "acct1" / "dura-1.json").is_file())
        self.assertTrue((w / "frontier" / "acct2").is_dir())                 # another account's folder stays
        self.assertTrue((w / "share" / "sample.png").is_file())              # loose files stay
        self.assertTrue((w / "modes" / "state" / "fetch-x").is_dir())
        after = self.tree()
        code, out, _ = run(["adopt", "acct1"])
        self.assertEqual(code, 0)
        self.assertIn("moved share 0 stage folders, frontier 0 entries, modes 0 files; conflicts 0", out)
        self.assertEqual(self.tree(), after)

    def test_a_destination_that_exists_is_a_conflict_and_is_not_moved(self):
        (self.work / "share" / "acct1" / "800101").mkdir(parents=True)
        (self.work / "modes" / "acct1").mkdir()
        (self.work / "modes" / "acct1" / "dura-1.json").write_text("old")
        code, out, _ = run(["adopt", "acct1"])
        self.assertEqual(code, 1)
        self.assertIn("share 1 stage folders, frontier 2 entries, modes 1 files; conflicts 2", out)
        self.assertTrue((self.work / "share" / "800101" / "a.png").is_file())
        self.assertTrue((self.work / "modes" / "dura-1.json").is_file())
        self.assertEqual((self.work / "modes" / "acct1" / "dura-1.json").read_text(), "old")

    def test_a_live_history_run_refuses_the_move_and_moves_nothing(self):
        import fcntl
        spool = self.work / "history" / "spool"
        spool.mkdir(parents=True)
        held = open(spool / "abc123.lock", "w")
        fcntl.flock(held, fcntl.LOCK_EX)
        self.addCleanup(held.close)
        env = mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(self.work / "history")})
        env.start()
        self.addCleanup(env.stop)
        before = self.tree()
        code, _, err = run(["adopt", "acct1"])
        self.assertEqual(code, 1)
        self.assertIn("hold their lock", err)
        self.assertEqual(self.tree(), before)
        code, out, _ = run(["adopt", "acct1", "--dry-run"])     # counting is harmless
        self.assertEqual(code, 0)
        self.assertIn("would be refused", out)

    def test_a_free_lock_file_does_not_refuse(self):
        spool = self.work / "history" / "spool"
        spool.mkdir(parents=True)
        (spool / "abc123.lock").write_text("")
        env = mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(self.work / "history")})
        env.start()
        self.addCleanup(env.stop)
        self.assertEqual(run(["adopt", "acct1"])[0], 0)


class Audit(unittest.TestCase):
    def test_counts_and_nothing_frozen(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            for sub in ("gamelab", "tools", "scripts"):
                (root / sub).mkdir()
            (root / "tools" / "lineup.py").write_text("x = read_account(a)\nlineup.template(1)\n")
            (root / "tools" / "web.py").write_text(
                "a = lineup.read_account(d)\nb = accounts.read_account(d)\n")
            (root / "tools" / "arena.py").write_text(
                "newest_login(d, p, k)\nnewest_login(d, p, k, uid=5)\nfetch_records.template(r)\n"
                "fetch_records.template(r, uid=5)\n")
            (root / "tools" / "fetch_records.py").write_text("template(r)\ntemplate(r, uid=1)\n")
            (root / "tools" / "accounts.py").write_text("read_account(x)\n")  # this file is not counted
            self.assertEqual(accounts.audit(root), (4, 9, 0))  # step 10: no file is frozen any more

    def test_the_real_tree_parses(self):
        done, total, frozen = accounts.audit()
        self.assertTrue(0 <= frozen <= total - done and done <= total)


def seed_user(uid, **over):
    """A made-up Dn_User with every field `user_numbers` reads."""
    ns = SimpleNamespace
    d = dict(uid=uid, profile=ns(nameCard=ns(name="Zorblatt")), knight=ns(epLv=734, lv=81),
             heroes=[ns(level=612, epLevel=745, quality=17, exclusiveLevel=9, awakenLevel=0, masteryLevel=0,
                        gs=8765439, epGs=0, magicTalentGs=0)],
             stages=[ns(stageLineInfos=[ns(curStageID=7654321, point=8642)])], tower=ns(towers=[ns(level=918)]),
             idolTower=ns(baseInfos=[ns(maxFinishedFloor=57)]), bests=[ns(amount=9876543)], fairies=[ns(level=12)],
             campPet=ns(campPets=[ns(lv=33)]), abyss=ns(curPassedMaxLevel=ns(passedLevel=0)),
             seasonBook=ns(point=2024), localArena=ns(lastWeeklyRankID=3), magicTalentTower=ns(stageID=0, waveID=0),
             currencies=[ns(type=1, amount=54321)], items=[ns(tid=99, amount=61739)])
    return ns(**{**d, **over})


class Reply:
    """A made-up cs.Dn: `kind` and `body` answer WhichOneof, the rest are attributes."""

    def __init__(self, kind, body=None, users=(), **fields):
        self.kind, self.users = kind, users
        if kind == "conn":
            self.conn = SimpleNamespace(WhichOneof=lambda _: body, **fields)
        elif kind == "guild":
            self.guild = SimpleNamespace(queryGuildSummaries=SimpleNamespace(gSummaries=fields["guilds"]))

    def WhichOneof(self, _):
        return self.kind

    def ListFields(self):
        return []  # `reply_numbers` is tested on real messages (ReplyNumbers)


def login_replies(u, server, gid, guild):
    ns = SimpleNamespace
    return [Reply("conn", "sdkLogin", sdkLogin=ns(svrID=server)),
            Reply("conn", "login", users=[u], login=ns(user=u, guildInfo=ns(gid=gid))),
            Reply("guild", guilds=[ns(gid=gid, name=guild), ns(gid=5, name="Another Guild")])]


class Seeds(Work):
    def seeds(self, replies, *argv):
        """Run `seeds` over {folder name: replies}; the output, which never holds a value, the entries and the lines of
        the values file."""
        streams, empty = self.work / "captures" / "streams", SimpleNamespace(ListFields=list)
        for name in replies:
            (streams / name).mkdir(parents=True, exist_ok=True)
            (streams / name / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin").touch()
        def messages(path, *_):
            return iter([*replies[path.parent.name], *([empty] if pushes(_) else [])])

        def pushes(more):  # only reply_numbers asks for them; its one reply more here has no number
            return len(more) > 3
        with mock.patch.object(accounts, "_pool_key", return_value=(None, b"made up")), \
                mock.patch.object(accounts, "_messages", messages), \
                mock.patch.object(lineup, "_find", lambda m, _: iter(m.users)):
            code, out, err = run(["seeds", *argv])
        self.assertEqual((code, err), (0, ""))
        self.files = [self.keys / accounts.SEEDS_FILE, self.keys / accounts.VALUES_FILE]
        for path in self.files:
            if path.exists():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        entries = self.files[0].read_text(encoding="utf-8").splitlines()
        lines = self.files[1].read_text(encoding="utf-8").splitlines() if self.files[1].exists() else None
        for entry in entries:
            self.assertNotIn(entry, out)
        for secret in ("Zorb", "Guild of", "734", "8642", str(U1), "capture-one"):
            self.assertNotIn(secret, out)
        return out, entries, lines

    def check(self):
        spec = importlib.util.spec_from_file_location("check_personal", ROOT / "scripts" / "check_personal.py")
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        return check

    PAIR = "10.0.0.1.5000-203.0.113.5.6000"  # the ends in the name of a stream file without a public address
    LOGIN = "456 612 734 745 918 2024 8642 8643 54321 61739 7654321 8765439 9876543"

    def test_strings_and_numbers_go_to_two_files(self):
        self.register(one=U1)
        out, entries, lines = self.seeds({"capture-one": login_replies(seed_user(U1), 456, 7000001, "Guild of Zorb"),
                                          "short": []})
        self.assertEqual(entries, ["capture-one", "Guild of Zorb", "Zorblatt", str(U1), "7000001", self.PAIR])
        self.assertEqual(lines, [self.LOGIN])
        self.assertIn("logins read: 1 in 1 of 2 folders", out)
        self.assertIn("seeds: 6 entries (folder names 1, names 2, ids 2, server addresses 1, given values 0); 0 too short", out)
        self.assertIn("values: 13 numbers in 1 lines", out)

    def test_the_check_reads_both_files(self):
        self.register(one=U1)
        _, entries, lines = self.seeds({"capture-one": login_replies(seed_user(U1), 456, 7000001, "Guild of Zorb")})
        check = self.check()
        patterns, _ = check.parse_list("\n".join(entries).encode("utf-8"))
        self.assertEqual(len(patterns), len(entries))
        self.assertTrue(all(check.detects_itself(p, patterns) for p in patterns))
        values = check.parse_values(self.files[1].read_bytes())
        self.assertEqual((len(values.logins), len(values.every)), (1, 13))
        self.assertEqual(list(check.scan_values("floor 918, level 734", values)), [(1, check.SEVERAL)])

    def test_logins_with_the_same_values_are_one_line(self):
        self.register(one=U1, two=U2)
        out, entries, lines = self.seeds(
            {"capture-one": login_replies(seed_user(U1), 456, 7000001, "Guild of Zorb"),
             "capture-two": login_replies(seed_user(U2), 456, 7000001, "Guild of Zorb")})
        self.assertEqual(len(entries), len(set(entries)))
        self.assertEqual(lines, [self.LOGIN])
        self.assertIn("logins read: 2 in 2 of 2 folders", out)

    def test_two_different_logins_are_two_lines(self):
        self.register(one=U1, two=U2)
        other = seed_user(U2, seasonBook=SimpleNamespace(point=2027))
        _, _, lines = self.seeds({"capture-one": login_replies(seed_user(U1), 456, 7000001, "Guild of Zorb"),
                                  "capture-two": login_replies(other, 457, 7000001, "Guild of Zorb")})
        self.assertEqual(sorted(lines), sorted([self.LOGIN, self.LOGIN.replace("456", "457").replace("2024", "2027")]))

    def test_another_player_and_an_account_without_a_capture(self):
        self.register(one=U1, two=U2)
        other = seed_user(U3, profile=SimpleNamespace(nameCard=SimpleNamespace(name="Stranger")))
        given = self.work / "more.txt"  # a run with no login and no given number writes nothing
        given.write_text("888\n", encoding="utf-8")
        out, entries, lines = self.seeds({"capture-one": login_replies(other, 456, 7000001, "Guild of Zorb")},
                                         "--also", str(given))
        self.assertEqual((entries, lines), (["capture-one", self.PAIR], ["888"]))
        self.assertIn("logins read: 0 in 0 of 1 folders", out)

    def test_given_values_and_a_rewrite(self):
        self.register(one=U1)
        given = self.work / "more.txt"
        given.write_text("1234.5\n\n888\n12\n66,666\n7:05\n07:05:09\nab\nZorb town\n", encoding="utf-8")
        for name in (accounts.SEEDS_FILE, accounts.VALUES_FILE):
            self.keys.joinpath(name).write_text("old\n", encoding="utf-8")
        out, entries, lines = self.seeds({"capture-one": []}, "--also", str(given))
        self.assertEqual((entries, lines), (["capture-one", self.PAIR, "1234.5", "Zorb town"], ["888 66666"]))
        self.assertIn("given values 2); 3 too short or a bare time, skipped", out)

    def test_the_server_addresses_of_stream_names_are_refused_by_the_check(self):
        self.register(one=U1)
        a, b, c = "9.9." "9.10", "9.8." "7.60", "9.8." "7.61"  # in two pieces: a public address is a hit in this file
        v6 = "26" "20:0:0:1::1b"
        padded = ".".join(part.zfill(3) for part in b.split("."))
        folder = self.work / "captures" / "streams" / "capture-one"
        folder.mkdir(parents=True)
        for name in (f"001_10.0.2.15.40000-{a}.443_up.bin", f"001_10.0.2.15.40000-{a}.443_dn.bin",
                     f"010.000.002.015.40001-{padded}.10000", f"{padded}.10000-010.000.002.015.40001",
                     "002_10.0.2.15.40002-203.0.113.5.443_up.bin", "003_10.0.2.15.40003-8.8." "8.8.53_up.bin",
                     "004_0db8001b.40004-10.0.0.1.80_up.bin", f"005_10.0.2.15.40005-{v6}.443_up.bin",
                     "006_00000001.40006-10.0.0.1.80_up.bin", f"notes-{c}.80.txt"):
            (folder / name).touch()
        out, entries, _ = self.seeds({"capture-one": login_replies(seed_user(U1), 456, 7000001, "Guild of Zorb")})
        want = {a, "009.009." "009.010", b, padded}
        self.assertEqual({e for e in entries if e.count(".") == 3}, want)
        pairs = {"10.0.2.15.40002-203.0.113.5.443", "10.0.0.1.5000-203.0.113.5.6000"}
        self.assertEqual({e for e in entries if "-" in e and e.count(".") == 8}, pairs)
        self.assertIn("server addresses 10, given values 0)", out)
        check = self.check()
        patterns, _ = check.parse_list("\n".join(entries).encode("utf-8"))
        for address in want:
            for text in (address, f"000_10.0.2.15.1-{address}.443_up.bin", f'port("{address}", 443)'):
                self.assertTrue(check.scan_text(text, patterns), text)
        self.assertTrue(check.scan_text("7_10.0.2.15.40002-203.0.113.5.443_dn.bin", patterns))
        self.assertFalse(check.scan_text("000_10.0.2.15.1-203.0.113.5.443_up.bin, port 40002", patterns))
        long = "26" "20:0000:0000:0001:0000:0000:0000:001b"
        self.assertLessEqual({"0db8001b", "db8:1b", v6, long}, set(entries))
        for text in ("7_10.0.0.1.1-0db8001b.443_dn.bin", "2001:db8::db8:1b", f"[{v6}]:443", long):
            self.assertTrue(check.scan_text(text, patterns), text)

    def seeds_refused(self, name=None):
        """What `seeds` prints when it stops at the stream names; nothing may be written."""
        self.register(one=U1)
        folder = self.work / "captures" / "streams" / "capture-one"
        folder.mkdir(parents=True)
        if name:
            (folder / name).touch()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(accounts.main(["seeds"]), 1)
        self.assertFalse((self.work / "keys" / "account-seeds.txt").exists())
        return err.getvalue()

    def test_a_stream_name_with_an_end_that_cannot_be_read_stops_the_seeds(self):
        out = self.seeds_refused("004_10.0.2.15.40004-999.1.1.1.80_up.bin")
        self.assertEqual(out, "stream names whose addresses could not be read: 1. Nothing written\n")

    def test_a_folder_that_cannot_be_read_stops_the_seeds(self):
        real = os.scandir

        def scandir(path):
            if str(path).endswith("capture-one"):
                raise PermissionError(13, "no", str(path))
            return real(path)
        with mock.patch.object(accounts.os, "scandir", scandir):
            out = self.seeds_refused()
        self.assertEqual(out, "a folder of the work folder cannot be read (PermissionError): nothing written\n")

    def test_a_later_run_keeps_the_given_values(self):
        self.register(one=U1)
        given = self.work / "more.txt"
        given.write_text("888\n66,666\nZorb town\n", encoding="utf-8")
        first = self.seeds({"capture-one": []}, "--also", str(given))
        kept = self.keys / accounts.GIVEN_FILE
        self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        given.unlink()
        self.assertEqual(self.seeds({"capture-one": []}), first)
        given.write_text("777\n888\n", encoding="utf-8")
        _, entries, lines = self.seeds({"capture-one": []}, "--also", str(given))  # more of them, and none is lost
        self.assertEqual((entries, lines), (["capture-one", self.PAIR, "Zorb town"], ["777 888 66666"]))
        kept.write_text("888\n", encoding="utf-8")  # one is dropped by hand
        self.assertEqual(self.seeds({"capture-one": []}, "--shrink")[1:], (["capture-one", self.PAIR], ["888"]))

    def test_no_entry_is_an_expression(self):
        for value, entry in ((U1, f"word:{U1}"), ("Zorb", "Zorb"), ("20261201", "word:20261201"), ("ab", None),
                             ("12:30", None), ("12:30:45.5", None), ("2026-12-01 12:30", "2026-12-01 12:30")):
            self.assertEqual(accounts.seed_entry(value), entry)

    def test_values_elsewhere_and_never_in_the_repository(self):
        self.register(one=U1)
        there = self.work / "values.txt"
        replies = {"capture-one": login_replies(seed_user(U1), 456, 7000001, "Guild of Zorb")}
        _, _, lines = self.seeds(replies, "--values", str(there))
        self.assertIsNone(lines)
        self.assertEqual(there.read_text(encoding="utf-8").splitlines(), [self.LOGIN])
        with self.assertRaises(accounts.paths.InsideRepoError):
            run(["seeds", "--values", str(ROOT / "docs" / "values.txt")])
        self.assertFalse((ROOT / "docs" / "values.txt").exists())

    def test_no_registered_account(self):
        self.assertEqual(run(["seeds"])[0], 2)
        self.assertFalse((self.keys / accounts.SEEDS_FILE).exists())
        self.assertFalse((self.keys / accounts.VALUES_FILE).exists())


def reply_pool():
    """A made-up cs.Dn: `a` (Body) with integers of every kind, a repeated one, a decimal, a text, an enum, a message
    and three maps."""
    F = descriptor_pb2.FieldDescriptorProto
    file = descriptor_pb2.FileDescriptorProto(name="cs.proto", package="cs", syntax="proto3")
    file.enum_type.add(name="E").value.add(name="ZERO", number=0)
    body = descriptor_pb2.DescriptorProto(name="Body")
    for number, (name, kind) in enumerate((("i", F.TYPE_INT64), ("u", F.TYPE_UINT64), ("s", F.TYPE_SINT32),
                                           ("f", F.TYPE_FIXED32), ("d", F.TYPE_DOUBLE), ("t", F.TYPE_STRING)), 1):
        body.field.add(name=name, number=number, type=kind, label=F.LABEL_OPTIONAL)
    body.field.add(name="r", number=10, type=F.TYPE_INT32, label=F.LABEL_REPEATED)
    body.field.add(name="e", number=11, type=F.TYPE_ENUM, type_name=".cs.E", label=F.LABEL_OPTIONAL)
    body.field.add(name="sub", number=12, type=F.TYPE_MESSAGE, type_name=".cs.Body", label=F.LABEL_REPEATED)
    for number, (name, key, value) in enumerate((("ints", F.TYPE_INT32, F.TYPE_INT64),
                                                 ("texts", F.TYPE_STRING, F.TYPE_UINT32),
                                                 ("subs", F.TYPE_UINT32, F.TYPE_MESSAGE)), 20):
        entry = body.nested_type.add(name=name.capitalize() + "Entry")
        entry.options.map_entry = True
        entry.field.add(name="key", number=1, type=key, label=F.LABEL_OPTIONAL)
        entry.field.add(name="value", number=2, type=value, label=F.LABEL_OPTIONAL,
                        type_name=".cs.Body" if value == F.TYPE_MESSAGE else None)
        body.field.add(name=name, number=number, type=F.TYPE_MESSAGE, type_name=f".cs.Body.{entry.name}",
                       label=F.LABEL_REPEATED)
    file.message_type.add().CopyFrom(body)
    file.message_type.add(name="Dn").field.add(name="a", number=1, type=F.TYPE_MESSAGE, type_name=".cs.Body",
                                               label=F.LABEL_OPTIONAL)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(file)
    return pool


class ReplyNumbers(Work):
    """`reply_numbers` and the file `seeds` writes from it: every number here is made up."""

    def setUp(self):
        super().setUp()
        self.pool = reply_pool()
        self.Dn = message_factory.GetMessageClass(self.pool.FindMessageTypeByName("cs.Dn"))

    def folder(self, name, *frames, file="1_10.0.0.1.5000-203.0.113.5.6000_dn.bin"):
        """A capture folder whose stream file holds `frames`: messages, or (flag, bytes)."""
        d = self.work / "captures" / "streams" / name
        d.mkdir(parents=True, exist_ok=True)
        bodies = [bytes([f[0]]) + f[1] if isinstance(f, tuple) else b"\x04" + f.SerializeToString() for f in frames]
        (d / file).write_bytes(b"".join(len(b).to_bytes(4, "big") + b for b in bodies))
        return d

    def dn(self, **fields):
        return self.Dn(a=fields)

    def read(self, *folders):
        return accounts.reply_numbers(folders, self.pool, None)

    def test_every_integer_decimal_and_text_field(self):
        m = self.dn(i=98765, u=98766, s=98767, f=98768, d=98769.0, t="98770", r=[98771, 98772, 98771],
                    sub=[{"i": 98773}, {"sub": [{"r": [98774]}]}])
        numbers, replies, seen = self.read(self.folder("one", m))
        self.assertEqual(numbers, set(range(98765, 98775)))
        self.assertEqual(replies, 1)
        self.assertEqual(seen, {"a.i", "a.u", "a.s", "a.f", "a.d", "a.t", "a.r", "a.sub.i", "a.sub.sub.r"})

    def test_a_decimal_counts_with_its_whole_part(self):
        for given, want in ((98765.9, {98765}), (-98765.0, set()), (float("inf"), set()), (float("nan"), set()),
                            (0.98765, set()), (1e15 + 1, {10 ** 15 + 1})):
            self.assertEqual(self.read(self.folder("one", self.dn(d=given)))[0], want, given)

    def test_a_text_counts_with_the_numbers_the_check_would_read(self):
        for given, want in (("98765-98766", {98765, 98766}), ("https://example.com/98765.png?v=98766", {98765, 98766}),
                            ("1_234_567", {1234567}), ("ab98765cd", set()), ("9.87654", set()), ("9876 98700", set()),
                            ("", set())):
            self.assertEqual(self.read(self.folder("one", self.dn(t=given)))[0], want, given)

    def test_a_map_gives_its_keys_and_its_values(self):
        m = self.dn(ints={98765: 98766}, texts={"98767": 98768})
        m.a.subs[98769].i = 98770
        numbers, _, seen = self.read(self.folder("one", m))
        self.assertEqual(numbers, set(range(98765, 98771)))
        self.assertEqual(seen, {"a.ints.key", "a.ints.value", "a.texts.key", "a.texts.value", "a.subs.key", "a.subs.value.i"})

    def test_negative_zero_short_and_round_numbers(self):
        m = self.dn(i=-98765, s=-98766, r=[0, 9876, 98700, 50000, 987600], ints={0: 0, -98767: 98768})
        self.assertEqual(self.read(self.folder("one", m))[0], {987600, 98768})

    def test_a_64_bit_value(self):
        big = [2 ** 63, 2 ** 63 + 5, 2 ** 64 - 1]
        self.assertEqual(self.read(self.folder("one", *(self.dn(u=n) for n in big)))[0], set(big))

    def test_a_reply_that_does_not_decode_is_skipped_and_a_push_is_read(self):
        d = self.folder("one", self.dn(i=98765), (4, b"\xff\xff"), (5, b"no zlib"), self.dn(i=98766),
                        (6, self.dn(i=98767).SerializeToString()))
        (d / "2_10.0.0.1.5001-203.0.113.5.6000_dn.bin").write_bytes(b"\xff" * 9)  # no frames of the game
        (d / "3_10.0.0.1.5002-203.0.113.5.6000_up.bin").write_bytes((d / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin").read_bytes())
        numbers, replies, _ = self.read(d)
        self.assertEqual((numbers, replies), ({98765, 98766, 98767}, 3))
        self.assertEqual(len(list(accounts._messages(d / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin", self.pool, None, "cs.Dn"))), 2)

    def test_a_folder_with_two_accounts_is_read_once(self):
        d = self.folder("one", self.dn(i=98765))
        self.folder("one", self.dn(i=98766), file="2_10.0.0.1.5001-203.0.113.5.6000_dn.bin")
        self.assertEqual(self.read(d, d, d / ".." / "one")[:2], ({98765, 98766}, 2))

    def test_a_ledger_path_hides_a_number_only_there(self):
        d = self.folder("one", self.dn(i=98765, u=98766, r=[98766]))
        with mock.patch.object(accounts, "SAME_FOR_ALL", {"a.i": "made up", "a.u": "made up"}):
            numbers, _, seen = self.read(d)
        self.assertEqual(numbers, {98766})
        self.assertEqual(seen, {"a.i", "a.u", "a.r"})

    def seeds(self, *argv, code=0, key=b"made up", logins=({734, 612},)):
        with mock.patch.object(accounts, "_pool_key", return_value=(self.pool, key)), \
                mock.patch.object(accounts, "read_values", return_value=({}, set(), set(), list(logins))):
            got, out, err = run(["seeds", *argv])
        self.assertEqual(got, code, err)
        return out if not code else (out, err)

    def test_the_file_is_private_sorted_and_replaced_whole(self):
        self.register(one=U1)
        there = self.keys / accounts.REPLY_FILE
        there.write_text("11111\n22222\n", encoding="utf-8")
        there.chmod(0o644)
        self.folder("one", self.dn(i=987654, u=98765))
        out = self.seeds()
        self.assertEqual(there.read_text(encoding="utf-8"), "98765\n987654\n")
        self.assertEqual(stat.S_IMODE(there.stat().st_mode), 0o600)
        self.assertIn(f"reply values: 2 numbers of 1 replies, {len(accounts.SAME_FOR_ALL)} paths in the ledger\n", out)
        self.assertNotIn("98765", out)
        self.folder("one", self.dn(i=98766))
        with mock.patch.object(accounts.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            accounts.write_private(there, ["98766"])
        self.assertEqual(there.read_text(encoding="utf-8"), "98765\n987654\n")  # a failed write leaves the old one
        self.seeds("--shrink")
        self.assertEqual(there.read_text(encoding="utf-8"), "98766\n")

    def test_a_run_that_read_too_little_leaves_the_good_files(self):
        self.register(one=U1)
        d = self.folder("one", *(self.dn(i=n) for n in range(98761, 98771)))
        self.seeds()
        files = [self.keys / n for n in (accounts.SEEDS_FILE, accounts.VALUES_FILE, accounts.REPLY_FILE)]
        good = [(f.read_bytes(), f.stat().st_mtime_ns) for f in files]

        def refused(why, code=1, *argv, **kw):
            _, err = self.seeds(*argv, code=code, **kw)
            self.assertIn(why, err)
            self.assertIn("nothing written", err)
            self.assertEqual([(f.read_bytes(), f.stat().st_mtime_ns) for f in files], good)
        refused("no request key", 2, key=None)
        refused("no request key", 2, "--shrink", key=None)
        self.folder("one", (4, b"\xff\xff"))
        refused("0 replies in 1 folders")
        refused("0 replies in 1 folders", 1, "--shrink")  # an empty file would be refused by the check anyway
        self.folder("one", *(self.dn(i=n) for n in range(98761, 98769)))
        refused("reply-values.txt would go from 10 numbers to 8")
        self.folder("one", *(self.dn(i=n) for n in range(98761, 98770)))
        refused("account-values.txt would go from 2 numbers to 1", logins=[{734}])
        for argv in ((), ("--shrink",)):  # a file without a login would be refused by the check
            for logins in ((), [set()], [{7}]):
                refused("no login", 1, *argv, logins=logins)
        self.seeds()  # 9 of 10 is enough
        self.assertEqual(len(files[2].read_text(encoding="utf-8").split()), 9)
        self.folder("one", self.dn(i=98761))
        self.seeds("--shrink", logins=[{734}])
        self.assertEqual([f.read_text(encoding="utf-8") for f in files[1:]], ["734\n", "98761\n"])
        self.assertTrue(d.is_dir())

    def test_what_was_skipped_and_what_was_not_read_is_counted(self):
        self.register(one=U1)
        d = self.folder("one", self.dn(i=98765), (4, b"\xff\xff"), (5, b"no zlib"))
        (d / "2_10.0.0.1.5001-203.0.113.5.6000_dn.bin").write_bytes(b"\xff" * 9)
        out = self.seeds()
        self.assertIn("\nframes skipped: 2, and 1 files without frames\n", "\n" + out)
        self.assertIn("\nstream folders not read: 0; 0 of the offline server\n", out)
        for name in ("newkind/x", "newkind/y/z", "arena/other/w", "srv/v"):
            (self.work / name).mkdir(parents=True)
            (self.work / name / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin").touch()
        (self.work / "srv" / "v" / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin").rename(self.work / "srv" / "v" / "1_10.0.0.1.5000-127.0.0.1.6000_dn.bin")
        self.assertIn("\nstream folders not read: 3 (arena 1, newkind 2); 1 of the offline server\n", self.seeds())

    def test_the_ledger_names_no_field_of_what_an_account_has(self):
        self.assertEqual({path.rpartition(".")[2] for path in accounts.SAME_FOR_ALL}, {"btSvrVersion"})

    def test_the_arenas_and_the_routes_sessions_are_read_too(self):
        self.register(one=U1)
        stream = (self.folder("one", self.dn(i=98765)) / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin").read_bytes()
        for n, name in enumerate(("arena/sessions/a", "macros/shots/b/streams/c", "snapshot/streams/d"), 98766):
            there = self.work / name
            there.mkdir(parents=True)
            (there / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin").write_bytes((self.folder("two", self.dn(i=n)) / "1_10.0.0.1.5000-203.0.113.5.6000_dn.bin").read_bytes())
        offline = self.work / "arena" / "sessions" / "offline"
        offline.mkdir()
        (offline / "1_10.0.0.1.5000-127.0.0.1.6000_dn.bin").write_bytes(stream)
        self.folder("two", self.dn(i=98765))
        self.assertEqual([d.name for d in accounts.other_sessions()], ["a", "c", "d"])
        self.seeds()
        self.assertEqual((self.keys / accounts.REPLY_FILE).read_text(encoding="utf-8"), "98765\n98766\n98767\n98768\n")

    def test_the_files_carry_the_time_the_reading_began(self):
        self.register(one=U1)
        real, came = accounts.reply_numbers, []

        def read(*args):
            came.append(self.folder("late", self.dn(i=98766)))  # a capture that starts after the folders were listed
            return real(*args)
        self.folder("one", self.dn(i=98765))
        with mock.patch.object(accounts, "reply_numbers", read):
            self.seeds()
        for name in (accounts.SEEDS_FILE, accounts.VALUES_FILE, accounts.REPLY_FILE):
            self.assertLess((self.keys / name).stat().st_mtime, came[0].stat().st_mtime, name)

    def test_a_wall_clock_ahead_of_the_file_systems_does_not_date_the_files(self):
        self.register(one=U1)
        real, clock, came = accounts.reply_numbers, time.time, []

        def read(*args):
            came.append(self.folder("late", self.dn(i=98766)))
            return real(*args)
        self.folder("one", self.dn(i=98765))
        with mock.patch.object(accounts, "reply_numbers", read), \
                mock.patch.object(accounts.time, "time", lambda: clock() + 1):
            self.seeds()
        for name in (accounts.SEEDS_FILE, accounts.VALUES_FILE, accounts.REPLY_FILE):
            self.assertLess((self.keys / name).stat().st_mtime, came[0].stat().st_mtime, name)

    def stamps(self):
        """The times (ns) of the three files."""
        return [(self.keys / n).stat().st_mtime_ns for n in (accounts.SEEDS_FILE, accounts.VALUES_FILE, accounts.REPLY_FILE)]

    def stale(self):
        """What the check says of the files `seeds` wrote."""
        return accounts._checker().out_of_date(self.keys / accounts.VALUES_FILE, self.keys / accounts.REPLY_FILE)

    def test_a_session_folder_dated_just_ahead_is_waited_for(self):
        self.register(one=U1)
        d = self.folder("one", self.dn(i=98765))
        check = accounts._checker()  # loaded before the folder is dated: loading it can take the 5 ms
        with mock.patch.object(accounts, "_checker", return_value=check):
            ahead = time.time_ns() + 5_000_000
            os.utime(d, ns=(ahead, ahead))
            self.assertGreater(accounts.reading_began(), ahead)
            ahead = time.time_ns() + 5_000_000
            os.utime(d, ns=(ahead, ahead))
            self.seeds()
        self.assertFalse(self.stale())

    def test_a_session_folder_dated_a_day_ahead_does_not_hold_the_command(self):
        self.register(one=U1)
        d = self.folder("one", self.dn(i=98765))
        ahead = time.time_ns() + 86400 * 10 ** 9
        os.utime(d, ns=(ahead, ahead))
        began = time.monotonic()
        accounts.reading_began()
        took = time.monotonic() - began
        self.assertGreaterEqual(took, accounts.STAMP_WAIT)
        self.assertLess(took, accounts.STAMP_WAIT + 2)
        self.seeds()
        self.assertTrue(self.stale())  # as before: such a folder is newer than any file

    def test_a_folder_made_in_the_same_tick_is_newer_for_the_check(self):
        self.register(one=U1)
        d = self.folder("one", self.dn(i=98765))
        self.seeds()
        self.assertFalse(self.stale())
        for step in range(200):  # the floats the check compares are coarser than a nanosecond
            tick = self.stamps()[0] + accounts.STAMP_UNDER + step * 37
            for name in (accounts.VALUES_FILE, accounts.REPLY_FILE):
                os.utime(self.keys / name, ns=(tick - accounts.STAMP_UNDER,) * 2)
            os.utime(d, ns=(tick, tick))
            self.assertTrue(self.stale(), step)

    def test_the_time_without_a_session_folder_and_the_same_on_all_three(self):
        self.assertIsNone(accounts._checker().newest_session())
        before = time.time_ns()
        self.assertLess(abs(accounts.reading_began() - before), 10 ** 9)
        self.register(one=U1)
        self.folder("one", self.dn(i=98765))
        self.seeds()
        self.assertEqual(len(set(self.stamps())), 1)
        self.assertEqual(list(self.keys.glob("*.part")), [])

    def test_without_the_keys_folder_nothing_is_made(self):
        self.keys.rmdir()
        code, _, err = run(["seeds"])
        self.assertEqual(code, 2)
        self.assertIn("no registered account", err)
        self.assertFalse(self.keys.exists())

    def test_two_runs_at_the_same_moment_have_their_own_probe(self):
        made, touch = [], Path.touch

        def seen(path, *args, **kw):
            made.append(path)
            return touch(path, *args, **kw)
        with mock.patch.object(Path, "touch", seen):
            for pid in (101, 102):
                with mock.patch.object(accounts.os, "getpid", return_value=pid):
                    accounts.reading_began()
        self.assertEqual([p.parent for p in made], [self.keys] * 2)
        self.assertEqual(len(set(made)), 2)
        self.assertEqual(list(self.keys.iterdir()), [])

    def test_no_registered_account_writes_nothing(self):
        self.folder("one", self.dn(i=98765))
        self.assertEqual(run(["seeds"])[0], 2)
        self.assertFalse((self.keys / accounts.REPLY_FILE).exists())

    def test_the_rule_is_the_one_of_the_check(self):
        spec = importlib.util.spec_from_file_location("check_personal", ROOT / "scripts" / "check_personal.py")
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        for n in (0, 9, 9876, 10000, 98700, 98760, 98765, 12340000, 12300000, 2 ** 63):
            self.assertEqual(accounts.is_long(n), check.long_number(str(n)), n)


class RealData(unittest.TestCase):
    def test_every_ledger_path_is_in_a_reply_and_has_a_reason(self):
        self.assertTrue(all(reason.strip() for reason in accounts.SAME_FOR_ALL.values()))
        from gamelab import paths
        if not (paths.work_dir("captures") / "streams").is_dir():
            self.skipTest("no captures folder")
        try:
            pool, key = accounts._pool_key()
        except Exception:
            self.skipTest("no schemas or request key")
        if key is None:
            self.skipTest("no request key")
        caps, sessions = accounts._all_folders()
        _, replies, seen = accounts.reply_numbers(caps + sessions + accounts.other_sessions(), pool, key)
        if not replies:
            self.skipTest("no reply")
        self.assertEqual(sorted(set(accounts.SAME_FOR_ALL) - seen), [])

    def test_no_folder_holds_two_accounts(self):
        from gamelab import paths
        streams = paths.work_dir("captures") / "streams"
        if not streams.is_dir():
            self.skipTest("no captures folder")
        try:
            pool, key = accounts._pool_key()
        except Exception:
            self.skipTest("no schemas or request key")
        if key is None:
            self.skipTest("no request key")
        folders = sorted(p for p in streams.iterdir() if p.is_dir())
        mixed = [p.name for p in folders if len(set(accounts.folder_uids(p, pool, key))) > 1]
        self.assertEqual(mixed, [], f"{len(mixed)} of {len(folders)} capture folders hold two accounts")

    def test_two_kinds_of_evidence_agree_on_every_connection(self):
        from gamelab import paths
        streams = paths.work_dir("captures") / "streams"
        if not streams.is_dir():
            self.skipTest("no captures folder")
        try:
            pool, key = accounts._pool_key()
        except Exception:
            self.skipTest("no schemas or request key")
        if key is None:
            self.skipTest("no request key")
        both = agree = 0
        for d in sorted(p for p in streams.iterdir() if p.is_dir()):
            segs = accounts.siblings(d, pool, key)
            for seg in accounts.segments(d, pool, key):
                uid = seg.gate or (None if seg.kind in accounts.OPENING else accounts.continued_uid(seg, segs))
                if seg.battles and uid:
                    both += 1
                    agree += seg.battles == (uid,)
        self.assertGreater(both, 0, "the captures hold no connection with both kinds of evidence")
        self.assertEqual(agree, both, f"two kinds of evidence agree on {agree} of {both} connections")


if __name__ == "__main__":
    unittest.main()


class AuditUid(unittest.TestCase):
    """Review fix 4: a `newest_login` whose uid can be None is not resolved."""

    def count(self, body):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            for sub in ("gamelab", "tools", "scripts"):
                (root / sub).mkdir()
            (root / "tools" / "arena.py").write_text(body)
            return accounts.audit(root)[:2]

    def test_none_and_an_unguarded_name_are_unresolved(self):
        self.assertEqual(self.count("newest_login(d, p, k, uid=None)\n"), (0, 1))
        self.assertEqual(self.count("def f(uid):\n    newest_login(d, p, k, uid=uid)\n"), (0, 1))

    def test_a_guarded_name_or_a_value_is_resolved(self):
        self.assertEqual(self.count("def f(uid):\n    if uid is None:\n        return 1\n    newest_login(d, p, k, uid=uid)\n"),
                         (1, 1))
        self.assertEqual(self.count("newest_login(d, p, k, uid=5)\n"), (1, 1))


class AccountDirs(unittest.TestCase):
    """Review fix 5: the one rule for folders with no evidence, shared by tools.modes and tools.arena."""

    def run_dirs(self, evidence, uid, dirs=None):
        from unittest import mock
        out = []
        with mock.patch.object(accounts, "folder_uids", side_effect=lambda d, p, k: evidence[d]):
            got = accounts.account_dirs(dirs or list(evidence), uid, None, b"", out=out.append)
        return got, out

    def test_no_evidence_is_kept_only_beside_one_account(self):
        self.assertEqual(self.run_dirs({"a": [1], "c": []}, 1)[0], ["a", "c"])
        self.assertEqual(self.run_dirs({"a": [1], "b": [2], "c": []}, 1)[0], ["a"])

    def test_the_message_names_exactly_one_other_account(self):
        got, out = self.run_dirs({"b": [2], "c": []}, 1)
        self.assertEqual(got, [])
        self.assertEqual(out, ["1 folders with no account evidence left out (the folders read hold only another account)"])
        got, out = self.run_dirs({"a": [1], "b": [2], "c": []}, 1)
        self.assertIn("more than one account", out[0])

    def test_arena_and_modes_use_it(self):
        from unittest import mock
        from tools import arena, modes
        with mock.patch.object(accounts, "account_dirs", return_value=["z"]) as shared:
            self.assertEqual(modes.account_dirs(["a"], None, b"", 1), ["z"])
            shared.assert_called_once()
