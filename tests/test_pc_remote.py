"""scripts/pc_remote.py: the PC's half, imported and run on a temporary root (ENV-8)."""
import ast
import gzip
import hashlib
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


class SweepTest(unittest.TestCase):
    """sweep() on made-up files: b"full" is a file that the Mac would not send as it is."""

    INPUT = "afk-work/captures/streams/a/1_up.bin"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.root = self.tmp / "root"
        self.root.mkdir()

    def put(self, rel, data=b"full", base=None):
        path = (base or self.root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def sweep(self, *roots):
        def entry(data):
            return [len(data), hashlib.sha256(data).hexdigest()]
        told = {"full": {entry(b"full")[1]: 4}, "streams": {self.INPUT: entry(b"clean")}}
        found, download = pc_remote.sweep(self.root, {"roots": [str(r) for r in roots]},
                                          gzip.compress(json.dumps(told).encode("ascii")))
        self.assertEqual(download, b"")
        self.assertEqual([n for n, _ in found.values()], [len(names) for _, names in found.values()])
        return {kind: names for kind, (_, names) in found.items() if names}

    def test_full_files_wherever_they_are(self):
        places = ["afk-work/captures/streams/a/2_dn.bin", "runs/smoke-1/notes.txt",
                  "trash/1/afk-work/captures/streams/a/1_up.bin"]
        for rel in places:
            self.put(rel)
        self.put("runs/smoke-1/same-size.txt", b"none")
        self.assertEqual(self.sweep(), {"full": places})

    def test_an_input_before_and_after_the_push(self):
        self.put(self.INPUT)
        self.assertEqual(self.sweep(), {"full": [self.INPUT]})
        self.put(self.INPUT, b"clean")
        self.assertEqual(self.sweep(), {})
        self.put(self.INPUT, b"other")
        self.assertEqual(self.sweep(), {"outside": [self.INPUT]})

    def test_streams_outside_the_inputs(self):
        self.put("runs/smoke-1/9_dn.bin", b"unknown content")
        self.put("trash/2/" + self.INPUT, b"clean")
        self.assertEqual(self.sweep(), {"outside": ["runs/smoke-1/9_dn.bin", "trash/2/" + self.INPUT]})

    def test_recorded_captures_by_name(self):
        names = ["a.pcap", "a.pcap.gz", "d.cap", "one.pcap.bak", "one.pcapng.1", "runs/x/b.pcapng", "trash/1/C.PCAP",
                 "trash/1/E.Cap", "trash/1/F.PcapNG.old"]
        for rel in (*names, "pcap", "x.cap.txt", "cap", "x.capture", "recap"):
            self.put(rel, b"recorded")
        self.assertEqual(self.sweep(), {"full": names})

    def test_a_stream_name_in_capitals(self):
        self.put("x/2_UP.BIN", b"unknown")
        self.assertEqual(self.sweep(), {"outside": ["x/2_UP.BIN"]})

    def test_an_empty_stream_is_not_counted(self):
        self.put("runs/gate-1/tmp/x/listed_dn.bin", b"")
        self.assertEqual(self.sweep(), {})
        self.put("runs/gate-1/tmp/x/listed_dn.bin", b"1")
        self.assertEqual(self.sweep(), {"outside": ["runs/gate-1/tmp/x/listed_dn.bin"]})

    def test_links_are_not_followed(self):
        outside = self.put("elsewhere/1_up.bin", base=self.tmp)
        (self.root / "1_up.bin").symlink_to(outside)
        (self.root / "folder").symlink_to(outside.parent)
        (self.root / "loop").symlink_to(self.root)
        self.assertEqual(self.sweep(), {})

    def test_archives(self):
        names = ["a.tar", "b.tgz", "c.tar.gz", "d.zip", "e.7z", "f.VHDX", "i.tar.xz", "j.tar.zst", "k.TAR.BZ2", "l.lz4",
                 "m.rar", "n.vhd", "o.wim", "runs/x/other.json.gz"]
        for rel in (*names, "runs/x/before.json.gz", "g.txt"):
            self.put(rel, b"packed")
        self.put("h.zip")
        self.assertEqual(self.sweep(), {"archives": names, "full": ["h.zip"]})

    def test_other_roots(self):
        far = self.put("far/deep/x", base=self.tmp)
        self.put("y")
        self.assertEqual(self.sweep(self.tmp / "far", self.tmp / "far" / "deep", self.root), {"full": [str(far), "y"]})
        self.assertEqual(self.sweep(self.tmp / "gone"), {"full": ["y"], "unread": [str(self.tmp / "gone")]})

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_what_cannot_be_read(self):
        folder, file = self.put("closed/1_up.bin").parent, self.put("2_up.bin")
        for path in (folder, file):
            path.chmod(0)
            self.addCleanup(path.chmod, 0o700)
        self.assertEqual(self.sweep(), {"unread": ["2_up.bin", "closed"]})

    def test_at_most_200_names(self):
        for n in range(pc_remote.SWEPT + 5):
            self.put(f"x/{n:03}")
        found, _ = pc_remote.sweep(self.root, {"roots": []}, gzip.compress(json.dumps(
            {"full": {hashlib.sha256(b"full").hexdigest(): 4}, "streams": {}}).encode("ascii")))
        self.assertEqual((found["full"][0], len(found["full"][1])), (205, 200))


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
