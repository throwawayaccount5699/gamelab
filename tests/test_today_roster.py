"""OPT-75: since when the parts of an account that a battle reads are as they are (`tools/today_roster.py`), and what the day sheet
calls old by it (`gamelab.web.today.current`).

Synthetic: the hand-made login and battle data of tests/test_lineup_account.py and the made-up results of tests/test_today_sheet.py.
Real data (skipped without the work folder): logins with equal labels give equal battle data."""
import unittest

from gamelab.web import modes as saved
from gamelab.web import today as web_today
from tests import test_lineup_account as ta, test_today_sheet as ts
from tests.test_web_modes import HERO_A, HERO_B, lineup as result
from tools import info, lineup, today_roster

HOUR = 3600 * 1000


def changed(f):
    return ta.login(do=[f])


# part of `lineup.ACCOUNT_PARTS` -> a change of its source alone
CHANGES = {
    "uid": lambda u: setattr(u, "uid", 6),
    "curAvatarSet": lambda u: u.avatar.slotSets[1].avatars.add(id=11),
    "jobEquips": lambda u: u.jobEquips.add(a=2),
    "epJobEquips": lambda u: u.epEquip.jobEquips.add(a=2),
    "campTalents": lambda u: u.campTalent.campTalents.add(a=2),
    "campPets": lambda u: u.campPet.campPets.add(a=2),
    "magicTalents": lambda u: u.magicTalent.talents.add(a=2),
    "fairies": lambda u: setattr(u.fairies[0], "level", 24),
}


def level_up(u, tid=101, by=1):
    next(h for h in u.heroes if h.tid == tid).level += by


def add_hero(tid):
    return lambda u: u.heroes.add(tid=tid, level=1)


class Label(unittest.TestCase):
    def test_every_source_of_the_battle_data_is_in_the_label(self):
        self.assertEqual(set(CHANGES), set(lineup.ACCOUNT_PARTS))
        self.assertEqual({*today_roster.COMMON, "fairies"}, set(lineup.ACCOUNT_PARTS))
        base = today_roster.label(ta.login())
        data, _status = lineup.refresh_account(ta.template(), ta.login())
        for part, change in CHANGES.items():
            with self.subTest(part):
                user = changed(change)
                self.assertNotEqual(today_roster.label(user), base)
                _data, status = lineup.refresh_account(data, user)
                self.assertEqual({k for k, v in status.items() if v == "changed"}, {part})

    def test_the_gender_and_the_slot_of_the_avatar(self):
        base = today_roster.label(ta.login())
        self.assertNotEqual(today_roster.label(changed(lambda u: setattr(u.avatar, "gender", 2))), base)
        self.assertNotEqual(today_roster.label(changed(lambda u: setattr(u.avatar, "curSlotID", 1))), base)

    def test_a_field_that_is_no_source_changes_nothing(self):
        data, _status = lineup.refresh_account(ta.template(), ta.login())
        for change in (lambda u: u.epEquip.equips.add(a=10), lambda u: u.avatar.slotSets[0].avatars.add(id=98)):
            user = changed(change)
            self.assertEqual(today_roster.label(user), today_roster.label(ta.login()))
            self.assertEqual(set(lineup.refresh_account(data, user)[1].values()), {"same"})

    def test_a_hero_by_its_whole_entry(self):
        base, got = today_roster.label(ta.login()), today_roster.label(changed(level_up))
        self.assertEqual((got["common"], got["artifacts"]), (base["common"], base["artifacts"]))
        self.assertNotEqual(got["heroes"]["101"], base["heroes"]["101"])


