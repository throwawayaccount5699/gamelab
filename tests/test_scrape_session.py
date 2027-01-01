"""OPT-77: the jobs of one login that reads everything, their order, stops and index, without a server; and, when the pack is
in the work folder, the session over a fake server in memory and the command over a socket to this machine."""
import contextlib
import io
import json
import sqlite3
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gamelab import wire
from gamelab.client import ledger, readings, scrape, screens
from gamelab.client.probe import ProbeError, Sent
from gamelab.client.readings import Args, Source, replies
from tests import test_snapshot as ts
from tests.pack_state import hot_update_pack
from tests.readings_checks import UID
from tools import scrape as tool
from tools import scrape_evidence as evidence

HOUR = 3600


def row(module, action="openPanel", gate=("G",), kind="read-only", **kw):
    return screens.Row(module, action, "1/1", "msg.Empty", {action: {}}, kind, "READ IN CODE: made up", f"{module}.{action}",
                       gate=gate, digest="0" * 16, **kw)


def source(key, expand, name="s", kind="config", limit=10, ttl_h=20, needs=()):
    return Source(key, name, kind, "made up", limit, ttl_h, expand if callable(expand) else lambda ctx: expand, needs)


def ids(*numbers, **kw):
    return [Args((n,), label=f"id {n}", **kw) for n in numbers]


class FakeProbe:
    """Sends the argument back in the body; `how` says what a sender does instead."""

    def __init__(self, how=None):
        self.how, self.lua, self.calls = how, None, 0

    def emit(self, sender, args=()):
        self.calls += 1
        module, action = sender.split(".")
        good = Sent("Send", module, {action: {"id": list(args)}})
        if self.how == "error":
            raise ProbeError("made up")
        return {None: [good], "two": [good, good], "none": [], "notify": [good._replace(how="Notify")],
                "other module": [good._replace(module="gem")], "other action": [good._replace(body={"recycle": {}})],
                "two actions": [good._replace(body={**good.body, "recycle": {}})]}[self.how]


class Ctx:
    def __init__(self):
        self.got = {}

    def add(self, key, args, message):
        self.got.setdefault(key, []).append((args, message))

    def asked(self, key):
        return self.got.get(key, [])


class Walks(unittest.TestCase):
    """`Walk` with a made-up server: `answer(job)` gives a reply's content, or a number for a refusal."""

    def walk(self, rows, sources=(), answer=lambda job: "ok", gates=("G",), probe=None, hold=lambda *a: None, **kw):
        self.asked = []

        def parse(dn):
            module, action, content = dn
            return SimpleNamespace(**{module: SimpleNamespace(**{action: content})})

        def ask(job):
            self.asked.append((f"{job.module}.{job.action}", *job.body[job.action].get("id", ())))
            got = answer(job)
            return ("refused", None, got) if isinstance(got, int) else ("fetched", (job.module, job.action, got), None)
        w = scrape.Walk(scrape.units(rows, sources, **kw), scrape.Builder(probe or FakeProbe()), lambda login, svr: Ctx(),
                        {"G", "ScheduleType_Fair"}, parse, hold)
        w.start(None, 1, gates)
        for u in w.units:
            w.unit(u, ask)
        return w

    # ---- order and gates
    def test_what_is_open_today_comes_first_then_the_own_state_then_the_boards_then_the_rest(self):
        rows = [row("friend"), row("rank"), row("share_lineup"), row("mail"), row("mail", "queryMails"), row("tower"),
                row("sparring"), row("mine", gate=("ScheduleType_Fair",)), row("abyss", gate=("ScheduleType_Fair",))]
        self.walk(rows, [source(("mail", "queryMails"), ids(1))], gates=("G", "ScheduleType_Fair"))
        self.assertEqual([a[0] for a in self.asked],
                         ["abyss.openPanel", "mine.openPanel", "tower.openPanel", "sparring.openPanel", "mail.openPanel",
                          "rank.openPanel", "share_lineup.openPanel", "friend.openPanel", "mail.queryMails"])
        self.assertEqual(len(self.asked), len(set(self.asked)))   # each once

    BOARDS, REST, LISTS = ("rank", "openPanel"), ("rank", "scroll"), ("share_lineup", "queryLineup")

    def boards(self):
        """(rows, sources) of the boards tier and what comes behind it, in no order."""
        rows = [row(*k) for k in (("chat", "queryEmojis"), ("msgBoard", "queryTopic"), ("social", "queryUSummaryList"),
                                  ("rank", "getTopUSummaries"), ("btrecord", "queryBtRecord"), self.REST, self.BOARDS, ("share_lineup", "queryByUIDs"),
                                  ("share_lineup", "topX"), self.LISTS)]
        fair = {"gate": ("ScheduleType_Fair",)}
        rest = lambda ctx: [a._replace(args=(*a.args, 2)) for a, _ in ctx.asked(self.BOARDS)]   # noqa: E731
        return rows, [source(self.BOARDS, [*ids(1), *ids(2, **fair), *ids(3), *ids(4, **fair)], "boards"),
                      source(self.REST, rest, "rest", "reply", needs=(self.BOARDS,)),
                      source(("social", "queryUSummaryList"), ids(9)), source(("msgBoard", "queryTopic"), ids(9)),
                      source(("share_lineup", "queryByUIDs"), ids(9), needs=(self.LISTS,))]

    def test_the_boards_come_by_what_the_days_work_uses(self):
        rows, src = self.boards()
        gates, scrolled = ("G", "ScheduleType_Fair"), "rank.scroll"
        want = [("share_lineup.queryLineup",), ("share_lineup.topX",), ("share_lineup.queryByUIDs", 9), ("rank.openPanel", 2),
                ("rank.openPanel", 4), (scrolled, 2, 2), (scrolled, 4, 2), ("btrecord.queryBtRecord",), ("rank.openPanel", 1),
                ("rank.openPanel", 3), (scrolled, 1, 2), (scrolled, 3, 2), ("rank.getTopUSummaries",), ("social.queryUSummaryList", 9),
                ("chat.queryEmojis",), ("msgBoard.queryTopic", 9)]
        for _ in range(2):   # the same order each time
            self.walk(rows, src, gates=gates)
            asked = self.asked
            self.assertEqual(sorted(asked), sorted(want))
            groups = want[:3], want[3:5], want[5:7], want[7:8], want[8:10], want[10:12], want[12:14], want[14:]
            place = [next(i for i, group in enumerate(groups) if a in group) for a in asked]
            self.assertEqual(place, sorted(place), asked)
        self.walk(rows, src, gates=gates, only={self.REST})   # a part, and what it needs: all boards and all of their ranks
        self.assertEqual(self.asked, [a for a in want if a[0] in ("rank.openPanel", scrolled)])
        self.walk(rows, src, gates=gates, tiers=("boards",))
        self.assertEqual(self.asked, [a for a in asked if a[0].split(".")[0] in ("share_lineup", "rank", "btrecord")])

    def test_a_row_that_another_needs_goes_first_across_the_places_too(self):
        rows, _ = self.boards()
        src = [source(("share_lineup", "topX"), ids(1), needs=(("msgBoard", "queryTopic"),))]
        self.walk(rows, src)
        self.assertEqual([a[0] for a in self.asked[:3]], ["share_lineup.queryLineup", "msgBoard.queryTopic", "share_lineup.topX"])

    def test_a_row_moves_in_front_of_the_one_that_reads_its_reply_and_stays_in_with_only(self):
        rows = [row("tower"), row("friend")]
        rows.append(row("abyss", gate=()))
        src = [source(("abyss", "openPanel"), lambda ctx: ids(7), needs=(("friend", "openPanel"),))]
        for kw in ({}, {"only": {("abyss", "openPanel")}}, {"tiers": ("own",)}):
            with self.subTest(**kw):
                self.walk(rows, src, **kw)
                got = [a[0] for a in self.asked]
                self.assertLess(got.index("friend.openPanel"), got.index("abyss.openPanel"))
                self.assertEqual("tower.openPanel" in got, "only" not in kw)

    def test_a_closed_gate_is_not_sent_and_one_nobody_knows_is_a_gap(self):
        src = [source(("abyss", "openPanel"), [*ids(1, gate=("ScheduleType_Fair",)), *ids(2, gate=("Nobody",)), *ids(3)])]
        w = self.walk([row("tower", gate=("ScheduleType_Fair",)), row("maze", gate=("Nobody",)), row("hunt", gate=()),
                       row("abyss")], src)
        self.assertEqual(self.asked, [("abyss.openPanel", 3)])
        self.assertEqual([w.became((m, "openPanel")) for m in ("tower", "maze", "hunt", "abyss")],
                         ["not open", "gate not read", "gate not read", "fetched"])
        self.assertEqual(w.gaps(), {"gate not read": 1})

    # ---- bodies
    def test_a_sender_that_does_anything_but_the_one_request_sends_nothing(self):
        for how in ("two", "none", "notify", "other module", "other action", "two actions", "error"):
            with self.subTest(how=how):
                w = self.walk([row("abyss")], [source(("abyss", "openPanel"), ids(1))], probe=FakeProbe(how))
                self.assertEqual((self.asked, w.became(("abyss", "openPanel"))), ([], "builder failed"))

    def test_a_body_is_built_once_also_for_a_second_walk(self):
        probe = FakeProbe()
        build = scrape.Builder(probe)
        r, s = row("abyss"), source(("abyss", "openPanel"), ())
        self.assertEqual(build(r, s, Args((1,))), build(r, s, Args((1,))))
        self.assertEqual(probe.calls, 1)

    def test_a_source_that_fails_on_a_reply_sends_nothing_and_the_next_runs(self):
        w = self.walk([row("abyss"), row("maze")], [source(("abyss", "openPanel"), lambda ctx: ctx.nothing)])
        self.assertEqual((self.asked, w.became(("abyss", "openPanel"))), ([("maze.openPanel",)], "builder failed"))
        self.assertEqual(w.failures, [("abyss", "openPanel", "s", "AttributeError")])

    # ---- sources
    LIST, ITEM = ("tower", "openPanel"), ("tower", "queryTower")

    def listed(self, *numbers, **kw):
        src = source(self.ITEM, lambda ctx: ids(*(n for _, r in ctx.asked(self.LIST) for n in r)), kind="reply",
                     needs=(self.LIST,), **kw)
        return [row(*self.LIST), row(*self.ITEM)], [src], lambda job: numbers if job.key[:2] == self.LIST else "ok"

    def test_a_reply_that_lists_ids_adds_one_job_for_each_and_one_listed_twice_is_asked_once(self):
        w = self.walk(*self.listed(4, 5, 4))
        self.assertEqual(self.asked[1:], [("tower.queryTower", 4), ("tower.queryTower", 5)])
        self.assertEqual(w.gaps(), {})

    def test_a_bound_is_kept_and_what_is_beyond_it_is_counted(self):
        w = self.walk(*self.listed(1, 2, 3, 4, 5, limit=3))
        self.assertEqual((len(self.asked), w.gaps()), (4, {"bound reached": 2}))

    def test_no_reply_to_read_the_argument_from(self):
        rows, src, _ = self.listed()
        self.assertEqual(self.walk(rows, src, lambda job: ()).became(self.ITEM), "state not met")
        self.assertEqual(self.walk(rows, src, lambda job: 7).became(self.ITEM), "refused")
        rows[0] = rows[0]._replace(gate=("ScheduleType_Fair",))
        self.assertEqual(self.walk(rows, src).became(self.ITEM), "state not met")
        w = self.walk(rows[1:], [src[0]._replace(limit=0)])
        self.assertEqual(w.became(self.ITEM), "no source for the argument")

    def test_pages_go_on_to_the_first_empty_one_and_to_the_bound(self):
        def after(ctx):
            got = ctx.asked(self.ITEM)
            return ids(got[-1][0].args[0] + 1) if got[-1][1] else []
        src = lambda limit: [source(self.ITEM, ids(1), "first"),   # noqa: E731
                             source(self.ITEM, after, "pages", "reply", limit, needs=(self.ITEM,))]
        full = lambda n: lambda job: ["x"] if job.body["queryTower"]["id"][0] < n else []   # noqa: E731
        w = self.walk([row(*self.ITEM)], src(10), full(4))
        self.assertEqual(([a[1] for a in self.asked], w.gaps()), ([1, 2, 3, 4], {}))
        w = self.walk([row(*self.ITEM)], src(2), full(99))
        self.assertEqual(([a[1] for a in self.asked], w.gaps()), ([1, 2, 3], {"bound reached": 1}))

    def test_two_sources_that_give_the_same_request_send_it_once(self):
        self.walk([row(*self.ITEM)], [source(self.ITEM, ids(1, 2), "a"), source(self.ITEM, ids(2, 3), "b")])
        self.assertEqual([a[1] for a in self.asked], [1, 2, 3])

    def test_three_refusals_in_a_row_with_one_code_end_the_source_and_the_next_runs(self):
        for codes, asked in (((7, 7, 7), 3), ((7, 8, 7, 8), 5), ((7, 7, None, 7, 7), 5), ((8, 7, 7, 7), 4)):
            with self.subTest(codes=codes):
                answers = dict(enumerate(codes, 1))
                w = self.walk([row(*self.ITEM), row("maze")], [source(self.ITEM, ids(1, 2, 3, 4, 5))],
                              lambda job: answers.get(job.body.get("queryTower", {}).get("id", [0])[0]) or "ok")
                self.assertEqual(len(self.asked) - 1, asked)
                self.assertEqual(self.asked[-1], ("maze.openPanel",))
                self.assertEqual(sum(n for _, _, what, n in w.notes if what == "refused"),
                                 sum(c is not None for c in codes) + 5 - asked)

    def test_what_is_held_is_not_asked_and_its_reply_is_read(self):
        rows, src, answer = self.listed(4, 5)

        def hold(job, ttl_h, needed):
            self.assertEqual((ttl_h, needed), (0, True) if job.key[:2] == self.LIST else (20, False))
            return ("fetched earlier", (*self.LIST, (4, 5, 6)), None) if job.key[:2] == self.LIST else None
        w = self.walk(rows, src, answer, hold=hold)
        self.assertEqual(([a[1] for a in self.asked], w.became(self.LIST)), ([4, 5, 6], "fetched earlier"))
        w = self.walk(rows, src, answer, hold=lambda job, *_: ("refused earlier", None, 7) if job.key[:2] == self.ITEM else None)
        self.assertEqual((self.asked, w.became(self.ITEM)), ([("tower.openPanel",)], "refused earlier"))

    def test_held_jobs_do_not_cut_the_rest_of_their_source_short(self):
        rows, src, answer = self.listed(4, 5, 6, 7)
        w = self.walk(rows, src, answer, hold=lambda job, *_: ("held", None, 9) if job.body.get("queryTower", {}).get("id", [7])[0] < 7
                      else None)
        self.assertEqual((self.asked[1:], w.became(self.ITEM), w.gaps()), ([("tower.queryTower", 7)], "fetched", {"held": 3}))
        self.assertEqual(scrape.held_words(w.held), "held: code 9: tower.queryTower id 4, tower.queryTower id 5, tower.queryTower id 6")

    def test_a_corrected_gate_releases_a_wrong_argument_and_nothing_else_does(self):
        from gamelab.client.session import Codes
        uni, asked = {self.ITEM: SimpleNamespace(id="1137/2")}, []
        rows, gates = [row(*self.ITEM)], ("G", "ScheduleType_Fair")
        with ledger.Index(":memory:", True) as index:
            def ask(rows, src):
                hold = tool.holder(index, ledger.Chain(), None, uni, 1001, codes=Codes(argument=frozenset({15})))
                w = self.walk(rows, src, gates=gates, hold=lambda job, *a: asked.append(job) or hold(job, *a))
                return len(self.asked), w.became(self.ITEM)
            ask(rows, [source(self.ITEM, ids(3))])
            index.record("a", asked[-1], 1000, "refused", code=15)
            self.assertEqual(ask(rows, [source(self.ITEM, ids(3))]), (0, "held"))
            self.assertEqual(ask(rows, [source(self.ITEM, ids(3, gate=("ScheduleType_Fair",)))]), (1, "fetched"))   # of the set
            self.assertEqual(ask([rows[0]._replace(gate=gates)], [source(self.ITEM, ids(3))]), (1, "fetched"))   # of the row
            self.assertEqual(ask([rows[0]._replace(digest="1" * 16)], [source(self.ITEM, ids(3))]), (1, "fetched"))
            self.assertEqual(ask(rows, [source(self.ITEM, ids(3))._replace(evidence="read again")]), (1, "fetched"))
            self.assertEqual(ask(rows, [source(self.ITEM, ids(3))]), (0, "held"))

    def test_a_run_in_which_no_board_of_a_mode_is_open_is_finished(self):
        rows, src = self.boards()
        rows = [r for r in rows if r.key in (self.BOARDS, self.REST)]
        classes = {r.key: ("read-only", "READ IN CODE") for r in rows}
        for name, boards in (("closed", src[0]), ("none", source(self.BOARDS, ids(1, 3), "boards"))):
            with self.subTest(name):
                w = self.walk(rows, [boards, src[1]])
                self.assertEqual(self.asked, [("rank.openPanel", 1), ("rank.openPanel", 3), ("rank.scroll", 1, 2), ("rank.scroll", 3, 2)])
                self.assertEqual(scrape.last_line(None, None, scrape.results(classes, w), w.gaps()),
                                 "stopped: no; finished: read 2 of 2 requests")
        w = self.walk(rows, src[:2], lambda job: 7 if job.action == "openPanel" else "ok")   # refused: that is a gap
        self.assertEqual(w.became(self.REST), "refused")

    # ---- the last line
    CLASSES = {("a", "x"): ("changes", "schema"), ("a", "y"): ("changes", "ASSUMED"), ("a", "z"): ("never", "typed"),
               ("a", "n"): ("no data", "schema"), LIST: ("read-only", "READ IN CODE"), ITEM: ("read-only", "READ IN CODE"),
               ("maze", "openPanel"): ("read-only", "READ IN CODE")}

    def last(self, w, left=(), stop=None, detail=None):
        w.left = dict(left)
        return scrape.last_line(stop, detail, scrape.results(self.CLASSES, w), w.gaps())

    def test_a_run_is_finished_only_when_nothing_that_can_be_read_is_left_out(self):
        rows, src, answer = self.listed(4)
        closed = row("maze", gate=("ScheduleType_Fair",))
        line = self.last(self.walk([*rows, closed], src, answer))
        self.assertEqual(line, "stopped: no; finished: read 2 of 7 requests; left out: changes 1, never 1, no data 1, "
                               "not open 1, unknown effect 1")
        refuse = lambda job: 7 if job.module == "maze" else answer(job)   # noqa: E731
        for case, w, words in (
                ("refused", self.walk([*rows, row("maze")], src, refuse), "refused 1"),
                ("no source", self.walk([*rows, row("maze")], [*src, source(("maze", "openPanel"), (), limit=0)], answer),
                 "no source for the argument 1"),
                ("bound", self.walk([*rows, closed], *(lambda r, s, a: (s, a))(*self.listed(1, 2, limit=1))),
                 "argument sets left out of what was read: bound reached 1")):
            with self.subTest(case=case):
                self.assertIn("stopped: no; not finished: read 2 of 7", self.last(w))
                self.assertIn(words, self.last(w))
        for why in ("stale", "player text", "not asked for", replies.MARK, replies.NO_REPLY):
            with self.subTest(why=why):
                self.assertRegex(self.last(self.walk(rows, src, answer), {("maze", "openPanel"): why}), f"not finished: .*{why} 1")
        self.assertEqual(self.last(self.walk(rows, src, answer), stop="refusal", detail="11 in a row"),
                         "stopped: refusal (11 in a row)")


