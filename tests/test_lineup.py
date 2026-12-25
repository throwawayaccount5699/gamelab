"""tools.lineup.hero_pool, best_orders and the artifact phase on hand-made inputs (no game data)."""
import unittest
from collections import Counter

from unittest import mock

from gamelab.sim.search_key import Score
from tools import lineup
from tools.lineup import (_rank, add_config_subs, artifact_candidates, best_artifacts, best_orders, default_slots, hero_pool,
                          plan_shape, slot_units, sub_tids, team_units, template_team, tpl_units, twin_heroes)


class HeroPool(unittest.TestCase):
    def test_record_heroes_owned_most_used_first(self):
        deployed = Counter({5: 3, 7: 9, 9: 3, 11: 1})  # 11 is not owned
        roster_gs = {5: 10, 7: 10, 9: 99, 1: 50, 2: 70}
        self.assertEqual(hero_pool(deployed, roster_gs, 0), [7, 5, 9])

    def test_extra_adds_strongest_others(self):
        deployed = Counter({5: 1})
        roster_gs = {5: 10, 1: 50, 2: 70, 3: 50}
        self.assertEqual(hero_pool(deployed, roster_gs, 2), [5, 2, 1])


class BestOrders(unittest.TestCase):
    """Rows as _battle returns them: (stage, order, seed, result, damage, ms); result 1 = win, None = host error."""

    def test_wins_then_damage_over_seeds(self):
        rows = [(1, (5, 7), 1, 0, 90, 0), (1, (5, 7), 2, 1, 50, 0),   # 1 win, 140
                (1, (7, 5), 1, 1, 10, 0), (1, (7, 5), 2, 1, 20, 0)]   # 2 wins, 30: more wins beat more damage
        self.assertEqual(best_orders(rows), {(1, frozenset((5, 7))): ((7, 5), Score(2, 0, 30), 2)})

    def test_tie_keeps_first_order_and_stages_apart(self):
        rows = [(1, (5, 7), 1, 1, 10, 500), (1, (7, 5), 1, 1, 10, 500), (2, (5, 7), 1, 0, 1, 500),
                (2, (7, 5), 1, 0, 2, 100)]
        best = best_orders(rows)
        self.assertEqual(best[(1, frozenset((5, 7)))], ((5, 7), Score(1, 500, 10), 2))
        self.assertEqual(best[(2, frozenset((5, 7)))], ((7, 5), Score(0, 0, 2), 2))  # no win: the time is not counted

    def test_equal_wins_the_faster_order_is_best_although_it_has_less_damage(self):  # OPT-65
        rows = [(1, (5, 7), 1, 1, 900, 60000), (1, (5, 7), 2, 1, 900, 60000),
                (1, (7, 5), 1, 1, 100, 40000), (1, (7, 5), 2, 1, 100, 40000),
                (1, (5, 7), 3, 0, 0, 1), (1, (7, 5), 3, 0, 0, 1)]
        self.assertEqual(best_orders(rows)[(1, frozenset((5, 7)))], ((7, 5), Score(2, 80000, 200), 2))

    def test_host_error_is_a_loss_with_no_damage_like_phase_2(self):
        rows = [(1, (5, 7), 1, 1, 99, 700), (1, (5, 7), 2, None, 0, 0), (1, (7, 5), 1, 0, 1, 300),
                (1, (7, 5), 2, 0, 1, 300)]
        self.assertEqual(best_orders(rows)[(1, frozenset((5, 7)))], ((5, 7), Score(1, 700, 99), 2))
        self.assertEqual(_rank(rows[:2]), [((5, 7), Score(1, 700, 99))])

    def test_phase_1_over_seeds_keeps_a_team_that_loses_only_the_first(self):
        # SIM-6: team A loses seed 1 (the capture's) badly and wins seeds 2-3; team B wins only seed 1.
        rows = [(1, ("A",), 1, 2, 5, 9), (1, ("A",), 2, 1, 50, 9), (1, ("A",), 3, 1, 50, 9),
                (1, ("B",), 1, 1, 40, 9), (1, ("B",), 2, 2, 9, 9), (1, ("B",), 3, 2, 9, 9)]
        self.assertEqual(_rank(r for r in rows if r[2] == 1)[0][0], ("B",))  # one seed: B first
        self.assertEqual([t for t, _ in _rank(rows)], [("A",), ("B",)])


