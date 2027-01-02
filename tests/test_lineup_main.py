"""OPT-26 step 2: tools.lineup.main end to end on fakes, and the unseeded run pinned.

Synthetic: the fake Lua, host and account of the patches below stand in for the decoded pack and the captures, so the
test runs on a bare runner. The pinned digests are of this fake world's output, not of game data. The fake battle
(`fake_run`) wins only with hero 6 on square 1, so no ranked team wins every seed and `--place-when needed` places.
`run` is reused by later steps: extra argv is appended to the base one, `env` is applied to os.environ.
"""
import contextlib
import hashlib
import io
import itertools
import json
import os
import pickle
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab.server import codec
from gamelab.sim import host
from gamelab.paths import REPO_ROOT
from tools import confirm, lineup, lineup_seeds, phase_buff, records, run_cost
from tests.inline_pool import Submit, on_stock
from tests.test_lineup_history import BtData, Hero, UID, make_data, make_team
from tests.test_lineup_history import FakeLua as HistoryLua
from tests.test_lineup_squares import CELLS
from tests.test_records import put_record

# OPT-82 re-pinned every "out" digest (the estimates that the plan prints for quick and standard, whose screen now counts every seed as its most,
# and, under `needed`, the line on lower stages). Of the documents only those of `needed` changed, and there only the
# estimated seconds (`norm_doc` takes `lower` out): their searches find no full win.
# SIM-23 re-pinned every digest of this file: phase 2 takes over the battles of phase 1, so the counts and the estimates that a document
# and its output give are lower. Without them they were compared with the run before, in the five modes: equal. Before that:
# OPT-31 steps 2 and 3 re-pinned all six (step 3: a pet of one unit leaves a start square to the heroes; step 2: the screen range follows the fewest pet units). Pinned before OPT-26 touched tools/; re-pinned ("out") for OPT-30 step 7: the default
# --seed-from is records, which adds the record lines of an empty store to the output (the documents are unchanged).
PINS = {
    ("always", "json"): "101d47790bc688d6",
    ("always", "out"): "0b5ebeb7f8037258",
    ("needed", "json"): "d45fe451a649cb89",
    ("needed", "out"): "13eb6ecd438e4281",
}

# origin/main's "out" pins: `--seed-from none` must reproduce them exactly (the old output, no record lines).
NONE_OUT = {"always": "f683597f980c456b", "needed": "ab67f75b4d337a52"}

# OPT-31 step 2: the values above before the plan's screen range followed the fewest pet units: a run with every team's
# fewest pets at 2 (the template's two) must reproduce them.
OPT29_PINS = {
    ("always", "json"): "69e5ceb188822200",
    ("always", "out"): "20a3241eec8c7790",
    ("needed", "json"): "103712a4839ebf41",
    ("needed", "out"): "00c18205c02616c3",
}
OPT29_NONE_OUT = {"always": "203507573a7bfb97", "needed": "e39d0df529be790f"}

# OPT-65: every pin above is of a run before the time key. This fake world's battles take 0 ms, so a run ranked by
# time orders as (wins, damage) did, and the pins must still hold once what the key added is taken out again
# (`untimed`, `untimed_out`). The pins below are (document, output) of the same fake world computed before the
# time key: the damage runs, and `--place-search all` / `swap`.
BEFORE_KEY = {
    ("damage", "squares"): ("108443920b724adf", "3d1e027414586ef4"),
    ("damage", "none"): ("108443920b724adf", "0ab49f68bf5e8399"),
    ("damage", "all"): ("fe9ab394a80a59b7", "40b9e32878d2365f"),
    ("damage", "swap"): ("3043a6534c2f70f9", "49968e585be6dbfe"),
    ("win", "all"): ("9c6584a1154bf4d1", "2f5c08c93fa0819f"),
    ("win", "swap"): ("1756c61d9a19b1c8", "ce88e8b8cb8bc61f"),
}
# OPT-70: (output, document, battle keys), the expected digests of a run on a field of 10 squares where every team fits
# (`SmallField`).
FITTED_BEFORE = ("e6aa603a6d9f1404", "ed5abf65e576441e", "808c2fd434652fc2")
PLAN_OUT = {"needed": "269498047a231408", "always": "b06792309389550f", "damage": "292f21b775779ab2"}

SUBS = {}


class _Hero:
    def __init__(self, tid):
        self.tid = tid
        self.gs = 100 - tid

    def SerializeToString(self):
        return Hero(tid=self.tid, level=3).SerializeToString()


class _Fairy:
    def __init__(self, tid, level):
        self.tid, self.level = tid, level


class _User:
    def __init__(self):
        self.heroes = [_Hero(t) for t in range(1, 9)]
        self.fairies = [_Fairy(30, 4), _Fairy(31, 2)]
        self.uid = UID


class _Up:
    def __init__(self):
        self.fields = {0: mock.Mock()}
        self.fields[0].self = {"teamID": 1, "slotUnits": make_team()["self"]["slotUnits"],
                               "fairies": [{"uid": UID, "fairyID": 30}]}


class FakeLua(HistoryLua):
    def eval(self, code):
        if "SubordinateID" in code:
            return lambda h: str(SUBS.get(h) or "")
        return super().eval(code)


def fake_run(lua, msg, ults=None):
    units = msg["input"]["rounds"][0]["self"]["slotUnits"]
    heroes = [(u["slotID"], u["unitKey"]["player"]["hid"]) for u in units if "player" in u["unitKey"]]
    dmg = sum(s * h for s, h in heroes)
    dmg += sum(2 * u["slotID"] for u in units if "campPet" in u["unitKey"])
    dmg += msg["data"]["seed"] % 7
    won = (1, 6) in heroes
    return {"result": 1 if won else 2, "damage": dmg, "battleSecs": 1}


def timed(ms_of, run_=None):
    """`fake_run` (or `run_`) whose output also has one round of `ms_of(heroes, damage)` milliseconds (OPT-65);
    `heroes` is [(square, hero id)]. Result and damage are the wrapped battle's."""
    def play(lua, msg, ults=None):
        out = (run_ or fake_run)(lua, msg, ults)
        units = msg["input"]["rounds"][0]["self"]["slotUnits"]
        heroes = [(u["slotID"], u["unitKey"]["player"]["hid"]) for u in units if "player" in u["unitKey"]]
        return {**out, "rounds": [{"battleMs": ms_of(heroes, out["damage"])}]}
    return play


def win_run(lua, msg, ults=None):
    """`fake_run` where every battle is won."""
    return {**fake_run(lua, msg, ults), "result": 1}


def fake_init(work, data_bytes, team, roster_bytes, ults="backstage", log=None, score="win", fits=None):
    lineup._W.clear()
    lineup._W.update(lua=FakeLua(), host=host, data=BtData.FromString(data_bytes), hero=Hero, team=team,
                     roster=roster_bytes, look=None, ults=ults, site="team", log=None, score=score, fits=fits or {})
    if log:
        lineup._open_log(log)


class FakePool(Submit):
    def __init__(self, workers, initializer=None, initargs=()):
        self.initializer, self.initargs = initializer, initargs

    def __enter__(self):
        self.initializer(*self.initargs)
        return self

    def __exit__(self, *a):
        return False

    def map(self, fn, tasks, chunksize=1):
        return [fn(t) for t in tasks]


def _lua_shape(d):
    return {"seed": d.seed} if isinstance(d, BtData) else d


