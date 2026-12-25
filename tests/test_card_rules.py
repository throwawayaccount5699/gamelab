"""tools.card_rules on hand-made tables: made-up ids and paths, no game data, no lupa, no PIL."""
import subprocess
import sys
import unittest

from tools import card_rules as cr
from tools.card_rules import CardError


def tables():
    return {
        "knight_max": 240, "gem_suit_min": {"1": 4, "2": 4}, "exclusive": [1],
        "gem": {"1": [3, 0], "2": [5, 0], "3": [9, 0], "4": [12, 0], "5": [6, 7], "6": [6, 7], "7": [6, 7], "8": [6, 8],
                "9": [2, 7], "10": [6, 7], "11": [7, 9]},
        "gem_icon": {"5": "x/logo7.png", "6": "x/logo7.png", "7": "x/logo7.png", "8": "x/logo8.png", "10": "", "11": ""},
        "series_name": {"7": "Seven", "8": "Eight", "9": "SixteenLettersNm"},
        "gem_tier": {"2": "Test Charm II", "3": "Test Charm III", "5": "Test Charm V", "6": "Test Charm VI",
                     "7": "Test Charm VII+", "9": "Test Charm IX", "12": "Test Charm XII++"},
        "star": {"0": [1, "s.png"], "20": [5, "s.png"], "25": [6, "s.png"], "26": [6, "s3.png"], "29": [6, "s6.png"]},
        "frame_sprites": {**{str(q): f"f/{q}.png" for q in range(12, 18)}, "wing": "f/wing.png"},
        "charm_sprites": {"4": "c/4.png", "6": "c/6.png", "8": "c/8.png", "10": "c/10.png", "series": "c/s.png"},
        "icon": {"bg": {str(q): f"bg{q}" for q in range(1, 18)}, "strip": {str(q): f"strip{q}" for q in range(1, 18)},
                 "plus": {"3": ["t3", "b3"], "5": ["t5", "b5"], "7": ["t7", "b7"], "9": ["t9", "b9"], "11": ["t11", "b11"]}},
        "names": {"quality": {"11": "Tier A+", "12": "Tier B", "14": "Tier C", "17": "Tier C"},
                  "unit": {"1": "Twin & Sis", "2": "Solo", "3": "Trio", "11": "Twin & Sis", "12": "Pet", "21": "A", "22": "B"},
                  "artifact": {"900": "Relic"}},
        "unit": {"1": {"icon": "h1.png", "battle_icon": "c1.png", "tag": 1, "sub": [11]},
                 "2": {"icon": "h2.png", "battle_icon": False, "tag": 1, "sub": []},
                 "3": {"icon": "h3.png", "battle_icon": False, "tag": 1, "sub": [21, 22]},
                 "11": {"icon": "h1.png", "battle_icon": "c2.png", "tag": 1, "sub": []},
                 "12": {"icon": "p.png", "battle_icon": False, "tag": 1, "sub": []},
                 "21": {"icon": "a.png", "battle_icon": False, "tag": 1, "sub": []},
                 "22": {"icon": "b.png", "battle_icon": False, "tag": 1, "sub": []}},
        "skin": {"7": {"unit": 2, "icon": "h2_s.png"}, "8": {"unit": 1, "icon": "h1_s.png"}},
        "tag_icon": {"1": "faction.png"}, "fairy_icon": {"900": "relic.png"}}


T = tables()


def rec(**kw):
    return {"tid": 1, "level": 100, "quality": 10, "epLevel": 5, "exclusiveActivated": False, "exclusiveLevel": 0,
            "skinID": 0, "hasGloryWing": False, "gemIDs": [], **kw}


