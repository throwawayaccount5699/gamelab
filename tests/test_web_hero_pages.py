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
from unittest import mock
from urllib.parse import parse_qs

from gamelab.web import account_pages, art, hero_pages, heroes, server, store, ui
from tests.web_nav import nav_links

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
        self.assertEqual(hero_pages.plain({"en": "x", "status": "miss"}), hero_pages.NOT_TRANSLATED)
        self.assertEqual(hero_pages.plain({"en": "a<b", "status": "en"}), "a<b")
        self.assertIsNone(hero_pages.plain({"en": "", "status": "empty"}))
        self.assertIsNone(hero_pages.plain(None))
        self.assertEqual(hero_pages.hero_label({"id": 5, "codename": "cc", "name": {"en": "N", "status": "placeholder"}}),
                         "cc (id 5)")
        self.assertEqual(hero_pages.release(None), None)
        self.assertEqual(hero_pages.release(1704067200), "1 Jan 2024")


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


def chosen(filters, name):
    """{label: (count, address)} of a row of links, and the label that is on."""
    (row,) = [f for f in filters if f["name"] == name]
    return {o["label"]: (o["count"], o["href"]) for o in row["options"]}, next(o["label"] for o in row["options"] if o["on"])


class Heroes(Base):
    def props(self, **query):
        return hero_pages.heroes_doc(self.app, {k: [v] for k, v in query.items()})["props"]

    def shown(self, **query):
        got = self.props(**query)
        return got["count"], [h["id"] for h in got["heroes"]]

    def test_list_filters_and_unknown_filter_ids(self):
        got = self.props()
        self.assertEqual((got["count"], got["of"], got["clear"], got["pager"], got["account"]), (3, 3, None, None, None))
        self.assertEqual([h["name"] for h in got["heroes"]], [XSS, "code2 (id 2)", "Hero1"])  # name not translated: codename and id
        self.assertEqual({k: got["heroes"][2][k] for k in ("id", "faction", "job", "own")}, {"id": 1, "faction": "Alpha", "job": "Tank", "own": None})
        self.assertEqual(self.shown(faction="99", job="abc", rarity="")[0], 3)  # unknown ids are ignored
        self.assertEqual(self.shown(faction="1", job="2", rarity="3"), (1, [1]))
        self.assertEqual(self.shown(rarity="5"), (1, [3]))
        none = self.props(job="4", rarity="5")
        self.assertEqual((none["count"], none["clear"]), (0, "/heroes"))
        self.assertIn("No hero matches these filters.", self.page("/heroes?job=4&rarity=5"))

    def test_each_filter_value_has_its_count_beside_the_others_and_one_with_none_is_no_link(self):
        rows = self.props(rarity="3")["filters"]
        self.assertEqual([r["name"] for r in rows], ["Faction", "Class", "Rarity"])
        self.assertEqual(chosen(rows, "Faction"), ({"All": ("2", "/heroes?rarity=3"), "Alpha": ("1", "/heroes?faction=1&rarity=3"),
                                                    "faction 2": ("1", "/heroes?faction=2&rarity=3")}, "All"))
        self.assertEqual(chosen(rows, "Rarity"), ({"All": ("3", "/heroes"), "Epic": ("2", "/heroes?rarity=3"), "Rare": ("1", "/heroes?rarity=5")}, "Epic"))
        self.assertEqual(chosen(self.props(rarity="5")["filters"], "Class")[0]["Mage"], ("0", None))

    def test_a_hero_has_a_portrait_and_a_faction_its_mark_when_the_files_are_there(self):
        self.app.art = json.loads(art.art_meta({1: {"icon": "a.png", "faction": "f.png"}, 2: {"icon": "gone.png"}}, {}, {}, 0))
        self.app.art_root = Path(self.tmp.name) / "art"
        self.app.art_root.mkdir()
        for name in ("a.png", "f.png"):
            (self.app.art_root / name).write_bytes(png_bytes())
        got = self.props()
        self.assertEqual({h["id"]: (h["face"], h["icon"]) for h in got["heroes"]}, {1: ("/art/unit/1", "/art/faction/1"), 2: (None, None), 3: (None, None)})
        self.assertEqual({o["label"]: o.get("icon") for o in got["filters"][0]["options"]}["All"], None)
        self.assertEqual(hero_pages.hero_doc(self.app, 1, {})["props"]["face"], "/art/unit/1")
        self.assertEqual({h["id"]: h["face"] for h in hero_pages.stats_doc(self.app, {})["props"]["heroes"]["rows"]}, {1: "/art/unit/1", 2: None, 3: None})

    def test_fifty_heroes_a_page_and_a_page_past_the_end_is_the_last(self):
        with self.db:
            for i in range(100, 200):
                self.db.execute("INSERT INTO heroes VALUES (?, ?)", (i, json.dumps(profile(i, 2))))
        doc = hero_pages.heroes_doc(self.app, {"page": ["2"], "faction": ["1"]})
        self.assertEqual((doc["title"], len(doc["props"]["heroes"]), doc["props"]["count"]), ("Heroes, page 2", 50, 102))
        self.assertEqual(doc["props"]["pager"], {"page": 2, "last": 3, "previous": "/heroes?faction=1", "next": "/heroes?faction=1&page=3", "jumps": [
            {"page": 1, "href": "/heroes?faction=1"}, {"page": 2, "href": "/heroes?faction=1&page=2"}, {"page": 3, "href": "/heroes?faction=1&page=3"}]})
        for page, there in (("99", 3), ("0", 1), ("-1", 1), ("x", 1)):
            self.assertEqual(self.props(page=page)["pager"]["page"], there, page)

    def test_what_the_account_says_of_each_hero_is_a_column_and_a_filter(self):
        own = {1: {"state": "owned", "text": "Quality 3, level 120"}, 2: {"state": "hired", "text": "Hired until 5 Jan"}}
        fresh = {"line": [{"text": "From your login today."}], "warning": None, "reasons": [], "sources": []}
        with mock.patch.object(account_pages, "known", lambda app, names: {"label": "Main account", "fresh": fresh, "own": own}):
            got = self.props()
            self.assertEqual([h["own"]["text"] for h in got["heroes"]], ["Not owned", "Hired until 5 Jan", "Quality 3, level 120"])
            self.assertEqual(chosen(got["filters"], "On your account"), ({"All": ("3", "/heroes"), "Owned": ("1", "/heroes?account=owned"),
                                                                         "Not owned": ("2", "/heroes?account=not")}, "All"))
            self.assertEqual(self.shown(account="owned"), (1, [1]))
            self.assertEqual(self.shown(account="not"), (2, [3, 2]))
            self.assertIn("Main account", self.page("/heroes"))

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


