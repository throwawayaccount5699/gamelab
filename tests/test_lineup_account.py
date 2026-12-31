"""tools.lineup account state (OPT-17): the player-wide parts from the login, newest by server time, one uid.

Synthetic: a hand-made schema with the field names of msg.BtPlayerSet and cs_common.Dn_User (one generic entry type
stands in for the equipment, talent and pet messages). Real data (skips without the work folder): every captured
template's parts rebuilt from the login before it equal the server's BtData.
"""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

from tools import lineup
from tools.info import scan_logins

U32, I64, F32, MSG, BOOL = 13, 3, 2, 11, 8
ONE, MANY = 1, 3


def _classes():
    f = descriptor_pb2.FileDescriptorProto(name="t_account.proto", package="t", syntax="proto3")

    def msg(name, *fields):
        m = f.message_type.add(name=name)
        for i, (fname, typ, label, *ref) in enumerate(fields, 1):
            m.field.add(name=fname, number=i, type=typ, label=label, **({"type_name": ".t." + ref[0]} if ref else {}))

    msg("Entry", ("a", U32, ONE), ("b", U32, MANY))
    msg("Hero", ("tid", U32, ONE), ("level", U32, ONE))
    msg("Avatar", ("id", U32, ONE), ("params", F32, MANY))
    msg("BtAvatarSet", ("gender", U32, ONE), ("curAvatars", MSG, MANY, "Avatar"))
    msg("BtPlayerFairy", ("tid", U32, ONE), ("level", U32, ONE), ("arg", U32, ONE))
    msg("BtPlayerSet", ("uid", I64, ONE), ("isLeader", BOOL, ONE), ("curAvatarSet", MSG, ONE, "BtAvatarSet"),
        ("heroes", MSG, MANY, "Hero"), ("buffs", MSG, MANY, "Entry"), ("jobEquips", MSG, MANY, "Entry"),
        ("fairies", MSG, MANY, "BtPlayerFairy"), ("duelArtifacts", MSG, MANY, "Entry"),
        ("epJobEquips", MSG, MANY, "Entry"), ("campTalents", MSG, MANY, "Entry"), ("campPets", MSG, MANY, "Entry"),
        ("fixLevelUp", U32, ONE), ("magicTalents", MSG, MANY, "Entry"))
    msg("BtSide", ("players", MSG, MANY, "BtPlayerSet"))
    msg("BtData", ("seed", U32, ONE), ("self", MSG, ONE, "BtSide"))
    msg("Fairy", ("tid", U32, ONE), ("level", U32, ONE))
    msg("SlotSet", ("slotID", U32, ONE), ("avatars", MSG, MANY, "Avatar"))
    msg("Dn_Avatar", ("gender", U32, ONE), ("curSlotID", U32, ONE), ("slotSets", MSG, MANY, "SlotSet"))
    msg("Dn_EpEquip", ("equips", MSG, MANY, "Entry"), ("jobEquips", MSG, MANY, "Entry"))
    msg("Dn_CampTalent", ("campTalents", MSG, MANY, "Entry"))
    msg("Dn_CampPet", ("campPets", MSG, MANY, "Entry"))
    msg("Dn_MagicTalent", ("talents", MSG, MANY, "Entry"))
    msg("Dn_User", ("uid", I64, ONE), ("heroes", MSG, MANY, "Hero"), ("jobEquips", MSG, MANY, "Entry"),
        ("avatar", MSG, ONE, "Dn_Avatar"), ("fairies", MSG, MANY, "Fairy"), ("epEquip", MSG, ONE, "Dn_EpEquip"),
        ("campTalent", MSG, ONE, "Dn_CampTalent"), ("campPet", MSG, ONE, "Dn_CampPet"),
        ("magicTalent", MSG, ONE, "Dn_MagicTalent"))
    pool = descriptor_pool.DescriptorPool()
    pool.Add(f)
    return (message_factory.GetMessageClass(pool.FindMessageTypeByName("t.BtData")),
            message_factory.GetMessageClass(pool.FindMessageTypeByName("t.Dn_User")))


BtData, DnUser = _classes()


