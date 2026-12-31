"""scripts/check_personal.py (ENV-7): what it finds, what it leaves alone, and that it never prints a match.

Every string here is made up. One that a generic pattern matches is written in two pieces, so that this file, which
the check reads too, holds none (test_this_file_and_the_script_are_clean). Lists are built in a temporary folder.
"""
import bz2
import contextlib
import gzip
import importlib.util
import io
import json
import lzma
import os
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_personal.py"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cp = load("check_personal")

HOME = "/Users/" "zorblatt/work"
MAIL = "zorb.latt" "@zorbmail.com"
# id: (samples that are found, samples that are not)
SAMPLES = {
    "g1": ([HOME, "/home/" "zorblatt/x", "C:\\Users" "\\zorblatt\\x", "c:/Users" "/zorblatt",
            "C:\\\\Users" "\\\\zorblatt", "/users/" "zorblatt/x"],
           ["/Users/runner/x", "/Users/<name>/x", "/Users/$USER/x", "/home/user/x", "/Users/x", "/Users/...",
            "C:\\Users\\USERNAME\\x", "~/x"]),
    "g2": (["/Volumes/" "ZORB/x"], ["/Volumes/x/y", "/Volumes/DRIVE/y", "/Volumes/<drive>/y", "/Volumes/$D/y"]),
    "g3": (["1+zorb@users.noreply.github.com" ".zorbmail.com", MAIL, f"<{MAIL}>", f"Mail {MAIL}."],
           ["AppIcon60x60@2x.png", "@pytest.fixture", "noreply@anthropic.com", "noreply@github.com",
            "1+zorb@users.noreply.github.com", "a@example.com", "a@example.org", "a@example.net", "pkg@1.2.3"]),
    "g4": (["9.9." "9.10:443", "http://9.9." "9.10/", "100.64." "0.2", "It is 9.9." "9.10.", "9.9." "9.10. Then"],
           ["jdk-25.0.5.1", "203.0.113.5:443", "192.0.2.1", "198.51.100.7", "10.0.0.1", "192.168.1.2", "127.0.0.1",
            "1.1.1.1", "8.8.8.8", "8.8.4.4", "1.2.3.4", "5.6.7.8", "100.64.0.1", "999.1.1.1", "v9.9.9.10",
            "9.9.9.10-rc", "9.9.9.10.11", "It is 25.0.5.1.2."]),
    "g5": (["box.zorb-net" ".ts.net", "ZORB" ".TS.NET"], ["box.example.ts.net", "box.tail0000.ts.net", "*.ts.net"]),
    "g6": (["DESKTOP-" "AB12CD3", "LAPTOP-" "ZORB1", "WIN-" "AB12CD3"],
           ["WIN-AB1", "WIN-abcdefg", "DESKTOP-AB1", "DESKTOP-abcdefg", "MYDESKTOP-ABCDEFG"]),
    "g7": (["https://github.com/" "zorblatt/x", "raw.githubusercontent.com/" "zorblatt/x",
            "https://zorblatt" ".github.io/x", "api.github.com/repos/" "zorblatt/x"],
           ["github.com/torvalds/linux", "https://github.com/AdbAutoPlayer/x", "github.com/gogo/protobuf",
            "github.com/astral-sh/uv", "github.com/actions/checkout", "github.com/<owner>/x", "github.com/",
            "actions.github.io/x", "<owner>.github.io", "api.github.com/repos/gogo/x", "api.github.com/repos/{owner}/x",
            "api.github.com/user"]),
    "g8": (["02:00:5e:" "10:00:01", "02-00-5E-" "10-00-01"],
           ["02:00:5e:10:00", "02:00:5e:10:00:01:02", "12:30:45", "02:00-5e:10-00:01"]),
    "g9": (["2026-01-02 03:04 UTC", "2026-01-02T03:04:05Z", "03:04 UTC", "3:04 pm", "2 Jan 2026, 03:04 UTC",
            "2026-01-02 03:04", "2026-01-02 (03:04:05)", "2 January 2026 at 03:04", "03:04:05.678Z", "03:04 GMT",
            "03:04+0530", "03:04 -05:00", "03:04 local", "00:00-03:04 UTC", "2026-01-02 00:00:01",
            "2026-01-02 00:00 to 03:04 UTC"],
           ["2026-01-02 00:00 UTC", "2026-01-02T00:00:00Z", "00:00 UTC", "19:16 wall", "2:15 search", "asleep 0:00",
            "HH:MM UTC", "127.0.0.1:16384", "localhost:8080", "localhost:80 UTC", "2026-09-23, 07 h UTC",
            "2026-01-02", "2026-01-02: 12 of 34", "03:04 zones", "03:04 amber", "25:04 UTC"]),
    "g10": (["docs/findings.md", "(docs/journal.md#x)", "see ../docs/leads.md.", "docs/leads/LD-3.md", "docs/leads/",
             "(OPT-1, docs/sim/history-plan.md).", "docs/sim/speed-roadmap.md", "docs/roadmap-2026-12-16.md",
             "see `docs/sim/exploration-2026-12-05.md`", "../docs/roadmap-2026-12-16.md", "/repo/docs/a-2026-01-02.md",
             "https://github.com/<owner>/x/blob/main/docs/roadmap-2026-12-16.md", "WORK/docs/findings.md",
             "https://example.com/x and docs/roadmap-2026-12-16.md", "FRAMEWORK/docs/roadmap-2026-12-16.md",
             "file:///repo/docs/roadmap-2026-12-16.md", "https://GitHub.com/gogo/r/docs/roadmap-2026-12-16.md",
             "https://raw.githubusercontent.com/gogo/r/main/docs/roadmap-2026-12-16.md",
             "https://example.com,docs/roadmap-2026-12-16.md", "https://example.com|docs/roadmap-2026-12-16.md",
             "https://example.com;docs/roadmap-2026-12-16.md", "https://example.com/\ndocs/roadmap-2026-12-16.md",
             "notes-folder/docs/roadmap-2026-12-16.md", "/repo/docs/roadmap-2026-12-16.md"],
            ["NOTES/docs/findings.md", "NOTES/docs/leads/LD-3.md", "findings.md", "docs/leads", "docs/design.md",
             "docs/findings/x", "NOTES/docs/sim/history-plan.md", "NOTES/docs/sim/speed-roadmap.md",
             "NOTES/docs/roadmap-2026-12-16.md", "NOTES/docs/sim/exploration-2026-12-05.md", "history-plan.md",
             "docs/sim/optimizer.md#decided-2026-12-19", "docs/design.md, 2026-12-16", "docs/plans/a.md",
             "https://example.com/x/docs/release-2026-01-02", "WORK/docs/out-2026-01-02.png",
             "(`afk-work/docs/out-2026-01-02.png`)", "afk-work/docs/roadmap-2026-12-16.md",
             "https://example.com/docs/release-2026-01-02", "http://127.0.0.1:8000/docs/roadmap-2026-12-16.md",
             "https://gitlab.com/o/r/docs/roadmap-2026-12-16.md"]),
}
NO_NOTES = "notes: not available\n"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.list = self.tmp / "list" / "personal.list"
        self.list.parent.mkdir()
        self.values = self.tmp / "list" / "account-values.txt"
        self.replies = self.tmp / "list" / "reply-values.txt"
        self.notes = self.tmp / "notes"
        self.git("init", "-q")

    def env(self):
        # A hook's GIT_* variables would point these commands at the real repository.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GAMELAB_"))}
        return {**env, cp.TEST_VARIABLE: cp.TEST_SENTENCE, "GAMELAB_PERSONAL_LIST": str(self.list), "GIT_CONFIG_GLOBAL": os.devnull,
                "GAMELAB_ACCOUNT_VALUES": str(self.values), "GAMELAB_REPLY_VALUES": str(self.replies),
                "GAMELAB_NOTES_DIR": str(self.notes), "GAMELAB_WORK_DIR": str(self.tmp / "work")}

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env(), check=True, capture_output=True).stdout

    def write(self, name, data, add=True):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        if add:
            self.git("add", "-f", "--", name)
        return path

    def entries(self, *lines):
        self.list.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))

    def run_it(self, *args, stdin=b"", cwd=None, env=None, raw=False):
        """(exit code, output, errors). The line that says there is no notes folder is left out unless `raw`."""
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)], cwd=cwd or self.repo,
                           env={**self.env(), **(env or {})}, input=stdin, capture_output=True)
        out = r.stdout.decode("utf-8")
        return r.returncode, out if raw else out.replace(NO_NOTES, ""), r.stderr.decode("utf-8")

    def found(self, text, *lines):
        """The pattern ids found in `text` with these list entries."""
        patterns, _ = cp.parse_list("\n".join(lines).encode("utf-8"))
        data = text if isinstance(text, bytes) else text.encode("utf-8")
        return {p.id for _, p in cp.scan_data(data, patterns + cp.GENERIC)}


class NoPrivateFile(unittest.TestCase):
    def test_a_test_sees_no_list_values_or_notes_of_this_machine(self):
        self.assertEqual(cp.load_list(), ([], []))
        self.assertIsNone(cp.load_values())
        self.assertIsNone(cp.load_reply_values())
        self.assertIsNone(cp.notes_dir())
        with tempfile.TemporaryDirectory() as work:  # a work folder with an account in it is not checked blind
            p = subprocess.run([sys.executable, "-I", str(SCRIPT), "--text", os.devnull], capture_output=True, text=True,
                               env={**os.environ, "GAMELAB_WORK_DIR": work})
        self.assertEqual((p.returncode, p.stdout.splitlines()[1:]), (0, [NO_NOTES.strip(), "local list: none"]))


