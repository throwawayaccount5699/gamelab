"""tools.upgrade_records on a hand-built schema, store and result files (no game data)."""
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tools import upgrade_records as ur

T = descriptor_pb2.FieldDescriptorProto
UID, HERO = 987654321, 7771
CAMP_OF = {601: 1, 605: 5}  # pet unit tid -> camp


def _record_class():
    f = descriptor_pb2.FileDescriptorProto(name="r.proto", package="msg", syntax="proto3")

    def msg(name, *fields, oneof=False):
        m = f.message_type.add(name=name)
        if oneof:
            m.oneof_decl.add(name="body")
        for num, (fname, typ, rep) in enumerate(fields, 1):
            fd = m.field.add(name=fname, number=num, label=T.LABEL_REPEATED if rep else T.LABEL_OPTIONAL,
                             type=T.TYPE_MESSAGE if isinstance(typ, str) else typ)
            if isinstance(typ, str):
                fd.type_name = ".msg." + typ
            if oneof:
                fd.oneof_index = 0
    U, I, S = T.TYPE_UINT32, T.TYPE_INT64, T.TYPE_STRING
    msg("Player", ("hid", U, False))
    msg("Pet", ("tid", U, False))
    msg("UnitKey", ("player", "Player", False), ("campPet", "Pet", False), oneof=True)
    msg("SlotUnit", ("slotID", U, False), ("unitKey", "UnitKey", False))
    msg("Fairy", ("fairyID", U, False))
    msg("Team", ("slotUnits", "SlotUnit", True), ("fairies", "Fairy", True))
    msg("CampPet", ("camp", U, False), ("lv", U, False))
    msg("PlayerFairy", ("tid", U, False), ("level", U, False))
    msg("PlayerSet", ("uid", I, False), ("campPets", "CampPet", True), ("fairies", "PlayerFairy", True))
    msg("Self", ("players", "PlayerSet", True))
    msg("Data", ("self", "Self", False))
    msg("Input", ("self", "Team", False))
    msg("Round", ("Input", "Input", False))
    msg("Output", ("result", U, False), ("rounds", "Round", True))
    msg("BtRecord", ("id", S, False), ("data", "Data", False), ("output", "Output", False))
    pool = descriptor_pool.DescriptorPool()
    pool.Add(f)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtRecord"))


REC = _record_class()


def record(teams, pets=((1, 31), (5, 47)), fairies=((8005, 3),), players=1):
    """BtRecord bytes; `teams` is [(pet unit tid or None, artifact or None)]."""
    r = REC(id="secret-record")
    for _ in range(players):
        p = r.data.self.players.add(uid=UID)
        for camp, lv in pets:
            p.campPets.add(camp=camp, lv=lv)
        for tid, lv in fairies:
            p.fairies.add(tid=tid, level=lv)
    r.output.result = 1
    for pet, art in teams:
        t = getattr(r.output.rounds.add().Input, "self")
        t.slotUnits.add(slotID=1).unitKey.player.hid = HERO
        if pet:
            t.slotUnits.add(slotID=2).unitKey.campPet.tid = pet
        if art:
            t.fairies.add(fairyID=art)
    return r.SerializeToString()


def count(rows, reads=lambda rule, grp, mode: rule != 4):
    return ur.count_records(rows, REC.FromString, CAMP_OF, reads)


def lines(res):
    return ur.record_lines(res, lambda t: f"Spell {t}", lambda t: t > 8000)


def store(folder, rows, tables=True):
    path = Path(folder) / "battles.db"
    con = sqlite3.connect(path)
    if tables:
        con.execute("CREATE TABLE records (record_id, mode, grp, rule, blob)")
        con.execute("CREATE TABLE blobs (sha256 TEXT PRIMARY KEY, kind, data BLOB)")
        for i, (mode, grp, rule, data) in enumerate(rows):
            con.execute("INSERT INTO records VALUES (?,?,?,?,?)", (f"id{i}", mode, grp, rule, f"sha{i}"))
            if data is not None:
                con.execute("INSERT INTO blobs VALUES (?,?,?)", (f"sha{i}", "btrecord", data))
    con.commit()
    con.close()
    return path


