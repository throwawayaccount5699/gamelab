"""scripts/heartbeat.py: the record of the minutes in which Linux was up (made-up times, temporary folders)."""
import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("heartbeat", ROOT / "scripts" / "heartbeat.py")
hb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hb)

DAY = 1440
T0 = 1_700_000_040 // 60 * 60  # the start of a minute
A, B, C = (f"{c * 8}-{c * 4}-{c * 4}-{c * 4}-{c * 12}" for c in "abc")


class Record(unittest.TestCase):
    """Times are in minutes: the clock's, and `up`, how long that boot has run."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.file = Path(t.name) / "state" / "beats"
        p = mock.patch.object(os, "fsync")  # thousands of beats: the disk need not follow each
        p.start()
        self.addCleanup(p.stop)

    def beats(self, clock, boot=A, up=None):
        """A beat at second 30 of each minute; `up` is the uptime at the first (default: the clock's minute + 1000)."""
        for n, m in enumerate(clock):
            hb.beat(self.file, T0 + m * 60 + 30, (m + 1000 if up is None else up + n) * 60 + 30, boot)

    def report(self, now, hours=24, boot=A, up=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = hb.report(self.file, hours, T0 + now * 60 + 5, (now + 1000 if up is None else up) * 60 + 5, boot)
        return code, out.getvalue()

    def test_a_beat_is_the_time_the_uptime_and_the_boot_id(self):
        self.beats([0])
        self.assertTrue(self.file.read_text().startswith(f"{T0 + 30}.00 60030.00 {A} "))

    def test_a_full_day(self):
        self.beats(range(DAY))
        code, out = self.report(DAY)
        self.assertEqual(code, 0, out)
        self.assertIn("minutes present: 1440 of 1440", out)
        self.assertIn("restarts: 0", out)
        self.assertIn("gaps: 0", out)

    def test_a_gap_with_a_new_boot_id_is_a_restart(self):
        self.beats(range(100))
        self.beats(range(110, DAY), B, up=1)
        code, out = self.report(DAY, boot=B, up=DAY - 109)
        self.assertEqual(code, 1)
        self.assertIn("minutes present: 1430 of 1440", out)
        self.assertIn("restarts: 1", out)
        self.assertIn("gaps: 1", out)
        self.assertRegex(out, r"10 min.*Linux was restarted")
        self.assertIn("clock changes: 0", out)

    def test_a_gap_with_the_same_boot_id_is_no_restart(self):
        self.beats(range(100))
        self.beats(range(110, DAY))
        code, out = self.report(DAY)
        self.assertEqual(code, 1)
        self.assertIn("minutes present: 1430 of 1440", out)
        self.assertIn("restarts: 0", out)
        self.assertIn("gaps: 1", out)
        self.assertRegex(out, r"10 min.*same boot")

    def test_a_restart_without_a_lost_minute(self):
        self.beats(range(100))
        self.beats(range(100, DAY), B, up=0)
        code, out = self.report(DAY, boot=B, up=DAY - 100)
        self.assertEqual(code, 1, out)
        self.assertIn("minutes present: 1440 of 1440", out)
        self.assertIn("restarts: 1", out)
        self.assertIn("gaps: 0", out)

    def test_a_restart_before_the_window_does_not_count(self):
        self.beats(range(100))
        self.beats(range(105, DAY + 200), B, up=0)
        code, out = self.report(DAY + 200, boot=B, up=DAY + 95)
        self.assertEqual(code, 0, out)
        self.assertIn("restarts: 0", out)

    def test_a_restart_with_no_beat_yet_counts(self):
        self.beats(range(DAY))
        code, out = self.report(DAY, boot=B, up=0)
        self.assertEqual(code, 1, out)
        self.assertIn("restarts: 1", out)

    def test_a_restart_counts_when_the_clock_went_back_with_it(self):
        self.beats(range(DAY))
        self.beats(range(DAY - 60, DAY), B, up=1)
        code, out = self.report(DAY, boot=B, up=61)
        self.assertEqual(code, 1, out)
        self.assertIn("restarts: 1", out)
        self.assertIn("clock changes: 1", out)

    def test_a_clock_set_back_is_no_gap_and_no_proof(self):
        self.beats(range(DAY))
        self.beats(range(DAY - 60, DAY), up=DAY + 1000)
        code, out = self.report(DAY, up=DAY + 1060)
        self.assertEqual(code, 1, out)
        self.assertIn("restarts: 0", out)
        self.assertIn("gaps: 0", out)
        self.assertIn("clock changes: 1", out)

    def test_a_clock_set_back_hides_no_gap(self):
        self.beats(range(DAY - 60))
        self.beats(range(DAY - 60, DAY), up=DAY + 1000)  # one minute by the clock, 61 by the uptime
        code, out = self.report(DAY, up=DAY + 1060)
        self.assertEqual(code, 1, out)
        self.assertIn("minutes present: 1380 of 1440", out)
        self.assertRegex(out, r"60 min.*by the uptime")

    def test_a_clock_set_forward_or_a_sleep_is_a_gap_named_as_one_of_the_two(self):
        self.beats(range(100))
        self.beats(range(160, DAY), up=1100)
        code, out = self.report(DAY, up=DAY + 940)
        self.assertEqual(code, 1, out)
        self.assertIn("minutes present: 1380 of 1440", out)
        self.assertIn("gaps: 1", out)
        self.assertRegex(out, r"60 min: the PC slept, or the clock was set ahead\n")
        self.assertRegex(out, r"clock changes: 1\n.*ahead by 60 min")

    def test_a_gap_shows_though_older_beats_have_its_clock_times(self):
        self.beats(range(500))
        self.beats(range(511, 560))
        self.beats(range(500, 600), up=1560)  # an hour back: the minutes 500 to 510 come again
        code, out = self.report(600, hours=3, up=1660)
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"gaps: 1\n.* 11 min: same boot")
        self.assertNotIn("not certain", out)  # the uptime tells it all

    def test_a_restart_shows_though_the_clock_jumped_ahead_after_it(self):
        self.beats(range(400))
        self.beats(range(400, 480), B, up=0)
        self.beats(range(1080, 1200), B, up=80)
        code, out = self.report(1200, hours=5, boot=B, up=200)
        self.assertEqual(code, 1, out)
        self.assertIn("restarts: 1", out)
        self.assertRegex(out, r"the counts before .* are not certain")

    def test_a_restart_shows_though_it_was_followed_by_a_restart_with_a_jump(self):
        self.beats(range(400))
        self.beats(range(400, 480), B, up=0)
        self.beats(range(1080, 1200), C, up=0)  # ten hours off, or a clock ten hours wrong: the uptime cannot tell
        code, out = self.report(1200, hours=5, boot=C, up=120)
        self.assertEqual(code, 1, out)
        self.assertIn("restarts: 2", out)
        self.assertRegex(out, r"the counts before .* are not certain")

    def test_a_restart_at_the_edge_with_a_clock_a_little_off_ends_no_report(self):
        self.beats(range(10))
        hb.beat(self.file, T0 + 10 * 60 - 0.2, 0.6, B)  # an hour and 5.2 s ago by the clock, 5 - 0.2 by the uptime
        self.beats(range(10, 70), B, up=0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = hb.report(self.file, 1, T0 + 70 * 60 + 5, 3605.4, B)
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("restarts: 1", out.getvalue())

    def test_an_ordinary_restart_leaves_the_counts_certain(self):
        self.beats(range(100))
        self.beats(range(110, DAY), B, up=1)
        self.assertNotIn("not certain", self.report(DAY, boot=B, up=DAY - 109)[1])

    def test_a_clock_change_since_the_last_beat(self):
        self.beats(range(DAY + 30))
        code, out = self.report(DAY, up=DAY + 1030)
        self.assertEqual(code, 1, out)
        self.assertIn("clock changes: 1", out)

    def test_small_steps_of_the_clock_add_up(self):
        for m in range(DAY):
            hb.beat(self.file, T0 + m * 60 + 30 - m * 0.01, (m + 1000) * 60 + 30, A)
        self.assertEqual(self.report(DAY)[0], 1)

    def test_a_clock_change_before_the_window_does_not_count_and_lends_no_minutes(self):
        self.beats(range(3 * DAY))  # its last day has the clock times of the window, but is older
        self.beats(range(DAY, 2 * DAY + 60), up=3 * DAY + 1000)
        self.beats(range(2 * DAY + 70, 3 * DAY), up=4 * DAY + 1070)
        code, out = self.report(3 * DAY, up=5 * DAY + 1000)
        self.assertEqual(code, 1, out)
        self.assertIn("clock changes: 0", out)
        self.assertIn("minutes present: 1430 of 1440", out)

    def test_silence_up_to_now_is_a_gap(self):
        self.beats(range(DAY - 30))
        code, out = self.report(DAY)
        self.assertEqual(code, 1)
        self.assertIn("minutes present: 1410 of 1440", out)
        self.assertRegex(out, r"30 min.*no beat since")

    def test_a_young_record_says_where_it_starts(self):
        self.beats(range(DAY - 30, DAY))
        code, out = self.report(DAY)
        self.assertEqual(code, 1)
        self.assertIn("minutes present: 30 of 1440", out)
        self.assertIn("gaps: 0", out)
        self.assertIn("record starts inside the window", out)

    def test_a_gap_that_began_before_the_window_counts_only_inside_it(self):
        self.beats([0])
        self.beats(range(DAY - 50, DAY))
        code, out = self.report(DAY, hours=1)
        self.assertEqual(code, 1)
        self.assertIn("minutes present: 50 of 60", out)
        self.assertRegex(out, r"10 min.*same boot")

    def test_a_line_cut_by_a_power_loss_spoils_no_other(self):
        self.beats(range(DAY - 1))
        with open(self.file, "ab") as f:
            f.write(b"\0\0\x001700")
        self.beats([DAY - 1])
        code, out = self.report(DAY)
        self.assertEqual(code, 0, out)
        self.assertIn("damaged lines: 1", out)

    def test_a_damaged_line_is_no_restart_and_ends_no_report(self):
        self.beats(range(DAY))
        whole = self.file.read_bytes().splitlines()
        time_, up, boot, check = whole[700].split()
        cases = {"boot id cut": (time_, up, boot[:20]),
                 "boot id cut, check kept": (time_, up, boot[:20], check),
                 "one digit": (b"9" + time_[1:], up, boot, check),
                 "one digit of the uptime": (time_, b"9" + up[1:], boot, check),
                 "endless time": (b"9" * 5000, up, boot, check),
                 "no number": (b"1e999", b"nan", boot, check),
                 "no text": (b"\xff\xfe", b"\xb2", b"\xb3", b"x")}
        for name, words in cases.items():
            with self.subTest(name):
                self.file.write_bytes(b"\n".join(whole[:700] + [b" ".join(words)] + whole[701:]) + b"\n")
                code, out = self.report(DAY)
                self.assertEqual(code, 1, out)
                self.assertIn("damaged lines: 1", out)
                self.assertIn("restarts: 0", out)
                self.assertIn("minutes present: 1439 of 1440", out)

    def test_a_boot_id_that_is_not_whole_is_not_written(self):
        with self.assertRaises(ValueError):
            hb.beat(self.file, T0, 1, A[:20])
        self.assertFalse(self.file.exists())

    def test_no_record(self):
        self.assertEqual(self.report(DAY)[0], 2)

    def test_old_lines_go(self):
        with mock.patch.object(hb, "KEEP_LINES", 100):
            self.beats(range(1001))
        lines = self.file.read_text().splitlines()
        self.assertLessEqual(len(lines), 130)
        self.assertGreaterEqual(len(lines), 100)
        self.assertTrue(lines[-1].startswith(f"{T0 + 1000 * 60 + 30}.00 "))
        self.assertEqual([p.name for p in self.file.parent.iterdir()], [self.file.name])


class Timer(unittest.TestCase):
    """`install` and `uninstall` with stand-ins for systemctl and loginctl: no timer of this machine is touched."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.log = self.dir / "log"
        bin_ = self.dir / "bin"
        bin_.mkdir()
        for name, body in (("systemctl", ""), ("loginctl", f'cat "{self.dir}/linger"\n')):
            (bin_ / name).write_text(f'#!/bin/sh\necho {name} "$@" >> "{self.log}"\n{body}')
            (bin_ / name).chmod(0o755)
        self.linger("yes")
        env = {"PATH": f"{bin_}:/usr/bin:/bin", "XDG_CONFIG_HOME": str(self.dir / "config"),
               "XDG_STATE_HOME": str(self.dir / "state")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.units = self.dir / "config" / "systemd" / "user"

    def linger(self, value):
        (self.dir / "linger").write_text(value + "\n")

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = hb.main(list(args))
        return code, out.getvalue()

    def test_install_writes_a_timer_for_each_minute_and_starts_it(self):
        code, out = self.run_main("install")
        self.assertEqual(code, 0, out)
        timer = (self.units / "gamelab-heartbeat.timer").read_text()
        self.assertIn("OnCalendar=*-*-* *:*:30\n", timer)  # far from both ends of the minute it stands for
        self.assertIn("AccuracySec=1s", timer)  # the default of a minute would let two beats fall into one minute
        service = (self.units / "gamelab-heartbeat.service").read_text()
        self.assertIn("scripts/heartbeat.py", service)
        self.assertRegex(service, r"(?m)^ExecStart=.* beat$")
        self.assertIn("systemctl --user enable --now gamelab-heartbeat.timer", self.log.read_text())

    def test_install_says_when_the_timer_would_end_with_the_session(self):
        self.linger("no")
        code, out = self.run_main("install")
        self.assertEqual(code, 1)
        self.assertIn("loginctl enable-linger", out)

    def test_uninstall_removes_the_timer_and_keeps_the_record(self):
        self.run_main("install")
        hb.beat(hb.default_file(), T0, 1, A)
        self.assertEqual(self.run_main("uninstall")[0], 0)
        self.assertEqual(list(self.units.iterdir()), [])
        self.assertIn("systemctl --user disable --now gamelab-heartbeat.timer", self.log.read_text())
        self.assertTrue(hb.default_file().is_file())
        self.assertEqual(self.run_main("uninstall")[0], 0)

    def test_a_percent_sign_in_a_path_reaches_systemd_as_one(self):
        self.assertIn('"/a%%b/beats"', hb.unit_files(["/a%b/beats"])["gamelab-heartbeat.service"])

    def test_the_commands_read_the_kernel_s_files(self):
        (self.dir / "boot").write_text(B + "\n")
        (self.dir / "uptime").write_text("77.25 300.00\n")
        with mock.patch.object(hb, "BOOT_ID", self.dir / "boot"), mock.patch.object(hb, "UPTIME", self.dir / "uptime"):
            self.assertEqual(self.run_main("beat")[0], 0)
            self.assertIn(f" 77.25 {B} ", hb.default_file().read_text())
            code, out = self.run_main("report", "--hours", "1")
        self.assertEqual(code, 1, out)
        self.assertIn("minutes present: 0 of 60", out)


if __name__ == "__main__":
    unittest.main()
