"""gamelab.web.check and `tools.web check` / `serve --build` on a synthetic cache with a fake child (invented ids)."""
import contextlib
import copy
import io
import json
import re
import sqlite3
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from gamelab import wire
from gamelab.web import art, check, data, extra_units, levels, modes, modes_pages, pages, search, stage_cards, store
from gamelab.web import hero_pages as hero_pages_mod
from gamelab.web.jobs import JobRunner
from tests.test_card_rules import rec as card_rec, tables as card_tables
from tests import test_web_jobs as _wj
from tests import test_web_server as _ws
from tests.test_web_hero_pages import png_bytes
from tests.test_web_lore_build import unlisted
from tests.test_web_lore_pages import lore_data, seed as seed_lore
from tools import web

PACK_STAGES = [100, 101, 102, 1]
NO_ROSTER_LINE = "roster: no account rows: run `.venv/bin/python -m tools.web account CAPTURES...`"
NO_LEVELS_LINE = "levels: no login list in the cache: run `.venv/bin/python -m tools.web account CAPTURES...`"
_HERO_RECORD = levels.hero_record  # the reader the tests' decoder uses, kept before any test patches the module's name
OTHER_ACCOUNT_LINE = "saved teams of another account on the board: 0 of 1"
BOARD_LINE = "board: 4 of 4 stage pages draw every enemy of the lineup on the hex board; portraits 8 of 8 enemy tiles (not in the art folder 0); team row on 1 of 1 pages with a saved winner; team on the board 1 of 1 (squares not saved 0); own tokens on their cells 6 of 6; saved teams table on 1 of 1 stages with a candidate"


