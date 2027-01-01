"""gamelab.web.pages/server and `tools.web serve` on a synthetic site.db (invented ids and names), served on port 0."""
import contextlib
import datetime
import http.client
import io
import json
import re
from urllib.parse import parse_qs
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import unittest
from html import unescape
from pathlib import Path
from unittest import mock

import pytest

from gamelab import wire
from gamelab.paths import REPO_ROOT
from gamelab.web import board, art, build, home, levels, mode_cards, pages, server, stage_cards, store, ui
from gamelab.web.data import Site
from tests import test_lineup_budget as _lb
from tests import test_web_data as _wd
from tests import test_web_hero_pages as _hp
from tests.test_web_hero_pages import seed_heroes, seed_skills, png_bytes
from tests.test_web_lore_build import unlisted
from tests.test_web_lore_pages import lore_data, seed as seed_lore
from tests.test_web_levels import NUMBERS as HERO_NUMBERS
from tests.test_card_rules import rec as card_rec, tables
from tests.test_web_synergy_pages import seed_synergy
from tests.web_nav import nav_links
from tests.web_writers import stop_first
from tools import web

HEROES = _wd.HEROES
CATALOG = {7: {"lines": [{"line": 3, "first": 100, "last": 102, "kind": "regular AFK", "side": "left",
                          "side_tag": "ASSUMED"}]}}
SQUARES = {"7": [-7, -10], "8": [-6, -10], "1": [-8, -11]}
XSS = "<script>alert(1)</script>"


def probe(lua, grp, rule):
    units = [{"tid": 55, "level": 300, "hp": 12345.5, "cell": [3, 4], "pos": [1.0, 2.0],
              "attribs": {"ATK": 99.5, "HP": 12345.5}, "suppress": 1, "influence": 0},
             {"tid": 56, "level": 300, "hp": 1.0, "cell": [4, 4], "pos": [1.0, 2.0], "attribs": {"ATK": 1},
              "suppress": 1, "influence": 0}]
    return {"units": units, "squares": {"7": [-7, -10]}, "hero_cell_ok": True}


