"""gamelab.web.data on tests/test_recheck.py's fixtures: a synthetic history store through the real spool, hand-written
result files, a fake engine. Invented ids only; real data is not read."""
import contextlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from gamelab.web import levels, store
from gamelab.web.data import REASONS, Site, other_search
from tests import test_recheck as _tr

HEROES = _tr.HEROES

CUR, PACK = "cccccccccccccccc", "p"


class Fx(_tr.Recheck):
    """Recheck's helpers without its tests."""


for _n in dir(_tr.Recheck):
    if _n.startswith("test"):
        setattr(Fx, _n, None)


class WebData(Fx):
    def setUp(self):
        super().setUp()
        self.recheck_dir = Path(self._tmp.name) / "recheck"
        self.share = Path(self._tmp.name) / "share"
        self.site_dir = Path(self._tmp.name) / "site"
        self.recheck_dir.mkdir()
        self.db = store.open_store(self.site_dir)
        self.addCleanup(self.db.close)

    def site(self, hist=None):
        s = Site(self.db, self.lineup, hist or self.hist, self.recheck_dir, self.share, engine=CUR, pack=PACK)
        self.addCleanup(s.close)
        return s

    def report(self, name, stage, file, team, verdict, new_wins, engine=CUR, pack=PACK):
        doc = {"engine_digest": engine, "pack_hash": pack, "results": [{
            "file": file, "stage": stage, "teams": [{"order": team["order"], "slots": team["slots"],
                                                      "artifact": team["artifact"], "level": team["level"],
                                                      "verdict": verdict, "new_wins": new_wins}]}]}
        (self.recheck_dir / name).write_text(json.dumps(doc), encoding="utf-8")

    def two_teams(self, name, a=HEROES, b=(1, 2, 3, 4, 6), wins_a=2, wins_b=1):
        ra, pa = self.win(team=a, wins=wins_a)
        rb, pb = self.win(team=b, wins=wins_b)
        self.result(name, [ra, rb], [pa, pb])