class Checked(_ws.Matched):
    """Matched's cache: stages 100-102 and stage 1 (saved, matched) with lineups."""

    WITH_UNLISTED = True
    UNITS = (55, 56, 1, 2, 3, 4, 5, 9001)  # the enemy units and the saved team's: each has both files
    ZONES = {"55": {"name": "Vale", "status": "en", "season": 7}, "56": {"name": "", "status": "miss", "season": 8}}

    def setUp(self):
        super().setUp()
        store.set_meta(self.db, zone_groups=json.dumps(self.ZONES))  # invented ids; the stages' chapter is 55 or None
        store.set_meta(self.db, seasons=json.dumps({"7": SEASON7}))  # every stage of the fixture is in season 7
        self.art_dir = Path(self._tmp.name) / "art"  # the art map and synthetic portraits of the enemy units 55 and 56
        (self.art_dir / "u").mkdir(parents=True)
        (self.art_dir / "f").mkdir()
        for t in self.UNITS:
            (self.art_dir / "u" / f"{t}.png").write_bytes(png_bytes())
            (self.art_dir / "f" / f"{t}.png").write_bytes(png_bytes())
        self.set_art()
        (self.art_dir.parent / "web").mkdir(exist_ok=True)  # the card tables beside the art folder: which pet a team plays
        (self.art_dir.parent / "web" / "card_tables.json").write_text(json.dumps({
            "unit": {str(t): {"camp": int(t < 50), "sub": []} for t in (1, 2, 3, 4, 5, 6, 8, 9001)},
            "camp_pet": {"1": [9001, 0]}, "pets_num": {"4": 3}}), encoding="utf-8")
        self.set_squares({i: (i % 5 - 2, 3 + i // 5) for i in range(1, 14)})  # invented slot cells, odd and even rows
        self.db.commit()

    def build_search(self):
        try:
            search.build_index(self.db)
        except search.SearchError:  # a CJK text on purpose: the index stays unbuilt and the search line fails
            pass

    def set_art(self, icon=lambda t: f"u/{t}.png", faction=lambda t: f"f/{t}.png"):
        store.set_meta(self.db, art=art.art_meta({t: {"icon": icon(t), "faction": faction(t)} for t in self.UNITS}, {}, {}, 0))

    def unsaved(self, **kw):  # a winner no stored battle matches: its hero order is not any stored battle's
        rank, placed = self.win(order=(5, 4, 3, 2, 1), **kw)
        self.result("a.json", [rank], [placed])

    def set_squares(self, cells):
        store.set_meta(self.db, squares=json.dumps({str(k): list(v) for k, v in cells.items()}))

    def start(self):
        if getattr(self, "app", None):  # one server per test: the cleanup shuts down self.srv
            return self
        out = super().start()
        self.app.art_root = self.art_dir
        return out

    def run_check(self, stages=PACK_STAGES, replay=0, runner=None, use_ep=None):
        self.start()
        lines = []
        code = check.run_check(self.app, stages, replay, runner, out=lines.append,
                               hero_decode=lambda blob: _HERO_RECORD(blob, NUMBERS), use_ep=use_ep)
        return code, lines

    def runner(self, code=_wj.OK):
        pack = Path(self._tmp.name) / "pack"
        r = JobRunner(self.hist, lambda ph: pack if ph == "p" else None, _wj.cmd(code), timeout=30).start()
        self.addCleanup(r.stop)
        return r

    def report(self, new, key_prefix=None):
        site_rows = self.app.site.stage(1)["best"]["match"]["rows"]
        w = self.app.site.stage(1)["best"]["winner"]
        team = {"order": w["order"], "slots": w["slots"], "artifact": w["artifact"], "level": w["level"],
                "verdict": "kept", "new_wins": 2,
                "battles": [{"seed": r["seed"], "key": r["battle_key"][:12], "kind": "same", "new": new} for r in site_rows]}
        doc = {"engine_digest": _wj.ENG, "pack_hash": "p", "results": [{"file": "a.json", "stage": 1, "teams": [team]}]}
        (self.recheck_dir / "r.json").write_text(json.dumps(doc), encoding="utf-8")


FORMATION = ("formation cards: {0} of 1 best teams show the design A picture (the board instead {1}); {2} of {0} pictures "
             "open as WebP 1080 px wide; {3} of {0} are the card of the page's team (units, squares, levels, artifact, "
             "enemies); live area on {4} of 4 stage pages")


class Formation(Checked):
    """WEB-13 step 7: the `formation cards:` and `mode teams:` lines. Made-up card tables, templates and records."""

    def setUp(self):
        super().setUp()
        self.web = Path(self._tmp.name) / "cards"
        self.web.mkdir()
        self.tables = card_tables()
        for t in (1, 2, 3, 4, 5, 6, 8, 55, 56, 9001):
            self.tables["unit"][str(t)] = {"icon": f"u/{t}.png", "battle_icon": False, "tag": 1, "sub": []}
        for t, row in self.tables["unit"].items():
            row["camp"] = int(t not in ("55", "56", "9001"))
        self.tables.update(camp_pet={"1": [9001, 0]}, pets_num={"4": 3})
        self.templates = {"version": 1, "templates": {"h1": {"hero_slots": [7, 8, 1, 9, 10], "pets": [[9001, 4]], "pet_start": [5, 6],
                                                          "artifact": [33, 4]}}}
        self.write("card_tables.json", self.tables)
        self.write("card_templates.json", self.templates)
        roster = {t: card_rec(tid=t) for t in (1, 2, 3, 4, 5, 6, 8)}
        store.set_meta(self.db, account_levels=json.dumps(levels.doc([(100, "fold", roster)], NUMBERS, {4: True})))
        self.set_squares(dict({i: (i % 5 - 2, 3 + i // 5) for i in range(1, 14)}))
        self.db.commit()
        p = mock.patch.object(levels, "stored_blobs", return_value=None)  # the fixture's records are not real heroes
        p.start()
        self.addCleanup(p.stop)
        patience = mock.patch.object(pages, "PICTURE_WAIT", 60)  # a page here waits for its picture, however slow the machine
        patience.start()
        self.addCleanup(patience.stop)

    def write(self, name, doc):
        (self.web / name).write_text(json.dumps(doc), encoding="utf-8")

    def start(self):
        if getattr(self, "app", None):
            return self
        super().start()
        self.app.card_tables_path = self.web / "card_tables.json"
        self.app.cards_root = self.web / "share-modes"
        self.app.art = art.load(_ws.ArtRoute._memory(art.art_meta({t: {"icon": f"u/{t}.png", "faction": f"f/{t}.png"} for t in self.UNITS},
                                                     {}, {}, 240)))
        return self

    def pack(self, **change):
        return dict({"tables": self.tables, "templates": self.templates}, **change)

    def rendered(self):
        self.start()
        return check.render_all(self.app, PACK_STAGES)[0]

    def lines(self, st=None, pack=None):
        st = st or self.rendered()  # starts the server, which makes `self.app`
        return check.formation_lines(self.app, st, pack or self.pack())

    def picture_file(self, st):
        name = check.PICTURE.findall(st["cards"][1][0])[0]
        return self.web / "share-modes" / "_stage" / f"{name}.webp"

    def edited(self, fn):
        st = self.rendered()
        default, board_ = st["cards"][1]
        st["cards"][1] = (fn(default), board_)
        return st

    def fails(self, out, *wants):
        lines, ok = out
        self.assertFalse(ok, lines)
        for want in wants:
            self.assertTrue(any(want in t for t in lines), (want, lines))

    def template_team(self):
        self.unsaved()
        doc = json.loads((self.lineup / "a.json").read_text(encoding="utf-8"))
        doc["inputs"]["template_hash"] = "h1"
        (self.lineup / "a.json").write_text(json.dumps(doc), encoding="utf-8")

    def test_a_matched_and_a_template_team_pass(self):
        self.assertEqual(self.lines(), ([FORMATION.format(1, 0, 1, 1, 4)], True))
        self.template_team()
        self.app.site.invalidate()
        self.assertEqual(self.lines(), ([FORMATION.format(1, 0, 1, 1, 4)], True))

    def test_a_page_still_drawing_is_rendered_again(self):
        st = self.edited(lambda p: '<p data-drawing="1">')
        self.assertEqual(self.lines(st), ([FORMATION.format(1, 0, 1, 1, 4)], True))

    def test_the_image_removed_fails(self):
        self.fails(self.lines(self.edited(lambda p: re.sub(r'<img class="formation"[^>]*>', "", p))), "neither a picture nor")

    def test_the_digest_changed_by_one_digit_fails(self):
        def other(p):
            name = check.PICTURE.findall(p)[0]
            return p.replace(name, name[:-1] + ("0" if name[-1] != "0" else "1"))
        self.fails(self.lines(self.edited(other)), "no file", "digest")

    def test_a_file_missing_empty_png_or_narrow_fails(self):
        from PIL import Image
        noise = Image.effect_noise((1080, 400), 90).convert("RGB")
        st = self.rendered()
        path = self.picture_file(st)
        for why, spoil in (("no file", path.unlink), ("under 5,000 bytes", lambda: path.write_bytes(b"")),
                           ("PNG 1080 px wide", lambda: noise.save(path, "PNG")),
                           ("WEBP 500 px wide", lambda: noise.resize((500, 400)).save(path, "WEBP")),
                           ("does not open", lambda: path.write_bytes(path.read_bytes()[:6000]))):
            noise.save(path, "WEBP")
            spoil()
            self.fails(self.lines(st), why, "0 of 1 pictures open")

    def mutated(self, fn):
        """Page and check build the same wrong card: only the sources the picture did not come from can tell."""
        real = stage_cards.card_for

        def card_for(*a, **k):
            card, info = real(*a, **k)
            fn(card)
            return card, info
        with mock.patch.object(stage_cards, "card_for", card_for):
            return self.lines()

    def test_another_square_level_artifact_level_or_enemy_cell_fails(self):
        def square(c):
            c["units"][0]["slot"] += 1

        def level(c):
            c["units"][0]["look"]["level"] = "999"

        def enemy(c):
            c["enemies"][0]["cell"] = [9, 9]

        def artifact(c):
            c["artifact"] = {"id": 33, "level": 8, "name": None, "icon": None}
        self.fails(self.mutated(square), "(1, 'units, cells')")
        self.fails(self.mutated(level), "(1, 'levels')")
        self.fails(self.mutated(enemy), "(1, 'enemies')")
        known = {"state": "known", "id": 33, "level": 7, "name": "Orb"}
        with mock.patch.object(pages, "artifact_of", lambda app, best: dict(known)):
            self.fails(self.mutated(artifact), "(1, 'artifact')")

    def test_a_template_teams_squares_that_differ_from_the_packs_fail(self):
        self.template_team()
        other = {"version": 1, "templates": {"h1": dict(self.templates["templates"]["h1"], hero_slots=[8, 7, 1, 9, 10])}}
        self.fails(self.lines(pack=self.pack(templates=other)), "card_templates.json is not the pack's", "(1, 'squares')")

    def test_card_tables_with_another_pets_number_fail(self):
        self.fails(self.lines(pack=self.pack(tables=dict(self.tables, pets_num={"4": 0}))),
                   "card_tables.json is not the pack's", "(1, 'units, pets')")
        self.template_team()
        self.fails(self.lines(pack=self.pack(tables=dict(self.tables, pets_num={"4": 0}))), "(1, 'pets')")

    def test_a_page_without_the_live_area_fails(self):
        real = pages.stage_page
        with mock.patch.object(pages, "stage_page", lambda app, s, q=None: real(app, s, q).replace('id="live"', 'id="x"')
                               if s == 100 else real(app, s, q)):
            self.fails(self.lines(), "1 stage pages without the live area", "live area on 3 of 4")

    def test_a_what_if_result_is_listed_and_passes(self):
        real = stage_cards.card_for

        def card_for(app, stage, cand, match, title, levels_=None):
            return real(app, stage, dict(cand, entry=dict(cand["entry"], inputs=dict(cand["entry"]["inputs"], what_if={"x": 1}))),
                        match, title, levels_)
        with mock.patch.object(stage_cards, "card_for", card_for):
            lines, ok = self.lines()
        self.assertEqual((ok, lines), (True, ["  board instead: 1 x a non-empty what_if", FORMATION.format(0, 1, 0, 0, 4)]))

    def test_no_templates_file_fails_and_names_the_build(self):
        self.template_team()
        (self.web / "card_templates.json").unlink()
        self.fails(self.lines(), "card_templates.json is not the pack's",
                   "board instead: 1 x run .venv/bin/python -m tools.web build --part stages")

    NOT_OWN = "best teams with no picture for a reason that is not the saved result's own"

    def test_a_drawer_that_raises_fails(self):
        from tools import share_card
        with mock.patch.object(share_card, "draw", side_effect=RuntimeError("x")):
            self.fails(self.lines(), self.NOT_OWN, "board instead: 1 x error: RuntimeError")

    def test_a_card_that_raises_fails(self):
        with mock.patch.object(stage_cards, "_card", side_effect=KeyError("x")):
            self.fails(self.lines(), self.NOT_OWN, "board instead: 1 x KeyError")

    def test_a_cache_with_no_login_list_fails(self):
        self.db.execute("DELETE FROM meta WHERE key=?", (levels.KEY,))
        self.db.commit()
        self.fails(self.lines(), self.NOT_OWN, "board instead: 1 x the cache has no login list")

    def test_a_matched_heros_cell_moved_fails(self):
        def move(c):
            c["units"][0]["cell"] = [0, 0]
        self.fails(self.mutated(move), "(1, 'cells')")

    def full_template_team(self):
        """A template team with a second unit (hero 1's, unit 6) beside the camp pet of the template."""
        self.tables["unit"]["1"]["sub"] = [6]
        self.write("card_tables.json", self.tables)
        self.template_team()

    def test_a_template_team_with_a_second_unit_and_a_pet_passes(self):
        self.full_template_team()
        st = self.rendered()
        self.assertEqual(self.lines(st), ([FORMATION.format(1, 0, 1, 1, 4)], True))

    def test_a_team_searched_with_the_rules_pet_stands_it_on_the_start_square(self):
        self.template_team()
        doc = json.loads((self.lineup / "a.json").read_text(encoding="utf-8"))
        doc["inputs"]["pet_search"] = "none"
        (self.lineup / "a.json").write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(self.lines(), ([FORMATION.format(1, 0, 1, 1, 4)], True))
        card, info = stage_cards.card_for(self.app, 1, self.app.site.stage(1)["best"], self.app.site.stage(1)["best"]["match"], "x")
        self.assertEqual((info["pets"], [u["slot"] for u in card["units"] if u["kind"] == "pet"]), ("rule", [5]))

    def test_a_pet_the_engine_removed_is_not_on_the_picture(self):
        self.tables["pets_num"] = {"4": 7}  # more than the team has of a camp: the stored request's pet did not fight
        self.write("card_tables.json", self.tables)
        self.assertEqual(self.lines(), ([FORMATION.format(1, 0, 1, 1, 4)], True))

    def test_the_board_line_holds_the_board_to_the_pet_that_was_played(self):
        board_line = lambda: next(t for t in self.checked(None) if t.startswith("board:"))  # noqa: E731
        self.start()
        played = board_line()
        self.assertIn("team row on 1 of 1", played)
        self.assertIn('data-tid="9001"', pages.stage_page(self.app, 1, dict(check.BOARD_VIEW)))
        logged = lambda app, cand, match: (match["units"], None)  # noqa: E731
        for camp_pet, need, known in (({"1": [9001, 0]}, 7, True), ({"1": [6, 0]}, 3, False)):  # removed; not known
            self.write("card_tables.json", dict(self.tables, camp_pet=camp_pet, pets_num={"4": need}))
            self.app.mode_cards = None
            page = pages.stage_page(self.app, 1, dict(check.BOARD_VIEW))
            self.assertNotIn('data-tid="9001"', page)
            self.assertEqual(stage_cards.NO_PET in page, not known)
            self.assertIn("team row on 1 of 1", board_line())
            with mock.patch.object(stage_cards, "board_units", logged):  # the board as it was: what the battle logged
                self.assertIn("team row on 0 of 1", board_line())

    def test_a_missing_second_unit_fails(self):
        self.full_template_team()

        def drop(c):
            c["units"] = [u for u in c["units"] if u["kind"] != "sub"]
        self.fails(self.mutated(drop), "(1, 'second units')")

    def test_an_invented_pet_of_a_template_team_fails(self):
        self.template_team()

        def pet(c):
            c["units"].append(dict(c["units"][0], kind="pet", tid=9001, slot=4, hero=None, look=None, card_portrait=None,
                                   cell=list(self.app.squares["4"])))
        self.fails(self.mutated(pet), "(1, 'pets')")

    def test_an_invented_artifact_of_a_template_team_fails(self):
        self.template_team()
        (self.lineup / "a.json").rename(self.lineup / "b.json")  # no stored run names it: its artifact is not recorded

        def artifact(c):
            c["artifact"] = {"id": 99, "level": 4, "name": None, "icon": None}
        self.assertEqual(self.lines()[1], True)
        self.assertEqual(pages.artifact_of(self.app, self.app.site.stage(1)["best"])["state"], "unknown")
        self.fails(self.mutated(artifact), "(1, 'artifact')")

    def checked(self, pack_cards):
        self.start()
        lines = []
        check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append,
                        hero_decode=lambda blob: _HERO_RECORD(blob, NUMBERS), pack_cards=pack_cards)
        return lines

    def test_no_pack_cards_prints_neither_line(self):
        lines = self.checked(None)
        self.assertEqual([t for t in lines if t.startswith(("formation", "mode teams", "picture files"))], [])
        self.assertIn(FORMATION.format(1, 0, 1, 1, 4), self.checked(self.pack()))

    def test_the_older_lines_are_the_same_with_pictures_and_the_levels_line_draws_none(self):
        self.simple("c.json", order=(2, 1, 3, 4, 5))  # a second saved team, not the best
        with contextlib.closing(sqlite3.connect(self.hist / "battles.db")) as db, db:
            db.execute("UPDATE runs SET started_at = 100")  # searched at the same time: no second card, so no picture of it
        older = lambda lines: [t for t in lines if t.startswith(("board:", "levels:"))]  # noqa: E731
        got = older(self.checked(self.pack()))
        self.assertEqual(len(list((self.web / "share-modes" / "_stage").glob("*.webp"))), 1)
        with mock.patch.object(stage_cards, "_card", side_effect=RuntimeError("no picture")):  # the tables also say which pet fought
            self.assertEqual(older(self.checked(None)), got)
        self.assertEqual(len(got), 2, got)

    def test_the_mode_teams_inventory(self):
        self.start()
        self.app.modes_root = self.web / "modes"
        (self.app.modes_root).mkdir()
        team = '<section class="stagecard modes-team" id="team-1">{}</section>'
        page = (team.format('<img class="modecard" src="x">') + team.format('<p class="muted">Squares not saved: x.</p>')
                + team.format("board") + team.format("board")
                + '<ol class="slots"></ol><ol class="slots"></ol>'
                + "<ol class=\"slots\"></ol><p>No picture: the site cache&#x27;s hero records are not this account&#x27;s</p>"
                + '<ol class="slots"></ol><p>No picture: unit 12 is not in the card tables</p>')
        (self.web / "share-modes" / "a").mkdir(parents=True)
        (self.web / "share-modes" / "a" / "x.webp").write_bytes(b"0" * 2_000_000)
        with mock.patch.object(modes, "accounts", return_value=["a"]), \
                mock.patch.object(modes, "read_all", return_value=[{"error": None, "name": "r"}]), \
                mock.patch.object(modes_pages, "result_page", return_value=page):
            self.assertEqual(check.mode_team_lines(self.app), [
                "mode teams: 1 of 4 teams on the mode pages are design A pictures; 3 are the page's own board or row: "
                "1 x another account's hero records, 1 x no saved squares, 1 x unit N is not in the card tables",
                "picture files: 1 files, 2 MB in the site's picture folder"])
        self.app.modes_root = None
        self.assertEqual(check.mode_team_lines(self.app), [])


def second_line(shown, want, earlier, later, one, undated=0):
    more = f" ({undated} of them has another team, but neither search is dated)" if undated else ""
    return (f"second cards: {shown} of {want} stages whose saved results hold another search's team show it under the best "
            f"(earlier {earlier}, later {later}), each the picture of that team's own view; {one} other pages with a best "
            f"team show one card{more}")


class SecondLine(Formation):
    """WEB-13 step 11: the `second cards:` line. `a.json` (a matched team, with a run) is the best by its name; `c.json`
    holds the same heroes on other squares."""
    OLDER = ("formation cards:", "board:", "levels:")

    def setUp(self):
        super().setUp()
        p = mock.patch.object(pages, "PICTURE_WAIT", 60)  # no case here depends on a drawing ending in time
        p.start()
        self.addCleanup(p.stop)

    def date(self, name, at):
        with contextlib.closing(sqlite3.connect(self.hist / "battles.db")) as db, db:
            runs = [r for r, argv in db.execute("SELECT run_id, argv FROM runs") if argv.endswith(name + '"]')]
            db.executemany("UPDATE runs SET started_at = ? WHERE run_id = ?", [(at, r) for r in runs])
        return len(runs)

    def second(self, a=200, c=None, slots=(10, 9, 1, 8, 7)):
        """`c.json` beside `a.json`; `c` a time gives it a run."""
        rank, placed = self.win(slots=None if slots is None else list(slots))
        self.result("c.json", [rank], [placed])
        doc = json.loads((self.lineup / "c.json").read_text(encoding="utf-8"))
        doc["inputs"]["template_hash"] = "h1"
        (self.lineup / "c.json").write_text(json.dumps(doc), encoding="utf-8")
        self.date("a.json", a)
        if c is not None:
            self.log_run(["--json", f"{self.lineup}/c.json"], self.tasks())
            self.assertEqual(self.date("c.json", c), 1)

    def seconds(self, st=None):
        st = st or self.rendered()
        return check.second_lines(self.app, st)

    def test_a_stage_with_another_search_shows_it_earlier_or_later(self):
        self.second()
        self.assertEqual(self.seconds(), ([second_line(1, 1, 1, 0, 0)], True))

    def test_a_later_search(self):
        self.second(a=100, c=200)
        self.assertEqual(self.seconds(), ([second_line(1, 1, 0, 1, 0)], True))

    def test_one_search_is_one_card(self):
        self.assertEqual(self.seconds(), ([second_line(0, 0, 0, 0, 1)], True))

    def test_another_team_with_neither_search_dated_is_one_card_and_is_counted(self):
        self.second(a=0)
        self.assertEqual(self.seconds(), ([second_line(0, 0, 0, 0, 1, undated=1)], True))

    def test_the_same_team_undated_twice_is_not_counted(self):
        self.second(a=0, slots=None)
        self.assertEqual(self.seconds(), ([second_line(0, 0, 0, 0, 1)], True))

    def unplaced_twice(self, team=(1, 2, 3, 4, 5), placed=False):
        """`a.json` from before WEB-14 and `c.json` from after it, which names the squares of its ranking row: no placement in
        either, but in `c.json` with `placed`."""
        rank, _ = self.win()
        self.result("a.json", [rank], [])
        self.second(slots=(10, 9, 1, 8, 7))
        doc = json.loads((self.lineup / "c.json").read_text(encoding="utf-8"))
        sdoc = doc["stages"]["1"]
        sdoc["ranking"][0].update(team=list(team), slots=[7, 8, 1, 9, 10])
        sdoc.update(start={"artifact": None, "cells": {}}, placed=[dict(sdoc["placed"][0], team=list(team))] if placed else [])
        (self.lineup / "c.json").write_text(json.dumps(doc), encoding="utf-8")

    def test_an_unplaced_team_in_an_old_and_a_new_file_is_one_card(self):  # WEB-14
        self.unplaced_twice()
        self.assertEqual(self.seconds(), ([second_line(0, 0, 0, 0, 1)], True))

    def test_a_really_different_team_in_a_new_file_is_a_second_card(self):
        for kw in ({"team": (1, 2, 3, 4, 8)}, {"placed": True}):
            with self.subTest(**kw):
                self.unplaced_twice(**kw)
                if getattr(self, "app", None):
                    self.app.site.invalidate()
                self.assertEqual(self.seconds(), ([second_line(1, 1, 1, 0, 0)], True))

    def test_the_page_comparing_squares_only_fails(self):
        self.unplaced_twice()
        same = lambda a, b: data._key(a["winner"]) == data._key(b["winner"])  # noqa: E731 - the rule before WEB-14
        with mock.patch.object(data, "_same_search", same):
            self.fails(self.seconds(), "a second card that is not expected")

    def test_the_line_is_printed_after_the_formation_line(self):
        self.second()
        lines = self.checked(self.pack())
        at = lines.index(FORMATION.format(1, 0, 1, 1, 4))
        self.assertEqual(lines[at + 1], second_line(1, 1, 1, 0, 0))

    def test_a_second_card_removed_fails(self):
        self.second()
        st = self.edited(lambda p: re.sub(r'<section class="stagecard pic other".*?</section>', "", p, flags=re.S))
        self.fails(self.seconds(st), "(1, '0 second cards')", second_line(0, 1, 1, 0, 0))

    def test_a_second_card_on_a_one_search_stage_fails(self):
        extra = '<section class="stagecard pic other" data-rel="earlier" data-team="000000000000"></section>'
        st = self.edited(lambda p: p.replace("</section>", "</section>" + extra, 1))
        self.fails(self.seconds(st), "(1, 'a second card that is not expected')", second_line(0, 0, 0, 0, 0))

    def test_the_relation_swapped_the_link_or_the_team_of_another_view_fails(self):
        self.second()
        mine, other = pages.team_token("c.json", 1), pages.team_token("a.json", 1)
        for old, new, want in (('data-rel="earlier"', 'data-rel="later"', "relation"),
                               (f'?team={mine}">details', f'?team={other}">details', "link"),
                               (f'data-team="{mine}"><p class="cardtag">', f'data-team="{other}"><p class="cardtag">', "team")):
            st = self.edited(lambda p: p.replace(old, new))
            self.fails(self.seconds(st), f"(1, '{want}')")

    def test_another_picture_in_the_second_card_fails(self):
        self.second()

        def swap(p):
            top, mine = check.PICTURE.findall(p)
            return p.replace(mine, top)
        self.fails(self.seconds(self.edited(swap)), "(1, 'picture')")

    def test_a_second_picture_does_not_stand_in_for_a_missing_top_one(self):
        self.second()
        st = self.edited(lambda p: re.sub(r'<img class="formation"[^>]*>', "", p, count=1))
        self.assertEqual(len(check.PICTURE.findall(st["cards"][1][0])), 1)
        self.fails(self.lines(st), "neither a picture nor", "0 of 1 best teams show")

    def test_loading_may_stand_anywhere(self):
        self.second()
        move = lambda p: p.replace('class="formation" loading="lazy" src=', 'class="formation" src=')  # noqa: E731
        self.assertEqual(self.seconds(self.edited(move)), ([second_line(1, 1, 1, 0, 0)], True))
        self.assertEqual(self.lines(self.edited(lambda p: p.replace(
            'class="formation" src=', 'class="formation" loading="eager" src='))), ([FORMATION.format(1, 0, 1, 1, 4)], True))

    def test_no_history_store_passes_with_none(self):
        self.second()
        (self.hist / "battles.db").rename(self.hist / "gone.db")
        self.assertEqual(self.seconds(), ([second_line(0, 0, 0, 0, 1, undated=1)], True))

    def test_a_what_if_board_under_the_best_is_listed_and_passes(self):
        self.second()
        doc = json.loads((self.lineup / "c.json").read_text(encoding="utf-8"))
        doc["inputs"]["what_if"] = {"x": 1}
        (self.lineup / "c.json").write_text(json.dumps(doc), encoding="utf-8")
        self.assertEqual(self.seconds(), (["  second card's board instead: 1 x a non-empty what_if",
                                           second_line(0, 1, 1, 0, 0)], True))

    def test_a_second_board_for_another_reason_fails(self):
        self.second()
        (self.web / "card_templates.json").unlink()
        self.fails(self.seconds(), "(1, 'no picture')")

    def test_the_older_lines_do_not_see_the_second_file_or_card(self):
        older = lambda: {t.split(":")[0]: t for t in self.checked(self.pack()) if t.startswith(self.OLDER)}  # noqa: E731
        self.second()
        with_card = older()
        with mock.patch.object(data, "other_search", return_value=None):
            self.app.site.invalidate()
            self.assertEqual(older(), with_card)  # all three: no second card on the page
        (self.lineup / "c.json").unlink()
        self.app.site.invalidate()
        alone = older()
        self.assertEqual(len(with_card), 3, with_card)
        for name in ("formation cards", "board"):
            self.assertEqual(alone[name], with_card[name])
        self.assertIn("2 saved teams on 1 stages", with_card["levels"])  # this line counts the saved teams themselves
        self.assertIn("1 saved teams on 1 stages", alone["levels"])


for _n in dir(Formation):  # SecondLine uses Formation's helpers, not its tests
    if _n.startswith("test") and _n not in vars(SecondLine):
        setattr(SecondLine, _n, None)


class Lines(Checked):
    def test_all_pages_render_and_the_five_lines_print(self):
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[0], "stage pages: 4 of 4 render with the engine's enemy lineup (failed 0)")
        self.assertRegex(lines[1], r"^english: 0 of \d+ pages hold a CJK character$")
        self.assertEqual(lines[2], "saved winners: best shown on 1 of 1 stages that have one")
        self.assertEqual(lines[3], "replayable: 1 of 1 best winners matched to stored battles")
        self.assertEqual(lines[4], "replay sample: 0 of 0 jobs finish; compared 0 battles, 0 equal")
        self.assertEqual(len(lines), 9)
        self.assertEqual(lines[5], OTHER_ACCOUNT_LINE)  # ENV-2: no registry in this cache, nothing of another account
        self.assertEqual(lines[6], NO_ROSTER_LINE)  # no account rows in this cache: the line says so and passes
        self.assertEqual(lines[7], NO_LEVELS_LINE)  # no login list either: no tile shows a level
        self.assertEqual(lines[8], BOARD_LINE)  # the last line

    def test_a_pack_stage_not_in_the_cache_is_a_failed_page(self):
        code, lines = self.run_check(PACK_STAGES + [999])
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], "stage pages: 4 of 5 render with the engine's enemy lineup (failed 1)")
        self.assertIn("  failed: 999: not in the cache", lines)

    def test_a_stage_without_a_lineup_is_failed(self):
        self.db.execute("DELETE FROM enemies WHERE stage=101")
        self.db.commit()
        code, lines = self.run_check()
        self.assertEqual((code, lines[0]), (1, "stage pages: 3 of 4 render with the engine's enemy lineup (failed 1)"))
        self.assertIn("  failed: 101: no enemy lineup", lines)

    def test_a_page_that_raises_is_counted_with_its_stage(self):
        real = pages.stage_page

        def boom(app, stage, query=None):
            if stage == 102:
                raise ValueError("x")
            return real(app, stage, query)
        with mock.patch.object(pages, "stage_page", boom):
            code, lines = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("  failed: 102: ValueError", lines)

    def test_a_cjk_character_is_reported_by_page_and_by_field(self):
        self.db.execute("UPDATE names SET codename='中文' WHERE kind='unit' AND id=56")  # shown: its status is not en
        self.db.commit()
        code, lines = self.run_check()
        self.assertEqual(code, 1)
        self.assertTrue(lines[1].startswith("english: 4 of "), lines[1])  # 3 stage pages + ...
        self.assertIn("  4 pages from names.codename", lines)
        self.assertTrue(all(ord(c) < 128 for t in lines for c in t), "stdout holds CJK text")

    def test_best_not_shown_fails(self):
        real = pages.stage_page
        with mock.patch.object(pages, "stage_page", lambda app, s, q=None: real(app, s, q).replace(check.MARKER, "x") if s == 1 else real(app, s, q)):
            code, lines = self.run_check()
        self.assertEqual((code, lines[2]), (1, "saved winners: best shown on 0 of 1 stages that have one"))


SKILLS_LINE = ("skills: 4 of 5 hero skill rows have English text (not translated 1); names 5 of 5; season skills 1 of 1 "
               "(1 heroes, season 101); fallback text 0 of 2 heroes; markup: 0 unknown tags; links: 3 of 3 keys resolve "
               "as the client's popup does (tip text 2, picture only 1, tip not translated 0)")

SYNERGY_LINE = ("synergy: 6 of 6 pairs and 4 of 4 heroes of the main pool shown with an interval; partners on 2 of 2 searched "
                "hero pages, 0 say not searched, 0 only in pools too small to measure; guide sections 7 of 7")

LORE_LINE = ("lore: hero stories 2 of 3 on 1 of 1 hero pages; archive 2 of 3 pages of 2 texts; item stories 1 of 2; cases 1 of 2; "
             "markup: 0 unknown tags; links: 0 of 0 keys resolve")


SEASON7 = {"name": "Mossy Vale 7", "name_status": "en", "title": "Dawn Cup", "title_status": "en", "open": 1000000000,
           "close": 1000864000, "client_close": 1000860400, "main": False}
HEAD_LINE = ("stage head: 4 of 4 stage pages show their season, line title and number and link the previous and next stage of "
             "their line; season named on 4, dated on 4; first or last of a line 2")
REGIONS_LINE = ("regions: 4 of 4 stage pages name a zone group (1 ids, 1 named); the zone group's season is the stage's on 4 of 4")


UNLISTED_LINE = ("unlisted: 4 of 4 rows outside the index on a page (3 of 3 conversations); English 2, plain 1, not translated 1; "
                 "marked on 8 of 8 pages")


class BoardLine(Checked):
    """The `board:` line (WEB-9 step 7) counts the rendered pages; each break below must fail it."""

    def board(self):
        code, lines = self.run_check()
        self.assertTrue(lines[-1].startswith("board:"), lines)  # the board line is the last line, passing or not
        return code, lines[-1], lines

    def test_the_line_is_last_and_passes(self):
        code, last, lines = self.board()
        self.assertEqual((code, last), (0, BOARD_LINE))

    def check_with_a_late_winner(self):
        """`run_check` while stage 100 gets its first winner: the file is saved as the first page (stage 1) renders."""
        real, late = pages.stage_page, []

        def save_then_render(*a, **k):
            if not late:
                late.append(1)
                rank, placed = self.win()
                self.result("late.json", [rank], [placed], stage="100")
            return real(*a, **k)
        with mock.patch.object(pages, "stage_page", save_then_render):
            code, lines = self.run_check()
        self.assertEqual(late, [1])
        return code, lines

    def test_a_first_winner_saved_while_the_check_runs_is_no_failure(self):
        code, lines = self.check_with_a_late_winner()
        self.assertEqual((code, lines[-1]), (0, BOARD_LINE), lines)
        self.assertIn("saved winners: best shown on 1 of 1 stages that have one", lines)

    def test_the_next_check_sees_it(self):
        self.check_with_a_late_winner()
        code, lines = self.run_check()
        self.assertEqual(code, 0, lines)
        self.assertIn("saved winners: best shown on 2 of 2 stages that have one", lines)

    def test_an_empty_art_map_fails(self):
        store.set_meta(self.db, art=art.art_meta({}, {}, {}, 0))
        self.db.commit()
        code, _, lines = self.board()
        self.assertEqual(code, 1)
        self.assertTrue(any("shown units with no portrait or faction file" in t for t in lines), lines)

    def test_no_art_key_prints_not_built_and_fails(self):
        self.db.execute("DELETE FROM meta WHERE key='art'")
        self.db.commit()
        code, last, _ = self.board()
        self.assertEqual((code, last.startswith("board: not built (no portrait map): run ")), (1, True))

    def test_every_page_without_a_board_fails(self):
        with mock.patch.object(pages, "stage_card", lambda *a, **k: ""):
            code, last, lines = self.board()
        self.assertEqual(code, 1)
        self.assertTrue(last.startswith("board: 0 of 4 stage pages"), last)

    def test_one_enemy_token_missing_fails(self):
        real = pages.board.field_svg

        def drop(foes, squares, team):
            return real(foes[1:] if foes and len(foes) > 1 and foes[0]["tid"] == 55 else foes, squares, team)
        with mock.patch.object(pages.board, "field_svg", drop):
            code, _, lines = self.board()
        self.assertEqual(code, 1)
        self.assertTrue(any("enemy tokens, hexes or squares differ from the cache" in t for t in lines), lines)

    def test_a_portrait_on_disk_but_not_on_the_page_fails(self):
        real = pages.board.field_svg
        with mock.patch.object(pages.board, "field_svg", lambda *a: real(*a).replace('<image class="face"', '<image class="x"')):
            code, _, lines = self.board()
        self.assertEqual(code, 1)
        self.assertTrue(any("image, faction or name is not the unit" in t for t in lines), lines)

    def test_an_image_for_a_file_that_is_not_there_fails_and_so_does_a_missing_file(self):
        (self.art_dir / "u" / "56.png").unlink()  # missing from the art folder: counted and failed
        code, last, lines = self.board()
        self.assertEqual(code, 1, lines)
        self.assertTrue(any("shown units with no portrait or faction file" in t for t in lines), lines)
        self.assertIn("portraits 4 of 8 enemy tiles (not in the art folder 4)", last)
        real = pages.board.field_svg  # the page draws an image for a unit whose file is gone
        with mock.patch.object(pages.board, "field_svg", lambda f, sq, t: real([dict(u, face="/art/unit/56") for u in f], sq, t)):
            code, _, lines = self.board()
        self.assertEqual(code, 1)
        self.assertTrue(any("image, faction or name is not the unit" in t for t in lines), lines)

    def test_a_winner_page_without_the_team_row_fails(self):
        with mock.patch.object(pages.board, "team_html", lambda *a, **k: ""):
            code, _, lines = self.board()
        self.assertEqual(code, 1)
        self.assertTrue(any("team row is not the winner's units" in t for t in lines), lines)

    def test_a_twin_tile_must_show_the_twins_own_name(self):
        twins = {55: {"name": "Elle"}, 1: {"name": "Ell"}}  # the fixture's enemy 55 and hero 1 stand in for the twins
        self.db.execute("DELETE FROM names WHERE kind='unit' AND id IN (1, 55)")
        self.db.executemany("INSERT INTO names VALUES ('unit', ?, 'Pair', 'en', 'c')", [(1,), (55,)])
        self.db.commit()
        real = pages.board.field_svg
        with mock.patch.dict(extra_units.TWINS, twins):
            code, last, lines = self.board()
            self.assertEqual((code, last), (0, BOARD_LINE), lines)
            for tid, side, want in ((55, 0, "image, faction or name is not the unit"), (1, 1, "tokens differ from the units")):
                def pair(foes, squares, team):
                    drawn = [foes, team]
                    drawn[side] = [dict(u, name="Pair") if u["tid"] == tid else u for u in drawn[side]]
                    return real(drawn[0], squares, drawn[1])
                with mock.patch.object(pages.board, "field_svg", pair):
                    code, _, lines = self.board()
                self.assertEqual(code, 1, tid)
                self.assertTrue(any(want in t for t in lines), lines)

    def test_a_team_with_known_squares_drawn_with_fewer_tokens_fails(self):
        real = pages.board.field_svg
        ok_code, _, _ = self.board()
        self.assertEqual(ok_code, 0)  # every square known: all units are drawn
        with mock.patch.object(pages.board, "field_svg", lambda f, sq, t: real(f, sq, t[1:])):
            code, last, lines = self.board()
        self.assertEqual(code, 1)
        self.assertTrue(any("tokens differ from the units on saved squares" in t for t in lines), lines)
        self.assertIn("team on the board 1 of 1", last)
        self.assertIn("own tokens on their cells 0 of 6", last)


class BoardBreaks(Checked):
    """WEB-9 step 1: the board is anchored on its hexagons and squares and framed by its viewBox; each break below passes the
    id and token counts and must still fail the line."""

    LABEL = "enemy tokens, hexes or squares"

    def field(self, fn):
        real = pages.board.field_svg
        with mock.patch.object(pages.board, "field_svg", lambda *a: fn(real(*a))):
            self.start()
            lines = []
            code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append)
        self.assertTrue(lines[-1].startswith("board:"), lines)
        return code, lines

    def broken(self, fn):
        code, lines = self.field(fn)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(self.LABEL in t for t in lines), lines)

    def page_broken(self, fn, label, stage=None):
        """`fn` rewrites the page of `stage` (every page when None); the check exits 1 with `label`."""
        real = pages.stage_page
        with mock.patch.object(pages, "stage_page", lambda app, s, q=None: fn(real(app, s, q)) if stage in (None, s) else real(app, s, q)):
            self.start()
            lines = []
            code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append)
        self.assertEqual(code, 1, lines)
        self.assertTrue(lines[-1].startswith("board:"), lines)
        self.assertTrue(any(label in t for t in lines), lines)

    PACK_ART = "art map is not the pack's"
    PACK_SQ = "squares are not the pack's"

    def pack_of_fixture(self):
        """The pack's art and squares as the fixture's unbroken cache holds them (call before the break)."""
        meta = dict(self.db.execute("SELECT key, value FROM meta WHERE key IN ('art', 'squares')").fetchall())
        return {"art": json.loads(meta["art"]), "squares": json.loads(meta["squares"]) if meta["squares"] else None}

    def against_pack(self, pack, label):
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append, pack_board=pack)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(label in t for t in lines), lines)

    def test_1e_one_portrait_path_for_all_units_is_not_the_pack_s_art_map(self):
        pack = self.pack_of_fixture()
        self.set_art(icon=lambda t: "u/55.png")
        self.db.commit()
        self.against_pack(pack, self.PACK_ART)

    def test_3g_every_square_shifted_three_columns_in_the_key_is_not_the_pack_s(self):
        pack = self.pack_of_fixture()
        self.set_squares({i: (i % 5 - 2 + 3, 3 + i // 5) for i in range(1, 14)})
        self.db.commit()
        self.against_pack(pack, self.PACK_SQ)

    def test_3h_slots_permuted_in_the_key_are_not_the_pack_s(self):
        pack = self.pack_of_fixture()
        cells = {i: (i % 5 - 2, 3 + i // 5) for i in range(1, 14)}
        cells[7], cells[8] = cells[8], cells[7]
        self.set_squares(cells)
        self.db.commit()
        self.against_pack(pack, self.PACK_SQ)

    UNDRAWN = "saved with squares that are not all on the board"
    MODEL = "read model are not the saved winner's"

    def undrawn(self, label=None):
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any((label or self.UNDRAWN) in t for t in lines), lines)

    def read_model(self, fn, label=None):
        """`fn` rewrites a copy of what `Site.stage` returns, for the page and the check alike."""
        real = data.Site.stage
        with mock.patch.object(data.Site, "stage", lambda site, s, *a, **k: fn(copy.deepcopy(real(site, s, *a, **k)))):
            self.undrawn(label)

    def save_slots(self):  # the fixture's matched team, now saved with its slots
        rank, placed = self.win(slots=[8, 10, 4, 5, 12])
        self.result("a.json", [rank], [placed])

    def test_3a_squares_blank_fail(self):
        store.set_meta(self.db, squares="")
        self.db.commit()
        self.undrawn()

    def test_3b_squares_an_empty_object_fail(self):
        store.set_meta(self.db, squares="{}")
        self.db.commit()
        self.undrawn()

    def test_3c_a_slot_the_team_uses_dropped_from_the_key_fails(self):
        self.set_squares({i: (i % 5 - 2, 3 + i // 5) for i in range(1, 14) if i != 8})
        self.db.commit()
        self.undrawn()

    def test_3d_the_read_model_with_no_square_for_a_matched_team_fails(self):
        def blank(d):
            if d["best"]:
                d["best"]["match"]["units"] = [[k, t, None] for k, t, _ in d["best"]["match"]["units"]]
            return d
        self.read_model(blank)

    def test_3e_the_read_model_keeping_one_unit_per_team_fails(self):
        def one(d):
            if d["best"]:
                d["best"]["match"]["units"] = d["best"]["match"]["units"][:1]
            return d
        self.read_model(one, self.MODEL)

    def test_3f_the_read_model_permuting_the_squares_of_a_team_with_saved_slots_fails(self):
        self.save_slots()

        def rotate(d):
            if d["best"]:
                u = d["best"]["match"]["units"]
                sl = [x[2] for x in u]
                d["best"]["match"]["units"] = [[k, t, sl[(i + 1) % len(u)]] for i, (k, t, _) in enumerate(u)]
            return d
        self.read_model(rotate, self.MODEL)

    NOFILE = "shown units with no portrait or faction file"

    def no_file(self):
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(self.NOFILE in t for t in lines), lines)

    def test_1a_every_unit_path_blank_fails(self):
        self.set_art(icon=lambda t: "")
        self.db.commit()
        self.no_file()

    def test_1b_art_root_none_fails(self):
        self.start()
        self.app.art_root = None
        lines = []
        self.assertEqual(check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append), 1, lines)
        self.assertTrue(any(self.NOFILE in t for t in lines), lines)

    def test_1c_art_root_a_missing_folder_fails(self):
        self.start()
        self.app.art_root = Path(self._tmp.name) / "nowhere"
        lines = []
        self.assertEqual(check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append), 1, lines)
        self.assertTrue(any(self.NOFILE in t for t in lines), lines)

    def test_1d_every_faction_path_blank_fails(self):
        self.set_art(faction=lambda t: "")
        self.db.commit()
        self.no_file()

    def test_4a_own_token_names_blank_fail(self):
        self.page_broken(lambda h: re.sub(r'(<g class="tok own.*?<text class="nm"[^>]*>)[^<]*', r"\1", h, flags=re.S),
                         "tokens differ from the units on saved squares")

    def test_4b_own_token_names_all_bob_fail(self):
        self.page_broken(lambda h: re.sub(r'(<g class="tok own.*?<text class="nm"[^>]*>)[^<]*', r"\1Bob", h, flags=re.S),
                         "tokens differ from the units on saved squares")

    def test_4c_card_names_blank_or_bob_fail(self):
        for name in ("", "Bob"):
            self.page_broken(lambda h, n=name: re.sub(r'(<div class="hcard[^>]*>.*?<span class="nm">)[^<]*', rf"\g<1>{n}", h, flags=re.S),
                             "team row is not the winner's units")

    def test_4d_a_fake_own_token_on_a_page_with_no_winner_fails(self):
        self.page_broken(lambda h: h + '<g class="tok own" data-tid="1" font-size="11"></g>', "no saved winner that show a team", stage=100)

    def test_4e_a_fake_team_row_on_a_page_with_no_winner_fails(self):
        self.page_broken(lambda h: h + '<div class="team" data-heroes="0"></div>', "no saved winner that show a team", stage=100)

    def token_break(self, kind, sub, label):
        """`sub` rewrites the first token of `kind` of every page that has one; the page must really change."""
        changed = []

        def fn(h):
            out = re.sub(rf'<g class="tok {kind}\b.*?</g>', lambda m: sub(m.group(0)), h, count=1, flags=re.S)
            changed.append(out != h)
            return out
        code, lines = self.field(fn)
        self.assertTrue(any(changed), "the break changed no page")
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(label in t for t in lines), lines)

    NM_XY = r'(<text class="nm") x="[^"]*" y="[^"]*"'
    FACE_BOX = r'(<image class="face"[^>]*?) x="[^"]*" y="[^"]*" width="[^"]*" height="[^"]*"'
    OWN = "tokens differ from the units on saved squares"

    def test_5a_names_with_no_x_and_y_fail(self):
        self.token_break("foe", lambda b: re.sub(self.NM_XY, r"\1", b), self.LABEL)

    def test_5b_a_name_x_nan_fails(self):
        self.token_break("foe", lambda b: re.sub(r'(<text class="nm") x="[^"]*"', r'\1 x="nan"', b, count=1), self.LABEL)

    def test_5c_a_name_with_no_y_fails(self):
        self.token_break("foe", lambda b: re.sub(r'(<text class="nm"[^>]*?) y="[^"]*"', r"\1", b, count=1), self.LABEL)

    def test_5d_a_face_with_no_box_fails(self):
        self.token_break("foe", lambda b: re.sub(self.FACE_BOX, r"\1", b), self.LABEL)

    def test_5e_a_face_with_no_width_fails(self):
        self.token_break("foe", lambda b: re.sub(r'(<image class="face"[^>]*?) width="[^"]*"', r"\1", b), self.LABEL)

    def test_5f_own_names_with_no_x_and_y_fail(self):
        self.token_break("own", lambda b: re.sub(self.NM_XY, r"\1", b), self.OWN)

    def test_5g_an_own_face_with_no_width_fails(self):
        self.token_break("own", lambda b: re.sub(r'(<image class="face"[^>]*?) width="[^"]*"', r"\1", b), self.OWN)

    def test_6_a_no_run_team_with_two_hero_squares_swapped_in_the_read_model_fails(self):
        self.unsaved(slots=[1, 2, 3, 4, 5, 6])

        def swap(d):
            if d["best"]:
                u = d["best"]["match"]["units"]
                u[0][2], u[1][2] = u[1][2], u[0][2]
            return d
        self.read_model(swap, self.MODEL)

    def test_2a_hex_polygons_removed_fail(self):
        self.broken(lambda h: re.sub(r"<polygon[^>]*/>", "", h))

    def test_2b_hex_polygons_collapsed_to_a_point_fail(self):
        self.broken(lambda h: re.sub(r'(<polygon class="hex [a-z]+" points=")[^"]*"', r'\g<1>5,5 5,5 5,5 5,5 5,5 5,5"', h))

    def test_2c_the_squares_not_drawn_fail(self):
        self.broken(lambda h: re.sub(r'<polygon class="hex sq"[^>]*/>', "", h))

    def test_2d_tokens_shifted_against_their_hexes_fail(self):
        def shift(h):
            def one(m):
                return re.sub(r'(<(?:rect|image) class="(?:tb|face)" x=")(-?[0-9.]+)"',
                              lambda r: f'{r.group(1)}{float(r.group(2)) + 150:.1f}"', m.group(0))
            return re.sub(r'<g class="tok foe.*?</g>', one, h, flags=re.S)
        self.broken(shift)

    def test_2e_enemy_tokens_and_hexes_moved_two_rows_with_no_own_tokens_fail(self):
        real = pages.board.field_svg
        with mock.patch.object(pages.board, "field_svg",
                               lambda foes, sq, team: real([dict(u, cell=(u["cell"][0], u["cell"][1] + 2)) for u in foes], sq, [])):
            self.start()
            lines = []
            code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(self.LABEL in t for t in lines), lines)

    def test_2f_a_face_at_minus_9999_fails(self):
        self.broken(lambda h: h.replace('<image class="face" href="/art/unit/55" x="', '<image class="face" href="/art/unit/55" x="-9999', 1))

    def test_2g_a_face_of_width_0_fails(self):
        self.broken(lambda h: re.sub(r'(<image class="face"[^>]* width=")[0-9.]+"', r'\g<1>0"', h, count=1))

    def test_2h_a_name_at_minus_9999_fails(self):
        self.broken(lambda h: re.sub(r'(<text class="nm" x=")(-?[0-9.]+)"', r'\g<1>-9999"', h, count=1))

    def test_2i_a_one_by_one_viewbox_fails(self):
        self.broken(lambda h: re.sub(r'viewBox="0 0 [0-9.]+ [0-9.]+"', 'viewBox="0 0 1 1"', h, count=1))

    def test_2j_the_svg_inside_an_html_comment_fails(self):
        self.broken(lambda h: "<!--" + h + "-->")


class BoardStillPasses(Checked):
    """What the anchored board must keep accepting (WEB-9 step 1)."""

    field = BoardBreaks.field

    def test_the_unmutated_fixture_passes_with_the_same_line(self):
        code, lines = self.field(lambda h: h)
        self.assertEqual((code, lines[-1]), (0, BOARD_LINE))

    def test_a_hero_and_a_pet_on_one_cell_pass(self):
        self.set_squares({**{i: (i % 5 - 2, 3 + i // 5) for i in range(1, 14)}, 7: (1, 3 + 8 // 5)})  # the pet's slot 7 on slot 8's cell
        self.db.commit()
        code, lines = self.field(lambda h: h)
        self.assertEqual(code, 0, lines)
        self.assertIn("own tokens on their cells 6 of 6", lines[-1])

    def with_pack(self, pack=None):
        self.start()
        lines = []
        pack = pack or BoardBreaks.pack_of_fixture(self)
        return check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append, pack_board=pack), lines

    def test_a_cache_equal_to_the_pack_passes_with_the_same_line(self):
        code, lines = self.with_pack()
        self.assertEqual((code, lines[-1]), (0, BOARD_LINE))

    def test_pack_squares_none_with_a_blank_cache_key_is_equal(self):
        self.unsaved()
        store.set_meta(self.db, squares="")
        self.db.commit()
        pack = BoardBreaks.pack_of_fixture(self)
        self.assertIsNone(pack["squares"])
        code, lines = self.with_pack(pack)
        self.assertEqual(code, 0, lines)

    def test_no_art_key_still_prints_not_built_with_a_pack(self):
        pack = BoardBreaks.pack_of_fixture(self)
        self.db.execute("DELETE FROM meta WHERE key='art'")
        self.db.commit()
        code, lines = self.with_pack(pack)
        self.assertEqual(code, 1)
        self.assertTrue(lines[-1].startswith("board: not built (no portrait map): run "), lines[-1])

    def passes(self, sql, *args):
        self.db.execute(sql, args)
        self.db.commit()
        code, lines = self.field(lambda h: h)
        self.assertEqual(code, 0, lines)

    def test_a_name_whose_status_is_not_en_shows_the_codename(self):
        self.passes("UPDATE names SET status='miss', name='' WHERE kind='unit' AND id=2")

    def test_a_unit_with_no_name_shows_unit_and_its_id(self):
        self.passes("DELETE FROM names WHERE kind='unit' AND id IN (2, 55)")

    def test_a_two_line_name_passes(self):
        self.passes("UPDATE names SET name='Alpha Beta Gamma' WHERE kind='unit' AND id=2")

    def test_a_team_with_no_slots_and_no_run_counts_as_squares_not_saved(self):
        self.unsaved()
        code, lines = self.field(lambda h: h)
        self.assertEqual(code, 0, lines)
        self.assertIn("team on the board 0 of 1 (squares not saved 1); own tokens on their cells 0 of 0", lines[-1])

    def test_a_no_run_team_with_five_heroes_and_six_slots_passes_and_is_full(self):
        self.unsaved(slots=[1, 2, 3, 4, 5, 6])  # the sixth slot is a pet's or a subordinate's: the read model lists heroes only
        code, lines = self.field(lambda h: h)
        self.assertEqual(code, 0, lines)
        self.assertIn("team on the board 1 of 1 (squares not saved 0); own tokens on their cells 5 of 5", lines[-1])

    def test_a_team_with_saved_slots_and_no_run_is_full(self):
        self.unsaved(slots=[1, 2, 3, 4, 5])
        code, lines = self.field(lambda h: h)
        self.assertEqual(code, 0, lines)
        self.assertIn("team on the board 1 of 1 (squares not saved 0); own tokens on their cells 5 of 5", lines[-1])

    def test_squares_blank_on_a_cache_whose_only_team_is_unsaved_passes(self):
        self.unsaved()
        store.set_meta(self.db, squares="")
        self.db.commit()
        code, lines = self.field(lambda h: h)
        self.assertEqual(code, 0, lines)
        self.assertIn("(squares not saved 1)", lines[-1])


class BoardMutations(Checked):
    """WEB-9 review, finding 1: each way the page can be wrong while its enemy ids and token counts stay right."""

    def broken(self, expect):
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append)
        self.assertTrue(lines[-1].startswith("board:"), lines)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(expect in t for t in lines), lines)

    def page_mutation(self, fn, expect):
        real = pages.stage_page
        with mock.patch.object(pages, "stage_page", lambda app, s, q=None: fn(real(app, s, q))):
            self.broken(expect)

    def world_mutation(self, fn, expect):
        with mock.patch.object(pages.board, "world", fn):
            self.broken(expect)

    def test_the_unmutated_page_passes(self):
        self.start()
        lines = []
        self.assertEqual(check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append), 0, lines)

    def test_swapped_col_and_row_fail(self):
        real = pages.board.world
        self.world_mutation(lambda c: real((c[1], c[0])), "enemy tokens, hexes or squares")

    def test_the_odd_row_offset_ignored_fails(self):
        real = pages.board.world
        self.world_mutation(lambda c: (real((c[0], 0))[0], real((0, c[1]))[1]), "differ from the units on saved squares")

    def test_placed_alone_catches_an_odd_row_offset_on_enemies(self):
        tw = 100.0
        px, py = tw / 1.905 * 3 ** 0.5 * 1.1, tw / 1.905 * 1.5 * 1.1 * 0.65
        cells = [("foe", 7, 0, 0), ("foe", 8, 0, 1), ("foe", 9, 3, 2)]

        def seen(offset):
            return [(k, t, 300 + px * (c + offset * 0.5 * (r % 2)), 900 - py * r, tw) for k, t, c, r in cells]
        self.assertTrue(check._placed(seen(1), cells))
        self.assertFalse(check._placed(seen(0), cells))
        self.assertFalse(check._placed([(k, t, x, y + 15, w) for k, t, x, y, w in seen(1)][:2] + seen(1)[2:], cells))

    def test_enemies_rotated_fail(self):
        real = pages.board.field_svg
        with mock.patch.object(pages.board, "field_svg",
                               lambda foes, sq, team: real([dict(u, cell=(-u["cell"][1], u["cell"][0])) for u in foes], sq, team)):
            self.broken("enemy tokens, hexes or squares")

    def test_enemies_stacked_on_one_cell_fail(self):
        real = pages.board.field_svg
        with mock.patch.object(pages.board, "field_svg",
                               lambda foes, sq, team: real([dict(u, cell=(0, 0)) for u in foes], sq, team)):
            self.broken("enemy tokens, hexes or squares")

    def test_every_own_token_replaced_by_one_hero_fails(self):
        real = pages.board.field_svg
        with mock.patch.object(pages.board, "field_svg",
                               lambda foes, sq, team: real(foes, sq, [dict(team[0], cell=u["cell"]) for u in team])):
            self.broken("tokens differ from the units on saved squares")

    def test_own_tokens_on_the_wrong_cells_fail(self):
        real = pages.board.field_svg
        with mock.patch.object(pages.board, "field_svg",
                               lambda foes, sq, team: real(foes, sq, [dict(u, cell=(u["cell"][0] + 1, u["cell"][1])) for u in team])):
            self.broken("tokens differ from the units on saved squares")

    def test_an_empty_team_row_fails(self):
        real = pages.board.team_html
        with mock.patch.object(pages.board, "team_html", lambda cards, artifact=None: real([], artifact)):
            self.broken("team row is not the winner's units")

    def test_team_cards_in_another_order_fail(self):
        real = pages.board.team_html
        with mock.patch.object(pages.board, "team_html", lambda cards, artifact=None: real(list(reversed(cards)), artifact)):
            self.broken("team row is not the winner's units")

    def test_every_portrait_pointing_at_another_unit_or_nowhere_fails(self):
        self.page_mutation(lambda h: h.replace('href="/art/unit/55"', 'href="/art/unit/56"'), "image, faction or name")
        self.page_mutation(lambda h: h.replace('class="face" href="/art/unit/55"', 'class="face" href=""'), "image, faction or name")

    def test_blank_names_fail(self):
        self.page_mutation(lambda h: re.sub(r'(<text class="nm"[^>]*>)[^<]*', r"\1", h), "image, faction or name")

    def test_no_faction_icons_fail(self):
        self.page_mutation(lambda h: re.sub(r'<image class="fac"[^>]*/>', "", h), "image, faction or name")

    def test_no_saved_teams_table_fails(self):
        self.page_mutation(lambda h: re.sub(r'<table class="teams">.*?</table>', "", h, flags=re.S),
                           "saved teams table is not the candidates")

    def test_the_last_team_drawn_instead_of_the_best_fails(self):
        self.simple("c.json")  # a second candidate of stage 1; a.json is the best
        real = pages.pick_team
        with mock.patch.object(pages, "pick_team", lambda app, data, q: real(app, data, {"file": ["c.json"], "rank": ["1"]})):
            self.broken("saved teams table is not the candidates")

    def test_a_cache_without_the_squares_key_is_named_as_not_built(self):
        self.db.execute("DELETE FROM meta WHERE key='squares'")
        self.db.commit()
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append)
        self.assertEqual(code, 1)
        self.assertTrue(lines[-1].startswith("board: not built (no squares row): run "), lines[-1])

    def test_a_build_that_saved_no_squares_fails_for_a_saved_team_with_the_undrawn_label(self):
        store.set_meta(self.db, squares="")
        self.db.commit()
        self.start()
        lines = []
        self.assertEqual(check.run_check(self.app, PACK_STAGES, 0, None, out=lines.append), 1, lines)
        self.assertTrue(any("teams saved with squares that are not all on the board" in t for t in lines), lines)
        self.assertIn("team on the board 0 of 1 (squares not saved 0); own tokens on their cells 0 of 0", lines[-1])


class HeroLines(Checked):
    """The three hero lines on the seeded heroes: 1 (max quality 3) and 2 (max quality 2) have grids, 3 has none."""
    PACK = [{"id": 1, "max_quality": 3}, {"id": 2, "max_quality": 2}]

    def run_heroes(self, heroes=None):
        seed_lore(self.db, {**lore_data(""), **({"unlisted": unlisted()} if self.WITH_UNLISTED else {})})  # hero 1 has three stories; the lore line is the eleventh
        self.build_search()
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, out=lines.append, pack_heroes=self.PACK if heroes is None else heroes)
        return code, lines

    def test_three_lines_follow_the_five(self):
        code, lines = self.run_heroes()
        self.assertEqual(code, 0, lines)
        self.assertEqual(len(lines), 21)
        self.assertRegex(lines[16], r"^search: \d+ docs \(hero 3, ")
        self.assertEqual(lines[17], OTHER_ACCOUNT_LINE)
        self.assertEqual(lines[18], NO_ROSTER_LINE)
        self.assertEqual(lines[19], NO_LEVELS_LINE)
        self.assertEqual(lines[20], BOARD_LINE)
        self.assertEqual(lines[13], REGIONS_LINE)
        self.assertEqual(lines[14], HEAD_LINE)
        self.assertEqual(lines[15], UNLISTED_LINE)
        self.assertEqual(lines[8], SKILLS_LINE)
        self.assertEqual(lines[9], SYNERGY_LINE)
        self.assertEqual(lines[10], LORE_LINE)
        self.assertEqual(lines[0], "stage pages: 4 of 4 render with the engine's enemy lineup (failed 0)")
        self.assertEqual(lines[5], "hero pages: 2 of 2 render with the engine's stats (failed 0)")
        self.assertEqual(lines[6], "hero stats: 455 of 455 grid rows in the cache")
        self.assertEqual(lines[7], "attributes: 6 engine keys; 3 with an English client name, 1 not translated, 2 with no client row")
        self.assertRegex(lines[1], r"^english: 0 of \d+ pages hold a CJK character$")

    def head(self, lines):
        return [t for t in lines if t.startswith("stage head:")]

    def head_with(self, fn, only=None):
        """The head line and the exit code with `fn(stage, html)` applied to the rendered page of `only` (every page if None)."""
        real = pages.stage_page
        with mock.patch.object(pages, "stage_page", lambda app, s, q=None: fn(s, real(app, s, q)) if only in (None, s) else real(app, s, q)):
            code, lines = self.run_heroes()
        return code, self.head(lines), lines

    def test_head_line_counts_every_page_and_exits_0(self):
        code, lines = self.run_heroes()
        self.assertEqual((code, self.head(lines)), (0, [HEAD_LINE]))

    def test_a_next_link_to_another_stage_fails(self):
        code, got, _ = self.head_with(lambda s, h: h.replace('rel="next" href="/stage/102"', 'rel="next" href="/stage/1"'), only=101)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_back_link_on_the_first_stage_fails(self):
        code, got, _ = self.head_with(lambda s, h: h.replace('<span class="prev off" aria-disabled="true">&lsaquo; Back</span>',
                                                             '<a class="prev" rel="prev" href="/stage/100">x</a>'), only=1)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_missing_season_line_fails(self):
        code, got, _ = self.head_with(lambda s, h: re.sub(r'<p class="season".*?</p>', "", h, flags=re.S), only=100)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_data_season_of_another_season_fails(self):
        code, got, _ = self.head_with(lambda s, h: h.replace('data-season="7"', 'data-season="8"'), only=100)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_heading_with_another_number_fails(self):
        code, got, _ = self.head_with(lambda s, h: h.replace("<h1>Season AFK Stage 2</h1>", "<h1>Season AFK Stage 3</h1>"), only=101)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_date_that_is_not_the_stored_one_fails(self):
        code, got, _ = self.head_with(lambda s, h: h.replace("2001-09-09T01:46:40Z", "2001-09-10T01:46:40Z"), only=100)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_page_with_dates_where_the_row_has_none_fails(self):
        store.set_meta(self.db, seasons=json.dumps({"7": dict(SEASON7, open=0, close=0)}))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual((code, self.head(lines)[0].split(" stage pages")[0]), (0, "stage head: 4 of 4"))  # no dates drawn: right
        code, got, _ = self.head_with(lambda s, h: h.replace('</p><h1>', '<time datetime="2001-09-09T01:46:40Z">x</time></p><h1>', 1), only=100)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_months_shifted_by_one_fail(self):
        code, got, _ = self.head_with(lambda s, h: h.replace("9 Sep 2001", "9 Oct 2001"), only=100)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_dates_removed_fail(self):
        code, got, _ = self.head_with(lambda s, h: re.sub(r'<span class="dates">.*?</span>', "", h, flags=re.S), only=100)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_an_extra_digit_in_the_season_number_fails(self):
        code, got, _ = self.head_with(lambda s, h: h.replace("(Mossy Vale 7)", "(Mossy Vale 77)"), only=100)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_wrong_line_position_text_fails(self):
        code, got, _ = self.head_with(lambda s, h: re.sub(r"Stage \d+ of \d+", "Stage 1 of 1", h), only=101)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_wrong_line_link_fails(self):
        code, got, _ = self.head_with(lambda s, h: h.replace('<a class="up" href="/line/3">', '<a class="up" href="/line/4">'), only=101)
        self.assertEqual((code, got[0].split(" stage pages")[0]), (1, "stage head: 3 of 4"))

    def test_a_cache_without_the_key_fails_and_names_the_build(self):
        self.db.execute("DELETE FROM meta WHERE key='seasons'")
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual((code, self.head(lines)), (1, ["stage head: not built: run `.venv/bin/python -m tools.web build --part stages`"]))

    def test_a_key_with_no_kept_name_fails(self):
        store.set_meta(self.db, seasons=json.dumps({"7": dict(SEASON7, name="", title="")}))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(any("holds no season name" in t for t in lines), lines)

    def regions(self, lines):
        return [t for t in lines if t.startswith("regions:")]

    def test_regions_key_absent_fails_and_names_the_build(self):
        self.db.execute("DELETE FROM meta WHERE key='zone_groups'")
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual((code, self.regions(lines)),
                         (1, ["regions: not built: run `.venv/bin/python -m tools.web build --part stages`"]))

    def test_a_stage_with_a_zone_chapter_that_renders_without_data_zone_fails(self):
        real = pages.stage_page
        with mock.patch.object(pages, "stage_page", lambda app, s, q=None: real(app, s, q).replace("data-zone=", "data-z=") if s == 100 else real(app, s, q)):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("regions: 3 of 4 stage pages name a zone group", self.regions(lines)[0])
        self.assertIn("  failed: stage 100: its chapter is a zone group id but the page does not say so", lines)

    def test_a_chapter_that_is_no_zone_group_is_counted_not_failed(self):
        self.db.execute("UPDATE stages SET chapter=77 WHERE stage=100")
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual((code, self.regions(lines)), (0, [REGIONS_LINE.replace("4 of 4 stage pages", "3 of 4 stage pages").replace("on 4 of 4", "on 3 of 4")]))

    def test_a_season_mismatch_is_counted_not_failed(self):
        store.set_meta(self.db, zone_groups=json.dumps({"55": {"name": "Vale", "status": "en", "season": 8}}))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual((code, self.regions(lines)), (0, [REGIONS_LINE.replace("on 4 of 4", "on 0 of 4")]))

    def unlisted(self, lines):
        return [t for t in lines if t.startswith("unlisted:")]

    def test_unlisted_summary_missing_fails_and_names_the_build(self):
        self.WITH_UNLISTED = False
        code, lines = self.run_heroes()
        self.assertEqual((code, self.unlisted(lines)),
                         (1, ["unlisted: not built: run `.venv/bin/python -m tools.web build --part lore`"]))

    def test_a_stored_unlisted_row_that_is_on_no_page_fails(self):
        from gamelab.web import lore_pages
        real = lore_pages.unlisted_page
        with mock.patch.object(lore_pages, "unlisted_page", lambda app, q: real(app, q).replace('data-row="80001"', 'data-r="80001"')):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("unlisted: 3 of 4 rows outside the index on a page", self.unlisted(lines)[0])
        self.assertIn("  1 of 4 stored rows are on no page", lines)

    def test_a_page_without_the_marking_fails(self):
        from gamelab.web import lore_pages
        real = lore_pages.unlisted_plot_page
        with mock.patch.object(lore_pages, "unlisted_plot_page",
                               lambda app, pid, q: real(app, pid, q).replace(lore_pages.UNLISTED_NOTE, "") if pid == 800 else real(app, pid, q)):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(self.unlisted(lines)[0].endswith("marked on 6 of 8 pages"), lines)

    def test_an_empty_zone_group_dict_fails_though_no_page_is_missing_one(self):
        store.set_meta(self.db, zone_groups="{}")
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(self.regions(lines)[0].startswith("regions: 0 of 4 stage pages"), lines)
        self.assertTrue(any("holds no zone group" in t for t in lines), lines)

    def test_zone_groups_with_no_shown_name_fail(self):
        store.set_meta(self.db, zone_groups=json.dumps({"55": {"name": "", "status": "miss", "season": 8}}))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("  failed: none of the stored zone groups has a name shown", lines)

    def test_a_page_naming_another_zone_group_than_the_stored_chapter_fails(self):
        real = pages.stage_page
        with mock.patch.object(pages, "stage_page", lambda app, s, q=None: real(app, s, q).replace('data-zone="55"', 'data-zone="56"') if s == 100 else real(app, s, q)):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("  failed: stage 100: the page names a zone group other than the stage's stored chapter", lines)

    def test_a_plot_page_with_a_heading_and_no_rows_fails(self):
        from gamelab.web import lore_pages
        real = lore_pages.unlisted_plot_page
        with mock.patch.object(lore_pages, "unlisted_plot_page",
                               lambda app, pid, q: real(app, pid, q).replace('data-row=', 'data-r=') if pid == 800 else real(app, pid, q)):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(any(t.startswith("  failed: unlisted plot 800") for t in lines), lines)

    def test_an_empty_female_list_page_fails(self):
        from gamelab.web import lore_pages
        real = lore_pages.unlisted_page
        empty = lambda app, q: lore_pages.layout(lore_pages.UNLISTED_TITLE, "<p>nothing</p>", app.banners)
        with mock.patch.object(lore_pages, "unlisted_page", lambda app, q: empty(app, q) if q.get("g") == ["f"] else real(app, q)):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(any(t.startswith("  failed: unlisted page 1 (g=f)") for t in lines), lines)
        self.assertNotRegex(self.unlisted(lines)[0], r"marked on (\d+) of \1 pages")

    def test_an_unknown_tag_in_an_unlisted_text_is_counted_in_the_lore_line(self):
        real = unlisted

        def bad():
            u = real()
            u["rows"][0]["text"] = {"en": "late <bogus>x</bogus>", "status": "en", "sm": "en", "sf": "en"}
            return u
        with mock.patch.dict(globals(), {"unlisted": bad}):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("markup: 2 unknown tags", [t for t in lines if t.startswith("lore:")][0])

    def test_a_cache_without_lore_rows_prints_not_built_and_fails(self):
        with self.db:
            self.db.execute("DELETE FROM lore_docs")
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, out=lines.append, pack_heroes=self.PACK)
        self.assertEqual(code, 1)
        self.assertEqual(lines[10], "lore: not built: run `.venv/bin/python -m tools.web build --part lore`")

    def test_a_pack_hero_not_in_the_cache_is_a_failed_page(self):
        code, lines = self.run_heroes(self.PACK + [{"id": 999, "max_quality": 1}])
        self.assertEqual(code, 1)
        self.assertIn("hero pages: 2 of 3 render with the engine's stats (failed 1)", lines)
        self.assertIn("  failed: 999: not in the cache", lines)

    def test_a_hero_page_without_a_stats_table_is_a_failed_page(self):
        code, lines = self.run_heroes(self.PACK + [{"id": 3, "max_quality": 2}])
        self.assertEqual(code, 1)
        self.assertIn("  failed: 3: no stats table", lines)
        self.assertIn("hero stats: 455 of 637 grid rows in the cache", lines)

    def test_a_cache_without_the_heroes_part_names_the_build(self):
        with self.db:
            for t in ("heroes", "hero_stats", "attrs"):
                self.db.execute(f"DELETE FROM {t}")
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("hero pages: 0 of 2 render with the engine's stats (failed 2)", lines)
        self.assertTrue(any("tools.web build --part heroes" in t for t in lines))

    def test_a_cjk_character_on_a_hero_page_is_counted_by_page_and_source(self):
        import json as _json
        doc = _json.loads(self.db.execute("SELECT json FROM heroes WHERE id=1").fetchone()[0])
        doc["title"] = {"en": "乙丙", "status": "en"}  # shown: its status is en
        self.db.execute("UPDATE heroes SET json=? WHERE id=1", (_json.dumps(doc),))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(lines[1].startswith("english: 4 of "), lines[1])  # the default and the `?text=mn` page, and the two lore genders
        self.assertIn("  4 pages from heroes", lines)
        self.assertTrue(all(ord(c) < 128 for t in lines for c in t), "stdout holds CJK text")


