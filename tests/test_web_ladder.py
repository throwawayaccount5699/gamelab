"""OPT-66 step 4: `gamelab.web.ladder`, the "Copied teams" panel of the stage page.

The cache is tests/test_web_server.py's synthetic one (invented stages, units and names); the stage files are built by
`gamelab.ladder.stage_doc` from hand-written rows in a temp folder (made-up hero and artifact ids, no player's id). No
server is started: the page is `pages.stage_page` called directly. One test reads real data: it renders the panel for
every stage file of the site's account and is skipped without a ladder folder in the work folder."""
import ast
import contextlib
import io
import json
import os
import re
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab import ladder
from gamelab.web import art, levels, pages, server, store
from gamelab.web import ladder as copied
from gamelab.web.data import Site
from tests import test_web_server as _ws
from tests.test_web_hero_pages import png_bytes
from tools import web

ACCT = "tester"
TEAM = [7301, 7302, 7303, 7304, 7305]  # made-up heroes; 7303 has no English name, 7304's needs escaping
SUB, ART, ART_UNNAMED = 7390, 7700, 7701
NAMES = [("unit", 7301, "Alda", "en", "c7301"), ("unit", 7302, "Bren", "en", "c7302"),
         ("unit", 7303, "中文名", "miss", "code7303"), ("unit", 7304, "Cole & Co", "en", "c7304"),
         ("unit", 7305, "Dane", "en", "c7305"), ("unit", SUB, "Subby", "en", "c7390"),
         ("artifact", ART, "Orb of Tests", "en", "")]
SQUARES = {"1": [-8, -11], "2": [-7, -11], "3": [-6, -11], "4": [-5, -11], "5": [-4, -11], "6": [-8, -10],
           "7": [-7, -10], "8": [-6, -10], "9": [-5, -10], "10": [-4, -10], "11": [-3, -10], "12": [-8, -12],
           "13": [-7, -12]}
LOGIN = 1_766_000_000_000  # a server time in milliseconds, made up
INPUTS = {"acct": ACCT, "uid": 0, "state": "s1", "login_ms": LOGIN, "pack_hash": "p", "engine_digest": "e",
          "code_digest": "c", "ults": "backstage", "buff": [], "seeds": [11, 12, 13], "forms": "0f" * 8,
          "played": "1a" * 8, "expired": [],
          "played_at": 1}
CJK = "[⺀-鿿]"
PANEL = re.compile(r'<details class="panel" id="copied".*?</details>', re.S)


