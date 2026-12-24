"""gamelab.web.heroes on a hand-written Lua `ed` (invented heroes and numbers), fake lua/host objects and an
in-memory history table. No game files; the Lua cases skip without lupa."""
import io
import json
import sqlite3
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

from gamelab import names
from gamelab.web import clientlua, heroes, probe

try:
    from lupa import lua54
except ImportError:  # pragma: no cover
    lua54 = None

# Invented client: ATK grows with level and EP, but only when the hero table is fresh (the real constructor writes
# stdLvMerged back, so a reused table would change the numbers). Hero 7 has MaxQuality 2; level above 800 raises.
ED = """
LOGS = {}
PB_ENUMS = {['.enumx.UnitType'] = {by = {UnitType_Hero = 1}}}
ed = {ConfigMgr = {LoadConfigFile = function() end}}
local units = {
  [7] = {ID = 7, Name = 'x7', DisplayName = 'sn7', DisplayTitle = 't', Description = 'd', HeroTagID = 2, UnitJob = 3,
         UnitRarity = 4, DamageType = 'AD', IsMelee = true, MaxQuality = 2, UnitType = 1, Enable = true, SubordinateID = {70}},
  [8] = {ID = 8, MaxQuality = 1, UnitType = 1, Enable = false},
  [9] = {ID = 9, MaxQuality = 1, UnitType = 5, Enable = true},
}
function ed.getDataTable(n)
  if n == 'Unit' then return units end
  if n == 'GalleryHero' then return {[7] = {ID = 7}} end
  if n == 'UnitTime' then return {[7] = {ID = 7, EnableTime = 5}} end
  return {}
end
INF = false
function ed.calculateHeroAttributesAndGs(h)
  if h.level > 800 then error('level') end
  local stale = h.stdLvMerged ~= nil
  h.stdLvMerged = true
  local atk = math.min(h.level, 300) + h.epLevel + h.quality + (stale and 1000 or 0)
  if INF then atk = math.huge end
  return {ATK = atk, ARM = 5, LABEL = 'text'}, atk * 2, atk * 2 - 0.5
end
"""


def bare(code=""):
    lua = lua54.LuaRuntime()
    lua.execute(ED + code)
    return lua