class SkillsLine(Checked):
    """The skills line and what fails it (the seeded skills: heroes 1 and 2 of the pack, hero 3 has none)."""
    PACK = HeroLines.PACK
    run_heroes = HeroLines.run_heroes

    def test_the_whole_check_passes_with_the_line_last(self):
        code, lines = self.run_heroes()
        self.assertEqual((code, lines[8], lines[9], len(lines)), (0, SKILLS_LINE, SYNERGY_LINE, 21))

    def edit(self, hero, fn):
        d = json.loads(self.db.execute("SELECT json FROM hero_skills WHERE hero=?", (hero,)).fetchone()[0])
        fn(d)
        self.db.execute("UPDATE hero_skills SET json=? WHERE hero=?", (json.dumps(d), hero))
        self.db.commit()

    def test_the_line_is_the_one_the_count_prints(self):
        from gamelab.web import build, skills
        docs, gl = build.load_skill_docs(self.db)
        self.start()
        line, details, ok = skills.summarize(docs, gl, 2)
        self.assertEqual((line, details, ok), (SKILLS_LINE, [], True))

    def test_an_unknown_tag_fails(self):
        self.edit(2, lambda d: d["skills"][0]["ep"].update(en="a<blink>b</blink>"))
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("markup: 1 unknown tags", lines[8])

    def test_a_key_with_no_tip_and_no_picture_fails(self):
        self.db.execute("UPDATE glossary SET json=? WHERE key='Pic'", (json.dumps(
            {"kind": "none", "table": None, "pic": None, "en": "", "status": "empty"}),))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("links: 2 of 3 keys resolve", lines[8])
        self.assertIn("  link key with no tip and no picture: Pic", lines)

    def fell(self, variant):
        def fall(d):
            d["skills"].append(dict(d["skills"][0], SkillID=99))
            for r in d["skills"]:
                r[variant] = {"en": "one sentence", "status": "en"}
        self.edit(1, fall)
        code, lines = self.run_heroes()
        self.assertEqual(code, 1, variant)
        self.assertIn("fallback text 1 of 2 heroes", lines[8])
        self.assertIn("  fallback text: hero 1 (the server inputs are missing?)", lines)

    def test_a_hero_that_fell_back_in_mn_fails(self):
        self.fell("mn")

    def test_a_hero_that_fell_back_in_ep_fails(self):
        self.fell("ep")

    def test_a_link_with_nothing_to_show_fails(self):
        self.edit(2, lambda d: d["skills"][0]["ep"].update(en='<link=Pic><sprite name="x"></link>'))
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("  link with nothing to show: Pic", lines)

    def test_a_pack_hero_without_skills_is_a_failed_page(self):
        code, lines = self.run_heroes(self.PACK + [{"id": 3, "max_quality": 2}])
        self.assertEqual(code, 1)
        self.assertIn("  failed: hero 3: no skills in the cache", lines)

    def test_a_cache_without_the_skills_part_names_the_build(self):
        with self.db:
            self.db.execute("DELETE FROM hero_skills")
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(any("tools.web build --part skills" in t for t in lines))

    def test_a_cjk_character_only_in_an_mn_text_reaches_the_page_scan(self):
        self.edit(1, lambda d: d["skills"][1]["mn"].update(en="乙丙"))  # status en: shown on `?text=mn` only
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(lines[1].startswith("english: 1 of "), lines[1])
        self.assertIn("  1 pages from hero_skills", lines)

    def test_each_hero_page_is_counted_twice(self):
        code, lines = self.run_heroes()
        # 4 stage pages, index, 1 line, heroes, stats, glossary, 2 pages for each of the 2 heroes, then /synergy 4 and /guide,
        # then the lore pages: 6 pages in two genders, the story pages (story, 1 chapter, 2 lines, 1 talk page) in two genders, and hero 1's page in two genders, then the unlisted list page and 3 plot pages in two genders
        self.assertEqual(lines[1], "english: 0 of 49 pages hold a CJK character")

    def test_the_glossary_page_is_rendered_and_scanned_for_cjk(self):
        self.db.execute("UPDATE glossary SET json=? WHERE key='Alpha'", (json.dumps(
            {"kind": "tip", "table": "x", "pic": None, "en": "乙丙", "status": "en"}),))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("  1 pages from glossary", [t for t in lines if "glossary" in t][:1] or lines)


