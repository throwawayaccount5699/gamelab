"""scripts/issue_row.py: row edits on a hand-written table and the gh calls through a fake `gh` (ENV-4)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import issue_row as ir  # noqa: E402

BODY = (
    "Intro\n\n"
    "| ID | Item | Depends on | Claimed by | Status |\n"
    "|---|---|---|---|---|\n"
    "| ENV-1 | Tools | | me (agent) | done (#1) |\n"
    "| ENV-2 | Pipe \\| inside | ENV-1 | me (agent) | done (#2) |\n"
    "| SIM-1 | Sim | | other (agent) | claiming |\n"
    "| SIM-1 | Duplicate | | other (agent) | claiming |\n"
    "\nTail text\n"
)


def rest(item):
    """A REST list item: written by the owner unless it says otherwise."""
    return {"author_association": "OWNER", **item}


class Fake:
    """A fake gh for one issue: records writes and comments. What does not name its author's association is the
    owner's. A list is answered as `gh api --paginate --jq` prints it: one JSON object per line."""

    def __init__(self, body=BODY, comments=(), me="me", updated=("t1",), on_view=None, lossy=None,
                 issues=({"number": 1, "title": ir.ISSUE_TITLE},),
                 prs=({"title": "ENV-2 something"}, {"title": "ENV-7 merged"}), visibility="PUBLIC"):
        self.visibility = visibility
        self.body, self.comments, self.me = body, list(comments), me
        self.issues, self.prs = issues, prs
        self.updated = list(updated)
        self.edits, self.posted = [], []
        self.on_view = on_view      # called before each full view: lets another session change the issue
        self.lossy = lossy          # function(written) -> stored: a write that loses something

    def __call__(self, *a, input=None):
        if a[:2] == ("api", "--paginate"):
            items = self.issues if "/issues?" in a[2] else self.prs
            return "".join(json.dumps(rest(i), ensure_ascii=False) + "\n" for i in items)
        if a == ("repo", "view", "--json", "visibility"):
            if self.visibility is None:
                raise ir.GhFailed(5, "gh repo view failed")
            return json.dumps({"visibility": self.visibility})
        if a[0] == "api" and a[1].startswith("repos/{owner}/{repo}/issues/"):
            number = int(a[1].rsplit("/", 1)[1])
            return next(rest(i)["author_association"] for i in self.issues if i["number"] == number) + "\n"
        if a[:2] == ("issue", "view"):
            if a[-1] == "updatedAt":
                return json.dumps({"updatedAt": self.updated.pop(0) if len(self.updated) > 1 else self.updated[0]})
            if self.on_view and a[-1] != "body":
                self.on_view(self)
            comments = [{"authorAssociation": "OWNER", **c} for c in self.comments]
            data = {"body": self.body, "comments": comments, "updatedAt": "t1"}
            return json.dumps({k: data[k] for k in a[-1].split(",")})
        if a[:2] == ("issue", "edit"):
            written = open(a[a.index("--body-file") + 1], encoding="utf-8", newline="").read()
            self.edits.append(written)
            self.body = self.lossy(written) if self.lossy else written
            return ""
        if a[:2] == ("issue", "comment"):
            self.posted.append(a[a.index("--body") + 1] if "--body" in a else
                               Path(a[a.index("--body-file") + 1]).read_text(encoding="utf-8"))
            self.comments.append({"body": self.posted[-1], "author": {"login": self.me}})
            return ""
        raise AssertionError(a)