def battles(results, ms=40000):
    return [{"seed": 11 + i, "result": r, "damage": 100, "ms": None if r is None else ms,
             "secs": None if r is None else ms // 1000} for i, r in enumerate(results)]


def row(fid, case="ok", copy_wins=5, copy_tries=10, **more):
    r = {"id": fid, "source": "record", "case": case, "copy_wins": copy_wins, "copy_tries": copy_tries, "control": 0}
    if case == "ok":
        r.update({"team": list(TEAM), "squares": [1, 2, 3, 4, 5], "pet_squares": [], "artifact": ART,
                  "artifact_level": 30, "artifact_from": "record", "moved": 0, "ignored_subs": 0, "exact": True,
                  "hired": [], "hire_ends": None})
    r.update(more)
    return r


def doc(rows, played, stage=101, **inputs):
    return ladder.stage_doc(stage, 3, "regular AFK", 2, 1, 1101, 4, {**INPUTS, **inputs}, rows,
                            {k: battles(v) for k, v in played.items()}, {"verdict": "none", "fresh": False})


def won(stage=101, **more):
    """A stage where formation `a` wins every battle and `b` one of three."""
    return doc([row("a", **more), row("b", team=TEAM[::-1])], {"a": (1, 1, 1), "b": (1, 0, 0)}, stage=stage)


def text(html_):
    return re.sub(r"<[^>]*>", " ", html_)


def render_all(app, root):
    """(panels rendered, valid stage files, files that are none) of the folder of the site's account under `root`."""
    files = sorted((Path(root) / str(app.site.name) / "stages").glob("*.json"))
    stages = [int(f.stem) for f in files if f.stem.isdigit() and copied.load(root, app.site.name, int(f.stem))]
    done = 0
    for stage in stages:
        got = app.db.execute("SELECT json FROM enemies WHERE stage=?", (stage,)).fetchone()
        lineup = json.loads(got[0]) if got else None
        names = pages.names_of(app.db, "unit", [u["tid"] for u in (lineup["units"] if lineup else [])])
        done += bool(copied.panel_html(app, stage, lineup, names))
    return done, len(stages), len(files) - len(stages)


class Fx(_ws.Served):
    """The served fixture without a server: stage 1 (saved by `a.json`) made a cache stage, 13 squares, the names of
    the made-up units, and a ladder root in the temp folder."""

    def setUp(self):
        super().setUp()
        self.db.execute("INSERT INTO stages VALUES (1, 7, 3, 1, 'regular AFK', 'left', 'ASSUMED', 1001, 4, 55)")
        self.db.execute("INSERT INTO enemies VALUES (1, ?)", (json.dumps(_ws.probe(None, 1, 1)),))
        self.db.executemany("INSERT INTO names VALUES (?,?,?,?,?)", NAMES)
        store.set_meta(self.db, squares=json.dumps(SQUARES))
        self.db.commit()
        self.root = Path(self._tmp.name) / "ladder"

    def make(self, root=True, name=ACCT, pack="p"):
        site = Site(self.db, self.lineup, self.hist, self.recheck_dir, self.share, engine="e" * 16, pack=pack, name=name)
        self.addCleanup(site.close)
        app = server.App(self.db, site, self.share)
        if root:
            app.ladder_root = self.root
        return app

    def put(self, d=None, stage=None, name=ACCT, raw=None):
        folder = self.root / name / "stages"
        folder.mkdir(parents=True, exist_ok=True)
        data = raw if raw is not None else json.dumps(d).encode("utf-8")
        (folder / f"{d['stage'] if stage is None else stage}.json").write_bytes(data)

    def page(self, app, stage=101, query=None):
        with app.lock:
            return pages.stage_page(app, stage, query)

    def panel(self, app, stage=101, query=None):
        """The panel's HTML on the stage page, or None when the page has none."""
        m = PANEL.search(self.page(app, stage, query))
        return m.group(0) if m else None

    def art_on(self, app, tids):
        root = Path(self._tmp.name) / "art"
        for d in ("u", "f", "a"):
            (root / d).mkdir(parents=True)
        units = {}
        for t in tids:
            (root / "u" / f"{t}.png").write_bytes(png_bytes())
            (root / "f" / f"{t}.png").write_bytes(png_bytes())
            units[t] = {"icon": f"u/{t}.png", "faction": f"f/{t}.png"}
        (root / "a" / "orb.png").write_bytes(png_bytes())
        app.art_root = root
        app.art = art.load(_ws.ArtRoute._memory(art.art_meta(units, {ART: "a/orb.png"}, {}, 0)))


class NoPanel(Fx):
    def test_without_a_ladder_root_the_page_is_what_it_was(self):
        app = self.make(root=False)
        plain = self.page(app)
        self.put(won())  # a valid file changes nothing while the App has no root
        self.assertEqual(self.page(app), plain)
        app.ladder_root = None
        self.assertEqual(self.page(app), plain)
        app.ladder_root = self.root
        with_panel = self.page(app)
        got = PANEL.findall(with_panel)
        self.assertEqual(len(got), 1)
        self.assertEqual(with_panel.replace(got[0], ""), plain)  # the panel is the page's only difference

    def test_a_root_with_no_file_for_the_stage(self):
        plain = self.page(self.make(root=False))
        app = self.make()
        self.assertEqual(self.page(app), plain)  # no folder at all
        self.put(won(stage=100))
        self.assertEqual(self.page(app), plain)  # a file of another stage only
        self.assertIsNotNone(self.panel(app, 100))

    def test_a_file_that_is_not_a_valid_stage_file_gives_no_panel(self):
        good = won()
        plain = self.page(self.make(root=False))
        app = self.make()
        loser = doc([row("a")], {"a": (0, 0, 0)})
        bad = {
            "another version": json.dumps(dict(good, version=2)).encode(),
            "truncated": json.dumps(good).encode()[:-40],
            "empty": b"",
            "not UTF-8": b"\xff\xfe{}",
            "not an object": b"[1, 2]",
            "another stage's document": json.dumps(won(stage=100)).encode(),
            "formations out of rank order": json.dumps(dict(good, formations=good["formations"][::-1])).encode(),
            "teams that are not the pick": json.dumps(dict(loser, teams=good["teams"])).encode(),
            "a status that is no status": json.dumps(dict(good, status="won")).encode(),
            "no inputs": json.dumps({k: v for k, v in good.items() if k != "inputs"}).encode(),
        }
        for what, raw in bad.items():
            with self.subTest(what):
                self.put(stage=101, raw=raw)
                self.assertIsNone(copied.load(self.root, ACCT, 101))
                self.assertEqual(self.page(app), plain)
        self.put(good)
        self.assertIsNotNone(self.panel(app))  # the same App shows the panel once the file is valid

    def test_a_folder_in_the_files_place_and_another_accounts_file(self):
        (self.root / ACCT / "stages" / "101.json").mkdir(parents=True)
        self.put(won(), name="other")
        app = self.make()
        self.assertIsNone(self.panel(app))
        self.assertIsNotNone(self.panel(self.make(name="other")))

    def test_load(self):
        d = won()
        self.put(d)
        self.assertEqual(copied.load(self.root, ACCT, 101), json.loads(json.dumps(d)))
        self.assertEqual(copied.load(str(self.root), ACCT, 101)["stage"], 101)
        for root, name, stage in ((None, ACCT, 101), (self.root, None, 101), (self.root, "", 101),
                                  (self.root, f"{ACCT}/stages/..", 101), (self.root, "..", 101),
                                  (self.root, ACCT, 102), (self.root / "nope", ACCT, 101)):
            self.assertIsNone(copied.load(root, name, stage), (name, stage))

    def test_no_account_name_gives_no_panel(self):
        self.put(won())
        self.assertIsNone(self.panel(self.make(name=None)))


class Statuses(Fx):
    def head(self, html_):
        return html_[:html_.index("</summary>")]

    def test_every(self):
        self.put(won())
        got = self.panel(self.make())
        self.assertEqual(ladder.check_doc(won())["status"], "every")
        self.assertIn('<details class="panel" id="copied" open data-key="copied">', got)
        self.assertIn('<h2>Copied teams</h2><span class="count">2</span>', self.head(got))
        self.assertIn("Won 3 of 3 test battles, 40.0 s on average", got)
        self.assertEqual(got.count('<svg class="field"'), 1)
        self.assertIn('data-foes="2" data-own="5"', got)
        self.assertEqual(got.count("<tr><td>"), 2)
        rows = re.findall(r'data-label="Won">([^<]*)</td><td class="n" data-label="Seconds">([^<]*)</td>'
                          r'<td class="n" data-label="Copied by others">([^<]*)</td><td>([^<]*)</td>', got)
        self.assertEqual(rows, [("3 of 3", "40.0", "5 of 10", ""), ("1 of 3", "40.0", "5 of 10", "")])
        self.assertNotIn("None of the", got)

    def test_some(self):
        d = doc([row("a"), row("b")], {"a": (0, 1, 0), "b": (0, 0, 0)})
        self.assertEqual(d["status"], "some")
        self.put(d)
        got = self.panel(self.make())
        self.assertIn(' id="copied" open ', got)
        self.assertIn("Won 1 of 3 test battles, 40.0 s on average", got)
        self.assertIn('data-label="Won">0 of 3</td><td class="n" data-label="Seconds">-</td>', got)

    def test_none(self):
        d = doc([row("a"), row("b")], {"a": (0, 0, 0), "b": (0, 0, 0)})
        self.assertEqual((d["status"], d["teams"]), ("none", []))
        self.put(d)
        got = self.panel(self.make())
        self.assertIn('<details class="panel" id="copied" data-key="copied">', got)  # closed
        self.assertIn("<p>None of the 2 teams won a test battle.</p>", got)
        self.assertNotIn("stagecard", got)
        self.assertNotIn("<svg", got)
        self.assertEqual(got.count("<tr><td>"), 2)

    def test_errors(self):
        d = doc([row("a")], {"a": (None, None, None)})
        self.assertEqual(d["status"], "errors")
        self.put(d)
        got = self.panel(self.make())
        self.assertIn('<details class="panel" id="copied" data-key="copied">', got)
        self.assertIn('<span class="count">1</span>', self.head(got))
        self.assertIn('data-label="Won">0 of 3</td>', got)
        self.assertNotIn("<svg", got)

    def test_errors_says_so_in_one_line_with_the_files_count_and_keeps_its_rows(self):
        d = doc([row("a"), row("b", team=TEAM[::-1])], {"a": (None, None, None), "b": (None, None, None)})
        self.assertEqual((d["status"], [r["errors"] for r in d["formations"]]), ("errors", [3, 3]))
        self.put(d)
        got = self.panel(self.make())
        line = "<p>The test battles of this stage had engine errors: 6 of 6 did not finish, so this result is incomplete.</p>"
        self.assertEqual(got.count(line), 1)
        self.assertEqual(got.count("had engine errors"), 1)
        self.assertEqual(self.notes(got), ["engine errors: 3 of 3 test battles did not finish"] * 2)
        self.assertEqual(got.count("<tr><td>"), 2)  # the rows the file has are still shown
        self.assertLess(got.index("</table>"), got.index(line))
        self.assertNotIn("None of the", got)
        for other in (won(), doc([row("a")], {"a": (0, 0, 0)}), doc([row("a", "unowned")], {}),
                      doc([row("a"), row("b")], {"a": (0, None, 0), "b": (None, None, None)})):  # `none`: not all errors
            with self.subTest(other["status"]):
                self.assertNotEqual(other["status"], "errors")
                self.put(other)
                self.assertNotIn("had engine errors", self.panel(self.make()))

    def notes(self, got):
        return re.findall(r'data-label="Copied by others">[^<]*</td><td>([^<]*)</td>', got)

    def test_a_row_with_engine_errors_says_so_on_a_stage_that_is_won(self):
        d = doc([row("a"), row("b", exact=False), row("c")],
                {"a": (1, 1, 1), "b": (1, None, 0), "c": (None, None, None)})
        self.assertEqual(d["status"], "every")
        self.put(d)
        got = self.panel(self.make())
        self.assertEqual(self.notes(got), ["", "not an exact copy, engine errors: 1 of 3 test battles did not finish",
                                           "engine errors: 3 of 3 test battles did not finish"])
        self.assertIn('data-label="Won">0 of 3</td>', got)  # the row that always errors is told from a lost one

    def test_no_engine_error_adds_nothing_to_the_table(self):
        self.put(won())
        got = self.panel(self.make())
        self.assertNotIn("engine errors", got)
        self.assertEqual(re.findall(r'<td class="n" data-label="Won">.*?</tr>', got),
                         [f'<td class="n" data-label="Won">{w} of 3</td><td class="n" data-label="Seconds">40.0</td>'
                          '<td class="n" data-label="Copied by others">5 of 10</td><td></td></tr>' for w in (3, 1)])

    def test_unplayed(self):
        d = doc([row("a", "unowned"), row("b", "multi_team"), row("c", "unowned"), row("d", "<b>new</b>"),
                 row("e", "expired_hire")], {})
        self.assertEqual(d["status"], "unplayed")
        self.put(d)
        got = self.panel(self.make())
        self.assertIn('<details class="panel" id="copied" data-key="copied">', got)
        self.assertIn('<span class="count">0</span>', self.head(got))
        self.assertIn("<p>None of the 5 stored teams can be fielded: more than one team (1), a hero this account does "
                      "not have (2), a hired hero whose hire has ended (1), another reason (1).</p>", got)
        self.assertNotIn("<table", got)
        self.assertNotIn("new", got)  # a case this module has no words for is not printed

    def test_every_case_of_the_file_has_words(self):
        self.assertEqual(set(copied.WHY), set(ladder.CASES) - {"ok"})


class Pick(Fx):
    def test_a_pick_with_pet_squares(self):
        self.put(won(pet_squares=[12, 13]))
        got = self.panel(self.make())
        self.assertIn('data-foes="2" data-own="7"', got)
        pets = re.findall(r'<g class="tok own pet" data-tid="([0-9]+)" font-size="[0-9.]+"><title>([^<]*)</title>', got)
        self.assertEqual(sorted(pets), [("0", "Pet"), ("0", "Pet&#x27;s second unit")])
        self.assertEqual(got.count('<polygon class="hex own"'), 7)
        self.assertNotIn("not drawn on the board", got)
        self.put(won())
        self.assertNotIn('class="tok own pet"', self.panel(self.make()))

    def test_an_extra_unit_is_named_from_the_cache_or_drawn_unnamed(self):
        self.put(won(squares=[1, 2, 3, 4, 5, 6]))
        app = self.make()
        got = self.panel(app)  # the cache lists no extra unit for these heroes
        self.assertIn('data-own="6"', got)
        self.assertIn('data-tid="0" font-size', got)
        self.assertIn("<title>Extra unit</title>", got)
        self.db.execute("INSERT INTO heroes VALUES (?, ?)", (TEAM[0], json.dumps({"id": TEAM[0], "subs": [SUB]})))
        self.db.commit()
        got = self.panel(app)
        self.assertIn(f'<g class="tok own" data-tid="{SUB}"', got)
        self.assertIn("<title>Subby</title>", got)
        self.assertRegex(got, rf'<div class="hcard pet" data-tid="{SUB}"')
        self.assertNotIn("Extra unit", got)
        self.assertIn('<div class="team" data-heroes="5">', got)

    def test_a_square_the_cache_lacks_is_said_and_not_drawn(self):
        self.put(won(squares=[1, 2, 3, 4, 99]))
        got = self.panel(self.make())
        self.assertIn('data-own="4"', got)
        self.assertIn("This cache has no square for 1 of 5 units of this team", got)

    def test_without_squares_the_table_renders_without_the_board(self):
        self.put(won())
        app = self.make()
        app.squares = None
        got = self.panel(app)
        self.assertNotIn("<svg", got)
        self.assertIn("Won 3 of 3 test battles, 40.0 s on average", got)
        self.assertIn('<div class="team" data-heroes="5">', got)
        self.assertEqual(got.count("<tr><td>"), 2)

    def test_the_artifact(self):
        app = self.make()
        for more, want in (({}, '<span class="nm">Orb of Tests</span> <span class="lv">+30</span>'),
                           ({"artifact": ART_UNNAMED, "artifact_level": None}, f'<span class="nm">artifact {ART_UNNAMED}</span></div>'),
                           ({"artifact": None, "artifact_level": None, "artifact_from": "template"},
                            '<span class="nm">No artifact</span></div>')):
            with self.subTest(want):
                self.put(won(**more))
                self.assertIn(f'<div class="artifact">{want}', self.panel(app))

    def test_notes_and_copy_counts(self):
        d = doc([row("a", exact=False, moved=1), row("b", hired=[TEAM[1]]),
                 row("c", exact=False, hired=[TEAM[1]], copy_wins=None, copy_tries=None)],
                {"a": (1, 1, 1), "b": (1, 1, 0), "c": (1, 0, 0)})
        self.put(d)
        got = self.panel(self.make())
        cells = re.findall(r'data-label="Copied by others">([^<]*)</td><td>([^<]*)</td>', got)
        self.assertEqual(cells, [("5 of 10", "not an exact copy"), ("5 of 10", "hired hero"),
                                 ("- of -", "not an exact copy, hired hero")])

    def notes(self, app):
        return re.findall(r'data-label="Copied by others">[^<]*</td><td>([^<]*)</td>', self.panel(app))

    def test_the_note_says_when_a_hired_heros_hire_has_ended(self):
        """Step 3b: a row's `hire_ends` against the clock (`app.ladder_now`, else this computer's)."""
        end = LOGIN // 1000 + 86400
        d = doc([row("a", hired=[TEAM[1]], hire_ends=end),
                 row("b", exact=False, hired=[TEAM[1], TEAM[2]], hire_ends=end + 10),
                 row("c", hired=[TEAM[1]]),  # a hired hero whose end the file does not know
                 row("d", team=TEAM[::-1])],
                {"a": (1, 1, 1), "b": (1, 1, 0), "c": (1, 0, 0), "d": (0, 0, 0)})
        self.put(d)
        app = self.make()
        ended = "hired hero, the hire has ended"
        for now, want in ((end - 5, ["hired hero", "not an exact copy, hired hero", "hired hero", ""]),
                          (end, ["hired hero", "not an exact copy, hired hero", "hired hero", ""]),  # strict
                          (end + 1, [ended, "not an exact copy, hired hero", "hired hero", ""]),
                          (end + 10, [ended, "not an exact copy, hired hero", "hired hero", ""]),
                          (end + 11, [ended, "not an exact copy, " + ended, "hired hero", ""])):
            app.ladder_now = now
            self.assertEqual(self.notes(app), want, now)
        del app.ladder_now  # the computer's clock
        with mock.patch.object(copied.time, "time", return_value=end + 1.5):
            self.assertEqual(self.notes(app)[0], ended)
        with mock.patch.object(copied.time, "time", return_value=float(end)):
            self.assertEqual(self.notes(app)[0], "hired hero")
        got = self.panel(app)
        self.assertNotIn(str(end), got)  # the end is judged, never printed

    def test_a_file_of_the_first_run_gives_no_panel(self):
        d = won()
        self.put(d)
        app = self.make()
        self.assertIsNotNone(self.panel(app))
        for r in d["formations"]:
            del r["hire_ends"]
        self.put(d)
        self.assertIsNone(self.panel(app))
        d = won()
        del d["inputs"]["expired"]
        self.put(d)
        self.assertIsNone(self.panel(app))


class Words(Fx):
    def test_it_says_copied_not_searched_and_names_the_account_and_the_login(self):
        self.put(won())
        got = text(self.panel(self.make()))
        self.assertIn(f"played with the heroes of {ACCT} as they were at the login of {levels.ms_text(LOGIN)}: copied, not searched.", got)
        self.assertIn("the owner's hero builds, pets and artifact level are not copied", got)
        self.assertIn("one of 3 seeds, not the game's seed", got)

    def test_a_file_of_another_login_is_shown_with_its_own_date_and_nothing_else(self):
        old_ms = LOGIN - 20 * 86_400_000
        old = doc([row("a")], {"a": (1, 1, 1)}, login_ms=old_ms, state="s0")
        new = doc([row("a")], {"a": (1, 1, 1)})
        self.assertEqual((ladder.is_fresh(old, INPUTS), ladder.is_fresh(new, INPUTS)), (False, True))
        app = self.make()
        self.put(old)
        stale = self.panel(app)
        self.put(new)
        fresh = self.panel(app)
        self.assertIn(f"the login of {levels.ms_text(old_ms)}", stale)
        self.assertNotEqual(levels.ms_text(old_ms), levels.ms_text(LOGIN))
        self.assertEqual(stale.replace(levels.ms_text(old_ms), levels.ms_text(LOGIN)), fresh)

    def test_a_login_time_that_is_no_time(self):
        self.put(doc([row("a")], {"a": (1, 1, 1)}, login_ms=-1))
        self.assertIn(f"the heroes of {ACCT} as they were at a login of unknown date:", self.panel(self.make()))

    def test_a_unit_with_no_english_name_and_escaping(self):
        self.put(won())
        got = self.panel(self.make())
        self.assertNotRegex(got, CJK)
        self.assertNotIn("code7303", got)
        self.assertIn('<span class="chip" data-tid="7303" title="an unnamed unit">an unnamed unit</span>', got)
        self.assertRegex(got, r'<g class="tok own" data-tid="7303" font-size="[0-9.]+"><title>an unnamed unit</title>')
        self.assertIn("Cole &amp; Co", got)
        self.assertNotIn("Cole & Co", got)
        for bad in ("style=", "<style", "<script"):
            self.assertNotIn(bad, got)

    def test_the_account_name_is_escaped(self):
        self.put(won(), name="a&b")
        got = self.panel(self.make(name="a&b"))
        self.assertIn("the heroes of a&amp;b as they were at", got)
        self.assertNotIn("a&b", got)

    def test_without_an_art_map_chips_fall_back_to_names_and_a_hero_id_is_only_in_data_tid(self):
        self.put(won(pet_squares=[12]))
        got = self.panel(self.make())
        self.assertIn('<span class="chip" data-tid="7301" title="Alda">Alda</span>', got)
        self.assertNotIn("<img", got)
        self.assertNotIn("<image", got)
        rest = re.sub(r'data-tid="[0-9]+"', "", got)
        for t in TEAM:
            self.assertEqual(got.count(f'data-tid="{t}"'), 4, t)  # a tile, a card and one chip in each of two rows
            self.assertNotRegex(rest, rf"(?<![0-9.]){t}(?![0-9])")

    def test_with_an_art_map_chips_and_tiles_are_portraits_and_no_id_is_text(self):
        self.put(won())
        app = self.make()
        self.art_on(app, TEAM[:4])
        got = self.panel(app)
        self.assertIn('<img class="chip" data-tid="7301" src="/art/unit/7301" alt="Alda" title="Alda" loading="lazy">', got)
        self.assertIn('<span class="chip" data-tid="7305" title="Dane">Dane</span>', got)  # no file for this one
        self.assertIn('<image class="face" href="/art/unit/7301"', got)
        self.assertIn('<div class="artifact"><img src="/art/fairy/7700" alt="" loading="lazy">', got)
        shown = text(got)
        for t in TEAM:
            self.assertNotIn(str(t), shown)

    def test_a_hero_the_cache_has_links_to_its_page(self):
        self.db.execute("INSERT INTO heroes VALUES (?, ?)", (TEAM[1], json.dumps({"id": TEAM[1], "subs": []})))
        self.db.commit()
        self.put(won())
        got = self.panel(self.make())
        self.assertIn(f'<a href="/hero/{TEAM[1]}"><g class="tok own" data-tid="{TEAM[1]}"', got)
        self.assertNotIn(f'/hero/{TEAM[0]}"', got)


class Stale(Fx):
    """Steps 4b and 4c: the one line of a file no run has checked with the site's login, or of another pack. The cache's `account_*` meta stand for the
    newest login the site's roster was built from; the Site's `pack` for the current pack."""
    OLD_MS = LOGIN - 20 * 86_400_000
    LOGIN_LINE = (f'<p data-stale="login">Not checked with the newest login the site holds ({levels.ms_text(LOGIN)}). '
                  "Run the ladder again.</p>")
    PACK_LINE = ('<p data-stale="pack">Out of date: these teams were played with another pack than the site holds. '
                 "Run the ladder again.</p>")

    def site_has(self, state=None, ms=None, name=ACCT):
        """Set the cache's account meta (None: the cache has none of it)."""
        self.db.execute("DELETE FROM meta WHERE key IN ('account_name', 'account_state', 'account_login_ms')")
        if state is not None:
            store.set_meta(self.db, account_name=name, account_state=state, account_login_ms=ms)
        self.db.commit()

    def one(self, **inputs):
        return doc([row("a"), row("b", team=TEAM[::-1])], {"a": (1, 1, 1), "b": (1, 0, 0)}, **inputs)

    def test_a_fresh_file_renders_as_it_did_before_this_step(self):
        d = self.one()
        self.assertTrue(ladder.is_fresh(d, INPUTS))
        self.put(d)
        app = self.make()
        before = self.panel(app)  # a cache with no account state: the path of step 4, which judged nothing
        self.site_has("s1", LOGIN)
        got = self.panel(app)
        self.assertEqual(got, before)
        for new in ("data-stale", "Out of date", "Not checked", "engine errors", "Run the ladder"):
            self.assertNotIn(new, got)
        # what step 4 rendered for this file: the sentence, the pick's card with its one line, the table; nothing else
        self.assertEqual(re.findall(r"<p(?: [^>]*)?>", got), ["<p>", '<p class="sub">'])
        self.assertRegex(got, r'(?s)<div class="pbody"><p>Teams other players passed this stage with, [^<]*</p>'
                              r'<section class="stagecard copied">.*</section><table class="teams copied">.*</table></div>'
                              r"</details>$")

    def test_a_file_of_an_earlier_login_with_another_state_says_so_and_keeps_its_rows(self):
        old = self.one(login_ms=self.OLD_MS, state="s0")
        self.assertFalse(ladder.is_fresh(old, INPUTS))
        self.put(old)
        app = self.make()
        plain = self.panel(app)
        self.site_has("s1", LOGIN)
        got = self.panel(app)
        self.assertEqual(got.count(self.LOGIN_LINE), 1)
        self.assertEqual(got.count("data-stale"), 1)
        self.assertEqual(got.replace(self.LOGIN_LINE, ""), plain)  # the line is the only difference: every row stays
        self.assertEqual(got.count("<tr><td>"), 2)
        self.assertIn("Won 3 of 3 test battles", got)
        self.assertIn(f"</p>{self.LOGIN_LINE}<section", got)  # after the sentence, before the pick
        self.assertIn(f"the login of {levels.ms_text(self.OLD_MS)}", got)  # the file's own date is still named
        shown = text(got)
        for hidden in ("s0", "s1"):  # a state is an id: never text
            self.assertNotRegex(shown, rf"\b{hidden}\b")

    def test_a_file_of_an_earlier_login_with_the_same_state_says_so(self):
        self.put(self.one(login_ms=self.OLD_MS))
        self.site_has("s1", LOGIN)
        got = self.panel(self.make())
        self.assertEqual((got.count(self.LOGIN_LINE), got.count("data-stale")), (1, 1))
        self.assertEqual(got.count("<tr><td>"), 2)
        self.assertNotRegex(text(got), r"\bs1\b")
        self.site_has("s1", self.OLD_MS)  # as after a run: the file's login is the site's
        self.assertNotIn("data-stale", self.panel(self.make()))

    def test_a_stage_behind_the_accounts_position_gets_no_advice(self):
        old = self.one(login_ms=self.OLD_MS)  # stage number 2 of line 3, played with the account at stage 1
        self.put(old)
        self.site_has("s1", LOGIN)
        app = self.make()
        behind = ('<p data-stale="login">This stage is behind the account\'s position on its line: the file is of the '
                  f"login of {levels.ms_text(self.OLD_MS)}.</p>")
        other = dict(won(stage=100), number=3)
        for what, d in (("no later position", dict(other, position=1)), ("the stage is the position", dict(other, position=2)),
                        ("a position on another line", dict(other, position=3, line=4))):
            with self.subTest(what):
                self.put(d)
                self.assertIn(self.LOGIN_LINE, self.panel(app))
        self.put(dict(other, position=3))  # a run one stage further on this line
        got = self.panel(app)
        self.assertEqual((got.count(behind), got.count("data-stale"), got.count("Run the ladder")), (1, 1, 0))
        self.assertEqual(got.count("<tr><td>"), 2)
        self.put(stage=100, raw=b"{}")
        self.assertIn(self.LOGIN_LINE, self.panel(app))  # no readable file says that the account went on
        self.put(dict(old, position=3))  # a run that named this stage: its own file holds the position
        self.assertIn(behind, self.panel(app))
        self.site_has("s1", self.OLD_MS)
        self.assertNotIn("data-stale", self.panel(app))  # checked with the site's login: no line, as before

    def test_a_cache_with_no_account_meta_marks_nothing(self):
        self.put(self.one(login_ms=self.OLD_MS, state="s0"))
        self.site_has()
        self.assertNotIn("data-stale", self.panel(self.make()))

    def test_the_same_login_and_another_pack_is_the_pack_line(self):
        self.put(self.one(pack_hash="q"))
        self.site_has("s1", LOGIN)
        got = self.panel(self.make())
        self.assertEqual((got.count(self.PACK_LINE), got.count("data-stale")), (1, 1))

    def test_what_the_site_cannot_call_older_is_not_marked(self):
        app = self.make()
        cases = {
            "the cache's login": (self.one(), ("s1", LOGIN, ACCT), True),
            "a later login than the cache's": (self.one(login_ms=LOGIN + 1), ("s1", LOGIN, ACCT), True),
            "another state from a later login than the cache's": (self.one(state="s2", login_ms=LOGIN + 1), ("s1", LOGIN, ACCT), False),
            "another state at the cache's login time": (self.one(state="s2"), ("s1", LOGIN, ACCT), False),
            "the cache holds another account": (self.one(login_ms=self.OLD_MS, state="s0"), ("s1", LOGIN, "other"), False),
            "the cache's login time is no number": (self.one(login_ms=self.OLD_MS, state="s0"), ("s1", "None", ACCT), False),
        }
        for what, (d, meta, fresh) in cases.items():
            with self.subTest(what):
                self.assertEqual(ladder.is_fresh(d, INPUTS), fresh)
                self.put(d)
                self.site_has(*meta)
                self.assertNotIn("data-stale", self.panel(app))

    def test_a_cache_with_no_account_name_is_the_sites_account(self):
        self.put(self.one(login_ms=self.OLD_MS, state="s0"))
        self.site_has("s1", LOGIN, name="")  # the unlabelled account's cache (gamelab/web/data.py `resolve_account`)
        self.assertIn(self.LOGIN_LINE, self.panel(self.make()))

    def test_a_file_of_another_pack_says_so_and_keeps_its_rows(self):
        d = self.one(pack_hash="q")
        self.assertFalse(ladder.is_fresh(d, INPUTS))
        self.put(d)
        got = self.panel(self.make())
        self.assertEqual(got.count(self.PACK_LINE), 1)
        self.assertEqual(got.count("data-stale"), 1)
        self.assertEqual(got.count("<tr><td>"), 2)
        self.assertEqual(got.replace(self.PACK_LINE, ""), self.panel(self.make(pack="q")))
        self.assertNotIn("data-stale", self.panel(self.make(pack="")))  # a site with no pack hash judges no pack

    def test_one_line_for_a_file_that_is_both(self):
        self.put(self.one(login_ms=self.OLD_MS, state="s0", pack_hash="q"))
        self.site_has("s1", LOGIN)
        got = self.panel(self.make())
        self.assertEqual(got.count("data-stale"), 1)
        self.assertIn(self.LOGIN_LINE, got)

    def test_an_out_of_date_file_with_errors_has_both_lines(self):
        self.put(doc([row("a")], {"a": (None, None, None)}, login_ms=self.OLD_MS, state="s0"))
        self.site_has("s1", LOGIN)
        got = self.panel(self.make())
        self.assertIn(self.LOGIN_LINE, got)
        self.assertIn("engine errors: 3 of 3 did not finish", got)
        self.assertEqual(got.count("<tr><td>"), 1)


class Views(Fx):
    def setUp(self):
        super().setUp()
        self.simple("c.json")  # stage 1 has two saved teams; a.json's is the best
        self.put(won(stage=1))

    def test_the_panel_stands_after_saved_teams_and_before_enemies(self):
        body = self.page(self.make(), 1)
        at = [body.index(f'<details class="panel" id="{k}"') for k in ("teams", "copied", "enemies")]
        self.assertEqual(at, sorted(at))
        self.assertIn('</details><details class="panel" id="copied"', body)
        self.put(won())
        body = self.page(self.make(), 101)
        self.assertNotIn('id="teams"', body)  # a stage with no saved team: after the cards, before the enemies
        self.assertIn('<div class="details"><details class="panel" id="copied"', body)

    def test_the_default_view_the_board_view_and_a_named_team_view_show_the_same_panel(self):
        app = self.make()
        token = pages.team_token("c.json", 1)
        default = self.panel(app, 1)
        self.assertIsNotNone(default)
        for query in ({"view": ["board"]}, {"team": [token]}, {"team": [token], "view": ["board"]},
                      {"file": ["c.json"], "rank": ["1"]}):
            with self.subTest(query):
                body = self.page(app, 1, query)
                self.assertEqual(PANEL.findall(body), [default])
        self.assertIn("<h2>Saved team</h2>", self.page(app, 1, {"team": [token]}))  # that view draws the named team
        self.assertIsNone(self.page(app, 1, {"team": ["zzz"]}))  # an unknown team is still no page

    def test_the_saved_teams_table_is_not_the_copied_one(self):
        body = self.page(self.make(), 1)
        self.assertEqual(body.count('<table class="teams">'), 1)
        self.assertEqual(body.count('<table class="teams copied">'), 1)
        self.assertEqual(render_all(self.make(), self.root), (1, 1, 0))
        self.put(stage=100, raw=b"{}")
        self.put(won(), stage=102)  # another stage's document
        self.assertEqual(render_all(self.make(), self.root), (1, 1, 2))


class Module(unittest.TestCase):
    def test_it_imports_no_engine_and_no_tool(self):
        tree = ast.parse(Path(copied.__file__).read_text(encoding="utf-8"))
        seen = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                seen |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                seen |= {f"{node.module}.{a.name}" for a in node.names}
        self.assertEqual(seen, {"html", "json", "time", "collections.Counter", "pathlib.Path", "gamelab.ladder",
                                "gamelab.web.art", "gamelab.web.board", "gamelab.web.levels", "gamelab.web.pages"})


class Serve(unittest.TestCase):
    def test_serve_sets_the_ladder_root_to_the_main_work_folders_ladder(self):
        from gamelab.paths import WORK_DIR_NAME, main_checkout
        seen = []
        real = server.App

        def spy(*a, **kw):
            seen.append(real(*a, **kw))
            return seen[-1]
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}), \
                mock.patch.object(web, "_SET_BY_SETUP", None), mock.patch.object(server, "App", spy):
            db = store.open_store(d)
            store.set_meta(db, pack_hash="p", engine_digest="e")
            db.commit()
            db.close()
            web._open_app(type("Args", (), {"dir": d})())  # the App of `check`
            busy = socket.socket()  # a port in use: `serve` builds its App, cannot listen and returns
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    code = web.main(["serve", "--dir", d, "--port", str(busy.getsockname()[1])])
            finally:
                busy.close()
                for app in seen:
                    if getattr(app, "jobs", None):
                        app.jobs.stop()
                    app.site.close()
                    app.db.close()
        self.assertEqual(code, 2)
        self.assertEqual(len(seen), 2)
        self.assertFalse(hasattr(seen[0], "ladder_root"))  # `check` and the other commands: no panel
        self.assertEqual(seen[1].ladder_root, main_checkout().parent / WORK_DIR_NAME / "ladder")


class RealData(unittest.TestCase):
    def test_every_stage_file_of_the_account_renders_its_panel(self):
        from gamelab.paths import WORK_DIR_NAME, main_checkout
        work = main_checkout().parent / WORK_DIR_NAME
        root = work / "ladder"
        if not root.is_dir():
            self.skipTest("no ladder folder in the work folder: run tools.ladder first")
        with mock.patch.dict(os.environ), mock.patch.object(web, "_SET_BY_SETUP", web._SET_BY_SETUP), \
                contextlib.redirect_stderr(io.StringIO()):
            app, db = web._open_app(type("Args", (), {"dir": work / "web"})())
            if db is None:
                self.skipTest("no site cache in the work folder")
            try:
                app.ladder_root = root
                done, total, other = render_all(app, root)
                if not total:
                    self.skipTest("no valid stage file of the site's account: run tools.ladder")
            finally:
                app.site.close()
                db.close()
        print(f"ladder panels rendered: {done} of {total} (not valid stage files: {other})")
        self.assertEqual(done, total)


if __name__ == "__main__":
    unittest.main()
