"""ENV-4 part 2, step P2-2: `tools.show` on made-up result files and a hand-made site cache (invented ids and names)."""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import show

HEROES = {9101: ("Hero A", 91, [9201]), 9102: ("Hero B", 92, [9202, 9203]), 9103: ("Hero C", 91, []),
          9104: ("Hero D", 92, []), 9105: ("Hero E", 91, [])}
EXTRAS = (9201, 9202, 9203)
BOSSES = {9301: "Boss One", 9302: "Boss Two", 9303: "Boss Three", 9304: "Boss Four", 9305: "Boss Five"}
FACTIONS = {91: "Paper Clan", 92: "Ink Clan"}
ARTIFACT, GROUP, REALM_BOSS, REALM_BOSS_2, FLOOR = 9401, 12, 9500, 9501, 9605
MODE_NAMES = {"version": 1, "hunt": {str(GROUP): sorted(BOSSES)},
              "realm": {str(REALM_BOSS): {"unit": 9301, "endless": True}, str(REALM_BOSS_2): {"unit": 9302, "endless": True}},
              "towers": [{"kind": "dura", "lo": 9600, "hi": 9699, "name": "Paper Tower", "floor0": 1}]}
SQUARES_NOTE = "note: Squares not saved: this result was played on your own saved formation"


def make_cache(folder, mode_names=True):
    """A `site.db` with the three tables the command reads (`gamelab/web/store.py` SCHEMA and HERO_SCHEMA)."""
    db = sqlite3.connect(str(Path(folder) / "site.db"))
    with db:
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE names (kind TEXT, id INTEGER, name TEXT, status TEXT, codename TEXT, PRIMARY KEY (kind, id))")
        db.execute("CREATE TABLE heroes (id INTEGER PRIMARY KEY, json TEXT NOT NULL)")
        for hid, (name, tag, subs) in HEROES.items():
            db.execute("INSERT INTO names VALUES ('unit', ?, ?, 'en', 'c')", (hid, name))
            db.execute("INSERT INTO heroes VALUES (?, ?)", (hid, json.dumps({"id": hid, "tag": tag, "subs": subs})))
        for tid in EXTRAS:
            db.execute("INSERT INTO names VALUES ('unit', ?, 'Extra', 'en', 'c')", (tid,))
        for tid, name in BOSSES.items():
            db.execute("INSERT INTO names VALUES ('unit', ?, ?, 'en', 'c')", (tid, name))
        for fid, name in FACTIONS.items():
            db.execute("INSERT INTO names VALUES ('faction', ?, ?, 'en', 'c')", (fid, name))
        db.execute("INSERT INTO names VALUES ('artifact', ?, 'Made-up Spell', 'en', 'c')", (ARTIFACT,))
        if mode_names:
            db.execute("INSERT INTO meta VALUES ('mode_names', ?)", (json.dumps(MODE_NAMES),))
    db.close()


def team(heroes=(9103, 9104), squares=(3, 5), artifact=ARTIFACT):
    return {"artifact": artifact, "heroes": list(heroes), "squares": list(squares)}


def score(kills, ms, points):
    return {"kills": kills, "cost_ms": ms, "points": points, "reach_ms": ms}


def hunt(start=True):
    """A Dream Hunt file of five fields, two seeds; the best seed is the second (the start team's: the first)."""
    doc = {"group": GROUP, "std_level": 1, "battles": 40, "seeds": [11, 22], "validation": None,
           "teams": [team() for _ in range(5)],
           "scores": [[score(0, 90000, 0), score(1, 30000 + 1000 * f, 500 + f)] for f in range(5)],
           "best_of": {"kills": 5, "cost_ms": 160000, "points": 2510, "seed": 22}}
    if start:
        doc["start"] = {"teams": [team((9104, 9105), (2, 6)) for _ in range(5)],
                        "scores": [[score(1, 40000, 300), score(0, 90000, 0)] for _ in range(5)],
                        "best_of": {"kills": 5, "cost_ms": 200000, "points": 1500, "seed": 11}}
    return doc