def call(fake, *argv, check=lambda text: None, code_gh=lambda *a: ""):
    """Runs a command with the fake gh; `check` stands in for the personal check, `code_gh` for gh in this repository,
    which has no pull request unless a test says so."""
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(ir, "gh", fake), mock.patch.object(ir, "personal_check", check), \
            mock.patch.object(ir, "code_gh", code_gh), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ir.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class PureTest(unittest.TestCase):
    def test_id_absent_exits_1(self):
        code, _, err = call(Fake(), "show", "ENV-9")
        self.assertEqual(code, 1)
        self.assertIn("no such row", err)

    def test_id_in_two_rows_exits_1(self):
        code, _, err = call(Fake(), "set", "SIM-1", "x")
        self.assertEqual(code, 1)
        self.assertIn("2 rows", err)

    def test_status_with_pipe_or_newline_exits_2(self):
        self.assertEqual(call(Fake(), "set", "ENV-1", "a|b")[0], 2)
        self.assertEqual(call(Fake(), "set", "ENV-1", "a\nb")[0], 2)

    def test_escaped_pipes_in_cells(self):
        new, row = ir.set_cell(BODY, "ENV-2", "in progress")
        self.assertIn("| ENV-2 | Pipe \\| inside | ENV-1 | me (agent) | in progress |", new)
        self.assertEqual(row, "| ENV-2 | Pipe \\| inside | ENV-1 | me (agent) | in progress |")

    def test_crlf_kept(self):
        body = BODY.replace("\n", "\r\n")
        new, _ = ir.set_cell(body, "ENV-1", "x")
        self.assertEqual(new.count("\r\n"), body.count("\r\n"))
        self.assertEqual(new.count("\n"), new.count("\r\n"))
        added, _ = ir.add_row(body, "ENV-3", "T", "me (agent)")
        self.assertEqual(added.count("\n"), added.count("\r\n"))

    def test_add_row_goes_after_its_prefix_and_next_id(self):
        new, row = ir.add_row(BODY, "ENV-3", "New", "me (agent)")
        lines = new.splitlines()
        self.assertEqual(lines[lines.index(row) - 1].split("|")[1].strip(), "ENV-2")
        self.assertEqual(row, "| ENV-3 | New | | me (agent) | claiming |")
        self.assertEqual(ir.next_id("ENV", BODY, ["ENV-7 merged"], ["claiming: ENV-9"]), "ENV-10")
        self.assertEqual(ir.next_id("NEW", BODY), "NEW-1")


