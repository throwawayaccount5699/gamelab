"""WEB-10 steps 1 and 2: hero records from the history store, the login list and the resolver (`gamelab.web.levels`).
Invented numbers and hand-built bytes."""
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from gamelab import wire
from gamelab.web import levels

NUMBERS = {"tid": 1, "level": 2, "epLevel": 3, "quality": 4, "exclusiveLevel": 5, "skinID": 6,
           "exclusiveActivated": 7, "hasGloryWing": 8, "gemIDs": 9}
ROOT = Path(__file__).resolve().parent.parent


def v(name, value):
    return wire.f_varint(NUMBERS[name], value)


def packed(*items):
    return wire.f_bytes(NUMBERS["gemIDs"], b"".join(wire.encode_varint(i) for i in items))


def descriptor(**over):
    """A fake message descriptor: every field right, `over` replaces one name's (type, repeated) or removes it (None)."""
    good = {n: (13, False) for n in levels.SCALARS}
    good.update({n: (8, False) for n in levels.FLAGS})
    good["gemIDs"] = (13, True)
    good.update(over)
    fields = {n: NS(number=NUMBERS[n], type=t, label=3 if rep else 1) for n, (t, rep) in good.items() if t is not None}
    return NS(fields_by_name=fields)


class HeroRecordTest(unittest.TestCase):
    def rec(self, *parts):
        return levels.hero_record(b"".join(parts), NUMBERS)

    def test_all_nine_fields(self):
        got = self.rec(v("tid", 1101), v("level", 240), v("epLevel", 60), v("quality", 7), v("exclusiveLevel", 3),
                       v("skinID", 55), v("exclusiveActivated", 1), v("hasGloryWing", 1), packed(11, 12, 13))
        self.assertEqual(got, {"tid": 1101, "level": 240, "epLevel": 60, "quality": 7, "exclusiveLevel": 3, "skinID": 55,
                               "exclusiveActivated": True, "hasGloryWing": True, "gemIDs": [11, 12, 13]})
        self.assertEqual(list(got), list(levels.FIELDS))

    def test_charms_packed_unpacked_mixed_none(self):
        self.assertEqual(self.rec(packed(1, 2, 3))["gemIDs"], [1, 2, 3])
        self.assertEqual(self.rec(v("gemIDs", 1), v("gemIDs", 2), v("gemIDs", 3))["gemIDs"], [1, 2, 3])
        self.assertEqual(self.rec(v("gemIDs", 1), packed(2, 3), v("gemIDs", 4))["gemIDs"], [1, 2, 3, 4])
        self.assertEqual(self.rec(v("tid", 5))["gemIDs"], [])

    def test_absent_and_repeated(self):
        got = self.rec(v("tid", 5))
        self.assertEqual((got["level"], got["exclusiveActivated"]), (0, False))
        got = self.rec(v("level", 1), v("level", 9), v("hasGloryWing", 1), v("hasGloryWing", 0))
        self.assertEqual((got["level"], got["hasGloryWing"]), (9, False))

    def test_flag_any_nonzero_is_true(self):
        for value in (1, 2, 255, 1 << 40):
            self.assertIs(self.rec(v("exclusiveActivated", value))["exclusiveActivated"], True)
        self.assertIs(self.rec(v("exclusiveActivated", 0))["exclusiveActivated"], False)

    def test_unknown_fields_of_all_wire_types_skipped(self):
        got = self.rec(wire.f_varint(50, 7), wire.f_fixed64(51, 1), wire.f_bytes(52, b"xyz"), wire.f_fixed32(53, 4),
                       v("level", 8))
        self.assertEqual(got["level"], 8)
        self.assertEqual(got["tid"], 0)

    def test_known_number_with_other_wire_type_skipped(self):
        got = self.rec(wire.f_bytes(NUMBERS["level"], b"\x05"), wire.f_fixed32(NUMBERS["quality"], 6),
                       wire.f_fixed64(NUMBERS["tid"], 6), wire.f_bytes(NUMBERS["hasGloryWing"], b"\x01"),
                       wire.f_fixed32(NUMBERS["gemIDs"], 3), v("skinID", 4))
        self.assertEqual((got["level"], got["quality"], got["tid"], got["hasGloryWing"], got["gemIDs"], got["skinID"]),
                         (0, 0, 0, False, [], 4))

    def test_scalar_masked_to_32_bits(self):
        got = self.rec(v("level", (1 << 32) + 5), v("quality", (1 << 40) | 0xFFFFFFFF), v("gemIDs", (1 << 33) | 9))
        self.assertEqual((got["level"], got["quality"], got["gemIDs"]), (5, 0xFFFFFFFF, [9]))

    def test_empty(self):
        got = self.rec()
        self.assertEqual(got, {**{n: 0 for n in levels.SCALARS}, "exclusiveActivated": False, "hasGloryWing": False,
                               "gemIDs": []})

    def test_malformed_raises(self):
        for blob in (bytes([NUMBERS["level"] << 3, 0x80]),  # truncated varint
                     bytes([NUMBERS["gemIDs"] << 3 | 2, 5, 1]),  # length past the end
                     wire.f_bytes(NUMBERS["gemIDs"], b"\x80")):  # truncated varint inside a packed run
            with self.assertRaises(levels.LevelsError):
                levels.hero_record(blob, NUMBERS)

    def test_numbers_missing_a_name_raises(self):
        for name in levels.FIELDS:
            short = {k: n for k, n in NUMBERS.items() if k != name}
            with self.assertRaises(levels.LevelsError):
                levels.hero_record(b"", short)


