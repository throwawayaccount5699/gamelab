"""tools.charms: the charm study of one Dream Realm team, on a fake scorer, hand-written config rules and made-up heroes
(no engine, no game data)."""
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from tests import test_modes
from tests.test_score_pool import Dying, InProcess
from tests.test_what_if import FakeHero
from tools import charms, modes, score_pool, what_if
from tools.what_if import HeroRules, Rules, gem_id

T0 = test_modes.T0
SETS = [(8, 0), (9, 0), (11, 1), (11, 8)]       # what a hero of these tests can wear, but for LACKS
LACKS = {3: (11, 8)}                             # hero 3 lacks this set
FIELDS = {1: {"free": tuple(range(1, 9)), "npc": (7,), "npc_squares": (13,), "limits": test_modes.NOLIM}}
GOLD, DUST, OWN_DUST = (1001, 5), (1, 60), (1, 61)
GROUPS = {90: [(*OWN_DUST, 1), (*DUST, 1)]}


def gems(tid, q, s=0):
    return [gem_id(tid, p, q, s) for p in (1, 2, 3)]


def rules_for(tids, **kw):
    heroes = {t: HeroRules(17, 4, 29, frozenset(g for s in SETS if LACKS.get(t) != s for g in gems(t, *s)), ()) for t in tids}
    forge = {4: {8: (31, False, [*GOLD, 10, 29, 90, 100]), 9: (36, True, [*DUST, 5]), 11: (51, True, [*GOLD, 10])}}
    return Rules(heroes, forge, **kw)


