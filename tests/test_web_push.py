"""OPT-68: `gamelab.web.push`, the "Push plan" panel of the line page and of the stage page.

The cache is the synthetic one of tests/test_web_ladder.py (invented stages, units and names); the plan files are built
by `gamelab.push.plan_doc` from hand-written segments in a temp folder. No server is started. One test reads real data:
it renders every line and every stage of the plan file of the site's account and is skipped without one."""
import ast
import contextlib
import io
import json
import os
import re
import unittest
from html import unescape
from pathlib import Path
from unittest import mock

from gamelab import push as gp
from gamelab.web import pages, store, ui
from gamelab.web import push as plan
from tests import test_web_ladder as _wl
from tests.test_web_ladder import ACCT, ART_UNNAMED, ART, CJK, LOGIN, SUB, TEAM, without
from tools import push as tool
from tools import web, winprob

LINE = 77
STAGES = [201, 202, 203, 205, 206]  # Stage IDs of numbers 5 to 9: not consecutive
PET = 7391
INPUTS = {"acct": ACCT, "uid": 55555555, "state": "s1", "login_ms": LOGIN, "pack_hash": "p", "engine_digest": "e",
          "code_digest": "c", "ults": "backstage", "played_at": 1}


def lineup(team, artifact=ART):
    units = [["hero", t, i] for i, t in enumerate(team, 1)] + [["sub", SUB, 6, team[2]], ["pet", PET, 7],
                                                              ["sub", PET, 8, None]]
    return {"id": gp.ID_PREFIX + gp.lineup_id(units, artifact), "units": units, "artifact": artifact}


ONE, TWO = lineup(TEAM), lineup(TEAM[::-1], ART_UNNAMED)


def pair(who, stage, results=(1, 1, 1), held=(1,), secs=41):
    def rows(first, got):
        return [{"seed": first + i, "result": r, "damage": 5, "ms": None, "secs": None if r is None else secs}
                for i, r in enumerate(got)]
    return {"lineup": who["id"], "stage": stage, "battles": rows(11, results), "held_out": rows(21, held), "stored": None}


def accepted(who, stage, secs, by="seconds", **kw):
    """A pair that `push climb` accepted: on one battle, or `by` every seed."""
    p = pair(who, stage, **{"results": (1,), "held": (), **kw}, secs=secs)
    n = 1 if by == "seconds" else len(p["battles"]) + len(p["held_out"])
    return {**p, "accept": {"level": gp.LEVEL, "chance": gp.chance(secs), "battles": n, "by": by}}


def line(segments, stages=STAGES, number=LINE, first=5, kind="regular AFK"):
    return {"line": number, "kind": kind, "position": first, "buff": [], "seeds": [11, 12, 13], "held_out": [21, 22],
            "stages": [(s, first + i, "1a" * 8) for i, s in enumerate(stages)], "segments": segments}


def link(stage, number):
    return {"number": number, "href": f"/stage/{stage}"}


def seg(who, first, last, *more):
    return gp.Segment(who if isinstance(who, str) else who["id"], first, last, *more)


def doc(lines=None, played=None, **inputs):
    if lines is None:
        lines = [line([seg(ONE, 201, 203), seg(gp.OPEN, 205, 205), seg(TWO, 206, 206)])]
    if played is None:
        played = [pair(ONE, 201), pair(ONE, 202, held=(0,)), pair(ONE, 203, secs=44), pair(TWO, 206)]
    return gp.plan_doc({**INPUTS, **inputs}, lines, [ONE, TWO], played)


