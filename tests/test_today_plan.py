"""OPT-75: `tools/today_plan.py`, which open target gets which run, and `tools.today plan`. Made-up rows, ids and logins."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gamelab.web import today as web_today
from tools import today, today_plan, today_sheet

DAY = 86400
NOW = 20000 * DAY + 36000  # 2024-10-04 10:00 UTC
D1, D2, D3 = "2024-10-04", "2024-10-05", "2024-10-06"
LOGIN = (20000 * DAY + 3600) * 1000
LATER = (LOGIN + 5000, None, LOGIN + 5000)  # another login
STATES = ("ready", "done", "sweep", "unfinished", "blocked", "stale", "missing", "unresolved")
FOLDER = "/made/up/afk-work/modes/state/fetch-20241004T010000Z"


def tower(date=D1, n=2, state="stale", stop=7, last=9, mode="legend-trial"):
    return {"mode": mode, "date": date, "tower": n, "unit": f"{mode.split('-')[0]}-{n}", "state": state,
            "floors": [[f, 100 + f] for f in range(5, last + 1)], "stop": None if stop is None else {"floor": stop}}


def dura(date=D1, n=4, **kw):
    return tower(date, n, mode="dura", **kw)


def realm(date=D1, state="stale", level=1, group=1, file="realm-a.json", following=None):
    team = {"file": file} if file else None
    row = {"mode": "dream-realm", "date": date, "group": group, "boss": group * 10 + level, "std_level": 700777, "level": level, "team": team,
           "now": state, "state": following if state == "ready" and following else state, "stop": None, "next": None}
    if following:
        row["next"] = {"boss": group * 10 + level + 1, "level": level + 1, "std_level": 700777, "state": following, "team": team}
    return row


OWN = ["{folders}", "--acct", "{acct}", "--date", "{date}", "{login}"]
FLOORS = [*OWN, "--tower", "{tower}", "--from-floor", "{from}", "--to-floor", "{to}"]
CLIMB = [*OWN, "--level", "{level}", "--teams", "{best}", "--out", "{out_root}/dream-realm-climb-{boss}-{std_level}-{name}.json"]


def recipe(id="lt", mode="legend-trial", argv=(), **kw):
    """One recipe; `argv` is what it has beside the target's own part, None takes a key away."""
    own = {"legend-trial": FLOORS, "dura": FLOORS, "dream-realm": CLIMB}.get(mode, OWN)
    made = {"id": id, "mode": mode, "when": ["stale", "missing", "unfinished"], "argv": ["tools.modes", str(mode or "canary"), *own, *argv],
            "decided": ["made-up words for a run", "2024-10-01"], "class": "must", "minutes": 30, "runs": 3, **kw}
    return {k: v for k, v in made.items() if v is not None or k == "mode"}


def check_recipe(id="chk", **kw):
    return recipe(id, None, **{"when": None, "argv": ["--quick"], "minutes": 5, **kw})


def conf(*recipes, **kw):
    return {"version": 2, "tree": "/t", "folders": ["cap-a", "cap-b"], "workers": 3, "login": None, "recipes": list(recipes), **kw}


def settings(**modes):
    """The three modes that the first planner knew, as recipes."""
    return conf(*(recipe(id, mode, args, **{"minutes": minutes, **modes.get(mode.replace("-", "_"), {})}) for id, mode, minutes, args in (
        ("lt", "legend-trial", 30, ["--carry", "--searches", "5"]), ("dura", "dura", 60, ["--extra", "4"]),
        ("dr", "dream-realm", 45, ["--search", "climb", "--budget", "100"]))), login="03:00")


def entry(target, name="d1004-lt-legend-2-f7-a1", outcome="done", before=("stale", 7), after=("unfinished", 8), login=LOGIN, **kw):
    return {"name": name, "target": target, "login_ms": login, "outcome": outcome, "before": list(before),
            "after": list(after) if after else None, **kw}


def plan(rows, conf_=None, ledger=(), now=NOW, login=(LOGIN, None, LOGIN), **kw):
    return today_plan.plan(rows, settings() if conf_ is None else conf_, list(ledger), now, "one", login, "/out/one", **kw)


def names(doc):
    return [r["name"] for r in doc["runs"]]


def why(doc):
    return {x["target"]: x["why"] for x in doc["not_run"]}


def option(run, name):
    return run["argv"][run["argv"].index(name) + 1]