def lineup_unplaced():
    """A tower lineup file whose team was not placed: no squares and no artifact in the file."""
    heroes = [9103, 9104]
    return {"inputs": {"battle": {"kind": "dura", "std_level": 0}, "account": {"login_ms": 1000}},
            "stages": {str(FLOOR): {"group": FLOOR, "ranking": [{"team": heroes, "wins": 3, "seeds": 3, "damage": 15e9}],
                                    "placed": [], "artifacts": []}}}


def lineup_realm(*bosses):
    """A Dream Realm lineup file with one stage per (boss id, heroes, mean damage): 4 test battles each, no squares."""
    return {"inputs": {"battle": {"kind": "dream-realm", "std_level": 3}, "account": {"login_ms": 1000}},
            "stages": {str(boss): {"group": boss, "placed": [], "artifacts": [],
                                   "ranking": [{"team": list(heroes), "wins": 4, "seeds": 4, "damage": 4 * mean}]}
                       for boss, heroes, mean in bosses}}


class ShowCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.web = self.root / "web"
        self.web.mkdir()
        make_cache(self.web)

    def put(self, name, doc=None, raw=None):
        folder = self.root / "modes" / "acctx"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(raw if raw is not None else json.dumps(doc))
        return path

    def run_show(self, *argv, db=True, env=None):
        """(exit code, stdout lines, stderr text) of `show.main`, with the environment put back afterwards."""
        out, err = io.StringIO(), io.StringIO()
        args = [str(a) for a in argv] + (["--db", str(self.web)] if db else [])
        with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = show.main(args)
        return code, out.getvalue().splitlines(), err.getvalue()


class DreamHunt(ShowCase):
    def test_five_fields_print_seven_lines(self):
        code, lines, err = self.run_show(self.put("hunt.json", hunt()))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 7, lines)
        self.assertEqual(lines[0], "Dream Hunt: Boss One, Boss Two, Boss Three, Boss Four, Boss Five (improved team)")
        self.assertEqual(lines[1], "Field 1: Boss One | Hero C [Paper Clan] sq 3, Hero D [Ink Clan] sq 5 | "
                                   "artifact Made-up Spell | kills 1, 30.0 s, 500 points")
        self.assertEqual(lines[5], "Field 5: Boss Five | Hero C [Paper Clan] sq 3, Hero D [Ink Clan] sq 5 | "
                                   "artifact Made-up Spell | kills 1, 34.0 s, 504 points")
        self.assertEqual(lines[6], "total: 5 of 5 bosses beaten, 160.0 s in total")

    def test_start_shows_the_start_team_and_its_numbers(self):
        code, lines, err = self.run_show(self.put("hunt.json", hunt()), "--start")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 7, lines)
        self.assertEqual(lines[0], "Dream Hunt: Boss One, Boss Two, Boss Three, Boss Four, Boss Five (starting team)")
        self.assertEqual(lines[2], "Field 2: Boss Two | Hero D [Ink Clan] sq 2, Hero E [Paper Clan] sq 6 | "
                                   "artifact Made-up Spell | kills 1, 40.0 s, 300 points")
        self.assertEqual(lines[6], "total: 5 of 5 bosses beaten, 200.0 s in total")

    def test_a_held_out_run_adds_its_line(self):
        doc = hunt()
        doc["validation"] = {"seeds": [5, 6, 7], "failed_seeds": [],
                             "best": {"best_of": {"kills": 4, "cost_ms": 170000, "points": 2000, "seed": 6}}}
        code, lines, _ = self.run_show(self.put("hunt.json", doc))
        self.assertEqual(code, 0)
        self.assertEqual(lines[6:], ["total: 5 of 5 bosses beaten, 160.0 s in total",
                                     "held-out: 4 of 5 bosses beaten, 170.0 s in total"])

    def test_a_field_entry_with_a_part_missing_has_no_result(self):
        doc = hunt(start=False)
        del doc["scores"][2][1]["points"]
        code, lines, _ = self.run_show(self.put("hunt.json", doc))
        self.assertEqual(code, 0)
        self.assertTrue(lines[3].endswith("| artifact Made-up Spell"), lines[3])
        self.assertTrue(lines[2].endswith("| kills 1, 31.0 s, 501 points"), lines[2])

    def test_a_file_with_only_teams_has_no_result_and_no_total(self):
        doc = {"group": GROUP, "std_level": 1, "teams": [team() for _ in range(5)]}
        code, lines, err = self.run_show(self.put("teams.json", doc))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 6, lines)
        self.assertEqual(lines[0], "Dream Hunt: Boss One, Boss Two, Boss Three, Boss Four, Boss Five")
        for line in lines[1:]:
            self.assertTrue(line.endswith("| artifact Made-up Spell"), line)
        self.assertFalse([x for x in lines if x.startswith(("total:", "held-out:", "unnamed:", "note:"))])

    def test_start_without_a_start_block_is_exit_1(self):
        code, lines, err = self.run_show(self.put("hunt.json", hunt(start=False)), "--start")
        self.assertEqual((code, lines), (1, []))
        self.assertIn("no start team in the file", err)


