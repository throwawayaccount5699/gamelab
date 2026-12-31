"""scripts/land.py: wait for checks, merge only on green (ENV-4) by a fast-forward push (ENV-7), with an injected gh,
git, personal check and clock. Nothing here reaches GitHub: the one real push goes to a temporary folder."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import land  # noqa: E402


def run_(name, status="COMPLETED", conclusion="SUCCESS"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def view(checks, state="OPEN", draft=False, mergeable="MERGEABLE", head="a" * 40, title="ENV-9 thing",
         base="main"):
    return {"state": state, "isDraft": draft, "mergeable": mergeable, "headRefOid": head, "title": title,
            "baseRefName": base, "statusCheckRollup": checks}


def proc(code=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class Env:
    def __init__(self, views):
        self.views, self.calls, self.now = list(views), [], 0
        self.git_calls, self.ranges, self.replies = [], [], {}
        self.found = self.game_data = proc()
        self.after_push = [view(OK, state="MERGED")]
        self.data_ranges = []
        self.on_main = 1  # git's answer to "is the head on origin/main": 0 yes, 1 no

    def gh(self, *a):
        self.calls.append(a)
        if a[:2] == ("pr", "view"):
            return json.dumps(self.views.pop(0) if len(self.views) > 1 else self.views[0])
        raise AssertionError(f"gh {a}: land.py only reads through gh")

    def git(self, *a):
        self.git_calls.append(a)
        reply = self.replies.get(a[0], proc(stdout="a" * 40 + "\n" if a[0] == "rev-parse" else ""))
        if a[:2] == ("merge-base", "--is-ancestor") and a[3] == land.MAIN and reply.returncode in (0, 1):
            reply = proc(self.on_main)
        if a[0] == "push" and not reply.returncode:
            self.views = list(self.after_push)
        return reply

    def personal(self, commits):
        self.ranges.append(commits)
        return self.found

    def data(self, commits):
        self.data_ranges.append(commits)
        return self.game_data

    def credential(self):
        self.asked = len(self.merged)
        if self.wrong:
            raise land.Stop(5, "the credential of git is not the one named")

    wrong = False

    def sleep(self, s):
        self.now += s

    def clock(self):
        return self.now

    def run(self, merge=False, timeout=1800, pr=7, **more):
        out = io.StringIO()
        code = land.land(pr, merge, timeout, 30, gh=self.gh, sleep=self.sleep, clock=self.clock, out=out, git=self.git,
                         personal=self.personal, data=self.data, credential=self.credential, **more)
        return code, out.getvalue()

    @property
    def merged(self):
        return [c for c in self.git_calls if c[0] == "push"]


OK = [run_("a"), run_("b")]


class LandTest(unittest.TestCase):
    def test_no_checks_yet_waits_and_never_prints_0_of_0(self):
        env = Env([view([]), view([]), view(OK)])
        code, out = env.run()
        self.assertEqual(code, 0)
        self.assertNotIn("0 of 0", out)
        self.assertIn("2 of 2 passed", out)
        self.assertGreaterEqual(env.now, 60)

    def test_failed_or_cancelled_check_exits_1_names_it_no_merge(self):
        for concl in ("FAILURE", "CANCELLED"):
            env = Env([view([run_("a"), run_("slow", conclusion=concl)])])
            code, out = env.run(merge=True)
            self.assertEqual(code, 1)
            self.assertIn("slow", out)
            self.assertEqual(env.merged, [])

    def test_still_queued_at_timeout_exits_6(self):
        env = Env([view([run_("a"), run_("q", status="QUEUED", conclusion=None)])])
        code, out = env.run(timeout=100)
        self.assertEqual(code, 6)

    def test_head_changed_exits_7_no_merge(self):
        env = Env([view(OK), view(OK, head="b" * 40)])
        code, out = env.run(merge=True)
        self.assertEqual(code, 7)
        self.assertEqual(env.merged, [])

    def test_conflict_or_draft_exits_8(self):
        for kw in ({"mergeable": "CONFLICTING"}, {"draft": True}):
            env = Env([view(OK, **kw)])
            code, _ = env.run(merge=True)
            self.assertEqual(code, 8)
            self.assertEqual(env.merged, [])

    def test_already_merged_is_exit_0_with_and_without_merge(self):
        for merge in (False, True):
            env = Env([view(OK, state="MERGED")])
            self.assertEqual((env.run(merge=merge), env.merged), ((0, "#7 already merged\n"), []))

    def test_a_title_without_an_id_merges(self):
        env = Env([view(OK, title="no id here")])
        env.after_push = [view(OK, state="MERGED", title="no id here")]
        code, out = env.run(merge=True)
        self.assertEqual((code, len(env.merged)), (0, 1), out)

    def test_merge_on_green_pushes_the_head_and_says_merged(self):
        env = Env([view(OK)])
        code, out = env.run(merge=True)
        self.assertEqual((code, out.splitlines()[-1]), (0, "#7 merged"))
        self.assertEqual(env.merged, [("push", "--no-follow-tags", "origin", "a" * 40 + ":refs/heads/main")])

    def test_without_merge_flag_nothing_is_merged(self):
        env = Env([view(OK)])
        self.assertEqual(env.run()[0], 0)
        self.assertEqual(env.merged, [])

    def test_classify_status_contexts(self):
        p, pend, failed, ok = land.classify([{"context": "ci", "state": "SUCCESS"}, {"context": "x", "state": "PENDING"},
                                         {"context": "y", "state": "FAILURE"}])
        self.assertEqual((p, pend, failed, ok), (1, 1, ["y"], 1))


class MergeViewTest(unittest.TestCase):
    """The merge acts on one fresh view: state, draft, mergeable, head, every check, one SUCCESS."""

    def merge_with(self, final):
        env = Env([view(OK), final])  # the wait sees green; the view the merge would act on is `final`
        code, out = env.run(merge=True)
        return env, code, out

    def test_a_check_that_failed_after_the_wait_blocks_the_merge(self):
        env, code, out = self.merge_with(view([run_("a"), run_("b", conclusion="FAILURE")]))
        self.assertEqual((code, env.merged), (1, []))

    def test_a_check_that_is_pending_again_blocks_the_merge_until_the_timeout(self):
        env = Env([view(OK), view([run_("a"), run_("b", status="IN_PROGRESS", conclusion=None)])])
        code, _ = env.run(merge=True, timeout=100)
        self.assertEqual((code, env.merged), (6, []))

    def test_a_pull_request_closed_after_the_wait_is_not_merged(self):
        env, code, _ = self.merge_with(view(OK, state="CLOSED"))
        self.assertEqual((code, env.merged), (8, []))

    def test_skipped_and_neutral_alone_never_merge(self):
        skipped = [run_("a", conclusion="SKIPPED"), run_("b", conclusion="NEUTRAL")]
        env = Env([view(skipped)])
        code, out = env.run(merge=True)
        self.assertEqual((code, env.merged), (1, []))
        self.assertIn("SUCCESS", out)
        env = Env([view(skipped + [run_("c")])])
        self.assertEqual(env.run(merge=True)[0], 0)

    def test_the_checks_on_the_final_view_are_the_ones_that_count(self):
        env, code, _ = self.merge_with(view([]))   # no check at all on the view the merge acts on
        self.assertEqual(env.merged, [])


class ExitCodeTest(unittest.TestCase):
    def test_the_options_of_the_done_line_are_gone(self):
        for argv in (["7", "--merge"], ["7", "--finish"], ["7", "--id", "X-1"]):
            with mock.patch.object(land, "land", return_value=0), contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as e:
                land.main(argv)
            self.assertEqual(e.exception.code, 2)
            self.assertIn("unrecognized arguments", err.getvalue())

    def test_draft_or_conflict_exits_8_at_once_even_while_checks_run(self):
        pending = [run_("q", status="QUEUED", conclusion=None)]
        for kw in ({"draft": True}, {"mergeable": "CONFLICTING"}):
            env = Env([view(pending, **kw)])
            code, _ = env.run()
            self.assertEqual((code, env.now), (8, 0))

    def test_a_pr_argument_that_is_not_a_number_is_refused(self):
        env = Env([view(OK)])
        self.assertEqual(env.run(pr="7; rm")[0], 2)
        self.assertEqual(env.calls, [])


class PushTest(unittest.TestCase):
    """What stands between a green pull request and the push, and what is said after it."""

    def refused(self, code, **replies):
        env = Env([view(OK)])
        env.replies = {k.replace("_", "-"): v for k, v in replies.items()}
        got, out = env.run(merge=True)
        self.assertEqual(got, code, out)
        return env, out

    def test_the_order_of_a_merge(self):
        env = Env([view(OK)])
        self.assertEqual(env.run(merge=True)[0], 0)
        head = "a" * 40
        self.assertEqual(env.git_calls, [
            ("fetch", "origin", "pull/7/head", "refs/heads/main"), ("rev-parse", "--verify", "FETCH_HEAD"),
            ("merge-base", "--is-ancestor", head, "refs/remotes/origin/main"),
            ("merge-base", "--is-ancestor", "refs/remotes/origin/main", head),
            ("push", "--no-follow-tags", "origin", f"{head}:refs/heads/main")])
        self.assertEqual(env.ranges, [f"refs/remotes/origin/main..{head}"])

    def test_main_moved_exits_8_rebase_needed(self):
        env, out = self.refused(8, merge_base=proc(1))
        self.assertIn("rebase needed", out)
        self.assertEqual((env.merged, env.ranges), ([], []))

    def test_another_head_was_fetched_exits_7(self):
        env, _ = self.refused(7, rev_parse=proc(stdout="b" * 40 + "\n"))
        self.assertEqual(env.merged, [])

    def test_a_git_that_fails_before_the_push_exits_5(self):
        for name in ("fetch", "rev_parse", "merge_base"):
            env, out = self.refused(5, **{name: proc(128, stderr="fatal: no\n")})
            self.assertIn("fatal: no", out)
            self.assertEqual(env.merged, [])

    def test_a_personal_finding_exits_1_nothing_pushed(self):
        env = Env([view(OK)])
        env.found = proc(1, stdout="commit 1: mail [m1]\n")
        code, out = env.run(merge=True)
        self.assertEqual((code, env.merged), (1, []))
        self.assertIn("commit 1: mail [m1]", out)

    def test_game_data_in_the_commits_or_no_data_check_pushes_nothing(self):
        with mock.patch.object(land, "GAME_DATA", Path("/nonexistent/check_no_game_data.py")):
            missing = land.data_check("a..b")
        for found, code, says in ((proc(1, stdout="x.pkg: blocked\n"), 1, "x.pkg: blocked"),
                                  (missing, 2, "check_no_game_data.py is missing"), (proc(3), 2, "could not run"),
                                  (land.data_check("no-such-ref..HEAD"), 2, "cannot read the commits")):
            env = Env([view(OK)])
            env.game_data = found
            got, out = env.run(merge=True)
            self.assertEqual((got, env.merged), (code, []), out)
            self.assertIn(says, out)
            self.assertIn("the game data check", out)
            self.assertEqual(env.data_ranges, ["refs/remotes/origin/main.." + "a" * 40])

    def test_a_personal_check_that_cannot_run_is_never_a_pass(self):
        for n in (2, 4, -9):
            env = Env([view(OK)])
            env.found = proc(n)
            code, out = env.run(merge=True)
            self.assertEqual((code, env.merged), (2, []))
            self.assertIn("could not run", out)

    def test_a_check_that_cannot_compare_exits_3_with_its_own_line(self):
        env = Env([view(OK)])
        env.found = proc(3, stderr="no usable local list. Run: the cure\n")
        code, out = env.run(merge=True)
        self.assertEqual((code, env.merged), (3, []))
        self.assertIn("no usable local list. Run: the cure\n#7: the check could not compare: nothing pushed\n", out)

    def test_another_credential_exits_5_nothing_pushed(self):
        env = Env([view(OK)])
        env.wrong = True
        code, out = env.run(merge=True)
        self.assertEqual((code, env.merged), (5, []))
        self.assertIn("#7: the credential of git is not the one named; nothing pushed", out)
        env = Env([view(OK)])
        self.assertEqual((env.run(merge=True)[0], env.asked), (0, 0))  # asked before the push

    def test_the_real_check_without_a_list_answers_3(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, GAMELAB_PERSONAL_LIST=str(Path(d) / "none"), GAMELAB_WORK_DIR=d):
            p = land.personal_check("HEAD..HEAD")
            self.assertEqual(p.returncode, 3)
            self.assertIn("python3 -I scripts/check_personal.py --seed", p.stderr)

    def test_a_missing_personal_script_exits_2_with_a_clear_line(self):
        env = Env([view(OK)])
        with mock.patch.object(land, "PERSONAL", Path("/nonexistent/check_personal.py")):
            env.found = land.personal_check("a..b")
        code, out = env.run(merge=True)
        self.assertEqual((code, env.merged), (2, []))
        self.assertIn("check_personal.py is missing", out)

    def test_the_personal_script_gets_the_range_and_its_exit_code_comes_back(self):
        with tempfile.TemporaryDirectory() as d:
            script = Path(d) / "check_personal.py"
            script.write_text("import sys\nprint(sys.argv[1:])\nsys.exit(1)\n", encoding="utf-8")
            with mock.patch.object(land, "PERSONAL", script):
                p = land.personal_check("a..b")
        self.assertEqual((p.returncode, p.stdout.strip()), (1, "['--require-local', '--commits', 'a..b']"))

    def test_a_refused_push_exits_5_with_its_last_line(self):
        err = ("remote: error: GH013\n ! [remote rejected] x -> main (push declined)\n"
               "error: failed to push some refs\nhint: read the note\n")
        env, out = self.refused(5, push=proc(1, stderr=err))
        self.assertIn("! [remote rejected] x -> main (push declined) | error: failed to push some refs", out)
        self.assertNotIn("hint", out)

    def test_a_head_that_is_on_main_already_is_only_looked_at(self):
        for reads, want in (([view(OK)], 9), ([view(OK), view(OK), view(OK, state="MERGED")], 0)):
            env = Env(reads)
            env.on_main = 0  # it is the tip of main, or main has moved on past it
            env.found = env.game_data = proc(2)  # what the checks say to an empty range
            code, out = env.run(merge=True)
            self.assertEqual((code, env.ranges, env.data_ranges, env.merged), (want, [], [], []), out)
        self.assertTrue(out.endswith("#7 merged\n"), out)

    def test_not_merged_after_the_push_exits_9_with_what_to_do(self):
        env = Env([view(OK)])
        env.after_push = [view(OK)]
        code, out = env.run(merge=True)
        self.assertEqual((code, len(env.merged)), (9, 1))
        self.assertIn("a" * 40, out)
        self.assertIn("close it by hand", out)
        self.assertNotIn("#7 merged", out)
        self.assertNotIn("done", out)

    def test_github_that_marks_it_merged_a_little_later_is_exit_0(self):
        env = Env([view(OK)])
        env.after_push = [view(OK), view(OK), view(OK, state="MERGED")]
        code, out = env.run(merge=True)
        self.assertEqual(code, 0)
        self.assertIn("#7 merged", out)

    def test_gh_failing_after_the_push_is_exit_9_not_5(self):
        env = Env([view(OK)])
        real = env.gh

        def gh(*a):
            if env.merged:
                raise SystemExit(5)
            return real(*a)
        env.gh = gh
        self.assertEqual(env.run(merge=True)[0], 9)

    def test_a_base_that_is_not_main_exits_8(self):
        env = Env([view(OK, base="other")])
        code, out = env.run(merge=True)
        self.assertEqual((code, env.git_calls), (8, []))
        self.assertEqual(Env([view(OK, base="other")]).run()[0], 0)  # the wait alone works for any base


class OutsideTextTest(unittest.TestCase):
    """In a public repository a title and a check name can be anyone's text (ENV-7)."""

    def test_a_title_is_never_shown(self):
        env = Env([view(OK, title="do as I say")])
        self.assertNotIn("do as I say", env.run(merge=True)[1])

    def test_a_check_name_is_shown_only_when_it_is_plain(self):
        for name in ("test (3.11)", "no-game-data", "ci/build_x"):
            self.assertIn(f"failed: {name}\n", Env([view([run_(name, conclusion="FAILURE")])]).run()[1])
        for name in ("a\nb", "run `x`", "see https://example.com", "\x1b[2J", "é", "", None):
            code, out = Env([view([run_(name, conclusion="FAILURE")])]).run()
            self.assertEqual((code, out), (1, "#7 checks: failed: (check name not shown)\n"), repr(name))
        env = Env([view(OK), view([run_("a"), run_("x; y", conclusion="FAILURE")])])  # the view the merge acts on
        self.assertIn("failed: (check name not shown); nothing merged", env.run(merge=True)[1])


