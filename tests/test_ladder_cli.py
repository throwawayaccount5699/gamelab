"""OPT-66 step 3: `plan`, `run` and `report` of tools.ladder, on fakes (no game data).

The account context, the `records.World`, the process pool and the history run are hand-made (the fakes of
tests/test_ladder_engine.py and tests/test_lineup_history.py); `lineup._play` is the real one on the fake host. Every
id is made up and is 1,000 or more (Stage IDs 71xx and 73xx, heroes 61xx, artifacts 88xx, a nine-digit uid), while
every count and line-relative stage number a test prints is below 1,000: `go` fails a test whose printed output holds
a number of 1,000 or more, so no command prints a uid, a hero id, an artifact id or a Stage ID.
"""
import contextlib
import io
import json
import os
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab import ladder as gl
from gamelab.paths import REPO_ROOT
from tests import test_ladder_engine as tle
from tests import test_lineup_history as tlh
from tools import history, ladder, lineup, played, records, run_cost, stage_pngs

H = (6101, 6102, 6103, 6104, 6105, 6106, 6107)  # the account's heroes; 6106 and 6107 are hired
ART, ART2 = 8830, 8831  # the template's artifact, and another one the account owns
UID = 987654321
FIRST, LAST = 7100, 7199  # line 1, in progress: the position is its stage 5
POS = FIRST + 4
B_FIRST, B_LAST = 7300, 7304  # line 2, not in progress
MULTI = 7109  # a stage of line 1 whose group has two fields
RULE = 2
SQ = tle.TEAM_SQ
SEEN = "ladder of acct1: stages checked with the newest login a run has seen ({}): "
FIRST_LINE, NO_DOCS = SEEN.format("1970-01-01 00:00 UTC"), SEEN.format("-")  # the fake logins are 11 and 12 ms
DATE = r"\(\d{4}-\d\d-\d\d \d\d:\d\d UTC\)"  # the login's date in the report's first line: no id


def group_of(stage):
    return stage + 20000


def make_team():
    units = [{"slotID": s, "unitKey": {"player": {"uid": tlh.UID, "hid": h}}} for s, h in zip(SQ, H)]
    units += [{"slotID": 7, "unitKey": {"campPet": {"tid": 9001}}}]
    return lineup.template_team({"teamID": 1, "slotUnits": units, "fairies": [{"uid": tlh.UID, "fairyID": ART}]}, True)


class World:
    """A `records.World` by hand: every stage of the two lines has its own group."""
    ults = "backstage"

    def __init__(self):
        self.smap = {group_of(s): [(s, RULE, 1, 2 if s == MULTI else 1)] for s in range(FIRST, LAST + 1)}
        self.smap.update({group_of(s): [(s, RULE, 2, 1)] for s in range(B_FIRST, B_LAST + 1)})
        self.roster = {h: tlh.Hero(tid=h, level=3).SerializeToString() for h in H}
        self.owned = {h: 3 for h in H}
        self.meta = {"uid": UID, "account_state": "st", "login_ms": 11, "buff": [97, 3, "template"]}
        self.seeds, self.staged = [7, 8], []
        self.data = tlh.make_data().SerializeToString()

    def stage(self, row, forms):
        self.staged.append(row[0])
        return {"tpl": make_team(), "cells": tle.CELLS13, "free": tle.FREE13,
                "data": self.data, "seeds": list(self.seeds), "meta": lambda: dict(self.meta)}


def make_ctx(cur=POS, point=4, caps=None, phase=None, state="st", login_ms=11):
    user = SimpleNamespace(
        voidRent=SimpleNamespace(heroes=[SimpleNamespace(heroID=H[5], ts=0),  # its 30 days ended
                                         SimpleNamespace(heroID=H[6], ts=90 * tle.DAY)]),
        fairies=[SimpleNamespace(tid=ART, level=4), SimpleNamespace(tid=ART2, level=9)])
    lines = [{"line": 1, "first": FIRST, "last": LAST, "category": 1, "caps": caps or {}, "phases": [],
              "kind": "regular AFK"},
             {"line": 2, "first": B_FIRST, "last": B_LAST, "category": 3, "caps": {}, "phases": [],
              "kind": "regular Phantimal"},
             {"line": 3, "first": None, "last": None, "category": 3, "caps": {}, "phases": [], "kind": "no stages"}]
    return {"today": {"uid": UID, "state": state, "login_ms": login_ms, "pack_hash": "p"}, "uid": UID,
            "progress": {1: {"cur": cur, "point": point}}, "catalog": {"season": 9, "lines": lines}, "phase": phase,
            "acc": {"user": user}, "dirs": [Path("cap-a")], "lua": object(), "now": tle.NOW,
            "buff_for": lambda stage: (97, 3, "template")}


class Loses(tle.Host):
    def run(self, lua, msg, ults=None):
        return dict(super().run(lua, msg, ults), result=0)


class LadderBase(tle.CliBase):
    """`main` on fakes, with a recording history run and the ladder folder in the temporary folder."""

    def setUp(self):
        super().setUp()
        os.environ["GAMELAB_KEEP_AWAKE"] = "0"  # no caffeinate from a test
        self.world, self.ctx = World(), make_ctx()
        self.out_dir = self.root / "ladder"
        self.folder = self.out_dir / "acct1" / "stages"
        self.runs, self.finished = [], []
        for p in (mock.patch.object(lineup, "history_run", self.history_run),
                  mock.patch.object(lineup, "history_finish", self.finished.append)):
            p.start()
            self.addCleanup(p.stop)

    def history_run(self, args, tool, argv, meta, stages):
        if args.history == "off":
            return None
        self.runs.append((tool, list(argv), meta() if callable(meta) else meta, dict(stages)))
        return SimpleNamespace(log={"dir": str(self.root / "history"), "run_id": "ab12", "source": "optimizer"})

    def fill(self, stage, *ids, heroes=H[:5], squares=SQ, art=ART2, teams=1, wins=3, tries=4):
        """Stored list formations of `stage`: `heroes` on `squares`, `wins` of `tries` copies, artifact `art`."""
        with records.open_store(self.root / "history") as st:
            for i in ids:
                st.db.execute("INSERT INTO lineups (bt_id, grp, create_ts, control, win_count, total_count, teams, "
                              "units, artifact_id) VALUES (?,?,?,?,?,?,?,?,?)",
                              (i, group_of(stage), 5, 2, wins, tries, teams,
                               history.canon(tle.hero_units(*heroes, squares=squares)), art))
            st.db.commit()

    def go(self, command, *argv):
        rc, out, err = super().go(command, "--acct", "acct1", "--out-dir", str(self.out_dir), *argv)
        big = [n for n in re.findall(r"\d+", re.sub(DATE, "", out + err)) if int(n) >= 1000]
        self.assertEqual(big, [], "an id was printed")
        return rc, out, err

    def path(self, stage):
        return self.folder / f"{stage}.json"

    def doc(self, stage):
        with open(self.path(stage), encoding="utf-8") as f:
            return gl.check_doc(json.load(f))

    def battles(self):
        return sum(h.calls for h in self.hosts)


