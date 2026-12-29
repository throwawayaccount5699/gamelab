"""OPT-77: a class for every request of the client and the offline ledger, against a synthetic schema set and, when the
pack is in the work folder, against the client's own schemas and Lua. Nothing here sends anything."""
import contextlib
import importlib.util
import io
import json
import tempfile
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab.client import readings, screens
from gamelab.client.readings import ReadingsError, Source
from gamelab.client.screens import Row
from gamelab.paths import REPO_ROOT, InsideRepoError
from tests.pack_state import hot_update_pack
from tools import scrape

# module -> [(action, the reply's type or None for no reply)]
MODULES = {"gm": [("addItem", "msg.Loot"), ("queryUser", "msg.Text")],
           "rank": [("openPanel", "msg.Text"), ("scroll", "msg.Text"), ("queryPrize", "msg.Loot"), ("queryNone", None)],
           "guild": [("leave", "msg.Empty"), ("ping", None), ("recvBox", "msg.Loot")]}


def make_pool():
    from google.protobuf import descriptor_pb2, descriptor_pool
    F = descriptor_pb2.FieldDescriptorProto
    files = {n: descriptor_pb2.FileDescriptorProto(name=f"{n}.proto", package=n, syntax="proto3")
             for n in ("msg", "enumx", *MODULES, "cs")}

    def message(package, name, fields, oneof=None):
        m = files[package].message_type.add(name=name)
        if oneof:
            m.oneof_decl.add(name=oneof)
        for num, fname, typ in fields:
            x = m.field.add(name=fname, number=num, label=F.LABEL_OPTIONAL)
            if isinstance(typ, str):
                x.type, x.type_name = F.TYPE_MESSAGE, "." + typ
            else:
                x.type = typ
            if oneof:
                x.oneof_index = 0
    message("msg", "Empty", [])
    message("msg", "Text", [(1, "text", F.TYPE_STRING)])
    message("msg", "Reward", [(1, "id", F.TYPE_UINT32)])
    message("msg", "Loot", [(1, "inside", "msg.Reward")])
    for enum in ("Module", "ScheduleType"):
        e = files["enumx"].enum_type.add(name=enum)
        for i, n in enumerate(("None", "Rank")):
            e.value.add(name=f"{enum}_{n}", number=i)
    for name, actions in MODULES.items():
        files[name].dependency.append("msg.proto")
        message(name, "Up", [(i, a, "msg.Empty") for i, (a, _) in enumerate(actions, 1)], "body")
        message(name, "Dn", [(i, a, r) for i, (a, r) in enumerate(actions, 1) if r], "body")
    files["cs"].dependency.extend(f"{n}.proto" for n in MODULES)
    for way, oneof in (("Up", "req"), ("Dn", "reply")):
        message("cs", way, [(1000 + i, n, f"{n}.{way}") for i, n in enumerate(MODULES, 1)], oneof)
    pool = descriptor_pool.DescriptorPool()
    for file in files.values():
        pool.Add(file)
    return pool


PANEL = Row("rank", "openPanel", "1002/1", "msg.Empty", {"openPanel": {}}, "read-only", "READ IN CODE: RankView opens it",
            sender="RankProxy.Open", gate=("Module_Rank",), digest="0" * 16)
SCROLL = PANEL._replace(action="scroll", id="1002/2", body={"scroll": {}})
LEAVE = Row("guild", "leave", "1003/1", "msg.Empty", {"leave": {}}, "changes", "READ IN CODE: leaves the guild")
SOURCE = Source(("rank", "scroll"), "boards", "enum", "made up", 3, 20, lambda ctx: [])


def batch(rows=(), sources=()):
    return types.SimpleNamespace(ROWS=rows, SOURCES=sources)


class Classes(unittest.TestCase):
    def setUp(self):
        self.pool = make_pool()
        self.uni = screens.universe(self.pool)

    def of(self, module, action, rows=()):
        return screens.classify(self.uni, self.pool, rows)[module, action]

    def test_a_request_of_the_developers_module_is_never(self):
        self.assertEqual(self.of("gm", "addItem"), ("never", "developers"))
        self.assertEqual(self.of("gm", "queryUser"), ("never", "developers"))

    def test_a_row_wins_over_the_developers_rule(self):
        row = PANEL._replace(module="gm", action="queryUser", kind="unclear")
        self.assertEqual(self.of("gm", "queryUser", [row]), ("unclear", "READ IN CODE"))

    def test_an_empty_and_an_absent_reply_are_no_data(self):
        self.assertEqual(self.of("guild", "leave"), ("no data", "schema"))
        self.assertEqual(self.of("guild", "ping"), ("no data", "schema"))

    def test_a_write_verb_with_a_reward_type_deep_in_the_reply_changes(self):
        self.assertEqual(self.of("guild", "recvBox"), ("changes", "schema"))

    def test_a_read_verb_stays_a_candidate_whatever_its_reply_holds(self):
        for action in ("queryPrize", "queryNone", "openPanel"):
            self.assertEqual(self.of("rank", action), ("not classified", ""), action)

    def test_data_without_a_reward_type_is_not_classified(self):
        self.assertEqual(self.of("rank", "scroll"), ("not classified", ""))

    def test_no_rule_says_read_only_and_every_request_has_a_class(self):
        got = screens.classify(self.uni, self.pool, ())
        self.assertEqual(set(got), set(self.uni))
        self.assertNotIn("read-only", {c for c, _ in got.values()})
        self.assertEqual(self.of("rank", "openPanel", [PANEL]), ("read-only", "READ IN CODE"))
        self.assertEqual(self.of("rank", "scroll", [SCROLL._replace(kind="never", why="typed")]), ("never", "typed"))


