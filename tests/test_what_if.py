"""OPT-20: upgrade what-if specs, their config rules, the flip's candidates; hand-made rules and heroes (no game data)."""
import unittest

from tools import what_if as wi
from tools.what_if import Context, HeroRules, Rules, WhatIfError, apply, candidates, decode_gem, gem_id, parse_spec


class FakeHero:
    """A stand-in for msg.Hero: the fields the what-ifs read and write, with CopyFrom / SerializeToString."""
    FIELDS = ("tid", "epLevel", "exclusiveLevel", "exclusiveActivated", "quality", "awakenLevel", "masteryLevel")

    def __init__(self, tid=71, epLevel=100, exclusiveLevel=0, exclusiveActivated=False, quality=11, awakenLevel=0,
                 masteryLevel=0, gemIDs=()):
        self.tid, self.epLevel, self.exclusiveLevel, self.exclusiveActivated = tid, epLevel, exclusiveLevel, exclusiveActivated
        self.quality, self.awakenLevel, self.masteryLevel, self.gemIDs = quality, awakenLevel, masteryLevel, list(gemIDs)

    def CopyFrom(self, o):
        self.__dict__.update({**o.__dict__, "gemIDs": list(o.gemIDs)})

    def SerializeToString(self):
        return repr(sorted(self.__dict__.items())).encode()


MADE_UP = 977  # a made-up hero, for the sets of charms


def hero_rules(tid):
    gems = {gem_id(tid, p, q, 0) for p in (1, 2, 3) for q in (2, 4, 5, 6, 8, 9)}
    gems |= {gem_id(tid, p, q, s) for p in (1, 2, 3) for q in (10, 11, 12) for s in (1, 8)}  # series 99 is not here
    return HeroRules(17, 4, 29, frozenset(gems), tuple(gem_id(tid, p, q, 8) for q in (10, 11, 12) for p in (1, 2, 3)))


def make_rules(ep_max=3000):
    cost = [1001, 100000001, 10000, 29, 118, 600]
    forge = {4: {q: (f, False, cost) for q, f in ((2, 0), (4, 11), (5, 16), (6, 21), (8, 31), (9, 36), (10, 41),
                                                  (11, 51), (12, 56))}}
    return Rules({tid: hero_rules(tid) for tid in (71, MADE_UP)}, forge,
                 ep_cost=lambda n: [1001, 100000045, n] if n <= ep_max else None,
                 ex_cost=lambda h, n: [1, 900002, n] if n <= 29 else None, ep_max=ep_max)


CTX = Context(floor=40, knight_ep=100, balances={(1001, 100000045): 1000, (1, 900002): 5})
RULES = make_rules()


def run(spec, hero=None):
    tid, edits = parse_spec(spec)
    return apply(hero or FakeHero(tid), edits, RULES, CTX)


class Gems(unittest.TestCase):
    def test_id_round_trip(self):
        self.assertEqual(gem_id(71, 1, 12, 8), 71112088)
        self.assertEqual(gem_id(71, 1, 12, 0), 71112008)  # READ IN CODE: series 0 ends 008
        self.assertEqual(decode_gem(71112088), (71, 1, 12, 8))
        self.assertEqual(decode_gem(5016312088), (5016, 3, 12, 8))
        self.assertEqual(decode_gem(977309008), (977, 3, 9, 0))
        self.assertEqual(decode_gem(71110998)[3], 99)

    def test_gems_spec_builds_three_ids(self):
        h, ap = run("977:gems=12:8")
        self.assertEqual(h.gemIDs, [977112088, 977212088, 977312088])
        self.assertEqual(ap.gem_quality, 12)

    def test_per_position_and_none(self):
        h, _ = run("977:gems=12:8/12:8/10:1")
        self.assertEqual(h.gemIDs, [977112088, 977212088, 977310018])
        h, _ = run("977:gems=none", FakeHero(MADE_UP, gemIDs=[977109008]))
        self.assertEqual(h.gemIDs, [])

    def test_rejections(self):
        for spec, word in (("977:gems=12:99", "series 99"), ("977:gems=10", "needs a series"),
                           ("977:gems=12:3", "not an enabled Gem row"), ("977:gems=7", "not an enabled Gem row"),
                           ("977:gems=12:8/12:8", "three")):
            with self.assertRaises(WhatIfError, msg=spec) as e:
                run(spec)
            self.assertIn(word, str(e.exception))

    def test_series_zero_below_ten_and_unforgeable_is_a_warning(self):
        h, ap = run("977:gems=9")
        self.assertEqual(h.gemIDs[0], 977109008)
        self.assertEqual(ap.warnings, [])
        _, ap = run("977:gems=12:8")  # floor 40 < 56
        self.assertFalse(ap.forgeable)
        self.assertTrue(any("not forgeable" in w for w in ap.warnings))
        _, ap = apply(FakeHero(MADE_UP), parse_spec("977:gems=12:8")[1], RULES, Context(floor=60))
        self.assertTrue(ap.forgeable)
        self.assertEqual(ap.warnings, [])

    def test_gem_cost_is_one_forge_per_changed_position(self):
        _, ap = run("977:gems=9", FakeHero(MADE_UP, gemIDs=[977109008, 977209008, 977309008]))
        self.assertEqual(ap.cost, {})  # same gems: nothing to forge
        _, ap = run("977:gems=6", FakeHero(MADE_UP, gemIDs=[977109008, 977209008, 977309008]))
        self.assertEqual(ap.cost, {})  # a downgrade costs nothing
        _, ap = run("977:gems=8")
        self.assertEqual(ap.cost, {(1001, 100000001): 30000})
        self.assertTrue(any("CostGroup" in u for u in ap.unresolved))


    def test_every_full_set_and_no_other(self):
        hr = hero_rules(MADE_UP)
        below = [(q, 0) for q in (2, 4, 5, 6, 8, 9)]
        top = [(q, s) for q in (10, 11, 12) for s in (1, 8)]         # series 1 is not recommended, and listed
        self.assertEqual(wi.gem_sets(MADE_UP, hr), below + top)
        hr.gems = hr.gems - {gem_id(MADE_UP, 2, 12, 1)}              # one position is not enabled
        self.assertEqual(wi.gem_sets(MADE_UP, hr), below + top[:4] + [(12, 8)])


