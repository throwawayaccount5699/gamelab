"""tools.check_stage (SRV-16 step 2): the counting on hand-built messages, and the real counts on the captures.

Synthetic: a hand-made schema (tests/stage_schema) and fake builders, no game data. Real data (skips without the
hot-update work folder or the captures): no start reply differs in anything but influenceID, at least 28 are equal,
and every rebuilt input gives the engine outcome of the server's own input (properties, no snapshot).
"""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from gamelab.paths import WORK_DIR_NAME, main_checkout
from gamelab.server import battle
from tests.stage_schema import classes
from tools import check_stage as cs

cls = classes()


def data(seed=1, influence=0, group=7):
    return cls("msg.BtData")(mode=17, seed=seed, groupID=group, influenceID=influence)


def start(d=None, up=True, error=False, ms=1000):
    return ("start", cs.Start(object() if up else None, d, error, ms))


def builder(**kw):
    """A fake `build` that returns BtData(seed=seed, **kw), recording the users it was given."""
    seen = []

    def build(user, up, svr_ms, seed):
        seen.append(user)
        return None if kw.get("none") else data(seed, kw.get("influence", 0), kw.get("group", 7))
    build.seen = seen
    return build


class CountStarts(unittest.TestCase):
    def test_equal_and_influence_only_and_other(self):
        ev = [("connection", None), ("login", "u1"), start(data(4)), start(data(5, influence=3)),
              start(data(6, group=9))]
        c, names = cs.count_starts(ev, builder())
        self.assertEqual((c["total"], c["equal"], c["influence"], c["other"]), (3, 1, 1, 1))
        self.assertEqual(dict(names), {"groupID": 1})
        self.assertEqual(cs.start_text(c), "start replies: 1 of 3 equal the server's roundData; "
                                           "1 differs only in influenceID; 1 differ otherwise")

    def test_influence_plus_another_field_is_other(self):
        c, names = cs.count_starts([("login", "u"), start(data(1, influence=2, group=8))], builder())
        self.assertEqual((c["influence"], c["other"]), (0, 1))
        self.assertEqual(sorted(names), ["groupID", "influenceID"])

    def test_no_login_is_counted_not_skipped(self):
        ev = [("connection", None), start(data()), ("connection", None), ("login", "u"), start(data()),
              ("connection", None), start(data())]  # the login of the previous connection does not carry over
        c, _ = cs.count_starts(ev, builder())
        self.assertEqual((c["total"], c["equal"], c["no_login"]), (3, 1, 2))
        self.assertIn("2 with no login before them", cs.start_text(c))

    def test_error_reply_is_counted_apart(self):
        c, _ = cs.count_starts([("login", "u"), start(None, error=True)], builder())
        self.assertEqual((c["total"], c["error"], c["equal"], c["other"]), (1, 1, 0, 0))
        self.assertIn("1 with an error reply", cs.start_text(c))

    def test_reply_without_request(self):
        c, _ = cs.count_starts([("login", "u"), start(data(), up=False)], builder())
        self.assertEqual((c["no_request"], c["equal"]), (1, 0))

    def test_latest_login_is_given_to_the_builder(self):
        b = builder()
        cs.count_starts([("login", "old"), start(data()), ("login", "new"), start(data())], b)
        self.assertEqual(b.seen, ["old", "new"])

    def test_unbuildable_is_other(self):
        c, names = cs.count_starts([("login", "u"), start(data())], builder(none=True))
        self.assertEqual((c["other"], dict(names)), (1, {"(not built)": 1}))

    def test_differing_fields_names_unknown_bytes(self):
        a, b = data(), data()
        b.MergeFromString(b"\xf8\xff\x07\x01")  # an unknown field: same known fields, other bytes
        self.assertEqual(cs.differing_fields(a, b), ["(unknown fields)"])


def istart(influence, new=True, nosave=False, error=False, up=True):
    req = types.SimpleNamespace(isNewBattle=new, isNoSaveFormation=nosave) if up else None
    return start(None if error else data(1, influence), up=False, error=error) if not up else \
        ("start", cs.Start(req, None if error else data(1, influence), error, 1000))