def make_acc():
    return {"user": _User(), "user_ms": 2, "user_dir": "c", "uid": UID, "note": "account acct1",
            "deployed": Counter({1: 3, 2: 3, 3: 2, 4: 2, 5: 1, 6: 1}), "up": _Up(), "data": make_data(),
            "template_ms": 1, "template_dir": "c"}


def base_argv(out):
    return ["caps", "--stage", "1", "--history", "off", "--buff-date", "template", "--account", "template",
            "--artifacts", "30,31", "--place", "2", "--place-top", "2", "--place-moves", "8", "--pet-top", "1",
            "--workers", "1", "--json", str(out)]


def run(extra_argv=(), env=None, setup=None, patches=()):
    """tools.lineup.main on the fakes: (rc, stdout text, the --json document). The history store is `<tmp>/history`
    (GAMELAB_HISTORY_DIR); `setup(store folder)` runs before main (OPT-26: build the store); `patches` are
    (object, name, value) set for the run."""
    with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as st:
        out = Path(tmp) / "out.json"
        po = lambda *a, **k: st.enter_context(mock.patch.object(*a, **k))
        po(host, "available", return_value=True)
        po(host, "pool", return_value=None)
        po(codec, "request_key", return_value=b"k")
        po(host, "lua_shape", side_effect=_lua_shape)
        po(host, "new_runtime", side_effect=lambda: FakeLua())
        po(host, "load")
        po(lineup, "read_account", return_value=make_acc())
        po(lineup, "stage_rows", side_effect=lambda ids, lua=None: {s: (1, 2, 7, "t") for s in ids})
        po(lineup, "use_camp_pet", return_value=True)
        po(lineup, "square_cells", side_effect=lambda lua, s: dict(CELLS))
        po(lineup, "artifact_rows", return_value={})
        po(lineup, "pack_hash", return_value="p")
        po(lineup, "_init", fake_init)
        po(lineup, "ProcessPoolExecutor", FakePool)
        po(confirm, "on_stock", on_stock)
        po(phase_buff, "stage_season_line", return_value=(108, 7))
        po(run_cost, "load_warning", return_value=None)
        po(host, "run", side_effect=fake_run)
        st.enter_context(mock.patch.dict(lineup._W, clear=True))
        for obj, name, value in patches:
            po(obj, name, value)
        if setup:
            setup(Path(tmp) / "history")
        full = {"GAMELAB_WORK_DIR": tmp, "GAMELAB_HISTORY_DIR": str(Path(tmp) / "history"), "GAMELAB_KEEP_AWAKE": "0", "GAMELAB_PROGRESS_SECS": "0",
                "GAMELAB_ENGINE_STDOUT": "1", **(env or {})}
        st.enter_context(mock.patch.dict(os.environ, full))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = lineup.main(base_argv(out) + list(extra_argv))
        doc = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
        return rc, buf.getvalue(), doc


def norm_out(text):
    lines = [x for x in text.splitlines() if not x.startswith(("saved ", "run cost:"))]
    # ENV-2 step 10: the account line reads "account acct1; login ..." (the note), not "account: uid 5; ..."; the pins
    # are of the text with the old wording
    lines = [x.replace("account acct1; login", "account: uid 5; login") for x in lines]
    return re.sub(r"\d+s\b", "Ns", "\n".join(lines))


def norm_doc(doc):
    """The document without the measured wall-clock seconds of the cost sites (the only field that differs per run) and
    without what WEB-14 added (it must be there): the pins are of documents without it."""
    doc = json.loads(json.dumps(doc))
    for st in doc["stages"].values():
        del st["start"]
        st.pop("lower", None)  # OPT-82
        for row in st["ranking"]:
            assert ("slots" in row) == ("pets" in row)
            row.pop("slots", None), row.pop("pets", None)
    for site in doc["inputs"]["cost"]["sites"].values():
        site.pop("seconds", None)
    return doc


def scored_rows(doc):
    """Every scored row of a --json document: the ranking, the placed rows, their pet search's start and each
    artifact ranking."""
    for st in doc["stages"].values():
        yield from st["ranking"]
        for p in st["placed"]:
            yield p
            if p["pet_search"]:
                yield p["pet_search"]["start"]
        for a in st["artifacts"]:
            yield from a["ranking"]


def untimed(doc):
    """`norm_doc` of a run ranked by time without what OPT-65 added: `inputs.key` and the `ms` of every scored row
    (both must be there)."""
    doc = norm_doc(doc)
    assert doc["inputs"].pop("key") == "time"
    for row in scored_rows(doc):
        del row["ms"]
    return doc


def untimed_out(text):
    """`norm_out` without what OPT-65 added: the seconds after a score and the `fastest win` line."""
    lines = [x for x in norm_out(text).splitlines() if " fastest win: " not in x]
    return re.sub(r", \d+\.\d s", "", "\n".join(lines))


def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


class MainUnseeded(unittest.TestCase):
    def test_run_shape_always(self):
        rc, _, doc = run(["--place-when", "always"])
        self.assertEqual(rc, 0)
        st = doc["stages"]["1"]
        self.assertEqual(len(st["ranking"]), 6)
        self.assertEqual(len(st["placed"]), 2)
        self.assertNotIn("seeds", st)
        for p in st["placed"]:
            self.assertEqual(len(p["slots"]), 6)
            self.assertIn("pet_search", p)
            ent = [a for a in st["artifacts"] if a["order"] == p["order"]]
            self.assertEqual(len(ent), 1)
            self.assertEqual(len(ent[0]["ranking"]), 2)

    def test_needed_places(self):
        rc, _, doc = run(["--place-when", "needed"])
        self.assertEqual(rc, 0)
        st = doc["stages"]["1"]
        self.assertFalse(st["place_skipped"])
        self.assertTrue(st["placed"])

    def test_two_runs_equal_and_pinned(self):
        for when in ("always", "needed"):
            with self.subTest(when=when):
                a, b = run(["--place-when", when]), run(["--place-when", when])
                self.assertEqual(norm_doc(a[2]), norm_doc(b[2]))
                self.assertEqual(norm_out(a[1]), norm_out(b[1]))
                self.assertEqual(digest(json.dumps(untimed(a[2]), sort_keys=True)), PINS[(when, "json")])
                self.assertEqual(digest(untimed_out(a[1])), PINS[(when, "out")])

    def test_writes_only_in_temp_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = set(Path.cwd().iterdir())
            run(["--place-when", "always"], env={"GAMELAB_WORK_DIR": tmp})
            self.assertEqual(set(Path.cwd().iterdir()), before)


# OPT-31 step 1: worlds that must not change (pinned before that step, `--seed-from none`): no pet, and two pets.
UNCHANGED_PINS = {
    ("none", "always"): ("e6576c5b9e4680a9", "2a3146bfe94bdffd"),
    ("none", "needed"): ("28ab227ed8715fc1", "41a2ea5b54c29f9c"),
    ("two", "always"): ("ed8260522a4a2547", "e329968d1c7dda21"),
    ("two", "needed"): ("c67ffa58cfe9c9a4", "12ac6cefc18d4819"),
}


