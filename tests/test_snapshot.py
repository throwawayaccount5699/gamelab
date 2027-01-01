"""OPT-72: the reviewed read requests of an account snapshot, against a synthetic schema set and, when the pack is in
the work folder, against the client's own Lua. Nothing here sends anything."""
import contextlib
import functools
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab import wire
from gamelab.client import screens
from gamelab.client.readings import replies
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

    def test_a_row_that_changed_an_account_is_skipped_whatever_was_asked(self):
        key = "charms", "listBag"
        for kw in ({}, {"only": {key}}, {"earlier": {key}}, {"with_messages": True}):
            with self.subTest(**kw):
                send, left = self.select(changed={key}, **kw)
                self.assertEqual(("listBag" in send, left["listBag"]), (False, "changed the account"))

    def test_a_row_of_a_left_out_group_is_not_sent_and_has_its_group_as_the_reason(self):
        send, left = self.select(left_groups={("charms", "listBag"): replies.MARK})
        self.assertEqual((send, left["listBag"]), (["openPanel"], "mark not cleared"))

    def test_both_tools_take_the_same_options(self):
        from tools import scrape
        for tool in (snapshot, scrape):
            for given, want in (([], set()), (["--with-few"], {replies.FEW}), (["--with-marks"], {replies.MARK}),
                                (["--with-unseen"], {replies.NO_REPLY}),
                                (["--with-few", "--with-marks", "--with-unseen"], {replies.FEW, replies.MARK, replies.NO_REPLY})):
                with self.subTest(tool=tool.__name__, given=given), mock.patch.object(tool, "fetch_command") as go:
                    tool.main(["plan", "--acct", "acct1", *given])
                    self.assertEqual(set(replies.OPTIONS) - replies.off(go.call_args.args[1]), want)

    def test_a_stale_or_invalid_row_is_not_sent_and_is_counted(self):
        for kind in ("stale", "invalid"):
            send, left = self.select(problems=[screens.Problem(("charms", "listBag"), kind, "x")])
            self.assertEqual((send, left["listBag"]), (["openPanel"], "stale"))

    def test_only_names_the_rows_to_send(self):
        send, left = self.select(only={("charms", "listBag")})
        self.assertEqual((send, left["openPanel"]), (["listBag"], "not asked for"))

    def test_the_result_line_counts_every_candidate_once(self):
        rows, left = snapshot.select(self.rows, self.uni, ())
        out = mock.Mock(opened={("charms", "openPanel"): 1}, refused={}, changed=set(), closed=[("charms", "listBag")])
        done = snapshot.results(rows, left, out)
        self.assertEqual(set(done), set(screens.candidates(self.uni)))
        self.assertEqual(snapshot.fetched_line(done), "fetched 1 of 1 read-only requests of open features; not open 1, "
                         "changes 1, unclear 1, not reviewed 1, refused 0, player text 1")
        out.closed, out.refused = [], {("charms", "listBag"): 1002}
        self.assertIn("fetched 1 of 2 ", snapshot.fetched_line(snapshot.results(rows, left, out)))

    def test_a_run_is_finished_only_when_nothing_that_can_be_read_is_left_out(self):
        ended = mock.Mock(stop=None, detail=None)
        line = lambda **kw: snapshot.stopped_line(ended, kw)   # noqa: E731
        self.assertEqual(line(a="fetched", b="fetched earlier"), "stopped: no; finished: read 2, nothing left out")
        done = {"a": "fetched", "b": "not open", "c": "changes", "d": "changes"}
        self.assertEqual(line(**done), "stopped: no; finished: read 1; left out: changes 2, not open 1")
        for why in ("unclear", "not reviewed", "stale", "not reached", "refused", "refused earlier", "player text", "not asked for"):
            with self.subTest(why=why):
                got = line(**done, x=why, y=why)
                self.assertIn("; not finished: read 1; left out: ", got)
                self.assertIn(f"{why} 2", got)
        self.assertEqual(snapshot.stopped_line(mock.Mock(stop="server", detail="code 1005"), done), "stopped: server (code 1005)")
        self.assertEqual(snapshot.stopped_line(mock.Mock(stop="timeout", detail=None), done), "stopped: timeout")

    def test_the_next_run_goes_on_only_from_a_stopped_run_of_the_same_kind(self):
        hour, now = 3600, 10 ** 9
        base = {"pack": "7", "live": True, "stop": "server", "at": now - hour, "since": now - 2 * hour, "rows": {
            "a.x": {"result": "fetched"}, "b.x": {"result": "fetched earlier"}, "c.x": {"result": "not reached"},
            "d.x": {"result": "refused"}, "e.x": {"result": "refused earlier"}}, "refused": ["d.x"]}
        goes = snapshot.Before({("a", "x"), ("b", "x")}, {("d", "x")}, now - 2 * hour)
        cases = (("stopped", {}, True), ("ended", {"stop": None}, False), ("another pack", {"pack": "8"}, False),
                 ("local", {"live": False}, False), ("too old", {"since": now - 6 * hour}, False), ("--only", {"since": None}, False))
        for name, change, goes_on in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                (Path(d) / "fetch-1.json").write_text(json.dumps({**base, **change}), encoding="utf-8")
                self.assertEqual(snapshot.before_a_stop(Path(d), True, "7", now), goes if goes_on else snapshot.Before())
        with tempfile.TemporaryDirectory() as d:   # a newer run that ended closes the chain; reports of older versions have no time
            old = {k: v for k, v in base.items() if k not in ("at", "since")}
            for name, report in (("1", base), ("2", {**base, "stop": None, "at": now}), ("3", old)):
                (Path(d) / f"fetch-{name}.json").write_text(json.dumps(report), encoding="utf-8")
            self.assertEqual(snapshot.before_a_stop(Path(d), True, "7", now), snapshot.Before())

    def test_a_refused_row_is_asked_again_after_24_hours_unless_its_feature_is_closed(self):
        day, now = 24 * 3600, 10 ** 9
        refused = {"young": {"code": 5001, "at": now - day + 1}, "old": {"code": 5001, "at": now - day},
                   "closed": {"code": 82002, "at": 0}, "closed, no time": {"code": 1009}}
        self.assertEqual(set(snapshot.left_out(refused, now)), {"young", "closed", "closed, no time"})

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
            ("run", *ok, "--max-refusals", "51"), ("run", *ok, "--max-refusals", "-1"),
            ("run", *ok, "--max-refused", "101"), ("run", *ok, "--max-refused", "-1"),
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