class HeroBase(Base):
    def props(self, query="", hero=1):
        return hero_pages.hero_doc(self.app, hero, parse_qs(query))["props"]


def link_of(options):
    """{label: address} of a row of links, and the label that is on."""
    return {o["label"]: o["href"] for o in options}, next(o["label"] for o in options if o["on"])


class HeroPage(HeroBase):
    def test_404s(self):
        for path in ("/hero/abc", "/hero/999", "/hero/", "/hero/1/2", "/hero/-1", f"/hero/{'9' * 40}"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_profile_and_grid(self):
        got = self.props()
        self.assertEqual((got["name"], got["title"], got["text"]), ("Hero1", "Title1", "Desc1"))
        self.assertEqual(got["facts"], [["Faction", "Alpha"], ["Class", "Tank"], ["Rarity", "Epic"], ["Damage", "Physical"], ["Range", "Melee"],
                                        ["Released", "1 Jan 2024"], ["Highest quality", "Q3"]])
        self.assertEqual(got["made"], {"codename": "code1", "units": "70", "gallery": True})
        stats = got["stats"]
        # columns follow DisplayOrder: HP (1) before ATK (2); HP uses its rule, ATK floors to 1 decimal
        self.assertEqual(stats["all"]["head"], ["Power", "Name HP", XSS])
        self.assertEqual(len(stats["all"]["rows"]), heroes.POINTS)
        self.assertEqual(stats["all"]["rows"][-1]["point"], "Season level 3000 (hero level 300)")
        self.assertEqual([c["text"] for c in stats["all"]["rows"][0]["cells"]], ["3", "21%", "4.6"])
        self.assertEqual([(v["name"], v["value"]["text"]) for v in stats["fixed"]], [("Name ARM", "12")])
        self.assertEqual([v["name"] for v in stats["first"]], ["Name HP", XSS, "Name ARM"])
        self.assertEqual({v["name"] for v in stats["unnamed"]["first"]}, {"NOROW", "ZERO", "bad-key"})  # no name in the game: details
        self.assertIn('href="/stats#attr-ATK"', self.page("/hero/1"))

    def test_the_levels_shown_first_are_those_next_to_the_owners_own(self):
        def near(level, ep):
            return [(r[0], r[1]) for r in hero_pages.near(point_rows(1), level, ep)]
        self.assertEqual(near(240, 0), [(230, 0), (240, 0), (250, 0), (260, 0)])
        self.assertEqual(near(245, 0), [(230, 0), (240, 0), (250, 0), (260, 0)])
        self.assertEqual(near(333, 222), [(300, 150), (300, 200), (300, 250), (300, 300)])
        self.assertEqual(near(333, 0), [(290, 0), (300, 0), (300, 50), (300, 100)])
        self.assertEqual(near(1, 0), [(1, 0), (10, 0), (20, 0)])
        self.assertEqual(near(300, 2999), [(300, 2900), (300, 2950), (300, 3000)])
        self.assertEqual([r["point"] for r in self.props()["stats"]["near"]["rows"]], ["Level 230", "Level 240", "Level 250", "Level 260"])

    def test_quality_parameter_falls_back_to_max_quality_and_says_so(self):
        for q in ("0", "18", "abc"):
            got = self.props(f"q={q}")
            self.assertEqual((got["quality"]["shown"], got["asked"]), (3, f"Quality {q} is not stored. This is Q3."))
        for q in ("", "q="):
            self.assertEqual((self.props(q)["quality"]["shown"], self.props(q)["asked"]), (3, None))
        self.assertEqual(self.props("q=2&q=1")["quality"]["shown"], 2)  # given twice: the first value
        self.assertEqual(self.props("q=1")["quality"]["name"], "Q1")
        self.assertEqual(self.props("q=17", hero=2)["quality"]["shown"], 2)  # max quality 2 never shows quality 17

    def test_the_owners_quality_comes_first_and_each_choice_keeps_the_others(self):
        from gamelab.web import account_pages as ap
        own = {"state": "owned", "text": "Quality 2, level 120", "quality": 2, "level": 120, "season_level": 0}
        fresh = {"line": [{"text": "From your login today."}], "warning": None, "reasons": [], "sources": []}
        with mock.patch.object(ap, "known", lambda app, names: {"label": "Main account", "fresh": fresh, "own": {1: own}}):
            got = self.props("text=mn&g=f")
            self.assertEqual(got["quality"]["shown"], 2)
            self.assertEqual(link_of(got["quality"]["options"]), ({"Q1": "/hero/1?q=1&text=mn&g=f#stats", "Q2": "/hero/1?text=mn&g=f#stats",
                                                                  "Q3": "/hero/1?q=3&text=mn&g=f#stats"}, "Q2"))
            near = [r["point"] for r in got["stats"]["near"]["rows"]]
            self.assertEqual((len(near), near[1]), (4, f"Level {own['level']}"))  # the level below the owner's, the owner's, two above
        self.assertEqual(link_of(self.props("q=2&text=mn&g=f")["skills"]["options"]), (
            {"In the season": "/hero/1?q=2&g=f#skills", "Outside the season": "/hero/1?q=2&text=mn&g=f#skills"}, "Outside the season"))

    def test_every_section_has_an_id_that_a_link_lands_on(self):
        page = self.page("/hero/1")
        for part in ("account", "skills", "stats", "stories", "pairs"):
            self.assertIn(f' id="{part}"', page)
            self.assertIn(f'href="#{part}"', page)

    def test_hero_without_stats_is_a_message_not_a_500(self):
        self.assertIsNone(self.props(hero=3)["stats"])
        body = self.page("/hero/3")
        self.assertIn("The numbers of this hero at this quality have not been read yet.", body)
        self.assertIn("&lt;script&gt;", body)  # its name, escaped

    def test_not_translated_text(self):
        got = self.props(hero=2)
        self.assertEqual((got["title"], got["name"]), (hero_pages.NOT_TRANSLATED, "code2 (id 2)"))

    def test_none_values_show_a_dash(self):
        g = grid()
        g["rows"][0][4] = None
        with self.db:
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=1 AND quality=3", (json.dumps(g),))
        self.assertEqual(self.props()["stats"]["all"]["rows"][0]["cells"][2]["text"], "-")

    def test_a_column_without_a_name_in_the_game_stands_in_the_details(self):
        g = grid()
        g["keys"] = ["ATK", "bad-key"]
        for r in g["rows"]:
            r[5] = 1.0
        with self.db:
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=1 AND quality=3", (json.dumps(g),))
        stats = self.props()["stats"]
        self.assertEqual((stats["all"]["head"], stats["unnamed"]["grid"]["head"]), (["Power", XSS], ["bad-key"]))
        self.assertNotIn("attr-bad-key", self.page("/hero/1"))  # no identifier, no anchor
        self.assertNotIn("attr-bad-key", self.page("/stats"))


class Skills(HeroBase):
    def group(self, slot, query="", hero=1):
        return next(g for g in self.props(query, hero)["skills"]["groups"] if g["slot"] == slot)

    def test_slot_groups_levels_unlocks_and_names(self):
        got = self.props()["skills"]
        self.assertEqual([(g["slot"], g["name"], [(r["level"], r["unlock"]) for r in g["rows"]]) for g in got["groups"]], [
            ("Slot 1", "Strike", [("1", "level 10"), ("2", "level 20")]), ("Slot 4 (mastery)", "Mastery", [("1", "level 1, mastery level 1")]),
            ("Slot 5 (exclusive weapon)", "Strike", [("1", "level 10, exclusive weapon level 0")])])
        (season,) = got["seasons"]
        self.assertEqual((season["name"], season["groups"][0]["slot"], season["groups"][0]["name"], season["groups"][0]["rows"][0]["unlock"]),
                         ("season 101", "Slot 7 (season)", "Season skill", "level 10, season level 5"))
        store.set_meta(self.db, seasons=json.dumps({"101": {"title": "First Tale", "name": "Season 1"}}))
        self.assertEqual(self.props()["skills"]["seasons"][0]["name"], "First Tale")

    def test_rows_of_one_slot_with_other_names_keep_their_own(self):
        d = json.loads(self.db.execute("SELECT json FROM hero_skills WHERE hero=1").fetchone()[0])
        d["skills"][1]["name"] = tx("Blow")
        with self.db:
            self.db.execute("UPDATE hero_skills SET json=? WHERE hero=1", (json.dumps(d),))
        self.assertEqual((self.group("Slot 1")["name"], [r["name"] for r in self.group("Slot 1")["rows"]]), (None, ["Strike", "Blow"]))

    def test_text_variant_defaults_to_ep_and_other_values_give_ep(self):
        mastery = "Slot 4 (mastery)"
        for query in ("", "text=x", "text=", "text=EP", "text=ep"):
            self.assertEqual((self.props(query)["skills"]["shown"], self.group(mastery, query)["rows"][0]["text"]), ("ep", ["Mastery text EP"]), query)
        self.assertEqual(self.group(mastery, "text=mn")["rows"][0]["text"], ["Mastery text ", {"kind": "enhanced", "nodes": ["up"]}])

    def test_rich_text_links_and_markup(self):
        body = self.page("/hero/1")
        self.assertIn('<b class="hl">6</b>', body)
        self.assertIn('<a class="kw" href="/glossary#k-Alpha">Alpha</a>', body)
        self.assertIn('<a class="kw" href="/glossary#k-Pic">', body)  # a link to a picture key with its inner sprite
        self.assertNotIn("<sprite", body)
        self.assertNotIn("&lt;style", body)

    def test_a_miss_text_shows_the_note_never_the_source(self):
        self.assertEqual(self.group("Slot 5 (exclusive weapon)")["rows"][0]["text"], [{"kind": "muted", "nodes": [hero_pages.NOT_TRANSLATED]}])
        self.assertNotIn("untranslated", self.page("/hero/1"))

    def test_an_unknown_tag_shows_nothing(self):
        d = json.loads(self.db.execute("SELECT json FROM hero_skills WHERE hero=1").fetchone()[0])
        d["skills"][0]["ep"] = tx("a<blink>b</blink>c")
        with self.db:
            self.db.execute("UPDATE hero_skills SET json=? WHERE hero=1", (json.dumps(d),))
        self.assertIn("abc", self.page("/hero/1"))

    def test_a_hero_with_no_skills_row_says_so(self):
        self.assertIsNone(self.props(hero=3)["skills"])
        self.assertIn("The skills of this hero have not been read yet.", self.page("/hero/3"))
        self.assertIn("tools.web build --part skills", self.page("/hero/3"))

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
    def store(self, key, **entry):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO glossary VALUES (?, ?)", (key, json.dumps(
                {"kind": "tip", "table": "x", "pic": None, "en": "", "status": "empty", **entry})))
        self.app.glossary_cache = None

    def props(self):
        doc = hero_pages.glossary_doc(self.app)
        ui.render(doc)
        return doc["props"]

    def test_an_entry_is_its_text_at_its_address_and_nothing_internal(self):
        body = self.page("/glossary")
        for want in ('id="k-Alpha"', 'id="k-ATK"', 'id="k-Pic"', "Alpha tip", "Attack tip", "Without a name in the game"):
            self.assertIn(want, body, want)
        text = json.dumps(hero_pages.glossary_doc(self.app))
        for bad in ("SkillKeywords", "UnitAttr", '"kind": "tip"', "table", "p/q.png", "a/b.png"):
            self.assertNotIn(bad, body + text, bad)
        words = re.sub(r"<[^>]*>", " ", body)
        self.assertNotIn("ATK", words)

    def test_entries_with_a_word_come_first_by_letter(self):
        self.store("Zz", en="It burns.", status="en", word="burning")
        self.store("Aa", en="It is cold.", status="en", word="Bitter cold")
        self.store("Mm", en="It hides.", status="en", word="cover")
        p = self.props()
        self.assertEqual([(w["word"], w["key"]) for w in p["words"]], [("Bitter cold", "Aa"), ("Burning", "Zz"), ("Cover", "Mm")])
        self.assertEqual([n["key"] for n in p["nameless"]], ["ATK", "Alpha", "Pic"])
        body = self.page("/glossary")
        self.assertIn('<a href="#k-Aa">B</a><a href="#k-Mm">C</a></div>', body)
        self.assertIn('<div id="k-Zz"><dt>Burning</dt><dd><p>It burns.</p></dd></div>', body)

    def test_unsafe_key_gets_no_anchor_and_text_is_escaped(self):
        self.store('a"><script>', en=XSS, status="en")
        body = self.page("/glossary")
        self.assertNotIn("<script>", body)
        self.assertNotIn('id="k-a', body)

    def test_an_entry_with_neither_text_nor_picture_is_left_out(self):
        self.store("Nope", kind="none")
        self.store("Ph", en="中文", status="placeholder")
        body = self.page("/glossary")
        self.assertNotIn("k-Nope", body)
        self.assertNotIn("k-Ph", body)
        self.assertNotRegex(body, CJK)

    def test_empty_glossary_names_the_build_command_to_the_owner_alone(self):
        with self.db:
            self.db.execute("DELETE FROM glossary")
        self.assertIn("tools.web build --part skills", self.page("/glossary"))
        self.app.public = True
        self.assertIsNone(self.props()["command"])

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
        links = nav_links(self.page("/hero/1"))
        self.assertEqual((links["Compare heroes"], links["Glossary"]), ("/stats", "/glossary"))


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

    def entries(self):
        self.app.glossary_cache = None
        doc = hero_pages.glossary_doc(self.app)
        return {n["key"]: n for n in doc["props"]["nameless"]}, ui.render(doc)

    def test_a_picture_with_its_file_is_shown(self):
        self.put("p/q.png", png_bytes(5, 4))
        self.put("a/b.png", png_bytes())
        got, body = self.entries()
        self.assertEqual(got["Pic"], {"key": "Pic", "picture": {"width": 5, "height": 4}})
        self.assertIn('<img src="/pic/Pic" alt="Picture of this rule" width="5" height="4" loading="lazy"/>', body)
        self.assertEqual((got["Alpha"]["text"], got["Alpha"]["picture"].keys()), (["Alpha tip"], {"width", "height"}))

    def test_a_picture_that_is_missing_or_refused_is_said_and_has_no_img(self):
        from gamelab.web import server
        for data in (None, b"not a png at all", b"\x00" * 100, png_bytes() + b"\x00" * server.MAX_PIC, b"\x89PNG\r\n\x1a\n"):
            if data is not None:
                self.put("p/q.png", data)
            got, body = self.entries()
            self.assertEqual(got["Pic"], {"key": "Pic", "missing": True})
            self.assertNotIn("<img", body)
            self.assertIn("Its picture is not stored here.", body)
            self.assertNotIn("missing", got["ATK"])  # it has no picture to miss


