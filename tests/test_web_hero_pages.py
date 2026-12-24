"""gamelab.web.hero_pages on an invented heroes cache (invented names and numbers; no game files, no engine)."""
import http.client
import json
import re
import struct
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace

from gamelab.web import build, hero_pages, heroes, server, store

XSS = "<script>alert(1)</script>"
CJK = "[⺀-鿿]"


def point_rows(scale):
    out = []
    for lv, ep in [(l, 0) for l in heroes.LEVELS] + [(heroes.LEVEL_CAP, e) for e in heroes.EP_LEVELS if e]:
        out.append([lv, ep, lv * scale + ep, lv * scale, lv * 1.55 * scale + ep, 7.0 * scale])
    return out


def grid(scale=1, const=True):
    return {"base": {"ATK": 1.55 * scale, "HP": 7.0 * scale, "ARM": 12.0 if const else 0, "NOROW": 3.0, "ZERO": 0.0,
                     "bad-key": 4.0},
            "keys": ["ATK", "HP"], "rows": point_rows(scale)}


def profile(i, mq, name=None, **kw):
    doc = {"id": i, "codename": f"code{i}", "name": name or {"en": f"Hero{i}", "status": "en"},
           "title": {"en": f"Title{i}", "status": "en"}, "desc": {"en": f"Desc{i}", "status": "en"}, "tag": 1, "job": 2,
           "rarity": 3, "damage_type": "AD", "melee": True, "max_quality": mq, "gallery": True,
           "enable_time": 1704067200, "subs": [70]}
    doc.update(kw)
    return doc


def attr(key, has_row=True, tips="en", name=None, **kw):
    t = {"en": name or f"Name {key}", "status": tips}
    row = {"key": key, "has_row": has_row, "tips": t if has_row else {"en": "", "status": "empty"},
           "label": {"en": "Group", "status": "en"}, "description": {"en": f"About {key}", "status": "en"},
           "simpletips": {"en": "", "status": "empty"}, "decimal": 1, "display_rule": None, "is_display": True,
           "display_order": 5}
    row.update(kw)
    return row


def seed_heroes(db, banner=False):
    """Heroes 1 (max quality 3), 2 (max quality 2, name not translated) and 3 (max 2, no hero_stats) in `db`."""
    docs = [profile(1, 3), profile(2, 2, name={"en": "中文", "status": "miss"}, title={"en": "中文", "status": "miss"},
                                   tag=2, job=4), profile(3, 2, name={"en": XSS, "status": "en"}, rarity=5)]
    attrs = [attr("ATK", name=XSS, decimal=1, display_order=2), attr("HP", decimal=0, display_order=1,
                                                                   display_rule="${Value}%"),
             attr("ARM", decimal=0), attr("NOROW", has_row=False), attr("ZERO", tips="miss"),
             attr("bad-key", has_row=False)]
    with db:
        for d in docs:
            db.execute("INSERT INTO heroes VALUES (?, ?)", (d["id"], json.dumps(d)))
        for hid, mq, scale in ((1, 3, 1), (2, 2, 1), ):
            for q in range(1, mq + 1):
                db.execute("INSERT INTO hero_stats VALUES (?, ?, ?)", (hid, q, json.dumps(grid(scale * q))))
        for a in attrs:
            db.execute("INSERT INTO attrs VALUES (?, ?)", (a["key"], json.dumps(a)))
        for kind, rows in (("faction", [(1, "Alpha", "en"), (2, "另一", "miss")]), ("job", [(2, "Tank", "en"), (4, "Mage", "en")]),
                           ("rarity", [(3, "Epic", "en"), (5, "Rare", "en")]),
                           ("quality", [(1, "Q1", "en"), (2, "Q2", "en"), (3, "Q3", "en")])):
            db.executemany("INSERT OR REPLACE INTO names VALUES (?, ?, ?, ?, '')", [(kind, i, n, s) for i, n, s in rows])
        store.set_meta(db, pack_hash="p", engine_digest="e")