class CommandTest(unittest.TestCase):
    def test_show_prints_one_line(self):
        code, out, _ = call(Fake(), "show", "ENV-1")
        self.assertEqual((code, out), (0, "| ENV-1 | Tools | | me (agent) | done (#1) |\n"))

    def test_next_reads_table_titles_and_comments(self):
        fake = Fake(comments=[{"body": "claiming: ENV-12", "author": {"login": "me"}}])
        self.assertEqual(call(fake, "next", "ENV")[1], "ENV-13\n")

    def test_claim_adds_a_row_and_posts_once(self):
        fake = Fake()
        self.assertEqual(call(fake, "claim", "ENV-3", "Title")[0], 0)
        self.assertEqual(len(fake.edits), 1)
        self.assertIn("| ENV-3 | Title | | agent | claiming |", fake.edits[0])
        self.assertEqual(fake.posted, ["claiming: ENV-3"])

    def test_claim_keeps_the_old_status_text_and_fills_an_empty_claimer(self):
        body = BODY.replace("| SIM-1 | Duplicate | | other (agent) | claiming |\n", "") \
                   .replace("| SIM-1 | Sim | | other (agent) | claiming |", "| SIM-1 | Sim | | | maintainer: wait for #9 |")
        fake = Fake(body=body)
        self.assertEqual(call(fake, "claim", "SIM-1")[0], 0)
        self.assertIn("| SIM-1 | Sim | | agent | claiming; maintainer: wait for #9 |", fake.edits[0])
        self.assertEqual(call(fake, "claim", "SIM-1", "--mine")[0], 0)  # a second claim changes nothing more
        self.assertIn("| SIM-1 | Sim | | agent | claiming; maintainer: wait for #9 |", fake.body)
        self.assertNotIn("claiming; claiming", fake.body)

    def test_done_keeps_the_old_text_and_is_idempotent(self):
        fake = Fake(body=BODY.replace("done (#1)", "done (#1): tools, MEASURED 3 runs"))
        call(fake, "done", "ENV-1", "5")
        self.assertIn("| ENV-1 | Tools | | me (agent) | done (public PR 5); done (#1): tools, MEASURED 3 runs |",
                      fake.body)
        before = fake.body
        call(fake, "done", "ENV-1", "5")
        self.assertEqual(fake.body, before)
        call(fake, "done", "ENV-1", "6")  # a second pull request of the same item
        self.assertIn("done (public PR 6); done (public PR 5); done (#1)", fake.body)

    def test_done_after_claiming_replaces_the_claiming_prefix_only(self):
        fake = Fake(body=BODY.replace("done (#1)", "claiming; wait for the maintainer"))
        call(fake, "done", "ENV-1", "5")
        self.assertIn("| done (public PR 5); wait for the maintainer |", fake.body)

    def test_done_posts_one_comment_per_pr_and_comment_only_leaves_the_row(self):
        fake = Fake()
        call(fake, "done", "ENV-1", "5")
        call(fake, "done", "ENV-1", "5")
        self.assertEqual(fake.posted, ["done: ENV-1 -> public PR 5"])
        fake = Fake()
        code, _, _ = call(fake, "done", "ENV-1", "5", "--comment-only")
        self.assertEqual((code, fake.edits, fake.posted), (0, [], ["done: ENV-1 -> public PR 5"]))

    def test_claim_refused_on_a_live_row_claim_and_says_what_it_found(self):
        code, _, err = call(Fake(), "claim", "SIM-1")  # two rows: the row check sees the first
        self.assertEqual(code, 1)
        body = BODY.replace("| SIM-1 | Duplicate | | other (agent) | claiming |\n", "")
        fake = Fake(body=body)
        code, _, err = call(fake, "claim", "SIM-1")
        self.assertEqual(code, 3)
        self.assertIn("claimed by other (agent)", err)
        self.assertIn("stop and tell the user", err.lower())
        self.assertEqual(fake.edits, [])
        self.assertEqual(call(fake, "claim", "SIM-1", "--mine")[0], 0)

    def test_claim_refused_on_a_claiming_comment_until_done_or_handoff(self):
        comment = {"body": "claiming: SIM-2", "author": {"login": "me"}, "createdAt": "2026-12-19T10:00:00Z"}
        code, _, err = call(Fake(comments=[comment]), "claim", "SIM-2", "T")
        self.assertEqual(code, 3)
        self.assertIn("comment of 2026-12-19T10:00", err)
        for later in ("done: SIM-2 -> #3", "handoff of SIM-2: branch sim-2"):
            fake = Fake(comments=[comment, {"body": later, "author": {"login": "me"}}])
            self.assertEqual(call(fake, "claim", "SIM-2", "T")[0], 0, later)

    def test_add_or_set_and_the_claim_check_run_on_the_body_being_written(self):
        # between our first read and the write, another session adds the row ENV-3 and claims it
        theirs = BODY.replace("| ENV-2 |", "| ENV-3 | Theirs | | x (agent) | claiming |\n| ENV-2 |")

        def race(f):
            if not f.raced:
                f.raced = True
                f.body = BODY            # our first read sees the old body ...
            elif f.body == BODY:
                f.body = theirs          # ... the retry sees the other session's row
        fake = Fake(updated=("t2", "t1"), on_view=race)
        fake.raced = False
        code, _, err = call(fake, "claim", "ENV-3", "Ours")
        self.assertEqual(code, 3)
        self.assertEqual(fake.edits, [])
        self.assertEqual(fake.body.count("| ENV-3 |"), 1)

    def test_readback_fails_only_when_our_own_line_is_missing(self):
        lose_ours = Fake(lossy=lambda w: BODY)
        code, _, err = call(lose_ours, "claim", "ENV-3", "T")
        self.assertEqual(code, 4)
        self.assertEqual(lose_ours.posted, [])
        lose_theirs = Fake(lossy=lambda w: w.replace("| SIM-1 | Sim | | other (agent) | claiming |\n", ""))
        code, _, err = call(lose_theirs, "done", "ENV-1", "5")
        self.assertEqual(code, 0)
        self.assertIn("warning: 1 other lines", err)
        self.assertEqual(lose_theirs.posted, ["done: ENV-1 -> public PR 5"])

    def test_gh_missing_or_signed_out_exits_5(self):
        notes = tempfile.TemporaryDirectory()
        self.addCleanup(notes.cleanup)
        os.environ["GAMELAB_NOTES_DIR"] = notes.name  # conftest puts it back
        with mock.patch.object(ir.subprocess, "run", side_effect=FileNotFoundError):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ir.main(["show", "ENV-1"]), 5)
        bad = mock.Mock(returncode=1, stdout="", stderr="gh auth login")
        with mock.patch.object(ir.subprocess, "run", return_value=bad):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ir.main(["show", "ENV-1"]), 5)

    def test_dry_run_prints_only_the_row_and_writes_nothing(self):
        fake = Fake()
        code, out, _ = call(fake, "set", "ENV-1", "x", "--dry-run")
        self.assertEqual((code, out), (0, "| ENV-1 | Tools | | me (agent) | x |\n"))
        self.assertEqual((fake.edits, fake.posted), ([], []))
        code, out, _ = call(fake, "done", "ENV-1", "5", "--dry-run")
        self.assertEqual(out, "| ENV-1 | Tools | | me (agent) | done (public PR 5); done (#1) |\n")
        self.assertEqual((fake.edits, fake.posted), ([], []))

    def test_issue_changed_twice_exits_4_and_writes_nothing(self):
        fake = Fake(updated=("t2", "t3"))
        code, _, err = call(fake, "set", "ENV-1", "x")
        self.assertEqual(code, 4)
        self.assertEqual(fake.edits, [])

    def test_issue_changed_once_retries(self):
        fake = Fake(updated=("t2", "t1"))
        self.assertEqual(call(fake, "set", "ENV-1", "x")[0], 0)
        self.assertEqual(len(fake.edits), 1)

    def test_post_once_matches_by_id_and_action_not_the_whole_line(self):
        comments = [{"body": "Done: ENV-1 -> public PR 5 (merged, thanks)"}, {"body": "claiming:  ENV-3 now"}]
        self.assertTrue(ir.has_action(comments, "done", "ENV-1", "5"))
        self.assertFalse(ir.has_action(comments, "done", "ENV-1", "6"))
        self.assertFalse(ir.has_action(comments, "done", "ENV-12", "5"))
        self.assertTrue(ir.has_action(comments, "claiming", "ENV-3"))
        fake = Fake(comments=comments)
        call(fake, "done", "ENV-1", "5")
        self.assertEqual(fake.posted, [])

    def test_done_takes_a_pr_number_only(self):
        for bad in ("abc", "5; x", "", "#"):
            self.assertEqual(call(Fake(), "done", "ENV-1", bad)[0], 2, bad)
        self.assertEqual(call(Fake(), "done", "ENV-1", "#5")[0], 0)

    def test_ids_match_whole_and_several_ids_on_a_claiming_line_count_for_each(self):
        claim = {"body": "claiming: ENV-1", "author": {"login": "me"}}
        for later in ("done: ENV-12 -> #3", "handoff of ENV-12"):  # ENV-12 must not clear ENV-1
            found = ir.live_claims("", [claim, {"body": later, "author": {"login": "me"}}], "ENV-1")
            self.assertEqual(len(found), 1, later)
        multi = {"body": "claiming: ENV-3, ENV-4 and SIM-2", "author": {"login": "me"}}
        for i in ("ENV-3", "ENV-4", "SIM-2"):
            self.assertEqual(len(ir.live_claims("", [multi], i)), 1, i)
        self.assertEqual(ir.live_claims("", [multi], "ENV-5"), [])
        self.assertTrue(ir.has_action([multi], "claiming", "ENV-4"))
        self.assertFalse(ir.has_action([{"body": "done: ENV-12 -> public PR 5"}], "done", "ENV-1", "5"))
        self.assertFalse(ir.has_action([{"body": "done: ENV-1 -> public PR 55"}], "done", "ENV-1", "5"))
        self.assertFalse(ir.has_action([{"body": "done: ENV-1 -> #5"}], "done", "ENV-1", "5"))  # the private one's

    def test_cells_refuse_control_characters_and_escape_pipes(self):
        for bad in ("a\tb", "a\x00b", "a\rb", "a\nb"):
            self.assertEqual(call(Fake(), "set", "ENV-1", bad)[0], 2, repr(bad))
            self.assertEqual(call(Fake(), "claim", "ENV-3", bad)[0], 2, repr(bad))
        fake = Fake()
        self.assertEqual(call(fake, "claim", "ENV-3", "A | B")[0], 0)
        self.assertIn("| ENV-3 | A \\| B | | agent | claiming |", fake.edits[0])

    def test_add_row_when_the_body_does_not_end_in_a_newline(self):
        body = "| ID | Item | Depends on | Claimed by | Status |\n|---|---|---|---|---|\n| ENV-1 | T | | me | done |"
        new, row = ir.add_row(body, "ENV-2", "U", "me")
        self.assertEqual(new.splitlines()[-2:], ["| ENV-1 | T | | me | done |", row])
        self.assertFalse(new.endswith("\n"))
        crlf, _ = ir.add_row(body.replace("\n", "\r\n"), "ENV-2", "U", "me")
        self.assertEqual(crlf.count("\n"), crlf.count("\r\n"))


