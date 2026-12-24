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
from pathlib import Path
from unittest import mock

from gamelab import push as gp
from gamelab.web import pages, store
from gamelab.web import push as plan
from tests import test_web_ladder as _wl
from tests.test_web_ladder import ACCT, ART, ART_UNNAMED, CJK, LOGIN, SUB, TEAM, text
from tools import push as tool
from tools import web, winprob

LINE = 77
PANEL = re.compile(r'<details class="panel" id="push".*?</details>', re.S)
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


def line(segments, stages=STAGES, number=LINE, first=5, kind="regular AFK"):
    return {"line": number, "kind": kind, "position": first, "buff": [], "seeds": [11, 12, 13], "held_out": [21, 22],
            "stages": [(s, first + i, "1a" * 8) for i, s in enumerate(stages)], "segments": segments}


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
            return pages.line_page(app, number, query or {})

    def on_line(self, app=None, number=LINE):
        m = PANEL.search(self.line_page(app or self.app(), number))
        return m.group(0) if m else None

    def on_stage(self, stage, app=None):
        m = PANEL.search(self.page(app or self.app(), stage))
        return m.group(0) if m else None


class NoPanel(Fx):
    def both(self, app):
        return self.line_page(app), self.page(app, 201)

    def test_no_plan_file(self):
        plain = self.both(self.app(root=False))
        self.assertEqual(self.both(self.app()), plain)
        self.write(doc())
        self.assertEqual(self.both(self.app(root=False)), plain)  # no root: a valid file changes nothing
        got = self.both(self.app())
        for page, was in zip(got, plain):
            self.assertEqual(len(PANEL.findall(page)), 1)
            self.assertEqual(PANEL.sub("", page).replace(plan.CSS, "", page is got[0]), was)  # the only difference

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
        self.assertEqual(said.getvalue().splitlines(), ["web: no push plan panel (OverflowError)"] * 2)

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
        self.assertIn('Stage <a href="/stage/201">5</a> to stage <a href="/stage/203">7</a> (3 stages)', got)
        self.assertIn('Stage <a href="/stage/206">9</a></td>', got)
        self.assertIn("4 of 5 stages covered by 2 lineups.", got)
        self.assertEqual(got.count('data-status="covered"'), 2)
        self.assertIn('data-label="Won">9 of 9<', got)
        self.assertIn('data-label="Seconds">42.0<', got)
        chips = re.findall(r'data-tid="(\d+)"', got)
        self.assertEqual([int(t) for t in chips], TEAM + TEAM[::-1])

    def test_an_open_and_an_unknown_stage(self):
        self.write(doc([line([seg(gp.OPEN, 201, 201), seg(gp.OPEN, 202, 202), seg(gp.UNKNOWN, 203, 203),
                              seg(ONE, 205, 206)])], [pair(ONE, 205), pair(ONE, 206)]))
        got = self.on_line()
        self.assertIn('data-status="open"><td>Stage <a href="/stage/201">5</a> to stage <a href="/stage/202">6</a>', got)
        self.assertEqual(got.count('data-status="open"'), 1)
        self.assertIn('data-status="unknown"><td>Stage <a href="/stage/203">7</a></td>', got)
        self.assertIn("2 of 5 stages covered by 1 lineup.", got)

    def test_stages_that_were_not_looked_at_are_not_claimed(self):
        ln = line([seg(ONE, 201, 205), seg(gp.OPEN, 206, 206), seg(gp.OPEN, 207, 207)], [201, 203, 205, 206, 207])
        ln["stages"] = [(s, n, "1a" * 8) for s, n in ((201, 5), (203, 7), (205, 8), (206, 9), (207, 12))]
        self.write(doc([ln], [pair(ONE, s) for s in (201, 203, 205)]))
        got = self.on_line()
        five, seven, eight = (f'stage <a href="/stage/{s}">{n}</a>' for s, n in ((201, 5), (203, 7), (205, 8)))
        self.assertIn(f"S{five[1:]}, {seven} to {eight} (3 stages)", got)
        self.assertIn('Stage <a href="/stage/206">9</a>, stage <a href="/stage/207">12</a> (2 stages)', got)
        self.assertNotIn(f"{five} to", got)
        self.assertIn(f"This lineup for {five}. The plan also has it for {seven} to {eight}. ", self.on_stage(201))
        self.assertIn(f"This lineup from {seven} to {eight}. The plan also has it for {five}. ", self.on_stage(205))

    def test_a_lineup_that_was_not_played_covers_nothing(self):
        self.write(doc(played=[pair(ONE, 201), pair(ONE, 202), pair(ONE, 203)]))
        self.assertIn("3 of 5 stages covered by 1 lineup.", self.on_line())
        self.write(doc(played=[]))
        self.assertIn("0 of 5 stages covered by 0 lineups.", self.on_line())

    def test_a_stage_not_played_and_a_carried_segment_say_so(self):
        self.write(doc([line([seg(ONE, 201, 203, (202,)), seg(TWO, 205, 206, (), "carried")])],
                       [pair(ONE, 201), pair(TWO, 205), pair(TWO, 206)]))
        got = self.on_line()
        self.assertIn("not played yet on 2 of 3 stages", got)
        self.assertIn("carried into stages without a search of today's account", got)
        self.assertIn("3 of 5 stages covered", got)

    def test_the_line_page_loads_the_styles_of_the_chips_and_the_panel(self):
        self.write(doc())
        body = self.line_page(self.app())
        for name, rule in (("board.css", "table.teams .chip {"), ("stage.css", "details.panel >")):
            self.assertEqual(body.count(f'href="/static/{name}"'), 1)
            self.assertIn(rule, (Path(pages.__file__).parent / "static" / name).read_text(encoding="utf-8"))

    def test_every_page_and_filter_shows_the_same_panel(self):
        self.write(doc())
        want = self.on_line()
        for query in ({"filter": ["none"]}, {"page": ["2"]}, {"filter": ["zzz"], "page": ["x"]}):
            self.assertEqual(PANEL.findall(self.line_page(self.app(), query=query)), [want])


