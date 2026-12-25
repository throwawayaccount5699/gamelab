"""OPT-41: `tools.recheck` selects saved lineup winners, matches them to the history store (`--plan`), replays the
matched battles and reports verdicts (`--limit`, `--json`, `--verbose`).

Synthetic: the store is built through the real spool and merge (fakes of test_lineup_history); the saved result files
are written by hand and the engine of the replay is a fake. The store is opened read-only and nothing is written
besides `--json`.
"""
import contextlib
import hashlib
import io
import json
import os
import re
import sqlite3
import unittest
from pathlib import Path
from unittest import mock

from tools import history, lineup, recheck
from tests.test_lineup_history import Base, BtData, FakeLua, Hero

FAKE = "0000000000000000"
SEEDS = [7, 8]
HEROES = (1, 2, 3, 4, 5)


def damage(seed):
    return 100 + seed  # the fake host


class Recheck(Base):
    def setUp(self):
        super().setUp()
        self.hist = Path(self._tmp.name) / "hist"
        self.lineup = Path(self._tmp.name) / "lineup"
        self.lineup.mkdir()
        for p in (mock.patch.object(lineup, "pack_hash", return_value="p"),
                  mock.patch.dict(os.environ)):  # main may point GAMELAB_WORK_DIR at the hot-update folder
            p.start()
            self.addCleanup(p.stop)
        self.n = 0
        p = mock.patch.object(lineup, "_init", self.fake_init)
        p.start()
        self.addCleanup(p.stop)

    def fake_init(self, work, data, team, roster, ults="backstage", log=None, score="win"):
        lineup._W.update(lua=FakeLua(), host=self.host, data=BtData.FromString(data), hero=Hero, team=team,
                         roster=roster, look=None, ults=ults, pets={}, score=score, site="team")
        lineup._close_log()
        if log:
            lineup._open_log(log)

    # --- building
    def log_run(self, argv, tasks, tool="lineup", digest=FAKE, unfinished=False, outcome=None):
        self.set_w()
        if outcome:
            self.host.run = lambda lua, msg, ults=None: outcome(msg["data"]["seed"])
        with mock.patch.object(history, "engine_digest", return_value=digest) if digest else contextlib.nullcontext():
            run = history.start_run(tool, argv, {"pack_hash": "p"}, {"1": "line"}, path=self.hist)
        lineup._close_log()
        lineup._open_log(run.log)
        for t in tasks:
            lineup._play(t)
        lineup._close_log()
        run.finish()
        self.host.__dict__.pop("run", None)
        if unfinished:
            with history.Store(self.hist) as st:
                st.db.execute("UPDATE runs SET finished_at = NULL WHERE run_id = ?", (run.run_id,))
        return run.run_id

    def tasks(self, heroes=HEROES, seeds=SEEDS, **kw):
        return [self.task(heroes=heroes, seed=s, **kw) for s in seeds]

    def result(self, name, ranking=None, placed=None, artifacts=None, seeds=SEEDS, stage="1", raw=None):
        if raw is not None:
            (self.lineup / name).write_text(raw, encoding="utf-8")
            return
        doc = {"ranking": ranking or [], "placed": placed or [], "artifacts": artifacts or [], "rule": 4}
        stages = stage if isinstance(stage, dict) else {stage: doc}
        with open(self.lineup / name, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"inputs": {"seed_list": seeds}, "stages": stages}, f)

    @staticmethod
    def win(team=HEROES, wins=2, order=None, slots=None, dmg=None, seeds=SEEDS):
        d = dmg if dmg is not None else sum(damage(s) for s in seeds)
        rank = {"team": list(team), "wins": wins, "seeds": len(seeds), "damage": d}
        placed = {"team": list(team), "order": list(order or team), "wins": wins, "seeds": len(seeds), "damage": d}
        if slots is not None:
            placed["slots"] = list(slots)
        return rank, placed

    def simple(self, name, argv_path=None, tasks=None, **kw):
        """A result file with one winner plus a run that links to it."""
        rank, placed = self.win(**kw)
        self.result(name, [rank], [placed])
        return self.log_run(["--json", argv_path or f"{self.lineup}/{name}"], tasks or self.tasks())

    def run_main(self, *argv, hist=None, folder=None, plan=True):
        out, err = io.StringIO(), io.StringIO()
        args = (["--plan"] if plan else []) + ["--dir", str(folder or self.lineup), "--history", str(hist or self.hist), *argv]
        code = None
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = recheck.main(args)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def lines(self, out):
        return out.splitlines()

    def verdict(self, line):
        return line.split("(")[1].rstrip(")")

    # --- 1: saved entries
    def test_unreadable_and_two_stages(self):
        self.result("a.json", raw="{not json")
        self.result("b.json", raw=json.dumps({"inputs": {}, "flip": 1}))
        rank, placed = self.win()
        self.result("c.json", stage={"1": {"ranking": [rank], "placed": [placed]}, "2": {"ranking": []}})
        entries, files, unreadable = recheck.saved_entries(self.lineup)
        self.assertEqual((files, unreadable, [(e["file"], e["stage"]) for e in entries]),
                         (3, 2, [("c.json", 1), ("c.json", 2)]))
        self.log_run(["--json", "x/c.json"], self.tasks())
        code, out, _ = self.run_main()
        self.assertIn("saved results: 3 files; unreadable 2; stage documents unreadable 0; stage entries 2", out)

    # --- 2: linking
    def link(self, argv, **kw):
        with history.Store(self.hist) as st:
            pass
        self.log_run(argv, self.tasks(), **kw)
        with history.Store(self.hist) as st:
            return recheck.runs_by_file(st.db)

    def test_links_forward_and_backslash(self):
        self.assertEqual(set(self.link(["--json", "/w/lineup/7-aaaaaaaaaaaa.json"])), {"7-aaaaaaaaaaaa.json"})
        got = self.link(["--json", "C:\\w\\lineup\\8-bbbbbbbbbbbb.json"])
        self.assertEqual(set(got), {"7-aaaaaaaaaaaa.json", "8-bbbbbbbbbbbb.json"})

    def test_does_not_link(self):
        self.assertEqual(self.link(["--stage", "7", "9-c.json", "--json"]), {})  # name not after --json, no path after
        self.assertEqual(self.link(["--json", "/w/10-d.json"], tool="share_image"), {})
        self.assertEqual(self.link(["--json", "/w/11-e.json"], unfinished=True), {})

    def test_unfinished_alone_is_no_stored_run(self):
        rank, placed = self.win()
        self.result("7-a.json", [rank], [placed])
        self.log_run(["--json", "/w/7-a.json"], self.tasks(), unfinished=True)
        _, out, _ = self.run_main()
        self.assertIn("with a finished lineup run in the store: 0; no stored run: 1", out)

    def test_two_finished_runs_newest_wins(self):
        a = self.log_run(["--json", "/w/7-a.json"], self.tasks())
        b = self.log_run(["--json", "C:\\w\\7-a.json"], self.tasks())
        with history.Store(self.hist) as st:
            st.db.execute("UPDATE runs SET started_at = 100 WHERE run_id = ?", (a,))
            st.db.execute("UPDATE runs SET started_at = 200 WHERE run_id = ?", (b,))
            self.assertEqual(recheck.runs_by_file(st.db)["7-a.json"][0], b)
            st.db.execute("UPDATE runs SET started_at = 300 WHERE run_id = ?", (a,))
            self.assertEqual(recheck.runs_by_file(st.db)["7-a.json"][0], a)

    # --- 3: engine
    def test_current_engine_is_not_selected(self):
        rank, placed = self.win()
        self.result("7-a.json", [rank], [placed])
        self.log_run(["--json", "/w/7-a.json"], self.tasks(), digest=None)
        code, out, _ = self.run_main()
        cur = history.engine_digest()
        self.assertIn(f"already on engine {cur}: 1", out)
        self.assertIn("0 results with a team, 0 without; 0 teams, 0 battles", out)
        self.assertEqual(code, 0)

    # --- 4: matches
    def matched(self, *argv, **kw):
        code, out, _ = self.run_main(*argv)
        self.assertEqual(code, 0, out)
        self.assertIn("teams matched to stored battles: 1 of 1 (missing 0, ambiguous 0, stored outcome differs 0)", out)
        return out

    def test_match_no_slots(self):
        self.simple("7-a.json")
        out = self.matched()
        self.assertIn("1 results with a team, 0 without; 1 teams, 2 battles", out)

    def test_match_slots_hero_sub_and_with_pet(self):
        self.simple("7-a.json", slots=(1, 2, 3, 4, 5), tasks=self.tasks(slots=(1, 2, 3, 4, 5)))
        self.matched()
        # the fake team's pet stands on square 7: hero+sub+pet squares
        self.simple("8-b.json", slots=(1, 2, 3, 4, 5, 7), tasks=self.tasks(slots=(1, 2, 3, 4, 5)))
        code, out, _ = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("teams matched to stored battles: 2 of 2", out)

    def test_artifact_null_takes_template_pair_even_when_logged_swapped(self):
        self.simple("7-a.json", tasks=self.tasks(art=(30, 4)) + self.tasks(heroes=(1, 2, 3, 4, 6)))  # the pair, logged as a swap
        with history.Store(self.hist) as st:
            self.assertEqual(st.db.execute("SELECT COUNT(*) FROM battles WHERE artifact_swap = 1").fetchone()[0], 2)
            run = st.db.execute("SELECT run_id FROM runs").fetchone()[0]
            self.assertEqual(recheck.template_artifact(st.db, run), (30, 4))
        self.matched()

    def test_artifact_given(self):
        rank, placed = self.win()
        d = placed["damage"]
        self.result("7-a.json", [rank], [placed], [{"order": list(HEROES), "ranking": [
            {"artifact": 31, "level": 7, "wins": 2, "seeds": 2, "damage": d + 1}]}])
        # rows of both pairs are logged; the winner's artifact (31, 7) picks its own, whose damage is the fake host's
        self.log_run(["--json", "/w/7-a.json"], self.tasks(art=(31, 7)) + self.tasks())
        with open(self.lineup / "7-a.json", encoding="utf-8") as f:
            w = recheck.winners(json.load(f)["stages"]["1"], 1)[0]
        self.assertEqual((w["artifact"], w["level"]), (31, 7))
        w["damage"] = d
        with history.Store(self.hist) as st:
            run = st.db.execute("SELECT run_id FROM runs").fetchone()[0]
            verdict, rows = recheck.team_rows(st.db, run, w, SEEDS, (30, 4))
            self.assertEqual((verdict, len(rows)), ("matched", 2))
            ids = {st.db.execute("SELECT artifact_id FROM battles WHERE battle_key = ?", (r["battle_key"],)).fetchone()[0]
                   for r in rows}
        self.assertEqual(ids, {31})
        self.assertEqual(self.run_main()[0], 1)  # the file's own damage (d + 1 for the artifact) is not the stored one

    def test_match_two_seeds_and_permuted_order(self):
        self.simple("7-a.json", team=HEROES, order=(5, 4, 3, 2, 1), tasks=self.tasks(heroes=(5, 4, 3, 2, 1)))
        self.matched()

    # --- 5: non-matches
    def non_match(self, expect):
        code, out, _ = self.run_main()
        self.assertEqual(code, 1, out)
        self.assertIn(expect, out)

    def test_missing_seed(self):
        self.simple("7-a.json", tasks=self.tasks(seeds=[7]))
        self.non_match("missing 1, ambiguous 0, stored outcome differs 0")

    def test_ambiguous_two_inputs_for_one_seed(self):
        self.simple("7-a.json", tasks=self.tasks() + [self.task(heroes=HEROES, seed=7, slots=(1, 2, 3, 4, 5))])
        self.non_match("missing 0, ambiguous 1, stored outcome differs 0")

    def test_two_template_pairs_make_null_artifact_teams_ambiguous(self):
        self.simple("7-a.json", tasks=self.tasks() + [self.task(heroes=(2, 1, 3, 4, 5), seed=7)])
        with history.Store(self.hist) as st:  # a second not-swapped pair in the run
            st.db.execute("DROP TRIGGER battles_no_update")
            st.db.execute("UPDATE battles SET artifact_id = 99 WHERE team_key = '1-2-3-4-5' AND seed = 7 "
                          "AND units LIKE '[[\"hero\",2,%'")
            run = st.db.execute("SELECT run_id FROM runs").fetchone()[0]
            self.assertIsNone(recheck.template_artifact(st.db, run))
        self.non_match("ambiguous 1")

    def test_outcome_differs(self):
        self.simple("7-a.json", wins=1)
        self.non_match("missing 0, ambiguous 0, stored outcome differs 1")
        self.simple("8-b.json", dmg=5)
        code, out, _ = self.run_main()
        self.assertIn("stored outcome differs 2", out)

    # --- 6: --min-wins
    def test_min_wins(self):
        r1, p1 = self.win(wins=1)
        r2, p2 = self.win(team=(1, 2, 3, 4, 6), wins=2)
        r0, p0 = self.win(team=(1, 2, 3, 4, 7), wins=0)
        self.result("7-a.json", [r1, r2, r0], [p1, p2, p0])
        self.result("8-b.json", [], [])
        self.log_run(["--json", "/w/7-a.json"], self.tasks() + self.tasks(heroes=(1, 2, 3, 4, 6))
                     + self.tasks(heroes=(1, 2, 3, 4, 7)))
        self.log_run(["--json", "/w/8-b.json"], self.tasks())
        for mw, want in ((0, "1 results with a team, 1 without; 3 teams, 6 battles"),
                         (1, "1 results with a team, 1 without; 2 teams, 4 battles"),
                         (2, "1 results with a team, 1 without; 1 teams, 2 battles")):
            code, out, _ = self.run_main("--min-wins", str(mw))
            self.assertIn(f"selected by --min-wins {mw}: {want}", out)
        code, out, _ = self.run_main("--min-wins", "2", "--stage", "1")
        self.assertIn("selected by --min-wins 2, --stage 1: ", out)

    # --- 7: exit 2
    def test_usage_errors(self):
        self.simple("7-a.json")
        code, _, err = self.run_main("--stage", "99")
        self.assertEqual(code, 2)
        self.assertIn("99", err)
        self.assertEqual(self.run_main("--min-wins", "-1")[0], 2)
        self.assertEqual(self.run_main("--limit", "0")[0], 2)

    def test_missing_store_and_folder(self):
        gone = Path(self._tmp.name) / "none"
        code, _, err = self.run_main(hist=gone)
        self.assertEqual(code, 2)
        self.assertFalse(gone.exists())
        self.simple("7-a.json")
        code, _, err = self.run_main(folder=gone / "lineup")
        self.assertEqual(code, 2)

    # --- 8: read-only, no engine
    def test_store_unchanged_and_read_only_and_no_engine(self):
        self.simple("7-a.json")
        path = self.hist / "battles.db"
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        real = sqlite3.connect
        seen = []

        def spy(target, *a, **k):
            seen.append(str(target))
            return real(target, *a, **k)
        with mock.patch.object(sqlite3, "connect", spy), \
                mock.patch.object(lineup, "_play", side_effect=AssertionError("played")), \
                mock.patch.object(lineup, "_init", side_effect=AssertionError("engine")):
            code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
        self.assertTrue(seen and all("mode=ro" in s for s in seen), seen)
        db = real(f"{path.as_uri()}?mode=ro", uri=True)
        with self.assertRaises(sqlite3.OperationalError):
            db.execute("CREATE TABLE x (a)")
        db.close()

    # --- 9: counts only
    def test_stdout_holds_counts_only(self):
        self.simple("7-a.json")
        _, out, err = self.run_main()
        with history.Store(self.hist) as st:
            uids = [str(r[0]) for r in st.db.execute("SELECT DISTINCT uid FROM battles") if r[0] is not None]
        for tok in re.findall(r"\d+", out):
            self.assertNotIn(tok, uids)
        self.assertEqual(len(out.splitlines()), 4)
        self.assertNotRegex(out, r"\b[1-5]-[1-5]-")
        self.assertEqual(err, "")


    # --- step 2: replay
    S3 = [7, 8, 9]

    def case(self, name, stored, now, seeds=None, wins=None, **kw):
        """A result file whose one winner's seeds stored `stored[i]` (1 win / 0 loss) and replay as `now[i]`."""
        seeds = seeds or self.S3
        w = sum(stored) if wins is None else wins
        rank, placed = self.win(wins=w, seeds=seeds, **kw)
        self.result(name, [rank], [placed], seeds=seeds)
        run = self.log_run(["--json", f"/w/{name}"], self.tasks(seeds=seeds),
                           outcome=lambda sd: {"result": stored[seeds.index(sd)], "damage": 100 + sd, "battleSecs": 33})
        self.now = {sd: n for sd, n in zip(seeds, now)}
        return run

    def engine(self):
        """The current engine: replays use `self.now` (seed -> result), damage and seconds as stored."""
        def run(lua, msg, ults=None):
            sd = msg["data"]["seed"]
            return {"result": self.now[sd], "damage": 100 + sd, "battleSecs": 33}
        return mock.patch.object(self.host, "run", side_effect=run)

    def replayed(self, *argv, **kw):
        with self.engine():
            return self.run_main(*argv, plan=False, **kw)

    def test_unchanged_engine(self):
        self.case("7-a.json", [1, 1, 1], [1, 1, 1])
        code, out, _ = self.replayed()
        self.assertEqual(code, 0, out)
        self.assertIn("battles replayed: 3 of 3 (other pack 0, not rebuilt 0, not logged 0, hash differs 0, raises 0); "
                      "same as stored 3; result differs 0 (win->loss 0, loss->win 0), damage only 0, seconds only 0", out)
        self.assertIn("teams re-checked: 1 of 1: wins kept 1, fewer 0, lost 0, more 0; every battle the same 1", out)
        self.assertIn("results: 1 re-checked; still won 1 (best team wins every seed 1), no longer won 0, newly won 0, "
                      "never won 0, incomplete 0", out)

    def test_changed_engine_one_run(self):
        specs = (("1-a.json", [7, 8, 9], [1, 1, 1], [0, 0, 0]), ("2-b.json", [17, 18, 19], [1, 1, 1], [1, 1, 0]),
                 ("3-c.json", [27, 28, 29], [0, 0, 0], [1, 0, 0]), ("4-d.json", [37, 38, 39], [0, 0, 0], [0, 0, 0]))
        self.now = {}
        for name, seeds, stored, now in specs:
            self.case(name, stored, now, seeds=seeds)
            self.now_all = getattr(self, "now_all", {})
            self.now_all.update(self.now)
        self.now = self.now_all
        code, out, _ = self.replayed("--min-wins", "0", "--verbose")
        self.assertEqual(code, 0, out)
        self.assertIn("teams re-checked: 4 of 4: wins kept 1, fewer 1, lost 1, more 1; every battle the same 1", out)
        self.assertIn("results: 4 re-checked; still won 1 (best team wins every seed 0), no longer won 1, newly won 1, "
                      "never won 1, incomplete 0", out)
        self.assertIn("same as stored 7; result differs 5 (win->loss 4, loss->win 1), damage only 0, seconds only 0", out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("stage ")]), 4)

    def one(self, **kw):
        self.case("7-a.json", [1, 1, 1], [1, 1, 1], **kw)

    def test_raising_battle_is_incomplete_exit_1(self):
        self.one()
        self.now = {7: 1, 8: 1, 9: 1}
        with mock.patch.object(self.host, "run", side_effect=RuntimeError("boom")):
            code, out, _ = self.run_main(plan=False)
        self.assertEqual(code, 1)
        self.assertIn("raises 3", out)
        self.assertIn("teams re-checked: 0 of 1", out)
        self.assertIn("incomplete 1", out)

    def test_other_pack_not_played(self):
        self.one()
        with history.Store(self.hist) as st:
            st.db.execute("DROP TRIGGER battles_no_update")
            st.db.execute("UPDATE battles SET pack_hash = 'q'")
        with mock.patch.object(self.host, "run", side_effect=AssertionError("played")):
            code, out, _ = self.run_main(plan=False)
        self.assertEqual(code, 1)
        self.assertIn("battles replayed: 0 of 3 (other pack 3,", out)

    def test_missing_blob_and_wrong_hash(self):
        self.one()
        with history.Store(self.hist) as st:
            st.db.execute("DELETE FROM blobs WHERE kind = 'btdata_base'")
        code, out, _ = self.replayed()
        self.assertEqual(code, 1)
        self.assertIn("not rebuilt 3", out)

    def test_wrong_stored_hash(self):
        self.one()
        with history.Store(self.hist) as st:
            st.db.execute("DROP TRIGGER battles_no_update")
            st.db.execute("UPDATE battles SET input_hash = 'bad' || input_hash")
        code, out, _ = self.replayed()
        self.assertEqual(code, 1)
        self.assertIn("hash differs 3", out)

    def test_stored_error_now_a_result(self):
        rank, placed = self.win(wins=0, dmg=0)
        self.result("7-a.json", [rank], [placed])
        self.set_w()
        self.host.fail = True
        self.log_run(["--json", "/w/7-a.json"], self.tasks())
        self.host.fail = False
        self.now = {7: 1, 8: 1}
        code, out, _ = self.replayed("--min-wins", "0")
        self.assertEqual(code, 0, out)
        self.assertIn("battles replayed: 2 of 2", out)
        self.assertIn("same as stored 0; result differs 2 (win->loss 0, loss->win 2)", out)
        self.assertIn("wins kept 0, fewer 0, lost 0, more 1", out)

    def test_limit(self):
        self.case("1-a.json", [1, 1, 1], [1, 1, 1])
        self.case("2-b.json", [1, 1, 1], [1, 1, 1], seeds=[17, 18, 19])
        self.now = {7: 1, 8: 1, 9: 1, 17: 1, 18: 1, 19: 1}
        played = []
        def run(lua, msg, ults=None):
            played.append(msg["data"]["seed"])
            return {"result": 1, "damage": 100 + msg["data"]["seed"], "battleSecs": 33}
        with mock.patch.object(self.host, "run", side_effect=run):
            code, out, _ = self.run_main("--limit", "1", plan=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(played), [7, 8, 9])
        self.assertIn("limited to the first 1 results: 1 teams, 3 battles", out)
        self.assertIn("selected by --min-wins 1: 2 results with a team", out)

    def test_plan_plays_nothing(self):
        self.one()
        with mock.patch.object(self.host, "run", side_effect=AssertionError("played")):
            code, out, _ = self.run_main("--limit", "1")
        self.assertEqual(code, 0)
        self.assertNotIn("battles replayed", out)

    def test_json_file_and_repo_path(self):
        self.one()
        (Path(self._tmp.name) / "out").mkdir()
        target = Path(self._tmp.name) / "out" / "r.json"
        code, out, _ = self.replayed("--json", str(target))
        self.assertEqual(code, 0, out)
        doc = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(set(doc), {"engine_digest", "pack_hash", "options", "results"})
        self.assertEqual(doc["pack_hash"], "p")
        (r,) = doc["results"]
        self.assertEqual((r["file"], r["stage"], r["run_engine_digest"], r["verdict"]), ("7-a.json", 1, FAKE, "still won"))
        (t,) = r["teams"]
        self.assertEqual((t["order"], t["slots"], t["artifact"], t["saved_wins"], t["new_wins"]), (list(HEROES), None, None, 3, 3))
        self.assertEqual([(b["seed"], b["kind"], len(b["key"])) for b in t["battles"]], [(s, "same", 12) for s in self.S3])
        self.assertEqual(t["battles"][0]["stored"], t["battles"][0]["new"])
        self.assertEqual(t["battles"][0]["new"]["battle_secs"], 33)
        inside = Path(recheck.__file__).resolve().parents[1] / "recheck_test_out.json"
        code, _, err = self.replayed("--json", str(inside))
        self.assertEqual(code, 2)
        self.assertFalse(inside.exists())
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_replay_leaves_store_and_folder(self):
        self.one()
        path = self.hist / "battles.db"
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        files = sorted(p.name for p in self.lineup.iterdir())
        code, _, _ = self.replayed()
        self.assertEqual(code, 0)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
        self.assertEqual(sorted(p.name for p in self.lineup.iterdir()), files)

    def test_verbose_lines(self):
        self.one()
        _, out, _ = self.replayed()
        self.assertNotRegex(out, r"stage \d|7-a")
        _, out, _ = self.replayed("--verbose")
        (line,) = [l for l in out.splitlines() if l.startswith("stage ")]
        self.assertIn("7-a.json: saved best 3 of 3, new best 3 of 3; teams kept 1, fewer 0, lost 0, more 0", line)
        self.assertNotRegex(line, r"\b[1-5]-[1-5]-")

    # --- review fixes
    def test_json_refused_paths(self):
        self.one()
        saved = self.lineup / "7-a.json"
        before = saved.read_bytes()
        store = self.hist / "battles.db"
        store_before = hashlib.sha256(store.read_bytes()).hexdigest()
        out = Path(self._tmp.name) / "out"
        out.mkdir()
        for target in (saved, self.lineup / "new.json", store, self.hist / "x.json", self.lineup, out,
                       Path(self._tmp.name) / "nodir" / "r.json", str(self.lineup / ".." / "lineup" / "7-a.json")):
            code, _, err = self.replayed("--json", str(target))
            self.assertEqual(code, 2, target)
            self.assertEqual(len(err.strip().splitlines()), 1, target)
        code, _, err = self.run_main("--json", str(out / "p.json"))  # --plan
        self.assertEqual(code, 2)
        self.assertEqual(saved.read_bytes(), before)
        self.assertEqual(hashlib.sha256(store.read_bytes()).hexdigest(), store_before)
        self.assertFalse((self.lineup / "new.json").exists() or (self.hist / "x.json").exists())
        self.assertEqual(list(out.iterdir()), [])

    def test_differ_partition_and_secs_in_json(self):
        self.one()
        out = Path(self._tmp.name) / "out"
        out.mkdir()
        self.now = {}

        def run(lua, msg, ults=None):
            sd = msg["data"]["seed"]
            return {7: {"result": 0, "damage": 107, "battleSecs": 33},  # result differs (win -> loss)
                    8: {"result": 1, "damage": 999, "battleSecs": 33},  # damage only
                    9: {"result": 1, "damage": 109, "battleSecs": 40}}[sd]  # seconds only
        with mock.patch.object(self.host, "run", side_effect=run):
            code, text, _ = self.run_main("--json", str(out / "r.json"), plan=False)
        self.assertEqual(code, 0, text)
        self.assertIn("same as stored 0; result differs 1 (win->loss 1, loss->win 0), damage only 1, seconds only 1", text)
        self.assertIn("wins kept 0, fewer 1, lost 0, more 0", text)
        doc = json.loads((out / "r.json").read_text(encoding="utf-8"))
        secs = [(b["stored"]["battle_secs"], b["new"]["battle_secs"]) for b in doc["results"][0]["teams"][0]["battles"]]
        self.assertEqual(secs, [(33, 33), (33, 33), (33, 40)])

    def test_kept_team_with_flips_is_visible(self):
        seeds = [7, 8]
        self.case("7-a.json", [1, 0], [0, 1], seeds=seeds)
        code, out, _ = self.replayed()
        self.assertEqual(code, 0, out)
        self.assertIn("wins kept 1, fewer 0, lost 0, more 0; every battle the same 0; flips 1", out)
        self.assertIn("result differs 2 (win->loss 1, loss->win 1)", out)

    def stored_error(self):
        rank, placed = self.win(wins=0, dmg=0)
        self.result("7-a.json", [rank], [placed])
        self.set_w()
        self.host.fail = True
        self.log_run(["--json", "/w/7-a.json"], self.tasks())
        self.host.fail = False

    def test_same_error_is_replayed_same_other_error_fails(self):
        self.stored_error()
        self.host.fail = True  # the fake host raises the same text again
        code, out, _ = self.run_main("--min-wins", "0", plan=False)
        self.host.fail = False
        self.assertEqual(code, 0, out)
        self.assertIn("battles replayed: 2 of 2 (other pack 0, not rebuilt 0, not logged 0, hash differs 0, raises 0); "
                      "same as stored 2;", out)
        with mock.patch.object(self.host, "run", side_effect=ValueError("else")):
            code, out, _ = self.run_main("--min-wins", "0", plan=False)
        self.assertEqual(code, 1)
        self.assertIn("raises 2", out)
        self.assertIn("incomplete 1", out)

    def test_bad_stage_document_is_unreadable_not_without(self):
        self.one()
        self.result("8-b.json", stage={"1": {"nope": 1}})
        self.log_run(["--json", "/w/8-b.json"], self.tasks())
        code, out, _ = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertIn("unreadable 0; stage documents unreadable 1; stage entries 2", out)
        self.assertIn("1 results with a team, 0 without", out)

    def test_battles_are_those_of_the_entrys_stage(self):
        rank, placed = self.win()
        self.result("7-a.json", stage={"1": {"ranking": [rank], "placed": [placed]},
                                       "2": {"ranking": [rank], "placed": [placed]}})
        self.log_run(["--json", "/w/7-a.json"], self.tasks())  # sighted for stage 1 only
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("teams matched to stored battles: 1 of 2 (missing 1,", out)


if __name__ == "__main__":
    unittest.main()
