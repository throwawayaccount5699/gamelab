"""OPT-76: the hosted engine plays the Heroic Gauntlet groups and counts their kills (needs WORK/igame).

Why: `tools.lineup --score kills|survival` ranks teams by two numbers of the engine's own output. This probe checks, for
every group of the newest `EliteChallenge` span, that a battle runs, that the output holds the kill count
(`GenEliteChallengeOutputExt`, READ IN CODE hu_game_module1 51925-51941), and that a challenge of the battle finishes
exactly when the count, or the battle's time, reaches the target the level's quest shows. Properties only, no snapshot.

The groups are of pattern Defend: the engine puts the crystal itself on the square `BattleGroup.PatternParam[3]`, and the
battle ends when a unit of that square dies (BattleLimit 15; READ IN CODE hu_game_module1 33903-34047). A hero put there
shares the square and its death ends the battle too, so the teams here keep off it.
"""
import contextlib
import io
import re
import unittest

from gamelab.sim import host
from tools import lineup, starts

TEAM = [{"tid": t, "level": 240, "quality": 15} for t in range(11, 16)]  # any five heroes; the std level sets the rest
SURVIVAL = 2  # EliteChallenge.BattleType of a level whose targets are seconds (the quest text says so)

LEVELS = """function()
  local L, last, out = ed.lookupDataTable, 0, {}
  for span in pairs(ed.getDataTable('EliteChallenge')) do last = math.max(last, span) end
  local function list(t) local r = {} for i = 1, #t do r[i] = t[i] end return r end
  local shown = {}
  for id in pairs(ed.getDataTable('EliteChallengeQuest')) do
    local e = L('EliteChallengeQuest', nil, id)
    if e.SpanID == last then
      local q = L('Quest', nil, id)
      local counter = L('Counter', nil, tonumber(q.Condition:match('Counter%((%d+)%)')))
      shown[#shown + 1] = {level = e.Level, target = q.TargetDes[1], when = counter.CounterCondition}
    end
  end
  for level = 1, 99 do
    local r = L('EliteChallenge', nil, last, level)
    if not r then break end
    out[level] = {group = r.BattleGroupID, type = r.BattleType, std = r.StdID, ids = list(r.BattleChallengeIDs)}
  end
  return {levels = out, shown = shown}
end"""


@unittest.skipUnless(host.available(), "needs WORK/igame from tools.decode_pkg")
class Gauntlet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lua = host.new_runtime()
        host.load(cls.lua)
        got = host.to_py(cls.lua.eval(LEVELS)())
        cls.levels, cls.shown = got["levels"], {}
        for q in got["shown"]:
            group = int(re.search(r"IsBattleGroupID\((\d+)\)", q["when"])[1])
            challenge = int(re.search(r"IsFinishedBtChallengeID\((\d+)\)", q["when"])[1])
            cls.shown[group, challenge] = int(q["target"])
        cls.played = {}

    def battle(self, row, n=5, seed=1):
        """(output, {challenge id: finished}) of one battle of `row`'s group with the first `n` heroes, on auto. Every
        challenge of the span is asked for, so each battle meets more than its own level's three targets."""
        key = row["group"], n, seed
        if key not in self.played:
            free = [s for s in sorted(lineup.group_cells(self.lua, row["group"])) if s not in self.crystal(row)]
            msg = host.stage(self.lua, row["group"], TEAM[:n], seed, slots=free[:n])
            msg["data"]["stdLvID"] = row["std"]
            msg["data"]["attrRuleID"] = 2
            msg["data"]["ext"] = {"eliteChallenge": {"challengeIDs": [i for r in self.levels for i in r["ids"]]}}
            with contextlib.redirect_stdout(io.StringIO()):
                self.played[key] = host.run(self.lua, msg, ults="auto")
        out = self.played[key]
        return out, {c["id"]: c["isFinished"] for c in out["ext"]["eliteChallenge"]["challenges"]}

    def crystal(self, row):
        return lineup.defend_squares(self.lua, row["group"])

    @staticmethod
    def ms(out):
        return sum(r.get("battleMs") or 0 for r in out["rounds"])

    def test_every_group_fights_and_counts_kills(self):
        self.assertTrue(self.levels)
        for row in self.levels:
            with self.subTest(group=row["group"]):
                out, _ = self.battle(row)
                self.assertGreater(self.ms(out), 0)
                self.assertGreater(out["damage"], 0)
                self.assertIs(type(out["ext"]["eliteChallenge"]["kill"]), int)

    def test_a_challenge_finishes_exactly_at_its_shown_target(self):
        types = {i: r["type"] for r in self.levels for i in r["ids"]}
        targets = {c: t for (_, c), t in self.shown.items()}
        self.assertEqual(sorted(self.shown), sorted((r["group"], i) for r in self.levels for i in r["ids"]))
        for row in self.levels:
            for n, seed in ((5, 1), (5, 2), (1, 1)):
                out, done = self.battle(row, n, seed)
                self.assertEqual(sorted(done), sorted(targets))
                for c, target in targets.items():
                    value = self.ms(out) / 1000 if types[c] == SURVIVAL else out["ext"]["eliteChallenge"]["kill"]
                    with self.subTest(group=row["group"], heroes=n, seed=seed, challenge=c, value=value, target=target):
                        self.assertEqual(done[c], value >= target)

    def test_a_battle_ends_only_with_the_crystal_the_team_or_the_time(self):
        """With no hero on the crystal's square a hero's death ends nothing."""
        for row in self.levels:
            self.assertEqual(len(self.crystal(row)), 1)
            for n, seed in ((5, 1), (5, 2)):
                out, _ = self.battle(row, n, seed)
                units = out["rounds"][0]["selfDyns"]
                left = {"player" in u["unitKey"]: 0 for u in units}
                for u in units:
                    left["player" in u["unitKey"]] += u["dyn"]["pct"]["hpPct"] > 0
                with self.subTest(group=row["group"], seed=seed, left=left):
                    self.assertEqual(set(left), {True, False})  # the engine added the crystal itself
                    self.assertTrue(self.ms(out) >= 90000 or 0 in left.values())

    def test_which_modes_each_score_takes(self):
        for score, mode, word in (("kills", 76, None), ("survival", 76, None), ("kills", 48, None), ("kills", 33, "no kill count"),
                                  ("survival", 33, None), ("kills", 75, "no kill count"), ("survival", 75, "won or lost"),
                                  ("damage", 75, None), ("win", 75, None)):
            with self.subTest(score=score, mode=mode):
                why = lineup.score_refusal(self.lua, score, mode)
                self.assertIn(word, why) if word else self.assertIsNone(why)

    def test_the_search_reads_the_count_the_engine_wrote(self):
        for row in self.levels:
            out, _ = self.battle(row)
            self.assertEqual(lineup.kills(out), out["ext"]["eliteChallenge"]["kill"])

    def test_every_defend_group_of_the_config_names_its_square(self):
        got = starts.crystals(self.lua)  # raises for a group without one
        self.assertTrue({str(r["group"]) for r in self.levels} <= set(got))
        self.assertTrue(all(q >= 1 for q in got.values()))  # some fields put it past the player's squares

    def test_one_hero_does_not_survive_to_the_limit(self):
        rows = [r for r in self.levels if r["type"] == SURVIVAL]
        if not rows:
            self.skipTest("the newest span has no Survival level")
        for row in rows:
            out, _ = self.battle(row, 1)
            self.assertLess(self.ms(out), 90000)


if __name__ == "__main__":
    unittest.main()
