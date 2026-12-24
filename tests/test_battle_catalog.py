"""tools.battle_catalog `actions` on hand-built schemas (PROTO-11 step P1). No game data."""
import contextlib
import io
import os
import re
import tempfile
import unittest
from pathlib import Path

from tests.protobuf_samples import field
from tests.test_catalog import message, proto
from tools import battle_catalog, catalog

MSG, U32 = 11, 13


def m(name, number, type_name, oneof_index=None, label=1):
    return field(name, number, MSG, label=label, type_name=type_name, oneof_index=oneof_index)


def schemas():
    cs = proto("cs/cs.proto", "cs",
               message("Up", m("duel", 1001, ".duel.Up_Union", 0), m("misc", 1002, ".misc.Up_Union", 0), oneof="req"),
               message("Dn", m("duel", 1001, ".duel.Dn_Union", 0), m("misc", 1002, ".misc.Dn_Union", 0),
                       oneof="reply"))
    common = proto("cs/common.proto", "msg",
                   message("BtData", field("id", 1, U32)), message("BtOutput", field("id", 1, U32)),
                   message("BtArg", field("id", 1, U32)), message("BtField", field("id", 1, U32)),
                   message("BtEndBattleRound", field("id", 1, U32)), message("BtMsg", field("id", 1, U32)),
                   message("BtRecord", field("id", 1, U32)))
    duel = proto("cs/duel.proto", "duel",
                 message("Up_Union", m("start", 1, ".duel.StartReq", 0), m("end", 2, ".msg.BtEndBattleRound", 0),
                         m("ping", 3, ".duel.Ping", 0), field("count", 4, U32, oneof_index=0),
                         m("shared", 5, ".msg.BtArg", 0), oneof="body"),
                 message("Dn_Union", m("start", 1, ".duel.StartRep", 0), m("end", 7, ".msg.BtOutput", 0),
                         m("ping", 3, ".duel.Ping", 0), field("count", 4, U32, oneof_index=0),
                         m("deep", 5, ".duel.Deep", 0), m("map", 6, ".duel.WithMap", 0), oneof="body"),
                 message("StartReq", m("arg", 1, ".msg.BtArg")),
                 message("StartRep", m("data", 1, ".msg.BtData"), m("out", 2, ".msg.BtOutput")),
                 message("Ping", field("id", 1, U32)),
                 # key type two levels down through a repeated field
                 message("Deep", m("rows", 1, ".duel.Row", label=3)),
                 message("Row", m("data", 1, ".msg.BtData")),
                 message("WithMap", m("byId", 1, ".duel.WithMap.ByIdEntry", label=3)),
                 message("Push", m("data", 1, ".msg.BtData")))
    misc = proto("cs/misc.proto", "misc",
                 message("Up_Union", m("loop", 1, ".misc.A", 0), oneof="body"),
                 message("Dn_Union", m("loop", 1, ".misc.A", 0), oneof="body"),
                 # A contains itself, and B, which contains A again
                 message("A", m("self", 1, ".misc.A"), m("b", 2, ".misc.B"), m("data", 3, ".msg.BtData")),
                 message("B", m("a", 1, ".misc.A")))
    push = proto("cs/push/push.proto", "push",
                 message("Push", m("duel", 12, ".duel.Push", 0), field("count", 13, U32, oneof_index=0),
                         oneof="body"))
    return {"cs_cs.pb": cs, "cs_common.pb": common, "cs_duel.pb": duel, "cs_misc.pb": misc, "cs_push.pb": push}


