"""What the server's own replies say about the read-only rows: which were seen answered, and which marks were left alone (OPT-77).

Why: the client's code cannot show that a request only reads. `bossRace.openPanel` has a handler that only stores, and yet the
server removes the mark `BossRace_WeeklyEntry` with its reply (MEASURED, 3 of 25 stored replies). The pack's `RedDotFlag` table
gives that mark `FlagDelType` 2, `Svr`: the server deletes it by itself, and no request of the client says so. A reply that
changes the account carries `cs.Dn.extra.override`. So a read-only row is sent by default only when

1. at least `scrape_evidence.MIN_SET` replies to it are on disk (`TOO_FEW` names those with fewer), and no reply to it
   carries an override (`SEEN`), and
2. its module has no mark that the server deletes, or `CLEARED` names every such mark: it was set just before at least
   `scrape_evidence.MIN_SET` replies, no reply removed it, and a next login of the account still had it.

The rest is `NO_REPLY`, `MARK` or `FEW`, and only an option of `tools.scrape` sends it: the server may pay out or clear something
with the reply, and what the client does with a mark does not show it. `tools.scrape evidence` holds all of this against the
stored sessions and the pack. A new mark of a pack takes a row back to `MARK` by itself.

Limits: this is what was seen, not a proof. Some rows have few stored replies (`evidence` prints the count of each); an
override shows only the changes the server reports; which marks belong to a panel is taken from their names (`marks`); a
push that follows a reply is not counted against it.
"""
CLEAN, FEW, MARK, NO_REPLY = "no change seen", "fewer than 3 replies", "mark not cleared", "no reply seen yet"
SERVER_DELETES = 2   # enum.FlagDelType.Svr (RedDotFacade binds such a mark for itself, hu_game_common1.lua 91490-91520)

_SEEN = """
academyWorld.openGuildPanel btrecord.queryBtRecord btrecord.recommendBtRecord chat.queryEmojis crisisIncident.openPanel
duel.openOuterPanel duel.queryHistory gridArena.openPanel guildVs.openDailyContribPanel guildVs.openPioneerPanel
guildVs.openQuestPanel holmesGacha.openPanel homestead.query homesteadDarkInvasion.queryAllHelpedRecords
homesteadSocial.queryHSSummaryList homesteadSocial.queryVisit homesteadSocial.queryVisitRecords idolTower.openPanel
magicTalentTower.openPanel magicTalentTower.queryAssistHeroes megaBoss.loadBossHp megaBoss.openPanel miniStory.openPanel
msgBoard.queryTopic portal.openPanel rank.getTopUSummaries rank.openPanel rank.scroll share_lineup.queryByUIDs
share_lineup.queryHistory share_lineup.queryLineup share_lineup.topX shop.queryShop social.queryUSummaryList sparring.openPanel
sparring.queryHis tavern.openPanel tower.openPanel tower.queryTower

friend.openBlacklistPanel friend.openPanel gallery.queryArchives gallery.queryClue gallery.queryDecoration gallery.queryHero
gallery.queryItem gallery.queryMechanic gallery.queryMonster grid_reward.openPanel grid_reward.queryGuildPointList
guild.openChallengePanel guild.queryGuildSummaries localArena.queryHis maze.openPanel questManager.openPanel stage.openEndLessPanel stage.openPanel
"""   # the second part: their module has a mark that was set before too few of the replies, or before none

def _kept(n):
    return f"MEASURED: set before {n} replies, none of them removed it, and still set at a next login"


