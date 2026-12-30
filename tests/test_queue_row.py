"""scripts/queue_row.py (ENV-7): a made-up queue in temporary git checkouts, no network and no real notes."""
import contextlib
import datetime
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import notes  # noqa: E402
import queue_row  # noqa: E402

DAY = datetime.date(2026, 1, 2)
JOURNAL = "docs/" + "journal.md"
QUEUE = """# Task queue

Made-up items | not a row.

## Partly done

| ID | Item | Status | Since then |
|---|---|---|---|
| SRV-3 | Zorblatt counts | half built |  |
| ENV-12 | Flumph \\| quux | waits | Branch `env-12`. |

## Accepted, not started

| ID | Item | Status | Since then |
|---|---|---|---|
| OPT-4 | Count to three | accepted |  |

## Notes

- Nothing here.
"""


@unittest.skipUnless(shutil.which("git"), "needs git")
class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        config = self.tmp / "gitconfig"
        config.write_text("[user]\n\tname = zorb\n\temail = 1+zorb@users.noreply.github.com\n"
                          "[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n", encoding="utf-8", newline="\n")
        self.notes, self.code = self.tmp / "notes", self.tmp / "code"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GAMELAB_"))}
        env.update(GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", GAMELAB_NOTES_DIR=str(self.notes))
        for patch in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(queue_row, "ROOT", self.code)):
            patch.start()
            self.addCleanup(patch.stop)
        for folder in (self.notes, self.code):
            folder.mkdir()
            self.git(folder, "init", "-q")
        self.git(self.code, "commit", "-q", "--allow-empty", "-m", "start")
        self.queue = self.notes / "queue.md"
        self.put(QUEUE)

    def git(self, cwd, *args):
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def put(self, text):
        """`text` as the committed queue."""
        self.queue.write_bytes(text.encode("utf-8"))
        self.commit()

    def commit(self):
        self.git(self.notes, "add", "-A")
        self.git(self.notes, "commit", "-q", "--allow-empty", "-m", "queue")

    def journal(self):
        """A committed journal, and an entry for it in `self.entry`."""
        self.entry = self.tmp / "entry.md"
        self.entry.write_text("Zorblatt counted.\n", encoding="utf-8")
        (self.notes / JOURNAL).parent.mkdir()
        (self.notes / JOURNAL).write_text("# Journal\n", encoding="utf-8")
        self.commit()

    def add(self, text):
        """`text` added to the journal by scripts/notes.py."""
        self.entry.write_text(text, encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(notes.main(["add", "journal", str(self.entry)]), 0)

    def text(self):
        return self.queue.read_bytes().decode("utf-8")

    def run_(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = queue_row.main(list(argv), today=DAY)
        self.out, self.err = out.getvalue(), err.getvalue()
        return code

    def ok(self, *argv):
        self.assertEqual(self.run_(*argv), 0, self.err)
        return self.out

    def refused(self, code, *argv):
        """The command ends with `code`, prints nothing on stdout and leaves the queue as it was."""
        before = self.queue.read_bytes() if self.queue.exists() else None
        self.assertEqual((self.run_(*argv), self.out), (code, ""), self.err)
        self.assertEqual(self.queue.read_bytes() if self.queue.exists() else None, before)
        return self.err


class Read(Case):
    def test_show_prints_one_short_line(self):
        self.assertEqual(self.ok("show", "SRV-3"), "| SRV-3 | Zorblatt counts | half built |  |\n")
        self.put(QUEUE.replace("half built", "long " * 200))
        line = self.ok("show", "SRV-3")
        self.assertEqual((line.count("\n"), len(line.rstrip("\n"))), (1, 300))

    def test_show_of_an_absent_or_double_id(self):
        self.assertIn("no such row", self.refused(1, "show", "SRV-4"))
        self.refused(1, "show", "SRV")
        self.put(QUEUE.replace("| OPT-4 |", "| SRV-3 |"))
        for argv in (["show", "SRV-3"], ["set", "SRV-3", "x"], ["claim", "SRV-3"], ["done", "SRV-3"]):
            self.assertIn("in 2 rows (lines 9, 16)", self.refused(1, *argv))

    def test_list_has_every_row_and_the_count(self):
        self.assertEqual(self.ok("list").splitlines(), [
            "SRV-3 | Partly done | half built", "ENV-12 | Partly done | waits",
            "OPT-4 | Accepted, not started | accepted", "queue: 3 rows"])


class Unreadable(Case):
    """A table that cannot be read whole stops every command: a row nobody sees is claimed twice, or its ID is reused."""

    def everywhere(self, line, text):
        self.put(text)
        for argv in (["show", "SRV-3"], ["list"], ["next", "SRV"], ["set", "SRV-3", "x"], ["claim", "SRV-3"],
                     ["claim", "OPT-5", "On"], ["done", "SRV-3"]):
            with self.subTest(argv=argv):
                err = self.refused(1, *argv)
                self.assertIn(f"line {line}:", err)
                self.assertEqual(err.count("\n"), 1)

    def under_env_12(self, line):
        """The queue with `line` as line 11, directly under the first table."""
        return QUEUE.replace("Branch `env-12`. |\n", "Branch `env-12`. |\n" + line + "\n")

    def test_a_row_without_its_closing_bar(self):
        self.everywhere(11, self.under_env_12("| ZED-40 | t | claiming; x | s"))

    def test_a_row_that_ends_in_an_escaped_bar(self):
        self.everywhere(11, self.under_env_12("| ZED-40 | t | claiming; x | s \\|"))

    def test_a_lone_bar(self):
        self.everywhere(11, self.under_env_12("|"))

    def test_a_text_line_under_a_table(self):
        self.everywhere(11, self.under_env_12("ZED-40 | t | claiming; x | s |"))

    def test_a_row_without_a_header(self):
        self.everywhere(12, self.under_env_12("\n| ZED-40 | t | claiming; x | s |"))

    def test_a_row_with_another_number_of_cells(self):
        self.everywhere(11, self.under_env_12("| ZED-40 | t | claiming; x |"))
        self.everywhere(11, self.under_env_12("| ZED-40 | t | u | claiming; x | s |"))

    def test_an_alignment_row_with_another_number_of_cells(self):
        self.everywhere(8, QUEUE.replace("|---|---|---|---|", "|---|---|---|", 1))

    def test_an_id_cell_that_is_not_a_plain_id(self):
        for cell in ("**ZED-40**", "[ZED-40](x)", "`ZED-40`", "zed-40", "ZED-40, ZED-41", ""):
            self.everywhere(11, self.under_env_12(f"| {cell} | t | claiming; x | s |"))

    def test_an_id_in_a_table_without_an_id_column(self):
        for cell in ("ZED-40", "**ZED-40**", "[ZED-40](x)"):
            self.everywhere(25, QUEUE + f"\n| Key | Text |\n|---|---|\n| a | ZED-1 |\n| {cell} | t |\n")
        self.everywhere(22, QUEUE + "\n| ZED-40 | t |\n|---|---|\n| a | b |\n")  # the row stands where a header should

    def test_a_table_without_its_outer_bars(self):
        row = "X-50 | t | claiming; x | s"
        for marks in ("---|---|---|---", ":-- | :-: | --: | ---", "---|---|---|---|"):
            self.everywhere(23, QUEUE + f"\nID | Item | Status | Since then\n{marks}\n{row}\n")
            self.refused(1, "claim", "X-50", "Again")

    def test_a_lone_row_without_its_first_bar(self):
        for row in ("ZED-40 | t | claiming; x | s |", "ZED-40 | t | claiming; x | s", "**ZED-40** | t", "zed 40 | t |"):
            self.everywhere(12, self.under_env_12("\n" + row))

    def test_a_table_in_a_quote(self):
        rows = "| ID | Status |\n> |---|---|\n> | X-50 | claiming |\n"
        for mark in ("> ", ">", "  > > "):
            self.everywhere(22, QUEUE + "\n" + mark + rows)
        self.everywhere(23, QUEUE + "\n> ID | Status\n> ---|---\n> X-50 | claiming\n")

    def test_prose_with_a_bar_is_fine(self):
        text = QUEUE + ("\nOne | two, see ZED-1 | three.\n- a | b\n> a quote | with a bar\n\n`a|b` and x \\|\n\n"
                        "ZED-1 waits for a | b.\n\n---\n\nWords\n---\n")
        self.put(text)
        self.assertEqual(self.ok("list").splitlines()[-1], "queue: 3 rows")
        self.ok("set", "SRV-3", "built")
        self.assertEqual(self.text(), text.replace("half built", "built"))

    def test_a_fence_that_never_closes(self):
        self.everywhere(22, QUEUE + "\n```\ntext\n``\n~~~\n")

    def test_what_is_fine(self):
        """Another table, a heading or a fence directly under a table, and rows inside a fence."""
        text = (self.under_env_12("## Next") + "\n| Word | Text |\n|---|---|\n| a | see ZED-1 |\n"
                "````text\n| ZED-40 | open\n## Not a heading\n```\n| SRV-3 | twice | x |  |\n````\n"
                "\n~~~\n| ZED-41 |\n~~~\n\n```inline | code```\n")
        self.put(text)
        self.assertEqual(self.ok("list").splitlines()[-1], "queue: 3 rows")
        self.assertEqual(self.ok("next", "ZED"), "ZED-42\n")  # the history is read without its fences
        self.ok("set", "SRV-3", "built")
        self.assertEqual(self.text(), text.replace("half built", "built"))

    def test_alignment_marks(self):
        self.put(QUEUE.replace("|---|---|---|---|", "|:---|:--:|---:| - |"))
        self.assertEqual(self.ok("list").splitlines()[-1], "queue: 3 rows")
        self.ok("claim", "SRV-3")
        self.ok("claim", "OPT-5", "On")


class Double(Case):
    """An ID in two rows: nobody can say which one is right, so nothing is written until one of them is gone."""

    def setUp(self):
        super().setUp()
        self.put(QUEUE.replace("| OPT-4 |", "| SRV-3 |"))

    def test_every_write_is_refused(self):
        for argv in (["set", "ENV-12", "x"], ["claim", "ENV-12"], ["claim", "OPT-5", "On"], ["done", "ENV-12"]):
            with self.subTest(argv=argv):
                err = self.refused(1, *argv)
                self.assertIn("SRV-3: in 2 rows (lines 9, 16)", err)
                self.assertEqual(err.count("\n"), 1)

    def test_reading_goes_on_and_names_it(self):
        for argv, last in ((["list"], "queue: 3 rows"), (["show", "ENV-12"], "| ENV-12 | Flumph \\| quux | waits | Branch `env-12`. |")):
            self.assertEqual(self.ok(*argv).splitlines()[-1], last)
            self.assertIn("SRV-3: in 2 rows (lines 9, 16)", self.err)
            self.assertEqual(self.err.count("\n"), 1)

    def test_no_word_without_a_double(self):
        self.put(QUEUE)
        self.ok("list")
        self.assertEqual(self.err, "")


class Set(Case):
    def test_status_changes_and_nothing_else(self):
        out = self.ok("set", "ENV-12", "built")
        self.assertEqual(self.text(), QUEUE.replace("| waits |", "| built |"))
        self.assertEqual(out, "| ENV-12 | Flumph \\| quux | built | Branch `env-12`. |\n"
                              "next: scripts/notes.py push -m TEXT\n")

    def test_since_changes_that_cell(self):
        self.ok("set", "ENV-12", "built", "--since", "landed")
        self.assertEqual(self.text(), QUEUE.replace("| waits | Branch `env-12`. |", "| built | landed |"))

    def test_text_that_would_break_the_table(self):
        for bad in ("a | b", "a\nb", "a\rb", "a\x07b", "a\x7fb", "a\ud800b", "a\udfffb"):
            self.refused(2, "set", "SRV-3", bad)
            self.refused(2, "set", "SRV-3", "fine", "--since", bad)
        self.ok("set", "SRV-3", "a \\| b")

    def test_crlf_is_kept(self):
        self.put(QUEUE.replace("\n", "\r\n"))
        self.ok("set", "SRV-3", "built")
        self.assertEqual(self.text(), QUEUE.replace("half built", "built").replace("\n", "\r\n"))

    def test_columns_are_found_by_the_header(self):
        table = "\n## Other\n\n| Status | Since then | ID | Item |\n|---|---|---|---|\n| old | when | WEB-5 | thing |\n"
        self.put(QUEUE + table)
        self.ok("set", "WEB-5", "new")
        self.assertEqual(self.text(), QUEUE + table.replace("| old |", "| new |"))

    def test_a_table_without_the_column_names_the_line(self):
        self.put("# Q\n\n| ID | Item |\n|---|---|\n| WEB-5 | thing |\n")
        self.assertIn("line 5", self.refused(1, "set", "WEB-5", "new"))
        self.assertIn("line 5", self.refused(1, "claim", "WEB-5"))

    def test_a_row_with_another_number_of_cells_names_the_line(self):
        self.put(QUEUE.replace("half built", "half | built"))
        self.assertIn("line 9", self.refused(1, "set", "SRV-3", "new"))


class Claim(Case):
    def test_prefixes_the_status_and_dates_the_row(self):
        self.ok("claim", "SRV-3")
        self.assertIn("| claiming; half built | claimed 2026-01-02 |\n", self.text())
        self.ok("claim", "ENV-12")
        self.assertIn("| claiming; waits | claimed 2026-01-02; Branch `env-12`. |\n", self.text())

    def test_a_second_claim(self):
        self.ok("claim", "SRV-3")
        self.assertIn("claimed 2026-01-02", self.refused(3, "claim", "SRV-3"))
        before = self.text()
        self.ok("claim", "SRV-3", "--mine")
        self.assertEqual(self.text(), before)
        self.assertNotIn("next:", self.out)

    def test_a_marked_claim_is_a_claim(self):
        for status in ("**claiming** by x", "_claiming_", "Claiming: x", "`claiming`"):
            self.put(QUEUE.replace("half built", status))
            self.refused(3, "claim", "SRV-3")
        for status in ("claimings", "not claiming", "claiming2"):
            self.put(QUEUE.replace("half built", status))
            self.ok("claim", "SRV-3")

    def test_the_title_is_checked_first(self):
        for title in ("", "  ", "a\nb", "a\ud800b", "a\udfffb"):
            self.assertEqual(self.refused(2, "claim", "SRV-3", title).count("\n"), 1)  # a row that is there
        os.environ["GAMELAB_NOTES_DIR"] = str(self.tmp / "nope")
        self.refused(2, "claim", "OPT-5", "  ")

    def test_an_unknown_id_becomes_the_last_accepted_row(self):
        self.ok("claim", "OPT-5", "Count | on")
        self.assertEqual(self.text(), QUEUE.replace(
            "| accepted |  |\n",
            "| accepted |  |\n| OPT-5 | Count \\| on | claiming | claimed 2026-01-02 |\n"))
        self.assertEqual(self.ok("show", "OPT-5").count("|"), 6)  # 4 cells, and the `\|` in the title

    def test_a_table_that_ends_the_file_without_a_newline(self):
        self.put(QUEUE.split("\n\n## Notes")[0])
        self.ok("claim", "OPT-5", "On")
        self.assertTrue(self.text().endswith("| accepted |  |\n| OPT-5 | On | claiming | claimed 2026-01-02 |"))

    def test_an_unknown_id_that_cannot_be_added(self):
        self.refused(2, "claim", "OPT-5")
        self.refused(2, "claim", "opt 5", "On")
        self.refused(2, "claim", "OPT-5", "a\nb")
        self.put(QUEUE.replace("## Accepted, not started", "## Later"))
        self.refused(1, "claim", "OPT-5", "On")


class Done(Case):
    def test_removes_one_line(self):
        self.ok("done", "SRV-3")
        self.assertEqual(self.text(), QUEUE.replace("| SRV-3 | Zorblatt counts | half built |  |\n", ""))
        self.refused(1, "done", "SRV-3")


class Next(Case):
    def file(self, rel):
        path = self.notes / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", encoding="utf-8")

    def test_one_above_the_table(self):
        self.assertEqual(self.ok("next", "SRV"), "SRV-4\n")
        self.assertEqual(self.ok("next", "WEB"), "WEB-1\n")

    def test_note_files_count(self):
        self.file("docs/plans/SRV-19.md")
        self.file("docs/reviews/OPT-12-3.md")
        self.file("docs/" + "leads/LD-7.md")
        self.assertEqual([self.ok("next", p) for p in ("SRV", "OPT", "LD")], ["SRV-20\n", "OPT-13\n", "LD-8\n"])

    def test_a_removed_row_counts(self):
        self.put(QUEUE.replace("| OPT-4 |", "| OPT-31 |"))
        self.put(QUEUE)
        self.assertEqual(self.ok("next", "OPT"), "OPT-32\n")

    def test_an_unreadable_row_of_the_past_counts(self):
        for number, row in enumerate(("| {} | t | x | s", "| **{}** | t | x | s |", "| [{}](x) | t |", "{} | t | x |"), 50):
            self.put(QUEUE + "\n" + row.format(f"OPT-{number}") + "\n")
            self.put(QUEUE)
            self.assertEqual(self.ok("next", "OPT"), f"OPT-{number + 1}\n")

    def test_the_commits_of_the_code_count_on_every_branch(self):
        self.git(self.code, "switch", "-q", "-c", "side")
        self.git(self.code, "commit", "-q", "--allow-empty", "-m", "SRV-8, SRV-9: made up")
        self.git(self.code, "switch", "-q", "main")
        self.assertEqual(self.ok("next", "SRV"), "SRV-10\n")

    def test_a_prefix_is_whole(self):
        self.assertEqual(self.ok("next", "NV"), "NV-1\n")
        self.refused(2, "next", "srv-")


class Checkout(Case):
    def test_a_change_is_one_that_push_accepts(self):
        self.ok("set", "SRV-3", "built")
        self.assertEqual(list(notes.pending(self.notes)), ["queue.md"])
        self.ok("done", "OPT-4")  # a second change on top of the first
        self.assertEqual(list(notes.pending(self.notes)), ["queue.md"])
        self.assertEqual(self.git(self.notes, "status", "--porcelain", "-uall"), "M queue.md")

    def test_a_hand_edit_refuses(self):
        self.queue.write_text(QUEUE + "by hand\n", encoding="utf-8", newline="\n")
        for argv in (["set", "SRV-3", "x"], ["claim", "SRV-3"], ["done", "SRV-3"]):
            self.refused(2, *argv)

    def test_an_edit_during_the_command_refuses(self):
        real = queue_row.set_cells

        def slow(*args):
            self.queue.write_text(QUEUE + "meanwhile\n", encoding="utf-8", newline="\n")
            return real(*args)

        with mock.patch.object(queue_row, "set_cells", slow):
            self.assertEqual(self.run_("set", "SRV-3", "x"), 2)
        self.assertEqual(self.text(), QUEUE + "meanwhile\n")

    def test_no_folder_no_queue_not_on_main(self):
        self.git(self.notes, "switch", "-q", "-c", "side")
        self.refused(2, "set", "SRV-3", "x")
        self.git(self.notes, "switch", "-q", "main")
        self.queue.unlink()
        self.commit()
        for argv in (["show", "SRV-3"], ["list"], ["next", "SRV"], ["set", "SRV-3", "x"], ["done", "SRV-3"]):
            self.assertIn("queue.md", self.refused(2, *argv))
        os.environ["GAMELAB_NOTES_DIR"] = str(self.tmp / "nope")
        for argv in (["show", "SRV-3"], ["list"], ["next", "SRV"], ["set", "SRV-3", "x"]):
            self.assertEqual(self.refused(3, *argv), "notes: not available\n")

    @unittest.skipIf(os.name == "nt", "the stand-in for gh is a shell script")
    def test_no_command_needs_gh(self):
        gh = self.tmp / "bin" / "gh"
        gh.parent.mkdir()
        gh.write_text(f"#!/bin/sh\ntouch '{self.tmp}/called'\nexit 1\n", encoding="utf-8")
        gh.chmod(0o755)
        os.environ["PATH"] = f"{gh.parent}{os.pathsep}{os.environ['PATH']}"
        self.assertEqual(shutil.which("gh"), str(gh))
        for argv in (["show", "SRV-3"], ["list"], ["next", "SRV"], ["set", "SRV-3", "x"], ["claim", "SRV-3"],
                     ["claim", "OPT-5", "On"], ["done", "SRV-3"]):
            self.ok(*argv)
        self.assertFalse((self.tmp / "called").exists())


# A child process of its own: the real tool with a pause around the two steps that must not interleave. It says that it
# is ready and starts on a line from stdin, so that all children start together.
CHILD = """
import sys, time
sys.path.insert(0, sys.argv[1])
import notes, queue_row
def paused(step):
    def run(*args):
        time.sleep(0.2)
        result = step(*args)
        time.sleep(0.2)
        return result
    return run
notes.pending, notes.record = paused(notes.pending), paused(notes.record)
print("ready", flush=True)
sys.stdin.readline()
sys.exit({"notes": notes, "queue_row": queue_row}[sys.argv[2]].main(sys.argv[3:]))
"""


@unittest.skipIf(notes.fcntl is None, "no file lock on this system")
class Together(Case):
    def together(self, *commands):
        """The exit codes of the commands, each in a process of its own, all started at once."""
        children = [subprocess.Popen([sys.executable, "-c", CHILD, str(ROOT / "scripts"), *command], text=True,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    for command in commands]
        for child in children:
            self.assertEqual(child.stdout.readline(), "ready\n")
        for child in children:
            child.stdin.write("go\n")
            child.stdin.flush()
        self.errors = [child.communicate(timeout=60)[1] for child in children]
        return [child.returncode for child in children]

    def test_claims_of_different_rows_all_land(self):
        ids = ("SRV-3", "ENV-12", "OPT-4")
        codes = self.together(*(("queue_row", "claim", i) for i in ids), ("queue_row", "claim", "OPT-5", "On"))
        self.assertEqual(codes, [0] * 4, self.errors)
        for row_id in (*ids, "OPT-5"):
            self.assertIn("| claiming", self.ok("show", row_id))
        self.assertEqual(list(notes.pending(self.notes)), ["queue.md"])

    def test_one_of_three_claims_of_a_row_wins(self):
        codes = self.together(*[("queue_row", "claim", "SRV-3")] * 3)
        self.assertEqual(sorted(codes), [0, 3, 3], self.errors)

    def test_a_claim_beside_an_added_entry(self):
        self.journal()
        codes = self.together(("queue_row", "claim", "SRV-3"), ("notes", "add", "journal", str(self.entry)))
        self.assertEqual(codes, [0, 0], self.errors)
        self.assertEqual(sorted(notes.pending(self.notes)), [JOURNAL, "queue.md"])

    def test_a_held_lock_stops_every_write(self):
        self.journal()
        with mock.patch.object(notes, "LOCK_WAIT", 0.1), notes.locked(self.notes):
            for argv in (["set", "SRV-3", "x"], ["claim", "SRV-3"], ["claim", "OPT-5", "On"], ["done", "SRV-3"]):
                self.assertEqual(self.refused(5, *argv).count("\n"), 1)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(notes.main(["add", "journal", str(self.entry)]), 5)
            self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertEqual(notes.pending(self.notes), {})
        self.ok("set", "SRV-3", "x")

    def test_a_claim_during_a_push_waits_and_stays_pending(self):
        os.environ["GAMELAB_WORK_DIR"] = str(self.tmp / "work")
        self.git(self.tmp, "init", "-q", "--bare", "origin.git")
        self.git(self.notes, "remote", "add", "origin", str(self.tmp / "origin.git"))
        self.git(self.notes, "push", "-q", "origin", "main")
        real = notes.git
        for moment, row_id in (("before", "SRV-3"), ("after", "ENV-12")):  # the commit, always after the data check
            with self.subTest(moment=moment):
                self.ok("set", "OPT-4", moment)
                children, ended = [], []

                def git(folder, *args):
                    result = real(folder, *args) if args[0] != "commit" or moment == "after" else None
                    if args[0] == "commit":
                        child = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "queue_row.py"), "claim", row_id],
                                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                        children.append(child)
                        with contextlib.suppress(subprocess.TimeoutExpired):
                            ended.append(child.wait(timeout=2))
                    return result or real(folder, *args)

                out = io.StringIO()
                with mock.patch.object(notes, "git", git), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = notes.main(["push", "-m", moment])
                error = children[0].communicate(timeout=60)[1]
                self.assertEqual((code, ended, children[0].returncode), (0, [], 0), out.getvalue() + error)
                self.assertNotIn("claimed", self.git(self.notes, "show", "HEAD:queue.md").split(row_id)[1].split("\n")[0])
                self.assertEqual(list(notes.pending(self.notes)), ["queue.md"])
                self.assertIn("| claiming", self.ok("show", row_id))

    def test_a_held_lock_stops_a_push(self):
        self.ok("set", "SRV-3", "x")
        head = self.git(self.notes, "rev-parse", "HEAD")
        err = io.StringIO()
        with mock.patch.object(notes, "LOCK_WAIT", 0.1), notes.locked(self.notes), contextlib.redirect_stderr(err):
            self.assertEqual(notes.main(["push", "-m", "x"]), 5)
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertEqual(self.git(self.notes, "rev-parse", "HEAD"), head)
        self.assertEqual(list(notes.pending(self.notes)), ["queue.md"])


# The real tool, ended by force just before or just after it writes the state file.
CRASH = """
import os, sys
sys.path.insert(0, sys.argv[1])
import notes, queue_row
real = notes.record
def record(*args):
    if sys.argv[2] == "after":
        real(*args)
    os._exit(9)
notes.record = record
{"notes": notes, "queue_row": queue_row}[sys.argv[3]].main(sys.argv[4:])
"""


class Written(Case):
    """How the file and the state file are written."""

    def crash(self, moment, *command):
        p = subprocess.run([sys.executable, "-c", CRASH, str(ROOT / "scripts"), moment, *command], capture_output=True,
                           text=True)
        self.assertEqual((p.returncode, p.stdout), (9, ""), p.stderr)

    def test_a_crash_leaves_a_checkout_that_the_next_command_accepts(self):
        for changed in ([], ["queue.md"]):
            for moment in ("before", "after"):
                with self.subTest(changed=changed, moment=moment):
                    self.put(QUEUE + f"\n{changed} {moment}\n")
                    if changed:
                        self.ok("set", "OPT-4", "first")
                    before = self.text()
                    self.crash(moment, "queue_row", "set", "SRV-3", "lost")
                    self.assertEqual(self.text(), before)
                    self.assertEqual(notes.pending(self.notes),
                                     {name: hashlib.sha256(before.encode("utf-8")).hexdigest() for name in changed})
                    self.ok("set", "SRV-3", "built")
                    self.assertEqual(self.text(), before.replace("half built", "built"))
                    self.assertEqual(list(notes.pending(self.notes)), ["queue.md"])

    def test_a_hand_edit_after_a_crash_is_refused(self):
        self.ok("set", "OPT-4", "first")
        self.crash("after", "queue_row", "set", "SRV-3", "lost")
        self.queue.write_text(self.text() + "by hand\n", encoding="utf-8", newline="\n")
        self.refused(2, "set", "SRV-3", "x")

    def test_a_crash_of_add(self):
        self.journal()
        journal = self.notes / JOURNAL
        for changed in ([], [JOURNAL]):
            for moment in ("before", "after"):
                with self.subTest(changed=changed, moment=moment):
                    self.commit()
                    if changed:
                        self.add(f"First, {moment}.\n")
                    before = journal.read_bytes()
                    self.entry.write_text(f"Lost, {changed} {moment}.\n", encoding="utf-8")
                    self.crash(moment, "notes", "add", "journal", str(self.entry))
                    self.assertEqual((journal.read_bytes(), list(notes.pending(self.notes))), (before, changed))
                    self.add(f"Second, {changed} {moment}.\n")
                    self.assertEqual(list(notes.pending(self.notes)), [JOURNAL])

    def test_the_changes_of_other_files_stay_known(self):
        self.journal()
        self.add("Flumph.\n")
        self.ok("set", "SRV-3", "built")
        self.assertEqual(sorted(notes.pending(self.notes)), [JOURNAL, "queue.md"])

    @unittest.skipIf(os.name == "nt", "an open file cannot be replaced there")
    def test_a_reader_never_sees_half_a_file(self):
        self.journal()
        for path, write in ((self.queue, lambda: self.ok("set", "SRV-3", "built")),
                            (self.notes / JOURNAL, lambda: self.add("Flumph.\n"))):
            before = path.read_bytes()
            with open(path, "rb") as reader:
                write()
                self.assertEqual(reader.read(), before)
            self.assertNotEqual(path.read_bytes(), before)

    @unittest.skipIf(os.name == "nt", "no file modes there")
    def test_the_mode_of_the_file_stays(self):
        self.journal()
        for path in (self.queue, self.notes / JOURNAL):
            path.chmod(0o640)
        self.ok("set", "SRV-3", "built")
        self.add("Flumph.\n")
        self.assertEqual([oct(p.stat().st_mode & 0o777) for p in (self.queue, self.notes / JOURNAL)], ["0o640"] * 2)


if __name__ == "__main__":
    unittest.main()
