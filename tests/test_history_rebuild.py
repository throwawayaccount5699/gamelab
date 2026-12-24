"""OPT-21 step 6: `history.rebuild` gives back what `lineup._play` needs to repeat a logged battle.

Synthetic (the fakes of test_lineup_history): log, merge, rebuild, play under a second run: same input hash, the merge
says duplicate. Real data (skips without the work folder): one real battle through `lineup._init(..., log=...)`.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from tools import history, lineup
from tests.test_lineup_history import Base, Hero, make_data, UID


def _sub(tid=5016, hid=2, slot=6):
    return {"slotID": slot, "unitKey": {"subordinate": {"uid": UID, "tid": tid,
                                                        "superior": {"player": {"uid": UID, "hid": hid}}}}}


class Rebuild(Base):
    def setUp(self):
        super().setUp()
        self.hist = Path(self._tmp.name) / "hist"

    def run_log(self):
        run = history.start_run("t", [], {"pack_hash": "p"}, {"1": "line"}, path=self.hist)
        lineup._close_log()
        lineup._open_log(run.log)
        return run

    def merged(self, play):
        run = self.run_log()
        play()
        lineup._close_log()
        run.finish()
        with history.Store(self.hist) as st:
            keys = [r[0] for r in st.db.execute("SELECT battle_key FROM battles ORDER BY rowid")]
            return keys, st.db.execute("SELECT inserted, duplicates, conflicts FROM runs WHERE run_id=?",
                                       (run.run_id,)).fetchone()

    def replay(self, key):
        with history.Store(self.hist) as st:
            r = history.rebuild(st, key)
            ih = st.db.execute("SELECT input_hash FROM battles WHERE battle_key=?", (key,)).fetchone()[0]
        lineup._close_log()
        lineup._W.update(data=type(make_data()).FromString(r["data"]), team=r["team"], roster=r["roster"],
                         ults=r["ults"])
        out = self.merged(lambda: lineup._play(r["task"]))
        return r, ih, out

    def strip_pet_start(self):
        """Store the team template as OPT-21 logged it: with `pets`, without a `pet_start` key."""
        with history.Store(self.hist) as st:
            (sha,), = st.db.execute("SELECT team_blob FROM battles").fetchall()
            tpl = json.loads(bytes(st.db.execute("SELECT data FROM blobs WHERE sha256=?", (sha,)).fetchone()[0]))
            self.assertIn("pet_start", tpl)
            del tpl["pet_start"]
            st.db.execute("UPDATE blobs SET data=? WHERE sha256=?", (json.dumps(tpl).encode("utf-8"), sha))
            st.db.commit()

    def check(self, task, subs=None, flip=None, old=None):
        self.set_w(subs=subs)
        if old is not None:
            lineup._W["team"] = old(lineup._W["team"])
        before = json.loads(history.canon(lineup._W["team"]))

        def play():
            if flip:
                lineup._play_hero((flip[0], flip[1], task))
            else:
                lineup._play(task)
        (key,), (ins, dup, con) = self.merged(play)
        self.assertEqual((ins, dup, con), (1, 0, 0))
        with history.Store(self.hist) as st:
            logged = st.db.execute("SELECT input_hash FROM battles").fetchone()[0]
        self.set_w(subs=subs)
        if old is not None:
            lineup._W["team"] = old(lineup._W["team"])
            self.strip_pet_start()
        r, ih, (keys, (ins2, dup2, con2)) = self.replay(key)
        self.assertEqual(ih, logged)
        self.assertEqual((keys, ins2, dup2, con2), ([key], 0, 1, 0))
        with history.Store(self.hist) as st:
            self.assertEqual(st.db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0], 2)
        return r, before

    def test_plain_team(self):
        r, _ = self.check(self.task(stage=1))
        self.assertEqual(r["task"], (1, 1, 2, (1, 2, 3, 4, 5), 7, None, (8, 10, 4, 5, 12)))
        self.assertEqual(r["team"], lineup._W["team"])
        self.assertEqual(r["roster"], {t: self.roster[t] for t in (1, 2, 3, 4, 5)})
        self.assertEqual(r["ults"], "backstage")

    def test_field_index_is_replayed_from_the_template(self):  # OPT-47 step 9a
        """A K=2 battle logged, rebuilt and played again through `_init`'s inputs gives the logged input hash; with
        the template's `field` key deleted the hash differs."""
        self.set_w()
        lineup._W["team"]["field"] = 2
        (key,), (ins, _, _) = self.merged(lambda: lineup._play(self.task(stage=1)))
        self.assertEqual(ins, 1)
        with history.Store(self.hist) as st:
            r = history.rebuild(st, key)
            logged = st.db.execute("SELECT input_hash FROM battles WHERE battle_key=?", (key,)).fetchone()[0]
        self.assertEqual(r["team"]["field"], 2)

        def replay(team):
            lineup._close_log()
            lineup._W.update(data=type(make_data()).FromString(r["data"]), team=team, roster=r["roster"],
                             ults=r["ults"])
            return self.merged(lambda: lineup._play(r["task"]))[1]
        self.assertEqual(replay(r["team"]), (0, 1, 0))  # the same hash: a duplicate sighting
        bare = {k: v for k, v in r["team"].items() if k != "field"}
        self.hist = Path(self._tmp.name) / "hist_bare"
        self.assertNotEqual(bare, r["team"])
        replay(bare)
        with history.Store(self.hist) as st:
            (other,), = st.db.execute("SELECT input_hash FROM battles").fetchall()
        self.assertNotEqual(other, logged)

    def old_blob(self):
        """Rewrite the logged team blob's `subs` as OPT-21..57 wrote it: {hero: unit}."""
        with history.Store(self.hist) as st:
            (sha,), = st.db.execute("SELECT team_blob FROM battles").fetchall()
            tpl = json.loads(bytes(st.db.execute("SELECT data FROM blobs WHERE sha256=?", (sha,)).fetchone()[0]))
            tpl["subs"] = {h: us[0] for h, us in tpl["subs"].items()}
            st.db.execute("UPDATE blobs SET data=? WHERE sha256=?", (json.dumps(tpl).encode("utf-8"), sha))
            st.db.commit()

    def rebuilt(self, subs, slots, old=False):
        self.set_w(subs=subs)
        (key,), _ = self.merged(lambda: lineup._play(self.task(heroes=(3, 2, 1), slots=slots)))
        if old:
            self.old_blob()
        with history.Store(self.hist) as st:
            return history.rebuild(st, key)

    def test_old_blob_subs_is_a_one_item_list(self):  # OPT-58
        r = self.rebuilt({2: [_sub()]}, (13, 11, 9, 6), old=True)
        self.assertEqual(r["team"]["subs"], {2: [_sub()]})
        self.assertEqual(len(r["task"][6]), len(lineup.team_units(r["team"], r["task"][3])))

    def test_new_blob_keeps_both_units_and_empty_stays(self):  # OPT-58
        two = [_sub(5021), _sub(5027, slot=5)]
        r = self.rebuilt({2: two}, (13, 11, 9, 6, 5))
        self.assertEqual(r["team"]["subs"], {2: two})
        self.assertEqual(len(r["task"][6]), 5)
        self.hist = Path(self._tmp.name) / "hist2"
        self.assertEqual(self.rebuilt(None, (13, 11, 9))["team"]["subs"], {})

    def test_subordinate_and_order(self):
        r, _ = self.check(self.task(heroes=(3, 2, 1), slots=(13, 11, 9, 6)), subs={2: [_sub()]})
        self.assertEqual(r["task"][3:], ((3, 2, 1), 7, None, (13, 11, 9, 6)))
        self.assertEqual(list(r["team"]["subs"]), [2])  # int key again
        self.assertEqual(r["team"]["subs"][2], [_sub()])

    def test_artifact_task(self):
        r, _ = self.check(self.task(art=(44, 9)))
        self.assertEqual(r["task"][5], (44, 9))

    def test_flip_swapped_hero(self):
        flip = Hero(tid=3, level=99).SerializeToString()
        r, _ = self.check(self.task(), flip=(3, flip))
        self.assertEqual(r["roster"][3], flip)
        self.assertEqual(lineup._W["roster"][3], flip)  # rebuilt roster played without _play_hero

    def test_bytes_in_team_come_back(self):
        self.set_w()
        lineup._W["team"]["self"]["blob"] = b"\x00\xff"
        (key,), _ = self.merged(lambda: lineup._play(self.task()))
        with history.Store(self.hist) as st:
            self.assertEqual(history.rebuild(st, key)["team"]["self"]["blob"], b"\x00\xff")

    def test_unknown_key_and_missing_blobs(self):
        (key,), _ = self.merged(lambda: lineup._play(self.task()))
        with history.Store(self.hist) as st:
            with self.assertRaises(LookupError):
                history.rebuild(st, "nope")
            for kind in ("btdata_base", "team_template", "hero"):
                st.db.execute("BEGIN")
                st.db.execute("DELETE FROM blobs WHERE kind=?", (kind,))
                with self.assertRaisesRegex(LookupError, kind):
                    history.rebuild(st, key)
                st.db.execute("ROLLBACK")
            self.assertEqual(history.rebuild(st, key)["task"][3], (1, 2, 3, 4, 5))


