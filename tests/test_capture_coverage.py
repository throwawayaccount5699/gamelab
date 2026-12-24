"""tools.capture_coverage (PROTO-8 step 3) on a temporary folder and a hand-made schema: a small cs.Up/cs.Dn,
push.Push and the four aoi unions. Frames are written by Framing.encode, bodies by codec. No game schema or
capture. Each case names what it pins."""
import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock
import zlib
from pathlib import Path

from google.protobuf import descriptor_pb2, descriptor_pool

from gamelab.framing import Framing
from gamelab.server import codec
from gamelab.wire import f_bytes, f_varint
from tools import capture_coverage as cc
from tools import catalog_doc

F = descriptor_pb2.FieldDescriptorProto
KEY = b"0123456789abcdef"
FR = Framing("len:u32be")
GATE_UP = "000_10.0.2.15.50010-203.0.113.5.50100_up.bin"
GATE_DN = GATE_UP.replace("_up", "_dn")
OWN_UP = "001_10.0.2.15.50002-10.0.2.2.5555_up.bin"


def _file(fd, name, package, *deps):
    f = fd.file.add(name=name, package=package, syntax="proto3")
    f.dependency.extend(deps)
    return f


def _msg(f, name, fields=(), oneof=None):
    """fields: (name, number, type, type_name or None); oneof: name of a oneof holding all `fields`."""
    m = f.message_type.add(name=name)
    if oneof:
        m.oneof_decl.add(name=oneof)
    for n, num, typ, tn in fields:
        fd = m.field.add(name=n, number=num, type=typ, label=F.LABEL_OPTIONAL)
        if tn:
            fd.type_name = tn
        if oneof:
            fd.oneof_index = 0
    return m


def build_pool(mail=True, wide=False):
    s = descriptor_pb2.FileDescriptorSet()
    M, I, U = F.TYPE_MESSAGE, F.TYPE_INT32, F.TYPE_UINT32
    mf = _file(s, "msg.proto", "msg")
    _msg(mf, "Leaf", [("a", 1, I, None)])
    ev = mf.enum_type.add(name="Kind")
    for n, v in (("K0", 0), ("KA", 1), ("KB", 2)):
        ev.value.add(name=n, number=v)
    _msg(mf, "Inner", [("a", 1, I, None)] + ([("b", 2, I, None)] if wide else []))
    _msg(mf, "Box", [("inner", 1, F.TYPE_BYTES, None), ("n", 2, I, None), ("bits", 3, F.TYPE_BYTES, None),
                     ("free", 4, F.TYPE_BYTES, None), ("kind", 5, F.TYPE_ENUM, ".msg.Kind"),
                     ("bysel", 6, F.TYPE_BYTES, None)])
    if wide:
        _msg(mf, "Wide")   # makes this set the larger one
    _msg(_file(s, "extra.proto", "extra"), "Extra", [("n", 1, I, None)])
    _msg(_file(s, "errorx.proto", "errorx"), "Dn_Error", [("code", 1, I, None)])
    f = _file(s, "conn.proto", "conn", "msg.proto")
    _msg(f, "Up_Union", [("login", 1, M, ".msg.Leaf")], "body")
    _msg(f, "Dn_Union", [("login", 1, M, ".msg.Leaf")], "body")
    _msg(_file(s, "guild.proto", "guild", "msg.proto"), "Push", [("a", 1, M, ".msg.Leaf")], "body")
    up = [("conn", 11, M, ".conn.Up_Union")]
    dn = [("conn", 11, M, ".conn.Dn_Union")]
    deps = ["conn.proto", "extra.proto", "errorx.proto"]
    if mail:
        f = _file(s, "mail.proto", "mail", "msg.proto")
        _msg(f, "Up_Union", [("read", 3, U, None)], "body")
        _msg(f, "Dn_Union", [("list", 1, M, ".msg.Leaf"), ("box", 2, M, ".msg.Box")], "body")
        up.append(("mail", 1001, M, ".mail.Up_Union"))
        dn.append(("mail", 1001, M, ".mail.Dn_Union"))
        deps.append("mail.proto")
    f = _file(s, "cs.proto", "cs", *deps)
    _msg(f, "Up", [("cliSeq", 1, U, None), ("svrSeq", 2, U, None)])
    _msg(f, "Dn", [("cliSeq", 1, U, None), ("svrSeq", 2, U, None), ("svrMs", 3, I, None),
                   ("error", 4, M, ".errorx.Dn_Error"), ("extra", 5, M, ".extra.Extra")])
    for name, members in (("Up", up), ("Dn", dn)):
        m = next(x for x in f.message_type if x.name == name)
        m.oneof_decl.add(name="req" if name == "Up" else "reply")
        for n, num, typ, tn in members:
            m.field.add(name=n, number=num, type=typ, label=F.LABEL_OPTIONAL, type_name=tn, oneof_index=0)
    f = _file(s, "push.proto", "push", "extra.proto", "guild.proto")
    _msg(f, "Push", [("svrSeq", 1, U, None), ("extra", 2, M, ".extra.Extra")])
    m = f.message_type[0]
    m.oneof_decl.add(name="body")
    m.field.add(name="newFriendID", number=11, type=F.TYPE_INT64, label=F.LABEL_OPTIONAL, oneof_index=0)
    m.field.add(name="guild", number=14, type=M, label=F.LABEL_OPTIONAL, type_name=".guild.Push", oneof_index=0)
    f = _file(s, "aoi.proto", "aoi", "msg.proto", "errorx.proto")
    for name, head, extra_head, body in (
            ("Up_Union", 2, [], [("login", 10, M, ".msg.Leaf"), ("heartbeat", 11, M, ".msg.Leaf")]),
            ("Notify_Union", 2, [], [("viewGrid", 11, U, None)]),
            ("Dn_Union", 1, [("error", 2, M, ".errorx.Dn_Error")], [("login", 3, M, ".msg.Leaf"),
                                                                    ("heartbeat", 4, M, ".msg.Leaf")]),
            ("Push_Union", 1, [("mapID", 2, U, None)], [("kickout", 4, M, ".msg.Leaf")])):
        m = _msg(f, name, [("cliSeq" if name != "Push_Union" else "svrSeq", 1, U, None)]
                 + ([("mapID", 2, U, None)] if head == 2 else []) + extra_head)
        m.oneof_decl.add(name="reply" if name in ("Dn_Union", "Push_Union") else "req")
        for n, num, typ, tn in body:
            fd = m.field.add(name=n, number=num, type=typ, label=F.LABEL_OPTIONAL, oneof_index=0)
            if tn:
                fd.type_name = tn
    pool = descriptor_pool.DescriptorPool()
    for f in s.file:
        pool.Add(f)
    return cc.PoolSet(("mail" if mail else "small") + ("-wide" if wide else ""), pool, sum(len(f.message_type) for f in s.file))


