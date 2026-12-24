"""OPT-66 step 2: `gamelab.ladder`, the pure parts of the record ladder.

Hand-built rows and battles only (made-up uid, hero, artifact and stage ids); no game data, no engine. One test reads
a file through `tools.played.want_teams` and `compare`, the reader of `tools.played --want FILE`, to hold the file
contract of a stage with a pick."""
import ast
import copy
import json
import tempfile
import unittest
from pathlib import Path

from gamelab import ladder

UID, STAGE, ART = 55555555, 88000123, 7700077
HEROES = [9100001, 9100002, 9100003, 9100004, 9100005]
SQUARES = [1, 2, 3, 4, 5, 6]  # five hero squares, then one extra unit's square
INPUTS = {"acct": "tester", "uid": UID, "state": "s1", "login_ms": 1000, "pack_hash": "p", "engine_digest": "e",
          "code_digest": "c", "ults": "backstage", "buff": [1, 2, 3], "seeds": [11, 12, 13], "forms": "0f" * 8,
          "played": "1a" * 8, "expired": [], "played_at": 1700000000}
SAVED = {"verdict": "none", "fresh": False}


def battle(seed, result, damage=100, ms=40000):
    """One battle as the worker returns it; a host error (`result` None) has no time."""
    lost = result is None
    return {"seed": seed, "result": result, "damage": damage, "ms": None if lost else ms,
            "secs": None if lost else ms // 1000}


def battles(results, damage=100, ms=40000):
    return [battle(11 + i, r, damage, ms) for i, r in enumerate(results)]


def row(fid, case="ok", copy_wins=5, copy_tries=10, **more):
    """A formation's facts without the score fields, as `tools.ladder.stage_task` hands them."""
    r = {"id": fid, "source": "record", "case": case, "copy_wins": copy_wins, "copy_tries": copy_tries, "control": 0}
    if case == "ok":
        r.update({"team": list(HEROES), "squares": list(SQUARES), "pet_squares": [7, 8], "artifact": ART,
                  "artifact_level": 30, "artifact_from": "record", "moved": 0, "ignored_subs": 0, "exact": True,
                  "hired": [], "hire_ends": None})
    r.update(more)
    return r


def scored(fid, results, damage=100, ms=40000, **more):
    """A played row with its score, as a file's `formations` holds it."""
    b = battles(results, damage, ms)
    return {**row(fid, **more), **ladder.score(b), "battles": b}


def doc(rows, played, number=5, position=5, line=3, kind="Main line", stage=STAGE, inputs=None, saved=None):
    return ladder.stage_doc(stage, line, kind, number, position, 400, 2, inputs or INPUTS, rows, played,
                            saved or SAVED)


def won_doc(number, results=(1, 1, 1), **kw):
    return doc([row(1)], {1: battles(results)}, number=number, stage=STAGE + number, **kw)


def ids(rows):
    return [r["id"] for r in rows]


class PureTest(unittest.TestCase):
    def test_imports_only_the_standard_library(self):
        tree = ast.parse(Path(ladder.__file__).read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        self.assertEqual(names, {"json", "collections", "datetime"})

    def test_constants(self):
        self.assertEqual(ladder.VERSION, 1)
        self.assertEqual(ladder.CASES, ("ok", "multi_team", "multi_field", "bad_units", "unowned", "expired_hire",
                                        "too_many", "bad_squares"))
        self.assertEqual(ladder.MARKS, {"every": "W", "some": "w", "none": ".", "errors": "!", "unplayed": "-"})
        self.assertEqual(ladder.NO_FILE, "?")


class OrderTest(unittest.TestCase):
    def test_copy_rate(self):
        self.assertEqual(ladder.copy_rate(3, 4), 0.75)
        self.assertEqual(ladder.copy_rate(0, 0), 0.0)
        self.assertEqual(ladder.copy_rate(None, None), 0.0)
        self.assertEqual(ladder.copy_rate(None, 4), 0.0)
        self.assertEqual(ladder.copy_rate(2, None), 0.0)

    def test_play_order(self):
        rows = [row(1, copy_wins=1, copy_tries=4),     # 0.25
                row(2, copy_wins=9, copy_tries=10),    # 0.9
                row(10, copy_wins=1, copy_tries=2),    # 0.5, 2 tries: "10" sorts before "9" as text
                row(9, copy_wins=1, copy_tries=2),     # 0.5, 2 tries
                row(3, copy_wins=4, copy_tries=8),     # 0.5, 8 tries
                row(4, copy_wins=None, copy_tries=None)]
        self.assertEqual(ids(ladder.play_order(rows)), [2, 3, 10, 9, 1, 4])

    def test_empty_rows(self):
        self.assertEqual(ladder.play_order([]), [])
        self.assertEqual(ladder.rank([]), [])
        self.assertEqual(ladder.status([]), "unplayed")
        self.assertIsNone(ladder.pick([]))
        self.assertEqual(ladder.teams(None), [])
        self.assertEqual(ladder.score([]), {"wins": 0, "seeds": 0, "damage": 0, "ms": 0, "errors": 0})

    def test_one_row(self):
        r = scored(7, (1, 1, 0))
        self.assertEqual(ladder.rank([r]), [r])
        self.assertEqual(ladder.status([r]), "some")
        self.assertIs(ladder.pick([r]), r)

    def test_all_rows_unplayed(self):
        rows = [row(9, "unowned"), row(10, "expired_hire"), row(2, "multi_team")]
        self.assertEqual(ids(ladder.rank(rows)), [10, 2, 9])  # by id as text
        self.assertEqual(ladder.status(rows), "unplayed")
        self.assertIsNone(ladder.pick(rows))

    def test_played_rows_rank_before_the_others(self):
        rows = [row(1, "unowned"), scored(5, (0, 0, 0)), row(3, "bad_squares"), scored(4, (1, 0, 0))]
        self.assertEqual(ids(ladder.rank(rows)), [4, 5, 1, 3])

    def test_tie_on_the_key_is_broken_by_copy_rate_then_id(self):
        same = dict(damage=100, ms=40000)
        rows = [scored(10, (1, 1, 1), copy_wins=1, copy_tries=2, **same),
                scored(9, (1, 1, 1), copy_wins=1, copy_tries=2, **same),
                scored(1, (1, 1, 1), copy_wins=9, copy_tries=10, **same)]
        self.assertEqual(len({ladder.row_key(r) for r in rows}), 1)
        self.assertEqual(ids(ladder.rank(rows)), [1, 10, 9])

    def test_wins_then_less_time_then_damage(self):
        slow = scored(1, (1, 1, 1), ms=60000)
        fast = scored(2, (1, 1, 1), ms=30000)
        two = scored(3, (1, 1, 0), ms=0, damage=10 ** 9)  # 2 wins, no time, the most damage
        more = scored(4, (1, 1, 1), ms=60000, damage=200)
        self.assertEqual(ids(ladder.rank([two, slow, fast])), [2, 1, 3])
        self.assertEqual(ids(ladder.rank([slow, more])), [4, 1])  # equal wins and time: more damage first

    def test_a_fast_loss_does_not_rank_above_a_slow_win(self):
        win = {**row(1), **ladder.score([battle(11, 1, ms=89000)]), "battles": []}
        loss = {**row(2), **ladder.score([battle(11, 0, damage=10 ** 9, ms=1000)]), "battles": []}
        self.assertEqual(loss["ms"], 0)
        self.assertEqual(ids(ladder.rank([loss, win])), [1, 2])
        self.assertIs(ladder.pick([loss, win]), win)

    def test_row_key(self):
        self.assertEqual(ladder.row_key({"wins": 3, "ms": 90000, "damage": 7}), (3, -90000, 7))


class ScoreTest(unittest.TestCase):
    def test_ms_of_lost_battles_is_not_summed(self):
        s = ladder.score([battle(11, 1, 10, 30000), battle(12, 0, 20, 90000), battle(13, 2, 30, 90000),
                          battle(14, 1, None, 40000)])
        self.assertEqual(s, {"wins": 2, "seeds": 4, "damage": 60, "ms": 70000, "errors": 0})

    def test_a_host_error_is_no_win_and_counts_in_errors(self):
        s = ladder.score([battle(11, None, 0), battle(12, 1, 50, 20000)])
        self.assertEqual(s, {"wins": 1, "seeds": 2, "damage": 50, "ms": 20000, "errors": 1})

    def test_row_keys_are_those_of_search_key_row(self):
        # gamelab/sim/search_key.py `row(score, seeds, timed=True)` (OPT-65 part 1) writes wins, seeds, damage, ms
        self.assertEqual(list(ladder.score(battles((1, 0, 1))))[:4], ["wins", "seeds", "damage", "ms"])


class StatusTest(unittest.TestCase):
    def test_every_some_none(self):
        self.assertEqual(ladder.status([scored(1, (1, 1, 1)), scored(2, (0, 0, 0))]), "every")
        self.assertEqual(ladder.status([scored(1, (1, 1, 0)), scored(2, (1, 0, 0))]), "some")
        self.assertEqual(ladder.status([scored(1, (0, 0, 0)), row(2, "unowned")]), "none")

    def test_errors_only_when_every_battle_failed(self):
        self.assertEqual(ladder.status([scored(1, (None, None)), scored(2, (None, None))]), "errors")
        self.assertEqual(ladder.status([scored(1, (None, None)), scored(2, (None, 0))]), "none")
        self.assertEqual(ladder.status([scored(1, (None, None)), scored(2, (None, 1))]), "some")

    def test_pick_is_none_for_no_win(self):
        self.assertIsNone(ladder.pick([scored(1, (0, 0, 0)), scored(2, (None, 0, 0)), row(3, "unowned")]))

    def test_pick_is_the_fastest_winner(self):
        rows = [scored(1, (1, 1, 1), ms=50000), scored(2, (1, 1, 1), ms=20000), scored(3, (1, 1, 0), ms=1000)]
        self.assertEqual(ladder.pick(rows)["id"], 2)

    def test_teams_squares_exclude_the_pet_squares(self):
        r = scored(1, (1, 1, 1), pet_squares=[7, 8])
        self.assertEqual(ladder.teams(r), [{"heroes": HEROES, "squares": SQUARES, "artifact": ART}])
        self.assertNotIn(7, ladder.teams(r)[0]["squares"])
        self.assertNotIn(8, ladder.teams(r)[0]["squares"])


class StageDocTest(unittest.TestCase):
    def rows(self):
        return [row(1, copy_wins=1, copy_tries=10), row(2, "unowned"), row(3, copy_wins=9, copy_tries=10),
                row(4, "expired_hire")]

    def played(self):
        return {1: battles((1, 1, 1), ms=30000), 3: battles((1, 1, 0), ms=10000)}

    def test_shape(self):
        rows, played = self.rows(), self.played()
        before = copy.deepcopy((rows, played))
        d = doc(rows, played)
        self.assertEqual((rows, played), before)  # the arguments are not changed
        self.assertEqual(list(d), ["version", "stage", "line", "kind", "number", "position", "group", "rule",
                                   "inputs", "status", "formations", "teams", "saved"])
        self.assertEqual((d["version"], d["stage"], d["line"], d["kind"], d["number"], d["position"], d["group"],
                          d["rule"]), (1, STAGE, 3, "Main line", 5, 5, 400, 2))
        self.assertEqual(ids(d["formations"]), [1, 3, 2, 4])
        self.assertEqual(d["status"], "every")
        self.assertEqual(d["teams"], [{"heroes": HEROES, "squares": SQUARES, "artifact": ART}])
        best = d["formations"][0]
        self.assertEqual({k: best[k] for k in ladder.SCORE_KEYS},
                         {"wins": 3, "seeds": 3, "damage": 300, "ms": 90000, "errors": 0})
        self.assertEqual(best["battles"], played[1])
        for r in d["formations"][2:]:  # a row that was not played has none of the score fields
            self.assertFalse(set(r) & {*ladder.SCORE_KEYS, *ladder.FIT_KEYS, "battles"})
        self.assertEqual(d["inputs"], INPUTS)
        self.assertEqual(d["saved"], SAVED)

    def test_tuples_become_lists(self):
        d = doc([row(1, team=tuple(HEROES), squares=tuple(SQUARES), pet_squares=(), hired=(HEROES[0],))],
                {1: battles((1,))})
        self.assertEqual(json.loads(json.dumps(d)), d)

    def test_no_pick(self):
        d = doc([row(1), row(2, "unowned")], {1: battles((0, 0, None))})
        self.assertEqual((d["status"], d["teams"]), ("none", []))
        d = doc([row(2, "unowned"), row(1, "multi_field")], {})
        self.assertEqual((d["status"], d["teams"], ids(d["formations"])), ("unplayed", [], [1, 2]))
        d = doc([], {})
        self.assertEqual((d["status"], d["teams"], d["formations"]), ("unplayed", [], []))
        ladder.check_doc(d)

    def test_a_played_row_needs_its_battles(self):
        with self.assertRaises(ValueError):
            doc([row(1), row(2)], {1: battles((1,))})
        with self.assertRaises(ValueError):
            doc([row(1)], {1: []})
        with self.assertRaises(ValueError):
            doc([row(1), row(2, "unowned")], {1: battles((1,)), 2: battles((1,))})

    def test_check_doc_accepts_what_stage_doc_builds(self):
        d = doc(self.rows(), self.played())
        self.assertIs(ladder.check_doc(d), d)
        again = json.loads(json.dumps(d))
        self.assertEqual(ladder.check_doc(again), d)
        ladder.check_doc(doc([row(1, artifact=None, artifact_level=None, copy_wins=None, copy_tries=None)],
                             {1: battles((None, None))}))

    def test_check_doc_rejects_each_problem(self):
        good = doc(self.rows(), self.played())

        def bad(change):
            d = copy.deepcopy(good)
            change(d)
            return d

        def drop(*path):
            def change(d):
                for k in path[:-1]:
                    d = d[k]
                del d[path[-1]]
            return change

        def put(value, *path):
            def change(d):
                for k in path[:-1]:
                    d = d[k]
                d[path[-1]] = value
            return change

        cases = {
            "not a dict": [1, 2],
            "none": None,
            "another version": bad(put(2, "version")),
            "version true": bad(put(True, "version")),
            "no version": bad(drop("version")),
            "status outside MARKS": bad(put("won", "status")),
            "status not text": bad(put(["every"], "status")),
            "formations not a list": bad(put({}, "formations")),
            "not ranked": bad(lambda d: d["formations"].reverse()),
            "unplayed first": bad(lambda d: d["formations"].insert(0, d["formations"].pop())),
            "teams empty with a pick": bad(put([], "teams")),
            "teams of another row": bad(put([3], "teams", 0, "heroes")),
            "teams with pet squares": bad(put(SQUARES + [7, 8], "teams", 0, "squares")),
            "wins above seeds": bad(lambda d: d["formations"][0].update(wins=4)),
            "squares fewer than heroes": bad(lambda d: (d["formations"][0].update(squares=[1, 2, 3, 4]),
                                                        d["teams"][0].update(squares=[1, 2, 3, 4]))),
            "stage not an integer": bad(put(str(STAGE), "stage")),
            "number a float": bad(put(5.0, "number")),
            "position a bool": bad(put(True, "position")),
            "hero not an integer": bad(put("x", "formations", 0, "team", 0)),
            "square not an integer": bad(put(1.5, "formations", 0, "squares", 0)),
            "pet square not an integer": bad(put(None, "formations", 0, "pet_squares", 0)),
            "wins not an integer": bad(put("3", "formations", 0, "wins")),
            "damage not a number": bad(put("9", "formations", 0, "damage")),
            "copy tries not an integer": bad(put("10", "formations", 3, "copy_tries")),
            "artifact not an integer": bad(put("a", "formations", 0, "artifact")),
            "seed not an integer": bad(put("11", "formations", 0, "battles", 0, "seed")),
            "inputs seeds not integers": bad(put(["a"], "inputs", "seeds")),
            "login time not an integer": bad(put("1000", "inputs", "login_ms")),
            "inputs not a dict": bad(put([], "inputs")),
            "a row not a dict": bad(put(7, "formations", 3)),
            "a battle without ms": bad(drop("formations", 0, "battles", 0, "ms")),
            "played a number": bad(put(7, "inputs", "played")),
            "played none": bad(put(None, "inputs", "played")),
            "expired not a list": bad(put(None, "inputs", "expired")),
            "expired not integers": bad(put(["x"], "inputs", "expired")),
            "hire end without a hired hero": bad(put(1700000500, "formations", 0, "hire_ends")),
            "hire end not an integer": bad(lambda d: d["formations"][0].update(hired=[HEROES[0]], hire_ends="1")),
            "hire end a float": bad(lambda d: d["formations"][0].update(hired=[HEROES[0]], hire_ends=1.5)),
            "hire end a bool": bad(lambda d: d["formations"][0].update(hired=[HEROES[0]], hire_ends=True)),
        }
        for k in ladder.DOC_KEYS[1:]:
            cases[f"no {k}"] = bad(drop(k))
        for k in ladder.INPUT_KEYS:
            cases[f"no inputs.{k}"] = bad(drop("inputs", k))
        for k in ladder.SAVED_KEYS:
            cases[f"no saved.{k}"] = bad(drop("saved", k))
        for k in ladder.ROW_KEYS:
            cases[f"no row.{k}"] = bad(drop("formations", 3, k))
        for k in ladder.FIT_KEYS + ladder.SCORE_KEYS + ("battles",):
            cases[f"no played row.{k}"] = bad(drop("formations", 0, k))
        self.assertGreater(len(cases), 60)
        for name, d in cases.items():
            with self.subTest(name), self.assertRaises(ValueError) as e:
                ladder.check_doc(d)
            for secret in (UID, STAGE, ART, *HEROES):
                self.assertNotIn(str(secret), str(e.exception), name)

    def test_the_file_is_what_tools_played_want_reads(self):
        from tools import played

        d = ladder.check_doc(doc(self.rows(), self.played()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{STAGE}.json"
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(d, f)
            want = played.want_teams(path)
            self.assertEqual(want, [(tuple(HEROES), tuple(SQUARES), ART)])
            # a hand-built `tools.modes.recorded_team` tuple of the same team: heroes, hero squares, the extra
            # unit's square, the pet squares (kept apart in the file), the artifact
            rnd = (list(HEROES), dict(zip(HEROES, SQUARES)), {(HEROES[0], 1): SQUARES[5]}, [7, 8], ART)
            self.assertEqual(played.compare([rnd], want), [[]])
            none = doc([row(1)], {1: battles((0, 0, 0))})
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(none, f)
            self.assertEqual(played.want_teams(path), [])
            self.assertEqual(played.compare([rnd], []), [[played.NO_TEAM]])


class FreshTest(unittest.TestCase):
    def test_same_inputs(self):
        d = json.loads(json.dumps(won_doc(5)))
        self.assertTrue(ladder.is_fresh(d, INPUTS))
        self.assertTrue(ladder.is_fresh(d, {**INPUTS, "seeds": (11, 12, 13), "buff": (1, 2, 3)}))

    def test_login_time_account_name_and_play_time_are_not_compared(self):
        d = won_doc(5)
        self.assertTrue(ladder.is_fresh(d, {**INPUTS, "login_ms": 999999, "acct": "other", "played_at": 5}))

    def test_flips_on_each_compared_key(self):
        d = won_doc(5)
        self.assertEqual(ladder.FRESH_KEYS, ("uid", "state", "pack_hash", "engine_digest", "code_digest", "ults",
                                             "buff", "seeds", "forms", "played", "expired"))
        other = {"uid": UID + 1, "state": "s2", "pack_hash": "q", "engine_digest": "f", "code_digest": "d",
                 "ults": "auto", "buff": [1, 2, 4], "seeds": [11, 12], "forms": "1f" * 8, "played": "2b" * 8,
                 "expired": [HEROES[0]]}
        for k in ladder.FRESH_KEYS:
            with self.subTest(k):
                self.assertFalse(ladder.is_fresh(d, {**INPUTS, k: other[k]}))
                gone = copy.deepcopy(d)
                del gone["inputs"][k]
                self.assertFalse(ladder.is_fresh(gone, INPUTS))

    def test_a_file_without_the_played_digest_or_with_a_number_there_is_refused(self):
        d = won_doc(5)
        for change, word in ((lambda i: i.pop("played"), "inputs: no `played`"),
                             (lambda i: i.update(played=7), "inputs: `played` is not text")):
            old = copy.deepcopy(d)
            change(old["inputs"])
            with self.assertRaises(ValueError) as e:
                ladder.check_doc(old)
            self.assertEqual(str(e.exception), word)
            self.assertFalse(ladder.is_fresh(old, INPUTS))

    def test_a_file_with_a_host_error_is_not_fresh(self):
        every = doc([row(1), row(2)], {1: battles((None, None)), 2: battles((None, None))})
        one = doc([row(1), row(2), row(3, "unowned")], {1: battles((1, 1, 1)), 2: battles((1, None, 0))})
        none = doc([row(1), row(2), row(3, "unowned")], {1: battles((1, 1, 1)), 2: battles((1, 0, 0))})
        self.assertEqual([d["status"] for d in (every, one, none)], ["errors", "every", "every"])
        self.assertEqual([ladder.has_errors(d) for d in (every, one, none)], [True, True, False])
        self.assertEqual([ladder.is_fresh(d, INPUTS) for d in (every, one, none)], [False, False, True])
        self.assertFalse(ladder.has_errors(doc([row(3, "unowned")], {})))

    def test_another_version_or_no_doc(self):
        self.assertFalse(ladder.is_fresh({**won_doc(5), "version": 2}, INPUTS))
        self.assertFalse(ladder.is_fresh(None, INPUTS))
        self.assertFalse(ladder.is_fresh({"version": 1}, INPUTS))


class HireTest(unittest.TestCase):
    """Hires: `inputs.expired` in freshness, a played row's `hire_ends`, and the picks
    line with a clock."""
    END = 1700000500  # a made-up second a hire ends

    def hired_doc(self, number, ends, results=(1, 1, 1), **kw):
        return doc([row(1, hired=[HEROES[1]], hire_ends=ends)], {1: battles(results)}, number=number,
                   stage=STAGE + number, **kw)

    def test_a_file_without_expired_in_its_inputs_is_not_fresh(self):
        d = won_doc(5)
        self.assertTrue(ladder.is_fresh(d, INPUTS))
        del d["inputs"]["expired"]
        self.assertFalse(ladder.is_fresh(d, INPUTS))
        with self.assertRaises(ValueError) as e:
            ladder.check_doc(d)
        self.assertEqual(str(e.exception), "inputs: no `expired`")

    def test_the_same_expired_heroes_are_fresh_and_a_change_either_way_is_not(self):
        gone = [HEROES[0], HEROES[2]]
        d = json.loads(json.dumps(ladder.check_doc(won_doc(5, inputs={**INPUTS, "expired": gone}))))
        self.assertTrue(ladder.is_fresh(d, {**INPUTS, "expired": gone}))
        self.assertTrue(ladder.is_fresh(d, {**INPUTS, "expired": tuple(gone)}))
        self.assertFalse(ladder.is_fresh(d, {**INPUTS, "expired": gone + [HEROES[4]]}))  # one more hire ran out
        self.assertFalse(ladder.is_fresh(d, {**INPUTS, "expired": gone[:1]}))  # one was renewed
        self.assertFalse(ladder.is_fresh(d, INPUTS))  # all were
        self.assertFalse(ladder.is_fresh(won_doc(5), {**INPUTS, "expired": gone[:1]}))

    def test_check_doc_accepts_an_integer_or_none_for_hire_ends(self):
        d = ladder.check_doc(self.hired_doc(5, self.END))
        self.assertEqual((d["formations"][0]["hired"], d["formations"][0]["hire_ends"]), ([HEROES[1]], self.END))
        self.assertIn("hire_ends", ladder.FIT_KEYS)
        ladder.check_doc(self.hired_doc(5, None))  # a hired hero whose end is not known
        ladder.check_doc(won_doc(5))  # no hired hero: None
        with self.assertRaises(ValueError) as e:  # an end needs a hired hero
            ladder.check_doc(doc([row(1, hired=[], hire_ends=self.END)], {1: battles((1,))}))
        self.assertEqual(str(e.exception), "formation 1: `hire_ends` with no hired hero")
        d = doc([row(1, "unowned")], {})  # a row that was not played holds none of it
        self.assertNotIn("hire_ends", ladder.check_doc(d)["formations"][0])

    def test_check_doc_rejects_a_file_of_the_first_run(self):
        """The files written before this step have no `hire_ends` in a played row and no `expired` in the inputs."""
        def first_run(d, rows=True, inputs=True):
            d = copy.deepcopy(d)
            if inputs:
                del d["inputs"]["expired"]
            for r in d["formations"] if rows else ():
                r.pop("hire_ends", None)
            return d
        good = doc([row(1), row(2, hired=[HEROES[1]], hire_ends=self.END), row(3, "unowned")],
                   {1: battles((1, 1, 1)), 2: battles((1, 0, 0))})
        ladder.check_doc(good)
        self.assertEqual(ladder.VERSION, 1)  # the version stays: the check and the freshness test reject the old shape
        for rows, inputs, word in ((True, True, "inputs: no `expired`"), (True, False, "formation 1: no `hire_ends`"),
                                   (False, True, "inputs: no `expired`")):
            old = first_run(good, rows, inputs)
            with self.subTest(rows=rows, inputs=inputs), self.assertRaises(ValueError) as e:
                ladder.check_doc(old)
            self.assertEqual(str(e.exception), word)
            # the freshness test reads the inputs only; a row without `hire_ends` is the check's to refuse
            self.assertEqual(ladder.is_fresh(old, INPUTS), not inputs)
        unplayed = first_run(doc([row(3, "unowned")], {}))  # an old file with no played row fails on its inputs
        with self.assertRaises(ValueError):
            ladder.check_doc(unplayed)
        self.assertFalse(ladder.is_fresh(unplayed, INPUTS))

    def docs(self):
        slow = row(2, hired=[HEROES[2]], hire_ends=self.END - 400)  # ranked second: not the pick
        return [self.hired_doc(5, self.END),
                self.hired_doc(6, self.END + 100),
                self.hired_doc(7, None),  # a hired hero, its end unknown
                won_doc(8),  # no hired hero
                doc([row(1), slow], {1: battles((1, 1, 1), ms=30000), 2: battles((1, 1, 1), ms=50000)}, number=9,
                    stage=STAGE + 9),
                self.hired_doc(10, self.END - 400, results=(0, 0, 0))]  # no pick

    def picks(self, now=None, **kw):
        return ladder.report_lines(self.docs(), now=now, **kw)[-2]

    def test_the_picks_line_without_now_is_as_before(self):
        self.assertEqual(self.picks(), "picks that are not exact copies: 0 of 5; picks with a hired hero: 3 of 5")
        self.assertEqual(ladder.report_lines(self.docs()), ladder.report_lines(self.docs(), False, None))

    def test_the_picks_line_with_now_counts_the_picks_whose_hire_has_ended(self):
        head = "picks that are not exact copies: 0 of 5; picks with a hired hero: 3 of 5 (hire ended since the run: "
        for now, ended in ((self.END - 1000, 0), (self.END - 300, 0), (self.END + 1, 1), (self.END + 100, 1),
                           (self.END + 101, 2), (self.END + 10 ** 6, 2)):
            self.assertEqual(self.picks(now), f"{head}{ended})", now)
        self.assertEqual(ladder.report_lines(self.docs(), False, self.END + 1)[-2], f"{head}1)")  # the third argument
        self.assertEqual(self.picks(self.END + 1, verbose=True, acct="tester"), f"{head}1)")
        with_now, without = ladder.report_lines(self.docs(), now=self.END + 1), ladder.report_lines(self.docs())
        self.assertEqual([a == b for a, b in zip(with_now, without)], [True] * 4 + [False, True])  # that line only

    def test_a_hire_that_ends_exactly_at_now_is_not_counted_as_ended(self):
        # the client's test is strict: ended when the end is below the clock (tools/accounts.py `expired_hires`)
        self.assertTrue(self.picks(self.END).endswith("(hire ended since the run: 0)"))
        self.assertTrue(self.picks(self.END + 1).endswith("(hire ended since the run: 1)"))

    def test_files_of_an_older_login_are_not_counted_and_no_id_is_printed(self):
        old = self.hired_doc(11, self.END, inputs={**INPUTS, "login_ms": 500})
        lines = ladder.report_lines(self.docs() + [old], now=self.END + 1)
        self.assertTrue(lines[-2].endswith("picks with a hired hero: 3 of 5 (hire ended since the run: 1)"))
        for line in lines:
            for secret in (UID, ART, self.END, *HEROES):
                self.assertNotIn(str(secret), line.replace(",", ""), line)


class LineViewTest(unittest.TestCase):
    def test_marks_and_reach(self):
        docs = [won_doc(5), won_doc(6), won_doc(7, (1, 1, 0)), won_doc(8), won_doc(9, (0, 0, 0)),
                won_doc(10, (None, None, None)), doc([row(1, "unowned")], {}, number=11)]
        self.assertEqual(ladder.line_view(docs), {"position": 5, "marks": "WWwW.!-", "reach_every": 2,
                                                  "reach_any": 4, "first_open": 7})

    def test_all_won(self):
        v = ladder.line_view([won_doc(6), won_doc(5)])
        self.assertEqual((v["marks"], v["reach_every"], v["reach_any"], v["first_open"]), ("WW", 2, 2, None))

    def test_a_gap_in_the_numbers_stops_the_view(self):
        v = ladder.line_view([won_doc(5), won_doc(6), won_doc(8), won_doc(9)])
        self.assertEqual((v["marks"], v["reach_every"]), ("WW", 2))

    def test_docs_below_the_position_are_ignored(self):
        v = ladder.line_view([won_doc(3, (0, 0, 0)), won_doc(4, (0, 0, 0)), won_doc(5), won_doc(6, (1, 0, 0))])
        self.assertEqual(v, {"position": 5, "marks": "Ww", "reach_every": 1, "reach_any": 2, "first_open": 6})

    def test_no_doc_at_the_position(self):
        v = ladder.line_view([won_doc(4), won_doc(6), won_doc(7)])
        self.assertEqual(v, {"position": 5, "marks": "", "reach_every": 0, "reach_any": 0, "first_open": None})

    def test_no_docs(self):
        v = ladder.line_view([])
        self.assertEqual(v, {"position": None, "marks": "", "reach_every": 0, "reach_any": 0, "first_open": None})


class ReportTest(unittest.TestCase):
    def docs(self):
        """Two lines of one login: a main line of 4 stages from stage 5 and a second line of 2 from stage 2."""
        hired = row(2, hired=[HEROES[1]], exact=False, moved=1, copy_wins=1200, copy_tries=2400)
        return [
            won_doc(5, saved={"verdict": "no winner", "fresh": False}),
            doc([row(1), hired, row(3, "unowned")], {1: battles((1, 1, 0), ms=90000), 2: battles((1, 1, 1), ms=31500)},
                number=6, stage=STAGE + 6, saved={"verdict": "won", "fresh": True}),
            won_doc(7, (0, 0, 0), saved={"verdict": "won", "fresh": False}),
            doc([row(1, "unowned")], {}, number=8, stage=STAGE + 8, saved={"verdict": "no winner", "fresh": False}),
            won_doc(2, (1, 0, 0), line=4, kind="Side line", position=2,
                    saved={"verdict": "no winner", "fresh": False}),
            won_doc(3, (None, None, None), line=4, kind="Side line", position=2),
        ]

    def test_lines(self):
        self.assertEqual(ladder.report_lines(self.docs()), [
            "ladder of tester: stages checked with the newest login a run has seen (1970-01-01 00:00 UTC): 6 of 6"
            " (older files left out: 0)",
            "stages with a winning record formation: 3 of 6 (every test battle: 2; some: 1; none: 1; host errors: 1"
            " (stages with one in any battle; in every battle: 1); no formation fits: 1)",
            "  Main line: from stage 5, reach 2 stages winning every test battle (2 with at least one win); first"
            " stage without one: 7; WW.-",
            "  Side line: from stage 2, reach 0 stages winning every test battle (1 with at least one win); first"
            " stage without one: 2; w!",
            "saved \"no winner\" verdicts that a record formation beats: 2 of 3; saved winners where no record"
            " formation wins: 1 of 2",
            "picks that are not exact copies: 1 of 3; picks with a hired hero: 1 of 3",
            "copied teams, not searched: heroes and squares are the record owner's; the owner's hero builds, pets and"
            " artifact level are not the account's; a test battle is one of 3 seeds, not the game's seed",
        ])

    def test_host_errors_count_every_stage_with_one_in_any_battle(self):
        partial = doc([row(1), row(2)], {1: battles((1, 1, 1)), 2: battles((0, None, 0))}, number=6)
        self.assertEqual(partial["status"], "every")
        head = "stages with a winning record formation: "
        self.assertEqual(ladder.report_lines([won_doc(5), partial])[1],
                         head + "2 of 2 (every test battle: 2; some: 0; none: 0; host errors: 1 (stages with one in any"
                         " battle; in every battle: 0); no formation fits: 0)")
        self.assertEqual(ladder.report_lines([won_doc(5), partial, won_doc(7, (None, None, None))])[1],
                         head + "2 of 3 (every test battle: 2; some: 0; none: 0; host errors: 2 (stages with one in any"
                         " battle; in every battle: 1); no formation fits: 0)")

    def test_no_host_error_leaves_the_line_as_it_was(self):
        docs = [d for d in self.docs() if d["status"] != "errors"]
        self.assertEqual(ladder.report_lines(docs)[1],
                         "stages with a winning record formation: 3 of 5 (every test battle: 2; some: 1; none: 1; host"
                         " errors: 0; no formation fits: 1)")

    def test_verbose_adds_a_line_per_stage_under_its_line(self):
        lines = ladder.report_lines(self.docs(), verbose=True)
        self.assertEqual(lines[3:7], [
            "  5: 1 of 1 formations win every test battle; best 3 of 3 in 40.0 s; copied by others 5 of 10",
            # 3 won battles of 31,500 ms: 94,500 / 3 / 1000
            "  6: 1 of 3 formations win every test battle; best 3 of 3 in 31.5 s; copied by others 1,200 of 2,400",
            "  7: 0 of 1 formations win every test battle; best 0 of 3 in - s; copied by others 5 of 10",
            "  8: 0 of 1 formations win every test battle; best -; copied by others -"])
        self.assertTrue(lines[7].startswith("  Side line:"))
        self.assertEqual(lines[8:10], [
            "  2: 0 of 1 formations win every test battle; best 1 of 3 in 40.0 s; copied by others 5 of 10",
            "  3: 0 of 1 formations win every test battle; best 0 of 3 in - s; copied by others 5 of 10"])
        self.assertEqual(len(lines), len(ladder.report_lines(self.docs())) + 6)

    def test_docs_of_two_logins_leave_the_older_out(self):
        old = {**INPUTS, "login_ms": 500, "state": "s0"}
        docs = [won_doc(5), won_doc(6), won_doc(6, (0, 0, 0), inputs=old), won_doc(7, (0, 0, 0), inputs=old),
                won_doc(1, (0, 0, 0), inputs=old, line=9, kind="Old line", position=1)]
        lines = ladder.report_lines(docs)
        self.assertEqual(lines[0],
                         "ladder of tester: stages checked with the newest login a run has seen (1970-01-01 00:00 UTC): 2 of 5"
                         " (older files left out: 3)")
        self.assertTrue(lines[1].startswith("stages with a winning record formation: 2 of 2 (every test battle: 2;"))
        self.assertIn("reach 2 stages", lines[2])
        self.assertTrue(lines[2].endswith("; WW"))
        self.assertFalse(any("Old line" in x for x in lines))

    def test_no_docs_prints_only_the_first_line(self):
        self.assertEqual(ladder.report_lines([], acct="tester"),
                         ["ladder of tester: stages checked with the newest login a run has seen (-): 0 of 0"
                          " (older files left out: 0)"])
        self.assertEqual(ladder.report_lines([], verbose=True),
                         ["ladder of -: stages checked with the newest login a run has seen (-): 0 of 0"
                          " (older files left out: 0)"])

    def test_login_text(self):
        self.assertEqual(ladder.login_text(1_766_000_000_000), "2025-12-17 19:33 UTC")
        for ms in (0, 10 ** 20, 10 ** 400):
            self.assertEqual(ladder.login_text(ms), "unknown")
        self.assertIn(" a run has seen (unknown): 1 of 1 (",
                      ladder.report_lines([won_doc(5, inputs={**INPUTS, "login_ms": 0})])[0])

    def test_one_file_of_a_later_login_leaves_all_the_others_out(self):
        later = won_doc(9, inputs={**INPUTS, "login_ms": 86_400_000 * 20})
        lines = ladder.report_lines([won_doc(5), won_doc(6), won_doc(7), later])
        self.assertTrue(lines[0].endswith(" a run has seen (1970-01-21 00:00 UTC): 1 of 4 (older files left out: 3)"))

    def test_no_result_at_the_position(self):
        lines = ladder.report_lines([won_doc(7, position=5)])
        self.assertEqual(lines[2], "  Main line: from stage 5, reach 0 stages winning every test battle (0 with at"
                                   " least one win); first stage without one: -; no result at that stage")

    def test_seed_counts_of_two_runs(self):
        lines = ladder.report_lines([won_doc(5), won_doc(6, (1,), inputs={**INPUTS, "seeds": [11]})])
        self.assertIn("a test battle is one of 1 or 3 seeds, not the game's seed", lines[-1])

    def test_counts_have_separators_above_999(self):
        new = [won_doc(n, position=1) for n in range(1, 1201)]
        old = [won_doc(n, position=1, inputs={**INPUTS, "login_ms": 500}) for n in range(1, 1101)]
        lines = ladder.report_lines(new + old)
        self.assertEqual(lines[0], "ladder of tester: stages checked with the newest login a run has seen (1970-01-01"
                                   " 00:00 UTC): 1,200 of 2,300"
                                   " (older files left out: 1,100)")
        self.assertTrue(lines[1].startswith("stages with a winning record formation: 1,200 of 1,200 (every test"
                                            " battle: 1,200; some: 0;"))
        self.assertIn("reach 1,200 stages winning every test battle (1,200 with at least one win)", lines[2])
        self.assertIn("picks that are not exact copies: 0 of 1,200; picks with a hired hero: 0 of 1,200", lines[4])

    def test_no_line_holds_an_id(self):
        docs = self.docs()
        secrets = {UID, ART, *HEROES, *(d["stage"] for d in docs)}
        for verbose in (False, True):
            for line in ladder.report_lines(docs, verbose=verbose):
                digits = line.replace(",", "")
                for s in secrets:
                    self.assertNotIn(str(s), digits, line)


if __name__ == "__main__":
    unittest.main()