class Units(ShowCase):
    def one_team(self, **kw):
        return self.put("teams.json", {"group": GROUP, "std_level": 1, "teams": [team(**kw)]})

    def test_one_extra_unit_stands_on_the_first_square_after_the_heroes(self):
        code, lines, _ = self.run_show(self.one_team(heroes=(9101, 9103), squares=(1, 2, 7)))
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "Field 1: Boss One | Hero A [Paper Clan] sq 1, Hero C [Paper Clan] sq 2, "
                                   "Hero A's second unit sq 7 | artifact Made-up Spell")
        self.assertEqual(len(lines), 2, lines)

    def test_two_extra_units_of_one_hero_follow_in_order(self):
        code, lines, _ = self.run_show(self.one_team(heroes=(9101, 9102), squares=(1, 2, 7, 8, 9)))
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "Field 1: Boss One | Hero A [Paper Clan] sq 1, Hero B [Ink Clan] sq 2, "
                                   "Hero A's second unit sq 7, Hero B's second unit sq 8, Hero B's second unit sq 9 | "
                                   "artifact Made-up Spell")
        self.assertEqual(len(lines), 2, lines)

    def test_artifact_0_is_no_artifact(self):
        code, lines, _ = self.run_show(self.one_team(artifact=0))
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "Field 1: Boss One | Hero C [Paper Clan] sq 3, Hero D [Ink Clan] sq 5 | no artifact")
        self.assertEqual(len(lines), 2, lines)

    def test_a_hero_the_cache_does_not_know_is_counted_and_still_exit_0(self):
        code, lines, err = self.run_show(self.one_team(heroes=(9103, 9199), squares=(3, 5)))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 3, lines)
        self.assertIn("Hero C [Paper Clan] sq 3, ", lines[1])
        self.assertNotIn("9199", lines[1])
        self.assertEqual(lines[2], "unnamed: 1")

    def test_an_artifact_the_cache_does_not_know_is_counted(self):
        code, lines, _ = self.run_show(self.one_team(artifact=9499))
        self.assertEqual((code, lines[-1]), (0, "unnamed: 1"))

    def test_a_cache_without_mode_names_counts_the_titles(self):
        os.remove(self.web / "site.db")
        make_cache(self.web, mode_names=False)
        code, lines, err = self.run_show(self.put("hunt.json", hunt(start=False)))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(lines), 8, lines)
        self.assertIn("Hero C [Paper Clan] sq 3", lines[1])
        self.assertEqual(lines[7], "unnamed: 5")


