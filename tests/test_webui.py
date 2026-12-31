"""The React toolchain (webui/, scripts/webui_build.py): the pinned packages, the build with its stamp, and the Node tests."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gamelab.web import ui

ROOT = Path(__file__).resolve().parent.parent
WEBUI = ROOT / "webui"
EIGHT = ["@astryxdesign/core", "@astryxdesign/theme-neutral", "@fontsource-variable/wix-madefor-display", "@fontsource-variable/wix-madefor-text",
         "@stylexjs/stylex", "esbuild", "react", "react-dom"]
BELOW = ["lucide-react", "scheduler", "styleq"]  # what the eight need; esbuild's program for this machine is a fourth


def build(*args, tree=ROOT):
    return subprocess.run([sys.executable, str(tree / "scripts" / "webui_build.py"), *args], cwd=tree, capture_output=True,
                          text=True, encoding="utf-8", timeout=300)


class Packages(unittest.TestCase):
    """What the maintainer allowed: six packages and the two fonts, exact versions, no install script. Needs no Node."""

    def test_eight_packages_with_exact_versions_and_no_scripts(self):
        package = json.loads((WEBUI / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(package["dependencies"]), EIGHT)
        for name, version in package["dependencies"].items():
            self.assertRegex(version, r"^\d+\.\d+\.\d+$", name)
        self.assertFalse({"scripts", "devDependencies", "optionalDependencies", "peerDependencies"} & set(package))

    def test_the_lock_holds_those_and_what_they_need(self):
        package = json.loads((WEBUI / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((WEBUI / "package-lock.json").read_text(encoding="utf-8"))["packages"]
        self.assertEqual(lock.pop("")["dependencies"], package["dependencies"])
        names = {path.removeprefix("node_modules/"): row for path, row in lock.items()}
        self.assertEqual(sorted(n for n in names if not n.startswith("@esbuild/")), sorted(EIGHT + BELOW))
        self.assertEqual({n: names[n]["version"] for n in EIGHT}, package["dependencies"])
        for name, row in names.items():
            self.assertRegex(row["resolved"], r"^https://registry\.npmjs\.org/", name)
            self.assertRegex(row["integrity"], r"^sha512-", name)


class WithoutPackages(unittest.TestCase):
    """A machine that never ran `--install`: one reason, and nothing is built."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name)
        (self.tree / "scripts").mkdir()
        shutil.copy(ROOT / "scripts" / "webui_build.py", self.tree / "scripts")
        shutil.copytree(WEBUI, self.tree / "webui", ignore=shutil.ignore_patterns("node_modules", "dist"))

    def test_the_build_says_what_is_missing_and_exits_3(self):
        for args in ((), ("--check",)):
            out = build(*args, tree=self.tree)
            self.assertEqual((out.returncode, out.stdout), (3, ""))
            self.assertRegex(out.stderr, r"^webui: (node|run: scripts/webui_build\.py --install)[^\n]*\n$")
        self.assertFalse((self.tree / "webui" / "dist").exists())


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            ui.built()
        except ui.Missing as e:
            raise unittest.SkipTest(str(e))

    def tree(self):
        """A copy of what the build reads, with this machine's packages."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tree = Path(tmp.name)
        (tree / "scripts").mkdir()
        (tree / "gamelab" / "web" / "static").mkdir(parents=True)
        shutil.copy(ROOT / "scripts" / "webui_build.py", tree / "scripts")
        shutil.copytree(WEBUI, tree / "webui", ignore=shutil.ignore_patterns("node_modules", "dist"))
        (tree / "webui" / "node_modules").symlink_to(WEBUI / "node_modules")
        return tree

    def test_the_bundle_is_current(self):
        out = build("--check")
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertRegex(out.stdout, r"^webui: current, \d+ pages?, render\.cjs \d+ KB\n$")

    def test_check_fails_until_it_is_built_and_after_each_change(self):
        tree = self.tree()
        self.assertEqual(build("--check", tree=tree).returncode, 1)
        self.assertEqual(build(tree=tree).returncode, 0)
        self.assertEqual(build("--check", tree=tree).returncode, 0)
        static, src = tree / "gamelab" / "web" / "static", tree / "webui" / "src"
        for change in (lambda: (src / "pages" / "NotFound.jsx").write_text(
                           (src / "pages" / "NotFound.jsx").read_text(encoding="utf-8") + "\n", encoding="utf-8"),
                       lambda: shutil.copy(src / "pages" / "NotFound.jsx", src / "pages" / "Other.jsx"),
                       lambda: (src / "pages" / "Other.jsx").unlink(),
                       lambda: (src / "gate" / "gate.css").write_text("p {}", encoding="utf-8"),
                       lambda: (static / "astryx.css").unlink(),
                       lambda: (static / "wix-madefor-text.woff2").unlink(),
                       lambda: (static / "astryx-theme.css").write_text("p {}", encoding="utf-8")):
            change()
            out = build("--check", tree=tree)
            self.assertEqual(out.returncode, 1, out.stdout)
            self.assertRegex(out.stderr, r"^webui: the bundle is older than its source; run scripts/webui_build\.py\n$")
            self.assertEqual(build(tree=tree).returncode, 0)
            self.assertEqual(build("--check", tree=tree).returncode, 0)

    def test_a_current_bundle_is_left_untouched(self):
        """Test processes ask for it all the time, and another test watches the tree."""
        written = [*(WEBUI / "dist").iterdir(), ROOT / "gamelab" / "web" / "static" / "astryx.css"]
        before = [p.stat().st_mtime_ns for p in written]
        self.assertEqual(build().returncode, 0)
        self.assertEqual([p.stat().st_mtime_ns for p in written], before)

    def test_the_gates_pages_are_what_their_source_draws(self):
        """They are committed, and the Worker is published without a build."""
        tree = self.tree()
        made = tree / "hosting" / "worker" / "src" / "pages.gen.mjs"
        made.parent.mkdir(parents=True)
        self.assertEqual(build(tree=tree).returncode, 0)
        self.assertFalse(made.exists())  # a build does not repair a stale file unseen
        self.assertEqual(build("--gate", tree=tree).returncode, 0)
        committed = ROOT / "hosting" / "worker" / "src" / "pages.gen.mjs"
        self.assertTrue(made.read_bytes() == committed.read_bytes(), "stale: run scripts/webui_build.py --gate and commit the file")

    def test_the_style_files_carry_their_licence(self):
        for name in ("astryx.css", "astryx-theme.css"):
            first = (ROOT / "gamelab" / "web" / "static" / name).read_text(encoding="utf-8").split("\n", 1)[0]
            self.assertRegex(first, r"^/\* @astryxdesign/[\w-]+ \d+\.\d+\.\d+, MIT License, Copyright \(c\) Meta Platforms, Inc\. .*\*/$")

    def test_the_fonts_stand_beside_their_licence(self):
        static = ROOT / "gamelab" / "web" / "static"
        for name in re.findall(r"url\((wix-[^)]*)\)", (static / "ui.css").read_text(encoding="utf-8")):
            self.assertEqual((static / name).read_bytes()[:4], b"wOF2", name)
        self.assertIn("SIL Open Font License, Version 1.1", (static / "wix-madefor-OFL.txt").read_text(encoding="utf-8"))

    def test_a_mistake_in_a_page_is_an_error_and_keeps_the_old_bundle(self):
        tree = self.tree()
        self.assertEqual(build(tree=tree).returncode, 0)
        before = (tree / "webui" / "dist" / "render.cjs").read_bytes()
        (tree / "webui" / "src" / "pages" / "NotFound.jsx").write_text("export default () => <p>", encoding="utf-8")
        out = build(tree=tree)
        self.assertEqual(out.returncode, 1)
        self.assertIn("NotFound.jsx", out.stderr)
        self.assertEqual((tree / "webui" / "dist" / "render.cjs").read_bytes(), before)
        self.assertEqual(build("--check", tree=tree).returncode, 1)

    def test_the_node_tests_pass(self):
        out = subprocess.run(["node", "--test", "--test-reporter=tap", *map(str, sorted((WEBUI / "test").glob("*.test.mjs")))],
                             cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(out.returncode, 0, out.stdout[-4000:])
        self.assertGreater(int(re.search(r"^# pass (\d+)$", out.stdout, re.M)[1]), 15)  # the files were found
        self.assertRegex(out.stdout, r"(?m)^# skipped 0$")


if __name__ == "__main__":
    unittest.main()