class CountInfluence(unittest.TestCase):
    def counts(self, *evs):
        c = cs.count_influence(list(evs))
        return tuple(c[k] for k in ("replies", "nonzero", "gate", "nonzero_gate"))

    def test_nonzero_inside_the_gate(self):
        self.assertEqual(self.counts(istart(5)), (1, 1, 1, 1))

    def test_nonzero_not_new_battle(self):
        ev = istart(5, new=False)
        self.assertEqual(self.counts(ev), (1, 1, 0, 0))
        self.assertIn("0 of 1 of those", cs.influence_text(cs.count_influence([ev])))

    def test_nonzero_no_save_formation(self):
        self.assertEqual(self.counts(istart(5, nosave=True)), (1, 1, 0, 0))

    def test_zero_inside_the_gate(self):
        self.assertEqual(self.counts(istart(0)), (1, 0, 1, 0))

    def test_error_reply_not_counted(self):
        self.assertEqual(self.counts(istart(5, error=True)), (0, 0, 0, 0))

    def test_reply_without_request_not_counted(self):
        self.assertEqual(self.counts(istart(5, up=False)), (0, 0, 0, 0))

    def test_no_starts(self):
        c = cs.count_influence([("connection", None), ("login", "u")])
        self.assertEqual(cs.influence_text(c), "influenceID: 0 of 0 start replies non-zero; 0 of 0 of those on a new "
                                               "battle that saves its formation; 0 of 0 starts are such")

    def test_text_for_a_mix(self):
        ev = [("login", "u"), istart(0), istart(3)]
        self.assertEqual(cs.influence_text(cs.count_influence(ev)),
                         "influenceID: 1 of 2 start replies non-zero; 1 of 1 of those on a new battle that saves "
                         "its formation; 2 of 2 starts are such")


def cstart(ms, influence=0, new=True, nosave=False, stage=1, error=False, up=True, attempt=None, rec=None, cd=False):
    """A start event for `count_cells`; attemptCnt and recordBtID agree with the flags unless given."""
    req = types.SimpleNamespace(
        isNewBattle=new, isNoSaveFormation=nosave, arg=types.SimpleNamespace(stageID=stage),
        attemptCnt=(1 if new else 2) if attempt is None else attempt,
        recordBtID=("r" if nosave else "") if rec is None else rec) if up else None
    return ("start", cs.Start(req, None if error else data(1, influence), error, ms, cd))


CONN = ("connection", None)


