"""OPT-68: `tools.push played`, the plan against a capture of the account's own play. The requests and replies are
hand-made objects, the plan file is a real `gamelab.push.plan_doc`; every id, square, uid and time is made up."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from gamelab import push as gp
from gamelab.paths import REPO_ROOT
from tools import accounts, played, push, winprob

UID, OTHER, LOGIN, ART = 770077, 880088, 5000, 30
HEROES = (301, 302, 303, 304, 305)
UNITS = [["hero", h, s, None] for h, s in zip(HEROES, (1, 2, 3, 4, 5))] + [
    ["sub", 401, 6, 301], ["pet", 501, 7, None], ["sub", 502, 8, None]]
ID = gp.ID_PREFIX + gp.lineup_id(UNITS, ART)
FIRST = 7001


class Key(NS):
    def WhichOneof(self, _):
        return next(iter(vars(self)))


def slot(kind, tid, square, sup):
    body = {"hero": lambda: Key(player=NS(hid=tid)), "pet": lambda: Key(campPet=NS(tid=tid)),
            "sub": lambda: Key(subordinate=NS(tid=tid, superior=Key(player=NS(hid=sup)) if sup else Key(campPet=NS())))}
    return NS(slotID=square, unitKey=body[kind]())


def start(stage, followed="win", units=UNITS, art=ART, fields=1, arg="stageID"):
    """A row of `winprob.read_rows`."""
    team = NS(slotUnits=[slot(*u) for u in units], fairies=[NS(fairyID=art)] if art is not None else [])
    return followed, False, (NS(), NS(arg=Key(**{arg: stage}), fields=[NS(self=team)] * fields))


def plan_doc():
    """Stages 1 to 3 with the lineup, 4 open."""
    inputs = dict.fromkeys(gp.INPUT_KEYS) | {"acct": "acct1", "login_ms": LOGIN}
    line = {"line": 1, "kind": "made up", "position": 1, "buff": None, "seeds": [7, 8], "held_out": [],
            "stages": [(FIRST + i, i + 1, "x") for i in range(4)],
            "segments": [gp.Segment(ID, FIRST, FIRST + 2), gp.Segment(gp.OPEN, FIRST + 3, FIRST + 3)]}
    return gp.plan_doc(inputs, [line], [{"id": ID, "units": UNITS, "artifact": ART}], [])


class Count(unittest.TestCase):
    def go(self, *rows):
        c = push.count_played(plan_doc(), push.start_rows(rows))
        return c["plan"], c["first"], c["other"], c["bare"]

    def test_the_plans_lineup_in_any_order_of_its_units(self):
        self.assertEqual(self.go(start(FIRST), start(FIRST + 1, units=UNITS[::-1])), (2, 2, 0, 0))

    def test_another_lineup_is_counted_apart(self):
        moved = [["hero", 301, 9, None], *UNITS[1:]]
        fewer = UNITS[:-1]
        for row in (start(FIRST, units=moved), start(FIRST, units=fewer), start(FIRST, art=31), start(FIRST, art=None),
                    start(FIRST, fields=2), start(FIRST, fields=0)):
            self.assertEqual(self.go(row), (0, 0, 1, 0))

    def test_artifact_0_is_none(self):
        self.assertEqual(push.same_team(UNITS, 0), push.same_team(UNITS, None))

    def test_no_end_and_a_refused_end_are_lost_tries(self):
        self.assertEqual(self.go(start(FIRST, "none"), start(FIRST + 1, "refused"), start(FIRST + 2)), (3, 1, 0, 0))

    def test_only_the_first_try_with_the_plans_lineup_counts(self):
        self.assertEqual(self.go(start(FIRST, "none"), start(FIRST, "win")), (1, 0, 0, 0))
        self.assertEqual(self.go(start(FIRST, "win"), start(FIRST, "none")), (1, 1, 0, 0))
        self.assertEqual(self.go(start(FIRST, "none", art=31), start(FIRST, "win")), (1, 1, 0, 0))

    def test_a_stage_without_a_lineup_in_the_plan(self):
        self.assertEqual(self.go(start(FIRST + 3)), (0, 0, 0, 1))

    def test_other_stages_other_modes_and_a_start_without_a_request_name_no_plan_stage(self):
        rows = push.start_rows([start(FIRST + 9), start(FIRST, arg="abyssID"), ("none", False, None)])
        self.assertEqual(push.count_played(plan_doc(), rows), Counter(starts=3))


class Command(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name).resolve()
        self.folder = self.root / "cap"
        self.folder.mkdir()
        self.uids, self.rows, self.ends_at, self.key = [UID], [start(FIRST)], LOGIN + 9, b"k"
        for p in (mock.patch.object(accounts, "resolve", lambda ap, acct: (acct, UID)),
                  mock.patch.object(accounts, "folder_uids", lambda *a: self.uids),
                  mock.patch.object(accounts, "segments", lambda *a: [NS(t1=None), NS(t1=self.ends_at)]),
                  mock.patch.object(played, "_pool_key", lambda: (object(), self.key)),
                  mock.patch.object(winprob, "read_rows", lambda *a: self.rows)):
            p.start()
            self.addCleanup(p.stop)
        push.write_plan(self.root / "push" / "acct1" / "plan.json", plan_doc())

    def go(self, folder=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = push.main(["played", "--acct", "acct1", "--out-dir", str(self.root / "push"),
                                str(folder or self.folder)])
            except SystemExit as e:
                rc = e.code
        text = out.getvalue() + err.getvalue()
        for secret in (UID, OTHER, FIRST, HEROES[0]):
            self.assertNotIn(str(secret), text)
        return rc, out.getvalue(), err.getvalue()

    def test_the_lines(self):
        self.rows.append(start(FIRST + 1, "none"))
        rc, out, _ = self.go()
        self.assertEqual((rc, out.splitlines()), (0, [
            "stage starts in the capture: 2; on stages of the plan: 2",
            "plan stages played with other lineups only: 0; on which the plan has no lineup: 0",
            "plan stages played with the plan's lineup: 2; won on the first try: 1 of 2"]))

    def test_nothing_played_is_a_result(self):
        self.rows.clear()
        rc, out, _ = self.go()
        self.assertEqual((rc, out.splitlines()[-1]),
                         (0, "plan stages played with the plan's lineup: 0; won on the first try: 0 of 0"))

    def test_a_capture_before_the_plans_login_says_so(self):
        self.assertNotIn("before the plan's login", self.go()[1])
        self.ends_at = LOGIN - 1
        rc, out, _ = self.go()
        self.assertEqual(rc, 0)
        self.assertIn("the capture ends before the plan's login", out)

    def test_another_account_is_refused(self):
        for uids in ([OTHER], [UID, OTHER]):
            self.uids = uids
            rc, out, err = self.go()
            self.assertEqual((rc, out), (13, ""))
            self.assertIn("another account than acct1", err)

    def test_no_account_evidence_key_or_plan_exits_1(self):
        self.uids = []
        self.assertEqual(self.go()[0], 1)
        self.uids, self.key = [UID], None
        self.assertIn("no request key", self.go()[2])
        (self.root / "push" / "acct1" / "plan.json").write_text(json.dumps({}), encoding="utf-8")
        rc, _, err = self.go()
        self.assertEqual(rc, 1)
        self.assertIn("no valid plan file", err)

    def test_a_folder_that_is_missing_or_in_the_repository_exits_2(self):
        for folder in (self.root / "gone", Path(REPO_ROOT) / "tests"):
            self.assertEqual(self.go(folder)[0], 2)


class RealData(unittest.TestCase):
    """The request's fields as the schema has them, on the captures of the work folder."""

    def test_every_start_with_a_request_names_its_stage_and_units(self):
        from tools import capture_coverage
        root = capture_coverage.main_work() / "captures" / "streams"
        if not root.is_dir():
            self.skipTest("no captures in the work folder")
        try:
            pool, key = played._pool_key()
        except OSError as e:
            self.skipTest(f"no pack: {type(e).__name__}")
        if key is None:
            self.skipTest("no request key in the work folder")
        rows = [r for d in sorted(root.iterdir()) if d.is_dir()
                for r in winprob.read_rows(sorted(d.glob("*_dn.bin")), pool, key) if r[2]]
        if not rows:
            self.skipTest("no stage start in the captures")
        for _, stage, units, artifact in push.start_rows(rows):
            self.assertIsInstance(stage, int)
            self.assertTrue(gp.lineup_id(units, artifact))  # no unit of a kind the plan does not know


if __name__ == "__main__":
    unittest.main()
