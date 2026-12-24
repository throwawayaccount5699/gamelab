"""The example row, its check and its reader (OPT-53 step 9). Every id and name here is made up."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from gamelab import paths
from gamelab.learn import examples as E
from tools import examples as cli


def row(**over):
    r = {"mode": "dream-realm", "boss": "Testboss", "boss_units": [9001], "phase": "endless", "date": "2030-01-02",
         "picture": "made-up-2030-01-02.png", "board": 1,
         "units": [["hero", 11, 1, None], ["hero", 12, 2, None], ["sub", 13, 3, 12]], "artifact": 0, "whose": "other"}
    r.update(over)
    return r


def heroes(n):
    return [["hero", 100 + i, i + 1, None] for i in range(n)]


class Validate(unittest.TestCase):
    def bad(self, message, **over):
        with self.assertRaisesRegex(ValueError, message):
            E.validate(row(**over))

    def test_accepts(self):
        for r in (row(), row(units=heroes(5)), row(units=heroes(1), whose="own:someacct", phase="pre-endless",
                                                   artifact=7)):
            self.assertIs(E.validate(r), r)

    def test_missing_and_unknown_keys(self):
        for key in E.KEYS:
            r = row()
            del r[key]
            with self.assertRaisesRegex(ValueError, f"missing key '{key}'"):
                E.validate(r)
        self.bad("unknown key 'player'", player="x")
        with self.assertRaisesRegex(ValueError, "not an object"):
            E.validate([1])

    def test_team(self):
        self.bad("1 to 5 heroes, not 0", units=[])
        self.bad("1 to 5 heroes, not 6", units=heroes(6))
        self.bad("twice", units=[["hero", 11, 1, None], ["hero", 11, 2, None]])
        self.bad("one square", units=[["hero", 11, 1, None], ["hero", 12, 1, None]])
        self.bad("one square", units=[["hero", 11, 1, None], ["sub", 13, 1, 11]])
        self.bad("square", units=[["hero", 11, 0, None]])
        for uid in ("11", True, 1.5, None):
            self.bad("unit id", units=[["hero", uid, 1, None]])
        self.bad("square", units=[["hero", 11, True, None]])
        self.bad("a unit is not", units=[["pet", 11, 1, None]])
        self.bad("a unit is not", units=[["hero", 11, 1]])
        self.bad("units is not a list", units=None)

    def test_superior(self):
        self.bad("superior is not a hero", units=[["hero", 11, 1, None], ["sub", 13, 2, 99]])
        self.bad("superior is not a hero", units=[["hero", 11, 1, None], ["sub", 13, 2, None]])
        self.bad("a hero has a superior", units=[["hero", 11, 1, 12], ["hero", 12, 2, None]])

    def test_fields(self):
        for date in ("2030-13-01", "2030-02-30", "20300102", "2030-1-2", "", 20300102):
            self.bad("date", date=date)
        self.bad("phase", phase="early")
        for whose in ("mine", "own:", 1):
            self.bad("whose", whose=whose)
        for ids in ([], [True], ["9001"], 9001):
            self.bad("boss_units", boss_units=ids)
        self.bad("mode", mode="dream-hunt")
        self.bad("boss is", boss="")
        self.bad("picture", picture="folder/x.png")
        self.bad("board", board=0)
        self.bad("artifact", artifact=-1)


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sub" / "rows.jsonl"

    def put(self, data):
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_bytes(data)

    def lines(self, *rows):
        import json
        return "".join(json.dumps(r) + "\n" for r in rows).encode()

    def test_round_trip_and_same_bytes(self):
        rows = [row(board=2), row(), row(boss="Aboss", picture="other.png")]
        E.write(self.path, rows)
        first = self.path.read_bytes()
        E.write(self.path, list(reversed(rows)))
        self.assertEqual(self.path.read_bytes(), first)
        self.assertNotIn(b"\r", first)
        self.assertEqual(E.read(self.path), [rows[2], rows[1], rows[0]])

    def test_same_board_twice_but_same_team_is_fine(self):
        self.put(self.lines(row(), row()))
        with self.assertRaisesRegex(ValueError, "line 2: board 1 of one picture is there twice"):
            E.read(self.path)
        with self.assertRaisesRegex(ValueError, "twice"):
            E.write(self.path, [row(), row()])
        self.put(self.lines(row(), row(board=2)))
        self.assertEqual(len(E.read(self.path)), 2)

    def test_empty_bom_crlf(self):
        self.put(b"")
        self.assertEqual(E.read(self.path), [])
        self.put(b"\xef\xbb\xbf" + self.lines(row(), row(board=2)).replace(b"\n", b"\r\n") + b"\r\n")
        self.assertEqual(E.read(self.path), [row(), row(board=2)])

    def test_errors_name_the_line(self):
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            E.read(self.path)
        for bad in (b"{", b"\xff", b"[" * 100000):
            self.put(self.lines(row()) + bad + b"\n")
            with self.assertRaisesRegex(ValueError, "line 2: not a line of UTF-8 JSON"):
                E.read(self.path)
        self.put(self.lines(row(), row(board=2, phase="x")))
        with self.assertRaisesRegex(ValueError, "rows.jsonl, line 2: phase"):
            E.read(self.path)

    def test_write_refuses_the_repository_and_bad_rows(self):
        inside = paths.REPO_ROOT / "rows-test.jsonl"
        with self.assertRaises(paths.InsideRepoError):
            E.write(inside, [row()])
        self.assertFalse(inside.exists())
        with self.assertRaises(ValueError):
            E.write(self.path, [row(board=0)])
        self.assertFalse(self.path.exists())

    def test_check_command(self):
        def run():
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return cli.main(["check", str(self.path)]), out.getvalue(), err.getvalue()
        self.put(self.lines(row(), row(board=2)))
        self.assertEqual(run(), (0, "rows: 2 valid\n", ""))
        self.put(self.lines(row(board=0), row(phase="x")))
        code, out, err = run()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("line 1: board", err)
        self.assertNotIn("line 2", err)


class Use(unittest.TestCase):
    def test_for_unit(self):
        old = row(date="2030-01-01", picture="old.png")
        new2 = row(board=2, boss_units=[9001, 9002])
        new1 = row()
        other = row(date="2030-02-01", boss_units=[9003], picture="third.png")
        rows = [new2, old, other, new1]
        self.assertEqual(E.for_unit(rows, 9001), [new1, new2])
        self.assertEqual(E.for_unit(rows, 9002), [new2])
        self.assertEqual(E.for_unit(rows, 1), [])
        self.assertEqual(E.for_unit([], 9001), [])

    def test_entry(self):
        r = row(board=4, artifact=7)
        e = E.entry(r)
        self.assertEqual(e, {"units": [[1, r["units"]]], "artifacts": [7], "pos": 4, "param": 0, "damage": 0,
                             "std_lv": None})
        e["units"][0][1][0][2] = 9
        self.assertEqual(r["units"][0][2], 1)

    def test_entry_maps_through_hunt_share_spec(self):
        from tools.modes import hunt_share_spec
        fields = {1: {"npc": set(), "npc_squares": [], "limits": None}}
        spec, notes = hunt_share_spec(E.entry(row(artifact=7)), {11: None, 12: None}, {}, {7}, fields, {})
        self.assertEqual(spec, [((11, 12), {11: 1, 12: 2}, {(12, 13): 3}, 7)])
        self.assertEqual(notes, [])


if __name__ == "__main__":
    unittest.main()
