"""OPT-27 step 1: the team's pet units from the engine's own rule (`lineup.team_pets`) and the template's pet start
squares (`lineup.template_team`). Synthetic: a fake Lua and hand-made templates. Real data (skips without the pack or
the captures): on the first stage whose rule has camp pets the units on the field that are neither heroes nor hero subordinates equal
`team_pets`. OPT-31: every real team whose camp pet is one unit also plays with a hero on the second start square, the
engine fielding the heroes, their subordinates and the pet.
"""
import inspect
import itertools
import unittest
from unittest import mock

from gamelab.sim.search_key import Score
from tests import real_captures
from tests.inline_pool import Submit
from tools import lineup
from tests.test_lineup_squares import CELLS
from tools.lineup import team_pets, template_team


def hero(slot, uid=7, hid=1):
    return {"slotID": slot, "unitKey": {"player": {"uid": uid, "hid": hid}}}


def pet(slot):
    return {"slotID": slot, "unitKey": {"campPet": {"camp": 5}}}


def pet_sub(slot):
    return {"slotID": slot, "unitKey": {"subordinate": {"superior": {"campPet": {"camp": 5}}}}}


def hero_sub(slot, hid=84):
    return {"slotID": slot, "unitKey": {"subordinate": {"superior": {"player": {"uid": 7, "hid": hid}}}}}


def tpl(*units):
    return template_team({"slotUnits": list(units)}, True)


class PetStart(unittest.TestCase):
    def test_pet_and_subordinate_on_their_squares(self):
        t = tpl(hero(8), hero(10), pet(9), pet_sub(7))
        self.assertEqual(t["pet_start"], (9, 7))

    def test_missing_subordinate_takes_the_highest_free_square(self):
        t = tpl(*[hero(s) for s in (8, 10, 4, 5, 12)], pet(9))
        self.assertEqual(t["pet_start"], (9, 13))

    def test_no_pet_units_take_the_two_highest_free_squares(self):
        t = tpl(*[hero(s) for s in (8, 10, 4, 5, 12)], hero_sub(13))
        self.assertEqual(t["pet_start"], (11, 9))

    def test_pets_false_gives_none(self):
        t = template_team({"slotUnits": [hero(8), pet(9), pet_sub(7)]}, False)
        self.assertIsNone(t["pet_start"])

    def test_two_camp_pet_units_first_one_counts(self):
        self.assertEqual(tpl(hero(8), pet(9), pet(3), pet_sub(7))["pet_start"], (9, 7))

    def test_uid_of_the_first_player_unit_or_none(self):
        self.assertEqual(tpl(pet(9), hero(8, uid=5), hero(10, uid=6))["uid"], 5)
        self.assertIsNone(tpl(pet(9))["uid"])


class FakeLua:
    """Answers the three evals of team_pets by their code: UseCampPet, getCampPetActive, getUnitIDByCampPetID."""
    def __init__(self, use=True, camp=None, pet=None, sub=0):
        self.use, self.camp, self.pet, self.sub = use, camp, pet, sub
        self.seen = None

    def eval(self, code):
        if "UseCampPet" in code:
            return lambda rule: self.use
        if "getCampPetActive" in code:
            def active(rule, *tids):
                self.seen = (rule, tids)
                return self.camp
            return active
        return lambda camp: (self.pet, self.sub)


class TeamPets(unittest.TestCase):
    def test_no_pets_rule_nil_camp_and_empty_heroes_give_nothing(self):
        self.assertEqual(team_pets(FakeLua(use=False, camp=5, pet=9002), [1], 4), ())
        self.assertEqual(team_pets(FakeLua(camp=None, pet=9002), [1], 9), ())
        self.assertEqual(team_pets(FakeLua(camp=None), [], 9), ())

    def test_unit_only(self):
        self.assertEqual(team_pets(FakeLua(camp=1, pet=5116), [1, 2, 3], 9), (5116,))

    def test_unit_and_subordinate(self):
        lua = FakeLua(camp=5, pet=9002, sub=9001)
        self.assertEqual(team_pets(lua, [1, 2, 3], 9, subs=[5016]), (9002, 9001))
        self.assertEqual(lua.seen, (9, (1, 2, 3, 5016)))

    def test_subordinate_zero_means_none(self):
        self.assertEqual(team_pets(FakeLua(camp=2, pet=5117, sub=0), [1], 9), (5117,))


