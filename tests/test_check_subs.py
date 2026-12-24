"""OPT-58 step 3: `tools.check_subs` on synthetic data (no game files, no account registry)."""
import contextlib
import io
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from tools import accounts, check_subs, lineup

CONFIG = {40: (903, 904), 30: (902,), 20: (901,)}


class Verdict(unittest.TestCase):
    def test_every_verdict(self):
        field = [(40, 8), (903, 13), (904, 12), (904, 11), (901, 6), (30, 10)]
        self.assertEqual(check_subs.verdict(903, 13, field), "ok")
        self.assertEqual(check_subs.verdict(901, 7, field), "moved")
        self.assertEqual(check_subs.verdict(902, 9, field), "missing")
        self.assertEqual(check_subs.verdict(904, 12, field), "twice")

    def test_a_unit_of_another_tid_on_the_square_is_missing(self):
        self.assertEqual(check_subs.verdict(902, 9, [(901, 9), (30, 8)]), "missing")


class Pieces(unittest.TestCase):
    def test_team_lists_the_hero_once(self):
        self.assertEqual(check_subs.team_of(40, [1, 40, 3, 4, 5], 5), [40, 1, 3, 4, 5])
        self.assertEqual(check_subs.team_of(9, [1, 2, 3, 4, 5], 5), [9, 1, 2, 3, 4])

    def test_squares_are_the_highest_free_descending(self):
        tmpl = {"hero_slots": [8, 10, 4, 5, 12], "pet_start": (13, 7),
                "subs": {40: [{"slotID": 1}, {"slotID": 2}]}}
        self.assertEqual(check_subs.request_squares(tmpl, [40, 1]), [8, 10, 12, 11])
        with self.assertRaises(ValueError):
            check_subs.request_squares(dict(tmpl, hero_slots=list(range(1, 13)), subs={40: [{}, {}]}), [40] + list(range(11)))


def tpl_self():
    return {"slotUnits": [{"slotID": s, "unitKey": {"player": {"uid": 7, "hid": h}}}
                          for s, h in zip((8, 10, 4, 5, 12), (1, 40, 3, 4, 5))]}


class Main(unittest.TestCase):
    def run_main(self, argv, rows=((40, 2), (905, 1)), roster=(40, 1, 3), stage_exit=None):
        played = []

        def on_field(dirs, stage, team, uid=None, slots=None, seeds=1):
            tmpl = lineup.template_team(tpl_self(), False)
            lineup.add_config_subs(tmpl, None, team)
            played.append(team)
            field = list(zip(team, slots))
            field += [(u["unitKey"]["subordinate"]["tid"], s)
                      for s, (_, u) in zip(slots[len(team):], lineup.sub_units(tmpl, team))]
            return [(t, s, 0, 0, False, "") for t, s in field], None

        def stage_rows(ids, lua=None):
            if stage_exit:
                raise SystemExit(stage_exit)
            return {ids[0]: (1, 2, "l", "n")}
        acc = {"up": NS(fields={0: NS(self=object())}), "user": NS(heroes=[NS(tid=t) for t in roster])}
        out, err = io.StringIO(), io.StringIO()
        from gamelab.sim import host
        with mock.patch.object(accounts, "resolve", return_value=("acct1", 7)), \
                mock.patch.object(accounts, "read_account", return_value=acc), \
                mock.patch.object(host, "pool"), mock.patch.object(host, "new_runtime"), mock.patch.object(host, "load"), \
                mock.patch.object(host, "lua_shape", return_value=tpl_self()), \
                mock.patch.object(lineup, "stage_rows", stage_rows), \
                mock.patch.object(lineup, "use_camp_pet", return_value=False), \
                mock.patch.object(lineup, "subordinate_tids", return_value=lambda h: CONFIG.get(h, ())), \
                mock.patch.object(check_subs, "unit_rows", return_value=(500, list(rows))), \
                mock.patch("tools.share_image.units_on_field", on_field), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_subs.main(argv)
        return code, out.getvalue(), err.getvalue(), played

    def test_counts_and_only_roster_heroes_are_played(self):
        code, out, err, played = self.run_main(["x", "--stage", "5", "--acct", "acct1"])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(played), 1)  # 905 is counted, not played
        self.assertEqual(played[0].count(40), 1)  # in the template's own team: listed once
        self.assertIn("Unit rows with subordinates: 2 of 500; with two or more: 1", out)
        self.assertIn("heroes with subordinates on the roster: 1", out)
        self.assertIn("subordinate units on the square the request gave: 2 of 2", out)

    def test_a_unit_off_its_square_exits_1(self):
        with mock.patch.object(check_subs, "verdict", return_value="moved"):
            code, out, _, _ = self.run_main(["x", "--stage", "5", "--acct", "acct1"])
        self.assertEqual(code, 1)
        self.assertIn("subordinate units on the square the request gave: 0 of 2", out)

    def test_no_roster_hero_with_a_subordinate_exits_2(self):  # OPT-58 review
        code, out, err, played = self.run_main(["x", "--stage", "5", "--acct", "acct1"], rows=((905, 1),))
        self.assertEqual((code, played), (2, []))
        self.assertIn("no roster hero", err)

    def test_no_free_square_exits_2_without_a_traceback(self):  # OPT-58 review
        with mock.patch.object(lineup, "add_config_subs", side_effect=ValueError("no free square of 1-13 for hero 40")):
            code, _, err, played = self.run_main(["x", "--stage", "5", "--acct", "acct1"])
        self.assertEqual((code, played), (2, []))
        self.assertIn("no free square", err)

    def test_no_acct_exits_2(self):
        err = io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
            check_subs.main(["x", "--stage", "5"])
        self.assertEqual(cm.exception.code, 2)

    def test_unknown_stage_exits_2_naming_it(self):
        code, out, err, _ = self.run_main(["x", "--stage", "9", "--acct", "acct1"], stage_exit="stage 9 is not in the Stage config")
        self.assertEqual(code, 2)
        self.assertIn("stage 9", err)


if __name__ == "__main__":
    unittest.main()