class CountCells(unittest.TestCase):
    def cells(self, evs, try_time=60):
        c = cs.count_cells(evs, try_time, 5)
        return {k[1]: (c[("nz", k[1])], v) for k, v in c.items() if isinstance(k, tuple) and k[0] == "cell"}

    def test_cells_by_kind_formation_and_gap(self):
        got = self.cells([CONN, cstart(0, 5), cstart(1000, new=False), cstart(100000, new=False, nosave=True)])
        self.assertEqual(got, {("new", "own", "first"): (1, 1), ("retry", "own", "short"): (0, 1),
                               ("retry", "record", "long"): (0, 1)})

    def test_error_and_no_request_do_not_count_or_reset_the_gap(self):
        evs = [CONN, cstart(0), cstart(500, error=True), cstart(900, up=False), cstart(1000)]
        self.assertEqual(self.cells(evs), {("new", "own", "first"): (0, 1), ("new", "own", "short"): (0, 1)})

    def test_new_connection_resets_first(self):
        self.assertEqual(self.cells([CONN, cstart(0), CONN, cstart(1)]), {("new", "own", "first"): (0, 2)})

    def test_two_stages_keep_separate_gaps(self):
        got = self.cells([CONN, cstart(0, stage=1), cstart(10, stage=2), cstart(100000, stage=1)])
        self.assertEqual(got, {("new", "own", "first"): (0, 2), ("new", "own", "long"): (0, 1)})

    def test_gap_equal_to_threshold_is_long(self):
        self.assertEqual(self.cells([CONN, cstart(0), cstart(60000)]),
                         {("new", "own", "first"): (0, 1), ("new", "own", "long"): (0, 1)})
        self.assertEqual(self.cells([CONN, cstart(0), cstart(59999)])[("new", "own", "short")], (0, 1))

    def test_no_try_time_gives_first_and_later(self):
        evs = [CONN, cstart(0), cstart(10 ** 9)]
        self.assertEqual(self.cells(evs, None), {("new", "own", "first"): (0, 1), ("new", "own", "later"): (0, 1)})
        text = cs.cells_text(cs.count_cells(evs, None), None)
        self.assertTrue(text.endswith("(no campaign row: gaps not split)"), text)
        self.assertIn("new own later 0 of 1", text)

    def test_no_starts(self):
        c = cs.count_cells([CONN], 60)
        self.assertEqual(cs.cells_text(c, 60), "influenceID by request (non-zero of starts): none")
        self.assertIn("in 0 of 0;", cs.flags_text(c))
        self.assertIn("RetryCD on 0 of 0 new-battle replies and 0 of 0 retries", cs.flags_text(c))

    def test_no_campaign_row_says_so_in_the_upmax_clause(self):
        c = cs.count_cells([CONN, cstart(0, 5)], None, None)
        text = cs.flags_text(c, False)
        self.assertIn("UpMax in no campaign row;", text)
        self.assertNotIn("UpMax in 0 of", text)
        self.assertIn("UpMax in 0 of 1;", cs.flags_text(c))

    def test_text_order_and_flags(self):
        evs = [CONN, cstart(0, 5, cd=True), cstart(1, new=False, nosave=True), cstart(2, new=False)]
        c = cs.count_cells(evs, 60, 5)
        self.assertEqual(cs.cells_text(c, 60), "influenceID by request (non-zero of starts): new own first 1 of 1; "
                         "retry own short 0 of 1; retry record short 0 of 1")
        self.assertEqual(cs.flags_text(c), "request flags: isNewBattle equals attemptCnt == 1 in 3 of 3; "
                         "isNoSaveFormation equals a non-empty recordBtID in 3 of 3; non-zero influenceID equals the "
                         "campaign row's UpMax in 1 of 1; RetryCD on 1 of 1 new-battle replies and 0 of 2 retries")

    def test_disagreeing_flags_lower_the_counts(self):
        c = cs.count_cells([CONN, cstart(0, attempt=3), cstart(1, rec="x")], 60)
        self.assertEqual((c["flag_new"], c["flag_save"], c["n"]), (1, 1, 2))

    def test_nonzero_other_than_upmax_lowers_c(self):
        c = cs.count_cells([CONN, cstart(0, 4)], 60, 5)
        self.assertEqual((c["at_max"], c["nonzero"]), (0, 1))

    def test_four_field_start_still_works(self):
        s = cs.Start(None, None, True, 1)
        self.assertFalse(s.retry_cd)
        self.assertEqual(cs.count_cells([("start", s)], 60)["n"], 0)

    def test_root_missing_or_empty_exits_1_with_reason(self):
        from gamelab.server import codec
        from gamelab.sim import host
        if not host.available():
            self.skipTest("needs the decoded pack")
        for make in (False, True):
            err = io.StringIO()
            with tempfile.TemporaryDirectory() as t, contextlib.redirect_stderr(err), \
                    mock.patch.object(cs, "_switch_to_hotupdate"), \
                    mock.patch.object(codec, "request_key", return_value=b"k" * 16):
                root = Path(t) / "x"
                if make:
                    root.mkdir()
                rc = cs.main(["--root", str(root)])
            self.assertEqual(rc, 1)
            self.assertIn("no captures", err.getvalue())
            self.assertIn(str(root), err.getvalue())

    def test_root_applies_to_lines_7_and_8(self):
        from gamelab.server import codec
        from gamelab.sim import host
        if not host.available():
            self.skipTest("needs the decoded pack")
        evs = [CONN, ("login", "u"), tstart(0, stage=4, new=False), tstart(10), tstart(20)]
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(out), \
                mock.patch.object(cs, "_switch_to_hotupdate"), \
                mock.patch.object(codec, "request_key", return_value=b"k" * 16), \
                mock.patch.object(cs, "read_events", return_value=iter(evs)) as ev, \
                mock.patch.object(cs, "read_ends", return_value=iter([])), \
                mock.patch.object(cs, "read_battles", return_value=iter([])), \
                mock.patch.object(cs, "count_starts", return_value=(Counter(), Counter())), \
                mock.patch.object(cs, "influence_row", return_value=(60, 5)), \
                mock.patch.object(cs, "influence_params", return_value=PARAMS):
            (Path(t) / "s1").mkdir()
            (Path(t) / "s1" / "0_a-b_dn.bin").write_bytes(b"")
            cs.main(["--root", t])
        self.assertEqual(Path(ev.call_args.args[0]).parent.parent, Path(t))
        lines = out.getvalue().splitlines()
        self.assertTrue(any(l.endswith("0 earlier 0 of 1; 1 earlier 0 of 1") for l in lines), lines)
        self.assertTrue(any(l.startswith("rule fit over 2 new own starts") for l in lines), lines)

    def test_other_arguments_are_refused(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cs.main(["--x"]), 1)
            self.assertEqual(cs.main(["--root"]), 1)
        self.assertIn("--root", err.getvalue())


