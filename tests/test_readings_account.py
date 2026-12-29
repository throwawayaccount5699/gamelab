"""Batch `account` of the readings (OPT-77): the pages of the mail, the own roles, choices and codes, and the calls for help,
on made-up contexts, and the batch's rows against the client's own Lua. Every number here is made up."""
import unittest
from types import SimpleNamespace as N

from gamelab.client.readings import Args, account
from tests.readings_checks import UID, Ctx, OnThePack, expand

STAGE, MAP = 2, 1
ENUMS = {"BoostType": {"BoostType_MapObject": MAP, "BoostType_Stage": STAGE},
         "SvrLang": {"SvrLang_Mixed": 1, "SvrLang_EN": 2}, "Lang": {"Lang_en": 4, "Lang_xx": 5},
         "StageLineType": {"StageLineType_MnBaseSingle": 1, "StageLineType_EpBaseNormal": 2, "StageLineType_EpBaseSpecial": 3,
                           "StageLineType_EpEndlessNormal_2": 9, "StageLineType_EpEndlessSpecial_2": 10}}
SEASON = 40


def ctx(login=None, tables=None, replies=None, **user):
    return Ctx(login=N(user=N(**user), **(login or {})), enums=ENUMS, tables=tables, replies=replies)


def args(key, c):
    return [a.args for a in expand(account, key, c)]


class Own(unittest.TestCase):
    def test_the_mails_the_panel_did_not_bring_ten_at_a_time(self):
        def pages(ids, held):
            return args(("mail", "queryMails"), ctx(replies={("mail", "openPanel"): [N(ids=ids, mails=[N(id=i) for i in held])]}))
        self.assertEqual(pages(list(range(1, 16)), [1, 2]), [(list(range(3, 13)),), ([13, 14, 15],)])
        self.assertEqual([pages([1, 2], [1, 2]), pages([], [])], [[], []])

    def test_the_roles_in_the_servers_language_of_the_account_or_the_mixed_one(self):
        key = ("profile", "queryRolesAndSvrIDs")
        self.assertEqual([args(key, ctx(base=N(lang=i))) for i in (4, 5, 9)], [[(2,)], [(1,)], [(1,)]])

    def test_the_kitchens_that_stand_in_a_homestead(self):
        homes = [N(econBuildings=[N(buildID=10, level=1), N(buildID=11, level=0), N(buildID=3, level=5)])]
        c = ctx(tables={"HomesteadCardDrawBuildDisplay": {10: {}, 11: {}}}, homestead=N(hsEconomy=homes))
        self.assertEqual(args(("cardDraw", "queryRecord"), c), [({"buildingId": 10},)])

    def test_the_story_lines_that_are_over_and_had_a_choice(self):
        def line(i, finished, chosen):
            return N(lineID=i, task=N(isFinished=finished), chosenTaskIDs=chosen)
        c = ctx(expl=N(lines=[line(1, True, [5]), line(2, False, [5]), line(3, True, [])]))
        self.assertEqual(args(("expl", "queryTaskChosenStat"), c), [(1,)])

    def test_each_choice_of_the_story_once(self):
        guide = N(plotChoices=[N(choiceID=3), N(choiceID=4)], hisPlotChoices=[N(choiceID=3), N(choiceID=0)])
        self.assertEqual(args(("guide", "queryPlotChoiceIdx"), ctx(guide=guide)), [(3,), (4,)])

    def test_the_own_achievements_and_the_own_templates_with_a_code(self):
        self.assertEqual(args(("achv", "openPanel"), ctx(achv=N(achvGroups=[N(groupID=6)]))), [(UID, 6)])
        for codes, want in ((["a", "", "b"], [(["a", "b"],)]), ([""], []), ([], [])):
            c = ctx(homestead=N(templateEntries=[N(code=i) for i in codes]))
            self.assertEqual(args(("accessCode", "queryStats"), c), want)

    def test_a_player_without_a_camp_is_not_asked_about_one(self):
        for camps, want in (([N()], [()]), ([], [])):
            self.assertEqual(args(("reputation", "openPanel"), ctx(reputation=N(campPoints=camps))), want)


