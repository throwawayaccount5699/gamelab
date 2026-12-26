"""OPT-74: a leaderboard, the shared teams of its players and their records (`tools.fetch_records --board`,
`gamelab.client.board`) against a fake server. Made-up players, times and battles. Nothing opens a socket."""
import contextlib
import io
import json
import unittest
from unittest import mock

from gamelab.client import board, own
from gamelab.client import session as sess
from gamelab.sim import host
from tests import test_client_session as tc
from tests import test_own_records as base
from tools import fetch_records as fr

UID, OTHER_UID, QUERY, MEGA = base.UID, base.OTHER_UID, base.QUERY, base.MEGA
OPEN, SCROLL, SHARED = "1112/1", "1112/2", "1116/6"
WEEK, SHARE_ID, LIMIT = 3, 44, 999_999


class BoardServer(base.OwnServer):
    """Options beside `OwnServer`'s: `ranks` [uid] of the board, best first, `shared` {uid: record id} and `other` {uid: (kills, time
    value)} of a player who shared another battle than the ranked one."""

    def answer(self, req):
        id_, ranks = req["id"], self.opts.get("ranks", [])
        if id_ not in (OPEN, SCROLL, SHARED):
            return super().answer(req)
        up = base.message({OPEN: "cs_common.Up_RankOpenPanel", SCROLL: "rank.Up_Scroll", SHARED: "share_lineup.Up_QueryByUIDs"}[id_])
        up.ParseFromString(req["payload"])
        code = self.opts.get("refuse", {}).get(id_)
        self.asked.append((id_, list(up.uids) if id_ == SHARED else (up.typ, list(up.params))))
        if code:
            self.svr += 1
            self.queue.append(base.codec.encode_error(req["cliSeq"], self.svr, base.SVR_MS, code))
            return
        if id_ == SHARED:
            assert (up.type, up.id) == (6, SHARE_ID)
            m = base.message("share_lineup.Dn_QueryLineup")
            for u in up.uids:
                if u in self.opts.get("shared", {}):
                    m.lineups.add(uid=u, btRecordID=self.opts["shared"][u], btGroupID=99,
                                  **dict(zip(("param", "damage"), self.opts.get("other", {}).get(
                                      u, (5, LIMIT - 60_000 - ranks.index(u) - 1)))))
        else:
            assert id_ == OPEN or up.scrollTyp == 2
            m = base.message("cs_common.Dn_RankOpenPanel" if id_ == OPEN else "cs_common.Dn_Scroll", cnt=len(ranks))
            for i, u in list(enumerate(ranks, 1))[:20 if id_ == OPEN else None]:
                m.entries.add(rank=i, entryID=u, points=[5, LIMIT - 60_000 - i])
        self.answer_with(id_, m, req)


TARGET = board.BoardTarget("dream-hunt", [WEEK], SHARE_ID, UID, LIMIT)


