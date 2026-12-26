"""tools.arena builders (OPT-42 step 1).

Synthetic: a hand-made schema with the real message names (tests/arena_schema). Real data (skips without the work
folder, its request key, the hot-update pack or the arena captures): `check` counts every captured challenge of the
two arena captures and each rebuild step holds for all of them.
"""
import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock

from tests import arena_schema, real_captures
from tools import arena

POOL = arena_schema.pool()
cls = arena_schema.classes(POOL)


def sub_of(hid):
    return {9001: 9901, 9002: 9902}.get(hid)


def team(*units, team_id=1):
    """A FormationTeam from (slot, hid) pairs; a string 'S<tid>:<hid>' is that hero's subordinate."""
    t = cls("msg.FormationTeam")(teamID=team_id)
    for slot, who in units:
        u = t.slotUnits.add(slotID=slot)
        if isinstance(who, str):
            tid, hid = map(int, who[1:].split(":"))
            u.unitKey.subordinate.uid, u.unitKey.subordinate.tid = 7, tid
            u.unitKey.subordinate.superior.player.uid = 7
            u.unitKey.subordinate.superior.player.hid = hid
        else:
            u.unitKey.player.uid, u.unitKey.player.hid = 7, who
    return t


def keys(t):
    return [(u.slotID, u.unitKey.WhichOneof("body"),
             u.unitKey.player.hid if u.unitKey.WhichOneof("body") == "player" else u.unitKey.subordinate.tid)
            for u in t.slotUnits]


class OppoPlayer(unittest.TestCase):
    def user(self):
        b = cls("msg.BtUser")(uid=9)
        for tid in (30, 10, 20):
            b.heroes.add(tid=tid, level=5)
        b.jobEquips.add(a=1)
        b.epJobEquips.add(a=2)
        b.campTalents.add(a=3)
        b.campPets.add(a=4)
        b.magicTalents.add(a=5)
        b.voidRentHeroes.add(a=6)
        b.fairies.add(tid=88, level=12)
        b.btAvatarSet.gender = 2
        b.btAvatarSet.curAvatars.add(id=3)
        return b

    def test_copies_in_order_and_sets_leader(self):
        p = arena.oppo_player(self.user(), cls)
        self.assertEqual([h.tid for h in p.heroes], [30, 10, 20])
        self.assertEqual((p.uid, p.isLeader, p.curAvatarSet.gender), (9, True, 2))
        self.assertEqual([e.a for part in (p.jobEquips, p.epJobEquips, p.campTalents, p.campPets, p.magicTalents) for e in part],
                         [1, 2, 3, 4, 5])

    def test_fairy_arg_unset_and_void_rent_not_carried(self):
        p = arena.oppo_player(self.user(), cls)
        self.assertEqual([(f.tid, f.level, f.arg) for f in p.fairies], [(88, 12, 0)])
        self.assertFalse(hasattr(p, "voidRentHeroes"))

    def test_no_avatar_set_leaves_it_unset(self):
        b = self.user()
        b.ClearField("btAvatarSet")
        self.assertFalse(arena.oppo_player(b, cls).HasField("curAvatarSet"))


class SubLookup(unittest.TestCase):
    def test_first_unit_through_the_lineup_helper(self):  # OPT-58: arena fields one subordinate per hero
        table = {90: "5021,5027", 84: "5016", 1: ""}

        class Lua:
            def eval(self, code):
                return lambda h: table.get(h)
        look = arena.sub_lookup(Lua())
        self.assertEqual((look(84), look(1), look(2), look(90)), (5016, None, None, 5021))


class OppoTeams(unittest.TestCase):
    def test_sorted_by_slot_descending_from_any_order(self):
        for order in ([(1, 20), (3, 21), (2, 22)], [(3, 21), (2, 22), (1, 20)], [(2, 22), (1, 20), (3, 21)]):
            (label, t), = arena.oppo_teams(team(*order), sub_of)
            self.assertEqual(label, "placement")
            self.assertEqual([k[0] for k in keys(t)], [3, 2, 1])

    def test_existing_subordinate_untouched_and_team_fields_copied(self):
        f = team((9, "S9902:9002"), (4, 85), team_id=3)
        f.fairies.add(uid=7, fairyID=55)
        f.leader.player.uid = 7
        f.leader.player.hid = 85
        (_, t), = arena.oppo_teams(f, sub_of)
        self.assertEqual(keys(t), [(9, "subordinate", 9902), (4, "player", 85)])
        self.assertEqual((t.teamID, [x.fairyID for x in t.fairies], t.leader.player.hid), (3, [55], 85))

    def test_one_key_on_two_squares_gives_both_placements(self):
        teams = arena.oppo_teams(team((5, 9001), (6, 9001), (1, 20)), sub_of)
        self.assertEqual([lab for lab, _ in teams], ["sub-high", "sub-low"])
        high, low = (t for _, t in teams)
        self.assertEqual(keys(high), [(6, "subordinate", 9901), (5, "player", 9001), (1, "player", 20)])
        self.assertEqual(keys(low), [(6, "player", 9001), (5, "subordinate", 9901), (1, "player", 20)])
        s = high.slotUnits[0].unitKey.subordinate
        self.assertEqual((s.uid, s.tid, s.superior.player.uid, s.superior.player.hid), (7, 9901, 7, 9001))

    def test_named_errors(self):
        cases = {
            "a hero key on three squares": team((1, 9001), (2, 9001), (3, 9001)),
            "two heroes each on two squares": team((1, 9001), (2, 9001), (3, 9002), (4, 9002)),
            "no subordinate unit in the config": team((1, 99), (2, 99)),
            "empty formation": team(),
        }
        for reason, f in cases.items():
            with self.assertRaises(arena.Rebuild) as c:
                arena.oppo_teams(f, sub_of)
            self.assertEqual(c.exception.reason, reason)