class FieldNumbersTest(unittest.TestCase):
    def test_all_nine(self):
        self.assertEqual(levels.field_numbers(descriptor()), NUMBERS)

    def test_plain_varint_types_accepted(self):
        for kind in (3, 4, 5, 13):
            self.assertEqual(levels.field_numbers(descriptor(level=(kind, False))), NUMBERS)
        self.assertEqual(levels.field_numbers(descriptor(gemIDs=(5, True))), NUMBERS)

    def test_name_missing(self):
        for name in levels.FIELDS:
            with self.assertRaises(levels.LevelsError) as cm:
                levels.field_numbers(descriptor(**{name: (None, False)}))
            self.assertIn(name, str(cm.exception))

    def test_repeated_scalar(self):
        with self.assertRaises(levels.LevelsError) as cm:
            levels.field_numbers(descriptor(level=(13, True)))
        self.assertIn("level", str(cm.exception))

    def test_gemids_singular(self):
        with self.assertRaises(levels.LevelsError) as cm:
            levels.field_numbers(descriptor(gemIDs=(13, False)))
        self.assertIn("gemIDs", str(cm.exception))

    def test_flag_not_bool(self):
        for kind in (13, 9):
            with self.assertRaises(levels.LevelsError) as cm:
                levels.field_numbers(descriptor(hasGloryWing=(kind, False)))
            self.assertIn("hasGloryWing", str(cm.exception))

    def test_flag_repeated(self):
        with self.assertRaises(levels.LevelsError):
            levels.field_numbers(descriptor(exclusiveActivated=(8, True)))

    def test_scalar_bool_string_zigzag_fixed(self):
        for kind in (8, 9, 17, 18, 7, 6, 2, 1, 12):  # bool, string, sint32, sint64, fixed32, fixed64, float, double, bytes
            with self.assertRaises(levels.LevelsError) as cm:
                levels.field_numbers(descriptor(skinID=(kind, False)))
            self.assertIn("skinID", str(cm.exception))

    def test_is_repeated_attribute_preferred(self):
        d = descriptor()
        d.fields_by_name["level"] = NS(number=2, type=13, is_repeated=False, label=3)
        self.assertEqual(levels.field_numbers(d), NUMBERS)


class StoredBlobsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE battles (battle_key TEXT PRIMARY KEY, hero_blobs)")
        self.db.execute("CREATE TABLE blobs (sha256 TEXT PRIMARY KEY, kind, data BLOB)")
        self.blobs = [v("tid", 100 + i) for i in range(5)]
        for i, b in enumerate(self.blobs):
            self.db.execute("INSERT INTO blobs VALUES (?,?,?)", (f"sha{i}", "hero", b))

    def battle(self, key, text):
        self.db.execute("INSERT INTO battles VALUES (?,?)", (key, text))

    def test_five_in_order(self):
        order = [3, 0, 4, 1, 2]
        self.battle("k", json.dumps([f"sha{i}" for i in order]))
        self.assertEqual(levels.stored_blobs(self.db, "k"), [self.blobs[i] for i in order])

    def test_no_battle_row(self):
        self.assertIsNone(levels.stored_blobs(self.db, "nope"))
        self.assertIsNone(levels.stored_blobs(self.db, None))

    def test_null_not_json_not_list(self):
        for text in (None, "{not json", json.dumps({"a": 1}), json.dumps("sha0"), json.dumps([1, 2]), ""):
            self.db.execute("DELETE FROM battles")
            self.battle("k", text)
            self.assertIsNone(levels.stored_blobs(self.db, "k"), text)

    def test_one_sha_missing(self):
        self.battle("k", json.dumps(["sha0", "shaX", "sha2"]))
        self.assertIsNone(levels.stored_blobs(self.db, "k"))

    def test_no_blobs_table(self):
        self.battle("k", json.dumps(["sha0"]))
        self.db.execute("DROP TABLE blobs")
        self.assertIsNone(levels.stored_blobs(self.db, "k"))

    def test_no_battles_table(self):
        self.db.execute("DROP TABLE battles")
        self.assertIsNone(levels.stored_blobs(self.db, "k"))


def rec(tid, level=100, ep=0, quality=5, **over):
    out = {"tid": tid, "level": level, "epLevel": ep, "quality": quality, "exclusiveLevel": 0, "skinID": 0,
           "exclusiveActivated": False, "hasGloryWing": False, "gemIDs": []}
    out.update(over)
    return out


def blob(r):
    parts = [v(n, r[n]) for n in levels.SCALARS] + [v(n, int(r[n])) for n in levels.FLAGS]
    parts += [v("gemIDs", g) for g in r["gemIDs"]]
    return b"".join(parts)


T = (11, 12, 13)
USE_EP = {9: True, 5: False}
# four logins: two folders hold the same roster for T, one differs in a level, one only in skinID
R_A = {t: rec(t, 100 + t) for t in T}
R_B = {**R_A, 12: rec(12, 999)}
R_C = {**R_A, 13: rec(13, 113, skinID=7)}
R_D = {**R_A, 13: rec(13, 113, hasGloryWing=True)}
LOGINS = [(3000, "capB", R_B), (1000, "capA1", R_A), (2000, "capA2", R_A)]


def make_lv(logins=LOGINS):
    return levels.Levels(json.loads(json.dumps(levels.doc(logins, NUMBERS, USE_EP))))