def tx(en, status="en"):
    return {"en": en, "status": status}


def skill(sid, slot, level, mn, ep, name="Strike", **kw):
    row = {"SkillID": sid, "Slot": slot, "DisplaySlot": slot, "SkillLevel": level, "SkillType": None, "CD": 3,
           "UnlockLevel": level * 10, "UnlockExclusive": -1, "UnlockMastery": -1, "UnlockAwakenLevel": 0,
           "UnlockSeasonLevel": 0, "UnlockByImba": False, "name": tx(name), "simple": tx("short"), "mn": mn, "ep": ep}
    row.update(kw)
    return row


def seed_skills(db):
    """Skills for heroes 1 and 2 (hero 3 has none) and a glossary: a tip, an attribute, a picture-only key."""
    hl = '<style=highlight>%s</style>'
    docs = {
        1: {"skills": [
            skill(11, 1, 1, tx("Hits for " + hl % "5" + " with <link=Alpha>Alpha</link>"),
                  tx("Hits for " + hl % "6" + ' with <link=Alpha>Alpha</link> and <link=Pic><sprite name="x">Pic</link>')),
            skill(12, 1, 2, tx("Hits for 7"), tx("Hits for 8")),
            skill(41, 4, 1, tx("Mastery text <color=#FF0000>up</color>"), tx("Mastery text EP"), name="Mastery",
                  UnlockMastery=1, UnlockLevel=1),
            skill(51, 5, 1, tx("untranslated", "miss"), tx("untranslated", "miss"), UnlockExclusive=0),
        ], "season": {"101": [skill(91, 7, 1, None, None, name="Season skill", UnlockSeasonLevel=5,
                                    text=tx("Season <link=ATK>ATK</link> text"))]}},
        2: {"skills": [skill(21, 1, 1, tx("Other hero A & B < C"), tx("Other hero EP"), name=XSS)], "season": {}},
    }
    for d in docs.values():
        for r in d["season"].get("101", []):
            r.pop("mn"), r.pop("ep")
    gl = {"Alpha": {"kind": "tip", "table": "SkillKeywords.DisplayTips", "pic": "a/b.png", "en": "Alpha tip", "status": "en"},
          "ATK": {"kind": "tip", "table": "UnitAttr.SkillDesTips", "pic": None, "en": "Attack tip", "status": "en"},
          "Pic": {"kind": "picture", "table": None, "pic": "p/q.png", "en": "", "status": "empty"}}
    with db:
        for hid, d in docs.items():
            db.execute("INSERT INTO hero_skills VALUES (?, ?)", (hid, json.dumps(d)))
        for k, v in gl.items():
            db.execute("INSERT INTO glossary VALUES (?, ?)", (k, json.dumps(v)))


class Fmt(unittest.TestCase):
    def test_fmt_attr(self):
        f = hero_pages.fmt_attr
        self.assertEqual(f(None, 1, None), "-")
        self.assertEqual(f(1234.5678, 1, None), "1,234.5")  # floor, not round
        self.assertEqual(f(0.99, 0, None), "0")
        self.assertEqual(f(1234567.9, 0, None), "1,234,567")
        self.assertEqual(f(1.8730160805002117e+19, 0, None), "{:,}".format(int(1.8730160805002117e+19)))  # in full
        self.assertEqual(f(12.5, 1, "${Value}%"), "12.5%")
        self.assertEqual(f(12.5, 1, "no template"), "12.5")
        self.assertEqual(f(1234567.891, None, None), "1.23457e+06")  # a key with no row
        self.assertEqual(f(float("inf"), 1, None), "-")
        self.assertEqual(f(-1.5, 0, None), "-2")  # the client floors: -1.5 -> -2

    def test_text_and_labels(self):
        self.assertEqual(hero_pages.text_html({"en": "x", "status": "miss"}), '<span class="muted">%s</span>' % hero_pages.NOT_TRANSLATED)
        self.assertEqual(hero_pages.text_html({"en": "a<b", "status": "en"}), "a&lt;b")
        self.assertEqual(hero_pages.text_html({"en": "", "status": "empty"}), "-")
        self.assertEqual(hero_pages.text_html(None), "-")
        self.assertEqual(hero_pages.hero_label({"id": 5, "codename": "cc", "name": {"en": "N", "status": "placeholder"}}),
                         "cc (id 5)")
        self.assertEqual(hero_pages.release(None), "-")
        self.assertEqual(hero_pages.release(1704067200), "2024-01-01 UTC")


