"""OPT-72: the reviewed read requests of an account snapshot, against a synthetic schema set and, when the pack is in
the work folder, against the client's own Lua. Nothing here sends anything."""
import contextlib
import functools
import io
import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab import wire
from gamelab.client import screens
from gamelab.client.screens import Row, validate
from gamelab.paths import REPO_ROOT, InsideRepoError
from tests.pack_state import hot_update_pack
from tools import snapshot


def make_pool(charms_request="msg.Empty", extra=()):
    """A made-up schema set: two modules. `extra`: more request names of `charms`, empty requests without a reply."""
    from google.protobuf import descriptor_pb2, descriptor_pool
    F = descriptor_pb2.FieldDescriptorProto
    f = descriptor_pb2.FileDescriptorProto(name="t.proto", package="t", syntax="proto3")

    def message(file, name, fields, oneof=None):
        m = file.message_type.add(name=name)
        if oneof:
            m.oneof_decl.add(name=oneof)
        for num, fname, typ in fields:
            x = m.field.add(name=fname, number=num, label=F.LABEL_OPTIONAL)
            if isinstance(typ, str):
                x.type, x.type_name = F.TYPE_MESSAGE, "." + typ
            else:
                x.type = typ
            if oneof and fname != "cliSeq":
                x.oneof_index = 0
    files = {n: descriptor_pb2.FileDescriptorProto(name=f"{n}.proto", package=n, syntax="proto3")
             for n in ("msg", "enumx", "charms", "board", "cs")}
    message(files["msg"], "Empty", [])
    message(files["msg"], "Ask", [(1, "id", F.TYPE_UINT32)])
    message(files["msg"], "CostReward", [(1, "id", F.TYPE_UINT32)])
    message(files["msg"], "Page", [(1, "next", "msg.Page"), (2, "won", "msg.CostReward")])
    for enum, names in (("Module", ("None", "Charm")), ("ScheduleType", ("None", "Fair"))):
        e = files["enumx"].enum_type.add(name=enum)
        for i, n in enumerate(names):
            e.value.add(name=f"{enum}_{n}", number=i)
    message(files["charms"], "Up_Union", [(1, "openPanel", charms_request), (2, "recycle", "msg.Empty"),
                                          *((10 + i, n, "msg.Empty") for i, n in enumerate(extra))], "body")
    message(files["charms"], "Dn_Union", [(1, "openPanel", "msg.Page"), (2, "recycle", "msg.CostReward")], "body")
    message(files["board"], "Up_Union", [(1, "queryPage", F.TYPE_UINT32), (2, "opening", "msg.Empty")], "body")
    message(files["board"], "Dn_Union", [(1, "queryPage", F.TYPE_STRING)], "body")
    for name, union in (("Up", "Up_Union"), ("Dn", "Dn_Union")):
        message(files["cs"], name, [(1, "cliSeq", F.TYPE_UINT32), (1001, "charms", f"charms.{union}"),
                                    (1002, "board", f"board.{union}")], "req" if name == "Up" else "reply")
    for n in ("charms", "board"):
        files[n].dependency.append("msg.proto")
    files["cs"].dependency.extend(["charms.proto", "board.proto"])
    pool = descriptor_pool.DescriptorPool()
    for file in files.values():
        pool.Add(file)
    return pool


GOOD = Row("charms", "openPanel", "1001/1", "msg.Empty", {"openPanel": {}}, "read-only", "READ IN CODE: made up",
           sender="CharmProxy.OpenPanel", gate=("Module_Charm",), digest="0" * 16)


class Rows(unittest.TestCase):
    def setUp(self):
        self.pool = make_pool()
        self.uni = screens.universe(self.pool)

    def problems(self, *rows, uni=None):
        return [(p.kind, p.why) for p in validate(rows, uni or self.uni, screens.gates(self.pool))]

    def test_the_universe_is_every_module_times_its_requests(self):
        self.assertEqual({k: (r.id, r.request, r.reply) for k, r in self.uni.items()}, {
            ("charms", "openPanel"): ("1001/1", "msg.Empty", "msg.Page"),
            ("charms", "recycle"): ("1001/2", "msg.Empty", "msg.CostReward"),
            ("board", "queryPage"): ("1002/1", "uint32", "string"),
            ("board", "opening"): ("1002/2", "msg.Empty", "")})
        # an empty request alone is no candidate, and a verb counts only as a whole word
        self.assertEqual(set(screens.candidates(self.uni)), {("charms", "openPanel"), ("board", "queryPage")})

    def test_a_good_row_is_accepted_also_with_a_schedule_gate(self):
        self.assertEqual(self.problems(GOOD), [])
        self.assertEqual(self.problems(GOOD._replace(gate=("ScheduleType_Fair",))), [])

    def test_a_row_for_a_missing_module_or_action(self):
        self.assertEqual(self.problems(GOOD._replace(module="charm")), [("invalid", "no such module")])
        self.assertEqual(self.problems(GOOD._replace(action="openBag", body={"openBag": {}})),
                         [("invalid", "no such action")])

    def test_a_wrong_id(self):
        self.assertEqual(self.problems(GOOD._replace(id="1001/2")), [("invalid", "ID 1001/2, the schemas say 1001/1")])

    def test_a_duplicate_key(self):
        self.assertEqual(self.problems(GOOD, GOOD._replace(kind="unclear")), [("invalid", "2 rows")])

    def test_a_read_only_row_without_sender_gate_or_digest(self):
        for name, empty in (("sender", ""), ("gate", ()), ("digest", "")):
            with self.subTest(name=name):
                bad = GOOD._replace(**{name: empty})
                self.assertEqual(self.problems(bad), [("invalid", f"read-only without {name}")])
                self.assertEqual(self.problems(bad._replace(kind="unclear")), [])   # not sent, so not needed

    def test_a_body_whose_only_key_is_not_the_action(self):
        for body in ({}, {"recycle": {}}, {"openPanel": {}, "recycle": {}}):
            with self.subTest(body=body):
                self.assertEqual(self.problems(GOOD._replace(body=body)),
                                 [("invalid", "the body's only key must be the action")])

    def test_an_unknown_kind_gate_or_no_evidence_and_a_request_that_is_no_candidate(self):
        self.assertEqual(self.problems(GOOD._replace(kind="readonly")), [("invalid", "kind 'readonly'")])
        self.assertEqual(self.problems(GOOD._replace(gate=("Module_None",))), [("invalid", "no gate Module_None")])
        self.assertEqual(self.problems(GOOD._replace(evidence="")), [("invalid", "no evidence")])
        self.assertEqual(self.problems(GOOD._replace(action="recycle", id="1001/2", body={"recycle": {}})),
                         [("invalid", "not a candidate (no read verb)")])

    def test_a_changed_request_type_makes_the_row_stale(self):
        self.assertEqual(self.problems(GOOD, uni=screens.universe(make_pool(charms_request="msg.Ask"))),
                         [("stale", "request type msg.Empty, the schemas say msg.Ask")])

    def test_a_new_candidate_counts_as_not_reviewed(self):
        line = "candidates {}; reviewed 1 (read-only 1, changes 0, unclear 0); not reviewed {}; stale 0"
        self.assertEqual(screens.summary([GOOD], self.uni, []), line.format(2, 1))
        self.assertEqual(screens.summary([GOOD], screens.universe(make_pool(extra=("getBag", "take"))), []),
                         line.format(3, 2))


class FakeProbe:
    """What `Probe` answers, for the rules around it."""

    def __init__(self, sent, digest="0" * 16):
        self.sent, self.code = sent, digest

    def emit(self, sender, args=()):
        from gamelab.client.probe import ProbeError
        if self.sent is None:
            raise ProbeError(f"the client has no function {sender}")
        return self.sent

    def digest(self, names):
        return self.code

    def holders(self, words):
        return {w: ["CharmProxy.OpenPanel"] if w == "openPanel" else [] for w in words}