class Served(_wd.WebData):
    pack = "p"
    squares = True

    def props(self, query="", stage=1):
        """The plain data of a stage's page, as `/stage/<stage><query>` is drawn from."""
        with self.app.lock:
            return pages.stage_doc(self.app, stage, parse_qs(query.lstrip("?")))["props"]

    def setUp(self):
        super().setUp()
        stop_first(self)
        self.db.close()
        self.db = store.open_store(self.site_dir, check_same_thread=False)
        stages = [{"id": i, "season": 7, "line": 3, "grp": 1000 + i, "rule": 4, "chapter": 55} for i in (100, 101, 102)]
        build.build_stages(self.db, stages, CATALOG, probe, lambda: None, out=lambda t: None)
        self.db.executemany("INSERT INTO names VALUES (?,?,?,?,?)", [
            ("unit", 55, XSS, "en", "code55"), ("unit", 56, "中文名", "miss", "code56"),
            ("unit", HEROES[0], "Heroa", "en", "h1")] + [("unit", t, f"Hero{t}", "en", f"h{t}") for t in HEROES[1:]])
        seed_heroes(self.db)
        seed_skills(self.db)
        seed_synergy(self.db)
        seed_lore(self.db, lore_data(""))
        store.set_meta(self.db, pack_hash=self.pack, engine_digest="e" * 16,
                       squares=json.dumps(SQUARES) if self.squares else "")
        self.db.commit()
        self.simple("a.json")  # stage 1 is saved; 100..102 are cache stages with no saved file
        self.share = Path(self._tmp.name) / "share"
        self.share.mkdir()

    def start(self):
        site = Site(self.db, self.lineup, self.hist, self.recheck_dir, self.share, engine="e" * 16, pack="p")
        self.addCleanup(site.close)
        self.app = server.App(self.db, site, self.share)
        self.srv = server.make_server(self.app, 0)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.01,), daemon=True)  # 0.01: shutdown waits one poll
        t.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), t.join()))
        self.port = self.srv.server_port
        return self

    def get(self, path, method="GET", host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", host or f"127.0.0.1:{self.port}")
        c.endheaders()
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, dict(r.getheaders()), body.decode("utf-8", "replace") if "text" in r.getheader("Content-Type", "") else body


class Pages(Served):
    def test_index_line_and_stage_are_200_with_the_right_headers(self):
        self.start()
        for path in ("/", "/lines", "/line/3", "/stage/101", "/stage/100"):
            status, h, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(h["Content-Type"], "text/html; charset=utf-8")
            self.assertEqual(h["Cache-Control"], "no-store")
            self.assertNotIn("Access-Control-Allow-Origin", h)
        self.assertEqual(self.get("/static/ui.css")[0], 200)

    def test_stage_page_content(self):
        self.start()
        p = self.props(stage=101)
        for want in ("regular AFK, left (ASSUMED; our label)", "stage 2 of", "stage ID 101", "chapter 55", "battle group 1101"):
            self.assertIn(want, p["about"]["lines"][0])
        made_up, foe = probe(None, 101, 1)["units"][0], p["foes"][0]
        self.assertEqual((foe["health"], foe["attack"], foe["cell"]), (board.short(made_up["hp"]), board.short(made_up["attribs"]["ATK"]), made_up["cell"]))
        body = self.get("/stage/101")[2]
        self.assertIn("All stats of A", body)
        self.assertIn('<svg class="board"', body)

    def test_names_are_escaped(self):
        self.start()
        _, _, body = self.get("/stage/101")
        self.assertNotIn(XSS, body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)

    def test_unit_without_english_shows_codename_and_id_never_chinese(self):
        self.start()
        for path in ("/stage/101", "/", "/lines"):
            self.assertNotRegex(self.get(path)[2], "[⺀-鿿]")
        self.assertIn("code56 (id 56)", self.get("/stage/101")[2])

    def test_a_saved_stage_that_is_not_in_the_cache_is_404(self):
        self.start()
        self.assertEqual(self.get("/stage/1")[0], 404)

    def test_lore_pages_and_their_404s(self):
        self.start()
        for path in ("/lore", "/lore/archive", "/lore/archive/H?g=f", "/lore/cases", "/hero/1?g=f"):
            status, h, body = self.get(path)
            self.assertEqual((status, h["Content-Type"]), (200, "text/html; charset=utf-8"), path)
            self.assertNotIn("lore.js", body)
        for path in ("/lore/archive/nope", "/lore/archive/H/x", "/lore/nope", "/hero/abc", "/lore/archive/%00"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(nav_links(self.get("/")[2])["Lore"], "/lore")
        _, _, css = self.get("/static/ui.css")
        for want in ("b.hl", "b.hl.dk", "b.st", ".ours"):
            self.assertIn(want, css)

    def test_the_table_of_the_lines_has_a_row_for_each_with_its_counts(self):
        """The counts that `/` showed before it was Home."""
        self.start()
        self.app.site.statuses()[101] = "every seed"
        got = home.lines_doc(self.app)["props"]
        self.assertEqual((got["mine"], [x["href"] for x in got["others"]]), ([], ["/line/3"]))
        (row,) = got["others"]
        self.assertEqual((row["counts"], row["stages"]), (["1", "0", "0", "2"], "3"))
        self.assertIn("line 3, season", got["details"][-1])
        html = self.get("/lines")[2]
        for want in ("Stage lines", "All lines", "Won every test", 'href="/line/3"'):
            self.assertIn(want, html)

    def test_the_first_build_of_the_counts_does_not_hold_the_other_pages(self):
        """It takes long, so it runs before the lock is taken: for the pages that show it, and Home does not."""
        self.start()
        held = []
        real = self.app.site.statuses
        with mock.patch.object(self.app.site, "statuses", side_effect=lambda: (held.append(self.app.lock.locked()), real())[1]):
            for path, want in (("/lines", False), ("/line/3", False)):
                held.clear()
                self.assertEqual(self.get(path)[0], 200)
                self.assertEqual(held[0], want, path)
            held.clear()
            self.assertEqual(self.get("/")[0], 200)
        self.assertEqual(held, [])

    def test_line_filter_and_page(self):
        self.start()
        self.assertEqual(self.get("/line/3?filter=none&page=9")[0], 200)
        self.assertIn("No stage of this line is like that.", self.get("/line/3?filter=every")[2])
        self.assertEqual(self.get("/line/99")[0], 404)
        for query, shown, on in (({}, 3, "all"), ({"filter": ["none"]}, 3, "none"), ({"filter": ["every"]}, 0, "every"), ({"filter": ["zzz"]}, 3, "all")):
            got = pages.line_doc(self.app, 3, query)["props"]
            self.assertEqual((got["shown"], len(got["cells"]), [k["state"] for k in got["keys"] if k["on"]]), (shown, shown, [on]))  # S4: one key is marked
        self.assertEqual([(k["state"], k["count"]) for k in got["keys"]], [("all", 3), ("every", 0), ("some", 0), ("nowinner", 0), ("none", 3)])
        self.assertEqual((got["place"], got["next"], got["pager"]), ("unknown", None, None))

    def test_a_line_has_the_name_it_has_on_the_page_of_all_lines(self):  # S9, S10
        self.db.execute("INSERT INTO stages VALUES (900, 7, 4, 1, 'regular AFK', 'right', 'ASSUMED', 1, 4, 55)")
        store.set_meta(self.db, seasons=json.dumps({"7": {"title": "Dawn Cup", "name": "Season 7"}}))
        self.db.commit()
        self.start()
        got = pages.line_doc(self.app, 3, {})
        self.assertEqual((got["title"], got["props"]["season"]), ("AFK stages, line 1 of 2", "Dawn Cup, Season 7"))
        self.assertEqual({(x["name"], x["season"]) for x in home.lines_doc(self.app)["props"]["others"]},
                         {("AFK stages, line 1 of 2", "Dawn Cup, Season 7"), ("AFK stages, line 2 of 2", "Dawn Cup, Season 7")})
        drawn = self.get("/line/3")[2]
        self.assertIn("ASSUMED; our label", drawn)
        self.assertNotIn("ASSUMED", drawn.split('class="details"')[0])

    def test_a_line_opens_on_the_page_of_the_next_stage(self):
        self.db.executemany("INSERT INTO stages VALUES (?, 7, 5, ?, 'regular AFK', 'left', 'ASSUMED', 1, 4, 55)", [(5000 + n, n) for n in range(1, 402)])
        self.db.commit()
        self.start()
        with mock.patch.object(home, "_places", lambda app, now: ({5: {"next": 250, "reach": 300, "meter": {"done": 249, "cap": 401, "reach": 300}, "team": []}}, None, None)):
            got = pages.line_doc(self.app, 5, {})
            self.assertEqual((got["title"], got["props"]["place"]), ("AFK stages, line 2 of 2, page 2 of 3", "next"))
            self.assertEqual((got["props"]["next"], got["props"]["reach"]), ({"number": 250, "href": "/stage/5250"}, 300))
            (mine,) = [x for x in home.lines_doc(self.app)["props"]["mine"]]
            self.assertEqual((mine["next"], mine["passed"], mine["meter"]["done"]), ({"number": 250, "href": "/stage/5250"}, False, 249))
            self.assertIn("Your next stage: 250", ui.render(home.lines_doc(self.app)))
            self.assertEqual([c["number"] for c in got["props"]["cells"] if c["next"]], [250])
            self.assertEqual(got["props"]["pager"], {"page": 2, "last": 3, "previous": "/line/5?page=1", "next": "/line/5?page=3", "jumps": [
                {"page": 1, "href": "/line/5?page=1"}, {"page": 2, "href": "/line/5?page=2"}, {"page": 3, "href": "/line/5?page=3"}]})
            other = pages.line_doc(self.app, 5, {"filter": ["none"], "page": ["1"]})["props"]
            self.assertEqual((other["pager"]["next"], [c for c in other["cells"] if c["next"]]), ("/line/5?filter=none&page=2", []))
            self.assertEqual(pages.line_doc(self.app, 5, {"page": ["x"]})["props"]["pager"]["page"], 2)
            self.assertIn('id="next" data-state="none" title="Not searched" aria-label="Stage 250, not searched, your next stage"', ui.render(got))
        with mock.patch.object(home, "_places", lambda app, now: ({5: {"next": None, "reach": None, "meter": None, "team": []}}, None, None)):
            self.assertEqual(pages.line_doc(self.app, 5, {})["props"]["place"], "passed")


class Lost(Served):
    """What a reader gets for an address that shows no page."""

    def links(self, path):
        status, _, body = self.get(path)
        self.assertEqual(status, 404, path)
        return re.findall(r'<li><a href="([^"]*)">', body), body

    def test_a_slash_too_many_or_a_capital_letter_leads_to_the_page(self):
        self.start()
        for path, to in (("/lines/", "/lines"), ("/Lines", "/lines"), ("/line/3//?page=1", "/line/3?page=1"), ("/LINE/3", "/line/3"), ("/HEROES/", "/heroes")):
            status, headers, _ = self.get(path)
            self.assertEqual((status, headers.get("Location")), (308, to), path)
        for path in ("//other.example/", "/none/", "/line/99/", "/static/UI.css"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_a_page_that_is_not_there_names_the_list_it_would_be_in(self):
        self.start()
        self.assertEqual(self.links("/line/99")[0], ["/lines", "/", "/search"])
        self.assertEqual(self.links("/none")[0], ["/", "/search"])

    def test_a_part_that_is_not_there_leads_to_the_page(self):
        self.start()
        links, body = self.links("/stage/101?team=zzz")
        self.assertEqual(links[0], "/stage/101")
        self.assertIn("This page exists, but not the part of it", body)

    def test_a_page_that_raises_is_a_page_with_a_way_on_and_no_words_of_the_error(self):
        self.start()
        with mock.patch.object(home, "lines_doc", side_effect=KeyError("secret")):
            status, headers, body = self.get("/lines?a=1")
        self.assertEqual((status, headers["Content-Type"]), (500, "text/html; charset=utf-8"))
        self.assertIn('<a href="?a=1">Try again</a>', body)
        self.assertIn("(KeyError)", body)
        self.assertNotIn("secret", body)
        with mock.patch.object(ui, "render", side_effect=ui.RenderError("x")):  # the renderer itself is down
            self.assertEqual(self.get("/lines")[::2], (500, "error: RenderError\n"))


class ZonePages(Served):
    """The zone group on stage and line pages (WEB-7 step 1); stages 100-102 are season 7 with chapter 55 (invented)."""

    def zones(self, **rows):
        store.set_meta(self.db, zone_groups=json.dumps(rows))
        self.db.commit()

    def body(self, path="/stage/101"):
        if not hasattr(self, "srv"):
            self.start()  # the key is read per request, so one server serves every variant of a test
        return self.get(path)[2]

    def test_meta_key_absent_shows_chapter_as_before_and_no_note(self):
        b = self.body()
        self.assertIn("chapter 55", b)
        self.assertNotIn("data-zone", b)
        self.assertNotIn("ASSUMED: no client script", b)

    def test_id_not_in_the_dict(self):
        self.zones(**{"9": {"name": "x", "status": "en", "season": 7}})
        b = self.body()
        self.assertIn("chapter id 55 (not a zone group id)", b)
        self.assertNotIn("data-zone", b)

    def test_named_group_is_escaped_with_the_note_and_same_season(self):
        self.zones(**{"55": {"name": XSS, "status": "en", "season": 7}})
        b = self.body()
        self.assertIn('data-zone="55"', b)
        self.assertIn("zone group &lt;script&gt;alert(1)&lt;/script&gt; (id 55)", b)
        self.assertNotIn(XSS, b)
        about = self.props(stage=101)["about"]
        self.assertEqual(about["zone"], {"id": 55, "state": "same"})
        self.assertIn("our reading of the stage row's ChapterID (ASSUMED: no client script reads it)", about["lines"][1])
        self.assertNotIn("a zone group of season", b)

    def test_name_not_shown(self):
        self.zones(**{"55": {"name": "", "status": "miss", "season": 7}})
        self.assertIn("zone group 55 (name not translated in the language table)", self.body())

    def test_season_mismatch_and_unknown_season(self):
        self.start()
        for season, state in ((8, "other"), (None, "unknown")):
            self.zones(**{"55": {"name": "V", "status": "en", "season": season}})
            about = self.props(stage=101)["about"]
            self.assertEqual(about["zone"]["state"], state)
            self.assertEqual("; a zone group of season 8, this stage is season 7" in about["lines"][0], season == 8)

    def test_no_chapter_id(self):
        for groups in ({"55": {}}, None):
            got = pages.chapter_facts(None, groups, 7)
            self.assertEqual((got["text"], got["id"], got["state"]), ("no chapter id", None, None))

    def test_line_page_lists_each_label_once_with_one_note(self):
        self.zones(**{"55": {"name": "V", "status": "en", "season": 7}})
        b = self.body("/line/3")
        self.assertEqual(b.count("zone group V (id 55)"), 1)
        self.assertEqual(b.count("ASSUMED: no client script"), 1)


class UnlistedRoutes(Served):
    def setUp(self):
        super().setUp()
        seed_lore(self.db, {**lore_data(""), "unlisted": unlisted()})

    def test_routes_and_their_404s(self):
        self.start()
        for path in ("/lore/unlisted", "/lore/unlisted?page=1&g=f", "/lore/unlisted/800", "/lore/unlisted/500?g=f"):
            status, h, body = self.get(path)
            self.assertEqual((status, h["Content-Type"]), (200, "text/html; charset=utf-8"), path)
            self.assertIn("<h1>Not yet listed in the game", body)
        for path in ("/lore/unlisted?page=0", "/lore/unlisted?page=-1", "/lore/unlisted?page=x", "/lore/unlisted?page=2",
                     "/lore/unlisted/600", "/lore/unlisted/x", "/lore/unlisted/1/2"):
            self.assertEqual(self.get(path)[0], 404, path)


class CardRoutes(Served):
    """WEB-13 step 3: `/stage-card/<digest>.webp` and `/modes-card/<account>/<digest>.webp`."""
    HEX = "0123456789abcdef"

    def setUp(self):
        super().setUp()
        self.start()
        root = Path(self._tmp.name)
        self.app.cards_root = root / "share-modes"
        self.app.modes_root = root / "modes"
        (self.app.modes_root / "acct1").mkdir(parents=True)
        (root / "keys").mkdir()
        (root / "keys" / "acct1.uid").touch()
        for folder in ("_stage", "acct1"):
            (self.app.cards_root / folder).mkdir(parents=True)
            (self.app.cards_root / folder / f"{self.HEX}.webp").write_bytes(b"RIFF....WEBP")
            (self.app.cards_root / folder / f"{self.HEX}.png").write_bytes(b"png")

    def urls(self, name):
        return f"/stage-card/{name}", f"/modes-card/acct1/{name}"

    def test_a_picture_is_webp_and_cached_for_good(self):
        for url in self.urls(f"{self.HEX}.webp"):
            for method, want in (("GET", b"RIFF....WEBP"), ("HEAD", b"")):
                status, h, body = self.get(url, method)
                self.assertEqual((status, h["Content-Type"], h["Cache-Control"], body),
                                 (200, "image/webp", "private, max-age=31536000, immutable", want), (method, url))
        self.assertEqual(self.get("/stage/101")[1]["Cache-Control"], "no-store")

    def test_a_picture_is_served_without_the_page_lock(self):
        with self.app.lock:
            for url in self.urls(f"{self.HEX}.webp"):
                self.assertEqual(self.get(url)[0], 200, url)

    def test_anything_else_is_404_and_not_cached(self):
        outside = Path(self._tmp.name) / "outside.webp"
        outside.write_bytes(b"secret")
        bad = [f"{self.HEX}.png", f"{self.HEX[:15]}.webp", f"{self.HEX}0.webp", f"{self.HEX.upper()}.webp",
               f"{'f' * 16}.webp", "../x"]
        try:
            for folder in ("_stage", "acct1"):
                os.symlink(outside, self.app.cards_root / folder / f"{'e' * 16}.webp")
            bad.append(f"{'e' * 16}.webp")
        except OSError:
            pass
        for name in bad:
            for url in self.urls(name):
                status, h, _ = self.get(url)
                self.assertEqual((status, h["Cache-Control"]), (404, "no-store"), url)


class Matched(Served):
    """A cache stage that has a saved best team matched to stored battles (stage 1 made a cache stage)."""

    def setUp(self):
        super().setUp()
        self.db.execute("INSERT INTO stages VALUES (1, 7, 3, 1, 'regular AFK', 'left', 'ASSUMED', 1001, 4, 55)")
        self.db.execute("INSERT INTO enemies VALUES (1, ?)", (json.dumps(probe(None, 1, 1)),))
        self.db.commit()
        os.makedirs(self.share / "1")
        (self.share / "1" / "1-2of2-1-2-3-4-5.png").write_bytes(b"\x89PNG fake")

    def test_saved_stage_shows_the_best_team_and_the_matched_battles(self):
        self.start()
        status, _, body = self.get("/stage/1")
        self.assertEqual(status, 200)
        self.assertIn("Team (placed order): " + ", ".join(f"Hero{t} (id {t})" if t > 1 else "Heroa (id 1)" for t in HEROES), body)
        for want in ("Saved: 2 of 2 seeds won", "Seed list: 7, 8", "Match to stored battles: matched"):
            self.assertIn(want, body)
        p = self.props()
        self.assertEqual([b["won"] for b in p["battles"]], [True, True])  # one stored row per test battle (the seeds are in the closed fold)
        self.assertEqual({k["state"]: k["count"] for k in pages.line_doc(self.app, 3, {})["props"]["keys"]}["every"], 1)

    def test_png_route(self):
        self.start()
        status, h, body = self.get("/share/1/1-2of2-1-2-3-4-5.png")
        self.assertEqual((status, h["Content-Type"], body), (200, "image/png", b"\x89PNG fake"))
        for bad in ("/share/1/x.txt", "/share/1/..%2f..%2fsite.png", "/share/x/y.png", "/share/1/nope.png",
                    "/share/1/%2e%2e.png", "/share/1/a%20b.png"):
            self.assertEqual(self.get(bad)[0], 404, bad)

    def test_symlink_out_of_the_share_root_is_404(self):
        outside = Path(self._tmp.name) / "outside.png"
        outside.write_bytes(b"secret")
        try:
            os.symlink(outside, self.share / "1" / "evil.png")
        except OSError:
            self.skipTest("no symlinks")
        self.start()
        self.assertEqual(self.get("/share/1/evil.png")[0], 404)


class StageHead(Served):
    """WEB-13 step 2: the season line, the heading and Back and Next. Invented seasons, names and times."""
    A = {"name": "Mossy Vale", "name_status": "en", "title": "Dawn Cup", "title_status": "en", "open": 1000000000,
         "close": 1000864000, "client_close": 1000860400, "main": False}

    def add(self, stage, season, line, number, kind="regular AFK"):
        self.db.execute("INSERT INTO stages VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (stage, season, line, number, kind, "left", "ASSUMED", 1, 4, 55))
        self.db.commit()

    def seasons(self, **rows):
        store.set_meta(self.db, seasons=json.dumps(rows))
        self.db.commit()

    def nav(self, stage):
        return self.props(stage=stage)["nav"]

    def test_season_line_rows(self):
        f = pages.season_facts
        mk = lambda **k: {"7": dict(self.A, **k)}
        for known in ({}, {"8": self.A}, mk(name="", title="", open=0)):
            self.assertEqual(f(7, known), {"id": 7, "name": None, "opens": None, "closes": None})
        opens, closes = {"text": "9 Sep 2001", "iso": "2001-09-09T01:46:40Z"}, {"text": "19 Sep 2001", "iso": "2001-09-19T01:46:40Z"}
        self.assertEqual(f(7, mk()), {"id": 7, "name": "Dawn Cup, Mossy Vale", "opens": opens, "closes": closes})
        self.assertEqual([f(7, mk(**k))["name"] for k in ({"title": ""}, {"name": ""}, {"name": "Dawn Cup"})], ["Mossy Vale", "Dawn Cup", "Dawn Cup"])
        for close in (0, 5):
            self.assertEqual((f(7, mk(close=close))["opens"], f(7, mk(close=close))["closes"]), (opens, None))
        for open_ in (0, 10 ** 15):
            self.assertEqual((f(7, mk(open=open_))["opens"], f(7, mk(open=open_))["closes"]), (None, None))

    def test_heading_rows(self):
        f = pages.stage_heading
        for kind, base, pre in (("regular AFK", "AFK", True), ("regular Phantimal", "Phantimal", True),
                                ("Season Apex", "Apex", True), ("Phantimal Apex", "Phantimal Apex", False),
                                ("Odd kind", "Odd kind", False)):
            self.assertEqual(f(kind, 12, 99, False), f'{"Season " if pre else ""}{base} Stage 12')
            self.assertEqual(f(kind, 12, 99, True), f"{base} Stage 12")
            self.assertEqual(f(kind, 12, 99, None), f"{base} Stage 12")
        self.assertEqual(f(None, 12, 99, False), "Stage 99")
        self.assertEqual(f("regular AFK", None, 99, False), "Stage 99")

    def test_two_stages_of_different_seasons_show_their_own_rows(self):
        self.add(6000, 8, 30, 1)
        self.seasons(**{"7": dict(self.A, name=XSS), "8": dict(self.A, name="Other Isle", title="Frost Cup", main=True)})
        self.start()
        a, b = self.props(stage=101), self.props(stage=6000)
        self.assertEqual((a["season"]["name"], a["heading"]), (f"Dawn Cup, {XSS}", "Season AFK Stage 2"))
        self.assertEqual((b["season"]["name"], b["heading"]), ("Frost Cup, Other Isle", "AFK Stage 1"))
        body = self.get("/stage/101")[2]
        self.assertNotIn(XSS, body)
        self.assertIn("Dawn Cup, &lt;script&gt;", body)
        self.assertIn('<time dateTime="2001-09-09T01:46:40Z">9 Sep 2001</time> to ', body)

    def test_no_key_gives_season_id_and_the_old_title_for_a_numberless_stage(self):
        self.add(6001, 8, 31, None)
        self.start()
        self.assertIsNone(self.props(stage=101)["season"]["name"])
        for stage, title in ((101, "AFK Stage 2"), (6001, "Stage 6001")):
            body = self.get(f"/stage/{stage}")[2]
            self.assertIn(f"<title>{title} - Stage browser</title>", body)
            self.assertEqual(body.count("<h1"), 1)
            self.assertRegex(body, rf"<h1[^>]*>{title}</h1>")
            self.assertNotIn("Season 7", body[:body.index('id="about"')])  # an internal number is no name

    def test_nav_middle_first_last_single_gap_and_skips(self):
        for st, se, ln, n in ((5000, 9, 20, 1), (5002, 9, 20, 3), (5004, 9, 20, 5), (5003, 9, 21, 1),
                              (5001, 10, 20, 1), (5100, 9, 22, 1), (5200, 9, 23, None), (5201, 9, 23, None)):
            self.add(st, se, ln, n)
        self.start()
        mid = self.nav(5002)  # 5001 is another season, 5003 another line
        self.assertEqual((mid["prev"], mid["next"]["href"]), ({"href": "/stage/5000", "title": "AFK Stage 1"}, "/stage/5004"))
        self.assertEqual((mid["up"]["number"], mid["up"]["of"]), (3, 3))
        self.assertEqual([[bool(self.nav(s)[k]) for k in ("prev", "next")] for s in (5000, 5004, 5100)], [[False, True], [True, False], [False, False]])
        none = self.nav(5200)
        self.assertEqual((none["next"]["href"], none["up"]["number"], none["up"]["href"]), ("/stage/5201", None, "/line/23"))
        body = self.get("/stage/5002")[2]  # what static/stage.js looks for
        self.assertRegex(body, r'<div class="stagenav".*<a class="tap prev" rel="prev" href="/stage/5000"[^>]*>Previous</a>.*<a class="tap next" rel="next" href="/stage/5004"')
        self.assertIn("Arrow keys: previous and next stage", body)
        self.db.execute("DELETE FROM stages WHERE stage=101")
        self.db.commit()
        self.assertEqual(self.nav(102)["prev"]["href"], "/stage/100")  # a gap

    def test_the_up_link_page(self):
        self.add(5300, 9, 24, 200)
        self.add(5301, 9, 24, 201)
        self.start()
        self.assertEqual([self.nav(s)["up"]["href"] for s in (5300, 5301)], ["/line/24?page=1", "/line/24?page=2"])  # the line opens elsewhere without one

    def test_a_font_and_a_picture_of_the_style_have_their_types(self):
        self.start()
        self.app.static_root = Path(self._tmp.name)
        for name, kind in (("face.woff2", "font/woff2"), ("sky.webp", "image/webp")):
            (self.app.static_root / name).write_bytes(b"x")
            status, h, body = self.get(f"/static/{name}")
            self.assertEqual((status, h["Content-Type"], body), (200, kind, b"x"))

    def test_static_files_and_the_other_pages_keep_their_plain_h1(self):
        self.start()
        for gone in ("stage.css", "board.css"):
            self.assertEqual(self.get(f"/static/{gone}")[0], 404)
        st, h, js = self.get("/static/stage.js")
        self.assertEqual(st, 200)
        self.assertIn("javascript", h["Content-Type"])
        for want in ("ArrowLeft", "#replay:disabled", 't.closest("table'):  # the keys rest while a team runs, and in a table
            self.assertIn(want, js)
        body = self.get("/stage/101")[2]
        self.assertIn('src="/static/stage.js"', body)
        self.assertNotIn("style=", body)
        for path in ("/line/3", "/heroes"):
            self.assertEqual(self.get(path)[2].count("<h1"), 1, path)


class StageCard(Matched):
    """WEB-9 step 5: the card on the stage page. Invented ids and names; the art folder holds synthetic PNGs."""

    def art_on(self, tids=(55, 56, 1, 2, 3, 4, 5, 9001, 9002)):
        root = Path(self._tmp.name) / "art"
        (root / "u").mkdir(parents=True)
        (root / "f").mkdir()
        units = {}
        for t in tids:
            (root / "u" / f"{t}.png").write_bytes(png_bytes())
            (root / "f" / f"{t}.png").write_bytes(png_bytes())
            units[t] = {"icon": f"u/{t}.png", "faction": f"f/{t}.png"}
        self.app.art_root = root
        self.app.art = art.load(ArtRoute._memory(art.art_meta(units, {}, {}, 0)))

    def best(self, units, artifact=None, template=None):
        return {"match": {"units": units, "template": template, "rows": [], "verdict": "no run", "reason": "x", "replay": False}, "file": "x.json",
                "winner": {"artifact": artifact, "level": 7 if artifact else None, "order": [u[1] for u in units if u[0] == "hero"], "rank": 1, "wins": 2},
                "entry": {"inputs": {}}, "saved_wins": 2, "seeds": 3, "now": {"wins": 1, "source": "replays"}, "damage": 2e13}

    def start(self):
        return self if getattr(self, "app", None) else super().start()  # one server per test: cleanup shuts down self.srv

    def drawn(self, best, stage=101):
        """The facts of the page of `stage` with `best` as its best team."""
        self.start()
        data = {"status": "every seed" if best else "none", "best": best, "candidates": [], "entries": [], "other": None, "partial": None, "searched": {}, "replay_off": None}
        with mock.patch.object(self.app.site, "stage", return_value=data):
            return self.props(stage=stage)

    def card(self, best, stage=101):
        return self.drawn(best, stage)["cards"][0]

    def test_the_card_replaces_the_board_and_keeps_the_team_sentences(self):
        self.start()
        body = self.get("/stage/1")[2]
        self.assertEqual(len(re.findall(r'<section class="stagecard', body)), 1)
        self.assertIn("Team (placed order):", body)

    def test_subline_shows_wins_now_and_short_damage_and_the_status_without_a_winner(self):
        card = self.card(self.best([["hero", 1, 7]]))
        self.assertEqual({k: card[k] for k in ("won", "of", "checked", "damage", "secs")}, {"won": 2, "of": 3, "checked": 1, "damage": "20 trillion", "secs": None})
        p = self.props(stage=100)  # saved nothing
        self.assertEqual((p["state"], p["cards"]), ("none", []))
        self.assertIn("Not searched yet.", self.get("/stage/100")[2])

    def test_no_lineup_row_draws_the_squares_empty(self):
        self.db.execute("DELETE FROM enemies WHERE stage=102")
        self.db.commit()
        self.start()
        p, (status, _, body) = self.props(stage=102), self.get("/stage/102")
        self.assertEqual((status, p["foes"], len(p["squares"]), body.count("<polygon")), (200, None, 3, 3))
        self.assertIn("The enemies of this stage are not known.", body)

    def test_no_art_key_gives_tokens_without_images_and_one_sentence_naming_the_build(self):
        p = self.drawn(self.best([["hero", 1, 7]]))
        self.assertEqual({u[k] for u in p["foes"] + p["cards"][0]["units"] for k in ("face", "faction")}, {None})
        said = [x for x in p["about"]["lines"] if "no portrait map" in x]
        self.assertEqual(len(said), 1)
        self.assertIn("tools.web build --part stages", said[0])
        self.assertEqual(len(p["foes"]), 2)

    def test_portraits_are_images_when_the_map_and_files_exist(self):
        self.start()
        self.art_on()
        p = self.drawn(None)
        self.assertEqual([(f["face"], f["faction"]) for f in p["foes"]], [(f"/art/unit/{f['id']}", f"/art/faction/{f['id']}") for f in p["foes"]])
        self.assertFalse(any("no portrait map" in x for x in p["about"]["lines"]))

    def test_squares_empty_draws_the_foes_only(self):
        self.db.execute("DELETE FROM meta WHERE key='squares'")
        self.db.commit()
        p = self.drawn(self.best([["hero", 1, 7]]))
        self.assertEqual((p["squares"], len(p["foes"]), p["cards"][0]["units"][0]["cell"]), ([], 2, None))
        self.assertTrue(any("no squares row" in x for x in p["about"]["lines"]))  # the key is absent: an older build, named

    def test_a_team_with_squares_none_gives_the_team_row_and_the_sentence(self):
        p = self.drawn(self.best([["hero", 1, None], ["hero", 2, None]]))
        self.assertEqual([(u["id"], u["square"], u["cell"]) for u in p["cards"][0]["units"]], [(1, None, None), (2, None, None)])
        self.assertTrue(any("Squares not saved for 2 of 2 units" in x for x in p["about"]["lines"]))

    def test_a_cache_without_the_squares_row_names_the_build(self):
        self.start()
        lines = lambda: " ".join(self.drawn(self.best([["hero", 1, 7]]))["about"]["lines"])  # noqa: E731
        self.app.squares, self.app.squares_key = None, False
        self.assertIn("tools.web build --part stages", lines().split("no squares row")[1])
        self.assertNotIn("Squares not saved for", lines())
        self.app.squares_key = True  # the build's own "none": the older sentence
        self.assertIn("Squares not saved for 1 of 1", lines())

    def test_a_sub_and_a_pet(self):
        units = [["hero", 1, 7], ["sub", 2, 8], ["pet", 9001, 1]]
        card = self.card(self.best(units))
        self.assertTrue(card["no_pet"])  # no card tables: not known
        self.assertEqual([u["id"] for u in card["units"]], [1, 2])
        with mock.patch.object(stage_cards, "board_units", lambda app, cand, match: (units, None)):
            card = self.card(self.best(units))
        self.assertFalse(card["no_pet"])
        self.assertEqual([(u["kind"], u["id"], u["number"], u["cell"] is not None) for u in card["units"]], [("hero", 1, 1, True), ("sub", 2, 2, True), ("pet", 9001, 3, True)])

    def test_artifact_none_with_and_without_the_template(self):
        self.db.execute("INSERT INTO names VALUES ('artifact', 33, 'Orb', 'en', 'o33')")
        self.db.commit()
        said = lambda **k: self.card(self.best([["hero", 1, 7]], **k))["artifact"]["text"]  # noqa: E731
        self.assertEqual(said(), "Artifact not recorded")  # no winner artifact and no run's pair: unknown, never "none"
        self.assertEqual((said(template=(None, None)), said(template=(33, 5)), said(artifact=33)), ("No artifact", "Orb, level 5", "Orb, level 7"))

    def test_artifact_icon_only_when_its_file_exists(self):
        self.start()
        root = Path(self._tmp.name) / "art"
        (root / "o").mkdir(parents=True)
        (root / "o" / "orb.png").write_bytes(png_bytes())
        self.app.art_root = root
        self.app.art = art.load(ArtRoute._memory(art.art_meta({}, {33: "o/orb.png", 34: "o/none.png"}, {}, 0)))
        self.db.executemany("INSERT INTO names VALUES ('artifact', ?, ?, 'en', 'c')", [(33, "Orb"), (34, "Gone")])
        self.db.commit()
        pick = lambda a: self.card(self.best([["hero", 1, 7]], artifact=a))["artifact"]["icon"]  # noqa: E731
        self.assertEqual((pick(33), pick(34)), ("/art/fairy/33", None))

    def test_a_turret_or_an_illusion_without_an_english_name_has_its_own_name(self):
        """WEB-12: units 5021, 5027 and 5013 are not named by the cache; the stage page used to say "an unnamed unit"."""
        for tid, want in ((5021, "Turret 1"), (5027, "Turret 2"), (5013, "Phraesto's illusion")):
            self.assertEqual(pages.plain_name({}, tid), want)
            self.assertEqual(pages.tile_name({tid: ("x", "miss")}, tid), want)
        self.assertEqual(pages.plain_name({}, 9999), "an unnamed unit")
        self.assertEqual(pages.plain_name({5013: ("Phraesto", "en")}, 5013), "Phraesto's illusion")  # the cache names it as its hero
        self.assertEqual(pages.plain_name({55: ("Ann", "en")}, 55), "Ann")
        self.assertEqual(self.card(self.best([["hero", 5021, 7]]))["units"][0]["name"], "Turret 1")

    def test_each_twin_has_its_own_name_on_the_board(self):
        """WEB-13 step 6: the cache names units 84 and 5016 alike; a tile and a team-row card say which one it is."""
        self.db.executemany("INSERT INTO names VALUES ('unit', ?, 'Pair', 'en', 'c')", [(84,), (5016,)])
        self.db.commit()
        twins = [("Elijah", "l"), ("Lailah", "r")]  # each its own half of the one portrait
        self.assertEqual([(u["name"], u["half"]) for u in self.card(self.best([["hero", 84, 7], ["sub", 5016, 8]]))["units"]], twins)
        foes = pages.foe_facts(self.app, [{"tid": tid, "cell": [0, 0], "level": 1, "hp": 1} for tid in (84, 5016)])
        self.assertEqual([(f["name"], f["half"]) for f in foes], twins)
        self.assertEqual(pages.plain_name({84: ("Pair", "en")}, 84), "Pair")  # sentences and tables keep the cache's name

    def test_a_unit_whose_status_is_not_en_shows_its_codename_never_han(self):
        p = self.drawn(self.best([["hero", 1, 7]]))
        self.assertIn("an unnamed unit", [f["name"] for f in p["foes"]])
        shown = json.dumps({**p, "about": None}, ensure_ascii=False)
        self.assertNotRegex(shown, "code56|\\(id 56|[⺀-鿿]")
        self.assertIn("code56 (id 56)", " ".join(p["about"]["lines"]))  # kept in the closed fold

    def test_a_pet_stands_on_its_slots_cell(self):
        units = [["hero", 1, 7], ["pet", 9001, 7]]
        with mock.patch.object(stage_cards, "board_units", lambda app, cand, match: (units, None)):
            hero, pet = self.card(self.best(units))["units"]
        self.assertEqual(hero["cell"], pet["cell"])

    def test_the_enemies_have_letters_and_the_stats_say_a_health_once(self):
        """S19: short numbers as in the line above, the zeros in one sentence, and no second value for health or attack."""
        attrs = {k: {"tips": {"en": v, "status": "en"}} for k, v in (("HP", "HP"), ("ATK", "ATK"), ("MHP", "Max HP"), ("HAST", "Haste"), ("DEF", "Defense"), ("RED", "Reduces damage dealt."))}
        got = pages.stat_facts(attrs, {"HP": 1e9, "ATK": 9.0, "MHP": 0, "HAST": 12.5, "DEF": 5e9, "RED": 0.0, "RAW": 3})
        self.assertEqual(got, {"stats": [{"name": "Defense", "value": "5000M"}, {"name": "Haste", "value": "12.5"}], "zeros": ["Max HP", "Reduces damage dealt"], "hidden": 1})
        self.assertEqual([pages._letters(n) for n in (0, 25, 26, 52)], ["A", "Z", "AA", "BA"])
class Teams(Matched):
    """WEB-9 step 6: which team the stage page draws (`?file=&rank=`), the Saved teams table and the replay button."""

    def setUp(self):
        super().setUp()
        self.simple("c.json")  # a second saved result with a run of its own, replayable; ties go to the file name, so a.json is the best

    def start(self):
        return self if getattr(self, "app", None) else super().start()  # one server per test: cleanup shuts down self.srv

    def page(self, query="", stage=1):
        self.start()
        return self.get(f"/stage/{stage}{query}")

    @staticmethod
    def button(body):
        """(stage, team) of the button that runs a team again, None without one: what static/site.js reads."""
        got = re.search(r'<button[^>]* id="replay" data-stage="(\d+)" data-team="([0-9a-f]+)"', body)
        return got and got.groups()

    def test_no_keys_draws_the_best_team_and_the_two_argument_call_works(self):
        status, _, body = self.page()
        self.assertEqual(status, 200)
        p = self.props()
        self.assertIn("Team (placed order): Heroa (id 1), Hero2 (id 2), Hero3 (id 3), Hero4 (id 4), Hero5 (id 5).", p["about"]["lines"])
        self.assertEqual((p["cards"][0]["tag"] in ("alone", "best", "updated"), p["cards"][0]["token"]), (True, pages.team_token("a.json", 1)))
        self.assertRegex(body, r"<h2[^>]*>Best team</h2>")
        self.assertIn("Best wins most test battles, then wins fastest, then does the most damage.", body)
        with self.app.lock:
            self.assertIsNotNone(pages.stage_doc(self.app, 1))  # the check and its mocks call it with two arguments

    def test_both_keys_draw_that_team_and_the_button_carries_its_file_and_rank(self):
        status, _, body = self.page("?file=c.json&rank=1")
        p = self.props("?file=c.json&rank=1")
        self.assertEqual((status, p["cards"][0]["tag"], p["best_href"]), (200, "same", "/stage/1"))  # the best team, saved by another file too
        self.assertRegex(body, r"<h2[^>]*>Best team</h2>")
        self.assertEqual(self.button(body), ("1", pages.team_token("c.json", 1)))
        self.assertNotIn("data-file", body)
        self.assertIn("file c.json", body)
        self.assertIn("<title>AFK Stage 1, a saved team - Stage browser</title>", body)

    def test_the_header_of_a_file_and_rank_view_is_the_plain_pages_with_no_query(self):
        self.start()
        plain, view = self.props(), self.props("?file=c.json&rank=1")
        self.assertEqual([plain[k] for k in ("heading", "season", "nav")], [view[k] for k in ("heading", "season", "nav")])

    def test_the_team_token_names_one_saved_team_and_stands_alone(self):
        self.start()
        tok = pages.team_token("c.json", 1)
        status, _, body = self.get(f"/stage/1?team={tok}")
        self.assertEqual(status, 200)
        self.assertIn("file c.json", body)
        for bad in ("?team=zzz", f"?team={tok}&file=c.json&rank=1", f"?team={tok}&rank=1"):
            self.assertEqual(self.get(f"/stage/1{bad}")[0], 404, bad)

    def test_a_team_view_draws_its_own_team_even_when_another_team_is_now_the_best(self):
        """The script swaps the numbers from `?team=<token of the replayed team>`: that address must draw that team and
        not the best one, so a replay that loses never puts another team's text under the old board."""
        self.start()
        plain = self.get("/stage/1")[2]
        tok_a, tok_c = pages.team_token("a.json", 1), pages.team_token("c.json", 1)
        self.assertEqual(self.button(plain), ("1", tok_a))
        site, real = self.app.site, self.app.site.stage

        def flipped(stage):
            data = dict(real(stage))
            c = next(c for c in data["candidates"] if c["file"] == "c.json")
            data["best"] = dict(c, match=site.match(c["entry"], c["winner"]), card_order=list(c["winner"]["order"]))
            return data
        site.stage = flipped
        try:
            now_plain = self.get("/stage/1")[2]
            view_a = self.get(f"/stage/1?team={tok_a}")[2]
        finally:
            del site.stage
        self.assertEqual(self.button(now_plain), ("1", tok_c))  # the plain address draws the new best
        self.assertEqual(self.button(view_a), ("1", tok_a))  # the old team's own address still draws the old team
        self.assertIn("file a.json", view_a)
        self.assertNotIn("file c.json", view_a)

    def test_the_replay_script_names_every_verdict_and_refreshes_the_numbers_when_done(self):
        js = (Path(web.__file__).parent.parent / "gamelab" / "web" / "static" / "site.js").read_text(encoding="utf-8")
        for kind in ("same", "differ", "result", "raises", "hash differs"):
            self.assertIn(f'"{kind}":', js)
        for want in ("refresh()", '"#team .facts"', '".stagecard .sub"', '"#teams"'):
            self.assertIn(want, js)
        # the swap reads the replayed team's own address, never the page's own; the job is asked for by the same token
        self.assertIn('path + "?team=" + btn.dataset.team', js)
        self.assertNotIn("window.location.href", js)
        self.assertIn("JSON.stringify({team: btn.dataset.team})", js)
        self.assertIn("Another team is now the best one: ", js)
        self.assertNotIn("It took too long", js)  # the server's one sentence is shown alone, not a second one of the script's own
        self.assertNotIn("same error", js)
        for want in ("b.stored_damage", "b.new_damage", '"Running"', "swap(a, b)", '"#teams [data-drawn]"'):  # S13, S14: short numbers, open folds stay
            self.assertIn(want, js)

    def test_anything_else_is_404(self):
        self.start()
        for q in ("?file=a.json", "?rank=1", "?file=nope.json&rank=1", "?file=a.json&rank=0", "?file=a.json&rank=-1",
                  "?file=a.json&rank=x", "?file=a.json&rank=2", "?file=a.json&rank=1.0", "?file=a.json&rank=%2B1",
                  "?file=c.json&rank=01", "?file=a.json&rank=99999999999999999999"):
            self.assertEqual(self.get(f"/stage/1{q}")[0], 404, q)
        self.assertEqual(self.get("/stage/101?file=a.json&rank=1")[0], 404)  # a stage with no candidates

    def test_a_team_that_cannot_run_again_says_why(self):
        self.start()
        data = self.app.site.stage(1)
        for match, off, want in (({"replay": True}, None, "ready"), ({"replay": False}, "no host", "off"), ({"replay": False, "verdict": "no run"}, None, "unstored"),
                                 ({"replay": False, "verdict": "missing"}, None, "unstored"), ({"replay": False, "verdict": "unmatched"}, None, "differs")):
            best = dict(data["best"], match={**data["best"]["match"], **match})
            with mock.patch.object(self.app.site, "stage", return_value=dict(data, best=best, replay_off=off)):
                self.assertEqual(self.props()["again"], want, match)

    def test_the_result_of_a_run_has_short_numbers(self):
        battles = [{"key": "a", "seed": 1, "kind": "same", "stored": {"result": 1, "damage": 2e13, "battle_secs": 3}, "new": None}]
        got = server.job_doc({"id": "a" * 12, "state": "done", "error": None, "meta": {"stage": 1}, "result": {"engine_digest": "e", "battles": battles}})["battles"][0]
        self.assertEqual((got["stored_damage"], "new_damage" in got), ("20 trillion", False))

    def test_blank_keys_count_as_not_given(self):
        for q in ("?rank=", "?file=&rank="):
            status, _, body = self.page(q)
            self.assertEqual(status, 200, q)
            self.assertRegex(body, r"<h2[^>]*>Best team</h2>", q)
        for q in ("?file=a.json&rank=", "?file=&rank=1"):
            self.assertEqual(self.page(q)[0], 404, q)

    def test_a_repeated_key_takes_its_first_value(self):
        _, _, body = self.page("?file=c.json&file=a.json&rank=1&rank=7")
        self.assertEqual(self.button(body), ("1", pages.team_token("c.json", 1)))

    def test_keys_naming_the_best_team_draw_it_as_the_best(self):
        _, _, body = self.page("?file=a.json&rank=1")
        self.assertRegex(body, r"<h2[^>]*>Best team</h2>")

    def test_saved_teams_table_lists_every_candidate_and_marks_the_drawn_one(self):
        body = self.page("?file=c.json&rank=1")[2]
        a, c = (pages.team_token(f, 1) for f in ("a.json", "c.json"))
        rows = self.props("?file=c.json&rank=1")["teams"]
        self.assertEqual([(r["token"], r["drawn"], r["href"], r["won"], r["of"], r["checked"], r["secs"]) for r in rows],
                         [(a, False, f"/stage/1?team={a}", 2, 2, None, None), (c, True, f"/stage/1?team={c}", 2, 2, None, None)])
        self.assertEqual([h["name"] for h in rows[0]["heroes"]], ["Heroa", "Hero2", "Hero3", "Hero4", "Hero5"])
        table = body[body.index('id="teams"'):body.index('id="enemies"')]
        self.assertNotIn("a.json", table)
        self.assertIn(f'<b data-drawn="{c}">Shown above</b>', table)
        self.assertIn("Seconds a win", table)

    def test_file_names_needing_quoting_and_46_candidates(self):
        self.simple("d e&f.json", team=(1, 2, 3, 4, 7), wins=1)
        self.start()
        links = [t["href"] for t in self.props()["teams"] if not t["drawn"]]
        self.assertEqual(len(links), 2)  # the other two teams; the links hold no file name
        self.assertNotIn("d%20e", "".join(links))
        self.assertEqual(self.get("/stage/1?file=d%20e%26f.json&rank=1")[0], 200)  # the replay API's keys still work
        self.assertEqual([self.get(link)[0] for link in links], [200, 200])
        ranking = [self.win(team=(1, 2, 3, 4, 100 + i), wins=1)[0] for i in range(46)]
        placed = [self.win(team=(1, 2, 3, 4, 100 + i), wins=1)[1] for i in range(46)]
        self.result("many.json", ranking, placed)
        self.assertGreaterEqual(len(self.props()["teams"]), 46)
        self.assertEqual(self.get("/stage/1?file=many.json&rank=46")[0], 200)

    def test_a_candidate_with_no_run_has_no_button_and_a_chip_without_art_is_text(self):
        rank, placed = self.win(team=(1, 2, 3, 4, 8), wins=1)
        self.result("norun.json", [rank], [placed])  # a result file with no run in the history store
        self.start()
        _, _, body = self.get("/stage/1?file=norun.json&rank=1")
        self.assertIn("Not replayable", body)
        self.assertNotIn('id="replay"', body)
        self.assertIn("This team cannot be run again: its test battles were not kept.", body)  # S15: the reason stands where the button would
        self.assertIn('<span class="face"></span>', body)

    def test_rank_over_5000_digits_is_404_not_500(self):
        self.start()
        for q in ("?file=a.json&rank=" + "1" * 5000, "?file=a.json&rank=" + "9" * 10):
            self.assertEqual(self.get(f"/stage/1{q}")[0], 404, q[-12:])

class TeamLevels(Matched):
    """WEB-10 step 5: the level and quality frame of each own hero on the card, from the records the team was played with.
    Invented numbers, hand-built bytes; no roster data."""
    RULE = 4
    BASE = 240
    no_art = False
    TEAM = [["hero", 1, 7], ["hero", 2, 8], ["hero", 3, 1], ["hero", 4, None], ["hero", 5, None]]
    # login at 100: level, season level, quality; a later login at 200 differs for every hero
    OLD = {1: (10, 0, 3), 2: (10, 5, 3), 3: (10, 9, 9), 4: (300, 0, 3), 5: (20, 0, 3)}
    NEW = {1: (50, 0, 3), 2: (60, 0, 3), 3: (70, 0, 3), 4: (80, 0, 3), 5: (90, 0, 3)}

    def start(self):
        return self if getattr(self, "app", None) else super().start()

    @staticmethod
    def rec(tid, level, ep, quality):
        return {"tid": tid, "level": level, "epLevel": ep, "quality": quality, "exclusiveLevel": 0, "skinID": 0,
                "exclusiveActivated": False, "hasGloryWing": False, "gemIDs": []}

    def login_roster(self, data, extra=()):
        out = {t: self.rec(t, *v) for t, v in data.items()}
        out.update({t: self.rec(t, 77, 0, 3) for t in extra})
        return out

    def key(self, logins=None, use_ep=None, put=True):
        logins = logins or [(100, "fold1", self.login_roster(self.OLD)), (200, "fold2", self.login_roster(self.NEW))]
        text = json.dumps(levels.doc(logins, HERO_NUMBERS, {self.RULE: True} if use_ep is None else use_ep))
        if put:
            store.set_meta(self.db, account_levels=text)
            self.db.commit()
        return text

    @staticmethod
    def blob(tid, level, ep, quality):
        return b"".join(wire.f_varint(HERO_NUMBERS[n], v) for n, v in (("tid", tid), ("level", level), ("epLevel", ep),
                                                                         ("quality", quality)))

    def art_on(self, base=None, quality_files=(3,)):
        root = Path(self._tmp.name) / "art"
        for d in ("u", "f", "q"):
            (root / d).mkdir(parents=True, exist_ok=True)
        units = {}
        for t in (55, 56, 1, 2, 3, 4, 5, 9001):
            (root / "u" / f"{t}.png").write_bytes(png_bytes())
            (root / "f" / f"{t}.png").write_bytes(png_bytes())
            units[t] = {"icon": f"u/{t}.png", "faction": f"f/{t}.png"}
        frames = {}
        for q in quality_files:
            (root / "q" / f"{q}.png").write_bytes(png_bytes())
            frames[q] = (f"q/{q}.png", f"q/s{q}.png")
        self.app.art_root = root
        self.app.art = art.load(ArtRoute._memory(art.art_meta(units, {}, frames, self.BASE if base is None else base)))

    def best(self, units=None, inputs=None, blobs=None):
        units = units or self.TEAM
        return {"match": {"units": units, "template": None, "rows": [], "verdict": "no run", "reason": "x",
                          "replay": False, "hero_blobs": blobs}, "file": "x.json",
                "winner": {"artifact": None, "level": None, "order": [u[1] for u in units if u[0] == "hero"], "rank": 1, "wins": 2},
                "entry": {"inputs": inputs if inputs is not None else {}},
                "saved_wins": 2, "seeds": 3, "now": None, "damage": 1.0}

    def card(self, best):
        """The facts of the page with `best` as its best team."""
        self.start()
        if getattr(self.app, "art", None) is None and not self.no_art:
            self.art_on()
        return StageCard.drawn(self, best)

    @staticmethod
    def unit(p, tid):
        return next(u for u in p["cards"][0]["units"] if u["id"] == tid)

    def lvl(self, p, tid):
        return self.unit(p, tid)["level"]

    @staticmethod
    def levels_of(p):
        return [u["level"] for u in p["cards"][0]["units"] if u["level"] is not None]

    def paragraphs(self, p):
        got = p["about"]["levels"]
        return [(got["source"], got["text"])] if got else []

    def test_each_source_draws_its_levels_and_its_one_paragraph(self):
        self.key()
        blobs = [self.blob(t, *self.NEW[t][:1], 0, 3) for t in (1, 2, 3, 4, 5)]
        D = "1970-01-01 00:00 UTC"
        P = "Levels and quality frames: "
        cases = {"battle": (self.best(inputs={"account": {"login_ms": 100}}, blobs=blobs), 50,
                            P + f"the hero records this team was played with, from its stored battles (roster of the login of {D})."),
                 "login": (self.best(inputs={"account": {"login_ms": 100}}), 10,
                           P + f"the roster of the login this team's result file names ({D})."),
                 "captures": (self.best(inputs={"captures": ["/x/fold1/"]}), 10,
                              P + f"the roster of the 1 login in the captures this team's result file lists ({D})."),
                 "newest": (self.best(inputs={"what_if": {"a": 1}}), 50,
                            P + f"the newest login's ({D}), not the levels this team was played at: the team was played with a "
                                "what-if and no stored battle holds its records.")}
        for source, (best, lv1, text) in cases.items():
            html = self.card(best)
            self.assertEqual(self.lvl(html, 1), lv1, source)
            got = self.paragraphs(html)
            self.assertEqual([g[0] for g in got], [source], source)
            self.assertEqual(got[0][1], text, source)
            self.assertEqual(len(self.levels_of(html)), 5, source)

    def test_the_battle_sentence_of_a_what_if_team_says_so(self):
        self.key()
        blobs = [self.blob(t, self.NEW[t][0], 0, 3) for t in (1, 2, 3, 4, 5)]
        P = "Levels and quality frames: the hero records this team was played with, from its stored battles "
        D = "1970-01-01 00:00 UTC"
        plain = self.card(self.best(inputs={"account": {"login_ms": 100}}, blobs=blobs))
        self.assertEqual(self.paragraphs(plain), [("battle", P + f"(roster of the login of {D}).")])
        for inputs, tail in (({"what_if": {"a": 1}, "account": {"login_ms": 100}},
                              f"(a what-if: the roster of the login of {D} with upgrades applied)."),
                             ({"what_if": {"a": 1}}, "(a what-if: a roster with upgrades applied).")):
            got = self.paragraphs(self.card(self.best(inputs=inputs, blobs=blobs)))
            self.assertEqual(got, [("battle", P + tail)], inputs)

    def test_the_captures_sentence_for_several_logins(self):
        self.key([(100, "fold1", self.login_roster(self.OLD)), (200, "fold2", self.login_roster(self.OLD))])
        got = self.paragraphs(self.card(self.best(inputs={"captures": ["/x/fold1", "C:\\y\\fold2\\"]})))
        self.assertEqual(got, [("captures", "Levels and quality frames: the roster of the 2 logins in the captures this team's "
                                            "result file lists, which agree for these heroes (newest 1970-01-01 00:00 UTC).")])

    def test_a_rule_without_season_growth_shows_the_capped_level(self):
        for flag, want in ((True, 245), (False, 10)):
            self.key(use_ep={self.RULE: flag})
            self.assertEqual(self.lvl(self.card(self.best(inputs={"account": {"login_ms": 100}})), 2), want, flag)

    def test_a_level_above_the_base_with_season_level_0_shows_the_base(self):
        self.key()
        self.assertEqual(self.lvl(self.card(self.best(inputs={"account": {"login_ms": 100}})), 4), 240)

    def test_a_quality_with_no_frame_file_shows_the_level_and_no_frame(self):
        self.key()
        self.start()
        self.art_on(quality_files=(3,))  # hero 3's quality 9 has no file
        html = self.card(self.best(inputs={"account": {"login_ms": 100}}))
        self.assertEqual(self.lvl(html, 3), 249)  # level 10 with season level 9 under a rule with season growth
        self.assertEqual((self.unit(html, 3)["frame"], self.unit(html, 1)["frame"]), (None, "/art/frame/3"))

    def test_a_hero_with_no_record_shows_no_level_and_the_others_are_drawn(self):
        old = dict(self.OLD)
        del old[5]
        self.key([(100, "fold1", self.login_roster(old))])
        html = self.card(self.best(inputs={"account": {"login_ms": 100}}))
        self.assertIsNone(self.lvl(html, 5))
        self.assertIsNone(self.unit(html, 5)["frame"])
        self.assertEqual(self.lvl(html, 1), 10)
        self.assertEqual((len(self.levels_of(html)), len(html["cards"][0]["units"])), (4, 5))

    def test_a_pet_or_a_subordinate_never_gets_a_level_or_a_frame(self):
        self.key([(100, "fold1", self.login_roster(self.OLD, extra=(9001,)))])
        units = [["hero", 1, 7], ["sub", 2, 8], ["pet", 9001, 1]]
        with mock.patch.object(stage_cards, "board_units", lambda app, cand, match: (units, None)):
            p = self.card(self.best(units, inputs={"account": {"login_ms": 100}}))
        self.assertEqual([(u["level"], u["frame"]) for u in p["cards"][0]["units"]], [(10, "/art/frame/3"), (None, None), (None, None)])

    def test_no_key_no_art_map_level_base_0_no_blobs_no_store(self):
        best = self.best(inputs={"account": {"login_ms": 100}})
        html = self.card(best)  # no key
        self.assertEqual(self.levels_of(html), [])
        self.assertEqual({u["frame"] for u in html["cards"][0]["units"]}, {None})
        self.assertEqual(self.paragraphs(html), [("none", "No levels: the cache has no login list: run `.venv/bin/python -m tools.web account CAPTURES...`.")])
        self.key()
        self.app.art, self.no_art = None, True  # no art map: nothing to draw, no paragraph
        html = self.card(best)
        self.assertEqual(self.levels_of(html), [])
        self.assertEqual(self.paragraphs(html), [])
        self.no_art = False
        self.art_on(base=0)  # level base 0: frames, no level
        html = self.card(best)
        self.assertEqual(self.levels_of(html), [])
        self.assertEqual(self.unit(html, 1)["frame"], "/art/frame/3")
        self.assertEqual([g[0] for g in self.paragraphs(html)], ["login"])
        self.art_on()
        html = self.card(self.best(inputs={"account": {"login_ms": 100}}, blobs=None))  # no stored blobs: the named login
        self.assertEqual(self.lvl(html, 1), 10)

    def test_a_rule_with_no_season_growth_flag_draws_none_and_says_so(self):
        self.key(use_ep={9: True})
        html = self.card(self.best(inputs={"account": {"login_ms": 100}}))
        self.assertEqual(self.levels_of(html), [])
        self.assertEqual({u["frame"] for u in html["cards"][0]["units"]}, {None})
        self.assertEqual(self.paragraphs(html), [("none", "No levels: the login list has no season-growth flag for attribute rule 4: run `.venv/bin/python -m tools.web account CAPTURES...` again.")])

    def test_the_date_is_unknown_without_a_time(self):
        self.key([(-1, "fold1", self.login_roster(self.OLD))])  # a login list holds integer times; a negative one has no date
        html = self.card(self.best(inputs={"what_if": {"a": 1}}))
        self.assertEqual([g[0] for g in self.paragraphs(html)], ["newest"])
        self.assertIn("newest login's (unknown)", self.paragraphs(html)[0][1])

    def test_the_battle_paragraph_drops_the_date_when_the_file_names_none(self):
        self.key()
        blobs = [self.blob(t, 5, 0, 3) for t in (1, 2, 3, 4, 5)]
        html = self.card(self.best(inputs={}, blobs=blobs))
        self.assertTrue(self.paragraphs(html)[0][1].endswith("from its stored battles."))
        self.assertEqual(self.lvl(html, 1), 5)

    def test_a_stage_with_no_winner_has_no_paragraph(self):
        self.key()
        self.assertEqual(self.paragraphs(self.card(None)), [])

    def two_logins(self):
        """Two saved results of stage 1 with a run each. The history fixture stores a hero record per battle, so both views
        draw the stored battle's records (the fixture's fake heroes: level 10 + the hero id)."""
        for name, ms in (("a.json", 100), ("c.json", 200)):
            rank, placed = self.win()
            doc = {"inputs": {"seed_list": _tr_seeds(), "account": {"login_ms": ms}},
                   "stages": {"1": {"ranking": [rank], "placed": [placed], "artifacts": []}}}
            (self.lineup / name).write_text(json.dumps(doc), encoding="utf-8")
            self.log_run(["--json", f"{self.lineup}/{name}"], self.tasks())
        self.key()
        self.start()
        self.art_on()

    def test_a_team_drawn_with_file_and_rank_is_resolved_from_its_own_entry(self):
        self.two_logins()
        for query, name in (("", "a.json"), ("?file=c.json&rank=1", "c.json")):
            p = self.props(query)
            self.assertEqual((p["cards"][0]["token"], p["again"]), (pages.team_token(name, 1), "ready"))
            self.assertEqual([g[0] for g in self.paragraphs(p)], ["battle"])
            self.assertEqual((self.lvl(p, 1), len(self.levels_of(p))), (11, 5))  # the stored battle's record, not either login's
            self.assertIn("login of 1970-01-01 00:00 UTC", self.paragraphs(p)[0][1])

    def test_two_teams_of_one_stage_from_different_logins_show_different_levels(self):
        self.key()
        one = self.card(self.best(inputs={"account": {"login_ms": 100}}))
        two = self.card(self.best(inputs={"account": {"login_ms": 200}}))
        self.assertEqual((self.lvl(one, 1), self.lvl(two, 1)), (10, 50))
        self.assertEqual([self.paragraphs(one)[0][0], self.paragraphs(two)[0][0]], ["login", "login"])


class PictureView(Matched):
    """WEB-13 step 4: the picture on top, the board at `?view=board`. Made-up card tables, templates and records; the picture
    is drawn by `tools.share_card` on a bare art folder."""
    STAGE_UNITS = (1, 2, 3, 4, 5, 6, 8, 55, 56, 9001)

    def start(self):
        return self if getattr(self, "app", None) else super().start()

    def setUp(self):
        super().setUp()
        self.base = Path(self._tmp.name) / "cards"
        for d in ("art", "web"):
            (self.base / d).mkdir(parents=True)
        self.tables = tables()
        for t in self.STAGE_UNITS:
            self.tables["unit"][str(t)] = {"icon": "u.png", "battle_icon": False, "tag": 1, "sub": []}
        for t, row in self.tables["unit"].items():
            row["camp"] = int(t not in ("55", "56", "9001"))
        self.tables.update(camp_pet={"1": [9001, 0]}, pets_num={"4": 3})
        self.write("card_tables.json", self.tables)
        self.write("card_templates.json", {"version": 1, "templates": {
            "h1": {"hero_slots": [7, 8, 1, 9, 10], "pets": [[9001, 4]], "artifact": [33, 4]}}})
        self.logins()
        self.squares_ = dict(SQUARES, **{"9": [-5, -10], "10": [-4, -10], "4": [-3, -10], "5": [-2, -10], "12": [-1, -10]})
        store.set_meta(self.db, squares=json.dumps(self.squares_))
        self.db.commit()
        p = mock.patch.object(levels, "stored_blobs", return_value=None)  # the fixture's records are not real heroes: the login's
        p.start()
        self.addCleanup(p.stop)
        patience = mock.patch.object(pages, "PICTURE_WAIT", 60)  # a page here waits for its picture, however slow the machine
        patience.start()
        self.addCleanup(patience.stop)

    def write(self, name, doc):
        (self.base / "web" / name).write_text(json.dumps(doc), encoding="utf-8")
        if getattr(self, "app", None):
            self.app.mode_cards.pool.shutdown()
            self.app.mode_cards = None

    def logins(self, season_level=5):
        roster = {t: card_rec(tid=t, epLevel=season_level) for t in (1, 2, 3, 4, 5, 6, 8)}
        store.set_meta(self.db, account_levels=json.dumps(levels.doc([(100, "fold", roster)], HERO_NUMBERS, {4: True})))
        self.db.commit()

    def begin(self):
        self.start()
        self.app.art_root = self.base / "art"
        self.app.card_tables_path = self.base / "web" / "card_tables.json"
        self.app.cards_root = self.base / "share-modes"
        return self

    def page(self, query="", stage=1):
        if not getattr(self, "app", None):
            self.begin()
        status, _, body = self.get(f"/stage/{stage}{query}")
        self.assertEqual(status, 200, query)
        return body

    @staticmethod
    def src(body):
        got = re.findall(r'<img class="card" src="(/stage-card/[0-9a-f]{16}\.webp)"', body)
        return got[0] if len(got) == 1 else None

    @staticmethod
    def open_part(body):
        return body[:body.index('id="about"')]

    def about(self, body):
        return unescape(body[body.index('id="about"'):])

    @staticmethod
    def boards(body):
        return body.count('<svg class="board"')

    @staticmethod
    def links(body):
        """The addresses of the links between the picture and the board, by their words."""
        return {text: unescape(href) for href, text in re.findall(r'<a class="tap" href="([^"]*)">(Show the (?:board|picture))</a>', body)}

    def drawings(self):
        from tools import share_card
        calls, real = [], share_card.draw
        p = mock.patch.object(share_card, "draw", lambda card, path, *a, **k: (calls.append(path), real(card, path, *a, **k))[1])
        p.start()
        self.addCleanup(p.stop)
        return calls

    def test_the_best_team_is_one_webp_picture_drawn_once(self):
        calls = self.drawings()
        body = self.page()
        url = self.src(body)
        self.assertIsNotNone(url)
        self.assertEqual(self.boards(body), 1)  # the board is the page's own, in letters that a phone can show; the picture is in a fold
        self.assertRegex(body, rf'<section class="stagecard formation" data-tag="[a-z]+" data-team="{pages.team_token("a.json", 1)}">')
        self.assertIn('<p class="sub">Won 2 of 2 test battles', body)
        self.assertIn('alt="The formation: Heroa, Hero2, Hero3, Hero4, Hero5"', body)
        self.assertEqual(self.links(body), {"Show the board": "/stage/1?view=board"})
        self.assertNotIn("/share/", body)
        self.assertNotIn("saved no squares", body)
        self.assertIn("Picture: squares from the stored battles; camp pet from the stored battles; hero records from ", self.about(body))
        status, h, data = self.get(url)
        self.assertEqual((status, h["Content-Type"], data[8:12]), (200, "image/webp", b"WEBP"))
        self.assertEqual(self.src(self.page()), url)
        self.assertEqual(len(calls), 1)

    def test_the_board_view_is_todays_card_with_the_link_back(self):
        body = self.page("?view=board")
        self.assertEqual((self.boards(body), self.src(body)), (1, None))
        self.assertEqual(self.links(body), {"Show the picture": "/stage/1"})
        self.assertIn(", board - Stage browser</title>", body)
        self.assertEqual(self.boards(self.page("?view=board&view=x")), 1)  # repeated: the first

    def test_another_view_is_404(self):
        self.begin()
        for q in ("?view=x", "?view=", "?view=&view=board", "?view=Board"):
            self.assertEqual(self.get(f"/stage/1{q}")[0], 404, q)

    def test_the_links_keep_a_named_team(self):
        self.simple("c.json")  # matched like a.json, which stays the best by its name
        token = pages.team_token("c.json", 1)
        for named in (f"team={token}", "file=c.json&rank=1"):
            body = self.page(f"?{named}")
            self.assertIn(f'data-team="{token}"', body)
            self.assertEqual(self.links(body), {"Show the board": f"/stage/1?view=board&team={token}"})
            self.assertEqual(self.links(self.page(f"?{named}&view=board")), {"Show the picture": f"/stage/1?team={token}"})

    def test_without_card_tables_the_page_is_todays_board_and_says_why(self):
        self.start()
        body = self.page()
        self.assertEqual((self.boards(body), self.links(body)), (1, {}))
        for absent in ("/stage-card/", "data-drawing"):
            self.assertNotIn(absent, body)
        self.assertIn("No picture: ", self.about(body))

    def test_the_picture_has_the_boards_levels_and_none_where_the_board_has_none(self):
        from tools import share_card
        cards, real = [], share_card.draw
        p = mock.patch.object(share_card, "draw", lambda card, *a, **k: (cards.append(card), real(card, *a, **k))[1])
        p.start()
        self.addCleanup(p.stop)
        self.page()
        self.level_base()
        shown = [u["level"] for u in self.props("?view=board")["cards"][0]["units"] if u["kind"] == "hero"]
        self.page()
        levels_of = [[u["look"]["level"] for u in c["units"] if u["kind"] == "hero"] for c in cards]
        self.assertEqual(levels_of[0], [None] * 5)  # no art map: the board draws no level
        self.assertEqual((levels_of[-1], len(shown), None in shown), (shown, 5, False))

    def level_base(self):
        """An art map with a level base: without it the board, and so the picture, shows no level."""
        if not getattr(self, "app", None):
            self.begin()
        self.app.art = art.load(ArtRoute._memory(art.art_meta({}, {}, {}, 240)))

    def test_a_change_of_the_team_gives_another_url_and_a_new_check_does_not(self):
        self.level_base()
        first = self.src(self.page())
        self.logins(season_level=9)
        second = self.src(self.page())
        self.app.squares = dict(self.app.squares, **{"7": [0, 0]})
        third = self.src(self.page())
        self.assertEqual(len({first, second, third, None}), 4, (first, second, third))
        result = lambda: {k: self.props()["cards"][0][k] for k in ("won", "of", "checked")}  # noqa: E731
        before = result()
        with self.app.lock:
            best = self.app.site.stage(1)["best"]
        self.report("r.json", 1, "a.json", {k: best["winner"][k] for k in ("order", "slots", "artifact", "level")}, "kept", 2,
                    engine="e" * 16, pack="p")
        self.app.site.invalidate()
        body = self.page()
        self.assertEqual(self.src(body), third)
        self.assertEqual(result(), {**before, "checked": 2})

    def test_another_artifact_level_gives_another_url(self):
        self.template_file()
        first = self.src(self.page("?file=t.json&rank=1"))
        self.write("card_templates.json", {"version": 1, "templates": {
            "h1": {"hero_slots": [7, 8, 1, 9, 10], "pets": [[9001, 4]], "artifact": [33, 5]}}})
        second = self.src(self.page("?file=t.json&rank=1"))
        self.assertEqual(len({first, second, None}), 3, (first, second))

    def template_file(self, name="t.json", team=(1, 2, 3, 4, 8), **kw):
        rank, placed = self.win(team=team, **kw)
        self.result(name, [rank], [placed])  # no run: its squares are its own `slots`, else the template's
        doc = json.loads((self.lineup / name).read_text(encoding="utf-8"))
        doc["inputs"]["template_hash"] = "h1"
        (self.lineup / name).write_text(json.dumps(doc), encoding="utf-8")

    def test_a_template_team_says_so_and_names_the_templates_artifact(self):
        self.template_file()
        body = self.page("?file=t.json&rank=1")
        self.assertIsNotNone(self.src(body))
        self.assertIn("This result saved no squares: in the picture the team stands on the formation the search started from.", body)
        said = "level 4, from the formation the search started from. The result does not say its own."
        self.assertIn(f"An artifact without a name yet, {said}", body)
        self.db.execute("INSERT INTO names VALUES ('artifact', 33, 'Orb', 'en', 'o33')")
        self.db.commit()
        self.assertIn(f"Orb, {said}", self.page("?file=t.json&rank=1"))
        (self.base / "web" / "card_templates.json").unlink()
        body = self.page("?file=t.json&rank=1")
        self.assertEqual((self.boards(body), self.src(body)), (1, None))
        self.assertIn("No picture: run .venv/bin/python -m tools.web build --part stages.", self.about(body))
        self.assertIn("Artifact not recorded", body)

    def test_a_drawing_that_takes_too_long_shows_the_board_and_then_the_picture(self):
        from tools import share_card
        release, real = threading.Event(), share_card.draw
        held = mock.patch.object(share_card, "draw", lambda *a, **k: (release.wait(60), real(*a, **k))[1])
        held.start()
        self.addCleanup(held.stop)
        self.addCleanup(release.set)
        with mock.patch.object(pages, "PICTURE_WAIT", 0.01):
            body = self.page()
            self.assertEqual((self.boards(body), self.src(body), self.links(body)), (1, None, {}))
            self.assertIn('data-drawing="1"', body)
            self.assertEqual(self.live(body)[0], 2)
            self.assertNotIn('data-drawing="1"', self.page("?view=board"))
        release.set()
        with mock.patch.object(pages, "PICTURE_WAIT", 60):
            self.assertIsNotNone(self.src(self.page()))

    def test_names_are_escaped_and_no_id_or_file_name_is_in_the_open_page(self):
        self.db.execute("UPDATE names SET name=? WHERE kind='unit' AND id=1", (XSS,))
        self.db.execute("UPDATE names SET status='miss' WHERE kind='unit' AND id=2")
        self.db.commit()
        body = self.page()
        self.assertNotIn(XSS, body)
        self.assertIn("<script>alert(1)</script>, an unnamed unit, Hero3, Hero4, Hero5", unescape(re.search(r'alt="The formation: ([^"]*)"', body).group(1)))
        card = re.search(r'<section class="stagecard.*?</section>', body).group(0)
        self.assertNotRegex(unescape(re.sub(r"<[^>]*>", " ", card)), r"\(id [0-9]|\.json")
        self.assertNotIn("a.json", card)

    def test_a_hero_without_a_page_is_a_span_and_the_order_is_the_placed_one(self):
        self.db.execute("DELETE FROM heroes WHERE id=2")
        self.db.commit()
        self.page()
        self.assertEqual([(u["name"], u["href"]) for u in self.props()["cards"][0]["units"][:3]],
                         [("Heroa", "/hero/1"), ("Hero2", None), ("Hero3", "/hero/3")])

    def test_two_teams_of_the_same_heroes_have_their_own_pictures(self):
        self.template_file("c.json", (1, 2, 3, 4, 5), slots=[10, 9, 1, 8, 7])  # the best team's heroes on other squares
        a, c = (self.src(self.page(f"?team={pages.team_token(f, 1)}")) for f in ("a.json", "c.json"))
        self.assertEqual(len({a, c, None}), 3, (a, c))

    @staticmethod
    def live(body):
        """(data-refresh, the text inside `#live`, the text outside it)."""
        start, end = body.index('<main id="live" data-refresh="'), body.index("</main>")
        inside = body[start:end]
        return int(inside.split('"')[3]), inside, body[:start] + body[end:]

    def test_an_unchanged_page_renders_the_same_bytes(self):
        self.template_file()
        for path in ((1, ""), (1, "?file=t.json&rank=1"), (101, ""), (1, f"?team={pages.team_token('a.json', 1)}")):
            self.assertEqual(self.page(path[1], path[0]), self.page(path[1], path[0]), path)

    def test_the_live_area_holds_the_cards_and_panels_and_the_scripts_follow_it(self):
        for path in ((1, ""), (1, "?view=board"), (101, "")):
            body = self.page(path[1], path[0])
            refresh, inside, outside = self.live(body)
            self.assertEqual((refresh, body.count('id="live"')), (30, 1), path)
            self.assertIn('class="stagecard', inside)
            self.assertIn('id="about"', inside)
            self.assertNotIn("<script", inside)
            self.assertNotIn("<nav", inside)
            self.assertIn('</main><script src="/static/live.js" defer=""></script><script src="/static/stage.js" defer=""></script>'
                          '<script src="/static/site.js" defer=""></script>', body)

    def test_a_new_result_file_changes_only_the_live_area(self):
        before = self.live(self.page())
        self.simple("c.json")
        self.app.site.invalidate()
        after = self.live(self.page())
        self.assertNotEqual(before[1], after[1])
        self.assertEqual(before[2], after[2])

    def test_every_fold_in_the_live_area_has_its_own_key(self):
        self.begin()
        data = self.app.site.stage(1)
        row = {"seed": 1, "result": 1, "damage": 1, "battle_secs": 1}
        best = dict(data["best"], match=dict(data["best"]["match"], rows=[dict(row, seed=i) for i in range(7)]))
        with mock.patch.object(self.app.site, "stage", return_value=dict(data, best=best)):
            body = self.page()
        folds = re.findall(r"<details\b[^>]*>", self.live(body)[1])
        keys = [m.group(1) for f in folds for m in [re.search(r' data-key="([^"]+)"', f)] if m]
        self.assertEqual(len(keys), len(folds), folds)
        self.assertEqual(len(set(keys)), len(keys), keys)
        self.assertLessEqual({"teams", "enemies", "results", "about", "battles", "foe-A", "foe-B"}, set(keys))

    def card(self):
        self.begin()
        best = self.app.site.stage(1)["best"]
        return stage_cards.card_for(self.app, 1, best, best["match"], "x")[0]

    def test_two_drawers_on_one_folder_share_no_temporary_name(self):
        card, used, real = self.card(), [], os.replace

        def replace(src, dst):
            used.append(Path(src).name)
            real(src, dst)
        with mock.patch.object(os, "replace", replace):
            for _ in range(2):  # two makers, as two servers on one folder have
                state, url = mode_cards.stage_picture(self.app, card, "1|a", 60)
                self.assertEqual(state, "ready", url)
                (self.app.cards_root / "_stage" / url.rsplit("/", 1)[1]).unlink()
                (self.app.cards_root / "_stage" / "_index.json").unlink()
                self.app.mode_cards.pool.shutdown()
                self.app.mode_cards = None
        self.assertEqual(len(used), 6, used)  # the PNG, the WebP and the index, twice
        self.assertEqual(len(set(used)), 6, used)
        for name in used:
            self.assertEqual(self.get(f"/stage-card/{name}")[0], 404, name)
        left = self.app.cards_root / "_stage" / used[1]
        left.write_bytes(b"left over")
        self.assertEqual(self.get(f"/stage-card/{left.name}")[0], 404)

    def test_a_picture_another_team_still_holds_is_kept(self):
        card = self.card()
        other = dict(card, title="y")
        draw = lambda c, ident: self.app.cards_root / "_stage" / mode_cards.stage_picture(self.app, c, ident, 60)[1].rsplit("/", 1)[1]  # noqa: E731
        first = draw(card, "1|a")
        self.assertEqual(draw(card, "1|b"), first)
        draw(other, "1|a")
        self.assertTrue(first.is_file())
        draw(other, "1|b")
        self.assertFalse(first.is_file())

    def test_the_board_view_queues_the_picture_without_waiting_and_links_it(self):
        from tools import share_card
        release, real = threading.Event(), share_card.draw
        held = mock.patch.object(share_card, "draw", lambda *a, **k: (release.wait(60), real(*a, **k))[1])
        held.start()
        self.addCleanup(held.stop)
        self.addCleanup(release.set)
        waits, shown = [], stage_cards.shown
        with mock.patch.object(stage_cards, "shown", lambda *a: (waits.append(a[-1]), shown(*a))[1]):
            body = self.page("?view=board")
        self.assertEqual(waits, [0])
        self.assertEqual(self.links(body), {"Show the picture": "/stage/1"})
        self.assertNotIn("data-drawing", body)


def _tr_seeds():
    from tests import test_recheck
    return test_recheck.SEEDS


class SecondCard(PictureView):
    """WEB-13 step 10: the other search's team under the best, and the dates on the page. `a.json` is the best by its name;
    `c.json` holds the same heroes on other squares (no run of its own unless dated)."""
    DAY, NEXT = 1_700_000_000, 1_700_100_000  # 14 and 16 November 2023

    def saved(self, name="c.json", team=(1, 2, 3, 4, 5), at=None, **kw):
        kw.setdefault("slots", [10, 9, 1, 8, 7])
        self.template_file(name, team, **kw)
        if at is not None:
            self.date(name, at, team)

    def date(self, name, at, team=(1, 2, 3, 4, 5)):
        """A run that links `name`, started at `at` (`a.json` has one already)."""
        if name != "a.json":
            self.log_run(["--json", f"{self.lineup}/{name}"], self.tasks(heroes=team))
        with contextlib.closing(sqlite3.connect(self.hist / "battles.db")) as db, db:
            got = db.execute("SELECT run_id, argv FROM runs").fetchall()
            db.executemany("UPDATE runs SET started_at = ? WHERE run_id = ?",
                           [(at, r) for r, argv in got if argv.endswith(name + '"]')])

    def cards(self, body):
        return re.findall(r'<section class="stagecard[^"]*".*?</section>', body, re.S)

    def tags(self, body):
        """(what a card is, the day it was searched) of each card. The page's words for it are in Stage.jsx."""
        return [(c["tag"], c["searched"]) for c in self.props(self.query)["cards"]]

    def page(self, query="", stage=1):
        self.query = query
        return super().page(query, stage)

    def one_search(self, body):
        self.assertEqual((len(self.cards(body)), self.tags(body)), (1, [("alone", None)]))

    def second(self, body):
        first, second = self.cards(body)
        self.assertRegex(second, 'data-tag="(earlier|later)"')
        return second

    @staticmethod
    def img(part):
        return re.search(r'<img class="card" src="([^"]*)"', part).group(1)

    def test_one_search_has_no_tag_and_one_card(self):
        self.one_search(self.page())
        self.assertRegex(self.props()["results"][0]["searched"], r"^[0-9]+ [A-Z][a-z]{2} [0-9]{4}$")

    def test_a_team_of_a_search_in_part_says_how_many_teams_it_played(self):
        self.assertNotIn("teams played", self.page())
        path = self.lineup / "a.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        for s in doc["stages"].values():
            s["searched"] = {"played": 25, "of": 56, "order": "speed ab", "budget": 25, "audit": False}
        path.write_text(json.dumps(doc), encoding="utf-8")
        for view in ("", "?view=board"):
            card = self.cards(self.page(view))[0]
            self.assertIn("test battles, in a search with 25 of 56 teams played", card)
        body = self.page()
        panel = re.search(r'<section class="again" id="team">.*?</section>', body, re.S).group(0)
        self.assertIn("From a search with 25 of 56 teams played.", panel)
        rows = re.findall(r"<tr.*?</tr>", re.search(r'<details[^>]* id="teams".*?</details>', body, re.S).group(0), re.S)[1:]  # without the head
        self.assertTrue(rows and all("25 of 56 teams played" in r for r in rows), rows)

    def search(self, name, *argv, battle):
        """A file of `tools.lineup` itself on its tests' fakes, for stage 100, which has no other search."""
        fakes = _lb.Base()
        fakes.setUp()
        self.addCleanup(fakes.doCleanups)
        fakes.learn_from(2, 3, 4)
        doc = fakes.play(100, *argv, battle=battle)[2]
        (self.lineup / name).write_text(json.dumps(doc), encoding="utf-8")
        return doc

    IN_PART = (*_lb.Budget.ON, "--search-further", "off")

    def test_a_search_in_part_without_a_winner_says_how_many_teams_were_played(self):
        seeds = []

        def once(lua, msg, ults=None):  # a team with heroes 7 and 8 wins on the first seed only
            seeds.append(msg["data"]["seed"])
            return (_lb.first if seeds[-1] == seeds[0] else _lb.lost)(lua, msg, ults)
        for battle, won in ((_lb.lost, 0), (once, 1)):
            doc = self.search("part.json", *self.IN_PART, battle=battle)
            self.assertEqual((doc["stages"], list(doc["partial"])), ({}, ["100"]))
            self.assertEqual(max(r["wins"] for r in doc["partial"]["100"]["ranking"]), won)
            body = self.page(stage=100)
            self.assertIn("Searched in part: 25 of 56 teams played. No team that wins every test battle was found among them.", self.cards(body)[0])
            self.assertNotIn("Not searched yet", body)
            self.assertIn("No complete search of this stage is saved.", body.split('id="results"')[1])
        self.assertIn("Not searched yet.", self.page(stage=101))

    def test_a_later_complete_search_counts_and_not_the_one_in_part(self):
        self.search("part.json", *self.IN_PART, battle=_lb.lost)
        self.assertIn("25 of 56 teams played", self.page(stage=100))
        self.search("whole.json", battle=_lb.lost)
        body = self.page(stage=100)
        self.assertIn("Searched, and no team wins a test battle yet.", self.cards(body)[0])
        self.assertNotIn("teams played", body)
        self.assertNotIn("No complete search", body)

    def test_an_earlier_dated_search(self):
        self.date("a.json", self.NEXT)
        self.saved(at=self.DAY)
        body = self.page()
        token = pages.team_token("c.json", 1)
        self.assertEqual(self.tags(body), [("updated", "16 Nov 2023"), ("earlier", "14 Nov 2023")])
        first, second = self.cards(body)
        self.assertIn(">Best team</h2>", first)
        self.assertIn("Searched on 16 Nov 2023.", first)
        self.assertIn(">Earlier formation</h2>", second)
        self.assertIn(f'data-team="{token}"', second)
        self.assertIn(f'Searched on 14 Nov 2023. <a class="go" href="/stage/1?team={token}">Show this team alone</a>', second.replace("<!-- -->", ""))
        self.assertEqual(self.links(second), {"Show the board": f"/stage/1?view=board&team={token}"})

    def test_an_earlier_undated_search(self):
        self.saved()
        body = self.page()
        self.assertEqual(self.tags(body)[1], ("earlier", None))
        self.assertIn("Saved before searches had a date.", self.second(body))
        self.assertIn("Before searches had a date", body[body.index('id="results"'):])

    def test_a_later_search_under_a_dated_and_an_undated_best(self):
        self.date("a.json", self.DAY)
        self.saved(at=self.NEXT)
        body = self.page()
        self.assertEqual(self.tags(body), [("best", "14 Nov 2023"), ("later", "16 Nov 2023")])
        self.assertIn("Not better than the team above.", self.second(body))
        self.date("a.json", 0)
        self.app.site.invalidate()
        self.app.site._runs.clear()
        self.assertEqual(self.tags(self.page())[0], ("best", None))

    def test_two_searches_of_one_day_give_the_time_in_utc_too(self):
        # DAY is 14 Nov 2023, 22:13 UTC
        self.date("a.json", self.DAY + 3600)
        self.saved(at=self.DAY)
        self.assertEqual(self.tags(self.page()), [("updated", "14 Nov 2023, 23:13 UTC"), ("earlier", "14 Nov 2023, 22:13 UTC")])
        self.date("a.json", self.DAY - 3600)
        self.app.site.invalidate()
        self.app.site._runs.clear()
        self.assertEqual(self.tags(self.page()), [("best", "14 Nov 2023, 21:13 UTC"), ("later", "14 Nov 2023, 22:13 UTC")])

    def test_the_day_is_the_utc_one(self):
        self.date("a.json", self.DAY + 7200)  # 15 Nov 2023 00:13 UTC: another day than DAY, two hours later
        self.saved(at=self.DAY)
        self.assertEqual(self.tags(self.page()), [("updated", "15 Nov 2023"), ("earlier", "14 Nov 2023")])

    def test_the_same_team_in_both_files_is_one_card(self):
        self.template_file("c.json", (1, 2, 3, 4, 5))
        self.date("a.json", self.NEXT)
        self.one_search(self.page())

    def test_a_named_view_has_one_card_and_says_when_it_is_not_the_best(self):
        self.saved()
        saved = [("saved", None)]
        for query in (f"?team={pages.team_token('c.json', 1)}", "?file=c.json&rank=1",
                      f"?team={pages.team_token('c.json', 1)}&view=board"):
            body = self.page(query)
            self.assertEqual((len(self.cards(body)), self.tags(body)), (1, saved), query)
            self.assertIn('Not the best one. <a class="go" href="/stage/1">Show the best team</a>', body)
        body = self.page(f"?team={pages.team_token('a.json', 1)}")  # the best team by name: its own tag, no second card
        self.assertEqual((len(self.cards(body)), self.tags(body)), (1, [("updated", self.today())]))

    def today(self):
        with contextlib.closing(sqlite3.connect(self.hist / "battles.db")) as db:
            d = datetime.datetime.fromtimestamp(db.execute("SELECT MAX(started_at) FROM runs").fetchone()[0],
                                                datetime.timezone.utc)
        return f"{d.day} {pages.MONTHS[d.month - 1]} {d.year}"

    def test_a_named_view_of_the_best_team_saved_by_another_file_has_no_tag(self):
        self.template_file("c.json", (1, 2, 3, 4, 5))
        body = self.page(f"?team={pages.team_token('c.json', 1)}")
        self.assertEqual((len(self.cards(body)), self.tags(body)), (1, [("same", None)]))

    def test_the_board_view_has_one_board_and_no_second_card(self):
        self.saved()
        body = self.page("?view=board")
        self.assertEqual((len(self.cards(body)), self.boards(body)), (1, 1))

    def test_the_second_picture_is_the_one_of_that_teams_own_view_with_its_own_levels(self):
        self.level_base()
        self.saved()
        doc = json.loads((self.lineup / "c.json").read_text(encoding="utf-8"))
        doc["inputs"]["account"] = {"login_ms": 100}  # the older login; a.json names none, so it gets the newest
        (self.lineup / "c.json").write_text(json.dumps(doc), encoding="utf-8")
        roster = lambda lv: {t: card_rec(tid=t, level=lv, epLevel=0) for t in (1, 2, 3, 4, 5, 6, 8)}
        store.set_meta(self.db, account_levels=json.dumps(
            levels.doc([(100, "fold", roster(30)), (200, "other", roster(90))], HERO_NUMBERS, {4: True})))
        self.db.commit()
        body = self.page()
        url = self.img(self.second(body))
        own = self.page(f"?team={pages.team_token('c.json', 1)}")
        self.assertEqual(url, self.src(own))
        self.assertNotEqual(url, self.img(self.cards(body)[0]))
        drawn = lambda *q: [u["level"] for u in self.props("&".join(("?view=board", *q)))["cards"][0]["units"]]  # noqa: E731
        self.assertNotEqual(drawn(), drawn(f"team={pages.team_token('c.json', 1)}"))

    def test_a_second_picture_not_ready_is_its_board_and_the_page_looks_again(self):
        from tools import share_card
        self.saved()
        self.page(f"?team={pages.team_token('a.json', 1)}")  # the best team's picture is drawn
        release, real = threading.Event(), share_card.draw
        held = mock.patch.object(share_card, "draw", lambda *a, **k: (release.wait(60), real(*a, **k))[1])
        held.start()
        self.addCleanup(held.stop)
        self.addCleanup(release.set)
        with mock.patch.object(pages, "PICTURE_WAIT", 0.01):
            body = self.page()
        first, second = self.cards(body)
        self.assertIsNotNone(self.src(first))
        self.assertIn('data-tag="earlier"', second)
        self.assertEqual(self.boards(second), 1)
        self.assertIn('data-drawing="1"', body)
        self.assertEqual(self.live(body)[0], 2)
        release.set()
        with mock.patch.object(pages, "PICTURE_WAIT", 60):
            self.assertIsNotNone(self.src(self.second(self.page())))

    def test_the_two_pictures_share_one_wait(self):
        from tools import share_card
        self.saved()
        self.begin()
        release, real = threading.Event(), share_card.draw
        held = mock.patch.object(share_card, "draw", lambda *a, **k: (release.wait(60), real(*a, **k))[1])
        held.start()
        self.addCleanup(held.stop)
        self.addCleanup(release.set)
        waits, picture = [], mode_cards.stage_picture
        spy = mock.patch.object(mode_cards, "stage_picture",
                                lambda app, card, ident, wait=0: (waits.append(wait), picture(app, card, ident, wait))[1])
        with spy, mock.patch.object(pages, "PICTURE_WAIT", 0.01):
            self.page()
            self.assertEqual(waits, [0.01, 0])  # the first is still being drawn: the second does not wait
            waits.clear()
            self.page("?view=board")
            self.assertEqual(waits, [0])
        release.set()
        waits.clear()
        with spy, mock.patch.object(pages, "PICTURE_WAIT", 60):
            self.page()
        self.assertEqual((len(waits), waits[0]), (2, 60))
        self.assertLess(waits[1], 60)  # what the first left
        self.assertGreater(waits[1], 0)

    def test_a_second_picture_that_cannot_be_made_is_its_board_and_the_reason_is_in_about(self):
        self.saved()
        (self.base / "web" / "card_templates.json").unlink()  # c.json is not matched: its card needs the templates
        body = self.page()
        self.assertEqual(self.boards(self.cards(body)[1]), 1)
        self.assertIn("No picture of the other formation: ", self.about(body))
        self.assertNotIn('data-drawing="1"', body)

    def test_a_file_name_with_markup_is_only_in_about(self):
        self.saved("<i>x&.json")
        body = self.page()
        self.second(body)
        self.assertNotIn("<i>x", body)
        self.assertNotIn("<i>x", unescape(self.open_part(body)))
        self.assertIn("<i>x&.json", self.about(body))

    def test_two_renders_are_the_same_bytes_and_the_script_finds_the_best_card_first(self):
        self.saved()
        self.page()
        body = self.page()
        self.assertEqual(self.page(), body)
        first = self.cards(body)[0]
        self.assertIn(f'data-team="{pages.team_token("a.json", 1)}"', first)
        self.assertEqual(body.index('<p class="sub">'), body.index(first) + first.index('<p class="sub">'))


for _n in dir(PictureView):  # the second card's tests use PictureView's helpers, not its tests
    if _n.startswith("test") and _n not in vars(SecondCard):
        setattr(SecondCard, _n, None)


class PicRoute(_hp.Base):
    """GET /pic/<key> (WEB-6) on the hero-pages seed: `Pic` -> `p/q.png`, `Alpha` -> `a/b.png`."""

    def setUp(self):
        super().setUp()
        self.art = Path(self.tmp.name) / "art"
        self.art.mkdir()
        self.app.art_root = self.art

    def put(self, rel, data=None):
        f = self.art / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(png_bytes() if data is None else data)
        return f

    def raw(self, path, method="GET", host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", host or f"127.0.0.1:{self.srv.server_port}")
        c.endheaders()
        r = c.getresponse()
        out = (r.status, dict(r.getheaders()), r.read())
        c.close()
        return out

    def set_pic(self, key, pic):
        with self.db:
            self.db.execute("UPDATE glossary SET json=? WHERE key=?",
                            (json.dumps({"kind": "picture", "table": None, "pic": pic, "en": "", "status": "empty"}), key))
        self.app.glossary_cache = None

    def test_valid_file_is_served_as_png_with_its_bytes(self):
        data = png_bytes(7, 3)
        self.put("p/q.png", data)
        status, h, body = self.raw("/pic/Pic")
        self.assertEqual((status, h["Content-Type"], body), (200, "image/png", data))
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")

    def test_bad_keys_unknown_keys_and_no_pic_are_404(self):
        self.put("p/q.png")
        for key in ("a.b", "a%2Fb", "x" * 65, "Nope", "ATK", "%2e%2e"):  # ATK is a tip row with no picture
            self.assertEqual(self.raw(f"/pic/{key}")[0], 404, key)

    def test_stored_path_must_end_png_in_any_case_and_exist(self):
        self.put("p/q.jpg")
        self.set_pic("Pic", "P/Q.jpg")
        self.assertEqual(self.raw("/pic/Pic")[0], 404)
        self.set_pic("Pic", "P/Missing.PNG")
        self.assertEqual(self.raw("/pic/Pic")[0], 404)

    def test_mixed_case_stored_path_finds_the_lower_case_file(self):
        self.put("p/q.png")
        self.set_pic("Pic", "P/Q.PNG")
        self.assertEqual(self.raw("/pic/Pic")[0], 200)

    def test_file_without_signature_or_over_4_mib_is_404(self):
        self.put("p/q.png", b"GIF89a" + b"\x00" * 40)
        self.assertEqual(self.raw("/pic/Pic")[0], 404)
        self.put("p/q.png", png_bytes() + b"\x00" * server.MAX_PIC)
        self.assertEqual(self.raw("/pic/Pic")[0], 404)

    def test_path_leaving_the_root_and_symlink_out_are_404(self):
        outside = Path(self.tmp.name) / "outside.png"
        outside.write_bytes(png_bytes())
        self.set_pic("Pic", "../outside.png")
        self.assertEqual(self.raw("/pic/Pic")[0], 404)
        self.set_pic("Pic", "p/q.png")
        (self.art / "p").mkdir()
        try:
            (self.art / "p" / "q.png").symlink_to(outside)
        except OSError:
            self.skipTest("no symlinks")
        self.assertEqual(self.raw("/pic/Pic")[0], 404)

    def test_no_art_root_or_missing_folder_is_404(self):
        self.put("p/q.png")
        self.app.art_root = None
        self.assertEqual(self.raw("/pic/Pic")[0], 404)
        self.app.art_root = Path(self.tmp.name) / "gone"
        self.assertEqual(self.raw("/pic/Pic")[0], 404)

    def test_a_key_that_is_only_a_lore_link_row_is_served(self):
        self.put("l/only.png")
        with self.db:
            self.db.execute("INSERT INTO lore_docs VALUES ('link', 'LoreOnly', '', 0, ?)", (json.dumps(
                {"kind": "picture", "table": None, "pic": "L/Only.png", "en": "", "status": "empty"}),))
        self.assertEqual(self.raw("/pic/LoreOnly")[0], 200)

    def test_a_wrong_host_is_403(self):
        self.put("p/q.png")
        self.assertEqual(self.raw("/pic/Pic", host="evil.example:80")[0], 403)
        self.assertEqual(self.raw("/pic/Pic", host=f"127.0.0.1:{self.srv.server_port + 1}")[0], 403)

    def test_garbage_oversize_and_short_files_are_404_and_refused(self):
        for data in (b"\x00" * 100, png_bytes() + b"\x00" * server.MAX_PIC, b"\x89PNG\r\n\x1a\n",
                     b"\x89PNG\r\n\x1a\n" + b"\x00" * 20):  # the last two: signature but no IHDR / too short
            self.put("p/q.png", data)
            self.assertEqual(self.raw("/pic/Pic")[0], 404, len(data))
            self.assertEqual(server.pic_state(self.app, "Pic"), ("refused", None))
        (self.art / "p" / "q.png").unlink()
        self.assertEqual(server.pic_state(self.app, "Pic"), ("missing", None))

    def test_head_sends_headers_only(self):
        data = png_bytes()
        self.put("p/q.png", data)
        status, h, body = self.raw("/pic/Pic", "HEAD")
        self.assertEqual((status, body, h["Content-Length"]), (200, b"", str(len(data))))


def art_map(units=None, fairies=None, frames=None):
    return art.art_meta(units or {}, fairies or {}, frames or {}, 0)


class ArtRoute(_hp.Base):
    """GET and HEAD /art/<kind>/<id> (WEB-9 step 4): ids 5 (unit, faction), 7 (fairy) and 1 (frame, strip); invented paths."""
    put, raw = PicRoute.put, PicRoute.raw
    MAP = dict(units={5: {"icon": "u/Five.png", "faction": "f/five.png"}, 6: {"icon": "u/missing.png"}},
               fairies={7: "o/orb.png"}, frames={1: ("q/bg.png", "q/strip.png")})

    def setUp(self):
        super().setUp()
        self.art = Path(self.tmp.name) / "art"
        self.art.mkdir()
        self.app.art_root = self.art
        self.app.art = art.load(self._memory(art_map(**self.MAP)))
        self.data = png_bytes(5, 4)
        for rel in ("u/five.png", "f/five.png", "o/orb.png", "q/bg.png", "q/strip.png"):
            self.put(rel, self.data)

    @staticmethod
    def _memory(value):
        import sqlite3
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO meta VALUES ('art', ?)", (value,))
        return db

    def test_every_kind_is_served_as_png_with_its_bytes(self):
        for path in ("/art/unit/5", "/art/faction/5", "/art/fairy/7", "/art/frame/1", "/art/strip/1"):
            status, h, body = self.raw(path)
            self.assertEqual((status, h["Content-Type"], body), (200, "image/png", self.data), path)
            self.assertEqual(h["X-Content-Type-Options"], "nosniff")

    def test_the_scenery_is_served_from_its_own_folder_only(self):
        self.put("scene/plain.webp", b"RIFFxxxxWEBP")
        self.put("u/other.webp", b"x")
        os.symlink(self.art / "u" / "other.webp", self.art / "scene" / "out.webp")
        status, h, body = self.raw("/art/scene/plain.webp")
        self.assertEqual((status, h["Content-Type"], h["Cache-Control"], body), (200, "image/webp", "private, max-age=86400", b"RIFFxxxxWEBP"))
        for path in ("/art/scene/none.webp", "/art/scene/out.webp", "/art/scene/plain", "/art/scene/plain.png", "/art/scene/Plain.webp",
                     "/art/scene/../u/other.webp", "/art/scene/..%2fu%2fother.webp", "/art/scene/"):
            self.assertEqual(self.raw(path)[0], 404, path)
        self.app.art_root = None
        self.assertEqual(self.raw("/art/scene/plain.webp")[0], 404)

    def test_bad_paths_unknown_ids_and_unknown_kinds_are_404(self):
        for path in ("/art/unit/abc", "/art/unit/", "/art/unit", "/art/unit/1/2", "/art/x/1", "/art/unit/-1", "/art/unit/%31",
                     "/art/unit/5%2f", "/art/unit/5.png", "/art/unit/1234567890", "/art/unit/9", "/art/fairy/5", "/art/job/5"):
            self.assertEqual(self.raw(path)[0], 404, path)

    def test_head_sends_headers_only_and_a_missing_file_is_404(self):
        status, h, body = self.raw("/art/unit/5", "HEAD")
        self.assertEqual((status, body, h["Content-Length"], h["Content-Type"]), (200, b"", str(len(self.data)), "image/png"))
        self.assertEqual(self.raw("/art/unit/6", "HEAD")[0], 404)  # mapped, no file
        self.assertEqual(self.raw("/art/unit/%31", "HEAD")[0], 404)

    def test_no_art_key_no_art_root_and_a_missing_folder_are_404(self):
        self.app.art = None
        self.assertEqual(self.raw("/art/unit/5")[0], 404)
        self.app.art = art.load(self._memory(art_map(**self.MAP)))
        self.app.art_root = None
        self.assertEqual(self.raw("/art/unit/5")[0], 404)
        self.app.art_root = Path(self.tmp.name) / "gone"
        self.assertEqual(self.raw("/art/unit/5")[0], 404)

    def test_a_stored_path_that_is_not_safe_is_404(self):
        self.app.art = {"version": art.VERSION, "unit": {"5": "../outside.png", "6": "u/Five.jpg", "7": "/etc/x.png"}}
        outside = Path(self.tmp.name) / "outside.png"
        outside.write_bytes(self.data)
        for i in (5, 6, 7):
            self.assertEqual(self.raw(f"/art/unit/{i}")[0], 404, i)

    def test_files_the_pic_route_refuses_are_refused_here_too(self):
        for data in (b"\x00" * 100, png_bytes() + b"\x00" * server.MAX_PIC, b"\x89PNG\r\n\x1a\n",
                     b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + b"XXXX" + b"\x00" * 20, self.data[:23]):
            self.put("u/five.png", data)
            self.assertEqual(self.raw("/art/unit/5")[0], 404, len(data))
        (self.art / "u" / "five.png").unlink()
        self.assertEqual(self.raw("/art/unit/5")[0], 404)

    def test_a_symlink_out_of_the_root_is_404(self):
        outside = Path(self.tmp.name) / "outside.png"
        outside.write_bytes(self.data)
        (self.art / "u" / "five.png").unlink()
        try:
            (self.art / "u" / "five.png").symlink_to(outside)
            (self.art / "d").symlink_to(self.art.parent, target_is_directory=True)
        except OSError:
            self.skipTest("no symlinks")
        self.assertEqual(self.raw("/art/unit/5")[0], 404)
        self.app.art = art.load(self._memory(art_map(units={5: {"icon": "d/outside.png"}})))
        self.assertEqual(self.raw("/art/unit/5")[0], 404)

    def test_a_wrong_host_is_403(self):
        self.assertEqual(self.raw("/art/unit/5", host="evil.example:80")[0], 403)
        self.assertEqual(self.raw("/art/unit/5", host=f"127.0.0.1:{self.srv.server_port + 1}")[0], 403)
        self.assertEqual(self.raw("/art/unit/5", "HEAD", host="evil.example:80")[0], 403)

    def test_served_without_the_shared_lock(self):
        with self.app.lock:
            self.assertEqual(self.raw("/art/unit/5")[0], 200)

    def test_the_app_loads_the_map_once_from_the_cache(self):
        make = lambda: server.App(self.db, self.app.site, self.app.share_root, art_root=self.art)  # noqa: E731
        self.assertIsNone(make().art)  # the seed cache has no art key
        store.set_meta(self.db, art=art_map(**self.MAP))
        self.db.commit()
        self.assertEqual(sorted(make().art["unit"]), ["5", "6"])


SCRIPT = """
import json, sys, threading, urllib.error, urllib.request
from pathlib import Path
from unittest import mock
from gamelab.web import server, store
from gamelab.web.data import Site
site_dir, lineup, hist, rechk, share, art = sys.argv[1:7]
db = store.open_store(site_dir, create=False, check_same_thread=False)
app = server.App(db, Site.from_work(db), share, art_root=art)
srv = server.make_server(app, 0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
out = {}
for path in ("/", "/stage/1", "/hero/1", "/hero/1?text=mn", "/heroes", "/stats", "/glossary", "/synergy", "/guide", "/lore", "/lore/archive",
             "/lore/archive/H", "/lore/archive/G%26%22%3Cx%3E", "/lore/cases", "/hero/1?g=f"):
    r = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}{path}")
    out[path] = (r.status, r.read().decode())
r = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/pic/Pic")  # WEB-6: a real synthetic picture from the art folder
pic = (r.status, r.headers["Content-Type"], r.read()[:8])
r = urllib.request.urlopen(f"http://127.0.0.1:{srv.server_port}/art/unit/5")  # WEB-9: a portrait through the art map
art_ok = (r.status, r.headers["Content-Type"], r.read()[:8]) == (200, "image/png", b"\\x89PNG\\r\\n\\x1a\\n")
print(json.dumps({"pic": pic[0] == 200 and pic[1] == "image/png" and pic[2] == b"\\x89PNG\\r\\n\\x1a\\n",
                  "art": art_ok, "pil": [m for m in ("PIL", "tools.hero_art", "tools.share_image") if m in sys.modules], "lupa": "lupa" in sys.modules, "host": "gamelab.sim.host" in sys.modules,
                  "lineup": "tools.lineup" in sys.modules, "best": "Match to stored battles: matched" in out["/stage/1"][1], "hero": "Stats at Q3" in out["/hero/1"][1], "skills": "Slot 4 (mastery)" in out["/hero/1"][1] and "Alpha tip" in out["/glossary"][1],
                  "synergy": "Points say how much more often teams win" in out["/synergy"][1] and "Works with" in out["/hero/1"][1] and 'id="s6"' in out["/guide"][1],
                  "lore": "Investigation log" in out["/lore"][1] and "Zone" in out["/lore/archive"][1] and "Second" in out["/lore/archive/H"][1] and "case text" in out["/lore/cases"][1] and "second she" in out["/hero/1?g=f"][1] and "opens at trust 30" in out["/hero/1?g=f"][1],
                  "status": [v[0] for v in out.values()]}))
"""


class Matched2(Matched):
    @pytest.mark.usefixtures("can_draw")
    def test_the_server_process_does_not_load_lupa_or_the_host(self):
        env = dict(os.environ, GAMELAB_WORK_DIR=self._tmp.name, GAMELAB_HISTORY_DIR=str(self.hist))
        art = Path(self._tmp.name) / "art"
        (art / "p").mkdir(parents=True)
        (art / "p" / "q.png").write_bytes(png_bytes())
        (art / "u").mkdir()
        (art / "u" / "five.png").write_bytes(png_bytes())
        store.set_meta(self.db, art=art_map({5: {"icon": "u/Five.png"}}))
        self.db.commit()
        p = subprocess.run([sys.executable, "-c", SCRIPT, str(self.site_dir), str(self.lineup), str(self.hist),
                            str(self.recheck_dir), str(self.share), str(art)], cwd=REPO_ROOT, env=env, capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        got = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(got["status"], [200] * 15)
        self.assertTrue(got["lore"], "the lore pages or the hero Stories section did not render")
        self.assertTrue(got["synergy"], "/synergy or the hero page section did not render")
        self.assertTrue(got["hero"], "the hero page did not render its stats")
        self.assertTrue(got["skills"], "the hero page or the glossary did not render the skills")
        self.assertTrue(got["best"], "the page did not reach the matched best team")
        self.assertEqual((got["lupa"], got["host"], got["lineup"]), (False, False, False))
        self.assertTrue(got["pic"], "/pic/Pic did not serve the synthetic picture")
        self.assertTrue(got["art"], "/art/unit/5 did not serve the synthetic portrait")
        self.assertEqual(got["pil"], [], "serving a picture imported PIL, tools.hero_art or tools.share_image")


class Panels(Teams):
    """WEB-13 step 3: the card column and the panels of the stage page."""
    SENTENCES = ("Team (placed order):", "Saved:", "Seed list:", "Now (current engine", "Match to stored battles:")

    def stage_with(self, **change):
        """The page of stage 1 with `app.site.stage` answering a copy of its data with `change` applied."""
        self.start()
        data = self.app.site.stage(1)
        data = dict(data, **{k: v(data) if callable(v) else v for k, v in change.items()})
        with mock.patch.object(self.app.site, "stage", return_value=data):
            return self.get("/stage/1")[2]

    def test_every_sentence_is_once_on_a_matched_page_and_the_script_follows_the_output(self):
        body = self.page()[2]
        for want in self.SENTENCES + ("stage ID 1", "battle group", "chapter"):
            self.assertEqual(body.count(want), 1, want)
        self.assertEqual(body.split('id="about"')[1].count("; stage 1 of"), 1)  # the nav's "Line 3, stage 1 of N" is not this
        self.assertIn(f'data-team="{pages.team_token("a.json", 1)}"', body)
        self.assertLess(body.index('id="replay-out"'), body.index('src="/static/site.js"'))
        for fold in ("teams", "enemies", "results", "about"):
            self.assertEqual(len(re.findall(rf'<details class="sheet[^"]*" id="{fold}"', body)), 1, fold)
        self.assertNotRegex(body, r"<details[^>]* open")
        self.assertEqual((body.count("<h1"), body.count('<svg class="board"'), body.count("data-levels=")), (1, 1, 1))
        self.assertLess(body.index("</section>"), body.index('id="team"'))

    def test_not_searched_has_no_team_panels_and_the_results_say_so(self):
        self.start()
        body = self.get("/stage/100")[2]
        self.assertNotIn('id="team"', body)
        self.assertNotIn('id="teams"', body)
        self.assertIn("Not searched yet.", body.split("</section>")[0])
        self.assertIn("No search of this stage is saved.", body.split('id="results"')[1])

    def test_searched_with_no_winner_lists_the_files_and_has_no_team_panel(self):
        body = self.stage_with(best=None, candidates=[], status="no winner")
        self.assertNotIn('id="team"', body)
        self.assertNotIn('id="teams"', body)
        self.assertIn("Searched, and no team wins a test battle yet.", body.split("</section>")[0])
        self.assertIn("a.json", body.split('id="about"')[1])

    def test_a_file_and_rank_view_titles_its_panel_saved_team(self):
        self.assertIn("file c.json", self.page("?file=c.json&rank=1")[2].split('id="about"')[1])

    def test_open_only_up_to_six_rows_and_seeds_fold_above_six(self):
        many = self.stage_with(candidates=lambda d: d["candidates"][:1] * 46)
        self.assertIn("<summary>Saved teams (46)</summary>", many)
        row = {"seed": 1, "result": 1, "damage": 1, "battle_secs": 1}
        rows = lambda n: lambda d: dict(d["best"], match=dict(d["best"]["match"], rows=[dict(row, seed=i) for i in range(n)]))  # noqa: E731
        self.assertIn('<details data-key="battles"><summary>7 test battles</summary>', self.stage_with(best=rows(7)))
        self.assertNotIn('data-key="battles"', self.stage_with(best=rows(6)))

    def test_no_lineup_row_gives_the_sentence_in_enemies(self):
        self.db.execute("DELETE FROM enemies WHERE stage=1")
        self.db.commit()
        self.start()
        status, _, body = self.get("/stage/1")
        self.assertEqual(status, 200)
        self.assertIn("The enemies of this stage are not known.", body.split('id="enemies"')[1].split("</details>")[0])
        self.assertIn("<polygon", body.split("</section>")[0])

    def test_no_zone_groups_or_seasons_key_keeps_the_text_and_says_so_in_about(self):
        self.start()
        self.db.execute("DELETE FROM meta WHERE key IN ('zone_groups', 'seasons')")
        self.db.commit()
        about = unescape(self.get("/stage/1")[2].split('id="about"')[1])
        self.assertIn("chapter 55", about)
        self.assertIn("This cache has no season names", about)
        self.assertIn("The heading's line title is our label.", about)

    def test_about_gives_the_season_times_and_escapes_names(self):
        self.start()
        store.set_meta(self.db, seasons=json.dumps({"7": {"name": XSS, "title": "T", "open": 1000000000, "close": 0,
                                                          "client_close": 5, "main": False}}))
        self.db.commit()
        body = self.get("/stage/1")[2]
        self.assertIn("OpenTs 2001-09-09 01:46 UTC, CloseTs none, ClientCloseTs 1970-01-01 00:00 UTC",
                      body.split('id="about"')[1])
        self.assertNotIn(XSS, body)

    def test_no_internal_word_is_visible_outside_the_about_panel_and_the_board(self):
        body = self.page()[2]
        body = re.sub(r"<svg.*?</svg>", "", body, flags=re.S)
        body = re.sub(r"<(script|style)\b.*?</\1>", "", body, flags=re.S)
        shown = re.sub(r"<[^>]+>", " ", body.split('id="about"')[0])
        for word in ("(id ", "stage ID", "battle group", "attribute rule", "ASSUMED", "our label", "Seed list", "seeds won",
                     "current engine", "Match to stored", ".json", "placed order", "chapter", "zone group"):
            self.assertNotIn(word, unescape(shown), word)
        self.assertIn("test battles", shown)
        about = body.split('id="about"')[1]
        for want in ("Seed list:", "Match to stored battles:", "Enemy ids and cells:", "a.json", "stage ID 1"):
            self.assertIn(want, about)

    def test_the_stats_table_is_folded_under_all_stats(self):
        self.assertIn('<details data-key="foe-A"><summary>All stats of ', self.page("", 101)[2])

    def test_artifact_states_not_recorded_none_and_known(self):
        self.start()
        def site_with(template, artifact=None):
            data = self.app.site.stage(1)
            m = dict(data["best"]["match"], template=template)
            best = dict(data["best"], match=m, winner=dict(data["best"]["winner"], artifact=artifact, level=7 if artifact else None))
            with mock.patch.object(self.app.site, "stage", return_value=dict(data, best=best)):
                return self.props()["cards"][0]["artifact"]["text"]
        self.assertEqual([site_with(t) for t in (None, (None, None), (33, 5))], ["Artifact not recorded", "No artifact", "Artifact 33, level 5"])

    def test_stats_have_distinct_player_names_and_no_key_is_printed(self):
        attrs = {"ATKHAST": {"tips": {"en": "Speed", "status": "en"}}, "PVPATKHAST": {"tips": {"en": "Speed", "status": "en"}},
                 "ATKHASTIgnUnctrl": {"tips": {"en": "Speed", "status": "en"}}, "HP": {"tips": {"en": "Health points", "status": "en"}},
                 "ZZRAW": {"tips": {"en": "", "status": "miss"}}}
        got = pages.stat_facts(attrs, {"ATKHAST": 40, "PVPATKHAST": 0, "ATKHASTIgnUnctrl": 0, "HP": 5, "ZZRAW": 1, "NOROW": 2})
        # the shortest key of the shared name, ATKHAST; health is in the enemy's line
        self.assertEqual(got, {"stats": [{"name": "Speed", "value": "40"}], "zeros": [], "hidden": 4})

    def test_no_enemy_name_shows_a_codename_or_an_id_outside_about(self):
        self.start()
        body = re.sub(r"<svg.*?</svg>|<script.*?</script>", "", self.get("/stage/101")[2], flags=re.S)
        open_part = body.split('id="about"')[0]
        self.assertNotIn("code56", open_part)
        self.assertIn("an unnamed unit", open_part)
        self.assertIn("code56 (id 56)", body.split('id="about"')[1])  # kept in the closed panel

    def test_the_zone_note_is_printed_once_and_the_about_panel_has_a_marker_and_a_hint(self):
        store.set_meta(self.db, zone_groups=json.dumps({"55": {"name": "Vale", "status": "en", "season": 7}}))
        self.db.commit()
        self.start()
        body = self.get("/stage/1")[2]
        self.assertEqual(unescape(body).count(pages.ZONE_NOTE), 1)


class AllowHost(Served):
    """`--allow-host` (WEB-12): a proxy on the same machine keeps the original Host; only the named hosts are added."""
    NAME = "box.example.ts.net"

    def start(self, allow=(NAME,)):
        site = Site(self.db, self.lineup, self.hist, self.recheck_dir, self.share, engine="e" * 16, pack="p")
        self.addCleanup(site.close)
        self.app = server.App(self.db, site, self.share)
        self.srv = server.make_server(self.app, 0, allow)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.01,), daemon=True)  # 0.01: shutdown waits one poll
        t.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), t.join()))
        self.port = self.srv.server_port
        return self

    def post(self, host, origin=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest("POST", "/api/stage/100/replay", skip_host=True)
        c.putheader("Host", host)
        if origin:
            c.putheader("Origin", origin)
        c.putheader("Content-Type", "application/json")
        c.putheader("Content-Length", "2")
        c.endheaders(b"{}")
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def test_allowed_host_is_200_with_the_same_headers(self):
        self.start()
        status, h, _ = self.get("/", host=self.NAME)
        self.assertEqual(status, 200)
        self.assertEqual(h["Cache-Control"], "no-store")
        self.assertEqual(h["Content-Security-Policy"], server.CSP)
        self.assertNotIn("Access-Control-Allow-Origin", h)
        self.assertEqual(self.get("/", host=f"127.0.0.1:{self.port}")[0], 200)

    def test_without_the_option_the_same_host_is_403(self):
        self.start(())
        self.assertEqual(self.get("/", host=self.NAME)[0], 403)

    def test_another_host_port_and_wildcard_are_403(self):
        self.start()
        for host in ("evil.example", "other.example.ts.net", f"x.{self.NAME}", f"{self.NAME}:443", f"{self.NAME}:{self.port}",
                     f"{self.NAME}.evil.example", "example.ts.net"):
            self.assertEqual(self.get("/", host=host)[0], 403, host)

    def test_mixed_case_host(self):
        self.start()
        self.assertEqual(self.get("/", host="Box.Example.TS.net")[0], 200)

    def test_post_origin(self):
        self.start()
        self.assertEqual(self.post(self.NAME, f"https://{self.NAME}") != 403, True)
        self.assertNotEqual(self.post(self.NAME), 403)  # no Origin sent
        for origin in (f"http://{self.NAME}", "https://evil.example", f"https://{self.NAME}:443", f"http://127.0.0.1:{self.port}"):
            self.assertEqual(self.post(self.NAME, origin), 403, origin)
        self.assertEqual(self.post("evil.example", "https://evil.example"), 403)

    def test_each_refused_name(self):
        for bad in ("", "https://box.example.ts.net", "box.example.ts.net/", "box example.ts.net", "*.example.ts.net",
                    "box.example.ts.net:443", "192.168.1.5", "100.64.0.1", "::1", "[::1]", "localhost", "box..example.ts.net",
                    "127.1", "0x7f.1", "0x7f.0.0.1", "box.example.ts.net\n", "box.example.ts.net\r\n", "10.1"):
            with self.assertRaises(ValueError, msg=bad):
                server.parse_allow_hosts([bad])
        self.assertEqual(server.parse_allow_hosts(["Box.Example.ts.net"]), ("box.example.ts.net",))

    def test_cli_refuses_a_bad_name_with_exit_2_and_reads_the_env(self):
        import tempfile
        run = Cli().run_serve
        with tempfile.TemporaryDirectory() as d:
            for bad in ("", "https://a.example.ts.net", "10.0.0.1", "*.example.ts.net", "a.example.ts.net:443"):
                code, _, err = run("--dir", d, "--allow-host", bad)
                self.assertEqual(code, 2, bad)
                self.assertIn("--allow-host", err)
            with mock.patch.dict(os.environ, {"GAMELAB_WEB_ALLOW_HOST": f"{self.NAME},bad host"}):
                code, _, err = run("--dir", d)
            self.assertEqual((code, "bad host" in err), (2, True))
            with mock.patch.dict(os.environ, {"GAMELAB_WEB_ALLOW_HOST": f"{self.NAME}, other.example.ts.net"}):
                code, _, err = run("--dir", d)  # both names pass; the missing cache is what stops it
            self.assertEqual(code, 2)
            self.assertIn("tools.web build", err)

    def test_env_names_reach_the_server_and_the_socket_stays_on_loopback(self):
        captured = {}
        real = server.make_server

        def spy(app, port=0, allow_hosts=()):
            captured["allow"] = allow_hosts
            raise OSError("stop")
        import tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WEB_ALLOW_HOST": "a.example.ts.net,B.example.ts.net"}), \
                mock.patch.object(server, "make_server", spy):
            store.open_store(d).close()
            Cli().run_serve("--dir", d, "--port", "0", "--allow-host", self.NAME)
        self.assertEqual(captured.get("allow"), (self.NAME, "a.example.ts.net", "b.example.ts.net"))
        self.start()
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_the_modes_link_is_in_the_navigation_of_every_page(self):
        self.start()
        for path in ("/", "/stage/101", "/heroes", "/stats", "/glossary", "/synergy", "/guide", "/account", "/modes"):
            status, _, body = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual(nav_links(body)["Modes"], "/modes", path)

    def test_viewport_meta(self):
        self.start()
        self.assertIn('<meta name="viewport" content="width=device-width, initial-scale=1"/>', self.get("/")[2])


class Rules(Served):
    def test_404s(self):
        self.start()
        for path in ("/nope", "/stage/abc", "/stage/999", "/stage/", "/line/x", "/static/missing.css",
                     "/static/..%2fui.css", "/static/site.txt"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_methods(self):
        self.start()
        for m in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            status, h, _ = self.get("/", m)
            self.assertEqual((status, h["Allow"]), (405, "GET, HEAD"), m)
        status, h, body = self.get("/", "HEAD")
        self.assertEqual((status, body), (200, ""))
        self.assertEqual(h["Content-Type"], "text/html; charset=utf-8")
        self.assertGreater(int(h["Content-Length"]), 100)

    def test_host_header(self):
        self.start()
        self.assertEqual(self.get("/", host="evil.example")[0], 403)
        self.assertEqual(self.get("/", host=f"127.0.0.1:{self.port + 1}")[0], 403)
        self.assertEqual(self.get("/", host="127.0.0.1")[0], 403)  # no port
        self.assertEqual(self.get("/", host=f"localhost:{self.port}")[0], 200)
        self.assertEqual(self.get("/", host=f"[::1]:{self.port}")[0], 200)

    def test_binds_loopback_only(self):
        self.start()
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")

    def test_a_port_held_on_all_interfaces_refuses(self):
        self.start()
        wide = socket.socket()
        wide.bind(("0.0.0.0", 0))
        wide.listen()
        try:
            with self.assertRaises(OSError):
                server.make_server(self.app, wide.getsockname()[1])
        finally:
            wide.close()
        loop = socket.socket()
        loop.bind(("127.0.0.1", 0))
        loop.listen()
        try:
            with self.assertRaises(OSError):
                server.make_server(self.app, loop.getsockname()[1])
        finally:
            loop.close()


class Banner(Served):
    pack = "another"

    def test_banner_on_every_page(self):
        self.start()
        for path in ("/", "/lines", "/line/3", "/stage/101"):
            self.assertIn("before the last change of the game", self.get(path)[2], path)


class NoSquares(Served):
    squares = False

    def test_board_without_squares_still_renders(self):
        self.start()
        self.assertEqual(self.get("/stage/101")[0], 200)


class ArtRoot(unittest.TestCase):
    """`tools.web._art_root` (WEB-6): the user's GAMELAB_WORK_DIR, else the main work folder, and it reaches the App."""

    def setUp(self):
        from unittest import mock
        self.mock = mock

    def test_a_user_set_work_dir_is_used(self):
        with self.mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": "/somewhere/work"}), \
                self.mock.patch.object(web, "_SET_BY_SETUP", None):
            self.assertEqual(web._art_root(), Path("/somewhere/work/art"))

    def test_the_folder_setup_chose_is_not_used(self):
        from gamelab.paths import WORK_DIR_NAME, main_checkout
        with self.mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": "/hot/update"}), \
                self.mock.patch.object(web, "_SET_BY_SETUP", "/hot/update"):
            self.assertEqual(web._art_root(), main_checkout().parent / WORK_DIR_NAME / "art")
        with self.mock.patch.dict(os.environ, clear=False):
            os.environ.pop("GAMELAB_WORK_DIR", None)
            self.assertEqual(web._art_root(), main_checkout().parent / WORK_DIR_NAME / "art")

    def test_art_root_reaches_open_app_and_serve(self):
        import tempfile
        seen = []
        real = server.App

        def spy(*a, **kw):
            seen.append(kw.get("art_root"))
            return real(*a, **kw)
        with tempfile.TemporaryDirectory() as d, self.mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}), \
                self.mock.patch.object(web, "_SET_BY_SETUP", None), self.mock.patch.object(server, "App", spy):
            db = store.open_store(d)
            store.set_meta(db, pack_hash="p", engine_digest="e")
            db.commit()
            db.close()
            ns = type("A", (), {"dir": d})()
            app, db = web._open_app(ns)
            db.close()
            busy = socket.socket()
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            try:
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    web.main(["serve", "--dir", d, "--port", str(busy.getsockname()[1])])
            finally:
                busy.close()
        self.assertEqual(seen, [Path(d) / "art"] * 2)
        self.assertEqual(app.art_root, Path(d) / "art")


class Cli(unittest.TestCase):
    def run_serve(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("gamelab.accounts.require_adopted"):  # the real work folder is not adopted yet
            code = web.main(["serve", *argv])
        return code, out.getvalue(), err.getvalue()

    def test_a_flat_layout_with_a_registry_exits_2_naming_adopt(self):  # ENV-2 review fix 1
        import tempfile
        from gamelab.accounts import AccountError
        from gamelab.web import store
        with tempfile.TemporaryDirectory() as d:
            store.open_store(d).close()
            with mock.patch("gamelab.web.data.Site.from_work", side_effect=AccountError("run tools.accounts adopt NAME")):
                code, _, err = self.run_serve("--dir", d, "--port", "0")
        self.assertEqual(code, 2)
        self.assertIn("tools.accounts adopt", err)

    def test_non_loopback_host_exits_2(self):
        for host in ("0.0.0.0", "192.168.1.5", "::", "example.org"):
            self.assertEqual(self.run_serve("--host", host)[0], 2, host)

    def test_missing_cache_exits_2_with_the_build_command(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            code, _, err = self.run_serve("--dir", d, "--port", "0")
        self.assertEqual(code, 2)
        self.assertIn("tools.web build", err)

    def test_dir_inside_the_repo_exits_2(self):
        self.assertEqual(self.run_serve("--dir", str(REPO_ROOT / "tests" / "nowhere"), "--port", "0")[0], 2)

    @pytest.mark.usefixtures("can_draw")
    def test_port_in_use_exits_2_and_port_0_prints_the_url_then_stops_on_sigterm(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            store.set_meta(db, pack_hash="p", engine_digest="e")
            db.commit()
            db.close()
            busy = socket.socket()
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            try:
                code, _, err = self.run_serve("--dir", d, "--port", str(busy.getsockname()[1]))
            finally:
                busy.close()
            self.assertEqual(code, 2)
            self.assertIn("cannot listen", err)
            env = dict(os.environ, GAMELAB_WORK_DIR=d)
            p = subprocess.Popen([sys.executable, "-m", "tools.web", "serve", "--dir", d, "--port", "0"], cwd=REPO_ROOT,
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                line = p.stdout.readline()
                self.assertRegex(line, r"^serving http://127\.0\.0\.1:\d+/$")
                port = int(line.rsplit(":", 1)[1].strip("/\n"))
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                c.request("GET", "/")
                self.assertEqual(c.getresponse().status, 200)
            finally:
                p.send_signal(signal.SIGTERM)
                self.assertEqual(p.wait(timeout=20), 0)
            p = subprocess.Popen([sys.executable, "-m", "tools.web", "serve", "--dir", d, "--port", "0"], cwd=REPO_ROOT,
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertRegex(p.stdout.readline(), r"^serving http://127\.0\.0\.1:\d+/$")
            finally:
                p.send_signal(signal.SIGHUP)  # a closed terminal stops the server like SIGTERM
                self.assertEqual(p.wait(timeout=20), 0)

    # ENV-5: the child signals itself as it prints the `serving` line, the first moment a caller can know the pid
    # is serving. No wait and no timing: the signal always lands inside that print.
    SIGNALLED_AT_SERVING = (
        "import builtins, os, signal, sys\n"
        "from tools import web\n"
        "def say(*a, **k):\n"
        "    builtins.print(*a, **k)\n"
        "    if a and str(a[0]).startswith('serving '):\n"
        "        os.kill(os.getpid(), getattr(signal, sys.argv[1]))\n"
        "web.print = say\n"
        "sys.exit(web.main(['serve', '--dir', sys.argv[2], '--port', '0']))\n")

    def test_a_signal_right_after_the_serving_line_stops_it_with_0(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            db = store.open_store(d)
            store.set_meta(db, pack_hash="p", engine_digest="e")
            db.commit()
            db.close()
            for name in ("SIGTERM", "SIGHUP"):
                with self.subTest(signal=name):
                    p = subprocess.run([sys.executable, "-c", self.SIGNALLED_AT_SERVING, name, d], cwd=REPO_ROOT,
                                       env=dict(os.environ, GAMELAB_WORK_DIR=d), capture_output=True, text=True,
                                       timeout=60)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertRegex(p.stdout, r"(?m)^serving http://127\.0\.0\.1:\d+/$")
                    self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