class RealData(unittest.TestCase):
    def pet_stage(self, lua):
        """(stage, group, rule) of the lowest Stage ID of one field whose rule has UseCampPet, or None."""
        stages = lua.eval("""function()
          pcall(function() ed.ConfigMgr:LoadConfigFile('Stage') end)
          local ids = {}
          for id in pairs(config.StageTable) do if type(id) == 'number' then ids[#ids + 1] = id end end
          table.sort(ids)
          return ids
        end""")()
        rules = {}
        for stage in stages.values():
            try:
                group, rule, _, _ = lineup.stage_rows([stage], lua)[stage]
            except SystemExit:  # several fields
                continue
            if rule not in rules:
                rules[rule] = lineup.use_camp_pet(lua, rule)
            if rules[rule]:
                return stage, group, rule
        return None

    def test_pets_on_the_field_equal_team_pets(self):
        """MEASURED: for every team below, the player's units at battle start that are not the heroes or their
        subordinates are exactly `team_pets` (N of N printed in the failure message)."""
        dirs, listed = real_captures.named("test_lineup_pets")
        if not listed or len(dirs) < listed:
            self.skipTest(real_captures.needs("test_lineup_pets"))
        from gamelab import accounts as registry
        from gamelab.paths import work_dir
        try:
            table = registry.load()
        except registry.AccountError:
            table = {}
        who = {"acct": sorted(table)[0]} if table else {}  # several accounts need a choice (ENV-2): the first one
        from gamelab.sim import host
        try:
            pool = host.pool()
            from gamelab.server import codec
            key = codec.request_key()
            acc = lineup.read_account(dirs, pool, key, **who)
        except Exception as e:  # no protos, keys or captures
            self.skipTest(f"no schemas or captures: {e}")
        if acc["data"] is None:
            self.skipTest("no template in the captures")
        user, up, data = acc["user"], acc["up"], acc["data"]
        data, _ = lineup.play_account(acc)
        cfg = host.new_runtime()
        host.load(cfg)
        found = self.pet_stage(cfg)
        if found is None:
            self.skipTest("no stage of the config has a rule with camp pets")
        stage, group, rule = found
        tmpl = lineup.template_team(host.lua_shape(up.fields[0].self), lineup.use_camp_pet(cfg, rule))
        owned = {h.tid for h in user.heroes}
        camp_of = cfg.eval("""function(h)
          pcall(function() ed.ConfigMgr:LoadConfigFile('Unit') end)
          pcall(function() ed.ConfigMgr:LoadConfigFile('UnitTag') end)
          local t = ed.lookupDataTable('Unit', 'HeroTagID', h)
          return t and ed.lookupDataTable('UnitTag', 'ActiveCampTalent', t) or nil
        end""")
        by_camp = {}
        for h in sorted(owned):
            c = camp_of(h)
            if c:
                by_camp.setdefault(c, []).append(h)
        teams = []
        big = sorted(c for c, hs in by_camp.items() if len(hs) >= 3)
        for c, d in itertools.permutations(big, 2):
            if len(by_camp.get(d, [])) >= 2:
                teams.append(by_camp[c][:3] + by_camp[d][:2])
        ranked = sorted(by_camp.items())
        if len(ranked) >= 3 and all(len(h) >= 2 for _, h in ranked[:2]):
            teams.append(ranked[0][1][:2] + ranked[1][1][:2] + [h for _, hs in ranked[2:] for h in hs][:1])
        if 84 in owned:
            rest = [h for h in sorted(owned) if h != 84]
            teams += [[84] + rest[:4], [84] + rest[4:8]]
        if not teams:
            self.skipTest("no team could be built from the roster")
        del cfg
        lineup._init(str(work_dir()), data.SerializeToString(), tmpl, {h.tid: h.SerializeToString() for h in user.heroes})
        lua = lineup._W["lua"]
        lineup.add_config_subs(tmpl, lua, sorted({h for t in teams for h in t}))
        hook = """
        SNAP = {}
        CELL = {}
        local seen = {}
        local E = ed.BattleEngine
        if not E.__pet_hook then
          E.__pet_hook = true
          local orig = E.GetNewInstanceId
          E.GetNewInstanceId = function(self, ...)
            for _, u in ipairs(self.unit_list or {}) do
              if not seen[u] then
                seen[u] = true
                if u.camp == ed.BattleCamp.player and not (u.config and u.config.is_summoned) then
                  SNAP[#SNAP + 1] = u.tid
                  local b = u.battleStart_hexgonPosition
                  if b then CELL[u.tid] = {b.x, b.y} end
                end
              end
            end
            return orig(self, ...)
          end
        end
        """
        lua.execute(hook)
        ok = with_pet = 0
        try:
            for team in teams:
                lua.execute("SNAP = {}")  # reset before each battle
                lineup._play((stage, group, rule, tuple(team), data.seed))
                snap = lua.globals().SNAP
                field = [snap[i] for i in range(1, len(snap) + 1)]
                subs = lineup.sub_tids(tmpl, team)
                got = tuple(sorted(t for t in field if t not in team and t not in subs))
                want = tuple(sorted(lineup._team_pets(team, rule)))
                # `_play` sends exactly `_team_pets`, so a team with no camp pet (want == ()) agrees by construction (the
                # engine's fixCampPetData returns early): only the teams with a camp pet check `team_pets` against the
                # engine independently, so at least one is asserted below.
                with_pet += bool(want)
                self.assertEqual(got, want, (team, field))
                ok += 1
            # OPT-31: a team whose camp pet is one unit may put a hero on the second start square.
            ps = tmpl["pet_start"]
            free_all = {stage: lineup.squares(lua, stage)}
            cells = lineup.square_cells(lua, stage)
            one = [t for t in teams if len(lineup._team_pets(t, rule)) == 1]
            played = 0
            for team in one:
                pets = lineup._team_pets(team, rule)
                sq = lineup.open_squares([(stage, group, rule, team, None)], {(stage, tuple(team)): pets},
                                         free_all, ps)[(stage, tuple(team))]
                self.assertEqual(len(sq), 12, team)
                self.assertIn(ps[1], sq)
                self.assertNotIn(ps[0], sq)
                slots = list(lineup.default_slots(tmpl, team))
                slots[0] = ps[1]
                lua.execute("SNAP = {} CELL = {}")
                out = lineup._play_slots((stage, group, rule, tuple(team), tuple(slots), data.seed))
                self.assertIsNotNone(out[4], (team, "host error"))
                snap = lua.globals().SNAP
                field = sorted(snap[i] for i in range(1, len(snap) + 1))
                subs = lineup.sub_tids(tmpl, team)
                self.assertEqual(field, sorted(list(team) + subs + list(pets)), (team, field))
                # the squares at battle start (`battleStart_hexgonPosition`, the map design's cell of the slot ID)
                cell = lua.globals().CELL
                at = lambda tid: (cell[tid][1], cell[tid][2])
                self.assertEqual(at(team[0]), cells[ps[1]], (team, "hero on the free start square"))
                self.assertEqual(at(pets[0]), cells[ps[0]], (team, "pet on its own square"))
                played += 1
        finally:
            lineup._close_log()
        self.assertEqual(ok, len(teams))
        self.assertGreater(with_pet, 0)
        self.assertTrue(one, "no team whose camp pet is one unit: the free start square was not played")
        print(f"pets on the field equal team_pets: {ok} of {len(teams)} ({with_pet} with a camp pet)")
        print(f"one-unit pet teams played with a hero on the free start square: {played} of {len(one)}")
        self.assertEqual(played, len(one))


