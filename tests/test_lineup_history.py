"""OPT-21 step 2: the battle history hook in tools.lineup._play and its site wrappers; OPT-24: tools.share_image's
command line.

Synthetic: a hand-made schema with the field names of msg.BtData / msg.BtPlayerSet / msg.Hero, a fake Lua and a fake
host (everything `_play` touches). Real data (skips without the work folder or the decoded pack): the same battle
played three times, across two `_init` calls, logs one input hash and one outcome.
"""
import argparse
import contextlib
import io
import json
import os
import inspect
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tools import history, lineup

U32, I64, F32, MSG = 13, 3, 2, 11
ONE, MANY = 1, 3


def _classes():
    f = descriptor_pb2.FileDescriptorProto(name="t_history.proto", package="t", syntax="proto3")

    def msg(name, *fields):
        m = f.message_type.add(name=name)
        for i, (fname, typ, label, *ref) in enumerate(fields, 1):
            m.field.add(name=fname, number=i, type=typ, label=label, **({"type_name": ".t." + ref[0]} if ref else {}))

    msg("Hero", ("tid", U32, ONE), ("level", U32, ONE))
    msg("Buff", ("id", U32, ONE), ("params", F32, MANY))
    msg("Fairy", ("tid", U32, ONE), ("level", U32, ONE), ("arg", U32, ONE))
    msg("Player", ("uid", I64, ONE), ("heroes", MSG, MANY, "Hero"), ("buffs", MSG, MANY, "Buff"),
        ("fairies", MSG, MANY, "Fairy"))
    msg("Side", ("players", MSG, MANY, "Player"))
    msg("BtData", ("seed", U32, ONE), ("groupID", U32, ONE), ("attrRuleID", U32, ONE), ("self", MSG, ONE, "Side"))
    pool = descriptor_pool.DescriptorPool()
    pool.Add(f)
    return (message_factory.GetMessageClass(pool.FindMessageTypeByName("t.BtData")),
            message_factory.GetMessageClass(pool.FindMessageTypeByName("t.Hero")))


BtData, Hero = _classes()
UID = 5


def make_data():
    d = BtData(seed=7, groupID=1, attrRuleID=2)
    p = d.self.players.add(uid=UID)
    p.buffs.add(id=97, params=[3.0])
    p.fairies.add(tid=30, level=4, arg=1)
    return d


def make_team(subs=None):
    units = [{"slotID": s, "unitKey": {"player": {"uid": UID, "hid": h}}} for s, h in zip((8, 10, 4, 5, 12), range(1, 6))]
    units += [{"slotID": 7, "unitKey": {"campPet": {"tid": 9001}}}]
    tpl = lineup.template_team({"teamID": 1, "slotUnits": units, "fairies": [{"uid": UID, "fairyID": 30}]}, True)
    tpl["subs"].update(subs or {})
    return tpl


class FakeLua:
    """eval(code) -> a callable: the stage lookup gives (field, scene, {1: w1, 2: w2}); the twin probes answer."""
    fail = False

    def eval(self, code):
        if "PatternParam" in code:  # OPT-76: no group is of pattern Defend; tests that want one patch lineup.defend_squares
            return lambda group: None
        if "NPCList" in code:  # OPT-47 step 9c: no field has NPC units; tests that want some patch lineup.field_npcs
            return lambda *a: None
        if "TWIN_RATIOS end" in code:
            return lambda: {1: 0.3, 2: 0.1}
        if "twinssis ~= nil" in code:
            return lambda: True
        if "UseCampPet" in code:
            return lambda rule: True
        if "getCampPetActive" in code:  # OPT-27: the engine's rule picks camp 5, whose pet is 9001 (no subordinate)
            return lambda rule, *tids: 5
        if "getUnitIDByCampPetID" in code:
            return lambda camp: (9001, 0)

        def lookup(gid):
            if self.fail:
                raise RuntimeError("lookup failed")
            return 11, 12, {1: 21, 2: 22}
        return lookup

    def execute(self, code):
        pass


