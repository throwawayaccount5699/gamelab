"""tools.emu `capture peek`, `capture_pid`, `screencap` and the capture line of `status` (ENV-4 part 3, step 11),
against a fake adb: no device, no emulator. The fake stands in for `subprocess.run`, so every adb call the tool
makes is recorded, and the work folder is a temporary one named by GAMELAB_WORK_DIR."""
import contextlib
import io
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import emu

C, S, S2 = bytes([10, 0, 0, 2]), bytes([10, 0, 0, 1]), bytes([10, 0, 0, 9])
PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"
LIVE = "tcpdump\0-i\0wlan0\0"
SERIAL_REFUSAL = emu.serial_refusal  # the real one: Base replaces it for every test but SerialGuard's
TWO = {"acct1": {"serial": "127.0.0.1:16384"}, "acct2": {"serial": "127.0.0.1:16416"}}


def ip_tcp(src, dst, sport, dport, seq, flags, payload=b""):
    tcp = struct.pack(">HHIIBBHHH", sport, dport, seq, 0, 5 << 4, flags, 65535, 0, 0) + payload
    return struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 0, 0, 64, 6, 0, src, dst) + tcp


def pcap(pkts):
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 101)
    return out + b"".join(struct.pack("<IIII", 0, 0, len(p), len(p)) + p for p in pkts)


GAME = [ip_tcp(C, S, 5000, 10000, 99, 0x02), ip_tcp(C, S, 5000, 10000, 100, 0x18, b"login")]
OTHER = [ip_tcp(C, S2, 5001, 443, 9, 0x02), ip_tcp(C, S2, 5001, 443, 10, 0x18, b"tls")]