class Usage(LadderBase):
    def test_stage_with_another_scope_exits_2(self):
        for command in ("plan", "run"):
            for extra in (("--ahead", "3"), ("--all",), ("--lines", "1")):
                rc, out, err = self.go(command, "--stage", "7104", *extra)
                self.assertEqual((rc, out), (2, ""), extra)
                self.assertIn("--stage names its stages", err)
        self.assertEqual(self.setups, [])  # before the game loads

    def test_ahead_with_all_and_ahead_below_1_exit_2(self):
        for extra, word in ((("--ahead", "3", "--all"), "two scopes"), (("--ahead", "0"), "1 or more"),
                            (("--ahead", "-2"), "1 or more"), (("--ahead", "x"), "invalid int")):
            for command in ("plan", "run"):
                rc, _, err = self.go(command, *extra)
                self.assertEqual(rc, 2, extra)
                self.assertIn(word, err)
        self.assertEqual(self.setups, [])

    def test_lines_with_an_empty_repeated_or_unknown_value_exits_2(self):
        for value, word in (("", "not a stage line number"), ("1,,2", "not a stage line number"),
                            ("1,x", "not a stage line number"), ("1,2,1", "named twice")):
            rc, _, err = self.go("plan", "--lines", value)
            self.assertEqual(rc, 2, value)
            self.assertIn(word, err)
        self.assertFalse(hasattr(self, "loaded"))  # the syntax is refused before the game loads
        self.fill(POS, "a")
        for value in ("8", "1,8", "3"):  # no such line in the season's catalog; line 3 has no stage
            for command in ("plan", "run"):
                rc, out, err = self.go(command, "--lines", value)
                self.assertEqual((rc, out), (2, ""), value)
                self.assertIn(f"--lines: no stage line {value[-1]} with stages in season 9", err)
        self.assertEqual(self.hosts, [])  # known once the game has loaded, before anything plays
        self.assertFalse(self.out_dir.exists())

    def test_a_stage_the_game_files_do_not_hold_exits_2(self):
        self.fill(POS, "a")
        rc, out, err = self.go("run", "--stage", str(POS), "--stage", "5555")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("--stage: value 2 is not a Stage ID of the Stage config", err)  # its place, not the id
        self.world.smap[group_of(7500)] = [(7500, RULE, 77, 1)]  # a stage of a line the season's catalog lacks
        rc, _, err = self.go("plan", "--stage", "7500")
        self.assertEqual(rc, 2)
        self.assertIn("--stage: value 1 is on no stage line of season 9", err)
        self.assertFalse(self.out_dir.exists())
        self.assertEqual(self.hosts, [])

    def test_a_ladder_folder_inside_the_repository_is_refused(self):
        inside = Path(REPO_ROOT) / "tests" / "no-such-ladder-folder"
        for command in ("plan", "run", "report"):
            rc, out, err = tle.CliBase.go(self, command, "--acct", "acct1", "--out-dir", str(inside))
            self.assertEqual((rc, out), (2, ""), command)
            self.assertIn("inside the source tree", err)
        self.assertFalse(inside.exists())
        self.assertFalse(hasattr(self, "loaded"))  # refused before the game loads

    def test_no_record_store_exits_1_with_the_reason(self):
        for command in ("plan", "run"):
            rc, out, err = self.go(command)
            self.assertEqual((rc, out), (1, ""))
            self.assertIn("no record store", err)
        self.assertFalse(self.out_dir.exists())
        self.assertFalse((self.root / "history").exists())  # looking for the store did not create it

    def test_what_the_game_load_lacks_exits_1_and_no_account_exits_2(self):
        def load(args, err):
            err("no request key in the work folder's keys/ (LD-9)")
            return None
        self.load = load
        for command in ("plan", "run"):
            rc, out, err = self.go(command)
            self.assertEqual((rc, out), (1, ""))
            self.assertIn("no request key", err)
        for command in ("plan", "run", "report"):
            self.assertEqual(tle.CliBase.go(self, command)[0], 2)  # no --acct
            self.assertEqual(tle.CliBase.go(self, command, "--acct", "nobody")[0], 2)
        self.assertEqual(self.go("run", "--seeds", "0")[0], 2)
        self.assertEqual(self.go("plan", "--workers", "0")[0], 2)
        self.assertEqual(self.go("report", "--seeds", "2")[0], 2)  # report loads no game: none of its options


class Plan(LadderBase):
    def plan(self, *argv):
        rc, out, err = self.go("plan", "--workers", "2", *argv)
        self.assertEqual(rc, 0, err)
        return out.splitlines()

    def test_the_counts_and_nothing_played_or_written(self):
        self.fill(POS, "a", "b")
        self.fill(POS + 1, "c")
        self.fill(POS + 1, "d", heroes=H[:4] + (H[5],))  # fields the hired hero whose hire ended
        self.fill(POS + 1, "e", teams=2)
        self.fill(POS + 9, "z")  # beyond --ahead 3
        self.assertEqual(self.plan("--ahead", "3"), [
            "regular AFK: at stage 5; stages in scope: 3; with stored formations: 2 of 3",
            "formations: 5 (ok 3; expired_hire 1; multi_team 1)",
            "saved with today's inputs: 0 of 3 (of an earlier login: 0); to play: 2 stages, at most 6 battles (2 workers)"])
        self.assertEqual(self.setups, [self.ctx["dirs"]])
        self.assertEqual((self.hosts, tle.InlinePool.made, self.runs, self.finished), ([], [], [], []))
        self.assertFalse(self.out_dir.exists())
        self.assertEqual(sorted(p.name for p in (self.root / "history").iterdir()), ["battles.db"])
        self.assertEqual(self.plan("--ahead", "3", "--seeds", "5")[-1],  # the fake world gives 2 seeds whatever N
                         "saved with today's inputs: 0 of 3 (of an earlier login: 0); to play: 2 stages, at most 6 battles (2 workers)")

    def test_the_default_scope_is_30_stages_and_all_goes_to_the_end(self):
        self.fill(POS, "a")
        self.assertEqual(self.plan()[0], "regular AFK: at stage 5; stages in scope: 30; with stored formations: 1 of 30")
        self.assertEqual(self.plan("--all")[0],
                         "regular AFK: at stage 5; stages in scope: 96; with stored formations: 1 of 96")

    def test_the_phase_cap_cuts_the_scope(self):
        self.fill(POS, "a")
        self.ctx = make_ctx(caps={4: POS + 6}, phase=4)
        for scope in ((), ("--ahead", "30"), ("--all",)):
            self.assertEqual(self.plan(*scope)[0],
                             "regular AFK: at stage 5; stages in scope: 7; with stored formations: 1 of 7")
        self.assertEqual(self.plan("--ahead", "2")[0],
                         "regular AFK: at stage 5; stages in scope: 2; with stored formations: 1 of 2")
        self.ctx = make_ctx(caps={3: POS + 6}, phase=4)  # the cap of another phase does not cut
        self.assertIn("stages in scope: 30;", self.plan()[0])

    def test_a_line_at_its_end(self):
        self.fill(LAST, "a")
        self.ctx = make_ctx(cur=LAST, point=99)  # the last stage is the next one to play
        self.assertEqual(self.plan()[0],
                         "regular AFK: at stage 100; stages in scope: 1; with stored formations: 1 of 1")
        self.ctx = make_ctx(cur=0, point=100)  # every stage cleared: the position is past the line's last stage
        for command in ("plan", "run"):
            rc, out, err = self.go(command, "--workers", "2")
            self.assertEqual(rc, 0, err)
            self.assertIn("regular AFK: at stage 101; stages in scope: 0; with stored formations: 0 of 0", out)
            self.assertIn("saved with today's inputs: 0 of 0 (of an earlier login: 0); to play: 0 stages, at most 0 battles (2 workers)", out)
        self.assertIn("nothing to play", out)
        self.assertEqual((self.hosts, tle.InlinePool.made, self.runs), ([], [], []))
        self.assertFalse(self.out_dir.exists())

    def test_a_line_that_is_not_in_progress_starts_at_its_first_stage(self):
        self.fill(B_FIRST, "a")
        self.fill(B_FIRST + 4, "b")
        self.fill(POS, "c")
        self.assertEqual(self.plan("--lines", "2", "--ahead", "3")[:1], [
            "regular Phantimal: at stage 1 (the line is not in progress: its first stage); stages in scope: 3; "
            "with stored formations: 1 of 3"])
        got = self.plan("--lines", "2,1")  # the catalog's order; line 2 ends after 5 stages
        self.assertEqual(got[:2], [
            "regular AFK: at stage 5; stages in scope: 30; with stored formations: 1 of 30",
            "regular Phantimal: at stage 1 (the line is not in progress: its first stage); stages in scope: 5; "
            "with stored formations: 2 of 5"])
        self.assertEqual(got[2], "formations: 3 (ok 3)")
        self.assertEqual(self.plan()[1], "formations: 1 (ok 1)")  # the default: the lines in progress only

    def test_named_stages_whatever_the_position(self):
        self.fill(FIRST + 1, "a")
        self.fill(B_FIRST + 2, "b")
        got = self.plan("--stage", str(B_FIRST + 2), "--stage", str(FIRST + 1), "--stage", str(FIRST + 1),
                        "--stage", str(POS + 50))
        self.assertEqual(got, [
            "regular AFK: at stage 5; stages in scope: 2; with stored formations: 1 of 2",
            "regular Phantimal: at stage 1 (the line is not in progress: its first stage); stages in scope: 1; "
            "with stored formations: 1 of 1",
            "formations: 2 (ok 2)",
            "saved with today's inputs: 0 of 3 (of an earlier login: 0); to play: 2 stages, at most 4 battles (2 workers)"])
        self.assertEqual(self.world.staged[0], FIRST + 1)  # the account check reads the lowest stage named


