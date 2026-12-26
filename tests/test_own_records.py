"""OPT-74: the account's own recorded battles (`tools.fetch_records --own`, `gamelab.client.own`) against a fake server.
Made-up accounts, ids and battles; the parts that run the game's Lua skip without the pack. Nothing opens a socket."""
import contextlib
import io
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab.client import own
from gamelab.client import session as sess
from gamelab.framing import Framing
from gamelab.server import codec
from gamelab.sim import host
from tests import test_client_session as tc
from tests.pack_state import hot_update_pack
from tools import accounts
from tools import fetch_records as fr

UID, OTHER_UID = 777000111, 888000222
ALIVE, DEAD, NOT_CREATED = 2, 3, 1
SVR_MS = 1_900_000_000_000
MODULES = ("Module_MegaBoss", "Module_DreamBoss")
MEGA, DREAM, QUERY = "1118/1", "1129/1", "1019/1"


def message(name, **kw):
    from google.protobuf import message_factory
    return message_factory.GetMessageClass(host.pool().FindMessageTypeByName(name))(**kw)


def record(bt, uid=UID, mode=36, damage=1234):
    rec = message("msg.BtRecord", id=bt, ts=5)
    rec.data.mode, rec.data.seed, rec.data.groupID = mode, 11, 99
    getattr(rec.data, "self").players.add(uid=uid)
    rec.output.result, rec.output.damage = 1, damage
    rec.output.rounds.add(result=1)
    return rec


class OwnServer(tc.FakeServer):
    """Answers the logins, a `megaBoss` push after the login reply, the panels and the records. Options: `uid`, `flags`,
    `modules` and `schedules` [(id, openTs)] of the login, `bosses` [(id, state)] (None: no push), `mega` {boss id: [battle
    ids]}, `dream` [(battle id, expireTs)], `race` [battle ids], `refuse` {request ID or battle id: error code}, `owner` {battle id: uid}.
    `asked` is [(request ID, argument)]."""
    folder = None

    def answer(self, req):
        o, id_, body = self.opts, req["id"], req["payload"]
        self.asked = getattr(self, "asked", [])
        if id_ == "11/11":
            return
        if id_.startswith("11/") and id_ != "11/12":
            return super().answer(req)
        if id_ == "11/12":
            names = host.pool().FindEnumTypeByName("enumx.Module").values_by_name
            m = message("conn.Dn_Login", startCliSeq=500)
            m.user.uid = o.get("uid", UID)
            tc.add_flags(m, o.get("flags", ("LocalArena_WeeklyReport",)))
            m.user.unlockedModules.extend(names[g].number for g in o.get("modules", MODULES))
            for i, opened in o.get("schedules", ()):
                m.user.schedules.add(id=i, openTs=opened)
            self.reply("11/12", m.SerializeToString(), req, tc.ITOKEN)
            if o.get("bosses", [(7, ALIVE)]) is not None:
                p = message("push.Push")
                for b, state in o.get("bosses", [(7, ALIVE)]):
                    p.megaBoss.login.bosses.add(bossID=b, state=state)
                p.megaBoss.login.SetInParent()
                self.queue.append(bytes([0x06]) + p.SerializeToString())
            return
        arg = body.decode() if id_ == QUERY else body if isinstance(body, int) else 0
        self.asked.append((id_, arg))
        refuse = o.get("refuse", {})
        if id_ in refuse or arg in refuse:
            self.svr += 1
            self.queue.append(codec.encode_error(req["cliSeq"], self.svr, SVR_MS, refuse.get(id_, refuse.get(arg))))
        elif id_ == QUERY:
            self.answer_with(id_, record(arg, o.get("owner", {}).get(arg, UID)), req)
        elif id_ == MEGA:
            self.answer_with(id_, message("mega_boss.Dn_OpenPanel", bossID=arg or 1, btIDs=o.get("mega", {}).get(arg, [])), req)
        elif id_ == DREAM:
            m = message("dream_boss.Dn_OpenPanel")
            for bt, expire in o.get("dream", ()):
                m.dreamBoss.groups.add().btIDs.add(btID=bt, expireTs=expire)
            self.answer_with(id_, m, req)
        elif id_ == "1040/1":
            m = message("boss_race.Dn_OpenPanel")
            for bt in o.get("race", ()):
                m.records.add(battleID=bt)
                m.weekBest.battleID = bt
            self.answer_with(id_, m, req)
        else:
            raise AssertionError(f"a request the server does not know: {id_}")

    def answer_with(self, id_, m, req):
        self.reply(id_, m.SerializeToString(), req, None, svr_ms=SVR_MS)

    def pump(self, timeout=0):
        self.down = getattr(self, "down", []) + [q for q in self.queue if q != "close"]
        return super().pump(timeout)

    def close(self):
        """Leave the stream files a real transport leaves, under an official-looking address."""
        if self.folder is not None and self.sent:
            f, stem = Framing("len:u32be"), "000_10.0.0.2.5000-203.0.113.5.443"
            (self.folder / f"{stem}_up.bin").write_bytes(b"".join(f.encode(bytes(b)) for b in self.sent))
            (self.folder / f"{stem}_dn.bin").write_bytes(b"".join(f.encode(b) for b in self.down))
            self.folder = None
        super().close()