class Stages(WebData):
    def test_stage_with_no_saved_file(self):
        d = self.site().stage(99)
        self.assertEqual((d["status"], d["entries"], d["candidates"], d["best"]), ("none", [], [], None))

    def test_saved_with_no_winner_carries_phase1(self):
        self.result("a.json", stage={"5": {"ranking": [], "phase1": {"battles": 10, "wins": 0, "host_errors": 1}}})
        d = self.site().stage(5)
        self.assertEqual(d["status"], "no winner")
        self.assertEqual(d["entries"][0]["phase1"], {"battles": 10, "wins": 0, "host_errors": 1})
        self.assertEqual((d["entries"][0]["seeds"], d["entries"][0]["winners"]), (2, 0))

    def test_unreadable_file_and_a_document_that_makes_winners_raise(self):
        self.result("bad.json", raw="{nope")
        self.result("doc.json", stage={"5": {"phase1": {}}})  # no ranking: winners raises KeyError
        s = self.site()
        d = s.stage(5)
        self.assertTrue(d["entries"][0]["bad_doc"])
        self.assertEqual((d["status"], d["best"]), ("no winner", None))
        sm = s.summary()
        self.assertEqual((sm["files"], sm["unreadable"], sm["stages"], sm["with_winner"]), (2, 1, 1, 0))

    def test_two_files_for_one_stage_best_by_rate_then_damage_then_file(self):
        self.simple("b.json", wins=2, dmg=300)
        self.simple("a.json", wins=2, dmg=100)
        self.simple("c.json", wins=1, dmg=999)
        d = self.site().stage(1)
        self.assertEqual([c["file"] for c in d["candidates"]], ["b.json", "a.json", "c.json"])
        self.assertEqual(d["best"]["file"], "b.json")
        self.assertEqual(d["status"], "every seed")

    def test_equal_everything_falls_back_to_file_name(self):
        self.simple("b.json", wins=2, dmg=300)
        self.simple("a.json", wins=2, dmg=300)
        self.assertEqual(self.site().stage(1)["best"]["file"], "a.json")

    def timed(self, name, wins=2, dmg=100, ms=None, team=HEROES):
        """A result file with one winner; with `ms` it is one of a run that ranked by time (OPT-65)."""
        rank, placed = self.win(team=team, wins=wins, dmg=dmg)
        if ms is not None:
            rank["ms"], placed["ms"] = ms, ms
        self.result(name, [rank], [placed])

    def test_equal_rate_the_timed_file_is_first_then_the_faster(self):  # OPT-65 step 1.4
        self.timed("a.json", dmg=900)             # saved without the time, the most damage, the first name
        self.timed("b.json", dmg=500, ms=200000)
        self.timed("c.json", dmg=100, ms=90000)   # the fastest, the least damage, the last timed name
        self.timed("d.json", dmg=300, ms=90000)   # as fast as c: more damage first
        self.timed("e.json", dmg=300, ms=90000)   # equal in everything: the file name
        d = self.site().stage(1)
        self.assertEqual([c["file"] for c in d["candidates"]], ["d.json", "e.json", "c.json", "b.json", "a.json"])
        self.assertEqual([c["ms"] for c in d["candidates"]], [90000, 90000, 90000, 200000, None])
        self.assertEqual((d["best"]["file"], d["best"]["winner"]["ms"]), ("d.json", 90000))
        self.assertNotIn("ms", d["candidates"][-1]["winner"])

    def test_a_timed_candidate_with_fewer_wins_stays_behind_an_untimed_one_with_more(self):
        self.timed("a.json", wins=1, dmg=999, ms=1000)
        self.timed("b.json", wins=2, dmg=1)
        d = self.site().stage(1)
        self.assertEqual([c["file"] for c in d["candidates"]], ["b.json", "a.json"])
        self.assertEqual(d["status"], "every seed")

    def test_time_is_compared_a_won_battle_between_files_of_different_seed_counts(self):
        self.timed("a.json", wins=2, ms=100000)  # 2 of 2 seeds: 50 s a win
        rank, placed = self.win(wins=4, seeds=[11, 12, 13, 14])
        rank["ms"] = placed["ms"] = 160000        # 4 of 4 seeds: 40 s a win
        self.result("b.json", [rank], [placed], seeds=[11, 12, 13, 14])
        self.assertEqual([c["file"] for c in self.site().stage(1)["candidates"]], ["b.json", "a.json"])

    def test_within_one_timed_file_the_faster_team_is_rank_1(self):
        ra, pa = self.win(team=HEROES, wins=2, dmg=900)
        rb, pb = self.win(team=(1, 2, 3, 4, 6), wins=2, dmg=100)
        ra["ms"] = pa["ms"] = 200000
        rb["ms"] = pb["ms"] = 90000
        self.result("a.json", [ra, rb], [pa, pb])
        d = self.site().stage(1)
        self.assertEqual([(c["winner"]["rank"], c["winner"]["order"]) for c in d["candidates"]],
                         [(1, [1, 2, 3, 4, 6]), (2, list(HEROES))])

    def test_some_seeds_status(self):
        self.simple("a.json", wins=1)
        self.assertEqual(self.site().stage(1)["status"], "some seeds")

    def test_index_reloads_when_a_file_appears(self):
        s = self.site()
        self.assertEqual(s.stage(1)["status"], "none")
        self.simple("a.json")
        self.assertEqual(s.stage(1)["status"], "every seed")

    def test_held_lists_once(self):
        self.simple("a.json")
        s = self.site()
        with s.held():
            self.result("b.json", stage={"5": {"ranking": [], "phase1": {}}})
            self.assertEqual(s.stages_saved(), [1])
        self.assertEqual(s.stages_saved(), [1, 5])

    def test_held_lists_afresh_at_entry(self):
        self.simple("a.json")
        s = self.site()
        s.ttl = 60
        s.stages_saved()
        s.stages_saved()  # the first listing records no time: only from the second on do the 60 s apply
        self.result("b.json", stage={"5": {"ranking": [], "phase1": {}}})
        self.assertEqual(s.stages_saved(), [1])  # the cache is recent
        with s.held():
            self.assertEqual(s.stages_saved(), [1, 5])

    def test_held_reads_the_reports_afresh_at_entry(self):
        self.simple("a.json")
        s = self.site()
        s.ttl = 60
        team = s.stage(1)["best"]["winner"]
        s.now_report()
        s.now_report()  # as above: the 60 s apply from here at the latest
        self.report("r.json", 1, "a.json", team, "fewer", 1)
        self.assertIsNone(s.now_report())  # the cache is recent
        with s.held():
            self.assertEqual([t["new_wins"] for t in (s.now_report() or {}).values()], [1])

    def test_held_restores_ttl_after_an_error(self):
        s = self.site()
        s.ttl = 60
        with self.assertRaises(ZeroDivisionError), s.held():
            raise ZeroDivisionError
        self.assertEqual(s.ttl, 60)

    def test_held_keeps_the_reports(self):
        self.simple("a.json")
        s = self.site()
        team = s.stage(1)["best"]["winner"]
        with s.held():
            self.report("r.json", 1, "a.json", team, "fewer", 1)
            self.assertIsNone(s.now_report())
        self.assertEqual([t["new_wins"] for t in s.now_report().values()], [1])


