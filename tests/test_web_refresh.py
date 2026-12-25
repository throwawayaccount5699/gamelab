"""SRV-19: the day sheet in the chain of `gamelab.web.refresh`, on a made-up work folder with fake children and a fake clock.

The roster and account children have their tests in tests/test_web_modes.py (`Refresh`), whose fixture this one extends."""
import datetime
import json
import os
import threading
import unittest

from gamelab.web import refresh
from tests import test_web_modes as base
from tools import today

DAY = 86400
DAY0 = 20000 * DAY  # 2024-10-04 00:00 UTC


class Sheet(unittest.TestCase):
    material, roster, ask = base.Refresh.material, base.Refresh.roster, base.Refresh.ask

    def setUp(self):
        base.Refresh.setUp(self)
        self.now = float(DAY0 + 10 * 3600)
        self.today = self.work / "today"
        self.today.mkdir()
        self.sheet_exit, self.timeouts, self.writes = 0, [], True

    def fake(self, argv, timeout):
        if argv[3] != "sheet":
            return base.Refresh.fake(self, argv, timeout)
        self.argvs.append(argv)
        self.calls.append("sheet")
        self.timeouts.append(timeout)
        if self.writes and not self.sheet_exit:
            self.sheet(argv[argv.index("--acct") + 1])
        return self.sheet_exit, "today: /some/path 123456" if self.sheet_exit else ""

    def sheet(self, account="a1", days=0):
        """A sheet made `days` days from now, with as many days as the command writes without `--days`."""
        count = today.build_parser().parse_args(["sheet"]).days
        dates = [datetime.datetime.fromtimestamp(self.now + (days + k) * DAY, datetime.timezone.utc).date().isoformat() for k in range(count)]
        (self.today / f"{account}-sheet.json").write_text(json.dumps({"rows": [{"mode": "dura", "date": d} for d in dates]}), encoding="utf-8")

    def make(self, run=None, **kw):
        return refresh.Refresher(self.work, run=run or self.fake, cache_seconds=0, clock=lambda: self.now, log=self.log.append,
                                 python="py", **{"today_root": self.today, **kw})

    def test_a_new_login_makes_the_sheet_last(self):
        self.roster(5000)
        self.material(600)
        self.sheet()
        ref = self.make()
        self.assertEqual(self.ask(ref, cache_login=500)["state"], "running")
        self.assertEqual(self.calls, ["roster", "account", "sheet"])
        self.assertEqual((self.argvs[-1], self.timeouts), (["py", "-m", "tools.today", "sheet", "--acct", "a1"], [600]))
        self.assertEqual(self.ask(ref, cache_login=1000)["state"], "idle")

    def test_a_missing_sheet_or_one_without_today_starts_a_try_of_its_own(self):
        self.roster(5000, login=1000)
        ref = self.make()
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet"])
        self.now += 1000
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet"])  # it holds today
        self.now += DAY
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet"] * 2)
        self.now += 1000
        (self.today / "a1-sheet.json").write_text('{"rows": [', encoding="utf-8")
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet"] * 3)

    def test_yesterdays_sheet_with_a_row_for_today_is_made_again(self):
        self.roster(5000, login=1000)
        self.sheet()
        ref = self.make()
        self.now = float(DAY0 + DAY - 1)
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, [])
        self.now = float(DAY0 + DAY)
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet"])
        self.now += 1000
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet"])

    def test_a_new_live_session_starts_a_try(self):
        self.roster(5000)
        self.sheet()
        live = self.work / "snapshot" / "streams" / "fetch-a"
        live.mkdir(parents=True)
        (live / "x_dn.bin").write_bytes(b"")
        os.utime(live / "x_dn.bin", (self.now - 600, self.now - 600))
        self.ask(self.make(), cache_login=500)
        self.assertEqual(self.calls, ["roster", "account", "sheet"])
        self.assertIn(str(live), self.argvs[1][self.argvs[1].index("--account-from"):])

    def test_at_most_one_try_per_gap(self):
        self.roster(5000, login=1000)
        self.writes = False
        ref = self.make()
        for step, tries in ((0, 1), (refresh.MIN_GAP - 1, 1), (1, 2), (1, 2)):
            self.now += step
            self.ask(ref, cache_login=1000)
            self.assertEqual(len(self.calls), tries, step)

    def test_not_while_a_capture_records(self):
        self.roster(5000, login=1000)
        self.material(refresh.QUIET - 1)
        ref = self.make()
        self.assertEqual(self.ask(ref, cache_login=1000)["state"], "idle")
        self.assertEqual(self.calls, [])

    def test_a_failure_is_logged_keeps_the_old_file_and_waits_for_newer_material_or_a_new_day(self):
        self.roster(5000, login=1000)
        self.sheet(days=-1)
        old = (self.today / "a1-sheet.json").read_bytes()
        self.sheet_exit = 1
        ref = self.make()
        self.ask(ref, cache_login=1000)
        self.now += 5000
        for _ in range(3):
            self.assertEqual(self.ask(ref, cache_login=1000), {"state": "idle", "error": None})  # the page says nothing of it
        self.assertEqual((self.calls, (self.today / "a1-sheet.json").read_bytes()), (["sheet"], old))
        self.assertEqual(self.log, ["refresh a1: sheet child exit 1: today: /some/path 123456"])
        self.material(200)
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet", "roster", "sheet"])
        self.now += DAY
        self.sheet_exit = 0
        self.ask(ref, cache_login=1000)
        self.assertEqual(self.calls, ["sheet", "roster", "sheet", "sheet"])
        self.assertIsNone(ref.state("a1")["sheet_failed"])

    def test_a_failed_roster_child_makes_no_sheet_and_stays_told(self):
        self.roster(5000)
        self.material(600)
        self.outcome = (2, "web: no login of the account")
        ref = self.make()
        self.ask(ref, cache_login=500)
        self.assertEqual(self.calls, ["roster"])
        self.now += 5000
        self.ask(ref, cache_login=500)  # the sheet is missing: a try of its own
        self.assertEqual(self.calls, ["roster", "sheet"])
        got = self.ask(ref, cache_login=500)
        self.assertEqual((got["state"], "no login of this account" in got["error"]), ("failed", True))

    def test_a_failed_account_child_does_not_stop_the_sheet(self):
        self.roster(5000)
        self.material(600)

        def run(argv, timeout):
            code, line = self.fake(argv, timeout)
            return (1, "x") if argv[3] == "account" else (code, line)
        ref = self.make(run)
        self.ask(ref, cache_login=500)
        self.assertEqual(self.calls, ["roster", "account", "sheet"])
        self.assertEqual(self.ask(ref, cache_login=500)["state"], "failed")

    def test_a_server_stopped_mid_try_makes_the_sheet_again(self):
        self.roster(5000, login=1000)
        (self.work / "modes" / "state" / "refresh-a1.json").write_text(
            json.dumps({"stamp": self.now - 5000, "started": self.now - 1, "status": "running"}), encoding="utf-8")
        self.ask(self.make(), cache_login=1000)
        self.assertEqual(self.calls, ["sheet"])  # no gap to wait for

    def test_two_accounts_one_chain_at_a_time(self):
        self.roster(5000, login=1000)
        go, begun = threading.Event(), threading.Event()

        def slow(argv, timeout):
            begun.set()
            go.wait(10)
            return self.fake(argv, timeout)
        ref = self.make(slow)
        self.assertEqual(ref.status("a1", "a1", 1000)["state"], "running")
        self.assertTrue(begun.wait(10))
        self.assertEqual(ref.status("b2", "a1", 1000)["state"], "running")  # a1's: b2 starts nothing
        go.set()
        ref.join()
        self.assertEqual([a[-1] for a in self.argvs], ["a1"])
        ref.status("b2", "a1", 1000)
        ref.join()
        self.assertEqual([a[-1] for a in self.argvs], ["a1", "b2"])

    def test_without_a_folder_no_sheet_is_made(self):
        self.roster(5000)
        self.material(600)
        self.ask(self.make(today_root=None), cache_login=500)
        self.assertEqual(self.calls, ["roster", "account"])

    def test_the_children_get_one_environment(self):
        """The server binds the environment to `run` once (tools/web.py `serve`), so every child gets it."""
        import functools
        seen = []

        def child(argv, timeout, env=None):
            seen.append((argv[3], env))
            return self.fake(argv, timeout)
        self.roster(5000)
        self.material(600)
        env = {"PATH": os.environ.get("PATH", "")}
        self.ask(self.make(functools.partial(child, env=env)), cache_login=500)
        self.assertEqual(seen, [("roster", env), ("account", env), ("sheet", env)])


if __name__ == "__main__":
    unittest.main()