def a_clock():
    now = [0.0]

    def clock():
        now[0] += 0.05
        return now[0]
    return clock


@unittest.skipUnless(host.available(), "needs the decoded pack")
class PackCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(hot_update_pack())
        if "1118/1" not in {r.id for r in own.screens.universe(host.pool()).values()}:
            raise unittest.SkipTest("the pack has no such panels")


class SessionTests(PackCase):
    def run_session(self, targets, known=(), max_requests=600, **opts):
        clock = a_clock()
        t = OwnServer(clock, **opts)
        t.asked = []
        s = own.OwnSession(t, tc.KEY, tc.SIGN_KEY, tc.CFG, tc.TEMPLATE, targets, known, pool=host.pool(), pace=2.0,
                           max_requests=max_requests, clock=clock, expect_uid=UID)
        return s.run(), t, s

    MEGA_7 = staticmethod(lambda login, bosses: [own.Target("megaBoss", {"openPanel": 7})])
    DREAMS = staticmethod(lambda login, bosses: [own.Target("dreamBoss", {"openPanel": {}})])

    RACE = staticmethod(lambda login, bosses: [own.Target("bossRace", {"openPanel": {}})])

    def test_the_dream_hunt_panel_is_not_sent_when_the_login_holds_its_flag_or_no_flag(self):
        for flags in (("BossRace_WeeklyEntry",), ()):
            with self.subTest(flags=flags):
                both = lambda *a: self.DREAMS(*a) + self.RACE(*a)   # noqa: E731
                o, t, _ = self.run_session(both, flags=flags, race=["a"])
                self.assertEqual((o.stop, o.code, o.detail, t.asked), ("mark", 17, "BossRace_WeeklyEntry", []))
        o, t, _ = self.run_session(self.RACE, race=["a"])
        self.assertEqual((o.code, t.asked), (0, [("1040/1", 0), (QUERY, "a")]), (o.stop, o.detail))
        o, t, _ = self.run_session(self.DREAMS, flags=("BossRace_WeeklyEntry",))   # a run without that panel goes on
        self.assertEqual((o.code, [i for i, _ in t.asked]), (0, [DREAM]))

    def test_the_boss_of_the_push_reaches_the_targets_and_its_battles_are_asked_for(self):
        seen = []

        def targets(login, bosses):
            seen.append((login.user.uid, bosses))
            return self.MEGA_7(login, bosses)
        o, t, _ = self.run_session(targets, bosses=[(3, DEAD), (7, ALIVE)], mega={7: ["a", "b", "a", ""]})
        self.assertEqual((o.code, seen), (0, [(UID, [(3, DEAD), (7, ALIVE)])]), (o.stop, o.detail))
        self.assertEqual(t.asked, [(MEGA, 7), (QUERY, "a"), (QUERY, "b")])
        self.assertEqual([(e["id"], e["module"], e["arg"], e["svr_ms"]) for e in o.listed],
                         [("a", "megaBoss", 7, SVR_MS), ("b", "megaBoss", 7, SVR_MS)])
        self.assertGreaterEqual(min(b - a for a, b in zip(t.times, t.times[1:])), 2.0)

    def test_no_boss_push_is_none_after_the_pace_and_not_a_wait_without_end(self):
        seen = []
        o, t, _ = self.run_session(lambda login, bosses: seen.append(bosses) or [], bosses=None)
        self.assertEqual((o.code, seen, t.asked, o.requests), (0, [None], [], 2))

    def test_a_panel_without_ids_asks_for_no_record(self):
        o, t, _ = self.run_session(self.MEGA_7)
        self.assertEqual((o.code, t.asked, o.listed), (0, [(MEGA, 7)], []))
        self.assertEqual(o.groups, [{"grp": "megaBoss", "svr_ms": SVR_MS, "listed": 0, "queried": 0}])

    def test_a_stored_id_and_an_expired_one_are_not_asked_for_and_the_newest_comes_first(self):
        now = SVR_MS // 1000
        o, t, _ = self.run_session(self.DREAMS, known={"have"},
                                   dream=[("old", now), ("mid", now + 10), ("have", now + 20), ("new", now + 30), ("ever", 0)])
        self.assertEqual(t.asked[1:], [(QUERY, "new"), (QUERY, "mid"), (QUERY, "ever")])
        self.assertEqual((o.code, o.expired, o.skipped_stored, o.queried, len(o.listed)), (0, 1, 1, 3, 5))

    def test_a_record_the_server_no_longer_has_is_counted_and_the_run_goes_on(self):
        o, t, _ = self.run_session(self.MEGA_7, mega={7: ["a", "b"]}, refuse={"a": own.RECORD_GONE})
        self.assertEqual((o.code, o.gone, o.queried, len(t.asked)), (0, 1, 1, 3))

    def test_a_server_error_of_one_request_is_counted_and_the_third_stops_the_run(self):
        both = lambda *a: self.MEGA_7(*a) + self.DREAMS(*a)  # noqa: E731
        o, t, _ = self.run_session(both, refuse={MEGA: 5001}, dream=[("d", 0)])
        self.assertEqual((o.code, o.refused, t.asked), (0, {5001: 1}, [(MEGA, 7), (DREAM, 0), (QUERY, "d")]))
        self.assertEqual(o.refused_panels, ["megaBoss"])
        o, t, _ = self.run_session(both, mega={7: ["a", "b", "c", "d"]}, refuse={"a": 5001, "b": 11020, "c": 5001})
        self.assertEqual((o.stop, o.code, o.refused, len(t.asked)), ("refusal", 3, {5001: 2, 11020: 1}, 4))

    def test_a_code_of_the_server_or_the_user_stops_the_run_at_once(self):
        code = host.pool().FindEnumTypeByName("errorx.Code").values_by_name
        lost, invalid = (code[n].number for n in ("SvrIDInfoLose", "SvrIDInvalid"))
        for refuse, asked in (({"a": 1005}, 2), ({MEGA: 1002}, 1), ({"a": 4010}, 2), ({MEGA: 4013}, 1),
                              ({MEGA: lost}, 1), ({"a": invalid}, 2)):
            with self.subTest(refuse=refuse):
                o, t, _ = self.run_session(self.MEGA_7, mega={7: ["a", "b"]}, refuse=refuse)
                self.assertEqual((o.stop, o.code, len(t.asked)), ("refusal", 3, asked))

    def test_a_panel_that_is_closed_to_the_account_is_left_out(self):
        o, t, _ = self.run_session(lambda *a: self.MEGA_7(*a) + self.DREAMS(*a), refuse={MEGA: 82010}, dream=[("d", 0)])
        self.assertEqual((o.code, o.closed, t.asked), (0, ["megaBoss"], [(MEGA, 7), (DREAM, 0), (QUERY, "d")]))

    def test_the_budget_stops_between_two_records(self):
        o, t, _ = self.run_session(self.MEGA_7, mega={7: ["a", "b", "c"]}, max_requests=4)
        self.assertEqual((o.stop, o.code, o.requests, o.queried), ("budget", 9, 4, 1))
        self.assertEqual(len(o.listed), 3)

    def test_another_accounts_login_stops_before_a_panel(self):
        o, t, _ = self.run_session(self.MEGA_7, uid=OTHER_UID)
        self.assertEqual((o.stop, o.code, t.asked, o.requests), ("account", 13, [], 2))

    def test_nothing_but_the_targets_and_the_listed_ids_is_sent(self):
        _, _, s = self.run_session(self.MEGA_7, mega={7: ["a"]})
        s._check("megaBoss", {"openPanel": 7})
        s._check("btrecord", {"queryBtRecord": "a"})
        for module, body in (("megaBoss", {"openPanel": 8}), ("megaBoss", {"showKilled": 7}), ("megaBoss", {"recvReward": 7}),
                             ("megaBoss", {"openPanel": 7, "buyTickets": {}}), ("btrecord", {"queryBtRecord": "z"}),
                             ("btrecord", {"queryBtRecord": "a", "saveBtRecord": {}}), ("dreamBoss", {"openPanel": {}})):
            with self.subTest(module=module, body=body), self.assertRaises(sess.Forbidden):
                s._check(module, body)