class EndingCodes(unittest.TestCase):
    """What a code that ends a run does to its job, without the pack: made-up numbers, and a table that marks every row Tips but one.
    The answer goes through the session's own rules (`_ask`, `_group`, `_ask_row`); only the request itself is made up."""

    def setUp(self):
        from lupa import LuaRuntime
        from gamelab.client import session as sess
        self.number = {n: c for c, n in sess.FEATURE_CODES.items()}
        names = [*sess.SKIP_CODES, *sess.ARGUMENT_CODES, *sess.ENDING_CODES, *sess.SERVER_CODES, "UserIsKicked", "Unread"]
        self.number |= {n: i for i, n in enumerate(names, 1)}
        self.assertEqual(len(self.number), len(names) + len(sess.FEATURE_CODES))   # no name is on two lists
        self.lua = LuaRuntime()
        self.lua.execute("rows = {} ed = {getDataTable = function() return rows end}")
        for n, i in self.number.items():
            self.lua.globals().rows[i] = self.lua.table(AlertType="Quit" if n == "UserIsKicked" else "Tips")
        self.sess, self.codes = sess, sess.read_codes(self.lua, self.pool())

    def pool(self, **moved):
        values = [SimpleNamespace(name=n, number=i) for n, i in {**self.number, **moved}.items()]
        return SimpleNamespace(FindEnumTypeByName=lambda name: SimpleNamespace(values=values))

    JOB = scrape.Job("tower", "queryTower", "sha1", {}, "s", "floor 3", "b")

    def ends(self, index, name, run, reply=True):
        """The run `run` ends at the job with the code `name`; its last line. `reply` False: the client's own check ends it."""
        s = object.__new__(scrape.ScrapeSession)
        s.walk, s._bodies, s._unit_of = SimpleNamespace(held=[], ended_by=None), {"tower": []}, {}
        s.out, s._changes, s.refusal_code = SimpleNamespace(refused={}, closed=[], opened={}), [], 82002   # of an earlier job
        s.skip, s.arguments, s.ending = self.codes.skip | set(self.sess.FEATURE_CODES), self.codes.argument, self.codes.ending
        s.record = lambda job, what, code, dn: index.record(run, job, 1000, what, code=code)

        def request(*a, **kw):
            if reply:
                s.refusal_code = self.number[name]
            raise scrape.Stop("signature" if name == "SignCheckFailed" else "refusal")
        s._request = request
        with self.assertRaises(scrape.Stop) as stop:
            s._ask(None, self.JOB)
        return scrape.last_line(stop.exception.reason, stop.exception.detail, {}, {}, s.walk.held, s.walk.ended_by)

    def hold(self, index, now=1001, **kw):
        uni = {self.JOB.key[:2]: SimpleNamespace(id="1137/2")}
        stored = SimpleNamespace(reply=lambda ask, module_id: b"reply")
        got = tool.holder(index, ledger.Chain("a", 1, ("a", "b", "c")), stored, uni, now, codes=self.codes, **kw)(self.JOB, 20, False)
        return got and got[0]

    def test_a_fault_of_the_server_names_its_job_and_holds_it_after_two_runs_in_a_row(self):
        for name in (*self.sess.SERVER_CODES, "ParamInvalid"):
            with self.subTest(name=name), ledger.Index(":memory:", True) as index:
                code = self.number[name]
                self.assertEqual(self.ends(index, name, "a"), f"stopped: server (code {code}); ended by tower.queryTower floor 3: code {code}")
                self.assertIsNone(self.hold(index))   # the next run asks it again
                self.ends(index, name, "b")
                self.assertEqual((self.hold(index), self.hold(index, retry_refused=True)), ("held", "held"))
                index.lift("tower", "queryTower", "read again", 1001)
                self.assertIsNone(self.hold(index))
                self.ends(index, name, "c")   # one entry since the lift
                self.assertIsNone(self.hold(index))
        with ledger.Index(":memory:", True) as index:   # another answer between them: not in a row; two different faults are
            for what, run in (("RedisError", "a"), (None, "b"), ("RedisError", "c")):
                self.ends(index, what, run) if what else index.record(run, self.JOB, 1000, "fetched", cli_seq=1, reply=b"x")
            self.assertIsNone(self.hold(index))
            self.ends(index, "DBError", "d")
            self.assertEqual(self.hold(index), "held")

    def test_a_hold_after_faults_of_the_server_ends_after_a_day_and_one_after_param_invalid_does_not(self):
        for first, second, ends in (("ServerInternal", "RpcxServerShutdown", True), ("ParamInvalid", "RedisError", True),
                                    ("RedisError", "ParamInvalid", True), ("ParamInvalid", "ParamInvalid", False)):
            with self.subTest(first=first, second=second), ledger.Index(":memory:", True) as index:
                self.ends(index, first, "a")
                self.ends(index, second, "b")   # both at 1000
                self.assertEqual(self.hold(index, 1000 + 24 * 3600 - 1), "held")
                self.assertEqual(self.hold(index, 1000 + 24 * 3600), None if ends else "held")
        for name in ("Unread", "RankTypeInvalid"):
            with self.subTest(name=name), ledger.Index(":memory:", True) as index:
                index.record("a", self.JOB, 1000, "stopped" if name == "Unread" else "refused", code=self.number[name])
                self.assertEqual(self.hold(index, 1000 + 365 * 86400), "held")

    def test_a_stop_by_the_clients_own_check_names_no_code_and_no_job(self):
        with ledger.Index(":memory:", True) as index:
            self.assertEqual(self.ends(index, "SignCheckFailed", "a", reply=False), "stopped: signature")
            self.assertEqual(index.answers(*self.JOB.key), [])

    def test_code_0_is_a_code_nobody_has_read(self):
        with ledger.Index(":memory:", True) as index, mock.patch.dict(self.number, {"Zero": 0}):
            self.assertEqual(self.ends(index, "Zero", "a"), "stopped: server (code 0); held: code 0: tower.queryTower floor 3")
            self.assertEqual(self.hold(index), "held")

    def test_a_kick_a_session_a_sign_or_a_rate_never_holds_however_often_it_ends_a_run(self):
        for name in (*sorted(self.sess.ENDING_CODES - {"ParamInvalid"}), "UserIsKicked"):
            with self.subTest(name=name), ledger.Index(":memory:", True) as index:
                for run in ("a", "b", "c"):
                    line = self.ends(index, name, run)
                    self.assertRegex(line, rf"^stopped: (server|signature)\b.*; ended by tower.queryTower floor 3: code {self.number[name]}$")
                    self.assertIsNone(self.hold(index))
            with ledger.Index(":memory:", True) as index:   # nor one of them and a fault of the server
                self.ends(index, "RedisError", "a")
                self.ends(index, name, "b")
                self.assertIsNone(self.hold(index))

    def test_an_unread_code_holds_at_once_until_it_is_on_a_list_or_lifted(self):
        with ledger.Index(":memory:", True) as index:
            code = self.number["Unread"]
            self.assertEqual(self.ends(index, "Unread", "a"), f"stopped: server (code {code}); held: code {code}: tower.queryTower floor 3")
            self.assertEqual(self.hold(index), "held")
            index.lift("tower", "queryTower", "read again", 1001)
            self.assertIsNone(self.hold(index))

    def test_a_list_that_goes_on_after_an_ending_code_or_a_moved_number_is_refused(self):
        self.assertNotIn(self.number["Unread"], self.codes.read)
        self.assertLess(self.codes.fault, self.codes.ending)
        for name in ("RedisError", "CliVersionCheckFailed"):
            with mock.patch.dict(self.sess.SKIP_CODES, {name: "made up"}), self.assertRaisesRegex(ValueError, f"changed for {name}$"):
                self.sess.read_codes(self.lua, self.pool())
        self.lua.globals().rows[99999] = self.lua.table(AlertType="Tips")
        with self.assertRaisesRegex(ValueError, "changed for ScheduleClosed$"):   # its old number would mean something else
            self.sess.read_codes(self.lua, self.pool(ScheduleClosed=99999))