OUT = {"authorAssociation": "NONE", "author": {"login": "stranger"}}


class OutsideTextTest(unittest.TestCase):
    """Text of people who are not the owner, a member or a collaborator changes nothing (ENV-7)."""

    def test_an_outsiders_issue_with_the_title_is_not_the_coordination_issue(self):
        theirs = {"number": 9, "title": ir.ISSUE_TITLE, "author_association": "NONE"}
        ours = {"number": 4, "title": ir.ISSUE_TITLE}
        with mock.patch.object(ir, "gh", Fake(issues=[theirs, {"number": 8, "title": "other"}, ours])):
            self.assertEqual(ir.issue_number(), "4")
        code, out, err = call(Fake(issues=[theirs]), "show", "ENV-1")
        self.assertEqual((code, out), (5, ""))
        self.assertIn("not found", err)
        self.assertIn("1 issue from outside, not shown", err)

    def test_two_kept_issues_exit_1(self):
        fake = Fake(issues=[{"number": n, "title": ir.ISSUE_TITLE} for n in (4, 5)])
        code, _, err = call(fake, "show", "ENV-1")
        self.assertEqual(code, 1)
        self.assertIn("#4, #5", err)
        self.assertEqual(call(fake, "--issue", "4", "show", "ENV-1")[0], 0)

    def test_an_issue_given_by_number_follows_the_same_rule(self):
        fake = Fake(issues=[{"number": 9, "title": ir.ISSUE_TITLE, "author_association": "NONE"},
                            {"number": 4, "title": "any title", "author_association": "COLLABORATOR"}])
        for argv in (["show", "ENV-1"], ["claim", "ENV-3", "T"], ["done", "ENV-1", "5"]):
            code, out, err = call(fake, "--issue", "9", *argv)
            self.assertEqual((code, out, fake.edits, fake.posted), (1, "", [], []))
            self.assertIn("#9 was opened from outside", err)
        for number in ("4", "#4"):
            self.assertEqual(call(fake, "--issue", number, "show", "ENV-1")[0], 0)
        for bad in ("", "4/comments", "x"):
            self.assertEqual(call(fake, "--issue", bad, "show", "ENV-1")[0], 2, bad)

    def test_an_outside_claiming_comment_blocks_nothing(self):
        comment = {"body": "claiming: SIM-2", **OUT}
        fake = Fake(comments=[comment])
        code, _, err = call(fake, "claim", "SIM-2", "T")
        self.assertEqual((code, fake.posted), (0, ["claiming: SIM-2"]))  # not taken for our own post either
        self.assertIn("1 comment from outside, not shown", err)

    def test_an_outside_done_or_handoff_frees_nothing(self):
        ours = {"body": "claiming: SIM-2", "author": {"login": "me"}}
        for text in ("done: SIM-2 -> #3", "handoff of SIM-2"):
            fake = Fake(comments=[ours, {"body": text, **OUT}])
            self.assertEqual(call(fake, "claim", "SIM-2", "T")[0], 3, text)
        fake = Fake(comments=[{"body": "done: ENV-1 -> public PR 5", **OUT}])
        call(fake, "done", "ENV-1", "5", "--comment-only")
        self.assertEqual(fake.posted, ["done: ENV-1 -> public PR 5"])

    def test_next_ignores_outside_titles_and_comments_and_counts_them(self):
        fake = Fake(comments=[{"body": f"claiming: ENV-{n}", **OUT} for n in (50, 51, 52)],
                    prs=[{"title": "ENV-7 merged"}, {"title": "ENV-90 x", "author_association": "CONTRIBUTOR"}])
        code, out, err = call(fake, "next", "ENV")
        self.assertEqual((code, out), (0, "ENV-8\n"))
        self.assertEqual(err, "3 comments and 1 pull request from outside, not shown\n")

    def test_members_and_collaborators_count_and_an_unknown_association_does_not(self):
        items = [{"authorAssociation": a} for a in
                 ("OWNER", "MEMBER", "COLLABORATOR", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "NONE", None)] + [{}]
        self.assertEqual(ir.inside(items), (items[:3], 5))

    def test_no_comments_and_nothing_from_outside_prints_no_count(self):
        self.assertEqual(call(Fake(), "next", "ENV"), (0, "ENV-8\n", ""))

    def test_every_page_is_read(self):
        # gh prints the pages of a REST list one after the other; `gh issue view` joins the comments itself
        fake = Fake(comments=[{"body": f"claiming: ENV-{n}"} for n in range(10, 260)],
                    prs=[{"title": f"SIM-{n} a\u2028b"} for n in range(1, 251)])
        self.assertEqual(call(fake, "next", "ENV")[1], "ENV-260\n")
        self.assertEqual(call(fake, "next", "SIM")[1], "SIM-251\n")
        calls = []
        ir.pull_requests(lambda *a: calls.append(a) or "", "all")
        self.assertIn("--paginate", calls[0])