class Placement(unittest.TestCase):
    """OPT-27 step 2: `split_slots` / `slot_units` / `placed_units`. Template: heroes on 8, 10, 4, 5, 12, the pet on 9
    and its subordinate on 7 (start squares (9, 7)); hero 84's subordinate 5016 on 6."""
    HEROES = (1, 2, 3, 4, 5)
    PETS = (9002, 9001)

    def setUp(self):
        self.t = tpl(*[hero(s, hid=h) for s, h in zip((8, 10, 4, 5, 12), self.HEROES)], pet(9), pet_sub(7))
        self.t["subs"][84] = [{"slotID": 6, "unitKey": {"subordinate": {
            "uid": 7, "tid": 5016, "superior": {"player": {"uid": 7, "hid": 84}}}}}]

    def squares(self, units):
        return [(u["slotID"], next(iter(u["unitKey"]))) for u in units]

    def test_none_gives_template_squares_and_start_squares(self):
        self.assertEqual(lineup.split_slots(self.t, self.HEROES, None, self.PETS), ((8, 10, 4, 5, 12), (9, 7)))

    def test_length_n_puts_pets_on_start_squares(self):
        self.assertEqual(lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 5), self.PETS),
                         ((1, 2, 3, 4, 5), (9, 7)))

    def test_length_n_plus_p_takes_last_p_as_pet_then_subordinate(self):
        self.assertEqual(lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 5, 13, 11), self.PETS),
                         ((1, 2, 3, 4, 5), (13, 11)))
        self.assertEqual(lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 5, 13), (9002,)),
                         ((1, 2, 3, 4, 5), (13,)))

    def test_other_length_raises_naming_both_counts(self):
        for k in (4, 6, 8):
            with self.assertRaises(ValueError) as cm:
                lineup.split_slots(self.t, self.HEROES, tuple(range(1, k + 1)), self.PETS)
            self.assertIn("5 units", str(cm.exception))
            self.assertIn("7", str(cm.exception))

    def test_no_pets_accepts_only_n(self):
        self.assertEqual(lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 5), ()), ((1, 2, 3, 4, 5), ()))
        with self.assertRaises(ValueError):
            lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 5, 13), ())

    def test_one_pet_hero_on_second_start_square(self):  # OPT-31
        self.assertEqual(lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 7), (9002,)), ((1, 2, 3, 4, 7), (9,)))
        with self.assertRaises(ValueError):
            lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 9), (9002,))

    def test_square_used_twice_raises(self):
        with self.assertRaises(ValueError):
            lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 4), self.PETS)
        with self.assertRaises(ValueError):  # a short placement with a hero on the pet's start square stacks silently
            lineup.split_slots(self.t, self.HEROES, (9, 2, 3, 4, 5), self.PETS)
        with self.assertRaises(ValueError):
            lineup.split_slots(self.t, self.HEROES, (1, 2, 3, 4, 5, 13, 1), self.PETS)

    def test_hero_on_subordinate_start_square_is_fine_without_a_pet_subordinate(self):
        self.assertEqual(lineup.split_slots(self.t, self.HEROES, (7, 2, 3, 4, 5), (9002,)),
                         ((7, 2, 3, 4, 5), (9,)))
        with self.assertRaises(ValueError):
            lineup.split_slots(self.t, self.HEROES, (7, 2, 3, 4, 5), self.PETS)

    def test_hero_84_with_camp_5_gives_8_units_in_order(self):
        heroes = (84, 2, 3, 4, 5)
        units = lineup.slot_units(self.t, 7, heroes, (1, 2, 3, 4, 5, 10), self.PETS)
        self.assertEqual(self.squares(units), [(9, "campPet"), (7, "subordinate"), (1, "player"), (2, "player"),
                                               (3, "player"), (4, "player"), (5, "player"), (10, "subordinate")])
        self.assertEqual(units[0]["unitKey"], {"campPet": {"uid": 7, "tid": 9002}})
        self.assertEqual(units[1]["unitKey"], {"subordinate": {
            "uid": 7, "tid": 9001, "superior": {"campPet": {"uid": 7, "tid": 9002}}}})
        self.assertEqual(units[7]["unitKey"]["subordinate"]["tid"], 5016)
        self.assertEqual(lineup.placed_units(self.t, heroes, self.PETS), [84, 2, 3, 4, 5, 84, 9002, 9001])

    def test_no_pet_units_in_the_template_gets_pets_on_fallback_squares(self):
        t = tpl(*[hero(s, hid=h) for s, h in zip((8, 10, 4, 5, 12), self.HEROES)])
        units = lineup.slot_units(t, 7, self.HEROES, None, self.PETS)
        self.assertEqual(self.squares(units)[:2], [(13, "campPet"), (11, "subordinate")])
        self.assertEqual(len(units), 7)

    def test_pet_only_has_no_subordinate_unit(self):
        units = lineup.slot_units(self.t, 7, self.HEROES, None, (9002,))
        self.assertEqual(self.squares(units)[:2], [(9, "campPet"), (8, "player")])