class Run(LadderBase):
    def run_(self, *argv, rc=0):
        got, out, err = self.go("run", "--workers", "2", *argv)
        self.assertEqual(got, rc, err)
        return out.splitlines(), err

    def two_stages(self):
        self.fill(POS, "a")  # 3 of 4 copies won; its own artifact
        self.fill(POS, "b", art=ART, wins=1, tries=9)  # the template's artifact: no swap
        self.fill(POS + 1, "c")

    def test_one_file_a_stage_and_the_report_at_the_end(self):
        self.two_stages()
        out, err = self.run_("--ahead", "3")
        self.assertEqual(out[:4], [
            "regular AFK: at stage 5; stages in scope: 3; with stored formations: 2 of 3",
            "formations: 3 (ok 3)",
            "saved with today's inputs: 0 of 3 (of an earlier login: 0); to play: 2 stages, at most 6 battles (2 workers)",
            "sleep: idle sleep is not held off (GAMELAB_KEEP_AWAKE=0); the Mac may sleep and pause the run"])
        self.assertEqual(out[4:], gl.report_lines([self.doc(POS), self.doc(POS + 1)], now=tle.NOW, acct="acct1")
                         + ["played: 2 stages, 6 battles in 0:00"])
        self.assertEqual(out[4], FIRST_LINE + "2 of 2 (older files left out: 0)")
        self.assertIn("  regular AFK: from stage 5, reach 2 stages winning every test battle", out[6])
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [f"{POS}.json", f"{POS + 1}.json"])
        self.assertEqual(self.battles(), 6)
        self.assertEqual(tle.InlinePool.made[0][0], 2)
        # the account check, then one `World.stage` for each stage with stored formations (none for the third)
        self.assertEqual(self.world.staged, [POS, POS, POS + 1])
        doc = self.doc(POS)
        self.assertEqual({k: doc[k] for k in ("version", "stage", "line", "kind", "number", "position", "group",
                                               "rule", "status", "saved")},
                         {"version": 1, "stage": POS, "line": 1, "kind": "regular AFK", "number": 5, "position": 5,
                          "group": group_of(POS), "rule": RULE, "status": "every",
                          "saved": {"verdict": "none", "fresh": False}})
        self.assertEqual(self.doc(POS + 1)["number"], 6)
        played_at = doc["inputs"].pop("played_at")
        self.assertIsInstance(played_at, int)
        self.assertRegex(doc["inputs"].pop("played"), r"^[0-9a-f]{16}$")
        forms = doc["inputs"].pop("forms")
        self.assertRegex(forms, r"^[0-9a-f]{16}$")
        self.assertNotEqual(forms, self.doc(POS + 1)["inputs"]["forms"])
        self.assertEqual(doc["inputs"], {
            "acct": "acct1", "uid": UID, "state": "st", "login_ms": 11, "pack_hash": "p",
            "engine_digest": history.engine_digest(), "code_digest": stage_pngs.code_digest(), "ults": "backstage",
            "buff": [97, 3, "template"], "seeds": [7, 8], "expired": []})
        a, b = doc["formations"]  # equal wins, time and damage: the higher copy rate first
        self.assertEqual([(r["id"], r["case"], r["wins"], r["seeds"], r["ms"], r["damage"], r["errors"])
                          for r in (a, b)], [("a", "ok", 2, 2, 66500, 215, 0), ("b", "ok", 2, 2, 66500, 215, 0)])
        self.assertEqual((a["artifact"], a["artifact_level"], a["artifact_from"], a["exact"]), (ART2, 9, "record", True))
        self.assertEqual((b["artifact"], b["artifact_level"], b["artifact_from"]), (ART, 4, "record"))
        self.assertEqual(a["battles"], [{"seed": 7, "result": 1, "damage": 107, "ms": 33250, "secs": 33},
                                        {"seed": 8, "result": 1, "damage": 108, "ms": 33250, "secs": 33}])
        self.assertEqual(doc["teams"], [{"heroes": list(H[:5]), "squares": list(SQ), "artifact": ART2}])
        self.assertEqual(err.splitlines(), ["ladder: 1 of 2 stages played", "ladder: 2 of 2 stages played"])

    def test_the_battles_are_one_history_run_of_the_tool_ladder(self):
        self.two_stages()
        self.run_("--ahead", "3")
        (tool, argv, meta, stages), = self.runs
        self.assertEqual((tool, stages), ("ladder", {POS: 1, POS + 1: 1}))
        self.assertEqual(argv[:3], ["run", "--acct", "acct1"])
        self.assertEqual(meta["login_ms"], 11)  # the metadata of the first stage to play
        log = {"dir": str(self.root / "history"), "run_id": "ab12", "source": "transfer"}
        self.assertEqual(self.inits, [(str(self.root / "work"), "backstage", log)] * 2)
        self.assertEqual(len(self.finished), 1)
        self.assertIsNotNone(self.finished[0])
        lines = [json.loads(x) for f in sorted((self.root / "history" / "spool").glob("*.jsonl"))
                 for x in f.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sorted((x["source"], x["site"], x["record_id"]) for x in lines if x["k"] == "battle"),
                         [("transfer", "transfer", i) for i in "aabbcc"])

    def test_history_off_opens_no_run(self):
        self.two_stages()
        self.run_("--ahead", "3", "--history", "off")
        self.assertEqual(self.runs, [])
        self.assertEqual(self.inits, [(str(self.root / "work"), "backstage", None)] * 2)
        self.assertEqual(self.finished, [None])
        self.assertFalse((self.root / "history" / "spool").exists())
        self.assertEqual(self.doc(POS)["status"], "every")

    def test_idle_sleep_is_held_only_while_battles_play(self):
        held = []

        @contextlib.contextmanager
        def keep_awake():
            held.append("on")
            yield "sleep: held"
            held.append("off")
        self.two_stages()
        with mock.patch.object(run_cost, "keep_awake", keep_awake):
            out, _ = self.run_("--ahead", "3")
            self.assertEqual((held, out[3]), (["on", "off"], "sleep: held"))
            out, _ = self.run_("--ahead", "3")  # nothing to play
        self.assertEqual(held, ["on", "off"])

    def test_a_second_run_plays_nothing_and_rerun_plays_all(self):
        self.two_stages()
        self.run_("--ahead", "3")
        before = self.path(POS).read_bytes()
        out, err = self.run_("--ahead", "3")
        self.assertEqual(out[2:4], ["saved with today's inputs: 2 of 3 (of an earlier login: 0); to play: 0 stages, at most 0 battles (2 workers)",
                                    "nothing to play"])
        self.assertEqual(out[4], FIRST_LINE + "2 of 2 (older files left out: 0)")
        self.assertFalse(any(x.startswith("played:") for x in out))
        self.assertEqual((self.battles(), len(tle.InlinePool.made), len(self.runs), err), (6, 1, 1, ""))  # no pool, no run
        self.assertEqual(self.path(POS).read_bytes(), before)
        self.assertEqual(self.go("plan", "--ahead", "3", "--workers", "2")[1].splitlines()[2], out[2])
        out, _ = self.run_("--ahead", "3", "--rerun")
        self.assertEqual(out[2], "saved with today's inputs: 2 of 3 (of an earlier login: 0); to play: 2 stages, at most 6 battles (2 workers)")
        self.assertEqual(out[-1], "played: 2 stages, 6 battles in 0:00")
        self.assertEqual((self.battles(), len(self.runs)), (12, 2))

    def test_a_file_of_another_login_state_is_replayed_and_overwritten(self):
        self.two_stages()
        self.run_("--ahead", "3")
        self.ctx = make_ctx(login_ms=12)  # a later login that changed nothing played: updated without play
        self.world.meta["login_ms"] = 12
        out, _ = self.run_("--ahead", "3")
        self.assertIn("nothing to play", out)
        self.assertEqual((self.doc(POS)["inputs"]["login_ms"], self.battles()), (12, 6))
        self.ctx = make_ctx(login_ms=12, state="st2")
        self.world.meta["account_state"] = "st2"
        out, _ = self.run_("--ahead", "3")
        self.assertEqual(out[2], "saved with today's inputs: 0 of 3 (of an earlier login: 0); to play: 2 stages, at most 6 battles (2 workers)")
        self.assertEqual(self.battles(), 12)
        self.assertEqual([(self.doc(s)["inputs"]["state"], self.doc(s)["inputs"]["login_ms"]) for s in (POS, POS + 1)],
                         [("st2", 12)] * 2)
        self.assertEqual(out[4], FIRST_LINE + "2 of 2 (older files left out: 0)")

    def test_other_inputs_make_a_file_stale(self):
        self.two_stages()
        self.run_("--ahead", "3")
        self.world.meta["buff"] = [98, 1, "computed"]  # another buff plays
        self.assertIn("to play: 2 stages", self.run_("--ahead", "3")[0][2])
        self.world.seeds = [7, 8, 9]  # another seed list
        self.assertIn("to play: 2 stages, at most 9 battles", self.run_("--ahead", "3")[0][2])
        self.fill(POS, "n", wins=0, tries=0)  # a formation was stored for one stage
        self.assertIn("saved with today's inputs: 1 of 3 (of an earlier login: 0); to play: 1 stages, at most 9 battles",
                      self.run_("--ahead", "3")[0][2])
        self.assertIn("to play: 2 stages", self.run_("--ahead", "3", "--ults", "auto")[0][2])
        with mock.patch.object(stage_pngs, "code_digest", lambda: "0" * 16):  # the code that decides results changed
            self.assertIn("to play: 2 stages", self.run_("--ahead", "3", "--ults", "auto")[0][2])

    def test_an_unreadable_or_wrong_version_file_is_not_fresh(self):
        self.two_stages()
        self.run_("--ahead", "3")
        self.path(POS).write_text("{", encoding="utf-8", newline="\n")
        other = dict(self.doc(POS + 1), version=2)
        self.path(POS + 1).write_text(json.dumps(other), encoding="utf-8", newline="\n")
        rc, out, _ = self.go("plan", "--ahead", "3", "--workers", "2")
        self.assertEqual(out.splitlines()[2],
                         "saved with today's inputs: 0 of 3 (of an earlier login: 0); to play: 2 stages, at most 6 battles (2 workers)")
        self.assertEqual(self.go("report")[1].splitlines(), [NO_DOCS + "0 of 0 (older files left out: 0)",
                                                             "unreadable files: 2"])
        self.run_("--ahead", "3")
        self.assertEqual((self.battles(), self.doc(POS)["status"], self.doc(POS + 1)["version"]), (12, "every", 1))
        # a whole file of another stage under this stage's name is not this stage's result
        self.path(POS).write_text(self.path(POS + 1).read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        self.assertIn("saved with today's inputs: 1 of 3 (of an earlier login: 0); to play: 1 stages", self.run_("--ahead", "3")[0][2])
        self.assertEqual(self.doc(POS)["stage"], POS)

    def test_two_formations_with_equal_units_both_play(self):
        self.fill(POS, "a", wins=1, tries=9)
        self.fill(POS, "b", art=ART)  # the same heroes on the same squares; other copy counts and artifact
        order = []
        real = lineup._play

        def play(task):
            order.append(task[5])
            return real(task)
        with mock.patch.object(lineup, "_play", play):
            self.run_("--ahead", "1")
        self.assertEqual(order, [None, None, (ART2, 9), (ART2, 9)])  # the higher copy rate plays first: `b`
        doc = self.doc(POS)
        self.assertEqual([(r["id"], len(r["battles"])) for r in doc["formations"]], [("b", 2), ("a", 2)])

    def test_no_formation_that_fits_gives_an_unplayed_file(self):
        self.fill(POS, "d", heroes=H[:4] + (H[5],))  # the hire ended
        self.fill(POS, "e", teams=2)
        self.fill(POS, "f", heroes=H[:4] + (6999,))  # a hero the account lacks
        out, err = self.run_("--ahead", "2")
        self.assertEqual(out[:4], ["regular AFK: at stage 5; stages in scope: 2; with stored formations: 1 of 2",
                                   "formations: 3 (ok 0; expired_hire 1; multi_team 1; unowned 1)",
                                   "saved with today's inputs: 0 of 2 (of an earlier login: 0); to play: 0 stages, at most 0 battles (2 workers)",
                                   "nothing to play"])
        self.assertEqual((self.hosts, tle.InlinePool.made, self.runs, self.finished, err), ([], [], [], [], ""))
        doc = self.doc(POS)
        self.assertEqual((doc["status"], doc["teams"]), ("unplayed", []))
        self.assertEqual([(r["id"], r["case"]) for r in doc["formations"]],
                         [("d", "expired_hire"), ("e", "multi_team"), ("f", "unowned")])
        self.assertNotIn("wins", doc["formations"][0])
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [f"{POS}.json"])  # none stored: no file
        self.assertIn("no formation fits: 1)", out[5])
        before = self.path(POS).read_bytes()
        out, _ = self.run_("--ahead", "2")
        self.assertIn("saved with today's inputs: 1 of 2 (of an earlier login: 0)", out[2])
        self.assertEqual(self.path(POS).read_bytes(), before)

    def test_a_stage_whose_group_is_not_single_field(self):
        self.fill(MULTI, "a", "b")
        out, _ = self.run_("--stage", str(MULTI))
        self.assertEqual(out[1:4], ["formations: 2 (ok 0; multi_field 2)",
                                    "saved with today's inputs: 0 of 1 (of an earlier login: 0); to play: 0 stages, at most 0 battles (2 workers)",
                                    "nothing to play"])
        doc = self.doc(MULTI)
        self.assertEqual((doc["status"], doc["teams"], doc["number"]), ("unplayed", [], 10))
        self.assertEqual([r["case"] for r in doc["formations"]], ["multi_field"] * 2)
        self.assertEqual((doc["inputs"]["seeds"], doc["inputs"]["buff"]), ([], None))
        self.assertEqual((self.hosts, tle.InlinePool.made, self.runs), ([], [], []))
        self.assertEqual(self.world.staged, [MULTI])  # the account check only: nothing is built for the stage

    def test_a_worker_that_raises_fails_that_stage_only(self):
        self.two_stages()
        real = ladder._play_stage

        def play_stage(task):
            if task["stage"] == POS:
                raise ValueError("hero 6101 stands on a square twice")
            return real(task)
        with mock.patch.object(ladder, "_play_stage", play_stage):
            out, err = self.run_("--ahead", "3", rc=3)
        self.assertEqual(out[-1], "played: 1 stages, 2 battles in 0:00; battles with a host error: 0; "
                                  "stages that failed: 1")
        self.assertIn("ladder: stage 5 of the line regular AFK failed: ValueError\n", err)  # the type, not the text
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [f"{POS + 1}.json"])  # no file of the failed one
        self.assertEqual(len(self.finished), 1)
        self.run_("--ahead", "3")  # the failed stage is not saved: the next run plays it
        old = self.path(POS).read_bytes()
        with mock.patch.object(ladder, "_play_stage", play_stage):
            out, _ = self.run_("--ahead", "3", "--rerun", rc=3)
        self.assertEqual(self.path(POS).read_bytes(), old)  # the old file stays
        self.assertEqual(out[4], FIRST_LINE + "2 of 2 (older files left out: 0)")

    def test_a_host_error_exits_3_and_the_files_are_written(self):
        class Breaks(tle.Host):
            def run(self, lua, msg, ults=None):
                self.fail = self.calls == 1  # the second battle of each stage
                return super().run(lua, msg, ults)
        self.host_class = Breaks
        self.two_stages()
        out, _ = self.run_("--ahead", "3", rc=3)
        self.assertEqual(out[-1], "played: 2 stages, 6 battles in 0:00; battles with a host error: 2; "
                                  "stages that failed: 0")
        doc = self.doc(POS)
        self.assertEqual([(r["wins"], r["errors"]) for r in doc["formations"]], [(2, 0), (1, 1)])
        self.assertEqual((doc["status"], self.doc(POS + 1)["status"]), ("every", "some"))
        self.assertIn("(every test battle: 1; some: 1; none: 0; host errors: 2 (stages with one in any battle; "
                      "in every battle: 0); no formation fits: 0)", out[5])
        self.host_class = tle.Host
        out, _ = self.run_("--ahead", "3")  # written, and played again: a file with a host error is not fresh
        self.assertEqual(out[-1], "played: 2 stages, 6 battles in 0:00")
        self.assertIn("nothing to play", self.run_("--ahead", "3")[0])

    def test_a_file_that_fails_its_check_is_not_written(self):
        self.two_stages()
        real = gl.check_doc
        with mock.patch.object(gl, "check_doc",
                               lambda doc: (_ for _ in ()).throw(ValueError("formation 1: no `wins`"))
                               if doc.get("stage") == POS else real(doc)):
            out, err = self.run_("--ahead", "3", rc=3)
        self.assertIn("ladder: stage 5 of the line regular AFK: no file written: formation 1: no `wins`\n", err)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [f"{POS + 1}.json"])
        self.assertIn("stages that failed: 1", out[-1])

    def test_ctrl_c_leaves_whole_files_only(self):
        self.two_stages()
        events = []

        def play_stages(tasks, workers, init):
            ladder._worker_init(*init)
            try:
                stage, battles = ladder._play_stage(tasks[0])
                yield stage, battles, None
                raise KeyboardInterrupt
            finally:
                events.append("pool closed")
        with mock.patch.object(ladder, "play_stages", play_stages), \
                mock.patch.object(lineup, "history_finish", events.append):
            out, err = self.run_("--ahead", "3", rc=130)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [f"{POS}.json"])  # no partial file beside it
        self.assertEqual(self.doc(POS)["status"], "every")
        self.assertEqual(events[0], "pool closed")  # the workers' spools close before the run is merged
        self.assertEqual(len(events), 2)
        self.assertIsNotNone(events[1])
        self.assertEqual(out[4], FIRST_LINE + "1 of 1 (older files left out: 0)")
        self.assertEqual(out[-1], "played: 1 stages, 4 battles in 0:00")
        self.assertIn("ladder: interrupted", err)
        out, _ = self.run_("--ahead", "3")  # the next run goes on from there
        self.assertEqual(out[2], "saved with today's inputs: 1 of 3 (of an earlier login: 0); to play: 1 stages, at most 2 battles (2 workers)")

    def test_an_interrupted_write_leaves_the_old_file_and_no_temporary_one(self):
        self.two_stages()
        self.run_("--ahead", "3")
        old = self.path(POS).read_bytes()
        doc = dict(self.doc(POS), saved={"verdict": "won", "fresh": True})
        with mock.patch.object(ladder.os, "replace", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            ladder.write_doc(self.path(POS), doc)
        self.assertEqual(self.path(POS).read_bytes(), old)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), [f"{POS}.json", f"{POS + 1}.json"])
        with self.assertRaises(ValueError):  # a document that fails the check writes nothing
            ladder.write_doc(self.path(POS + 2), dict(doc, status="won"))
        self.assertFalse(self.path(POS + 2).exists())
        ladder.write_doc(self.path(POS), doc)
        self.assertEqual(self.doc(POS)["saved"], {"verdict": "won", "fresh": True})
        self.assertTrue(self.path(POS).read_bytes().endswith(b"\n"))
        self.assertNotIn(b"\r", self.path(POS).read_bytes())

    def test_the_saved_search_verdict_of_each_stage(self):
        self.two_stages()
        self.fill(POS + 2, "x")
        folder = self.root / "work" / "lineup"
        folder.mkdir()
        row = {"team": list(H[:5]), "seeds": 3, "damage": 1}
        stale = {"inputs": {"account": {"uid": UID, "state": "old", "login_ms": 3}, "pack_hash": "p"},
                 "stages": {str(POS): {"ranking": [dict(row, wins=0)]}}}
        fresh = {"inputs": {"account": {"uid": UID, "state": "st", "login_ms": 11}, "pack_hash": "p",
                            "buff": {"id": 97, "level": 3, "mode": "template"}},
                 "stages": {str(POS + 1): {"ranking": [dict(row, wins=2)]}}}
        other = {"inputs": {"account": {"uid": UID + 1}}, "stages": {str(POS + 2): {"ranking": [dict(row, wins=3)]}}}
        for name, doc in (("a.json", stale), ("b.json", fresh), ("c.json", other)):
            (folder / name).write_text(json.dumps(doc), encoding="utf-8", newline="\n")
        out, _ = self.run_("--ahead", "3")
        self.assertEqual([self.doc(s)["saved"] for s in (POS, POS + 1, POS + 2)],
                         [{"verdict": "no winner", "fresh": False}, {"verdict": "won", "fresh": True},
                          {"verdict": "none", "fresh": False}])  # another account's result is not this one's
        self.assertIn('saved "no winner" verdicts that a record formation beats: 1 of 1; saved winners where no '
                      'record formation wins: 0 of 1', out[-4])

    def test_the_file_is_what_tools_played_compares_with(self):
        self.fill(POS, "a")
        self.run_("--ahead", "1")
        want = played.want_teams(self.path(POS))
        self.assertEqual(want, [(H[:5], SQ, ART2)])
        recorded = (list(H[:5]), dict(zip(H[:5], SQ)), {}, [None, None], ART2)  # a `tools.modes.recorded_team` tuple
        self.assertEqual(played.compare([recorded], want), [[]])
        moved = (list(H[:5]), dict(zip(H[:5], SQ[::-1])), {}, [None, None], ART)
        self.assertEqual(played.compare([moved], want), [[played.HERO_SQ, played.ARTIFACT]])

    def test_a_stage_with_no_pick_has_no_teams(self):
        self.host_class = Loses
        self.fill(POS, "a")
        out, _ = self.run_("--ahead", "1")
        doc = self.doc(POS)
        self.assertEqual((doc["status"], doc["teams"], doc["formations"][0]["wins"]), ("none", [], 0))
        self.assertEqual(played.want_teams(self.path(POS)), [])
        recorded = (list(H[:5]), dict(zip(H[:5], SQ)), {}, [None, None], ART2)
        self.assertEqual(played.compare([recorded], []), [[played.NO_TEAM]])  # a route cannot play a pick that is not there
        self.assertIn("stages with a winning record formation: 0 of 1", out[5])
        self.assertEqual(out[-1], "played: 1 stages, 2 battles in 0:00")  # a lost battle is no host error: exit 0

    def test_an_active_hired_hero_plays_and_is_counted(self):
        self.fill(POS, "a", heroes=H[:4] + (H[6],))
        out, _ = self.run_("--ahead", "1")
        self.assertEqual(self.doc(POS)["formations"][0]["hired"], [H[6]])
        self.assertIn("picks with a hired hero: 1 of 1 (hire ended since the run: 0)", out[-3])


