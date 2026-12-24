"""ENV-4 part 2, step P2-1: `tools.played`, the after-battle check.

Hand-built objects only (`types.SimpleNamespace`, made-up uids, ids and squares). The property test on the work folder
skips without it, its request key or its pack."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool

from tools import modes, played

U1, U2, U3 = 11111111, 22222222, 33333333
DAY0 = 20000 * 86400            # 00:00 UTC of a made-up day, seconds
T_BATTLE = (DAY0 + 3600) * 1000  # reply times, ms
T_PANEL = (DAY0 + 3700) * 1000
KEY = b"0123456789abcdef"


# --- hand-built messages ----------------------------------------------------------------------------------------------

def a_round(heroes, subs=(), art=None):
    """One round whose `Input.self` holds `heroes` [(hero, square)], `subs` [(hero, tid, square)] and an artifact."""
    units = [NS(slotID=q, unitKey=NS(WhichOneof=lambda _: "player", player=NS(hid=h))) for h, q in heroes]
    for h, tid, q in subs:
        sup = NS(HasField=lambda n: n == "player", player=NS(hid=h))
        units.append(NS(slotID=q, unitKey=NS(WhichOneof=lambda _: "subordinate",
                                             subordinate=NS(superior=sup, tid=tid))))
    return NS(Input=NS(self=NS(slotUnits=units, fairies=[NS(fairyID=art)] if art else [])))


def an_out(rounds, entries=(), result=1, damage=0):
    """A BtOutput: `entries` [(killed, cost ms, points)] are the Dream Hunt entries of its rounds."""
    return NS(rounds=list(rounds), result=result, damage=damage,
              ext=NS(bossRace=NS(entries=[NS(isKilled=k, costMs=c, point=p) for k, c, p in entries])))


def a_data(uid, mode=94, seed=7):
    return NS(mode=mode, seed=seed, self=NS(players=[NS(uid=uid)] if uid else []))


def a_reply(ms, module=None, body=None, inner=None, battles=()):
    m = NS(DESCRIPTOR=NS(full_name="cs.Dn"), svrMs=ms, WhichOneof=lambda _: module, battles=list(battles))
    if module:
        setattr(m, module, NS(WhichOneof=lambda _: body, **{body: inner}))
    return m


def a_battle(ms, uid, out, record=None, mode=94, path=".bossRace.autoBattle.autoBattle", seed=7):
    """A `bossRace.autoBattle` reply holding one battle; `record` is (kills, cost ms, points) or None."""
    rec = NS(killCount=record[0], totalCostMs=record[1], totalPoint=record[2]) if record else None
    inner = NS(HasField=lambda n: n == "record" and rec is not None, record=rec)
    return a_reply(ms, "bossRace", "autoBattle", inner, [(path, a_data(uid, mode, seed), out)])


def a_panel(ms, left, stamp):
    return a_reply(ms, "bossRace", "openPanel", NS(battleCD=NS(leftTimes=left, lastRefreshTs=stamp)))


def a_login(ms, uid):
    """A login reply (`conn.login`) of `uid`, as `tools.accounts.reply_uid` reads it."""
    return a_reply(ms, "conn", "login", NS(user=NS(uid=uid)))


ROUND = a_round([(11, 1), (12, 2)], subs=[(11, 901, 5)], art=70)
TEAM = {"heroes": [11, 12], "squares": [1, 2, 5], "artifact": 70}


def recorded(*rounds):
    out = an_out(rounds)
    return [modes.recorded_team(out, k) for k in range(len(rounds))]


def teams(*rows):
    return [(tuple(r["heroes"]), tuple(r["squares"]) if "squares" in r else None, r.get("artifact", 0)) for r in rows]


# --- the comparison ---------------------------------------------------------------------------------------------------

class Compare(unittest.TestCase):
    def test_equal(self):
        self.assertEqual(played.compare(recorded(ROUND), teams(TEAM)), [[]])

    def test_fewer_rounds_than_teams(self):
        self.assertEqual(played.compare(recorded(ROUND), teams(TEAM, TEAM)), [[], [played.NO_ROUND]])

    def test_more_rounds_than_teams(self):
        self.assertEqual(played.compare(recorded(ROUND, ROUND), teams(TEAM)), [[], [played.NO_TEAM]])

    def test_extra_unit_squares_in_another_order(self):
        rnd = a_round([(11, 1), (12, 2)], subs=[(11, 901, 5), (12, 902, 6)])
        team = {"heroes": [11, 12], "squares": [1, 2, 6, 5]}
        self.assertEqual(played.compare(recorded(rnd), teams(team)), [[]])

    def test_one_extra_unit_square_different(self):
        rnd = a_round([(11, 1), (12, 2)], subs=[(11, 901, 5), (12, 902, 6)])
        team = {"heroes": [11, 12], "squares": [1, 2, 5, 7]}
        self.assertEqual(played.compare(recorded(rnd), teams(team)), [[played.SUB_SQ]])

    def test_no_artifact_on_both_sides(self):
        rnd = a_round([(11, 1)])
        self.assertEqual(played.compare(recorded(rnd), teams({"heroes": [11], "squares": [1]})), [[]])
        self.assertEqual(played.compare(recorded(rnd), teams({"heroes": [11], "squares": [1], "artifact": 0})), [[]])

    def test_artifact_0_in_the_file_one_recorded(self):
        team = dict(TEAM, artifact=0)
        self.assertEqual(played.compare(recorded(ROUND), teams(team)), [[played.ARTIFACT]])

    def test_team_without_squares_same_heroes_in_another_order(self):
        team = {"heroes": [12, 11], "artifact": 70}
        self.assertEqual(played.compare(recorded(ROUND), teams(team)), [[]])

    def test_heroes_differ(self):
        team = {"heroes": [11, 13], "squares": [1, 2, 5], "artifact": 70}
        self.assertEqual(played.compare(recorded(ROUND), teams(team)), [[played.HEROES]])

    def test_hero_squares_differ(self):
        team = {"heroes": [11, 12], "squares": [2, 1, 5], "artifact": 70}
        self.assertEqual(played.compare(recorded(ROUND), teams(team)), [[played.HERO_SQ]])


# --- the file ---------------------------------------------------------------------------------------------------------

class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def write(self, name, text):
        path = self.tmp / name
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))
        return path


class WantTeams(Temp):
    def test_reads_the_teams_list(self):
        path = self.write("w.json", {"teams": [TEAM, {"heroes": [13]}], "other": 1})
        self.assertEqual(played.want_teams(path), [((11, 12), (1, 2, 5), 70), ((13,), None, 0)])

    def bad(self, doc, word):
        path = self.write("w.json", doc)
        with self.assertRaises(ValueError) as e:
            played.want_teams(path)
        self.assertIn(word, str(e.exception))

    def test_a_hero_listed_twice(self):
        self.bad({"teams": [{"heroes": [11, 11], "squares": [1, 2]}]}, "listed twice")

    def test_squares_shorter_than_heroes(self):
        self.bad({"teams": [{"heroes": [11, 12], "squares": [1]}]}, "1 squares for 2 heroes")

    def test_not_json(self):
        self.bad("{not json", "not JSON")

    def test_no_teams_list(self):
        self.bad({"team": []}, "no top-level `teams` list")
        self.bad([TEAM], "no top-level `teams` list")

    def test_missing_file(self):
        with self.assertRaises(ValueError) as e:
            played.want_teams(self.tmp / "none.json")
        self.assertIn("no such file", str(e.exception))

    def test_values_that_are_not_integers(self):
        self.bad({"teams": [{"heroes": ["11"]}]}, "must be integers")
        self.bad({"teams": [{"heroes": [11], "squares": [1.5]}]}, "must be integers")
        self.bad({"teams": [{"heroes": [11], "artifact": "70"}]}, "must be integers")
        self.bad({"teams": [{"heroes": [True]}]}, "must be integers")

    def test_no_id_in_the_message(self):
        path = self.write("w.json", {"teams": [{"heroes": [987654, 987654]}]})
        with self.assertRaises(ValueError) as e:
            played.want_teams(path)
        self.assertNotIn("987654", str(e.exception))


# --- reading the streams ----------------------------------------------------------------------------------------------

class Streams(Temp):
    """Capture folders with empty `*_dn.bin` files; `self.msgs` maps a stream's name to its hand-built replies."""

    def setUp(self):
        super().setUp()
        self.msgs = {}

    def folder(self, name, **streams):
        d = self.tmp / name
        d.mkdir()
        for stream, msgs in streams.items():
            (d / f"{stream}_dn.bin").write_bytes(b"")
            self.msgs[f"{name}/{stream}_dn.bin"] = msgs
        return d

    def messages(self, stream, pool, key, type_name):
        self.assertEqual(type_name, "cs.Dn")
        got = self.msgs[f"{Path(stream).parent.name}/{Path(stream).name}"]
        if isinstance(got, Exception):
            raise got
        yield from got

    def read(self, folders, mode=94):
        return played.read_events(folders, object(), KEY, mode, messages=self.messages,
                                  battles_of=lambda m: m.battles)