class Records(unittest.TestCase):
    def test_pet_level_lowest_pet_and_artifact(self):
        m = count([(17, 1, 9, record([(605, 8005)]))])["modes"]["stages"]
        self.assertEqual(m["pets"], {5: {"teams": 1, "levels": [47], "no_level": 0}})
        self.assertEqual(m["lowest"], [31])
        self.assertEqual(m["artifacts"], {8005: {"teams": 1, "levels": [3], "no_level": 0}})

    def test_multi_team_record_counts_per_team(self):
        m = count([(94, 1, 9, record([(605, 8005), (601, 8001), (None, None)]))])["modes"]["mode 94"]
        self.assertEqual((m["records"], m["teams"], m["with_pet"], m["no_artifact"]), (1, 3, 2, 1))
        self.assertEqual({c: r["teams"] for c, r in m["pets"].items()}, {5: 1, 1: 1})
        self.assertEqual(m["artifacts"][8001], {"teams": 1, "levels": [], "no_level": 1})

    def test_pet_without_a_level_row_is_no_level(self):
        m = count([(17, 1, 9, record([(605, None)], pets=((1, 31),))), (17, 1, 9, record([(605, None)], pets=())),
                   (17, 1, 9, record([(605, None)], players=2))])["modes"]["stages"]
        self.assertEqual(m["pets"][5], {"teams": 3, "levels": [], "no_level": 3})
        self.assertEqual((m["lowest"], m["lowest_no_level"]), ([31], 2))
        self.assertIn("no level known, no level 3", "\n".join(lines({"records": 3, "unreadable": 0, "modes": {"stages": m}})))

    def test_unknown_pet_unit_is_counted(self):
        m = count([(17, 1, 9, record([(699, None)]))])["modes"]["stages"]
        self.assertEqual(m["pets"][None]["no_level"], 1)

    def test_unparsable_missing_and_empty_blobs_are_unreadable(self):
        res = count([(17, 1, 9, b"\xff\xff\xff"), (17, 1, 9, None), (17, 1, 9, b""), (17, 1, 9, record([(605, None)]))])
        self.assertEqual((res["records"], res["unreadable"], res["modes"]["stages"]["records"]), (4, 3, 1))
        self.assertEqual(lines(res)[0], "records read: 1 of 4, 3 unreadable")

    def test_rule_without_camp_pet(self):
        m = count([(17, 1, 4, record([(None, None)])), (17, 1, 9, record([(None, None)]))])["modes"]["stages"]
        self.assertEqual((m["no_pet_rule"], m["with_pet"]), (1, 0))

    def test_duras_modes_are_one_row_of_their_own(self):
        res = count([(73, 1, 0, record([(None, 8005)])), (75, 1, 0, record([(None, 8005)])), (17, 1, 9, record([(605, None)]))])
        self.assertEqual({n: m["records"] for n, m in res["modes"].items()}, {"Dura's Trials": 2, "stages": 1})

    def test_quartiles_are_values_of_the_list(self):
        self.assertIsNone(ur.quartiles([]))
        self.assertEqual(ur.quartiles([7]), (7, 7, 7))
        self.assertEqual(ur.quartiles([5, 1, 4, 2, 3]), (2, 3, 4))