class PictureLine(Checked):
    """The glossary pictures line (WEB-6): the seed has `Pic` (picture-only, `p/q.png`) and `Alpha` (a tip, `a/b.png`), both
    linked from hero 1's skills."""
    PACK = HeroLines.PACK
    run_heroes = HeroLines.run_heroes

    def put(self, *rels):
        self.art = Path(self._tmp.name) / "art"
        for rel in rels:
            f = self.art / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(png_bytes())

    def run_with(self, *rels):
        self.put(*rels)
        orig = self.start

        def start():
            orig()
            self.app.art_root = self.art
            return self
        self.start = start
        code, lines = self.run_heroes()
        return code, [t for t in lines if t.startswith("glossary pictures:")]

    def test_every_picture_shown(self):
        code, got = self.run_with("p/q.png", "a/b.png")
        self.assertEqual((code, got), (0, ["glossary pictures: 2 of 2 keys with a picture show it (not in the art folder 0); "
                                           "picture-only 1 of 1; linked from hero skills 2 of 2"]))

    def test_a_missing_file_is_reported_and_does_not_fail(self):
        code, got = self.run_with("a/b.png")
        self.assertEqual((code, got), (0, ["glossary pictures: 1 of 2 keys with a picture show it (not in the art folder 1); "
                                           "picture-only 0 of 1; linked from hero skills 1 of 2"]))

    def test_a_present_file_that_the_route_does_not_show_fails(self):
        from gamelab.web import server
        real = server.route
        fake = lambda app, path, query: (404, "text/html", b"") if path == "/pic/Pic" else real(app, path, query)  # noqa: E731
        with mock.patch.object(server, "route", fake):
            code, got = self.run_with("p/q.png", "a/b.png")
        self.assertEqual(code, 1)
        self.assertIn("1 of 2 keys with a picture show it (not in the art folder 0)", got[0])

    def test_a_present_file_that_the_page_does_not_show_fails(self):
        with mock.patch.object(hero_pages_mod, "picture_html", lambda app, key, entry: ""):
            code, got = self.run_with("p/q.png", "a/b.png")
        self.assertEqual(code, 1)
        self.assertIn("0 of 2 keys with a picture show it (not in the art folder 0)", got[0])

    def refused(self, data):
        self.put("a/b.png", "p/q.png")
        (self.art / "p" / "q.png").write_bytes(data)  # present but refused; run_with only rewrites the one it is given
        code, got = self.run_with("a/b.png")
        self.assertEqual(code, 1)
        self.assertIn("1 of 2 keys with a picture show it (not in the art folder 0)", got[0])

    def test_a_garbage_file_fails_and_is_not_counted_absent(self):
        self.refused(b"\x00" * 100)

    def test_an_oversize_file_fails_and_is_not_counted_absent(self):
        from gamelab.web import server
        self.refused(png_bytes() + b"\x00" * server.MAX_PIC)

    def test_an_eight_byte_file_is_reported_without_a_traceback(self):
        self.refused(b"\x89PNG\r\n\x1a\n")

    def test_a_stored_path_not_ending_png_with_a_file_there_fails(self):
        self.put("a/b.png")
        with self.db:
            self.db.execute("UPDATE glossary SET json=? WHERE key='Pic'", (json.dumps(
                {"kind": "picture", "table": None, "pic": "p/q.jpg", "en": "", "status": "empty"}),))
        self.put("p/q.jpg")
        code, got = self.run_with()
        self.assertEqual(code, 1)
        self.assertIn("not in the art folder 0)", got[0])

    def test_no_glossary_rows_prints_no_glossary_and_passes(self):
        self.start()
        with self.db:
            self.db.execute("DELETE FROM glossary")
        self.app.glossary_cache = None
        self.assertEqual(check.picture_lines(self.app), (["glossary pictures: no glossary"], True))