class DocLoadTest(unittest.TestCase):
    def meta_db(self, text=None):
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
        if text is not None:
            db.execute("INSERT INTO meta VALUES (?, ?)", (levels.KEY, text))
        return db

    def test_doc_sorts_and_stores_rosters_once(self):
        d = levels.doc(LOGINS, NUMBERS, USE_EP)
        self.assertEqual([r["ms"] for r in d["logins"]], [1000, 2000, 3000])
        self.assertEqual(len(d["rosters"]), 2)
        self.assertEqual([r["roster"] for r in d["logins"]], [0, 0, 1])
        self.assertEqual(d["use_ep"], {"9": True, "5": False})
        self.assertEqual(d["version"], levels.LEVELS_VERSION)

    def test_doc_equal_times_keep_input_order(self):
        d = levels.doc([(5, "x", R_A), (5, "y", R_B)], NUMBERS, USE_EP)
        self.assertEqual([r["folder"] for r in d["logins"]], ["x", "y"])

    def test_doc_empty_raises(self):
        with self.assertRaises(levels.LevelsError):
            levels.doc([], NUMBERS, USE_EP)

    def test_round_trip_keeps_flags_and_charms(self):
        r = {11: rec(11, exclusiveActivated=True, hasGloryWing=False, gemIDs=[4, 5, 6])}
        db = self.meta_db(json.dumps(levels.doc([(7, "f", r)], NUMBERS, USE_EP)))
        lv = levels.load(db)
        got = lv.newest[11]
        self.assertEqual(got, r[11])
        self.assertIs(got["exclusiveActivated"], True)
        self.assertIs(got["hasGloryWing"], False)
        self.assertEqual(got["gemIDs"], [4, 5, 6])
        self.assertEqual((lv.numbers, lv.use_ep, lv.logins[0][:2]), (NUMBERS, {9: True, 5: False}, (7, "f")))

    def test_newest_is_last_login(self):
        self.assertEqual(make_lv().newest, R_B)

    def test_load_no_key_empty_bad_json(self):
        self.assertIsNone(levels.load(self.meta_db()))
        self.assertIsNone(levels.load(self.meta_db("")))
        self.assertIsNone(levels.load(self.meta_db("{nope")))
        self.assertIsNone(levels.load(self.meta_db("[]")))
        self.assertIsNone(levels.load(sqlite3.connect(":memory:")))  # no meta table

    def test_load_rejects_values_that_break_the_reader(self):
        good = json.dumps(levels.doc(LOGINS, NUMBERS, USE_EP))
        self.assertIsNotNone(levels.load(self.meta_db(good)))
        cases = {"a level of 1e999": good.replace('"level": 999', '"level": 1e999', 1),
                 "very deep nesting": "[" * 200000 + "]" * 200000,
                 "a login time of null": good.replace('"ms": 1000', '"ms": null', 1),
                 "a login time of a float": good.replace('"ms": 1000', '"ms": 1000.5', 1),
                 "a login time of a string": good.replace('"ms": 1000', '"ms": "1000"', 1),
                 "a folder stored as a list": good.replace('"folder": "capA1"', '"folder": ["capA1"]', 1),
                 "a folder stored as a number": good.replace('"folder": "capA1"', '"folder": 5', 1),
                 "a level of a string": good.replace('"level": 999', '"level": "999"', 1),
                 "a gem that is null": good.replace('"gemIDs": []', '"gemIDs": [null]', 1)}
        for name, text in cases.items():
            if name != "very deep nesting":
                self.assertNotEqual(text, good, name)
            self.assertIsNone(levels.load(self.meta_db(text)), name)

    def test_load_other_version_no_logins_bad_index(self):
        good = levels.doc(LOGINS, NUMBERS, USE_EP)
        self.assertIsNotNone(levels.load(self.meta_db(json.dumps(good))))
        for change in (lambda d: d.update(version=2), lambda d: d.update(logins=[]),
                       lambda d: d["logins"][0].update(roster=9), lambda d: d["logins"][0].update(roster=-9),
                       lambda d: d.pop("fields"), lambda d: d["use_ep"].update(x=True),
                       lambda d: d["rosters"][0]["11"].pop("skinID")):
            d = json.loads(json.dumps(good))
            change(d)
            self.assertIsNone(levels.load(self.meta_db(json.dumps(d))))


class MsTextTest(unittest.TestCase):
    def test_text(self):
        self.assertEqual(levels.ms_text(1_700_000_000_000), "2023-11-14 22:13 UTC")
        for bad in (None, "x", -1, True, 1.5, 10 ** 30):
            self.assertEqual(levels.ms_text(bad), "unknown")