# {row: (the marks of its module, without `FlagType_`; the evidence)}
CLEARED = {
    ("dreamBoss", "openPanel"): (("DreamBoss_RankReward", "DreamBoss_Refresh"), _kept("9 and 12")),
    ("battlePass", "openPanel"): (("BattlePass_Reward",), _kept("6")),
    ("gem", "openPanel"): (("Gem_HigherQuality",), _kept("11")),
    ("idle", "queryIdle"): (("Idle_QuickIdleFreeMax",), _kept("57")),
    ("mail", "openPanel"): (("Mail_RecvAll", "Mail_Unread"), _kept("12 and 12")),
    ("mall", "openPanel"): (("Mall_NewFreeGoods",), _kept("14")),
    ("wzArena", "queryHis"): (("WzArena_DailyReward",), _kept("4")),
}
_FEW = """guildVs.openDailyContribPanel guildVs.openPioneerPanel guildVs.openQuestPanel homestead.query
homesteadSocial.queryVisitRecords rank.scroll"""   # of `_SEEN`: with fewer than `scrape_evidence.MIN_SET` stored replies
TOO_FEW = frozenset(tuple(n.split(".")) for n in _FEW.split())
SEEN = frozenset(tuple(n.split(".")) for n in _SEEN.split()) | frozenset(CLEARED)

# The marks whose name does not start with their module's.
_OWNER = {"CatchMatchScoreReward": "catchMatch", "Fish_FishMarketBonus": "fishMarket", "ImpulseGift": "impulse"}


def _plain(name):
    return name.lower().replace("_", "")


def marks(names, modules):
    """{module: [mark]} of the marks `names` (`enumx.FlagType` without its prefix): the longest module name a mark's own name
    starts with. A mark of no module is under "": it is nobody's evidence, and `tools.scrape evidence` names it."""
    out = {}
    for n in sorted(names):
        fits = [m for m in modules if _plain(n).startswith(_plain(m))]
        out.setdefault(_OWNER.get(n) or max(fits, key=len, default=""), []).append(n)
    return out


def server_marks(lua, pool):
    """The names of the marks the server deletes by itself, from the pack's `RedDotFlag` table."""
    names = {v.number: v.name.removeprefix("FlagType_") for v in pool.FindEnumTypeByName("enumx.FlagType").values}
    ids = lua.eval("(function() local o = {} for _, r in pairs(ed.getDataTable('RedDotFlag')) do "
                   f"if r.FlagDelType == {SERVER_DELETES} then o[#o + 1] = r.FlagType end end return o end)()")
    found = [names.get(i, f"#{i}") for i in ids.values()]
    if not found:
        raise ValueError("the pack's RedDotFlag table holds no mark that the server deletes: its shape has changed")
    return found


def group(key, by_module, seen=None, cleared=None):
    """`CLEAN`, `FEW`, `MARK` or `NO_REPLY` of a read-only row. `by_module`: `marks`' result."""
    if key not in (SEEN if seen is None else seen):
        return NO_REPLY
    left = set(by_module.get(key[0], ())) - set((CLEARED if cleared is None else cleared).get(key, ((), ""))[0])
    return MARK if left else FEW if key in TOO_FEW else CLEAN


# ---- what `tools.scrape` and `tools.snapshot` send: one definition for both

UNKNOWN = "the server may pay out or clear something with the reply: not known"
OPTIONS = {FEW: ("few", "requests with one or two stored replies"),   # {group: (its option, `--with-NAME`; what it adds)}
           MARK: ("marks", "requests whose module has a mark the server may delete"),
           NO_REPLY: ("unseen", "requests whose reply nobody has seen yet")}


def add_options(parser):
    for name, text in OPTIONS.values():
        parser.add_argument(f"--with-{name}", action="store_true", help=f"also {text}; {UNKNOWN}")


def asked(args):
    """The names of the options given."""
    return [name for name, _ in OPTIONS.values() if getattr(args, f"with_{name}")]


def off(args):
    """The groups a run leaves out: each needs its own option."""
    return frozenset(g for g, (name, _) in OPTIONS.items() if name not in asked(args))


def groups(keys, lua, pool, modules):
    """{row key: its group} by the pack in use. Raises ValueError when the pack's marks cannot be read."""
    by_module = marks(server_marks(lua, pool), modules)
    return {k: group(k, by_module) for k in keys}


def added(sent, of):
    """A line for each group beside the default that `sent` (row keys) holds, with the names. `of`: `groups`' result."""
    found = {g: sorted(".".join(k) for k in set(sent) if of[k] == g) for g in OPTIONS}
    return [f"also sends {len(names)} requests with '{g}' ({UNKNOWN}): " + ", ".join(names)
            for g, names in found.items() if names]