class Actions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, b in schemas().items():
            (Path(self.tmp.name) / name).write_bytes(b)
        self.msgs = catalog.load(self.tmp.name)
        self.acts = {(a[0], a[1]): a for a in battle_catalog.actions(self.msgs)}

    def test_cycle_terminates(self):
        self.assertEqual(battle_catalog.reach(self.msgs, "misc.A"), {"BtData"})
        self.assertEqual(battle_catalog.reach(self.msgs, "misc.B"), {"BtData"})
        self.assertIn(("1002/1", "C→S"), self.acts)

    def test_scalar_payload_not_listed(self):
        self.assertNotIn(("1001/4", "C→S"), self.acts)
        self.assertNotIn(("1001/4", "S→C"), self.acts)
        self.assertNotIn(("1001/3", "C→S"), self.acts)  # a message with no key type

    def test_payload_that_is_a_key_type(self):
        self.assertEqual(self.acts["1001/2", "C→S"][3], "end")
        self.assertEqual(self.acts["1001/2", "C→S"][4], ["BtEndBattleRound"])
        self.assertEqual(self.acts["1001/5", "C→S"][3], "start")

    def test_roles(self):
        self.assertEqual(self.acts["1001/1", "C→S"][3], "start")
        self.assertEqual(self.acts["1001/1", "S→C"][3], "data+output")
        self.assertEqual(self.acts["1001/7", "S→C"][3], "output")
        self.assertEqual(self.acts["1002/1", "S→C"][3], "data")

    def test_role_rules(self):
        r = battle_catalog.role
        self.assertEqual(r("C→S", {"BtOutput"}), "end")
        self.assertEqual(r("C→S", {"BtOutput", "BtArg"}), "start")
        self.assertEqual(r("C→S", {"BtData"}), "other")
        self.assertEqual(r("C→S", {"BtArg", "BtMsg"}, "gm"), "other")
        self.assertEqual(r("C→S", {"BtArg"}, "duel"), "start")
        self.assertEqual(r("S→C", {"BtRecord", "BtMsg"}), "record")
        self.assertEqual(r("push", {"BtMsg", "BtData"}), "whole")

    def test_key_type_two_levels_down_through_repeated_field(self):
        self.assertEqual(self.acts["1001/5", "S→C"][4], ["BtData"])

    def test_map_value_followed(self):
        # a map field is a repeated nested entry message; its value type is a field of that entry
        from gamelab.wire import f_bytes, f_str
        data = message("WithMap", m("byId", 1, ".duel.WithMap.ByIdEntry", label=3))
        duel = schemas()["cs_duel.pb"]
        duel = duel.replace(data, f_bytes(4, f_str(1, "WithMap") + m("byId", 1, ".duel.WithMap.ByIdEntry", label=3)
                                          + f_bytes(3, f_str(1, "ByIdEntry") + field("key", 1, U32)
                                                    + m("value", 2, ".msg.BtData"))))
        (Path(self.tmp.name) / "cs_duel.pb").write_bytes(duel)
        msgs = catalog.load(self.tmp.name)
        self.assertIn("duel.WithMap.ByIdEntry", msgs)
        acts = {(a[0], a[1]): a for a in battle_catalog.actions(msgs)}
        self.assertEqual(acts["1001/6", "S→C"][4], ["BtData"])

    def test_push_with_module_message_body(self):
        self.assertEqual(self.acts["push/12", "push"][3], "data")
        self.assertNotIn(("push/13", "push"), self.acts)

    def test_request_and_reply_keep_their_own_ids(self):
        self.assertIn(("1001/2", "C→S"), self.acts)
        self.assertNotIn(("1001/2", "S→C"), self.acts)
        self.assertIn(("1001/7", "S→C"), self.acts)
        self.assertNotIn(("1001/7", "C→S"), self.acts)

    def test_sorted_output_and_summary(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(battle_catalog.main(["actions", self.tmp.name]), 0)
        lines = out.getvalue().splitlines()
        self.assertTrue(lines[-1].startswith("battle actions: "))
        self.assertEqual(lines[0], "1001/1 C→S duel.start start BtArg")
        self.assertEqual(lines[-1], f"battle actions: {len(self.acts)}")

    def test_missing_or_empty_folder_exits_2(self):
        for folder in (Path(self.tmp.name) / "nope", tempfile.mkdtemp()):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(battle_catalog.main(["actions", str(folder)]), 2)
            self.assertEqual(len(err.getvalue().strip().splitlines()), 1)


# ---- P2: measured and tables ----------------------------------------------------------------------------------

def bt_pool():
    """A descriptor pool: msg.BtData{mode, groupID}, msg.BtOutput, and a cs.Dn / push.Push shaped like the game's."""
    from google.protobuf import descriptor_pb2, descriptor_pool
    common = proto("msg.proto", "msg",
                   message("BtData", field("mode", 1, U32), field("groupID", 3, U32)),
                   message("BtOutput", field("id", 1, U32)))
    duel = proto("duel.proto", "duel",
                 message("Dn_Union", m("start", 1, ".duel.Rep", 0), m("many", 2, ".duel.Many", 0),
                         m("lone", 3, ".msg.BtData", 0), m("bare", 4, ".duel.Bare", 0), oneof="body"),
                 message("Rep", m("data", 1, ".msg.BtData"), m("out", 2, ".msg.BtOutput")),
                 message("Many", m("rows", 1, ".duel.Row", label=3)),
                 message("Row", m("data", 1, ".msg.BtData")),
                 message("Bare", field("n", 1, U32)),
                 message("Push", m("data", 1, ".msg.BtData")))
    cs = proto("cs.proto", "cs", message("Dn", m("duel", 1001, ".duel.Dn_Union", 0), oneof="reply"))
    push = proto("push.proto", "push", message("Push", m("duel", 12, ".duel.Push", 0), oneof="body"))
    pool = descriptor_pool.DescriptorPool()
    for b, deps in ((common, []), (duel, ["msg.proto"]), (cs, ["duel.proto"]), (push, ["duel.proto"])):
        fd = descriptor_pb2.FileDescriptorProto.FromString(b)
        fd.dependency.extend(deps)
        pool.Add(fd)
    return pool


def build_msg(pool, name, **kw):
    from google.protobuf import json_format, message_factory
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
    return json_format.ParseDict(kw, cls())


class Measured(unittest.TestCase):
    def setUp(self):
        self.pool = bt_pool()

    def count(self, *msgs):
        return battle_catalog.count_bt_data(msgs)

    def test_beside_output_alone_and_repeated(self):
        beside = build_msg(self.pool, "cs.Dn", duel={"start": {"data": {"mode": 17, "groupID": 5}, "out": {"id": 1}}})
        alone = build_msg(self.pool, "cs.Dn", duel={"lone": {"mode": 20, "groupID": 6}})
        many = build_msg(self.pool, "cs.Dn", duel={"many": {"rows": [{"data": {"mode": 17}}, {"data": {"mode": 17}},
                                                                    {"data": {"mode": 3}}]}})
        counts, seen = self.count(beside, alone, many)
        self.assertEqual(counts, {("duel", "start", 17): 1, ("duel", "lone", 20): 1, ("duel", "many", 17): 2,
                                  ("duel", "many", 3): 1})
        self.assertIn((17, 5), seen)
        self.assertEqual(len(seen), 5)

    def test_push(self):
        p = build_msg(self.pool, "push.Push", duel={"data": {"mode": 9}})
        self.assertEqual(self.count(p)[0], {("duel", "data", 9): 1})

    def test_frame_with_none(self):
        none = build_msg(self.pool, "cs.Dn", duel={"bare": {"n": 1}})
        self.assertEqual(self.count(none), ({}, []))

    def test_own_server_stream_not_read_and_damage_stops_with_one_line(self):
        from unittest import mock
        from gamelab.server import codec
        from tools import capture_coverage as cc, replay_battles
        from gamelab.sim import host
        opened = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        listed = Path(folder.name) / "listed_dn.bin"
        listed.write_bytes(b"")
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(host, "available", return_value=True), \
                mock.patch.object(host, "pool", return_value=self.pool), \
                mock.patch.object(codec, "request_key", return_value=b"k"), \
                mock.patch.object(battle_catalog, "use_hotupdate_pack"), \
                mock.patch.object(battle_catalog, "_stream_messages",
                                  side_effect=lambda s, *a: opened.append(s) or iter(())), \
                mock.patch.object(host, "new_runtime"), mock.patch.object(host, "load"), \
                mock.patch.object(battle_catalog, "mode_of_group", return_value=lambda g: None):
            with mock.patch.object(replay_battles, "capture_streams",
                                   return_value=([("f", 1, listed)], Counter(gate=1, **{"own server": 1}), [], [])):
                out = []
                battle_catalog.cmd_measured(root, out.append)
                self.assertEqual(opened, [listed])  # only the listed official stream, never the own-server one
                self.assertIn("modes with a recorded BtData: 0", out)
            err = io.StringIO()
            with mock.patch.object(replay_battles, "capture_streams", return_value=([], Counter(), [], [("f", 2)])), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(battle_catalog.cmd_measured(root, lambda *_: None), 2)
            self.assertEqual(len(err.getvalue().strip().splitlines()), 1)
            err = io.StringIO()
            with mock.patch.object(replay_battles, "capture_streams", return_value=([("f", 1, listed)], Counter(), [], [])), \
                    mock.patch.object(battle_catalog, "_stream_messages", side_effect=ValueError("cut")), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(battle_catalog.cmd_measured(root, lambda *_: None), 2)
            self.assertEqual(len(err.getvalue().strip().splitlines()), 1)


from collections import Counter  # noqa: E402

GROUPS = {100: 17, 200: 20, 300: 17}


class Tables(unittest.TestCase):
    def walk(self, root, **kw):
        return battle_catalog.walk_columns(root, battle_catalog.py_kids, GROUPS.get, **kw)

    def test_scalar_list_and_nested_columns(self):
        root = {1: {"BattleGroupID": 100}, 2: {"BattleGroupIDs": [100, 200]},
                3: {"Wave": {"inner": {"BattleGroupID": 300}}}}
        cols, cut = self.walk(root)
        self.assertEqual(cols[("BattleGroupID", False)], Counter({17: 2}))
        self.assertEqual(cols[("BattleGroupIDs", False)], Counter({17: 1, 20: 1}))
        self.assertFalse(cut)

    def test_non_group_value_not_counted(self):
        cols, _ = self.walk({1: {"BattleGroupID": 999}, 2: {"Other": 100}, 3: {"BattleGroupID": 0}})
        self.assertEqual(cols, {})

    def test_candidates_only_with_all_columns(self):
        root = {1: {"BossGroupID": 200, "GroupID": 100}}
        self.assertEqual(self.walk(root)[0], {})
        cols, _ = self.walk(root, all_columns=True)
        self.assertEqual(cols, {("BossGroupID", True): Counter({20: 1}), ("GroupID", True): Counter({17: 1})})

    def test_budget_and_depth(self):
        root = {i: {"BattleGroupID": 100} for i in range(50)}
        cols, cut = self.walk(root, budget=10)
        self.assertTrue(cut)
        self.assertLess(sum(cols[("BattleGroupID", False)].values()), 50)
        deep, _ = self.walk({1: {"a": {"b": {"c": {"d": {"BattleGroupID": 100}}}}}})
        self.assertEqual(deep, {})  # the value would be at depth 6

    def test_table_that_fails_to_load_is_counted(self):
        tables = {"Good": {1: {"BattleGroupID": 100}}, "Empty": None}

        def load(name):
            if name == "Boom":
                raise RuntimeError("bad file")
        found, truncated, failed = battle_catalog.scan_tables(["Good", "Empty", "Boom"], load, tables.get, GROUPS.get)
        self.assertEqual(failed, [("Empty", "LoadConfigFile left no config table of that name"),
                                  ("Boom", "bad file")])
        self.assertEqual(found, {("Good", "BattleGroupID", False): Counter({17: 1})})
        lines = battle_catalog.render_tables(found, truncated, failed)
        self.assertEqual(lines[:2], ["Good.BattleGroupID: mode 17 x 1", "tables that did not load: 2"])
        self.assertEqual(len(lines), 4)  # one line per cause

    def test_failures_grouped_by_cause_with_digits_replaced(self):
        def load(name):
            raise RuntimeError(f"line 12: cannot open file {name[-1]}\nsecond line")
        _, _, failed = battle_catalog.scan_tables(["A1", "B2"], load, lambda n: None, GROUPS.get)
        lines = battle_catalog.render_tables({}, [], failed)
        self.assertEqual(lines[1], "  2 x line N: cannot open file N (e.g. A1, B2)")


# ---- P3: rows and check ---------------------------------------------------------------------------------------

MEMBERS = [("BattleMode_None", 0), ("BattleMode_Duel_Single", 1), ("BattleMode_Misc_Single", 2)]
DOC_PATH = Path(__file__).resolve().parent.parent / "docs" / "protocol" / "battles.md"


EXC = "\n\n- `1001/5` `duel.shared`: a wrapper, the mode is that of the wrapped request"


def good_doc():
    rows = [["1", "`Duel_Single`", "`1001/1` `duel.start`", "`1001/1` `duel.start` `data`", "echo",
             "`1001/2` `duel.end`", "-", "MEASURED", "e"],
            ["2", "`Misc_Single`", "-", "-", "-", "-", "-", "none", "e"]]
    return rows, "\n".join(battle_catalog.render_rows(rows)) + EXC


class Rows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, b in schemas().items():
            (Path(self.tmp.name) / name).write_bytes(b)
        self.msgs = catalog.load(self.tmp.name)

    def check(self, text, protos=True):
        return battle_catalog.check_doc(text, self.msgs if protos else None, MEMBERS if protos else None)

    def edited(self, old, new):
        _, doc = good_doc()
        self.assertIn(old, doc)
        return doc.replace(old, new, 1)

    def test_good_doc_passes_both_ways(self):
        _, doc = good_doc()
        self.assertEqual(self.check(doc), [])
        self.assertEqual(self.check(doc, protos=False), [])

    def test_duplicate_mode(self):
        bad = self.check(self.edited("| 2 | `Misc_Single`", "| 1 | `Misc_Single`"))
        self.assertTrue(any("mode 1 appears 2 times" in b for b in bad), bad)

    def test_missing_mode(self):
        rows, _ = good_doc()
        doc = "\n".join(battle_catalog.render_rows(rows[:1])) + EXC
        self.assertTrue(any("mode 2 (Misc_Single) has no row" in b for b in self.check(doc)))

    def test_wrong_name(self):
        self.assertTrue(any("name `Wrong`" in b for b in self.check(self.edited("`Duel_Single`", "`Wrong`"))))

    def test_unknown_id(self):
        bad = self.check(self.edited("`1001/2` `duel.end`", "`1001/9` `duel.end`"))
        self.assertTrue(any("1001/9 is no C→S action" in b for b in bad), bad)

    def test_wrong_direction(self):
        # 1001/7 exists only as an S→C action; a start cell needs C→S
        bad = self.check(self.edited("`1001/1` `duel.start`", "`1001/7` `duel.end`", ))
        self.assertTrue(any("1001/7 is no C→S action" in b for b in bad), bad)

    def test_start_id_with_role_end(self):
        bad = self.check(self.edited("| `1001/1` `duel.start` | `1001/1`", "| `1001/2` `duel.end` | `1001/1`"))
        self.assertTrue(any("has role end, not start" in b for b in bad), bad)

    def test_btdata_in_id_that_reaches_nothing(self):
        bad = self.check(self.edited("`1001/1` `duel.start` `data`", "`1001/3` `duel.ping`"))
        self.assertTrue(any("reaches no BtData" in b for b in bad), bad)

    def test_measured_row_with_dash(self):
        bad = self.check(self.edited("| `1001/1` `duel.start` | `1001/1`", "| - | `1001/1`"), protos=False)
        self.assertTrue(any("MEASURED but no start request" in b for b in bad), bad)

    def test_none_row_with_start_request(self):
        bad = self.check(self.edited("| none |", "| none |").replace("| 2 | `Misc_Single` | -",
                                                                     "| 2 | `Misc_Single` | `1001/1` `duel.start`"),
                         protos=False)
        self.assertTrue(any("status none but a start request" in b for b in bad), bad)

    def test_totals_line_disagrees(self):
        bad = self.check(self.edited("MEASURED 1", "MEASURED 2"), protos=False)
        self.assertTrue(any("Totals line says" in b for b in bad), bad)

    def test_row_with_missing_cell(self):
        bad = self.check(self.edited("| echo |", "|"), protos=False)
        self.assertTrue(any("cells, expected 9" in b for b in bad), bad)

    def test_bad_status(self):
        bad = self.check(self.edited("| none |", "| maybe |"), protos=False)
        self.assertTrue(any("status 'maybe'" in b for b in bad), bad)

    def test_read_in_code_needs_a_table_and_a_citation(self):
        doc = self.edited("| MEASURED |", "| READ IN CODE |").replace("MEASURED 1", "MEASURED 0").replace(
            "READ IN CODE 0", "READ IN CODE 1")
        bad = self.check(doc, protos=False)
        self.assertTrue(any("READ IN CODE but no table" in b for b in bad), bad)
        self.assertTrue(any("no file:lines citation" in b for b in bad), bad)
        ok = doc.replace("| echo | `1001/2` `duel.end` | - | READ IN CODE | e |",
                         "| echo | `1001/2` `duel.end` | `T.BattleGroupID (3)` | READ IN CODE | argument keys T, hu_game_x 10-20 |")
        self.assertEqual(self.check(ok, protos=False), [])

    def test_measured_needs_a_backticked_start_and_a_btdata_in(self):
        bad = self.check(self.edited("| `1001/1` `duel.start` | `1001/1`", "| 1001/1 | `1001/1`"), protos=False)
        self.assertTrue(any("not a backticked" in b for b in bad), bad)
        bad = self.check(self.edited("| `1001/1` `duel.start` `data` |", "| - |"), protos=False)
        self.assertTrue(any("BtData in is empty" in b for b in bad), bad)

    def test_measured_must_be_among_the_captured_pairs(self):
        _, doc = good_doc()
        self.assertEqual(battle_catalog.check_doc(doc, self.msgs, MEMBERS, {("1001/1", 1)}), [])
        bad = battle_catalog.check_doc(doc, self.msgs, MEMBERS, {("1001/1", 2)})
        self.assertTrue(any("not among the captured pairs" in b for b in bad), bad)
        self.assertEqual(battle_catalog.check_doc(doc, self.msgs, MEMBERS, None), [])  # captures not available

    def test_none_row_with_btdata_or_end_request(self):
        bad = self.check(self.edited("| 2 | `Misc_Single` | - | - | - | - |", "| 2 | `Misc_Single` | - | - | - | `1001/2` `duel.end` |"),
                         protos=False)
        self.assertTrue(any("none but a BtData in or End request" in b for b in bad), bad)

    def test_every_start_action_is_cited_or_excluded(self):
        _, doc = good_doc()
        bad = self.check(doc.replace(EXC, ""))
        self.assertTrue(any("1001/5" in b and "excluded list" in b for b in bad), bad)
        bad = self.check(doc + "\n- `1001/2` `duel.end`: not a start action")
        self.assertTrue(any("excluded start action 1001/2" in b for b in bad), bad)

    def test_role_output_only_when_it_reaches_bt_output(self):
        r = battle_catalog.role
        self.assertEqual(r("S→C", {"BtOutput"}), "output")
        self.assertEqual(r("S→C", {"BtArg"}), "other")
        self.assertEqual(r("push", {"BtField", "BtEndBattleRound"}), "other")
        self.assertEqual(r("S→C", {"BtData"}), "data")

    def test_empty_doc(self):
        self.assertEqual(self.check(""), ["no table rows in the doc"])

    def test_check_command_output_and_exit(self):
        _, doc = good_doc()
        path = Path(self.tmp.name) / "doc.md"
        path.write_text(doc, encoding="utf-8", newline="\n")
        from gamelab.wire import f_bytes, f_str, f_varint
        enum = f_bytes(5, f_str(1, "BattleMode") + b"".join(
            f_bytes(2, f_str(1, n) + f_varint(2, v)) for n, v in MEMBERS))
        (Path(self.tmp.name) / "enumx.pb").write_bytes(f_str(1, "enumx/enumx.proto") + f_str(2, "enumx") + enum
                                                       + f_str(12, "proto3"))
        out = []
        self.assertEqual(battle_catalog.cmd_check(str(path), self.tmp.name, out.append, captures=False), 0)
        self.assertEqual(out[0], "captured pairs not checked: --no-captures")
        self.assertEqual(out[1:], ["battle modes: 2 of 2 rows; start request MEASURED 1, READ IN CODE 0, ASSUMED 0, none 1"])
        out = []
        # the enum is not in the synthetic schemas: one line, exit 2
        self.assertEqual(battle_catalog.cmd_check(str(path), str(Path(self.tmp.name) / "nope"), out.append,
                                                  captures=False), 2)

    def test_build_rows_from_synthetic_schemas(self):
        counts = Counter({("duel", "start", 1): 2})
        rows = battle_catalog.build_rows(self.msgs, MEMBERS, counts, {("duel", "start", 1): "data"},
                                         {1: Counter({"T.BattleGroupID": 5})}, lambda m: {2: "misc"}.get(m))
        self.assertEqual(rows[0][2], "`1001/1` `duel.start`")
        self.assertEqual(rows[0][3], "`1001/1` `duel.start` `data`")
        self.assertEqual(rows[0][6], "`T.BattleGroupID (5)`")
        self.assertEqual(rows[0][7], "MEASURED")
        self.assertEqual(rows[0][8], "captured reply with BtData of this mode: duel.start")
        self.assertIn("no capture", rows[1][8])
        self.assertEqual(rows[1][7], "none")  # category misc: no start action named misc reaches a battle
        self.assertEqual(battle_catalog.check_doc("\n".join(battle_catalog.render_rows(rows)) + EXC, self.msgs,
                                                  MEMBERS), [])

    def test_committed_doc_passes_structural_check(self):
        """No game files: the committed doc is consistent with itself."""
        self.assertTrue(DOC_PATH.is_file())
        self.assertEqual(battle_catalog.check_doc(DOC_PATH.read_text(encoding="utf-8")), [])

    def test_committed_doc_says_no_count_of_captured_replies(self):
        rows, _ = battle_catalog.parse_doc(DOC_PATH.read_text(encoding="utf-8"))
        said = [e for r in rows for e in re.findall(r"captured reply with BtData of this mode: ([^;]*)", r[8])]
        self.assertEqual(len(said), sum(r[7] == "MEASURED" for r in rows))
        self.assertEqual([s for s in said if re.search(r" x \d", s)], [])

    def test_check_reads_the_old_and_the_new_evidence_form(self):
        new = "captured reply with BtData of this mode: duel.start"
        for evidence in (new, new + " x 2", new + " x 2, duel.end"):  # new, old, both in one doc
            with self.subTest(evidence):
                doc = self.edited("| MEASURED | e |", f"| MEASURED | {evidence} |")
                self.assertEqual(self.check(doc), [])
                rows, _ = battle_catalog.parse_doc(doc)
                self.assertEqual([r[7] for r in rows], ["MEASURED", "none"])

    def test_rows_prints_no_count_and_puts_them_in_the_work_folder(self):
        from unittest import mock
        try:
            from gamelab.sim import host
        except ImportError:
            self.skipTest("no lupa")
        counts, work = Counter({("duel", "start", 1): 2}), Path(self.tmp.name) / "work"
        enums = {"enumx.BattleMode": MEMBERS, "enumx.BattleModeCategory": [("BattleModeCategory_Misc", 1)]}
        lua, out = mock.Mock(), []
        lua.eval.return_value = lambda mode: None
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(battle_catalog, "enum_members", lambda folder, name: enums[name]), \
                mock.patch.object(battle_catalog, "measure_captures",
                                  return_value=(counts, [], {("duel", "start", 1): "data"}, 0)), \
                mock.patch.object(battle_catalog, "run_tables", return_value=({}, [], [])), \
                mock.patch.object(host, "new_runtime", return_value=lua), mock.patch.object(host, "load"):
            self.assertEqual(battle_catalog.cmd_rows(self.tmp.name, None, out.append), 0)
        self.assertNotRegex("\n".join(out), r" x \d")
        self.assertIn("duel\tstart\t1\t2", work.joinpath(*battle_catalog.BATTLE_SEEN).read_text(encoding="utf-8"))

    def test_counts_are_written_outside_the_repo_only(self):
        counts = Counter({("duel", "start", 1): 2, ("duel", "end", 1): 1})
        path = Path(self.tmp.name, *battle_catalog.BATTLE_SEEN)
        battle_catalog.write_counts(path, counts)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text, "module\taction\tmode\tBtData\nduel\tend\t1\t1\nduel\tstart\t1\t2\n")
        battle_catalog.write_counts(path, counts)
        self.assertEqual(path.read_text(encoding="utf-8"), text)
        inside = DOC_PATH.parent / "no-such-folder" / "battle-seen.tsv"
        with self.assertRaises(ValueError):
            battle_catalog.write_counts(inside, counts)
        self.assertFalse(inside.parent.exists())