def sent(body=None, how="Send", module="charms"):
    from gamelab.client.probe import Sent
    return Sent(how, module, {"openPanel": {}} if body is None else body)


@unittest.skipUnless(__import__("importlib.util").util.find_spec("lupa"), "needs lupa")
class CheckAndIndex(unittest.TestCase):
    def setUp(self):
        self.pool = make_pool()
        self.uni = screens.universe(self.pool)

    def check(self, probe, rows=(GOOD,)):
        out = []
        return snapshot.check(rows, self.uni, screens.gates(self.pool), probe, out=out.append), out

    def test_check_is_0_when_the_client_still_does_what_the_row_says(self):
        for how in ("Send", "SendAsync"):
            self.assertEqual(self.check(FakeProbe([sent(how=how)])), (0, [
                "candidates 2; reviewed 1 (read-only 1, changes 0, unclear 0); not reviewed 1; stale 0"]))

    def test_check_is_1_and_the_row_stale_when_the_sender_the_body_or_the_digest_differs(self):
        for name, probe in (("no sender", FakeProbe(None)), ("nothing sent", FakeProbe([])),
                            ("two sent", FakeProbe([sent(), sent()])), ("body", FakeProbe([sent({"openPanel": {"a": 1}})])),
                            ("module", FakeProbe([sent(module="board")])), ("no reply asked", FakeProbe([sent(how="Notify")])),
                            ("digest", FakeProbe([sent()], digest="1" * 16))):
            with self.subTest(name=name):
                code, out = self.check(probe)
                self.assertEqual(code, 1)
                self.assertTrue(out[0].startswith("stale: charms.openPanel: "), out)
                self.assertTrue(out[-1].endswith("not reviewed 1; stale 1"), out)

    def test_check_is_1_on_an_invalid_row(self):
        code, out = self.check(FakeProbe([sent()]), rows=(GOOD._replace(id="9/9"),))
        self.assertEqual((code, out[0]), (1, "invalid: charms.openPanel: ID 9/9, the schemas say 1001/1"))

    def index(self, rows=()):
        return snapshot.build_index(self.pool, self.uni, rows, FakeProbe([sent()]), {"1001/1": "DECODED"})

    def test_index_says_what_a_review_starts_from(self):
        charms, board = self.index(rows=(GOOD,))
        self.assertEqual((charms["id"], charms["functions"], charms["senders"], charms["catalog"], charms["review"]),
                         ("1001/1", ["CharmProxy.OpenPanel"], ["CharmProxy.OpenPanel"], "DECODED", "read-only"))
        self.assertEqual(charms["reward_types"], ["msg.CostReward"])   # inside msg.Page, which holds itself too
        self.assertEqual((board["id"], board["reward_types"], board["senders"], board["catalog"], board["review"]),
                         ("1002/1", [], [], "", ""))

    def test_index_prints_what_the_filters_leave_and_the_file_holds_all(self):
        entries = self.index(rows=(GOOD,))
        with tempfile.TemporaryDirectory() as d:
            path = snapshot.write_index(entries, Path(d) / "snapshot", "set1")
            self.assertEqual(path.name, "index-set1.json")
            self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["candidates"]), 2)
            for argv, shown in ((dict(todo=True), ["1002/1"]), (dict(captured=True), ["1001/1"]),
                                (dict(todo=True, captured=True), []), (dict(limit=1), ["1001/1"]), ({}, None)):
                args = mock.Mock(**{"todo": False, "captured": False, "limit": None, **argv})
                out = []
                snapshot.print_index(entries, path, args, out=out.append)
                self.assertTrue(out[0].startswith("candidates 2 (1 with an empty request); "), out)
                self.assertEqual([x.split()[0] for x in out[1:] if x[0].isdigit()], shown or [], argv)
                self.assertEqual(any(x.startswith("shown ") for x in out), shown is not None)

    def test_output_inside_the_repository_is_refused(self):
        with self.assertRaises(InsideRepoError):
            snapshot.write_index([], REPO_ROOT / "snapshot", "set1")
        err = io.StringIO()
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(REPO_ROOT / "work")}), contextlib.redirect_stderr(err):
            self.assertEqual(snapshot.main(["index"]), 1)
        self.assertIn("refusing to write", err.getvalue())
        self.assertFalse((REPO_ROOT / "snapshot").exists() or (REPO_ROOT / "work").exists())

    def test_bad_arguments_are_exit_2(self):
        for argv in ([], ["index", "--limit", "0"], ["run"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                snapshot.main(argv)
            self.assertEqual(e.exception.code, 2, argv)


@unittest.skipUnless(__import__("importlib.util").util.find_spec("lupa"), "needs lupa")
class WithoutLines(unittest.TestCase):
    """The digest's reading of a dump, on small Lua functions compiled here."""

    BASE = "return function(a) local f = function(x) return x + 1 end; return f(a) .. 'word' end"

    def dump(self, source, strip="true"):
        from lupa import lua54
        lua = lua54.LuaRuntime()
        lua.globals().SOURCE = source
        return bytes.fromhex(lua.eval(
            f"(string.dump(load(SOURCE)(), {strip}):gsub('.', function(c) return string.format('%02x', c:byte()) end))"))

    def code(self, source):
        from gamelab.client.probe import without_lines
        return without_lines(self.dump(source))

    def test_a_function_moved_by_blank_lines_is_equal(self):
        moved = "\n" * 300 + self.BASE.replace("; return", "\n\n; return")
        self.assertNotEqual(self.dump(moved), self.dump(self.BASE))   # the control: the dump holds the lines
        self.assertEqual(self.code(moved), self.code(self.BASE))

    def test_a_changed_constant_opcode_nested_function_upvalue_or_parameter_differs(self):
        for name, old, new in (("constant", "'word'", "'ward'"), ("opcode", "f(a) .. 'word'", "f(a) + 'word'"),
                               ("nested constant", "x + 1", "x + 2"), ("nested opcode", "x + 1", "x * 1"),
                               ("nested upvalue", "return x + 1", "return a + 1"), ("parameter", "(a)", "(a, b)")):
            with self.subTest(name=name):
                changed = self.BASE.replace(old, new, 1)
                self.assertNotEqual(changed, self.BASE)
                self.assertNotEqual(self.code(changed), self.code(self.BASE))

    def test_every_kind_of_constant_is_read(self):
        # the constants as table fields, so each one is in the constant table and none in an instruction
        a = "return function() return {nil, false, true, 123456789012, 1.5, 'short', '" + "x" * 300 + "'} end"
        self.assertNotEqual(self.code(a), self.code(a.replace("1.5", "2.5")))
        self.assertNotEqual(self.code(a), self.code(a.replace("xx'", "xy'")))

    def test_a_dump_that_is_not_understood_raises(self):
        from gamelab.client.probe import HEADER, ProbeError, without_lines
        good = self.dump(self.BASE)
        without_lines(good)
        at = good.index(b"\x04\x85word")
        for name, bad in (("empty", b""), ("no dump", b"return 1"), ("version", good[:4] + b"\x53" + good[5:]),
                          ("number format", good[:len(HEADER) - 1] + b"\x00" + good[len(HEADER):]),
                          ("left over", good + b"\x80"), ("cut", good[:-1]), ("cut in the code", good[:60]),
                          ("constant type", good[:at] + b"\x05" + good[at + 1:]),
                          ("not stripped", self.dump(self.BASE, strip="false"))):
            with self.subTest(name=name), self.assertRaises(ProbeError):
                without_lines(bad)


def read_only():
    return [r for r in screens.ROWS if r.kind == "read-only"]


REVIEWED = screens.ROWS
# what the tests of a run send: five of the rows, so that a new review changes no count in them
RUN_ROWS = tuple(r for r in REVIEWED if r.action == "openPanel"
                 and r.module in ("dreamBoss", "tower", "idolTower", "gem", "localArena"))
ALL_GATES = frozenset(g for r in RUN_ROWS for g in r.gate)


class Selection(unittest.TestCase):
    """What a run sends and what it says about the rest: no pack, no session."""

    def setUp(self):
        self.uni = screens.universe(make_pool(extra=("getBag", "loadBag", "showBag", "listBag")))

        def row(action, n, **kw):
            return GOOD._replace(action=action, id=f"1001/{n}", body={action: {}}, **kw)
        self.rows = [GOOD, row("getBag", 10, text=True), row("loadBag", 11, kind="changes"),
                     row("showBag", 12, kind="unclear"), row("listBag", 13)]

    def select(self, **kw):
        kw = {"problems": (), **kw}
        send, left = snapshot.select(self.rows, self.uni, kw.pop("problems"), **kw)
        return [r.action for r in send], {k[1]: v for k, v in left.items()}

    def test_only_read_only_rows_are_sent_and_every_other_candidate_has_a_reason(self):
        self.assertEqual(self.select(), (["openPanel", "listBag"], {
            "getBag": "player text", "loadBag": "changes", "showBag": "unclear", "queryPage": "not reviewed"}))

    def test_a_text_row_is_left_out_without_with_messages(self):
        self.assertEqual(self.select(with_messages=True)[0], ["openPanel", "getBag", "listBag"])

    def test_a_row_refused_in_an_earlier_run_is_skipped(self):
        send, left = self.select(refused={("charms", "listBag"): {}})
        self.assertEqual((send, left["listBag"]), (["openPanel"], "refused earlier"))

    def test_a_stale_or_invalid_row_is_not_sent_and_is_counted(self):
        for kind in ("stale", "invalid"):
            send, left = self.select(problems=[screens.Problem(("charms", "listBag"), kind, "x")])
            self.assertEqual((send, left["listBag"]), (["openPanel"], "stale"))

    def test_only_names_the_rows_to_send(self):
        send, left = self.select(only={("charms", "listBag")})
        self.assertEqual((send, left["openPanel"]), (["listBag"], "not asked for"))

    def test_the_result_line_counts_every_candidate_once(self):
        rows, left = snapshot.select(self.rows, self.uni, ())
        out = mock.Mock(opened={("charms", "openPanel"): 1}, refused={}, closed=[("charms", "listBag")])
        done = snapshot.results(rows, left, out)
        self.assertEqual(set(done), set(screens.candidates(self.uni)))
        self.assertEqual(snapshot.fetched_line(done), "fetched 1 of 1 read-only requests of open features; not open 1, "
                         "changes 1, unclear 1, not reviewed 1, refused 0, player text 1")
        out.closed, out.refused = [], {("charms", "listBag"): 1002}
        self.assertIn("fetched 1 of 2 ", snapshot.fetched_line(snapshot.results(rows, left, out)))

    def test_open_gates_follow_the_login(self):
        # 1 in the login's list, 2 not in it, 3 unlocked by the client itself, 4 without a config row
        S = mock.Mock
        login = S(user=S(unlockedModules=[1], schedules=[
            S(id=7, openTs=10, closeTs=20), S(id=8, openTs=10, closeTs=0), S(id=9, openTs=30, closeTs=40)]))
        got = snapshot.open_gates(login, {"Module_A": 1, "Module_B": 2, "Module_C": 3, "Module_D": 4},
                                  {1: 2, 2: 2, 3: 9}, 9, {7: "Fair", 8: "Tower", 9: "Late"}, 20)
        self.assertEqual(got, {"Module_A", "Module_C", "Module_D", "ScheduleType_Tower"})   # 7 closes exactly now

    def test_the_help_of_diff_names_the_folder_of_the_live_runs(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            snapshot.main(["diff", "--help"])
        self.assertIn("WORK/snapshot/streams/", "".join(out.getvalue().split()))

    def pack(self, name, build=None):
        """A made-up decoded pack: a folder `name` with only a manifest."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / name
        folder.mkdir()
        (folder / "manifest.json").write_text(json.dumps({"entries": [], **({"build": build} if build else {})}), encoding="utf-8")
        return folder

    def test_the_number_of_a_pack_is_in_its_manifest_else_in_its_name(self):
        for name, build, want in (("igame", "hotupdate-200", "200"), ("igame", "hotupdate-200-0a1b2c3d", "200-0a1b2c3d"),
                                  ("igame-hotupdate-200", "hotupdate-200", "200"), ("igame-hotupdate-200", None, "200"),
                                  ("igame-hotupdate-200", "a build", "200"), ("200", None, "200"),
                                  ("igame-hotupdate-200-0a1b2c3d", None, "200-0a1b2c3d")):
            with self.subTest(name=name, build=build):
                self.assertEqual(snapshot.pack_number(self.pack(name, build)), want)

    def test_a_pack_whose_name_and_manifest_differ_or_that_is_mixed_is_refused(self):
        for name, build, why in (("igame-hotupdate-200", "hotupdate-300", "says another number"),
                                 ("igame-hotupdate-200", "hotupdate-200-0a1b2c3d", "says another number"),
                                 ("igame", "hotupdate-200+a build:3", "mixed"), ("igame", None, "no number"),
                                 ("igame", "a build", "no number")):
            with self.subTest(name=name, build=build), self.assertRaisesRegex(snapshot.PackError, why):
                snapshot.pack_number(self.pack(name, build))

    def test_a_pack_without_a_number_is_refused(self):
        self.assertEqual(snapshot.pack_number(Path("x/igame-hotupdate-1463096")), "1463096")
        for name in ("igame", "igame-hotupdate-", "igame-1463096"):
            with self.assertRaises(snapshot.PackError):
                snapshot.pack_number(Path("x") / name)

    def test_refused_lists_of_live_and_local_runs_are_apart(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "acct1" / "refused.json"
            snapshot.write_refused(path, False, {("gem", "openPanel"): {"code": 1}})
            self.assertEqual(snapshot.read_refused(path, True), {})
            snapshot.write_refused(path, True, {("tower", "openPanel"): {"code": 2}})
            self.assertEqual(snapshot.read_refused(path, False), {("gem", "openPanel"): {"code": 1}})


def diff_pool():
    """`t.User` {uid, items [Item {id, amount}], bag {uint32: Item}, last Item, name, days [uint32]}; `t.Old` is User
    before `name` existed."""
    from google.protobuf import descriptor_pb2, descriptor_pool
    F = descriptor_pb2.FieldDescriptorProto
    f = descriptor_pb2.FileDescriptorProto(name="d.proto", package="t", syntax="proto3")
    item = f.message_type.add(name="Item")
    for n, name in ((1, "id"), (2, "amount")):
        item.field.add(name=name, number=n, type=F.TYPE_UINT32, label=F.LABEL_OPTIONAL)
    for name in ("User", "Old"):
        m = f.message_type.add(name=name)
        m.field.add(name="uid", number=1, type=F.TYPE_INT64, label=F.LABEL_OPTIONAL)
        m.field.add(name="items", number=2, type=F.TYPE_MESSAGE, type_name=".t.Item", label=F.LABEL_REPEATED)
        entry = m.nested_type.add(name="BagEntry")
        entry.options.map_entry = True
        entry.field.add(name="key", number=1, type=F.TYPE_UINT32, label=F.LABEL_OPTIONAL)
        entry.field.add(name="value", number=2, type=F.TYPE_MESSAGE, type_name=".t.Item", label=F.LABEL_OPTIONAL)
        m.field.add(name="bag", number=3, type=F.TYPE_MESSAGE, type_name=f".t.{name}.BagEntry", label=F.LABEL_REPEATED)
        m.field.add(name="last", number=4, type=F.TYPE_MESSAGE, type_name=".t.Item", label=F.LABEL_OPTIONAL)
        if name == "User":
            m.field.add(name="name", number=5, type=F.TYPE_STRING, label=F.LABEL_OPTIONAL)
        m.field.add(name="days", number=6, type=F.TYPE_UINT32, label=F.LABEL_REPEATED)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(f)
    return pool


class Differences(unittest.TestCase):
    """The field paths of `diff`, on made-up messages."""

    def setUp(self):
        from google.protobuf import message_factory
        pool = diff_pool()
        self.User, self.Old = (message_factory.GetMessageClass(pool.FindMessageTypeByName(f"t.{n}")) for n in ("User", "Old"))

    def user(self, items=((1, 5), (2, 6)), cls=None, **kw):
        u = (cls or self.User)(uid=9, **{"days": [1, 2], **kw})
        for i, amount in items:
            u.items.add(id=i, amount=amount)
        u.bag[4].amount = 1
        return u

    def paths(self, a, b):
        return snapshot.differing(a, b)[0]

    def test_equal_logins_have_no_differing_path(self):
        self.assertEqual(snapshot.differing(self.user(), self.user()), ([], 7))   # uid, items ×3, bag ×2, days

    def test_an_added_repeated_entry(self):
        out = []
        a, b = mock.Mock(user=self.user(last={"id": 1})), mock.Mock(user=self.user(last={"id": 1}))
        b.user.items.add(id=3)
        got = snapshot.diff_logins(a, b, out=out.append)
        self.assertEqual(out, ["user field paths that differ: 2 of 9"])
        self.assertEqual(got, {"differ": ["items", "items.id"], "paths": 9})

    def test_a_changed_value_a_swap_a_map_key_and_an_unknown_field(self):
        a = self.user()
        self.assertEqual(self.paths(a, self.user(((1, 5), (2, 7)))), ["items.amount"])
        self.assertEqual(self.paths(a, self.user(((1, 6), (2, 5)))), ["items.amount"])         # the same values, swapped
        self.assertEqual(self.paths(self.user(((1, 5), (2, 0))), self.user(((1, 0), (2, 5)))), ["items.amount"])
        self.assertEqual(self.paths(a, self.user(days=[2, 1])), ["days"])
        b = self.user()
        del b.bag[4]
        b.bag[5].amount = 1
        self.assertEqual(self.paths(a, b), ["bag", "bag.amount"])
        self.assertEqual(self.paths(a, self.user(last={})), ["last"])                          # set but empty
        old = [self.Old.FromString(self.user(name=n).SerializeToString()) for n in ("x", "y")]
        self.assertEqual((self.paths(*old), self.paths(old[0], old[0])), (["#5"], []))

    def test_replies_are_compared_without_the_time_and_the_sequence_numbers(self):
        out = []
        a, b = self.user(), self.user(((1, 5),))
        got = snapshot.diff_replies({"1/1": [a, self.user()], "1/2": [a, b], "1/3": [a]}, {"1/2": "bag.open"}, out=out.append)
        self.assertEqual(out, ["bag.open: field paths that differ: 3 of 7", "rows whose second reply differs: 1 of 2"])
        self.assertEqual(got["differ"]["bag.open"]["differ"], ["items", "items.amount", "items.id"])
        self.assertEqual(snapshot.differing(a, b, skip=("items", "items.id", "items.amount")), ([], 4))


class FetchArguments(unittest.TestCase):
    """Exit 2 before a file or a socket."""

    def test_rejected(self):
        ok = ("--acct", "acct1", "--to", "127.0.0.1:9")
        for argv in (
            ("run", *ok, "--live"), ("run", "--acct", "acct1"),                        # both, neither
            ("run", "--acct", "acct1", "--to", "10.0.0.5:9"), ("run", "--acct", "acct1", "--to", "localhost:9"),
            ("run", "--acct", "acct1", "--to", "127.0.0.1"),
            ("run", "--to", "127.0.0.1:9"), ("run", "--live"), ("plan",),              # no --acct
            ("run", *ok, "--only", "gem.nothing"), ("plan", "--acct", "acct1", "--only", "gem"),
            ("run", *ok, "--only", "localArena.openPanel"),                            # an unclear row
            ("run", *ok, "--max-refusals", "11"), ("run", *ok, "--max-refusals", "-1"),
            ("run", *ok, "--pace", "1.9"), ("run", *ok, "--pace", "nan"),
            ("run", *ok, "--max-requests", "601"), ("run", *ok, "--max-requests", "0"),
        ):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), \
                    mock.patch.object(snapshot, "open_pack", side_effect=AssertionError("files")), \
                    mock.patch("tools.fetch_records.inputs", side_effect=AssertionError("files")), \
                    self.assertRaises(SystemExit) as e:
                snapshot.main(list(argv))
            self.assertEqual(e.exception.code, 2)

    def test_only_with_a_changes_row(self):
        with mock.patch.object(screens, "ROWS", (GOOD._replace(kind="changes"),)), self.assertRaises(SystemExit) as e, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            snapshot.main(["plan", "--acct", "acct1", "--only", "charms.openPanel"])
        self.assertEqual(e.exception.code, 2)
        self.assertIn("it is changes, not read-only", err.getvalue())


class OnThePack(unittest.TestCase):
    """The rows against the client's own Lua and schemas, offline."""

    @classmethod
    def setUpClass(cls):
        from gamelab.sim import host
        cls.enterClassContext(hot_update_pack())
        if not host.available():
            raise unittest.SkipTest("needs the decoded pack (tools.decode_pkg)")
        from gamelab.client.hosted import pool_from
        from gamelab.client.probe import Probe
        cls.pool = pool_from(host.igame_dir() / "Pb" / "igame.pbe")
        cls.probe = Probe(cls.pool)

    def setUp(self):
        self.enterContext(mock.patch.object(screens, "ROWS", RUN_ROWS))

    def test_each_read_only_row_emits_exactly_its_request_and_has_its_digest(self):
        rows = [r for r in REVIEWED if r.kind == "read-only"]
        same = 0
        for r in rows:
            with self.subTest(row=r.key):
                got = self.probe.emit(r.sender, r.args)
                self.assertEqual([(s.module, s.body) for s in got], [(r.module, r.body)])
                self.assertIn(got[0].how, ("Send", "SendAsync"))
                self.assertEqual(self.probe.digest((r.sender, *r.code)), r.digest)
                same += 1
        print(f"read-only rows whose client sender emits the row's request: {same} of {len(rows)}")

    def test_check_finds_no_stale_or_invalid_row(self):
        uni, out = screens.universe(self.pool), []
        self.assertEqual(snapshot.check(REVIEWED, uni, screens.gates(self.pool), self.probe, out=out.append), 0, out)

    def test_every_candidate_is_reviewed(self):
        uni = screens.universe(self.pool)
        self.assertEqual(sorted(set(screens.candidates(uni)) - {r.key for r in REVIEWED}), [])
        self.assertIn("; not reviewed 0; ", screens.summary(REVIEWED, uni, ()))

    def test_a_change_in_a_function_a_handler_calls_makes_the_row_stale(self):
        """The storing functions one level below the handlers are in the digest too."""
        lua = self.probe.lua
        for module, name in (("gem", "HeroGemModel._setHeroGemAmount"), ("dreamBoss", "DreamBossModel.SetCurrentBoss"),
                             ("idolTower", "IdolTowerModel.UpdateIdolTowerTrialBaseInfo"),
                             ("tower", "TowerModel.SetTowerSeasonType"), ("mall", "MallNet._unlock")):
            row = [r for r in REVIEWED if r.module == module]
            cls, fn = name.split(".")
            with self.subTest(name=name):
                self.assertEqual(screens.drift(row, self.probe), [])
                table = lua.eval(f"ed.{cls}")
                kept = table[fn]
                table[fn] = lua.eval("function(self) return self end")
                try:
                    self.assertEqual([p.kind for p in screens.drift(row, self.probe)], ["stale"])
                finally:
                    table[fn] = kept
                self.assertEqual(screens.drift(row, self.probe), [])

    def test_the_probe_sends_nothing_and_takes_no_other_transport(self):
        from gamelab.client.probe import Probe, ProbeError
        from gamelab.client.transport import MemoryTransport, TcpTransport
        self.probe.emit("HeroGemProxy.OpenPanel")
        self.assertEqual((self.probe.transport.sent, self.probe.transport.is_connected()), ([], False))

        class Other(MemoryTransport):
            pass
        for t in (TcpTransport.__new__(TcpTransport), Other(), object()):
            with self.assertRaises(ProbeError):
                Probe(self.pool, t)

    def test_a_sender_that_locks_itself_sends_again_on_the_next_probe(self):
        first = self.probe.emit("MallNet.ReqGoods")
        self.assertEqual([(s.module, s.body) for s in first], [("mall", {"openPanel": {}})])
        self.assertEqual(self.probe.emit("MallNet.ReqGoods"), first)

    def test_an_unknown_or_failing_sender_is_a_probe_error(self):
        from gamelab.client.probe import ProbeError
        for name in ("NoSuchProxy.OpenPanel", "HeroGemProxy.NoSuchFunction", "HeroGemProxy"):
            with self.subTest(name=name), self.assertRaises(ProbeError):
                self.probe.emit(name)
        self.probe.lua.execute("ed.ProbeTest = {Fail = function() error('x') end, Spin = function() while true do end end}")
        for name in ("ProbeTest.Fail", "ProbeTest.Spin"):
            with self.subTest(name=name), self.assertRaises(ProbeError):
                self.probe.emit(name)

    def test_holders_finds_the_whole_constant_only(self):
        self.probe.lua.execute("ed.ProbeHold = {A = function() return 'zzPanel' end, B = function() return 'zzPanels' end}")
        self.assertEqual(self.probe.holders(["zzPanel", "zzNone"]), {"zzPanel": ["ProbeHold.A"], "zzNone": []})

    # ---- SnapshotSession against a fake server in memory
    def session(self, rows=None, gates=ALL_GATES, **opts):
        from gamelab.client import session as sess
        from tests import test_client_session as tc
        now, kw = [0.0], {k: opts.pop(k) for k in ("twice", "max_refusals", "max_requests") if k in opts}

        def clock():
            now[0] += 0.05
            return now[0]
        t = snapshot_server()(clock, **opts)
        s = sess.SnapshotSession(t, tc.KEY, tc.SIGN_KEY, tc.CFG, tc.TEMPLATE, read_only() if rows is None else rows,
                                 gates_of=lambda login: gates, pool=self.pool, pace=2.0, clock=clock, expect_uid=None, **kw)
        return s, t

    def sent_rows(self, t):
        self.assertEqual([i for i, _ in t.seen[:2]], ["11/1", "11/12"][:len(t.seen)])
        return [i for i, _ in t.seen[2:]]

    IDS = ["1129/1", "1137/1", "1083/1", "1084/1"]

    def test_each_row_is_sent_once_in_order_with_an_empty_body(self):
        s, t = self.session()
        out = s.run()
        self.assertEqual((out.stop, self.sent_rows(t)), (None, self.IDS))
        self.assertTrue(all(p == b"" for _, p in t.seen[2:]))
        self.assertTrue(all(b - a >= 2.0 for a, b in zip(t.times, t.times[1:])), t.times)
        self.assertEqual((out.requests, out.opened), (6, {r.key: 1 for r in read_only()}))

    def test_twice_sends_each_row_twice(self):
        s, t = self.session(twice=True)
        out = s.run()
        self.assertEqual((self.sent_rows(t), set(out.opened.values())), (self.IDS * 2, {2}))

    def test_a_closed_gate_is_not_sent(self):
        s, t = self.session(gates=ALL_GATES - {"Module_Tower", "ScheduleType_IdolTower"})
        out = s.run()
        self.assertEqual((self.sent_rows(t), out.gates_read), (["1129/1", "1084/1"], True))
        self.assertEqual(out.closed, [("tower", "openPanel"), ("idolTower", "openPanel")])

    def test_a_refused_row_is_skipped_and_not_asked_again_in_the_second_pass(self):
        s, t = self.session(twice=True, refuse=("1137/1",))
        out = s.run()
        self.assertEqual((out.stop, out.refused), (None, {("tower", "openPanel"): 1009}))
        self.assertEqual(self.sent_rows(t), self.IDS + ["1129/1", "1083/1", "1084/1"])

    def test_the_third_refusal_stops_with_exit_3(self):
        for limit, sent_ in ((None, 3), (0, 1), (10, 4)):
            with self.subTest(limit=limit):
                s, t = self.session(refuse=self.IDS, **({} if limit is None else {"max_refusals": limit}))
                out = s.run()
                self.assertEqual(self.sent_rows(t), self.IDS[:sent_])
                self.assertEqual((out.stop, out.code), (None, 0) if limit == 10 else ("refusal", 3))

    def test_only_the_codes_of_a_closed_feature_are_skipped(self):
        from gamelab.client.session import FEATURE_CODES
        for code in FEATURE_CODES:
            with self.subTest(code=code):
                out = self.session(refuse=("1137/1",), error=code)[0].run()
                self.assertEqual((out.stop, out.refused), (None, {("tower", "openPanel"): code}))
        for code in (1002, 1005, 1017, 1012, 1013, 1016, 1029, 1035, 1036, 1053, 4010, 4013, 999999):
            with self.subTest(code=code):
                s, t = self.session(refuse=("1137/1",), error=code)
                out = s.run()
                self.assertEqual((out.stop, out.code, out.detail, out.refused), ("server", 15, f"code {code}", {}))
                self.assertEqual(self.sent_rows(t), self.IDS[:2])

    def test_the_skipped_codes_are_the_clients_and_it_goes_on_after_them(self):
        from gamelab.client.session import FEATURE_CODES
        names = self.pool.FindEnumTypeByName("errorx.Code").values_by_number
        self.assertEqual({c: names[c].name.removeprefix("Code_") for c in FEATURE_CODES}, FEATURE_CODES)
        kind = self.probe.lua.eval("function(c) return ed.lookupDataTable('ErrorCode', 'AlertType', c) end")
        self.assertLessEqual({kind(c) for c in FEATURE_CODES}, {"Tips"})
        self.assertEqual({kind(c) for c in (1002, 1012, 4010)}, {"Quit"})

    def test_a_push_that_wants_a_yidun_token_stops_the_run(self):
        s, t = self.session(yidun_push="1137/1")
        out = s.run()
        self.assertEqual((out.stop, out.code, self.sent_rows(t)), ("yidun", 7, self.IDS[:2]))

    def test_the_other_stop_rules_end_the_run_at_once(self):
        for opts, stop, code in (({"refuse": ("1137/1",), "error": 1018}, "signature", 4), ({"drop": "1137/1"}, "disconnect", 5),
                                 ({"control": "1137/1"}, "control", 6), ({"silent": "1137/1"}, "timeout", 8)):
            with self.subTest(stop=stop):
                s, t = self.session(**opts)
                out = s.run()
                self.assertEqual((out.stop, out.code, self.sent_rows(t)), (stop, code, self.IDS[:2]))
                self.assertEqual((list(out.opened), out.refused), ([("dreamBoss", "openPanel")], {}))
        s, t = self.session(yidun=True)
        out = s.run()
        self.assertEqual((out.stop, out.code, self.sent_rows(t), out.gates_read), ("yidun", 7, [], False))

    def test_a_request_that_is_no_row_is_refused_before_it_is_queued(self):
        from gamelab.client.session import Forbidden
        for r in screens.ROWS:
            if r.kind != "read-only":
                with self.assertRaises(Forbidden):
                    self.session(rows=[r])
        s, t = self.session()
        for module, body in (("gem", {"recycle": {}}), ("gem", {"openPanel": {}, "recycle": {}}), ("mall", {"openPanel": {}}),
                             ("gem", {})):
            with self.subTest(body=body), self.assertRaises(Forbidden):
                s._send(module, body, lambda d, c: None)
        self.assertEqual((t.sent, s.rpc._pending), ([], {}))
        s._send("gem", {"openPanel": {}}, lambda d, c: None)   # the control: an allowed one is queued
        self.assertEqual(len(s.rpc._pending), 1)

    # ---- the command, over a real socket to this machine
    def command(self, *argv, work, verify=False, **opts):
        """(exit code, stdout, stderr, IDs the server got) of `main(argv)` with `work` as the work folder. The pack's
        files are compared with its manifest only with `verify` (3 s a time, the same pack each time)."""
        from tests import test_client_session as tc
        from tools import fetch_records, packdiff
        out, err = io.StringIO(), io.StringIO()
        with LoopbackServer(opts) as server, mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(fetch_records, "PACE_FLOOR", 0.01), \
                contextlib.nullcontext() if verify else mock.patch.object(packdiff, "verify", lambda *a, **kw: Counter()), \
                mock.patch.object(fetch_records, "inputs", lambda need_keys: (tc.KEY, tc.SIGN_KEY, tc.CFG, [])), \
                mock.patch.object(fetch_records, "template", lambda *a, uid: tc.TEMPLATE), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            to = ("--to", f"127.0.0.1:{server.port}") if argv[0] == "run" else ()
            code = snapshot.main([*argv, "--acct", "acct1", "--pace", "0.01", *to])
        return code, out.getvalue(), err.getvalue(), [i for i in server.ids if i != "11/11"]

    def work(self):
        """A work folder with a made-up account and this pack."""
        from gamelab.sim import host
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        (work / "keys").mkdir()
        (work / "keys" / "acct1.uid").write_text("555000111\n", encoding="utf-8")
        (work / "igame").symlink_to(host.igame_dir())
        return work

    def test_run_over_loopback_keeps_the_replies_and_reports_every_candidate(self):
        work = self.work()
        code, out, err, ids = self.command("run", work=work)
        self.assertEqual((code, ids), (0, ["11/1", "11/12", *self.IDS]), err)
        self.assertRegex(out.splitlines()[0], r"^pack \d+(-[0-9a-f]{8})?$")
        self.assertIn("fetched 4 of 4 read-only requests of open features; not open 0, changes 0, unclear 1, not reviewed ", out)
        self.assertIn("stopped: no, finished", out)
        folder, = (work / "snapshot" / "local").iterdir()   # a local server's replies: where no other tool looks
        self.assertFalse((work / "modes").exists())
        self.assertEqual(len(list(folder.glob("*_dn.bin"))), 1)
        report = json.loads((work / "snapshot" / "acct1" / f"{folder.name}.json").read_text(encoding="utf-8"))
        self.assertEqual(report["rows"]["gem.openPanel"], {"result": "fetched", "opened": 1})
        self.assertEqual(len(report["rows"]), len(screens.candidates(screens.universe(self.pool))))
        self.assertFalse((work / "snapshot" / "acct1" / "refused.json").exists())

    def test_a_row_refused_once_waits_for_retry_refused(self):
        work = self.work()
        code, out, _, _ = self.command("run", work=work, refuse=("1084/1",))
        self.assertEqual(code, 0)
        self.assertIn("fetched 3 of 4 ", out)
        code, out, _, ids = self.command("run", work=work)
        self.assertEqual((code, ids[2:]), (0, self.IDS[:3]))
        self.assertIn("refused earlier 1", out)
        code, out, _, ids = self.command("run", "--retry-refused", work=work)
        self.assertEqual((code, ids[2:]), (0, self.IDS))
        code, out, _, ids = self.command("run", work=work)   # it answered: off the list
        self.assertEqual(ids[2:], self.IDS)

    def test_a_server_error_leaves_no_row_in_the_refused_list(self):
        work = self.work()
        code, out, _, ids = self.command("run", work=work, refuse=("1137/1",), error=1005)
        self.assertEqual((code, ids[2:]), (15, self.IDS[:2]))
        self.assertIn("stopped: server (code 1005)", out)
        self.assertFalse((work / "snapshot" / "acct1" / "refused.json").exists())

    def test_the_gates_come_from_the_login(self):
        code, out, _, ids = self.command("run", work=self.work(), modules=("Module_Gem",), schedule=False)
        self.assertEqual((code, ids[2:]), (0, ["1084/1"]))
        self.assertIn("fetched 1 of 1 read-only requests of open features; not open 3,", out)

    def test_a_stale_row_is_not_sent_and_is_counted(self):
        rows = tuple(r._replace(digest="0" * 16) if r.module == "gem" else r for r in screens.ROWS)
        with mock.patch.object(screens, "ROWS", rows):
            code, out, _, ids = self.command("run", work=self.work())
        self.assertEqual((code, ids[2:]), (0, self.IDS[:3]))
        self.assertIn("rows: 3 read-only", out)
        self.assertIn("stale 1", out)

    def test_plan_prints_the_count_and_a_budget_under_it_is_exit_2(self):
        work = self.work()
        code, out, _, ids = self.command("plan", work=work)
        self.assertEqual((code, ids), (0, []))
        self.assertIn("rows: 4 read-only; requests: at most 6; at 0.01 s: ", out)
        self.assertIn("at most 10;", self.command("plan", "--twice", work=work)[1])
        for cmd in ("plan", "run"):
            code, _, err, ids = self.command(cmd, "--max-requests", "5", work=work)
            self.assertEqual((code, ids), (2, []), err)
        self.assertEqual(self.command("run", "--max-requests", "6", work=work)[0], 0)

    def test_nothing_to_send_makes_no_login(self):
        rows = tuple(r._replace(digest="0" * 16) for r in screens.ROWS)
        with mock.patch.object(screens, "ROWS", rows):
            code, out, _, ids = self.command("run", work=self.work())
        self.assertEqual((code, ids), (0, []))
        self.assertIn("nothing to send: no login", out)

    def test_an_empty_session_folder_is_removed(self):
        import socket
        work = self.work()
        with socket.socket() as s:   # a port nobody listens on
            s.bind(("127.0.0.1", 0))
            closed = s.getsockname()[1]
        with mock.patch.object(LoopbackServer, "port", closed):
            code, out, _, ids = self.command("run", work=work)
        self.assertEqual((code, ids), (5, []))
        self.assertEqual(list((work / "snapshot" / "local").iterdir()), [])

    def test_a_mixed_pack_is_refused_before_a_login(self):
        import shutil
        from gamelab.sim import host
        work = self.work()
        pack = work / "pack"
        shutil.copytree(host.igame_dir(), pack)
        (work / "igame").unlink()
        (work / "igame").symlink_to(pack)
        self.assertEqual(self.command("plan", work=work, verify=True)[0], 0)   # the control: the same files are one pack
        with open(pack / "Pb" / "igame.pbe", "ab") as f:
            f.write(b"\0")
        for cmd in ("plan", "run"):
            code, _, err, ids = self.command(cmd, work=work, verify=True)
            self.assertEqual((code, ids), (1, []))
            self.assertIn(f"pack {snapshot.pack_number(pack)} is mixed: 1 files differ from its manifest", err)

    def test_a_file_outside_the_manifest_or_changed_in_a_left_out_class_refuses_the_pack(self):
        from gamelab import packscope
        from tools import packdiff
        entries = packdiff.entries_of(self.work())
        left = next(n for n, _ in entries if packscope.left_out(n))
        for what, given in (("control", entries), ("1 not in it", [e for e in entries if e[0] != left]),
                            ("1 files differ", [(n, "0" * 64 if n == left else sha) for n, sha in entries])):
            with self.subTest(what=what), mock.patch.object(packdiff, "entries_of", lambda folder, given=given: given):
                code, _, err, ids = self.command("plan", work=self.work(), verify=True)
                self.assertEqual((code, ids), (0 if what == "control" else 1, []))
                if code:
                    self.assertIn(what, err)

    def test_a_process_that_read_another_packs_schemas_is_refused(self):
        from gamelab.sim import host
        other = mock.Mock(return_value=[], __wrapped__=host._files.__wrapped__)
        with mock.patch.object(host, "_files", other):
            code, _, err, ids = self.command("plan", work=self.work())
        self.assertEqual((code, ids), (1, []))
        self.assertIn("has read the schemas of another pack", err)

    def diff(self, *argv, work):
        from tests import test_client_session as tc
        from gamelab.server import codec
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(codec, "request_key", lambda: tc.KEY), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = snapshot.main(["diff", *map(str, argv)])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def sessions(self, work):
        return sorted((work / "snapshot" / "local").iterdir(), key=lambda p: p.stat().st_mtime_ns)

    def test_diff_of_two_runs(self):
        work = self.work()
        for opts in ({}, {}, {"modules": ("Module_Gem",)}, {"uid": 77}):
            self.assertEqual(self.command("run", "--only", "gem.openPanel", work=work, **opts)[0], 0)
        a, same, fewer, other = self.sessions(work)
        code, out, err = self.diff(a, same, work=work)
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"^user field paths that differ: 0 of \d+\n")
        code, out, _ = self.diff(f"WORK/snapshot/local/{a.name}", fewer, work=work)
        self.assertRegex(out, r"^user field paths that differ: 1 of \d+\n")
        got = json.loads((work / "snapshot" / f"diff-{a.name}-{fewer.name}.json").read_text(encoding="utf-8"))
        self.assertEqual((got["differ"], got["verdict"]), (["unlockedModules"], "changed"))
        code, out, err = self.diff(a, other, work=work)
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn("77", err)
        empty = work / "snapshot" / "local" / "empty"
        empty.mkdir()
        self.assertEqual(self.diff(a, empty, work=work)[0], 1)            # no login
        for argv in ((a,), (a, same, fewer), ("--replies", a, same), (a, work / "none")):
            self.assertEqual(self.diff(*argv, work=work)[0], 2, argv)
        self.assertEqual(self.diff("--replies", a, work=work)[0], 1)      # nothing was opened twice

    def test_a_mark_that_disappears_between_two_logins_is_named_and_the_verdict_is_changed(self):
        work = self.work()
        both = [("FlagType_Friend_Apply", 0), ("FlagType_Friend_Gift", 987654)]
        for flags in (both, both, both[1:]):
            self.assertEqual(self.command("run", "--only", "gem.openPanel", work=work, flags=flags)[0], 0)
        a, same, fewer = self.sessions(work)
        code, out, err = self.diff(a, same, work=work)
        self.assertEqual(code, 0, err)
        self.assertIn("marks gone: 0\nmarks new: 0\nmarks compared: 2 and 2; popup flags: not compared\nverdict: unchanged\n", out)
        code, out, _ = self.diff(a, fewer, work=work)
        self.assertIn("marks gone: 1, FlagType_Friend_Apply 1\nmarks new: 0\n", out)
        self.assertIn("verdict: changed\n", out)
        text = (work / "snapshot" / f"diff-{a.name}-{fewer.name}.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(text)["marks"]["gone"], {"FlagType_Friend_Apply": 1})
        self.assertNotIn("987654", out + text)

    def test_marks_are_told_apart_by_id_and_popup_flags_come_from_the_portal(self):
        from google.protobuf import message_factory
        cls = message_factory.GetMessageClass(self.pool.FindMessageTypeByName("cs.Dn"))
        shown, seen, other = cls(), cls(), cls()
        shown.portal.openPanel.guildVS.popupPioneerResult = True
        seen.portal.openPanel.guildVS.SetInParent()
        other.portal.openPanel.tower.SetInParent()
        popups = [snapshot.popup_marks({"1099/1": [dn]}) for dn in (shown, seen, other)]
        self.assertEqual(popups, [{("guildVS.popupPioneerResult", 0)}, set(), None])
        self.assertIsNone(snapshot.popup_marks({}))
        out = []
        got = snapshot.diff_marks({("x", 1), ("y", 1)}, {("x", 2), ("y", 1)}, popups[:2], out=out.append)
        self.assertEqual((got["gone"], got["new"]), ({"guildVS.popupPioneerResult": 1, "x": 1}, {"x": 1}))
        self.assertIn("popup flags: compared", out[-1])
        self.assertEqual(snapshot.diff_marks({("y", 1)}, {("y", 1)}, popups[1:], out=out.append)["gone"], {})

    def test_diff_replies_of_a_run_with_twice(self):
        work = self.work()
        self.assertEqual(self.command("run", "--twice", work=work, second={"1084/1": 1})[0], 0)
        folder, = self.sessions(work)
        code, out, err = self.diff("--replies", folder, work=work)
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"gem\.openPanel: field paths that differ: \d of \d\nrows whose second reply differs: 1 of 4\n")
        got = json.loads((work / "snapshot" / f"replies-{folder.name}.json").read_text(encoding="utf-8"))
        self.assertEqual(got["differ"]["gem.openPanel"]["differ"], ["gem.openPanel.heroGems", "gem.openPanel.heroGems.heroID"])

    def test_a_live_runs_folder_never_travels_to_the_pc(self):
        from tools import accounts, fetch_records
        work, seen = self.work(), []
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(fetch_records, "inputs", lambda need_keys: (b"", b"", {}, [])), \
                mock.patch.object(snapshot, "run", lambda *a, **kw: seen.append(a[-2]) or 0), \
                mock.patch.object(accounts, "live_guard", contextlib.nullcontext):
            self.assertEqual(snapshot.main(["run", "--live", "--acct", "acct1"]), 0)
        folder, = (p.relative_to(work.resolve()).as_posix() for p in seen)
        self.assertEqual(folder, "snapshot/streams")
        with mock.patch.object(sys, "path", [str(REPO_ROOT / "scripts"), *sys.path]):
            import pc
            import pc_remote
        name = "fetch-20270101-000000/000_10.0.0.2.5000-203.0.113.5.443_dn.bin"
        for top in pc_remote.WORK_FOLDERS:
            rel = f"{top}/{folder}/{name}"
            self.assertFalse(pc_remote.allowed(rel))   # whatever a scope or `--needs` asks for
            self.assertTrue(pc_remote.allowed(f"{top}/modes/state/{name}"))   # the control
            for scope, patterns in pc.SCOPES.items():
                self.assertFalse(pc_remote.in_scope(rel, patterns), scope)
        self.assertTrue(pc_remote.in_scope(f"afk-work/modes/state/{name}", pc.SCOPES["sim"]))   # the control

    def test_a_live_folder_is_no_default_of_the_readers_and_can_be_named(self):
        from tools import lineup, modes
        with tempfile.TemporaryDirectory() as d:
            capture, session = Path(d) / "captures" / "streams" / "c", Path(d) / "snapshot" / "streams" / "fetch-a"
            for folder in (capture, session):
                folder.mkdir(parents=True)
                (folder / "000_10.0.0.2.5000-203.0.113.5.443_dn.bin").write_bytes(b"")
            self.assertEqual((lineup.account_folders([capture]), modes.default_state([capture])), ([], []))
            self.assertEqual(lineup.account_folders([capture], [str(session)]), [session])

    def test_prove_counts_the_requests_and_a_mismatch_is_exit_1(self):
        from tests import test_client_session as tc
        from tools import fetch_records
        work = self.work()
        self.assertEqual(self.command("run", work=work)[0], 0)
        folder, = self.sessions(work)
        capture = work / "captures" / "streams" / "android-x"
        capture.mkdir(parents=True)
        for f in folder.iterdir():   # the same bytes under an official-looking address
            (capture / f.name.replace("127.0.0.1.", "203.0.113.5.")).write_bytes(f.read_bytes())

        def prove(cfg, *argv):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}), \
                    mock.patch.object(fetch_records, "inputs", lambda need_keys: (tc.KEY, tc.SIGN_KEY, cfg, [capture])), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return snapshot.main(["prove", *argv]), out.getvalue(), err.getvalue()
        for argv in ((), ("--pack", str(work))):
            code, out, err = prove(tc.CFG, *argv)
            self.assertEqual(code, 0, out + err)
            self.assertIn("proved: 6 of 6 requests byte-equal, mismatches 0", out)
        unsigned = {**tc.CFG, "protoFilter": {**tc.CFG["protoFilter"], "signProto": ["conn.sdkLogin"]}}
        code, out, _ = prove(unsigned)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"proved: 5 of 6 requests byte-equal, mismatches [1-9]")
        self.assertIn("login pairs: captures 0 of 1, fetch sessions 0 of 0\n", out)
        cut = work / "records" / "sessions" / "cut"   # a session that broke off after the platform login was sent
        cut.mkdir(parents=True)
        for f in capture.iterdir():
            data = f.read_bytes()
            (cut / f.name).write_bytes(data[:4 + int.from_bytes(data[:4], "big")] if f.name.endswith("_up.bin") else b"")
        code, out, _ = prove(tc.CFG)
        self.assertEqual(code, 0)
        self.assertIn("login pairs: captures 1 of 1, fetch sessions 0 of 1\n", out)
        self.assertIn("requests not sent: captures 0, fetch sessions 0; down streams that ended early: captures 0, "
                      "fetch sessions 0\n", out)
        for f in capture.iterdir():   # the logins and the rows went out, no reply was written
            (cut / f.name).write_bytes(f.read_bytes() if f.name.endswith("_up.bin") else b"")
        out = prove(tc.CFG)[1]
        self.assertRegex(out, r"requests not sent: captures 0, fetch sessions [1-9]\d*; "
                              r"down streams that ended early: captures 0, fetch sessions [1-9]")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            snapshot.main(["prove", "--pack", str(work / "keys")])
        self.assertEqual(e.exception.code, 2)

    def test_a_live_run_is_guarded_and_never_reaches_a_socket_when_refused(self):
        from tools import accounts, fetch_records
        work = self.work()
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(fetch_records, "inputs", lambda need_keys: (b"", b"", {}, [])), \
                mock.patch.object(fetch_records, "make_transport", side_effect=AssertionError("socket")), \
                mock.patch.object(accounts, "live_guard", side_effect=accounts.GuardError("held")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(snapshot.main(["run", "--live", "--acct", "acct1"]), 14)


def snapshot_server():
    from tests import test_client_session as tc

    class SnapshotServer(tc.FakeServer):
        """Answers the logins and the rows. Options: `refuse` (IDs) with `error` (the code), `drop` / `control` /
        `silent` (one ID each), `yidun`; `modules` (gate names in the login) and `schedule` (IdolTower's); `uid`;
        `flags` [(type name, id)]: the login's marks;
        `second` {ID: heroID}: that request's second reply holds one hero (field 1 of the body, its field 1)."""

        def answer(self, req):
            from gamelab.server import codec
            o, id_ = self.opts, req["id"]
            if id_ == "11/12":
                self.login(req)
            elif id_.startswith("11/"):
                super().answer(req)
            elif id_ in o.get("refuse", ()):
                self.svr += 1
                self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, o.get("error", 1009)))
            elif id_ == o.get("drop"):
                self.queue.append("close")
            elif id_ == o.get("control"):
                self.queue.append(bytes([0x0C]) + b"bye")
            elif id_ != o.get("silent"):
                self.times_asked = Counter(getattr(self, "times_asked", {}))
                self.times_asked[id_] += 1
                hero = o.get("second", {}).get(id_) if self.times_asked[id_] == 2 else None
                self.reply(id_, wire.f_bytes(1, wire.f_varint(1, hero)) if hero else b"", req, None)

        def login(self, req):
            from google.protobuf import message_factory
            from gamelab.sim import host
            pool, o = host.pool(), self.opts
            m = message_factory.GetMessageClass(pool.FindMessageTypeByName("conn.Dn_Login"))(
                startCliSeq=500, needReportYiDunToken=o.get("yidun", False))
            m.user.uid = o.get("uid", tc.LOGIN_UID)
            names = pool.FindEnumTypeByName("enumx.Module").values_by_name
            for g in o.get("modules", [g for g in ALL_GATES if g.startswith("Module_")]):
                m.user.unlockedModules.append(names[g].number)
            if o.get("schedule", True):
                m.user.schedules.add(id=idol_schedule(), openTs=1)
            types = pool.FindEnumTypeByName("enumx.FlagType").values_by_name
            for kind, i in o.get("flags", ()):
                key = m.user.flags.add().key
                key.type, key.id = types[kind].number, i
            self.reply("11/12", m.SerializeToString(), req, tc.ITOKEN)
    return SnapshotServer


