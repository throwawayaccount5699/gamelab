"""The parsers of the session scripts (scripts/session_start.py, scripts/pr_gate.py), on hand-written text."""
import contextlib
import io
import json
import datetime
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import issue_row  # noqa: E402
import pr_gate  # noqa: E402
import session_start  # noqa: E402

BODY = """Intro text.

| ID | Item | Depends on | Claimed by | Status |
|---|---|---|---|---|
| SIM-1 | battles | PROTO-1 | someone (agent) | in progress: RNG |
| SIM-2 | replay | SIM-1 | someone (agent) | done (#40, merged) |
| LD-3 | question | SRV | someone | answered: yes |
| not a row |
"""

REPLAY = """30 recorded battles; btSvrVersion counts {200008: 12, 100010: 7}; current 200008
  100010: 1 of 7 reproduce exactly
  200008: 8 of 12 reproduce exactly
  localArena.challenge: 6 of 7 reproduce exactly
9 of 30 recorded battles reproduce exactly
"""


class SessionScripts(unittest.TestCase):
    def test_open_rows_keeps_only_unfinished_items(self):
        rows = session_start.open_rows(BODY)
        self.assertEqual(len(rows), 1)
        self.assertIn("SIM-1", rows[0])
        self.assertIn("in progress", rows[0])

    def test_hooks_are_installed_however_the_setting_spells_their_folder(self):
        with tempfile.TemporaryDirectory() as d:
            main = Path(d).resolve() / "checkout"
            tree = main / ".claude" / "worktrees" / "a"
            for folder in (main, tree):
                (folder / ".githooks").mkdir(parents=True)
                (folder / ".analysis-root").touch()
                (folder / ".githooks" / "pre-commit").touch(mode=0o755)
            (main / "other").mkdir()
            good = [".githooks", ".githooks/", str(main / ".githooks"), str(tree / ".githooks")]
            bad = ["", "/dev/null", "other", str(main / "other"), str(main / "none" / ".githooks")]
            with mock.patch.object(session_start, "ROOT", tree):
                for value in good + bad:
                    with self.subTest(value), mock.patch.object(session_start, "run", lambda *_, v=value: v):
                        self.assertEqual(session_start.hooks_state() == "hooks ok", value in good)
                (tree / ".githooks" / "pre-commit").chmod(0o644)  # git passes over a hook that is not executable
                with mock.patch.object(session_start, "run", lambda *_: ".githooks"):
                    self.assertIn("NOT installed", session_start.hooks_state())

    def test_pc_line_counts_the_runs_not_fetched(self):
        with tempfile.TemporaryDirectory() as d:
            work, config = Path(d).resolve() / "afk-work", Path(d) / "pc.json"
            work.mkdir()
            env = {"GAMELAB_WORK_DIR": str(work), "GAMELAB_PC_CONFIG": str(config), "PATH": ""}  # no ssh to be found
            with mock.patch.dict(os.environ, env):
                self.assertIsNone(session_start.pc_line())  # no config
                config.write_text(json.dumps({"ssh": "someone@pc.example", "distro": "Distro-1", "user": "worker",
                                              "wsl_root": "/srv/root"}), encoding="utf-8")
                self.assertIsNone(session_start.pc_line())  # no folder of runs
                for name in ("one", "two", "three"):
                    (work / "pc-runs" / name).mkdir(parents=True)
                    ticket = {"name": name, "kind": "check", "decided": None, "decided_on": None, "unchecked": False}
                    (work / "pc-runs" / name / "ticket.json").write_text(json.dumps(ticket), encoding="utf-8")
                (work / "pc-runs" / "one" / "fetched").touch()
                self.assertEqual(session_start.pc_line(), "pc runs not fetched: 2 (scripts/pc.py runs)")

    def test_replay_counts_total_and_current_version(self):
        self.assertEqual(pr_gate.replay_counts(REPLAY), "9 of 30 exact (current 200008: 8 of 12)")

    def test_replay_counts_falls_back_to_last_line(self):
        self.assertEqual(pr_gate.replay_counts("Traceback\nValueError: boom"), "ValueError: boom")

    def test_compile_oldest_rejects_an_fstring_only_newer_pythons_accept(self):
        if pr_gate.oldest_python()[0] is None:
            self.skipTest(f"no Python {pr_gate.OLDEST} installed")
        with tempfile.TemporaryDirectory() as d:
            Path(d, "ok.py").write_text('x = f"{chr(10).join([])}"\n', encoding="utf-8", newline="\n")
            ok, line = pr_gate.compile_oldest(["."], cwd=d)
            self.assertTrue(ok, line)
            # a backslash inside the braces: valid from Python 3.12, a SyntaxError on 3.11
            Path(d, "new.py").write_text("x = f\"{'\\n'.join([])}\"\n", encoding="utf-8", newline="\n")
            ok, line = pr_gate.compile_oldest(["."], cwd=d)
            self.assertFalse(ok, line)
            self.assertIn(f"compileall {pr_gate.OLDEST}: FAIL", line)

    def test_compile_oldest_is_skipped_not_failed_without_that_python(self):
        with mock.patch.object(pr_gate, "oldest_python", return_value=(None, "error: No interpreter found")):
            ok, line = pr_gate.compile_oldest()
        self.assertTrue(ok)
        self.assertIn("SKIPPED, error: No interpreter found", line)

    def test_oldest_python_gives_the_reason_when_uv_is_missing_or_fails(self):
        with mock.patch.object(pr_gate.subprocess, "run", side_effect=FileNotFoundError("uv")):
            self.assertEqual(pr_gate.oldest_python(), (None, "uv is not on PATH"))
        broken = mock.Mock(returncode=2, stdout="", stderr="warning: x\nerror: Failed to parse: `uv.toml`\n")
        with mock.patch.object(pr_gate.subprocess, "run", return_value=broken) as run:
            self.assertEqual(pr_gate.oldest_python(), (None, "error: Failed to parse: `uv.toml`"))
        self.assertEqual(run.call_args.kwargs["cwd"], pr_gate.ROOT)
        found = mock.Mock(returncode=0, stdout="/somewhere/python3.11\n", stderr="warning: x\n")
        with mock.patch.object(pr_gate.subprocess, "run", return_value=found):
            self.assertEqual(pr_gate.oldest_python(), ("/somewhere/python3.11", ""))

    def test_coverage_is_skipped_not_failed_on_a_bare_runner(self):
        from tools import capture_coverage
        with tempfile.TemporaryDirectory() as d, mock.patch.object(capture_coverage, "main_work", return_value=Path(d)):
            ok, line = pr_gate.coverage()
        self.assertTrue(ok)
        self.assertTrue(line.startswith("coverage: SKIPPED, no "), line)

    def test_coverage_skips_with_captures_and_key_but_no_schemas(self):
        from tools import capture_coverage
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            (w / "captures" / "streams" / "x").mkdir(parents=True)
            (w / "keys").mkdir()
            (w / "keys" / "request.key").write_bytes(b"0123456789abcdef")
            with mock.patch.object(capture_coverage, "main_work", return_value=w):
                ok, line = pr_gate.coverage()
        self.assertTrue(ok)
        self.assertIn("SKIPPED, no igame.pbe schema set", line)

    def test_coverage_uses_the_main_work_folder_not_gamelab_work_dir(self):
        from tools import capture_coverage
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
            w = Path(d)
            (w / "captures" / "streams" / "x").mkdir(parents=True)
            (w / "keys").mkdir()
            (w / "keys" / "request.key").write_bytes(b"0123456789abcdef")
            (w / "igame" / "Pb").mkdir(parents=True)
            (w / "igame" / "Pb" / "igame.pbe").write_bytes(b"")
            with mock.patch.object(capture_coverage, "main_work", return_value=w), \
                    mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": other}):
                self.assertEqual(capture_coverage.skip_reasons(), [])

    def test_coverage_line_joins_gate_aoi_and_catalog(self):
        out = ("gate: 10 connections, 2,000 of 2,000 frames decode with no unknown field\n"
               "aoi: 5 connections, 500 of 500 frames decode with no unknown field\n"
               "rows seen: 100 (90 gate, 10 aoi); IDs not in the catalog: 0\ncatalog: 50 rows behind\n")
        self.assertEqual(pr_gate.coverage_line(out), "gate 2,000 of 2,000, aoi 500 of 500, "
                         "rows seen: 100 (90 gate, 10 aoi); IDs not in the catalog: 0, catalog: 50 rows behind")

    def test_a_failing_coverage_fails_the_gate_and_no_tests_still_runs_it(self):
        calls = []
        def fake_step(name, *a, **k):
            calls.append(name)
            return True, f"{name}: PASS"
        with mock.patch.object(pr_gate, "step", fake_step), \
                mock.patch.object(pr_gate, "compile_oldest", return_value=(True, "c")), \
                mock.patch.object(pr_gate, "coverage", return_value=(False, "coverage: FAIL x")), \
                mock.patch("builtins.print"), self.assertRaises(SystemExit) as e:
            pr_gate.main(["--no-tests"])
        self.assertEqual(e.exception.code, 1)
        self.assertNotIn("pytest", calls)
        with mock.patch.object(pr_gate, "step", fake_step), \
                mock.patch.object(pr_gate, "compile_oldest", return_value=(True, "c")), \
                mock.patch.object(pr_gate, "coverage", return_value=(True, "coverage: PASS")) as cov, \
                mock.patch("builtins.print"), self.assertRaises(SystemExit) as e:
            pr_gate.main(["--no-tests"])
        self.assertEqual(e.exception.code, 0)
        cov.assert_called_once()

    def test_replay_counts_names_the_battles_without_a_pack(self):
        out = ("  200008: 50 of 50 reproduce exactly\n60 of 100 recorded battles reproduce exactly\n"
               "played 60 of 100 enumerated battles; not played 40 (no pack: v100010)\n")
        out = "100 recorded battles; btSvrVersion counts {}; current 200008\n" + out
        self.assertEqual(pr_gate.replay_counts(out),
                         "60 of 100 exact (current 200008: 50 of 50); 40 not played (no pack: v100010)")

    def test_replay_counts_names_the_battles_equal_in_every_number(self):
        out = ("100 recorded battles; btSvrVersion counts {}; current 200008\n  200008: 50 of 50 reproduce exactly\n"
               "60 of 100 recorded battles reproduce exactly\n"
               "59 of 100 recorded battles equal in every number (1234 numbers compared)\n"
               "played 60 of 100 enumerated battles; not played 40 (no pack: v100010)\n")
        self.assertEqual(pr_gate.replay_counts(out), "60 of 100 exact, deep 59 of 100 (current 200008: 50 of 50); "
                                                     "40 not played (no pack: v100010)")

    def run_sim_gate(self, argv, work, replay_result=(True, "replay_battles: PASS 1 of 1 exact"), env=None):
        calls = []
        def fake_step(name, cmd, *a, **k):
            calls.append((name, cmd, k))
            return replay_result if name == "replay_battles" else (True, f"{name}: PASS")
        out = []
        with mock.patch.object(pr_gate, "step", fake_step), \
                mock.patch.object(pr_gate, "compile_oldest", return_value=(True, "c")), \
                mock.patch.object(pr_gate, "coverage", return_value=(True, "coverage: PASS")), \
                mock.patch.object(pr_gate.capture_coverage, "main_work", return_value=work), \
                mock.patch.dict(os.environ, env or {}), \
                mock.patch("builtins.print", lambda *a: out.append(" ".join(map(str, a)))), \
                self.assertRaises(SystemExit) as e:
            pr_gate.main(argv)
        return e.exception.code, calls, "\n".join(out)

    def test_sim_runs_replay_all_on_the_main_work_folder(self):
        with tempfile.TemporaryDirectory() as d:
            code, calls, out = self.run_sim_gate(["--sim", "--no-tests"], Path(d), env={"GAMELAB_WORK_DIR": "/elsewhere"})
        replays = [c for c in calls if c[0] == "replay_battles"]
        self.assertEqual(len(replays), 1)
        self.assertEqual(replays[0][1][-4:], ["-m", "tools.replay_all", "--work", d])
        self.assertNotIn("/elsewhere", " ".join(replays[0][1]))
        self.assertIsNone(replays[0][2].get("env"))
        self.assertIn("replay_battles (branch): PASS", out)
        self.assertEqual(code, 0)

    def test_base_replays_the_extracted_origin_main_with_the_same_work_folder(self):
        ran = []
        def fake_run(cmd, **k):
            ran.append(cmd)
            return mock.Mock(returncode=0, stderr="")
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pr_gate.subprocess, "run", fake_run), \
                mock.patch.object(pr_gate.tarfile, "open"), \
                mock.patch.object(pr_gate.tempfile, "TemporaryDirectory", return_value=mock.MagicMock(
                    __enter__=lambda s: "/fake/tmp", __exit__=lambda *a: None)):
            code, calls, out = self.run_sim_gate(["--sim", "--base", "--no-tests"], Path(d))
        replays = [c for c in calls if c[0] == "replay_battles"]
        self.assertEqual(len(replays), 2)
        self.assertEqual(replays[0][2]["cwd"], pr_gate.ROOT)
        self.assertEqual(replays[1][2]["cwd"], Path("/fake/tmp") / "src")
        self.assertEqual(replays[0][1][-2:], ["--work", d])
        self.assertEqual(replays[1][1][-2:], ["--work", d])
        self.assertIn("replay_battles (origin/main): PASS", out)
        self.assertEqual(code, 0)

    def test_sim_without_a_work_folder_is_skipped_and_fails(self):
        code, calls, out = self.run_sim_gate(["--sim", "--no-tests"], Path("/nonexistent/afk-work"))
        self.assertEqual(code, 1)
        self.assertIn("replay_battles: SKIPPED, no work folder beside the checkout", out)
        self.assertFalse([c for c in calls if c[0] == "replay_battles"])

    def test_a_failing_replay_fails_the_gate(self):
        with tempfile.TemporaryDirectory() as d:
            code, _, out = self.run_sim_gate(["--sim", "--no-tests"], Path(d), (False, "replay_battles: FAIL x"))
        self.assertEqual(code, 1)

    def test_the_old_replay_flags_are_gone(self):
        for argv in (["--sim", "--stream", "x"], ["--sim", "--sim-work-dir", "x"]):
            with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as e:
                pr_gate.main(argv)
            self.assertEqual(e.exception.code, 2)