class ImportOrder(unittest.TestCase):
    def test_every_client_module_can_be_imported_while_a_test_has_other_rows(self):
        """A test that swaps `screens.ROWS` may be the first to import a module that builds its own rows from the table."""
        code = ("import importlib, pkgutil\n"
                "from gamelab import client\n"
                "from gamelab.client import screens\n"
                "screens.ROWS, bad = (), []\n"
                "names = [m.name for m in pkgutil.walk_packages(client.__path__, 'gamelab.client.')]\n"
                "assert 'gamelab.client.own' in names\n"
                "for name in names:\n"
                "    try:\n"
                "        importlib.import_module(name)\n"
                "    except (KeyError, StopIteration) as e:\n"
                "        bad.append(f'{name}: {e!r}')\n"
                "print('; '.join(bad))\n")
        r = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""), r.stderr)


@contextlib.contextmanager
def pack_of_the_rows():
    """`hot_update_pack` whatever GAMELAB_WORK_DIR says: the rows are reviewed against that pack, and a command switches
    to it only when the variable is unset, so on the plain work folder they would meet the older pack. Skips when the
    variable is set and no hot-update pack lies beside the folder it names."""
    from gamelab.paths import hotupdate_work_dir
    with mock.patch.dict("os.environ"):
        if os.environ.get("GAMELAB_WORK_DIR"):
            hot = hotupdate_work_dir()
            if not hot.is_dir():
                raise unittest.SkipTest("GAMELAB_WORK_DIR names a folder without the hot-update pack beside it, which the "
                                        "reviewed rows need: unset it")
            os.environ["GAMELAB_WORK_DIR"] = str(hot)
        with hot_update_pack():
            yield