class SynergyLine(Checked):
    """The synergy line (WEB-3 step 6): the seeded pools are A (heroes 1, 2, 4, 5) and B (2, 6, 7, 8); the pack has 1 and 2."""
    PACK = HeroLines.PACK
    run_heroes = HeroLines.run_heroes

    def line(self, lines):
        return [t for t in lines if t.startswith("synergy:")]

    def test_the_line_and_its_exit(self):
        code, lines = self.run_heroes()
        self.assertEqual((code, self.line(lines)), (0, [SYNERGY_LINE]))

    def test_a_cell_without_an_interval_fails(self):
        row = self.db.execute("SELECT key, json FROM synergy WHERE key LIKE 'pool/%' ORDER BY key").fetchall()
        for key, doc in row:
            d = json.loads(doc)
            if d["heroes_ids"] == [1, 2, 4, 5]:
                d["pairs"][0]["lo"] = d["pairs"][0]["hi"] = None
                self.db.execute("UPDATE synergy SET json=? WHERE key=?", (json.dumps(d), key))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("synergy: 5 of 6 pairs", self.line(lines)[0])

    def test_a_searched_hero_page_without_the_section_fails(self):
        from gamelab.web import synergy_pages
        with mock.patch.object(synergy_pages, "works_with", lambda app, hid: ""):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("partners on 0 of 2 searched hero pages", self.line(lines)[0])

    def test_a_missing_guide_section_fails(self):
        from gamelab.web import synergy_pages
        real = synergy_pages.guide_page
        with mock.patch.object(synergy_pages, "guide_page", lambda app, q: real(app, q).replace('id="s3"', 'id="x"')):
            code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("guide sections 6 of 7", self.line(lines)[0])

    def test_a_cache_built_before_the_squares_row_does_not_print_7_of_7(self):
        self.db.execute("DELETE FROM synergy WHERE key = 'squares'")
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertIn("guide sections 6 of 7", self.line(lines)[0])
        self.assertTrue(any("built by an older version" in t and "no squares row" in t for t in lines), lines)

    def test_an_old_stored_version_fails_and_names_the_build(self):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES ('synergy_version', '1')")
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(any("stored 1" in t and "build --part synergy" in t for t in lines), lines)

    def test_a_cjk_character_on_the_synergy_pages_fails(self):
        doc = json.loads(self.db.execute("SELECT json FROM heroes WHERE id=1").fetchone()[0])
        doc["name"] = {"en": "乙丙", "status": "en"}
        self.db.execute("UPDATE heroes SET json=? WHERE id=1", (json.dumps(doc),))
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertTrue(any("pages from heroes" in t for t in lines), lines)

    def test_not_built_fails_only_when_a_history_store_exists(self):
        self.db.execute("DELETE FROM synergy")
        self.db.commit()
        self.assertTrue((self.hist / "battles.db").is_file())
        code, lines = self.run_heroes()
        self.assertEqual(code, 1)
        self.assertEqual(self.line(lines), ["synergy: not built: run `.venv/bin/python -m tools.web build --part synergy`"])
        from types import SimpleNamespace
        app = SimpleNamespace(site=SimpleNamespace(history_dir=Path(self._tmp.name) / "no-such-folder"))
        got, ok = check.synergy_lines(app, {"syn_pools": {}}, self.PACK)
        self.assertEqual((ok, got[0].startswith("synergy: not built")), (True, True))

    def test_heroes_only_in_small_pools_are_counted_apart(self):
        from tests.test_web_synergy_pages import pool_doc
        from gamelab.web import build
        d = pool_doc([3, 90, 91, 92], 5)
        self.db.execute("INSERT INTO synergy VALUES (?, ?)", (build.pool_key(d["heroes_ids"]), json.dumps(d)))
        self.db.commit()
        code, lines = self.run_heroes(self.PACK + [{"id": 3, "max_quality": 2}, {"id": 999, "max_quality": 1}])
        got = self.line(lines)[0]
        self.assertIn("partners on 2 of 2 searched hero pages, 0 say not searched, 1 only in pools too small to measure;", got)

    def test_a_changed_history_store_is_said_on_the_line_and_the_page(self):
        store.set_meta(self.db, synergy_store="1:2")
        self.db.commit()
        code, lines = self.run_heroes()
        self.assertIn("  The history store changed since this was measured", " ".join(lines))
        self.assertIn("history store changed since this was measured", self.get("/synergy")[2])
        self.assertIn("history store changed since this was measured", self.get("/guide")[2])