class Fields(unittest.TestCase):
    def test_ep_relative_absolute_and_gap_warning(self):
        h, ap = run("71:epLevel=+10")
        self.assertEqual(h.epLevel, 110)
        self.assertEqual(ap.warnings, [])  # 110 = Knight 100 + 10
        self.assertEqual(ap.cost, {(1001, 100000045): sum(range(101, 111))})
        h, ap = run("71:epLevel=111")
        self.assertEqual(h.epLevel, 111)
        self.assertTrue(any("Knight.epLv 100" in w for w in ap.warnings))
        _, ap = run("71:epLevel=50")  # a lower level is a downgrade: no cost, no gap warning
        self.assertEqual((ap.cost, ap.warnings), ({}, []))
        for spec in ("71:epLevel=3001", "71:epLevel=0"):
            with self.assertRaises(WhatIfError):
                run(spec)

    def test_exclusive_rules(self):
        h, ap = run("71:exclusiveActivated=1,exclusiveLevel=21")
        self.assertEqual((h.exclusiveActivated, h.exclusiveLevel), (True, 21))
        self.assertEqual(ap.cost, {(1, 900002): sum(range(0, 22))})  # the activation is the level-0 row (ASSUMED)
        for spec, word in (("71:exclusiveLevel=30", "no stat row"), ("71:exclusiveLevel=-1", "must be 0 to 29")):
            with self.assertRaises(WhatIfError) as e:
                run(spec)
            self.assertIn(word, str(e.exception))
        with self.assertRaises(WhatIfError) as e:
            run("71:exclusiveActivated=1", FakeHero(quality=10))
        self.assertIn("quality 11", str(e.exception))
        _, ap = run("71:exclusiveLevel=5")  # level without activation: read only when activated
        self.assertTrue(any("only when activated" in w for w in ap.warnings))

    def test_quality_awakening_mastery(self):
        h, _ = run("71:quality=13,awakenLevel=1,masteryLevel=3")
        self.assertEqual((h.quality, h.awakenLevel, h.masteryLevel), (13, 1, 3))
        for spec, hero, word in (("71:quality=18", None, "MaxQuality 17"), ("71:awakenLevel=1", None, "quality 13"),
                                 ("71:awakenLevel=3", FakeHero(quality=13), "0 to 2"),
                                 ("71:masteryLevel=1", FakeHero(quality=8), "quality 9"),
                                 ("71:masteryLevel=4", None, "0 to 3"), ("71:quality=0", None, "must be 1")):
            with self.assertRaises(WhatIfError, msg=spec) as e:
                run(spec, hero)
            self.assertIn(word, str(e.exception))
        _, ap = run("71:quality=12")
        self.assertIn("quality cost not resolved", ap.unresolved)

    def test_lowering_quality_below_a_unlock_is_rejected_on_the_final_state(self):
        with self.assertRaises(WhatIfError):
            run("71:quality=10", FakeHero(exclusiveActivated=True))

    def test_unknown_hero(self):
        with self.assertRaises(WhatIfError):
            apply(FakeHero(tid=999), [], RULES, CTX)

    def test_input_is_not_changed(self):
        h = FakeHero()
        run("71:epLevel=+10,gems=12:8", h)
        self.assertEqual((h.epLevel, h.gemIDs), (100, []))