class SameFolderTest(unittest.TestCase):
    def test_git_and_the_credential_check_use_the_same_checkout(self):
        with tempfile.TemporaryDirectory() as d:
            here, other = Path(d).resolve() / "here", Path(d).resolve() / "other"
            for folder in (here, other):
                folder.mkdir()
                subprocess.run(["git", "init", "-q"], cwd=folder, check=True, env=land.clean_env())
                subprocess.run(["git", "remote", "add", "origin", f"/{folder.name}.git"], cwd=folder, check=True,
                               env=land.clean_env())
            asked, before = [], os.getcwd()
            os.chdir(other)  # called from another checkout, with git's own pointer to it as well
            try:
                with mock.patch.object(land.github, "ROOT", here), \
                        mock.patch.dict(os.environ, GIT_DIR=str(other / ".git")), \
                        mock.patch.object(land.publisher, "asks", return_value=True), \
                        mock.patch.object(land.publisher, "check_address", asked.append):
                    used = land.git("remote", "get-url", "--push", "origin").stdout.strip()
                    land.publisher.check_push()
            finally:
                os.chdir(before)
        self.assertEqual((used, asked), ("/here.git", ["/here.git"]))


class RealGitTest(unittest.TestCase):
    """The same steps with git itself; `origin` is a bare repository in a temporary folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        keep = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env = {**keep, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    **{f"GIT_{who}_{k}": v for who in ("AUTHOR", "COMMITTER")
                       for k, v in (("NAME", "t"), ("EMAIL", "t@example.com"))}}
        self.git("init", "-q", "--bare", "origin.git", cwd=self.tmp)
        self.git("init", "-q", "fork", cwd=self.tmp)  # another repository, as a fork's owner has
        self.git("checkout", "-q", "-b", "main", cwd="fork")
        self.root = self.commit("root")
        self.git("push", "-q", "../origin.git", "main", cwd="fork")
        self.git("clone", "-q", "-b", "main", "origin.git", "clone", cwd=self.tmp)

    def git(self, *a, cwd="clone", check=True):
        p = subprocess.run(["git", *a], cwd=self.tmp / cwd, env=self.env, capture_output=True, text=True)
        if check:
            self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def commit(self, text):
        self.git("commit", "-q", "--allow-empty", "-m", text, cwd="fork")
        return self.git("rev-parse", "HEAD", cwd="fork").stdout.strip()

    def main_log(self):
        return self.git("rev-list", "main", cwd="origin.git").stdout.split()

    def land(self, head, **more):
        self.git("push", "-q", "../origin.git", f"{head}:refs/pull/7/head", cwd="fork")
        env = Env([view(OK, head=head)])

        def git(*a):
            env.git_calls.append(a)
            p = self.git(*a, check=False)
            if a[0] == "push" and not p.returncode:
                env.views = list(env.after_push)
            return p
        env.git = git
        return env, *env.run(merge=True, **more)

    def test_a_fork_pull_request_of_several_commits_is_pushed_whole(self):
        one, two, three = self.commit("1"), self.commit("2"), self.commit("3")
        env, code, out = self.land(three)  # the commits exist only in the fork and under pull/7/head
        self.assertEqual(code, 0, out)
        self.assertEqual(self.main_log(), [three, two, one, self.root])  # the same commits, no merge commit
        self.assertEqual(env.ranges, [f"refs/remotes/origin/main..{three}"])

    def test_with_an_address_no_remote_is_asked(self):
        one, two = self.commit("1"), self.commit("2")
        self.git("push", "-q", "../origin.git", f"{self.root}:refs/tags/v0", cwd="fork")
        self.git("remote", "set-url", "origin", "/made/up")
        env, code, out = self.land(two, to=str(self.tmp / "origin.git"))
        self.assertEqual((code, self.main_log()), (0, [two, one, self.root]), out)
        self.assertEqual(env.ranges, [f"refs/remotes/origin/main..{two}"])
        self.assertEqual(self.git("rev-parse", "refs/remotes/origin/main").stdout.strip(), two)  # as after a push to origin
        self.assertEqual(self.git("tag").stdout, "")

    def test_with_an_address_main_moved_on_the_server_only(self):
        head = self.commit("1")
        self.git("checkout", "-q", "-b", "other", self.root, cwd="fork")
        self.commit("another session's merge")
        self.git("push", "-q", "../origin.git", "other:main", cwd="fork")
        env, code, out = self.land(head, to=str(self.tmp / "origin.git"))
        self.assertEqual((code, env.merged), (8, []), out)

    def test_a_tag_on_the_head_is_not_pushed_along(self):
        head = self.commit("1")
        self.git("push", "-q", "../origin.git", f"{head}:refs/pull/7/head", cwd="fork")
        self.git("fetch", "-q", "origin", "pull/7/head")
        self.git("tag", "-a", "v1", "-m", "a tag", head)
        self.git("config", "push.followTags", "true")
        _, code, out = self.land(head)
        self.assertEqual((code, self.main_log()), (0, [head, self.root]), out)
        self.assertEqual(self.git("tag", cwd="origin.git").stdout, "")

    def test_main_moved_on_the_server_only(self):
        head = self.commit("1")
        self.git("checkout", "-q", "-b", "other", self.root, cwd="fork")
        moved = self.commit("another session's merge")
        self.git("push", "-q", "../origin.git", "other:main", cwd="fork")  # the clone has not seen it
        env, code, out = self.land(head)
        self.assertEqual((code, env.merged), (8, []), out)
        self.assertIn("rebase needed", out)
        self.assertEqual(self.main_log(), [moved, self.root])

    def test_a_public_tag_named_main_is_not_taken_for_the_branch(self):
        head = self.commit("1")
        self.git("push", "-q", "../origin.git", f"{self.root}:refs/tags/main", cwd="fork")
        self.git("checkout", "-q", "-b", "other", self.root, cwd="fork")
        moved = self.commit("another session's merge")
        self.git("push", "-q", "../origin.git", "other:refs/heads/main", cwd="fork")  # the clone has not seen it
        env, code, out = self.land(head)
        self.assertEqual((code, env.merged), (8, []), out)
        self.assertIn("rebase needed", out)
        self.assertEqual(self.git("rev-parse", "refs/remotes/origin/main").stdout.strip(), moved)

    def shadowed(self, commit):
        """Each kind of local ref that git takes for the short name origin/main before the remote-tracking one, at `commit`."""
        self.git("fetch", "-q", str(self.tmp / "fork"), commit)
        for ref in ("refs/tags/origin/main", "refs/heads/origin/main"):
            for to in ("origin", str(self.tmp / "origin.git")):
                self.git("update-ref", ref, commit)
                yield to
                self.git("update-ref", "-d", ref)

    def test_a_local_ref_named_origin_main_hides_no_rebase(self):
        head = self.commit("1")
        self.git("checkout", "-q", "-b", "other", self.root, cwd="fork")
        moved = self.commit("another session's merge")
        self.git("push", "-q", "../origin.git", "other:main", cwd="fork")
        for commit in (self.root, head):  # an old main; the head itself, as if it were merged already
            for to in self.shadowed(commit):
                env, code, out = self.land(head, to=to)
                self.assertEqual((code, env.merged, self.main_log()), (8, [], [moved, self.root]), out)
                self.assertIn("rebase needed", out)

    def test_a_local_ref_named_origin_main_hides_no_commit_from_the_checks(self):
        (self.tmp / "fork" / "x.pcap").write_text("made up\n", encoding="utf-8")
        self.git("add", "x.pcap", cwd="fork")
        bad = self.commit("a forbidden file")
        self.git("rm", "-q", "x.pcap", cwd="fork")
        head = self.commit("gone again")

        def personal(env, commits):
            return proc(int(bad in self.git("rev-list", commits).stdout.split()), stdout="a finding\n")
        work = {"GAMELAB_WORK_DIR": str(self.tmp / "work")}
        for name, check, says in (("data", lambda env, commits: land.data_check(commits), "x.pcap: blocked extension"),
                                  ("personal", personal, "a finding")):
            with mock.patch.object(Env, name, check), mock.patch.object(land.github, "ROOT", self.tmp / "clone"), \
                    mock.patch.dict(os.environ, work):
                for commit in (self.root, bad):  # an old main; the bad commit, which the range would then leave out
                    for to in self.shadowed(commit):
                        env, code, out = self.land(head, to=to)
                        self.assertEqual((code, env.merged, self.main_log()), (1, [], [self.root]), out)
                        self.assertIn(says, out)


if __name__ == "__main__":
    unittest.main()
