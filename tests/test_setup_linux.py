"""scripts/setup_linux.sh on small made-up archives: a stand-in for `curl` hands them out, so nothing uses the network.

The script takes no setting for a hash, so a test changes the pinned ones in its own copy of the script."""
import calendar
import hashlib
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "setup_linux.sh"
GHIDRA_122 = "ghidra/ghidra_12.2_PUBLIC"
GHIDRA, JDK, GH, ADB = ("ghidra/ghidra_12.1.4_PUBLIC", "java/jdk-25.0.5.1+2", "gh/gh_2.108.0_linux_amd64",
                        "platform-tools")
PROGRAMS = {GHIDRA: "support/analyzeHeadless", GHIDRA_122: "support/analyzeHeadless", JDK: "bin/java", GH: "bin/gh", ADB: "adb"}
WORDS = {GHIDRA: "ghidra_12.1.4", GHIDRA_122: "ghidra_12.2", JDK: "JDK", GH: "gh_", ADB: "platform"}  # in the archive's name
PIN = re.compile(r"(https://\S+/)(\S+)( \\\n\s+)([0-9a-f]{64})\b")


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


DATE = (2026, 9, 21, 10, 20, 30)


def archive(path, top, program, links=(), date=DATE):
    """One executable and one plain file under `top`, and `links` (name, target), as a zip or a tar.gz by the name."""
    files = ((f"{top}/{program}", b"#!/bin/sh\n", 0o755), (f"{top}/README", b"made up\n", 0o644))
    if path.suffix == ".zip":
        with zipfile.ZipFile(path, "w") as z:
            for name, data, mode in files:
                info = zipfile.ZipInfo(name, date)
                info.create_system, info.external_attr = 3, (0o100000 | mode) << 16
                z.writestr(info, data)
            for name, target in links:
                info = zipfile.ZipInfo(f"{top}/{name}", date)
                info.create_system, info.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
                z.writestr(info, target)
    else:
        with tarfile.open(path, "w:gz") as t:
            for name, data, mode in files:
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), mode
                t.addfile(info, io.BytesIO(data))
            for name, target in links:
                info = tarfile.TarInfo(f"{top}/{name}")
                info.type, info.linkname = tarfile.SYMTYPE, target
                t.addfile(info)


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "needs sh")
class SetupLinux(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.bin, self.served = self.tmp / "home", self.tmp / "fakebin", self.tmp / "served"
        self.home.mkdir(), self.served.mkdir()
        self.tools, self.calls = self.home / ".local/gamelab-tools", self.tmp / "curl.calls"
        self.uname("Linux", "x86_64")
        executable(self.bin / "python3", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        # curl ... -o FILE URL
        executable(self.bin / "curl", '#!/bin/sh\nwhile [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
                                      f'echo "$1" >> "{self.calls}"\ncp "{self.served}/${{1##*/}}" "$out"\n')
        text = SCRIPT.read_text(encoding="utf-8")
        self.names = [m[2] for m in PIN.finditer(text)]
        self.assertEqual(len(self.names), len(PROGRAMS))
        for name in self.names:
            place = next(p for p, word in WORDS.items() if word in name)
            archive(self.served / name, place.split("/")[-1], PROGRAMS[place])
        self.script = self.tmp / "setup_linux.sh"
        self.pin()

    def pin(self):
        """The script's copy, with the hashes of the archives as they are now."""
        text = SCRIPT.read_text(encoding="utf-8")
        self.script.write_text(PIN.sub(lambda m: m[1] + m[2] + m[3] + self.sha(m[2]), text), encoding="utf-8", newline="\n")

    def sha(self, name):
        return hashlib.sha256((self.served / name).read_bytes()).hexdigest()

    def uname(self, system, machine):
        executable(self.bin / "uname", f'#!/bin/sh\n[ "$1" = -m ] && echo {machine} || echo {system}\n')

    def run_script(self, *args):
        return subprocess.run(["sh", str(self.script), *args], cwd=self.tmp, stdin=subprocess.DEVNULL, capture_output=True,
                              env={"HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}"}, text=True, timeout=60)

    def tree(self):
        return sorted((str(p.relative_to(self.home)), p.lstat().st_mtime_ns, p.lstat().st_mode)
                      for p in self.home.rglob("*"))

    def test_installs_all_with_their_executable_bits_and_prints_the_paths(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        for place, program in PROGRAMS.items():
            path = self.tools / place / program
            self.assertTrue(os.access(path, os.X_OK), path)
            self.assertFalse(os.access(self.tools / place / "README", os.X_OK), place)
            self.assertIn(str(path), r.stdout)
        self.assertEqual({p.name for p in self.home.iterdir()}, {".local"})  # no shell profile
        self.assertEqual({p.name for p in self.tools.iterdir()}, {"ghidra", "java", "gh", "platform-tools"})

    def test_a_second_run_changes_nothing_and_fetches_nothing(self):
        self.assertEqual(self.run_script().returncode, 0)
        before, calls = self.tree(), self.calls.read_text(encoding="utf-8")
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Nothing changed.", r.stdout)
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.calls.read_text(encoding="utf-8"), calls)

    def test_one_wrong_hash_extracts_nothing_at_all(self):
        for name in self.names:
            with self.subTest(name):
                good = (self.served / name).read_bytes()
                (self.served / name).write_bytes(good + b"x")
                r = self.run_script()
                (self.served / name).write_bytes(good)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("wrong sha256", r.stderr)
                self.assertIn(name, r.stderr)
                self.assertEqual(list(self.tools.iterdir()), [])

    def test_a_failed_download_leaves_nothing(self):
        (self.served / self.names[-1]).unlink()
        self.assertNotEqual(self.run_script().returncode, 0)
        self.assertEqual(list(self.tools.iterdir()), [])

    def test_a_folder_it_did_not_make_is_moved_aside_not_deleted(self):
        mine = self.tools / ADB / "mine"
        mine.parent.mkdir(parents=True)
        mine.touch()
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.tools / ADB / "adb").is_file())
        self.assertEqual(len(list(self.tools.glob(f"local-backup-*/{ADB}/mine"))), 1)

    def name_of(self, place):
        return next(n for n in self.names if WORDS[place] in n)

    def fetched(self):
        """The archives curl was asked for since the last look."""
        names = [c.split("/")[-1] for c in self.calls.read_text(encoding="utf-8").splitlines()] if self.calls.exists() else []
        self.calls.unlink(missing_ok=True)
        return names

    def test_print_shows_what_a_run_would_fetch_and_changes_nothing(self):
        r = self.run_script("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        for place in PROGRAMS:
            self.assertRegex(r.stdout, rf"(?m)^would fetch  https://\S+/{re.escape(self.name_of(place))} -> "
                                       rf"{re.escape(str(self.tools / place))}$")
        self.assertEqual((list(self.home.iterdir()), self.fetched()), ([], []))
        self.assertEqual(self.run_script().returncode, 0)
        shutil.rmtree(self.tools / GHIDRA_122)
        killed = self.tools / ".setup.999999999.abcdef"  # a real run removes it
        killed.mkdir()
        before = self.tree()
        self.fetched()
        r = self.run_script("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.count("would fetch"), 1)
        self.assertIn(f"-> {self.tools / GHIDRA_122}\n", r.stdout)
        self.assertEqual((self.tree(), self.fetched()), (before, []))

    def test_another_argument_is_refused(self):
        for args in (["--prnt"], ["--print", "more"]):
            r = self.run_script(*args)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("usage", r.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_ghidra_122_comes_beside_1214_and_rea_still_gets_1214(self):
        self.assertEqual(self.run_script().returncode, 0)
        shutil.rmtree(self.tools / GHIDRA_122)
        before = [t for t in self.tree() if GHIDRA in t[0]]
        self.fetched()

        good = (self.served / self.name_of(GHIDRA_122)).read_bytes()
        (self.served / self.name_of(GHIDRA_122)).write_bytes(good + b"x")
        r = self.run_script()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("wrong sha256", r.stderr)
        self.assertFalse((self.tools / GHIDRA_122).exists())
        self.assertEqual(self.fetched(), [self.name_of(GHIDRA_122)])

        (self.served / self.name_of(GHIDRA_122)).write_bytes(good)
        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.fetched(), [self.name_of(GHIDRA_122)])
        self.assertTrue(os.access(self.tools / GHIDRA_122 / PROGRAMS[GHIDRA_122], os.X_OK))
        self.assertEqual([t for t in self.tree() if GHIDRA in t[0]], before)

        self.assertEqual(self.run_script().returncode, 0)
        self.assertEqual(self.fetched(), [])

        env = {"HOME": str(self.home), "PATH": f"{self.bin}:{os.environ['PATH']}", "GAMELAB_WORK_DIR": str(self.tmp)}
        r = subprocess.run(["sh", str(SCRIPT.with_name("rea_mcp.sh")), "--print-env"], cwd=self.tmp, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertIn(f"GHIDRA_INSTALL_DIR={self.tools / GHIDRA}\n", r.stdout, r.stderr)

    def test_a_half_ghidra_122_is_moved_aside_and_installed(self):
        half = self.tools / GHIDRA_122 / "README"
        half.parent.mkdir(parents=True)
        half.touch()
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.access(self.tools / GHIDRA_122 / PROGRAMS[GHIDRA_122], os.X_OK))
        self.assertEqual(len(list(self.tools.glob(f"local-backup-*/{GHIDRA_122}/README"))), 1)

    def serve(self, place, *args, **more):
        """Another archive for `place`, with its right hash in the script."""
        archive(self.served / self.name_of(place), *args, **more)
        self.pin()

    def test_files_of_a_zip_keep_their_dates(self):
        self.assertEqual(self.run_script().returncode, 0)
        for name in (PROGRAMS[GHIDRA], "README"):  # Ghidra compiles a .sla again that is older than its source
            self.assertEqual((self.tools / GHIDRA / name).stat().st_mtime, calendar.timegm(DATE), name)

    def test_a_zip_entry_without_a_date(self):
        self.serve(ADB, "platform-tools", "adb", date=(1980, 0, 0, 0, 0, 0))
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.tools / ADB / "adb").stat().st_mtime, calendar.timegm((1980, 1, 1, 0, 0, 0)))

    def test_a_link_in_a_zip_becomes_a_link(self):
        self.serve(ADB, "platform-tools", "adb", links=[("sub/again", "../adb")])
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        link = self.tools / ADB / "sub/again"
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), "../adb")
        self.assertTrue(os.access(link, os.X_OK))

    def test_a_link_that_leaves_the_folder_is_refused(self):
        for place, links in ((ADB, [("l", "/etc/hosts")]), (ADB, [("l", "../../x")]),
                             (ADB, [("d/e/a", "b/../.."), ("d/e/b", "..")]),  # only both together
                             (JDK, [("l", "../../../x")])):  # a tar: `filter="data"`
            with self.subTest(links):
                shutil.rmtree(self.tools, ignore_errors=True)
                self.serve(place, place.split("/")[-1], PROGRAMS[place], links=links)
                r = self.run_script()
                self.serve(place, place.split("/")[-1], PROGRAMS[place])
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("nothing of it was installed", r.stderr)
                self.assertFalse((self.tools / place).exists())
                self.assertEqual(list(self.tools.glob(".setup.*")), [])

    def test_an_archive_without_its_folder_or_program(self):
        for top, program in (("other", "adb"), ("platform-tools", "other")):
            with self.subTest(top):
                self.serve(ADB, top, program)
                r = self.run_script()
                self.assertEqual(r.returncode, 1)
                self.assertIn("holds no platform-tools/adb", r.stderr)
                self.assertFalse((self.tools / ADB).exists())

    def test_a_signal_ends_it_and_leaves_nothing(self):
        curl = (self.bin / "curl").read_text(encoding="utf-8")
        for signal in ("HUP", "INT", "TERM"):
            executable(self.bin / "curl", f"{curl}kill -{signal} $PPID\n")
            self.assertEqual(self.run_script().returncode, 1, signal)
            self.assertEqual(list(self.tools.iterdir()), [], signal)

    def test_a_killed_run_is_cleaned_up_and_a_running_one_is_not(self):
        curl = (self.bin / "curl").read_text(encoding="utf-8")
        executable(self.bin / "curl", f"{curl}kill -KILL $PPID\n")
        self.assertEqual(self.run_script().returncode, -9)
        left = list(self.tools.glob(".setup.*"))
        self.assertEqual(len(left), 1)
        executable(self.bin / "curl", curl)
        running = self.tools / f".setup.{os.getpid()}.abcdef"
        other = self.tools / ".setup.mine"
        running.mkdir(), other.mkdir()
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(set(self.tools.glob(".setup.*")), {running, other})

    def test_a_tool_without_its_program_is_installed_again(self):
        self.assertEqual(self.run_script().returncode, 0)
        for place, damage in ((GH, Path.unlink), (GHIDRA_122, Path.unlink), (ADB, lambda p: p.chmod(0o644))):
            program = self.tools / place / PROGRAMS[place]
            damage(program)
            self.calls.unlink()
            r = self.run_script()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("Nothing changed.", r.stdout)
            self.assertTrue(os.access(program, os.X_OK))
            self.assertEqual(len(self.calls.read_text(encoding="utf-8").splitlines()), 1)  # that tool only

    def test_only_linux_on_x86_64(self):
        for system, machine in (("Darwin", "arm64"), ("Linux", "aarch64")):
            self.uname(system, machine)
            r = self.run_script()
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Linux on x86-64 only", r.stderr)
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