class Specs(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_spec("71:epLevel=+10"), (71, [("epLevel", True, 10)]))
        self.assertEqual(parse_spec("71:epLevel=110"), (71, [("epLevel", False, 110)]))
        self.assertEqual(parse_spec("71:gems=12:8"), (71, [("gems", False, [(12, 8)])]))
        self.assertEqual(parse_spec("71:gems=none"), (71, [("gems", False, None)]))
        self.assertEqual(parse_spec("71:exclusiveActivated=1")[1], [("exclusiveActivated", False, True)])
        self.assertEqual(parse_spec("71:quality=13,awakenLevel=1,masteryLevel=3")[1],
                         [("quality", False, 13), ("awakenLevel", False, 1), ("masteryLevel", False, 3)])

    def test_syntax_errors(self):
        for bad in ("71", "71:", "x:epLevel=1", "71:level=5", "71:epLevel", "71:epLevel=a", "71:epLevel=1,epLevel=2",
                    "71:quality=+1", "71:exclusiveActivated=2", "71:gems=a:b"):
            with self.assertRaises(WhatIfError, msg=bad):
                parse_spec(bad)

    def test_canonical_text_is_order_free(self):
        self.assertEqual(wi.check_syntax(["71:epLevel=+10", "81:gems=none"]),
                         wi.check_syntax(["81:gems=none", "71:epLevel=+10"]))
        self.assertEqual(wi.spec_text(*parse_spec("71:gems=12:8,epLevel=+10")), "71:gems=12:8,epLevel=+10")

    def test_apply_specs_in_order_and_unknown_roster_hero(self):
        roster = {71: FakeHero(), 81: FakeHero(tid=81)}
        out = wi.apply_specs(roster, ["71:epLevel=+5", "71:epLevel=+5"], RULES, CTX)
        self.assertEqual(roster[71].epLevel, 110)
        self.assertEqual(len(out), 2)
        with self.assertRaises(WhatIfError):
            wi.apply_specs(roster, ["5:epLevel=+5"], RULES, CTX)


    def test_one_spec_per_hero(self):
        # sorted application would put awakenLevel before quality (and "+10" before "110"): rejected, not reordered
        for specs in (["71:quality=13", "71:awakenLevel=1"], ["71:epLevel=110", "71:epLevel=+10"]):
            with self.assertRaises(WhatIfError, msg=specs):
                wi.check_syntax(specs)
        self.assertEqual(wi.check_syntax(["71:quality=13,awakenLevel=1"]), ["71:quality=13,awakenLevel=1"])


class Costs(unittest.TestCase):
    def test_affordability_and_text(self):
        _, ap = run("71:epLevel=+2")
        self.assertTrue(wi.affordable(ap, CTX.balances))  # 101 + 102 = 203 of 1000
        _, ap = run("71:epLevel=+10")
        self.assertFalse(wi.affordable(ap, CTX.balances))
        self.assertIn("have 1,000", wi.cost_text(ap, CTX.balances))
        _, ap = run("71:quality=12")
        self.assertIsNone(wi.affordable(ap, CTX.balances))
        self.assertIn("not resolved", wi.cost_text(ap, CTX.balances))

    def test_gem_series_change_at_the_same_quality_is_not_free(self):
        hero = FakeHero(quality=13, gemIDs=[gem_id(71, p, 12, 1) for p in (1, 2, 3)])
        _, ap = apply(hero, parse_spec("71:gems=12:8")[1], RULES, Context(floor=60, balances=CTX.balances))
        self.assertIsNone(wi.affordable(ap, CTX.balances))
        self.assertIn("series change", wi.cost_text(ap, CTX.balances))

    def test_gems_in_another_list_order_are_no_change(self):
        ids = [gem_id(71, p, 9, 0) for p in (3, 1, 2)]
        _, ap = run("71:gems=9", FakeHero(quality=13, gemIDs=ids))
        self.assertEqual(ap.changes, [])
        self.assertEqual(ap.cost, {})

    def test_no_idol_tower_progress_is_floor_zero(self):
        class User:
            class idolTower:
                baseInfos = []

            class knight:
                epLv = 0
            currencies, items = [], []
        self.assertEqual(wi.account_context(User).floor, 0)

    def test_floor_of(self):
        self.assertEqual(wi.floor_of("ed.ConditionX.IdolTowerFinishedMaxFloor()>=36"), 36)
        self.assertEqual(wi.floor_of("true"), 0)
        self.assertIsNone(wi.floor_of("something else"))


