"""tools/briefs.py: the count of heroes with a brief, on hand-written files in a temporary work folder (OPT-63)."""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.paths import REPO_ROOT
from tools import briefs


class CoveredTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.folder = self.work / "learn" / "briefs"
        (self.folder / "heroes").mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def brief(self, name, text):
        (self.folder / name).write_text(text, encoding="utf-8")

    def run_covered(self, *argv):
        """(exit code, stdout, stderr) of `covered ARGV`."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = briefs.main(["covered", *argv])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_all_covered_exits_0_and_reads_sub_folders(self):
        self.brief("a.md", "briefed hero ids: 1,2\n# A\n")
        self.brief("heroes/b.md", "briefed hero ids: 3\n")
        code, out, _ = self.run_covered("--ids", "3,1,2")
        self.assertEqual(code, 0)
        self.assertIn("heroes with a brief: 3 of 3\n", out)
        self.assertNotIn("without a brief", out)

    def test_missing_ids_are_printed_and_exit_1(self):
        self.brief("a.md", "briefed hero ids: 1\n")
        code, out, _ = self.run_covered("--ids", "9,1,7")
        self.assertEqual(code, 1)
        self.assertIn("heroes with a brief: 1 of 3\nwithout a brief: 9,7\n", out)

    def test_file_without_the_header_is_ignored_and_counted(self):
        self.brief("a.md", "briefed hero ids: 1\n")
        self.brief("mode.md", "# A mode\nbriefed hero ids: 2\n")
        code, out, _ = self.run_covered("--ids", "1,2")
        self.assertEqual(code, 1)
        self.assertIn("brief files: 1 with hero ids, 1 without", out)
        self.assertIn("without a brief: 2\n", out)

    def test_a_byte_order_mark_and_any_case_are_accepted_in_the_header(self):
        self.brief("a.md", "\ufeffbriefed hero ids: 1\n")
        self.brief("b.md", "Briefed Hero IDs: 2\n")
        self.brief("c.md", "\ufeffBRIEFED HERO IDS: 3\n")
        code, out, _ = self.run_covered("--ids", "1,2,3")
        self.assertEqual(code, 0)
        self.assertIn("brief files: 3 with hero ids, 0 without", out)

    def test_repeated_id_counts_once(self):
        self.brief("a.md", "briefed hero ids: 1\n")
        code, out, _ = self.run_covered("--ids", "1,1,2,2")
        self.assertEqual(code, 1)
        self.assertIn("heroes with a brief: 1 of 2\nwithout a brief: 2\n", out)

    def test_id_in_two_briefs_counts_once(self):
        self.brief("a.md", "briefed hero ids: 1,2\n")
        self.brief("b.md", "briefed hero ids: 2\n")
        code, out, _ = self.run_covered("--ids", "2")
        self.assertEqual(code, 0)
        self.assertIn("heroes with a brief: 1 of 1\n", out)

    def test_empty_folder_is_0_of_m(self):
        code, out, _ = self.run_covered("--ids", "1,2")
        self.assertEqual(code, 1)
        self.assertIn("heroes with a brief: 0 of 2\n", out)

    def test_ids_from_a_file(self):
        self.brief("a.md", "briefed hero ids: 1,2\n")
        ids = self.work / "ids.txt"
        ids.write_text("1\n2\n\n3\n", encoding="utf-8")
        code, out, _ = self.run_covered("--file", str(ids))
        self.assertEqual(code, 1)
        self.assertIn("heroes with a brief: 2 of 3\nwithout a brief: 3\n", out)

    def test_no_ids_is_refused(self):
        empty = self.work / "ids.txt"
        empty.write_text("\n", encoding="utf-8")
        for argv in ((), ("--ids", ""), ("--file", str(empty))):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_covered(*argv)[0], 2)

    def test_ids_and_file_together_are_refused(self):
        ids = self.work / "ids.txt"
        ids.write_text("1\n", encoding="utf-8")
        self.assertEqual(self.run_covered("--ids", "1", "--file", str(ids))[0], 2)

    def test_item_that_is_no_whole_number_is_refused(self):
        ids = self.work / "ids.txt"
        ids.write_text("1\n2.5\n", encoding="utf-8")
        for argv in (("--ids", "1,x"), ("--ids", "1,-2"), ("--file", str(ids))):
            with self.subTest(argv=argv):
                code, out, err = self.run_covered(*argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("not a whole number", err)

    def test_missing_file_and_bad_header_are_refused_by_name(self):
        code, _, err = self.run_covered("--file", str(self.work / "none.txt"))
        self.assertEqual(code, 2)
        self.assertIn("none.txt", err)
        self.brief("bad.md", "briefed hero ids: 1, two\n")
        code, _, err = self.run_covered("--ids", "1")
        self.assertEqual(code, 2)
        self.assertIn("bad.md", err)

    def test_out_holds_the_missing_ids_one_a_line(self):
        self.brief("a.md", "briefed hero ids: 1\n")
        out = self.work / "new" / "missing.txt"
        self.assertEqual(self.run_covered("--ids", "9,1,7", "--out", str(out))[0], 1)
        self.assertEqual(out.read_bytes(), b"9\n7\n")

    def test_out_that_exists_is_refused_and_kept(self):
        self.brief("a.md", "briefed hero ids: 1\n")
        out = self.folder / "a.md"
        self.assertEqual(self.run_covered("--ids", "1,2", "--out", str(out))[0], 2)
        self.assertEqual(out.read_text(encoding="utf-8"), "briefed hero ids: 1\n")

    def test_out_inside_the_repository_is_refused(self):
        out = REPO_ROOT / "missing-briefs.txt"
        code, _, err = self.run_covered("--ids", "1", "--out", str(out))
        self.assertEqual(code, 2)
        self.assertIn("inside the source tree", err)
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