class RowTests(PackCase):
    def test_the_rows_are_what_the_pack_sends_and_every_panel_has_a_reader(self):
        from gamelab.client.probe import Probe
        self.assertEqual(own.problems(host.pool(), Probe(host.pool()), list(own.BY_MODULE)), [])
        self.assertEqual(set(own.IDS), set(own.BY_MODULE))
        for m, read in own.IDS.items():
            name = own.screens.universe(host.pool())[m, "openPanel"].reply
            self.assertIsInstance(read(message(name)), list, m)

    def test_the_allow_list_is_exact(self):
        self.assertEqual(own.wire_ids(["megaBoss"]), {"11/1", "11/12", "11/11", "1118/1", "1019/1"})
        self.assertEqual(own.wire_ids(own.BY_MODULE) - sess.LOGIN_IDS,
                         {"1118/1", "1129/1", "1040/1", "1124/1", "1109/1", "1022/1", "1019/1"})


class TargetTests(unittest.TestCase):
    def targets(self, bosses, modules=tuple(own.BY_MODULE), gates=(), schedules=(), window=None, rush=None):
        entry = lambda i, a, b: mock.Mock(id=i, openTs=a, closeTs=b)  # noqa: E731
        login = mock.Mock()
        login.user.schedules = [entry(*s) for s in schedules]
        got = fr.own_targets(modules, lambda _: frozenset(gates), lambda entries, boss: (window or {}).get(boss), rush or {},
                             clock=lambda: 100)(login, bosses)
        return [(t.module, t.body["openPanel"]) for t in got]

    def test_the_living_boss_then_a_dead_one_whose_schedule_runs(self):
        window = {3: (1, 50, 150), 4: (2, 10, 100), 5: (3, 101, 200)}
        bosses = [(3, DEAD), (4, DEAD), (5, DEAD), (6, DEAD), (7, ALIVE), (8, NOT_CREATED), (9, 0)]
        self.assertEqual(self.targets(bosses, gates=["Module_MegaBoss"], window=window), [("megaBoss", 7), ("megaBoss", 3)])

    def test_no_open_boss_and_no_boss_list_send_no_panel(self):
        for bosses in ([], None, [(3, DEAD), (8, NOT_CREATED)]):
            self.assertEqual(self.targets(bosses, gates=["Module_MegaBoss"]), [])

    def test_a_closed_gate_or_a_module_not_asked_for_sends_no_panel(self):
        self.assertEqual(self.targets([(7, ALIVE)]), [])
        self.assertEqual(self.targets([(7, ALIVE)], modules=("dreamBoss",), gates=["Module_MegaBoss", "Module_DreamBoss"]),
                         [("dreamBoss", {})])
        self.assertEqual(self.targets([], gates=["ScheduleType_GuildCoopBoss"]), [])   # the guild is a gate too

    def test_boss_rush_takes_the_param_of_its_open_schedule(self):
        rush = {1: 11, 2: 12, 3: 13}
        got = self.targets([], gates=["ScheduleType_BossRush"], schedules=[(1, 1, 100), (2, 1, 0), (3, 101, 0)], rush=rush)
        self.assertEqual(got, [("bossRush", 12)])