class PlanTest(unittest.TestCase):
    T2, R1 = f"{D1}/legend-trial/legend-2", f"{D1}/dream-realm/L1"

    def test_no_rows(self):
        doc = plan([])
        self.assertEqual((doc["runs"], doc["targets"], today_plan.lines(doc)), ([], [], ["runs: 0 planned; open targets without a recipe: 0"]))

    def test_each_state(self):
        for state in STATES:
            row = tower(state=state)
            if state == "unresolved":
                row = {"mode": "legend-trial", "date": D1, "why": "no panel", "state": state, "stop": None}
            doc = plan([row])
            self.assertEqual(len(doc["runs"]), state in ("stale", "missing", "unfinished"), state)
            self.assertEqual(len(doc["not_run"]), state in ("blocked", "unresolved"), state)
            self.assertEqual([t["state"] for t in doc["targets"]], [state])
        rows = [tower(n=n, state=s) for n, s in enumerate(STATES)]
        ready, count, parts = web_today.tally(rows)
        self.assertEqual((count, ready + sum(map(len, parts.values()))), (8, 8))
        self.assertEqual(plan([{**tower(), "state": None}])["targets"], [])  # a closed mode is no target

    def test_only_two_days(self):
        doc = plan([tower(state="ready"), tower(D2, 3, state="ready"), tower(D3, 4)])
        self.assertEqual((doc["runs"], [t["day"] for t in doc["targets"]]), ([], ["today", "tomorrow"]))

    def test_what_closes_tonight_goes_first(self):
        have = settings(legend_trial={"minutes": 5}, dura={"minutes": 90})
        rows = [tower(n=2), tower(n=3), dura(n=4), realm(group=1), tower(D2, 2), dura(D2, 5), realm(D2, group=2)]
        doc = plan(rows, have)
        self.assertEqual([r["target"].split("/", 1)[1] for r in doc["runs"]],
                         ["legend-trial/legend-3", "dream-realm/L1", "dura/dura-4", "legend-trial/legend-2"])  # 3 is not there tomorrow, 2 is
        self.assertEqual({k: v for k, v in why(doc).items()}, dict.fromkeys(
            [f"{D2}/legend-trial/legend-2", f"{D2}/dura/dura-5", f"{D2}/dream-realm/L1"], "today's targets go first"))
        done = [{**r, "state": "ready", **({"now": "ready"} if "now" in r else {})} if r["date"] == D1 else r for r in rows]
        self.assertEqual([r["target"][:10] for r in plan(done, have)["runs"]], [D2] * 3)
        self.assertEqual(len(plan(rows[:4], have)["runs"]), 4)  # a sheet of one day

    def test_tomorrow_comes_when_today_is_out_of_attempts(self):
        ledger = [entry(self.T2, f"d1004-lt-legend-2-f7-a{n}", before=("stale", n), after=("unfinished", n + 1)) for n in (1, 2, 3)]
        doc = plan([tower(state="unfinished", stop=4), tower(D2, 3)], ledger=ledger)
        self.assertEqual(why(doc), {self.T2: "3 of 3 runs used, stopped at floor 4"})
        self.assertEqual([r["target"][:10] for r in doc["runs"]], [D2])

    def test_a_further_run(self):
        row = tower(state="unfinished")
        for last, want in ((entry(self.T2), None), (entry(self.T2, after=None), None), (entry(self.T2, note="login not checked"), None),
                           (entry(self.T2, after=("stale", 7)), "the last run changed nothing"),
                           (entry(self.T2, outcome="failed"), "the last run failed"), (entry(self.T2, outcome="stopped"), "the last run was stopped")):
            doc = plan([row], ledger=[last])
            if want is None:
                self.assertEqual(names(doc), ["d1004-lt-legend-2-f7-a2"])
            else:
                self.assertIn(want, why(doc)[self.T2])
                self.assertEqual(names(plan([row], ledger=[{**last, "login_ms": LOGIN - 1}])), ["d1004-lt-legend-2-f7-a2"])  # a new login counts anew
        self.assertIn("0 of 0", why(plan([row], settings(legend_trial={"runs": 0})))[self.T2])

    def test_a_run_that_is_going_stays_the_first(self):
        for outcome in ("starting", "running"):
            doc = plan([tower(n=3), tower(n=2)], settings(legend_trial={"runs": 1}), [entry(self.T2, "the-name", outcome, after=None)])
            self.assertEqual(names(doc), ["the-name", "d1004-lt-legend-3-f7-a1"])
            for row, change in ((tower(state="blocked"), {}), (tower(), {"class": "long", "minutes": 1440})):
                doc = plan([row], settings(legend_trial=change), [entry(self.T2, "the-name", outcome, after=None)])
                self.assertEqual((names(doc), why(doc)), (["the-name"], {}))

    def test_legend_trial(self):
        first, second = plan([tower(n=2), tower(n=3, stop=9)])["runs"]
        self.assertEqual(first["argv"], ["tools.modes", "legend-trial", "cap-a", "cap-b", "--acct", "one", "--date", D1, "--tower", "2",
                                         "--from-floor", "7", "--to-floor", "9", "--carry", "--searches", "5"])
        self.assertEqual((option(second, "--from-floor"), option(second, "--to-floor")), ("9", "9"))
        self.assertEqual({k: first[k] for k in ("kind", "recipe", "variant", "decided", "minutes", "tree", "pc", "start")},
                         {"kind": "legend-trial", "recipe": "lt", "variant": "", "decided": ["made-up words for a run", "2024-10-01"], "minutes": 30,
                          "tree": "/t", "pc": "own", "start": []})
        self.assertEqual(option(plan([tower(stop=None, state="missing")])["runs"][0], "--from-floor"), "5")
        every = names(plan([tower(n=2), tower(n=3), dura(), realm(following="missing")]))
        self.assertEqual(len(set(every)), 5)
        for name in every:
            self.assertRegex(name, r"\A[a-z0-9][a-z0-9-]{2,40}\Z")

    def test_dream_realm(self):
        doc = plan([realm(following="missing")])
        self.assertEqual([r["target"] for r in doc["runs"]], [self.R1, f"{D1}/dream-realm/L2"])
        self.assertEqual([option(r, "--level") for r in doc["runs"]], ["1", "2"])
        outs = [option(r, "--out") for r in doc["runs"]]
        self.assertEqual(outs, ["/out/one/dream-realm-climb-11-700777-d1004-dr-l1-a1.json", "/out/one/dream-realm-climb-12-700777-d1004-dr-l2-a1.json"])
        self.assertEqual(option(doc["runs"][0], "--teams"), "/out/one/realm-a.json")
        self.assertEqual(names(plan([realm(state="ready", following="stale")])), ["d1004-dr-l2-a1"])
        again = plan([realm(state="unfinished")], ledger=[entry(self.R1, before=("stale", None), after=("unfinished", None))])["runs"][0]
        self.assertNotIn(option(again, "--out"), outs)
        for doc in (plan([realm(state="missing", file=None)]), plan([realm()], usable=lambda file: False)):  # pc.py needs a --teams FILE
            self.assertEqual(why(doc), {self.R1: "it has no usable saved team"})

    def test_the_login_folder(self):
        rows = [tower(), dura(), realm()]
        for run in plan(rows, login=(LOGIN, FOLDER, LOGIN))["runs"]:
            self.assertEqual((option(run, "--account-from"), run["argv"].count("--account-from")), (FOLDER, 1))
        doc = plan(rows, login=(LOGIN, None, LOGIN + 5))
        self.assertTrue(all("--account-from" not in r["argv"] for r in doc["runs"]))
        self.assertEqual((doc["login_ms"], doc["login_folder"], doc["newest_ms"]), (LOGIN, None, LOGIN + 5))

    def test_settings_that_do_not_cover_a_target(self):
        rows = [tower(), dura(), {**tower(mode="stellar-ascent"), "unit": "ascent-1-2"}]
        doc = today_plan.plan(rows, None, [], NOW, "one")
        self.assertEqual((doc["runs"], set(why(doc).values()), doc["without_recipe"]), ([], {"no settings"}, 3))
        doc = plan(rows, conf(recipe(decided=["too short", "2024-10-01"]), recipe("dura", "dura", when=["stale"], unit="dura-9"),
                              recipe("asc", "stellar-ascent", when=["missing"])))
        self.assertEqual(why(doc), {
            self.T2: "the settings cannot be used: its decision is shorter than 10 characters", f"{D1}/dura/dura-4": "no recipe for it",
            f"{D1}/stellar-ascent/ascent-1-2": "no recipe is for stale"})
        self.assertEqual((doc["without_recipe"], today_plan.lines(doc)[-1]), (2, "runs: 0 planned; open targets without a recipe: 2"))
        for bad in (None, [], ["made-up words for a run"], ["made-up words for a run", "2024-13-01"], [3, "2024-10-01"]):
            self.assertIn("cannot be used", why(plan([tower()], conf({**recipe(), "decided": bad})))[self.T2])

    def test_a_long_run(self):
        long, rows = {"class": "long", "minutes": 17 * 60 - 2}, [tower(), dura(), tower(D2, 2, state="ready")]
        self.assertEqual(names(plan(rows, settings(legend_trial=long))), ["d1004-dura-dura-4-f7-a1", "d1004-lt-legend-2-f7-a1"])
        doc = plan(rows, settings(legend_trial={**long, "minutes": 17 * 60}))
        self.assertIn("next daily login", why(doc)[self.T2])
        self.assertEqual(len(plan(rows, {**settings(legend_trial={**long, "minutes": 9999}), "login": None})["runs"]), 2)
        self.assertEqual(len(plan(rows, settings(legend_trial={"minutes": 9999}))["runs"]), 2)  # only `long` has the window

    def test_every_date_is_the_rows(self):
        a = plan([tower(), realm()], login=(LOGIN, None, LOGIN))
        b = plan([tower(), realm()], now=NOW + 3 * DAY)
        self.assertEqual(a["runs"], b["runs"])
        for run in b["runs"]:
            self.assertEqual((option(run, "--date"), run["name"][:5]), (D1, "d1004"))

    def test_the_lines(self):
        self.assertEqual(today_plan.lines(plan([tower(), dura(state="blocked")])), [
            f"  no run: {D1}/dura/dura-4: a full round of tests with this login found no sure team",
            "runs: 1 planned, next d1004-lt-legend-2-f7-a1; open targets without a recipe: 0"])

    # ---- recipes

    def test_the_three_modes_of_the_first_planner(self):
        """Its argument lists, as it gave them for these rows, apart from the run's name."""
        own = ["cap-a", "cap-b", "--acct", "one", "--date", D1, "--account-from", FOLDER]
        doc = plan([tower(), dura(), realm(following="missing")], login=(LOGIN, FOLDER, LOGIN))
        got = {r["target"].split("/")[2]: [a.replace(r["name"], "NAME") for a in r["argv"]] for r in doc["runs"]}
        boss = ["--teams", "/out/one/realm-a.json", "--out"]
        rest = ["--search", "climb", "--budget", "100"]
        self.assertEqual(got, {
            "legend-2": ["tools.modes", "legend-trial", *own, "--tower", "2", "--from-floor", "7", "--to-floor", "9", "--carry", "--searches", "5"],
            "dura-4": ["tools.modes", "dura", *own, "--tower", "4", "--from-floor", "7", "--to-floor", "9", "--extra", "4"],
            "L1": ["tools.modes", "dream-realm", *own, "--level", "1", *boss, "/out/one/dream-realm-climb-11-700777-NAME.json", *rest],
            "L2": ["tools.modes", "dream-realm", *own, "--level", "2", *boss, "/out/one/dream-realm-climb-12-700777-NAME.json", *rest]})

    OTHERS = ({"mode": "primal-lord", "date": D1, "state": "stale", "stop": None, "boss": 1, "boss_unit": 901, "schedule": 700, "group": 802},
              {"mode": "dream-hunt", "date": D1, "state": "missing", "stop": None, "team": {"file": "h.json"}, "week": 2, "weeks": 5, "std_level": 700, "schedule": 701, "group": 810},
              {**tower(mode="stellar-ascent"), "unit": "ascent-1-2", "raid": 1, "phase": 2},
              {"mode": "stage-line", "date": D1, "state": "unfinished", "stop": {"floor": 12}, "unit": "line-2", "line": 2, "kind": "AFK", "first": 801,
               "done": 9, "cap": 40, "team": {"file": "s.jsonl", "team": [1, 2]}})

    def test_every_other_mode(self):
        made = conf(recipe("pl", "primal-lord", ["--boss", "{boss}", "--unit={boss_unit}"]), recipe("dh", "dream-hunt", ["{week}/{weeks}:{std_level}", "{best}"]),
                    recipe("asc", "stellar-ascent", ["{raid}-{phase}-{from}-{to}"]), recipe("line", "stage-line", ["{line}:{kind}:{first}", "{from}-{to}"]))
        doc = plan(self.OTHERS, made)
        self.assertEqual({r["recipe"]: r["argv"][len(OWN) + 2:] for r in doc["runs"]}, {
            "pl": ["--boss", "1", "--unit=901"], "dh": ["2/5:700", "/out/one/h.json"], "asc": ["1-2-7-9"], "line": ["2:AFK:801", "12-40"]})
        self.assertEqual((doc["without_recipe"], doc["not_run"]), (0, []))
        for name in names(doc):
            self.assertRegex(name, r"\Ad1004-[a-z0-9][a-z0-9-]{2,34}\Z")
        doc = plan(self.OTHERS)
        self.assertEqual((doc["without_recipe"], len(why(doc)), set(why(doc).values())), (4, 4, {"no recipe for it"}))

    def test_a_key_without_a_value(self):
        for argv, want in ((["{more}"], "its row has no `more`"), (["{best}"], "it has no usable saved team"), (["{floors}"], "its row has no `floors`")):
            self.assertEqual(why(plan([tower()], conf(recipe(argv=argv)))), {self.T2: want})
        both = plan([tower()], conf(recipe(argv=["{more}"]), recipe("b", argv=["{best}"])))
        self.assertEqual(why(both), {self.T2: "lt: its row has no `more`; b: it has no usable saved team"})
        self.assertEqual(names(plan([tower()], conf(recipe(argv=["{more}"]), recipe("b")))), ["d1004-b-legend-2-f7-a1"])

    def test_span_and_the_place_of_a_run(self):
        run = plan([tower(last=30)], conf(recipe(span=4, tree="/u", pc="tree", start=["--unchecked", "--needs", "starts/{date}/*"])))["runs"][0]
        self.assertEqual((option(run, "--from-floor"), option(run, "--to-floor")), ("7", "10"))
        self.assertEqual((run["tree"], run["pc"], run["start"]), ("/u", "tree", ["--unchecked", "--needs", f"starts/{D1}/*"]))
        self.assertEqual(option(plan([tower()], conf(recipe(span=40)))["runs"][0], "--to-floor"), "9")

    def test_each_start_file(self):
        asked, files = [], []
        made = conf(recipe(each="starts/{date}/t{tower}-*.json", argv=["--teams", "{file}", "--say", "{stem}"]))

        def go(*found, **kw):
            files[:] = [f"/w/starts/{f}" for f in found]
            return plan([tower()], made, find=lambda pattern: asked.append(pattern) or files, **kw)
        self.assertEqual((why(go()), asked), ({self.T2: "its start file is not there"}, [f"starts/{D1}/t2-*.json"]))
        doc = go("a.json", "b.json", "c.json")
        self.assertEqual(names(doc), [f"d1004-lt-legend-2-{x}-f7-a1" for x in "abc"])
        self.assertEqual([(r["variant"], option(r, "--teams"), option(r, "--say")) for r in doc["runs"]], [(x, f"/w/starts/{x}.json", x) for x in "abc"])
        odd = names(go("a_b.json", "a-b.json", "A-b.json", "x" * 60 + "1.json", "x" * 60 + "2.json"))
        self.assertEqual((len(set(odd)), odd[1]), (5, "d1004-lt-legend-2-a-b-f7-a1"))
        for name in odd:
            self.assertRegex(name, r"\A[a-z0-9][a-z0-9-]{2,40}\Z")
        self.assertEqual(len(go("p/a.json", "q/a.json")["runs"]), 1)  # their runs could not be told apart
        # what one start gave is no word on the next
        tried = entry(self.T2, "d1004-lt-legend-2-a-f7-a1", after=("stale", 7), recipe="lt", variant="a")
        self.assertEqual(names(go("a.json", "b.json", ledger=[tried])), ["d1004-lt-legend-2-b-f7-a2"])

    HUNT = OTHERS[1]
    HT = f"{D1}/dream-hunt/dream-hunt"

    def hunt(self, *argv, found=(), ledger=(), session=None, **kw):
        """The plan of a Dream Hunt row; `found` {pattern: files}, and `asked` has the patterns."""
        self.asked = []
        more = {"session": session} if session else {}
        args = {k: kw.pop(k) for k in ("login", "roster_key") if k in kw}
        return plan([self.HUNT], conf(recipe("hunt", "dream-hunt", argv, **kw)), ledger, find=lambda p: self.asked.append(p) or list(dict(found).get(p, ())), **args, **more)

    def test_a_list_of_files(self):
        side, tail = "side/w{week}-*.json", ["tools.modes", "dream-hunt", "cap-a", "cap-b", "--acct", "one", "--date", D1]
        three = {"side/w2-*.json": ["/w/a", "/w/b", "/w/c"]}
        lib = ("--library", "{files:" + side + "}")
        for argv, found, want in (
                (lib, three, ["--library", "/w/a", "/w/b", "/w/c"]), (lib, {}, []), ((*lib, "--carry"), {}, ["--carry"]), (("--carry", *lib), {}, ["--carry"]),
                ((*lib, "own.json"), {}, ["--library", "own.json"]), (("--library", "own.json", lib[1]), {}, ["--library", "own.json"]),
                ((*lib, "{files:x}"), {}, []), ((*lib, "{files:x}"), {"x": ["/w/x"]}, ["--library", "/w/x"]), ((*lib, "{files:x}"), three, ["--library", *three["side/w2-*.json"]]),
                ((*lib, "{login}"), {}, []), (("{files:x}", "--carry"), {}, ["--carry"])):
            doc = self.hunt(*argv, found=found)
            self.assertEqual(doc["runs"][0]["argv"], [*tail, *want], (argv, found))
            self.assertIn("side/w2-*.json" if lib[1] in argv else "x", self.asked)
        doc = self.hunt(*lib, "{login}", login=(LOGIN, FOLDER, LOGIN))
        self.assertEqual(doc["runs"][0]["argv"][-2:], ["--account-from", FOLDER])
        self.assertNotIn("--library", doc["runs"][0]["argv"])
        self.assertEqual(why(self.hunt("{files:t{tower}}")), {self.HT: "its row has no `tower`"})

    def test_a_list_of_files_for_each_start(self):
        found = {"starts/*.json": ["/w/a.json", "/w/b.json"], "side/a-*": ["/w/side/a-1"]}
        doc = self.hunt("--teams", "{file}", "--library", "{files:side/{stem}-*}", found=found, each="starts/*.json")
        self.assertEqual([r["argv"][8:] for r in doc["runs"]], [["--teams", "/w/a.json", "--library", "/w/side/a-1"], ["--teams", "/w/b.json"]])

    def test_a_run_that_was_cut(self):
        def cuts(n, **kw):
            return [entry(self.HT, f"d1004-hunt-dream-hunt-a{k}", "cut", ("missing", None), ("missing", None), recipe="hunt", variant="", 
                          cut="next", login_folder=FOLDER, pinned=False, outside=2, **kw) for k in range(1, n + 1)]  # as scripts/daily.py writes it
        argv = ("--out", "{out_root}/{name}.json")
        self.assertEqual([r["cut"] for r in self.hunt()["runs"] + self.hunt(cut="next")["runs"]], ["resume", "next"])
        doc = self.hunt(*argv, cut="next", runs=4, ledger=cuts(1))
        self.assertEqual((names(doc), option(doc["runs"][0], "--out")), (["d1004-hunt-dream-hunt-a2"], "/out/one/d1004-hunt-dream-hunt-a2.json"))
        self.assertEqual(why(self.hunt(cut="next", runs=4, ledger=cuts(4))), {self.HT: "4 of 4 runs used, missing"})
        other = self.hunt(cut="next", runs=1, ledger=cuts(1, login=LOGIN - 1, roster_key="old"), roster_key="new")
        self.assertEqual(names(other), ["d1004-hunt-dream-hunt-a2"])
        ready = {**self.HUNT, "state": "ready", "team": None}
        self.assertEqual(plan([ready], conf(recipe("hunt", "dream-hunt", cut="next")), cuts(1))["runs"], [])
        more = recipe("hunt", "dream-hunt", cut="next", when=["ready"], **{"class": "long"})
        self.assertEqual(len(plan([ready], conf(more), cuts(1))["runs"]), 1)
        failed = [{**cuts(1)[0], "outcome": "failed"}]
        self.assertEqual(why(self.hunt(ledger=failed)), {self.HT: "the last run failed, missing"})

    def test_a_pinned_login(self):
        pin = "modes/state/fetch-20240930T010000Z"

        def go(*recipes, ledger=(), wrong="", key="k"):
            return plan([self.HUNT], conf(*recipes), ledger, login=(LOGIN, FOLDER, LOGIN), roster_key=key, session=lambda folder: (f"/w/{folder}", wrong))
        pinned, free = recipe("pin", "dream-hunt", login=pin), recipe("free", "dream-hunt")
        self.assertEqual([(r["recipe"], option(r, "--account-from"), r["login_folder"]) for r in go(pinned, free)["runs"]],
                         [("pin", f"/w/{pin}", f"/w/{pin}"), ("free", FOLDER, FOLDER)])
        self.assertEqual(why(go(pinned, wrong="is not there")), {self.HT: f"its login {pin} is not there"})
        self.assertIsNone(go({**free, "argv": ["tools.modes"]})["runs"][0]["login_folder"])  # it gets no login
        self.assertIsNone(plan([self.HUNT], conf(free))["runs"][0]["login_folder"])
        # its runs count by the folder, whatever the roster and the login of the plan; those of another folder do not
        used = [entry(self.HT, f"n{n}", before=("missing", n), after=("missing", n + 1), recipe="pin", variant="", login=LOGIN - 1, roster_key="old", login_folder=f"/w/{pin}")
                for n in (1, 2, 3)]
        self.assertEqual(why(go(pinned, ledger=used, key="new")), {self.HT: "3 of 3 runs used, missing"})
        self.assertEqual(len(go(pinned, ledger=[{**e, "login_folder": FOLDER} for e in used])["runs"]), 1)
        self.assertEqual(len(go(pinned, ledger=[{k: v for k, v in e.items() if k != "login_folder"} for e in used])["runs"]), 1)
        self.assertEqual(len(go(free, ledger=[{**e, "recipe": "free"} for e in used], key="new")["runs"]), 1)
        live = {**used[0], "outcome": "running"}  # a run that has begun stays, also when its folder is gone
        self.assertEqual(names(go(pinned, ledger=[live], wrong="is not there")), ["n1"])

    def test_after_a_recipe_of_the_same_target(self):
        made = conf(recipe("one", minutes=50), recipe("two", after="one"))
        done = entry(self.T2, recipe="one", variant="", roster_key="k")
        self.assertEqual(names(plan([tower()], made, roster_key="k")), ["d1004-one-legend-2-f7-a1"])
        self.assertEqual({r["recipe"] for r in plan([tower()], made, [done], roster_key="k")["runs"]}, {"one", "two"})
        self.assertEqual({r["recipe"] for r in plan([tower()], made, [{**done, "roster_key": "other"}], roster_key="k", login=LATER)["runs"]}, {"one"})
        failed = plan([tower()], made, [{**done, "outcome": "failed"}], roster_key="k")
        self.assertEqual(why(failed), {self.T2: "one: the last run failed, stopped at floor 7; two: it waits for a run of one"})

    def test_a_check_that_is_needed(self):
        made = conf(recipe("a", after="chk"), recipe("b", "dura", after="chk"), check_recipe(), check_recipe("other"))
        chk = f"{D1}/check/chk"
        doc = plan([tower(), dura()], made)
        self.assertEqual([(r["name"], r["target"], r["kind"]) for r in doc["runs"]], [("d1004-chk-a1", chk, "check")])
        self.assertEqual(why(doc), dict.fromkeys((self.T2, f"{D1}/dura/dura-4"), "it waits for its check chk"))
        self.assertIn(chk, [t["id"] for t in doc["targets"]])  # else the runner takes its day for over
        self.assertEqual((plan([tower(state="ready")], made)["runs"], len(plan([tower()], conf(check_recipe()))["runs"])), ([], 0))
        self.assertEqual(plan([tower()], conf(recipe("a", after="chk", argv=["{more}"]), check_recipe()))["runs"], [])  # nobody could use it
        done = entry(chk, "d1004-chk-a1", before=("missing", None), after=("done", None), recipe="chk", variant="")
        self.assertEqual([r["recipe"] for r in plan([tower(), dura()], made, [done])["runs"]], ["a", "b"])
        failed = plan([tower()], made, [{**done, "outcome": "failed"}])
        self.assertEqual((failed["runs"], why(failed)), ([], {self.T2: "its check chk: the last run failed, missing"}))
        tomorrow = plan([tower(state="ready"), tower(D2, 2)], made, [done])
        self.assertEqual([r["name"] for r in tomorrow["runs"]], ["d1005-chk-a1"])
        # one that is going on is still a target when nothing waits for it, and the first when something does
        going = {**done, "outcome": "running", "after": None}
        self.assertIn(chk, [t["id"] for t in plan([tower(state="ready")], made, [going])["targets"]])
        self.assertEqual(names(plan([tower(), dura(n=5)], conf(*made["recipes"], recipe("c", "dura", minutes=1)), [going])), ["d1004-chk-a1", "d1004-c-dura-5-f7-a1"])
        self.assertEqual(names(plan([tower(), dura()], made, [going])), ["d1004-chk-a1"])  # two wait for it
        # a check that leaves no time for the run after it is not made
        soon = {**tower(), "closes": NOW + 56 * 60}
        for minutes, want in ((30, []), (1, ["d1004-chk-a1"])):
            self.assertEqual(names(plan([soon], conf(recipe("a", after="chk", minutes=45), check_recipe(minutes=minutes)))), want)

    def test_a_check_after_a_check(self):
        made = conf(recipe("a", after="two"), check_recipe("two", after="one"), check_recipe("one"))
        self.assertEqual(names(plan([tower()], made)), ["d1004-one-a1"])

    def test_attempts_by_recipe_and_roster(self):
        made = conf(recipe("a", runs=2), recipe("b", runs=2))
        used = [entry(self.T2, f"n{n}", recipe="a", variant="", roster_key="k", before=("stale", n), after=("unfinished", n + 1)) for n in (1, 2)]
        self.assertEqual([r["recipe"] for r in plan([tower()], made, used, roster_key="k")["runs"]], ["b"])
        nothing = [{**used[0], "after": used[0]["before"]}]
        self.assertEqual([r["recipe"] for r in plan([tower()], made, nothing, roster_key="k")["runs"]], ["b"])
        self.assertEqual([r["recipe"] for r in plan([tower()], made, used, roster_key="k", login=LATER)["runs"]], ["b"])  # a login that changed nothing
        self.assertEqual([r["recipe"] for r in plan([tower()], made, used, roster_key="new", login=LATER)["runs"]], ["a", "b"])
        # a login with an upgrade that stays here changes the sheet's key and not what the PC plays
        doc = plan([tower()], made, used, roster_key="new", login=(LOGIN, None, LOGIN + 5000))
        self.assertEqual(([r["recipe"] for r in doc["runs"]], doc["roster_key"]), (["b"], None))
        bare = [{k: v for k, v in e.items() if k != "roster_key"} for e in used]
        self.assertEqual([r["recipe"] for r in plan([tower()], made, bare, roster_key="k")["runs"]], ["b"])
        self.assertEqual([r["recipe"] for r in plan([tower()], made, bare, roster_key="k", login=LATER)["runs"]], ["a", "b"])

    def ticket(self, *more, name="by-hand-1", module="tools.modes", fetched=None, words=("legend-trial",), acct="one", date=D1, tower="2"):
        """A run that a person started, as `scripts/pc.py` keeps it."""
        return {"name": name, "module": module, "fetched": fetched,
                "arguments": [*words, "../../w/cap-a", "../../w/cap-b", "--acct", acct, "--date", date, "--tower", tower, *more]}

    def test_a_run_by_hand_holds_its_target(self):
        held = {self.T2: "by-hand-1 plays it and is not fetched"}
        floors = ("--from-floor", "1", "--to-floor", "2", "--extra", "9")  # how it is played says nothing
        joined = self.ticket()
        joined["arguments"][3:] = ["--acct=one", f"--date={D1}", "--tower=2"]
        for what, ticket, want in (
                ("not fetched", self.ticket(), held), ("other floors", self.ticket(*floors), held), ("--date=D", joined, held),
                ("fetched", self.ticket(fetched="fetched"), {}), ("dropped", self.ticket(fetched="dropped"), {}),
                ("another date", self.ticket(date=D2), {}), ("another tower", self.ticket(tower="3"), {}), ("another account", self.ticket(acct="two"), {}),
                ("another module", self.ticket(module="tools.other"), {}), ("another mode", self.ticket(words=("dura",)), {}),
                ("one more word", self.ticket(words=("legend-trial", "cap")), {}),
                ("no date", {**self.ticket(), "arguments": ["legend-trial", "--acct", "one", "--tower", "2"]}, {})):
            with self.subTest(what):
                doc = plan([tower()], tickets=[ticket])
                self.assertEqual((why(doc), len(doc["runs"])), (want, int(not want)))
        row = realm(level=1)
        for level, runs in (("1", 0), ("2", 1)):
            ticket = {"name": "x", "module": "tools.modes", "fetched": None, "arguments": ["dream-realm", "--acct", "one", "--date", D1, "--level", level, "--search", "climb"]}
            self.assertEqual(len(plan([row], tickets=[ticket])["runs"]), runs, level)

    def test_a_run_by_hand_that_is_another_search(self):
        """The recipe's own words are compared, its numbers are not, and a budget of 0 searches nothing."""
        made = conf(recipe(each="s/*", argv=["--search", "climb", "--seeds", "3", "--teams", "{file}", "--budget", "{budget}"], rate=1, runs=1))
        for argv, same in (("--search climb --budget 700", True), ("--search climb --budget 700 --seeds 9", True), ("--search=climb --budget=700", True),
                           ("--search other --budget 700", False), ("--budget 700", False), ("--search climb --budget 0", False), ("--search climb --budget=0", False)):
            for fetched in (None, "fetched"):
                with self.subTest(argv, fetched=fetched):
                    ticket = self.ticket("--teams", "x", *argv.split(), fetched=fetched)
                    doc = plan([tower()], made, find=lambda _p: ["/w/a.json"], tickets=[ticket], same=lambda _file, _path: True)
                    self.assertEqual(len(doc["runs"]), int(not same))

    def test_a_run_by_hand_and_the_ledger(self):
        """The runner's own runs are tickets too: one that goes on stays in the plan, and one that is over is counted once, by the ledger."""
        name = "d1004-lt-legend-2-f7-a1"
        live = entry(self.T2, name, "running", after=None)
        self.assertEqual(names(plan([tower()], ledger=[live], tickets=[self.ticket(name=name)])), [name])
        self.assertEqual(names(plan([tower()], ledger=[live], tickets=[self.ticket(name=name), self.ticket()])), [name])
        made = conf(recipe(each="s/*", argv=["--teams", "{file}"], runs=2))
        done = entry(self.T2, name, recipe="lt", variant="a")
        for tickets, runs in (([self.ticket("--teams", "x", name=name, fetched="fetched")], 1), ([self.ticket("--teams", "x", fetched="fetched")], 0)):
            doc = plan([tower()], made, [done], find=lambda _p: ["/w/a.json"], tickets=tickets, same=lambda _file, _path: True)
            self.assertEqual(len(doc["runs"]), runs)

    def test_a_check_is_not_compared_with_runs_by_hand(self):
        doc = plan([tower()], conf(check_recipe(), recipe(after="chk")), tickets=[self.ticket(words=("canary",))])
        self.assertEqual([r["recipe"] for r in doc["runs"]], ["chk"])

    def test_a_run_by_hand_counts_for_its_start(self):
        """Its file has another name; `same` compares what is in them."""
        starts = {"/w/a.json": "A", "/w/b.json": "B", "../../w/mine.json": "A", "../../w/else.json": "C"}

        def go(*tickets, runs=1):
            return plan([tower()], conf(recipe(each="s/*", argv=["--teams", "{file}", "--say", "{stem}"], runs=runs)), tickets=tickets,
                        find=lambda _p: ["/w/a.json", "/w/b.json"], same=lambda file, path: starts[file] == starts.get(path))

        def by_hand(*argv, **kw):
            return self.ticket(*argv, **{"fetched": "fetched", **kw})
        mine = ("--teams", "../../w/mine.json")
        for what, tickets, runs, want in (
                ("the same start", [by_hand(*mine)], 1, ["b"]), ("--teams=FILE", [by_hand("=".join(mine))], 1, ["b"]),
                ("another start", [by_hand("--teams", "../../w/else.json")], 1, ["a", "b"]), ("its file is gone", [by_hand("--teams", "../../w/gone.json")], 1, ["a", "b"]),
                ("in another option", [by_hand("--say", mine[1])], 1, ["a", "b"]), ("dropped", [by_hand(*mine, fetched="dropped")], 1, ["a", "b"]),
                ("another tower", [by_hand(*mine, tower="3")], 1, ["a", "b"]), ("one more", [by_hand(*mine)], 2, ["a", "b"]),
                ("none more", [by_hand(*mine), by_hand(*mine, name="by-hand-2")], 2, ["b"])):
            with self.subTest(what):
                self.assertEqual([r["variant"] for r in go(*tickets, runs=runs)["runs"]], want)

    def test_the_close(self):
        soon = {**tower(), "closes": NOW + 30 * 60}
        self.assertEqual(why(plan([soon], conf(recipe(minutes=45)))), {self.T2: "too late for its close at 10:30 UTC"})
        rate = {"minutes": 45, "rate": 4.3, "argv": ["--budget", "{budget}"]}
        run = plan([soon], conf(recipe(**rate, min_minutes=15)))["runs"][0]
        self.assertEqual((run["minutes"], option(run, "--budget")), (20, "5100"))  # 4.3 x 60 x 20 = 5160
        for short in ({}, {"min_minutes": 21}):
            self.assertIn("too late", why(plan([soon], conf(recipe(**rate, **short))))[self.T2])
        self.assertEqual(option(plan([{**soon, "closes": NOW + 55 * 60}], conf(recipe(**rate)))["runs"][0], "--budget"), "11600")
        late = NOW + 13 * 3600 + 45 * 60  # 15 minutes before 00:00
        self.assertIn("close at 00:00 UTC", why(plan([tower()], conf(recipe()), now=late))[self.T2])
        there = [tower(), tower(D2, state="ready")]
        self.assertEqual(len(plan(there, conf(recipe()), now=late)["runs"]), 1)
        self.assertEqual(len(plan([tower(state="ready"), tower(D2, 3)], conf(recipe()), now=late)["runs"]), 1)  # tomorrow's have no limit
        # the tower of the day, whose `closes` is the end of the season
        season = {"closes": NOW + 90 * DAY}
        self.assertIn("00:00", why(plan([{**dura(), **season}, {**dura(D2, 5, state="ready"), **season}], conf(recipe("d", "dura")), now=late))[f"{D1}/dura/dura-4"])
        for rows in ([{**dura(), **season}], [{**dura(), **season}, {"mode": "dura", "date": D2, "why": "x", "state": "unresolved", "stop": None}]):
            self.assertIn("00:00", why(plan(rows, conf(recipe("d", "dura")), now=late))[f"{D1}/dura/dura-4"])

    def test_the_order_of_the_day(self):
        made = conf(recipe("long", **{"class": "long"}, minutes=5), recipe("lt", minutes=50), recipe("lord", "primal-lord", minutes=60))
        lord = {**self.OTHERS[0], "closes": NOW + 5 * 3600}
        rows = [tower(n=2), tower(n=3), lord, tower(D2, 2), {**lord, "date": D2}]
        self.assertEqual([(r["recipe"], r["target"][11:]) for r in plan(rows, made)["runs"]], [
            ("lord", "primal-lord/primal-lord"), ("lt", "legend-trial/legend-3"), ("long", "legend-trial/legend-3"),
            ("lt", "legend-trial/legend-2"), ("long", "legend-trial/legend-2")])
        going = entry(f"{D2}/legend-trial/legend-2", "going", "running", after=None, recipe="lt", variant="")
        self.assertEqual(names(plan(rows, made, [going]))[0], "going")

    def test_an_improvement_run(self):
        made = conf(recipe("more", "dream-realm", when=["ready"], each="s/*", argv=["{file}"], minutes=5, **{"class": "long"}), recipe(minutes=90))
        ready, find = realm(state="ready"), lambda pattern: ["/w/s/a.json", "/w/s/b.json"]
        doc = plan([ready, tower(), tower(D2, 3)], made, find=find)
        self.assertEqual([r["recipe"] for r in doc["runs"]], ["lt", "more", "more"])
        ran = entry(self.R1, "n", before=("ready", None), after=("ready", None), recipe="more", variant="a", roster_key="k")
        self.assertEqual([r["variant"] for r in plan([ready], made, [ran], find=find, roster_key="k")["runs"]], ["b"])
        self.assertEqual([r["variant"] for r in plan([ready], made, [ran], find=find, roster_key="new", login=LATER)["runs"]], ["a", "b"])
        self.assertEqual(plan([ready], settings())["not_run"], [])  # a target that is ready lacks no recipe
        self.assertEqual(plan([ready], settings())["without_recipe"], 0)

    def test_a_run_that_was_begun_keeps_its_size(self):
        soon = {**tower(), "closes": NOW + 30 * 60}
        made = conf(recipe(minutes=45, rate=10, argv=["--budget", "{budget}"]))
        run = plan([soon], made, [entry(self.T2, "going", "starting", after=None, minutes=25)])["runs"][0]
        self.assertEqual((run["name"], run["minutes"], option(run, "--budget")), ("going", 25, "15000"))

    def test_the_command_lines_pass_the_rules_of_pc_py(self):
        import sys
        sys.path.insert(0, str(Path(today.__file__).resolve().parent.parent / "scripts"))
        try:
            import daily
            import pc
        finally:
            sys.path.pop(0)
        for run in plan([tower(), dura(), realm(following="missing")], login=(LOGIN, FOLDER, LOGIN))["runs"]:
            self.assertEqual(pc.module_kind(run["argv"][0], run["argv"][1:], None), "search", run)
            self.assertEqual(pc.row_of(run["argv"][0], run["argv"][1:]), f"tools.modes {run['kind']}")
        with tempfile.TemporaryDirectory() as tmp:  # and the runner reads what `plan` gives
            path = Path(tmp) / "one-plan.json"
            path.write_text(json.dumps(plan([tower(), realm()])), encoding="utf-8")
            self.assertEqual(len(daily.read_plan(path)["runs"]), 2)


class FileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "x.json"

    def read(self, reader, doc):
        self.path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        return reader(self.path)

    def test_settings(self):
        self.assertIsNone(today_plan.read_settings(self.path))
        self.assertEqual(self.read(today_plan.read_settings, settings()), settings())
        for bad in ("", "[]", {**settings(), "version": 1}, {**settings(), "more": 1}, {**settings(), "folders": []}, {**settings(), "login": "25:00"},
                    {**settings(), "tree": ""}, {**settings(), "recipes": {}}, conf(3), conf(recipe("")), *({**settings(), "starts": bad} for bad in (
                        3, {}, {"share": 0}, {"share": True}, {"share": 3, "more": 1}))):
            with self.assertRaises(ValueError, msg=bad):
                self.read(today_plan.read_settings, bad)
        for good in ({**settings(), "starts": {"share": 3}}, {**settings(), "starts": None}):
            self.assertEqual(self.read(today_plan.read_settings, good), good)

    def test_a_recipe_that_cannot_be_used(self):
        budget = {"argv": ["{budget}"]}
        whole = recipe(tree="/u", pc="tree", start=["--audit", "--canary", "spool", "--adopt", "x/*"], span=5, each="a/{tower}/*.json", rate=2, minutes=9,
                       min_minutes=3, unit="legend-*", after="chk", cut="next", login="a/f", argv=["{budget}", "{stem}", "{files:a/**/{week}-*}"])
        good = conf(whole, check_recipe())
        self.assertEqual(self.read(today_plan.read_settings, good), good)
        for bad, want in (
                ({"id": "A"}, "no `id`"), ({"id": "a" * 9}, "no `id`"), ({"id": 3}, "no `id`"), ({"more": 1}, "unknown keys: more"), ({"minutes": None}, "lacks minutes"),
                ({"minutes": True}, "`minutes`"), ({"runs": -1}, "`runs`"), ({"class": "x"}, "`class`"), ({"mode": 3}, "`mode`"),
                ({"when": ["blocked"]}, "`when`"), ({"when": []}, "`when`"), ({"when": ["ready"]}, "class long"), ({"pc": "mine"}, "`pc`"), ({"unit": 3}, "`unit`"),
                ({"start": ["--busy-ok"]}, "--busy-ok"), ({"start": ["--canary"]}, "needs a value"), ({"start": ["--needs", "--audit"]}, "needs a value"),
                ({"start": "--audit"}, "`start`"), ({"argv": ["x{folders}"]}, "stand alone"), ({"argv": ["{login},"]}, "stand alone"), ({"argv": ["{Tower}"]}, "brace"),
                ({"argv": ["{file}"]}, "need `each`"), ({"each": "../x"}, "out of the work"), ({"each": "/x"}, "out of the work"), ({"each": "a/../../x"}, "out of the work"),
                ({"each": "a/**x"}, "whole part"), ({"each": "a/{name}"}, "cannot be made"), ({"span": 0}, "`span`"), (budget, "needs a `rate`"), ({**budget, "rate": 0}, "needs a `rate`"),
                ({**budget, "rate": 0.01}, "below 100"), ({**budget, "rate": 5, "min_minutes": 31}, "up to `minutes`"), ({"rate": 5}, "has none"),
                ({"argv": ["x{files:a}"]}, "stand alone"), ({"argv": ["{files:a}", "{files:"]}, "stand alone"), ({"argv": ["{files:}"]}, "no pattern"),
                ({"argv": ["{files: }"]}, "no pattern"), ({"argv": ["{files:../a}"]}, "out of the work"), ({"argv": ["{files:/a}"]}, "out of the work"),
                ({"argv": ["{files:a**}"]}, "whole part"), ({"argv": ["{files:a}b}"]}, "brace"), ({"argv": ["{files:{stem}}"]}, "need `each`"), ({"start": ["--needs", "{files:a}"]}, "stand alone"),
                ({"cut": "stop"}, "`cut`"), ({"login": 3}, "`login`"), ({"login": "../f"}, "`login`"), ({"login": "/f"}, "`login`"),
                ({"after": "none"}, "not there"), ({"after": "lt"}, "wait for each other"), ({"after": "d"}, "never has its target")):
            with self.assertRaises(ValueError, msg=bad) as got:
                self.read(today_plan.read_settings, conf(recipe(**bad), recipe("d", "dura")))
            self.assertIn(want, str(got.exception), bad)
        for bad in ([recipe(), recipe()], [{**recipe(), "argv": []}], [{**recipe(), "argv": ["-c", "x"]}], [{**recipe(), "argv": "tools.modes"}],
                    [recipe("a", after="b"), recipe("b", after="a")], [check_recipe(when=["stale"])], [check_recipe(each="x/*")], [{**recipe(login="a/f"), "argv": ["tools.modes"]}], [recipe(), check_recipe(after="lt")]):
            with self.assertRaises(ValueError, msg=bad):
                self.read(today_plan.read_settings, conf(*bad))

    def test_ledger(self):
        self.assertEqual(today_plan.read_ledger(self.path), [])
        runs = [entry("t"), entry("t", outcome="starting", after=None, note="login not checked"), entry("t", outcome="cut", cut="next", login_folder=FOLDER, pinned=True, outside=2)]
        self.assertEqual(self.read(today_plan.read_ledger, {"version": 1, "runs": runs}), runs)
        for bad in ("{", {"version": 1}, {"version": 1, "runs": [entry("t", outcome="else")]}, {"version": 1, "runs": [3]}):
            with self.assertRaises(ValueError, msg=bad):
                self.read(today_plan.read_ledger, bad)