class OwnServerAndMissing(unittest.TestCase):
    """capture_streams runs the real capture_coverage.classify: an own-server stream is never listed or read."""

    def test_own_server_dropped_and_missing_dn_counted(self):
        from unittest import mock
        from tests import test_capture_coverage as tc
        from tools import replay_battles
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "folder-a"
            folder.mkdir()
            official = "000_10.0.2.15.40000-1.2.3.4.8012_up.bin"
            (folder / official).write_bytes(tc.stream(tc.body(tc.UP_LOGIN)))
            (folder / official.replace("_up", "_dn")).write_bytes(tc.stream(tc.body(tc.UP_LOGIN)))
            (folder / "001_10.0.2.15.40001-1.2.3.4.8012_up.bin").write_bytes(tc.stream(tc.body(tc.UP_LOGIN)))  # no _dn
            (folder / tc.OWN_UP).write_bytes(tc.stream(tc.body(tc.UP_LOGIN)))
            (folder / tc.OWN_UP.replace("_up", "_dn")).write_bytes(tc.stream(tc.body(tc.UP_LOGIN)))
            streams, counts, _ports, damaged = replay_battles.capture_streams(root, tc.KEY)
            self.assertEqual(damaged, [])
            self.assertEqual(counts["own server"], 1)
            self.assertEqual(len(streams), 2)
            opened = []
            with mock.patch.object(battle_catalog, "_stream_messages",
                                   side_effect=lambda s, *a: opened.append(s.name) or iter(())):
                _counts, _seen, missing = battle_catalog.count_streams(streams, None, tc.KEY)
            self.assertEqual(missing, 1)
            self.assertEqual(len(opened), 1)
            self.assertFalse(any("5555" in n for n in opened))

    def test_measured_prints_missing_count(self):
        from unittest import mock
        from gamelab.sim import host
        with mock.patch.object(battle_catalog, "measure_captures",
                               return_value=(Counter({("a", "b", 1): 1}), [(1, 5)], {}, 3)), \
                mock.patch.object(host, "new_runtime"), mock.patch.object(host, "load"), \
                mock.patch.object(battle_catalog, "mode_of_group", return_value=lambda g: 1):
            out = []
            battle_catalog.cmd_measured(None, out.append)
        self.assertIn("gate streams with no _dn.bin: 3", out)


class RealData(unittest.TestCase):
    def test_bt_data_mode_equals_group_mode(self):
        """Property on the work folder: every captured BtData's mode equals BattleGroup.Mode(groupID)."""
        import os
        from unittest import mock
        try:
            from gamelab.sim import host
        except ImportError:
            self.skipTest("no lupa")
        with mock.patch.dict(os.environ):
            try:
                counts, seen, _paths, _missing = battle_catalog.measure_captures(None, host)
            except battle_catalog.CatalogError as e:
                self.skipTest(str(e))
            if not seen:
                self.skipTest("no BtData in the captures")
            lua = host.new_runtime()
            host.load(lua)
            mode_of = battle_catalog.mode_of_group(lua)
            self.assertEqual(sum(mode_of(g) == m for m, g in seen), len(seen))


if __name__ == "__main__":
    unittest.main()
