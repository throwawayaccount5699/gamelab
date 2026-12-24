"""scripts/publisher.py: the public repository takes only the credential named in publish.login (ENV-7). git and gh are
stand-ins; every login and token here is made up."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import publisher  # noqa: E402

TOKEN = "made-up-token"


class PublisherTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.keys = Path(tmp.name).resolve() / "keys"
        self.keys.mkdir()
        os.environ["GAMELAB_WORK_DIR"] = str(self.keys.parent)  # tests/conftest.py puts it back
        self.file = self.keys / "publish.login"
        self.file.write_text("Made-Up-Owner\n", encoding="utf-8")
        self.repo = "public made-up-owner"
        self.gh_login = self.git_login = "made-up-owner"
        self.url = "https://github.com/" "made-up-owner/x.git"
        self.password = f"password={TOKEN}\n"
        self.calls = []

    def code_gh(self, *a):
        self.calls.append(a)
        return (self.gh_login if a[1] == "user" else self.repo) + "\n"

    def run_(self, command, env, input=None, **kw):
        self.calls.append(tuple(command))
        self.assertNotIn(TOKEN, " ".join(command))  # `ps` shows a command line
        if command[:3] == ["git", "remote", "get-url"]:
            self.assertEqual(command[3:], ["--push", "--all", "origin"])
            return SimpleNamespace(returncode=0, stdout=self.url + "\n")
        if command[:3] == ["git", "credential", "fill"]:
            self.assertEqual((env["GIT_TERMINAL_PROMPT"], env["GIT_ASKPASS"]), ("0", ""))
            self.assertTrue(input.startswith("protocol=https\nhost=github.com\n"))
            return SimpleNamespace(returncode=0 if self.password else 128, stdout="username=x\n" + self.password)
        self.assertEqual((command[:3], env["GH_TOKEN"]), (["gh", "api", "user"], TOKEN))
        return SimpleNamespace(returncode=0 if self.git_login else 1, stdout=self.git_login)

    def check(self, name, *args):
        """What the check refuses with, or None."""
        with mock.patch.object(publisher.issue_row, "code_gh", self.code_gh), \
                mock.patch.object(publisher.subprocess, "run", self.run_):
            try:
                getattr(publisher, name)(*args)
            except publisher.Stop as e:
                self.assertEqual(e.code, 5)
                for secret in (TOKEN, "made-up-owner", "Made-Up-Owner", "someone"):
                    self.assertNotIn(secret, str(e))
                return str(e)

    def test_the_named_credential_passes(self):
        self.assertIsNone(self.check("check_gh"))
        self.assertIsNone(self.check("check_push"))

    def test_another_credential_is_refused(self):
        self.gh_login = self.git_login = "someone"
        self.assertIn("the credential of gh", self.check("check_gh"))
        self.assertIn("the credential of git", self.check("check_push"))

    def test_git_and_gh_are_asked_apart(self):
        self.git_login = "someone"
        self.assertIsNone(self.check("check_gh"))
        self.assertIn("use scripts/publish.py", self.check("check_push"))
        self.gh_login, self.git_login = "someone", "made-up-owner"
        self.assertIsNotNone(self.check("check_gh"))
        self.assertIsNone(self.check("check_push"))

    def test_no_credential_is_not_the_expected_one(self):
        self.password = ""
        self.assertIsNotNone(self.check("check_push"))
        self.password, self.git_login = f"password={TOKEN}\n", ""  # a token that GitHub refuses
        self.assertIsNotNone(self.check("check_push"))

    def test_without_the_file_nothing_is_asked(self):
        self.file.unlink()
        self.gh_login = self.git_login = "someone"
        self.assertEqual((self.check("check_gh"), self.check("check_push"), self.calls), (None, None, []))

    def test_only_the_public_repository_is_guarded(self):
        self.gh_login = self.git_login = "someone"
        for repo, guarded in (("private someone", False), ("internal someone", False), ("public someone", True),
                              ("private made-up-owner", True), ("null null", True)):
            self.repo = repo
            self.assertEqual([self.check(n) is not None for n in ("check_gh", "check_push")], [guarded] * 2, repo)

    def test_a_push_address_that_cannot_be_checked(self):
        for url in ("git" "@github.com:made-up-owner/x.git", "https://x:y" "@github.com/" "made-up-owner/x.git", "",
                    "https://github.com.example.com/a/b"):
            self.url = url
            self.assertIn("cannot be checked", self.check("check_push"), url)

    def test_every_push_address_is_checked(self):
        self.gh_login = self.git_login = "someone"
        self.url = "https://example.com/a/b.git"
        self.assertIsNone(self.check("check_push"))
        self.url += "\nhttps://github.com/" "made-up-owner/x.git"
        self.assertIn("the credential of git", self.check("check_push"))

    def test_the_target_decides(self):
        self.git_login = "someone"
        for url in ("/a/folder.git", "file:///a/folder", "https://example.com/a/b"):
            self.assertIsNone(self.check("check_address", url), url)
        self.assertEqual(self.calls, [])
        self.assertIsNotNone(self.check("check_address", "https://github.com/" "made-up-owner/x"))

    def test_account_data_without_the_file(self):
        self.file.unlink()
        (self.keys / "accounts.json").write_text("{}", encoding="utf-8")
        for repo, stops in (("private someone", False), ("internal someone", False), ("public someone", True),
                            ("", True)):
            self.repo = repo
            for name in ("check_gh", "check_push"):
                said = self.check(name)
                self.assertEqual(said is not None and "publish.login is missing" in said, stops, (repo, name))
        self.url = "/a/folder.git"
        self.assertIsNone(self.check("check_push"))

    def test_a_file_that_holds_no_login(self):
        for text in ("", "two words\n", "a\nb\n"):
            self.file.write_text(text, encoding="utf-8")
            self.assertIn("does not hold one login", self.check("check_gh"))
        self.file.write_bytes(b"\xff")
        self.assertIn("cannot be read", self.check("check_push"))


if __name__ == "__main__":
    unittest.main()
