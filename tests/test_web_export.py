"""gamelab.web.export, `tools.web export` and the hosted pages (WEB-15), on the made-up site of test_web_server. The format is
held against `hosting/vectors.json`, which the Worker's tests read too."""
import base64
import contextlib
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import pytest

from gamelab.paths import REPO_ROOT
from gamelab.web import export, pages, search, server, store, ui, upgrades
from gamelab.web.data import Site
from tests import test_web_server as _ws
from tests.test_web_hero_pages import png_bytes
from tests.test_web_lore_build import unlisted
from tests.test_web_lore_pages import lore_data, seed as seed_lore
from tests.test_web_today import ACCT, NOW, sheet
from tests.web_nav import nav_links
from tools import web

VECTORS = json.loads((REPO_ROOT / "hosting" / "vectors.json").read_text(encoding="utf-8"))
KEY = "k3y-made-up-value"
PERSON = "samplepersonname"
HTML = export.PACK_TYPES[0]
COPY = export.FOOTER
SNAPSHOT = r"^snapshot: (\d+) files, \1 of \1 open only with the key \(all zeros: this copy cannot be published\), {} hold a key or a personal pattern$"


NAV = '<nav data-nav="public"><a href="/lore">Lore</a><a href="/glossary">Glossary</a><a href="/">Sign in</a></nav>'


def drawn(body):
    """A page of the site whose content is `body`, as it is: what no component would draw."""
    page = ui.render({"page": "NotFound", "title": "T", "props": {"message": "BODY"}})
    return re.sub("<main>.*</main>", lambda _: f"<main><h1>T</h1>{body}</main>", page)


def html_page(body):
    return drawn(body).encode("utf-8")


def public_page(body):
    with ui.request(NS(public=True, banners=()), "/nowhere"):  # so no entry of the navigation is marked
        return drawn(body)


class Vectors(unittest.TestCase):
    def test_every_address_has_its_key_and_digests(self):
        for v in VECTORS["keys"]:
            with self.subTest(v["case"]):
                self.assertEqual(export.key_of(v["address"]), v["key"])
                self.assertEqual(export.digest_of(v["address"]), v["digest"])
                self.assertEqual(export.digest_of(v["address"], public=True), v["public_digest"])

    def test_an_address_without_a_key(self):
        for v in VECTORS["no_key"]:
            with self.subTest(v["case"]), self.assertRaises(ValueError):
                export.key_of(v["address"])

    def test_the_file_rule_the_special_addresses_and_the_open_pages(self):
        for v in VECTORS["files"]:
            self.assertEqual(export.file_type(v["address"]), v["type"], v["address"])
        self.assertEqual(VECTORS["file_segments"], list(export.FILE_SEGMENTS))
        self.assertEqual(VECTORS["special"], {"search": export.SEARCH, "titles": export.TITLES, "not_found": export.NOT_FOUND,
                                              "copy": export.COPY, "device": export.DEVICE})
        self.assertEqual(VECTORS["public_pages"], list(export.PUBLIC_PAGES))

    def test_the_pack(self):
        data = base64.b64decode(VECTORS["pack"]["base64"])
        got = export.read_pack(data)
        self.assertEqual(export.pack_bytes(got), data)
        for v in VECTORS["pack"]["entries"]:
            ctype, body = got[export.digest_of(v["address"], v["public"])]
            self.assertEqual((ctype, gzip.decompress(body).decode()), (v["type"], v["body"]))
        self.assertEqual(export.pack_bytes({}), base64.b64decode(VECTORS["empty_pack_base64"]))

    def test_a_damaged_pack_is_refused(self):
        data = base64.b64decode(VECTORS["pack"]["base64"])
        for bad in (b"", data[:3], data[:20], data[:-1], data + b"x"):
            with self.assertRaises(ValueError):
                export.read_pack(bad)


class OpenPages(unittest.TestCase):
    def test_what_a_visitor_may_read(self):
        for a in ("/glossary", "/lore", "/lore?g=f", "/lore/archive/a%2Fb?g=m", "/lore/cases", "/lore/story", "/lore/chapter/1",
                  "/lore/line/2?g=f", "/lore/talk/0/-?page=2&g=f", "/lore/plot/9"):
            self.assertTrue(export.is_public(a), a)
        for a in ("/", "/lore/unlisted", "/lore/unlisted/5", "/lore/", "/lore/nope", "/lore/plot/9/1", "/lore/plot/x", "/lorex", "/account",
                  "/hero/1", "/lore?q=1", "/lore/story?page=1", "/lore?g=mf", "/lore/archive/a/b", "/search", "/glossary?x"):
            self.assertFalse(export.is_public(a), a)

    def test_a_link_to_a_closed_page_becomes_text(self):
        body = ('<p><a href="/lore/plot/1?g=m">open</a> <a class="x" href="/lore/unlisted?g=m">shut <b>it</b></a> '
                '<a href="https://site.example/">out</a> <a href="//site.example/lore">out2</a> <a id="k-a"></a><a href="#k-a">here</a></p>')
        out = export.publicise(public_page("@").replace("@", body), "/glossary")  # the renderer itself refuses another host
        self.assertIn('<a href="/lore/plot/1?g=m">open</a> <span>shut <b>it</b></span> <span>out</span> <span>out2</span> '
                      '<a id="k-a"></a><a href="#k-a">here</a>', out)
        self.assertEqual(out.count("<nav"), 1)
        self.assertIn(NAV, out)  # with its link to the sign-in, which is no open page
        self.assertNotIn("<form", out)

    def test_a_public_page_never_links_an_address_of_the_gate(self):
        for a in ("/auth/device", "/auth/register", "/auth/device?g=m"):
            self.assertFalse(export.is_public(a) or export.is_public_asset(a), a)
            link = f'<a href="{a}">x</a>'
            self.assertIn("<p><span>x</span></p>", export.publicise(public_page(f"<p>{link}</p>"), "/lore"))
            self.assertEqual(export.closed_links(link + export.FOOTER, "/lore", {export.digest_of("/static/copy.js", True)}), [a])

    def test_only_the_visitors_navigation_is_accepted(self):
        page = public_page("<p>x</p>")
        self.assertEqual(export.publicise(page, "/lore"), page)
        marked = page.replace('<a href="/lore">', '<a href="/lore" aria-current="page">')
        self.assertEqual(export.publicise(marked, "/lore"), marked)
        site = html_page("<p>x</p>").decode()
        bad = {"the site's": site, "the site's with the visitors' mark": site.replace('data-nav="site"', 'data-nav="public"'),
               "none": page.replace(NAV, ""), "two": page.replace(NAV, NAV + NAV), "a second of another kind": page.replace("<p>", "<NAV class=x></NAV><p>"),
               "a second that is not closed": page.replace("<p>", "<nav\n><p>")}
        for name, (old, new) in {"one link more": ("</nav>", '<a href="/account">My roster</a></nav>'), "a text more": ("</nav>", "My roster</nav>"),
                                 "a link less": ('<a href="/glossary">Glossary</a>', ""), "another label": (">Lore<", ">My roster<"),
                                 "another address": ('href="/glossary"', 'href="/account"'), "a query": ('href="/lore"', 'href="/lore?x=1"'),
                                 "an attribute": ('<a href="/lore">', '<a href="/lore" title="My roster">'),
                                 "a text in the mark": ('<a href="/lore">', '<a href="/lore" aria-current="My roster">'),
                                 "a label of the bar": ("<nav ", '<nav aria-label="My roster" '), "a comment": ("</nav>", "<!-- x --></nav>")}.items():
            bad[name] = page.replace(NAV, NAV.replace(old, new))
        for name, text in bad.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "navigation"):
                self.assertNotEqual(text, page)
                export.publicise(text, "/lore")