class MainUnchangedWorlds(unittest.TestCase):
    def test_none_and_two_pet_worlds_unchanged(self):
        fns = {"none": lambda lua, heroes, rule, subs=(): (), "two": lambda lua, heroes, rule, subs=(): (9001, 9002)}
        for world, fn in fns.items():
            for when in ("always", "needed"):
                with self.subTest(world=world, when=when):
                    rc, text, doc = run(["--place-when", when, "--seed-from", "none"], patches=[(lineup, "team_pets", fn)])
                    self.assertEqual(rc, 0)
                    placed = doc["stages"]["1"]["placed"]
                    self.assertTrue(placed)
                    for p in placed:
                        if world == "none":
                            self.assertEqual(p["pets"], [])
                            self.assertEqual(len(p["slots"]), 5)
                        else:
                            self.assertEqual(len(p["pets"]), 2)
                            self.assertEqual(len(set(p["slots"])), 7)
                    want_json, want_out = UNCHANGED_PINS[(world, when)]
                    self.assertEqual(digest(json.dumps(untimed(doc), sort_keys=True)), want_json)
                    self.assertEqual(digest(untimed_out(text)), want_out)


class MainFewestGuard(unittest.TestCase):
    def test_two_pets_everywhere_reproduces_opt29_pins(self):  # OPT-31 step 2
        patches = [(lineup, "fewest_pets", lambda lua, teams, rows, tpl: {s: 2 for s in rows}),
                   (lineup, "open_squares", lambda to_place, pets_of, free_all, pet_start=():
                    {(p[0], tuple(p[3])): free_all[p[0]] for p in to_place if not pets_of[(p[0], tuple(p[3]))]})]
        for when in ("always", "needed"):
            with self.subTest(when=when):
                rc, text, doc = run(["--place-when", when], patches=patches)
                self.assertEqual(rc, 0)
                self.assertEqual(digest(json.dumps(untimed(doc), sort_keys=True)), OPT29_PINS[(when, "json")])
                self.assertEqual(digest(untimed_out(text)), OPT29_PINS[(when, "out")])
                rc, text, doc = run(["--place-when", when, "--seed-from", "none"], patches=patches)
                self.assertEqual(digest(json.dumps(untimed(doc), sort_keys=True)), OPT29_PINS[(when, "json")])
                self.assertEqual(digest(untimed_out(text)), OPT29_NONE_OUT[when])


# ---- OPT-26 step 6: --seed-from records ----
WIN = [["hero", 6, 1, None], ["hero", 1, 8, None], ["hero", 2, 10, None], ["hero", 3, 4, None],
       ["hero", 4, 5, None], ["pet", 9001, 7, None]]  # hero 6 on square 1: the fake battle's win
LOSE = [["hero", 1, 8, None], ["hero", 2, 10, None], ["hero", 3, 4, None], ["hero", 4, 5, None],
        ["hero", 5, 12, None], ["pet", 9001, 7, None]]
SEED = ["--seed-from", "records"]


def store(*forms, grp=1):
    """setup for `run`: one record per (id, units) of `forms` in group `grp`."""
    def make(folder):
        with records.open_store(folder) as st:
            for rid, units in forms:
                put_record(st.db, rid, grp, units)
            st.db.commit()
    return make


def placed_by_team(doc):
    return {tuple(p["team"]): p for p in doc["stages"]["1"]["placed"]}


def cost_battles(doc, site):
    return doc["inputs"]["cost"]["sites"].get(site, {}).get("battles", 0)


class MainRecords(unittest.TestCase):
    def test_none_ignores_store(self):
        boom = mock.Mock(side_effect=AssertionError("store read"))
        for when in ("always", "needed"):
            with self.subTest(when=when):
                rc, out, doc = run(["--place-when", when, "--seed-from", "none"], setup=store(("a", WIN)),
                                   patches=[(lineup_seeds, "load_formations", boom)])
                self.assertEqual(rc, 0)
                self.assertEqual(digest(json.dumps(untimed(doc), sort_keys=True)), PINS[(when, "json")])
                self.assertEqual(digest(untimed_out(out)), NONE_OUT[when])
                self.assertNotIn("record candidates", out)
                self.assertNotIn("records fetched", out)
        boom.assert_not_called()

    def test_no_store_and_other_group_equal_none(self):
        base = run(["--place-when", "always"])[2]
        for name, setup in (("no store", None), ("other group", store(("a", WIN), grp=9))):
            with self.subTest(name):
                rc, out, doc = run(["--place-when", "always", *SEED], setup=setup)
                self.assertEqual(rc, 0)
                self.assertEqual(norm_doc(doc), norm_doc(base))
                self.assertIn("records: no formation of these stages' groups in the history store", out)
        with tempfile.TemporaryDirectory() as tmp:  # nothing created without a store
            run(["--place-when", "always", *SEED], env={"GAMELAB_HISTORY_DIR": str(Path(tmp) / "h")})
            self.assertFalse((Path(tmp) / "h").exists())

    def test_always_winning_formation(self):
        base = run(["--place-when", "always"])[2]
        rc, out, doc = run(["--place-when", "always", *SEED], setup=store(("a", WIN)))
        self.assertEqual(rc, 0)
        st = doc["stages"]["1"]
        team = [1, 2, 3, 4, 6]
        self.assertEqual(sum(r["team"] == team for r in st["ranking"]), 1)
        mine = [p for p in st["placed"] if p["team"] == team]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["wins"], 3)
        self.assertEqual(mine[0]["order"], [6, 1, 2, 3, 4])
        got = placed_by_team(doc)
        for t, p in placed_by_team(base).items():
            self.assertGreaterEqual((got[t]["wins"], got[t]["damage"]), (p["wins"], p["damage"]))
        self.assertEqual(len(st["artifacts"]), len(st["placed"]))
        self.assertEqual({tuple(a["order"]) for a in st["artifacts"]}, {tuple(p["order"]) for p in st["placed"]})
        b = {tuple(r["team"]): r for r in base["stages"]["1"]["ranking"]}
        for r in st["ranking"]:
            if tuple(r["team"]) in b:
                self.assertEqual(r, b[tuple(r["team"])])
        self.assertEqual(st["records"]["candidates"], 1)
        self.assertIn("records, stage 1: 1 formations", out)

    def test_needed_winning_formation_skips_search(self):
        rc, out, doc = run(["--place-when", "needed", *SEED], setup=store(("a", WIN)))
        self.assertEqual(rc, 0)
        st = doc["stages"]["1"]
        self.assertTrue(st["place_skipped"])
        self.assertEqual(cost_battles(doc, "screen"), 0)
        self.assertEqual(cost_battles(doc, "search"), 0)
        self.assertIn("stage 1 placement: skipped, a record candidate wins every seed", out)
        self.assertEqual([p["team"] for p in st["placed"]], [[1, 2, 3, 4, 6]])
        self.assertEqual(st["placed"][0]["wins"], 3)

    def test_needed_losing_formation_equals_none(self):
        base = run(["--place-when", "needed"])[2]
        rc, _, doc = run(["--place-when", "needed", *SEED], setup=store(("a", LOSE)))
        self.assertEqual(rc, 0)
        self.assertFalse(doc["stages"]["1"]["place_skipped"])
        self.assertEqual(doc["stages"]["1"]["placed"], base["stages"]["1"]["placed"])
        self.assertEqual(doc["stages"]["1"]["records"]["lost"], 1)

    def test_owned_hero_outside_pool_with_sub_and_pet(self):
        units = [["hero", 6, 1, None], ["hero", 7, 8, None], ["hero", 1, 10, None], ["hero", 2, 4, None],
                 ["hero", 3, 5, None], ["sub", 5007, 6, 7], ["pet", 9001, 7, None]]
        with mock.patch.dict(SUBS, {7: 5007}):
            rc, _, doc = run(["--place-when", "always", *SEED], setup=store(("a", units)))
        self.assertEqual(rc, 0)
        mine = placed_by_team(doc)[(1, 2, 3, 6, 7)]
        self.assertEqual(mine["order"], [6, 7, 1, 2, 3])
        self.assertEqual(len(mine["slots"]), 7)
        self.assertEqual(mine["slots"][0], 1)
        self.assertEqual(len(mine["pets"]), 1)

    def test_winners_of_the_document(self):
        from tools import stage_pngs
        _, _, doc = run(["--place-when", "always", *SEED], setup=store(("a", WIN)))
        st = doc["stages"]["1"]
        w = [x for x in stage_pngs.winners(st) if x["team"] == [1, 2, 3, 4, 6]]
        self.assertEqual(len(w), 1)
        p = placed_by_team(doc)[(1, 2, 3, 4, 6)]
        self.assertEqual(w[0]["order"], [6, 1, 2, 3, 4])
        self.assertEqual(w[0]["slots"], p["slots"])
        self.assertEqual(len(w[0]["slots"]), 6)

    def test_seed_max_zero(self):
        rc, _, doc = run(["--place-when", "always", *SEED, "--seed-max", "0"], setup=store(("a", WIN)))
        self.assertEqual(rc, 0)
        self.assertEqual(doc["stages"]["1"]["records"]["searched"], 0)
        self.assertEqual(cost_battles(doc, "record-search"), 0)
        self.assertEqual(placed_by_team(doc)[(1, 2, 3, 4, 6)]["wins"], 3)

    def test_store_inside_repository_exits_before_battle(self):
        inside = REPO_ROOT / "never-created-history"
        calls = mock.Mock()
        with self.assertRaises(SystemExit) as cm:
            run(SEED, env={"GAMELAB_HISTORY_DIR": str(inside)}, patches=[(host, "run", calls)])
        self.assertNotEqual(cm.exception.code, 0)
        calls.assert_not_called()
        self.assertFalse(inside.exists())

    def test_two_runs_equal(self):
        a = run(["--place-when", "always", *SEED], setup=store(("a", WIN), ("b", LOSE)))
        b = run(["--place-when", "always", *SEED], setup=store(("a", WIN), ("b", LOSE)))
        self.assertEqual(norm_doc(a[2]), norm_doc(b[2]))
        self.assertEqual(norm_out(a[1]), norm_out(b[1]))

    def test_inputs_records_is_seed_key(self):
        from tools import stage_pngs
        _, _, doc = run(["--place-when", "always", *SEED], setup=store(("a", WIN), ("b", LOSE)))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "history"
            store(("a", WIN), ("b", LOSE))(folder)
            forms = lineup_seeds.load_formations({1}, folder)
        args = mock.Mock(seed_from="records", seed_max=3)
        self.assertIsNotNone(doc["inputs"]["records"])
        self.assertEqual(doc["inputs"]["records"], stage_pngs.seed_key(args, 1, forms))

    def test_search_squares_by_pets(self):
        """Every record candidate searches all 13 squares, with or without pets (OPT-29); the template here has pet
        start square 7."""
        seen = []
        real = lineup.search_rounds

        def spy(ex, starts, progress, site=None, first=False):
            seen.extend((site, st[3], st[5]) for st in starts)
            return real(ex, starts, progress, site, first)
        real_pets = lineup.team_pets
        nopet = lambda lua, heroes, rule, subs=(): () if 5 in heroes else real_pets(lua, heroes, rule, subs)
        rc, _, doc = run(["--place-when", "always", *SEED], setup=store(("a", WIN), ("b", LOSE)),
                         patches=[(lineup, "search_rounds", spy), (lineup, "team_pets", nopet)])
        self.assertEqual(rc, 0)
        rec = {order: fr for site, order, fr in seen if site == "record-search"}
        self.assertEqual(set(rec), {(6, 1, 2, 3, 4), (1, 2, 3, 4, 5)})
        self.assertIn(7, rec[(6, 1, 2, 3, 4)])  # with a pet: every square
        self.assertIn(7, rec[(1, 2, 3, 4, 5)])  # without: the pet start square too
        self.assertEqual(len(rec[(6, 1, 2, 3, 4)]), 13)
        self.assertEqual(len(rec[(1, 2, 3, 4, 5)]), 13)


