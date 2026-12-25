"""tools.hunt_starts (OPT-63): the twins start files of a Dream Hunt week, on a hand-made field (made-up ids)."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import hunt_starts, lineup, modes

TWIN, SIS = next(iter(lineup.TWIN_HEROES.items()))
# two rows: squares 1-5 on one line, 6-9 on the line behind it
CELLS = {**{i: (i, -12) for i in range(1, 6)}, **{i: (i - 5, -13) for i in range(6, 10)}}
NO_LIMITS = {"races": frozenset(), "jobs": frozenset(), "allow": frozenset(), "count": None, "types": ()}
TEAM = (1, TWIN, 2, 3, 4)


def field(npc=()):
    """A field whose `npc` = ((unit id, square), ...) stand on their squares."""
    taken = {q for _, q in npc}
    return {"free": tuple(q for q in CELLS if q not in taken), "npc": tuple(u for u, _ in npc),
            "npc_squares": tuple(sorted(taken)), "limits": NO_LIMITS}


def subs(hero):
    return {TWIN: (SIS,), 90: (5021, 5027)}.get(hero, ())


class Twins(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.out = self.dir / "out"
        self.fields = {1: field(), 2: field()}

    def go(self, *opts, team=TEAM, squares=(1, 2, 3, 4, 5, 6), other=((11, 12), (1, 2))):
        base = self.dir / "base.json"
        base.write_text(json.dumps({"teams": [
            {"heroes": list(other[0]), "squares": list(other[1]), "artifact": 0},
            {"heroes": list(team), "squares": squares and list(squares), "artifact": 7}]}), encoding="utf-8")
        self.lines = []
        week = (self.fields, {k: CELLS for k in self.fields}, subs, lambda hero, limits: True)
        with mock.patch.object(hunt_starts, "read_week", return_value=week):
            code = hunt_starts.twins(hunt_starts.parser().parse_args(
                ["twins", "--teams", str(base), "--group", "9", "--out-dir", str(self.out), *opts]),
                out=lambda x: self.lines.append(x))
        return code

    def refused(self, *opts, **kw):
        """The message of a refusal: exit 2, and no file more than before."""
        said, before = io.StringIO(), sorted(self.dir.rglob("*-*.json"))
        with contextlib.redirect_stderr(said):
            self.assertEqual(self.go(*opts, **kw), 2)
        self.assertEqual(sorted(self.dir.rglob("*-*.json")), before)
        return said.getvalue()

    def files(self):
        """{name: teams}, each read by the reader of `dream-hunt --teams`, on free squares only."""
        got = {}
        for p in sorted(self.out.glob("*.json")) if self.out.exists() else ():
            teams = modes.hunt_read_teams(p, 2, {*TEAM, 11, 12, 21, 22, 90}, {7},
                                          [f["npc"] for f in self.fields.values()])
            for f, (heroes, sq, _) in zip(self.fields.values(), teams):
                lineup.check_slots(sq, f["free"], len(hunt_starts.units_of(heroes, subs)))
            got[p.stem.removeprefix("base-")] = teams
        return got

    def linked(self, team):
        """The heroes between the twins of a written team."""
        units = hunt_starts.units_of(team[0], subs)
        at = {q: u[0] for u, q in zip(units, team[1])}
        a, b = (team[1][units.index(u)] for u in ((TWIN, None), (TWIN, SIS)))
        return [at.get(q) for q in lineup.line_between(CELLS, a, b)]

    def test_one_two_and_three_allies_between_with_the_carry_among_them(self):
        self.assertEqual(self.go("--carry-hero", "3"), 0)
        got = self.files()
        self.assertEqual(sorted(got), ["twins-1", "twins-2", "twins-3"])
        for k in (1, 2, 3):
            link = self.linked(got[f"twins-{k}"][1])
            self.assertEqual(len(link), k)
            self.assertIn(3, link)
            self.assertNotIn(None, link)
            self.assertEqual(got[f"twins-{k}"][0], ((11, 12), (1, 2), 0))   # the other field is the base's
            self.assertEqual(got[f"twins-{k}"][1][2], 7)

    def test_the_fewest_units_move(self):
        self.go("--carry-hero", "2", squares=(6, 1, 2, 7, 8, 3))   # hero 2 already stands between
        self.assertEqual(self.files()["twins-1"][1][1], (6, 1, 2, 7, 8, 3))

    def test_a_base_without_the_twins_writes_nothing_and_says_so(self):
        self.assertEqual(self.go(team=(1, 2, 3), squares=(1, 2, 3)), 0)
        self.assertIn("no team holds the twins, nothing written", self.lines[0])
        self.assertFalse(self.out.exists())

    def test_a_row_too_short_skips_that_count_by_name(self):
        self.fields[2] = field(npc=((99, 5),))   # four free squares in the longest row: no three between
        self.assertEqual(self.go("--carry-hero", "3"), 0)
        self.assertEqual(sorted(self.files()), ["twins-1", "twins-2"])
        self.assertTrue(any(x.startswith("twins-3: skipped, field 2") for x in self.lines), self.lines)

    def test_no_carry_hero_stops_and_asks(self):
        self.assertIn("--carry-hero, one of [1, 2, 3, 4]", self.refused())
        self.assertIn("--carry-hero 11", self.refused("--carry-hero", "11"))
        self.assertIn(f"--carry-hero {TWIN}", self.refused("--carry-hero", str(TWIN)))
        self.assertFalse(self.out.exists())

    def test_an_output_file_that_exists_is_refused_and_nothing_is_written(self):
        self.out.mkdir()
        old = self.out / "base-twins-2.json"
        old.write_text("mine", encoding="utf-8")
        self.assertIn("base-twins-2.json", self.refused("--carry-hero", "3"))
        self.assertEqual([p.name for p in self.out.iterdir()], [old.name])
        self.assertEqual(old.read_text(encoding="utf-8"), "mine")

    def test_a_folder_inside_the_repository_is_refused(self):
        self.out = Path(hunt_starts.__file__).resolve().parent / "starts"
        self.refused("--carry-hero", "3")
        self.assertFalse(self.out.exists())

    def test_the_npc_square_is_never_used(self):
        self.fields = {1: field(npc=((98, 1),)), 2: field(npc=((99, 3),))}
        self.go("--carry-hero", "3", "--without", "21")
        got = self.files()   # `files` checks every square against the free ones
        self.assertIn("no-twins", got)
        self.assertEqual(got["twins-1"][0][1][1], 2)   # only the unit on the NPC's square moved
        self.assertTrue(any(x.startswith("field 1: unit 11 from square 1") for x in self.lines), self.lines)
        self.assertNotIn(3, got["twins-1"][1][1])

    def test_without_swaps_the_twins_for_the_named_heroes(self):
        self.go("--carry-hero", "3", "--without", "21")
        self.assertEqual(self.files()["no-twins"][1], ((1, 21, 2, 3, 4), (1, 2, 3, 4, 5), 7))

    def test_without_takes_two_heroes_only_where_the_team_has_room(self):
        self.go("--carry-hero", "3", "--without", "21,22", team=(1, TWIN, 2, 3), squares=(1, 2, 3, 4, 6))
        self.assertEqual(self.files()["no-twins"][1], ((1, 21, 2, 3, 22), (1, 2, 3, 4, 6), 7))
        self.assertIn("room for 1", self.refused("--carry-hero", "3", "--without", "21,22"))

    def test_without_refuses_a_hero_in_a_team_or_the_npc(self):
        self.assertIn("hero 11 is already in a team", self.refused("--carry-hero", "3", "--without", "11"))
        self.fields[2] = field(npc=((21, 9),))
        self.assertIn("hero 21 is the NPC", self.refused("--carry-hero", "3", "--without", "21"))
        self.assertFalse(self.out.exists())

    def test_without_a_hero_with_units_of_its_own_places_them(self):
        self.go("--carry-hero", "3", "--without", "90")
        self.assertEqual(len(self.files()["no-twins"][1][1]), 7)

    def test_keep_holds_the_square_in_every_file(self):
        self.go("--carry-hero", "3", "--without", "21", "--keep", "1:9")
        got = self.files()
        self.assertEqual(sorted(got), ["no-twins", "twins-1", "twins-2", "twins-3"])
        for name, teams in got.items():
            self.assertEqual(dict(zip(teams[1][0], teams[1][1]))[1], 9, name)

    def test_two_kept_squares(self):
        self.fields[2] = field(npc=((99, 5),))   # no line of three, which would need one of the two kept allies
        self.go("--carry-hero", "3", "--keep", "1:9", "--keep", "4:8")
        got = self.files()
        self.assertEqual(sorted(got), ["twins-1", "twins-2"])
        for name, teams in got.items():
            at = dict(zip(teams[1][0], teams[1][1]))
            self.assertEqual((at[1], at[4]), (9, 8), name)

    def test_keep_of_the_hero_between(self):
        self.go("--carry-hero", "3", "--keep", "3:3")
        for name, teams in self.files().items():
            self.assertEqual(dict(zip(teams[1][0], teams[1][1]))[3], 3, name)
            self.assertIn(3, self.linked(teams[1]))

    def test_keep_is_refused_where_it_cannot_hold(self):
        self.fields[2] = field(npc=((99, 9),))
        for keep, why in (("1:9", "square 9 is not a free square"), ("1:44", "square 44 is not a free square"),
                          ("11:4", "hero 11 is not an ally"), (f"{TWIN}:4", "not an ally of the twins"),
                          ("3:1", "a twin or an ally between needs")):   # the carry at the end of a row: never between
            self.assertIn(why, self.refused("--carry-hero", "3", "--keep", keep))
        self.assertIn("named twice", self.refused("--carry-hero", "3", "--keep", "1:4", "--keep", "2:4"))
        self.assertFalse(self.out.exists())

    def test_a_hero_in_two_teams_is_refused(self):
        self.assertIn("hero 3 in field 1 and field 2", self.refused("--carry-hero", "3", other=((11, 3), (1, 2))))

    def test_a_hero_twice_in_a_team_is_refused(self):
        self.assertIn("hero 2 twice in field 2",
                      self.refused("--carry-hero", "3", team=(1, TWIN, 2, 3, 2)))
        self.assertIn("hero 11 twice in field 1", self.refused("--carry-hero", "3", other=((11, 11), (1, 2))))

    def test_six_heroes_are_refused(self):
        self.assertIn("field 2: 6 heroes, at most 5", self.refused(
            "--carry-hero", "3", team=(1, TWIN, 2, 3, 4, 5), squares=(1, 2, 3, 4, 5, 6, 7)))
        self.assertIn("field 1: 6 heroes, at most 5", self.refused(
            "--carry-hero", "3", other=((11, 12, 13, 14, 15, 16), (1, 2, 3, 4, 5, 6))))

    def test_every_start_is_checked_with_the_base(self):
        with mock.patch.object(hunt_starts.team_split, "check_start") as c:
            self.go("--carry-hero", "3", "--without", "21")
        self.assertEqual(c.call_count, 5)   # the base, one to three between, no twins

    def test_a_base_without_squares_or_with_a_wrong_count(self):
        self.go("--carry-hero", "3", squares=None)
        self.assertIn("twins-1", self.files())
        self.assertIn("5 squares for 6 units", self.refused("--carry-hero", "3", squares=(1, 2, 3, 4, 5)))


class GameData(unittest.TestCase):
    def test_every_field_of_a_real_week_gives_valid_files(self):
        from gamelab.sim import host
        from tools.mode_smoke import use_hotupdate_pack
        use_hotupdate_pack()
        if not host.available():
            self.skipTest("no decoded pack in the work folder")
        cfg = host.new_runtime()
        host.load(cfg)
        _, weeks = modes.read_hunt_config(cfg)
        group = max(w[0] for span in weeks.values() for w in span.values())
        fields, cells, real, allowed = hunt_starts.read_week(group)
        self.assertEqual(real(TWIN), (SIS,))
        for k, f in fields.items():
            teams = [((100 + i,), None, 0) for i in fields]
            teams[k - 1] = (TEAM, None, 0)
            got, _ = hunt_starts.twin_starts(teams, fields, cells, lambda h: real(h) if h == TWIN else (),
                                             allowed, 3)
            self.assertIn("twins-1", got)
            for name, t in got.items():
                lineup.check_slots(t[k - 1][1], f["free"], 6)


if __name__ == "__main__":
    unittest.main()
