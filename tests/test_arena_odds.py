"""OPT-48: the win chance over seeds, with a fake player; one captured challenge in the hosted engine (skips without the
work folder, its key, the hot-update pack or the arena captures)."""
import unittest
from unittest import mock

from tests import real_captures
from tests.pack_state import hot_update_pack
from tools import arena_odds as odds, winprob


class SeedBlock(unittest.TestCase):
    def test_blocks_are_slices_of_the_scheme(self):
        self.assertEqual(odds.seed_block(0, 10), winprob.fresh_seeds(10))
        self.assertEqual(odds.seed_block(1, 10), winprob.fresh_seeds(20)[10:])
        self.assertEqual(odds.seed_block(0, 0), [])

    def test_blocks_are_disjoint(self):
        self.assertEqual(len({s for i in range(3) for s in odds.seed_block(i, 10)}), 30)

    def test_excluded_seeds_are_in_no_block(self):
        gone = winprob.fresh_seeds(30)[::7]
        played = [s for i in range(3) for s in odds.seed_block(i, 10, gone)]
        self.assertFalse(set(gone) & set(played))
        self.assertEqual(len(set(played)), 30)

    def test_rejects(self):
        for bad in ((-1, 3), (True, 3), (0, 2.5), (0, -1), (0, True), (1.0, 3)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                odds.seed_block(*bad)


class Chances(unittest.TestCase):
    def setUp(self):
        self.tasks = []

    def even(self, task):
        self.tasks.append(task)
        return [int(s % 2 == 0) for s in task[1]]

    def test_tasks_and_order(self):
        a, b = list(range(100, 125)), [7, 8, 9]
        self.assertEqual(odds.chances([b"a", b"b"], [a, b], run=self.even), [[int(s % 2 == 0) for s in a], [0, 1, 0]])
        self.assertEqual([(m, len(s)) for m, s in self.tasks], [(b"a", 10), (b"a", 10), (b"a", 5), (b"b", 3)])

    def test_nothing_to_play(self):
        with mock.patch.object(odds, "ProcessPoolExecutor", side_effect=AssertionError("no pool")):
            self.assertEqual(odds.chances([], []), [])
            self.assertEqual(odds.chances([b"a"], [[]]), [[]])
        self.assertEqual(odds.chances([b"a", b"b"], [[], [2]], run=self.even), [[], [1]])

    def test_lengths_that_differ(self):
        with self.assertRaises(ValueError):
            odds.chances([b"a"], [[1], [2]], run=self.even)

    def test_an_error_keeps_its_place(self):
        self.assertEqual(odds.chances([b"a"], [[1, 2, 3]], run=lambda t: [1, None, 0]), [[1, None, 0]])

    def test_the_text_of_an_error(self):
        """The real player with a host that fails on one seed: the text comes back under its message."""
        def run(lua, msg):
            if msg.data.seed == 12:
                raise RuntimeError("nil value")
            return {"result": 1}
        enum = mock.Mock(values_by_name={"BattleResult_Victory": mock.Mock(number=1)})
        errors = {}
        with mock.patch("gamelab.sim.host.pool", return_value=mock.Mock(FindEnumTypeByName=lambda n: enum)), \
                mock.patch("google.protobuf.message_factory.GetMessageClass"), \
                mock.patch("gamelab.sim.host.new_runtime") as new, mock.patch("gamelab.sim.host.load"), \
                mock.patch("gamelab.sim.host.lua_shape", lambda m: m), mock.patch("gamelab.sim.host.run", run), \
                mock.patch.object(odds, "_LUA", None):
            got = odds.chances([b"a", b"b"], [[11], [11, 12, 13]], workers=1, errors=errors)
        self.assertEqual((got, errors), ([[1], [1, None, 1]], {1: ["RuntimeError: nil value"]}))
        self.assertEqual(new.call_count, 2)    # a new runtime after the error


class Estimate(unittest.TestCase):
    def test_estimate(self):
        e = odds.estimate([1, 1, 0, None])
        self.assertEqual((e["n"], e["wins"], e["errors"]), (3, 2, 1))
        self.assertIsNone(odds.estimate([])["p"])


class PackState(unittest.TestCase):
    def test_nothing_cached_crosses_the_switch(self):
        """Two folders with one invented schema file each: the switch reads its own pack, and so does what follows."""
        import os
        import struct
        import tempfile
        from pathlib import Path
        from google.protobuf import descriptor_pb2
        from gamelab.sim import host
        self.addCleanup(host._files.cache_clear)
        self.addCleanup(host.pool.cache_clear)
        with tempfile.TemporaryDirectory() as t:
            for name in ("first", "second"):
                (Path(t) / name / "igame" / "Pb").mkdir(parents=True)
                files = descriptor_pb2.FileDescriptorSet()
                files.file.add(name=f"{name}.proto")
                data = files.SerializeToString()
                (Path(t) / name / "igame" / "Pb" / "igame.pbe").write_bytes(struct.pack("<I", len(data)) + data)

            def switch():
                os.environ["GAMELAB_WORK_DIR"] = str(Path(t) / "second")
            host._files.cache_clear()
            host.pool.cache_clear()
            with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(Path(t) / "first")}), \
                    mock.patch("tools.mode_smoke.use_hotupdate_pack", switch):
                seen = [host._files()[0].name]
                first = host.pool()
                odds._LUA = "a runtime of the first pack"
                with hot_update_pack():
                    seen.append(host._files()[0].name)
                    self.assertIsNot(host.pool(), first)
                    self.assertIsNone(odds._LUA)
                seen.append(host._files()[0].name)
        self.assertEqual(seen, ["first.proto", "second.proto", "first.proto"])


class RealBattle(unittest.TestCase):
    def test_a_captured_challenge_replays_on_its_own_seed(self):
        self.replay()

    def test_it_replays_after_another_pack_was_read(self):
        """An earlier test may have read the schemas of the default work folder's pack in this process."""
        from gamelab.sim import host
        from tools import capture_coverage
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(capture_coverage.main_work())}):
            if not host.available():
                self.skipTest("needs the decoded pack of the main work folder")
            self.addCleanup(host._files.cache_clear)
            self.addCleanup(host.pool.cache_clear)
            host._files.cache_clear()
            host.pool.cache_clear()
            host.pool()
        self.replay()

    def replay(self):
        from gamelab.server import codec
        from gamelab.sim import host
        from tools import arena, arena_events, capture_coverage, replay_battles
        work = capture_coverage.main_work()
        if capture_coverage.work_key(work) is None:
            self.skipTest("needs the request key in WORK/keys")
        folders, _ = real_captures.named("test_arena")
        if not folders:
            self.skipTest(real_captures.needs("test_arena"))
        with hot_update_pack():
            if not host.available():
                self.skipTest("needs the decoded hot-update pack (tools.decode_pkg)")
            pool = host.pool()
            attacks = arena_events.read(folders, pool, codec.request_key()).attacks
            if not attacks:
                self.skipTest("needs a captured arena challenge")
            a = attacks[0]
            msg = replay_battles.battle_msg(arena.classes(pool)("msg.BtMsg"), a.data, a.output)
            got = odds.chances([msg.SerializeToString()], [[a.data.seed]], workers=1)
        self.assertEqual(got, [[int(a.output.result == arena_events.victory(pool))]])


if __name__ == "__main__":
    unittest.main()