class Since(unittest.TestCase):
    def since(self, *logins):
        return today_roster.since(list(logins))["since"]

    def test_one_login(self):
        got = today_roster.since([(5, ta.login())])
        self.assertEqual(got["since"], {"common": 5, "heroes": {"101": 5}, "artifacts": {"8005": 5, "8001": 5}})
        self.assertRegex(got["key"], r"\A[0-9a-f]{16}\Z")

    def test_what_did_not_change_counts_from_its_first_login(self):
        got = self.since((1, ta.login()), (2, changed(level_up)), (3, changed(level_up)))
        self.assertEqual(got, {"common": 1, "heroes": {"101": 2}, "artifacts": {"8005": 1, "8001": 1}})

    def test_a_hero_that_changed_and_changed_back(self):
        logins = [(1, ta.login()), (2, changed(level_up)), (3, ta.login()), (4, ta.login())]
        self.assertEqual(self.since(*logins)["heroes"], {"101": 3})
        self.assertNotEqual(today_roster.since(logins)["key"], today_roster.since(logins[:1])["key"])

    def test_a_hero_that_is_new_and_one_that_is_gone(self):
        got = self.since((1, changed(add_hero(103))), (2, changed(add_hero(102))))
        self.assertEqual(got["heroes"], {"101": 1, "102": 2})
        self.assertFalse(web_today.current(1, [101, 103], 0, got))

    def test_two_logins_of_one_time(self):
        self.assertEqual(self.since((1, ta.login()), (1, ta.login()), (2, ta.login()))["heroes"], {"101": 1})
        for pair in ((ta.login(), changed(level_up)), (changed(level_up), ta.login())):  # a result of that time may be of either
            self.assertEqual(self.since((1, pair[0]), (1, pair[1]), (2, ta.login())), {"common": 1, "heroes": {"101": 2}, "artifacts": {"8005": 1, "8001": 1}})
        self.assertEqual(self.since((1, changed(level_up)), (1, ta.login()))["heroes"], {"101": 1})

    def test_logins_out_of_order_and_none(self):
        for logins in ([(2, ta.login()), (1, ta.login())], []):
            with self.assertRaises(ValueError):
                today_roster.since(logins)

    def test_the_key_stays_over_a_login_that_changed_nothing(self):
        first = [(1, ta.login()), (2, changed(level_up))]
        key = today_roster.since(first)["key"]
        self.assertEqual(today_roster.since([*first, (3, changed(level_up))])["key"], key)
        for change in (lambda u: level_up(u, by=2), *(lambda u, c=c: (level_up(u), c(u)) for c in CHANGES.values())):
            self.assertNotEqual(today_roster.since([*first, (3, changed(change))])["key"], key)


class Current(unittest.TestCase):
    SINCE = {"common": 10, "heroes": {str(h): 5 for h in (1, 2, 3, 4)} | {"5": 20}, "artifacts": {"7": 5, "8": 30}}

    def test_a_team(self):
        for login, heroes, artifact, want in (
                (9, [1, 2], 7, False), (10, [1, 2], 7, True),       # the player-wide parts
                (19, [1, 2, 3, 4, 5], 7, False), (20, [1, 2, 3, 4, 5], 7, True),  # one of five heroes
                (19, ["5"], 7, False), (20, ["5"], "7", True),      # an id as text
                (29, [1], 8, False), (30, [1], 8, True), (99, [1], 9, False),     # the artifact; one the login lacks
                (10, [1], 0, True), (29, [1], None, False), (30, [1], None, True),  # no artifact; not said which
                (99, [1, 6], 7, False), (None, [1], 7, False)):     # a hero the login lacks; no login
            with self.subTest(login=login, heroes=heroes, artifact=artifact):
                self.assertIs(today_roster.current(login, heroes, artifact, self.SINCE), want)

    def test_the_age_of_a_result(self):
        def age(ms, *teams, newest=50, since=self.SINCE, mtime=1):
            return web_today.age({"login_ms": ms, "mtime": mtime, "teams": [{"heroes": t, "artifact": 7} for t in teams]}, newest, since)
        self.assertEqual([age(10, [1], [2]), age(10, [1], [5]), age(20, [1], [5])], ["new", "old", "new"])  # a hero of the second team
        self.assertEqual([age(10), age(10, [1], since=None), age(50, [6])], ["old", "old", "new"])  # no team to read, no block, the newest login
        self.assertEqual([age(None, [1], mtime=0.01), age(None, [1], mtime=9)], ["old", "unknown"])  # no login: by the file's time

    def test_a_block_that_cannot_be_used(self):
        doc = {"newest_login": 9, "roster": {"key": "x", "since": self.SINCE}}
        self.assertIs(web_today.since_block(doc, 9999), self.SINCE)
        self.assertIsNone(web_today.since_block(doc, 10000))  # a result of a login that the sheet does not know
        for bad in (None, {}, {"since": None}, {"since": {"common": 1}}, {"since": {**self.SINCE, "common": "1"}}, {"since": {**self.SINCE, "heroes": []}}):
            self.assertIsNone(web_today.since_block({**doc, "roster": bad}))