class Stats(Base):
    def props(self, query="", app=None):
        return hero_pages.stats_doc(app or self.app, parse_qs(query))["props"]

    def test_the_default_level_and_the_attributes(self):
        got = self.props()
        self.assertEqual((got["point"], got["asked"], got["sort"], got["desc"]), ("Q3, level 240", [], "power", True))
        self.assertEqual([(a["id"], a["name"], a["group"], a["text"]) for a in got["attributes"]], [
            ("attr-HP", "Name HP", "Group", "About HP"), ("attr-ATK", XSS, "Group", "About ATK"), ("attr-ARM", "Name ARM", "Group", "About ARM")])
        keys = {k["key"]: k for k in got["keys"]}
        self.assertEqual(keys["HP"], {"id": None, "key": "HP", "name": "Name HP", "shown": "yes", "decimals": "0", "rule": "${Value}%"})
        self.assertEqual((keys["NOROW"]["name"], keys["NOROW"]["id"]), ("no client name", "attr-NOROW"))
        self.assertEqual((keys["ZERO"]["name"], keys["ZERO"]["id"]), (hero_pages.NOT_TRANSLATED, "attr-ZERO"))
        self.assertIsNone(keys["bad-key"]["id"])

    def test_the_levels_to_choose_are_the_stored_ones_and_a_copy_has_none(self):
        choose = self.props()["choose"]
        self.assertEqual([o["value"] for o in choose["qualities"]], ["3", "2", "1"])
        self.assertEqual([[o["value"] for o in choose[k]][:3] for k in ("levels", "seasons")], [["1", "10", "20"], ["s50", "s100", "s150"]])
        page = self.page("/stats?q=2&lv=s500&sort=HP&desc=0")
        for want in ('<option value="s500" selected="">500</option>', '<option value="2" selected="">Q2</option>', 'name="sort" value="HP"', 'name="desc" value="0"'):
            self.assertIn(want, page)
        self.app.hosted = "2 Jan"
        self.assertIsNone(self.props()["choose"])
        self.assertIn("Other levels and qualities can be compared on the site at home.", self.page("/stats"))

    def test_a_level_that_is_not_stored_is_named_with_the_one_that_is_shown(self):
        for query, words in (("lv=241&ep=0", "Level 241"), ("lv=10&ep=50", "Season level 50 at hero level 10"), ("lv=abc", "Level abc"), ("lv=s51", "Season level 51"),
                             ("ep=51&lv=300", "Season level 51"), ("ep=100", "Season level 100 at hero level ")):
            got = self.props(query)
            self.assertEqual((got["point"], got["asked"]), ("Q3, level 240", [f"{words} is not stored. This is level 240."]), query)
        self.assertEqual(self.props("q=99")["asked"], ["Quality 99 is not stored. This is Q3."])
        for query, point in (("lv=300&ep=500", "Q3, season level 500 (hero level 300)"), ("lv=s500", "Q3, season level 500 (hero level 300)"),
                             ("q=2&lv=10&ep=0", "Q2, level 10")):
            self.assertEqual((self.props(query)["point"], self.props(query)["asked"]), (point, []), query)

    def test_heroes_below_the_quality_show_a_dash(self):
        rows = {r["id"]: r["cells"] for r in self.props("q=3")["heroes"]["rows"]}
        self.assertEqual({c["text"] for c in rows[2]}, {"-"})
        self.assertNotIn("-", {c["text"] for c in rows[1]})

    def test_the_sorted_column_is_marked_and_every_link_keeps_the_level_and_the_quality(self):
        head = {c["label"]: (c["order"], c["href"]) for c in self.props("q=2&lv=s500&sort=HP&desc=0")["heroes"]["head"]}
        self.assertEqual(head, {"Power": (None, "/stats?q=2&lv=s500"), "Name HP": ("ascending", "/stats?q=2&lv=s500&sort=HP"),
                                XSS: (None, "/stats?q=2&lv=s500&sort=ATK")})
        self.assertEqual([(c["order"], c["href"]) for c in self.props()["heroes"]["head"]][0], ("descending", "/stats?desc=0"))
        self.assertIn('aria-sort="ascending"><a href="/stats?q=2&amp;lv=s500&amp;sort=HP">', self.page("/stats?q=2&lv=s500&sort=HP&desc=0"))

    def test_a_large_number_is_short_and_has_its_full_form(self):
        attrs = hero_pages.load_attrs(self.db)
        self.assertEqual(hero_pages.attr_number(attrs, "HP", 1234567.5), {"text": "1234K%", "full": "1,234,567%"})
        self.assertEqual(hero_pages.attr_number(attrs, "power", 249710.4), {"text": "249K", "full": "249,710"})
        self.assertEqual(hero_pages.attr_number(attrs, "HP", 99999.5), {"text": "99,999%", "full": None})
        self.assertEqual(hero_pages.attr_number(attrs, "HP", float("inf"))["text"], "-")
        self.assertEqual(hero_pages.attr_number(attrs, "NOROW", 1499.5), {"text": "1,499.5", "full": None})

    def test_an_attribute_without_a_name_stands_in_the_details(self):
        g = grid()
        g["keys"] = ["ATK", "NOROW"]
        with self.db:
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=1 AND quality=3", (json.dumps(g),))
        got = self.props()
        self.assertEqual([[c["label"] for c in got[t]["head"]] for t in ("heroes", "unnamed")], [["Power", XSS], ["NOROW"]])

    def order(self, query):
        return [r["id"] for r in self.props(query)["heroes"]["rows"]]

    def test_sort_unknown_key_falls_back_to_power_and_ties_sort_by_id(self):
        self.assertEqual(self.order("q=2&sort=nonsense"), self.order("q=2"))
        with self.db:  # hero 1 and 2 at quality 2: equal grids, so equal power
            self.db.execute("UPDATE hero_stats SET json=(SELECT json FROM hero_stats WHERE hero=1 AND quality=2) "
                            "WHERE hero=2 AND quality=2")
        self.assertEqual(self.order("q=2&sort=power&desc=1")[:2], [1, 2])
        self.assertEqual(self.order("q=2&sort=power&desc=0")[:2], [1, 2])  # ties by id either way
        self.assertEqual(self.order("q=2&sort=zzz")[:2], [1, 2])

    def test_sort_by_attribute_direction(self):
        self.assertEqual(self.order("q=3&sort=ATK&desc=1"), [1, 2, 3])  # no quality 3 grid: by id after the others
        with self.db:  # make hero 2 stronger at quality 2: ATK differs
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=2 AND quality=2", (json.dumps(grid(5)),))
        self.assertEqual(self.order("q=2&sort=ATK&desc=1")[:2], [2, 1])
        self.assertEqual(self.order("q=2&sort=ATK&desc=0")[:2], [1, 2])


