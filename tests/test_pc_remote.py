"""scripts/pc_remote.py: the PC's half, imported and run on a temporary root (ENV-8)."""
import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import pc_remote  # noqa: E402

SOURCE = ROOT / "scripts" / "pc_remote.py"


class SourceTest(unittest.TestCase):
    def test_ascii_only(self):
        self.assertTrue(SOURCE.read_bytes().isascii())
        self.assertNotIn(b"\r", SOURCE.read_bytes())

    def test_imports_only_the_standard_library(self):
        names = set()
        for node in ast.walk(ast.parse(SOURCE.read_text(encoding="ascii"))):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                names.add(node.module.split(".")[0])
        self.assertTrue(names)
        self.assertEqual(names - set(sys.stdlib_module_names), set())


class InfoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_info(self):
        data, download = pc_remote.info(self.root, {}, b"")
        self.assertEqual(download, b"")
        self.assertGreater(data["processors"], 0)
        self.assertGreater(data["disk_free"], 0)
        self.assertGreaterEqual(data["load"], 0)
        if sys.platform == "linux":
            self.assertGreater(data["memory_free"], 0)
        else:
            self.assertIsNone(data["memory_free"])
        json.dumps(data)

    def test_memory_unknown_without_proc(self):
        with mock.patch("builtins.open", side_effect=FileNotFoundError):
            self.assertIsNone(pc_remote.mem_available())

    def run_folder(self, name, record=None, ticket=True, attempt=1):
        folder = self.root / "runs" / name
        folder.mkdir(parents=True, exist_ok=True)
        if ticket:
            (folder / "ticket.json").write_text("{}", encoding="utf-8")
        if record is not None:
            (folder / f"attempt-{attempt}.json").write_text(json.dumps(record), encoding="utf-8")
        return folder

    def test_runs_by_state(self):
        me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid())}
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        self.run_folder("no-ticket", ticket=False)
        cases = {"queued": self.run_folder("not-begun"),
                 "running": self.run_folder("alive", me),
                 "ended": self.run_folder("ended", {**me, "exit": 0}),
                 "stopped": self.run_folder("stopped", {**me, "state": "stopped"}),
                 "died": self.run_folder("gone", {"pid": gone.pid, "start": "1"})}
        for state, folder in cases.items():
            self.assertEqual(pc_remote.run_state(folder), state)
        self.assertEqual(pc_remote.run_state(self.run_folder("reused", {**me, "start": "another"})), "died")
        (self.run_folder("fetched", {**me, "exit": 0}) / "fetched").touch()
        self.assertEqual(pc_remote.run_counts(self.root), {"live": 1, "queued": 1, "to_fetch": 4})

    def test_the_last_attempt_counts(self):
        me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid())}
        self.run_folder("again", {**me, "exit": 1}, attempt=9)
        self.assertEqual(pc_remote.run_state(self.run_folder("again", me, attempt=10)), "running")

    def test_unknown_verb_is_reported(self):
        staging = self.root / "staging"
        staging.mkdir()
        (staging / "helper.py").write_bytes(SOURCE.read_bytes())
        request = json.dumps({"verb": "nope", "args": {}, "bytes": 0, "sha256": pc_remote.hashlib.sha256().hexdigest()})
        for stdin in (request + "\n", "", "not json\n"):
            p = subprocess.run([sys.executable, "-I", "-X", "utf8", str(staging / "helper.py")], input=stdin,
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
            self.assertTrue(p.stdout.startswith("@@pc "))
            self.assertIs(json.loads(p.stdout[5:])["ok"], False)



class ManifestTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        (self.base / "afk-work" / "modes").mkdir(parents=True)
        self.file = self.base / "afk-work" / "modes" / "a"
        self.file.write_bytes(b"one")
        self.cache = self.base / "cache.json"

    def both(self):
        """The manifest through the cache, after checking that it equals one made without."""
        cached = pc_remote.manifest(self.base, ["afk-work/modes"], self.cache)
        self.assertEqual(cached, pc_remote.manifest(self.base, ["afk-work/modes"]))
        return cached[0]

    def test_cache_gives_what_a_full_hash_gives(self):
        first = self.both()
        self.assertEqual(self.both(), first)
        self.file.write_bytes(b"three")
        self.assertNotEqual(self.both(), first)
        second = self.both()
        os.utime(self.file, (1, 1))
        self.assertEqual(self.both(), second)
        self.file.unlink()
        self.assertEqual(self.both(), {})

    def test_cache_is_used_and_rehash_ignores_it(self):
        true = self.both()
        cache = json.loads(self.cache.read_text(encoding="utf-8"))
        cache["afk-work/modes/a"][3] = "from the cache"
        self.cache.write_text(json.dumps(cache), encoding="utf-8")
        args = (self.base, ["afk-work/modes"], self.cache)
        self.assertEqual(pc_remote.manifest(*args)[0]["afk-work/modes/a"], [3, "from the cache"])
        self.assertEqual(pc_remote.manifest(*args, rehash=True)[0], true)
        self.assertEqual(pc_remote.manifest(*args)[0], true)

    def test_unreadable_cache_is_made_again(self):
        self.cache.write_text("{", encoding="utf-8")
        self.assertEqual(len(self.both()), 1)
        self.assertIn("afk-work/modes/a", json.loads(self.cache.read_text(encoding="utf-8")))

    def test_star_stays_in_one_component(self):
        self.assertTrue(pc_remote.in_scope("afk-work/packs/v1/igame/a/b", ["afk-work/packs/*/igame"]))
        self.assertFalse(pc_remote.in_scope("afk-work/packs/v1/x/igame/a", ["afk-work/packs/*/igame"]))
        self.assertFalse(pc_remote.in_scope("afk-work/packs", ["afk-work/packs/*/igame"]))


class ClassTest(unittest.TestCase):
    def test_first_match_wins(self):
        adopt = ["afk-work*/lineup/*.json", "afk-work*/modes/**/*.json"]
        for rel, want in (("afk-work/history/spool/ab-0.jsonl", "spool"), ("afk-work/history/spool/ab.lock", "local"),
                          ("afk-work/history/SPOOL_ONLY", "local"), ("afk-work/history/outbox-x/ab-0.jsonl", "local"),
                          ("afk-work/run_cost/rates.json", "local"), ("afk-work/modes/logs/a.json", "local"),
                          ("afk-work/history/battles.db", "never"), ("afk-work/history/battles.db-wal", "never"),
                          ("afk-work/packs/v1/keys/a.json", "never"), ("afk-work-hotupdate/lineup/1.json", "adopt"),
                          ("afk-work/lineup/deep/1.json", "held"), ("afk-work/modes/1.json", "adopt"),
                          ("afk-work/modes/a/b/1.json", "adopt"), ("afk-work/modes/a.txt", "held")):
            self.assertEqual(pc_remote.classify(rel, adopt), want, rel)
        self.assertEqual(pc_remote.classify("afk-work/x/a/b", ["afk-work/x/**"]), "adopt")
        self.assertEqual(pc_remote.classify("afk-work/x", ["afk-work/x/**"]), "held")


if __name__ == "__main__":
    unittest.main()