class Base(_ws.Matched):
    """The site of test_web_server, a key, a personal list, and an export of it in this process."""
    HOSTED = "4 Oct 2024"

    def setUp(self):
        super().setUp()
        self.base = Path(self._tmp.name)
        self.out, self.work = self.base / "hosting", self.base / "workdir"
        (self.work / "keys").mkdir(parents=True)
        (self.work / "keys" / "some.key").write_text(KEY)
        (self.work / "keys" / "account-seeds.txt").write_text("1\n")
        seed_lore(self.db, {**lore_data(""), "unlisted": unlisted()})
        search.build_index(self.db)
        self.personal([PERSON])
        self.lines, self.notes = [], []

    def personal(self, entries):
        path = self.base / "personal.list"
        path.write_text("\n".join(entries) + "\n", encoding="utf-8")
        seeds = (self.work / "keys" / "account-seeds.txt").stat().st_mtime_ns
        (self.base / "personal.list.seen").write_text(f"{len(entries)} {seeds}\n")
        os.environ["GAMELAB_PERSONAL_LIST"] = str(path)  # tests/conftest.py puts it back

    def make(self, _spec=None):
        site = Site(self.db, self.lineup, self.hist, self.recheck_dir, self.share, engine="e" * 16, pack="p")
        self.addCleanup(site.close)
        app = server.App(self.db, site, self.share)
        app.hosted = self.HOSTED
        app.modes_now = app.ladder_now = NOW
        app.cards_root = self.out / "cards"
        public = export.PublicApp(self.site_dir / "site.db", self.HOSTED)
        self.addCleanup(public.db.close)
        self.renderer = export.Renderer(app, public)
        return self.renderer

    def run_export(self, make=None, **kw):
        self.lines, self.notes = [], []
        self.db.commit()
        return export.export(make or self.make, None, self.db, self.out, self.work, say=self.lines.append, note=self.notes.append, **kw)

    def opened(self, root, name):
        return export.unseal(name, (root / name).read_bytes(), export.read_cipher(self.work))

    def replies(self):
        """{(kind, address): body} of the stored copy, read from the files alone."""
        root = self.out / "assets" / export.NO_PREFIX
        got = {}
        for kind, address, ctype, sha in map(json.loads, (self.out / "addresses.jsonl").read_text().splitlines()):
            digest = export.digest_of(address, kind == "public")
            if export.file_type(address):
                body = self.opened(root, f"f/{digest}")
            else:
                stored, packed = export.read_pack(self.opened(root, f"p/{digest[:3]}.bin"))[digest]
                self.assertEqual(stored, ctype)
                body = gzip.decompress(packed)
            self.assertEqual(hashlib.sha256(body).hexdigest(), sha)
            got[kind, address] = body
        return got

    def tree(self, folder):
        return {str(p.relative_to(folder)): p.read_bytes() for p in Path(folder).rglob("*") if p.is_file()}

    def with_page(self, address, reply):
        """A `make` whose site answers `address` with `reply` (a body, or a function)."""
        real = server.route

        def route(app, path, query):
            if path == address:
                return reply(app) if callable(reply) else (200, HTML, reply)
            return real(app, path, query)
        p = mock.patch.object(server, "route", route)
        p.start()
        self.addCleanup(p.stop)


