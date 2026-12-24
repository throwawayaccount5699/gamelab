"""OPT-45 step 3: tools.levers specs, resonance and gear, on hand-made rules and heroes (no game data); one test
reads the real config and skips when the pack is absent."""
import copy
import unittest

from tests import test_what_if as twi
from tools import levers as lv
from tools import what_if
from tools.levers import Chains, Lever, LeverContext, LeverError, Result, Row, Rules, apply, parse, text


class Msg:
    """A stand-in for a protobuf message: attributes, CopyFrom, and a repr to compare states."""

    def __init__(_s, **kw):
        _s.__dict__.update(kw)

    def CopyFrom(self, o):
        self.__dict__.update(copy.deepcopy(o.__dict__))

    def state(self):
        def conv(v):
            if isinstance(v, Msg):
                return {k: conv(x) for k, x in sorted(v.__dict__.items())}
            return [conv(x) for x in v] if isinstance(v, list) else v
        return repr(conv(self))


def hero(tid, ep=700, level=300):
    return Msg(tid=tid, epLevel=ep, level=level)


def slot(pos, eid):
    return Msg(slot=pos, equipID=eid)


class Data(Msg):
    pass


class Buffs(list):
    def add(self, **kw):
        self.append(Msg(**kw))


def make_data(ep_jobs=((1, ((1, 8000001), (2, 8000101))),), base_jobs=((2, ((1, 5),)),), pets=((1, 10), (2, 6)),
              fairies=((10, 2),), buffs=()):
    p = Msg(jobEquips=[Msg(job=j, slotEquips=[slot(*s) for s in ss]) for j, ss in base_jobs],
            epJobEquips=[Msg(job=j, slotEquips=[slot(*s) for s in ss]) for j, ss in ep_jobs],
            campPets=[Msg(camp=c, lv=l) for c, l in pets], fairies=[Msg(tid=t, level=l) for t, l in fairies],
            buffs=Buffs(Msg(id=i, params=[v]) for i, v in buffs))
    return Data(self=Msg(players=[p]))


# EquipEp-like: ids carry a millions prefix and NextLevelID does not; two chains of 4 rows (job 1, positions 1 and 2)
def ep_rows():
    rows = {}
    for pos, base in ((1, 8000001), (2, 8000101)):
        for k in range(4):
            nxt = (base + k + 1) % 1_000_000 if k < 3 else 0
            rows[base + k] = Row(1, pos, nxt, (1, 5, 10, 15)[k], [1001, 9, 100 * (k + 1)])
    return rows


def base_rows():
    return {5: Row(2, 1, 6, 1, [1001, 9, 50]), 6: Row(2, 1, 0, 1, [1001, 9, 70])}