def template():
    d = BtData(seed=7)
    p = d.self.players.add(uid=5, isLeader=True, fixLevelUp=0)
    p.curAvatarSet.gender = 1
    p.curAvatarSet.curAvatars.add(id=10, params=[0.5])
    p.heroes.add(tid=101, level=444)
    p.buffs.add(a=98, b=[16])
    p.jobEquips.add(a=1, b=[611111])
    p.epJobEquips.add(a=1, b=[8511111])
    p.campPets.add(a=1, b=[90])
    p.magicTalents.add(a=1, b=[18, 19])
    p.fairies.add(tid=8005, level=23)
    p.duelArtifacts.add(a=3, b=[4])
    return d


def login(**changes):
    u = DnUser(uid=5)
    u.heroes.add(tid=101, level=445)
    u.jobEquips.add(a=1, b=[611111])
    u.epEquip.jobEquips.add(a=1, b=[8511111])
    u.epEquip.equips.add(a=9)
    u.campPet.campPets.add(a=1, b=[90])
    u.magicTalent.talents.add(a=1, b=[18, 19])
    u.fairies.add(tid=8005, level=23)
    u.fairies.add(tid=8001, level=21)
    u.avatar.gender = 1
    u.avatar.curSlotID = 2
    u.avatar.slotSets.add(slotID=1).avatars.add(id=99)
    u.avatar.slotSets.add(slotID=2).avatars.add(id=10, params=[0.5])
    for f in changes.get("do", ()):
        f(u)
    return u


class Refresh(unittest.TestCase):
    def test_same_account_changes_nothing(self):
        d = template()
        out, status = lineup.refresh_account(d, login())
        self.assertEqual(out.SerializeToString(), d.SerializeToString())
        self.assertEqual(set(status), set(lineup.ACCOUNT_PARTS))
        self.assertEqual(set(status.values()), {"same"})

    def test_upgraded_parts_replaced_and_the_rest_kept(self):
        def upgrade(u):
            del u.magicTalent.talents[:]
            u.magicTalent.talents.add(a=1, b=[22, 23])
            u.epEquip.jobEquips[0].b[:] = [8511112]
            u.campPet.campPets[0].b[:] = [95]
            u.campTalent.campTalents.add(a=2, b=[1])
            u.fairies[0].level = 30
            u.avatar.curSlotID = 1
        d = template()
        out, status = lineup.refresh_account(d, login(do=[upgrade]))
        p = out.self.players[0]
        self.assertEqual(list(p.magicTalents[0].b), [22, 23])
        self.assertEqual(list(p.epJobEquips[0].b), [8511112])
        self.assertEqual(list(p.campPets[0].b), [95])
        self.assertEqual([(c.a, list(c.b)) for c in p.campTalents], [(2, [1])])
        self.assertEqual([(f.tid, f.level) for f in p.fairies], [(8005, 30)])  # the template's artifact only
        self.assertEqual([a.id for a in p.curAvatarSet.curAvatars], [99])
        for part in ("magicTalents", "epJobEquips", "campPets", "campTalents", "fairies", "curAvatarSet"):
            self.assertEqual(status[part], "changed", part)
        self.assertEqual((status["jobEquips"], status["uid"]), ("same", "same"))
        # template parts: heroes (per team from the roster), buffs, isLeader, duelArtifacts, fixLevelUp
        self.assertEqual([(h.tid, h.level) for h in p.heroes], [(101, 444)])
        self.assertEqual([(b.a, list(b.b)) for b in p.buffs], [(98, [16])])
        self.assertEqual((p.isLeader, len(p.duelArtifacts), p.fixLevelUp, out.seed), (True, 1, 0, 7))
        self.assertEqual(d.self.players[0].magicTalents[0].b[:], [18, 19])  # the template itself is untouched

    def test_unowned_artifact_and_missing_avatar_slot_keep_the_template(self):
        def drop(u):
            del u.fairies[:]
            u.avatar.curSlotID = 7
        out, status = lineup.refresh_account(template(), login(do=[drop]))
        p = out.self.players[0]
        self.assertEqual([(f.tid, f.level) for f in p.fairies], [(8005, 23)])
        self.assertEqual([a.id for a in p.curAvatarSet.curAvatars], [10])
        self.assertTrue(status["fairies"].startswith("template"))
        self.assertTrue(status["curAvatarSet"].startswith("template"))

    def test_account_info_hash_follows_the_parts_not_heroes_or_buffs(self):
        acc = {"uid": 5, "user_ms": 2, "user_dir": "/x/b", "template_ms": 1, "template_dir": "/x/a"}
        d = template()
        base = lineup.account_info(acc, {"uid": "same"}, d)
        self.assertEqual((base["login_capture"], base["template_capture"]), ("b", "a"))
        e = template()
        e.self.players[0].heroes[0].level = 1
        e.self.players[0].buffs[0].b[:] = [17]
        self.assertEqual(lineup.account_info(acc, {"uid": "same"}, e)["state"], base["state"])
        e.self.players[0].magicTalents[0].b[:] = [1]
        self.assertNotEqual(lineup.account_info(acc, {"uid": "same"}, e)["state"], base["state"])