# Stand-in for scripts/check_personal.py: exit 1 on the word, 2 on the other one.
CHECK = """import sys
assert sys.argv[1] == "--text", sys.argv
text = open(sys.argv[2], encoding="utf-8").read()
if "listedword" in text:
    print("text:1: listed string [L1]")
    sys.exit(1)
sys.exit(2 if "breakcheck" in text else 0)
"""


class PersonalCheckTest(unittest.TestCase):
    """Nothing is posted unless the personal check ran and found nothing (ENV-7)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "check.py").write_text(CHECK, encoding="utf-8")
        patch = mock.patch.object(ir, "CHECK", self.tmp / "check.py")
        patch.start()
        self.addCleanup(patch.stop)

    def call(self, fake, *argv):
        return call(fake, *argv, check=ir.personal_check)

    def assert_refused(self, fake, *argv, why="found something"):
        code, _, err = self.call(fake, *argv)
        self.assertEqual((code, fake.edits, fake.posted), (2, [], []), argv)
        self.assertIn(f"the personal check {why}", err)
        self.assertIn("nothing posted", err)

    def test_a_hit_posts_nothing(self):
        self.assert_refused(Fake(), "set", "ENV-1", "run by listedword")
        self.assert_refused(Fake(), "claim", "ENV-3", "listedword's item")
        path = self.tmp / "comment.md"
        path.write_text("a\nlistedword\n", encoding="utf-8")
        self.assert_refused(Fake(), "comment", str(path))

    def test_a_hit_in_the_comment_stops_the_row_edit_too(self):
        with mock.patch.object(ir, "added_text", return_value=""):  # only the comment is left to find it in
            self.assert_refused(Fake(body=BODY.replace("ENV-1 ", "listedword-1 ")), "done", "listedword-1", "5")
        self.assert_refused(Fake(), "done", "listedword-1", "5", "--comment-only")

    def test_a_check_that_cannot_run_posts_nothing(self):
        self.assert_refused(Fake(), "set", "ENV-1", "breakcheck", why="could not run")
        ir.CHECK.unlink()
        self.assert_refused(Fake(), "set", "ENV-1", "x", why="could not run")
        self.assert_refused(Fake(), "done", "ENV-1", "5", "--comment-only", why="could not run")

    def test_a_clean_text_is_posted_as_it_was_checked(self):
        path = self.tmp / "comment.md"
        path.write_text("handoff: text é\n", encoding="utf-8")
        fake = Fake()
        self.assertEqual(self.call(fake, "comment", str(path))[:2], (0, "commented on #1\n"))
        self.assertEqual(fake.posted, ["handoff: text é\n"])
        self.assertEqual(self.call(fake, "comment", str(self.tmp / "missing.md"))[0], 2)

    def test_without_a_local_list_it_posts_and_says_so_once(self):
        note = "personal check: generic patterns only (no local list)\n"
        ir.CHECK.write_text("print('local list: none')\n", encoding="utf-8")
        fake = Fake(updated=("t2", "t1"))  # written on the second try: checked twice
        code, _, err = self.call(fake, "claim", "ENV-3", "T")
        self.assertEqual((code, fake.posted, err), (0, ["claiming: ENV-3"], note))
        self.assertEqual(self.call(Fake(), "show", "ENV-1")[2], "")  # nothing was checked
        real = Path(ir.__file__).with_name("check_personal.py")  # the line is the real script's
        with mock.patch.object(ir, "CHECK", real), \
                mock.patch.dict(os.environ, GAMELAB_PERSONAL_LIST=str(self.tmp / "none"),
                                GAMELAB_WORK_DIR=str(self.tmp / "work")):
            self.assertEqual(self.call(Fake(), "set", "ENV-1", "x")[2], note)
            (self.tmp / "none").write_text("listedword\n", encoding="utf-8")
            self.assertEqual(self.call(Fake(), "set", "ENV-1", "x")[2], "")

    def test_an_old_line_of_the_body_does_not_block_an_update(self):
        fake = Fake(body=BODY + "an old line with listedword\n")
        self.assertEqual(self.call(fake, "set", "ENV-1", "x")[0], 0)
        self.assertEqual(len(fake.edits), 1)


ROW = "| LD-1 | Lead | listedword | someone (agent) | open |"


class CellCheckTest(unittest.TestCase):
    """What a write adds is checked cell by cell, with the real scripts/check_personal.py and a made-up list; the
    claimer cell holds a role (ENV-7 step 11b). The fake gh knows no `api user`: a command that asks for the account
    fails its test."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        words = Path(tmp.name, "personal.list")
        words.write_text("listedword\n", encoding="utf-8")
        patch = mock.patch.dict(os.environ, GAMELAB_PERSONAL_LIST=str(words),
                                GAMELAB_WORK_DIR=str(words.with_name("work")))
        patch.start()
        self.addCleanup(patch.stop)

    def body(self, row=ROW, eol="\n"):
        return BODY.replace("| SIM-1 | Duplicate | | other (agent) | claiming |", row).replace("\n", eol)

    def call(self, fake, *argv):
        return call(fake, *argv, check=ir.personal_check)

    def assert_written(self, fake, row, *argv):
        self.assertEqual(self.call(fake, *argv)[:2], (0, row + "\n"), argv)
        self.assertIn(row, fake.edits[0])

    def assert_refused(self, fake, *argv):
        code, out, err = self.call(fake, *argv)
        self.assertEqual((code, out, fake.edits, fake.posted), (2, "", [], []), argv)
        self.assertIn("found something", err)
        self.assertNotIn("listedword", err)

    def test_claim_fills_an_empty_cell_with_the_role(self):
        self.assert_written(Fake(body=self.body("| LD-1 | Lead | | | open |")),
                            "| LD-1 | Lead | | agent | claiming; open |", "claim", "LD-1")

    def test_claim_adds_a_missing_row_with_the_role(self):
        self.assert_written(Fake(body=self.body()), "| ENV-3 | New | | agent | claiming |", "claim", "ENV-3", "New")

    def test_claim_keeps_a_filled_cell(self):
        self.assert_written(Fake(body=self.body("| LD-1 | Lead | | someone (agent) | open |")),
                            "| LD-1 | Lead | | someone (agent) | claiming; open |", "claim", "LD-1", "--mine")

    def test_no_command_asks_for_the_account(self):
        calls = []

        class Logged(Fake):
            def __call__(self, *a, **k):
                calls.append(a)
                return super().__call__(*a, **k)
        for argv in (["show", "ENV-1"], ["next", "ENV"], ["set", "ENV-1", "x"], ["claim", "ENV-3", "T"],
                     ["claim", "ENV-4", "T", "--dry-run"], ["done", "ENV-1", "5"],
                     ["done", "ENV-1", "5", "--comment-only"], ["comment", os.environ["GAMELAB_PERSONAL_LIST"]]):
            self.call(Logged(), *argv)
        self.assertGreater(len(calls), 8)
        self.assertEqual([a for a in calls if a[:2] == ("api", "user")], [])

    def test_an_unchanged_cell_with_a_listed_word_does_not_block(self):
        kept = "| LD-1 | Lead | listedword | someone (agent) |"
        for status, argv in ((" waiting |", ["set", "LD-1", "waiting"]),
                             (" done (public PR 5); open |", ["done", "LD-1", "5"]),
                             (" claiming; open |", ["claim", "LD-1", "--mine"])):
            self.assert_written(Fake(body=self.body()), kept + status, *argv)
        claimer = "| LD-1 | Lead | | listedword (agent) | open |"
        self.assert_written(Fake(body=self.body(claimer)), claimer.replace("open", "waiting"), "set", "LD-1", "waiting")

    def test_a_listed_word_in_the_new_status_is_refused(self):
        self.assert_refused(Fake(body=self.body()), "set", "LD-1", "ask listedword")
        kept = self.body("| LD-1 | Lead | | x | ask listedword |")  # written again, as part of the changed cell
        self.assert_refused(Fake(body=kept), "done", "LD-1", "5")
        self.assert_refused(Fake(body=kept), "claim", "LD-1", "--mine")

    def test_dry_run_runs_the_same_check(self):
        self.assert_refused(Fake(body=self.body()), "set", "LD-1", "ask listedword", "--dry-run")
        self.assert_refused(Fake(), "claim", "ENV-3", "listedword", "--dry-run")
        self.assert_refused(Fake(), "done", "listedword-1", "5", "--comment-only", "--dry-run")
        fake = Fake(body=self.body())
        self.assertEqual(self.call(fake, "done", "LD-1", "5", "--dry-run")[0], 0)
        self.assertEqual((fake.edits, fake.posted), ([], []))

    def test_a_new_row_is_checked_in_every_cell(self):
        new, row = ir.add_row(BODY, "ENV-3", "T", "agent")
        self.assertEqual(ir.added_text(BODY, new), row)
        self.assert_refused(Fake(), "claim", "ENV-3", "for listedword")

    def test_an_added_line_that_is_not_a_row_is_checked_whole(self):
        self.assertEqual(ir.added_text(BODY, BODY + "a | listedword | b\n"), "a | listedword | b")

    def test_different_cell_counts_and_an_id_in_two_rows_are_checked_whole(self):
        old = "| LD-1 | a \\| b | listedword | open |\n"
        same, more = old.replace("open", "x"), old.replace("a \\| b", "a | b").replace("open", "x")
        self.assertEqual(ir.added_text(old, same), " x ")
        self.assertEqual(ir.added_text(old, more), more.strip())
        self.assertEqual(ir.added_text(old + old.replace("a", "c"), same), same.strip())

    def test_crlf(self):
        fake = Fake(body=self.body(eol="\r\n"))
        self.assertEqual(self.call(fake, "set", "LD-1", "waiting")[0], 0)
        self.assertEqual(fake.body.count("\n"), fake.body.count("\r\n"))
        self.assert_refused(Fake(body=self.body(eol="\r\n")), "set", "LD-1", "listedword")

    def test_a_row_claimed_by_the_role_is_a_live_claim(self):
        fake = Fake(body=self.body("| LD-1 | Lead | | agent | in progress |"))
        code, _, err = self.call(fake, "claim", "LD-1")
        self.assertEqual((code, fake.edits, fake.posted), (3, [], []))
        self.assertIn("claimed by agent", err)
        self.assertEqual(self.call(fake, "claim", "LD-1", "--mine")[0], 0)


