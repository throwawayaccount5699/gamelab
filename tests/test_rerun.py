"""tools.rerun (OPT-65 part 3): the selection, the command with a fake `stage_pngs.main`, the report. Hand-built
catalogs, logins and result rows only; nothing is searched, drawn or written."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools import frontier as F
from tools import rerun as R

UID, OTHER = 55667788, 99887766
A, B, C, D = 8200100, 8300100, 8900100, 9100100  # the first Stage ID of lines 2, 3, 9 and 11


def row(line, first, count, category=1, phases=(), kind="regular AFK"):
    return {"line": line, "category": category, "first": first, "last": first + count - 1, "count": count,
            "caps": {}, "phases": list(phases), "kind": kind}


# lines 2 and 3: regular, 100 and 50 stages; line 9: endless of phase 2 (an earlier phase); line 11: endless of the
# current phase 3; line 20: in the StageLine table with no stage
CATALOG = {"season": 108, "phases": [], "unassigned": [], "lines": [
    row(2, A, 100), row(3, B, 50, kind="regular Phantimal"), row(9, C, 100, 2, phases=[2], kind="Season Apex"),
    row(11, D, 100, 2, phases=[3], kind="Season Apex"),
    {"line": 20, "category": 1, "first": None, "last": None, "count": 0, "caps": {}, "phases": [], "kind": "regular AFK"}]}
# the login: line 2 at its stage 11, line 3 at its stage 4, line 9 at its stage 6, line 11 listed with 0 points
PROGRESS = {2: {"cur": A + 10, "point": 10}, 3: {"cur": B + 3, "point": 3}, 9: {"cur": C + 5, "point": 5},
            11: {"cur": D, "point": 0}}
# saved: line 2 stages 9, 10 (passed), 11, 12, 14; line 3 stage 2 (passed), 4, 5; line 9 stage 3 (passed), 6, 7;
# line 11 stage 1
SAVED = {A + 8, A + 9, A + 10, A + 11, A + 13, B + 1, B + 3, B + 4, C + 2, C + 5, C + 6, D}


def entry(stage, uid=UID, what_if=(), battle=None, file=None, key=None, doc=None, mtime=0, effort=None):
    inputs = {"what_if": list(what_if), "effort": effort}
    if uid is not None:
        inputs["account"] = {"uid": uid}
    if battle is not None:
        inputs["battle"] = battle
    if key is not None:
        inputs["key"] = key
    return {"file": file or f"{stage}-k.json", "stage": stage, "inputs": inputs, "doc": doc or {"ranking": []},
            "mtime": mtime}


def ctx(progress=None, **over):
    return {"uid": UID, "progress": PROGRESS if progress is None else progress, "catalog": CATALOG, "phase": 3,
            "unlabelled": None, "name": "acct1", **over}


def write_result(folder, stage, uid=UID, text=None):
    """A result file of `stage` in `folder` as tools.lineup names it; `text` replaces its JSON (a truncated file)."""
    doc = {"inputs": {"what_if": [], "account": {"uid": uid}}, "stages": {str(stage): {"ranking": []}}}
    with open(os.path.join(folder, f"{stage}-k.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(doc) if text is None else text)


def cli(*argv, entries=None, context=None, load=None, folders=False):
    """Run the command with a fake context, fake saved results and a fake `stage_pngs.main`. Returns (exit code,
    stdout, stderr, the argument lists the fake `main` got). `folders`: the saved results are not faked, the command
    reads them from `frontier.lineup_dirs()` (which the test replaces)."""
    calls, out, err = [], io.StringIO(), io.StringIO()
    rows = [entry(s) for s in sorted(SAVED)] if entries is None else entries

    def fake(args):
        calls.append(list(args))
        return 0
    loader = load or (lambda args, err: ctx() if context is None else context)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = R.main(list(argv), load=loader, entries=None if folders else (lambda: rows), stage_main=fake)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue(), err.getvalue(), calls


def stages_of(argv):
    """The Stage IDs at the head of an argument list given to the fake `stage_pngs.main`."""
    out = []
    for a in argv:
        if not a.isdigit():
            break
        out.append(int(a))
    return out


class Select(unittest.TestCase):
    def test_counts_and_the_stage_list(self):
        sel = R.select(PROGRESS, CATALOG, 3, SAVED)
        self.assertEqual((sel["saved"], sel["passed"], sel["not_passed"], sel["in_scope"], sel["other"]),
                         (12, 4, 8, 5, 3))
        self.assertEqual(sel["stages"], [A + 10, A + 11, A + 13, B + 3, B + 4])
        self.assertEqual([(x["line"], x["first"], x["last"], x["count"], x["in_progress"]) for x in sel["lines"]],
                         [(2, 11, 14, 3, True), (3, 4, 5, 2, True)])
        self.assertEqual(sel["others"], [{"line": 9, "kind": "Season Apex", "count": 2},
                                         {"line": 11, "kind": "Season Apex", "count": 1}])

    def test_a_passed_stage_is_never_in_the_list(self):
        for lines, next_n in ((None, None), ([2, 3, 9, 11], None), ([9], 1), (None, 1)):
            sel = R.select(PROGRESS, CATALOG, 3, SAVED, lines, next_n)
            self.assertFalse({A + 8, A + 9, B + 1, C + 2} & set(sel["stages"]), (lines, next_n))

    def test_a_line_with_0_points_is_at_its_first_stage(self):
        sel = R.select({11: {"cur": 0, "point": 0}}, CATALOG, 3, {D, D + 1}, lines=[11])
        self.assertEqual((sel["passed"], sel["stages"]), (0, [D, D + 1]))
        self.assertFalse(sel["lines"][0]["in_progress"])

    def test_a_line_the_login_does_not_list_is_at_its_first_stage(self):
        sel = R.select({}, CATALOG, 3, {A, A + 1, B})
        self.assertEqual((sel["passed"], sel["not_passed"], sel["in_scope"], sel["other"], sel["stages"]),
                         (0, 3, 0, 3, []))
        self.assertEqual(R.select({}, CATALOG, 3, {A, A + 1, B}, lines=[2])["stages"], [A, A + 1])

    def test_cur_stage_off_the_line_is_not_trusted(self):
        # curStageID points into another line: the position is first + point, so stages 1 to 10 are passed
        sel = R.select({2: {"cur": B + 40, "point": 10}}, CATALOG, 3, {A + 9, A + 10, A + 40})
        self.assertEqual((sel["passed"], sel["stages"]), (1, [A + 10, A + 40]))
        self.assertEqual(sel["mismatch"], 1)
        # on the line and not first + point: the points decide too (frontier.cleared_counts), and a line says so
        sel = R.select({2: {"cur": A + 20, "point": 10}}, CATALOG, 3, {A + 9, A + 10, A + 40})
        self.assertEqual((sel["passed"], sel["stages"], sel["mismatch"]), (1, [A + 10, A + 40], 1))
        self.assertIn("curStageID differs from first + point on 1 lines", "\n".join(R.plan_lines(sel)))
        sel = R.select(PROGRESS, CATALOG, 3, SAVED)
        self.assertEqual(sel["mismatch"], 0)
        self.assertNotIn("curStageID", "\n".join(R.plan_lines(sel)))

    def test_a_finished_line_gives_no_stage(self):
        # line 3 has 50 stages and 50 points; the login keeps curStageID at the last stage (ASSUMED), or past it
        saved = {B + 47, B + 48, B + 49}
        for cur in (B + 49, B + 50, 0):
            sel = R.select({3: {"cur": cur, "point": 50}}, CATALOG, 3, saved)
            self.assertEqual((sel["passed"], sel["not_passed"], sel["stages"]), (3, 0, []), cur)
            self.assertEqual([(x["line"], x["in_progress"], x["count"]) for x in sel["lines"]], [(3, True, 0)], cur)
        code, out, _, calls = cli("run", "--acct", "acct1", entries=[entry(s) for s in sorted(saved)],
                                  context=ctx({3: {"cur": B + 49, "point": 50}}))
        self.assertEqual((code, calls, out.splitlines()[-1]), (0, [], "nothing to run"))
        self.assertIn("line 3 (regular Phantimal): no saved stage that is not passed", out)

    def test_next_takes_the_first_n_of_each_line_in_stage_order(self):
        sel = R.select(PROGRESS, CATALOG, 3, SAVED, next_n=2)
        self.assertEqual(sel["stages"], [A + 10, A + 11, B + 3, B + 4])
        self.assertEqual((sel["in_scope"], sel["lines"][0]["count"], sel["lines"][0]["left"]), (5, 2, 3))
        self.assertEqual(R.select(PROGRESS, CATALOG, 3, SAVED, next_n=1)["stages"], [A + 10, B + 3])

    def test_lines_names_the_scope(self):
        sel = R.select(PROGRESS, CATALOG, 3, SAVED, lines=[9, 2])
        self.assertEqual(sel["stages"], [A + 10, A + 11, A + 13, C + 5, C + 6])
        self.assertEqual([(x["line"], x["in_progress"]) for x in sel["lines"]], [(2, True), (9, False)])
        self.assertEqual((sel["in_scope"], sel["other"], sel["named"]), (5, 3, True))
        self.assertEqual([x["line"] for x in sel["others"]], [3, 11])

    def test_lines_not_in_the_catalog_or_repeated_raise(self):
        for lines in ([7], [2, 7], [20], [2, 2]):
            with self.assertRaises(ValueError, msg=lines):
                R.select(PROGRESS, CATALOG, 3, SAVED, lines=lines)

    def test_a_stage_on_no_line_is_counted_apart(self):
        sel = R.select(PROGRESS, CATALOG, 3, {A + 10, 5})
        self.assertEqual((sel["saved"], sel["off_catalog"], sel["stages"]), (1, 1, [A + 10]))
        self.assertIn("on no line of the season's catalog: 1", "\n".join(R.plan_lines(sel)))

    def test_every_saved_stage_passed(self):
        sel = R.select(PROGRESS, CATALOG, 3, {A, A + 9, B})
        self.assertEqual((sel["saved"], sel["passed"], sel["not_passed"], sel["stages"]), (3, 3, 0, []))


class SavedStages(unittest.TestCase):
    def test_what_if_other_uid_and_battle_files_do_not_make_a_stage_saved(self):
        rows = [entry(A + 10), entry(A + 11, what_if=["hero:1:quality=9"]), entry(A + 12, uid=OTHER),
                entry(A + 13, battle={"kind": "dream-realm"}), entry("x9")]
        self.assertEqual(R.saved_stages(rows, UID), {A + 10})

    def test_a_stage_in_two_files_counts_once(self):
        rows = [entry(A + 10, file="a.json"), entry(A + 10, file="b.json"), entry(A + 11)]
        self.assertEqual(R.saved_stages(rows, UID), {A + 10, A + 11})
        code, out, _, _ = cli("plan", "--acct", "acct1", entries=rows)
        self.assertEqual(code, 0)
        self.assertIn("saved stages of the account: 2;", out)

    def test_a_result_with_no_uid_follows_the_unlabelled_account(self):
        rows = [entry(A + 10, uid=None)]
        self.assertEqual(R.saved_stages(rows, UID), {A + 10})
        self.assertEqual(R.saved_stages(rows, UID, unlabelled=OTHER), set())
        self.assertEqual(R.saved_stages(rows, UID, unlabelled=UID), {A + 10})


class Command(unittest.TestCase):
    def test_no_acct_exits_2(self):
        for cmd in ("plan", "run", "report"):
            code, _, err, calls = cli(cmd)
            self.assertEqual((code, calls), (2, []), cmd)
            self.assertIn("--acct", err)

    def test_next_0_or_negative_exits_2(self):
        for n in ("0", "-3", "x"):
            for cmd in ("plan", "run", "report"):
                code, _, _, calls = cli(cmd, "--acct", "acct1", f"--next={n}")
                self.assertEqual((code, calls), (2, []), (cmd, n))

    def test_bad_lines_exit_2(self):
        for value in ("7", "2,7", "20", "2,2", "", "2,", "two"):
            code, _, err, calls = cli("plan", "--acct", "acct1", f"--lines={value}")
            self.assertEqual((code, calls), (2, []), value)
            self.assertTrue(err.strip(), value)
        self.assertEqual(cli("plan", "--acct", "acct1", "--lines")[0], 2)

    def test_plan_prints_the_counts_and_hands_over_the_stages(self):
        code, out, _, calls = cli("plan", "--acct", "acct1")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "saved stages of the account: 12; passed, left as they are: 4; not "
                                              "passed: 8 (lines in progress: 5; other lines: 3, not run)")
        self.assertIn("  line 2 (regular AFK): stages 11 to 14 of the line, 3 stages", out)
        self.assertIn("  line 3 (regular Phantimal): stages 4 to 5 of the line, 2 stages", out)
        self.assertIn("  line 9 (Season Apex), not in scope: 2 stages not passed, not run", out)
        self.assertEqual(calls, [[str(A + 10), str(A + 11), str(A + 13), str(B + 3), str(B + 4), "--plan", "--acct",
                                  "acct1"]])

    def test_run_hands_over_the_same_stages_without_plan(self):
        _, _, _, planned = cli("plan", "--acct", "acct1", "--next", "1")
        code, out, _, calls = cli("run", "--acct", "acct1", "--next", "1")
        self.assertEqual(code, 0)
        self.assertEqual(calls, [[str(A + 10), str(B + 3), "--acct", "acct1"]])
        self.assertEqual(stages_of(calls[0]), stages_of(planned[0]))
        self.assertIn("(the first 1 of 3 not passed)", out)

    def test_a_passed_stage_never_reaches_stage_pngs(self):
        passed = {A + 8, A + 9, B + 1, C + 2}
        for argv in (("plan",), ("run",), ("run", "--lines", "2,3,9,11"), ("run", "--next", "1"),
                     ("plan", "--lines", "9")):
            _, _, _, calls = cli(*argv, "--acct", "acct1")
            self.assertEqual(len(calls), 1, argv)
            self.assertFalse(passed & set(stages_of(calls[0])), argv)

    def test_a_line_not_in_progress_is_allowed_and_named(self):
        code, out, _, calls = cli("plan", "--acct", "acct1", "--lines", "9,11")
        self.assertEqual(code, 0)
        self.assertIn("(lines named by --lines: 3; other lines: 5, not run)", out)
        self.assertIn("  line 9 (Season Apex), not in progress: stages 6 to 7 of the line, 2 stages", out)
        self.assertIn("  line 11 (Season Apex), not in progress: stages 1 to 1 of the line, 1 stages", out)
        self.assertEqual(stages_of(calls[0]), [C + 5, C + 6, D])

    def test_nothing_to_run_exits_0_without_calling_stage_pngs(self):
        for cmd in ("plan", "run"):
            code, out, _, calls = cli(cmd, "--acct", "acct1", entries=[entry(A), entry(A + 9), entry(B)])
            self.assertEqual((code, calls), (0, []), cmd)
            self.assertIn("saved stages of the account: 3; passed, left as they are: 3; not passed: 0", out)
            self.assertEqual(out.splitlines()[-1], "nothing to run")
        code, out, _, calls = cli("plan", "--acct", "acct1", entries=[])
        self.assertEqual((code, calls, out.splitlines()[-1]), (0, [], "nothing to run"))

    def test_only_the_accounts_own_stage_results_reach_stage_pngs(self):
        rows = [entry(A + 10), entry(A + 11, uid=OTHER), entry(A + 12, what_if=["hero:1:quality=9"]),
                entry(A + 13, battle={"kind": "dream-realm"}), entry(A + 14, uid=None), entry("x9")]
        code, out, _, calls = cli("run", "--acct", "acct1", entries=rows, context=ctx(unlabelled=OTHER))
        self.assertEqual(code, 0)
        self.assertEqual(stages_of(calls[0]), [A + 10])
        self.assertIn("saved stages of the account: 1;", out)
        for cmd in ("plan", "run"):  # with nothing of the account's own, nothing is handed over at all
            code, _, _, calls = cli(cmd, "--acct", "acct1", entries=rows[1:], context=ctx(unlabelled=OTHER))
            self.assertEqual((code, calls), (0, []), cmd)

    def test_a_result_with_no_uid_reaches_stage_pngs_for_the_unlabelled_account(self):
        rows = [entry(A + 10), entry(A + 14, uid=None)]
        for unlabelled, want in ((UID, [A + 10, A + 14]), (None, [A + 10, A + 14]), (OTHER, [A + 10])):
            _, _, _, calls = cli("run", "--acct", "acct1", entries=rows, context=ctx(unlabelled=unlabelled))
            self.assertEqual(stages_of(calls[0]), want, unlabelled)

    def test_lines_or_next_given_twice_exits_2(self):
        for cmd in ("plan", "run", "report"):
            for extra in (("--lines", "2", "--lines", "3"), ("--lines=2", "--lines=2"), ("--next", "1", "--next", "2"),
                          ("--next=5", "--next=5")):
                code, _, err, calls = cli(cmd, "--acct", "acct1", *extra)
                self.assertEqual((code, calls), (2, []), (cmd, extra))
                self.assertIn("given twice", err)

    def test_the_default_effort_is_named_with_the_stages_saved_at_a_lower_one(self):
        # of the 5 selected stages: quick only; quick and standard; standard only; no effort recorded; custom
        rows = [entry(A + 10, effort="quick"), entry(A + 10, effort="quick", file="b.json"),
                entry(A + 11, effort="quick"), entry(A + 11, effort="standard", file="b.json"),
                entry(A + 13, effort="standard"), entry(B + 3), entry(B + 4, effort="custom"),
                entry(B + 4, effort="thorough", uid=OTHER, file="o.json"), entry(A + 8, effort="quick")]
        line = ("effort: none named after --, so tools.stage_pngs uses its default, standard; 1 of 5 selected stages "
                "hold only saved files of a lower effort (-- --effort quick gives a pass of that size)")
        for argv in (("plan", "--acct", "acct1"), ("run", "--acct", "acct1"),
                     ("plan", "--acct", "acct1", "--", "--top", "5")):
            code, out, _, calls = cli(*argv, entries=rows)
            self.assertEqual((code, len(calls)), (0, 1), argv)
            self.assertEqual(out.splitlines()[-1], line, argv)
        for tail in (["--effort", "quick"], ["--effort=standard"], ["--fit", "30"]):
            code, out, _, calls = cli("plan", "--acct", "acct1", "--", *tail, entries=rows)
            self.assertEqual((code, len(calls)), (0, 1), tail)
            self.assertNotIn("effort:", out, tail)
        self.assertNotIn("effort:", cli("report", "--acct", "acct1", entries=rows)[1])
        self.assertNotIn("effort:", cli("plan", "--acct", "acct1", entries=[entry(A, effort="quick")])[1])

    def test_lower_effort_stages(self):
        rows = [entry(A, effort="quick"), entry(A + 1, effort="quick"), entry(A + 1, effort="thorough", file="b.json"),
                entry(A + 2, effort="standard"), entry(A + 3, effort="quick")]
        order = ("quick", "standard", "thorough")
        self.assertEqual(R.lower_effort_stages(rows, UID, [A, A + 1, A + 2], order, "standard"), 1)
        self.assertEqual(R.lower_effort_stages(rows, UID, [A, A + 1, A + 2, A + 3], order, "thorough"), 3)
        self.assertEqual(R.lower_effort_stages(rows, UID, [A, A + 1, A + 2], order, "quick"), 0)
        self.assertNotIn("--effort", R.effort_line(0, 3, order, "quick"))

    def test_the_efforts_are_those_of_tools_lineup(self):
        from tools import lineup
        self.assertEqual(tuple(lineup.EFFORTS)[:2], ("quick", "standard"))
        self.assertIn(lineup.DEFAULT_EFFORT, lineup.EFFORTS)

    def test_options_after_the_dashes_reach_stage_pngs_unchanged(self):
        tail = ["--effort", "quick", "--place-when", "always", "--min-wins", "2", "--workers=4"]
        for cmd, head in (("plan", ["--plan", "--acct", "acct1"]), ("run", ["--acct", "acct1"])):
            code, _, _, calls = cli(cmd, "--acct", "acct1", "--next", "1", "--", *tail)
            self.assertEqual(code, 0)
            self.assertEqual(calls, [[str(A + 10), str(B + 3), *head, *tail]], cmd)

    def test_the_result_folders_are_listed_before_the_context_moves_the_work_folder(self):
        # frontier.load_context switches the work folder; lineup_dirs() then names one folder, not two (MEASURED)
        with tempfile.TemporaryDirectory() as before, tempfile.TemporaryDirectory() as after:
            write_result(before, A + 10)
            write_result(after, A + 11)
            state = {"switched": False}

            def load(args, err):
                state["switched"] = True
                return ctx()
            with mock.patch.object(F, "lineup_dirs", side_effect=lambda work=None: [after if state["switched"]
                                                                                    else before]) as dirs:
                for cmd in ("plan", "run"):
                    state["switched"] = False
                    code, out, _, calls = cli(cmd, "--acct", "acct1", load=load, folders=True)
                    self.assertEqual(code, 0)
                    self.assertEqual(stages_of(calls[0]), [A + 10], cmd)
                    self.assertNotIn("unreadable", out)
                state["switched"] = False
                code, out, _, _ = cli("report", "--acct", "acct1", load=load, folders=True)
                self.assertIn("stages in scope: 1 on 2 lines", out)
                self.assertEqual(dirs.call_count, 3)

    def test_an_unreadable_file_is_counted_and_its_stage_is_not_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_result(tmp, A + 10)
            write_result(tmp, A + 11, text='{"inputs": {"what_if": [], "account"')  # truncated: the stage's only file
            write_result(tmp, B + 3, text="")
            with mock.patch.object(F, "lineup_dirs", return_value=[tmp]):
                for cmd in ("plan", "run"):
                    code, out, _, calls = cli(cmd, "--acct", "acct1", folders=True)
                    self.assertEqual(code, 0)
                    self.assertEqual(stages_of(calls[0]), [A + 10], cmd)
                    self.assertIn("saved stages of the account: 1;", out)
                    self.assertIn("unreadable files: 2", out.splitlines())
                code, out, _, _ = cli("report", "--acct", "acct1", folders=True)
                self.assertEqual((code, out.splitlines()[-1]), (0, "unreadable files: 2"))

    def test_rerun_after_the_dashes_is_refused_in_plan_and_allowed_in_run(self):
        for tail in (["--rerun"], ["--effort", "quick", "--rerun"], ["--rer"]):
            code, _, err, calls = cli("plan", "--acct", "acct1", "--", *tail)
            self.assertEqual((code, calls), (2, []), tail)
            self.assertIn("--rerun", err)
        code, _, _, calls = cli("run", "--acct", "acct1", "--", "--rerun")
        self.assertEqual(code, 0)
        self.assertEqual(calls[0][-3:], ["--acct", "acct1", "--rerun"])

    def test_a_stage_or_an_account_after_the_dashes_is_refused(self):
        for tail in ([str(A + 8)], ["--top", "5", str(A + 8)], ["--acct", "acct2"], ["--uid", "5"], ["--no-such"]):
            for cmd in ("plan", "run"):
                code, _, _, calls = cli(cmd, "--acct", "acct1", "--", *tail)
                self.assertEqual((code, calls), (2, []), (cmd, tail))

    def test_report_takes_nothing_after_the_dashes(self):
        code, _, _, calls = cli("report", "--acct", "acct1", "--", "--effort", "quick")
        self.assertEqual((code, calls), (2, []))

    def test_the_captures_after_the_dashes_also_choose_the_login(self):
        seen = []

        def load(args, err):
            seen.append(args)
            return ctx()
        cli("plan", "--acct", "acct1", "--", "--captures", "/c1", "/c2", "--account-from", "none", load=load)
        cli("plan", "--acct", "acct1", load=load)
        self.assertEqual([(a.acct, a.uid, a.captures, a.account_from, a.season, a.when) for a in seen],
                         [("acct1", None, ["/c1", "/c2"], ["none"], F.SEASON, "now"),
                          ("acct1", None, None, None, F.SEASON, "now")])

    def test_no_context_exits_1_with_the_reason(self):
        def load(args, err):
            err("no stage.startBattleRound of the uid in the captures (account acct1): no template")
            return None
        for cmd in ("plan", "run", "report"):
            code, out, err, calls = cli(cmd, "--acct", "acct1", load=load)
            self.assertEqual((code, calls, out), (1, [], ""), cmd)
            self.assertIn("no template", err)

    def test_the_output_holds_no_uid_and_no_stage_id(self):
        docs = {s: timed([team([1, 2, 3, 4, 5], 3, 9, 30000)]) for s in (A + 10, B + 3)}
        rows = [entry(s) for s in sorted(SAVED)] + [entry(s, key="time", doc=d, file="t.json") for s, d in docs.items()]
        for argv in (("plan",), ("run",), ("report",), ("plan", "--lines", "2,9,11", "--next", "2"),
                     ("plan", "--lines", "7")):
            code, out, err, calls = cli(*argv, "--acct", "acct1", entries=rows + [entry(5)])
            text = out + err
            self.assertTrue(text.strip(), argv)
            self.assertNotIn(str(UID), text, argv)
            for digits in ("8200", "8300", "8900", "9100"):  # every Stage ID of the catalog starts with one of these
                self.assertNotIn(digits, text, argv)
            for c in calls:
                self.assertTrue(set(stages_of(c)) <= SAVED)


class RealContext(unittest.TestCase):
    """The command with `frontier.load_context` itself, the game's readers replaced: the exit codes it gives."""

    def setUp(self):
        from gamelab import paths
        from gamelab.sim import host
        from gamelab.server import codec
        from tools import accounts, check_stage, lineup, phase_buff, stage_lines
        user = SimpleNamespace(stages=[SimpleNamespace(season=F.SEASON, stageLineInfos=[
            SimpleNamespace(type=2, curStageID=A + 10, point=10)])])
        self.acc = {"data": SimpleNamespace(self=SimpleNamespace(players=[SimpleNamespace(buffs=[])])), "uid": UID,
                    "user": user, "user_ms": 1000, "note": "account acct1", "name": "acct1"}
        self.read = mock.Mock(return_value=self.acc)
        stack = contextlib.ExitStack()
        # load_context looks for captures in `afk-work/` beside the checkout, whatever GAMELAB_WORK_DIR says
        beside = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.captures = beside / paths.WORK_DIR_NAME / "captures" / "streams" / "one"
        self.captures.mkdir(parents=True)
        for target, value in ((paths, ("main_checkout", mock.Mock(return_value=beside / "afk-simulator"))),
                              (check_stage, ("_switch_to_hotupdate", mock.Mock())),
                              (host, ("available", mock.Mock(return_value=True))),
                              (host, ("pool", mock.Mock(return_value="pool"))),
                              (host, ("new_runtime", mock.Mock())), (host, ("load", mock.Mock())),
                              (codec, ("request_key", mock.Mock(return_value=b"k"))),
                              (accounts, ("read_account", self.read)),
                              (accounts.registry, ("load", mock.Mock(return_value={"acct1": UID}))),
                              (accounts.registry, ("settings", mock.Mock(return_value={}))),
                              (accounts.registry, ("require_adopted", mock.Mock())),
                              (lineup, ("play_account", mock.Mock(return_value=(self.acc["data"], {})))),
                              (lineup, ("account_info", mock.Mock(return_value={"state": "st"}))),
                              (lineup, ("pack_hash", mock.Mock(return_value="pk"))),
                              (stage_lines, ("load_catalog", mock.Mock(return_value=CATALOG))),
                              (phase_buff, ("load_config", mock.Mock(return_value={"phases": []}))),
                              (phase_buff, ("phase_at", mock.Mock(return_value={"phase": 3})))):
            stack.enter_context(mock.patch.object(target, *value))
        self.addCleanup(stack.close)

    def test_the_selection_comes_from_the_login(self):
        code, out, _, calls = cli("run", "--acct", "acct1", load=F.load_context)
        self.assertEqual(code, 0)
        self.assertEqual(self.read.call_args.args[0], [self.captures])
        self.assertEqual(self.read.call_args.kwargs["acct"], "acct1")
        self.assertEqual(stages_of(calls[0]), [A + 10, A + 11, A + 13])  # line 3 is not in this login
        self.assertIn("passed, left as they are: 2; not passed: 10 (lines in progress: 3; other lines: 7, not run)", out)

    def test_an_unknown_account_exits_2_through_the_registry(self):
        from gamelab import accounts as registry
        self.read.side_effect = registry.AccountError("no login of account zz in the captures")
        for cmd in ("plan", "run", "report"):
            code, out, err, calls = cli(cmd, "--acct", "zz", load=F.load_context)
            self.assertEqual((code, calls, out), (2, [], ""), cmd)
            self.assertIn("no login of account zz", err)

    def test_no_login_exits_1(self):
        self.read.side_effect = ValueError("no login")
        code, _, err, calls = cli("plan", "--acct", "acct1", load=F.load_context)
        self.assertEqual((code, calls), (1, []))
        self.assertIn("need a login reply", err)

    def test_no_template_exits_1(self):
        self.acc["data"] = None
        code, _, err, calls = cli("run", "--acct", "acct1", load=F.load_context)
        self.assertEqual((code, calls), (1, []))
        self.assertIn("no template", err)
        self.assertNotIn(str(UID), err)

    def test_a_name_that_is_no_account_name_exits_2(self):
        code, _, _, calls = cli("plan", "--acct", "Not A Name", load=F.load_context)
        self.assertEqual((code, calls), (2, []))
        self.read.assert_not_called()