class FakeHost:
    def __init__(self):
        self.fail = False
        self.runtimes = 0

    def lua_shape(self, d):
        return {"seed": d.seed}

    def run(self, lua, msg, ults=None):
        if self.fail:
            raise RuntimeError("engine broke")
        return {"result": 1, "damage": 100 + msg["data"]["seed"], "battleSecs": 33}

    def new_runtime(self):
        self.runtimes += 1
        return FakeLua()

    def load(self, lua):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self._saved = dict(lineup._W)
        lineup._W.clear()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "history"
        self.host = FakeHost()
        self.roster = {t: Hero(tid=t, level=10 + t).SerializeToString() for t in range(1, 8)}
        self.set_w()
        self.addCleanup(self.restore)

    def restore(self):
        lineup._close_log()
        lineup._W.clear()
        lineup._W.update(self._saved)

    def set_w(self, subs=None, roster=None):
        lineup._W.update(lua=FakeLua(), host=self.host, data=make_data(), hero=Hero, team=make_team(subs),
                         roster=roster or self.roster, look=None, ults="backstage", site="team", log=None)

    def open(self):
        lineup._open_log({"dir": str(self.dir), "run_id": "ab12"})
        self.spool = lineup._W["log"]
        return self.spool

    def lines(self):
        files = sorted((self.dir / "spool").glob("*.jsonl")) if (self.dir / "spool").is_dir() else []
        return [json.loads(x) for f in files for x in f.read_text(encoding="utf-8").splitlines()]

    def battles(self):
        return [x for x in self.lines() if x["k"] == "battle"]

    def blobs(self):
        return [x for x in self.lines() if x["k"] == "blob"]

    @staticmethod
    def task(stage=1, group=1, rule=2, heroes=(1, 2, 3, 4, 5), seed=7, art=None, slots=None):
        return (stage, group, rule, heroes, seed) + ((art, slots) if art or slots else ())


class FieldIndex(Base):
    """OPT-47 step 9a: `_play` reads the field index from the team template (`field`, absent: field 1)."""

    def play(self, **team):
        lineup._W["team"].update(team)
        seen, codes = [], []
        lua = lineup._W["lua"]
        real_eval = lua.eval
        lua.eval = lambda code: (codes.append(code), real_eval(code))[1]
        self.host.run = lambda lua_, msg, ults=None: (seen.append(msg), {"result": 1, "damage": 1, "battleSecs": 1})[1]
        lineup._play(self.task())
        r, = seen[0]["input"]["rounds"]
        return r, [c for c in codes if "FieldIDs" in c]

    def test_no_field_key_plays_field_1(self):
        r, codes = self.play()
        self.assertNotIn("field", lineup._W["team"])
        self.assertEqual((r["roundID"], r["self"]["teamID"], r["oppo"]["monster"]["teamID"]), (1, 1, 1))
        self.assertIn("FieldIDs', gid)[1]", codes[0])

    def test_field_2_is_round_and_both_teams(self):
        r, codes = self.play(field=2)
        self.assertEqual((r["roundID"], r["self"]["teamID"], r["oppo"]["monster"]["teamID"]), (2, 2, 2))
        self.assertIn("FieldIDs', gid)[2]", codes[0])