class NotesCheckoutTest(unittest.TestCase):
    """The issue is in the private repository, reached through the notes checkout (ENV-7 R5)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.notes = Path(tmp.name).resolve() / "my-notes"
        self.notes.mkdir()
        patch = mock.patch.dict(os.environ, GAMELAB_NOTES_DIR=str(self.notes), GH_REPO="someone/else")
        patch.start()
        self.addCleanup(patch.stop)

    def main(self, *argv, answer=None):
        """(exit code, stdout, stderr, the calls of gh); `answer(args, folder)` is what gh prints or its failure."""
        calls, out, err = [], io.StringIO(), io.StringIO()

        def run(cmd, cwd=None, env=None, **_):
            self.assertEqual((cmd[0], "GH_REPO" in env), ("gh", False))
            calls.append((Path(cwd), cmd[1:]))
            said = answer(cmd[1:], Path(cwd))
            return said if isinstance(said, mock.Mock) else mock.Mock(returncode=0, stdout=said, stderr="")
        with mock.patch.object(ir.subprocess, "run", run), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = ir.main(list(argv))
        return code, out.getvalue(), err.getvalue(), calls

    def test_issue_calls_run_in_the_notes_checkout_and_next_reads_both_repositories(self):
        there = Fake(prs=[{"title": "ENV-20 private"}])

        def answer(args, folder):
            return there(*args) if folder == self.notes else json.dumps(rest({"title": "ENV-30 public"})) + "\n"
        code, out, _, calls = self.main("next", "ENV", answer=answer)
        self.assertEqual((code, out), (0, "ENV-31\n"))
        self.assertEqual([args[2][:26] for folder, args in calls if folder == ir.ROOT], ["repos/{owner}/{repo}/pulls"])
        self.assertEqual({folder for folder, _ in calls}, {ir.ROOT, self.notes})

    def test_no_notes_checkout_exits_2(self):
        self.notes.rmdir()
        for argv in (["show", "ENV-1"], ["claim", "ENV-3", "T"], ["--issue", "4", "show", "ENV-1"]):
            code, out, err, calls = self.main(*argv)
            self.assertEqual((code, out, err, calls),
                             (2, "", "coordination: not available (no notes checkout)\n", []))
        os.environ["GAMELAB_NOTES_DIR"] = str(ir.ROOT / "docs")
        self.assertEqual(self.main("show", "ENV-1")[0], 2)

    def test_gh_that_cannot_reach_it_exits_2_and_names_the_folder(self):
        failed = mock.Mock(returncode=1, stdout="", stderr="no git remotes found")
        for argv in (["show", "ENV-1"], ["--issue", "4", "show", "ENV-1"]):
            code, _, err, _ = self.main(*argv, answer=lambda args, folder: failed)
            self.assertEqual(code, 2)
            self.assertIn(str(self.notes), err)
        signed_out = mock.Mock(returncode=4, stdout="", stderr="authentication required")
        self.assertEqual(self.main("show", "ENV-1", answer=lambda args, folder: signed_out)[0], 5)

    def test_text_for_a_private_repository_is_not_checked_and_it_says_so(self):
        checks = []
        path = self.notes / "comment.md"
        path.write_text("a comment\n", encoding="utf-8")
        for argv in (["set", "ENV-1", "x"], ["claim", "ENV-3", "T"], ["done", "ENV-1", "5"],
                     ["done", "ENV-1", "5", "--comment-only"], ["comment", str(path)]):
            fake = Fake(visibility="PRIVATE")
            code, _, err = call(fake, *argv, check=checks.append)
            self.assertEqual((code, err), (0, "issue text: private repository, not checked\n"), argv)
            self.assertTrue(fake.edits or fake.posted)
        self.assertEqual(checks, [])
        self.assertEqual(call(Fake(visibility="PRIVATE"), "show", "ENV-1")[2], "")

    def test_text_is_checked_when_the_repository_is_not_known_to_be_private(self):
        for visibility in ("PUBLIC", "INTERNAL", "", None):  # None: the call fails
            checks = []
            _, _, err = call(Fake(visibility=visibility), "set", "ENV-1", "x", check=checks.append)
            self.assertEqual((len(checks), err), (1, ""), visibility)


if __name__ == "__main__":
    unittest.main()