class SessionTests(base.PackCase):
    def run_session(self, known=(), top=50, max_requests=600, targets=(TARGET,), **opts):
        clock = base.a_clock()
        t = BoardServer(clock, **opts)
        t.asked = []
        s = board.BoardSession(t, tc.KEY, tc.SIGN_KEY, tc.CFG, tc.TEMPLATE, lambda *_: list(targets), known, top=top,
                               pool=host.pool(), pace=2.0, max_requests=max_requests, clock=clock, expect_uid=UID)
        return s.run(), t, s

    def test_the_board_the_shared_teams_and_the_records(self):
        o, t, _ = self.run_session(ranks=[1, UID, 2, 3], shared={1: "a", 3: "c", UID: "mine"}, known={"c"})
        self.assertEqual((o.code, t.asked), (0, [(OPEN, (107, [WEEK])), (SHARED, [1, 2, 3]), (QUERY, "a")]), (o.stop, o.detail))
        b = o.board["dream-hunt"]
        self.assertEqual([(e["rank"], e["points"], e["bt"]) for e in b["entries"]],
                         [(i, [5, LIMIT - 60_000 - i], bt) for i, bt in ((1, "a"), (2, None), (3, None), (4, "c"))])
        self.assertNotIn(str(UID), json.dumps(o.board))
        self.assertEqual((o.queried, o.skipped_stored), (1, 1))

    def test_more_than_twenty_ranks_scroll_once_and_the_best_are_asked_for_last(self):
        ranks = list(range(101, 156))
        o, t, _ = self.run_session(ranks=ranks)
        self.assertEqual([a[0] for a in t.asked], [OPEN, SCROLL, SHARED, SHARED, SHARED])
        self.assertEqual([a[1] for a in t.asked[2:]], [ranks[40:50], ranks[20:40], ranks[:20]])
        self.assertEqual((o.code, len(o.board["dream-hunt"]["entries"])), (0, 50))
        o, t, _ = self.run_session(ranks=ranks, top=20)
        self.assertEqual(([a[0] for a in t.asked], len(o.board["dream-hunt"]["entries"])), ([OPEN, SHARED], 20))

    def test_a_shared_battle_that_is_not_the_ranked_one_is_marked(self):
        o, _, _ = self.run_session(ranks=[1, 2, 3], shared={1: "a", 2: "b"}, other={2: (4, LIMIT - 95_500)})
        self.assertEqual([(e["same"], e["seen"]) for e in o.board["dream-hunt"]["entries"]],
                         [(True, [5, LIMIT - 60_000 - 1]), (False, [4, LIMIT - 95_500]), (False, None)])

    def test_a_record_that_is_gone_is_counted_and_the_others_are_fetched(self):
        o, t, _ = self.run_session(ranks=[1, 2, 3], shared={1: "a", 2: "b", 3: "c"}, refuse={"a": own.RECORD_GONE})
        self.assertEqual((o.stop, o.code, o.gone, o.queried, o.refused), (None, 0, 1, 2, {}))
        self.assertEqual(t.asked[2:], [(QUERY, "a"), (QUERY, "b"), (QUERY, "c")])

    def test_an_empty_board_asks_for_nothing_more(self):
        o, t, _ = self.run_session()
        self.assertEqual((o.code, [a[0] for a in t.asked]), (0, [OPEN]), (o.stop, o.detail))

    def test_refusals_of_one_request_are_passed_over_and_a_server_code_stops(self):
        for refuse, code, asked in (({OPEN: 82010}, 0, [OPEN]), ({OPEN: 5001}, 0, [OPEN]), ({SHARED: 5001}, 0, [OPEN, SHARED]),
                                    ({OPEN: 1005}, 3, [OPEN])):
            with self.subTest(refuse=refuse):
                o, t, _ = self.run_session(ranks=[1], refuse=refuse)
                self.assertEqual((o.code, [a[0] for a in t.asked]), (code, asked))

    def test_the_budget_and_another_accounts_login_stop(self):
        o, t, _ = self.run_session(ranks=[1, 2], shared={1: "a", 2: "b"}, max_requests=5)
        self.assertEqual((o.stop, o.code, o.queried, len(o.board["dream-hunt"]["entries"])), ("budget", 9, 1, 2))
        o, t, _ = self.run_session(ranks=[1], uid=OTHER_UID)
        self.assertEqual((o.code, t.asked), (13, []))

    def test_nothing_else_is_sent(self):
        _, _, s = self.run_session(ranks=[1], shared={1: "a"})
        s._check("btrecord", {"queryBtRecord": "a"})
        for module, body in (("btrecord", {"queryBtRecord": "z"}), ("share_lineup", {"share": {"type": 6}}),
                             ("rank", {"openPanel": {"typ": 1, "params": []}}), ("bossRace", {"buyTickets": {}})):
            with self.subTest(module=module), self.assertRaises(sess.Forbidden):
                s._check(module, body)


class RowTests(base.PackCase):
    def test_the_rows_are_what_the_pack_sends_and_the_allow_list_is_exact(self):
        from gamelab.client.probe import Probe
        self.assertEqual(board.problems(host.pool(), Probe(host.pool())), [])
        self.assertEqual(board.WIRE_IDS, {"11/1", "11/12", "11/11", OPEN, SCROLL, SHARED, QUERY})


class TargetTests(unittest.TestCase):
    def test_the_week_and_its_list_come_from_the_login(self):
        day = 86400
        rows, weeks = {9: (2, 0, 0)}, {2: {w: (500 + w, 1, 0) for w in (1, 2, 3)}}
        login = mock.Mock()
        login.user.uid = UID
        login.user.schedules = [mock.Mock(id=9, openTs=100 * day, closeTs=121 * day, modifiedActiveTs=0, modifiedDebriefTs=0,
                                          spanID=2)]
        find = fr.hunt_target(rows, weeks, {44: 503}, lambda span: LIMIT, clock=lambda: 115 * day)
        self.assertEqual(find(login), TARGET)
        login.user.schedules = []
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertIsNone(find(login))
        self.assertRegex(out.getvalue(), r"^dream-hunt: no board to ask for: .+")