PARAMS = {"DefeatTryNum": 3, "DefeatTryTime": 60, "DefeatTryUpMax": 1, "UpMax": 10}


def tstart(ms, influence=0, stage=5, **kw):
    """A start for `count_tries`: new and own by default, on `stage`."""
    return cstart(ms, influence, stage=stage, **kw)


def prime(stage=5, ms=0):
    """A retry on `stage - 1` (in no cell) that makes `stage` count as entered in the captures."""
    return tstart(ms, stage=stage - 1, new=False)


def tries(evs, params=PARAMS):
    c = cs.count_tries(evs, params)
    cells = {k[1]: (c[("nz", k[1])], v) for k, v in c.items() if isinstance(k, tuple) and k[0] == "cell"}
    return c, cells


class CountTries(unittest.TestCase):
    def test_retry_and_record_start_raise_k_but_are_in_no_cell(self):
        evs = [CONN, ("login", "u"), prime(), tstart(10, new=False), tstart(20, nosave=True), tstart(30)]
        c, cells = tries(evs)
        self.assertEqual(cells, {2: (0, 1)})
        self.assertEqual(c["K"], 1)

    def test_folder_order_does_not_matter(self):
        a = [CONN, ("login", "u"), prime(ms=0), tstart(5000, 7), tstart(9000)]
        b = [CONN, ("login", "u"), tstart(3000, stage=5, new=False)]
        c1, cells1 = tries(a + b)
        c2, cells2 = tries(b + a)
        self.assertEqual(cells1, cells2)
        self.assertEqual(dict(c1), dict(c2))
        # time order on stage 5: retry at 3000 (k 0), then 5000 (k 1), 9000 (k 2)
        self.assertEqual(cells1, {1: (1, 1), 2: (0, 1)})

    def test_interleaved_connections_count_in_time_order(self):
        a = [CONN, ("login", "u"), prime(), tstart(2000)]
        b = [CONN, ("login", "u"), tstart(1000)]
        _, cells = tries(a + b)
        self.assertEqual(cells, {0: (0, 1), 1: (0, 1)})

    def test_ties_keep_read_order(self):
        _, cells = tries([CONN, ("login", "u"), prime(), tstart(5, 3), tstart(5)])
        self.assertEqual(cells, {0: (1, 1), 1: (0, 1)})

    def test_error_and_no_request_do_not_raise_k(self):
        evs = [CONN, ("login", "u"), prime(), tstart(10, error=True), tstart(20, up=False), tstart(30)]
        _, cells = tries(evs)
        self.assertEqual(cells, {0: (0, 1)})

    def test_two_uids_keep_separate_counts(self):
        evs = [CONN, ("login", "a"), prime(), tstart(10), CONN, ("login", "b"), prime(ms=20), tstart(30), tstart(40)]
        _, cells = tries(evs)
        self.assertEqual(cells, {0: (0, 2), 1: (0, 1)})

    def test_uid_is_read_from_the_login_message(self):
        evs = [CONN, ("login", types.SimpleNamespace(uid=1)), prime(), CONN,
               ("login", types.SimpleNamespace(uid=2)), tstart(10)]
        self.assertEqual(tries(evs)[1], {"before": (0, 1)})

    def test_stage_not_entered_goes_to_before(self):
        c, cells = tries([CONN, ("login", "u"), tstart(10, 3), tstart(20), tstart(30)])
        self.assertEqual(cells, {"before": (1, 3)})
        self.assertEqual(c["K"], 0)

    def test_k_zero_every_rule_predicts_zero(self):
        self.assertEqual(cs.predictions(0, PARAMS), (0,) * 6)

    def test_k_n_minus_one_all_at_predicts_zero(self):
        self.assertEqual(cs.predictions(2, PARAMS)[4], 0)
        self.assertEqual(cs.predictions(3, PARAMS)[4], 10)

    def test_k_2n_one_step_doubles_and_per_try_stays_at_u(self):
        p = {"DefeatTryNum": 2, "DefeatTryTime": 1, "DefeatTryUpMax": 3, "UpMax": 100}
        self.assertEqual((cs.predictions(2, p)[5], cs.predictions(4, p)[5]), (3, 6))
        q = {"DefeatTryNum": 2, "DefeatTryTime": 1, "DefeatTryUpMax": 1, "UpMax": 10}
        self.assertEqual(cs.predictions(40, q)[1:4], (10, 10, 10))
        self.assertEqual(cs.predictions(4, q)[5], 2)

    def test_fractional_values_round_three_ways(self):
        def three(n, d, u, k=1):
            return cs.predictions(k, {"DefeatTryNum": n, "DefeatTryTime": 1, "DefeatTryUpMax": d, "UpMax": u})[1:4]
        self.assertEqual(three(2, 1, 3), (1, 2, 2))  # 1.5: nearest rounds half up
        self.assertEqual(three(3, 1, 4), (1, 1, 2))  # 1.33
        self.assertEqual(three(3, 1, 5), (1, 2, 2))  # 1.67
        self.assertEqual(len({three(2, 1, 3), three(3, 1, 4), three(3, 1, 5)}), 2)
        self.assertEqual(three(4, 0.1, 5), (0, 0, 1))  # 0.125 from a float 0.1, exact through its decimal text
        self.assertEqual(three(2, 0.5, 4), (1, 1, 1))  # exactly 1

    def test_fit_counts_each_rule(self):
        # k = 0..3 observed 0, 10, 0, 10 against "no level" (0 0 0 0 -> 2 of 4) and "all at" (0 0 0 10 -> 3 of 4)
        evs = [CONN, ("login", "u"), prime(), tstart(10), tstart(20, 10), tstart(30), tstart(40, 10)]
        c, _ = tries(evs)
        self.assertEqual(c["K"], 4)
        self.assertEqual((c[("fit", 0)], c[("fit", 4)]), (2, 3))
        self.assertTrue(cs.fit_text(c).startswith("rule fit over 4 new own starts on stages entered in the captures: "
                                                  "no level 2; per try (floor) "))

    def test_params_none(self):
        c, cells = tries([CONN, ("login", "u"), prime(), tstart(10)], None)
        self.assertEqual(cells, {0: (0, 1)})
        self.assertEqual(cs.fit_text(c, False), "rule fit: no campaign row")
        self.assertIn("0 earlier 0 of 1", cs.tries_text(c))

    def test_no_starts(self):
        c, _ = tries([CONN])
        self.assertEqual(cs.tries_text(c), "influenceID by earlier starts of the stage (new own starts, non-zero of "
                                           "starts): none")
        self.assertTrue(cs.fit_text(c).startswith("rule fit over 0 new own starts on stages entered in the captures: "))

    def test_text_prints_no_stage_level_or_config_value(self):
        evs = [CONN, ("login", "u"), prime(4242), tstart(10, 777, stage=4242), tstart(20, stage=4242)]
        c = cs.count_tries(evs, {"DefeatTryNum": 91, "DefeatTryTime": 1, "DefeatTryUpMax": 1, "UpMax": 555})
        text = cs.tries_text(c) + cs.fit_text(c)
        for v in ("4242", "4241", "777", "555", "91"):
            self.assertNotIn(v, text)
        self.assertEqual(cs.tries_text(c), "influenceID by earlier starts of the stage (new own starts, non-zero of "
                                           "starts): 0 earlier 1 of 1; 1 earlier 0 of 1")

    def test_influence_params_missing_row_is_none(self):
        rt = types.SimpleNamespace(eval=lambda src: (lambda mode: None))
        self.assertIsNone(cs.influence_params(types.SimpleNamespace(_runtime=lambda: rt)))

    def test_influence_params_reads_the_four_columns(self):
        rt = types.SimpleNamespace(eval=lambda src: (lambda mode: (3, 60, 0.5, 10)))
        self.assertEqual(cs.influence_params(types.SimpleNamespace(_runtime=lambda: rt)),
                         {"DefeatTryNum": 3, "DefeatTryTime": 60, "DefeatTryUpMax": 0.5, "UpMax": 10})