class TeamTest(unittest.TestCase):
    def setUp(self):
        self.lv = make_lv()
        self.blobs = [blob(rec(t, 50 + t, 3)) for t in (13, 11, 12)]  # not in team order

    def test_battle_by_tid_not_position(self):
        got = levels.team(self.lv, {"account": {"login_ms": 1000}}, list(T), self.blobs)
        self.assertEqual(got["source"], "battle")
        self.assertEqual(got["login_ms"], 1000)
        self.assertEqual({t: h["level"] for t, h in got["heroes"].items()}, {11: 61, 12: 62, 13: 63})
        self.assertEqual(got["heroes"][11]["epLevel"], 3)

    def test_battle_with_what_if(self):
        got = levels.team(self.lv, {"what_if": {"x": 1}}, list(T), self.blobs)
        self.assertEqual(got["source"], "battle")
        self.assertIsNone(got["login_ms"])

    def test_what_if_key_is_true_only_for_a_non_empty_what_if(self):
        for inputs, want in (({"what_if": {"x": 1}}, True), ({"what_if": {}}, False), ({"account": {"login_ms": 1000}}, False)):
            for blobs in (self.blobs, None):
                self.assertIs(levels.team(self.lv, inputs, list(T), blobs)["what_if"], want, (inputs, blobs is None))
        self.assertIs(levels.team(None, {"what_if": {"x": 1}}, list(T))["what_if"], False)

    def test_battle_failures_fall_through(self):
        inputs = {"account": {"login_ms": 1000}}
        cases = {"missing hero": self.blobs[:2], "duplicate tid": self.blobs + [self.blobs[0]],
                 "raises": self.blobs[:2] + [bytes([NUMBERS["level"] << 3, 0x80])], "empty": [],
                 "not bytes": [None, None, None]}
        for name, blobs in cases.items():
            got = levels.team(self.lv, inputs, list(T), blobs)
            self.assertEqual(got["source"], "login", name)
            self.assertEqual(got["heroes"][11], R_A[11], name)

    def test_lv_none(self):
        for blobs in (None, self.blobs):
            got = levels.team(None, {"account": {"login_ms": 1000}}, list(T), blobs)
            self.assertEqual((got["source"], got["heroes"]), (None, {}))

    def test_what_if_without_blobs_is_newest(self):
        got = levels.team(self.lv, {"what_if": {"a": 1}, "account": {"login_ms": 1000}}, list(T))
        self.assertEqual((got["source"], got["login_ms"]), ("newest", 3000))
        self.assertTrue(got["why"])
        self.assertEqual(got["heroes"], R_B)

    def test_login_found(self):
        got = levels.team(self.lv, {"account": {"login_ms": 2000}}, list(T))
        self.assertEqual((got["source"], got["login_ms"], got["logins"]), ("login", 2000, 1))
        self.assertEqual(got["heroes"], R_A)
        got = levels.team(self.lv, {"account": {"login_ms": 3000}}, list(T))
        self.assertEqual(got["heroes"][12]["level"], 999)

    def test_login_not_found_or_bad_never_captures(self):
        for account in ({"login_ms": 1}, {"login_ms": "1000"}, {"login_ms": True}, {"login_ms": 1000.0}, {},
                        None, "x", 5, [1000]):
            got = levels.team(self.lv, {"account": account, "captures": ["/w/capA1"]}, list(T))
            self.assertEqual(got["source"], "newest", account)
            self.assertTrue(got["why"])
            self.assertEqual(got["login_ms"], 3000)

    def test_captures_folder_names(self):
        for entries in (["/a/b/capA1"], ["C:\\a\\capA1"], ["a/capA1/"], ["a\\capA1\\"], ["capA1", "/x/capA1", 5, None, ""]):
            got = levels.team(self.lv, {"captures": entries}, list(T))
            self.assertEqual((got["source"], got["login_ms"], got["logins"]), ("captures", 1000, 1), entries)
        got = levels.team(self.lv, {"captures": ["x/capA1", "x/capA1/", "y\\capA1"]}, list(T))
        self.assertEqual(got["logins"], 1)

    def test_captures_several_agree(self):
        got = levels.team(self.lv, {"captures": ["/x/capA1", "x\\capA2"]}, list(T))
        self.assertEqual((got["source"], got["login_ms"], got["logins"]), ("captures", 2000, 2))
        self.assertEqual(got["heroes"], R_A)

    def test_captures_agree_for_team_heroes_only(self):
        # capA and capB differ in hero 12 only: a team without hero 12 agrees
        got = levels.team(self.lv, {"captures": ["capA2", "capB"]}, [11, 13])
        self.assertEqual((got["source"], got["login_ms"], got["logins"]), ("captures", 3000, 2))
        got = levels.team(self.lv, {"captures": ["capA2", "capB"]}, list(T))
        self.assertEqual(got["source"], "newest")

    def test_captures_need_a_login_for_every_folder_the_file_names(self):
        why = "a capture folder the result file lists has no login of the account in the login list"
        for entries in (["/x/capA1", "/x/capLost"], ["capA1", "capA2", "capB", "capLost"], ["C:\\x\\capLost\\", "capA1"]):
            got = levels.team(self.lv, {"captures": entries}, list(T))
            self.assertEqual((got["source"], got["why"], got["login_ms"]), ("newest", why, 3000), entries)
            self.assertEqual(got["heroes"], R_B, entries)
        got = levels.team(self.lv, {"captures": ["capA1", "capA2"]}, list(T))  # every folder named has a login
        self.assertEqual((got["source"], got["logins"]), ("captures", 2))

    def test_captures_differ_in_one_field(self):
        for other in (R_C, R_D):
            lv = make_lv([(1000, "p", R_A), (2000, "q", other), (3000, "z", R_A)])
            got = levels.team(lv, {"captures": ["p", "q"]}, list(T))
            self.assertEqual(got["source"], "newest")
            self.assertEqual(got["login_ms"], 3000)
            self.assertEqual(got["heroes"], R_A)  # the newest login is z

    def test_captures_none_found_empty_absent_hero_absent(self):
        for inputs in ({"captures": ["nope"]}, {"captures": []}, {}, {"captures": None}, {"captures": "capA1"},
                       {"captures": [1, 2]}):
            got = levels.team(self.lv, inputs, list(T))
            self.assertEqual(got["source"], "newest", inputs)
            self.assertTrue(got["why"])
        got = levels.team(self.lv, {"captures": ["capA1"]}, [11, 99])
        self.assertEqual(got["source"], "newest")

    def test_newest_lists_only_held_heroes(self):
        got = levels.team(self.lv, {}, [11, 99, 13])
        self.assertEqual(got["source"], "newest")
        self.assertEqual(sorted(got["heroes"]), [11, 13])

    def test_inputs_not_a_dict_or_none(self):
        for inputs in (None, 5, "x", [], [("account", 1)]):
            got = levels.team(self.lv, inputs, list(T))
            self.assertEqual(got["source"], "newest", inputs)
        self.assertEqual(levels.team(self.lv, None, list(T), self.blobs)["source"], "battle")

    def test_order_empty(self):
        for order in ([], None, 5):
            got = levels.team(self.lv, {"account": {"login_ms": 1000}}, order, self.blobs)
            self.assertEqual((got["source"], got["heroes"]), (None, {}))

    def test_malformed_values_never_raise(self):
        for inputs in ({"what_if": 5}, {"account": {"login_ms": [1]}}, {"captures": {"a": 1}}, {"captures": [["x"]]},
                       {"account": {"login_ms": 10 ** 40}}):
            levels.team(self.lv, inputs, list(T), self.blobs[:1])