LEAF = f_varint(1, 7)
UP_LOGIN = f_varint(1, 1) + f_bytes(11, f_bytes(1, LEAF))
UP_READ = f_varint(1, 2) + f_bytes(1001, f_varint(3, 5))
DN_LIST = f_varint(1, 2) + f_bytes(1001, f_bytes(1, LEAF))


def body(data, flag=0x00):
    return bytes([flag]) + data


def stream(*bodies):
    return b"".join(FR.encode(b) for b in bodies)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "folder-a"
        self.dir.mkdir()
        self.pool = build_pool()

    def put(self, name, up=None, dn=None):
        if up is not None:
            (self.dir / name).write_bytes(up)
        if dn is not None:
            (self.dir / name.replace("_up", "_dn")).write_bytes(dn)

    def run_(self, *pools):
        return cc.measure([self.dir], list(pools or [self.pool]), KEY)

    def one(self, up_frames, dn_frames=(), name=GATE_UP):
        self.put(name, stream(*up_frames), stream(*dn_frames))
        return self.run_()


class Gate(Case):
    def test_clean_gate_connection(self):
        r = self.one([body(UP_LOGIN), body(UP_READ)], [body(DN_LIST, 0x04)])
        self.assertEqual((r.total("gate")["connections"], r.total("gate")["frames"], r.total("gate")["clean"]), (1, 3, 3))
        self.assertEqual(set(r.ids()), {("11/1", "up"), ("1001/3", "up"), ("1001/1", "dn")})
        self.assertEqual(r.ids()[("1001/3", "up")]["first"], ("folder-a", 0, "up", 1))
        self.assertEqual(r.failures(), [])

    def test_unknown_field_depth_two_is_one_failure_with_site(self):
        dn = f_varint(1, 2) + f_bytes(1001, f_bytes(1, LEAF + f_varint(9, 1)))
        r = self.one([body(UP_READ)], [body(dn, 0x04)])
        self.assertEqual(r.total("gate")["unknown"], 1)
        self.assertEqual(r.total("gate")["clean"], 1)
        self.assertEqual(r.failures(), [("folder-a", "unknown", 0, "dn", 0, [("msg.Leaf", (9,))])])
        self.assertEqual(r.ids()[("1001/1", "dn")]["clean"], 0)   # seen, but not clean: no promotion
        self.assertEqual(r.ids()[("1001/1", "dn")]["frames"], 1)

    def test_unknown_module_and_unknown_action_fail(self):
        r = self.one([body(f_varint(1, 1) + f_bytes(5000, f_varint(1, 1))),
                      body(f_varint(1, 2) + f_bytes(1001, f_varint(99, 1)))])
        t = r.total("gate")
        self.assertEqual((t["no ID"], t["unknown"], t["clean"]), (2, 2, 0))
        self.assertEqual(r.shapes_total(), {})

    def test_refusal_extra_only_push_and_control(self):
        refusal = f_varint(1, 1) + f_bytes(4, f_varint(1, 1002))
        extra_push = f_varint(1, 3) + f_bytes(2, f_varint(1, 1))
        r = self.one([body(b"\x00junk", 0x08)], [body(refusal, 0x04), body(extra_push, 0x06)])
        self.assertEqual(r.total("gate")["clean"], 3)
        self.assertEqual(r.shapes_total(), {"refusal": 1, "extra-only push": 1, "control": 1})
        self.assertEqual(r.ids(), {})

    def test_scalar_action_payload(self):
        r = self.one([body(UP_READ)])
        self.assertEqual(r.total("gate")["clean"], 1)
        self.assertIn(("1001/3", "up"), r.ids())

    def test_push_with_inner_action_yields_two_ids(self):
        r = self.one([body(UP_LOGIN)], [body(f_varint(1, 4) + f_bytes(14, f_bytes(1, LEAF)), 0x06),
                                       body(f_varint(1, 5) + f_varint(11, 9), 0x06)])
        self.assertEqual({k for k in r.ids() if k[0].startswith("push")},
                         {("push/14", "dn"), ("push/14/1", "dn"), ("push/11", "dn")})

    def test_ids_function_directly(self):
        pool = self.pool.pool
        from google.protobuf import message_factory
        up = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Up"))()
        up.ParseFromString(UP_READ)
        self.assertEqual(cc.ids(up, "gate", "req"), ["1001/3"])
        up.Clear()
        self.assertEqual(cc.ids(up, "gate", "req"), [])
        self.assertEqual(cc.ids(None, "gate", "control"), ["control"])

    def test_own_server_counted_apart_no_evidence(self):
        self.put(OWN_UP, stream(body(UP_READ)), stream(body(DN_LIST, 0x04)))
        r = self.run_()
        self.assertEqual((r.total("own")["connections"], r.total("own")["clean"]), (1, 2))
        self.assertEqual(r.total("gate")["connections"], 0)
        self.assertEqual(r.ids(), {})

    def test_dn_without_up(self):
        self.put(GATE_UP, None, stream(body(DN_LIST, 0x04)))
        r = self.run_()
        self.assertEqual((r.total("gate")["connections"], r.total("gate")["clean"]), (1, 1))

    def test_compressed_and_encrypted_frames(self):
        data = UP_READ + f_bytes(1001, f_varint(3, 6)) * 4   # long enough for whole AES blocks
        z = zlib.compress(UP_READ)
        r = self.one([body(z, codec.COMPRESSED), body(codec.encrypt(KEY, data), codec.ENCRYPTED),
                      body(codec.encrypt(KEY, zlib.compress(data)), codec.ENCRYPTED | codec.COMPRESSED)])
        self.assertEqual((r.total("gate")["frames"], r.total("gate")["clean"]), (3, 3))