def _old_pets():
    """Pet units as a template logged before OPT-27 stored them: the pet's subordinate, then the pet."""
    return [{"slotID": 3, "unitKey": {"subordinate": {"uid": UID, "tid": 5078, "superior": {"campPet": {
                "uid": UID, "tid": 5120}}}}},
            {"slotID": 2, "unitKey": {"campPet": {"uid": UID, "tid": 5120}}}]


def _old(pets):
    """A template as logged before OPT-27: `pets` holds the pet units, there is no `pet_start` (the test drops the key from the stored blob)."""
    def make(team):
        team = dict(team, pet_start=None)
        team["pets"] = pets
        return team
    return make


class OldTemplate(Rebuild):
    """SIM-9: a template with `pets` and no `pet_start` rebuilds to its stored input hash."""

    def played(self, r, heroes=(1, 2, 3, 4, 5)):
        return lineup.slot_units(r["team"], UID, heroes, lineup.default_slots(r["team"], heroes), ())

    def test_old_template_two_pet_units(self):
        pets = _old_pets()
        r, _ = self.check(self.task(), old=_old(pets))
        self.assertIsNone(r["team"]["pet_start"])
        self.assertEqual(r["team"]["pets"], pets)
        out = self.played(r)
        self.assertEqual(out[:2], pets)
        self.assertEqual([u["unitKey"]["player"]["hid"] for u in out[2:]], [1, 2, 3, 4, 5])

    def test_old_template_empty_pets(self):
        r, _ = self.check(self.task(), old=_old([]))
        self.assertIsNone(r["team"]["pet_start"])
        self.assertEqual([u["unitKey"]["player"]["hid"] for u in self.played(r)], [1, 2, 3, 4, 5])

    def test_old_template_with_hero_subordinate(self):
        pets = _old_pets()
        r, _ = self.check(self.task(), subs={2: [_sub()]}, old=_old(pets))
        out = self.played(r)
        self.assertEqual(out[:2], pets)
        self.assertEqual([u["slotID"] for u in out[2:]], [8, 10, 4, 5, 12, 6])
        self.assertIn("subordinate", out[-1]["unitKey"])

    def test_new_template_without_pets_key_is_unchanged(self):
        self.set_w()
        tpl = lineup._W["team"]
        self.assertIsNotNone(tpl["pet_start"])
        self.assertNotIn("pets", tpl)
        out = lineup.slot_units(tpl, UID, (1, 2, 3, 4, 5), lineup.default_slots(tpl, (1, 2, 3, 4, 5)), (9001,))
        self.assertIn("campPet", out[0]["unitKey"])
        self.assertEqual(len(out), 6)

    def test_new_template_with_pet_start_none(self):
        self.set_w()
        tpl = dict(lineup._W["team"], pet_start=None)
        out = lineup.slot_units(tpl, UID, (1, 2, 3, 4, 5), lineup.default_slots(tpl, (1, 2, 3, 4, 5)), ())
        self.assertEqual([u["unitKey"]["player"]["hid"] for u in out], [1, 2, 3, 4, 5])

    def test_template_pets_with_rule_pets_raise(self):
        self.set_w()
        # real pet_start squares, so split_slots accepts the rule pets and only the guard in slot_units can raise
        tpl = dict(lineup._W["team"], pets=_old_pets())
        self.assertTrue(tpl["pet_start"])
        with self.assertRaisesRegex(ValueError, "template carries pet units and the rule adds pets"):
            lineup.slot_units(tpl, UID, (1, 2, 3, 4, 5), lineup.default_slots(tpl, (1, 2, 3, 4, 5)), (9001,))