class LocalList(Case):
    def test_no_list_runs_the_generic_patterns_only(self):
        self.write("a.txt", "hello\n")
        code, out, _ = self.run_it()
        self.assertEqual((code, out), (0, "personal check: 0 of 10 patterns found in 1 files\nlocal list: none\n"))

    def test_require_local_without_a_usable_list(self):
        self.write("a.txt", "hello\n")
        self.assertEqual(self.run_it("--require-local")[0], 3)
        for content in ("", "# only\n\n  # comments\n", "allow:zorblatt\n"):
            self.list.write_text(content, encoding="utf-8")
            self.assertEqual(self.run_it("--require-local")[0], 3, content)
        self.entries("zorblatt")
        self.values.write_text("734 612\n", encoding="utf-8")
        self.replies.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.run_it("--require-local")[:2],
                         (0, "personal check: 0 of 11 patterns found in 1 files\n"
                             "account values: 0 of 3 values found in 0 files (1 logins; 0 lines allowed locally)\n"))

    def test_malformed_list_names_the_line_and_not_the_text(self):
        self.write("a.txt", "hello\n")
        for bad in (b"zqj", b"word:zqj", b"re:zqj(", b"re:(zqj)*", b"allow:", b"zqj\xff\xfezqj", b"zqj\0zqj"):
            self.list.write_bytes(b"# first\n" + bad + b"\n")
            code, out, err = self.run_it()
            self.assertEqual((code, out), (2, ""), bad)
            self.assertIn("line 2:", err)
            self.assertNotIn("zqj", err)

    def test_crlf_bom_trailing_spaces_and_a_repeated_entry(self):
        self.write("a.txt", "x\nthe zorblatt\n")
        self.list.write_bytes(b"\xef\xbb\xbfzorblatt  \r\n\r\nZorblatt\r\nother-one\t\r\n")
        code, out, _ = self.run_it()
        self.assertEqual((code, out), (1, "a.txt:2: listed string [L1]\n"
                                          "personal check: 1 of 12 patterns found in 1 files\n"))

    def test_short_literal_is_a_whole_word(self):
        for text in ("the zorb.", "zorb", "x_zorb_y", "\u4f5c\u8005zorb\u5199"):
            self.assertEqual(self.found(text, "zorb"), {"L1"}, text)
        for text in ("zorbs", "azorb", "zorb1", "\u00e9zorb"):
            self.assertEqual(self.found(text, "zorb"), set(), text)

    def test_long_literal_is_found_inside_a_word_unless_word(self):
        self.assertEqual(self.found("myzorblatt2", "zorblatt"), {"L1"})
        self.assertEqual(self.found("myzorblatt2", "word:zorblatt"), set())
        self.assertEqual(self.found("my-zorblatt", "word:zorblatt"), {"L1"})

    def test_five_characters_are_a_word_and_six_a_substring(self):
        self.assertEqual(self.found("myzorbl2", "zorbl"), set())
        self.assertEqual(self.found("my zorbl", "zorbl"), {"L1"})
        self.assertEqual(self.found("myzorbla2", "zorbla"), {"L1"})

    def test_unicode_forms_of_the_same_text(self):
        composed, decomposed = "zorbl\u00e9n", "zorble\u0301n"
        for text in (composed, decomposed, composed.upper(), "\uff5a\uff4f\uff52\uff42\uff4c\u00e9\uff4e",
                     "zor\u200bbl\u00e9n", "zorb\u00adl\u00e9n"):
            for entry in (composed, decomposed, "zorb\u200bl\u00e9n"):
                self.assertEqual(self.found(f"a\n{text}", entry), {"L1"}, ascii((text, entry)))
        self.assertEqual(self.found("a\u200bzorb", "zorb"), {"L1"})  # still a word of its own as written
        self.assertEqual(self.found("zorblen", composed), set())       # a documented limit
        self.assertEqual(self.found("\uff0fUsers\uff0f" "zorblatt"), {"g1"})
        patterns, _ = cp.parse_list(b"zorblatt")
        self.assertEqual([line for line, _ in cp.scan_text("\u200b\n\u00ad\nzorb\u200blatt\n", patterns)], [3])

    def test_any_case(self):
        for text in ("zorblatt", "ZORBLATT", "zOrBlAtT"):
            self.assertEqual(self.found(text, "Zorblatt", "re:zorb[l]at+"), {"L1", "L2"}, text)

    def test_utf16_and_binary_files(self):
        for data in ("a Zorblatt b".encode("utf-16-le"), "a Zorblatt b".encode("utf-16"),
                     "a Zorblatt b".encode("utf-16-be"), b"\x01" + "Zorblatt".encode("utf-16-le"),
                     b"\0\x01\xffzorblatt\0"):
            self.assertEqual(self.found(data, "zorblatt"), {"L1"}, data)
        name = "\u4f5c\u8005\u4f5c\u8005"  # no NUL byte: only the byte order mark tells
        self.assertEqual(self.found(b"\xff\xfe" + name.encode("utf-16-le"), name), {"L1"})
        self.assertEqual(self.found(b"\xe4\x9f" + "zorb".encode("utf-16-le") + b"\xe4\x9f", "zorb"), {"L1"})

    def test_allow_hides_nothing_in_files_and_texts(self):
        self.entries("zorblatt", "allow:zorblatt")
        self.write("a.txt", "zorblatt\n")
        self.assertEqual(self.run_it()[0], 1)
        self.assertEqual(self.run_it("--text", "-", stdin=b"zorblatt")[0], 1)
        self.assertEqual(self.run_it("--message", "a.txt")[0], 1)

    def test_main_checkout_answers_as_the_data_check(self):
        data_check = load("check_no_game_data")
        inner = self.tmp / "a" / ".claude" / "worktrees" / "w"
        inner.mkdir(parents=True)
        for marked in ((), (inner,), (inner, self.tmp / "a")):
            for d in marked:
                (d / ".analysis-root").touch()
            self.assertEqual(cp.main_checkout(str(inner)), data_check.main_checkout(str(inner)))
        self.assertEqual(cp.main_checkout(str(inner)), str(self.tmp / "a"))
        self.assertEqual(cp.main_checkout(), data_check.main_checkout())

    def test_where_the_list_is(self):
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.tmp)}):
            os.environ.pop("GAMELAB_PERSONAL_LIST", None)
            self.assertEqual(Path(cp.list_path()), self.tmp / "keys" / "personal.list")
            del os.environ["GAMELAB_WORK_DIR"]
            self.assertEqual(Path(cp.list_path()),
                             Path(cp.main_checkout()).parent / "afk-work" / "keys" / "personal.list")
            os.environ["GAMELAB_PERSONAL_LIST"] = str(self.list)
            self.assertEqual(Path(cp.list_path()), self.list)


class Generic(Case):
    def test_each_pattern_accepts_and_rejects(self):
        self.assertEqual(set(SAMPLES), {p.id for p in cp.GENERIC})
        for pid, (hits, clean) in SAMPLES.items():
            for text in hits:
                self.assertEqual(self.found(f"see {text} here"), {pid}, text)
            for text in clean:
                self.assertEqual(self.found(f"see {text} here"), set(), text)

    def test_this_file_and_the_script_are_clean(self):
        for path in (SCRIPT, Path(__file__)):
            report = cp.Report(cp.GENERIC)
            report.file("file", 1, path.relative_to(ROOT).as_posix(), path.read_bytes)
            self.assertEqual(report.found, set(), path.name)
            self.assertIn((path.relative_to(ROOT).as_posix(), "g10"), cp.ALLOWED)  # with its reason; no skip


class Files(Case):
    def test_a_hit_never_prints_the_text(self):
        self.entries("zorblatt")
        self.write("a.txt", f"one\n{HOME} {MAIL}\n")
        code, out, err = self.run_it()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["a.txt:2: listed string [L1]", "a.txt:2: home path with a user name [g1]",
                                            "a.txt:2: e-mail address [g3]",
                                            "personal check: 3 of 11 patterns found in 1 files"])
        self.assertNotIn("zorb", out + err)

    def test_a_hit_in_the_path_withholds_it(self):
        self.entries("zorblatt")
        self.write("a.txt", "x\n")
        path = self.write("docs/Zorblatt.md", "my zorblatt\n")
        code, out, _ = self.run_it()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[:2], ["tracked file #2 (path withheld), in its path: listed string [L1]",
                                                "tracked file #2 (path withheld):1: listed string [L1]"])
        path.unlink()
        code, out, err = self.run_it()
        self.assertIn("tracked file #2 (path withheld): cannot read", err)
        self.assertNotIn("orblatt", out + err)

    def test_an_unreadable_file_is_exit_2(self):
        self.write("a.txt", "x\n").unlink()
        self.assertEqual(self.run_it()[0], 2)

    def test_a_symbolic_link_is_read_as_its_target(self):
        os.symlink(HOME, self.repo / "link")
        self.git("add", "link")
        for args in ((), ("--staged",), ("link",)):
            code, out, _ = self.run_it(*args)
            self.assertEqual((code, out.splitlines()[0]), (1, "link:1: home path with a user name [g1]"), args)

    def test_an_archive_cannot_be_scanned(self):
        z, t = io.BytesIO(), io.BytesIO()
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a", "x")
        with tarfile.open(fileobj=t, mode="w") as f:
            f.addfile(tarfile.TarInfo("a"))
        kinds = [z.getvalue(), t.getvalue(), gzip.compress(b"x"), bz2.compress(b"x"), lzma.compress(b"x"),
                 lzma.compress(b"x", format=lzma.FORMAT_ALONE), b"7z\xbc\xaf\x27\x1c\0", b"\x28\xb5\x2f\xfd\0",
                 b"PK\x05\x06" + b"\0" * 18, b"PK\x07\x08PK\x03\x04"]
        for data in kinds:
            self.write("a.txt", data)
            code, out, _ = self.run_it()
            self.assertEqual((code, out.splitlines()[:2]),
                             (1, ["a.txt: cannot be scanned [archive]",
                                  "personal check: 0 of 10 patterns found in 1 files, 1 cannot be scanned"]))

    def test_an_allowed_pair_holds_for_its_file_and_pattern_only(self):
        def ids(path, text):
            report = cp.Report(cp.GENERIC)
            with mock.patch("builtins.print"):
                report.file("file", 1, path, lambda: text.encode("utf-8"))
            return report.found
        with mock.patch.dict(cp.ALLOWED, {("third/a.py", "g1"): "a test"}):
            self.assertEqual(ids("third/a.py", HOME), set())
            self.assertEqual(ids("third/a.py", MAIL), {"g3"})
            self.assertEqual(ids("third/b.py", HOME), {"g1"})

    def test_a_time_of_day_counts_in_prose_only(self):
        stamp = "at 2026-01-02 03:04 UTC\n"
        for name in ("a.py", "tests/data.txt", "uv.lock"):
            self.write(name, stamp + HOME)
        self.write("b.md", stamp)
        self.write("C.MD", stamp)
        kinds = {"g1": "home path with a user name [g1]", "g9": "time of day of an event [g9]"}
        for args in ((), ("--staged",)):
            self.assertEqual(sorted(self.run_it(*args)[1].splitlines()[:-2]), sorted(
                [f"{name}:2: {kinds['g1']}" for name in ("a.py", "tests/data.txt", "uv.lock")]
                + [f"{name}:1: {kinds['g9']}" for name in ("b.md", "C.MD")]))
        self.assertEqual(self.run_it("--text", "a.py")[1].splitlines()[0], f"text:1: {kinds['g9']}")
        self.assertEqual(self.run_it("--message", "b.md")[1].splitlines()[0], f"message:1: {kinds['g9']}")
        report = cp.Report(cp.GENERIC)
        with mock.patch.dict(cp.ALLOWED, {("b.md", "g9"): "a test"}), mock.patch("builtins.print"):
            report.file("file", 1, "b.md", stamp.encode)
            self.assertEqual(report.found, set())
            report.file("file", 1, "c.md", stamp.encode)
            self.assertEqual(report.found, {"g9"})

    def test_staged_reads_the_index(self):
        self.write("a.txt", HOME)
        self.write("a.txt", "clean\n", add=False)
        self.write("b.txt", HOME, add=False)
        self.assertEqual(self.run_it("--staged")[:2],
                         (1, "a.txt:1: home path with a user name [g1]\n"
                             "personal check: 1 of 10 patterns found in 1 files\nlocal list: none\n"))
        self.assertEqual(self.run_it()[0], 0)

    def test_staged_reads_a_renamed_file_and_a_changed_type(self):
        self.entries("zorblatt")
        env = {**self.env(), **identity_env()}
        self.write("a.txt", "the same text\n" * 9)
        self.write("b.txt", "x\n")
        subprocess.run(["git", "commit", "-q", "--no-gpg-sign", "-m", "x"], cwd=self.repo, env=env, check=True)
        self.git("mv", "a.txt", "zorblatt.txt")
        self.assertEqual(self.run_it("--staged")[1].splitlines(),
                         ["staged file #1 (path withheld), in its path: listed string [L1]",
                          "personal check: 1 of 11 patterns found in 1 files"])
        self.git("mv", "zorblatt.txt", "a.txt")
        (self.repo / "b.txt").unlink()
        os.symlink(HOME, self.repo / "b.txt")
        self.git("add", "b.txt")
        self.assertIn("b.txt:1: home path with a user name [g1]", self.run_it("--staged")[1])

    def test_a_submodule_is_refused(self):
        self.git("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},sub")
        for make in (lambda: None, (self.repo / "sub").mkdir):
            make()
            for args in ((), ("--staged",), ("sub",)):
                code, _, err = self.run_it(*args)
                self.assertEqual(code, 2, args)
                self.assertIn("sub: a submodule, refused on purpose", err)

    def test_a_path_outside_the_repository_is_not_printed(self):
        folder = self.tmp / "zorblatt-private"
        folder.mkdir()
        (folder / "note.txt").write_text(HOME, encoding="utf-8")
        for name in (folder / "note.txt", "../zorblatt-private/note.txt", folder / "missing.txt"):
            code, out, err = self.run_it(name)
            self.assertEqual(code, 2 if "missing" in str(name) else 1)
            self.assertNotIn("private", out + err)
            self.assertNotIn(str(self.tmp), out + err)
        self.assertEqual(self.run_it(folder / "note.txt")[1].splitlines()[0],
                         "note.txt:1: home path with a user name [g1]")

    def test_named_paths(self):
        a = self.write("a.txt", HOME)
        self.write("b.txt", "x")
        self.assertEqual(self.run_it("b.txt")[0], 0)
        self.assertEqual(self.run_it("a.txt", "b.txt")[0], 1)
        self.assertEqual(self.run_it("missing.txt")[0], 2)
        self.assertEqual(self.run_it(".")[0], 2)
        self.assertEqual(self.run_it(a)[1].splitlines()[0], "a.txt:1: home path with a user name [g1]")

    def test_a_sub_folder_still_scans_the_whole_tree(self):
        self.write("a.txt", HOME)
        self.write("sub/b.txt", "x")
        self.assertIn("in 2 files", self.run_it(cwd=self.repo / "sub")[1])

    def test_outside_a_checkout_is_exit_2(self):
        self.assertEqual(self.run_it(cwd=self.list.parent)[0], 2)

    def test_the_file_count_is_git_ls_files(self):
        r = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True)
        if r.returncode:
            self.skipTest("not a git checkout")
        code, out, _ = self.run_it(cwd=ROOT)
        self.assertIn(code, (0, 1, 2))
        self.assertIn(f"patterns found in {len(r.stdout.splitlines())} files", out)


