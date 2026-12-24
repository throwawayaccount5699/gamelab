"""ENV-2 step 10: `--acct` on the frozen files (`tools.lineup`, `share_image`, `records transfer`), run through the tools
themselves. Synthetic folders and made-up uids; the registry is a temporary work folder, never this machine's."""
import contextlib
import io
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.server import codec
from gamelab.sim import host
from tools import accounts, lineup, records, share_image

U1, U2 = 41414141, 52525252


def login(uid):
    return SimpleNamespace(uid=uid)


class Work(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)})
        env.start()
        self.addCleanup(env.stop)
        (self.work / "keys").mkdir()

    def register(self, **names):
        for name, uid in names.items():
            (self.work / "keys" / f"{name}.uid").write_text(f"{uid}\n")


class LineupMain(Work):
    """`lineup.main` up to the account read: the captures are faked, the refusal is the real one."""

    def run_main(self, *argv, logins=((100, 1, "a", U1), (300, 2, "b", U2))):
        scanned = ([(ms, n, d, login(u)) for ms, n, d, u in logins],
                   [(ms - 10, 50 + n, d, u, "up", "data") for ms, n, d, u in logins], Counter())
        err = io.StringIO()
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool"), \
                mock.patch.object(codec, "request_key", return_value=b"k"), \
                mock.patch.object(lineup, "scan_captures", return_value=scanned), \
                mock.patch.object(lineup, "account_folders", return_value=[]), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                lineup.main(["caps", "--stage", "1", "--plan", *argv])
            except SystemExit as e:
                return e.code, err.getvalue()
        return None, err.getvalue()

    def test_two_accounts_and_no_choice_exit_2_naming_the_accounts_not_a_uid(self):
        self.register(acct1=U1, acct2=U2)
        code, err = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("acct1, acct2", err)
        self.assertNotIn("need a login reply", err)
        self.assertNotIn(str(U1) + str(U2), err)
        for u in (U1, U2):
            self.assertNotIn(str(u), err)

    def test_a_named_account_with_no_login_exits_2_naming_the_account(self):
        self.register(acct1=U1, acct2=U2)
        code, err = self.run_main("--acct", "acct2", logins=((100, 1, "a", U1),))
        self.assertEqual(code, 2)
        self.assertIn("acct2", err)
        self.assertNotIn(str(U2), err)

    def test_an_unknown_account_exits_2(self):
        self.register(acct1=U1)
        code, err = self.run_main("--acct", "acct9")
        self.assertEqual(code, 2)
        self.assertIn("acct9", err)

    def test_main_reads_the_account_through_the_wrapper_with_the_name(self):
        with mock.patch.object(accounts, "read_account", side_effect=ValueError("stop")) as m:
            code, _ = self.run_main("--acct", "acct1")
        self.assertEqual((m.call_args.kwargs["acct"], m.call_args.kwargs["uid"]), ("acct1", None))
        self.assertIn("stop", str(code))  # any other ValueError keeps its message and exit 1

    def test_a_named_account_is_read_with_its_note_uid_free(self):
        self.register(acct1=U1, acct2=U2)
        scanned = ([(100, 1, "a", login(U1)), (300, 2, "b", login(U2))],
                   [(90, 51, "a", U1, "up", "data"), (290, 52, "b", U2, "up2", "data2")], Counter())
        with mock.patch.object(lineup, "scan_captures", return_value=scanned), \
                mock.patch.object(lineup, "account_folders", return_value=[]):
            acc = accounts.read_account(["caps"], None, None, acct="acct1")
        self.assertEqual((acc["uid"], acc["name"], acc["up"]), (U1, "acct1", "up"))
        self.assertEqual(acc["note"], "account acct1; 1 templates of other accounts not used")

    def test_acct_with_uid_and_bad_names_exit_2(self):
        for argv in (["--acct", "acct1", "--uid", "5"], ["--acct", "a1", "--acct", "a2"], ["--acct", ""],
                     ["--acct", "ACCT1"], ["--acct", "12345678"]):
            with self.subTest(argv=argv):
                code, _ = self.run_main(*argv)
                self.assertEqual(code, 2)

    def test_account_newest_login_template_are_unchanged(self):
        import argparse
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)
        for how in ("newest", "login", "template"):
            self.assertEqual(ap.parse_args(["--account", how, "--acct", "acct1"]).account, how)
        self.assertEqual(ap.parse_args([]).account, "newest")
        self.assertIsNone(ap.parse_args([]).acct)

    def test_print_account_names_the_account(self):
        out = io.StringIO()
        acc = {"uid": U1, "name": "acct1", "login_ms": 0, "login_capture": "c", "template_ms": 0,
               "template_capture": "c", "parts": {}}
        with contextlib.redirect_stdout(out):
            lineup.print_account(acc, "account acct1")
        self.assertEqual(out.getvalue().splitlines()[0].split(" (")[0], "account acct1; login no time")
        self.assertNotIn(str(U1), out.getvalue())

    def test_acct_is_not_a_result_option(self):
        self.assertNotIn("acct", lineup.RESULT_OPTIONS)
        self.assertNotIn("--acct", [o for o, _ in lineup.RUN_OPTIONS])