class ReadEvents(Streams):
    def test_battles_and_panels_in_read_order(self):
        out = an_out([ROUND])
        d = self.folder("a", s1=[a_panel(T_BATTLE - 5000, 3, DAY0), a_battle(T_BATTLE, U1, out, record=(1, 2000, 30)),
                                 a_panel(T_PANEL, 2, DAY0)])
        battles, panels, skipped = self.read([d])
        self.assertEqual(skipped, 0)
        self.assertEqual([(b.ms, b.uid, b.out) for b in battles], [(T_BATTLE, U1, out)])
        self.assertEqual((battles[0].record.killCount, battles[0].record.totalCostMs, battles[0].record.totalPoint),
                         (1, 2000, 30))
        self.assertEqual([(p.ms, p.left, p.stamp) for p in panels], [(T_BATTLE - 5000, 3, DAY0), (T_PANEL, 2, DAY0)])
        self.assertLess(panels[0].order, battles[0].order)
        self.assertLess(battles[0].order, panels[1].order)

    def test_a_panel_reply_carries_the_one_uid_of_its_stream(self):
        out = an_out([ROUND])
        d = self.folder("a", s1=[a_panel(T_PANEL, 1, DAY0), a_battle(T_BATTLE, U1, out)],
                        s2=[a_login(T_BATTLE, U2), a_panel(T_PANEL, 2, DAY0)],
                        s3=[a_panel(T_PANEL, 3, DAY0)],
                        s4=[a_login(T_BATTLE, U1), a_panel(T_PANEL, 4, DAY0), a_battle(T_BATTLE, U2, out)],
                        s5=[a_login(T_BATTLE, U1), a_panel(T_PANEL, 5, DAY0), a_battle(T_BATTLE, U1, out)],
                        s6=[a_panel(T_PANEL, 6, DAY0), a_battle(T_BATTLE, U2, out, mode=14)],
                        s7=[a_panel(T_PANEL, 7, DAY0), a_battle(T_BATTLE, U2, out, path=".openPanel.btrecord")])
        _, panels, _ = self.read([d])
        self.assertEqual({p.left: p.uid for p in panels}, {1: U1, 2: U2, 3: None, 4: None, 5: U1, 6: None, 7: None})

    def test_a_battle_in_a_btrecord_path_is_not_counted(self):
        out = an_out([ROUND])
        d = self.folder("a", s1=[a_battle(T_BATTLE, U2, out, path=".bossRace.openPanel.btrecord.data")])
        self.assertEqual(self.read([d]), ([], [], 0))

    def test_another_mode_is_not_counted(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]), mode=14)])
        self.assertEqual(self.read([d]), ([], [], 0))
        self.assertEqual(len(self.read([d], mode=14)[0]), 1)

    def test_a_battle_with_no_own_player_is_counted_and_skipped(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, None, an_out([ROUND]))])
        self.assertEqual(self.read([d]), ([], [], 1))

    def test_a_battle_outside_the_auto_battle_reply_has_no_record(self):
        m = a_reply(T_BATTLE, "stage", "endBattle", NS(), [(".stage.endBattle", a_data(U1), an_out([ROUND]))])
        d = self.folder("a", s1=[m])
        self.assertIsNone(self.read([d])[0][0].record)

    def test_an_auto_battle_reply_without_its_record(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        self.assertIsNone(self.read([d])[0][0].record)

    def test_a_push_is_skipped(self):
        push = NS(DESCRIPTOR=NS(full_name="push.Push"))
        d = self.folder("a", s1=[push, a_battle(T_BATTLE, U1, an_out([ROUND]))])
        self.assertEqual(len(self.read([d])[0]), 1)

    def test_a_stream_that_is_not_a_gate_stream_is_skipped(self):
        d = self.folder("a", s1=ValueError("not a gate stream"), s2=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        battles, panels, skipped = self.read([d])
        self.assertEqual((len(battles), panels, skipped), (1, [], 0))

    def test_a_stream_of_other_bytes_through_the_real_reader(self):
        """`lineup._messages` itself on a file that is no gate stream: nothing is read and nothing is raised."""
        pool = descriptor_pool.DescriptorPool()
        for package, name in (("cs", "Dn"), ("push", "Push")):
            f = descriptor_pb2.FileDescriptorProto(name=f"{package}.proto", package=package, syntax="proto3")
            f.message_type.add(name=name)
            pool.Add(f)
        d = self.tmp / "other"
        d.mkdir()
        (d / "1_dn.bin").write_bytes(b"\x00\x00\x00\x05hello\xff\xff\xff\xff not a frame")
        (d / "2_dn.bin").write_bytes(b"\x16\x03\x01")
        self.assertEqual(played.read_events([d], pool, KEY, 94), ([], [], 0))

    def test_no_events_from_a_stream_that_fails_part_way(self):
        def broken(stream, pool, key, type_name):
            yield a_battle(T_BATTLE, U1, an_out([ROUND]))
            raise ValueError("cut")
        d = self.folder("a", s1=[])
        self.assertEqual(played.read_events([d], object(), KEY, 94, messages=broken,
                                            battles_of=lambda m: m.battles), ([], [], 0))


# --- the report and the command ---------------------------------------------------------------------------------------

class Main(Streams):
    """`played.main` on a made-up work folder: two registered accounts, hand-built replies in place of the streams."""

    def setUp(self):
        super().setUp()
        self.work = self.tmp / "work"
        (self.work / "keys").mkdir(parents=True)
        for name, uid in (("one", U1), ("two", U2)):
            (self.work / "keys" / f"{name}.uid").write_text(f"{uid}\n", encoding="utf-8", newline="\n")

    def run_main(self, *argv):
        real = played.read_events

        def read(folders, pool, key, mode):
            return real(folders, pool, key, mode, messages=self.messages, battles_of=lambda m: m.battles)

        out, err = io.StringIO(), io.StringIO()
        before = dict(os.environ)
        with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}), \
                mock.patch.object(played, "_pool_key", return_value=(object(), KEY)), \
                mock.patch.object(played, "read_events", read), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = played.main([str(a) for a in argv])
            except SystemExit as e:
                code = e.code
        self.assertEqual(dict(os.environ), before)
        return code, out.getvalue().splitlines(), err.getvalue()

    def want(self, *rows):
        return self.write("want.json", {"teams": list(rows)})

    def test_no_battle(self):
        d = self.folder("a", s1=[a_panel(T_PANEL, 3, DAY0)])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["battles of mode 94: 0 in 1 folders, 0 of one"])

    def test_two_battles_of_the_account_the_newest_is_reported(self):
        old = a_battle(T_BATTLE, U1, an_out([ROUND]), record=(1, 1000, 10), seed=5)
        new = a_battle(T_BATTLE + 60000, U1, an_out([ROUND]), record=(2, 2500, 20), seed=6)
        a, b = self.folder("a", s1=[new]), self.folder("b", s1=[old])
        code, lines, _ = self.run_main(a, b, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "battles of mode 94: 2 in 2 folders, 2 of one; newest 2024-10-04 01:01:00 UTC")
        self.assertEqual(lines[1], "result: 2 kills, 2.5 s, 20 points; seed 6")

    def test_the_newest_battle_is_another_accounts(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND])),
                                 a_battle(T_BATTLE + 1000, U2, an_out([ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(TEAM))
        self.assertEqual(code, 13)
        self.assertEqual(lines[0], "battles of mode 94: 2 in 1 folders, 1 of one; newest 2024-10-04 01:00:01 UTC")
        self.assertEqual(lines[1:], ["the newest battle of mode 94 was played by two, not by one"])

    def test_the_newest_battle_is_an_unregistered_accounts(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U3, an_out([ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 13)
        self.assertEqual(lines[1], "the newest battle of mode 94 was played by an unregistered account, not by one")
        self.assertNotIn(str(U3), "\n".join(lines))

    def test_the_accounts_battle_is_newest_anothers_is_older(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U2, an_out([ROUND])),
                                 a_battle(T_BATTLE + 1000, U1, an_out([ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(TEAM))
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "battles of mode 94: 2 in 1 folders, 1 of one; newest 2024-10-04 01:00:01 UTC")
        self.assertEqual(lines[1], "sent = file: 1 of 1 fields")

    def test_the_same_reply_time_the_later_read_is_newest(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND])), a_battle(T_BATTLE, U2, an_out([ROUND]))])
        self.assertEqual(self.run_main(d, "--acct", "one")[0], 13)
        self.assertEqual(self.run_main(d, "--acct", "two")[0], 0)

    def test_no_reply_time(self):
        d = self.folder("a", s1=[a_battle(0, U1, an_out([ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "battles of mode 94: 1 in 1 folders, 1 of one; newest time not known")

    def test_fewer_rounds_than_teams(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(TEAM, TEAM))
        self.assertEqual(code, 25)
        self.assertEqual(lines[1:3], ["sent = file: 1 of 2 fields", "  field 2: no round in the battle"])

    def test_more_rounds_than_teams(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND, ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(TEAM))
        self.assertEqual(code, 25)
        self.assertEqual(lines[1:3], ["sent = file: 1 of 2 fields", "  field 2: no team in the file"])

    def test_one_extra_unit_square_different(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        team = dict(TEAM, squares=[1, 2, 6])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(team))
        self.assertEqual(code, 25)
        self.assertEqual(lines[1:3], ["sent = file: 0 of 1 fields", "  field 1: extra-unit squares differ"])

    def test_artifact_0_in_the_file_one_recorded(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        team = dict(TEAM, artifact=0, heroes=[11, 13])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(team))
        self.assertEqual(code, 25)
        self.assertEqual(lines[2], "  field 1: heroes differ, artifact differs")
        self.assertFalse(any(str(x) in lines[2] for x in (11, 12, 13, 70)))

    def test_equal_on_every_field(self):
        other = a_round([(21, 3)])
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND, other]), record=(1, 1000, 10))])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(TEAM, {"heroes": [21]}))
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "sent = file: 2 of 2 fields")
        self.assertEqual(len(lines), 4)

    def test_no_want_gives_no_sent_line(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertFalse(any(line.startswith("sent") for line in lines))

    def test_a_bad_want_file(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        cases = {
            "a hero listed twice": self.write("1.json", {"teams": [{"heroes": [11, 11]}]}),
            "squares shorter than heroes": self.write("2.json", {"teams": [{"heroes": [11, 12], "squares": [1]}]}),
            "not JSON": self.write("3.json", "{"),
            "no teams list": self.write("4.json", {"start": {"teams": [TEAM]}}),
            "missing file": self.tmp / "none.json",
        }
        for what, path in cases.items():
            with self.subTest(what):
                code, lines, err = self.run_main(d, "--acct", "one", "--want", path)
                self.assertEqual(code, 2)
                self.assertEqual(lines, [])
                self.assertIn("--want", err)

    def test_acct_missing_or_unknown(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        code, lines, err = self.run_main(d)
        self.assertEqual((code, lines), (2, []))
        self.assertIn("--acct NAME is required", err)
        code, lines, err = self.run_main(d, "--acct", "three")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("unknown account", err)

    def test_a_folder_that_is_not_a_directory(self):
        code, lines, err = self.run_main(self.tmp / "none", "--acct", "one")
        self.assertEqual((code, lines), (2, []))
        self.assertIn("is not a directory", err)

    def test_a_path_inside_the_repository(self):
        repo = Path(__file__).resolve().parent
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        for argv in ((repo, "--acct", "one"), (d, "--acct", "one", "--want", repo / "fixtures" / "none.json")):
            code, lines, err = self.run_main(*argv)
            self.assertEqual((code, lines), (2, []))
            self.assertIn("inside the repository", err)

    def test_the_work_prefix_names_the_main_work_folder(self):
        """`GAMELAB_WORK_DIR` is `self.work` (`run_main`); the folder and the file are in the main work folder only."""
        main = self.tmp / "main"
        d = main / "captures" / "streams" / "x"
        d.mkdir(parents=True)
        (d / "1_dn.bin").write_bytes(b"")
        self.msgs["x/1_dn.bin"] = [a_battle(T_BATTLE, U1, an_out([ROUND]))]
        want = main / "want.json"
        want.write_text(json.dumps({"teams": [TEAM]}), encoding="utf-8", newline="\n")
        with mock.patch.object(played.capture_coverage, "main_work", lambda: main):
            code, lines, _ = self.run_main("WORK/captures/streams/x", "--acct", "one", "--want", "WORK/want.json")
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "sent = file: 1 of 1 fields")

    def test_no_key_or_no_pack(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))])
        for patch in (mock.patch.object(played, "_pool_key", return_value=(object(), None)),
                      mock.patch.object(played, "_pool_key", side_effect=FileNotFoundError("igame.pbe"))):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": str(self.work)}), patch, \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(played.main([str(d), "--acct", "one"]), 1)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("work folder", err.getvalue())

    # --- the result line ---

    def test_result_from_the_record(self):
        out = an_out([ROUND], entries=[(True, 1500, 40)])
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, out, record=(1, 1500, 40), seed=99)])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "result: 1 kills, 1.5 s, 40 points; seed 99")
        self.assertFalse(any(line.startswith("note") for line in lines))

    def test_result_without_a_record_is_the_sum_of_the_rounds(self):
        out = an_out([ROUND, ROUND], entries=[(True, 1500, 40), (False, 3000, 2)])
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, out, seed=99)])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "result: 1 kills, 4.5 s, 42 points (sum of the rounds); seed 99")

    def test_record_and_sum_differ(self):
        out = an_out([ROUND], entries=[(True, 1500, 40)])
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, out, record=(1, 1500, 41))])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(TEAM))
        self.assertEqual(code, 0)
        self.assertEqual(lines[2:4], ["result: 1 kills, 1.5 s, 41 points; seed 7",
                                      "note: the record differs from the sum of its rounds"])
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(dict(TEAM, artifact=0)))
        self.assertEqual(code, 25)
        self.assertIn("note: the record differs from the sum of its rounds", lines)

    def test_another_mode_prints_result_and_damage(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND], result=2, damage=1234), mode=14),
                                 a_panel(T_PANEL, 2, DAY0)])
        code, lines, _ = self.run_main(d, "--acct", "one", "--mode", "14")
        self.assertEqual(code, 0)
        self.assertEqual(lines[1:], ["result 2, damage 1234"])

    # --- the attempts line ---

    def attempts(self, *msgs):
        d = self.folder("a", s1=list(msgs))
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        return lines[-1]

    def test_attempts_from_a_panel_reply_with_its_own_days_stamp(self):
        line = self.attempts(a_battle(T_BATTLE, U1, an_out([ROUND])), a_panel(T_PANEL, 4, DAY0))
        self.assertEqual(line, "free attempts left: 4")

    def test_attempts_from_the_newest_panel_reply_after_the_battle(self):
        line = self.attempts(a_panel(T_PANEL + 1000, 3, DAY0), a_battle(T_BATTLE, U1, an_out([ROUND])),
                             a_panel(T_PANEL, 4, DAY0))
        self.assertEqual(line, "free attempts left: 3")

    def test_attempts_not_known_with_an_earlier_days_stamp(self):
        line = self.attempts(a_battle(T_BATTLE, U1, an_out([ROUND])), a_panel(T_PANEL, 0, DAY0 - 86400))
        self.assertEqual(line, "free attempts left: not known (the counter's stamp is an earlier day)")

    def test_attempts_not_known_with_only_a_panel_reply_before_the_battle(self):
        line = self.attempts(a_panel(T_BATTLE - 5000, 4, DAY0), a_battle(T_BATTLE, U1, an_out([ROUND])))
        self.assertEqual(line, "free attempts left: not known (no panel reply after the battle)")

    def test_attempts_not_known_with_a_stamp_that_is_no_day_start(self):
        line = self.attempts(a_battle(T_BATTLE, U1, an_out([ROUND])), a_panel(T_PANEL, 4, DAY0 + 60))
        self.assertEqual(line, "free attempts left: not known (the counter's stamp is not the reply's day start)")

    # a panel reply carries no account: only one of a stream that is the account's counts (review finding, 2026-12-22)

    def test_attempts_from_the_accounts_reply_when_another_accounts_reply_is_newer(self):
        mine = [a_battle(T_BATTLE, U1, an_out([ROUND])), a_panel(T_PANEL, 9, DAY0)]
        for what, other in (("by its login", [a_login(T_BATTLE, U2), a_panel(T_PANEL + 60000, 3, DAY0)]),
                            ("by its battle", [a_battle(T_BATTLE - 1000, U2, an_out([ROUND])),
                                               a_panel(T_PANEL + 60000, 3, DAY0)])):
            with self.subTest(what, where="the same folder"):
                d = self.folder(f"same {what}", s1=mine, s2=other)
                code, lines, _ = self.run_main(d, "--acct", "one")
                self.assertEqual((code, lines[-1]), (0, "free attempts left: 9"))
            with self.subTest(what, where="a second folder"):
                a, b = self.folder(f"a {what}", s1=mine), self.folder(f"b {what}", s1=other)
                for folders in ((a, b), (b, a)):
                    code, lines, _ = self.run_main(*folders, "--acct", "one")
                    self.assertEqual((code, lines[-1]), (0, "free attempts left: 9"))

    def test_attempts_not_known_with_only_another_accounts_reply_after_the_battle(self):
        d = self.folder("a", s1=[a_panel(T_BATTLE - 5000, 9, DAY0), a_battle(T_BATTLE, U1, an_out([ROUND]))],
                        s2=[a_login(T_BATTLE, U2), a_panel(T_PANEL, 3, DAY0)])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], "free attempts left: not known (no panel reply after the battle is known to be "
                                    "the account's)")
        self.assertFalse(any(str(u) in line for u in (U1, U2) for line in lines))

    def test_attempts_not_known_with_a_reply_in_a_stream_with_no_login_and_no_battle(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))], s2=[a_panel(T_PANEL, 3, DAY0)])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], "free attempts left: not known (no panel reply after the battle is known to be "
                                    "the account's)")

    def test_attempts_not_known_with_a_reply_in_a_stream_of_two_accounts(self):
        line = self.attempts(a_battle(T_BATTLE - 1000, U2, an_out([ROUND])), a_battle(T_BATTLE, U1, an_out([ROUND])),
                             a_panel(T_PANEL, 3, DAY0))
        self.assertEqual(line, "free attempts left: not known (no panel reply after the battle is known to be "
                               "the account's)")

    def test_attempts_from_a_reply_in_another_stream_with_the_accounts_login(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND]))],
                        s2=[a_login(T_BATTLE + 1000, U1), a_panel(T_PANEL, 4, DAY0)])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual((code, lines[-1]), (0, "free attempts left: 4"))

    def test_no_own_player_is_named_on_the_first_line(self):
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, an_out([ROUND])), a_battle(T_BATTLE, None, an_out([ROUND]))])
        code, lines, _ = self.run_main(d, "--acct", "one")
        self.assertEqual(code, 0)
        self.assertTrue(lines[0].endswith("; 1 with no own player skipped"), lines[0])

    def test_at_most_six_lines_plus_one_per_differing_field(self):
        out = an_out([ROUND, ROUND], entries=[(True, 1500, 40), (True, 1500, 40)])
        d = self.folder("a", s1=[a_battle(T_BATTLE, U1, out, record=(1, 1, 1)), a_panel(T_PANEL, 4, DAY0)])
        team = dict(TEAM, artifact=0)
        code, lines, _ = self.run_main(d, "--acct", "one", "--want", self.want(team, team))
        self.assertEqual(code, 25)
        self.assertEqual(len(lines), 5 + 2)
        self.assertNotIn(str(U1), "\n".join(lines))


