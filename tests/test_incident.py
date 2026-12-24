"""scripts/incident.py: the way back to private (ENV-7). gh is a stand-in with one made-up repository; nothing here
reaches GitHub."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import incident  # noqa: E402

REPO = "made-up-owner/made-up-repo"
TOKEN = "made-up-credential-value"
FIRST = f"repository: {REPO} (id 7), "


class Incident(unittest.TestCase):
    def setUp(self):
        self.repo = {"full_name": REPO, "id": 7, "visibility": "public", "owner": {"login": "made-up-owner"},
                     "forks_count": 0, "stargazers_count": 3, "watchers_count": 3, "subscribers_count": 1,
                     "permissions": {"admin": True, "push": True}}
        self.pulls = []
        self.calls, self.envs = [], []
        self.get_fails = self.patch_fails = None  # what gh writes to stderr
        self.acts = True  # whether a PATCH changes the visibility

    def run_gh(self, cmd, **kw):
        self.calls.append(cmd)
        self.envs.append(kw["env"])
        method, path = cmd[3], cmd[4]
        if method == "PATCH":
            self.assertEqual(cmd[4:], [f"repos/{REPO}", "-f", "visibility=private"])
            if self.acts:
                self.repo["visibility"] = "private"
            if self.patch_fails:
                return subprocess.CompletedProcess(cmd, 1, "", self.patch_fails)
            return subprocess.CompletedProcess(cmd, 0, "{}", "")
        self.assertEqual(method, "GET")
        if self.get_fails and (self.get_fails[0] == "always" or self.writes()):
            return subprocess.CompletedProcess(cmd, 1, "", self.get_fails[1])
        answer = self.pulls if "/pulls?" in path else self.repo
        return subprocess.CompletedProcess(cmd, 0, json.dumps(answer), "")

    def writes(self):
        return sum(c[3] != "GET" for c in self.calls)

    def run_(self, *argv, run=None, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(subprocess, "run", run or self.run_gh), mock.patch.dict(os.environ, env or {}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = incident.main(list(argv))
            except SystemExit as e:  # argparse
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def private(self, **kw):
        return self.run_("private", "--repo", REPO, **kw)

    # ---- private ----

    def test_a_public_repository_goes_private(self):
        self.assertEqual(self.private(), (0, f"{FIRST}public\nvisibility: private\nforks: 0\n", ""))
        self.assertEqual(self.writes(), 1)

    def test_already_private_sends_nothing(self):
        self.repo["visibility"] = "private"
        code, out, _ = self.private()
        self.assertEqual((code, self.writes()), (0, 0))
        self.assertIn("visibility: private (it was already, nothing was sent)\nforks: 0\n", out)

    def test_forks_stay_public_and_it_still_goes_private(self):
        self.repo["forks_count"] = 2
        code, out, _ = self.private()
        self.assertEqual((code, self.repo["visibility"]), (0, "private"))
        self.assertIn("visibility: private\nforks: 2: they stay public", out)

    def test_a_refused_call_says_nothing_was_changed(self):
        self.acts, self.patch_fails = False, "gh: made-up refusal (HTTP 403)\n"
        code, out, err = self.private()
        self.assertEqual(code, 5)
        self.assertNotIn("visibility: private", out)
        self.assertIn("NOTHING WAS CHANGED: the visibility is still public", err)
        self.assertIn("HTTP 403", err)

    def test_a_call_that_worked_though_gh_failed_is_done(self):
        self.patch_fails = "gh: made-up timeout\n"
        code, out, _ = self.private()
        self.assertEqual(code, 0)
        self.assertIn("visibility: private\n", out)

    def test_a_call_taken_but_not_acted_on_fails(self):
        self.acts = False
        code, _, err = self.private()
        self.assertEqual(code, 5)
        self.assertIn("NOTHING WAS CHANGED", err)

    def test_no_answer_after_the_call_is_not_known(self):
        self.get_fails = ("after the call", "gh: made-up outage (HTTP 502)\n")
        code, out, err = self.private()
        self.assertEqual(code, 5)
        self.assertNotIn("visibility:", out)
        self.assertIn("NOT KNOWN WHETHER ANYTHING WAS CHANGED", err)
        self.assertNotIn("NOTHING WAS", err)

    def test_gh_failing_at_the_first_question(self):
        self.get_fails = ("always", "gh: made-up outage (HTTP 502)\n")
        code, _, err = self.private()
        self.assertEqual((code, self.writes()), (5, 0))
        self.assertIn("NOTHING WAS CHANGED", err)

    def test_gh_missing(self):
        code, _, err = self.private(run=mock.Mock(side_effect=FileNotFoundError))
        self.assertEqual(code, 5)
        self.assertIn("gh is not installed", err)
        self.assertIn("NOTHING WAS CHANGED", err)

    def test_another_repository_than_named_is_refused(self):
        self.repo["full_name"] = "made-up-owner/new-name"
        code, out, err = self.private()
        self.assertEqual((code, self.writes()), (2, 0))
        self.assertIn("repository: made-up-owner/new-name (id 7), public", out)
        self.assertIn("NOTHING WAS CHANGED", err)

    def test_private_needs_the_name(self):
        code, _, err = self.run_("private")
        self.assertEqual((code, self.calls), (2, []))
        self.assertIn("--repo", err)

    # ---- drill, status, token ----

    def test_drill_changes_nothing(self):
        for now, would in (("private", "the real run would send nothing"), ("public", "would take 1 call")):
            self.repo["visibility"] = now
            for more in ([], ["--repo", REPO]):
                self.assertEqual(self.run_("private", "--drill", *more),
                                 (0, f"{FIRST}{now}\ndrill: visibility {now}, {would}\n", ""))
        self.assertEqual(self.writes(), 0)

    def test_drill_without_the_admin_right(self):
        for given in ({"admin": False, "push": True}, {}, None):
            for self.repo["visibility"] in ("private", "public"):
                self.repo["permissions"] = given
                code, out, err = self.run_("private", "--drill", "--repo", REPO)
                self.assertEqual(code, 5)
                self.assertNotIn("drill:", out)
                self.assertIn("the signed-in gh account cannot change this repository", err)

    def test_status_counts_pull_requests_of_others(self):
        self.pulls = [{"user": {"login": login}} for login in ("made-up-owner", "someone", "another")] + [{"user": None}]
        self.repo["forks_count"] = 2
        self.assertEqual(self.run_("status", "--repo", REPO), (
            0, f"{FIRST}public\nforks 2, stars 3, watchers 1, open pull requests by others 3\n", ""))
        self.assertEqual(self.writes(), 0)

    def test_the_callers_token_is_used_and_never_printed(self):
        self.acts, self.patch_fails = False, f"gh: made-up refusal of {TOKEN} (HTTP 401)\n"
        code, out, err = self.private(env={"GH_TOKEN": TOKEN})
        self.assertEqual(code, 5)
        self.assertEqual({e.get("GH_TOKEN") for e in self.envs}, {TOKEN})
        self.assertNotIn(TOKEN, out + err + str(self.calls))
        self.assertIn("(token)", err)


if __name__ == "__main__":
    unittest.main()