class Aoi(Case):
    AOI_LOGIN = f_varint(1, 1) + f_bytes(10, LEAF)

    def test_aoi_with_login_first(self):
        r = self.one([body(self.AOI_LOGIN)], [body(f_varint(1, 1) + f_bytes(3, LEAF), 0x04),
                                              body(f_varint(1, 1) + f_bytes(4, LEAF), 0x06)])
        self.assertEqual((r.total("aoi")["connections"], r.total("aoi")["clean"]), (1, 3))
        self.assertEqual(r.total("gate")["connections"], 0)

    def test_aoi_mid_session_without_login_has_four_id_kinds(self):
        r = self.one([body(f_varint(1, 5) + f_bytes(11, LEAF)), body(f_varint(1, 6) + f_varint(11, 3), 0x02)],
                     [body(f_varint(1, 5) + f_bytes(4, LEAF), 0x04),
                      body(f_varint(1, 6) + f_bytes(4, LEAF), 0x06)])
        self.assertEqual(r.total("aoi")["clean"], 4)
        self.assertEqual({k[0] for k in r.ids()}, {"aoi/11", "aoi-notify/11", "aoi-dn/4", "aoi-push/4"})

    def test_aoi_mid_stream_with_only_requests_and_replies(self):
        # no login, no notify: only an empty heartbeat (member 11) tells it from a gate connection
        r = self.one([body(f_varint(1, 5) + f_bytes(11, b"")), body(f_varint(1, 6) + f_bytes(11, b""))],
                     [body(f_varint(1, 5) + f_bytes(4, LEAF), 0x04), body(f_varint(1, 6) + f_bytes(4, LEAF), 0x04)])
        self.assertEqual((r.total("aoi")["connections"], r.total("aoi")["clean"]), (1, 4))
        self.assertEqual(r.total("gate")["connections"], 0)
        self.assertEqual({k[0] for k in r.ids()}, {"aoi/11", "aoi-dn/4"})

    def test_aoi_mid_stream_known_by_member_12_or_13(self):
        # no login, no notify, no heartbeat: members 12 and 13 exist only in aoi.Up_Union
        r = self.one([body(f_varint(1, 5) + f_bytes(11, LEAF)), body(f_varint(1, 6) + f_varint(13, 3))],
                     [body(f_varint(1, 5) + f_bytes(4, LEAF), 0x04)])
        self.assertEqual(r.total("aoi")["connections"], 1)
        self.assertEqual(r.total("gate")["connections"], 0)

    def test_control_frame_that_parses_as_member_15_stays_gate(self):
        r = self.one([body(UP_LOGIN), body(b"x1", 0x08)], [])
        self.assertEqual((r.total("gate")["connections"], r.total("aoi")["connections"]), (1, 0))


