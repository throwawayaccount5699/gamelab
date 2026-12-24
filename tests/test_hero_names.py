"""tools.hero_names matching rules on hand-written rows (invented names and text, no game data)."""
import unittest

from gamelab.langdb import text_key
from tools import hero_names
from tools.hero_names import (apply, build, candidates, combine, lang_names, merge, other_units, pet_units,
                               player_heroes, pretty, tip_names, voice_names)

VO = "event:/VO/EN/DialogueCharacter/{}/x_{}"


def unit(tid, code, dn, utype=1, enable=True):
    return {"ID": tid, "Name": code, "DisplayName": dn, "UnitType": utype, "Enable": enable}


def vo(tid, *folders):
    return {"ID": tid, **{f"P{i}_Path": VO.format(f, i) for i, f in enumerate(folders)}}


def tip(cn_title, cn, en_title, en):
    return (f'<style="stress">{cn_title}</style> {cn}', f'<style="stress">{en_title}</style>—{en}')


class Heroes(unittest.TestCase):
    def test_player_heroes_are_enabled_type_1(self):
        units = [unit(1, "a", "甲"), unit(2, "b", "乙", enable=False), unit(3, "c", "丙", utype=3)]
        self.assertEqual(player_heroes(units), {1: ("a", "甲")})

    def test_pretty(self):
        self.assertEqual(pretty("mrs.zorbo"), "Mrs. Zorbo")
        self.assertEqual(pretty("pim&pom"), "Pim & Pom")
        self.assertEqual(pretty("Quuxa"), "Quuxa")


class Voice(unittest.TestCase):
    heroes = {1: ("knight", "甲"), 2: ("zorbo", "乙"), 3: ("mage", "丙"), 4: ("twin1", "丁"), 5: ("twin2", "戊"),
              6: ("mixed", "己"), 7: ("silent", "庚")}

    def test_rules(self):
        rows = [vo(1, "quuxa", "quuxa"), vo(2, "Zorbo"), vo(3, "golem"), vo(4, "bloop"), vo(5, "bloop"),
                vo(6, "aaa", "bbb"), {"ID": 7, "P_Path": "event:/VO/EN/Trust/x"}, vo(99, "nothero")]
        names, skipped = voice_names(self.heroes, rows, ["knight", "zorbo", "mage", "golem"])
        self.assertEqual(names, {1: "Quuxa"})
        self.assertEqual(skipped, {2: "folder is the codename", 3: "folder is another unit's codename",
                                   4: "folder shared with another hero", 5: "folder shared with another hero",
                                   6: "several folders", 7: "no voice folder"})


class Tips(unittest.TestCase):
    def test_candidates_keep_last_of_run_and_drop_sentence_start(self):
        self.assertEqual(candidates("Later, Lord Quuxa met Bimble's crew. Then they left."), {"Quuxa", "Bimble"})
        self.assertEqual(candidates("Ab—Zed"), set())  # first word after the dash starts the sentence

    def test_single_consistent_candidate_is_named(self):
        heroes = {1: ("k", "甲乙"), 2: ("m", "丙丁")}
        tips = [tip("城", "甲乙建立了城", "Blorvale", "King Quuxa founded the Grand Hall."),
                tip("剑", "甲乙之剑", "Sword", "The blade of King Quuxa sits in the Hall."),
                tip("厅", "大厅", "Grand Hall", "A Hall where the Grand council meets.")]
        found, amb = tip_names(heroes, tips, {})
        self.assertEqual(found, {1: "Quuxa"})  # 'King' never ends a run; 'Hall' is in a tip without 甲乙
        self.assertEqual(amb, {})

    def test_two_candidates_are_ambiguous(self):
        heroes = {1: ("k", "甲乙")}
        tips = [tip("会", "甲乙与戊己", "Council", "With Zed, the envoy Quuxa rules.")]
        found, amb = tip_names(heroes, tips, {})
        self.assertEqual((found, amb), ({}, {1: ["Quuxa", "Zed"]}))
        found, _ = tip_names(heroes, tips, {1: {"zed"}})  # Zed is another hero's name
        self.assertEqual(found, {1: "Quuxa"})

    def test_title_words_count_only_when_the_cn_title_names_the_hero(self):
        heroes = {1: ("k", "甲乙")}
        found, _ = tip_names(heroes, [tip("书", "甲乙写的书", "Moonbook", "Written by Quuxa.")], {})
        self.assertEqual(found, {1: "Quuxa"})
        found, amb = tip_names(heroes, [tip("甲乙", "一个人", "Quuxa", "A wanderer from Blorvale.")], {})
        self.assertEqual((found, amb), ({}, {1: ["Blorvale", "Quuxa"]}))
        self.assertEqual(candidates("Quuxa", heading=True), {"Quuxa"})

    def test_short_or_nested_display_names(self):
        heroes = {1: ("k", "星"), 2: ("m", "甲乙"), 3: ("n", "甲乙丙")}
        tips = [tip("书", "甲乙丙之书", "Tome", "Penned by Zorbo.")]
        found, _ = tip_names(heroes, tips, {})
        self.assertEqual(found, {3: "Zorbo"})  # 甲乙 inside 甲乙丙 is not a hit for hero 2; 星 is never searched