class Hires(LadderBase):
    """Hires: the expired hires a stage's formations field are a freshness input, a
    played row holds the end of its hires, and the copy counts are no freshness input. Of the fake account's hired
    heroes, `LENT`'s hire ends at `END` (active at the fake clock, `tle.NOW`) and `GONE`'s has ended."""
    GONE, LENT = H[5], H[6]
    END = 120 * tle.DAY
    SAVED = "saved with today's inputs: {} of {} (of an earlier login: 0); to play: {} stages, at most {} battles (2 workers)"

    def run_(self, *argv, rc=0):
        got, out, err = self.go("run", "--workers", "2", *argv)
        self.assertEqual(got, rc, err)
        return out.splitlines()

    def plan(self, *argv):
        return self.go("plan", "--workers", "2", *argv)[1].splitlines()

    def cases(self, stage):
        return [(r["id"], r["case"]) for r in self.doc(stage)["formations"]]

    def renew(self, hero):
        """The hero is hired again: one more record, the last of that hero, with an active hire. A new command reads
        the account again (`records._setup` lists a hired hero whatever its hire), so the fake world is a new one."""
        self.ctx["acc"]["user"].voidRent.heroes.append(SimpleNamespace(heroID=hero, ts=95 * tle.DAY))
        self.world = World()

    def store(self, sql, *values):
        with records.open_store(self.root / "history") as st:
            st.db.execute(sql, values)
            st.db.commit()

    def three_stages(self):
        self.fill(POS, "a", heroes=H[:4] + (self.LENT,))  # fields the hero whose hire is active
        self.fill(POS, "b")
        self.fill(POS + 1, "c")  # fields no hired hero
        self.fill(POS + 2, "d", heroes=H[:4] + (self.GONE,))  # fields the hero whose hire has ended
        self.fill(POS + 2, "e")

    def test_the_expired_heroes_a_stage_fields_are_in_its_inputs(self):
        self.three_stages()
        self.run_("--ahead", "3")
        self.assertEqual([self.doc(s)["inputs"]["expired"] for s in (POS, POS + 1, POS + 2)], [[], [], [self.GONE]])
        self.assertEqual(self.cases(POS + 2), [("e", "ok"), ("d", "expired_hire")])
        # the same expired set, and no fielded hero's status changed: every stage is saved
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(3, 3, 0, 0))
        self.assertIn("nothing to play", self.run_("--ahead", "3"))

    def test_hire_ends_of_a_played_row(self):
        self.three_stages()
        self.run_("--ahead", "3")
        rows = {r["id"]: r for s in (POS, POS + 1, POS + 2) for r in self.doc(s)["formations"]}
        self.assertEqual((rows["a"]["hired"], rows["a"]["hire_ends"]), ([self.LENT], self.END))
        self.assertEqual([(rows[i]["hired"], rows[i]["hire_ends"]) for i in "bce"], [([], None)] * 3)
        self.assertNotIn("hire_ends", rows["d"])  # not played

    def test_a_hire_that_runs_out_with_no_new_login_makes_that_stage_stale_and_no_other(self):
        self.three_stages()
        self.run_("--ahead", "3")
        before = {s: self.path(s).read_bytes() for s in (POS + 1, POS + 2)}
        self.ctx["now"] = self.END  # exactly at its end the hire has not ended (the client's test is strict)
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(3, 3, 0, 0))
        self.ctx["now"] = self.END + 1  # the same login, a later clock: the hire has run out
        self.assertEqual(self.plan("--ahead", "3")[1], "formations: 5 (ok 3; expired_hire 2)")
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(2, 3, 1, 2))
        out = self.run_("--ahead", "3")
        self.assertEqual(out[-1], "played: 1 stages, 2 battles in 0:00")
        self.assertEqual(self.cases(POS), [("b", "ok"), ("a", "expired_hire")])  # it can no longer be fielded
        self.assertEqual(self.doc(POS)["inputs"]["expired"], [self.LENT])
        self.assertEqual(self.doc(POS)["inputs"]["login_ms"], 11)
        self.assertEqual({s: self.path(s).read_bytes() for s in before}, before)  # the others were not replayed
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(3, 3, 0, 0))

    def test_a_renewed_hire_makes_a_stage_with_an_expired_hire_row_stale(self):
        self.three_stages()
        self.run_("--ahead", "3")
        self.assertEqual(self.cases(POS + 2), [("e", "ok"), ("d", "expired_hire")])
        before = {s: self.path(s).read_bytes() for s in (POS, POS + 1)}
        self.renew(self.GONE)  # its last record decides, and that hire is active
        self.assertEqual(self.plan("--ahead", "3")[1:], ["formations: 5 (ok 5)", self.SAVED.format(2, 3, 1, 4)])
        self.run_("--ahead", "3")
        doc = self.doc(POS + 2)
        self.assertEqual(sorted(self.cases(POS + 2)), [("d", "ok"), ("e", "ok")])
        self.assertEqual(doc["inputs"]["expired"], [])
        d = next(r for r in doc["formations"] if r["id"] == "d")
        self.assertEqual((d["hired"], d["hire_ends"]), ([self.GONE], 125 * tle.DAY))
        self.assertEqual({s: self.path(s).read_bytes() for s in before}, before)

    def test_an_expired_hero_no_formation_of_the_stage_fields_changes_nothing(self):
        self.fill(POS, "b")
        self.fill(POS + 1, "c")
        self.run_("--ahead", "2")
        before = {s: self.path(s).read_bytes() for s in (POS, POS + 1)}
        self.ctx["now"] = self.END + 1  # `LENT` expires; no stored formation of these stages fields it
        self.assertEqual(self.plan("--ahead", "2")[2], self.SAVED.format(2, 2, 0, 0))
        self.renew(self.GONE)
        self.assertEqual(self.plan("--ahead", "2")[2], self.SAVED.format(2, 2, 0, 0))
        self.assertIn("nothing to play", self.run_("--ahead", "2"))
        self.assertEqual({s: self.path(s).read_bytes() for s in before}, before)

    def test_the_heroes_of_a_multi_team_formation_count_for_expired(self):
        self.fill(POS, "m", heroes=H[:4] + (self.GONE,), teams=2)  # never played: more than one team
        self.fill(POS, "b")
        self.fill(MULTI, "n", heroes=H[:4] + (self.GONE,))  # a stage that is not single-field
        self.run_("--stage", str(POS), "--stage", str(MULTI))
        self.assertEqual(self.cases(POS), [("b", "ok"), ("m", "multi_team")])
        self.assertEqual((self.doc(POS)["inputs"]["expired"], self.doc(MULTI)["inputs"]["expired"]),
                         ([self.GONE], [self.GONE]))
        self.assertEqual(self.plan("--stage", str(POS), "--stage", str(MULTI))[-1], self.SAVED.format(2, 2, 0, 0))
        self.renew(self.GONE)
        self.assertEqual(self.plan("--stage", str(POS), "--stage", str(MULTI))[-1], self.SAVED.format(0, 2, 1, 2))

    def test_an_unknown_hire_length_expires_every_hired_hero_so_no_played_row_has_hired(self):
        self.three_stages()
        with mock.patch.object(tle.accounts, "hire_days", lambda lua: None):
            out = self.run_("--ahead", "3")
        self.assertEqual(out[1], "formations: 5 (ok 3; expired_hire 2)")
        self.assertEqual(self.cases(POS), [("b", "ok"), ("a", "expired_hire")])
        played = [r for s in (POS, POS + 1, POS + 2) for r in self.doc(s)["formations"] if r["case"] == "ok"]
        self.assertEqual([(r["hired"], r["hire_ends"]) for r in played], [([], None)] * 3)
        self.assertEqual([self.doc(s)["inputs"]["expired"] for s in (POS, POS + 1, POS + 2)],
                         [[self.LENT], [], [self.GONE]])
        self.assertIn("picks with a hired hero: 0 of 3 (hire ended since the run: 0)", out[-3])
        # once the length is known again the active hire counts: that stage is stale, the others are not
        self.world = World()  # a new command reads the account again
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(2, 3, 1, 4))

    def first_run_file(self, stage):
        """Rewrite a stage's file as the first run wrote it: no `expired` in the inputs, no `hire_ends` in a row."""
        doc = self.doc(stage)
        del doc["inputs"]["expired"]
        for r in doc["formations"]:
            r.pop("hire_ends", None)
        self.path(stage).write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")

    def test_a_file_of_the_first_run_is_replayed_and_counted_as_unreadable(self):
        self.three_stages()
        self.run_("--ahead", "3")
        self.first_run_file(POS)
        self.first_run_file(POS + 1)
        self.assertIsNone(ladder.read_doc(self.path(POS)))
        rc, out, _ = self.go("report")
        self.assertEqual((rc, out.splitlines()[0], out.splitlines()[-1]),
                         (0, FIRST_LINE + "1 of 1 (older files left out: 0)", "unreadable files: 2"))
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(1, 3, 2, 6))
        played = self.battles()
        out = self.run_("--ahead", "3")
        self.assertEqual(out[-1], "played: 2 stages, 6 battles in 0:00")
        self.assertEqual(self.battles(), played + 6)
        self.assertEqual(out[4], FIRST_LINE + "3 of 3 (older files left out: 0)")
        self.assertNotIn("unreadable files", "\n".join(out))
        self.assertEqual(self.doc(POS)["formations"][0]["hire_ends"], self.END)  # the new shape

    def test_other_copy_counts_or_control_leave_a_file_fresh_and_show_the_counts_of_the_play(self):
        self.three_stages()
        self.run_("--ahead", "3")
        forms = self.doc(POS)["inputs"]["forms"]
        before = self.path(POS).read_bytes()
        self.store("UPDATE lineups SET win_count=win_count+50, total_count=total_count+70, control=9")  # a later fetch
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(3, 3, 0, 0))
        self.assertIn("nothing to play", self.run_("--ahead", "3"))
        self.assertEqual(self.path(POS).read_bytes(), before)
        self.assertEqual({(r["copy_wins"], r["copy_tries"], r["control"]) for r in self.doc(POS)["formations"]},
                         {(3, 4, 2)})  # the file keeps the counts it was played with
        self.store("UPDATE lineups SET artifact_id=? WHERE bt_id='a'", ART)  # another artifact: other battles
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(2, 3, 1, 4))
        out = self.run_("--ahead", "3")
        self.assertNotEqual(self.doc(POS)["inputs"]["forms"], forms)
        self.assertIn((53, 74, 9), {(r["copy_wins"], r["copy_tries"], r["control"])
                                    for r in self.doc(POS)["formations"]})  # a replay shows the counts of its read
        self.fill(POS + 1, "n")  # a new id
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(2, 3, 1, 4))
        self.store("UPDATE lineups SET units=? WHERE bt_id='e'",
                   history.canon(tle.hero_units(*H[:5], squares=SQ[::-1])))  # other units
        self.assertEqual(self.plan("--ahead", "3")[2], self.SAVED.format(1, 3, 2, 6))
        self.assertEqual(out[-1], "played: 1 stages, 4 battles in 0:00")

    def test_the_picks_line_counts_a_hire_that_ended_since_the_run(self):
        self.fill(POS, "a", heroes=H[:4] + (self.LENT,))
        self.fill(POS + 1, "c")
        line = "picks that are not exact copies: 0 of 1; picks with a hired hero: 1 of 1 (hire ended since the run: {})"
        out = self.run_("--stage", str(POS))
        self.assertEqual(out[-3], line.format(0))  # `run` passes the clock of its context
        for now, ended in ((tle.NOW, 0), (self.END, 0), (self.END + 1, 1)):  # exactly at the end: not ended
            with mock.patch.object(ladder, "clock", lambda ctx=None, now=now: now):
                rc, got, _ = self.go("report")
            self.assertEqual((rc, got.splitlines()[-2]), (0, line.format(ended)), now)
        with mock.patch.object(ladder.time, "time", return_value=self.END + 1.5):  # `report`: this computer's clock
            self.assertEqual(self.go("report", "--verbose")[1].splitlines()[-2], line.format(1))
        # a later run of another stage, with the clock past the end, ends with the same count
        self.ctx["now"] = self.END + 1
        out = self.run_("--stage", str(POS + 1))
        self.assertEqual(out[-3], "picks that are not exact copies: 0 of 2; picks with a hired hero: 1 of 2 "
                                  "(hire ended since the run: 1)")


