"""scripts/flip_check.py: what GitHub still shows of a repository's past (ENV-7). gh and github.com are stand-ins that
answer in the shapes of the API, made by hand; `owner` runs the real scripts/check_personal.py with a made-up list."""
import contextlib
import email.message
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import flip_check  # noqa: E402

REPO = "made-up-owner/made-up-repo"
BASE = f"repos/{REPO}"
FIRST = f"repository: {REPO} (id 7), private\n"
OLD, OLD2, GONE, TIP = "a1" * 20, "b2" * 20, "c3" * 20, "d4" * 20
TOKEN = "made-up-credential-value"


def event(kind, ref="refs/heads/main"):
    return {"id": 1, "before": "0" * 40, "after": TIP, "ref": ref, "activity_type": kind}


def commit(author, committer="noreply@github.com"):
    return {"sha": TIP, "commit": {"author": {"email": author}, "committer": {"email": committer}}}


class FlipCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        os.environ["GAMELAB_WORK_DIR"] = str(self.tmp / "work")  # no account data; tests/conftest.py puts it back
        self.ids = self.tmp / "ids.txt"
        self.ids.write_text(f"# replaced\n{OLD}\n{GONE}\n", encoding="utf-8")
        self.calls, self.asked, self.site = [], [], {}
        # path without its query -> the answer, or the HTTP status of a failure
        self.hub = {
            BASE: {"full_name": REPO, "id": 7, "visibility": "private", "owner": {"login": "made-up-owner"},
                   **{f"has_{f}": False for f in flip_check.FEATURES}},
            f"{BASE}/activity": [event("branch_creation"), event("branch_creation", "refs/heads/b"), event("push")],
            f"{BASE}/actions/runs": {"total_count": 0, "workflow_runs": []},
            f"{BASE}/commits": [{"sha": TIP}],
            f"{BASE}/branches": [{"name": "main", "commit": {"sha": TIP}}],
            f"{BASE}/tags": [],
            f"{BASE}/git/matching-refs/tags/": [],
        }

    def run_gh(self, cmd, **kw):
        self.calls.append(cmd)
        self.assertEqual(cmd[:4], ["gh", "api", "--method", "GET"])  # nothing here writes to GitHub
        path, _, query = cmd[4].partition("?")
        answer = self.hub.get(path, 404)
        if isinstance(answer, int):
            return subprocess.CompletedProcess(cmd, 1, "{}", f"gh: made-up message (HTTP {answer})\n")
        if isinstance(answer, list) and "--paginate" not in cmd:
            answer = answer[:100]
        return subprocess.CompletedProcess(cmd, 0, json.dumps(answer), "")

    def urlopen(self, request, timeout):
        self.asked.append(request)
        path = request.full_url.removeprefix("https://github.com/")
        status = self.site.get(path, 404)
        if isinstance(status, int) and status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "", email.message.Message(), None)
        answer = mock.MagicMock(status=200)
        answer.__enter__.return_value = answer
        answer.geturl.return_value = request.full_url if status == 200 else status
        return answer

    def run_(self, *argv, repo=REPO, run_gh=None):
        """(exit code, stdout after the line that names the repository, stderr)"""
        out, err = io.StringIO(), io.StringIO()
        real = subprocess.run
        stand_in = run_gh or self.run_gh

        def run(cmd, **kw):
            return stand_in(cmd, **kw) if cmd[0] == "gh" else real(cmd, **kw)
        with mock.patch.object(subprocess, "run", run), contextlib.redirect_stdout(out), \
                mock.patch.object(flip_check.urllib.request, "urlopen", self.urlopen), contextlib.redirect_stderr(err):
            try:
                code = flip_check.main([*map(str, argv), *(["--repo", repo] if repo else [])])
            except SystemExit as e:  # argparse
                code = e.code
        return code, out.getvalue().removeprefix(FIRST), err.getvalue()

    def served(self, *more, text=None):
        if text is not None:
            self.ids.write_text(text, encoding="utf-8")
        return self.run_("served", "--ids", self.ids, *more)

    # ---- activity, runs, features ----

    def test_activity_of_refs_pushed_once(self):
        self.assertEqual(self.run_("activity"), (0, "activity: 2 branches created once, 0 rewritten, 0 deleted\n", ""))

    def test_activity_counts_rewritten_and_deleted_refs(self):
        self.hub[f"{BASE}/activity"].append(event("force_push"))
        self.assertEqual(self.run_("activity")[:2], (1, "activity: 2 branches created once, 1 rewritten, 0 deleted\n"))
        self.hub[f"{BASE}/activity"][-1:] = [event("branch_deletion", "refs/heads/b"),
                                             event("branch_creation", "refs/heads/b")]
        self.assertEqual(self.run_("activity")[:2], (1, "activity: 1 branches created once, 0 rewritten, 1 deleted\n"))

    def test_activity_of_more_than_one_page(self):
        self.hub[f"{BASE}/activity"] = [event("push")] * 150 + [event("force_push"), event("branch_creation")]
        self.assertEqual(self.run_("activity")[:2], (1, "activity: 1 branches created once, 1 rewritten, 0 deleted\n"))

    def test_no_activity_is_not_clean(self):
        self.hub[f"{BASE}/activity"] = []
        code, out, err = self.run_("activity")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("never pushed", err)

    def test_an_unknown_kind_of_activity_is_not_clean(self):
        self.hub[f"{BASE}/activity"].append(event("made_up_kind"))
        self.assertEqual(self.run_("activity")[:2], (5, ""))

    def test_tags_are_counted_because_the_log_leaves_them_out(self):
        self.assertEqual(self.run_("tags"), (0, "tags: 0\n", ""))
        self.hub[f"{BASE}/git/matching-refs/tags/"] = [{"ref": f"refs/tags/v{n}"} for n in range(120)]
        self.assertEqual(self.run_("tags"), (1, "tags: 120\n", ""))
        self.assertEqual(self.run_("all", "--ids", self.ids)[0], 1)

    def test_runs(self):
        self.assertEqual(self.run_("runs"), (0, "runs: 0\n", ""))
        self.hub[f"{BASE}/actions/runs"]["total_count"] = 4
        self.assertEqual(self.run_("runs"), (1, "runs: 4\n", ""))

    def test_features(self):
        self.assertEqual(self.run_("features"), (0, "features: 0 of 5 on\n", ""))
        self.hub[BASE].update(has_issues=True, has_pages=True)
        self.assertEqual(self.run_("features"), (1, "features: 2 of 5 on\n", ""))

    def test_a_feature_github_does_not_name_is_never_off(self):
        del self.hub[BASE]["has_discussions"]
        self.hub[BASE]["has_pages"] = None
        code, out, err = self.run_("features")
        self.assertEqual((code, out), (5, ""))
        self.assertIn("discussions, pages", err)

    # ---- the ids file ----

    def test_ids_file_missing_empty_or_malformed(self):
        self.assertEqual(self.run_("served", "--ids", self.tmp / "none")[:2], (2, ""))
        for text in ("", "# only a comment\n\n", f"{OLD}\nabc123\n", f"{OLD}0\n", "not-an-id\n", f"{OLD} {GONE}\n"):
            with self.subTest(text=text):
                self.assertEqual(self.served(text=text)[:2], (2, ""))
        self.assertEqual({c[4] for c in self.calls}, {BASE})

    def test_the_same_id_twice_counts_once(self):
        self.hub[f"{BASE}/commits/{OLD}"] = {"sha": OLD}
        self.hub[f"{BASE}/compare/{OLD}...{TIP}"] = 404
        text = f"{OLD}\n{OLD.upper()}  # again\n{OLD[:7]}\n{GONE}\n"
        self.assertEqual(self.served(text=text), (1, "replaced commits served: 1 of 2\n", ""))

    # ---- served ----

    def test_an_id_that_is_not_there_is_not_served(self):
        for status in (404, 422):
            self.hub[f"{BASE}/commits/{OLD}"] = status
            self.assertEqual(self.served(), (0, "replaced commits served: 0 of 2\n", ""))

    def test_a_failure_is_never_zero_served(self):
        for status in (401, 403, 409, 429, 500, 502, 503):
            with self.subTest(status=status):
                self.hub[f"{BASE}/commits/{GONE}"] = status
                self.assertEqual(self.served()[:2], (5, ""))

    def test_a_repository_that_cannot_be_read_is_never_zero_served(self):
        for status in (404, 409):
            self.hub[f"{BASE}/commits"] = status
            self.assertEqual(self.served()[:2], (5, ""))

    def test_an_id_a_branch_or_tag_still_holds_is_refused(self):
        self.hub[f"{BASE}/commits/{OLD}"] = {"sha": OLD}
        self.hub[f"{BASE}/tags"] = [{"name": "v1", "commit": {"sha": OLD2}}]
        for status, head in (("ahead", TIP), ("identical", TIP), ("ahead", OLD2)):
            with self.subTest(status=status, head=head):
                other = OLD2 if head == TIP else TIP
                self.hub[f"{BASE}/compare/{OLD}...{head}"] = {"status": status}
                self.hub[f"{BASE}/compare/{OLD}...{other}"] = 404
                code, out, err = self.served()
                self.assertEqual((code, out), (2, "replaced commits served: 0 of 1\n"))
                self.assertIn(OLD[:12], err)

    def test_a_wrong_id_does_not_hide_the_count_of_the_others(self):
        for i, status in ((OLD, "ahead"), (OLD2, "diverged")):
            self.hub[f"{BASE}/commits/{i}"] = {"sha": i}
            self.hub[f"{BASE}/compare/{i}...{TIP}"] = {"status": status}
        code, out, err = self.served(text=f"{OLD}\n{OLD2}\n{GONE}\n")
        self.assertEqual((code, out), (2, "replaced commits served: 1 of 2\n"))
        self.assertIn(OLD[:12], err)
        self.assertNotIn(OLD2[:12], err)

    def test_a_replaced_commit_beside_or_on_top_of_a_branch_is_served(self):
        self.hub[f"{BASE}/commits/{OLD}"] = {"sha": OLD}
        for status in ("diverged", "behind"):
            self.hub[f"{BASE}/compare/{OLD}...{TIP}"] = {"status": status}
            self.assertEqual(self.served(), (1, "replaced commits served: 1 of 2\n", ""))

    # ---- served --anonymous ----

    def test_anonymous_on_a_private_repository_tests_nothing(self):
        self.assertEqual(self.served("--anonymous"), (2, "", "not public: nothing was tested\n"))

    def test_anonymous(self):
        self.site[REPO] = 200
        with mock.patch.dict(os.environ, GH_TOKEN=TOKEN):
            self.assertEqual(self.served("--anonymous"),
                             (0, "replaced commits served to an anonymous reader: 0 of 2\n", ""))
        self.assertEqual([c[4] for c in self.calls], [BASE])
        self.assertEqual({tuple(r.headers) for r in self.asked}, {("User-agent",)})
        self.site[f"{REPO}/commit/{OLD}"] = 200
        self.hub[f"{BASE}/compare/{OLD}...{TIP}"] = 404
        self.assertEqual(self.served("--anonymous"),
                         (1, "replaced commits served to an anonymous reader: 1 of 2\n", ""))

    def test_anonymous_failure_is_never_zero_served(self):
        self.site[REPO] = 200
        for answer in (429, 500, f"{flip_check.SITE}/login"):
            with self.subTest(answer=answer):
                self.site[f"{REPO}/commit/{GONE}"] = answer
                self.assertEqual(self.served("--anonymous")[:2], (5, ""))

    # ---- gh, the token, the repository ----

    def test_gh_missing_signed_out_or_failing(self):
        def missing(cmd, **kw):
            raise FileNotFoundError

        def signed_out(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 4, "", "To get started with GitHub CLI, please run: gh auth login")

        def not_json(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0, "<html>", "")
        for stand_in in (missing, signed_out, not_json):
            for command in (["activity"], ["runs"], ["features"], ["owner"], ["served", "--ids", self.ids],
                            ["all", "--ids", self.ids]):
                with self.subTest(stand_in=stand_in.__name__, command=command[0]):
                    self.assertEqual(self.run_(*command, run_gh=stand_in)[:2], (5, ""))

    def test_the_callers_token_reaches_gh_and_is_never_printed(self):
        seen = []

        def failing(cmd, env, **kw):
            seen.append(env.get("GH_TOKEN"))
            self.assertNotIn(TOKEN, " ".join(cmd))
            return subprocess.CompletedProcess(cmd, 1, "", f"gh: refused {TOKEN} (HTTP 401)")
        with mock.patch.dict(os.environ, GH_TOKEN=TOKEN):
            code, out, err = self.run_("all", "--ids", self.ids, run_gh=failing)
        self.assertEqual((code, out), (5, ""))
        self.assertEqual(set(seen), {TOKEN})
        self.assertIn("(token)", err)
        self.assertNotIn(TOKEN, err)

    def test_repo_names_the_repository_and_the_checkouts_own_is_the_default(self):
        self.hub["repos/{owner}/{repo}"] = self.hub[BASE]
        self.assertEqual(self.run_("runs", repo=None), (0, "runs: 0\n", ""))
        self.assertEqual(self.run_("runs", repo=REPO.upper())[0], 5)  # the stand-in knows no other case
        self.assertEqual([c[4] for c in self.calls],
                         ["repos/{owner}/{repo}", f"{BASE}/actions/runs?per_page=1", f"repos/{REPO.upper()}"])
        self.assertEqual(self.run_("runs", repo="no-slash")[:2], (2, ""))

    def test_the_repository_is_named_first(self):
        out = io.StringIO()
        with mock.patch.object(flip_check, "gh", lambda *a: json.dumps(self.hub[BASE])), \
                contextlib.redirect_stdout(out):
            flip_check.identify(REPO.title())  # another case is the same repository
        self.assertEqual(out.getvalue(), FIRST)

    def test_the_old_name_of_a_renamed_repository_is_refused(self):
        self.hub["repos/made-up-owner/old-name"] = self.hub[BASE]
        for command in (["activity"], ["tags"], ["runs"], ["features"], ["owner"], ["served", "--ids", self.ids],
                        ["served", "--ids", self.ids, "--anonymous"], ["all", "--ids", self.ids]):
            with self.subTest(command=command):
                self.calls.clear()
                code, out, err = self.run_(*command, repo="made-up-owner/old-name")
                self.assertEqual((code, out, len(self.calls)), (2, "", 1))
                self.assertIn("another repository", err)

    # ---- all ----

    def test_all_clean(self):
        self.assertEqual(self.run_("all", "--ids", self.ids), (0, (
            "activity: 2 branches created once, 0 rewritten, 0 deleted\ntags: 0\nruns: 0\n"
            "replaced commits served: 0 of 2\nfeatures: 0 of 5 on\n"), ""))

    def test_all_prints_every_line_when_one_fails(self):
        self.hub[f"{BASE}/actions/runs"]["total_count"] = 1
        code, out, _ = self.run_("all", "--ids", self.ids)
        self.assertEqual((code, len(out.splitlines())), (1, 5))
        self.hub[f"{BASE}/activity"] = 500
        code, out, _ = self.run_("all", "--ids", self.ids)
        self.assertEqual((code, len(out.splitlines())), (5, 4))

    # ---- owner ----

    def owner_hub(self):
        user = "users/made-up-owner"
        self.hub[user] = {"login": "made-up-owner", "name": "Made Up", "bio": None}
        self.hub[f"{user}/repos"] = [{"full_name": n, "private": p} for n, p in (
            (REPO, False), ("made-up-owner/one", False), ("made-up-owner/empty", False), ("made-up-owner/own", True))]
        self.hub["repos/made-up-owner/empty/branches"] = []
        self.hub["repos/made-up-owner/one/branches"] = [{"name": n, "commit": {"sha": s}} for n, s in (
            ("main", TIP), ("same", TIP), ("side", OLD))]
        self.log = {TIP: [commit("1+made-up-owner@users.noreply.github.com"), commit("noreply@example.com")] * 60,
                    OLD: []}

    def owner(self):
        def run_gh(cmd, **kw):
            path, _, query = cmd[4].partition("?")
            if path == "repos/made-up-owner/one/commits":
                head = query.split("&")[0].removeprefix("sha=")
                self.hub[path] = self.log[head]
            return self.run_gh(cmd, **kw)
        return self.run_("owner", run_gh=run_gh)

    def test_owner_reads_every_commit_of_every_branch_and_prints_counts_only(self):
        listed = self.tmp / "list"
        listed.write_text("listedword\n", encoding="utf-8")
        os.environ["GAMELAB_PERSONAL_LIST"] = str(listed)  # tests/conftest.py puts it back
        self.owner_hub()
        code, out, err = self.owner()
        self.assertRegex(out, r"^owner: 0 mail addresses in 2 other public repositories, profile 0 of \d+ patterns\n$")
        self.assertEqual((code, err), (0, ""))
        self.log[TIP].append(commit("someone@example.com", "Someone@example.com"))  # after the first 100
        self.log[OLD].append(commit("other@example.com"))  # on a side branch only
        self.hub["users/made-up-owner"]["bio"] = "a listedword here"
        code, out, err = self.owner()
        self.assertRegex(out, r"^owner: 2 mail addresses in 2 other public repositories, profile 1 of \d+ patterns\n$")
        self.assertEqual((code, err), (1, ""))

    def test_owner_without_a_local_list_is_not_tested(self):
        self.owner_hub()
        os.environ["GAMELAB_PERSONAL_LIST"] = str(self.tmp / "none")
        code, out, err = self.owner()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no local list", err)


if __name__ == "__main__":
    unittest.main()