class Match(WebData):
    def test_matched_units_come_from_the_stored_battle(self):
        self.simple("a.json")
        b = self.site().stage(1)["best"]
        self.assertEqual((b["match"]["verdict"], b["match"]["replay"]), ("matched", True))
        self.assertEqual(b["match"]["units"][-1], ["pet", 9001, 7])  # a pet square only the stored battle knows
        self.assertEqual([u[1] for u in b["match"]["units"] if u[0] == "hero"], list(HEROES))
        self.assertEqual(b["card_order"], list(HEROES))

    def test_hero_blobs_of_a_matched_team_are_the_first_rows_records_and_none_otherwise(self):
        """WEB-10 step 5: `match` names the hero records the first matched battle was played with."""
        self.simple("a.json")
        m = self.site().stage(1)["best"]["match"]
        self.assertEqual(len(m["hero_blobs"]), len(HEROES))
        self.assertTrue(all(isinstance(b, bytes) for b in m["hero_blobs"]))
        with sqlite3.connect(self.hist / "battles.db") as db:
            self.assertEqual(m["hero_blobs"], levels.stored_blobs(db, m["rows"][0]["battle_key"]))
        rank, placed = self.win()  # a file with no run: not matched
        self.result("b.json", [rank], [placed])
        self.log_run(["--json", "x/other.json"], self.tasks())
        miss = next(c for c in self.site().stage(1)["candidates"] if c["file"] == "b.json")
        self.assertEqual(self.site().match(miss["entry"], miss["winner"])["verdict"], "no run")
        self.assertIsNone(self.site().match(miss["entry"], miss["winner"])["hero_blobs"])
        self.assertIsNone(self.site(hist=Path(self._tmp.name) / "no-such-history").stage(1)["best"]["match"]["hero_blobs"])

    def test_hero_blobs_none_when_the_store_has_no_blobs_table(self):
        self.simple("a.json")
        with sqlite3.connect(self.hist / "battles.db") as db:
            db.execute("DROP TABLE blobs")
        m = self.site().stage(1)["best"]["match"]
        self.assertEqual(m["verdict"], "matched")  # the rows are still read
        self.assertIsNone(m["hero_blobs"])

    def test_file_with_no_finished_run(self):
        rank, placed = self.win()
        self.result("a.json", [rank], [placed])
        self.log_run(["--json", "x/other.json"], self.tasks())  # a run that links to another file
        m = self.site().stage(1)["best"]["match"]
        self.assertEqual((m["verdict"], m["replay"], m["reason"]), ("no run", False, REASONS["no run"]))
        self.assertIn("saved before the history store", m["reason"])
        self.assertEqual([u[:2] for u in m["units"]], [["hero", t] for t in HEROES])  # from the order
        self.assertEqual({u[2] for u in m["units"]}, {None})  # slots None: the template's squares

    def test_slots_none_and_slots_given_without_a_match(self):
        rank, placed = self.win(slots=(8, 10, 4, 5, 12))
        self.result("a.json", [rank], [placed])
        m = self.site().stage(1)["best"]["match"]
        self.assertEqual([u[2] for u in m["units"]], [8, 10, 4, 5, 12])

    def test_missing_seed(self):
        rank, placed = self.win(seeds=[7, 8, 9])
        self.result("a.json", [rank], [placed], seeds=[7, 8, 9])
        self.log_run(["--json", f"{self.lineup}/a.json"], self.tasks())  # seeds 7, 8 only
        m = self.site().stage(1)["best"]["match"]
        self.assertEqual((m["verdict"], m["replay"], m["reason"]), ("missing", False, REASONS["missing"]))

    def test_stored_outcome_differs(self):
        rank, placed = self.win(wins=1)  # the stored battles win both
        self.result("a.json", [rank], [placed])
        self.log_run(["--json", f"{self.lineup}/a.json"], self.tasks())
        m = self.site().stage(1)["best"]["match"]
        self.assertEqual((m["verdict"], m["replay"], m["reason"]),
                         ("stored outcome differs", False, REASONS["stored outcome differs"]))

    def test_ambiguous_without_a_single_template_artifact(self):
        rank, placed = self.win()
        self.result("a.json", [rank], [placed])
        self.log_run(["--json", f"{self.lineup}/a.json"], self.tasks(art=(30, 4)))  # swapped artifact: no template pair
        m = self.site().stage(1)["best"]["match"]
        self.assertEqual((m["verdict"], m["replay"], m["reason"]), ("ambiguous", False, REASONS["ambiguous"]))

    def test_missing_history_store_still_serves(self):
        self.simple("a.json")
        s = self.site(hist=Path(self._tmp.name) / "no-such-history")
        d = s.stage(1)
        self.assertEqual(d["status"], "every seed")
        self.assertEqual((d["best"]["match"]["verdict"], d["best"]["match"]["replay"]), ("no store", False))
        self.assertIn("replay is off", d["replay_off"])
        self.assertEqual(s.summary()["replayable"], 0)
        self.assertIsNotNone(s.summary()["replay_off"])

    def test_a_seed_list_of_two_is_matched(self):
        self.simple("a.json")
        self.assertEqual(self.site().stage(1)["entries"][0]["seeds"], 2)


