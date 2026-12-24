import unittest

from gamelab.sim import host, rules_hit as R


def draws(*rs):
    return iter(rs).__next__  # StopIteration if a stage draws more than expected


def units():
    """The hand-computed example (IMPORTED, combat_formulas.md section 13): synthetic numbers, no game data."""
    src = {"attribs": {"ATK": 1000, "CRIT": 20, "DmgP": 10}, "level": 100, "camp": "player"}
    dfn = {"attribs": {"HP": 10000, "ARM": 500, "RES": 5}, "hp": 10000, "camp": "enemy"}
    ctx = {"mode_category": "Wild", "pattern": None, "hex_distance": 1, "unit_tags": {}}
    return src, dfn, ctx


class Synthetic(unittest.TestCase):
    def test_worked_example(self):
        src, dfn, ctx = units()
        dmg = R.power(1.2, "ATK", src, basic=False)
        self.assertEqual(dmg, 1416)
        dmg, is_crit = R.crit(dmg, dfn, src, ctx, draws(0.10))
        self.assertEqual((dmg, is_crit), (2124, True))
        dmg = R.up_rule(dmg, "AD", dfn, src, ctx, draws(0.80))
        self.assertEqual(dmg, 2371.446)  # 2155.8599999999997 after the spread, then x1.1 for DmgP
        self.assertEqual(R.down_rule(dmg, dfn, src, ctx), dmg)  # adjacent, DmgP - DmgD > 0
        self.assertEqual(R.defence(dmg, "AD", dfn, src), 948.5784)  # x 1000 / (1000 + 3 * 500)

    def test_power_without_plus_attr_keeps_the_level_terms(self):
        unit = {"attribs": {"ATK": 1000}, "level": 100}
        self.assertEqual(R.power(1.2, None, unit, basic=False), 1.2 * 30 + 1.2 * 1.5 * 100)  # nil: attribute reads 0
        self.assertEqual(R.power(1.2, "", unit, basic=False), 0)  # empty string: no power
        self.assertEqual(R.power(0, "ATK", unit, basic=False), 0)
        self.assertEqual(R.power(1.2, None, unit, basic=True), 0)  # basic: no level terms, no attribute

    def test_take_damage_wheel_coefficient(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1}])[0]
        up = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "wheel_coef": 1.2}])[0]
        down = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "wheel_coef": 0.8}])[0]
        self.assertAlmostEqual(up / plain, 1.2)  # above 1: applied once, after OnDamagedMulti
        self.assertAlmostEqual(down / plain, 0.8)  # below 1: applied once, after OnDamagedDivision
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "wheel_coef": 1}])[0],
                         plain)
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "wheel_coef": 0}]),
                         (0, None))  # a zero coefficient is applied, not treated as absent
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "wheel_coef": False}])[0],
                         plain)  # the recorder's "no coefficient"

    def test_take_damage_lion_last_stand(self):
        src, dfn, ctx = units()
        dfn["hp"] = 100  # any real hit is lethal here
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "lion_uses": 1}]),
                         (0, None))
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "lion_uses": 0}])[0], 100)
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "lion_uses": False}])[0],
                         100)

    def test_take_damage_lady_multiplier(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1}], [])[0]
        boosted = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1, "lady_mult": 1.3}], [])[0]
        self.assertAlmostEqual(boosted / plain, 1.3)
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1, "lady_mult": False}], [])[0],
                         plain)  # conditions not met

    def test_take_damage_freysiea_haste_factor(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1}], [])[0]
        up = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5),
                           [{"s": 1, "frey_multi": 1.2, "frey_division": False}], [])[0]
        down = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5),
                             [{"s": 1, "frey_multi": False, "frey_division": 0.9}], [])[0]
        self.assertAlmostEqual(up / plain, 1.2)
        self.assertAlmostEqual(down / plain, 0.9)
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "frey_multi": 1.2}])[0],
                         plain)  # only the attacker's buffs: on the defender it changes nothing

    def test_take_damage_windspecter_down_rule_factor(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [])[0]
        scaled = R.take_damage(1416, "AD", dict(dfn, down_pre=0.7), src, ctx, draws(0.5, 0.5), [], [])[0]
        self.assertAlmostEqual(scaled / plain, 0.7)  # the down rule and defence are linear in dmg here
        self.assertEqual(R.take_damage(1416, "AD", dict(dfn, down_pre=False), src, ctx, draws(0.5, 0.5), [], [])[0],
                         plain)

    def test_take_damage_specter_buff(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1}])[0]
        cut = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [],
                            [{"s": 1, "specter_type": "AD", "specter_cdv": 0.8}])[0]
        self.assertAlmostEqual(cut / plain, 0.2)  # the defence step is linear in dmg, so the ratio carries through
        other = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [],
                              [{"s": 1, "specter_type": "AP", "specter_cdv": 0.8}])[0]
        self.assertEqual(other, plain)  # only hits of the buff's own type

    def test_take_damage_magicarcher_bird_multiplier(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1}], [])[0]
        boosted = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1, "archer_mult": 1.25}], [])[0]
        self.assertAlmostEqual(boosted / plain, 1.25)
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1, "archer_mult": False}],
                                       [])[0], plain)  # not a basic skill
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "archer_mult": 1.25}])[0],
                         plain)  # a Make* hook: only the attacker's buffs

    def test_take_damage_camp_monster_cut(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AP", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1}])[0]
        cut = R.take_damage(1416, "AP", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "camp_cut": 0.3}])[0]
        self.assertAlmostEqual(cut / plain, 0.7)  # any damage type
        self.assertEqual(R.take_damage(1416, "AP", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "camp_cut": False}])[0],
                         plain)  # same camp or the mode's core unit

    def test_take_damage_fireblade_stand(self):
        src, dfn, ctx = units()
        dfn["hp"] = 100  # any real hit is lethal here
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "fireblade_stand": True}]),
                         (0, None))
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [],
                                       [{"s": 1, "fireblade_stand": False}])[0], 100)
        dfn["hp"] = 10000  # not lethal: the default result
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [])[0]
        stand = [{"s": 1, "fireblade_stand": True}]
        dfn["hp"] = plain + 1  # dmg == hp - 1: cut
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], stand), (0, None))
        dfn["hp"] = plain + 2  # dmg == hp - 2: not cut
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], stand)[0], plain)
        dfn["hp"] = 10000
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [],
                                       [{"s": 1, "fireblade_stand": True}])[0], plain)

    def test_lock_hp_modes(self):
        # lock (wheel_common_lockhp, wheel_1809): never below share x HP; 0 once at or under it
        self.assertEqual(R.lock_hp(100, "lock", 0.7, 9000, 10000), 100)  # 9000 - 7000 = 2000 left above the line
        self.assertEqual(R.lock_hp(2500, "lock", 0.7, 9000, 10000), 2000)  # capped at hp - HP x share
        self.assertEqual(R.lock_hp(100, "lock", 0.7, 7000, 10000), 0)  # share >= hp/HP
        # keep (wheel_common_keephp): scaled by how close hp/HP is to share, then capped at hp - HP x share x 0.5
        self.assertEqual(R.lock_hp(100, "keep", 0.5, 5700, 10000), 100 * 0.2)  # 0.5 >= 0.57 - 0.1, not >= 0.57 - 0.05
        self.assertEqual(R.lock_hp(100, "keep", 0.5, 9000, 10000), 100)  # hp/HP 0.9: no step holds
        self.assertEqual(R.lock_hp(100, "keep", 0.5, 8400, 10000), 100 * 0.9)  # 0.5 >= 0.84 - 0.35
        self.assertEqual(R.lock_hp(100, "keep", 0.5, 2500, 10000), 0)  # 0.5 >= 0.25 x 2
        self.assertEqual(R.lock_hp(8500, "keep", 0.2, 9000, 10000), 8000)  # capped at 9000 - 10000 x 0.1

    def test_take_damage_wheel_hp_lock(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [])[0]
        dfn["hp"] = 7000 + plain / 2  # the hit would take hp under 0.7 x HP
        lock = [{"s": 1, "lock_hp": {"mode": "lock", "share": 0.7}}]
        self.assertAlmostEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], lock)[0], plain / 2)
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1, "lock_hp": False}])[0],
                         plain)  # lockhp_end set: the default result
        dfn["hp"] = 7000
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], lock), (0, None))
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1, "lock_hp": lock[0]["lock_hp"]}],
                                       [])[0], plain)  # an On* hook: only the defender's buffs

    def test_take_damage_wheel_1949_multi_off(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [{"s": 1}])[0]
        up = [{"s": 1, "wheel_coef": 1.2, "wheel_multi_off": True}]
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], up)[0], plain)
        down = [{"s": 1, "wheel_coef": 0.8, "wheel_multi_off": True}]  # only the Multi hook is off
        self.assertAlmostEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], down)[0] / plain, 0.8)

    def test_take_damage_greenmage_multiplier(self):
        src, dfn, ctx = units()
        plain = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1}], [])[0]
        boosted = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1, "green_mult": 1.12}], [])[0]
        self.assertAlmostEqual(boosted / plain, 1.12)
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [{"s": 1, "green_mult": False}],
                                       [])[0], plain)  # not a basic skill

    def test_take_damage_wheel_1304_crit_wrapper(self):
        src, dfn, ctx = units()

        def rest(dmg):  # the stages after the crit, no buffs; up rule draws 0.80
            dmg = R.up_rule(dmg, "AD", dfn, src, ctx, draws(0.80))
            return R.defence(R.down_rule(dmg, dfn, src, ctx), "AD", dfn, src)

        def td(add, crit_arg=None, d=dfn):
            return R.take_damage(1416, "AD", dict(d, crit_add=add), src, ctx, draws(0.10, 0.80), [], [], crit_arg)

        off = {"manual": False, "second": False}
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.10, 0.80), [], []), (rest(2124), True))
        self.assertEqual(td(False), (rest(2124), True))  # not wrapped: the default, the roll's flag
        self.assertEqual(td(off), (rest(2124), False))  # wrapped: damage as rolled (crit 2124), flag = crit_arg (nil)
        self.assertEqual(td({"manual": True, "second": False}), (rest(2124 + 10000 * 0.15), False))
        self.assertEqual(td({"manual": True, "second": True}), (rest(2124 + 10000 * 0.15 + 10000 * 0.3), False))
        self.assertEqual(td(off, 0)[1], True)  # crit_arg 0 is truthy in Lua (and adds 0 crit chance)
        self.assertEqual(td(off, False)[1], False)
        self.assertEqual(td(off, True), (rest(2124), True))  # true forces the crit in the default too
        low = dict(dfn, hp=100)  # a lethal hit: lost = hp whatever the add
        self.assertEqual(td({"manual": True, "second": False}, d=low)[0], 100)
        self.assertEqual(R.take_damage(0, "AD", dict(dfn, crit_add=off), src, ctx, draws(), [], []), (0, None))

    def test_crit_is_strictly_greater(self):
        src, dfn, ctx = units()  # p = 20/100 - 5/100 = 0.15000000000000002 in doubles
        self.assertTrue(R.crit(1, dfn, src, ctx, draws(0.15))[1])
        self.assertFalse(R.crit(1, dfn, src, ctx, draws(0.16))[1])

    def test_pve_enemy_crit_and_organ(self):
        src, dfn, ctx = units()
        src["camp"], ctx["mode_category"] = "enemy", "Stage"
        self.assertEqual(R.crit(100, dfn, src, ctx, draws(0.0)), (103.0, True))
        ctx["pattern"] = "Organ"  # no draw, no random crit
        self.assertEqual(R.crit(100, dfn, src, ctx, draws()), (100, False))

    def test_lancer_crit_coefficient(self):
        """Heroes/lancer.lua Atk3_GetDmgCritical (src["lancer_rate"] = SArg0, set when it applies): the coefficient is
        1.5 + clamp(CritP - CritD + min(max(CRIT - RES, 0), 1) x SArg0 x 100, -0.3, 1.5); False passes to the default."""
        src, dfn, ctx = units()  # CRIT 20, RES 5: p = 0.15
        src["attribs"]["CritP"], dfn["attribs"]["CritD"] = 30, 10
        self.assertAlmostEqual(R.crit(100, dfn, dict(src, lancer_rate=0.016), ctx, draws(0.0))[0], 194.0)  # 1.5+.2+.24
        self.assertAlmostEqual(R.crit(100, dfn, dict(src, lancer_rate=False), ctx, draws(0.0))[0], 170.0)  # default
        self.assertAlmostEqual(R.crit(100, dfn, dict(src, lancer_rate=1), ctx, draws(0.0))[0], 300.0)  # d capped at 1.5
        self.assertAlmostEqual(R.crit(100, dfn, dict(src, lancer_rate=0.016), ctx, draws(0.9))[0], 100.0)  # no crit
        src["camp"], ctx["mode_category"] = "enemy", "Stage"  # the wrapper has no PVE 1.03 case
        self.assertAlmostEqual(R.crit(100, dfn, dict(src, lancer_rate=0.016), ctx, draws(0.0))[0], 194.0)
        self.assertEqual(R.crit(100, dfn, dict(src, lancer_rate=False), ctx, draws(0.0))[0], 103.0)

    def test_stage_replay_ports_lancer_wrapper(self):
        """check_hits.replay on a CalDmgCritical stage record whose attacker has its own GetDmgCritical: replayed when
        the recorder set lancer_rate (the ported wrapper), skipped with an exact reason when it did not."""
        from tools import check_hits as C
        src, dfn, ctx = units()
        ctx["unit_tags"] = {}
        src.update(own_crit=True, camp="player")
        src["attribs"]["CritP"], dfn["attribs"]["CritD"] = 30, 10
        rec = lambda s: {"stage": "CalDmgCritical", "dfn": dfn, "src": s, "ctx": ctx, "dmg": 100, "surely": False,
                         "draws": [0.0], "out": 194.0, "flag": True}
        self.assertEqual(C.replay(rec(dict(src, lancer_rate=0.016)))[0], "match")
        self.assertEqual(C.replay(rec(dict(src, lancer_rate=0.016, own_crit=True)) | {"out": 170.0})[0], "differ")  # mutation
        self.assertEqual(C.replay(rec(src)), ("skipped", "GetDmgCritical overridden by something other than lancer.Atk3_GetDmgCritical"))

    def test_holy_ignores_defence_and_ranged_hits_meet_block(self):
        src, dfn, ctx = units()
        self.assertEqual(R.defence(500.0, "Holy", dfn, src), 500.0)
        dfn["attribs"]["BLOCK"], ctx["hex_distance"] = 95, 2  # BLOCK capped at 90%
        self.assertEqual(R.down_rule(1000.0, dfn, src, ctx), 100.0)

    def test_untraced_paths_refuse(self):
        src, dfn, ctx = units()
        src["modeLevelSuppressCoef"] = 1
        with self.assertRaises(R.Unsupported):
            R.up_rule(1.0, "AD", dfn, src, ctx, draws(0.5))


    def test_buff_hooks(self):
        self.assertAlmostEqual(R.buff_make_multi(100, 0.5, 1.2), 160)  # 1 + 0.5 * 1.2
        self.assertEqual(R.buff_make_multi(100, -0.5, 1), 100)  # a Multi never lowers damage
        self.assertEqual(R.buff_on_multi(100, 0.25), 125)
        self.assertAlmostEqual(R.buff_division(100, 0.3), 70)
        self.assertEqual(R.buff_division(100, 1.5), 0)
        self.assertAlmostEqual(R.buff_on_division(100, 0.5, 2), 20)  # 1 - 1.0 floored at 20% kept
        self.assertAlmostEqual(R.buff_on_division(100, 0.9, 1), 10)  # one buff alone may cut deeper than 20%
        self.assertEqual(R.buff_on_division(100, -0.5, 1), 100)  # never raises

    def test_shield(self):
        self.assertEqual(R.buff_shield(100, "AD", 30, "common"), (70, -70, 30))  # broken: overflow passes on
        self.assertEqual(R.buff_shield(20, "AP", 30, "common"), (0, 10, 20))
        self.assertEqual(R.buff_shield(20, "AP", 30, "AD"), (20, 30, 0))  # typed shield, other type
        self.assertEqual(R.buff_shield(20, "Holy", 30, "common"), (20, 30, 0))  # Holy ignores shields
        self.assertEqual(R.buff_shield(20, "AD", 0, "common"), (20, 0, 0))

    def test_support_coef(self):
        owner, caster = {"attribs": {"HEAL": 50, "ONLYHEAL": 10}}, {"attribs": {"CURE": 20}}
        self.assertEqual(R.support_coef(owner, caster, "buff", 0, 0), 1)
        self.assertEqual(R.support_coef(owner, caster, "heal", 0, 0), (1.5 + 0.1) * 1.2)
        self.assertEqual(R.support_coef(owner, None, "shield", 0, 0), 1.5)
        self.assertEqual(R.support_coef(owner, caster, "buff", 300, 0), 2.5)  # team term capped at +1.5
        self.assertAlmostEqual(R.support_coef(owner, caster, "buff", 0, 200), 0.02)  # and at -0.98


    def test_take_damage_composes_the_stages(self):
        src, dfn, ctx = units()
        buff = {"s": 1, "MakeDmgMulti": 0.2}
        shield = {"s": 1, "shield": 300, "ShieldType": "common", "TakeDmgDivision": 0.5}
        lost, is_crit = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.10, 0.80), [buff], [shield])
        dmg, c = R.crit(1416, dfn, src, ctx, draws(0.10))
        dmg = R.buff_make_multi(dmg, 0.2, 1)
        dmg = R.up_rule(dmg, "AD", dfn, src, ctx, draws(0.80))
        dmg = R.buff_on_division(dmg, 0.5, 1)
        dmg = R.defence(R.down_rule(dmg, dfn, src, ctx), "AD", dfn, src) - 300
        self.assertEqual((lost, is_crit), (dmg, c))
        self.assertEqual(R.take_damage(0, "AD", dfn, src, ctx, draws(), [], []), (0, None))  # no draw at all
        big = {"s": 1, "shield": 10 ** 9, "ShieldType": "common"}
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.10, 0.80), [], [big]), (0, None))
        dfn["hp"] = 5
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.10, 0.80), [], [])[0], 5)  # min(hp, dmg)

    def test_immunity_gate(self):
        src, dfn, ctx = units()
        src["foecamp"] = "enemy"  # the attacker's foes are the defender's camp
        no = {"invulnerable": False, "compatible": False, "pimu": False, "mimu": False, "himu": False}

        def gate(dtype, attacker=src, camp="enemy", **flags):
            return R.immune(dtype, dict(dfn, camp=camp, imu=dict(no, **flags)), attacker)

        self.assertIsNone(gate("AD"))
        self.assertEqual(gate("AD", invulnerable=True), "invulnerable")  # from an enemy: always
        self.assertEqual(gate("AD", invulnerable=True, compatible=True), "invulnerable")
        ally = dict(src, foecamp="player")
        self.assertEqual(gate("AD", ally, invulnerable=True), "invulnerable")  # not compatible: from anyone
        self.assertIsNone(gate("AD", ally, invulnerable=True, compatible=True))  # compatible: allies get through
        self.assertIsNone(gate("AD", None, invulnerable=True, compatible=True))  # so does a hit with no attacker
        self.assertEqual(gate("AD", ally, "neutral", invulnerable=True, compatible=True), "invulnerable")
        self.assertEqual(gate("AD", ally, invulnerable=True, compatible=True, pimu=True), "imu")  # then the type check
        for dtype, flag in (("AD", "pimu"), ("AP", "mimu"), ("Holy", "himu")):
            self.assertEqual(gate(dtype, **{flag: True}), "imu")
            other = {"AD": "AP", "AP": "Holy", "Holy": "AD"}[dtype]
            self.assertIsNone(gate(other, **{flag: True}))  # each flag blocks only its own type
        self.assertIsNone(gate(None, pimu=True, mimu=True, himu=True))  # an untyped hit passes
        # take_damage returns before the crit roll: no draw, no bCrit
        self.assertEqual(R.take_damage(1416, "AP", dict(dfn, imu=dict(no, mimu=True)), src, ctx, draws(), [], []),
                         (0, None))
        self.assertEqual(R.take_damage(1416, "AD", dict(dfn, imu=dict(no, invulnerable=True)), src, ctx, draws(), [],
                                       []), (0, None))
        self.assertGreater(R.take_damage(1416, "AD", dict(dfn, imu=dict(no, mimu=True)), src, ctx, draws(0.5, 0.5),
                                         [], [])[0], 0)

    def test_not_live_defender_takes_nothing(self):
        """A dead defender, field NPC or unit carrier returns lost 0 at the top of TakeDamage: no draw, no bCrit."""
        from tools import check_hits
        src, dfn, ctx = units()
        self.assertEqual(R.take_damage(1416, "AD", dfn, src, ctx, draws(), [], [], live=False), (0, None))  # no draw
        self.assertGreater(R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [])[0], 0)  # live: it hits
        rec = {"stage": "TakeDamage", "dmg": 1416, "dtype": "AD", "dfn": dfn, "src": None, "ctx": ctx, "draws": [],
               "live": False, "why": "dead", "lost": 0}
        self.assertEqual(check_hits.replay_take_damage(rec)[0], "match")  # whatever the attacker
        self.assertEqual(check_hits.replay_take_damage(dict(rec, lost=5))[0], "differ")
        self.assertEqual(check_hits.replay_take_damage(dict(rec, bCrit=True))[0], "differ")
        self.assertEqual(check_hits.replay_take_damage(dict(rec, draws=[0.5]))[0], "differ")
        self.assertEqual(check_hits.replay_take_damage(dict(rec, reason="imu"))[0], "differ")

    def test_nested_take_damage_replay(self):
        """A call with an inner TakeDamage in MakeDamageIncrease replays from the post-hook snapshot; one with an inner
        call from another hook, after lost or at an unknown point is skipped."""
        from tools import check_hits
        src, dfn, ctx = units()
        src = dict(src, ignoreDef=False, useSkillAttribs=False)
        lost, crit = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [])
        rec = {"stage": "TakeDamage", "dmg": 1416, "dtype": "AD", "dfn": dfn, "src": src, "ctx": ctx, "draws": [0.5, 0.5],
               "crit_arg": None, "surely": False, "src_buffs": [], "dfn_buffs": [], "live": True, "over": False,
               "own_attempt": False, "past_gate": True, "gate_seen": True, "lost": lost, "bCrit": bool(crit),
               "nested": True}
        inner = lambda hook, chain: [{"caller": "x.lua:1", "hook": hook, "own_draws": 2, "chain": chain}]
        after = check_hits.replay_take_damage(dict(rec, inner=inner(False, "SuccessMakeDamage")))
        self.assertEqual(after, ("skipped", "nested TakeDamage after lost (x.lua:1)"))
        self.assertEqual(check_hits.replay_take_damage(dict(rec, inner=inner("MakeDamageIncrease", "")))[1],
                         "nested TakeDamage in MakeDamageIncrease, no post-hook snapshot")
        self.assertEqual(check_hits.replay_take_damage(dict(rec, inner=inner("OnFinalDamaged", "")))[1],
                         "nested TakeDamage before lost (OnFinalDamaged)")
        # an inner hit in MakeDamageIncrease left the defender with little hp: the port reads the late snapshot
        def late(**kw):
            d = dict(dfn, hp=100)
            return {"dfn": d, "src": src, "ctx": dict(ctx), "src_buffs": [], "dfn_buffs": [], "alive": True,
                    "invulnerable": False, **kw}
        L = late()
        want, _ = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [], late=L)
        self.assertEqual(want, 100)
        low = dict(rec, inner=inner("MakeDamageIncrease", ""), late=L, lost=100)
        self.assertEqual(check_hits.replay_take_damage(low)[0], "match")
        over = dict(low, late=dict(L, dfn_buffs=[{"s": 1, "over": "OnFinalDamaged", "id": 1}]))  # added by the inner hit
        self.assertEqual(check_hits.replay_take_damage(over), ("skipped", "buff overrides OnFinalDamaged"))
        stale = dict(low, late=dict(L, dfn=dfn))  # the entry snapshot would give the entry hp's min
        self.assertEqual(check_hits.replay_take_damage(stale)[0], "differ")
        dead = dict(rec, inner=inner("MakeDamageIncrease", ""), late=late(alive=False), lost=0, bCrit=None)
        self.assertEqual(check_hits.replay_take_damage(dead)[0], "match")
        self.assertEqual(check_hits.replay_take_damage(dict(rec, inner=inner(False, "")))[0], "skipped")
        self.assertEqual(check_hits.replay_take_damage(dict(rec, inner=[]))[1], "nested TakeDamage, point unknown")

    def test_post_smd_state(self):
        """The summon hero's SuccessMakeDamage runs after lost is fixed; take_damage(post=) gives 0 when the defender is
        dead or invulnerable right after it and lost otherwise, and the replay of a recorded call reads it."""
        from tools import check_hits
        src, dfn, ctx = units()
        src = dict(src, ignoreDef=False, useSkillAttribs=False)
        lost, crit = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [])
        self.assertGreater(lost, 0)
        for post, want in (({"alive": True, "invulnerable": False}, lost), (None, lost),
                           ({"alive": False, "invulnerable": False}, 0), ({"alive": True, "invulnerable": True}, 0)):
            got = R.take_damage(1416, "AD", dfn, src, ctx, draws(0.5, 0.5), [], [], post=post)[0]
            self.assertEqual(got, want, post)
        rec = {"stage": "TakeDamage", "dmg": 1416, "dtype": "AD", "dfn": dfn, "src": src, "ctx": ctx, "draws": [0.5, 0.5],
               "crit_arg": None, "surely": False, "src_buffs": [], "dfn_buffs": [], "live": True, "over": False,
               "own_attempt": False, "past_gate": True, "gate_seen": True, "nested": False}
        alive = dict(rec, lost=lost, bCrit=bool(crit), post={"alive": True, "invulnerable": False})
        dead = dict(rec, lost=0, bCrit=None, post={"alive": False, "invulnerable": False})
        self.assertEqual(check_hits.replay_take_damage(alive)[0], "match")
        self.assertEqual(check_hits.replay_take_damage(dead)[0], "match")
        self.assertEqual(check_hits.replay_take_damage(dict(dead, post=None))[0], "differ")  # the state decides it
        self.assertEqual(check_hits.replay_take_damage(dict(alive, post={"alive": False, "invulnerable": False}))[0],
                         "differ")


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class AgainstTheEngine(unittest.TestCase):
    """Every stage call in a few real battles, replayed through rules_hit: properties, never snapshots."""

    def test_every_call_matches(self):
        from tools import check_hits
        lua = check_hits.runtime()
        team = [{"tid": t, "level": 100, "quality": 4} for t in (1, 2, 3, 4, 5)]
        kinds = {}
        for seed in (1, 2, 3):
            host.run(lua, host.stage(lua, 200201, team, seed=seed))
            for h in check_hits.take(lua):
                kind, detail = check_hits.replay(h)
                kinds.setdefault(kind, []).append((h["stage"], detail))
        self.assertNotIn("differ", kinds, kinds.get("differ", [])[:3])
        self.assertGreater(len(kinds.get("match", [])), 0)


if __name__ == "__main__":
    unittest.main()