class IndexAndFreshness(unittest.TestCase):
    NOW = 1_000_000

    def setUp(self):
        self.index = ledger.Index(":memory:", True)
        self.addCleanup(self.index.close)
        self.stored = SimpleNamespace(reply=lambda ask, module_id: b"reply")

    def job(self, n=1):
        return scrape.Job("tower", "queryTower", f"sha{n}", {}, "s", "")

    def run_(self, name, at, stop, scope="all", pack="1", chain=None):
        self.index.begin(name, chain or ledger.Chain(), scope, pack, at)
        if stop != ledger.UNFINISHED:
            self.index.end(name, stop, None, 5)

    def chain(self, scope="all", pack="1"):
        return self.index.chain(scope, pack, self.NOW, 6 * HOUR)

    def test_a_stopped_run_is_gone_on_from_for_six_hours_on_the_same_pack(self):
        for name, at, stop, kw, on in (("a", 5, "disconnect", {}, True), ("b", 7, "disconnect", {}, False), ("c", 5, None, {}, False),
                                       ("d", 5, "budget", {"pack": "2"}, False), ("e", 5, "budget", {"scope": "own"}, False),
                                       ("f", 5, ledger.UNFINISHED, {}, True)):   # f: the process was killed
            with self.subTest(name):
                self.index.db.execute("DELETE FROM runs")
                self.run_(name, self.NOW - at * HOUR, stop, **kw)
                self.assertEqual(self.chain().sessions, (name,) if on else ())

    def test_a_chain_counts_from_its_first_run_and_ends_with_one_that_ends_by_itself(self):
        self.run_("a", self.NOW - 5 * HOUR, "disconnect")
        self.index.record("a", self.job(1), self.NOW - 5 * HOUR, "refused", code=7)
        self.index.record("a", self.job(2), self.NOW - 5 * HOUR, "refused", code=7)
        first = self.chain()
        self.run_("b", self.NOW - HOUR, "budget", chain=first)
        self.index.record("b", self.job(2), self.NOW - HOUR, "fetched", cli_seq=9)
        got = self.chain()
        self.assertEqual((got.name, got.since, got.sessions), ("a", self.NOW - 5 * HOUR, ("b", "a")))
        self.assertEqual(self.index.refused(self.NOW - 6 * HOUR), {("tower", "queryTower", "sha1")})   # the other answered since
        self.assertEqual(self.index.chain("all", "1", self.NOW + 2 * HOUR, 6 * HOUR), ledger.Chain())
        self.run_("c", self.NOW, None, chain=got)
        self.assertEqual(self.chain(), ledger.Chain())

    def test_the_refusals_of_every_scope_count_for_six_hours(self):
        for n, (name, scope, hours, stop) in enumerate((("a", "all", 7, "refusal"), ("b", "own", 5, "refusal"), ("c", "rank.openPanel", 1, None))):
            self.run_(name, self.NOW - hours * HOUR, stop, scope)
            self.index.record(name, self.job(n), self.NOW - hours * HOUR, "refused", code=7)
        self.assertEqual({sha for *_, sha in self.index.refused(self.NOW - 6 * HOUR)}, {"sha1", "sha2"})

    def hold(self, ttl_h, chain=ledger.Chain(), needed=False, **kw):
        uni = {("tower", "queryTower"): SimpleNamespace(id="1137/2")}
        got = tool.holder(self.index, chain, self.stored, uni, self.NOW, **kw)(self.job(), ttl_h, needed)
        return got and got[0]

    def test_an_answer_is_fresh_within_its_hours_for_ever_or_never(self):
        self.index.record("a", self.job(), self.NOW - 19 * HOUR, "fetched", cli_seq=1, reply=b"x")
        self.assertEqual([self.hold(t) for t in (20, 19, 0, None)], ["fresh", None, None, "fresh"])
        self.assertEqual(self.hold(0, ledger.Chain("a", 1, ("a",))), "fetched earlier")   # in a stopped run: also a panel

    def test_an_answer_whose_file_is_gone_is_asked_again_when_a_source_reads_it(self):
        self.index.record("a", self.job(), self.NOW, "fetched", cli_seq=1, reply=b"x")
        self.stored = SimpleNamespace(reply=lambda ask, module_id: None)
        self.assertEqual((self.hold(20), self.hold(20, needed=True)), ("fresh", None))

    def test_a_refused_job_waits_a_day_and_one_of_a_closed_feature_for_retry_refused(self):
        for code, hours, held in ((4242, 23, True), (4242, 25, False), (1009, 25, True), (1009, 2500, True)):
            with self.subTest(code=code, hours=hours):
                self.index.record("a", self.job(), self.NOW - hours * HOUR, "refused", code=code)
                self.assertEqual(self.hold(None), "refused earlier" if held else None)
                self.assertIsNone(self.hold(None, retry_refused=True))

    def test_a_held_job_waits_for_its_row_or_its_code_to_be_read_and_for_nothing_else(self):
        from gamelab.client.session import Codes
        codes = Codes(argument=frozenset({15}))
        kw = {"codes": codes}
        for what, code in (("refused", 15), ("stopped", 4242)):
            for hours in (1, 7, 25, 2500):
                with self.subTest(what=what, hours=hours):
                    self.index.record("a", self.job(), self.NOW - hours * HOUR, what, code=code)
                    self.assertEqual((self.hold(20, **kw), self.hold(0, retry_refused=True, **kw)), ("held",) * 2)
        self.index.db.execute("UPDATE asks SET digest = 'of another gate'")
        self.assertIsNone(self.hold(20, **kw))
        self.index.record("a", self.job(), self.NOW, "stopped", code=4242)
        for name in ("skip", "argument", "ending"):   # the newest entry is the stopped one: asked once its code is on any list
            self.assertIsNone(self.hold(20, **{**kw, "codes": codes._replace(**{name: frozenset({4242})})}))
        self.index.record("a", self.job(3), self.NOW, "refused", code=7)
        self.index.record("a", self.job(4), self.NOW, "refused", code=15)
        self.assertEqual({sha for *_, sha in self.index.refused(self.NOW - HOUR, codes.argument)}, {"sha3"})   # no allowance used

    def test_an_index_of_an_earlier_version_gets_the_new_column_and_keeps_its_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.db"
            with ledger.Index(path, True) as index:
                index.record("a", self.job(), self.NOW, "refused", code=7)
                index.db.execute("ALTER TABLE asks DROP COLUMN digest")
                index.db.commit()
            for _ in range(2):
                with ledger.Index(path, True) as index:
                    self.assertEqual(index.last(self.job())[2:4] + (index.last(self.job()).digest,), ("refused", 7, None))

    def test_a_request_whose_answer_changed_an_account_is_never_asked_again_on_any(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / n for n in ("a.db", "b.db", "local.db")]
            for path, live, what in zip(paths, (True, True, False), ("fetched", "changed", "changed")):
                with ledger.Index(path, live) as index:
                    index.record("a", self.job(2), self.NOW - 900 * HOUR, what, cli_seq=1, reply=b"x")
            job = self.job()
            self.assertEqual([ledger.changed(p, True) for p in (paths, paths[:1], paths[2:], [])],
                             [{(job.module, job.action)}, *[frozenset()] * 3])   # a local server hides nothing from live runs
            kw = {"changed": ledger.changed(paths, True)}
        self.assertEqual((self.hold(20, **kw), self.hold(0, retry_refused=True, **kw)), (scrape.CHANGED,) * 2)   # any argument

    def test_a_lifted_request_is_asked_again_until_it_changes_the_account_once_more(self):
        job, blocked = self.job(), {(self.job().module, self.job().action)}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.db"
            with ledger.Index(path, True) as index:
                index.record("a", job, self.NOW, "changed")
                index.db.execute("DROP TABLE lifts")   # a file of an earlier version
                index.db.commit()
                self.assertEqual(ledger.changed([path], True), blocked)
            with ledger.Index(path, True) as index:
                index.lift(job.module, job.action, "read again", self.NOW)
                self.assertEqual((ledger.changed([path], True), index.last(job).result), (frozenset(), "changed"))
                index.record("b", job, self.NOW, "changed")
                self.assertEqual(ledger.changed([path], True), blocked)
        self.index.record("a", job, self.NOW, "changed")
        self.assertIsNone(self.hold(None))   # its old entry is no answer: it is asked

    def test_no_run_starts_while_the_index_cannot_be_written_or_another_account_has_a_kept_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            one, two = Path(tmp) / "acct1", Path(tmp) / "acct2"
            ledger.settle(one, True, self.NOW)
            ledger.settle(two, True, self.NOW)
            self.assertIn("kept as a file", ledger.keep(two, True, "tower", "openPanel"))
            ledger.keep(two, False, "maze", "openPanel")   # of a local server: no matter for a live run
            dbs = [one / "scrape.db", two / "scrape.db"]
            self.assertEqual(ledger.changed(dbs, True), {("tower", "openPanel")})
            lock = sqlite3.connect(dbs[0])
            lock.execute("BEGIN EXCLUSIVE")
            connect = sqlite3.connect
            with mock.patch.object(ledger.sqlite3, "connect", lambda *a, **kw: connect(*a, **{**kw, "timeout": 0})), \
                    self.assertRaises(sqlite3.OperationalError):
                ledger.settle(one, True, self.NOW)
            lock.close()
            ledger.settle(one, True, self.NOW)
            self.assertEqual([p.name for p in (two / "unrecorded").iterdir()], ["local-maze.openPanel"])
            self.assertEqual((ledger.changed(dbs[:1], True), ledger.changed(dbs[1:], True)), (frozenset(), {("tower", "openPanel")}))

    def test_runs_against_a_local_server_hide_nothing_from_live_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            with ledger.Index(Path(tmp) / "i.db", False) as local:
                local.begin("a", ledger.Chain(), "all", "1", self.NOW)
                local.record("a", self.job(), self.NOW, "fetched", cli_seq=1)
                self.assertTrue(local.last(self.job()) and local.chain("all", "1", self.NOW, HOUR).sessions)
            with ledger.Index(Path(tmp) / "i.db", True) as live:
                self.assertEqual((live.last(self.job()), live.chain("all", "1", self.NOW, HOUR)), (None, ledger.Chain()))