class OwnPlayer(unittest.TestCase):
    def user(self):
        u = cls("cs_common.Dn_User")(uid=7)
        for tid in (86, 91, 9002):
            u.heroes.add(tid=tid, level=300)
        u.fairies.add(tid=55, level=40)
        u.avatar.gender, u.avatar.curSlotID = 1, 2
        u.avatar.slotSets.add(slotID=1).avatars.add(id=1)
        u.avatar.slotSets.add(slotID=2).avatars.add(id=2)
        u.jobEquips.add(a=1)
        u.epEquip.jobEquips.add(a=2)
        u.campTalent.campTalents.add(a=3)
        u.campPet.campPets.add(a=4)
        u.magicTalent.talents.add(a=5)
        return u

    def test_builds_from_the_login_in_slot_order_without_sub_and_pet_heroes(self):
        t = team((8, 91), (2, 86), (5, "S9902:9002"), (11, 9002))
        t.slotUnits.add(slotID=12).unitKey.campPet.tid = 3
        t.fairies.add(uid=7, fairyID=55)
        p = arena.own_player(self.user(), t, cls)
        self.assertEqual([h.tid for h in p.heroes], [86, 91, 9002])
        self.assertEqual((p.uid, p.isLeader, p.curAvatarSet.gender), (7, True, 1))
        self.assertEqual([a.id for a in p.curAvatarSet.curAvatars], [2])
        self.assertEqual([(f.tid, f.level) for f in p.fairies], [(55, 40)])
        self.assertEqual([e.a for part in (p.jobEquips, p.epJobEquips, p.campTalents, p.campPets, p.magicTalents) for e in part],
                         [1, 2, 3, 4, 5])

    def test_missing_hero_and_artifact_are_named_errors(self):
        with self.assertRaises(arena.Rebuild) as c:
            arena.own_player(self.user(), team((1, 12)), cls)
        self.assertEqual(c.exception.reason, "hero not in the login roster")
        t = team((1, 86))
        t.fairies.add(uid=7, fairyID=56)
        with self.assertRaises(arena.Rebuild) as c:
            arena.own_player(self.user(), t, cls)
        self.assertEqual(c.exception.reason, "artifact not in the login's fairies")


class SavedAttackTeam(unittest.TestCase):
    def user(self, *entries):
        u = cls("cs_common.Dn_User")(uid=7)
        for typ, ident, n_teams in entries:
            f = u.formations.add(type=typ, id=ident)
            for i in range(n_teams):
                f.formationTeams.add().CopyFrom(team((1, 86), team_id=i + 1))
        return u

    def test_takes_the_attack_entry_of_the_group_only(self):
        atk = POOL.FindEnumTypeByName("enumx.FormationType").values_by_name["FormationType_LocalArena_Atk"].number
        dfn = POOL.FindEnumTypeByName("enumx.FormationType").values_by_name["FormationType_LocalArena_Def"].number
        u = self.user((dfn, 99001, 1), (atk, 99002, 1), (atk, 99001, 1))
        self.assertEqual(arena.saved_attack_team(u, 99001, POOL), u.formations[2].formationTeams[0])
        self.assertIsNone(arena.saved_attack_team(self.user((dfn, 99001, 1)), 99001, POOL))
        self.assertIsNone(arena.saved_attack_team(u, 5, POOL))

    def test_more_than_one_team_is_a_named_error(self):
        atk = POOL.FindEnumTypeByName("enumx.FormationType").values_by_name["FormationType_LocalArena_Atk"].number
        with self.assertRaises(arena.Rebuild) as c:
            arena.saved_attack_team(self.user((atk, 5, 2)), 5, POOL)
        self.assertEqual(c.exception.reason, "saved attack formation with more than one team")


