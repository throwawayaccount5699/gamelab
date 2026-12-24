"""tests.real_captures: the capture names of the real-data tests come from the work folder (ENV-7). Synthetic."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import real_captures


class Named(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.streams = self.work / "captures" / "streams"
        for n in ("cap-a", "cap-b"):
            (self.streams / n).mkdir(parents=True)
        patch = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)})
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, text):
        (self.work / real_captures.FILE).write_text(text, encoding="utf-8", newline="\n")

    def named(self, names):
        self.write(json.dumps({"test_x": names}))
        return real_captures.named("test_x")

    def test_existing_folders_in_the_listed_order(self):
        self.assertEqual(self.named(["cap-b", "cap-a"]), ([self.streams / "cap-b", self.streams / "cap-a"], 2))

    def test_a_folder_that_does_not_exist_is_counted_but_not_returned(self):
        self.assertEqual(self.named(["cap-none", "cap-a"]), ([self.streams / "cap-a"], 2))

    def test_a_file_is_not_a_folder(self):
        (self.streams / "cap-file").write_text("", encoding="utf-8")
        self.assertEqual(self.named(["cap-file"]), ([], 1))

    def test_missing_file_gives_nothing(self):
        self.assertEqual(real_captures.named("test_x"), ([], 0))

    def test_malformed_file_gives_nothing(self):
        for text in ("", "{", "[]", "3", '"test_x"', "null", "{}", '{"test_y": ["cap-a"]}'):
            with self.subTest(text=text):
                self.write(text)
                self.assertEqual(real_captures.named("test_x"), ([], 0))

    def test_value_that_is_not_a_list_of_strings_gives_nothing(self):
        for names in ("cap-a", None, 1, {"cap-a": 1}, ["cap-a", 1], [["cap-a"]]):
            with self.subTest(names=names):
                self.assertEqual(self.named(names), ([], 0))

    def test_empty_list_gives_nothing(self):
        self.assertEqual(self.named([]), ([], 0))

    def test_a_name_that_leaves_the_streams_folder_is_refused_without_quoting_it(self):
        for name in ("../zorb", "zorb/x", "/zorb", "zorb\\x", "..", ".", ""):
            with self.subTest(name=name), self.assertRaises(ValueError) as cm:
                self.named(["cap-a", name])
            self.assertIn("test_x", str(cm.exception))
            self.assertNotIn("zorb", str(cm.exception))

    def test_a_work_folder_without_streams_falls_back_to_the_one_beside_the_checkout(self):
        self.write(json.dumps({"test_x": ["cap-a"]}))
        with tempfile.TemporaryDirectory() as other, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": other}), \
                mock.patch.object(real_captures, "main_checkout", lambda: self.work.parent / "checkout"), \
                mock.patch.object(real_captures, "WORK_DIR_NAME", self.work.name):
            self.assertEqual(real_captures.named("test_x"), ([self.streams / "cap-a"], 1))

    def test_skip_message_names_the_file_and_the_key(self):
        self.assertEqual(real_captures.needs("test_modes"),
                         'needs the captures listed under "test_modes" in WORK/test-captures.json')


if __name__ == "__main__":
    unittest.main()
