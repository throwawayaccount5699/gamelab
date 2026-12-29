"""OPT-75: tools.starts write (tools/share_starts.py) on a made-up store, sheet and account (no game data, no battle).

The commands it is held against, `tools.modes` with `--teams share:K` and `--teams FILE`, are run as in tests/test_modes.py: heroes 1-12
with power 100 times the id, artifacts 50-52, Dream Realm levels with the BossIDs 1001-1003, three Dream Hunt fields.
"""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest import mock

from gamelab.paths import REPO_ROOT
from tests import test_modes as world
from tools import modes, primal, records, share_starts, starts

NOW = 1728000000 + 10 * 3600  # 2024-10-04 10:00 UTC
READ = modes.hunt_share_entries
FREE = tuple(range(1, 9))


def fields_of(group):
    if group == 813:  # the hunt's, as in `world.run_hunt`
        return {f: {"free": FREE, "npc": (7,) if f == 2 else (), "npc_squares": (13,) if f == 2 else (), "limits": world.HUNT_LIMITS}
                for f in (1, 2, 3)}
    return {1: {"free": FREE, "npc": (7,), "npc_squares": (13,), "limits": world.NOLIM}}


def realm(date="2024-10-04", level=2, last=3):
    return {"mode": "dream-realm", "date": date, "group": 1, "boss": 1000 + level, "level": level, "levels": 3,
            "next": {"boss": 1001 + level, "level": level + 1} if level < last else None}


def hunt(date="2024-10-04"):
    return {"mode": "dream-hunt", "date": date, "group": 813, "week": 2, "weeks": 5}


def team(heroes, first=1):
    return [["hero", h, first + i, None] for i, h in enumerate(heroes)]