class Store(unittest.TestCase):
    def test_rows_come_from_the_store_and_leave_it_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            path = store(d, [(17, 1, 9, record([(605, 8005)])), (17, 1, 9, None)])
            before = path.read_bytes()
            res = count(ur.store_rows(path))
            self.assertEqual((res["records"], res["unreadable"]), (2, 1))
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual([p.name for p in Path(d).iterdir()], ["battles.db"])

    def test_no_store_and_no_table(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ur.NoStore):
                list(ur.store_rows(Path(d) / "battles.db"))
            self.assertEqual(list(Path(d).iterdir()), [])
            with self.assertRaises(ur.NoStore):
                list(ur.store_rows(store(d, [], tables=False)))

    def test_no_store_exits_1(self):
        with tempfile.TemporaryDirectory() as d:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(ur.main(["--dir", d]), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("no battle store", err.getvalue())


def result(team, wins, stage=100, login=1, uid=UID, file="a.json", rule=9, art=None):
    ranking = [{"team": team, "wins": wins, "seeds": 3, "damage": 5}]
    placed = [{**ranking[0], "order": team, "slots": [1]}] if art else []
    arts = [{"order": team, "ranking": [{"artifact": art, "level": 3, "wins": wins, "seeds": 3, "damage": 9}]}] if art else []
    return {"file": file, "stage": stage, "inputs": {"account": {"uid": uid, "login_ms": login}, "template_hash": "t"},
            "doc": {"rule": rule, "ranking": ranking, "placed": placed, "artifacts": arts}}


class Own(unittest.TestCase):
    def own(self, teams):
        return ur.count_own(teams, lambda rule: rule != 4, lambda heroes, rule: (605, 78) if len(heroes) >= 3 else (),
                            CAMP_OF, {"t": 8005, "bare": None})

    def team(self, heroes, rule=9, artifact=8001, template=None):
        return {"heroes": heroes, "rule": rule, "artifact": artifact, "template": template}

    def test_no_majority_is_no_pet_and_a_rule_without_camp_pet_is_its_own(self):
        got = self.own([self.team((1, 2, 3)), self.team((1, 2)), self.team((1, 2, 3), rule=4)])
        self.assertEqual(got["pets"], {5: 1, ur.NO_PET: 1, ur.NO_RULE: 1})

    def test_artifact_named_from_the_template_or_not(self):
        got = self.own([self.team((1,)), self.team((1,), artifact=None, template="t"),
                        self.team((1,), artifact=None, template="bare"), self.team((1,), artifact=None, template="x")])
        self.assertEqual(got["artifacts"], {8001: 1, 8005: 1, ur.NONE: 1, ur.NOT_NAMED: 1})

    def test_push_plan_counts_a_lineup_once_per_covered_stage(self):
        doc = {"lineups": [{"id": "push:a", "units": [["hero", 1, 1, None], ["sub", 9, 2, 1]], "artifact": 8005}],
               "lines": [{"stages": [{"stage": s} for s in (10, 11, 12, 13)],
                          "segments": [{"lineup": "push:a", "first": 10, "last": 12}, {"lineup": None, "first": 13, "last": 13}]}]}
        got = ur.push_teams(doc, {10: 4, 11: 9, 12: 9, 13: 9}.__getitem__)
        self.assertEqual([(t["heroes"], t["rule"]) for t in got], [((1,), 4), ((1,), 9), ((1,), 9)])

    def test_stages_ahead(self):
        rows = [result([1], 3, 99), result([2], 3, 100), result([3], 3, 100, login=2, art=8007), result([4], 0, 101),
                result([5], 3, 102, uid=1), result([6], 3, 103, login=5), result([7], 3, 103, login=4, file="new"),
                result([8], 3, 104, login=5), result([9], 0, 104, login=4, file="new"),
                {**result([1], 3, 105), "doc": {}}]
        teams, fresh = ur.ahead_teams(rows, [(100, 200)], UID, lambda i, s: i["account"]["login_ms"] == 4)
        self.assertEqual([(t["heroes"], t["artifact"]) for t in teams], [((3,), 8007), ((7,), None)])
        self.assertEqual(fresh, 1)  # 104: today's result has no winner, so the older one does not count

    def test_a_stage_that_only_a_placed_team_wins_counts_with_its_order(self):
        row = result([1, 2], 0, 100)
        row["doc"]["placed"] = [{"team": [3, 4], "order": [4, 3], "slots": [8, 7], "wins": 3, "seeds": 3, "damage": 5}]
        teams, fresh = ur.ahead_teams([row], [(100, 200)], UID, lambda i, s: True)
        self.assertEqual(([t["heroes"] for t in teams], fresh), ([(4, 3)], 1))

    def test_tower_files_of_the_newest_date(self):
        rows = [result([1], 3, file="legend-trial-2026-01-01-t1-f5.json"), result([2], 3, file="legend-trial-2026-01-02-t1-f6.json"),
                result([3], 0, file="legend-trial-2026-01-02-t1-f7.json"), result([4], 3, file="dura-2026-01-03-t1-f7.json"),
                result([5], 3, uid=1, file="legend-trial-2026-01-04-t1-f7.json")]
        teams, date, floors = ur.tower_teams(rows, UID)
        self.assertEqual(([t["heroes"] for t in teams], date, floors), ([(2,)], "2026-01-02", 2))
        self.assertEqual(ur.tower_teams([], UID), ([], None, 0))


class Output(unittest.TestCase):
    def test_counts_and_names_only(self):
        res = count([(17, 555001, 9, record([(605, 8005)]))])
        own = Own().own([{"heroes": (HERO, 2, 3), "rule": 9, "artifact": 8005, "template": None}])
        name = {8005: "Test Spell"}.__getitem__
        text = "\n".join(ur.record_lines(res, name, lambda t: True) + ur.own_lines("own", own, {5: 47}, {8005: 3}, name))
        doc = repr(ur.document(res, {"own": own}, {5: 47}, {8005: 3}, name))
        self.assertIn("pet Celestial/Hypogean: 1 of 1 (100.0%), own level 47", text)
        self.assertIn("artifact Test Spell: 1 of 1 (100.0%), own level 3", text)
        for private in (str(UID), str(HERO), "secret-record", "555001", "605"):
            self.assertNotIn(private, text + doc)
        self.assertNotIn("8005", text)

    def test_two_artifacts_of_one_name_keep_their_own_counts(self):
        res = count([(17, 1, 9, record([(605, 8005), (605, 8001), (605, 8001)], fairies=((8005, 3), (8001, 4))))])
        own = Own().own([Own().team((1,), artifact=a) for a in (8005, 8001, 8001)])
        doc = json.loads(json.dumps(ur.document(res, {"own": own}, {}, {8005: 3, 8001: 4}, lambda t: "Same Spell")))
        self.assertEqual({k: r["teams"] for k, r in doc["modes"]["stages"]["artifacts"].items()}, {"8001": 2, "8005": 1})
        self.assertEqual(doc["own"]["own"]["artifacts"], {"8001": 2, "8005": 1})
        self.assertEqual(doc["own_artifact_levels"], {"8001": 4, "8005": 3})
        self.assertEqual(doc["artifact_names"], {"8001": "Same Spell", "8005": "Same Spell"})


if __name__ == "__main__":
    unittest.main()