class ArenaMsg(unittest.TestCase):
    def test_one_round_with_no_gs_ops_or_backstage(self):
        data = cls("msg.BtData")(mode=11, groupID=4, isBackstage=True)
        m = arena.arena_msg(cls, data, 12, 34, team((1, 86)), team((2, 20)))
        r, = m.input.rounds
        self.assertEqual((r.roundID, r.fieldTid, r.sceneID), (1, 12, 34))
        self.assertEqual((r.selfGs, r.oppoGs, len(r.ops)), (0, 0, 0))
        self.assertEqual([u.slotID for u in r.oppo.team.slotUnits], [2])
        self.assertFalse(m.data.isBackstage)
        self.assertTrue(data.isBackstage)  # the input is not changed

    def test_arena_data_sets_only_the_arena_fields(self):
        side = cls("msg.BtSelf")()
        side.players.add(uid=7)
        d = arena.arena_data(cls, 11, 99001, 77, 7, 99, side, cls("msg.BtPlayerSet")(uid=9))
        self.assertEqual((d.mode, d.groupID, d.stdLvID, d.realUID, d.seed), (11, 99001, 77, 7, 99))
        self.assertEqual((d.self.players[0].uid, d.oppo.players[0].uid), (7, 9))


def entry(uid, group=99001, rank=1, robot=None):
    e = cls("local_arena.OppoEntry")()
    if robot is not None:
        e.robot.robotID = robot
        return e
    e.user.btUser.uid, e.user.battleGroup, e.user.rank = uid, group, rank
    e.user.formations.add().CopyFrom(team((1, 20)))
    return e


class DistinctEntries(unittest.TestCase):
    replies = [(10, 1, [entry(1), entry(2)]), (30, 3, [entry(2, rank=9), entry(3), entry(0, robot=5)]),
               (20, 2, [entry(1, rank=4)])]

    def test_repeated_entries_count_once_whatever_their_rank(self):
        got = arena.distinct_entries(self.replies, "all")
        self.assertEqual([(li, pos) for li, pos, _ in got], [(1, 1), (1, 2), (3, 2), (3, 3)])
        self.assertEqual(sum(e.WhichOneof("body") == "robot" for _, _, e in got), 1)

    def test_newest_takes_the_list_with_the_latest_server_time(self):
        got = arena.distinct_entries(self.replies, "newest")
        self.assertEqual([(li, pos) for li, pos, _ in got], [(1, 1), (1, 2), (1, 3)])

    def test_empty_list_gives_no_entries(self):
        self.assertEqual(arena.distinct_entries([(1, 1, [])], "all"), [])
        self.assertEqual(arena.distinct_entries([], "newest"), [])


class Prepare(unittest.TestCase):
    """The reasons an entry is not played, counted by name (`play` prints them)."""

    def login(self):
        u = OwnPlayer().user()
        atk = POOL.FindEnumTypeByName("enumx.FormationType").values_by_name["FormationType_LocalArena_Atk"].number
        f = u.formations.add(type=atk, id=99001)
        f.formationTeams.add().CopyFrom(team((1, 86)))
        return u

    def run_prepare(self, e, fields=1, login=None, group_cfg=None):
        cfg = group_cfg or (lambda g: (11, fields, 5, 6, 77))
        return arena.prepare(e, login or self.login(), POOL, cls, cfg, sub_of, {})

    def reason(self, *a, **k):
        with self.assertRaises(arena.Rebuild) as c:
            self.run_prepare(*a, **k)
        return c.exception.reason

    def test_robot(self):
        self.assertEqual(self.reason(entry(0, robot=5)), "robot")

    def test_multi_team(self):
        e = entry(1)
        e.user.formations.add().CopyFrom(team((2, 21)))
        self.assertEqual(self.reason(e), "multi-team")

    def test_group_not_single_field(self):
        self.assertEqual(self.reason(entry(1), fields=2), "group not single-field")

    def test_no_saved_attack_formation(self):
        self.assertEqual(self.reason(entry(1, group=9)), "no saved attack formation")

    def test_a_builder_reason_comes_through(self):
        e = entry(1)
        del e.user.formations[0].slotUnits[:]
        self.assertEqual(self.reason(e), "empty formation")

    def test_a_playable_entry(self):
        u, cfg, own_team, side, teams = self.run_prepare(entry(1))
        self.assertEqual((cfg, [lab for lab, _ in teams], side.players[0].uid), ((11, 5, 6, 77), ["placement"], 7))