class CommandTests(PackCase):
    """`run --own` from its arguments to the store, on a transport that is the fake server."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        (self.work / "keys").mkdir()
        for name, uid in (("acct1", UID), ("acct2", OTHER_UID)):
            (self.work / "keys" / f"{name}.uid").write_text(f"{uid}\n", encoding="utf-8")
        (self.work / "igame").symlink_to(host.igame_dir())
        self.servers = []

    def main(self, *argv, live=True, guard=contextlib.nullcontext, **opts):
        from tools import packdiff

        def transport(folder, is_live, allowed_ids=None, request_key=None):
            t = OwnServer(a_clock(), **opts)
            t.folder, t.asked, t.allowed_ids, t.request_key = folder, [], allowed_ids, request_key
            self.servers.append((t, is_live, allowed_ids))
            return t
        out, err = io.StringIO(), io.StringIO()
        env = {"GAMELAB_WORK_DIR": str(self.work), "GAMELAB_HISTORY_DIR": str(self.work / "history")}
        with mock.patch.dict("os.environ", env), mock.patch.object(fr, "PACE_FLOOR", 0.01), \
                mock.patch.object(packdiff, "verify", lambda *a, **kw: Counter()), \
                mock.patch.object(fr, "inputs", lambda need_keys: (tc.KEY, tc.SIGN_KEY, tc.CFG, [])), \
                mock.patch.object(fr, "template", lambda *a, uid: tc.TEMPLATE), \
                mock.patch.object(fr, "first_gate", lambda *a: "203.0.113.5:443"), \
                mock.patch.object(fr, "make_transport", transport), \
                mock.patch.object(accounts, "live_guard", guard), \
                mock.patch("socket.create_connection", side_effect=AssertionError("a socket was opened")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = fr.main([*argv, "--pace", "0.01", *(("--live",) if live and argv[0] == "run" else ())])
            except SystemExit as e:
                code = e.code
        self.assertNotIn(str(UID), out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def rows(self):
        with mock.patch.dict("os.environ", {"GAMELAB_HISTORY_DIR": str(self.work / "history"),
                                            "GAMELAB_WORK_DIR": str(self.work)}), fr.open_store() as st:
            return (st.db.execute("SELECT record_id, uid, module, arg, expire_ts FROM own_records ORDER BY 1").fetchall(),
                    [r for r, in st.db.execute("SELECT record_id FROM records ORDER BY 1")])

    def test_own_battles_are_stored_and_marked_and_another_players_is_not(self):
        code, out, err = self.main("run", "--own", "--acct", "acct1", mega={7: ["a", "theirs"]}, dream=[("d", 2_000_000_000)],
                                   owner={"theirs": OTHER_UID})
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.rows(), ([("a", UID, "megaBoss", 7, 0), ("d", UID, "dreamBoss", 0, 2_000_000_000)],
                                       ["a", "d", "theirs"]))
        self.assertIn("own battles in the store: 2 of 3 listed; of another player 1, not stored 0", out)
        self.assertIn("not open, or not reached: bossRush, disaster, guildCoopBoss", out)
        t, live, allowed = self.servers[0]
        self.assertEqual((live, allowed), (True, own.wire_ids(own.DEFAULT)))
        self.assertNotIn("1040/1", allowed)     # it can clear a mark, so only a run that names it may send it
        # a second run asks the panels again and no record; a battle of a run of the other account is no own one of it
        code, out, _ = self.main("run", "--own", "megaBoss", "--acct", "acct1", mega={7: ["a", "theirs"]})
        self.assertEqual((code, self.servers[1][0].asked), (0, [(MEGA, 7)]))
        self.assertIn("already stored 2", out)
        self.assertEqual(self.servers[1][2], own.wire_ids(["megaBoss"]))
        self.main("run", "--own", "bossRace", "--acct", "acct1")
        self.assertIn("1040/1", self.servers[2][2])

    def test_a_stored_record_becomes_an_own_one_when_a_panel_lists_it(self):
        self.main("run", "--own", "megaBoss", "--acct", "acct1", mega={7: ["x"]}, owner={"x": OTHER_UID})
        self.assertEqual(self.rows(), ([], ["x"]))
        code, _, _ = self.main("run", "--own", "megaBoss", "--acct", "acct2", mega={7: ["x"]}, uid=OTHER_UID)
        self.assertEqual((code, self.rows()[0]), (0, [("x", OTHER_UID, "megaBoss", 7, 0)]))

    def test_no_open_boss_is_a_run_of_two_requests(self):
        code, out, err = self.main("run", "--own", "megaBoss", "--acct", "acct1", bosses=[(7, DEAD)])
        self.assertEqual((code, self.servers[0][0].asked), (0, []), err)
        self.assertIn("not open, or not reached: megaBoss", out)
        self.assertIn("requests sent: 2 of 600", out)

    def test_a_refused_panel_has_a_line_of_its_own(self):
        code, out, _ = self.main("run", "--own", "megaBoss", "dreamBoss", "--acct", "acct1", refuse={MEGA: 5001}, modules=(
            "Module_MegaBoss",))
        self.assertEqual(code, 0)
        self.assertIn("refused panels: megaBoss\nnot open, or not reached: dreamBoss\n", out)

    def test_a_store_that_does_not_open_prints_no_path(self):
        with mock.patch.object(fr, "open_store", side_effect=OSError(f"cannot read {self.work}")):
            code, out, err = self.main("run", "--own", "--acct", "acct1")
        self.assertEqual((code, self.servers), (1, []))
        self.assertIn("cannot open the store: OSError\n", err)
        self.assertNotIn(str(self.work), out + err)

    def test_the_budget_keeps_what_came_before_it(self):
        code, out, _ = self.main("run", "--own", "megaBoss", "--acct", "acct1", "--max-requests", "4", mega={7: ["a", "b"]})
        self.assertEqual((code, self.rows()[1]), (9, ["a"]))
        self.assertIn("not stored 1", out)
        self.assertEqual(self.main("run", "--own", "megaBoss", "--acct", "acct1", mega={7: ["a", "b"]})[0], 0)
        self.assertEqual([r[0] for r in self.rows()[0]], ["a", "b"])

    def test_another_accounts_login_is_13_and_marks_nothing(self):
        code, _, _ = self.main("run", "--own", "--acct", "acct1", uid=OTHER_UID, mega={7: ["a"]})
        self.assertEqual((code, self.rows()), (13, ([], [])))

    def test_the_live_guard_refuses_with_14_before_a_transport_is_made(self):
        code, _, err = self.main("run", "--own", "--acct", "acct1", guard=mock.Mock(side_effect=accounts.GuardError("held")))
        self.assertEqual((code, self.servers), (14, []))
        self.assertIn("refused: held", err)

    def test_a_stale_row_stops_the_command_before_the_login(self):
        bad = own.BY_MODULE["megaBoss"]._replace(digest="0" * 16)
        with mock.patch.dict(own.BY_MODULE, {"megaBoss": bad}):
            code, _, err = self.main("run", "--own", "megaBoss", "--acct", "acct1")
        self.assertEqual((code, self.servers), (1, []))
        self.assertIn("stale: megaBoss.openPanel", err)

    def test_plan_sends_nothing_and_bad_arguments_exit_2(self):
        code, out, _ = self.main("plan", "--own", "--acct", "acct1", "--max-requests", "50")
        self.assertEqual((code, self.servers), (0, []))
        self.assertIn("panels: 5 at most", out)
        for argv in (["plan", "--own", "tower"], ["plan", "1", "--own"], ["plan", "--group", "10", "--own"],
                     ["plan", "--share", "6:5", "--own"]):
            self.assertEqual(self.main(*argv, "--acct", "acct1")[0], 2, argv)
        self.assertEqual(self.main("run", "--own", live=False)[0], 2)   # neither --live nor --to
        self.assertEqual(self.main("run", "--own")[0], 2)               # no --acct


if __name__ == "__main__":
    unittest.main()
