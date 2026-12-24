"""gamelab.web.stage_cards on a made-up cache, card tables, templates and hero records: no game data, no drawing."""
import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab.paths import REPO_ROOT
from gamelab.web import levels, mode_cards, stage_cards, store
from gamelab.web.mode_cards import CardUnavailable
from tests.test_card_rules import rec, tables
from tests.test_web_levels import NUMBERS
from tools import redraw_cards

SQUARES = {"1": [-8, -11], "7": [-7, -10], "8": [-6, -10], "9": [-5, -10]}
FOES = [{"tid": 55, "cell": [3, 4]}, {"tid": 56, "cell": [4, 4]}]
TEMPLATE = {"hero_slots": [8, 9], "pets": [[12, 1]], "artifact": [900, 4]}
MATCHED = {"verdict": "matched", "units": [["hero", 1, 7], ["hero", 2, 8], ["pet", 12, 1]], "template": (900, 3),
           "hero_blobs": None}
NO_RUN = {"verdict": "no run", "units": None, "template": None, "hero_blobs": None}
TITLE = "Some Stage"


def cand(slots=None, artifact=None, level=None, wins=2, damage=10, rank=1, inputs=None, now=None):
    return {"entry": {"inputs": {"template_hash": "h1", **(inputs or {})}},
            "winner": {"order": [1, 2], "slots": slots, "artifact": artifact, "level": level, "wins": wins, "seeds": 2,
                       "damage": damage, "rank": rank}, "now": now}