class ShareImageMain(Work):
    def run_main(self, *argv, logins=((100, 1, "a", U1), (300, 2, "b", U2))):
        seen = {}

        def render(captures, stage, team, out, *a, **k):
            seen.update(out=out, uid=a[5] if len(a) > 5 else None)
            return {"units": []}, [(1, 1, 0)], None, [], Path("art"), "none", {}
        scanned = ([(ms, n, d, login(u)) for ms, n, d, u in logins],
                   [(ms - 10, 50 + n, d, u, "up", "data") for ms, n, d, u in logins], Counter())
        err = io.StringIO()
        with mock.patch.object(share_image, "render", render), mock.patch.object(host, "available", return_value=True), \
                mock.patch.object(host, "pool"), mock.patch.object(codec, "request_key", return_value=b"k"), \
                mock.patch.object(lineup, "scan_captures", return_value=scanned), \
                mock.patch.object(lineup, "account_folders", return_value=[]), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                share_image.main(["caps", "--stage", "7", "--team", "1,2", "--history", "off", *argv])
            except SystemExit as e:
                return e.code, seen, err.getvalue()
        return 0, seen, err.getvalue()

    def test_acct_and_uid_together_exit_2(self):
        self.register(acct1=U1)
        self.assertEqual(self.run_main("--acct", "acct1", "--uid", "5")[0], 2)

    def test_default_output_is_under_the_accounts_share_folder(self):
        self.register(acct1=U1, acct2=U2)
        _, seen, _ = self.run_main("--acct", "acct2")
        self.assertEqual(seen["out"].parent, self.work / "share" / "acct2")
        self.assertEqual(seen["uid"], U2)

    def test_output_follows_the_account_read_uid_and_auto_picked(self):
        self.register(acct1=U1, acct2=U2)
        self.assertEqual(self.run_main("--uid", str(U1))[1]["out"].parent, self.work / "share" / "acct1")
        (self.work / "keys" / "acct2.uid").unlink()
        one = ((100, 1, "a", U1),)
        self.assertEqual(self.run_main(logins=one)[1]["out"].parent, self.work / "share" / "acct1")

    def test_no_registry_keeps_the_old_root(self):
        one = ((100, 1, "a", U1),)
        self.assertEqual(self.run_main(logins=one)[1]["out"].parent, self.work / "share")

    def test_unregistered_account_with_a_registry_exits_2(self):
        self.register(acct1=U1)
        code, seen, err = self.run_main(logins=((100, 1, "a", U2),))
        self.assertEqual((code, seen), (2, {}))
        self.assertIn("not registered", err)
        self.assertNotIn(str(U2), err)

    def test_two_accounts_and_no_choice_exit_2(self):
        self.register(acct1=U1, acct2=U2)
        code, _, err = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("acct1, acct2", err)

    def test_out_wins_and_reads_nothing_first(self):
        self.register(acct1=U1, acct2=U2)
        _, seen, _ = self.run_main("--out", "x.png", "--acct", "acct1")
        self.assertEqual(seen["out"], Path("x.png"))

    def test_unknown_account_exits_2(self):
        self.register(acct1=U1)
        self.assertEqual(self.run_main("--acct", "acct9")[0], 2)


class RecordsTransfer(Work):
    def test_acct_and_uid_together_exit_2(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            records.main(["transfer", "--acct", "acct1", "--uid", "5"])
        self.assertEqual(cm.exception.code, 2)

    def test_account_refusals_exit_2(self):
        self.register(acct1=U1)
        args = SimpleNamespace(captures=[Path("c")], acct="acct9", uid=None, account_from=None, account="newest",
                               buff_date="auto", seeds=1, ults="backstage")
        scanned = ([(100, 1, "a", login(U1))], [], Counter())
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool"), \
                mock.patch.object(codec, "request_key", return_value=b"k"), \
                mock.patch.object(lineup, "scan_captures", return_value=scanned), \
                mock.patch.object(lineup, "account_folders", return_value=[]), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            records._setup(args)
        self.assertEqual(cm.exception.code, 2)

    def test_setup_reads_through_the_wrapper_with_the_name(self):
        args = SimpleNamespace(captures=[Path("c")], acct="acct1", uid=None, account_from=None, account="newest",
                               buff_date="auto", seeds=1, ults="backstage")
        with mock.patch.object(host, "available", return_value=True), mock.patch.object(host, "pool"), \
                mock.patch.object(codec, "request_key", return_value=b"k"), \
                mock.patch.object(accounts, "read_account", side_effect=ValueError("stop")) as m, \
                self.assertRaises(SystemExit) as cm:
            records._setup(args)
        self.assertEqual((m.call_args.kwargs["acct"], m.call_args.kwargs["uid"]), ("acct1", None))
        self.assertIn("stop", str(cm.exception))


class Audit(unittest.TestCase):
    def test_every_account_read_goes_through_the_resolver(self):
        done, total, frozen = accounts.audit()
        self.assertEqual((done, frozen), (total, 0))
        self.assertEqual(accounts.FROZEN, ())


if __name__ == "__main__":
    unittest.main()
