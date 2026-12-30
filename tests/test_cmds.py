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


def stale(text):
    """Rows of the table in `text` that name no command, or one whose file exists without its subcommands and flags.
    A command whose file is missing is left out: the table does not say whether it is planned or misspelt."""
    names = []
    for name, cell in cmds.table_rows(text):
        found = cmds.commands(cell)
        if not found or any((cmds.ROOT / rel).is_file() and not cmds.words_exist(rel, words) for rel, words in found):
            names.append(name)
    return names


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

    def test_each_command_of_a_row_is_looked_for_in_its_own_file(self):
        files = {"scripts/a.py": '"""A."""\n--x\n', "tools/b.py": '"""B."""\nrun --y --z\n'}
        for cell, code in (("`scripts/a.py --x`; `tools.b run --y` names them", 0),
                           ("`scripts/a.py --x`, then `python -m tools.b run FILE --y` (the engine)", 0),
                           ("`python -m tools.b run --y`, then without `--z`", 0),
                           ("`python -m tools.b run\\|--y FILE`", 0),
                           ("scripts/a.py --x", 0),
                           ("`scripts/a.py --x`; `scripts/gone.py` names them", 1),
                           ("`scripts/a.py --x`; `tools.b run --x`", 1),
                           ("`scripts/a.py --y`; `tools.b run --y`", 1),
                           ("`scripts/a.py --gone`; `tools.b run`", 1),
                           ("`python -m tools.b run --y`, then without `--gone`", 1),
                           ("`python -m tools.b run\\|gone FILE`", 1),
                           ("`run`, then `tools.b run`", 1), ("planned", 1), ("`python -m`", 1),
                           # a flag outside a code span belongs to the command before it
                           ("`scripts/a.py` --x", 0),
                           ("`tools.b run` (or --y, --z), then `scripts/a.py`", 0),
                           ("`scripts/a.py --x` --zzgone", 1),
                           ("`scripts/a.py --x` (with --zzgone=5), then `tools.b run`", 1),
                           ("`scripts/a.py` --y, then `tools.b run`", 1),
                           ("--x `scripts/a.py`", 1)):
            tmp, root = make_root(files, TABLE.format(rows=f"| One | {cell} |\n"))
            with tmp, self.subTest(cell=cell):
                self.assertEqual(run(["--chores"], root)[0], code)

    def test_every_built_command_of_the_real_table_is_found(self):
        """A planned command may be missing, but only until its file exists (docs/design.md)."""
        text = (cmds.ROOT / "docs" / "design.md").read_text(encoding="utf-8")
        self.assertTrue(cmds.table_rows(text))
        self.assertEqual(stale(text), [])

    def test_a_missing_file_does_not_hide_a_wrong_flag_of_the_same_row(self):
        text = (cmds.ROOT / "docs" / "design.md").read_text(encoding="utf-8")
        for old, new in (("`scripts/affected.py --list`", "`scripts/afected.py --list`"),
                         ("`scripts/pr_gate.py --changed`", "`scripts/pr_gate.py --changd`")):
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.assertEqual(stale(text), ["A step's check: only the tests a change can affect"])

    def test_more_than_12_hits_prints_count(self):
        files = {f"tools/t{i:02d}.py": '"""Gate thing."""\n' for i in range(15)}
        tmp, root = make_root(files)
        with tmp:
            code, out = run(["gate"], root)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 13)
        self.assertEqual(lines[-1], "+3 more")

    def test_no_command_is_named_like_a_standard_module(self):
        """The scripts put their folder first on the path: a scripts/queue.py would replace the standard `queue`."""
        root = Path(cmds.__file__).resolve().parent.parent
        files = [f for folder in ("scripts", "tools") for f in (root / folder).glob("*.py")]
        self.assertGreater(len(files), 50)
        self.assertEqual([f.name for f in files if f.stem in sys.stdlib_module_names], [])


if __name__ == "__main__":
    unittest.main()