class States(unittest.TestCase):
    """The state of a target when the newest login is of `LOGIN_MS` and the results are of an hour before it."""
    setUp, put, climb, ran, FLOORS, REALM_ROW = ts.Settle.setUp, ts.Settle.put, ts.Settle.climb, ts.Settle.ran, ts.Settle.FLOORS, ts.Settle.REALM_ROW
    LOGIN, OLD = ts.LOGIN_MS, ts.LOGIN_MS - HOUR

    def block(self, **heroes):
        """Everything as it is since `OLD`, but for the named heroes (`h<ID>`), which changed with the newest login."""
        ids = {str(HERO_A): self.OLD, str(HERO_B): self.OLD, "999": self.OLD}
        return {"common": self.OLD, "heroes": ids | {k[1:]: self.LOGIN for k in heroes}, "artifacts": {"8001": self.OLD, "8002": self.OLD}}

    def state(self, row, since, newest=None):
        results, found = web_today.read_results(self.root, "one", self.LOGIN // 1000, since)
        self.got, = web_today.join([row], results, None, ts.NOW, newest or found, since=since)
        return self.got["state"]

    def floor(self, name, group, wins=3, full=False):
        doc = result("legend-trial", group, 5e9, wins=wins, login=self.OLD)
        self.put(name + ".json", ts.in_full(doc) if full else doc)

    def test_a_tower(self):
        self.floor("a", 5102)
        self.floor("b", 5103)
        self.assertEqual(self.state(self.FLOORS, None), "stale")
        self.assertEqual(self.state(self.FLOORS, self.block()), "ready")
        self.assertEqual(self.state(self.FLOORS, self.block(h999=1)), "ready")  # a hero of no team
        self.assertEqual(self.state(self.FLOORS, self.block(**{f"h{HERO_B}": 1})), "stale")

    def test_a_plan_for_an_older_login_than_the_sheets(self):
        """The PC plays the login before the newest: a result of it is new for the plan, whatever the newest one changed."""
        self.floor("a", 5102)
        self.floor("b", 5103)
        self.assertEqual(self.state(self.FLOORS, self.block(**{f"h{HERO_A}": 1}), newest=self.OLD), "ready")

    def test_a_full_search_without_a_team_holds_until_any_hero_changed(self):
        self.floor("a", 5102, wins=1, full=True)
        self.assertEqual(self.state(self.FLOORS, self.block()), "blocked")
        self.assertEqual(self.state(self.FLOORS, self.block(h999=1)), "unfinished")
        self.assertFalse(self.got["stop"]["new"])  # the page says "before your last login"

    def test_a_stage_line(self):
        def line(since, wins, full=False):
            docs = [ts.in_full(d) if full else d for d in (result("x", n, 5e9, wins=wins, login=self.OLD) for n in range(502, 512))]
            entries = [{"file": f"{n}.json", "stage": n, "inputs": d["inputs"], "doc": d["stages"][str(n)]} for n, d in enumerate(docs, 502)]
            row = {"mode": "stage-line", "date": "2024-10-04", "unit": "line-2", "season": 7, "line": 2, "kind": "AFK", "first": 501, "done": 1,
                   "cap": 30, "source": "login", "source_ms": self.LOGIN}
            return web_today.join([row], [], None, ts.NOW, self.LOGIN, tries=web_today.line_tries(entries), since=since)[0]["state"]
        self.assertEqual([line(None, 3), line(self.block(), 3), line(self.block(h999=1), 3), line(self.block(**{f"h{HERO_A}": 1}), 3)],
                         ["stale", "ready", "ready", "stale"])
        self.assertEqual([line(None, 0, True), line(self.block(), 0, True), line(self.block(h999=1), 0, True)], ["missing", "blocked", "missing"])

    def test_a_climb_gets_its_login_from_the_block(self):
        """The folder's name has a time shortly before the login; the block knows the login itself."""
        self.climb("a.json", 3102)
        self.ran("r1", "a.json", "fetch-20241003T235950Z")  # 10 s before OLD
        self.assertEqual(self.OLD, ts.DAY0 * 1000)
        self.assertEqual(self.state(self.REALM_ROW, self.block()), "ready")
        self.assertEqual(self.got["team"]["login_ms"], self.OLD)

    def test_a_boss_team_played_again_after_an_upgrade(self):
        """The search ended by itself with the older login; the same team is played again, budget 0, with the newest."""
        self.climb("a.json", 3102, 5e11)
        self.ran("r1", "a.json", "fetch-20241003T235950Z")
        upgraded = self.block(**{f"h{HERO_A}": 1})
        self.assertEqual(self.state(self.REALM_ROW, upgraded), "stale")
        self.climb("again.json", 3102, 6e11, stop="budget", at=self.LOGIN // 1000 + 60)
        self.ran("r2", "again.json", "fetch-20241004T005958Z")
        self.assertEqual((self.state(self.REALM_ROW, upgraded), self.got["team"]["name"]), ("ready", "again"))


class RealData(unittest.TestCase):
    def test_logins_with_equal_labels_give_equal_battle_data(self):
        equal, pairs, _logins = count_pairs(self)
        self.assertEqual(equal, pairs)


def count_pairs(case):
    """(pairs whose battle data is equal, pairs of consecutive logins of an account with equal labels, logins) in the work folder."""
    from gamelab.server import codec
    from gamelab.sim import host
    from google.protobuf import message_factory
    from tools import today
    folders = today.default_folders()
    if not folders:
        case.skipTest("no capture streams in the work folder")
    try:
        pool, key = host.pool(), codec.request_key()
        data = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtData"))()
    except Exception as err:  # noqa: BLE001 - no schemas in the work folder
        case.skipTest(f"no schemas: {err}")
    if key is None:
        case.skipTest("no request key in the work folder")
    rows = info.scan_logins(folders + lineup.account_folders(folders, "auto"), pool, key)
    by_uid = {}
    for ms, _n, _folder, user in sorted(rows, key=lambda r: r[:2]):
        by_uid.setdefault(user.uid, {})[ms] = user
    equal = pairs = 0
    for logins in map(dict.values, by_uid.values()):
        labels = [(user, today_roster.label(user)) for user in logins]
        for (a, la), (b, lb) in zip(labels, labels[1:]):
            if la != lb:
                continue
            pairs += 1
            template = type(data)()
            player = getattr(template, "self").players.add()
            for f in a.fairies:  # every artifact, where a real battle has one
                player.fairies.add(tid=f.tid)
            built = [lineup.refresh_account(template, u)[0].SerializeToString(deterministic=True) for u in (a, b)]
            heroes = [{h.tid: h.SerializeToString(deterministic=True) for h in u.heroes} for u in (a, b)]
            equal += built[0] == built[1] and heroes[0] == heroes[1]
    if not pairs:
        case.skipTest("no two logins with equal labels")
    return equal, pairs, len(rows)


if __name__ == "__main__":
    unittest.main()