class Streams(Case):
    def test_truncated_mid_frame_is_damaged(self):
        data = stream(body(UP_LOGIN), body(UP_READ))
        self.put(GATE_UP, data[:-3], b"")
        r = self.run_()
        self.assertEqual(r.damaged, [("folder-a", 0)])
        self.assertEqual(r.total("gate")["connections"], 0)

    def test_tls_http_other_empty(self):
        self.put("000_1.1.1.1.5000-2.2.2.2.443_up.bin", b"\x16\x03\x01\x00\x05hello", b"\x16\x03\x03\x00\x01x")
        self.put("001_1.1.1.1.5001-2.2.2.2.80_up.bin", b"GET / HTTP/1.1\r\n\r\n", b"HTTP/1.1 200 OK\r\n")
        self.put("002_1.1.1.1.5002-2.2.2.2.8012_up.bin", b"\xff\xff\xff\xff junk", b"\xff\xff\xff\xff")
        self.put("003_1.1.1.1.5003-2.2.2.2.443_up.bin", b"", b"")
        r = self.run_()
        self.assertEqual(dict(r.others), {("tls", 443): 1, ("http", 80): 1, ("other", 8012): 1, ("empty", 443): 1})
        self.assertEqual(r.damaged, [])

    def test_classify_directly(self):
        c = cc.classify(stream(body(UP_LOGIN)), b"", OWN_UP, KEY)
        self.assertEqual((c.kind, c.own, c.port), ("gate", True, 5555))


class Sets(Case):
    def test_larger_set_chosen_when_clean_and_smaller_failures_kept(self):
        small = build_pool(mail=False)
        self.put(GATE_UP, stream(body(UP_READ)), stream(body(DN_LIST, 0x04)))
        r = self.run_(small, self.pool)
        f = r.folders["folder-a"]
        self.assertEqual((f.chosen, f.fits), ("mail", True))
        self.assertGreater(r.total("gate", "small")["unknown"] + r.total("gate", "small")["no ID"], 0)
        self.assertEqual(r.total("gate", "mail")["clean"], 2)
        self.assertEqual(r.unfit(), [])

    def test_no_set_clean_fails_with_sites(self):
        bad = f_varint(1, 2) + f_bytes(1001, f_bytes(1, LEAF + f_varint(9, 1)))
        self.put(GATE_UP, stream(body(UP_READ)), stream(body(bad, 0x04)))
        small = build_pool(mail=False)
        r = self.run_(small, self.pool)
        self.assertEqual(r.unfit(), ["folder-a"])
        self.assertEqual(r.folders["folder-a"].chosen, "mail")   # the set with fewer failing frames
        self.assertTrue(any(site == [("msg.Leaf", (9,))] for *_, site in r.failures()))
        self.assertFalse(r.folders["folder-a"].fits)

    def test_output_holds_no_file_names(self):
        r = self.one([body(UP_READ)], [body(DN_LIST, 0x04)])
        text = repr((r.failures(), r.ids(), dict(r.others), r.damaged))
        self.assertNotIn("203.0.113", text)


class HostedPool(unittest.TestCase):
    def test_pool_from_reads_a_pbe(self):
        import struct
        from gamelab.client import hosted
        fds = descriptor_pb2.FileDescriptorSet()
        _msg(_file(fds, "x.proto", "x"), "Y", [("a", 1, F.TYPE_INT32, None)])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "igame.pbe"
            raw = fds.SerializeToString()
            p.write_bytes(struct.pack("<I", len(raw)) + raw)
            self.assertEqual(hosted.pool_from(p).FindMessageTypeByName("x.Y").full_name, "x.Y")