@functools.lru_cache(maxsize=1)
def idol_schedule():
    """The id of a `Schedule` row of type IdolTower, from the pack's own table."""
    from gamelab.sim import host
    from tools import info
    lua = host.new_runtime()
    host.load(lua)
    return min(i for i, t in info.schedule_types(lua, host.pool()).items() if t == "IdolTower")


class LoopbackServer:
    """`snapshot_server()` behind a real socket on 127.0.0.1, for one connection."""

    port = None

    def __init__(self, opts):
        import socket
        self.opts, self.ids = opts, []
        self._listen = socket.create_server(("127.0.0.1", 0))
        if type(self).port is None:
            self.port = self._listen.getsockname()[1]

    def __enter__(self):
        import threading
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        import socket
        with contextlib.suppress(OSError):
            self._listen.shutdown(socket.SHUT_RDWR)
        self._listen.close()
        self._thread.join(10)

    def _serve(self):
        from gamelab.framing import Framing
        from gamelab.server import codec
        from tests import test_client_session as tc
        try:
            conn, _ = self._listen.accept()
        except OSError:
            return
        server, framing = snapshot_server()(lambda: 0.0, **self.opts), Framing("len:u32be")
        with conn, contextlib.suppress(OSError):
            while data := conn.recv(65536):
                for _, body in framing.feed(data):
                    req = codec.decode_request(body, tc.KEY)
                    self.ids.append(req["id"])
                    server.answer(req)
                while server.queue:
                    item = server.queue.pop(0)
                    if item == "close":
                        return
                    conn.sendall(len(item).to_bytes(4, "big") + item)


if __name__ == "__main__":
    unittest.main()
