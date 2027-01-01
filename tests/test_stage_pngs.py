"""tools.stage_pngs: the cache key and the winner selection on hand-made results (no game data)."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from gamelab import names, paths
from gamelab.langdb import build, parse, text_key
from tools import lineup, phase_buff, run_cost
from tools import stage_pngs as sp

OPTS = {"extra": 0, "seeds": 3, "ults": "backstage", "phase1_seeds": 1, "top": 20, "size": 5, "place": 3,
        "place_search": "all", "artifacts": None}


def key(**kw):
    a = dict(stage=1, opts=OPTS, buff=(98, 17), template_hash="t", digest="d", pack="p", code="c", pets=True,
             account={"uid": 5, "login_ms": 2, "state": "s"})
    a.update(kw)
    return sp.result_key(a["stage"], a["opts"], a["buff"], a["template_hash"], a["digest"], a["pack"], a["code"],
                         a["pets"], a["account"])


class Key(unittest.TestCase):
    def test_same_inputs_same_key(self):
        self.assertEqual(key(), key(opts=dict(reversed(list(OPTS.items())))))
        self.assertEqual(len(key()), 12)

    def test_each_input_changes_the_key(self):
        base = key()
        for kw in ({"stage": 2}, {"buff": (98, 18)}, {"buff": (97, 17)}, {"template_hash": "u"}, {"digest": "e"},
                   {"pack": "q"}, {"code": "d"}, {"pets": False}, {"buff": (None, None, "none")},
                   {"buff": (98, 17, "computed")}, {"opts": {**OPTS, "seeds": 4}}, {"opts": {**OPTS, "artifacts": "none"}},
                   {"account": {"uid": 6, "login_ms": 2, "state": "s"}},
                   {"account": {"uid": 5, "login_ms": 2, "state": "t"}},
                   {"account": {"uid": 5, "login_ms": 2, "state": "s", "parts": {"fairies": "same"}}}, {"opts": {**OPTS, "account": "template"}}):
            self.assertNotEqual(key(**kw), base, kw)

    def test_login_and_template_times_and_folders_are_not_in_the_key(self):
        """OPT-36: what the login holds is in the digest, the state and the parts; when and where it was read is not.
        The one pin that changes on purpose: login_ms used to change the key."""
        acc = {"uid": 5, "login_ms": 2, "login_capture": "a", "template_ms": 1, "template_capture": "b", "state": "s",
               "parts": {"fairies": "same"}}
        base = key(account=acc)
        for k, v in (("login_ms", 3), ("login_capture", "z"), ("template_ms", 9), ("template_capture", "y")):
            self.assertEqual(key(account={**acc, k: v}), base, k)
        self.assertEqual(key(account={"uid": 5, "state": "s", "parts": {"fairies": "same"}}), base)
        self.assertEqual(acc["login_ms"], 2)  # the input is not mutated
        self.assertEqual(len(acc), 7)
        self.assertEqual(key(account=None), key(account=None))
        self.assertEqual(sp.ACCOUNT_KEY_SKIP, ("login_ms", "login_capture", "template_ms", "template_capture"))

    def test_now_and_todays_date_share_a_key(self):
        """`buff_date` is no result option; the buff it resolves to is in the key, so `now` and today's date match."""
        self.assertNotIn("buff_date", lineup.RESULT_OPTIONS)
        cfg = {"season": 108, "phases": [{"phase": 2, "open": 0, "close": 10 ** 10, "lines": [9]}],
               "buffs": {2: [{"days": 1, "id": 98, "param": 17}]}}
        today = datetime(2026, 12, 3, 15, 0, tzinfo=timezone.utc)
        played = []
        for spec in (str(int(today.timestamp())), "2026-12-03"):
            b = phase_buff.phase_buff(cfg, phase_buff.parse_when(spec), 108)
            played.append((b.id, b.param))
        self.assertEqual(played[0], played[1])
        self.assertEqual(key(buff=played[0]), key(buff=played[1]))

    def test_what_if_is_rejected(self):  # the drawn cards replay the capture's roster, not the upgrade
        with self.assertRaises(SystemExit):
            sp.main(["8200901", "--what-if", "71:epLevel=+10"])
        self.assertIn("tools/what_if.py", sp.CODE_FILES)

    def test_code_digest_follows_the_bytes(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root / "gamelab" / "sim").mkdir(parents=True)
            (root / "tools").mkdir()
            for f in ("gamelab/sim/host.py", *sp.CODE_FILES):
                (root / f).write_text("a = 1\n", encoding="utf-8")
            d0 = sp.code_digest(root)
            self.assertEqual(d0, sp.code_digest(root))
            (root / "gamelab/sim/host.py").write_text("a = 2\n", encoding="utf-8")
            self.assertNotEqual(sp.code_digest(root), d0)
            (root / "gamelab/sim/host.py").write_text("a = 1\n", encoding="utf-8")
            (root / "tools/phase_buff.py").write_text("a = 3\n", encoding="utf-8")
            self.assertNotEqual(sp.code_digest(root), d0)

    def test_sync_folder_keeps_exactly_the_selection(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            for n in ("1-3of3-a.png", "2-2of3-b.png", "3-1of3-c.png"):
                (d / n).write_bytes(b"x")
            sp.sync_folder(d, "k1", {"1-3of3-a.png"})  # --min-wins dropped two
            self.assertEqual(sorted(p.name for p in d.glob("*.png")), ["1-3of3-a.png"])
            sp.sync_folder(d, "k2", set())  # the new key has no winners
            self.assertEqual(list(d.glob("*.png")), [])
            self.assertEqual(json.loads((d / "index.json").read_text(encoding="utf-8")), {"key": "k2", "files": []})


DOC = {
    "ranking": [{"team": [1, 2], "wins": 3, "seeds": 3, "damage": 30},
                {"team": [3, 4], "wins": 2, "seeds": 3, "damage": 90},
                {"team": [5, 6], "wins": 0, "seeds": 3, "damage": 99},
                {"team": [7, 8], "wins": 2, "seeds": 3, "damage": 10}],
    "placed": [{"team": [1, 2], "order": [2, 1], "wins": 3, "seeds": 3, "damage": 40, "orders": 2},
               {"team": [3, 4], "order": [4, 3], "wins": 3, "seeds": 3, "damage": 95, "orders": 2}],
    "artifacts": [{"order": [4, 3], "ranking": [{"artifact": 8005, "level": 23, "wins": 3, "seeds": 3, "damage": 100,
                                                  "host_errors": 0},
                                                 {"artifact": 8001, "level": 9, "wins": 1, "seeds": 3, "damage": 1,
                                                  "host_errors": 0}]}],
}


class Winners(unittest.TestCase):
    def test_losers_dropped_best_first_with_placed_order_and_artifact(self):
        w = sp.winners(DOC)
        self.assertEqual([(x["rank"], x["order"], x["artifact"], x["wins"], x["damage"]) for x in w],
                         [(1, [4, 3], 8005, 3, 100), (2, [2, 1], None, 3, 40), (3, [7, 8], None, 2, 10)])
        self.assertEqual([sp.png_name(x) for x in w], ["1-3of3-4-3.png", "2-3of3-2-1.png", "3-2of3-7-8.png"])

    def test_min_wins_filters_on_the_drawn_score(self):
        # [3, 4] has 2 wins in the ranking but is drawn with artifact 8005 at 3
        self.assertEqual([x["team"] for x in sp.winners(DOC, 3)], [[3, 4], [1, 2]])
        self.assertEqual(sp.winners(DOC, 4), [])
        drawn = {tuple(x["team"]): x["wins"] for x in sp.winners(DOC, 1)}
        self.assertEqual(drawn, {(3, 4): 3, (1, 2): 3, (7, 8): 2})

    def test_placed_squares_are_carried_to_the_drawing(self):  # OPT-18
        doc = {"ranking": [{"team": [1, 2], "wins": 3, "seeds": 3, "damage": 30}, {"team": [5, 6], "wins": 3,
                                                                                    "seeds": 3, "damage": 20}],
               "placed": [{"team": [1, 2], "order": [1, 2], "slots": [9, 13], "wins": 3, "seeds": 3, "damage": 40}]}
        self.assertEqual([x["slots"] for x in sp.winners(doc)], [[9, 13], None])  # unplaced: the template's

    def test_an_unplaced_team_has_the_squares_and_pets_of_its_ranking_row(self):  # WEB-14
        pet, other = [{"tid": 5120, "slot": 7, "row": 2}], [{"tid": 5120, "slot": 3, "row": 1}]
        row = {"wins": 3, "seeds": 3, "damage": 30}
        doc = {"ranking": [{"team": [1, 2], **row, "slots": [8, 10, 7], "pets": pet},
                           {"team": [3, 4], **row, "slots": [8, 10], "pets": []},
                           {"team": [5, 6], **row, "slots": [8, 10, 7], "pets": pet},
                           {"team": [7, 8], **row}],  # ranked on its record's squares, and no placed row
               "placed": [{"team": [5, 6], "order": [6, 5], **row, "slots": [9, 13, 3], "pets": other}]}
        self.assertEqual([(x["order"], x["slots"], x.get("pets", "no key")) for x in sp.winners(doc)],
                         [([1, 2], [8, 10, 7], pet), ([3, 4], [8, 10], []), ([6, 5], [9, 13, 3], other),
                          ([7, 8], None, "no key")])
        del doc["placed"][0]["slots"], doc["placed"][0]["pets"]  # the placed row decides, whatever it lacks
        self.assertEqual([(x["slots"], "pets" in x) for x in sp.winners(doc) if x["order"] == [6, 5]], [(None, False)])

    def test_long_slots_with_the_pets_pass_through_unchanged(self):  # OPT-27
        long = [9, 13, 7, 5]  # two heroes, then the pet and its subordinate
        doc = {"ranking": [{"team": [1, 2], "wins": 3, "seeds": 3, "damage": 30}],
               "placed": [{"team": [1, 2], "order": [1, 2], "slots": long, "wins": 3, "seeds": 3, "damage": 40,
                           "pets": [{"tid": 5120, "slot": 7, "row": 2}, {"tid": 5078, "slot": 5, "row": 1}],
                           "pet_search": None}]}
        (w,) = sp.winners(doc)
        self.assertEqual(w["slots"], long)

    def test_losing_artifact_is_not_drawn(self):
        doc = {"ranking": [{"team": [1, 2], "wins": 3, "seeds": 3, "damage": 30}],
               "placed": [{"team": [1, 2], "order": [2, 1], "wins": 3, "seeds": 3, "damage": 40, "orders": 2}],
               "artifacts": [{"order": [2, 1], "ranking": [{"artifact": 8001, "level": 9, "wins": 1, "seeds": 3,
                                                            "damage": 99, "host_errors": 0}]}]}
        (w,) = sp.winners(doc)
        self.assertEqual((w["artifact"], w["wins"], w["damage"]), (None, 3, 40))
        self.assertEqual(sp.png_name(w), "1-3of3-2-1.png")
        self.assertEqual(sp.winners(doc, 4), [])


def trow(team, wins, damage, ms=None, seeds=3, **more):
    """A saved row; with `ms` it is one of a run that ranked by time (OPT-65)."""
    return {"team": list(team), "wins": wins, "seeds": seeds, "damage": damage, **({} if ms is None else {"ms": ms}),
            **more}


class TimedWinners(unittest.TestCase):
    """OPT-65 step 1.4: a file saved with `ms` ranks by wins, then less time, then damage; one without ranks as before."""

    def test_the_faster_of_two_teams_that_win_every_seed_is_first_with_less_damage(self):
        doc = {"ranking": [trow([1, 2], 3, 900, 240000), trow([3, 4], 3, 100, 90000), trow([5, 6], 2, 999, 1000)]}
        w = sp.winners(doc)
        self.assertEqual([(x["rank"], x["team"], x["wins"], x["damage"], x["ms"]) for x in w],
                         [(1, [3, 4], 3, 100, 90000), (2, [1, 2], 3, 900, 240000), (3, [5, 6], 2, 999, 1000)])
        self.assertEqual([sp.png_name(x) for x in w], ["1-3of3-3-4.png", "2-3of3-1-2.png", "3-2of3-5-6.png"])

    def test_more_wins_stay_ahead_of_any_time(self):
        doc = {"ranking": [trow([1, 2], 2, 1, 2000), trow([3, 4], 3, 1, 270000)]}
        self.assertEqual([x["team"] for x in sp.winners(doc)], [[3, 4], [1, 2]])

    def test_a_placed_row_replaces_its_ranking_row_and_brings_its_ms(self):
        doc = {"ranking": [trow([1, 2], 3, 30, 200000), trow([3, 4], 3, 50, 150000)],
               "placed": [trow([2, 1], 3, 10, 120000, order=[2, 1], slots=[9, 13])]}
        w = sp.winners(doc)
        self.assertEqual([(x["order"], x["slots"], x["wins"], x["damage"], x["ms"]) for x in w],
                         [([2, 1], [9, 13], 3, 10, 120000), ([3, 4], None, 3, 50, 150000)])

    def test_a_placed_row_without_ms_leaves_none_from_the_ranking_row(self):
        doc = {"ranking": [trow([1, 2], 3, 30, 200000)], "placed": [trow([1, 2], 3, 40, order=[2, 1])]}
        (w,) = sp.winners(doc)
        self.assertEqual((w["damage"], "ms" in w), (40, False))

    def test_an_artifact_row_replaces_only_when_its_key_is_greater(self):
        def doc(*arts):
            return {"ranking": [trow([1, 2], 3, 30, 200000)],
                    "placed": [trow([1, 2], 3, 40, 150000, order=[2, 1])],
                    "artifacts": [{"order": [2, 1], "ranking": [
                        {"artifact": a, "level": 5, "wins": wins, "seeds": 3, "damage": dmg, "ms": ms}
                        for a, wins, dmg, ms in arts]}]}

        def drawn(*arts):
            (w,) = sp.winners(doc(*arts))
            return w["artifact"], w["level"], w["wins"], w["damage"], w["ms"]
        template = (None, None, 3, 40, 150000)
        self.assertEqual(drawn((8001, 3, 5, 100000)), (8001, 5, 3, 5, 100000))    # faster, with less damage
        self.assertEqual(drawn((8001, 3, 999, 150001)), template)                 # slower, with more damage
        self.assertEqual(drawn((8001, 3, 40, 150000)), template)                  # an exact tie: the template's
        self.assertEqual(drawn((8001, 3, 41, 150000)), (8001, 5, 3, 41, 150000))  # the same time: more damage
        self.assertEqual(drawn((8001, 2, 999, 1000)), template)                   # fewer wins, whatever the time
        self.assertEqual(drawn((8001, 3, 5, 140000), (8002, 3, 1, 100000), (8003, 3, 9, 120000)),
                         (8002, 5, 3, 1, 100000))                                 # the fastest of several

    def test_an_empty_ranking_gives_no_winner(self):
        for doc in ({"ranking": []}, {"ranking": [], "placed": [trow([1, 2], 3, 40, 1000, order=[2, 1])]}):
            for mw in (0, 1):
                self.assertEqual(sp.winners(doc, mw), [])

    def test_min_wins_still_filters(self):
        doc = {"ranking": [trow([1, 2], 3, 30, 200000), trow([3, 4], 2, 90, 1000), trow([5, 6], 0, 99, 0)]}
        self.assertEqual([[x["team"] for x in sp.winners(doc, mw)] for mw in (0, 1, 3, 4)],
                         [[[1, 2], [3, 4], [5, 6]], [[1, 2], [3, 4]], [[1, 2]], []])

    def test_a_document_without_ms_has_no_ms_and_its_order_is_by_wins_then_damage(self):
        w = sp.winners(DOC)
        self.assertTrue(all("ms" not in x for x in w))
        self.assertEqual(set(w[0]), {"rank", "team", "order", "slots", "artifact", "level", "wins", "seeds", "damage"})
        self.assertEqual([(x["wins"], x["damage"]) for x in w], [(3, 100), (3, 40), (2, 10)])


class DrawTable(unittest.TestCase):
    """The table `_draw` prints, with every PNG already on disk under the file's key (nothing is played or drawn)."""

    def table(self, doc, key="k1", section="stages", saved_key=None, no_pictures=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        path = work / "result.json"
        path.write_text(json.dumps({"stages": {}, section: {"7": doc}}), encoding="utf-8")
        out_dir = self.out_dir = work / "share" / "7"
        out_dir.mkdir(parents=True)
        names = [sp.png_name(w) for w in sp.winners(doc)]
        for n in names:
            (out_dir / n).write_bytes(b"png")
        sp.sync_folder(out_dir, saved_key or key, set(names))
        args = mock.Mock(min_wins=1, seeds=3, rerun=False, no_pictures=no_pictures)
        ctx = {"caps": [], "account": None, "data": None, "tpl_hash": "t", "digest": "d", "name": None}
        info = {"stage": 7, "key": key, "path": path, "played": None, "line": None}
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(sp, "english_names", return_value=({}, {})), \
                mock.patch("tools.share_image.render", side_effect=AssertionError("nothing is drawn")), \
                contextlib.redirect_stdout(out):
            sp._draw(args, ctx, info, [])
        self.assertEqual(sorted(f.name for f in out_dir.glob("*.png")), sorted(names))
        return out.getvalue().splitlines()

    def test_secs_column_is_the_mean_of_a_won_battle(self):
        lines = self.table({"ranking": [trow([1, 2], 3, 6e9, 240000), trow([3, 4], 3, 3e9, 91500),
                                        trow([5, 6], 2, 9e9, 61000)]})
        self.assertEqual(lines[0], "stage 7: 3 winning teams (wins >= 1 of 3 seeds)")
        self.assertEqual(lines[1].split(), ["rank", "order", "artifact", "wins", "secs", "damage", "png"])
        cells = [ln.split() for ln in lines[2:]]
        self.assertEqual([(c[0], c[1] + c[2], c[4], c[5], c[6]) for c in cells],
                         [("1", "[3,4]", "3/3", "30.5", "1.0B"), ("2", "[1,2]", "3/3", "80.0", "2.0B"),
                          ("3", "[5,6]", "2/3", "30.5", "3.0B")])
        self.assertTrue(all(c[-1] == "[kept]" and c[-2].endswith(f"{c[0]}-{c[4].replace('/', 'of')}-"
                                                                 f"{c[1][1]}-{c[2][0]}.png") for c in cells))

    def test_on_luajit_the_teams_are_listed_and_no_picture_is_drawn_or_removed(self):
        from gamelab import luajit
        with mock.patch.object(luajit, "stamp", return_value={"engine": "luajit x"}):
            lines = self.table({"ranking": [trow([1, 2], 3, 6e9)]}, saved_key="stock")
        self.assertIn(luajit.UNCONFIRMED, lines[0])
        self.assertTrue(lines[-1].endswith("[not drawn]"), lines)

    def test_without_pictures_the_teams_are_listed_and_the_next_run_still_draws_them(self):
        """The folder holds the pictures of an older key: they and their index stay, so that the same command draws later."""
        doc = {"ranking": [trow([1, 2], 3, 6e9)]}
        lines = self.table(doc, saved_key="older", no_pictures=True)
        self.assertTrue(lines[-1].endswith("[not drawn]"), lines)
        self.assertEqual(json.loads((self.out_dir / "index.json").read_text(encoding="utf-8"))["key"], "older")
        with self.assertRaisesRegex(AssertionError, "nothing is drawn"), \
                mock.patch.object(lineup, "history_run", return_value=None):
            self.table(doc, saved_key="older")

    def test_a_stage_played_in_part_is_never_said_to_have_no_winner(self):
        part = {"searched": {"played": 20, "of": 56, "order": "speed ab", "budget": 20, "audit": False}}
        said = "stage 7: 20 of 56 teams played (order speed ab, no audit): a better team may be among the others"
        lines = self.table({"ranking": [trow([1, 2], 0, 6e9)], **part}, section="partial")
        self.assertEqual(lines[0], said)
        self.assertIn("not found in 20 of 56 teams", lines[1])
        self.assertNotIn("no team wins", "".join(lines))
        lines = self.table({"ranking": [trow([1, 2], 2, 6e9)], **part}, section="partial")  # wins some seeds, not all
        self.assertEqual(lines[0], said)
        self.assertIn("1 winning teams", lines[1])

    def test_a_winner_of_a_stage_played_in_part_is_never_shown_as_the_best_of_all(self):
        doc = {"ranking": [trow([1, 2], 3, 6e9)]}
        for played, audit in ((20, False), (56, True), (56, False)):
            with self.subTest(played=played, audit=audit):
                lines = self.table({**doc, "searched": {"played": played, "of": 56, "order": "speed ab", "budget": 20, "audit": audit}})
                self.assertEqual("20 of 56 teams played (order speed ab, no audit)" in lines[0], played == 20)
                self.assertEqual(any("teams played" in x for x in lines), played == 20)

    def test_secs_is_blank_for_a_file_saved_without_the_time(self):
        lines = self.table({"ranking": [trow([1, 2], 3, 6e9), trow([3, 4], 3, 3e9)]})
        head = lines[1]
        at = head.index("secs")
        for ln in lines[2:]:
            self.assertEqual(ln[at - 2:at + 4].strip(), "")
            self.assertEqual(len(ln.split()), 8)  # rank, two order cells, artifact, wins, damage, png, note
        self.assertEqual([ln.split()[1] + ln.split()[2] for ln in lines[2:]], ["[1,2]", "[3,4]"])  # by damage, as before


def fake_infos(tmp, saved):
    out = []
    for i, sv in enumerate(saved):
        path = Path(tmp) / f"lineup/{100 + i}-k.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"stages": {str(100 + i): {"ranking": []}}}), encoding="utf-8")
        if not sv:
            path.unlink()
        out.append({"stage": 100 + i, "buff_text": "none", "played": (None, None, "none"), "line": 1, "key": "k",
                    "path": path, "saved": sv})
    return out


PLAN = {"seconds": {"total": (60.0, 300.0)}, "counts": {}, "lines": []}


def run_main(argv, infos, tmp, on_plan=PLAN):
    """stage_pngs.main on synthetic stages: the context, the first pass and tools.lineup.main are replaced."""
    calls = []

    def fake_lineup(a, on_plan_cb=None, **kw):
        calls.append(a)
        if on_plan_cb is None:
            on_plan_cb = kw.get("on_plan")
        if on_plan_cb:  # lineup.main prints its plan, then hands it over, before playing
            on_plan_cb(on_plan)
        if "--plan" not in a and "--json" in a:
            Path(a[a.index("--json") + 1]).write_text(json.dumps({"stages": {a[a.index("--stage") + 1]: {
                "ranking": []}}}), encoding="utf-8")
        return 0

    out = io.StringIO()
    env = {"GAMELAB_WORK_DIR": str(tmp), "GAMELAB_KEEP_AWAKE": "0", "GAMELAB_PROGRESS_SECS": "0"}
    with mock.patch.dict(os.environ, env), mock.patch.object(sp, "_context", return_value={"caps": [], "data": None, "account": None, "tpl_hash": "", "digest": ""}), \
            mock.patch.object(sp, "stage_infos", return_value=infos), mock.patch.object(lineup, "main", fake_lineup), \
            contextlib.redirect_stdout(out):
        rc = sp.main(argv)
    return rc, out.getvalue(), calls


class StageSet(unittest.TestCase):
    def test_all_saved_no_search_no_estimate(self):
        with tempfile.TemporaryDirectory() as t:
            rc, out, calls = run_main(["1", "2"], fake_infos(t, [True, True]), t)
        self.assertEqual(rc, 0)
        self.assertIn("2 stages: 2 saved, 0 to search", out)
        self.assertEqual(calls, [])
        self.assertNotIn("to search:", out.replace("0 to search", ""))
        self.assertNotIn("finish", out)

    def test_one_stage(self):
        with tempfile.TemporaryDirectory() as t:
            rc, out, calls = run_main(["1"], fake_infos(t, [False]), t)
        self.assertIn("1 stages: 0 saved, 1 to search", out)
        self.assertEqual(len(calls), 1)  # one lineup.main: its own plan feeds the totals
        self.assertNotIn("--plan", calls[0])
        self.assertIn("all 1 stages to search: 1m 00s to 5m 00s", out)
        self.assertIn("1 of 1 searched", out)
        self.assertIn("finish", out)

    def test_plan_stops_before_any_search_or_write(self):
        with tempfile.TemporaryDirectory() as t:
            infos = fake_infos(t, [True, False, False])
            before = sorted(p.name for p in Path(t).rglob("*"))
            rc, out, calls = run_main(["1", "2", "3", "--plan"], infos, t)
            after = sorted(p.name for p in Path(t).rglob("*"))
        self.assertEqual((rc, before, len(calls)), (0, after, 1))
        self.assertIn("3 stages: 1 saved, 2 to search", out)
        self.assertIn("all 2 stages to search: 2m 00s to 10m 00s", out)
        self.assertNotIn("searching teams", out)

    def test_workers_resolved_once_and_passed_on(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"GAMELAB_WORKERS": "3"}):
            rc, out, calls = run_main(["1"], fake_infos(t, [False]), t)
        for c in calls:
            self.assertEqual(c[c.index("--workers") + 1], "3")

    def test_what_if_still_refused(self):
        with self.assertRaises(SystemExit):
            sp.main(["8200901", "--what-if", "71:epLevel=+10", "--plan"])


class EarlyStop(unittest.TestCase):
    """OPT-80: the first 200 teams in the order `speed` are the default; `--search-order speed` alone plays every team.
    `stage_infos` and the keys are real; the game, the account and `lineup.main` are replaced."""
    SHORT = ["--search-order", "speed", "--search-budget", "200"]
    FULL = ["--search-order", "speed"]

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        (self.dir / "history").mkdir()
        (self.dir / "lineup").mkdir()
        self.store = self.dir / "history" / "battles.db"
        self.store.touch()
        self.searched = []
        ctx = {"caps": [], "data": None, "account": None, "tpl_hash": "", "digest": "", "pack": "p", "code": "", "tpl_daily": None}
        env = {"GAMELAB_WORK_DIR": str(self.dir), "GAMELAB_HISTORY_DIR": str(self.store.parent), "GAMELAB_KEEP_AWAKE": "0",
               "GAMELAB_PROGRESS_SECS": "0"}
        for p in (mock.patch.dict(os.environ, env), mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"),
                  mock.patch.object(phase_buff, "resolve", return_value=("none", None, "none", None)),
                  mock.patch.object(phase_buff, "played", return_value=(None, None, "none")),
                  mock.patch.object(lineup, "stage_rows", side_effect=lambda ids, lua: {s: (1, 2, 1, "t") for s in ids}),
                  mock.patch.object(lineup, "use_camp_pet", return_value=True),
                  mock.patch.object(sp, "_context", lambda args: {**ctx, "opts": sp._opts(args)}),
                  mock.patch.object(lineup, "main", self.lineup_main)):
            p.start()
            self.addCleanup(p.stop)

    def lineup_main(self, argv, on_plan=None):
        """Saves what it was asked for, so that a later run has a file to find."""
        given = [x for o in ("--search-order", "--search-budget", "--search-further") if o in argv for x in (o, argv[argv.index(o) + 1])]
        self.searched.append(given)
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps({"stages": {"1": {"ranking": [], "asked": given}}}), encoding="utf-8")

    def go(self, *argv):
        """(the order and budget options of the searches that were started, the output)."""
        self.searched.clear()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(sp.main(["1", *argv]), 0)
        return list(self.searched), out.getvalue()

    def old_full(self):
        """A full result as a run without options saved it before the early stop was the default."""
        self.store.unlink()
        self.assertEqual(self.go()[0], [[]])
        self.store.touch()

    def test_without_options_the_search_stops_early(self):
        self.assertEqual(self.go()[0], [self.SHORT])
        self.assertEqual(self.go(*self.SHORT)[0], [])  # the same search

    def test_an_order_alone_is_the_full_search_and_the_help_says_so(self):
        self.assertEqual(self.go(*self.FULL)[0], [self.FULL])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            sp.main(["--help"])
        self.assertIn("--search-order speed without --search-budget plays every team", " ".join(out.getvalue().split()))

    def test_without_a_history_store_the_search_is_the_full_one_and_one_line_says_so(self):
        for change in (self.store.unlink, lambda: (self.store.touch(), (self.store.parent / "SPOOL_ONLY").touch())):  # the PC's old copy
            change()
            searched, out = self.go("--rerun")
            self.assertEqual(searched, [[]])
            self.assertEqual(out.count("every team is played"), 1)

    def test_a_saved_full_result_is_not_searched_again(self):
        self.old_full()
        for argv in ([], self.SHORT, self.FULL):
            searched, out = self.go(*argv)
            self.assertEqual(searched, [], argv)
            self.assertIn("1 stages: 1 saved, 0 to search", out)
        old = {p: p.read_bytes() for p in (self.dir / "lineup").iterdir()}
        self.assertEqual(self.go("--rerun")[0], [self.SHORT])
        self.assertEqual({p: p.read_bytes() for p in old}, old)  # a part never replaces a full result
        self.assertEqual(self.go("--seeds", "4")[0], [self.SHORT])  # other inputs

    def test_a_full_result_goes_before_a_part_unless_the_part_is_asked_for(self):
        part = f"{self.SHORT[3]}"
        for full in (lambda: self.go(*self.FULL), self.old_full):
            with self.subTest(old=full == self.old_full):
                for f in (self.dir / "lineup").iterdir():
                    f.unlink()
                full()
                old, = (self.dir / "lineup").iterdir()
                self.go("--rerun")
                new, = set((self.dir / "lineup").iterdir()) - {old}
                self.assertIn(part, new.read_text(encoding="utf-8"))
                for argv, path in (([], old), (self.FULL, old), (self.SHORT, new)):
                    searched, out = self.go(*argv)
                    self.assertEqual(searched, [])
                    self.assertIn(f"results reused from {path}", out)

    def test_a_named_pool_is_searched_in_full(self):
        self.assertEqual(self.go("--pool", "1,2,3,4,5,6,7")[0], [[]])
        self.assertEqual(self.go("--pool", "1,2,3,4,5,6,7", "--rerun", *self.SHORT)[0], [self.SHORT])

    def test_the_full_search_of_today_is_used_by_the_default_too(self):
        self.go(*self.FULL)
        self.assertEqual(self.go()[0], [])

    def test_a_saved_part_is_no_full_search(self):
        self.go()
        self.assertEqual(self.go(*self.FULL)[0], [self.FULL])
        self.store.unlink()
        self.assertEqual(self.go()[0], [[]])

    def test_a_climb_starts_no_search_over_a_saved_full_result_and_the_full_one_after_a_part(self):
        from tools import push
        args = push.build_parser().parse_args(["climb", "--acct", "acct1"])
        args.workers = 1
        self.assertIs(push.Searches(args, None).next(1), False)
        self.go()
        self.assertIs(push.Searches(args, None).next(1), True)
        for file in (self.dir / "lineup").iterdir():
            file.unlink()
        self.old_full()
        self.assertIsNone(push.Searches(args, None).next(1))

    def test_what_is_refused_or_given_stays_as_it_was(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            sp.main(["1", "--score", "damage"])
        self.assertIn("--score damage is for tools.lineup", err.getvalue())
        for given in (["--search-budget", "9"], ["--search-further", "off"], ["--search-order", "simple", "--search-budget", "9"]):
            self.assertEqual(self.go(*given)[0], [given])  # tools.lineup judges them, and refuses the first two


class English(unittest.TestCase):
    """WEB-1 step 3: English in the lines the tool prints, with invented names and a synthetic table."""

    W = {"order": [1, 2, 3], "artifact": 9}

    def test_names_line(self):
        self.assertEqual(sp.names_line(self.W, {"1": "Quuxa", "3": "Zed"}, {"9": "Blade"}),
                         "order: Quuxa, 2, Zed; artifact: Blade")  # a tid with no name prints its id
        self.assertEqual(sp.names_line(self.W, {"1": "Quuxa"}, {}), "order: Quuxa, 2, 3; artifact: 9")
        self.assertEqual(sp.names_line({"order": [1], "artifact": None}, {"1": "Quuxa"}, {}), "order: Quuxa")
        self.assertIsNone(sp.names_line(self.W, {}, {}))

    def table_in(self, tmp):
        from gamelab import names
        from gamelab.langdb import build, text_key
        f = Path(tmp) / names.LANG_FILE
        f.parent.mkdir(parents=True)
        f.write_bytes(build([(text_key("甲"), "Quuxa")]))

    def fake(self, calls):
        def fake_lineup(a, on_plan=None, **kw):
            print("artifact 甲 lv 5\rprogress 1\rprogress 2\n", end="")
            if on_plan:
                print("plan line 甲")
                on_plan(PLAN)
            calls.append(a)
            if "--json" in a:
                Path(a[a.index("--json") + 1]).write_text(json.dumps({"stages": {a[a.index("--stage") + 1]: {
                    "ranking": []}}}), encoding="utf-8")
            return 0
        return fake_lineup

    def run_with(self, tmp, argv):
        out, calls = io.StringIO(), []
        env = {"GAMELAB_WORK_DIR": str(tmp), "GAMELAB_KEEP_AWAKE": "0", "GAMELAB_PROGRESS_SECS": "0"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sp, "_context", return_value={
                "caps": [], "data": None, "account": None, "tpl_hash": "", "digest": ""}), \
                mock.patch.object(sp, "stage_infos", return_value=fake_infos(tmp, [False])), \
                mock.patch.object(lineup, "main", self.fake(calls)), contextlib.redirect_stdout(out):
            sp.main(argv)
        return out.getvalue(), calls

    def test_no_table_output_as_today_plus_a_note(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(sp, "english_text", return_value=None):
            out, calls = self.run_with(t, ["1"])
        self.assertIn("names: no language table at", out)
        self.assertIn("artifact 甲 lv 5", out)
        self.assertEqual(len(calls), 1)

    def test_lineup_output_filtered_cr_and_plan_callback_kept(self):
        with tempfile.TemporaryDirectory() as t:
            self.table_in(t)
            out, calls = self.run_with(t, ["1"])
        self.assertNotIn("names: no language table", out)
        self.assertIn("artifact Quuxa lv 5\rprogress 1\rprogress 2\n", out)  # \r lines pass unchanged
        self.assertIn("plan line Quuxa", out)
        self.assertIn("all 1 stages to search: 1m 00s to 5m 00s", out)  # on_plan still prints
        self.assertEqual(len(calls), 1)

    def test_plan_only_goes_through_the_filter_too(self):
        with tempfile.TemporaryDirectory() as t:
            self.table_in(t)
            out, calls = self.run_with(t, ["1", "--plan"])
        self.assertIn("plan line Quuxa", out)

    def test_filter_leaves_stdout_restored(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with sp.english(names.Text(parse(build([(text_key("甲"), "Quuxa")])))):
                self.assertIsNot(sys.stdout, out)
                print("a 甲")
                print("b", end="")
            self.assertIs(sys.stdout, out)  # restored
        self.assertEqual(out.getvalue(), "a Quuxa\nb")


class RealStages(unittest.TestCase):
    def setUp(self):  # the work folder the tool itself would use: the hot-update one when GAMELAB_WORK_DIR is unset
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        if not os.environ.get("GAMELAB_WORK_DIR"):
            hot = paths.hotupdate_work_dir()
            if hot.is_dir():
                os.environ["GAMELAB_WORK_DIR"] = str(hot)
        from gamelab import accounts as registry
        try:
            table = registry.load()
        except registry.AccountError:
            table = {}
        # the real work folder keeps the one-account layout until `tools.accounts adopt`: these tests are about keys
        patch = mock.patch.object(registry, "require_adopted")
        patch.start()
        self.addCleanup(patch.stop)
        self.table = table  # several accounts need a choice (ENV-2): take the first registered one
        self.acct = ["--acct", sorted(table)[0]] if table else []

    def stages(self):
        d = paths.work_dir("lineup")
        if not d.is_dir():
            self.skipTest("no lineup folder in the work folder")
        ids = sorted({int(m.group(1)) for f in d.glob("*.json") if (m := re.match(r"(\d+)-", f.name))})
        if len(ids) < 20:
            self.skipTest("fewer than 20 stages saved in the work folder")
        return ids[:24]

    def test_shared_runtime_keys_equal_per_stage_keys(self):
        from gamelab.sim import host
        if not host.available() or not paths.work_dir("captures").is_dir() and not os.environ.get("GAMELAB_WORK_DIR"):
            self.skipTest("no decoded pack or captures")
        stages = self.stages()
        seen = {}
        orig = sp.stage_infos

        def both(stage_ids, args, ctx, shared=True):
            seen["a"] = orig(stage_ids, args, ctx, True)
            seen["b"] = orig(stage_ids, args, ctx, False)
            raise SystemExit(0)

        with mock.patch.object(sp, "stage_infos", both), contextlib.redirect_stdout(io.StringIO()):
            try:
                sp.main([*map(str, stages), "--plan", "--buff-date", "2026-12-04", *self.acct])
            except SystemExit:
                pass
        if "a" not in seen:
            self.skipTest("the work folder has no captures to read the account from")
        eq = sum(a["key"] == b["key"] and a["path"] == b["path"] for a, b in zip(seen["a"], seen["b"]))
        print(f"{eq} of {len(stages)} keys equal")
        self.assertEqual((eq, len(seen["a"])), (len(stages), len(stages)))

    def test_rerun_counts_every_stage_as_to_search_real(self):
        from gamelab.sim import host
        if not host.available():
            self.skipTest("no decoded pack")
        stages = self.stages()
        outs = []
        for extra in ([], ["--rerun"]):
            out = io.StringIO()
            with mock.patch.object(lineup, "main"), contextlib.redirect_stdout(out):
                try:
                    sp.main([*map(str, stages), "--plan", "--buff-date", "2026-12-04", *extra, *self.acct])
                except SystemExit as e:
                    if e.code:
                        self.skipTest(str(e.code))
            outs.append(out.getvalue())
        print(re.findall(r"\d+ stages: .*", outs[1]))
        self.assertIn(f"{len(stages)} stages: 0 saved, {len(stages)} to search", outs[1])

    def test_unknown_stage_stops_before_any_search(self):
        from gamelab.sim import host
        if not host.available():
            self.skipTest("no decoded pack")
        stages = self.stages()
        search = mock.Mock()
        out = io.StringIO()
        with mock.patch.object(lineup, "main", search), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                sp.main([str(stages[0]), "999999999", "--buff-date", "2026-12-04", *self.acct])
        if "no captures" in str(cm.exception) or "login" in str(cm.exception):
            self.skipTest("no captures in the work folder")
        self.assertIn("999999999", str(cm.exception))
        search.assert_not_called()
        self.assertNotIn("searching teams", out.getvalue())


    def test_acct_and_uid_give_the_same_keys_and_children_get_the_uid(self):  # ENV-2 step 6
        from gamelab.sim import host
        if not host.available() or not self.table:
            self.skipTest("no decoded pack or no registered account")
        stages = self.stages()[:3]
        name = self.acct[1]
        uid = self.table[name]
        runs = []
        for flags in (["--acct", name], ["--uid", str(uid)]):
            seen, calls = {}, []
            orig = sp.stage_infos

            def grab(stage_ids, args, ctx, shared=True, orig=orig, seen=seen):
                seen["infos"] = orig(stage_ids, args, ctx, shared)
                seen["uid"] = args.uid
                seen["name"] = ctx["name"]
                return seen["infos"]
            with mock.patch.object(sp, "stage_infos", grab), mock.patch.object(lineup, "main", lambda *a, **k: calls.append(a)), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                try:
                    sp.main([*map(str, stages), "--plan", "--buff-date", "2026-12-04", *flags])
                except SystemExit as e:
                    if e.code:
                        self.skipTest(f"no captures of the account ({e.code})")
            runs.append(([i["key"] for i in seen["infos"]], seen["uid"], seen["name"], calls))
        self.assertEqual(runs[0][:3], runs[1][:3])  # the same keys, the one uid, the same name
        self.assertEqual(runs[0][1], uid)
        self.assertEqual(runs[0][2], name)
        for argv in (c[0] for c in runs[0][3]):
            self.assertEqual(argv[argv.index("--uid") + 1], str(uid))
        print(f"{len(runs[0][0])} keys equal by --acct and --uid")

    def test_plan_writes_nothing_with_acct(self):  # ENV-2 step 6
        from gamelab.sim import host
        if not host.available() or not self.table:
            self.skipTest("no decoded pack or no registered account")
        stages = self.stages()[:3]
        snap = lambda: sorted(str(p) for d in ("lineup", "share") if paths.work_dir(d).is_dir()
                              for p in paths.work_dir(d).rglob("*"))
        before = snap()
        with mock.patch.object(lineup, "main"), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                sp.main([*map(str, stages), "--plan", "--buff-date", "2026-12-04", *self.acct])
            except SystemExit as e:
                if e.code:
                    self.skipTest(f"no captures of the account ({e.code})")
        self.assertEqual(snap(), before)


class AccountChoice(unittest.TestCase):
    """ENV-2 step 6 on hand-made inputs: the account is chosen before any search."""

    flat = False

    def ctx(self, table, read):
        args = mock.Mock(captures=[Path("x")], account_from=["auto"], uid=None, acct=None, buff_date="2026-12-04",
                         seed_from="none")
        from gamelab import accounts as registry
        from gamelab.sim import host
        stack = contextlib.ExitStack()
        work = tempfile.mkdtemp()
        if self.flat:
            (Path(work) / "share" / "123").mkdir(parents=True)
        stack.enter_context(mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": work}))
        stack.enter_context(mock.patch.object(host, "available", return_value=True))
        stack.enter_context(mock.patch.object(host, "pool"))
        stack.enter_context(mock.patch("gamelab.server.codec.request_key"))
        stack.enter_context(mock.patch.object(lineup, "resolve_account_folders", return_value=["auto"]))
        stack.enter_context(mock.patch.object(sp.accounts, "read_account", side_effect=read))
        stack.enter_context(mock.patch.object(registry, "load", return_value=table))
        self.addCleanup(stack.close)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                sp._context(args)
        return cm.exception.code, err.getvalue()

    def test_two_accounts_and_no_choice_exit_2(self):
        from gamelab import accounts as registry

        def read(*a, **k):
            raise registry.AccountError("2 accounts found (acct1, acct2): choose one with --acct NAME")
        code, err = self.ctx({"acct1": 11, "acct2": 22}, read)
        self.assertEqual(code, 2)
        self.assertIn("acct1, acct2", err)

    def test_unregistered_uid_is_refused_when_a_registry_exists(self):
        read = lambda *a, **k: {"name": None, "note": "an unregistered account", "uid": 99, "data": None}
        code, err = self.ctx({"acct1": 11}, read)
        self.assertEqual(code, 2)
        self.assertIn("not registered", err)
        self.assertNotIn("99", err)

    def test_a_flat_layout_with_a_registry_is_refused_naming_adopt(self):  # review fix 1
        read = lambda *a, **k: {"name": "acct1", "note": "account acct1", "uid": 11, "data": object()}
        self.flat = True
        code, err = self.ctx({"acct1": 11}, read)
        self.assertEqual(code, 2)
        self.assertIn("tools.accounts adopt", err)
        self.assertNotIn("11", err.replace("tools.accounts", ""))
        self.assertIn("no stage.startBattleRound", str(self.ctx({}, lambda *a, **k: {
            "name": None, "note": "n", "uid": 99, "data": None})[0]))  # no registry: no check

    def test_no_registry_goes_on_as_today(self):
        read = lambda *a, **k: {"name": None, "note": "an unregistered account", "uid": 99, "data": None}
        code, err = self.ctx({}, read)
        self.assertIn("no stage.startBattleRound", str(code))  # past the account check
        self.assertNotIn("99", str(code))

    def test_uid_is_not_in_the_result_options(self):
        a = mock.Mock()
        for uid in (None, 5):
            a.uid = uid
        self.assertNotIn("uid", lineup.RESULT_OPTIONS)


if __name__ == "__main__":
    unittest.main()