class PlayArguments(unittest.TestCase):
    def test_seeds_under_one_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as c:
            arena.main(["play", "--seeds", "0"])
        self.assertEqual(c.exception.code, 2)

    def test_no_dir_and_no_sessions_folder_exits_1(self):
        import tempfile
        from unittest import mock
        from tools import capture_coverage
        with tempfile.TemporaryDirectory() as t, mock.patch.object(capture_coverage, "main_work", lambda: Path(t)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(arena.main(["play"]), 1)
        self.assertIn("no sessions folder", err.getvalue())


class PlayAccount(unittest.TestCase):
    """ENV-2 step 8: `play --acct` on hand-made folders (no game data)."""
    TABLE = {"acct1": 11, "acct2": 22}

    def choose(self, dirs, evidence, table=None, acct=None, explicit=True):
        from types import SimpleNamespace
        from unittest import mock
        table = self.TABLE if table is None else table
        with mock.patch.object(arena.accounts.registry, "load", return_value=table), \
                mock.patch.object(arena.accounts, "folder_uids", side_effect=lambda d, p, k: evidence[d]):
            return arena.choose_account(SimpleNamespace(acct=acct), dirs, None, b"", explicit)

    def test_explicit_dirs_of_one_account_need_no_flag(self):
        self.assertEqual(self.choose(["a", "b"], {"a": [11], "b": [11, 11]}), ("acct1", 11, ["a", "b"]))

    def test_explicit_dirs_of_two_accounts_without_acct_raise(self):
        with self.assertRaises(arena.accounts.registry.AccountError) as c:
            self.choose(["a", "b"], {"a": [11], "b": [22]})
        self.assertIn("acct1, acct2", str(c.exception))
        self.assertNotIn("11", str(c.exception))

    def test_acct_chooses_and_default_folders_are_the_accounts_own(self):
        ev = {"a": [11], "b": [22], "c": [], "m": [11, 22]}
        name, uid, dirs = self.choose(list(ev), ev, acct="acct2", explicit=False)
        self.assertEqual((name, uid, dirs), ("acct2", 22, ["b"]))   # no evidence is left out beside two accounts
        name, uid, dirs = self.choose(["a", "c"], ev, acct=None, explicit=False)
        self.assertEqual((name, uid, dirs), ("acct1", 11, ["a", "c"]))  # one account: the folder with none is kept

    def test_account_from_folders_decide_too(self):  # review fix 4
        from types import SimpleNamespace
        from unittest import mock
        ev = {"a": [11], "far": [22]}
        with mock.patch.object(arena.accounts.registry, "load", return_value=self.TABLE), \
                mock.patch("tools.lineup.account_folders", return_value=["far"]), \
                mock.patch.object(arena.accounts, "folder_uids", side_effect=lambda d, p, k: ev[d]):
            with self.assertRaises(arena.accounts.registry.AccountError) as c:
                arena.choose_account(SimpleNamespace(acct=None, account_from=["far"]), ["a"], None, b"", True)
            self.assertIn("acct1, acct2", str(c.exception))
            got = arena.choose_account(SimpleNamespace(acct="acct1", account_from=["far"]), ["a"], None, b"", True)
        self.assertEqual(got[:2], ("acct1", 11))

    def test_no_gate_evidence_falls_back_to_the_logins_and_none_at_all_exits_1(self):
        from types import SimpleNamespace
        from unittest import mock
        with mock.patch.object(arena.accounts.registry, "load", return_value={}), \
                mock.patch.object(arena.accounts, "folder_uids", return_value=[]), \
                mock.patch.object(arena, "login_uids", return_value={5, 6}):
            with self.assertRaises(arena.accounts.registry.AccountError):
                arena.choose_account(SimpleNamespace(acct=None, account_from=None), ["a"], None, b"", True)
        with mock.patch.object(arena.accounts.registry, "load", return_value={}), \
                mock.patch.object(arena.accounts, "folder_uids", return_value=[]), \
                mock.patch.object(arena, "login_uids", return_value=set()):
            self.assertEqual(arena.choose_account(SimpleNamespace(acct=None, account_from=None), ["a"], None, b"", True),
                             (None, None, ["a"]))

    def test_no_registry_and_no_evidence_are_as_today(self):
        self.assertEqual(self.choose(["a"], {"a": [5]}, table={}), (None, 5, ["a"]))
        self.assertEqual(self.choose(["a"], {"a": []}, table={}), (None, None, ["a"]))

    def test_play_exits_2_before_any_play_with_two_accounts(self):
        import tempfile
        from unittest import mock
        err = arena.accounts.registry.AccountError("2 accounts found (acct1, acct2): choose one with --acct NAME")
        with tempfile.TemporaryDirectory() as t, mock.patch("gamelab.sim.host.available", return_value=True), \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("gamelab.server.codec.request_key", return_value=b""), \
                mock.patch.object(arena, "classes", return_value=None), \
                mock.patch.object(arena, "choose_account", side_effect=err), \
                mock.patch.object(arena, "list_replies") as played, \
                contextlib.redirect_stderr(io.StringIO()) as e:
            self.assertEqual(arena.main(["play", t]), 2)
        played.assert_not_called()
        self.assertIn("acct1, acct2", e.getvalue())

    def test_newest_login_of_a_uid_skips_the_others(self):
        from types import SimpleNamespace as N
        from unittest import mock
        msgs = [N(DESCRIPTOR=N(full_name="cs.Dn"), svrMs=2, u=N(uid=22, heroes=[1])),
                N(DESCRIPTOR=N(full_name="cs.Dn"), svrMs=1, u=N(uid=11, heroes=[1]))]
        from tools import lineup
        with mock.patch.object(Path, "glob", return_value=[Path("x_dn.bin")]), \
                mock.patch.object(lineup, "_messages", return_value=msgs), \
                mock.patch.object(lineup, "_find", side_effect=lambda m, t: [m.u]):
            self.assertEqual(arena.newest_login(["d"], None, b"").uid, 22)
            self.assertEqual(arena.newest_login(["d"], None, b"", uid=11).uid, 11)
            self.assertIsNone(arena.newest_login(["d"], None, b"", uid=5))


def _real():
    """(folders, skip reason) of the real-data tests."""
    from gamelab.sim import host
    from tools import capture_coverage
    if not host.available():
        return None, "needs the decoded hot-update pack (tools.decode_pkg)"
    if capture_coverage.work_key(capture_coverage.main_work()) is None:
        return None, "needs the request key in WORK/keys"
    dirs, _ = real_captures.named("test_arena")  # one of them is enough
    return (dirs, None) if dirs else (None, real_captures.needs("test_arena"))


class RealPlay(unittest.TestCase):
    """`play` on the arena captures, with its results folder redirected to a temporary one."""

    def run_play(self, *extra, patch=()):
        import tempfile
        from unittest import mock
        from tools import capture_coverage
        dirs, why = _real()
        if why:
            self.skipTest(why)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(capture_coverage, "main_work", lambda: Path(t)), \
                contextlib.ExitStack() as stack:
            for p in patch:
                stack.enter_context(p)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = arena.main(["play", *map(str, dirs), "--list", "all", "--seeds", "1", *extra])
            files = list(Path(t, "arena", "results").glob("play-*.json"))
        return rc, out.getvalue().splitlines(), files

    def test_every_distinct_entry_is_played_and_two_runs_agree(self):
        rc, a, files = self.run_play()
        self.assertEqual(rc, 0)
        self.assertEqual(len(files), 1)
        n = next(l for l in a if l.startswith("opponents: "))
        distinct, played = [int(w) for w in n.split() if w.isdigit()][:2]
        self.assertEqual(distinct, played)
        self.assertGreater(distinct, 0)
        self.assertTrue(any(l.startswith("records: ") for l in a))
        self.assertEqual(self.run_play()[1], a)

    def test_no_saved_attack_formation_is_counted_by_name(self):
        from unittest import mock
        real = arena.newest_login

        def bare(*a, **k):
            u = real(*a, **k)
            if u is not None:
                del u.formations[:]
            return u
        rc, lines, _ = self.run_play(patch=[mock.patch.object(arena, "newest_login", bare)])
        self.assertEqual(rc, 0)
        self.assertTrue(any(l.startswith("not played: no saved attack formation ") for l in lines), lines)

    def test_host_error_is_counted_and_exits_1(self):
        from unittest import mock
        from gamelab.sim import host
        rc, lines, _ = self.run_play(patch=[mock.patch.object(host, "run", side_effect=RuntimeError("x"))])
        self.assertEqual(rc, 1)
        self.assertTrue(any(l.startswith("host errors: ") for l in lines), lines)

    def test_no_login_exits_1(self):
        import tempfile
        from unittest import mock
        from gamelab.sim import host
        from tools import capture_coverage
        if _real()[1]:
            self.skipTest(_real()[1])
        with tempfile.TemporaryDirectory() as t, mock.patch.object(capture_coverage, "main_work", lambda: Path(t)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(arena.main(["play", t]), 1)
        self.assertIn("no login", err.getvalue())


def parse(*argv, out=None):
    """arena.main on `argv`: the exit code, or "bad" when argparse rejected the arguments (exit 2)."""
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(out or io.StringIO()):
        try:
            return arena.main(list(argv))
        except SystemExit as e:
            return "bad" if e.code == 2 else e.code


class FetchArguments(unittest.TestCase):
    """Rejected before any file or socket: each case would fail on an unreadable work folder or a refused socket."""

    def setUp(self):
        from unittest import mock
        for p in (mock.patch.object(arena.fetch_records, "make_transport", side_effect=AssertionError("socket")),
                  mock.patch.object(arena.fetch_records, "inputs", side_effect=AssertionError("files"))):
            p.start()
            self.addCleanup(p.stop)

    def test_rejected(self):
        ok = ("--to", "127.0.0.1:9")
        for argv in (
            ("fetch", "run", *ok, "--what", "oppos", "nonsense"),
            ("fetch", "run", *ok, "--pace", "1.9"),
            ("fetch", "run", *ok, "--pace", "nan"),
            ("fetch", "run", *ok, "--max-requests", "601"),
            ("fetch", "run", *ok, "--max-requests", "25"),                     # below the plan's 26
            ("fetch", "run", *ok, "--what", "history", "--max-records", "5", "--max-requests", "8"),   # plan: 10
            ("fetch", "run", *ok, "--max-records", "-1"),
            ("fetch", "run", *ok, "--live"),                                   # both
            ("fetch", "run", "--live"),                 # no --open-panel: the panel can collect the weekly reward
            ("fetch", "run"),                                                  # neither
            ("fetch", "run", "--to", "10.0.0.5:9"),                            # not loopback
            ("fetch", "run", "--to", "localhost:9"),
            ("fetch", "run", "--to", "127.0.0.1"),
        ):
            self.assertEqual(parse(*argv), "bad", argv)

    def test_plan_touches_no_network_and_counts_the_requests(self):
        out = io.StringIO()
        self.assertEqual(parse("fetch", "plan", out=out), 0)
        self.assertIn("requests: at most 26", out.getvalue())
        out = io.StringIO()
        self.assertEqual(parse("fetch", "plan", "--what", "oppos", "--max-requests", "5", out=out), 0)
        self.assertIn("requests: at most 5", out.getvalue())   # 2 logins, panel, queryOppo, panel
        out = io.StringIO()
        self.assertEqual(parse("fetch", "plan", "--what", "history", "--max-records", "0", "--max-requests", "6",
                               out=out), 0)
        self.assertIn("requests: at most 5", out.getvalue())



class FetchAccount(unittest.TestCase):
    """ENV-2 step 4: `fetch run` takes the account (`--acct`), `fetch plan` and `check` need none."""

    U1, U2 = 555000111, 666000222

    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        keys = Path(tmp.name) / "keys"
        keys.mkdir()
        (keys / "acct1.uid").write_text(f"{self.U1}\n")
        (keys / "acct2.uid").write_text(f"{self.U2}\n")
        p = mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": tmp.name})
        p.start()
        self.addCleanup(p.stop)
        self.calls = []

    def run_main(self, *argv, guard=None):
        MOD = arena
        def fake(args, rk, sk, cfg, roots, what, out=print, *, uid=None):
            self.calls.append((args.live, uid))
            return 0
        with mock.patch.object(MOD, "fetch", fake), \
                mock.patch.object(MOD.fetch_records, "inputs", lambda need_keys: (b"k", b"s", {}, [])), \
                mock.patch.object(MOD.accounts, "live_guard", guard or MOD.accounts.live_guard):
            return parse(*argv)

    def test_run_needs_a_registered_acct_and_plan_and_check_do_not(self):
        base = ("fetch", "run", "--to", "127.0.0.1:9")
        self.assertEqual(self.run_main(*base), "bad")
        self.assertEqual(self.run_main(*base, "--acct", "nobody"), "bad")
        self.assertEqual(self.run_main(*base, "--acct", "acct1", "--acct", "acct2"), "bad")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_main(*("fetch", "plan")), 0)
        self.assertEqual(self.run_main(*("check", "x"), "--acct", "acct1"), "bad")

    def test_the_account_reaches_fetch_as_its_uid(self):
        self.assertEqual(self.run_main(*("fetch", "run", "--to", "127.0.0.1:9"), "--acct", "acct2"), 0)
        self.assertEqual(self.calls, [(False, self.U2)])

    def test_a_live_run_is_guarded_and_a_refusal_is_exit_14(self):
        def refuse(name):
            raise arena.accounts.GuardError(f"another live session of {name} holds its lock")
        self.assertEqual(self.run_main(*("fetch", "run", "--live", "--open-panel"), "--acct", "acct1", guard=refuse), 14)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_main(*("fetch", "run", "--live", "--open-panel"), "--acct", "acct1"), 0)   # no serial, free lock: runs
        self.assertEqual(self.calls, [(True, self.U1)])


