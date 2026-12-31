"""The name of the private notes folder stands in the two resolvers only, and its old name nowhere (ENV-7).
Nor does any file send a reader to a place or a command that is gone: tasks are in the queue, and agents do not push."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from gamelab import paths

ROOT = Path(__file__).resolve().parent.parent
OLD_NAME = "afk" + "-notes"  # in two pieces: this file is tracked too


@unittest.skipUnless(shutil.which("git") and (ROOT / ".git").exists(), "needs git and a checkout")
class Names(unittest.TestCase):
    def holding(self, pattern):
        """The tracked files whose path or bytes match `pattern`."""
        listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        files = [name for name in listed.split("\0") if name and (ROOT / name).is_file()]
        self.assertGreater(len(files), 100)
        rx = re.compile(pattern.encode())
        return sorted(name for name in files if rx.search(name.encode()) or rx.search((ROOT / name).read_bytes()))

    def test_no_tracked_file_names_the_old_folder(self):
        self.assertEqual(self.holding("(?i)" + re.escape(OLD_NAME)), [])

    def test_the_folder_name_stands_in_two_files(self):
        """A file name that only starts like the folder (the state file of scripts/notes.py) is another name."""
        name = rf"(?<![\w-]){re.escape(paths.NOTES_DIR_NAME)}(?![\w-]|\.json)"
        self.assertEqual(self.holding(name), ["gamelab/paths.py", "scripts/check_personal.py"])

    def test_no_tracked_file_names_the_old_issue_or_the_old_commands(self):
        """The guard still refuses the old commands: older branches hold the scripts."""
        allowed = {".claude/hooks/guard.py", "tests/test_guard.py", "tests/test_notes_names.py"}
        found = self.holding(r"(?i)issue_row|open-items|coordination[\s#>]+issue|notes\.py[`'\"\s]+push")
        self.assertEqual(sorted(set(found) - allowed), [])


if __name__ == "__main__":
    unittest.main()
