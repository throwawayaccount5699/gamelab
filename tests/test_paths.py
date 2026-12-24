import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import paths
from gamelab.paths import InsideRepoError, ensure_outside_repo

REPO = Path(__file__).resolve().parent.parent
NO_ENV = {k: v for k, v in os.environ.items() if k not in (paths.GAME_DIR_ENV, paths.WORK_DIR_ENV)}


class EnsureOutsideRepo(unittest.TestCase):
    def test_rejects_paths_inside_this_repo(self):
        with self.assertRaises(InsideRepoError):
            ensure_outside_repo(REPO / "reports" / "out.csv")

    def test_accepts_a_temp_folder(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(ensure_outside_repo(os.path.join(d, "x")), Path(d, "x").resolve())


class DefaultFolders(unittest.TestCase):
    def test_siblings_of_the_repository_when_unset(self):
        with mock.patch.dict(os.environ, NO_ENV, clear=True):
            base = paths.main_checkout(REPO).parent
            self.assertEqual(paths.game_dir(), (base / "afk-game").resolve())
            self.assertEqual(paths.work_dir("protos"), (base / "afk-work" / "protos").resolve())

    def test_environment_overrides(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {paths.GAME_DIR_ENV: d, paths.WORK_DIR_ENV: d}):
            self.assertEqual(paths.game_dir(), Path(d).resolve())
            self.assertEqual(paths.work_dir(), Path(d).resolve())

    def test_work_dir_inside_repo_is_refused(self):
        with mock.patch.dict(os.environ, {paths.WORK_DIR_ENV: str(REPO / "work")}):
            with self.assertRaises(InsideRepoError):
                paths.work_dir()

    def test_default_builds_lists_builds_and_install_folders(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("afk.apk", "afk.ipa", "notes.txt", ".DS_Store"):
                Path(d, name).write_bytes(b"")
            Path(d, "windows").mkdir()
            with mock.patch.dict(os.environ, {paths.GAME_DIR_ENV: d}):
                self.assertEqual([p.name for p in paths.default_builds()], ["afk.apk", "afk.ipa", "windows"])

    def test_missing_game_folder_explains_itself(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {paths.GAME_DIR_ENV: os.path.join(d, "nope")}):
            with self.assertRaises(SystemExit) as cm:
                paths.default_builds()
            self.assertIn("does not exist", str(cm.exception))



class HotupdateWorkDir(unittest.TestCase):
    def test_beside_the_given_work_folder(self):
        self.assertEqual(paths.hotupdate_work_dir(Path("/a/b")), Path("/a/afk-work-hotupdate"))


class MainCheckout(unittest.TestCase):
    """The outermost folder holding the marker; git's layout plays no part, so plain folders stand in for checkouts."""

    def checkout(self, path):
        path.mkdir(parents=True)
        (path / paths.MARKER).write_text("", encoding="utf-8")
        return path

    def test_plain_checkout_is_its_own(self):
        with tempfile.TemporaryDirectory() as d:
            main = self.checkout(Path(d, "afk-simulator"))
            self.assertEqual(paths.main_checkout(main), main)

    def test_worktree_inside_the_folder(self):
        with tempfile.TemporaryDirectory() as d:
            main = self.checkout(Path(d, "afk-simulator"))
            wt = self.checkout(main / ".claude" / "worktrees" / "x")
            self.assertEqual(paths.main_checkout(wt), main)

    def test_sibling_checkout_is_its_own(self):
        with tempfile.TemporaryDirectory() as d:
            self.checkout(Path(d, "afk-simulator"))
            ld7 = self.checkout(Path(d, "afk-simulator-ld7"))
            self.assertEqual(paths.main_checkout(ld7), ld7)


if __name__ == "__main__":
    unittest.main()
