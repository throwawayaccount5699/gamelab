"""gamelab.web.probe on a fake Lua object and fake host (invented ids); the real-data test skips without the pack."""
import sqlite3
import unittest
from types import SimpleNamespace
from unittest import mock

from gamelab.web import probe


class FakeLua:
    def __init__(self):
        self.g = SimpleNamespace(PROBE_ON=False, PROBE_OUT=None)
        self.executed = []

    def globals(self):
        return self.g

    def execute(self, code):
        self.executed.append(code)


def unit(tid, camp, player=False, summoned=False, cell=(1, 2), **kw):
    u = {"tid": tid, "level": 10, "hp": 5.0, "camp": camp, "player": player, "summoned": summoned,
         "cx": cell[0], "cy": cell[1], "wx": 1.5, "wy": 2.5, "attribs": {"ATK": 3}, "suppress": 1, "influence": 0}
    u.update(kw)
    return u


class FakeHost:
    def __init__(self, lua, units=None, fail=None, sentinel=True, fields=None):
        self.lua, self.units, self.fail, self.sentinel, self.fields = lua, units, fail, sentinel, fields
        self.msg = None

    def stage(self, lua, group, heroes, seed, slots=None):
        if self.fields:
            raise ValueError(f"group {group} has {self.fields} fields")
        self.msg = {"data": {}}
        return self.msg

    def run(self, lua, msg, ults=None):
        assert lua.g.PROBE_ON is True
        if self.fail:
            raise self.fail
        if self.sentinel:
            lua.g.PROBE_OUT = self.units
            raise RuntimeError("Lua: [string]:9: " + probe.SENTINEL)
        return {}

    def to_py(self, v):
        return v


def run(units=None, **kw):
    """(lua, host, result or exception raised) of one `enemies` call on the fakes."""
    lua = FakeLua()
    host = FakeHost(lua, units, **kw)
    with mock.patch.object(probe, "_host", return_value=host), \
            mock.patch.object(probe, "_cells", return_value={7: (-7, -10)}):
        try:
            return lua, host, probe.enemies(lua, 9001, 4)
        except probe.ProbeError as e:
            return lua, host, e


HERO = unit(1, 1, player=True, cell=(-7, -10))


class Enemies(unittest.TestCase):
    def test_lineup_and_hero_square(self):
        lua, host, out = run([HERO, unit(5, -1, cell=(3, 4)), unit(6, -1, summoned=True), unit(7, 1)])
        self.assertEqual([u["tid"] for u in out["units"]], [5])  # summoned and hero-camp units left out
        self.assertEqual(out["units"][0]["cell"], [3, 4])
        self.assertEqual(out["units"][0]["pos"], [1.5, 2.5])
        self.assertEqual(out["units"][0]["attribs"], {"ATK": 3})
        self.assertEqual(out["squares"], {7: [-7, -10]})
        self.assertTrue(out["hero_cell_ok"])
        self.assertEqual(host.msg["data"]["attrRuleID"], 4)
        self.assertFalse(lua.g.PROBE_ON)  # cleared in finally

    def test_hero_off_its_square(self):
        out = run([unit(1, 1, player=True, cell=(0, 0)), unit(5, -1)])[2]
        self.assertFalse(out["hero_cell_ok"])

    def test_non_finite_become_none(self):
        out = run([HERO, unit(5, -1, hp=float("inf"), level=float("nan"), attribs={"ATK": float("-inf")})])[2]
        e = out["units"][0]
        self.assertIsNone(e["hp"])
        self.assertIsNone(e["level"])
        self.assertEqual(e["attribs"], {"ATK": None})

    def test_fallback_position_is_in_the_lua(self):
        self.assertIn("u.battleStart_hexgonPosition or u.hexgonPosition", probe.PROBE)

    def test_no_tick_raises(self):
        lua, _, err = run([HERO], sentinel=False)
        self.assertIsInstance(err, probe.ProbeError)
        self.assertFalse(lua.g.PROBE_ON)

    def test_other_error_raises_and_clears_flag(self):
        lua, _, err = run([HERO], fail=RuntimeError("Lua: boom"))
        self.assertIsInstance(err, probe.ProbeError)
        self.assertFalse(lua.g.PROBE_ON)

    def test_more_than_one_field_raises(self):
        self.assertIsInstance(run([HERO], fields=2)[2], probe.ProbeError)

    def test_no_hero_unit_raises(self):
        self.assertIsInstance(run([unit(5, -1)])[2], probe.ProbeError)

    def test_install_runs_the_probe_lua(self):
        lua = FakeLua()
        probe.install(lua)
        self.assertEqual(lua.executed, [probe.PROBE])
        self.assertIn(probe.SENTINEL, probe.PROBE)