class SearchLine(Checked):
    """The search line (WEB-5 step 5): the index, its sample and its queries, on the seeded cache."""
    PACK = HeroLines.PACK
    run_heroes = HeroLines.run_heroes

    def line(self, lines):
        return [t for t in lines if t.startswith("search:")][0]

    def test_the_line_has_the_outcome_shape_and_passes(self):
        code, lines = self.run_heroes()
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[-5], self.line(lines))  # the account line, the roster line, the levels line, then the board line, follow search
        self.assertEqual(lines[-4], OTHER_ACCOUNT_LINE)
        self.assertEqual(lines[-3], NO_ROSTER_LINE)
        self.assertEqual(lines[-2], NO_LEVELS_LINE)
        self.assertTrue(lines[-1].startswith("board:"), lines)
        self.assertRegex(self.line(lines), r"^search: \d+ docs \(hero 3, skill 4, glossary 2, stat 3, guide 8, chapter 1, line 2, "
                         r"story 2, archive 6, dialogue 3, unlisted 4, stage 5\); dialogue rows indexed 3 of 3 shown; "
                         r"sample 43 of 43 results open a page that holds their text; slowest of 8 fixed queries \d+ ms; "
                         r"docs holding CJK 0$")

    def test_no_index_prints_not_built_and_exits_1(self):
        seed_lore(self.db, {**lore_data(""), "unlisted": unlisted()})
        self.start()
        lines = []
        code = check.run_check(self.app, PACK_STAGES, out=lines.append, pack_heroes=self.PACK)
        self.assertEqual(code, 1)
        self.assertEqual(lines[16], "search: not built: run `.venv/bin/python -m tools.web build --part search`")

    def test_an_index_older_than_the_cache_exits_1(self):
        self.run_heroes()
        with self.db:
            self.db.execute("DELETE FROM glossary WHERE key IN (SELECT key FROM glossary LIMIT 1)")
        code, lines = self.run_heroes_no_build()
        self.assertEqual(code, 1)
        self.assertEqual(self.line(lines), "search: the index is older than the cache: run `.venv/bin/python -m tools.web build --part search`")

    def run_heroes_no_build(self):
        """Check again on the app `run_heroes` started (a second `start` would leave the first server running)."""
        lines = []
        code = check.run_check(self.app, PACK_STAGES, out=lines.append, pack_heroes=self.PACK)
        return code, lines

    def test_a_sample_miss_lists_the_url_and_fails(self):
        self.run_heroes()
        with self.db:
            self.db.execute("UPDATE search SET body='text no page holds' WHERE url='/hero/1' AND kind='hero'")
        code, lines = self.run_heroes_no_build()
        self.assertEqual(code, 1)
        self.assertIn("  failed: sample: /hero/1: the page does not hold body line 1 of 1", lines)
        self.assertRegex(self.line(lines), r"sample 42 of 43 results")

    def test_a_shown_dialogue_row_missing_from_the_index_fails(self):
        self.run_heroes()
        with self.db:
            self.db.execute("DELETE FROM search WHERE kind='dialogue' AND url='/lore/plot/500'")
        code, lines = self.run_heroes_no_build()
        self.assertEqual(code, 1)
        self.assertRegex(self.line(lines), r"dialogue rows indexed 1 of 3 shown")

    def test_a_slow_query_fails_the_line(self):
        self.run_heroes()
        with mock.patch.object(check, "_slowest_ms", return_value=250.0):
            code, lines = self.run_heroes_no_build()
        self.assertEqual(code, 1)
        self.assertIn("slowest of 8 fixed queries 250 ms", self.line(lines))

    def test_whole_kinds_missing_from_the_index_fail_the_line(self):
        """Seven kinds deleted from the stored index."""
        self.run_heroes()
        gone = ("hero", "skill", "guide", "line", "archive", "unlisted", "stage")
        with self.db:
            self.db.execute(f"DELETE FROM search WHERE kind IN ({','.join('?' * len(gone))})", gone)
        code, lines = self.run_heroes_no_build()
        self.assertEqual(code, 1)
        for k in gone:
            self.assertIn(f"  failed: kind {k}: the cache holds shown text for it and the index has no document of it", lines)
        self.assertTrue(any(t.startswith("  failed: index: ") and "not in the index" in t for t in lines))
        self.assertTrue(any(t.startswith("  failed: index missing: archive /lore/") for t in lines))

    def test_an_indexer_that_makes_nothing_for_a_kind_fails_the_line(self):
        """Review finding 1: the index and `docs()` agree (both lack the kind): the source tables say it should be there."""
        with mock.patch.object(search, "_stages", lambda app: iter(())):
            code, lines = self.run_heroes()
            code2, lines2 = self.run_heroes_no_build()
        self.assertEqual(code2, 1)
        self.assertIn("  failed: kind stage: the cache holds shown text for it and the index has no document of it", lines2)
        self.assertFalse(any("index missing" in t for t in lines2))

    def test_the_stage_urls_moved_one_place_fail_the_line_by_the_samples_alone(self):
        """Review finding 2: with the whole-row comparison switched off, every body line of a sampled document is tested."""
        self.run_heroes()
        moved = {"/stage/1": "/stage/100", "/stage/100": "/stage/101", "/stage/101": "/stage/102", "/stage/102": "/stage/1"}
        with self.db:
            for old, new in moved.items():
                self.db.execute("UPDATE search SET url=? WHERE kind='stage' AND url=?", (new + "#", old))
            self.db.execute("UPDATE search SET url=substr(url, 1, length(url) - 1) WHERE kind='stage' AND url LIKE '%#'")
        with mock.patch.object(check, "_index_differences", return_value=(0, 0, [])):
            code, lines = self.run_heroes_no_build()
        self.assertEqual(code, 1)
        self.assertTrue(any(t.startswith("  failed: sample: /stage/") and "does not hold body line" in t for t in lines), lines)
        code, lines = self.run_heroes_no_build()  # with the comparison on, it is found as well
        self.assertTrue(any(t.startswith("  failed: index: ") for t in lines))

    def test_an_index_of_another_version_fails_the_line(self):
        """Review finding 8."""
        self.run_heroes()
        with self.db:
            store.set_meta(self.db, search_version=99)
        code, lines = self.run_heroes_no_build()
        self.assertEqual(code, 1)
        self.assertEqual(self.line(lines), "search: the index was made by another version of the indexer (stored 99, now 1): "
                         "run `.venv/bin/python -m tools.web build --part search`")

    def test_the_english_line_does_not_count_the_search_pages(self):
        code, lines = self.run_heroes()
        before = lines[1]
        again = self.run_heroes_no_build()[1]
        self.assertEqual(again[1], before)
        self.assertRegex(before, r"^english: 0 of \d+ pages hold a CJK character$")


class Replays(Checked):
    def test_sample_with_a_matching_report_compares_battles(self):
        self.start()
        self.report({"result": 1, "damage": 5, "battle_secs": 3})
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 1, self.runner(), out=lines.append)
        self.assertEqual(lines[4], "replay sample: 1 of 1 jobs finish; compared 2 battles, 2 equal")
        self.assertEqual(code, 0)

    def test_a_differing_battle_fails(self):
        self.start()
        self.report({"result": 0, "damage": 5, "battle_secs": 3})
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 1, self.runner(), out=lines.append)
        self.assertEqual((code, lines[4]), (1, "replay sample: 1 of 1 jobs finish; compared 2 battles, 0 equal"))

    def test_compared_0_fails_the_replay_check(self):
        self.start()
        lines = []
        self.assertEqual(check.run_check(self.app, PACK_STAGES, 1, self.runner(), out=lines.append), 1)
        self.assertEqual(lines[4], "replay sample: 1 of 1 jobs finish; compared 0 battles, 0 equal")
        lines = []
        self.assertEqual(check.run_check(self.app, PACK_STAGES, 1, self.runner("raise SystemExit(2)"), out=lines.append), 1)
        self.assertEqual(lines[4], "replay sample: 0 of 1 jobs finish; compared 0 battles, 0 equal")

    def test_a_job_that_replayed_only_other_pack_battles_fails(self):
        self.start()
        self.report({"result": 1, "damage": 5, "battle_secs": 3})
        lines = []
        code = check.run_check(self.app, PACK_STAGES, 1, self.runner(_wj.OK.replace("'same'", "'other pack'")), out=lines.append)
        self.assertEqual(code, 1)
        self.assertIn("1 jobs replayed no battle of this pack", lines[4])

    def test_a_report_of_another_engine_is_ignored(self):
        self.start()
        self.report({"result": 0, "damage": 0, "battle_secs": 0})
        doc = json.loads((self.recheck_dir / "r.json").read_text(encoding="utf-8"))
        doc["engine_digest"] = "f" * 16
        (self.recheck_dir / "r.json").write_text(json.dumps(doc), encoding="utf-8")
        self.app.site.invalidate()
        self.app.site._report_sig = None
        lines = []
        check.run_check(self.app, PACK_STAGES, 1, self.runner(), out=lines.append)
        self.assertIn("compared 0 battles", lines[4])


class Cli(unittest.TestCase):
    def test_check_without_a_cache_exits_2_naming_the_build(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stderr(err):
            self.assertEqual(web.main(["check", "--dir", d]), 2)
        self.assertIn("tools.web build", err.getvalue())

    def test_serve_build_runs_the_build_in_a_child_and_stops_when_it_fails(self):
        err = io.StringIO()
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=3)) as run, contextlib.redirect_stderr(err):
            self.assertEqual(web.main(["serve", "--build", "--dir", "/nonexistent-web-dir", "--port", "0"]), 3)
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[1:5], ["-m", "tools.web", "build", "--dir"][:4])
        self.assertIn("not serving", err.getvalue())

    def test_serve_without_build_does_not_start_one(self):
        with mock.patch("subprocess.run") as run, contextlib.redirect_stderr(io.StringIO()):
            web.main(["serve", "--dir", "/nonexistent-web-dir", "--port", "0"])
        run.assert_not_called()


for _n in dir(_ws.Matched):  # Checked inherits Matched's tests: run only the ones defined here
    for _c in (Checked, Lines, HeroLines, Replays):
        if _n.startswith("test") and _n not in vars(_c) and _c is Checked:
            setattr(_c, _n, None)
del _n, _c

if __name__ == "__main__":
    unittest.main()


NUMBERS = {"tid": 1, "level": 2, "epLevel": 3, "quality": 4, "exclusiveLevel": 5, "skinID": 6,
           "exclusiveActivated": 7, "hasGloryWing": 8, "gemIDs": 9}
ROSTER_TIDS = (11, 12, 13)


def hero_record(tid, level, ep, quality):
    return {"tid": tid, "level": level, "epLevel": ep, "quality": quality, "exclusiveLevel": 0, "skinID": 0,
            "exclusiveActivated": False, "hasGloryWing": False, "gemIDs": []}