class ShownTest(unittest.TestCase):
    def setUp(self):
        self.lv = make_lv()

    def test_flag_true_adds_season_level(self):
        self.assertEqual(levels.shown(rec(1, 200, 30), 9, self.lv, 150), 180)
        self.assertEqual(levels.shown(rec(1, 100, 30), 9, self.lv, 150), 180)

    def test_flag_false_counts_season_level_as_zero(self):
        self.assertEqual(levels.shown(rec(1, 200, 30), 5, self.lv, 150), 150)
        self.assertEqual(levels.shown(rec(1, 100, 30), 5, self.lv, 150), 100)

    def test_rule_absent(self):
        self.assertIsNone(levels.shown(rec(1, 100, 30), 77, self.lv, 150))

    def test_level_base_zero_or_none(self):
        for base in (0, None):
            self.assertIsNone(levels.shown(rec(1, 100, 30), 9, self.lv, base))

    def test_season_level_zero_and_above_base(self):
        self.assertEqual(levels.shown(rec(1, 130, 0), 9, self.lv, 150), 130)
        self.assertEqual(levels.shown(rec(1, 400, 0), 9, self.lv, 150), 150)

    def test_no_record_or_no_levels(self):
        self.assertIsNone(levels.shown(None, 9, self.lv, 150))
        self.assertIsNone(levels.shown(rec(1), 9, None, 150))


class ImportTest(unittest.TestCase):
    def test_server_imports_stay_light(self):
        code = ("import sys; sys.path.insert(0, %r); import gamelab.web.levels; "
                "bad = [m for m in ('lupa', 'PIL', 'gamelab.sim.host', 'tools.lineup', 'google.protobuf') "
                "if m in sys.modules or any(k.startswith(m + '.') for k in sys.modules)]; "
                "print(bad); sys.exit(1 if bad else 0)") % str(ROOT)
        run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