class Played(LadderBase):
    """Played: what a stage's worker gets is a freshness input, per stage, and a file with
    a host error is not fresh. Stage A (`POS`) fields the heroes `H[:5]` with `ART2`, stage B (`POS + 1`) `H[:4]` and
    the hired `LENT` with `ART`. The account state is the same throughout."""
    LENT = H[6]

    def setUp(self):
        super().setUp()
        self.fill(POS, "a")
        self.fill(POS + 1, "b", heroes=H[:4] + (self.LENT,), art=ART)

    def run_(self, rc=0):
        got, out, err = self.go("run", "--workers", "2", "--ahead", "2")
        self.assertEqual(got, rc, err)
        return out.splitlines()

    def played(self, rc=0):
        """The stages a run replays."""
        real, seen = ladder._play_stage, []
        with mock.patch.object(ladder, "_play_stage", lambda t: seen.append(t["stage"]) or real(t)):
            self.run_(rc)
        return sorted(seen)

    def stale(self):
        """The stages in scope whose file is not fresh, by `gather`; `plan`'s counts agree."""
        got = []
        real = ladder.gather
        with mock.patch.object(ladder, "gather", lambda *a: got.extend(real(*a)) or got):
            rc, out, err = self.go("plan", "--workers", "2", "--ahead", "2")
        self.assertEqual(rc, 0, err)
        old = [s.stage for s in got if not s.fresh]
        self.assertRegex(out.splitlines()[-1], rf": {2 - len(old)} of 2\b.*; to play: {len(old)} stages")
        return old

    def upgrade(self, hero):
        self.world.roster[hero] = tlh.Hero(tid=hero, level=4).SerializeToString()

    def test_a_changed_hero_record_makes_the_stages_that_play_the_hero_stale_and_no_other(self):
        self.run_()
        self.assertEqual(self.stale(), [])
        self.upgrade(H[4])  # A's fifth hero; B does not field it
        self.assertEqual(self.stale(), [POS])
        self.assertEqual(self.played(), [POS])
        self.upgrade(H[0])  # both field it
        self.assertEqual(self.played(), [POS, POS + 1])

    def test_a_changed_record_of_a_hero_no_formation_fields_changes_nothing(self):
        self.run_()
        self.upgrade(H[5])
        self.assertEqual(self.stale(), [])

    def test_a_changed_record_of_a_hero_only_an_unplayed_formation_fields_changes_nothing(self):
        self.fill(POS + 1, "m", teams=2)  # fields A's fifth hero, is never played
        self.run_()
        self.upgrade(H[4])
        self.assertEqual(self.stale(), [POS])  # A plays it, B holds it in `m` only

    def test_a_changed_artifact_level(self):
        self.ctx["acc"]["user"].fairies.append(SimpleNamespace(tid=8832, level=1))
        self.run_()
        fairies = {f.tid: f for f in self.ctx["acc"]["user"].fairies}
        fairies[8832].level = 2  # no formation plays it
        self.assertEqual(self.stale(), [])
        fairies[ART2].level = 10  # A plays it as the record's own
        self.assertEqual(self.stale(), [POS])

    def test_a_hero_the_account_gains_makes_the_stage_stale(self):
        self.fill(POS, "c", heroes=H[:4] + (6999,))
        self.run_()
        self.assertEqual([r["case"] for r in self.doc(POS)["formations"]], ["ok", "unowned"])
        self.world.owned[6999] = 3
        self.world.roster[6999] = tlh.Hero(tid=6999, level=3).SerializeToString()
        self.assertEqual(self.stale(), [POS])

    def test_other_battle_data_makes_every_stage_stale(self):
        self.run_()
        data = tlh.make_data()
        data.self.players[0].buffs[0].params[0] = 4
        self.world.data = data.SerializeToString()
        self.assertEqual(self.stale(), [POS, POS + 1])

    def test_a_stage_that_is_not_single_field_stays_fresh(self):
        self.fill(MULTI, "n")
        argv = ("--stage", str(MULTI), "--workers", "2")
        self.go("run", *argv)
        self.assertRegex(self.doc(MULTI)["inputs"]["played"], r"^[0-9a-f]{16}$")
        before = self.path(MULTI).read_bytes()
        self.upgrade(H[0])
        self.assertRegex(self.go("plan", *argv)[1].splitlines()[-1], r": 1 of 1\b.*; to play: 0 stages")
        self.go("run", *argv)
        self.assertEqual(self.path(MULTI).read_bytes(), before)

    def test_a_file_without_the_digest_or_with_a_number_there_is_replayed_and_unreadable(self):
        self.run_()
        for stage, change in ((POS, lambda i: i.pop("played")), (POS + 1, lambda i: i.update(played=7))):
            doc = self.doc(stage)
            change(doc["inputs"])
            self.path(stage).write_text(json.dumps(doc), encoding="utf-8", newline="\n")
        self.assertEqual(self.go("report")[1].splitlines()[-1], "unreadable files: 2")
        self.assertEqual(self.played(), [POS, POS + 1])
        self.assertNotIn("unreadable", self.go("report")[1])

    def test_a_stage_with_a_host_error_is_replayed_until_it_has_none(self):
        class Fails(tle.Host):
            def run(self, lua, msg, ults=None):
                self.fail = True
                return super().run(lua, msg, ults)

        class Breaks(tle.Host):
            def run(self, lua, msg, ults=None):
                self.fail = self.calls == 3  # the second formation's second battle
                return super().run(lua, msg, ults)
        self.fill(POS + 1, "c", heroes=H[:4] + (self.LENT,), art=ART)
        for host, stages, status in ((Fails, [POS, POS + 1], "errors"), (Breaks, [POS, POS + 1], "every")):
            self.host_class = host
            # `Breaks`: A has one formation, so its two battles finish and only B has an error
            self.assertEqual(self.played(rc=3), stages)
            self.assertEqual(self.doc(POS + 1)["status"], status)
        self.assertEqual([r["errors"] for r in self.doc(POS + 1)["formations"]], [0, 1])
        self.assertEqual(self.stale(), [POS + 1])
        self.assertEqual(self.played(rc=3), [POS + 1])  # the error comes again: exit 3 again
        self.host_class = tle.Host
        self.assertEqual(self.played(), [POS + 1])  # exit 0
        self.assertEqual((self.stale(), self.played()), ([], []))