class WorkArg(unittest.TestCase):
    def test_the_work_prefix_is_the_main_work_folder_whatever_the_variable_says(self):
        before = dict(os.environ)
        with tempfile.TemporaryDirectory() as other, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": other}):
            self.assertEqual(played._work_arg("WORK/x"), played.capture_coverage.main_work() / "x")
            self.assertNotEqual(played._work_arg("WORK/x").resolve(), (Path(other) / "x").resolve())
            for text in ("x", "x/WORK/y", "WORKS/x", str(Path(other) / "x")):  # no prefix: unchanged
                self.assertEqual(played._work_arg(text), Path(text))
        self.assertEqual(dict(os.environ), before)


# --- the work folder --------------------------------------------------------------------------------------------------

class OwnBattles(unittest.TestCase):
    def test_every_own_mode_94_battle_compares_equal_with_its_own_teams(self):
        """Property on the work folder: the teams written from a battle's own rounds, read back through `want_teams`,
        compare equal with the battle on every field. Prints `N of M own mode-94 battles compare equal`."""
        from gamelab.paths import work_dir
        from gamelab.server import codec
        streams = work_dir("captures/streams")
        key = codec.request_key()
        if not streams.is_dir() or key is None:
            self.skipTest("no captures or no request key in the work folder")
        try:
            pool, _ = played._pool_key()
        except OSError:
            self.skipTest("no decoded pack in the work folder")
        folders = sorted(p for p in streams.iterdir() if p.is_dir())
        battles, _, _ = played.read_events(folders, pool, key, modes.HUNT_MODE)
        if not battles:
            self.skipTest("no own mode-94 battle in the work folder")
        equal = read = same = units = kept = 0
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "teams.json"
            for b in battles:
                rounds = [modes.recorded_team(b.out, k) for k in range(len(b.out.rounds))]
                rows = [{"heroes": list(heroes), "squares": [hero_sq[h] for h in heroes] + list(sub_sq.values()),
                         "artifact": art or 0} for heroes, hero_sq, sub_sq, _, art in rounds]
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    json.dump({"teams": rows}, f)
                fields = played.compare(rounds, played.want_teams(path))
                read += len(fields)
                equal += sum(not f for f in fields)
                same += not any(fields)
                for k, (heroes, _, sub_sq, _, _) in enumerate(rounds):  # the reader loses no hero or extra unit
                    keys = [u.unitKey for u in b.out.rounds[k].Input.self.slotUnits]
                    units += sum(1 for u in keys if u.WhichOneof("body") == "player" or (
                        u.WhichOneof("body") == "subordinate" and u.subordinate.superior.HasField("player")))
                    kept += len(heroes) + len(sub_sq)
        print(f"\n{same} of {len(battles)} own mode-94 battles compare equal ({equal} of {read} fields)")
        self.assertEqual(equal, read)
        self.assertEqual(kept, units)
        self.assertEqual(same, len(battles))


if __name__ == "__main__":
    unittest.main()