class FakeCharmScorer(charms.CharmScorer):
    """Damage: 1000 per hero, plus per hero wearing charms its id times the mean quality, plus 3 for series 8, plus
    seed modulo 5; `bonus` {hero: {quality: damage}} replaces a hero's part. The heroes are read from the roster of the
    battle, so a swap that is not carried shows. Fails on `none` ((hero, quality, seed)); raises Ctrl-C at `stop`."""
    PARTS = ("roster", "owned", "seeds", "fresh_offset")
    none, stop, bonus, offset, made = (), None, {}, 0, []

    def __init__(self, state, cfg, group, std, rule, heroes, seeds):
        self.roster, self.owned, self.seeds = state[2], state[3], tuple(seeds)
        self.templates = {1: {"subs": {}, "hero_slots": [1, 2, 3, 4, 5], "field": 1}}
        self.battles = self.failures = 0
        self.fresh_offset = type(self).offset if type(self).made else 0
        type(self).made.append(self)

    def _start_engine(self):
        pass

    def _battle(self, field, team, seed):
        cls = FakeCharmScorer
        if cls.stop is not None:
            cls.stop -= 1
            if cls.stop < 0:
                raise KeyboardInterrupt
        roster = {**self.roster, **dict(team[3])}
        damage = 1000 * len(team[0]) + seed % 5 + self.fresh_offset
        for h in team[0]:
            worn = [what_if.decode_gem(g) for g in dict(eval(roster[h].decode()))["gemIDs"]]
            q = worn[0][2] if worn else 0
            if any(h == a and q == b and seed == c for a, b, c in cls.none):
                return None
            damage += cls.bonus.get(h, {}).get(q, h * q + 3 * (bool(worn) and worn[0][3] == 8))
        return damage


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        self.out = str(self.dir / "r.json")
        for k, v in dict(none=(), stop=None, bonus={}, offset=0, made=[]).items():
            setattr(FakeCharmScorer, k, v)

    def team_file(self, heroes=(1, 2), squares=(1, 2), artifact=50, n=1):
        team = {"heroes": list(heroes), "artifact": artifact, **({"squares": list(squares)} if squares else {})}
        p = self.dir / "t.json"
        p.write_text(json.dumps({"teams": [team] * n}), encoding="utf-8")
        return str(p)

    def go(self, *argv, wear=None, hired=(), floor=40, bag=None, bad=(), battle=True, team=True, seeds=("--seeds", "2"),
           patches=(), template="th", login=T0 * 1000):
        """(exit code, stdout, stderr) of `--search charms`; `wear` {hero: charm ids}, `bag` the panel's charm ids,
        `bad` heroes whose state the rules reject."""
        heroes = [FakeHero(h, gemIDs=(wear or {}).get(h, ()), exclusiveLevel=99 if h in bad else 0) for h in range(1, 7)]
        for h in heroes:
            h.gs = 100 * h.tid
        user = N(heroes=heroes, voidRent=N(heroes=list(hired)), base=N(enterSeasonTs=T0),
                 idolTower=N(baseInfos=[N(maxFinishedFloor=floor)]), knight=N(epLv=100),
                 currencies=[N(type=GOLD[1], amount=1000)], items=[N(tid=DUST[1], amount=100), N(tid=OWN_DUST[1], amount=250)])
        acc = {"user": user, "user_dir": "x/cap", "user_ms": login, "name": None, "uid": 5, "note": "n"}
        gem_panel = N(heroGems=[N(gems=[N(id=g, amount=1) for g in bag])]) if bag is not None else None

        def reply(dirs, module, body, *a, **kw):
            if module == "gem":
                return (gem_panel, T0 * 1000, "x/cap") if gem_panel else None
            return test_modes._panel(level=2, rewards=(11, 12, 21, 22)), T0 * 1000, "x/cap"
        out, err = io.StringIO(), io.StringIO()
        ps = [mock.patch("gamelab.sim.host.available", return_value=True), mock.patch("gamelab.sim.host.pool"),
              mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"),
              mock.patch.object(modes.lineup, "need_hotupdate_pack"),
              mock.patch.object(modes.codec, "request_key", return_value=b""),
              mock.patch.object(modes, "newest_reply", side_effect=reply),
              mock.patch.object(modes, "default_state", return_value=[]),
              mock.patch.object(modes, "read_dream_config", return_value=(test_modes.DreamRealmCommand.BOSSES,
                                                                          test_modes.DreamRealmCommand.STD)),
              mock.patch.object(modes, "read_units", return_value={}),
              mock.patch.object(modes, "team_limits", return_value=test_modes.NOLIM),
              mock.patch.object(modes, "base_of", return_value=self.dir),
              mock.patch.object(modes.accounts.registry, "load", return_value={}),
              mock.patch.object(modes.accounts, "read_account", return_value=acc),
              mock.patch.object(modes.accounts, "expired_hires", return_value=list(hired)),
              mock.patch.object(modes.accounts, "ending_hires", return_value=[]),
              mock.patch.object(modes.accounts, "hire_days", return_value=7),
              mock.patch.object(modes, "default_rule", return_value=2),
              mock.patch.object(modes, "round_state", side_effect=lambda a: (
                  None, {}, {h.tid: h.SerializeToString() for h in a["user"].heroes}, {50: 1})),
              mock.patch.object(modes, "hunt_fields", return_value=FIELDS),
              mock.patch.object(modes, "dream_newest_battle",
                                return_value=(T0 * 1000, N(seed=1), N(rounds=[0]), None) if battle else None),
              mock.patch.object(modes, "recorded_team", side_effect=lambda o, k: test_modes.CLIMB_ROUND),
              mock.patch.object(modes.lineup, "sub_units", return_value=[]),
              mock.patch.object(modes.lineup, "pack_hash", return_value="pk"),
              mock.patch.object(modes.lineup, "template_hash", return_value=template),
              mock.patch("tools.history.engine_digest", return_value="dg"),
              mock.patch("tools.almanac.hero_names", return_value={1: "One"}),
              mock.patch.object(charms, "CharmScorer", FakeCharmScorer),
              mock.patch.object(charms, "read_groups", return_value=GROUPS),
              mock.patch.object(what_if, "load_rules", side_effect=lambda lua, tids: rules_for(tids)),
              contextlib.redirect_stderr(err), contextlib.redirect_stdout(out), *patches]
        argv = ["dream-realm", "cap", "--date", "2026-12-08", "--search", "charms", *seeds, "--workers", "1", *argv]
        if team is True:
            argv += ["--teams", self.team_file()]
        elif team:
            argv += ["--teams", team]
        with contextlib.ExitStack() as stack:
            for p in ps:
                stack.enter_context(p)
            try:
                code = modes.main(argv)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def study(self, *argv, code=0, **kw):
        got, text, err = self.go("--out", self.out, *argv, **kw)
        self.assertEqual(got, code, text + err)
        return json.loads(Path(self.out).read_text(encoding="utf-8")), text

    def refused(self, *argv, **kw):
        code, _, _ = self.go("--out", self.out, *argv, **kw)
        self.assertNotIn(code, (0, 2, 130))
        self.assertFalse(Path(self.out).exists())
        return str(code)