DOC_HEAD = "| ID | Name | Dir | Pair | Feature | Status | Evidence |\n|---|---|---|---|---|---|---|\n"
DOC_ROWS = [("11/1", "C\u2192S", "SCHEMA"), ("1001/3", "C\u2192S", "IMPLEMENTED"), ("1001/1", "S\u2192C", "SCHEMA"),
            ("11/1", "S\u2192C", "SCHEMA"),
            ("1001/2", "S\u2192C", "SCHEMA")]


def make_doc():
    body = "".join(f"| `{i}` | `x` | {d} | - | f | {st} | hand |\n" for i, d, st in DOC_ROWS)
    head = "# Catalog\n\n" + catalog_doc.totals_paragraph({"rows": 0, "dir": {}, "status": {}}, "2026-01-01")
    text = head + "\n\n" + DOC_HEAD + body
    return catalog_doc.set_totals(text, catalog_doc.counts(catalog_doc.rows(text)), "2026-01-01")


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name) / "work"
        self.folder = self.work / "captures" / "streams" / "folder-a"
        self.folder.mkdir(parents=True)
        (self.work / "keys").mkdir()
        (self.work / "keys" / "request.key").write_bytes(KEY)
        self.doc = Path(tmp.name) / "messages.md"
        self.doc.write_text(make_doc(), encoding="utf-8", newline="\n")
        self.pool = build_pool()
        for p in (mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}),
                  mock.patch.object(cc, "schema_sets", lambda work: [self.pool])):
            p.start()
            self.addCleanup(p.stop)

    def streams(self, up, dn):
        (self.folder / GATE_UP).write_bytes(stream(*up))
        (self.folder / GATE_DN).write_bytes(stream(*dn))

    def run_cmd(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cc.main(["--work", str(self.work), "--doc", str(self.doc), *args])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def test_duplicate_folder_names_under_two_roots_fail(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        (self.work / "records" / "sessions" / "folder-a").mkdir(parents=True)
        rc, _, err = self.run_cmd()
        self.assertEqual(rc, 1)
        self.assertIn("same name", err)

    def test_update_refuses_a_doc_inside_the_repo_other_than_the_catalog(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            cc.main(["--work", str(self.work), "--doc", str(Path(cc.__file__)), "--update", "--as-of", "2026-12-09"])
        self.assertEqual(e.exception.code, 2)

    def test_python_backend_is_refused(self):
        with mock.patch.object(cc.strict.api_implementation, "Type", return_value="python"):
            rc, _, err = self.run_cmd()
        self.assertEqual(rc, 1)
        self.assertIn("upb", err)

    def test_update_without_as_of_is_an_argument_error(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        self.assertEqual(self.run_cmd("--update")[0], 2)

    def test_update_with_a_failure_writes_nothing(self):
        bad = f_varint(1, 2) + f_bytes(1001, f_bytes(1, LEAF + f_varint(9, 1)))
        self.streams([body(UP_READ)], [body(bad, 0x04)])
        before = self.doc.read_text(encoding="utf-8")
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 1)
        self.assertEqual(self.doc.read_text(encoding="utf-8"), before)
        self.assertIn("msg.Leaf[9]", out)

    def test_id_missing_from_the_catalog_fails(self):
        self.streams([body(UP_LOGIN)], [])
        text = self.doc.read_text(encoding="utf-8").replace("| `11/1` | `x` | C\u2192S", "| `11/2` | `x` | C\u2192S")
        self.doc.write_text(text, encoding="utf-8", newline="\n")
        rc, out, _ = self.run_cmd()
        self.assertEqual(rc, 1)
        self.assertIn("IDs not in the catalog: 1", out)

    def test_clean_run_lists_rows_behind_and_exits_0(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        rc, out, _ = self.run_cmd()
        self.assertEqual(rc, 0, out)
        self.assertIn("gate: 1 connections, 2 of 2 frames decode with no unknown field", out)
        self.assertIn("catalog: 1 rows behind", out)   # 1001/1 S->C; 1001/3 is IMPLEMENTED already

    def test_second_update_changes_nothing_and_output_has_no_file_names(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 0, out)
        self.assertIn("update: 2 rows changed", out)
        rows = {(r.id, r.direction): r for r in catalog_doc.rows(self.doc.read_text(encoding="utf-8"))}
        self.assertEqual(rows[("1001/1", "S\u2192C")].status, "DECODED")
        self.assertEqual(rows[("1001/3", "C\u2192S")].status, "IMPLEMENTED")
        self.assertEqual(rows[("1001/3", "C\u2192S")].cells[6], "hand; decoded: yes")
        after = self.doc.read_text(encoding="utf-8")
        self.assertTrue(catalog_doc.totals_agree(after))
        rc, out2, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertIn("update: 0 rows changed", out2)
        self.assertEqual(self.doc.read_text(encoding="utf-8"), after)
        self.assertIn("catalog: 0 rows behind", out2)
        for text in (out, out2, after):
            self.assertNotIn("203.0.113", text)
            self.assertNotIn("50010", text)

    def test_update_names_the_capture_in_the_work_folder_only(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 0, out)
        text = self.doc.read_text(encoding="utf-8")
        self.assertNotIn("folder-a", text)
        self.assertNotIn("(first:", text)
        lines = Path(self.work, *cc.FIRST_SEEN).read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, ["id\tdirection\tcapture\tstream\tside\tframe\tframes\tcaptures",
                                 "1001/1\tS\u2192C\tfolder-a\t000\tdn\t0\t1\t1",
                                 "1001/3\tC\u2192S\tfolder-a\t000\tup\t0\t1\t1"])

    def test_update_reads_back_a_marker_in_the_new_and_the_old_form(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        plain = self.doc.read_text(encoding="utf-8")
        for old in ("decoded: yes", "decoded: 7 frames in 3 captures", "decoded: 7 frames in 3 captures (first: folder-z 012 up #4)"):
            with self.subTest(old):
                self.doc.write_text(plain.replace("IMPLEMENTED | hand |", f"IMPLEMENTED | hand; {old} |"),
                                    encoding="utf-8", newline="\n")
                self.assertIn(old, self.doc.read_text(encoding="utf-8"))
                rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
                self.assertEqual(rc, 0, out)
                rows = {(r.id, r.direction): r for r in catalog_doc.rows(self.doc.read_text(encoding="utf-8"))}
                self.assertEqual(rows[("1001/3", "C\u2192S")].cells[5:],
                                 ("IMPLEMENTED", "hand; decoded: yes"))

    def test_counts_go_to_the_work_folder_and_not_to_the_catalog(self):
        self.streams([body(UP_READ), body(UP_READ)], [body(DN_LIST, 0x04)])
        second = self.work / "captures" / "streams" / "folder-b"
        second.mkdir()
        (second / GATE_UP).write_bytes(stream(body(UP_READ)))
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 0, out)
        self.assertNotRegex(self.doc.read_text(encoding="utf-8"), r"decoded: [0-9]")
        seen = Path(self.work, *cc.FIRST_SEEN)
        self.assertEqual(cc.paths.ensure_outside_repo(seen), seen.resolve())
        self.assertIn("1001/3\tC\u2192S\tfolder-a\t000\tup\t0\t3\t2", seen.read_text(encoding="utf-8").splitlines())

    def test_update_of_a_doc_with_old_and_new_markers(self):
        """Both forms in one doc: every decoded row ends in the new form, no status changes, a second run writes nothing."""
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 0, out)
        done = self.doc.read_text(encoding="utf-8")
        self.assertEqual(done.count("; decoded: yes |"), 2)
        self.doc.write_text(done.replace("; decoded: yes |", "; decoded: 7 frames in 3 captures |", 1),
                            encoding="utf-8", newline="\n")
        before = [(r.id, r.direction, r.status) for r in catalog_doc.rows(self.doc.read_text(encoding="utf-8"))]
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 0, out)
        self.assertIn("update: 1 rows changed", out)
        after = self.doc.read_text(encoding="utf-8")
        self.assertEqual(after, done)
        self.assertEqual([(r.id, r.direction, r.status) for r in catalog_doc.rows(after)], before)
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertIn("update: 0 rows changed", out)
        self.assertEqual(self.doc.read_text(encoding="utf-8"), done)

    def test_a_message_decoded_in_no_capture_keeps_its_row(self):
        self.streams([body(UP_READ)], [body(DN_LIST, 0x04)])
        line = "| `1001/2` | `x` | S\u2192C | - | f | SCHEMA | hand |"
        self.assertIn(line, self.doc.read_text(encoding="utf-8").split("\n"))
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 0, out)
        self.assertIn(line, self.doc.read_text(encoding="utf-8").split("\n"))
        self.assertNotIn("1001/2", Path(self.work, *cc.FIRST_SEEN).read_text(encoding="utf-8"))

    def test_update_refuses_a_work_folder_inside_the_repo(self):
        before = self.doc.read_text(encoding="utf-8")
        inside = Path(cc.__file__).parent / "no-such-work"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            cc.main(["--work", str(inside), "--doc", str(self.doc), "--update", "--as-of", "2026-12-09"])
        self.assertEqual(e.exception.code, 2)
        self.assertIn("inside the source tree", err.getvalue())
        self.assertFalse(inside.exists())
        self.assertEqual(self.doc.read_text(encoding="utf-8"), before)