class Fx(_wl.Fx):
    def setUp(self):
        super().setUp()
        self.db.executemany("INSERT INTO stages VALUES (?, 7, ?, ?, 'regular AFK', 'left', 'ASSUMED', 1001, 4, 55)",
                            [(s, LINE, n) for n, s in enumerate([200, *STAGES, 207], 4)])
        self.db.execute("INSERT INTO names VALUES ('unit', ?, 'Petty', 'en', 'c7391')", (PET,))
        self.db.commit()
        self.push = Path(self._tmp.name) / "push"

    def app(self, root=True, **kw):
        app = self.make(root=False, **kw)
        if root:
            app.push_root = self.push
        return app

    def write(self, d=None, raw=None, name=ACCT):
        (self.push / name).mkdir(parents=True, exist_ok=True)
        (self.push / name / "plan.json").write_bytes(json.dumps(d).encode() if raw is None else raw)

    def line_page(self, app, number=LINE, query=None):
        with app.lock:
            return pages.line_doc(app, number, query or {})["props"]

    def on_line(self, app=None, number=LINE):
        return self.line_page(app or self.app(), number)["plan"]

    def on_stage(self, stage, app=None):
        return self.page(app or self.app(), stage)["props"]["plan"]

    def drawn(self, stage, app=None):
        """The words of the plan on a stage's page."""
        got = ui.render(self.page(app or self.app(), stage))
        got = got[got.index('id="push"'):got.index('id="enemies"')]
        return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", "", got)))
class NoPanel(Fx):
    def both(self, app):
        return self.line_page(app), self.page(app, 201)

    def test_no_plan_file(self):
        plain = self.both(self.app(root=False))
        self.assertEqual(self.both(self.app()), plain)
        self.write(doc())
        self.assertEqual(self.both(self.app(root=False)), plain)  # no root: a valid file changes nothing
        got = self.both(self.app())
        self.assertIsNotNone(got[1]["props"]["plan"])
        self.assertEqual(without(got[1], "plan", "fresh"), without(plain[1], "plan", "fresh"))  # and its age: the only differences
        self.assertIsNotNone(got[0]["plan"])
        self.assertEqual({k for k in plain[0] if got[0][k] != plain[0][k]}, {"plan", "fresh", "details"})  # its age and its notes

    def test_a_file_that_fails_check_doc_is_not_shown(self):
        good = doc()
        plain = self.both(self.app())
        for what, raw in {"version": json.dumps({**good, "version": 2}).encode(), "cut": json.dumps(good).encode()[:-40],
                          "empty": b"", "not UTF-8": b"\xff{}", "list": b"[]", "deep": b"[" * 200000,
                          "a stage without a segment": json.dumps({**good, "lines": [
                              {**good["lines"][0], "segments": good["lines"][0]["segments"][:1]}]}).encode(),
                          "another account's": json.dumps(doc(acct="other")).encode()}.items():
            with self.subTest(what):
                self.write(raw=raw)
                self.assertIsNone(plan.load(self.push, ACCT))
                self.assertEqual(self.both(self.app()), plain)
                self.assertEqual(render_all(self.app(), self.push), (0, 0, 1))
        self.write(good)
        self.assertEqual(plan.load(self.push, ACCT), good)

    def test_a_number_of_400_digits_gives_no_panel(self):
        plain = self.both(self.app())
        for key in ("secs", "ms", "damage"):
            with self.subTest(key):
                d = doc()
                d["played"][0]["battles"][0][key] = 10 ** 400
                self.write(d)
                self.assertEqual(self.both(self.app()), plain)

    def test_a_panel_that_cannot_be_drawn_does_not_take_the_page_with_it(self):
        plain = self.both(self.app())
        self.write(doc())
        said = io.StringIO()
        with mock.patch.object(plan, "_count", side_effect=OverflowError("5")), contextlib.redirect_stderr(said):
            self.assertEqual(self.both(self.app()), plain)
        self.assertEqual([x for x in said.getvalue().splitlines() if "panel" in x], ["web: no push plan panel (OverflowError)"] * 2)

    def test_load_takes_one_folder_name(self):
        self.write(doc())
        for root, name in ((None, ACCT), (self.push, None), (self.push, ""), (self.push, ".."),
                           (self.push, f"x/../{ACCT}"), (self.push, "nobody")):
            self.assertIsNone(plan.load(root, name))

    def test_another_line_and_a_stage_outside_the_plan(self):
        self.write(doc())
        self.assertIsNone(self.on_line(number=3))
        for stage in (101, 200, 207):  # another line, before the plan, after it
            self.assertIsNone(self.on_stage(stage))
        self.write(doc([line([], [])], []))
        self.assertIsNone(self.on_line())