class Rank(unittest.TestCase):
    """OPT-65: `_rank` over _battle rows (stage, team, seed, result, damage, ms)."""

    def test_equal_wins_the_faster_team_is_first_although_it_has_less_damage(self):
        rows = [(1, ("slow",), 1, 1, 900, 70000), (1, ("slow",), 2, 1, 900, 70000),
                (1, ("fast",), 1, 1, 100, 30000), (1, ("fast",), 2, 1, 100, 30100)]
        self.assertEqual(_rank(rows), [(("fast",), Score(2, 60100, 200)), (("slow",), Score(2, 140000, 1800))])

    def test_more_wins_beat_any_time(self):
        rows = [(1, ("fast",), 1, 1, 100, 1000), (1, ("fast",), 2, 0, 100, 1000),
                (1, ("slow",), 1, 1, 1, 89000), (1, ("slow",), 2, 1, 1, 89000)]
        self.assertEqual([t for t, _ in _rank(rows)], [("slow",), ("fast",)])

    def test_no_win_each_more_damage_is_first_and_the_time_of_a_loss_is_not_counted(self):
        rows = [(1, ("a",), 1, 0, 10, 5000), (1, ("b",), 1, 2, 30, 90000), (1, ("c",), 1, 0, 20, 100)]
        self.assertEqual(_rank(rows), [(("b",), Score(0, 0, 30)), (("c",), Score(0, 0, 20)), (("a",), Score(0, 0, 10))])

    def test_host_error_is_a_loss_with_no_time(self):
        rows = [(1, ("a",), 1, None, 0, 0), (1, ("a",), 2, 1, 7, 41000), (1, ("b",), 1, None, 0, 0)]
        self.assertEqual(_rank(rows), [(("a",), Score(1, 41000, 7)), (("b",), Score())])

    def test_equal_scores_keep_the_order_played(self):
        rows = [(1, (t,), 1, 1, 5, 3000) for t in "cab"]
        self.assertEqual([t for t, _ in _rank(rows)], [("c",), ("a",), ("b",)])

    def test_a_play_5_tuple_raises(self):  # no silent default for a missing time
        with self.assertRaises(ValueError):
            _rank([(1, ("a",), 1, 1, 5)])

    def test_damage_mode_order_is_by_damage_as_before(self):
        # `--score damage`: _battle reports result 1 and ms 0 for every battle, so the order is the old (wins, damage)
        dmg = {"a": (5, 9), "b": (20, 1), "c": (7, 7), "d": (14, 7)}
        rows = [(1, (t,), i, 1, d, 0) for t, ds in dmg.items() for i, d in enumerate(ds)]
        old = sorted(dmg, key=lambda t: (len(dmg[t]), sum(dmg[t])), reverse=True)
        self.assertEqual([t[0] for t, _ in _rank(rows)], old)
        self.assertEqual({sc.ms for _, sc in _rank(rows)}, {0})


