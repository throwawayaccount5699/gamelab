"""scripts/github.py: the call of `gh`, its errors, and whose text counts. A stand-in for the process, no network."""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import github  # noqa: E402


def ended(code=0, stdout="", stderr=""):
    return mock.Mock(returncode=code, stdout=stdout, stderr=stderr)


class RunGh(unittest.TestCase):
    def failure(self, **how):
        with mock.patch.object(github.subprocess, "run", **how), self.assertRaises(github.Stop) as stop:
            github.code_gh("pr", "view", "7")
        self.assertEqual(stop.exception.code, 5)
        return stop.exception

    def test_gh_missing_or_signed_out_is_a_stop_and_no_failure_of_gh(self):
        for how in ({"side_effect": FileNotFoundError}, {"return_value": ended(1, "half a page", "run gh auth login")},
                    {"return_value": ended(4, stderr="authentication required")}):
            with self.subTest(how):
                self.assertNotIsInstance(self.failure(**how), github.GhFailed)

    def test_any_other_failure_is_gh_failed_and_says_a_short_part(self):
        error = self.failure(return_value=ended(1, stderr=" HTTP 502 " + "x" * 500 + "\n"))
        self.assertIsInstance(error, github.GhFailed)
        self.assertEqual(str(error), "gh pr view failed: HTTP 502 " + "x" * 191)
        self.assertEqual(error.uncut, ("gh pr view failed: ", "HTTP 502 " + "x" * 500))

    def test_it_runs_in_the_folder_without_the_gh_repo_of_the_caller(self):
        with mock.patch.dict(os.environ, GH_REPO="someone/else", GIT_DIR="/elsewhere"), \
                mock.patch.object(github.subprocess, "run", return_value=ended(stdout="said\n")) as run:
            self.assertEqual(github.code_gh("api", "user"), "said\n")
            self.assertEqual((run.call_args.args[0], run.call_args.kwargs["cwd"]), (["gh", "api", "user"], ROOT))
            self.assertFalse({"GH_REPO", "GIT_DIR"} & set(run.call_args.kwargs["env"]))
            github.run_gh("folder", ["api"], input="text", env={"GH_REPO": "made-up/one"})
        self.assertEqual((run.call_args.kwargs["cwd"], run.call_args.kwargs["input"]), ("folder", "text"))
        self.assertEqual(run.call_args.kwargs["env"]["GH_REPO"], "made-up/one")  # the one that the script names counts


class Outside(unittest.TestCase):
    """Text of people who are not the owner, a member or a collaborator is a number."""

    def test_members_and_collaborators_count_and_an_unknown_association_does_not(self):
        for key in ("authorAssociation", "author_association"):  # `gh pr view` and the REST lists
            items = [{key: a} for a in ("OWNER", "MEMBER", "COLLABORATOR", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR",
                                        "NONE", None)] + [{}]
            self.assertEqual(github.inside(items), (items[:3], 5))

    def test_the_line_counts_each_kind_and_is_empty_without_any(self):
        self.assertEqual(github.outside_line({"comment": 3, "pull request": 1}),
                         "3 comments and 1 pull request from outside, not shown")
        self.assertEqual(github.outside_line({"comment": 0, "pull request": 2}),
                         "2 pull requests from outside, not shown")
        self.assertEqual((github.outside_line({"comment": 0}), github.outside_line({})), ("", ""))

    def test_every_page_of_pull_requests_is_read(self):
        # gh prints one JSON object per line, one page after the other; U+2028 is no line end there
        prs = [{"number": n, "title": f"SIM-{n} a\u2028b", "headRefName": "x",
                "author_association": "OWNER" if n % 2 else "NONE"} for n in range(1, 251)]
        calls = []

        def gh(*args):
            calls.append(args)
            return "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in prs)

        self.assertEqual(github.pull_requests(gh, "all"), (prs[::2], 125))
        self.assertEqual(len(calls), 1)
        self.assertIn("--paginate", calls[0])
        self.assertIn("repos/{owner}/{repo}/pulls?state=all&per_page=100", calls[0])


if __name__ == "__main__":
    unittest.main()