def pet_rules():
    levels = {c: {l: ((l - 1) // 10 + 1, [1001, 5, l]) for l in range(1, 31)} for c in (1, 2, 3)}
    phases = {(c, ph): (5, "true" if ph < 3 else "ed.ConditionX.IsSeasonPhase(2) or ed.ConditionX.IsSeasonPhase(3)")
              for c in (1, 2, 3) for ph in (1, 2, 3)}
    return levels, phases


def fairy_rules():
    info = {10: (5, 108), 20: (3, 1), 30: (4, 108)}  # 10 and 30 are season artifacts, 20 the default season's
    levels = {10: {1: (0, []), 2: (0, [1001, 9, 10]), 3: (900, [1001, 9, 20]), 4: (940, [1001, 9, 30]),
                   5: (945, [29, 1, 1])},
              20: {1: (0, []), 2: (300, [1001, 9, 5]), 3: (301, [1001, 9, 6])},
              30: {1: (0, []), 2: (0, [1001, 9, 1]), 3: (0, [1001, 9, 1]), 4: (0, [1001, 9, 1])}}
    return info, levels


def make_rules(**kw):
    ep_total = {n: [1001, 7, n * (n + 1) // 2] for n in range(1, 801)}
    base = dict(ep_gear=Chains(ep_rows()), base_gear=Chains(base_rows()), ep_total=ep_total,
                forge_level={x: 5 if x < 100 else 15 for x in range(1, 801)}, phases={108: [(0, 100, 550), (101, 200, 960)]},
                knight_max_ep=1200, equip_upgrade=5, knight_gap=10, what_if=twi.make_rules())
    base["pet_levels"], base["pet_phases"] = pet_rules()
    base["fairy_info"], base["fairy_levels"] = fairy_rules()
    base.update(kw)
    return Rules(**base)


KNIGHTS = (1, 2, 3, 4, 5)


def make_roster(levels=(700, 700, 700, 700, 700, 700, 705)):
    return {t: hero(t, ep) for t, ep in zip((1, 2, 3, 4, 5, 6, 7), levels)}


def make_ctx(**kw):
    base = dict(knight_ep=700, knight_heroes=KNIGHTS, balances={(1001, 7): 10**9, (1001, 9): 10**6}, phase_cap=960,
                knight_level=300, season_phase=2, fairies={10: 2, 20: 1}, played_artifact=10, floor=38)
    base.update(kw)
    return LeverContext(**base)


RULES = make_rules()


class Grammar(unittest.TestCase):
    def test_round_trip(self):
        for s in ("none", "resonance=+10", "gear:tank=+2", "gear:all=max", "basegear:mage=max", "pet:2=+5",
                  "artifact:played=+1", "artifact:8005=+3", "days=+7"):
            self.assertEqual(text(parse(s)), s)
        self.assertEqual(parse("gear:1=+2"), parse("gear:tank=+2"))

    def test_reject(self):
        for s in ("", "bogus=+1", "bogus:x=+1", "resonance", "resonance=", "resonance=+0", "resonance=-3",
                  "resonance=ten", "resonance=10", "resonance:5=+1", "gear=+1", "gear:=+1", "gear:tank", "gear:tank=+0",
                  "gear:tank=-1", "gear:tank=lots", "gear:wizard=+1", "gear:9=+1", "basegear:all=+1", "max=+1",
                  "days=max", "resonance=max", "pet:x=+1", "pet=+1", "artifact:abc=+1", "hero:71:bogus=1",
                  "hero:", "none=+1x"):
            with self.assertRaises(LeverError, msg=s):
                parse(s)

    def test_hero_goes_through_what_if(self):
        self.assertEqual(text(parse("hero:71:epLevel=+10")), "hero:71:epLevel=+10")


class Resonance(unittest.TestCase):
    def test_hero_above_target_keeps_its_level(self):
        d, r, res = apply(make_data(), make_roster(), parse("resonance=+3"), RULES, make_ctx())
        self.assertEqual([r[t].epLevel for t in range(1, 8)], [703] * 6 + [705])  # 705 is above 703
        self.assertEqual(res.gate, "open")

    def test_cost_is_per_knight_hero(self):
        _, _, res = apply(make_data(), make_roster(), parse("resonance=+3"), RULES, make_ctx())
        per = RULES.ep_total[703][2] - RULES.ep_total[700][2]
        self.assertEqual(res.cost, {(1001, 7): per * 5})  # 5 knight heroes; heroes 6 and 7 pay nothing
        self.assertEqual(res.unresolved, [])
        self.assertTrue(what_if.affordable(res, make_ctx().balances))

    def test_knight_hero_above_pays_nothing(self):
        roster = make_roster((700, 700, 700, 700, 710, 700, 700))
        _, _, res = apply(make_data(), roster, parse("resonance=+3"), RULES, make_ctx())
        per = RULES.ep_total[703][2] - RULES.ep_total[700][2]
        self.assertEqual(res.cost, {(1001, 7): per * 4})

    def test_gates(self):
        g = lambda s, **kw: apply(make_data(), make_roster(), parse(s), RULES, make_ctx(**kw))[2].gate
        self.assertEqual(g("resonance=+10"), "open")
        self.assertTrue(g("resonance=+10", phase_cap=705).startswith("locked (level 710 is above the cap 705"))
        self.assertEqual(g("resonance=+20"), "open")  # past the gap: gated on the phase cap alone (MEASURED 8 of 8)
        self.assertTrue(g("resonance=+30", phase_cap=720).startswith("locked (level 730 is above the cap 720"))
        self.assertTrue(g("resonance=+5", phase_cap=None).startswith("not evaluated (the current phase"))
        self.assertTrue(g("resonance=+5", rule={"UseEpGrowth": False}).startswith("locked (rule UseEpGrowth"))
        self.assertEqual(g("resonance=+5", rule={"UseEpGrowth": True}), "open")

    def test_past_the_table_is_an_error(self):
        with self.assertRaises(LeverError):
            apply(make_data(), make_roster(), parse("resonance=+101"), RULES, make_ctx())  # 801 > 800
        apply(make_data(), make_roster(), parse("resonance=+100"), RULES, make_ctx())

    def test_no_knight_epLv_is_an_error(self):
        with self.assertRaises(LeverError):
            apply(make_data(), make_roster(), parse("resonance=+1"), RULES, make_ctx(knight_ep=None))

    def test_unknown_knight_heroes_leave_the_cost_unresolved(self):
        _, _, res = apply(make_data(), make_roster(), parse("resonance=+1"), RULES, make_ctx(knight_heroes=None))
        self.assertEqual(res.cost, {})
        self.assertTrue(res.unresolved)
        self.assertIsNone(what_if.affordable(res, {}))

    def test_changes_hold_no_hero_id(self):
        _, _, res = apply(make_data(), make_roster(), parse("resonance=+3"), RULES, make_ctx())
        self.assertEqual(res.changes, ["resonance: 6 of 7 roster heroes raised to 703"])


class Gear(unittest.TestCase):
    def ids(self, data, base=False):
        p = data.self.players[0]
        return [s.equipID for e in (p.jobEquips if base else p.epJobEquips) for s in e.slotEquips]

    def test_chain_next_uses_the_prefix(self):
        c = Chains(ep_rows())
        self.assertEqual(c.next(8000001), 8000002)
        self.assertIsNone(c.next(8000004))
        self.assertEqual(c.roots(), [8000001, 8000101])
        self.assertEqual(c.broken(), [])

    def forge(self, level, **kw):
        return make_rules(forge_level={x: level for x in range(1, 801)}, **kw)

    def test_steps_keep_the_slot(self):
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=+3"), RULES, make_ctx())
        self.assertEqual(self.ids(d), [8000004, 8000104])
        p = d.self.players[0].epJobEquips[0]
        self.assertEqual([s.slot for s in p.slotEquips], [1, 2])
        self.assertEqual(res.cost, {(1001, 9): 400 + 400})  # the target rows' ForgingCost, not a sum over the rows jumped
        self.assertEqual(res.gate, "open")  # both land on the forging level 15

    def test_slot_above_the_target_stays(self):
        data = make_data(ep_jobs=((1, ((1, 8000001), (2, 8000103))),))
        d, _, _ = apply(data, make_roster(), parse("gear:tank=+1"), RULES, make_ctx())
        self.assertEqual(self.ids(d), [8000002, 8000103])  # target is the lowest slot (0) + 1; slot 2 is at 2

    def test_step_past_the_chain_is_an_error(self):
        with self.assertRaises(LeverError):
            apply(make_data(), make_roster(), parse("gear:tank=+4"), RULES, make_ctx())
        apply(make_data(), make_roster(), parse("gear:tank=+3"), RULES, make_ctx(knight_ep=700))

    def test_class_not_on_the_account(self):
        with self.assertRaises(LeverError):
            apply(make_data(), make_roster(), parse("gear:mage=+1"), RULES, make_ctx())
        with self.assertRaises(LeverError):
            apply(make_data(), make_roster(), parse("basegear:tank=+1"), RULES, make_ctx())

    def test_slot_not_in_the_config(self):
        with self.assertRaises(LeverError):
            apply(make_data(ep_jobs=((1, ((1, 777),)),)), make_roster(), parse("gear:tank=+1"), RULES, make_ctx())

    def test_max_puts_every_slot_below_the_forging_level_on_its_row_at_that_level(self):
        data = make_data(ep_jobs=((1, ((1, 8000001), (2, 8000102))),))  # RequireLevel 1 and 5, level 10 forges
        d, _, res = apply(data, make_roster(), parse("gear:tank=max"), self.forge(10), make_ctx())
        self.assertEqual(self.ids(d), [8000003, 8000103])
        self.assertEqual(res.cost, {(1001, 9): 300 + 300})  # each target's ForgingCost; the step-by-step sums would be 500 and 300
        self.assertEqual((res.gate, res.note, res.warnings), ("open", "", []))
        self.assertEqual(res.changes, ["gear tank: 2 slots moved, 3 steps in all"])

    def test_two_slots_with_the_same_target_are_both_charged(self):
        data = make_data(ep_jobs=((1, ((1, 8000001), (2, 8000001))),))
        d, _, res = apply(data, make_roster(), parse("gear:tank=max"), RULES, make_ctx())
        self.assertEqual(self.ids(d), [8000004, 8000004])
        self.assertEqual(res.cost, {(1001, 9): 800})

    def test_a_slot_at_the_forging_level_or_above_it_stays_and_costs_nothing(self):
        data = make_data(ep_jobs=((1, ((1, 8000003), (2, 8000104))),))  # RequireLevel 10 and 15, level 10 forges
        d, _, res = apply(data, make_roster(), parse("gear:tank=max"), self.forge(10), make_ctx())
        self.assertEqual((self.ids(d), res.cost, res.note, res.gate), ([8000003, 8000104], {}, "no step open", "open"))
        data = make_data(ep_jobs=((1, ((1, 8000001), (2, 8000104))),))  # one moves, the one above stays and is not charged
        d, _, res = apply(data, make_roster(), parse("gear:tank=max"), self.forge(10), make_ctx())
        self.assertEqual((self.ids(d), res.cost), ([8000003, 8000104], {(1001, 9): 300}))

    def test_all_slots_at_the_forging_level_is_no_step_open(self):
        data = make_data(ep_jobs=((1, ((1, 8000004), (2, 8000104))),))
        before = self.ids(data)
        d, _, res = apply(data, make_roster(), parse("gear:tank=max"), RULES, make_ctx())
        self.assertEqual((self.ids(d), res.cost, res.note, res.changes),
                         (before, {}, "no step open", ["gear tank: 0 slots moved, 0 steps in all"]))

    def test_no_row_at_the_forging_level_leaves_the_slot_with_a_warning(self):
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=max"), self.forge(7), make_ctx())  # rows 1, 5, 10, 15
        self.assertEqual((self.ids(d), res.cost, res.note), ([8000001, 8000101], {}, "no step open"))
        self.assertEqual(len(res.warnings), 2)
        self.assertTrue(all("no row at the forging level 7" in w for w in res.warnings))

    def test_an_empty_forging_cost_is_unresolved_not_free(self):
        rows = ep_rows()
        rows[8000004] = Row(1, 1, 0, 15, [])
        _, _, res = apply(make_data(ep_jobs=((1, ((1, 8000001),)),)), make_roster(), parse("gear:tank=max"),
                          make_rules(ep_gear=Chains(rows)), make_ctx())
        self.assertEqual(res.cost, {})
        self.assertTrue(any("no ForgingCost row" in u for u in res.unresolved))
        self.assertIsNone(what_if.affordable(res, make_ctx().balances))

    def test_unknown_asset_type_is_unresolved(self):
        rows = ep_rows()
        rows[8000004] = Row(1, 1, 0, 15, [29, 5, 300, 1001, 9, 40])
        _, _, res = apply(make_data(ep_jobs=((1, ((1, 8000001),)),)), make_roster(), parse("gear:tank=max"),
                          make_rules(ep_gear=Chains(rows)), make_ctx())
        self.assertEqual(res.cost, {(1001, 9): 40})
        self.assertTrue(any("asset type 29" in u and "CostGroup" in u for u in res.unresolved))
        self.assertIsNone(what_if.affordable(res, make_ctx().balances))

    def test_max_of_all_equals_the_sum_of_the_classes(self):
        data = make_data(ep_jobs=((1, ((1, 8000001),)), (3, ((1, 8000101),))))
        rows = ep_rows()
        rows[8000101] = Row(3, 1, 102, 1, [1001, 9, 11])
        rows[8000102] = Row(3, 1, 103, 5, [1001, 9, 22])
        rows[8000103] = Row(3, 1, 0, 15, [1001, 9, 33])
        rules = make_rules(ep_gear=Chains(rows))
        d, _, res = apply(data, make_roster(), parse("gear:all=max"), rules, make_ctx())
        self.assertEqual(self.ids(d), [8000004, 8000103])
        self.assertEqual(res.changes, ["gear all: 2 slots moved, 5 steps in all"])
        by_class = {}
        for j in ("tank", "mage"):
            _, _, r = apply(data, make_roster(), parse(f"gear:{j}=max"), rules, make_ctx())
            for k, v in r.cost.items():
                by_class[k] = by_class.get(k, 0) + v
        self.assertEqual(res.cost, by_class)
        self.assertEqual(res.cost, {(1001, 9): 400 + 33})

    def test_a_step_landing_on_the_forging_level_is_open_with_the_cost_of_max(self):
        data = make_data(ep_jobs=((1, ((1, 8000001),)),))
        _, _, m = apply(data, make_roster(), parse("gear:tank=max"), RULES, make_ctx())
        _, _, n = apply(data, make_roster(), parse("gear:tank=+3"), RULES, make_ctx())
        self.assertEqual((n.gate, n.cost), ("open", m.cost))

    def test_a_step_landing_elsewhere_is_applied_locked_and_priced_at_its_target(self):
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=+1"), RULES, make_ctx())
        self.assertEqual(self.ids(d), [8000002, 8000102])
        self.assertEqual(res.gate, "locked (the forge offers only the piece at the forging level)")
        self.assertEqual(res.cost, {(1001, 9): 200 + 200})  # not free, not the step from the current row

    def test_not_evaluated_without_the_knight_heroes(self):
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=+1"), RULES, make_ctx(knight_heroes=None))
        self.assertTrue(res.gate.startswith("not evaluated (knight heroes"))
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=max"), RULES, make_ctx(knight_heroes=None))
        self.assertEqual((self.ids(d), res.gate[:13]), ([8000001, 8000101], "not evaluated"))

    def test_a_knight_hero_missing_from_the_roster_or_no_mapping_row_is_not_evaluated(self):
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=max"), RULES, make_ctx(knight_heroes=(1, 99)))
        self.assertEqual((self.ids(d), res.gate[:13]), ([8000001, 8000101], "not evaluated"))
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=max"), make_rules(forge_level={}), make_ctx())
        self.assertEqual((self.ids(d), res.gate[:13]), ([8000001, 8000101], "not evaluated"))

    def test_knight_not_open_forges_at_level_one(self):
        # as before this step: the level is 1 itself (the mapping row for 1 is not read), so a RequireLevel 1 slot is at it
        self.assertEqual(lv.forging_level(RULES, make_ctx(knight_heroes=()), make_roster()), (1, None))
        d, _, res = apply(make_data(), make_roster(), parse("gear:tank=max"), RULES, make_ctx(knight_heroes=()))
        self.assertEqual((self.ids(d), res.note, res.cost), ([8000001, 8000101], "no step open", {}))

    def test_forging_level(self):
        # the knight sum / 5 is floored to a multiple of 5 and capped at Knight_MaxEpLevel, then mapped; no rounding after
        r = make_rules(knight_max_ep=100, forge_level={x: x for x in range(1, 801)})
        self.assertEqual(lv.forging_level(r, make_ctx(), make_roster((700,) * 7)), (100, None))  # min(M, 700) = 100
        r = make_rules(knight_max_ep=1200, forge_level={x: x for x in range(1, 801)})
        self.assertEqual(lv.forging_level(r, make_ctx(), make_roster((700,) * 7)), (700, None))
        self.assertEqual(lv.forging_level(r, make_ctx(), make_roster((704, 700, 700, 700, 700, 7, 7)))[0], 700)
        self.assertEqual(lv.forging_level(r, make_ctx(), make_roster((703, 700, 700, 700, 700, 7, 7)))[0], 700)
        self.assertEqual(lv.forging_level(r, make_ctx(), make_roster((1, 1, 1, 1, 1, 1, 1)))[0], 1)  # 0 -> 1
        self.assertEqual(lv.forging_level(r, make_ctx(knight_heroes=()), make_roster())[0], 1)  # knight not open
        self.assertIsNone(lv.forging_level(r, make_ctx(knight_heroes=(1, 99)), make_roster())[0])
        self.assertIsNone(lv.forging_level(r, make_ctx(knight_heroes=None), make_roster())[0])
        self.assertIsNone(lv.forging_level(make_rules(forge_level={}), make_ctx(), make_roster())[0])
        # epLevel 0 falls back to the hero's level
        self.assertEqual(lv.forging_level(r, make_ctx(), {t: hero(t, 0, 700) for t in KNIGHTS})[0], 700)

    def test_phase_cap(self):
        self.assertEqual(lv.phase_cap(RULES, 108, 50), 550)
        self.assertEqual(lv.phase_cap(RULES, 108, 160), 960)
        self.assertEqual(lv.phase_cap(RULES, 108, 10**6), 960)  # past every row: the last
        self.assertIsNone(lv.phase_cap(RULES, 1, 5))

    def test_base_gear(self):
        d, _, res = apply(make_data(), make_roster(), parse("basegear:soldier=+1"), RULES, make_ctx())
        self.assertEqual(self.ids(d, base=True), [6])
        self.assertTrue(res.gate.startswith("not evaluated"))
        self.assertEqual(res.cost, {(1001, 9): 70})  # the target row's ForgingCost
        with self.assertRaises(LeverError):  # a terminal row: no step
            apply(make_data(base_jobs=((2, ((1, 6),)),)), make_roster(), parse("basegear:soldier=+1"), RULES, make_ctx())
        d, _, res = apply(make_data(), make_roster(), parse("basegear:soldier=max"), RULES, make_ctx())
        self.assertEqual((self.ids(d, base=True), res.note, res.cost), ([5], "no step open", {}))  # max plays nothing
        d, _, res = apply(make_data(base_jobs=((2, ((1, 6),)),)), make_roster(), parse("basegear:soldier=max"), RULES, make_ctx())
        self.assertEqual((self.ids(d, base=True), res.note), ([6], "no step open"))


class Pets(unittest.TestCase):
    def go(self, spec, pets=((1, 10), (2, 6)), **ctx):
        d, r, res = apply(make_data(pets=pets), make_roster(), parse(spec), RULES, make_ctx(**ctx))
        return d, res

    def test_open_below_the_gap(self):
        d, res = self.go("pet:1=+1")  # 10 -> 11: limit 5 <= 10 - 6 = 4 is false
        self.assertEqual((res.gate, res.open_steps, res.cost), ("open", 1, {(1001, 5): 11}))
        self.assertEqual([x.lv for x in d.self.players[0].campPets], [11, 6])

    def test_pet_at_the_gap_limit(self):
        _, res = self.go("pet:1=+2")  # the second step starts at 11: 11 - 6 = 5 reaches the limit 5
        self.assertEqual(res.open_steps, 1)
        self.assertTrue(res.gate.startswith("locked (step to level 12: gap limit 5 reached (5 above the lowest pet); 1 of 2"))
        _, res = self.go("pet:1=+1", pets=((1, 11), (2, 6)))
        self.assertEqual((res.open_steps, res.gate[:6]), (0, "locked"))

    def test_the_lowest_pet_itself(self):
        _, res = self.go("pet:2=+4")  # camp 2 is the lowest (6), others at 10: its own gap is 0 at every step
        self.assertEqual((res.gate, res.open_steps), ("open", 4))

    def test_two_pets_level_on_a_tie(self):
        pets = ((1, 10), (2, 10))
        for camp in (1, 2):
            _, res = self.go(f"pet:{camp}=+5", pets=pets)
            self.assertEqual((res.gate, res.open_steps), ("open", 5), camp)
            _, res = self.go(f"pet:{camp}=+6", pets=pets)  # at 15 the other pet (10) is 5 below: the limit
            self.assertEqual(res.open_steps, 5)
            self.assertTrue(res.gate.startswith("locked (step to level 16"))

    def test_phase_unlock_condition(self):
        pets = ((1, 20), (2, 20))
        _, res = self.go("pet:1=+1", pets=pets, season_phase=1)  # level 21 starts phase 3: IsSeasonPhase(2) or (3)
        self.assertTrue(res.gate.startswith("locked (step to level 21: phase 3 is not unlocked"))
        for ph in (2, 3):
            self.assertEqual(self.go("pet:1=+1", pets=pets, season_phase=ph)[1].gate, "open")
        self.assertTrue(self.go("pet:1=+1", pets=pets, season_phase=None)[1].gate.startswith("not evaluated"))

    def test_condition_text_grammar(self):
        ev = lv.eval_condition
        self.assertIs(ev("true", None), True)
        self.assertIs(ev("ed.ConditionX.IsSeasonPhase(2)", 3), False)
        self.assertIs(ev("ed.ConditionX.IsSeasonPhase(2) or ed.ConditionX.IsSeasonPhase(3)", 3), True)
        self.assertIsNone(ev("ed.ConditionX.IsSeasonPhase(2) and x", 2))
        self.assertIsNone(ev("somethingelse()", 2))
        self.assertIsNone(ev("", 2))

    def test_errors_and_rule(self):
        for spec in ("pet:9=+1", "pet:1=+100"):  # a camp the account lacks; a level past the table
            with self.assertRaises(LeverError, msg=spec):
                self.go(spec)
        self.assertTrue(self.go("pet:1=+1", rule={"UseCampPet": False})[1].gate.startswith("locked (rule UseCampPet"))

    def test_unknown_condition_text_is_not_evaluated(self):
        rules = make_rules(pet_phases={**pet_rules()[1], (1, 2): (5, "somethingelse()")})
        _, _, res = apply(make_data(), make_roster(), parse("pet:1=+1"), rules, make_ctx())
        self.assertTrue(res.gate.startswith("not evaluated (PhaseUnlockCondition of phase 2"))


class Artifacts(unittest.TestCase):
    def go(self, spec, **ctx):
        d, _, res = apply(make_data(), make_roster(), parse(spec), RULES, make_ctx(**ctx))
        return d, res

    def test_season_artifact_uses_resonance_plus_240(self):
        d, res = self.go("artifact:10=+1")  # 2 -> 3: unlock 900 <= 700 + 240
        self.assertEqual((res.gate, res.artifact, res.cost), ("open", {10: 3}, {(1001, 9): 20}))
        self.assertEqual(d.self.players[0].fairies[0].level, 3)
        _, res = self.go("artifact:10=+2")  # level 4 needs 940 <= 940: open
        self.assertEqual((res.gate, res.open_steps), ("open", 2))
        _, res = self.go("artifact:10=+3")  # level 5 needs 945 > 940
        self.assertEqual((res.open_steps, res.gate[:56]), (2, "locked (step to level 5: UnlockKnightLevel 945 is above 940"[:56]))
        self.assertEqual(self.go("artifact:10=+3")[1].cost, {(1001, 9): 50})  # the type-29 cost is unresolved
        self.assertTrue(self.go("artifact:10=+3")[1].unresolved)

    def test_default_season_artifact_uses_the_knight_level(self):
        _, res = self.go("artifact:20=+1", knight_level=300)
        self.assertEqual(res.gate, "open")
        _, res = self.go("artifact:20=+2", knight_level=300)  # level 3 needs 301
        self.assertEqual(res.open_steps, 1)
        self.assertTrue(res.gate.startswith("locked"))
        _, res = self.go("artifact:20=+1", knight_level=None)
        self.assertTrue(res.gate.startswith("not evaluated"))

    def test_played_and_absent_unlock(self):
        _, res = self.go("artifact:played=+1")
        self.assertEqual(res.artifact, {10: 3})
        d, res = self.go("artifact:30=+1", fairies={30: 1})  # no unlock rows: open
        self.assertEqual((res.gate, res.artifact), ("open", {30: 2}))

    def test_errors(self):
        for spec, ctx in (("artifact:99=+1", {}), ("artifact:10=+9", {}), ("artifact:played=+1", {"played_artifact": None}),
                          ("artifact:30=+1", {"fairies": {10: 2}})):  # lacks; past the table; no played; not owned
            with self.assertRaises(LeverError, msg=spec):
                self.go(spec, **ctx)


BUFF_CONFIG = {"season": 108, "phases": [{"phase": 1, "open": 0, "close": 10**9, "lines": [7]}],
               "buffs": {1: [{"days": 1, "id": 97, "param": 1}, {"days": 4, "id": 97, "param": 4}]}}


class Days(unittest.TestCase):
    def go(self, spec, buffs=(), **ctx):
        base = dict(season=108, now=0, buff_config=BUFF_CONFIG, stage_line=7)
        base.update(ctx)
        d, _, res = apply(make_data(buffs=buffs), make_roster(), parse(spec), RULES, make_ctx(**base))
        return d, res

    def test_a_new_row_changes_the_buff(self):
        d, res = self.go("days=+3", buffs=((97, 1),))  # day 1 -> day 4: param 4
        self.assertEqual([(b.id, b.params) for b in d.self.players[0].buffs], [(97, [4])])
        self.assertEqual((res.changes, res.cost, res.gate), (["days: the daily buff of 3 days later"], {}, "open"))

    def test_no_effect_is_valid_and_not_offered(self):
        for kw in ({"stage_line": 2}, {"buff_config": {**BUFF_CONFIG, "buffs": {}}}):
            d, res = self.go("days=+3", **kw)
            self.assertEqual((res.changes, res.note[:9]), ([], "no effect"))
        _, res = self.go("days=+1")  # day 1 -> 2: the same row
        self.assertTrue(res.note.startswith("no effect"))
        c = lv.candidates(make_data(), make_roster(), RULES, make_ctx(season=108, now=0, buff_config=BUFF_CONFIG, stage_line=2))
        self.assertTrue(all(s.startswith("days") for s, _ in c.skipped if s.startswith("days")))
        self.assertEqual([lv.text(x) for x in c.levers if x.kind == "days"], [])

    def test_needs_the_clock(self):
        with self.assertRaises(LeverError):
            apply(make_data(), make_roster(), parse("days=+1"), RULES, make_ctx())


TWO_PHASES = {"season": 108, "lines": [],
              "phases": [{"phase": 1, "open": 0, "close": 40 * 86400, "lines": [7]},
                         {"phase": 2, "open": 40 * 86400 + 1, "close": 80 * 86400, "lines": [8]}],
              # the buff rises only every 5 days: +1 day changes nothing on most days
              "buffs": {1: [{"days": d, "id": 97, "param": 1 + (d - 1) // 5} for d in range(1, 41, 5)],
                        2: [{"days": 1, "id": 97, "param": 1}]}}


class DaysBound(unittest.TestCase):
    """`cheapest`'s days family: bounded by the days left in the current phase, and +1 need not change anything."""

    def bound(self, day, **kw):
        base = dict(season=108, now=(day - 1) * 86400 + 7200, buff_config=TWO_PHASES, stage_line=7)
        base.update(kw)
        c = make_ctx(**base)
        return lv.max_open("days=+{n}", make_data(buffs=((97, 1),)), make_roster(), RULES, c), lv.days_left(c)

    def test_the_bound_is_the_days_left_in_the_current_phase(self):
        # phase 1 closes at the end of day 41 counted from 0; whole days from `now` to the close
        for day in (1, 4, 20, 38):
            n, _ = self.bound(day)
            self.assertEqual(n, (40 * 86400 - ((day - 1) * 86400 + 7200)) // 86400, day)
            self.assertGreater(n, 0)

    def test_it_is_not_cut_off_where_one_more_day_changes_nothing(self):
        n, _ = self.bound(4)  # day 4 to 5 is the same buff row: the old rule returned 0 here
        _, _, one = apply(make_data(buffs=((97, 1),)), make_roster(), parse("days=+1"), RULES,
                          make_ctx(season=108, now=3 * 86400 + 7200, buff_config=TWO_PHASES, stage_line=7))
        self.assertTrue(one.note.startswith("no effect"))
        self.assertGreater(n, 30)
        self.assertLess(n, lv.MAX_OPEN_LIMIT)

    def test_a_longer_wait_that_stays_in_the_phase_changes_the_buff(self):
        d, _, res = apply(make_data(buffs=((97, 1),)), make_roster(), parse(f"days=+{self.bound(4)[0]}"), RULES,
                          make_ctx(season=108, now=3 * 86400 + 7200, buff_config=TWO_PHASES, stage_line=7))
        self.assertEqual(res.changes, [f"days: the daily buff of {self.bound(4)[0]} days later"])

    def test_a_regular_line_offers_none(self):
        n, (m, why) = self.bound(4, stage_line=2)
        self.assertEqual((n, m), (0, 0))

    def test_an_unknown_phase_end_is_not_evaluated(self):
        for kw in ({"now": None}, {"buff_config": None}, {"now": 90 * 86400}):  # no clock, no config, no open phase
            n, (m, why) = self.bound(1, **kw)
            self.assertEqual((n, m), (0, None), kw)
            self.assertTrue(why)
        n, (m, why) = self.bound(50)  # the last phase has no end
        self.assertEqual((n, m, why), (0, None, "the last phase has no end"))


class Hero(unittest.TestCase):
    def roster(self):
        return {71: twi.FakeHero(71, epLevel=100)}

    def test_goes_through_what_if(self):
        ctx = make_ctx(knight_ep=100)
        d, r, res = apply(make_data(), self.roster(), parse("hero:71:epLevel=+10"), RULES, ctx)
        self.assertEqual(r[71].epLevel, 110)
        self.assertEqual(self.roster()[71].epLevel, 100)
        self.assertEqual(res.changes, ["hero: 1 field changes"])  # no hero id, no level
        self.assertTrue(any("71" in x for x in res.detail))
        self.assertEqual(res.cost, {(1001, 100000045): sum(range(101, 111))})

    def test_a_what_if_error_is_a_lever_error(self):
        for spec in ("hero:71:epLevel=9999", "hero:71:quality=99"):
            with self.assertRaises(LeverError, msg=spec):
                apply(make_data(), self.roster(), parse(spec), RULES, make_ctx())
        with self.assertRaises(LeverError):  # not in the roster
            apply(make_data(), {}, parse("hero:71:epLevel=+1"), RULES, make_ctx())
        with self.assertRaises(LeverError):  # no what_if rules loaded
            apply(make_data(), self.roster(), parse("hero:71:epLevel=+1"), make_rules(what_if=None), make_ctx())

    # the knight rule (hu_game_module3.lua 63346-63365, hu_game_common1.lua 396378-396393)
    def kroster(self, ep71=100, others=(100, 100)):
        r = {71: twi.FakeHero(71, epLevel=ep71)}
        r.update({t: twi.FakeHero(t, epLevel=e) for t, e in zip((1, 2, 3, 4, 5), others)})
        return r

    def gate(self, spec, roster=None, rules=None, **ctx):
        base = dict(knight_ep=100, knight_heroes=(71, 1, 2), phase_cap=960)
        base.update(ctx)
        return apply(make_data(), roster or self.kroster(), parse(spec), rules or RULES, make_ctx(**base))[2].gate

    def test_a_knight_hero_at_the_limit_is_open_and_one_above_is_locked(self):
        self.assertEqual(self.gate("hero:71:epLevel=+10"), "open")  # others' lowest 100 + gap 10
        self.assertEqual(self.gate("hero:71:epLevel=+11"), "locked (gap)")

    def test_the_lowest_knight_hero_may_rise_to_the_others_lowest_plus_the_gap(self):
        r = self.kroster(ep71=95, others=(100, 105))
        self.assertEqual(self.gate("hero:71:epLevel=+15", r), "open")  # 110 = 100 + 10
        self.assertEqual(self.gate("hero:71:epLevel=+16", r), "locked (gap)")

    def test_a_non_knight_hero_is_locked_for_any_step(self):
        self.assertEqual(self.gate("hero:71:epLevel=+1", knight_heroes=(1, 2)), "locked (not a knight hero)")
        self.assertEqual(self.gate("hero:71:epLevel=100", knight_heroes=(1, 2)), "open")  # not a rise

    def test_knight_not_open_is_unchanged_and_open(self):
        # ASSUMED: with the knight not open no rule limits a hero's epLevel
        self.assertEqual(self.gate("hero:71:epLevel=+50", knight_heroes=()), "open")

    def test_knight_heroes_unknown_is_not_evaluated(self):
        self.assertTrue(self.gate("hero:71:epLevel=+1", knight_heroes=None).startswith("not evaluated (the knight heroes"))
        self.assertTrue(self.gate("hero:71:epLevel=+1", roster={71: twi.FakeHero(71, epLevel=100)})
                        .startswith("not evaluated (a knight hero is not in the roster"))

    def test_the_cap_locks_and_an_unknown_cap_is_not_evaluated(self):
        r = self.kroster(ep71=950, others=(950, 950))
        self.assertEqual(self.gate("hero:71:epLevel=+10", r, knight_ep=950), "open")  # 960 = the phase cap
        self.assertEqual(self.gate("hero:71:epLevel=+10", r, knight_ep=950, phase_cap=955), "locked (cap)")
        self.assertTrue(self.gate("hero:71:epLevel=+1", r, knight_ep=950, phase_cap=None).startswith("not evaluated (the current"))
        self.assertEqual(self.gate("hero:71:epLevel=+10", r, knight_ep=950, rules=make_rules(knight_max_ep=955)),
                         "locked (cap)")

    def test_other_fields_and_a_lowered_epLevel_are_unaffected(self):
        self.assertEqual(self.gate("hero:71:quality=12", knight_heroes=(1, 2)), "open")
        self.assertEqual(self.gate("hero:71:epLevel=-5", knight_heroes=(1, 2)), "open")

    def test_epLevel_plus_another_field_still_has_the_gate(self):
        self.assertEqual(self.gate("hero:71:epLevel=+1,quality=12", knight_heroes=(1, 2)), "locked (not a knight hero)")

    def test_both_gates_closed_make_one_locked_text_with_the_resonance_reason_first(self):
        rules = make_rules()
        orig = what_if.apply

        def forged_shut(hero, edits, wr, wctx):
            h, ap = orig(hero, edits, wr, wctx)
            ap.forgeable = False
            return h, ap
        what_if.apply = forged_shut
        try:
            g = self.gate("hero:71:epLevel=+1", rules=rules, knight_heroes=(1, 2))
        finally:
            what_if.apply = orig
        self.assertEqual(g, "locked (not a knight hero; gem quality is not forgeable at the account's Idol Tower floor)")

    def test_max_open_of_a_hero_is_the_room_under_the_gap(self):
        m = lambda tid, r, **kw: lv.max_open(f"hero:{tid}:epLevel=+" + "{n}", make_data(), r, RULES,  # noqa: E731
                                              make_ctx(**{**dict(knight_ep=100, knight_heroes=(71, 1, 2)), **kw}))
        self.assertEqual(m(71, self.kroster()), 10)
        self.assertEqual(m(71, self.kroster(ep71=105)), 5)
        self.assertEqual(m(71, self.kroster(ep71=110)), 0)  # at the gap
        self.assertEqual(m(71, self.kroster(), knight_heroes=(1, 2)), 0)  # not a knight hero


class Candidates(unittest.TestCase):
    def run_(self, rules=None, data=None, **ctx):
        return lv.candidates(data or make_data(), make_roster(), rules or RULES, make_ctx(**ctx))

    def specs(self, c):
        return [lv.text(x) for x in c.levers]

    def test_default_set(self):
        s = self.specs(self.run_())
        self.assertEqual(s[:3], ["resonance=+5", "resonance=+10", "resonance=+20"])
        self.assertIn("gear:tank=max", s)
        self.assertIn("gear:all=max", s)
        self.assertIn("artifact:played=+1", s)
        self.assertIn("artifact:played=+2", s)  # the highest open level (level 4); +3 would close
        self.assertEqual(len(s), len(set(s)))

    def test_buyable_only_skips_what_the_balances_do_not_cover_and_off_behaves_as_before(self):
        poor = dict(balances={(1001, 7): 1})
        off = lv.candidates(make_data(), make_roster(), RULES, make_ctx(**poor))
        on = lv.candidates(make_data(), make_roster(), RULES, make_ctx(**poor), buyable_only=True)
        self.assertIn("resonance=+5", self.specs(off))
        self.assertNotIn("resonance=+5", self.specs(on))
        self.assertIn(("resonance=+5", "needs saving: the balances do not cover the cost"), on.skipped)
        self.assertEqual(len(off.levers), len(on.levers) + len([1 for _, w in on.skipped if w.startswith("needs saving")]))

    def test_buyable_only_skips_an_unresolved_cost(self):
        rules = make_rules(ep_total={n: [29, 1, n] for n in range(1, 801)})  # a CostGroup row is never priced
        off = lv.candidates(make_data(), make_roster(), rules, make_ctx())
        on = lv.candidates(make_data(), make_roster(), rules, make_ctx(), buyable_only=True)
        self.assertIn("resonance=+5", self.specs(off))
        self.assertIn(("resonance=+5", "cost not resolved"), on.skipped)

    def test_a_lever_priced_at_nothing_is_skipped(self):
        rules = make_rules(ep_total={n: [1001, 7, 5] for n in range(1, 801)})  # every level costs the same: no difference
        c = lv.candidates(make_data(), make_roster(), rules, make_ctx())
        self.assertNotIn("resonance=+5", self.specs(c))
        self.assertIn(("resonance=+5", "priced at nothing"), c.skipped)
        self.assertIn("gear:tank=max", self.specs(c))  # the other kinds are priced

    def test_days_costs_nothing_and_is_never_priced_at_nothing(self):
        ctx = make_ctx(season=108, now=0, buff_config=BUFF_CONFIG, stage_line=7)
        for only in (False, True):
            c = lv.candidates(make_data(), make_roster(), RULES, ctx, buyable_only=only)
            self.assertFalse([w for t, w in c.skipped if t.startswith("days") and w == "priced at nothing"])
            self.assertTrue([t for t in self.specs(c) if t.startswith("days")] or
                            [w for t, w in c.skipped if t.startswith("days")])

    def test_pets_blocked_by_the_gap_are_reported_not_dropped(self):
        c = self.run_()
        skipped = dict(c.skipped)
        self.assertNotIn("pet:1=+5", self.specs(c))
        self.assertTrue(skipped["pet:1=+5"].startswith("locked (step to level 12: gap limit 5 reached"))
        self.assertIn("pet:1=+10", skipped)
        self.assertIn("pet:2=+5", self.specs(c))  # the lowest pet is open

    def test_at_the_cap_fewer_never_past(self):
        c = self.run_(phase_cap=706)
        self.assertEqual([x for x in self.specs(c) if x.startswith("resonance")], ["resonance=+5"])
        self.assertTrue(dict(c.skipped)["resonance=+10"].startswith("locked (level 710 is above the cap 706"))
        c = self.run_(phase_cap=700)
        self.assertEqual([x for x in self.specs(c) if x.startswith("resonance")], [])
        self.assertEqual(len([s for s, _ in c.skipped if s.startswith("resonance")]), 3)

    def test_gear_with_nothing_open_is_skipped(self):
        rules = make_rules(forge_level={x: 1 for x in range(1, 801)})
        c = self.run_(rules=rules)
        self.assertNotIn("gear:tank=max", self.specs(c))
        self.assertEqual(dict(c.skipped)["gear:tank=max"], "no step open")

    def test_jobs_and_camps_limit_the_list(self):
        c = lv.candidates(make_data(), make_roster(), RULES, make_ctx(), jobs=[], camps=[2])
        s = self.specs(c)
        self.assertFalse(any(x.startswith("gear:t") for x in s))
        self.assertFalse(any(x.startswith("pet:1") for x in s))
        self.assertIn("pet:2=+5", s)

    def test_a_missing_camp_or_artifact_is_not_offered(self):
        c = lv.candidates(make_data(pets=(), fairies=()), make_roster(), RULES, make_ctx(fairies={}), camps=[1])
        self.assertTrue(any(s == "pet:1=+5" for s, _ in c.skipped))
        self.assertFalse(any(s.startswith("artifact") for s in self.specs(c) + [x for x, _ in c.skipped]))

    def test_duplicates_are_rejected(self):
        with self.assertRaises(LeverError):
            lv.parse_all(["resonance=+5", "gear:tank=max", "resonance=+5"])
        with self.assertRaises(LeverError):
            lv.parse_all(["gear:1=+2", "gear:tank=+2"])
        self.assertEqual(len(lv.parse_all(["resonance=+5", "resonance=+10"])), 2)


class Purity(unittest.TestCase):
    def test_inputs_are_never_mutated(self):
        data, roster = make_data(), make_roster()
        before = (data.state(), {t: h.state() for t, h in roster.items()})
        for s in ("none", "resonance=+5", "gear:tank=+2", "gear:all=max", "basegear:soldier=+1", "pet:1=+1",
                  "artifact:10=+1", "days=+3"):
            d, r, res = apply(data, roster, parse(s), RULES,
                              make_ctx(season=108, now=0, buff_config=BUFF_CONFIG, stage_line=7))
            self.assertIsNot(d, data)
            self.assertIsNot(r, roster)
            self.assertIsInstance(res, Result)
        self.assertEqual((data.state(), {t: h.state() for t, h in roster.items()}), before)

    def test_none_changes_nothing(self):
        d, r, res = apply(make_data(), make_roster(), parse("none"), RULES, make_ctx())
        self.assertEqual((d.state(), res.changes, res.cost, res.gate), (make_data().state(), [], {}, "open"))
        self.assertEqual({t: h.state() for t, h in r.items()}, {t: h.state() for t, h in make_roster().items()})


class RealConfig(unittest.TestCase):
    def test_every_forging_level_has_a_priced_row_in_every_chain(self):
        from gamelab.sim import host
        if not host.available():
            self.skipTest("no decoded pack")
        lua = host.new_runtime()
        host.load(lua)
        rules = lv.load_rules(lua)
        c = rules.ep_gear
        levels = sorted(set(rules.forge_level.values()))
        good = total = 0
        for root in c.roots():
            at, cur = {}, root
            while cur is not None:
                at.setdefault(c.rows[cur].require, c.rows[cur].cost)
                cur = c.next(cur)
            for level in levels:
                total += 1
                good += bool(at.get(level))
        print(f"forging levels with a priced row in each chain: {good} of {total} ({len(levels)} levels, "
              f"{len(c.roots())} chains)")
        self.assertEqual((good, total), (3492, 3492))

    def test_every_next_row_resolves(self):
        from gamelab.sim import host
        if not host.available():
            self.skipTest("no decoded pack")
        lua = host.new_runtime()
        host.load(lua)
        rules = lv.load_rules(lua)
        c = rules.ep_gear
        pointing = [rid for rid, r in c.rows.items() if r.nxt]
        good = 0
        for rid in pointing:
            n = c.next(rid)
            a, b = c.rows[rid], c.rows.get(n)
            good += bool(b and (b.job, b.pos) == (a.job, a.pos) and b.require > a.require)
        self.assertEqual((good, len(pointing)), (6912, 6912), f"{good} of {len(pointing)}")
        self.assertEqual(c.broken(), [])
        self.assertEqual(len(c.roots()), 36)
        self.assertEqual(rules.base_gear.broken(), [])
        self.assertGreater(rules.ep_max, 0)
        self.assertTrue(rules.knight_max_ep and rules.equip_upgrade and rules.phases)
        # pets, artifacts: the tables load and every PhaseUnlockCondition text is in the grammar
        self.assertTrue(rules.pet_levels and rules.pet_phases and rules.fairy_info and rules.fairy_levels)
        texts = {c for _, c in rules.pet_phases.values()}
        self.assertEqual([c for c in texts if lv.eval_condition(c, 1) is None], [])
        self.assertEqual(rules.default_season, 1)


# ---- step 8: hero quality, awakening and mastery costs, hero candidates, step families ----------------------------

HERO_ROWS = {("quality", 71, 12): [1, 900003, 3], ("quality", 71, 13): [1, 900003, 5],
             ("quality", 71, 14): [29, 77, 700], ("quality", 71, 15): [1, 900003, 1, 1, 9, 9],
             ("masteryLevel", 71, 1): [], ("masteryLevel", 71, 2): [1, 900001, 7],
             ("masteryLevel", 71, 3): [1, 900001, 8], ("awakenLevel", 71, 1): [1, 900002, 6, 1001, 7, 50]}


def hero_cost(kind, hero, level):
    return HERO_ROWS.get((kind, hero, level))


class HeroSteps(unittest.TestCase):
    def apply_(self, spec, rules=None, hero_=None, **ctx):
        roster = {71: hero_ or twi.FakeHero(71, epLevel=100, quality=11)}
        return apply(make_data(), roster, parse(spec), rules or make_rules(hero_cost=hero_cost),
                     make_ctx(knight_ep=100, **ctx))[2]

    def test_a_quality_rise_is_the_sum_of_its_step_rows(self):
        res = self.apply_("hero:71:quality=13")
        self.assertEqual(res.cost, {(1, 900003): 3 + 5})
        self.assertEqual(res.unresolved, [])

    def test_mastery_and_awakening_rows_may_be_several_triples_or_free(self):
        res = self.apply_("hero:71:masteryLevel=3")
        self.assertEqual(res.cost, {(1, 900001): 15})  # level 1 is free: an empty row, not a missing one
        self.assertEqual(res.unresolved, [])
        res = self.apply_("hero:71:quality=13,awakenLevel=1")
        self.assertEqual(res.cost, {(1, 900003): 8, (1, 900002): 6, (1001, 7): 50})

    def test_a_missing_row_stays_unresolved(self):
        res = self.apply_("hero:71:awakenLevel=2", hero_=twi.FakeHero(71, quality=13))  # no Awake row for level 2
        self.assertTrue(any("awakenLevel step 2: no cost row" in u for u in res.unresolved))
        res = self.apply_("hero:71:quality=12", hero_=twi.FakeHero(71, quality=11), rules=make_rules(hero_cost=lambda *a: None))
        self.assertTrue(any("quality step 12: no cost row" in u for u in res.unresolved))

    def test_a_quality_row_that_is_not_one_triple_is_unresolved_but_a_mastery_row_may_be_longer(self):
        res = self.apply_("hero:71:quality=15", hero_=twi.FakeHero(71, quality=14), rules=make_rules(hero_cost=hero_cost))
        self.assertTrue(any("quality step 15: no cost row" in u for u in res.unresolved))
        self.assertEqual(res.cost, {})

    def test_a_cost_group_row_stays_unresolved(self):
        res = self.apply_("hero:71:quality=14", hero_=twi.FakeHero(71, quality=13))
        self.assertEqual(res.cost, {})
        self.assertTrue(any("(CostGroup)" in u for u in res.unresolved))
        self.assertIsNone(what_if.affordable(res, make_ctx().balances))

    def test_without_the_rows_the_old_unresolved_line_stays(self):
        res = self.apply_("hero:71:quality=13", rules=make_rules())
        self.assertIn("quality cost not resolved", res.unresolved)

    def test_a_field_that_did_not_rise_costs_nothing(self):
        res = self.apply_("hero:71:epLevel=+1,quality=11")
        self.assertEqual(set(res.cost), {(1001, 100000045)})
        self.assertEqual(res.unresolved, [])

    def test_price_hero_adds_to_what_ifs_cost(self):
        old, new = twi.FakeHero(71, quality=11), twi.FakeHero(71, quality=12)
        cost, un = lv.price_hero({(1001, 5): 7}, ["quality cost not resolved", "gem x"], old, new, make_rules(hero_cost=hero_cost))
        self.assertEqual((cost, un), ({(1001, 5): 7, (1, 900003): 3}, ["gem x"]))


class HeroCandidates(unittest.TestCase):
    def cands(self, tids=(71,), balances=None, hero_=None, **kw):
        ctx = make_ctx(knight_ep=100, knight_heroes=(71,), **({"balances": balances} if balances is not None else {}))
        roster = {71: hero_ or twi.FakeHero(71, epLevel=100, quality=11)}
        return lv.hero_candidates(make_data(), roster, make_rules(**{"hero_cost": hero_cost, **kw}), ctx, tids)

    def test_only_steps_that_are_open_and_buyable_now_are_offered(self):
        rich = {(1001, 100000045): 10**9, (1, 900001): 10**6, (1, 900003): 10**6, (1001, 100000001): 10**9}
        c = self.cands(balances=rich)
        texts = [lv.text(x) for x in c.levers]
        self.assertIn("hero:71:epLevel=+2", texts)
        self.assertIn("hero:71:quality=12", texts)
        for t in texts:
            self.assertTrue(t.startswith("hero:71:"))
        poor = self.cands(balances={})
        self.assertEqual([lv.text(x) for x in poor.levers], ["hero:71:exclusiveActivated=1"])  # the one free step
        self.assertTrue(any("needs saving" in why for _, why in poor.skipped))
        self.assertEqual(len(poor.levers) + len(poor.skipped), len(c.levers) + len(c.skipped))  # nothing dropped silently

    def test_a_non_knight_hero_offers_no_epLevel_lever_and_each_is_skipped_with_its_reason(self):
        rich = {(1001, 100000045): 10**9}
        roster = {71: twi.FakeHero(71, epLevel=100, quality=11), 1: twi.FakeHero(1, epLevel=100)}
        ctx = make_ctx(knight_ep=100, knight_heroes=(1,), balances=rich)
        c = lv.hero_candidates(make_data(), roster, make_rules(hero_cost=hero_cost), ctx, (71,))
        self.assertFalse([x for x in c.levers if "epLevel" in lv.text(x)])
        skipped = [(t, why) for t, why in c.skipped if "epLevel" in t]
        self.assertTrue(skipped)
        self.assertTrue(all(why == "locked (not a knight hero)" for _, why in skipped))

    def test_a_hero_lever_priced_at_nothing_is_skipped(self):
        import dataclasses
        free = dataclasses.replace(twi.make_rules(), ep_cost=lambda n: [])  # a level the config prices at nothing
        c = self.cands(what_if=free, balances={(1001, 100000045): 10**9})
        self.assertIn(("hero:71:epLevel=+2", "priced at nothing"), c.skipped)
        self.assertNotIn("hero:71:epLevel=+2", [lv.text(x) for x in c.levers])

    def test_an_unresolved_cost_is_skipped_with_its_reason(self):
        c = self.cands(balances={(1001, 100000045): 10**9}, hero_=twi.FakeHero(71, quality=12),
                       hero_cost=lambda *a: None)
        self.assertTrue(any(t == "hero:71:quality=13" and why == "cost not resolved" for t, why in c.skipped))
        self.assertNotIn("hero:71:quality=13", [lv.text(x) for x in c.levers])

    def test_a_hero_not_on_the_roster_or_in_the_rules_adds_nothing(self):
        self.assertEqual(self.cands(tids=(999,)).levers, [])
        self.assertEqual(lv.hero_candidates(make_data(), {}, make_rules(), make_ctx(), (71,)).levers, [])
        self.assertEqual(lv.hero_candidates(make_data(), {71: twi.FakeHero(71)}, make_rules(what_if=None), make_ctx(),
                                            (71,)).levers, [])

    def test_the_default_candidates_have_no_hero_lever(self):
        self.assertFalse([x for x in lv.candidates(make_data(), make_roster(), RULES, make_ctx()).levers
                          if x.kind == "hero"])


class Families(unittest.TestCase):
    def test_the_families_and_their_templates(self):
        t = lv.family_templates(make_data(), make_ctx(), jobs={1}, camps={2}, heroes=(71,))
        self.assertEqual(t, ["resonance=+{n}", "gear:all=max", "gear:tank=max", "pet:2=+{n}", "artifact:played=+{n}",
                             "days=+{n}", "hero:71:epLevel=+{n}"])
        self.assertNotIn("artifact:played=+{n}", lv.family_templates(make_data(), make_ctx(played_artifact=None)))

    def test_max_open_stops_at_the_table_end_and_at_a_closed_gate(self):
        ctx = make_ctx()
        m = lambda tmpl, **kw: lv.max_open(tmpl, make_data(), make_roster(), RULES, make_ctx(**kw))  # noqa: E731
        self.assertEqual(m("resonance=+{n}"), 100)  # table ends at 800, knight 700
        self.assertEqual(m("resonance=+{n}", phase_cap=730), 30)  # the gate closes above the cap
        self.assertEqual(m("resonance=+{n}", phase_cap=700), 0)  # nothing open: the family is not offered
        self.assertEqual(m("resonance=+{n}", rule={"UseEpGrowth": False}), 0)
        self.assertEqual(m("gear:tank=+{n}"), 0)  # +1 lands off the forging level: locked
        self.assertEqual(m("days=+{n}"), 0)  # no buff config: an error, not a step

    def test_max_open_of_the_forge_is_one_or_nothing(self):
        m = lambda tmpl, rules=RULES, **kw: lv.max_open(tmpl, make_data(), make_roster(), rules, make_ctx(**kw))  # noqa: E731
        self.assertEqual(m("gear:tank=max"), 1)
        self.assertEqual(m("gear:all=max"), 1)
        self.assertEqual(m("gear:tank=max", make_rules(forge_level={x: 1 for x in range(1, 801)})), 0)  # all at the level
        self.assertEqual(m("gear:tank=max", knight_heroes=None), 0)

    def test_max_open_never_passes_the_limit(self):
        self.assertEqual(lv.max_open("resonance=+{n}", make_data(), make_roster(), RULES, make_ctx(), limit=16), 16)

    def test_every_step_up_to_the_max_is_open_and_the_next_is_not(self):
        m = lv.max_open("resonance=+{n}", make_data(), make_roster(), RULES, make_ctx(phase_cap=737))
        for n in (m, m - 1, 1):
            self.assertEqual(apply(make_data(), make_roster(), parse(f"resonance=+{n}"), RULES,
                                   make_ctx(phase_cap=737))[2].gate, "open")
        self.assertNotEqual(apply(make_data(), make_roster(), parse(f"resonance=+{m + 1}"), RULES,
                                  make_ctx(phase_cap=737))[2].gate, "open")


if __name__ == "__main__":
    unittest.main()