def rows(doc, kind, hero=None):
    return [v for v in doc["variants"] if v["kind"] == kind and (hero is None or str(hero) in v["sets"])]


class Study(Base):
    def test_the_variants_in_their_order_and_the_counts(self):
        doc, text = self.study()                                     # a team of two heroes without charms
        sets = [list(s) for s in SETS]
        self.assertEqual([(v["kind"], v["sets"]) for v in doc["variants"]],
                         [("hero", {"1": s}) for s in [*sets, "none"]] + [("hero", {"2": s}) for s in [*sets, "none"]]
                         + [("all", {"1": s, "2": s}) for s in [*sets, "none"]]
                         + [("best", {"1": [11, 8], "2": [11, 8]})])
        self.assertEqual([v["state"] for v in doc["variants"]].count("current"), 3)   # "none" for each and for all
        # 4 + 4 + 4 sets and the base on 2 seeds (the best together is the same battle as one of "all"), 4 fresh starts
        self.assertIn(f"charms: 13 variants played of 16, {13 * 2 + 4 * 2} battles, host failures 0; fresh starts equal "
                      "3 of 3; best single: +", text)
        self.assertRegex(text.splitlines()[-1], r"best single: \+1\.2%; all heroes: \+1\.9%; result: .*r\.json$")
        self.assertEqual(doc["base"]["damage"], [2000 + sd % 5 for sd in doc["inputs"]["seeds"]])
        one = rows(doc, "hero", 2)[3]
        self.assertEqual(one["damage"], [b + 2 * 11 + 3 for b in doc["base"]["damage"]])
        self.assertEqual((one["better"], one["mean"]), (2, sum(one["damage"]) / 2))
        self.assertAlmostEqual(one["change"], sum(one["damage"]) / sum(doc["base"]["damage"]) - 1)
        self.assertEqual(doc["fresh"], {"played": 3, "equal": 3, "base_equal": True})
        self.assertEqual(doc["inputs"], {
            "boss": 1003, "std_level": 501, "attribute_rule": 2, "team": {"heroes": [1, 2], "squares": [1, 2], "artifact": 50},
            "seeds": doc["inputs"]["seeds"], "fresh": 3, "engine_digest": "dg", "pack_hash": "pk", "template_hash": "th", "login_ms": T0 * 1000,
            "charm_panel_ms": None})

    def test_the_file_and_the_output_say_what_if_and_when(self):
        doc, text = self.study("--fresh", "0", bag=[])
        self.assertEqual((doc["kind"], doc["what_if"], doc["inputs"]["login_ms"], doc["inputs"]["charm_panel_ms"]),
                         ("what-if", "charms", T0 * 1000, T0 * 1000))
        self.assertIn("what if: this team, and nothing changed but its charms", text)
        self.assertIn(f"worn ones by the login of {modes.date_text(T0)} UTC", text)

    def test_the_default_seeds_and_the_default_file(self):
        code, text, err = self.go("--fresh", "0", seeds=())
        self.assertEqual(code, 0, text + err)
        (path,) = (self.dir / "studies").iterdir()
        self.assertRegex(path.name, r"^dream-realm-charms-1003-501-2026-12-08-[0-9a-f]{8}\.json$")
        self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["inputs"]["seeds"]), 8)
        self.assertIn("fresh starts equal 0 of 0", text)

    def test_other_inputs_are_another_file(self):
        for team in ({}, {"heroes": (1, 3)}, {"squares": (1, 4)}, {"artifact": 0}):
            FakeCharmScorer.made = []
            self.assertEqual(self.go("--fresh", "0", team=self.team_file(**team))[0], 0)
        for kw in ({"login": T0 * 1000 + 1}, {"seeds": ("--seeds", "3")}, {"template": "new"}, {"bag": []}, {}):
            FakeCharmScorer.made = []
            self.assertEqual(self.go("--fresh", "0", **kw)[0], 0)    # the last one again: the first file
        self.assertEqual(len(list((self.dir / "studies").iterdir())), 8)

    def test_a_file_of_other_inputs_is_never_written_over(self):
        self.study("--fresh", "0")
        kept = Path(self.out).read_bytes()
        FakeCharmScorer.made = []
        self.study("--fresh", "0")                                   # the same inputs: the same bytes
        self.assertEqual(Path(self.out).read_bytes(), kept)
        for want, kw in (("other inputs (seeds)", {"seeds": ("--seeds", "3")}), ("other inputs (charm_panel_ms)", {"bag": []}),
                         ("other inputs (template_hash)", {"template": "new"}),
                         ("other inputs (team)", {"team": (1, 3)})):
            FakeCharmScorer.made = []
            if "team" in kw:
                kw["team"] = self.team_file(kw["team"])
            code, _, _ = self.go("--out", self.out, "--fresh", "0", **kw)
            self.assertIn(want, str(code))
            self.assertEqual((Path(self.out).read_bytes(), [s.battles for s in FakeCharmScorer.made]), (kept, [0]))
        for text in ("{}", "[1]", "no json"):
            Path(self.out).write_text(text, encoding="utf-8")
            self.assertIn("is no charm study", str(self.go("--out", self.out)[0]))
            self.assertEqual(Path(self.out).read_text(encoding="utf-8"), text)

    def test_the_newest_own_battle_is_the_team_without_a_file(self):
        doc, text = self.study(team=None)
        self.assertEqual(doc["inputs"]["team"], {"heroes": [1, 2], "squares": [1, 2], "artifact": 50})
        self.assertIn("team: the newest own battle (", text)

    def test_a_set_worn_is_not_played(self):
        doc, text = self.study(wear={1: gems(1, 9)[::-1]})           # the list order does not matter
        by = {json.dumps(v["sets"]): v for v in doc["variants"]}
        now = by['{"1": [9, 0]}']
        self.assertEqual((now["state"], now["damage"], now["now"]), ("current", None, "worn"))
        self.assertEqual(by['{"1": "none"}']["state"], "played")
        self.assertEqual(by['{"1": [9, 0], "2": [9, 0]}']["state"], "played")          # hero 2 changes
        self.assertIn("One (1), wears q9 s0", text)
        self.assertIn("hero (2), wears none", text)

    def test_a_mixed_set_equals_no_variant(self):
        for ids in ([gem_id(1, 1, 9, 0), gem_id(1, 2, 8, 0), gem_id(1, 3, 9, 0)], gems(1, 9)[:2]):
            with self.subTest(ids=ids):
                doc, text = self.study(wear={1: ids})
                self.assertEqual(doc["worn"]["1"], {"set": "mixed", "gems": ids})
                self.assertEqual({v["state"] for v in rows(doc, "hero", 1)}, {"played"})

    def test_a_rejected_set_is_listed(self):
        doc, text = self.study(bad=(1,))                             # the rules refuse the hero's own state
        self.assertEqual({v["state"] for v in rows(doc, "hero", 1)}, {"rejected"})
        self.assertTrue(all(v["damage"] is None and "exclusiveLevel 99" in v["reason"] for v in rows(doc, "hero", 1)))
        self.assertEqual({v["state"] for v in rows(doc, "hero", 2)}, {"played", "current"})
        self.assertEqual((rows(doc, "all"), len(doc["skipped"])), ([], 5))
        self.assertIn("rejected: 1 exclusiveLevel 99", text)

    def test_a_host_failure_is_never_ranked(self):
        FakeCharmScorer.none = ((2, 11, 7),)                         # fails on the second seed only
        doc, text = self.study(seeds=("--seed", "5", "--seed", "7"))
        bad = [v for v in rows(doc, "hero", 2) if v["sets"]["2"][0] == 11]
        self.assertEqual([(v["damage"], v["mean"], v["change"], v["state"]) for v in bad], [(None, None, None, "failed")] * 2)
        self.assertEqual(rows(doc, "best")[0]["sets"], {"1": [11, 8], "2": [9, 0]})
        self.assertIn("host failures 4;", text)                      # two sets, alone and on all
        FakeCharmScorer.made, FakeCharmScorer.none = [], ((1, 0, 5),)
        Path(self.out).unlink()
        self.assertIn("the host fails on the team as it is", self.refused(seeds=("--seed", "5")))

    def test_a_set_that_one_hero_lacks_is_skipped_for_all_and_counted(self):
        doc, text = self.study(team=self.team_file((1, 3)))
        self.assertEqual(doc["skipped"], [{"set": "q11 s8", "lacks": [3]}])
        self.assertEqual([v["sets"]["1"] for v in rows(doc, "all")], [[8, 0], [9, 0], [11, 1], "none"])
        self.assertIn("sets that one hero lacks, not played on all: 1", text)

    def test_the_best_single_sets_break_ties_and_keep_what_nothing_beats(self):
        FakeCharmScorer.bonus = {1: {0: 0, 8: 50, 9: 50, 11: 50}, 2: {0: 9, 8: 9, 9: 9, 11: 1}}
        doc, _ = self.study()
        self.assertEqual(rows(doc, "best")[0]["sets"], {"1": [8, 0]})  # lower quality; hero 2 keeps what it wears
        FakeCharmScorer.made, FakeCharmScorer.bonus = [], {1: {0: 5, 11: 50}, 2: {0: 9, 8: 0, 9: 0, 11: 0}}
        doc, _ = self.study()
        self.assertEqual(rows(doc, "best")[0]["sets"], {"1": [11, 1]})  # then the lower series
        FakeCharmScorer.made, FakeCharmScorer.bonus = [], {h: {0: 9, 8: 0, 9: 0, 11: 0} for h in (1, 2)}
        doc, text = self.study()
        self.assertEqual((rows(doc, "best")[0]["sets"], rows(doc, "best")[0]["state"]), ({}, "current"))
        self.assertIn("no set the account can get now adds damage", text)

    def test_a_fresh_start_that_differs_exits_1(self):
        FakeCharmScorer.offset = 1                                   # every engine start after the first one
        doc, text = self.study("--fresh", "2", code=1)
        self.assertEqual(doc["fresh"], {"played": 2, "equal": 0, "base_equal": False})
        self.assertIn("fresh starts equal 0 of 2", text)
        self.assertIn("the base differs on a fresh engine start", text)

    def test_the_first_pool_is_closed_before_the_fresh_starts(self):
        seen, real = [], charms.fresh_starts

        def fresh(args, *a):
            seen.append((args.pool.executor, args.pool.on))
            return real(args, *a)
        with mock.patch.object(score_pool, "ProcessPoolExecutor", InProcess):
            self.study("--workers", "2", patches=[mock.patch.object(charms, "fresh_starts", fresh)])
        self.assertEqual(seen, [(None, False)])

    def test_a_battle_lost_twice_is_named_and_exits_1(self):
        plain, _ = self.study("--fresh", "1")
        for nth, times, lost in ((9, 1, 0), (9, 2, 1), (28, 2, 1)):   # a variant once, twice, and a fresh start
            with self.subTest(nth=nth, times=times):
                FakeCharmScorer.made = []
                Path(self.out).unlink()
                Dying.nth, Dying.times, Dying.key = nth, times, None
                with mock.patch.object(score_pool, "ProcessPoolExecutor", Dying):
                    doc, text = self.study("--fresh", "1", "--workers", "2", code=lost)
                self.assertEqual((Dying.times, len(doc["lost_battles"])), (0, lost))
                self.assertEqual("battles lost with their worker, twice: 1" in text, bool(lost))
                self.assertEqual(doc == plain, not lost)
                if lost:
                    d = doc["lost_battles"][0]
                    self.assertEqual({k: d[k] for k in ("field", "heroes", "squares", "artifact")},
                                     {"field": 1, "heroes": [1, 2], "squares": [1, 2], "artifact": 50})
                    # battle 9 is the first seed of hero 2's first set; 28 of the fresh start of the best variant
                    want = {9: ("hero", {"2": [8, 0]}, 0), 28: ("all", {"1": [11, 8], "2": [11, 8]}, 1)}[nth]
                    self.assertEqual((d["variant"], d["sets"], doc["inputs"]["seeds"].index(d["seed"])), want)
                    self.assertIn(f"lost battle: {want[0]} {want[1]}, seed {d['seed']}", text)

    def test_the_file_and_the_output_are_the_same_at_1_and_4_workers(self):
        got = []
        for workers in ("1", "4"):
            FakeCharmScorer.made = []
            Path(self.out).unlink(missing_ok=True)
            with mock.patch.object(score_pool, "ProcessPoolExecutor", InProcess):
                code, text, err = self.go("--out", self.out, "--workers", workers, team=self.team_file((1, 2, 3)))
            got.append((code, text, Path(self.out).read_bytes()))
            self.assertEqual("score ahead" in err, workers == "4")
        self.assertEqual(got[0][0], 0)
        self.assertEqual(got[0], got[1])

    def test_ctrl_c_writes_nothing(self):
        for after in (0, 3, 27):                                     # the base, a variant, a fresh start
            with self.subTest(after=after):
                FakeCharmScorer.made, FakeCharmScorer.stop = [], after
                code, _, err = self.go("--out", self.out)
                self.assertEqual(code, 130)
                self.assertIn("nothing written", err)
                self.assertFalse(Path(self.out).exists())


