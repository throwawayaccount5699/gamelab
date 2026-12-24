"""tools.rea_seeds: REA's seed-line rules (dedupe by address, no whitespace in names) on hand-written methods,
and which script.json the command reads."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.rea_seeds import main, seed_lines


class ReaSeeds(unittest.TestCase):
    def test_rules(self):
        methods = [
            {"Address": 0x10, "Name": "Foo<object, int>$$Bar"},
            {"Address": 0x10, "Name": "Shared$$Second"},
            {"Address": 0x2A, "Name": ""},
            {"Address": 0x30, "Name": "x" * 2500},
        ]
        lines = list(seed_lines(methods))
        self.assertEqual(lines[0], "0x10\tfunction\tFoo<object,int>$$Bar")
        self.assertEqual(lines[1], "0x2a\tfunction")
        self.assertEqual(len(lines), 3)
        self.assertEqual(len(lines[2].split("\t")[2]), 2000)


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "work"
        self.work.mkdir()
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)})
        env.start()
        self.addCleanup(env.stop)
        self.default = self.work / "il2cpp" / "il2cpp_dump" / "script.json"
        self.out = self.work / "rea" / "UnityFramework.seeds"

    def script(self, path, name):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"ScriptMethod": [{"Address": 16, "Name": name}]}), encoding="utf-8")

    def seeds(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()):
            main(argv)
        return self.out.read_text(encoding="utf-8").splitlines()[1:]

    def refused(self, path, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            main(argv)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(err.getvalue(), f"no script.json at {path}: run Il2CppDumper into WORK/il2cpp/il2cpp_dump/ "
                                         "or pass --script FILE\n")
        self.assertFalse(self.out.parent.exists())

    def test_default_script(self):
        self.script(self.default, "Made$$Up")
        self.assertEqual(self.seeds(), ["0x10\tfunction\tMade$$Up"])

    def test_named_script_wins_over_the_default(self):
        self.script(self.default, "Made$$Up")
        other = self.work / "other.json"
        self.script(other, "Other$$One")
        self.assertEqual(self.seeds("--script", str(other)), ["0x10\tfunction\tOther$$One"])

    def test_missing_default(self):
        self.refused(self.default)

    def test_missing_named_script(self):
        self.script(self.default, "Made$$Up")
        other = self.work / "other.json"
        self.refused(other, "--script", str(other))


if __name__ == "__main__":
    unittest.main()
