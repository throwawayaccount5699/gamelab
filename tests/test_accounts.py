"""ENV-2 step 1: the account registry and `pick`. Synthetic folders and made-up uids only."""

import json
import tempfile
import unittest
from pathlib import Path

from gamelab import accounts
from gamelab.accounts import AccountError

U1, U2, U3 = 11111111, 22222222, 33333333


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def put(self, name, data):
        (self.dir / name).write_bytes(data if isinstance(data, bytes) else data.encode())


class LoadTests(Base):
    def test_no_folder(self):
        self.assertEqual(accounts.load(self.dir / "missing"), {})

    def test_forms_parse(self):
        self.put("acct1.uid", f"{U1}\n")
        self.put("acct2.uid", f"{U2}\r\n")
        self.put("acct3.uid", f"  {U3}  ")
        self.assertEqual(accounts.load(self.dir), {"acct1": U1, "acct2": U2, "acct3": U3})

    def test_bad_content_names_file_not_content(self):
        bad = ["", "abc", "0", "-5555555555", "+5555555555", "1234 5678", str(2**63)]
        for i, text in enumerate(bad):
            with self.subTest(text=text):
                for p in self.dir.iterdir():
                    p.unlink()
                self.put("acct1.uid", text)
                with self.assertRaises(AccountError) as cm:
                    accounts.load(self.dir)
                self.assertIn("acct1.uid", str(cm.exception))
                if text.strip():
                    self.assertNotIn(text.strip(), str(cm.exception))

    def test_max_accepted(self):
        self.put("acct1.uid", str(2**63 - 1))
        self.assertEqual(accounts.load(self.dir), {"acct1": 2**63 - 1})

    def test_bad_names(self):
        for name in ["a.uid", "Acct1.uid", "1abc.uid", "acct_1.uid", "a" * 17 + ".uid",
                     "newest.uid", "login.uid", "template.uid", "auto.uid", "none.uid", "all.uid"]:
            with self.subTest(name=name):
                for p in self.dir.iterdir():
                    p.unlink()
                self.put(name, str(U1))
                with self.assertRaises(AccountError):
                    accounts.load(self.dir)

    def test_name_length_limits_ok(self):
        self.put("ab.uid", str(U1))
        self.put("a" + "b" * 15 + ".uid", str(U2))
        self.assertEqual(len(accounts.load(self.dir)), 2)

    def test_same_uid_twice(self):
        self.put("acct1.uid", str(U1))
        self.put("acct2.uid", str(U1))
        with self.assertRaises(AccountError) as cm:
            accounts.load(self.dir)
        self.assertIn("acct1.uid", str(cm.exception))
        self.assertIn("acct2.uid", str(cm.exception))

    def test_directory_named_uid(self):
        (self.dir / "acct1.uid").mkdir()
        with self.assertRaises(AccountError):
            accounts.load(self.dir)

    def test_other_files_ignored(self):
        self.put("acct1.uid", str(U1))
        self.put("account2.txt", "garbage that is not a uid")
        self.put("notes", "x")
        self.put("accounts.json", "{}")
        self.assertEqual(accounts.load(self.dir), {"acct1": U1})


class SettingsTests(Base):
    def setUp(self):
        super().setUp()
        self.put("acct1.uid", str(U1))
        self.put("acct2.uid", str(U2))

    def doc(self, obj):
        self.put("accounts.json", obj if isinstance(obj, str) else json.dumps(obj))

    def test_absent(self):
        self.assertEqual(accounts.settings(self.dir), {})

    def test_valid(self):
        d = {"acct1": {"serial": "127.0.0.1:16384", "unlabelled": True}, "acct2": {"serial": "127.0.0.1:16416"}}
        self.doc(d)
        self.assertEqual(accounts.settings(self.dir), d)

    def test_an_emulators_own_name_is_a_serial(self):
        for serial in ("emulator-5554", "emulator-5682"):
            self.doc({"acct1": {"serial": serial}})
            self.assertEqual(accounts.settings(self.dir), {"acct1": {"serial": serial}})
        for serial in ("emulator-5555", "emulator-5552", "emulator-5684", "emulator-05554", "emulator-", "emulator-5554 ",
                       "emulator-5554\n", "Emulator-5554", "xemulator-5554", "emulator-\u0665\u0665\u0665\u0664"):
            with self.subTest(serial=serial), self.assertRaisesRegex(AccountError, "emulator-N"):
                self.doc({"acct1": {"serial": serial}})
                accounts.settings(self.dir)

    def test_errors(self):
        bad = [
            "{not json",
            [],
            {"acct9": {}},
            {"acct1": {"colour": 1}},
            {"acct1": []},
            {"acct1": {"serial": "127.0.0.1"}},
            {"acct1": {"serial": "127.0.0.1:99999"}},
            {"acct1": {"serial": "127.0.0.1:0"}},
            {"acct1": {"serial": 5}},
            {"acct1": {"unlabelled": "yes"}},
            {"acct1": {"unlabelled": True}, "acct2": {"unlabelled": True}},
        ]
        for obj in bad:
            with self.subTest(obj=obj):
                self.doc(obj)
                with self.assertRaises(AccountError):
                    accounts.settings(self.dir)