# ---- OPT-29 step 2: a team with no camp pet searches every square ----
LINE = "pet start squares: "


class MainOpenSquares(unittest.TestCase):
    """Teams containing hero 1 have no camp pet in this fake world; the template's pet start squares are 7 and 13."""

    def go(self, extra=(), nopet_if=lambda heroes: 1 in heroes):
        seen = []
        real, real_pets = lineup.search_rounds, lineup.team_pets

        def spy(ex, starts, progress, site=None, first=False):
            seen.extend((site, st[3], len(st[5])) for st in starts)
            return real(ex, starts, progress, site, first)
        pets = lambda lua, heroes, rule, subs=(): () if nopet_if(heroes) else real_pets(lua, heroes, rule, subs)
        out = run(["--place-when", "always", *extra], patches=[(lineup, "search_rounds", spy), (lineup, "team_pets", pets)])
        return out, seen

    def test_mixed_teams(self):
        (rc, text, doc), seen = self.go()
        self.assertEqual(rc, 0)
        starts = {order: n for site, order, n in seen if site is None}
        self.assertEqual(starts[(1, 3, 4, 5, 6)], 13)
        self.assertEqual(starts[(2, 3, 4, 5, 6)], 12)  # OPT-31: a pet of one unit leaves a start square
        placed = placed_by_team(doc)
        free = placed[(1, 3, 4, 5, 6)]
        self.assertEqual(free["pets"], [])
        self.assertEqual(len(free["slots"]), 5)
        self.assertTrue(set(free["slots"]) & set(make_team()["pet_start"]))  # best squares include a pet start square
        one = placed[(2, 3, 4, 5, 6)]
        self.assertNotEqual(one["pets"], [])
        self.assertEqual(len(set(one["slots"])), 6)
        self.assertEqual(sum(l.startswith(LINE) for l in text.splitlines()), 2)
        self.assertEqual(sum(l == LINE + "1 of 2 placed teams have no camp pet; their heroes were placed over every"
                             " square of the stage" for l in text.splitlines()), 1)
        self.assertEqual(sum(l == LINE + "1 of 2 placed teams have a camp pet of one unit; their heroes were also"
                             " placed over the start square it leaves empty" for l in text.splitlines()), 1)

    def test_all_petless_pet_search_off(self):
        (rc, text, _), seen = self.go(["--pet-search", "off"], lambda heroes: True)
        self.assertEqual(rc, 0)
        self.assertEqual({n for site, _, n in seen if site is None}, {13})
        self.assertIn(LINE + "2 of 2 placed", text)

    def test_all_with_two_unit_pets_no_line(self):
        two = lambda lua, heroes, rule, subs=(): (9001, 9002)
        seen = []
        real = lineup.search_rounds

        def spy(ex, starts, progress, site=None, first=False):
            seen.extend((site, len(st[5])) for st in starts)
            return real(ex, starts, progress, site, first)
        rc, text, _ = run(["--place-when", "always"], patches=[(lineup, "search_rounds", spy), (lineup, "team_pets", two)])
        self.assertEqual({n for site, n in seen if site is None}, {11})
        self.assertNotIn(LINE, text)

    def test_all_with_one_unit_pets(self):
        (rc, text, _), seen = self.go(nopet_if=lambda heroes: False)
        self.assertEqual({n for site, _, n in seen if site is None}, {12})
        self.assertIn(LINE + "2 of 2 placed teams have a camp pet of one unit; their heroes were also placed over the"
                      " start square it leaves empty", text)
        self.assertNotIn("have no camp pet", text)

    def test_one_unit_pet_search_off_keeps_pet_on_first_start(self):
        (rc, text, doc), _ = self.go(["--pet-search", "off"], lambda heroes: False)
        self.assertEqual(rc, 0)
        for p in doc["stages"]["1"]["placed"]:
            self.assertEqual(len(set(p["slots"])), 6)
            self.assertEqual(p["slots"][-1], make_team()["pet_start"][0])

    def test_all_and_swap_make_no_new_call_and_no_line(self):
        for mode in ("all", "swap"):
            with self.subTest(mode=mode):
                calls = []

                def spy(task):
                    calls.append(task)
                    return lineup._team_pets(task[1], task[0])
                rc, text, doc = run(["--place-when", "always", "--place-search", mode],
                                    patches=[(lineup, "_pets_of", spy)])
                # no batch before the placement: one after it for the 2 placed teams, one for the ranking rows (WEB-14)
                ranked = len(doc["stages"]["1"]["ranking"])
                again = sum(p["order"] == p["team"] for p in doc["stages"]["1"]["placed"])  # asked once
                self.assertEqual((len(calls), ranked), (2 + ranked - again, 6))
                self.assertNotIn(LINE, text)

    def test_needed_skipped_stage_no_call_no_line(self):
        calls = []
        real = lineup._pets_of
        win = lambda lua, msg, ults=None: {"result": 1, "damage": 1, "battleSecs": 1}
        rc, text, doc = run(["--place-when", "needed"], patches=[(host, "run", win), (lineup, "_pets_of", lambda t: calls.append(t) or real(t))])
        self.assertTrue(doc["stages"]["1"]["place_skipped"])
        self.assertEqual(calls, [(2, tuple(r["team"])) for r in doc["stages"]["1"]["ranking"]])  # WEB-14: the rows' pets
        self.assertNotIn(LINE, text)

    def test_two_runs_equal(self):
        a, b = self.go()[0], self.go()[0]
        self.assertEqual(norm_doc(a[2]), norm_doc(b[2]))
        self.assertEqual(norm_out(a[1]), norm_out(b[1]))