class OtherAccountLine(unittest.TestCase):
    """ENV-2 step 9: the line counts saved winning teams recorded by another uid than the cache's account."""

    unlabelled = None

    def app(self, uid, *uids):
        entries = [{"stage": 1, "inputs": {"account": {"uid": u} if u is not None else {}},
                    "doc": {"ranking": [{"team": [1, 2, 3, 4, 5], "wins": 2, "seeds": 2, "damage": 1}], "placed": []}}
                   for u in uids]
        site = types.SimpleNamespace(uid=uid, unlabelled=self.unlabelled, _index=lambda: {"by_stage": {1: entries}})
        return types.SimpleNamespace(site=site)

    def test_zero_when_every_team_is_the_accounts_or_unrecorded(self):
        self.assertEqual(check.account_lines(self.app(11, 11, None)),
                         (["saved teams of another account on the board: 0 of 2"], True))

    def test_a_team_of_another_uid_fails(self):
        self.assertEqual(check.account_lines(self.app(11, 11, 22)),
                         (["saved teams of another account on the board: 1 of 2"], False))

    def test_the_unlabelled_rule_counts(self):  # review fix 2: a result with no account belongs to the unlabelled account
        self.unlabelled = 11
        self.assertEqual(check.account_lines(self.app(22, None))[0],
                         ["saved teams of another account on the board: 1 of 1"])
        self.assertEqual(check.account_lines(self.app(11, None))[1], True)
        self.unlabelled = None  # none set: unrecorded results count for everyone
        self.assertEqual(check.account_lines(self.app(22, None))[1], True)

    def test_a_site_whose_filter_is_removed_fails_the_line(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock
        from gamelab.web import data

        def write(folder, name, uid):
            doc = {"inputs": {"seed_list": [1, 2], "account": {"uid": uid}},
                   "stages": {"1": {"ranking": [{"team": [1, 2, 3, 4, 5], "wins": 2, "seeds": 2, "damage": 1}],
                                    "placed": []}}}
            (Path(folder) / name).write_text(json.dumps(doc), encoding="utf-8")
        with tempfile.TemporaryDirectory() as t:
            write(t, "a.json", 11)
            write(t, "b.json", 22)
            make = lambda: types.SimpleNamespace(site=data.Site(None, t, t, t, t, uid=22, unlabelled=None))
            self.assertEqual(check.account_lines(make()), (["saved teams of another account on the board: 0 of 1"], True))
            with mock.patch.object(data, "result_is_of", lambda *a: True):  # the site's filter removed
                got = check.account_lines(make())
            self.assertEqual(got, (["saved teams of another account on the board: 1 of 2"], False))

    def test_no_registry_counts_nothing_as_another(self):
        self.assertEqual(check.account_lines(self.app(None, 11, 22))[1], True)


class RosterLine(Checked):
    """The `roster:` line (WEB-10 step 4): `/account` against the newest roster of the login list. Each break below changes
    the page or the stored data (asserted) and must fail the line; the passing cases come first."""
    OK_LINE = ("roster: 3 account rows of version 2 under rule 9; the engine played the login's level 3, season level 3, quality 3 "
               "of 3; /account lists 3 of 3 with the newest login's quality, level and season level")

    def seed(self, key=True, version="2", rows=ROSTER_TIDS, played_ep=None):
        """Rows of the three heroes at the newest login (level 100+t, season level 20+t, quality 3), plus the login list."""
        with self.db:
            self.db.execute("DELETE FROM account")
            for t in rows:
                doc = {"hero": t, "level": 100 + t, "epLevel": 20 + t, "quality": 3,
                       "played": {"level": 100 + t, "epLevel": 20 + t if played_ep is None else played_ep, "quality": 3},
                       "fixed_attribs": {}, "attribs": {}, "power": 5.0, "epGs": 0, "gs": 0, "equal": None, "boundary": False}
                self.db.execute("INSERT INTO account VALUES (?, ?)", (t, json.dumps(doc)))
            meta = {"account_rule": 9, "account_use_ep": 1, "account_login_ms": 2000}
            self.db.execute("DELETE FROM meta WHERE key = 'account_version'")
            if version is not None:
                meta["account_version"] = version
            store.set_meta(self.db, **meta)
            if key:
                old = {t: hero_record(t, 1, 0, 1) for t in ROSTER_TIDS}
                new = {t: hero_record(t, 100 + t, 20 + t, 3) for t in ROSTER_TIDS}
                store.set_meta(self.db, **{levels.KEY: json.dumps(levels.doc([(1000, "a", old), (2000, "b", new)], NUMBERS, {9: True, 4: True}))})
        self.start()

    def edit_row(self, tid, **kw):
        row = json.loads(self.db.execute("SELECT json FROM account WHERE hero=?", (tid,)).fetchone()[0])
        before = dict(row)
        row.update(kw)
        self.assertNotEqual(row, before, "the break changed nothing")
        with self.db:
            self.db.execute("UPDATE account SET json=? WHERE hero=?", (json.dumps(row), tid))

    def edit_page(self, fn):
        """Make /account return `fn(page)`; fails the test when `fn` left the page as it was."""
        self.unpatch()
        real = check.account_pages.account_page

        def page(app, query):
            old = real(app, query)
            new = fn(old)
            self.assertNotEqual(new, old, "the break changed nothing on the page")
            return new
        self._patcher = mock.patch.object(check.account_pages, "account_page", page)
        self._patcher.start()
        self.addCleanup(self.unpatch)

    def unpatch(self):
        patcher, self._patcher = getattr(self, "_patcher", None), None
        if patcher:
            patcher.stop()

    def row_html(self, tid):
        page = check.account_pages.account_page(self.app, {})
        return re.search(rf'<tr data-hero="{tid}">.*?</tr>', page, re.S).group(0)

    def fails(self, *wants):
        lines, ok = check.roster_lines(self.app)
        self.assertFalse(ok, lines)
        self.assertTrue(lines[-1].startswith("roster:"), lines)
        for w in wants:
            self.assertTrue(any(w in t for t in lines), (w, lines))
        return lines

    def test_a_matching_page_passes_and_the_line_is_before_the_board_line(self):
        self.seed()
        self.assertEqual(check.roster_lines(self.app), ([self.OK_LINE], True))
        code, lines = self.run_check()
        self.assertEqual((code, lines[-3], lines[-2].startswith("levels:"), lines[-1].startswith("board:")),
                         (0, self.OK_LINE, True, True), lines)

    def test_rows_played_at_other_season_levels_still_pass(self):
        self.seed(played_ep=0)  # the played values are not the page's: the page lists the login's
        lines, ok = check.roster_lines(self.app)
        self.assertTrue(ok, lines)
        self.assertIn("season level 0, quality 3 of 3", lines[-1])

    def test_no_rows_passes_and_says_so(self):
        self.assertEqual(check.roster_lines(self.start().app), ([NO_ROSTER_LINE], True))

    def test_no_rows_but_a_row_on_the_page_fails(self):
        self.start()
        self.edit_page(lambda p: p + '<tr data-hero="5"><td>x</td></tr>')
        self.fails("with no account rows")

    def test_rows_of_another_version_fail_with_the_command(self):
        for version in ("1", None, "3"):
            self.seed(version=version)
            lines, ok = check.roster_lines(self.app)
            self.assertFalse(ok)
            have = version or "unknown"
            self.assertEqual(lines, [f"roster: not shown: account rows of version {have}, this code reads 2: "
                                     "run `.venv/bin/python -m tools.web account CAPTURES...`"])

    def test_no_login_list_fails(self):
        self.seed(key=False)
        self.fails("no login list in the cache")

    def test_a_level_one_higher_than_the_newest_roster_fails(self):
        self.seed()
        self.edit_row(12, level=113)
        self.fails("differ from the newest roster")

    def test_a_season_level_of_0_where_the_roster_has_one_fails(self):
        self.seed()
        self.edit_row(12, epLevel=0)
        self.fails("differ from the newest roster")

    def test_a_quality_that_differs_fails(self):
        self.seed()
        self.edit_row(11, quality=4)
        self.fails("differ from the newest roster")

    def test_a_row_missing_from_the_page_fails(self):
        self.seed()
        row = self.row_html(12)
        self.edit_page(lambda p: p.replace(row, ""))
        self.fails("the page does not list")

    def test_a_row_missing_from_the_data_fails(self):
        self.seed(rows=(11, 12))
        self.fails("the page does not list")

    def test_an_extra_row_fails(self):
        self.seed(rows=(11, 12, 13, 14))
        self.fails("differ from the newest roster or are not in it")

    def test_the_key_changed_after_the_rows_were_written_fails(self):
        self.seed()
        doc = json.loads(self.db.execute("SELECT value FROM meta WHERE key=?", (levels.KEY,)).fetchone()[0])
        before = json.dumps(doc)
        doc["rosters"][doc["logins"][-1]["roster"]]["12"]["level"] += 1
        self.assertNotEqual(json.dumps(doc), before)
        with self.db:
            store.set_meta(self.db, **{levels.KEY: json.dumps(doc)})
        self.fails("differ from the newest roster")

    def test_a_cell_that_is_not_a_number_fails(self):
        self.seed()
        row = self.row_html(12)
        bad = row.replace('<td class="n">112</td>', '<td class="n">n/a</td>')
        self.assertNotEqual(bad, row)
        self.edit_page(lambda p: p.replace(row, bad))
        self.fails("cannot be read")

    def test_a_missing_cell_fails(self):
        self.seed()
        row = self.row_html(12)
        bad = row.replace('<td class="n">112</td>', "")
        self.assertNotEqual(bad, row)
        self.edit_page(lambda p: p.replace(row, bad))
        self.fails("cannot be read")

    def test_an_attribute_the_pattern_does_not_match_fails(self):
        self.seed()
        for variant in ("<tr data-hero='12'>", "<tr data-hero=12>", '<tr data-hero="x12">', '<tr class="r" data-hero="12">'):
            self.unpatch()
            row = self.row_html(12)
            bad = row.replace('<tr data-hero="12">', variant)
            self.assertNotEqual(bad, row)
            self.edit_page(lambda p, row=row, bad=bad: p.replace(row, bad))
            self.fails()

    def test_a_duplicate_row_fails(self):
        self.seed()
        row = self.row_html(12)
        self.edit_page(lambda p: p.replace(row, row + row))
        self.fails("twice")

    def test_a_row_of_the_table_without_the_attribute_fails(self):
        self.seed()
        self.edit_page(lambda p: p.replace("</table>", "<tr><td>stray</td></tr></table>"))
        self.fails("no readable data-hero")

    def test_html_comments_are_dropped_before_reading(self):
        self.seed()
        row = self.row_html(12)
        extra = row.replace('data-hero="12"', 'data-hero="99"')
        self.edit_page(lambda p: p.replace(row, row + f"<!-- {extra} -->"))
        self.assertTrue(check.roster_lines(self.app)[1])  # a commented-out row is not a row
        self.edit_page(lambda p: p.replace(row, f"<!-- {row} -->"))  # a real row hidden in a comment is missing
        self.fails("the page does not list")

    def test_a_commented_copy_of_a_row_is_not_a_duplicate(self):
        self.seed()
        row = self.row_html(12)
        self.edit_page(lambda p: p.replace(row, row + f"<!-- {row} -->"))
        self.assertTrue(check.roster_lines(self.app)[1])

    def test_an_empty_match_is_never_all_equal(self):
        self.seed()
        self.edit_page(lambda p: re.sub(r'<tr data-hero="[0-9]+">.*?</tr>', "", p, flags=re.S))
        lines = self.fails("the page does not list")
        self.assertIn("/account lists 0 of 3 with", lines[-1])

    def test_a_page_with_no_table_fails(self):
        self.seed()
        self.edit_page(lambda p: "<p>nothing</p>")
        self.fails()

    def test_a_page_that_raises_fails_the_line_and_not_the_run(self):
        self.seed()
        with mock.patch.object(check.account_pages, "account_page", side_effect=RuntimeError("x")):
            lines, ok = check.roster_lines(self.app)
        self.assertEqual(ok, False)
        self.assertTrue(lines[-1].startswith("roster: not shown"), lines)

    def put_heroes(self):
        with self.db:
            self.db.execute("DELETE FROM heroes")
            for t in ROSTER_TIDS:
                self.db.execute("INSERT INTO heroes VALUES (?, ?)",
                                (t, json.dumps({"id": t, "name": {"status": "en", "en": f"Name{t}"}, "codename": f"code{t}"})))
        self.start()

    def test_the_names_shifted_by_one_row_fail_and_the_unshifted_page_passes(self):
        self.seed()
        self.put_heroes()
        self.assertEqual(check.roster_lines(self.app), ([self.OK_LINE], True))
        names = [f'<td><a href="/hero/{t}">Name{t}</a></td>' for t in ROSTER_TIDS]

        def shift(page):
            for old, new in zip(names, names[1:] + names[:1]):
                self.assertIn(old, page)
            marked = {old: f"@{i}@" for i, old in enumerate(names)}
            for old, mark in marked.items():
                page = page.replace(old, mark)
            for i, new in enumerate(names[1:] + names[:1]):
                page = page.replace(f"@{i}@", new)
            return page
        self.edit_page(shift)
        self.fails("hero name or link")

    def test_a_link_text_that_is_not_the_hero_s_label_or_a_link_to_another_hero_fails(self):
        self.seed()
        self.put_heroes()
        self.edit_page(lambda p: p.replace(">Name12</a>", ">Name99</a>"))
        self.fails("hero name or link")
        self.edit_page(lambda p: p.replace('<a href="/hero/12">', '<a href="/hero/13">'))
        self.fails("hero name or link")

    def test_swapped_level_headings_fail(self):
        self.seed()
        self.assertTrue(check.roster_lines(self.app)[1])
        self.edit_page(lambda p: p.replace(">Level</a>", ">@</a>").replace(">Season level</a>", ">Level</a>").replace(">@</a>", ">Season level</a>"))
        self.fails("table headers")

    def test_a_newest_login_time_that_is_not_the_caches_login_time_fails(self):
        self.seed()
        raw = self.db.execute("SELECT value FROM meta WHERE key=?", (levels.KEY,)).fetchone()[0]
        doc = json.loads(raw)
        doc["logins"][-1]["ms"] += 1  # the named-login counts of the levels line would be 0 of 0
        self.assertNotEqual(json.dumps(doc), raw)
        with self.db:
            store.set_meta(self.db, **{levels.KEY: json.dumps(doc)})
        self.fails("account_login_ms")
        for bad in ("x", None):
            self.seed()
            with self.db:
                if bad is None:
                    self.db.execute("DELETE FROM meta WHERE key='account_login_ms'")
                else:
                    store.set_meta(self.db, account_login_ms=bad)
            self.fails("account_login_ms")

    def test_a_roster_line_that_raises_is_a_failed_line_and_not_a_crash(self):
        self.seed()
        with mock.patch.object(check, "roster_lines", side_effect=RuntimeError("x")):
            code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("roster: not shown: the check raised RuntimeError", out)

    def test_a_failing_roster_line_fails_the_check_and_the_board_line_stays_last(self):
        self.seed()
        self.edit_row(12, level=113)
        code, lines = self.run_check()
        self.assertEqual(code, 1)
        self.assertTrue(lines[-3].startswith("roster:") and lines[-2].startswith("levels:") and lines[-1].startswith("board:"), lines)


class LevelsLine(Checked):
    """The `levels:` line (WEB-10 step 6): the levels and frames on every saved team's page against records derived from the
    stored battle and the login list. Invented ids and hand-built bytes. Stage 1 (rule 4) holds a.json (the best: stored
    battle, names login 1000), b.json (names login 1000, no run), c.json (lists the folder of login 1000), d.json (a what-if);
    each break below changes the page or the data (asserted) and must fail the line, the passing cases come first."""
    RULE = 4
    BASE = 240
    STORED = {1: (21, 0, 3), 2: (22, 0, 3), 3: (23, 0, 4), 4: (24, 5, 3), 5: (25, 0, 3)}  # level, season level, quality
    NEWEST = {t: (100 + t, 0, 3) for t in STORED}
    FULL = ("levels: 4 saved teams on 1 stages: levels from the stored battle 1, the login the file names 1, the logins of the "
            "file's captures 1, the newest login 1; shown on 20 of 20 team-row heroes and 5 of 5 board heroes (no record 0); "
            "quality frames 25 of 25 (no frame file 0); stored hero records equal the pack schema's decode 5 of 5 and the "
            "named login's 5 of 5")

    def set_art(self, icon=lambda t: f"u/{t}.png", faction=lambda t: f"f/{t}.png"):
        (self.art_dir / "q").mkdir(exist_ok=True)
        frames = {}
        for q in (3, 4):
            (self.art_dir / "q" / f"{q}.png").write_bytes(png_bytes())
            frames[q] = (f"q/{q}.png", f"q/s{q}.png")
        store.set_meta(self.db, art=art.art_meta({t: {"icon": icon(t), "faction": faction(t)} for t in self.UNITS}, {}, frames,
                                                 self.BASE))

    def setUp(self):
        super().setUp()
        self.set_stored(self.STORED)
        self.put_key()
        self.edit_inputs("a.json", account={"login_ms": 1000})
        self.add_team("b.json", (5, 4, 3, 2, 1), account={"login_ms": 1000})
        self.add_team("c.json", (2, 1, 3, 4, 5), captures=["/x/fold1/"])
        self.add_team("d.json", (3, 2, 1, 4, 5), what_if={"x": 1})
        self.db.commit()

    @staticmethod
    def blob(tid, level, ep, quality):
        return b"".join(wire.f_varint(NUMBERS[n], v) for n, v in (("tid", tid), ("level", level), ("epLevel", ep), ("quality", quality)))

    def set_stored(self, recs, order=(1, 2, 3, 4, 5)):
        db = sqlite3.connect(self.hist / "battles.db")
        try:
            shas = json.loads(db.execute("SELECT hero_blobs FROM battles LIMIT 1").fetchone()[0])
            for sha, t in zip(shas, order):
                db.execute("UPDATE blobs SET data = ? WHERE sha256 = ?", (self.blob(t, *recs[t]), sha))
            db.commit()
        finally:
            db.close()

    def put_key(self, logins=None, use_ep=None):
        logins = logins or [(1000, "fold1", {t: hero_record(t, *v) for t, v in self.STORED.items()}),
                            (2000, "fold2", {t: hero_record(t, *v) for t, v in self.NEWEST.items()})]
        store.set_meta(self.db, **{levels.KEY: json.dumps(levels.doc(logins, NUMBERS, {self.RULE: True} if use_ep is None else use_ep))})
        self.db.commit()

    def edit_inputs(self, name, **kw):
        path = self.lineup / name
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["inputs"].update(kw)
        path.write_text(json.dumps(doc), encoding="utf-8")

    def add_team(self, name, order, **inputs):
        rank, placed = self.win(order=order)
        self.result(name, [rank], [placed])
        self.edit_inputs(name, **inputs)

    def line(self, decode=lambda blob: _HERO_RECORD(blob, NUMBERS), use_ep=None):
        self.start()
        return check.levels_lines(self.app, {"board": check.board_state(self.app, [])}, decode, use_ep)

    def mutated(self, fn, **kw):
        """The line with every stage page passed through `fn`; the test fails when `fn` changed no page."""
        real, changed = pages.stage_page, []

        def page(app, s, q=None):
            old = real(app, s, q)
            new = fn(old) if old is not None else old
            changed.append(new != old)
            return new
        self.start()
        with mock.patch.object(pages, "stage_page", page):
            out = self.line(**kw)
        self.assertTrue(any(changed), "the break changed no page")
        return out

    def fails(self, out, *wants):
        lines, ok = out
        self.assertFalse(ok, lines)
        self.assertTrue(lines[-1].startswith("levels:"), lines)
        for w in wants:
            self.assertTrue(any(w in t for t in lines), (w, lines))
        return lines

    @staticmethod
    def hcard(page, tid):
        return re.search(rf'<div class="hcard( pet)?" data-tid="{tid}"[^>]*>.*?</div>', page, re.S).group(0)

    @staticmethod
    def token(page, tid):
        return re.search(rf'<g class="tok own( pet)?" data-tid="{tid}"[^>]*>.*?</g>', page, re.S).group(0)

    # ---- passing
    def test_every_source_is_counted_and_the_line_passes_and_comes_before_the_board_line(self):
        self.assertEqual(self.line(), ([self.FULL], True))
        code, lines = self.run_check()
        self.assertEqual((code, lines[-2], lines[-1].startswith("board:")), (0, self.FULL, True), lines)

    def test_the_page_shows_what_the_line_expects(self):
        self.start()
        page = pages.stage_page(self.app, 1)
        self.assertIn('<span class="lv">Lvl. 21</span>', self.hcard(page, 1))
        self.assertIn("Lvl. 245<", self.hcard(page, 4))  # base 240 plus season level 5
        self.assertIn('src="/art/frame/4"', self.hcard(page, 3))

    def test_a_what_if_team_with_a_stored_battle_passes_and_is_left_out_of_the_named_login_count(self):
        self.edit_inputs("a.json", what_if={"x": 1})
        lines, ok = self.line()
        self.assertTrue(ok, lines)
        self.assertIn("stored battle 1,", lines[-1])
        self.assertIn("and the named login's 0 of 0", lines[-1])

    def test_a_team_with_squares_not_saved_counts_its_cards_and_no_tokens(self):
        lines, ok = self.line()
        self.assertTrue(ok)
        self.assertIn("20 of 20 team-row heroes and 5 of 5 board heroes", lines[-1])  # b, c and d have no square

    def test_a_missing_frame_file_is_counted_and_does_not_fail(self):
        (self.art_dir / "q" / "4.png").unlink()
        lines, ok = self.line()
        self.assertTrue(ok, lines)
        self.assertIn("quality frames 21 of 25 (no frame file 4)", lines[-1])

    def test_a_pack_with_no_level_base_shows_no_levels_and_passes(self):
        store.set_meta(self.db, art=art.art_meta({t: {"icon": f"u/{t}.png", "faction": f"f/{t}.png"} for t in self.UNITS}, {},
                                                 {3: ("q/3.png", "q/s3.png"), 4: ("q/4.png", "q/s4.png")}, 0))
        self.db.commit()
        lines, ok = self.line()
        self.assertTrue(ok, lines)
        self.assertNotIn("Lvl.", pages.stage_page(self.app, 1))

    def test_a_cache_with_no_art_map_passes_when_no_tile_shows_a_level_or_a_frame(self):
        self.db.execute("DELETE FROM meta WHERE key='art'")
        self.db.commit()
        lines, ok = self.line()
        self.assertEqual((lines, ok), ([f"levels: no portrait map in the cache: {check.BUILD_STAGES}"], True))
        self.assertNotIn("Lvl.", pages.stage_page(self.app, 1))
        self.assertEqual(self.mutated(lambda p: p.replace('<span class="nm">Heroa', '<span class="lv">Lvl. 3</span><span class="nm">Heroa'))[1], False)

    def test_no_login_list_passes_when_no_tile_shows_a_level_and_fails_when_one_does(self):
        self.db.execute("DELETE FROM meta WHERE key=?", (levels.KEY,))
        self.db.commit()
        self.assertEqual(self.line(), ([NO_LEVELS_LINE], True))
        self.fails(self.mutated(lambda p: p.replace('<span class="nm">Heroa', '<span class="lv">Lvl. 3</span><span class="nm">Heroa')))
        self.fails(self.mutated(lambda p: p.replace('<img class="face" src="/art/unit/1"', '<img class="frame" src="/art/frame/3"><img class="face" src="/art/unit/1"')))

    def test_a_login_list_that_cannot_be_read_fails(self):
        store.set_meta(self.db, **{levels.KEY: "{nope"})
        self.db.commit()
        self.fails(self.line(), "cannot be read")

    def test_a_decoder_that_is_missing_fails(self):
        self.fails(self.line(decode=None), "no decoder")

    def test_comments_are_dropped_before_reading(self):
        def add(page):
            return page.replace('<div class="team"', '<!-- <div class="hcard" data-tid="1"><span class="lv">Lvl. 999</span></div> --><div class="team"')
        self.assertEqual(self.mutated(add)[1], True)
        card = self.hcard(pages.stage_page(self.app, 1), 1)
        self.fails(self.mutated(lambda p: p.replace(card, f"<!-- {card} -->")), "team row differs")

    # ---- the page is wrong
    def test_a_card_s_level_one_higher_fails(self):
        self.fails(self.mutated(lambda p: p.replace('<span class="lv">Lvl. 21</span>', '<span class="lv">Lvl. 22</span>')), "team row differs")

    def test_two_heroes_levels_swapped_fail(self):
        def swap(p):
            return p.replace("Lvl. 21<", "Lvl. @<").replace("Lvl. 22<", "Lvl. 21<").replace("Lvl. @<", "Lvl. 22<")
        self.fails(self.mutated(swap), "team row differs")

    def test_a_card_whose_level_is_removed_fails(self):
        self.fails(self.mutated(lambda p: p.replace('<span class="lv">Lvl. 21</span>', "")), "team row differs")

    def test_a_token_whose_level_differs_from_its_card_fails(self):
        lines = self.fails(self.mutated(lambda p: p.replace(">Lvl. 25<", ">Lvl. 26<", 1) if "tok own" in p and 'text class="lv"' in p else p),
                           "own tokens differ")
        self.assertFalse(any("team row differs" in t for t in lines), lines)

    def test_a_level_on_a_pet_fails(self):
        self.fails(self.mutated(lambda p: p.replace('<span class="nm">an unnamed unit', '<span class="lv">Lvl. 5</span><span class="nm">an unnamed unit')),
                   "team row differs")
        pet = self.token(pages.stage_page(self.app, 1), 9001) if 'class="tok own pet"' in pages.stage_page(self.app, 1) else None
        self.assertIsNotNone(pet)
        self.fails(self.mutated(lambda p: p.replace(pet, pet.replace("</g>", '<text class="lv" x="1" y="1">Lvl. 5</text></g>'))),
                   "own tokens differ")

    def test_a_frame_of_another_quality_fails(self):
        self.fails(self.mutated(lambda p: p.replace('<img class="frame" src="/art/frame/3"', '<img class="frame" src="/art/frame/4"', 1)),
                   "team row differs")

    def test_a_frame_drawn_where_the_file_is_missing_fails(self):
        (self.art_dir / "q" / "4.png").unlink()
        self.start()
        real = pages.art.url
        proxy = types.SimpleNamespace(url=lambda a, r, kind, i: f"/art/frame/{i}" if kind == "frame" else real(a, r, kind, i))
        with mock.patch.object(pages, "art", proxy):  # the page's reference only: the check keeps the real one
            lines, ok = self.line()
        self.fails((lines, ok), "team row differs")

    def test_a_frame_missing_where_the_file_is_there_fails(self):
        self.start()
        real = pages.art.url
        proxy = types.SimpleNamespace(url=lambda a, r, kind, i: None if kind == "frame" else real(a, r, kind, i))
        with mock.patch.object(pages, "art", proxy):
            lines, ok = self.line()
        self.fails((lines, ok), "team row differs", "own tokens differ")

    def test_a_second_saved_team_showing_the_best_team_s_levels_fails(self):
        real, first = pages.team_levels, []

        def same(app, best, rule):
            got = real(app, best, rule)
            first.append(got)
            return first[0]
        self.start()
        with mock.patch.object(pages, "team_levels", same):
            out = self.line()
        self.assertGreater(len(first), 1)
        self.fails(out)

    def test_the_page_drawn_with_the_newest_roster_where_the_battle_differs_fails(self):
        real = levels.team
        self.start()
        with mock.patch.object(pages.levels, "team", lambda lv, inputs, order, blobs=None: real(lv, {"what_if": {"x": 1}}, order, None)):
            out = self.line()
        self.fails(out, "team row differs", "data-levels")

    def test_data_levels_saying_battle_on_a_team_resolved_by_login_fails(self):
        self.fails(self.mutated(lambda p: p.replace('data-levels="login"', 'data-levels="battle"')), "data-levels")

    def test_a_missing_or_doubled_data_levels_fails(self):
        self.fails(self.mutated(lambda p: p.replace(' data-levels="battle"', "")), "data-levels")
        self.fails(self.mutated(lambda p: p.replace("</section>", '<p data-levels="battle">x</p></section>')), "data-levels")

    def test_a_level_that_cannot_be_read_fails(self):
        self.fails(self.mutated(lambda p: p.replace('<span class="lv">Lvl. 21</span>', '<span class="lv">Lvl. nan</span>')), "team row differs")
        self.fails(self.mutated(lambda p: p.replace('<span class="lv">Lvl. 21</span>', '<span class="lv">Lvl. 21</span><span class="lv">Lvl. 21</span>')),
                   "team row differs")
        self.fails(self.mutated(lambda p: p.replace('<span class="lv">Lvl. 21</span>', '<span class="lv">Lvl. 21</span><img class="frame" src="/art/frame/3">', 1)),
                   "team row differs")

    def test_an_empty_match_is_never_all_equal(self):
        lines = self.fails(self.mutated(lambda p: re.sub(r'<div class="hcard.*?</div>', "", p, flags=re.S)), "team row differs")
        self.assertNotIn("20 of 20", lines[-1])
        self.fails(self.mutated(lambda p: re.sub(r'<g class="tok own.*?</g>', "", p, flags=re.S)), "own tokens differ")

    def test_a_card_in_a_comment_does_not_count_as_a_card(self):
        self.start()
        card = self.hcard(pages.stage_page(self.app, 1), 2)
        self.fails(self.mutated(lambda p: p.replace(card, f"<!-- {card} -->")), "team row differs")

    def test_a_page_that_raises_is_a_failed_line_and_not_a_crash(self):
        self.start()
        real = pages.stage_page

        def boom(app, s, q=None):
            if q:
                raise RuntimeError("x")
            return real(app, s, q)
        with mock.patch.object(pages, "stage_page", boom):
            lines, ok = self.line()
        self.fails((lines, ok), "does not render")
        with mock.patch.object(pages, "stage_page", side_effect=RuntimeError("x")):
            code, out = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertTrue(out[-1].startswith("board:") and any(t.startswith("levels:") or "levels" in t for t in out), out)

    def test_a_check_that_raises_in_the_line_does_not_crash_the_run(self):
        self.start()
        with mock.patch.object(check, "levels_lines", side_effect=RuntimeError("x")):
            code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(out[-2], "levels: not shown: the check raised RuntimeError")

    # ---- the data is wrong
    def test_a_record_the_reader_and_the_decoder_read_differently_fails(self):
        def level_up(blob, numbers):
            rec = _HERO_RECORD(blob, numbers)
            rec["level"] += 1
            return rec
        self.start()
        with mock.patch.object(levels, "hero_record", level_up):
            out = self.line()
        self.fails(out, "team row differs", "differ from the pack schema's decode")

    def test_a_field_no_page_shows_read_differently_fails_on_the_count_alone(self):
        for name, value in (("skinID", 7), ("hasGloryWing", True), ("gemIDs", [1])):
            def other(blob, numbers, name=name, value=value):
                rec = _HERO_RECORD(blob, numbers)
                rec[name] = value
                return rec
            self.start()
            with mock.patch.object(levels, "hero_record", other):
                lines, ok = self.line()
            self.assertFalse(ok, name)
            self.assertTrue(any("differ from the pack schema's decode" in t for t in lines), (name, lines))
            self.assertFalse(any("team row differs" in t for t in lines), (name, lines))

    def test_a_decoder_that_raises_on_a_stored_record_fails(self):
        def boom(blob):
            raise ValueError("x")
        self.fails(self.line(decode=boom), "decoder cannot read")

    def test_a_stored_record_that_differs_from_its_named_login_fails_in_a_level_and_in_a_hidden_field(self):
        mutations = {"level": lambda rec: rec.update(level=rec["level"] + 1), "skinID": lambda rec: rec.update(skinID=9)}
        for name, edit in mutations.items():
            roster = {t: hero_record(t, *v) for t, v in self.STORED.items()}
            before = json.dumps(roster, sort_keys=True)
            edit(roster[2])
            self.assertNotEqual(json.dumps(roster, sort_keys=True), before)
            self.put_key([(1000, "fold1", roster), (2000, "fold2", {t: hero_record(t, *v) for t, v in self.NEWEST.items()})])
            lines, ok = self.line()
            self.assertFalse(ok, name)
            self.assertTrue(any("differ from the login the result file names" in t for t in lines), (name, lines))
            self.assertIn("named login's 4 of 5", lines[-1])

    def test_the_pack_s_season_growth_flags_are_compared_with_the_login_list_s(self):
        self.assertEqual(self.line(use_ep={self.RULE: True}), ([self.FULL], True))
        self.put_key(use_ep={self.RULE: False})  # the page and the cache agree with each other, not with the pack
        self.assertTrue(self.line()[1])  # None compares nothing
        lines = self.fails(self.line(use_ep={self.RULE: True}), "season-growth flag in the login list differs")
        self.assertIn("failed: 1 attribute rules", "\n".join(lines))
        self.put_key(use_ep={9: True})  # the pack's rule has no flag in the list
        self.fails(self.line(use_ep={self.RULE: True, 9: True}), "differs from the pack's or is missing")
        self.put_key()
        self.fails(self.line(use_ep={self.RULE: True, 9: False}), "differs from the pack's or is missing")

    def test_every_flag_of_the_login_list_false_fails_the_check(self):
        self.put_key(use_ep={self.RULE: False})
        self.assertEqual(self.run_check()[0], 0)
        code, out = self.run_check(use_ep={self.RULE: True})
        self.assertEqual(code, 1, out)
        self.assertTrue(any("differs from the pack's" in t for t in out), out)

    def test_a_listed_capture_folder_with_no_login_in_the_list_is_the_newest_login(self):
        self.add_team("e.json", (4, 3, 2, 1, 5), captures=["/x/fold1/", "/x/fold9/"])
        self.db.commit()
        lines, ok = self.line()
        self.assertTrue(ok, lines)
        self.assertIn("the logins of the file's captures 1, the newest login 2", lines[-1])
        real = levels.team  # a page that resolved it by the one folder that has a login is told apart

        def partial(lv, inputs, order, blobs=None):
            caps = inputs.get("captures") if isinstance(inputs, dict) else None
            if caps and any("fold9" in c for c in caps):
                inputs = {**inputs, "captures": ["/x/fold1/"]}
            return real(lv, inputs, order, blobs)
        self.start()
        with mock.patch.object(pages.levels, "team", partial):
            out = self.line()
        self.fails(out, "data-levels")

    def test_an_own_token_s_frame_or_level_drawn_elsewhere_fails(self):
        self.assertEqual(self.line(), ([self.FULL], True))
        frm = r'(<g class="tok own[^>]*>(?:(?!</g>).)*?<image class="frm" href="[^"]*" '
        lv = r'(<g class="tok own[^>]*>(?:(?!</g>).)*?<text class="lv" '
        cases = {"frame x": (frm + r'x=")[^"]*', "-9999"), "frame y": (frm + r'x="[^"]*" y=")[^"]*', "-9999"),
                 "frame width": (frm + r'x="[^"]*" y="[^"]*" width=")[^"]*', "1.0"),
                 "frame height": (frm + r'x="[^"]*" y="[^"]*" width="[^"]*" height=")[^"]*', "1.0"),
                 "level x": (lv + r'x=")[^"]*', "-9999"), "level y": (lv + r'x="[^"]*" y=")[^"]*', "-9999"),
                 "level x unreadable": (lv + r'x=")[^"]*', "nan"), "level y unreadable": (lv + r'x="[^"]*" y=")[^"]*', "")}
        for name, (pattern, value) in cases.items():
            with self.subTest(name):
                lines = self.fails(self.mutated(lambda p, pattern=pattern, value=value: re.sub(pattern, lambda m: m.group(1) + value, p, flags=re.S)),
                                   "own tokens differ")
                self.assertFalse(any("team row differs" in t for t in lines), (name, lines))

    def test_a_rule_missing_from_the_flags_fails(self):
        self.put_key(use_ep={9: True})
        self.fails(self.line(), "no season-growth flag")

    def test_a_team_whose_file_names_a_login_not_in_the_list_is_the_newest_and_passes(self):
        self.edit_inputs("b.json", account={"login_ms": 1})
        lines, ok = self.line()
        self.assertTrue(ok, lines)
        self.assertIn("the login the file names 0,", lines[-1])
        self.assertIn("the newest login 2", lines[-1])

    def test_a_hero_with_no_record_is_counted_and_does_not_fail(self):
        self.put_key([(1000, "fold1", {t: hero_record(t, *v) for t, v in self.STORED.items()}),
                      (2000, "fold2", {t: hero_record(t, *v) for t, v in self.NEWEST.items() if t != 5})])
        lines, ok = self.line()
        self.assertTrue(ok, lines)  # only the what-if team d takes the newest login, which lacks hero 5
        self.assertIn("shown on 19 of 20 team-row heroes", lines[-1])
        self.assertIn("(no record 1)", lines[-1])