class PlayAccount(unittest.TestCase):
    """The default takes the login's parts only when its server time is later than the template's."""

    def acc(self, user_ms, template_ms):
        d = template()
        return {"user": login(), "user_ms": user_ms, "data": d, "template_ms": template_ms}

    def talents(self, acc, mode):
        out, parts = lineup.play_account(acc, mode)
        return list(out.self.players[0].magicTalents[0].b), parts

    def test_template_newer_than_login_keeps_the_template(self):
        acc = self.acc(100, 200)
        acc["user"].magicTalent.talents[0].b[:] = [18, 19]
        acc["data"].self.players[0].magicTalents[0].b[:] = [22, 23]  # the server's newer state
        t, parts = self.talents(acc, "newest")
        self.assertEqual(t, [22, 23])
        self.assertEqual(set(parts.values()), {"template (template newer than login)"})
        self.assertEqual(self.talents(acc, "login")[0], [18, 19])  # forced
        self.assertEqual(self.talents(acc, "template")[0], [22, 23])

    def test_login_newer_than_template_is_played(self):
        acc = self.acc(300, 200)
        acc["user"].magicTalent.talents[0].b[:] = [18, 19]
        acc["data"].self.players[0].magicTalents[0].b[:] = [22, 23]
        self.assertEqual(self.talents(acc, "newest")[0], [18, 19])
        acc["user_ms"] = 200  # equal times: not later, the template stays
        self.assertEqual(self.talents(acc, "newest")[0], [22, 23])


class NoTemplate(unittest.TestCase):
    """OPT-65 step 1.2: an account with a login and no own `stage.startBattleRound` (`data` None) stops with a named
    error instead of `None.SerializeToString()`."""

    NOTE = "account acct1"
    LINE = "no stage.startBattleRound of account acct1 in the captures"

    def acc(self, user_ms):
        return {"user": login(), "user_ms": user_ms, "up": None, "data": None, "template_ms": None, "note": self.NOTE}

    def test_play_account_without_a_template_raises_in_every_mode(self):
        for mode in ("newest", "login", "template"):
            for user_ms in (300, 0, None):  # "newest" reaches both of its branches
                with self.subTest(mode=mode, user_ms=user_ms):
                    with self.assertRaises(lineup.NoTemplate) as c:
                        lineup.play_account(self.acc(user_ms), mode)
                    self.assertEqual(str(c.exception), self.LINE)

    def test_refresh_account_without_a_template_raises_no_template_not_attribute_error(self):
        with self.assertRaises(lineup.NoTemplate) as c:
            lineup.refresh_account(None, login())
        self.assertEqual(str(c.exception), "no stage.startBattleRound in the captures")

    def test_an_except_value_error_catches_it_and_prints_the_named_line(self):
        self.assertTrue(issubclass(lineup.NoTemplate, ValueError))
        try:
            lineup.play_account(self.acc(300))
        except ValueError as e:  # what a caller's existing handler does
            text = f"{e}"
        self.assertEqual(text, self.LINE)


