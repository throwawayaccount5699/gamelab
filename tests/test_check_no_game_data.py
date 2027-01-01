import contextlib
import gzip
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_no_game_data as c  # noqa: E402


class CheckNoGameData(unittest.TestCase):
    def test_plain_text_passes(self):
        self.assertEqual(c.check_file("docs/x.md", b"# hello\n"), [])

    def test_renamed_executable_is_caught_by_magic(self):
        self.assertIn("PE executable", c.check_file("notes.txt", b"MZ\x90\x00" + b"\0" * 64))

    def test_blocked_extension(self):
        self.assertTrue(c.check_file("a.pak", b"x"))

    def test_the_games_own_containers(self):
        # an encrypted .jsone / igame.pkg entry starts with FF FF FF FF (gamelab/pkg.py MAGIC), whatever its name
        self.assertTrue(c.check_file("notes.txt", b"\xff\xff\xff\xff" + b"\x10\x00\x00\x00" + b"\x01" * 16))
        for ext in (".jsone", ".luae", ".pkg", ".lpak", ".codee", ".kv"):
            self.assertTrue(c.check_file("Game" + ext, b"{}"), ext)

    def test_member_of_a_zip_is_checked(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("tex.txt", b"DDS " + b"\0" * 124)
        reasons = c.check_file("bundle.zip", buf.getvalue())
        self.assertTrue(any("DDS texture in archive" in r for r in reasons), reasons)

    def test_gzip_stream_is_checked(self):
        reasons = c.check_file("x.gz", gzip.compress(b"OggS" + b"\0" * 32))
        self.assertTrue(any("Ogg" in r for r in reasons), reasons)

    def test_stores_and_model_files(self):
        for ext in (".db", ".sqlite", ".sqlite3", ".pkl", ".joblib", ".pt", ".pth", ".ckpt", ".safetensors", ".onnx",
                    ".lgb", ".npy", ".npz"):
            self.assertTrue(c.check_file("history" + ext, b"x"), ext)
        self.assertIn("SQLite database", c.check_file("notes.txt", b"SQLite format 3\x00" + b"\0" * 64))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("h.db", b"x")
        self.assertTrue(any(".db file in archive" in r for r in c.check_file("b.zip", buf.getvalue())))
        self.assertEqual(c.check_file("docs/x.md", b"The SQLite format 3 header is refused.\n"), [])

    def test_order_files_and_models_are_known_by_their_keys(self):
        order = {"pool": [1, 2], "size": 1, "scores": {"7": [0.5, 1]}}  # the least that a search reads
        model = {"model": "trees", "pool": [1, 2], "size": 1, "features": ["a"], "trees": {"regression": "tree"}, "digest": "0"}
        for doc, what in ((order, "order of teams"), (dict(order, model="0", part=None), "order of teams"), (model, "model of teams")):
            for name, data in (("notes.txt", json.dumps(doc)), ("a.json", "\n" + json.dumps(doc, indent=1)), ("b.md", "\ufeff" + json.dumps(doc))):
                self.assertTrue(any(what in r for r in c.check_file(name, data.encode())), (name, what))
            self.assertTrue(any(what in r for r in c.check_file("x.gz", gzip.compress(json.dumps(doc).encode()))), what)
        for fine in ('{"pool": [1], "size": 5}', '["pool", "size", "scores"]', "{" * 9, "[" * 200000, 'x = {"pool": 1, "size": 2, "scores": 3}'):
            self.assertEqual(c.check_file("x.txt", fine.encode()), [], fine[:40])

    def test_long_hex_dump_in_text(self):
        self.assertTrue(c.check_file("x.py", b"data = '" + b"ab " * 600 + b"'\n"))


class Commits(unittest.TestCase):
    def test_a_file_that_a_later_commit_removed_is_found(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update({f"GIT_{r}_{k}": v for r in ("AUTHOR", "COMMITTER")
                    for k, v in (("NAME", "t"), ("EMAIL", "t@example.com"))}, GIT_CONFIG_GLOBAL=os.devnull)
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, env, clear=True):
            def git(*a):
                subprocess.run(["git", *a], cwd=d, check=True, capture_output=True)
            git("init", "-q")
            for text in ("fine\n", "ab" * 600, "fine again\n"):
                Path(d, "é x.txt").write_text(text, encoding="utf-8")
                git("add", "-A")
                git("commit", "-q", "-m", "x")
            os.chdir(d)
            try:
                for revs, code, says in ((["HEAD"], 1, "é x.txt: long hex"), (["HEAD~1..HEAD"], 0, ""),
                                         (["HEAD..HEAD"], 2, "no commit"), (["absent"], 2, "cannot read"), ([], 2, "")):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                        self.assertEqual(c.main(["--commits", *revs]), code, revs)
                    self.assertIn(says, out.getvalue())
            finally:
                os.chdir(before)


class SecretKeys(unittest.TestCase):
    def test_a_key_from_the_work_folder_is_caught_raw_and_as_hex(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as work:
            os.mkdir(os.path.join(work, "keys"))
            with open(os.path.join(work, "keys", "asset.key"), "wb") as f:
                f.write(b"synthetic-key-for-tests\n")
            old = os.environ.get("GAMELAB_WORK_DIR")
            os.environ["GAMELAB_WORK_DIR"] = work
            try:
                keys = c.secret_keys()
            finally:
                if old is None:
                    del os.environ["GAMELAB_WORK_DIR"]
                else:
                    os.environ["GAMELAB_WORK_DIR"] = old
        self.assertTrue(c.check_file("x.py", b"K = b'synthetic-key-for-tests'\n", keys))
        self.assertTrue(c.check_file("x.md", b"key " + b"synthetic-key-for-tests".hex().encode(), keys))
        self.assertEqual(c.check_file("x.md", b"no key here\n", keys), [])
        buf = io.BytesIO()  # deflated, so the key's bytes are not visible in the zip itself
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("notes.txt", b"padding " * 50 + b"synthetic-key-for-tests" + b" padding" * 50)
        self.assertNotIn(b"synthetic-key-for-tests", buf.getvalue())
        self.assertTrue(any("key" in r for r in c.check_file("notes.zip", buf.getvalue(), keys)))
        self.assertTrue(any("key" in r for r in c.check_file("n.gz", gzip.compress(b"x synthetic-key-for-tests"), keys)))

    def test_a_hex_key_is_caught_in_either_case(self):
        keys = [b"0123456789abcdef0123456789abcdef", b"0123456789abcdef0123456789abcdef".hex().encode()]
        self.assertTrue(c.check_file("x.md", b"key 0123456789ABCDEF0123456789ABCDEF\n", keys))
        self.assertTrue(c.check_file("x.md", b"0123456789abcdef0123456789abcdef".hex().upper().encode(), keys))

    def test_a_worktree_finds_the_work_folder_of_its_checkout(self):
        # .claude/worktrees/<name> inside the checkout: the outermost folder with the marker is the checkout
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as top:
            checkout = os.path.join(top, "afk-simulator")
            tree = os.path.join(checkout, ".claude", "worktrees", "w")
            os.makedirs(tree)
            for d in (checkout, tree):
                open(os.path.join(d, ".analysis-root"), "w").close()
            self.assertEqual(c.main_checkout(tree), checkout)
            self.assertEqual(c.main_checkout(checkout), checkout)

    def test_no_keys_folder_means_no_key_check(self):
        self.assertEqual(c.check_file("x.md", b"anything\n", []), [])


if __name__ == "__main__":
    unittest.main()