class OtherShapes(ShowCase):
    def test_a_lineup_file_without_squares_prints_sq_unknown_and_the_note(self):
        code, lines, err = self.run_show(self.put("dura-a.json", lineup_unplaced()))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines[0], "Dura's Trials: Paper Tower, floor 6")
        self.assertEqual(lines[1], "Paper Tower, floor 6 | Hero C [Paper Clan] sq ?, Hero D [Ink Clan] sq ? | "
                                   "your own saved artifact | won 3 of 3 test battles, 5 billion damage on average")
        self.assertEqual(lines[2], "won 3 of 3 test battles, 5 billion damage on average")
        self.assertTrue(lines[3].startswith(SQUARES_NOTE), lines[3])
        self.assertEqual(len(lines), 4, lines)

    def test_a_dream_realm_climb_file_prints_its_one_team(self):
        doc = {"boss": REALM_BOSS, "std_level": 3, "battles": 10, "seeds": [1, 2], "damage": [2e9, 4e9],
               "teams": [team()]}
        code, lines, err = self.run_show(self.put("climb.json", doc))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(lines, ["Dream Realm: Boss One, Endless",
                                 "Boss One, Endless | Hero C [Paper Clan] sq 3, Hero D [Ink Clan] sq 5 | "
                                 "artifact Made-up Spell | 3 billion damage",
                                 "total: 3 billion damage"])


    def test_a_lineup_file_of_two_bosses_prints_both_teams_and_no_total(self):
        doc = lineup_realm((REALM_BOSS, (9103, 9104), 3e9), (REALM_BOSS_2, (9104, 9105), 7e9))
        code, lines, err = self.run_show(self.put("dream-realm-a.json", doc))
        self.assertEqual((code, err), (0, ""))
        teams = [x for x in lines if " | " in x]
        self.assertEqual(len(teams), 2, lines)
        self.assertIn("Hero C [Paper Clan] sq ?, Hero D [Ink Clan] sq ?", teams[0])
        self.assertTrue(teams[0].endswith("3 billion damage on average"), teams[0])
        self.assertIn("Hero D [Ink Clan] sq ?, Hero E [Paper Clan] sq ?", teams[1])
        self.assertTrue(teams[1].endswith("7 billion damage on average"), teams[1])
        self.assertFalse([x for x in lines if x.startswith(("total:", "held-out:"))], lines)
        # neither boss's number stands alone on a line
        self.assertFalse([x for x in lines[1:] if "damage" in x and " | " not in x], lines)

    def test_a_lineup_file_of_one_boss_keeps_its_total(self):
        code, lines, err = self.run_show(self.put("dream-realm-b.json", lineup_realm((REALM_BOSS, (9103, 9104), 3e9))))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len([x for x in lines if " | " in x]), 1, lines)
        self.assertEqual([x for x in lines if x.startswith("total:")], ["total: 3 billion damage"])


class Refusals(ShowCase):
    def test_no_site_cache_is_exit_1_and_names_the_build(self):
        os.remove(self.web / "site.db")
        code, lines, err = self.run_show(self.put("hunt.json", hunt()))
        self.assertEqual((code, lines), (1, []))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(".venv/bin/python -m tools.web build", err)

    def test_a_file_that_is_not_json_is_exit_1(self):
        code, lines, err = self.run_show(self.put("broken.json", raw='{"teams": ['))
        self.assertEqual((code, lines), (1, []))
        self.assertIn("not valid JSON", err)

    def test_a_file_inside_the_repository_is_exit_2(self):
        code, lines, err = self.run_show(Path(__file__).resolve())
        self.assertEqual((code, lines), (2, []))
        self.assertIn("outside the repository", err)

    def test_a_db_folder_inside_the_repository_is_exit_2(self):
        code, lines, err = self.run_show(self.put("hunt.json", hunt()), "--db", Path(__file__).resolve().parent, db=False)
        self.assertEqual((code, lines), (2, []))
        self.assertIn("outside the repository", err)

    def test_a_missing_file_is_exit_2(self):
        code, lines, err = self.run_show(self.root / "modes" / "acctx" / "none.json")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("no such file", err)

    def test_the_work_prefix_names_the_main_work_folder(self):
        """`GAMELAB_WORK_DIR` names another folder, which does not hold the file."""
        self.put("hunt.json", hunt())
        other = self.root / "pack"
        other.mkdir()
        with mock.patch.object(show.capture_coverage, "main_work", lambda: self.root):
            code, lines, err = self.run_show("WORK/modes/acctx/hunt.json", env={"GAMELAB_WORK_DIR": str(other)})
        self.assertEqual((code, err, len(lines)), (0, "", 7))


class WorkArg(unittest.TestCase):
    def test_the_work_prefix_is_the_main_work_folder_whatever_the_variable_says(self):
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as other, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": other}):
            self.assertEqual(show._work_arg("WORK/x"), show.capture_coverage.main_work() / "x")
            self.assertNotEqual(show._work_arg("WORK/x").resolve(), (Path(other) / "x").resolve())
            for text in ("x", "x/WORK/y", "WORKS/x", str(Path(other) / "x")):  # no prefix: unchanged
                self.assertEqual(show._work_arg(text), Path(text))
        self.assertEqual(dict(os.environ), before)


if __name__ == "__main__":
    unittest.main()