class AccountValues(Case):
    """The accounts' own numbers (--values): every number here is made up."""

    def logins(self, *lines):
        self.values.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    def rules(self, text, *lines):
        """{line number: the rules that hit} of `text` with these logins."""
        out = {}
        for line, rule in cp.scan_values(text, cp.parse_values("\n".join(lines).encode("ascii"))):
            out.setdefault(line, set()).add(rule)
        return out

    def test_one_long_exact_number_is_a_hit(self):
        self.assertEqual(self.rules("a\nb 98765 c", "98765 41"), {2: {cp.ONE}})
        self.assertEqual(self.rules("987650000", "987650000"), {1: {cp.ONE}})
        self.assertEqual(self.rules("\n98765\n\n98765\n98765", "98765"), {2: {cp.ONE}, 4: {cp.ONE}, 5: {cp.ONE}})
        # 4 digits, 3 significant digits, round
        self.assertEqual(self.rules("9876\n98700\n50000", "9876 98700 50000"), {})

    def test_two_values_of_one_login_on_a_line(self):
        self.assertEqual(self.rules("734 612\n734\n612", "734 612"), {1: {cp.SEVERAL}})
        self.assertEqual(self.rules("98700 120", "120 98700"), {1: {cp.SEVERAL}})  # 3 and 2 significant digits
        self.assertEqual(self.rules("98765 612", "98765 612"), {1: {cp.ONE, cp.SEVERAL}})

    def test_what_is_no_pair(self):
        self.assertEqual(self.rules("734 734", "734 612"), {})
        self.assertEqual(self.rules("734 918", "734 612", "918 745"), {})   # of two logins
        self.assertEqual(self.rules("734 200 5000", "734 200 5000"), {})    # round
        self.assertEqual(self.rules("734 41", "734 41"), {})                # 2 digits
        self.assertEqual(self.rules("734\n612", "734 612"), {})

    def test_a_number_is_read_whole(self):
        for text in ("98,765", "98_765", "(98765)", "98765.", "98765, 1", "=98765;", "\"98765\"", "1..98765", "-98765",
                     "98765\u5173", "\uff19\uff18765"):
            self.assertEqual(self.rules(text, "98765"), {1: {cp.ONE}}, text)
        for text in ("198765", "987654", "1.98765", "98765.5", "1.98765.2", "v98765", "98765k", "0x98765", "a98765f",
                     "98,765.5", "1,098,765", "98_7651", "x_98765", "098765"):
            self.assertEqual(self.rules(text, "98765"), {}, text)
        self.assertEqual(self.rules("1,234 1_235", "1234 1235"), {1: {cp.SEVERAL}})
        self.assertEqual(self.rules("[7341,6120,5]", "7341 6120"), {1: {cp.SEVERAL}})

    def test_empty_login_lines_and_one_login(self):
        self.write("a.txt", "734 612\n")
        for lines, logins in ((["734 612"], 1), (["", "734 612", "", "918 745"], 2)):
            self.logins(*lines)
            code, out, _ = self.run_it()
            self.assertEqual(code, 1)
            self.assertIn("a.txt:1 [account values]\n", out)
            self.assertIn(f"account values: 2 of {2 * logins}"
                          f" values found in 1 files ({logins} logins; 0 lines allowed locally)\n", out)
        for lines in ([], ["", "41 200"]):
            self.logins(*lines)
            code, out, _ = self.run_it()
            self.assertEqual(code, 0)
            self.assertIn("account values: 0 of 0 values found in 0 files (0 logins; 0 lines allowed locally)\n", out)

    def test_a_missing_file(self):
        self.write("a.txt", "734 612\n")
        self.entries("zorblatt")
        code, out, _ = self.run_it()
        self.assertEqual((code, out), (0, "personal check: 0 of 11 patterns found in 1 files\n"))
        code, out, err = self.run_it("--require-local")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("no values file", err)
        self.assertEqual(self.run_it("--values", self.tmp / "none")[0], 2)
        self.logins("918 745")
        self.replies.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.run_it("--require-local")[0], 0)

    def test_the_option_goes_before_the_default_file(self):
        self.write("a.txt", "734 612\n")
        self.logins("918 745")
        other = self.tmp / "other.txt"
        other.write_text("734 612\n", encoding="utf-8")
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(self.run_it("--values", other)[0], 1)

    def test_the_default_file_is_beside_the_list(self):
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.tmp / "work")}):
            os.environ.pop("GAMELAB_ACCOUNT_VALUES", None)
            self.assertIsNone(cp.load_values())
            (self.tmp / "work" / "keys").mkdir(parents=True)
            (self.tmp / "work" / "keys" / "account-values.txt").write_text("734 612\n", encoding="utf-8")
            self.assertEqual(cp.load_values().every, {"734", "612"})

    def test_a_malformed_file_names_the_line_and_not_the_text(self):
        self.write("a.txt", "hello\n")
        for bad in ("734 zqj", "734,612", "7.5", "-734"):
            self.logins("918 745", bad)
            code, out, err = self.run_it()
            self.assertEqual((code, out), (2, ""), bad)
            self.assertIn("account values, line 2:", err)
            self.assertNotIn(bad, err)

    def test_every_mode_that_reads_content(self):
        self.logins("98765 734 612")
        text = self.tmp / "text.txt"
        text.write_text("one\n98,765\n", encoding="utf-8")
        name = self.write("a.txt", "98765\n")
        for args in ((), ("--staged",), (name,), ("--text", text), ("--message", text)):
            code, out, _ = self.run_it(*args)
            self.assertEqual(code, 1, args)
            self.assertIn("[account value]", out)
            self.assertIn("account values: 1 of 3 values found in 1 files (1 logins; 0 lines allowed locally)", out)
            self.assertNotIn("98765", out)
            self.assertNotIn("98,765", out)
        self.assertEqual(self.run_it(self.write("98765.txt", "x\n"))[0], 0)  # a path is not content

    def test_a_commit_and_its_message(self):
        self.logins("98765 734 612")
        self.write("a.txt", "734 612\n")
        env = {**self.env(), "TZ": "UTC"}
        for role in ("AUTHOR", "COMMITTER"):
            env.update({f"GIT_{role}_NAME": "x", f"GIT_{role}_EMAIL": "1+x@users.noreply." "github.com"})
        subprocess.run(["git", "commit", "-q", "-m", "count 98765"], cwd=self.repo, env=env, check=True)
        code, out, _ = self.run_it("--commits", "HEAD")
        self.assertEqual(code, 1)
        self.assertRegex(out, r"commit [0-9a-f]{12}, message:1 \[account value\]\n")
        self.assertRegex(out, r"commit [0-9a-f]{12}, a\.txt:1 \[account values\]\n")

    def test_an_allowed_pair_names_one_rule(self):
        self.logins("98765 734 612")
        self.write("a.txt", "98765 734\n")
        for rule, left in ((cp.ONE, cp.SEVERAL), (cp.SEVERAL, cp.ONE)):
            report = cp.Report(cp.GENERIC, values=cp.load_values(str(self.values)))
            out = io.StringIO()
            with mock.patch.dict(cp.ALLOWED, {("a.txt", rule): "made up"}), contextlib.redirect_stdout(out):
                report.data("a.txt", b"98765 734\n", ("a.txt",))
                report.data("b.txt", b"x\n", ("b.txt",))
            self.assertEqual(out.getvalue(), f"a.txt:1 [{left}]\n")

    def test_utf_16_and_a_long_line(self):
        self.logins("98765 734 612")
        self.write("a.txt", "98765\n".encode("utf-16"))
        self.assertIn("a.txt:1 [account value]", self.run_it()[1])
        for filler in ("1,", "1 ", "a", "1", "1_"):
            line = filler * (10000 // len(filler))
            began = time.monotonic()
            self.assertEqual(self.rules(f"{line} 734 x 612 {line}\n", "734 612"), {1: {cp.SEVERAL}})
            self.assertLess(time.monotonic() - began, 2)

    def test_the_reply_values_are_found_alone(self):
        self.replies.write_text("98765\n734\n98700\n7654321\n\n", encoding="utf-8")
        self.write("a.txt", "98,765\n734 7654\n98700\n7654321 734612\n")
        for lines, every, logins in ((None, 2, 0), (("734 612", "7654321"), 4, 2)):
            if lines:
                self.logins(*lines)
            code, out, _ = self.run_it()
            self.assertEqual(code, 1)
            self.assertEqual(out.splitlines()[:2], ["a.txt:1 [account value]", "a.txt:4 [account value]"])
            self.assertIn(f"account values: 2 of {every} values found in 1 files ({logins} logins; "
                          "0 lines allowed locally)\n", out)
            self.assertNotIn("98765", out)
        self.write("a.txt", "734 7654\n")
        self.assertEqual(self.run_it()[0], 0)  # no pair with a number of the replies

    def test_a_reply_value_can_be_allowed(self):
        self.replies.write_text("98765\n", encoding="utf-8")
        self.logins("734 612")
        self.write("a.py", "colour 98765\n")
        self.assertEqual(self.run_it()[0], 1)
        self.assertEqual(self.run_it("--allow-value", "a.py:1", "--reason", "colour")[0], 0)
        code, out, _ = self.run_it()
        self.assertEqual(code, 0)
        self.assertIn("0 of 3 values found in 0 files (1 logins; 1 lines allowed locally)", out)

    def test_require_local_without_the_reply_values(self):
        self.write("a.txt", "hello\n")
        self.entries("zorblatt")
        self.logins("734 612")
        self.assertEqual(self.run_it()[0], 0)
        code, out, err = self.run_it("--require-local")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("no reply values file", err)
        for empty in ("", "\n\n", "9876\n98700\n"):  # nothing that the check would compare
            self.replies.write_text(empty, encoding="utf-8")
            code, out, err = self.run_it("--require-local")
            self.assertEqual((code, out), (3, ""), empty)
            self.assertIn("tools.accounts seeds", err)
        self.replies.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.run_it("--require-local")[0], 0)
        self.values.unlink()
        self.assertIn("no values file", self.run_it("--require-local")[2])  # the values file is still needed

    def test_a_malformed_reply_file_names_the_line_and_not_the_text(self):
        self.write("a.txt", "hello\n")
        for bad in ("98765 98766", "-98765", "zqj", "9.8765"):
            self.replies.write_text(f"98767\n{bad}\n", encoding="utf-8")
            code, out, err = self.run_it()
            self.assertEqual((code, out), (2, ""), bad)
            self.assertIn("reply values, line 2:", err)
            self.assertNotIn(bad, err)

    def test_the_default_reply_file_is_beside_the_list(self):
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.tmp / "work")}):
            os.environ.pop("GAMELAB_REPLY_VALUES", None)
            self.assertIsNone(cp.load_reply_values())
            (self.tmp / "work" / "keys").mkdir(parents=True)
            (self.tmp / "work" / "keys" / "reply-values.txt").write_text("98765\n", encoding="utf-8")
            self.assertEqual(cp.load_reply_values(), {"98765"})

    def test_selftest_plants_both_rules(self):
        self.assertIn("selftest: 2 of 2 account value rules detected\n", self.run_it("--selftest")[1])
        out = io.StringIO()
        with mock.patch.object(cp, "scan_values", return_value={}), contextlib.redirect_stdout(out):
            self.assertEqual(cp.selftest([]), 1)
        self.assertIn("selftest: 0 of 2 account value rules detected", out.getvalue())