class RealData(unittest.TestCase):
    def run_real(self):
        work = cc.paths.main_checkout().parent / cc.paths.WORK_DIR_NAME
        if cc.skip_reasons(work):
            self.skipTest("the work folder lacks " + "; ".join(cc.skip_reasons(work)))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = cc.main([])
        return rc, out.getvalue()

    def check(self):
        rc, text = self.run_real()
        self.assertEqual(rc, 0, text)
        self.assertNotIn("FAIL:", text)
        self.assertIn("IDs not in the catalog: 0", text)
        self.assertIn("damaged game streams: 0", text)

    def test_captures_in_hand_decode_and_are_in_the_catalog(self):
        self.check()

    def test_captures_are_found_when_the_work_folder_points_elsewhere(self):
        hot = cc.paths.main_checkout().parent / "afk-work-hotupdate"
        if not (hot / "keys" / "request.key").is_file():
            self.skipTest("no hot-update work folder")
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(hot)}):
            self.check()


INNER_OK = f_varint(1, 7)
INNER_BAD = f_varint(1, 7) + f_varint(2, 9)   # field 2 is unknown to the narrow Inner, known to the wide one
SECRET = b"\xde\xad\xbe\xef\x12\x34"
RULES = {("msg.Box", "inner"): ("message", "msg.Inner"),
         ("msg.Box", "bits"): ("bits", "n"),
         ("msg.Box", "bysel"): ("message_by", "kind", {"KA": "msg.Inner"})}