class PrintedTime(unittest.TestCase):
    """OPT-65: the seconds after a printed score, and the line that says what the key changed on a stage."""

    def test_secs_text_is_the_mean_of_the_won_battles_of_a_timed_run(self):
        self.assertEqual(lineup.secs_text(Score(2, 82200, 9), True), ", 41.1 s")
        self.assertEqual(lineup.secs_text(Score(3, 0, 9), True), ", 0.0 s")
        self.assertEqual(lineup.secs_text(Score(0, 0, 9), True), "")       # no win: no time to print
        self.assertEqual(lineup.secs_text(Score(2, 82200, 9), False), "")  # a damage run prints what it printed
        with self.assertRaises(AttributeError):
            lineup.secs_text((2, 9), True)

    def test_fastest_line_needs_two_scores_that_win_every_seed(self):
        slow, fast, lost = Score(3, 180000, 900), Score(3, 120000, 100), Score(2, 1000, 10 ** 9)
        self.assertEqual(lineup.fastest_line(7, [slow, fast, lost], 3),
                         "stage 7 fastest win: 40.0 s a battle; the team with the most damage wins in 60.0 s")
        self.assertIsNone(lineup.fastest_line(7, [slow, lost], 3))
        self.assertIsNone(lineup.fastest_line(7, [], 3))
        self.assertIsNone(lineup.fastest_line(7, [slow, fast], 4))
        self.assertEqual(lineup.fastest_line(7, [fast, fast], 3),  # the fastest is the one with the most damage
                         "stage 7 fastest win: 40.0 s a battle; the team with the most damage wins in 40.0 s")


class Artifacts(unittest.TestCase):
    OWNED = {1: 10, 3: 10, 8001: 25, 8005: 25, 8012: 20}
    SEASON = {1: 1, 3: 1, 8001: 108, 8005: 108, 8012: 108}

    def test_default_is_owned_of_the_template_season(self):
        self.assertEqual(artifact_candidates(self.OWNED, self.SEASON, 8005),
                         [(8001, 25), (8005, 25), (8012, 20)])

    def test_unknown_template_season_tries_none(self):
        self.assertEqual(artifact_candidates(self.OWNED, self.SEASON, None), [])

    def test_given_ids_any_season_but_owned(self):
        self.assertEqual(artifact_candidates(self.OWNED, self.SEASON, 8005, [3, 8001, 3]), [(3, 10), (8001, 25)])
        with self.assertRaises(ValueError):
            artifact_candidates(self.OWNED, self.SEASON, 8005, [8002])

    def test_best_artifact_per_order_wins_then_damage_ties_lower_id(self):
        a, b, c = (8001, 25), (8005, 25), (8012, 20)
        o = (5, 7)
        rows = [(b, 1, o, 1, 1, 50, 30), (b, 1, o, 2, 1, 50, 30),     # 2 wins, 100
                (a, 1, o, 1, 1, 10, 30), (a, 1, o, 2, 0, 900, 30),    # 1 win, 910: fewer wins lose
                (c, 1, o, 1, 1, 60, 20), (c, 1, o, 2, 1, 40, 40),     # 2 wins, 100: tie with b, b has the lower id
                (a, 2, o, 1, None, 0, 0)]                             # another stage; a host error is a loss
        got = best_artifacts(rows)
        self.assertEqual(got[(1, o)], [(b, Score(2, 60, 100), 0), (c, Score(2, 60, 100), 0), (a, Score(1, 30, 910), 0)])
        self.assertEqual(got[(2, o)], [(a, Score(), 1)])
        # all tied (e.g. NoLeaderSkill: the artifact is skipped): the template's stays first, not the lowest id
        tied = [(x, 1, o, 1, 1, 70, 45) for x in (a, b, c)]
        self.assertEqual([r[0] for r in best_artifacts(tied, prefer=8012)[(1, o)]], [c, a, b])

    def test_equal_wins_the_faster_artifact_is_first_and_the_template_wins_only_an_exact_tie(self):  # OPT-65
        a, b, c = (8001, 25), (8005, 25), (8012, 20)
        o = (5, 7)
        rows = [(a, 1, o, 1, 1, 900, 60000), (b, 1, o, 1, 1, 100, 40000), (c, 1, o, 1, 1, 100, 40000)]
        self.assertEqual([r[0] for r in best_artifacts(rows, prefer=8001)[(1, o)]], [b, c, a])  # a is slower
        self.assertEqual([r[0] for r in best_artifacts(rows, prefer=8012)[(1, o)]], [c, b, a])  # c ties b exactly
        with self.assertRaises(ValueError):
            best_artifacts([r[:6] for r in rows])  # rows without the time