class CountInputs(unittest.TestCase):
    def test_same_battle_in_two_streams_counts_once(self):
        battles = [("a", 1, 2), ("b", 3, 4), ("a", 1, 2)]
        c = cs.count_inputs(battles, lambda d, o: ([], True), lambda d, o, r: True)
        self.assertEqual((c["total"], c["rebuilt"], c["same"], c["seen"]), (2, 2, 2, 1))
        self.assertEqual(cs.input_text(c), "input rounds: 2 of 2 rebuilt equal the server's (oppoGs cleared); "
                                           "2 of 2 same engine outcome as on the server's input")

    def test_unequal_rebuild_unbuildable_and_engine_error(self):
        def rebuild(d, o):
            return None if d == 1 else ([], d != 2)

        def outcome(d, o, r):
            if d == 3:
                raise RuntimeError("lua")
            return d != 2
        c = cs.count_inputs([("a", 1, 0), ("b", 2, 0), ("c", 3, 0), ("d", 4, 0)], rebuild, outcome)
        self.assertEqual((c["total"], c["rebuilt"], c["same"], c["error"]), (4, 2, 1, 1))
        self.assertTrue(cs.input_text(c).endswith("; 1 engine errors"))


class Failed(unittest.TestCase):
    def test_rebuilt_differs_but_outcomes_match_fails(self):
        c = cs.count_inputs([("a", 1, 0), ("b", 2, 0)], lambda d, o: ([], d != 2), lambda d, o, r: True)
        self.assertEqual((c["total"], c["rebuilt"], c["same"]), (2, 1, 2))
        starts, ends = Counter(total=1, equal=1), Counter(total=1, same=1)
        self.assertTrue(cs.failed(starts, c, ends))
        c["rebuilt"] = 2
        self.assertFalse(cs.failed(starts, c, ends))

    def test_ends_with_no_login_are_not_failures_but_do_not_count_as_answered(self):
        # SIM-18: captures that begin mid-connection hold ends with no login before them
        c = Counter(total=1, rebuilt=1, same=1)
        starts = Counter(total=1, equal=1)
        self.assertFalse(cs.failed(starts, c, Counter(total=3, same=1, no_login=2)))
        self.assertTrue(cs.failed(starts, c, Counter(total=3, same=0, no_login=2)))  # the one with a login failed
        self.assertTrue(cs.failed(starts, c, Counter(total=2, same=0, no_login=2)))  # nothing was replayed
        # a start without a login next to an end without one: neither is a failure while the replayed ones match
        both = cs.count_starts([("connection", None), ("start", cs.Start(object(), None, False, 1)),
                                ("start", cs.Start(None, None, True, 2))], lambda *a: None)[0]
        self.assertEqual((both["total"], both["no_login"], both["error"]), (2, 1, 1))  # an error reply with no login is `error`, not no_login
        ev = [("connection", None), ("end", "e1"), ("login", "u"), ("end", "e2")]
        e = cs.count_ends(ev, lambda u, x: "accepted")
        st = Counter(total=2, equal=1, no_login=1)
        self.assertEqual((e["total"], e["no_login"], e["same"]), (2, 1, 1))
        self.assertFalse(cs.failed(st, c, e))

    def test_a_lost_login_fails(self):
        # SIM-18 review: a connection whose login is known (a login reply, or one carried over a reconnect) must not
        # leave an end without it, and an error reply on a no-login end is still no_login
        c, starts = Counter(total=1, rebuilt=1, same=1), Counter(total=1, equal=1)
        e = cs.count_ends([("connection", True), ("end", "e"), ("connection", False), ("end", "f")], lambda u, x: "accepted")
        self.assertEqual((e["no_login"], e["lost"]), (2, 1))
        self.assertTrue(cs.failed(starts, c, Counter(total=3, same=2, no_login=1, lost=1)))
        self.assertFalse(cs.failed(starts, c, Counter(total=3, same=2, no_login=1)))
        self.assertIn("(1 of them on a connection with a known login)", cs.end_text(e))