class ShareStarts(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.work = Path(td.name) / "afk-work"
        (self.work / "today").mkdir(parents=True)
        (self.work / "history").mkdir()
        env = mock.patch.dict(os.environ, {"GAMELAB_WORKERS": "1"})  # the scorers of tests/test_modes.py have no worker processes
        env.start()
        self.addCleanup(env.stop)
        self.reads = []
        self.user = N(heroes=[N(tid=h, gs=100 * h) for h in range(1, 13)], voidRent=None)
        self.limits = None  # of every field, in place of `fields_of`'s
        self.hired = {}  # {hero: when its hire ends}
        self.store()
        self.sheet(realm())

    def store(self, *rows):
        """`rows`: (type, group, damage, teams) in list order."""
        path = self.work / "history" / "battles.db"
        path.unlink(missing_ok=True)
        with contextlib.closing(sqlite3.connect(path)) as con, con:
            con.executescript(records.SCHEMA)
            for pos, (type_, group, damage, teams) in enumerate(rows):
                sha = f"{pos:064x}"
                units = [[i, t] for i, t in enumerate(teams, 1)]
                con.execute("INSERT INTO share_lineups VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (type_, 1, sha, None, group, 1, 3, damage, 0, 501, len(units), json.dumps(units),
                             json.dumps([50] + [0] * (len(units) - 1)), "[]"))
                con.execute("INSERT INTO share_sightings VALUES (?,?,?,?,?,?)", (sha, "cap", "s", 1, pos, 5))

    def sheet(self, *rows, **more):
        doc = {"version": 2, "account": "one", "now": NOW - 60, "login_ms": 5000, "login_folder": None, "newest_ms": 5000, "rows": list(rows)}
        (self.work / "today" / "one-sheet.json").write_text(json.dumps({**doc, **more}), encoding="utf-8")

    def read_account(self, folders, pool, key, acct, account_from):
        self.reads.append(account_from)
        return {"user": self.user, "user_ms": 5000}

    def expire(self, acc, when, cfg):
        acc["user"].heroes = [h for h in acc["user"].heroes if self.hired.get(h.tid, when) >= when]

    def run_it(self, *argv, work=None):
        """(exit code, the lines) of `python -m tools.starts write --acct one ARGV`."""
        def limited(cfg, group):
            return {f: {**x, "limits": self.limits or x["limits"]} for f, x in fields_of(group).items()}

        def templates(cfg, tpl_self, rule, group, heroes):
            return {f: {"subs": {}} for f in fields_of(group)}
        work = work or self.work
        text = io.StringIO()
        with contextlib.ExitStack() as stack:
            for p in (mock.patch("gamelab.sim.host.available", return_value=True), mock.patch("gamelab.sim.host.pool", return_value=None),
                      mock.patch("gamelab.sim.host.new_runtime"), mock.patch("gamelab.sim.host.load"),
                      mock.patch("tools.history.history_dir", return_value=self.work / "history"),
                      mock.patch.object(share_starts.capture_coverage, "main_work", return_value=work),
                      mock.patch.object(share_starts.registry, "load", return_value={"one": 5}),
                      mock.patch.object(share_starts.accounts, "read_account", side_effect=self.read_account),
                      mock.patch.object(share_starts.accounts, "leave_out_expired_hires", side_effect=self.expire),
                      mock.patch.object(share_starts.info, "default_folders", return_value=["cap"]),
                      mock.patch.object(share_starts.codec, "request_key", return_value=b""),
                      mock.patch.object(share_starts.lineup, "need_hotupdate_pack"),
                      mock.patch.object(modes, "read_dream_config", return_value=(world.DreamRealmCommand.BOSSES, {})),
                      mock.patch.object(modes, "hunt_fields", side_effect=limited),
                      mock.patch.object(modes, "hunt_templates", side_effect=templates),
                      mock.patch.object(modes, "read_mode_names", return_value={"realm": [{"boss": b, "unit": b - 100} for b in (1002, 1003)]}),
                      mock.patch.object(modes, "read_units", return_value={}), mock.patch.object(modes, "default_rule", return_value=2),
                      mock.patch.object(modes, "round_state", side_effect=lambda acc: (
                          None, {}, {h.tid: b"" for h in acc["user"].heroes}, {50: 1, 51: 1, 52: 1})),
                      mock.patch.object(primal, "config_pets", return_value=lambda heroes: ()),
                      mock.patch("time.time", return_value=NOW),
                      contextlib.redirect_stdout(text), contextlib.redirect_stderr(text)):
                stack.enter_context(p)
            try:
                code = starts.main(["write", "--acct", "one", *argv])
            except SystemExit as e:
                code = e.code
        return code, text.getvalue().splitlines()

    def files(self):
        root = self.work / "modes" / "one"
        return [name for _key, name in sorted(((p.parent.name, p.name.split("-share-")[0], json.loads(p.read_text())["place"]),
                                               p.relative_to(root).as_posix()) for p in root.rglob("*.json"))]

    def short(self):
        """The files, each with the place of its lineup in the list for the ID."""
        return [name.split("-share-")[0] + f" {json.loads((self.work / 'modes' / 'one' / name).read_text())['place']}" for name in self.files()]

    def teams(self, name):
        return json.loads((self.work / "modes" / "one" / name).read_text(encoding="utf-8"))["teams"]

    # ---- which files

    def test_both_days_and_the_level_after(self):
        self.store((1, 1002, 10, [team([1, 2])]), (6, 813, 5, [team([1]), team([2]), team([3])]))
        self.sheet(realm(), hunt(), realm("2024-10-05", level=3), hunt("2024-10-05"), realm("2024-10-06"),
                   {"mode": "dura", "date": "2024-10-04", "unit": "t1"}, {"mode": "dream-realm", "date": "2024-10-05", "why": "no panel"})
        with mock.patch.dict(modes.FETCH_SHARES, {"dream-realm": 1}):
            self.assertEqual(self.run_it(), (0, ["starts: 5 written, 0 kept; targets without a stored shared lineup: 0"]))
        self.assertEqual(self.short(), [
            "starts-2024-10-04/dream-hunt-W2 1", "starts-2024-10-04/dream-realm-L2 1", "starts-2024-10-04/dream-realm-L3 1",
            "starts-2024-10-05/dream-hunt-W2 1", "starts-2024-10-05/dream-realm-L3 1"])
        self.assertRegex(self.files()[0], r"/dream-hunt-W2-share-[0-9a-f]{8}\.json$")
        self.assertEqual(self.reads, ["none"])

    def realm_store(self, *teams, boss=1002):
        kind = modes.FETCH_SHARES["dream-realm"]
        self.store(*((kind, boss, 100 - i, [t]) for i, t in enumerate(teams)))
        self.sheet(realm(last=2))

    def test_no_stored_lineup(self):
        primal_lord = {"mode": "primal-lord", "date": "2024-10-04", "boss": 1, "group": 900}
        self.sheet(hunt(), primal_lord)
        end = "targets without a stored shared lineup: 2 (from examples 0, the strongest heroes 0, no start 2)"
        self.assertEqual(self.run_it(), (0, [f"starts: 0 written, 0 kept; {end}"]))
        self.assertEqual((self.files(), self.reads), ([], []))  # nothing to map, so no capture is read
        (self.work / "history" / "battles.db").unlink()
        self.assertEqual(self.run_it()[1], [f"starts: 0 written, 0 kept; {end}"])

    def test_how_many(self):
        self.realm_store(*(team([h, h + 1]) for h in (1, 2, 3, 4)))
        self.run_it()
        self.assertEqual(len(self.files()), 3)
        self.assertEqual(self.run_it("--share", "9"), (0, ["starts: 1 written, 3 kept; targets without a stored shared lineup: 0"]))
        self.assertEqual(len(self.files()), 4)  # more than what is stored
        for bad in ("0", "-1", "x", "1.5"):
            self.assertEqual(self.run_it("--share", bad)[0], 2, bad)

    def test_a_file_that_is_there_is_kept(self):
        self.realm_store(team([1, 2]), team([3, 4]))
        self.run_it("--share", "1")
        file = self.work / "modes" / "one" / self.files()[0]
        file.write_text('{"place": 1}', encoding="utf-8")  # changed by hand, to a shape that has no team
        self.assertEqual(self.run_it("--share", "2")[1], ["starts: 1 written, 1 kept; targets without a stored shared lineup: 0"])
        self.assertEqual((file.read_text(encoding="utf-8"), len(self.files())), ('{"place": 1}', 2))
        self.reads.clear()
        for share in ("2", "3"):  # all there are is there: no capture is read again
            self.assertEqual(self.run_it("--share", share)[1], ["starts: 0 written, 2 kept; targets without a stored shared lineup: 0"])
        self.assertEqual(self.reads, [])

    def test_a_newer_list_moves_the_places(self):
        def heroes():
            return sorted(self.teams(name)[0]["heroes"] for name in self.files())
        self.realm_store(team([1, 2]), team([3, 4]))
        self.run_it()
        self.realm_store(team([5, 6]), team([1, 2]), team([3, 4]))
        self.assertEqual(self.run_it()[1], ["starts: 1 written, 2 kept; targets without a stored shared lineup: 0"])
        self.assertEqual(heroes(), [[1, 2], [3, 4], [5, 6]])
        self.realm_store(team([8, 9]), team([5, 6]), team([1, 2]), team([3, 4]))
        self.assertEqual(self.run_it()[1], ["starts: 1 written, 2 kept; targets without a stored shared lineup: 0"])
        self.assertEqual(heroes(), [[1, 2], [3, 4], [5, 6], [8, 9]])

    def test_what_was_passed_over_is_not_tried_again(self):
        self.realm_store(*(team([h, h]) for h in (1, 2, 3, 4)))
        end = "targets without a stored shared lineup: 0 (from examples 0, the strongest heroes 1, no start 0)"
        self.assertEqual(self.run_it()[1][-1], f"starts: 1 written, 0 kept; {end}")
        self.assertEqual(self.run_it()[1], [f"starts: 0 written, 1 kept; {end}"])
        self.assertEqual(len(self.reads), 1)
        self.sheet(realm(last=2), login_ms=6000)  # another roster may take them
        self.assertEqual(len(self.run_it()[1]), 6)  # four, the other login of this fake, and the last line
        self.assertEqual(len(self.reads), 2)

    # ---- which team

    def test_a_hero_that_the_account_lacks_and_a_lineup_that_does_not_map(self):
        twice = team([5, 5])
        self.realm_store(team([1, 99]), twice, team([3, 4]), team([5, 6]))
        code, lines = self.run_it("--share", "2")
        self.assertEqual((code, lines[-1]), (0, "starts: 2 written, 0 kept; targets without a stored shared lineup: 0"))
        self.assertIn("share:2 is passed over", lines[0])
        self.assertEqual(self.short(), [f"starts-2024-10-04/dream-realm-L2 {n}" for n in (1, 3)])
        self.assertEqual(self.teams(self.files()[0]), [{"heroes": [1, 12], "squares": [1, 2], "artifact": 50}])
        notes = json.loads((self.work / "modes" / "one" / self.files()[0]).read_text(encoding="utf-8"))["notes"]
        self.assertEqual(notes, ["field 1: hero 99 not owned: replaced by hero 12 on square 2"])

    def test_two_lineups_that_become_one_team(self):
        self.realm_store(team([1, 98]), team([1, 99]), [["hero", 97, 2, None], ["hero", 1, 1, None]], team([98, 1]), team([3, 4]))
        code, lines = self.run_it("--share", "2")
        self.assertEqual((code, len(lines), lines[-1]), (0, 3, "starts: 2 written, 0 kept; targets without a stored shared lineup: 0"))
        self.assertIn("share:2 is passed over: its team is the one of another file", lines[0])
        self.assertEqual(self.short(), [f"starts-2024-10-04/dream-realm-L2 {n}" for n in (1, 4)])  # the same heroes on other squares are another start
        code, lines = self.run_it()  # held against the files that are there
        self.assertEqual((lines, len(self.files())), (["starts: 1 written, 2 kept; targets without a stored shared lineup: 0"], 3))

    def test_the_realm_file_is_the_team_of_share_k(self):
        kind = modes.FETCH_SHARES["dream-realm"]
        self.store((kind, 1003, 10, [team([1, 99, 3])]), (kind, 1003, 20, [team([4, 7, 6], first=4)]), (kind, 1001, 5, [team([8], first=13) + team([9])]))
        self.sheet(realm("2026-12-08", level=3), now=NOW)
        self.run_it()
        self.assertEqual(len(self.files()), 3)
        for k, name in enumerate(self.files(), 1):
            out = [str(self.work / f"{kind_}.json") for kind_ in ("share", "file")]
            for teams, path in zip((f"share:{k}", str(self.work / "modes" / "one" / name)), out):
                code, _, err = world.run_climb(
                    ["--level", "3", "--search", "climb", "--seeds", "2", "--budget", "0", "--teams", teams, "--out", path], lim=world.NOLIM,
                    extra_patches=(mock.patch.object(modes, "hunt_share_entries", READ),
                                   mock.patch("tools.history.history_dir", return_value=self.work / "history")))
                self.assertEqual(code, 0, err)
            by_share, by_file = (json.loads(Path(p).read_text(encoding="utf-8"))["teams"] for p in out)
            self.assertEqual(by_share, by_file)
            self.assertEqual(by_share, self.teams(name))

    def test_the_hunt_file_is_the_team_of_share_k(self):
        self.store((6, 813, 5, [team([1, 99]), team([3])]),  # not one team for each field: not in the list
                   (6, 813, 5, [team([1, 99]), team([3], first=13) + team([7]), team([5, 6])]), (6, 813, 5, [team([3]), team([4]), team([5])]))
        self.sheet(hunt())
        self.run_it()
        self.assertEqual(self.short(), [f"starts-2024-10-04/dream-hunt-W2 {n}" for n in (1, 2)])
        for k, name in enumerate(self.files(), 1):
            got = []
            for teams in (f"share:{k}", str(self.work / "modes" / "one" / name)):
                path = str(self.work / "r.json")
                code, _, err = world.run_hunt(
                    ["--date", "2026-12-18", "--seeds", "2", "--budget", "0", "--teams", teams, "--out", path],
                    extra_patches=(mock.patch.object(modes, "read_hunt_config", return_value=({50: (3, 0, 0)}, {3: {
                        w: (813, 1, 0) for w in range(1, 30)}})), mock.patch.object(modes, "hunt_time_limit", return_value=10 ** 6),
                                   mock.patch("tools.history.history_dir", return_value=self.work / "history")))
                self.assertEqual(code, 0, err)
                got.append(json.loads(Path(path).read_text(encoding="utf-8"))["start"]["teams"])
            self.assertEqual(got[0], got[1])
            self.assertEqual(got[0], self.teams(name))

    def test_primal_lord(self):
        kind = share_starts.primal_starts.SHARE_TYPE
        self.store((kind, 900, 5, [[*team([1, 99]), ["pet", 70, 5, None], ["sub", 71, 6, None]]]))
        self.sheet({"mode": "primal-lord", "date": "2024-10-04", "boss": 1, "group": 900})
        self.assertEqual(self.run_it(), (0, ["starts: 1 written, 0 kept; targets without a stored shared lineup: 0"]))
        self.assertEqual(self.short(), ["starts-2024-10-04/primal-lord-B1 1"])
        file = self.work / "modes" / "one" / self.files()[0]
        self.assertEqual(self.teams(self.files()[0]), [{"heroes": [1, 12], "squares": [1, 2], "artifact": 50, "pet_squares": [5, 6]}])
        self.assertEqual(primal.file_pets(file), [5, 6])
        self.assertEqual(modes.hunt_read_teams(file, 1, {1: b"", 12: b""}, {50: 1}, [(7,)]), [((1, 12), (1, 2), 50)])
        self.store((kind, 900, 5, [[*team([1, 99]), ["pet", 70, 5, None], ["sub", 71, 6, None]]]),
                   (kind, 900, 4, [[*team([1, 99]), ["pet", 70, 4, None], ["sub", 71, 6, None]]]))  # the pet on another square
        self.assertEqual(self.run_it()[1], ["starts: 1 written, 1 kept; targets without a stored shared lineup: 0"])

    def test_the_login_that_goes_to_the_pc(self):
        self.realm_store(team([1, 2]))
        self.sheet(realm(last=2), login_folder="/w/fetch-1", login_ms=4000)
        self.assertIn("not of the one that goes to the PC", self.run_it()[1][0])
        self.sheet(realm("2024-10-05", last=2), login_ms=None)
        self.assertEqual(len(self.run_it()[1]), 1)
        self.assertEqual(self.reads, [["/w/fetch-1"], "auto"])

    def test_a_hire_that_is_over_tomorrow(self):
        self.realm_store(team([1, 12]))
        self.sheet(realm("2024-10-05", last=2), realm(last=2))
        self.hired = {12: NOW + 3600}
        self.run_it()
        self.assertEqual([self.teams(name)[0]["heroes"] for name in self.files()], [[1, 12], [1, 11]])

    # ---- a start for every Dream Realm level

    def examples(self, *teams, date="2024-09-26", unit=902, more=()):
        """The examples file: `teams` as boards 1, 2, ... of `date`, and the rows `more`."""
        path = self.work / "learn" / "examples" / "dream-realm.jsonl"
        path.unlink(missing_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"mode": "dream-realm", "boss": "x", "boss_units": [unit], "phase": "endless", "date": date, "picture": f"{date}.png",
                 "board": n, "units": t, "artifact": 51, "whose": "other"} for n, t in enumerate(teams, 1)]
        path.write_text("".join(json.dumps(r) + "\n" for r in [*rows, *more]), encoding="utf-8")
        return rows

    def kinds(self):
        """{the file's name without the hash of an entry: how many}"""
        names = [p.stem for p in (self.work / "modes" / "one").rglob("*.json")]
        return {k: sum(n.startswith(k) for n in names) for k in sorted({n.rsplit("-", 1)[0] if n[-9] == "-" and "strongest" not in n else n for n in names})}

    def docs(self, kind):
        found = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((self.work / "modes" / "one").rglob(f"*-{kind}*.json"))]
        return sorted(found, key=lambda d: d.get("board", 0))

    TEN = [team([h, h + 1]) for h in range(1, 6)] + [team([h, h + 1], first=3) for h in range(1, 6)]

    def test_enough_shares_need_no_example(self):
        self.examples(*self.TEN)
        self.realm_store(team([1, 2]), team([3, 4]), team([5, 6]), team([8, 9]))
        self.assertEqual(self.run_it(), (0, ["starts: 3 written, 0 kept; targets without a stored shared lineup: 0"]))
        self.assertEqual(self.kinds(), {"dream-realm-L2-share": 3})
        self.assertEqual({d["kind"] for d in self.docs("share")}, {"share"})

    def test_examples_fill_up(self):
        self.examples(*self.TEN)
        self.realm_store(team([10, 11]))
        self.assertEqual(self.run_it(), (0, ["starts: 3 written, 0 kept; targets without a stored shared lineup: 0"]))
        self.assertEqual(self.kinds(), {"dream-realm-L2-example": 2, "dream-realm-L2-share": 1})
        self.assertEqual([{k: d.get(k) for k in ("kind", "board", "date", "place")} for d in self.docs("example")],
                         [{"kind": "example", "board": n, "date": "2024-09-26", "place": None} for n in (1, 2)])
        self.assertEqual(self.docs("example")[0]["teams"], [{"heroes": [1, 2], "squares": [1, 2], "artifact": 51}])
        self.reads.clear()
        self.assertEqual(self.run_it(), (0, ["starts: 0 written, 3 kept; targets without a stored shared lineup: 0"]))
        self.assertEqual(self.reads, [])

    def test_an_example_that_is_there_counts_first(self):
        """The boards in another order: K more than before writes one file, not K."""
        def names():
            return {p.name for p in (self.work / "modes" / "one").rglob("*-example-*.json")}
        self.examples(*self.TEN)
        self.run_it("--share", "3")
        before = names()
        self.examples(*self.TEN[::-1])
        self.run_it("--share", "4")
        self.assertEqual((len(before), len(names()), before <= names()), (3, 4, True))

    def test_examples_when_no_shared_team_maps(self):
        """As many shared teams as asked for, and none of them can be used: the examples come in the same call, and no strongest heroes."""
        self.realm_store(team([5, 5]), team([6, 6]), team([7, 7]))
        self.examples(*self.TEN)
        self.assertEqual(self.run_it("--share", "3")[1][-1],
                         "starts: 3 written, 0 kept; targets without a stored shared lineup: 0 (from examples 1, the strongest heroes 0, no start 0)")
        self.assertEqual(self.kinds(), {"dream-realm-L2-example": 3})
        self.assertIn("starts: 0 written, 3 kept", self.run_it("--share", "3")[1][-1])

    def test_no_share_and_examples(self):
        self.examples(team([97, 98]), *self.TEN, more=[{**r, "date": "2024-09-18", "picture": "old.png"} for r in self.examples(team([11, 12]))])
        self.realm_store()
        end = "targets without a stored shared lineup: 1 (from examples 1, the strongest heroes 0, no start 0)"
        self.assertEqual(self.run_it(), (0, [f"starts: 3 written, 0 kept; {end}"]))
        self.assertEqual([d["board"] for d in self.docs("example")], [2, 3, 4])  # whose heroes are owned, of the newest day
        self.assertEqual(self.run_it(), (0, [f"starts: 0 written, 3 kept; {end}"]))
        self.user.heroes = [h for h in self.user.heroes if h.tid != 2]  # another roster has another order: what is there counts
        self.sheet(realm(last=2), login_ms=6000)
        self.assertEqual((self.run_it()[1], len(self.docs("example"))), ([f"starts: 0 written, 3 kept; {end}"], 3))

    def test_an_example_that_is_passed_over(self):
        self.limits = {**world.NOLIM, "count": (2, "equal")}
        self.examples(team([3]), team([1, 99]), team([1, 98]), team([4, 5]))  # too few heroes; two that become one team
        self.realm_store()
        code, lines = self.run_it("--share", "2")
        self.assertEqual((code, [line.split(" L2: ")[1] for line in lines[:-1]]), (0, [
            "example board 1 of 2024-09-26 is passed over: share entry: field 1 holds 1 heroes after the fill, the field needs 2"]))
        self.assertEqual([d["board"] for d in self.docs("example")], [2, 4])
        code, lines = self.run_it()
        self.assertEqual((code, [line.split(" L2: ")[1] for line in lines[:-1]]), (0, [
            "example board 3 of 2024-09-26 is passed over: its team is the one of another file"]))
        self.reads.clear()
        end = "targets without a stored shared lineup: 1 (from examples 1, the strongest heroes 0, no start 0)"
        self.assertEqual((self.run_it()[1], self.reads), ([f"starts: 0 written, 2 kept; {end}"], []))  # their IDs are kept

    def test_the_strongest_heroes(self):
        self.realm_store()
        end = "targets without a stored shared lineup: 1 (from examples 0, the strongest heroes 1, no start 0)"
        self.assertEqual(self.run_it(), (0, [f"starts: 1 written, 0 kept; {end}"]))
        doc = self.docs("strongest")[0]
        self.assertEqual((doc["kind"], doc["teams"]), ("strongest", [{"heroes": [12, 11, 10, 9, 8], "squares": [1, 2, 3, 4, 5], "artifact": 0}]))
        self.reads.clear()
        self.assertEqual((self.run_it()[1], self.reads), ([f"starts: 0 written, 1 kept; {end}"], []))
        self.realm_store(team([1, 2]))  # shares come later
        self.assertEqual(self.run_it()[1], ["starts: 1 written, 0 kept; targets without a stored shared lineup: 0"])
        self.assertEqual(self.kinds(), {"dream-realm-L2-share": 1, "dream-realm-L2-strongest": 1})

    def test_the_climb_takes_the_files(self):
        self.examples(team([1, 99]))
        self.sheet(realm("2026-12-08", level=3), now=NOW)
        with mock.patch.object(share_starts, "examples", return_value=[]):
            self.run_it()
        self.run_it()
        self.examples(team([1, 99]), unit=903)
        self.run_it()
        self.assertEqual(self.kinds(), {"dream-realm-L3-example": 1, "dream-realm-L3-strongest": 1})
        for path in (self.work / "modes" / "one").rglob("*.json"):
            out = str(self.work / "climb.json")
            code, _, err = world.run_climb(["--level", "3", "--search", "climb", "--seeds", "2", "--budget", "0", "--teams", str(path), "--out", out],
                                           lim=world.NOLIM, extra_patches=())
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(Path(out).read_text(encoding="utf-8"))["teams"], json.loads(path.read_text(encoding="utf-8"))["teams"])

    def test_a_file_made_by_hand(self):
        self.realm_store()
        folder = self.work / "modes" / "one" / "starts-2024-10-04"
        folder.mkdir(parents=True)
        (folder / "dream-realm-L2-mine.json").write_text('{"teams": [{"heroes": [1]}]}', encoding="utf-8")
        self.assertEqual(self.run_it(), (0, ["starts: 0 written, 0 kept; targets without a stored shared lineup: 1"]))
        self.assertEqual((self.kinds(), self.reads), ({"dream-realm-L2-mine": 1}, []))

    def test_fewer_heroes_than_the_field_takes(self):
        self.realm_store()
        self.user.heroes = self.user.heroes[:3]
        self.run_it()
        self.assertEqual(self.docs("strongest")[0]["teams"][0]["heroes"], [3, 2, 1])
        for p in (self.work / "modes").rglob("*.json"):
            p.unlink()
        self.limits = {**world.NOLIM, "count": (4, "equal")}
        self.reads.clear()
        code, lines = self.run_it()
        self.assertIn("no start from the strongest heroes: share entry: field 1 holds 3 heroes after the fill, the field needs 4", lines[0])
        end = "targets without a stored shared lineup: 1 (from examples 0, the strongest heroes 0, no start 1)"
        self.assertEqual((code, lines[1:], self.kinds()), (0, [f"starts: 0 written, 0 kept; {end}"], {}))
        self.assertEqual((self.run_it()[1], len(self.reads)), (lines[1:], 1))
        self.limits = {**world.NOLIM, "count": (2, "less_equal")}
        self.sheet(realm(last=2), login_ms=6000)
        self.run_it()
        self.assertEqual(self.docs("strongest")[0]["teams"][0]["heroes"], [3, 2])

    def test_an_examples_file_that_cannot_be_read(self):
        self.examples(*self.TEN)
        (self.work / "learn" / "examples" / "dream-realm.jsonl").write_text("{}\n", encoding="utf-8")
        self.realm_store(team([1, 2]))
        code, lines = self.run_it()
        self.assertEqual((code, len(lines), lines[-1]), (0, 2, "starts: 1 written, 0 kept; targets without a stored shared lineup: 0"))
        self.assertIn("examples: dream-realm.jsonl, line 1:", lines[0])
        self.examples(*self.TEN, unit=5)  # of another boss
        self.assertEqual(self.run_it()[1], ["starts: 0 written, 1 kept; targets without a stored shared lineup: 0"])

    def test_the_other_modes_take_no_example(self):
        self.examples(*self.TEN)
        self.store((6, 813, 5, [team([1]), team([2]), team([3])]))
        self.sheet(hunt(), {"mode": "primal-lord", "date": "2024-10-04", "boss": 1, "group": 900})
        end = "targets without a stored shared lineup: 1 (from examples 0, the strongest heroes 0, no start 1)"
        self.assertEqual(self.run_it(), (0, [f"starts: 1 written, 0 kept; {end}"]))
        self.assertEqual(self.kinds(), {"dream-hunt-W2-share": 1})

    def test_the_other_modes_take_no_strongest_heroes(self):
        """Also when the one shared team does not map."""
        self.store((6, 813, 5, [team([1, 1]), team([2]), team([3])]))
        self.sheet(hunt())
        code, lines = self.run_it()
        self.assertIn("share:1 is passed over", lines[0])
        self.assertEqual((code, lines[1:], self.files()),
                         (0, ["starts: 0 written, 0 kept; targets without a stored shared lineup: 0 (from examples 0, the strongest heroes 0, no start 1)"], []))

    # ---- what stops it

    def test_no_sheet_of_today(self):
        again = "python -m tools.today sheet --acct one"
        for more in ({"now": NOW - 86400}, {"version": 1}, {"account": "two"}):
            self.sheet(realm(), **more)
            code, lines = self.run_it()
            self.assertEqual((code, lines[0][-len(again):]), (1, again), more)
        (self.work / "today" / "one-sheet.json").unlink()
        self.assertEqual(self.run_it(), (1, [f"starts: no sheet file: {again}"]))

    def test_a_folder_inside_the_repository(self):
        self.realm_store(team([1, 2]))
        with mock.patch.object(share_starts, "read_sheet", return_value={"rows": [realm()]}):
            code, lines = self.run_it(work=REPO_ROOT / "never")
        self.assertEqual((code, self.reads, (REPO_ROOT / "never").exists()), (2, [], False), lines)

    def test_bad_use(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
            starts.main(["write"])
        self.assertEqual(e.exception.code, 2)
        with mock.patch.object(share_starts.registry, "load", return_value={}), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(starts.main(["write", "--acct", "one"]), 2)
        self.realm_store(team([1, 2]))
        self.read_account = mock.Mock(side_effect=share_starts.registry.AccountError("no login"))
        self.assertEqual(self.run_it(), (2, ["starts: no login"]))


if __name__ == "__main__":
    unittest.main()