class Now(WebData):
    def team(self, w):
        return {"order": w["order"], "slots": w["slots"], "artifact": w["artifact"], "level": w["level"]}

    def test_recheck_report_of_the_current_engine_changes_the_best(self):
        self.two_teams("a.json", wins_a=2, wins_b=1)
        self.log_run(["--json", f"{self.lineup}/a.json"], self.tasks() + self.tasks(heroes=(1, 2, 3, 4, 6)))
        s = self.site()
        self.assertEqual(s.stage(1)["best"]["winner"]["order"], list(HEROES))
        self.report("r1.json", 1, "a.json", self.team(s.stage(1)["candidates"][0]["winner"]), "lost", 0)
        s2 = self.site()
        d = s2.stage(1)
        self.assertEqual(d["best"]["winner"]["order"], [1, 2, 3, 4, 6])  # 1 saved win beats 0 now
        first = [c for c in d["candidates"] if c["winner"]["order"] == list(HEROES)][0]
        self.assertEqual(first["now"], {"wins": 0, "source": "recheck"})
        self.assertEqual([c["ms"] for c in d["candidates"]], [None, None])  # saved without the time

    def test_a_check_confirms_a_result_and_lifts_no_slower_team_over_a_faster_one(self):
        for name, ms in (("a.json", None), ("b.json", 90000)):
            rank, placed = self.win(wins=2)
            if ms is not None:
                rank["ms"] = placed["ms"] = ms
            self.result(name, [rank], [placed])
        self.log_run(["--json", f"{self.lineup}/a.json"], self.tasks())
        s = self.site()
        self.assertEqual([c["file"] for c in s.stage(1)["candidates"]], ["b.json", "a.json"])  # timed first
        self.report("r1.json", 1, "a.json", self.team(s.stage(1)["candidates"][1]["winner"]), "kept", 2)
        d = self.site().stage(1)
        self.assertEqual([(c["file"], c["now"] is not None) for c in d["candidates"]],
                         [("b.json", False), ("a.json", True)])

    def now_wins(self, saved, now):
        """The site after a re-check: `saved` is {file: (saved wins, ms or None)}, `now` is {file: wins now}."""
        for name, (wins, ms) in saved.items():
            rank, placed = self.win(wins=wins)
            if ms is not None:
                rank["ms"] = placed["ms"] = ms
            self.result(name, [rank], [placed])
            self.log_run(["--json", f"{self.lineup}/{name}"], self.tasks())
        for c in self.site().stage(1)["candidates"]:
            self.report(f"r-{c['file']}", 1, c["file"], self.team(c["winner"]), "kept", now[c["file"]])
        return self.site().stage(1)

    def test_a_now_figure_does_not_change_the_time_of_a_win(self):  # OPT-65: `ms` covers the saved wins only
        d = self.now_wins({"a.json": (1, 60000), "b.json": (2, 80000)}, {"a.json": 2, "b.json": 2})
        self.assertEqual([(c["file"], c["rate"], c["now"]["wins"]) for c in d["candidates"]],
                         [("b.json", 1.0, 2), ("a.json", 1.0, 2)])  # 40 s a win before 60 s a win
        self.assertEqual(d["best"]["file"], "b.json")

    def test_now_wins_equal_to_the_saved_wins_keep_the_order_by_time(self):
        d = self.now_wins({"a.json": (2, 90000), "b.json": (2, 80000)}, {"a.json": 2, "b.json": 2})
        self.assertEqual([c["file"] for c in d["candidates"]], ["b.json", "a.json"])

    def test_a_file_without_the_time_stays_behind_a_timed_one_with_now_figures(self):
        d = self.now_wins({"a.json": (2, None), "b.json": (1, 89000)}, {"a.json": 2, "b.json": 2})
        self.assertEqual([(c["file"], c["ms"]) for c in d["candidates"]], [("b.json", 89000), ("a.json", None)])

    def test_report_of_another_engine_or_pack_is_ignored(self):
        self.simple("a.json")
        w = self.site().stage(1)["best"]["winner"]
        self.report("r.json", 1, "a.json", self.team(w), "lost", 0, engine="e" * 16)
        self.report("s.json", 1, "a.json", self.team(w), "lost", 0, pack="other")
        self.assertIsNone(self.site().stage(1)["best"]["now"])

    def test_report_verdict_not_in_the_list_gives_no_now(self):
        self.simple("a.json")
        w = self.site().stage(1)["best"]["winner"]
        self.report("r.json", 1, "a.json", self.team(w), "not re-checked", None)
        self.assertIsNone(self.site().stage(1)["best"]["now"])

    def test_replays_table_gives_now_only_when_every_key_has_a_row(self):
        self.simple("a.json")
        s = self.site()
        keys = [r["battle_key"] for r in s.stage(1)["best"]["match"]["rows"]]
        self.assertEqual(len(keys), 2)
        self.db.execute("INSERT INTO replays VALUES (?,?,?,?,?,?,?,?)", (keys[0], CUR, PACK, "same", 1, 1.0, 1.0, "t1"))
        self.db.commit()
        self.assertIsNone(self.site().stage(1)["best"]["now"])  # one key only
        self.db.execute("INSERT INTO replays VALUES (?,?,?,?,?,?,?,?)", (keys[1], CUR, PACK, "differ", 0, 1.0, 1.0, "t2"))
        self.db.execute("INSERT INTO replays VALUES (?,?,?,?,?,?,?,?)", (keys[1], "old" * 5 + "o", PACK, "same", 1, 1.0, 1.0, "t3"))
        self.db.commit()
        self.assertEqual(self.site().stage(1)["best"]["now"], {"wins": 1, "source": "replays"})  # old engine row ignored

    def test_a_partial_newer_report_does_not_hide_other_stages_and_the_newest_covering_report_wins(self):
        import os
        self.simple("a.json")
        s0 = self.site()
        w = self.team(s0.stage(1)["best"]["winner"])
        self.report("old.json", 1, "a.json", w, "lost", 0)
        self.report("new.json", 1, "a.json", w, "kept", 2)
        self.report("other.json", 9, "zzz.json", w, "kept", 2)  # newest, covers a different stage only
        for n, t in (("old.json", 1000), ("new.json", 2000), ("other.json", 3000)):
            os.utime(self.recheck_dir / n, (t, t))
        self.assertEqual(self.site().stage(1)["best"]["now"], {"wins": 2, "source": "recheck"})
        os.utime(self.recheck_dir / "old.json", (4000, 4000))  # the lost report is now the newest covering one
        self.assertEqual(self.site().stage(1)["best"]["now"], {"wins": 0, "source": "recheck"})

    def test_reports_of_a_second_folder_are_merged(self):
        self.simple("a.json")
        w = self.team(self.site().stage(1)["best"]["winner"])
        other = Path(self._tmp.name) / "recheck2"
        other.mkdir()
        self.report("r.json", 1, "a.json", w, "kept", 2)
        (other / "x.json").write_text((self.recheck_dir / "r.json").read_text(encoding="utf-8"), encoding="utf-8")
        (self.recheck_dir / "r.json").unlink()
        s = Site(self.db, self.lineup, self.hist, [self.recheck_dir, other], self.share, engine=CUR, pack=PACK)
        self.addCleanup(s.close)
        self.assertEqual(s.stage(1)["best"]["now"], {"wins": 2, "source": "recheck"})
        self.assertEqual(s.summary()["with_now"], 1)


