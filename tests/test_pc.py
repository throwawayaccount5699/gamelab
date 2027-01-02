"""scripts/pc.py: the Mac's half of the PC transport (ENV-8). `Local` runs the real helper on a temporary root; a
fake `ssh` on PATH stands in for a connection. No test opens one, and every config value is made up."""
import argparse
import ast
import base64
import contextlib
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import pc  # noqa: E402
import pc_remote  # noqa: E402
from tests import test_clean_streams as frames  # noqa: E402
from tests.test_history import _dead_pid  # noqa: E402
from tests.test_records import hero_units, put_record  # noqa: E402
from tools import clean_streams, history, lineup_seeds, raid, record_file, records, score_pool  # noqa: E402

CONFIG = {"ssh": "someone@pc.example", "distro": "Distro-1", "user": "worker", "wsl_root": "/srv/root"}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.work, self.root = self.tmp / "afk-work", self.tmp / "pcroot"
        self.work.mkdir()
        self.root.mkdir()
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work),
                                           "GAMELAB_PC_CONFIG": str(self.tmp / "pc.json")})
        env.start()
        self.addCleanup(env.stop)
        app = mock.patch.object(pc, "TAILSCALE_APP", str(self.tmp / "no-tailscale"))
        app.start()
        self.addCleanup(app.stop)
        self.config = {**CONFIG, "wsl_root": str(self.root), "wsl_python": sys.executable}
        self.write_config(self.config)

    def write_config(self, value):
        (self.tmp / "pc.json").write_text(json.dumps(value), encoding="utf-8")

    def main(self, *args, transport=pc.Local):
        out = io.StringIO()
        code = pc.main(["pc.py", *args], transport=transport, out=out)
        return code, out.getvalue().splitlines()

    def logs(self):
        return "".join(p.read_text(encoding="utf-8") for p in (self.work / "logs").glob("pc-*.log"))

    def fake_ssh(self, body):
        """Put an `ssh` on PATH that runs `body` (Python) and records the arguments of each call."""
        self.calls = self.tmp / "calls.jsonl"
        self.fake("ssh", body)

    def fake(self, program, body):
        folder = self.tmp / "bin"
        folder.mkdir(exist_ok=True)
        self.calls = self.tmp / "calls.jsonl"
        script = folder / program
        script.write_text(f"#!{sys.executable}\nimport json, os, subprocess, sys, time\n"
                          f"with open({str(self.calls)!r}, 'a') as f:\n    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
                          f"{body}\n", encoding="utf-8")
        script.chmod(0o755)
        p = mock.patch.dict(os.environ, {"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"})
        p.start()
        self.addCleanup(p.stop)


class ConfigTest(Base):
    def test_no_config_exits_2_and_names_the_variable(self):
        (self.tmp / "pc.json").unlink()
        code, lines = self.main("check")
        self.assertEqual((code, len(lines)), (2, 1))
        self.assertIn("GAMELAB_PC_CONFIG", lines[0])

    def test_default_config_is_in_the_work_folder(self):
        (self.work / "pc-sync").mkdir()
        (self.tmp / "pc.json").rename(self.work / "pc-sync" / "pc.json")
        del os.environ["GAMELAB_PC_CONFIG"]
        self.assertEqual(pc.load_config()["distro"], "Distro-1")

    def test_missing_key_exits_2_and_names_it(self):
        for key in pc.REQUIRED:
            self.write_config({k: v for k, v in self.config.items() if k != key})
            code, lines = self.main("check")
            self.assertEqual((code, len(lines)), (2, 1))
            self.assertIn(f"`{key}`", lines[0])

    def test_bad_value_exits_2_and_does_not_print_it(self):
        for key in (*pc.REQUIRED, *pc.DEFAULTS):
            for bad in ("/zebra x", "/zebra'x", '/zebra"x', "/zebra;x", "/zebra\n", "-zebra", "", 5):
                self.write_config({**self.config, key: bad})
                code, lines = self.main("check")
                self.assertEqual((code, len(lines)), (2, 1), (key, bad))
                self.assertIn(f"`{key}`", lines[0])
                self.assertNotIn("zebra", lines[0])

    def test_relative_root_exits_2(self):
        self.write_config({**self.config, "wsl_root": "~/root"})
        code, lines = self.main("check")
        self.assertEqual(code, 2)
        self.assertIn("`wsl_root`", lines[0])

    def test_config_that_is_not_json_exits_2(self):
        for text in ("{", "[]"):
            (self.tmp / "pc.json").write_text(text, encoding="utf-8")
            self.assertEqual(self.main("check")[0], 2)

    def test_other_keys_are_ignored_and_defaults_filled(self):
        self.write_config({**CONFIG, "root": "X:\\a b", "python": "X:\\c d"})
        self.assertEqual(pc.load_config(), {**CONFIG, **pc.DEFAULTS})


class HereTest(Base):
    """A config of the PC itself: the same helper and run root, no ssh (`Here`)."""

    def setUp(self):
        super().setUp()
        self.config = {"here": True, "wsl_root": str(self.root), "wsl_python": sys.executable}
        self.write_config(self.config)

    def refused(self, word, **more):
        """The verb asks no helper: a root that is let in by mistake may be a real folder, and `check` installs one there."""
        self.write_config({**self.config, **more})
        code, lines = self.main("runs", "--local", transport=None)
        self.assertEqual((code, len(lines)), (2, 1), lines)
        self.assertIn(word, lines[0])

    def test_here_needs_no_ssh_distro_or_user(self):
        self.assertEqual(pc.load_config(), {**pc.DEFAULTS, **self.config})
        self.fake_ssh("sys.exit(9)")
        code, lines = self.main("check", transport=None)
        self.assertEqual((code, len(lines)), (0, 1), lines)
        self.assertTrue(lines[0].startswith("pc: reachable; "), lines)
        self.assertFalse(self.calls.exists())

    def test_here_with_ssh_exits_2(self):
        self.refused("both `here` and `ssh`", ssh="someone@pc.example")

    def test_here_is_true_or_false(self):
        self.refused("`here`", here="yes")
        self.write_config({**CONFIG, "here": False})
        self.assertEqual(pc.load_config(), {**CONFIG, **pc.DEFAULTS})

    def test_here_still_needs_a_run_root(self):
        self.write_config({"here": True})
        self.assertIn("`wsl_root`", self.main("check", transport=None)[1][0])

    def test_the_run_root_is_no_folder_of_the_project(self):
        link = self.tmp / "link"
        link.symlink_to(self.work)
        for key in ("wsl_root", "tests_root"):
            for bad in (self.tmp, self.work, self.work / "runs", self.tmp / "afk-work-hotupdate", ROOT, ROOT / "x", ROOT.parent, link):
                if (key, bad) == ("tests_root", self.tmp):  # it holds the run root too, which is refused before
                    continue
                with self.subTest(key=key, bad=bad):
                    self.refused("a folder of the project", **{key: str(bad)})

    def test_the_other_folders_of_the_project(self):
        """The game folder, and the default work folder and the notes, whatever GAMELAB_WORK_DIR says."""
        beside, builds = pc.paths.main_checkout().parent, self.tmp / "builds"
        with mock.patch.dict(os.environ, {"GAMELAB_GAME_DIR": str(builds)}):
            for bad in (builds, beside / "afk-work" / "x", beside / "afk-work-hotupdate", beside / pc.paths.NOTES_DIR_NAME / "x"):
                with self.subTest(bad=bad):
                    self.refused("a folder of the project", wsl_root=str(bad))
        with mock.patch.dict(os.environ, {"GAMELAB_NOTES_DIR": str(self.tmp / "notes")}):
            self.refused("a folder of the project", wsl_root=str(self.tmp / "notes" / "x"))

    def test_a_linked_root_is_checked_and_used_as_what_it_is(self):
        (self.tmp / "far" / "deep").mkdir(parents=True)
        (self.tmp / "link").symlink_to(self.tmp / "far" / "deep")
        (self.work / "deep").mkdir()
        (self.tmp / "in-work").symlink_to(self.work / "deep")
        self.refused("a folder of the project", wsl_root=f"{self.tmp}/in-work/../runs")  # the words say TMP/runs
        self.write_config({**self.config, "wsl_root": f"{self.tmp}/link", "tests_root": f"{self.tmp}/link/../tests",
                           "wsl_python": f"{self.tmp}/link/{pc_remote.WRAPPER}"})
        far = self.tmp / "far"
        for given in (f"{self.tmp}/link", f"{self.tmp}/link/"):
            self.write_config({**json.loads((self.tmp / "pc.json").read_text(encoding="utf-8")), "wsl_root": given})
            config = pc.load_config()
            self.assertEqual((config["wsl_root"], pc.tests_root(config), config["wsl_python"]),
                             (f"{far}/deep", f"{far}/tests", f"{far}/deep/{pc_remote.WRAPPER}"))

    def test_the_home_folder_in_wsl_python(self):
        self.write_config({**self.config, "wsl_python": "~/x/python"})
        self.assertEqual(pc.load_config()["wsl_python"], f"{Path.home()}/x/python")

    def test_init_refuses_a_link_that_leads_out(self):
        inside = self.root / "afk-simulator" / "a"
        inside.mkdir(parents=True)
        (self.root / "good").symlink_to(inside)  # leads to another place of the root
        (inside / "python").symlink_to(sys.executable)  # a program: nothing that a run writes
        self.assertEqual(self.main("init", transport=None)[0], 0)
        (self.tmp / "elsewhere").mkdir()
        shutil.rmtree(self.root / "afk-work")
        for place, target in (("afk-work", self.work), ("afk-work", self.tmp / "elsewhere"), ("runs/x", self.work / "history"),
                              ("staging/file", self.work / "one.json")):
            link = self.root / place
            link.symlink_to(target)
            code, lines = self.main("init", transport=None)
            self.assertEqual((code, len(lines)), (2, 1), lines)
            self.assertIn(f"a link that leads out of it: {place}", lines[0])
            link.unlink()
        self.assertEqual(list(self.work.rglob("SPOOL_ONLY")), [])

    def looked(self, word, *command):
        """Each command that asks the helper is refused with `word`, before the helper is even installed."""
        for args in (command,) if command else (("init",), ("check",), ("runs",), ("inputs", "--push")):
            code, lines = self.main(*args, transport=None)
            self.assertEqual((code, len(lines)), (2, 1), (args, lines))
            self.assertIn(word, lines[0])
        self.assertEqual(list(self.root.rglob("helper-*")), [])

    def test_a_file_with_another_name_elsewhere(self):
        for work in pc_remote.WORK_FOLDERS:
            (self.root / work / "modes").mkdir(parents=True)
            (self.work / "won.json").write_text("{}", encoding="utf-8")
            os.link(self.work / "won.json", self.root / work / "modes" / "won.json")
            self.looked(f"a file with a second hard link: {work}/modes/won.json")
            (self.work / "won.json").unlink()
        (self.root / "runs").mkdir()
        (self.root / "runs" / "a").touch()
        os.link(self.root / "runs" / "a", self.root / "runs" / "b")  # only the work folders hold results
        self.assertEqual(self.main("init", transport=None)[0], 0)

    def test_a_clone_that_belongs_to_another_repository(self):
        (self.root / "afk-simulator").mkdir()
        (self.root / "afk-simulator" / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")
        self.looked("a .git that is a file and names another repository: afk-simulator/.git")

    def test_a_link_to_itself_and_a_folder_that_cannot_be_read(self):
        loop = self.root / "runs"
        loop.symlink_to(loop)
        self.looked("a link that leads to itself: runs")
        self.assertEqual([pc.real(p) for p in (loop, loop / "below", self.root / "none")], [None, None, self.root.resolve() / "none"])
        loop.unlink()
        self.write_config({**self.config, "wsl_root": f"{self.tmp}/round"})
        (self.tmp / "round").symlink_to(self.tmp / "round")
        self.looked("leads to itself", "runs", "--local")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_folder_below_the_root_that_cannot_be_read(self):
        shut = self.root / "runs"
        shut.mkdir()
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o755)
        self.looked("a folder that cannot be read: runs")

    def test_the_look_is_once_a_command(self):
        with mock.patch.object(pc, "leads_out", side_effect=pc.leads_out) as look:
            far = pc.Here(pc.load_config())
            for verb in ("init", "info", "runs", "echo"):
                far.call(verb)
        self.assertEqual(look.call_count, 1)

    def test_room_looks_itself(self):
        """Whatever its first call to the helper does."""
        self.root.joinpath("runs").symlink_to(self.work)
        with mock.patch.object(pc.Here, "call", return_value=({"runs": [], "active": {}}, b"")), \
                self.assertRaises(pc.PcError) as e:
            pc.room(pc.Here(pc.load_config()), "smoke-1", None)
        self.assertIn("leads out of it: runs", str(e.exception))

    def test_the_places_that_the_project_links_to(self):
        disk = self.tmp / "disk"
        (disk / "lineup" / "a").mkdir(parents=True)
        (disk / "won.json").touch()
        (self.work / "packs").mkdir()
        (self.work / "lineup").symlink_to(disk / "lineup")
        (self.work / "packs" / "won.json").symlink_to(disk / "won.json")
        (self.work / "packs" / "loop").symlink_to(self.work / "packs" / "loop")  # no concern of the run root
        self.refused("a folder of the project", wsl_root=str(disk / "lineup" / "a"))
        self.write_config(self.config)
        (self.root / "one").symlink_to(disk / "won.json")
        self.looked("leads out of it: one")

    def test_both_work_folders_beside_the_one_in_use(self):
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.tmp / "afk-work-hotupdate")}):
            self.refused("a folder of the project", wsl_root=str(self.work / "x"))

    def test_the_home_folder_in_tests_root(self):
        for bad in ("tests", "~nobody-of-this-name/tests"):
            self.refused("`tests_root` is not absolute", tests_root=bad)
        self.write_config({**self.config, "tests_root": "~/x-tests"})
        self.assertEqual(pc.load_config()["tests_root"], str(Path.home().resolve() / "x-tests"))

    def test_the_helper_gets_no_git_variables(self):
        with mock.patch.dict(os.environ, {"GIT_DIR": "/no/such", "GIT_INDEX_FILE": "x"}), \
                mock.patch.object(pc.subprocess, "run", side_effect=pc.subprocess.run) as run, \
                mock.patch.object(pc.subprocess, "Popen", side_effect=pc.subprocess.Popen) as started, \
                mock.patch.object(pc.shutil, "which", return_value=None):
            pc.Here(pc.load_config()).run(["true"], b"", 9)
            pc.Here(pc.load_config()).anchor("smoke-1", 1)
        for call in (run.call_args, started.call_args):
            self.assertEqual([k for k in call.kwargs["env"] if k.startswith("GIT_")], [])
            self.assertEqual(call.kwargs["env"]["PATH"], os.environ["PATH"])

    def test_link_says_here(self):
        with mock.patch.object(pc, "LINK_BYTES", 1000):
            code, lines = self.main("check", "--link", transport=None)
        self.assertEqual((code, lines[1].endswith(", path here")), (0, True), lines)

    def test_a_missing_wrapper_is_said_as_over_ssh(self):
        self.write_config({**self.config, "wsl_python": f"{self.root}/{pc_remote.WRAPPER}"})
        code, lines = self.main("check", transport=None)
        self.assertEqual(code, 3)
        self.assertIn("capped-python, is missing on the PC", lines[0])

    def test_the_printed_lines_name_no_folder(self):
        far = pc.Here(pc.load_config())
        self.assertEqual(far.scrub(f"{self.root}/a {pc.tests_root(self.config)}/b {Path.home()}/c"), "PCROOT/a PCTESTS/b HOME/c")

    def test_a_command_under_the_cap(self):
        config, line = pc.load_config(), ["/tree/python", "-X", f"gamelab_root={self.root}", "gate.py", "--sim"]
        self.assertEqual(pc.capped(config, ["/tree/python", "gate.py", "--sim"]), line)
        (self.root / "staging").mkdir()
        (self.root / pc_remote.CAP).write_text("3\n", encoding="utf-8")
        with self.assertRaises(pc.PcError) as e:
            pc.capped(config, ["/tree/python", "gate.py", "--sim"])
        self.assertIn("capped-python, is missing on the PC; set \"wsl_python\"", str(e.exception))
        (self.root / pc_remote.WRAPPER).touch()
        wrapper, *rest = pc.capped(config, ["/tree/python", "gate.py", "--sim"])
        self.assertEqual((wrapper, rest[-5:]), (f"{self.root}/{pc_remote.WRAPPER}", line))
        said = subprocess.run([sys.executable, *rest[:-5], sys.executable, *line[1:3], "-c",
                               "import sys; print(sys._xoptions['gamelab_root'], sys.argv[1:])", "x y"],
                              capture_output=True, text=True, check=True).stdout  # what the wrapper's python does with it
        self.assertEqual(said, f"{self.root} ['x y']\n")

    RUNNER = "runs/smoke-1/pc_remote.py"

    def test_the_anchor_is_a_unit_of_the_user(self):
        self.fake("systemd-run", "")
        with mock.patch.object(pc.subprocess, "Popen", side_effect=pc.subprocess.Popen) as started:
            pc.Here(pc.load_config()).anchor("smoke-1", 2)
        self.assertEqual(started.call_count, 1)  # nothing beside systemd-run
        self.assertEqual(json.loads(self.calls.read_text(encoding="utf-8")), [
            "--user", "--quiet", "--collect", f"--working-directory={self.root}", "--", sys.executable, "-I", "-X", "utf8",
            f"{self.root}/{self.RUNNER}", "run", "smoke-1", "2"])

    def session(self):
        """What the anchor starts by itself, in a session of its own."""
        with mock.patch.object(pc.subprocess, "Popen") as started, \
                mock.patch.object(pc.Here, "run", return_value=(1, b"", b"Failed to connect to bus")):
            pc.Here(pc.load_config()).anchor("smoke-1", 2)
        self.assertEqual(started.call_args.args[0], [sys.executable, "-I", "-X", "utf8", f"{self.root}/{self.RUNNER}", "run", "smoke-1", "2"])
        self.assertEqual((started.call_args.kwargs["start_new_session"], started.call_args.kwargs["cwd"]), (True, str(self.root)))

    def test_the_anchor_without_systemd_is_a_new_session(self):
        with mock.patch.object(pc.shutil, "which", return_value=None):
            self.session()
        self.assertEqual(self.logs(), "")

    def test_the_anchor_when_systemd_refuses_is_a_new_session_and_the_log_says_why(self):
        with mock.patch.object(pc.shutil, "which", return_value="/usr/bin/systemd-run"):
            self.session()
        self.assertIn("Failed to connect to bus", self.logs())


class SshTest(Base):
    """The real `Ssh` class against a fake `ssh` program."""

    def check_fails(self, body, timeout=60):
        self.fake_ssh(body)
        with mock.patch.object(pc.Ssh.call, "__defaults__", (None, timeout)):
            code, lines = self.main("check", transport=pc.Ssh)
        self.assertEqual((code, len(lines)), (3, 1), lines)
        return lines[0]

    def test_ssh_non_zero_exits_3(self):
        line = self.check_fails("sys.stderr.write('connect to host pc.example: refused'); sys.exit(255)")
        self.assertIn("exit 255", line)
        self.assertIn("connect to host <pc>: refused", self.logs())
        self.assertNotIn("pc.example", self.logs())

    def test_ssh_timeout_exits_3(self):
        self.assertIn("did not answer within", self.check_fails("time.sleep(60)", timeout=0.5))

    def test_no_reply_line_exits_3(self):
        self.assertIn("no answer (exit 0)", self.check_fails("print('hello')"))

    def test_reply_line_that_is_cut_exits_3(self):
        self.assertIn("cannot be read", self.check_fails("print('@@pc {\"ok\": tr')"))

    def test_reply_that_is_not_an_object_exits_3(self):
        self.assertIn("cannot be read", self.check_fails("print('@@pc 5')"))

    def test_no_ssh_program_exits_3(self):
        with mock.patch.object(pc, "SSH", [str(self.tmp / "no-ssh")]):
            code, lines = self.main("check", transport=pc.Ssh)
        self.assertEqual((code, len(lines)), (3, 1))

    def test_text_and_carriage_returns_around_the_reply(self):
        reply = {"ok": True, "data": {"x": 1}, "bytes": 5, "sha256": hashlib.sha256(b"hello").hexdigest()}
        out = b"Welcome\r\n@@pc not the last\r\n\r\n@@pc " + json.dumps(reply).encode() + b"\r\n" \
            + base64.encodebytes(b"hello").replace(b"\n", b"\r\n")
        self.fake_ssh(f"sys.stdin.read(); sys.stdout.buffer.write({out!r}); sys.exit(7)")
        self.assertEqual(pc.Ssh(pc.load_config()).call("info"), ({"x": 1}, b"hello"))

    def test_whole_path_through_ssh_and_a_remote_shell(self):
        self.fake_ssh("command = sys.argv[-1].partition(' -- ')[2]\n"
                      "sys.exit(subprocess.run(['bash', '-c', command]).returncode)")
        code, lines = self.main("check", transport=pc.Ssh)
        self.assertEqual(code, 0, lines)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        self.assertEqual(len(calls), 4)  # the call, the install, the call again, the comparison
        for call in calls:
            self.assertEqual(call[:-1], [*pc.SSH[1:], "someone@pc.example"])
            self.assertTrue(call[-1].startswith("wsl.exe -d Distro-1 -u worker --cd / -- "))
        self.assertTrue(calls[1][-1].endswith(" -- bash -s"))
        self.assertLess(max(len(c[-1]) for c in calls), 1000)

    def test_anchor_asks_windows_for_the_process(self):
        self.fake_ssh("print('@@pc {\"ProcessId\":12,\"ReturnValue\":0}\\r')")
        far = pc.Ssh({**CONFIG, **pc.DEFAULTS})
        far.anchor("smoke-1", 2)
        call = json.loads(self.calls.read_text())
        self.assertEqual(call[-2], "someone@pc.example")
        command, encoded = call[-1].rsplit(" ", 1)
        self.assertEqual(command, "powershell -NoProfile -NonInteractive -EncodedCommand")
        self.assertIn("'wsl.exe -d Distro-1 -u worker --cd /srv/root -- python3 -I -X utf8 "
                      "/srv/root/runs/smoke-1/pc_remote.py run smoke-1 2'", base64.b64decode(encoded).decode("utf-16-le"))
        with self.assertRaises(ValueError):
            far.anchor("x'; y", 1)

    def test_every_launch_goes_through_the_python_of_the_config(self):
        self.fake_ssh("print('@@pc {\"ReturnValue\":0}')")
        wrapper = f"/srv/root/{pc_remote.WRAPPER}"
        far = pc.Ssh({**CONFIG, **pc.DEFAULTS, "wsl_python": wrapper})
        with contextlib.suppress(pc.PcError):  # the fake has no reply for a call
            far.call("info")
        far.anchor("smoke-1", 1)
        call, anchor = (json.loads(line)[-1] for line in self.calls.read_text().splitlines())
        anchor = base64.b64decode(anchor.rsplit(" ", 1)[1]).decode("utf-16-le")
        self.assertIn(f" --cd / -- {wrapper} -I -X utf8 {far.helper}", call)
        self.assertIn(f" --cd /srv/root -- {wrapper} -I -X utf8 /srv/root/runs/smoke-1/pc_remote.py run", anchor)

    def test_a_missing_wrapper_is_named_with_the_way_out(self):
        self.fake_ssh("command = sys.argv[-1].partition(' -- ')[2]\n"
                      "sys.exit(subprocess.run(['bash', '-c', command]).returncode)")
        wrapper = self.root / pc_remote.WRAPPER
        self.write_config({**self.config, "wsl_python": str(wrapper)})
        way_out = '; set "wsl_python" in the PC config (pc.json) to a python of the PC (python3), run `pc.py threads N`, ' \
                  "then set it back"
        for args in (["init"], ["threads", "2"], ["threads"], ["check"]):
            code, lines = self.main(*args, transport=pc.Ssh)
            self.assertEqual((code, len(lines)), (3, 1), lines)
            self.assertIn("the wrapper of the cap, PCROOT/staging/capped-python, is missing on the PC" + way_out, lines[0])
        wrapper.parent.mkdir()
        wrapper.write_text("#!/bin/sh\nexec /no/such/python\n", encoding="utf-8")
        wrapper.chmod(0o755)
        code, lines = self.main("init", transport=pc.Ssh)
        self.assertEqual((code, len(lines)), (3, 1), lines)
        self.assertIn("capped-python, does not start its python" + way_out, lines[0])
        self.assertIn("/no/such/python", self.logs())

    def test_anchor_refused_by_windows(self):
        self.fake_ssh("print('@@pc {\"ProcessId\":null,\"ReturnValue\":9}')")
        with self.assertRaises(pc.PcError) as e:
            pc.Ssh({**CONFIG, **pc.DEFAULTS}).anchor("smoke-1", 1)
        self.assertEqual(e.exception.code, 3)


class LocalTest(Base):
    """The whole protocol with the real helper."""

    def setUp(self):
        super().setUp()
        self.pc = pc.Local(pc.load_config())

    def test_check(self):
        code, lines = self.main("check")
        self.assertEqual((code, len(lines)), (0, 1))
        self.assertRegex(lines[0], r"^pc: reachable; \d+ processors; (\d+ GB memory free|memory free unknown); "
                                   r"\d+ GB disk free; inputs 0 of 0 files in step, 0 pc-only; "
                                   r"runs: 0 live, 0 queued, 0 to fetch$")

    def test_unknown_memory_is_said(self):
        info = {"processors": 4, "memory_free": None, "disk_free": 5 * 10**9,
                "runs": {"live": 1, "queued": 2, "to_fetch": 3}}
        with mock.patch.object(pc.Local, "call", return_value=(info, b"")), mock.patch.object(pc, "Inputs") as inputs:
            inputs.return_value.line.return_value = "inputs: 7 of 7 files in step, 0 pc-only"
            inputs.return_value.send = []
            _, lines = self.main("check")
        self.assertEqual(lines, ["pc: reachable; 4 processors; memory free unknown; 5 GB disk free; "
                                 "inputs 7 of 7 files in step, 0 pc-only; runs: 1 live, 2 queued, 3 to fetch"])

    def test_check_under_a_cap(self):
        info = {"processors": 32, "memory_free": None, "disk_free": 5 * 10**9, "cap": 14, "usable": 14, "ours": [17, 18],
                "runs": {"live": 1, "queued": 0, "to_fetch": 0}}
        with mock.patch.object(pc.Local, "call", return_value=(info, b"")), mock.patch.object(pc, "Inputs") as inputs:
            inputs.return_value.line.return_value = "inputs: 7 of 7 files in step, 0 pc-only"
            inputs.return_value.send = []
            code, lines = self.main("check")
            self.assertEqual(code, 0)
            self.assertIn("; 32 processors, ours on 14 (cap 14), 1 of 18 processes outside the cap; memory", lines[0])
            info["usable"] = 32
            code, lines = self.main("check")
        self.assertEqual((code, len(lines)), (2, 1))
        self.assertIn('ours on 32 (cap 14), 1 of 18 processes outside the cap; the PC config (pc.json) needs "wsl_python": '
                      '"PCROOT/staging/capped-python"', lines[0])

    def test_threads_prints_the_cap(self):
        wrapper = f"{self.root}/{pc_remote.WRAPPER}"
        facts = {"processors": 32, "cap": 14, "usable": 14, "ours": [18, 18]}
        lines = {}
        for name, python, more, args in (
                ("full", wrapper, {}, ["14"]), ("asked", wrapper, {}, []), ("part", wrapper, {"ours": [17, 18]}, ["14"]),
                ("config", "python3", {}, ["14"]), ("lifted", wrapper, {"cap": None}, ["0"]),
                ("mac", "python3", {"cap": None, "usable": None, "ours": None}, [])):
            self.write_config({**self.config, "wsl_python": python})
            with mock.patch.object(pc.Local, "call", return_value=({**facts, **more}, b"")) as call:
                lines[name] = self.main("threads", *args)
            self.assertEqual(call.call_args[0], ("threads" if args else "info",))
        whole = "cap 14 of 32 processors; 18 of 18 processes of ours on them"
        self.assertEqual(lines["full"], (0, [whole]))
        self.assertEqual(lines["asked"], (0, [whole]))
        self.assertEqual(lines["part"], (1, [whole.replace("18 of", "17 of")]))
        self.assertEqual((lines["config"][0], lines["config"][1][0], len(lines["config"][1])), (1, whole, 2))
        self.assertIn('needs "wsl_python": "PCROOT/staging/capped-python"', lines["config"][1][1])
        self.assertEqual(lines["lifted"], (0, ["no cap; 32 processors; 18 of 18 processes of ours on them"]))
        self.assertEqual(lines["mac"], (0, ["no cap: processors cannot be capped there; 32 processors"]))

    def test_threads_that_are_no_number(self):
        for bad in ("-1", "x", "1.5", "", "14%"):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                self.main("threads", bad)
            self.assertEqual(e.exception.code, 2, bad)

    @unittest.skipIf(hasattr(os, "sched_setaffinity"), "Linux has processors to choose")
    def test_threads_where_there_is_no_affinity(self):
        code, lines = self.main("threads", "2")
        self.assertEqual((code, len(lines)), (2, 1))
        self.assertIn("takes a Linux helper", lines[0])
        self.assertFalse((self.root / pc_remote.CAP).exists())

    def test_check_link(self):
        code, lines = self.main("check", "--link")
        self.assertEqual((code, len(lines)), (0, 2))
        self.assertRegex(lines[1], r"^link: up [\d.]+ MB/s, down [\d.]+ MB/s, path unknown$")
        saved = json.loads((self.work / "pc-runs" / "link.json").read_text(encoding="utf-8"))
        self.assertGreater(saved["up_mb_s"], 0)
        self.assertGreater(saved["down_mb_s"], 0)
        self.assertEqual(saved["path"], "unknown")

    def test_reply_of_200_kb(self):
        text = "x" * 200_000
        self.assertEqual(self.pc.call("echo", text=text)[0]["args"]["text"], text)

    def test_5_mb_each_way(self):
        data = os.urandom(5_000_000)
        self.assertEqual(self.pc.call("echo", data)[1], data)
        self.assertEqual(self.pc.call("blob", n=5_000_000)[1], bytes(5_000_000))

    def test_damaged_upload_exits_3(self):
        class Damaged(pc.Local):
            def run(self, argv, stdin, timeout):
                return super().run(argv, stdin.replace(b"\nAAAA", b"\nAAAB", 1), timeout)
        with mock.patch.object(pc.os, "urandom", bytes):
            code, lines = self.main("check", "--link", transport=Damaged)
        self.assertEqual((code, len(lines)), (3, 2))
        self.assertIn("upload arrived damaged", lines[1])

    def test_damaged_download_exits_3(self):
        class Damaged(pc.Local):
            def run(self, *a):
                code, out, err = super().run(*a)
                return code, out.replace(b"\nAAAA", b"\nAAAB", 1), err
        code, lines = self.main("check", "--link", transport=Damaged)
        self.assertEqual((code, len(lines)), (3, 2))
        self.assertIn("download arrived damaged", lines[1])

    def counting(self, install=None):
        seen = []

        class Counting(pc.Local):
            def run(self, argv, stdin, timeout):
                seen.append("install" if argv == ["bash", "-s"] else "call")
                if install and seen[-1] == "install":
                    return install(super().run, argv, stdin, timeout)
                return super().run(argv, stdin, timeout)
        return Counting, seen

    def test_missing_helper_is_installed_once(self):
        transport, seen = self.counting()
        self.assertEqual(self.main("check", transport=transport)[0], 0)
        self.assertEqual(seen, ["call", "install", "call", "call"])
        self.assertEqual(self.main("check", transport=transport)[0], 0)
        self.assertEqual(seen, ["call", "install", "call", "call", "call", "call"])
        self.assertEqual(Path(self.pc.helper).read_bytes(), pc.HELPER.read_bytes())

    def test_failed_install_exits_3(self):
        def cut(run, argv, stdin, timeout):  # the connection ends in the middle of the helper
            return run(argv, stdin[:len(stdin) // 2], timeout)

        def changed(run, argv, stdin, timeout):
            return run(argv, stdin.replace(b"import json", b"import  json", 1), timeout)

        def nothing(run, argv, stdin, timeout):
            return 0, b"", b""
        for install in (cut, changed, nothing):
            transport, seen = self.counting(install)
            code, lines = self.main("check", transport=transport)
            self.assertEqual((code, len(lines)), (3, 1), install)
            self.assertIn("could not be installed", lines[0])
            self.assertEqual(seen, ["call", "install"])
            self.assertFalse(Path(self.pc.helper).exists())

    def test_what_is_not_ours_in_staging_stays(self):
        staging = self.root / "staging"
        (staging / "folder").mkdir(parents=True)
        old = staging / "helper-0123456789ab.py"
        old.write_text("raise SystemExit('the old helper ran')\n", encoding="utf-8")
        (staging / "folder" / "a.txt").write_text("a", encoding="utf-8")
        (staging / "b.txt").write_text("b", encoding="utf-8")
        (self.work / "modes").mkdir()
        (self.work / "modes" / "a").write_text("a", encoding="utf-8")
        for args in (["init"], ["inputs", "--push", "--prune"], ["check"], ["check", "--link"], ["init"]):
            self.assertEqual(self.main(*args)[0], 0)
        self.assertEqual({str(p.relative_to(staging)) for p in staging.rglob("*")},
                         {old.name, "folder", "folder/a.txt", "b.txt", Path(self.pc.helper).name, "manifest-cache.json",
                          "pc.lock"})
        self.assertIn("the old helper ran", old.read_text(encoding="utf-8"))

    def test_helper_raising_exits_3_with_the_traceback_in_the_log(self):
        class Raising(pc.Local):
            def call(self, verb, *a, **k):
                return super().call("blob", n="many " + self.root)
        code, lines = self.main("check", transport=Raising)
        self.assertEqual((code, len(lines)), (3, 1))
        self.assertIn("TypeError", lines[0])
        self.assertIn("Traceback (most recent call last)", self.logs())
        self.assertNotIn(str(self.root), lines[0] + self.logs())

    def test_every_printed_line_is_scrubbed(self):
        host = "SOMEONE at PC.example, someone@pc.example, "

        class Leaking(pc.Local):
            def call(self, verb, *a, **k):
                if self.config["distro"] == "Fail":
                    raise pc.PcError(host + self.root + "/x", detail=host + self.root)
                return {"made": [host + self.root + "/runs"]}, b""
        code, lines = self.main("init", transport=Leaking)
        self.assertEqual((code, lines), (0, ["init: made <pc> at <pc>, <pc>, PCROOT/runs"]))
        self.write_config({**self.config, "distro": "Fail"})
        code, lines = self.main("init", transport=Leaking)
        self.assertEqual(code, 3)
        self.assertTrue(lines[0].startswith("init: <pc> at <pc>, <pc>, PCROOT/x; log: logs/pc-"), lines)
        for word in ("someone", "pc.example", str(self.root)):
            self.assertNotIn(word, (lines[0] + self.logs()).lower())

    def test_the_home_path_is_scrubbed_and_the_user_word_is_not(self):
        def scrub(text, **more):
            return pc.Local({**self.config, "ssh": "pc.example", **more}).scrub(text)
        home, short = ("/".join(("", "home", user)) for user in ("worker", "work"))
        self.assertEqual(scrub(f"in {home}/x, {home}: worker, Distro-1, {home}s/x"),
                         f"in HOME/x, HOME: worker, Distro-1, {home}s/x")
        self.assertEqual(scrub(f"afk-work/lineup of {short}/x", user="work"), "afk-work/lineup of HOME/x")
        self.assertEqual(scrub(f"{short}/runs/a, {short}/b", user="work", wsl_root=f"{short}/runs"), "PCROOT/a, HOME/b")
        self.assertEqual(scrub(f"{short}/b", user="work", wsl_root=short), "PCROOT/b")

    def test_init_twice(self):
        code, lines = self.main("init")
        self.assertEqual((code, lines), (0, ["init: made runs, trash, afk-work/history/SPOOL_ONLY"]))
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        self.assertEqual(self.main("init"), (0, ["init: everything was there; nothing changed"]))
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.rglob("*")}, before)

    def test_init_keeps_an_existing_marker(self):
        marker = self.root / "afk-work" / "history" / "SPOOL_ONLY"
        marker.parent.mkdir(parents=True)
        marker.write_text("kept", encoding="utf-8")
        self.assertEqual(self.main("init"), (0, ["init: made runs, trash"]))
        self.assertEqual(marker.read_text(encoding="utf-8"), "kept")

    def test_argument_with_quotes_arrives_unchanged(self):
        value = "a 'b' \"c\" \\ $HOME `x` %PATH%\nd\r\n\u00e9 @@pc "
        self.assertEqual(self.pc.call("echo", value=value)[0]["args"], {"value": value})

    def test_anchor_starts_a_process_of_its_own(self):
        run = self.root / "runs" / "smoke-1"
        run.mkdir(parents=True)
        (run / "pc_remote.py").write_text(
            "import os, sys\nfrom pathlib import Path\nout = Path(__file__).with_name('out')\n"
            "out.with_name('new').write_text(f'{sys.argv[1:]} {os.getsid(0) == os.getpid()}')\n"
            "os.replace(out.with_name('new'), out)\n", encoding="utf-8")
        self.pc.anchor("smoke-1", 1)
        deadline = time.monotonic() + 30
        while not (run / "out").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual((run / "out").read_text(encoding="utf-8"), "['run', 'smoke-1', '1'] True")

    def test_work_folder_inside_the_repository_exits_2(self):
        os.environ["GAMELAB_WORK_DIR"] = str(ROOT / "never")
        self.assertEqual(self.main("check", "--link")[0], 2)
        self.assertFalse((ROOT / "never").exists())


@unittest.skipUnless(hasattr(os, "sched_setaffinity") and shutil.which("taskset"), "Linux with taskset")
class CapTest(Base):
    """`threads` with the real wrapper, helper and processes. No process leaves the processors that the test was given: on the
    PC they are the cap, and `pc.py threads` counts what is outside of it while the tests run."""

    def setUp(self):
        super().setUp()
        self.wrapper = f"{self.root}/{pc_remote.WRAPPER}"
        self.all = os.sched_getaffinity(0)
        if not {0, 1} <= self.all:
            self.skipTest("the first two processors are not both there")
        self.assertEqual(self.main("threads", "1")[0], 1)  # the config does not name the wrapper yet
        self.write_config({**self.config, "wsl_python": self.wrapper})

    def child(self, text="", **k):
        """A live process that runs from the run root and says when it is there."""
        p = subprocess.Popen([sys.executable, "-c", f"import os, subprocess, sys, threading, time\n{text}\n"
                              "print('up', flush=True)\nsys.stdin.read()"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, **{"cwd": self.root, **k})
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.stdin.close)  # which ends it
        self.assertEqual(p.stdout.readline(), "up\n")
        return p

    def held(self, pid):
        return {frozenset(s) for s in pc_remote.affinities(pid).values()}

    def test_a_call_and_its_children_run_on_the_cap(self):
        code = "import os, subprocess, sys; print(os.cpu_count(), len(os.sched_getaffinity(0)), flush=True)"
        out = subprocess.run([self.wrapper, "-c", code + "; subprocess.run([sys.executable, '-c', sys.argv[1]])", code],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(out, f"{os.cpu_count()} 1\n" * 2)
        self.assertEqual(self.main("init")[0], 0)
        self.assertRegex(self.main("check")[1][0], r"processors, ours on 1 \(cap 1\), 0 of 0 processes outside the cap;")
        for text in ("", "0\n", "x\n"):
            (self.root / pc_remote.CAP).write_text(text, encoding="ascii")
            out = subprocess.run([self.wrapper, "-c", code], capture_output=True, text=True, check=True).stdout
            self.assertEqual(out, f"{os.cpu_count()} {len(self.all)}\n", text)  # what this test has
            self.assertIsNone(pc_remote.cap_of(self.root))

    def test_live_processes_are_moved_and_let_go(self):
        most = next(n for n in range(len(self.all) + 1) if n not in self.all)
        small = self.tmp / "helper.py"  # for it the PC has only the processors that this test was given
        small.write_text(pc.HELPER.read_text(encoding="utf-8").replace("os.cpu_count()", str(most)), encoding="utf-8")
        machine = mock.patch.object(pc, "HELPER", small)
        machine.start()
        self.addCleanup(machine.stop)
        ours = self.child("threading.Thread(target=time.sleep, args=(60,), daemon=True).start()\n"
                          "c = subprocess.Popen([sys.executable, '-c', 'input()'], cwd='/', stdin=subprocess.PIPE)")
        other = self.child(cwd="/")
        near = self.root.with_name(self.root.name + "-2")
        near.mkdir()
        beside = self.child(cwd=near)
        for n in (1, 1, most, 1, 0):  # both ends, the same twice, and lifted
            self.assertEqual(self.main("threads", str(n)), (0, [
                f"{f'cap {n} of' if n else 'no cap;'} {most} processors; 2 of 2 processes of ours on them"]))
            want = {frozenset(range(n or most))}
            self.assertEqual([self.held(p) for p in sorted(pc_remote.ours([self.root]))], [want] * 2)
            self.assertEqual(len(pc_remote.affinities(ours.pid)), 2)
            before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
            self.assertEqual(self.main("threads")[1][0], self.main("threads")[1][0])
            self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.rglob("*")}, before)  # asking changes nothing
            self.assertEqual([self.held(p.pid) for p in (other, beside)], [{frozenset(self.all)}] * 2)
        self.assertFalse((self.root / pc_remote.CAP).exists())

    def test_a_process_of_the_tests_root_is_ours(self):
        tests = Path(pc.tests_root(self.config))
        tests.mkdir()
        child = self.child(cwd=tests)
        self.assertIn("; 1 of 1 processes of ours", self.main("threads", "1")[1][0])
        self.assertEqual(self.held(child.pid), {frozenset({0})})

    def test_two_calls_at_once(self):
        child, codes = self.child(), []
        calls = [threading.Thread(target=lambda n=n: codes.append(self.main("threads", n)[0])) for n in ("1", "2")]
        for t in calls:
            t.start()
        for t in calls:
            t.join()
        self.assertIn(0, codes)
        self.assertEqual(self.held(child.pid), {frozenset(range(pc_remote.cap_of(self.root)))})

    def test_a_number_that_is_too_large(self):
        code, lines = self.main("threads", str(os.cpu_count() + 1))
        self.assertEqual((code, len(lines)), (2, 1))
        self.assertIn(f"is not from 1 to {os.cpu_count()}", lines[0])
        self.assertEqual(pc_remote.cap_of(self.root), 1)

    def test_a_process_that_began_outside_is_counted(self):
        self.child()
        self.assertEqual(self.main("threads"), (1, [f"cap 1 of {os.cpu_count()} processors; 0 of 1 processes of ours on them"]))
        self.assertIn("1 of 1 processes outside the cap", self.main("check")[1][0])

    def test_the_way_out_of_a_missing_wrapper(self):
        Path(self.wrapper).unlink()
        self.assertEqual(self.main("init")[0], 3)
        self.write_config(self.config)
        self.assertEqual(self.main("threads", "1")[0], 1)
        self.write_config({**self.config, "wsl_python": self.wrapper})
        self.assertEqual([self.main(*args)[0] for args in (["threads"], ["init"])], [0, 0])

    def test_the_named_python_stays(self):
        named = self.tmp / "named-python"
        named.symlink_to(sys.executable)
        self.write_config({**self.config, "wsl_python": str(named)})
        self.assertEqual(self.main("threads", "1")[0], 1)  # the config does not name the wrapper
        self.write_config({**self.config, "wsl_python": self.wrapper})
        for _ in range(2):  # the second time the wrapper itself starts the helper that writes it
            out = subprocess.run([self.wrapper, "-c", "import sys; print(sys.executable)"], capture_output=True, text=True).stdout
            self.assertEqual(out, f"{named}\n")
            self.assertEqual(self.main("threads", "1")[0], 0)

    def test_a_call_outside_the_cap_is_refused(self):
        self.write_config(self.config)
        code, lines = self.main("init")
        self.assertEqual((code, len(lines)), (2, 1))
        self.assertIn(f'over the cap of 1: the PC config (pc.json) needs "wsl_python": "PCROOT/{pc_remote.WRAPPER}"', lines[0])
        self.assertEqual(self.main("check")[0], 2)
        self.assertEqual(self.main("threads")[0], 1)
        far = pc.Local({**self.config, "wsl_root": pc.tests_root(self.config)})  # the tests root has the cap of the run root
        far.run_root = str(self.root)
        with self.assertRaises(pc.PcError) as e:
            far.call("t_have", commits=[], run_root=far.run_root)
        self.assertEqual(e.exception.code, 2)
        self.assertIn("over the cap of 1", str(e.exception))


FAKE_TREE = {
    ".gitignore": ".venv/\n__pycache__/\n", ".analysis-root": "", "uv.lock": "lock 1\n",
    "tools/mode_smoke.py": "import os\ndef use_hotupdate_pack():\n    os.environ.setdefault('GAMELAB_WORK_DIR', 'afk-work-hotupdate')\n",
    "tools/stage_pngs.py": "print('noise')\ndef code_digest():\n    return 'code-1'\n",
    "tools/history.py": "def engine_digest():\n    return 'engine-1'\n",
    "tools/run_cost.py": "import os\ndef default_workers():\n    return int(os.environ.get('GAMELAB_WORKERS', 2))\n",
    "tools/lineup.py": "import os\ndef pack_hash():\n"
                       "    return 'hot' if os.environ.get('GAMELAB_WORK_DIR', '').endswith('hotupdate') else 'the wrong pack'\n"}


class CodeBase(Base):
    """Temporary git repositories, a fake `uv` and fake digest modules."""
    PLACE = pc.Local

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com",
                                           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"})
        env.start()
        self.addCleanup(env.stop)
        self.uv = self.write_uv()
        self.write_config({**self.config, "uv": str(self.uv)})
        self.clone = self.root / "afk-simulator"
        self.mac = self.repository("mac")
        self.sent = sent = []

        class Recording(self.PLACE):
            def call(self, verb, payload=None, *a, **k):
                sent.append(verb)
                return super().call(verb, payload, *a, **k)
        self.transport = Recording
        self.pc = Recording(pc.load_config())

    def write_uv(self, python=f'exec "{sys.executable}" "$@"', then=""):
        """A `uv` whose .venv/bin/python is a script; it insists on `sync --locked` and its own folder on PATH."""
        uv = self.tmp / "tools" / "uv"
        uv.parent.mkdir(exist_ok=True)
        uv.write_text("#!/bin/sh\n[ \"$*\" = 'sync --locked' ] || exit 9\n"
                      f"case \":$PATH:\" in *\":{uv.parent}:\"*) ;; *) exit 8;; esac\nmkdir -p .venv/bin\n"
                      f"cat > .venv/bin/python <<'END'\n#!/bin/sh\n{python}\nEND\nchmod +x .venv/bin/python\n{then}\n",
                      encoding="utf-8")
        uv.chmod(0o755)
        return uv

    def git(self, folder, *args):
        return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, repo, files):
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text, encoding="utf-8")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "c")
        return self.git(repo, "rev-parse", "HEAD")

    def repository(self, name, files=FAKE_TREE):
        repo = self.tmp / name
        repo.mkdir()
        self.git(repo, "init", "-q", "-b", "main")
        self.commit(repo, files)
        return repo

    def refs(self):
        return self.git(self.clone, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()

    def code(self, tree=None):
        self.sent.clear()
        return self.main("code", "--tree", str(tree or self.mac), transport=self.transport)

    def head(self, repo=None):
        return self.git(repo or self.mac, "rev-parse", "HEAD")

    def refused(self, *args, **k):
        with self.assertRaises(pc.PcError) as e:
            pc.make_tree(self.pc, *args, **k)
        self.assertEqual(e.exception.code, 6)
        return str(e.exception)


class CodeTest(CodeBase):
    """Code and run trees."""

    def test_first_use_makes_the_clone(self):
        head = self.head()
        self.assertEqual(self.code(), (0, [f"code: {head[:8]} present"]))
        self.assertEqual(self.sent, ["have", "receive"])
        self.assertEqual(self.refs(), [f"refs/mac/{head[:12]} {head}"])
        self.assertTrue((self.clone / ".analysis-root").exists())  # gamelab.paths looks for it from a run tree
        self.assertEqual(list((self.work / "pc-sync" / "out").iterdir()), [])
        self.assertEqual([p.name for p in (self.root / "staging").iterdir()], [Path(self.pc.helper).name])

    def test_commit_already_there_sends_nothing(self):
        self.code()
        self.assertEqual(self.code(), (0, [f"code: {self.head()[:8]} present"]))
        self.assertEqual(self.sent, ["have"])

    def test_commit_held_only_by_a_branch_there_is_pinned(self):
        subprocess.run(["git", "clone", "-q", str(self.mac), str(self.clone)], check=True, capture_output=True)
        self.assertEqual(self.code()[0], 0)
        self.assertEqual(self.sent, ["have"])
        self.assertIn(f"refs/mac/{self.head()[:12]} {self.head()}", self.refs())

    def test_only_what_is_missing_is_sent(self):
        self.commit(self.mac, {"big.txt": os.urandom(200_000).hex()})
        self.code()
        checkout = self.head(self.clone)
        self.commit(self.mac, {"small.txt": "x"})
        with mock.patch.object(self.transport, "run", autospec=True, side_effect=pc.Local.run) as run:
            self.assertEqual(self.code()[0], 0)
        self.assertEqual(self.sent, ["have", "receive"])
        self.assertLess(max(len(c.args[2]) for c in run.call_args_list), 100_000)
        self.assertEqual(self.head(self.clone), checkout)  # only a new clone gets a checkout

    def test_dirty_tree_exits_6_and_sends_nothing(self):
        for name in ("uv.lock", "untracked.txt"):
            (self.mac / name).write_text("changed", encoding="utf-8")
            code, lines = self.code()
            self.assertEqual((code, len(lines), self.sent), (6, 1, []))
            self.git(self.mac, "checkout", "-q", ".")

    def test_detached_head(self):
        self.commit(self.mac, {"a.txt": "a"})
        self.git(self.mac, "checkout", "-q", "--detach", "HEAD~1")
        self.assertEqual(self.code(), (0, [f"code: {self.head()[:8]} present"]))
        self.assertEqual(self.refs(), [f"refs/mac/{self.head()[:12]} {self.head()}"])

    def test_not_a_repository_exits_2(self):
        self.assertEqual(self.code(self.work)[0], 2)

    def test_failed_fetch_exits_3_and_leaves_the_refs(self):
        self.code()
        before = self.refs()
        self.commit(self.mac, {"a.txt": "a"})
        real = pc.git

        def damaged(tree, *args, **k):
            out = real(tree, *args, **k)
            if args[0] == "bundle":
                data = Path(args[3]).read_bytes()
                Path(args[3]).write_bytes(data[:-30])
            return out
        with mock.patch.object(pc, "git", damaged):
            code, lines = self.code()
        self.assertEqual((code, len(lines)), (3, 1))
        self.assertIn("git fetch ended with", lines[0])
        self.assertEqual(self.refs(), before)
        self.assertEqual(self.code()[0], 0)

    def test_base_comes_too(self):
        self.git(self.mac, "checkout", "-q", "-b", "topic")
        self.commit(self.mac, {"topic.txt": "t"})
        self.git(self.mac, "checkout", "-q", "main")
        base = self.commit(self.mac, {"main.txt": "m"})
        self.git(self.mac, "update-ref", "refs/remotes/origin/main", base)
        self.git(self.mac, "checkout", "-q", "topic")
        head = self.head()
        self.assertEqual(self.code()[0], 0)  # the commit is there, the base is not
        self.assertEqual(pc.send_code(self.pc, self.mac, "origin/main"), head)
        self.assertEqual(set(self.refs()), {f"refs/mac/{c[:12]} {c}" for c in (head, base)})
        with self.assertRaises(pc.PcError) as e:
            pc.send_code(self.pc, self.mac, base)
        self.assertEqual(e.exception.code, 2)

    def test_unrelated_histories_in_one_clone(self):
        other = self.repository("other", {**FAKE_TREE, "other.txt": "o"})
        self.assertEqual(self.code()[0], 0)
        self.assertEqual(self.code(other)[0], 0)
        for repo in (self.mac, other):
            self.git(self.clone, "cat-file", "-e", self.head(repo) + "^{commit}")
            pc.make_tree(self.pc, "of-" + repo.name, self.head(repo))
        self.assertNotEqual(self.git(self.clone, "rev-list", "--max-parents=0", "--all").count("\n"), 0)

    def test_tree_and_its_digests(self):
        self.code()
        reply = pc.make_tree(self.pc, "smoke-1", self.head())
        self.assertTrue(reply["made"])
        tree = self.clone / ".claude" / "worktrees" / "run-smoke-1"
        self.assertEqual(self.head(tree), self.head())
        self.assertEqual(reply["digests"], {"code": "code-1", "engine": "engine-1", "pack": "hot",
                                            "lock": hashlib.sha256(b"lock 1\n").hexdigest()})
        self.assertEqual(self.git(tree, "status", "--porcelain"), "")
        with self.assertRaises(pc.PcError) as e:  # the twin on the Mac: no .venv yet, then the same answer
            pc.mac_digests(self.mac)
        self.assertEqual(e.exception.code, 6)
        subprocess.run([str(self.uv), "sync", "--locked"], cwd=self.mac, check=True,
                       env={**os.environ, "PATH": f"{self.uv.parent}{os.pathsep}{os.environ['PATH']}"})
        self.assertEqual(pc_remote.unequal(pc.mac_digests(self.mac), reply["digests"]), [])

    def test_missing_digest_function_is_not_comparable(self):
        (self.mac / "tools" / "stage_pngs.py").write_text("", encoding="utf-8")
        (self.mac / "tools" / "mode_smoke.py").unlink()
        self.commit(self.mac, {})
        self.code()
        found = pc.make_tree(self.pc, "smoke-1", self.head())["digests"]
        self.assertEqual((found["code"], found["engine"], found["pack"]),
                         ("not comparable", "engine-1", "not comparable"))
        self.assertEqual(pc_remote.unequal(found, dict(found)), ["code", "pack"])
        self.assertEqual(pc_remote.unequal({"engine": "a", "lock": "b"}, {"engine": "a", "lock": "c"}), ["lock"])

    def test_no_uv_exits_6_and_names_the_key(self):
        self.code()
        self.uv.unlink()
        self.assertIn("`uv`", self.refused("smoke-1", self.head()))
        self.assertFalse((self.clone / ".claude" / "worktrees" / "run-smoke-1").exists())

    def test_unusable_tree_exits_6_and_is_removed(self):
        self.code()
        for uv, line in (({"python": "exit 1"}, "cannot be imported"), ({"then": "exit 2"}, "exit 2"),
                         ({"then": "rm .venv/bin/python"}, "made no python")):
            self.write_uv(**uv)
            self.assertIn(line, self.refused("smoke-1", self.head()))
            self.assertFalse((self.clone / ".claude" / "worktrees" / "run-smoke-1").exists())
            self.assertEqual(self.git(self.clone, "worktree", "list").count("\n"), 0)

    def test_tree_already_there(self):
        self.code()
        first = self.head()
        pc.make_tree(self.pc, "smoke-1", first)
        tree = self.clone / ".claude" / "worktrees" / "run-smoke-1"
        (tree / "kept.txt").write_text("k", encoding="utf-8")
        self.assertFalse(pc.make_tree(self.pc, "smoke-1", first)["made"])
        second = self.commit(self.mac, {"a.txt": "a"})
        self.code()
        self.assertIn("another commit", self.refused("smoke-1", second))
        self.write_uv(python="exit 1")
        self.refused("smoke-1", first)
        self.assertTrue((tree / "kept.txt").exists())  # a tree this call did not make stays

    def test_a_folder_that_is_not_a_tree_is_refused(self):
        self.code()
        folder = self.clone / ".claude" / "worktrees" / "run-smoke-1"
        folder.mkdir(parents=True)
        self.refused("smoke-1", self.head())
        with self.assertRaises(pc.PcError):
            self.pc.call("untree", name="smoke-1")
        self.assertTrue(folder.exists())

    def test_commit_not_there(self):
        self.code()
        self.assertIn("does not have the commit", self.refused("smoke-1", "0" * 40))

    def test_untree_leaves_other_worktrees(self):
        self.code()
        others = self.clone / ".claude" / "worktrees"
        self.git(self.clone, "worktree", "add", "-q", "-b", "other-work", str(others / "other-work"))
        self.git(self.clone, "worktree", "add", "-q", "--detach", str(others / "tree-2"))
        pc.make_tree(self.pc, "smoke-1", self.head())
        tree = others / "run-smoke-1"
        (tree / "left.txt").write_text("l", encoding="utf-8")
        self.assertTrue((tree / ".venv").exists())
        self.assertEqual(self.pc.call("untree", name="smoke-1")[0], {"removed": True})
        self.assertEqual(self.pc.call("untree", name="smoke-1")[0], {"removed": False})
        self.assertEqual(sorted(p.name for p in others.iterdir()), ["other-work", "tree-2"])
        self.assertEqual(self.git(self.clone, "worktree", "list").count("\n"), 2)

    def test_names_cannot_leave_the_run_trees(self):
        for name in ("../x1", "X1", "x1", "", "a b c"):
            with self.assertRaises(ValueError):
                pc_remote.tree_path(self.root, name)



# A tree with the real runner of the tests and the real compile lines; the fake `uv` knows no Python 3.11.
TEST_TREE = {**FAKE_TREE, "gamelab/a.py": "", "tools/capture_coverage.py": "",
             "scripts/pytest_parts.py": (ROOT / "scripts" / "pytest_parts.py").read_text(encoding="utf-8"),
             "scripts/pr_gate.py": (ROOT / "scripts" / "pr_gate.py").read_text(encoding="utf-8"),
             "tests/test_a.py": "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"}
FACTS = "import json, os\nfrom pathlib import Path\n"


class TestVerbTest(CodeBase):
    """`pc.py test`, in a second root beside the run root."""

    def setUp(self):
        super().setUp()
        self.mac = self.repository("mac-tests", TEST_TREE)
        self.far = Path(f"{self.root}-tests")
        self.clone = self.far / "afk-simulator"
        self.assertEqual(self.main("init")[0], 0)

    def verb(self, *args, tree=None):
        self.sent.clear()
        return self.main("test", "--tree", str(tree or self.mac), *(args or ["tests/test_a.py"]),
                         transport=self.transport)

    def put(self, name, text, tree=None):
        path = (tree or self.mac) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def far_tree(self, tree=None):
        key = hashlib.sha256(str(tree or self.mac).encode()).hexdigest()[:12]
        return self.clone / ".claude" / "worktrees" / f"test-{key}"

    def seen(self, script, *args):
        """What a test that runs `script`, which sets `out`, finds on the PC."""
        file = self.tmp / "seen.json"
        self.put("tests/test_seen.py", FACTS + f"\n\ndef test_seen():\n    {script}\n"
                                               f"    Path({str(file)!r}).write_text(json.dumps(out))\n")
        code, lines = self.verb("tests/test_seen.py", *args)
        self.assertEqual(code, 0, lines)
        return json.loads(file.read_text(encoding="utf-8"))

    def files(self, folder):
        return {str(p.relative_to(folder)): (p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in folder.rglob("*")}

    def test_verb_all_pass(self):
        self.put("tests/test_new.py", "def test_new():\n    pass\n")
        before = self.files(self.root)
        code, lines = self.verb("tests/test_a.py", "tests/test_new.py")
        self.assertEqual((code, len(lines)), (0, 3), lines)
        self.assertEqual(lines[0], "files that are not committed and go along: tests/test_new.py")
        self.assertRegex(lines[1], r"^compileall 3\.11: SKIPPED, ")  # no 3.11 on the PC: named
        self.assertRegex(lines[2], r"^tests on the PC: 3 passed, 0 skipped, 0 failed of 3 in \d+ s; 2 at a time; "
                                   r"snapshot of 1 changed files; not a gate$")
        self.assertEqual(self.files(self.root), before)  # the run root
        self.assertFalse((self.work / "pc-runs").exists())  # no record
        self.assertEqual(self.sent, ["t_have", "t_receive", "t_run"])
        log = next((self.work / "logs").glob("pc-test-*.log")).read_text(encoding="utf-8")
        self.assertIn("compileall: PASS", log)
        self.assertIn("tests: 3 passed", log)

    def test_verb_environment(self):
        self.assertTrue(os.environ["GAMELAB_WORK_DIR"])
        out = self.seen("out = [os.getcwd(), os.environ['TMPDIR'], [k for k in os.environ if k.startswith('GAMELAB_')]]")
        self.assertEqual(out[0], str(self.far_tree()))
        self.assertTrue(out[1].startswith(f"{self.far}/tmp/"))
        self.assertEqual(out[2], [])

    def test_snapshot_content(self):
        self.commit(self.mac, {"tracked.txt": "old", "gone.txt": "x", "staged.txt": "old", "twice.txt": "old"})
        self.put(".gitignore", TEST_TREE[".gitignore"] + "ignored.txt\n")
        for name in ("tracked", "docs/new", "docs/ignored", "staged", "twice"):
            self.put(f"{name}.txt", "one")
        (self.mac / "gone.txt").unlink()
        self.git(self.mac, "add", "staged.txt", "twice.txt")
        self.put("twice.txt", "two")  # as long as before, and in the same moment
        out = self.seen("out = {p.name: p.read_text() for p in Path().rglob('*.txt') if '.venv' not in p.parts}")
        self.assertEqual(out, {"tracked.txt": "one", "new.txt": "one", "staged.txt": "one", "twice.txt": "two"})
        (self.mac / "docs" / "new.txt").unlink()  # what an earlier snapshot held is gone, .venv is not
        self.assertNotIn("new.txt", self.seen("out = {p.name: 1 for p in Path().rglob('*.txt') if '.venv' not in p.parts}"))

    def test_snapshot_sent_once(self):
        self.put("docs/new.txt", "x")
        self.assertEqual(self.verb()[0], 0)
        self.assertEqual(self.sent, ["t_have", "t_receive", "t_run"])
        self.assertEqual(self.verb()[0], 0)
        self.assertEqual(self.sent, ["t_have", "t_run"])
        self.put("docs/new.txt", "y")
        self.assertEqual(self.verb()[0], 0)
        key = self.far_tree().name[5:]
        self.assertEqual([r.split()[0] for r in self.refs()], [f"refs/tests/{key}"])  # no pin of an old snapshot

    def test_snapshot_of_a_clean_tree_is_head(self):
        head = self.commit(self.mac, {"b.txt": "b"})  # the PC has none of it yet
        with pc.snapshot(self.mac) as (_, *found):
            self.assertEqual(found, [head, [], []])
        code, lines = self.verb()
        self.assertEqual(code, 0)
        self.assertIn("snapshot of 0 changed files", lines[-1])
        self.assertEqual(self.head(self.far_tree()), head)

    def test_snapshot_leaves_the_worktree_alone(self):
        tree = self.tmp / "linked"
        self.git(self.mac, "worktree", "add", "-q", "-b", "topic", str(tree))
        self.put("docs/staged.txt", "one", tree)
        self.git(tree, "add", "docs/staged.txt")
        self.put("docs/staged.txt", "two", tree)
        self.put("docs/new.txt", "x", tree)
        index = Path(self.git(tree, "rev-parse", "--absolute-git-dir")) / "index"

        def state():
            git = {name: data for name, (_, data) in self.files(self.mac / ".git").items()}  # refs and objects too
            return self.files(tree), index.read_bytes(), git
        before = state()
        self.assertEqual(self.verb(tree=tree)[0], 0)
        self.assertEqual(state(), before)
        with mock.patch.object(pc, "TEST_BUNDLE", 10):  # and when nothing is sent
            self.put("docs/new.txt", "y", tree)
            before = state()
            self.assertEqual(self.verb(tree=tree)[0], 4)
        self.assertEqual(state(), before)

    def test_snapshot_with_a_key_file(self):
        self.put("some.password", "made up")
        code, lines = self.verb()
        self.assertEqual((code, len(lines), self.sent), (4, 1, []))
        self.assertIn("(R12)", lines[0])

    def test_snapshot_too_large(self):
        self.put("docs/small.txt", "x")
        self.put("docs/large.txt", " zz ".join(os.urandom(200_000).hex(" ", 9).split()))
        with mock.patch.object(pc, "TEST_BUNDLE", 100_000):
            code, lines = self.verb()
        self.assertEqual((code, len(lines), self.sent), (4, 2, ["t_have"]))
        self.assertRegex(lines[1], r"over the limit of 0\.1 MB; nothing was sent; the largest files: docs/large\.txt \(0\.5 MB\)")

    def test_verb_arguments(self):
        outside = self.tmp / "test_x.py"
        outside.write_text("", encoding="utf-8")
        (self.mac / "tests" / "test_link.py").symlink_to(outside)
        for args in (["-m", "slow"], ["-x"], ["-k", ""]):
            code, lines = self.verb(*args)
            self.assertEqual((code, len(lines)), (2, 1), args)
            self.assertIn("scripts/gate.py", lines[0])
        for what in (str(self.mac / "tests/test_a.py"), "../test_x.py", "tests/../../test_x.py", "tests/test_link.py",
                     "tests/test_none.py", "", "::test_a", "@tests/test_a.py"):
            code, lines = self.verb("tests/test_a.py", what)
            self.assertEqual((code, len(lines)), (2, 1), what)
        for args in (["--junitxml=a"], ["--basetemp", "a"], ["-p", "a"], ["-c", "a"], ["-o", "a=b"], ["--rootdir=a"],
                     ["--jobs", "0"], ["--jobs", "x"], ["--max", "0"]):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                self.verb("tests/test_a.py", *args)
            self.assertEqual(e.exception.code, 2, args)
        self.assertEqual((self.sent, self.far.exists()), ([], False))

    def test_verb_chooses(self):
        for args, count in ((["tests/test_a.py::test_a"], 1), (["-k", "test_b"], 1), (["tests", "-k", "a or b"], 2),
                            (["tests/test_a.py", "-m", "not slow"], 2)):
            code, lines = self.verb(*args)
            self.assertEqual(code, 0, lines)
            self.assertIn(f" {count} passed, 0 skipped, 0 failed of {count} in", lines[-1])

    def test_verb_x_stops_a_part(self):
        self.put("tests/test_a.py", "def test_a():\n    assert 0\n\n\ndef test_b():\n    pass\n")
        code, lines = self.verb("tests/test_a.py", "-x")
        self.assertEqual(code, 1)
        self.assertTrue(any("1 did not report" in line for line in lines), lines)

    def test_verb_tests_root(self):
        for bad in (str(self.root), f"{self.root}/", f"{self.root}/x", str(self.root.parent), "x/y",
                    f"{self.root}-a/../{self.root.name}"):
            self.write_config({**self.config, "tests_root": bad})
            code, lines = self.main("test", "tests/test_a.py", transport=self.transport)
            self.assertEqual((code, len(lines)), (2, 1), bad)
            self.assertIn("`tests_root`", lines[0])
        link = self.tmp / "link"  # only the PC can see this one
        link.symlink_to(self.root)
        self.write_config({**self.config, "uv": str(self.uv), "tests_root": str(link)})
        self.assertEqual(self.verb()[0], 2)
        self.assertFalse((self.root / "afk-simulator").exists())
        other = self.tmp / "other"
        self.write_config({**self.config, "uv": str(self.uv), "tests_root": str(other)})
        for name in pc_remote.WORK_FOLDERS:
            (other / name).mkdir(parents=True)
            code, lines = self.verb()
            self.assertEqual(code, 2)
            self.assertIn(f"PCTESTS/{name} lies beside", lines[0])  # the folder, and the way out
            self.assertIn("move it away on the PC, or name another `tests_root`", lines[0])
            self.assertEqual([p.name for p in other.iterdir()], [name])
            (other / name).rmdir()
        self.assertEqual(self.verb()[0], 0)
        (other / "afk-work").mkdir()  # as a test may do
        self.assertEqual(self.verb()[0], 2)
        self.assertFalse(self.far.exists())

    def test_verb_beside_the_run_root(self):
        me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid())}
        for name, record in (("alive", me), ("waiting", None)):
            (self.root / "runs" / name).mkdir()
            (self.root / "runs" / name / "ticket.json").write_text("{}", encoding="utf-8")
            if record:
                (self.root / "runs" / name / "attempt-1.json").write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(pc_remote.run_counts(self.root), {"live": 1, "queued": 1, "to_fetch": 0})
        with pc_remote.locked(self.root), mock.patch.object(pc_remote, "LOCK_WAIT", 0):
            before = self.files(self.root)
            self.assertEqual(self.verb()[0], 0)
            self.assertEqual(self.files(self.root), before)

    def test_verb_two_worktrees_at_once(self):
        other = self.tmp / "other"
        self.git(self.mac, "worktree", "add", "-q", "--detach", str(other))
        for me, you, tree in (("one", "two", self.mac), ("two", "one", other)):  # each waits for the other
            self.put("tests/test_meet.py", "import time\n" + FACTS + f"\n\ndef test_meet():\n    here = Path({str(self.tmp)!r})\n"
                     f"    (here / {me!r}).write_text(os.getcwd())\n    end = time.time() + 60\n"
                     f"    while not (here / {you!r}).exists():\n        assert time.time() < end\n        time.sleep(0.1)\n", tree)
        done = {}
        threads = [threading.Thread(target=lambda t=t: done.update({t: self.verb("tests/test_meet.py", tree=t)}))
                   for t in (self.mac, other)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual([code for code, _ in done.values()], [0, 0], done)
        self.assertEqual({(self.tmp / n).read_text() for n in ("one", "two")},
                         {str(self.far_tree()), str(self.far_tree(other))})

    def test_verb_same_worktree_twice(self):
        self.assertEqual(self.verb()[0], 0)
        lock = self.far / "trees" / f"{self.far_tree().name[5:]}.lock"
        with pc_remote.held([lock], 1, 0, "busy"):
            code, lines = self.verb("tests/test_a.py", "--wait", "1")
            self.assertEqual((code, len(lines)), (5, 1))
            self.assertIn("another test call of this worktree", lines[0])
        holder = pc_remote.held([lock], 1, 0, "busy")
        holder.__enter__()
        timer = threading.Timer(1, holder.__exit__, (None, None, None))
        timer.start()
        self.addCleanup(timer.join)
        self.assertEqual(self.verb("tests/test_a.py", "--wait", "60")[0], 0)  # it waits, then runs

    def test_slots_used_up(self):
        self.assertEqual(self.verb()[0], 0)
        n = pc_remote.test_slots(self.root)
        slots = [self.far / "slots" / f"{i:02}" for i in range(n)]
        with pc_remote.held(slots, n - 1, 0, "busy"):
            self.assertEqual(self.pc.call("info", tests=str(self.far))[0]["tests"], n - 1)
            code, lines = self.verb("tests/test_a.py", "--wait", "1", "--jobs", "2")  # 2 are not free
            self.assertEqual((code, len(lines)), (5, 1))
            self.assertIn("no room", lines[0])
            self.assertEqual(self.verb("tests/test_a.py", "--wait", "1", "--jobs", "1")[0], 0)
        self.assertEqual(self.pc.call("info", tests=str(self.far))[0]["tests"], 0)
        self.assertEqual(self.pc.call("info")[0]["tests"], 0)

    def test_the_tests_take_what_the_cap_allows_and_everything_without_one(self):
        root = self.tmp / "capped"
        (root / pc_remote.CAP).parent.mkdir(parents=True)
        with mock.patch.object(pc_remote.os, "cpu_count", lambda: 32):
            for text, slots, half in ((None, 32, 16), ("16", 16, 8), ("1", 1, 1), ("0", 32, 16), ("64", 32, 16)):
                with self.subTest(text):
                    if text is not None:
                        (root / pc_remote.CAP).write_text(text + "\n", encoding="ascii")
                    self.assertEqual(pc_remote.test_slots(root), slots)
                    self.assertEqual(pc_remote.test_jobs(None, slots), half)  # a call that names no number
                    self.assertEqual(pc_remote.test_jobs(99, slots), slots)  # never more than there are
                    self.assertEqual(pc_remote.test_jobs(1, slots), 1)

    def test_slots_are_taken_off_the_load(self):
        pc.quiet({"load": 20.0, "tests": 12}, {}, False)
        with self.assertRaises(pc.PcError) as e:
            pc.quiet({"load": 20.5, "tests": 12}, {}, False)
        self.assertEqual(e.exception.code, 5)
        self.assertIn("load 8.5 (R7;", str(e.exception))

    def test_verb_lockfile_and_packages(self):
        self.write_uv(then="cp uv.lock .venv/lock")
        self.assertEqual(self.verb()[0], 0)
        self.put("uv.lock", "lock 2\n")
        self.assertEqual(self.verb()[0], 0)
        self.assertEqual((self.far_tree() / ".venv" / "lock").read_text(encoding="utf-8"), "lock 2\n")
        self.write_uv(then="exit 2")
        code, lines = self.verb()
        self.assertEqual((code, len(lines)), (6, 1))
        self.assertIn("uv sync --locked ended with exit 2", lines[0])

    def test_verb_tree_that_a_cut_call_left_broken(self):
        self.assertEqual(self.verb()[0], 0)
        git_dir = Path(self.git(self.far_tree(), "rev-parse", "--absolute-git-dir"))
        (git_dir / "index.lock").touch()
        self.put("docs/new.txt", "x")
        self.assertEqual(self.verb()[0], 0)
        real = self.git(self.mac, "rev-parse", "HEAD^{tree}")
        with self.assertRaises(pc.PcError) as e:  # not a commit that is there
            self.pc.__class__({**self.pc.config, "wsl_root": str(self.far)}).call(
                "t_run", key="0" * 12, commit=real, run_root=str(self.root), uv=str(self.uv), jobs=1, max=9, wait=1,
                select=[], options=[])
        self.assertEqual(e.exception.code, 6)

    def test_verb_removes_unused_trees(self):
        other = self.tmp / "other"
        self.git(self.mac, "worktree", "add", "-q", "--detach", str(other))
        self.assertEqual(self.verb(tree=other)[0], 0)
        lock = self.far / "trees" / f"{self.far_tree(other).name[5:]}.lock"
        os.utime(lock, (time.time() - 6 * 86400,) * 2)
        self.assertEqual(self.verb()[0], 0)
        self.assertTrue(self.far_tree(other).exists())
        os.utime(lock, (time.time() - 8 * 86400,) * 2)
        foreign = self.far_tree().with_name("other-work")  # not one of ours
        foreign.mkdir()
        with pc_remote.held([lock], 1, 0, "busy"):  # in use, whatever its time says
            self.assertNotIn("removed", "\n".join(self.verb()[1]))
            self.assertTrue(self.far_tree(other).exists())
        code, lines = self.verb()
        self.assertEqual(code, 0)
        self.assertRegex(lines[0], rf"^test trees on the PC not used for 7 days, removed: {self.far_tree(other).name} "
                                   r"\(\d+ MB\)$")
        self.assertTrue(foreign.exists())
        foreign.rmdir()
        self.assertEqual([p.name for p in self.far_tree().parent.iterdir()], [self.far_tree().name])
        self.assertEqual(self.verb(tree=other)[0], 0)  # and it can come back

    def hanging(self, own=False, stubborn=False):
        """A test that starts a child, in a session of its `own` or not, and hangs; returns the function that reads both pids."""
        file = self.tmp / "pids"
        self.put("tests/test_hang.py", "import os, signal, subprocess, sys, time\nfrom pathlib import Path\n\n\ndef test_hang():\n"
                 f"    if {stubborn}:\n        signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                 f"    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'], start_new_session={own})\n"
                 "    below = {**os.environ, 'TMPDIR': os.environ['TMPDIR'] + '/x/runs/smoke-1/tmp'}  # as a run's\n"
                 f"    r = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(300)'], env=below,\n"
                 f"                         start_new_session={own})\n"
                 f"    Path({str(file)!r}).write_text(f'{{os.getpid()}} {{p.pid}} {{r.pid}}')\n    time.sleep(300)\n")

        def pids(there=True):
            end = time.monotonic() + 60
            while there and not (file.exists() and " " in file.read_text()):
                self.assertLess(time.monotonic(), end)
                time.sleep(0.05)
            return [int(p) for p in file.read_text().split()]
        return pids

    def gone(self, pids, seconds=30):
        end = time.monotonic() + seconds
        while any(pc_remote.pid_start(p) for p in pids):
            self.assertLess(time.monotonic(), end, "still there")
            time.sleep(0.1)

    def test_verb_time_limit(self):
        pids = self.hanging()
        code, lines = self.verb("tests/test_hang.py", "--max", "6")
        self.assertEqual(code, 1)
        self.assertRegex(lines[-1], "^tests on the PC: ended at the time limit of 6 s, no count; .*; not a gate$")
        self.gone(pids(), 0)
        self.assertEqual(self.verb("tests/test_a.py", "--wait", "1")[0], 0)  # the locks are free

    def cut(self, how, **k):
        """Begin a call that hangs, end its connection with `how`, and expect the next call to work."""
        pids = self.hanging(**k)
        helpers = []

        class Held(self.transport):
            def run(self, argv, stdin, timeout):
                if b'"t_run"' not in stdin[:20]:
                    return super().run(argv, stdin, timeout)
                p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                p.stdin.write(stdin)
                p.stdin.close()
                helpers.append(p)
                raise pc.PcError("the connection was cut")
        code, lines = self.main("test", "--tree", str(self.mac), "tests/test_hang.py", transport=Held)
        self.assertEqual(code, 3, lines)
        helper, left = helpers[0], pids()
        how(helper)
        helper.wait(60)
        helper.stdout.close()
        return left

    def test_verb_cut_connection_ends_the_tests(self):
        left = self.cut(lambda p: p.stdout.close())
        self.gone(left)
        self.assertEqual(self.verb("tests/test_a.py", "--wait", "5")[0], 0)

    def test_verb_hangup_ends_the_tests(self):
        self.gone(self.cut(lambda p: p.send_signal(signal.SIGHUP)))
        self.assertEqual(self.verb("tests/test_a.py", "--wait", "5")[0], 0)

    def test_verb_after_a_killed_helper(self):
        left = self.cut(lambda p: p.kill())
        self.assertTrue(all(pc_remote.pid_start(p) for p in left))  # nobody could end them
        self.assertEqual(self.verb("tests/test_a.py", "--wait", "5")[0], 0)
        self.gone(left, 0)

    def test_verb_a_process_in_a_session_of_its_own_ends(self):
        run = {**os.environ, "TMPDIR": str(self.root / "runs" / "alive" / "tmp")}  # of a live run, and near misses
        ours = pc_remote.test_tmp(self.far, self.far_tree().name[5:])
        others = [run, {**run, "TMPDIR": f"{ours}2"}, {**run, "TMPDIR": str(ours.parent)}, {**run, "TMPDIR_2": str(ours)}]
        live = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], env=e, start_new_session=True)
                for e in others]
        for p in live:
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
        pids = self.hanging(own=True)
        self.assertEqual(self.verb("tests/test_hang.py", "--max", "6")[0], 1)
        self.gone(pids(), 0)
        (self.tmp / "pids").unlink()
        self.gone(self.cut(lambda p: p.stdout.close(), own=True), 5)
        (self.tmp / "pids").unlink()
        left = self.cut(lambda p: p.kill(), own=True)
        self.assertTrue(all(map(pc_remote.pid_start, left[1:])))
        self.assertEqual(self.verb()[0], 0)  # the next call of the tree
        self.gone(left, 0)
        self.assertEqual([p.poll() for p in live], [None] * 4)

    def test_verb_second_signal_during_the_clean_up(self):
        def twice(p):  # the test does not end on SIGINT, so the clean-up takes a while
            p.send_signal(signal.SIGHUP)
            time.sleep(1)
            p.send_signal(signal.SIGTERM)

        def cut_off(p):
            p.stdout.close()
            time.sleep(4)
            p.send_signal(signal.SIGTERM)
        for how in (twice, cut_off):
            self.gone(self.cut(how, own=True, stubborn=True), 0)
            (self.tmp / "pids").unlink()

    def test_verb_ends_what_a_killed_call_of_another_tree_left(self):
        other = self.tmp / "other"
        self.git(self.mac, "worktree", "add", "-q", "--detach", str(other))
        left = self.cut(lambda p: p.kill(), own=True)
        record = self.far / "trees" / f"{self.far_tree().name[5:]}.json"
        true = record.read_text(encoding="utf-8")
        time.sleep(1.1)  # macOS tells the start of a process in whole seconds
        me = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], start_new_session=True)
        self.addCleanup(me.wait)
        self.addCleanup(me.kill)
        lock = record.with_suffix(".lock")
        with pc_remote.held([lock], 1, 0, "busy"):  # a call that is at work
            self.assertEqual(self.verb(tree=other)[0], 0)
            self.assertTrue(all(pc_remote.pid_start(p) for p in left))
        self.assertEqual(self.verb(tree=other)[0], 0)
        self.gone(left, 0)
        self.assertFalse(record.exists())
        record.write_text(json.dumps({**json.loads(true), "pid": me.pid}), encoding="utf-8")  # the number is used again
        self.assertEqual(self.verb(tree=other)[0], 0)
        self.assertIsNone(me.poll())
        self.assertFalse(record.exists())

    def test_verb_only_in_a_marked_root(self):
        """Another project's folder with a clone of its own, one of whose worktrees is away: nothing in it changes."""
        other, away = self.tmp / "project", self.tmp / "away"
        clone = other / "afk-simulator"
        self.commit_in(clone)
        self.git(clone, "worktree", "add", "-q", "--detach", str(away))
        away.rename(self.tmp / "unplugged")
        self.write_config({**self.config, "uv": str(self.uv), "tests_root": str(other)})
        for helper in (False, True):  # and when the helper is there already
            if helper:
                (other / "staging").mkdir()
                (other / "staging" / Path(self.pc.helper).name).write_bytes(pc.HELPER.read_bytes())
            before = self.files(other)
            code, lines = self.verb()
            self.assertEqual((code, len(lines)), (2, 1), lines)
            self.assertIn("name a new or empty folder as `tests_root`", lines[0])
            self.assertEqual(self.files(other), before)
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "a.txt").write_text("a", encoding="utf-8")
        self.write_config({**self.config, "uv": str(self.uv), "tests_root": str(plain)})
        self.assertEqual(self.verb()[0], 2)
        self.assertEqual([p.name for p in plain.iterdir()], ["a.txt"])
        (plain / "a.txt").unlink()
        self.assertEqual(self.verb()[0], 0)  # an empty one is taken
        self.assertTrue((plain / pc_remote.TESTS_MARK).is_file())
        (plain / pc_remote.TESTS_MARK).unlink()
        self.assertEqual(self.verb()[0], 2)

    def commit_in(self, folder):
        folder.mkdir(parents=True)
        self.git(folder, "init", "-q", "-b", "main")
        self.commit(folder, {"f": "x"})

    def test_verb_a_link_out_of_the_tests_root(self):
        self.commit_in(self.root / "afk-simulator")
        self.assertEqual(self.verb()[0], 0)
        shutil.move(self.clone, self.tmp / "kept")
        self.clone.symlink_to(self.root / "afk-simulator")
        before = self.files(self.root)
        code, lines = self.verb()
        self.assertEqual((code, self.sent), (2, ["t_have"]))
        self.assertIn("leads out of its place", lines[-1])
        self.clone.unlink()
        self.clone.mkdir()
        (self.clone / ".git").write_text(f"gitdir: {self.root / 'afk-simulator' / '.git'}\n", encoding="utf-8")
        self.assertEqual(self.verb()[0], 2)
        shutil.rmtree(self.clone)
        shutil.move(self.tmp / "kept", self.clone)
        self.assertEqual(self.verb()[0], 0)
        for place in (self.far / "trees", self.far_tree()):
            shutil.move(place, self.tmp / "kept")
            place.symlink_to(self.root / "afk-simulator")
            self.assertEqual(self.verb()[0], 2, place)
            place.unlink()
            shutil.move(self.tmp / "kept", place)
        self.assertEqual(self.files(self.root), before)
        self.assertEqual(self.verb()[0], 0)

    def test_verb_a_lock_file_of_another_name(self):
        self.assertEqual(self.verb()[0], 0)
        for name in ("notes.lock", "0123456789abc.lock", "notes.json"):
            (self.far / "trees" / name).touch()
        self.assertEqual(self.verb()[0], 0)

    def test_snapshot_refuses_what_nobody_named(self):
        for name in ("login-token.txt", "reply.json", "dump.cs", "notes-private.md", "other/a.py"):
            self.put(name, "made up")
            for staged in (False, True):
                if staged:
                    self.git(self.mac, "add", name)
                code, lines = self.verb()
                self.assertEqual((code, len(lines), self.sent), (4, 1, []), name)
                self.assertIn(f"gamelab/, tools/, tests/, scripts/, docs/: {name}; nothing was sent", lines[0])
            self.git(self.mac, "rm", "-q", "-f", name)
        self.put("tests/test_new.py", "")
        self.assertEqual(self.verb()[1][0], "files that are not committed and go along: tests/test_new.py")

    def test_snapshot_refuses_a_capture_and_game_data(self):
        capture = frames.stream(frames.frame(frames.sdk_login()))
        file = self.mac / "tests" / "sample.txt"
        file.write_bytes(capture)
        code, lines = self.verb()
        self.assertEqual((code, len(lines), self.sent), (4, 1, []))
        self.assertIn("look like a capture, which may hold a login token: tests/sample.txt; nothing was sent", lines[0])
        file.unlink()
        (self.mac / "tests" / "test_a.py").write_bytes(capture)  # a file that is committed, changed
        self.assertEqual((self.verb()[0], self.sent), (4, []))
        self.git(self.mac, "checkout", "-q", ".")
        file.write_bytes(b"\x7fELF" + b"made up")
        code, lines = self.verb()
        self.assertEqual((code, len(lines), self.sent), (4, 1, []))
        self.assertIn("the data check refuses the tree: tests/sample.txt: ELF executable; nothing was sent", lines[0])

    def test_snapshot_refuses_a_known_token(self):
        """In a changed file, tracked or new, raw or in another form. The value is printed nowhere."""
        capture = self.work / "captures" / "streams" / "one"
        capture.mkdir(parents=True)
        (capture / "1_up.bin").write_bytes(frames.stream(frames.frame(frames.sdk_login(), frames.REQUEST)))
        token = frames.TOKEN.decode("latin-1")
        for name in ("tests/test_a.py", "docs/new.md"):
            for text in (f"x = {token!r}\n", f"see {base64.b64encode(b'id:' + frames.TOKEN).decode()}\n"):
                self.put(name, text)
                code, lines = self.verb()
                self.assertEqual((code, len(lines), self.sent), (4, 1, []), lines)
                self.assertIn(f"1 files hold a login token of a capture: {name}; nothing was sent", lines[0])
                self.assertNotIn(token, lines[0] + self.logs())
            self.git(self.mac, "checkout", "-q", ".")
        self.put("docs/new.md", "x = 'another value'\n")
        self.assertEqual(self.verb()[0], 0)

    def test_snapshot_refuses_a_known_token_in_a_commit(self):
        """Of a commit that the PC has not, also when a later one removed it, with and without a change on top."""
        capture = self.work / "captures" / "streams" / "one"
        capture.mkdir(parents=True)
        (capture / "1_up.bin").write_bytes(frames.stream(frames.frame(frames.sdk_login(), frames.REQUEST)))
        token = frames.TOKEN.decode("latin-1")
        self.assertEqual(self.verb()[0], 0)

        def refused():
            code, lines = self.verb()
            self.assertEqual((code, self.sent), (4, ["t_have"]), lines)
            self.assertIn("1 files of commits that the PC has not hold a login token of a capture: docs/a.md; nothing was "
                          "sent", lines[-1])
            self.assertNotIn(token, lines[-1] + self.logs())
        self.commit(self.mac, {"docs/a.md": f"x = {token!r}\n"})
        refused()
        self.git(self.mac, "rm", "-q", "docs/a.md")
        self.commit(self.mac, {"docs/b.md": "b"})
        refused()
        self.put("docs/new.md", "x")
        refused()

    def test_snapshot_refuses_a_key_file_in_an_earlier_commit(self):
        self.assertEqual(self.verb()[0], 0)
        self.commit(self.mac, {"docs/some.password": "made up"})
        self.git(self.mac, "rm", "-q", "docs/some.password")
        self.commit(self.mac, {"docs/a.md": "b"})
        code, lines = self.verb()
        self.assertEqual((code, len(lines), self.sent), (4, 1, ["t_have"]))
        self.assertIn("an earlier commit that the PC has not holds 1 files", lines[0])

    def test_snapshot_sends_only_what_changed(self):
        self.commit(self.mac, {"docs/big.md": " zz ".join(os.urandom(100_000).hex(" ", 9).split())})
        self.assertEqual(self.verb()[0], 0)
        for text in ("one", "two"):
            self.put("docs/new.txt", text)
            with mock.patch.object(self.transport, "run", autospec=True, side_effect=pc.Local.run) as run:
                self.assertEqual(self.verb()[0], 0)
            sent = [c.args[2] for c in run.call_args_list if b'"t_receive"' in c.args[2][:30]]
            self.assertEqual(len(sent), 1)
            self.assertLess(len(sent[0]), 20_000)

    def test_verb_failures(self):
        self.put("tests/test_bad.py", "import pytest\n\n\n@pytest.mark.parametrize('n', range(25))\n"
                                      "def test_bad(n):\n    assert n < 0\n")
        code, lines = self.verb("tests/test_bad.py", "tests/test_a.py")
        self.assertEqual(code, 1)
        named = [line for line in lines if line.startswith("failed: tests/test_bad.py::test_bad[")]
        self.assertEqual(len(named), 20)
        self.assertRegex(lines[22], r"^failed: 5 more; log: logs/pc-test-\w+\.log in the work folder$")
        self.assertRegex(lines[-1], "^tests on the PC: 2 passed, 0 skipped, 25 failed of 27 in ")

    def test_verb_test_without_a_status(self):
        self.put("tests/test_bad.py", "import os\n\n\ndef test_a():\n    pass\n\n\ndef test_b():\n    os._exit(0)\n")
        code, lines = self.verb("tests/test_bad.py")
        self.assertEqual(code, 1)
        self.assertTrue(any("1 did not report: tests/test_bad.py::test_b" in line for line in lines), lines)

    def test_verb_compile_failure(self):
        self.put("tools/bad.py", "def (\n")
        code, lines = self.verb()
        self.assertEqual(code, 1)
        self.assertRegex(lines[1], "^compileall: FAIL")
        self.assertIn("2 passed, 0 skipped, 0 failed", lines[-1])
        self.put("tools/bad.py", "")
        self.put("scripts/pr_gate.py", "import no_such_module\n")
        code, lines = self.verb()
        self.assertEqual(code, 1)
        self.assertRegex(lines[1], "^compileall: FAIL, the functions")

    def test_verb_skips(self):
        self.put("tests/test_skip.py", "import os, unittest\n\n\nclass T(unittest.TestCase):\n    def test_s(self):\n"
                                       "        self.skipTest('needs ' + os.getcwd())\n")
        code, lines = self.verb("tests/test_skip.py", "tests/test_a.py")
        self.assertEqual(code, 0)
        self.assertRegex(lines[-2], r"^skipped 1: they need this machine's files or macOS; scripts/gate\.py runs them "
                                    r"\(logs/pc-test-\w+-skipped\.txt in the work folder\)$")
        file = self.work / "logs" / re.search(r"logs/(\S+)", lines[-2])[1]
        text = file.read_text(encoding="utf-8")
        self.assertRegex(text, r"^tests/test_skip\.py::T::test_s: needs PCTESTS/afk-simulator/\S+\n$")
        ids = pc.skipped_ids(self.mac)  # what scripts/pr_gate.py --changed runs on this machine
        self.assertEqual((ids.parent, ids.read_text(encoding="utf-8")), (file.parent, "tests/test_skip.py::T::test_s\n"))
        code, lines = self.verb("tests/test_a.py")
        self.assertEqual((code, ids.exists()), (0, False))  # a later call that skipped nothing leaves no older ids
        code, lines = self.verb("tests/test_skip.py")
        self.assertEqual(code, 1)
        self.assertRegex(lines[-1], "^tests on the PC: nothing ran: 0 passed, 1 skipped, 0 failed of 1 in .*; not a gate$")
        code, lines = self.verb("-k", "no_such_test")
        self.assertEqual(code, 1)
        self.assertRegex(lines[-1], "^tests on the PC: nothing ran: no tests; .*; not a gate$")

    def test_verb_output_is_scrubbed(self):
        self.put("tests/test_bad.py", "import os\nimport pytest\n\n\n@pytest.mark.parametrize('x', [os.getcwd()])\n"
                                      f"def test_bad(x):\n    assert 0, x + {str(self.root)!r}\n")
        code, lines = self.verb("tests/test_bad.py")
        self.assertEqual(code, 1)
        text = "\n".join(lines) + self.logs()
        self.assertIn("PCTESTS/afk-simulator", "\n".join(lines))
        self.assertIn("PCROOT", self.logs())
        self.assertNotIn(str(self.root), text)
        self.write_uv(then="pwd; exit 2")
        code, lines = self.verb()
        self.assertEqual(code, 6)
        self.assertNotIn(str(self.root), "\n".join(lines) + self.logs())

    def test_verb_no_answer(self):
        self.fake_ssh("sys.exit(255)")
        code, lines = self.main("test", "--tree", str(self.mac), "tests/test_a.py", transport=pc.Ssh)
        self.assertEqual((code, len(lines)), (3, 1), lines)


class HotfixInputsTest(Base):
    def test_a_hotfix_folder_is_an_input_once_it_is_there(self):
        for rel in ("afk-work-hotupdate/igame/a", "afk-work/packs/1/igame/a", "afk-work/packs/1/other/a"):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / rel).write_text("a", encoding="utf-8")

        def files(patterns):
            return pc_remote.manifest(self.tmp, patterns)[0]
        for scope in pc.SCOPES.values():
            self.assertEqual(files(scope), files([p for p in scope if not p.endswith("/hotfix")]))
        there = {"afk-work-hotupdate/hotfix/x.bin", "afk-work/packs/1/hotfix/deep/y.bin"}
        for rel in there:
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / rel).write_text("b", encoding="utf-8")
        for scope in pc.SCOPES.values():
            self.assertEqual(set(files(scope)) - set(files([p for p in scope if not p.endswith("/hotfix")])), there)


class PathWordTest(Base):
    """`check --link` says how Tailscale reaches the PC, from a fake `tailscale` program."""

    PEER = {"HostName": "PC-Example", "DNSName": "pc-label.net.example.", "TailscaleIPs": ["192.0.2.7", "2001:db8::7"],
            "CurAddr": "", "Relay": "r"}
    OTHER = {"HostName": "other", "DNSName": "other.net.example.", "TailscaleIPs": None, "CurAddr": "x", "Relay": ""}

    def word(self, host, *peers, body=None):
        status = json.dumps({"Peer": {str(i): p for i, p in enumerate(peers)}})
        self.fake("tailscale", body or f"assert sys.argv[1:] == ['status', '--json']\nprint({status!r})")
        return pc.path_word(host)

    def test_found_by_name_label_or_address(self):
        for host in ("pc-example", "PC-Label", "192.0.2.7"):
            self.assertEqual(self.word(host, self.PEER, self.OTHER), "relayed")
            self.assertEqual(self.word(host, {**self.PEER, "CurAddr": "198.51.100.1:1"}, self.OTHER), "direct")

    def test_unknown(self):
        self.assertEqual(pc.path_word("pc-example"), "unknown")  # no program
        self.assertEqual(self.word("an-alias", self.PEER, self.OTHER), "unknown")
        self.assertEqual(self.word("pc-example", self.PEER, self.PEER), "unknown")
        for body in ("print('not json')", "print('[]')", "print('{\"Peer\": null}')", "sys.exit(1)",
                     "print('{\"Peer\": {\"a\": {}}}')"):
            self.assertEqual(self.word("pc-example", body=body), "unknown", body)

    def test_check_link_with_and_without_a_user(self):
        for ssh in ("someone@pc-example", "pc-example"):
            self.write_config({**self.config, "ssh": ssh})
            self.word("", self.PEER, self.OTHER)
            with mock.patch.object(pc, "LINK_BYTES", 1000):
                code, lines = self.main("check", "--link")
            self.assertEqual(code, 0)
            self.assertTrue(lines[1].endswith(", path relayed"), lines)
            saved = (self.work / "pc-runs" / "link.json").read_text(encoding="utf-8")
            self.assertEqual(json.loads(saved)["path"], "relayed")
            for word in ("example", "label", "192.0.2.7"):
                self.assertNotIn(word, (saved + lines[1]).lower())


class InputsTest(Base):
    """`pc.py inputs` through the real helper, on made-up work folders."""

    def setUp(self):
        super().setUp()
        self.calls_seen = seen = []

        class Recording(pc.Local):
            def call(self, verb, payload=None, *a, **k):
                seen.append(verb)
                return super().call(verb, payload, *a, **k)
        self.transport = Recording
        self.pc = Recording(pc.load_config())

    def put(self, rel, data=b"x", base=None):
        path = (base or self.tmp) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def inputs(self, *args, transport=None):
        self.calls_seen.clear()
        return self.main("inputs", *args, transport=transport or self.transport)

    def step(self, n, only=0):
        return f"inputs: {n} of {n} files in step, {only} pc-only"

    def far(self):
        """The files of the PC's work folders."""
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for w in pc_remote.WORK_FOLDERS for p in (self.root / w).rglob("*") if p.is_file()}

    def usage_error(self, *args):
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            self.inputs(*args)
        self.assertEqual(e.exception.code, 2)

    def test_push_then_nothing_to_send(self):
        names = ("afk-work/modes/a b.json", "afk-work/modes/\u00e9.json", "afk-work/igame/x/y.luae",
                 "afk-work/stage_lines.json", "afk-work/packs/v1/igame/z.luae", "afk-work/igame-hotupdate-1/Pb/a.pbe",
                 "afk-work-hotupdate/lineup/1.json", "afk-work/keys/request.key", "afk-work/keys/one.uid",
                 f"afk-work/{pc.LANG}")
        for name in names:
            self.put(name, name.encode())
        self.put("afk-work/arena/empty.json", b"")
        (self.work / "ladder" / "nothing").mkdir(parents=True)
        self.put("afk-work/igame-hotupdate-1/Src/not-in-scope.luae")
        os.utime(self.tmp / names[0], (1_000_000_000, 1_000_000_000))
        code, lines = self.inputs()
        self.assertEqual((code, lines), (6, ["inputs: 0 of 11 files in step, 11 to send (0.0 MB), 0 pc-only"]))
        self.assertEqual(self.far(), {})
        self.assertEqual(self.inputs("--push"), (0, [self.step(11)]))
        self.assertEqual(self.far(), {**{n: n.encode() for n in names}, "afk-work/arena/empty.json": b""})
        self.assertEqual((self.root / names[0]).stat().st_mtime, 1_000_000_000)
        self.assertEqual(self.inputs("--push"), (0, [self.step(11)]))
        self.assertNotIn("apply", self.calls_seen)

    def test_language_file_is_the_one_the_code_reads(self):
        from gamelab import names
        self.assertEqual(pc.LANG, names.LANG_FILE)

    def test_changed_while_packing(self):
        for name in "abc":
            self.put(f"afk-work/modes/{name}", b"old")
        self.inputs("--push")
        for name in "abc":
            self.put(f"afk-work/modes/{name}", b"new 1")
        real = pc.Inputs.pack

        def pack(inputs, part):
            self.put("afk-work/modes/c", b"new 2")
            return real(inputs, part)
        with mock.patch.object(pc.Inputs, "pack", pack):
            code, lines = self.inputs("--push")
        self.assertEqual(code, 6)
        self.assertEqual(lines, ["1 changed while packing",
                                 "inputs: 2 of 3 files in step, 1 to send (0.0 MB), 0 pc-only"])
        self.assertEqual(self.far(), {"afk-work/modes/a": b"new 1", "afk-work/modes/b": b"new 1",
                                      "afk-work/modes/c": b"old"})
        self.assertEqual(self.inputs("--push"), (0, [self.step(3)]))

    def test_deleted_while_packing(self):
        self.put("afk-work/modes/a")
        gone = self.put("afk-work/modes/b")
        real = pc.Inputs.pack

        def pack(inputs, part):
            gone.unlink(missing_ok=True)
            return real(inputs, part)
        with mock.patch.object(pc.Inputs, "pack", pack):
            self.assertEqual(self.inputs("--push"), (6, ["1 changed while packing", self.step(1)]))

    def sizes(self, sizes):
        """The parts for files of these sizes in MB, without writing the files."""
        inputs = object.__new__(pc.Inputs)
        inputs.files = {str(i): [int(mb * 10**6), ""] for i, mb in enumerate(sizes)}
        inputs.send = list(inputs.files)
        return [[int(r) for r in part] for part in inputs.parts()]

    def test_parts(self):
        self.assertEqual(self.sizes([8]), [[0]])
        self.assertEqual(self.sizes([5, 3]), [[0, 1]])
        self.assertEqual(self.sizes([5, 3, 0.1]), [[0, 1], [2]])
        self.assertEqual(self.sizes([1, 9, 1, 1]), [[0], [1], [2, 3]])
        self.assertEqual(self.sizes([9]), [[0]])
        self.assertEqual(self.sizes([]), [])

    def test_file_over_a_part_arrives(self):
        data = os.urandom(9_000_000)
        self.put("afk-work/modes/big", data)
        self.put("afk-work/modes/small")
        self.assertEqual(self.inputs("--push"), (0, [self.step(2)]))
        self.assertEqual(self.calls_seen.count("apply"), 2)
        self.assertEqual(self.far()["afk-work/modes/big"], data)

    def test_push_cut_between_parts(self):
        for name in "abcd":
            self.put(f"afk-work/modes/{name}", b"12345678")
        seen = self.calls_seen

        class Cut(self.transport):
            def run(self, argv, stdin, timeout):
                if seen.count("apply") == 3:
                    raise pc.PcError("the PC gave no answer (exit 255)")
                return super().run(argv, stdin, timeout)
        with mock.patch.object(pc, "PART", 8):
            self.assertEqual(self.inputs("--push", transport=Cut)[0], 3)
            self.assertEqual(sorted(self.far()), ["afk-work/modes/a", "afk-work/modes/b"])
            self.assertEqual(self.inputs("--push"), (0, [self.step(4)]))
        self.assertEqual(self.calls_seen.count("apply"), 2)

    def test_time_estimate(self):
        self.put("afk-work/modes/a", bytes(3_000_000))
        link = self.work / "pc-runs" / "link.json"
        link.parent.mkdir()
        for text, shown in (("{\"up_mb_s\": 0.04}", "3.0 MB, at most 2 min"), ("{\"up_mb_s\": 0}", "3.0 MB"),
                            ("{", "3.0 MB"), ("{}", "3.0 MB"), ("[]", "3.0 MB"), ("{\"up_mb_s\": null}", "3.0 MB")):
            link.write_text(text, encoding="utf-8")
            self.assertEqual(self.inputs(),
                             (6, [f"inputs: 0 of 1 files in step, 1 to send ({shown}), 0 pc-only"]), text)

    def test_limit(self):
        path = self.put("afk-work/modes/a", bytes(3_000_000))
        code, lines = self.inputs("--push", "--limit", "2")
        self.assertEqual((code, len(lines)), (4, 1))
        for word in ("3.0 MB", "2 MB", "--limit"):
            self.assertIn(word, lines[0])
        self.assertEqual(self.far(), {})
        self.assertNotIn("apply", self.calls_seen)
        self.assertEqual(self.inputs("--push", "--limit", "3"), (0, [self.step(1)]))
        self.assertEqual(self.far(), {"afk-work/modes/a": path.read_bytes()})

    def test_default_limit(self):
        self.put("afk-work/modes/a", bytes(2_000_000))
        with mock.patch.object(pc, "LIMIT_MB", 1):
            self.assertEqual(self.inputs("--push")[0], 4)

    def test_bad_use(self):
        for args in (["--push", "--limit", "0"], ["--push", "--limit", "-1"], ["--limit", "5"], ["--db"],
                     ["--needs", "/etc"], ["--needs", "afk-work/../x"], ["--needs", "~/x"], ["--needs", "afk-work"],
                     ["--needs", "afk-work/**/x"], ["--needs", "elsewhere/x"], ["--scope", "all"]):
            self.usage_error(*args)

    def test_needs_adds_a_pattern(self):
        self.put("afk-work/opt-9/a")
        self.put("afk-work/opt-9/sub/b")
        self.assertEqual(self.inputs(), (0, [self.step(0)]))
        self.assertEqual(self.inputs("--needs", "afk-work/opt-*", "--push"), (0, [self.step(2)]))

    def test_private_files_are_in_no_manifest(self):
        """Login keys, private notes, the store and the PC's own config, wherever they are and whatever is asked."""
        private = ("keys/sign.key", "keys/asset.key", "keys/nobody.password", "keys/nobody.email", "keys/accounts.json",
                   "keys/personal.list", "keys/account-values.txt", "keys/other.txt", "keys/request.key.old",
                   "env7/notes.md", "env7/deep/list-with-seeds", "pc-sync/pc.json", "snapshot/streams/a/1_dn.bin", "history/battles.db",
                   "history/battles.db-wal", "modes/battles.db", "modes/sign.key", "modes/nobody.password",
                   "modes/personal.list", "modes/pc.json", "modes/KEYS/sign.key", "modes/.DS_Store",
                   "captures/streams/a/one.pcap", "modes/two.PCAPNG", "captures/one.pcap")
        for name in private:
            self.put(f"afk-work/{name}")
            self.put(f"afk-work-hotupdate/{name}")
        (self.work / "modes" / "innocent.json").symlink_to(self.work / "keys" / "sign.key")
        (self.work / "modes" / "folder").symlink_to(self.work / "env7")
        (self.tmp / "afk-work-hotupdate" / "lineup").symlink_to(self.work / "keys")
        self.put("afk-work/keys/request.key")
        self.put("afk-work/keys/one.uid")
        wide = ["afk-work/*", "afk-work-hotupdate/*", "afk-work/env7", "afk-work/history/battles.db",
                "afk-work/keys/sign.key", "afk-work/captures/*.pcap"]
        for patterns in (*pc.SCOPES.values(), wide):
            files, _ = pc_remote.manifest(self.tmp, patterns)
            self.assertEqual({f.rsplit("/", 1)[1] for f in files}, {"request.key", "one.uid"}, files)
        code, lines = self.inputs("--needs", "afk-work/captures/*.pcap", "--push")
        self.assertEqual((code, lines[-1]), (0, self.step(3)))  # the made-up store counts as an empty one: R16's file
        self.assertEqual({name.rsplit("/", 1)[1] for name in self.far()}, {"request.key", "one.uid", "record-formations.json"})

    # Streams (ENV-9). The frames and tokens are those of tests/test_clean_streams.py.

    UP, DN = "afk-work/captures/streams/cap/1_up.bin", "afk-work/captures/streams/cap/1_dn.bin"
    HTTP = b"POST /x HTTP/1.1\r\nHost: a\r\n\r\n"

    def login(self, token=frames.TOKEN, after=frames.OTHER_REQUEST):
        return frames.stream(frames.frame(frames.sdk_login(token)), frames.frame(after))

    def key_file(self, key=frames.KEY):
        return self.put("afk-work/keys/request.key", key)

    def entries(self, rehash=False):
        return pc.mac_manifest(pc.SCOPES["gate"], rehash)[0]

    def entry(self, data):
        return [len(data), hashlib.sha256(data).hexdigest()]

    def cleaning(self):
        """Counts the calls of the cleaner."""
        return mock.patch.object(clean_streams, "clean", wraps=clean_streams.clean)

    def test_streams_have_the_entries_of_their_cleaned_bytes(self):
        key = self.key_file().read_bytes()
        plain = frames.stream(frames.frame(frames.OTHER_REQUEST))
        reply = frames.stream(frames.frame(frames.message((11, 1, 2), frames.OTHER), frames.REPLY | 0x30))
        streams = "afk-work/captures/streams/cap/"
        full = {self.UP: self.login(), self.DN: reply, streams + "2_up.bin": plain,
                streams + "3_up.bin": self.HTTP + frames.TOKEN, streams + "4_dn.bin": b"\x17\x03\x03\x00\x10" + bytes(16),
                streams + "5_up.bin": b"", "afk-work/records/sessions/6_up.bin": self.login(frames.OTHER),
                streams + "meta.json": b"{}"}
        for rel, data in full.items():
            self.put(rel, data)
        want = {**full, self.UP: self.login(b""), "afk-work/records/sessions/6_up.bin": self.login(b""),
                self.DN: clean_streams.clean(reply, "dn", key)[0],
                streams + "3_up.bin": self.HTTP + b"\xff" * len(frames.TOKEN),
                streams + "4_dn.bin": b"\x17\x03" + b"\xff" * 19, "afk-work/keys/request.key": key}
        files = self.entries()
        self.assertEqual(files, {rel: self.entry(data) for rel, data in want.items()})
        for name in ("3_up.bin", "4_dn.bin"):  # blanked: with the file's own size
            self.assertEqual(files[streams + name][0], len(full[streams + name]))
        self.assertEqual(self.entries(), files)  # from the cache

    def test_a_push_places_the_cleaned_bytes(self):
        self.key_file()
        http = self.UP.replace("1_up", "2_up")
        source = self.put(self.UP, self.login())
        self.put(http, self.HTTP + frames.TOKEN)
        os.utime(source, (1_000_000_000, 1_000_000_000))
        self.put(self.UP, self.login(), self.root)  # an older push sent the full file
        code, lines = self.inputs("--scope", "gate")
        self.assertEqual((code, lines), (6, ["inputs: 0 of 3 files in step, 3 to send (0.0 MB), 0 pc-only"]))
        self.assertEqual(self.inputs("--scope", "gate", "--push"), (0, [self.step(3)]))
        self.assertEqual(self.inputs("--scope", "gate"), (0, [self.step(3)]))
        far = self.far()
        self.assertEqual((far[self.UP], far[http]), (self.login(b""), self.HTTP + b"\xff" * len(frames.TOKEN)))
        self.assertEqual((self.root / self.UP).stat().st_mtime, 1_000_000_000)
        for body in frames.bodies(far[self.UP]):
            self.assertNotIn(frames.TOKEN, frames.codec.open_body(body, frames.KEY)[2])
        self.assertEqual(source.read_bytes(), self.login())  # this machine keeps its own

    def test_a_token_value_does_not_change_the_gate_key(self):
        self.key_file()
        keys = []
        for data in (self.login(), self.login(frames.OTHER), self.login(after=frames.message((1005, 3), b"\x08\x02", 4))):
            self.put(self.UP, data)
            keys.append(pc.gate_key("t", "b", self.entries(), pc.GATE_ARGUMENTS, pc.SCOPES["gate"]))
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[0], keys[2])

    def test_no_request_key(self):
        self.put("afk-work/modes/a")
        self.assertEqual(self.inputs("--push"), (0, [self.step(1)]))  # no stream: no key is needed
        clear = self.put(self.UP, frames.stream(frames.frame(frames.aoi_login(), frames.REQUEST)))
        self.assertEqual(self.inputs("--push"), (0, [self.step(2)]))
        for key in (None, b"\n"):
            clear.write_bytes(self.login())
            if key:
                self.key_file(key)
            code, lines = self.inputs("--push")
            self.assertEqual((code, len(lines), self.calls_seen), (6, 1, []), lines)
            self.assertIn("inputs: 1 streams cannot be cleaned", lines[0])
            self.assertIn("(R15); keys/request.key is missing", lines[0])
        self.key_file()
        self.assertEqual(self.inputs("--push"), (0, [self.step(3)]))

    def test_the_cache_of_cleaned_streams(self):
        self.key_file()
        self.put(self.UP, self.login())
        self.put(self.DN, b"\x17\x03\x03" + bytes(9))
        cache = self.work / "pc-sync" / "clean-cache.json"
        want = self.entries()

        def calls(n, rehash=False):
            with self.cleaning() as clean:
                self.assertEqual(self.entries(rehash), want)
            self.assertEqual(clean.call_count, n)
        calls(0)
        calls(2, rehash=True)
        text = cache.read_text(encoding="utf-8")
        self.assertNotIn("_up.bin", text)
        stamped = json.loads(text)
        for bad in ("{", "[]", "{}", json.dumps({**stamped, "files": []}), json.dumps({**stamped, "stamp": "other"}), None):
            cache.unlink() if bad is None else cache.write_text(bad, encoding="utf-8")
            calls(2)
            calls(0)
        with mock.patch.object(clean_streams, "VERSION", clean_streams.VERSION + 1):
            calls(2)
        calls(2)
        with mock.patch.object(clean_streams, "RULES", clean_streams.RULES[:-1]):
            calls(2)
        calls(2)
        self.assertEqual([p.name for p in cache.parent.glob("clean-cache*")], [cache.name])  # no part file is left

    def test_the_cache_with_another_request_key(self):
        self.key_file()
        self.put(self.UP, self.login())
        self.entries()
        self.key_file(b"fedcba9876543210")
        with self.cleaning() as clean, self.assertRaises(pc.PcError):
            self.entries()
        self.assertEqual(clean.call_count, 1)

    def test_an_entry_is_only_for_its_own_file(self):
        """Another file is cleaned again, also in the place of the first one, and the same bytes on the other side."""
        self.key_file()
        self.put(self.UP, self.login())
        self.entries()
        other = self.login(after=frames.message((1005, 3), b"\x08\x02", 4))
        self.put(self.UP, other)
        with self.cleaning() as clean:
            self.assertEqual(self.entries()[self.UP], self.entry(clean_streams.clean(other, "up", frames.KEY)[0]))
        self.assertEqual(clean.call_count, 2)  # one of them is this test's
        self.put(self.DN, other)  # an up stream is no down stream
        with self.assertRaises(pc.PcError):
            self.entries()

    def test_a_stream_that_changes_between_its_sha256_and_its_cleaning(self):
        self.key_file()
        self.put(self.UP, self.login())
        real = pc_remote.manifest

        def manifest(*a):
            made = real(*a)
            self.put(self.UP, frames.stream(frames.frame(frames.OTHER_REQUEST)))
            return made
        with mock.patch.object(pc_remote, "manifest", manifest):
            files = self.entries()
        self.assertEqual(files[self.UP], self.entry(frames.stream(frames.frame(frames.OTHER_REQUEST))))
        self.put(self.UP, self.login())
        self.assertEqual(self.entries()[self.UP], self.entry(self.login(b"")))

        def gone(*a):
            made = real(*a)
            (self.tmp / self.UP).unlink()
            return made
        (self.work / "pc-sync" / "clean-cache.json").unlink()
        with mock.patch.object(pc_remote, "manifest", gone):
            self.assertNotIn(self.UP, self.entries())

    def test_a_link_of_another_name_to_a_stream(self):
        self.key_file()
        stream = self.put(self.UP, self.login())
        self.put("afk-work/modes/real.json", b"{}")
        (self.work / "modes" / "fine.json").symlink_to("real.json")
        self.assertEqual(self.inputs("--push"), (0, [self.step(4)]))
        link = self.work / "modes" / "x.json"
        link.symlink_to(stream)
        for args in (["inputs", "--push"], ["check"], ["sweep"], ["sweep", "--local"]):
            self.calls_seen.clear()
            code, lines = self.main(*args, transport=self.transport)
            self.assertEqual((code, len(lines)), (6, 1), lines)
            self.assertIn("1 streams cannot be cleaned", lines[0])
            self.assertNotIn("x.json", lines[0])
            self.assertLessEqual(set(self.calls_seen), {"info"})
        link.unlink()
        link.symlink_to(self.put("afk-work/elsewhere/2_dn.bin", b"\x17\x03\x03" + bytes(9)))  # in no scope: no sha256 of it
        self.assertEqual(self.inputs("--push")[0], 6)
        self.assertIn("afk-work/modes/x.json: a link to a stream", self.logs())
        self.assertNotIn("afk-work/modes/x.json", self.far())
        link.unlink()
        (self.work / "modes" / "y").symlink_to(stream.parent)  # a folder: its files keep their names
        self.assertEqual(self.inputs("--push"), (0, [self.step(5)]))
        self.assertEqual(self.far()["afk-work/modes/y/1_up.bin"], self.login(b""))

    def test_a_stream_under_another_name(self):
        """The same bytes as a full stream, or a stream with a token of its own: exit 6, and nothing is sent."""
        self.key_file()
        stream = self.put(self.UP, self.login())
        tls = self.put(self.DN, b"\x17\x03\x03" + bytes(9))
        self.put("afk-work/modes/a.json", b"{}")
        self.assertEqual(self.inputs("--push"), (0, [self.step(4)]))
        cap = stream.parent
        cases = {"copy of a stream": lambda p: p.write_bytes(stream.read_bytes()), "hard link": lambda p: os.link(stream, p),
                 "copy of an unreadable one": lambda p: p.write_bytes(tls.read_bytes()),
                 "token of its own": lambda p: p.write_bytes(self.login(frames.OTHER))}
        for folder in (cap, self.work / "igame" / "x", self.work / "modes"):
            folder.mkdir(parents=True, exist_ok=True)
            for what, make in cases.items():
                if "igame" in folder.parts and what == "token of its own":
                    continue  # a pack is not opened
                path = folder / "1_up.bin.bak"
                make(path)
                for _ in range(2):  # the second time from the cache
                    code, lines = self.inputs("--push")
                    self.assertEqual((code, len(lines), self.calls_seen), (6, 1, []), (what, folder.name, lines))
                    self.assertIn("1 streams cannot be cleaned", lines[0])
                path.unlink()
        self.assertIn("/1_up.bin.bak: a stream that may not travel as it is", self.logs())
        self.assertEqual(self.inputs("--push"), (0, [self.step(4)]))
        self.assertFalse([rel for rel in self.far() if rel.endswith(".bak")])

    def test_a_recorded_capture_or_a_cut_stream_under_another_name(self):
        """Told by their bytes, whatever the name: exit 6, and nothing is sent."""
        self.key_file()
        self.put("afk-work/modes/a.json", b"{}")
        self.assertEqual(self.inputs("--push"), (0, [self.step(2)]))
        first = frames.stream(frames.frame(frames.sdk_login()))
        cases = {"one.pcap.bak": b"\xd4\xc3\xb2\xa1" + bytes(20), "one.cap": b"\x0a\x0d\x0d\x0a" + bytes(24),
                 "1_up.bin.part": first[:-1], "1_up.bin.half": first[:5 + 48]}
        for name, data in cases.items():
            path = self.put("afk-work/modes/" + name, data)
            code, lines = self.inputs("--push")
            self.assertEqual((code, len(lines), self.calls_seen), (6, 1, []), (name, lines))
            self.assertIn("1 streams cannot be cleaned", lines[0])
            path.unlink()
        self.assertEqual(self.inputs("--push"), (0, [self.step(2)]))

    def test_a_stream_name_in_capitals_is_cleaned(self):
        self.key_file()
        self.put(self.UP.replace("1_up.bin", "2_UP.BIN"), self.login())
        self.assertEqual(self.inputs("--push"), (0, [self.step(2)]))
        self.assertEqual(self.far()[self.UP.replace("1_up.bin", "2_UP.BIN")], self.login(b""))

    def test_the_cache_of_the_other_files(self):
        """Each is judged once; a game pack is not opened."""
        self.key_file()
        self.put(self.UP, self.login())
        self.put("afk-work/igame/x.luae", b"pack")
        first = self.put("afk-work/modes/a.json", b"{}")
        with mock.patch.object(clean_streams, "disguised", return_value=False) as judge:
            for n, change in ((2, None), (2, None), (3, b"[]"), (3, b"{}")):  # the key file is one of them
                if change:
                    first.write_bytes(change)
                self.entries()
                self.assertEqual(judge.call_count, n)
            with mock.patch.object(clean_streams, "VERSION", clean_streams.VERSION + 1):
                self.entries()
            self.assertEqual(judge.call_count, 5)

    def test_only_what_was_judged_is_packed(self):
        """A file that becomes a full stream after the manifest was made does not leave this machine."""
        self.key_file()
        self.put("afk-work/modes/a", b"old")
        self.put("afk-work/modes/b", b"other")
        inputs = pc.Inputs(self.pc, pc.SCOPES["gate"])
        self.put("afk-work/modes/a", self.login())
        with tarfile.open(fileobj=io.BytesIO(inputs.pack(inputs.send)), mode="r:gz") as tar:
            self.assertEqual(sorted(tar.getnames()), ["afk-work/keys/request.key", "afk-work/modes/b"])

    def test_sweep_says_when_a_head_names_a_token_field(self):
        real = clean_streams.check
        with mock.patch.object(clean_streams, "check",
                               lambda *a: real(*a)._replace(words={'token': 2, 'access_token': 1})):
            code, lines = self.sweep("--local")
        self.assertEqual((code, len(lines)), (1, 1))
        self.assertTrue(lines[0].endswith("; HTTP heads that name a token field: access_token 1, token 2"), lines)

    def sweep(self, *args):
        self.calls_seen.clear()
        return self.main("sweep", *args, transport=self.transport)

    TRAVELS = "travels: 2 streams, 1 cleaned (1 fields), 1 blanked; left: 0 fields, 0 of 1 values in 3 files"

    def test_sweep_before_and_after_the_push(self):
        key = self.key_file()
        streams = {self.UP: self.login(), self.DN: b"\x17\x03\x03" + bytes(9)}
        for rel, data in streams.items():
            self.put(rel, data)
            self.put(rel, data, self.root)
        self.put("afk-work/keys/request.key", key.read_bytes(), self.root)
        for args in ((), ("--scope", "sim")):
            code, lines = self.sweep(*args)
            self.assertEqual((code, len(lines), lines[0]), (1, 2, self.TRAVELS))
            self.assertRegex(lines[1], r"^pc: 2 full captures, 0 streams outside the inputs, 0 archives not read; log: logs/pc-")
        self.assertIn(f"full: {self.UP}\n", self.logs())
        self.assertEqual(self.calls_seen, ["sweep"])
        self.assertEqual({rel: self.far()[rel] for rel in streams}, streams)  # it changes nothing
        self.assertEqual(self.inputs("--scope", "gate", "--push")[0], 0)
        clear = "pc: 0 full captures, 0 streams outside the inputs, 0 archives not read"
        self.assertEqual(self.sweep(), (0, [self.TRAVELS, clear]))
        self.put("trash/1/" + self.UP, self.login(), self.root)
        self.put("runs/a/x.txt", self.login(), self.root)
        self.put("runs/a/9_up.bin", b"unknown", self.root)
        self.put("a.zip", b"packed", self.root)
        code, lines = self.sweep()
        self.assertEqual(code, 1)
        self.assertIn("pc: 2 full captures, 1 streams outside the inputs, 1 archives not read; log: ", lines[1])

    def test_sweep_local_asks_nothing(self):
        self.key_file()
        self.put(self.UP, self.login())
        self.put(self.DN, b"\x17\x03\x03" + bytes(9))
        self.assertEqual(self.sweep("--local"), (0, [self.TRAVELS]))
        self.assertEqual(self.calls_seen, [])
        self.put("afk-work/modes/leak.json", frames.TOKEN)
        code, lines = self.sweep("--local")
        self.assertEqual((code, lines), (1, [self.TRAVELS.replace("0 of 1 values in 3", "1 of 1 values in 4")]))

    def test_sweep_looks_for_the_token_of_a_live_snapshot(self):
        """A snapshot session never travels; its token may still be in a file that does."""
        self.key_file()
        self.put("afk-work/snapshot/streams/fetch-a/1_up.bin", self.login())
        self.put("afk-work/modes/a.json", b"{}")
        self.assertEqual(self.sweep("--local")[0], 0)
        self.put("afk-work/modes/leak.json", frames.TOKEN)
        code, lines = self.sweep("--local")
        self.assertEqual(code, 1)
        self.assertIn("1 of 1 values in ", lines[0])

    def test_sweep_without_an_answer(self):
        self.fake_ssh("sys.exit(255)")
        code, lines = self.main("sweep", transport=pc.Ssh)
        self.assertEqual((code, len(lines)), (3, 2), lines)

    def test_sweep_of_other_folders(self):
        other = self.tmp / "other"
        self.put("other/1_dn.bin", b"unknown")
        for bad in ("relative", "/with space", "-dash", "--dash", "/a;b", ""):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                self.sweep("--root", bad)
            self.assertEqual((e.exception.code, self.calls_seen), (2, []), bad)
        code, lines = self.sweep("--root", str(other), str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("pc: 0 full captures, 1 streams outside the inputs, 0 archives not read; log: ", lines[1])
        code, lines = self.sweep("--root", str(self.tmp / "gone"))
        self.assertEqual(code, 1)
        self.assertIn(" 0 archives not read, 1 folders or files that cannot be read; log: ", lines[1])

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_sweep_of_an_unreadable_folder(self):
        folder = self.root / "closed"
        folder.mkdir()
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o700)
        code, lines = self.sweep()
        self.assertEqual(code, 1)
        self.assertIn(", 1 folders or files that cannot be read; log: ", lines[1])

    def test_sweep_is_scrubbed(self):
        """What the helper says of the PC, on the lines and in the log."""
        kinds = ("full", "outside", "archives", "unread")

        class Leaking(self.transport):
            def call(self, verb, *a, **k):
                return {kind: [1, [f"{self.root}/x of pc.example"]] for kind in kinds}, b""
        code, lines = self.main("sweep", transport=Leaking)
        self.assertEqual((code, len(lines)), (1, 2))
        self.assertIn("PCROOT/x of <pc>", self.logs())
        for text in (*lines, self.logs()):
            self.assertNotIn(str(self.root), text)
            self.assertNotIn("pc.example", text)

    def test_a_stream_changed_while_packing(self):
        self.key_file()
        self.inputs("--push")
        real = pc.Inputs.pack
        other = frames.stream(frames.frame(frames.login()), frames.frame(frames.OTHER_REQUEST))
        for new, last in ((other, "inputs: 1 of 2 files in step, 1 to send (0.0 MB), 0 pc-only"),
                          (self.login()[:-1], "inputs: 1 streams cannot be cleaned")):  # cut: it cannot be judged
            self.put(self.UP, self.login())

            def pack(inputs, part):
                self.put(self.UP, new)
                return real(inputs, part)
            with mock.patch.object(pc.Inputs, "pack", pack):
                code, lines = self.inputs("--push")
            self.assertEqual((code, len(lines), lines[0]), (6, 2, "1 changed while packing"))
            self.assertTrue(lines[1].startswith(last), lines)
            self.assertNotIn(self.UP, self.far())

    def test_links(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        (Path(outside.name) / "secret.txt").write_text("s", encoding="utf-8")
        self.put("afk-work/modes/a", b"a")
        self.put("afk-work/other/real.json", b"r")
        modes = self.work / "modes"
        (modes / "out-file").symlink_to(Path(outside.name) / "secret.txt")
        (modes / "out-folder").symlink_to(outside.name)
        (modes / "in-file").symlink_to("../other/real.json")
        (modes / "in-folder").symlink_to("../other")
        (modes / "loop").symlink_to("../modes")
        (modes / "itself").symlink_to("itself")
        (modes / "nowhere").symlink_to("not-there")
        code, lines = self.inputs("--push")
        self.assertEqual((code, len(lines)), (0, 2), lines)
        self.assertTrue(lines[0].startswith("left out: 5 links; log: logs/pc-"), lines)
        self.assertEqual(lines[1], self.step(3))
        for name in ("out-file", "out-folder", "loop", "itself", "nowhere"):
            self.assertIn(f"afk-work/modes/{name}: ", self.logs())
        self.assertEqual(self.far(), {"afk-work/modes/a": b"a", "afk-work/modes/in-file": b"r",
                                      "afk-work/modes/in-folder/real.json": b"r"})

    def test_a_link_to_a_folder_beside_the_work_folders(self):
        self.put("other-project/.ssh/id_rsa", b"secret")
        self.put("other-project/a.json", b"{}")
        self.put("afk-game/x/b", b"b")
        self.put("afk-work/modes/a", b"a")
        self.put("afk-work/igame-x/c", b"c")
        links = {"afk-work/modes/l": "../../other-project", "afk-work/modes/file": "../../other-project/a.json",
                 "afk-work/modes/top": "../..", "afk-work/ladder": "../afk-game/x",
                 "afk-work-hotupdate/igame": "../afk-work/igame-x"}
        for name, to in links.items():
            (self.tmp / name).parent.mkdir(exist_ok=True)
            (self.tmp / name).symlink_to(to)
        code, lines = self.inputs("--push")
        self.assertEqual((code, len(lines), lines[1]), (0, 2, self.step(2)), lines)
        self.assertTrue(lines[0].startswith("left out: 4 links; log: logs/pc-"), lines)
        for name in list(links)[:4]:
            self.assertIn(f"{name}: points outside the work folders\n", self.logs())
        self.assertEqual(self.far(), {"afk-work/modes/a": b"a", "afk-work-hotupdate/igame/c": b"c"})
        self.assertEqual([p.name for p in self.root.rglob("id_rsa")], [])

    def test_prune(self):
        self.put("afk-work/modes/a")
        self.inputs("--push")
        self.assertEqual(self.inputs("--prune"), (0, ["pruned: 0 files", self.step(1)]))
        self.assertNotIn("prune", self.calls_seen)
        self.put("afk-work/modes/old/b", b"b", self.root)
        for rel in ("afk-work/elsewhere/c", "afk-work/history/battles.db", "afk-work/keys/sign.key"):
            self.put(rel, base=self.root)
        self.assertEqual(self.inputs()[1][0], self.step(1, only=1))
        self.assertEqual(self.inputs("--prune"), (0, ["pruned: 1 files, now in trash/1", self.step(1)]))
        self.assertEqual((self.root / "trash/1/afk-work/modes/old/b").read_bytes(), b"b")
        self.assertEqual(set(self.far()), {"afk-work/modes/a", "afk-work/elsewhere/c", "afk-work/history/battles.db",
                                           "afk-work/keys/sign.key"})
        self.put("afk-work/modes/d", base=self.root)
        self.assertEqual(self.inputs("--prune")[1][0], "pruned: 1 files, now in trash/2")

    def test_nothing_on_the_mac_prunes_nothing(self):
        self.put("afk-work/modes/a", base=self.root)
        self.assertEqual(self.inputs("--prune")[0], 6)
        self.assertIn("afk-work/modes/a", self.far())

    def run_folder(self, attempt=None, before=None):
        run = self.root / "runs" / "smoke-1"
        run.mkdir(parents=True, exist_ok=True)
        (run / "ticket.json").write_text("{}", encoding="utf-8")
        if attempt:
            (run / "attempt-1.json").write_text(json.dumps(attempt), encoding="utf-8")
        if before is not None:
            (run / "before.json.gz").write_bytes(gzip.compress(json.dumps(before).encode()))
        return run

    def test_r6_inputs_stay_while_a_run_is_open(self):
        self.put("afk-work/modes/a")
        me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid())}
        for attempt in (None, me, {**me, "exit": 0}):
            run = self.run_folder(attempt)
            for args in (["--push"], ["--prune"]):
                code, lines = self.inputs(*args)
                self.assertEqual((code, len(lines)), (5, 1))
                self.assertEqual(self.calls_seen, ["compare"])
            self.assertEqual(self.inputs()[0], 6)  # the comparison alone is always allowed
            for verb, args in (("apply", {"members": {}}), ("prune", {"paths": []})):  # the PC refuses by itself too
                with self.assertRaises(pc.PcError) as e:
                    self.pc.call(verb, patterns=[], **args)
                self.assertEqual(e.exception.code, 5)
        (run / "fetched").touch()
        self.assertEqual(self.inputs("--push")[0], 0)

    def test_what_an_unfetched_run_wrote_is_in_no_list(self):
        for name in ("a", "b"):
            self.put(f"afk-work/modes/{name}", b"1")
        self.inputs("--push")
        self.put("afk-work/modes/left-over", b"1", self.root)
        before = {}
        for rel in self.far():
            s = (self.root / rel).stat()
            before[rel] = [s.st_size, s.st_mtime_ns]
        run = self.run_folder({"pid": _dead_pid(), "start": "never"}, before)
        self.put("afk-work/modes/a", b"changed by the run", self.root)
        self.put("afk-work/modes/new", b"written by the run", self.root)
        code, lines = self.inputs()
        self.assertEqual((code, lines[0], len(lines)), (0, self.step(1, only=1), 2))
        self.assertIn("pc-only: afk-work/modes/left-over; ", lines[1])
        (run / "fetched").touch()
        code, lines = self.inputs()
        self.assertEqual((code, lines[0]), (6, "inputs: 1 of 2 files in step, 1 to send (0.0 MB), 2 pc-only"))

    def test_work_folder_of_another_name_exits_2(self):
        os.environ["GAMELAB_WORK_DIR"] = str(self.tmp / "afk-work-hotupdate")
        self.assertEqual(self.inputs()[0], 2)

    def apply(self, *members, patterns=("afk-work/modes",), announced=None):
        """Send a hand-made archive to the helper's `apply`."""
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for m in members:
                m = tarfile.TarInfo(m) if isinstance(m, str) else m
                tar.addfile(m, io.BytesIO(b""))
        names = [m if isinstance(m, str) else m.name for m in members] if announced is None else announced
        return self.pc.call("apply", out.getvalue(), patterns=patterns,
                            members={n: [0, hashlib.sha256().hexdigest()] for n in names})[0]

    def test_bad_members_are_refused_and_nothing_is_written(self):
        link, hard, folder = (tarfile.TarInfo(f"afk-work/modes/{n}") for n in ("link", "hard", "folder"))
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/hosts"
        hard.type, hard.linkname = tarfile.LNKTYPE, "afk-work/modes/good"
        folder.type = tarfile.DIRTYPE
        for bad in ("/tmp/x", "afk-work/modes/../../x", "../x", "afk-work//modes/x", "afk-work/other/x", "runs/x",
                    "afk-work/modes/sign.key", link, hard, folder):
            with self.assertRaises(pc.PcError) as e:
                self.apply("afk-work/modes/good", bad)
            self.assertEqual(e.exception.code, 3, bad)
            self.assertEqual(self.far(), {}, bad)
        with self.assertRaises(pc.PcError):
            self.apply("afk-work/modes/good", "afk-work/modes/x", announced=["afk-work/modes/good"])
        with self.assertRaises(pc.PcError):
            self.apply(patterns=["afk-work/*"], announced=["afk-work/keys/sign.key"])
        self.assertEqual(self.far(), {})
        self.assertEqual(self.apply("afk-work/modes/good"), {"placed": 1, "failed": [], "outside": []})

    def test_a_link_on_the_pc_is_not_followed_out_of_the_root(self):
        away = self.tmp / "away"
        away.mkdir()
        (self.root / "afk-work").mkdir()
        (self.root / "afk-work" / "modes").symlink_to(away)
        self.assertEqual(self.apply("afk-work/modes/x"),
                         {"placed": 0, "failed": ["afk-work/modes/x"], "outside": ["afk-work/modes/x"]})
        self.assertEqual(list(away.iterdir()), [])

    def test_a_link_on_the_pc_to_a_folder_beside_the_work_folders(self):
        beside = self.root / "other-project"
        beside.mkdir()
        (self.root / "afk-work").mkdir()
        (self.root / "afk-work" / "modes").symlink_to("../other-project")
        self.put("afk-work/modes/x", b"x")
        self.put("afk-work/arena/y", b"y")
        code, lines = self.inputs("--push")
        self.assertEqual((code, len(lines)), (6, 2), lines)
        self.assertEqual(lines[0],
                         "1 failed: a link on the PC leads to a place where no input may go: afk-work/modes/x")
        self.assertIn("1 of 2 files in step, 1 to send", lines[1])
        self.assertEqual(list(beside.iterdir()), [])
        self.assertEqual((self.root / "afk-work" / "arena" / "y").read_bytes(), b"y")

    def test_a_link_on_the_pc_to_a_folder_that_never_travels(self):
        self.put("afk-work/modes/n.json", b"{}")
        self.put("afk-work/arena/n.json", b"{}")
        for name, to in (("modes", "keys"), ("arena", "env7")):
            (self.root / "afk-work" / to).mkdir(parents=True)
            (self.root / "afk-work" / name).symlink_to(to)
        code, lines = self.inputs("--push")
        self.assertEqual((code, len(lines)), (6, 2), lines)
        self.assertTrue(lines[0].startswith("2 failed: a link on the PC leads to a place"), lines)
        self.assertEqual(self.far(), {})

    def test_the_exit_code_with_links_only(self):
        self.put("afk-work/modes/a")
        (self.work / "modes" / "l").symlink_to(self.tmp)
        self.assertEqual(self.inputs("--push")[0], 0)  # one left out here, and nothing to send
        self.assertEqual((self.inputs()[0], self.inputs()[1][0][:18]), (0, "left out: 1 links;"))
        self.put("afk-work/arena/y", b"y")
        link = self.root / "afk-work" / "arena"
        link.symlink_to(self.root / "runs")

        class Mended(self.transport):  # the file was refused, and is there when the two sides are compared again
            def call(transport, verb, *a, **k):
                reply = super().call(verb, *a, **k)
                if verb == "apply":
                    link.unlink()
                    self.put("afk-work/arena/y", b"y", self.root)
                return reply
        code, lines = self.inputs("--push", transport=Mended)
        self.assertEqual((code, lines[-1]), (6, self.step(2)), lines)

    def test_the_names_of_what_only_the_pc_has(self):
        self.put("afk-work/modes/a")
        self.inputs("--push")
        self.assertEqual(len(self.inputs()[1]), 1)
        self.put("afk-work/modes/run_cost/rates.json", base=self.root)
        self.put("afk-work/modes/b \u00e9", base=self.root)
        code, lines = self.inputs()
        self.assertEqual((code, lines[0], len(lines)), (0, self.step(1, only=1), 2))
        self.assertRegex(lines[1], "^pc-only: afk-work/modes/b \u00e9; log: logs/pc-")
        names = [f"afk-work/modes/c{n}" for n in range(6)]
        for name in names:
            self.put(name, base=self.root)
        lines = self.inputs()[1]
        self.assertRegex(lines[1], f"^pc-only: afk-work/modes/b \u00e9, {', '.join(names[:4])} and 2 more; log: ")
        log = (self.work / "logs" / re.search(r"logs/(pc-\S+\.log)", lines[1])[1]).read_text(encoding="utf-8")
        self.assertEqual(log.splitlines(), ["afk-work/modes/b \u00e9", *names])
        self.assertEqual(len(self.inputs("--prune")[1]), 2)

    def test_upload_timeout(self):
        seen = []

        class Timed(pc.Local):
            def run(self, argv, stdin, timeout):
                seen.append(timeout)
                raise pc.PcError("stop")
        far = Timed(pc.load_config())
        for payload, k in ((bytes(20_000_000), {}), (None, {}), (b"x", {"timeout": 5})):
            with self.assertRaises(pc.PcError):
                far.call("echo", payload, **k)
        self.assertEqual(seen, [460, 60, 5])
        with self.assertRaises(pc.PcError):
            pc.Inputs(far, [])
        self.assertEqual(seen[-1], 600)


# The modules of the fake tree, for the PC only: replay_all does what `<root>/do/<run>.py` says, the others print their arguments.
SHOW = "import json, sys\nprint(json.dumps(sys.argv[1:]))\n"
DO = "do = Path.cwd().parents[3] / 'do' / (Path.cwd().name[4:] + '.py')\n"
RUN_TREE = {**FAKE_TREE, "docs/a.md": "a", "tools/raid.py": "import sys\nfrom pathlib import Path\n" + DO
            + "work = Path.cwd().parents[3] / 'afk-work'\nif do.exists():\n    exec(do.read_text())\n" + SHOW, "tools/stage_pngs.py": FAKE_TREE["tools/stage_pngs.py"]
            + "if __name__ == '__main__':\n    import json, sys\n    print(json.dumps(sys.argv[1:]))\n",
            "tools/lineup.py": FAKE_TREE["tools/lineup.py"] + "if __name__ == '__main__':\n    import json, sys\n"
            "    print(json.dumps(sys.argv[1:]))\n",
            "tools/frontier.py": "import json, os, sys, time\nfrom pathlib import Path\n" + DO
            + "root = Path.cwd().parents[3]\nhot = root / 'afk-work-hotupdate'\nif do.exists():\n    exec(do.read_text())\n"
            + SHOW,
            "tools/modes.py": "import json, sys\nfrom pathlib import Path\n" + DO
            + "root = Path.cwd().parents[3]\nwork = root / 'afk-work'\nif do.exists():\n    exec(do.read_text())\n" + SHOW,
            "tools/primal.py": "import json, sys\nfrom pathlib import Path\n" + DO
            + "root = Path.cwd().parents[3]\nwork = root / 'afk-work'\nif do.exists():\n    exec(do.read_text())\n" + SHOW,
            "tools/team_split.py": "", "tools/charms.py": "", "tools/primal_starts.py": "", "gamelab/learn/order.py": "",
            "gamelab/learn/ridge.py": "", "tools/score_pool.py": "import sys\nfrom pathlib import Path\n" + DO + "exec(do.read_text())\n",
            "tools/lineup_seeds.py": "", "tools/winprob.py": "",
            "tools/floor_teams.py": "import json, sys\nfrom pathlib import Path\n" + DO
            + "root = Path.cwd().parents[3]\nwork = root / 'afk-work'\nif do.exists():\n    exec(do.read_text())\n" + SHOW,
            "tools/replay_all.py": "import os, sys\nfrom pathlib import Path\nhere = Path.cwd()\n"
                                   "root = here.parents[3]\nwork = root / 'afk-work'\n"
                                   "exec((root / 'do' / f'{here.name[4:]}.py').read_text())\n",
            # The real sweep, and a replay that says what `<root>/replay.txt` holds and notes what it was given.
            "tools/history.py": FAKE_TREE["tools/history.py"] + "if __name__ == '__main__':\n    import subprocess, sys\n"
                                f"    sys.exit(subprocess.run([sys.executable, '-m', 'tools.history', *sys.argv[1:]], "
                                f"cwd={str(ROOT)!r}).returncode)\n",
            "tools/history_replay.py": "import json, os, sqlite3, sys, time\nfrom pathlib import Path\n"
                                       "root = Path.cwd().parents[3]\ntext = (root / 'replay.txt').read_text()\n"
                                       "db = sqlite3.connect(Path(sys.argv[2]) / 'battles.db')\n"
                                       "rows = sorted(r[0] for r in db.execute('SELECT input_hash FROM battles'))\n"
                                       "with open(root / 'replays.txt', 'a') as f:\n    f.write(json.dumps("
                                       "[os.environ.get('GAMELAB_WORK_DIR'), sys.argv[1:], rows]) + '\\n')\n"
                                       "if text == 'hang':\n    time.sleep(60)\nprint(text)\n"
                                       "sys.exit(2 if text.startswith('no history store') else 0)\n"}
WORDS = "made-up words that name a search"
DATE = ["--date", "2026-12-20"]
IDLE = {"load": 0.0, "disk_free": 10**12, "memory_free": None}
SEARCH = ["--decided", WORDS, "--decided-on", "2026-12-20"]
STAGE = ["tools.stage_pngs", "1", "--acct", "nobody", "--min-wins", "99", "--buff-date", "auto@2026-12-20"]
FLOOR = ["tools.raid", "search", *DATE, "--floors", "3"]
RANK = ["tools.frontier", "rank", "--acct", "acctx", "--when", "2026-12-20"]
ROUND = [*RANK, "--lever", "pet:1=+3", "--held-out", "10"]
LEGEND = ["tools.modes", "legend-trial", "x", "--acct", "acctx", *DATE, "--tower", "2", "--from-floor", "3", "--to-floor", "3"]
TEAMS = ["tools.floor_teams", "legend-trial", "x", "--acct", "acctx", *DATE, "--tower", "2", "--floors", "3"]
DURA = ["tools.modes", "dura", "--acct", "acctx", *DATE, "--tower", "2", "--from-floor", "3", "--to-floor", "3"]
CLIMBS = ["tools.score_pool", "check", "--acct", "acctx", *DATE]


def later(root, path):
    """Stamp `path` as written after everything that the runs below `root` did. The clock of WSL is set back now and then,
    so a file written after the end of a run can have a stamp from before it, and would count as the run's."""
    os.utime(path, (pc_remote.clock(root, pc_remote.snapshot(root)),) * 2)


NESTED = "[" * 200_000  # json.loads raises RecursionError, which is no ValueError

# `later(path)` for the script of a run, which has `work`.
LATER = (f"import os, sys\nsys.path.insert(0, {str(ROOT / 'scripts')!r})\nimport pc_remote\n"
         "def later(path): os.utime(path, (pc_remote.clock(work.parent, pc_remote.snapshot(work.parent)),) * 2)\n")


class RunBase(CodeBase):
    def setUp(self):
        super().setUp()
        self.mac = self.repository("mac-runs", RUN_TREE)
        subprocess.run([str(self.uv), "sync", "--locked"], cwd=self.mac, check=True,
                       env={**os.environ, "PATH": f"{self.uv.parent}{os.pathsep}{os.environ['PATH']}"})
        for side in (self.tmp, self.root):
            (side / "afk-work-hotupdate" / "igame").mkdir(parents=True)
            (side / "afk-work-hotupdate" / "igame" / "manifest.json").write_text("{}", encoding="utf-8")
        self.facts = facts = dict(IDLE)
        sent, self.anchors = self.sent, []
        anchors = self.anchors

        class Idle(self.PLACE):
            """The helper's facts with the load, disk and memory of the test machine taken out."""
            def call(self, verb, payload=None, *a, **k):
                sent.append(verb)
                data, download = super().call(verb, payload, *a, **k)
                return ({**data, **facts} if verb == "info" else data), download

            def anchor(self, name, attempt):
                anchors.append((name, attempt))
                return super().anchor(name, attempt)
        self.transport = Idle
        self.pc = Idle(pc.load_config())
        self.assertEqual(self.main("init", transport=Idle)[0], 0)
        self.addCleanup(self.kill_all)

    def kill_all(self):
        for p in self.root.glob("runs/*/attempt-*.json"):
            pid = json.loads(p.read_text(encoding="utf-8")).get("pid")
            if type(pid) is int and pid > 1 and pc_remote.group_size(pid):
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):  # it ended meanwhile (macOS: PermissionError)
                    pass

    def do(self, name, script):
        (self.root / "do").mkdir(exist_ok=True)
        (self.root / "do" / f"{name}.py").write_text(script, encoding="utf-8")

    def pcpy(self, *args):
        return self.main(*args, transport=self.transport)

    def start(self, name, *options, command=("tools.replay_all",)):
        return self.pcpy("start", name, "--tree", str(self.mac), *options, "--", *command)

    def begin(self, name, script="", *options):
        self.do(name, script)
        code, lines = self.start(name, *options)
        self.assertEqual((code, len(lines)), (0, 1), lines)
        return lines[0]

    def wait(self, name, code=0):
        got, lines = self.pcpy("wait", name, "--every", "0.2", "--max", "60")
        self.assertEqual(got, code, lines)
        return lines

    def until(self, test, seconds=30):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, "did not happen")
            time.sleep(0.05)

    def record(self, name, n=1):
        return json.loads((self.root / "runs" / name / f"attempt-{n}.json").read_text(encoding="utf-8"))

    def state(self, name):
        return pc_remote.run_state(self.root / "runs" / name)

    def digests(self):
        return pc.mac_digests(self.mac)

    def give_record(self, stem):
        folder = self.work / "pc-runs" / "records"
        folder.mkdir(parents=True, exist_ok=True)
        row = next((r for r in pc.MODULES if pc.record_stem(r) == stem), None)   # none for `parity`
        key = pc.state_key(pc.row_digests(row, self.digests(), self.mac) if row else self.digests())
        (folder / f"{stem}-{key}.json").write_text("{}", encoding="utf-8")

    def refuse(self, code, *options, name="smoke-1", command=("tools.replay_all",), word=None):
        """A start that ends with `code`, one line, and nothing left: no ticket, no tree, no process."""
        def left():
            return (sorted(str(p) for p in self.root.glob("runs/*")), sorted(self.clone.glob(".claude/worktrees/*")),
                    sorted(self.work.glob("pc-runs/*/ticket.json")), len(self.anchors))
        before = left()
        got, lines = self.start(name, *options, command=command)
        self.assertEqual((got, len(lines)), (code, 1), (command, options, lines))
        self.assertEqual(left(), before)
        if word:
            self.assertIn(word, lines[0])
        return lines[0]


class KillAllTest(unittest.TestCase):
    def test_a_damaged_record_sends_nothing(self):
        """RunBase.kill_all() with mocks: os.killpg(1, SIGKILL) would end every process of the user."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(os, "killpg") as killpg, \
                mock.patch.object(pc_remote, "group_size", return_value=3):
            for n, number in enumerate((1, 0, -1, True, "7", 4242)):
                (Path(tmp) / "runs" / f"smoke-{n}").mkdir(parents=True)
                (Path(tmp) / "runs" / f"smoke-{n}" / "attempt-1.json").write_text(json.dumps({"pid": number}), encoding="utf-8")
            RunBase.kill_all(mock.Mock(root=Path(tmp)))
        self.assertEqual(killpg.mock_calls, [mock.call(4242, signal.SIGKILL)])


class RefusalTest(RunBase):
    """R1 to R13: the exit code, one line, and no ticket, no tree and no process. (R6 is InputsTest.test_r6_...)"""

    def test_r1_a_search_needs_words_and_a_day(self):
        for options in ([], ["--decided", WORDS], ["--decided-on", "2026-12-20"],
                        ["--decided", "yes do it", "--decided-on", "2026-12-20"],
                        ["--decided", WORDS, "--decided-on", "2026-13-20"],
                        ["--decided", WORDS, "--decided-on", "20261220"],
                        ["--decided", WORDS, "--decided-on", "today"]):
            self.refuse(4, *options, command=STAGE, word="(R1)")

    # A finished result of each kind, as the tools write it, and the command line that computes it again.
    PACK = hashlib.sha256(b"{}").hexdigest()[:16]
    SHARED = {"captures": ["/there/streams/cap-a", "C:\\there\\cap-b"], "account": {"uid": 7, "login_ms": 1},
              "pack_hash": PACK, "key": "time", "pets": False}
    RAID_DOC = {"inputs": {**SHARED, "battle": {"kind": "stellar-ascent"}, "seed_list": raid.seed_list(77, 5), "seeds": 5,
                           "size": 3, "ults": "auto",
                           "raid": {"date": "2026-12-20", "floor": 3, "group": 900, "pool": [1, 2, 3, 4], "screen": 12,
                                    "link_screen": 1, "top": 8, "place_max": 1000, "final": 8}},
                "stages": {"900": {"ranking": [{"team": [1, 2, 3], "wins": 5}],
                                   "artifacts": [{"ranking": [{"artifact": 50}, {"artifact": 51}, {"artifact": 52}]}]}}}
    RAID_RUN = ["search", "x/cap-a", "x/cap-b", *DATE, "--floors", "3", "--acct", "nobody", "--pool", "1,2,3,4",
                "--artifacts", "51,52"]
    STAGE_DOC = {"inputs": {**SHARED, "stages": [700], "ults": "backstage", "seeds": 3, "phase1_seeds": 1, "top": 3,
                            "size": 5, "place": 1, "place_search": "squares", "place_when": "needed", "effort": "quick",
                            "fit_minutes": None, "place_top": 2, "place_moves": 20, "pet_search": "squares", "pet_top": 2,
                            "artifacts": None, "extra": 0, "seed_list": [77, 5, 6], "what_if": [], "regular_line": True,
                            "records": {"from": "records", "max": 3}, "buff": {"mode": "none"}, "template_hash": "t",
                            "cost": {}},
                 "stages": {"700": {"rule": 9, "ranking": [{"team": [1, 2, 3, 4, 5], "wins": 3}]}}}
    SETTINGS = ["--acct", "nobody", "--effort", "quick", "--top", "3", "--lower-formations", "off", "--ended-hires", "none"]
    DAY = ["--buff-date", "auto@2026-12-20"]
    STAGE_RUN = ["700", *SETTINGS, *DAY, "--min-wins", "99", "--captures", "x/cap-b", "x/cap-a"]
    LINEUP_RUN = ["x/cap-a", "x/cap-b", "--stage", "700", *SETTINGS, *DAY]

    def finished(self, doc, name="unit.json"):
        self.work.joinpath("keys").mkdir(exist_ok=True)
        (self.work / "keys" / "nobody.uid").write_text("7", encoding="ascii")
        (self.work / "lineup").mkdir(exist_ok=True)
        mine = self.work / "lineup" / name
        mine.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        return mine

    def test_r1_an_overlap_canary_runs_under_the_standing_decision(self):
        mine = self.finished(self.RAID_DOC)
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        overlap, command = ["--canary", f"overlap={mine}"], ["tools.raid", *self.RAID_RUN]
        here = mock.patch.object(pc, "ROOT", self.mac)  # this script's checkout is the tree that is sent
        here.start()
        self.addCleanup(here.stop)
        self.refuse(6, *overlap, command=command, word="no parity record")
        self.give_record("parity")
        for name, options, words in (("smoke-1", [], list(pc.OVERLAP_DECIDED)), ("smoke-2", SEARCH, [WORDS, "2026-12-20"])):
            code, lines = self.start(name, *overlap, *options, command=command)
            self.assertEqual(code, 0, lines)
            for folder in (self.root / "runs", self.work / "pc-runs"):
                ticket = json.loads((folder / name / "ticket.json").read_text(encoding="utf-8"))
                self.assertEqual([ticket["decided"], ticket["decided_on"]], words)
            self.wait(name)
        self.assertIn("smoke-1: search; decided any day: standing decision: overlap canaries need no words (R1);",
                      self.pcpy("runs")[1][0])

    def test_r1_the_tree_has_other_defaults_than_this_checkout(self):
        mine = self.finished(self.RAID_DOC)
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        self.give_record("parity")
        overlap, command = ["--canary", f"overlap={mine}"], ["tools.raid", *self.RAID_RUN]
        shutil.copytree(self.mac, self.tmp / "checkout", symlinks=True)
        with mock.patch.object(pc, "ROOT", self.tmp / "checkout"):
            file = self.mac / "tools" / "raid.py"
            self.commit(self.mac, {"tools/raid.py": "TOP = 999\n" + file.read_text(encoding="utf-8")})
            line = self.refuse(4, *overlap, command=command, word="(R1)")
            self.assertIn("this run: tools/raid.py of the tree differ from this checkout", line)
            self.assertNotIn("receive", self.sent)
            code, lines = self.start("smoke-1", *overlap, *SEARCH, command=command)  # with the words
            self.assertEqual(code, 0, lines)
            self.wait("smoke-1")
        for rel in pc.DEFAULTS_FROM:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_r1_what_the_standing_decision_does_not_cover(self):
        mine = self.finished(self.RAID_DOC)
        self.give_record("parity")
        self.refuse(4, "--canary", "spool", command=STAGE, word="(R1)")
        self.refuse(4, "--unchecked", command=STAGE, word="(R1)")
        overlap, command = ["--canary", f"overlap={mine}"], ["tools.raid", *self.RAID_RUN]
        self.refuse(4, *overlap, "--unchecked", command=command, word="(R1)")
        for half in (["--decided", WORDS], ["--decided-on", "2026-12-20"], ["--decided", "", "--decided-on", ""]):
            self.refuse(4, *overlap, *half, command=command, word="(R1)")
        many = [STAGE[0], *STAGE[2:], *map(str, range(1, 301))]
        self.refuse(4, "--canary", f"overlap={mine}", command=many, word="a canary is one unit: tools.stage_pngs STAGE")
        self.refuse(4, *SEARCH, "--canary", "spool", command=many, word="(R2)")
        self.sent.clear()
        for doc, more, why in (({"unrelated": 1}, [], "FILE is not a result of tools.raid"), ("{", [], "FILE is not JSON"),
                               ("[]", [], "FILE is not a result"), (self.STAGE_DOC, [], "FILE is not a result"),
                               (self.RAID_DOC, ["--top", "999"], "run: --top. It needs --decided"),
                               (self.RAID_DOC, ["--pool-size", "60"], "--pool-size: no rule for it")):
            self.finished(doc)
            self.assertIn(why, self.refuse(4, *overlap, command=[*command, *more], word="(R1)"))
        self.assertEqual(self.sent, [])  # nothing was asked of the PC, nor sent

    def judged(self, module, run, doc, change=None, **swap):
        """not_covered() of `run` with the values of `swap` put in, against `doc` after `change` was done to a copy."""
        doc = json.loads(json.dumps(doc))
        if change:
            change(doc)
        run = list(run)
        for option, value in swap.items():
            option = f"--{option.replace('_', '-')}"
            if option not in run:
                run += [option, value]
            elif value is None:
                del run[run.index(option):run.index(option) + 2]
            else:
                run[run.index(option) + 1] = value
        return "; ".join(pc.not_covered(module, run, self.finished(doc), self.PACK))

    def test_an_overlap_of_a_stage(self):
        for module, run in (("tools.stage_pngs", self.STAGE_RUN), ("tools.lineup", self.LINEUP_RUN)):
            def judged(change=None, module=module, run=run, **swap):
                return self.judged(module, run, self.STAGE_DOC, change, **swap)
            self.assertEqual(judged(), "")
            self.assertEqual(judged(workers="4", history="off", seeds="3", seed_max="3", extra="0"), "")
            for option, value in (("extra", "5"), ("seeds", "30"), ("top", "20"), ("top", None), ("pet_top", "9"),
                                  ("phase1_seeds", "3"), ("place_moves", "500"), ("artifacts", "5"), ("size", "4"),
                                  ("pool", "1,2,3,4,5"), ("score", "damage"), ("seed_from", "none"), ("seed_max", "9"),
                                  ("ults", "auto")):
                self.assertIn(f"--{option.replace('_', '-')}", judged(**{option: value}), (module, option))
            for effort in ("thorough", "standard", None, "unknown"):
                self.assertIn("effort", judged(effort=effort), effort)
            self.assertIn("the account", judged(acct="other"))
            self.assertIn("the account: name it", judged(acct=None))
            for option in ("what_if", "account", "account_from", "new_option", "flip"):
                self.assertIn(f"--{option.replace('_', '-')}: no rule for it", judged(**{option: "x"}))
            for path, value, why in ((("inputs", "buff", "mode"), "computed", "--buff-date"),
                                     (("inputs", "stages"), [701], "the stage or battle"),
                                     (("inputs", "pack_hash"), "other", "the pack"), (("stages",), {}, "no finished"),
                                     (("inputs", "captures"), ["cap-a"], "the captures"),
                                     (("inputs", "new"), 1, "the input new: no rule"),
                                     (("inputs", "what_if"), [{}], "what-if"), (("inputs", "battle"), {}, "not a result"),
                                     (("stages", "700", "ranking"), [], "no finished")):
                def change(doc, path=path, value=value):
                    for key in path[:-1]:
                        doc = doc[key]
                    doc[path[-1]] = value
                self.assertIn(why, judged(change), path)
            for field in self.STAGE_DOC["inputs"]:  # a file from before a setting was written down
                off = judged(lambda doc, field=field: doc["inputs"].pop(field))
                known = field in ("key", "pets", "effort", "fit_minutes", "seed_list", "template_hash", "cost")
                self.assertEqual(off == "", known, (field, off))
        other = ["701", *self.STAGE_RUN[1:]]
        self.assertIn("the stage or battle", self.judged("tools.stage_pngs", other, self.STAGE_DOC))
        run = self.STAGE_RUN[:self.STAGE_RUN.index("--captures")]
        self.assertEqual(self.judged("tools.stage_pngs", run, self.STAGE_DOC), "the captures: name them")
        self.assertIn("--top is there twice", self.judged("tools.stage_pngs", [*self.STAGE_RUN, "--top=9"], self.STAGE_DOC))

    def test_an_overlap_reads_no_formations_of_lower_stages(self):
        """OPT-82: they come from the history store, which is another one on each machine."""
        for module, run in (("tools.stage_pngs", self.STAGE_RUN), ("tools.lineup", self.LINEUP_RUN)):
            def judged(change=None, module=module, run=run, **swap):
                return self.judged(module, run, self.STAGE_DOC, change, **swap)
            self.assertEqual(judged(), "")
            for value in ("on", None):
                self.assertEqual(judged(lower_formations=value), "--lower-formations: give off, the history store of the other machine is another")
            for won in (0, 1):
                off = judged(lambda doc, won=won: doc["stages"]["700"].update(lower={"formations": 4, "tried": 4, "won": won}))
                self.assertEqual(off, "FILE tried formations of lower stages: make it again with --lower-formations off")
            for option, field in (("place_when", "always"), ("place", 0), ("place_search", "swap"), ("place_search", "all")):
                def never(doc, option=option, field=field):  # no such formation is played there, nor a record's without squares
                    doc["inputs"][option] = field
                    if option != "place_when":
                        del doc["inputs"]["records"]
                self.assertEqual(judged(never, lower_formations=None, **{option: str(field)}), "", (option, field))

    def test_an_overlap_judges_the_hires_as_file_has_them(self):
        """OPT-82: FILE was made with the clock of its day, the run judges a date from 00:00, so a hire can end between the two."""
        for module, run in (("tools.stage_pngs", self.STAGE_RUN), ("tools.lineup", self.LINEUP_RUN)):
            def judged(ended=None, module=module, run=run, **swap):
                return self.judged(module, run, self.STAGE_DOC, lambda doc: ended and doc["inputs"].update(ended_hires=ended), **swap)
            self.assertEqual((judged(), judged([3, 7], ended_hires="3,7")), ("", ""))
            for ended, given in ((None, None), (None, "3"), ([3, 7], None), ([3, 7], "none"), ([3, 7], "3"), (3, "3")):
                self.assertIn("--ended-hires: give", judged(ended, ended_hires=given), (ended, given))
            always = lambda doc: doc["inputs"].update(place_when="always")  # noqa: E731  the hires decide nothing there
            self.assertEqual(self.judged(module, run, self.STAGE_DOC, always, place_when="always", ended_hires=None), "")

    def test_an_overlap_of_a_search_with_an_order_and_a_budget(self):
        """SIM-23: the order, the budget and the engine of a file are compared, and a search of a part of the teams stands only for a run
        that asks for one."""
        from gamelab.learn import budget
        from tools import lineup
        for module, run in (("tools.stage_pngs", self.STAGE_RUN), ("tools.lineup", self.LINEUP_RUN)):
            def judged(change=None, module=module, run=run, inputs=(), played=20, full=None, **swap):
                def both(doc):
                    doc["inputs"].update(inputs)
                    doc["stages"]["700"]["searched"] = {"played": played, "of": 56}
                    (change or (lambda doc: None))(doc)
                return self.judged(module, run, self.STAGE_DOC, both, **swap)
            some = {"search_order": budget.label("speed"), "search_budget": 20}
            asked = {"search_order": "speed", "search_budget": "20"}
            self.assertEqual(judged(inputs=some, **asked), "")
            self.assertEqual(judged(inputs=some, **asked, search_further="on"), "")
            self.assertEqual(judged(inputs=some, played=56, **asked), "")
            self.assertIn("--search-budget", judged(inputs=some, search_order="speed", search_budget="30"))
            self.assertIn("--search-further", judged(inputs=some, **asked, search_further="off"))
            self.assertIn("--search-order", judged(inputs=some, search_order="simple", search_budget="20"))
            self.assertIn("--search-order", judged(inputs=some, search_order="no/such/file", search_budget="20"))
            whole = judged(inputs=some, search_order="speed")
            self.assertIn("--search-budget", whole)
            self.assertIn("FILE is a search of 20 of 56 teams, and the run is one of all", whole)
            self.assertIn("20 of 56 teams", judged())  # a file that does not even name its budget
            self.assertEqual(judged(inputs={"search_order": budget.label("speed")}, played=56, search_order="speed"), "")

            def in_part(doc):
                doc["partial"], doc["stages"] = doc["stages"], {}
            self.assertIn("no finished result", judged(in_part, inputs=some, **asked))
            with mock.patch.object(lineup.luajit, "stamp", return_value={"engine": "luajit x"}):
                self.assertEqual(judged(inputs={"engine": "luajit x", "confirmed": {"battles": 5}}, played=56), "")
                self.assertIn("the engine", judged(played=56))
            self.assertIn("the engine", judged(inputs={"engine": "luajit x"}, played=56))

    def test_an_overlap_of_a_battle(self):
        run = ["x/cap-a", "x/cap-b", "--battle", "700:9", "--battle-kind", "k", "--ults", "backstage", *self.SETTINGS]
        doc = json.loads(json.dumps(self.STAGE_DOC))
        doc["inputs"]["battle"] = {"kind": "k", "std_level": 0, "mode": 20}
        del doc["inputs"]["records"]
        self.assertEqual(self.judged("tools.lineup", run, doc), "")
        for option, value, why in (("battle", "700", "the rule"), ("battle", "701:9", "the stage or battle"),
                                   ("battle_kind", "other", "--battle-kind"), ("std_level", "7", "--std-level"),
                                   ("battle_field", "2", "--battle-field"), ("ults", None, "--ults: name it")):
            self.assertIn(why, self.judged("tools.lineup", run, doc, **{option: value}))
        self.assertIn("not a result", self.judged("tools.lineup", run, self.STAGE_DOC))
        for bad in ("700:9:1", "700:", ":9", "700:x", "x"):
            self.assertIn("--battle: not GROUP or GROUP:RULE", self.judged("tools.lineup", run, doc, battle=bad), bad)
        mine = self.finished(doc)
        self.refuse(4, "--canary", f"overlap={mine}", word="--battle: not GROUP or GROUP:RULE",
                    command=["tools.lineup", *run[:3], "700:9:1", *run[4:]])

    def test_an_overlap_of_a_value_score(self):
        """OPT-76: each value score places always, and a file of one score covers no run of another."""
        run = ["x/cap-a", "x/cap-b", "--battle", "700:9", "--battle-kind", "k", "--ults", "backstage", *self.SETTINGS]
        scores = ("damage", "kills", "survival")
        for score in scores:
            doc = json.loads(json.dumps(self.STAGE_DOC))
            doc["inputs"].update(battle={"kind": "k", "std_level": 0, "mode": 20}, score=score, place_when="always")
            del doc["inputs"]["records"]
            for asked in scores:
                off = self.judged("tools.lineup", run, doc, score=asked)
                self.assertEqual(off, "" if asked == score else "--score", (score, asked))
            self.assertIn("--score", self.judged("tools.lineup", run, doc))  # the default, wins
            needed = json.loads(json.dumps(doc))
            needed["inputs"]["place_when"] = "needed"
            self.assertEqual(self.judged("tools.lineup", run, needed, score=score), "--place-when (of the effort)")

    def test_an_overlap_of_a_floor(self):
        def judged(change=None, **swap):
            return self.judged("tools.raid", self.RAID_RUN, self.RAID_DOC, change, **swap)
        self.assertEqual((judged(), judged(seeds="5", out_dir="d", top="8")), ("", ""))
        for option, value in (("floors", "4"), ("date", "2026-12-21"), ("seeds", "50"), ("top", "9"), ("screen", "48"),
                              ("link_screen", "2"), ("place_max", "9999"), ("final", "9"), ("pool", "1,2,3"),
                              ("pool", None), ("artifacts", None), ("artifacts", "none"), ("artifacts", "51,52,53")):
            self.assertIn(f"--{option.replace('_', '-')}", judged(**{option: value}), (option, value))
        for option in ("with", "seed", "account_from"):
            self.assertIn("no rule for it", judged(**{option: "1"}))
        self.assertIn("the seeds of FILE", judged(lambda doc: doc["inputs"].update(seed_list=[77, 2, 3, 4, 5])))
        self.assertIn("--link-screen: not in FILE", judged(lambda doc: doc["inputs"]["raid"].pop("link_screen")))

    def test_r2_a_canary_is_one_unit(self):
        rest, day = STAGE[2:], ["--buff-date", "auto@2026-12-20"]
        one = {"tools.stage_pngs": (["5", *rest], ["5", *rest, "--captures", "a", "b"]),
               "tools.lineup": (["x", "--stage", "5", *day], ["x", "--stage=5", *day], ["x", *day, "--stage", "5"],
                                ["x", "--battle", "g1"], ["x", "--battle=g1", "--battle-kind", "k"]),
               "tools.raid": (["search", "x", *DATE, "--floors", "3"], ["search", *DATE, "--floors=3"])}
        more = {"tools.stage_pngs": (["5", "6", *rest], [*rest, "5"], rest, ["5x", *rest], ["5", "-6", *rest]),
                "tools.lineup": (["x", "--stage", "5", "6", *day], ["x", "--stage=5", "6", *day],
                                 ["x", "--stage", "5", "--stage", "6", *day], ["x", "--stage", "5", "--stage=6", *day],
                                 ["x", "--battle", "g1", "--battle", "g2"], ["x", "--battle", "g1", "g2"],
                                 ["x", "--stage", "5", "--battle", "g1"], ["x", "--stage", "5x", *day], ["x", *day],
                                 ["x", *day, "--stage"], ["x", "--stage", *day]),
                "tools.raid": (["search", *DATE, "--floors", "3-4"], ["search", *DATE], ["search", *DATE, "--floors"],
                               ["search", *DATE, "--floors", "3", "--floors", "4"])}
        for module in one:
            for arguments in one[module]:
                self.assertIsNone(pc.one_unit(module, arguments), arguments)
            for arguments in more[module]:
                self.assertIsNotNone(pc.one_unit(module, arguments), arguments)
        for module, arguments in (("tools.stage_pngs", ["5", "6", *rest]), ("tools.raid", more["tools.raid"][0]),
                                  ("tools.lineup", ["x", "--stage", "5", "--stage", "6", *day])):
            how = "overlap=x" if module == "tools.raid" else "spool"
            with self.assertRaisesRegex(pc.PcError, r"a canary is one unit: .* \(R2\)") as e:
                pc.module_kind(module, arguments, how)
            self.assertEqual(e.exception.code, 4)
            self.assertEqual(pc.module_kind(module, arguments, None), "search")  # a batch
        for short in ("--floor", "--stag"):
            with self.assertRaisesRegex(pc.PcError, "write options in full"):
                pc.module_kind("tools.raid", ["search", *DATE, short, "3"], None)

    def test_a_stage_after_an_option_does_not_parse(self):
        """The parser of tools.stage_pngs: one positional list, then options."""
        ap = argparse.ArgumentParser()
        ap.add_argument("stages", type=int, nargs="+")
        ap.add_argument("--acct")
        ap.add_argument("--rerun", action="store_true")
        self.assertEqual(ap.parse_args(["5", "--acct", "x"]).stages, [5])
        for arguments in (["5", "--acct", "x", "6"], ["5", "--rerun", "6"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                ap.parse_args(arguments)

    def test_r2_only_what_the_table_allows(self):
        dated = ["--buff-date", "auto@2026-12-20"]
        for order in (["--search-order", "speed"], ["--search-order=simple"]):  # the store is not there
            self.refuse(4, *SEARCH, command=[*STAGE, *order, "--search-budget", "20"], word="tools.learn order")
        self.refuse(4, *SEARCH, command=[*STAGE, "--search-ord", "speed"], word="(R2)")
        self.assertTrue(pc_remote.in_scope("afk-work/learn/orders/ab.json", pc.SIM_INPUTS))
        for command in (["tools.nothing"], ["scripts/pr_gate.py"], ["tools.fetch_records"],
                        ["tools.replay_all", "--work", "x"], ["tools.raid", "play"], ["tools.raid"],
                        ["tools.raid", "--plan", "search"],
                        ["tools.stage_pngs", "--acct", "nobody", "--plan", "1"],
                        ["tools.stage_pngs", "--acct", "nobody", "--min-wins", "3", *dated, "1"],
                        ["tools.stage_pngs", "--acct", "nobody", "--min-wins=99", "--min-wins=1", *dated, "1"],
                        ["tools.stage_pngs", "--acct", "nobody", *dated, "1"],
                        ["tools.stage_pngs", "--plan", *dated, "1"],
                        ["tools.stage_pngs", "--acct", "nobody", "--plan", "--buff-date", "now", "1"],
                        ["tools.stage_pngs", "--acct", "nobody", "--plan", "--buff-date=auto", "1"],
                        ["tools.stage_pngs", "--acct", "nobody", "--plan", *dated, "--buff-d", "now", "1"],
                        ["tools.lineup", "x", "--stage", "1"], ["tools.lineup", "x", "--stage", "1", "--buff-date"]):
            self.refuse(4, *SEARCH, command=command, word="(R2)")
        for canary in ("spool", "overlap", "overlap=", "other"):
            self.refuse(4, *SEARCH, "--canary", canary, command=["tools.raid", "search", "x"], word="(R2)")

    def test_replay_all_takes_one_option(self):
        for bad in (["--streams"], ["--streams", "gate"], ["--streams", "records", "x"], ["--streams=records"], ["records"],
                    ["--streams", "records", "--streams", "records"], ["--stream", "records"]):
            self.refuse(4, command=["tools.replay_all", *bad], word="(R2)")
        self.do("smoke-1", "print(sys.argv[1:])")
        self.assertEqual(self.start("smoke-1", command=["tools.replay_all", "--streams", "records"])[0], 0)
        self.assertIn("  ['--streams', 'records']", self.wait("smoke-1"))

    def test_r2_the_buff_date_is_the_tools_own_rule(self):
        bad = [["--buff-date", v] for v in ("2026-03-14", "now", "template", "auto@", "auto@now", "auto@1700000000",
                                            "auto@2026-13-01", "AUTO@2026-03-14", "1700000000", "")]
        good = ["--buff-date", "auto@2026-03-14"]
        for more in (*bad, ["--buff-date", "auto"], ["--buff-date=2026-03-14"], ["--buff-date"], [],
                     [*good, "--buff-date", "2026-03-14"]):
            for module in (["tools.stage_pngs", "--acct", "nobody", "--min-wins", "99", "1"],
                           ["tools.lineup", "x", "--stage", "1"], ["tools.lineup", "x", "--stage", "1", "--plan"]):
                self.refuse(4, *SEARCH, command=[*module, *more], word=(
                    f"{module[0]} needs --buff-date auto@YYYY-MM-DD: the tool's own rule for each line on a fixed day (a "
                    "plain date forces the daily buff on regular lines too) (R2)"))
        self.give_record("parity")
        for n, date in enumerate((good, ["--buff-date=auto@2026-03-14"])):
            for kind, more in (("search", []), ("check", ["--plan"])):
                name = f"{kind}-{n}"
                options = ["--unchecked", *SEARCH] if kind == "search" else []
                self.assertEqual(self.start(name, *options, command=["tools.lineup", "x", "--stage", "1", *date, *more])[0], 0)
                self.wait(name)

    def test_r3_no_argument_leads_out(self):
        for argument in (["--out-dir", "/x"], ["--out-dir", "~/x"], ["--out-dir=/x"], ["--captures", "../../../x"],
                         ["../run-other/x"], ["../../../../afk-game/x"], ["../../../../../x"],
                         ["../afk-work/../../x"], ["../afk-work/captures/streams/a"]):
            self.refuse(4, *SEARCH, command=["tools.raid", "search", *DATE, *argument], word="(R3)")
        for pattern in ("/x/*", "../x", "elsewhere/*", "afk-work/../x"):
            self.refuse(4, "--adopt", pattern, word="(R3)")

    def test_r4_a_name_is_used_once(self):
        for name in ("ab", "Smoke", "a b", "../x", "x" * 42, "records", "-x"[1:]):
            self.refuse(4, name=name, word="(R4)")
        (self.work / "pc-runs" / "on-the-mac").mkdir(parents=True)
        self.refuse(4, name="on-the-mac", word="(R4)")
        (self.root / "runs" / "by-hand").mkdir()  # not a run of ours, and not to be written into
        self.refuse(4, name="by-hand")
        self.begin("smoke-1")
        self.wait("smoke-1")
        self.refuse(4, word="(R4)")

    def test_r5_one_run_at_a_time(self):
        self.begin("first", "import time; time.sleep(60)")
        self.refuse(5, word="--after first")
        self.refuse(5, "--after", "unknown", word="(R5)")
        self.assertEqual(self.begin("second", "", "--after", "first"), "second: attempt 1 queued behind first")
        self.refuse(5, "--after", "first", word="--after second")
        with self.assertRaises(pc.PcError) as e:  # the PC refuses by itself too
            self.pc.call("prepare", ticket={"name": "third", "after": None})
        self.assertEqual(e.exception.code, 5)

    def test_r7_a_busy_pc(self):
        self.facts["load"] = 8.5
        self.refuse(5, word="load 8.5 (R7;")
        self.do("smoke-1", "")
        self.assertEqual(self.start("smoke-1", "--busy-ok")[0], 0)

    def test_r8_the_tree_is_the_commit(self):
        (self.mac / "new.txt").write_text("x", encoding="utf-8")
        self.refuse(6, word="not committed")
        self.commit(self.mac, {})
        real = pc.mac_digests

        def moved(top):
            self.commit(self.mac, {"moved.txt": "x"})
            return real(top)
        with mock.patch.object(pc, "mac_digests", moved):
            self.refuse(6, word="(R8)")

    def test_r9_the_run_tree_is_not_usable(self):
        self.write_uv(python="exit 1")
        self.refuse(6, word="cannot be imported")
        self.write_uv()
        real = pc.mac_digests
        with mock.patch.object(pc, "mac_digests", lambda top: {**real(top), "engine": "another"}):
            self.refuse(6, word="engine")

    def test_r10_inputs_out_of_step(self):
        (self.work / "modes").mkdir()
        (self.work / "modes" / "a").write_text("a", encoding="utf-8")
        self.refuse(6, word="1 to send (0.0 MB), 0 pc-only (R10; scripts/pc.py inputs --push)")
        (self.root / "afk-work" / "modes").mkdir()
        (self.root / "afk-work" / "modes" / "old").write_text("o", encoding="utf-8")
        self.refuse(6, "--needs", "afk-work/opt-9", word=", 1 pc-only (R10; scripts/pc.py inputs --push --prune "
                                                         "--needs afk-work/opt-9)")

    def test_r10_a_file_that_only_the_pc_has(self):
        for side in (self.root, self.tmp):
            (side / "afk-work" / "modes").mkdir()
            (side / "afk-work" / "modes" / "a").write_text("a", encoding="utf-8")
        old = self.root / "afk-work" / "modes" / "old"
        old.write_text("o", encoding="utf-8")
        (self.root / "afk-work" / "other").write_text("o", encoding="utf-8")  # in no scope
        self.assertEqual(self.refuse(6), "start: inputs: 2 of 2 files in step, 1 pc-only "
                                         "(R10; scripts/pc.py inputs --prune)")
        self.assertNotIn("prepare", self.sent)
        self.assertEqual(self.pcpy("inputs", "--prune")[0], 0)
        self.assertFalse(old.exists())
        self.begin("smoke-1")
        self.assertTrue((self.root / "afk-work" / "other").exists())

    def test_r10_what_a_run_of_the_chain_wrote(self):
        self.begin("first", "import time\n(work / 'modes').mkdir()\n(work / 'modes' / 'new').write_text('n')\n"
                            "while not (work / 'go').exists(): time.sleep(0.05)")
        self.until((self.root / "afk-work" / "modes" / "new").exists)
        self.begin("second", "", "--after", "first")
        (self.root / "afk-work" / "go").touch()
        self.wait("second")
        self.begin("third")  # both ended, neither is fetched

    def test_r10_the_pcs_own_files_hold_nothing(self):
        far = self.root / "afk-work" / "modes"
        for side in (self.root, self.tmp):
            (side / "afk-work" / "modes").mkdir()
            (side / "afk-work" / "modes" / "a").write_text("a", encoding="utf-8")
        (far / "run_cost").mkdir()
        own = [far / "a.lock", far / "run_cost" / "rates.json"]
        for path in own:
            path.write_text("{}", encoding="utf-8")
        self.assertEqual(self.pcpy("inputs"), (0, ["inputs: 2 of 2 files in step, 0 pc-only"]))
        self.assertEqual(self.pcpy("inputs", "--prune")[1][0], "pruned: 0 files")
        (far / "half.json").write_text("{", encoding="utf-8")
        (self.root / "afk-work" / "keys").mkdir()
        (self.root / "afk-work" / "keys" / "one.uid").write_text("1", encoding="utf-8")
        self.refuse(6, word=", 2 pc-only (R10; scripts/pc.py inputs --prune)")
        self.assertEqual(self.pcpy("inputs", "--prune")[1][0], "pruned: 2 files, now in trash/1")
        self.begin("smoke-1")
        self.assertTrue(all(path.exists() for path in own))

    AWAY = ("1 links of the scope lead outside the work folders, to what never travels or in a loop: a run here reads "
            "through them, the PC cannot (R10; the log names them)")

    def test_r10_links_to_what_never_travels(self):
        """A folder that never travels, a folder below it, the keys, a file of either, and a file with such a name."""
        streams = self.work / "captures" / "streams"
        for folder in (streams, self.work / "env7" / "deep", self.work / "keys", self.work / "modes"):
            folder.mkdir(parents=True, exist_ok=True)
        for name in ("env7/deep/private-a", "keys/private-b.password", "keys/private-c.uid", "modes/x.db"):
            (self.work / name).write_text("x", encoding="utf-8")
        (self.tmp / "afk-work-hotupdate" / "keys").symlink_to("../afk-work/keys")  # as in the real work folder
        (streams / "gone").symlink_to("../../env7/not-there")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        for to in ("env7", "env7/deep", "keys", "env7/deep/private-a", "keys/private-b.password", "modes/x.db"):
            (streams / "newest").symlink_to(f"../../{to}")
            line = self.refuse(6, word=self.AWAY)
            log = (self.work / "logs" / re.search(r"logs/(pc-\S+\.log)", line)[1]).read_text(encoding="utf-8")
            self.assertIn("afk-work/captures/streams/newest: points to what never travels\n", log)
            self.assertNotIn("private", line + log)
            self.assertEqual(self.pcpy("inputs")[1][0][:19], "left out: 2 links; ")
            (streams / "newest").unlink()
        self.begin("smoke-1")  # the keys link of the hot-update folder, and one that nobody can follow

    def test_r10_links_that_a_run_here_reads_through(self):
        streams = self.work / "captures" / "streams"
        streams.mkdir(parents=True)
        (self.tmp / "beside").mkdir()
        (streams / "gone").symlink_to("not-there")
        (self.work / "igame-x").mkdir()
        (self.work / "igame-x" / "a").write_text("a", encoding="utf-8")
        (self.tmp / "afk-work-hotupdate" / "lineup").symlink_to("../afk-work/igame-x")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        for to in ("../../../beside", "../streams"):
            (streams / "newest").symlink_to(to)
            line = self.refuse(6, word=self.AWAY)
            self.assertRegex(line, r"; log: logs/pc-")
            self.assertIn("afk-work/captures/streams/newest: ", self.logs())
            self.assertNotIn("prepare", self.sent)
            code, lines = self.pcpy("inputs")
            self.assertEqual((code, lines[0][:19]), (0, "left out: 2 links; "))
            (streams / "newest").unlink()
        self.begin("smoke-1")  # one that nobody can follow, and one into the other work folder

    def test_r11_marker_disk_and_memory(self):
        for fact, word in (({"spool_only": False}, "SPOOL_ONLY"), ({"disk_free": 19 * 10**9}, "disk"),
                           ({"memory_free": 11 * 10**9}, "memory")):
            self.facts.update(fact)
            self.assertIn("(R11)", self.refuse(6, word=word))
            self.facts.clear()
            self.facts.update(IDLE)
        (self.root / "afk-work" / "history" / "SPOOL_ONLY").unlink()
        self.refuse(6, word="SPOOL_ONLY")

    def test_r12_no_key_file_in_the_commit(self):
        self.commit(self.mac, {"notes/sign.key": "x"})
        self.refuse(4, word="(R12)")
        self.assertNotIn("receive", self.sent)

    def test_r12_no_key_file_in_an_earlier_commit(self):
        self.commit(self.mac, {"notes/sign.key": "x"})
        self.git(self.mac, "rm", "-q", "notes/sign.key")
        self.commit(self.mac, {"docs/a.md": "b"})
        self.refuse(4, word="an earlier commit that the PC has not holds 1 files that may not go to the PC (R12)")
        self.assertNotIn("receive", self.sent)

    def test_r13_a_search_needs_its_records(self):
        self.refuse(6, *SEARCH, command=STAGE, word="no parity record")
        self.refuse(6, *SEARCH, "--unchecked", command=STAGE, word="no parity record")
        self.give_record("parity")
        self.refuse(6, *SEARCH, command=STAGE, word="no canary record")
        self.give_record("tools.raid")
        self.refuse(6, *SEARCH, command=STAGE, word="no canary record")
        self.commit(self.mac, {"uv.lock": "lock 2\n"})
        self.refuse(6, *SEARCH, "--unchecked", command=STAGE, word="no parity record")

    # What a dry start may write on the PC, as `look` and `inputs` do: the helper, the comparison's cache, and a run that is
    # dead already, marked so, with its half-written result set aside.
    BOOKKEEPING = (r"staging/helper-[0-9a-f]{12}\.py", r"staging/manifest-cache\.json",
                   r"runs/dead/attempt-1\.json|runs/dead/broken/afk-work/modes/half\.json|afk-work/modes/half\.json")

    def everything(self, folder):
        """{path: (stamp, bytes)} of every file, folder and link below `folder`."""
        return {p.relative_to(folder).as_posix(): (None, None) if p.is_dir() else (p.lstat().st_mtime_ns, p.read_bytes())
                for p in folder.rglob("*")}

    def dry(self, *options, code=0, name="dry-1"):
        """A dry start: its lines, and the paths that it changed on the PC."""
        far, runs = self.everything(self.root), self.everything(self.work / "pc-runs")
        self.sent.clear()
        got, lines = self.start(name, "--dry", *SEARCH, *options, command=STAGE)
        self.assertEqual(got, code, lines)
        self.assertEqual(self.everything(self.work / "pc-runs"), runs)
        self.assertLessEqual(set(self.sent), {"runs", "look", "info", "compare"})
        now = self.everything(self.root)
        return lines, sorted(k for k in far.keys() | now.keys() if far.get(k) != now.get(k)
                             and (far.get(k) or now.get(k)) != (None, None))

    def test_a_dry_start_only_keeps_books(self):
        for side in (self.work, self.root / "afk-work"):
            (side / "modes").mkdir(parents=True, exist_ok=True)
        (self.work / "modes" / "a.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        passed = ["dry: dry-1 passed every check of a start; no run, ticket, code or input was sent"]
        self.assertEqual(self.dry(code=6)[0], self.start("dry-1", *SEARCH, command=STAGE)[1])  # refused as a real start is
        self.assertIn("no parity record", self.dry(code=6)[0][0])
        self.give_record("parity")
        self.give_record("tools.stage_pngs")
        self.assertEqual(self.dry(), (passed, []))
        for helper in self.root.glob("staging/helper-*.py"):
            helper.unlink()
        os.utime(self.root / "afk-work" / "modes" / "a.json", (1, 1))
        lines, changed = self.dry()
        self.assertEqual((lines, len(changed)), (passed, 2))
        self.begin("dead", "(work / 'modes' / 'half.json').write_text('{')\nimport time; time.sleep(60)")
        self.until((self.root / "afk-work" / "modes" / "half.json").exists)
        os.killpg(self.record("dead")["pid"], signal.SIGKILL)
        self.until(lambda: self.state("dead") == "died")
        lines, more = self.dry()
        self.assertEqual((lines, len(more)), (passed, 3))
        for kind in self.BOOKKEEPING:  # each of the three was seen, and nothing else
            self.assertTrue(any(re.fullmatch(kind, path) for path in changed + more), kind)
        self.assertEqual([p for p in changed + more if not re.fullmatch("|".join(self.BOOKKEEPING), p)], [])
        self.assertEqual(self.dry(), (passed, []))
        self.assertEqual((sorted(self.root.glob("runs/dry-1*")), len(self.anchors)), ([], 1))

    def test_a_dry_start_leaves_a_live_run_alone(self):
        self.give_record("parity")
        self.give_record("tools.stage_pngs")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        self.begin("first", "(work / 'modes').mkdir(exist_ok=True)\n(work / 'modes' / 'new.json').write_text('{')\n"
                            "import time; time.sleep(60)")
        self.until((self.root / "afk-work" / "modes" / "new.json").exists)
        for options, code, word in (([], 5, "--after first puts this run behind it (R5)"),
                                    (["--after", "first"], 0, "dry: dry-1 passed every check")):
            lines, changed = self.dry(*options, code=code)
            self.assertIn(word, lines[0])
            self.assertEqual([p for p in changed if p != "staging/manifest-cache.json"], [])
        self.assertEqual(self.state("first"), "running")

    def test_bad_use(self):
        for args in (["start", "smoke-1"], ["start", "smoke-1", "--"], ["start", "smoke-1", "--workers", "0", "--", "x"]):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                self.pcpy(*args)
            self.assertEqual(e.exception.code, 2)


class LockTest(RunBase):
    """One writer at a time on the PC: `staging/pc.lock`."""
    AT_WORK = "another start, push, prune or drop is at work on the PC"

    def slow_uv(self, seconds):
        """A `uv` that says it is at work and then takes `seconds`, or until the file `on` is there."""
        self.write_uv(then=f"touch '{self.tmp}/at-uv'\nn=0\n"
                           f"while [ $n -lt {seconds * 10} ] && [ ! -e '{self.tmp}/on' ]; do sleep 0.1; n=$((n+1)); done")

    def aside(self, work):
        """Do `work` in a thread; returns a function that waits for its result."""
        got = []
        thread = threading.Thread(target=lambda: got.append(work()), daemon=True)
        thread.start()

        def result():
            thread.join(60)
            self.assertTrue(got, "no result")
            return got[0]
        self.addCleanup(thread.join, 60)
        return result

    def preparing(self, seconds=3):
        """The start of a long run `first`, caught while its tree is made."""
        self.do("first", "import time; time.sleep(60)")
        self.slow_uv(seconds)
        result = self.aside(lambda: self.start("first"))
        self.until((self.tmp / "at-uv").exists)
        self.assertEqual(list(self.root.glob("runs/*")), [])
        return result

    def runs(self):
        return sorted(p.name for p in self.root.glob("runs/*"))

    def test_two_starts_at_once(self):
        first = self.preparing()
        self.do("second", "")
        code, lines = self.start("second")
        self.assertEqual((code, len(lines)), (5, 1), lines)
        self.assertIn("first is live or queued", lines[0])
        self.assertEqual(first()[0], 0)
        self.refuse(5, name="third", word="--after first puts this run behind it (R5)")
        self.assertEqual(self.runs(), ["first"])
        self.assertEqual([a[0] for a in self.anchors], ["first"])
        self.assertFalse((self.clone / ".claude" / "worktrees" / "run-second").exists())
        self.until(lambda: self.state("first") == "running")
        self.assertIn("runs: 1 live, 0 queued, 0 to fetch", self.pcpy("check")[1][0])

    def test_inputs_wait_for_a_start(self):
        old = self.root / "afk-work" / "modes" / "old"
        old.parent.mkdir()
        first = self.preparing()
        old.write_text("o", encoding="utf-8")  # after the start's own look at the inputs
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            tar.addfile(tarfile.TarInfo("afk-work/modes/new"), io.BytesIO(b""))
        members = {"afk-work/modes/new": [0, hashlib.sha256().hexdigest()]}
        calls = [self.aside(lambda c=c: self.error(*c[0], **c[1])) for c in (
            (("apply", out.getvalue()), {"patterns": ["afk-work/modes"], "members": members}),
            (("prune",), {"patterns": ["afk-work/modes"], "paths": ["afk-work/modes/old"]}))]
        for result in calls:
            e = result()
            self.assertIsNotNone(e)
            self.assertEqual((e.code, "its inputs stay as they are" in str(e)), (5, True), e)
        self.assertEqual([p.name for p in old.parent.iterdir()], ["old"])
        self.assertEqual(first()[0], 0)

    def error(self, *args, **k):
        """What the call raised; None when it went through."""
        try:
            self.pc.call(*args, **k)
        except pc.PcError as e:
            return e

    def test_a_start_waits_for_a_push(self):
        entered, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def slow(root):
            entered.set()
            go.wait(60)
        out = io.BytesIO()
        tarfile.open(fileobj=out, mode="w:gz").close()
        with mock.patch.object(pc_remote, "refuse_if_busy", slow):
            push = self.aside(lambda: pc_remote.apply(self.root, {"members": {}, "patterns": []}, out.getvalue()))
            self.assertTrue(entered.wait(30))
            self.do("first", "")
            start = self.aside(lambda: self.start("first"))
            self.until(lambda: "prepare" in self.sent)
            time.sleep(2)
            self.assertEqual((self.runs(), (self.tmp / "at-uv").exists()), ([], False))
            self.assertFalse((self.clone / ".claude" / "worktrees" / "run-first").exists())
            go.set()
            self.assertEqual(push()[0], {"placed": 0, "failed": [], "outside": []})
            self.assertEqual(start()[0], 0)

    def test_the_wait_ends(self):
        first = self.preparing(40)
        short = self.tmp / "short_wait.py"
        text = pc.HELPER.read_text(encoding="utf-8")
        self.assertIn("\nLOCK_WAIT = 30 ", text)
        short.write_text(text.replace("\nLOCK_WAIT = 30 ", "\nLOCK_WAIT = 1 "), encoding="utf-8")
        with mock.patch.object(pc, "HELPER", short):
            self.assertIn(self.AT_WORK, self.refuse(5, name="second"))
        (self.tmp / "on").touch()
        self.assertEqual(first()[0], 0)

    def test_every_writer_takes_the_lock_and_no_reader(self):
        args = {"ticket": {"name": "smoke-1", "after": None}, "name": "smoke-1", "members": {},
                "patterns": [], "paths": []}
        with pc_remote.locked(self.root), mock.patch.object(pc_remote, "LOCK_WAIT", 0):
            for verb in ("prepare", "resume", "apply", "prune", "drop", "shipped"):
                with self.subTest(verb), self.assertRaises(pc_remote.Refused) as e:
                    pc_remote.VERBS[verb](self.root, args, b"")
                self.assertEqual((str(e.exception), e.exception.code), (self.AT_WORK, 5))
            self.assertEqual(self.pcpy("check")[0], 0)
            self.assertEqual(self.pcpy("runs")[0], 0)
            self.assertEqual(self.pcpy("sweep")[0], 0)

    def test_a_holder_that_was_killed(self):
        code = "import sys, time\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport pc_remote\n" \
               "with pc_remote.locked(Path(sys.argv[2])):\n    print('held', flush=True)\n    time.sleep(60)"
        holder = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "scripts"), str(self.root)],
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline(), "held\n")
        with mock.patch.object(pc_remote, "LOCK_WAIT", 0):
            with self.assertRaises(pc_remote.Refused), pc_remote.locked(self.root):
                pass
            holder.kill()
            holder.wait()
            with pc_remote.locked(self.root):
                pass

    def test_a_lock_file_that_was_left(self):
        path = self.root / "staging" / "pc.lock"
        path.write_text("left", encoding="utf-8")
        with mock.patch.object(pc_remote, "LOCK_WAIT", 0):
            for _ in range(2):
                with pc_remote.locked(self.root):
                    pass
                self.assertTrue(path.exists())

    def test_resume_while_another_run_is_active(self):
        self.begin("first", "sys.exit(3)")
        self.wait("first", 11)
        self.do("second", "import time; time.sleep(60)")
        with mock.patch.object(pc, "begin"):
            self.assertEqual(self.start("second")[0], 0)
        self.assertEqual(self.state("second"), "queued")

        def refused():
            code, lines = self.pcpy("resume", "first")
            self.assertEqual((code, len(lines)), (5, 1), lines)
            self.assertIn("second is live or queued", lines[0])
            self.assertEqual(pc_remote.last_attempt(self.root / "runs" / "first")[0], 1)
        refused()
        self.assertEqual(self.start("second")[0], 0)
        self.until(lambda: self.state("second") == "running")
        refused()


class ReserveTest(RunBase):
    """`resume` writes the record of the next attempt before its runner is there."""

    def setUp(self):
        super().setUp()
        self.begin("first", "import time\nif not (work / 'go').exists(): sys.exit(3)\ntime.sleep(60)")
        self.wait("first", 11)
        go = self.root / "afk-work" / "go"
        go.touch()
        later(self.root, go)
        self.folder = self.root / "runs" / "first"

    def reserve(self, n=2):
        """The helper's half of `resume`; the connection ends before the anchor."""
        self.assertEqual(self.pc.call("resume", name="first")[0], {"attempt": n})
        self.assertEqual(self.record("first", n), {"state": "queued"})

    def runner(self, n=2):
        return subprocess.run(self.pc.runner("first", n), capture_output=True, timeout=30).returncode

    def running(self, n=2):
        self.until(lambda: self.state("first") == "running")
        record = self.record("first", n)
        self.assertEqual(pc_remote.group_size(record["pid"]) > 0, True)
        return record["pid"]

    def test_a_start_between_the_answer_and_the_anchor(self):
        real, seen = self.transport.anchor, []

        def late(transport, name, attempt):
            if (name, attempt) == ("first", 2):
                seen.append(self.refuse(5, name="second", word="first is live or queued"))
                seen.append(self.pcpy("check")[1][0])
                (self.work / "modes").mkdir()
                (self.work / "modes" / "a").write_text("a", encoding="utf-8")
                seen.extend(self.pcpy("inputs", option)[0] for option in ("--push", "--prune"))
            real(transport, name, attempt)
        with mock.patch.object(self.transport, "anchor", late):
            code, lines = self.pcpy("resume", "first")
        self.assertEqual((code, len(lines)), (0, 1), lines)
        self.assertEqual(len(seen), 4, seen)
        self.assertIn("runs: 0 live, 1 queued, 0 to fetch", seen[1])
        self.assertEqual(seen[2:], [5, 5])
        self.running()
        self.assertTrue((self.folder / "attempt-2.log").exists())
        self.assertEqual(self.anchors, [("first", 1), ("first", 2)])

    def test_a_resume_that_was_cut_goes_on(self):
        self.reserve()
        self.assertIn("first: check; queued", self.pcpy("runs")[1][0])
        self.reserve()
        self.assertEqual(self.pcpy("resume", "first")[0], 0)
        pid = self.running()
        self.assertEqual(self.pcpy("resume", "first")[0], 5)
        self.assertEqual((self.runner(), self.record("first", 2)["pid"]), (1, pid))  # a second anchor
        self.assertFalse((self.folder / "attempt-3.json").exists())

    def test_a_runner_that_took_the_attempt_and_has_not_written(self):
        self.reserve()
        self.assertTrue(pc_remote.take(self.folder, 2))
        code, lines = self.pcpy("resume", "first")
        self.assertEqual((code, len(lines)), (5, 1), lines)
        self.assertIn("first is queued", lines[0])

    def test_two_resumes_at_once(self):
        barrier, got, real = threading.Barrier(2, timeout=30), [], self.transport.anchor

        def together(transport, name, attempt):
            barrier.wait()
            real(transport, name, attempt)
        with mock.patch.object(self.transport, "anchor", together):
            threads = [threading.Thread(target=lambda: got.append(self.pcpy("resume", "first"))) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        self.assertEqual([code for code, _ in got], [0, 0], got)
        self.running()
        self.assertEqual(self.anchors[1:], [("first", 2)] * 2)
        self.assertEqual(len(list(self.folder.glob("attempt-*.log"))), 2)
        self.assertFalse((self.folder / "attempt-3.json").exists())

    def test_an_anchor_that_starts_nothing(self):
        with mock.patch.object(self.transport, "anchor"), mock.patch.object(pc, "START_WAIT", 0.2):
            code, lines = self.pcpy("resume", "first")
        self.assertEqual((code, len(lines)), (3, 1), lines)
        self.assertIn("no runner showed up", lines[0])
        self.assertEqual(self.record("first", 2), {"state": "stopped"})

    def test_stop_of_a_reserved_attempt(self):
        self.reserve()
        self.assertEqual(self.pcpy("stop", "first"), (0, ["first: attempt 2 stopped"]))
        self.assertEqual((self.runner(), self.record("first", 2)), (1, {"state": "stopped"}))
        self.assertEqual(self.pcpy("stop", "first"), (0, ["first: attempt 2 stopped; nothing to stop"]))
        self.reserve(3)

    def test_stop_of_an_attempt_that_was_just_taken(self):
        self.reserve()
        code = "import os, sys, time\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\nimport pc_remote\n" \
               "folder = Path(sys.argv[1])\nassert pc_remote.take(folder, 2)\nprint('taken', flush=True)\n" \
               "time.sleep(1.5)\npc_remote.attempt(folder.parent.parent, folder, 2)"
        late = subprocess.Popen([sys.executable, "-c", code, str(self.folder)], stdout=subprocess.PIPE, text=True,
                                start_new_session=True)
        self.addCleanup(late.stdout.close)
        self.addCleanup(late.wait)
        self.addCleanup(late.kill)
        self.assertEqual(late.stdout.readline(), "taken\n")
        reaped = threading.Thread(target=late.wait, daemon=True)  # or it stays in its group as a zombie
        reaped.start()
        self.assertEqual(self.pcpy("stop", "first"), (0, ["first: attempt 2 stopped"]))
        reaped.join(30)
        self.assertIsNotNone(late.returncode)
        self.assertEqual((self.record("first", 2)["pid"], pc_remote.group_size(late.pid)), (late.pid, 0))

    def test_what_the_verbs_say_of_a_reserved_attempt(self):
        self.reserve()
        self.assertEqual(self.pcpy("look", "first"), (10, ["first: attempt 2 queued", "processes: 0; new files: 0"]))
        self.assertEqual(self.pcpy("wait", "first", "--every", "0.1", "--max", "0.3")[0], 10)
        for verb in ("fetch", "drop"):
            code, lines = self.pcpy(verb, "first", *(["--tree", str(self.mac)] if verb == "fetch" else []))
            self.assertEqual((code, len(lines)), (5, 1), (verb, lines))
        self.assertEqual(self.record("first", 2), {"state": "queued"})  # nobody took it for dead

    def test_a_run_behind_a_reserved_one_waits(self):
        self.reserve()
        self.assertEqual(self.begin("second", "", "--after", "first"), "second: attempt 1 queued behind first")
        time.sleep(1.5)
        self.assertEqual(self.state("second"), "queued")
        self.assertEqual(self.pcpy("resume", "first")[0], 0)  # the same attempt, with a run behind it
        self.running()
        self.assertEqual(self.state("second"), "queued")
        self.assertEqual(self.pcpy("stop", "first")[0], 0)
        self.wait("second")

    def test_a_runner_that_waits_is_judged_by_its_process(self):
        path = self.folder / "attempt-2.json"
        me = {"pid": os.getpid(), "start": pc_remote.pid_start(os.getpid()), "state": "queued"}
        for record, state in ((me, "queued"), ({**me, "start": "another"}, "died"), ({"state": "queued"}, "queued")):
            path.write_text(json.dumps(record), encoding="utf-8")
            self.assertEqual(self.state("first"), state)


class RunTest(RunBase):
    """Runs through the real helper, runner and signals."""

    def output(self, name, command, *options):
        code, lines = self.start(name, *options, command=command)
        self.assertEqual(code, 0, lines)
        self.wait(name)
        return json.loads((self.root / "runs" / name / "attempt-1.log").read_text(encoding="utf-8").splitlines()[-1])

    def test_end_to_end(self):
        self.do("smoke-1", "import time\nprint('hello from', root)\nprint('x' * 5000)\nsys.stdout.flush()\n"
                           "sys.stdout.buffer.write(b'\\xff\\n')\ntime.sleep(1)\n"
                           "[(work / f).write_text('{}') for f in ('a.json', 'b.json')]\n"
                           "print(os.environ['GAMELAB_WORKERS'], os.environ['PYTHONUTF8'], os.environ['TMPDIR'])\n")
        self.assertEqual(self.start("smoke-1", "--workers", "3")[0], 0)
        lines = self.wait("smoke-1")
        self.assertRegex(lines[0], r"^smoke-1: attempt 1 ended, exit 0 after 0:\d\d$")
        self.assertEqual(lines[1:3], ["processes: 0; new files: 2", "  hello from PCROOT"])
        self.assertEqual(lines[3], "  " + "x" * 297 + "...")
        self.assertEqual(lines[4:], ["  \ufffd", "  3 1 PCROOT/runs/smoke-1/tmp"])
        for ticket in (self.root / "runs" / "smoke-1", self.work / "pc-runs" / "smoke-1"):
            ticket = json.loads((ticket / "ticket.json").read_text(encoding="utf-8"))
            self.assertEqual((ticket["kind"], ticket["module"], ticket["arguments"], ticket["workers"], ticket["commit"]),
                             ("check", "tools.replay_all", [], 3, self.head()))
            self.assertEqual(ticket["digests"], {"mac": self.digests(), "pc": self.digests()})
        self.assertEqual(self.pcpy("look", "smoke-1")[0], 0)
        self.assertIn("runs: 0 live, 0 queued, 1 to fetch", self.pcpy("check")[1][0])

    def test_arguments_arrive_unchanged(self):
        odd = ["a b", "$HOME", "*", "'\"", "back\\slash", "", "\u00e9"]
        captures = ["--captures", "../../../../afk-work/captures/streams/a", "../../../../afk-work/captures/streams/B"]
        command = ["tools.raid", "search", *DATE, "--plan", *odd, *captures]
        self.assertEqual(self.output("odd-args", command), command[1:])

    def test_what_is_accepted(self):
        plan = ["tools.stage_pngs", "--acct", "nobody", "--plan", "--buff-date=auto@2026-12-20", "1"]
        self.assertEqual(self.output("a-plan", plan), plan[1:])  # nothing is played: no words needed
        self.give_record("parity")
        self.assertEqual(self.output("unchecked", STAGE, *SEARCH, "--unchecked"), STAGE[1:])
        batch = [*STAGE[:2], "2", "3", *STAGE[2:]]
        self.assertEqual(self.output("a-batch-unchecked", batch, *SEARCH, "--unchecked"), batch[1:])
        self.assertEqual(self.output("a-canary", STAGE, *SEARCH, "--canary", "spool"), STAGE[1:])
        raid, mine = [*FLOOR, "x"], self.work / "x.json"
        mine.write_text("{}", encoding="utf-8")
        self.assertEqual(self.output("overlap", raid, *SEARCH, "--canary", f"overlap={mine}"), raid[1:])
        self.give_record("tools.raid")
        self.assertEqual(self.output("a-batch", raid, *SEARCH), raid[1:])
        lines = self.pcpy("runs")[1]
        self.assertEqual(len(lines), 6)
        self.assertRegex(lines[0], r"^a-plan: check; ended, exit 0$")
        self.assertRegex(lines[1], rf"^unchecked: search, unchecked; decided 2026-12-20: {WORDS}; ended, exit 0; "
                                   r"gap \d+:\d\d$")

    def test_a_start_given_twice_starts_one_process(self):
        self.begin("smoke-1", "import time; time.sleep(60)")
        self.assertEqual(self.start("smoke-1")[0], 4)
        self.assertEqual(self.anchors, [("smoke-1", 1)])
        pid = self.record("smoke-1")["pid"]
        again = subprocess.run(self.pc.runner("smoke-1", 1), capture_output=True, timeout=30)
        self.assertEqual(again.returncode, 1)
        self.assertEqual(self.record("smoke-1")["pid"], pid)

    def test_a_start_that_was_cut_goes_on(self):
        self.do("smoke-1", "")
        with mock.patch.object(pc, "begin"):  # the connection ends before the anchor
            self.start("smoke-1")
        self.assertEqual(self.state("smoke-1"), "queued")
        self.assertEqual(self.start("smoke-1", "--workers", "2")[0], 4)  # another request under the same name
        self.assertEqual(self.start("smoke-1")[0], 0)
        self.wait("smoke-1")

    def ticket_and_manifest(self, *options):
        """What a start would hand to the helper."""
        got = []
        with mock.patch.object(pc, "prepare", lambda _, ticket, inputs: got.append((ticket, inputs.files))), \
                mock.patch.object(pc, "begin"):
            self.assertEqual(self.start("smoke-1", *options)[0], 0)
        return got[0]

    def test_prepare_needs_the_manifest_of_its_patterns(self):
        ticket, files = self.ticket_and_manifest()
        for upload in (None, pc.packed_manifest([]), pc.packed_manifest({**files, "afk-work/elsewhere/a": [0, ""]}),
                       pc.packed_manifest({**files, "afk-work/modes/../a": [0, ""]}), b"not packed"):
            with self.assertRaises(pc.PcError) as e:
                self.pc.call("prepare", upload, ticket=ticket)
            self.assertEqual((e.exception.code, list(self.root.glob("runs/*"))), (3, []), upload)
            self.assertFalse((self.clone / ".claude" / "worktrees" / "run-smoke-1").exists())
        self.pc.call("prepare", pc.packed_manifest(files), ticket=ticket)

    def test_a_start_that_was_cut_does_not_compare_again(self):
        (self.work / "modes").mkdir()
        (self.work / "modes" / "a").write_text("a", encoding="utf-8")
        self.pcpy("inputs", "--push")
        self.do("smoke-1", "")
        with mock.patch.object(pc, "begin"):
            self.start("smoke-1")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 5)
        ticket = json.loads((self.root / "runs" / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
        (self.root / "afk-work" / "modes" / "a").unlink()
        self.assertEqual(set(self.pc.call("prepare", ticket=ticket)[0]), {"digests"})  # it asks for no manifest
        (self.root / "afk-work" / "modes" / "a").write_text("a", encoding="utf-8")
        self.assertEqual(self.start("smoke-1")[0], 0)
        self.wait("smoke-1")

    def test_cleaning_up_after_a_process_that_ended_meanwhile(self):
        self.begin("smoke-1", "import time; time.sleep(60)")
        self.until(lambda: self.state("smoke-1") == "running")
        for error in (PermissionError, ProcessLookupError):
            with mock.patch.object(os, "killpg", side_effect=error):
                self.kill_all()

    def test_an_anchor_that_fails_leaves_nothing_queued(self):
        self.do("smoke-1", "")
        failing = mock.patch.object(self.transport, "anchor", side_effect=pc.PcError("Windows did not start the run"))
        with failing:
            self.assertEqual(self.start("smoke-1")[0], 3)
        self.assertEqual(self.record("smoke-1"), {"state": "stopped"})
        with mock.patch.object(self.transport, "anchor"), mock.patch.object(pc, "START_WAIT", 0.2):
            code, lines = self.start("smoke-2")
        self.assertEqual((code, len(lines)), (3, 1))
        self.assertEqual(self.state("smoke-2"), "stopped")
        late = subprocess.run(self.pc.runner("smoke-2", 1), capture_output=True, timeout=30)
        self.assertEqual((late.returncode, self.state("smoke-2")), (1, "stopped"))
        with failing:
            self.assertEqual(self.pcpy("resume", "smoke-1")[0], 3)
        self.assertEqual(self.record("smoke-1", 2), {"state": "stopped"})
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.assertRegex(self.wait("smoke-1")[0], "^smoke-1: attempt 3 ended, exit 0 ")

    def test_exit_3_and_resume(self):
        self.begin("smoke-1", "sys.exit(0 if (work / 'mended').exists() else 3)")
        self.assertRegex(self.wait("smoke-1", 11)[0], "ended, exit 3 after")
        (self.root / "afk-work" / "mended").touch()
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.assertRegex(self.wait("smoke-1")[0], "attempt 2 ended, exit 0")
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 4)

    def test_killed_from_outside(self):
        old = self.root / "afk-work" / "was-broken-before.json"
        old.write_text("{", encoding="utf-8")
        self.begin("smoke-1", "import time\n(work / 'whole.json').write_text('{}')\n"
                              "(work / 'half.json').write_text('{\"a\": ')\ntime.sleep(60)")
        half = self.root / "afk-work" / "half.json"
        self.until(lambda: half.exists() and half.stat().st_size)
        before = (self.root / "runs" / "smoke-1" / "before.json.gz").read_bytes()
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 5)
        os.killpg(self.record("smoke-1")["pid"], signal.SIGKILL)
        self.until(lambda: self.state("smoke-1") == "died")
        code, lines = self.pcpy("look", "smoke-1")
        self.assertEqual(code, 12)
        self.assertRegex(lines[0], r"^smoke-1: attempt 1 died after at most \d+:\d\d$")
        self.assertFalse(half.exists())
        self.assertTrue((self.root / "runs" / "smoke-1" / "broken" / "afk-work" / "half.json").exists())
        self.assertTrue((self.root / "afk-work" / "whole.json").exists())
        self.assertTrue(old.exists())  # not this run's
        self.assertEqual(self.pcpy("look", "smoke-1")[1], lines)  # the time no longer grows
        self.do("smoke-1", "")
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.assertRegex(self.wait("smoke-1")[0], "attempt 2 ended")
        self.assertEqual((self.root / "runs" / "smoke-1" / "before.json.gz").read_bytes(), before)

    def test_a_pid_with_another_start_time_is_not_the_run(self):
        self.begin("smoke-1", "import time; time.sleep(60)")
        self.until(lambda: self.state("smoke-1") == "running")
        path = self.root / "runs" / "smoke-1" / "attempt-1.json"
        path.write_text(json.dumps({**self.record("smoke-1"), "start": "another"}), encoding="utf-8")
        self.assertEqual(self.pcpy("look", "smoke-1")[0], 12)

    def test_stop_leaves_no_process(self):
        child = ("import signal, sys, time\nif sys.argv[1] == 'deaf': signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
                 "print('ready', flush=True)\ntime.sleep(60)")
        self.begin("smoke-1", f"import subprocess\nc = [subprocess.Popen([sys.executable, '-c', {child!r}, x]) "
                              "for x in ('deaf', 'hears')]\n(work / 'half.json').write_text('{')\nc[0].wait()")
        log = self.root / "runs" / "smoke-1" / "attempt-1.log"
        self.until(lambda: log.exists() and log.read_text(encoding="utf-8").count("ready") == 2)
        pid = self.record("smoke-1")["pid"]
        self.assertGreaterEqual(pc_remote.group_size(pid), 4)
        self.assertEqual(self.pcpy("stop", "smoke-1"), (0, ["smoke-1: attempt 1 stopped"]))
        self.assertEqual(pc_remote.group_size(pid), 0)
        self.assertFalse((self.root / "afk-work" / "half.json").exists())
        self.assertEqual(self.pcpy("look", "smoke-1")[0], 12)
        self.assertEqual(self.pcpy("stop", "smoke-1"), (0, ["smoke-1: attempt 1 stopped; nothing to stop"]))

    def test_stop_of_a_queued_run(self):
        self.begin("first", "import time\nwhile not (work / 'go').exists(): time.sleep(0.05)")
        self.begin("second", "(work / 'second').touch()", "--after", "first")
        self.begin("third", "(work / 'third').touch()", "--after", "second")
        self.assertEqual(self.pcpy("look", "second")[0], 10)
        self.assertEqual(self.pcpy("stop", "second"), (0, ["second: attempt 1 stopped"]))
        time.sleep(1.5)
        self.assertEqual(self.state("third"), "queued")  # the first is still running
        (self.root / "afk-work").joinpath("go").touch()
        self.wait("third")
        self.assertTrue((self.root / "afk-work" / "third").exists())
        self.assertFalse((self.root / "afk-work" / "second").exists())

    def test_ended_and_unknown_runs(self):
        self.begin("smoke-1")
        self.wait("smoke-1")
        code, lines = self.pcpy("stop", "smoke-1")
        self.assertEqual((code, len(lines)), (0, 1))
        self.assertRegex(lines[0], "ended, exit 0 after .*; nothing to stop$")
        (self.root / "runs" / "by-hand").mkdir()
        for name in ("unknown", "by-hand", "../runs"):
            for verb in ("look", "wait", "stop", "resume"):
                self.assertEqual(self.pcpy(verb, name)[0], 2)

    def test_after_an_unknown_or_ended_run_starts_at_once(self):
        self.begin("first", "", "--after", "nobody")
        self.wait("first")
        self.begin("second", "", "--after", "first")
        self.wait("second")

    def test_chain_of_three(self):
        write = "(work / 'made-by-{0}').touch()\n"
        self.begin("first", "import time\nwhile not (work / 'go').exists(): time.sleep(0.05)\n" + write.format("first"))
        self.begin("second", write.format("second") + "sys.exit(3)", "--after", "first")
        self.begin("third", write.format("third"), "--after", "second")
        self.until(lambda: self.state("first") == "running")
        self.assertIn("runs: 1 live, 2 queued, 0 to fetch", self.pcpy("check")[1][0])
        self.assertEqual(self.pcpy("wait", "third", "--every", "0.1", "--max", "0.3")[0], 10)
        (self.root / "afk-work" / "go").touch()
        self.wait("third")
        self.assertEqual(self.pcpy("look", "second")[0], 11)
        made = []
        for name in ("first", "second", "third"):
            folder = self.root / "runs" / name
            made.append({f[17:] for f in pc_remote.read_before(folder) if f.startswith("afk-work/made-by-")})
            self.assertIn(f"afk-work/made-by-{name}", pc_remote.changed_files(self.root, folder))
        self.assertEqual(made, [set(), {"first"}, {"first", "second"}])
        lines = self.pcpy("runs")[1]
        self.assertEqual([line.split(":")[0] for line in lines], ["first", "second", "third"])
        for line in lines[1:]:
            self.assertLess(int(re.search(r"; gap 0:(\d\d)$", line)[1]), 60)

    def test_audit(self):
        (self.root / "afk-work" / "modes").mkdir()
        (self.root / "afk-work" / "modes" / "in").write_text("i", encoding="utf-8")
        (self.work / "modes").mkdir()
        (self.work / "modes" / "in").write_text("i", encoding="utf-8")
        (self.root / "afk-work" / "out").write_text("o", encoding="utf-8")
        self.begin("smoke-1", "import multiprocessing as m\n(work / 'modes' / 'in').read_text()\n"
                              "(work / 'written').write_text('w')\n"
                              "p = m.get_context('fork').Process(target=lambda: (work / 'out').read_text())\n"
                              "p.start(); p.join()", "--audit")
        lines = self.wait("smoke-1")
        self.assertEqual(lines[1], "processes: 0; new files: 1; inputs read: 2 files, 1 in scope, 1 outside")

    def test_what_a_run_read_outside(self):
        far = self.root / "afk-work"
        self.give_record("parity")
        self.give_record("tools.raid")
        for side in (self.root, self.tmp):
            (side / "afk-work" / "modes").mkdir()
            for n in "abc":
                (side / "afk-work" / "modes" / n).write_text(n, encoding="utf-8")
        for rel in ("run_cost/rates.json", *(f"other/{n:03}" for n in range(249))):
            (far / rel).parent.mkdir(exist_ok=True)
            (far / rel).write_text("{}", encoding="utf-8")
        (far / "other" / "z \u00e9").write_text("{}", encoding="utf-8")
        read = "[(work / f).read_text() for f in ('modes/a', 'modes/b', 'modes/c', 'run_cost/rates.json')]\n"
        own = "(work / 'modes' / (Path.cwd().name + '.json')).write_text('{}')\n" \
              "(work / 'modes' / (Path.cwd().name + '.json')).read_text()\n"

        def run(name, script, *options):
            self.do(name, script)
            self.assertEqual(self.start(name, *SEARCH, *options, command=["tools.raid", "search", *DATE])[0], 0)
            look = self.wait(name)
            code, lines = self.pcpy("fetch", name, "--tree", str(self.mac))
            self.assertEqual(code, 0, lines)
            file = self.work / "pc-runs" / name / "read-outside.txt"
            return look[1], lines[1:], file.read_text(encoding="utf-8").splitlines() if file.exists() else None
        look, lines, names = run("one", read + own + "(work / 'other' / 'z \u00e9').read_text()", "--audit")
        self.assertTrue(look.endswith("inputs read: 6 files, 3 in scope, 1 outside"), look)
        self.assertEqual(lines, ["inputs read: 6 files, 3 in scope, 1 outside",
                                 "outside: afk-work/other/z \u00e9 (read-outside.txt)"])
        self.assertEqual(names, ["afk-work/other/z \u00e9"])
        self.assertEqual(run("none", read + own, "--audit")[1:], (["inputs read: 5 files, 3 in scope, 0 outside"], None))
        self.assertEqual(run("no-audit", read + own + "(work / 'other' / '000').read_text()")[1:], ([], None))
        look, lines, names = run("many", "[f.read_text() for f in (work / 'other').iterdir()]", "--audit")
        self.assertEqual(lines[0], "inputs read: 250 files, 0 in scope, 250 outside")
        self.assertEqual((lines[1], len(names)), ("outside: afk-work/other/000 and 249 more (read-outside.txt)", 200))

    def test_names_that_were_read_are_scrubbed(self):
        self.write_config({**self.config, "ssh": "someone@pc.example", "uv": str(self.uv)})
        (self.root / "afk-work" / "of-pc.example").write_text("x", encoding="utf-8")
        self.begin("smoke-1", "(work / 'of-pc.example').read_text()", "--audit")
        self.wait("smoke-1")
        lines = self.pcpy("fetch", "smoke-1", "--tree", str(self.mac))[1]
        self.assertEqual(lines[-1], "outside: afk-work/of-<pc> (read-outside.txt)")
        self.assertEqual((self.work / "pc-runs" / "smoke-1" / "read-outside.txt").read_text(encoding="utf-8"),
                         "afk-work/of-<pc>\n")

    def test_runs_local_asks_nobody(self):
        self.assertEqual(self.pcpy("runs"), (0, ["no runs"]))
        self.assertEqual(self.pcpy("runs", "--local"), (0, ["pc runs not fetched: 0"]))
        self.begin("smoke-1")
        self.wait("smoke-1")
        self.sent.clear()
        self.assertEqual(self.pcpy("runs", "--local"), (0, ["pc runs not fetched: 1", "smoke-1: check"]))
        self.assertEqual(self.sent, [])
        (self.work / "pc-runs" / "smoke-1" / "fetched").touch()
        self.assertEqual(self.pcpy("runs", "--local")[1], ["pc runs not fetched: 0"])

    def test_many_runs_print_at_most_12_lines(self):
        rows = [{"name": f"run-{i}", "state": "ended", "attempt": 1, "fetched": False, "began": i, "ended": i, "exit": 0,
                 "kind": "check", "after": None, "decided": None, "decided_on": None, "unchecked": False}
                for i in range(1, 31)]
        with mock.patch.object(pc.Local, "call", return_value=({"runs": rows}, b"")):
            lines = self.main("runs")[1]
        self.assertEqual((len(lines), lines[0]), (11, "20 older runs not shown"))
        self.assertTrue(lines[-1].startswith("run-30: "))


class ResultBase(RunBase):
    """Searches whose results come back."""

    def setUp(self):
        super().setUp()
        self.give_record("parity")
        self.give_record("tools.raid")
        self.far, self.near = self.root / "afk-work", self.work
        (self.far / "modes").mkdir(parents=True, exist_ok=True)

    def search(self, name, script="", *options, wait=True):
        self.do(name, script)
        code, lines = self.start(name, *SEARCH, *options, command=FLOOR)
        self.assertEqual(code, 0, lines)
        if wait:
            self.wait(name)

    def fetch(self, name, *options, transport=None):
        self.sent.clear()
        return self.main("fetch", name, "--tree", str(self.mac), *options, transport=transport or self.transport)

    def inbox(self, name="smoke-1"):
        folder = self.work / "pc-runs" / name / "inbox"
        return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}

    def is_open(self, name="smoke-1"):
        """Whether the run still waits for its fetch, on both sides alike."""
        there, here = (not (f / name / "fetched").exists() for f in (self.root / "runs", self.work / "pc-runs"))
        self.assertEqual(there, here)
        return there


class FormationsTest(ResultBase):
    """The file of the stored record formations (ENV-13): what `inputs --push` and `start` do with it (R16)."""
    WRITTEN = "record formations: the file was written anew from the store"
    REL = "modes/state/record-formations.json"

    def stored(self, bt_id, *heroes):
        with records.open_store(self.work / "history") as st:
            put_record(st.db, bt_id, 9, hero_units(*heroes))
            st.db.commit()

    def ids(self, base):
        return [f[0] for f in lineup_seeds.load_formations(None, base / "history")]

    def ready(self):
        self.stored("a", 1, 2, 3, 4, 5)
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        for stem in ("tools.stage_pngs", "tools.lineup", "tools.modes.dura"):
            self.give_record(stem)

    def test_a_push_writes_the_record_formations_first(self):
        self.stored("a", 1, 2, 3, 4, 5)
        code, lines = self.pcpy("inputs")
        self.assertEqual((code, (self.near / "modes").exists()), (0, False), lines)  # without --push nothing is written
        self.assertEqual(self.pcpy("inputs", "--prune")[0], 0)
        self.assertFalse((self.near / "modes").exists())
        for scope in pc.SCOPES:
            self.stored(scope, 2, 3, 4, 5, 6)
            code, lines = self.pcpy("inputs", "--push", "--scope", scope)
            self.assertEqual((code, lines[0]), (0, self.WRITTEN), lines)
            self.assertEqual((self.far / self.REL).read_bytes(), (self.near / self.REL).read_bytes())
        self.assertEqual(self.ids(self.far), ["a", *sorted(pc.SCOPES)])  # as the PC reads it, whose folder is spool-only
        before = (self.near / self.REL).stat().st_mtime_ns
        self.sent.clear()
        code, lines = self.pcpy("inputs", "--push")
        self.assertEqual((code, len(lines), (self.near / self.REL).stat().st_mtime_ns), (0, 1, before), lines)
        self.assertNotIn("apply", self.sent)

    def test_a_machine_without_a_store_writes_no_file(self):
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        self.assertFalse((self.near / "modes").exists())

    def test_a_push_refused_for_a_run_writes_no_file(self):
        self.ready()
        self.search("smoke-1")
        self.stored("b", 2, 3, 4, 5, 6)
        before = (self.near / self.REL).read_bytes()
        self.assertEqual(self.pcpy("inputs", "--push")[0], 5)
        self.assertEqual((self.near / self.REL).read_bytes(), before)

    def test_a_store_that_cannot_be_read(self):
        (self.work / "history").mkdir()
        (self.work / "history" / "battles.db").write_bytes(b"no database, but long enough to be read as one" * 30)
        code, lines = self.pcpy("inputs", "--push")
        self.assertEqual((code, len(lines)), (6, 1), lines)
        self.assertIn("the history store cannot be read", lines[0])
        self.refuse(6, *SEARCH, "--canary", "spool", command=STAGE, word="the history store cannot be read")

    def test_r16_a_start_after_new_record_formations(self):
        self.stored("a", 1, 2, 3, 4, 5)
        lineup = ["tools.lineup", "--stage", "1", "--acct", "nobody", "--buff-date", "auto@2026-12-20"]
        plan = [*STAGE[:4], "--plan", *STAGE[6:]]
        runs = (("smoke-1", STAGE, SEARCH), ("smoke-2", lineup, SEARCH), ("smoke-3", plan, []), ("smoke-4", TEAMS, SEARCH),
                ("smoke-5", [*TEAMS, "--plan"], []))
        for stem in ("tools.stage_pngs", "tools.lineup", "tools.floor_teams"):
            self.give_record(stem)
        for name, command, words in runs:  # there is no file yet
            self.refuse(6, *words, name=name, command=command, word="(R16; scripts/pc.py inputs --push)")
        self.assertNotIn("receive", self.sent)
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        self.stored("b", 2, 3, 4, 5, 6)
        for name, command, words in runs:
            self.refuse(6, *words, name=name, command=command, word="(R16; scripts/pc.py inputs --push)")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        for name, command, words in runs:
            code, lines = self.start(name, *words, command=command)
            self.assertEqual(code, 0, lines)
            self.wait(name)

    def test_r16_the_variable_on_the_machine_with_the_store(self):
        self.ready()
        self.stored("b", 2, 3, 4, 5, 6)
        before = (self.near / self.REL).read_bytes()
        said = "GAMELAB_HISTORY_SPOOL_ONLY is set on the machine with the history store"
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_SPOOL_ONLY": "1"}):
            self.refuse(6, *SEARCH, command=STAGE, word=said)
            code, lines = self.pcpy("inputs", "--push")
            self.assertEqual((code, len(lines)), (6, 1), lines)
            self.assertIn(said, lines[0])
            self.assertEqual((self.near / self.REL).read_bytes(), before)
            (self.work / "history" / "SPOOL_ONLY").touch()  # a machine that really has a copy at most
            self.assertFalse(pc.formations_file("stale"))

    def test_r16_the_floor_ladder_with_records(self):
        self.stored("a", 1, 2, 3, 4, 5)
        runs = [(f"smoke-{i}", [*command, "--carry", "--records", *more], words) for i, (command, more, words) in enumerate(
            ((DURA, [], SEARCH), (LEGEND, [], SEARCH), (DURA, ["--", "--plan"], []), (LEGEND, ["--", "--plan"], [])))]
        for command in (DURA, LEGEND):
            self.give_record(f"tools.modes.{command[1]}")
        for name, command, words in runs:
            self.refuse(6, *words, name=name, command=command, word="(R16; scripts/pc.py inputs --push)")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        for name, command, words in runs:
            code, lines = self.start(name, *words, command=command)
            self.assertEqual(code, 0, lines)
            self.wait(name)

    def test_r16_no_store_no_refusal(self):
        self.give_record("tools.stage_pngs")
        code, lines = self.start("smoke-1", *SEARCH, command=STAGE)
        self.assertEqual(code, 0, lines)
        self.wait("smoke-1")

    def test_r16_other_rows_are_not_held(self):
        self.ready()
        self.stored("b", 2, 3, 4, 5, 6)
        self.give_record("tools.modes.legend-trial")
        for name, command in (("smoke-1", FLOOR), ("smoke-2", DURA), ("smoke-3", [*LEGEND, "--carry", "--searches", "1"])):
            code, lines = self.start(name, *SEARCH, command=command)
            self.assertEqual(code, 0, lines)
            self.wait(name)

    def test_the_record_formations_stay_the_macs(self):
        """A run may adopt below modes/, where the file lies: what a run made of it there never takes its place here, and
        neither `--prune` nor a push without news touches it."""
        self.ready()
        mine = (self.near / self.REL).read_bytes()
        self.search("smoke-1")
        self.assertEqual(self.fetch("smoke-1"), (0, ["fetch smoke-1: 0 of 0 files verified; adopted 0, same 0, held 0, "
                                                     "broken 0"]))
        code, lines = self.pcpy("inputs", "--prune")
        self.assertEqual((code, lines[0]), (0, "pruned: 0 files"), lines)
        self.search("smoke-2", f"(work / {self.REL!r}).write_text('{{}}')")
        self.assertIn("adopted 0, same 0, held 1, broken 0", self.fetch("smoke-2")[1][0])
        self.assertEqual((self.near / self.REL).read_bytes(), mine)
        self.assertEqual(self.pcpy("inputs", "--push", "--prune")[0], 0)
        for side in (self.near, self.far):
            self.assertEqual((side / self.REL).read_bytes(), mine)
        self.assertFalse(record_file.stale(self.work / "history"))


class FetchTest(ResultBase):
    """Results back: `fetch`, `spool`, `drop`, through the real helper."""

    def test_a_run_that_wrote_nothing(self):
        self.search("smoke-1", "print('the log')")
        self.assertEqual(self.fetch("smoke-1"), (0, ["fetch smoke-1: 0 of 0 files verified; adopted 0, same 0, held 0, "
                                                     "broken 0"]))
        mine = self.work / "pc-runs" / "smoke-1"
        self.assertEqual((mine / "log.txt").read_text(encoding="utf-8").splitlines(),
                         ["the log", '["search", "--date", "2026-12-20", "--floors", "3"]'])
        self.assertFalse(self.is_open())
        self.assertFalse((self.clone / ".claude" / "worktrees" / "run-smoke-1").exists())
        self.assertEqual(list((self.root / "staging").glob("pack-*")), [])
        self.assertIn("; fetched", self.pcpy("runs")[1][0])

    CUT = "(work / 'modes' / 'one.json').write_text('{}')\n"

    def stopped(self, name, script, kill=False):
        """A search that runs `script` and is then stopped, or killed."""
        self.search(name, script + "print('ready', flush=True)\nimport time; time.sleep(60)", wait=False)
        log = self.root / "runs" / name / "attempt-1.log"
        self.until(lambda: log.exists() and "ready" in log.read_text(encoding="utf-8"))
        if kill:
            os.killpg(self.record(name)["pid"], signal.SIGKILL)
            self.until(lambda: self.state(name) == "died")
        else:
            self.assertEqual(self.pcpy("stop", name)[0], 0)

    def test_a_run_that_failed_is_not_fetched(self):
        self.search("smoke-1", "again = (work / 'modes' / 'one.json').exists()\n"
                               "(work / 'modes' / f'{\"two\" if again else \"one\"}.json').write_text('{}')\n"
                               "sys.exit(0 if again else 3)", wait=False)
        self.wait("smoke-1", 11)
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, len(lines)), (1, 1))
        self.assertRegex(lines[0], r"^smoke-1: attempt 1 ended, exit 3 after \d+:\d\d: not fetched "
                                   r"\(scripts/pc.py resume smoke-1, or fetch smoke-1 --partial\)$")
        self.assertEqual((self.sent, (self.near / "modes").exists(), self.inbox()), (["look"], False, set()))
        self.assertTrue(self.is_open())
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.wait("smoke-1")
        self.assertEqual(self.fetch("smoke-1"),
                         (0, ["fetch smoke-1: 2 of 2 files verified; adopted 2, same 0, held 0, broken 0"]))
        self.assertTrue(self.pcpy("runs")[1][0].endswith("; fetched"))

    def test_fetch_partial(self):
        self.search("smoke-1", self.CUT + "sys.exit(3)", wait=False)
        self.wait("smoke-1", 11)
        said = (1, ["fetch smoke-1 (partial, ended with exit 3): 1 of 1 files verified; adopted 1, same 0, held 0, "
                    "broken 0"])
        self.assertEqual(self.fetch("smoke-1", "--partial"), said)
        self.assertTrue((self.near / "modes" / "one.json").exists())
        self.assertFalse(self.is_open())
        self.assertTrue(self.pcpy("runs")[1][0].endswith("; fetched, partial (exit 3)"))
        self.assertEqual((self.fetch("smoke-1"), self.sent), (said, []))
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 4)

    def test_fetch_partial_of_a_run_that_was_cut(self):
        for name, kill, how in (("smoke-1", False, "stopped"), ("smoke-2", True, "died")):
            self.stopped(name, f"(work / 'modes' / '{name}.json').write_text('{{}}')\n"
                               f"(work / 'modes' / '{name}-half.json').write_text('{{')\n", kill)
            code, lines = self.fetch(name)
            self.assertEqual((code, len(lines)), (1, 1))
            self.assertRegex(lines[0], rf"^{name}: attempt 1 {how}.*: not fetched \(")
            self.assertEqual(self.fetch(name, "--partial"),
                             (1, [f"fetch {name} (partial, {how}): 1 of 1 files verified; adopted 1, same 0, held 0, "
                                  "broken 1"]))
            self.assertFalse((self.near / "modes" / f"{name}-half.json").exists())
            self.assertIn(f"; fetched, partial ({how})", self.pcpy("runs")[1][-1])

    def test_fetch_partial_of_a_run_that_never_came_up(self):
        """What scripts/daily.py asks for when the day of such a run is over (OPT-75); of a run that the PC does not know it is refused."""
        with mock.patch.object(self.transport, "anchor"), mock.patch.object(pc, "START_WAIT", 0.2):
            self.do("smoke-1", "")
            code, lines = self.start("smoke-1", *SEARCH, command=FLOOR)
        self.assertEqual(code, 3)
        self.assertIn("no runner showed up", lines[-1])
        code, lines = self.fetch("smoke-1", "--partial")
        self.assertEqual((code, len(lines)), (1, 1), lines)
        self.assertRegex(lines[0], r"^fetch smoke-1 \(partial, stopped\): 0 of 0 files verified")
        self.assertFalse(self.is_open())
        self.assertEqual(self.fetch("smoke-2", "--partial")[0], 2)

    def test_a_result_that_was_broken_and_is_written_again(self):
        """A file cut in attempt 1 and whole after attempt 2 is a result like any other, and is not counted broken."""
        for name, end, options in (("smoke-1", 0, []), ("smoke-2", 3, ["--partial"])):
            self.search(name, f"f = work / 'modes' / '{name}.json'\nagain = (work.parent / '{name}.n')\n"
                              "f.write_text('{\"a\": 1}' if again.exists() else '{')\n"
                              f"sys.exit({end} if again.exists() else again.touch() or 3)", wait=False)
            self.wait(name, 11)
            self.assertEqual(self.pcpy("resume", name)[0], 0)
            self.wait(name, 11 if end else 0)
            code, lines = self.fetch(name, *options)
            self.assertEqual((code, len(lines)), (1 if end else 0, 1), lines)
            self.assertTrue(lines[0].endswith(": 1 of 1 files verified; adopted 1, same 0, held 0, broken 0"), lines)
            self.assertEqual((self.near / "modes" / f"{name}.json").read_text(encoding="utf-8"), '{"a": 1}')
            self.assertFalse(self.is_open(name))

    def test_runs_says_that_a_fetch_check_failed(self):
        self.search("smoke-1", "(work / 'modes' / 'bad.json').write_text('{')")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, self.is_open()), (1, False), lines)
        self.assertRegex(self.pcpy("runs")[1][-1], r"; fetched, check failed$")
        self.assertEqual(self.pcpy("inputs", "--prune")[0], 0)
        self.begin("smoke-2", "sys.exit(1)")
        self.wait("smoke-2", 11)
        self.assertEqual(self.fetch("smoke-2")[0], 1)
        self.assertRegex(self.pcpy("runs")[1][-1], r"; fetched, check failed; gap \S+$")
        (self.work / "pc-runs" / "smoke-1" / "fetch.json").unlink()  # not fetched by this machine, or not kept
        self.assertRegex(self.pcpy("runs")[1][0], r"; fetched$")

    def test_partial_is_for_a_run_that_did_not_end_well(self):
        self.search("smoke-1", self.CUT)
        code, lines = self.fetch("smoke-1", "--partial")
        self.assertEqual((code, len(lines), self.is_open()), (2, 1, True))
        self.assertIn("ended with exit 0", lines[0])
        self.search("smoke-2", "import time; time.sleep(60)", wait=False)
        self.until(lambda: self.state("smoke-2") == "running")
        self.assertEqual(self.fetch("smoke-2", "--partial"), (5, ["fetch: smoke-2 is running"]))

    def test_a_check_that_failed_is_fetched(self):
        self.begin("smoke-1", "print('151 of 152')\nsys.exit(1)")
        self.wait("smoke-1", 11)
        self.assertEqual(self.fetch("smoke-1"),
                         (1, ["fetch smoke-1: ended with exit 1; log only; new files: 0, not fetched"]))
        self.assertEqual((self.work / "pc-runs" / "smoke-1" / "log.txt").read_text(encoding="utf-8"), "151 of 152\n")
        self.assertFalse(self.is_open())

    def test_classes(self):
        for rel, text in (("modes/same.json", "{}"), ("modes/other.json", "[1]")):
            (self.near / rel).parent.mkdir(exist_ok=True)
            (self.near / rel).write_text(text, encoding="utf-8")
        self.pcpy("inputs", "--push")
        (self.near / "modes" / "deep").mkdir()
        (self.near / "modes" / "deep" / "taken.json").write_text("[2]", encoding="utf-8")
        (self.far / "modes" / "deep").mkdir()
        (self.far / "modes" / "deep" / "taken.json").write_text("[2]", encoding="utf-8")
        self.search("smoke-1", "import os\ndef put(rel, text='{}'):\n    p = work / rel\n"
                               "    p.parent.mkdir(parents=True, exist_ok=True)\n    p.write_text(text)\n"
                               "put('modes/deep/new.json', '{\"a\": 1}')\nput('modes/same.json')\n"
                               "put('modes/deep/taken.json', '[3]')\nput('modes/half.json', '{')\nput('odd/notes.txt')\n"
                               "put('x/adopted.txt')\n"
                               "put('run_cost/rates.json')\nput('logs/a.log')\nput('modes/a.lock')\n"
                               "put('history/spool/ab-0.jsonl', 'x' * 100)\n"
                               "put('keys/new.uid')\nput('modes/new.db')\n", "--adopt", "afk-work/x/**")
        code, lines = self.fetch("smoke-1")
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["fetch smoke-1: 6 of 6 files verified; adopted 2, same 1, held 2, broken 1",
                                 "spool: 1 files, 0.0 MB, still on the PC (scripts/pc.py spool smoke-1)",
                                 "never fetched: 2: afk-work/keys/new.uid, afk-work/modes/new.db"])
        self.assertEqual((self.near / "modes" / "deep" / "new.json").read_text(encoding="utf-8"), '{"a": 1}')
        self.assertTrue((self.near / "x" / "adopted.txt").exists())
        self.assertEqual((self.near / "modes" / "deep" / "taken.json").read_text(encoding="utf-8"), "[2]")
        self.assertEqual(self.inbox(), {"afk-work/modes/deep/taken.json", "afk-work/modes/half.json",
                                        "afk-work/odd/notes.txt"})
        self.assertEqual([p.name for p in self.near.rglob(".pc-new-*")], [])
        for name in ("keys", "history", "run_cost", "logs/a.log", "modes/new.db", "modes/half.json"):
            self.assertFalse((self.near / name).exists(), name)
        self.assertFalse(self.is_open())
        self.assertEqual(self.fetch("smoke-1"), (1, lines))  # the same totals, and nobody was asked
        self.assertEqual(self.sent, [])

    def test_a_result_that_would_leave_the_work_folders_is_held(self):
        beside = self.tmp / "other-project"
        beside.mkdir()
        (self.near / "modes").mkdir()
        (self.near / "other").mkdir()
        (self.near / "modes" / "in").symlink_to("../other")
        self.search("smoke-1", "for f in ('l/package.json', 'in/a.json'):\n    p = work / 'modes' / f\n"
                               "    p.parent.mkdir()\n    p.write_text('{}')")
        (self.near / "modes" / "l").symlink_to("../../other-project")  # after the start, which refuses it (R10)
        self.assertEqual(self.fetch("smoke-1"),
                         (1, ["fetch smoke-1: 2 of 2 files verified; adopted 1, same 0, held 1, broken 0"]))
        self.assertEqual(list(beside.iterdir()), [])
        self.assertEqual(self.inbox(), {"afk-work/modes/l/package.json"})
        self.assertTrue((self.near / "other" / "a.json").exists())

    def test_a_result_behind_a_link_to_a_folder_that_never_travels_is_held(self):
        for name in ("modes", "keys", "env7"):
            (self.near / name).mkdir()
        self.search("smoke-1", "for f in ('k', 'e'):\n    p = work / 'modes' / f / 'n.json'\n    p.parent.mkdir()\n"
                               "    p.write_text('{}')")
        (self.near / "modes" / "k").symlink_to("../keys")  # after the start, which refuses them (R10)
        (self.near / "modes" / "e").symlink_to("../env7")
        self.assertEqual(self.fetch("smoke-1"),
                         (1, ["fetch smoke-1: 2 of 2 files verified; adopted 0, same 0, held 2, broken 0"]))
        self.assertEqual([*(self.near / "keys").iterdir(), *(self.near / "env7").iterdir()], [])

    def test_a_result_with_a_name_that_never_travels_is_held(self):
        self.search("smoke-1", "(work / 'modes' / 'accounts.json').write_text('{}')")
        self.assertEqual(self.fetch("smoke-1"),
                         (1, ["fetch smoke-1: 1 of 1 files verified; adopted 0, same 0, held 1, broken 0"]))
        self.assertFalse((self.near / "modes" / "accounts.json").exists())
        self.assertEqual(self.inbox(), {"afk-work/modes/accounts.json"})

    def test_a_held_result_is_pruned_before_the_next_start(self):
        (self.near / "modes").mkdir()
        (self.near / "modes" / "a.json").write_text("{}", encoding="utf-8")
        self.pcpy("inputs", "--push")
        self.search("smoke-1", "(work / 'modes' / 'notes.txt').write_text('n')")
        self.assertIn("held 1", self.fetch("smoke-1")[1][0])
        self.refuse(6, name="smoke-2", word=", 1 pc-only (R10; scripts/pc.py inputs --prune)")
        self.assertEqual(self.pcpy("inputs", "--prune")[1][0], "pruned: 1 files, now in trash/1")
        self.begin("smoke-2")

    def changing(self, verb, change, times=None):
        """A transport whose replies to `verb` go through `change(data, download)`, the first `times` of them."""
        left = [times]
        asked = self.asked = []

        class Changing(self.transport):
            def call(self, v, *a, **k):
                if v == "chunk":
                    asked.append(k["n"])
                data, download = super().call(v, *a, **k)
                if v == verb and left[0] != 0:
                    left[0] = left[0] and left[0] - 1
                    return change(data, download)
                return data, download
        return Changing

    def test_a_member_with_another_sha256(self):
        self.search("smoke-1", "[(work / 'modes' / f).write_text('{}') for f in ('a.json', 'b.json')]")

        def wrong(data, download):
            data["members"]["afk-work/modes/a.json"][1] = "0" * 64
            return data, download
        code, lines = self.fetch("smoke-1", transport=self.changing("pack", wrong))
        self.assertEqual((code, lines), (1, ["fetch smoke-1: 1 of 2 files verified; adopted 1, same 0, held 0, broken 0"]))
        self.assertFalse((self.near / "modes" / "a.json").exists())
        self.assertTrue(self.is_open())
        self.assertEqual(self.fetch("smoke-1"),
                         (0, ["fetch smoke-1: 2 of 2 files verified; adopted 1, same 1, held 0, broken 0"]))

    def big(self):
        """A run whose archive has three pieces (random bytes do not get smaller)."""
        self.search("smoke-1", "import os\n(work / 'big.bin').write_bytes(os.urandom(9_000_000))")

    def test_a_fetch_that_was_cut_goes_on(self):
        self.big()

        def cut(data, download):
            if len(self.asked) == 3:
                raise pc.PcError("the PC gave no answer (exit 255)")
            return data, download
        self.assertEqual(self.fetch("smoke-1", transport=self.changing("chunk", cut))[0], 3)
        self.assertEqual(self.asked, [0, 1, 2])
        self.assertTrue(self.is_open())
        code, lines = self.fetch("smoke-1", transport=self.changing("none", None))
        self.assertEqual(self.asked, [2])
        self.assertEqual((code, lines), (1, ["fetch smoke-1: 1 of 1 files verified; adopted 0, same 0, held 1, broken 0"]))
        self.assertEqual((self.work / "pc-runs" / "smoke-1" / "inbox" / "afk-work" / "big.bin").read_bytes(),
                         (self.far / "big.bin").read_bytes())

    def test_a_piece_that_changed_here_is_asked_for_again(self):
        self.big()

        def cut(data, download):
            raise pc.PcError("the PC gave no answer (exit 255)")
        self.assertEqual(self.fetch("smoke-1", transport=self.changing("pack", cut))[0], 3)
        with mock.patch.object(pc.Results, "members", side_effect=pc.PcError("stopped after the download")):
            self.assertEqual(self.fetch("smoke-1")[0], 3)
        with open(self.work / "pc-runs" / "smoke-1" / "fetch.tar.gz", "r+b") as f:
            f.seek(pc_remote.CHUNK + 5)
            f.write(b"damaged")
        self.assertEqual(self.fetch("smoke-1", transport=self.changing("none", None))[0], 1)
        self.assertEqual(self.asked, [1, 2])

    def test_the_last_call_does_not_arrive(self):
        self.search("smoke-1", "(work / 'modes' / 'a.json').write_text('{}')")

        def cut(data, download):
            raise pc.PcError("the PC gave no answer (exit 255)")
        self.assertEqual(self.fetch("smoke-1", transport=self.changing("shipped", cut))[0], 3)
        self.assertTrue((self.root / "runs" / "smoke-1" / "fetched").exists())
        self.assertFalse((self.work / "pc-runs" / "smoke-1" / "fetched").exists())
        self.assertEqual(self.fetch("smoke-1"),
                         (0, ["fetch smoke-1: 1 of 1 files verified; adopted 0, same 1, held 0, broken 0"]))
        self.assertFalse(self.is_open())

    def test_a_damaged_chunk_is_asked_for_twice(self):
        self.search("smoke-1", "(work / 'modes' / 'a.json').write_text('{}')")

        def damaged(data, download):
            raise pc.Damaged("the download arrived damaged")
        self.assertEqual(self.fetch("smoke-1", transport=self.changing("chunk", damaged))[0], 3)
        self.assertEqual(self.asked, [0, 0])
        self.assertEqual(self.fetch("smoke-1", transport=self.changing("chunk", damaged, times=1))[0], 0)
        self.assertEqual(self.asked, [0, 0])

    def test_r14_the_tree_has_other_code(self):
        self.search("smoke-1", "(work / 'modes' / 'a.json').write_text('{}')")
        self.commit(self.mac, {"docs/a.md": "b"})
        ahead = self.repository("ahead", {**RUN_TREE, "tools/history.py": "def engine_digest():\n    return 'engine-2'\n"})
        subprocess.run([str(self.uv), "sync", "--locked"], cwd=ahead, check=True,
                       env={**os.environ, "PATH": f"{self.uv.parent}{os.pathsep}{os.environ['PATH']}"})
        code, lines = self.main("fetch", "smoke-1", "--tree", str(ahead), transport=self.transport)
        self.assertEqual((code, len(lines)), (1, 1))
        self.assertIn("1 of 1 files verified; nothing adopted: the tree here has other engine than the run (R14)", lines[0])
        self.assertEqual(self.inbox(), {"afk-work/modes/a.json"})
        self.assertFalse((self.near / "modes" / "a.json").exists())
        self.assertTrue(self.is_open())
        code, lines = self.fetch("smoke-1")  # a docs commit ahead
        self.assertEqual((code, lines), (0, ["fetch smoke-1: 1 of 1 files verified; adopted 1, same 0, held 0, broken 0"]))
        self.assertNotIn("chunk", self.sent)
        self.assertEqual(self.inbox(), set())

    def test_a_live_or_queued_run_is_not_fetched(self):
        self.search("first", "import time; time.sleep(60)", wait=False)
        self.search("second", "", "--after", "first", wait=False)
        for name in ("first", "second"):
            for verb in ("fetch", "spool", "drop"):
                code, lines = self.pcpy(verb, name, *(["--tree", str(self.mac)] if verb == "fetch" else []))
                self.assertEqual((code, len(lines)), (5, 1), (verb, name))
        self.assertTrue(self.is_open("first"))

    def test_a_check_brings_its_log_only(self):
        self.begin("smoke-1", "print('152 of 152')\n(work / 'modes' / 'a.json').write_text('{}')\n"
                              "(work / 'stray.txt').write_text('x')\n(work / 'modes' / 'b.json').write_text('{}')")
        self.wait("smoke-1")
        self.assertEqual(self.fetch("smoke-1"), (0, ["fetch smoke-1: log only; new files: 3, not fetched",
                                                     "  afk-work/modes 2, afk-work/stray.txt 1"]))
        self.assertEqual((self.work / "pc-runs" / "smoke-1" / "log.txt").read_text(encoding="utf-8"), "152 of 152\n")
        self.assertFalse((self.near / "modes").exists())
        self.assertFalse(self.is_open())

    def test_runs_of_a_chain_get_their_own_files(self):
        self.search("first", "import time\nwhile not (work / 'go').exists(): time.sleep(0.05)\n"
                             "(work / 'modes' / 'first.json').write_text('{}')", wait=False)
        self.search("second", "(work / 'modes' / 'second.json').write_text('{}')", "--after", "first", wait=False)
        (self.far / "go").touch()
        self.wait("second")
        for name, held in (("first", 1), ("second", 0)):  # `go` fell into the time of the first
            _, lines = self.fetch(name)
            self.assertIn(f"adopted 1, same 0, held {held}, broken 0", lines[0])
            self.assertEqual({p.name for p in (self.near / "modes").iterdir()},
                             {"first.json"} if name == "first" else {"first.json", "second.json"})

    def ended_with_3(self, name, script):
        """A run that is over and may be resumed, whatever ran after it."""
        self.search(name, script)
        path = self.root / "runs" / name / "attempt-1.json"
        path.write_text(json.dumps({**self.record(name), "exit": 3}), encoding="utf-8")

    def test_a_run_resumed_after_another_waits_for_it(self):
        self.ended_with_3("first", "(work / 'modes' / 'first.json').write_text('{}')")
        self.search("second", "(work / 'modes' / 'second.json').write_text('{}')")
        code, lines = self.pcpy("resume", "first")
        self.assertEqual((code, len(lines)), (5, 1))
        self.assertIn("fetch second first", lines[0])
        self.assertFalse((self.root / "runs" / "first" / "attempt-2.json").exists())
        self.assertIn("adopted 1,", self.fetch("second")[1][0])
        self.assertEqual(self.pcpy("resume", "first")[0], 0)
        self.wait("first")
        self.assertIn("1 of 1 files verified; adopted 1,", self.fetch("first")[1][0])

    def test_a_resumed_run_whose_record_cannot_be_read_keeps_its_files(self):
        """Over the Mac's path too; and the record of another run that cannot be read either is no hindrance."""
        self.ended_with_3("first", "(work / 'modes' / 'first.json').write_text('{}')")
        self.search("second", "(work / 'modes' / 'second.json').write_text('{}')")
        self.assertEqual(self.fetch("second")[0], 0)
        self.assertEqual(self.pcpy("resume", "first")[0], 0)
        self.wait("first")
        for name, n in (("first", 2), ("second", 1)):
            (self.root / "runs" / name / f"attempt-{n}.json").write_text("{", encoding="utf-8")
        self.assertIn("1 of 1 files verified; adopted 1,", self.fetch("first", "--partial")[1][0])
        self.assertEqual(self.pcpy("runs")[0], 0)

    def test_no_damaged_record_of_another_run_hinders_a_drop(self):
        self.search("other", "")
        file = self.root / "runs" / "other" / "attempt-1.json"
        whole = file.read_text(encoding="utf-8")
        for n, (text, mode) in enumerate((("null", 0o600), ("5", 0o600), ('"began"', 0o600), ('{"began": "x"}', 0o600),
                                          (NESTED, 0o600), (whole, 0)), 1):
            with self.subTest(text=text[:9], mode=mode):
                self.search(f"run-{n}", "")
                (self.root / "runs" / f"run-{n}" / "attempt-1.json").write_text("{", encoding="utf-8")
                file.write_text(text, encoding="utf-8")
                file.chmod(mode)
                code, lines = self.pcpy("drop", f"run-{n}", "--keep")
                file.chmod(0o600)
                file.write_text(whole, encoding="utf-8")
                self.assertEqual(code, 0, lines)

    def test_a_reserved_attempt_whose_record_cannot_be_read_never_begins(self):
        self.ended_with_3("first", "")
        with mock.patch.object(self.transport, "anchor", lambda *_: None):
            self.transport(pc.load_config()).call("resume", name="first")
        folder = self.root / "runs" / "first"
        (folder / "attempt-2.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.pcpy("drop", "first", "--keep")[0], 0)
        self.assertFalse(pc_remote.take(folder, 2))
        self.assertNotIn("began", self.record("first", 2))

    def test_two_records_of_a_run_that_cannot_be_read(self):
        self.ended_with_3("first", "(work / 'modes' / 'first.json').write_text('{')")
        with mock.patch.object(self.transport, "anchor", lambda *_: None):
            self.transport(pc.load_config()).call("resume", name="first")
        for n in (1, 2):
            (self.root / "runs" / "first" / f"attempt-{n}.json").write_text("{", encoding="utf-8")
        code, lines = self.pcpy("drop", "first", "--keep")
        self.assertEqual(code, 0, lines)
        self.assertFalse((self.far / "modes" / "first.json").exists())  # it is known to be the run's
        self.assertIn("ended", self.record("first", 1))
        code, lines = self.pcpy("runs")
        self.assertEqual(code, 0, lines)

    def test_a_damaged_record_of_an_earlier_attempt_does_not_hinder_a_live_one(self):
        self.ended_with_3("first", "import time; time.sleep(0 if not (work / 'modes' / 'again').exists() else 60)")
        (self.far / "modes" / "again").touch()
        self.assertEqual(self.pcpy("resume", "first")[0], 0)
        self.until(lambda: "began" in self.record("first", 2))
        (self.root / "runs" / "first" / "attempt-1.json").write_text("{", encoding="utf-8")
        for verb in (("look", "first"), ("runs",)):
            code, lines = self.pcpy(*verb)
            self.assertEqual(code, 10 if verb[0] == "look" else 0, lines)
        self.assertEqual(self.state("first"), "running")
        self.assertEqual(self.pcpy("stop", "first")[1], ["first: attempt 2 stopped"])

    def test_stop_from_another_machine_with_a_record_that_cannot_be_read(self):
        """No look at the record comes first there, so the helper says what works; and the run is not told to be stopped."""
        self.search("smoke-1", "import time; time.sleep(60)", wait=False)
        file = self.root / "runs" / "smoke-1" / "attempt-1.json"
        self.until(lambda: file.exists() and "began" in self.record("smoke-1"))
        pid = self.record("smoke-1")["pid"]
        self.addCleanup(lambda: pc_remote.group_size(pid) and os.killpg(pid, signal.SIGKILL))
        for text in ("{", "{}", NESTED, None):
            with self.subTest(text and text[:9]):
                file.unlink()
                file.write_text(text, encoding="utf-8") if text else file.symlink_to("gone")
                code, lines = self.pcpy("stop", "smoke-1")
                self.assertEqual((code, len(lines)), (3, 1), lines)
                for word in ("the record of smoke-1 cannot be read", "`drop smoke-1 --keep`", "do not resume it"):
                    self.assertIn(word, lines[0])
                self.assertEqual(file.read_text(encoding="utf-8") if text else os.readlink(file), text or "gone")
                code, lines = self.pcpy("drop", "smoke-1", "--keep")
                self.assertEqual(code, 5, lines)
                self.assertIn(str(pid), lines[0])
                self.assertIn("kill -KILL", lines[0])
        os.killpg(pid, signal.SIGKILL)
        self.until(lambda: not pc_remote.group_size(pid))
        code, lines = self.pcpy("drop", "smoke-1", "--keep")
        self.assertEqual(code, 0, lines)

    def test_a_run_resumed_after_another_without_files(self):
        self.ended_with_3("first", LATER + "(work / 'modes' / 'first.json').write_text('{}')\n"
                                           "later(work / 'modes' / 'first.json')")
        self.search("second", "")
        self.assertEqual(self.pcpy("resume", "first")[0], 0)
        self.wait("first")
        self.assertIn("1 of 1 files verified; adopted 1,", self.fetch("first")[1][0])

    def test_members_that_are_refused(self):
        self.search("smoke-1", "(work / 'modes' / 'a.json').write_text('{}')")
        link = tarfile.TarInfo("afk-work/modes/a.json")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/hosts"
        for bad in ("/tmp/x.json", "afk-work/modes/../../x.json", "afk-work/keys/a.uid", "afk-work/run_cost/a.json",
                    "run/other", "elsewhere/x.json", link):
            out, member = io.BytesIO(), bad if isinstance(bad, tarfile.TarInfo) else tarfile.TarInfo(bad)
            with tarfile.open(fileobj=out, mode="w:gz") as tar:
                tar.addfile(member, io.BytesIO(b""))
            data = out.getvalue()
            empty = [0, hashlib.sha256().hexdigest()]

            def packed(reply, _):
                return {**reply, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                        "members": {member.name: empty}}, b""

            class Bad(self.changing("pack", packed)):
                def call(self, verb, *a, **k):
                    return ({}, data) if verb == "chunk" else super().call(verb, *a, **k)
            code, lines = self.fetch("smoke-1", transport=Bad)
            self.assertEqual((code, len(lines)), (3, 1), bad)
            self.assertIn("refused", lines[0])
            self.assertTrue(self.is_open())
            self.assertFalse((self.near / "modes").exists())

    SPOOL = ("(work / 'history' / 'spool').mkdir(exist_ok=True)\n"
             "for f in ('ab-0', 'ab-77', 'cd-5'):\n    (work / 'history' / 'spool' / (f + '.jsonl')).write_text(f)\n")

    def test_spool_plan_fetches_nothing(self):
        self.search("smoke-1", self.SPOOL)
        self.assertEqual(self.pcpy("spool", "smoke-1", "--plan"),
                         (0, ["spool smoke-1: 3 files, 0.0 MB; nothing fetched"]))
        (self.work / "pc-runs" / "link.json").write_text('{"down_mb_s": 0.5}', encoding="utf-8")
        self.assertEqual(self.pcpy("spool", "smoke-1", "--plan"),
                         (0, ["spool smoke-1: 3 files, 0.0 MB, at most 1 min; nothing fetched"]))
        self.assertNotIn("chunk", self.sent)
        self.assertFalse((self.work / "history").exists())

    def test_spool(self):
        self.search("smoke-1", self.SPOOL)
        moves, real = [], os.replace

        def replace(a, b):
            if Path(b).parent.name == "spool":
                moves.append(Path(b).name)
                self.assertEqual(Path(a).parent, self.work / "history" / "incoming" / "smoke-1")
            return real(a, b)
        swept = subprocess.CompletedProcess([], 0, "a\nruns merged 1, live 0\n", "")
        real_run = subprocess.run

        def run(argv, **k):
            if "tools.history" in argv:
                self.assertEqual(argv[1:], ["-m", "tools.history", "--dir", str(self.work / "history"), "sweep"])
                return swept
            return real_run(argv, **k)
        with mock.patch.object(pc.os, "replace", replace), mock.patch.object(pc.subprocess, "run", run):
            code, lines = self.pcpy("spool", "smoke-1")
        self.assertEqual((code, lines), (0, ["spool smoke-1: 3 of 3 files verified, 1 without their run's first file "
                                             "(history/incoming); runs merged 1, live 0",
                                             "cross-check: none, the run is older than the PC's own replay"]))
        self.assertEqual(moves, ["ab-0.jsonl", "ab-77.jsonl"])
        self.assertEqual([p.name for p in (self.work / "history" / "incoming" / "smoke-1").iterdir()], ["cd-5.jsonl"])
        self.assertEqual(list((self.far / "history" / "spool").iterdir()), [])
        self.assertEqual(len(list((self.far / "history" / "outbox-smoke-1").iterdir())), 3)
        self.sent.clear()
        self.assertEqual(self.pcpy("spool", "smoke-1"), (0, lines))
        self.assertEqual(self.sent, ["pack"])
        self.assertEqual(self.fetch("smoke-1")[0], 0)  # in either order; the outbox is not a result

    def test_spool_with_the_real_sweep(self):
        head = json.dumps({"k": "run", "run_id": "ab", "host": "another", "pid": _dead_pid()})
        self.search("smoke-1", "(work / 'history' / 'spool').mkdir(exist_ok=True)\n"
                               f"(work / 'history' / 'spool' / 'ab-0.jsonl').write_text({head!r} + '\\n')")
        self.assertEqual(self.fetch("smoke-1")[0], 0)
        code, lines = self.pcpy("spool", "smoke-1")  # after the fetch
        self.assertEqual(code, 0, lines)
        self.assertIn("1 of 1 files verified, 0 without their run's first file (history/incoming); runs merged 1", lines[0])
        self.assertTrue((self.work / "history" / "battles.db").exists())

    def test_drop(self):
        self.search("smoke-1", "(work / 'modes' / 'a.json').write_text('{}')")
        self.assertEqual(self.pcpy("drop", "smoke-1"), (0, ["smoke-1: dropped; 1 files moved to trash/1"]))
        self.assertFalse(self.is_open())
        self.assertFalse((self.clone / ".claude" / "worktrees" / "run-smoke-1").exists())
        self.assertTrue((self.root / "trash" / "1" / "afk-work" / "modes" / "a.json").exists())
        self.assertEqual(self.fetch("smoke-1")[0], 4)
        self.assertEqual(self.pcpy("drop", "smoke-1"), (0, ["smoke-1: dropped"]))
        self.assertIn("; dropped", self.pcpy("runs")[1][0])
        self.assertEqual(self.pcpy("runs", "--local")[1], ["pc runs not fetched: 0"])

    PUT = ("def put(rel, text='{}'):\n    p = work / rel\n    p.parent.mkdir(parents=True, exist_ok=True)\n"
           "    p.write_text(text)\n")

    def trash(self, n=1):
        folder = self.root / "trash" / str(n)
        return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}

    def test_drop_moves_what_the_run_wrote(self):
        self.search("smoke-1", self.PUT + "put('canary/smoke-1/a b.json')\nput('canary/smoke-1/deep/\u00e9.json')\n"
                                          "put('history/spool/ab-0.jsonl')\nput('logs/a.log')\nput('run_cost/rates.json')\n"
                                          "put('keys/new.uid')")
        self.assertEqual(self.pcpy("drop", "smoke-1"), (0, ["smoke-1: dropped; 3 files moved to trash/1"]))
        self.assertEqual(self.trash(), {"afk-work/canary/smoke-1/a b.json", "afk-work/canary/smoke-1/deep/\u00e9.json",
                                        "afk-work/history/spool/ab-0.jsonl"})
        self.assertFalse((self.far / "canary").exists())
        for rel in ("logs/a.log", "run_cost/rates.json", "keys/new.uid", "history/SPOOL_ONLY", "modes"):
            self.assertTrue((self.far / rel).exists(), rel)
        self.assertEqual(self.pcpy("drop", "smoke-1"), (0, ["smoke-1: dropped"]))
        (self.far / "keys" / "new.uid").unlink()  # in the scope, and only the PC has it (R10)
        self.search("smoke-2", self.PUT + "put('modes/b.json')")
        self.assertEqual(self.pcpy("drop", "smoke-2"), (0, ["smoke-2: dropped; 1 files moved to trash/2"]))
        self.assertEqual((self.trash(2), self.far.is_dir(), len(self.trash())), ({"afk-work/modes/b.json"}, True, 3))

    INDEX = ("put('modes/a.json')\nput('modes/index.json')\nput('share/9/index.json')\n"
             "put('share/a-name/9/index.json')\n")

    def test_the_share_index_stays_on_the_pc(self):
        self.search("smoke-1", self.PUT + self.INDEX)
        self.assertEqual(self.fetch("smoke-1"),
                         (0, ["fetch smoke-1: 2 of 2 files verified; adopted 2, same 0, held 0, broken 0"]))
        packed = json.loads((self.root / "runs" / "smoke-1" / "pack-results.json").read_text(encoding="utf-8"))
        self.assertEqual(set(packed["members"]), {"afk-work/modes/a.json", "afk-work/modes/index.json"})
        self.assertTrue((self.far / "share" / "9" / "index.json").exists())
        self.assertEqual(pc_remote.classify("afk-work-hotupdate/lineup/index.json", ("afk-work*/lineup/*.json",)), "adopt")
        self.search("smoke-2", self.PUT + "put('share/9/picture.png')")
        self.assertEqual(self.fetch("smoke-2"),
                         (1, ["fetch smoke-2: 1 of 1 files verified; adopted 0, same 0, held 1, broken 0"]))

    def test_a_lineup_result_is_adopted_from_an_accounts_modes_folder(self):
        """OPT-76: where /modes reads; any other place is held."""
        for path, want in (("afk-work-hotupdate/lineup/a.json", "adopt"), ("afk-work/modes/a1/event.json", "adopt"),
                           ("afk-work-hotupdate/modes/a1/event.json", "adopt"), ("afk-work/modes/a.json", "held"),
                           ("afk-work/modes/a1/b/c.json", "held"), ("afk-work/modes/a1/a.png", "held"),
                           ("afk-work/studies/a1/a.json", "held")):
            self.assertEqual(pc_remote.classify(path, pc.MODULES["tools.lineup"]["adopt"]), want, path)

    def test_drop_leaves_the_share_index(self):
        self.search("smoke-1", self.PUT + self.INDEX)
        self.assertEqual(self.pcpy("drop", "smoke-1"), (0, ["smoke-1: dropped; 2 files moved to trash/1"]))
        self.assertEqual(len(list((self.far / "share").rglob("index.json"))), 2)

    def test_drop_keeps_what_changed_since(self):
        self.search("smoke-1", self.PUT + "put('modes/a.json')\nput('modes/b.json')")
        (self.far / "modes" / "b.json").write_text("[1]", encoding="utf-8")
        later(self.root, self.far / "modes" / "b.json")
        self.assertEqual(self.pcpy("drop", "smoke-1"),
                         (0, ["smoke-1: dropped; 1 files moved to trash/1; 1 kept: changed since"]))
        self.assertEqual((self.trash(), (self.far / "modes" / "b.json").exists()), ({"afk-work/modes/a.json"}, True))

    def test_drop_of_one_run_leaves_the_files_of_the_next(self):
        self.search("first", self.PUT + "put('modes/a.json')\nput('modes/b.json')")
        self.search("second", self.PUT + "put('modes/b.json', '[2]')\nput('modes/c.json')")
        self.assertEqual(self.pcpy("drop", "first")[1],
                         ["first: dropped; 1 files moved to trash/1; 1 kept: changed since"])
        self.assertIn("adopted 2,", self.fetch("second")[1][0])

    def test_drop_with_nothing_to_move(self):
        self.search("smoke-1")
        self.assertEqual(self.pcpy("drop", "smoke-1"), (0, ["smoke-1: dropped"]))
        self.search("smoke-2", self.PUT + "put('modes/a.json')")
        self.assertEqual(self.fetch("smoke-2")[0], 0)
        self.assertEqual(self.pcpy("drop", "smoke-2"), (0, ["smoke-2: fetched"]))
        self.assertTrue((self.far / "modes" / "a.json").exists())
        self.assertEqual(list(self.root.glob("trash/*")), [])

    def test_a_dropped_rerun_is_sent_again(self):
        (self.near / "modes").mkdir(exist_ok=True)
        (self.near / "modes" / "a.json").write_text("[1]", encoding="utf-8")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        self.search("smoke-1", self.PUT + "put('modes/a.json', '[2]')")
        self.assertEqual(self.pcpy("drop", "smoke-1")[1], ["smoke-1: dropped; 1 files moved to trash/1"])
        code, lines = self.pcpy("inputs")
        self.assertEqual(code, 6)
        self.assertIn(", 1 to send", lines[0])

    def test_runs_started_by_hand_are_left_alone(self):
        hand = self.root / "runs" / "by-hand"
        hand.mkdir()
        (hand / "attempt-1.log").write_text("x", encoding="utf-8")
        (hand / "before.json.gz").write_bytes(b"not ours")
        self.search("smoke-1", "(work / 'modes' / 'a.json').write_text('{}')")
        for verb in ("fetch", "spool", "drop"):
            self.assertEqual(self.pcpy(verb, "by-hand")[0], 2)
        for verb in ("pack", "chunk", "shipped", "drop", "spooled"):  # the PC's half refuses by itself too
            with self.assertRaises(pc.PcError) as e:
                self.pc.call(verb, name="by-hand", what="results", n=0)
            self.assertEqual(e.exception.code, 2)
        self.assertEqual(self.fetch("smoke-1")[0], 0)
        self.assertEqual([line.split(":")[0] for line in self.pcpy("runs")[1]], ["smoke-1"])
        self.assertEqual({p.name for p in hand.iterdir()}, {"attempt-1.log", "before.json.gz"})


class OwnTest(ResultBase):
    """Which files are a run's own: those of the last attempt that really ran, and of the ones before it."""
    # The attempt's number `n`, counted outside the work folders, and a way to write a result.
    HEAD = ("c = work.parent / (Path.cwd().name + '.n')\nn = int(c.read_text()) + 1 if c.exists() else 1\n"
            "c.write_text(str(n))\n" + LATER +
            "def put(name):\n    p = work / 'modes' / (name + '.json')\n    p.write_text('{}')\n    later(p)\n")

    def run_one(self, name, script, code=0):
        self.search(name, self.HEAD + script, wait=False)
        self.wait(name, code)

    def again(self, name, code=0):
        self.assertEqual(self.pcpy("resume", name)[0], 0)
        self.wait(name, code)

    def reserve_and_stop(self, name):
        self.pc.call("resume", name=name)
        self.assertEqual(self.pcpy("stop", name)[0], 0)

    def no_anchor(self, name):
        with mock.patch.object(self.transport, "anchor"), mock.patch.object(pc, "START_WAIT", 0.2):
            self.assertEqual(self.pcpy("resume", name)[0], 3)

    @contextlib.contextmanager
    def let_through(self, name):
        """`resume` waits for the fetch of a run that ran later. A helper from before that rule did not, and its attempts
        can still be there: `name` counts as fetched while the attempt is made."""
        mark = self.root / "runs" / name / "fetched"
        mark.touch()
        yield
        mark.unlink()

    def new(self, name):
        return int(re.search(r"new files: (\d+)", self.pcpy("look", name)[1][1])[1])

    def adopted(self, *names):
        self.assertEqual({p.name for p in (self.near / "modes").glob("*")}, {f"{n}.json" for n in names})

    def one(self, name, how="stopped", n=1, partial=True):
        head = f"fetch {name} (partial, {how})" if partial else f"fetch {name}"
        return (int(partial), [f"{head}: {n} of {n} files verified; adopted {n}, same 0, held 0, broken 0"])

    def test_an_attempt_that_never_ran_does_not_widen_the_run(self):
        names = []
        for i, end in enumerate((self.reserve_and_stop, self.no_anchor)):
            for order in ((0, 1), (1, 0)):
                a, b = f"a-{i}{order[0]}", f"b-{i}{order[0]}"
                self.run_one(f"first-{a}", f"put('{a}')\nsys.exit(3)", 11)
                self.run_one(f"second-{b}", f"put('{b}')")
                with self.let_through(f"second-{b}"):
                    end(f"first-{a}")
                self.assertEqual((self.new(f"first-{a}"), self.new(f"second-{b}")), (1, 1))
                calls = [(a, f"first-{a}", True), (b, f"second-{b}", False)]
                for file, name, partial in (calls[k] for k in order):
                    self.assertEqual(self.fetch(name, *["--partial"] * partial), self.one(name, partial=partial))
                    names.append(file)
                    self.adopted(*names)

    def test_drop_after_an_attempt_that_never_ran(self):
        for n, end in enumerate((self.reserve_and_stop, self.no_anchor), 1):
            self.run_one(f"first-{n}", f"put('a-{n}')\nsys.exit(3)", 11)
            self.run_one(f"second-{n}", f"put('b-{n}')")
            with self.let_through(f"second-{n}"):
                end(f"first-{n}")
            self.assertEqual(self.pcpy("drop", f"first-{n}"), (0, [f"first-{n}: dropped; 1 files moved to trash/{n}"]))
            self.assertTrue((self.root / "trash" / str(n) / "afk-work" / "modes" / f"a-{n}.json").exists())
            self.assertEqual(self.fetch(f"second-{n}"), self.one(f"second-{n}", partial=False))

    def test_the_clock_is_set_back_while_a_run_ends(self):
        """WSL's clock goes back by a second again and again, so the last file of a run may be stamped later than its end,
        and than the snapshot of the next run."""
        late = "import os, time\ndef late(name): put(name); os.utime(work / 'modes' / (name + '.json'), (time.time() + 5,) * 2)\n"
        self.search("first", self.HEAD + late + "late('a')", wait=False)
        self.search("second", self.HEAD.replace(".name + '.n'", ".name + '.m'") + late + "late('b')", "--after", "first",
                    wait=False)
        self.wait("second")
        self.assertEqual((self.new("first"), self.new("second")), (1, 1))
        self.assertEqual([self.fetch(name)[0] for name in ("first", "second")], [0, 0])
        for name, end in (("stopped", lambda: self.pcpy("stop", "stopped")),
                          ("died", lambda: os.killpg(self.record("died")["pid"], signal.SIGKILL))):
            self.search(name, self.HEAD + late + f"late('{name}')\n(work.parent / '{name}').touch()\ntime.sleep(60)",
                        wait=False)
            self.until((self.root / name).exists)
            end()
            self.until(lambda name=name: self.state(name) == name)
            self.assertEqual(self.new(name), 1)
            self.assertEqual(self.fetch(name, "--partial"), self.one(name, name))
        stamps = [t for name in ("first", "second", "stopped", "died") for t in (self.record(name)["began"], self.record(name)["ended"])]
        self.assertEqual(stamps, sorted(stamps))

    def test_the_clock_is_set_back_while_a_deaf_run_is_stopped(self):
        """The runner is killed with the run, so stop() itself writes the end."""
        quick = self.tmp / "helper.py"
        source = pc.HELPER.read_text(encoding="utf-8")
        self.assertEqual(source.count("\nGRACE = 10 "), 1)
        quick.write_text(source.replace("\nGRACE = 10 ", "\nGRACE = 1 "), encoding="utf-8")
        with mock.patch.object(pc, "HELPER", quick):
            self.search("deaf", self.HEAD + "import os, signal, time\nfor s in (signal.SIGINT, signal.SIGTERM): "
                        "signal.signal(s, signal.SIG_IGN)\nput('a')\nos.utime(work / 'modes' / 'a.json', (time.time() + 30,) * 2)\n"
                        "(work.parent / 'deaf').touch()\ntime.sleep(60)", wait=False)
            self.until((self.root / "deaf").exists)
            self.assertEqual(self.pcpy("stop", "deaf"), (0, ["deaf: attempt 1 stopped"]))
            record = self.record("deaf")
            self.assertEqual((record["state"], "exit" in record), ("stopped", False))
            self.assertEqual(self.new("deaf"), 1)
            self.assertEqual(self.fetch("deaf", "--partial"), self.one("deaf"))

    def test_a_real_resume_after_another_run(self):
        self.run_one("first", "put('a' if n == 1 else 'c')\nsys.exit(3 if n == 1 else 0)", 11)
        self.run_one("second", "put('b')")
        for verb in ("resume", "fetch"):  # neither begins an attempt nor takes a file
            code, lines = self.pcpy(verb, "first")
            self.assertEqual((code, len(lines)), (5 if verb == "resume" else 1, 1))
        self.assertEqual(self.fetch("second"), self.one("second", partial=False))
        self.again("first")
        self.assertEqual(self.fetch("first"), self.one("first", n=2, partial=False))
        self.adopted("a", "b", "c")

    def test_three_attempts_and_the_last_never_ran(self):
        self.run_one("first", "put('a' if n == 1 else 'c')\nsys.exit(3)", 11)
        self.run_one("second", "put('b')")
        with self.let_through("second"):
            self.again("first", 11)
        self.run_one("third", "put('d')")
        with self.let_through("second"), self.let_through("third"):
            self.reserve_and_stop("first")
        self.assertEqual(self.record("first", 3), {"state": "stopped"})
        code, lines = self.fetch("first", "--partial")
        self.assertEqual((code, len(lines)), (5, 1))
        self.assertIn("fetch second first", lines[0])
        self.assertEqual(self.fetch("second"), self.one("second", partial=False))
        self.assertEqual(self.fetch("first", "--partial"), self.one("first", n=2))
        self.adopted("a", "b", "c")
        self.assertEqual(self.fetch("third"), self.one("third", partial=False))

    def resumed_during(self, verb, action):
        """`fetch first --partial`, with `action` done by somebody else just before the PC gets `verb`."""
        todo = [action]

        class Meanwhile(self.transport):
            def call(self, v, *a, **k):
                if v == verb and todo:
                    todo.pop()()
                return super().call(v, *a, **k)
        return self.fetch("first", "--partial", transport=Meanwhile)

    RESUMED = "first: resumed since this fetch began: not closed; fetch again when it has ended"

    def test_a_run_that_is_resumed_during_its_fetch(self):
        for verb, partly in (("shipped", 1), ("pack", 2)):
            with self.subTest(verb):
                self.run_one("first", "put('a' if n == 1 else 'b')\nsys.exit(3 if n == 1 else 0)", 11)
                code, lines = self.resumed_during(verb, lambda: self.again("first"))
                self.assertEqual((code, lines[1:]), (1, [self.RESUMED]))
                self.assertEqual(lines[:1], self.one("first", "ended with exit 3", n=partly)[1])
                self.assertTrue(self.is_open("first"))
                self.assertEqual(self.fetch("first"), (0, [f"fetch first: 2 of 2 files verified; adopted {2 - partly}, "
                                                           f"same {partly}, held 0, broken 0"]))
                self.assertFalse(self.is_open("first"))
            for folder in (self.root / "runs", self.work / "pc-runs"):
                shutil.rmtree(folder / "first")
            (self.root / "run-first.n").unlink()
            for side in (self.near, self.far):
                shutil.rmtree(side / "modes")
            (self.far / "modes").mkdir()

    def test_a_run_that_is_resumed_and_not_over_when_its_fetch_ends(self):
        self.run_one("first", "import time\nput('a' if n == 1 else 'b')\n"
                              "while n > 1 and not (work.parent / 'go').exists(): time.sleep(0.05)\n"
                              "sys.exit(3 if n == 1 else 0)", 11)
        for action in (lambda: self.pc.call("resume", name="first"),  # reserved only
                       lambda: self.assertEqual(self.pcpy("resume", "first")[0], 0)):
            code, lines = self.resumed_during("shipped", action)
            self.assertEqual((code, lines[-1], self.is_open("first")), (1, self.RESUMED, True))
            self.assertEqual(self.fetch("first", "--partial")[0], 5)
            if self.state("first") == "queued":
                self.assertEqual(self.pcpy("stop", "first")[0], 0)
        (self.root / "go").touch()
        self.wait("first")
        self.assertIn("adopted 1, same 1,", self.fetch("first")[1][0])

    def test_a_fetch_that_cannot_get_the_lock_says_so(self):
        self.run_one("first", "put('a')")

        class Busy(self.transport):
            def call(self, v, *a, **k):
                if v == "shipped":
                    raise pc.PcError("another start, push, prune or drop is at work on the PC", 5)
                return super().call(v, *a, **k)
        code, lines = self.fetch("first", transport=Busy)
        self.assertEqual((code, lines), (5, ["fetch: another start, push, prune or drop is at work on the PC"]))
        self.assertEqual(self.fetch("first")[0], 0)

    def test_a_run_that_never_ran_owns_nothing(self):
        self.search("first", self.HEAD + "import time\nput('a')\nwhile not (work.parent / 'go').exists(): "
                                         "time.sleep(0.05)\nput('b')", wait=False)
        for name, after in (("second", "first"), ("third", "second"), ("fourth", "third")):
            self.search(name, "", "--after", after, wait=False)
        for name in ("second", "third", "fourth"):
            self.assertEqual(self.pcpy("stop", name)[0], 0)
        (self.root / "go").touch()
        self.wait("first")
        self.assertEqual(self.fetch("first"), self.one("first", n=2, partial=False))
        # `fourth` was cut right after its snapshot; an empty one here, so that every file differs from it
        (self.root / "runs" / "fourth" / "before.json.gz").write_bytes(gzip.compress(b"{}"))
        for name in ("second", "third", "fourth"):
            self.assertEqual(self.new(name), 0)
        self.assertEqual(self.fetch("second", "--partial"), self.one("second", n=0))
        for name in ("third", "fourth"):
            self.assertEqual(self.pcpy("drop", name), (0, [f"{name}: dropped"]))

    def test_a_run_found_dead_after_another_ran(self):
        self.search("first", self.HEAD + "import time\nput('a')\ntime.sleep(60)", wait=False)
        self.until((self.far / "modes" / "a.json").exists)
        record = self.record("first")
        os.killpg(record["pid"], signal.SIGKILL)
        self.until(lambda: self.state("first") == "died")
        self.run_one("second", "put('b')\n(work / 'modes' / 'half.json').write_text('{')")
        file = self.root / "runs" / "first" / "attempt-1.json"
        file.write_text(json.dumps(record), encoding="utf-8")  # as if nobody had looked until now
        self.assertEqual(self.new("first"), 1)
        self.assertGreater(self.record("first")["ended"], self.record("second")["ended"])
        snapshot = self.root / "runs" / "second" / "before.json.gz"
        self.assertEqual(pc_remote.run_end(self.root, self.root / "runs" / "first"),
                         (snapshot.stat().st_mtime, snapshot.parent))
        self.assertTrue((self.far / "modes" / "half.json").exists())
        self.assertEqual(self.fetch("first", "--partial"), self.one("first", "died"))
        self.adopted("a")

    def test_a_run_that_is_running_counts_up_to_now(self):
        self.search("first", self.HEAD + "import time\nput('a')\n"
                                         "while not (work.parent / 'go').exists(): time.sleep(0.05)\nput('b')\n"
                                         "time.sleep(60)", wait=False)
        for n, name in enumerate("ab", 1):
            self.until((self.far / "modes" / f"{name}.json").exists)
            self.assertEqual(self.new("first"), n)
            (self.root / "go").touch()


class LiveTest(ResultBase):
    """`live`: the finished results of a run that is still going, and what `fetch`, `drop` and `runs` make of them."""
    # `put` writes a result whose time is `old` seconds ago; `hold(x)` waits until the test says go(x).
    HEAD = ("import os, time\nn = len(list((work.parent / 'runs' / Path.cwd().name[4:]).glob('attempt-*.log')))\n"
            "def put(name, text='{}', old=9):\n    p = work / 'modes' / (name + '.json')\n    p.write_text(text)\n"
            "    os.utime(p, (time.time() - old,) * 2)\n"
            "def hold(x):\n    (work.parent / ('at-' + x)).touch()\n"
            "    while not (work.parent / ('go-' + x)).exists(): time.sleep(0.05)\n")

    def going(self, script, name="smoke-1", at="x", *options):
        """A search that runs `script` and has come to `hold(at)`."""
        self.search(name, self.HEAD + script, *options, wait=False)
        self.until((self.root / f"at-{at}").exists)

    def go(self, x="x"):
        (self.root / f"go-{x}").touch()

    def live(self, *options, name="smoke-1", transport=None):
        self.sent.clear()
        return self.main("live", name, "--tree", str(self.mac), "--every", "0.2", *options,
                         transport=transport or self.transport)

    def text(self, name, folder=None):
        file = (folder or self.near / "modes") / f"{name}.json"
        return file.read_text(encoding="utf-8") if file.exists() else None

    def ledger(self, name="smoke-1"):
        return json.loads((self.work / "pc-runs" / name / "live.json").read_text(encoding="utf-8"))

    def kept(self, kind, name="smoke-1"):
        folder = self.work / "pc-runs" / name / kind
        return {p.name: p.read_text(encoding="utf-8") for p in folder.rglob("*.json")}

    def test_live_while_the_run_goes_on(self):
        self.going("put('a', '[1]')\nput('half', '[1, ')\nput('young', '[3]', 0)\nput('notes')\n"
                   "(work / 'x.json').write_text('{}')\n(work / 'modes' / 'a.txt').write_text('x')\n"
                   "(work / 'history' / 'spool' ).mkdir(exist_ok=True)\n"
                   "(work / 'history' / 'spool' / 'ab-0.jsonl').write_text('{}')\n"
                   "hold('x')\nput('half', '[1, 2]')\nhold('y')")
        os.utime(self.far / "modes" / "young.json", (time.time() + 60,) * 2)  # as if written this moment
        self.assertEqual(self.live("--once"), (10, [
            "live smoke-1: attempt 1: 2 new; 2 files here; 2 being written", "live smoke-1: running; 2 files here"]))
        self.assertEqual(self.sent, ["live"])
        self.assertEqual((self.text("a"), self.text("half"), self.text("young")), ("[1]", None, None))
        self.assertEqual((self.near / "modes" / "a.json").stat().st_mtime, (self.far / "modes" / "a.json").stat().st_mtime)
        self.assertEqual(self.pcpy("inputs")[0], 0)  # the inputs are still in step for the next of the chain
        self.assertRegex(self.pcpy("runs")[1][0], r"; running; live: 2 files here$")
        self.assertRegex(self.pcpy("runs", "--local")[1][1], r"; live: 2 files here$")
        self.assertEqual(self.live("--once"), (10, ["live smoke-1: running; 2 files here"]))  # nothing new: one call
        self.assertEqual(self.sent, ["live"])
        self.go()
        self.until((self.root / "at-y").exists)
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 1: 1 new; 3 files here; 1 being written")
        self.assertEqual(self.text("half"), "[1, 2]")
        self.assertFalse((self.near / "x.json").exists() or (self.near / "history").exists())
        self.assertEqual([p.name for p in self.near.rglob(".pc-new-*")], [])
        self.go("y")
        self.wait("smoke-1")

    def test_live_until_the_end_and_the_fetch(self):
        self.going("put('a', '[1]')\nhold('x')\nput('b', '[2]')\nput('last', '[3]', 0)")
        threading.Timer(1, self.go).start()
        with mock.patch.object(pc_remote, "SETTLED", pc_remote.SETTLED + 3):  # only how long pc.py waits before its last look:
            code, lines = self.live()                                 # the clock of the PC may be set back meanwhile
        self.assertEqual((code, lines[0], lines[-1]), (0, "live smoke-1: attempt 1: 1 new; 1 files here",
                         "live smoke-1: ended with exit 0; 3 files here; scripts/pc.py fetch smoke-1 proves the whole run"))
        self.assertEqual(set(self.sent), {"live"})
        self.assertEqual(self.fetch("smoke-1"),
                         (0, ["fetch smoke-1: 3 of 3 files verified; adopted 0, same 3, held 0, broken 0; "
                              "3 were here from live fetches"]))
        self.assertEqual(self.live(), (0, ["live smoke-1: fetched already"]))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.pcpy("drop", "smoke-1"), (0, ["smoke-1: fetched"]))

    def test_live_what_is_here_already(self):
        self.going("put('same', '[1]')\nput('other', '[2]')\nput('new')\nhold('x')")
        (self.near / "modes").mkdir(exist_ok=True)
        for name, text in (("same", "[1]"), ("other", "[9]")):
            (self.near / "modes" / f"{name}.json").write_text(text, encoding="utf-8")
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 1: 1 new, 1 same, 1 held; 2 files here")
        self.assertEqual((self.text("other"), self.kept("live-held")), ("[9]", {"other.json": "[2]"}))
        self.assertEqual({k: list(v) for k, v in self.ledger().items() if k not in ("stamps", "fetched")},
                         {"files": ["afk-work/modes/new.json"], "same": ["afk-work/modes/same.json"],
                          "held": ["afk-work/modes/other.json"]})
        self.assertEqual(len(self.live("--once")[1]), 1)  # the held one is not asked for again
        self.go()
        self.wait("smoke-1")
        self.assertEqual(self.live(), (1, ["live smoke-1: ended with exit 0; 2 files here, 1 held (pc-runs/smoke-1/"
                                           "live-held); scripts/pc.py fetch smoke-1 proves the whole run"]))
        self.assertEqual(self.fetch("smoke-1"),
                         (1, ["fetch smoke-1: 3 of 3 files verified; adopted 0, same 2, held 1, broken 0; "
                              "1 were here from live fetches"]))

    def test_live_a_file_that_arrives_damaged(self):
        self.going("put('a', '[1]')\nput('b', '[2]')\nhold('x')")
        damage = [True]

        class Damaged(self.transport):
            def call(self, verb, *a, **k):
                data, download = super().call(verb, *a, **k)
                if damage:
                    data["files"][0][2] = "0" * 64
                return data, download
        self.assertEqual(self.live("--once", transport=Damaged)[1][0],
                         "live smoke-1: attempt 1: 1 new, 1 damaged; 1 files here")
        self.assertEqual((self.text("a"), self.text("b")), (None, "[2]"))
        damage.clear()
        self.assertEqual(self.live("--once", transport=Damaged)[1][0], "live smoke-1: attempt 1: 1 new; 2 files here")
        self.assertEqual(self.text("a"), "[1]")

    def test_live_a_reply_that_is_cut_and_a_link_that_is_down(self):
        self.going("put('a', '[1]')\nhold('x')")
        broken = []

        class Bad(self.transport):
            def run(self, argv, stdin, timeout):
                code, out, err = super().run(argv, stdin, timeout)
                if b'"verb": "live"' in stdin and len(broken) < 4:
                    broken.append(1)
                    out = b"" if len(broken) < 3 else out[:-12] + b"\n"
                return code, out, err
        code, lines = self.live("--max", "4", transport=Bad)
        self.assertEqual((code, len(broken), len(lines)), (10, 4, 3), lines)
        self.assertRegex(lines[0], r"^live smoke-1: the PC gave no answer .*; asked again every 0.2 s$")
        self.assertEqual(lines[1:], ["live smoke-1: attempt 1: 1 new; 1 files here", "live smoke-1: running; 1 files here"])
        self.assertEqual(self.text("a"), "[1]")

    def test_live_with_no_answer_at_all(self):
        self.going("put('a', '[1]')\nhold('x')")

        class Down(self.transport):
            def run(self, *a):
                raise pc.PcError("the PC did not answer within 60 s")
        code, lines = self.live("--max", "0.5", transport=Down)
        self.assertEqual((code, lines[1:]), (10, ["live smoke-1: no answer; 0 files here"]))
        self.assertEqual(self.live("--once", transport=Down), (3, ["live: the PC did not answer within 60 s"]))
        self.assertFalse((self.near / "modes").exists())

    def test_live_is_for_the_results_of_a_batch(self):
        self.begin("check-1", "")
        self.wait("check-1")
        self.search("smoke-1", "")
        ticket = self.work / "pc-runs" / "smoke-1" / "ticket.json"
        whole = json.loads(ticket.read_text(encoding="utf-8"))
        for name, change, word in (("check-1", None, "is a check"), ("smoke-1", {"canary": "spool"}, "is a canary"),
                                   ("smoke-1", {"kind": "gate"}, "is a gate"), ("no-such", None, "no ticket")):
            if change:
                ticket.write_text(json.dumps({**whole, **change}), encoding="utf-8")
            code, lines = self.live(name=name)
            self.assertEqual((code, len(lines), self.sent), (2, 1, []))
            self.assertIn(word, lines[0])
        ticket.write_text(json.dumps(whole), encoding="utf-8")
        self.assertEqual(self.pcpy("drop", "smoke-1")[0], 0)
        self.assertEqual((self.live(), self.sent), ((4, ["live: smoke-1 is dropped"]), []))
        (self.work / "pc-runs" / "smoke-1" / "fetched").unlink()  # closed there, not known here
        self.assertEqual((self.live(), self.sent), ((4, ["live: smoke-1 is dropped"]), ["live"]))

    def test_live_r14_a_tree_at_other_code(self):
        self.going("put('a')\nhold('x')")
        other = self.repository("mac-other", {**RUN_TREE, "uv.lock": "another"})
        subprocess.run([str(self.uv), "sync", "--locked"], cwd=other, check=True,
                       env={**os.environ, "PATH": f"{self.uv.parent}{os.pathsep}{os.environ['PATH']}"})
        said = (1, ["live: nothing placed: the tree here has other lock than the run (R14); again with --tree"])
        self.assertEqual(self.main("live", "smoke-1", "--once", "--tree", str(other), transport=self.transport), said)
        real, asked = pc.mac_digests, []

        def moves(tree):  # the tree changes after the first look
            asked.append(tree)
            return real(self.mac if len(asked) == 1 else other)
        with mock.patch.object(pc, "mac_digests", moves):
            self.assertEqual(self.live("--once"), said)
        self.assertFalse((self.near / "modes").exists())

    def test_live_of_a_run_that_was_cut(self):
        for name, kill, how, exits in (("smoke-1", False, "stopped", 12), ("smoke-2", True, "died", 12)):
            self.going(f"put('{name}')\nput('{name}-half', '[')\nhold('{name}')", name, name)
            if kill:
                os.killpg(self.record(name)["pid"], signal.SIGKILL)
                self.until(lambda name=name: self.state(name) == "died")
            else:
                self.assertEqual(self.pcpy("stop", name)[0], 0)
            code, lines = self.live(name=name)
            unfinished = ", 1 not finished" if kill else ""  # nobody has set the cut file aside yet
            self.assertEqual((code, lines), (exits, [
                f"live {name}: attempt 1: 1 new; 1 files here{'; 1 being written' if kill else ''}",
                f"live {name}: {how}; 1 files here{unfinished}; scripts/pc.py resume {name}, or fetch {name} --partial"]))
            self.assertRegex(self.pcpy("runs")[1][-1],
                             rf"; {how}; live: 1 files here; {name} is {how}: resume, or fetch --partial(; gap .*)?$")
            code, lines = self.fetch(name, "--partial")
            self.assertEqual((code, len(lines)), (1, 1))
            self.assertIn("adopted 0, same 1, held 0, broken 1; 1 were here from live fetches", lines[0])

    def test_live_after_a_resume(self):
        self.going("put('a', f'[{n}]')\nput('mine', f'[{n}]')\nput('late', f'[{n}]')\nhold(f'x{n}')", at="x1")
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 1: 3 new; 3 files here")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        (self.near / "modes" / "mine.json").write_text("[0]", encoding="utf-8")  # changed here by somebody
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.until((self.root / "at-x2").exists)
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 2: 2 replaced, 1 held; 2 files here")
        self.assertEqual((self.text("a"), self.text("mine")), ("[2]", "[0]"))
        self.assertEqual((self.kept("replaced"), self.kept("live-held")),
                         ({"a.json": "[1]", "late.json": "[1]"}, {"mine.json": "[2]"}))
        self.assertEqual([p.name for p in self.near.rglob(".pc-new-*")], [])

    def test_fetch_replaces_what_live_placed_before_a_resume(self):
        self.going("put('a', f'[{n}]')\nhold(f'x{n}')", at="x1")
        self.live("--once")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.go("x2")
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.wait("smoke-1")
        self.assertEqual(self.fetch("smoke-1"),
                         (0, ["fetch smoke-1: 1 of 1 files verified; adopted 1, same 0, held 0, broken 0"]))
        self.assertEqual((self.text("a"), self.kept("replaced")), ("[2]", {"a.json": "[1]"}))

    def test_fetch_names_a_live_file_that_the_run_does_not_have(self):
        self.going("put('a')\nput('gone')\nhold('x')\n(work / 'modes' / 'gone.json').unlink()")
        self.live("--once")
        self.go()
        self.wait("smoke-1")
        self.assertEqual(self.fetch("smoke-1"), (1, [
            "fetch smoke-1: 1 of 1 files verified; adopted 0, same 1, held 0, broken 0; 1 were here from live fetches",
            "from live fetches, and not among the run's files: 1: afk-work/modes/gone.json"]))
        self.assertFalse(self.is_open())

    def test_drop_after_live_rounds(self):
        for name, option in (("smoke-1", "--keep"), ("smoke-2", "--withdraw")):
            self.going(f"put('{name}')\nput('{name}-b')\nhold('{name}')", name, name)
            self.live("--once", name=name)
            self.assertEqual(self.pcpy("stop", name)[0], 0)
            self.sent.clear()
            code, lines = self.pcpy("drop", name)
            self.assertEqual((code, len(lines), self.sent), (2, 1, []))
            self.assertIn("--keep", lines[0])
            (self.near / "modes" / f"{name}-b.json").write_text("[7]", encoding="utf-8")
            code, lines = self.pcpy("drop", name, option)
            self.assertEqual((code, len(lines), self.is_open(name)), (0, 1, False))
            self.assertEqual(self.text(f"{name}-b"), "[7]")
            self.assertEqual(self.pcpy("drop", name), (0, [f"{name}: dropped"]))
            self.assertEqual(self.pcpy("inputs", "--push")[0], 0)  # what is kept here is an input like any other
        self.assertEqual((self.text("smoke-1"), self.text("smoke-2")), ("{}", None))
        self.assertTrue(lines[0].endswith("; 1 live files moved to pc-runs/smoke-2/withdrawn, 1 left: changed or gone "
                                          "since"), lines)
        self.assertEqual(self.kept("withdrawn", "smoke-2"), {"smoke-2.json": "{}"})

    def test_two_live_of_one_run(self):
        self.going("put('a')\nhold('x')")
        said = (5, ["live: another `live smoke-1` is at work on this machine"])
        with pc.live_lock(self.work / "pc-runs" / "smoke-1"):
            self.assertEqual((self.live("--once"), self.sent), (said, []))
        self.assertEqual(self.live("--once")[0], 10)  # the file that was left means nothing
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        with pc.live_lock(self.work / "pc-runs" / "smoke-1"):  # nothing is placed after a --withdraw
            self.assertEqual(self.pcpy("drop", "smoke-1", "--withdraw")[0], 5)
        self.assertTrue(self.is_open())

    def test_live_in_parts_under_the_lock_of_another(self):
        self.going("for i in range(5): put(f'f{i}', '\"' + str(i) * 98 + '\"')\nhold('x')")
        with mock.patch.object(pc, "PART", 250), pc_remote.locked(self.root):
            code, lines = self.live("--once")
        self.assertEqual((code, lines), (10, [
            "live smoke-1: attempt 1: 2 new; 2 files here; 3 more ready",
            "live smoke-1: attempt 1: 2 new; 4 files here; 1 more ready",
            "live smoke-1: attempt 1: 1 new; 5 files here", "live smoke-1: running; 5 files here"]))
        self.assertEqual(self.sent, ["live"] * 3)

    def cut(self, *args, call, when=lambda *a: True, after=True):
        """`pc.py ARGS` in a process that ends, as with SIGKILL, after (or before) the first os.`call` that `when` picks."""
        real = getattr(os, call)

        def last(*a, **k):
            if not when(*a):
                return real(*a, **k)
            if after:
                real(*a, **k)
            os._exit(77)
        pid = os.fork()
        if not pid:
            try:
                with mock.patch.object(os, call, last):
                    self.pcpy(*args, "--tree", str(self.mac)) if args[0] != "drop" else self.pcpy(*args)
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 77)

    @staticmethod
    def to_place(src, dst, *_):
        return str(dst).endswith(".json")

    def test_live_killed_after_a_file_was_placed(self):
        self.going("put('a', f'[{n}]')\nput('b', f'[{n}]')\nhold(f'x{n}')", at="x1")
        self.cut("live", "smoke-1", "--once", call="link", when=self.to_place)
        self.assertEqual((self.text("a"), self.text("b")), ("[1]", None))
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 1: 1 new; 2 files here")
        self.assertEqual(set(self.ledger()["files"]), {"afk-work/modes/a.json", "afk-work/modes/b.json"})
        self.assertEqual([p.name for p in self.near.rglob(".pc-new-*")], [])
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.until((self.root / "at-x2").exists)
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 2: 2 replaced; 2 files here")

    def test_live_killed_and_then_dropped_or_fetched(self):
        self.going("put('a')\nhold('x')")
        self.cut("live", "smoke-1", "--once", call="link", when=self.to_place)
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.assertEqual(self.pcpy("drop", "smoke-1")[0], 2)
        self.cut("drop", "smoke-1", "--withdraw", call="rename", when=lambda s, d: str(d).endswith(".old"))
        self.assertIn("; 1 live files moved to pc-runs/smoke-1/withdrawn", self.pcpy("drop", "smoke-1", "--withdraw")[1][0])
        self.assertEqual((self.text("a"), self.kept("withdrawn")), (None, {"a.json": "{}"}))
        (self.far / "modes").mkdir(exist_ok=True)  # the drop took the empty folder away
        self.going("put('b')\nhold('y')", "smoke-2", "y")
        self.cut("live", "smoke-2", "--once", call="link", when=self.to_place)
        self.go("y")
        self.wait("smoke-2")
        self.assertIn("same 1, held 0, broken 0; 1 were here from live fetches", self.fetch("smoke-2")[1][0])

    def test_live_killed_before_a_file_was_placed(self):
        self.going("put('a', '[1]')\nhold('x')")
        self.cut("live", "smoke-1", "--once", call="link", when=self.to_place, after=False)
        (self.near / "modes" / "a.json").write_text("[1]", encoding="utf-8")  # the same bytes, by somebody else
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 1: 1 same; 1 files here")
        self.assertEqual((self.ledger()["files"], [p.name for p in self.near.rglob(".pc-new-*")]), ({}, []))

    def test_live_killed_while_it_writes_a_file(self):
        self.going("put('a')\nhold('x')")
        self.cut("live", "smoke-1", "--once", call="utime", when=lambda p, *_: ".pc-new-" in str(p))
        self.assertEqual(len(list(self.near.rglob(".pc-new-*"))), 1)
        self.assertEqual(self.live("--once")[1][0], "live smoke-1: attempt 1: 1 new; 1 files here")
        self.assertEqual([p.name for p in self.near.rglob(".pc-new-*")], [])

    def test_a_withdraw_that_was_killed(self):
        self.going("put('a')\nput('b')\nhold('x')")
        self.live("--once")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.cut("drop", "smoke-1", "--withdraw", call="rename", when=lambda s, d: "withdrawn" in str(d))
        self.assertEqual((set(self.kept("withdrawn")), self.text("a"), self.text("b")), ({"a.json"}, None, "{}"))
        self.assertEqual(self.pcpy("drop", "smoke-1", "--withdraw"),
                         (0, ["smoke-1: dropped; 2 live files moved to pc-runs/smoke-1/withdrawn"]))
        self.assertEqual((set(self.kept("withdrawn")), self.text("b")), ({"a.json", "b.json"}, None))

    def test_withdraw_after_the_run_is_closed(self):
        self.going("put('a')\nhold('x')")
        self.live("--once")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.assertEqual(self.pcpy("drop", "smoke-1", "--keep")[0], 0)
        self.assertEqual((self.pcpy("drop", "smoke-1"), self.text("a")), ((0, ["smoke-1: dropped"]), "{}"))
        self.assertEqual(self.pcpy("drop", "smoke-1", "--withdraw"),
                         (0, ["smoke-1: dropped; 1 live files moved to pc-runs/smoke-1/withdrawn"]))
        self.assertEqual((self.text("a"), self.kept("withdrawn")), (None, {"a.json": "{}"}))
        self.assertEqual(self.pcpy("drop", "smoke-1", "--withdraw"), (0, ["smoke-1: dropped"]))
        (self.far / "modes").mkdir(exist_ok=True)  # the drop took the empty folder away
        self.search("smoke-2", self.HEAD + "put('b')")
        self.live(name="smoke-2")
        self.assertEqual(self.fetch("smoke-2")[0], 0)
        self.assertEqual((self.pcpy("drop", "smoke-2", "--withdraw"), self.text("b")),
                         ((0, ["smoke-2: fetched; nothing withdrawn: its results are fetched"]), "{}"))

    def test_live_and_fetch_place_a_file_at_the_same_time(self):
        """`live` stands still between moving the old file aside and placing the new one, until `fetch` has come to the
        same file and had a second for it. `fetch` has to wait for it."""
        self.going("put('a', f'[{n}]')\nhold(f'x{n}')", at="x1")
        self.live("--once")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.go("x2")
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.wait("smoke-1")
        aside, fetching, real, adopt = self.tmp / "aside", self.tmp / "fetching", os.rename, pc.Results.adopt

        def slow(src, dst):
            real(src, dst)
            if str(dst).endswith(".old"):
                aside.touch()
                self.until(fetching.exists)
                time.sleep(1)

        def told(*a, **k):
            fetching.touch()
            return adopt(*a, **k)
        pid = os.fork()
        if not pid:
            try:
                with mock.patch.object(os, "rename", slow):
                    os._exit(self.live("--once")[0])
            finally:
                os._exit(99)
        self.until(aside.exists)
        with mock.patch.object(pc.Results, "adopt", told):
            fetched = self.fetch("smoke-1")
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0)
        self.assertEqual(fetched, (0, ["fetch smoke-1: 1 of 1 files verified; adopted 0, same 1, held 0, broken 0; "
                                       "1 were here from live fetches"]))
        self.assertEqual((self.text("a"), self.kept("replaced"), self.kept("live-held"), self.ledger()["held"]),
                         ("[2]", {"a.json": "[1]"}, {}, {}))
        self.assertEqual([p.name for p in self.near.rglob(".pc-new-*")], [])

    def test_live_killed_while_it_replaces(self):
        for name in ("smoke-1", "smoke-2"):
            self.going(f"put('{name}', f'[{{n}}]')\nhold(f'{name}-{{n}}')", name, f"{name}-1")
            self.live("--once", name=name)
            self.assertEqual(self.pcpy("stop", name)[0], 0)
            self.assertEqual(self.pcpy("resume", name)[0], 0)
            self.until((self.root / f"at-{name}-2").exists)
            if name == "smoke-1":  # moved aside, and nothing in its place yet
                self.cut("live", name, "--once", call="rename", when=lambda s, d: str(d).endswith(".old"))
                self.assertIsNone(self.text(name))
                said = "attempt 2: 1 replaced; 1 files here"
            else:  # the new one is in its place, the old one still aside
                linked = []
                self.cut("live", name, "--once", call="link", when=lambda s, d: self.to_place(s, d) and (
                    linked.append(1) or len(linked) == 2))
                self.assertEqual(self.text(name), "[2]")
                said = "running; 1 files here"
            self.assertIn(said, self.live("--once", name=name)[1][0])
            self.assertEqual((self.text(name), self.kept("replaced", name)), ("[2]", {f"{name}.json": "[1]"}))
            self.assertEqual((list(self.ledger(name)["files"]), [p.name for p in self.near.rglob(".pc-new-*")]),
                             ([f"afk-work/modes/{name}.json"], []))
            self.go(f"{name}-2")
            self.wait(name)
            self.assertEqual(self.fetch(name)[0], 0)

    def test_a_file_that_somebody_writes_while_it_is_replaced(self):
        self.search("smoke-1", "")
        run = pc.Results(self.pc, "smoke-1", "results", "live")
        target, real = self.near / "modes" / "a.json", os.rename
        target.parent.mkdir(exist_ok=True)
        member = tarfile.TarInfo("afk-work/modes/a.json")
        placed = hashlib.sha256(b"[1]").hexdigest()

        def before_the_move(src, dst):
            target.write_text("[theirs]", encoding="utf-8")
            real(src, dst)

        def after_the_move(src, dst):
            real(src, dst)
            target.write_text("[theirs]", encoding="utf-8")
        for meanwhile, kept in ((before_the_move, {}), (after_the_move, {"a.json": "[1]"})):
            for act in (lambda: run.adopt(member, b"[2]", placed), lambda: pc.withdraw(run)):
                target.write_text("[1]", encoding="utf-8")
                run.ledger = {"files": {member.name: placed}}
                with mock.patch.object(os, "rename", meanwhile):
                    act()
                self.assertEqual(target.read_text(encoding="utf-8"), "[theirs]")
                self.assertEqual([p.name for p in target.parent.iterdir()], ["a.json"])
            self.assertEqual(self.kept("replaced"), kept)

    def test_drop_beside_a_first_live_round(self):
        self.going("put('a')\nhold('x')")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        dropped = []

        class Beside(self.transport):
            def call(self, verb, *a, **k):
                if verb == "live" and not dropped:
                    dropped.append(outer.pcpy("drop", "smoke-1"))
                return super().call(verb, *a, **k)
        outer = self
        self.assertEqual(self.live(transport=Beside)[0], 12)
        self.assertEqual(dropped, [(5, ["drop: another `live smoke-1` is at work on this machine"])])
        self.assertTrue(self.is_open())
        self.assertEqual(self.pcpy("drop", "smoke-1")[0], 2)

    def test_live_counts_what_is_on_the_disk(self):
        self.going("put('a')\nput('b')\nhold('x')")
        self.live("--once")
        (self.near / "modes" / "a.json").unlink()
        self.assertEqual(self.live("--once")[1], ["live smoke-1: running; 1 files here, 1 gone since"])
        self.assertRegex(self.pcpy("runs")[1][0], r"; live: 1 files here, 1 gone since$")
        self.go()
        self.wait("smoke-1")
        self.assertEqual(self.live()[0], 1)
        self.assertIn("adopted 1, same 1,", self.fetch("smoke-1")[1][0])

    def test_live_sends_the_stamps_back(self):
        self.going("put('a')\nhold('x')")
        self.live("--once")
        s = (self.far / "modes" / "a.json").stat()
        self.assertEqual(self.ledger()["stamps"], {"afk-work/modes/a.json": [s.st_size, s.st_mtime_ns, s.st_ino]})
        os.utime(self.far / "modes" / "a.json", (time.time() - 50,) * 2)  # touched, the same bytes
        self.assertEqual(self.live("--once")[1], ["live smoke-1: running; 1 files here"])
        self.assertEqual(self.ledger()["stamps"]["afk-work/modes/a.json"][1],
                         (self.far / "modes" / "a.json").stat().st_mtime_ns)

    def test_live_ends_when_the_run_is_fetched_meanwhile(self):
        self.search("smoke-1", self.HEAD + "put('a')")
        todo = [lambda: self.assertEqual(self.fetch("smoke-1")[0], 0)]

        class Meanwhile(self.transport):
            def call(self, verb, *a, **k):
                if verb == "live" and todo:
                    todo.pop()()
                return super().call(verb, *a, **k)
        self.assertEqual(self.live(transport=Meanwhile), (0, ["live smoke-1: fetched meanwhile"]))


def counts(same, differ=0, raises=0, lost=0, other=0, errors=(0, 0, 0)):
    """What tools.history_replay prints."""
    results, mine = same + differ + raises, same + differ + raises + lost + sum(errors)
    return (f"selected rows: {mine + other} (this pack {mine}, other pack {other})\n"
            f"rebuilt to the stored input hash: {mine - lost} of {mine}\n"
            f"not replayed: not rebuilt {lost}, not logged 0, hash differs 0\n"
            f"error rows that replay to a result: {errors[0]} of {sum(errors)} (wins 0); same error {errors[1]}, "
            f"other error {errors[2]}\n"
            f"result rows that replay to the stored outcome: {same} of {results + lost} (differ {differ}, "
            f"raise {raises})\n")


class EqualityTest(ResultBase):
    """R13's evidence: `parity`, the two canaries, and the replay of a fetched spool."""

    COUNT = "30 of 30 recorded battles reproduce exactly"

    def records(self):
        folder = self.work / "pc-runs" / "records"
        return sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []

    def no_records(self):
        for name in self.records():
            (self.work / "pc-runs" / "records" / name).unlink()

    # parity

    def parity(self, far, kept=None, n=1, tree=None):
        """`parity` with the script `far` on the PC and `kept` as this machine's old output. Nothing may play here."""
        self.do(f"parity-{n}", far)
        if kept is not None:
            (self.work / "pc-runs" / "records" / self.kept()).write_text(kept, encoding="utf-8")
        real = subprocess.run

        def run(argv, *a, **k):
            self.assertNotIn("tools.replay_all", argv)
            return real(argv, *a, **k)
        with mock.patch.object(pc.subprocess, "run", run):
            code, lines = self.pcpy("parity", "--tree", str(self.mac))
        self.assertFalse(self.is_open(f"parity-{n}"))
        self.assertRegex(lines[0], rf"^parity-{n}: attempt 1 ")
        return code, lines[1:]

    def kept(self):
        return f"{pc.state_key(self.digests())}.mac.txt"

    PARITY = "parity: digests 3 of 3 equal; {} recorded battles exact on the PC; this machine played none"
    REPLAY = ("gate streams with battles: 4 of 6; battles 30 (20 distinct)\n"
              "pack a 0123: 30 of 30 reproduce exactly (btSvrVersion 1)\npack b 4567: 0 of 0 reproduce exactly (no battle)\n"
              "by btSvrVersion\n  1: 30 of 30 reproduce exactly\nby mode\n  9: 30 of 30 reproduce exactly\n"
              f"{COUNT}\n30 of 30 recorded battles equal in every number (900 numbers compared)\n"
              "played 30 of 30 enumerated battles; not played 0\n")  # made-up numbers in the lines of tools/replay_all.py

    def test_parity(self):
        self.no_records()
        self.refuse(6, *SEARCH, command=STAGE, word="no parity record")
        line = self.PARITY.format("30 of 30")
        text = f"print('a\\u00e9')\nprint({self.REPLAY!r}, file=sys.stderr)"
        self.assertEqual(self.parity(text), (0, [line]))
        key = pc.state_key(self.digests())
        self.assertEqual(self.records(), [f"parity-{key}.json"])
        self.assertEqual(json.loads((self.work / "pc-runs" / "records" / f"parity-{key}.json").read_text(encoding="utf-8")),
                         {"digests": self.digests(), "run": "parity-1", "battles": "30 of 30"})
        self.refuse(6, *SEARCH, command=STAGE, word="no canary record")
        self.assertEqual(self.parity(f"print({self.REPLAY!r})", n=2), (0, [line]))

    def test_parity_with_a_kept_output(self):
        self.no_records()
        far = f"sys.stdout.buffer.write({self.REPLAY!r}.replace(chr(10), chr(13) + chr(10)).encode())"  # line ends are no difference
        self.assertEqual(self.parity(far, self.REPLAY), (0, [self.PARITY.format("30 of 30")]))
        self.assertEqual(self.records(), sorted([self.kept(), f"parity-{pc.state_key(self.digests())}.json"]))

    def test_parity_with_one_other_line(self):
        self.no_records()
        code, lines = self.parity(f"print('extra')\nprint({self.REPLAY!r}, end='')", self.REPLAY)
        self.assertEqual((code, len(lines)), (1, 2))
        self.assertEqual(lines[0], self.PARITY.format("30 of 30")
                         + "; 1 lines differ from the output kept here; no record")
        self.assertIn(f"pc-runs/records/{self.kept()}: delete it if", lines[1])
        self.assertEqual(self.records(), [self.kept()])

    def test_parity_that_is_not_full(self):
        """Each output lacks one thing that the whole one has."""
        self.no_records()
        exactly, equal, played = self.REPLAY.splitlines()[-3:]
        cut = "of 3 total lines: the output is cut"
        cases = [(self.REPLAY.replace(exactly, exactly.replace("30 of", "29 of")), "29 of 30", "1 counts are not full"),
                 (self.REPLAY.replace(equal, equal.replace("30 of", "29 of")), "30 of 30", "1 counts are not full"),
                 (self.REPLAY.replace("9: 30 of", "9: 29 of"), "30 of 30", "1 counts are not full"),
                 (self.REPLAY.replace(played, "played 29 of 30 enumerated battles; not played 1"), "30 of 30",
                  "1 counts are not full"),
                 (self.REPLAY.replace("900", "0"), "30 of 30", "no number was compared"),
                 (self.REPLAY.replace(played, "played 31 of 31 enumerated battles; not played 0"), "30 of 30",
                  "the totals are of different numbers of battles"),
                 (self.REPLAY.replace("30", "0"), "0 of 0", "6 counts are not full"),
                 *((self.REPLAY.replace(f"{line}\n", ""), "no count of" if line == exactly else "30 of 30", f"2 {cut}")
                   for line in (exactly, equal, played)),
                 (self.REPLAY[:self.REPLAY.index(equal) + 30], "30 of 30", f"1 {cut}"), ("nothing", "no count of", f"0 {cut}")]
        for text, total, why in cases:
            self.assertEqual(pc.exact(text), (None if total == "no count of" else total, why))
        self.assertEqual(pc.exact(self.REPLAY), ("30 of 30", ""))
        for n, (text, total, why) in enumerate((cases[0], cases[4], cases[8]), 1):
            code, lines = self.parity(f"print({text!r})", n=n)
            self.assertEqual((code, lines), (1, [self.PARITY.format(total) + f"; {why}; no record"]))
            self.assertEqual(self.records(), [])

    def test_parity_with_two_equal_digests(self):
        self.no_records()
        real = pc_remote.ticket_of

        def other(folder):
            ticket = real(folder)
            return {**ticket, "digests": {**ticket["digests"], "pc": {**ticket["digests"]["mac"], "engine": "x"}}}
        with mock.patch.object(pc_remote, "ticket_of", other):
            code, lines = self.parity(f"print({self.REPLAY!r})")
        self.assertEqual((code, lines), (1, [self.PARITY.format("30 of 30").replace("3 of 3", "2 of 3")
                                             + "; no record"]))
        self.assertEqual(self.records(), [])

    def test_parity_when_the_run_ends_non_zero(self):
        self.no_records()
        code, lines = self.parity(f"print('{self.COUNT}')\nsys.exit(1)")
        self.assertEqual((code, len(lines)), (1, 1))
        self.assertIn("ended, exit 1 after", lines[0])
        self.assertEqual(self.records(), [])

    def test_parity_waits_its_turn(self):
        self.search("first", "import time\nwhile not (work / 'go').exists(): time.sleep(0.05)", wait=False)
        code, lines = self.pcpy("parity", "--tree", str(self.mac))
        self.assertEqual((code, len(lines)), (5, 1))
        self.assertIn("(R5)", lines[0])
        self.do("parity-1", f"print({self.REPLAY!r})")
        real = pc.until_over

        def until_over(*a):  # the search ends once the replay waits behind it
            (self.far / "go").touch()
            return real(*a)
        with mock.patch.object(pc, "until_over", until_over):
            code, lines = self.pcpy("parity", "--tree", str(self.mac), "--after", "first")
        self.assertEqual((code, len(lines)), (0, 2), lines)
        self.assertIn("queued behind first", lines[0])

    def test_r13_records(self):
        """What a record counts for: only its own digests and module; a check needs none."""
        self.no_records()
        folder = self.work / "pc-runs" / "records"
        raid = ["tools.raid", "search", *DATE]
        (folder / "parity-0000000000000000.json").write_text("{}", encoding="utf-8")
        self.refuse(6, *SEARCH, command=raid, word="no parity record")
        self.refuse(6, *SEARCH, "--unchecked", command=raid, word="no parity record")
        self.give_record("parity")
        self.give_record("tools.stage_pngs")
        (folder / "tools.raid-0000000000000000.json").write_text("{}", encoding="utf-8")
        self.refuse(6, *SEARCH, command=raid, word="no canary record of tools.raid")
        self.no_records()
        self.begin("a-check")
        self.wait("a-check")

    # the cross-check: the PC plays battles of a run again

    def battles(self, n, run="ab", first=0, cut=False, failed=0):
        """A script that spools `n` battles of one run: the run line in `-0`, the battles in a worker's file. The first
        `failed` of them ended with an error."""
        head = {"k": "run", "run_id": run, "host": "another", "pid": _dead_pid(), "pack_hash": "hot", "engine_digest": "engine-1"}
        lines = "".join(json.dumps({"k": "battle", "input_hash": f"i{i}",
                                    **({"error": "a made-up one"} if i < first + failed else {"result": 1})}) + "\n"
                        for i in range(first, first + n))
        lines += '{"k": "battle", "input_ha' if cut else ""
        return ("s = work / 'history' / 'spool'\ns.mkdir(parents=True, exist_ok=True)\n"
                f"(s / '{run}-0.jsonl').write_text({json.dumps(head) + chr(10)!r})\n"
                f"(s / '{run}-7.jsonl').write_text({lines!r})\n")

    def played(self, text):
        """What the replay on the PC will print."""
        (self.root / "replay.txt").write_text(text, encoding="utf-8")

    def replays(self, name="smoke-1"):
        """The battles that each replay on the PC had in its scratch store."""
        path = self.root / "replays.txt"
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        for pack, arguments, _ in rows:
            self.assertEqual(pack, str(self.root / "afk-work-hotupdate"))
            self.assertEqual((arguments[0], set(arguments[2::2])), ("--dir", {"--key"}))
            self.assertLessEqual(len(arguments[3::2]), 32)
            store = Path(arguments[1])
            self.assertRegex(store.relative_to(self.root / "runs").as_posix(), r"^[a-z0-9-]+/cross-\d$")
            self.assertFalse(store.exists())
        return [found for _, _, found in rows]

    def played_again(self):
        """The battles that the last replay was told to play, by their input."""
        asked = json.loads((self.root / "replays.txt").read_text(encoding="utf-8").splitlines()[-1])[1][3::2]
        inputs = {history.battle_key(i, "hot", "engine-1"): i for i in self.inputs(*range(200))}
        self.assertEqual(len(set(asked)), len(asked))
        return sorted(inputs[key] for key in asked)

    def inputs(self, *numbers):
        return sorted(f"i{i}" for i in numbers)

    def spooling(self):
        """tools.raid with the canary of a module that logs its battles."""
        return mock.patch.dict(pc.MODULES["tools.raid"], {"canary": ("spool", "overlap")})

    def logged(self, name, script, *options, wait=True):
        with self.spooling():
            self.search(name, script, *options, wait=wait)

    def canary(self, n, text, name="smoke-1", more="", **battles):
        """Run one unit with `--canary spool`, a result file and `n` battles, and fetch it."""
        self.played(text)
        self.logged(name, self.battles(n, **battles) + "(work / 'modes').mkdir(exist_ok=True)\n"
                    f"(work / 'modes' / '{name}.json').write_text('{{}}')\n{more}", "--canary", "spool")
        return self.fetch(name)

    def failed(self, code, lines, *words, name="smoke-1"):
        self.assertEqual(code, 1)
        for word in (*words, "nothing adopted; no record"):
            self.assertIn(word, lines[0])
        self.assertFalse((self.near / "modes" / f"{name}.json").exists())
        self.assertTrue(self.is_open(name))
        self.assertEqual([r for r in self.records() if r.startswith("tools.")], [])

    def spool(self, name="smoke-1"):
        return self.pcpy("spool", name)

    def only_parity(self):
        self.no_records()
        self.give_record("parity")

    def test_no_replay_is_started_here(self):
        """The cross-check and `parity` play on the PC: no command line of pc.py names a program that plays."""
        found = []
        for node in ast.walk(ast.parse((ROOT / "scripts" / "pc.py").read_text(encoding="utf-8"))):
            if isinstance(node, (ast.List, ast.Tuple)):
                words = [w.value for w in node.elts if isinstance(w, ast.Constant)]
                if "-m" in words:
                    found.append(words[words.index("-m") + 1])
        self.assertIn("tools.history", found)  # the sweep, which plays nothing
        self.assertEqual({"tools.history_replay", "tools.replay_all"} & set(found), set())

    def test_canary_spool(self):
        self.only_parity()
        self.assertTrue((self.far / "history" / "SPOOL_ONLY").exists())  # it does not stop the sweep of the scratch store
        code, lines = self.canary(40, counts(32))
        self.assertEqual((code, lines[0]), (0, "fetch smoke-1: 1 of 1 files verified; cross-check: 32 of 32 battles same; "
                                               "adopted 1, same 0, held 0, broken 0"))
        self.assertEqual(len(lines), 2)  # nothing is `never`
        self.assertRegex(lines[1], r"^spool smoke-1: 2 of 2 files verified, 0 without .*runs merged 1")
        self.assertEqual(self.replays(), [self.inputs(*range(40))])
        self.assertEqual(len(self.played_again()), 32)
        self.assertEqual((self.record("smoke-1")["exit"], self.record("smoke-1")["cross"]), (0, {"exit": 0, "battles": 40}))
        for folder in (self.root / "runs", self.work / "pc-runs"):
            self.assertEqual(pc_remote.ticket_of(folder / "smoke-1")["cross"], 32)
        self.assertIn("32 of 32 (differ 0", (self.work / "pc-runs" / "smoke-1" / "cross.txt").read_text(encoding="utf-8"))
        self.assertTrue((self.near / "modes" / "smoke-1.json").exists())
        self.assertFalse(self.is_open())
        self.assertTrue((self.far / "modes" / "smoke-1.json").exists())  # nothing goes to the trash
        self.assertEqual(list(self.root.glob("trash/*")), [])
        record = self.work / "pc-runs" / "records" / f"tools.raid-{pc.state_key(self.digests())}.json"
        self.assertEqual(json.loads(record.read_text(encoding="utf-8")),
                         {"digests": self.digests(), "run": "smoke-1", "canary": "spool",
                          "result": "32 of 32 battles same", "exit": 0, "files": 1})
        self.assertEqual(self.start("a-batch", *SEARCH, command=["tools.raid", "search", *DATE])[0], 0)
        self.wait("a-batch")

    def test_the_scratch_store_of_a_cross_check_is_no_file_of_the_run(self):
        self.played("hang")
        self.logged("smoke-1", self.battles(3), wait=False)
        self.until((self.root / "replays.txt").exists)
        self.assertTrue((self.root / "runs" / "smoke-1" / "cross-1" / "battles.db").exists())
        self.assertEqual(self.pc.call("look", name="smoke-1")[0]["new_files"], 2)  # the spool files
        for scope in pc.SCOPES.values():
            self.assertFalse([f for f in pc_remote.manifest(self.root, scope)[0] if "cross" in f])
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        packed = self.pc.call("pack", name="smoke-1", what="results")[0]
        self.assertEqual((packed["members"], packed["never"], packed["folders"]), ({}, [], {"afk-work/history": 2}))

    def test_a_cross_check_goes_through_the_history_runs(self):
        """By their id, until 32 battles with a result are in the scratch store."""
        self.played(counts(2))
        self.logged("smoke-1", self.battles(3, run="cd") + self.battles(2, run="ab", first=10)
                    + "(s / 'aa-9.jsonl').write_text('')")  # no first file: no run
        self.assertEqual(self.spool()[1][1], "cross-check: 2 of 2 battles same")
        self.assertEqual(self.replays(), [self.inputs(0, 1, 2, 10, 11)])
        self.logged("smoke-2", self.battles(40, run="ee", failed=9) + self.battles(1, run="ef", first=50)
                    + self.battles(3, run="eg", first=60))  # 31 results, then 1, then enough
        self.assertEqual(self.replays()[1], self.inputs(*range(40), 50))

    def test_battles_that_no_sweep_can_merge(self):
        """The file with the run line is gone: battles were logged, and none can be compared."""
        self.only_parity()
        said = "cross-check: the PC's cross-check did not run (exit 125)"
        self.failed(*self.canary(3, counts(3), more="(s / 'ab-0.jsonl').unlink()\n"), said)
        self.assertEqual(self.record("smoke-1")["cross"], {"exit": 125, "battles": 3})
        self.assertIn("merged none of 3 battles", (self.root / "runs" / "smoke-1" / "cross-1.log").read_text(encoding="utf-8"))
        code, lines = self.spool()
        self.assertEqual((code, lines[1:], self.replays()), (1, [said], []))

    def test_battles_that_ended_with_an_error_are_played_again(self):
        self.played(counts(24, errors=(0, 8, 0)))
        self.logged("smoke-1", self.battles(60, failed=20))
        self.assertEqual(self.spool()[1][1], "cross-check: 32 of 32 battles same")
        asked = self.played_again()
        self.assertEqual((len(asked), len(set(asked) & set(self.inputs(*range(20))))), (32, 8))
        self.logged("smoke-2", self.battles(4, run="cd", first=100, failed=3))  # fewer than 32: all of them
        self.assertEqual(self.played_again(), self.inputs(100, 101, 102, 103))

    def test_a_canary_that_did_not_end_well(self):
        self.only_parity()
        self.played(counts(4))
        ends = {"failed": "sys.exit(3)", **dict.fromkeys(("stopped", "died"), "import time; time.sleep(60)")}
        for n, (name, end) in enumerate(ends.items()):
            self.logged(name, self.battles(4, run=f"a{n}", first=10 * n) + end, "--canary", "spool", wait=False)
            if name == "failed":
                self.wait(name, 11)
            else:
                self.until(lambda n=n: (self.far / "history" / "spool" / f"a{n}-7.jsonl").exists())
                if name == "died":
                    os.killpg(self.record(name)["pid"], signal.SIGKILL)
                    self.until(lambda name=name: self.state(name) == "died")
                else:
                    self.assertEqual(self.pcpy("stop", name)[0], 0)
            self.assertNotIn("cross", self.record(name))
            code, lines = self.fetch(name)
            self.assertEqual((code, len(lines), self.sent), (1, 1, ["look"]), lines)
            self.assertIn(f": not fetched (scripts/pc.py resume {name}, or drop {name})", lines[0])
            self.assertEqual(self.fetch(name, "--partial")[0], 2)
            self.assertTrue(self.is_open(name))
        self.assertEqual((self.replays(), len(self.records())), ([], 1))

    def test_a_canary_without_a_result(self):
        self.only_parity()
        self.played(counts(4))
        self.logged("smoke-1", self.battles(4), "--canary", "spool")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (
            1, "fetch smoke-1: 0 of 0 files verified; cross-check: 4 of 4 battles same; adopted 0, same 0, held 0, broken "
               "0; no record: the run wrote no result"))
        self.assertEqual((self.is_open(), len(self.records())), (False, 1))

    def test_a_canary_with_battles_of_another_pack(self):
        self.only_parity()
        self.failed(*self.canary(3, counts(0, other=3)), "cross-check: 0 of 3 battles same, 3 of another pack than the run's")
        self.assertEqual(self.spool()[0], 1)
        self.assertEqual(self.pcpy("drop", "smoke-1")[0], 0)
        self.failed(*self.canary(3, counts(2, other=1), name="smoke-2", run="cd"),
                    "2 of 3 battles same, 1 of another pack than the run's", name="smoke-2")

    def test_canary_spool_with_a_difference(self):
        self.only_parity()
        for n, text in enumerate((counts(31, differ=1), counts(31, raises=1), counts(31, errors=(1, 0, 0)),
                                  counts(31, errors=(0, 0, 1)))):
            name = f"smoke-{n}"
            code, lines = self.canary(32, text, name=name, run=f"a{n}", first=100 * n)
            self.failed(code, lines, "cross-check: 31 of 32 battles same, 1 differ; the run is suspect", name=name)
            for options in ([], ["--local"]):
                self.assertIn(f"{name}: search, suspect;", self.pcpy("runs", *options)[1][-1])
            self.assertEqual(self.pcpy("drop", name)[0], 0)

    def test_a_canary_that_failed_fails_again(self):
        self.only_parity()
        first = self.canary(3, counts(0, lost=3))
        self.failed(*first, "nothing could be compared: 0 of 3 battles same, 3 not rebuilt")
        self.assertNotIn("suspect", self.pcpy("runs")[1][-1])
        self.assertEqual(self.fetch("smoke-1"), first)
        self.assertEqual(len(self.replays()), 1)

    def test_canary_spool_with_rows_that_are_not_rebuilt(self):
        code, lines = self.canary(32, counts(20, lost=12))
        self.assertEqual(code, 0)
        self.assertIn("cross-check: 20 of 32 battles same, 12 not rebuilt; adopted 1", lines[0])
        self.assertFalse(self.is_open())

    def test_canary_spool_with_no_battle_logged(self):
        self.only_parity()
        said = "cross-check: nothing could be compared: no battle was logged"
        self.failed(*self.canary(0, counts(0)), said)  # a history run without battles
        self.assertEqual((self.spool()[0], self.spool()[1][1]), (0, said))
        self.assertEqual(self.pcpy("drop", "smoke-1")[0], 0)
        self.logged("smoke-2", "(work / 'modes').mkdir(exist_ok=True)\n(work / 'modes' / 'smoke-2.json').write_text('{}')",
                    "--canary", "spool")  # no file at all
        self.assertEqual(self.record("smoke-2")["cross"], {"exit": 0, "battles": 0})
        self.failed(*self.fetch("smoke-2"), said, name="smoke-2")
        self.assertEqual(self.replays(), [])

    def test_canary_spool_with_few_battles_and_a_cut_line(self):
        code, lines = self.canary(5, counts(5), cut=True)
        self.assertEqual((code, self.replays()), (0, [self.inputs(*range(5))]))
        self.assertIn("cross-check: 5 of 5 battles same", lines[0])

    def test_a_cross_check_that_did_not_run(self):
        self.only_parity()
        in_the_way = "(work.parent / 'runs' / Path.cwd().name[4:] / 'cross-1').write_text('')\n"  # the step raises
        for n, (text, more, code) in enumerate((("no history store at x", "", 2), (counts(3), in_the_way, 125),
                                                ("Traceback", "", 0))):
            name, said = f"smoke-{n}", f"the PC's cross-check did not run (exit {code})"
            self.failed(*self.canary(3, text, name=name, more=more, run=f"a{n}", first=10 * n), said, name=name)
            self.assertEqual((self.record(name)["exit"], self.record(name)["cross"]["exit"]), (0, code))
            got, lines = self.spool(name)
            self.assertEqual((got, lines[1:]), (1, [f"cross-check: {said}; 3 battles are merged here and not checked"]))
            self.assertNotIn("suspect", self.pcpy("runs")[1][-1])
            self.assertEqual(self.pcpy("drop", name)[0], 0)
        self.assertIn("Error", (self.work / "pc-runs" / "smoke-1" / "cross.txt").read_text(encoding="utf-8"))

    def test_stop_during_the_cross_check(self):
        self.only_parity()
        self.played("hang")
        self.logged("smoke-1", self.battles(3) + "(work / 'modes' / 'smoke-1.json').write_text('{}')",
                    "--canary", "spool", wait=False)
        self.until((self.root / "replays.txt").exists)
        self.assertEqual(self.pcpy("look", "smoke-1")[0], 10)
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        record = self.record("smoke-1")
        self.assertEqual((record["state"], record["exit"], "cross" in record), ("stopped", 0, False))
        self.assertFalse((self.root / "runs" / "smoke-1" / "cross-1").exists())
        code, lines = self.fetch("smoke-1")
        self.assertEqual(code, 1)
        self.assertIn("not fetched (scripts/pc.py resume smoke-1", lines[0])
        self.played(counts(3))
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.wait("smoke-1")
        code, lines = self.fetch("smoke-1")
        self.assertEqual(code, 0, lines)
        self.assertIn("cross-check: 3 of 3 battles same; adopted 1", lines[0])

    def test_a_canary_in_a_tree_with_other_code(self):
        self.only_parity()
        self.played(counts(2))
        self.logged("smoke-1", self.battles(2) + "(work / 'modes' / 'smoke-1.json').write_text('{}')", "--canary", "spool")
        with mock.patch.object(pc, "mac_digests", return_value={**self.digests(), "engine": "other"}):
            code, lines = self.fetch("smoke-1")
        self.assertEqual((code, "cross" in self.sent), (1, False))
        self.assertIn("other engine than the run (R14)", lines[0])
        self.assertEqual(len(self.records()), 1)

    def test_spool_tells_the_cross_check(self):
        self.played(counts(2, errors=(0, 1, 0)))  # the same error is the same
        self.logged("smoke-1", self.battles(3))
        with mock.patch.object(pc, "mac_digests", side_effect=AssertionError("no tree is asked for")):
            code, lines = self.spool()
        self.assertEqual((code, lines[1:]), (0, ["cross-check: 3 of 3 battles same"]))
        self.sent.clear()
        self.assertEqual((self.spool(), self.sent, len(self.replays())), ((0, lines), ["pack"], 1))

    def test_a_ticket_from_before_the_cross_check(self):
        said = "cross-check: none, the run is older than the PC's own replay"
        self.search("smoke-1", self.battles(3))  # tools.raid logs nothing, so its ticket has no `cross` either
        self.assertNotIn("cross", self.record("smoke-1"))
        code, lines = self.spool()
        self.assertEqual((code, lines[1:]), (0, [said]))
        self.assertEqual(len(self.spooled_here()), 3)
        self.assertEqual(self.fetch("smoke-1")[0], 0)
        self.only_parity()
        self.played(counts(3))
        self.logged("smoke-2", self.battles(3, run="cd") + "(work / 'modes' / 'smoke-2.json').write_text('{}')",
                    "--canary", "spool")
        file = self.work / "pc-runs" / "smoke-2" / "ticket.json"
        file.write_text(json.dumps({k: v for k, v in json.loads(file.read_text(encoding="utf-8")).items() if k != "cross"}),
                        encoding="utf-8")
        self.failed(*self.fetch("smoke-2"), said, name="smoke-2")

    def two_spools(self, *options, first=2, again=None):
        """A run whose first attempt logs `first` battles and ends with exit 3, and whose second logs 3 more, or runs
        the script `again` instead."""
        self.logged("smoke-1", "n = work.parent / 'n'\nif not n.exists():\n    n.touch()\n    "
                    + self.battles(first).replace("\n", "\n    ") + "\n    sys.exit(3)\n"
                    + (self.battles(3, run="cd", first=50) if again is None else again)
                    + "(work / 'modes' / 'unit.json').write_text('{}')\n", *options, wait=False)
        self.wait("smoke-1", 11)

    def spooled_here(self):
        with history.Store(self.work / "history") as store:
            return {row[0] for row in store.db.execute("SELECT input_hash FROM battles")}

    def resumed(self):
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.wait("smoke-1")

    def test_spool_after_a_resume(self):
        self.two_spools()
        self.played(counts(3))
        code, first = self.spool()
        self.assertEqual((code, first[1]), (1, "cross-check: none, smoke-1 did not end with exit 0; 2 battles are "
                                                  "merged here and not checked"))
        self.assertEqual(self.spooled_here(), set(self.inputs(0, 1)))
        self.resumed()
        asked, cut = [], [True]

        class Cut(self.transport):
            def call(self, v, *a, **k):
                if v == "chunk":
                    asked.append(k["n"])
                reply = super().call(v, *a, **k)
                if v == "chunk" and k["n"] == 1 and cut:
                    cut.pop()
                    raise pc.PcError("the PC gave no answer (exit 255)")
                return reply
        with mock.patch.object(pc_remote, "CHUNK", 100):
            source = pc.HELPER.read_text(encoding="utf-8")
            small = self.tmp / "small.py"
            small.write_text(source.replace("\nCHUNK = 4 * 1000 * 1000\n", "\nCHUNK = 100\n"), encoding="utf-8")
            with mock.patch.object(pc, "HELPER", small):
                self.assertEqual(self.main("spool", "smoke-1", transport=Cut)[0], 3)
                self.assertEqual(asked, [0, 1])
                code, second = self.main("spool", "smoke-1", transport=Cut)
        self.assertEqual(asked[2:4], [1, 2])
        self.assertEqual((code, second[1]), (0, "cross-check: 3 of 3 battles same"), second)
        self.assertRegex(second[0], "^spool smoke-1: 2 of 2 files verified, 0 without .*runs merged 1")
        self.assertEqual(self.replays(), [self.inputs(0, 1, 50, 51, 52)])  # also what nothing had checked yet
        self.assertEqual(self.spooled_here(), set(self.inputs(0, 1, 50, 51, 52)))
        self.assertEqual(list((self.far / "history" / "spool").iterdir()), [])
        ledger = json.loads((self.work / "pc-runs" / "smoke-1" / "spool.json").read_text(encoding="utf-8"))
        self.assertEqual(ledger["attempt"], 2)
        self.sent.clear()
        self.assertEqual((self.spool(), self.sent, len(self.replays())), ((0, second), ["pack"], 1))

    def test_spool_with_a_damaged_file(self):
        self.played(counts(3))
        self.logged("smoke-1", self.battles(3))

        class Damaged(self.transport):  # the first archive arrives, but a file in it is not as announced
            def call(self, v, *a, **k):
                data, download = super().call(v, *a, **k)
                if v == "pack" and not k.get("again"):
                    data = {**data, "members": {m: [0, "0"] for m in data["members"]}}
                return data, download
        code, lines = self.main("spool", "smoke-1", transport=Damaged)
        self.assertEqual((code, len(lines), (self.work / "history" / "battles.db").exists()), (1, 1, False), lines)
        code, lines = self.spool()
        self.assertEqual((code, lines[1:]), (0, ["cross-check: 3 of 3 battles same"]))

    def test_spool_after_a_resume_that_logged_nothing(self):
        """The battles that are here already are checked now."""
        self.two_spools(again="")
        self.played(counts(2))
        first = self.spool()[1]
        self.resumed()
        self.sent.clear()
        code, lines = self.spool()
        self.assertEqual((code, lines), (0, [first[0], "cross-check: 2 of 2 battles same"]))
        self.assertNotIn("chunk", self.sent)
        self.assertEqual(self.replays(), [self.inputs(0, 1)])

    def test_battles_that_are_here_and_never_checked_are_owed(self):
        self.two_spools(again="")
        self.played(counts(2))
        first = self.spool()[1]
        self.assertEqual(first[1], "cross-check: none, smoke-1 did not end with exit 0; 2 battles are merged here and not "
                                   "checked")
        shutil.rmtree(self.far / "history" / "outbox-smoke-1")  # so the PC finds none to play again
        self.resumed()
        said = "cross-check: nothing could be compared: no battle was logged; 2 battles are merged here and not checked"
        for _ in range(2):
            self.assertEqual(self.spool(), (1, [first[0], said]))

    def test_a_merge_that_is_cut_owes_each_battle_once(self):
        self.two_spools()
        self.played("Traceback")

        class Cut(self.transport):
            def call(self, v, *a, **k):
                if v == "spooled":
                    raise pc.PcError("the PC gave no answer (exit 255)")
                return super().call(v, *a, **k)
        self.assertEqual(self.main("spool", "smoke-1", transport=Cut)[0], 3)
        self.assertEqual(self.spooled_here(), set(self.inputs(0, 1)))
        self.resumed()
        code, lines = self.spool()  # the new archive has the first attempt's files again
        self.assertIn("4 of 4 files verified", lines[0])
        self.assertEqual((code, lines[1]), (1, "cross-check: the PC's cross-check did not run (exit 0); 5 battles are merged "
                                               "here and not checked"))

    def test_owed_as_a_number(self):
        """A ledger that holds the number only."""
        self.two_spools()
        self.played("Traceback")
        self.assertEqual(self.spool()[0], 1)
        file = self.work / "pc-runs" / "smoke-1" / "spool.json"
        file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "owed": 2}), encoding="utf-8")
        self.assertIn("; 2 battles are merged here and not checked", self.spool()[1][1])
        self.resumed()
        code, lines = self.spool()
        self.assertEqual((code, len(lines)), (1, 2))
        self.assertIn("; 5 battles are merged here and not checked", lines[1])

    def test_the_fetch_of_a_batch_whose_check_did_not_run(self):
        """The files are placed, and the run is closed as one whose check failed."""
        code, lines = self.batch("Traceback")
        self.assertEqual(code, 1)
        self.assertIn("adopted 2, same 0, held 0", lines[0])
        self.assertIn("cross-check: the PC's cross-check did not run (exit 0)", lines)
        self.assertFalse(self.is_open())
        self.assertIn("fetched, check failed", "\n".join(self.pcpy("runs")[1]))

    def test_a_spool_canary_after_a_resume(self):
        self.only_parity()
        self.two_spools("--canary", "spool")
        self.played(counts(2))
        self.resumed()
        code, lines = self.fetch("smoke-1")
        self.assertEqual(code, 0, lines)
        self.assertIn("cross-check: 2 of 2 battles same; adopted 1", lines[0])
        self.assertEqual(self.replays(), [self.inputs(0, 1, 50, 51, 52)])  # of all attempts
        self.assertEqual(self.spooled_here(), set(self.inputs(0, 1, 50, 51, 52)))

    def test_a_spool_that_differs_is_suspect(self):
        self.played(counts(2, differ=1))
        self.logged("smoke-1", self.battles(3))
        code, lines = self.spool()
        self.assertEqual((code, lines[1:]), (1, ["cross-check: 2 of 3 battles same, 1 differ; the run is suspect",
                                                 "suspect: none of its files is here"]))
        self.assertEqual(self.spool(), (1, lines))
        for options in ([], ["--local"]):
            self.assertIn("smoke-1: search, suspect; decided", self.pcpy("runs", *options)[1][-1])

    def batch(self, text, near=(), live=None):
        """A search that is no canary, with 3 battles and two results, and its fetch. `near`: results that are here."""
        self.played(text)
        self.logged("smoke-1", self.battles(3) + "(work / 'modes').mkdir(exist_ok=True)\n"
                    "for f in 'ab':\n    (work / 'modes' / f'{f}.json').write_text(json.dumps(f))\n".replace(
                        "json.dumps(f)", "repr(f).replace(chr(39), chr(34))"))
        for f in near:
            (self.near / "modes").mkdir(exist_ok=True)
            (self.near / "modes" / f"{f}.json").write_text(json.dumps(f), encoding="utf-8")
        if live is not None:
            pc_remote.write_json(self.work / "pc-runs" / "smoke-1" / "live.json", live)
        return self.fetch("smoke-1")

    def test_the_fetch_of_a_batch_tells_the_cross_check(self):
        code, lines = self.batch(counts(3))
        self.assertEqual((code, lines.count("cross-check: 3 of 3 battles same")), (0, 1), lines)
        self.assertIn("adopted 2, same 0, held 0", lines[0])
        self.assertFalse([line for line in lines if "suspect" in line])
        self.assertFalse(self.is_open())

    def test_the_fetch_of_a_batch_with_a_difference(self):
        """`live` had placed one result before the check was there."""
        rel = "afk-work/modes/a.json"
        sha = hashlib.sha256(b'"a"').hexdigest()
        code, lines = self.batch(counts(2, differ=1), near="a", live={"files": {rel: sha, "afk-work/modes/gone.json": sha}})
        self.assertEqual(code, 1)
        self.assertIn("adopted 0, same 0, held 2", lines[0])
        self.assertIn("cross-check: 2 of 3 battles same, 1 differ; the run is suspect", lines)
        said = "suspect: none of its files is here"
        self.assertIn(f"{said}; 1 live files moved to pc-runs/smoke-1/withdrawn, 1 left: changed or gone since: "
                      "afk-work/modes/gone.json; the files that the PC still has: scripts/pc.py inputs --prune", lines)
        self.assertFalse(self.is_open())
        self.assertEqual(list((self.near / "modes").iterdir()), [])
        self.assertEqual((self.work / "pc-runs" / "smoke-1" / "withdrawn" / rel).read_bytes(), b'"a"')
        self.assertEqual(self.inbox(), {rel, "afk-work/modes/b.json"})
        self.assertIn("smoke-1: search, suspect", "\n".join(self.pcpy("runs")[1]))
        code, lines = self.spool()
        self.assertEqual((code, lines[2]), (1, said))

    def live(self, *options):
        return self.pcpy("live", "smoke-1", "--tree", str(self.mac), "--every", "0.2", *options)

    def came_live(self, text):
        """A batch that ended, whose three results `live` placed here; somebody has changed `b` since."""
        self.played(text)
        self.logged("smoke-1", LiveTest.HEAD + self.battles(3) + "for x in 'abc': put(x, f'\"{x}\"')\n")
        self.assertEqual(self.live()[0], 0)
        (self.near / "modes" / "b.json").write_text("[7]", encoding="utf-8")

    def files(self, folder):
        return {p.stem: p.read_text(encoding="utf-8") for p in folder.rglob("*.json")}

    MOVED = "; 2 live files moved to pc-runs/smoke-1/withdrawn, 1 left: changed or gone since: afk-work/modes/b.json"

    def test_live_results_of_a_suspect_run_are_withdrawn(self):
        self.came_live(counts(2, differ=1))
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, self.is_open()), (1, False), lines)
        self.assertIn("adopted 0, same 0, held 3", lines[0])
        self.assertIn(f"suspect: none of its files is here{self.MOVED}; the files that the PC still has: scripts/pc.py "
                      "inputs --prune", lines)
        folder = self.work / "pc-runs" / "smoke-1"
        self.assertEqual(self.files(self.near / "modes"), {"b": "[7]"})
        self.assertEqual(self.files(folder / "withdrawn"), {"a": '"a"', "c": '"c"'})
        self.assertEqual(self.files(folder / "inbox"), {x: f'"{x}"' for x in "abc"})
        self.assertEqual(self.fetch("smoke-1"), (1, lines))
        self.assertEqual(self.live(), (1, ["live: smoke-1 is suspect: its results are not placed"]))

    def test_a_second_fetch_counts_what_the_first_withdrew(self):
        self.came_live(counts(2, differ=1))
        real = pc.mac_digests
        with mock.patch.object(pc, "mac_digests", lambda top: {**real(top), "code": "another"}):
            code, lines = self.fetch("smoke-1")
        self.assertEqual((code, self.is_open()), (1, True))
        self.assertTrue([line for line in lines if self.MOVED in line], lines)
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, self.is_open()), (1, False))
        self.assertTrue([line for line in lines if self.MOVED in line], lines)

    def partly(self, script, text, live=False):
        """A run whose attempts write `script`'s results, `n` being the attempt, the last with 3 battles and exit 0. One
        `fetch --partial` places those of an attempt before it, and is cut before the PC closes the run."""
        self.played(text)
        self.logged("smoke-1", LiveTest.HEAD + script + self.battles(3), wait=False)
        self.wait("smoke-1", 11)
        if live:
            self.assertEqual(self.live()[0], 11)
            self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
            self.wait("smoke-1", 11)

        class Down(self.transport):
            def call(self, v, *a, **k):
                if v == "shipped":
                    raise pc.PcError("the PC gave no answer (exit 255)")
                return super().call(v, *a, **k)
        self.assertEqual(self.main("fetch", "smoke-1", "--tree", str(self.mac), "--partial", transport=Down)[0], 3)
        self.assertTrue(self.is_open())

    TWO = "if n == 1:\n    put('a', '[1]')\n    put('b', '[1]')\n    sys.exit(3)\nput('a', '[2]')\n"

    def test_what_a_cut_fetch_placed_is_withdrawn(self):
        self.partly(self.TWO, counts(2, differ=1))
        self.assertEqual(self.files(self.near / "modes"), {"a": "[1]", "b": "[1]"})
        self.resumed()
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, self.files(self.near / "modes")), (1, {}), lines)
        self.assertTrue([x for x in lines if "; 2 live files moved to pc-runs/smoke-1/withdrawn; the files" in x], lines)
        self.assertEqual(self.files(self.work / "pc-runs" / "smoke-1" / "withdrawn"), {"a": "[1]", "b": "[1]"})

    def test_what_a_cut_fetch_placed_and_somebody_changed_is_named(self):
        self.partly(self.TWO, counts(2, differ=1))
        (self.near / "modes" / "a.json").write_text("[7]", encoding="utf-8")
        self.resumed()
        lines = self.fetch("smoke-1")[1]
        self.assertTrue([x for x in lines if "; 1 live files moved to pc-runs/smoke-1/withdrawn, 1 left: changed or gone "
                                             "since: afk-work/modes/a.json" in x], lines)
        self.assertEqual(self.files(self.near / "modes"), {"a": "[7]"})

    def test_what_a_fetch_put_in_the_place_of_a_live_file_is_withdrawn(self):
        self.partly("if n < 3:\n    put('a', f'[{n}]')\n    sys.exit(3)\n", counts(2, differ=1), live=True)
        self.assertEqual(self.files(self.near / "modes"), {"a": "[2]"})
        self.resumed()
        lines = self.fetch("smoke-1")[1]
        self.assertTrue([x for x in lines if "; 1 live files moved to pc-runs/smoke-1/withdrawn; the files" in x], lines)
        self.assertEqual(self.files(self.near / "modes"), {})
        self.assertEqual(self.files(self.work / "pc-runs" / "smoke-1" / "withdrawn"), {"a": "[2]"})

    def test_a_cut_fetch_of_a_run_that_is_not_suspect(self):
        """What the first fetch placed is a file like any other: `runs`, `drop` and the next fetch do not know it."""
        self.partly(self.TWO, counts(3))
        self.assertNotIn("live", self.pcpy("runs")[1][-1])
        self.resumed()
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (1, "fetch smoke-1: 2 of 2 files verified; adopted 0, same 1, held 1, broken 0"))
        self.assertEqual(self.files(self.near / "modes"), {"a": "[1]", "b": "[1]"})
        self.assertEqual(self.pcpy("drop", "smoke-1", "--withdraw"), (0, ["smoke-1: fetched"]))

    def test_a_fetch_beside_a_live_leaves_its_notes(self):
        self.played(counts(3))
        self.logged("smoke-1", LiveTest.HEAD + self.battles(3) + "put('a', '[1]')\n")
        folder = self.work / "pc-runs" / "smoke-1"
        with pc.live_lock(folder):
            self.assertEqual(self.fetch("smoke-1")[0], 0)
        self.assertTrue((folder / "fetch-placing.jsonl").exists())
        ticket = json.loads((folder / "ticket.json").read_text(encoding="utf-8"))
        pc_remote.write_json(folder / "ticket.json", {**ticket, "suspect": True})
        self.pcpy("drop", "smoke-1", "--withdraw")
        self.assertEqual((self.files(self.near / "modes"), self.files(folder / "withdrawn")), ({}, {"a": "[1]"}))
        self.assertFalse((folder / "fetch-placing.jsonl").exists())

    def test_a_suspect_run_and_a_live_at_work(self):
        """`spool` finds it out: `live` stops placing. `fetch` does not end beside a `live` that could place more."""
        self.came_live(counts(2, differ=1))
        code, lines = self.spool()
        self.assertEqual((code, lines[2]), (1, "suspect: 2 of its files are already here: afk-work/modes/a.json, "
                                               "afk-work/modes/c.json; scripts/pc.py fetch smoke-1 moves away those "
                                               "that came with `live` or `fetch`"))
        (self.near / "modes" / "a.json").unlink()
        self.assertEqual(self.live(), (1, ["live: smoke-1 is suspect: its results are not placed"]))
        with pc.live_lock(self.work / "pc-runs" / "smoke-1"):
            self.assertEqual(self.fetch("smoke-1"), (5, ["fetch: another `live smoke-1` is at work on this machine"]))
        self.assertTrue(self.is_open())
        self.assertEqual(self.files(self.near / "modes"), {"b": "[7]", "c": '"c"'})
        self.assertEqual(self.fetch("smoke-1")[0], 1)
        self.assertEqual(self.files(self.near / "modes"), {"b": "[7]"})

    def test_withdraw_of_a_suspect_run_that_is_fetched(self):
        self.came_live(counts(3))
        self.assertEqual(self.fetch("smoke-1")[0], 1)  # `b` is held
        self.assertFalse(self.is_open())
        file = self.work / "pc-runs" / "smoke-1" / "ticket.json"
        file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "suspect": True}), encoding="utf-8")
        self.assertEqual(self.pcpy("drop", "smoke-1", "--withdraw"), (0, [f"smoke-1: fetched{self.MOVED}"]))
        self.assertEqual(self.files(self.near / "modes"), {"b": "[7]"})
        self.assertEqual(self.files(file.parent / "withdrawn"), {"a": '"a"', "c": '"c"'})

    def test_the_files_that_live_placed_are_named(self):
        """Also one that the archive no longer has, and only while it has the bytes of the run."""
        folder = self.near / "modes"
        folder.mkdir()
        names = [f"afk-work/modes/{n}.json" for n in range(8)]
        for rel in names:
            (self.near.parent / rel).write_text("x", encoding="utf-8")
        sha = hashlib.sha256(b"x").hexdigest()
        run = mock.Mock(folder=self.tmp, base=self.near.parent)
        run.name = "smoke-1"
        pc_remote.write_json(self.tmp / "live.json", {"files": {names[0]: sha, names[1]: "0"}, "same": {names[2]: sha},
                                                      "held": {names[3]: sha}})
        self.assertEqual(pc.already_here(run, {}), f"suspect: 2 of its files are already here: {names[0]}, {names[2]}")
        line = pc.already_here(run, {rel: [1, sha] for rel in names})
        self.assertTrue(line.endswith(f"{names[4]} and 3 more (pc-runs/smoke-1/suspect.txt)"), line)
        self.assertEqual((self.tmp / "suspect.txt").read_text(encoding="utf-8").split(), names)

    def test_a_suspect_canary_never_passes(self):
        """Marked suspect before a resume; what is played after it is the same."""
        self.only_parity()
        self.two_spools("--canary", "spool")
        self.pc.call("suspect", name="smoke-1")
        file = self.work / "pc-runs" / "smoke-1" / "ticket.json"
        file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "suspect": True}), encoding="utf-8")
        self.played(counts(2))
        self.resumed()
        for _ in range(2):
            self.failed(*self.fetch("smoke-1"), "cross-check: 2 of 2 battles same; the run is suspect")
        code, lines = self.spool()
        self.assertEqual((code, lines[1:]), (1, ["cross-check: 2 of 2 battles same; the run is suspect",
                                                 "suspect: none of its files is here"]))

    def test_a_plan_with_a_canary_makes_no_record(self):
        self.no_records()
        mine = self.near / "unit.json"
        mine.write_text("{}", encoding="utf-8")
        self.do("smoke-1", "")
        self.assertEqual(self.start("smoke-1", "--canary", f"overlap={mine}", command=[*FLOOR, "--plan"])[0], 0)
        self.wait("smoke-1")
        self.assertEqual(self.fetch("smoke-1"), (0, ["fetch smoke-1: log only; new files: 0, not fetched"]))
        self.assertEqual(self.records(), [])

    def test_parity_in_a_tree_that_changes(self):
        self.no_records()
        real, digests = pc.until_over, pc.mac_digests

        def until_over(*a):  # from here on the tree has other code
            changed.start()
            return real(*a)
        changed = mock.patch.object(pc, "mac_digests", lambda top: {**digests(top), "engine": "another"})
        self.addCleanup(mock.patch.stopall)
        with mock.patch.object(pc, "until_over", until_over):
            code, lines = self.parity(f"print({self.REPLAY!r})")
        self.assertEqual((code, len(lines)), (6, 1), lines)
        self.assertIn("changed during the run; no record", lines[0])
        self.assertEqual(self.records(), [])

    def test_the_battles_of_an_overlap_canary_are_not_kept(self):
        code, lines = self.overlap(self.UNIT, logs=self.battles(3), fetch=False)
        for options in ([], ["--plan"]):
            code, lines = self.pcpy("spool", "smoke-1", *options)
            self.assertEqual((code, len(lines)), (4, 1), lines)
            self.assertIn("smoke-1 is an overlap canary: its battles are compared, never kept", lines[0])
        self.assertFalse((self.work / "history").exists())
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, len(lines)), (0, 1), lines)
        self.assertIn("files moved to trash/1", lines[0])
        self.assertEqual(list((self.far / "history" / "spool").glob("*")), [])
        self.assertEqual((self.pcpy("spool", "smoke-1")[0], (self.work / "history").exists()), (4, False))

    # the same unit on both machines

    UNIT = {"inputs": {"captures": ["../a"], "seeds": 2, "cost": {"seconds": 1.5}},
            "stages": [{"ranking": [{"damage": 7, "team": [1, 2]}, {"damage": 8, "team": []}]}]}

    def overlap(self, far, near=None, name="smoke-1", files=("deep/unit.json",), logs="", fetch=True):
        mine = self.near / "lineup" / "unit.json"
        mine.parent.mkdir(exist_ok=True)
        mine.write_text(json.dumps(near or self.UNIT), encoding="utf-8")
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        script = logs + "import json\n" + "".join(
            f"p = work / 'modes' / {f!r}\np.parent.mkdir(parents=True, exist_ok=True)\np.write_text({json.dumps(far)!r})\n" for f in files)
        self.do(name, script)
        code, lines = self.start(name, *SEARCH, "--canary", f"overlap={mine}", command=FLOOR)
        self.assertEqual(code, 0, lines)
        ticket = json.loads((self.root / "runs" / name / "ticket.json").read_text(encoding="utf-8"))
        self.assertEqual(ticket["canary"], "overlap=afk-work/lineup/unit.json")
        self.wait(name)
        return self.fetch(name) if fetch else (code, lines)

    def changed(self, **inputs):
        unit = json.loads(json.dumps(self.UNIT))
        unit["inputs"].update(inputs)
        return unit

    def test_overlap(self):
        self.no_records()
        self.give_record("parity")
        code, lines = self.overlap(self.changed(captures=["../../b", "c"]))
        self.assertEqual((code, lines), (0, ["fetch smoke-1: 1 of 1 files verified; cross-check: 7 of 7 fields equal, "
                                             "1 ignored; nothing adopted; 1 files moved to trash/1 on the PC"]))
        self.assertEqual(self.inbox(), {"afk-work/modes/deep/unit.json"})
        self.assertTrue((self.root / "trash" / "1" / "afk-work" / "modes" / "deep" / "unit.json").exists())
        self.assertEqual((self.far.exists(), (self.far / "modes" / "deep").exists()), (True, False))
        self.assertFalse((self.near / "modes").exists())
        self.assertFalse(self.is_open())
        self.assertIn(f"tools.raid-{pc.state_key(self.digests())}.json", self.records())

    def test_overlap_with_one_other_field(self):
        self.no_records()
        self.give_record("parity")
        far = self.changed()
        far["stages"][0]["ranking"][0]["damage"] = 987
        code, lines = self.overlap(far)
        self.failed(code, lines, "6 of 7 fields equal, 1 ignored; differs: stages/0/ranking/0/damage;")
        self.assertTrue((self.far / "modes" / "deep" / "unit.json").exists())
        self.assertEqual(self.pcpy("drop", "smoke-1")[1], ["smoke-1: dropped; 1 files moved to trash/1"])
        self.assertFalse((self.far / "modes" / "deep").exists())
        self.assertNotIn("987", lines[0])
        self.assertEqual(self.inbox(), {"afk-work/modes/deep/unit.json"})

    def test_what_equal_means(self):
        machine = pc.LINEUP["machine"]
        self.assertIn("inputs/confirmed", machine)  # how many battles a search plays ahead depends on its workers
        near = self.work / "near.json"

        def same(far, mine):
            near.write_text(json.dumps(mine), encoding="utf-8")
            return pc.same_unit([json.dumps(far).encode()], near, machine)
        far = self.changed()
        del far["inputs"]["cost"]  # a machine field on one side only
        self.assertEqual(same(far, self.UNIT), (True, "6 of 6 fields equal, 2 ignored"))
        for value in (2.0, "2", None, [], {}, [2]):
            self.assertFalse(same(self.changed(seeds=value), self.UNIT)[0], value)
        self.assertFalse(same(self.changed(more=1), self.UNIT)[0])
        self.assertTrue(same(self.changed(seeds=float("nan")), self.changed(seeds=float("nan")))[0])
        self.assertEqual(pc.same_unit([b"{"], near, machine)[0], False)

    def test_overlap_with_no_file_or_two(self):
        self.no_records()
        self.give_record("parity")
        for n, files in enumerate(((), ("other.json",), ("a/unit.json", "b/unit.json"))):
            name = f"smoke-{n}"
            code, lines = self.overlap(self.UNIT, name=name, files=files)
            self.failed(code, lines, f"cross-check: {n if n != 1 else 0} changed files have the name", name=name)
            self.assertEqual(self.pcpy("drop", name)[0], 0)

    def test_overlap_file_at_the_start(self):
        (self.tmp / "outside.json").write_text("{}", encoding="utf-8")
        for file in (self.work / "none.json", self.work, self.tmp / "outside.json", "none.json"):
            self.refuse(4, *SEARCH, "--canary", f"overlap={file}", command=FLOOR, word="names no file")
        self.refuse(4, *SEARCH, "--canary", "spool", command=FLOOR, word="(R2)")


FAKE_GATE = """import os, shlex, subprocess, sys, time
from pathlib import Path
from xml.sax.saxutils import quoteattr
here = Path.cwd()
root = here.parents[3]
work = root / 'afk-work'
options = shlex.split(os.environ['PYTEST_ADDOPTS'])
xml = Path(next(o for o in options if o.startswith('--junitxml=')).split('=', 1)[1])
def tests(*cases):  # (classname, name, what is inside)
    rows = [f'<testcase classname={quoteattr(c)} name={quoteattr(n)}>{x}</testcase>' for c, n, x in cases]
    xml.write_text(f'<testsuites><testsuite>{"".join(rows)}</testsuite></testsuites>', encoding='utf-8')
"--on-pc"
def lines(pytest='PASS 3 passed in 1.00s', data='PASS'):
    print('compileall: PASS', f'data check: {data}', f'pytest: {pytest}', 'coverage: SKIPPED, no captures', sep='\\n')
exec((root / 'do' / f'{here.name[4:]}.py').read_text(encoding='utf-8'))
"""
THREE = "tests(*(('tests.test_a.A', f'test_{n}', '') for n in 'abc'))\n"
LEFT = "the data check with every key, the personal check with the private list, the report lines"


class FrontierTest(ResultBase):
    """The row `tools.frontier rank` and its canary `twice` (ENV-12): the module writes into the account's frontier folder
    of the hot-update work folder."""

    # Plays the pair if it is not stored, writes the round's document, and notes its workers and what was there.
    PLAY = ("folder = hot / 'frontier' / 'acctx'\nfolder.mkdir(parents=True, exist_ok=True)\n"
            "workers = os.environ.get('GAMELAB_WORKERS')\npair = folder / 'rank-abcd01.json'\n"
            "with open(root / 'passes.txt', 'a') as f:\n"
            "    f.write(json.dumps([workers, sorted(p.name for p in folder.iterdir())]) + '\\n')\n"
            "second = workers == '5'\n"
            "if not pair.exists():\n    pair.write_text(json.dumps({'key': 'abcd01', 'wins': [[1, 0]]}))\n"
            "(folder / 'rank-levers.json').write_text(json.dumps({'run_at': time.time_ns(), 'pairs': [{'won': 1}]}))\n")

    def setUp(self):
        super().setUp()
        self.kept_records = self.work / "pc-runs" / "records"
        self.here, self.there = (side / "afk-work-hotupdate" / "frontier" / "acctx" for side in (self.tmp, self.root))

    def put(self, name, value, sides=2):
        for folder in (self.here, self.there)[:sides]:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(json.dumps(value), encoding="utf-8")
            os.utime(folder / name, (1_700_000_000, 1_700_000_000))

    def round(self, script=PLAY, *options, name="smoke-1", command=ROUND, wait=0):
        self.do(name, script)
        code, lines = self.start(name, *SEARCH, *(options or ("--canary", "twice")), command=command)
        self.assertEqual(code, 0, lines)
        if wait is not None:
            self.wait(name, wait)

    def passes(self):
        return [json.loads(line) for line in (self.root / "passes.txt").read_text(encoding="utf-8").splitlines()]

    def read(self, name, folder=None):
        file = (folder or self.here) / name
        return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else None

    def records(self):
        return sorted(p.name for p in self.kept_records.iterdir() if "frontier" in p.name)

    def ticket(self, name="smoke-1"):
        return json.loads((self.root / "runs" / name / "ticket.json").read_text(encoding="utf-8"))

    def rule(self, *arguments, canary=None):
        return pc.module_kind("tools.frontier", list(arguments), canary)

    def refused(self, *arguments, word, canary=None):
        with self.assertRaises(pc.PcError) as e:
            self.rule(*arguments, canary=canary)
        self.assertEqual(e.exception.code, 4, arguments)
        self.assertIn(word, str(e.exception))
        self.assertTrue(str(e.exception).endswith("(R2)"))

    def test_frontier_only_rank_may_run(self):
        for sub, why in (("report", "plays nothing"), ("levers", "plays nothing"), ("check", "plays nothing"),
                         ("closeness", "reads the history store"), ("cheapest", "has no row in the table of what may run"),
                         ("other", "has no row in the table"), ("--when", "has no row in the table")):
            self.refused(sub, *RANK[2:], word=f"tools.frontier {sub} {why}")
        self.refused(word="tools.frontier has no row in the table")
        self.refuse(4, *SEARCH, command=["tools.frontier", "cheapest"], word="(R2)")

    def test_frontier_needs_a_fixed_day(self):
        for when in ([], ["--when", "now"], ["--when"], ["--when=2026-02-30"], ["--when", "soon"], ["--when", "-5"],
                     ["--when", "2026-12-20", "--when", "2026-12-20"]):
            self.refused("rank", "--acct", "acctx", *when, word="the clock decides the season's phase and the daily buff")
        for when in (["--when", "1700000000"], ["--when=2026-12-20"]):
            self.assertEqual(self.rule("rank", "--acct", "acctx", *when), "search")

    def test_frontier_arguments(self):
        good = RANK[1:]
        self.refused("rank", "--when", "2026-12-20", word="needs one --acct or --uid")
        self.refused(*good, "--uid", "5", word="needs one --acct or --uid")
        self.refused(*good, "--held-out", "10", word="--held-out goes with --lever")
        self.refused(*ROUND[1:-1], "-1", word="--held-out takes a whole number")
        self.refused(*good, "--json", "x.json", word="`tools.upgrades value` reads rank-levers.json")
        self.refused(*good, "--results", "x", word="leave --results out")
        for number in ("--blockers", "--horizon", "--seeds", "--max-formations", "--min-wins", "--season"):
            for bad in ([number], [number, "x"], [f"{number}="], [number, "1.5"]):
                self.refused(*good, *bad, word=f"{number} takes a whole number")
            self.assertEqual(self.rule(*good, number, "2"), "search")
        for short in ("--lev", "--held", "--", "--stage"):
            self.refused(*good, short, word=f"write options in full, without {short}")
        for fine in (["--lever=pet:1=+3"], ["--lever", "pet:1=+3", "--lever", "artifact:played=+2"], ["--baseline"],
                     ["--hero-levers", "--include-saving", "--verbose"], ["a", "b", "--account-from", "auto"]):
            self.assertEqual(self.rule(*good, *fine), "search")

    def test_frontier_plan_and_show_are_checks(self):
        for still in ("--plan", "--show"):
            self.assertEqual(self.rule(*ROUND[1:], still, "--json", "x"), "check")
        for p in self.kept_records.iterdir():  # no record is asked for, and no words
            p.unlink()
        self.do("smoke-1", self.PLAY)
        self.assertEqual(self.start("smoke-1", command=[*ROUND, "--plan"])[0], 0)
        self.wait("smoke-1")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (0, "fetch smoke-1: log only; new files: 2, not fetched"))
        self.assertFalse(self.here.exists())

    def test_frontier_a_canary_is_a_round_or_one_blocker(self):
        good = RANK[1:]
        for fine in (ROUND[1:], [*good, "--blockers", "1"], [*good, "--blockers=1"]):
            self.assertEqual(self.rule(*fine, canary="twice"), "search")
        for more in ([], ["--blockers", "2"], ["--blockers", "1", "--hero-levers"]):
            self.refused(*good, *more, canary="twice", word="a canary is one unit: one --lever SPEC or more, or --blockers 1")
        for other in ("spool", "overlap=x", "twice=2"):
            self.refused(*ROUND[1:], canary=other, word="--canary for tools.frontier: twice")
        with self.assertRaisesRegex(pc.PcError, r"--canary for tools\.raid: overlap"):
            pc.module_kind("tools.raid", FLOOR[1:], "twice")

    def test_frontier_a_lever_is_no_path(self):
        spec = "hero:24:gems=12:8/12:8/10:1"
        self.assertEqual(pc.to_pc(["--lever", spec, f"--lever={spec}"], str(self.work), str(self.tmp)),
                         (["--lever", spec, f"--lever={spec}"], []))
        self.round("", command=[*RANK, "--lever", spec, f"--lever={spec}"])
        self.assertEqual(self.ticket()["arguments"], [*RANK[1:], "--lever", spec, f"--lever={spec}"])

    def test_frontier_waits_for_no_run(self):
        self.refuse(4, *SEARCH, "--canary", "twice", "--after", "other", command=ROUND, word="leave --after out (R5)")
        self.search("other", "print('nothing')")
        self.search("wrote", "(work / 'modes' / 'a.json').write_text('{}')")
        line = self.refuse(5, *SEARCH, "--canary", "twice", command=ROUND, word="wrote has written files and is not fetched")
        self.assertNotIn("other", line)
        self.assertEqual(self.fetch("wrote")[0], 0)
        self.round()

    def test_frontier_reads_the_stored_pairs_in_step(self):
        for name in ("rank-abcd01.json", "rank-levers.json", "closeness.json"):
            self.put(name, {"n": 1}, sides=1)
            line = self.refuse(6, *SEARCH, "--canary", "twice", command=ROUND, word="1 to send")
            self.assertIn("(R10; scripts/pc.py inputs --push --needs 'afk-work-hotupdate/frontier/*/rank-[0-9a-f]", line)
            wanted = [w for p in pc.MODULES["tools.frontier rank"]["inputs"] for w in ("--needs", p)]
            self.assertEqual(self.pcpy("inputs", "--push", *wanted)[0], 0)
        self.put("report.json", {"n": 1}, sides=1)  # nothing the run reads
        self.round()
        self.put("rank-abcd01.json", {"n": 2}, sides=1)  # the reports still hold no other start
        self.search("smoke-2", "")

    def test_frontier_needs_its_own_record(self):
        self.refuse(6, *SEARCH, command=ROUND, word="no canary record of tools.frontier rank")
        self.give_record("tools.frontier")
        self.refuse(6, *SEARCH, command=ROUND, word="no canary record of tools.frontier rank")
        self.give_record("tools.frontier.rank")
        self.round(self.PLAY, "--audit")
        self.assertNotIn("twice", self.ticket())
        self.assertEqual(self.fetch("smoke-1")[1][0], "fetch smoke-1: 2 of 2 files verified; adopted 2, same 0, held 0, broken 0")
        self.assertEqual([w for w, _ in self.passes()], [None])

    def test_twice_equal(self):
        self.put("rank-abcd99.json", {"n": 1})  # stored before the run: both passes find it, none compares it
        self.round(self.PLAY, "--canary", "twice", "--audit", "--workers", "3")
        ticket = self.ticket()
        self.assertEqual((ticket["twice"], ticket["row"], ticket["pack"], "cross" in ticket),
                         (5, "tools.frontier rank", "hot", False))
        self.assertEqual(self.passes(), [["3", ["rank-abcd99.json"]], ["5", ["rank-abcd99.json"]]])
        code, lines = self.pcpy("live", "smoke-1", "--once", "--tree", str(self.mac))
        self.assertEqual((code, "smoke-1 is a canary" in lines[0]), (2, True))
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (0, "fetch smoke-1: 2 of 2 files verified; second pass: 4 of 4 fields equal in 2 files; "
                                               "adopted 2, same 0, held 0, broken 0"))
        self.assertTrue(lines[1].startswith("inputs read: "), lines)
        self.assertEqual(self.read("rank-abcd01.json")["wins"], [[1, 0]])
        self.assertEqual(self.read("rank-levers.json"), self.read("rank-levers.json", self.there))
        self.assertEqual(self.records(), [f"tools.frontier.rank-{pc.state_key(self.digests())}.json"])
        self.assertFalse(self.is_open())
        self.assertEqual(self.start("smoke-2", *SEARCH, command=RANK)[0], 0)  # the record lets a batch in

    def no_verdict(self, *words, suspect):
        code, lines = self.fetch("smoke-1")
        self.assertEqual(code, 1)
        for word in (*words, "nothing adopted; no record; all are in pc-runs/smoke-1/inbox"):
            self.assertIn(word, lines[0])
        self.assertEqual((self.records(), self.here.exists(), self.is_open()), ([], False, True))
        self.assertEqual(bool(self.ticket().get("suspect")), suspect)
        self.assertEqual("; the run is suspect" in lines[0], suspect)
        return lines

    def test_twice_with_one_other_field(self):
        self.round(self.PLAY.replace("[[1, 0]]", "[[1, int(second)]]"))
        said = "second pass: 3 of 4 fields equal in 2 files; differs: rank-abcd01.json wins/0/1; the run is suspect"
        for _ in range(2):  # nor does it pass when it is asked again
            self.no_verdict(said, suspect=True)

    def test_twice_with_a_file_of_one_pass(self):
        for which, word in (("not second", "first"), ("second", "second")):
            self.round(self.PLAY + f"if {which}:\n    (folder / 'rank-abcd02.json').write_text('{{}}')\n")
            self.no_verdict(f"4 of 5 fields equal in 3 files; differs: rank-abcd02.json (only in the {word} pass)", suspect=True)
            self.assertEqual(self.pcpy("drop", "smoke-1")[0], 0)
            shutil.rmtree(self.root / "runs" / "smoke-1")
            shutil.rmtree(self.work / "pc-runs" / "smoke-1")
            self.assertFalse(self.there.exists())  # `drop` took what the second pass wrote

    def test_twice_with_another_number_of_workers(self):
        """Another split of the battles than the first pass had, also when that one had the usual number of the second, by
        --workers or by the PC's own default."""
        self.round(self.PLAY, "--canary", "twice", "--workers", "5")
        self.assertEqual([w for w, _ in self.passes()], ["5", "4"])
        self.assertEqual(self.fetch("smoke-1")[0], 0)
        (self.root / "passes.txt").unlink()
        (self.there / "rank-abcd01.json").unlink()
        (self.here / "rank-abcd01.json").unlink()
        self.commit(self.mac, {"tools/run_cost.py": "def default_workers():\n    return 5\n"})
        self.round(self.PLAY, name="smoke-2")
        self.assertEqual([w for w, _ in self.passes()], [None, "4"])

    def test_twice_with_every_pair_stored_before(self):
        """Then neither pass played a battle, and rank-levers.json, which every run writes, says nothing."""
        self.put("rank-abcd01.json", {"key": "abcd01", "wins": [[1, 0]]})
        self.round()
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, self.records()), (1, []))
        self.assertIn("second pass: 1 of 1 fields equal in 1 files; no new pair, so no battle was played twice; "
                      "nothing adopted; no record", lines[0])
        self.assertFalse((self.here / "rank-levers.json").exists())
        self.assertFalse(self.ticket().get("suspect"))

    def test_twice_without_a_result(self):
        self.round("")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, self.records()), (1, []))
        self.assertIn("second pass: 0 of 0 fields equal in 0 files; nothing adopted; no record", lines[0])

    def test_twice_after_a_module_that_failed(self):
        self.round(self.PLAY + "sys.exit(1)\n", wait=11)
        self.assertEqual(len(self.passes()), 1)
        self.assertFalse(list((self.root / "runs" / "smoke-1").glob("twice-*")))
        self.assertIn("not fetched", self.fetch("smoke-1")[1][0])

    def test_twice_when_the_second_pass_fails(self):
        self.round(self.PLAY + "if second:\n    print('it broke')\n    sys.exit(3)\n")
        self.no_verdict("second pass: it ended with exit 3, so nothing was compared", suspect=False)
        self.assertIn("it broke", (self.work / "pc-runs" / "smoke-1" / "twice.txt").read_text(encoding="utf-8"))

    def test_twice_stopped_and_resumed(self):
        """A stop in the second pass leaves no verdict; `resume` plays both passes again, from nothing."""
        flag = "if second and not (root / 'go').exists():\n    (root / 'at').touch()\n    time.sleep(60)\n"
        self.put("rank-abcd99.json", {"n": 1})
        self.round(self.PLAY + flag, wait=None)
        self.until((self.root / "at").exists)
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.assertFalse(list((self.root / "runs" / "smoke-1").glob("twice-*.json")))
        self.assertIn("not fetched", self.fetch("smoke-1")[1][0])
        (self.root / "go").touch()
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.wait("smoke-1")
        self.assertEqual(self.passes(), [[w, ["rank-abcd99.json"]] for w in (None, "5", None, "5")])
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, "4 of 4 fields equal in 2 files; adopted 2" in lines[0]), (0, True), lines)

    def test_twice_in_a_tree_with_other_code(self):
        self.round()
        with mock.patch.object(pc, "mac_digests", return_value={**self.digests(), "engine": "other"}):
            code, lines = self.fetch("smoke-1")
        self.assertEqual((code, "twice" in self.sent, self.records()), (1, False, []))
        self.assertIn("other engine than the run (R14)", lines[0])
        self.assertEqual(self.fetch("smoke-1")[0], 0)

    def test_replace_what_was_here_at_the_start(self):
        """rank-levers.json has a fixed name: the new one takes the place of the one the run began with."""
        self.put("rank-levers.json", {"old": 1})
        self.put("rank.json", {"old": 2}, sides=1)  # in no scope, and still known by its sha256
        self.put("rank-abcd99.json", {"n": 1}, sides=1)
        wanted = [w for p in pc.MODULES["tools.frontier rank"]["inputs"] for w in ("--needs", p)]
        self.assertEqual(self.pcpy("inputs", "--push", *wanted)[0], 0)
        self.round(self.PLAY + "(folder / 'rank.json').write_text('[3]')\n")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, "3 of 3 files verified" in lines[0], "adopted 3" in lines[0]), (0, True, True), lines)
        self.assertEqual((self.read("rank-levers.json")["pairs"], self.read("rank.json")), ([{"won": 1}], [3]))
        kept = self.work / "pc-runs" / "smoke-1" / "replaced"
        self.assertEqual(sorted(json.loads(p.read_text(encoding="utf-8"))["old"] for p in kept.rglob("*.json")), [1, 2])

    def test_replace_leaves_what_changed_since(self):
        self.put("rank-levers.json", {"old": 1})
        self.round()
        self.put("rank-levers.json", {"mine": 1}, sides=1)
        self.put("rank-abcd01.json", {"key": "abcd01", "wins": [[1, 0]]}, sides=1)  # the bytes the run wrote
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, "adopted 0, same 1, held 1" in lines[0]), (1, True), lines)
        self.assertEqual(self.read("rank-levers.json"), {"mine": 1})
        self.assertEqual(self.inbox(), {"afk-work-hotupdate/frontier/acctx/rank-levers.json"})

    def test_replace_only_the_names_of_the_row(self):
        self.round()
        self.put("rank-abcd01.json", {"other": 1}, sides=1)
        code, lines = self.fetch("smoke-1")  # rank-levers.json was absent: placed
        self.assertEqual((code, "adopted 1, same 0, held 1" in lines[0]), (1, True), lines)
        self.assertEqual(self.read("rank-abcd01.json"), {"other": 1})

    def test_replace_what_live_brings(self):
        self.give_record("tools.frontier.rank")
        self.put("rank-levers.json", {"old": 1})
        self.round(self.PLAY, "--audit")
        for file in self.there.iterdir():
            os.utime(file, (time.time() - 9,) * 2)
        code, lines = self.pcpy("live", "smoke-1", "--once", "--tree", str(self.mac))
        self.assertEqual((code, "1 new, 1 replaced" in lines[0]), (0, True), lines)
        self.assertEqual(self.fetch("smoke-1")[0], 0)

    def live_round(self, script=PLAY):
        """A batch whose rank-levers.json `live` has put over the one that lay here."""
        self.give_record("tools.frontier.rank")
        self.put("rank-levers.json", {"old": 1})
        self.round(script, "--audit")
        for file in self.there.iterdir():
            os.utime(file, (time.time() - 9,) * 2)
        self.assertIn("1 new, 1 replaced", self.pcpy("live", "smoke-1", "--once", "--tree", str(self.mac))[1][0])
        self.assertEqual(self.read("rank-levers.json")["pairs"], [{"won": 1}])

    def test_replace_is_undone_by_a_withdraw(self):
        self.live_round()
        self.assertEqual(self.pcpy("drop", "smoke-1", "--withdraw")[1][0].partition("; 2 live")[2],
                         " files moved to pc-runs/smoke-1/withdrawn, 1 files from before the run put back")
        self.assertEqual((self.read("rank-levers.json"), self.read("rank-abcd01.json")), ({"old": 1}, None))
        folder = self.work / "pc-runs" / "smoke-1"
        self.assertEqual([p for p in (folder / "replaced").rglob("*") if p.is_file()], [])
        self.assertEqual(self.read("rank-levers.json", folder / "withdrawn" / "afk-work-hotupdate" / "frontier" / "acctx")["pairs"],
                         [{"won": 1}])

    def test_replace_is_not_undone_over_a_later_file(self):
        self.live_round()
        (self.here / "rank-levers.json").write_text('{"mine": 1}', encoding="utf-8")
        line = self.pcpy("drop", "smoke-1", "--withdraw")[1][0]
        self.assertIn("1 live files moved to pc-runs/smoke-1/withdrawn, 1 left", line)
        self.assertNotIn("put back", line)
        self.assertEqual(self.read("rank-levers.json"), {"mine": 1})
        self.assertEqual(len([p for p in (self.work / "pc-runs" / "smoke-1" / "replaced").rglob("*") if p.is_file()]), 1)

    def test_frontier_the_owner_of_the_results_without_an_account(self):
        """accounts.json stays on this machine, so the PC would count them for the account of the round."""
        for work in (self.work, self.tmp / "afk-work-hotupdate"):
            for side in (work, self.root / work.name):
                (side / "keys").mkdir()
                for name, uid in (("acctx", "70000001"), ("other", "70000002")):
                    (side / "keys" / f"{name}.uid").write_text(uid, encoding="ascii")
                    os.utime(side / "keys" / f"{name}.uid", (1_700_000_000, 1_700_000_000))
            file = work / "keys" / "accounts.json"
            file.write_text('{"other": {"unlabelled": true}, "acctx": {"unlabelled": false}}', encoding="utf-8")
            line = self.refuse(6, *SEARCH, "--canary", "twice", command=ROUND, word="accounts.json marks another account")
            self.assertTrue(line.endswith("(R10)"))
            self.assertNotIn("7000000", line)
            self.refuse(6, command=[*ROUND, "--plan"], word="accounts.json marks another account")
            by_uid = [w for w in ROUND if w not in ("--acct", "acctx")]
            self.refuse(6, *SEARCH, "--canary", "twice", command=[*by_uid, "--uid", "70000001"], word="marks another account")
            pc.owner_named(self.tmp, "a row", ["--uid", "70000002"])
            pc.owner_named(self.tmp, "a row", ["--acct=other"])
            file.write_text("{", encoding="utf-8")
            self.refuse(6, *SEARCH, "--canary", "twice", command=ROUND, word="accounts.json: is not valid JSON")
            file.unlink()
        file.write_text('{"other": {}, "acctx": {"unlabelled": true}}', encoding="utf-8")
        self.round()

    def test_what_ifs_and_studies_are_no_stage_results(self):
        """The rows whose results are read as real ones hold what a what-if round or a study writes, and a round puts nothing
        where those are read."""
        for rel in ("afk-work-hotupdate/frontier/acctx/rank-levers.json", "afk-work-hotupdate/frontier/acctx/rank-abcd01.json",
                    "afk-work/studies/acctx/a.json", "afk-work/studies/a.json"):
            for row in ("tools.lineup", "tools.stage_pngs", "tools.raid", "tools.replay_all", "tools.modes dura"):
                self.assertEqual(pc_remote.classify(rel, pc.MODULES[row]["adopt"]), "held", (rel, row))
        for rel in ("afk-work/lineup/1.json", "afk-work-hotupdate/lineup/1.json", "afk-work/modes/acctx/a.json",
                    "afk-work/studies/a.json", "afk-work-hotupdate/frontier/acctx/valued.json"):
            self.assertEqual(pc_remote.classify(rel, pc.MODULES["tools.frontier rank"]["adopt"]), "held", rel)
        for rel in ("afk-work/lineup/1.json", "afk-work-hotupdate/lineup/1.json", "afk-work-hotupdate/frontier/acctx/rank.json"):
            self.assertEqual(pc_remote.classify(rel, pc.MODULES["tools.modes dream-realm"]["adopt"]), "held", rel)


class DuraTest(ResultBase):
    """The row `tools.modes dura` (ENV-12): one floor after another through tools.lineup, whose options follow a `--`."""
    battles, played = EqualityTest.battles, EqualityTest.played
    RESULT = ("(work / 'modes' / 'acctx').mkdir(parents=True, exist_ok=True)\n"
              "(work / 'modes' / 'acctx' / 'dura-2026-12-20-t2-f3.json').write_text('{}')\n")

    def refused(self, *arguments, word, canary=None):
        with self.assertRaises(pc.PcError) as e:
            pc.module_kind("tools.modes", list(arguments), canary)
        self.assertEqual(e.exception.code, 4, arguments)
        self.assertIn(word, str(e.exception))
        self.assertTrue(str(e.exception).endswith("(R2)"))

    def kind(self, *arguments, canary=None):
        return pc.module_kind("tools.modes", list(arguments), canary)

    def test_row_of(self):
        for module, arguments, row in (("tools.modes", ["dura", "x"], "tools.modes dura"), ("tools.modes", ["x", "dura"], None),
                                       ("tools.modes", [], None), ("tools.raid", ["search"], "tools.raid"),
                                       ("tools.raid", [], "tools.raid"), ("tools.frontier", ["rank"], "tools.frontier rank")):
            self.assertEqual(pc.row_of(module, arguments), row)
        self.assertEqual(pc.ticket_row({"module": "tools.raid"}), "tools.raid")

    def test_dura_other_subcommands_have_no_row(self):
        for sub, why in (*((sub, "has no row in the table of what may run on the PC (R2)")
                           for sub in ("union-campaign", "dream")),
                         ("fetch", "talks to the game's servers")):
            self.refused(sub, *DURA[2:], word=f"tools.modes {sub} {why}")
        self.refused(word="tools.modes has no row in the table")
        self.refuse(4, *SEARCH, command=["tools.modes", "union-campaign", *DATE], word="(R2)")

    def test_dura_needs_one_day(self):
        good = ["dura", "captures", "--acct", "acctx", "--tower", "2"]
        self.refused(*good, word="tools.modes dura needs --date YYYY-MM-DD: its default follows the clock")
        self.refused(*good, "--", *DATE, word="without --date")
        self.refused(*good, *DATE, *DATE, word="tools.modes dura takes one --date")
        for bad in (["--date", "2026-02-30"], ["--date=today"], ["--date"], ["--date="]):
            self.refused(*good, *bad, word="is no day YYYY-MM-DD")
        self.assertEqual(self.kind(*good, "--date=2026-12-20"), "search")
        self.refused("dura", *DATE, word="tools.modes dura needs one --acct")
        self.refused("dura", *DATE, "--uid", "5", word="tools.modes dura needs one --acct")

    def test_dura_options_in_full_on_both_sides(self):
        good = DURA[1:]
        self.refused(*good, "--", "--effort", "full", "--", "--plan", word="one -- at most")
        for short in ("--dat", "--from", "--stage", "--plan"):
            self.refused(*good, short, word=f"write options in full, without {short}")
        for short in ("--pla", "--fi", "--see", "--work", "--eff"):
            self.refused(*good, "--", short, "5", word=f"in full, without {short}: another one changes what is played")
        for fine in (["--"], ["--", "--effort", "quick", "--workers=4", "--seeds", "5", "--phase1-seeds", "2", "--top", "9"],
                     ["--", "--place-when", "always", "--place", "4", "--place-search", "swap", "--place-top=3",
                      "--place-moves", "9", "--pet-search", "off", "--pet-top", "1"],
                     ["--state", "x", "--utc-offset", "2", "--extra=3", "--account-from", "auto"]):
            self.assertEqual(self.kind(*good, *fine), "search")

    def test_dura_only_the_size_of_the_search_goes_to_lineup(self):
        """Anything else would play another battle or for another account, in the file of the floor's own result."""
        good = [*DURA[1:], "--"]
        for name in ("--std-level", "--battle-kind", "--battle-field", "--uid", "--acct", "--account", "--account-from", "--stage",
                     "--team", "--what-if", "--flip", "--battle", "--json", "--buff-date", "--pool", "--size", "--ults",
                     "--score", "--artifacts", "--history", "--extra", "--seed-from", "--slots", "--show"):
            for given in ([name, "1"], [f"{name}=1"], ["--effort", "quick", name], ["--seeds", name], ["--plan", name]):
                self.refused(*good, *given, word=f"without {name}: another one changes what is played or for whom")
        for stray in (["x"], ["--effort", "quick", "x"], ["--effort=quick", "x"], ["--plan", "x"]):  # a capture folder more
            self.refused(*good, *stray, word="without x")
        self.refused(*good, "--fit", "5", word="name --effort")
        self.assertEqual(self.kind(*good, "--fit", "5", "--plan"), "check")
        self.assertEqual(self.kind(*DURA[1:], "--show"), "check")

    def test_dura_a_canary_is_one_floor(self):
        self.assertEqual(self.kind(*DURA[1:], "--", "--effort", "full", canary="spool"), "search")
        head, floor = DURA[1:6], ["--from-floor", "3", "--to-floor", "3"]
        for unit in ([], floor, ["--tower", "2", "--tower", "3", *floor], ["--tower", "x", *floor]):
            self.refused(*head, *unit, canary="spool", word="tools.modes dura needs one --tower T")
        for unit in (["--tower", "2"], ["--tower", "2", "--from-floor", "3"], ["--tower", "2", *floor[:3], "4"]):
            self.refused(*head, *unit, canary="spool", word="a canary is one unit: one --tower T, and --from-floor F")
        self.refused(*DURA[1:], canary="twice", word="--canary for tools.modes: spool")
        self.refuse(4, *SEARCH, "--canary", "spool", command=DURA[:-1] + ["4"], word="a canary is one unit")

    def test_dura_a_state_outside_the_inputs(self):
        (self.work / "elsewhere").mkdir()
        (self.work / "elsewhere" / "a").write_text("a", encoding="utf-8")
        self.refuse(6, *SEARCH, "--canary", "spool", command=[*DURA, "--state", str(self.work / "elsewhere")],
                    word="(R10; --needs PATTERN)")

    def test_dura_has_its_own_record(self):
        for other in ("tools.raid", "tools.modes", "tools.lineup"):
            self.give_record(other)
        self.refuse(6, *SEARCH, command=DURA, word="no canary record of tools.modes dura")
        for record in (self.work / "pc-runs" / "records").glob("tools.raid-*"):
            record.unlink()
        self.give_record("tools.modes.dura")
        self.refuse(6, *SEARCH, command=FLOOR, word="no canary record of tools.raid")
        self.assertEqual(self.start("smoke-1", *SEARCH, command=DURA)[0], 0)

    def test_dura_canary(self):
        """From the start to the record: the PC plays the floor's battles again, and the file goes where /modes reads."""
        self.do("smoke-1", self.battles(3) + self.RESULT)
        self.played(counts(3))
        command = [*DURA, "--", "--effort", "full"]
        code, lines = self.start("smoke-1", *SEARCH, "--canary", "spool", "--audit", command=command)
        self.assertEqual(code, 0, lines)
        self.wait("smoke-1")
        ticket = json.loads((self.root / "runs" / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
        self.assertEqual((ticket["row"], ticket["cross"], ticket["pack"], ticket["arguments"]),
                         ("tools.modes dura", 32, "hot", command[1:]))
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (0, "fetch smoke-1: 1 of 1 files verified; cross-check: 3 of 3 battles same; "
                                               "adopted 1, same 0, held 0, broken 0"), lines)
        self.assertTrue((self.near / "modes" / "acctx" / "dura-2026-12-20-t2-f3.json").is_file())
        records = [p.name for p in (self.work / "pc-runs" / "records").iterdir()]
        self.assertIn(f"tools.modes.dura-{pc.state_key(self.digests())}.json", records)
        self.do("smoke-2", "")
        self.assertEqual(self.start("smoke-2", *SEARCH, command=DURA[:8])[0], 0)  # the record lets a batch in
        self.wait("smoke-2")

    def test_dura_ticket_has_cross_and_raid_none(self):
        """What the runner plays again is decided by the row's canary."""
        self.search("a-floor")
        self.do("a-tower", "")
        self.give_record("tools.modes.dura")
        self.assertEqual(self.start("a-tower", *SEARCH, command=DURA)[0], 0)
        self.wait("a-tower")
        for name, cross in (("a-floor", None), ("a-tower", 32)):
            for folder in (self.root / "runs", self.work / "pc-runs"):
                self.assertEqual(pc_remote.ticket_of(folder / name).get("cross"), cross)

    def test_dura_a_ticket_from_before_rows_had_names(self):
        self.search("smoke-1", "(work / 'modes' / 'a.json').write_text('{}')", "--canary", "overlap=" + self.held("a.json"),
                    wait=True)
        for folder in (self.root / "runs", self.work / "pc-runs"):
            ticket = json.loads((folder / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
            self.assertEqual(ticket.pop("row"), "tools.raid")
            (folder / "smoke-1" / "ticket.json").write_text(json.dumps(ticket), encoding="utf-8")
        self.assertFalse((self.work / "pc-runs" / "smoke-1" / "replace.json").exists())
        for record in (self.work / "pc-runs" / "records").glob("tools.raid-*"):
            record.unlink()
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, "fields equal" in lines[0]), (0, True), lines)
        self.assertTrue((self.work / "pc-runs" / "records" / f"tools.raid-{pc.state_key(self.digests())}.json").is_file())

    def held(self, name):
        """A file of this machine that an overlap canary compares with."""
        file = self.near / "kept" / name
        file.parent.mkdir()
        file.write_text("{}", encoding="utf-8")
        return str(file)


class LegendTest(ResultBase):
    """The row `tools.modes legend-trial` (OPT-63): Dura's shape, one tower a run, and a floor file that may be replaced."""
    battles, played = EqualityTest.battles, EqualityTest.played
    kind, refused = DuraTest.kind, DuraTest.refused
    FILE = "modes/acctx/legend-trial-2026-12-20-t2-f3.json"

    @staticmethod
    def floor(wins, login=1, pack="p", seeds=3, state="s"):
        return json.dumps({"inputs": {"account": {"login_ms": login, "state": state}, "pack_hash": pack,
                                      "seed_list": list(range(seeds))},
                           "stages": {"77": {"ranking": [{"team": [1], "wins": 0}], "placed": [{"team": [2], "wins": wins}]}}})

    def saved(self, text):
        """The floor's file as both machines have it."""
        for base in (self.near, self.far):
            file = base / self.FILE
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
            os.utime(file, (1_700_000_000, 1_700_000_000))

    def test_legend_needs_an_account_a_day_and_a_tower(self):
        head = ["legend-trial", "x"]
        self.refused(*head, *DATE, "--tower", "2", word="tools.modes legend-trial needs one --acct")
        self.refused(*head, *DATE, "--tower", "2", "--uid", "5", word="tools.modes legend-trial needs one --acct")
        good = [*head, "--acct", "acctx", "--tower", "2"]
        self.refused(*good, word="tools.modes legend-trial needs --date")
        self.refused(*good, *DATE, *DATE, word="takes one --date")
        self.refused(*good, "--date", "2026-02-30", word="is no day")
        self.assertEqual(self.kind(*good, *DATE), "search")
        for tower in ([], ["--tower", "1", "--tower", "2"], ["--tower"], ["--tower", "x"], ["--tower="]):
            self.refused(*head, "--acct", "acctx", *DATE, *tower, word="needs one --tower T")

    def test_legend_options_in_full_on_both_sides(self):
        good = LEGEND[1:]
        for short in ("--dat", "--from", "--carr", "--search", "--utc-offset", "--plan"):
            self.refused(*good, short, word=f"write options in full, without {short}")
        self.refused(*good, "--", "--effort", "full", "--", "--plan", word="one -- at most")
        for name in ("--std-level", "--battle", "--json", "--pool", "--size", "--score", "--acct", "--uid", "--extra", "--eff", "x"):
            self.refused(*good, "--", name, word=f"without {name}: another one changes what is played")
        self.refused(*good, "--", "--fit", "5", word="name --effort")
        for fine in (["--carry"], ["--carry", "--searches", "0"], ["--searches=2", "--carry", "--", "--effort", "quick"],
                     ["--state", "x", "--extra=3"], ["--", *(w for o in pc.SIZE_OPTIONS if o != "--fit" for w in (o, "1"))]):
            self.assertEqual(self.kind(*good, *fine), "search", fine)

    def test_floor_ladder_options(self):
        for good in (LEGEND[1:], DURA[1:]):
            for bad in (["--searches", "1"], ["--carry", "--searches"], ["--carry", "--searches", "-1"], ["--carry", "--searches=x"],
                        ["--carry", "--searches", "1", "--searches", "2"]):
                self.refused(*good, *bad, word="--searches takes one whole number and goes with --carry")
            for bad in (["--records"], ["--records", "--show"], ["--records", "--", "--plan"]):
                self.refused(*good, *bad, word="--records goes with --carry")
            for bad in (["--record", "--carry"], ["--carry", "--records=1", "--recs"]):
                self.refused(*good, *bad, word="write options in full")
            self.refused(*good, "--carry", "--records", "--", "--pool", "1,2,3,4,5", word="without --pool")
            for fine in (["--carry"], ["--carry", "--searches", "0"], ["--carry", "--records"], ["--records", "--searches=2", "--carry"]):
                self.assertEqual(self.kind(*good, *fine), "search", fine)
                self.assertEqual(self.kind(*good, *fine, "--", "--plan"), "check", fine)
        for tower in ([], ["--tower", "1", "--tower", "2"], ["--tower="]):
            for more in ([], ["--carry"]):
                self.refused("dura", "--acct", "acctx", *DATE, *tower, *more, word="tools.modes dura needs one --tower T")
            self.assertEqual(self.kind("dura", "--acct", "acctx", *DATE, *tower, "--show"), "check")

    def test_legend_checks_and_the_report(self):
        for still in (["--show"], ["--", "--plan"], ["--carry", "--", "--plan", "--fit", "5"]):
            self.assertEqual(self.kind(*LEGEND[1:], *still), "check")
        for report in (["--report"], ["--report", "--show"], ["--carry", "--report"]):
            self.refused(*LEGEND[1:], *report, word="--report plays nothing: run it on this machine")

    def test_legend_a_canary_is_one_floor(self):
        self.assertEqual(self.kind(*LEGEND[1:], "--carry", canary="spool"), "search")
        head = LEGEND[1:-4]
        for unit in ([], ["--from-floor", "3"], ["--from-floor", "3", "--to-floor", "4"]):
            self.refused(*head, *unit, canary="spool", word="a canary is one unit: one --tower T, and --from-floor F")
        self.refused(*LEGEND[1:], canary="twice", word="--canary for tools.modes: spool")

    def test_legend_a_canary_on_a_saved_floor(self):
        self.saved(self.floor(0))
        self.refuse(4, *SEARCH, "--canary", "spool", command=[*LEGEND, "--carry"], word="--carry may play no battle there")
        self.do("smoke-1", "")
        self.assertEqual(self.start("smoke-1", *SEARCH, "--canary", "spool", command=LEGEND)[0], 0)  # it plays the floor
        self.wait("smoke-1")
        self.assertEqual(self.pcpy("drop", "smoke-1")[0], 0)
        self.do("smoke-2", "")
        other = [*LEGEND[:-3], "4", "--to-floor", "4", "--carry"]
        self.assertEqual(self.start("smoke-2", *SEARCH, "--canary", "spool", command=other)[0], 0)
        self.wait("smoke-2")

    def test_legend_a_state_outside_the_inputs(self):
        (self.work / "elsewhere").mkdir()
        (self.work / "elsewhere" / "a").write_text("a", encoding="utf-8")
        self.refuse(6, *SEARCH, "--canary", "spool", command=[*LEGEND, "--state", str(self.work / "elsewhere")],
                    word="(R10; --needs PATTERN)")

    def test_legend_has_its_own_record(self):
        self.give_record("tools.modes.dura")
        self.refuse(6, *SEARCH, command=LEGEND, word="no canary record of tools.modes legend-trial")

    def test_legend_canary(self):
        self.do("smoke-1", self.battles(3) + f"(work / 'modes' / 'acctx').mkdir()\n(work / {self.FILE!r}).write_text('{{}}')\n")
        self.played(counts(3))
        code, lines = self.start("smoke-1", *SEARCH, "--canary", "spool", command=[*LEGEND, "--carry"])
        self.assertEqual(code, 0, lines)
        self.wait("smoke-1")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (0, "fetch smoke-1: 1 of 1 files verified; cross-check: 3 of 3 battles same; "
                                               "adopted 1, same 0, held 0, broken 0"), lines)
        records = [p.name for p in (self.work / "pc-runs" / "records").iterdir()]
        self.assertIn(f"tools.modes.legend-trial-{pc.state_key(self.digests())}.json", records)

    def again(self, name, old, new):
        """The file here and the counts, after a run that began with `old` in the floor's file wrote `new` there."""
        self.saved(old)
        self.give_record("tools.modes.legend-trial")
        self.do(name, f"(work / {self.FILE!r}).write_text({new!r})\n")
        self.assertEqual(self.start(name, *SEARCH, command=[*LEGEND, "--carry"])[0], 0)
        self.wait(name)
        lines = self.fetch(name)[1]
        kept = [p.read_text(encoding="utf-8") for p in (self.work / "pc-runs" / name / "replaced").rglob("*.json")]
        return (self.near / self.FILE).read_text(encoding="utf-8"), kept, re.search(r"adopted \d.*?held \d", lines[0])[0]

    def test_legend_a_win_takes_the_place_of_a_blocker(self):
        old, new = self.floor(1), self.floor(3)
        self.assertEqual(self.again("smoke-1", old, new), (new, [old], "adopted 1, same 0, held 0"))

    def test_legend_a_win_is_not_replaced_by_a_loss(self):
        old, new = self.floor(3), self.floor(2)
        self.assertEqual(self.again("smoke-1", old, new), (old, [], "adopted 0, same 0, held 1"))
        self.assertEqual(self.inbox(), {f"afk-work/{self.FILE}"})

    def test_legend_a_newer_login_takes_the_place_of_a_win(self):
        old, new = self.floor(3), self.floor(2, login=2)
        self.assertEqual(self.again("smoke-1", old, new), (new, [old], "adopted 1, same 0, held 0"))

    def test_legend_a_file_changed_here_since_the_start_stays(self):
        self.saved(self.floor(1))
        self.give_record("tools.modes.legend-trial")
        self.do("smoke-1", f"(work / {self.FILE!r}).write_text({self.floor(3)!r})\n")
        self.assertEqual(self.start("smoke-1", *SEARCH, command=LEGEND)[0], 0)
        self.wait("smoke-1")
        (self.near / self.FILE).write_text(self.floor(0), encoding="utf-8")
        self.assertIn("held 1", self.fetch("smoke-1")[1][0])
        self.assertEqual((self.near / self.FILE).read_text(encoding="utf-8"), self.floor(0))

    def test_which_floor_file_is_better(self):
        """Each: the saved floor, the new one, whether the saved one stays."""
        floor = self.floor
        nobody = json.loads(floor(0))
        nobody["stages"]["77"] = {"ranking": [], "placed": []}
        for old, new, stays in (
                (floor(3), floor(2), True), (floor(3), floor(0), True), (floor(3), floor(3), False),
                (floor(3), json.dumps(nobody), True),
                (floor(10, seeds=10), floor(3), True), (floor(10, seeds=10), floor(2), True),
                (floor(3), floor(9, seeds=10), False), (floor(3), floor(10, seeds=10), False),
                (floor(3, seeds=10), floor(3), False), (floor(2), floor(0), False), (floor(2), floor(0, seeds=2), False),
                (floor(3), floor(2, pack="q"), False), (floor(3), floor(2, login=2), False),
                (floor(3), floor(2, state="t"), False), (floor(10, seeds=10), floor(3, login=2), False),
                *((old, bad, True) for old in (floor(3), floor(2), json.dumps(nobody)) for bad in ("{}", "[", "[]", "null", '{"inputs": {}, "stages": {}}')),
                *((bad, floor(0), False) for bad in ("{}", "[", "", "null")), ("{}", "{}", False)):
            self.assertEqual(pc.loses_a_win(old.encode(), new.encode()), stays, (old, new))

    def test_legend_the_number_of_seeds_counts(self):
        kept, put = "adopted 0, same 0, held 1", "adopted 1, same 0, held 0"
        floor = self.floor
        for i, (old, new, how) in enumerate((
                (floor(10, seeds=10), floor(3), kept), (floor(3), floor(9, seeds=10), put), (floor(3), floor(2), kept),
                (floor(3), floor(10, seeds=10), put), (floor(3, seeds=10), floor(3), put), (floor(3), "{}", kept), (floor(2), "{}", kept))):
            with self.subTest(old=old, new=new):
                self.assertEqual(self.again(f"smoke-{i}", old, new), (new, [old], how) if how == put else (old, [], how))

    def write(self, text):
        return f"p = work / {self.FILE!r}\np.parent.mkdir(parents=True, exist_ok=True)\np.write_text({text!r})\n"

    def play(self, name, script, *options, command=LEGEND):
        self.do(name, script)
        code, lines = self.start(name, *SEARCH, *options, command=command)
        self.assertEqual(code, 0, lines)

    def here(self):
        return (self.near / self.FILE).read_text(encoding="utf-8")

    def test_legend_a_floor_waits_for_the_fetch_of_the_run_before(self):
        self.give_record("tools.modes.legend-trial")
        self.saved(self.floor(1))
        self.play("smoke-1", self.write(self.floor(3)))
        self.wait("smoke-1")
        for command in (LEGEND, [*LEGEND, "--carry"], LEGEND[:-4], [*LEGEND[:-4], "--to-floor", "9"]):
            self.refuse(5, *SEARCH, name="smoke-2", command=command,
                        word="smoke-1 plays the same floors and is not fetched: smoke-2 would write over its results; fetch or "
                             "drop smoke-1 first (R5)")
        self.assertIn("adopted 1", self.fetch("smoke-1")[1][0])
        self.play("smoke-2", self.write(self.floor(2)))
        self.wait("smoke-2")
        self.assertIn("held 1", self.fetch("smoke-2")[1][0])
        self.assertEqual(self.here(), self.floor(3))

    def test_legend_no_chain_on_the_same_floors(self):
        self.give_record("tools.modes.legend-trial")
        self.play("smoke-1", "import time\nwhile not (work.parent / 'go').exists(): time.sleep(0.05)")  # it has written nothing yet
        self.until(lambda: self.state("smoke-1") == "running")
        other = [*LEGEND[:-3], "4", "--to-floor", "4"]
        self.refuse(5, *SEARCH, "--after", "smoke-1", name="smoke-2", command=LEGEND,
                    word="smoke-1 plays the same floors and is running: smoke-2 would write over its results; wait for smoke-1 and "
                         "fetch it, or stop it, then `fetch --partial` (R5)")
        self.play("smoke-2", "", "--after", "smoke-1", command=other)
        for command, first in ((LEGEND, "smoke-1 plays the same floors and is running"),  # not only the last one
                               (other, "smoke-2 plays the same floors and is queued"), (LEGEND[:-4], "smoke-1 plays the same floors")):
            self.refuse(5, *SEARCH, "--after", "smoke-2", name="smoke-3", command=command, word=first)
        (self.root / "go").touch()
        self.wait("smoke-2")
        self.play("smoke-3", self.write(self.floor(3)))  # neither of them wrote a file
        self.wait("smoke-3")

    def test_legend_a_resume_waits_for_the_fetch_of_the_same_floors(self):
        self.give_record("tools.modes.legend-trial")
        self.play("other", "import time\nwhile not (work.parent / 'go').exists(): time.sleep(0.05)",
                  command=[*LEGEND[:-3], "4", "--to-floor", "4"])
        self.play("smoke-1", self.write(self.floor(2)), "--after", "other")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)  # it never ran
        (self.root / "go").touch()
        self.wait("other")
        self.play("smoke-2", self.write(self.floor(3)))
        self.wait("smoke-2")
        code, lines = self.pcpy("resume", "smoke-1")
        self.assertEqual((code, len(lines)), (5, 1), lines)
        self.assertIn("fetch or drop smoke-2 first (R5)", lines[0])
        self.assertIn("adopted 1", self.fetch("smoke-2")[1][0])
        self.assertEqual(self.pcpy("resume", "smoke-1")[0], 0)
        self.wait("smoke-1")
        self.assertIn("held 1", self.fetch("smoke-1")[1][0])
        self.assertEqual(self.here(), self.floor(3))

    def test_legend_which_runs_have_a_floor_in_common(self):
        def floors(*more, acct="acctx", day="2026-12-20", tower="2"):
            return pc.floors_of(["legend-trial", "x", "--acct", acct, "--date", day, "--tower", tower, *more])
        one = floors("--from-floor", "3", "--to-floor=5")
        self.assertEqual(one, {"file": self.FILE[:-6], "from": 3, "to": 5})
        for other, same in ((one, True), (floors(), True), (floors("--from-floor", "5"), True), (floors("--from-floor", "6"), False),
                            (floors("--to-floor", "3"), True), (floors("--to-floor", "2"), False), (floors(tower="02"), True),
                            (floors(tower="1"), False), (floors(day="2026-12-21"), False), (floors(acct="b"), False), (None, False)):
            self.assertEqual((pc_remote.same_floors(one, other), pc_remote.same_floors(other, one)), (same, same), other)

    def test_legend_a_check_claims_no_floors(self):
        self.play("smoke-1", "", command=[*LEGEND, "--show"])
        self.wait("smoke-1")
        ticket = json.loads((self.root / "runs" / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
        self.assertNotIn("floors", ticket)

    def test_legend_what_a_killed_carry_leaves(self):
        self.give_record("tools.modes.legend-trial")
        self.saved(self.floor(1))
        self.play("smoke-1", f"(work / {self.FILE + '.carry'!r}).write_text('{{}}')\nsys.exit(3)", command=[*LEGEND, "--carry"])
        self.wait("smoke-1", 11)
        code, lines = self.fetch("smoke-1", "--partial")
        self.assertEqual((code, "held 1" in lines[0]), (1, True), lines)
        self.refuse(6, *SEARCH, name="smoke-2", command=LEGEND, word="1 pc-only")
        self.assertEqual(self.pcpy("inputs", "--prune")[0], 0)
        self.play("smoke-2", "")
        self.wait("smoke-2")


class HereRunTest(ResultBase):
    """A whole run on the PC itself: the anchor's `systemd-run` is a fake that starts the command."""
    PLACE = pc.Here
    FILE, floor, saved, again = LegendTest.FILE, staticmethod(LegendTest.floor), LegendTest.saved, LegendTest.again

    def setUp(self):
        super().setUp()
        self.fake("systemd-run", "subprocess.Popen(sys.argv[sys.argv.index('--') + 1:], start_new_session=True, "
                  "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)")

    def write_config(self, value):
        super().write_config({"here": True, **{k: v for k, v in value.items() if k not in ("ssh", "distro", "user")}})

    def test_a_run_ends_and_its_file_is_placed(self):
        self.search("smoke-1", "(work / 'modes' / 'one.json').write_text('{}')")
        self.assertEqual(len(self.calls.read_text(encoding="utf-8").splitlines()), 1)
        self.assertFalse((self.near / "modes" / "one.json").exists())  # the run root is a folder of its own
        self.assertEqual(self.fetch("smoke-1"),
                         (0, ["fetch smoke-1: 1 of 1 files verified; adopted 1, same 0, held 0, broken 0"]))
        self.assertEqual((self.near / "modes" / "one.json").read_text(encoding="utf-8"), "{}")

    def test_start_refuses_a_link_that_leads_out(self):
        (self.near / "studies").mkdir()
        (self.far / "studies").symlink_to(self.near / "studies")
        self.assertIn("leads out of it: afk-work/studies", self.refuse(2, *SEARCH, command=FLOOR))
        self.assertIn("leads out of it: afk-work/studies", self.pcpy("resume", "smoke-1")[1][0])
        (self.far / "studies").unlink()
        self.search("smoke-1")

    def harmful(self, name="smoke-1"):
        """A live run that has written half a result, and then a link of its root that leads into the project."""
        self.search(name, "(work / 'modes' / 'half.json').write_text('{')\nprint('ready', flush=True)\n"
                          "import time; time.sleep(60)", wait=False)
        log = self.root / "runs" / name / "attempt-1.log"
        self.until(lambda: log.exists() and "ready" in log.read_text(encoding="utf-8"))
        (self.near / "studies").mkdir()
        self.link = self.far / "studies"
        self.link.symlink_to(self.near / "studies")

    def test_stop_ends_a_run_while_something_is_wrong(self):
        self.harmful()
        for verb in (("look", "smoke-1"), ("runs",), ("drop", "smoke-1")):
            self.assertEqual(self.pcpy(*verb)[0], 2, verb)
        self.assertEqual(self.state("smoke-1"), "running")
        code, lines = self.pcpy("stop", "smoke-1")
        self.assertEqual((code, len(lines), lines[0]), (0, 2, "smoke-1: attempt 1 stopped"), lines)
        self.assertIn("a link that leads out of it: afk-work/studies", lines[1])
        self.assertEqual(self.state("smoke-1"), "stopped")
        self.assertFalse(pc_remote.group_size(self.record("smoke-1")["pid"]))
        self.assertEqual((self.far / "modes" / "half.json").read_text(encoding="utf-8"), "{")  # nothing was moved
        self.assertFalse((self.root / "runs" / "smoke-1" / "broken").exists())
        self.link.unlink()
        code, lines = self.pcpy("resume", "smoke-1")  # it would take the half result for a saved one
        self.assertEqual((code, len(lines)), (4, 1), lines)
        self.assertIn("fetch smoke-1 --partial, or drop smoke-1", lines[0])
        self.assertIn("broken 1", self.fetch("smoke-1", "--partial")[1][0])

    def test_stop_is_refused_when_it_would_go_through_the_link(self):
        self.harmful()
        self.link.unlink()
        pid = self.record("smoke-1")["pid"]
        for place in ("runs", "staging"):
            there = self.root / place
            there.rename(self.near / place)
            there.symlink_to(self.near / place)
            with mock.patch.object(pc, "unit_of", return_value="run-r1.service") as unit:
                code, lines = self.pcpy("stop", "smoke-1")
            unit.assert_called_once_with(pid)
            self.assertEqual((code, len(lines)), (2, 1), lines)
            for word in (f"a link that leads out of it: {place}", f"process {pid}", f"`kill -INT -- -{pid}`",
                         "`systemctl --user stop run-r1.service`", "then fetch smoke-1 --partial, or drop smoke-1",
                         "do not resume it"):
                self.assertIn(word, lines[0])
            self.assertTrue(pc_remote.group_size(pid))
            there.unlink()
            (self.near / place).rename(there)
        self.assertEqual(self.pcpy("stop", "smoke-1")[1], ["smoke-1: attempt 1 stopped"])
        (self.root / "staging" / "x").symlink_to(self.near)
        for name in ("smoke-1", "Not-a-name"):
            self.assertIn(f"no live process of {name} was found", self.pcpy("stop", name)[1][0])

    def test_stop_with_a_link_of_the_project_into_the_run_root(self):
        """The check of the config refuses the root then; for `stop` it is one more thing that is wrong."""
        self.harmful()
        self.link.unlink()
        (self.near / "seen").symlink_to(self.far / "modes")
        self.assertEqual(self.pcpy("look", "smoke-1")[0], 2)
        code, lines = self.pcpy("stop", "smoke-1")
        self.assertEqual((code, len(lines), lines[0]), (0, 2, "smoke-1: attempt 1 stopped"), lines)
        self.assertIn("`wsl_root` or `tests_root` is, holds or lies in a folder of the project", lines[1])
        self.assertEqual(self.state("smoke-1"), "stopped")

    UNSORTED = "smoke-1 was stopped while something was wrong below the run root"

    def test_no_run_begins_while_a_half_result_may_lie_there(self):
        self.harmful()
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.link.unlink()
        self.assertIn("fetch smoke-1 --partial, or drop smoke-1", self.refuse(4, name="smoke-2", word=self.UNSORTED))
        self.assertIn(self.UNSORTED, self.start("smoke-2", "--dry")[1][0])
        with self.assertRaises(pc.PcError) as e:  # also when the stop came after the checks of the start
            self.transport(pc.load_config()).call("prepare", ticket={"name": "smoke-2"})
        self.assertIn(self.UNSORTED, str(e.exception))
        self.assertEqual(self.pcpy("drop", "smoke-1")[0], 0)
        self.assertFalse((self.far / "modes" / "half.json").exists())
        self.begin("smoke-2")
        self.wait("smoke-2")

    def test_stop_names_what_outlived_the_leader_of_its_run(self):
        self.harmful()
        self.link.unlink()
        pid = self.record("smoke-1")["pid"]
        os.kill(pid, signal.SIGKILL)
        self.until(lambda: pc_remote.pid_start(pid) is None)
        left = pc_remote.left_of(self.record("smoke-1"))
        self.assertTrue(left)
        self.assertNotIn(pid, left)
        code, lines = self.pcpy("stop", "smoke-1")
        self.assertEqual((code, len(lines)), (1, 2), lines)
        self.assertTrue(lines[0].endswith("; nothing to stop"), lines)
        self.assertIn(f"still live: {' '.join(map(str, left))}", lines[1])
        self.assertEqual(pc_remote.left_of(self.record("smoke-1")), left)  # named, not ended
        self.assertIn(f"still live: {' '.join(map(str, left))}", pc.by_hand(self.root, "smoke-1"))
        with mock.patch.object(pc_remote, "pid_start", return_value="another"):  # the number is another process's now
            self.assertEqual(pc_remote.left_of(self.record("smoke-1")), [])

    def test_stop_with_a_record_that_cannot_be_read(self):
        self.harmful()
        self.link.unlink()
        file = self.root / "runs" / "smoke-1" / "attempt-1.json"
        whole = file.read_text(encoding="utf-8")
        for text in ("{", "[]", '{"pid": "7", "start": "x"}', '{"pid": 7}'):
            for bad in (False, True):
                file.write_text(text, encoding="utf-8")
                if bad:
                    (self.root / "staging" / "x").symlink_to(self.near)
                code, lines = self.pcpy("stop", "smoke-1")
                self.assertEqual((code, len(lines)), (2, 1), (text, lines))
                self.assertIn("the record of smoke-1 cannot be read", lines[0])
                self.assertIn("`ps -A -o pid,pgid,lstart,args | grep runs/smoke-1/`", lines[0])
                self.assertNotIn("no live process", lines[0])
                self.assertEqual("take away what is wrong below the run root (`runs` names it), then `drop" in lines[0], bad)
                (self.root / "staging" / "x").unlink(missing_ok=True)
        file.write_text(whole, encoding="utf-8")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)

    def test_what_stop_advises_for_a_record_with_a_wrong_text_works(self):
        self.follow_the_advice(("{", "[]", '{"pid": 7}', NESTED))
        self.follow_the_advice(("{}", '{"began": 1.0}', '{"pid": 7, "start": "x", "began": "soon"}',
                                '{"pid": 7, "start": "x", "ended": NaN}', '{"state": "else"}'), ("drop",), first=5)

    def test_what_stop_advises_for_something_else_in_the_place_of_a_record_works(self):
        def link(file):
            file.unlink()
            file.symlink_to(file.with_name("gone"))

        def folder(file):
            file.unlink()
            file.mkdir()
            (file / "x").touch()

        def closed(file):
            folder(file)
            file.chmod(0)

        def link_to(target):
            def damage(file):
                file.unlink()
                file.symlink_to(target or file)  # without a target: to itself
            return damage
        (self.tmp / "elsewhere").mkdir()
        self.follow_the_advice((lambda file: file.chmod(0), link, link_to(self.tmp / "elsewhere"), link_to(self.near),
                                link_to(self.near / "gone"), link_to(None)))
        self.follow_the_advice((folder, closed), first=7, kept=True)

    def follow_the_advice(self, damages, verbs=("drop", "fetch"), first=1, kept=False):
        """`damages`: the text of a live run's record, or what damages its file. `kept`: a drop moves what stood there to the
        trash."""
        for n, damage in enumerate(damages, first):
            for verb in verbs:
                name = f"{verb}-{n}"
                with self.subTest(n=n, verb=verb):
                    (self.far / "modes").mkdir(exist_ok=True)  # a drop takes the empty folder away
                    self.search(name, f"(work / 'modes' / '{name}.json').write_text('{{}}')\n"
                                      "(work / 'modes' / 'half.json').write_text('{')\nprint('ready', flush=True)\n"
                                      "import time; time.sleep(60)", wait=False)
                    log, file = (self.root / "runs" / name / f"attempt-1.{end}" for end in ("log", "json"))
                    self.until(lambda: log.exists() and "ready" in log.read_text(encoding="utf-8"))
                    pid = self.record(name)["pid"]
                    self.addCleanup(lambda pid=pid: pc_remote.group_size(pid) and os.killpg(pid, signal.SIGKILL))
                    damage(file) if callable(damage) else file.write_text(damage, encoding="utf-8")
                    damaged = file.lstat().st_ino
                    code, lines = self.pcpy("stop", name)
                    self.assertEqual((code, len(lines)), (2, 1), lines)
                    self.assertIn("do not resume it", lines[0])
                    self.assertNotIn("take away", lines[0])  # nothing is wrong but the record, and nobody deletes that by hand
                    advised = {c.split()[0]: c.split() for c in re.findall(rf"`((?:drop|fetch) {name}[^`]*)`", lines[0])}
                    self.assertEqual(set(advised), {"drop", "fetch"})
                    code, lines = self.pcpy(*advised["drop"])  # too early: the run is live
                    self.assertEqual((code, len(lines)), (5, 1), lines)
                    self.assertIn(str(pid), lines[0])
                    self.assertEqual(file.lstat().st_ino, damaged)  # not written again
                    os.killpg(pid, signal.SIGKILL)
                    self.until(lambda: not pc_remote.group_size(pid))
                    if verb == "fetch":
                        code, lines = self.fetch(*advised["fetch"][1:])
                        self.assertEqual(code, 1, lines)  # as for every run that did not end with exit 0
                        self.assertIn("1 of 1 files verified; adopted 1, same 0, held 0, broken 1", lines[0])
                    code, lines = self.pcpy(*advised["drop"])
                    self.assertEqual(code, 0, lines)
                    self.assertFalse(self.is_open(name))
                    self.assertFalse((self.far / "modes" / "half.json").exists())
                    code, lines = self.pcpy("runs")
                    self.assertEqual(code, 0, lines)
                    self.assertIn("dropped" if verb == "drop" else "fetched, partial (died)", lines[-1])
                    self.assertEqual(len(list(self.root.glob(f"trash/*/runs/{name}/attempt-1.json/x"))), kept)

    def test_what_stop_advises_for_a_queued_run_works(self):
        """The leader of a run that waits ignores INT, with a record that can be read and with one that cannot."""
        self.search("ahead", "import time; time.sleep(60)", wait=False)
        for name, text in (("behind-1", None), ("behind-2", "{")):
            with self.subTest(name):
                self.search(name, "", "--after", "ahead", wait=False)
                file = self.root / "runs" / name / "attempt-1.json"
                self.until(lambda: file.exists() and "pid" in self.record(name))
                pid = self.record(name)["pid"]
                self.addCleanup(lambda pid=pid: pc_remote.group_size(pid) and os.killpg(pid, signal.SIGKILL))
                if text:
                    file.write_text(text, encoding="utf-8")
                line = pc.by_hand(self.root, name)
                advised = re.findall(r"`kill -(\w+) -- -(PGID|\d+)`", line)
                self.assertEqual(advised, [(s, "PGID" if text else str(pid)) for s in ("INT", "KILL")], line)
                os.killpg(pid, signal.SIGINT)
                time.sleep(1.5)  # it looks once a second
                self.assertTrue(pc_remote.group_size(pid))
                self.assertEqual(self.pcpy("drop", name, "--keep")[0], 5)
                os.killpg(pid, signal.SIGKILL)
                self.until(lambda: not pc_remote.group_size(pid))
                code, lines = self.pcpy("drop", name, "--keep")
                self.assertEqual(code, 0, lines)
        self.assertEqual(self.pcpy("stop", "ahead")[0], 0)
        self.assertEqual(self.pcpy("runs")[0], 0)

    def test_the_unit_of_a_process(self):
        (self.tmp / "7").mkdir()
        self.fake("systemctl", "assert sys.argv[1:-1] == ['--user', 'show', '--property=MainPID', '--value']\n"
                               "print({'run-r0a1.service': 7, 'run-r0b2.service': 6}[sys.argv[-1]])")
        slice_ = "0::/user.slice/user@1000.service/app.slice/"
        for text, unit in ((f"{slice_}run-r0a1.service\n", "run-r0a1.service"),
                           (f"{slice_}run-r0b2.service\n", None),  # of the program that started the run
                           ("0::/user.slice/user-1000.slice/session-3.scope\n", None), ("0::/\n", None)):  # never the session
            (self.tmp / "7" / "cgroup").write_text(text, encoding="utf-8")
            self.assertEqual(pc.unit_of(7, proc=self.tmp), unit)
        self.assertIsNone(pc.unit_of(8, proc=self.tmp))
        (self.tmp / "7" / "cgroup").write_text(f"{slice_}run-r0a1.service\n", encoding="utf-8")
        self.fake("systemctl", "sys.exit(1)")
        self.assertIsNone(pc.unit_of(7, proc=self.tmp))

    def marked(self, name="smoke-1"):
        return (self.root / "runs" / name / "unsorted").exists()

    def test_a_stop_that_was_cut_leaves_the_mark(self):
        self.harmful()
        real = self.transport.call

        def cut(far, verb, *a, **k):
            if verb == "stop":
                raise KeyboardInterrupt
            return real(far, verb, *a, **k)
        with mock.patch.object(self.transport, "call", cut), self.assertRaises(KeyboardInterrupt):
            self.pcpy("stop", "smoke-1")
        self.assertTrue(self.marked())

    def test_only_a_run_whose_results_were_not_tidied_gets_the_mark(self):
        self.harmful()
        self.link.unlink()
        os.killpg(self.record("smoke-1")["pid"], signal.SIGKILL)
        self.until(lambda: self.state("smoke-1") == "died")
        self.do("smoke-2", "")
        self.assertEqual(self.pcpy("look", "smoke-1")[0], 12)  # it tidies
        self.assertTrue((self.root / "runs" / "smoke-1" / "broken").exists())
        self.link.symlink_to(self.near / "studies")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)
        self.assertFalse(self.marked())
        file = self.root / "runs" / "smoke-1" / "attempt-1.json"
        file.write_text(json.dumps({k: v for k, v in self.record("smoke-1").items() if k != "state"}), encoding="utf-8")
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)  # it died, and this stop is the first to see it
        self.assertTrue(self.marked())

    def test_a_queued_run_that_never_began_gets_no_mark(self):
        self.harmful()
        self.link.unlink()
        self.do("smoke-2", "")
        self.assertEqual(self.start("smoke-2", "--after", "smoke-1")[0], 0)
        self.link.symlink_to(self.near / "studies")
        self.assertEqual(self.pcpy("stop", "smoke-2")[0], 0)
        self.assertFalse(self.marked("smoke-2"))
        self.assertEqual(self.pcpy("stop", "smoke-1")[0], 0)

    def test_start_says_that_the_run_has_only_a_session(self):
        for name, extra in (("smoke-1", self.fake), ("smoke-2", None)):
            if extra:
                extra("systemd-run", "sys.exit(1)")
                hidden = contextlib.nullcontext()
            else:
                hidden = mock.patch.object(pc.shutil, "which", return_value=None)
            self.do(name, "")
            with hidden:
                code, lines = self.start(name)
            self.assertEqual((code, len(lines)), (0, 2), lines)
            self.assertTrue(lines[0].startswith(f"{name}: attempt 1 "), lines)
            self.assertIn(f"{name} is no unit of systemd: it may end with the program that started it", lines[1])
            self.wait(name)
            self.assertEqual(self.pcpy("drop", name)[0], 0)

    def test_a_fetch_that_would_lose_a_win_is_refused(self):
        old, new = self.floor(3), self.floor(2)
        self.assertEqual(self.again("smoke-1", old, new), (old, [], "adopted 0, same 0, held 1"))
        self.assertEqual(self.inbox(), {f"afk-work/{self.FILE}"})


class DuraLadderTest(ResultBase):
    """The row `tools.modes dura` as the floor ladder (OPT-73): its floor files are replaced and claimed by Legend Trial's rules."""
    FILE, floor, saved, write, here = ("modes/acctx/dura-2026-12-20-t2-f3.json", staticmethod(LegendTest.floor), LegendTest.saved,
                                       LegendTest.write, LegendTest.here)

    def run_(self, name, old, new, meanwhile=None):
        """The counts of the fetch, after a run that began with `old` in the floor's file wrote `new` there."""
        self.saved(old)
        self.give_record("tools.modes.dura")
        self.do(name, self.write(new))
        code, lines = self.start(name, *SEARCH, command=[*DURA, "--carry"])
        self.assertEqual(code, 0, lines)
        self.wait(name)
        if meanwhile:
            (self.near / self.FILE).write_text(meanwhile, encoding="utf-8")
        return re.search(r"adopted \d.*?held \d", self.fetch(name)[1][0])[0]

    def test_dura_a_win_takes_the_place_of_a_blocker(self):
        self.assertEqual(self.run_("smoke-1", self.floor(1), self.floor(3)), "adopted 1, same 0, held 0")
        self.assertEqual(self.here(), self.floor(3))

    def test_dura_a_win_is_not_replaced_by_a_loss(self):
        self.assertEqual(self.run_("smoke-1", self.floor(3), self.floor(2)), "adopted 0, same 0, held 1")
        self.assertEqual(self.here(), self.floor(3))

    def test_dura_a_file_changed_here_since_the_start_stays(self):
        self.assertEqual(self.run_("smoke-1", self.floor(1), self.floor(3), self.floor(0)), "adopted 0, same 0, held 1")
        self.assertEqual(self.here(), self.floor(0))

    def test_dura_a_canary_on_a_saved_floor(self):
        self.saved(self.floor(0))
        self.refuse(4, *SEARCH, "--canary", "spool", command=[*DURA, "--carry"], word="--carry may play no battle there")

    def test_dura_a_floor_waits_for_the_fetch_of_the_run_before(self):
        self.give_record("tools.modes.dura")
        self.give_record("tools.modes.legend-trial")
        self.do("smoke-1", self.write(self.floor(3)))
        self.assertEqual(self.start("smoke-1", *SEARCH, command=DURA)[0], 0)
        self.wait("smoke-1")
        self.refuse(5, *SEARCH, name="smoke-2", command=[*DURA, "--carry"], word="smoke-1 plays the same floors and is not fetched")
        self.do("smoke-3", "")
        self.assertEqual(self.start("smoke-3", *SEARCH, command=LEGEND)[0], 0)   # the same tower and floor of the other mode
        self.wait("smoke-3")


class FloorTeamsTest(ResultBase):
    """The row `tools.floor_teams` and its canary `twice` (OPT-73)."""
    RESULT = ("(work / 'modes' / 'acctx').mkdir(parents=True, exist_ok=True)\n"
              "with open(root / 'passes.txt', 'a') as f:\n    f.write('x')\n"
              "again = (root / 'passes.txt').read_text() == 'xx'\n"
              "(work / 'modes' / 'acctx' / 'floor-teams-legend-trial-2026-12-20-t2-f3.json').write_text("
              "json.dumps({'inputs': {'captures': [again]}, 'wins': 3}))\n")

    def kind(self, *arguments, canary=None):
        return pc.module_kind("tools.floor_teams", list(arguments), canary)

    def refused(self, *arguments, word, canary=None):
        with self.assertRaises(pc.PcError) as e:
            self.kind(*arguments, canary=canary)
        self.assertEqual(e.exception.code, 4, arguments)
        self.assertIn(word, str(e.exception))
        self.assertTrue(str(e.exception).endswith("(R2)"))

    def test_floor_teams_arguments(self):
        good = TEAMS[1:]
        self.assertEqual(self.kind(*good), "search")
        self.assertEqual(self.kind("dura", *good[1:], "--seeds", "3", "--fresh=10", "--account-from", "auto"), "search")
        for first in ([], ["dream-realm"], ["x", "dura"], ["--plan"]):
            self.refused(*first, *good[1:], word="begins with legend-trial or dura")
        for name, value, other, word in (("--acct", "acctx", [], "needs one --acct"), ("--date", "2026-12-20", ["soon", "2026-02-30"], "--date"),
                                         ("--tower", "2", ["", "x", "1-2"], "needs one --tower T"),
                                         ("--floors", "3", ["", "0", "3-", "-3", "a", "1-2-3", "3,4"], "needs one --floors A or A-B")):
            i = good.index(name)
            rest = good[:i] + good[i + 2:]
            self.refused(*rest, word=word)
            self.refused(*good, name, value, word=word)
            for bad in other:
                self.refused(*rest, f"{name}={bad}", word=word)
        self.assertEqual(self.kind(*good[:-1], "3-14"), "search")
        self.assertEqual(self.kind(*good, "--out-dir", "../afk-work/modes/acctx/held"), "search")
        for bad in (["--out-dir"], ["--out-dir="], ["--out-dir", "a", "--out-dir=b"]):
            self.refused(*good, *bad, word="takes one --out-dir DIR")
        for short in ("--ver", "--floor", "--", "--stage", "--json"):
            self.refused(*good, short, word=f"write options in full, without {short}")
        self.refuse(4, *SEARCH, command=TEAMS[:-2], word="(R2)")

    def test_floor_teams_checks(self):
        for still in ("--plan", "--verify"):
            self.assertEqual(self.kind(*TEAMS[1:], still), "check")
            name = f"smoke{still[1:]}"
            self.assertEqual(self.start(name, command=[*TEAMS, still])[0], 0)   # no words and no record
            self.wait(name)
        self.refuse(4, command=TEAMS, word="(R1)")
        self.refuse(6, *SEARCH, command=TEAMS, word="no canary record of tools.floor_teams")

    def test_floor_teams_a_canary_is_one_floor(self):
        self.assertEqual(self.kind(*TEAMS[1:], canary="twice"), "search")
        self.refused(*TEAMS[1:-1], "3-4", canary="twice", word="a canary is one unit: one --floors N")
        for other in ("spool", "overlap=x"):
            self.refused(*TEAMS[1:], canary=other, word="--canary for tools.floor_teams: twice")

    def test_floor_teams_from_the_canary_to_the_result(self):
        self.do("smoke-1", self.RESULT)   # the field of the machine differs between the passes and is not compared
        code, lines = self.start("smoke-1", *SEARCH, "--canary", "twice", command=TEAMS)
        self.assertEqual(code, 0, lines)
        self.wait("smoke-1")
        ticket = json.loads((self.root / "runs" / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
        self.assertEqual((ticket["twice"], ticket["machine"], ticket["row"], ticket["pack"], "cross" in ticket),
                         (5, ["inputs/captures"], "tools.floor_teams", "hot", False))
        code, lines = self.fetch("smoke-1")
        self.assertEqual(code, 0, lines)
        self.assertIn(" fields equal in 1 files; adopted 1,", lines[0])
        self.assertTrue((self.work / "modes" / "acctx" / "floor-teams-legend-trial-2026-12-20-t2-f3.json").is_file())
        self.do("smoke-2", self.RESULT.replace("'acctx'", "'acctx' / 'held'"))
        batch = [*TEAMS[:-1], "3-9", "--out-dir", f"{self.work}/modes/acctx/held"]
        self.assertEqual(self.start("smoke-2", *SEARCH, command=batch)[0], 0)   # the record lets a batch in
        self.wait("smoke-2")
        self.assertIn("adopted 1", " ".join(self.fetch("smoke-2")[1]))
        self.assertTrue((self.work / "modes" / "acctx" / "held" / "floor-teams-legend-trial-2026-12-20-t2-f3.json").is_file())


    @staticmethod
    def floor(errors, pack="p", forms="f"):
        return json.dumps({"inputs": {"account": {"uid": 1}, "pack_hash": pack, "template_hash": "t", "ults": "auto", "seed_list": [1]},
                           "stages": {"77": {"records": {"forms": forms}, "formations": [{"host_errors": errors}, {"host_errors": 0}]}}})

    def test_which_floor_teams_file_stays(self):
        floor = self.floor
        for old, new, stays in ((floor(2), floor(0), False), (floor(2), floor(1), False), (floor(2), floor(2), True), (floor(0), floor(0), True),
                                (floor(0), floor(1), True), (floor(2), floor(0, pack="q"), True), (floor(2), floor(0, forms="g"), True),
                                (floor(2), "{}", True), (floor(2), "[", True), ("{", floor(0), True)):
            self.assertEqual(pc.keeps_its_battles(old.encode(), new.encode()), stays, (old, new))

    def replay(self, name, rel, old, new):
        """The file here and the counts, after a run that began with `old` in the file `rel` wrote `new` there."""
        for base in (self.near, self.far):
            (base / rel).parent.mkdir(parents=True, exist_ok=True)
            (base / rel).write_text(old, encoding="utf-8")
            os.utime(base / rel, (1_700_000_000, 1_700_000_000))
        self.give_record("tools.floor_teams")
        self.do(name, f"(work / {rel!r}).write_text({new!r})\n")
        code, lines = self.start(name, *SEARCH, command=TEAMS)
        self.assertEqual(code, 0, lines)
        self.wait(name)
        counts = re.search(r"adopted \d.*?held \d", self.fetch(name)[1][0])[0]
        return (self.near / rel).read_text(encoding="utf-8"), counts

    def test_floor_teams_a_floor_with_host_errors_is_replaced(self):
        name = "floor-teams-legend-trial-2026-12-20-t2-f3.json"
        for i, rel in enumerate((f"modes/acctx/{name}", f"modes/acctx/held/{name}")):
            self.assertEqual(self.replay(f"smoke-{i}", rel, self.floor(2), self.floor(0)), (self.floor(0), "adopted 1, same 0, held 0"))
        self.assertEqual(self.replay("smoke-9", f"modes/acctx/{name}", self.floor(0), self.floor(1)), (self.floor(0), "adopted 0, same 0, held 1"))

    def test_floor_teams_the_canary_shows_the_code_it_began_with(self):
        self.do("smoke-1", self.RESULT)
        self.assertEqual(self.start("smoke-1", *SEARCH, "--canary", "twice", command=TEAMS)[0], 0)
        self.wait("smoke-1")
        self.commit(self.mac, {"tools/winprob.py": "other = 1\n"})   # none of the three digests covers it
        self.assertEqual(self.fetch("smoke-1")[0], 0)
        self.refuse(6, *SEARCH, name="smoke-2", command=TEAMS, word="no canary record of tools.floor_teams")

    def test_floor_teams_a_floor_waits_for_the_fetch(self):
        self.give_record("tools.floor_teams")
        self.do("smoke-1", self.RESULT)
        self.assertEqual(self.start("smoke-1", *SEARCH, command=TEAMS)[0], 0)
        self.wait("smoke-1")
        self.refuse(5, *SEARCH, name="smoke-2", command=[*TEAMS[:-1], "1-9"], word="smoke-1 plays the same floors and is not fetched")
        self.do("smoke-2", "")
        self.assertEqual(self.start("smoke-2", *SEARCH, command=[*TEAMS[:-1], "4-9"])[0], 0)
        self.wait("smoke-2")
        ticket = json.loads((self.root / "runs" / "smoke-2" / "ticket.json").read_text(encoding="utf-8"))
        self.assertEqual(ticket["floors"], {"file": "modes/acctx/floor-teams-legend-trial-2026-12-20-t2-f", "from": 4, "to": 9})


class DreamTest(ResultBase):
    """The row `tools.modes dream-realm`, the climb and the charm study, and the check that makes its record,
    `tools.score_pool check` (ENV-12)."""
    # Writes `{}` where --out says, as the run tree sees it.
    PLAY = ("out = Path(sys.argv[sys.argv.index('--out') + 1])\nout.parent.mkdir(parents=True, exist_ok=True)\n"
            "out.write_text('{}')\n")

    def setUp(self):
        super().setUp()
        (self.near / "modes").mkdir(exist_ok=True)
        for base in (self.near, self.far):
            (base / "modes" / "team.json").write_text("[]", encoding="utf-8")
            os.utime(base / "modes" / "team.json", (1_700_000_000, 1_700_000_000))
        self.team = str(self.near / "modes" / "team.json")

    def command(self, search, out=None, *more):
        out = out or ("studies/acctx/a.json" if search == "charms" else "modes/acctx/a.json")
        teams = ["--teams", self.team] if search == "climb" else []
        return ["tools.modes", "dream-realm", "x", "--acct", "acctx", *DATE, "--search", search, *teams, "--out",
                str(self.near / out), *more]

    def kind(self, *arguments, module="tools.modes", canary=None):
        return pc.module_kind(module, list(arguments), canary)

    def refused(self, *arguments, word, module="tools.modes", canary=None):
        with self.assertRaises(pc.PcError) as e:
            self.kind(*arguments, module=module, canary=canary)
        self.assertEqual(e.exception.code, 4, arguments)
        self.assertIn(word, str(e.exception))
        self.assertTrue(str(e.exception).endswith("(R2)"))

    def records(self):
        return sorted(p.name.rpartition("-")[0] for p in (self.work / "pc-runs" / "records").iterdir())

    def output(self, *options, differs=()):
        """What the real tools.score_pool check prints, its climbs played by nobody."""
        def run(argv, **k):
            name, out = Path(argv[-1]).stem, Path(argv[-1])
            out.write_text("w" if name in differs else "same", encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, f"a line\nresult: {out}\n", "")
        lines, work = [], self.tmp / "other-work"
        (work / "captures" / "streams" / "one").mkdir(parents=True, exist_ok=True)
        real = score_pool.check
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(score_pool, "check", lambda args: real(args, run, lines.append)):
            code = score_pool.main([*CLIMBS[1:], "--out", str(work / "out"), *options])
        return code, "".join(f"{line}\n" for line in lines)

    def check(self, name="climbs-1", options=(), code=None, text=None, differs=()):
        """Run the check on the PC with that output, and the lines of its fetch."""
        found, printed = self.output(*options, differs=differs)
        code = found if code is None else code
        self.do(name, f"print({printed if text is None else text!r}, end='')\nsys.exit({code})\n")
        got, lines = self.start(name, command=[*CLIMBS, *options])
        self.assertEqual(got, 0, lines)
        self.wait(name, 11 if code else 0)
        return self.fetch(name)

    # the arguments

    def test_dream_realm_plays_climb_and_charms_only(self):
        good = ["dream-realm", "x", "--acct", "acctx", *DATE, "--out", "y"]
        for search in ([], ["--search", "enumerate"], ["--search=enumerate"], ["--search"], ["--search", "climb", "--search", "climb"]):
            self.refused(*good, *search, word="`enumerate`, its default, has no row (R2)")
        self.refused(*good, "--search", "charms", canary="spool", word="--canary for tools.modes: none")
        for short in ("--sear", "--", "--place"):
            self.refused(*good, short, word=f"write options in full, without {short}")

    def test_dream_realm_climb_needs_a_team_file(self):
        good = ["dream-realm", "x", "--acct", "acctx", *DATE, "--out", "y", "--search"]
        for teams in ([], ["--teams", "share:2"], ["--teams", "examples"], ["--teams=share:1"], ["--teams"], ["--teams="],
                      ["--teams", "a", "--teams", "b"]):
            self.refused(*good, "climb", *teams, word="history store, which the PC does not have")
        self.assertEqual(self.kind(*good, "climb", "--teams", "a"), "search")
        self.refused(*good, "charms", "--teams", "share:2", word="history store")
        self.assertEqual(self.kind(*good, "charms"), "search")
        self.assertEqual(self.kind(*good, "charms", "--teams", "a", "--seeds", "8", "--fresh=3"), "search")

    def test_dream_realm_needs_one_day_and_one_out(self):
        good = ["dream-realm", "x", "--search", "charms", "--acct", "acctx"]
        self.refused(*good, "--out", "y", word="tools.modes dream-realm needs --date")
        self.refused(*good, *DATE, *DATE, "--out", "y", word="takes one --date")
        self.refused(*good, "--date", "today", "--out", "y", word="is no day")
        for out in ([], ["--out", "a", "--out", "b"]):
            self.refused(*good, *DATE, *out, word="needs one --out FILE, a new name in the work folders")

    def test_dream_realm_show_and_back_test_are_checks(self):
        self.assertEqual(self.kind("dream-realm", "x", "--acct", "acctx", *DATE, "--show"), "check")
        self.assertEqual(self.kind("dream-realm", "x", "--back-test"), "check")
        self.refused("dream-realm", "x", "--acct", "acctx", "--show", word="needs --date")
        self.do("smoke-1", "")
        for p in (self.work / "pc-runs" / "records").iterdir():  # no record is asked for, and no words
            p.unlink()
        self.assertEqual(self.start("smoke-1", command=["tools.modes", "dream-realm", "x", "--back-test"])[0], 0)
        self.wait("smoke-1")

    def test_dream_realm_needs_an_account(self):
        good = ["dream-realm", "x", *DATE, "--out", "y", "--search", "charms"]
        for who in ([], ["--uid", "5"], ["--acct", "a", "--acct", "b"]):
            self.refused(*good, *who, word="tools.modes dream-realm needs one --acct")
        self.refused("dream-realm", "x", *DATE, "--show", word="tools.modes dream-realm needs one --acct")
        self.assertEqual(self.kind(*good, "--acct=a"), "search")

    def test_dream_realm_where_the_result_goes(self):
        self.refuse(4, *SEARCH, command=self.command("climb", "other/a.json"), word="below modes/ or studies/")
        self.refuse(4, *SEARCH, command=self.command("climb", "modes/a.txt"), word="below modes/ or studies/")
        self.refuse(4, *SEARCH, command=[*self.command("charms")[:-1], "a.json"], word="below modes/ or studies/")
        self.refuse(4, *SEARCH, command=self.command("charms", "modes/acctx/a.json"), word="would count as a real result")
        (self.near / "studies").mkdir()
        (self.near / "studies" / "old.json").write_text("{}", encoding="utf-8")
        self.refuse(4, *SEARCH, command=self.command("charms", "studies/old.json"), word="is there already")

    def test_dream_realm_files_outside_the_inputs(self):
        (self.near / "elsewhere.json").write_text("[]", encoding="utf-8")
        outside = str(self.near / "elsewhere.json")
        for command in ([*self.command("charms"), "--teams", outside], self.command("climb", None, "--examples-file", outside)):
            self.refuse(6, *SEARCH, "--unchecked", command=command, word="(R10; --needs PATTERN)")

    def test_dream_realm_record_is_of_the_search_code(self):
        self.check()
        for rel in ("tools/charms.py", "tools/team_split.py"):
            self.commit(self.mac, {rel: "other = 1\n"})
            for search in ("climb", "charms"):
                self.refuse(6, *SEARCH, command=self.command(search),
                            word="no record of tools.modes dream-realm for this state of the code")

    def test_each_file_of_the_search_code_changes_the_key_of_the_record(self):
        shared = ["tools/modes.py", "tools/score_pool.py", "tools/team_split.py"]
        order = ["gamelab/learn/order.py", "gamelab/learn/ridge.py"]   # of `--order model`, which dream-hunt does not take
        digests = {"code": "a", "engine": "b", "pack": "c"}
        for row, files in (("tools.modes dream-hunt", shared),
                           ("tools.modes dream-realm", [*shared, *order, "tools/charms.py"]),
                           ("tools.primal climb", [*shared, *order, "tools/primal.py", "tools/primal_starts.py"]),
                           ("tools.floor_teams", ["tools/floor_teams.py", "tools/lineup_seeds.py", "tools/modes.py", "tools/winprob.py"])):
            self.assertEqual(sorted(pc.MODULES[row]["code"]), sorted(files))
            for rel in files:
                before = pc.state_key(pc.row_digests(row, digests, self.mac))
                with open(self.mac / rel, "a", encoding="utf-8") as f:
                    f.write("other = 1\n")
                self.assertNotEqual(pc.state_key(pc.row_digests(row, digests, self.mac)), before, f"{row}: {rel}")

    # Dream Hunt

    HUNT = ["dream-hunt", "x", "--acct", "acctx", *DATE]

    def test_dream_hunt_arguments(self):
        good = [*self.HUNT, "--out", "y"]
        for fine in ([], ["--teams", "a"], ["--teams=a", "--budget", "9", "--validate", "10", "--workers", "4", "--attempts=5"],
                     ["--converge", "--teams", "a", "--starts", "b", "c", "--library", "d", "--patience", "2", "--field-budget=9",
                      "--bench-heroes", "1,2"]):
            self.assertEqual(self.kind(*good, *fine), "search")
        for starts in (["--starts", "share:1"], ["--starts=share:1"], ["--starts", "b", "share:2"]):
            self.refused(*good, "--converge", *starts, word="--starts takes FILEs")
        for teams in (["--teams", "share:1"], ["--teams=share:1"], ["--teams"], ["--teams="], ["--teams", ""],
                      ["--teams", "a", "--teams", "b"]):
            self.refused(*good, *teams, word="--teams takes one FILE")
        for short in ("--team", "--", "--budg", "--search", "--extra"):
            self.refused(*good, short, word=f"write options in full, without {short}")
        self.refused("dream-hunt", "x", *DATE, "--out", "y", word="tools.modes dream-hunt needs one --acct")
        self.refused("dream-hunt", "x", *DATE, "--out", "y", "--uid", "5", word="tools.modes dream-hunt needs one --acct")
        self.refused("dream-hunt", "x", "--acct", "a", "--out", "y", word="tools.modes dream-hunt needs --date")
        self.refused(*good, *DATE, word="takes one --date")
        self.refused(*good[:-3], "today", "--out", "y", word="is no day")
        for out in ([], ["--out", "a", "--out", "b"]):
            self.refused(*self.HUNT, *out, word="tools.modes dream-hunt needs one --out FILE")
        for canary in ("spool", "twice"):
            self.refused(*good, canary=canary, word="--canary for tools.modes: none")

    def test_dream_hunt_checks(self):
        self.assertEqual(self.kind(*self.HUNT, "--show"), "check")
        self.assertEqual(self.kind("dream-hunt", "x", "--back-test"), "check")

    def test_dream_hunt_where_the_result_goes(self):
        def command(rel):
            return ["tools.modes", *self.HUNT, "--teams", self.team, "--out", str(self.near / rel)]
        for rel in ("studies/acctx/a.json", "other/a.json", "modes/a.txt", "modes/a.teams.jsonl"):
            self.refuse(4, *SEARCH, command=command(rel), word="--out is a .json file below modes/ of a work folder (R3)")
        self.refuse(4, *SEARCH, command=command("modes/team.json"), word="is there already")

    def test_dream_hunt_from_the_record_to_the_result(self):
        command = ["tools.modes", *self.HUNT, "--teams", self.team, "--out", str(self.near / "modes" / "acctx" / "h.json")]
        self.refuse(6, *SEARCH, command=command, word="no record of tools.modes dream-hunt for this state of the code")
        code, lines = self.check(options=("--climb", "dream-hunt"))
        self.assertEqual((code, lines[1:]), (0, [
            "no record of tools.primal climb: 1 of 1 climbs equal; not in it: primal",
            "record of tools.modes dream-hunt: 1 of 1 climbs equal",
            "no record of tools.modes dream-realm: 1 of 1 climbs equal; not in it: dream-realm, charms"]))
        self.assertIn("tools.modes.dream-hunt", self.records())
        self.assertNotIn("tools.modes.dream-realm", self.records())
        self.do("smoke-1", self.PLAY)
        self.assertEqual(self.start("smoke-1", *SEARCH, command=command)[0], 0)
        self.wait("smoke-1")
        self.assertEqual(self.pcpy("spool", "smoke-1")[1][-1], "cross-check: none, the run logs no battles")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (0, "fetch smoke-1: 1 of 1 files verified; adopted 1, same 0, held 0, broken 0"))
        self.assertTrue((self.near / "modes" / "acctx" / "h.json").is_file())

    def test_dream_hunt_record_is_of_the_search_code(self):
        command = ["tools.modes", *self.HUNT, "--teams", self.team, "--out", str(self.near / "modes" / "acctx" / "h.json")]
        self.check(options=("--climb", "dream-hunt"))
        self.commit(self.mac, {"tools/team_split.py": "other = 1\n"})
        self.refuse(6, *SEARCH, command=command, word="no record of tools.modes dream-hunt for this state of the code")

    def test_dream_hunt_brings_the_team_library_home(self):
        self.check(options=("--climb", "dream-hunt"))
        self.do("smoke-1", self.PLAY + "for name in ('h.teams.jsonl', 'h.log.jsonl'):\n"
                                       "    (out.parent / name).write_text('{}\\n{}\\n')\n")
        command = ["tools.modes", *self.HUNT, "--teams", self.team, "--out", str(self.near / "modes" / "acctx" / "h.json")]
        self.assertEqual(self.start("smoke-1", *SEARCH, command=command)[0], 0)
        self.wait("smoke-1")
        code, lines = self.fetch("smoke-1")
        self.assertIn("3 of 3 files verified; adopted 2, same 0, held 1, broken 0", lines[0])
        self.assertEqual(sorted(p.name for p in (self.near / "modes" / "acctx").iterdir()), ["h.json", "h.teams.jsonl"])

    def test_dream_hunt_has_no_record_of_a_climb_that_differs(self):
        self.check(options=("--climb", "dream-hunt"), differs=("dream-hunt-w1",))
        self.assertNotIn("tools.modes.dream-hunt", self.records())

    # Primal Lord

    PRIMAL = ["climb", "x", "--acct", "acctx", *DATE]

    def test_primal_climb_arguments(self):
        good, here = [*self.PRIMAL, "--out", "y"], {"module": "tools.primal"}
        for fine in ([], ["--start", "own"], ["--start=a", "--budget", "9", "--validate", "10", "--workers", "4", "--no-pet-pass"],
                     ["--bench-heroes", "1,2", "--artifacts", "3", "4", "--moves", "bench", "--boss", "5"]):
            self.assertEqual(self.kind(*good, *fine, **here), "search")
        for start in (["--start", "share:1"], ["--start=share:1"], ["--start"], ["--start="], ["--start", "a", "--start", "b"]):
            self.refused(*good, *start, word="--start takes `own` or one FILE", **here)
        for short in ("--star", "--", "--budg", "--show", "--teams"):
            self.refused(*good, short, word=f"write options in full, without {short}", **here)
        for who in ([], ["--uid", "5"], ["--acct", "a", "--acct", "b"]):
            self.refused("climb", "x", *DATE, "--out", "y", *who, word="tools.primal climb needs one --acct", **here)
        self.refused("climb", "x", "--acct", "a", "--out", "y", word="tools.primal climb needs --date", **here)
        self.refused(*good, *DATE, word="takes one --date", **here)
        for out in ([], ["--out", "a", "--out", "b"]):
            self.refused(*self.PRIMAL, *out, word="tools.primal climb needs one --out FILE", **here)
        for other in ("show", "back-test", "hit"):
            self.refused(other, "x", word="only `climb` has", **here)
        for canary in ("spool", "twice"):
            self.refused(*good, canary=canary, word="--canary for tools.primal: none", **here)

    def test_primal_climb_where_the_result_goes(self):
        def command(rel):
            return ["tools.primal", *self.PRIMAL, "--start", self.team, "--out", str(self.near / rel)]
        for rel in ("studies/acctx/a.json", "other/a.json", "modes/a.txt"):
            self.refuse(4, *SEARCH, command=command(rel), word="--out is a .json file below modes/ of a work folder (R3)")
        self.refuse(4, *SEARCH, command=command("modes/team.json"), word="is there already")

    def test_primal_climb_record_is_of_the_search_code(self):
        command = ["tools.primal", *self.PRIMAL, "--start", self.team, "--out", str(self.near / "modes" / "acctx" / "p.json")]
        self.check(options=("--climb", "primal"))
        self.assertIn("tools.primal.climb", self.records())
        self.commit(self.mac, {"gamelab/learn/ridge.py": "other = 1\n"})
        self.refuse(6, *SEARCH, command=command, word="no record of tools.primal climb for this state of the code")

    def test_primal_climb_from_the_record_to_the_result(self):
        command = ["tools.primal", *self.PRIMAL, "--start", self.team, "--out", str(self.near / "modes" / "acctx" / "p.json")]
        self.refuse(6, *SEARCH, command=command, word="no record of tools.primal climb for this state of the code")
        self.check(options=("--climb", "primal"), differs=("primal-w1",))
        self.assertNotIn("tools.primal.climb", self.records())
        code, lines = self.check("climbs-2", options=("--climb", "primal"))
        self.assertEqual((code, lines[1]), (0, "record of tools.primal climb: 1 of 1 climbs equal"))
        self.assertIn("tools.primal.climb", self.records())
        self.assertNotIn("tools.modes.dream-hunt", self.records())
        self.do("smoke-1", self.PLAY)
        self.assertEqual(self.start("smoke-1", *SEARCH, command=command)[0], 0)
        self.wait("smoke-1")
        code, lines = self.fetch("smoke-1")
        self.assertEqual((code, lines[0]), (0, "fetch smoke-1: 1 of 1 files verified; adopted 1, same 0, held 0, broken 0"))
        self.assertTrue((self.near / "modes" / "acctx" / "p.json").is_file())

    def test_score_pool_arguments(self):
        good = CLIMBS[1:]
        self.assertEqual(self.kind(*good, "--climb", "charms", "--workers", "4", "--budget=9", module=CLIMBS[0]), "check")
        self.refused(module=CLIMBS[0], word="only `check` may run")
        self.refused("other", *good[1:], module=CLIMBS[0], word="only `check` may run")
        self.refused("check", *DATE, module=CLIMBS[0], word="needs one --acct")
        self.refused("check", "--acct", "acctx", module=CLIMBS[0], word="tools.score_pool check needs --date")
        self.refused(*good, "--clim", "x", module=CLIMBS[0], word="write options in full")
        self.refused(*good, canary="spool", module=CLIMBS[0], word="--canary for tools.score_pool: none")

    # the record

    def test_dream_realm_climb_and_study_from_the_record_to_the_result(self):
        self.refuse(6, *SEARCH, command=self.command("climb"),
                    word="no record of tools.modes dream-realm for this state of the code")
        line = self.refuse(6, *SEARCH, command=self.command("charms"), word="`tools.score_pool check --acct NAME --date D`")
        self.assertTrue(line.endswith("or --unchecked (R13)"))
        code, lines = self.check()
        self.assertEqual((code, lines), (0, ["fetch climbs-1: log only; new files: 0, not fetched",
                                             "record of tools.primal climb: 4 of 4 climbs equal",
                                             "record of tools.modes dream-hunt: 4 of 4 climbs equal",
                                             "record of tools.modes dream-realm: 4 of 4 climbs equal"]))
        self.assertIn("tools.modes.dream-realm", self.records())
        self.assertFalse(self.is_open("climbs-1"))
        for name, search, rel in (("smoke-1", "climb", "modes/acctx/a.json"), ("smoke-2", "charms", "studies/acctx/a.json")):
            self.do(name, self.PLAY)
            code, lines = self.start(name, *SEARCH, command=self.command(search))
            self.assertEqual(code, 0, lines)
            self.wait(name)
            ticket = json.loads((self.root / "runs" / name / "ticket.json").read_text(encoding="utf-8"))
            self.assertEqual((ticket["row"], ticket["pack"], "cross" in ticket), ("tools.modes dream-realm", "hot", False))
            code, lines = self.pcpy("spool", name)
            self.assertEqual((code, lines[-1]), (0, "cross-check: none, the run logs no battles"))
            code, lines = self.fetch(name)
            self.assertEqual((code, lines[0]), (0, f"fetch {name}: 1 of 1 files verified; adopted 1, same 0, held 0, broken 0"))
            self.assertTrue((self.near / rel).is_file())

    def test_score_pool_below_the_total(self):
        code, lines = self.check(differs=("primal-w1",))
        self.assertEqual((code, lines[-1]), (1, "no record of tools.modes dream-realm: 3 of 4 climbs equal"))
        self.assertNotIn("tools.modes.dream-realm", self.records())

    def test_score_pool_with_another_exit_code(self):
        self.check(code=3)
        self.assertNotIn("tools.modes.dream-realm", self.records())

    def test_score_pool_with_a_budget_below_the_default(self):
        self.assertEqual(score_pool.CHECK_BUDGET, 30)
        for n, budget in enumerate((["--budget", "29"], ["--budget=0"]), 1):
            code, lines = self.check(f"climbs-{n}", budget)
            self.assertEqual((code, lines[-1]), (0, "no record of tools.modes dream-realm: 4 of 4 climbs equal, but with a "
                                                    "budget below 30, the default"))
            self.assertNotIn("tools.modes.dream-realm", self.records())
        self.assertEqual(self.check("climbs-3", ("--budget", "30"))[1][-1], "record of tools.modes dream-realm: 4 of 4 climbs equal")
        self.assertIn("tools.modes.dream-realm", self.records())

    def test_score_pool_that_leaves_a_climb_out(self):
        code, lines = self.check(options=("--climb", "dream-realm", "--climb", "primal"))
        self.assertEqual((code, lines[-1]), (0, "no record of tools.modes dream-realm: 2 of 2 climbs equal; not in it: charms"))
        self.assertNotIn("tools.modes.dream-realm", self.records())
        code, lines = self.check("climbs-2", ("--climb", "dream-realm", "--climb", "charms"))
        self.assertEqual((code, lines[-1]), (0, "record of tools.modes dream-realm: 2 of 2 climbs equal"))
        self.assertIn("tools.modes.dream-realm", self.records())

    def test_score_pool_with_an_output_that_is_cut(self):
        full = self.output()[1]
        self.assertEqual(pc.equal_climbs(full), ({"dream-realm", "dream-hunt", "primal", "charms"}, "4 of 4 climbs equal"))
        self.assertEqual(pc.equal_climbs(full.partition("\n")[2])[0], set())  # a climb is missing from the lines
        code, lines = self.check(text=full.rpartition("climbs equal")[0])
        self.assertEqual((code, lines[-1]), (0, "no record of tools.modes dream-realm: no total line: the output is cut"))
        self.assertNotIn("tools.modes.dream-realm", self.records())

    def test_score_pool_in_a_tree_with_other_code(self):
        self.do("climbs-1", f"print({self.output()[1]!r}, end='')")
        self.assertEqual(self.start("climbs-1", command=CLIMBS)[0], 0)
        self.wait("climbs-1")
        with mock.patch.object(pc, "mac_digests", return_value={**self.digests(), "engine": "other"}):
            code, lines = self.fetch("climbs-1")
        self.assertEqual((code, lines[-1]), (1, "no record: the tree here has other engine than the run (R14); fetch again "
                                                "with --tree"))
        self.assertNotIn("tools.modes.dream-realm", self.records())
        self.assertTrue(self.is_open("climbs-1"))
        self.assertEqual(self.fetch("climbs-1")[0], 0)
        self.assertIn("tools.modes.dream-realm", self.records())

    def test_dream_realm_unchecked(self):
        self.do("smoke-1", self.PLAY)
        code, lines = self.start("smoke-1", *SEARCH, "--unchecked", command=self.command("charms"))
        self.assertEqual(code, 0, lines)
        self.wait("smoke-1")


class VerdictTest(ResultBase):
    """The row `tools.verdict check`: the captured starts played on the PC, and a log that holds the rows (SIM-21)."""
    GOOD = ["tools.verdict", "check", "--play"]

    def play(self, script):
        """The good command with a made-up module, waited for; its ticket on the PC."""
        self.commit(self.mac, {"tools/verdict.py": SHOW + "import os\nprint(os.environ.get('GAMELAB_WORK_DIR'))\n" + script})
        self.assertEqual(self.start("smoke-1", command=self.GOOD)[0], 0)  # no words and no canary
        return self.root / "runs" / "smoke-1" / "ticket.json"

    def log(self):
        return (self.work / "pc-runs" / "smoke-1" / "log.txt").read_text(encoding="utf-8").splitlines()

    def test_verdict_check_takes_play_alone(self):
        for more in (["--play"], ["--run", "smoke-2"], ["--rows", "x"], ["--root", "x"], ["--main", "x"], ["--wrong"],
                     ["--out", "x"], ["--out=x"], ["x"], ["--"]):
            self.refuse(4, command=[*self.GOOD, *more], word="tools.verdict takes exactly `check --play` here (R2)")
        self.refuse(4, command=["tools.verdict", "check", "x", "--play"], word="takes exactly `check --play` here (R2)")
        for canary in ("spool", "twice", "overlap=x"):
            self.refuse(4, "--canary", canary, command=self.GOOD, word="--canary for tools.verdict: none")

    def test_verdict_check_without_play(self):
        for more in ([], ["--pla"], ["--play=1"], ["--run", "smoke-2"], ["--rows", "x"], ["--wrong"]):
            self.refuse(4, command=["tools.verdict", "check", *more], word="plays nothing: run it on this machine (R2)")

    def test_verdict_other_subcommands_have_no_row(self):
        for arguments, word in ((["list"], "tools.verdict list plays nothing: run it on this machine (R2)"),
                                (["levels"], "tools.verdict levels plays nothing: run it on this machine (R2)"),
                                (["play", "--pack", "x"], "tools.verdict play is the child of `tools.verdict check --play`"),
                                (["--play", "check"], "tools.verdict --play has no row in the table"),
                                (["other"], "tools.verdict other has no row in the table"),
                                ([], "tools.verdict has no row in the table")):
            self.refuse(4, command=["tools.verdict", *arguments], word=word)

    def test_verdict_from_the_start_to_the_log(self):
        file = self.play("print('verdict-row {}')\n")
        self.wait("smoke-1")
        ticket = json.loads(file.read_text(encoding="utf-8"))
        self.assertEqual([ticket[k] for k in ("kind", "row", "module", "arguments", "pack", "canary", "decided")],
                         ["check", "tools.verdict check", "tools.verdict", ["check", "--play"], None, None, None])
        self.assertEqual(self.fetch("smoke-1"), (0, ["fetch smoke-1: log only; new files: 0, not fetched"]))
        self.assertEqual(self.log(), ['["check", "--play"]', "None", "verdict-row {}"])  # it sets each pack itself
        self.assertFalse(self.is_open())

    def test_verdict_with_a_wrong_start_is_fetched(self):
        self.play("print('verdict-row {}')\nsys.exit(25)\n")
        self.wait("smoke-1", 11)
        self.assertEqual(self.fetch("smoke-1"),
                         (1, ["fetch smoke-1: ended with exit 25; log only; new files: 0, not fetched"]))
        self.assertEqual(self.log()[-1], "verdict-row {}")


class GateTest(RunBase):
    """`gate`: a tree with a made-up scripts/pr_gate.py and three tests, collected by the real pytest."""

    def setUp(self):
        super().setUp()
        self.base = self.head()
        self.git(self.mac, "update-ref", "refs/remotes/origin/main", self.base)
        self.commit(self.mac, {"scripts/pr_gate.py": FAKE_GATE, "tests/test_a.py":
                               "class TestA:\n" + "".join(f"    def test_{n}(self): pass\n" for n in "abc")})
        self.give_record("parity")
        self.give_record("tools.raid")
        patch = mock.patch.object(pc, "GATE_EVERY", 0.1)
        patch.start()
        self.addCleanup(patch.stop)

    def gate(self, script=THREE + "lines()", *options, n=1):
        self.do(f"gate-{n}", script)
        return self.pcpy("gate", "--tree", str(self.mac), *options)

    def live(self, name="first"):
        """A search that goes on until the file `go` is there, and then writes one more result."""
        self.do(name, LATER + "import time\n(work / 'modes').mkdir(exist_ok=True)\n"
                              "(work / 'modes' / 'early.json').write_text('{}')\n"
                              "while not (work / 'go').exists(): time.sleep(0.05)\n"
                              "(work / 'modes' / 'late.json').write_text('{}')\nlater(work / 'modes' / 'late.json')")
        self.assertEqual(self.start(name, *SEARCH, command=["tools.raid", "search", *DATE])[0], 0)
        self.until((self.root / "afk-work" / "modes" / "early.json").exists)

    def ticket(self, name, root=None):
        return json.loads(((root or self.root) / ("runs" if root is None else "pc-runs") / name / "ticket.json")
                          .read_text(encoding="utf-8"))

    def origin(self):
        return self.git(self.clone, "rev-parse", "refs/remotes/origin/main")

    def test_all_pass(self):
        code, lines = self.gate(THREE + "lines()\n(work / 'said.txt').write_text(repr((sys.argv, options[0], options[2:])))")
        self.assertRegex(lines[0], "^gate-1: attempt 1 ")
        self.assertEqual((code, lines[1:]), (0, [
            "compileall: PASS", "data check: PASS", "pytest: PASS 3 passed in 1.00s", "coverage: SKIPPED, no captures",
            f"nothing left for the Mac but {LEFT}", "new files: 1, not fetched: afk-work/said.txt 1",
            "gate: 3 of 4 lines PASS on the PC; tests 3 passed, 0 skipped of 3 collected"]))
        self.assertEqual((self.root / "afk-work" / "said.txt").read_text(encoding="utf-8"),
                         repr((["scripts/pr_gate.py", "--sim", "--base", "--on-pc"], "-rs", ["-p", "no:cacheprovider"])))
        mine = self.work / "pc-runs" / "gate-1"
        self.assertTrue((mine / "junit.xml").exists())
        self.assertFalse((mine / "skipped.txt").exists())
        self.assertEqual(self.origin(), self.base)
        self.assertEqual({k: self.ticket("gate-1")[k] for k in ("kind", "base", "collected", "beside", "commit")},
                         {"kind": "gate", "base": self.base, "collected": 3, "beside": [], "commit": self.head()})
        self.assertRegex(self.pcpy("runs")[1][0], "^gate-1: gate; fetched")
        self.assertEqual(self.pcpy("fetch", "gate-1"), (0, lines[1:]))

    def test_a_personal_check_that_is_left_for_the_mac_is_no_pass(self):
        code, lines = self.gate(THREE + "lines()\nprint('personal check: SKIPPED, left for the Mac')")
        self.assertEqual((code, lines[-1]),
                         (0, "gate: 3 of 5 lines PASS on the PC; tests 3 passed, 0 skipped of 3 collected"))
        self.assertIn("personal check: SKIPPED, left for the Mac", lines)

    def test_a_tree_whose_gate_lacks_the_option(self):
        self.commit(self.mac, {"scripts/pr_gate.py": "print('an older gate')\n"})
        with mock.patch.object(self.transport, "call", side_effect=AssertionError("the PC was asked")):
            code, lines = self.gate()
        self.assertEqual((code, len(lines)), (6, 1))
        self.assertIn("has no --on-pc", lines[0])

    def records(self):
        """The records of gates, by file name."""
        return {p.name: json.loads(p.read_text(encoding="utf-8"))
                for p in (self.work / "pc-runs" / "records").glob("gate-*.json")}

    def tree_id(self, ref="HEAD"):
        return self.git(self.mac, "rev-parse", ref + "^{tree}")

    def key(self, scope="gate"):
        """The key as scripts/gate.py asks for it, before any gate."""
        return pc.gate_key(self.tree_id(), self.tree_id("origin/main"), pc.mac_manifest(pc.SCOPES[scope])[0],
                           pc.GATE_ARGUMENTS, pc.SCOPES[scope])

    def ticket_key(self, *options):
        """The key that `gate` puts in its ticket; the gate itself does not begin."""
        with mock.patch.object(pc, "prepare", side_effect=pc.PcError("not begun")) as prepare:
            code, lines = self.pcpy("gate", "--tree", str(self.mac), *options)
        self.assertEqual((code, lines), (3, ["gate: not begun"]))
        return prepare.call_args.args[1]["key"]

    def cut(self, script, n=1):
        """gate-<n> is begun and the wait for it is cut."""
        self.do(f"gate-{n}", script)
        with mock.patch.object(pc, "until_over", side_effect=pc.PcError("the PC gave no answer (exit 255)")):
            self.assertEqual(self.pcpy("gate", "--tree", str(self.mac))[0], 3)

    def test_the_record_of_a_gate(self):
        key = self.key()
        day = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        code, lines = self.gate(THREE + "lines(data=f'PASS {root}')")
        self.assertEqual(code, 0, lines)
        self.assertNotIn(str(self.root), "\n".join(lines))
        record = self.records()[f"gate-{key}.json"]
        self.assertEqual(len(self.records()), 1)
        self.assertIn(record.pop("day"), (day, datetime.datetime.now(datetime.timezone.utc).date().isoformat()))
        self.assertEqual(record, {
            "key": key, "run": "gate-1", "tree": self.tree_id(), "commit": self.head(), "base": self.tree_id("origin/main"),
            "collected": 3, "passed": 3, "skipped": [], "lines": lines[1:5]})

    def test_the_record_holds_the_skipped_tests(self):
        self.assertEqual(self.gate("tests(('tests.test_a.TestA', 'test_a', '<skipped/>'), ('tests.test_a.TestA', 'test_b', "
                                   "''), ('tests.test_a.TestA', 'test_c', '<skipped/>'))\nlines()")[0], 0)
        [record] = self.records().values()
        self.assertEqual((record["passed"], record["skipped"]),
                         (1, ["tests/test_a.py::TestA::test_a", "tests/test_a.py::TestA::test_c"]))
        self.assertEqual((self.work / "pc-runs" / "gate-1" / "skipped.txt").read_text(encoding="utf-8").splitlines(),
                         record["skipped"])

    def test_a_gate_that_did_not_pass_has_no_record(self):
        two = "tests(*(('tests.test_a.A', f'test_{n}', '') for n in 'ab'))\n"
        died = "import signal\nos.kill(os.getppid(), signal.SIGKILL)\ntime.sleep(60)"
        for n, (script, want) in enumerate(((THREE + "lines(data='FAIL 1 file')\nsys.exit(1)", 1), (two + "lines()", 1),
                                            ("lines()", 1), (THREE + "lines()\n" + died, 12)), 1):
            self.assertEqual(self.gate(script, n=n)[0], want)
            self.assertEqual(self.pcpy("fetch", f"gate-{n}", "--tree", str(self.mac))[0], want)
            self.assertEqual(self.records(), {}, script)

    def test_a_gate_that_was_stopped_has_no_record(self):
        self.cut(THREE + "lines()\ntime.sleep(60)")
        self.assertEqual(self.pcpy("stop", "gate-1")[0], 0)
        self.assertEqual(self.pcpy("fetch", "gate-1", "--tree", str(self.mac))[0], 12)
        self.assertEqual(self.records(), {})

    def test_a_gate_that_fails_removes_the_record(self):
        self.assertEqual(self.gate()[0], 0)
        other = self.work / "pc-runs" / "records" / "gate-0123456789abcdef.json"
        other.write_text("{}", encoding="utf-8")
        self.assertEqual(len(self.records()), 2)
        code, lines = self.gate(THREE + "lines(data='FAIL 1 file')\nsys.exit(1)", n=2)
        self.assertEqual((code, lines[-1][:5]), (1, "gate:"), lines)
        self.assertEqual(list(self.records()), [other.name])  # that of another key stays

    def test_a_gate_without_a_verdict_keeps_the_record(self):
        self.assertEqual(self.gate()[0], 0)
        before = self.records()
        self.assertEqual(len(before), 1)
        self.assertEqual(self.gate(THREE + "import signal\nos.kill(os.getppid(), signal.SIGKILL)\ntime.sleep(60)", n=2)[0], 12)
        self.assertEqual(self.pcpy("fetch", "gate-2", "--tree", str(self.mac))[0], 12)
        self.assertEqual(self.records(), before)
        self.cut(THREE + "lines()\ntime.sleep(60)", n=3)
        self.assertEqual(self.pcpy("stop", "gate-3")[0], 0)
        self.assertEqual(self.pcpy("fetch", "gate-3", "--tree", str(self.mac))[0], 12)
        self.assertEqual(self.records(), before)

    def test_a_gate_resumed_during_its_fetch_has_no_record(self):
        with mock.patch.object(pc, "close", return_value=None):
            self.assertEqual(self.gate()[0], 1)
        self.assertEqual(self.records(), {})

    def test_a_ticket_without_a_key(self):
        self.cut(THREE + "lines()")
        self.wait("gate-1")
        file = self.work / "pc-runs" / "gate-1" / "ticket.json"
        file.write_text(json.dumps({k: v for k, v in self.ticket("gate-1", self.work).items() if k not in ("key", "trees")}),
                        encoding="utf-8")
        self.assertEqual(self.pcpy("fetch", "gate-1", "--tree", str(self.mac))[0], 0)
        self.assertEqual(self.records(), {})

    def test_the_record_after_a_cut_wait(self):
        key = self.key()
        self.cut(THREE + "lines()")
        self.wait("gate-1")
        self.assertEqual(self.records(), {})
        first = self.pcpy("fetch", "gate-1", "--tree", str(self.mac))
        self.assertEqual((first[0], list(self.records())), (0, [f"gate-{key}.json"]))
        file = self.work / "pc-runs" / "records" / f"gate-{key}.json"
        before = file.read_bytes(), file.stat().st_mtime_ns
        self.assertEqual(self.pcpy("fetch", "gate-1", "--tree", str(self.mac)), first)
        self.assertEqual((file.read_bytes(), file.stat().st_mtime_ns), before)

    def test_what_the_key_of_a_gate_holds(self):
        def both(name, text):
            for side in (self.root, self.tmp):
                file = side / "afk-work" / "modes" / name
                file.parent.mkdir(exist_ok=True)
                file.unlink() if text is None else file.write_text(text, encoding="utf-8")
        both("a.json", "[1]")
        first = self.ticket_key()
        self.assertRegex(first, "^[0-9a-f]{16}$")
        self.assertEqual(first, self.key())
        old = self.head()
        self.git(self.mac, "commit", "-q", "--amend", "-m", "another message")
        self.assertNotEqual(self.head(), old)
        self.assertEqual(self.ticket_key(), first)
        keys = {first}
        for name, text in (("a.json", "[2]"), ("b.json", "[1]"), ("a.json", None)):  # changed, added, removed
            both(name, text)
            keys.add(self.ticket_key())
        self.assertEqual(len(keys), 4)
        both("b.json", None)
        both("a.json", "[1]")
        self.assertEqual(self.ticket_key(), first)  # the content counts, not the file's time
        sim = self.ticket_key("--scope", "sim")
        self.assertEqual(sim, self.key("sim"))
        keys.add(sim)
        self.git(self.mac, "update-ref", "refs/remotes/origin/main", "HEAD")
        keys.add(self.ticket_key())
        self.commit(self.mac, {"docs/a.md": "another tree"})
        keys.add(self.ticket_key())
        self.assertEqual(len(keys), 7)

    LIST = "afk-work/test-captures.json"

    def captures_list(self, text, sides=2):
        for side in (self.tmp, self.root)[:sides]:
            (side / self.LIST).write_text(text, encoding="utf-8")

    def test_gate_inputs_hold_the_list_of_test_captures(self):
        self.captures_list('{"test_a": ["one"]}', sides=1)
        self.assertTrue(pc_remote.allowed(self.LIST))
        self.assertIn(self.LIST, pc.mac_manifest(pc.SCOPES["gate"])[0])
        self.assertNotIn(self.LIST, pc.mac_manifest(pc.SCOPES["sim"])[0])
        self.assertEqual(self.pcpy("inputs")[0], 0)
        code, lines = self.pcpy("inputs", "--scope", "gate", "--push")
        self.assertEqual(code, 0, lines)
        self.assertEqual((self.root / self.LIST).read_bytes(), (self.tmp / self.LIST).read_bytes())

    def test_gate_inputs_changed_list_is_another_key(self):
        self.captures_list('{"test_a": ["one"]}')
        first, sim = self.ticket_key(), self.key("sim")
        self.captures_list('{"test_a": ["two"]}')
        self.assertNotEqual(self.ticket_key(), first)
        self.assertEqual(self.key("sim"), sim)

    def test_gate_inputs_without_the_list(self):
        self.assertFalse(any((side / self.LIST).exists() for side in (self.tmp, self.root)))
        code, lines = self.pcpy("inputs", "--scope", "gate")
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.gate()[0], 0)

    def test_busy_ok_does_not_change_the_key(self):
        self.assertEqual(self.ticket_key("--busy-ok"), self.key())

    def early(self):
        """modes/early.json on both sides, as an input in step; live() and searched() write it again on the PC."""
        for side in (self.root, self.tmp):
            (side / "afk-work" / "modes").mkdir(exist_ok=True)
            (side / "afk-work" / "modes" / "early.json").write_text('{"both": 1}', encoding="utf-8")

    def searched(self, file):
        """A search that wrote modes/`file`, ended, and is not fetched."""
        self.do("first", f"(work / 'modes').mkdir(exist_ok=True)\n(work / 'modes' / {file!r}).write_text('[2, 3]')")
        self.assertEqual(self.start("first", *SEARCH, command=["tools.raid", "search", *DATE])[0], 0)
        self.wait("first")

    def not_kept(self, lines, reason):
        self.assertEqual([line for line in lines if "no record" in line], [f"no record will be kept: {reason}"], lines)
        self.assertEqual(lines[1], f"no record will be kept: {reason}")
        self.assertEqual(self.ticket("gate-1", self.work)["unrecorded"], reason)
        self.assertEqual(self.records(), {})

    def test_no_record_beside_a_search(self):
        self.early()
        self.live()
        self.until(lambda: (self.root / "afk-work" / "modes" / "early.json").read_text(encoding="utf-8") == "{}")
        code, lines = self.gate(THREE + "assert (work / 'modes' / 'early.json').read_text() == '{}'\nlines()", "--beside")
        self.assertEqual(code, 0, lines)
        self.not_kept(lines, "with --beside a search may write files that the gate reads")

    def test_no_record_behind_a_search(self):
        self.live()
        self.do("gate-1", THREE + "lines()")
        real = pc.until_over

        def go_on(*a):
            (self.root / "afk-work" / "go").touch()
            return real(*a)
        with mock.patch.object(pc, "until_over", go_on):
            code, lines = self.pcpy("gate", "--tree", str(self.mac), "--after", "first")
        self.assertEqual(code, 0, lines)
        self.not_kept(lines, "with --after a search may write files that the gate reads")

    def test_no_record_while_a_run_is_not_fetched(self):
        self.early()
        self.searched("early.json")  # a file that this machine has too
        code, lines = self.gate()
        self.assertEqual(code, 0, lines)
        self.not_kept(lines, "1 files of runs not fetched (fetch or drop them first)")

    def test_no_record_while_a_new_file_is_not_fetched(self):
        self.searched("new.json")  # a file that only the PC has: the comparison does not name it
        code, lines = self.gate()
        self.assertEqual(code, 0, lines)
        self.not_kept(lines, "1 files of runs not fetched (fetch or drop them first)")
        self.assertEqual(self.pcpy("fetch", "first", "--tree", str(self.mac))[0], 0)
        key = self.key()
        code, lines = self.gate(n=2)  # nothing is owed now
        self.assertEqual((code, list(self.records())), (0, [f"gate-{key}.json"]), lines)
        self.assertNotIn("no record", "\n".join(lines))

    def test_a_run_not_fetched_that_wrote_nothing(self):
        self.cut(THREE + "lines()")
        self.wait("gate-1")
        code, lines = self.gate(n=2)
        self.assertEqual((code, len(self.records())), (0, 1), lines)

    def test_a_gate_that_is_not_recorded(self):
        """Its pass leaves an older record alone; its failure removes it."""
        self.assertEqual(self.gate()[0], 0)
        before = self.records()
        self.assertEqual(len(before), 1)
        self.assertEqual(self.gate(THREE + "lines()", "--beside", n=2)[0], 0)
        self.assertEqual(self.records(), before)
        self.assertEqual(self.gate(THREE + "lines(data='FAIL 1 file')\nsys.exit(1)", "--beside", n=3)[0], 1)
        self.assertEqual(self.records(), {})

    def test_recorded_refuses_before_the_run(self):
        self.searched("new.json")
        reason = "1 files of runs not fetched (fetch or drop them first)"
        for options, why in (((), reason), (("--beside",), "with --beside a search may write files that the gate reads")):
            with mock.patch.object(pc, "send_code", side_effect=AssertionError("the code was sent")):
                self.assertEqual(self.gate(THREE + "lines()", "--recorded", *options),
                                 (4, [f"gate: no record could be kept: {why}; nothing was started (--recorded)"]))
        with mock.patch.object(pc, "no_record", side_effect=[None, "a run came meanwhile"]):  # the second look
            self.assertEqual(self.gate(THREE + "lines()", "--recorded")[0], 4)
        self.assertFalse((self.root / "runs" / "gate-1").exists())
        self.assertFalse((self.work / "pc-runs" / "gate-1").exists())
        code, lines = self.gate()  # without the option it goes on
        self.assertEqual(code, 0, lines)
        self.not_kept(lines, reason)

    def test_recorded_goes_on_when_a_record_can_be_kept(self):
        self.assertEqual(self.gate(THREE + "lines()", "--recorded")[0], 0)
        self.assertEqual(len(self.records()), 1)

    def test_a_record_is_written_outside_the_repository(self):
        records, inside = self.work / "pc-runs" / "records", self.tmp / "source" / "records"
        inside.mkdir(parents=True)
        (inside.parent / pc.paths.MARKER).touch()
        shutil.rmtree(records)
        records.symlink_to(inside)
        code, lines = self.gate()
        self.assertEqual(code, 2, lines)
        self.assertIn("inside the source tree", lines[-1])
        self.assertEqual(list(inside.iterdir()), [])
        records.unlink()
        self.assertEqual(self.pcpy("fetch", "gate-1", "--tree", str(self.mac))[0], 0)  # the next fetch writes it
        self.assertEqual(len(self.records()), 1)

    def test_no_parity_record_is_needed(self):
        for file in (self.work / "pc-runs" / "records").iterdir():
            file.unlink()
        self.assertEqual(self.gate()[0], 0)

    def test_skipped_tests(self):
        skip = '<skipped type="pytest.skip" message="no keys"/>'
        code, lines = self.gate(f"tests(('tests.test_a.A', 'test_a', {skip!r}), ('tests.deep.test_b', 'test_b[x y-<1>.2]', "
                                f"{skip!r}), ('tests.test_a.A.B', 'test_c', '<skipped type=\"pytest.xfail\"/>'))\nlines()")
        file = self.work / "pc-runs" / "gate-1" / "skipped.txt"
        self.assertEqual(file.read_text(encoding="utf-8").splitlines(),
                         ["tests/test_a.py::A::test_a", "tests/deep/test_b.py::test_b[x y-<1>.2]"])
        there = os.path.relpath(file, self.mac)
        self.assertEqual((code, lines[5:]), (0, [
            f"left for the Mac: 2 skipped tests: .venv/bin/python -m pytest -q @{there}", f"left for the Mac: {LEFT}",
            "gate: 3 of 4 lines PASS on the PC; tests 1 passed, 2 skipped of 3 collected"]))

    def test_pytest_reads_the_file_of_skipped_tests(self):
        self.commit(self.mac, {"tests/test_b.py": "import pytest\n@pytest.mark.parametrize('v', ['x y', 'a.b'])\n"
                                                  "def test_b(v): pass\n"})
        code, lines = self.gate("tests(*(('tests.test_b', f'test_b[{v}]', '<skipped/>') for v in ('x y', 'a.b')), "
                                "*(('tests.test_a.TestA', f'test_{n}', '') for n in 'abc'))\nlines()")
        self.assertEqual(code, 0, lines)
        command = lines[5].split("tests: ")[1]
        done = subprocess.run(["bash", "-c", command], cwd=self.mac, capture_output=True, text=True)
        self.assertIn("2 passed", done.stdout, done.stderr)

    def test_a_file_that_is_skipped_as_a_whole(self):
        self.assertEqual(pc.test_id({"classname": "", "name": "tests.test_a"}), "tests/test_a.py")

    def test_tests_that_were_not_collected_the_same(self):
        for n, cases in enumerate(("abcd", "ab"), 1):
            code, lines = self.gate(f"tests(*(('tests.test_a.A', f'test_{{n}}', '') for n in {cases!r}))\nlines()", n=n)
            self.assertEqual(code, 1)
            self.assertEqual(lines[-1], f"gate: 3 of 4 lines PASS on the PC; tests {len(cases)} passed, 0 skipped of 3 "
                                        "collected; the tests were not collected the same on both")

    def test_a_line_that_fails(self):
        names = ", ".join(f"tests/test_a.py::A::test_with_a_rather_long_name_to_pass_a_cut_{n}" for n in range(8))
        said = f"FAIL 1 failed, 2 passed in 1.00s; failed: {names} +2 more"
        code, lines = self.gate("tests(('tests.test_a.A', 'test_a', '<failure/>'), ('tests.test_a.A', 'test_b', ''), "
                                f"('tests.test_a.A', 'test_c', ''))\nlines({said!r})\nsys.exit(1)")
        self.assertEqual((code, lines[3]), (1, f"pytest: {said}"))
        self.assertEqual(lines[-1], "gate: 2 of 4 lines PASS on the PC; tests 2 passed, 0 skipped, 1 failed of 3 collected")
        self.assertEqual(self.gate(THREE + "lines(data='FAIL 1 file')\nsys.exit(1)", n=2)[0], 1)
        self.assertEqual(self.gate(THREE + "lines()\nsys.exit(1)", n=3)[0], 1)  # a line that says neither
        self.assertEqual(self.gate(THREE + "print('Traceback')", n=4)[0], 1)  # no line at all

    def test_a_gate_that_died(self):
        self.do("gate-1", "")
        code, lines = self.gate(THREE + "print('compileall: PASS', flush=True)\nimport signal\n"
                                        "os.kill(os.getppid(), signal.SIGKILL)\ntime.sleep(60)")
        self.addCleanup(self.kill_all)
        self.assertEqual((code, len(lines)), (12, 2))
        self.assertRegex(lines[1], "^gate-1: attempt 1 died after at most .*; no verdict$")
        self.assertEqual(self.pcpy("wait", "gate-1", "--every", "0.1")[0], 12)
        code, lines = self.pcpy("fetch", "gate-1", "--tree", str(self.mac))
        self.assertEqual((code, len(lines)), (12, 1))
        self.assertIn("no verdict", lines[0])

    def test_no_usable_junit_xml(self):
        for n, script in enumerate(("", "xml.write_text('<testsuites><testcase')\n"), 1):
            code, lines = self.gate(script + "lines()", n=n)
            self.assertEqual((code, lines[1:]), (1, [
                "compileall: PASS", "data check: PASS", "pytest: PASS 3 passed in 1.00s", "coverage: SKIPPED, no captures",
                "gate: 3 of 4 lines PASS on the PC; tests not counted: junit.xml is missing or cannot be read"]))

    def test_the_base(self):
        self.git(self.mac, "checkout", "-q", "-b", "other", self.base)
        self.commit(self.mac, {"docs/a.md": "beside"})
        other = self.head()
        self.git(self.mac, "checkout", "-q", "main")
        show = "subprocess.run(['git', 'rev-parse', 'origin/main'], stdout=open(work / 'base.txt', 'w'))\n"
        for n, (ref, commit) in enumerate((("other", other), ("main", self.head()), ("origin/main", self.base)), 1):
            code, lines = self.gate(show + THREE + "lines()", "--base", ref, n=n)
            self.assertEqual(code, 0, lines)
            self.assertEqual((self.root / "afk-work" / "base.txt").read_text(encoding="utf-8").strip(), commit)
            self.assertEqual(self.origin(), commit)
        self.assertEqual(self.gate("", "--base", "nothing", n=4)[0], 2)

    FETCHES = ("subprocess.run(['git', 'fetch', '-q', 'origin'], check=True)\n"
               "base = subprocess.run(['git', 'rev-parse', 'origin/main'], capture_output=True, text=True).stdout.strip()\n"
               "(work / 'base.txt').write_text(base)\n" + THREE + "lines()")

    def test_the_gates_own_fetch_keeps_the_base(self):
        def replayed():
            return (self.root / "afk-work" / "base.txt").read_text(encoding="utf-8")

        def remote(key):
            return self.git(self.clone, "config", "--get-all", f"remote.origin.{key}").splitlines()
        self.assertEqual(self.pcpy("code", "--tree", str(self.mac))[0], 0)
        self.assertEqual(self.git(self.clone, "remote"), "")
        code, lines = self.gate(self.FETCHES)  # a clone with no origin
        self.assertEqual((code, replayed(), self.origin()), (0, self.base, self.base), lines)
        own = ([str(self.clone)], ["+refs/mac/gate-base:refs/remotes/origin/main"])
        self.assertEqual((remote("url"), remote("fetch")), own)
        other = self.repository("other", {"a": "b"})  # origin was another repository, with a main of its own
        self.git(self.clone, "remote", "remove", "origin")
        self.git(self.clone, "remote", "add", "origin", str(other))
        self.git(self.clone, "config", "--add", "remote.origin.fetch", "+refs/tags/*:refs/tags/*")
        self.git(self.clone, "fetch", "-q", "origin")
        self.assertEqual(self.origin(), self.head(other))
        code, lines = self.gate(self.FETCHES, n=2)
        self.assertEqual((code, replayed(), self.origin()), (0, self.base, self.base), lines)
        self.assertEqual((remote("url"), remote("fetch")), own)
        code, lines = self.gate(self.FETCHES, "--base", "main", n=3)  # another base, which is HEAD
        self.assertEqual((code, replayed(), self.origin()), (0, self.head(), self.head()), lines)

    def test_a_busy_pc(self):
        self.facts["load"] = 8.5
        code, lines = self.gate()
        self.assertEqual((code, len(lines)), (5, 1))
        self.assertIn("load 8.5 (R7;", lines[0])
        self.assertEqual(self.gate(THREE + "lines()", "--busy-ok")[0], 0)
        self.facts["load"] = 0.0
        self.live()
        self.facts["load"] = 32.0
        self.assertEqual(self.gate(THREE + "lines()", "--beside", n=2)[0], 0)

    def test_what_is_refused(self):
        def left():
            return sorted(p.name for p in [*self.root.glob("runs/*"), *self.work.glob("pc-runs/gate-*"),
                                           *self.clone.glob(".claude/worktrees/*")])
        before = left()
        self.facts.update(spool_only=False)
        self.assertIn("(R11)", self.gate()[1][0])
        self.facts.pop("spool_only")
        (self.work / "modes").mkdir()
        (self.work / "modes" / "a.json").write_text("{}", encoding="utf-8")
        code, lines = self.gate()
        self.assertEqual((code, len(lines)), (6, 1))
        self.assertIn("(R10; scripts/pc.py inputs --push --scope gate)", lines[0])
        self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        (self.mac / "new.txt").write_text("x", encoding="utf-8")
        code, lines = self.gate()
        self.assertEqual((code, len(lines)), (6, 1))
        self.assertIn("changes that are not committed", lines[0])
        (self.mac / "new.txt").unlink()
        self.commit(self.mac, {"tests/test_b.py": "import nothing_of_that_name\n"})
        code, lines = self.gate()
        self.assertEqual((code, len(lines)), (6, 1))
        self.assertIn("cannot be collected", lines[0])
        self.assertEqual(left(), before)

    def test_r15_a_stream_that_cannot_be_cleaned(self):
        """Every command that compares the inputs: exit 6, a count and no name, and nothing goes to the PC."""
        folder = self.work / "captures" / "streams" / "cap-of-somebody"
        folder.mkdir(parents=True)
        (self.work / "keys").mkdir(exist_ok=True)
        (self.work / "keys" / "request.key").write_bytes(frames.KEY)
        for name in ("a_up.bin", "b_up.bin"):
            (folder / name).write_bytes(frames.stream(frames.frame(frames.sdk_login()))[:-1])
        for n, args in enumerate((["inputs"], ["inputs", "--push", "--prune"], ["check"],
                                  ["start", "smoke-1", "--tree", str(self.mac), "--", "tools.replay_all"],
                                  ["gate", "--tree", str(self.mac)]), 1):
            self.sent.clear()
            code, lines = self.pcpy(*args)
            self.assertEqual((code, len(lines)), (6, 1), lines)
            self.assertTrue(lines[0].startswith(f"{args[0]}: 2 streams cannot be cleaned"), lines)
            self.assertRegex(lines[0], r"\(R15\); log: logs/pc-[^/]* in the work folder$")
            self.assertNotIn("somebody", lines[0])
            self.assertLessEqual(set(self.sent), {"info", "runs"})
            self.assertEqual(self.logs().count("/cap-of-somebody/a_up.bin: cut inside a frame"), n)
        self.assertEqual((self.anchors, list(self.root.glob("runs/*"))), ([], []))
        self.assertFalse((self.root / "afk-work" / "captures").exists())

    def test_the_inputs_are_compared_again_under_the_lock(self):
        """Another session changes them after R10 was checked, while the code is sent."""
        for side in (self.root, self.tmp):
            (side / "afk-work" / "modes").mkdir()
            (side / "afk-work" / "modes" / "a.json").write_text("{}", encoding="utf-8")
        real = pc.send_code
        changed = "the inputs changed since they were compared: "

        def during(action, begin):
            def send(*a):
                action()
                return real(*a)
            with mock.patch.object(pc, "send_code", send):
                return begin()

        def dropped():
            self.assertEqual(self.pcpy("drop", "first")[0], 0)

        def pushed():
            (self.work / "modes" / "new.json").write_text("{}", encoding="utf-8")
            self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
        for n, begin in enumerate((lambda: self.start("smoke-1"), lambda: self.gate(n=1)), 1):
            self.do("first", "(work / 'modes' / 'a.json').write_text('[2]')")
            self.assertEqual(self.start("first", *SEARCH, command=["tools.raid", "search", *DATE])[0], 0)
            self.wait("first")
            for action, said in ((dropped, "1 to send, 0 pc-only (R10)"), (pushed, "0 to send, 1 pc-only (R10)")):
                code, lines = during(action, begin)
                self.assertEqual((code, len(lines)), (6, 1), lines)
                self.assertTrue(lines[0].endswith(changed + said), lines)
                self.assertEqual(self.anchors, [("first", 1)])
                self.assertFalse(any((self.root / "runs" / name).exists() for name in ("smoke-1", "gate-1")))
                self.assertEqual([p.name for p in self.clone.glob(".claude/worktrees/*")], [])
                self.assertEqual(self.pcpy("inputs", "--push")[0], 0)
            (self.work / "modes" / "new.json").unlink()
            self.assertEqual(self.pcpy("inputs", "--prune")[0], 0)
            shutil.rmtree(self.root / "runs" / "first")
            shutil.rmtree(self.work / "pc-runs" / "first")
            self.anchors.clear()
        self.do("smoke-1", "")
        for name, begin in (("smoke-1", lambda: self.start("smoke-1")), ("gate-1", lambda: self.gate(n=1))):
            self.assertEqual(during(lambda: None, begin)[0], 0)
            self.wait(name)
            self.assertEqual(self.ticket(name)["inputs"], 2)  # a.json and the pack's manifest

    def test_a_gate_with_a_link_out_of_the_work_folders(self):
        (self.work / "frontier").symlink_to("../mac-runs")
        code, lines = self.gate()
        self.assertEqual((code, len(lines), list(self.root.glob("runs/*"))), (6, 1, []), lines)
        self.assertIn("1 links of the scope lead outside the work folders, ", lines[0])

    def test_a_file_that_only_the_pc_has(self):
        for side in (self.root, self.tmp):
            (side / "afk-work" / "modes").mkdir()
            (side / "afk-work" / "modes" / "a").write_text("a", encoding="utf-8")
        (self.root / "afk-work" / "modes" / "old").write_text("o", encoding="utf-8")
        code, lines = self.gate()
        self.assertEqual((code, len(lines)), (6, 1), lines)
        self.assertTrue(lines[0].endswith(", 1 pc-only (R10; scripts/pc.py inputs --prune --scope gate)"), lines)
        self.assertEqual(list(self.root.glob("runs/*")), [])
        self.assertEqual(self.pcpy("inputs", "--prune", "--scope", "gate")[0], 0)
        self.assertEqual(self.gate()[0], 0)

    def test_beside_nothing(self):
        self.assertEqual(self.gate(THREE + "lines()", "--beside")[0], 0)
        self.assertEqual(self.ticket("gate-1")["beside"], [])

    def test_beside_a_search(self):
        self.live()
        code, lines = self.gate()
        self.assertEqual((code, len(lines)), (5, 1))
        half = "(work / 'half.json').write_text('{')\n"
        code, lines = self.gate(half + THREE + "lines()", "--beside")
        self.assertEqual(code, 0, lines)
        for root in (None, self.work):
            self.assertEqual((self.ticket("gate-1", root)["beside"], self.ticket("first", root)["beside"]),
                             (["first"], ["gate-1"]))
        said = self.pcpy("runs")[1]
        self.assertIn("first: search, beside gate-1; decided", said[0])
        self.assertIn("gate-1: gate, beside first; fetched", said[1])
        (self.root / "afk-work" / "go").touch()
        self.wait("first")
        self.pcpy("fetch", "first", "--tree", str(self.mac))  # with what it wrote after the gate had begun
        self.assertEqual({p.name for p in (self.work / "modes").iterdir()}, {"early.json", "late.json"})

    def test_one_search_and_one_gate(self):
        self.live()
        hold = "while not (work / 'go').exists(): time.sleep(0.05)\n"
        self.do("gate-1", hold + THREE + "lines()")
        with mock.patch.object(pc, "until_over", side_effect=pc.PcError("the PC gave no answer (exit 255)")):
            self.assertEqual(self.pcpy("gate", "--tree", str(self.mac), "--beside")[0], 3)  # the wait is cut
        self.until(lambda: self.state("gate-1") == "running")
        raid = ["tools.raid", "search", *DATE]
        for options in ([], ["--after", "gate-1"]):  # behind the gate it would begin next to the first search
            code, lines = self.start("second", *SEARCH, *options, command=raid)
            self.assertEqual((code, len(lines)), (5, 1), options)
            self.assertIn("--after first", lines[0])
        for options in (["--beside"], ["--after", "first"], []):
            code, lines = self.gate("", *options, n=2)
            self.assertEqual((code, len(lines)), (5, 1), options)
            self.assertIn("one gate at a time", lines[0])
        self.do("second", "")
        self.assertEqual(self.start("second", *SEARCH, "--after", "first", command=raid)[0], 0)
        (self.root / "afk-work" / "go").touch()
        self.wait("second")
        self.wait("gate-1")
        code, lines = self.pcpy("fetch", "gate-1", "--tree", str(self.mac))
        self.assertEqual((code, lines[-1]), (0, "gate: 3 of 4 lines PASS on the PC; tests 3 passed, 0 skipped of 3 collected"))

    def test_beside_another_gate(self):
        self.do("gate-1", "time.sleep(60)")
        with mock.patch.object(pc, "until_over", side_effect=pc.PcError("the PC gave no answer (exit 255)")):
            self.pcpy("gate", "--tree", str(self.mac))
        code, lines = self.gate("", "--beside", n=2)
        self.assertEqual((code, len(lines)), (5, 1))
        self.assertIn("(R5)", lines[0])
        with self.assertRaises(pc.PcError) as e:  # the PC refuses by itself too
            self.pc.call("prepare", ticket={"name": "gate-2", "kind": "gate", "after": None, "beside": []})
        self.assertEqual(e.exception.code, 5)

    def test_a_gate_behind_a_search(self):
        self.live()
        self.do("gate-1", THREE + "assert (work / 'modes' / 'late.json').exists()\nlines()")
        with mock.patch.object(pc, "until_over", side_effect=pc.PcError("the PC gave no answer (exit 255)")):
            code, lines = self.pcpy("gate", "--tree", str(self.mac), "--after", "first")
        self.assertIn("queued behind first", lines[0])
        (self.root / "afk-work" / "go").touch()
        self.wait("gate-1")

    def test_a_gate_beside_a_search_and_the_search_count_the_same_files(self):
        self.live()
        found = "(work / 'modes' / 'found.json').write_text('{}')\n"
        self.assertEqual(self.gate(found + THREE + "lines()", "--beside")[0], 0)
        self.assertIn("; new files: 2", self.pcpy("look", "first")[1][1])
        (self.root / "afk-work" / "go").touch()
        later(self.root, self.root / "afk-work" / "go")
        self.wait("first")
        self.assertIn("; new files: 4", self.pcpy("look", "first")[1][1])  # go and late.json came after the gate
        self.assertIn("; new files: 1", self.pcpy("look", "gate-1")[1][1])

    def test_a_dying_gate_leaves_the_file_that_the_search_is_writing(self):
        self.live()
        half = self.root / "afk-work" / "modes" / "half.json"
        code, _ = self.gate(f"open({str(half)!r}, 'w').write('{{')\nimport signal\n"
                            "os.kill(os.getppid(), signal.SIGKILL)\ntime.sleep(60)", "--beside")
        self.assertEqual((code, half.exists()), (12, True))

    def test_dropping_a_gate_leaves_the_files_of_the_search(self):
        self.live()
        self.gate("(work / 'modes' / 'found.json').write_text('{}')\nimport signal\n"
                  "os.kill(os.getppid(), signal.SIGKILL)\ntime.sleep(60)", "--beside")
        self.assertEqual(self.pcpy("drop", "gate-1"), (0, ["gate-1: dropped"]))
        self.assertTrue((self.root / "afk-work" / "modes" / "found.json").exists())

    def test_a_search_resumed_after_its_gate_keeps_its_files(self):
        far = self.root / "afk-work" / "modes"
        self.do("first", "import time\n(work / 'modes').mkdir(exist_ok=True)\n"
                         "if (work / 'modes' / 'late.json').exists(): sys.exit(0)\n"
                         "while not (work / 'go').exists(): time.sleep(0.05)\n"
                         "(work / 'modes' / 'late.json').write_text('{}')\nsys.exit(3)")
        self.assertEqual(self.start("first", *SEARCH, command=["tools.raid", "search", *DATE])[0], 0)
        self.until(far.exists)
        write = "(work / 'go').touch()\nwhile not (work / 'modes' / 'late.json').exists(): time.sleep(0.05)\n"
        self.assertEqual(self.gate(write + THREE + "lines()", "--beside")[0], 0)
        self.wait("first", 11)
        self.assertEqual(self.pcpy("resume", "first")[0], 0)
        self.wait("first")
        self.pcpy("fetch", "first", "--tree", str(self.mac))
        self.assertTrue((self.work / "modes" / "late.json").exists())

    def test_files_of_a_gate_are_not_stale_inputs(self):
        self.do("gate-1", "(work / 'modes').mkdir(exist_ok=True)\n(work / 'modes' / 'left.json').write_text('{}')\n"
                          + THREE + "lines()")
        with mock.patch.object(pc, "until_over", side_effect=pc.PcError("the PC gave no answer (exit 255)")):
            self.pcpy("gate", "--tree", str(self.mac))
        self.wait("gate-1")
        self.assertTrue(self.pcpy("inputs")[1][-1].endswith("0 pc-only"))
        code, lines = self.pcpy("fetch", "gate-1", "--tree", str(self.mac))
        self.assertEqual((code, lines[-2]), (0, "new files: 1, not fetched: afk-work/modes 1"))
        self.assertTrue(self.pcpy("inputs")[1][-1].startswith("pc-only: afk-work/modes/left.json; "))


class PathTest(RunBase):
    """Paths into the Mac's work folders become the run tree's, and what else a start rules on them."""

    def setUp(self):
        super().setUp()
        self.checkout = self.tmp / "checkout"
        self.worktree = self.checkout / ".claude" / "worktrees" / "x"
        self.worktree.mkdir(parents=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.checkout)

    def to_pc(self, *arguments, cwd=None):
        return pc.to_pc(list(arguments), str(cwd or self.checkout), str(self.tmp))[0]

    def raid(self, *arguments):
        return ["tools.raid", "search", "--plan", *arguments, *DATE]

    def capture(self, name, both=True):
        for base in (self.tmp, self.root) if both else (self.tmp,):
            folder = base / "afk-work" / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "f").write_text(name, encoding="utf-8")

    def test_the_way_to_the_root(self):
        tree = pc_remote.tree_path(self.root, "smoke-1")
        self.assertEqual(Path(os.path.normpath(tree / pc.TO_ROOT)), self.root)

    def test_what_is_rewritten(self):
        up, work = "../../../../afk-work", str(self.work)
        streams = "captures/streams"
        self.assertEqual(self.to_pc(f"../afk-work/{streams}/a"), [f"{up}/{streams}/a"])
        self.assertEqual(self.to_pc(f"{up}/{streams}/a", cwd=self.worktree), [f"{up}/{streams}/a"])
        self.assertEqual(self.to_pc(f"--out-dir={work}/modes/new"), [f"--out-dir={up}/modes/new"])
        names = ["z y", "\u00e9", "B"]
        self.assertEqual(self.to_pc(*(f"{work}/{streams}/{n}/" for n in names)), [f"{up}/{streams}/{n}" for n in names])
        self.assertEqual(self.to_pc(f"{work}-hotupdate/lineup/1.json"), [f"{up}-hotupdate/lineup/1.json"])
        self.assertEqual(self.to_pc("../afk-work"), [up])
        (self.work / "real").mkdir()
        (self.work / "link").symlink_to("real")
        self.assertEqual(self.to_pc("../afk-work/link/a"), [f"{up}/link/a"])

    def test_a_path_behind_an_equals_sign(self):
        """`--opt=PATH` is judged by its path, as `--opt PATH` is: at the start too, not only by to_pc()."""
        up = "../../../../afk-work"
        for value, inside in ((f"{up}/modes/new", True), (f"{up}-hotupdate/lineup", True), ("docs/../x", True), ("", True),
                              ("../run-other/x", False), ("../../../../afk-game/x", False), ("../../../../../x", False),
                              (f"{up}/../x", False), ("/x", False), ("~/x", False)):
            for argument in (value, f"--out-dir={value}"):
                self.assertEqual(pc.stays_inside("smoke-1", argument), inside, argument)
        self.do("smoke-1", "")
        code, lines = self.start("smoke-1", command=self.raid(f"--out-dir={self.work}/modes/new"))
        self.assertEqual(code, 0, lines)
        self.wait("smoke-1")
        ticket = json.loads((self.root / "runs" / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
        self.assertIn(f"--out-dir={up}/modes/new", ticket["arguments"])

    def test_what_stays_as_typed(self):
        out = ["../afk-work-old/x", "../afk-game/x", "../AFK-work/x", "../afk-work/../../x",
               "../afk-work/captures/../../afk-game/x", "/x", str(self.checkout), "~/x", "--out-dir=/x"]
        self.assertEqual(self.to_pc(*out), out)
        for argument in out:
            line = self.refuse(4, command=self.raid(argument), word="(R3)")
            self.assertTrue(line.endswith("name the work folders as they are on this machine"), line)
        plain = ["afk-work", "1", "a name", "", "--plan", "--x=afk-work", "../../../../afk-work/x"]
        self.assertEqual(self.to_pc(*plain[:-1], cwd=self.tmp), plain[:-1])
        self.assertEqual(self.to_pc(*plain), plain)
        os.chdir(self.worktree)
        self.refuse(4, command=self.raid("../afk-work/captures/streams/a"), word="(R3)")

    def test_the_run_opens_what_was_named(self):
        self.capture("captures/streams/a")
        self.capture("captures/streams/B")
        self.do("smoke-1", "print(open(sys.argv[3] + '/f').read())")
        typed = ["../afk-work/captures/streams/B", f"{self.work}/captures/streams/a/", "../afk-work/modes/new"]
        code, lines = self.start("smoke-1", command=self.raid(*typed))
        self.assertEqual((code, lines[0]), (0, "paths: 3 arguments rewritten to the PC's work folders"))
        self.wait("smoke-1")
        log = (self.root / "runs" / "smoke-1" / "attempt-1.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(log[0], "captures/streams/B")
        for folder in (self.root / "runs", self.work / "pc-runs"):
            text = (folder / "smoke-1" / "ticket.json").read_text(encoding="utf-8")
            self.assertEqual(json.loads(text)["arguments"], json.loads(log[1]))
            self.assertNotIn(str(self.tmp / "afk-work"), text)

    def test_what_is_named_must_be_in_step(self):
        self.capture("other", both=False)
        command = self.raid("../afk-work/other")
        self.refuse(6, command=command, word="--needs PATTERN")
        self.assertIn("afk-work/other", self.logs())
        self.refuse(6, "--needs", "afk-work/other", command=command, word="1 to send")
        self.assertEqual(self.pcpy("inputs", "--needs", "afk-work/other", "--push")[0], 0)
        self.assertEqual(self.start("smoke-1", "--needs", "afk-work/other", command=command)[0], 0)
        ticket = json.loads((self.root / "runs" / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
        self.assertEqual(ticket["patterns"], [*pc.SIM_INPUTS, "afk-work/other"])
        self.wait("smoke-1")
        (self.work / "keys").mkdir()
        (self.work / "keys" / "a.key").write_text("x", encoding="utf-8")
        self.refuse(6, name="smoke-2", command=self.raid("../afk-work/keys/a.key"), word="R10")
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            self.start("smoke-2", "--needs", "../x", command=command)
        self.assertEqual(e.exception.code, 2)

    def test_the_frontier_reports_are_no_input_of_a_run(self):
        folder = self.tmp / "afk-work-hotupdate" / "frontier"
        folder.mkdir()
        (folder / "report.md").write_text("new", encoding="utf-8")
        code, lines = self.pcpy("inputs")
        self.assertEqual((code, lines), (0, ["inputs: 1 of 1 files in step, 0 pc-only"]))
        self.begin("smoke-1")
        self.wait("smoke-1")
        code, lines = self.pcpy("inputs", "--scope", "gate")
        self.assertEqual(code, 6)
        self.assertIn("1 of 2 files in step, 1 to send", lines[0])
        self.refuse(6, name="smoke-2", command=self.raid(f"{folder}/report.md"), word="--needs PATTERN")

    PACK, COMPARE = "afk-work/packscope/new", "afk-work/packscope/compare/p-new"

    def packdiff(self, *more, sub="compare", pack="../" + PACK, sample=f"../{COMPARE}/sample.jsonl", out="../" + COMPARE):
        return ["tools.packdiff", sub, "--sample", sample, "--a", "hotupdate", "--b", pack, "--out", out, *more]

    def pack_and_sample(self):
        """On this machine only: a decoded pack whose `keys` is a link to the work folder's, as the real ones have it,
        and a sample in the folder that gets the report."""
        for rel in (f"{self.PACK}/igame/manifest.json", f"{self.COMPARE}/sample.jsonl", "afk-work/keys/request.key",
                    "afk-work/keys/one.uid", "afk-work/keys/sign.key", "afk-work/keys/one.password"):
            (self.tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.tmp / rel).write_text("{}", encoding="utf-8")
        (self.tmp / self.PACK / "keys").symlink_to("../../keys")

    def test_packdiff_only_compare_may_run(self):
        for sub in ("audit", "control", "carry", "sample", "here", "key", "--sample"):
            self.refuse(4, command=self.packdiff(sub=sub), word="of tools.packdiff only `compare` may run: `sample`, `audit`, "
                        "`control` and `carry` read the history store, which the PC does not have (R2)")
        self.refuse(4, command=["tools.packdiff"], word="(R2)")
        self.refuse(4, command=self.packdiff("--"), word="write options in full, without -- (R2)")
        for canary in ("spool", "overlap=x"):
            self.refuse(4, "--canary", canary, command=self.packdiff(), word="--canary for tools.packdiff: none")

    def test_packdiff_out_leads_out(self):
        for out in ("../x", "/x", "~/x", "../afk-game/x", "../afk-work/../x"):
            self.refuse(4, command=self.packdiff(out=out), word="(R3)")
            self.refuse(4, command=self.packdiff(f"--out={out}"), word="(R3)")

    def test_packdiff_needs_name_the_pack_and_the_sample(self):
        """Also the parts of a pack: the folder that is named must be in the scope, not only what is in it."""
        self.pack_and_sample()
        parts = ["--needs", f"{self.PACK}/igame", "--needs", f"{self.PACK}/keys"]
        both = ["--needs", self.PACK, "--needs", self.COMPARE]
        for needs, count in (([], 3), (both[:2], 2), (both[2:], 1), ([*parts, *both[2:]], 1)):
            self.refuse(6, *needs, command=self.packdiff(),
                        word=f"{count} arguments name files of the work folders that are not kept in step with the PC (R10; ")
        self.refuse(6, *both, command=self.packdiff(), word=f"--push --needs {self.PACK} --needs {self.COMPARE})")
        for pattern in ("../afk-work/packscope/new", "afk-work/packscope/../keys", "afk-work/packscope/compare/.."):
            with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
                self.start("smoke-1", "--needs", pattern, command=self.packdiff())
            self.assertEqual(e.exception.code, 2)

    def test_packdiff_compare_runs_without_words(self):
        self.commit(self.mac, {"tools/packdiff.py": SHOW + "import os\nprint(os.environ.get('GAMELAB_WORK_DIR'))\n"
                                                    "print(sorted(os.listdir(sys.argv[7])))\n"})
        self.pack_and_sample()
        needs = ["--needs", self.PACK, "--needs", self.COMPARE]
        self.assertEqual(self.pcpy("inputs", "--push", *needs)[0], 0)
        far = self.root / self.PACK / "keys"
        self.assertFalse(far.is_symlink())  # the link is followed here: its files travel, by the rules of a keys folder
        self.assertEqual(sorted(p.name for p in far.iterdir()), ["one.uid", "request.key"])
        code, lines = self.start("smoke-1", *needs, command=self.packdiff("--workers", "2"))
        self.assertEqual((code, lines[0]), (0, "paths: 3 arguments rewritten to the PC's work folders"))
        self.wait("smoke-1")
        ticket = json.loads((self.root / "runs" / "smoke-1" / "ticket.json").read_text(encoding="utf-8"))
        self.assertEqual((ticket["kind"], ticket["decided"], ticket["pack"], ticket["canary"]), ("check", None, None, None))
        up = "../../../../"
        self.assertEqual(ticket["arguments"], self.packdiff("--workers", "2", pack=up + self.PACK, out=up + self.COMPARE,
                                                            sample=f"{up}{self.COMPARE}/sample.jsonl")[1:])
        log = (self.root / "runs" / "smoke-1" / "attempt-1.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(log[1:], ["None", "['igame', 'keys']"])
        row = pc.MODULES["tools.packdiff"]["adopt"]
        self.assertEqual([pc_remote.classify(f"{self.COMPARE}/{name}", row) for name in ("report.json", "sample.jsonl")],
                         ["adopt", "held"])

    def test_a_ticket_queued_before_the_frontier_left(self):
        self.begin("first", "import time\nwhile not (work / 'go').exists(): time.sleep(0.05)")
        self.begin("second", "print('played')", "--after", "first", "--audit")
        for folder in (self.root / "runs", self.work / "pc-runs"):
            file = folder / "second" / "ticket.json"
            ticket = json.loads(file.read_text(encoding="utf-8"))
            ticket["patterns"] += [f"{w}/frontier" for w in pc_remote.WORK_FOLDERS]
            file.write_text(json.dumps(ticket), encoding="utf-8")
        (self.root / "afk-work" / "go").touch()
        self.wait("second")
        self.assertEqual(self.pcpy("fetch", "second", "--tree", str(self.mac)),
                         (0, ["fetch second: log only; new files: 0, not fetched",
                              "inputs read: 0 files, 0 in scope, 0 outside"]))

    def test_an_archive_that_was_packed_before_the_third_number(self):
        self.assertEqual(pc.counted({"read": [6, 3]}), "6 files, 3 in scope")

    def test_a_cut_start_typed_another_way_goes_on(self):
        self.capture("captures/streams/a")
        with mock.patch.object(pc, "begin"):
            self.start("smoke-1", command=self.raid("../afk-work/captures/streams/a"))
        os.chdir(self.worktree)
        self.assertEqual(self.start("smoke-1", command=self.raid(f"{self.work}/captures/streams/a/"))[0], 0)
        self.wait("smoke-1")

    def test_battle_runs_and_fit(self):
        self.give_record("parity")
        date = ["--buff-date", "auto@2026-12-20"]
        stage = ["tools.stage_pngs", "--acct", "nobody", "--min-wins", "99", *date, "1"]
        for command in (["tools.lineup", "x", "--battle", "g1", *date],
                        ["tools.lineup", "x", "--battle=g1", "--buff-date=auto"],
                        ["tools.lineup", "x", "--battle-kind", "k", "--stage", "1"],
                        ["tools.lineup", "x", "--batt", "g1"],
                        ["tools.lineup", "x", "--stage", "1", *date, "--fit", "60"],
                        ["tools.lineup", "x", "--stage", "1", *date, "--fit=60"],
                        ["tools.lineup", "x", "--stage", "1", *date, "--plan", "--fi", "60"],
                        [*stage, "--fit", "60"], [*stage, "--fit=60"]):
            self.refuse(4, *SEARCH, "--unchecked", command=command, word="(R2)")
        words = [*SEARCH, "--unchecked"]
        for i, (options, command, kind) in enumerate((
                (words, ["tools.lineup", "x", "--battle", "g1"], "search"),
                ([], ["tools.lineup", "x", "--battle=g1", "--plan"], "check"),
                (words, ["tools.lineup", "x", "--stage", "1", *date], "search"),
                ([], ["tools.lineup", "x", "--stage", "1", *date, "--fit", "60", "--plan"], "check"),
                ([], [*stage, "--fit", "60", "--plan"], "check"))):
            self.assertEqual(self.start(f"run-{i}", *options, command=command)[0], 0, command)
            self.wait(f"run-{i}")
            ticket = json.loads((self.root / "runs" / f"run-{i}" / "ticket.json").read_text(encoding="utf-8"))
            self.assertEqual((ticket["kind"], ticket["arguments"]), (kind, command[1:]))

    def test_check_says_out_of_step_by_its_exit_code(self):
        self.assertEqual(self.pcpy("check")[0], 0)
        self.capture("modes", both=False)
        code, lines = self.pcpy("check", "--link")
        self.assertEqual((code, len(lines)), (6, 2))
        self.assertIn("inputs 1 of 2 files in step, 1 to send", lines[0])
        with mock.patch.object(self.transport, "call", side_effect=pc.PcError("the PC gave no answer (exit 255)")):
            self.assertEqual(self.pcpy("check")[0], 3)


class PackTest(RunBase):
    """The environment and the pack of a run."""

    NAMES = "import json, os\nprint(json.dumps({k: v for k, v in os.environ.items() if k.startswith('GAMELAB_')}))\n"

    def setUp(self):
        super().setUp()
        main = "if __name__ == '__main__':\n" + "".join(f"    {x}\n" for x in self.NAMES.splitlines())
        self.commit(self.mac, {f: RUN_TREE[f] + main for f in ("tools/stage_pngs.py", "tools/lineup.py")})
        for stem in ("parity", "tools.raid", "tools.lineup", "tools.stage_pngs"):
            self.give_record(stem)
        self.hot = {"GAMELAB_WORK_DIR": str(self.root / "afk-work-hotupdate")}

    def seen(self, name, command, *options):
        self.do(name, self.NAMES)
        code, lines = self.start(name, *options, command=command)
        self.assertEqual(code, 0, lines)
        self.wait(name)
        log = (self.root / "runs" / name / "attempt-1.log").read_text(encoding="utf-8")
        return [json.loads(line) for line in log.splitlines() if line.startswith("{")][-1]

    def test_what_a_run_gets(self):
        others = {"GAMELAB_HISTORY_DIR": "/srv/other", "GAMELAB_WORKERS": "2"}  # and GAMELAB_WORK_DIR, by Base
        with mock.patch.dict(os.environ, others):
            self.assertEqual(self.seen("a-check", ["tools.replay_all"]), {})
            self.assertEqual(self.seen("a-check-7", ["tools.replay_all"], "--workers", "7"), {"GAMELAB_WORKERS": "7"})
            self.assertEqual(self.seen("a-stage", STAGE, *SEARCH), self.hot)
            self.assertEqual(self.seen("a-lineup", ["tools.lineup", "x", "--battle", "g1"], *SEARCH), self.hot)
            self.assertEqual(self.seen("a-raid", ["tools.raid", "search", *DATE], *SEARCH, "--workers", "7"),
                             {**self.hot, "GAMELAB_WORKERS": "7"})
        ticket = json.loads((self.root / "runs" / "a-raid" / "ticket.json").read_text(encoding="utf-8"))
        self.assertEqual(ticket["pack"], "hot")

    def test_digests_do_not_follow_the_environment(self):
        found = []
        for more in ({}, {"GAMELAB_WORK_DIR": "/srv/other"}, {"GAMELAB_WORK_DIR": str(self.work)}):
            with mock.patch.dict(os.environ, more):
                if not more:
                    del os.environ["GAMELAB_WORK_DIR"]
                found += [pc.mac_digests(self.mac), pc_remote.digests(self.mac)]
        self.assertEqual(found, [found[0]] * 6)
        self.assertEqual(found[0]["pack"], "hot")

    def test_no_hot_update_pack(self):
        raid = ["tools.raid", "search", *DATE]
        mine, theirs = (side / "afk-work-hotupdate" for side in (self.tmp, self.root))
        os.rename(mine, self.tmp / "away")
        self.sent.clear()
        self.refuse(6, *SEARCH, command=raid, word="this machine has no hot-update work folder")
        self.assertEqual({"compare", "have", "receive", "prepare"} & set(self.sent), set())
        self.refuse(6, name="a-check", word=", 1 pc-only (R10;")
        os.rename(theirs, self.root / "away")
        self.begin("a-check")
        self.wait("a-check")
        mine.mkdir()  # and no pack in it, or the inputs would not be in step
        self.refuse(6, *SEARCH, command=raid, word="the PC has no hot-update pack")

    def test_a_tree_that_plays_another_pack(self):
        self.commit(self.mac, {
            "tools/mode_smoke.py": "import os\ndef use_hotupdate_pack():\n    os.environ['CHOSEN'] = '1'\n",
            "tools/lineup.py": "import os\ndef pack_hash():\n    return 'hot' if 'CHOSEN' in os.environ else 'old'\n"})
        self.refuse(6, *SEARCH, command=["tools.raid", "search", *DATE], word="the run's environment plays another pack")

    def test_a_ticket_from_before_the_pack(self):
        self.do("a-raid", self.NAMES + "sys.exit(3)")
        self.assertEqual(self.start("a-raid", *SEARCH, command=["tools.raid", "search", *DATE])[0], 0)
        self.wait("a-raid", 11)
        file = self.root / "runs" / "a-raid" / "ticket.json"
        ticket = json.loads(file.read_text(encoding="utf-8"))
        del ticket["pack"]
        file.write_text(json.dumps(ticket), encoding="utf-8")
        self.assertEqual(self.pcpy("resume", "a-raid")[0], 0)
        self.wait("a-raid", 11)
        for n, seen in ((1, self.hot), (2, {})):
            log = (self.root / "runs" / "a-raid" / f"attempt-{n}.log").read_text(encoding="utf-8")
            self.assertEqual(json.loads(log.splitlines()[0]), seen)

    def test_raid_needs_a_date(self):
        for more in (["x"], ["--date", "now"], ["--date"], ["--date="], ["--date", "20261220"], ["--date", "2026-02-30"],
                     ["--dat", "2026-12-20"], ["--plan"], [*DATE, "--date", "now"]):
            self.refuse(4, *SEARCH, command=["tools.raid", "search", *more], word="(R2)")
        self.refuse(4, *SEARCH, command=["tools.raid", "search"],
                    word="the default is the last day of the open phase, which tools.raid show prints (R2)")
        for n, more in enumerate((DATE, ["--date=2026-12-20"])):
            self.assertEqual(self.seen(f"a-raid-{n}", ["tools.raid", "search", *more], *SEARCH), self.hot)


class StartPausesTest(unittest.TestCase):
    """`begin` looks for the new runner after short pauses first, then every START_EVERY seconds."""

    def begin(self, looks):
        seen = iter(looks)
        far = mock.Mock()
        far.anchor.return_value = None  # as over SSH; a text is a line for the user
        far.call.side_effect = lambda verb, **k: (next(seen), None)
        said = []
        with mock.patch.object(pc.time, "sleep") as sleep:
            pc.begin(far, "run", 2, said.append)
        return [c.args[0] for c in sleep.call_args_list], far, said

    def test_the_first_pauses_are_short_and_the_later_ones_are_not(self):
        none = {"attempt": 1, "runner": False}
        there = {"attempt": 2, "runner": True, "state": "running", "seconds": 0, "exit": None, "after": None}
        pauses, far, said = self.begin([none, {"attempt": 2, "runner": False}, none, none, none, there])
        self.assertEqual(pauses, [*pc.START_FIRST, pc.START_EVERY, pc.START_EVERY])
        self.assertLess(sum(pc.START_FIRST), pc.START_EVERY)
        self.assertEqual(far.anchor.call_args.args, ("run", 2))
        self.assertEqual(said, ["run: attempt 2 running for 0:00"])
        self.assertEqual(self.begin([there])[0], [])                      # a runner that is there at once: no pause


if __name__ == "__main__":
    unittest.main()