class AllowedLines(Case):
    """--allow-value: account numbers that stand on a line by chance. Every number here is made up."""
    LINE = "COLOUR = (98765, 1)"

    def setUp(self):
        super().setUp()
        self.entries("zorblatt")
        self.values.write_text("98765 734 612\n", encoding="utf-8")
        self.file = self.write("a.py", f"x\n{self.LINE}\n")
        self.allow = self.values.with_suffix(".allow")

    def add(self, place="a.py:2", *more, reason="colour"):
        return self.run_it("--allow-value", place, "--reason", reason, *more)

    def summary(self, *args, **kw):
        """(exit code, the lines that hit, K)."""
        code, out, _ = self.run_it(*args, **kw)
        k = re.search(r"logins; (\d+) lines allowed locally\)", out)
        return code, [line for line in out.splitlines() if "[account" in line], int(k[1])

    def test_an_allowed_line_is_no_hit(self):
        self.assertEqual(self.summary(), (1, ["a.py:2 [account value]"], 0))  # no allow file
        self.assertEqual(self.add()[:2], (0, "allow file: 1 added, 1 lines\n"))
        code, out, _ = self.run_it()
        self.assertEqual((code, out), (0, "personal check: 0 of 11 patterns found in 1 files\n"
                                          "account values: 0 of 3 values found in 0 files (1 logins; 1 lines allowed "
                                          "locally)\n"))
        self.assertEqual(self.add()[:2], (0, "allow file: 0 added, 1 lines\n"))
        self.assertEqual(stat.S_IMODE(self.allow.stat().st_mode), 0o600)
        text = self.allow.read_text(encoding="utf-8")
        self.assertRegex(text, r"\A[0-9a-f]{64} colour\n\Z")

    def test_both_rules_on_one_line(self):
        self.write("a.py", "98765 734\n")
        self.assertEqual(len(self.summary()[1]), 2)
        self.assertEqual(self.add("a.py:1")[0], 0)
        self.assertEqual(self.summary(), (0, [], 1))

    def test_a_reason_is_needed(self):
        for reason in ("", "  ", "\u200b", "a\x07b"):
            code, out, err = self.add(reason=reason)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("needs a --reason", err)
        self.assertEqual(self.run_it("--allow-value", "a.py:2")[0], 2)
        self.assertEqual(self.run_it("--reason", "colour")[0], 2)
        self.assertFalse(self.allow.exists())
        self.assertEqual(self.add(reason=" two\n words ")[0], 0)
        self.assertTrue(self.allow.read_text(encoding="utf-8").endswith(" two words\n"))

    def test_an_edited_or_moved_line(self):
        self.add()
        self.write("a.py", f"x\n{self.LINE} \n")
        self.assertEqual(self.summary(), (1, ["a.py:2 [account value]"], 0))
        self.write("a.py", f"x\ny\n\n{self.LINE}\r\n")  # further down in the same file: the same path and text
        self.assertEqual(self.summary(), (0, [], 1))
        self.write("a.py", "x\n")
        self.write("b.py", f"{self.LINE}\n")
        self.assertEqual(self.summary(), (1, ["b.py:1 [account value]"], 0))

    def test_only_the_count_is_printed(self):
        self.add(reason="zqjreason")
        for args in ((), ("--staged",), ("--allow-value", "a.py:2", "--reason", "again")):
            code, out, err = self.run_it(*args)
            self.assertEqual(code, 0)
            for secret in ("zqjreason", self.allow.read_text(encoding="utf-8")[:12], "98765"):
                self.assertNotIn(secret, out + err)

    def test_another_checkout_and_the_history(self):
        self.add()
        env = {**self.env(), **identity_env()}
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.repo, env=env, check=True)
        self.assertEqual(self.summary("--commits", "HEAD"), (0, [], 1))
        other = self.tmp / "other"
        subprocess.run(["git", "clone", "-q", str(self.repo), str(other)], env=env, check=True)
        self.assertEqual(self.summary(cwd=other), (0, [], 1))
        self.assertEqual(self.summary(other / "a.py", cwd=other), (0, [], 1))
        self.write("b.py", f"x\n{self.LINE}\n")  # the same blob under a path that is not allowed
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.repo, env=env, check=True)
        self.assertEqual(self.summary("--all-refs")[0], 1)
        self.add("b.py:2")
        self.assertEqual(self.summary("--all-refs"), (0, [], 2))

    def test_ci_does_not_read_it(self):
        self.add()
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.repo, env={**self.env(), **identity_env()},
                       check=True)
        head = self.git("rev-parse", "HEAD").decode().strip()
        event = self.tmp / "event.json"
        event.write_text(json.dumps({"before": "0" * 40, "after": head}), encoding="utf-8")
        for content in (None, "malformed\n"):
            if content:
                self.allow.write_text(content, encoding="utf-8")
            code, hits, k = self.summary("--ci", env={"GITHUB_EVENT_PATH": str(event)})
            self.assertEqual((code, len(hits), k), (1, 2, 0))

    def test_a_text_has_no_allowance(self):
        self.add()
        self.assertEqual(self.summary("--text", "a.py")[0], 1)
        self.assertEqual(self.summary("--message", "a.py")[0], 1)

    def test_the_file_follows_the_values_file(self):
        other = self.tmp / "other-values.txt"
        other.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.add("a.py:2", "--values", other)[0], 0)
        self.assertTrue((self.tmp / "other-values.allow").exists())
        self.assertFalse(self.allow.exists())
        self.assertEqual(self.summary("--values", other), (0, [], 1))
        self.assertEqual(self.summary()[0], 1)

    def test_a_malformed_file_names_the_line_and_not_the_text(self):
        for bad in ("zqj", "a" * 64, "a" * 64 + "  ", "a" * 63 + " zqj"):
            self.allow.write_text(f"{'b' * 64} colour\n\n{bad}\n", encoding="utf-8")
            code, out, err = self.run_it()
            self.assertEqual((code, out), (2, ""), bad)
            self.assertIn("allow file, line 3:", err)
            self.assertNotIn("zqj", err)

    def test_what_cannot_be_allowed(self):
        outside = self.tmp / "out.py"
        outside.write_text(self.LINE, encoding="utf-8")
        for place in ("a.py:1", "a.py:9", "a.py:0", "a.py", "a.py:x", ":2", "none.py:2", f"{outside}:1"):
            code, out, _ = self.add(place)
            self.assertEqual((code, out), (2, ""), place)
        self.assertFalse(self.allow.exists())
        self.values.unlink()
        self.assertEqual(self.add()[0], 2)

    def test_never_inside_a_source_tree(self):
        (self.repo / ".analysis-root").touch()
        values = self.repo / "values.txt"
        values.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.add("a.py:2", "--values", values)[0], 2)
        self.assertFalse((self.repo / "values.allow").exists())

    def test_from_a_subfolder(self):
        self.write("sub/b.py", f"{self.LINE}\n")
        self.assertEqual(self.run_it("--allow-value", "b.py:1", "--reason", "colour", cwd=self.repo / "sub")[0], 0)
        self.assertEqual(self.summary(), (1, ["a.py:2 [account value]"], 1))


class Notes(Case):
    """Notes paths (g10) and lines copied from a notes file (--notes). Every line here is made up."""
    LONG = "The made-up battle 7 of the Zorblatt list took 12 seconds longer."
    NAMES = ("docs/findings.md", "docs/journal.md", "docs/leads.md", "docs/leads/LD-1.md", "docs/leads/TEMPLATE.md",
             "docs/roadmap-2026-12-16.md", "docs/sim/exploration-2026-12-05.md", "docs/sim/history-plan.md",
             "docs/sim/speed-roadmap.md", "docs/mod/a.md", "docs/plans/a/b.md", "docs/reviews/a.md", "docs/split/a.md")

    def note(self, name, *lines):
        path = self.notes / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    def test_a_notes_path_in_the_tree(self):
        for name in self.NAMES:
            self.assertTrue(cp.is_notes_path(name), name)
            self.write(name, "x\n")
        for name in ("docs/design.md", "docs/sim/rules.md", "docs/leads", "tools/plans/a.md", "docs/sim/README.md",
                     "tests/2026-12-05.md", "docs/README.md"):
            self.assertFalse(cp.is_notes_path(name), name)
        code, out, _ = self.run_it()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[:-2], [f"{n}, in its path: notes path [g10]" for n in sorted(self.NAMES)])

    @unittest.skipUnless((ROOT / ".git").exists(), "not a git checkout")
    def test_this_repository_holds_and_names_no_notes_file(self):
        names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, env=self.env(), check=True,
                               capture_output=True).stdout.decode("utf-8").split("\0")
        report, out = cp.Report([p for p in cp.GENERIC if p.id == "g10"]), io.StringIO()
        with contextlib.redirect_stdout(out):
            for number, name in enumerate(filter(None, names), 1):
                if os.path.lexists(ROOT / name):  # a file that is deleted and not yet committed
                    report.file("file", number, name, lambda: cp.read_working(ROOT / name))
        self.assertGreater(len(names), 100)
        self.assertNotIn("[g10]", out.getvalue())

    def test_a_notes_path_in_a_commit(self):
        self.write("docs/plans/a.md", HOME)
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.repo, env={**self.env(), **identity_env()},
                       check=True)
        out = self.run_it("--commits", "HEAD")[1]
        self.assertRegex(out, r"commit [0-9a-f]{12}, docs/plans/a\.md, in its path: notes path \[g10\]\n")
        self.assertRegex(out, r"commit [0-9a-f]{12}, docs/plans/a\.md:1: home path")

    def test_a_personal_notes_path_is_withheld(self):
        self.entries("zorblatt")
        self.write("docs/plans/zorblatt.md", "x\n")
        out = self.run_it()[1]
        self.assertIn("tracked file #1 (path withheld), in its path: notes path [g10]\n", out)
        self.assertNotIn("zorblatt", out)

    def test_a_copied_line(self):
        self.note("docs/findings.md", self.LONG, "", "short 1", f"- {self.LONG}")
        self.note("docs/design.md", "No notes file, so this line of more than sixty characters counts 0 times.")
        self.write("a.md", f"x\n  {self.LONG.upper().replace(' ', '   ')}  \n{self.LONG}!\n")
        self.write("b.md", "No notes file, so this line of more than sixty characters counts 0 times.\n")
        code, out, _ = self.run_it()
        self.assertEqual((code, out), (1, "a.md:2 [notes line]\npersonal check: 0 of 10 patterns found in 2 files\n"
                                          "notes: 0 of 1 notes files in the tree, 1 of 2 notes lines found in 1 files\n"
                                          "local list: none\n"))

    def test_what_a_line_needs(self):
        exact = "7" + "x" * 59
        self.note("docs/findings.md", exact, "7" + "y" * 58, "z" * 80)
        self.write("a.md", f"{'7' + 'y' * 58}\n{'z' * 80}\n")
        code, out, _ = self.run_it()
        self.assertEqual(code, 0)
        self.assertIn("notes: 0 of 1 notes files in the tree, 0 of 1 notes lines found in 0 files\n", out)
        self.write("a.md", exact)
        self.assertEqual(self.run_it()[0], 1)
        # 60 characters only because of its white space
        self.assertEqual(cp.notes_lines("7" + " " * 80 + "x"), {})

    def test_a_line_in_two_notes_files_counts_once(self):
        self.note("docs/findings.md", self.LONG)
        self.note("docs/leads/LD-1.md", self.LONG)
        self.write("a.md", self.LONG)
        self.write("b.md", f"{self.LONG}\n{self.LONG}\n")
        self.write("docs/leads/LD-1.md", "x\n")
        out = self.run_it()[1]
        self.assertEqual(out.count("[notes line]"), 3)
        self.assertIn("notes: 1 of 2 notes files in the tree, 1 of 1 notes lines found in 2 files\n", out)

    def test_every_mode_that_compares(self):
        self.note("docs/findings.md", self.LONG)
        name = self.write("a.md", self.LONG)
        text = self.tmp / "text.txt"
        text.write_text(self.LONG, encoding="utf-8")
        subprocess.run(["git", "commit", "-q", "-m", self.LONG], cwd=self.repo, env={**self.env(), **identity_env()},
                       check=True)
        head = self.git("rev-parse", "HEAD").decode().strip()
        self.write("b.md", self.LONG)
        for args, count in (((), 2), (("--staged",), 1), ((name,), 1), (("--text", text), 1), (("--message", text), 1),
                            (("--commits", "HEAD", "--require-notes"), 2), (("--all-refs",), 2),
                            (("--push", "origin", "x"), 2)):
            code, out, _ = self.run_it(*args, stdin=f"refs/heads/x {head} refs/heads/x {'0' * 40}\n".encode())
            self.assertEqual((code, out.count("[notes line]")), (1, count), args)
            self.assertNotIn("made-up", out)
        for args in (("--identity",), ("--selftest",)):
            self.assertNotIn("notes:", self.run_it(*args, raw=True)[1])

    def test_no_notes_folder(self):
        self.entries("zorblatt")
        self.write("a.md", "x\n")
        code, out, _ = self.run_it(raw=True)
        self.assertEqual((code, out.count(NO_NOTES)), (0, 1))
        for args in (("--require-notes",), ("--notes", self.tmp / "none", "--require-notes"),
                     ("--commits", "HEAD", "--require-notes")):
            code, out, err = self.run_it(*args, raw=True)
            self.assertEqual((code, out), (3, ""), args)
            self.assertIn("no notes", err)
        self.assertEqual(self.run_it("--notes", self.tmp / "none")[0], 2)
        self.notes.mkdir()
        self.assertIn("notes: 0 of 0 notes files in the tree", self.run_it()[1])
        self.assertEqual(self.run_it("--require-notes")[0], 3)
        self.note("docs/findings.md", "short 1")
        self.assertEqual(self.run_it("--require-notes")[0], 3)
        self.note("docs/findings.md", self.LONG)
        self.assertEqual(self.run_it("--require-notes")[0], 0)

    def test_the_option_goes_before_the_default_folder(self):
        self.note("docs/findings.md", "short 1")
        self.write("a.md", self.LONG)
        other = self.tmp / "other"
        (other / "docs").mkdir(parents=True)
        (other / "docs" / "journal.md").write_text(self.LONG, encoding="utf-8")
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(self.run_it("--notes", other)[0], 1)

    def test_an_allowed_notes_line(self):
        out = io.StringIO()
        report = cp.Report(cp.GENERIC, notes=cp.Notes({"docs/findings.md"}, set(cp.notes_lines(self.LONG))))
        with mock.patch.dict(cp.ALLOWED, {("a.md", cp.NOTES_LINE): "made up"}), contextlib.redirect_stdout(out):
            report.data("a.md", self.LONG.encode(), ("a.md",))
            self.assertEqual((out.getvalue(), report.found_notes), ("", set()))
            report.data("b.md", self.LONG.encode(), ("b.md",))
        self.assertEqual(out.getvalue(), "b.md:1 [notes line]\n")

    def test_ci_does_not_need_the_notes(self):
        self.write("a.md", "x\n")
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.repo, env={**self.env(), **identity_env()},
                       check=True)
        head = self.git("rev-parse", "HEAD").decode().strip()
        event = self.tmp / "event.json"
        event.write_text(json.dumps({"before": "0" * 40, "after": head}), encoding="utf-8")
        code, out, _ = self.run_it("--ci", env={"GITHUB_EVENT_PATH": str(event)}, raw=True)
        self.assertEqual((code, out.count(NO_NOTES)), (0, 1))

    def test_the_folder_is_the_one_gamelab_uses(self):
        from gamelab import paths
        self.assertEqual(cp.NOTES_DIR_NAME, paths.NOTES_DIR_NAME)
        marked, outer = self.tmp / "marked", self.tmp / "outer"
        for folder in (marked, outer / "notes"):
            folder.mkdir(parents=True)
            (folder / ".analysis-root").touch()
        (marked / "inside").mkdir()
        self.notes.mkdir()
        (self.tmp / "link").symlink_to(self.notes)
        (self.tmp / "a-file").write_text("x", encoding="utf-8")
        places = [None, self.notes, self.tmp / "none", self.tmp / "link", self.tmp / "a-file", marked,
                  marked / "inside", marked / "none", outer / "notes", ROOT, paths.main_checkout(),
                  paths.main_checkout() / "docs", ROOT / "docs", "~", "~/no-such-notes-folder"]
        refused = 0
        for place in places:
            with mock.patch.dict(os.environ, {"GAMELAB_NOTES_DIR": str(place or "")}):
                try:
                    want = paths.notes_dir()
                except paths.InsideRepoError:
                    refused += 1
                    with self.assertRaises(cp.Unusable, msg=place):
                        cp.notes_dir()
                else:
                    self.assertEqual(cp.notes_dir(), want and str(want), place)
        self.assertGreaterEqual(refused, 5)
        self.entries("zorblatt")
        code, out, err = self.run_it("--notes", marked / "inside")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("inside a source tree", err)