class Protocol(Base):
    def test_head_post_and_banner(self):
        for path in ("/heroes", "/hero/1", "/stats"):
            status, body = self.get(path, "HEAD")
            self.assertEqual((status, body), (200, ""), path)
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
            c.request("POST", path, body=b"{}", headers={"Content-Type": "application/json"})
            self.assertEqual(c.getresponse().status, 405, path)
            c.close()

    def test_the_wide_stats_table_has_a_box_of_its_own(self):
        g = grid()
        g["keys"], g["rows"] = ["ATK", "HP", "ARM", "NAMED"], [[*r, 1.0, 2.0] for r in g["rows"]]
        with self.db:
            self.db.execute("UPDATE hero_stats SET json=? WHERE hero=1 AND quality=3", (json.dumps(g),))
            self.db.execute("INSERT INTO attrs VALUES ('NAMED', ?)", (json.dumps(attr("NAMED")),))
        self.assertEqual(self.page("/hero/1").count('<div class="wide"><table class="data"><thead><tr><th scope="col">Level</th>'), 2)

    def test_nav_links_on_the_old_pages_too(self):
        links = nav_links(self.page("/hero/1"))
        self.assertEqual((links["Heroes"], links["Compare heroes"]), ("/heroes", "/stats"))


class Banner(Base):
    banner = True

    def test_banner_on_each_page(self):
        for path in ("/heroes", "/hero/1", "/stats"):
            self.assertIn("before the last change of the game", self.page(path), path)
        self.assertNotIn("before the last change of the game", self.page("/glossary"))


class QualityNames(Base):
    def test_qualities_of_one_name_have_a_number_in_it(self):
        with self.db:
            self.db.execute("DELETE FROM names WHERE kind='quality'")
            self.db.executemany("INSERT INTO names (kind, id, name, status) VALUES ('quality', ?, ?, 'en')", [(1, "Rare"), (2, "Peak"), (3, "Peak")])
        self.assertEqual(hero_pages.quality_names(self.db), {1: "Rare", 2: "Peak 1", 3: "Peak 2"})


if __name__ == "__main__":
    unittest.main()