class Evidence(unittest.TestCase):
    """What the stored replies must show before a row is sent by default."""
    ROW, NUMBERS = ("tower", "openPanel"), {"Tower_New": 5, "Tower_Prize": 6}

    def test_a_mark_belongs_to_the_longest_module_name_it_starts_with(self):
        got = replies.marks(["GuildBoss_Reward", "GuildBoxReward", "Guild_Apply", "GridReward_LastReward", "ImpulseGift", "Zzz"],
                            {"guild", "guildBoss", "grid_reward", "impulse"})
        self.assertEqual(got, {"guildBoss": ["GuildBoss_Reward"], "guild": ["GuildBoxReward", "Guild_Apply"],
                               "grid_reward": ["GridReward_LastReward"], "impulse": ["ImpulseGift"], "": ["Zzz"]})

    def test_a_row_without_a_reply_or_with_a_mark_nothing_clears_is_apart(self):
        by, seen = {"tower": ["Tower_New", "Tower_Prize"]}, {self.ROW, ("maze", "openPanel")}
        group = lambda key, *cleared: replies.group(key, by, seen, {self.ROW: (cleared, "")})   # noqa: E731
        self.assertEqual(group(("abyss", "openPanel")), replies.NO_REPLY)
        self.assertEqual(group(("maze", "openPanel")), replies.CLEAN)
        with mock.patch.object(replies, "TOO_FEW", {self.ROW, ("maze", "openPanel")}):
            self.assertEqual([group(("maze", "openPanel")), group(self.ROW)], [replies.FEW, replies.MARK])
        self.assertEqual([group(self.ROW, *c) for c in ((), ("Tower_New",), ("Tower_New", "Tower_Prize"))],
                         [replies.MARK, replies.MARK, replies.CLEAN])   # every mark of the module, not one of them

    LOGIN = staticmethod(lambda *marks, uid=1, at=0: evidence.Event("login", uid=uid, at=at, added=frozenset(marks)))
    PUSH = staticmethod(lambda **kw: evidence.Event("push", **{k: frozenset(v) for k, v in kw.items()}))

    def answer(self, *fields, key=ROW, removed=(), added=()):
        return evidence.Event("reply", key, (*fields, *(["flag"] if removed or added else [])), frozenset(removed), frozenset(added))

    def test_a_reply_counts_only_when_the_mark_was_set_before_it(self):
        """The marks are followed from the login through every later override."""
        new, other, reply = (5, 1), ("maze", "openPanel"), self.answer()
        for name, session, count in (
                ("set at the login", [self.LOGIN(new), reply, reply], 2), ("never set", [self.LOGIN(), reply], 0),
                ("no login", [reply], 0), ("removed by another reply", [self.LOGIN(new), self.answer(key=other, removed=[new]), reply], 0),
                ("removed by a push", [self.LOGIN(new), reply, self.PUSH(removed=[new]), reply], 1),
                ("set by a push", [self.LOGIN(), reply, self.PUSH(added=[new]), reply], 1),
                ("set by another reply", [self.LOGIN(), self.answer(key=other, added=[new]), reply], 1),
                ("one of two of its type is left", [self.LOGIN(new, (5, 2)), self.PUSH(removed=[(5, 2)]), reply], 1),
                ("a mark the client deletes", [self.LOGIN((9, 1)), reply], 0)):
            with self.subTest(name):
                got = evidence.Evidence([session], {5, 6})
                self.assertEqual((got.set_before[self.ROW][5], got.with_mark[self.ROW]), (count, count))

    def test_a_mark_is_kept_when_the_next_login_of_the_same_account_has_it(self):
        new, reply = (5, 1), self.answer()
        for name, sessions, kept in (
                ("kept", [[self.LOGIN(new), reply], [self.LOGIN(new, at=9)]], {5}), ("gone", [[self.LOGIN(new), reply], [self.LOGIN(at=9)]], set()),
                ("another account", [[self.LOGIN(new), reply], [self.LOGIN(new, uid=2, at=9)]], set()),
                ("no next login", [[self.LOGIN(new), reply]], set()), ("another id", [[self.LOGIN(new), reply], [self.LOGIN((5, 2), at=9)]], set()),
                ("not asked", [[self.LOGIN(new)], [self.LOGIN(new, at=9), reply]], set())):
            with self.subTest(name):
                self.assertEqual(evidence.Evidence(sessions, {5}).kept[self.ROW], kept)

    def check(self, *more, seen=(ROW,), times=evidence.MIN_SET):
        """(exit code, lines) with `Tower_New` cleared for the row by `times` replies and a next login."""
        good, out = [[self.LOGIN((5, 1)), *[self.answer()] * times], [self.LOGIN((5, 1), at=9), *more]], []
        with mock.patch.object(replies, "SEEN", frozenset(seen)), \
                mock.patch.object(replies, "CLEARED", {self.ROW: (("Tower_New",), "")}):
            code = evidence.report([row(*self.ROW), row("maze")], evidence.Evidence(good, {5, 6}), {"tower": ["Tower_New"]},
                                   self.NUMBERS, out.append)
        return code, "\n".join(out)

    def test_the_command_fails_when_a_list_and_the_stored_replies_disagree(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("tower.openPanel 3/3", out)   # how many replies there are, for each row
        self.assertIn("no change seen 1, fewer than 3 replies 0, mark not cleared 0, no reply seen yet 1; problems 0", out)
        maze = ("maze", "openPanel")
        for name, kw, more, words in (
                ("too few", {"times": evidence.MIN_SET - 1}, (), "Tower_New is not shown to be left alone (set before 2 replies"),
                ("changes", {}, [self.answer("item", key=maze)], "maze.openPanel: a reply changes the account: item 1"),
                ("few", {"seen": (self.ROW, maze)}, [self.answer(key=maze)], "maze.openPanel: fewer than 3 stored replies"),
                ("never answered", {"seen": (self.ROW, maze)}, (), "maze.openPanel: listed as seen, and no stored session"),
                ("no such row", {"seen": (self.ROW, ("a", "b"))}, (), "a.b: in replies.SEEN and not a read-only row")):
            with self.subTest(name):
                code, out = self.check(*more, **kw)
                self.assertEqual(code, 1, out)
                self.assertIn(words, out)

    def test_a_message_that_does_not_parse_is_named_and_ends_what_is_known_of_the_marks(self):
        bad = evidence.Event("damaged", ("tower", "fetch-x"))
        got = evidence.Evidence([[self.LOGIN((5, 1)), self.answer(), bad, self.answer()]], {5})
        self.assertEqual((got.damaged, got.answers[self.ROW], got.set_before[self.ROW][5]), ([("tower", "fetch-x")], 2, 1))
        code, out = self.check(bad)
        self.assertEqual(code, 0, out)
        self.assertIn("left out: a message of tower in session fetch-x does not parse", out)

    def test_a_mark_of_any_name_that_a_reply_removes_is_a_problem(self):
        """The mark of the tower goes with the reply of the maze."""
        code, out = self.check(self.answer(key=("maze", "openPanel"), removed=[(6, 1)]))
        self.assertEqual(code, 1)
        self.assertIn("maze.openPanel: a reply changes the account: flag 1; marks removed: Tower_Prize", out)


class Arguments(unittest.TestCase):
    def test_rejected_before_any_file_or_socket(self):
        run = ["run", "--acct", "acct1"]
        for argv in (["run", "--live"], run, [*run, "--live", "--to", "127.0.0.1:1"], [*run, "--to", "10.0.0.1:1"],
                     [*run, "--to", "localhost:1"], [*run, "--to", "127.0.0.1:x"], [*run, "--to", "127.0.0.1:0"],
                     *([*run, "--live", *extra] for extra in (
                         ("--max-requests", "0"), ("--max-requests", str(tool.SCRAPE_MAX + 1)), ("--pace", "1.9"), ("--pace", "nan"),
                         ("--max-refusals", "-1"), ("--max-refusals", "51"), ("--max-refused", "-1"), ("--max-refused", "101"),
                         ("--tier", "all"), ("--only", "gem.recycle"), ("--only", "localArena.openPanel"), ("--relogins", "1")))):
            with self.subTest(argv=argv), mock.patch("tools.accounts.resolve", side_effect=AssertionError("went on")), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as e:
                tool.main(argv)
            self.assertEqual(e.exception.code, 2)


TOWER = ("tower", "queryTower")
SNAPSHOT_SERVER = ts.snapshot_server


def changing_server():
    class ChangingServer(SNAPSHOT_SERVER()):
        """`changes` (an ID): the reply to it removes one mark, in `cs.Dn.extra.override.flag.rmFlags` (5, 1, 9, 2).
        `pushes` (an ID): a push does it, in `push.Push.extra` (2), just before the reply,
        `pushes_after` behind it in the same read.
        `then`: the frame after that reply; `damaged`: the end of it is cut off."""
        OVERRIDE = wire.f_bytes(1, wire.f_bytes(9, wire.f_bytes(2, wire.f_varint(1, 212))))
        PUSH = bytes([0x06]) + wire.f_varint(1, 1) + wire.f_bytes(2, OVERRIDE)
        SETS = bytes([0x06]) + wire.f_varint(1, 1) + wire.f_bytes(2, wire.f_bytes(1, wire.f_bytes(9, wire.f_bytes(1, b""))))

        def answer(self, req):
            if req["id"] == self.opts.get("pushes"):
                self.queue.append(self.PUSH)
            super().answer(req)
            if req["id"] == self.opts.get("pushes_after"):
                self.queue.append(self.PUSH)
            if req["id"] == self.opts.get("changes"):
                self.queue[-1] += wire.f_bytes(5, self.OVERRIDE) + (b"\x0a\xff" if self.opts.get("damaged") else b"")
                self.queue.extend([self.opts["then"]] if "then" in self.opts else [])
    return ChangingServer


class OnThePack(unittest.TestCase):
    """The session and the command with the client's own Lua. Nothing here leaves this machine."""

    server = staticmethod(ts.snapshot_server)

    @classmethod
    def setUpClass(cls):
        from gamelab.sim import host
        cls.enterClassContext(hot_update_pack())
        if not host.available():
            raise unittest.SkipTest("needs the decoded pack (tools.decode_pkg)")
        from gamelab.client.hosted import pool_from
        from gamelab.client.probe import Probe
        from google.protobuf import message_factory
        cls.pool = pool_from(host.igame_dir() / "Pb" / "igame.pbe")
        cls.probe, cls.uni = Probe(cls.pool), screens.universe(cls.pool)
        cls.parse = staticmethod(message_factory.GetMessageClass(cls.pool.FindMessageTypeByName("cs.Dn")).FromString)
        cls.rows = {r.key: r for r in readings.rows()[0]}

    def test_a_stored_message_that_does_not_parse_gives_its_module_when_that_is_before_the_damage(self):
        from google.protobuf import message_factory
        from gamelab.server import codec
        from tools import capture_run, fetch_records
        number = self.pool.FindMessageTypeByName("cs.Dn").fields_by_name["tower"].number
        cut = b"\x0a\xff"
        push = message_factory.GetMessageClass(self.pool.FindMessageTypeByName("push.Push")).FromString
        frames = [(b"\x04", wire.f_bytes(number, b"") + cut), (b"\x04", cut), (b"\x06", cut), (b"\x04", wire.f_varint(3, 9))]
        with mock.patch.object(capture_run, "gate_dn_streams", lambda folder, key: [Path("one_dn.bin")]), \
                mock.patch.object(fetch_records, "frames", lambda path: [a + b for a, b in frames]), \
                mock.patch.object(codec, "open_body", lambda body, key: (0, 0, body[1:])):
            got = evidence.read_session(Path("fetch-x"), b"k", self.parse, push)
        self.assertEqual([(e.kind, e.key) for e in got], [("damaged", (m, "fetch-x")) for m in ("tower", "", "push")])

    def test_the_lists_are_of_read_only_rows_and_the_marks_are_the_packs(self):
        names = replies.server_marks(self.probe.lua, self.pool)
        self.assertIn("BossRace_WeeklyEntry", names)
        by = replies.marks(names, {m for m, _ in self.uni})
        self.assertNotIn("", by)
        read_only = {k for k, r in self.rows.items() if r.kind == "read-only"}
        self.assertLessEqual(replies.SEEN, read_only)
        for key, (marks, text) in replies.CLEARED.items():
            self.assertEqual((set(marks), text[:9]), (set(by[key[0]]), "MEASURED:"), key)
        for key in (("guild", "refreshMergeRecommend"), ("guild", "recommend"), ("hunt", "openPanel"), ("team", "queryLastPartners"),
                    ("team", "openTeam")):   # out, with every option
            self.assertEqual((self.rows[key].kind, self.rows[key].evidence[:8]), ("changes", "ASSUMED:"))
        self.assertEqual(replies.group(("dreamBoss", "openPanel"), by), replies.CLEAN)
        self.assertEqual(replies.group(("stage", "openPanel"), by), replies.MARK)
        self.assertEqual(replies.group(("abyss", "openPanel"), by), replies.NO_REPLY)
        self.assertEqual(self.rows["bossRace", "openPanel"].kind, "changes")
        lua = SimpleNamespace(eval=lambda code: {})
        with self.assertRaises(ValueError):
            replies.server_marks(lua, self.pool)

    def test_a_reply_that_changes_the_account_stops_at_once_and_names_the_request(self):
        rows = self.fixed(3)
        self.server = changing_server
        s, t, written = self.session(rows, changes=rows[1].id)
        out = s.run()
        self.assertEqual((out.stop, out.code, out.detail, len(self.sent(t))),
                         ("override", 16, f"{rows[1].module}.{rows[1].action}: flag", 2))
        self.assertEqual([what for _, what, *_ in written], ["fetched", "changed"])

    def test_a_push_that_changes_the_account_while_a_request_is_open_stops_and_names_it(self):
        rows = self.fixed(3)
        self.server, at = changing_server, rows[1].id
        name = f"{rows[1].module}.{rows[1].action} or {rows[0].module}.{rows[0].action}: a push: flag"   # it may be a late one
        for opts, stop, detail in (({}, "override", name), ({"refuse": [at]}, "override", name), ({"silent": at}, "timeout", name),
                                   ({"refuse": [at], "error": 1005}, "server", name + "; code 1005")):
            with self.subTest(opts=opts):
                s, t, written = self.session(rows, pushes=at, **opts)
                out = s.run()
                self.assertEqual((out.stop, out.detail, len(self.sent(t))), (stop, detail, 2))
                self.assertEqual([(job.action, what, dn is not None) for job, what, _, dn in written],
                                 [(rows[0].action, "fetched", True), (rows[1].action, "changed", not opts),
                                  (rows[0].action, "changed", False)])
                self.assertEqual([s.walk.became(r.key) for r in rows], [scrape.CHANGED, scrape.CHANGED, "not reached"])
        s, _, written = self.session(rows, pushes=rows[0].id)   # before the first request there is only the login
        self.assertEqual((s.run().detail, [(job.action, what) for job, what, *_ in written]),
                         (f"{rows[0].module}.{rows[0].action}: a push: flag", [(rows[0].action, "changed")]))

    def test_a_push_between_two_requests_stops_only_when_it_removes_a_mark_and_names_the_one_before(self):
        rows = self.fixed(3)
        self.server, name = changing_server, f"{rows[0].module}.{rows[0].action}: a push: flag"
        for push, end, stop, whats in (("PUSH", [], ("override", name), ["fetched", "changed"]),
                                       ("PUSH", ["close"], ("override", name), ["fetched", "changed"]),
                                       ("SETS", [], (None, None), ["fetched"] * 3)):
            with self.subTest(push=push, end=end):
                s, t, _ = self.session(rows)
                written, sends = [], [getattr(t, push), *end]
                s.record = lambda job, what, code, dn: (written.append((job.action, what)), t.queue.extend(sends))
                s.on_login = lambda svr: t.queue.append(t.PUSH)   # before the first request: of the login, and no request's doing
                out = s.run()
                self.assertEqual(((out.stop, out.detail), [w for _, w in written]), (stop, whats))
                if stop[0]:
                    self.assertEqual({a for a, _ in written}, {rows[0].action})
                    self.assertEqual((len(self.sent(t)), s.walk.became(rows[0].key)), (1, scrape.CHANGED))

    def test_a_push_that_comes_with_a_login_is_no_requests_doing(self):
        rows = self.fixed(3)
        self.server = changing_server
        for at in ("11/1", "11/12"):
            for when in ("pushes", "pushes_after"):
                with self.subTest(at=at, when=when):
                    s, _, written = self.session(rows, **{when: at})
                    self.assertIsNone(s.run().stop)
                    self.assertEqual([what for _, what, *_ in written], ["fetched"] * 3)
        s, t, written = self.session(rows, pushes_after=rows[1].id)   # the control: the same push behind the reply to a request
        self.assertEqual((s.run().stop, [what for _, what, *_ in written]), ("override", ["fetched", "changed", "changed"]))

    def test_a_change_is_written_down_before_any_other_stop_also_of_a_reply_that_does_not_parse(self):
        rows = self.fixed(3)
        self.server, at, name = changing_server, rows[1].id, f"{rows[1].module}.{rows[1].action}: "
        for opts, stop, detail in (({"changes": at, "then": bytes([0x0C]) + b"bye"}, "control", name + "flag"),
                                   ({"changes": at, "damaged": True}, "error", name + "flag, unreadable; DecodeError")):
            with self.subTest(stop=stop):
                s, _, written = self.session(rows, **opts)
                out = s.run()
                self.assertEqual((out.stop, out.detail), (stop, detail))
                self.assertEqual([(job.action, what) for job, what, *_ in written],
                                 [(rows[0].action, "fetched"), (rows[1].action, "changed")])

    def session(self, rows, sources=(), cls=None, **opts):
        """(the session, its server, what was written down). `cls`: another session class, given the rows."""
        from gamelab.client import session as sess
        from tests import test_client_session as tc
        now, kw = [0.0], {k: opts.pop(k) for k in ("max_refusals", "max_requests", "max_refused", "refused_before", "skip",
                                                   "expect_uid", "arguments", "ending") if k in opts}

        def clock():
            now[0] += 0.05
            return now[0]
        t, written = self.server()(clock, **opts), []
        gates = {g for r in rows for g in r.gate}
        kw = {"expect_uid": None, "pool": self.pool, "pace": 2.0, "clock": clock, "gates_of": lambda login: gates, **kw}
        args = t, tc.KEY, tc.SIGN_KEY, tc.CFG, tc.TEMPLATE
        if cls is sess.SnapshotSession:
            kw.pop("ending", None)
            return cls(*args, rows, **kw), t, written
        walk = scrape.Walk(scrape.units(rows, sources), scrape.Builder(self.probe),
                           lambda login, svr: scrape.Ctx(self.probe, self.pool, {}, login, svr), screens.gates(self.pool), self.parse)
        return scrape.ScrapeSession(*args, walk, record=lambda job, what, code, dn: written.append((job, what, code, dn)), **kw), \
            t, written

    def sent(self, t):
        self.assertEqual([i for i, _ in t.seen[:2]], ["11/1", "11/12"][:len(t.seen)])
        return [i for i, _ in t.seen[2:]]

    def fixed(self, n):
        rows = [r for r in screens.ROWS if r.kind == "read-only" and scrape.tier(r, ()) == "own"][:n]
        self.assertEqual(len(rows), n)
        return [u.row for u in scrape.units(rows, ())]   # in the order they are sent

    def test_only_rows_read_in_code_as_read_only_make_a_session(self):
        from gamelab.client.session import Forbidden
        good = self.fixed(1)[0]
        self.assertTrue(self.session([good])[0].run().code == 0)
        for bad in (good._replace(evidence="MEASURED: in one capture"), good._replace(evidence="ASSUMED: by its name")):
            with self.assertRaises(Forbidden):
                self.session([bad])
        for r in self.rows.values():   # the units never hold another kind, and a session made by hand takes none
            if r.kind != "read-only":
                self.assertEqual(scrape.units([r], ()), [])
        walk = SimpleNamespace(units=[scrape.Unit(good._replace(kind="changes"), None)])
        with self.assertRaises(Forbidden):
            scrape.ScrapeSession(None, b"", b"", {}, {}, walk, record=None, gates_of=None)

    def test_a_body_the_session_did_not_build_is_refused(self):
        from gamelab.client.session import Forbidden
        s, t, _ = self.session(self.fixed(2))
        for module, body in (("gem", {"recycle": {}}), ("tower", {"openPanel": {}}), ("mall", {"openPanel": {}})):
            with self.subTest(body=body), self.assertRaises(Forbidden):
                s._send(module, body, lambda d, c: None)
        self.assertEqual((t.sent, s.rpc._pending), ([], {}))

    def test_jobs_of_a_source_go_out_paced_with_the_clients_own_bodies_and_are_written_down(self):
        rows = [self.rows[TOWER]]
        s, t, written = self.session(rows, [source(TOWER, [Args((2, [4, 5])), Args((3, [6]))])])
        out = s.run()
        self.assertEqual((out.stop, out.requests, self.sent(t)), (None, 4, [rows[0].id] * 2))
        self.assertTrue(all(b - a >= 2.0 for a, b in zip(t.times, t.times[1:])), t.times)
        bodies = [self.probe.emit(rows[0].sender, a)[0].body for a in ((2, [4, 5]), (3, [6]))]
        self.assertEqual([(job.body, what, code) for job, what, code, _ in written], [(b, "fetched", None) for b in bodies])
        self.assertEqual([self.parse(dn).WhichOneof("reply") for *_, dn in written], ["tower"] * 2)

    def test_the_refusal_rules_are_those_of_the_snapshot_session(self):
        from gamelab.client.session import SnapshotSession
        rows = self.fixed(23)
        for refused, kw in (("x" * 10, {}), ("x" * 11 + ".", {}), ("x" * 9 + "." + "x" * 9, {}), (".x.", {"max_refusals": 0}),
                            ("xxx", {"max_refusals": 2}), ("x." * 11, {"max_refused": 10}), ("x." * 11, {"max_refused": 11}),
                            ("x.x.x", {"max_refused": 2}), ("x", {"max_refused": 0}), ("xx.xx.xx.xx.xx.xx.xx.xx", {"max_refused": 13}),
                            (".x.", {"error": 1005}), (".x.", {"error": 1018}), (".x.", {"error": 4242}), (".x.", {"error": 4242, "skip": {4242}})):
            with self.subTest(refused=refused, **kw):
                mine = rows[:len(refused)]
                kw = {**kw, "refuse": tuple(r.id for r, c in zip(mine, refused) if c == "x")}
                a, ta, _ = self.session(mine, cls=SnapshotSession, **kw)
                b, tb, written = self.session(mine, **kw)
                x, y = a.run(), b.run()
                self.assertEqual((x.stop, x.detail, x.code, x.requests, self.sent(ta)),
                                 (y.stop, y.detail, y.code, y.requests, self.sent(tb)))
                self.assertEqual(list(x.refused.values()), list(y.refused.values()))
                self.assertEqual([c for _, what, c, _ in written if what == "refused"], list(y.refused.values()))
                self.assertEqual(sum(what == "fetched" for _, what, *_ in written), len(x.opened))

    WRONG = 15005

    def test_a_wrong_argument_costs_one_job_and_the_third_ends_the_run(self):
        """w: a wrong argument, x: a refusal of class A."""
        rows = self.fixed(23)
        for answers, kw, want in ((".w.", {}, (None, None, 3)), ("w.w.", {}, (None, None, 4)),
                                  ("w.w.w.", {}, ("refusal", "wrong arguments: 3", 5)),
                                  ("xwx.", {"max_refusals": 1}, ("refusal", "2 in a row", 3)),   # w does not start the count again
                                  ("xw.", {"max_refusals": 1}, (None, None, 3)),   # and is not one of them
                                  ("wxwx.", {"max_refused": 2}, (None, None, 5)),
                                  ("x" * 10 + "ww.", {}, (None, None, 13)),
                                  (".w.", {"max_refusals": 0}, ("refusal", "wrong arguments: 1", 2)),
                                  (".w.", {"max_refused": 0}, ("refusal", "wrong arguments: 1", 2)),
                                  ("w.w.", {"max_refusals": 1}, ("refusal", "wrong arguments: 2", 3))):
            with self.subTest(answers=answers, **kw):
                mine = rows[:len(answers)]
                codes = {r.id: {"w": self.WRONG, "x": 82002}[c] for r, c in zip(mine, answers) if c != "."}
                s, t, written = self.session(mine, refuse=tuple(codes), error=codes, arguments={self.WRONG}, **kw)
                out = s.run()
                self.assertEqual((out.stop, out.detail, len(self.sent(t))), want)
                self.assertEqual(out.code, 3 if out.stop else 0)
                self.assertEqual([(w, c) for _, w, c, _ in written], [("refused", codes[r.id]) if r.id in codes else ("fetched", None)
                                                                      for r in mine[:want[2]]])
                self.assertEqual([c for _, c in s.walk.held], [self.WRONG] * answers[:want[2]].count("w"))

    def test_the_jobs_refused_before_a_stop_count_for_the_limit(self):
        rows = self.fixed(4)
        before = {("other", "q", str(i)) for i in range(3)}
        for limit, sent, stop in ((4, 2, "refusal"), (2, 1, "refusal"), (5, 4, None)):
            with self.subTest(limit=limit):
                s, t, _ = self.session(rows, refuse=[r.id for r in rows[:2]], refused_before=before, max_refused=limit)
                self.assertEqual((s.run().stop, len(self.sent(t))), (stop, sent))

    def test_three_refusals_that_end_a_source_count_in_both_limits(self):
        rows = [self.rows[TOWER], *self.fixed(1)]
        src = [source(TOWER, [Args((2, [n])) for n in range(5)])]
        order = [u.row.id for u in scrape.units(rows, src)]
        for kw, stop in (({}, None), ({"max_refusals": 2}, "refusal"), ({"max_refused": 2}, "refusal")):
            with self.subTest(**kw):
                s, t, written = self.session(rows, src, refuse=(rows[0].id,), **kw)
                self.assertEqual(s.run().stop, stop)
                got = Counter(self.sent(t))
                self.assertEqual(got[rows[0].id], 3)
                self.assertEqual(len(written), 3 + (got[rows[1].id]))
                if stop is None:
                    self.assertEqual(got[rows[1].id], 1)
        self.assertEqual(set(order), {r.id for r in rows})

    def test_a_code_on_no_list_stops_at_once_and_one_nobody_has_read_holds_its_job(self):
        from gamelab.client.session import ENDING_CODES, SKIP_ALERTS, read_codes
        codes = read_codes(self.probe.lua, self.pool)
        skip = codes.skip
        code_of = {v.name: v.number for v in self.pool.FindEnumTypeByName("errorx.Code").values}
        alert = self.probe.lua.eval("function(c) local r = ed.getDataTable('ErrorCode')[c] return r and r.AlertType end")
        tips = next(c for c in sorted(code_of.values()) if c >= 5000 and c not in codes.read and alert(c) == "Tips")
        quits = next(c for c in sorted(code_of.values()) if alert(c) not in SKIP_ALERTS and alert(c) and c != 1018)
        self.assertNotIn(999999, code_of.values())
        rows = self.fixed(3)
        signed = code_of["SignCheckFailed"]   # has a stop of its own, before this one
        for code in (*sorted(code_of[n] for n in ENDING_CODES), tips, quits, 999999):
            with self.subTest(code=code):
                s, t, written = self.session(rows, refuse=(rows[1].id,), error=code, skip=skip, arguments=codes.argument,
                                             ending=codes.ending)
                out = s.run()
                self.assertEqual((out.stop, out.code, out.detail, len(self.sent(t))),
                                 ("signature", 4, None, 2) if code == signed else ("server", 15, f"code {code}", 2))
                unread = code in (tips, 999999)
                self.assertEqual([(job.key[:2], what, c) for job, what, c, _ in written],
                                 [(rows[0].key, "fetched", None), (rows[1].key, "stopped" if unread else "ended", code)])
                self.assertEqual(([c for _, c in s.walk.held], s.walk.ended_by and s.walk.ended_by[1]),
                                 ([code], None) if unread else ([], code))

    def test_every_other_stop_ends_the_run_and_nothing_logs_in_again(self):
        rows = self.fixed(3)
        for opts, code in (({"drop": rows[1].id}, 5), ({"control": rows[1].id}, 6), ({"silent": rows[1].id}, 8),
                           ({"yidun_push": rows[1].id}, 7), ({"refuse": (rows[1].id,), "error": 1018}, 4), ({"max_requests": 3}, 9)):
            with self.subTest(**opts):
                s, t, written = self.session(rows, **opts)
                # an answer with an error is written down too, as what ended the run
                self.assertEqual((s.run().code, len(written)), (code, 2 if "refuse" in opts else 1))
                self.assertEqual(sum(i == "11/1" for i, _ in t.seen), 1)
        for opts, code in (({"expect_uid": 1}, 13), ({"yidun": True}, 7)):
            s, t, written = self.session(rows, **opts)
            self.assertEqual((s.run().code, self.sent(t), written), (code, [], []))

    def test_an_answer_that_cannot_be_written_down_ends_the_run(self):
        s, t, _ = self.session(self.fixed(3))
        s.record = mock.Mock(side_effect=OSError("disk full"))
        out = s.run()
        self.assertEqual((out.stop, out.detail, len(self.sent(t))), ("error", "OSError", 1))

    # ---- the command, over a real socket to this machine
    def command(self, cmd, *argv, work, rows=None, sources=(), groups=(), **opts):
        """(exit code, stdout, stderr, IDs the server got). `rows` and `sources` stand in for the reviewed ones; `groups`:
        {row key: its group}, `CLEAN` for the others."""
        from tests import test_client_session as tc
        from tools import fetch_records, packdiff
        rows = self.fixed(4) if rows is None else rows
        out, err = io.StringIO(), io.StringIO()
        login = {"modules": sorted({g for r in rows for g in r.gate}), "schedule": False, "uid": UID}
        with ts.LoopbackServer({**login, **opts}) as server, mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}), \
                mock.patch.object(fetch_records, "PACE_FLOOR", 0.01), \
                mock.patch.object(packdiff, "verify", lambda *a, **kw: Counter()), \
                mock.patch.object(readings, "rows", lambda: (tuple(rows), frozenset(r.key for r in rows))), \
                mock.patch.object(readings, "sources", lambda: tuple(sources)), \
                mock.patch.object(replies, "group", lambda key, by_module: dict(groups).get(key, replies.CLEAN)), \
                mock.patch.object(ts, "snapshot_server", changing_server), \
                mock.patch.object(fetch_records, "inputs", lambda need_keys: (tc.KEY, tc.SIGN_KEY, tc.CFG, [])), \
                mock.patch.object(fetch_records, "template", lambda *a, uid: tc.TEMPLATE), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main([cmd, "--acct", "acct1", "--pace", "0.01", "--to", f"127.0.0.1:{server.port}", *argv])
        self.assertNotIn(str(UID), out.getvalue() + err.getvalue())
        self.assertNotIn("555000111", out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue(), [i for i in server.ids if not i.startswith("11/")]

    work = ts.OnThePack.work

    def test_a_dropped_run_is_gone_on_from_and_nothing_is_asked_twice(self):
        work, rows = self.work(), self.fixed(9)
        order = [r.id for r in rows]
        code, out, err, first = self.command("run", work=work, rows=rows, drop=order[4])
        self.assertEqual((code, first), (5, order[:5]), out + err)
        self.assertIn("stopped: disconnect", out)
        code, out, _, second = self.command("run", work=work, rows=rows, drop=order[6])
        self.assertEqual((code, second), (5, order[4:7]))   # the job that ended the run is asked again
        code, out, _, third = self.command("run", work=work, rows=rows)
        self.assertEqual((code, third), (0, order[6:]))
        self.assertIn("read 9 of ", out)
        self.assertIn("on disk already 6", out)
        self.assertEqual(self.command("run", work=work, rows=rows)[3], order)   # that one ended by itself: panels again
        report = sorted((work / "snapshot" / "acct1").glob("scrape-*.json"))
        self.assertEqual(len(report), 4)
        self.assertEqual(len(json.loads(report[0].read_text(encoding="utf-8"))["rows"]), len(self.uni))

    def test_what_the_replies_do_not_speak_for_is_sent_only_with_its_option_and_named_first(self):
        rows = self.fixed(3)
        order, names = [r.id for r in rows], [".".join(r.key) for r in rows]
        for argv, got in (((), order[1:]), (("--with-few",), order)):
            self.assertEqual(self.command("run", *argv, work=self.work(), rows=rows, groups={rows[0].key: replies.FEW})[3], got)
        groups = {rows[0].key: replies.MARK, rows[1].key: replies.NO_REPLY}
        for argv, sent, named in (((), order[2:], ()), (("--with-marks",), [order[0], order[2]], names[:1]),
                                  (("--with-unseen",), order[1:], names[1:2]), (("--with-marks", "--with-unseen"), order, names[:2])):
            with self.subTest(argv=argv):
                code, out, err, got = self.command("run", *argv, work=self.work(), rows=rows, groups=groups)
                self.assertEqual((code, got), (0, sent), out + err)
                self.assertEqual([n for n in names if f": {n}" in out.partition("requests sent")[0]], list(named))
        code, _, err, got = self.command("run", "--only", names[0], work=self.work(), rows=rows, groups=groups)
        self.assertEqual((code, got), (1, []))
        self.assertIn("mark not cleared", err)

    def test_a_request_that_changed_the_account_is_left_out_of_every_later_run(self):
        work, rows = self.work(), self.fixed(4)
        order = [r.id for r in rows]
        argv = "run", "--with-marks", "--with-unseen"
        code, out, _, got = self.command(*argv, work=work, rows=rows, changes=order[1])
        self.assertEqual((code, got), (16, order[:2]))
        self.assertIn(f"stopped: override ({rows[1].module}.{rows[1].action}: flag)", out)
        code, out, _, got = self.command(*argv, work=work, rows=rows)
        self.assertEqual((code, got), (0, order[2:]))
        self.assertIn("not finished", out)
        self.assertIn("changed the account 1", out)
        self.assertEqual(self.command("run", "--retry-refused", work=work, rows=rows)[3], [order[0], *order[2:]])
        (work / "snapshot" / "acct1").rename(work / "snapshot" / "acct2")   # another account did it
        self.assertEqual(self.command("run", work=work, rows=rows)[3], [order[0], *order[2:]])

    def test_lift_takes_a_reason_and_only_a_request_the_replies_speak_for(self):
        work = self.work()
        clean, marked, unseen = ("tower", "openPanel"), ("stage", "openPanel"), ("abyss", "openPanel")
        paths = [work / "snapshot" / n / "scrape.db" for n in ("acct1", "acct2")]
        for path in paths:
            path.parent.mkdir(parents=True)
            with ledger.Index(path, True) as index:
                for key in (clean, marked, unseen):
                    index.record("a", scrape.Job(*key, "sha", {}, "", ""), 1, "changed")

        own = evidence.Event("reply", clean, ("item",))
        events = [[evidence.Event("login"), own._replace(fields=()), evidence.Event("push", removed=frozenset({(1, 2)})),
                   own._replace(key=marked)]]   # a clean reply, a push, and another request's reply that changed the account
        folders = [work]

        def lift(key, reason="the push was a gift"):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(work)}), \
                    mock.patch("gamelab.server.codec.request_key", lambda: b"k"), \
                    mock.patch.object(evidence, "session_folders", lambda work: folders), \
                    mock.patch.object(evidence, "read_session", lambda *a: events[0]), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    return tool.main(["lift", ".".join(key), "--reason", reason]), out.getvalue() + err.getvalue()
                except SystemExit as e:
                    return e.code, err.getvalue()
        for key, reason, code, words in ((clean, " ", 2, "--reason"), (("gem", "recycle"), "x", 2, "no read-only request"),
                                         (marked, "x", 1, "mark not cleared"), (unseen, "x", 1, "no reply seen yet")):
            with self.subTest(key=key, reason=reason):
                got, text = lift(key, reason)
                self.assertEqual(got, code, text)
                self.assertIn(words, text)
        events.insert(0, [*events[0], own])   # its own reply carried the change: the block is right
        code, text = lift(clean)
        self.assertEqual((code, "a stored reply to tower.openPanel changes the account itself: item" in text), (1, True), text)
        events.pop(0)
        for module, refused in (("", True), ("tower", True), ("maze", False)):   # only one that may be of this request
            events.insert(0, [*events[0], evidence.Event("damaged", (module, "fetch-x"))])
            text = lift(clean, " x " if refused else "a gift")[1]
            self.assertEqual("may be of tower.openPanel does not parse, in session fetch-x" in text, refused, text)
            events.pop(0)
        for path in paths:   # the third lifted it: blocked again
            with ledger.Index(path, True) as index:
                index.db.execute("DELETE FROM lifts")
                index.db.commit()
        folders.clear()
        self.assertIn("cannot lift: needs", lift(clean)[1])   # nothing to look at is no clean record
        folders.append(work)
        self.assertEqual(ledger.changed(paths, True), {clean, marked, unseen})
        self.assertEqual(lift(clean), (0, "lifted: tower.openPanel, on 2 accounts; the old entries stay\n"))
        self.assertEqual(ledger.changed(paths, True), {marked, unseen})
        for path in paths:
            with ledger.Index(path, True) as index:
                self.assertEqual([tuple(x) for x in index.db.execute("SELECT module, action, reason, upto FROM lifts")],
                                 [(*clean, "the push was a gift", 3)])
                self.assertEqual(index.db.execute("SELECT COUNT(*) FROM asks WHERE result = 'changed'").fetchone()[0], 3)
        self.assertEqual(lift(clean)[0], 1)   # nothing to lift
        job = scrape.Job("maze", "openPanel", "sha", {}, "", "", "b")   # held, on one account; no list of replies speaks for it
        with ledger.Index(paths[1], True) as index:
            index.record("a", job, 1, "refused", code=self.WRONG)
        code, text = lift(job.key[:2], "its gate was read again")
        self.assertEqual((code, text), (0, "lifted: maze.openPanel, on 1 account; the old entries stay\n"))
        self.assertEqual(lift(job.key[:2])[0], 1)
        with ledger.Index(paths[1], True) as index:
            self.assertIsNone(tool.holder(index, ledger.Chain(), None, {}, 2, codes=SimpleNamespace(argument={self.WRONG}, read=()))(job, 0, False))

    def test_a_block_that_the_index_does_not_take_is_named_kept_and_recorded_before_the_next_run(self):
        work, rows = self.work(), self.fixed(4)
        order, name = [r.id for r in rows], ".".join(rows[0].key)
        full = mock.patch.object(ledger.Index, "record", side_effect=sqlite3.OperationalError("database or disk is full"))
        with full:
            code, _, err, got = self.command("run", work=work, rows=rows, changes=order[0])
        self.assertEqual((code, got), (16, order[:1]))
        self.assertIn(f"stopped: override ({name}: flag; {name} is NOT WRITTEN DOWN as blocked (OperationalError); kept as a file", err)
        kept, db = work / "snapshot" / "acct1" / "unrecorded" / f"local-{name}", work / "snapshot" / "acct1" / "scrape.db"
        self.assertTrue(kept.is_file())
        self.assertEqual(ledger.changed([db], False), {rows[0].key})   # it blocks from there
        with mock.patch.object(ledger.Index, "block", side_effect=sqlite3.OperationalError("database or disk is full")):
            code, _, err, got = self.command("run", work=work, rows=rows)
        self.assertEqual((code, got, kept.is_file()), (1, [], True))   # no login while it is in no index
        self.assertIn("cannot run: database or disk is full", err)
        code, out, _, got = self.command("run", work=work, rows=rows)
        self.assertEqual((code, got, kept.exists()), (0, order[1:], False))
        self.assertIn("changed the account 1", out)
        self.assertEqual(ledger.changed([db], False), {rows[0].key})

    def test_a_block_that_cannot_even_be_kept_is_named_with_the_file_to_make(self):
        work, rows = self.work(), self.fixed(2)
        with mock.patch.object(ledger.Index, "record", side_effect=sqlite3.OperationalError("locked")), \
                mock.patch.object(Path, "touch", side_effect=OSError("full")):
            code, _, err, _ = self.command("run", work=work, rows=rows, changes=rows[0].id)
        self.assertEqual(code, 16)
        path = work / "snapshot" / "acct1" / "unrecorded" / f"local-{'.'.join(rows[0].key)}"
        self.assertIn(f"create the empty file {path} by hand", err.replace(str(work.resolve()), str(work)))
        path.touch()   # as told
        self.assertEqual(self.command("run", work=work, rows=rows)[3], [rows[1].id])

    def test_the_budget_stops_with_exit_9_and_the_next_run_goes_on(self):
        work, rows = self.work(), self.fixed(4)
        code, out, _, got = self.command("run", "--max-requests", "4", work=work, rows=rows)
        self.assertEqual((code, got), (9, [r.id for r in rows[:2]]))
        self.assertIn("not reached 2", out)
        self.assertEqual(self.command("run", work=work, rows=rows)[3], [r.id for r in rows[2:]])

    def test_a_run_after_a_refusal_stop_has_no_new_allowance_and_an_empty_one_makes_no_login(self):
        work, rows = self.work(), self.fixed(4)
        order, error = [r.id for r in rows], 1009
        run = lambda **kw: self.command("run", "--max-refused", "1", work=work, rows=rows, error=error, **kw)   # noqa: E731
        code, out, _, got = run(refuse=order[:2])
        self.assertEqual((code, got), (3, order[:2]))
        self.assertIn("stopped: refusal (2 in all)", out)
        code, out, _, got = run(refuse=order[3:])
        self.assertEqual((code, got), (3, order[2:]))
        self.assertIn("stopped: refusal (3 in all)", out)
        code, out, _, got = run()
        self.assertEqual((code, got), (0, []))
        self.assertIn("nothing to send: no login", out)
        self.assertRegex(out.splitlines()[-1], r"^stopped: no; not finished: read 1 of \d+ requests; left out: .*refused earlier 3")
        self.assertFalse(any(not list(p.iterdir()) for p in (work / "snapshot" / "local").iterdir()))

    def test_a_run_with_another_part_gets_no_new_allowance(self):
        work, rows = self.work(), self.fixed(3)
        order, names = [r.id for r in rows], [".".join(r.key) for r in rows]
        code, _, _, got = self.command("run", "--max-refused", "1", "--only", names[0], work=work, rows=rows, refuse=order[:1])
        self.assertEqual((code, got), (0, order[:1]))
        code, out, _, got = self.command("run", "--max-refused", "1", "--only", names[1], work=work, rows=rows, refuse=order[1:2])
        self.assertEqual((code, got), (3, order[1:2]))
        self.assertIn("stopped: refusal (2 in all)", out)

    def test_a_wrong_argument_is_named_and_held_in_the_next_run_and_after_a_day(self):
        work, rows = self.work(), self.fixed(3)
        order, name = [r.id for r in rows], ".".join(rows[1].key)
        code, out, _, got = self.command("run", work=work, rows=rows, refuse=order[1:2], error=self.WRONG)
        self.assertEqual((code, got), (0, order))
        self.assertRegex(out.splitlines()[-1], rf"^stopped: no; not finished: .*refused 1.*; held: code {self.WRONG}: {name}$")
        code, out, _, got = self.command("run", work=work, rows=rows)
        self.assertEqual((code, got), (0, [order[0], order[2]]))
        with contextlib.closing(sqlite3.connect(work / "snapshot" / "acct1" / "scrape.db")) as db:
            db.execute("UPDATE asks SET at = at - 90000")
            db.commit()
        code, out, _, got = self.command("run", "--retry-refused", work=work, rows=rows)
        self.assertEqual((code, got), (0, [order[0], order[2]]))
        self.assertRegex(out.splitlines()[-1], rf"left out: .*held 1.*; held: code {self.WRONG}: {name}$")
        with contextlib.closing(sqlite3.connect(work / "snapshot" / "acct1" / "scrape.db")) as db:
            db.execute("UPDATE asks SET digest = 'an earlier one'")   # the client's code, or a gate, is another now
            db.commit()
        self.assertEqual(self.command("run", work=work, rows=rows)[3], order)

    def test_a_code_nobody_has_read_holds_its_job_and_the_next_run_goes_on_behind_it(self):
        from gamelab.client import session as sess
        work, rows, unread = self.work(), self.fixed(4), 15004   # RankParamInvalid
        order, name = [r.id for r in rows], ".".join(rows[1].key)
        code, out, _, got = self.command("run", work=work, rows=rows, refuse=order[1:2], error=unread)
        self.assertEqual((code, got), (15, order[:2]))
        self.assertRegex(out.splitlines()[-1], rf"^stopped: server \(code {unread} RankParamInvalid\); held: code {unread}: {name}$")
        code, out, _, got = self.command("run", work=work, rows=rows)
        self.assertEqual((code, got), (0, order[2:]))
        self.assertIn(f"held: code {unread}: {name}", out.splitlines()[-1])
        with contextlib.closing(sqlite3.connect(work / "snapshot" / "acct1" / "scrape.db")) as db:
            db.execute("UPDATE asks SET at = at - 25200")   # 7 hours
            db.commit()
        self.assertEqual(self.command("run", work=work, rows=rows)[3], [order[0], *order[2:]])
        with mock.patch.dict(sess.SKIP_CODES, {"RankParamInvalid": "made up"}):
            self.assertEqual(self.command("run", work=work, rows=rows)[3], order)

    def test_an_entry_of_a_request_that_is_no_job_any_more_holds_nothing_back(self):
        """A request that no source gives any more."""
        for what in ("refused", "stopped"):
            with self.subTest(what=what):
                work, rows = self.work(), self.fixed(2)
                self.assertEqual(self.command("run", "--max-requests", "3", work=work, rows=rows)[0], 9)   # a stopped run to go on from
                with ledger.Index(work / "snapshot" / "acct1" / "scrape.db", False) as index:
                    session = index.db.execute("SELECT session FROM runs").fetchone()[0]
                    index.record(session, scrape.Job("rank", "openPanel", "gone", {}, "boards", "Gone 0"), int(time.time()), what,
                                 code=self.WRONG)
                code, out, _, got = self.command("run", "--max-refused", "0", work=work, rows=rows)
                self.assertEqual((code, got), (0, [rows[1].id]))
                self.assertNotIn("held", out)

    def test_a_code_that_ends_the_session_is_exit_15_and_the_job_is_asked_again_until_two_faults_in_a_row(self):
        work, rows = self.work(), self.fixed(3)
        order = [r.id for r in rows]
        for error, name in ((1005, "MessageRateLimit"), (1001, "ServerInternal"), (1003, "RedisError")):
            code, out, _, got = self.command("run", work=work, rows=rows, refuse=order[1:2], error=error)
            self.assertEqual((code, got[-1]), (15, order[1]))   # also the second and third time: it goes on from the stopped run
            self.assertEqual(out.splitlines()[-1], f"stopped: server (code {error} {name}); ended by {'.'.join(rows[1].key)}: code {error}")
        code, out, _, got = self.command("run", work=work, rows=rows)   # the last two were faults of the server: held, and it goes on
        self.assertEqual((code, got), (0, order[2:]))
        self.assertIn(f"; held: code 1003: {'.'.join(rows[1].key)}", out.splitlines()[-1])

    def test_replies_of_a_stopped_run_still_give_the_arguments_of_the_next(self):
        """tower.openPanel names what tower.queryTower asks; the run stops in between."""
        work, rows = self.work(), [self.rows["tower", "openPanel"], self.rows[TOWER], *self.fixed(1)]
        seen = []

        def expand(ctx):
            seen.append(len(ctx.asked(("tower", "openPanel"))))
            return [Args((2, [n])) for n in (4, 5)] if seen[-1] else []
        src = [source(TOWER, expand, kind="reply", needs=(("tower", "openPanel"),))]
        code, out, err, got = self.command("run", work=work, rows=rows, sources=src, drop=rows[1].id)
        self.assertEqual((code, got[-2:]), (5, [rows[0].id, rows[1].id]), out + err)
        code, _, _, got = self.command("run", work=work, rows=rows, sources=src)
        self.assertEqual((code, Counter(got)[rows[0].id], Counter(got)[rows[1].id]), (0, 0, 2))
        self.assertEqual(set(seen), {1})
        code, _, _, got = self.command("run", work=work, rows=rows, sources=src)   # a new run: the panel again, its items fresh
        self.assertEqual((code, Counter(got)[rows[0].id], Counter(got)[rows[1].id]), (0, 1, 0))

    def test_a_pack_whose_error_table_has_changed_is_exit_1_before_a_socket(self):
        with mock.patch("gamelab.client.session.read_codes", side_effect=ValueError("the pack's ErrorCode table has changed")):
            code, _, err, got = self.command("run", work=self.work())
        self.assertEqual((code, got), (1, []))
        self.assertIn("ErrorCode table", err)

    def test_the_lists_of_codes_are_checked_against_the_pack_and_against_each_other(self):
        from gamelab.client import session as sess
        from lupa import LuaRuntime
        names = {v.name: v.number for v in self.pool.FindEnumTypeByName("errorx.Code").values}
        read = sess.read_codes(self.probe.lua, self.pool)
        self.assertEqual((read.argument, len(read.skip)), ({self.WRONG}, len(sess.SKIP_CODES)))
        self.assertLessEqual({names[n] for n in ("UserIsKicked", "UserIsBanned", *sess.ENDING_CODES, *sess.SERVER_CODES)}, read.ending)
        self.assertFalse((read.skip | read.argument | set(sess.FEATURE_CODES)) & read.ending)

        def fails(name, lua=self.probe.lua):
            with self.assertRaisesRegex(ValueError, f"changed for {name}$"):
                sess.skip_codes(lua, self.pool)
        for name in ("CsvNotFound", "RankTypeInvalid", "ScheduleClosed"):   # one of each list a run goes on after
            with self.subTest(name=name):
                with mock.patch.object(sess, "ENDING_CODES", sess.ENDING_CODES | {name}):
                    fails(name)
                lua = LuaRuntime()
                lua.execute("ed = {getDataTable = function() return rows end}; rows = {}")
                for number in names.values():
                    lua.globals().rows[number] = lua.table(AlertType="Quit" if number == names[name] else "Tips")
                fails(name, lua)
        for table in ("ARGUMENT_CODES", "SKIP_CODES"):   # a pack without a name of the list
            with self.subTest(table=table), mock.patch.dict(getattr(sess, table), {"NoSuchCode": "made up"}):
                fails("NoSuchCode")

    def test_the_guard_of_the_account_stands_before_a_live_run(self):
        from tools import accounts, fetch_records
        with mock.patch.dict("os.environ", {"GAMELAB_WORK_DIR": str(self.work())}), \
                mock.patch.object(fetch_records, "inputs", lambda need_keys: (b"", b"", {}, [])), \
                mock.patch.object(tool, "Setup"), mock.patch("tools.packdiff.verify", lambda *a, **kw: Counter()), \
                mock.patch.object(fetch_records, "make_transport", side_effect=AssertionError("socket")), \
                mock.patch.object(accounts, "live_guard", side_effect=accounts.GuardError("held")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tool.main(["run", "--live", "--acct", "acct1"]), 14)

    def test_the_reviewed_boards_come_by_what_the_days_work_uses_and_the_same_each_time(self):
        units = [u.id for u in scrape.units(self.rows.values(), readings.sources())]
        self.assertEqual(units, [u.id for u in scrape.units(self.rows.values(), readings.sources())])
        self.assertEqual(len(units), len(set(units)))
        at = {name: i for i, name in enumerate(units)}
        want = [(("share_lineup", "queryLineup"), "lists"), (("rank", "openPanel"), "boards"), (("rank", "scroll"), "rest"),
                (("btrecord", "recommendBtRecord"), "groups"), (("rank", "openPanel"), "boards, others"),
                (("rank", "scroll"), "rest, others"), (("rank", "getTopUSummaries"), "phase"),
                (("social", "queryUSummaryList"), "friends"), (("msgBoard", "queryTopic"), "boards"),
                (("homesteadSocial", "queryHSSummaryList"), "own")]
        self.assertEqual([at[w] for w in want], sorted(at[w] for w in want))
        self.assertLess(max(at[("share_lineup", "topX"), "lists"], at[("share_lineup", "queryByUIDs"), "players"]), at[want[1]])
        self.assertLess(at[("chat", "queryEmojis"), ""], at[want[-1]])

    def test_every_reviewed_row_and_source_makes_units_and_none_is_of_another_kind(self):
        units = scrape.units(self.rows.values(), readings.sources())
        self.assertEqual({u.row.key for u in units}, {k for k, r in self.rows.items() if r.kind == "read-only"})
        self.assertTrue(all(r.row.evidence.startswith("READ IN CODE") for r in units))
        place = {}
        for i, u in enumerate(units):
            place.setdefault(u.row.key, i)
        for u in units:
            for need in u.source.needs if u.source else ():
                self.assertLessEqual(place[need], place[u.row.key], (need, u.row.key))


if __name__ == "__main__":
    unittest.main()