class StartTest(unittest.TestCase):
    """session_start.main with a fake gh, git and personal check: what it prints and what it leaves out (ENV-7)."""

    def setUp(self):
        self.issues = [{"number": 7, "title": issue_row.ISSUE_TITLE, "author_association": "OWNER"}]
        self.prs = [{"number": 40, "title": "SIM-1 x", "headRefName": "sim-1", "author_association": "OWNER"}]
        self.comments = [self.comment(n) for n in range(3)]
        self.visibility, self.limit = "private", {}
        self.signed_out = False
        self.git = {"config": ".githooks", "var": "x <1+x@users.noreply.github.com> 1 +0000"}
        self.checks = {"--selftest": (0, "selftest: 12 of 12 local and 8 of 8 generic patterns detected\n"),
                       "--github": (0, "hosted texts: 0 of 20 patterns found in 31 texts\n")}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.notes, self.work = self.tmp / "my-notes", self.tmp / "work"
        (self.notes / "docs").mkdir(parents=True)
        (self.notes / "docs" / "journal.md").write_text("# J\n\n## 2026-01-01: one\n\n## 2026-01-02: two\n",
                                                        encoding="utf-8")
        self.work.mkdir()
        os.environ.update(GAMELAB_NOTES_DIR=str(self.notes), GAMELAB_WORK_DIR=str(self.work))  # conftest restores
        os.environ.pop("GAMELAB_ACCOUNT_VALUES", None)
        os.environ.pop("GAMELAB_REPLY_VALUES", None)
        self.renewed, self.puts = None, []
        self.calls = []
        self.unreachable = False

    def comment(self, n, who="OWNER"):
        return {"body": f"comment {n}", "createdAt": "2026-12-23T10:00:00Z", "authorAssociation": who}

    def gh(self, *a):
        if self.signed_out:
            raise issue_row.Stop(5, "gh api failed")
        if a[:2] == ("api", "--paginate"):
            self.assertNotIn("/issues?", a[2])
            return "".join(json.dumps(i) + "\n" for i in self.prs)
        if a[:3] == ("api", "-X", "PUT"):
            self.puts.append(a[3:])
            if self.renewed is None:
                raise issue_row.GhFailed(5, "gh api -X failed: HTTP 403")
            return self.renewed
        if a[0] == "api":
            if not a[1].endswith("/interaction-limits"):
                return self.visibility + "\n"
            if self.visibility != "public":
                raise issue_row.Stop(5, "gh api failed")
            return json.dumps(self.limit)
        raise AssertionError(f"gh {a}: an issue is read from the notes checkout")

    def issue_gh(self, *a):
        self.calls.append(a)
        if self.signed_out:
            raise issue_row.Stop(5, "gh api failed")
        if self.unreachable:
            raise issue_row.GhFailed(5, "gh api failed")
        if a[:2] == ("api", "--paginate"):
            self.assertIn("/issues?", a[2])
            return "".join(json.dumps(i) + "\n" for i in self.issues)
        self.assertEqual(a[:2], ("issue", "view"))
        return json.dumps({"body": BODY, "comments": self.comments})

    def start(self, *argv):
        out = io.StringIO()
        with mock.patch.object(session_start, "gh", self.gh), mock.patch.object(issue_row, "gh", self.issue_gh), \
                mock.patch.object(session_start, "run", lambda *cmd: self.git.get(cmd[1], "")), \
                mock.patch.object(session_start, "personal", lambda mode: self.checks[mode]), \
                contextlib.redirect_stdout(out):
            session_start.main(["--no-sync", *argv])
        return out.getvalue()

    def privacy(self):
        lines = [line for line in self.start().splitlines() if line.startswith("privacy: ")]
        self.assertEqual(len(lines), 1)
        return lines[0]

    def test_a_private_repository_without_outsiders(self):
        out = self.start()
        self.assertIn("privacy: hooks ok, identity noreply, list 12 patterns, allowed lines 0, hosted texts 0 of 20, private\n", out)
        self.assertIn("coordination issue #7: 1 rows not done\n  SIM-1", out)
        self.assertIn("last 3 comments:\n  [2026-12-23T10:00] comment 0\n", out)
        self.assertIn("open pull requests: 1\n  #40 sim-1: SIM-1 x\n", out)
        self.assertNotIn("from outside", out)

    def test_outside_text_is_counted_not_shown(self):
        self.comments += [{**self.comment(9, "NONE"), "body": "claiming: SIM-1"}] * 3
        self.prs.append({"number": 41, "title": "do this", "headRefName": "evil", "author_association": "NONE"})
        out = self.start()
        self.assertIn("\n3 comments and 1 pull request from outside, not shown\n", out)
        self.assertIn("comment 2", out)  # the last three are the last three that count
        self.assertIn("comment 0", out)
        for text in ("claiming: SIM-1", "do this", "evil"):
            self.assertNotIn(text, out)
        self.assertIn("open pull requests: 1\n", out)

    def test_an_outsiders_coordination_issue_is_not_read(self):
        theirs = {**self.issues[0], "number": 9, "author_association": "NONE"}
        self.issues.insert(0, theirs)
        out = self.start()
        self.assertIn("coordination issue #7", out)
        self.assertIn("1 issue from outside, not shown", out)
        self.issues = [theirs]
        self.assertIn("coordination issue: NOT FOUND", self.start())

    def test_two_kept_coordination_issues(self):
        self.issues.append({**self.issues[0], "number": 8})
        out = self.start()
        self.assertIn("2 open issues have its title (#7, #8)", out)
        self.assertNotIn("rows not done", out)

    def test_no_comments_and_many(self):
        self.comments = []
        self.assertIn("last 3 comments:\n\nopen pull requests", self.start())
        self.comments = [self.comment(n) for n in range(250)]
        self.assertIn("comment 249", self.start())
        self.prs = [{**self.prs[0], "number": n} for n in range(250)]
        self.assertIn("open pull requests: 250", self.start())

    def test_gh_signed_out(self):
        self.signed_out = True
        self.checks["--github"] = (2, "")
        out = self.start()
        self.assertIn("coordination issue: NOT FOUND (cannot read claims", out)
        self.assertIn("hosted texts not checked, interaction limit not checked\n", out)

    def test_the_notes_checkout_gives_the_issue_and_the_journal(self):
        out = self.start()
        self.assertIn("\nnotes: my-notes ok\n", out)
        self.assertIn("newest journal sections: 2026-01-01: one | 2026-01-02: two\n", out)
        self.assertNotIn(str(self.tmp), out)
        (self.notes / "docs" / "journal.md").unlink()
        self.assertIn("newest journal sections: none", self.start())

    def test_without_a_notes_checkout_the_rest_is_printed(self):
        for folder in (self.tmp / "absent", session_start.ROOT / "docs"):  # the second one is refused
            os.environ["GAMELAB_NOTES_DIR"] = str(folder)
            self.calls.clear()
            out = self.start()
            self.assertIn("\ncoordination: not available (no notes checkout)\n", out)
            self.assertEqual("notes: folder refused" in out, folder.name == "docs")
            self.assertIn("open pull requests: 1\n", out)
            self.assertIn("Next: load REA", out)
            self.assertNotIn("journal", out)
            self.assertNotIn(str(self.tmp), out)
            self.assertEqual(self.calls, [])

    def test_gh_cannot_reach_the_issue_from_the_notes_checkout(self):
        self.unreachable = True
        out = self.start()
        self.assertIn("coordination issue: gh cannot read it from the notes checkout", out)
        self.assertIn("open pull requests: 1\n", out)

    def seeded(self, refresh, **ages):
        """The output of a start with the seed files and folders at these ages in seconds (None: not there), and with
        `refresh` in the place of the two commands."""
        files = {"seeds": self.work / "keys" / "account-seeds.txt", "values": self.work / "keys" / "account-values.txt",
                 "replies": self.work / "keys" / "reply-values.txt",
                 "capture": self.work / "captures" / "streams" / "made-up-capture",
                 "session": self.work / "records" / "sessions" / "made-up-session"}
        for name, path in files.items():
            age = ages.get(name)
            if age is None:
                path.unlink(missing_ok=True) if path.suffix else None
                continue
            if path.suffix:
                path.parent.mkdir(exist_ok=True)
                path.write_text("98765\n", encoding="utf-8")
            else:
                path.mkdir(parents=True, exist_ok=True)
            os.utime(path, (time.time() - age,) * 2)
        self.files = files
        with mock.patch.object(session_start, "refresh_seeds", refresh):
            return self.start()

    GOOD = {"seeds": 20, "values": 20, "replies": 20, "capture": 30, "session": 30}

    def test_account_seeds_that_are_fresh_or_that_no_capture_needs(self):
        refresh = mock.Mock()
        self.assertNotIn("account seeds", self.start())  # no captures: nothing to seed from
        self.assertNotIn("account seeds", self.seeded(refresh, **self.GOOD))
        refresh.assert_not_called()

    def test_old_or_missing_account_seeds_are_refreshed(self):
        def refresh(seeds):
            for name in ("seeds", "values", "replies"):
                self.files[name].write_text("98765\n", encoding="utf-8")
            return "3 values", None
        for wrong in ({"capture": 10}, {"session": 10}, {"seeds": 40}, {"values": 40}, {"replies": 40}, {"seeds": None},
                      {"values": None}, {"replies": None}, {"values": -9999}):
            out = self.seeded(refresh, **{**self.GOOD, **wrong})
            self.assertIn("\naccount seeds: refreshed (3 values)\n", out, wrong)
            self.assertLess(out.index("privacy: "), out.index("account seeds: "))

    def test_a_refresh_that_fails_prints_the_hint(self):
        hint = "(.venv/bin/python -m tools.accounts seeds, then python3 -I scripts/check_personal.py --seed --seed-from "
        for wrong, state in (({"capture": 10}, "older than the newest capture"), ({"values": None}, "missing")):
            for result in ((None, ": 0 replies"), (None, ""), ("3 values", None)):  # the last: a capture came in meanwhile
                out = self.seeded(lambda seeds: result, **{**self.GOOD, **wrong})
                self.assertIn(f"\naccount seeds: {state} {hint}", out)
                self.assertEqual("): 0 replies\n" in out, bool(result[1]))
                self.assertNotIn("made-up", out)

    def refresh(self, code=0, out="values: 13 numbers in 2 lines\nstream folders not read: 0; 1 of the offline server\n",
                err="", listed=0):
        asked = []

        def personal(*args):
            asked.append(args)
            return listed, ""
        p = mock.Mock(returncode=code, stdout=out, stderr=err)
        with mock.patch.object(session_start.subprocess, "run", return_value=p) as run, \
                mock.patch.object(session_start, "personal", personal):
            got = session_start.refresh_seeds(Path("seeds.txt"))
        self.assertEqual(run.call_args[0][0][1:4], ["-m", "tools.accounts", "seeds"])
        return got, asked

    def test_the_refresh_runs_the_two_commands_in_order(self):
        self.assertEqual(self.refresh(), (("13 values", None), [("--seed", "--seed-from", "seeds.txt")]))
        new = "values: 13 numbers in 2 lines\nstream folders not read: 2 (newkind 2); 1 of the offline server\n"
        self.assertEqual(self.refresh(out=new)[0], ("13 values; stream folders not read: 2 (newkind 2)", None))
        self.assertEqual(self.refresh(code=1, err="0 replies: nothing written\n"),
                         ((None, ": 0 replies: nothing written"), []))
        self.assertEqual(self.refresh(code=1, err="Traceback\nOSError: a private path\n"), ((None, ""), []))
        self.assertEqual(self.refresh(out="")[0], (None, ""))
        self.assertEqual(self.refresh(listed=2)[0], (None, ""))
        with mock.patch.object(session_start.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
            self.assertEqual(session_start.refresh_seeds(Path("x")), (None, ""))

    def test_the_lines_the_allow_file_lets_pass_are_counted(self):
        self.assertIn(", allowed lines 0, ", self.privacy())
        (self.work / "keys").mkdir()
        allowed = self.work / "keys" / "account-values.allow"
        allowed.write_text(f"{'a' * 64} made up\n{'b' * 64} made up\n", encoding="utf-8")
        self.assertIn(", allowed lines 2, ", self.privacy())
        allowed.write_text("zqj\n", encoding="utf-8")
        self.assertIn(", allowed lines not checked, ", self.privacy())

    def test_hosted_texts_that_hold_only_account_values(self):
        hosted = "hosted texts: 0 of 20 patterns found in 31 texts\n"
        values = "account values: {} of 9 values found in 1 files (1 logins)\n"
        for code, found, want in ((0, 0, "hosted texts 0 of 20, "),
                                  (1, 2, "hosted texts 0 of 20 and 2 account values (run "),
                                  (0, 2, "hosted texts not checked, "), (1, 0, "hosted texts not checked, ")):
            self.checks["--github"] = (code, hosted + values.format(found))
            self.assertIn(want, self.privacy(), (code, found))

    def test_a_public_repository_names_the_day_the_limit_ends(self):
        self.visibility = "public"
        self.assertTrue(self.privacy().endswith(", NO interaction limit"))
        self.ends(31)
        self.assertTrue(self.privacy().endswith(f", interaction limit collaborators_only until {self.day}"))
        self.assertEqual(self.puts, [])

    def ends(self, days):
        """The limit ends in `days` and an hour."""
        at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days, hours=1)
        self.day = f"{at:%Y-%m-%d}"
        self.limit = {"limit": "collaborators_only", "origin": "repository", "expires_at": f"{at:%Y-%m-%dT%H:%M:%SZ}"}

    def test_a_limit_with_fewer_than_30_days_left_is_renewed_as_it_is(self):
        self.visibility = "public"
        self.ends(29)
        self.renewed = json.dumps({"limit": "collaborators_only", "expires_at": "2999-06-23T10:00:00Z"})
        self.assertTrue(self.privacy().endswith(", interaction limit renewed until 2999-06-23"))
        self.assertEqual(self.puts, [("repos/{owner}/{repo}/interaction-limits", "-f", "limit=collaborators_only", "-f",
                                      "expiry=six_months")])

    def test_a_renewal_that_fails_says_not_renewed(self):
        self.visibility = "public"
        self.ends(3)
        for answer in (None, "", "{}", "[]", json.dumps(self.limit)):  # None: no rights; the last: the old end
            self.renewed = answer
            self.assertTrue(self.privacy().endswith(f", interaction limit collaborators_only until {self.day}, NOT renewed"))
        self.assertEqual(len(self.puts), 5)
        for bad in ("soon", 7, "2027-06-23"):
            self.limit["expires_at"] = bad
            self.assertTrue(self.privacy().endswith(", interaction limit not checked"), bad)

    def test_a_private_repository_has_no_limit_to_renew(self):
        self.ends(3)
        self.assertTrue(self.privacy().endswith(", private"))
        self.assertEqual(self.puts, [])

    def test_hooks_identity_and_list_missing(self):
        self.git = {"config": "", "var": "Some One <someone@example.com> 1 +0000"}
        self.checks["--selftest"] = (0, "selftest: 0 of 0 local and 8 of 8 generic patterns detected\n")
        line = self.privacy()
        self.assertIn("hooks NOT installed (sh scripts/install_hooks.sh), identity NOT noreply, list none,", line)
        self.assertNotIn("someone", line.lower())

    def test_a_check_that_does_not_run_is_never_a_pass(self):
        clean, found = "hosted texts: 0 of 20 patterns found in 31 texts\n", \
            "issue #3: listed string [L1]\nhosted texts: 1 of 20 patterns found in 31 texts\n"
        for code, out in ((2, "usage: check_personal.py"), (2, clean), (None, ""), (0, ""), (0, found), (1, clean)):
            self.checks["--github"] = (code, out)
            self.assertIn("hosted texts not checked,", self.privacy(), (code, out))
        self.checks["--github"] = (1, found)
        self.assertIn("hosted texts 1 of 20 (run scripts/check_personal.py --github),", self.privacy())
        self.checks["--selftest"] = (2, "")
        self.assertIn("list not checked,", self.privacy())
        self.checks["--selftest"] = (1, "selftest: 11 of 12 local and 8 of 8 generic patterns detected\n")
        self.assertIn("list 12 patterns (only 11 detected),", self.privacy())

    def test_the_check_is_a_subprocess_and_a_missing_script_fails(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(session_start, "CHECK", Path(d, "check.py")):
            self.assertEqual(session_start.hosted_state(), "hosted texts not checked")
            session_start.CHECK.write_text("import sys\nprint('hosted texts: 0 of 9 patterns found in 2 texts')\n"
                                           "sys.exit(sys.argv[1:] != ['--github'])\n", encoding="utf-8")
            self.assertEqual(session_start.hosted_state(), "hosted texts 0 of 9")

    def test_gh_missing_or_failing_is_a_stop(self):
        bad = mock.Mock(returncode=1, stdout="half a page", stderr="gh auth login")
        for how in ({"side_effect": FileNotFoundError}, {"return_value": bad}):
            with mock.patch.object(session_start.subprocess, "run", **how), self.assertRaises(issue_row.Stop):
                session_start.gh("api", "x")


if __name__ == "__main__":
    unittest.main()
