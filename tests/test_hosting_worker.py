"""Runs the tests of the hosted copy's Worker (WEB-15), which are JavaScript: `node --test` in `hosting/worker`, and its check
over the made-up export.

Why here: the gate of this repository is pytest, and the Worker is the lock on private pages, so a change that breaks it must
fail the same command. They skip without node 22.13 or newer (the first with `node:sqlite` and no flag) or without the
library, which `npm ci --ignore-scripts --prefix hosting/worker` fetches; CI has both.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WORKER = Path(__file__).resolve().parent.parent / "hosting" / "worker"
LINE = re.compile(r"hidden: 0 of \d+ replies without a session name the folder, a stored file or a private address\n"
                  r"hosted: (\d+) of (\d+) exported addresses served byte-equal with a session; (\d+) of (\d+) requests without one "
                  r"refused; 0 reads of an ordinary key without a session; 0 replies cacheable by a shared cache; (\d+) of (\d+) "
                  r"public addresses served without one; (\d+) of (\d+) stored files open only with the key")


def missing():
    node = shutil.which("node")
    if node is None:
        return "node is not installed"
    version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
    found = re.match(r"v(\d+)\.(\d+)", version)
    if not found or (int(found[1]), int(found[2])) < (22, 13):
        return f"node {version or '?'} is older than 22.13"
    if not (WORKER / "node_modules" / "@simplewebauthn" / "server").is_dir():
        return "run: npm ci --ignore-scripts --prefix hosting/worker"
    return None


class HostingWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        reason = missing()
        if reason:
            raise unittest.SkipTest(reason)

    def node(self, *args, **env):
        return subprocess.run(["node", *args], cwd=WORKER, capture_output=True, text=True, encoding="utf-8", timeout=300,
                              env={**os.environ, **env})

    def test_the_worker_tests_pass(self):
        out = self.node("--test", "--test-reporter=tap")
        self.assertEqual(out.returncode, 0, out.stdout[-4000:])
        self.assertGreater(int(re.search(r"^# pass (\d+)$", out.stdout, re.M)[1]), 100)  # the files were found
        self.assertRegex(out.stdout, r"(?m)^# skipped 0$")

    def test_the_check_passes_over_the_made_up_export(self):
        with tempfile.TemporaryDirectory() as empty:
            out = self.node("check.mjs", GAMELAB_WORK_DIR=empty)
        self.assertEqual(out.returncode, 0, out.stderr)
        n = [int(x) for x in LINE.fullmatch(out.stdout.strip()).groups()]
        self.assertTrue(n[0] == n[1] > 0 and n[2] == n[3] > 0 and n[4] == n[5] > 0 and n[6] == n[7] > 4096, out.stdout)

    def test_the_check_refuses_an_export_without_its_list(self):
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "hosting" / "assets" / ("0" * 32) / "p").mkdir(parents=True)
            out = self.node("check.mjs", GAMELAB_WORK_DIR=work)
        self.assertEqual((out.returncode, out.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main()