class Help(unittest.TestCase):
    def test_the_own_calls_and_a_stages_with_the_id_zero(self):
        calls = [N(key=N(type=STAGE, id=77)), N(key=N(type=MAP, id=5)), N(key=N(type=STAGE, id=78))]
        c = ctx(login={"boost": N(selfRequests=calls)})
        self.assertEqual(args(("boost", "queryBattles"), c), [(0, STAGE), (5, MAP)])

    def test_the_players_who_call_and_the_stage_of_those_at_one(self):
        calls = [N(uid=3, key=N(type=STAGE, id=77)), N(uid=4, key=N(type=MAP, id=5)), N(uid=0, key=N(type=MAP, id=6))]
        c = ctx(login={"boost": N(otherRequests=calls)})
        self.assertEqual(args(("boost", "queryUserInfo"), c), [(3, {"type": STAGE, "id": 77}), (4, {"type": MAP, "id": 5})])
        self.assertEqual(args(("boost", "queryParam"), c), [(3, STAGE, 0)])

    def test_the_records_from_the_own_stage_of_the_two_lines_the_player_climbs(self):
        phases = {"SeasonPhase": {SEASON: {1: {"OpenTs": 1, "CloseTs": 500, "StageLimit": 10},
                                           2: {"OpenTs": 501, "CloseTs": 2000, "StageLimit": 90}}}}

        def stages(points, season=SEASON, lines=(2, 3, 9, 10)):
            infos = [N(type=t, curStageID=t * 10, point=points if t in (2, 3) else 0) for t in lines]
            c = ctx(base=N(currentSeason=SEASON), stages=[N(season=season, stageLineInfos=infos)], tables=phases)
            return args(("boost", "queryStageRecords"), c)
        self.assertEqual([stages(20), stages(45)], [[([2, 3], [20, 30])], [([9, 10], [90, 100])]])
        self.assertEqual([stages(20, season=1), stages(20, lines=(2,)), stages(45, lines=(2, 3))], [[], [], []])


class Pack(OnThePack, unittest.TestCase):
    batch, module = "account", account
    samples = {
        (("mail", "queryMails"), "pages"): [Args(([1, 2],))], (("profile", "queryRolesAndSvrIDs"), "own"): [Args((1,))],
        (("cardDraw", "queryRecord"), "own"): [Args(({"buildingId": 10},))],
        (("expl", "queryTaskChosenStat"), "finished"): [Args((1,))], (("guide", "queryPlotChoiceIdx"), "made"): [Args((2,))],
        (("achv", "openPanel"), "own"): [Args((UID, 1))], (("accessCode", "queryStats"), "own"): [Args((["a", "b"],))],
        (("reputation", "openPanel"), "camps"): [Args(())],
        (("boost", "queryBattles"), "own"): [Args((0, STAGE))],
        (("boost", "queryStageRecords"), "own stages"): [Args(([2, 3], [20, 30]))],
        (("boost", "queryUserInfo"), "calls"): [Args((3, {"type": STAGE, "id": 77}))],
        (("boost", "queryParam"), "calls"): [Args((3, STAGE, 0))]}

    def test_both_lines_of_the_stage_records_are_in_the_one_request(self):
        sent, = self.probe.emit("BoostProxy.ReqStageRecords", ([2, 3], [20, 30]))
        self.assertEqual(sent.body, {"queryStageRecords": {"params": [{"type": 2, "fromID": 20}, {"type": 3, "fromID": 30}]}})

    def test_the_tavern_and_the_mail_are_read_and_no_code_or_upload_is_ever_sent(self):
        rows = {".".join(r.key): r for r in account.ROWS}
        self.assertEqual([rows[n].kind for n in ("tavern.openPanel", "mail.queryMails")], ["read-only"] * 2)
        for name in ("mix.queryTransferCode", "mix.queryTransferCodeRoles", "mix.queryFAUURL", "profile.reviewCustomPicture",
                     "conn.sdkLogin", "risk.queryYiDunConfig"):
            with self.subTest(name):
                self.assertEqual((rows[name].kind, rows[name].why), ("never", "credential"))

    def test_the_links_are_not_sent(self):
        row, = (r for r in account.ROWS if r.key == ("mix", "queryPrivateDomain"))
        self.assertEqual((row.kind, row.evidence[:8]), ("changes", "ASSUMED:"))


if __name__ == "__main__":
    unittest.main()
