"""OPT-66 step 4: `gamelab.web.ladder`, the "Copied teams" part of the stage page.

The cache is tests/test_web_server.py's synthetic one (invented stages, units and names); the stage files are built by
`gamelab.ladder.stage_doc` from hand-written rows in a temp folder (made-up hero and artifact ids, no player's id). No
server is started: the facts are those of `pages.stage_doc` called directly. One test reads real data: it renders the panel for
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
from html import unescape
from pathlib import Path
from unittest import mock

from gamelab import ladder
from gamelab.web import art, levels, pages, server, store, ui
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


def without(doc, *keys):
    """The document of a stage page without what a file of `keys` ("copied", "plan") says on it: that part, and the notes for the closed fold."""
    props = {k: v for k, v in doc["props"].items() if k not in keys}
    lines = [x for x in props["about"]["lines"] if not x.startswith(("Copied teams:", "Plan for the stages ahead:"))]
    return {**doc, "props": {**props, "about": {**props["about"], "lines": lines}}}


def render_all(app, root):
    """(panels rendered, valid stage files, files that are none) of the folder of the site's account under `root`."""
    files = sorted((Path(root) / str(app.site.name) / "stages").glob("*.json"))
    stages = [int(f.stem) for f in files if f.stem.isdigit() and copied.load(root, app.site.name, int(f.stem))]
    done = 0
    for stage in stages:
        done += bool(copied.stage_facts(app, stage))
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
            return pages.stage_doc(app, stage, query)

    def panel(self, app, stage=101, query=None):
        """What the stage page says of the copied teams, or None when it says nothing."""
        return self.page(app, stage, query)["props"]["copied"]

    def drawn(self, app, stage=101):
        """The words of that part, as React draws it."""
        got = ui.render(self.page(app, stage))
        return got[got.index('id="copied"'):got.index('id="enemies"')]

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
        self.assertIsNotNone(with_panel["props"]["copied"])
        self.assertEqual(without(with_panel, "copied"), without(plain, "copied"))  # it is the page's only difference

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
    def facts(self, d, status):
        self.assertEqual(ladder.check_doc(d)["status"], status)
        self.put(d)
        return self.panel(self.make())

    def rows(self, got):
        return [(r["won"], r["of"], r["secs"], r["others_won"], r["others_of"], r["exact"], r["hire"], r["errors"]) for r in got["rows"]]

    def test_every(self):
        got = self.facts(won(), "every")
        self.assertEqual((got["state"], got["stored"], got["battles"], got["errors"], got["why"]), ("won", 2, 3, None, []))
        self.assertEqual([got["pick"][k] for k in ("won", "of", "secs")], [3, 3, "40.0"])
        self.assertEqual([(u["kind"], u["number"], u["cell"]) for u in got["pick"]["units"]], [("hero", n, SQUARES[str(n)]) for n in range(1, 6)])
        self.assertEqual(self.rows(got), [(3, 3, "40.0", 5, 10, True, None, 0), (1, 3, "40.0", 5, 10, True, None, 0)])
        self.assertEqual([h["id"] for r in got["rows"] for h in r["heroes"]], TEAM + TEAM[::-1])

    def test_some(self):
        got = self.facts(doc([row("a"), row("b")], {"a": (0, 1, 0), "b": (0, 0, 0)}), "some")
        self.assertEqual((got["state"], got["pick"]["won"]), ("won", 1))
        self.assertEqual([(r["won"], r["secs"]) for r in got["rows"]], [(1, "40.0"), (0, None)])

    def test_none(self):
        got = self.facts(doc([row("a"), row("b")], {"a": (0, 0, 0), "b": (0, 0, 0)}), "none")
        self.assertEqual((got["state"], got["pick"], len(got["rows"])), ("none", None, 2))
        self.assertIn("None of the 2 teams won a test battle.", self.drawn(self.make()))

    def test_errors_keep_the_rows_and_give_the_files_count(self):
        got = self.facts(doc([row("a"), row("b", team=TEAM[::-1])], {"a": (None, None, None), "b": (None, None, None)}), "errors")
        self.assertEqual((got["state"], got["errors"], [r["errors"] for r in got["rows"]], got["pick"]), ("errors", {"n": 6, "of": 6}, [3, 3], None))
        said = self.drawn(self.make())
        self.assertIn("6 of 6 battles did not finish, so this result is incomplete.", said)
        self.assertNotIn("None of the", said)
        for other in (won(), doc([row("a")], {"a": (0, 0, 0)}), doc([row("a", "unowned")], {}),
                      doc([row("a"), row("b")], {"a": (0, None, 0), "b": (None, None, None)})):  # `none`: not all errors
            self.assertIsNone(self.facts(other, other["status"])["errors"], other["status"])

    def test_a_row_with_engine_errors_says_so_on_a_stage_that_is_won(self):
        got = self.facts(doc([row("a"), row("b", exact=False), row("c")], {"a": (1, 1, 1), "b": (1, None, 0), "c": (None, None, None)}), "every")
        self.assertEqual([(r["won"], r["exact"], r["errors"]) for r in got["rows"]], [(3, True, 0), (1, False, 1), (0, True, 3)])
        said = self.drawn(self.make())
        for want in ("Not an exact copy.", "1 of 3 battles did not finish.", "3 of 3 battles did not finish."):
            self.assertEqual(said.count(want), 1, want)

    def test_unplayed(self):
        got = self.facts(doc([row("a", "unowned"), row("b", "multi_team"), row("c", "unowned"), row("d", "<b>new</b>"), row("e", "expired_hire")], {}), "unplayed")
        self.assertEqual((got["state"], got["stored"], got["rows"]), ("unplayed", 5, []))
        self.assertEqual(got["why"], [{"text": copied.WHY["multi_team"], "count": 1}, {"text": copied.WHY["unowned"], "count": 2},
                                      {"text": copied.WHY["expired_hire"], "count": 1}, {"text": copied.OTHER_WHY, "count": 1}])
        self.assertNotIn("new", self.drawn(self.make()))  # a case this module has no words for is not printed

    def test_every_case_of_the_file_has_words(self):
        self.assertEqual(set(copied.WHY), set(ladder.CASES) - {"ok"})
