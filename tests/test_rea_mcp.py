"""scripts/rea_mcp.sh finds Node, the JDK and Ghidra in a Linux and in a Mac tools folder, all made up (a stand-in for
`uname` says which machine it is). tests/test_emu.py holds the cases of the tools drive's link."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "rea_mcp.sh"
COMMANDS = ("sh", "git", "dirname", "ls", "sort", "tail", "env", "grep", "sed", "readlink")  # all that the script calls; no node

VERSIONS = "^22.23.4 || ^24.22.1 || >=26.12.1"  # what rea-agents 6.8.0 asks for


def executable(path, text="#!/bin/sh\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(0o755)


@unittest.skipUnless(os.name == "posix" and all(map(shutil.which, COMMANDS)), "needs sh and git")
class PrintEnv(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "home"
        self.tools, self.bin = self.home / ".local/gamelab-tools", self.home / "fakebin"
        self.bin.mkdir(parents=True)
        for name in COMMANDS:
            (self.bin / name).symlink_to(shutil.which(name))
        executable(self.tools / "ghidra/ghidra_12.1.4_PUBLIC/support/analyzeHeadless")

    def machine(self, system, machine):
        executable(self.bin / "uname", f'#!/bin/sh\n[ "$1" = -m ] && echo {machine} || echo {system}\n')

    def run_script(self, *args):
        return subprocess.run([str(self.bin / "sh"), str(SCRIPT), *args], cwd=self.home, stdin=subprocess.DEVNULL,
                              env={"HOME": str(self.home), "PATH": str(self.bin)}, capture_output=True, text=True, timeout=60)

    def show(self):
        r = self.run_script("--print-env")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_linux_layout(self):
        self.machine("Linux", "x86_64")
        executable(self.tools / "java/jdk-25.0.5.1+2/bin/java")
        executable(self.tools / "node-v22.1.0-linux-x64/bin/node")
        executable(self.tools / "node-v23.1.0-darwin-arm64/bin/node")  # of the other machine: never taken
        out = self.show()
        self.assertIn(f"JAVA_HOME={self.tools}/java/jdk-25.0.5.1+2\n", out)
        self.assertIn(f"GHIDRA_INSTALL_DIR={self.tools}/ghidra/ghidra_12.1.4_PUBLIC\n", out)
        self.assertIn(f"# node: {self.tools}/node-v22.1.0-linux-x64/bin/node (drive)\n", out)

    def test_mac_layout(self):
        self.machine("Darwin", "arm64")
        executable(self.tools / "java/jdk-25.0.5.1.jdk/Contents/Home/bin/java")
        executable(self.tools / "node-v22.1.0-darwin-arm64/bin/node")
        executable(self.tools / "node-v23.1.0-linux-x64/bin/node")
        out = self.show()
        self.assertIn(f"JAVA_HOME={self.tools}/java/jdk-25.0.5.1.jdk/Contents/Home\n", out)
        self.assertIn(f"GHIDRA_INSTALL_DIR={self.tools}/ghidra/ghidra_12.1.4_PUBLIC\n", out)
        self.assertIn(f"# node: {self.tools}/node-v22.1.0-darwin-arm64/bin/node (drive)\n", out)

    def test_node_on_path(self):
        self.machine("Linux", "x86_64")
        executable(self.bin / "node")
        self.assertIn(f"# node: {self.bin}/node (PATH)\n", self.show())

    def test_no_node(self):
        self.machine("Linux", "x86_64")
        executable(self.bin / "npx", "#!/bin/sh\necho started\n")  # as Windows' own npx on a WSL PATH
        self.assertIn("# node: missing (PATH)\n", self.show())
        r = self.run_script("mcp")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("no Node", r.stderr)
        self.assertIn(VERSIONS, r.stderr)

    def test_no_npx_or_the_one_of_windows(self):
        self.machine("Linux", "x86_64")
        executable(self.bin / "node")
        r = self.run_script("mcp")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("no npx", r.stderr)
        self.assertIn(VERSIONS, r.stderr)
        executable(self.bin / "npx", "#!/bin/sh\necho started\n")
        (self.bin / "readlink").unlink()
        executable(self.bin / "readlink", "#!/bin/sh\necho '/mnt/c/Program Files/nodejs/npx'\n")
        r = self.run_script("mcp")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("any npx under /mnt/ is refused", r.stderr)
        self.assertIn("/mnt/c/Program Files/nodejs/npx", r.stderr)
        self.assertIn(VERSIONS, r.stderr)

    def test_a_start_without_a_jdk_says_so(self):
        self.machine("Linux", "x86_64")
        executable(self.bin / "node")
        executable(self.bin / "npx", "#!/bin/sh\necho started\n")
        r = self.run_script("mcp")
        self.assertEqual((r.returncode, r.stdout), (0, "started\n"))  # stdout belongs to the server
        self.assertIn("no JDK", r.stderr)
        executable(self.tools / "java/jdk-25.0.5.1+2/bin/java")
        r = self.run_script("mcp")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "started\n", ""))


if __name__ == "__main__":
    unittest.main()