def team(heroes, wins, damage, ms=None, seeds=3):
    r = {"team": list(heroes), "wins": wins, "seeds": seeds, "damage": damage}
    if ms is not None:
        r["ms"] = ms
    return r


def timed(ranking, placed=(), artifacts=()):
    return {"ranking": list(ranking), "placed": list(placed), "artifacts": list(artifacts)}


def art(heroes, *rows):
    """The artifact phase of a placed order: rows of (artifact id, wins, damage, ms)."""
    return {"order": list(heroes), "ranking": [{"artifact": a, "level": 1, "wins": w, "seeds": 3, "damage": d, "ms": ms}
                                               for a, w, d, ms in rows]}


def placed(heroes, wins, damage, ms, slots, cases=None, **more):
    p = {"team": list(heroes), "order": list(heroes), "wins": wins, "damage": damage, "ms": ms,
         "slots": None if slots is None else list(slots),
         **more}
    if cases is not None:
        p["twin_cases"] = cases
    return p


def case(between, placements, slots=None, wins=0, damage=0, ms=0):
    return {"between": between, "placements": placements, "start": slots, "wins": wins, "damage": damage, "ms": ms,
            "slots": slots}


T1, T2, T3, TW = [1, 2, 3, 4, 5], [1, 2, 3, 4, 6], [1, 2, 3, 4, 7], [84, 2, 3, 4, 5]