class LinePage(Fx):
    def test_the_segments(self):
        self.write(doc())
        got = self.on_line()
        first, bare, last = got["rows"]
        self.assertEqual((first["runs"], first["stages"]), ([{"first": link(201, 5), "last": link(203, 7)}], 3))
        self.assertEqual((last["runs"], last["stages"]), ([{"first": link(206, 9), "last": None}], 1))
        self.assertEqual((got["covered"], got["stages"], got["teams"], got["battles"]), (4, 5, 2, 3))
        self.assertEqual([r["state"] for r in got["rows"]], ["covered", "open", "covered"])
        self.assertNotIn("team", bare)
        self.assertEqual((first["team"]["won"], first["team"]["of"], first["team"]["secs"]), (9, 9, "42.0"))
        self.assertEqual([h["id"] for r in (first, last) for h in r["team"]["heroes"]], TEAM + TEAM[::-1])

    def test_an_open_and_an_unknown_stage(self):
        self.write(doc([line([seg(gp.OPEN, 201, 201), seg(gp.OPEN, 202, 202), seg(gp.UNKNOWN, 203, 203),
                              seg(ONE, 205, 206)])], [pair(ONE, 205), pair(ONE, 206)]))
        got = self.on_line()
        self.assertEqual([(r["state"], r["runs"]) for r in got["rows"][:2]], [
            ("open", [{"first": link(201, 5), "last": link(202, 6)}]), ("unknown", [{"first": link(203, 7), "last": None}])])
        self.assertEqual((got["covered"], got["teams"]), (2, 1))

    def test_stages_that_were_not_looked_at_are_not_claimed(self):
        ln = line([seg(ONE, 201, 205), seg(gp.OPEN, 206, 206), seg(gp.OPEN, 207, 207)], [201, 203, 205, 206, 207])
        ln["stages"] = [(s, n, "1a" * 8) for s, n in ((201, 5), (203, 7), (205, 8), (206, 9), (207, 12))]
        self.write(doc([ln], [pair(ONE, s) for s in (201, 203, 205)]))
        got = self.on_line()
        self.assertEqual([(r["runs"], r["stages"]) for r in got["rows"]], [
            ([{"first": link(201, 5), "last": None}, {"first": link(203, 7), "last": link(205, 8)}], 3),
            ([{"first": link(206, 9), "last": None}, {"first": link(207, 12), "last": None}], 2)])
        one, two = got["rows"][0]["runs"]
        self.assertEqual([(t["run"], t["others"]) for t in (self.on_stage(s)["team"] for s in (201, 205))], [(one, [two]), (two, [one])])

    def test_a_lineup_that_was_not_played_covers_nothing(self):
        self.write(doc(played=[pair(ONE, 201), pair(ONE, 202), pair(ONE, 203)]))
        self.assertEqual((self.on_line()["covered"], self.on_line()["teams"]), (3, 1))
        self.write(doc(played=[]))
        self.assertEqual((self.on_line()["covered"], self.on_line()["teams"]), (0, 0))

    def test_a_stage_not_played_and_a_carried_segment_say_so(self):
        self.write(doc([line([seg(ONE, 201, 203, (202,)), seg(TWO, 205, 206, (), "carried")])],
                       [pair(ONE, 201), pair(TWO, 205), pair(TWO, 206)]))
        got = self.on_line()
        self.assertEqual([(r["team"]["unplayed"], r["team"]["carried"]) for r in got["rows"]], [(2, False), (0, True)])
        self.assertEqual(got["covered"], 3)

    def test_the_page_draws_it(self):
        self.write(doc(played=[pair(ONE, 201), pair(ONE, 202, held=(0,)), pair(ONE, 203, held=(None,)), pair(TWO, 206)]))
        with (app := self.app()).lock:
            drawn = ui.render(pages.line_doc(app, LINE, {}))
        for want in ('id="push"', "How far your teams reach", "It lost an extra battle on", "1 of 12 battles did not finish.", "No team tried here wins every test battle."):
            self.assertIn(want, drawn)
        self.assertNotIn("tools.push", drawn.split("<summary>Details")[0])  # a command is for the maker

    def test_every_page_and_filter_shows_the_same_panel(self):
        self.write(doc())
        want = self.on_line()
        for query in ({"filter": ["none"]}, {"page": ["2"]}, {"filter": ["zzz"], "page": ["x"]}):
            self.assertEqual(self.line_page(self.app(), query=query)["plan"], want)


