"""The picture reader (OPT-53 step 11), on pictures drawn here: a made-up logo, made-up portraits of coloured blocks
and a made-up layout of six squares."""
import contextlib
import hashlib
import io
import json
import math
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from gamelab import paths
from gamelab.learn import examples as E
from gamelab.learn import pictures as P
from tools import examples as cli

# rows: squares 1-3 on top (odd y: half a cell to the right), 4-6 below; logo one cell left of 4, artifact two
SQUARES = {"1": [0, 1], "2": [1, 1], "3": [2, 1], "4": [0, 0], "5": [1, 0], "6": [2, 0]}
PITCH = 40
UP = PITCH * math.sqrt(3) / 2
AT = {"4": (40, 0), "5": (80, 0), "6": (120, 0), "1": (60, -UP), "2": (100, -UP), "3": (140, -UP), "art": (-40, 0)}
BACK = (40, 30, 50)


def block(name, side=30):
    """A patch of 5 x 5 colours that only `name` gives."""
    raw = b"".join(hashlib.sha256(f"{name}/{i}".encode()).digest() for i in range(3))
    return Image.frombytes("RGB", (5, 5), raw[:75]).resize((side, side), Image.NEAREST)


def draw(boards, size=(560, 600), extra=()):
    """`boards`: [(logo centre or None for no logo, {cell: portrait name, or (name, "dark")})]."""
    im = Image.new("RGB", size, BACK)
    for (x, y), cells in boards:
        if cells.get("logo", True):
            im.paste(block("logo"), (x - 15, y - 15))
        for cell, what in cells.items():
            if cell == "logo":
                continue
            name, dark = what if isinstance(what, tuple) else (what, None)
            patch = block(name)
            if dark:
                patch = patch.point([v // 3 for v in range(256)] * 3)
            dx, dy = AT[cell]
            im.paste(patch, (round(x + dx) - 15, round(y + dy) - 15))
    for box, colour in extra:
        ImageDraw.Draw(im).rectangle(box, fill=colour)
    return im


THREE = [((80, 100), {"4": "ann", "2": "bob", "art": "cup"}),
         ((360, 100), {"4": "ann", "6": "cat", "art": "pot"}),
         ((80, 300), {"1": "bob", "5": "dan", "art": "cup"})]
PLANTED = [{c: n for c, n in cells.items()} for _, cells in THREE]


class Lattice(unittest.TestCase):
    def test_made_up_layout(self):
        offsets, art = P.lattice(SQUARES)
        self.assertEqual(art, (-1.0, 0.0))
        self.assertEqual({q: (dx, round(dy, 3)) for q, (dx, dy) in offsets.items()},
                         {1: (1.5, -0.866), 2: (2.5, -0.866), 3: (3.5, -0.866), 4: (1, 0), 5: (2, 0), 6: (3, 0)})

    def test_other_layout_negative_rows(self):
        offsets, _ = P.lattice({7: (-5, -3), 8: (-6, -4), 9: (-4, -4)})
        self.assertEqual({q: (dx, round(dy, 3)) for q, (dx, dy) in offsets.items()},
                         {7: (2.5, -0.866), 8: (1, 0), 9: (3, 0)})


class Grouping(unittest.TestCase):
    def test_a_later_group_that_is_nearer_takes_the_patch_and_a_library_run_agrees(self):
        a, between, b = (bytes([v]) * (P.SIDE * P.SIDE * 3) for v in (100, 114, 124))
        first = P.Groups(16)
        for data in (a, between, b):
            first.add(data)
        ids = first.settle([a, between, b])
        self.assertEqual(ids, [P.patch_id(a), P.patch_id(b), P.patch_id(b)])
        again = P.Groups(16)
        for gid in sorted(first.members):
            again.known(first.first[gid], gid)
        for data in (a, between, b):
            again.add(data)
        self.assertEqual(again.settle([a, between, b]), ids)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.folder = self.tmp / "Testboss" / "endless"
        self.folder.mkdir(parents=True)
        self.squares = self.tmp / "squares.json"
        self.squares.write_text(json.dumps(SQUARES), encoding="utf-8")
        self.logo = self.tmp / "logo.png"
        code, out, _ = self.run_cli("template", self.picture("t.png", draw(THREE)), "--at", "80,100",
                                    "--pitch", str(PITCH), "--out", self.logo)
        self.assertEqual(code, 0, out)

    def picture(self, name, image):
        image.save(self.folder / name)
        return self.folder / name

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def scan(self, *images, out="out", library=None, jobs=1, code=0):
        args = ["scan", *images, "--template", self.logo, "--squares", self.squares, "--out", self.tmp / out,
                "--jobs", jobs]
        if library:
            args += ["--library", self.tmp / library]
        got, self.out, self.err = self.run_cli(*args)
        self.assertEqual(got, code, self.out + self.err)
        if code == 0:
            return json.loads((self.tmp / out / "scan.json").read_text(encoding="utf-8"))

    def cells(self, doc, picture=0):
        """Per board {cell: group id}, empty cells left out."""
        return [{c: g for c, g in [*b["squares"].items(), ("art", b["artifact"])] if g != "empty"}
                for b in doc["pictures"][picture]["boards"]]

    def check_planted(self, doc, planted=PLANTED):
        got = self.cells(doc)
        self.assertEqual([set(b) for b in got], [set(b) for b in planted])
        pairs = {(n, g[c]) for n_cells, g in zip(planted, got) for c, n in n_cells.items() for n in [n_cells[c]]}
        # one group per name and one name per group
        self.assertEqual(len(pairs), len({n for n, _ in pairs}))
        self.assertEqual(len(pairs), len({g for _, g in pairs}))
        return dict(pairs)


class Scan(Base):
    def test_three_boards(self):
        doc = self.scan(self.folder / "t.png")
        self.check_planted(doc)
        pic = doc["pictures"][0]
        self.assertEqual((pic["path"], pic["status"], pic["pitch"]), ("Testboss/endless/t.png", "read", PITCH))
        self.assertEqual([b["logo"] for b in pic["boards"]], [[80, 100], [360, 100], [80, 300]])
        self.assertEqual(sorted((g["kind"], g["size"]) for g in doc["groups"].values()),
                         [("artifact", 1), ("artifact", 2), ("square", 1), ("square", 1), ("square", 2), ("square", 2)])
        self.assertIn("pictures read: 1 of 1", self.out)
        for name in ("groups-1.png", "overlay-t.png"):
            self.assertTrue((self.tmp / "out" / name).is_file())

    def test_enlarged_and_too_small(self):
        im = draw(THREE)
        big = self.picture("big.png", im.resize((700, 750), Image.LANCZOS))
        doc = self.scan(big)
        self.check_planted(doc)
        self.assertEqual(doc["pictures"][0]["pitch"], 50)
        doc = self.scan(self.picture("small.png", im.resize((280, 300), Image.LANCZOS)), out="small")
        self.assertEqual((doc["pictures"][0]["status"], doc["pictures"][0]["boards"]), ("too small", []))
        self.assertEqual(doc["counts"]["too_small"], 1)

    def test_no_logo(self):
        blank = [(at, {**cells, "logo": False}) for at, cells in THREE]
        doc = self.scan(self.picture("none.png", draw(blank)))
        self.assertEqual((doc["pictures"][0]["status"], doc["counts"]["no_board"]), ("no board", 1))
        self.assertIn("no board: 1", self.out)

    def test_darkened_portrait_is_its_own_group(self):
        boards = [((80, 100), {"4": "ann", "5": ("ann", "dark"), "6": "ann"})]
        got = self.cells(self.scan(self.picture("dark.png", draw(boards))))[0]
        self.assertEqual(got["4"], got["6"])
        self.assertNotEqual(got["4"], got["5"])

    def test_a_bright_corner_leaves_a_cell_empty(self):
        # the corner of the patch of square 5, as a hex border reaches it
        corner = ((148, 88, 152, 91), (255, 90, 60))
        got = self.cells(self.scan(self.picture("c.png", draw([((80, 100), {"4": "ann"})], extra=[corner]))))
        self.assertEqual(set(got[0]), {"4"})

    def test_board_cut_off_by_the_edge(self):
        doc = self.scan(self.picture("edge.png", draw([((30, 100), {"4": "ann"})])))
        self.assertEqual(doc["pictures"][0]["status"], "no board")
        self.assertEqual((doc["counts"]["no_board"], doc["counts"]["cut_off"]), (1, 1))

    def test_library_keeps_the_ids(self):
        first = self.check_planted(self.scan(self.folder / "t.png", library="lib"))
        other = [((360, 300), {"1": "cat", "5": "bob", "art": "pot"}), ((80, 100), {"6": "eve", "art": "cup"})]
        doc = self.scan(self.picture("other.png", draw(other)), out="two", library="lib")
        second = self.check_planted(doc, [other[1][1], other[0][1]])
        for name in ("cat", "bob", "pot", "cup"):
            self.assertEqual(second[name], first[name], name)
        self.assertNotIn(second["eve"], first.values())

    def test_a_library_that_knows_the_picture_changes_nothing(self):
        for out in ("none", "new", "known"):
            self.scan(self.folder / "t.png", out=out, library=None if out == "none" else "lib")
        data = [(self.tmp / d / "scan.json").read_bytes() for d in ("none", "new", "known")]
        self.assertEqual(data[0], data[1])
        self.assertEqual(data[0], data[2])

    def test_same_bytes_in_any_order_and_with_processes(self):
        a = self.folder / "t.png"
        b = self.picture("u.png", draw([((80, 100), {"4": "eve", "5": "ann"})]))
        self.scan(a, b, out="one", jobs=1)
        self.scan(b, a, out="again", jobs=1)
        self.scan(a, b, out="four", jobs=4)
        data = [(self.tmp / d / "scan.json").read_bytes() for d in ("one", "again", "four")]
        self.assertEqual(data[0], data[1])
        self.assertEqual(data[0], data[2])

    def test_refusals(self):
        inside = paths.REPO_ROOT / "scan-test"
        for extra in (["--out", inside], ["--out", self.tmp / "o", "--library", inside]):
            code, _, err = self.run_cli("scan", self.folder / "t.png", "--template", self.logo, "--squares",
                                        self.squares, *extra)
            self.assertEqual(code, 2)
            self.assertIn("inside the source tree", err)
        self.assertFalse(inside.exists())
        code, _, err = self.run_cli("template", self.folder / "t.png", "--at", "80,100", "--pitch", "40", "--out",
                                    inside / "logo.png")
        self.assertEqual(code, 2)
        bad = self.folder / "words.png"
        bad.write_bytes(b"not a picture")
        for jobs in (1, 4):
            self.scan(self.folder / "t.png", bad, code=2, jobs=jobs)
            self.assertIn("words.png: not a picture", self.err)



SITE_HEROES = {11: ("Ann", []), 12: ("Bob", []), 13: ("Cat", []), 14: ("Dan", []), 15: ("Eve", [95]), 16: ("Fay", [])}


def make_site(folder):
    """A made-up site cache: six units (15 has the second unit 95), two artifacts, one boss of two units."""
    folder.mkdir(parents=True)
    con = sqlite3.connect(folder / "site.db")
    con.executescript("CREATE TABLE meta (key TEXT, value TEXT); CREATE TABLE heroes (id INTEGER, json TEXT);"
                      "CREATE TABLE names (kind TEXT, id INTEGER, name TEXT)")
    realm = {str(k): {"name": "Testboss", "unit": u} for k, u in ((501, 9001), (502, 9002))}
    art = {"version": 1, "unit": {"11": "Icons/a.png"}, "fairy": {"7": "Icons/cup.png", "8": "Icons/cup.png",
                                                                   "9": "Icons/pot.png"}}
    meta = {"mode_names": {"realm": realm}, "art": art, "squares": SQUARES}
    con.executemany("INSERT INTO meta VALUES (?, ?)", [(k, json.dumps(v)) for k, v in meta.items()])
    con.executemany("INSERT INTO heroes VALUES (?, ?)",
                    [(i, json.dumps({"name": {"en": n}, "subs": s})) for i, (n, s) in SITE_HEROES.items()])
    con.executemany("INSERT INTO names VALUES ('artifact', ?, ?)", [(7, "Cup"), (9, "Pot")])
    con.commit()
    con.close()


class Labelled(Base):
    """A scan of one drawn board (and a second board) and labels for its groups."""

    TEAM = {"1": "ann", "2": "bob", "3": "cat", "4": "dan", "5": "eve", "6": "sub", "art": "cup"}
    WHO = {"ann": {"unit": 11}, "bob": {"unit": 12}, "cat": {"unit": 13}, "dan": {"unit": 14}, "eve": {"unit": 15},
           "sub": {"unit": 95, "of": 15}, "fay": {"unit": 16}, "cup": {"artifact": 7}, "pot": {"artifact": 9}}

    def setUp(self):
        super().setUp()
        make_site(self.tmp / "site")

    def scanned(self, *teams, boss="Testboss", name="t-2030-01-02.png"):
        """Scan a picture with one board per team; returns (scan folder, {portrait name: group id})."""
        folder = self.tmp / "collection" / boss / "endless"
        folder.mkdir(parents=True, exist_ok=True)
        at = [(80, 100), (360, 100), (80, 300), (360, 300)]
        draw(list(zip(at, teams))).save(folder / name)
        doc = self.scan(folder / name, out=f"scan-{boss}")
        ids = {}
        for team, board in zip(teams, doc["pictures"][0]["boards"]):
            for cell, what in team.items():
                ids[what] = board["artifact"] if cell == "art" else board["squares"][cell]
        return self.tmp / f"scan-{boss}", ids

    def labels(self, name, ids, changes=None):
        """A labels file for every group, with `changes` {portrait name: label, or None to leave it out}."""
        who = {**self.WHO, **(changes or {})}
        body = {gid: who[what] for what, gid in ids.items() if who[what] is not None}
        path = self.tmp / name
        path.write_text(json.dumps({"version": 1, "labels": body}), encoding="utf-8")
        return path

    def apply(self, scan, first, second, *more, out="rows/r.jsonl", code=0):
        args = ["apply", scan, "--labels", first, "--second", second, "--out", self.tmp / out, "--site",
                self.tmp / "site", "--pictures", self.tmp / "collection", *more]
        got, self.out, self.err = self.run_cli(*args)
        self.assertEqual(got, code, self.out + self.err)
        if code == 2:
            return None
        doubtful = json.loads((self.tmp / out).parent.joinpath("doubtful.json").read_text(encoding="utf-8"))
        return E.read(self.tmp / out), doubtful

    def test_the_same_labels_twice(self):
        scan, ids = self.scanned(self.TEAM)
        a = self.labels("a.json", ids)
        rows, doubtful = self.apply(scan, a, a)
        self.assertEqual(doubtful, [])
        self.assertEqual(rows, [{
            "mode": "dream-realm", "boss": "Testboss", "boss_units": [9001, 9002], "phase": "endless",
            "date": "2030-01-02", "picture": "t-2030-01-02.png", "board": 1, "artifact": 7, "whose": "other",
            "units": [["hero", 11, 1, None], ["hero", 12, 2, None], ["hero", 13, 3, None], ["hero", 14, 4, None],
                      ["hero", 15, 5, None], ["sub", 95, 6, 15]]}])
        for line in ("pictures read: 1 of 1", "boards: 1 read, 0 doubtful", "clusters: two readings agree 7 of 7",
                     "portraits: two readings agree 6 of 6", "squares: two readings agree 6 of 6",
                     "labels not used by this scan: 0"):
            self.assertIn(line, self.out)
        self.assertEqual(self.run_cli("check", self.tmp / "rows/r.jsonl")[:2], (0, "rows: 1 valid\n"))
        data = (self.tmp / "rows/r.jsonl").read_bytes()
        self.apply(scan, a, a)
        self.assertEqual((self.tmp / "rows/r.jsonl").read_bytes(), data)

    def test_second_unit_without_of(self):
        scan, ids = self.scanned(self.TEAM)
        a, b = self.labels("a.json", ids), self.labels("b.json", ids, {"sub": {"unit": 95}})
        rows, _ = self.apply(scan, a, b)
        self.assertEqual(rows[0]["units"][-1], ["sub", 95, 6, 15])

    def test_a_differing_group_and_a_ruling(self):
        scan, ids = self.scanned(self.TEAM)
        a, b = self.labels("a.json", ids), self.labels("b.json", ids, {"ann": {"unit": 16}})
        rows, doubtful = self.apply(scan, a, b)
        self.assertEqual((rows, [(d["board"], d["reason"]) for d in doubtful]), ([], [(1, "unknown")]))
        self.assertTrue((self.tmp / "rows" / doubtful[0]["crop"]).is_file())
        self.assertIn("boards: 0 read, 1 doubtful (unknown: 1)", self.out)
        self.assertIn("clusters: two readings agree 6 of 7", self.out)
        self.assertIn("squares: two readings agree 5 of 6", self.out)
        ruling = self.tmp / "r.json"
        ruling.write_text(json.dumps({"version": 1, "labels": {ids["ann"]: {"unit": 11}}}), encoding="utf-8")
        rows, doubtful = self.apply(scan, a, b, "--resolved", ruling)
        self.assertEqual((len(rows), doubtful), (1, []))
        self.assertEqual(list((self.tmp / "rows").glob("doubtful-*.png")), [])

    def test_missing_crop_picture(self):
        scan, ids = self.scanned(self.TEAM)
        a = self.labels("a.json", ids, {"ann": {"state": "unknown"}})
        (self.tmp / "collection/Testboss/endless/t-2030-01-02.png").unlink()
        self.apply(scan, a, a, code=2)
        self.assertIn("t-2030-01-02.png", self.err)
        self.assertFalse((self.tmp / "rows/r.jsonl").exists())

    def test_unused_labels_are_counted_and_a_missing_one_is_refused(self):
        scan, ids = self.scanned(self.TEAM)
        a = self.labels("a.json", {**ids, "fay": "0123456789"})
        self.apply(scan, a, a)
        self.assertIn("labels not used by this scan: 1", self.out)
        b = self.labels("b.json", ids, {"cat": None})
        for first, second, which in ((b, a, "--labels"), (a, b, "--second")):
            self.apply(scan, first, second, code=2)
            self.assertIn(f"{which} has no label for group {ids['cat']}", self.err)

    def test_bad_labels_are_refused_by_name(self):
        scan, ids = self.scanned(self.TEAM)
        good = self.labels("a.json", ids)
        for label, message in (({"unit": 11, "name": "x"}, "unknown key 'name'"), ({"unit": 999}, "unknown unit 999"),
                               ({"artifact": 999}, "unknown artifact 999"), ({"unit": "11"}, "a label is"),
                               ({"state": "grey"}, "a label is"), ({"unit": 11, "of": 12}, "not a second unit of 12"),
                               ({"artifact": 7}, "a square group cannot take the label 'artifact'")):
            self.apply(scan, self.labels("b.json", ids, {"ann": label}), good, code=2)
            self.assertIn(message, self.err)
        twice = self.tmp / "twice.json"
        twice.write_text('{"version": 1, "labels": {"x": {"unit": 11}, "x": {"unit": 12}}}', encoding="utf-8")
        self.apply(scan, twice, good, code=2)
        self.assertIn("'x' is there twice", self.err)

    def test_board_rules(self):
        four = {k: v for k, v in self.TEAM.items() if k not in ("1", "6")}
        six = {**self.TEAM, "6": "fay"}
        for team, changes, reason in (
                (four, None, "not 5 heroes"), (six, None, "not 5 heroes"),
                (self.TEAM, {"bob": {"unit": 11}}, "a unit twice"),
                (self.TEAM, {"eve": {"unit": 16}}, "a second unit without its hero"),
                (self.TEAM, {"ann": {"state": "mixed"}}, "mixed"), (self.TEAM, {"cup": {"state": "unknown"}}, "unknown"),
                (self.TEAM, {"ann": {"state": "dim"}}, "not 5 heroes")):
            scan, ids = self.scanned(team)
            a = self.labels("a.json", ids, changes)
            rows, doubtful = self.apply(scan, a, a)
            self.assertEqual((rows, [d["reason"] for d in doubtful]), ([], [reason]), changes)

    def test_dim_and_empty_cells_are_left_out(self):
        scan, ids = self.scanned(self.TEAM)
        a = self.labels("a.json", ids, {"sub": {"state": "dim"}, "cup": {"state": "empty"}})
        rows, _ = self.apply(scan, a, a)
        self.assertEqual((len(rows[0]["units"]), rows[0]["artifact"]), (5, 0))

    def test_unknown_boss_exits_1(self):
        scan, ids = self.scanned(self.TEAM, boss="Nobody")
        a = self.labels("a.json", ids)
        rows, doubtful = self.apply(scan, a, a, code=1)
        self.assertEqual((rows, [d["reason"] for d in doubtful]), ([], ["unknown boss"]))

    def test_a_path_with_no_date(self):
        scan, ids = self.scanned(self.TEAM, name="nodate.png")
        a = self.labels("a.json", ids)
        self.apply(scan, a, a, code=2)
        self.assertIn("Testboss/endless/nodate.png", self.err)

    def test_no_site_cache_and_out_in_the_repository(self):
        scan, ids = self.scanned(self.TEAM)
        a = self.labels("a.json", ids)
        inside = paths.REPO_ROOT / "rows-test" / "r.jsonl"
        for args in (["apply", scan, "--labels", a, "--second", a, "--out", inside, "--site", self.tmp / "site"],
                     ["reference", "--out", inside, "--site", self.tmp / "site"]):
            code, _, err = self.run_cli(*args)
            self.assertEqual(code, 2)
            self.assertIn("inside the source tree", err)
        self.assertFalse(inside.parent.exists())
        for args in (["apply", scan, "--labels", a, "--second", a, "--out", self.tmp / "r.jsonl"],
                     ["reference", "--out", self.tmp / "ref"]):
            code, _, err = self.run_cli(*args, "--site", self.tmp / "nowhere")
            self.assertEqual(code, 2)
            self.assertIn("python -m tools.web build", err)

    def test_stats(self):
        scan, ids = self.scanned(self.TEAM)
        a = self.labels("a.json", ids)
        self.apply(scan, a, a)
        history = self.tmp / "history"
        history.mkdir()
        con = sqlite3.connect(history / "battles.db")
        con.execute("CREATE TABLE share_lineups (type INTEGER, grp INTEGER, units TEXT)")
        same = [[1, [["hero", h, q, None] for q, h in enumerate((11, 12, 13, 14, 15), 1)]]]
        con.execute("INSERT INTO share_lineups VALUES (1, 502, ?)", (json.dumps(same),))
        con.commit()
        con.close()
        args = ["stats", self.tmp / "rows/r.jsonl", "--site", self.tmp / "site", "--history-dir", history]
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines(), [
            "Testboss: pictures 1, boards 1, distinct heroes 5",
            "bosses with a stored table: 0 of 0",
            "boards whose heroes equal a stored shared lineup of the same boss: 1 of 1 (squares equal: 1)"])
        code, out, _ = self.run_cli(*args, "--boards", "some/where/t-2030-01-02.png")
        self.assertEqual(out, "board 1: Ann @1, Bob @2, Cat @3, Dan @4, Eve @5, Eve (second unit) @6; artifact: Cup\n")

    def test_reference(self):
        icons = self.tmp / "art" / "icons"
        icons.mkdir(parents=True)
        for name in ("a.png", "cup.png"):
            block(name).save(icons / name)
        code, out, err = self.run_cli("reference", "--out", self.tmp / "ref", "--site", self.tmp / "site", "--art",
                                      self.tmp / "art")
        self.assertEqual(code, 0, err)
        # 8 and 7 share an icon; 9 has no file
        self.assertIn("units: 7 (6 with no picture); artifacts: 1 pictures (1 ids with no picture file)", out)
        for name in ("reference-heroes-1.png", "reference-artifacts-1.png"):
            with Image.open(self.tmp / "ref" / name) as sheet:
                self.assertLessEqual(sheet.width, 1000)
                self.assertLessEqual(sheet.height, 2000)


if __name__ == "__main__":
    unittest.main()