class NowTests(Base):
    """What the account can do with a set: floor 40, 1,000 gold, 100 dust and 250 dust of the job's own."""

    def now(self, **kw):
        doc, text = self.study("--fresh", "0", **kw)
        return {(tuple(v["sets"]), str(next(iter(v["sets"].values()), ""))): v for v in doc["variants"]}, text

    def test_each_word(self):
        got, text = self.now(wear={1: gems(1, 8)}, bag=gems(2, 8))
        one = {s: got[("1",), s] for s in ("[8, 0]", "[9, 0]", "[11, 1]")}
        self.assertEqual([one[s]["now"] for s in one], ["worn", "craft", "floor 51"])
        self.assertEqual([one[s]["forgeable"] for s in one], [True, True, False])
        self.assertEqual(got[("1",), "none"]["now"], "take off")
        self.assertEqual((one["[9, 0]"]["afford"], one["[9, 0]"]["cost"]), (True, "60:15"))
        self.assertEqual((got[("2",), "[8, 0]"]["now"], got[("2",), "[8, 0]"]["cost"]), ("equip", "-"))
        first = text[text.index("to equip or craft first"):].splitlines()
        self.assertRegex(first[2], r"^  hero \(2\) q9 s0 +0\.00B +\+0\.9% +2 of 2  craft +60:15$")
        self.assertIn("2 of 2", first[2])
        self.assertFalse([x for x in first[2:] if "q11" in x])
        self.assertIn("others by the charm panel of", text)

    def test_a_charm_before_and_a_cost_not_covered(self):
        got, text = self.now()                                       # no charms, no panel
        self.assertEqual(got[("1",), "[9, 0]"]["now"], "after q8")
        self.assertEqual((got[("1",), "[8, 0]"]["now"], got[("1",), "[8, 0]"]["cost"]), ("craft", "group 90:300, 5:30"))
        both = got[("1", "2"), "[8, 0]"]                             # 600 of a group that holds 350
        self.assertEqual((both["now"], both["afford"], both["cost"]), ("short", False, "group 90:600!, 5:60"))
        self.assertIn("a set shown as craft may be owned already", text)

    def test_a_series_needs_its_own_charm_before(self):
        rules = Rules({1: HeroRules(17, 4, 29, frozenset(), ())}, {4: {12: (56, True, [*GOLD, 1])}})
        ctx = what_if.Context(60, 100, {GOLD: 1000})
        ask = lambda owned: charms.availability([(1, gems(1, 12, 8))], set(owned), rules, ctx, {})["now"]
        self.assertEqual((ask(gems(1, 11, 1)), ask(gems(1, 11, 8)), ask(gems(1, 11, 0))), ("after q11", "craft", "craft"))
        self.assertEqual(ask(gems(1, 11, 8)[:2]), "after q11")       # position by position

    def test_what_the_config_does_not_say_is_unknown(self):
        ctx = what_if.Context(60, 100, {GOLD: 1000})
        for forge in ({}, {4: {8: (31, False, [29, 77, 5])}}, {4: {8: (None, False, [*GOLD, 1])}}):
            rules = Rules({1: HeroRules(17, 4, 29, frozenset(), ())}, forge)
            got = charms.availability([(1, gems(1, 8))], set(), rules, ctx, {})
            self.assertEqual((got["now"], got["afford"]), ("unknown", None), forge)

    def test_nothing_is_spent_twice(self):
        cost = {DUST: 60, (29, 90): 300}                             # 250 of its own dust, then 50 of the 100
        self.assertEqual(charms.pay(cost, {DUST: 100, OWN_DUST: 250}, GROUPS), {DUST: False, (29, 90): True})
        self.assertEqual(charms.pay(cost, {DUST: 110, OWN_DUST: 250}, GROUPS), {DUST: False, (29, 90): False})