@unittest.skipIf(lua54 is None, "lupa not installed")
class LuaTest(unittest.TestCase):
    def test_hero_rows(self):
        rows = heroes.hero_rows(bare())
        self.assertEqual([r["id"] for r in rows], [7])  # not disabled, not another UnitType
        r = rows[0]
        self.assertEqual((r["max_quality"], r["gallery"], r["enable_time"], r["subs"], r["melee"]), (2, True, 5, [70], True))

    def test_fresh_hero_table_each_point(self):
        g = heroes.stat_grid(bare(), 7, 1)
        self.assertEqual(len(g["rows"]), heroes.POINTS)
        self.assertEqual(g["keys"], ["ATK"])
        self.assertEqual(g["base"], {"ARM": 5, "ATK": 2})
        self.assertEqual([r[4] for r in g["rows"] if r[1] == 0][:3], [2, 11, 21])  # never +1000: no stale table
        self.assertEqual(g["rows"][-1][:2], [300, 3000])

    def test_max_quality_two_gives_two_grids_and_flat(self):
        rows, expected, errors, flat, n = heroes.grid_all(bare())
        self.assertEqual((rows, expected, errors, flat, n), (2 * heroes.POINTS, 2 * heroes.POINTS, 0, 1, 1))

    def test_quality_and_level_limits(self):
        lua = bare()
        for args in ((7, 0), (7, 3)):
            with self.assertRaises(clientlua.ClientError):
                heroes.stat_grid(lua, *args)
        for bad in ((801, 0, 1), (10, 3001, 1), (10, 0, 0), (10, 0, 5, 2)):
            with self.assertRaises(clientlua.ClientError):
                heroes.check_point(*bad)
        with self.assertRaises(clientlua.ClientError):
            heroes.calc(lua, 7, 801, 0, 1)

    def test_logged_error_is_a_failure(self):
        lua = bare("local f = ed.calculateHeroAttributesAndGs; "
                   "ed.calculateHeroAttributesAndGs = function(h) LOGS[#LOGS + 1] = 'E boom'; return f(h) end")
        with self.assertRaises(clientlua.ClientError):
            heroes.stat_grid(lua, 7, 1)
        rows, expected, errors, flat, n = heroes.grid_all(lua)
        self.assertEqual((rows, errors, flat), (0, 2, 0))

    def test_non_finite_values_become_none(self):
        g = heroes.stat_grid(bare("INF = true"), 7, 1)
        self.assertIsNone(g["base"]["ATK"])
        self.assertTrue(all(r[2] is None for r in g["rows"]))
        self.assertIsNone(heroes.finite(float("nan")))
        self.assertIsNone(heroes.finite(False))
        self.assertEqual(heroes.finite(0), 0)

    def test_flat_from_cap(self):
        self.assertTrue(heroes.flat_from_cap(bare(), 7, 1))
        lua = bare("local f = ed.calculateHeroAttributesAndGs; ed.calculateHeroAttributesAndGs = "
                   "function(h) local a, g, b = f(h); if h.level > 300 then a.ATK = a.ATK + 1 end; return a, g, b end")
        self.assertFalse(heroes.flat_from_cap(lua, 7, 1))

    def test_calc_with_rule_uses_calculate_hero_unit(self):
        lua = bare("ed.calculateHeroUnit = function(h, rule) return {attribs = {ATK = rule}, gs = rule * 3, gs_base = 1} end")
        r = heroes.calc(lua, 7, 10, 0, 1, rule=4)
        self.assertEqual((r["attribs"], r["power"], r["power_base"]), ({"ATK": 4}, 12, 1))
        self.assertEqual(heroes.calc(lua, 7, 10, 0, 1)["attribs"], {"ATK": 11, "ARM": 5})

    def test_attr_rows_and_labels(self):
        lua = bare("""
          T = function(k, s) return 'EN:' .. s end
          local orig = ed.getDataTable
          function ed.getDataTable(n)
            if n == 'UnitAttr' then return {[1] = {Name = 'ATK', Tips = 'plain', Label = '', Decimal = 1, IsDisplay = true, DisplayOrder = 3}} end
            if n == 'Job' then return {[3] = {Name = 3, DisplayName = 'job text'}} end
            return orig(n)
          end""")
        text = names.Text(None)
        rows = heroes.attr_rows(lua, text, keys=["ATK", "ZZZ"])
        self.assertEqual([(r["key"], r["has_row"]) for r in rows], [("ATK", True), ("ZZZ", False)])
        self.assertEqual(rows[0]["tips"], {"src": "plain", "en": "plain", "status": "plain"})
        self.assertEqual(rows[0]["label"]["status"], "empty")
        self.assertEqual((rows[0]["decimal"], rows[0]["is_display"], rows[0]["display_rule"]), (1, True, None))
        jobs = [r for r in heroes.label_rows(lua, text) if r["kind"] == "job"]
        self.assertEqual(jobs, [{"kind": "job", "id": 3, "src": "job text", "en": "job text", "status": "plain"}])