def camp_tables():
    """Units 101-107 of camp 1 (one-unit pet 51), 201-207 of camp 2 (pet 52 with second unit 53), 301-303 of camp 3 (no pet
    row); 51, 52, 53 and 901 count for no camp. Rule 9 needs 3 units, 16 needs 2, 4 has no pets."""
    camps = {**{100 * c + i: c for c, n in ((1, 7), (2, 7), (3, 3)) for i in range(1, n + 1)}, 51: 0, 52: 0, 53: 0, 901: 0}
    return {"unit": {str(t): {"camp": c} for t, c in camps.items()}, "camp_pet": {"1": [51, 0], "2": [52, 53]},
            "pets_num": {"9": 3, "16": 2, "4": 0}}


class CampPets(unittest.TestCase):
    def pets(self, tids, rule=9, t=None):
        return cr.camp_pets(t or camp_tables(), rule, tids)

    def test_none(self):
        self.assertEqual(self.pets([]), ())
        self.assertEqual(self.pets([101, 102, 201, 202]), ())  # two of a camp are too few
        self.assertEqual(self.pets([101, 102, 103], rule=4), ())  # a rule without pets
        self.assertEqual(self.pets([301, 302, 303]), ())  # a camp without a pet

    def test_one_unit_pet(self):
        self.assertEqual(self.pets([101, 201, 102, 103]), (51,))

    def test_two_unit_pet(self):
        self.assertEqual(self.pets([201, 101, 202, 203]), (52, 53))

    def test_the_rules_own_number(self):
        self.assertEqual((self.pets([101, 102], rule=16), self.pets([101, 201], rule=16)), ((51,), ()))

    def test_tie_goes_to_the_lower_camp(self):
        self.assertEqual(self.pets([201, 202, 203, 101, 102, 103]), (51,))
        self.assertEqual(self.pets([201, 202, 203, 204, 101, 102, 103]), (52, 53))  # no tie: the larger camp

    def test_units_that_do_not_count(self):
        self.assertEqual(self.pets([101, 102, 901, 53, 51]), ())
        self.assertEqual(self.pets([101, 102, 103, 901, 53, 52, 51]), (51,))

    def test_unknown_rule_and_unit(self):
        for rule in (77, None):
            with self.assertRaisesRegex(CardError, f"rule {rule} is not in the tables"):
                self.pets([101, 102, 103], rule=rule)
        with self.assertRaisesRegex(CardError, "unit 999 is not in the tables"):
            self.pets([101, 102, 103, 999])

    def test_old_tables(self):
        for key in ("pets_num", "camp_pet"):
            t = camp_tables()
            del t[key]
            with self.assertRaisesRegex(CardError, "tools.web build --part stages"):
                self.pets([101, 102, 103], t=t)
        with self.assertRaisesRegex(CardError, "camp-pet rule"):  # tables without the camp-pet keys
            self.pets([1, 2, 3], t=T)
        t = camp_tables()
        del t["unit"]["102"]["camp"]
        with self.assertRaisesRegex(CardError, "unit 102 has no camp"):
            self.pets([101, 102, 103], t=t)


def kind(ids):
    return cr.charm_set(ids, T)["kind"]


def charm(gems, **kw):
    return cr.look(rec(gemIDs=gems, **kw), T)["charm"]


class CharmSet(unittest.TestCase):
    def test_none_and_partial(self):
        self.assertEqual(kind([]), "none")
        self.assertEqual([kind([5]), kind([5, 6])], ["partial", "partial"])

    def test_set(self):
        s = cr.charm_set([5, 6, 7], T)
        self.assertEqual((s["kind"], s["series"], s["name"], s["logo"]), ("set", 7, "Seven", "x/logo7.png"))
        self.assertEqual(kind([7, 5, 6]), "set")
        self.assertEqual(kind([5, 5, 5]), "set")

    def test_mixed(self):
        self.assertEqual(kind([1, 5, 6]), "mixed")  # first of series 0, two of 7
        self.assertEqual(kind([5, 6, 8]), "mixed")
        self.assertEqual(kind([5, 8, 11]), "mixed")  # three different series

    def test_four_of_one_series_is_mixed(self):
        self.assertEqual(kind([5, 6, 7, 10]), "mixed")

    def test_plain(self):
        s = cr.charm_set([1, 2, 3], T)
        self.assertEqual((s["kind"], s["tier"]), ("plain", "III"))

    def test_unknown_charm_raises(self):
        with self.assertRaisesRegex(CardError, "999"):
            cr.charm_set([5, 6, 999], T)

    def test_empty_logo_is_none(self):
        t = tables()
        t["series_name"]["9"] = "Nine"
        s = cr.charm_set([11, 11, 11], t)
        self.assertEqual((s["kind"], s["logo"]), ("set", None))

    def test_tier_without_numeral(self):
        t = tables()
        t["gem_tier"]["3"] = "Plain Name"
        self.assertEqual(cr.charm_set([1, 2, 3], t)["tier"], "")
        self.assertEqual(cr.charm_set([5, 6, 7], T)["tier"], "VI")