class LoginFactsTest(unittest.TestCase):
    def test_which_login_travels(self):
        base = Path("/made/up")
        state, snap, cap = (f"/made/up/afk-work/{x}" for x in ("modes/state/fetch-20241004T010000Z", "snapshot/streams/fetch-20241004T020000Z",
                                                              "captures/streams/cap-a"))
        for sources, want in (([(1000, cap), (5000, state)], (5000, state, 5000)), ([(5000, state), (9000, snap)], (5000, state, 9000)),
                              ([(9000, cap), (5000, state)], (9000, None, 9000)), ([(9000, snap)], (None, None, 9000)), ([], (None, None, None)),
                              ([(5000, state), (99_000_000, state)], (5000, state, 5000)), ([(5000, "/else/where")], (None, None, 5000))):
            got = today_sheet.login_facts(sources, 100, base)
            self.assertEqual((got["login_ms"], got["login_folder"], got["newest_ms"]), want, sources)


class CommandTest(unittest.TestCase):
    """`tools.today plan` on a sheet file; the join is the page's own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve() / "afk-work"
        self.today = self.work / "today"
        self.today.mkdir(parents=True)
        self.sheet = {"version": today.web_today.VERSION, "account": "one", "days": 2, "counters": [], "events": {}, "now": NOW - 60, "newest_login": LOGIN // 1000,
                      "login_ms": LOGIN, "login_folder": FOLDER, "newest_ms": LOGIN,
                      "rows": [{k: v for k, v in tower().items() if k not in ("state", "stop")} | {"source_ms": LOGIN, "done": 4, "season": 1}]}

    def put(self, end, doc):
        (self.today / f"one-{end}.json").write_text(json.dumps(doc), encoding="utf-8")

    def run_main(self, *argv, now=NOW):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(today.capture_coverage, "main_work", lambda: self.work), \
                mock.patch.object(today.registry, "load", lambda: {"one": 7}), \
                mock.patch.object(today, "_saved_teams", lambda name, newest, since=None: ([], None, newest * 1000)), \
                mock.patch.object(today, "_line_tries", lambda uid: {}), \
                mock.patch.object(today.info, "load", lambda args: self.fail("a runtime was loaded")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = today.main(["plan", "--acct", "one", *argv], now=now)
        return code, out.getvalue().splitlines(), err.getvalue()

    def test_a_newer_login_that_stays_here(self):
        """The plan is for the login that the PC plays: a result of it is ready, and one line names the newer login."""
        self.sheet.update(newest_ms=LOGIN + 3600_000, newest_login=LOGIN // 1000 + 3600)
        self.put("sheet", self.sheet)
        self.put("daily", settings())
        asked = []
        real = today.web_today.join
        with mock.patch.object(today.web_today, "join", lambda *a, **k: asked.append(a[4]) or real(*a, **k)):
            code, lines, _err = self.run_main()
        self.assertEqual((code, asked), (0, [LOGIN]))
        self.assertRegex(lines[1], r"\Aplanned from the login of \S+ \S+ UTC: the newest, .* does not go to the PC\Z")
        self.sheet.update(login_ms=None, login_folder=None)
        self.put("sheet", self.sheet)
        self.assertIn("planned from no login", self.run_main()[1][1])

    def test_a_sheet_of_an_older_version_is_not_planned(self):
        self.put("sheet", {**self.sheet, "version": 1})
        self.put("daily", settings())
        code, lines, err = self.run_main()
        self.assertEqual((code, lines), (1, []))
        self.assertIn("the sheet is of an older version", err)

    def test_the_join_gets_the_roster_of_the_sheet(self):
        self.put("daily", settings())
        since, real, asked = {"common": 1, "heroes": {"1": 2}, "artifacts": {}}, today.web_today.join, []
        for roster in ({"key": "0" * 16, "since": since}, None):
            self.put("sheet", {**self.sheet, "roster": roster})
            with mock.patch.object(today.web_today, "join", lambda *a, **k: asked.append(a[7]) or real(*a, **k)):
                self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(asked, [since, None])

    def test_a_plan(self):
        self.put("sheet", self.sheet)
        self.put("daily", settings())
        code, lines, err = self.run_main()
        self.assertEqual((code, err), (0, ""))
        doc = json.loads((self.today / "one-plan.json").read_text(encoding="utf-8"))
        self.assertEqual((doc["lines"], doc["version"], doc["login_folder"]), (lines, 1, FOLDER))
        self.assertTrue(lines[0].startswith("open targets ready: 0 of 1 today"), lines)
        self.assertEqual(lines[-1], f"runs: 1 planned, next {doc['runs'][0]['name']}; open targets without a recipe: 0")
        self.assertRegex(doc["runs"][0]["name"], r"\Ad1004-lt-legend-2-f\d+-a1\Z")

    def test_what_the_command_gives_the_planner(self):
        """The roster key of the sheet, and the start files below the work folder; a link that leads out is none."""
        self.sheet["roster"] = {"key": "0" * 16, "since": {}}
        self.put("sheet", self.sheet)
        self.put("daily", conf(recipe(each="starts/*.json", argv=["--teams", "{file}"])))
        starts, out = self.work / "starts", self.work.parent / "out.json"
        starts.mkdir()
        for path in (starts / "b.json", starts / "a.json", out):
            path.write_text("{}", encoding="utf-8")
        (starts / "c.json").symlink_to(out)
        (starts / "d.json").mkdir()
        self.assertEqual(self.run_main()[0], 0)
        doc = json.loads((self.today / "one-plan.json").read_text(encoding="utf-8"))
        self.assertEqual((doc["roster_key"], [option(r, "--teams") for r in doc["runs"]]), ("0" * 16, [str(starts / "a.json"), str(starts / "b.json")]))

    def test_the_files_and_the_login_of_a_recipe(self):
        self.put("sheet", self.sheet)
        folder, out = self.work / "modes" / "state" / "fetch-20240930T010000Z", self.work / "modes" / "one"
        for path in (folder, out, self.work / "modes" / "state" / "other", self.work / "snapshot" / "streams" / folder.name):
            path.mkdir(parents=True)
        (out / "side.json").write_text("{}", encoding="utf-8")

        def go(login):
            self.put("daily", conf(recipe(argv=["--library", "{files:{out_root}/*.json}", "{files:modes/one/s*}", "--more", "{files:none/*}"], login=login)))
            code, lines, _err = self.run_main()
            return code, json.loads((self.today / "one-plan.json").read_text(encoding="utf-8")), lines[1]
        code, doc, _line = go("modes/state/" + folder.name)
        self.assertEqual((code, doc["runs"][0]["login_folder"], doc["runs"][0]["argv"][-3:]), (0, str(folder), ["--library", *[str(out / "side.json")] * 2]))
        for login, want in (("modes/state/fetch-20240930T020000Z", "is not there"), ("modes/state/other", "is no session folder"),
                            (f"snapshot/streams/{folder.name}", "does not go to the PC")):
            code, doc, line = go(login)
            self.assertEqual((code, doc["runs"]), (0, []))
            self.assertIn(want, line)

    def hand_run(self, name, *more, fetched=None, code=0):
        folder = self.work / "pc-runs" / name
        folder.mkdir(parents=True)
        argv = ["legend-trial", "../../../../afk-work/cap", "--acct", "one", "--date", D1, "--tower", "2", *more]
        (folder / "ticket.json").write_text(json.dumps({"name": name, "module": "tools.modes", "arguments": argv}), encoding="utf-8")
        if fetched:
            (folder / "fetched").write_text(fetched + "\n", encoding="utf-8")
            (folder / "fetch.json").write_text(json.dumps({"code": code}), encoding="utf-8")

    def test_the_tickets(self):
        """What is no ticket is passed over with a line; the others are still compared."""
        self.put("sheet", self.sheet)
        self.put("daily", settings())
        self.assertIn("runs: 1 planned", self.run_main()[1][-1])  # without the folder
        for name, text in (("bad-1", "{"), ("bad-2", "[]"), ("bad-3", '{"module": "tools.modes"}'), ("bad-4", '{"module": 1, "arguments": []}'),
                           ("bad-5", '{"module": "tools.modes", "arguments": [1]}')):
            (self.work / "pc-runs" / name).mkdir(parents=True)
            (self.work / "pc-runs" / name / "ticket.json").write_text(text, encoding="utf-8")
        (self.work / "pc-runs" / "empty").mkdir()
        self.hand_run("over", fetched="fetched")
        code, lines, err = self.run_main()
        self.assertEqual((code, err, lines[1]), (0, "", "tickets of runs that cannot be read, so not compared: bad-1, bad-2, bad-3, bad-4, bad-5"))
        self.assertIn("runs: 1 planned", lines[-1])
        self.hand_run("mine")
        self.assertIn(f"  no run: {D1}/legend-trial/legend-2: mine plays it and is not fetched", self.run_main()[1])

    def test_the_start_of_a_ticket(self):
        def start(path, heroes):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"teams": [{"heroes": heroes, "squares": [1, 2], "artifact": 3}]}), encoding="utf-8")
            return path
        self.put("sheet", self.sheet)
        self.put("daily", conf(recipe(each="starts/*.json", argv=["--teams", "{file}"], runs=1)))
        start(self.work / "starts" / "a.json", [1, 2])
        start(self.work / "own" / "same.json", [1, 2])
        start(self.work / "own" / "other.json", [1, 4])
        (self.work / "own" / "bad.json").write_text("{", encoding="utf-8")
        start(self.work.parent / "out.json", [1, 2])
        for n, (path, runs) in enumerate((("../../../../afk-work/own/same.json", 0), ("../afk-work/own/same.json", 0), ("../../../../afk-work/own/other.json", 1),
                                          ("../../../../afk-work/own/gone.json", 1), ("../../../../afk-work/own/bad.json", 1),
                                          ("../../../../out.json", 1), ("../../../../afk-work/../out.json", 1))):
            with self.subTest(path):
                self.hand_run(f"h{n}", "--teams", path, fetched="fetched")
                self.assertIn(f"runs: {runs} planned", self.run_main()[1][-1])
                (self.work / "pc-runs" / f"h{n}" / "ticket.json").unlink()
        self.hand_run("failed", "--teams", "../../../../afk-work/own/same.json", fetched="fetched", code=1)
        self.assertIn("runs: 1 planned", self.run_main()[1][-1])
        with mock.patch.object(today.capture_coverage, "main_work", lambda: self.work):  # two that cannot be read are not the same
            self.assertFalse(today._same_start(self.work / "own" / "bad.json", "../../../../afk-work/own/bad.json"))

    def test_a_saved_file_that_can_be_a_start(self):
        """A Dream Hunt result has a team for each boss, a Dream Realm one has one."""
        path = self.work / "x.json"
        for doc, want in (({"teams": [{"heroes": [1, 2]}]}, True), ({"teams": [{"heroes": [1]}] * 5}, True), ({"teams": []}, False), ({}, False),
                          ({"teams": {"heroes": [1]}}, False), ({"teams": [{"heroes": []}]}, False), ({"teams": [{"heroes": ["1"]}]}, False),
                          ({"teams": [{"heroes": [1]}, {}]}, False), ([], False)):
            path.write_text(json.dumps(doc), encoding="utf-8")
            self.assertIs(today._start_file(path), want, doc)
        self.assertFalse(today._start_file(self.work / "none.json"))

    def test_without_settings(self):
        self.put("sheet", self.sheet)
        code, lines, _err = self.run_main()
        self.assertEqual((code, lines[1:]), (0, [f"  no run: {D1}/legend-trial/legend-2: no settings", "runs: 0 planned; open targets without a recipe: 1"]))

    def test_what_it_refuses(self):
        self.assertEqual(self.run_main()[0], 1)
        self.put("sheet", self.sheet)
        code, _lines, err = self.run_main(now=NOW + DAY)
        self.assertEqual((code, "tools.today sheet --acct one" in err), (1, True))
        self.put("sheet", {k: v for k, v in self.sheet.items() if k != "newest_ms"})
        self.assertEqual(self.run_main()[0], 1)
        self.put("sheet", self.sheet)
        self.put("daily", {**settings(), "version": 1})
        code, _lines, err = self.run_main()
        self.assertEqual((code, "not of version 2" in err), (2, True))
        self.put("daily", settings())
        self.put("ledger", {"version": 9})
        self.assertEqual(self.run_main()[0], 2)
        self.assertFalse((self.today / "one-plan.json").exists())


if __name__ == "__main__":
    unittest.main()
