"""tools.check_cooldowns --influence (LD-15 step 2): the option's parsing and the forced row, on hand-built stand-ins;
the real run (skips without WORK/igame) forces the largest `RedInfluenceParam` row and counts "N of N, 0 differ"."""
import contextlib
import io
import unittest
from unittest import mock

from gamelab.sim import host
from tools import check_cooldowns as cc


class Option(unittest.TestCase):
    def test_bad_values_exit_2(self):
        for bad in ("0", "-3", "abc", ""):
            with self.subTest(bad=bad), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as e:
                    cc.main(["--influence", bad])
                self.assertEqual(e.exception.code, 2)

    def test_values_parse(self):
        self.assertEqual((cc.influence_id("max"), cc.influence_id("7")), ("max", 7))

    def test_with_influence_sets_the_field_and_returns_the_same_object(self):
        msg = {"data": {"influenceID": 0, "seed": 1}}
        self.assertIs(cc.with_influence(msg, 20), msg)
        self.assertEqual(msg["data"]["influenceID"], 20)

    def test_max_with_no_table_is_a_named_error(self):
        err = io.StringIO()
        with mock.patch.object(cc, "runtime", return_value=object()), mock.patch.object(cc, "max_influence", return_value=None), \
                contextlib.redirect_stderr(err):
            self.assertEqual(cc.main(["--influence", "max"]), 1)
        self.assertIn("RedInfluenceParam", err.getvalue())


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    def run_main(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cc.main(["--every", "400", "--seeds", "1", *extra])
        return rc, out.getvalue().splitlines()

    def test_max_changes_some_starts_and_nothing_differs(self):
        rc, lines = self.run_main("--influence", "max")
        self.assertEqual(rc, 0)
        self.assertEqual(lines[0], "influenceID forced on every battle (--influence)")
        self.assertIn("(0 failed)", lines[1])
        start = next(x for x in lines if x.startswith("Skill:Start"))
        self.assertIn("(0 differ,", start)
        self.assertGreater(int(start.rsplit(", ", 1)[1].split()[0]), 0)

    def test_a_number_that_is_no_row_is_a_one_line_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, lines = self.run_main("--influence", "99999")
        self.assertEqual((rc, lines), (1, []))
        self.assertEqual(err.getvalue().splitlines(), ["--influence: row 99999 is not in RedInfluenceParam"])


if __name__ == "__main__":
    unittest.main()