class Selftest(unittest.TestCase):
    """The prototype's selftest cases for the hero icon."""

    def test_suit_quality(self):
        self.assertEqual(cr.suit_quality(rec(gemIDs=[3, 3, 3]), T), 9)
        self.assertEqual(cr.suit_quality(rec(gemIDs=[1, 1, 1]), T), 0)  # below the GemSuit minimum
        self.assertEqual(cr.suit_quality(rec(gemIDs=[4, 4, 4], tid=76), T), 0)  # no GemSuit row
        self.assertEqual(cr.suit_quality(rec(gemIDs=[4, 4, 4], epLevel=0), T), 0)  # not in a season
        self.assertEqual(cr.suit_quality(rec(gemIDs=[4, 4]), T), 0)
        with self.assertRaisesRegex(CardError, "999"):
            cr.suit_quality(rec(gemIDs=[4, 4, 999]), T)

    def test_charm_sprites_missing_gives_no_sprite_not_a_key_error(self):
        t = {**T, "charm_sprites": {}}
        look = cr.look(rec(gemIDs=[2, 2, 2]), t)
        self.assertEqual((look["charm"], look["charm_sprite"]), (4, None))

    def test_charm_key(self):
        self.assertIsNone(charm([]))
        self.assertIsNone(charm([4, 4]))
        self.assertEqual(charm([2, 2, 2]), 4)
        self.assertEqual(charm([3, 3, 3]), 8)
        self.assertEqual(charm([4, 4, 4]), 10)
        self.assertEqual(charm([5, 6, 7]), "series")
        self.assertEqual(charm([5, 6, 8]), 6)
        self.assertIsNone(charm([9, 5, 6]))

    def test_stars(self):
        L = lambda **kw: cr.look(rec(**kw), T)  # noqa: E731
        self.assertEqual(L(exclusiveLevel=20)["stars"], 0)
        self.assertEqual(L(exclusiveActivated=True)["stars"], 1)
        self.assertEqual([L(exclusiveActivated=True, exclusiveLevel=v)["star_sprite"] for v in (26, 29)], ["s3.png", "s6.png"])
        self.assertEqual(L(tid=2, exclusiveActivated=True, exclusiveLevel=25)["stars"], 0)

    def test_frames_tips_wing(self):
        L = lambda **kw: cr.look(rec(**kw), T)  # noqa: E731
        x = L(quality=11)
        self.assertTrue(x["plus"] and x["strip"] and x["frame"] is None)
        x = L(quality=12)
        self.assertTrue(x["frame"] == "12" and x["strip"] is None and x["plus"] is None)
        self.assertEqual(L(quality=17)["frame"], "17")
        self.assertEqual([L(quality=q, hasGloryWing=True)["frame"] for q in (12, 17)], ["wing", "wing"])
        self.assertIsNone(L(quality=11, hasGloryWing=True)["frame"])
        self.assertEqual([L(quality=q)["tier"] for q in (11, 12, 14, 17)], ["Tier A+", "Tier B", "Tier C 1", "Tier C 4"])
        self.assertEqual(L()["level"], 245)
        with self.assertRaisesRegex(CardError, "quality 30"):
            L(quality=30)

    def test_skin(self):
        self.assertEqual(cr.portraits(2, 0, T), ("h2.png", "h2.png"))
        self.assertEqual(cr.portraits(2, 7, T), ("h2_s.png", "h2_s.png"))
        self.assertEqual(cr.portraits(1, 8, T), ("c1.png", "h1_s.png"))
        self.assertEqual(cr.portraits(2, 8, T)[1], "h2.png")

    def test_look_gems_and_set(self):
        self.assertEqual(cr.look(rec(gemIDs=[4, 1, 3]), T)["gems"], [12, 3, 9])
        self.assertEqual(cr.look(rec(gemIDs=[5, 6, 7]), T)["set"]["kind"], "set")