class Refusals(Base):
    def test_a_team_that_cannot_be_played_is_refused_by_name(self):
        for want, kw in {"2 teams for 1 fields": {"team": self.team_file(n=2)}}.items():
            self.assertIn(want, self.refused(**kw))
        for want, team in (("the team has no squares", {"squares": None}), ("hero 99", {"heroes": (1, 99)}),
                           ("artifact 99", {"artifact": 99}), ("1 to 5 different heroes", {"heroes": (1, 1)})):
            with self.subTest(want):
                self.assertIn(want, self.refused(team=self.team_file(**team)))
        self.assertIn("hero 2 (field 1) is a hired hero whose hire has expired", self.refused(hired=(2,)))
        self.assertIn("hero 2 of the newest own battle is a hired hero", self.refused(hired=(2,), team=None))
        self.assertIn("no own Dream Realm battle", self.refused(team=None, battle=False))
        self.assertEqual(FakeCharmScorer.made, [])

    def usage(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as c:
            modes.main(["dream-realm", "cap", *argv])
        self.assertEqual(c.exception.code, 2)
        return err.getvalue()

    def test_usage_errors_name_the_option(self):
        for argv in (["--budget", "5"], ["--moves", "swap"], ["--bench", "3"], ["--artifacts", "50"], ["--order", "fixed"],
                     ["--validate", "2"], ["--examples", "2"], ["--examples-file", "x"]):
            self.assertIn(f"{argv[0]} is not used with --search charms", self.usage("--search", "charms", *argv))
        self.assertIn("--size: lineup options", self.usage("--search", "charms", "--", "--size", "4"))
        for team in ("share:2", "share:x", "examples"):
            self.assertIn(f"--teams {team}: --search charms takes a file", self.usage("--search", "charms", "--teams", team))
        inside = str(Path(modes.__file__).resolve().parent / "r.json")
        for argv, want in ((["--seeds", "0"], "--seeds must be 1 or more"), (["--seed", "1", "--seeds", "2"], "exclusive"),
                           (["--seed", "4", "--seed", "4"], "--seed given twice"), (["--fresh", "-1"], "--fresh must be 0"),
                           (["--workers", "0"], "--workers must be 1 or more"), (["--out", inside], "inside the source tree")):
            self.assertRegex(self.usage("--search", "charms", *argv), f"(?i){re.escape(want)}")
        for search in ("climb", "enumerate"):
            self.assertIn("--fresh goes with --search charms", self.usage("--search", search, "--fresh", "1"))


class Swap(unittest.TestCase):
    def test_the_swap_stands_for_one_battle_and_is_in_the_key(self):
        scorer = object.__new__(charms.CharmScorer)
        scorer.__dict__.update(templates={1: "tpl"}, std=5, group=6, rule=7, owned={50: 3})
        seen, w = [], {"roster": {1: b"old", 2: b"two"}}

        def play(task):
            seen.append((dict(w["roster"]), task))
            if task[4] == 9:
                raise ValueError("stacked")
            return 5, task[3], task[4], None if task[4] == 8 else 1, 77
        team = ((1, 2), (3, 4), 50, ((1, b"new"),))
        with mock.patch.object(modes.lineup, "_W", w), mock.patch.object(modes.lineup, "_play", play):
            self.assertEqual((scorer._battle(1, team, 4), scorer._battle(1, team, 8)), (77, None))
            with self.assertRaises(ValueError):
                scorer._battle(1, team, 9)
            self.assertEqual(w["roster"], {1: b"old", 2: b"two"})
            scorer._battle(1, (*team[:3], ()), 4)
        self.assertEqual([r[1] for r, _ in seen], [b"new", b"new", b"new", b"old"])
        self.assertEqual(seen[0][1], (5, 6, 7, (1, 2), 4, (50, 3), (3, 4)))
        self.assertNotEqual(scorer.key(1, team, 4), scorer.key(1, (*team[:3], ()), 4))


if __name__ == "__main__":
    unittest.main()
