"""tools.replay_battles on a hand-built schema: finding BtData+BtOutput pairs and rebuilding the BtMsg."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tests.test_capture_coverage import GATE_UP, KEY, OWN_UP, UP_LOGIN, body, stream
from gamelab import hotfix, packs
from gamelab.wire import f_bytes, f_varint
from tools import replay_battles as rb


def _pool():
    p = _descriptor_pool()
    return {n: message_factory.GetMessageClass(p.FindMessageTypeByName(f"msg.{n}")) for n in ("Outer", "BtMsg")}


def _descriptor_pool():
    f = descriptor_pb2.FileDescriptorProto(name="t.proto", package="msg", syntax="proto3")
    T = descriptor_pb2.FieldDescriptorProto

    def msg(name, *fields):
        m = f.message_type.add(name=name)
        for fname, num, typ, type_name, rep in fields:
            m.field.add(name=fname, number=num, type=typ, type_name=type_name,
                        label=T.LABEL_REPEATED if rep else T.LABEL_OPTIONAL)

    msg("BtData", ("seed", 2, T.TYPE_UINT32, None, False), ("mode", 3, T.TYPE_UINT32, None, False))
    msg("BtInputRound", ("roundID", 1, T.TYPE_UINT32, None, False))
    msg("BtOutputRound", ("Input", 1, T.TYPE_MESSAGE, ".msg.BtInputRound", False),
        ("result", 2, T.TYPE_INT32, None, False), ("damage", 7, T.TYPE_INT64, None, False))
    msg("BtOutput", ("result", 1, T.TYPE_INT32, None, False), ("damage", 2, T.TYPE_INT64, None, False),
        ("rounds", 3, T.TYPE_MESSAGE, ".msg.BtOutputRound", True), ("battleSecs", 4, T.TYPE_UINT32, None, False),
        ("btSvrVersion", 5, T.TYPE_UINT32, None, False))
    msg("BtInput", ("rounds", 3, T.TYPE_MESSAGE, ".msg.BtInputRound", True))
    msg("BtMsg", ("data", 2, T.TYPE_MESSAGE, ".msg.BtData", False), ("input", 3, T.TYPE_MESSAGE, ".msg.BtInput", False),
        ("output", 4, T.TYPE_MESSAGE, ".msg.BtOutput", False))
    msg("Reply", ("data", 3, T.TYPE_MESSAGE, ".msg.BtData", False), ("output", 4, T.TYPE_MESSAGE, ".msg.BtOutput", False))
    msg("Records", ("records", 1, T.TYPE_MESSAGE, ".msg.Reply", True), ("only", 2, T.TYPE_MESSAGE, ".msg.BtData", False))
    msg("Outer", ("reply", 5, T.TYPE_MESSAGE, ".msg.Reply", False), ("list", 6, T.TYPE_MESSAGE, ".msg.Records", False))
    p = descriptor_pool.DescriptorPool()
    p.Add(f)
    return p


class ReplayBattles(unittest.TestCase):
    def setUp(self):
        self.cls = _pool()
        o = self.cls["Outer"]()
        o.reply.data.seed = 7
        o.reply.output.result = 1
        r = o.reply.output.rounds.add(result=1, damage=50)
        r.Input.roundID = 3
        o.reply.output.damage = 50
        rec = o.list.records.add()
        rec.data.seed = 8
        rec.output.result = 2
        o.list.records.add().data.seed = 9  # no output: not a battle
        o.list.only.seed = 10  # data alone: not a battle
        self.outer = o

    def test_find_battles(self):
        found = list(rb.find_battles(self.outer))
        self.assertEqual([(p, d.seed, o.result) for p, d, o in found],
                         [(".reply", 7, 1), (".list.records[0]", 8, 2)])

    def test_battle_msg_takes_round_inputs_from_the_output(self):
        _, d, o = next(rb.find_battles(self.outer))
        msg = rb.battle_msg(self.cls["BtMsg"], d, o)
        self.assertEqual(msg.data.seed, 7)
        self.assertEqual([r.roundID for r in msg.input.rounds], [3])
        self.assertFalse(msg.HasField("output"))

    def test_outcomes_compare_engine_and_proto(self):
        _, _, o = next(rb.find_battles(self.outer))
        self.assertEqual(rb.outcome_of_proto(o), (1, 50, 0, [(1, 50)]))
        self.assertEqual(rb.outcome_of_engine({"result": 1, "damage": 50, "rounds": [{"result": 1, "damage": 50}]}),
                         rb.outcome_of_proto(o))
        self.assertNotEqual(rb.outcome_of_engine({"result": 1, "damage": 49, "rounds": [{"result": 1, "damage": 49}]}),
                            rb.outcome_of_proto(o))



class TestUnitDiffs(unittest.TestCase):
    def test_lists_only_units_whose_end_state_differs(self):
        from types import SimpleNamespace as N
        from tools.replay_battles import unit_diffs

        def srv(kind, i, hp, mp, dmg, heal):
            return N(unitKey={kind: {"hid": i}}, dyn=N(pct=N(hpPct=hp, mpPct=mp)), stat=N(damage=dmg, heal=heal))
        server = N(rounds=[N(selfDyns=[srv("player", 1, 100, 0, 5, 0), srv("player", 2, 0, 0, 7, 0)], oppoDyns=[])])
        engine = {"rounds": [{"selfDyns": [
            {"unitKey": {"player": {"hid": 1}}, "dyn": {"pct": {"hpPct": 100}}, "stat": {"damage": 5}},
            {"unitKey": {"player": {"hid": 2}}, "dyn": {"pct": {}}, "stat": {"damage": 6}}]}]}
        self.assertEqual(unit_diffs(engine, server), [(1, "selfDyns", "player:2", (0, 0, 6, 0), (0, 0, 7, 0))])

    def test_rounds_only_one_side_has_are_listed(self):
        from types import SimpleNamespace as N
        from tools.replay_battles import unit_diffs
        server = N(rounds=[N(selfDyns=[], oppoDyns=[]), N(selfDyns=[N(unitKey={"player": {"hid": 3}},
                                                                     dyn=N(pct=N(hpPct=1, mpPct=2)),
                                                                     stat=N(damage=3, heal=4))], oppoDyns=[])])
        self.assertEqual(unit_diffs({"rounds": [{}]}, server), [(2, "selfDyns", "player:3", None, (1, 2, 3, 4))])

    def test_unit_key_names_monsters_and_scalar_keys(self):
        from tools.replay_battles import unit_key
        self.assertEqual(unit_key({"monster": {"waveID": 7, "slotIdx": 2}}), "monster:slotIdx=2/waveID=7")
        self.assertEqual(unit_key({"staticUnitID": 9}), "staticUnitID:9")
        # a default field present on the engine's side only does not change the key
        self.assertEqual(unit_key({"monster": {"teamID": 1, "waveID": 7, "waveCnt": 0, "slotIdx": 0}}),
                         unit_key({"monster": {"teamID": 1, "waveID": 7}}))
        self.assertEqual(unit_key({"subordinate": {"tid": 5, "superior": {"player": {"hid": 1}}}}), "subordinate:5")


class MainOutput(unittest.TestCase):
    """`main` with the host, the streams and the natives replaced by fakes: the host-mode output is exactly the
    lines the tool printed before `--natives` existed, and device mode adds its own lines after them."""

    def run_main(self, argv, battles, run, natives_available=True, new_runtime=None):
        import contextlib
        import io
        from unittest import mock
        try:
            from gamelab.sim import host, native
        except ImportError:
            self.skipTest("lupa or unicorn missing")
        pool = self.pool
        device = mock.Mock(unregistered=[("Vector3Util", "x")], registered=13, library="0123456789ab", machine=mock.Mock(log_calls=3, registry_writes=0))
        out = io.StringIO()
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool", return_value=pool), \
                mock.patch.object(host, "new_runtime", new_runtime or mock.Mock(return_value=object())), mock.patch.object(host, "load"), \
                mock.patch.object(host, "run", side_effect=run), \
                mock.patch.object(host, "astar_big_sorts", return_value=0), \
                mock.patch.object(native, "available", return_value=natives_available), \
                mock.patch.object(native, "load_device", return_value=device), \
                mock.patch.object(rb.codec, "request_key", return_value=b""), \
                mock.patch.object(rb, "battles_in", side_effect=lambda *a: iter(battles)), \
                contextlib.redirect_stdout(out):
            self.last_rc = rb.main(argv)
        return out.getvalue().splitlines(), host, native

    def setUp(self):
        self.pool = _descriptor_pool()

    def battles(self):
        o = message_factory.GetMessageClass(self.pool.FindMessageTypeByName("msg.Outer"))()
        o.reply.data.seed = 7
        o.reply.output.result = 1
        o.reply.output.damage = 50
        o.reply.output.btSvrVersion = 5
        return [(3, ".reply", o.reply.data, o.reply.output)]

    def test_host_mode_output_is_unchanged_line_for_line(self):
        ok = {"result": 1, "damage": 50, "rounds": []}
        lines, host, native = self.run_main(["x.bin"], self.battles(), [ok])
        self.assertEqual(lines, [
            "1 recorded battles; btSvrVersion counts {5: 1}; current 5",
            "  #3 .reply mode 0 v5: match",
            "by btSvrVersion", "  5: 1 of 1 reproduce exactly",
            "by message", "  .reply: 1 of 1 reproduce exactly",
            "by mode", "  0: 1 of 1 reproduce exactly", "enumerated by mode {0: 1}",
            "1 of 1 recorded battles reproduce exactly",
            "1 of 1 recorded battles equal in every number (3 numbers compared)",
            "open lists of 24 or more nodes: 0"])

    def two_versions(self):
        """Battles of server versions 5, 6 and 5."""
        out = []
        for i, version in enumerate((5, 6, 5)):
            (_, path, data, output), = self.battles()
            output.btSvrVersion = version
            out.append((i, path, data, output))
        return out

    def played_with_file(self, argv=(), versions=hotfix.Versions(6, "with", "plain")):
        """(the hotfix modes of the runtimes made, which runtime played each battle, the output lines)."""
        modes, played = [], []

        def new_runtime(miss_cache=None, hotfix=None):
            modes.append(hotfix)
            return hotfix

        def run(lua, msg):
            played.append(lua)
            return {"result": 1, "damage": 50, "rounds": [], "btSvrVersion": 6 if lua == "auto" else 1}
        with mock.patch.object(hotfix, "versions", return_value=versions):
            lines, *_ = self.run_main(["x.bin", *argv], self.two_versions(), run, new_runtime=new_runtime)
        return modes, played, lines

    def test_a_battle_of_the_files_label_plays_with_it_and_the_others_without(self):
        modes, played, lines = self.played_with_file()
        self.assertEqual((modes, played), (["off", "auto"], ["off", "auto", "off"]))
        self.assertIn("3 of 3 recorded battles reproduce exactly", lines)
        self.assertIn("hotfix file: plays the battles of btSvrVersion 6; version label equal 1 of 3", lines)

    def test_without_a_file_one_runtime_plays_all_and_no_line_is_added(self):
        modes, played, lines = self.played_with_file(versions=hotfix.Versions(None, "p", "p"))
        self.assertEqual((modes, played), (["off"], ["off"] * 3))
        self.assertFalse([x for x in lines if x.startswith("hotfix")])

    def test_the_version_filter_is_as_before(self):
        self.assertEqual(self.played_with_file(["--bt-version", "6"])[1], ["auto"])
        self.assertEqual(self.played_with_file(["--bt-version", "5"])[:2], (["off"], ["off", "off"]))
        with mock.patch.object(packs, "BY_BT_VERSION", {6: "v6"}):
            self.assertEqual(self.played_with_file(["--pack", "v6"])[1], ["auto"])
            self.assertEqual(self.played_with_file(["--pack", "hotupdate"])[1], ["off", "off"])

    def test_device_mode_prints_natives_and_counts_each_distinct_error(self):
        def boom(*a):
            raise RuntimeError("unmapped fetch of 0x0 at 0x0 called from f+0x8")
        lines, *_ = self.run_main(["x.bin", "--natives", "device"], self.battles() * 2, boom)
        self.assertEqual(lines[0], "natives: device")
        self.assertIn("  #3 .reply mode 0 v5: error (unmapped fetch of 0x0 at 0x0 called from f+0x8)", lines)
        self.assertIn("0 of 2 recorded battles reproduce exactly", lines)
        tail = lines[lines.index("open lists of 24 or more nodes: 0") + 1:]
        self.assertRegex(tail[0], r"unregistered names the Lua read: 1 \[\('Vector3Util', 'x'\)\]; wall time \d+ s")
        self.assertEqual(tail[1:], ["native log calls: 6; registry writes: 0",
                                    "library sha256 0123456789ab; globals registered: 13",
                                    "  2 x unmapped fetch of 0x0 at 0x0 called from f+0x8"])

    def test_missing_binary_is_a_one_line_exit(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["x.bin", "--natives", "device"], self.battles(), [], natives_available=False)
        msg = str(cm.exception.code)
        self.assertIn("--natives device needs the Android APK", msg)
        self.assertNotIn("\n", msg)

    def multi(self):
        """Battles of versions 5, 6, 7 (one frame holds two: versions 5 and 6)."""
        cls = message_factory.GetMessageClass(self.pool.FindMessageTypeByName("msg.Outer"))
        out = []
        for frame, seed, ver in ((3, 1, 5), (3, 2, 6), (4, 3, 7)):
            o = cls()
            o.reply.data.seed = seed
            o.reply.output.result = 1
            o.reply.output.damage = 50
            o.reply.output.btSvrVersion = ver
            out.append((frame, ".reply", o.reply.data, o.reply.output))
        return out

    OK = {"result": 1, "damage": 50, "rounds": []}

    def played(self, argv, **kw):
        lines, *_ = self.run_main(argv, self.multi(), [self.OK] * 3, **kw)
        return lines

    def test_one_bt_version_selects_that_versions_battles(self):
        lines = self.played(["x.bin", "--bt-version", "6"])
        self.assertEqual(lines[0], "1 recorded battles; btSvrVersion counts {5: 1, 6: 1, 7: 1}; current 5")
        self.assertIn("  #3 .reply mode 0 v6: match", lines)
        self.assertIn("1 of 1 recorded battles reproduce exactly", lines)
        self.assertNotIn("  #4 .reply mode 0 v7: match", lines)

    def test_two_bt_versions_select_both(self):
        lines = self.played(["x.bin", "--bt-version", "5", "--bt-version", "7"])
        self.assertTrue(lines[0].startswith("2 recorded battles;"))
        self.assertIn("2 of 2 recorded battles reproduce exactly", lines)

    def test_same_bt_version_twice_equals_once(self):
        self.assertEqual(self.played(["x.bin", "--bt-version", "6", "--bt-version", "6"]),
                         self.played(["x.bin", "--bt-version", "6"]))

    def test_bt_version_with_current_only_is_an_argparse_error(self):
        with self.assertRaises(SystemExit) as cm:
            self.played(["x.bin", "--bt-version", "6", "--current-only"])
        self.assertEqual(cm.exception.code, 2)

    def test_non_integer_bt_version_is_an_argparse_error(self):
        with self.assertRaises(SystemExit) as cm:
            self.played(["x.bin", "--bt-version", "six"])
        self.assertEqual(cm.exception.code, 2)

    def test_absent_bt_version_exits_with_one_line_naming_it_and_the_versions_present(self):
        for argv in (["--bt-version", "999"], ["--bt-version", "6", "--bt-version", "999"]):
            with self.assertRaises(SystemExit) as cm:
                self.played(["x.bin", *argv])
            msg = str(cm.exception.code)
            self.assertNotEqual(cm.exception.code, 0)
            self.assertIsInstance(cm.exception.code, str)  # a message: exit status 1
            self.assertNotIn("\n", msg)
            self.assertIn("999", msg)
            self.assertIn("[5, 6, 7]", msg)

    def test_device_mode_filters_the_same_way(self):
        lines = self.played(["x.bin", "--natives", "device", "--bt-version", "6"])
        self.assertEqual(lines[0], "natives: device")
        self.assertIn("1 of 1 recorded battles reproduce exactly", lines)

    def test_save_numbers_battles_before_the_filter(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(rb, "work_dir", side_effect=lambda *a: Path(tmp).joinpath(*a)):
                self.played(["x.bin", "--bt-version", "6", "--save"])
            names = sorted(p.name for p in Path(tmp).rglob("*.pb"))
        self.assertEqual(names, ["00003-01.pb"])

    def test_pack_selects_the_battles_of_that_pack(self):
        with mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True):
            v6 = self.played(["x.bin", "--pack", "v6"])
            hot = self.played(["x.bin", "--pack", "hotupdate"])
        self.assertEqual(v6[0], "1 recorded battles; btSvrVersion counts {5: 1, 6: 1, 7: 1}; current 5")
        self.assertIn("1 of 1 recorded battles reproduce exactly", v6)
        self.assertIn("  #3 .reply mode 0 v6: match", v6)
        self.assertEqual(hot[0], "2 recorded battles; btSvrVersion counts {5: 1, 6: 1, 7: 1}; current 5")
        self.assertIn("2 of 2 recorded battles reproduce exactly", hot)

    def test_the_packs_of_the_main_folder_decide(self):
        """`replay_all --work DIR` with any name of DIR: the child of its hot-update folder leaves out what plays on v126."""
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True), \
                mock.patch.dict(packs.BY_LINE, {0: "v126"}, clear=True), \
                mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(Path(tmp, "afk-work-hotupdate"))}):
            other = Path(tmp, "other")
            (other / "packs" / "v126").mkdir(parents=True)
            alone = self.played(["x.bin", "--pack", "hotupdate"])
            told = self.played(["x.bin", "--pack", "hotupdate", "--main", str(other)])
        self.assertTrue(alone[0].startswith("2 recorded battles"), alone[0])
        self.assertTrue(told[0].startswith("0 recorded battles"), told[0])

    def test_pack_with_no_battle_is_not_an_error(self):
        run = mock.Mock(return_value=self.OK)
        with mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True):
            lines, *_ = self.run_main(["x.bin", "--pack", "v6"], self.battles(), run)
        self.assertEqual(self.last_rc, 0)
        self.assertIn("0 of 0 recorded battles reproduce exactly", lines)
        self.assertEqual(run.call_count, 0)

    def test_pack_in_device_mode_filters_the_same_way(self):
        with mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True):
            lines = self.played(["x.bin", "--pack", "v6", "--natives", "device"])
        self.assertEqual(lines[0], "natives: device")
        self.assertIn("1 of 1 recorded battles reproduce exactly", lines)

    def test_pack_save_numbers_battles_before_the_filter(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True):
            with mock.patch.object(rb, "work_dir", side_effect=lambda *a: Path(tmp).joinpath(*a)):
                self.played(["x.bin", "--pack", "v6", "--save"])
            names = sorted(p.name for p in Path(tmp).rglob("*.pb"))
        self.assertEqual(names, ["00003-01.pb"])

    def test_pack_conflicts_and_bad_values_are_argparse_errors(self):
        with mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True):
            for argv in (["--pack", "nosuch"], ["--pack"], ["--pack", "v6", "--bt-version", "6"],
                         ["--pack", "v6", "--exclude-bt-version", "5"], ["--pack", "v6", "--current-only"]):
                with self.assertRaises(SystemExit) as cm:
                    self.played(["x.bin", *argv])
                self.assertEqual(cm.exception.code, 2, argv)

    def exits(self, *argv):
        with self.assertRaises(SystemExit) as cm:
            self.played(["x.bin", *argv])
        return cm.exception.code

    def test_exclude_one_version(self):
        lines = self.played(["x.bin", "--exclude-bt-version", "6"])
        self.assertTrue(lines[0].startswith("2 recorded battles;"))
        self.assertIn("{5: 1, 6: 1, 7: 1}", lines[0])
        self.assertIn("2 of 2 recorded battles reproduce exactly", lines)
        self.assertNotIn("  #3 .reply mode 0 v6: match", lines)

    def test_exclude_same_version_twice_equals_once(self):
        self.assertEqual(self.played(["x.bin", "--exclude-bt-version", "6", "--exclude-bt-version", "6"]),
                         self.played(["x.bin", "--exclude-bt-version", "6"]))

    def test_exclude_two_versions_leaves_one(self):
        lines = self.played(["x.bin", "--exclude-bt-version", "5", "--exclude-bt-version", "7"])
        self.assertTrue(lines[0].startswith("1 recorded battles;"))
        self.assertIn("  #3 .reply mode 0 v6: match", lines)

    def test_exclude_absent_version_is_a_one_line_exit(self):
        for argv in (["--exclude-bt-version", "999"], ["--exclude-bt-version", "6", "--exclude-bt-version", "999"]):
            code = self.exits(*argv)
            self.assertIsInstance(code, str)
            self.assertNotIn("\n", code)
            self.assertIn("999", code)
            self.assertIn("[5, 6, 7]", code)

    def test_exclude_every_version_is_a_one_line_exit(self):
        code = self.exits("--exclude-bt-version", "5", "--exclude-bt-version", "6", "--exclude-bt-version", "7")
        self.assertIsInstance(code, str)
        self.assertNotIn("\n", code)
        self.assertIn("no battle is left", code)
        self.assertIn("[5, 6, 7]", code)

    def test_exclude_conflicts_and_bad_values_are_argparse_errors(self):
        for argv in (["--exclude-bt-version", "6", "--bt-version", "5"],
                     ["--exclude-bt-version", "6", "--current-only"], ["--exclude-bt-version", "six"]):
            self.assertEqual(self.exits(*argv), 2)

    def test_exclude_in_device_mode_filters_the_same_way(self):
        lines = self.played(["x.bin", "--natives", "device", "--exclude-bt-version", "6"])
        self.assertEqual(lines[0], "natives: device")
        self.assertIn("2 of 2 recorded battles reproduce exactly", lines)

    def test_exclude_save_numbers_battles_before_the_filter(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(rb, "work_dir", side_effect=lambda *a: Path(tmp).joinpath(*a)):
                self.played(["x.bin", "--exclude-bt-version", "5", "--exclude-bt-version", "7", "--save"])
            names = sorted(p.name for p in Path(tmp).rglob("*.pb"))
        self.assertEqual(names, ["00003-01.pb"])


class DeepOutput(unittest.TestCase):
    """The every-number total, the battle line's count and `--deep` (SIM-19), through MainOutput's faked `main`."""
    MORE = {"result": 1, "damage": 50, "rounds": [], "verifySecs": 9}  # verifySecs is not in the hand-built schema
    run_main, battles = MainOutput.run_main, MainOutput.battles

    def setUp(self):
        self.pool = _descriptor_pool()

    def lines(self, *argv, run=None, n=1):
        return self.run_main(["x.bin", *argv], self.battles() * n, run or [self.MORE] * n)[0]

    def rows(self, lines):
        return [l for l in lines if l.startswith("      ")]

    def test_a_match_with_another_number_is_counted_apart(self):
        lines = self.lines()
        self.assertIn("  #3 .reply mode 0 v5: match, 1 numbers differ", lines)
        i = lines.index("1 of 1 recorded battles reproduce exactly")
        self.assertEqual(lines[i + 1], "0 of 1 recorded battles equal in every number (4 numbers compared)")

    def test_deep_lists_the_number(self):
        self.assertEqual(self.rows(self.lines("--deep")), ["      verifySecs: engine 9, server None"])

    def test_a_battle_that_differs(self):
        off = {"result": 1, "damage": 49, "rounds": []}
        lines = self.lines("--deep", run=[off])
        self.assertIn("  #3 .reply mode 0 v5: differ", lines)
        self.assertIn("0 of 1 recorded battles equal in every number (3 numbers compared)", lines)
        self.assertEqual(self.rows(lines), ["      damage: engine 49, server 50"])

    def test_a_play_that_raises(self):
        lines = self.lines("--deep", run=[RuntimeError("boom")])
        self.assertIn("  #3 .reply mode 0 v5: error", lines)
        self.assertIn("0 of 1 recorded battles equal in every number (0 numbers compared)", lines)
        self.assertEqual(self.rows(lines), [])

    def test_deep_stops_at_40_rows(self):
        many = {"result": 1, "damage": 50, "rounds": [], **{f"x{i:02d}": 1 for i in range(45)}}
        rows = self.rows(self.lines("--deep", run=[many]))
        self.assertEqual(rows, [f"      x{i:02d}: engine 1, server None" for i in range(40)] + ["      +5 more"])

    def test_units_of_a_battle_without_rounds(self):
        lines = self.lines("--units")
        self.assertIn("  #3 .reply mode 0 v5: match, 1 numbers differ", lines)
        self.assertEqual(self.rows(lines), [])

    def test_units_of_an_exact_battle_with_differences(self):
        f = descriptor_pb2.FileDescriptorProto()
        self.pool.FindFileByName("t.proto").CopyToProto(f)
        T = descriptor_pb2.FieldDescriptorProto

        def add(m, name, num, typ, type_name=None, label=T.LABEL_OPTIONAL):
            m.field.add(name=name, number=num, type=typ, type_name=type_name, label=label)
        for name, sub, kind in (("Player", "hid", None), ("UnitKey", "player", ".msg.Player"), ("Pct", "hpPct", None),
                                ("Dyn", "pct", ".msg.Pct"), ("Stat", "damage", None)):
            add(f.message_type.add(name=name), sub, 1, T.TYPE_MESSAGE if kind else T.TYPE_INT64, kind)
        pct, stat = (next(m for m in f.message_type if m.name == n) for n in ("Pct", "Stat"))
        add(pct, "mpPct", 2, T.TYPE_INT64)
        add(stat, "heal", 2, T.TYPE_INT64)
        unit = f.message_type.add(name="Unit")
        for i, (name, kind) in enumerate((("unitKey", "UnitKey"), ("dyn", "Dyn"), ("stat", "Stat")), 1):
            add(unit, name, i, T.TYPE_MESSAGE, f".msg.{kind}")
        rnd = next(m for m in f.message_type if m.name == "BtOutputRound")
        for i, name in enumerate(("selfDyns", "oppoDyns"), 20):
            add(rnd, name, i, T.TYPE_MESSAGE, ".msg.Unit", T.LABEL_REPEATED)
        self.pool = descriptor_pool.DescriptorPool()
        self.pool.Add(f)
        battles = self.battles()
        u = battles[0][3].rounds.add(result=1, damage=50).selfDyns.add()
        u.unitKey.player.hid, u.dyn.pct.hpPct, u.stat.damage = 3, 90, 50
        engine = {"result": 1, "damage": 50, "rounds": [{"result": 1, "damage": 50, "selfDyns": [
            {"unitKey": {"player": {"hid": 3}}, "dyn": {"pct": {"hpPct": 90}}, "stat": {"damage": 49}}]}]}
        lines = self.run_main(["x.bin", "--units"], battles, [engine])[0]
        self.assertIn("  #3 .reply mode 0 v5: match, 1 numbers differ", lines)
        self.assertEqual(self.rows(lines),
                         ["      round 1 selfDyns player:3: engine (90, 0, 49, 0), server (90, 0, 50, 0)"])

    def test_no_rows_without_deep(self):
        self.assertEqual(self.rows(self.lines()), [])

    def test_two_battles_one_equal(self):
        lines = self.lines(run=[{"result": 1, "damage": 50, "rounds": []}, self.MORE], n=2)
        self.assertIn("1 of 2 recorded battles equal in every number (7 numbers compared)", lines)


def _captures_pool():
    """The battle schema of _descriptor_pool plus cs.Dn and push.Push, each carrying a Reply and a Records."""
    p = _descriptor_pool()
    T = descriptor_pb2.FieldDescriptorProto
    for pkg, name in (("cs", "Dn"), ("push", "Push")):
        f = descriptor_pb2.FileDescriptorProto(name=f"{pkg}.proto", package=pkg, syntax="proto3", dependency=["t.proto"])
        m = f.message_type.add(name=name)
        m.field.add(name="reply", number=5, type=T.TYPE_MESSAGE, type_name=".msg.Reply", label=T.LABEL_OPTIONAL)
        m.field.add(name="list", number=6, type=T.TYPE_MESSAGE, type_name=".msg.Records", label=T.LABEL_OPTIONAL)
        p.Add(f)
    return p


def _cls(pool, name):
    return message_factory.GetMessageClass(pool.FindMessageTypeByName(name))


def _reply(pool, seed, ver):
    r = _cls(pool, "msg.Reply")()
    r.data.seed = seed
    r.output.result = 1
    r.output.damage = 50
    r.output.btSvrVersion = ver
    return r


def _dn(pool, *replies, push=False):
    """One frame body: a cs.Dn (or push.Push) holding the replies (one in `reply`, several in `list`)."""
    m = _cls(pool, "push.Push" if push else "cs.Dn")()
    if len(replies) == 1:
        m.reply.CopyFrom(replies[0])
    elif replies:
        m.list.records.extend(replies)
    return body(m.SerializeToString(), 0x06 if push else 0x00)


_GATE_HOST = GATE_UP.split("-")[1].rsplit(".", 2)[0]  # the server address of the shared fixture


def _name(n, host=_GATE_HOST, port=50100):
    return f"{n:03d}_10.0.2.15.5000{n}-{host}.{port}_up.bin"


class CapturesMode(unittest.TestCase):
    """`main --captures` on a temporary root of synthetic connections; battles_in is the real one."""
    OK = {"result": 1, "damage": 50, "rounds": []}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "streams"
        self.root.mkdir()
        self.pool = _captures_pool()

    def put(self, folder, name, up, dn=None):
        d = self.root / folder
        d.mkdir(exist_ok=True)
        (d / name).write_bytes(up)
        if dn is not None:
            (d / name.replace("_up", "_dn")).write_bytes(dn)

    def gate(self, folder, n, *frames, **kw):
        self.put(folder, _name(n, **kw), stream(body(UP_LOGIN)), stream(*frames))

    def layout(self):
        """Case 1: 3 gate streams (3 battles in two frames, a copy of one, none), an own-server gate stream with a
        battle, and a tls connection."""
        p = self.pool
        self.gate("a", 0, _dn(p, _reply(p, 1, 5), _reply(p, 2, 5)), _dn(p, _reply(p, 3, 5), push=True))
        self.gate("a", 1, _dn(p, _reply(p, 1, 5)))
        self.gate("b", 0, body(b""))
        self.gate("b", 1, _dn(p, _reply(p, 9, 5)), host="10.0.2.2", port=5555)
        self.put("b", _name(2), b"\x16\x03\x01\x00\x05hello", b"\x16\x03\x03\x00\x01x")

    def run_main(self, argv, key=KEY, natives=False):
        import contextlib
        import io
        from unittest import mock
        try:
            from gamelab.sim import host, native
        except ImportError:
            self.skipTest("lupa or unicorn missing")
        self.run_calls = mock.Mock(return_value=self.OK)
        device = mock.Mock(unregistered=[], registered=1, library="x", machine=mock.Mock(log_calls=0, registry_writes=0))
        out = io.StringIO()
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool", return_value=self.pool), \
                mock.patch.object(host, "new_runtime", return_value=object()), mock.patch.object(host, "load"), \
                mock.patch.object(host, "run", self.run_calls), \
                mock.patch.object(host, "astar_big_sorts", return_value=0), \
                mock.patch.object(native, "available", return_value=True), \
                mock.patch.object(native, "load_device", return_value=device), \
                mock.patch.object(rb.codec, "request_key", return_value=key), \
                contextlib.redirect_stdout(out):
            self.rc = rb.main(argv)
        return out.getvalue().splitlines()

    def exits(self, argv, **kw):
        with self.assertRaises(SystemExit) as cm:
            self.run_main(argv, **kw)
        self.assertEqual(self.run_calls.call_count, 0) if hasattr(self, "run_calls") else None
        return cm.exception.code

    def one_line_exit(self, argv, *words, **kw):
        code = self.exits(argv, **kw)
        self.assertIsInstance(code, str)
        self.assertNotIn("\n", code)
        for w in words:
            self.assertIn(w, code)
        self.assertNotIn("_dn.bin", code)
        self.assertNotIn("_up.bin", code)
        return code

    def args(self, *more):
        return ["--captures", "--root", str(self.root), *more]

    def test_every_line_of_the_output(self):
        self.layout()
        lines = self.run_main(self.args())
        self.assertEqual(lines, [
            "captures: 2 folders, 5 connections: gate 3, own server 1, aoi 0, tls 1, http 0, other 0 (ports []), empty 0",
            "  a 000: 3 battles",
            "  a 001: 1 battles",
            "gate streams with battles: 2 of 3; battles 4 (3 distinct)",
            "4 recorded battles; btSvrVersion counts {5: 4}; current 5",
            "  a 000 #0 list.records[0] mode 0 v5: match",
            "  a 000 #0 list.records[1] mode 0 v5: match",
            "  a 000 #1 .reply mode 0 v5: match",
            "  a 001 #0 .reply mode 0 v5: match",
            "by btSvrVersion", "  5: 4 of 4 reproduce exactly",
            "by message", "  .reply: 2 of 2 reproduce exactly",
            "  list.records[0]: 1 of 1 reproduce exactly", "  list.records[1]: 1 of 1 reproduce exactly",
            "by mode", "  0: 4 of 4 reproduce exactly", "enumerated by mode {0: 4}",
            "4 of 4 recorded battles reproduce exactly",
            "4 of 4 recorded battles equal in every number (12 numbers compared)",
            "played 4 of 4 enumerated battles; not played 0",
            "open lists of 24 or more nodes: 0"])
        self.assertEqual(self.run_calls.call_count, 4)
        self.assertEqual(self.rc, 0)

    def versions_layout(self):
        p = self.pool
        self.gate("a", 0, _dn(p, _reply(p, 1, 5)), _dn(p, _reply(p, 2, 6)), _dn(p, _reply(p, 3, 6)))

    def test_exclude_and_include_split_the_enumerated_battles(self):
        self.versions_layout()
        ex = self.run_main(self.args("--exclude-bt-version", "6"))
        inc = self.run_main(self.args("--bt-version", "6"))
        self.assertIn("played 1 of 3 enumerated battles; not played 2 (btSvrVersion {6: 2})", ex)
        self.assertIn("played 2 of 3 enumerated battles; not played 1 (btSvrVersion {5: 1})", inc)
        self.assertIn("gate streams with battles: 1 of 1; battles 3 (3 distinct)", ex)
        self.assertIn("gate streams with battles: 1 of 1; battles 3 (3 distinct)", inc)

    def test_pack_splits_the_enumerated_battles(self):
        self.versions_layout()
        with mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True):
            v6 = self.run_main(self.args("--pack", "v6"))
            hot = self.run_main(self.args("--pack", "hotupdate"))
        self.assertIn("played 2 of 3 enumerated battles; not played 1 (btSvrVersion {5: 1})", v6)
        self.assertIn("played 1 of 3 enumerated battles; not played 2 (btSvrVersion {6: 2})", hot)
        self.assertIn("gate streams with battles: 1 of 1; battles 3 (3 distinct)", v6)

    def test_enumerated_modes_ignore_the_filter_and_rows_follow_played_battles(self):
        p = self.pool
        rs = [_reply(p, 1, 5), _reply(p, 2, 6), _reply(p, 3, 6)]
        for r, m in zip(rs, (11, 17, 17)):
            r.data.mode = m
        self.gate("a", 0, _dn(p, *rs[:1]), _dn(p, *rs[1:2]), _dn(p, *rs[2:]))
        with mock.patch.dict(packs.BY_BT_VERSION, {6: "v6"}, clear=True):
            v6 = self.run_main(self.args("--pack", "v6"))
        self.assertEqual(v6[v6.index("by mode"):v6.index("by mode") + 3],
                         ["by mode", "  17: 2 of 2 reproduce exactly", "enumerated by mode {11: 1, 17: 2}"])

    def test_current_only_prints_the_rest_as_not_played(self):
        self.versions_layout()
        lines = self.run_main(self.args("--current-only"))
        self.assertIn("played 2 of 3 enumerated battles; not played 1 (btSvrVersion {5: 1})", lines)

    def test_damaged_official_stream_stops_the_run(self):
        self.layout()
        self.put("b", _name(3), stream(body(UP_LOGIN), body(UP_LOGIN))[:-3], b"")
        self.one_line_exit(self.args(), "b 003")

    def test_unreadable_gate_stream_names_folder_number_and_exception(self):
        self.layout()
        self.gate("b", 5, body(b"\xff\xff\xff"))
        self.one_line_exit(self.args(), "b 005", "DecodeError")

    def test_no_gate_stream_root_not_a_folder_and_no_key_are_one_line_exits(self):
        self.gate("a", 0, body(b""), host="10.0.2.2", port=5555)
        self.put("a", _name(1), b"\x16\x03\x01\x00\x05hello", b"\x16\x03\x03\x00\x01x")
        self.one_line_exit(self.args(), "no official gate")
        self.one_line_exit(["--captures", "--root", str(self.root / "missing")], "not a folder")
        self.one_line_exit(self.args(), "no request key", key=None)

    def test_classify_failure_is_a_one_line_exit(self):
        from unittest import mock
        from tools import capture_coverage as cc
        self.layout()
        with mock.patch.object(cc, "classify", side_effect=PermissionError("/secret/path")):
            code = self.one_line_exit(self.args(), "a 000", "PermissionError")
        self.assertNotIn("/secret", code)

    def test_argparse_errors(self):
        for argv in ([], ["x_dn.bin", "--captures"], ["x_dn.bin", "--root", str(self.root)], ["--captures", "--save"]):
            self.assertEqual(self.exits(argv), 2, argv)

    def test_up_only_gate_stream_counts_and_holds_no_battle(self):
        p = self.pool
        self.gate("a", 0, _dn(p, _reply(p, 1, 5)))
        self.put("a", _name(1), stream(body(UP_LOGIN)))
        lines = self.run_main(self.args())
        self.assertIn("gate streams with battles: 1 of 2; battles 1 (1 distinct)", lines)

    def test_no_battles_at_all(self):
        self.put("a", _name(0), stream(body(UP_LOGIN)))
        lines = self.run_main(self.args())
        self.assertEqual(lines, [
            "captures: 1 folders, 1 connections: gate 1, own server 0, aoi 0, tls 0, http 0, other 0 (ports []), empty 0",
            "gate streams with battles: 0 of 1; battles 0 (0 distinct)",
            "0 recorded battles; btSvrVersion counts {}; current None",
            "by btSvrVersion", "by message", "by mode", "enumerated by mode {}",
            "0 of 0 recorded battles reproduce exactly",
            "0 of 0 recorded battles equal in every number (0 numbers compared)",
            "played 0 of 0 enumerated battles; not played 0",
            "open lists of 24 or more nodes: 0"])
        self.assertEqual(self.rc, 0)

    def test_device_mode_prints_natives_first(self):
        self.layout()
        self.assertEqual(self.run_main(self.args("--natives", "device"))[0], "natives: device")

    def test_default_root_is_under_the_main_work_folder(self):
        from unittest import mock
        from tools import capture_coverage as cc
        self.layout()
        work = Path(self.tmp.name) / "work"
        (work / "captures").mkdir(parents=True)
        self.root.rename(work / "captures" / "streams")
        with mock.patch.object(cc, "main_work", return_value=work):
            lines = self.run_main(["--captures"])
        self.assertIn("played 4 of 4 enumerated battles; not played 0", lines)

    def test_pr_gate_reads_the_totals(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import pr_gate
        self.layout()
        out = "\n".join(self.run_main(self.args()))
        self.assertEqual(pr_gate.replay_counts(out), "4 of 4 exact, deep 4 of 4 (current 5: 4 of 4)")

    def test_work_folder_enumerates_without_damage(self):
        from tools import capture_coverage as cc
        root = cc.main_work() / "captures" / "streams"
        key = rb.codec.request_key()
        try:
            from gamelab.sim import host
        except ImportError:
            self.skipTest("lupa missing")
        if not root.is_dir() or key is None or not host.available():
            self.skipTest("no default capture root, key or decoded pack")
        pool = host.pool()
        gate, counts, _, damaged = rb.capture_streams(root, key)
        self.assertEqual(damaged, [])
        self.assertGreaterEqual(len(gate), 1)
        from gamelab.framing import Framing

        def outputs(m):  # every set singular BtOutput field, whether or not a BtData sits beside it
            n = 0
            for f, v in m.ListFields():
                if f.message_type is None or f.message_type.GetOptions().map_entry:
                    continue
                for x in (v if f.label == f.LABEL_REPEATED else [v]):
                    n += (f.label != f.LABEL_REPEATED and f.message_type.full_name == "msg.BtOutput") + outputs(x)
            return n

        dn_cls, push_cls = _cls(pool, "cs.Dn"), _cls(pool, "push.Push")
        for folder, num, dn in gate:
            if not dn.is_file():
                continue
            walked = 0
            for _, frame in Framing("len:u32be").feed(dn.read_bytes()):
                flag, _, data = rb.codec.open_body(frame, key)
                walked += outputs((push_cls if flag & rb.PUSH == rb.PUSH else dn_cls).FromString(data))
            self.assertEqual(len(list(rb.battles_in(dn, pool, key))), walked, f"{folder} {num:03d}")


class CaptureStreams(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def put(self, name, up, dn=None, folder="a"):
        d = self.root / folder
        d.mkdir(exist_ok=True)
        (d / name).write_bytes(up)
        if dn is not None:
            (d / name.replace("_up", "_dn")).write_bytes(dn)

    def run_(self):
        return rb.capture_streams(self.root, KEY)

    def test_official_gate_listed(self):
        self.put(GATE_UP, stream(body(UP_LOGIN)), stream(body(UP_LOGIN)))
        streams, counts, ports, damaged = self.run_()
        self.assertEqual(streams, [("a", 0, self.root / "a" / GATE_UP.replace("_up", "_dn"))])
        self.assertEqual(counts["gate"], 1)
        self.assertEqual((ports, damaged), ([], []))

    def test_own_server_not_listed(self):
        self.put(OWN_UP, stream(body(UP_LOGIN)), stream(body(UP_LOGIN)))
        streams, counts, _, _ = self.run_()
        self.assertEqual((streams, counts["own server"], counts["gate"]), ([], 1, 0))

    def test_own_server_truncated_is_own_not_damaged(self):
        self.put(OWN_UP, stream(body(UP_LOGIN), body(UP_LOGIN))[:-3], b"")
        streams, counts, _, damaged = self.run_()
        self.assertEqual((streams, damaged, counts["own server"], counts["damaged"]), ([], [], 1, 0))

    def test_official_truncated_is_damaged(self):
        self.put(GATE_UP, stream(body(UP_LOGIN), body(UP_LOGIN))[:-3], b"")
        streams, counts, _, damaged = self.run_()
        self.assertEqual((streams, damaged, counts["damaged"]), ([], [("a", 0)], 1))

    def test_other_kinds_counted_not_listed(self):
        self.put("000_1.1.1.1.5000-2.2.2.2.443_up.bin", b"\x16\x03\x01\x00\x05hello", b"\x16\x03\x03\x00\x01x")
        self.put("001_1.1.1.1.5001-2.2.2.2.80_up.bin", b"GET / HTTP/1.1\r\n\r\n", b"HTTP/1.1 200 OK\r\n")
        self.put("002_1.1.1.1.5002-2.2.2.2.8012_up.bin", b"\xff\xff\xff\xff junk", b"\xff\xff\xff\xff")
        self.put("003_1.1.1.1.5003-2.2.2.2.443_up.bin", b"", b"")
        self.put("004_1.1.1.1.5004-2.2.2.2.7000_up.bin", stream(body(f_varint(1, 1) + f_bytes(10, b"\x08\x01"))), b"")
        streams, counts, ports, damaged = self.run_()
        self.assertEqual(streams, [])
        for k in ("tls", "http", "other", "empty"):
            self.assertEqual(counts[k], 1, k)
        self.assertEqual(counts["aoi"], 1)
        self.assertEqual((ports, damaged), ([8012], []))

    def test_up_only_gate_listed_with_missing_dn(self):
        self.put(GATE_UP, stream(body(UP_LOGIN)))
        streams, counts, _, _ = self.run_()
        self.assertEqual((len(streams), counts["gate"]), (1, 1))
        self.assertFalse(streams[0][2].exists())

    def test_order_and_ignored_entries(self):
        self.put(GATE_UP.replace("000", "001", 1), stream(body(UP_LOGIN)), folder="b")
        self.put(GATE_UP, stream(body(UP_LOGIN)), folder="b")
        self.put(GATE_UP, stream(body(UP_LOGIN)), folder="a")
        (self.root / "empty").mkdir()
        (self.root / "loose_up.bin").write_bytes(stream(body(UP_LOGIN)))
        streams, counts, _, _ = self.run_()
        self.assertEqual([(f, n) for f, n, _ in streams], [("a", 0), ("b", 0), ("b", 1)])
        self.assertEqual(sum(counts.values()), 3)

    def test_battle_digest(self):
        P = _pool()
        D = P["Outer"].DESCRIPTOR.file.pool
        from google.protobuf import message_factory
        Data = message_factory.GetMessageClass(D.FindMessageTypeByName("msg.BtData"))
        Out = message_factory.GetMessageClass(D.FindMessageTypeByName("msg.BtOutput"))
        a, b = Data(seed=1, mode=2), Data(seed=1, mode=2)
        o = Out(result=1, damage=5)
        self.assertEqual(rb.battle_digest(a, o), rb.battle_digest(b, Out(result=1, damage=5)))
        self.assertNotEqual(rb.battle_digest(a, o), rb.battle_digest(Data(seed=2, mode=2), o))
        self.assertEqual(len(rb.battle_digest(a, o)), 64)


if __name__ == "__main__":
    unittest.main()