class Cells(unittest.TestCase):
    def test_lattice_round_trip(self):
        from gamelab.web.board import world
        for col in range(7):
            for row in range(9):
                cell, d = cr.cell_of(*world((col, row)))
                self.assertEqual((cell, round(d, 9)), ((col, row), 0.0))

    def test_off_centre(self):
        from gamelab.web.board import world
        x, y = world((3, 4))
        cell, d = cr.cell_of(x + 0.3, y)
        self.assertEqual(cell, (3, 4))
        self.assertAlmostEqual(d, 0.3)


class BuildCard(unittest.TestCase):
    def card(self, units, records=None, **kw):
        return cr.build_card(units, {1: rec(gemIDs=[5, 6, 7])} if records is None else records, T, **kw)

    def test_sub_takes_superior_look(self):
        c = self.card([("hero", 1, 1, (0, 0)), ("sub", 11, 2, (1, 0))])
        a, b = c["units"]
        self.assertIs(b["look"], a["look"])
        self.assertEqual((a["label"], b["label"], b["card_portrait"]), ("Twin", "Sis", None))
        self.assertNotEqual(a["portrait"], b["portrait"])

    def test_two_subs(self):
        c = self.card([("hero", 3, 1, (0, 0)), ("sub", 21, 2, (1, 0)), ("sub", 22, 3, (2, 0))], {3: rec(tid=3)})
        self.assertEqual([u["tid"] for u in c["units"] if u["hero"] == 3 and u["kind"] == "sub"], [21, 22])

    def test_sub_without_hero_raises(self):
        with self.assertRaisesRegex(CardError, "belongs to none"):
            self.card([("sub", 11, 2, (1, 0))])

    def test_hero_without_record_raises(self):
        with self.assertRaisesRegex(CardError, "no record"):
            self.card([("hero", 2, 1, (0, 0))])

    def test_cell_none_kept(self):
        c = self.card([("hero", 1, 1, (0, 0)), ("sub", 11, 2, None)])
        self.assertIsNone(c["units"][1]["cell"])
        self.assertEqual(len(c["units"]), 2)

    def test_pet_has_no_look(self):
        c = self.card([("hero", 1, 1, (0, 0)), ("pet", 12, 5, (2, 2))])
        self.assertIsNone(c["units"][1]["look"])
        self.assertIsNone(c["units"][1]["card_portrait"])

    def test_card_fields(self):
        c = self.card([("hero", 1, 1, [0, 0])], enemies=[{"tid": 2, "cell": (4, 4)}, (2, (5, 5))], title="t",
                      artifact=(900, 3), sources={"squares": "engine", "records": "played"}, footer="f")
        self.assertEqual((c["design"], c["title"], c["footer"], c["heroes"]), ("A", "t", "f", [1]))
        self.assertEqual(c["artifact"], {"id": 900, "level": 3, "name": "Relic", "icon": "relic.png"})
        self.assertEqual(c["sources"], {"squares": "engine", "records": "played"})
        self.assertEqual([e["cell"] for e in c["enemies"]], [[4, 4], [5, 5]])


class Imports(unittest.TestCase):
    def test_no_lupa_no_pil(self):
        code = "import tools.card_rules, sys; print('lupa' in sys.modules, 'PIL' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out, ["False", "False"])


if __name__ == "__main__":
    unittest.main()
