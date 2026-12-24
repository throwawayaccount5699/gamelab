"""README.md tells a stranger only what is true: its bare commands run without the game, its totals are the printed ones.

Why (ENV-7): a reader with a fresh clone and no game files meets the README first, and most tool lines it used to show
ended in an error there. So each line under `# no game files needed` in a fenced block, up to the next blank line, runs
here with two empty folders for the game and the work folder. It must exit 0, show no traceback and leave the
repository as it was. Setup lines (`uv`, `pytest`, `install_hooks.sh`) may not stand under the mark: nothing here runs them.
"""
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "# no game files needed"
PYTHON = ".venv/bin/python"
NEVER = ("uv", "pytest", "install_hooks")
SKIP_DIRS = {".git", ".venv", ".claude", "__pycache__", ".pytest_cache"}


def bare_lines(text):
    """The marked command lines of the fenced blocks; AssertionError when there is none."""
    found = []
    for block in re.findall(r"^```[^\n]*\n(.*?)^```", text, re.M | re.S):
        marked = False
        for line in block.splitlines():
            if line.strip() == MARK:
                marked = True
            elif not line.strip():
                marked = False
            elif marked:
                found.append(line)
    if not found:
        raise AssertionError(f"no line under `{MARK}`")
    return found


def files(root):
    """Every file of the tree with its size and time of change."""
    seen = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            path = os.path.join(folder, name)
            try:
                st = os.stat(path)
            except OSError:  # a dangling link, or a file another test removed meanwhile
                continue
            seen[path] = (st.st_size, st.st_mtime_ns)
    return seen


def run_bare(line, root=ROOT):
    """Run one marked line as a stranger's clone would; AssertionError when it does not hold. Returns its output."""
    words = shlex.split(line, comments=True)
    if not words or words[0] != PYTHON or any(n in w for w in words[1:] for n in NEVER):
        raise AssertionError(f"not a line this test may run: {line}")
    before = files(root)
    with tempfile.TemporaryDirectory() as game, tempfile.TemporaryDirectory() as work:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GAMELAB_")}
        env.update(GAMELAB_GAME_DIR=game, GAMELAB_WORK_DIR=work, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        p = subprocess.run([sys.executable, *words[1:]], cwd=root, env=env, capture_output=True, encoding="utf-8",
                           timeout=300)
    if p.returncode or "Traceback" in p.stdout + p.stderr:
        raise AssertionError(f"exit {p.returncode}: {line}\n{p.stderr[-2000:]}")
    if files(root) != before:
        raise AssertionError(f"wrote inside the repository: {line}")
    return p.stdout


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


class Readme(unittest.TestCase):
    def test_every_marked_line_runs_without_the_game(self):
        for line in bare_lines(read("README.md")):
            with self.subTest(line=line):
                run_bare(line)

    def test_the_catalog_total_is_the_printed_one(self):
        out = run_bare(f"{PYTHON} -m tools.catalog_doc")
        printed = re.match(r"([\d,]+) rows \(([\d,]+) C→S, ([\d,]+) S→C, ([\d,]+) push\)", out)
        told = re.findall(r"([\d,]+) rows: ([\d,]+) client to server, ([\d,]+) server to client, ([\d,]+) pushes",
                          read("README.md"))
        self.assertEqual(told, [printed.groups()])

    def test_names_no_game(self):
        # The folder names afk-game/ and afk-work/ are the only place for that word.
        self.assertEqual(re.findall(r"(?i)\bafk(?!-(?:game|work)/)\w*.{0,20}", read("README.md")), [])

    def test_holds_nothing_personal(self):
        with tempfile.TemporaryDirectory() as work:  # without account data, as a stranger's
            p = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "check_personal.py"), "--text",
                                str(ROOT / "README.md")], env={**os.environ, "GAMELAB_WORK_DIR": work},
                               capture_output=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class Stance(unittest.TestCase):
    def test_no_issue_template(self):
        self.assertFalse((ROOT / ".github" / "ISSUE_TEMPLATE").exists())

    def test_readme_and_contributing_say_it_first(self):
        for name in ("README.md", "CONTRIBUTING.md"):
            first = " ".join(read(name).split("\n## ", 1)[0].split())
            self.assertRegex(first, r"no( issues and no)? outside contributions", name)

    def test_nobody_outside_is_asked_for_an_issue_or_a_pull_request(self):
        asks = re.compile(r"(?i)\b(?:open|opening|file|send|submit) an? (?:draft )?(?:issue|pull request)\b|the open issues")
        outside, collaborators = read("CONTRIBUTING.md").split("The rest of this file is for the", 1)
        for text in (read("README.md"), outside):
            self.assertIsNone(asks.search(" ".join(text.split())))
        self.assertIn("\n2. Collaborators claim the work by opening a draft pull request", collaborators)


class TheTestItself(unittest.TestCase):
    def test_a_readme_without_a_marked_block_fails(self):
        for text in ("# x\n", f"{MARK}\nnot fenced\n", f"```sh\n{MARK}\n\n{PYTHON} -V\n```\n"):
            with self.assertRaisesRegex(AssertionError, "no line under"):
                bare_lines(text)

    def test_the_mark_ends_at_a_blank_line(self):
        self.assertEqual(bare_lines(f"```sh\nuv sync\n{MARK}\na\nb\n\nc\n```\n"), ["a", "b"])

    def test_a_line_that_writes_inside_the_repository_fails(self):
        with tempfile.TemporaryDirectory() as root:
            run_bare(f"{PYTHON} -c 'print(1)'", root)
            with self.assertRaisesRegex(AssertionError, "wrote inside"):
                run_bare(f"{PYTHON} -c 'open(\"made-up.txt\", \"w\").close()'", root)

    def test_a_line_that_fails_or_shows_a_traceback_fails(self):
        for code in ("raise SystemExit(1)", "print(\"Traceback\")"):
            with self.assertRaisesRegex(AssertionError, "exit"):
                run_bare(f"{PYTHON} -c '{code}'")

    def test_setup_lines_are_never_run(self):
        for line in ("uv sync", f"{PYTHON} -m pytest -q", "sh scripts/install_hooks.sh"):
            with self.assertRaisesRegex(AssertionError, "may run"):
                run_bare(line)


if __name__ == "__main__":
    unittest.main()
