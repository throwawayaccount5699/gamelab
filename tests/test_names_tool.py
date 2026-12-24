"""tools.names on synthetic tables and streams (invented strings); the real-data case skips without the pack."""
import collections
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import names
from gamelab.langdb import build, parse, text_key
from gamelab.paths import REPO_ROOT
from tools import names as tool

T = parse(build([(text_key("甲"), "Quuxa"), (text_key("丙"), "Zed"), (text_key("乙"), "")]))
TEXT = names.Text(T)


class Filter(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(tool.replace_runs(TEXT, ""), "")

    def test_two_runs_one_line(self):
        stats = collections.Counter()
        self.assertEqual(tool.replace_runs(TEXT, "a 甲 b 丙 c", stats), "a Quuxa b Zed c")
        self.assertEqual((stats["replaced"], stats["left"]), (2, 0))

    def test_run_without_translation_left(self):
        self.assertEqual(tool.replace_runs(TEXT, "x 戊己 y 甲"), "x 戊己 y Quuxa")
        self.assertEqual(tool.replace_runs(TEXT, "乙"), "乙")  # empty English

    def test_split_across_writes(self):
        out = io.StringIO()
        fs = tool.FilterStream(out, TEXT)
        fs.write("a 甲")
        self.assertEqual(out.getvalue(), "")  # buffered until a line end
        fs.write("丙 b\nnext 甲")
        self.assertEqual(out.getvalue(), "a 甲丙 b\n")  # 甲丙 is one run and has no translation
        fs.flush()
        self.assertEqual(out.getvalue(), "a 甲丙 b\nnext Quuxa")

    def test_carriage_return_and_passthrough(self):
        out = io.StringIO()
        fs = tool.FilterStream(out, TEXT)
        fs.write("甲\r")
        self.assertEqual(out.getvalue(), "Quuxa\r")
        self.assertFalse(fs.closed)  # attribute of the wrapped stream

    def test_non_utf8_bytes_preserved(self):
        data = b"ok \xff\xfe \xe7\x94\xb2\n"  # invalid bytes, then UTF-8 for 甲
        text = data.decode("utf-8", "surrogateescape")
        raw = io.BytesIO()
        fs = tool.FilterStream(tool._Bytes(raw), TEXT)
        fs.write(text)
        fs.flush()
        self.assertEqual(raw.getvalue(), b"ok \xff\xfe Quuxa\n")


    def test_writelines_filtered(self):
        out = io.StringIO()
        fs = tool.FilterStream(out, TEXT)
        fs.writelines(["a 甲\n", "丙 b\n"])
        self.assertEqual(out.getvalue(), "a Quuxa\nZed b\n")

    def test_buffer_is_not_forwarded(self):
        fs = tool.FilterStream(io.TextIOWrapper(io.BytesIO()), TEXT)
        with self.assertRaises(AttributeError):
            fs.buffer

    def test_forked_child_drops_the_held_line(self):
        r, w = os.pipe()
        out = io.TextIOWrapper(os.fdopen(w, "wb"), write_through=True)
        fs = tool.FilterStream(out, TEXT)
        fs.write("held 甲")  # no newline: held by the parent
        pid = os.fork()
        if pid == 0:
            try:
                fs.flush()  # what lineup._init_worker does in a pool worker
                fs.write("child 丙\n")
                fs.flush()
            finally:
                os._exit(0)
        os.waitpid(pid, 0)
        fs.flush()
        out.close()
        with os.fdopen(r, encoding="utf-8") as f:
            self.assertEqual(f.read(), "child Zed\nheld Quuxa")


class Cli(unittest.TestCase):
    def run_main(self, argv, lua=None, table=True):
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as d, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}):
            if table:
                f = Path(d) / names.LANG_FILE
                f.parent.mkdir(parents=True)
                f.write_bytes(build([(text_key("甲"), "Quuxa")]))
            try:
                rc = tool.main(argv, lua)
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def lua(self):
        try:
            from lupa import lua54
        except ImportError:
            self.skipTest("lupa not installed")
        lua = lua54.LuaRuntime()
        lua.execute("""
          local t = {Thing = {[1] = {Name = '甲', Other = '戊', Plain = 'abc'}}}
          ed = {ConfigMgr = {LoadConfigFile = function() end}, getDataTable = function(n) return t[n] end}""")
        return lua

    def test_coverage_stdout_is_ascii_counts(self):
        rc, out, err = self.run_main(["coverage", "--tables", "Thing"], self.lua())
        self.assertEqual(rc, 0, err)
        out.encode("ascii")
        self.assertIn("Thing.Name  en 1", out)
        self.assertIn("Thing.Other  en 0  split 0  placeholder 0  miss 1", out)
        self.assertNotIn("Plain", out)
        self.assertIn("fields with misses: Thing.Other", out)

    def test_unknown_table_exits_2(self):
        rc, out, err = self.run_main(["coverage", "--tables", "Nope"], self.lua())
        self.assertEqual(rc, 2)
        self.assertIn("Nope", err)

    def test_no_language_file_exits_2(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(names, "lang_path", return_value=Path(d) / names.LANG_FILE):
            rc, out, err = self.run_main(["coverage", "--tables", "Thing"], self.lua(), table=False)
        self.assertEqual(rc, 2)
        self.assertIn(names.LANG_FILE, err)

    def test_misses_path_rules(self):
        inside = str(REPO_ROOT / "misses-test.txt")
        with tempfile.TemporaryDirectory() as d:
            for bad in (inside, str(Path(d) / "no" / "such" / "f.txt"), d):
                rc, _, err = self.run_main(["coverage", "--tables", "Thing", "--misses", bad], self.lua())
                self.assertEqual(rc, 2, bad)
            good = Path(d) / "m.txt"
            rc, _, err = self.run_main(["coverage", "--tables", "Thing", "--misses", str(good)], self.lua())
            self.assertEqual(rc, 0, err)
            self.assertEqual(good.read_text(encoding="utf-8"), "Thing.Other\t戊\n")
        self.assertFalse(Path(inside).exists())

    def test_filter_subprocess_plain(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / names.LANG_FILE
            f.parent.mkdir(parents=True)
            f.write_bytes(build([(text_key("甲"), "Quuxa")]))
            env = {**os.environ, "GAMELAB_WORK_DIR": d, "PYTHONPATH": str(REPO_ROOT)}
            p = subprocess.run([sys.executable, "-m", "tools.names", "filter", "--stats"], input=b"x \xff \xe7\x94\xb2\n",
                               capture_output=True, env=env, cwd=REPO_ROOT)
        self.assertEqual(p.stdout, b"x \xff Quuxa\n")
        self.assertIn(b"replaced 1, left 0", p.stderr)


class RealData(unittest.TestCase):
    def test_fairy_names_in_artifact_line(self):
        try:
            from gamelab.sim import host
            if not host.available():
                self.skipTest("hosted engine data not in the work folder")
            table = names.load_table()
            if table is None:
                self.skipTest("no language table")
            lua = host.new_runtime()
            host.load(lua)
        except ImportError:
            self.skipTest("lupa not installed")
        text = names.Text(table, names.ignored(lua))
        fairies = {s for f, s in names.config_strings(lua, "Fairy") if f == "DisplayName"}
        self.assertTrue(fairies)
        done = 0
        for s in fairies:
            line = f"artifact {s} +3"
            if not tool.RUN.search(tool.replace_runs(text, line)):
                done += 1
        self.assertEqual(done, len(fairies))


if __name__ == "__main__":
    unittest.main()