@unittest.skipIf(lua54 is None, "lupa not installed")
class TextTest(unittest.TestCase):
    """`_text` on a bare client: `T` returns the source for a string it does not know, as the real one does."""
    A, B = "\u7532\u4e59", "\u4e19\u4e01"

    def runtime(self, extra=""):
        lua = lua54.LuaRuntime()
        lua.execute("LOGS = {}\nfunction T(k, s) return s end\n" + extra)
        return lua

    def test_a_split_string_shows_the_names_translation_never_the_source(self):
        from gamelab import langdb
        table = langdb.parse(langdb.build([(langdb.text_key(self.A), "Aone"), (langdb.text_key(self.B), "Btwo")]))
        text = names.Text(table)
        got = heroes._text(self.runtime(), text, f"{self.A};{self.B}")
        self.assertEqual((got["en"], got["status"]), ("Aone;Btwo", "split"))
        got = heroes._text(self.runtime(), text, f"{self.A};\u620a")  # one part misses: the whole string is a miss
        self.assertEqual(got["status"], "miss")

    def test_a_shown_text_that_still_holds_cjk_is_a_miss(self):
        from gamelab import langdb
        table = langdb.parse(langdb.build([(langdb.text_key(self.A), "tr\u4e59")]))  # a bad table row
        got = heroes._text(self.runtime(), names.Text(table), self.A)
        self.assertEqual(got["status"], "miss")

    def test_a_client_error_logged_by_t_is_a_client_error(self):
        lua = self.runtime("function T(k, s) LOGS[#LOGS + 1] = 'E boom'; return s end")
        with self.assertRaises(clientlua.ClientError):
            heroes._text(lua, names.Text(None), "plain")
        self.assertEqual(heroes._text(lua, names.Text(None), "")["status"], "empty")  # no source: T is not called


class FakeLua:
    def __init__(self):
        self.g = SimpleNamespace(HERO_PROBE_ON=False, HERO_PROBE_OUT=None)
        self.executed = []

    def globals(self):
        return self.g

    def execute(self, code):
        self.executed.append(code)

    def eval(self, code):
        return code


class FakeHost:
    def __init__(self, units=None, fail=None, tick=True):
        self.units, self.fail, self.tick = units, fail, tick

    def to_py(self, v):
        return v

    def run(self, lua, msg, ults=None):
        assert lua.g.HERO_PROBE_ON is True
        if self.fail:
            raise self.fail
        if self.tick:
            lua.g.HERO_PROBE_OUT = self.units
            raise RuntimeError("Lua: " + probe.SENTINEL)
        return {}


def unit(tid, gs, **kw):
    u = {"tid": tid, "level": 1, "epLevel": 0, "quality": 1, "fixed_attribs": {"ATK": 1.0}, "attribs": {}, "gs": gs}
    u.update(kw)
    return u