class Cache(WebData):
    def test_statuses_are_computed_once_and_invalidate_keeps_them(self):
        self.simple("a.json")
        s = self.site()
        first = s.statuses()
        self.assertIs(s.statuses(), first)
        s.invalidate()
        self.assertIs(s.statuses(), first)  # the saved layer is unchanged

    def test_a_new_saved_file_rebuilds_the_statuses(self):
        self.simple("a.json")
        s = self.site()
        self.assertEqual(sorted(s.statuses()), [1])
        self.result("c.json", stage={"2": {"ranking": [], "phase1": {}}})
        s.ttl = 0
        self.assertEqual(sorted(s.statuses()), [1, 2])

    def test_concurrent_callers_build_the_statuses_once(self):
        import threading
        self.simple("a.json")
        self.result("c.json", stage={"2": {"ranking": [], "phase1": {}}})
        s = self.site()
        calls = []
        real = s._status
        s._status = lambda *a: (calls.append(1), real(*a))[1]
        out = []
        ts = [threading.Thread(target=lambda: out.append(s.statuses())) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(20)
        self.assertEqual((len(out), len(calls)), (4, 2))  # 2 saved stages, built once
        self.assertTrue(all(o is out[0] for o in out))

    def test_replays_are_read_with_one_query(self):
        self.two_teams("a.json")
        self.log_run(["--json", f"{self.lineup}/a.json"], self.tasks() + self.tasks(heroes=(1, 2, 3, 4, 6)))
        s = self.site()
        seen = []
        s.db.set_trace_callback(seen.append)
        s.stage(1)
        s.db.set_trace_callback(None)
        self.assertLessEqual(len([q for q in seen if "FROM replays" in q]), 1)


def cand(file, order=(1, 2, 3, 4, 5), slots=None, artifact=None, level=None, wins=2, damage=10, placed=True, new=False):
    """A candidate as `other_search` reads it; `new`: its file was saved since WEB-14."""
    team = sorted(order)
    doc = {"placed": [{"team": team}] if placed else [], **({"start": {}} if new else {})}
    return {"file": file, "saved_wins": wins, "damage": damage, "entry": {"file": file, "doc": doc},
            "winner": {"team": team, "order": list(order), "slots": slots, "artifact": artifact, "level": level, "wins": wins}}


B = (1, 2, 3, 4, 6)  # another team than the default


class OtherSearch(unittest.TestCase):
    """WEB-13 step 9: which other search's team to draw under the best. Pure; made-up files and times."""

    def pick(self, cands, searched, top=None):
        got = other_search(cands, top or cands[0], searched)
        return None if got is None else (got["cand"]["file"], got["relation"], got["at"])

    def test_one_file(self):
        self.assertIsNone(self.pick([cand("a"), cand("a", B)], {"a": 100}))

    def test_two_files_with_the_same_team(self):
        self.assertIsNone(self.pick([cand("a"), cand("b")], {"a": 200, "b": 100}))

    def test_the_same_heroes_on_other_squares_or_another_artifact_or_level_are_another_team(self):
        for kw in ({"slots": [5, 4, 3, 2, 1]}, {"artifact": 30, "level": 4}, {"level": 9}, {"order": (5, 4, 3, 2, 1)}):
            self.assertEqual(self.pick([cand("a"), cand("b", **kw)], {"a": 200, "b": 100}), ("b", "earlier", 100), kw)

    def test_an_unplaced_team_in_an_old_and_a_new_file_is_the_same_team(self):
        dates, sq = {"a": 200, "b": 100}, [1, 2, 3, 4, 5]
        old, new = cand("a", placed=False), cand("b", slots=sq, placed=False, new=True)
        self.assertIsNone(self.pick([old, new], dates))
        self.assertIsNone(self.pick([new, old], dates))
        for what, other in (("placed", cand("b", slots=sq, new=True)),
                            ("another order", cand("b", (5, 4, 3, 2, 1), slots=sq, placed=False, new=True)),
                            ("another artifact", cand("b", slots=sq, artifact=30, level=4, placed=False, new=True))):
            self.assertEqual(self.pick([old, other], dates), ("b", "earlier", 100), what)
        # both name their squares, and a new file's row without squares was played on a record's own
        for what, one in (("other squares", cand("a", slots=sq[::-1], placed=False, new=True)),
                          ("a record's squares", cand("a", placed=False, new=True))):
            self.assertEqual(self.pick([one, new], dates), ("b", "earlier", 100), what)

    def test_dated_and_undated(self):
        two = [cand("a"), cand("b", B)]
        self.assertEqual(self.pick(two, {"a": 200, "b": 100}), ("b", "earlier", 100))
        self.assertEqual(self.pick(two, {"a": 200, "b": None}), ("b", "earlier", None))
        self.assertEqual(self.pick(two, {"a": None, "b": 100}), ("b", "later", 100))
        self.assertIsNone(self.pick(two, {"a": None, "b": None}))
        self.assertIsNone(self.pick(two, {"a": 100, "b": 100}))

    def test_the_newest_earlier_a_dated_one_first_and_equal_times_the_better_ranked(self):
        three = [cand("a"), cand("b", B), cand("c", (1, 2, 3, 4, 7))]
        self.assertEqual(self.pick(three, {"a": 300, "b": 100, "c": 200}), ("c", "earlier", 200))
        self.assertEqual(self.pick(three, {"a": 300, "b": None, "c": 200}), ("c", "earlier", 200))
        self.assertEqual(self.pick(three, {"a": 300, "b": 200, "c": 200}), ("b", "earlier", 200))
        self.assertEqual(self.pick(three, {"a": 300, "b": None, "c": None}), ("b", "earlier", None))

    def test_one_earlier_and_one_later_gives_the_earlier_and_two_later_the_oldest(self):
        three = [cand("a"), cand("b", B), cand("c", (1, 2, 3, 4, 7))]
        self.assertEqual(self.pick(three, {"a": 200, "b": 300, "c": 100}), ("c", "earlier", 100))
        self.assertEqual(self.pick(three, {"a": 100, "b": 300, "c": 200}), ("c", "later", 200))
        self.assertEqual(self.pick(three, {"a": None, "b": 300, "c": 200}), ("c", "later", 200))
        self.assertEqual(self.pick(three, {"a": 100, "b": 200, "c": 200}), ("b", "later", 200))

    def test_a_file_whose_first_team_is_the_tops_is_not_used_for_its_second(self):
        cands = [cand("a"), cand("b"), cand("b", B)]
        self.assertIsNone(self.pick(cands, {"a": 200, "b": 100}))

    def test_the_answer_follows_top_and_the_dates_only(self):
        cands = [cand("c", (1, 2, 3, 4, 7), wins=9, damage=999), cand("b", B, wins=0, damage=0), cand("a")]
        searched = {"a": 300, "b": 200, "c": 100}
        self.assertEqual(self.pick(cands, searched, top=cands[2]), ("b", "earlier", 200))
        self.assertEqual(self.pick(cands[::-1], searched, top=cands[2]), ("b", "earlier", 200))
        self.assertEqual(self.pick(cands, searched, top=cands[0]), ("b", "later", 200))


class Searched(WebData):
    """WEB-13 step 9: a file's date is its run's `started_at`; `stage()` carries `searched` and `other`."""

    def started(self, run_id, value):
        with sqlite3.connect(self.hist / "battles.db") as db:  # two runs logged in one test can share a second
            db.execute("UPDATE runs SET started_at = ? WHERE run_id = ?", (value, run_id))

    def two_files(self, a=200, b=100):
        ra = self.simple("a.json")
        rank, placed = self.win(team=B, wins=1)
        self.result("b.json", [rank], [placed])
        rb = self.log_run(["--json", f"{self.lineup}/b.json"], self.tasks(heroes=B))
        self.started(ra, a)
        self.started(rb, b)
        return ra, rb

    def test_stage_names_the_other_search_and_leaves_the_candidates(self):
        self.two_files()
        s = self.site()
        d = s.stage(1)
        self.assertEqual(d["searched"], {"a.json": 200, "b.json": 100})
        self.assertEqual((d["best"]["file"], d["other"]["cand"]["file"], d["other"]["relation"], d["other"]["at"]),
                         ("a.json", "b.json", "earlier", 100))
        self.assertFalse(any({"at", "relation", "searched"} & set(c) for c in d["candidates"]))

    def test_no_saved_file_and_no_winner_have_none(self):
        self.result("c.json", stage={"5": {"ranking": [], "phase1": {}}})
        s = self.site()
        self.assertEqual((s.stage(99)["searched"], s.stage(99)["other"]), ({}, None))
        self.assertEqual((s.stage(5)["searched"], s.stage(5)["other"]), ({"c.json": None}, None))

    def test_no_history_store_and_a_file_with_no_run_are_undated(self):
        self.two_files()
        d = self.site(hist=Path(self._tmp.name) / "no-such-history").stage(1)
        self.assertEqual((set(d["searched"].values()), d["other"]), ({None}, None))
        self.assertIsNone(self.site().searched_at("nope.json"))

    def test_a_value_that_is_not_a_positive_integer_is_undated(self):
        ra, _ = self.two_files()
        for value in ("x200", 200.5, 0, -1, None):
            self.started(ra, value)
            self.assertIsNone(self.site().searched_at("a.json"), repr(value))
        s = self.site()
        s.searched_at("a.json")
        s._runs["started"][ra] = True  # the store cannot hold a boolean; the reader still refuses one
        self.assertIsNone(s.searched_at("a.json"))

    def test_the_store_file_replaced_between_two_calls(self):
        ra, _ = self.two_files()
        s = self.site()
        self.assertEqual(s.stage(1)["searched"]["a.json"], 200)
        path = self.hist / "battles.db"
        new = path.with_name("new.db")
        with contextlib.closing(sqlite3.connect(path)) as src, contextlib.closing(sqlite3.connect(new)) as dst:
            src.backup(dst)
            with dst:
                dst.execute("UPDATE runs SET started_at = 50 WHERE run_id = ?", (ra,))
        stamp = path.stat().st_mtime_ns + 10 ** 9
        os.replace(new, path)
        os.utime(path, ns=(stamp, stamp))
        d = s.stage(1)
        self.assertEqual((d["searched"]["a.json"], d["other"]["relation"]), (50, "later"))


class Summary(WebData):
    def test_lines_and_card(self):
        self.simple("a.json")
        self.result("c.json", stage={"2": {"ranking": [], "phase1": {}}})
        s = self.site()
        self.assertEqual(s.summary_lines(), ["saved results: 2 files, 2 stages; a winner for 1 stages; every seed for 1",
                                             "replayable best winners: 1 of 1"])
        w = {"rank": 1, "wins": 2, "seeds": 2, "order": HEROES}
        self.assertIsNone(s.card(1, w))
        (self.share / "1").mkdir(parents=True)
        (self.share / "1" / "1-2of2-1-2-3-4-5.png").write_bytes(b"x")
        self.assertEqual(s.card(1, w).name, "1-2of2-1-2-3-4-5.png")
        self.assertIsNone(s.card(1, dict(w, order=(1, 2, 3, 4, 6))))
        self.assertIsNone(s.card(1, dict(w, rank=2)))  # the same heroes under another rank or wins: another team's picture
        self.assertIsNone(s.card(1, dict(w, wins=1)))


class Copies(WebData):
    """data.py's pure copies equal their originals in tools.recheck and tools.stage_pngs (the server must not import
    those: they load lupa)."""

    def test_saved_entries_and_winners(self):
        from gamelab.web import data
        from tools import recheck
        from tools.stage_pngs import winners
        self.result("bad.json", raw="{nope")
        self.result("nostages.json", raw=json.dumps({"inputs": {}, "stages": 3}))
        self.two_teams("a.json")
        ra, pa = self.win(team=(1, 2, 3, 4, 7), wins=1, slots=(8, 10, 4, 5, 12))
        art = {"order": pa["order"], "ranking": [{"artifact": 30, "level": 4, "wins": 2, "damage": 999}]}
        self.result("c.json", stage={"1": {"ranking": [ra], "placed": [pa], "artifacts": [art]}, "x": {"ranking": []}})
        # OPT-65: a timed file (a faster team with less damage, a placed row, a faster and a slower artifact)
        rt, pt = self.win(team=(1, 2, 3, 4, 8), wins=2, dmg=50)
        ru, pu = self.win(team=(1, 2, 3, 4, 9), wins=2, dmg=900)
        rt["ms"], pt["ms"], ru["ms"], pu["ms"] = 120000, 100000, 300000, 250000
        arts = [{"order": pt["order"], "ranking": [{"artifact": 30, "level": 4, "wins": 2, "damage": 1, "ms": 90000},
                                                   {"artifact": 31, "level": 4, "wins": 2, "damage": 9999, "ms": 99000}]}]
        self.result("t.json", [ru, rt], [pu, pt], arts)
        # WEB-14: squares and pets on the ranking rows, with and without a placed row
        rn, _ = self.win(team=(1, 2, 3, 4, 8), wins=2, dmg=50)
        rp, pp = self.win(team=(1, 2, 3, 4, 9), wins=2, dmg=60)
        for r in (rn, rp):
            r.update(slots=[1, 2, 3, 4, 5, 7], pets=[{"tid": 5120, "slot": 7, "row": 2}])
        self.result("n.json", [rn, rp], [pp])
        self.assertEqual(data.saved_entries(self.lineup), recheck.saved_entries(self.lineup))
        entries, _, _ = recheck.saved_entries(self.lineup)
        self.assertGreaterEqual(len(entries), 4)
        for e in entries:
            for mw in (0, 1, 2):
                self.assertEqual(data.winners(e["doc"], mw), winners(e["doc"], mw))
        (new,) = [e for e in entries if e["file"] == "n.json"]
        self.assertEqual([w["slots"] for w in data.winners(new["doc"]) if w["team"] == rn["team"]], [rn["slots"]])
        (timed,) = [e for e in entries if e["file"] == "t.json"]
        self.assertEqual([(w["rank"], w["team"], w["artifact"], w["damage"], w["ms"]) for w in data.winners(timed["doc"])],
                         [(1, [1, 2, 3, 4, 8], 30, 1, 90000), (2, [1, 2, 3, 4, 9], None, 900, 250000)])
        with self.assertRaises(KeyError):
            data.winners({}, 1)

    def test_match_helpers_on_a_store(self):
        import sqlite3
        from gamelab.web import data
        from tools import recheck
        self.two_teams("a.json")
        self.log_run(["--json", f"{self.lineup}/a.json"], self.tasks() + self.tasks(heroes=(1, 2, 3, 4, 6)))
        self.log_run(["--json", "C:\\x\\b.json"], self.tasks(art=(30, 4)))
        db = sqlite3.connect(f"{(self.hist / 'battles.db').as_uri()}?mode=ro", uri=True)
        self.addCleanup(db.close)
        self.assertEqual(data.runs_by_file(db), recheck.runs_by_file(db))
        runs = recheck.runs_by_file(db)
        for name, (run_id, _) in runs.items():
            self.assertEqual(data.template_artifact(db, run_id), recheck.template_artifact(db, run_id))
            tpl = recheck.template_artifact(db, run_id)
            for team, wins, slots, art in (
                    (HEROES, 2, None, None), ((1, 2, 3, 4, 6), 2, None, None), (HEROES, 1, None, None),
                    (HEROES, 2, [8, 10, 4, 5, 12], None), (HEROES, 2, None, 30), ((9, 9), 0, None, None)):
                w = {"order": list(team), "slots": slots, "artifact": art, "level": 4 if art else None, "wins": wins,
                     "damage": 215 if wins == 2 else 0}
                for seeds in ([7, 8], [7, 8, 9], [7]):
                    for stage in (None, 1, 2):
                        self.assertEqual(data.team_rows(db, run_id, w, seeds, tpl, stage),
                                         recheck.team_rows(db, run_id, w, seeds, tpl, stage), (name, team, seeds))


class AccountSite(WebData):
    """ENV-2 step 9: the site shows the saved results of the account its cache holds."""
    TABLE = {"acct1": 11, "acct2": 22}

    def tagged(self, name, uid, **kw):
        self.simple(name, **kw)
        path = self.lineup / name
        doc = json.loads(path.read_text(encoding="utf-8"))
        if uid is not None:
            doc["inputs"]["account"] = {"uid": uid, "state": "s"}
        path.write_text(json.dumps(doc), encoding="utf-8")

    def site_of(self, uid, unlabelled=None):
        s = Site(self.db, self.lineup, self.hist, self.recheck_dir, self.share, engine=CUR, pack=PACK,
                 uid=uid, unlabelled=unlabelled)
        self.addCleanup(s.close)
        return s

    def stages_of(self, site):
        return [e["file"] for e in site.stage(1)["entries"]]

    def test_a_result_with_no_account_counts_for_acct1_not_acct2(self):
        self.tagged("none.json", None)
        self.tagged("one.json", 11, wins=1)
        self.tagged("two.json", 22, wins=1)
        self.assertEqual(sorted(self.stages_of(self.site_of(11, 11))), ["none.json", "one.json"])
        self.assertEqual(sorted(self.stages_of(self.site_of(22, 11))), ["two.json"])

    def test_a_search_in_part_counts_for_its_account_and_a_damaged_one_for_nobody(self):
        for name, uid, played in (("less.json", 11, 25), ("more.json", 11, 50), ("other.json", 22, 55)):
            self.result(name, raw=json.dumps({"inputs": {"account": {"uid": uid}}, "stages": {}, "partial": {
                "9": {"searched": {"played": played, "of": 56}}}}))
        for i, bad in enumerate(([], {"9": None}, {"9": {"searched": {"played": "x", "of": 56}}},
                                 {"9": {"searched": {"played": float("inf"), "of": 56}}})):
            self.result(f"bad{i}.json", raw=json.dumps({"inputs": {}, "stages": {}, "partial": bad}))
        for uid, played in ((11, 50), (22, 55)):
            got = self.site_of(uid, 11).stage(9)
            self.assertEqual((got["status"], got["entries"], got["partial"]), ("none", [], {"played": played, "of": 56}))
        self.assertIsNone(self.site_of(11, 11).stage(8)["partial"])

    def test_no_filter_without_a_registry(self):
        self.tagged("none.json", None)
        self.tagged("two.json", 22, wins=1)
        self.assertEqual(sorted(self.stages_of(self.site())), ["none.json", "two.json"])

    def test_no_unlabelled_account_means_results_with_no_account_count_for_everyone(self):
        self.tagged("none.json", None)
        self.assertEqual(self.stages_of(self.site_of(22, None)), ["none.json"])

    def test_resolve_account_from_the_cache_name_and_the_registry(self):
        from unittest import mock
        from gamelab.web.data import resolve_account
        conf = {"acct1": {"unlabelled": True}}
        with mock.patch("gamelab.accounts.load", return_value=self.TABLE), \
                mock.patch("gamelab.accounts.settings", return_value=conf):
            self.assertEqual(resolve_account({"account_name": "acct2"}), ("acct2", 22, 11))
            self.assertEqual(resolve_account({}), ("acct1", 11, 11))      # no account_name: the unlabelled account
            self.assertEqual(resolve_account({"account_name": ""}), ("acct1", 11, 11))
        with mock.patch("gamelab.accounts.load", return_value={}):
            self.assertEqual(resolve_account({"account_name": "acct2"}), (None, None, None))

    def test_from_work_refuses_a_flat_layout_with_a_registry_naming_adopt(self):  # review fix 1
        from unittest import mock
        from gamelab.accounts import AccountError
        (Path(self._tmp.name) / "share" / "123").mkdir(parents=True)
        with mock.patch("gamelab.accounts.load", return_value=self.TABLE), \
                mock.patch("gamelab.accounts.settings", return_value={}), \
                mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": self._tmp.name}):
            with self.assertRaises(AccountError) as c:
                Site.from_work(self.db)
        self.assertIn("tools.accounts adopt", str(c.exception))
        with mock.patch("gamelab.accounts.load", return_value={}), \
                mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": self._tmp.name}):
            Site.from_work(self.db).close()  # no registry: no check

    def test_from_work_uses_the_per_account_share_folder(self):
        from unittest import mock
        store.set_meta(self.db, account_name="acct2")
        with mock.patch("gamelab.accounts.load", return_value=self.TABLE), \
                mock.patch("gamelab.accounts.settings", return_value={}), \
                mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": self._tmp.name}):
            s = Site.from_work(self.db)
            self.addCleanup(s.close)
        self.assertEqual((s.name, s.uid), ("acct2", 22))
        self.assertEqual(s.share_dir.resolve(), (Path(self._tmp.name) / "share" / "acct2").resolve())


class Source(unittest.TestCase):
    def test_the_five_copies_have_the_same_source_as_their_originals(self):
        import inspect
        import re
        from gamelab.web import data
        from tools import recheck, stage_pngs
        pairs = [("saved_entries", recheck), ("runs_by_file", recheck), ("template_artifact", recheck),
                 ("team_rows", recheck), ("winners", stage_pngs), ("_take", stage_pngs)]  # _take: OPT-65, used by winners
        for name, mod in pairs:
            ours = inspect.getsource(getattr(data, name))
            theirs = inspect.getsource(getattr(mod, name))
            norm = lambda t: re.sub(r"\s+", " ", re.sub(r"\"\"\"[\s\S]*?\"\"\"|#.*", "", t)).strip()
            self.assertEqual(norm(ours), norm(theirs), name)


class PackHash(unittest.TestCase):
    def test_equals_lineup_pack_hash(self):
        import hashlib
        import os
        from unittest import mock
        from gamelab.web import data
        from tools import lineup
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": d}):
            self.assertEqual((data.pack_hash(), lineup.pack_hash()), ("", ""))
            (Path(d) / "igame").mkdir()
            (Path(d) / "igame" / "manifest.json").write_text("{}", encoding="utf-8")
            self.assertEqual(data.pack_hash(), lineup.pack_hash())
            self.assertEqual(data.pack_hash(), hashlib.sha256(b"{}").hexdigest()[:16])


if __name__ == "__main__":
    unittest.main()
