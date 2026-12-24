"""scripts/notes.py and gamelab.paths.notes_dir (ENV-7): temporary git repositories, made-up entries, no network."""
import contextlib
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
from gamelab import paths  # noqa: E402

JOURNAL, FINDINGS = "docs/" + "journal.md", "docs/" + "findings.md"
ENTRY = "## A made-up entry\n\n- **Zorblatt** counted to three.\n"


class NotesDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "gamelab"
        self.repo.mkdir()
        (self.repo / paths.MARKER).write_text("", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != paths.NOTES_DIR_ENV}
        for patch in (mock.patch.dict(os.environ, env, clear=True),
                      mock.patch.object(paths, "main_checkout", lambda: self.repo)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_none_without_a_folder(self):
        self.assertIsNone(paths.notes_dir())
        self.assertIn("notes folder: not available", paths.where())

    def test_beside_the_repository(self):
        (self.tmp / "afk-notes").mkdir()
        self.assertEqual(paths.notes_dir(), self.tmp / "afk-notes")
        self.assertIn(f"notes folder: {self.tmp / 'afk-notes'} (beside the repository)", paths.where())

    def test_variable_wins_and_may_name_no_folder(self):
        (self.tmp / "afk-notes").mkdir()
        (self.tmp / "other").mkdir()
        os.environ[paths.NOTES_DIR_ENV] = str(self.tmp / "other")
        self.assertEqual(paths.notes_dir(), self.tmp / "other")
        self.assertIn("(from GAMELAB_NOTES_DIR)", paths.where())
        os.environ[paths.NOTES_DIR_ENV] = str(self.tmp / "nope")
        self.assertIsNone(paths.notes_dir())

    def test_inside_the_repository_is_refused(self):
        for folder in (self.repo, self.repo / "notes"):
            os.environ[paths.NOTES_DIR_ENV] = str(folder)
            with self.assertRaises(paths.InsideRepoError):
                paths.notes_dir()

    def test_a_clone_of_the_archive_holds_the_marker_itself(self):
        folder = self.tmp / "afk-notes"
        folder.mkdir()
        (folder / paths.MARKER).write_text("", encoding="utf-8")
        self.assertEqual(paths.notes_dir(), folder)


@unittest.skipUnless(shutil.which("git"), "needs git")
class NotesCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        (self.tmp / "work").mkdir()
        config = self.tmp / "gitconfig"
        config.write_text("[user]\n\tname = zorb\n\temail = 1+zorb@users.noreply.github.com\n"
                          "[init]\n\tdefaultBranch = main\n", encoding="utf-8", newline="\n")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GAMELAB_"))}
        env.update(GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1", GAMELAB_NOTES_DIR=str(self.tmp / "notes"),
                   GAMELAB_WORK_DIR=str(self.tmp / "work"))
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.origin, self.notes = self.tmp / "origin.git", self.tmp / "notes"
        self.git(self.tmp, "init", "-q", "--bare", str(self.origin))
        self.git(self.tmp, "clone", "-q", str(self.origin), str(self.notes))
        self.write(self.notes / JOURNAL, "# Journal\n")
        self.write(self.notes / FINDINGS, "# Findings\n")
        self.write(self.notes / ".gitattributes", f"{JOURNAL} merge=union\n{FINDINGS} merge=union\n")
        self.git(self.notes, "add", "-A")
        self.git(self.notes, "commit", "-q", "-m", "start")
        self.git(self.notes, "push", "-q", "origin", "HEAD:main")
        self.out = ""

    def git(self, cwd, *args):
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def run_(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = notes.main(list(argv))
        self.out = out.getvalue()
        self.assertNotIn("Zorblatt", self.out)  # an entry's text is never printed
        return code

    def add(self, kind="journal", text=ENTRY):
        return self.run_("add", kind, str(self.write(self.tmp / "entry.md", text)))

    def status(self):
        return self.git(self.notes, "status", "--porcelain", "-uall")

    def head(self, repo=None):
        return self.git(repo or self.notes, "rev-parse", "main")

    def other_pushes(self, path=JOURNAL, text="## The other session's entry\n\n- Flumph.\n"):
        """Another clone appends to `path` (or creates it) and pushes."""
        other = self.tmp / "other"
        if not other.exists():
            self.git(self.tmp, "clone", "-q", str(self.origin), str(other))
        self.git(other, "pull", "-q")
        file = other / path
        self.write(file, (file.read_text(encoding="utf-8") + "\n" if file.exists() else "") + text)
        self.git(other, "add", "-A")
        self.git(other, "commit", "-q", "-m", "other")
        self.git(other, "push", "-q", "origin", "HEAD:main")


class Where(NotesCase):
    def test_no_notes_folder_exits_3(self):
        os.environ["GAMELAB_NOTES_DIR"] = str(self.tmp / "nope")
        for argv in (["where"], ["add", "journal", "x"], ["push", "-m", "x"]):
            self.assertEqual(self.run_(*argv), 3)
            self.assertEqual(self.out, "notes: not available\n")

    def test_prints_the_folder(self):
        self.assertEqual(self.run_("where"), 0)
        self.assertEqual(self.out, f"notes: {self.notes}\n")

    def test_folder_inside_the_repository_is_refused(self):
        os.environ["GAMELAB_NOTES_DIR"] = str(ROOT / "docs")
        for argv in (["where"], ["add", "journal", "x"], ["push", "-m", "x"]):
            self.assertEqual(self.run_(*argv), 2)
            self.assertIn("refusing", self.out)


class Add(NotesCase):
    def test_appends_to_journal_and_findings(self):
        for kind, path, old in (("journal", JOURNAL, "# Journal\n"), ("findings", FINDINGS, "# Findings\n")):
            self.assertEqual(self.add(kind), 0, self.out)
            self.assertEqual((self.notes / path).read_bytes().decode("utf-8"), old + "\n" + ENTRY)

    def test_journal_that_does_not_exist_is_not_created(self):
        self.git(self.notes, "rm", "-q", JOURNAL)
        self.git(self.notes, "commit", "-q", "-m", "gone")
        self.assertEqual(self.add(), 2)
        self.assertFalse((self.notes / JOURNAL).exists())

    def test_creates_then_appends_leads_and_plans(self):
        for kind, path in (("lead:LD-3", "docs/" + "leads/LD-3.md"), ("plan:ENV-7", "docs/plans/ENV-7.md")):
            self.assertEqual(self.add(kind), 0, self.out)
            self.assertEqual(self.add(kind, "More.\n"), 0, self.out)
            self.assertEqual((self.notes / path).read_text(encoding="utf-8"), ENTRY + "\nMore.\n")

    def test_each_review_is_the_next_file(self):
        self.write(self.notes / "docs/reviews/ENV-7-9.md", "Old.\n")
        self.git(self.notes, "add", "-A")
        self.git(self.notes, "commit", "-q", "-m", "old review")
        self.assertEqual(self.add("review:ENV-7"), 0, self.out)
        self.assertEqual((self.notes / "docs/reviews/ENV-7-10.md").read_text(encoding="utf-8"), ENTRY)
        self.assertEqual(self.add("review:ENV-7"), 2)  # the same findings again
        self.assertEqual(self.add("review:ENV-70"), 0, self.out)
        self.assertTrue((self.notes / "docs/reviews/ENV-70-1.md").is_file())

    def test_not_on_main_writes_nothing(self):
        self.git(self.notes, "switch", "-q", "-c", "side")
        self.assertEqual(self.add(), 2)
        self.assertEqual(self.run_("push", "-m", "x"), 2)
        self.assertEqual(self.status(), "")

    def test_foreign_changes_write_nothing(self):
        def untracked():
            self.write(self.notes / "stray.md", "x\n")

        def edited():
            self.write(self.notes / FINDINGS, "changed\n")

        def staged():
            edited()
            self.git(self.notes, "add", "-A")

        def deleted():
            (self.notes / FINDINGS).unlink()

        for change in (untracked, edited, staged, deleted):
            with self.subTest(change.__name__):
                change()
                before, head = self.status(), self.head()
                self.assertEqual(self.add(), 2)
                self.assertEqual(self.run_("push", "-m", "x"), 2)
                self.assertEqual((self.status(), self.head()), (before, head))
                self.git(self.notes, "reset", "-q", "--hard")
                self.git(self.notes, "clean", "-qfd")

    def test_hand_edit_on_top_of_an_added_entry_is_foreign(self):
        self.assertEqual(self.add(), 0)
        with open(self.notes / JOURNAL, "a", encoding="utf-8", newline="\n") as f:
            f.write("by hand\n")
        self.assertEqual(self.run_("push", "-m", "x"), 2)
        self.assertEqual(self.add("findings"), 2)

    def test_not_a_checkout_and_a_code_checkout_are_refused(self):
        self.write(self.notes / "scripts/notes.py", "")
        self.git(self.notes, "add", "-A")
        self.git(self.notes, "commit", "-q", "-m", "code")
        self.assertEqual(self.add(), 2)
        self.assertIn("code repository", self.out)
        os.environ["GAMELAB_NOTES_DIR"] = str(self.notes / "docs")
        self.assertEqual(self.add(), 2)
        self.assertIn("not a git checkout", self.out)

    def test_unusable_entry_files(self):
        for text in ("", " \n\n", b"\xff\xfe\x00"):
            self.assertEqual(self.add(text=text), 2)
        self.assertEqual(self.run_("add", "journal", str(self.tmp / "missing.md")), 2)
        self.assertEqual(self.status(), "")

    def test_missing_final_newlines_and_crlf(self):
        self.write(self.notes / JOURNAL, "# Journal")
        self.git(self.notes, "commit", "-q", "-a", "-m", "no newline")
        self.assertEqual(self.add(text="\r\nCaf\u00e9\r\nline"), 0, self.out)
        self.assertEqual((self.notes / JOURNAL).read_bytes(), "# Journal\n\nCaf\u00e9\nline\n".encode("utf-8"))

    def test_same_entry_twice_is_refused(self):
        self.assertEqual(self.add(), 0)
        before = (self.notes / JOURNAL).read_bytes()
        self.assertEqual(self.add(text=ENTRY.rstrip("\n")), 2)
        self.assertEqual((self.notes / JOURNAL).read_bytes(), before)
        self.assertEqual(self.run_("push", "-m", "x"), 0, self.out)
        self.assertEqual(self.add(), 2)  # also once it is committed

    def test_unknown_kind(self):
        for kind in ("diary", "lead", "lead:7", "lead:LD-1/../x", "plan:", "plan:../x", "review:env", "journal\n"):
            self.assertEqual(self.add(kind), 2, kind)
        self.assertEqual(self.status(), "")


class Push(NotesCase):
    def test_commits_and_pushes_every_added_file(self):
        self.add()
        self.add("plan:ENV-7")
        self.assertEqual(self.run_("push", "-m", "two notes"), 0, self.out)
        self.assertEqual(self.status(), "")
        self.assertEqual(self.head(), self.head(self.origin))
        self.assertEqual(self.git(self.origin, "log", "-1", "--format=%s", "main"), "two notes")
        self.assertIn(ENTRY.strip(), self.git(self.origin, "show", f"main:{JOURNAL}"))
        self.assertEqual(self.run_("push", "-m", "again"), 0)
        self.assertEqual(self.out, "notes: nothing to push\n")

    def test_empty_message(self):
        self.add()
        self.assertEqual(self.run_("push", "-m", " "), 2)

    def test_data_check_stops_the_commit(self):
        head = self.head()
        self.add(text="Zorblatt " + "ab" * 600)
        before = self.status()
        self.assertEqual(self.run_("push", "-m", "x"), 1)
        self.assertIn(JOURNAL, self.out)
        self.assertEqual((self.head(), self.status()), (head, before))

    def test_keys_folder_is_found_from_the_notes_checkout(self):
        self.write(self.tmp / "work/keys/made-up", "flumph-key-0001")
        os.environ["GAMELAB_WORK_DIR"] = os.path.relpath(self.tmp / "work")  # relative to here, not to the notes
        head = self.head()
        self.add(text="Zorblatt FLUMPH-key-0001")
        self.assertEqual(self.run_("push", "-m", "x"), 1)
        self.assertNotIn("0001", self.out)
        self.assertEqual(self.head(), head)

    def test_rebases_first_and_keeps_both_entries(self):
        self.other_pushes()
        self.add()
        self.assertEqual(self.run_("push", "-m", "mine"), 0, self.out)
        text = self.git(self.origin, "show", f"main:{JOURNAL}")
        for line in ("## A made-up entry", "- **Zorblatt** counted to three.", "## The other session's entry", "- Flumph."):
            self.assertEqual(text.count(line), 1, line)
        self.assertEqual(self.git(self.origin, "rev-list", "--count", "--merges", "main"), "0")

    def race(self, times):
        """Another clone pushes just before each of the first `times` pushes; returns the list of pushes tried."""
        real, tried = notes.git, []

        def git(folder, *args):
            if args[0] == "push":
                tried.append(args)
                if len(tried) <= times:
                    self.other_pushes(FINDINGS, f"Race {len(tried)}.\n")
            return real(folder, *args)

        patch = mock.patch.object(notes, "git", git)
        patch.start()
        self.addCleanup(patch.stop)
        return tried

    def test_rejected_once_is_tried_again(self):
        tried = self.race(1)
        self.add()
        self.assertEqual(self.run_("push", "-m", "mine"), 0, self.out)
        self.assertEqual(len(tried), 2)
        self.assertEqual(self.head(), self.head(self.origin))

    def test_rejected_twice_gives_up(self):
        tried = self.race(5)
        self.add()
        self.assertEqual(self.run_("push", "-m", "mine"), 4)
        self.assertIn("not pushed", self.out)
        self.assertEqual(len(tried), 2)
        self.assertEqual(self.git(self.notes, "log", "-1", "--format=%s"), "mine")

    def test_no_network_keeps_the_commit_and_a_later_push_sends_it(self):
        self.add()
        self.origin.rename(self.tmp / "away.git")
        self.assertEqual(self.run_("push", "-m", "mine"), 4)
        self.assertIn("not pushed", self.out)
        self.assertEqual((self.status(), self.git(self.notes, "log", "-1", "--format=%s")), ("", "mine"))
        (self.tmp / "away.git").rename(self.origin)
        self.assertEqual(self.run_("push", "-m", "unused"), 0, self.out)
        self.assertEqual(self.head(), self.head(self.origin))

    def test_conflict_leaves_the_commit_and_no_rebase_behind(self):
        self.other_pushes("docs/plans/ENV-7.md", "Another plan.\n")
        self.add("plan:ENV-7")
        self.assertEqual(self.run_("push", "-m", "mine"), 4)
        self.assertIn("docs/plans/ENV-7.md", self.out)
        self.assertEqual(self.git(self.notes, "symbolic-ref", "--short", "HEAD"), "main")
        self.assertEqual((self.status(), self.git(self.notes, "log", "-1", "--format=%s")), ("", "mine"))


if __name__ == "__main__":
    unittest.main()