class PickTests(unittest.TestCase):
    table = {"acct1": U1, "acct2": U2}

    def test_both(self):
        with self.assertRaises(AccountError):
            accounts.pick(self.table, [], acct="acct1", uid=U1)

    def test_unknown_name_lists_registered(self):
        with self.assertRaises(AccountError) as cm:
            accounts.pick(self.table, [], acct="acct9")
        self.assertIn("acct1, acct2", str(cm.exception))
        with self.assertRaises(AccountError) as cm:
            accounts.pick({}, [], acct="acct9")
        self.assertIn("none is registered", str(cm.exception))

    def test_name_ignores_seen(self):
        self.assertEqual(accounts.pick(self.table, [U2, U3], acct="acct1"), U1)

    def test_uid_as_given(self):
        self.assertEqual(accounts.pick(self.table, [U2], uid=U3), U3)

    def test_nothing_chosen(self):
        self.assertIsNone(accounts.pick(self.table, []))
        self.assertEqual(accounts.pick({}, [U3, U3]), U3)

    def test_ambiguous_names_registered_counts_rest(self):
        with self.assertRaises(AccountError) as cm:
            accounts.pick(self.table, [U1, U3, U2, U1])
        msg = str(cm.exception)
        self.assertIn("acct1, acct2", msg)
        self.assertIn("1 unregistered", msg)
        for u in (U1, U2, U3):
            self.assertNotIn(str(u), msg)

    def test_ambiguous_without_registry(self):
        with self.assertRaises(AccountError) as cm:
            accounts.pick({}, [U1, U2])
        self.assertIn("2 unregistered", str(cm.exception))


class HelperTests(unittest.TestCase):
    def test_labels(self):
        t = {"acct1": U1}
        self.assertEqual(accounts.name_of(t, U1), "acct1")
        self.assertIsNone(accounts.name_of(t, U2))
        self.assertEqual(accounts.label(t, U1), "acct1")
        self.assertEqual(accounts.label(t, U2), "an unregistered account")

    def test_result_is_of(self):
        self.assertTrue(accounts.result_is_of({"uid": U1}, U1, None))
        self.assertFalse(accounts.result_is_of({"uid": U2}, U1, None))
        self.assertFalse(accounts.result_is_of({"uid": U2}, U1, U1))
        for rec in ({}, None, {"uid": 0}):
            self.assertTrue(accounts.result_is_of(rec, U1, None))
            self.assertTrue(accounts.result_is_of(rec, U1, U1))
            self.assertFalse(accounts.result_is_of(rec, U2, U1))


if __name__ == "__main__":
    unittest.main()


class RequireAdoptedTests(unittest.TestCase):
    """Review fix 1: nothing reads or writes a per-account area while the one-account layout is not moved."""

    def work(self, share=(), frontier=(), modes=()):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        w = Path(t.name)
        for n in share:
            (w / "share" / n).mkdir(parents=True)
        for n in frontier:
            (w / "frontier").mkdir(exist_ok=True)
            (w / "frontier" / n).write_text("x")
        for n in modes:
            (w / "modes").mkdir(exist_ok=True)
            (w / "modes" / n).write_text("x")
        return w

    def test_a_flat_layout_with_a_registry_is_refused_naming_adopt(self):
        for kw in ({"share": ["123"]}, {"frontier": ["report.json"]}, {"modes": ["dura-1.json"]}):
            with self.assertRaises(AccountError) as c:
                accounts.require_adopted(self.work(**kw), {"acct1": 11})
            self.assertIn("tools.accounts adopt", str(c.exception))
            self.assertNotIn("11", str(c.exception).replace("tools.accounts", ""))

    def test_an_adopted_or_empty_layout_and_no_registry_pass(self):
        w = self.work()
        accounts.require_adopted(w, {"acct1": 11})
        (w / "share" / "acct1" / "5").mkdir(parents=True)  # the account's own folder
        (w / "frontier" / "acct1").mkdir(parents=True)
        (w / "modes" / "state").mkdir(parents=True)  # sessions stay flat
        accounts.require_adopted(w, {"acct1": 11})
        accounts.require_adopted(self.work(share=["123"]), {})  # no registry: nothing to move