def box_dn(*fields):
    """A cs.Dn gate reply holding a msg.Box built from `fields` (mail module, action 2)."""
    return body(f_varint(1, 2) + f_bytes(1001, f_bytes(2, b"".join(fields))), 0x04)


def box_inner(data):
    return f_bytes(1, data)


class BytesCase(Case):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(cc, "BYTES_RULES", RULES)
        p.start()
        self.addCleanup(p.stop)

    def counts(self, r):
        return dict(r.folders["folder-a"].best.bytes)


class BytesMeasure(BytesCase):
    def test_c_outer_unknown_and_inner_failure_is_one_frame_one_failure(self):
        dn = f_varint(1, 2) + f_varint(99, 1) + f_bytes(1001, f_bytes(2, box_inner(INNER_BAD)))
        r = self.one([body(UP_READ)], [body(dn, 0x04)])
        self.assertEqual(r.total("gate")["frames"] - r.total("gate")["clean"], 1)
        (name, kind, num, direction, i, sites), = r.failures()
        self.assertEqual(kind, "unknown+bytes")
        self.assertIn(("msg.Box.inner>msg.Inner", (2,)), sites)

    def test_d_count_mismatch_carries_no_number_from_the_value(self):
        r = self.one([body(UP_READ)], [box_dn(f_bytes(3, b"\xff\xff"), f_varint(2, 3))])
        (_, kind, _, _, _, sites), = r.failures()
        self.assertEqual((kind, sites), ("bytes", [("msg.Box.bits: count", ())]))

    def test_e_unruled_field_is_clean(self):
        r = self.one([body(UP_READ)], [box_dn(f_bytes(4, SECRET))])
        self.assertEqual(r.failures(), [])
        self.assertEqual(self.counts(r), {("msg.Box.free", "no rule"): 1})

    def test_f_larger_set_is_chosen_when_inner_is_clean_there(self):
        self.put(GATE_UP, stream(body(UP_READ)), stream(box_dn(box_inner(INNER_BAD))))
        r = self.run_(build_pool(), build_pool(wide=True))
        f = r.folders["folder-a"]
        self.assertEqual((f.chosen, f.fits), ("mail-wide", True))
        self.assertEqual(r.total("gate", "mail")["bytes"], 1)
        self.assertEqual(r.unfit(), [])

    def test_g_own_server_stream(self):
        self.put(OWN_UP, stream(body(UP_READ)), stream(box_dn(box_inner(INNER_OK))))
        r = self.run_()
        self.assertEqual(r.total("own")["clean"], 2)
        self.assertEqual(self.counts(r), {})
        self.put(OWN_UP, stream(body(UP_READ)), stream(box_dn(box_inner(INNER_BAD))))
        r = self.run_()
        self.assertEqual((r.total("own")["bytes"], r.total("own")["clean"]), (1, 1))
        self.assertEqual(self.counts(r), {})
        self.assertEqual(len(r.failures()), 1)

    def test_nested_failure_under_a_clean_value_fails_the_frame(self):
        with mock.patch.object(cc, "BYTES_RULES", {("msg.Box", "inner"): ("message", "msg.Box")}):
            r = self.one([body(UP_READ)], [box_dn(box_inner(box_inner(f_varint(99, 1))))])
        self.assertEqual(self.counts(r), {("msg.Box.inner", "clean"): 1, ("msg.Box.inner", "unknown"): 1})
        (_, kind, _, _, _, sites), = r.failures()
        self.assertEqual((kind, sites), ("bytes", [("msg.Box.inner>msg.Box", (99,))]))

    def test_depth_verdict_fails_the_frame(self):
        data = f_varint(2, 1)
        for _ in range(cc.strict.MAX_DEPTH + 2):
            data = box_inner(data)
        with mock.patch.object(cc, "BYTES_RULES", {("msg.Box", "inner"): ("message", "msg.Box")}):
            r = self.one([body(UP_READ)], [box_dn(data)])
        (_, kind, _, _, _, sites), = r.failures()
        self.assertEqual((kind, sites), ("bytes", [("msg.Box.inner: depth", ())]))

    def test_i_bytes_failure_is_not_promoted(self):
        r = self.one([body(UP_READ)], [box_dn(box_inner(INNER_OK)), box_dn(box_inner(INNER_BAD))])
        v = r.ids()[("1001/2", "dn")]
        self.assertEqual((v["frames"], v["clean"]), (2, 1))

    def test_j_inner_cs_dn_adds_no_row(self):
        with mock.patch.object(cc, "BYTES_RULES", {("msg.Box", "inner"): ("message", "cs.Dn")}):
            r = self.one([body(UP_READ)], [box_dn(box_inner(DN_LIST))])
        self.assertEqual(set(r.ids()), {("1001/3", "up"), ("1001/2", "dn")})
        self.assertEqual(r.failures(), [])
        self.assertEqual(self.counts(r), {("msg.Box.inner", "clean"): 1})

    def test_message_by_selector(self):
        ok = box_dn(f_bytes(6, INNER_OK), f_varint(5, 1))
        bad_sel = box_dn(f_bytes(6, INNER_OK), f_varint(5, 2))
        r = self.one([body(UP_READ)], [ok, bad_sel])
        self.assertEqual(self.counts(r), {("msg.Box.bysel", "clean"): 1, ("msg.Box.bysel", "type"): 1})


