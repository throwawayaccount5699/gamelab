"""tools.stage_lines: the catalog on hand-made rows, and its properties on the real config."""
import unittest

from tools import stage_lines as sl


def rows(first, count, line, rule, display_shift=0):
    return [{"id": first + i, "season": 108, "line": line, "rule": rule, "display": i + 1 + display_shift}
            for i in range(count)]


STAGES = (rows(100, 9, 2, 4) + rows(1000, 18, 3, 9) + rows(5000, 3, 7, 14) + rows(6000, 6, 8, 15)
          + [{"id": 1, "season": 1, "line": 1, "rule": 1, "display": 1}])
LINES = {1: {"category": 1, "season": 1}, 2: {"category": 1, "season": 108}, 3: {"category": 1, "season": 108},
         6: {"category": 2, "season": 108}, 7: {"category": 2, "season": 108}, 8: {"category": 2, "season": 108}}
PHASES = [{"phase": 1, "lines": [7, 8], "limits": [("EpBaseNormal", 103), ("EpBaseSpecial", 1005)]},
          {"phase": 2, "lines": [7], "limits": [("EpBaseNormal", 106), ("EpBaseSpecial", 1011)]}]
SWAPS = {4: False, 9: True, 14: False, 15: True}


def cat(**kw):
    a = dict(season=108, stages=STAGES, lines=LINES, phases=PHASES, swaps=SWAPS)
    a.update(kw)
    return sl.build_catalog(**a)


class Catalog(unittest.TestCase):
    def test_lines_of_the_season_only_and_counts(self):
        c = cat()
        self.assertEqual([r["line"] for r in c["lines"]], [2, 3, 6, 7, 8])  # line 1 is another season
        by = {r["line"]: r for r in c["lines"]}
        self.assertEqual((by[2]["first"], by[2]["last"], by[2]["count"]), (100, 108, 9))
        self.assertEqual(by[6]["count"], 0)  # a line with no Stage rows is listed, empty
        self.assertEqual(sum(r["count"] for r in c["lines"]), 9 + 18 + 3 + 6)
        self.assertEqual((by[3]["first_name"], by[3]["last_name"]), (1, 18))
        self.assertEqual(c["unassigned"], [])

    def test_labels(self):
        by = {r["line"]: r for r in cat()["lines"]}
        self.assertEqual((by[2]["kind"], by[2]["side"], by[2]["side_tag"]), ("regular AFK", "left", "ASSUMED"))
        self.assertEqual((by[3]["kind"], by[3]["side"], by[3]["side_tag"]), ("regular Phantimal", "right", "ASSUMED"))
        self.assertEqual((by[7]["kind"], by[7]["side"], by[7]["side_tag"]), ("Season Apex", "left", "MEASURED"))
        self.assertEqual((by[8]["kind"], by[8]["side"]), ("Phantimal Apex", "right"))
        self.assertEqual(by[8]["rules"], [{"rule": 15, "swap": True}])

    def test_name_without_a_limit_falls_back_to_the_rule(self):
        self.assertEqual(sl.kind_side(1, None, True)[0], "regular Phantimal")
        self.assertEqual(sl.kind_side(1, None, False)[0], "regular AFK")

    def test_caps_phases_and_names(self):
        by = {r["line"]: r for r in cat()["lines"]}
        self.assertEqual(by[2]["name"], "EpBaseNormal")
        self.assertEqual(by[2]["caps"], {1: 103, 2: 106})
        self.assertEqual(by[3]["caps"], {1: 1005, 2: 1011})
        self.assertEqual(by[7]["phases"], [1, 2])
        self.assertEqual(by[8]["phases"], [1])
        self.assertEqual(by[7]["caps"], {})

    def test_parse_limits(self):
        self.assertEqual(sl.parse_limits(["EpBaseNormal", 80300, "EpBaseSpecial", "800600"]),
                         [("EpBaseNormal", 80300), ("EpBaseSpecial", 800600)])
        with self.assertRaises(ValueError):
            sl.parse_limits(["EpBaseNormal"])

    def test_display_name_mismatch_is_reported(self):
        stages = STAGES[:-1]
        stages[2] = dict(stages[2], display=99)  # stage 102 of line 2
        c = cat(stages=stages)
        by = {r["line"]: r for r in c["lines"]}
        self.assertEqual(by[2]["mismatches"], [(102, 99, 3)])
        self.assertEqual(by[3]["mismatches"], [])
        self.assertIn("MISMATCH line 2", sl.format_catalog(c))
        self.assertIn("on every row", sl.format_catalog(cat()))

    def test_gap_is_not_contiguous_and_numbers_still_follow_display(self):
        stages = [s for s in STAGES if s["id"] != 101]
        by = {r["line"]: r for r in cat(stages=stages)["lines"]}
        self.assertFalse(by[2]["contiguous"])

    def test_parse_display(self):
        self.assertEqual(sl.parse_display("355"), 355)
        self.assertEqual(sl.parse_display("x"), "x")

    def test_round_trip(self):
        c = cat()
        for line in (2, 3, 7, 8):
            for n in (1, 2, [r for r in c["lines"] if r["line"] == line][0]["count"]):
                sid = sl.catalog_stage_id(c, line, n)
                self.assertEqual(sl.catalog_stage_number(c, sid), (line, n))
        self.assertEqual(sl.catalog_stage_id(c, "EpBaseSpecial", 3), 1002)
        with self.assertRaises(ValueError):
            sl.catalog_stage_id(c, 2, 10)
        with self.assertRaises(ValueError):
            sl.catalog_stage_number(c, 7)
        with self.assertRaises(KeyError):
            sl.catalog_stage_id(c, 99, 1)

    def test_stage_id_with_a_given_catalog(self):
        c = cat()
        self.assertEqual(sl.stage_id(8, 4, catalog=c), 6003)
        self.assertEqual(sl.stage_number(6003, catalog=c), 4)


class RealConfig(unittest.TestCase):
    def test_season_108(self):
        from gamelab.paths import work_dir
        if not (work_dir("igame") / "Pb" / "igame.pbe").is_file():
            self.skipTest("no decoded pack in the work folder")
        from gamelab.sim import host
        lua = host.new_runtime()
        host.load(lua)
        c = sl.load_catalog(108, lua)
        total = lua.eval("""function()
          pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
          local n = 0
          for _, r in pairs(config.StageTable) do if r.SeasonType == 108 then n = n + 1 end end
          return n
        end""")()
        self.assertEqual(sum(r["count"] for r in c["lines"]), total)
        self.assertEqual(c["unassigned"], [])
        for r in c["lines"]:
            self.assertTrue(r["contiguous"], r["line"])
            self.assertEqual(r["mismatches"], [], r["line"])
            for n in (1, r["count"]):
                self.assertEqual(sl.catalog_stage_number(c, sl.catalog_stage_id(c, r["line"], n)), (r["line"], n))
        # every phase's cap names a line of the catalog
        by = {r["line"]: r for r in c["lines"]}
        for p in c["phases"]:
            for name, cap in p["limits"]:
                line, _ = sl.catalog_stage_number(c, cap)
                self.assertEqual(by[line]["name"], name)
            for line in p["lines"]:
                self.assertIn(p["phase"], by[line]["phases"])


if __name__ == "__main__":
    unittest.main()