class StagePage(Fx):
    def test_the_segment_that_holds_the_stage(self):
        self.write(doc())
        got = self.on_stage(202)
        self.assertEqual((got["state"], got["href"], got["team"]["run"], got["team"]["others"]),
                         ("covered", f"/line/{LINE}#push", {"first": link(201, 5), "last": link(203, 7)}, []))
        self.assertEqual([got["team"][k] for k in ("won", "of", "secs")], [3, 3, "41.0"])
        self.assertEqual(self.on_stage(206)["team"]["run"], {"first": link(206, 9), "last": None})
        self.assertIn("On this stage: won 3 of 3 test battles, 41.0 s a win.", self.drawn(202))

    def test_the_lineup_on_the_board(self):
        self.write(doc())
        got = self.on_stage(201)["team"]
        self.assertEqual([u["kind"] for u in got["units"]], ["hero"] * 5 + ["sub", "pet", "pet"])  # the pet's own unit stands as a pet
        self.assertEqual([u["name"] for u in got["units"]][2:], ["an unnamed unit", "Cole & Co", "Dane", "Subby", "Petty", "Petty"])
        self.assertTrue(all(u["cell"] for u in got["units"]))
        self.assertEqual((got["artifact"]["text"], self.on_stage(206)["team"]["artifact"]["text"]), ("Orb of Tests", f"Artifact {ART_UNNAMED}"))

    def test_no_board_without_squares_and_a_square_the_cache_lacks(self):
        self.write(doc())
        squares = dict(_wl.SQUARES)
        del squares["7"]
        store.set_meta(self.db, squares=json.dumps(squares))
        self.db.commit()
        self.assertEqual([u["square"] for u in self.on_stage(201)["team"]["units"] if u["cell"] is None], [7])
        app = self.app()
        app.squares = None
        self.assertEqual({u["cell"] and 1 for u in self.on_stage(201, app)["team"]["units"]}, {None})
        self.assertIn("Alda", self.drawn(201, app))

    def test_an_open_stage(self):
        self.write(doc())
        self.assertEqual((self.on_stage(205)["state"], self.on_stage(205)["team"]), ("open", None))
        self.assertIn("No team tried here wins every test battle.", self.drawn(205))

    def test_a_stage_the_lineup_was_not_played_on(self):
        self.write(doc([line([seg(ONE, 201, 206, (202,))])], [pair(ONE, 201)]))
        self.assertEqual(self.on_stage(202)["team"]["of"], 0)
        self.assertIn("Not played on this stage yet.", self.drawn(202))

    def test_a_carried_segment_says_so(self):
        for source, said in (("carried", True), ("stored", False)):
            self.write(doc([line([seg(ONE, 201, 206, (), source)])], [pair(ONE, 201)]))
            self.assertEqual("Taken over from other stages; no search was made here" in self.drawn(201), said)

    def test_it_stands_after_copied_teams(self):
        self.write(doc())
        self.put(_wl.won(stage=201))
        app = self.app()
        app.ladder_root = self.root
        body = ui.render(self.page(app, 201))
        at = [body.index(f' id="{k}"') for k in ("copied", "push", "enemies")]
        self.assertEqual(at, sorted(at))