class Pick(Fx):
    def units(self, **more):
        self.put(won(**more))
        return [(u["kind"], u["id"], u["name"], u["cell"]) for u in self.panel(self.make())["pick"]["units"]][5:]

    def test_a_pick_with_pet_squares(self):
        self.assertEqual(self.units(pet_squares=[12, 13]), [("pet", 0, "Pet", SQUARES["12"]), ("pet", 0, "Pet's second unit", SQUARES["13"])])
        self.assertEqual(self.units(), [])

    def test_an_extra_unit_is_named_from_the_cache_or_drawn_unnamed(self):
        self.assertEqual(self.units(squares=[1, 2, 3, 4, 5, 6]), [("sub", 0, "Extra unit", SQUARES["6"])])  # the cache lists none for these heroes
        self.db.execute("INSERT INTO heroes VALUES (?, ?)", (TEAM[0], json.dumps({"id": TEAM[0], "subs": [SUB]})))
        self.db.commit()
        self.assertEqual(self.units(squares=[1, 2, 3, 4, 5, 6]), [("sub", SUB, "Subby", SQUARES["6"])])

    def test_a_square_the_cache_lacks_is_said_and_not_drawn(self):
        self.put(won(squares=[1, 2, 3, 4, 99]))
        last = self.panel(self.make())["pick"]["units"][-1]
        self.assertEqual((last["square"], last["cell"]), (99, None))

    def test_without_squares_the_table_renders_without_the_board(self):
        self.put(won())
        app = self.make()
        app.squares = None
        got = self.panel(app)
        self.assertEqual(({u["cell"] and 1 for u in got["pick"]["units"]}, len(got["rows"])), ({None}, 2))
        self.assertNotIn("<svg", self.drawn(app))

    def test_the_artifact(self):
        app = self.make()
        for more, want in (({}, "Orb of Tests, level 30"), ({"artifact": ART_UNNAMED, "artifact_level": None}, f"Artifact {ART_UNNAMED}"),
                           ({"artifact": None, "artifact_level": None, "artifact_from": "template"}, "No artifact")):
            with self.subTest(want):
                self.put(won(**more))
                self.assertEqual(self.panel(app)["pick"]["artifact"], {"text": want, "icon": None})

    def test_notes_and_copy_counts(self):
        d = doc([row("a", exact=False, moved=1), row("b", hired=[TEAM[1]]),
                 row("c", exact=False, hired=[TEAM[1]], copy_wins=None, copy_tries=None)],
                {"a": (1, 1, 1), "b": (1, 1, 0), "c": (1, 0, 0)})
        self.put(d)
        self.assertEqual([(r["others_won"], r["others_of"], r["exact"], r["hire"]) for r in self.panel(self.make())["rows"]],
                         [(5, 10, False, None), (5, 10, True, "hired"), (None, None, False, "hired")])
        self.assertIn("– of –", self.drawn(self.make()))

    def notes(self, app):
        return [r["hire"] for r in self.panel(app)["rows"]]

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
        for now, want in ((end - 5, ["hired", "hired", "hired", None]), (end, ["hired", "hired", "hired", None]),  # strict
                          (end + 1, ["ended", "hired", "hired", None]), (end + 10, ["ended", "hired", "hired", None]),
                          (end + 11, ["ended", "ended", "hired", None])):
            app.ladder_now = now
            self.assertEqual(self.notes(app), want, now)
        del app.ladder_now  # the computer's clock
        with mock.patch.object(copied.time, "time", return_value=end + 1.5):
            self.assertEqual(self.notes(app)[0], "ended")
        with mock.patch.object(copied.time, "time", return_value=float(end)):
            self.assertEqual(self.notes(app)[0], "hired")
        self.assertNotIn(str(end), json.dumps(self.panel(app)))  # the end is judged, never printed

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
    def test_it_says_copied_not_searched_and_when_it_was_played(self):
        self.put(won())
        app = self.make()
        said = self.drawn(app)
        for want in ("copied, not searched.", "the pets and the artifact's level are not copied", "Each team had 3 test battles."):
            self.assertIn(want, re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", "", said))))
        self.assertRegex(self.panel(app)["login"][0]["text"], r"^17 Dec \(\d+ days ago\)$")
        self.assertTrue(any(f"account folder {ACCT}, played at the login of {levels.ms_text(LOGIN)}." in x for x in self.page(app)["props"]["about"]["lines"]))

    def test_a_file_of_another_login_is_shown_with_its_own_date_and_nothing_else(self):
        old_ms = LOGIN - 20 * 86_400_000
        old = doc([row("a")], {"a": (1, 1, 1)}, login_ms=old_ms, state="s0")
        new = doc([row("a")], {"a": (1, 1, 1)})
        self.assertEqual((ladder.is_fresh(old, INPUTS), ladder.is_fresh(new, INPUTS)), (False, True))
        app, got = self.make(), []
        for d in (old, new):
            self.put(d)
            got.append(self.panel(app))
        self.assertTrue(got[0]["login"][0]["text"].startswith("27 Nov"), got[0]["login"])
        self.assertEqual({**got[0], "login": None}, {**got[1], "login": None})

    def test_a_login_time_that_is_no_time(self):
        self.put(doc([row("a")], {"a": (1, 1, 1)}, login_ms=-1))
        self.assertIsNone(self.panel(self.make())["login"])
        self.assertTrue(self.drawn(self.make()))

    def test_a_unit_with_no_english_name_and_escaping(self):
        self.put(won(), name="a<b>")
        app = self.make(name="a<b>")
        got = json.dumps(self.panel(app), ensure_ascii=False)
        self.assertNotRegex(got, CJK)
        self.assertNotIn("code7303", got)
        self.assertEqual([u["name"] for u in self.panel(app)["pick"]["units"]], ["Alda", "Bren", "an unnamed unit", "Cole & Co", "Dane"])
        body = ui.render(self.page(app))
        self.assertIn("Cole &amp; Co", body)
        self.assertIn("a&lt;b&gt;", body)  # the account's folder, in the closed fold
        for bad in ("style=", "<style", "a<b>", "Cole & Co"):
            self.assertNotIn(bad, body)
        shown = re.sub(r"<[^>]*>", " ", self.drawn(app))
        for t in TEAM:
            self.assertNotIn(str(t), shown)  # an id is no text

    def test_with_an_art_map_the_heroes_have_portraits(self):
        self.put(won())
        app = self.make()
        self.art_on(app, TEAM[:4])
        got = self.panel(app)
        want = [f"/art/unit/{t}" for t in TEAM[:4]] + [None]  # no file for the last one
        self.assertEqual([u["face"] for u in got["pick"]["units"]], want)
        self.assertEqual([h["face"] for h in got["rows"][0]["heroes"]], want)
        self.assertEqual(got["pick"]["artifact"]["icon"], f"/art/fairy/{ART}")

    def test_a_hero_the_cache_has_links_to_its_page(self):
        self.db.execute("INSERT INTO heroes VALUES (?, ?)", (TEAM[1], json.dumps({"id": TEAM[1], "subs": []})))
        self.db.commit()
        self.put(won())
        self.assertEqual([u["href"] for u in self.panel(self.make())["pick"]["units"]][:2], [None, f"/hero/{TEAM[1]}"])
class Stale(Fx):
    """Steps 4b and 4c: the one line of a file no run has checked with the site's login, or of another pack. The cache's `account_*` meta stand for the
    newest login the site's roster was built from; the Site's `pack` for the current pack."""
    OLD_MS = LOGIN - 20 * 86_400_000

    def judged(self, app, stage=101):
        """(why the file may be old, whether the site's own login is named)"""
        got = self.panel(app, stage)
        return got["stale"], got["newest"] is not None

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
        before = self.panel(app)  # a cache with no account state: nothing is judged
        self.site_has("s1", LOGIN)
        self.assertEqual(self.panel(app), before)
        self.assertEqual(self.judged(app), (None, False))

    def test_a_file_of_an_earlier_login_with_another_state_says_so_and_keeps_its_rows(self):
        old = self.one(login_ms=self.OLD_MS, state="s0")
        self.assertFalse(ladder.is_fresh(old, INPUTS))
        self.put(old)
        app = self.make()
        plain = self.panel(app)
        self.site_has("s1", LOGIN)
        got = self.panel(app)
        self.assertEqual(self.judged(app), ("login", True))
        self.assertEqual({**got, "stale": None, "newest": None}, plain)  # the only difference: every row stays
        shown = re.sub(r"<[^>]*>", " ", self.drawn(app))
        for hidden in ("s0", "s1"):  # a state is an id: never text
            self.assertNotRegex(shown, rf"\b{hidden}\b")

    def test_a_file_of_an_earlier_login_with_the_same_state_says_so(self):
        self.put(self.one(login_ms=self.OLD_MS))
        self.site_has("s1", LOGIN)
        self.assertEqual(self.judged(self.make()), ("login", True))
        self.site_has("s1", self.OLD_MS)  # as after a run: the file's login is the site's
        self.assertEqual(self.judged(self.make()), (None, False))

    def test_a_stage_behind_the_accounts_position_gets_no_advice(self):
        old = self.one(login_ms=self.OLD_MS)  # stage number 2 of line 3, played with the account at stage 1
        self.put(old)
        self.site_has("s1", LOGIN)
        app = self.make()
        login, behind = ("login", True), ("behind", False)
        other = dict(won(stage=100), number=3)
        for what, d in (("no later position", dict(other, position=1)), ("the stage is the position", dict(other, position=2)),
                        ("a position on another line", dict(other, position=3, line=4))):
            with self.subTest(what):
                self.put(d)
                self.assertEqual(self.judged(app), login)
        self.put(dict(other, position=3))  # a run one stage further on this line
        self.assertEqual((self.judged(app), len(self.panel(app)["rows"])), (behind, 2))
        self.put(stage=100, raw=b"{}")
        self.assertEqual(self.judged(app), login)  # no readable file says that the account went on
        self.put(dict(old, position=3))  # a run that named this stage: its own file holds the position
        self.assertEqual(self.judged(app), behind)
        self.site_has("s1", self.OLD_MS)
        self.assertEqual(self.judged(app), (None, False))  # checked with the site's login

    def test_a_cache_with_no_account_meta_marks_nothing(self):
        self.put(self.one(login_ms=self.OLD_MS, state="s0"))
        self.site_has()
        self.assertEqual(self.judged(self.make()), (None, False))

    def test_the_same_login_and_another_pack_is_the_pack_line(self):
        self.put(self.one(pack_hash="q"))
        self.site_has("s1", LOGIN)
        self.assertEqual(self.judged(self.make()), ("pack", False))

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
                self.assertEqual(self.judged(app), (None, False))

    def test_a_cache_with_no_account_name_is_the_sites_account(self):
        self.put(self.one(login_ms=self.OLD_MS, state="s0"))
        self.site_has("s1", LOGIN, name="")  # the unlabelled account's cache (gamelab/web/data.py `resolve_account`)
        self.assertEqual(self.judged(self.make()), ("login", True))

    def test_a_file_of_another_pack_says_so_and_keeps_its_rows(self):
        d = self.one(pack_hash="q")
        self.assertFalse(ladder.is_fresh(d, INPUTS))
        self.put(d)
        got = self.panel(self.make())
        self.assertEqual({**got, "stale": None}, self.panel(self.make(pack="q")))
        self.assertEqual(self.judged(self.make()), ("pack", False))
        self.assertEqual(self.judged(self.make(pack="")), (None, False))  # a site with no pack hash judges no pack

    def test_one_line_for_a_file_that_is_both(self):
        self.put(self.one(login_ms=self.OLD_MS, state="s0", pack_hash="q"))
        self.site_has("s1", LOGIN)
        self.assertEqual(self.judged(self.make()), ("login", True))

    def test_an_out_of_date_file_with_errors_has_both_lines(self):
        self.put(doc([row("a")], {"a": (None, None, None)}, login_ms=self.OLD_MS, state="s0"))
        self.site_has("s1", LOGIN)
        self.assertEqual((self.judged(self.make()), self.panel(self.make())["errors"]), (("login", True), {"n": 3, "of": 3}))
class Views(Fx):
    def setUp(self):
        super().setUp()
        self.simple("c.json")  # stage 1 has two saved teams; a.json's is the best
        self.put(won(stage=1))

    def test_the_panel_stands_after_saved_teams_and_before_enemies(self):
        body = ui.render(self.page(self.make(), 1))
        at = [body.index(f' id="{k}"') for k in ("teams", "copied", "enemies")]
        self.assertEqual(at, sorted(at))
        self.put(won())
        body = ui.render(self.page(self.make(), 101))
        self.assertNotIn('id="teams"', body)  # a stage with no saved team
        self.assertIn('id="copied"', body)

    def test_the_default_view_the_board_view_and_a_named_team_view_show_the_same_panel(self):
        app = self.make()
        token = pages.team_token("c.json", 1)
        default = self.panel(app, 1)
        self.assertIsNotNone(default)
        for query in ({"view": ["board"]}, {"team": [token]}, {"team": [token], "view": ["board"]},
                      {"file": ["c.json"], "rank": ["1"]}):
            with self.subTest(query):
                self.assertEqual(self.panel(app, 1, query), default)
        self.assertEqual(self.page(app, 1, {"team": [token]})["props"]["cards"][0]["token"], token)  # that view draws the named team
        self.assertIsNone(self.page(app, 1, {"team": ["zzz"]}))  # an unknown team is still no page

    def test_the_saved_teams_table_is_not_the_copied_one(self):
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
        self.assertEqual(seen, {"json", "time", "collections.Counter", "pathlib.Path", "gamelab.ladder",
                                "gamelab.web.art", "gamelab.web.levels", "gamelab.web.pages"})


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