class RowRules(unittest.TestCase):
    def setUp(self):
        self.pool = make_pool()

    def why(self, *rows, readings=()):
        return [p.why for p in screens.validate(rows, screens.universe(self.pool), screens.gates(self.pool), readings)]

    def test_a_never_row_needs_a_why_of_the_list(self):
        never = PANEL._replace(kind="never", sender="", gate=(), digest="")
        for why in screens.NEVER_WHY:
            self.assertEqual(self.why(never._replace(why=why)), [], why)
        self.assertEqual(self.why(never), ["never with why ''"])
        self.assertEqual(self.why(never._replace(why="dull")), ["never with why 'dull'"])
        self.assertEqual(self.why(PANEL._replace(why="typed")), ["why 'typed' on a read-only row"])

    def test_a_changes_row_needs_an_evidence_tag(self):
        for evidence, ok in (("READ IN CODE: x", True), ("ASSUMED: x", True), ("takes a reward", False), ("MEASURED: x", False)):
            got = self.why(PANEL._replace(kind="changes", evidence=evidence))
            self.assertEqual(got == [], ok, (evidence, got))

    def test_a_read_only_row_is_never_assumed(self):
        for evidence, ok in (("READ IN CODE: x", True), ("MEASURED: x", True), ("ASSUMED: x", False), ("openPanel", False)):
            got = self.why(PANEL._replace(evidence=evidence))
            self.assertEqual(got == [], ok, (evidence, got))

    def test_a_request_without_a_read_verb_only_from_a_readings_module(self):
        self.assertEqual(self.why(SCROLL), ["not a candidate (no read verb)"])
        self.assertEqual(self.why(SCROLL, readings={SCROLL.key}), [])

    def test_a_read_only_row_without_a_gate_needs_a_source(self):
        bare = PANEL._replace(gate=())
        self.assertEqual(self.why(bare), ["read-only without gate"])
        self.assertEqual(screens.validate([bare], screens.universe(self.pool), screens.gates(self.pool), sourced={bare.key}), [])

    def test_the_gate_always_needs_the_view_in_the_evidence(self):
        always = PANEL._replace(gate=("Always",))
        self.assertEqual(self.why(always), [])
        for bad in (always._replace(evidence="READ IN CODE: RankProxy.OpenView sends it"),
                    always._replace(evidence="READ IN CODE: opens from a view"),
                    PANEL._replace(gate=("Always", "Module_Rank"))):
            self.assertEqual(len(self.why(bad)), 1, bad.evidence)


class Batches(unittest.TestCase):
    def test_a_batch_row_replaces_and_adds(self):
        with mock.patch.object(screens, "ROWS", (PANEL, LEAVE)):
            new = PANEL._replace(kind="unclear")
            rows, read = readings.rows({"boards": batch((new, SCROLL))})
        self.assertEqual(rows, (LEAVE, new, SCROLL))
        self.assertEqual(read, {PANEL.key, SCROLL.key})

    def test_a_row_in_two_batch_modules_is_an_error(self):
        with self.assertRaisesRegex(ReadingsError, "rank.scroll belongs to batch boards"):
            readings.rows({"boards": batch((SCROLL,)), "guild": batch((SCROLL,))})

    def test_a_row_or_source_given_twice_is_an_error(self):
        with self.assertRaisesRegex(ReadingsError, "rank.scroll is given twice"):
            readings.rows({"boards": batch((SCROLL, SCROLL))})
        with self.assertRaisesRegex(ReadingsError, "rank.scroll.boards is given twice"):
            readings.sources({"boards": batch(sources=(SOURCE, SOURCE))})
        both = (SOURCE, SOURCE._replace(name="servers"))
        self.assertEqual(readings.sources({"boards": batch(sources=both)}), both)

    def test_a_source_of_an_unknown_kind_is_an_error(self):
        with self.assertRaisesRegex(ReadingsError, "kind 'guess'"):
            readings.sources({"boards": batch(sources=(SOURCE._replace(kind="guess"),))})

    def test_a_module_in_two_batches_is_an_error(self):
        with self.assertRaisesRegex(ReadingsError, "module rank is in two batches: a and b"):
            readings.batch_table({"a": ("rank",), "b": ("guild", "rank")})

    def test_a_module_no_batch_names_is_in_account(self):
        table = readings.batch_table()
        self.assertEqual([readings.batch_of(m, table) for m in ("rank", "guild", "madeUp")], ["boards", "guild", "account"])