def png_bytes(w=3, h=2):
    """A valid w x h RGB PNG built in code (no game picture)."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class Base(unittest.TestCase):
    banner = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = store.open_store(self.tmp.name, check_same_thread=False)
        self.addCleanup(self.db.close)
        self.seeded()
        site = SimpleNamespace(pack="p" if not self.banner else "other", engine="e")
        self.app = server.App(self.db, site, self.tmp.name)
        self.srv = server.make_server(self.app, 0)
        t = threading.Thread(target=self.srv.serve_forever, args=(0.01,), daemon=True)  # 0.01: shutdown waits one poll
        t.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), t.join()))

    def seeded(self):
        seed_heroes(self.db)
        seed_skills(self.db)

    def get(self, path, method="GET"):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        c.putrequest(method, path, skip_host=True)
        c.putheader("Host", f"127.0.0.1:{self.srv.server_port}")
        c.endheaders()
        r = c.getresponse()
        body = r.read().decode("utf-8", "replace")
        c.close()
        return r.status, body

    def page(self, path):
        status, body = self.get(path)
        self.assertEqual(status, 200, path)
        return body


class Heroes(Base):
    def test_list_filters_and_unknown_filter_ids(self):
        body = self.page("/heroes")
        self.assertIn("3 of 3 heroes", body)
        self.assertIn("Hero1", body)
        self.assertIn("code2 (id 2)", body)  # name not translated: codename and id
        self.assertIn("Alpha", body)
        self.assertIn("3 of 3 heroes", self.page("/heroes?faction=99&job=abc&rarity="))  # unknown ids are ignored
        self.assertIn("1 of 3 heroes", self.page("/heroes?faction=1&job=2&rarity=3"))
        self.assertIn("1 of 3 heroes", self.page("/heroes?rarity=5"))
        self.assertIn("0 of 3 heroes", self.page("/heroes?job=4&rarity=5"))

    def test_nothing_chinese_and_everything_escaped(self):
        for path in ("/heroes", "/hero/1", "/hero/2", "/hero/3", "/stats", "/stats?sort=ATK", "/glossary", "/hero/1?text=mn"):
            body = self.page(path)
            self.assertNotRegex(body, CJK, path)
            self.assertNotIn(XSS, body, path)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", self.page("/heroes"))
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", self.page("/stats"))  # an attribute name

    def test_empty_table_names_the_build_command(self):
        with self.db:
            for t in ("heroes", "hero_stats", "attrs"):
                self.db.execute(f"DELETE FROM {t}")
        for path in ("/heroes", "/stats"):
            self.assertIn("tools.web build --part heroes", self.page(path))
        self.assertEqual(self.get("/hero/1")[0], 404)


class HeroPage(Base):
    def test_404s(self):
        for path in ("/hero/abc", "/hero/999", "/hero/", "/hero/1/2", "/hero/-1", f"/hero/{'9' * 40}"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_profile_and_grid(self):
        body = self.page("/hero/1")
        for want in ("Hero1", "Title1", "Desc1", "code1", "Alpha", "Tank", "Epic", "melee", "2024-01-01 UTC",
                     "Stats at quality 3", "Level 240", "Season level 3000 (hero level 300)", 'href="/stats#attr-ATK"',
                     "Fixed values", "All 6 attributes", '<form method="get" action="/hero/1">'):
            self.assertIn(want, body)
        # columns follow DisplayOrder: HP (1) before ATK (2); HP uses its rule, ATK floors to 1 decimal
        self.assertLess(body.index('attr-HP'), body.index('attr-ATK'))
        self.assertIn("21%", body)  # HP at quality 3, level 1: 7 * 3 -> "21" with the ${Value}% rule
        self.assertIn("4.6", body)  # ATK 1.55 * 3 = 4.65 floors to 4.6
        self.assertNotIn("Fixed values</h3><table><tr><td><a href=\"/stats#attr-ZERO", body)  # a zero never shows there

    def test_quality_parameter_falls_back_to_max_quality(self):
        for path in ("/hero/1", "/hero/1?q=0", "/hero/1?q=18", "/hero/1?q=abc", "/hero/1?q="):
            self.assertIn("Stats at quality 3", self.page(path), path)
        self.assertIn("Stats at quality 2", self.page("/hero/1?q=2&q=1"))  # given twice: the first value
        self.assertIn("Stats at quality 1", self.page("/hero/1?q=1"))
        body = self.page("/hero/2?q=17")  # max quality 2 never shows quality 17
        self.assertIn("Stats at quality 2", body)
        self.assertNotIn("quality 17", body)

    def test_hero_without_stats_is_a_message_not_a_500(self):
        body = self.page("/hero/3")
        self.assertIn("no stats in the cache: run the build", body)
        self.assertIn("&lt;script&gt;", body)  # its name, escaped

    def test_not_translated_text(self):
        body = self.page("/hero/2")
        self.assertIn(hero_pages.NOT_TRANSLATED, body)  # the title
        self.assertIn("code2 (id 2)", body)

    def test_none_values_show_a_dash(self):
        g = grid()
        g["rows"][0][4] = None
        with self.db:
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=1 AND quality=3", (json.dumps(g),))
        self.assertRegex(self.page("/hero/1"), r'<td class="n">-</td>')

    def test_key_that_is_not_an_identifier_gets_no_anchor(self):
        g = grid()
        g["keys"] = ["ATK", "bad-key"]
        for r in g["rows"]:
            r[5] = 1.0
        with self.db:
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=1 AND quality=3", (json.dumps(g),))
        body = self.page("/hero/1")
        self.assertNotIn("attr-bad-key", body)
        self.assertIn("bad-key", body)
        self.assertNotIn('id="attr-bad-key"', self.page("/stats"))


class Skills(Base):
    def test_slot_groups_levels_unlocks_and_names(self):
        body = self.page("/hero/1")
        for want in ("<h2>Skills</h2>", "Slot 1</h3>", "Slot 4 (mastery)", "Slot 5 (exclusive weapon)", "Season 101 skills",
                     "Slot 7 (season)", "level 10", "level 20", "mastery level 1", "exclusive weapon level 0",
                     "season level 5", "Mastery", "Season skill"):
            self.assertIn(want, body, want)
        self.assertLess(body.index("Slot 1</h3>"), body.index("Slot 4 (mastery)"))
        self.assertLess(body.index("Hits for 8"), body.index("Mastery text"))  # slot 1 rows come before slot 4

    def test_text_variant_defaults_to_ep_and_other_values_give_ep(self):
        ep = self.page("/hero/1")
        self.assertIn("with the season (EP) state on", ep)
        self.assertIn("Mastery text EP", ep)
        self.assertNotIn("Mastery text <span", ep)
        mn = self.page("/hero/1?text=mn")
        self.assertIn('Mastery text <span class="enh">up</span>', mn)
        self.assertNotIn("Mastery text EP", mn)
        for v in ("x", "", "EP", "mn&text=ep"):
            self.assertIn("Mastery text EP", self.page("/hero/1?text=" + v) if v != "mn&text=ep" else
                          self.page("/hero/1?text=ep"), v)
        self.assertIn("Mastery text EP", self.page("/hero/1?text=zzz"))

    def test_rich_text_links_and_markup(self):
        body = self.page("/hero/1")
        self.assertIn('<b class="hl">6</b>', body)
        self.assertIn('<a class="kw" href="/glossary#k-Alpha">Alpha</a>', body)
        self.assertIn('<a class="kw" href="/glossary#k-Pic">', body)  # a link to a picture key with its inner sprite
        self.assertNotIn("<sprite", body)
        self.assertNotIn("&lt;style", body)

    def test_a_miss_text_shows_the_note_never_the_source(self):
        body = self.page("/hero/1")
        self.assertIn(hero_pages.NOT_TRANSLATED, body)
        self.assertNotIn("untranslated", body)

    def test_an_unknown_tag_shows_nothing(self):
        d = json.loads(self.db.execute("SELECT json FROM hero_skills WHERE hero=1").fetchone()[0])
        d["skills"][0]["ep"] = tx("a<blink>b</blink>c")
        with self.db:
            self.db.execute("UPDATE hero_skills SET json=? WHERE hero=1", (json.dumps(d),))
        body = self.page("/hero/1")
        self.assertIn("abc", body)
        self.assertNotIn("blink", body)

    def test_a_hero_with_no_skills_row_says_so(self):
        self.assertIn("no skills in the cache", self.page("/hero/3"))

    def test_escaped(self):
        body = self.page("/hero/2?text=mn")
        self.assertIn("Other hero A &amp; B &lt; C", body)  # text is escaped
        self.assertNotIn("<script", body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)  # the skill name is escaped

    def test_head_and_post_on_the_new_page(self):
        status, body = self.get("/glossary", "HEAD")
        self.assertEqual((status, body), (200, ""))
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        c.request("POST", "/glossary", body=b"{}", headers={"Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 405)
        c.close()


class Glossary(Base):
    def test_entries_anchors_and_kinds(self):
        body = self.page("/glossary")
        for want in ('<a id="k-Alpha"></a>', '<a id="k-ATK"></a>', '<a id="k-Pic"></a>', "Alpha tip", "Attack tip",
                     "SkillKeywords.DisplayTips", "UnitAttr.SkillDesTips", hero_pages.NO_TEXT, "picture"):
            self.assertIn(want, body, want)

    def test_a_picture_entry_never_emits_an_image_or_its_path(self):
        body = self.page("/glossary") + self.page("/hero/1")
        for bad in ("<img", "p/q.png", "a/b.png", "src="):
            self.assertNotIn(bad, body, bad)

    def test_unsafe_key_gets_no_anchor_and_text_is_escaped(self):
        with self.db:
            self.db.execute("INSERT INTO glossary VALUES (?, ?)", ('a"><script>', json.dumps(
                {"kind": "tip", "table": "x", "pic": None, "en": XSS, "status": "en"})))
        body = self.page("/glossary")
        self.assertNotIn("<script>", body)
        self.assertNotIn('id="k-a', body)

    def test_none_entry_and_not_translated_tip(self):
        with self.db:
            self.db.execute("INSERT INTO glossary VALUES ('Nope', ?)", (json.dumps(
                {"kind": "none", "table": None, "pic": None, "en": "", "status": "empty"}),))
            self.db.execute("INSERT INTO glossary VALUES ('Ph', ?)", (json.dumps(
                {"kind": "tip", "table": "x", "pic": None, "en": "中文", "status": "placeholder"}),))
        body = self.page("/glossary")
        self.assertIn("no text in the client", body)
        self.assertIn(hero_pages.NOT_TRANSLATED, body)
        self.assertNotRegex(body, CJK)

    def test_empty_glossary_names_the_build_command(self):
        with self.db:
            self.db.execute("DELETE FROM glossary")
        self.assertIn("tools.web build --part skills", self.page("/glossary"))

    def test_the_glossary_is_loaded_once_per_app(self):
        self.page("/hero/1")
        self.page("/hero/1?text=mn")
        self.page("/glossary")
        first = self.app.glossary_cache
        with self.db:
            self.db.execute("DELETE FROM glossary")  # a second read would see nothing
        self.assertIn("Alpha tip", self.page("/glossary"))
        self.assertIs(self.app.glossary_cache, first)

    def test_nav_has_the_glossary_link(self):
        self.assertIn('<a href="/stats">Stats</a><a href="/glossary">Glossary</a>', self.page("/hero/1"))


class GlossaryPictures(Base):
    """WEB-6: the glossary page shows a keyword's picture when the art folder holds it (seed: `Pic` is picture-only with
    `p/q.png`, `Alpha` is a tip with `a/b.png`)."""

    def setUp(self):
        super().setUp()
        self.art = Path(self.tmp.name) / "art"
        self.app.art_root = self.art

    def put(self, rel, data):
        f = self.art / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)

    def test_picture_only_with_its_file_shows_the_image_and_no_text_sentence(self):
        self.put("p/q.png", png_bytes(5, 4))
        body = self.page("/glossary")
        self.assertIn('<img class="kwpic" src="/pic/Pic" alt="picture of keyword Pic" width="5" height="4">', body)
        self.assertIn("the client shows this picture and no text", body)
        self.assertNotIn(hero_pages.NO_TEXT, body)

    def test_picture_only_without_a_valid_file_says_so_and_has_no_img(self):
        body = self.page("/glossary")  # file absent
        self.assertIn(f"{hero_pages.NO_TEXT}; the picture is not in the local art folder", body)
        self.assertNotIn("<img", body)
        self.put("p/q.png", b"not a png at all")  # present but not a PNG
        self.app.glossary_cache = None
        body = self.page("/glossary")
        self.assertIn("the picture is not in the local art folder", body)
        self.assertNotIn("<img", body)

    def test_a_present_file_the_server_refuses_says_refused_not_missing(self):
        from gamelab.web import server
        for data in (b"\x00" * 100, png_bytes() + b"\x00" * server.MAX_PIC, b"\x89PNG\r\n\x1a\n"):
            self.put("p/q.png", data)  # garbage, over 4 MiB, an 8-byte signature only: the page must not raise
            body = self.page("/glossary")
            self.assertIn(hero_pages.REFUSED_PIC, body)
            self.assertNotIn(hero_pages.NO_PIC, body.split("Pic</td>")[1].split("</tr>")[0])
            self.assertNotIn("<img", body)

    def test_tip_with_a_picture_has_text_and_image_or_text_and_note(self):
        self.put("a/b.png", png_bytes())
        body = self.page("/glossary")
        self.assertIn("Alpha tip", body)
        self.assertIn('src="/pic/Alpha"', body)
        (self.art / "a" / "b.png").unlink()
        body = self.page("/glossary")
        self.assertIn("Alpha tip", body)
        self.assertNotIn('src="/pic/Alpha"', body)
        self.assertIn("the picture is not in the local art folder", body)

    def test_tip_without_a_picture_and_kind_none_are_unchanged(self):
        with self.db:
            self.db.execute("INSERT INTO glossary VALUES ('Nope', ?)", (json.dumps(
                {"kind": "none", "table": None, "pic": None, "en": "", "status": "empty"}),))
        self.app.glossary_cache = None
        body = self.page("/glossary")
        self.assertIn("Attack tip", body)
        self.assertIn("no text in the client", body)
        self.assertNotIn("local art folder", body.split("Attack tip")[1].split("</tr>")[0])
        self.assertNotIn("local art folder", body.split("no text in the client")[0].rsplit("<tr>", 1)[1])


class Stats(Base):
    def test_default_point_and_glossary(self):
        body = self.page("/stats")
        self.assertIn("Quality 3, Level 240", body)
        for want in ('id="attr-ATK"', 'id="attr-HP"', "no client name", hero_pages.NOT_TRANSLATED, "About HP",
                     "Stored points: level 1, 10", "season level 50, 100"):
            self.assertIn(want, body)
        self.assertNotIn('id="attr-bad-key"', body)
        self.assertIn("abbreviates", body)

    def test_point_not_on_the_grid_shows_the_default(self):
        for path in ("/stats?lv=241&ep=0", "/stats?lv=10&ep=50", "/stats?lv=abc", "/stats?q=99&lv=300&ep=51"):
            self.assertIn("Level 240", self.page(path), path)
        self.assertIn("Season level 500 (hero level 300)", self.page("/stats?lv=300&ep=500"))
        self.assertIn("Quality 2, Level 10", self.page("/stats?q=2&lv=10&ep=0"))

    def test_heroes_below_the_quality_show_a_dash(self):
        body = self.page("/stats?q=3")
        row2 = re.search(r'<tr><td><a href="/hero/2">.*?</tr>', body).group(0)
        self.assertEqual(row2.count('<td class="n">-</td>'), row2.count('<td class="n">'))
        self.assertNotRegex(re.search(r'<tr><td><a href="/hero/1">.*?</tr>', body).group(0), r'<td class="n">-</td>')

    def order(self, query):
        return [int(i) for i in re.findall(r'href="/hero/(\d+)"', self.page("/stats" + query))]

    def test_sort_unknown_key_falls_back_to_power_and_ties_sort_by_id(self):
        base = self.order("?q=2")
        self.assertEqual(self.order("?q=2&sort=nonsense"), base)
        with self.db:  # hero 1 and 2 at quality 2: equal grids, so equal power
            self.db.execute("UPDATE hero_stats SET json=(SELECT json FROM hero_stats WHERE hero=1 AND quality=2) "
                            "WHERE hero=2 AND quality=2")
        self.assertEqual(self.order("?q=2&sort=power&desc=1")[:2], [1, 2])
        self.assertEqual(self.order("?q=2&sort=power&desc=0")[:2], [1, 2])  # ties by id either way
        self.assertEqual(self.order("?q=2&sort=zzz")[:2], [1, 2])

    def test_sort_by_attribute_direction(self):
        self.assertEqual(self.order("?q=3&sort=ATK&desc=1")[0], 1)  # hero 2 has no quality 3: listed last
        self.assertEqual(self.order("?q=3&sort=ATK&desc=1")[1:], [2, 3])  # no quality 3 grid: by id after the others
        with self.db:  # make hero 2 stronger at quality 2: ATK differs
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=2 AND quality=2", (json.dumps(grid(5)),))
        self.assertEqual(self.order("?q=2&sort=ATK&desc=1")[:2], [2, 1])
        self.assertEqual(self.order("?q=2&sort=ATK&desc=0")[:2], [1, 2])


class Protocol(Base):
    def test_head_post_and_banner(self):
        for path in ("/heroes", "/hero/1", "/stats"):
            status, body = self.get(path, "HEAD")
            self.assertEqual((status, body), (200, ""), path)
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
            c.request("POST", path, body=b"{}", headers={"Content-Type": "application/json"})
            self.assertEqual(c.getresponse().status, 405, path)
            c.close()

    def test_nav_links_on_the_old_pages_too(self):
        self.assertIn('<a href="/heroes">Heroes</a><a href="/stats">Stats</a>', self.page("/hero/1"))


class Banner(Base):
    banner = True

    def test_banner_on_each_page(self):
        for path in ("/heroes", "/hero/1", "/stats", "/glossary"):
            self.assertIn("another pack hash", self.page(path), path)


if __name__ == "__main__":
    unittest.main()