class Export(Base):
    def test_every_signed_in_page_links_the_page_that_signs_out(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        pages_seen = {"full": 0, "public": 0}
        for (kind, a), body in self.replies().items():
            if body.startswith(b"<!DOCTYPE"):
                pages_seen[kind] += 1
                self.assertEqual(body.count(b'href="/auth/device"'), int(kind == "full"), (kind, a))
        self.assertTrue(all(pages_seen.values()), pages_seen)

    def test_the_copy_holds_every_linked_page_and_the_check_passes(self):
        self.assertEqual(self.run_export(), 0, (self.lines, self.notes))
        self.assertEqual(len(self.lines), 5)
        self.assertRegex(self.lines[0], r"^export: \d+ replies stored \(0 lore replies used again\), 0 failed, \d+ links")
        self.assertRegex(self.lines[1], r"^files: \d+ \(limit 18000\)")
        self.assertRegex(self.lines[2], SNAPSHOT.format(0))
        self.assertRegex(self.lines[3], r"^public: \d+ pages, \d+ pictures and static files; 0 private sources used; 0 links to a closed address$")
        self.assertRegex(self.lines[4], r"^time: ")
        got = self.replies()
        for a in ("/", "/lines", "/line/3", "/stage/1", "/stage/101", "/search", "/404", "/search/titles.json", "/static/ui.css", "/static/search.js",
                  "/hero/1?q=1", "/stats", "/account", "/modes", "/today", "/upgrades", "/synergy", "/guide", "/lore/unlisted?g=m"):
            self.assertIn(("full", a), got)
        self.assertEqual(len(list((self.out / "assets" / export.NO_PREFIX / "p").iterdir())), 4096)
        self.assertIn(b"No such page.", got["full", "/404"])
        for (kind, a), body in got.items():
            if body.startswith(b"<!DOCTYPE"):
                self.assertEqual(body.count(COPY.encode()), 1, a)
                self.assertTrue(body.endswith(COPY.encode() + export.END), a)
                for absent in (b'id="replay"', b"live.js", b"site.js", b"data-refresh", b"refreshes itself", b"updates by itself"):
                    self.assertNotIn(absent, body, a)

    def test_the_copy_holds_the_fonts_and_pictures_a_style_sheet_names(self):
        static, real = self.base / "static", self.make
        shutil.copytree(REPO_ROOT / "gamelab" / "web" / "static", static)
        files = {"face.woff2": b"wOF2\x00\xff", "sky.webp": b"RIFF\x00\xffWEBP"}
        for name, data in files.items():
            (static / name).write_bytes(data)
        with open(static / "ui.css", "a", encoding="utf-8") as f:
            f.write('@font-face { src: url("/static/face.woff2") format("woff2") } b { background: url(sky.webp), url(data:x) }')

        def make(_spec=None):
            renderer = real()
            renderer.app.static_root = renderer.public_app.static_root = static
            return renderer
        self.assertEqual(self.run_export(make), 0, (self.lines, self.notes))
        got = self.replies()
        for name, data in files.items():
            for kind in ("full", "public"):
                self.assertEqual(got[kind, f"/static/{name}"], data)
        (static / "face.woff2").unlink()
        self.run_export(make)
        self.assertIn("/static/face.woff2", "".join(self.lines + self.notes))  # named as a dead link

    def test_every_quality_of_a_hero_is_there(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        got = self.replies()
        for hero, doc in self.db.execute("SELECT id, json FROM heroes"):
            for q in range(1, json.loads(doc)["max_quality"] + 1):
                self.assertIn(("full", f"/hero/{hero}?q={q}"), got)

    def test_every_group_of_a_result_is_there(self):
        """OPT-75: a result with several groups has a page for each, linked as `?stage=N`, also with `team=start`."""
        real, page = server.route, "/modes/acct1/x"
        groups = ("", "stage=4001", "stage=4002", "team=start&stage=4002")

        def route(app, path, query):
            if path == "/modes":
                return 200, HTML, html_page(f'<a href="{page}">x</a>')
            if path == page:
                links = "".join(f'<a href="{page}?{g.replace("&", "&amp;")}">x</a>' for g in groups[1:])
                return 200, HTML, html_page(f"<p>drawn {query.get('stage')} {query.get('team')}</p>{links}")
            return real(app, path, query)
        with mock.patch.object(server, "route", route):
            self.assertEqual(self.run_export(), 0, self.lines)
        got = self.replies()
        bodies = [got["full", page + ("?" + g if g else "")] for g in groups]
        self.assertEqual(len(set(bodies)), len(groups))

    def test_two_exports_of_one_state_are_equal(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        first, index = self.tree(self.out / "assets"), (self.out / "addresses.jsonl").read_bytes()
        self.assertEqual(self.run_export(), 0)
        self.assertEqual(self.tree(self.out / "assets"), first)
        self.assertEqual((self.out / "addresses.jsonl").read_bytes(), index)

    def test_processes_give_the_same_files(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        first = self.tree(self.out / "assets")
        self.db.commit()
        spec = {k: str(v) for k, v in {"db": self.site_dir / "site.db", "lineup": self.lineup, "hist": self.hist, "recheck": self.recheck_dir,
                                       "share": self.share, "cards": self.out / "cards"}.items()}
        self.assertEqual(export.export(make_in_a_process, spec, self.db, self.out, self.work, jobs=2, say=self.lines.append,
                                       note=self.notes.append), 0, (self.lines, self.notes))
        self.assertEqual(self.tree(self.out / "assets"), first)

    def test_titles_lead_to_pages_of_the_copy(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        got = self.replies()
        doc = json.loads(got["full", "/search/titles.json"])
        self.assertTrue(doc["rows"])
        have = {export.digest_of(a) for kind, a in got if kind == "full"}
        self.assertEqual(len(doc["rows"]), self.db.execute("SELECT COUNT(*) FROM search").fetchone()[0], self.notes)
        for kind, url, title in doc["rows"]:
            self.assertIn(kind, doc["kinds"])
            self.assertTrue(title)
            self.assertIn(export.digest_of(url), have)

    def plot_of_a_step(self):
        """A plot that a story step lists: no talk page links it, only the line page does."""
        columns = [c[1] for c in self.db.execute("PRAGMA table_info(lore_plots)")]
        row = dict(zip(columns, self.db.execute("SELECT * FROM lore_plots LIMIT 1").fetchone()))
        row["plot"] = 99887766
        self.db.execute(f"INSERT INTO lore_plots VALUES ({','.join('?' * len(row))})", list(row.values()))
        rowid, doc = next((i, d) for i, d in ((i, json.loads(j)) for i, j in self.db.execute("SELECT rowid, json FROM lore_docs WHERE kind='line'"))
                          if any(step["plots"] for step in d["steps"]))
        plots = next(step["plots"] for step in doc["steps"] if step["plots"])
        plots.append({**plots[0], "id": 99887766})
        self.db.execute("UPDATE lore_docs SET json=? WHERE rowid=?", (json.dumps(doc), rowid))
        search.build_index(self.db)
        self.assertTrue(self.db.execute("SELECT 1 FROM search WHERE url LIKE '/lore/plot/99887766%'").fetchone())

    def test_a_plot_of_a_story_step_has_a_page_that_its_line_links_to(self):
        self.plot_of_a_step()
        self.assertEqual(self.run_export(), 0, self.notes)
        got = self.replies()
        self.assertEqual({(k, a) for k, a in got if "99887766" in a},
                         {(k, f"/lore/plot/99887766?g={g}") for k in ("full", "public") for g in "mf"})
        doc = json.loads(got["full", "/search/titles.json"])
        self.assertEqual(len(doc["rows"]), self.db.execute("SELECT COUNT(*) FROM search").fetchone()[0])
        have = {export.digest_of(a) for kind, a in got if kind == "full"}
        self.assertTrue(all(export.digest_of(url) in have for _, url, _ in doc["rows"]))

    def test_a_search_title_without_a_page_is_a_failure(self):
        self.plot_of_a_step()
        self.db.execute("DELETE FROM lore_plots WHERE plot=99887766")
        self.assertEqual(self.run_export(), 1)
        self.assertTrue(any(n.startswith("  search titles without a page: ") and "/lore/plot/99887766" in n for n in self.notes), self.notes)
        self.assertNotIn(b"99887766?g", b"".join(self.make()._get(self.renderer.app, f"/lore/line/{i}?g=m")[2]
                                                 for i, in self.db.execute("SELECT id FROM lore_docs WHERE kind='line'")))

    def test_a_day_later_only_the_date_script_differs(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        first, before = self.tree(self.out / "assets"), self.replies()
        with mock.patch.object(Base, "HOSTED", "5 Oct 2024"):
            self.assertEqual(self.run_export(), 0, self.notes)
        second, after = self.tree(self.out / "assets"), self.replies()
        self.assertEqual({k for k in after if before.get(k) != after[k]}, {("full", export.COPY), ("public", export.COPY)})
        self.assertEqual(len([p for p in second if first.get(p) != second[p]]), 2)
        self.assertEqual(before["public", export.COPY], b'document.getElementById("copy").textContent = "Copy of 4 Oct 2024 (UTC).";\n')

    def test_a_page_that_raises_is_a_failure(self):
        def broken(app):
            raise RuntimeError("no")
        self.with_page("/account", broken)
        self.assertEqual(self.run_export(), 1)
        self.assertIn(" 1 failed", self.lines[0])
        self.assertIn("  failed: /account: RuntimeError: no", self.notes)
        self.assertFalse((self.out / "assets").exists())
        self.assertFalse((self.out / "assets.new").exists())

    def test_a_reply_500_is_a_failure(self):
        self.with_page("/account", lambda app: (500, "text/plain; charset=utf-8", b"error\n"))
        self.assertEqual(self.run_export(), 1)
        self.assertIn("  failed: /account: ValueError: status 500", self.notes)

    def test_a_failure_keeps_the_copy_of_before(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        before = self.tree(self.out)
        self.with_page("/account", lambda app: (500, HTML, b""))
        self.assertEqual(self.run_export(), 1)
        self.assertEqual(self.tree(self.out), before)

    def test_a_link_to_a_page_that_does_not_exist_is_counted_named_and_not_stored(self):
        self.with_page("/account", html_page('<a href="/hero/999">x</a><a href="/hero/999#y">x</a>'))
        self.assertEqual(self.run_export(), 0, self.notes)
        self.assertIn("  does not exist: /hero/999", self.notes)
        self.assertNotIn(("full", "/hero/999"), self.replies())

    def test_the_workers_own_page_is_linked_and_not_followed(self):
        self.with_page("/account", html_page('<a href="/auth/device">This device</a>'))
        self.assertEqual(self.run_export(), 0, self.notes)
        self.assertNotIn("/auth/", "\n".join(self.notes))  # not counted as a page that does not exist
        self.assertFalse([a for _, a in self.replies() if a.startswith("/auth/")])
        self.with_page("/account", html_page('<a href="/auth/devise">This device</a>'))
        self.run_export()
        self.assertIn("  does not exist: /auth/devise", self.notes)

    def test_a_link_with_a_bad_escape_or_a_dot_segment_is_a_failure(self):
        self.with_page("/account", html_page('<a href="/hero/%zz">x</a><a href="/a/%2e%2e/b">x</a><a href="/a\\b">x</a>'))
        self.assertEqual(self.run_export(), 1)
        self.assertIn(" 3 failed", self.lines[0])

    def test_a_type_that_breaks_the_format_is_a_failure(self):
        for address, reply in (("/account", (200, "image/png", png_bytes())), ("/account", (200, "text/plain; charset=utf-8", b"x")),
                               ("/account", (200, HTML, b"<p>no end")), ("/art/unit/5", (200, "image/webp", b"x"))):
            with self.subTest(address=address, type=reply[1]), mock.patch.object(server, "route", lambda *a, reply=reply: reply):
                r = self.make()(False, address)
                self.assertEqual((r.state, r.address), ("failed", address))

    def test_a_page_still_drawing_is_rendered_again_until_it_is_ready(self):
        left = [3]

        def drawing(app):
            left[0] -= 1
            return 200, HTML, html_page('<p data-drawing="1">x</p>' if left[0] else "<p>ready</p>")
        self.with_page("/account", drawing)
        self.assertEqual(self.run_export(), 0, self.notes)
        self.assertIn(b"<p>ready</p>", self.replies()["full", "/account"])

    def test_a_page_that_never_stops_drawing_is_a_failure(self):
        self.assertEqual(export.DRAW_SECONDS, 60)
        self.with_page("/account", html_page('<p data-drawing="1">x</p>'))
        render = self.make()
        render.draw_seconds = 0.2
        self.assertEqual(self.run_export(lambda spec: render), 1)
        self.assertIn("  failed: /account: TimeoutError: a picture is still being drawn", self.notes)

    def test_too_many_files_or_a_file_too_large_exits_1_with_the_count(self):
        self.assertEqual((export.MAX_FILES, export.MAX_FILE), (18000, 4 * 2**20))
        self.assertEqual(self.run_export(limits=(4095, export.MAX_FILE)), 1)
        self.assertRegex(self.lines[1], r"^files: 409\d \(limit 4095\)")
        self.assertFalse((self.out / "assets").exists())
        self.assertEqual(self.run_export(limits=(export.MAX_FILES, 100)), 1)
        self.assertIn("NOT WRITTEN", self.lines[4])
        self.assertTrue(any(re.fullmatch(r"  files over the limit of 100 bytes: \d+", n) for n in self.notes), self.notes)
        self.with_page("/account", lambda app: (200, HTML, html_page(os.urandom(5 * 2**20).hex())))
        self.assertEqual(self.run_export(), 1)
        self.assertIn(f"  files over the limit of {4 * 2**20} bytes: 1", self.notes)

    def test_the_prefix_file_names_the_folder_and_a_bad_one_is_refused(self):
        path = self.work / "keys" / "site.prefix"
        path.write_text("a1" * 16 + "\n")
        self.assertEqual(self.run_export(), 0, self.notes)
        self.assertEqual([p.name for p in (self.out / "assets").iterdir()], ["a1" * 16])
        path.write_text("../x")
        with self.assertRaises(ValueError):
            self.run_export()


def make_in_a_process(spec):
    db = export.open_ro(spec["db"])
    site = Site(db, spec["lineup"], spec["hist"], spec["recheck"], spec["share"], engine="e" * 16, pack="p")
    app = server.App(db, site, spec["share"])
    app.hosted, app.modes_now, app.ladder_now, app.cards_root = Base.HOSTED, NOW, NOW, Path(spec["cards"])
    return export.Renderer(app, export.PublicApp(spec["db"], Base.HOSTED))


class Lore(Base):
    def test_lore_is_used_again_only_for_the_same_rows_and_commit(self):
        self.assertEqual(self.run_export(commit="c1"), 0, self.notes)
        first = self.tree(self.out / "assets")
        self.assertIn("(0 lore", self.lines[0])
        self.assertEqual(self.run_export(commit="c1"), 0, self.notes)
        self.assertNotIn("(0 lore", self.lines[0])
        self.assertEqual(self.tree(self.out / "assets"), first)
        for commit in ("c2", None, "c2"):  # other code; code that is no commit; the export before it kept no stamp
            self.assertEqual(self.run_export(commit=commit), 0)
            self.assertIn("(0 lore", self.lines[0], commit)
        self.assertEqual(self.run_export(commit="c2"), 0)
        self.assertNotIn("(0 lore", self.lines[0])
        self.db.execute("UPDATE lore_docs SET ord=ord+1 WHERE kind='case'")
        self.assertEqual(self.run_export(commit="c2"), 0)
        self.assertIn("(0 lore", self.lines[0])

    def test_a_damaged_older_copy_is_rendered_again(self):
        self.assertEqual(self.run_export(commit="c1"), 0, self.notes)
        first = self.tree(self.out / "assets")
        for p in (self.out / "assets" / export.NO_PREFIX / "p").iterdir():
            p.write_bytes(b"\0\0\0\xffx")
        self.assertEqual(self.run_export(commit="c1"), 0, self.notes)
        self.assertIn("(0 lore", self.lines[0])
        self.assertEqual(self.tree(self.out / "assets"), first)


class Drawing(Base):
    """How an export uses the renderer (gamelab/web/ui.py)."""

    def test_the_not_found_page_is_drawn_for_the_copy_and_not_for_the_live_site(self):
        renderer, shells = self.make(), []
        real = ui._RENDERER.render
        with mock.patch.object(ui._RENDERER, "render", side_effect=lambda doc: (shells.append(doc["shell"]), real(doc))[1]):
            reply = renderer(False, export.NOT_FOUND)
        self.assertEqual((reply.state, shells), ("ok", [{"audience": "site", "hosted": True, "current": "/404", "section": "", "banners": []}]))
        self.assertIn(b">No such page.</p>", gzip.decompress(reply.body))

    @pytest.mark.usefixtures("can_draw")
    def test_the_bundle_is_built_before_the_processes_start_and_they_build_none(self):
        self.addCleanup(setattr, export, "_RENDER", export._RENDER)
        mine = ui.Renderer()
        self.addCleanup(mine.close)
        with mock.patch.object(ui, "_RENDERER", mine), mock.patch.object(ui, "built", side_effect=AssertionError("a process builds")):
            export._start(lambda spec: None, None)
            self.assertIn("<h1>T</h1>", drawn(""))
        with mock.patch.object(ui, "built", side_effect=ui.Missing("no Node")), mock.patch.object(export, "_pool") as pool:
            with self.assertRaisesRegex(ui.Missing, "no Node"):
                self.run_export(jobs=2)
        pool.assert_not_called()
        self.assertFalse(self.out.exists())


class Public(Base):
    def test_the_public_copy_is_the_open_pages_and_what_they_load(self):
        self.assertEqual(self.run_export(), 0, self.notes)
        got = self.replies()
        public = {a: body for (kind, a), body in got.items() if kind == "public"}
        for a in ("/lore", "/lore?g=f", "/glossary", "/lore/archive/H?g=f", "/lore/cases?g=m", "/lore/story?g=m", "/static/ui.css"):
            self.assertIn(a, public)
        self.assertTrue(any(a.startswith("/lore/plot/") for a in public))
        self.assertTrue(any(a.startswith("/lore/talk/") for a in public))
        for a, body in public.items():
            self.assertTrue(export.is_public(a) or export.is_public_asset(a), a)
            if export.is_public(a):
                self.assertEqual(nav_links(body.decode()), {"Lore": "/lore", "Glossary": "/glossary", "Sign in": "/"}, a)
                self.assertIn(b' aria-current="', body, a)
                self.assertEqual(body.count(b"<nav"), 1, a)
                for absent in (b"/lore/unlisted", b"<form", b'class="stale"', b"/account", b"/modes", b"/hero"):
                    self.assertNotIn(absent, body, a)
        self.assertEqual({a for kind, a in got if kind == "full" and export.is_public(a)}, {a for a in public if export.is_public(a)})
        self.assertIn(b"/lore/unlisted", got["full", "/lore"])

    def test_no_public_page_speaks_of_a_closed_one(self):
        """What a page of the site links to a closed address is left out for visitors, words and counts too: a link that
        `publicise` had to turn into plain text would still say that the page exists."""
        self.assertEqual(self.run_export(), 0, self.notes)
        got = self.replies()
        texts = (b"Hero stories", b"page of each hero", b"ot yet listed in the game", b"game does not show")
        for text in texts:
            self.assertTrue(any(text in got["full", a] for a in ("/lore", "/lore/story?g=m")), text)
        for (kind, address), body in got.items():
            if kind == "public" and export.is_public(address):
                for text in texts:
                    self.assertNotIn(text, body, address)
                status, _, own = self.renderer._get(self.renderer.public_app, address)
                self.assertEqual(status, 200)
                own = re.sub("<nav.*?</nav>", "", own.decode(), flags=re.DOTALL)
                closed = [to for attr, to in export.links(own, address) if attr != "src" and to and not (export.is_public(to) or export.is_public_asset(to))]
                self.assertEqual(closed, [], address)

    def test_a_banner_of_the_site_is_not_on_a_public_page(self):
        store.set_meta(self.db, pack_hash="other")
        self.assertEqual(self.run_export(), 0, self.notes)
        got = self.replies()
        self.assertIn(b'class="stale"', got["full", "/stats"])
        self.assertNotIn(b'class="stale"', got["public", "/lore"])

    def test_a_table_that_is_not_open_fails_the_export_even_when_the_page_catches_it(self):
        def leak(app):
            try:
                name = app.db.execute("SELECT value FROM meta WHERE key='pack_hash'").fetchone()[0]
            except sqlite3.DatabaseError:
                name = "nothing"
            return 200, HTML, html_page(f"<p>{name}</p>")
        self.with_page("/lore/cases", leak)
        self.assertEqual(self.run_export(), 1)
        self.assertRegex(self.lines[3], r"; [1-9]\d* private sources used; 0 links")
        self.assertIn("  private source: /lore/cases?g=m: table meta", self.notes)
        self.assertFalse((self.out / "assets").exists())

    def test_every_other_source_of_the_site_raises(self):
        for name in ("site", "facts", "jobs", "refresher", "modes_root", "today_root", "push_root", "ladder_root", "upgrades_root", "art",
                     "squares", "share_root", "cards_root"):
            public = export.PublicApp(self.site_dir / "site.db", self.HOSTED)
            with self.subTest(name), self.assertRaises(export.PrivateSource):
                getattr(public, name, None)
            self.assertEqual(public.used, [name])
            public.db.close()

    def test_the_database_of_the_public_app_reads_the_open_tables_only(self):
        public = export.PublicApp(self.site_dir / "site.db", self.HOSTED)
        self.addCleanup(public.db.close)
        for table in export.PUBLIC_TABLES:
            public.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        self.assertEqual(public.used, [])
        others = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")} - set(export.PUBLIC_TABLES)
        self.assertIn("account", others)
        for sql in [f"SELECT * FROM {t}" for t in sorted(others)] + ["SELECT * FROM sqlite_master", "PRAGMA table_info(meta)",
                                                                   "ATTACH ':memory:' AS x", "DELETE FROM glossary",
                                                                   "SELECT * FROM glossary WHERE key IN (SELECT value FROM meta)"]:
            with self.subTest(sql), self.assertRaises(sqlite3.DatabaseError):
                public.db.execute(sql).fetchall()

    def test_a_private_value_planted_in_a_public_page_is_held(self):
        self.with_page("/lore/cases", html_page(f"<p>{PERSON}</p>"))
        self.assertEqual(self.run_export(), 1)
        self.assertNotIn(" 0 hold", self.lines[2])

    def test_a_planted_link_to_a_closed_page_is_counted(self):
        real = export.publicise

        def forgets(text, address):
            out = real(text, address)
            return out.replace("</nav>", '</nav><a href="/account">x</a>') if address == "/lore" else out
        with mock.patch.object(export, "publicise", forgets):
            self.assertEqual(self.run_export(), 1)
        self.assertTrue(self.lines[3].endswith("; 1 links to a closed address"), self.lines[3])
        self.assertIn("  closed link: /lore to /account", self.notes)
        self.assertFalse((self.out / "assets").exists())

    def test_what_counts_as_a_closed_link(self):
        known = {export.digest_of(a, True): a for a in ("/static/ui.css", export.COPY)}
        for text, n in (('<a href="/">', 0), ('<a href="/lore?g=f">', 0), ('<a href="#x">', 0), ('<link href="/static/ui.css">', 0),
                        ('<img src="/static/other.css">', 1), ('<img src="/art/unit/1">', 1), ('<img src="/">', 1), ("<a href='/hero/1'>", 1),
                        ("<a href=/hero/1>", 1), ('<form action="/search">', 2), ('<form>', 1), ('<SCRIPT>x()</script>', 1),
                        (export.FOOTER, 1), ('<script src="/static/ui.css"></script>', 1), ('<iframe srcdoc="x">', 1), ('<a href="https://site.example/">', 1),
                        ('<a href="/lore/unlisted?g=m">', 1)):
            self.assertEqual(len(export.closed_links(text + export.FOOTER, "/lore", known)), n, text)
        self.assertEqual(export.closed_links("<p>no footer</p>", "/lore", known), ["another script or form"])

    def test_a_public_page_with_a_second_script_or_a_form_fails_the_export(self):
        for planted in ('<script src="/static/copy.js"></script>', "<script>1</script>", "<form></form>"):
            with self.subTest(planted):
                self.with_page("/lore/cases", public_page("@").replace("@", planted).encode())  # past the renderer, which refuses the second
                self.assertEqual(self.run_export(), 1)
                self.assertIn("; 2 links to a closed address", self.lines[3])  # both genders
        self.assertTrue(any("another script or form" in n for n in self.notes), self.notes)


class Check(Base):
    def planted(self, text):
        self.with_page("/account", html_page(text))
        return self.run_export()

    def test_a_key_or_a_personal_pattern_in_one_page_is_counted_once(self):
        self.assertEqual(self.planted(f"<p>{PERSON}</p>"), 1)
        self.assertRegex(self.lines[2], SNAPSHOT.format(1))
        self.assertTrue(any(n.startswith("  held: /account: ") for n in self.notes), self.notes)
        self.assertNotIn(PERSON, " ".join(self.notes + self.lines))
        self.assertFalse((self.out / "assets").exists())
        b64 = base64.b64encode(KEY.encode()).decode().rstrip("=")
        for text in (KEY, KEY.upper(), KEY.encode().hex(), b64, PERSON.title(), "&#115;" + PERSON[1:], "%73" + PERSON[1:],
                     PERSON[:4] + "\u200b" + PERSON[4:]):
            with self.subTest(text):
                self.assertEqual([h[1] for h in self.stored(f"<p>{text}</p>").hits], ["a" * 64])
        self.assertEqual(self.stored("<p>nothing</p>").hits, [])

    def stored(self, text):
        pages_ = {c * 64: (HTML, gzip.compress(t.encode("utf-8"), 9, mtime=0)) for c, t in (("a", text), ("b", "<p>other</p>"))}
        return export.check(self.snapshot(p__000=export.pack_bytes(pages_)), self.work, {})

    def test_the_address_is_withheld_when_it_holds_the_pattern(self):
        self.with_page("/account", html_page(f'<a href="/modes/acct1/{PERSON}">x</a>'))
        self.with_page(f"/modes/acct1/{PERSON}", html_page("<p>x</p>"))
        self.assertEqual(self.run_export(), 1)
        self.assertNotIn(PERSON, " ".join(self.notes + self.lines))

    def cannot(self, why):
        with self.assertRaisesRegex(export.CannotCheck, why):
            export.check(self.snapshot(p__000=export.pack_bytes({})), self.work, {})

    def test_a_copy_that_cannot_be_checked_is_not_written(self):
        os.environ["GAMELAB_PERSONAL_LIST"] = str(self.base / "nowhere.list")
        self.assertEqual(self.run_export(), 1)
        self.assertRegex(self.lines[2], "^snapshot: NOT CHECKED: ")
        self.assertFalse((self.out / "assets").exists())
        with self.assertRaises(export.CannotCheck):
            export.check(self.snapshot(p__000=export.pack_bytes({})), self.work, {}, jobs=2)

    def test_without_key_files_nothing_is_checked(self):
        for p in (self.work / "keys").iterdir():
            if p.name == "some.key":
                p.unlink()
        self.cannot("no key file")

    def test_without_a_keys_folder_nothing_is_checked(self):
        shutil.rmtree(self.work / "keys")
        self.cannot("no key file")

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "file modes do not refuse this user")
    def test_a_key_file_that_cannot_be_read(self):
        path = self.work / "keys" / "locked.key"
        path.write_text("x" * 20)
        path.chmod(0)
        self.addCleanup(path.chmod, 0o600)
        self.cannot("cannot be read")

    def test_without_a_personal_list(self):
        os.environ["GAMELAB_PERSONAL_LIST"] = str(self.base / "nowhere.list")
        self.cannot("no usable local personal list")

    def test_an_empty_or_malformed_or_shrunk_personal_list(self):
        self.personal(["# nothing"])
        self.cannot("no usable local personal list")
        self.personal(["re:("])
        self.cannot("line 1")
        self.personal([PERSON])
        (self.base / "personal.list.seen").write_text("50 " + str(2**62) + "\n")
        self.cannot("holds 1 entries and had 50")

    def snapshot(self, plain=False, **files):
        root = self.base / "snap"
        for name, data in files.items():
            p = root / export.NO_PREFIX / (name.replace("__", "/") + (".bin" if name == "p__000" else ""))
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data if plain else export.seal("/".join(p.parts[-2:]), data, export.read_cipher(self.work)[-1]))
        return root

    def test_a_file_the_check_cannot_take_apart_or_does_not_know(self):
        good = export.pack_bytes({})
        d = "a" * 64
        for files in ({}, {"p__000.txt": good}, {"x__000.bin": good}, {"p__000.bin": good + b"x"}, {f"f__{d}": b"GIF89a"}, {f"f__{d}": b""},
                      {f"f__{d}": png_bytes()[:-5]}, {"p__000.bin": export.pack_bytes({d: (HTML, b"not gzip")})}):
            with self.subTest(list(files)), self.assertRaises(export.CannotCheck):
                export.check(self.snapshot(**files), self.work, {})
            shutil.rmtree(self.base / "snap", ignore_errors=True)

    def test_a_picture_is_searched_outside_its_pixels(self):
        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
        png = png_bytes()
        d = "a" * 64
        webp = lambda *chunks: b"RIFF" + struct.pack("<I", 4 + sum(8 + len(c) for _, c in chunks)) + b"WEBP" + b"".join(  # noqa: E731
            t + struct.pack("<I", len(c)) + c for t, c in chunks)
        name = PERSON.encode()
        for data, held in ((png, 0), (png[:-12] + chunk(b"tEXt", b"Author\0" + name) + png[-12:], 1),
                           (png[:-12] + chunk(b"zTXt", b"Author\0\0" + zlib.compress(name)) + png[-12:], 1),
                           (png[:-12] + chunk(b"iTXt", b"Author\0\1\0\0\0" + zlib.compress(name)) + png[-12:], 1),
                           (png + KEY.encode(), 1), (webp((b"VP8 ", b"1234")), 0), (webp((b"VP8 ", b"1234"), (b"EXIF", name)), 1)):
            got = export.check(self.snapshot(**{f"f__{d}": data}), self.work, {})
            self.assertEqual((got.files, got.held), (1, held), data)


class Cipher(Base):
    """The stored files are sealed with the keys of WORK/keys/site.cipher (all made up here)."""
    snapshot = Check.snapshot
    ONE, TWO = "1 " + "3c" * 32, "2 " + "5a" * 32

    def keys(self, *lines):
        path = self.work / "keys" / "site.cipher"
        path.write_text("".join(line + "\n" for line in lines))
        return path

    def test_the_vectors_are_sealed_byte_for_byte(self):
        v = VECTORS["cipher"]
        keys = [export.cipher_key(k["id"], bytes.fromhex(k["master"])) for k in v["keys"]]
        for key, row in zip(keys, v["keys"]):
            self.assertEqual((key.file.hex(), key.nonce.hex()), (row["file_key"], row["nonce_key"]))
        self.assertEqual(json.loads(v["asset_keys"]), {str(k.id): k.file.hex() for k in keys})
        for f in v["files"]:
            plain, stored = base64.b64decode(f["plain_base64"]), base64.b64decode(f["stored_base64"])
            with self.subTest(f["case"]):
                self.assertEqual(export.seal(f["name"], plain, next(k for k in keys if k.id == f["key"])), stored)
                self.assertEqual(stored[5:17].hex(), f["nonce"])
                self.assertEqual(export.unseal(f["name"], stored, keys), plain)

    def test_the_nonce_follows_the_name_and_every_byte(self):
        key = export.cipher_key(1, bytes(range(32)))
        sealed = [export.seal(n, p, key) for n, p in (("p/000.bin", b"abc"), ("p/001.bin", b"abc"), ("p/000.bin", b"abd"), ("p/000.bin", b""))]
        self.assertEqual(len({s[5:17] for s in sealed}), 4)
        self.assertEqual(export.seal("p/000.bin", b"abc", key), sealed[0])
        self.assertEqual([len(s) for s in sealed], [36, 36, 36, 33])

    def test_what_does_not_open(self):
        key = export.cipher_key(1, bytes(range(32)))
        good = export.seal("p/000.bin", b"abc", key)
        self.assertTrue(export.only_with_the_key("p/000.bin", good, [key]))
        for at in range(len(good)):  # the header, the nonce, the text and the tag
            with self.subTest(at), self.assertRaises(ValueError):
                export.unseal("p/000.bin", good[:at] + bytes([good[at] ^ 1]) + good[at + 1:], [key])
        for name, data, keys in (("p/001.bin", good, [key]), ("p/000.bin", good[:32], [key]), ("p/000.bin", good[:-1], [key]), ("p/000.bin", b"", [key]),
                                 ("p/000.bin", good, [export.cipher_key(2, bytes(range(32)))]), ("p/000.bin", export.pack_bytes({}) * 9, [key])):
            with self.subTest(name), self.assertRaises(ValueError):
                export.unseal(name, data, keys)

    def test_a_stored_file_that_is_not_sealed_stops_the_check(self):
        good = export.pack_bytes({})
        self.keys(self.ONE)
        other = export.cipher_key(9, b"x" * 32)
        for data, why in ((good * 9, "p/000.bin|000.bin"), (b"SBE\x01\x01", "000.bin"), (export.seal("p/000.bin", good, other), "000.bin"),
                          (export.seal("p/001.bin", good, export.read_cipher(self.work)[0]), "000.bin")):
            with self.assertRaisesRegex(export.CannotCheck, why):
                export.check(self.snapshot(plain=True, p__000=data), self.work, {})

    def test_the_last_key_writes_and_all_of_them_open(self):
        self.keys(self.ONE)
        self.assertEqual(self.run_export(), 0, self.notes)
        self.assertRegex(self.lines[2], r"^snapshot: (\d+) files, \1 of \1 open only with the key, 0 hold a key or a personal pattern$")
        root = self.out / "assets" / export.NO_PREFIX
        first = self.tree(root)
        self.assertEqual({s[:5] for s in first.values()}, {b"SBE\x01\x01"})
        before = self.replies()
        self.keys(self.ONE, self.TWO)
        self.assertEqual(self.replies(), before)  # the old copy still opens
        self.assertEqual(self.run_export(), 0, self.notes)
        second = self.tree(root)
        self.assertEqual({s[:5] for s in second.values()}, {b"SBE\x01\x02"})
        self.assertEqual(self.replies(), before)
        self.assertFalse(set(first.values()) & set(second.values()))

    def test_one_changed_page_changes_one_file(self):
        self.keys(self.ONE)
        self.assertEqual(self.run_export(), 0, self.notes)
        first = self.tree(self.out / "assets")
        self.with_page("/account", html_page("<p>changed</p>"))
        self.assertEqual(self.run_export(), 0, self.notes)
        second = self.tree(self.out / "assets")
        self.assertEqual([p for p in second if first.get(p) != second[p]],
                         [f"{export.NO_PREFIX}/p/{export.digest_of('/account')[:3]}.bin"])

    def test_a_bad_key_file_is_refused_without_its_content(self):
        good, secret = "3c" * 32, "7e" * 32
        for lines in ([f"1 {secret[:-1]}"], [f"1 {secret[:-2]}zz"], [f"1 {secret.upper()}"], [f"0 {secret}"], [f"256 {secret}"], [f"01 {secret}"],
                      [f"1 {good}", f"1 {secret}"], [secret], [f"1  {secret}"], [""], [], [f"1 {'0' * 64}"], [f"1 {good}", "", f"2 {secret}"]):
            path = self.keys(*lines)
            with self.subTest(lines), self.assertRaisesRegex(ValueError, "site.cipher") as got:
                export.read_cipher(self.work)
            self.assertNotIn(secret[:20], str(got.exception).lower())
            with self.assertRaisesRegex(export.CannotCheck, "site.cipher"):
                export.check(self.snapshot(plain=True, p__000=b"x"), self.work, {})
        path.write_bytes(b"\xff\n")
        with self.assertRaisesRegex(ValueError, "site.cipher cannot be read"):
            export.read_cipher(self.work)

    def test_a_key_planted_in_a_page_is_held(self):
        self.keys(self.ONE, self.TWO)
        for key in export.read_cipher(self.work):
            for value in (key.master.hex(), key.file.hex(), key.nonce.hex(), key.file.hex().upper(), base64.b64encode(key.master).decode(),
                          base64.urlsafe_b64encode(key.nonce).decode().rstrip("=")):
                with self.subTest(value):
                    body = gzip.compress(html_page(f"<p>{value}</p>"))
                    got = export.check(self.snapshot(p__000=export.pack_bytes({"a" * 64: (HTML, body)})), self.work, {})
                    self.assertEqual((got.held, got.shut), (1, 1))
        self.with_page("/account", html_page(f"<p>{key.file.hex()}</p>"))
        self.assertEqual(self.run_export(), 1)
        self.assertIn(", 1 hold a key", self.lines[2])
        self.assertNotIn(key.file.hex(), " ".join(self.lines + self.notes))


class Parts(Base):
    """The check reads the files in parts, in several processes."""
    snapshot = Check.snapshot

    def many(self, count, planted):
        root = self.base / "snap" / export.NO_PREFIX / "p"
        root.mkdir(parents=True)
        for n in range(count):
            body = gzip.compress(html_page(f"<p>{planted.get(n, 'nothing')}</p>"), 9, mtime=0)
            (root / f"{n:03x}.bin").write_bytes(export.seal(f"p/{n:03x}.bin", export.pack_bytes({f"{n:03x}" + "a" * 61: (HTML, body)}),
                                                            export.ZERO_KEY))
        return root.parent.parent

    def test_a_planted_hit_is_found_in_every_part(self):
        size = export.PART
        count = 5 * size + 3
        at = [n for part in range(6) for n in (part * size, min(part * size + size, count) - 1)]  # the ends of each part
        planted = {n: (PERSON, KEY, KEY.encode().hex())[i % 3] for i, n in enumerate(at)}
        folder = self.many(count, planted)
        for jobs in (0, 3):
            got = export.check(folder, self.work, {}, jobs)
            self.assertEqual((got.files, got.held), (count, len(at)))
            self.assertEqual({h[0] for h in got.hits}, {f"{n:03x}.bin" for n in at})

    def test_a_part_that_reads_too_few_files_stops_the_check(self):
        real = export._check_files
        with mock.patch.object(export, "_check_files", lambda paths, *a: real(paths[1:], *a)), \
                self.assertRaisesRegex(export.CannotCheck, "not read"):
            export.check(self.many(3, {}), self.work, {})

    def test_a_listed_expression_is_found_whatever_is_beside_it(self):
        self.personal(["re:(?<![0-9a-z])zed(?![0-9a-z])", "re:q+x y", "word:abcd", "two words"])
        for n, (text, held) in enumerate((("Zed", 1), ("(zed)", 1), ("a/zed=b", 1), ("%7Azed zeds", 0), ("%20zed", 1), ("ze\u200bd", 1), ("zeds azed", 0),
                                          ("qqx y", 1), ("qx  y", 0), ("abcd.", 1), ("abcde", 0), ("Two Words", 1), ("two\nwords", 0))):
            got = export.check(self.snapshot(p__000=export.pack_bytes({"a" * 64: (HTML, gzip.compress(text.encode()))})), self.work, {})
            self.assertEqual(got.held, held, (n, text))


class Deployable(Base):
    PREFIX = "0123456789abcdef" * 2

    def test_only_an_export_under_the_set_folder_name_may_be_uploaded(self):
        path = self.work / "keys" / "site.prefix"

        def refused(why):
            with self.assertRaisesRegex(ValueError, why):
                export.deployable(self.work, self.out)
        self.assertEqual(self.run_export(), 0, self.notes)
        refused("missing or all zeros")
        path.write_text(export.NO_PREFIX)
        refused("missing or all zeros")
        path.write_text(self.PREFIX)
        refused("no key for the hosted copy")
        cipher = self.work / "keys" / "site.cipher"
        cipher.write_text(f"1 {'ab' * 32}\n")
        refused("under another folder name")
        cipher.unlink()
        self.assertEqual(self.run_export(), 0, self.notes)
        refused("no key for the hosted copy")
        cipher.write_text(f"1 {'ab' * 32}\n")
        refused("cannot be opened")  # written with the zero key
        self.assertEqual(self.run_export(), 0, self.notes)
        cipher.write_text(f"2 {'cd' * 32}\n")
        refused("the key 1, which is not in WORK/keys/site.cipher")
        cipher.write_text(f"1 {'ab' * 32}\n2 {'cd' * 32}\n")
        self.assertEqual(export.deployable(self.work, self.out), self.out / "assets")
        (self.out / "assets" / export.NO_PREFIX).mkdir()
        refused("under another folder name")
        (self.out / "state.json").unlink()
        refused("no finished export")


class Rules(Base):
    """The two rules that clear a hit of the personal list, by the kind of page."""
    ENTRY, WORD = "4821.7", "sampleword"  # made up
    LINE = "Sampleword, the gate is open."
    snapshot = Check.snapshot
    ACCOUNT = ("/account", "/today", "/upgrades", "/modes", "/modes/acct1/x.json")
    LORE = ("/lore", "/lore/line/5", "/lore/talk/7/a?g=m&page=2", "/glossary")

    def setUp(self):
        super().setUp()
        self.personal([PERSON, self.ENTRY, "word:" + self.WORD])

    def held(self, text, address, public=False, table=None):
        d = "a" * 64
        body = gzip.compress(html_page(text), 9, mtime=0)
        known = {} if address is None else {d: address}
        with mock.patch("gamelab.names.load_table", return_value=table):
            got = export.check(self.snapshot(p__000=export.pack_bytes({d: (HTML, body)})), self.work, known if public else {},
                               full={} if public else known, table="t")
        self.assertEqual(got.held, len({h[0] for h in got.hits}))
        return got.held, [r for _, r in got.cleared]

    def test_a_longer_number_passes_on_a_game_page_only(self):
        for number in ("14821.7", "4821.75", "94821.73"):
            for address in ("/line/4", "/stage/12?view=board", "/hero/9?q=2", "/heroes", "/stats", "/synergy"):
                self.assertEqual(self.held(f"<p>{number}</p>", address), (0, ["number"]), (number, address))
            for address in (*self.ACCOUNT, *self.LORE, "/", "/search", "/guide", "/lore/unlisted/3", "/new/3", "/stage/x", None):
                self.assertEqual(self.held(f"<p>{number}</p>", address), (1, []), (number, address))
            for address in self.LORE:
                self.assertEqual(self.held(f"<p>{number}</p>", address, public=True), (1, []), (number, address))

    def test_a_thousands_separator_joins_and_the_comma_of_a_list_does_not(self):
        self.personal(["word:821.7"])
        for text, held in (("3,214,821.7", 0), ("14,821.75", 0), ("3,21,821.7", 0), ("1234,821.7", 1), ("821.7,300", 1), (",821.7", 1)):
            self.assertEqual(self.held(f"<p>{text}</p>", "/line/4")[0], held, text)

    def test_the_entry_itself_fails_on_every_page(self):
        for text in ("<p>4821.7</p>", "<p>it is 4821.7 now</p>", "<b>x</b>4821.7<b>", "<p>It is 4821.7.</p>", '<p title="4821.7">x</p>',
                     "<p>1,4821.7,2</p>", "<p>4821.7,300</p>", "<p>v4821.7.2</p>", "<p>4821&#46;7</p>", '<a href="/x%204821.7">x</a>',
                     "<p>14821.7 and 4821.7</p>"):
            for address in ("/line/4", "/today", "/lore/line/5"):
                self.assertEqual(self.held(text, address), (1, []), (text, address))

    def test_the_unrounded_value_on_the_account_page_fails(self):
        self.assertEqual(self.held("<p>4821.74</p>", "/account"), (1, []))

    def test_a_whole_number_of_the_list_has_no_rule(self):
        self.personal(["48217777"])
        self.assertEqual(self.held("<p>1482177779</p>", "/stage/12"), (1, []))

    def allow(self, *texts):
        entry = next(p for p in export.load_patterns(self.work) if p.fold and p.sample == self.WORD)
        (self.work / "keys" / "hosting.allow").write_text(
            "".join(f"{export.allow_digest(entry, t)} game text\n" for t in texts), encoding="utf-8")

    def test_a_game_text_that_is_allowed(self):
        table, page = {"k": self.LINE}, f"<p>{self.LINE}</p>"
        self.assertEqual(self.held(page, "/lore/line/5", table=table), (1, []))
        self.allow(self.LINE)
        for public in (False, True):
            self.assertEqual(self.held(page, "/lore/line/5", public, table), (0, ["game text"]))
        self.assertEqual(self.held(f"<p><b>Guard:</b> {self.LINE}</p>", "/lore/line/5", table=table), (0, ["game text"]))
        for address in (*self.ACCOUNT, "/stage/12", "/", "/lore/unlisted/3", "/new/3", None):
            self.assertEqual(self.held(page, address, table=table), (1, []), address)
        for text in (page + "<p>Sampleword</p>", f"<p>By {self.LINE}</p>", f'<p title="{self.LINE}">x</p>',
                     page + f"<p>{PERSON}</p>", page + f"<p>{KEY}</p>"):
            self.assertEqual(self.held(text, "/lore/line/5", table=table)[0], 1, text)

    def test_an_allowed_text_must_be_in_the_language_table(self):
        self.allow(self.LINE)
        for table in (None, {}, {"k": self.LINE + " More."}, {"k": "Sampleword"}):
            with self.subTest(table), self.assertRaisesRegex(export.CannotCheck, "line 1: its text is not in the game's language table"):
                self.held("<p>x</p>", "/lore", table=table)
        self.allow("The gate is open.")  # in the table, but nothing of the list is in it
        with self.assertRaisesRegex(export.CannotCheck, "line 1"):
            self.held("<p>x</p>", "/lore", table={"k": "The gate is open."})

    def test_a_malformed_allow_file(self):
        for text in ("x\n", "a" * 64 + "\n"):
            (self.work / "keys" / "hosting.allow").write_text(text)
            with self.assertRaisesRegex(export.CannotCheck, "not a digest and a reason"):
                self.held("<p>x</p>", "/lore", table={"k": self.LINE})
        (self.work / "keys" / "hosting.allow").write_bytes(b"\xff\xfe")
        with self.assertRaisesRegex(export.CannotCheck, "cannot be read"):
            self.held("<p>x</p>", "/lore", table={"k": self.LINE})

    def test_the_export_says_what_each_rule_cleared(self):
        self.with_page("/stage/1", html_page("<p>14821.7</p>"))
        self.assertEqual(self.run_export(), 0, self.lines + self.notes)
        self.assertIn("  cleared by the number rule: 1 full replies of /stage", self.notes)
        self.with_page("/today", html_page("<p>14821.7</p>"))
        self.assertEqual(self.run_export(), 1)


class HostedPages(Base):
    def body(self, address, hosted=True):
        r = self.make()
        if not hosted:
            r.app.hosted = None
        return r._get(r.app, address)[2].decode()

    def test_the_stage_page_says_where_replays_run(self):
        live, copy = self.body("/stage/1", hosted=False), self.body("/stage/1")
        self.assertIn('id="replay"', live)
        self.assertIn('data-refresh="', live)
        self.assertIn("Running a team again works only on the site at home, not on this copy.", copy)
        for absent in ('id="replay"', "live.js", "site.js", "data-refresh"):
            self.assertNotIn(absent, copy)
        self.assertIn("/static/stage.js", copy)

    def test_the_stats_page_has_no_level_form(self):
        self.assertIn('name="lv"', self.body("/stats", hosted=False))
        copy = self.body("/stats")
        self.assertNotIn('name="lv"', copy)
        self.assertIn("Other levels and qualities can be compared on the site at home.", copy)

    def test_search_is_the_title_page_for_any_query(self):
        copy = self.body("/search")
        self.assertEqual(self.body("/search?q=x&kind=hero&page=99"), copy)
        self.assertIn('<script src="/static/search.js" defer=""></script>', copy)
        self.assertIn('action="/search"', self.body("/"))
        self.assertNotIn("search.js", self.body("/search", hosted=False))

    def test_home_reads_its_dates_by_the_readers_clock_and_does_not_refresh(self):
        live, copy = self.body("/", hosted=False), self.body("/")
        self.assertEqual((live.count("/static/live.js"), live.count("/static/when.js")), (1, 0))
        self.assertEqual((copy.count("/static/live.js"), copy.count("/static/when.js")), (0, 1))
        self.assertNotIn("data-refresh", copy)
        self.assertRegex(copy, r'<span data-when="age" data-at="\d+">')
        self.assertEqual(copy, self.body("/"))  # at one fixed time the copy is one page, byte for byte
        for address in ("/", "/lines"):
            self.assertFalse(export.is_public(address))

    def test_the_mode_and_day_pages_do_not_refresh(self):
        for address in ("/modes", "/today", "/upgrades"):
            self.assertIn("live.js", self.body(address, hosted=False), address)
            for absent in ("live.js", "data-refresh", "refreshes itself"):
                self.assertNotIn(absent, self.body(address), address)

    def test_the_upgrade_plan_is_read_at_the_time_of_the_export(self):
        r = self.make()
        with mock.patch.object(upgrades, "_reasons", side_effect=StopIteration) as asked, self.assertRaises(StopIteration):
            upgrades._body(r.app, ACCT, {"stamp": {}})
        self.assertEqual(asked.call_args.args[-1], NOW)

    def test_the_day_page_names_the_reset_time_and_the_browser_counts(self):
        folder = self.base / "today"
        folder.mkdir()
        (folder / f"{ACCT}-sheet.json").write_text(json.dumps(sheet()))
        real = self.make

        def make(_spec=None):
            r = real()
            r.app.today_root, r.app.site.name = folder, ACCT
            return r
        self.make = make
        live = self.body("/today", hosted=False)
        self.assertRegex(live, r'<p>Resets <span id="reset" data-at="\d+">at \d\d:\d\d UTC</span></p></header><div id="live"')  # outside of what live.js puts in anew
        self.assertRegex(live, r"<h2>Before the reset at \d\d:\d\d UTC</h2>")
        copy = self.body("/today")
        self.assertRegex(copy, r'<h2>Resets <span id="reset" data-at="\d+" data-only="\d+">at \d\d:\d\d UTC</span></h2>')
        self.assertIn('<script src="/static/reset.js" defer=""></script>', copy)
        self.assertNotIn("Resets in", copy)
        r = self.make()
        r.app.modes_now += 7200  # two hours later the page still says the same time
        found = re.findall(r"data-at=.*?</span>", r._get(r.app, "/today")[2].decode())
        self.assertEqual(found, re.findall(r"data-at=.*?</span>", copy))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_the_countdown_follows_the_readers_clock(self):
        script = (REPO_ROOT / "gamelab" / "web" / "static" / "reset.js").read_text(encoding="utf-8")
        for at, clock, shown, *only in ((0, 86400 * 9 + 79200, "in 2 h 0 min"), (0, 86400 * 9 + 86100, "in 5 min"), (0, 86400 * 9, "in 24 h 0 min"),
                                 (3600, 86400 * 9 + 7200, "in 23 h 0 min"), (7200, 86400 * 9 + 3540, "in 1 h 1 min"),
                                 (0, 86400 * 9 + 79200, "in 2 h 0 min", 86400 * 9), (0, 86400 * 10, "at", 86400 * 9)):  # a copy counts down on its own day alone
            page = (f'const box = {{textContent: "at", getAttribute: name => ({{"data-at": "{at}", "data-only": {json.dumps(str(only[0]) if only else None)}}})[name]}}; const document = {{getElementById: () => box}};'
                    f'const setInterval = () => 0; Date.now = () => {clock * 1000};\n{script}\nconsole.log(box.textContent)')
            got = subprocess.run(["node", "-e", page], capture_output=True, text=True, timeout=60)
            self.assertEqual((got.stdout.strip(), got.stderr), (shown, ""))

    def test_the_app_starts_no_job_and_no_refresh(self):
        r = self.make()
        self.assertIsNone(r.app.jobs)
        self.assertIsNone(r.app.refresher)


class HostedPictures(_ws.PictureView):
    """A hosted copy draws the best team and the other search's best: a picture for each saved team would pass the host's file limit."""

    def test_a_team_that_is_not_the_best_keeps_its_board(self):
        self.begin()
        for name, squares in (("b.json", [10, 9, 1, 8, 7]), ("c.json", [7, 9, 1, 8, 10]), ("d.json", [8, 9, 1, 7, 10])):
            self.template_file(name, (1, 2, 3, 4, 5), slots=squares)
        self.app.site.invalidate()
        data = self.app.site.stage(1)
        best = data["best"]
        two = {(c["file"], c["winner"]["rank"]) for c in (best, (data["other"] or {}).get("cand")) if c}
        rest = next(c for c in data["candidates"] if (c["file"], c["winner"]["rank"]) not in two)
        query = f"?team={pages.team_token(rest['file'], rest['winner']['rank'])}"
        live = self.page(query)
        self.assertIsNotNone(self.src(live), self.about(live)[-600:])
        self.app.hosted = "4 Oct 2024"
        body = self.page(query)
        self.assertIsNone(self.src(body))
        self.assertIn("<svg", body)
        self.assertIn("the hosted copy draws only the best team", body)
        self.assertIsNotNone(self.src(self.page().split("</section>")[0]))  # the best team's; the other search's follows


for _n in dir(_ws.PictureView):  # its helpers without its tests
    if _n.startswith("test") and _n not in vars(HostedPictures):
        setattr(HostedPictures, _n, None)
for _c in (Base, Export, Lore, Public, Check, Cipher, Parts, Deployable, Rules, HostedPages):
    for _n in dir(_ws.Matched):
        if _n.startswith("test"):
            setattr(_c, _n, None)
del _c, _n  # pytest would collect the class again under this name


class Cards(unittest.TestCase):
    def test_pictures_are_taken_over_and_the_live_folder_is_never_written(self):
        with tempfile.TemporaryDirectory() as d:
            live, own = Path(d) / "live", Path(d) / "own"
            for name in ("_stage/a.webp", "_stage/b.webp", "acct1/a.webp"):
                (live / name).parent.mkdir(parents=True, exist_ok=True)
                (live / name).write_bytes(name.encode())
            (live / "_stage" / "_index.json").write_text("{}")
            (own / "_stage").mkdir(parents=True)
            (own / "_stage" / "_index.json").write_text("{}")
            (own / "_stage" / "old.webp").write_bytes(b"old")
            export.seed_cards(live, own)
            self.assertEqual({str(p.relative_to(own)) for p in own.rglob("*") if p.is_file()},
                             {os.path.join("_stage", "a.webp"), os.path.join("_stage", "b.webp"), os.path.join("_stage", "old.webp"),
                              os.path.join("acct1", "a.webp")})
            export.prune_cards(own, ["/stage-card/a.webp", "/modes-card/acct1/b.webp", "/stage/1"])
            self.assertEqual([p.name for p in own.rglob("*") if p.is_file()], ["a.webp"])
            self.assertEqual(len([p for p in live.rglob("*") if p.is_file()]), 4)


class Pool(unittest.TestCase):
    def test_no_process_outlives_an_interrupt(self):
        with self.assertRaises(KeyboardInterrupt), export._pool(2, None, ()) as pool:
            running = [pool.submit(time.sleep, 60) for _ in range(4)]
            while not any(f.running() for f in running):
                time.sleep(0.01)
            processes = list(pool._processes.values())
            raise KeyboardInterrupt
        for p in processes:
            p.join(10)
            self.assertFalse(p.is_alive())


class Cli(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = web.main(["export", *argv])
        return code, out.getvalue(), err.getvalue()

    def work(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["GAMELAB_WORK_DIR"] = tmp.name
        return Path(tmp.name)

    def test_no_cache_exits_2_with_the_build_command(self):
        work = self.work()
        code, out, err = self.run_cli("--dir", str(work / "web"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("tools.web build", err)
        self.assertFalse((work / "hosting").exists())

    def test_another_version_of_the_cache_and_a_bad_prefix_exit_2(self):
        work = self.work()
        store.open_store(work / "web", upgrade=False).close()  # version 5
        self.assertEqual(self.run_cli("--dir", str(work / "web"))[0], 2)
        (work / "keys").mkdir()
        (work / "keys" / "site.prefix").write_text("x")
        self.assertIn("site.prefix", self.run_cli("--dir", str(work / "web"))[2])
        (work / "keys" / "site.prefix").unlink()
        (work / "keys" / "site.cipher").write_text(f"0 {'7e' * 32}\n")
        code, out, err = self.run_cli("--dir", str(work / "web"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("WORK/keys/site.cipher line 1", err)
        self.assertNotIn("7e7e", err)

    def test_the_whole_command_beside_an_open_cache(self):
        """The live site's connection stays open; the export writes below `hosting/` only."""
        work = self.work()
        db = store.open_store(work / "web")
        self.addCleanup(db.close)
        store.set_meta(db, pack_hash="", engine_digest="e")
        db.commit()
        (work / "keys").mkdir()
        (work / "keys" / "some.key").write_text(KEY)
        (work / "keys" / "account-seeds.txt").write_text("1\n")
        (work / "personal.list").write_text(PERSON + "\n")
        (work / "personal.list.seen").write_text(f"1 {2**62}\n")
        os.environ["GAMELAB_PERSONAL_LIST"] = str(work / "personal.list")

        def files():
            return {p: p.read_bytes() for p in work.rglob("*") if p.is_file() and work / "hosting" not in p.parents and not p.name.endswith("-shm")}
        before = files()
        with mock.patch("gamelab.accounts.require_adopted"):
            with mock.patch.object(export, "export", side_effect=KeyboardInterrupt):  # what SIGTERM raises
                self.assertEqual(self.run_cli("--dir", str(work / "web"))[:2], (1, ""))
            self.assertEqual([p.name for p in (work / "hosting").iterdir() if p.name != "cards"], [])
            code, out, err = self.run_cli("--dir", str(work / "web"), "--jobs", "0")
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out.splitlines()[2], SNAPSHOT.format(0))
        self.assertEqual(files(), before)
        self.assertEqual(sorted(p.name for p in (work / "hosting").iterdir() if p.name != "cards"),
                         ["addresses.jsonl", "assets", "state.json"])


if __name__ == "__main__":
    unittest.main()