class GuardedCallers(unittest.TestCase):
    """OPT-65 step 1.2: the callers that check `acc["data"] is None` themselves stop with their own text, as before,
    and never reach `play_account` (the others: tests/test_modes.py, tests/test_frontier.py)."""

    ACC = {"user": None, "user_ms": 5, "up": None, "data": None, "template_ms": None, "uid": 5, "name": None,
           "note": "account acct1", "deployed": []}

    def patches(self, stack, accounts):
        stack.enter_context(mock.patch("gamelab.sim.host.available", return_value=True))
        stack.enter_context(mock.patch("gamelab.sim.host.pool", return_value=None))
        stack.enter_context(mock.patch("gamelab.server.codec.request_key", return_value=b""))
        stack.enter_context(mock.patch.object(accounts, "read_account", return_value=dict(self.ACC)))
        return stack.enter_context(mock.patch.object(lineup, "play_account"))

    def test_share_image_raises_its_value_error(self):
        import contextlib
        from tools import share_image
        with contextlib.ExitStack() as stack:
            play = self.patches(stack, share_image.accounts)
            with self.assertRaises(ValueError) as c:
                share_image.units_on_field(["cap"], 1, [1])
        self.assertIs(type(c.exception), ValueError)
        self.assertEqual(str(c.exception), "no stage.startBattleRound of account acct1 in the captures")
        play.assert_not_called()

    def test_records_exits_with_its_line(self):
        import contextlib
        from tools import records
        args = SimpleNamespace(captures=["cap"], acct=None, uid=None, account_from=None)
        with contextlib.ExitStack() as stack:
            play = self.patches(stack, records.accounts)
            with self.assertRaises(SystemExit) as c:
                records._setup(args)
        self.assertEqual(c.exception.code, "no stage.startBattleRound of account acct1 in the captures")
        play.assert_not_called()

    def test_web_account_returns_2_with_its_line(self):
        import contextlib
        import io
        from tools import accounts, web
        args = SimpleNamespace(captures=["cap"], acct=None, uid=None, account_from=None)
        store = mock.Mock(stale=mock.Mock(return_value=[]))
        err = io.StringIO()
        with contextlib.ExitStack() as stack:
            play = self.patches(stack, accounts)
            stack.enter_context(mock.patch.object(lineup, "pack_hash", return_value="P"))
            stack.enter_context(mock.patch("tools.history.engine_digest", return_value="E"))
            stack.enter_context(mock.patch("gamelab.accounts.load", return_value={}))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = web._account(args, None, mock.Mock(), store)
        self.assertEqual(code, 2)
        self.assertTrue(err.getvalue().startswith("web: the account has no stage battle in the captures"), err.getvalue())
        play.assert_not_called()


def _u(uid):
    return SimpleNamespace(uid=uid)