# ---- OPT-65 step 1.3: the time key through tools.lineup.main ----
FASTEST = re.compile(r"^stage 1 fastest win: (\d+\.\d) s a battle; the team with the most damage wins in (\d+\.\d) s$")


class PicklePool(FakePool):
    """`FakePool` whose tasks and results cross a pickle, as they do between the processes of the real pool."""
    def map(self, fn, tasks, chunksize=1):
        return [pickle.loads(pickle.dumps(fn(pickle.loads(pickle.dumps(t))))) for t in tasks]


class MainKey(unittest.TestCase):
    SLOW_DAMAGE = staticmethod(lambda heroes, damage: 30000 + 125 * damage)  # the more damage, the slower

    def test_win_run_names_the_key_and_every_scored_row_has_ms(self):
        each = 41100

        def with_6(lua, msg, ults=None):  # a team wins every seed with hero 6 and none without
            out = fake_run(lua, msg, ults)
            ids = [u["unitKey"]["player"]["hid"] for u in msg["input"]["rounds"][0]["self"]["slotUnits"]
                   if "player" in u["unitKey"]]
            return {**out, "result": 1 if 6 in ids else 2}
        rc, text, doc = run(["--place-when", "always"],
                            patches=[(host, "run", timed(lambda heroes, damage: each, with_6))])
        self.assertEqual(rc, 0)
        self.assertEqual(doc["inputs"]["key"], "time")
        st = doc["stages"]["1"]
        self.assertTrue(st["placed"] and st["artifacts"] and any(p["pet_search"] for p in st["placed"]))
        rows = list(scored_rows(doc))
        self.assertEqual({row["ms"] for row in rows}, {each * row["wins"] for row in rows})
        for row in rows:  # only the won seeds count: a row that won nothing has `ms` 0, though its battles took time
            self.assertEqual(row["ms"], each * row["wins"], row)
        self.assertEqual({row["wins"] for row in rows}, {0, 3})
        placed = [x for x in text.splitlines() if x.startswith("  placed (")]
        self.assertTrue(placed)
        for x in placed:
            self.assertRegex(x, r": 3 of 3 wins, damage [\d,.]+B, 41\.1 s \(pool order 3, [\d,.]+B, 41\.1 s\): \[")
        self.assertRegex(text, r"(?m)^  0 of 3 wins, damage [\d,.]+B: \[1, 2, 3, 4, 5\]$")
        self.assertRegex(text, r"(?m)^    pet squares: .*, score 3 of 3 wins, [\d,.]+B, 41\.1 s; final 3 of 3 wins,"
                               r" [\d,.]+B, 41\.1 s from ")
        self.assertRegex(text, r"(?m)^  artifact for .* \(template's: 3 of 3 wins, [\d,.]+B, 41\.1 s\): best .* 3 of 3"
                               r" wins, [\d,.]+B, 41\.1 s$")
        self.assertNotIn(", 0.0 s", text)  # a score without a win prints no seconds

    def test_equal_wins_rank_by_time_and_the_fastest_line_says_what_changed(self):
        rc, text, doc = run(["--place-when", "needed"], patches=[(host, "run", timed(self.SLOW_DAMAGE, win_run))])
        self.assertEqual(rc, 0)
        st = doc["stages"]["1"]
        ranking = st["ranking"]
        self.assertEqual({r["wins"] for r in ranking}, {3})
        self.assertEqual([r["ms"] for r in ranking], sorted(r["ms"] for r in ranking))  # the faster first,
        self.assertEqual(ranking[0]["damage"], min(r["damage"] for r in ranking))       # though it has the least damage
        self.assertLess(ranking[0]["damage"], ranking[-1]["damage"])
        # `needed`: the best team wins every seed, whatever its time, so nothing is placed
        self.assertTrue(st["place_skipped"])
        self.assertEqual(st["placed"], [])
        lines = [FASTEST.match(x) for x in text.splitlines() if "fastest win" in x]
        self.assertEqual(len(lines), 1)
        fast, most = (float(g) for g in lines[0].groups())
        self.assertLess(fast, most)
        self.assertEqual((fast, most), (round(ranking[0]["ms"] / 3000, 1), round(ranking[-1]["ms"] / 3000, 1)))
        self.assertIn(f", {ranking[0]['ms'] / 3000:.1f} s: {ranking[0]['team']}", text)

    def test_no_fastest_line_with_fewer_than_two_teams_that_win_every_seed(self):
        _, text, doc = run(["--place-when", "always"], patches=[(host, "run", timed(self.SLOW_DAMAGE))])
        rows = doc["stages"]["1"]["ranking"] + doc["stages"]["1"]["placed"]
        self.assertLess(len({tuple(r["team"]) for r in rows if r["wins"] == 3}), 2)
        self.assertNotIn("fastest win", text)

    def test_placed_row_is_never_slower_than_its_ranking_row_at_equal_wins(self):
        for mode in ("squares", "all", "swap"):
            with self.subTest(mode=mode):
                rc, text, doc = run(["--place-when", "always", "--place-search", mode],
                                    patches=[(host, "run", timed(self.SLOW_DAMAGE, win_run)),
                                             (lineup, "ProcessPoolExecutor", PicklePool)])
                self.assertEqual(rc, 0)
                st = doc["stages"]["1"]
                ranked = {tuple(r["team"]): r for r in st["ranking"]}
                self.assertEqual(len(st["placed"]), 2)
                for p in st["placed"]:
                    before = ranked[tuple(p["team"])]
                    self.assertEqual((p["wins"], before["wins"]), (3, 3))
                    self.assertLessEqual(p["ms"], before["ms"])
                self.assertTrue(any(p["ms"] < ranked[tuple(p["team"])]["ms"] for p in st["placed"]))
                self.assertEqual(len([x for x in text.splitlines() if FASTEST.match(x)]), 1)

    def test_all_and_swap_are_the_runs_before_the_key_when_no_battle_takes_time(self):
        for mode in ("all", "swap"):
            with self.subTest(mode=mode):
                rc, text, doc = run(["--place-when", "always", "--place-search", mode],
                                    patches=[(lineup, "ProcessPoolExecutor", PicklePool)])
                self.assertEqual(rc, 0)
                want_json, want_out = BEFORE_KEY[("win", mode)]
                self.assertEqual(digest(json.dumps(untimed(doc), sort_keys=True)), want_json)
                self.assertEqual(digest(untimed_out(text)), want_out)
                self.assertTrue(doc["stages"]["1"]["placed"])

    def test_damage_run_is_the_run_before_the_key_whatever_the_battles_take(self):
        worlds = (fake_run, timed(self.SLOW_DAMAGE), timed(lambda heroes, damage: 90000 - 125 * (damage % 97)))
        for mode in ("squares", "none", "all", "swap"):
            argv = ["--score", "damage", "--place-when", "always"]
            argv += ["--seed-from", "none"] if mode == "none" else [] if mode == "squares" else ["--place-search", mode]
            for i, world in enumerate(worlds):
                with self.subTest(mode=mode, world=i):
                    rc, text, doc = run(argv, patches=[(host, "run", world), (lineup, "ProcessPoolExecutor", PicklePool)])
                    self.assertEqual(rc, 0)
                    self.assertNotIn("key", doc["inputs"])
                    self.assertEqual(doc["inputs"]["score"], "damage")
                    self.assertEqual([row for row in scored_rows(doc) if "ms" in row], [])
                    self.assertNotIn('"ms"', json.dumps(doc["stages"]))
                    want_json, want_out = BEFORE_KEY[("damage", mode)]
                    self.assertEqual(digest(json.dumps(norm_doc(doc), sort_keys=True)), want_json)
                    self.assertEqual(digest(norm_out(text)), want_out)
                    self.assertNotIn("fastest win", text)

    def test_plan_prints_what_it_printed(self):
        played = mock.Mock(side_effect=AssertionError("a battle was played"))
        for name, argv in (("needed", ["--place-when", "needed"]), ("always", ["--place-when", "always"]),
                           ("damage", ["--score", "damage"])):
            with self.subTest(name):
                rc, text, doc = run([*argv, "--plan"], patches=[(host, "run", played)])
                self.assertEqual((rc, doc), (0, None))
                self.assertEqual(digest(norm_out(text)), PLAN_OUT[name])
        played.assert_not_called()

    def test_the_document_names_the_engine_when_it_is_not_the_stock_one(self):
        with mock.patch("gamelab.luajit.stamp", return_value={"engine": "luajit x"}):
            self.assertEqual(run()[2]["inputs"]["engine"], "luajit x")
        self.assertNotIn("engine", run()[2]["inputs"])

    def test_a_team_flip_gets_five_values_a_battle_and_its_document_has_no_key(self):
        # `--team --flip` ranks nothing by time: tools.what_if plays through `_play_hero` and writes its own rows
        from tools import what_if
        got = []

        def flip(ex, play_hero, stage, group, rule, team, slots, seeds, roster, rules, ctx, down=False):
            res = list(ex.map(play_hero, [(None, None, (stage, group, rule, team, seed, None, slots)) for seed in seeds]))
            got.extend(res)
            return (sum(r[3] == 1 for r in res), sum(r[4] for r in res)), [], len(res)
        patches = [(what_if, "load_rules", lambda lua, t: {}), (what_if, "flip", flip), (what_if, "print_flip", mock.Mock()),
                   (what_if, "account_context", lambda u: mock.Mock(floor=0, knight_ep=0, balances={})),
                   (host, "run", timed(lambda heroes, damage: 40000, win_run)),
                   (lineup, "ProcessPoolExecutor", PicklePool)]
        with mock.patch("gamelab.luajit.stamp", return_value={"engine": "luajit x"}):
            inputs = run(["--flip", "--team", "1,2,3,4,5"], patches=patches)[2]["inputs"]
            self.assertEqual((inputs["engine"], inputs["confirmed"]["battles"], inputs["confirmed"]["sampled"]), ("luajit x", len(got), 0))
        got.clear()
        rc, _, doc = run(["--flip", "--team", "1,2,3,4,5"], patches=patches)
        self.assertEqual(rc, 0)
        self.assertTrue(got)
        self.assertEqual({len(r) for r in got}, {5})  # `_play`'s (stage, team, seed, result, damage)
        self.assertEqual(set(doc), {"inputs", "flip"})
        self.assertNotIn("key", doc["inputs"])
        self.assertEqual(doc["flip"]["1"]["base"], {"wins": len(got), "damage": sum(r[4] for r in got)})