class FakeAdb:
    """Answers the adb calls of tools.emu and records each one's arguments (without the adb path)."""

    def __init__(self, pid_text="", cmdline="", capture=b"", screen=PNG, started=""):
        self.pid_text, self.cmdline, self.capture, self.screen = pid_text, cmdline, capture, screen
        self.started = started  # the pid file's text once `capture start` has run its tcpdump
        self.calls = []

    def run(self, argv, **kw):
        args = list(argv[1:])
        self.calls.append(args)
        if args[:2] == ["-s", emu.SERIAL]:
            args = args[2:]
        out = ""
        if args[0] == "shell":
            command = args[1]
            if command == "getprop sys.boot_completed":
                out = "1\n"
            elif "setsid nohup tcpdump" in command:
                self.pid_text = self.started
            elif command in (f"cat {emu.DEVICE_PID} 2>/dev/null", f"cat {emu.DEVICE_PID}"):
                out = self.pid_text
            elif command.startswith("cat /proc/") and command.endswith("/cmdline 2>/dev/null"):
                out = self.cmdline
        elif args[0] == "pull":
            Path(args[2]).write_bytes(self.capture)
        elif args[0] == "exec-out":
            out = self.screen
        if not kw.get("text") and isinstance(out, str):
            out = out.encode()
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="" if kw.get("text") else b"")

    def shells(self):
        return [c[3] for c in self.calls if c[2:3] == ["shell"]]

    def pulls(self):
        return [c for c in self.calls if c[2:3] == ["pull"]]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name).resolve()
        self.saved = os.environ.get("GAMELAB_WORK_DIR")
        os.environ["GAMELAB_WORK_DIR"] = str(self.work)
        for patch in (mock.patch.object(emu, "adb_path", return_value="adb"),  # a bare runner has no adb
                      mock.patch.object(emu, "serial_refusal", return_value=None),
                      mock.patch.object(emu.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("GAMELAB_WORK_DIR", None)
        else:
            os.environ["GAMELAB_WORK_DIR"] = self.saved
        self.tmp.cleanup()

    def device(self, **kw):
        fake = FakeAdb(**kw)
        patch = mock.patch.object(emu.subprocess, "run", fake.run)
        patch.start()
        self.addCleanup(patch.stop)
        return fake

    def main(self, *argv):
        """(exit code, stdout, stderr) of `tools.emu ARGV`; a SystemExit counts as its code and message."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = emu.main(list(argv))
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
                err.write(str(e.code))
        return code, out.getvalue(), err.getvalue()

    def tree(self, folder):
        return {str(p.relative_to(folder)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in sorted(folder.rglob("*")) if p.is_file()}


class NoCaptureRunning(Base):
    def test_no_pid_file_exits_1(self):
        fake = self.device(pid_text="")
        code, out, err = self.main("capture", "peek", "p1")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err.strip(), "no capture running")
        self.assertEqual(fake.pulls(), [])
        self.assertFalse((self.work / "captures").exists())
        self.assertIsNone(emu.capture_pid())

    def test_a_pid_file_with_letters_is_no_capture_and_reaches_no_shell(self):
        for text in ("12; reboot\n", "abc\n", "12 34\n", "$(id)\n", "-1\n"):
            with self.subTest(text=text):
                fake = self.device(pid_text=text)
                self.assertIsNone(emu.capture_pid())
                code, _, err = self.main("capture", "peek", "p1")
                self.assertEqual((code, err.strip()), (1, "no capture running"))
                self.assertEqual(set(fake.shells()),
                                 {"getprop sys.boot_completed", f"cat {emu.DEVICE_PID} 2>/dev/null"})
                self.assertEqual(fake.pulls(), [])

    def test_a_pid_that_is_another_program_or_gone_exits_1_and_names_capture_stop(self):
        for cmdline in ("sh\0-c\0sleep 9\0", ""):
            with self.subTest(cmdline=cmdline):
                fake = self.device(pid_text="4321\n", cmdline=cmdline)
                self.assertIsNone(emu.capture_pid())
                code, out, err = self.main("capture", "peek", "p1")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("capture stop p1", err)
                self.assertIn("4321", err)
                self.assertIn("cat /proc/4321/cmdline 2>/dev/null", fake.shells())
                self.assertEqual(fake.pulls(), [])

    def test_capture_pid_of_a_live_tcpdump(self):
        self.device(pid_text="4321\n", cmdline=LIVE)
        self.assertEqual(emu.capture_pid(), "4321")


class Peek(Base):
    def test_peek_pulls_splits_and_leaves_the_capture_running(self):
        fake = self.device(pid_text="4321\n", cmdline=LIVE, capture=pcap(GAME + OTHER))
        code, out, err = self.main("capture", "peek", "p1")
        folder = self.work / "captures" / "partial" / "streams" / "p1"
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"peek p1: 4 packets, 2 connections -> {folder}\n")
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["000_10.0.0.2.5000-10.0.0.1.10000_dn.bin", "000_10.0.0.2.5000-10.0.0.1.10000_up.bin",
                          "001_10.0.0.2.5001-10.0.0.9.443_dn.bin", "001_10.0.0.2.5001-10.0.0.9.443_up.bin"])
        self.assertEqual((folder / "000_10.0.0.2.5000-10.0.0.1.10000_up.bin").read_bytes(), b"login")
        partial = self.work / "captures" / "partial"
        self.assertEqual((partial / "p1.pcap").read_bytes(), pcap(GAME + OTHER))
        self.assertEqual(sorted(p.name for p in partial.iterdir()), ["p1.pcap", "streams"])
        self.assertEqual(sorted(p.name for p in (partial / "streams").iterdir()), ["p1"])
        self.assertEqual(fake.pulls(), [["-s", emu.SERIAL, "pull", emu.DEVICE_PCAP, str(partial / ".p1.pcap.part")]])
        self.assertFalse([c for c in fake.shells() if "kill" in c or "rm " in c])

    def test_the_function_returns_folder_packets_connections(self):
        self.device(pid_text="4321", cmdline=LIVE, capture=pcap(GAME))
        self.assertEqual(emu.peek("p1"), (self.work / "captures" / "partial" / "streams" / "p1", 2, 1))

    def test_a_capture_cut_inside_its_last_record_counts_the_whole_ones(self):
        self.device(pid_text="4321", cmdline=LIVE, capture=pcap(GAME + OTHER)[:-2])
        folder, packets, connections = emu.peek("p1")
        self.assertEqual((packets, connections), (3, 2))
        self.assertEqual((folder / "001_10.0.0.2.5001-10.0.0.9.443_up.bin").read_bytes(), b"")

    def test_a_file_shorter_than_its_header_is_0_packets(self):
        for capture in (b"", pcap([])[:23]):
            with self.subTest(size=len(capture)):
                self.device(pid_text="4321", cmdline=LIVE, capture=capture)
                folder, packets, connections = emu.peek("p1")
                self.assertEqual((packets, connections, list(folder.iterdir())), (0, 0, []))
        code, out, _ = self.main("capture", "peek", "p1")
        self.assertEqual((code, out), (0, f"peek p1: 0 packets, 0 connections -> {folder}\n"))

    def test_a_second_peek_replaces_the_first(self):
        self.device(pid_text="4321", cmdline=LIVE, capture=pcap(OTHER + GAME))
        folder, _, connections = emu.peek("p1")
        gone = folder / "001_10.0.0.2.5000-10.0.0.1.10000_up.bin"
        self.assertEqual((connections, gone.read_bytes()), (2, b"login"))
        self.device(pid_text="4321", cmdline=LIVE, capture=pcap(GAME))
        again, packets, connections = emu.peek("p1")
        self.assertEqual((again, packets, connections), (folder, 2, 1))
        self.assertFalse(gone.exists())
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["000_10.0.0.2.5000-10.0.0.1.10000_dn.bin", "000_10.0.0.2.5000-10.0.0.1.10000_up.bin"])
        self.assertEqual(sorted(p.name for p in folder.parent.iterdir()), ["p1"])  # no .p1.new, no .p1.old
        self.assertEqual((folder.parent.parent / "p1.pcap").read_bytes(), pcap(GAME))

    def test_leftovers_of_an_interrupted_peek_do_not_survive(self):
        streams = self.work / "captures" / "partial" / "streams"
        for name in (".p1.new", ".p1.old"):
            (streams / name).mkdir(parents=True)
            (streams / name / "999_stale_up.bin").write_bytes(b"x")
        self.device(pid_text="4321", cmdline=LIVE, capture=pcap(GAME))
        folder, _, _ = emu.peek("p1")
        self.assertEqual(sorted(p.name for p in streams.iterdir()), ["p1"])
        self.assertFalse((folder / "999_stale_up.bin").exists())

    def test_a_peek_touches_nothing_under_captures_streams_or_the_finished_pcaps(self):
        captures = self.work / "captures"
        (captures / "streams" / "android-p1").mkdir(parents=True)
        (captures / "streams" / "p1").mkdir()
        (captures / "streams" / "android-p1" / "000_a-b_up.bin").write_bytes(b"finished")
        (captures / "streams" / "p1" / "000_a-b_dn.bin").write_bytes(b"same name")
        (captures / "android-p1.pcap").write_bytes(b"finished capture")
        (captures / "p1.pcap").write_bytes(b"same name")
        before = self.tree(captures)
        dirs = sorted(str(p) for p in captures.rglob("*") if p.is_dir())
        self.device(pid_text="4321", cmdline=LIVE, capture=pcap(GAME + OTHER))
        for _ in range(2):
            emu.peek("p1")
        after = self.tree(captures)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith("partial/")}, before)
        self.assertEqual(sorted(p.name for p in captures.glob("*.pcap")), ["android-p1.pcap", "p1.pcap"])
        new = sorted(str(p) for p in captures.rglob("*") if p.is_dir() and str(p) not in dirs)
        self.assertTrue(all(Path(p).relative_to(captures).parts[0] == "partial" for p in new), new)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["captures"])

    def test_bad_names_exit_before_any_adb_call(self):
        fake = self.device(pid_text="4321", cmdline=LIVE, capture=pcap(GAME))
        for bad in ("../x", "", "a" * 65, ".hidden", "a/b", "a..b"):
            with self.subTest(name=bad):
                with self.assertRaises(SystemExit):
                    emu.peek(bad)
                code, out, err = self.main("capture", "peek", bad)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("bad name", err)
        self.assertEqual(fake.calls, [])
        self.assertFalse((self.work / "captures").exists())
        self.assertEqual(emu.safe_name("a" * 64), "a" * 64)


class StartAndStop(Base):
    """The exact shell strings that `capture start` and `capture stop` send."""

    PCAP, PID = "/data/local/tmp/gamelab-capture.pcap", "/data/local/tmp/gamelab-capture.pid"
    LOG = "/data/local/tmp/gamelab-capture.log"

    def test_start_sends_the_same_shell_strings(self):
        fake = self.device(pid_text="", started="4321\n", cmdline=LIVE)
        code, out, _ = self.main("capture", "start", "s1")
        self.assertEqual((code, out), (0, "capturing on wlan0 (pid 4321)\n"))
        self.assertEqual(fake.calls, [
            ["connect", emu.SERIAL],
            ["-s", emu.SERIAL, "shell", "getprop sys.boot_completed"],
            ["-s", emu.SERIAL, "shell", f"cat {self.PID} 2>/dev/null"],
            ["-s", emu.SERIAL, "shell",
             f"rm -f {self.PCAP}; (setsid nohup tcpdump -i wlan0 -s 0 -U -w {self.PCAP} "
             "'tcp and not port 5555 and not port 17408 and not port 18432' >/dev/null "
             f"2>{self.LOG} & echo $! > {self.PID})"],
            ["-s", emu.SERIAL, "shell", f"cat {self.PID} 2>/dev/null"],
            ["-s", emu.SERIAL, "shell", "cat /proc/4321/cmdline 2>/dev/null"],
        ])

    def test_start_refuses_while_a_pid_file_is_there(self):
        fake = self.device(pid_text="4321\n")
        code, _, err = self.main("capture", "start", "s1")
        self.assertEqual(code, 1)
        self.assertIn("already running", err)
        self.assertEqual(fake.shells(), ["getprop sys.boot_completed", f"cat {self.PID} 2>/dev/null"])

    def test_stop_sends_the_same_shell_strings(self):
        fake = self.device(pid_text="4321\n", cmdline=LIVE, capture=pcap(GAME))
        dest = self.work / "captures" / "android-s1.pcap"
        code, out, _ = self.main("capture", "stop", "s1")
        self.assertEqual(code, 0)
        self.assertEqual(out, f"-> {dest} ({len(pcap(GAME))} bytes); split with `python -m tools.pcap_streams {dest}`\n")
        self.assertEqual(fake.calls, [
            ["connect", emu.SERIAL],
            ["-s", emu.SERIAL, "shell", "getprop sys.boot_completed"],
            ["-s", emu.SERIAL, "shell", f"cat {self.PID} 2>/dev/null"],
            ["-s", emu.SERIAL, "shell", "cat /proc/4321/cmdline 2>/dev/null"],
            ["-s", emu.SERIAL, "shell", f"kill -INT 4321; sleep 1; rm -f {self.PID}"],
            ["-s", emu.SERIAL, "pull", self.PCAP, str(dest)],
            ["-s", emu.SERIAL, "shell", f"rm -f {self.PCAP} {self.LOG}"],
        ])
        self.assertFalse((self.work / "captures" / "partial").exists())

    def test_stop_kills_nothing_but_a_tcpdump_and_still_collects_the_capture(self):
        for text, cmdline in (("4321\n", "com.android.phone\0"), ("4321\n", ""), ("1; reboot\n", LIVE)):
            with self.subTest(text=text, cmdline=cmdline):
                fake = self.device(pid_text=text, cmdline=cmdline, capture=pcap(GAME))
                self.assertEqual(self.main("capture", "stop", "s1")[0], 0)
                self.assertFalse([c for c in fake.shells() if "kill" in c or "reboot" in c])
                self.assertIn(f"rm -f {self.PID}", fake.shells())
                self.assertEqual(len(fake.pulls()), 1)

    def test_stop_with_no_pid_file(self):
        self.device(pid_text="")
        code, _, err = self.main("capture", "stop", "s1")
        self.assertEqual((code, err), (1, "no capture running"))


class SerialGuard(Base):
    def test_two_serials_and_no_env_exit_2_before_any_adb_call(self):
        fake = self.device(pid_text="4321", cmdline=LIVE, capture=pcap(GAME))
        env = {k: v for k, v in os.environ.items() if k != "GAMELAB_ADB_SERIAL"}
        with mock.patch.object(emu, "serial_refusal", SERIAL_REFUSAL), \
                mock.patch("gamelab.accounts.settings", return_value=TWO), \
                mock.patch.dict(os.environ, env, clear=True):
            code, out, err = self.main("capture", "peek", "p1")
            status = self.main("status")[0]
        self.assertEqual((code, out, status), (2, "", 2))
        self.assertIn("acct1, acct2", err)
        self.assertIn("GAMELAB_ADB_SERIAL", err)
        self.assertEqual(fake.calls, [])
        self.assertFalse((self.work / "captures").exists())


class Screencap(Base):
    def test_returns_the_png_bytes(self):
        fake = self.device(screen=PNG)
        self.assertEqual(emu.screencap(), PNG)
        self.assertEqual(fake.calls, [["-s", emu.SERIAL, "exec-out", "screencap", "-p"]])

    def test_bytes_that_are_not_a_png_exit(self):
        for screen in (b"", b"error: device offline\n", PNG[1:]):
            with self.subTest(screen=screen):
                self.device(screen=screen)
                with self.assertRaises(SystemExit) as raised:
                    emu.screencap()
                self.assertIn("adb exec-out screencap -p failed", str(raised.exception.code))

    def test_screenshot_writes_the_file_and_prints_as_before(self):
        self.device(screen=PNG)
        dest = self.work / "emu-logs" / "shot1.png"
        code, out, _ = self.main("screenshot", "shot1")
        self.assertEqual((code, out), (0, f"-> {dest} ({len(PNG)} bytes)\n"))
        self.assertEqual(dest.read_bytes(), PNG)

    def test_screenshot_of_a_failed_capture_writes_no_file(self):
        self.device(screen=b"")
        code, _, err = self.main("screenshot", "shot1")
        self.assertEqual(code, 1)
        self.assertIn("screencap -p failed", err)
        self.assertFalse((self.work / "emu-logs" / "shot1.png").exists())


class CaptureStart(Base):
    """`capture start` against a small device: the pid file and the files that the shell commands write and remove."""

    def start(self, alive, readable=True):
        files, why = {}, "tcpdump: wlan0: You don't have permission to perform this capture on that device"
        self.killed = []

        def sh(command, check=False):
            if command.startswith("getprop"):
                return "1\n"
            if "tcpdump -i wlan0" in command:
                files.update({emu.DEVICE_PID: "4321\n", emu.DEVICE_LOG: "" if alive else why + "\n"})
            elif "rm -f " in command:
                kill, _, names = command.partition("rm -f ")
                if kill:
                    self.assertEqual(kill, f"kill $(cat {emu.DEVICE_PID}) 2>/dev/null; ")
                    self.killed.append(files.get(emu.DEVICE_PID))
                for name in names.split():
                    files.pop(name, None)
            elif command.startswith("cat /proc/4321/"):
                return LIVE if alive and readable else ""
            elif command.startswith("cat "):
                return files.get(command.split()[1], "")
            return ""
        self.device()
        with mock.patch.object(emu, "sh", sh):
            return *self.main("capture", "start", "p1"), files, why

    def test_a_live_tcpdump_is_a_capture(self):
        code, out, err, files, _ = self.start(alive=True)
        self.assertEqual((code, out, err), (0, "capturing on wlan0 (pid 4321)\n", ""))
        self.assertIn(emu.DEVICE_PID, files)

    def test_a_tcpdump_that_ended_exits_1_says_why_and_leaves_no_file(self):
        code, out, err, files, why = self.start(alive=False)
        self.assertEqual((code, out, files), (1, "", {}))
        self.assertIn("no capture: tcpdump was not found running", err)
        self.assertIn(why, err)

    def test_a_tcpdump_whose_process_cannot_be_read_is_stopped_before_its_pid_file_goes(self):
        code, out, err, files, _ = self.start(alive=True, readable=False)
        self.assertEqual((code, out, files, self.killed), (1, "", {}, ["4321\n"]))
        self.assertIn("tcpdump was not found running", err)


class StatusLine(Base):
    def test_isolation_is_unknown_when_iptables_cannot_be_read(self):
        readable = "-P OUTPUT ACCEPT\n"
        for v4, v6, want in ((readable, readable, "off"), ("", "", "unknown"), (readable, "", "unknown"),
                             ("", readable, "unknown")):
            def sh(command, check=False):
                return {"getprop sys.boot_completed": "1\n", "iptables -S OUTPUT": v4,
                        "ip6tables -S OUTPUT": v6}.get(command, "")
            self.device()
            with self.subTest(v4=v4, v6=v6), mock.patch.object(emu, "sh", sh), \
                    mock.patch.object(emu, "game_uid", return_value=10038), \
                    mock.patch("gamelab.accounts.settings", return_value={}):
                code, out, _ = self.main("status")
                self.assertEqual(code, 0)
                self.assertIn(f"isolation (offline mode): {want}", out)

    def line(self, **kw):
        self.device(**kw)
        with mock.patch.object(emu, "game_uid", return_value=10038), \
                mock.patch.object(emu, "isolated", return_value=False), \
                mock.patch("gamelab.accounts.settings", return_value={}):
            code, out, _ = self.main("status")
        self.assertEqual(code, 0)
        return next(line for line in out.splitlines() if line.startswith("capture running"))

    def test_yes_only_for_a_live_tcpdump(self):
        self.assertEqual(self.line(pid_text="4321\n", cmdline=LIVE), "capture running: yes")

    def test_no_without_a_pid_file(self):
        self.assertEqual(self.line(pid_text=""), "capture running: no")

    def test_a_pid_file_whose_process_is_gone_is_stale(self):
        self.assertEqual(self.line(pid_text="4321\n", cmdline=""), "capture running: no (stale pid file)")
        self.assertEqual(self.line(pid_text="4321\n", cmdline="sh\0"), "capture running: no (stale pid file)")
        self.assertEqual(self.line(pid_text="junk\n"), "capture running: no (stale pid file)")


if __name__ == "__main__":
    unittest.main()