class Choose(unittest.TestCase):
    """Rows as scan_captures gives them: logins (ms, n, dir, Dn_User), templates (ms, n, dir, uid, up, data)."""

    def test_newest_by_server_time_not_by_order(self):
        logins = [(300, 1, "made-up-new", _u(5)), (100, 2, "made-up-old", _u(5))]  # the newer one read first
        tpls = [(200, 3, "made-up-old", 5, "up2", "d2"), (150, 4, "made-up-old", 5, "up1", "d1")]
        login, tpl, note = lineup.choose(logins, tpls)
        self.assertEqual((login[2], tpl[5], note), ("made-up-new", "d2", "uid 5"))

    def test_same_time_falls_back_to_read_order(self):
        login, _, _ = lineup.choose([(0, 1, "a", _u(5)), (0, 2, "b", _u(5))], [])
        self.assertEqual(login[2], "b")

    def test_default_uid_is_the_newest_login_that_has_a_template(self):
        logins = [(100, 1, "a", _u(5)), (400, 2, "b", _u(6))]
        tpls = [(300, 3, "a", 5, "up5", "d5")]
        login, tpl, note = lineup.choose(logins, tpls)  # uid 6 is newest but has no template: uid 5 is played
        self.assertEqual((login[3].uid, tpl[5]), (5, "d5"))
        self.assertIn("uids seen: 5 (login 1970-01-01 00:00:00 UTC), 6 (login 1970-01-01 00:00:00 UTC)", note)
        self.assertIn("--uid picks another", note)
        login, tpl, _ = lineup.choose(logins, tpls, uid=6)  # asked for: no template, no fallback
        self.assertEqual((login[3].uid, tpl), (6, None))
        with self.assertRaises(ValueError):
            lineup.choose(logins, tpls, uid=7)
        with self.assertRaises(ValueError):
            lineup.choose([], tpls)

    def test_other_uids_template_never_used_and_no_template_at_all(self):
        logins = [(100, 1, "a", _u(5)), (400, 2, "b", _u(6))]
        tpls = [(300, 3, "a", 5, "up5", "d5"), (500, 4, "b", 6, "up6", "d6")]
        login, tpl, note = lineup.choose(logins, tpls)  # both have one: the newest login's uid
        self.assertEqual((login[3].uid, tpl[5]), (6, "d6"))
        self.assertIn("1 templates of other uids not used", note)
        login, tpl, _ = lineup.choose(logins, [])  # nobody has one: the newest login, template None
        self.assertEqual((login[3].uid, tpl), (6, None))

    def test_rows_without_server_time_warn_with_the_folder(self):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            lineup.choose([(0, 1, "/x/old-cap", _u(5)), (300, 2, "/x/new", _u(5))], [(300, 3, "/x/new", 5, "u", "d")])
        self.assertIn("old-cap", err.getvalue())
        self.assertNotIn("/x/new", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            lineup.choose([(100, 1, "/x/a", _u(5))], [(200, 2, "/x/a", 5, "u", "d")])
        self.assertEqual(err.getvalue(), "")

    def test_uid_and_account_are_run_options_only_account_decides_results(self):
        flags = dict(lineup.RUN_OPTIONS)
        self.assertEqual((flags["--uid"], flags["--account"]), ("uid", "account"))
        self.assertIn("account", lineup.RESULT_OPTIONS)
        self.assertNotIn("uid", lineup.RESULT_OPTIONS)


class AccountFrom(unittest.TestCase):
    """OPT-36: login replies of the fetch sessions beside the captures are ranked with the captures' (by server time);
    their templates and btrecord heroes are dropped."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.cap = self.base / "captures" / "streams" / "cap"
        self.cap.mkdir(parents=True)
        self.rows = {}  # folder -> (logins [(ms, uid)], templates [(ms, uid)], deployed Counter)

    def folder(self, kind, name, logins=(), templates=(), deployed=None, loopback=False):
        d = (self.cap if kind == "cap" else self.base / "records" / "sessions" / name)
        d.mkdir(parents=True, exist_ok=True)
        peer = "127.0.0.1.50000-127.0.0.1.10000" if loopback else "10.0.0.1.50000-203.0.113.5.10000"
        (d / f"000_{peer}_dn.bin").write_bytes(b"")
        self.rows[str(d)] = (list(logins), list(templates), deployed or {})
        return d

    def read(self, account_from="auto", uid=None):
        from collections import Counter

        def fake_scan(dirs, pool, key):
            lg, tp, dep = [], [], Counter()
            for i, d in enumerate(dirs):
                l, t, c = self.rows[str(d)]
                lg += [(ms, i * 10 + j, str(d), _u(u)) for j, (ms, u) in enumerate(l)]
                tp += [(ms, i * 10 + j, str(d), u, "up", f"data-{d.name}") for j, (ms, u) in enumerate(t)]
                dep.update(c)
            return lg, tp, dep
        with mock.patch.object(lineup, "scan_captures", side_effect=fake_scan):
            return lineup.read_account([self.cap], None, b"k", uid, account_from, table={})

    def test_no_session_folder_is_as_before(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)], {1: 2})
        acc = self.read()
        self.assertEqual((acc["user_ms"], acc["note"], acc["deployed"]), (100, "account an unregistered account", {1: 2}))

    def test_session_newer_than_every_capture_is_played_template_unchanged(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)], {1: 2})
        self.folder("s", "fetch-2", [(300, 5)], [(250, 5)], {9: 7})  # its template and records must not enter
        acc = self.read()
        self.assertEqual((acc["user_ms"], Path(acc["user_dir"]).name), (300, "fetch-2"))
        self.assertEqual((acc["data"], acc["template_ms"], dict(acc["deployed"])), ("data-cap", 90, {1: 2}))
        self.assertIn("fetch session", acc["note"])

    def test_capture_newer_than_every_session_wins_by_server_time(self):
        self.folder("cap", "cap", [(500, 5)], [(90, 5)])
        self.folder("s", "fetch-1", [(300, 5)])
        acc = self.read()
        self.assertEqual((acc["user_ms"], Path(acc["user_dir"]).name), (500, "cap"))

    def test_two_sessions_the_newer(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        self.folder("s", "fetch-1", [(200, 5)])
        self.folder("s", "fetch-2", [(300, 5)])
        self.assertEqual(Path(self.read()["user_dir"]).name, "fetch-2")

    def test_session_without_a_login_is_ignored(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        self.folder("s", "fetch-early")
        self.assertEqual(Path(self.read()["user_dir"]).name, "cap")

    def test_session_of_another_uid_is_not_played_and_is_listed(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        self.folder("s", "fetch-other", [(300, 6)])
        acc = self.read(uid=5)
        self.assertEqual((acc["uid"], Path(acc["user_dir"]).name), (5, "cap"))
        self.assertNotIn("6", acc["note"])
        with self.assertRaises(ValueError) as cm:  # two accounts and no choice: refused, naming no uid
            self.read()
        self.assertNotIn("5", str(cm.exception))

    def test_none_ignores_sessions_and_template_account_keeps_the_template(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        self.folder("s", "fetch-2", [(300, 5)])
        self.assertEqual(Path(self.read("none")["user_dir"]).name, "cap")
        acc = self.read("auto")
        acc["user"] = login()
        acc["data"] = template()
        acc["user_ms"], acc["template_ms"] = 300, 90
        out, parts = lineup.play_account(acc, "template")  # heroes from the login, the parts from the template
        self.assertEqual(set(parts.values()), {"template (--account template)"})

    def test_explicit_folder_is_scanned_for_logins(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        d = self.folder("s", "fetch-2", [(300, 5)])
        self.assertEqual(Path(self.read([str(d)])["user_dir"]).name, "fetch-2")

    def test_rejects(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        d = self.folder("s", "fetch-2", [(300, 5)])
        lo = self.folder("s", "offline", [(900, 5)], loopback=True)
        for bad in (["auto", str(d)], ["none", str(d)], ["auto", "none"], [str(self.base / "missing")], [str(lo)]):
            with self.assertRaises(ValueError, msg=bad):
                self.read(bad)

    def test_auto_skips_an_offline_server_run(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        self.folder("s", "offline", [(900, 5)], loopback=True)
        self.assertEqual(Path(self.read()["user_dir"]).name, "cap")

    def test_ipv6_host_ending_in_1b_is_not_loopback_but_the_loopback_hosts_are(self):
        d = self.base / "v6"
        d.mkdir()
        f = d / "000_10.0.0.1.50000-2001:db8::1b.443_dn.bin"
        f.write_bytes(b"")
        self.assertFalse(lineup.is_offline_run(d))
        for name in ("000_::1.50000-::1.10000_dn.bin", "000_127.0.0.1.1-10.0.0.1.443_dn.bin",
                     "000_10.0.0.1.1-localhost.443_dn.bin"):
            f.unlink()
            f = d / name
            f.write_bytes(b"")
            self.assertTrue(lineup.is_offline_run(d), name)

    def test_bad_value_stops_at_argument_parsing_with_its_own_message(self):
        import contextlib
        import io
        from tools import share_image, stage_pngs
        for main, argv in ((lineup.main, ["c", "--stage", "1"]), (stage_pngs.main, ["1"]),
                           (share_image.main, ["c", "--stage", "1", "--team", "1"])):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                main([*argv, "--account-from", "auto", "--account-from", str(self.base)])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("not mixed", err.getvalue())
            self.assertNotIn("need a login reply", err.getvalue())

    def test_account_is_resolved_once_and_passed_on(self):
        self.folder("cap", "cap", [(100, 5)], [(90, 5)])
        s1 = self.folder("s", "fetch-1", [(200, 5)])
        resolved = lineup.resolve_account_folders([self.cap], "auto")
        self.assertEqual(resolved, [str(s1)])
        self.folder("s", "fetch-2", [(300, 5)])  # a fetch finishing mid-run
        argv = lineup.run_argv(SimpleNamespace(**{**{a: None for _, a in lineup.RUN_OPTIONS}, "account_from": resolved}))
        self.assertEqual(argv, ["--account-from", str(s1)])
        self.assertEqual(Path(self.read(resolved)["user_dir"]).name, "fetch-1")
        self.assertEqual(lineup.resolve_account_folders([self.cap], "none"), ["none"])

    def test_render_passes_the_account_on_to_the_picture(self):
        from tools import share_image
        with mock.patch.object(share_image, "units_on_field", side_effect=ValueError("stop")) as m:
            with self.assertRaises(ValueError):
                share_image.render(["c"], 1, [1], self.base / "o.png", account_from=["none"])
        self.assertEqual(m.call_args.args[-2], ["none"])
        with mock.patch.object(lineup, "read_account", side_effect=ValueError("stop")) as m, \
                mock.patch("gamelab.sim.host.pool", return_value=None), \
                mock.patch("tools.share_image.codec.request_key", return_value=b"k"):
            with self.assertRaises(ValueError):
                share_image.units_on_field(["c"], 1, [1], account_from=["none"])
        self.assertEqual(m.call_args.kwargs["account_from"], ["none"])

    def test_logins_of_one_played_account_share_a_result_key(self):
        """OPT-36: two sessions with the same login content at other server times give one key; a changed hero, another."""
        from collections import Counter
        from tools import stage_pngs
        d = {k: self.folder("cap" if k == "cap" else "s", k, [(100, 5)] if k == "cap" else [(ms, 5)], [(90, 5)] if k == "cap" else ())
             for k, ms in (("cap", 0), ("s1", 200), ("s2", 300), ("s3", 400))}
        users = {str(d["s1"]): login(), str(d["s2"]): login(),
                 str(d["s3"]): login(do=[lambda u: setattr(u.heroes[0], "level", 500)])}

        def fake_scan(dirs, pool, key):
            lg = []
            for i, x in enumerate(dirs):
                for j, (ms, uid) in enumerate(self.rows[str(x)][0]):
                    lg.append((ms, i * 10 + j, str(x), users.get(str(x)) or login()))
            tp = [(90, 1, str(self.cap), 5, template(), template())] if str(self.cap) in map(str, dirs) else []
            return lg, tp, Counter({1: 2})

        keys = {}
        for name in ("s1", "s2", "s3"):
            with mock.patch.object(lineup, "scan_captures", side_effect=fake_scan):
                acc = lineup.read_account([self.cap], None, b"k", None, [str(d[name])], table={})
            data, parts = lineup.play_account(acc, "newest")
            info = lineup.account_info(acc, parts, data)
            digest = lineup.captures_digest(acc["user"], (acc["up"], acc["data"]), acc["deployed"])
            keys[name] = stage_pngs.result_key(1, {}, (98, 17), "t", digest, "p", "c", True, info)
            self.assertEqual(info["login_capture"], name)
        self.assertEqual(keys["s1"], keys["s2"])
        self.assertNotEqual(keys["s1"], keys["s3"])

    def test_option_is_passed_on_but_is_no_result_option(self):
        self.assertIn(("--account-from", "account_from"), lineup.RUN_OPTIONS)
        self.assertNotIn("account_from", lineup.RESULT_OPTIONS)


class RealSessions(unittest.TestCase):
    def test_fetch_session_logins_are_complete_and_change_no_deployed(self):
        """MEASURED: each fetch session that holds a login carries every top-level Dn_User field of the
        newest capture login of its uid up to then (a later patch can add a field), and read_account gives the same `deployed` with auto as with none."""
        from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
        streams = work_dir("captures") / "streams"
        if not streams.is_dir():
            streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        caps = sorted(p for p in streams.iterdir() if p.is_dir()) if streams.is_dir() else []
        sessions = lineup.account_folders(caps, "auto")
        if not caps or not sessions:
            self.skipTest("no capture streams or fetch sessions in the work folder")
        from gamelab.sim import host
        try:
            pool = host.pool()
        except Exception as e:
            self.skipTest(f"no schemas: {e}")
        from gamelab.server import codec
        key = codec.request_key()
        cap_logins = lineup.scan_captures(caps, pool, key)[0]
        self.assertEqual(scan_logins(caps, pool, key), cap_logins)
        fields = lambda u: {f.name for f, _ in u.ListFields()}  # noqa: E731
        checked = 0
        for d in sessions:
            for ms, _, _, u in lineup.scan_captures([d], pool, key)[0]:
                mine = [r for r in cap_logins if r[3].uid == u.uid and r[0] <= ms]
                if not mine:
                    continue
                newest = max(mine, key=lambda r: (r[0], r[1]))[3]
                self.assertLessEqual(fields(newest), fields(u), d.name)
                checked += 1
        if not checked:
            self.skipTest("no fetch session with a login of a captured uid")
        from tools import stage_pngs
        keys, groups = {}, {}
        for d in sessions:
            there = lineup.scan_captures([d], pool, key)[0]
            if not there:
                continue
            acc = lineup.read_account(caps, pool, key, there[0][3].uid, [str(d)])  # two accounts: name the folder's
            if Path(acc["user_dir"]).name != d.name:
                continue  # no login in this folder, or an older uid's
            data, parts = lineup.play_account(acc, "newest")
            info = lineup.account_info(acc, parts, data)
            digest = lineup.captures_digest(acc["user"], (acc["up"], acc["data"]), acc["deployed"])
            k = stage_pngs.result_key(1, {}, (0, 0), "t", digest, "p", "c", True, info)
            keys[d.name] = k
            groups.setdefault((info["uid"], digest, info["state"], tuple(sorted(info["parts"].items()))), set()).add(k)
        for g, ks in groups.items():
            self.assertEqual(len(ks), 1, "fetch sessions of one played account must share a result key")
        self.assertEqual(len(groups), len({k for ks in groups.values() for k in ks}))
        print(f"fetch sessions of one played account share a result key: {len(keys)} of {len(keys)} sessions,"
              f" {len({*keys.values()})} key(s)")
        from gamelab import accounts as registry
        table = registry.load()  # account 1's login when registered (the resolver; no uid is printed), else any
        uid = registry.pick(table, [], acct="acct1") if "acct1" in table else cap_logins[0][3].uid
        auto = lineup.read_account(caps, pool, key, uid, "auto")
        none = lineup.read_account(caps, pool, key, uid, "none")
        self.assertEqual(auto["deployed"], none["deployed"])


class RealData(unittest.TestCase):
    def test_templates_rebuilt_from_the_login_equal_the_servers(self):
        """MEASURED: each captured template's player-wide parts, rebuilt from the newest login of its uid before
        it, equal the server's BtData."""
        from gamelab.paths import WORK_DIR_NAME, main_checkout, work_dir
        streams = work_dir("captures") / "streams"
        if not streams.is_dir():
            streams = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        if not streams.is_dir():
            self.skipTest("no capture streams in the work folder")
        from gamelab.sim import host
        try:
            pool = host.pool()
        except Exception as e:  # no protos in the work folder
            self.skipTest(f"no schemas: {e}")
        from gamelab.server import codec
        key = codec.request_key()
        checked = 0
        for d in sorted(p for p in streams.iterdir() if p.is_dir()):
            logins, templates, _ = lineup.scan_captures([d], pool, key)
            for ms, n, _, uid, _, data in templates:
                prior = [r for r in logins if r[3].uid == uid and (r[0], r[1]) <= (ms, n)]
                if not prior:
                    continue
                user = max(prior, key=lambda r: (r[0], r[1]))[3]
                out, status = lineup.refresh_account(data, user)
                self.assertEqual(set(status.values()), {"same"}, (d.name, ms, status))
                self.assertEqual(out.SerializeToString(), data.SerializeToString(), (d.name, ms))
                roster = {h.tid: h.SerializeToString() for h in user.heroes}
                for h in data.self.players[0].heroes:
                    self.assertEqual(roster.get(h.tid), h.SerializeToString(), (d.name, ms, h.tid))
                checked += 1
        if not checked:
            self.skipTest("no template with a login before it")


if __name__ == "__main__":
    unittest.main()