class Cards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        (self.base / "art").mkdir()
        (self.base / "web").mkdir()
        self.db = store.open_store(self.base / "site")
        self.addCleanup(self.db.close)
        t = tables()
        for tid in (1, 2, 55, 56):
            t["unit"][str(tid)] = {"icon": "u.png", "battle_icon": False, "tag": 1, "sub": []}
        t["pets_rule"] = {"4": True}
        self.tables = t
        self.write("card_tables.json", t)
        self.write("card_templates.json", {"version": 1, "templates": {"h1": TEMPLATE}})
        self.db.execute("INSERT INTO stages VALUES (101, 7, 3, 2, 'regular AFK', 'left', 'ASSUMED', 1001, 4, 55)")
        self.db.execute("INSERT INTO enemies VALUES (101, ?)", (json.dumps({"units": FOES}),))
        self.db.executemany("INSERT INTO names VALUES (?,?,?,?,?)", [
            ("unit", 1, "Heroa", "en", "h1"), ("unit", 55, "中文名", "miss", "c55")])
        roster = {t_: rec(tid=t_) for t_ in (1, 2)}
        store.set_meta(self.db, account_levels=json.dumps(levels.doc([(100, "fold", roster)], NUMBERS, {4: True})))
        self.db.commit()
        self.app = SimpleNamespace(db=self.db, squares=dict(SQUARES), art_root=self.base / "art",
                                   card_tables_path=self.base / "web" / "card_tables.json")

    def write(self, name, doc):
        (self.base / "web" / name).write_text(json.dumps(doc), encoding="utf-8")

    def card(self, c=None, match=NO_RUN, title=TITLE, **kw):
        return stage_cards.card_for(self.app, kw.pop("stage", 101), c or cand(), match, title, **kw)

    def reason(self, c=None, match=NO_RUN, **kw):
        with self.assertRaises(CardUnavailable) as got:
            self.card(c, match, **kw)
        return str(got.exception)

    @staticmethod
    def rows(card):
        return [(u["kind"], u["tid"], u["slot"], u["cell"]) for u in card["units"]]

    def test_a_matched_team_stands_as_its_stored_battle(self):
        card, info = self.card(match=MATCHED)
        self.assertEqual(self.rows(card), [("hero", 1, 7, [-7, -10]), ("hero", 2, 8, [-6, -10]), ("pet", 12, 1, [-8, -11])])
        self.assertEqual((info["squares"], info["pets"], info["artifact"]["level"]), ("battle", "battle", 3))

    def test_a_team_with_its_own_slots(self):
        card, info = self.card(cand(slots=[9, 7, 8]))
        self.assertEqual(self.rows(card)[:2], [("hero", 1, 9, [-5, -10]), ("hero", 2, 7, [-7, -10])])
        self.assertEqual((info["squares"], self.rows(card)[2][2]), ("winner", 8))

    def test_a_template_team_takes_its_squares_pets_and_artifact(self):
        card, info = self.card()
        self.assertEqual(self.rows(card), [("hero", 1, 8, [-6, -10]), ("hero", 2, 9, [-5, -10]), ("pet", 12, 1, [-8, -11])])
        self.assertEqual((info["squares"], info["pets"]), ("template", "template"))
        self.assertEqual((card["artifact"]["id"], card["artifact"]["level"]), (900, 4))
        self.write("card_tables.json", dict(self.tables, pets_rule={"4": False}))
        self.app.mode_cards = None
        card, info = self.card()
        self.assertEqual(([u["kind"] for u in card["units"]], info["pets"]), (["hero", "hero"], "none"))

    def test_a_template_team_without_the_files_it_needs(self):
        path = self.base / "web" / "card_templates.json"
        self.write("card_templates.json", {"version": 2, "templates": {"h1": TEMPLATE}})
        self.assertEqual(self.reason(), stage_cards.BUILD)
        path.write_text("{", encoding="utf-8")
        self.assertEqual(self.reason(), stage_cards.BUILD)
        path.unlink()
        self.assertEqual(self.reason(), stage_cards.BUILD)
        self.assertEqual(self.card(match=MATCHED)[1]["squares"], "battle")  # a matched team needs no template
        self.write("card_templates.json", {"version": 1, "templates": {}})
        self.assertEqual(self.reason(), str(redraw_cards.Skip("no_template", "h1")))
        self.write("card_templates.json", {"version": 1, "templates": {"h1": TEMPLATE}})
        self.write("card_tables.json", dict(self.tables, pets_rule={}))
        self.app.mode_cards = None
        self.assertEqual(self.reason(), stage_cards.BUILD)

    def test_what_cannot_be_built_is_unavailable(self):
        self.assertEqual(self.reason(cand(inputs={"what_if": {"a": 1}})), str(redraw_cards.Skip("what_if")))
        c = cand()
        c["winner"]["order"] = [1, 3]
        self.assertEqual(self.reason(c), str(redraw_cards.Skip("no_record", "3")))  # no hero record
        self.assertEqual(self.reason(c={"entry": None, "winner": {}}), "TypeError")  # a broken candidate
        self.db.execute("DELETE FROM enemies")
        self.assertEqual(self.reason(), str(redraw_cards.Skip("no_enemies")))
        self.assertIn("999", self.reason(stage=999, match=MATCHED))  # not in the cache
        self.app.squares = None
        self.assertIn("squares", self.reason())
        self.app.squares = dict(SQUARES)
        self.db.execute("DELETE FROM meta WHERE key='account_levels'")
        self.assertIn("login list", self.reason())
        self.app.card_tables_path = self.base / "web" / "missing.json"
        self.assertIn("card_tables.json", self.reason())
        self.app.art_root = None
        self.assertTrue(self.reason())
        del self.app.card_tables_path  # then the tables path itself comes from the missing art folder
        self.assertEqual(self.reason(), "TypeError")

    def test_no_id_or_cjk_name_reaches_the_card(self):
        self.tables["names"]["unit"]["56"] = "中文名"
        self.write("card_tables.json", self.tables)
        card, _ = self.card()
        self.assertEqual([e["name"] for e in card["enemies"]], ["an unnamed unit"] * 2)
        del self.tables["names"]["unit"]["2"]  # card_rules then gives the id as name and label
        self.write("card_tables.json", self.tables)
        self.app.mode_cards = None
        hero = self.card()[0]["units"][1]
        self.assertEqual((hero["name"], hero["label"]), ("an unnamed unit", "an unnamed unit"))

    def test_title_result_and_levels(self):
        card, _ = self.card()
        self.assertEqual((card["title"], card["result"]), (TITLE, None))
        own = card["units"][0]["look"]["level"]
        self.assertIsNotNone(own)
        got = self.card(levels={1: "777"})[0]["units"]
        self.assertEqual((got[0]["look"]["level"], got[1]["look"]["level"]), ("777", own))
        self.assertIsNone(self.card(levels={1: None, 2: None})[0]["units"][0]["look"]["level"])

    def test_the_card_is_redraw_cards_own_but_for_the_web_changes(self):
        card, info = self.card(match=MATCHED)
        ctx = redraw_cards.Ctx(mode_cards._maker(self.app).tables(self.app.card_tables_path, self.app.art_root),
                               {k: tuple(v) for k, v in SQUARES.items()}, levels.load(self.db), {101: FOES},
                               {101: (3, 2, True)}, {"h1": TEMPLATE})
        theirs, their_info = redraw_cards.picture(ctx, 101, cand()["entry"], cand()["winner"], MATCHED)
        theirs = copy.deepcopy(theirs)
        theirs.update(title=TITLE, result=None)
        for e in theirs["enemies"]:
            e["name"] = "an unnamed unit"
        self.assertEqual(card, theirs)
        self.assertEqual({k: v for k, v in info.items() if k != "artifact"}, their_info)

    def test_the_digest_follows_what_the_picture_shows(self):
        def digest(c=None, match=NO_RUN, **kw):
            return mode_cards.digest(self.card(c, match, **kw)[0])
        base = digest(cand(slots=[8, 9, 1], artifact=900, level=4))
        self.assertEqual(base, digest(cand(slots=[8, 9, 1], artifact=900, level=4, wins=1, damage=99, rank=5, now={"wins": 0})))
        changed = [digest(cand(slots=[7, 9, 1], artifact=900, level=4)),
                   digest(cand(slots=[8, 9, 1], artifact=901, level=4)),
                   digest(cand(slots=[8, 9, 1], artifact=900, level=5)),
                   digest(cand(slots=[8, 9, 1], artifact=900, level=4), levels={1: "9"}),
                   digest(cand(slots=[8, 9, 1], artifact=900, level=4), title="Other")]
        self.db.execute("UPDATE enemies SET json=?", (json.dumps({"units": FOES[:1]}),))
        changed.append(digest(cand(slots=[8, 9, 1], artifact=900, level=4)))
        self.assertEqual(len({base, *changed}), 7)

    def test_building_a_template_card_loads_no_lupa_host_protobuf_or_pil(self):
        self.db.commit()
        code = """
import json, sqlite3, sys
from pathlib import Path
from types import SimpleNamespace
from gamelab.web import stage_cards
base = Path(sys.argv[1])
app = SimpleNamespace(db=sqlite3.connect(base / "site" / "site.db"), squares=json.loads(sys.argv[2]), art_root=base / "art",
                      card_tables_path=base / "web" / "card_tables.json")
card, info = stage_cards.card_for(app, 101, json.loads(sys.argv[3]), json.loads(sys.argv[4]), "t")
assert info["squares"] == "template"
print([m for m in ("lupa", "gamelab.sim.host", "google.protobuf", "PIL") if m in sys.modules])
"""
        got = subprocess.run([sys.executable, "-c", code, str(self.base), json.dumps(SQUARES), json.dumps(cand()),
                              json.dumps(NO_RUN)], cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual((got.returncode, got.stdout), (0, "[]\n"), got.stderr)

    def test_count_prints_the_line_and_the_reasons(self):
        bad = cand(inputs={"template_hash": "h9"})
        self.app.site = SimpleNamespace(stages_saved=lambda: [101], match=lambda entry, w: NO_RUN,
                                        stage=lambda s: {"candidates": [cand(), bad]})
        lines, ok = stage_cards.count(self.app)
        self.assertTrue(ok)
        self.assertEqual(lines[0], "stage cards: 1 of 1 best teams and 1 of 2 saved teams build a design A card from the cache "
                                   "files; best teams' squares: stored battle 0, the result's own 0, the search's starting "
                                   "formation 1")
        self.assertIn("1 x ", lines[1])
        self.app.site.stage = lambda s: {"candidates": [bad]}
        self.assertFalse(stage_cards.count(self.app)[1])


if __name__ == "__main__":
    unittest.main()
