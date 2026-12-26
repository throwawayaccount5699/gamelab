"""WEB-14: tools.starts on result files of the fake world of tests/test_lineup_main.py (no game data).

A document of that world's `tools.lineup.main` run has the squares it played on (saved since WEB-14); without them it is an
old file, and what `tools.starts` derives for it must be what the run itself wrote.
"""
import contextlib
import copy
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.paths import InsideRepoError, REPO_ROOT
from gamelab.server import codec
from gamelab.sim import host
from tests import test_lineup_main as world
from tests.test_lineup_squares import CELLS
from tools import lineup, starts

NEW = None


def new_doc():
    """The document of one run on the fakes, made a mode result: it names its pool and its account."""
    global NEW
    if NEW is None:
        NEW = world.run(["--place-when", "always"])[2]
        NEW["inputs"].update(pool="1,2,3,4,5,6", battle={"kind": "dura", "std_level": 0, "mode": 73})
    return copy.deepcopy(NEW)


def old_doc(**inputs):
    doc = new_doc()
    doc["inputs"].update(inputs)
    for st in doc["stages"].values():
        del st["start"]
        for r in st["ranking"]:
            del r["slots"], r["pets"]
    return doc


def squares():
    """The heroes' squares of the fake run's first ranking row: the template's."""
    return new_doc()["stages"]["1"]["ranking"][0]["slots"][:5]


def log_text(doc, name, slots=None, art="[(30, 4, 'x')]", n=13):
    slots = slots or json.dumps(squares())
    acc = doc["inputs"]["account"]
    return (f"account a; login {lineup.ms_text(acc['login_ms'])} (c), template {lineup.ms_text(acc['template_ms'])} (c)\n"
            f"squares, stage 1: {n} in the map design, 11 free after the pets' [7, 13]: front to back [1]; template's {slots}\n"
            f"template artifact: {art}; 2 owned, 2 to try: [30, 31]\nsaved ../../afk-work/modes/acct1/{name}\n")