class PetStage(unittest.TestCase):
    """OPT-27 step 4: `pet_placements`, `search_pets` and the options, on a fake pool and a made-up score.
    `self.score(placement)` is the fake engine: None (a host error) or (win 0 or 1 a seed, the damage over the 2 seeds
    [, the milliseconds over the 2 seeds, OPT-65]); `scored` is the Score the search makes of it."""
    SQ = tuple(range(1, 14))
    HEROES = (1, 2, 3, 4, 5)

    def setUp(self):
        self.t = tpl(*[hero(s, hid=h) for s, h in zip((8, 10, 4, 5, 12), self.HEROES)], pet(9), pet_sub(7))
        self.screened, self.sites, self.score = [], [], lambda sl: (0, 0)
        stage = self
        self.rounds = []  # the tasks of `_play_search`, in the order they were given to the pool

        def play_slots(task):
            s, g, r, o, c, seed, site = task
            stage.screened.append(c)
            stage.sites.append(site)
            sc = stage.score(c)
            return (s, o, c, seed, None, 0, 0) if sc is None else (s, o, c, seed, 1, sc[1], (sc[2:] or (0,))[0])

        def play_search(task):
            s, g, r, o, c, seed, *site = task
            stage.sites.append(site[0] if site else "search")
            sc = stage.score(c)  # None: a host error; else (wins 0 or 1 a seed, the damage split over 2 seeds)
            if sc is None:
                return s, o, c, seed, None, 0, 0
            return s, o, c, seed, 1 if sc[0] else 0, sc[1] / 2, (sc[2:] or (0,))[0] / 2

        class Ex(Submit):
            def map(self, fn, tasks, chunksize=1):
                tasks = list(tasks)
                if fn is lineup._play_search:
                    stage.rounds += tasks
                    return [play_search(t) for t in tasks]
                assert fn is lineup._play_slots
                return [play_slots(t) for t in tasks]
        self.ex = Ex()

    @staticmethod
    def scored(sc):
        """The Score of a made-up score over the 2 seeds of the fake pool."""
        return Score(2 * bool(sc[0]), (sc[2:] or (0,))[0] if sc[0] else 0, sc[1])

    def run_stage(self, heroes=HEROES, pets=(9002, 9001), top=2, budget=100, base_score=Score(0, 0, 5), t=None,
                  hero_scores=None, progress=None):
        t = t or self.t
        order = tuple(heroes)
        sl = lineup.default_slots(t, order)
        placed = [(1, order, order, base_score, 1, sl, 3)]
        return lineup.search_pets(self.ex, placed, t, {(1, order): pets}, {1: self.SQ}, (11, 12), top, budget,
                                  {1: (9, 9)}, progress, 7, hero_scores), sl

    # OPT-28 x OPT-27 step 3: `needed` gates the pet stage
    def gated(self, wins_by_stage, place_when, n_seeds=3):
        """What `_main` does: the stages `pets_to_search` returns get their `pets_of` entries into `search_pets`."""
        order, pets = tuple(self.HEROES), (9002, 9001)
        sl = lineup.default_slots(self.t, order)
        placed = [(s, order, order, Score(w, 1000 * w, 5), 1, sl, 3) for s, w in wins_by_stage]
        stages = lineup.pets_to_search(placed, place_when, n_seeds)
        pets_of = {(s, order): pets for s, _ in wins_by_stage}
        got, info = lineup.search_pets(self.ex, placed, self.t, {k: v for k, v in pets_of.items() if k[0] in stages},
                                       {s: self.SQ for s, _ in wins_by_stage}, (11, 12), 2, 100,
                                       {s: (9, 9) for s, _ in wins_by_stage})
        return placed, stages, got, info, pets_of, order, sl

    def test_needed_all_seeds_won_skips_pet_battles(self):
        placed, stages, got, info, pets_of, order, sl = self.gated([(1, 3)], "needed")
        self.assertEqual(stages, [])
        self.assertEqual((self.screened, self.rounds, info), ([], [], {}))
        self.assertIsNone(lineup.pet_search_json(info.get((1, order)), True))
        self.assertEqual(got[0][5], sl)  # short, n slots
        self.assertEqual(len(lineup.full_slots(self.t, order, got[0][5], pets_of[(1, order)])), len(order) + 2)
        self.assertEqual(lineup.pet_skip_lines(placed, stages, pets_of),
                         ["stage 1 pet squares: skipped, a placed team wins every seed (--place-when always searches them)"])

    def test_needed_best_two_of_three_is_searched(self):
        _, stages, _, info, _, order, _ = self.gated([(1, 2)], "needed")
        self.assertEqual(stages, [1])
        self.assertIn((1, order), info)
        self.assertTrue(self.screened)

    def test_always_all_seeds_won_is_searched(self):
        placed, stages, _, info, pets_of, order, _ = self.gated([(1, 3)], "always")
        self.assertEqual(stages, [1])
        self.assertIn((1, order), info)
        self.assertEqual(lineup.pet_skip_lines(placed, stages, pets_of), [])

    def test_two_stages_one_of_each_kind(self):
        placed, stages, _, info, pets_of, order, _ = self.gated([(1, 3), (2, 1)], "needed")
        self.assertEqual(stages, [2])
        self.assertEqual(set(info), {(2, order)})
        self.assertEqual(len(lineup.pet_skip_lines(placed, stages, pets_of)), 1)
        self.assertTrue(lineup.pet_skip_lines(placed, stages, pets_of)[0].startswith("stage 1 "))

    def test_skip_line_only_for_stages_where_a_placed_team_has_pets(self):
        placed, stages, _, _, pets_of, order, _ = self.gated([(1, 3), (2, 3)], "needed")
        self.assertEqual(stages, [])
        self.assertEqual(len(lineup.pet_skip_lines(placed, stages, pets_of)), 2)
        self.assertEqual(lineup.pet_skip_lines(placed, stages, {**pets_of, (1, order): ()}),
                         [lineup.pet_skip_lines(placed, stages, pets_of)[1]])
        self.assertEqual(lineup.pet_skip_lines(placed, stages, {}), [])

    def test_one_seed(self):
        self.assertEqual(lineup.pets_to_search([(1, (), (), Score(1, 9, 5), 1, (), 1)], "needed", 1), [])
        self.assertEqual(lineup.pets_to_search([(1, (), (), Score(0, 0, 5), 1, (), 1)], "needed", 1), [1])

    def test_empty_placed(self):
        self.assertEqual(lineup.pets_to_search([], "needed", 3), [])
        self.assertEqual(lineup.pets_to_search([], "always", 3), [])
        self.assertEqual(lineup.pet_skip_lines([], [], {}), [])

    def test_pet_search_off_and_place_search_all_print_no_skip_line(self):
        src = inspect.getsource(lineup._main)
        # the skip lines are printed only inside the branch that runs the pet stage (squares and squares)
        i = src.index("pet_skip_lines(")
        branch = src[src.rindex("if args.place_search ==", 0, i):i]
        self.assertIn('args.place_search == "squares" and args.pet_search == "squares"', branch)
        self.assertEqual(src.count("pet_skip_lines("), 1)
        # the existing line for --place-search all or swap, printed only when the run has camp pets
        i = src.index("pet squares: not searched")
        self.assertIn("pets and team[\"pet_start\"]", src[src.rindex("if args.place_search", 0, i):i])

    def test_assignment_counts(self):
        self.assertEqual(len(lineup.pet_placements((8, 10, 4, 5, 12), 2, self.SQ)), 56)
        self.assertEqual(len(lineup.pet_placements((8, 10, 4, 5, 12), 1, self.SQ)), 8)
        self.assertEqual(lineup.pet_placements((1, 2), 1, (1, 2, 3, 4)), [(1, 2, 3), (1, 2, 4)])

    def test_screen_counts(self):
        self.run_stage(top=0)
        self.assertEqual(len(self.screened), 0)
        self.run_stage()
        self.assertEqual(len(self.screened), 55)
        self.screened.clear()
        self.run_stage(pets=(9002,))
        self.assertEqual(len(self.screened), 7)

    def test_hero_84_in_camp_5_team(self):
        t = tpl(*[hero(s, hid=h) for s, h in zip((8, 10, 4, 5, 12), (84, 2, 3, 4, 5))], pet(9), pet_sub(7))
        t["subs"][84] = [{"slotID": 6, "unitKey": {"subordinate": {
            "uid": 7, "tid": 5016, "superior": {"player": {"uid": 7, "hid": 84}}}}}]
        sl = lineup.default_slots(t, (84, 2, 3, 4, 5))
        self.assertEqual(len(lineup.pet_placements(sl, 2, self.SQ)), 42)
        self.run_stage(heroes=(84, 2, 3, 4, 5), t=t)
        self.assertEqual(len(self.screened), 41)

    def test_no_pets_unchanged_and_not_counted(self):
        (placed, info), sl = self.run_stage(pets=())
        self.assertEqual(placed[0][5], sl)
        self.assertEqual(info, {})
        self.assertEqual(self.screened, [])

    def test_top_zero_no_screen_one_search_from_base(self):
        self.run_stage(top=0)
        self.assertEqual(set(self.sites), {"pet-search"})
        self.assertEqual(len({t[4] for t in self.rounds[:2]}), 1)  # one start, two seeds
        self.sites.clear()
        self.run_stage(top=2)
        self.assertEqual(self.sites.count("pet-screen"), 55)
        self.assertEqual(set(self.sites) - {"pet-screen"}, {"pet-search"})

    def test_every_move_worse_returns_base_in_long_form(self):
        self.score = lambda c: (0, 5) if c[-2:] == (9, 7) else (0, 1)
        (placed, info), sl = self.run_stage()
        self.assertEqual(placed[0][5], sl + (9, 7))
        self.assertEqual(placed[0][3], Score(0, 0, 5))
        i = info[(1, self.HEROES)]
        self.assertIsNone(i["from"])
        self.assertEqual(i["final"], i["start"])

    def test_budget_one_gives_base(self):
        self.score = lambda c: (0, 5) if c[-2:] == (9, 7) else (0, 1)
        (placed, info), sl = self.run_stage(budget=1)
        self.assertEqual(placed[0][5], sl + (9, 7))
        self.assertEqual(info[(1, self.HEROES)]["placements"], 55 + 2)  # the base's search scored nothing new

    def test_ties_keep_base(self):
        self.score = lambda c: (0, 5)
        (placed, info), sl = self.run_stage()
        self.assertEqual(placed[0][5], sl + (9, 7))
        self.assertEqual(placed[0][3], Score(0, 0, 5))

    def test_only_a_strictly_greater_score_replaces_the_base(self):  # OPT-65
        base = Score(2, 40000, 10)
        key = (1, self.HEROES)
        self.score = lambda c: (1, 10, 40000)  # every placement ties the base exactly
        (placed, info), sl = self.run_stage(base_score=base)
        self.assertEqual((placed[0][5], placed[0][3], info[key]["from"]), (sl + (9, 7), base, None))
        self.score = lambda c: (1, 10, 40000) if c[-2:] == (9, 7) else (1, 99, 50000)  # more damage, but slower
        (placed, info), sl = self.run_stage(base_score=base)
        self.assertEqual((placed[0][5], placed[0][3], info[key]["from"]), (sl + (9, 7), base, None))
        self.score = lambda c: (1, 1, 30000) if c[-2:] == (1, 2) else (1, 10, 40000)  # one faster, with less damage
        (placed, info), sl = self.run_stage(base_score=base)
        self.assertEqual((placed[0][5], placed[0][3]), (sl + (1, 2), Score(2, 30000, 1)))
        self.assertEqual((info[key]["start"], info[key]["final"], info[key]["from"]),
                         (base, Score(2, 30000, 1), sl + (1, 2)))
        self.score = lambda c: (0, 10 ** 9, 1)  # no win elsewhere: any damage and any time lose to the base's wins
        (placed, info), sl = self.run_stage(base_score=base)
        self.assertEqual((placed[0][5], placed[0][3]), (sl + (9, 7), base))

    def test_a_base_score_as_a_plain_tuple_raises(self):
        self.score = lambda c: (0, 6)
        with self.assertRaises(TypeError):
            self.run_stage(base_score=(0, 5))

    def test_better_score_replaces_base_and_counts_are_added(self):
        self.score = lambda c: (0, 6 if c[-2:] != (9, 7) else 5)
        (placed, info), sl = self.run_stage()
        i = info[(1, self.HEROES)]
        self.assertGreater(placed[0][3], Score(0, 0, 5))
        self.assertNotEqual(placed[0][5][-2:], (9, 7))
        self.assertEqual(placed[0][4], 1 + i["placements"])
        self.assertEqual(placed[0][6], 3 + i["battles"])
        self.assertGreaterEqual(i["battles"], 55)

    def test_same_input_same_output(self):
        self.score = lambda c: (0, sum(i * q for i, q in enumerate(c)) % 7)
        self.assertEqual(self.run_stage()[0], self.run_stage()[0])

    def test_first_round_is_starts_times_seeds_and_top_zero_has_no_screen(self):
        self.run_stage()
        self.assertEqual(len({t[4] for t in self.rounds[:3 * 2]}), 3)  # base + 2 screened starts, 2 seeds
        self.assertEqual(self.sites.count("pet-screen"), 55)
        self.rounds.clear(), self.screened.clear()
        self.run_stage(top=0)
        self.assertEqual(len({t[4] for t in self.rounds[:2]}), 1)
        self.assertEqual(self.screened, [])

    def test_search_equals_local_search_per_start_on_seeded_tables(self):
        import random
        for seed in range(20):
            table = lambda c, seed=seed: (0, random.Random(repr((seed, c))).randint(0, 6))
            self.score = table
            (placed, info), sl = self.run_stage(budget=30)
            base = sl + (9, 7)
            cands = [c for c in lineup.pet_placements(sl, 2, self.SQ) if c != base]
            shot = {c: Score(1, 0, table(c)[1]) for c in cands}  # res == 1 on the fake screen
            best = sorted(cands, key=lambda c: shot[c], reverse=True)[:2]
            win, score, n = base, Score(0, 0, 5), 55
            for c in [base] + best:
                known = Score(0, 0, 5) if c == base else None
                b, scores = lineup.local_search(c, self.SQ, lambda q: self.scored(table(q)), 30, known)
                n += len(scores) - (known is not None)
                if scores[b] > score:
                    win, score = b, scores[b]
            self.assertEqual((placed[0][5], placed[0][3], placed[0][4], placed[0][6]),
                             (win, score, 1 + n, 3 + (55 + (n - 55) * 2)), seed)

    # hero-phase scores reused by the base search (OPT-27 review)
    def test_hero_scores_are_reused_without_changing_the_result(self):
        import random
        free_hero = [q for q in self.SQ if q not in (9, 7)]  # the hero phase's free squares: the pets' start squares reserved
        order = tuple(self.HEROES)
        total = 0
        for seed in range(20):
            table = lambda c, seed=seed: (0, random.Random(repr((seed, c))).randint(0, 6))
            self.score = table
            sl = lineup.default_slots(self.t, order)
            hero_eval = lambda s_, table=table: self.scored(table(s_ + (9, 7)))  # the same battle, pets on their start squares
            _, hscores = lineup.local_search(sl, free_hero, hero_eval, 30)
            base = self.scored(table(sl + (9, 7)))
            self.rounds.clear(), self.screened.clear()
            (want, winfo), _ = self.run_stage(budget=30, base_score=base)
            n_plain = len(self.rounds)
            self.rounds.clear(), self.screened.clear()
            (got, ginfo), _ = self.run_stage(budget=30, base_score=base, hero_scores={(1, order): hscores})
            n_reuse = len(self.rounds)
            # expected: the base search's visited placements that the hero phase had scored (not the base itself)
            _, visited = lineup.local_search(sl + (9, 7), self.SQ, lambda q: self.scored(table(q)), 30, base)
            reused = len((set(visited) & {k + (9, 7) for k in hscores}) - {sl + (9, 7)})
            total += reused
            self.assertEqual((got[0][3], got[0][5]), (want[0][3], want[0][5]), seed)  # score and squares unchanged
            wi, gi = winfo[(1, order)], ginfo[(1, order)]
            self.assertEqual((gi["start"], gi["final"], gi["from"]), (wi["start"], wi["final"], wi["from"]), seed)
            self.assertEqual(gi["reused"], reused, seed)
            self.assertEqual(wi["reused"], 0)
            self.assertEqual(n_plain - n_reuse, reused * 2, seed)  # battles drop by exactly the reused count (2 seeds)
            # placements and battles count what this stage played: the hero phase counted the reused ones
            self.assertEqual(wi["placements"] - gi["placements"], reused, seed)
            self.assertEqual(wi["battles"] - gi["battles"], reused * 2, seed)
            self.assertEqual(want[0][4] - got[0][4], reused, seed)
            self.assertEqual(want[0][6] - got[0][6], reused * 2, seed)
        self.assertGreater(total, 100)  # the tables really exercised the reuse

    def test_reused_scores_count_against_the_budget(self):
        order = tuple(self.HEROES)
        sl = lineup.default_slots(self.t, order)
        free_hero = [q for q in self.SQ if q not in (9, 7)]
        self.score = lambda c: (0, 5)  # a tie everywhere
        _, hscores = lineup.local_search(sl, free_hero, lambda s_: Score(0, 0, 5), 30)
        (_, info), _ = self.run_stage(top=0, budget=10, hero_scores={(1, order): hscores})
        i = info[(1, order)]
        self.assertGreater(i["reused"], 0)
        self.assertEqual(i["reused"] + i["placements"], 9)  # the budget of 10 holds the base (known), reused and played alike

    def test_search_squares_returns_the_winning_starts_scores(self):
        class Ex(Submit):
            def map(self, fn, tasks, chunksize=1):
                return [(t[0], tuple(t[3]), t[4], t[5], 1, 1, 0) for t in tasks]
        t = {"subs": {}, "hero_slots": [8, 10, 4, 5, 12], "pet_start": None}
        team, out = (1, 2, 3, 4, 5), {}
        free = lineup.front_to_back(CELLS, range(1, 14))
        placed = lineup.search_squares(Ex(), [(1, 2, 3, team, [7])], {1: free}, t, {(1, team): Score(1, 0, 1)}, [7], 1,
                                       10, {1: CELLS}, None, out)
        sc = out[(1, team)]
        self.assertIn(placed[0][5], sc)
        self.assertEqual(set(sc.values()), {Score(1, 0, 1)})
        self.assertLessEqual(len(sc), 10)

    # progress: the time left includes the pet stage
    class Rec:
        def __init__(self):
            self.calls = []

        def phase(self, name, total, later=0, tasks=None):
            self.calls.append((name, total, later))

        def over(self, it):
            return it

        def tick(self, n=1):
            pass

    def test_pet_stage_progress_counts_the_search_to_come(self):
        rec = self.Rec()
        self.run_stage(progress=rec)
        (n1, t1, l1), (n2, t2, l2) = rec.calls
        self.assertEqual((n1, t1, n2), ("pet-screen", 55, "pet-search"))
        self.assertEqual(l1, 7 + 1 * (1 + 2) * 100 * 2)  # `later` (7) plus 1 team x (1 + top) starts x budget x seeds
        self.assertEqual((t2, l2), (3 * 100 * 2, 7))

    def test_hero_phase_progress_counts_the_pet_stage(self):
        rec = self.Rec()

        class Ex(Submit):
            def map(self, fn, tasks, chunksize=1):
                return [(t[0], tuple(t[3]), t[4], t[5], 1, 1, 0) for t in tasks]
        t = {"subs": {}, "hero_slots": [8, 10, 4, 5, 12], "pet_start": None}
        free = lineup.front_to_back(CELLS, range(1, 14))
        lineup.search_squares(Ex(), [(1, 2, 3, (1, 2, 3, 4, 5), [7])], {1: free}, t,
                              {(1, (1, 2, 3, 4, 5)): Score(1, 0, 1)}, [7], 1, 10, None, rec, None, 1000)
        (screen, _, l1), (search, _, l2) = rec.calls
        self.assertEqual(l1, 1 * 1 * (1 + 1) * 10 + 1000)  # the hero search to come plus the pet stage
        self.assertEqual((search, l2), ("search", 1000))

    def test_pet_later_from_the_plan_counts(self):
        counts = lineup.run_cost.count({"stages": 1, "teams": 3, "screen": [10] * 3, "artifacts": 2, "pet_screen": [55] * 3},
                                       {"seeds": 3, "phase1_seeds": 1, "top": 3, "place": 3, "place_top": 10,
                                        "place_moves": 100, "pet_search": "squares", "pet_top": 2, "size": 5})
        self.assertEqual(lineup.pet_later(counts), counts["pet-screen"]["at_most"] + counts["pet-search"]["at_most"])
        self.assertGreater(lineup.pet_later(counts), 0)
        self.assertEqual(lineup.pet_later({"team": {"at_most": 5}}), 0)

    def test_host_error_scores_as_a_loss(self):
        self.score = lambda c: None
        (placed, info), sl = self.run_stage(budget=5)
        self.assertEqual((placed[0][5], placed[0][3]), (sl + (9, 7), Score(0, 0, 5)))
        self.assertIsNone(info[(1, self.HEROES)]["from"])
        got = lineup.search_rounds(self.ex, [(1, 9, 9, self.HEROES, sl + (9, 7), self.SQ, (11, 12), 3, None)],
                                   lineup.run_cost.Progress(interval=0))
        self.assertEqual(set(got[0][1].values()), {Score()})  # a loss with no damage and no time

    def test_starts_end_in_different_rounds(self):
        self.score = lambda c: (0, 0)  # a tie everywhere: no start moves
        sl = lineup.default_slots(self.t, self.HEROES) + (9, 7)
        starts = [(1, 9, 9, self.HEROES, sl, self.SQ, (11,), b, None) for b in (2, 3, 5)]
        got = lineup.search_rounds(self.ex, starts, lineup.run_cost.Progress(interval=0), "pet-search")
        self.assertEqual([len(g[1]) for g in got], [2, 3, 5])  # in start order
        self.assertEqual(len(self.rounds), 2 + 3 + 5)
        self.assertEqual(set(self.sites), {"pet-search"})

    def test_play_search_without_a_site_logs_search(self):
        seen = []

        def play(task):
            seen.append(lineup._W["site"])
            return task[0], task[3], task[5], None, 0, 0
        with mock.patch.object(lineup, "_battle", play):
            lineup._play_search((1, 1, 2, (1, 2), (8, 10), 7))
            lineup._play_search((1, 1, 2, (1, 2), (8, 10), 7, "pet-search"))
        self.assertEqual(seen, ["search", "pet-search"])
        self.assertEqual(lineup._W["site"], "team")

    def test_options(self):
        import argparse
        ap = argparse.ArgumentParser()
        lineup.add_run_options(ap)
        argv = lineup.run_argv(ap.parse_args(["--pet-search", "off", "--pet-top", "0"]))
        self.assertEqual(argv[argv.index("--pet-search") + 1], "off")
        self.assertEqual(ap.parse_args(argv).pet_top, 0)
        self.assertEqual(ap.parse_args([]).pet_search, "squares")
        self.assertEqual(ap.parse_args([]).pet_top, 2)
        self.assertIn("pet_search", lineup.RESULT_OPTIONS)
        self.assertIn("pet_top", lineup.RESULT_OPTIONS)