class OpenConnection(unittest.TestCase):
    def _msg(self, kind, ms):
        from types import SimpleNamespace as N
        return N(DESCRIPTOR=N(full_name="cs.Dn"), svrMs=ms, WhichOneof=lambda f: "conn",
                 conn=N(WhichOneof=lambda f: kind), login=kind == "login")

    def test_reconnect_carries_the_latest_earlier_login_of_the_folder(self):
        from types import SimpleNamespace as N
        cs._FOLDER_LOGINS.clear()
        files = {"000_dn.bin": [self._msg("login", 100)], "001_dn.bin": [self._msg("login", 900)],
                 "002_dn.bin": [self._msg("reconnect", 500)], "003_dn.bin": [self._msg("heartbeat", 600)]}
        find = lambda m, name: [N(heroes=[1], tag=m.svrMs)] if m.login else []  # noqa: E731
        msgs = lambda dn, pool, key, name: files[dn.name]  # noqa: E731
        with tempfile.TemporaryDirectory() as t:
            for n in files:
                (Path(t) / n).write_bytes(b"")
            from tools import lineup
            with mock.patch.object(lineup, "_messages", msgs), mock.patch.object(lineup, "_find", find):
                _, got, expects = cs.open_connection(Path(t) / "002_dn.bin", None, None)
                self.assertEqual((got.tag, expects), (100, True))  # not the login at 900, which is later
                _, got, expects = cs.open_connection(Path(t) / "001_dn.bin", None, None)
                self.assertEqual((got, expects), (None, True))  # its own login reply
                _, got, expects = cs.open_connection(Path(t) / "003_dn.bin", None, None)
                self.assertEqual((got, expects), (None, False))  # mid-connection: no login to expect
        cs._FOLDER_LOGINS.clear()