class Compare(unittest.TestCase):
    """`compare` skips a pair whose stored battle was played on a multi-field group, counts it, and does not fail it."""

    def test_multi_field_pairs_are_skipped_and_counted(self):
        import tempfile
        from pathlib import Path
        from tools import history, lineup
        picks = [(1, 0, "a"), (2, 0, "b"), (3, 0, "c")]  # group 2 has two fields; group 3's team carries `field`
        teams = {"a": {}, "b": {}, "c": {"field": 2}}
        with tempfile.TemporaryDirectory() as tmp:
            sqlite3.connect(Path(tmp) / "battles.db").close()
            host = SimpleNamespace(new_runtime=lambda: FakeLua(), load=lambda lua: None)
            real = FakeLua()
            with mock.patch.object(history, "history_dir", return_value=Path(tmp)), \
                    mock.patch.object(lineup, "pack_hash", return_value="p"), \
                    mock.patch.object(lineup, "group_info", lambda lua, g: (94, 2 if g == 2 else 1)), \
                    mock.patch.object(lineup, "_init", lambda *a: lineup._W.update(lua=real)), \
                    mock.patch.object(lineup, "_play", lambda task: None), \
                    mock.patch.object(history, "rebuild", lambda store, k: {
                        "data": b"", "team": teams[k], "roster": {}, "ults": "x", "task": ()}), \
                    mock.patch.object(probe, "_host", return_value=host), \
                    mock.patch.object(probe, "_pairs", return_value=picks), \
                    mock.patch.object(probe, "install"), \
                    mock.patch.object(probe, "_units", return_value=[]), \
                    mock.patch.object(probe, "split", return_value=([], [])), \
                    mock.patch.object(probe, "enemies", return_value={"units": [], "hero_cell_ok": True}):
                total, equal, hero_ok, failures, skipped = probe.compare(3)
        self.assertEqual((total, equal, hero_ok, failures, skipped), (3, 1, 1, [], 2))


class RealData(unittest.TestCase):
    def test_runtime_reused_after_sentinel_equals_fresh(self):
        try:
            from gamelab.sim import host
            from tools import history, lineup
        except ImportError:
            self.skipTest("no lupa")
        if not host.available() or not lineup.pack_hash():
            self.skipTest("no decoded pack")
        # tests/conftest.py points GAMELAB_HISTORY_DIR at a scratch folder: read the real store, read-only
        path = history.main_checkout().parent / history.WORK_DIR_NAME / "history" / "battles.db"
        if not path.is_file():
            self.skipTest("no history store")
        db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        pairs = probe._pairs(db, lineup.pack_hash(), 20)
        db.close()
        if len(pairs) < 2:
            self.skipTest("fewer than 2 stored pairs")
        reused = host.new_runtime()
        host.load(reused)
        probe.install(reused)
        same = 0
        for grp, rule, _ in pairs:
            fresh = host.new_runtime()
            host.load(fresh)
            probe.install(fresh)
            a, b = probe.enemies(reused, grp, rule), probe.enemies(fresh, grp, rule)
            same += a == b and a["hero_cell_ok"]
        self.assertEqual(same, len(pairs))


if __name__ == "__main__":
    unittest.main()