class BattleTest(unittest.TestCase):
    def units(self, host, strict=True):
        lua = FakeLua()
        with mock.patch.object(heroes, "_host", return_value=host):
            return lua, heroes.battle_units(lua, lambda: host.run(lua, None), strict)

    def test_units_recorded_and_probe_cleared(self):
        raw = [{"tid": 5, "gs": 10.4, "level": 1, "fixed_attribs": {"ATK": float("inf")}, "attribs": {"ARM": 2}}]
        lua, out = self.units(FakeHost(raw))
        self.assertIs(lua.g.HERO_PROBE_ON, False)
        self.assertIn("HERO_ORIG_TICK", lua.executed[0])
        self.assertEqual((out[0]["gs"], out[0]["fixed_attribs"], out[0]["attribs"]), (10.4, {"ATK": None}, {"ARM": 2}))

    def test_other_error_and_no_tick(self):
        with self.assertRaises(probe.ProbeError):
            self.units(FakeHost(fail=ValueError("x")))
        with self.assertRaises(probe.ProbeError):
            self.units(FakeHost(tick=False))
        with self.assertRaises(probe.ProbeError):  # not strict: it may return, but must have recorded units
            self.units(FakeHost(tick=False), strict=False)

    def test_runtime_replaced_after_a_non_sentinel_error(self):
        state = {}
        made = []
        host = FakeHost(fail=ValueError("x"))
        host.stage = lambda lua, group, hs, seed, slots=None: {"data": {}}
        with mock.patch.object(heroes, "_host", return_value=host), \
                mock.patch.object(heroes, "new_runtime", side_effect=lambda: made.append(FakeLua()) or made[-1]):
            play = heroes._one_hero(state)
            with self.assertRaises(probe.ProbeError):
                play(5, 10, 0, 1, {"rule": 4, "group": 9})
            self.assertIsNone(state["lua"])
            host.fail = None
            host.units = [unit(6, 1.0), unit(5, 2.0)]  # a subordinate has a player key too: match by tid
            self.assertEqual(play(5, 10, 0, 1, {"rule": 4, "group": 9})["gs"], 2.0)
        self.assertEqual(len(made), 2)

    def test_compare_battles_rounds_power_and_reports_attributes(self):
        hs = [{"id": 5, "max_quality": 3}]
        rules = [{"rule": 4, "group": 1}, {"rule": 5, "group": 2}]
        seen = []

        def play(tid, level, ep, q, rule):
            seen.append((level, ep, q, rule["rule"]))
            if rule["rule"] == 5:
                raise probe.ProbeError("no tick")
            return unit(tid, 100.4, fixed_attribs={"ATK": 2.0})

        out = heroes.compare_battles(hs, rules, play, lambda t, lv, ep, q, rule: {
            "power": 100.0, "attribs": {"ATK": 1.0 if lv == 240 else 2.0}})
        self.assertEqual((out["total"], out["power_equal"], out["attrs_equal"]), (4, 2, 1))  # attributes are not gated
        self.assertEqual(len(out["failures"]), 2)
        self.assertEqual(seen[0], (240, 0, 3, 4))  # quality min(9, max), then min(13, max)
        self.assertEqual(seen[2], (300, 500, 3, 4))

    def test_season_compare(self):
        units = [unit(1, 100.4), unit(2, 99.0), unit(3, 5.0)]  # a subordinate, tid 3, is in units, not in the roster
        good, wrong, left = heroes.season_compare(units, {1: 100, 2: 100, 4: 50, 5: 0}, True)
        self.assertEqual((good, sorted(wrong), sorted(left)), ([1], [2], [4, 5]))
        self.assertEqual(heroes.season_compare(units, {1: 100}, False), ([], {}, [1]))  # rule without UseEpGrowth

    def test_stored_picks_keep_battles_that_add_a_hero(self):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE battles (battle_key, pack_hash, rule, units, result)")
        rows = [("a", [1, 2]), ("b", [2]), ("c", [2, 3]), ("d", [1, 3])]  # inserted oldest first
        for key, hs in rows:
            db.execute("INSERT INTO battles VALUES (?, 'p', 4, ?, 1)", (key, json.dumps([["hero", h, 1] for h in hs] + [["sub", 9, 2]])))
        db.execute("INSERT INTO battles VALUES ('x', 'other', 4, '[]', 1)")
        picks = heroes.stored_picks(db, "p")
        self.assertEqual([p[0] for p in picks], ["d", "c"])  # newest first; 'b' and 'a' add nothing
        self.assertEqual(heroes.stored_picks(db, "p", scan=1)[0][0], "d")
        self.assertEqual(len(heroes.stored_picks(db, "p", scan=1)), 1)

    def test_no_history_store_skips_part_b(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(heroes, "new_runtime", return_value=FakeLua()), \
                mock.patch.object(heroes, "hero_rows", return_value=[{"id": 5, "max_quality": 3}]), \
                mock.patch.object(heroes, "_host", return_value=SimpleNamespace(to_py=lambda v: v)), \
                mock.patch.object(heroes.clientlua, "call", return_value=([{"rule": 4, "group": 1}],)), \
                mock.patch.object(heroes, "_one_hero", return_value=lambda *a: unit(5, 10.0)), \
                mock.patch.object(heroes, "calc", return_value={"power": 10.0, "attribs": {"ATK": 1.0}}), \
                mock.patch("tools.history.history_dir", return_value=Path(d)):
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = heroes.compare(1)
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("power: battle equals calculator for 2 of 2", out)
        self.assertIn("no history store", out)

    def test_spread(self):
        self.assertEqual(heroes.spread(list(range(10)), 5), [0, 2, 4, 6, 8])
        self.assertEqual(heroes.spread([1, 2], 9), [1, 2])


if __name__ == "__main__":
    unittest.main()