if __name__ == "__main__":
    unittest.main()


class SubordinateShape(unittest.TestCase):
    """OPT-58 step 2: `tpl["subs"]` is {hero: [unit, ...]}, one unit per `SubordinateID` entry (synthetic ids: hero H
    has config units A, B; hero G one unit C; hero X none)."""
    H, G, X, T = 1, 2, 3, 84
    A, B, C, Z, TW = 101, 102, 103, 109, 5016
    CONFIG = {1: "101,102", 2: "103", 84: "5016"}

    class Lua:
        def eval(self, code):
            return lambda h: SubordinateShape.CONFIG.get(h, "")

    def unit(self, tid, hid, slot):
        return {"slotID": slot, "unitKey": {"subordinate": {"uid": 1, "tid": tid,
                                                            "superior": {"player": {"uid": 1, "hid": hid}}}}}

    def tpl(self, *subs, pet_start=None):
        units = [{"slotID": s, "unitKey": {"player": {"uid": 1, "hid": h}}} for s, h in zip((8, 10, 4, 5, 12), (50, 51, 52, 53, 54))]
        self.units = units + list(subs)
        t = template_team({"slotUnits": self.units}, False)
        t["pet_start"] = pet_start
        return t

    def test_template_team_groups_units_by_hero(self):
        a, b = self.unit(self.A, self.H, 1), self.unit(self.B, self.H, 2)
        self.assertEqual(self.tpl(a, b)["subs"], {self.H: [a, b]})
        again = self.unit(self.A, self.H, 3)
        t = self.tpl(a, again, b)
        self.assertEqual(t["subs"], {self.H: [a, b]})  # the same (H, A) twice keeps the first
        self.assertIs(t["subs"][self.H][0], a)
        pet_sub = {"slotID": 7, "unitKey": {"subordinate": {"uid": 1, "tid": 5078, "superior": {"campPet": {"uid": 1, "tid": 5120}}}}}
        self.assertEqual(self.tpl(pet_sub)["subs"], {})  # a camp pet's subordinate stays out
        self.assertEqual(self.tpl()["subs"], {})

    def test_add_config_subs(self):
        L = self.Lua()
        t = self.tpl()
        self.assertEqual(add_config_subs(t, L, (self.H,)), [self.H])
        self.assertEqual([(u["unitKey"]["subordinate"]["tid"], u["slotID"]) for u in t["subs"][self.H]],
                         [(self.A, 1), (self.B, 2)])
        self.assertEqual(add_config_subs(t, L, (self.H, self.H)), [])  # a second call, and a hero twice: nothing
        self.assertEqual([u["slotID"] for u in t["subs"][self.H]], [1, 2])
        b = self.unit(self.B, self.H, 6)  # B only in the template: A new, B the template's object
        t = self.tpl(b)
        self.assertEqual(add_config_subs(t, L, (self.H,)), [self.H])
        self.assertEqual([u["unitKey"]["subordinate"]["tid"] for u in t["subs"][self.H]], [self.A, self.B])
        self.assertIs(t["subs"][self.H][1], b)
        self.assertEqual(t["subs"][self.H][0]["slotID"], 1)
        a = self.unit(self.A, self.H, 6)  # both: [] and the objects stay
        b = self.unit(self.B, self.H, 7)
        t = self.tpl(a, b)
        self.assertEqual(add_config_subs(t, L, (self.H,)), [])
        self.assertIs(t["subs"][self.H][0], a)
        self.assertIs(t["subs"][self.H][1], b)
        z = self.unit(self.Z, self.H, 6)  # a template unit the config lacks goes last
        t = self.tpl(z)
        add_config_subs(t, L, (self.H,))
        self.assertEqual([u["unitKey"]["subordinate"]["tid"] for u in t["subs"][self.H]], [self.A, self.B, self.Z])
        self.assertEqual(add_config_subs(t, L, (self.H,)), [])
        self.assertEqual(len(t["subs"][self.H]), 3)
        t = self.tpl()  # H and G together: distinct squares in `heroes` order
        self.assertEqual(add_config_subs(t, L, (self.H, self.G)), [self.H, self.G])
        self.assertEqual([u["slotID"] for h in (self.H, self.G) for u in t["subs"][h]], [1, 2, 3])

    def test_add_config_subs_no_free_square_and_no_player(self):
        t = self.tpl()
        t["hero_slots"] = list(range(1, 14))
        with self.assertRaises(ValueError) as cm:
            add_config_subs(t, self.Lua(), (self.H,))
        self.assertIn(str(self.H), str(cm.exception))
        self.assertIn(str(self.A), str(cm.exception))
        t = template_team({"slotUnits": []}, False)
        self.assertEqual(add_config_subs(t, self.Lua(), (self.H,)), [])

    def test_run_templates_without_a_square_for_a_subordinate_is_a_template_error(self):
        units = [{"slotID": q, "unitKey": {"player": {"uid": 1, "hid": 200 + q}}} for q in range(1, 14)]
        with self.assertRaises(lineup.TemplateError) as cm:
            lineup.run_templates(self.Lua(), {"slotUnits": units}, {1: (1, 2)}, (self.H,), False, {1: []},
                                 {1: dict.fromkeys(range(1, 14))})
        self.assertEqual((cm.exception.code, cm.exception.lines), (2, []))
        self.assertIn(f"of hero {self.H}", str(cm.exception))

    def full(self):
        t = self.tpl()
        add_config_subs(t, self.Lua(), (self.H, self.G))
        return t

    def test_units(self):
        t = self.full()  # H: A on 1, B on 2; G: C on 3
        self.assertEqual(team_units(t, (self.H, self.X)), [self.H, self.X, self.H, self.H])
        self.assertEqual(sub_tids(t, (self.H, self.X)), [self.A, self.B])
        self.assertEqual(default_slots(t, (self.H, self.X)), (8, 10, 1, 2))
        self.assertEqual(team_units(t, (self.X, self.H, self.G)), [self.X, self.H, self.G, self.H, self.H, self.G])
        self.assertEqual(sub_tids(t, (self.X, self.H, self.G)), [self.A, self.B, self.C])
        self.assertEqual(team_units(t, (self.X, self.G)), [self.X, self.G, self.G])
        self.assertEqual((sub_tids(t, (self.X,)), team_units(t, (self.X,))), ([], [self.X]))

    def test_slot_units(self):
        t = self.full()
        heroes = (self.X, self.H, self.G)
        out = slot_units(t, 1, heroes, (8, 10, 4, 6, 7, 9), ())
        subs = [u for u in out if "subordinate" in u["unitKey"]]
        self.assertEqual([(u["slotID"], u["unitKey"]["subordinate"]["tid"], u["unitKey"]["subordinate"]["superior"]["player"]["hid"])
                          for u in subs], [(6, self.A, self.H), (7, self.B, self.H), (9, self.C, self.G)])
        for slots in ((8, 10, 4, 6, 7), (8, 10, 4, 6, 6, 7)[:5] + (6,)):
            with self.assertRaises(ValueError):
                slot_units(t, 1, heroes, slots, ())
        with self.assertRaises(ValueError):  # one square for both units of H
            slot_units(t, 1, heroes, (8, 10, 4, 6, 6, 9), ())

    def test_twin_heroes(self):
        t = self.tpl()
        add_config_subs(t, self.Lua(), (self.H, self.T))
        self.assertEqual(twin_heroes(t, (self.H, self.T)), [(self.T, 1, 4)])  # team_units: H, T, H, H, T -> index n + 2
        t["subs"][self.T] = [self.unit(self.Z, self.T, 9), self.unit(self.TW, self.T, 10)]  # the twin tid second
        self.assertEqual(twin_heroes(t, (self.T,)), [(self.T, 0, 2)])
        self.assertEqual(twin_heroes(t, (self.X,)), [])

    def test_tpl_units(self):
        t = self.full()
        held = tpl_units(t, (self.H, self.X), (8, 10, 11, 12), ())
        self.assertEqual(held, {8: self.H, 10: self.X, 11: self.A, 12: self.B})

    def test_plan_shape_takes_the_largest_screen(self):
        t = {"subs": {}, "pet_start": None}
        teams = [tuple(range(5)), tuple(range(7))]
        with mock.patch.object(lineup, "team_units", side_effect=lambda tpl, tm: list(tm)), \
                mock.patch.object(lineup, "twin_heroes", return_value=[]):
            shape = plan_shape(t, teams, [1], {1: list(range(11))}, 20, 1, 0)
        self.assertEqual(shape["screen"], [462])  # C(11,7) = 330 is below C(11,5)
        self.assertTrue(shape["screen_bound"])