class SmallField(unittest.TestCase):
    """OPT-70: a field that lacks a square of the template. Made-up squares: heroes on 2, 3, 6, 7 and 11, the pet on 1;
    stage 1 (group 1) has 13 squares, stage 2 (group 9) the first 10."""
    SMALL = {q: xy for q, xy in CELLS.items() if q <= 10}

    class Lua(FakeLua):
        def eval(self, code):
            if "GetEmptySlotId" in code:  # (group, field, NPC squares, n) -> per wanted square: it, then the highest free
                return lambda g, f, npc, n: ";".join(
                    ",".join(map(str, [q, *(x for x in range(n, 0, -1) if x != q)])) for q in range(1, n + 1))
            return super().eval(code)

    class Spool:
        rows, blobs = [], {}

        def __init__(self, **_):
            pass

        def blob(self, kind, data):
            key = f"{kind} {hashlib.sha256(data).hexdigest()}"
            self.blobs[key] = data
            return key

        def battle(self, row):
            self.rows.append(row)

        def close(self):
            pass

    def play(self, stages, *argv, patches=(), fairies=None):
        """(rc, text, document, the battle rows) of a run over `stages`; the rows so far stay in `self.rows`. `fairies`
        replaces the template's artifacts."""
        acc = make_acc()
        if fairies is not None:
            acc["up"].fields[0].self["fairies"] = fairies
        units = [{"slotID": q, "unitKey": {"player": {"uid": UID, "hid": h}}} for q, h in zip((2, 3, 6, 7, 11), range(1, 6))]
        acc["up"].fields[0].self["slotUnits"] = units + [{"slotID": 1, "unitKey": {"campPet": {"tid": 9001}}}]
        spool = type("Spool", (self.Spool,), {"rows": [], "blobs": {}})
        self.rows = spool.rows
        more = [x for s_ in stages[1:] for x in ("--stage", str(s_))]
        rc, text, doc = run([*more, *argv], patches=[
            (lineup, "read_account", lambda *a, **k: acc), (host, "new_runtime", self.Lua),
            (lineup, "stage_rows", lambda ids, lua=None: {s_: ({1: 1, 2: 9}[s_], 2, 7, "t") for s_ in stages}),
            (lineup, "square_cells", lambda lua, s_: dict(self.SMALL if s_ == 2 else CELLS)),
            (lineup, "history_run", lambda *a, **k: mock.Mock(log={"x": 1})), (lineup, "history_finish", lambda run_: None),
            (lineup.history, "Spool", spool), *patches])
        self.blobs = spool.blobs
        return rc, text, doc, spool.rows

    def test_each_stage_of_a_run_is_fitted_on_its_own(self):
        """The small field of one stage changes no request, battle key or stored template of the other."""
        for argv in (["--place-when", "always"], ["--place-when", "always", "--place-search", "all"]):
            with self.subTest(argv=argv):
                rc, text, _, both = self.play((1, 2), *argv)
                self.assertEqual(rc, 0)
                self.assertIn("stage 2: template units moved to the 10 squares of the field: hero slot 11 -> 10", text)
                self.assertNotIn("stage 1: template units moved", text)
                alone = self.play((1,), *argv)[3]
                key = lambda rows: sorted((r["input_hash"], r["site"], r["team_blob"]) for r in rows if r["group"] == 1)
                self.assertTrue(alone)
                self.assertEqual(key(both), key(alone))

    def test_a_small_field_is_played_on_its_squares_and_stores_its_template(self):
        rc, text, doc, rows = self.play((2,), "--place-when", "always")
        self.assertEqual(rc, 0)
        self.assertRegex(text, r"squares, stage 2: 10 in the map design.*template's \[2, 3, 6, 7, 10\]")
        self.assertTrue(rows)
        self.assertTrue(all(1 <= u[2] <= 10 for r in rows for u in r["units"]))
        self.assertEqual([u[2] for u in rows[0]["units"]], [2, 3, 6, 7, 10, 1])
        self.assertEqual({tuple(json.loads(self.blobs[r["team_blob"]])["hero_slots"]) for r in rows}, {(2, 3, 6, 7, 10)})
        self.assertTrue(all(p["slots"] and max(p["slots"]) <= 10 for p in doc["stages"]["2"]["placed"]))

    # A team of the pool with a subordinate that has no square. Heroes 1 and 2 have one each, the pool is heroes 1-6 and
    # the small field has `n` squares. Every team has five heroes and a pet of one unit: with 7 squares, the 4 teams
    # with both do not fit.
    POOL = ("--extra", "0", "--place-when", "always")
    BOTH = [t for t in itertools.combinations(range(1, 7), 5) if {1, 2} <= set(t)]
    LINE = ("stage 2: 4 of 6 teams left out, no square for a subordinate; first: team [1, 2, 3, 4, 5]: no free square of"
            " 1-7 for the subordinate 102 on square ")

    def with_subs(self, n, stages, *argv, patches=(), subs=None):
        self.SMALL = {q: xy for q, xy in CELLS.items() if q <= n}
        with mock.patch.dict(SUBS, subs or {1: 101, 2: 102}):
            return self.play(stages, *self.POOL, *argv, patches=patches)

    @staticmethod
    def keys(rows, group):
        return sorted((r["input_hash"], r["site"], r["team_blob"]) for r in rows if r["group"] == group)

    def test_every_team_fits_is_the_run_before_teams_could_be_left_out(self):
        _, text, doc, rows = self.with_subs(10, (2,))
        self.assertNotIn("left out", text)
        self.assertNotIn("left_out", doc["stages"]["2"])
        self.assertEqual((digest(norm_out(text)), digest(json.dumps(norm_doc(doc), sort_keys=True)),
                          digest(json.dumps(self.keys(rows, 9)))), FITTED_BEFORE)

    def test_a_team_that_does_not_fit_is_left_out_and_the_run_goes_on(self):
        for search in ("squares", "all", "swap"):
            with self.subTest(search=search):
                rc, text, doc, rows = self.with_subs(7, (2,), "--place-search", search)
                self.assertEqual(rc, 0)
                self.assertEqual([x[:len(self.LINE)] for x in text.splitlines() if "left out" in x], [self.LINE])
                st = doc["stages"]["2"]
                self.assertEqual((st["left_out"]["teams"], st["left_out"]["of"]), (4, 6))
                self.assertTrue(st["left_out"]["reason"].startswith("team [1, 2, 3, 4, 5]: no free square"))
                self.assertEqual({tuple(x["team"]) for x in st["ranking"]}, {(1, 3, 4, 5, 6), (2, 3, 4, 5, 6)})
                self.assertEqual(len(st["placed"]), 2)
                heroes = {tuple(sorted(u[1] for u in r["units"] if u[1] in range(1, 7))) for r in rows}
                self.assertEqual(heroes, {(1, 3, 4, 5, 6), (2, 3, 4, 5, 6)})
                inp = doc["inputs"]
                n = 2 * inp["seeds"]  # phase 2 takes over the seeds of phase 1; the plan counts the teams that are played
                self.assertEqual(cost_battles(doc, "team"), n)
                self.assertRegex(text, rf"team +{n}\b")
                self.assertRegex(text, r"(?m)^6 teams x 1 stages, 2 of 6 played; ")

    def test_a_team_leaves_the_squares_it_does_not_use_to_its_subordinates(self):
        """8 squares, heroes 1 and 2 with a subordinate each: 8 units with a pet of one, 7 without a pet, 9 with two."""
        pets = lambda *tids: [(lineup, "team_pets", lambda lua, heroes, rule, subs=(): tids)]
        for what, n, argv, patches, left, of in (
                ("a one-unit pet", 8, (), pets(9001), 0, 6), ("no pet", 7, (), pets(), 0, 6),
                ("a two-unit pet", 8, (), pets(9001, 9002), 4, 6), ("a rule without pets", 7, (),
                                                                    [(lineup, "use_camp_pet", lambda lua, rule: False)], 0, 6),
                ("three heroes", 8, ("--size", "3"), pets(9001, 9002), 0, 20),
                ("three heroes, a one-unit pet", 7, ("--size", "3"), pets(9001), 0, 20)):
            for search in ("squares", "all", "swap"):
                with self.subTest(what=what, search=search):
                    rc, text, doc, rows = self.with_subs(n, (2,), "--top", "20", "--place-search", search, *argv,
                                                         patches=patches)
                    st = doc["stages"]["2"]
                    self.assertEqual((rc, st.get("left_out", {}).get("teams", 0)), (0, left))
                    self.assertEqual(len(st["ranking"]), of - left)
                    self.assertEqual("left out" in text, bool(left))
                    self.check_starts(doc, rows, {2: 9})
                    for b in rows:
                        squares = [u[2] for u in b["units"]]
                        self.assertEqual(len(set(squares)), len(squares))
                        self.assertLessEqual(set(squares), set(range(1, n + 1)))
                        self.assertIsNone(b["error"])

    def test_no_team_fits_ends_before_any_battle(self):
        for stages in ((2,), (1, 2)):
            with self.subTest(stages=stages), self.assertRaises(lineup.NoTeamFits) as e:
                self.with_subs(7, stages, subs={h: 100 + h for h in range(1, 7)})
            self.assertRegex(str(e.exception.code), r"^stage 2: none of the 6 teams fits the field; team \[1, 2, 3, 4, 5\]:"
                                                    r" no free square of 1-7 for the subordinate 102 on square \d+$")
            self.assertEqual(self.rows, [])

    def test_the_only_team_asked_for_does_not_fit(self):
        from tools import what_if
        patches = [(what_if, "load_rules", lambda lua, t: {}),
                   (what_if, "account_context", lambda u: mock.Mock(floor=0, knight_ep=0, balances={}))]
        with self.assertRaises(SystemExit) as e:
            self.with_subs(7, (2,), "--flip", "--team", "1,2,3,4,5", patches=patches)
        self.assertRegex(str(e.exception.code), r"^stage 2, team \[1, 2, 3, 4, 5\]: no free square of 1-7 for the"
                                                r" subordinate 102 on square \d+$")
        self.assertEqual(self.rows, [])

    def test_a_team_that_fits_on_one_stage_only_is_ranked_there(self):
        _, text, doc, rows = self.with_subs(7, (1, 2))
        self.assertEqual([x[:len(self.LINE)] for x in text.splitlines() if "left out" in x], [self.LINE])
        one, two = doc["stages"]["1"], doc["stages"]["2"]
        self.assertNotIn("left_out", one)
        self.assertRegex(text, r"(?m)^6 teams x 2 stages, 8 of 12 played; ")
        self.assertEqual(two["left_out"]["teams"], 4)
        self.assertEqual({tuple(x["team"]) for x in one["ranking"]}, set(itertools.combinations(range(1, 7), 5)))
        self.assertFalse({tuple(x["team"]) for x in two["ranking"]} & set(self.BOTH))
        n = 8 * doc["inputs"]["seeds"]
        self.assertEqual(cost_battles(doc, "team"), n)
        self.assertRegex(text, rf"team +{n}\b")
        for stage, group in ((1, 1), (2, 9)):  # each stage is the stage of a run of its own
            _, _, alone, own = self.with_subs(7, (stage,))
            self.assertEqual(alone["stages"][str(stage)], doc["stages"][str(stage)])
            self.assertEqual(self.keys(own, group), self.keys(rows, group))

    # ---- a ranking row says on which squares and with which pets its team was played
    def check_starts(self, doc, rows, groups):
        """Every ranking row of `doc` equals the units of its team's battles of the first phases (site `team`)."""
        n = 0
        for stage, group in groups.items():
            st = doc["stages"][str(stage)]
            for r in st["ranking"]:
                played = {json.dumps(b["units"]) for b in rows if b["group"] == group and b["site"] == "team"
                          and b["heroes"] == r["team"]}
                self.assertEqual(len(played), 1)
                units = json.loads(played.pop())
                self.assertEqual(r["slots"], [q for _, _, q in units])
                self.assertEqual([(p["tid"], p["slot"]) for p in r["pets"]], [(t, q) for k, t, q in units if k == "pet"])
                self.assertEqual([p["row"] for p in r["pets"]],
                                 [lineup.row_of({int(q): xy for q, xy in st["start"]["cells"].items()}, p["slot"])
                                  for p in r["pets"]])
                n += 1
        self.assertTrue(n)
        return n

    def test_a_ranking_row_has_the_squares_and_pets_its_team_was_played_with(self):
        pets = lambda *tids: (lineup, "team_pets", lambda lua, heroes, rule, subs=(): tids)
        for what, subs, patches, n_pets in (
                ("no pet", {}, [pets()], 0), ("a one-unit pet", {}, [pets(9001)], 1),
                ("a two-unit pet", {}, [pets(9001, 9002)], 2),
                ("a rule without pets", {}, [(lineup, "use_camp_pet", lambda lua, rule: False)], 0),
                ("a hero with two second units", {3: "103,104"}, [pets(9001)], 1)):
            for argv in ((), ("--place", "0"), ("--place-search", "all"), ("--place-when", "needed")):
                with self.subTest(what=what, argv=argv), mock.patch.dict(SUBS, subs):
                    _, _, doc, rows = self.play((1, 2), "--place-when", "always", *argv, patches=patches)
                    self.check_starts(doc, rows, {1: 1, 2: 9})  # stage 2 has a template of its own
                    for st in doc["stages"].values():
                        for r in st["ranking"]:
                            self.assertEqual(len(r["pets"]), n_pets)
                            self.assertEqual(len(r["slots"]), 5 + 2 * (3 in r["team"]) * bool(subs) + n_pets)

    def test_a_stage_has_the_artifact_and_the_cells_of_its_start(self):
        _, _, doc, _ = self.play((1, 2), "--place", "0")
        one, two = (doc["stages"][s_]["start"] for s_ in "12")
        self.assertEqual({int(q): tuple(xy) for q, xy in one["cells"].items()}, dict(CELLS))
        self.assertEqual({int(q): tuple(xy) for q, xy in two["cells"].items()}, self.SMALL)
        level = {f.tid: f.level for f in make_data().self.players[0].fairies}.get(30)
        self.assertEqual((one["artifact"], two["artifact"]), ([30, level], [30, level]))
        for none in ([], [{"uid": UID, "fairyID": 0}]):
            with self.subTest(none=none):
                _, _, doc, rows = self.play((1,), "--place", "0", fairies=none)
                self.assertIsNone(doc["stages"]["1"]["start"]["artifact"])
                self.check_starts(doc, rows, {1: 1})

    def test_a_team_ranked_on_its_records_squares_gets_no_squares_and_the_list_is_not_saved(self):
        real, own = lineup_seeds.merge, []

        def merge(*a):
            free = {s_: [q for q in sq if q != 11] for s_, sq in a[11].items()}  # the template's square 11 is off the stage
            out = real(*a[:11], free, *a[12:])
            own.extend(t for i in out[2].values() for t in i.get("own_teams", ()))
            return out
        units = [["hero", 6, 1, None], ["hero", 7, 8, None], ["hero", 1, 10, None], ["hero", 2, 4, None],
                 ["hero", 3, 5, None], ["pet", 9001, 7, None]]
        for patches, want in (((), []), (((lineup_seeds, "merge", merge),), [(1, 2, 3, 6, 7)])):
            own.clear()
            _, _, doc = run(["--place-when", "always", *SEED], setup=store(("a", units)), patches=patches and [
                (lineup_seeds, "merge", merge), (lineup, "read_account", lambda *a, **k: self.on_eleven())])
            st = doc["stages"]["1"]
            self.assertEqual(own, want)
            without = [tuple(r["team"]) for r in st["ranking"] if "slots" not in r]
            self.assertEqual(without, want)
            self.assertEqual([tuple(r["team"]) for r in st["ranking"] if "pets" not in r], want)
            self.assertNotIn("own_teams", st["records"])
            self.assertEqual(st["records"].get("ranking_own"), 1 if want else None)
            self.assertIn((1, 2, 3, 6, 7), {tuple(r["team"]) for r in st["ranking"]})
            self.assertEqual(len(placed_by_team(doc)[(1, 2, 3, 6, 7)]["slots"]), 6)

    @staticmethod
    def on_eleven():
        acc = make_acc()
        acc["up"].fields[0].self["slotUnits"] = [
            {"slotID": q, "unitKey": {"player": {"uid": UID, "hid": h}}} for q, h in zip((2, 3, 6, 9, 11), range(1, 6))]
        return acc

    def test_a_template_without_room_ends_the_run_as_before(self):
        self.SMALL = {q: xy for q, xy in CELLS.items() if q <= 6}  # five heroes and two pet start squares
        with self.assertRaises(SystemExit) as e:
            self.play((1, 2))
        self.assertRegex(str(e.exception.code), r"^stage 2: no free square of 1-6 for the pet start square on square \d+$")
        self.assertEqual(self.rows, [])


if __name__ == "__main__":
    unittest.main()