class Logging(Base):
    def test_without_log_nothing_is_written_and_the_tuple_is_as_before(self):
        self.assertEqual(lineup._play(self.task()), (1, (1, 2, 3, 4, 5), 7, 1, 107))
        self.assertFalse(self.dir.exists())

    def test_default_squares_row_and_blobs(self):
        self.open()
        lineup._play(self.task())
        lineup._play(self.task(seed=8))
        (b, b2), blobs = self.battles(), self.blobs()
        self.assertEqual(b["site"], "team")
        self.assertEqual(b["units"], [["hero", 1, 8], ["hero", 2, 10], ["hero", 3, 4], ["hero", 4, 5],
                                      ["hero", 5, 12], ["pet", 9001, 7]])
        self.assertEqual((b["artifact_id"], b["artifact_level"], b["artifact_swap"]), (30, 4, False))
        self.assertEqual((b["result"], b["damage"], b["battle_secs"], b["error"]), (1, 107, 33, None))
        self.assertEqual((b["uid"], b["buff_id"], b["buff_level"], b["ults"]), (UID, 97, 3.0, "backstage"))
        self.assertEqual((b["stage"], b["group"], b["rule"], b["seed"], b["heroes"]), (1, 1, 2, 7, [1, 2, 3, 4, 5]))
        self.assertEqual(b["state"], lineup.account_state(lineup._W["data"]))
        kinds = sorted(x["kind"] for x in blobs)
        self.assertEqual(kinds, ["btdata_base", "hero", "hero", "hero", "hero", "hero", "team_template"])
        self.assertEqual(b["hero_blobs"], [history.sha(self.roster[t]) for t in (1, 2, 3, 4, 5)])
        self.assertEqual(b["data_blob"], next(x["sha"] for x in blobs if x["kind"] == "btdata_base"))
        self.assertEqual(b["team_blob"], next(x["sha"] for x in blobs if x["kind"] == "team_template"))
        self.assertEqual(len({x["sha"] for x in blobs}), len(blobs))  # each once after two battles
        self.assertEqual(b2["hero_blobs"], b["hero_blobs"])

    def test_explicit_squares_and_a_subordinate(self):
        sub = {"slotID": 6, "unitKey": {"subordinate": {"uid": UID, "tid": 5016,
                                                         "superior": {"player": {"uid": UID, "hid": 2}}}}}
        self.set_w(subs={2: [sub]})
        self.open()
        lineup._play(self.task(heroes=(1, 2, 3), slots=(13, 11, 9, 6)))
        (b,) = self.battles()
        self.assertEqual(b["units"][:4], [["hero", 1, 13], ["hero", 2, 11], ["hero", 3, 9], ["sub", 5016, 6]])
        self.assertEqual(b["units"][4], ["pet", 9001, 7])

    def test_two_subordinate_units_are_logged_in_unit_order(self):  # OPT-58
        def sub(tid, slot):
            return {"slotID": slot, "unitKey": {"subordinate": {"uid": UID, "tid": tid,
                                                                 "superior": {"player": {"uid": UID, "hid": 2}}}}}
        self.set_w(subs={2: [sub(5021, 6), sub(5027, 3)]})
        self.open()
        lineup._play(self.task(heroes=(1, 2, 3), slots=(13, 11, 9, 6, 3)))
        (b,) = self.battles()
        self.assertEqual(b["units"][:5], [["hero", 1, 13], ["hero", 2, 11], ["hero", 3, 9], ["sub", 5021, 6], ["sub", 5027, 3]])

    def test_artifact_task_is_a_swap(self):
        self.open()
        lineup._play(self.task(art=(44, 9)))
        (b,) = self.battles()
        self.assertEqual((b["artifact_id"], b["artifact_level"], b["artifact_swap"]), (44, 9, True))

    def hashes(self, *tasks):
        out = []
        for t in tasks:
            lineup._play(t)
            out.append(self.battles()[-1]["input_hash"])
        return out

    def test_input_hash_follows_exactly_the_input(self):
        self.open()
        base = self.task()
        same, again = self.hashes(base, base)
        self.assertEqual(same, again)
        others = {"seed": self.task(seed=9), "group": self.task(group=3), "rule": self.task(rule=4),
                  "hero": self.task(heroes=(1, 2, 3, 4, 6)), "order": self.task(heroes=(2, 1, 3, 4, 5)),
                  "squares": self.task(slots=(1, 2, 3, 4, 5)),
                  "artifact": self.task(art=(44, 9))}
        keys = list(others)
        got = self.hashes(*others.values())
        self.assertNotIn(same, got)
        self.assertEqual(len(set(got)), len(got), dict(zip(keys, got)))
        self.assertEqual(self.hashes(self.task(stage=99)), [same])  # the stage is not an input
        lineup._W["ults"] = "taps"
        self.assertNotEqual(self.hashes(base)[0], same)
        lineup._W["ults"] = "backstage"
        flip = Hero(tid=3, level=99).SerializeToString()
        lineup._play_hero((3, flip, base))
        self.assertNotIn(self.battles()[-1]["input_hash"], got + [same])
        self.assertEqual(lineup._W["roster"], self.roster)

    def test_host_failure_logs_the_error_and_returns_none(self):
        self.open()
        self.host.fail = True
        self.assertEqual(lineup._play(self.task()), (1, (1, 2, 3, 4, 5), 7, None, 0))
        (b,) = self.battles()
        self.assertEqual((b["result"], b["damage"], b["battle_secs"]), (None, 0, None))
        self.assertEqual(b["error"], "RuntimeError: engine broke")
        self.assertEqual(len(b["input_hash"]), 64)
        self.assertEqual(self.host.runtimes, 1)

    def test_lookup_failure_hashes_a_missing_round_input(self):
        self.open()
        lineup._W["lua"].fail = True
        self.assertEqual(lineup._play(self.task())[3], None)
        (b,) = self.battles()
        d = type(lineup._W["data"])()
        d.CopyFrom(lineup._W["data"])
        del d.self.players[0].heroes[:]
        for t in (1, 2, 3, 4, 5):
            d.self.players[0].heroes.add().CopyFrom(Hero.FromString(self.roster[t]))
        d.seed, d.groupID, d.attrRuleID = 7, 1, 2
        self.assertEqual(b["input_hash"], history.input_hash(d.SerializeToString(deterministic=True), None,
                                                            "backstage"))
        self.assertIn("lookup failed", b["error"])

    def test_each_wrapper_logs_its_site_and_restores_team(self):
        self.open()
        t = self.task()
        lineup._play_slots((1, 1, 2, (1, 2, 3, 4, 5), (8, 10, 4, 5, 12), 7))
        lineup._play_search((1, 1, 2, (1, 2, 3, 4, 5), (8, 10, 4, 5, 12), 7))
        from gamelab.sim import optimize
        orig = optimize.place
        optimize.place = lambda team, ev: (tuple(team), {tuple(team): ev(tuple(team))})
        try:
            lineup._place((1, 1, 2, (1, 2, 3, 4, 5), [7]))
        finally:
            optimize.place = orig
        lineup._play_artifact(((44, 9), 1, 1, 2, (1, 2, 3, 4, 5), 7))
        lineup._twin_ratios(t)
        lineup._play_hero((3, None, t))
        lineup._play(t)
        n_search = [b["site"] for b in self.battles()].count("search")
        self.assertGreater(n_search, 0)
        self.assertEqual([b["site"] for b in self.battles()],
                         ["screen"] + ["search"] * n_search + ["swap", "artifact", "twin", "flip", "team"])
        self.assertEqual(lineup._W["site"], "team")
        with self.assertRaises(KeyError):
            lineup._play_hero((3, None, self.task(heroes=(1, 2, 3, 4, 99))))
        self.assertEqual(lineup._W["site"], "team")
        with self.assertRaises(ValueError):
            with lineup._site("swap"):
                raise ValueError("x")
        self.assertEqual(lineup._W["site"], "team")

    def test_transfer_source_site_and_record_id_through_play(self):
        lineup._open_log({"dir": str(self.dir), "run_id": "ab12", "source": "transfer"})
        lineup._W["log"].record_id = "r1"
        with lineup._site("transfer"):
            lineup._play(self.task())
        self.assertEqual(lineup._W["site"], "team")
        lineup._close_log()
        b = self.battles()
        self.assertEqual(len(b), 1)
        self.assertEqual((b[0]["source"], b[0]["site"], b[0]["record_id"]), ("transfer", "transfer", "r1"))

    def test_spool_failure_turns_logging_off_with_one_warning(self):
        spool = self.open()

        def boom(row):
            raise OSError("disk full")
        spool.battle = boom
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(lineup._play(self.task())[3], 1)
            self.assertEqual(lineup._play(self.task())[3], 1)
        self.assertEqual(err.getvalue().count("warning"), 1)
        self.assertIsNone(lineup._W["log"])

    def test_log_inside_the_repo_warns_and_does_not_raise(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            lineup._open_log({"dir": str(Path(lineup.__file__).resolve().parent.parent / "tmp-history"),
                              "run_id": "ab12"})
        self.assertIn("warning", err.getvalue())
        self.assertIsNone(lineup._W["log"])
        self.assertEqual(lineup._play(self.task())[3], 1)

    def test_wrong_square_count_raises_and_logs_nothing(self):
        self.open()
        with self.assertRaises(ValueError):
            lineup._play(self.task(slots=(1, 2)))
        self.assertEqual(self.battles(), [])

    def test_account_state_is_account_infos(self):
        d = make_data()
        acc = {"uid": UID, "user_ms": 1, "user_dir": "/x/a", "template_ms": 2, "template_dir": "/x/b"}
        self.assertEqual(lineup.account_state(d), lineup.account_info(acc, {}, d)["state"])
        d.self.players[0].buffs.add(id=1)
        d.self.players[0].heroes.add(tid=1)
        self.assertEqual(lineup.account_state(d), lineup.account_state(make_data()))  # heroes, buffs are not state


class ParentSide(unittest.TestCase):
    """OPT-21 step 5: `--history`, `history_run`, `history_finish`, the keyword on the drawing functions."""

    def _args(self, argv=()):
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)
        return ap.parse_args(list(argv))

    def test_result_options_unchanged(self):
        self.assertEqual(lineup.RESULT_OPTIONS, ("extra", "seeds", "ults", "phase1_seeds", "top", "size", "place_when",
                                                 "place", "place_search", "place_top", "place_moves", "pet_search",
                                                 "pet_top", "artifacts", "account",
                                                 "what_if", "score", "pool", "battle_field",  # OPT-32: score, pool; OPT-47: battle_field
                                                 "search_order", "search_budget", "search_further"))  # SIM-23

    def test_a_run_on_luajit_names_its_engine_in_the_store(self):
        stamp = {"engine": "luajit x"}
        for now, meta, want in (({}, {}, None), ({}, {"options": {"top": 5}}, {"top": 5}), (stamp, {}, stamp),
                                (stamp, lambda: {"options": {"top": 5}}, {"top": 5, **stamp})):
            with self.subTest(now=now, want=want), mock.patch.object(lineup.luajit, "stamp", return_value=now), \
                    mock.patch.object(history, "sweep"), mock.patch.object(history, "start_run") as start:
                lineup.history_run(self._args(), "lineup", [], meta, {})
                self.assertEqual(start.call_args[0][2].get("options"), want)

    def test_history_option_in_run_argv_and_rejects_other_values(self):
        ns = self._args()
        self.assertEqual(ns.history, "on")
        argv = lineup.run_argv(ns)
        self.assertEqual(argv[argv.index("--history") + 1], "on")
        self.assertEqual(lineup.run_argv(self._args(argv)), argv)
        self.assertEqual(self._args(argv).history, "on")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self._args(["--history", "maybe"])

    def test_off_returns_none_and_creates_no_folder(self):
        with tempfile.TemporaryDirectory() as t:
            hist = Path(t) / "history"
            with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(hist)}):
                self.assertIsNone(lineup.history_run(self._args(["--history", "off"]), "lineup", [], {}, {}))
            self.assertFalse(hist.exists())

    def test_start_failure_warns_once_and_returns_none(self):
        err = io.StringIO()
        with mock.patch.object(lineup.history, "sweep"), \
                mock.patch.object(lineup.history, "start_run", side_effect=OSError("disk")), \
                contextlib.redirect_stderr(err):
            self.assertIsNone(lineup.history_run(self._args(), "lineup", [], {}, {}))
        self.assertEqual(err.getvalue().count("warning:"), 1)

    def test_start_run_is_given_the_tool_argv_meta_and_stages(self):
        with mock.patch.object(lineup.history, "sweep") as sw, \
                mock.patch.object(lineup.history, "start_run", return_value="RUN") as st:
            self.assertEqual(lineup.history_run(self._args(), "stage_pngs", ["a"], {"uid": 1}, {7: 2}), "RUN")
        sw.assert_called_once_with()
        st.assert_called_once_with("stage_pngs", ["a"], {"uid": 1}, {7: 2})

    def test_meta_builder_not_called_when_off_and_failure_warns_once(self):
        boom = mock.Mock(side_effect=KeyError("uid"))
        self.assertIsNone(lineup.history_run(self._args(["--history", "off"]), "lineup", [], boom, {}))
        boom.assert_not_called()
        err = io.StringIO()
        with mock.patch.object(lineup.history, "sweep"), mock.patch.object(lineup.history, "start_run") as st, \
                contextlib.redirect_stderr(err):
            self.assertIsNone(lineup.history_run(self._args(), "lineup", [], boom, {}))
        boom.assert_called_once_with()
        st.assert_not_called()
        self.assertEqual(err.getvalue().count("warning:"), 1)

    def test_meta_builder_result_goes_to_start_run(self):
        with mock.patch.object(lineup.history, "sweep"), \
                mock.patch.object(lineup.history, "start_run", return_value="RUN") as st:
            self.assertEqual(lineup.history_run(self._args(), "lineup", [], lambda: {"uid": 1}, {}), "RUN")
        st.assert_called_once_with("lineup", [], {"uid": 1}, {})

    def test_finish_none_does_nothing_and_failure_only_warns(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            lineup.history_finish(None)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        run = mock.Mock()
        run.finish.side_effect = RuntimeError("locked")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            lineup.history_finish(run)
        self.assertEqual(err.getvalue().count("warning:"), 1)
        self.assertEqual(out.getvalue(), "")

    def _finished_at(self, hist):
        import sqlite3
        with contextlib.closing(sqlite3.connect(hist / "battles.db")) as c:
            return [r[0] for r in c.execute("SELECT finished_at FROM runs").fetchall()]

    def _real_run(self, hist, exc=None, patch=None):
        """lineup.history_run, then history_finish in a `finally:` (under `exc` when given); (stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(hist)}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            run = lineup.history_run(types.SimpleNamespace(history="on"), "lineup", [], {}, {})
            self.assertIsNotNone(run)
            with contextlib.ExitStack() as st:
                if patch:
                    st.enter_context(patch)
                if exc:
                    with self.assertRaises(type(exc)):
                        try:
                            raise exc
                        finally:
                            lineup.history_finish(run)
                else:
                    try:
                        pass
                    finally:
                        lineup.history_finish(run)
        return out.getvalue(), err.getvalue()

    def test_interrupted_finish_prints_summary_and_leaves_null(self):
        with tempfile.TemporaryDirectory() as t:
            out, _ = self._real_run(Path(t) / "h", exc=KeyboardInterrupt())
            self.assertIn("history:", out)
            self.assertEqual(self._finished_at(Path(t) / "h"), [None])

    def test_clean_finish_sets_it(self):
        with tempfile.TemporaryDirectory() as t:
            out, _ = self._real_run(Path(t) / "h")
            self.assertIn("history:", out)
            self.assertEqual([x is not None for x in self._finished_at(Path(t) / "h")], [True])

    def test_finish_failure_under_interrupt_is_one_warning_and_it_propagates(self):
        with tempfile.TemporaryDirectory() as t:
            _, err = self._real_run(Path(t) / "h", exc=KeyboardInterrupt(),
                                    patch=mock.patch.object(history.Run, "finish", side_effect=OSError("disk")))
            self.assertEqual(err.count("warning:"), 1)

    def test_finish_prints_the_summary(self):
        run = mock.Mock()
        run.finish.return_value = {"spooled": 2, "by_site": {"flip": 2}, "inserted": 2, "duplicates": 0, "conflicts": 0}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            lineup.history_finish(run)
        self.assertIn("history: 2 battles spooled (flip 2), 2 inserted", out.getvalue())

    def test_drawing_functions_take_history_last_by_keyword(self):
        from tools import share_image
        for fn, before in ((share_image.units_on_field, ["captures", "stage", "team", "artifact", "seeds", "ults",
                                                         "buff_date", "uid", "account", "slots", "account_from"]),
                           (share_image.render, ["captures", "stage", "team", "out", "artifact", "seeds", "ults",
                                                "buff_date", "art", "uid", "account", "slots", "account_from"])):
            params = inspect.signature(fn).parameters
            self.assertEqual(list(params), before + ["history"])
            self.assertIsNone(params["history"].default)


class ShareImageCommandLine(unittest.TestCase):
    """OPT-24: `tools.share_image` starts one run once the stage's line is known, finishes it on every exit, and
    starts none with `--history off`. `render` is faked: it calls the `history` function as units_on_field does
    (with a meta builder); the real `lineup.history_run` writes to a temporary history folder."""

    ARGV = ["caps", "--stage", "7", "--team", "1,2", "--out", "x.png"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hist = Path(self.tmp.name) / "history"
        env = mock.patch.dict(os.environ, {"GAMELAB_HISTORY_DIR": str(self.hist)})
        env.start()
        self.addCleanup(env.stop)

    def _main(self, extra=(), meta=lambda: {"uid": 5}, after=None, before=None, expect=None, argv=None):
        """Run main with a faked render; returns (seen, finish mock, stdout, stderr). `before` raises before the
        history call, `after` after it; `expect` is the exception main must raise."""
        from tools import share_image
        seen = {}

        def render(*a, history=None, **k):
            seen["history"] = history
            if before:
                raise before
            if history is not None:
                seen["log"] = history(meta, {7: 3})
            if after:
                raise after
            return {"units": []}, [(1, 1, 0)], None, [], Path("art"), "none", {}
        out, err = io.StringIO(), io.StringIO()
        orig = history.Run.finish
        with mock.patch.object(share_image, "render", render), \
                mock.patch.object(history.Run, "finish", autospec=True, side_effect=orig) as fin, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if expect:
                with self.assertRaises(expect) as cm:
                    share_image.main(argv or self.ARGV + list(extra))
                seen["exc"] = cm.exception
            else:
                share_image.main(argv or self.ARGV + list(extra))
        return seen, fin, out.getvalue(), err.getvalue()

    def _runs(self):
        import sqlite3
        db = self.hist / "battles.db"
        if not db.exists():
            return []
        with contextlib.closing(sqlite3.connect(db)) as c:
            return c.execute("SELECT tool, argv, stages FROM runs").fetchall()

    def test_default_on_one_run_with_tool_argv_stages_finished_once(self):
        seen, fin, out, _ = self._main()
        self.assertTrue(callable(seen["history"]))
        self.assertIn("run_id", seen["log"])
        fin.assert_called_once()
        runs = self._runs()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0][0], "share_image")
        self.assertEqual(json.loads(runs[0][1]), self.ARGV)
        self.assertEqual(json.loads(runs[0][2]), {"7": 3})

    def _finished_at(self):
        import sqlite3
        with contextlib.closing(sqlite3.connect(self.hist / "battles.db")) as c:
            return [r[0] for r in c.execute("SELECT finished_at FROM runs").fetchall()]

    def test_default_run_is_finished(self):
        self._main()
        self.assertEqual([x is not None for x in self._finished_at()], [True])

    def test_exit_after_start_leaves_finished_at_null(self):
        self._main(after=RuntimeError("host error"), expect=SystemExit)
        self.assertEqual(self._finished_at(), [None])

    def test_key_error_after_start_leaves_finished_at_null(self):
        self._main(after=KeyError("x"), expect=KeyError)
        self.assertEqual(self._finished_at(), [None])

    def test_value_error_before_start_makes_no_run(self):
        self._main(before=ValueError("v"), expect=SystemExit)
        self.assertEqual(self._runs(), [])

    def test_off_gives_render_none_no_run_no_folder(self):
        seen, fin, _, _ = self._main(["--history", "off"])
        self.assertIsNone(seen["history"])
        fin.assert_not_called()
        self.assertFalse(self.hist.exists())

    def test_history_maybe_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            seen, fin, _, _ = self._main(["--history", "maybe"], expect=SystemExit)
        self.assertEqual(seen.get("exc").code, 2)

    def test_meta_builder_failure_is_one_warning_and_no_run(self):
        seen, fin, _, err = self._main(meta=mock.Mock(side_effect=KeyError("uid")))
        self.assertIsNone(seen["log"])
        self.assertEqual(err.count("warning:"), 1)
        fin.assert_not_called()
        self.assertEqual(self._runs(), [])

    def test_start_run_failure_is_one_warning_and_no_run(self):
        with mock.patch.object(lineup.history, "start_run", side_effect=OSError("disk")) as st:
            seen, fin, _, err = self._main()
        st.assert_called_once()
        self.assertIsNone(seen["log"])
        self.assertEqual(err.count("warning:"), 1)
        fin.assert_not_called()

    def test_start_run_not_called_when_the_builder_fails(self):
        with mock.patch.object(lineup.history, "start_run") as st:
            self._main(meta=mock.Mock(side_effect=KeyError("uid")))
        st.assert_not_called()

    def test_value_error_before_history_exits_with_message_and_no_run(self):
        seen, fin, out, _ = self._main(before=ValueError("hero 9 is not in the login's roster"), expect=SystemExit)
        self.assertEqual(seen["exc"].code, "hero 9 is not in the login's roster")
        fin.assert_not_called()
        self.assertEqual(out, "")
        self.assertFalse(self.hist.exists())

    def test_runtime_error_after_start_finishes_once(self):
        seen, fin, _, _ = self._main(after=RuntimeError("host error"), expect=SystemExit)
        self.assertEqual(seen["exc"].code, "host error")
        fin.assert_called_once()

    def test_key_error_after_start_finishes_once_and_propagates(self):
        seen, fin, _, _ = self._main(after=KeyError("x"), expect=KeyError)
        fin.assert_called_once()
        self.assertEqual(len(self._runs()), 1)

    def test_finish_failure_is_a_warning_and_main_returns(self):
        from tools import share_image
        with mock.patch.object(history.Run, "finish", side_effect=OSError("disk")):
            err = io.StringIO()
            with mock.patch.object(share_image, "render", lambda *a, history=None, **k: (
                    history(lambda: {"uid": 5}, {7: 3}),
                    ({"units": []}, [(1, 1, 0)], None, [], Path("art"), "none", {}))[1]), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                self.assertEqual(share_image.main(self.ARGV), 0)
        self.assertEqual(err.getvalue().count("warning:"), 1)

    def test_team_that_is_not_integers_exits_2(self):
        for team in ("a,b", "", "1,,2"):
            with self.subTest(team=team), contextlib.redirect_stderr(io.StringIO()):
                seen, fin, _, _ = self._main(expect=SystemExit,
                                             argv=["caps", "--stage", "7", "--team", team, "--out", "x.png"])
                self.assertEqual(seen["exc"].code, 2)
                self.assertNotIn("history", seen)
                fin.assert_not_called()

    def test_run_log_is_not_callable(self):
        self.assertFalse(callable(history.Run(self.hist, "r").log))


class RealEngine(unittest.TestCase):
    def test_one_battle_three_times_logs_one_hash_and_one_outcome(self):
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
            log = {"dir": str(Path(tmp) / "history"), "run_id": "ab12"}
            init = (str(work_dir()), data.SerializeToString(), team, roster)
            lineup._init(*init, "backstage", log)
            task = (1, data.groupID, data.attrRuleID, heroes, data.seed)
            r = [lineup._play(task), lineup._play(task)]
            lineup._init(*init, "backstage", log)
            r.append(lineup._play(task))
            lineup._close_log()
            rows = []
            for f in sorted((Path(tmp) / "history" / "spool").glob("*.jsonl")):
                rows += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
            b = [x for x in rows if x["k"] == "battle"]
            self.assertEqual(len(b), 3)
            self.assertEqual(len({x["input_hash"] for x in b}), 1)
            self.assertEqual(len({(x["result"], x["damage"], x["battle_secs"]) for x in b}), 1)
            self.assertIsNotNone(b[0]["result"], b[0]["error"])
            self.assertEqual(len({x[3:] for x in r}), 1)


    def test_share_image_plays_the_templates_own_battle_and_logs_a_run(self):
        import sqlite3
        from gamelab.paths import main_checkout, work_dir, WORK_DIR_NAME
        from tools import share_image
        for var in ("GAMELAB_WORK_DIR", history.HISTORY_ENV):
            old = os.environ.get(var)
            self.addCleanup(lambda v=var, o=old: os.environ.pop(v, None) if o is None
                            else os.environ.__setitem__(v, o))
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
        heroes = tuple(u["unitKey"]["player"]["hid"] for u in tpl["slotUnits"] if "player" in u["unitKey"])
        roster = {h.tid for h in acc["user"].heroes}  # the login's roster, as share_image.check_team uses
        if not heroes or not set(heroes) <= roster:
            self.skipTest("template heroes are not in the login's roster")
        saved = dict(lineup._W)
        self.addCleanup(lambda: (lineup._close_log(), lineup._W.clear(), lineup._W.update(saved)))
        with tempfile.TemporaryDirectory() as tmp:
            os.environ[history.HISTORY_ENV] = str(Path(tmp) / "history")
            out = Path(tmp) / "x.png"
            argv = [*map(str, caps), "--stage", "1", "--team", ",".join(map(str, heroes)), "--seeds", "2",
                    "--buff-date", "template", "--out", str(out)]
            if "acct1" in registry.load():
                argv += ["--acct", "acct1"]
            buf = io.StringIO()
            with mock.patch.object(lineup, "stage_rows", return_value={1: (data.groupID, data.attrRuleID, 7, "t")}), \
                    contextlib.redirect_stdout(buf):
                self.assertEqual(share_image.main(argv), 0)
            self.assertIn("history: 2 battles spooled (draw 2)", buf.getvalue())
            self.assertTrue(out.is_file())
            base = Path(tmp) / "history"
            self.assertEqual(list((base / "spool").glob("*.jsonl")), [])
            con = sqlite3.connect(base / "battles.db")
            try:
                runs = con.execute("SELECT * FROM runs").fetchall()
                self.assertEqual(len(runs), 1)
                cols = [c[1] for c in con.execute("PRAGMA table_info(runs)")]
                run = dict(zip(cols, runs[0]))
                self.assertEqual(run["tool"], "share_image")
                self.assertIsNotNone(run["finished_at"])
                null = {c for c in history.RUN_COLS if run[c] is None}
                self.assertLessEqual(null, {"options", "machine"} | ({"login_ms"} if run["login_ms"] is None else set()))
                self.assertIn("options", null)
                sight = con.execute("SELECT site, line FROM sightings").fetchall()
                self.assertEqual(len(sight), 2)
                self.assertTrue(all(site == "draw" and line is not None for site, line in sight))
                res = con.execute("SELECT result FROM battles").fetchall()
                self.assertEqual(len(res), 2)
                self.assertTrue(all(r[0] is not None for r in res))
            finally:
                con.close()


class HistoryMeta(unittest.TestCase):
    def meta(self, args):
        account = {"uid": 1, "state": "s", "login_ms": 2}
        with mock.patch.object(lineup, "pack_hash", return_value="p"), \
                mock.patch("tools.stage_pngs.code_digest", return_value="c"):
            return lineup._history_meta(account, "t", "d", "auto", (98, 16, "template"), args, [1, 2])

    def test_options(self):
        args = argparse.Namespace(**{**{a: i for i, a in enumerate(lineup.RESULT_OPTIONS)}, "search_order": None})
        m = self.meta(args)
        self.assertEqual(m["options"], {a: getattr(args, a) for a in lineup.RESULT_OPTIONS})

    def test_without_args(self):
        args = argparse.Namespace(**dict.fromkeys(lineup.RESULT_OPTIONS))
        m, n = self.meta(args), self.meta(None)
        self.assertNotIn("options", n)
        self.assertEqual({k: v for k, v in m.items() if k != "options"}, n)

    def test_keys_are_run_columns(self):
        self.assertTrue(set(self.meta(None)) <= set(history.RUN_COLS))
        self.assertTrue(set(self.meta(argparse.Namespace(**dict.fromkeys(lineup.RESULT_OPTIONS)))) <= set(history.RUN_COLS))


if __name__ == "__main__":
    unittest.main()