class Texts(Case):
    def test_message(self):
        msg = self.repo / "msg"
        msg.write_text(f"Fix\n\n# On branch main\n\nCo-Authored-By: A Model <noreply@anthropic.com>\n",
                       encoding="utf-8")
        self.assertEqual(self.run_it("--message", msg)[:2],
                         (0, "personal check: 0 of 10 patterns found in 1 texts\nlocal list: none\n"))
        msg.write_text(f"Fix\n# kept\nCo-Authored-By: A <{MAIL}>\n", encoding="utf-8")
        code, out, _ = self.run_it("--message", msg)
        self.assertEqual((code, out.splitlines()[0]), (1, "message:3: e-mail address [g3]"))
        msg.write_text(f"Fix\n\n#{HOME}\n", encoding="utf-8")  # `git commit -m` keeps this line
        self.assertEqual(self.run_it("--message", msg)[1].splitlines()[0],
                         "message:3: home path with a user name [g1]")

    def test_text(self):
        code, out, _ = self.run_it("--text", "-")
        self.assertEqual((code, out.splitlines()[0]), (0, "personal check: 0 of 10 patterns found in 1 texts"))
        code, out, _ = self.run_it("--text", "-", stdin=HOME.encode())
        self.assertEqual((code, out.splitlines()[0]), (1, "text:1: home path with a user name [g1]"))
        (self.repo / "t").write_text(HOME, encoding="utf-8")
        self.assertEqual(self.run_it("--text", "t")[0], 1)
        self.assertEqual(self.run_it("--text", "missing")[0], 2)

    def test_two_modes_at_once(self):
        for args in (("--staged", "a.txt"), ("--staged", "--text", "-"), ("--text", "-", "--message", "m"),
                     ("--selftest", "--staged"), ("--unknown",), ("--identity", "--staged"), ("--ci", "--all-refs"),
                     ("--all-refs", "--commits", "HEAD"), ("--push", "origin"),
                     ("--seed", "--staged"), ("--github", "--staged"), ("--seed", "--selftest"), ("--seed-from", "-")):
            self.assertEqual(self.run_it(*args)[0], 2, args)

    def test_selftest(self):
        self.assertEqual(self.run_it("--selftest")[:2],
                         (0, "selftest: 0 of 0 local and 10 of 10 generic patterns detected\n"
                             "selftest: 2 of 2 account value rules detected\nlocal list: none\n"))
        self.entries("zorb", "Zorblatt Quux", "word:zorblatt", r"re:\bzq[jk]\s*(?:ab|cd)+[^a]\d{3}$",
                     "allow:zorblatt")
        self.values.write_text("734 612\n", encoding="utf-8")
        self.replies.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.run_it("--selftest", "--require-local")[:2],
                         (0, "selftest: 4 of 4 local and 10 of 10 generic patterns detected\n"
                             "selftest: 2 of 2 account value rules detected\n"))
        self.entries("zorb", r"re:(?<=q)zorblatt")
        self.assertEqual(self.run_it("--selftest")[:2],
                         (1, "not detected: listed string [L2]\n"
                             "selftest: 1 of 2 local and 10 of 10 generic patterns detected\n"
                             "selftest: 2 of 2 account value rules detected\n"))


class DataMachine(Case):
    """A work folder with a game account in it: a check that has nothing to compare with must not pass (exit 3)."""

    LINE = "a made-up line of the notes with the figure 17, long enough for the overlap to count"
    MODES = ((), ("--staged",), ("--text", "a.txt"), ("--message", "a.txt"), ("a.txt",), ("--identity",),
             ("--commits", "HEAD"), ("--all-refs",), ("--push", "origin", "x"), ("--github",))

    def setUp(self):
        super().setUp()
        self.work = self.tmp / "work"
        self.keys = self.work / "keys"
        self.keys.mkdir(parents=True)
        (self.keys / "made-up.uid").write_text("7654321\n", encoding="utf-8")
        (self.keys / "account-seeds.txt").write_text("zorblatt\n", encoding="utf-8")
        self.entries("zorblatt")
        self.seeded(1)
        self.values.write_text("734 612\n", encoding="utf-8")
        self.replies.write_text("98765\n", encoding="utf-8")
        (self.notes / "docs").mkdir(parents=True)
        (self.notes / "docs" / "findings.md").write_text(self.LINE, encoding="utf-8")
        self.write("a.txt", "hello\n")

    def seeded(self, count):
        """What --seed writes down: so many entries, built from the account seeds that are there."""
        Path(f"{self.list}.seen").write_text(f"{count} {(self.keys / 'account-seeds.txt').stat().st_mtime_ns}\n",
                                             encoding="utf-8")

    def session(self, folder="captures/streams/made-up-capture", age=0):
        path = self.work / folder
        path.mkdir(parents=True, exist_ok=True)
        os.utime(path, (time.time() - age,) * 2)

    def refused(self, why, cure, *args):
        code, out, err = self.run_it(*args)
        self.assertEqual((code, out), (3, ""), args)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(why, err)
        self.assertIn(cure, err)
        self.assertNotIn("made-up", err)

    def test_with_everything_it_is_todays_check(self):
        self.session(age=60)
        self.assertEqual(self.run_it()[0], 0)
        self.write("a.txt", "98765\n")
        self.assertEqual(self.run_it()[:2], (1, "a.txt:1 [account value]\n"
                                                "personal check: 0 of 11 patterns found in 1 files\n"
                                                "account values: 1 of 3 values found in 1 files (1 logins; 0 lines "
                                                "allowed locally)\nnotes: 0 of 1 notes files in the tree, 0 of 1 notes "
                                                "lines found in 0 files\n"))

    def test_a_values_file_without_a_login(self):
        for empty in ("", "\n\n", "41 200\n"):
            self.values.write_text(empty, encoding="utf-8")
            self.refused("no values file with a login", "tools.accounts seeds")
            self.refused("no values file with a login", "tools.accounts seeds", "--values", self.values)

    def test_a_list_that_lost_its_entries(self):
        self.entries(*(f"zorblatt{n:02}" for n in range(20)))
        self.seeded(20)
        for kept, code in ((20, 0), (18, 0), (17, 3), (1, 3)):
            self.entries(*(f"zorblatt{n:02}" for n in range(kept)))
            self.assertEqual(self.run_it()[0], code, kept)
        self.refused("holds 1 entries and had 20", "--seed --shrink")

    def test_a_list_without_its_record_or_older_than_the_account_seeds(self):
        later = time.time() + 30
        os.utime(self.keys / "account-seeds.txt", (later, later))
        os.utime(self.list, (later + 9, later + 9))  # an edit by hand does not bring in the new seeds
        self.refused("older than the account seeds", "--seed --seed-from WORK/keys/account-seeds.txt")
        for bad in ("", "x y", "1"):
            Path(f"{self.list}.seen").write_text(bad, encoding="utf-8")
            self.refused("no record", "--seed --seed-from WORK/keys/account-seeds.txt")
        (self.keys / "account-seeds.txt").unlink()
        self.refused("no account seeds", "tools.accounts seeds")

    def test_a_variable_that_leads_away_from_the_data(self):
        for folder in (self.tmp / "none", self.notes):
            for sentence, set_, code in ((cp.TEST_SENTENCE, folder, False), ("1", folder, True), ("", folder, True),
                                         ("", self.work, False), ("", "", False)):
                with mock.patch.dict(os.environ, {cp.TEST_VARIABLE: sentence, "GAMELAB_WORK_DIR": str(set_)}), \
                        mock.patch.object(cp, "default_work_folder", return_value=str(self.work)):
                    self.assertEqual(cp.misled(), code, (sentence, set_))
        with mock.patch.dict(os.environ, {cp.TEST_VARIABLE: "", "GAMELAB_WORK_DIR": str(self.notes)}), \
                mock.patch.object(cp, "default_work_folder", return_value=str(self.tmp / "none")):
            self.assertFalse(cp.misled())  # a contributor's machine: no account data anywhere

    def test_the_refusal_names_the_variable(self):
        out, err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8"), io.StringIO()
        env = {**self.env(), cp.TEST_VARIABLE: "", "GAMELAB_WORK_DIR": str(self.tmp / "none")}
        with mock.patch.dict(os.environ, env), mock.patch.object(cp, "default_work_folder", return_value=str(self.work)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cp.main(["--text", str(self.repo / "a.txt")]), 3)
            self.assertEqual(cp.main(["--selftest"]), 0)
        self.assertIn("unset GAMELAB_WORK_DIR", err.getvalue())

    def test_each_missing_file_is_a_refusal_that_names_the_cure(self):
        for path, why, cure in ((self.list, "no usable local list", "scripts/check_personal.py --seed"),
                                (self.values, "no values file", "tools.accounts seeds"),
                                (self.replies, "no reply values file", "tools.accounts seeds"),
                                (self.notes / "docs" / "findings.md", "no notes", "export GAMELAB_NOTES_DIR=")):
            held = path.read_bytes()
            path.unlink()
            self.refused(why, cure)
            path.write_bytes(held)
        self.assertEqual(self.run_it()[0], 0)

    def test_a_file_of_reply_values_without_a_number(self):
        for empty in ("", "\n", "987\n"):
            self.replies.write_text(empty, encoding="utf-8")
            self.refused("no reply values file with a number", "tools.accounts seeds")

    def test_an_empty_list_and_no_notes_folder(self):
        self.list.write_text("# nothing\nallow:zorblatt\n", encoding="utf-8")
        self.refused("no usable local list", "--seed")
        self.entries("zorblatt")
        self.refused("no notes", "export GAMELAB_NOTES_DIR=", "--text", "a.txt", "--notes", self.tmp / "none")
        self.assertEqual(self.run_it("--notes", self.notes, env={"GAMELAB_NOTES_DIR": str(self.tmp / "none")})[0], 0)

    def test_every_mode_but_four_refuses(self):
        self.values.unlink()
        for args in self.MODES:
            self.refused("no values file", "tools.accounts seeds", *args)
        self.values.write_text("734 612\n", encoding="utf-8")
        (self.notes / "docs" / "findings.md").unlink()
        for args in self.MODES:
            self.refused("no notes", "export GAMELAB_NOTES_DIR=", *args)

    def test_ci_seed_selftest_and_allow_value_go_on(self):
        self.write("a.txt", "98765\n")
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.repo, env={**self.env(), **identity_env()}, check=True)
        event = self.tmp / "event.json"
        event.write_text(json.dumps({"before": ZERO, "after": self.git("rev-parse", "HEAD").decode().strip()}),
                         encoding="utf-8")
        self.session(age=-30)  # newer than both files of numbers
        self.refused("older than the newest", "tools.accounts seeds")
        self.assertEqual(self.run_it("--allow-value", "a.txt:1", "--reason", "made up")[0], 0)
        self.assertEqual(self.run_it("--selftest")[0], 0)
        self.assertNotEqual(self.run_it("--ci", env={"GITHUB_EVENT_PATH": str(event)})[0], 3)
        self.list.unlink()
        with mock.patch.dict(os.environ, self.env()), mock.patch.object(cp, "seed", return_value=0) as seed, \
                contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            self.assertEqual(cp.main(["--seed"]), 0)
        seed.assert_called_once()

    def test_files_older_than_the_newest_session(self):
        for folder in ("captures/x", "captures/streams/x", "captures-old/x", "captures-old/streams/x",
                       "records/sessions/x", "modes/state/x", "arena/sessions/x", "macros/shots/made-up/streams/x",
                       "snapshot/streams/x"):
            self.session(folder, age=100)
            for path in (self.values, self.replies):
                os.utime(path, (time.time() - 200,) * 2)
                self.refused("older than the newest", "tools.accounts seeds", "--staged")
                os.utime(path)
            self.assertEqual(self.run_it("--staged")[0], 0, folder)
            os.rmdir(self.work / folder)

    def test_a_file_or_the_streams_folder_is_no_session(self):
        self.session("captures/streams", age=-30)
        (self.work / "captures" / "note.txt").touch()
        os.utime(self.work / "captures" / "note.txt", (time.time() + 30,) * 2)
        self.assertEqual(self.run_it()[0], 0)

    def test_a_values_file_dated_in_the_future(self):
        self.session()
        os.utime(self.values, (time.time() + 86400,) * 2)
        self.refused("dated in the future", "tools.accounts seeds")

    def test_a_capture_that_comes_in_while_the_check_runs(self):
        real = cp.load_notes

        def load_notes(folder):
            self.session(age=-30)
            return real(folder)
        with mock.patch.dict(os.environ, self.env()), mock.patch.object(cp, "load_notes", load_notes), \
                contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")) as out:
            self.assertEqual(cp.main(["--text", str(self.repo / "a.txt")]), 0)  # it had compared with all there was
            out.seek(0)
            self.assertIn("0 of 11 patterns", out.read())
        self.refused("older than the newest", "tools.accounts seeds")

    def test_a_folder_that_goes_away_while_it_is_read(self):
        self.session()
        real = os.stat

        def stat_(path, *a, **k):
            if str(path).endswith("made-up-capture"):
                raise FileNotFoundError
            return real(path, *a, **k)
        with mock.patch.dict(os.environ, self.env()), mock.patch.object(cp.os, "stat", stat_):
            self.assertIsNone(cp.newest_session())

    def test_which_work_folder_makes_a_data_machine(self):
        self.values.unlink()
        for name, code in (("accounts.json", 3), ("made-up.uid", 3), ("personal.list", 0), ("uid.txt", 0)):
            for old in self.keys.iterdir():
                old.unlink()
            (self.keys / name).write_text("{}\n", encoding="utf-8")
            self.assertEqual(self.run_it()[0], code, name)
        for folder in (self.tmp / "none", self.notes):  # no work folder, and one without keys/
            self.assertEqual(self.run_it(env={"GAMELAB_WORK_DIR": str(folder)})[0], 0)

    def test_an_outside_contributor_is_checked_as_before(self):
        env = {name: str(self.tmp / "none") for name in ("GAMELAB_WORK_DIR", "GAMELAB_PERSONAL_LIST", "GAMELAB_NOTES_DIR",
                                                         "GAMELAB_ACCOUNT_VALUES", "GAMELAB_REPLY_VALUES")}
        self.assertEqual(self.run_it(env=env, raw=True),
                         (0, f"personal check: 0 of 10 patterns found in 1 files\n{NO_NOTES}local list: none\n", ""))
        self.write("a.txt", HOME)
        self.assertEqual(self.run_it(env=env)[0], 1)
        for option in ("--require-local", "--require-notes"):
            self.assertEqual(self.run_it(option, env=env)[0], 3)


