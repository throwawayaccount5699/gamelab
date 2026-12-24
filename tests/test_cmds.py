"""scripts/cmds.py: docstring search and the chores table (ENV-4). Synthetic folders only."""
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import cmds  # noqa: E402

TABLE = "## Repeated work and its command (ENV-4)\n\n| Chore | Command |\n|---|---|\n{rows}\n## Next\n"


def make_root(files=None, table=None):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    for sub in ("tools", "scripts", "docs"):
        (root / sub).mkdir()
    for rel, text in (files or {}).items():
        (root / rel).write_text(text, encoding="utf-8")
    if table is not None:
        (root / "docs" / "design.md").write_text(table, encoding="utf-8")
    return tmp, root


def run(args, root):
    out = io.StringIO()
    code = cmds.main(["cmds.py"] + args, root=root, out=out)
    return code, out.getvalue()


class CmdsTest(unittest.TestCase):
    def test_no_argument_exits_2(self):
        tmp, root = make_root()
        with tmp:
            self.assertEqual(run([], root)[0], 2)

    def test_no_hit_exits_1_with_one_line(self):
        tmp, root = make_root({"tools/a.py": '"""Alpha tool."""\n'})
        with tmp:
            code, out = run(["zzz"], root)
        self.assertEqual(code, 1)
        self.assertEqual(len(out.strip().splitlines()), 1)

    def test_hit_prints_path_and_first_line(self):
        tmp, root = make_root({"scripts/g.py": '"""Run the gate.\n\nmore"""\n'})
        with tmp:
            code, out = run(["GATE"], root)
        self.assertEqual((code, out.strip()), (0, "scripts/g.py: Run the gate."))

    def test_syntax_error_listed_unreadable(self):
        tmp, root = make_root({"tools/bad.py": "def (:\n", "tools/ok.py": '"""Gate."""\n'})
        with tmp:
            code, out = run(["gate"], root)
        self.assertEqual(code, 0)
        self.assertIn("tools/bad.py: unreadable", out)

    def test_table_missing_exits_2(self):
        tmp, root = make_root(table="# nothing here\n")
        with tmp:
            self.assertEqual(run(["--chores"], root)[0], 2)
        tmp, root = make_root()
        with tmp:
            self.assertEqual(run(["--chores"], root)[0], 2)

    def test_empty_command_cell_counts_as_missing(self):
        rows = "| One | `scripts/a.py` |\n| Two |  |\n"
        tmp, root = make_root({"scripts/a.py": '"""A."""\n'}, TABLE.format(rows=rows))
        with tmp:
            code, out = run(["--chores"], root)
        self.assertEqual(code, 1)
        self.assertIn("chores with a command: 1 of 2", out)
        self.assertIn("missing: Two", out)

    def test_all_present_exits_0(self):
        tmp, root = make_root({"scripts/a.py": '"""A."""\n--x\n'}, TABLE.format(rows="| One | `scripts/a.py --x` |\n"))
        with tmp:
            code, out = run(["--chores"], root)
        self.assertEqual((code, out.strip()), (0, "chores with a command: 1 of 1"))

    def test_flag_absent_from_file_counts_as_missing(self):
        tmp, root = make_root({"scripts/a.py": '"""A."""\n'}, TABLE.format(rows="| One | `scripts/a.py --report` |\n"))
        with tmp:
            self.assertEqual(run(["--chores"], root)[0], 1)

    def test_more_than_12_hits_prints_count(self):
        files = {f"tools/t{i:02d}.py": '"""Gate thing."""\n' for i in range(15)}
        tmp, root = make_root(files)
        with tmp:
            code, out = run(["gate"], root)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 13)
        self.assertEqual(lines[-1], "+3 more")


if __name__ == "__main__":
    unittest.main()