class Candidates(unittest.TestCase):
    def labels(self, hero, down=False):
        return [l for l, _ in candidates(hero, RULES, down)]

    def test_counts_by_state(self):
        # q11, not activated, no gems, 100: ep 3 + EX activate + 6 levels + gems (q2..9 series 0: 6, q10-12 rec s8: 3)
        # + quality 12 + (no awaken/mastery at 11; mastery needs 9: yes) mastery 3
        got = self.labels(FakeHero(quality=11))
        self.assertEqual(len(got), 3 + 1 + 6 + 9 + 1 + 1)
        self.assertEqual(got[:3], ["epLevel +2", "epLevel +5", "epLevel +10"])
        self.assertIn("EX activate", got)
        self.assertIn("quality 12", got)

    def test_activated_ex_offers_only_higher_levels(self):
        got = self.labels(FakeHero(quality=11, exclusiveActivated=True, exclusiveLevel=12))
        self.assertEqual([l for l in got if l.startswith("EX")], ["EX level 15", "EX level 20", "EX level 25",
                                                                 "EX level 29"])

    def test_low_quality_has_no_ex(self):
        got = self.labels(FakeHero(quality=10))
        self.assertFalse([l for l in got if l.startswith("EX")])
        self.assertIn("quality 11", got)

    def test_quality_12_and_13(self):
        got = self.labels(FakeHero(quality=12))
        self.assertIn("quality 13", got)
        self.assertIn("quality 13 + awaken 1", got)
        got = self.labels(FakeHero(quality=13, awakenLevel=1, masteryLevel=3))
        self.assertEqual([l for l in got if "quality" in l or "awaken" in l], ["awaken 2"])
        self.assertNotIn("mastery 3", got)

    def test_gems_above_current_and_down(self):
        worn = [977109008, 977209008, 977309008]
        got = self.labels(FakeHero(MADE_UP, gemIDs=worn))
        self.assertEqual([l for l in got if l.startswith("gems")], ["gems q10 s8", "gems q11 s8", "gems q12 s8"])
        got = self.labels(FakeHero(MADE_UP, gemIDs=worn), down=True)
        self.assertIn("gems none", got)
        self.assertIn("gems q8 s0 (lower)", got)
        self.assertNotIn("gems none", self.labels(FakeHero(MADE_UP, gemIDs=worn)))
        self.assertNotIn("gems none", self.labels(FakeHero(MADE_UP), down=True))  # nothing worn: nothing to remove

    def test_every_candidate_applies_or_is_dropped_by_the_flip(self):
        for q in (11, 12, 13):
            for lbl, edits in candidates(FakeHero(quality=q), RULES, True):
                apply(FakeHero(quality=q), edits, RULES, CTX)  # none raises

    def test_ep_cap(self):
        rules = make_rules(ep_max=101)
        self.assertEqual([l for l, _ in candidates(FakeHero(), rules) if l.startswith("epLevel")], [])


class Options(unittest.TestCase):
    def test_what_if_is_a_result_option_and_survives_run_argv(self):
        import argparse
        from tools import lineup
        self.assertIn("what_if", lineup.RESULT_OPTIONS)
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)
        ns = ap.parse_args(["--what-if", "81:gems=none", "--what-if", "71:epLevel=+10"])
        argv = lineup.run_argv(ns)
        i = argv.index("--what-if")
        self.assertEqual([argv[i + 1], argv[i + 3]], ["71:epLevel=+10", "81:gems=none"])  # canonical order
        self.assertNotIn("--what-if", lineup.run_argv(ap.parse_args([])))


class FlipRun(unittest.TestCase):
    class Ex:
        def map(self, fn, tasks, chunksize=1):
            return [fn(t) for t in tasks]

    @staticmethod
    def play(task):
        tid, blob, (stage, group, rule, team, seed) = task
        # a made-up battle: damage grows with epLevel; wins when above 1000
        ep = 100 if blob is None else int(blob.split(b"'epLevel', ")[1].split(b")")[0])
        return stage, team, seed, 1 if ep >= 105 else 0, ep * 10 + seed

    def test_flip_ranks_by_wins_then_damage_and_is_deterministic(self):
        roster = {71: FakeHero(quality=11)}
        a = wi.flip(self.Ex(), self.play, 1, 2, 3, (71,), None, [7, 8], roster, RULES, CTX)
        b = wi.flip(self.Ex(), self.play, 1, 2, 3, (71,), None, [7, 8], roster, RULES, CTX)
        self.assertEqual(a, b)
        base, rows, battles = a
        self.assertEqual(base, (0, 2 * 1000 + 15))
        self.assertEqual(battles, 2 * (1 + len(candidates(roster[71], RULES))))
        self.assertEqual(rows[0]["change"], "epLevel +10")  # wins 2 of 2, highest damage
        self.assertEqual([r["wins"] for r in rows[:2]], [2, 2])
        self.assertEqual(sorted((-r["wins"], -r["damage"]) for r in rows)[0], (-2, -rows[0]["damage"]))


if __name__ == "__main__":
    unittest.main()