class Ledger(unittest.TestCase):
    def setUp(self):
        self.pool = make_pool()
        self.uni = screens.universe(self.pool)

    def report(self, rows, problems=(), **kw):
        out = []
        entries = scrape.build(self.uni, self.pool, rows, base=(PANEL._replace(kind="unclear"),))
        return scrape.report(entries, problems, out=out.append, **kw), out

    def test_the_count_line_and_exit_1_while_one_is_unexplained(self):
        code, out = self.report([PANEL, LEAVE])
        self.assertEqual((code, out[-1]), (1, "requests 9: read-only 1, changes 2, never 2, no data 1; "
                                              "unclear 0, not classified 3"))
        self.assertEqual(out[-2], "changes: read in code 1, by the schema alone 1, unknown effect 0; none is sent")
        self.assertEqual(sum(x.startswith("batch ") for x in out), len(readings.BATCHES))

    def test_a_batch_is_measured_against_its_size_without_its_module(self):
        self.assertEqual(self.report([PANEL], batch="boards"), (1, ["batch boards: unclear 0 of 1; not classified 3 of 3"]))
        self.assertEqual(self.report([PANEL], batch="guild"), (0, ["batch guild: unclear 0 of 0; not classified 0 of 0"]))

    def test_names_lists_the_unexplained_ones(self):
        out = self.report([PANEL], batch="boards", names=True)[1]
        self.assertEqual(out[0], "1002/2 rank.scroll (msg.Empty -> msg.Text): not classified")
        self.assertEqual([x.split()[1] for x in out[:-1]], ["rank.scroll", "rank.queryPrize", "rank.queryNone"])

    def test_a_stale_row_fails_its_own_batch_only(self):
        p = [screens.Problem(LEAVE.key, "stale", "moved")]
        code, out = self.report([PANEL], p, batch="guild")
        self.assertEqual((code, out[0]), (1, "stale: guild.leave: moved"))
        self.assertNotIn("stale", " ".join(self.report([PANEL], p, batch="boards")[1]))

    def test_the_file_holds_every_request(self):
        with tempfile.TemporaryDirectory() as d:
            path = scrape.write(scrape.build(self.uni, self.pool, [PANEL]), Path(d) / "snapshot", "set1")
            self.assertEqual(path.name, "ledger-set1.json")
            self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["requests"]), 9)

    def test_output_inside_the_repository_is_refused(self):
        with self.assertRaises(InsideRepoError):
            scrape.write([], REPO_ROOT / "snapshot", "set1")
        err = io.StringIO()
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(REPO_ROOT / "work")}), contextlib.redirect_stderr(err):
            self.assertEqual(scrape.main(["ledger"]), 1)
        self.assertIn("refusing to write", err.getvalue())
        self.assertFalse((REPO_ROOT / "snapshot").exists() or (REPO_ROOT / "work").exists())

    def test_bad_arguments_are_exit_2(self):
        for argv in ([], ["ledger", "--batch", "nobody"], ["ledger", "--batch"], ["run"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                scrape.main(argv)
            self.assertEqual(e.exception.code, 2, argv)


@unittest.skipUnless(importlib.util.find_spec("lupa"), "needs lupa")
class OnThePack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gamelab.sim import host
        cls.enterClassContext(hot_update_pack())
        if not host.available():
            raise unittest.SkipTest("needs the decoded pack (tools.decode_pkg)")
        from gamelab.client.hosted import pool_from
        cls.pool = pool_from(host.igame_dir() / "Pb" / "igame.pbe")
        cls.uni = screens.universe(cls.pool)

    def test_every_request_has_one_class_and_only_rows_are_read_only(self):
        rows, _ = readings.rows()
        entries = scrape.build(self.uni, self.pool, rows)
        self.assertEqual(sum(Counter(e["class"] for e in entries).values()), len(self.uni))
        self.assertLessEqual({e["class"] for e in entries}, set(screens.CLASSES))
        self.assertEqual({(e["module"], e["action"]) for e in entries if e["class"] == "read-only"},
                         {r.key for r in rows if r.kind == "read-only"})
        print(scrape.count_line(entries))

    def test_the_batches_name_modules_of_the_pack_and_leave_no_request_out(self):
        self.assertEqual(sorted(set(readings.batch_table()) - {m for m, _ in self.uni}), [])
        rows, read = readings.rows()
        self.assertEqual([p for p in screens.validate(rows, self.uni, screens.gates(self.pool), read,
                                                         {s.key for s in readings.sources()})], [])


if __name__ == "__main__":
    unittest.main()