class Climbed(Fx):
    """OPT-81: what `push climb` accepted on one battle is not said to have won every test battle."""
    STAGE = "Carried here from another stage and accepted on one battle: won in 12.0 s, with a chance of 99.2% to win again."
    LINE = "A carried team, accepted on one battle a stage, on 2 of 3 stages: won in 25.0 s at the most, with a chance of 96.5% or more to win again."

    def climb(self, *pairs, last=203):
        self.write(doc([line([seg(ONE, 201, last, (), "carried"), *(seg(gp.OPEN, s, s) for s in STAGES if s > last)])], list(pairs)))

    def test_a_stage_accepted_on_one_battle_gives_its_seconds_and_chance(self):
        self.climb(accepted(ONE, 201, 12), last=201)
        self.assertEqual(self.on_stage(201)["team"]["one"], self.STAGE)
        got = self.on_line()
        self.assertEqual((got["rows"][0]["team"]["one"], got["covered"]), (self.STAGE, 1))

    def test_a_stage_that_has_won_every_seed_since_gives_its_numbers(self):  # an audit or `run` played the others
        self.climb(accepted(ONE, 201, 12, results=(1, 1, 1), held=(1, 2)), last=201)
        for team in (self.on_stage(201)["team"], self.on_line()["rows"][0]["team"]):
            self.assertEqual([team[k] for k in ("one", "won", "of", "secs")], [None, 3, 3, "12.0"])
            self.assertEqual((team["held"]["won"], team["held"]["of"]), (1, 2))

    def test_one_that_has_not_played_every_seed_was_still_accepted_on_one_battle(self):
        self.climb(accepted(ONE, 201, 12, results=(1, 1)), last=201)
        self.assertEqual(self.on_stage(201)["team"]["one"], self.STAGE)

    def test_a_stage_accepted_on_every_seed_gives_its_numbers(self):
        self.climb(accepted(ONE, 201, 41, "seeds", results=(1, 1, 1), held=(1,)), last=201)
        for team in (self.on_stage(201)["team"], self.on_line()["rows"][0]["team"]):
            self.assertEqual([team[k] for k in ("one", "won", "of", "secs")], [None, 3, 3, "41.0"])

    def test_a_row_of_the_line_counts_only_the_stages_with_every_test_battle(self):
        self.climb(accepted(ONE, 201, 12), accepted(ONE, 202, 25), accepted(ONE, 203, 41, "seeds", results=(1, 1, 1), held=(1,)))
        team = self.on_line()["rows"][0]["team"]
        self.assertEqual([team[k] for k in ("one", "won", "of", "secs")], [self.LINE, 3, 3, "41.0"])
        self.climb(*(accepted(ONE, s, 12) for s in (201, 202, 203)))
        team = self.on_line()["rows"][0]["team"]  # three stages of one battle are no "3 of 3"
        self.assertEqual([team[k] for k in ("won", "of", "secs")], [0, 0, None])

    def test_a_battle_without_a_time_names_none(self):
        p = accepted(ONE, 201, 12)
        p["battles"][0]["secs"] = None
        self.climb(p, last=201)
        self.assertEqual(self.on_stage(201)["team"]["one"], self.STAGE.replace("won in 12.0 s", "won"))

    def test_the_pages_draw_it(self):
        self.climb(*(accepted(ONE, s, 12) for s in (201, 202, 203)))
        with (app := self.app()).lock:
            drawn = ui.render(pages.line_doc(app, LINE, {})).split('id="push"')[1].split('class="details"')[0]
        for text, want in ((self.drawn(201), self.STAGE), (drawn, "accepted on one battle a stage, on 3 of 3 stages")):
            self.assertIn(want, text)
            self.assertNotRegex(text, "3 of 3 test|>3 of 3<|0 of 0|fastest|Taken over")