ME = ("zorb", "1+zorb@users.noreply.github.com", "+0000")
ZERO = "0" * 40


def identity_env(author=ME, committer=ME):
    env = {}
    for role, (name, mail, zone) in (("AUTHOR", author), ("COMMITTER", committer)):
        env.update({f"GIT_{role}_NAME": name, f"GIT_{role}_EMAIL": mail, f"GIT_{role}_DATE": f"1700000000 {zone}"})
    return env


class History(Case):
    def commit(self, files=None, message="Change", author=ME, committer=ME, parents=None):
        """Commit on the current branch, with these files written first; its full id."""
        for name, data in (files or {}).items():
            self.write(name, data)
        env = {**self.env(), **identity_env(author, committer)}
        if parents is None:
            args = ["commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", message]
        else:
            args = ["commit-tree", self.rev("HEAD^{tree}"), "-m", message]
            for parent in parents:
                args += ["-p", parent]
        out = subprocess.run(["git", *args], cwd=self.repo, env=env, check=True, capture_output=True).stdout
        return out.decode().strip() if parents is not None else self.rev("HEAD")

    def rev(self, name):
        return self.git("rev-parse", name).decode().strip()

    def lines(self, *args, code, **kw):
        got, out, err = self.run_it(*args, **kw)
        self.assertEqual(got, code, out + err)
        return out.splitlines()

    def test_one_clean_commit(self):
        self.commit({"a.txt": "x\n", "d/b.txt": "y\n"})
        self.assertEqual(self.lines("--all-refs", code=0),
                         ["personal check: 0 of 10 patterns found in 2 files, 1 commits, 1 ref names",
                          "identity: 1 of 1 commits noreply and UTC", "local list: none"])

    def test_the_allowed_login_stands_in_identity_fields_only(self):
        self.entries("zorblatt", "quuxley", "allow:zorblatt")
        login = ("zorblatt", "1+zorblatt@users.noreply.github.com", "+0000")
        self.commit(author=login, committer=login)
        self.assertIn("identity: 1 of 1 commits noreply and UTC", self.lines("--commits", "HEAD", code=0))
        sha = self.commit(author=("A Quuxley", *login[1:]), committer=login)
        out = self.lines("--commits", "HEAD", code=1)
        self.assertEqual(out[0], f"commit {sha[:12]}, author name: listed string [L2]")
        self.assertIn("identity: 1 of 2 commits noreply and UTC", out)
        sha = self.commit(message="by zorblatt", author=login, committer=login)
        self.assertEqual(self.lines("--commits", "HEAD", "-1", code=1)[0],
                         f"commit {sha[:12]}, message:1: listed string [L1]")

    def test_the_identity_rule(self):
        other = ("zorb", MAIL, "+0000")
        claude = ("Any Name", "noreply@anthropic.com", "+0000")
        github = ("GitHub", "noreply@github.com", "+0000")
        github_too = ("GitHub", "NoReply@GitHub.com", "+0000")
        east, west, half = ((*ME[:2], zone) for zone in ("+0800", "-0500", "+0530"))
        longer = ("zorb", "1+zorb@users.noreply.github.com" ".zorb.test", "+0000")
        nobody = ("zorb", "@users.noreply.github.com", "+0000")
        for author, committer, want in (
                (other, ME, ["author mail: not a GitHub noreply address [i1]", "author mail: e-mail address [g3]"]),
                (ME, other, ["committer mail: not a GitHub noreply address [i1]",
                             "committer mail: e-mail address [g3]"]),
                (east, ME, ["author time: not in UTC [i2]"]),
                (ME, east, ["committer time: not in UTC [i2]"]),
                (west, half, ["author time: not in UTC [i2]", "committer time: not in UTC [i2]"]),
                (half, west, ["author time: not in UTC [i2]", "committer time: not in UTC [i2]"]),
                (longer, ME, ["author mail: not a GitHub noreply address [i1]"]),
                (ME, longer, ["committer mail: not a GitHub noreply address [i1]"]),
                (nobody, ME, ["author mail: not a GitHub noreply address [i1]"]),
                (ME, github_too, ["committer mail: server-side commit [i3]"]),
                (ME, github, ["committer mail: server-side commit [i3]"]),
                (github, ME, ["author mail: not a GitHub noreply address [i1]"]),
                (claude, ME, []), (ME, claude, []),
                (claude, claude, ["author mail: not a GitHub noreply address [i1]",
                                  "committer mail: not a GitHub noreply address [i1]"])):
            sha = self.commit(author=author, committer=committer)
            out = self.lines("--commits", "HEAD", "-1", code=1 if want else 0)
            self.assertEqual(out[:-3], [f"commit {sha[:12]}, {w}" for w in want])
            self.assertEqual(out[-2], f"identity: {0 if want else 1} of 1 commits noreply and UTC")
            self.assertNotIn("zorb", "".join(out))

    def test_the_longest_allowed_string_goes_first(self):
        self.entries("quuxley", "allow:zorb", "allow:zorb-quuxley")
        login = ("zorb-quuxley", "1+zorb-quuxley@users.noreply.github.com", "+0000")
        self.commit(author=login, committer=login)
        self.assertEqual(self.run_it("--commits", "HEAD")[0], 0)

    def test_a_commit_header(self):
        self.entries("zorblatt")
        raw = self.git("cat-file", "commit", self.commit()).replace(b"\n\n", b"\nx-note by zorblatt\n\n", 1)
        sha = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=self.repo, env=self.env(),
                             input=raw, check=True, capture_output=True).stdout.decode().strip()
        self.assertEqual(self.lines("--commits", sha, code=1)[0], f"commit {sha[:12]}, header:1: listed string [L1]")

    def test_a_replaced_object_is_read_as_it_is(self):
        self.entries("zorblatt")
        self.commit(author=("zorb", MAIL, "+0000"))
        bad = self.commit(message="by zorblatt")
        self.git("replace", bad, self.commit(message="clean", parents=[]))
        self.assertNotIn(b"zorblatt", self.git("cat-file", "commit", bad))
        out = self.lines("--commits", bad, code=1)
        self.assertEqual(out[0], f"commit {bad[:12]}, message:1: listed string [L1]")
        self.assertEqual(out[-1], "identity: 1 of 2 commits noreply and UTC")  # its real parent is walked

    def test_a_word_in_a_message_and_in_a_deleted_file(self):
        self.entries("zorblatt")
        first = self.commit({"a.txt": "x\nthe Zorblatt\n"})
        self.git("rm", "-q", "a.txt")
        self.commit({"b.txt": "y\n"})
        self.assertEqual(self.run_it()[0], 0)
        self.assertEqual(self.lines("--all-refs", code=1),
                         [f"commit {first[:12]}, a.txt:2: listed string [L1]",
                          "personal check: 1 of 11 patterns found in 2 files, 2 commits, 1 ref names",
                          "identity: 2 of 2 commits noreply and UTC"])
        third = self.commit(message="Fix\n\nfor zorblatt")
        self.assertEqual(self.lines("--commits", "HEAD~1..HEAD", code=1)[0],
                         f"commit {third[:12]}, message:3: listed string [L1]")

    def test_a_path_is_found_also_when_its_content_has_another_name(self):
        self.entries("zorblatt")
        sha = self.commit({"a.txt": "same\n", "zorblatt/b.txt": "same\n", "zorblatt/c.txt": HOME})
        out = self.lines("--commits", "HEAD", code=1)
        self.assertEqual(len(out), 5, out)
        folder, blob = self.rev("HEAD:zorblatt")[:12], self.rev("HEAD:zorblatt/c.txt")[:12]
        self.assertEqual(out[0], f"commit {sha[:12]}, object {folder} (path withheld), in its path: "
                                 "listed string [L1]")
        self.assertEqual(out[1:3], [f"commit {sha[:12]}, object {blob} (path withheld):1: {kind}" for kind in
                                    ("listed string [L1]", "home path with a user name [g1]")])

    def test_an_allowed_pair_holds_for_every_path_of_a_blob(self):
        self.commit({"third/a.py": HOME})
        with mock.patch.dict(cp.ALLOWED, {("third/a.py", "g1"): "a test"}), mock.patch("builtins.print"), \
                mock.patch.dict(os.environ, {"GIT_DIR": str(self.repo / ".git")}):
            for want in (set(), {"g1"}):
                report = cp.Report(cp.GENERIC)
                cp.check_history(report, ["HEAD"])
                self.assertEqual(report.found, want)
                self.commit({"other/b.py": HOME})

    def test_a_ref_name(self):
        self.entries("zorblatt")
        self.commit()
        self.git("branch", "zorblatt-1")
        out = self.lines("--all-refs", code=1)
        self.assertRegex(out[0], r"^ref #\d \(name withheld\): listed string \[L1\]$")
        self.assertIn("2 ref names", out[1])
        self.git("update-ref", "refs/remotes/zorblatt/x", "HEAD")
        self.git("branch", "-D", "zorblatt-1")
        self.assertIn("1 ref names", self.lines("--all-refs", code=0)[0])

    def test_an_annotated_tag(self):
        self.entries("quuxley")
        self.commit()
        subprocess.run(["git", "tag", "--no-sign", "-a", "v1", "-m", "for quuxley"], cwd=self.repo, check=True,
                       env={**self.env(), **identity_env(committer=("zorb", MAIL, "+0800"))})
        tag = self.rev("v1")[:12]
        out = self.lines("--all-refs", code=1)
        self.assertEqual(out[:4], [f"tag {tag}, tagger mail: not a GitHub noreply address [i1]",
                                   f"tag {tag}, tagger time: not in UTC [i2]",
                                   f"tag {tag}, tagger mail: e-mail address [g3]",
                                   f"tag {tag}, message:1: listed string [L1]"])
        self.assertEqual(out[-1], "identity: 1 of 1 commits noreply and UTC")

    def test_a_tagger_alone_breaks_the_rule(self):
        self.commit()
        subprocess.run(["git", "tag", "--no-sign", "-a", "v1", "-m", "x"], cwd=self.repo, check=True,
                       env={**self.env(), **identity_env(committer=(*ME[:2], "-0500"))})
        self.assertEqual(self.lines("--all-refs", code=1)[0],
                         f"tag {self.rev('v1')[:12]}, tagger time: not in UTC [i2]")

    def test_a_time_of_day_in_history(self):
        sha = self.commit({"a.py": "x = 03:04 UTC", "b.md": "03:04 UTC"}, message="Run of 03:04 UTC")
        self.assertEqual(self.lines("--commits", "HEAD", code=1)[:3],
                         [f"commit {sha[:12]}, message:1: time of day of an event [g9]",
                          f"commit {sha[:12]}, b.md:1: time of day of an event [g9]",
                          "personal check: 1 of 10 patterns found in 2 files, 1 commits, 0 ref names"])

    def test_a_merge_commit_walks_both_parents_once(self):
        root = self.commit({"a.txt": "x\n"})
        left, right = (self.commit(message=m, parents=[root]) for m in ("left", "right"))
        merge = self.commit(message="merge", parents=[left, right])
        self.assertEqual(self.lines("--commits", merge, code=0)[:2],
                         ["personal check: 0 of 10 patterns found in 1 files, 4 commits, 0 ref names",
                          "identity: 4 of 4 commits noreply and UTC"])
        self.assertIn(" 2 commits,", self.lines("--commits", merge, "--not", left, code=0)[0])

    def test_empty_range_and_bad_revision(self):
        self.commit()
        self.assertEqual(self.lines("--commits", "HEAD..HEAD", code=0)[:2],
                         ["personal check: 0 of 10 patterns found in 0 files, 0 commits, 0 ref names",
                          "identity: 0 of 0 commits noreply and UTC"])
        code, out, err = self.run_it("--commits", "zorblatt")
        self.assertEqual((code, out), (2, "local list: none\n"))
        self.assertNotIn("zorblatt", err)
        self.assertEqual(self.run_it("--commits")[0], 2)

    def test_require_local_after_commits(self):
        self.commit()
        self.assertEqual(self.run_it("--commits", "HEAD", "--require-local")[0], 3)
        self.assertEqual(self.run_it("--require-local", "--commits", "HEAD")[0], 3)
        self.entries("zorblatt")
        self.values.write_text("734 612\n", encoding="utf-8")
        self.replies.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.run_it("--commits", "HEAD", "--require-local")[0], 0)

    def push(self, *refs, code=0):
        """The summary for (local id, remote ref, the id the server has there)."""
        stdin = "".join(f"refs/heads/x {sha} {ref} {there}\n" for sha, ref, there in refs).encode()
        return next(line for line in self.lines("--push", "origin", "https://example.com/x", code=code, stdin=stdin)
                    if line.startswith("personal check"))

    def test_push(self):
        root = self.commit({"a.txt": "x\n"})
        second = self.commit()
        self.git("update-ref", "refs/remotes/origin/main", second)  # says nothing about the server
        self.assertIn(" 2 commits, 1 ref names", self.push((second, "refs/heads/new", ZERO)))
        self.assertIn(" 1 commits, 1 ref names", self.push((second, "refs/heads/main", root)))
        self.assertIn(" 0 commits, 1 ref names", self.push((second, "refs/heads/main", second)))
        self.assertIn(" 2 commits, 1 ref names", self.push((second, "refs/heads/main", "1" * 40)))  # not in this clone
        self.assertIn(" 0 commits, 0 ref names", self.push((ZERO, "refs/heads/zorblatt", second)))  # a deletion
        self.assertIn(" 0 commits, 0 ref names", self.push())
        side = self.commit(message="side", parents=[root])
        self.assertIn(" 3 commits, 2 ref names",
                      self.push((second, "refs/heads/new", ZERO), (side, "refs/heads/side", ZERO)))
        self.assertIn(" 2 commits, 2 ref names",
                      self.push((second, "refs/heads/main", root), (side, "refs/heads/side", ZERO)))
        old = self.commit(message="old root", parents=[])
        joined = self.commit(message="join", parents=[second, self.commit(message="old 2", parents=[old])])
        self.assertIn(" 3 commits, 1 ref names", self.push((joined, "refs/heads/main", second)))  # an old root comes in
        self.entries("zorblatt")
        line = f"x {second} refs/heads/zorblatt {ZERO}\n".encode()
        self.assertEqual(self.lines("--push", "origin", "u", code=1, stdin=line)[0],
                         "pushed ref #1 (name withheld): listed string [L1]")
        for bad in (b"nonsense\n", f"x {second} refs/heads/a --all\n".encode()):
            self.assertEqual(self.run_it("--push", "origin", "u", stdin=bad)[0], 2)

    def test_a_real_push_after_set_url_reads_every_old_commit(self):
        first, public = self.tmp / "first.git", self.tmp / "public.git"
        for bare in (first, public):
            self.git("init", "-q", "--bare", str(bare))
        hook = self.repo / ".git" / "hooks" / "pre-push"
        hook.parent.mkdir(exist_ok=True)
        old = self.commit({"a.txt": "x\n"}, author=("zorb", MAIL, "+0000"))
        self.git("remote", "add", "origin", str(first))
        self.git("push", "-q", "origin", "HEAD:refs/heads/main")
        hook.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{SCRIPT}" --push "$@"\n', encoding="utf-8")
        hook.chmod(0o755)
        self.commit()

        def push():
            p = subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/main"], cwd=self.repo, env=self.env(),
                               capture_output=True)
            return p.returncode, (p.stdout + p.stderr).decode("utf-8")
        self.git("remote", "set-url", "origin", str(public))
        code, out = push()
        self.assertEqual(code, 1, out)
        self.assertIn(f"commit {old[:12]}, author mail: not a GitHub noreply address [i1]", out)
        self.assertIn("identity: 1 of 2 commits", out)
        self.assertEqual(subprocess.run(["git", "for-each-ref"], cwd=public, env=self.env(), capture_output=True,
                                        check=True).stdout, b"")
        self.git("remote", "set-url", "origin", str(first))  # the server has the old one: only the new one is read
        code, out = push()
        self.assertEqual(code, 0, out)
        self.assertIn("identity: 1 of 1 commits", out)

    def test_ci(self):
        self.entries("zorblatt")
        root = self.commit({"a.txt": "x\n"}, author=("zorb", MAIL, "+0000"))
        second = self.commit({"b.txt": "y\n"})
        event = self.tmp / "event.json"
        env = {"GITHUB_EVENT_PATH": str(event)}
        event.write_text(json.dumps({"pull_request": {"base": {"sha": root}, "head": {"sha": second}}}),
                         encoding="utf-8")
        self.assertEqual(self.lines("--ci", code=0, env=env),
                         ["personal check: 0 of 11 patterns found in 3 files, 1 commits, 0 ref names",
                          "identity: 1 of 1 commits noreply and UTC"])
        event.write_text(json.dumps({"before": root, "after": second}), encoding="utf-8")
        self.assertIn("identity: 1 of 1 commits noreply and UTC", self.lines("--ci", code=0, env=env))
        event.write_text(json.dumps({"before": ZERO, "after": second}), encoding="utf-8")
        self.assertIn("identity: 1 of 2 commits noreply and UTC", self.lines("--ci", code=1, env=env))
        self.write("c.txt", "zorblatt")
        self.assertIn("c.txt:1: listed string [L1]", self.lines("--ci", code=1, env=env))
        for bad in ("{}", "[]", "no json", json.dumps({"before": "--all", "after": second})):
            event.write_text(bad, encoding="utf-8")
            self.assertEqual(self.run_it("--ci", env=env)[0], 2, bad)
        event.write_text(json.dumps({"before": root, "after": ZERO}), encoding="utf-8")
        code, _, err = self.run_it("--ci", env=env)
        self.assertEqual(code, 2)
        self.assertIn("GITHUB_EVENT_PATH names no", err)
        event.unlink()
        self.assertEqual(self.run_it("--ci", env=env)[0], 2)
        self.assertEqual(self.run_it("--ci", env={"GITHUB_EVENT_PATH": ""})[0], 2)

    def test_a_shallow_clone_is_refused(self):
        self.commit({"a.txt": "x\n"})
        head = self.commit()
        clone = self.tmp / "clone"
        self.git("clone", "-q", "--depth", "1", self.repo.as_uri(), str(clone))
        event = self.tmp / "event.json"
        event.write_text(json.dumps({"before": ZERO, "after": head}), encoding="utf-8")
        for mode in ("--ci", "--all-refs"):
            code, _, err = self.run_it(mode, cwd=clone, env={"GITHUB_EVENT_PATH": str(event)})
            self.assertEqual(code, 2)
            self.assertIn("fetch-depth: 0 needed", err)

    def test_identity_of_the_next_commit(self):
        self.entries("zorblatt")
        self.assertEqual(self.lines("--identity", code=0, env=identity_env()),
                         ["identity: 2 of 2 (author, committer) noreply and UTC"])
        for bad in (("zorb", MAIL, "+0000"), (*ME[:2], "+0800"), ("Zorblatt", *ME[1:]),
                    ("A", "noreply@anthropic.com", "+0000")):
            for who in ("author", "committer"):
                out = self.lines("--identity", code=1, env=identity_env(**{who: bad}))
                self.assertTrue(out[0].startswith(f"next commit, {who} "), out)
                self.assertEqual(out[-1], "identity: 1 of 2 (author, committer) noreply and UTC")
                self.assertNotIn("orblatt", "".join(out))