class CountEnds(unittest.TestCase):
    def test_answered_and_not(self):
        e = lambda tag: ("end", tag)  # noqa: E731
        ev = [("connection", None), ("login", "u"), e("acc"), e("ref"), e("bad"), e("boom"),
              ("connection", None), e("acc")]  # the last has no login before it
        answers = {"acc": "accepted", "ref": "refused", "bad": None}

        def answer(user, end):
            if end == "boom":
                raise RuntimeError("lua")
            return answers[end]
        c = cs.count_ends(ev, answer)
        self.assertEqual((c["total"], c["same"], c["accepted"], c["refused"], c["no_login"]), (5, 2, 1, 1, 1))
        self.assertIn("2 of 5 answered as the server did (1 accepted with the server's outcome, "
                      "1 refused with the server's code); 1 with no login", cs.end_text(c))

    def test_text_for_two_of_two(self):
        c = cs.count_ends([("login", "u"), ("end", 1), ("end", 2)], lambda u, e: ("accepted", "refused")[e - 1])
        self.assertEqual(cs.end_text(c), "end exchanges: 2 of 2 answered as the server did "
                                         "(1 accepted with the server's outcome, 1 refused with the server's code)")


class EngineGlue(unittest.TestCase):
    def test_import_needs_no_runtime_and_no_pack_is_unavailable(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": t}):
            self.assertFalse(battle.Engine().available())

    def test_engine_error_drops_the_runtime(self):
        e = battle.Engine()
        e._lua = object()
        with mock.patch("gamelab.sim.host.lua_shape", return_value={}), \
                mock.patch("gamelab.sim.host.run", side_effect=RuntimeError("boom")):
            with self.assertRaises(battle.EngineError):
                e.run(object())
        self.assertIsNone(e._lua)

    def test_regular_line_has_no_buff(self):
        e = battle.Engine()
        self.assertEqual(e.buffs((1, 2, 108, 2), 1000), [])


FLOOR_ENDS = 17  # SIM-18: ends with a login answered as the server did, measured (the starts' floor is 28)


class RealData(unittest.TestCase):
    def test_counts_on_the_captures(self):
        hot = main_checkout().parent / "afk-work-hotupdate"
        caps = main_checkout().parent / WORK_DIR_NAME / "captures" / "streams"
        if not (hot / "igame").is_dir() or not caps.is_dir():
            self.skipTest("needs the hot-update work folder and the captures")
        # a child process: other tests leave `host.pool()` cached from the default work folder (another pack), which
        # the engine must not mix with the hot-update pack
        env = {**os.environ, "GAMELAB_WORK_DIR": os.environ.get("GAMELAB_WORK_DIR") or str(hot)}
        run = subprocess.run([sys.executable, "-m", "tools.check_stage"], cwd=Path(__file__).resolve().parent.parent,
                             env=env, capture_output=True, text=True, timeout=600)
        rc, lines = run.returncode, run.stdout.splitlines()
        a = re.match(r"start replies: (\d+) of (\d+) equal .*?; (\d+) differs? only in influenceID; (\d+) differ otherwise",
                     lines[0])
        b = re.match(r"input rounds: (\d+) of (\d+) rebuilt .*; (\d+) of (\d+) same engine outcome", lines[1])
        c = re.match(r"end exchanges: (\d+) of (\d+) answered as the server did", lines[2])
        self.assertTrue(a and b and c, lines[:3])
        d = re.match(r"influenceID: (\d+) of (\d+) start replies non-zero; (\d+) of (\d+) of those on a new battle "
                     r"that saves its formation; (\d+) of (\d+) starts are such$", lines[3])
        self.assertTrue(d, lines)
        nonzero, replies, nonzero_gate, nz2, gate, replies2 = map(int, d.groups())
        self.assertEqual((nz2, replies2), (nonzero, replies))
        # the gate is ASSUMED (LD-15): the counts must be consistent, not equal
        self.assertTrue(nonzero_gate <= nonzero <= replies and gate <= replies and nonzero_gate <= gate)
        self.assertGreaterEqual(replies, 1)
        e = re.match(r"influenceID by request \(non-zero of starts\): (none|.*)", lines[4])
        f = re.match(r"request flags: .* in (\d+) of (\d+); .* in (\d+) of (\d+); .* in (\d+) of (\d+); RetryCD on "
                     r"(\d+) of (\d+) new-battle replies and (\d+) of (\d+) retries$", lines[5])
        self.assertTrue(e and f, lines)
        cells = [tuple(map(int, m)) for m in re.findall(r"(\d+) of (\d+)(?:;|$| \()", e.group(1))]
        self.assertTrue(all(n <= m for n, m in cells))
        self.assertEqual(sum(m for _, m in cells), replies)
        t7 = re.match(r"influenceID by earlier starts of the stage \(new own starts, non-zero of starts\): (none|.*)",
                      lines[6])
        t8 = re.match(r"rule fit over (\d+) new own starts on stages entered in the captures: (.*)", lines[7])
        self.assertTrue(t7 and t8, lines)
        pairs = [tuple(map(int, m)) for m in re.findall(r"(\d+) of (\d+)", t7.group(1))]
        self.assertTrue(all(n <= m for n, m in pairs))
        fits = [int(m) for m in re.findall(r" (\d+)(?:;|$)", t8.group(2))]
        self.assertEqual(len(fits), 6)
        self.assertTrue(all(x <= int(t8.group(1)) for x in fits))
        g = list(map(int, f.groups()))
        self.assertTrue(all(g[i] <= g[i + 1] for i in range(0, 10, 2)))
        nl = re.search(r"; (\d+) with no login before them \((\d+) of them on a connection with a known login\)", lines[2])
        # a mid-connection capture is not replayable; a login that was in the captures must reach its ends (a login
        # reply on the connection, or the folder's latest earlier one over a conn:reconnect)
        self.assertEqual(int(nl.group(2)) if nl else 0, 0)
        self.assertEqual(int(c.group(1)), int(c.group(2)) - (int(nl.group(1)) if nl else 0))  # every other one answered as the server did
        self.assertGreaterEqual(int(c.group(1)), FLOOR_ENDS)
        equal, total, _, other = map(int, a.groups())
        self.assertEqual(other, 0)
        self.assertGreaterEqual(equal, 28)
        self.assertLessEqual(equal, total)
        rebuilt, n, same, n2 = map(int, b.groups())
        self.assertEqual((n, same), (n2, n2))
        self.assertEqual(rebuilt, n)  # every rebuilt input round equals the server's
        self.assertGreater(n, 0)
        self.assertEqual(rc, 0)

    def test_missing_captures_names_the_reason(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"GAMELAB_WORK_DIR": t}), \
                contextlib.redirect_stderr(err):
            self.assertEqual(cs.main([]), 1)
        self.assertIn("no decoded pack", err.getvalue())


if __name__ == "__main__":
    unittest.main()