class Report(unittest.TestCase):
    def test_no_timed_file_prints_zeros_and_exits_0(self):
        code, out, _, calls = cli("report", "--acct", "acct1")
        self.assertEqual((code, calls), (0, []))
        self.assertEqual(out.splitlines(), [
            "stages in scope: 5 on 2 lines (lines in progress)",
            "with a result under the time key: 0 of 5; with a winner: 0; won on every seed: 0",
            "fastest winner differs from the team with the most damage on 0 of 0 stages with two or more teams "
            "winning every seed; median seconds saved a battle: -"])

    def test_counts(self):
        docs = {
            # fastest (T2, 20 s a battle) is not the team with the most damage (T1, 30 s): 10 s saved
            A + 10: timed([team(T1, 3, 900, 90000), team(T2, 3, 500, 60000), team(T3, 2, 999, 10000)]),
            # the team with the most damage is also the fastest
            A + 11: timed([team(T1, 3, 900, 60000), team(T2, 3, 500, 90000)]),
            # one team wins every seed: not among the stages compared
            A + 13: timed([team(T1, 3, 900, 60000), team(T2, 1, 500, 9000)]),
            # a winner, none on every seed
            B + 3: timed([team(T1, 2, 900, 60000), team(T2, 0, 500, 0)]),
            # no winner
            B + 4: timed([team(T1, 0, 900, 0)]),
        }
        rep = R.report_counts(sorted(docs), docs)
        self.assertEqual((rep["stages"], rep["timed"], rep["winner"], rep["all_seeds"], rep["multi"], rep["differ"],
                          rep["median"], rep["twin_stages"]), (5, 5, 4, 3, 2, 1, 10.0, 0))

    def test_a_placed_row_replaces_its_ranking_row(self):
        # on the template's squares T1 is the slower team; placed, it is the faster one, with less damage
        doc = timed([team(T1, 3, 900, 90000), team(T2, 3, 500, 60000)], [placed(T1, 3, 400, 30000, [1, 2, 3, 4, 5])])
        rep = R.report_counts([A], {A: doc})
        self.assertEqual((rep["multi"], rep["differ"], rep["median"]), (1, 1, 10.0))

    def test_the_median_and_rows_without_ms(self):
        docs = {A: timed([team(T1, 3, 900, 90000), team(T2, 3, 500, 60000)]),  # 10 s
                A + 1: timed([team(T1, 3, 900, 150000), team(T2, 3, 500, 60000)]),  # 30 s
                A + 2: timed([team(T1, 3, 900, 66000), team(T2, 3, 500, 60000)]),  # 2 s
                # a file under the time key whose winning rows carry no time is not a document of that key
                A + 3: timed([team(T1, 3, 900), team(T2, 3, 500)])}
        rep = R.report_counts(sorted(docs), docs)
        self.assertEqual((rep["timed"], rep["malformed"], rep["all_seeds"], rep["multi"], rep["differ"], rep["median"]),
                         (3, 1, 3, 3, 3, 10.0))

    def test_a_team_that_wins_every_seed_only_with_an_artifact_counts_in_both(self):
        # T2 wins 2 of 3 on its squares and 3 of 3 with artifact 8002: with T1 that is two teams winning every seed
        two = timed([team(T1, 3, 900, 90000), team(T2, 2, 500, 40000)], [placed(T2, 2, 500, 40000, [1, 2, 3, 4, 5])],
                    [art(T2, (8001, 2, 700, 30000), (8002, 3, 600, 60000))])
        rep = R.report_counts([A], {A: two})
        self.assertEqual((rep["winner"], rep["all_seeds"], rep["multi"], rep["differ"], rep["median"]),
                         (1, 1, 1, 1, 10.0))
        # the only team wins every seed only with the artifact: won on every seed, and one team is not two
        one = timed([team(T2, 2, 500, 40000)], [placed(T2, 2, 500, 40000, [1, 2, 3, 4, 5])],
                    [art(T2, (8001, 3, 700, 90000), (8002, 3, 600, 60000))])
        rep = R.report_counts([A], {A: one})
        self.assertEqual((rep["winner"], rep["all_seeds"], rep["multi"], rep["differ"]), (1, 1, 0, 0))
        # no win but with the artifact: a winner, not on every seed
        some = timed([team(T2, 0, 500, 0)], [placed(T2, 0, 500, 0, [1, 2, 3, 4, 5])], [art(T2, (8001, 1, 700, 30000))])
        rep = R.report_counts([A], {A: some})
        self.assertEqual((rep["winner"], rep["all_seeds"], rep["multi"]), (1, 0, 0))
        # the artifact rows of another order are not this team's
        other = timed([team(T1, 3, 900, 90000), team(T2, 2, 500, 40000)], [placed(T2, 2, 500, 40000, [1, 2, 3, 4, 5])],
                      [art(T3, (8002, 3, 600, 60000))])
        self.assertEqual(R.report_counts([A], {A: other})["multi"], 0)

    def test_the_counts_agree_with_the_sites_reader(self):
        from gamelab.web.data import winners
        doc = timed([team(T1, 2, 900, 90000), team(T2, 2, 500, 40000), team(T3, 0, 1, 0)],
                    [placed(T2, 2, 500, 40000, [1, 2, 3, 4, 5])], [art(T2, (8001, 2, 400, 30000), (8002, 3, 600, 60000))])
        rep = R.report_counts([A], {A: doc})
        win = winners(doc, 1)
        self.assertEqual((rep["winner"], rep["all_seeds"]),
                         (int(bool(win)), int(any(w["wins"] == w["seeds"] for w in win))))
        self.assertEqual((rep["winner"], rep["all_seeds"]), (1, 1))

    def test_equal_times_do_not_differ(self):
        doc = timed([team(T1, 3, 900, 60000), team(T2, 3, 500, 60000)])
        rep = R.report_counts([A], {A: doc})
        self.assertEqual((rep["multi"], rep["differ"], rep["median"]), (1, 0, None))

    def test_a_document_that_cannot_be_read_is_counted_apart(self):
        rep = R.report_counts([A, A + 1], {A: {"placed": []}, A + 1: timed([team(T1, 3, 9, 1000)])})
        self.assertEqual((rep["timed"], rep["malformed"], rep["winner"]), (1, 1, 1))
        self.assertIn("could not be read", "\n".join(R.report_lines(R.select(PROGRESS, CATALOG, 3, SAVED), rep)))

    def test_twin_cases(self):
        s1, s2, s3 = [1, 2, 3, 4, 5], [2, 1, 3, 4, 5], [9, 8, 7, 6, 5]
        docs = {
            # the twins team is the best, on the squares of its one-between case
            A: timed([team(TW, 3, 900, 60000), team(T1, 2, 800, 50000)],
                     [placed(TW, 3, 950, 45000, s1, [case(1, 26, s1, 3, 950, 45000), case(2, 16, s2, 3, 700, 80000),
                                                     case(3, 0)])]),
            # the twins team stands on the squares of its two-between case; the team without the twins is the best
            A + 1: timed([team(T1, 3, 900, 60000), team(TW, 2, 800, 50000)],
                         [placed(TW, 2, 850, 40000, s2, [case(1, 26, s1, 1, 300, 20000), case(2, 16, s2, 2, 850, 40000),
                                                         case(3, 0)]),
                          placed(T1, 3, 990, 55000, s3, without_twins=True)]),
            # the best placement came from another start than the cases
            A + 2: timed([team(TW, 3, 900, 60000)],
                         [placed(TW, 3, 950, 45000, s3, [case(1, 26, s1, 3, 800, 50000), case(2, 16, s2, 2, 1, 1),
                                                         case(3, 0)])]),
            # no row with cases: not a twin stage
            A + 3: timed([team(T1, 3, 900, 60000)], [placed(T1, 3, 950, 45000, s1)]),
        }
        rep = R.report_counts(sorted(docs), docs, {84})
        self.assertEqual((rep["twin_stages"], rep["cases"], rep["no_twins"]), (3, {0: 1, 1: 1, 2: 1}, 1))
        line = R.report_lines(R.select(PROGRESS, CATALOG, 3, SAVED), rep)[-1]
        self.assertEqual(line, "twin cases on 3 stages; the best twins team stands on the squares of: one between 1, "
                               "two between 1, three between 0, none of the cases 1; the best team has no twins on 1")

    def test_a_case_with_no_placement_is_never_the_best(self):
        doc = timed([team(TW, 0, 9, 0)], [placed(TW, 0, 9, 0, None, [case(1, 0), case(2, 0), case(3, 0)])])
        rep = R.report_counts([A], {A: doc}, {84})
        self.assertEqual((rep["twin_stages"], rep["cases"]), (1, {0: 1}))

    def test_the_newest_timed_file_of_the_account_decides(self):
        old, new = timed([team(T1, 0, 9, 0)]), timed([team(T1, 3, 9, 30000)])
        rows = [entry(A + 10, doc=new),  # not under the time key
                entry(A + 10, key="time", doc=new, mtime=5, file="b.json"),
                entry(A + 10, key="time", doc=old, mtime=9, file="a.json"),
                entry(A + 11, key="time", doc=new, mtime=5, file="a.json"),
                entry(A + 11, key="time", doc=old, mtime=5, file="b.json"),  # same time: the later name
                entry(A + 13, key="time", doc=new, uid=OTHER),
                entry(A + 13, key="time", doc=new, what_if=["x"]),
                entry(A + 9, key="time", doc=new)]  # a passed stage: not in scope
        got = R.timed_docs(rows, UID, [A + 10, A + 11, A + 13])
        self.assertEqual(got, {A + 10: old, A + 11: old})
        code, out, _, _ = cli("report", "--acct", "acct1", entries=rows + [entry(A + 13), entry(B + 3, key="time", doc=new)])
        self.assertEqual(code, 0)
        self.assertIn("stages in scope: 4 on 2 lines", out)  # A+10, A+11, A+13 and B+3 are saved and not passed
        self.assertIn("with a result under the time key: 3 of 4; with a winner: 1; won on every seed: 1", out)

    def test_report_follows_lines_and_next(self):
        new = timed([team(T1, 3, 9, 30000)])
        rows = [entry(s) for s in sorted(SAVED)] + [entry(s, key="time", doc=new, file="t.json") for s in (A + 10, C + 5)]
        code, out, _, _ = cli("report", "--acct", "acct1", "--lines", "9", "--next", "1", entries=rows)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[:2], ["stages in scope: 1 on 1 lines (lines named by --lines)",
                                                "with a result under the time key: 1 of 1; with a winner: 1; won on "
                                                "every seed: 1"])


class ReadEntries(unittest.TestCase):
    def test_each_row_carries_its_files_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, stage, t in (("a.json", A, 100), ("b.json", A + 1, 200)):
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    json.dump({"inputs": {"key": "time"}, "stages": {str(stage): {"ranking": []}}}, f)
                os.utime(path, (t, t))
            rows, unreadable = R.read_entries([tmp])
        self.assertEqual(unreadable, 0)
        self.assertEqual([(r["file"], r["stage"], r["mtime"] // 10 ** 9) for r in rows],
                         [("a.json", A, 100), ("b.json", A + 1, 200)])


if __name__ == "__main__":
    unittest.main()