class Merge(unittest.TestCase):
    def test_merge_and_conflicts(self):
        out, conflicts = merge({1: "Quuxa", 2: "Zorbo"}, {1: "quuxa", 2: "Bimble", 3: "Pim", 4: "Dup", 5: "Dup"})
        self.assertEqual(out, {1: ("Quuxa", "voice+tips"), 3: ("Pim", "tips")})
        self.assertEqual(conflicts, [(2, "Zorbo", "Bimble")])

    def test_apply_keeps_hand_entries_unless_forced(self):
        content, kept = apply({"2": "Hand", "x": "note"}, {1: "Quuxa", 2: "Zorbo", 10: "Pim"})
        self.assertEqual(list(content), ["1", "2", "10", "x"])
        self.assertEqual(content["2"], "Hand")
        self.assertEqual(kept, [("2", "Hand", "Zorbo")])
        content, kept = apply({"2": "Hand"}, {2: "Zorbo"}, force=True)
        self.assertEqual((content, kept), ({"2": "Zorbo"}, []))

    def test_build_end_to_end(self):
        units = [unit(1, "knight", "甲乙"), unit(2, "zorbo", "丙丁"), unit(5000, "pet", "宠", utype=3)]
        rows = [vo(1, "quuxa"), vo(2, "zorbo")]
        tips = [tip("厅", "丙丁的大厅", "Hall", "Owned by Zorbo and Quuxa.")]
        names, conflicts, stats = build(units, rows, tips)
        # Quuxa is hero 1's voice name, so hero 2's tip keeps only Zorbo (its codename is not excluded for itself)
        self.assertEqual(names, {1: ("Quuxa", "voice"), 2: ("Zorbo", "tips")})
        self.assertEqual((stats["heroes"], stats["voice"], stats["tips"], conflicts), (2, 1, 1, []))


class LanguageTable(unittest.TestCase):
    def test_pets_are_camp_pet_units_and_their_codename_copies(self):
        units = [unit(10, "rock", "岩", utype=3, enable=False), unit(11, "wind", "风", utype=3, enable=False),
                 unit(20, "rock", "岩", utype=4, enable=False), unit(30, "other", "他", utype=3, enable=False)]
        pets = [{"CampPetUnitID": 10, "CampPetSubUnitID": 0}, {"CampPetUnitID": 11, "CampPetSubUnitID": 99}]
        self.assertEqual(pet_units(units, pets), {10: ("rock", "岩"), 11: ("wind", "风"), 20: ("rock", "岩")})

    def test_lang_names_and_combine(self):
        table = {text_key("甲"): "Quuxa", text_key("乙"): "Zorbo Prime", text_key("丙"): ""}
        lang = lang_names(table, {1: ("a", "甲"), 2: ("b", "乙"), 3: ("c", "丙"), 4: ("d", "丁")})
        self.assertEqual(lang, {1: "Quuxa", 2: "Zorbo Prime"})
        out, agree, differ = combine(lang, {1: ("quuxa", "voice"), 2: ("Zorbo", "voice"), 3: ("Golem", "tips")})
        self.assertEqual(out, {1: ("Quuxa", "lang"), 2: ("Zorbo Prime", "lang"), 3: ("Golem", "tips")})
        self.assertEqual((agree, differ), ([1], [2]))


UNITS = [unit(1, "hero", "甲"), unit(10, "rock", "岩", utype=3, enable=False), unit(20, "rock", "岩", utype=4, enable=False),
         unit(50, "foe", "敌", utype=2, enable=False), unit(51, "nameless", "", utype=2, enable=False),
         unit(52, "gone", "无", utype=2, enable=False)]
CAMP = [{"CampPetUnitID": 10, "CampPetSubUnitID": 0}]


class Others(unittest.TestCase):
    def test_other_units_exclude_claimed_and_unnamed_rows(self):
        claimed = {**player_heroes(UNITS), **pet_units(UNITS, CAMP)}
        self.assertEqual(sorted(claimed), [1, 10, 20])  # the pet's battle copy (20) stays a pet
        self.assertEqual(other_units(UNITS, claimed), {50: ("foe", "敌"), 52: ("gone", "无")})

    def run_main(self, argv, table, existing=None):
        import contextlib
        import io
        import json
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            if table is not None:
                f = work / hero_names.LANG_FILE
                f.parent.mkdir(parents=True)
                f.write_bytes(table)
            target = work / "hero_names.json"
            if existing is not None:
                target.write_text(json.dumps(existing), encoding="utf-8")
            read = (UNITS, [], [], CAMP, [])
            with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}), mock.patch.object(hero_names, "read_tables",
                                                                                         return_value=read), \
                    contextlib.redirect_stdout(out):
                rc = hero_names.main(argv)
            files = sorted(p.name for p in work.rglob("*") if p.is_file() and p.name != "LanguageDbEN.bytes")
            content = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else None
        return rc, out.getvalue(), files, content

    def table(self):
        from gamelab.langdb import build as build_lang
        return build_lang([(text_key("甲"), "Quuxa"), (text_key("岩"), "Rocky"), (text_key("敌"), "Foe One")])

    def test_units_line_dry_run_writes_nothing(self):
        rc, out, files, _ = self.run_main(["--dry-run"], self.table())
        self.assertEqual(rc, 0)
        self.assertIn("units named 4 of 5 (heroes 1, pets 2, others 1)", out)
        self.assertEqual(files, [])

    def test_names_every_unit_and_keeps_hand_entries(self):
        rc, out, files, content = self.run_main([], self.table(), existing={"50": "Hand Fix", "7": "Other"})
        self.assertEqual(content, {"1": "Quuxa", "7": "Other", "10": "Rocky", "20": "Rocky", "50": "Hand Fix"})
        self.assertIn("kept 50: 'Hand Fix'", out)

    def test_no_language_table_prints_the_note_only(self):
        rc, out, files, content = self.run_main(["--dry-run"], None)
        self.assertIn("no language table at", out)
        self.assertNotIn("units named", out)


if __name__ == "__main__":
    unittest.main()