class RealRules(unittest.TestCase):
    def test_l_real_rules_are_pinned(self):
        self.assertEqual(cc.BYTES_RULES, {
            ("aoi.Action", "details"): ("message", "aoi_client.DetailAction"),
            ("conn.Dn_CachedMsg", "bin"): ("message_by", "type", {"CachedMsgType_Dn": "cs.Dn",
                                                                  "CachedMsgType_Push": "push.Push"}),
            ("msg.ZoneFog", "fogs"): ("bits", "fogsNum")})


class BytesCommand(Command):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(cc, "BYTES_RULES", RULES)
        p.start()
        self.addCleanup(p.stop)

    def dn(self, *frames):
        self.streams([body(UP_READ)], list(frames))
        return self.run_cmd()

    def test_a_clean_value(self):
        rc, out, _ = self.dn(box_dn(box_inner(INNER_OK)))
        self.assertEqual(rc, 0, out)
        self.assertIn("bytes values: 1 of 1 decode clean (0 with no rule, 0 failing)", out)
        self.assertIn("  msg.Box.inner: 1 of 1\n", out)
        self.assertIn("gate: 1 connections, 2 of 2 frames", out)

    def test_b_inner_unknown_field_fails_and_update_writes_nothing(self):
        self.streams([body(UP_READ)], [box_dn(box_inner(INNER_BAD))])
        before = self.doc.read_text(encoding="utf-8")
        rc, out, _ = self.run_cmd("--update", "--as-of", "2026-12-09")
        self.assertEqual(rc, 1)
        self.assertEqual(self.doc.read_text(encoding="utf-8"), before)
        self.assertIn("FAIL: folder-a 000 dn #0: bytes msg.Box.inner>msg.Inner[2]", out)
        self.assertIn("gate: 1 connections, 1 of 2 frames", out)
        self.assertIn("bytes values: 0 of 1 decode clean (0 with no rule, 1 failing)", out)
        self.assertIn("  msg.Box.inner: 0 of 1 (1 unknown)", out)

    def test_e_unruled_headline(self):
        rc, out, _ = self.dn(box_dn(f_bytes(4, SECRET)))
        self.assertEqual(rc, 0, out)
        self.assertIn("bytes values: 0 of 1 decode clean (1 with no rule, 0 failing)", out)

    def test_h_no_bytes_values(self):
        rc, out, _ = self.dn(body(DN_LIST, 0x04))
        self.assertEqual(rc, 0, out)
        self.assertIn("bytes values: 0 of 0 decode clean (0 with no rule, 0 failing)", out)

    def test_k_output_never_holds_the_payload(self):
        bad = f_bytes(1, SECRET + f_varint(9, 1))
        self.streams([body(UP_READ)], [box_dn(bad, f_bytes(4, SECRET), f_bytes(3, SECRET), f_varint(2, 1))])
        rc, out, err = self.run_cmd()
        self.assertEqual(rc, 1)
        for text in (out, err):
            self.assertNotIn(SECRET.hex(), text)
            self.assertNotIn(repr(SECRET), text)
            self.assertNotIn(SECRET.decode("latin-1"), text)


if __name__ == "__main__":
    unittest.main()