class FetchRun(unittest.TestCase):
    def test_a_sessions_folder_inside_the_repository_is_refused_before_a_socket(self):
        import os
        from unittest import mock
        repo = Path(__file__).resolve().parent.parent
        args = mock.Mock(live=False, to="127.0.0.1:9", pace=2.0, max_requests=30, max_records=20)
        from tools import capture_coverage
        with mock.patch.object(capture_coverage, "main_work", lambda: repo / "tmp-work"), \
                mock.patch.object(arena.fetch_records, "template", return_value={}), \
                mock.patch.object(arena.fetch_records, "make_transport", side_effect=AssertionError("socket")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(arena.fetch(args, b"", b"", {"host": {}}, [], ["oppos"], uid=1), 1)

    def test_stored_ids_reads_only_the_accounts_own_session_folders(self):
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        from tools import lineup

        def reply(name):
            q = SimpleNamespace(id="id-" + name)
            bt = SimpleNamespace(WhichOneof=lambda _: "queryBtRecord", queryBtRecord=q)
            return SimpleNamespace(DESCRIPTOR=SimpleNamespace(full_name="cs.Dn"), WhichOneof=lambda _: "btrecord", btrecord=bt)
        ev = {"fetch-a": [1], "fetch-b": [2], "fetch-c": [], "fetch-d": [1, 2]}
        with tempfile.TemporaryDirectory() as d:
            for n in ev:
                (Path(d) / n).mkdir()
                (Path(d) / n / "000_a-b_dn.bin").write_bytes(b"")
            with mock.patch("gamelab.client.hosted.hot_update_pool", lambda: object()), \
                    mock.patch.object(arena.accounts, "folder_uids", lambda f, p, k: ev[Path(f).name]), \
                    mock.patch.object(lineup, "_messages",
                                      lambda dn, pool, key, t: iter([reply(Path(dn).parent.name)])):
                self.assertEqual(arena.stored_ids(Path(d), 1), {"id-fetch-a"})
                self.assertEqual(arena.stored_ids(Path(d), 2), {"id-fetch-b"})
                self.assertEqual(len(arena.stored_ids(Path(d))), 4)   # no account: every folder, as before

    def test_fetch_and_play_use_the_same_folder_whatever_the_work_dir_env_says(self):
        import os
        import tempfile
        from unittest import mock
        from tools import capture_coverage
        with tempfile.TemporaryDirectory() as main, tempfile.TemporaryDirectory() as other, \
                mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": other}), \
                mock.patch.object(capture_coverage, "main_work", lambda: Path(main)):
            want = Path(main).resolve() / "arena" / "sessions"
            self.assertEqual(arena.sessions_dir(), want)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(arena.main(["play"]), 1)   # no DIR and no folder: names the folder it looked in
            self.assertIn(str(want), err.getvalue())
            want.mkdir(parents=True)
            (want / "fetch-x").mkdir()
            self.assertEqual(arena.stored_ids(arena.sessions_dir()), set())

    def run_fake(self, work, **opts):
        """`arena.fetch` against the fake arena server with the sessions folder under `work`; (code, output, server)."""
        from unittest import mock
        from gamelab.client import hosted
        from gamelab.sim import host
        from tests import test_client_session as tc
        if not host.available():
            self.skipTest("needs the decoded hot-update pack (tools.decode_pkg)")
        now = [0.0]

        def clock():
            now[0] += 0.05
            return now[0]
        t = tc.ArenaServer(clock, **opts)
        self.make_transport = mock.Mock(return_value=t)
        args = mock.Mock(live=False, to="127.0.0.1:9", pace=2.0, max_requests=30, max_records=20)
        out = io.StringIO()
        with mock.patch.object(arena, "sessions_dir", lambda: Path(work) / "arena" / "sessions"), \
                mock.patch.object(arena.fetch_records, "template", return_value=tc.TEMPLATE), \
                mock.patch.object(hosted, "hot_update_pool", return_value=None), \
                mock.patch.object(arena, "stored_ids", return_value=set()), \
                mock.patch.object(arena.fetch_records, "make_transport", self.make_transport), \
                contextlib.redirect_stdout(out):
            code = arena.fetch(args, tc.KEY, tc.SIGN_KEY, tc.CFG, [], ["oppos", "history"], uid=1)
        return code, out.getvalue(), t

    def test_a_fake_server_run_returns_0_and_removes_an_empty_folder(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            code, text, t = self.run_fake(d, his=["a" * 35 + "1"])
            self.assertEqual(code, 0)
            from gamelab.client.session import ARENA_WIRE_IDS
            self.assertEqual(self.make_transport.call_args.args[2], ARENA_WIRE_IDS)   # the wire guard is on
            self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12", "1032/1", "1032/8", "1032/7", "1019/1", "1032/1"])
            self.assertIn("state after: unchanged", text)
            self.assertIn("open challenge: yes; users 2, robots 1", text)
            self.assertIn("history listed 1, fetched 1, already stored 0", text)
            self.assertEqual(list((Path(d) / "arena" / "sessions").iterdir()), [])   # the fake wrote no stream files

    def test_earlier_sessions_without_a_hot_update_pack_is_a_clean_exit_1(self):
        import tempfile
        from unittest import mock
        from gamelab.client import hosted
        args = mock.Mock(live=False, to="127.0.0.1:9", pace=2.0, max_requests=30, max_records=20)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "arena" / "sessions" / "fetch-x").mkdir(parents=True)
            (Path(d) / "arena" / "sessions" / "fetch-x" / "000_a-b_dn.bin").write_bytes(b"\0\0\0\1x")
            with mock.patch.object(arena, "sessions_dir", lambda: Path(d) / "arena" / "sessions"), \
                    mock.patch.object(arena.fetch_records, "template", return_value={}), \
                    mock.patch.object(hosted, "hot_update_pool", return_value=None), \
                    mock.patch.object(arena.fetch_records, "make_transport", side_effect=AssertionError("socket")), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(arena.fetch(args, b"k" * 16, b"s" * 16, {"host": {}}, [], ["oppos"], uid=1), 1)
        self.assertIn("hot-update", err.getvalue())

    def test_a_login_with_the_report_flag_returns_17_and_opens_no_panel(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            code, text, t = self.run_fake(d, flags=("LocalArena_WeeklyReport",))
            self.assertEqual(code, 17)
            self.assertIn("weekly report: panel not opened\nstopped: mark (LocalArena_WeeklyReport)", text)
            self.assertEqual([i for i, _ in t.seen], ["11/1", "11/12"])

    def test_a_weekly_report_stop_returns_12(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            code, text, _ = self.run_fake(d, panels=[{"weekly": True}])
            self.assertEqual(code, 12)
            self.assertIn("stopped: weekly", text)
            self.assertIn("weekly report: yes", text)

    def test_a_state_stop_returns_11(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            code, text, _ = self.run_fake(d, panels=[{"ticket": 3}, {"ticket": 2}])
            self.assertEqual(code, 11)
            self.assertIn("state after: changed", text)
            self.assertIn("stopped: state", text)


class ClientBodies(unittest.TestCase):
    """The session's requests are the client's own (OPT-42 step 4): the hosted pack's `ed.ArenaProxy` calls and the
    captured `1032/1` requests."""

    def hosted(self):
        import json
        from gamelab.client.hosted import HostedRpc, hot_update_pool
        from gamelab.client.transport import MemoryTransport
        from gamelab.server import codec
        from gamelab.sim import host
        from tools import capture_coverage
        if not host.available():
            self.skipTest("needs the decoded hot-update pack (tools.decode_pkg)")
        rk, sk = codec.request_key(), codec.sign_key()
        game = next((p for p in (host.igame_dir() / "jsone" / "Game.json",
                                 capture_coverage.main_work() / "igame" / "jsone" / "Game.json") if p.is_file()), None)
        if rk is None or sk is None or game is None:
            self.skipTest("no keys or Game.json")
        cfg = json.loads(game.read_text(encoding="utf-8"))
        cfg = {**cfg, "host": {**cfg["host"], "gate": ["127.0.0.1:1"], "aoi": []}}
        t, now, con = MemoryTransport(), [0.0], []
        rpc = HostedRpc(t, rk, sk, lambda: now[0], pool=hot_update_pool())
        rpc.configure(cfg)
        t.register(on_connected=lambda: con.append(1))
        return rpc, t, now, con, rk

    def test_proxy_calls_send_the_sessions_modules_and_bodies(self):
        from gamelab.client import session
        rpc, *_ = self.hosted()
        lua = rpc._lua
        lua.execute("""REC = {}
          ed.Rpc.Send = function(self, m, b, cb) REC[#REC + 1] = {m, b} end
          ed.ArenaProxy:ReqOpenArenaMainView()
          ed.ArenaProxy:ReqGetOppoData()
          ed.ArenaProxy:ReqHisList()""")
        from gamelab.sim import host
        empty = lambda v: {k: empty(x) for k, x in v.items()} if isinstance(v, dict) else ({} if v == [] else v)  # noqa: E731
        got = [(r[1], empty(host.to_py(r[2]))) for r in (lua.globals().REC[i] for i in range(1, 4))]  # to_py: {} is []
        want = [(session.ARENA_MODULE, session.ARENA_BODIES[a]) for a in ("openPanel", "queryOppo", "queryHis")]
        print(f"arena bodies equal the client's own: {sum(g == w for g, w in zip(got, want))} of 3")
        self.assertEqual(got, want)

    def test_every_captured_open_panel_request_is_emitted_byte_equal(self):
        from gamelab import wire
        from gamelab.client import session
        from gamelab.server import codec
        from tools import capture_coverage, fetch_records
        rpc, t, now, con, rk = self.hosted()
        root = capture_coverage.main_work() / "captures" / "streams"
        if not root.is_dir():
            self.skipTest("no capture streams")
        got = []
        orig = rpc._encode
        rpc._lua.globals().PY.encode = lambda n, tbl: got.append(orig(n, tbl)) or got[-1]
        rpc.send(session.ARENA_MODULE, session.ARENA_BODIES["openPanel"], lambda d, c: None)
        for _ in range(60):
            now[0] += 0.25
            rpc.tick()
            if con:
                con.clear()
                rpc.deliver_connected()
            if t.sent:
                break
        self.assertEqual((len(got), codec.decode_request(t.sent[0], rk)["id"]), (1, "1032/1"))

        def strip(pb):   # cs.Up without cliSeq (1) and svrSeq (2): the counters differ by connection
            return [(n, w, v) for n, w, v in wire.parse(pb) if n not in (1, 2)]
        total = same = 0
        for up in sorted(p for r in root.iterdir() if r.is_dir() for p in r.glob("*_up.bin")):
            try:
                bodies = fetch_records.frames(up)
            except Exception:   # a stream of another host (TLS), not a gate stream
                continue
            for body in bodies:
                try:
                    req = codec.decode_request(body, rk)
                except Exception:
                    continue
                if req["id"] == "1032/1":
                    total += 1
                    same += strip(got[0]) == strip(codec.open_body(body, rk)[2])
        print(f"arena openPanel requests emitted byte-equal: {same} of {total}")
        self.assertTrue(total)
        self.assertEqual(same, total)


class RealCaptures(unittest.TestCase):
    """The two arena captures of the hot-update pack: every step of the rebuild holds for every challenge."""

    def test_check_counts(self):
        from gamelab.server import codec
        from gamelab.sim import host
        from tools import capture_coverage
        if not host.available():
            self.skipTest("needs the decoded hot-update pack (tools.decode_pkg)")
        if capture_coverage.work_key(capture_coverage.main_work()) is None:
            self.skipTest("needs the request key in WORK/keys")
        dirs, _ = real_captures.named("test_arena")  # one of them is enough
        if not dirs:
            self.skipTest(real_captures.needs("test_arena"))
        codec.request_key()
        with contextlib.redirect_stdout(io.StringIO()):
            n, ok = arena.check(dirs)
        self.assertGreater(n["all"], 0)
        self.assertTrue(ok, dict(n))


if __name__ == "__main__":
    unittest.main()
