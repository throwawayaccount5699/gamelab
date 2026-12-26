"""Tests of tools.hunt_mix with made-up ids: no engine, no game data but the last test's."""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gamelab.paths import REPO_ROOT, work_dir
from tools import hunt_mix

HEAD = {"group": 701, "std_level": 801, "attribute_rule": 2, "seeds": [11, 22]}


def tm(*heroes, artifact=0):
    return {"heroes": list(heroes), "squares": list(range(1, len(heroes) + 1)), "artifact": artifact}


def rows(ms):
    return [[1, ms, 10000, ms], [1, ms + 200, 10000, ms + 200]]


def split(*teams):
    """The `teams` and `scores` of a result from (team, ms) per field."""
    return {"teams": [t for t, _ in teams], "scores": [[dict(zip(hunt_mix.NAMES, e)) for e in rows(ms)] for _, ms in teams]}


class Best(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)

    def result(self, name, *teams, start=None, dated=False, **head):
        doc = {**HEAD, **head, **split(*teams), "start": split(*(start or teams)), "final": split(*teams)}
        if dated:
            doc["library"] = {"lines": 1}
        (self.dir / name).write_text(json.dumps(doc), encoding="utf-8")
        return str(self.dir / name)

    def library(self, name, *lines, inputs="aa", raw="", state=None, **head):
        """`lines`: (field, team, ms or None). Version 1, or 2 when `state` is (name, {hero: digest}, {artifact: level},
        login_ms) with `common` "c" unless `head` says otherwise."""
        if state:
            head = {"library": 2, "inputs": None, "common": "c", "state": state[0],
                    "heroes": {str(h): d for h, d in state[1].items()}, "artifacts": {str(a): v for a, v in state[2].items()},
                    **({"login_ms": state[3]} if state[3] else {}), **head}
        docs = [{"library": 1, "mode": "dream-hunt", **HEAD, "inputs": inputs, **head},
                *({"field": f, **t, "entries": None if ms is None else rows(ms)} for f, t, ms in lines)]
        (self.dir / name).write_text("".join(json.dumps(d) + "\n" for d in docs) + raw, encoding="utf-8")
        return str(self.dir / name)

    def go(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = hunt_mix.main(["best", *map(str, argv)])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def two(self):
        """Two results of which each has one good field."""
        return (self.result("a.json", (tm(1, 2), 1000), (tm(3), 9000)), self.result("b.json", (tm(4), 9000), (tm(5), 2000)))

    def test_joins_the_teams_of_two_files_and_writes_a_start(self):
        code, out, _ = self.go(*self.two(), "--undated", "--top", "2", "--out-dir", self.dir / "o")
        self.assertEqual(code, 0)
        self.assertIn("library: field 1: 2 teams, field 2: 2 teams\n", out)
        self.assertIn("best: 3.2 s mean (proven, ", out)
        self.assertIn("best input state: 10.2 s mean, a.json (best)", out)
        self.assertIn("recombination better than every input state: yes", out)
        self.assertIn("mix 1: 3.2 s mean; best of 10 = attempt 1 of 2: (2 kills, 3000 ms); attempts: 2 kills 3000 ms "
                      "seed 11; 2 kills 3400 ms seed 22", out)
        self.assertEqual(sorted(p.name for p in (self.dir / "o").iterdir()), ["mix-1.json", "mix-2.json"])
        path = self.dir / "o" / "mix-1.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((doc["teams"], doc["seeds"]), ([tm(1, 2), tm(5)], [11, 22]))
        self.assertEqual(doc["source"]["scores"], split((tm(1, 2), 1000), (tm(5), 2000))["scores"])
        from tools import modes
        self.assertEqual(modes.hunt_read_teams(path, 2, {1, 2, 5}, {}, [(), ()]), [((1, 2), (1, 2), 0), ((5,), (1,), 0)])
        self.assertEqual(modes.hunt_file_seeds(path), [11, 22])

    def test_no_when_an_input_is_the_best(self):
        a, b = self.two()
        c = self.result("c.json", (tm(1, 2), 1000), (tm(5), 2000))
        out = self.go(a, b, c, "--undated")[1]
        self.assertIn("best input state: 3.2 s mean, c.json (best)", out)
        self.assertIn("recombination better than every input state: no", out)

    def test_the_start_counts_as_a_state_and_its_teams_as_scored(self):
        a = self.result("a.json", (tm(1), 5000), (tm(2), 5000), start=[(tm(1), 5000), (tm(3), 1000)])
        self.assertIn("best input state: 6.2 s mean, a.json (start)", self.go(a, "--undated")[1])

    def test_two_weeks_exit_2_and_name_both(self):
        code, _, err = self.go(self.two()[0], self.result("w.json", (tm(1), 5), (tm(2), 5), group=702), "--undated")
        self.assertEqual(code, 2)
        for word in ("group 701", "a.json", "group 702", "w.json"):
            self.assertIn(word, err)

    def test_another_seed_list_is_left_out_and_counted(self):
        code, out, _ = self.go(*self.two(), self.result("s.json", (tm(8), 1), (tm(9), 1), seeds=[11, 33]), "--undated")
        self.assertEqual(code, 0)
        self.assertIn("left out: 2 teams on another seed list", out)
        self.assertIn("best: 3.2 s mean", out)

    def test_version_1_libraries_with_other_inputs_are_joined(self):
        a = self.library("a.teams.jsonl", (1, tm(1), 1000), (2, tm(2), 1000))
        b = self.library("b.teams.jsonl", (1, tm(3), 500), (2, tm(4), 500), inputs="bb")
        code, out, _ = self.go(a, b, "--out-dir", self.dir / "o")
        self.assertEqual(code, 0)
        self.assertIn("the order of the states is unknown, the first file named is the reference", out)
        self.assertIn("account state: aa (a.teams.jsonl); 2 teams are of an older state", out)
        self.assertIn("best: 1.2 s mean", out)
        self.assertIn("teams from an older state: 2 of 2", out)
        self.assertTrue(out.endswith("splits that need a re-score, with a team from an older state: 1 of 1\n"))
        source = json.loads((self.dir / "o" / "mix-1.json").read_text(encoding="utf-8"))["source"]
        self.assertEqual((source["state"], source["older_fields"]), ("aa", [1, 2]))
        out = self.go(a, b, "--inputs", "bb")[1]
        self.assertNotIn("unknown", out)
        self.assertIn("teams from an older state: 0 of 2", out)
        out = self.go(a, b, "--fresh-only")[1]
        self.assertIn("left out: 2 teams of an older account state (--fresh-only)", out)
        self.assertIn("best: 2.2 s mean", out)
        self.assertEqual(self.go(a, b, "--inputs", "cc")[0], 2)

    OLD = ("old", {1: "x", 2: "x", 3: "x", 9: "x"}, {50: 1, 51: 1}, 1000)
    NEW = ("new", {1: "x", 2: "y", 3: "x"}, {50: 1, 51: 2}, 2000)

    def test_a_level_up_makes_only_that_heros_teams_stale(self):
        """The newest login is the reference, named last or first; hero 2, artifact 51 changed and hero 9 is gone."""
        new = self.library("new.teams.jsonl", (2, tm(8), 9000), state=self.NEW)
        for team, stale in ((tm(1, 3), 0), (tm(1, artifact=50), 0), (tm(1, 2), 1), (tm(1, artifact=51), 1), (tm(9), 1)):
            old = self.library("old.teams.jsonl", (1, team, 1000), state=self.OLD)
            for files in ((old, new), (new, old)):
                code, out, _ = self.go(*files)
                self.assertEqual(code, 0)
                self.assertIn("account state: new (new.teams.jsonl)", out)
                self.assertIn(f"teams from an older state: {stale} of 2", out)
        old = self.library("old.teams.jsonl", (1, tm(1, 3), 1000), state=self.OLD, common="other")
        self.assertIn("teams from an older state: 1 of 2", self.go(old, new)[1])

    def test_a_team_in_two_states_keeps_the_references_score(self):
        old = self.library("old.teams.jsonl", (1, tm(1, 2), 1000), (1, tm(1), 4000), (2, tm(3), 1000), state=self.OLD)
        new = self.library("new.teams.jsonl", (1, tm(1, 2), 5000), (1, tm(1), 6000), state=self.NEW)
        out = self.go(old, new)[1]
        self.assertIn("best: 6.2 s mean", out)
        self.assertIn("left out: 2 second scores: teams scored in two account states", out)
        self.assertIn("teams from an older state: 0 of 2", out)

    def test_two_states_of_one_login_need_inputs(self):
        a = self.library("a.teams.jsonl", (1, tm(1), 1000), (2, tm(2), 1000), state=self.NEW)
        b = self.library("b.teams.jsonl", (1, tm(3), 500), state=("bb", *self.NEW[1:]), common="other")
        code, _, err = self.go(a, b)
        self.assertEqual(code, 2)
        for word in ("new", "a.teams.jsonl", "bb", "b.teams.jsonl", "--inputs"):
            self.assertIn(word, err)
        self.assertEqual(self.go(a, b, "--inputs", "bb")[0], 0)

    def test_a_version_1_file_is_stale_beside_a_dated_one(self):
        one = self.library("one.teams.jsonl", (1, tm(1), 1000))
        two = self.library("two.teams.jsonl", (2, tm(3), 1000), state=self.NEW)
        self.assertIn("teams from an older state: 1 of 2", self.go(one, two)[1])
        self.assertIn("account state: aa (one.teams.jsonl); 1 teams", self.go(one, two, "--inputs", "aa")[1])

    def test_a_result_without_a_digest_needs_undated(self):
        code, out, _ = self.go(*self.two())
        self.assertEqual(code, 1)
        self.assertIn("left out: 2 results without a known account state (--undated)", out)
        lib = self.library("l.teams.jsonl", (1, tm(1), 5000), (2, tm(2), 5000))
        self.assertIn("best: 10.2 s mean", self.go(lib, *self.two())[1])
        self.assertIn("best: 3.2 s mean", self.go(lib, *self.two(), "--undated")[1])

    def test_the_library_beside_a_result_is_read_and_dates_it(self):
        a = self.result("a.json", (tm(1), 5000), (tm(2), 5000), dated=True)
        self.library("a.teams.jsonl", (1, tm(1), 5000), (2, tm(2), 5000), (1, tm(3), 1000), (1, tm(4), None))
        code, out, _ = self.go(a)
        self.assertEqual(code, 0)
        self.assertIn("library: field 1: 2 teams, field 2: 1 teams", out)
        self.assertIn("left out: 1 teams whose battle failed", out)
        self.assertIn("recombination better than every input state: yes", out)
        doc = json.loads(Path(a).read_text(encoding="utf-8"))
        for inputs, code in (("aa", 0), ("bb", 1)):   # the library of a later run with other inputs is not this result's
            Path(a).write_text(json.dumps({**doc, "library": {"lines": 5, "inputs": inputs}}), encoding="utf-8")
            out = self.go(a)[1]
            self.assertEqual("left out: 1 results without a known" in out, bool(code))
        # a result that says nothing of a library was not written by the run whose library lies beside it
        self.result("a.json", (tm(1), 5000), (tm(2), 5000))
        self.assertIn("left out: 1 results without a known", self.go(a)[1])

    def test_a_bare_team_list_is_skipped_and_counted(self):
        for i, doc in enumerate(({"teams": [tm(1), tm(2)]}, [1], "x")):
            (self.dir / f"bare{i}.json").write_text(json.dumps(doc), encoding="utf-8")
        (self.dir / "bare3.json").write_text("{", encoding="utf-8")
        code, out, _ = self.go(*self.two(), *(self.dir / f"bare{i}.json" for i in range(4)), "--undated")
        self.assertEqual(code, 0)
        self.assertIn("left out: 4 files that are no Dream Hunt result or library", out)

    def test_broken_library_lines_are_skipped_and_counted(self):
        good = [(1, tm(1), 1000), (2, tm(2), 1000)]
        bad = ["{", "[]", "7", "null", '"x"', "", "{}", '{"field": 1}', "[" * 5000,
               json.dumps({"field": 0, **tm(5), "entries": rows(1)}),
               json.dumps({"field": 1, **tm(5, 5), "entries": rows(1)}),
               json.dumps({"field": 1, **tm(5), "entries": rows(1)[:1]}),
               json.dumps({"field": 1, **tm(5), "entries": [[1, 2, 3, float("nan")]] * 2}),
               json.dumps({"field": 1, **tm(5), "entries": [[1, 2, 3, "4"]] * 2}),
               json.dumps({"field": 1, **tm(5)})]
        lib = self.library("l.teams.jsonl", *good, raw="\n".join(bad) + '\n{"field": 1, "her')
        code, out, _ = self.go(lib)
        self.assertEqual(code, 0)
        self.assertIn(f"left out: {len(bad) + 1} library lines that hold no team", out)
        self.assertIn("library: field 1: 1 teams, field 2: 1 teams", out)
        (self.dir / "cut.teams.jsonl").write_bytes(b'{"library": 1, "gro\xff')
        (self.dir / "empty.teams.jsonl").write_bytes(b"")
        out = self.go(lib, self.dir / "cut.teams.jsonl", self.dir / "empty.teams.jsonl")[1]
        self.assertIn("left out: 2 files that are no Dream Hunt result or library", out)

    def test_a_file_named_twice_counts_once(self):
        a = self.result("a.json", (tm(1), 5000), (tm(2), 5000), dated=True)
        lib = self.library("a.teams.jsonl", (1, tm(1), 5000), (2, tm(2), 5000), (1, tm(3), None))
        once = self.go(a)[1]
        self.assertEqual(self.go(a, a, lib, self.dir / "." / "a.json")[1], once)
        self.assertIn("2 sources", once)
        self.assertIn("left out: 1 teams whose battle failed", self.go(lib, a, lib)[1])

    def test_one_team_with_two_scores_keeps_the_dated_one_and_is_counted(self):
        a = self.result("a.json", (tm(1), 1000), (tm(2), 1000))
        lib = self.library("l.teams.jsonl", (1, tm(1), 5000), (2, tm(2), 1000))
        out = self.go(a, lib, "--undated")[1]
        self.assertIn("left out: 2 second scores: teams scored in two account states", out)
        self.assertIn("best: 6.2 s mean", out)
        self.assertIn("best input state: 6.2 s mean", out)

    def test_bad_use_exits_2(self):
        a, b = self.two()
        self.assertEqual(self.go(a, "--top", "0")[0], 2)
        self.assertEqual(self.go(a, "--attempts", "0")[0], 2)
        self.assertEqual(self.go(self.dir / "none.json")[0], 2)
        code, _, err = self.go(a, b, "--undated", "--out-dir", REPO_ROOT / "zz-mix")
        self.assertEqual(code, 2)
        self.assertIn("refusing to write", err)
        self.assertFalse((REPO_ROOT / "zz-mix").exists())

    def test_no_split_exits_1(self):
        for name, teams in (("a", [(1, tm(1), 5), (2, tm(1), 5)]), ("b", [(2, tm(1), 5)])):
            code, out, _ = self.go(self.library(f"{name}.teams.jsonl", *teams), "--out-dir", self.dir / "o")
            self.assertEqual(code, 1)
            self.assertIn("no split", out)
        self.assertFalse((self.dir / "o").exists())

    def test_twice_is_equal(self):
        files, got = self.two(), []
        for name in ("o", "p"):
            text = self.go(*files, "--undated", "--top", "3", "--out-dir", self.dir / name)[1].replace(str(self.dir / name), "")
            got.append((text, [p.read_bytes() for p in sorted((self.dir / name).iterdir())]))
        self.assertEqual(got[0], got[1])

    def test_starts_no_engine(self):
        code = ("import sys; from tools import hunt_mix; hunt_mix.main(['best', *sys.argv[1:], '--undated']); "
                "assert not {'lupa', 'gamelab.sim.host', 'gamelab.accounts', 'tools.modes'} & set(sys.modules)")
        got = subprocess.run([sys.executable, "-c", code, *self.two()], cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr)

    def test_never_worse_than_the_best_input_on_the_saved_results(self):
        root = work_dir("modes")
        weeks = {}
        for path in sorted(root.glob("*/dream-hunt-*.json")) if root.is_dir() else ():
            source = hunt_mix.read_result(path, None, hunt_mix.Counter())
            if source:
                weeks.setdefault((path.parent, source["week"]), []).append(path)
        if not weeks:
            self.skipTest("no saved Dream Hunt result in the work folder")
        for files in weeks.values():
            left = hunt_mix.Counter()
            sources = hunt_mix.agree([dict(s, state=None) for s in hunt_mix.read_files(files, left)], None, True, left)[0]
            library = {}
            for s in sources:
                for f, team, entries in s["rows"]:
                    library.setdefault(f, {}).setdefault(team, entries)
            got = hunt_mix.team_split.recombine([list(library[f].items()) for f in sorted(library)],
                                                hunt_mix.team_split.mean_reach)
            self.assertTrue(got["proven"])
            self.assertLessEqual(got["best"][0]["value"], hunt_mix.best_state(sources, library)[0])


if __name__ == "__main__":
    unittest.main()