class RegularStageHandling(unittest.TestCase):
    """OPT-16: pet units follow the rule's UseCampPet, and a run does not mix kinds of stage."""

    SELF = {"teamID": 1, "slotUnits": [
        {"slotID": 8, "unitKey": {"player": {"uid": 1, "hid": 127}}},
        {"slotID": 3, "unitKey": {"campPet": {"camp": 1}}},
        {"slotID": 10, "unitKey": {"player": {"uid": 1, "hid": 139}}},
        {"slotID": 4, "unitKey": {"campPet": {"camp": 2}}}]}

    def test_pets_kept_when_use_camp_pet(self):
        from tools.lineup import template_team
        t = template_team(self.SELF, True)
        self.assertEqual((t["hero_slots"], t["pet_start"]), ([8, 10], (3, 13)))  # first campPet; no subordinate: highest free

    def test_pets_removed_when_not(self):
        from tools.lineup import template_team
        t = template_team(self.SELF, False)
        self.assertEqual((t["hero_slots"], t["pet_start"]), ([8, 10], None))
        self.assertEqual(len(self.SELF["slotUnits"]), 4)  # the template itself is untouched

    def test_stage_kind_and_mixed_guard(self):
        from tools.lineup import mixed_kinds, stage_kind
        self.assertEqual(stage_kind(2, False), (True, False))
        self.assertEqual(stage_kind(10, 1), (False, True))
        self.assertIsNone(mixed_kinds({80901: stage_kind(2, False), 80602: stage_kind(2, False)}))
        self.assertIn("run them separately",
                      mixed_kinds({80901: stage_kind(2, False), 1: stage_kind(10, True)}))  # regular + Apex
        # left + right Apex (UseCampPet false and true) and regular rules 4 + 9 run together
        self.assertIsNone(mixed_kinds({820901: stage_kind(10, False), 8200901: stage_kind(10, True)}))
        self.assertIsNone(mixed_kinds({80901: stage_kind(2, False), 801901: stage_kind(3, True)}))

    def test_subordinate_of_a_hero_is_not_a_pet(self):  # OPT-18
        from tools.lineup import default_slots, team_units, template_team
        sub = {"slotID": 12, "unitKey": {"subordinate": {"uid": 1, "tid": 5016,
                                                         "superior": {"player": {"uid": 1, "hid": 127}}}}}
        s = dict(self.SELF, slotUnits=self.SELF["slotUnits"] + [sub])
        for pets, n in ((False, 0), (True, 2)):
            t = template_team(s, pets)
            self.assertEqual((t["pet_start"] is not None, t["subs"]), (bool(n), {127: [sub]}))  # only the pets reserve squares
        t = template_team(s, False)
        self.assertEqual(team_units(t, (127, 139)), [127, 139, 127])  # the sub is one more unit, after the heroes
        self.assertEqual(default_slots(t, (127, 139)), (8, 10, 12))
        self.assertEqual(team_units(t, (139, 5)), [139, 5])  # its hero is not in the team: the unit is dropped
        self.assertEqual(default_slots(t, (139, 5)), (8, 10))

    def test_subordinate_kept_when_pets_dropped(self):
        from tools.lineup import template_team
        sub = {"slotID": 12, "unitKey": {"subordinate": {"uid": 1, "tid": 5016,
                                                         "superior": {"player": {"uid": 1, "hid": 127}}}}}
        s = dict(self.SELF, slotUnits=self.SELF["slotUnits"] + [sub])
        self.assertEqual(template_team(s, False)["subs"], {127: [sub]})
        self.assertIsNotNone(template_team(s, True)["pet_start"])

    def test_subordinate_of_a_camp_pet_goes_with_the_pets(self):  # OPT-18: 5078 under pet 5120
        from tools.lineup import template_team
        pet_sub = {"slotID": 7, "unitKey": {"subordinate": {"uid": 1, "tid": 5078,
                                                            "superior": {"campPet": {"uid": 1, "tid": 5120}}}}}
        s = dict(self.SELF, slotUnits=self.SELF["slotUnits"] + [pet_sub])
        self.assertIsNone(template_team(s, False)["pet_start"])  # dropped, so its square 7 is free
        self.assertEqual(template_team(s, False)["subs"], {})
        self.assertEqual(template_team(s, True)["pet_start"], (3, 7))  # the pet subordinate's square is a start square

    def test_subordinate_tids_and_helpers(self):  # OPT-58 step 1
        from tools.lineup import add_config_subs, sub_tids, sub_units, subordinate_tids

        table = {1: "", 2: "7001", 3: "7001,7002"}

        class Lua:
            def eval(self, code):
                return lambda h: table.get(h)
        look = subordinate_tids(Lua())
        self.assertEqual((look(1), look(2), look(3), look(9)), ((), (7001,), (7001, 7002), ()))
        tpl = {"self": {"slotUnits": [{"slotID": 8, "unitKey": {"player": {"uid": 1, "hid": 5}}}]},
               "hero_slots": [8], "pet_start": None, "subs": {}}
        self.assertEqual(add_config_subs(tpl, Lua(), (1, 3, 2)), [3, 2])  # one unit per config tid
        self.assertEqual(sub_tids(tpl, (1, 3, 2)), [7001, 7002, 7001])
        self.assertEqual([h for h, _ in sub_units(tpl, (2, 1, 3))], [2, 3, 3])
        self.assertEqual(sub_units(tpl, (1, 5)), [])  # a team without the hero has no subordinate unit

    def test_config_subordinate_copies_the_templates_structure(self):  # OPT-18 review
        from tools.lineup import add_config_subs, template_team

        class Lua:
            def eval(self, code):
                return lambda h: "5016" if h == 127 else ""
        s = dict(self.SELF, slotUnits=self.SELF["slotUnits"] + [
            {"slotID": 12, "unitKey": {"subordinate": {"uid": 1, "tid": 5016,
                                                       "superior": {"player": {"uid": 1, "hid": 139}}}}}])
        t = template_team(s, True)  # pets on 3, 4; heroes on 8, 10; the template's own sub (of 139) on 12
        tpl_sub = t["subs"][139][0]
        self.assertEqual(add_config_subs(t, Lua(), (127, 139, 5)), [127])  # 139 keeps its own unit
        self.assertIs(t["subs"][139][0], tpl_sub)
        self.assertEqual(t["subs"][127], [{"slotID": 1, "unitKey": {"subordinate": {
            "uid": 1, "tid": 5016, "superior": {"player": {"uid": 1, "hid": 127}}}}}])