class StagePage(Fx):
    def test_the_segment_that_holds_the_stage(self):
        self.write(doc())
        got = self.on_stage(202)
        self.assertIn('This lineup from stage <a href="/stage/201">5</a> to stage <a href="/stage/203">7</a>. '
                      "On this stage it won 3 of 3 test battles, 41.0 s on average.", got)
        self.assertIn(f'href="/line/{LINE}"', got)
        self.assertIn("This lineup for stage <a href=\"/stage/206\">9</a>. ", self.on_stage(206))
        self.assertNotIn("client", got)

    def test_the_lineup_on_the_board(self):
        self.write(doc())
        got = self.on_stage(201)
        self.assertEqual(got.count("<svg"), 1)
        self.assertEqual(got.count('class="tok own'), 8)  # five heroes, the extra unit, the pet and its unit
        self.assertIn('data-heroes="5"', got)
        for word in ("Subby", "Petty", "Orb of Tests", "an unnamed unit"):
            self.assertIn(word, text(got))
        self.assertIn(f"artifact {ART_UNNAMED}", self.on_stage(206))

    def test_no_board_without_squares_and_a_square_the_cache_lacks(self):
        self.write(doc())
        squares = dict(_wl.SQUARES)
        del squares["7"]
        store.set_meta(self.db, squares=json.dumps(squares))
        self.db.commit()
        self.assertIn("no square for 1 of 8 units", self.on_stage(201))
        app = self.app()
        app.squares = None
        got = self.on_stage(201, app)
        self.assertNotIn("<svg", got)
        self.assertIn("Alda", got)

    def test_an_open_stage(self):
        self.write(doc())
        got = self.on_stage(205)
        self.assertIn("a full search is needed", got)
        self.assertNotIn("<svg", got)
        self.assertNotIn(" open data-key", got)

    def test_a_stage_the_lineup_was_not_played_on(self):
        self.write(doc([line([seg(ONE, 201, 206, (202,))])], [pair(ONE, 201)]))
        self.assertIn("It has not been played on this stage yet.", self.on_stage(202))

    def test_a_carried_segment_says_so(self):
        for source, said in (("carried", True), ("stored", False)):
            self.write(doc([line([seg(ONE, 201, 206, (), source)])], [pair(ONE, 201)]))
            self.assertEqual("It was carried into stages without a search of today's account." in self.on_stage(201), said)

    def test_it_stands_before_copied_teams(self):
        self.write(doc())
        self.put(_wl.won(stage=201))
        app = self.app()
        app.ladder_root = self.root
        body = self.page(app, 201)
        at = [body.index(f'<details class="panel" id="{k}"') for k in ("push", "copied", "enemies")]
        self.assertEqual(at, sorted(at))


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
                self.assertIn(said, text(self.on_line()))
                self.assertIn(said, text(self.on_stage(202)))

    def test_a_loss_names_its_stage_and_a_host_error_does_not(self):
        self.write(doc([line([seg(ONE, 201, 206)])], [pair(ONE, 201, held=(0,)), pair(ONE, 202, held=(None,))]))
        for got in (self.on_line(), self.on_stage(203)):
            self.assertRegex(got, r'lost a held-out battle on stage <a href="/stage/201">5</a>[.;]')
        self.assertIn("engine errors: 1 of 8 battles did not finish", self.on_line())

    def test_none_played_gives_no_bound(self):
        self.write(doc([line([seg(ONE, 201, 206)])], [pair(ONE, 201, held=())]))
        self.assertNotIn("%", self.on_line() + self.on_stage(201))

    def test_the_bound_is_winprobs(self):
        for n in (1, 2, 3, 7, 60, 61, 400):
            for k in sorted({0, 1, n // 2, n - 1, n}):
                self.assertAlmostEqual(plan.lower_bound(k, n), winprob.clopper_pearson(k, n)[0], places=12)


class Fresh(Fx):
    def both(self):
        return self.on_line(), self.on_stage(201)

    def meta(self, name, ms):
        store.set_meta(self.db, account_name=name, account_login_ms=str(ms))
        self.db.commit()

    def test_an_earlier_login(self):
        self.write(doc())
        self.meta(ACCT, LOGIN + 60_000)
        for got in self.both():
            self.assertIn('data-stale="login"', got)
            self.assertIn("of an earlier login than the newest the site holds", got)
            self.assertRegex(got, "On this stage it won 3 of 3|4 of 5 stages covered")  # the rows stay

    def test_the_same_or_a_later_login_and_another_account_are_not_marked(self):
        self.write(doc())
        for name, ms in ((ACCT, LOGIN), (ACCT, LOGIN - 1), ("other", LOGIN + 1), (ACCT, "")):
            self.meta(name, ms)
            for got in self.both():
                self.assertNotIn("data-stale", got)

    def test_another_pack(self):
        self.write(doc(pack_hash="old"))
        for got in self.both():
            self.assertIn('data-stale="pack"', got)

    def test_the_login_is_named(self):
        self.write(doc())
        self.assertIn("the login of 2025-12-17", self.on_line())
        self.write(doc(login_ms=-1))
        self.assertIn("a login of unknown date", self.on_line())


class Escaped(Fx):
    def test_nothing_of_the_file_or_the_cache_is_markup(self):
        bad = "<img src=x onerror=1>\"'&"
        self.db.execute("UPDATE names SET name=? WHERE id=7301", (bad,))
        self.db.commit()
        name = "a<b>&\"c"
        d = doc([line([seg(ONE, 201, 206)], kind=bad)], [pair(ONE, 201)], acct=name, state=bad, ults=bad, uid=bad)
        self.write(d, name=name)
        app = self.app(name=name)
        for got in (self.on_line(app), self.on_stage(201, app)):
            self.assertNotIn("<img src=x", got)
            self.assertNotIn("a<b>", got)
            self.assertIn("a&lt;b&gt;&amp;&quot;c", got)
            self.assertIn("&lt;img src=x", got)
            self.assertNotRegex(got, r"style=|<script")

    def test_no_id_codename_or_han_text_is_shown(self):
        self.write(doc())
        for got in (self.on_line(), self.on_stage(201)):
            shown = text(got)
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
        self.assertEqual(seen, {"html", "json", "math", "sys", "pathlib.Path", "gamelab.push", "gamelab.web.board",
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
            done += bool(PANEL.search(plan.line_html(app, ln["line"])))
        for s in ln["stages"]:
            total += 1  # the panel alone: a whole stage page waits for its picture
            got = app.db.execute("SELECT json FROM enemies WHERE stage=?", (s["stage"],)).fetchone()
            foes = json.loads(got[0]) if got else None
            names = pages.names_of(app.db, "unit", [u["tid"] for u in (foes["units"] if foes else [])])
            done += bool(PANEL.fullmatch(plan.stage_html(app, s["stage"], foes, names)))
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