class HeldOut(Fx):
    def report(self, d):
        return [x.strip().removeprefix("held-out: ") for x in tool.report_lines(d) if "held-out:" in x]

    def test_the_count_and_bound_are_the_reports(self):
        cases = [((1,), (0,), (1,)), ((1, 1), (1, 1), (1, 1)), ((0, 0), (0, 2), (0, 0)), ((1, None), (0, 1), (None, None))]
        for held in cases:
            with self.subTest(held):
                d = doc([line([seg(ONE, 201, 206)])], [pair(ONE, s, held=h) for s, h in zip(STAGES, held)])
                self.write(d)
                said, = self.report(d)
                said = said.split("; lost on")[0]
                got, = [r["team"]["held"] for r in self.on_line()["rows"]]
                self.assertEqual(said, f"{got['won']} of {got['of']} won; at least {got['least']} a battle (95%)")
                self.assertEqual(self.on_stage(202)["team"]["held"], got)

    def test_a_loss_names_its_stage_and_a_host_error_does_not(self):
        self.write(doc([line([seg(ONE, 201, 206)])], [pair(ONE, 201, held=(0,)), pair(ONE, 202, held=(None,))]))
        self.assertEqual(self.on_stage(203)["team"]["lost"], [link(201, 5)])
        got = self.on_line()["rows"][0]["team"]
        self.assertEqual((got["lost"], got["errors"]), ([link(201, 5)], {"n": 1, "of": 8}))

    def test_none_played_gives_no_bound(self):
        self.write(doc([line([seg(ONE, 201, 206)])], [pair(ONE, 201, held=())]))
        self.assertIsNone(self.on_stage(201)["team"]["held"])
        self.assertIsNone(self.on_line()["rows"][0]["team"]["held"])

    def test_the_bound_is_winprobs(self):
        for n in (1, 2, 3, 7, 60, 61, 400):
            for k in sorted({0, 1, n // 2, n - 1, n}):
                self.assertAlmostEqual(plan.lower_bound(k, n), winprob.clopper_pearson(k, n)[0], places=12)


class Fresh(Fx):
    def both(self):
        return self.on_line()["stale"], self.on_stage(201)["stale"]

    def meta(self, name, ms):
        store.set_meta(self.db, account_name=name, account_login_ms=str(ms))
        self.db.commit()

    def test_an_earlier_login(self):
        self.write(doc())
        self.meta(ACCT, LOGIN + 60_000)
        self.assertEqual(self.both(), ("login", "login"))
        self.assertEqual(self.on_line()["covered"], 4)  # the rows stay
        self.assertEqual(self.line_page(self.app())["fresh"]["amber"], pages.PLAN_OLD)

    def test_the_same_or_a_later_login_and_another_account_are_not_marked(self):
        self.write(doc())
        for name, ms in ((ACCT, LOGIN), (ACCT, LOGIN - 1), ("other", LOGIN + 1), (ACCT, "")):
            self.meta(name, ms)
            self.assertEqual(self.both(), (None, None))

    def test_another_pack(self):
        self.write(doc(pack_hash="old"))
        self.assertEqual(self.both(), ("pack", "pack"))

    def test_the_login_is_named(self):
        self.write(doc())
        self.assertRegex(self.on_line()["login"][0]["text"], r"^17 Dec \(\d+ days ago\)$")
        for unknown in (-1, 2 ** 62):  # no date: the page stands and says so
            self.write(doc(login_ms=unknown))
            self.assertIsNone(self.on_line()["login"])


class Escaped(Fx):
    def test_nothing_of_the_file_or_the_cache_is_markup(self):
        bad = "<img src=x onerror=1>\"'&"
        self.db.execute("UPDATE names SET name=? WHERE id=7301", (bad,))
        self.db.commit()
        name = "a<b>&\"c"
        d = doc([line([seg(ONE, 201, 206)], kind=bad)], [pair(ONE, 201)], acct=name, state=bad, ults=bad, uid=bad)
        self.write(d, name=name)
        app = self.app(name=name)
        self.assertEqual(self.on_line(app)["rows"][0]["team"]["heroes"][0]["name"], bad)  # plain data: React escapes it
        with app.lock:
            drawn = ui.render(pages.line_doc(app, LINE, {}))
        self.assertNotIn("<img src=x", drawn)
        self.assertIn("&lt;img src=x", drawn)
        got = ui.render(self.page(app, 201))
        for no in ("<img src=x", "a<b>", "style="):
            self.assertNotIn(no, got)
        self.assertIn("&lt;img src=x", got)
        self.assertIn("a&lt;b&gt;&amp;", got)

    def test_no_id_codename_or_han_text_is_shown(self):
        self.write(doc())
        with (app := self.app()).lock:
            drawn = ui.render(pages.line_doc(app, LINE, {})).split('id="push"')[1].split('class="details"')[0]
        for shown in (re.sub(r"<[^>]*>", " ", drawn), self.drawn(201)):
            self.assertNotRegex(shown, CJK)
            self.assertNotRegex(shown, r"code7303|c730\d|730\d|55555555|\b20[1-6]\b|push:")


class Module(unittest.TestCase):
    def test_it_imports_no_engine_and_no_tool(self):
        seen = set()
        for node in ast.walk(ast.parse(Path(plan.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                seen |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                seen |= {f"{node.module}.{a.name}" for a in node.names}
        self.assertEqual(seen, {"json", "math", "sys", "pathlib.Path", "gamelab.push",
                                "gamelab.web.ladder", "gamelab.web.levels", "gamelab.web.pages"})

    def test_serve_sets_the_push_root_and_check_does_not(self):
        source = Path(web.__file__).read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"app\.push_root = (.*?)  #", source), ['work / "push"'])
        serve = source[source.index("def cmd_serve("):]
        self.assertIn("app.push_root", serve[:serve.index("\ndef ", 1)])


def render_all(app, root):
    """(panels rendered, lines and stages of the site's account's plan file, 1 when there is a file and it is not
    valid)."""
    d = plan.load(root, app.site.name)
    if d is None:
        return 0, 0, int((Path(root) / str(app.site.name) / "plan.json").exists())
    done = total = 0
    for ln in d["lines"]:
        if ln["stages"]:
            total += 1
            done += bool(plan.line_facts(app, ln["line"]))
        for s in ln["stages"]:
            total += 1  # the panel alone: a whole stage page waits for its picture
            done += bool(plan.stage_facts(app, s["stage"]))
    return done, total, 0


class RealData(unittest.TestCase):
    def test_every_line_and_stage_of_the_plan_renders_its_panel(self):
        from gamelab.paths import WORK_DIR_NAME, main_checkout
        work = main_checkout().parent / WORK_DIR_NAME
        root = work / "push"
        if not root.is_dir():
            self.skipTest("no push folder in the work folder: run tools.push first")
        with mock.patch.dict(os.environ), mock.patch.object(web, "_SET_BY_SETUP", web._SET_BY_SETUP), \
                contextlib.redirect_stderr(io.StringIO()):
            app, db = web._open_app(type("Args", (), {"dir": work / "web"})())
            if db is None:
                self.skipTest("no site cache in the work folder")
            try:
                app.push_root = root
                done, total, bad = render_all(app, root)
            finally:
                app.site.close()
                db.close()
        if not total and not bad:
            self.skipTest("no plan file of the site's account: run tools.push")
        print(f"push panels rendered: {done} of {total} (not valid plan files: {bad})")
        self.assertEqual((done, bad), (total, 0))


if __name__ == "__main__":
    unittest.main()