class Seed(Case):
    """--seed with every outside command replaced: a test must not collect the strings of the machine it runs on."""
    ANSWERS = {
        ("git", "log"): f"Ann Zorblatt\nAl Quuxley\0{MAIL}\nal@zorb-laptop.zorbnet.local\0\n"
                        "Claude\nGitHub\nZorbapp Code\0" "noreply@anthropic.com\n" "noreply@github.com\0\n",
        ("id", "-un"): "zorbuser\n",
        ("scutil", "--get"): "Ann\u2019s MacBook Air\n",
        ("hostname",): "zorbhost.local\n",
        ("gh", "api"): json.dumps({"login": "zorblogin", "name": "Ann Zorblatt"}),
        "status": json.dumps({"CurrentTailnet": {"Name": "zorb tailnet", "MagicDNSSuffix": "tailzorb.example"},
                              "Self": {"HostName": "zorbmac", "DNSName": "zorbmac.tailzorb.example."},
                              "Peer": {"k": {"HostName": "localhost", "DNSName": "zorbphone.tailzorb.example."}}}),
    }

    def setUp(self):
        super().setUp()
        self.candidates = self.list.parent / "personal.candidates"

    def seed(self, answers=None, extra=None, **kw):
        answers = self.ANSWERS if answers is None else answers

        def run(*command):
            return answers.get("status" if "status" in command else command[:2])
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GAMELAB_PERSONAL_LIST": str(self.list), "HOME": "/x/zorbhome"}), \
                mock.patch.object(cp.os, "getcwd", return_value="/Volumes/" "zorbdisk/x"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(cp.seed(extra, run, **kw), 0)
        self.assertNotRegex(out.getvalue().lower(), "zorb|quux|ann|4321")
        return out.getvalue().splitlines()

    def read(self, path):
        return path.read_text(encoding="utf-8").splitlines()

    def test_every_source_and_a_second_run(self):
        (self.list.parent / "acct9.uid").write_text("87654321\n", encoding="utf-8")
        (self.list.parent / "acct9.email").write_text("zorbgame" "@gmail.com\n", encoding="utf-8")
        out = self.seed()
        self.assertNotIn("not available", "".join(out))
        listed = self.read(self.list)
        for value in ("Ann Zorblatt", "Zorblatt", "Quuxley", MAIL, "zorb.latt", "zorbmail", "zorb-laptop", "zorbnet",
                      "zorbuser", "zorbhome", "Ann\u2019s MacBook Air", "zorbhost", "zorblogin", "allow:zorblogin",
                      "zorb tailnet", "tailzorb", "zorbmac", "zorbphone", "zorbdisk", "87654321", "zorbgame"):
            self.assertIn(value, listed)
        held = self.read(self.candidates)
        for value in ("Ann", "Al", "al", "Claude", "GitHub", "Code", "noreply@anthropic.com", "localhost", "local"):
            self.assertNotIn(value, listed)
            self.assertIn(value.casefold(), [h.casefold() for h in held])
        for path in (self.list, self.candidates):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertTrue(self.seed()[-1].startswith("seed: 0 lines added to the list"))
        self.assertIn(" 0 to the candidates (0 ", self.seed()[-1])
        self.assertEqual((self.read(self.list), self.read(self.candidates)), (listed, held))
        self.values.write_text("734 612\n", encoding="utf-8")
        self.replies.write_text("98765\n", encoding="utf-8")
        self.assertEqual(self.run_it("--selftest", "--require-local")[0], 0)

    def test_the_checkpoints_of_t3_code_name_no_person(self):
        tree = self.git("write-tree").decode().strip()
        real = {"refs/heads/main": "Headperson", "refs/tags/v1": "Tagperson", "refs/remotes/origin/main": "Remoteperson",
                # A branch or tag may itself be called t3/..., here and in a copy of another machine's refs.
                "refs/heads/t3/x": "Branchperson", "refs/remotes/t3/x": "Forkperson", "refs/tags/t3/x": "Labelperson",
                "refs/mac/heads/t3/x": "Copyperson", "refs/mac/remotes/t3/x": "Mirrorperson",
                "refs/mac/tags/t3/x": "Stampperson", "refs/mac/notes/x": "Otherperson"}
        for ref, name in {**real, "refs/t3/x/y": "Checkpoint", "refs/mac/t3/x/y": "Checkcopy"}.items():
            commit = self.git("-c", f"user.name={name}", "-c", f"user.email={name}" "@example.com",
                              "commit-tree", "-m", "Change", tree).decode().strip()
            self.git("update-ref", ref, commit)
        source, values = next(cp.seed_sources(lambda *command: self.git(*command[1:]).decode()))
        self.assertEqual((source, {v for v in values if v.startswith("Check") or v.endswith("person")}),
                         ("git history", set(real.values())))

    def test_both_files_are_private_whatever_stood_there(self):
        self.addCleanup(os.umask, os.umask(0))
        with mock.patch.object(cp.os, "chmod"):  # the mode at creation, before anything can tighten it
            self.seed()
        for path in (self.list, self.candidates):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            path.chmod(0o644)
        self.seed()
        for path in (self.list, self.candidates):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_the_seeded_login_may_stand_in_an_identity(self):
        self.seed()
        env = identity_env(*[("zorblogin", "1+zorblogin@users.noreply.github.com", "+0000")] * 2)
        self.assertEqual(self.run_it("--identity", env=env)[0], 0)

    def test_missing_sources(self):
        self.list.parent.rmdir()
        out = self.seed(answers={})
        for source in ("git history", "system user", "machine names", "GitHub account", "tailnet",
                       "game account ids", "game account mails"):
            self.assertIn(f"seed: {source}: 0 (not available)", out)
        self.assertIn("zorbhome", self.read(self.list))

    def test_a_line_that_is_there_is_kept_and_a_moved_one_stays(self):
        self.list.write_text("# mine\nre:\\bann\\b", encoding="utf-8")
        self.candidates.write_text("Zorbuser\n", encoding="utf-8")
        self.seed()
        listed = self.read(self.list)
        self.assertEqual(listed[:2], ["# mine", "re:\\bann\\b"])
        self.assertNotIn("zorbuser", listed)
        self.assertNotIn("Ann", self.read(self.candidates))

    def test_given_lines(self):
        lines = ["zorbgiven", "4321", "654321", "qux", r"re:\bqux\b", "", "# note"]
        out = self.seed(answers={}, extra=lines)
        self.assertIn("seed: given lines: 6 found, 3 added to the list, 2 to the candidates", out)
        self.assertIn("(1 of them numbers too short to list)", out[-1])
        self.assertEqual(self.read(self.candidates), ["4321", "qux"])
        self.assertIn("seed: given lines: 6 found, 0 added to the list, 0 to the candidates",
                      self.seed(answers={}, extra=lines))
        before = self.list.read_bytes()
        with self.assertRaises(cp.Unusable), mock.patch("builtins.print"), \
                mock.patch.dict(os.environ, {"GAMELAB_PERSONAL_LIST": str(self.list)}):
            cp.seed(["re:("], lambda *command: None)
        self.assertEqual(self.list.read_bytes(), before)

    def test_the_count_only_grows_unless_the_list_was_made_smaller_on_purpose(self):
        def seen():
            return [int(n) for n in self.read(Path(f"{self.list}.seen"))[0].split()]
        lines = [f"zorbgiven{n}" for n in range(9)]
        self.seed(answers={}, extra=lines)
        count = len(cp.parse_list(self.list.read_bytes())[0])
        self.assertEqual(seen(), [count, 0])
        self.assertEqual(stat.S_IMODE(Path(f"{self.list}.seen").stat().st_mode), 0o600)
        self.entries(*lines[:2])
        self.seed(answers={})
        self.assertEqual(seen(), [count, 0])
        self.seed(answers={}, shrink=True)
        self.assertEqual(seen(), [len(cp.parse_list(self.list.read_bytes())[0]), 0])
        self.seed(answers={}, extra=lines, seeds=77)
        self.seed(answers={})  # without the account seeds it stays as old as it was
        self.assertEqual(seen(), [count, 77])

    def test_main_takes_the_time_of_the_account_seeds_only(self):
        keys = self.tmp / "work" / "keys"
        keys.mkdir(parents=True)
        for name in ("account-seeds.txt", "other.txt"):
            (keys / name).write_text("zorbgiven\n", encoding="utf-8")
        for name, seeds in (("account-seeds.txt", (keys / "account-seeds.txt").stat().st_mtime_ns), ("other.txt", None)):
            with mock.patch.dict(os.environ, self.env()), mock.patch.object(cp, "seed", return_value=0) as seed, \
                    contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
                self.assertEqual(cp.main(["--seed", "--seed-from", str(keys / name)]), 0)
            seed.assert_called_once_with(["zorbgiven"], seeds=seeds, shrink=False)
        self.assertEqual(self.run_it("--shrink")[0], 2)

    def test_refused_inside_a_source_tree(self):
        (self.tmp / ".analysis-root").touch()
        code, out, err = self.run_it("--seed")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("nothing written", err)
        self.assertFalse(self.list.exists())