if __name__ == "__main__":
    unittest.main()


class PetOutputs(unittest.TestCase):
    """OPT-27 step 5: the twin link, --team --slots and the JSON read the pets' placed squares."""

    def test_pet_on_its_placed_square_joins_and_on_its_start_square_not_once_moved(self):  # OPT-27
        sub = {"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}
        tpl = {"subs": {84: [sub]}, "hero_slots": [], "pet_start": (13, 5)}
        order, pets = (84, 87, 92, 85, 86), (9002, 9001)
        heroes = (3, 1, 2, 4, 6, 7)  # 84@3, its subordinate 5016@7: square 5 between
        on_placed = lineup.link_of(tpl, order, heroes + (13, 5), CELLS, (0.25, 0.05), pets)
        self.assertEqual((on_placed["linked"], on_placed["between"]), ([9001], [5]))
        moved = lineup.link_of(tpl, order, heroes + (5, 13), CELLS, (0.25, 0.05), pets)  # pet on 5, subordinate on 13
        self.assertEqual(moved["linked"], [9002])
        away = lineup.link_of(tpl, order, heroes + (9, 10), CELLS, (0.25, 0.05), pets)  # nobody on 5 any more
        self.assertEqual((away["linked"], away["n"]), ([], 2))
        start = lineup.link_of(tpl, order, heroes, CELLS, (0.25, 0.05), pets)  # short: the pets on their start squares
        self.assertEqual(start["linked"], [9001])

    def test_slots_error_accepts_n_and_n_plus_p_only(self):  # OPT-27 --team --slots
        e = lineup.slots_error
        self.assertIsNone(e((1,) * 6, 6, {1: 2}))
        self.assertIsNone(e((1,) * 8, 6, {1: 2}))
        msg = e((1,) * 7, 6, {1: 2})
        self.assertIn("7 squares", msg)
        self.assertIn("6", msg)
        self.assertIn("8", msg)
        self.assertIsNone(e((1,) * 6, 6, {1: 0}))
        self.assertIsNotNone(e((1,) * 7, 6, {1: 0}))

    def test_pets_json_and_pet_search_json(self):
        sub = {"slotID": 6, "unitKey": {"subordinate": {"tid": 5016}}}
        tpl = {"subs": {84: [sub]}, "hero_slots": [], "pet_start": (13, 5)}
        order = (84, 87, 92, 85, 86)
        got = lineup.pets_json(tpl, CELLS, order, (3, 1, 2, 4, 6, 7, 9, 10), (9002, 9001))
        self.assertEqual([(p["tid"], p["slot"]) for p in got], [(9002, 9), (9001, 10)])
        self.assertEqual(got[0]["row"], lineup.row_of(CELLS, 9))
        self.assertEqual(lineup.pets_json(tpl, CELLS, order, (3, 1, 2, 4, 6, 7), ()), [])
        self.assertEqual([p["slot"] for p in lineup.pets_json(tpl, CELLS, order, (3, 1, 2, 4, 6, 7), (9002, 9001))], [13, 5])
        self.assertIsNone(lineup.pet_search_json(None, True))
        info = {"start": Score(2, 80000, 50), "final": Score(3, 99000, 60), "from": None, "placements": 4, "battles": 9}
        # a damage run: the row as it was before OPT-65; a run ranked by time: `ms` beside it
        self.assertEqual(lineup.pet_search_json(info, False),
                         {"start": {"wins": 2, "damage": 50}, "from": None, "placements": 4, "battles": 9})
        self.assertEqual(lineup.pet_search_json(info, True),
                         {"start": {"wins": 2, "damage": 50, "ms": 80000}, "from": None, "placements": 4, "battles": 9})
        with self.assertRaises(AttributeError):  # a start still held as (wins, damage)
            lineup.pet_search_json({**info, "start": (2, 50)}, True)

    def test_full_slots_is_n_plus_p_with_pets_and_unchanged_without(self):
        tpl_ = {"subs": {}, "hero_slots": [], "pet_start": (13, 5)}
        order = (84, 87)
        self.assertEqual(lineup.full_slots(tpl_, order, (3, 1), ()), [3, 1])
        self.assertEqual(lineup.full_slots(tpl_, order, (3, 1), (9002, 9001)), [3, 1, 13, 5])  # start squares
        self.assertEqual(lineup.full_slots(tpl_, order, (3, 1, 9, 10), (9002, 9001)), [3, 1, 9, 10])

