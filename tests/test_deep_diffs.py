"""tools.replay_battles.deep_diffs: every number of a battle output, engine against server (SIM-19). Hand-built data."""
import copy
import unittest

from tools.replay_battles import deep_diffs, outcome_of_engine

W = {"result": 1, "damage": 50, "battleSecs": 30, "btSvrVersion": 126012, "control": 2, "isBtSkipped": False,
     "items": [], "verifySecs": 30,
     "rounds": [{"result": 1, "damage": 50, "battleMs": 30500, "Input": {"roundID": 1, "ops": [5, 9]},
                 "selfDyns": [{"unitKey": {"player": {"hid": 11}},
                               "stat": {"damage": 50, "kill": 1, "heal": 0, "defend": 7, "hpLoss": 0},
                               "dyn": {"pct": {"hpPct": 9000, "mpPct": 0}, "hpMax": 100}}],
                 "oppoDyns": []}]}


class DeepDiffs(unittest.TestCase):
    def setUp(self):
        self.w = copy.deepcopy(W)
        self.e = copy.deepcopy(W)
        del self.e["control"]
        self.e["btSvrVersion"] = 126004
        self.round = self.e["rounds"][0]
        self.unit = self.round["selfDyns"][0]

    def diff(self):
        return deep_diffs(self.e, self.w)

    def test_equal_outputs_count_every_leaf(self):
        self.assertEqual(self.diff(), (20, []))

    def test_absent_equals_default(self):
        del self.e["isBtSkipped"], self.e["items"], self.round["oppoDyns"]
        del self.unit["stat"]["heal"], self.unit["stat"]["hpLoss"], self.unit["dyn"]["pct"]["mpPct"]
        self.assertEqual(self.diff(), (20, []))

    def test_empty_table_equals_a_sub_message_of_defaults(self):
        self.round["Input"] = []
        self.w["rounds"][0]["Input"] = {"roundID": 0, "ops": []}
        self.assertEqual(self.diff()[1], [])

    def test_empty_table_against_a_filled_sub_message(self):
        self.round["Input"] = []
        self.assertEqual(self.diff()[1], [
            ("rounds[0].Input.ops.len", 0, 2), ("rounds[0].Input.ops[0]", None, 5),
            ("rounds[0].Input.ops[1]", None, 9), ("rounds[0].Input.roundID", None, 1)])

    def test_one_leaf_off(self):
        self.unit["stat"]["damage"] = 49
        self.assertEqual(self.diff(), (20, [("rounds[0].selfDyns[0].stat.damage", 49, 50)]))

    def test_numbers_compare_by_value(self):
        self.e["damage"] = 50.0
        self.assertEqual(self.diff(), (20, []))
        self.e["damage"] = 50.5
        self.assertEqual(self.diff(), (20, [("damage", 50.5, 50)]))
        self.e["damage"] = 50
        self.e["isBtSkipped"], self.w["isBtSkipped"] = True, 1
        self.assertEqual(self.diff(), (20, []))

    def test_a_longer_list(self):
        self.round["selfDyns"].append(copy.deepcopy(self.unit))
        p = "rounds[0].selfDyns"
        self.assertEqual(self.diff()[1], [
            (p + ".len", 2, 1), (p + "[1].dyn.hpMax", 100, None), (p + "[1].dyn.pct.hpPct", 9000, None),
            (p + "[1].stat.damage", 50, None), (p + "[1].stat.defend", 7, None), (p + "[1].stat.kill", 1, None),
            (p + "[1].unitKey.player.hid", 11, None)])

    def test_version_label_only_at_the_top(self):
        self.assertEqual(deep_diffs({"btSvrVersion": 1}, {"btSvrVersion": 2}), (0, []))
        self.assertEqual(deep_diffs({"ext": {"x": {"btSvrVersion": 1}}}, {"ext": {"x": {"btSvrVersion": 2}}}),
                         (1, [("ext.x.btSvrVersion", 1, 2)]))

    def test_control_is_compared_only_when_the_engine_fills_it(self):
        self.assertEqual(self.diff(), (20, []))
        for value, want in ((0, (20, [])), (1, (21, [("control", 1, 2)])), (2, (21, []))):
            self.e["control"] = value
            self.assertEqual(self.diff(), want, value)

    def test_control_rule_only_at_the_top(self):
        self.assertEqual(deep_diffs({}, {"ext": {"control": 2}}), (1, [("ext.control", None, 2)]))

    def test_type_mismatch_is_one_diff_without_descent(self):
        for value in (5, {}):
            self.e["rounds"] = value
            self.assertEqual(self.diff(), (6, [("rounds", value, self.w["rounds"])]), value)

    def test_text_is_not_bytes(self):
        self.assertEqual(deep_diffs({"s": "ab"}, {"s": b"ab"}), (1, [("s", "ab", b"ab")]))

    def test_empty_inputs(self):
        self.assertEqual(deep_diffs({}, {}), (0, []))
        self.assertEqual(deep_diffs([], {}), (0, []))

    def test_mixed_key_types(self):
        self.assertEqual(deep_diffs({1: 2, "a": 3}, {1: 2, "a": 3}), (2, []))

    def test_no_diff_implies_the_outcome_verdict(self):
        self.assertEqual(self.diff()[1], [])
        self.assertEqual(outcome_of_engine(self.e), (1, 50, 30, [(1, 50)]))
        self.assertEqual(outcome_of_engine(self.w), (1, 50, 30, [(1, 50)]))


if __name__ == "__main__":
    unittest.main()