class GitHub(Case):
    """--github with a fake gh, which answers each request with the lines that the jq filter would print."""

    def check(self, answers, code, lines=("zorblatt", "allow:zorblatt", "quuxley")):
        """The output for {part of the request: [[kind, number, id, author, texts], ...]}."""
        self.asked = []

        def gh(*command):
            self.asked.append(command)
            found = [rows for part, rows in answers.items() if any(part in c for c in command)]
            if found and found[0] is None:
                return None
            return "".join(json.dumps(row) + "\n" for rows in found for row in rows)
        patterns, allow = cp.parse_list("\n".join(lines).encode("utf-8"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cp.check_github(cp.Report(cp.GENERIC + patterns, allow), gh), code, out.getvalue())
        self.assertNotRegex(out.getvalue().lower(), "zorb|quux")
        return out.getvalue().splitlines()

    def test_clean_and_every_request_is_paged(self):
        out = self.check({"/issues?": [["issue", 1, None, "zorblatt", {"title": "T", "body": None}],
                                       ["pull request", 2, None, None, {"title": "T", "body": "B"}]],
                          "/branches?": [["ref", None, None, None, {"branch": "main"}]]}, 0)
        self.assertEqual(out, ["hosted texts: 0 of 12 patterns found in 4 texts"])
        self.assertEqual(len(self.asked), len(cp.HOSTED))
        for command in self.asked[1:]:
            self.assertIn("--paginate", command)
        self.assertEqual(self.check({}, 0), ["hosted texts: 0 of 12 patterns found in 0 texts"])

    def test_each_kind_of_text(self):
        bad = "one\nfor quuxley"
        out = self.check({
            "repos/{owner}/{repo}/issues?": [["issue", 1, None, "a", {"title": "quuxley", "body": bad}]],
            "/issues/comments?": [["issue", "1", 11, "a", {"comment": bad}]],
            "/pulls/comments?": [["pull request", "2", 12, "a", {"review comment": bad}]],
            "{repo}/comments?": [["commit", "abcdef123456", 13, "a", {"comment": bad}]],
            "/branches?": [["ref", None, None, None, {"branch": "main"}],
                           ["ref", None, None, None, {"branch": "quuxley-1"}]],
            "/tags?": [["ref", None, None, None, {"tag": "quuxley-v1"}]],
            "graphql": [["pull request", 2, None, None, {"branch name": "quuxley-1"}],
                        ["pull request", 2, 14, "a", {"review": bad}]]}, 1)
        kind = "listed string [L3]"
        self.assertEqual(out, [
            f"issue #1, body:2: {kind}", f"issue #1, title:1: {kind}", f"issue #1, id 11, comment:2: {kind}",
            f"pull request #2, id 12, review comment:2: {kind}", f"commit abcdef123456, id 13, comment:2: {kind}",
            f"branch #2 (name withheld): {kind}", f"tag #1 (name withheld): {kind}",
            f"pull request #2, branch name:1: {kind}", f"pull request #2, id 14, review:2: {kind}",
            "hosted texts: 1 of 12 patterns found in 10 texts"])

    def test_the_repository_itself(self):
        row = ["repository", None, None, None, {"description": "by quuxley", "homepage": HOME,
                                                 "topic quuxley": "quuxley"}]
        first = cp.HOSTED[0][0][0]
        patterns, _ = cp.parse_list(b"quuxley")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cp.check_github(cp.Report(cp.GENERIC + patterns),
                            lambda *c: json.dumps(row) if first in c else "")
        self.assertEqual(out.getvalue().splitlines(), [
            "repository, description:1: listed string [L1]", "repository, homepage:1: home path with a user name [g1]",
            "repository, topic:1: listed string [L1]", "hosted texts: 2 of 11 patterns found in 3 texts"])

    def test_every_author_and_the_allowed_login(self):
        out = self.check({"/issues/comments?": [
            ["issue", "1", 21, "helper[bot]", {"comment": "seen: quuxley"}],
            ["issue", "1", 22, "zorblatt", {"comment": "clean"}],
            ["issue", "1", 23, "outsider", {"comment": "thanks zorblatt"}],
            ["issue", "1", 24, "quuxley", {"comment": "clean"}],
            ["issue", "1", 25, "outsider", {"comment": "since 03:04 UTC"}]]}, 1)
        self.assertEqual(out, ["issue #1, id 21, comment:1: listed string [L3]",
                               "issue #1, id 23, comment:1: listed string [L1]",
                               "issue #1, id 24, author: listed string [L3]",
                               "issue #1, id 25, comment:1: time of day of an event [g9]",
                               "hosted texts: 3 of 12 patterns found in 5 texts"])

    def test_gh_failing_is_not_a_pass(self):
        for answers in ({"/issues?": None}, {"graphql": None}, {"/tags?": ["odd"]},
                        {"graphql": [["more", 2, None, None, {}]]}):
            with self.assertRaises(cp.Unusable):
                self.check(answers, 0)
        empty = self.tmp / "bin"
        empty.mkdir()
        code, out, err = self.run_it("--github", env={"PATH": str(empty)})  # no gh at all
        self.assertEqual((code, out), (2, "local list: none\n"))
        self.assertIn("not checked", err)


if __name__ == "__main__":
    unittest.main()