class Updates(LadderBase):
    """Updates: a fresh file in scope is updated without play. Every stage has a formation
    that fits; the later login is `LATER`, on the second day of the clock."""
    LATER = 86_400_000 + 1
    LINE = "updated without play: {} files (login, position or saved verdict)"

    def setUp(self):
        super().setUp()
        for i, stage in enumerate(range(POS, POS + 4)):
            self.fill(stage, f"f{i}")

    def run_(self, *argv):
        rc, out, err = self.go("run", "--workers", "2", "--ahead", "3", *argv)
        self.assertEqual(rc, 0, err)
        return out.splitlines()

    def login(self, ms=LATER, **kw):
        self.ctx = make_ctx(login_ms=ms, **kw)
        self.world = World()
        self.world.meta["login_ms"] = ms

    def files(self):
        return {p.name: p.read_bytes() for p in self.folder.iterdir()}

    def test_a_later_login_one_stage_further(self):
        self.run_()
        before = self.files()
        self.login(cur=POS + 1, point=5)
        rc, out, _ = self.go("plan", "--workers", "2", "--ahead", "3")
        self.assertEqual((rc, out.splitlines()[-1]), (0, "saved with today's inputs: 2 of 3 (of an earlier login: 2); "
                                                         "to play: 1 stages, at most 2 battles (2 workers)"))
        self.assertEqual(self.files(), before)
        out = self.run_()
        self.assertEqual(out[3], self.LINE.format(2))  # directly after the plan lines
        self.assertTrue(out[4].startswith("sleep:"))
        self.assertEqual(out[5], SEEN.format("1970-01-02 00:00 UTC") + "3 of 4 (older files left out: 1)")
        self.assertIn("  regular AFK: from stage 6, reach 3 stages winning every test battle", out[7])
        self.assertEqual(out[-1], "played: 1 stages, 2 battles in 0:00")
        self.assertEqual(self.path(POS).read_bytes(), before[f"{POS}.json"])  # below the position: not in scope

    def test_nothing_to_play_updates_with_no_history_run_and_no_pool(self):
        self.run_()
        docs = {s: self.doc(s) for s in range(POS, POS + 3)}
        pools, runs, played = len(tle.InlinePool.made), len(self.runs), self.battles()
        self.login()
        with mock.patch.object(ladder.time, "time", return_value=2e9):
            out = self.run_()
        self.assertEqual(out[2:5], ["saved with today's inputs: 3 of 3 (of an earlier login: 3); to play: 0 stages, "
                                    "at most 0 battles (2 workers)", "nothing to play", self.LINE.format(3)])
        self.assertEqual((len(tle.InlinePool.made), len(self.runs), self.battles()), (pools, runs, played))
        for s, old in docs.items():  # the login only: `played_at` and every row stay
            self.assertEqual(self.doc(s), {**old, "inputs": {**old["inputs"], "login_ms": self.LATER}})

    def test_only_the_login_the_position_and_the_verdict_differ_in_an_updated_file(self):
        self.run_()
        old = self.doc(POS + 1)
        self.login(cur=POS + 1, point=5)
        with mock.patch.object(ladder, "saved_verdicts", lambda ctx: {POS + 1: {"won": True, "fresh": True}}):
            self.run_()
        new = self.doc(POS + 1)
        self.assertEqual((old["position"], new["position"]), (5, 6))
        self.assertEqual(new, {**old, "position": 6, "saved": {"verdict": "won", "fresh": True},
                               "inputs": {**old["inputs"], "login_ms": self.LATER}})
        self.assertEqual(new["inputs"]["played_at"], old["inputs"]["played_at"])

    def test_a_second_run_with_the_same_login_changes_nothing(self):
        self.run_()
        self.login()
        self.run_()
        before = self.files()
        out = self.run_()
        self.assertIn("nothing to play", out)
        self.assertFalse([x for x in out if x.startswith("updated")])
        self.assertEqual(self.files(), before)

    def test_a_run_with_an_earlier_login_leaves_the_files_as_they_are(self):
        self.login()
        self.run_()
        before = self.files()
        self.login(ms=11, cur=POS + 1, point=5)  # as an older --captures folder: another position and verdict too
        with mock.patch.object(ladder, "saved_verdicts", lambda ctx: {POS + 1: {"won": True, "fresh": True}}):
            rc, out, err = self.go("run", "--workers", "2", "--stage", str(POS), "--stage", str(POS + 1))
        self.assertEqual(rc, 0, err)
        self.assertIn("saved with today's inputs: 2 of 2 (of an earlier login: 0); to play: 0 stages", out)  # kept
        self.assertNotIn("updated without play", out)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.go("report")[1].splitlines()[0],
                         SEEN.format("1970-01-02 00:00 UTC") + "3 of 3 (older files left out: 0)")

    def test_another_saved_verdict_under_the_same_login_updates_that_file(self):
        self.run_()
        before = self.files()
        with mock.patch.object(ladder, "saved_verdicts", lambda ctx: {POS + 1: {"won": False, "fresh": True}}):
            out = self.run_()
        self.assertEqual(out[4], self.LINE.format(1))
        self.assertEqual(self.doc(POS + 1)["saved"], {"verdict": "no winner", "fresh": True})
        after = self.files()
        self.assertEqual([n for n in before if before[n] != after[n]], [f"{POS + 1}.json"])

    def test_rerun_plays_and_updates_nothing(self):
        self.run_()
        self.login()
        out = self.run_("--rerun")
        self.assertFalse([x for x in out if x.startswith("updated")])
        self.assertEqual(out[-1], "played: 3 stages, 6 battles in 0:00")
        self.assertEqual([self.doc(s)["inputs"]["login_ms"] for s in range(POS, POS + 3)], [self.LATER] * 3)

    def test_a_login_that_changes_a_hero_of_one_stage_plays_it_and_updates_the_others(self):
        self.store_b()
        self.run_()
        played_at = self.doc(POS + 1)["inputs"]["played_at"]
        self.login()
        self.world.roster[H[4]] = tlh.Hero(tid=H[4], level=4).SerializeToString()
        with mock.patch.object(ladder.time, "time", return_value=2e9):
            out = self.run_()
        self.assertEqual(out[2:4], ["saved with today's inputs: 1 of 3 (of an earlier login: 1); to play: 2 stages, "
                                    "at most 4 battles (2 workers)", self.LINE.format(1)])
        self.assertEqual([self.doc(s)["inputs"]["played_at"] for s in range(POS, POS + 3)],
                         [2_000_000_000, played_at, 2_000_000_000])
        self.assertEqual([self.doc(s)["inputs"]["login_ms"] for s in range(POS, POS + 3)], [self.LATER] * 3)

    def store_b(self):
        """The second stage fields the hired hero in place of the fifth one."""
        with records.open_store(self.root / "history") as st:
            st.db.execute("UPDATE lineups SET units=? WHERE bt_id='f1'",
                          (history.canon(tle.hero_units(*H[:4], H[6])),))
            st.db.commit()

    def test_an_update_that_fails_its_check_counts_as_failed(self):
        self.run_()
        before = self.files()
        self.login()
        real = ladder.write_doc

        def write_doc(path, doc):
            if doc["stage"] == POS:
                raise ValueError("formation 1: no `wins`")
            real(path, doc)
        with mock.patch.object(ladder, "write_doc", write_doc):
            rc, out, err = self.go("run", "--workers", "2", "--ahead", "3")
        self.assertEqual((rc, out.splitlines()[4]), (3, self.LINE.format(2)))
        self.assertIn("ladder: stage 5 of the line regular AFK: no file written: formation 1: no `wins`\n", err)
        self.assertEqual(self.path(POS).read_bytes(), before[f"{POS}.json"])