class RealEngine(unittest.TestCase):
    def test_real_battle_rebuilds_to_the_same_hash(self):
        from gamelab.paths import main_checkout, work_dir, WORK_DIR_NAME
        old = os.environ.get("GAMELAB_WORK_DIR")
        self.addCleanup(lambda: os.environ.pop("GAMELAB_WORK_DIR", None) if old is None
                        else os.environ.__setitem__("GAMELAB_WORK_DIR", old))
        from gamelab.sim import host
        if not host.available():
            self.skipTest("no decoded pack")
        from gamelab.server import codec
        from tools import stage_pngs
        streams = work_dir("captures") / "streams"
        if not streams.is_dir():
            streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        if not streams.is_dir():
            self.skipTest("no captures")
        pool, key = host.pool(), codec.request_key()
        caps, _ = stage_pngs.discover_captures(streams, pool, key)
        from gamelab import accounts as registry
        from tools import accounts
        try:  # with several accounts registered: the login of the registry's `acct1`, else the only one
            acc = accounts.read_account(caps, pool, key, acct="acct1" if "acct1" in registry.load() else None)
        except registry.AccountError as e:
            self.skipTest(f"no single account to play (register acct1): {e}")
        except ValueError:
            self.skipTest("no login and template in the captures")
        if acc["data"] is None:
            self.skipTest("no template")
        data = acc["data"]
        tpl = host.lua_shape(acc["up"].fields[0].self)
        lua = host.new_runtime()
        host.load(lua)
        team = lineup.template_team(tpl, lineup.use_camp_pet(lua, data.attrRuleID))
        heroes = tuple(u["unitKey"]["player"]["hid"] for u in tpl["slotUnits"] if "player" in u["unitKey"])
        roster = {h.tid: h.SerializeToString() for h in data.self.players[0].heroes}
        if not heroes or not set(heroes) <= set(roster):
            self.skipTest("template heroes are not in its roster")
        saved = dict(lineup._W)
        self.addCleanup(lambda: (lineup._close_log(), lineup._W.clear(), lineup._W.update(saved)))
        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "history"

            def one(init_args, task):
                run = history.start_run("t", [], {"pack_hash": "p"}, {"1": "x"}, path=hist)
                lineup._init(str(work_dir()), *init_args, "backstage", run.log)
                res = lineup._play(task)
                lineup._close_log()
                run.finish()
                with history.Store(hist) as st:
                    return res, st.db.execute("SELECT inserted, duplicates, conflicts FROM runs WHERE run_id=?",
                                              (run.run_id,)).fetchone()
            task = (1, data.groupID, data.attrRuleID, heroes, data.seed)
            res, counts = one((data.SerializeToString(), team, roster), task)
            self.assertIsNotNone(res[3])
            self.assertEqual(counts, (1, 0, 0))
            with history.Store(hist) as st:
                (bk, ih), = st.db.execute("SELECT battle_key, input_hash FROM battles").fetchall()
                r = history.rebuild(st, bk)
            self.assertEqual(r["task"][1:5], task[1:])
            res2, counts2 = one((r["data"], r["team"], r["roster"]), r["task"])
            self.assertEqual(res2[3:], res[3:])
            self.assertEqual(counts2, (0, 1, 0))
            with history.Store(hist) as st:
                self.assertEqual(st.db.execute("SELECT COUNT(*) FROM battles").fetchone()[0], 1)
                self.assertEqual(st.db.execute("SELECT COUNT(*) FROM sightings").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