class Starts(unittest.TestCase):
    def setUp(self):
        st = contextlib.ExitStack()
        self.addCleanup(st.close)
        self.work = Path(st.enter_context(tempfile.TemporaryDirectory()))
        self.modes, self.side = self.work / "modes" / "acct1", self.work / "web" / starts.FILE
        self.modes.mkdir(parents=True)
        (self.work / "keys").mkdir()
        (self.work / "keys" / "acct1.uid").touch()  # `gamelab.web.modes.accounts` lists registered accounts only
        (self.work / "captures" / "streams" / "c").mkdir(parents=True)
        (self.work / "captures" / "streams" / "a").mkdir()
        self.scanned = []

        def scan(dirs, pool, key):
            self.scanned += [d.name for d in dirs]
            hit = [d for d in dirs if d.name == "c"]
            return [], [(1, 1, str(d), world.UID, world._Up(), world.make_data()) for d in hit], {}
        self.patch = lambda *a, **k: st.enter_context(mock.patch.object(*a, **k))
        self.patch(host, "available", return_value=True)
        self.patch(host, "pool", return_value=None)
        self.patch(codec, "request_key", return_value=b"k")
        self.patch(host, "lua_shape", side_effect=world._lua_shape)
        self.patch(host, "new_runtime", side_effect=lambda: world.FakeLua())
        self.patch(host, "load")
        self.patch(lineup, "pack_hash", return_value="p")
        self.patch(starts, "crystals", return_value={"75": 4})
        self.patch(lineup, "scan_captures", side_effect=scan)
        self.patch(lineup, "group_cells", side_effect=lambda lua, g, field=1: dict(CELLS))
        st.enter_context(mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work),
                                                      "GAMELAB_HISTORY_DIR": str(self.work / "history")}))

    def save(self, doc, name="a.json", folder=None):
        path = (folder or self.modes) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        return path

    def log(self, text, name="run1"):
        self.save(text, "log.txt", self.work / "pc-runs" / name)

    def store(self, doc, change=None, name="a.json", seeds=None, site="team"):
        """A history store whose run wrote `name`: per ranked team one battle on the squares of the new document, given to
        `change(units, artifact)` first."""
        (self.work / "history").mkdir(exist_ok=True)
        db = sqlite3.connect(self.work / "history" / "battles.db")
        db.executescript("CREATE TABLE runs (run_id, tool, argv, started_at, finished_at, uid, template_hash, seed_list,"
                         " engine_digest); CREATE TABLE sightings (battle_key, run_id, stage, site);"
                         " CREATE TABLE battles (battle_key, units, artifact_id, artifact_level)")
        i = doc["inputs"]
        db.execute("INSERT INTO runs VALUES ('r', 'lineup', ?, 1, 2, ?, ?, ?, 'e')",
                   (json.dumps(["--json", f"/x/{name}"]), i["account"]["uid"], i["template_hash"],
                    json.dumps(seeds or i["seed_list"])))
        for k, r in enumerate(new_doc()["stages"]["1"]["ranking"]):
            n = len(r["team"])
            units = [["hero", t, q] for t, q in zip(r["team"], r["slots"])] + [["pet", p["tid"], p["slot"]] for p in r["pets"]]
            art = [30, 4]
            if change and k == 0:
                units, art = change(units, art)
            self.assertEqual(len(units), n + 1)
            db.execute("INSERT INTO battles VALUES (?, ?, ?, ?)", (k, json.dumps(units), *art))
            db.execute("INSERT INTO sightings VALUES (?, 'r', '1', ?)", (k, site))
            db.execute("INSERT INTO battles VALUES (?, ?, 31, 2)", (f"s{k}", json.dumps([[*u[:2], 1] for u in units])))
            db.execute("INSERT INTO sightings VALUES (?, 'r', '1', 'search')", (f"s{k}",))  # a placement: never compared
        db.commit()
        db.close()

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = starts.main(list(argv))
        return rc, out.getvalue()

    def stage(self, name="a.json", stage="1"):
        return json.loads(self.side.read_text(encoding="utf-8"))["files"][f"acct1/{name}"]["stages"][stage]

    def refused(self, doc, reason):
        """The file is not derived for `reason`; its cells are stored all the same."""
        self.save(doc)
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        got = self.stage()
        self.assertIn(reason, got["why"])
        self.assertEqual(set(got), {"cells", "why"})
        self.assertIn("derived 0, not derived 1", out)
        self.assertIn(reason, out)
        return got

    # ---- derived
    def test_old_file_gets_what_the_run_itself_wrote(self):
        new, path = new_doc()["stages"]["1"], self.save(old_doc())
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        doc = json.loads(self.side.read_text(encoding="utf-8"))
        self.assertEqual(doc["version"], 1)
        self.assertEqual(doc["files"]["acct1/a.json"]["mtime_ns"], path.stat().st_mtime_ns)
        got = self.stage()
        self.assertEqual(got["cells"], new["start"]["cells"])
        self.assertEqual(got["artifact"], new["start"]["artifact"])
        self.assertEqual(got["teams"], {"-".join(map(str, r["team"])): {"slots": r["slots"], "pets": r["pets"]}
                                        for r in new["ranking"]})
        self.assertTrue(got["teams"])
        self.assertEqual(set(got), {"cells", "artifact", "teams"})
        self.assertTrue(out.splitlines()[-1].endswith("derived 1, not derived 0"), out)
        self.assertEqual(self.scanned, ["c"])  # the capture the file names is read first, and then no other

    def test_second_units_and_a_pet_of_two_units(self):
        pets = (lineup, "team_pets", lambda lua, heroes, rule, subs=(): (9001, 9002))
        with mock.patch.dict(world.SUBS, {2: 5016}):
            new = world.run(["--place-when", "always"], patches=[pets])[2]
            new["inputs"]["pool"] = "1,2,3,4,5,6"
            self.patch(*pets[:2], pets[2])
            self.save(new, "new.json")
            old = copy.deepcopy(new)
            del old["stages"]["1"]["start"]
            for r in old["stages"]["1"]["ranking"]:
                del r["slots"], r["pets"]
            self.save(old)
            rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        got = self.stage()["teams"]
        for r in new["stages"]["1"]["ranking"]:
            self.assertEqual(got["-".join(map(str, r["team"]))], {"slots": r["slots"], "pets": r["pets"]})
            self.assertEqual(len(r["slots"]), 5 + (2 in r["team"]) + 2)

    def test_npc_unit_leaves_the_pool_and_its_square(self):
        self.patch(lineup, "field_npcs", return_value=((77, 6, 8),))
        doc = old_doc()
        doc["stages"]["1"]["ranking"] = [r for r in doc["stages"]["1"]["ranking"] if 6 not in r["team"]]
        self.save(doc)
        with mock.patch.object(lineup, "run_templates", wraps=lineup.run_templates) as rt:
            self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(rt.call_args.args[3], [1, 2, 3, 4, 5])
        for t in self.stage()["teams"].values():
            self.assertNotIn(8, t["slots"])

    def test_battle_field_reaches_the_cells_and_the_template(self):
        self.save(old_doc(battle={"kind": "dream-hunt", "field": 2}))
        with mock.patch.object(lineup, "run_templates", wraps=lineup.run_templates) as rt:
            self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(rt.call_args.args[-1], 2)
        self.assertEqual(lineup.group_cells.call_args.args[2], 2)

    # ---- refused
    def test_refuses_another_pack(self):
        got = self.refused(old_doc(pack_hash="q"), "another script pack")
        self.assertEqual(len(got["cells"]), 13)
        self.assertEqual(self.scanned, [])  # no template is looked for

    def test_refuses_without_a_pool(self):
        for pool in (None, "", "1,x"):
            with self.subTest(pool=pool):
                self.refused(old_doc(pool=pool), "hero pool")

    def test_refuses_a_missing_template(self):
        self.refused(old_doc(template_hash="gone"), "no capture holds the template")
        self.assertEqual(self.scanned, ["c", "a"])

    def test_refuses_a_field_that_needs_a_fit_in_an_old_file_only(self):
        small = {q: xy for q, xy in CELLS.items() if q <= 10}
        self.patch(lineup, "group_cells", side_effect=lambda lua, g, field=1: dict(small))
        self.patch(host, "new_runtime", side_effect=world.SmallField.Lua)
        got = self.refused(old_doc(), "every square of the template")
        self.assertEqual(len(got["cells"]), 10)
        answer = starts.derive(world.SmallField.Lua(), new_doc(), {new_doc()["inputs"]["template_hash"]: (
            world._Up().fields[0].self, world.make_data())}, "p")["1"]
        self.assertNotIn("why", answer)
        self.assertTrue(all(max(t["slots"]) <= 10 for t in answer["teams"].values()))

    def test_the_crystals_square_as_the_run_had_it(self):
        """OPT-76: a file from before the square was kept free was played on it; a later one was not."""
        q = squares()[0]
        self.patch(lineup, "defend_squares", side_effect=lambda lua, g: (q,))
        moved = new_doc()  # written after the square was kept free and before the entry was: its own squares
        for r in moved["stages"]["1"]["ranking"]:
            r["slots"] = [14 if s == q else s for s in r["slots"]]
        named = old_doc()
        named["inputs"]["battle"]["crystals"] = {"1": q}
        for doc, on in ((old_doc(), True), (new_doc(), True), (named, False), (moved, False)):
            answer = starts.derive(world.FakeLua(), doc, {doc["inputs"]["template_hash"]: (
                world._Up().fields[0].self, world.make_data())}, "p")["1"]
            self.assertNotIn("why", answer)
            for t in answer["teams"].values():
                self.assertEqual(q in t["slots"], on)

    def test_refuses_stages_of_different_pet_rules(self):
        doc = old_doc()
        doc["stages"]["2"] = {**copy.deepcopy(doc["stages"]["1"]), "rule": 3}
        self.patch(lineup, "use_camp_pet", side_effect=lambda lua, rule: rule == 2)
        self.save(doc)
        rc, out = self.run_main()
        self.assertEqual(rc, 0)
        for s in ("1", "2"):
            self.assertIn("different pet rules", self.stage(stage=s)["why"])
        self.assertIn("derived 0, not derived 2", out)

    def test_refuses_a_search_before_the_pet_rule(self):
        doc = old_doc()
        self.assertTrue(doc["inputs"]["pets"])
        del doc["inputs"]["pet_search"]
        self.refused(doc, "before the pets followed")

    def test_refuses_a_row_on_a_records_own_squares(self):
        doc = old_doc()
        doc["stages"]["1"]["records"] = {"ranking_own": 1}
        self.refused(doc, "record's own squares")

    def test_a_field_the_pack_does_not_hold(self):
        self.patch(lineup, "group_cells", side_effect=RuntimeError("lua"))
        self.assertIsNone(self.refused(old_doc(), "does not hold the field")["cells"])

    def test_artifact_level_from_the_login_is_not_known(self):
        doc = old_doc()
        doc["inputs"]["account"]["parts"]["fairies"] = "changed"
        self.save(doc)
        self.store(doc, lambda units, art: (units, [30, 9]))
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)  # the unknown level is not compared
        got = self.stage()
        self.assertEqual(got["artifact"], [30, None])
        self.assertIn("login", got["artifact_why"])
        self.assertTrue(got["teams"])
        doc["inputs"]["account"]["parts"]["fairies"] = "same"
        self.save(doc)
        self.assertEqual(self.run_main()[0], 1)
        self.assertEqual(starts.artifact_of({"fairies": []}, None, {"fairies": "same"}), (None, None))

    def test_other_shapes_and_unreadable_files(self):
        self.save({"teams": []}, "hunt.json")
        self.save("{\"inputs\": {", "half.json")
        self.save({"inputs": {}, "stages": {"1": {"ranking": []}}}, "odd.json")
        rc, out = self.run_main()
        self.assertEqual(rc, 0)
        self.assertIn("mode files that cannot be read: 1, first acct1/half.json", out)
        self.assertEqual(json.loads(self.side.read_text(encoding="utf-8")), {"version": 1, "files": {}, "crystals": {"75": 4}})

    def test_a_file_of_odd_values_is_named_and_the_others_are_written(self):
        self.save(old_doc())
        rows = old_doc()
        rows["stages"]["1"]["ranking"] = [{}]
        battle, account, template = old_doc(battle="x"), old_doc(account="x"), old_doc(template_hash=[])
        for name, doc, error in (("rows", rows, "KeyError"), ("battle", battle, "AttributeError"), ("acc", account, "AttributeError"),
                                 ("template", template, "TypeError")):
            with self.subTest(name):
                path = self.save(doc, "odd.json")
                rc, out = self.run_main()
                self.assertEqual(rc, 0, out)
                self.assertIn(f"skipped, the file has another shape: acct1/odd.json: {error}: ", out)
                self.assertEqual(list(json.loads(self.side.read_text(encoding="utf-8"))["files"]), ["acct1/a.json"])
                path.unlink()
        self.save(rows, "odd.json")  # a real difference still writes nothing
        self.side.unlink()
        self.store(old_doc(), lambda u, a: (u, [31, 4]))
        rc, out = self.run_main()
        self.assertEqual(rc, 1)
        self.assertIn("nothing written", out)
        self.assertIn("acct1/odd.json", out)
        self.assertFalse(self.side.exists())

    # ---- the proof
    def test_the_teams_are_counted_by_what_they_were_held_against(self):
        doc, n = old_doc(), len(new_doc()["stages"]["1"]["ranking"])
        self.save(doc)
        line = "teams derived: {}; held against a stored battle {}, only against the result's own squares {}, only against a run log {} "
        self.assertIn(line.format(n, 0, 0, 0), self.run_main()[1])
        self.log(log_text(doc, "a.json"))
        self.assertIn(line.format(n, 0, 0, n), self.run_main()[1])
        self.store(doc)
        self.assertIn(line.format(n, n, 0, 0), self.run_main()[1])

    def test_proof_against_stored_battles(self):
        doc, n = old_doc(), len(new_doc()["stages"]["1"]["ranking"])
        self.save(doc)
        for site in ("team", "record-team"):
            self.store(doc, site=site)
            rc, out = self.run_main()
            self.assertEqual(rc, 0, out)
            self.assertIn(f"equal to what was played: {n} of {n} comparisons (stored battles {n} of {n}, run logs 0 of 0", out)
            (self.work / "history" / "battles.db").unlink()

    def test_proof_fails_on_any_difference_and_writes_nothing(self):
        doc, n = old_doc(), len(new_doc()["stages"]["1"]["ranking"])
        self.save(doc)
        cases = {"square": lambda u, a: ([[*u[0][:2], 1], *u[1:]], a), "pet": lambda u, a: ([*u[:-1], ["pet", 9002, 7]], a),
                 "pet square": lambda u, a: ([*u[:-1], ["pet", 9001, 13]], a),
                 "artifact": lambda u, a: (u, [31, 4]), "level": lambda u, a: (u, [30, 5])}
        for name, change in cases.items():
            with self.subTest(name):
                self.store(doc, change)
                rc, out = self.run_main()
                self.assertEqual(rc, 1)
                self.assertIn(f"stored battles {n - 1} of {n}", out)
                self.assertIn("differs: stored battles: acct1/a.json stage 1 2-3-4-5-6: played", out)
                self.assertFalse(self.side.exists())
                (self.work / "history" / "battles.db").unlink()

    def test_a_run_of_other_seeds_is_not_this_files(self):
        doc = old_doc()
        self.save(doc)
        self.store(doc, seeds=[1])
        self.assertIn("stored battles 0 of 0", self.run_main()[1])

    def test_no_history_store(self):
        self.save(old_doc())
        rc, out = self.run_main()
        self.assertEqual(rc, 0)
        self.assertIn("no history store", out)
        self.assertIn("equal to what was played: 0 of 0", out)
        self.assertFalse((self.work / "history").exists())
        self.assertTrue(self.stage()["teams"])

    def test_proof_against_run_logs(self):
        doc = old_doc()
        self.save(doc)
        self.log(log_text(doc, "a.json"))
        other = copy.deepcopy(doc)
        other["inputs"]["account"]["login_ms"] = 9_000_000
        self.log(log_text(other, "a.json", slots="[1, 2]"), "run2")  # a run of another login saved this name: not compared
        self.log(log_text(doc, "a.json").rsplit("saved", 1)[0], "run3")  # saved nothing
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        self.assertIn("run logs 1 of 1", out)
        moved = squares()
        moved[-1] -= 1
        for name, kw in {"squares": {"slots": json.dumps(moved)}, "level": {"art": "[(30, 3, 'x')]"},
                         "no artifact": {"art": "[]"}, "field": {"n": 12}}.items():
            with self.subTest(name):
                self.log(log_text(doc, "a.json", **kw))
                rc, out = self.run_main()
                self.assertEqual(rc, 1)
                self.assertIn("run logs 0 of 1", out)

    def test_a_new_file_is_proof_and_not_written(self):
        doc, n = new_doc(), len(new_doc()["stages"]["1"]["ranking"])
        own = doc["stages"]["1"]["ranking"][-1]
        del own["slots"], own["pets"]  # played on a record's own squares: says nothing, is not compared
        self.save(doc)
        rc, out = self.run_main()
        self.assertEqual(rc, 0, out)
        self.assertIn(f"the result's own squares {n - 1} of {n - 1}); derived 0, not derived 0", out)
        self.assertEqual(json.loads(self.side.read_text(encoding="utf-8"))["files"], {})
        for change in (lambda s: s["ranking"][0]["slots"].reverse(), lambda s: s["start"].update(artifact=None),
                       lambda s: s["start"]["cells"].pop("13")):
            bad = copy.deepcopy(doc)
            change(bad["stages"]["1"])
            self.save(bad)
            self.assertEqual(self.run_main()[0], 1)

    def test_prove_stages_writes_nothing_of_the_stage_files(self):
        self.save(old_doc())
        self.save(old_doc(), "1-key.json", self.work / "lineup")
        self.save(old_doc(pool=None), "2-key.json", self.work / "lineup")
        self.store(old_doc(), name="1-key.json")
        rc, out = self.run_main()
        self.assertIn("stored battles 0 of 0", out)
        rc, out = self.run_main("--prove-stages")
        self.assertEqual(rc, 0, out)
        self.assertIn("stored battles 6 of 6", out)
        self.assertIn("stage results, for the proof only: derived 1 of 2", out)
        self.assertTrue(out.splitlines()[-1].endswith("derived 1, not derived 0"))  # the mode results only
        self.assertEqual(list(json.loads(self.side.read_text(encoding="utf-8"))["files"]), ["acct1/a.json"])

    # ---- files
    def test_a_half_written_side_file_is_replaced_and_a_failed_write_keeps_the_old_one(self):
        self.save(old_doc())
        self.save("{\"version\": 1, \"fi", starts.FILE, self.side.parent)
        self.assertEqual(self.run_main()[0], 0)
        good = self.side.read_text(encoding="utf-8")
        self.assertTrue(json.loads(good)["files"])
        with mock.patch.object(starts.json, "dump", side_effect=lambda d, f, **k: (f.write("{\"ver"), 1 / 0)):
            with self.assertRaises(ZeroDivisionError):
                self.run_main()
        self.assertEqual(self.side.read_text(encoding="utf-8"), good)
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual([p.name for p in self.side.parent.iterdir()], [starts.FILE])

    def test_a_file_that_changes_between_reading_and_writing_is_left_out(self):
        self.save(old_doc(), "b.json")
        path, real = self.save(old_doc()), starts.derive

        def change(*a):
            os.utime(path, ns=(1, path.stat().st_mtime_ns + 1_000_000_000))
            return real(*a)
        with mock.patch.object(starts, "derive", change):
            rc, out = self.run_main()
        self.assertEqual(rc, 0)
        self.assertIn(f"not derived: {starts.CHANGED}: 1", out)
        self.assertIn("derived 1, not derived 1", out)
        self.assertEqual(list(json.loads(self.side.read_text(encoding="utf-8"))["files"]), ["acct1/b.json"])
        with mock.patch.object(starts, "derive", lambda *a: (path.unlink(missing_ok=True), real(*a))[1]):
            self.assertIn("derived 1, not derived 1", self.run_main()[1])  # gone altogether

    def test_never_writes_inside_the_repository(self):
        with self.assertRaises(InsideRepoError):
            starts.write(REPO_ROOT / "web" / starts.FILE, {}, {})

    def test_no_pack_or_no_modes_folder(self):
        with mock.patch.object(host, "available", return_value=False), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(starts.main([]), 2)
        self.assertIn("no decoded pack", err.getvalue())
        self.modes.rmdir()
        self.modes.parent.rmdir()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(starts.main([]), 2)
        self.assertIn("no folder", err.getvalue())

    def test_not_part_of_the_result_key(self):
        from tools import stage_pngs
        self.assertFalse([f for f in stage_pngs.CODE_FILES if "starts" in str(f)])


if __name__ == "__main__":
    unittest.main()