class Report(LadderBase):
    def test_no_folder_prints_the_first_line_and_creates_nothing(self):
        rc, out, err = self.go("report")
        self.assertEqual((rc, out, err), (0, NO_DOCS + "0 of 0 (older files left out: 0)\n", ""))
        rc, out, _ = self.go("report", "--verbose")
        self.assertEqual((rc, out), (0, NO_DOCS + "0 of 0 (older files left out: 0)\n"))
        self.assertFalse(self.out_dir.exists())
        self.assertFalse(hasattr(self, "loaded"))  # no game load
        self.assertEqual(self.setups, [])
        self.assertFalse((self.root / "history").exists())  # no store

    def test_the_lines_of_the_account_files(self):
        self.fill(POS, "a", "b")
        self.fill(POS + 1, "c", wins=None, tries=None)
        ran = self.go("run", "--ahead", "3", "--workers", "2")[1].splitlines()
        with mock.patch.object(ladder, "context", side_effect=AssertionError("report loads no game")), \
                mock.patch.object(ladder, "store_rows", side_effect=AssertionError("report opens no store")):
            rc, out, err = self.go("report")
            verbose = self.go("report", "--verbose")[1].splitlines()
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.splitlines(), ran[4:-1])  # what `run` ended with, but its `played:` line
        self.assertEqual(out.splitlines(), [
            FIRST_LINE + "2 of 2 (older files left out: 0)",
            "stages with a winning record formation: 2 of 2 (every test battle: 2; some: 0; none: 0; host errors: 0; "
            "no formation fits: 0)",
            "  regular AFK: from stage 5, reach 2 stages winning every test battle (2 with at least one win); first "
            "stage without one: -; WW",
            'saved "no winner" verdicts that a record formation beats: 0 of 0; saved winners where no record '
            'formation wins: 0 of 0',
            "picks that are not exact copies: 0 of 2; picks with a hired hero: 0 of 2 (hire ended since the run: 0)",
            "copied teams, not searched: heroes and squares are the record owner's; the owner's hero builds, pets and "
            "artifact level are not the account's; a test battle is one of 2 seeds, not the game's seed"])
        self.assertEqual(verbose[3:5], [
            "  5: 2 of 2 formations win every test battle; best 2 of 2 in 33.2 s; copied by others 3 of 4",
            "  6: 1 of 1 formations win every test battle; best 2 of 2 in 33.2 s; copied by others - of -"])
        self.assertEqual(len(verbose), len(out.splitlines()) + 2)

    def test_a_file_that_fails_the_check_is_counted_and_left_out(self):
        self.fill(POS, "a")
        self.go("run", "--ahead", "1", "--workers", "2")
        (self.folder / "bad.json").write_text("[1, 2", encoding="utf-8", newline="\n")
        (self.folder / "v2.json").write_text(json.dumps(dict(self.doc(POS), version=2)), encoding="utf-8", newline="\n")
        (self.folder / "notes.txt").write_text("not a stage file\n", encoding="utf-8", newline="\n")
        rc, out, _ = self.go("report")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines()[0], FIRST_LINE + "1 of 1 (older files left out: 0)")
        self.assertEqual(out.splitlines()[-1], "unreadable files: 2")

    def test_files_of_an_older_login_are_left_out(self):
        self.fill(POS, "a")
        self.fill(POS + 1, "b")
        self.go("run", "--stage", str(POS), "--workers", "2")
        self.ctx = make_ctx(login_ms=12, state="st2")
        self.world.meta.update(login_ms=12, account_state="st2")
        out = self.go("run", "--stage", str(POS + 1), "--workers", "2")[1].splitlines()
        self.assertIn(FIRST_LINE + "1 of 2 (older files left out: 1)", out)
        self.assertIn("no result at that stage", "\n".join(out))  # the newest login has no file at the position


if __name__ == "__main__":
    unittest.main()