class CommandTests(base.CommandTests):
    """`run --board`, on the command harness of the own records."""
    __test__ = True

    def main(self, *argv, target=TARGET, **opts):
        first = lambda pack, name, rest: lambda login, bosses: rest(login, bosses) + ([target] if target else [])  # noqa: E731
        with mock.patch.object(base, "OwnServer", BoardServer), mock.patch.object(fr, "board_targets", first):
            return super().main(*argv, **opts)

    def test_own_battles_and_the_board_in_one_login(self):
        code, out, err = self.main("run", "--own", "megaBoss", "--board", "dream-hunt", "--acct", "acct1",
                                   mega={7: ["m"]}, ranks=[1, 2], shared={2: "b"}, owner={"b": 2})
        self.assertEqual(code, 0, out + err)
        t, _, allowed = self.servers[0]
        self.assertEqual([a[0] for a in t.asked], [MEGA, QUERY, OPEN, SHARED, QUERY])
        self.assertEqual(allowed, own.wire_ids(["megaBoss"]) | board.WIRE_IDS)
        self.assertIn("dream-hunt [3]: 2 ranks read of 2, 1 players shared a team", out)
        self.assertIn("  1: 5 kills, 60.0 s", out)
        self.assertIn("  2: 5 kills, 60.0 s, team shared", out)
        self.assertEqual(self.rows(), ([("m", UID, "megaBoss", 7, 0)], ["b", "m"]))
        with mock.patch.dict("os.environ", {"GAMELAB_HISTORY_DIR": str(self.work / "history"),
                                            "GAMELAB_WORK_DIR": str(self.work)}), fr.open_store() as st:
            self.assertEqual(st.db.execute("SELECT board, param, rank, record_id FROM board_entries ORDER BY rank").fetchall(),
                             [("dream-hunt", "[3]", 1, None), ("dream-hunt", "[3]", 2, "b")])
            self.assertEqual(st.db.execute("SELECT type, id, grp, record_id FROM share_lineups").fetchall(), [(6, 44, 99, "b")])

    def test_a_closed_hunt_and_the_plan_and_bad_arguments(self):
        code, out, _ = self.main("run", "--board", "dream-hunt", "--acct", "acct1", target=None)
        self.assertEqual((code, self.servers[0][0].asked), (0, []))
        self.assertIn("not open, or not reached: dream-hunt", out)
        code, out, _ = self.main("plan", "--board", "dream-hunt", "--acct", "acct1")
        self.assertEqual((code, len(self.servers)), (0, 1))
        self.assertIn("ranks 1-50: at most 5 requests before the records", out)
        for argv in (["--board", "tower"], ["--board", "dream-hunt", "--top", "0"], ["--board", "dream-hunt", "--top", "201"],
                     ["1", "--board", "dream-hunt"]):
            self.assertEqual(self.main("plan", *argv, "--acct", "acct1")[0], 2, argv)

    def test_the_lines_of_a_refused_a_stopped_and_another_battle(self):
        run = lambda *a, **o: self.main("run", "--board", "dream-hunt", "--acct", "acct1", *a, **o)[1]  # noqa: E731
        out = run(ranks=[1], refuse={OPEN: 5001})
        self.assertIn("refused panels: rank", out)
        self.assertNotIn("not reached", out)
        out = run("--max-requests", "5", ranks=[1, 2], shared={1: "a", 2: "b"}, owner={"a": 1, "b": 2})
        self.assertIn("stopped: budget", out)
        self.assertIn("2 ranks read of 2", out)
        self.assertNotIn("not reached", out)
        out = run(ranks=[1], shared={1: "a"}, owner={"a": 1}, other={1: (4, LIMIT - 95_500)})
        self.assertIn("  1: 5 kills, 60.0 s, another battle shared: 4 kills, 95.5 s", out)

    def test_the_live_guard_refuses_the_board_with_14(self):
        code, _, _ = self.main("run", "--board", "dream-hunt", "--acct", "acct1",
                               guard=mock.Mock(side_effect=fr.accounts.GuardError("held")))
        self.assertEqual((code, self.servers), (14, []))


# the harness's own tests run in test_own_records
for _n in [n for n in dir(base.CommandTests) if n.startswith("test_") and n not in vars(CommandTests)]:
    setattr(CommandTests, _n, None)

if __name__ == "__main__":
    unittest.main()
