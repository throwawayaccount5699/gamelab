"""tools.card_tables: a stub runtime with made-up rows, and (skipped without the work folder) the real config."""
import json
import tempfile
import unittest
from pathlib import Path

from tools import card_rules as cr
from tools import card_tables as ct

try:
    from lupa import lua54
except ImportError:  # pragma: no cover
    lua54 = None

STUB = """
local rows = {
  Unit = {[1] = {IconSquare = 'a.png', IconInBattle = nil, HeroTagID = 2, SubordinateID = {}, DisplayName = 'U1'}},
  UnitTag = {[2] = {Icon = 'tag.png'}},
  HeroSkin = {[5] = {UnitID = 1, HeroSkinListIcon = 's.png'}},
  Gem = {[10] = {GemQuality = 3, SeriesIndex = 0, HeroID = 1},
         [11] = {GemQuality = 6, SeriesIndex = 7, GemIcon = 'logo7.png', HeroID = 1}},
  GemSeriesTeam = {[7] = {SeriesId = 7, SeriesTeamName = 'Seven'}},
  GemQuality = {[3] = {Quality = 3, IdolTowerShow = 'Test Charm III'}, [6] = {Quality = 6, IdolTowerShow = 'Test Charm VI+'}},
  GemSuit = {[1] = {[4] = {}, [6] = {}}},
  Exclusive = {[1] = {HeroID = 1}},
  ExclusiveCommonLevel = {[1] = {Level = 0, StarNum = 1, StarLevel = 's.png'}},
  Fairy = {[900] = {FairyID = 900, Icon = 'f.png', DisplayName = 'Relic'}},
  Param = {[1] = {}},
  UnitQualityLevel = {[3] = {Quality = 3, DisplayName = 'Rare'}},
}
ed = {ConfigMgr = {LoadConfigFile = function() end},
      getDataTable = function(n) if SKIP == n then return nil end return rows[n] end,
      lookupDataTable = function() return 240 end,
      HeroIconConfig = {QualityBg = {[3] = 'bg3'}, QualityIcon = {[3] = 'st3'}, QualityPlusIcon = {[3] = {'t', 'b'}}}}
if not NO_ICONS then
  local icons = {[4] = 'c4.png', [6] = 'c6.png'}
  local full = 'cs.png'
  ed.HeroIconGem = {SetData = function() return icons, full end}
end
"""


def runtime(skip=None, no_icons=False):
    lua = lua54.LuaRuntime()
    lua.globals().SKIP, lua.globals().NO_ICONS = skip, no_icons
    lua.execute(STUB)
    return lua


@unittest.skipIf(lua54 is None, "lupa is not installed")
class Stub(unittest.TestCase):
    def test_shapes(self):
        t = ct.read(runtime())
        self.assertEqual(t["gem"], {"10": [3, 0], "11": [6, 7]})
        self.assertEqual(t["gem_icon"], {"10": "", "11": "logo7.png"})  # a Gem row with no GemIcon gives ""
        self.assertEqual((t["series_name"], t["series_logo"]), ({"7": "Seven"}, {"7": "logo7.png"}))
        self.assertEqual(t["gem_tier"]["6"], "Test Charm VI+")  # the full name
        self.assertEqual(cr.tier_word(t["gem_tier"]["6"]), "VI+")
        self.assertEqual(t["gem_suit_min"], {"1": 4})
        self.assertEqual(t["unit"]["1"], {"icon": "a.png", "battle_icon": False, "tag": 2, "sub": []})
        self.assertEqual((t["names"]["unit"], t["names"]["artifact"], t["names"]["quality"]),
                         ({"1": "U1"}, {"900": "Relic"}, {"3": "Rare"}))
        self.assertEqual(t["charm_sprites"], {"4": "c4.png", "6": "c6.png", "series": "cs.png"})
        self.assertEqual(t["frame_sprites"], {})

    def test_text_none_is_config_text(self):
        class Up:
            def tr(self, s):
                return s.upper(), "en"
        self.assertEqual(ct.read(runtime())["series_name"]["7"], "Seven")
        t = ct.read(runtime(), Up())
        self.assertEqual((t["series_name"]["7"], t["names"]["unit"]["1"], t["gem_tier"]["3"]), ("SEVEN", "U1", "TEST CHARM III"))

    def test_missing_hero_icon_gem(self):
        t = ct.read(runtime(no_icons=True))
        self.assertEqual(t["charm_sprites"], {})
        self.assertTrue(any("no charm icons" in n for n in t["notes"]))

    def test_table_that_does_not_load(self):
        with self.assertRaisesRegex(cr.CardError, "GemSeriesTeam"):
            ct.read(runtime(skip="GemSeriesTeam"))

    def test_json_serialisable_and_rules_run_on_it(self):
        t = ct.read(runtime())
        json.dumps(t)
        self.assertEqual(cr.charm_set([11, 11, 11], t)["kind"], "set")
        self.assertEqual(cr.charm_set([11, 11, 11], t)["tier"], "VI+")

    def test_frames(self):
        t = ct.read(runtime())
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(ct.frames(d))
            Path(d, "card_frames.json").write_text(json.dumps({"frames": {"12": "p.png"}}), encoding="utf-8")
            self.assertEqual(ct.attach_frames(t, ct.frames(d))["frame_sprites"], {"12": "p.png"})
        self.assertEqual(ct.attach_frames(t, None)["frame_sprites"], {})

    def test_triples_deterministic(self):
        pool = {0: [1, 2], 7: [3, 4, 5]}
        self.assertEqual(ct.triples(pool, 20, 1), ct.triples(pool, 20, 1))
        self.assertEqual(len(ct.triples(pool, 20, 1)), 20)


def _real():
    from gamelab.paths import work_dir
    try:
        w = work_dir()
    except Exception:
        w = None
    if lua54 is None or w is None or not Path(w, "igame").is_dir():
        raise unittest.SkipTest("no work folder with the decoded client")
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    from tools.stage_pngs import english_text
    text = english_text()
    if text is None:
        raise unittest.SkipTest("no language table in the work folder")
    return lua, ct.read(lua, text)


class GameData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lua, cls.t = _real()

    def test_every_set_has_row_logo_name(self):
        used = {str(s) for _, s in self.t["gem"].values() if s}
        for s in used:
            self.assertTrue(self.t["series_name"].get(s), f"series {s} has no name")
            self.assertTrue(self.t["series_logo"].get(s), f"series {s} has no logo")

    def test_tier_words(self):
        self.assertTrue(self.t["gem_tier"])
        for q, name in self.t["gem_tier"].items():
            self.assertTrue(cr.tier_word(name), f"quality {q}: {name!r}")

    def test_parity(self):
        set_ok, suit_ok, total, true_cases, per = ct.parity(self.lua, self.t)
        self.assertEqual((set_ok, suit_ok, total), (3000, 3000, 3000))
        self.assertTrue(all(n >= 100 for n in per), per)


if __name__ == "__main__":
    unittest.main()