class PackOfTheRows(unittest.TestCase):
    """`pack_of_the_rows` on made-up folders: no pack is read."""

    def chosen(self, value, hot=True):
        """The folder in use inside `pack_of_the_rows` with the variable on `value`, below a folder of its own."""
        with tempfile.TemporaryDirectory() as t:
            root = Path(t).resolve()
            for name in ("afk-work", *(["afk-work-hotupdate"] if hot else [])):
                (root / name).mkdir()
            with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(root / value)}):
                with pack_of_the_rows():
                    inside = Path(os.environ["GAMELAB_WORK_DIR"]).name
                self.assertEqual(os.environ["GAMELAB_WORK_DIR"], str(root / value))
            return inside

    def test_it_is_the_hot_update_pack_whatever_the_variable_says(self):
        for value in ("afk-work", "afk-work-hotupdate"):
            with self.subTest(value=value):
                self.assertEqual(self.chosen(value), "afk-work-hotupdate")

    def test_without_that_pack_a_set_variable_skips_with_its_name(self):
        with self.assertRaisesRegex(unittest.SkipTest, "^GAMELAB_WORK_DIR .*hot-update pack"):
            self.chosen("afk-work", hot=False)


class OnThePack(unittest.TestCase):
    """The rows against the client's own Lua and schemas, offline."""

    @classmethod
    def setUpClass(cls):
        from gamelab.sim import host
        cls.enterClassContext(pack_of_the_rows())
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
        now, kw = [0.0], {k: opts.pop(k) for k in ("twice", "max_refusals", "max_requests", "max_refused", "refused_before", "skip", "expect_uid") if k in opts}

        def clock():
            now[0] += 0.05
            return now[0]
        t = snapshot_server()(clock, **opts)
        s = sess.SnapshotSession(t, tc.KEY, tc.SIGN_KEY, tc.CFG, tc.TEMPLATE, read_only() if rows is None else rows,
                                 gates_of=lambda login: gates, pool=self.pool, pace=2.0, clock=clock, **{"expect_uid": None, **kw})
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

    def many(self, refused):
        """(rows, their IDs, the IDs to refuse): one reviewed read-only row per letter of `refused`, `x` is refused."""
        rows = [r for r in REVIEWED if r.kind == "read-only"][:len(refused)]
        self.assertEqual(len(rows), len(refused))
        return rows, [r.id for r in rows], tuple(r.id for r, c in zip(rows, refused) if c == "x")

    def test_the_eleventh_refusal_in_a_row_stops_with_exit_3(self):
        for refused, limit, sent_ in (("x" * 10, None, None), ("x" * 11 + ".", None, 11), ("x" * 9 + "." + "x" * 9, None, None),
                                      ("x" * 10 + "." + "x" * 11 + ".", None, 22), (".x.", 0, 2), ("x" * 3, 2, 3)):
            with self.subTest(refused=refused, limit=limit):
                rows, ids, refuse = self.many(refused)
                s, t = self.session(rows, gates={g for r in rows for g in r.gate}, refuse=refuse,
                                    **({} if limit is None else {"max_refusals": limit}))
                out = s.run()
                self.assertEqual(self.sent_rows(t), ids[:sent_])
                self.assertEqual((out.stop, out.code), (None, 0) if sent_ is None else ("refusal", 3))

    def code_of(self, name):
        return self.pool.FindEnumTypeByName("errorx.Code").values_by_name[name].number

    def codes(self):
        from gamelab.client.session import skip_codes
        return skip_codes(self.probe.lua, self.pool)

    def table(self):
        """{code: (name, AlertType, note and text)} of the pack's `ErrorCode` table."""
        names = {v.number: v.name for v in self.pool.FindEnumTypeByName("errorx.Code").values}
        rows = self.probe.lua.execute("""
            local o = {}
            for id, r in pairs(ed.getDataTable('ErrorCode')) do
                o[#o + 1] = {id, r.AlertType, tostring(r.CodeNote) .. tostring(r.DisplayText and _T(r.DisplayText))}
            end
            return o""")
        return {int(r[1]): (names.get(int(r[1]), ""), r[2], r[3]) for r in rows.values()}

    # what a skipped code may never be about: words in the names, and in the table's notes (server, account, login, rate, ban)
    FAULTS = (r"Svr|Server|Login|Account|Role|Ban|Kick|Freq|Rate[A-Z]|Limit|Token|Session|Auth|SignCheck|Cheat|User|U[Ii][Dd]|SDK|"
              r"Rpc|Gterm|Aoi|^DB|^K[Vv]|Http|Redis|Time[Oo]ut|Deadline|Unknown|Panic|Transfer|Version")
    NOTES = "\u670d\u52a1\u5668|\u8d26\u53f7|\u5e10\u53f7|\u767b\u5f55|\u767b\u9646|\u9891\u7387|\u5c01\u7981"

    def test_no_skipped_code_speaks_about_the_server_the_login_or_the_account(self):
        from gamelab.client.session import FEATURE_CODES, SKIP_CODES
        table, codes = self.table(), self.codes()
        self.assertEqual((len(codes), {table[c][0] for c in codes}), (len(SKIP_CODES), set(SKIP_CODES)))
        self.assertTrue(all(SKIP_CODES.values()))
        self.assertGreaterEqual(min(codes), 5000)
        for code in codes | set(FEATURE_CODES):
            name, alert, note = table[code]
            with self.subTest(name=name):
                self.assertNotRegex(name, self.FAULTS)
                self.assertNotRegex(note, self.NOTES)
                self.assertIn(alert, ("Tips", "Alert", "Hide"))

    # one or more of each family of faults that the table marks `Tips` or `Alert`, as it does a closed event
    STOPS = ("FreqLimitExceed", "AccountInfoNotMatch", "AccountUIDRecommendFail", "AccountRoleExceedLimit", "AccountRegisterNotOpen",
             "SvrIDrNewFailed", "SvrCantCreateRole", "KVFlushDelayDBFailed", "DBCGetValueFailed", "RpcxAuthCheckFail",
             "RpcxTimeoutRequest", "RpcxServerShutdown", "GtermSessionClosed", "ServerUnknown", "RedisKeyNotFound",
             "ContextDeadlineExceeded", "SDKUserAPIFailed", "SDKAppIDInvalid", "MoveCheatCheckFailed", "HttpTimeout", "AoiLoginTimeOut",
             "AoiActorInvalid", "GmSystemLocked", "BpPanic", "TransferNotOpen", "RevivalSvrIDInvalid")

    def test_server_rate_and_account_faults_stop_at_once_though_the_client_goes_on(self):
        table, codes = self.table(), self.codes()
        for name in self.STOPS:
            code = self.code_of(name)
            with self.subTest(name=name):
                self.assertIn(table[code][1], ("Tips", "Alert", "Hide"))
                self.assertNotIn(code, codes)
        self.assertEqual({c for c, (n, _, _) in table.items() if c // 1000 in (16, 38, 40, 41, 43, 55, 57, 74, 78, 98)} & codes, set())
        for name in self.STOPS[:16]:
            with self.subTest(sent=name):
                s, t = self.session(refuse=("1137/1",), error=self.code_of(name), skip=codes)
                out = s.run()
                self.assertEqual((out.stop, out.code, out.refused, self.sent_rows(t)), ("server", 15, {}, self.IDS[:2]))

    def test_a_code_on_the_list_refuses_the_row_and_the_next_is_sent(self):
        codes = self.codes()
        for name in ("CsvNotFound", "GuildVSNotInMatch", "GuildVSNotOpen", "TowerNotOpen"):   # Alert, Alert, Hide, Tips
            code = self.code_of(name)
            with self.subTest(name=name):
                s, t = self.session(refuse=("1137/1",), error=code, skip=codes, twice=True)
                out = s.run()
                self.assertEqual((out.stop, out.refused), (None, {("tower", "openPanel"): code}))
                self.assertEqual(self.sent_rows(t), self.IDS + ["1129/1", "1083/1", "1084/1"])   # not asked in the second pass
                self.assertEqual(out.opened, {r.key: 2 for r in read_only() if r.module != "tower"})

    def test_the_whole_run_has_a_limit_beside_the_one_in_a_row(self):
        rows, ids, refuse = self.many("x." * 25)
        gates = {g for r in rows for g in r.gate}
        for limit, sent_ in ((None, 41), (0, 1), (24, 49), (25, None)):   # the 21st refusal is row 41
            with self.subTest(limit=limit):
                s, t = self.session(rows, gates=gates, refuse=refuse, **({} if limit is None else {"max_refused": limit}))
                out = s.run()
                self.assertEqual(self.sent_rows(t), ids[:sent_])
                self.assertEqual((out.stop, out.code), (None, 0) if sent_ is None else ("refusal", 3))
                if sent_:
                    self.assertEqual(out.detail, f"{(sent_ + 1) // 2} in all")

    def test_the_rows_refused_before_a_stop_count_for_the_limit(self):
        before = {("other", f"q{i}") for i in range(3)}
        for limit, sent_, stop in ((4, 2, "refusal"), (2, 1, "refusal"), (5, 4, None)):
            with self.subTest(limit=limit):
                s, t = self.session(refuse=self.IDS[:2], refused_before=before, max_refused=limit)
                out = s.run()
                self.assertEqual((out.stop, self.sent_rows(t)), (stop, self.IDS[:sent_]))
        s, t = self.session(refuse=self.IDS[:1], refused_before={("dreamBoss", "openPanel")}, max_refused=1)
        self.assertEqual((s.run().stop, self.sent_rows(t)), (None, self.IDS))   # the same row again is one row

    def test_a_code_that_is_on_no_list_stops_at_once_and_writes_no_row(self):
        codes, table = self.codes(), self.table()
        ends = {c for c, row in table.items() if c >= 5000 and row[1] in ("Quit", "Banned")}
        self.assertLessEqual({self.code_of("SvrIDInfoLose"), self.code_of("SvrIDInvalid")}, ends)   # the session's fault
        self.assertNotIn(999999, table)
        for code in (*sorted(ends), 1002, 1005, 1012, 1013, 1016, 4010, 4013, 999999):   # 1012: a second login
            with self.subTest(code=code):
                s, t = self.session(refuse=("1137/1",), error=code, skip=codes)
                out = s.run()
                self.assertEqual((out.stop, out.code, out.detail, out.refused), ("server", 15, f"code {code}", {}))
                self.assertEqual(self.sent_rows(t), self.IDS[:2])

    def test_the_session_stops_stand_with_the_skip_list(self):
        from gamelab.client.transport import Refused
        codes = self.codes()
        s, t = self.session(skip=codes, expect_uid=1)
        self.assertEqual((s.run().code, self.sent_rows(t)), (13, []))
        s, t = self.session(skip=codes, control="1137/1")
        self.assertEqual((s.run().code, self.sent_rows(t)), (6, self.IDS[:2]))
        s, t = self.session(skip=codes)
        send = t.send

        def guard(body):
            if len(t.seen) == 3:
                raise Refused("a frame that is not allowed")
            send(body)
        t.send = guard
        out = s.run()
        self.assertEqual((out.code, out.detail, self.sent_rows(t)), (10, "Refused", self.IDS[:1]))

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
        todo = len(screens.candidates(screens.universe(self.pool))) - len(RUN_ROWS)
        self.assertEqual(out.splitlines()[-1], f"stopped: no; not finished: read 4; left out: not reviewed {todo}, unclear 1")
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

    def test_a_row_that_changes_the_account_stops_with_exit_16_and_is_never_sent_again(self):
        from tests.test_scrape_session import changing_server
        before, name = (".".join(r.key) for r in read_only()[:2])
        both = f"{name} or {before}: a push: flag"   # a late push may be of the row before
        for opts, detail in (({"changes": self.IDS[1]}, f"{name}: flag"), ({"pushes": self.IDS[1]}, both),
                             ({"pushes": self.IDS[1], "refuse": (self.IDS[1],)}, both)):
            with self.subTest(**opts):
                work = self.work()
                with mock.patch(f"{__name__}.snapshot_server", changing_server):
                    code, out, err, ids = self.command("run", work=work, **opts)
                self.assertEqual((code, ids[2:]), (16, self.IDS[:2]), err)
                self.assertEqual(out.splitlines()[-1], f"stopped: override ({detail})")
                snap = work / "snapshot"
                report = json.loads(next((snap / "acct1").glob("fetch-*.json")).read_text(encoding="utf-8"))
                self.assertEqual((report["stop"], report["rows"][name]["result"]), ("override", "changed the account"))
                self.assertEqual(len(list((snap / "local").glob("*/*_dn.bin"))), 1)   # the replies are on disk
                code, out, _, ids = self.command("run", "--retry-refused", work=work)
                self.assertEqual((code, ids[2:]), (0, self.IDS[2:]))   # the first was read, the second never again
                self.assertIn(f"changed the account {1 if detail != both else 2}", out)
        (snap / "acct1").rename(snap / "acct2")   # another account did it
        self.assertEqual(self.command("run", work=work)[3][2:], self.IDS[2:])

    def test_a_block_that_the_index_does_not_take_is_named_and_recorded_before_the_next_run(self):
        from gamelab.client import ledger
        from tests.test_scrape_session import changing_server
        work, name = self.work(), ".".join(read_only()[0].key)
        with mock.patch(f"{__name__}.snapshot_server", changing_server), \
                mock.patch.object(ledger.Index, "record", side_effect=OSError("disk full")):
            code, _, err, _ = self.command("run", work=work, changes=self.IDS[0])
        self.assertEqual(code, 16)
        self.assertIn(f"{name} is NOT WRITTEN DOWN as blocked (OSError); kept as a file", err)
        with mock.patch.object(ledger.Index, "block", side_effect=OSError("disk full")):
            self.assertEqual(self.command("run", work=work)[0::3], (1, []))
        self.assertEqual(self.command("run", work=work)[3][2:], self.IDS[1:])

    def test_the_default_sends_no_row_of_a_group_and_each_option_adds_its_own(self):
        """Over every reviewed row, with the groups of the pack in use; the same rows as `tools.scrape` takes."""
        from gamelab.client import readings
        from tools import scrape
        of = replies.groups([r.key for r in REVIEWED], self.probe.lua, self.pool, {m for m, _ in screens.universe(self.pool)})
        rows = [r for r in REVIEWED if r.kind == "read-only"]
        self.assertEqual({of[r.key] for r in rows}, {replies.CLEAN, *replies.OPTIONS})   # each group has a row to leave out
        with mock.patch.object(screens, "ROWS", REVIEWED):
            laid = {r.key: r.kind for r in readings.rows()[0]}
        self.assertEqual({laid[r.key] for r in rows}, {"read-only"})   # no row that the later reading calls something else
        pack = snapshot.Pack("1", self.pool, self.probe)
        with mock.patch.object(screens, "ROWS", REVIEWED), mock.patch.object(screens, "drift", lambda *a: []):
            for given, more in (([], set()), (["--with-few"], {replies.FEW}), (["--with-marks"], {replies.MARK}),
                                (["--with-unseen"], {replies.NO_REPLY})):
                with self.subTest(given=given):
                    args = []
                    for tool in (snapshot, scrape):
                        with mock.patch.object(tool, "fetch_command") as go:
                            tool.main(["plan", "--acct", "acct1", "--with-messages", *given])
                        args.append(go.call_args.args[1])
                    args[1].tier, args[1].only = (), {r.key for r in rows}
                    out = []
                    send, left, need = snapshot.prepare(args[0], pack, {}, of)
                    snapshot.print_plan(args[0], pack, send, left, need, of, out.append)
                    want = {r.key for r in rows if of[r.key] in {replies.CLEAN, *more}}
                    self.assertEqual({r.key for r in send}, want)
                    self.assertEqual({r.key: left[r.key] for r in rows if r.key not in want},
                                     {r.key: of[r.key] for r in rows if r.key not in want})
                    self.assertEqual({u.row.key for u in scrape.Setup(args[1], pack).units}, want)
                    named = [line for line in out if line.startswith("also sends")]
                    self.assertEqual(len(named), len(more))
                    self.assertTrue(all(".".join(k) in named[0] for k in want if of[k] in more))

    def test_only_of_a_left_out_row_is_exit_1_before_a_socket(self):
        with mock.patch.object(screens, "ROWS", REVIEWED):
            code, _, err, ids = self.command("run", "--only", "stage.openPanel", work=self.work())
        self.assertEqual((code, ids), (1, []))
        self.assertIn("mark not cleared", err)

    def test_an_index_that_cannot_be_read_makes_no_login(self):
        work = self.work()
        (work / "snapshot" / "acct2").mkdir(parents=True)
        (work / "snapshot" / "acct2" / "scrape.db").write_bytes(b"no database" * 99)
        code, _, err, ids = self.command("run", work=work)
        self.assertEqual((code, ids), (1, []))
        self.assertIn("cannot run", err)

    def test_a_push_that_changes_the_account_with_a_login_stops_nothing(self):
        from tests.test_scrape_session import changing_server
        with mock.patch(f"{__name__}.snapshot_server", changing_server):
            for opts in ({"pushes": "11/12"}, {"pushes_after": "11/12"}):
                with self.subTest(**opts):
                    out = self.session(**opts)[0].run()
                    self.assertEqual((out.stop, out.changed, len(out.opened)), (None, set(), 4))

    def test_a_server_error_leaves_no_row_in_the_refused_list(self):
        for name in ("MessageRateLimit", "SvrIDInfoLose", "FreqLimitExceed", "RpcxServerShutdown"):
            error = self.code_of(name)
            with self.subTest(error=error):
                work = self.work()
                code, out, _, ids = self.command("run", work=work, refuse=("1137/1",), error=error)
                self.assertEqual((code, ids[2:]), (15, self.IDS[:2]))
                self.assertIn(f"stopped: server (code {error} {name})", out)
                self.assertFalse((work / "snapshot" / "acct1" / "refused.json").exists())

    def test_the_run_after_a_stop_goes_on_where_it_ended(self):
        work, error = self.work(), self.code_of("FreqLimitExceed")
        run = lambda *argv, **kw: self.command("run", *argv, work=work, **kw)   # noqa: E731
        code, _, _, ids = run(refuse=("1083/1",), error=error)
        self.assertEqual((code, ids[2:]), (15, self.IDS[:3]))
        code, out, _, _ = self.command("plan", work=work)
        self.assertIn("rows: 4 read-only", out)   # `plan` is about live runs, and this one was local
        code, out, _, ids = run("--only", "gem.openPanel")   # asks what it names, and changes nothing for the next
        self.assertEqual((code, ids[2:]), (0, ["1084/1"]))
        self.assertIn("not finished: read 1; left out: not asked for 3", out)
        code, out, _, ids = run(refuse=("1084/1",), error=error)   # the row that stopped it first; a second stop
        self.assertEqual((code, ids[2:]), (15, self.IDS[2:]))
        self.assertIn("fetched earlier 2", out)
        code, out, _, ids = run()   # what both runs had read is not asked
        self.assertEqual((code, ids[2:]), (0, self.IDS[3:]))
        self.assertIn("not finished: read 4; left out: not reviewed", out)
        self.assertEqual(run()[3][2:], self.IDS)   # that one ended by itself: everything again

    def test_a_run_after_a_refusal_stop_has_no_new_allowance_and_an_empty_one_says_what_is_left(self):
        work, error = self.work(), self.code_of("CsvNotFound")
        run = lambda *argv, **kw: self.command("run", "--max-refused", "1", *argv, work=work, error=error, **kw)   # noqa: E731
        code, out, _, ids = run(refuse=self.IDS[:2])
        self.assertEqual((code, ids[2:]), (3, self.IDS[:2]))
        self.assertIn("stopped: refusal (2 in all)", out)
        code, out, _, ids = run(refuse=self.IDS[3:])   # one more refusal is over the limit
        self.assertEqual((code, ids[2:]), (3, self.IDS[2:]))
        self.assertIn("stopped: refusal (3 in all)", out)
        code, out, _, ids = run()
        self.assertEqual((code, ids), (0, []))
        self.assertIn("nothing to send: no login", out)
        self.assertRegex(out.splitlines()[-1], r"^stopped: no; not finished: read 1; left out: not reviewed \d+, refused earlier 3, unclear 1$")

    def test_a_row_refused_with_its_own_code_is_written_down_and_the_run_goes_on(self):
        import time
        work, error = self.work(), self.code_of("CsvNotFound")
        code, out, _, ids = self.command("run", work=work, refuse=("1137/1",), error=error)
        self.assertEqual((code, ids[2:]), (0, self.IDS))
        self.assertIn("fetched 3 of 4 ", out)
        path = work / "snapshot" / "acct1" / "refused.json"
        entry = snapshot.read_refused(path, False)["tower", "openPanel"]
        self.assertEqual(entry["code"], error)
        self.assertLess(abs(time.time() - entry["at"]), 600)
        for hours, asked in ((23, 3), (25, 4)):
            with self.subTest(hours=hours):
                snapshot.write_refused(path, False, {("tower", "openPanel"): {**entry, "at": int(time.time()) - hours * 3600}})
                code, out, _, ids = self.command("run", work=work)
                self.assertEqual((code, len(ids[2:])), (0, asked))
        self.assertEqual(snapshot.read_refused(path, False), {})   # it answered

    def test_an_error_table_that_cannot_be_read_is_exit_1_before_a_socket(self):
        from types import SimpleNamespace
        from gamelab.client.session import skip_codes
        from lupa import LuaRuntime
        for source in ("nil", "{}", "setmetatable({}, {__index = function() return {AlertType = 'Quit'} end})"):
            with self.subTest(source=source):
                lua = LuaRuntime()
                lua.execute(f"ed = {{getDataTable = function() return {source} end}}")
                with self.assertRaises(ValueError):
                    skip_codes(lua, self.pool)
        pack = snapshot.Pack("1", self.pool, SimpleNamespace(lua=lua))
        with mock.patch.object(snapshot, "open_pack", return_value=pack):
            code, _, err, ids = self.command("run", work=self.work())
        self.assertEqual((code, ids), (1, []))
        self.assertIn("ErrorCode table", err)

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
        self.assertRegex(out.splitlines()[-1], r"^stopped: no; not finished: read 0; left out: not reviewed \d+, stale 4, unclear 1$")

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
        """Answers the logins and the rows. Options: `refuse` (IDs) with `error` (the code, or {ID: code}), `drop` / `control` /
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
                code = o.get("error", 1009)
                self.queue.append(codec.encode_error(req["cliSeq"], self.svr, 1000, code[id_] if isinstance(code, dict) else code))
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
