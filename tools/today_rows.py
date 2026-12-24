"""The daily and weekly counters found in decoded replies, and the back-test of the client's counter rule (OPT-67).

Why: "what is left to do today" was answered by looking at the game. The replies on disk hold every counter the client
shows (a `msg.CD`: name, count left, time of the last refresh), but no single reply holds them all: the login carries
none of the attempt counters of the modes, which come in panel replies.
So the counters are collected from every message, and the newest state of each decides.

This module is pure: no Lua, no work folder, no import from `tools`. The rule that turns a stored state into the count
at a time is the client's own, passed in as `evaluate(name, left, stamp, at)` (`tools.today.client_evaluator`).

What the back-test counts rest on (MEASURED, `tools.today check`, hot-update pack):
- the server stamps a period counter with the start of the period of its last use, in UTC (406 of 406 distinct states);
- with the account's own bonuses read, no stored count is above the client's maximum (2,026 of 2,026);
- a later reply never shows more than the client's rule predicts from the earlier one (2,171 of 2,171 pairs): use between the two only lowers it. An older state is therefore an upper bound, whichever reply kind carried it.

So a row of the list says what its state can tell: `seen` (no refresh since: exact at that time), `refilled` (a refresh
passed and one refill fills the counter: it was full at the refresh, use since is not known) or `at most` (a refresh
passed and the counter banks several refills: an upper bound). A row is listed only when what the counter is for was
read in the client's code (`ROLES`); every other name is counted by its reason.

A free counter of a mode that is not open now is not something to do, so a second table (`OPEN_BY`) says what the
client asks before it lets the player in. A mode bound to a schedule type is open when the login lists an entry of that
type whose start has come and whose debrief has not (`schedule_period`), and `closed`, so only counted, when it lists
none that is open at all. An entry before its start or in its debrief makes the row `closed` only where the client was
read to refuse the battle or the entrance then (the entry's fourth field); elsewhere the row stays on the list and says
which of the two it is. That is as of the login: an event that opened after it is not seen. What was not read, or cannot
be told from the login, stays on the list as `open now: not read`: a wrong `closed` would hide something to play.
"""
from collections import Counter, defaultdict, namedtuple
from datetime import datetime, timezone

COUNTER_TYPE = "msg.CD"
PUSH_KIND = "push"
DAY, WEEK, MONDAY = 86400, 604800, 345600  # 1970-01-01 was a Thursday: the first Monday began at 345600 s
DAILY, WEEKLY, MONTHLY, INTERVAL, UNKNOWN = "daily", "weekly", "monthly", "interval", "unknown"
PERIODS = (DAILY, WEEKLY, MONTHLY)
WHY_MONTHLY, WHY_NO_ROW, WHY_ERROR = "monthly", "no rule row", "client error"
MAX_SHORT, MAX_ROWS = 3, 30
SEEN, AT_MOST, REFILLED = "seen", "at most", "refilled"
STATES = (SEEN, AT_MOST, REFILLED)
ATTEMPT, CLAIM, CHORE, PAID, RESET, OTHER = "attempt", "claim", "chore", "paid", "reset", "other"
LISTED = (ATTEMPT, CLAIM, CHORE)
READ_IN_CODE = "READ IN CODE ("
UNREAD, COOLDOWN, PER_ENTITY = "unread", "cooldown", "per-entity"
SCHEDULE, ALWAYS = "schedule", "always"
OPEN, CLOSED, NOT_READ = "open", "closed", "not read"
BEFORE_START, PAST_DEBRIEF = "before the start day", "past the debrief day"
CLOSING = 48 * 3600  # a mode or schedule that closes within this many seconds is said to close soon
# in the printed order
REASONS = (CLOSED, PAID, RESET, COOLDOWN, WHY_MONTHLY, PER_ENTITY, UNREAD, OTHER, WHY_NO_ROW, WHY_ERROR)
MAX_BEHIND = 300  # seconds the machine's clock may be behind the newest state
MACHINE, GIVEN, NEWEST = "machine clock", "given", "newest reply"
VERSION = 1

# our English mode name by reply module (the mode table of docs/sim/optimizer.md, "Before a search"); a module with no
# row there is labelled with its schema name
MODES = {"bossRace": "Dream Hunt", "dreamBoss": "Dream Realm", "guildHuntRally": "Bounty Contract",
         "localArena": "Arena", "magicTalentTower": "Union Campaign", "megaBoss": "Primal Lord",
         "wzArena": "Supreme Arena"}

# counter enum name -> (role, mode label, noun, source). Roles: attempt (a free play of a mode), claim (a free
# reward), chore (free, minor), paid (using it costs currency or a bought item), reset (a shop's stock reset marker),
# other. A name is listed only with one of the first three and a source that starts with READ IN CODE. The files are
# those of `WORK/decompiled`, the lines the counter's reader and the request that uses it up. A name whose reader was
# not found, or whose cost is not settled, has no entry: a paid counter listed as free would point at a button that
# spends.
_MERCENARY = "READ IN CODE (hu_game_common3.lua 59833-59855, 60632-60696, 60973-61012)"
_SHOP_AUTO = "READ IN CODE (hu_game_module5.lua 185965-186050, 186052-186100, 192735-192765)"
_SHOP_PAID = "READ IN CODE (hu_game_common2.lua 14976-15058, 15071-15135; hu_game_module5.lua 203590-203602)"
ROLES = {
    "ParamCD_BossRaceBattleCD": (
        ATTEMPT, MODES["bossRace"], "battles",
        "READ IN CODE (hu_game_module8.lua 120848-120856, 124520-124532; docs/sim/rules.md, Dream Hunt attempts)"),
    "ParamCD_BossRaceBuyCD": (
        PAID, MODES["bossRace"], "bought battles",
        "READ IN CODE (hu_game_module8.lua 120868-120876, 124602-124625; docs/sim/rules.md, Dream Hunt attempts)"),
    "ParamCD_DreamBossDailyTicket": (
        ATTEMPT, MODES["dreamBoss"], "battles",
        "READ IN CODE (hu_game_common3.lua 31892-31893, 32081-32093; hu_game_module6.lua 218545-218591)"),
    "ParamCD_DreamBossDailyPurchaseTicket": (
        PAID, MODES["dreamBoss"], "bought battles",
        "READ IN CODE (hu_game_module6.lua 218593-218699; hu_game_module7.lua 2964-3040)"),
    "ParamCD_MegaBossDailyTicket": (
        ATTEMPT, MODES["megaBoss"], "battles",
        "READ IN CODE (hu_game_common1.lua 168907-168915, 170546-170601; hu_game_module3.lua 128926-128949)"),
    "ParamCD_MegaBossBuyTicket": (
        PAID, MODES["megaBoss"], "bought battles",
        "READ IN CODE (hu_game_common1.lua 168932-168945; hu_game_module3.lua 129379-129514)"),
    "ParamCD_WzArenaTicketCD": (
        ATTEMPT, MODES["wzArena"], "challenges",
        "READ IN CODE (hu_game_module2.lua 99739-99748, 92970-92988, 102485-102522)"),
    "ParamCD_LocalArenaDailyPurchaseTicket": (  # the first ones are free with a vault effect, the rest are not
        PAID, MODES["localArena"], "bought tickets",
        "READ IN CODE (hu_game_module2.lua 66277-66327, 74309-74534, 64564-64629)"),
    "ParamCD_MagicTalentTowerSweepCD": (
        CLAIM, MODES["magicTalentTower"], "sweeps",
        "READ IN CODE (hu_game_common3.lua 340131-340150, 341292-341300, 342883-342960)"),
    "ParamCD_MagicTalentTowerAssistCD": (
        CHORE, MODES["magicTalentTower"], "battles with a borrowed ally",
        "READ IN CODE (hu_game_common3.lua 340102-340121, 342382-342392, 342729-342758)"),
    "ParamCD_GridArenaChallenge": (
        ATTEMPT, "gridArena", "challenges",
        "READ IN CODE (hu_game_module10.lua 137669-137681, 155557-155568, 164056-164086)"),
    "ParamCD_GridArenaChallengeBuy": (
        PAID, "gridArena", "bought challenges",
        "READ IN CODE (hu_game_module10.lua 137710-137722, 167345-167468, 164116-164155)"),
    "ParamCD_DuelDailyTicket": (
        ATTEMPT, "duel", "runs",
        "READ IN CODE (hu_game_module9.lua 125858-125876, 126847-126892, 132729-132742)"),
    "ParamCD_QuickIdleFree": (
        CLAIM, "idle", "free quick rewards",
        "READ IN CODE (hu_game_module3.lua 147561-147573, 147716-147736; hu_game_common2.lua 300347-300357)"),
    "ParamCD_QuickIdlePay": (
        PAID, "idle", "bought quick rewards",
        "READ IN CODE (hu_game_common2.lua 299730-299785, 300359-300369)"),
    # the login's counters; the label is the login field
    "ParamCD_GuildHuntRallyJoinReward": (
        CLAIM, MODES["guildHuntRally"], "join rewards",
        "READ IN CODE (hu_game_common3.lua 143905-143969, 144022-144068)"),
    "ParamCD_SeasonPointBox": (
        CLAIM, "seasonBook", "point boxes (each needs points)",
        "READ IN CODE (hu_game_common1.lua 229887-229904, 230583-230621; hu_game_module7.lua 184331-184360)"),
    "ParamCD_ShareSocialMediaRewardCD": (
        CLAIM, "shareSocialMedia", "share rewards",
        "READ IN CODE (hu_game_common1.lua 227351-227424, 227577-227608; hu_game_module9.lua 52018-52061)"),
    "ParamCD_GratitudeCoinGiveCD": (
        CHORE, "gratitude", "thanks to helpers",
        "READ IN CODE (hu_game_common1.lua 116767-116799, 117002-117043; hu_game_module8.lua 249633-249703)"),
    "ParamCD_WorldMercenaryCountRefresh": (CHORE, "mercenary", "hero requests on the world map", _MERCENARY),
    "ParamCD_StageMercenaryCountRefresh": (CHORE, "mercenary", "hero requests for a stage", _MERCENARY),
    "ParamCD_CollabMercenaryCountRefresh": (CHORE, "mercenary", "hero requests for a collab", _MERCENARY),
    "ParamCD_HomesteadCardDrawBorrow": (  # each draw costs energy
        PAID, "homestead", "draws with a borrowed building",
        "READ IN CODE (hu_game_common3.lua 118594-118603, 118871-118877; hu_game_module7.lua 100059-100105)"),
    "ParamCD_GuildDailyShopAutoRefresh": (RESET, "shops", "stock resets", _SHOP_AUTO),
    "ParamCD_GratitudeDailyShopAutoRefresh": (RESET, "shops", "stock resets", _SHOP_AUTO),
    "ParamCD_DreamBossDailyShopAutoRefresh": (RESET, "shops", "stock resets", _SHOP_AUTO),
    "ParamCD_LocalArenaTopShopAutoRefresh": (RESET, "shops", "stock resets", _SHOP_AUTO),
    "ParamCD_RecruitShopPaidRefresh": (PAID, "shops", "bought refreshes", _SHOP_PAID),
    "ParamCD_GuildShopPaidRefresh": (PAID, "shops", "bought refreshes", _SHOP_PAID),
    "ParamCD_GuildDailyShopPaidRefresh": (PAID, "shops", "bought refreshes", _SHOP_PAID),
    "ParamCD_GratitudeDailyShopPaidRefresh": (PAID, "shops", "bought refreshes", _SHOP_PAID),
    "ParamCD_LocalArenaTopShopPaidRefresh": (PAID, "shops", "bought refreshes", _SHOP_PAID),
}

# counter enum name -> (schedule, schedule type, source, refusal) or (always, None, source, None): what the client asks
# before it lets the player in. `schedule`: an entry of that type of `enumx.ScheduleType`. Refusal: where the client
# stops the battle or the entrance before the entry's start and from its debrief on (`schedule_period`), None when no
# such stop was found. `always`: no schedule is asked (a module unlock may be). No entry, as none asks a schedule and
# what it asks instead was not read from the login:
# - SeasonPointBox: the season book opens with the client's season (hu_game_common1.lua 229108-229137), and
# - MagicTalentTowerSweepCD, MagicTalentTowerAssistCD: the mode's module is unlocked by entering a season and needs a
#   guild (hu_game_module1.lua 2505-2511; hu_game_common3.lua 342042-342077), and
# - ShareSocialMediaRewardCD: the share button needs a condition of its config row (a module or a stage reached) and a
#   build that is not an early or a cloud one (hu_game_common1.lua 227304-227349).
_MERCENARY_OPEN = "READ IN CODE (hu_game_common3.lua 60926-60951, 61612-61635; hu_game_module9.lua 112051-112111)"
OPEN_BY = {
    "ParamCD_BossRaceBattleCD": (
        SCHEDULE, "BossRace", "READ IN CODE (hu_game_module8.lua 121001-121019, 121583-121617, 124490-124537)",
        "READ IN CODE (hu_game_module8.lua 121594-121617, 124490-124505, 124799-124816)"),
    "ParamCD_DreamBossDailyTicket": (
        ALWAYS, None, "READ IN CODE (hu_game_module1.lua 1378-1391, 2638-2650; hu_game_module3.lua 126217-126233)",
        None),
    # locked before its start (hu_game_common1.lua 167578-167580, 167712-167734), but nothing found that asks the
    # debrief on the way to a battle (hu_game_module3.lua 128926-128949; hu_game_common1.lua 170546-170601)
    "ParamCD_MegaBossDailyTicket": (
        SCHEDULE, "MegaBoss", "READ IN CODE (hu_game_common1.lua 167515-167528, 167560-167609, 167712-167734)",
        None),
    "ParamCD_WzArenaTicketCD": (
        SCHEDULE, "WzArena", "READ IN CODE (hu_game_module1.lua 1416-1425, 2652-2674; "
                             "hu_game_module2.lua 103432-103446)",
        "READ IN CODE (hu_game_module1.lua 2652-2674; hu_game_common3.lua 38629-38662, 39346-39371)"),
    "ParamCD_GridArenaChallenge": (
        SCHEDULE, "GridArena", "READ IN CODE (hu_game_module10.lua 166990-167006, 171752-171778)",
        "READ IN CODE (hu_game_module10.lua 171752-171769; hu_game_common3.lua 38629-38662)"),
    # its entrance asks the open and the close time, not the start and the debrief (hu_game_module9.lua 123304-123317)
    "ParamCD_DuelDailyTicket": (
        SCHEDULE, "Duel", "READ IN CODE (hu_game_module9.lua 123268-123283, 123304-123344)", None),
    "ParamCD_QuickIdleFree": (
        ALWAYS, None, "READ IN CODE (hu_game_module3.lua 147510-147534)", None),
    "ParamCD_GuildHuntRallyJoinReward": (
        SCHEDULE, "GuildHuntRally", "READ IN CODE (hu_game_module1.lua 369034-369102; "
                                    "hu_game_common3.lua 137439-137456)",
        "READ IN CODE (hu_game_module1.lua 369075-369082; hu_game_common3.lua 38629-38662)"),
    "ParamCD_GratitudeCoinGiveCD": (
        ALWAYS, None, "READ IN CODE (hu_game_module8.lua 249374-249431, 249633-249676)",
        None),
    "ParamCD_WorldMercenaryCountRefresh": (ALWAYS, None, _MERCENARY_OPEN, None),
    "ParamCD_StageMercenaryCountRefresh": (ALWAYS, None, _MERCENARY_OPEN, None),
    # its views close when a day passes outside the period, but the battle asks the close time only
    # (hu_game_module10.lua 256671-256751, 256938-256960; hu_game_common1.lua 285512-285527)
    "ParamCD_CollabMercenaryCountRefresh": (
        SCHEDULE, "Collab", "READ IN CODE (hu_game_module10.lua 263032-263059; hu_game_common1.lua 285687-285701; "
                            "hu_game_module9.lua 112013-112024)",
        None),
}

# ms: the reply's server time; order: the read order of its message, one number per message; kind: `<module>.<body>`
# of the reply, or `push`; path: where in the message; name: the counter's enum number; left, stamp: the stored count
# and the time of its last refresh (s); folder: the name of the folder it was read from
Sighting = namedtuple("Sighting", "ms order kind path name left stamp folder")
# kind: one of the five above; left, top, add, next_ts: the count, the maximum, the refill per period and the next
# refresh at the time asked, all None when `why` says the state was not evaluated
Eval = namedtuple("Eval", "kind left top add next_ts why")
# states, messages, names, single, entity: how many. monthly, no_row, errors: the sets of names not evaluated.
# stamps_ok of stamps (unstamped beside them), within of maxima, equal + lower of equal + lower + above.
# short: [(name, text)] per state or pair that fails, in the order of the lines
Counts = namedtuple("Counts", "states messages names single entity monthly no_row errors stamps_ok stamps unstamped "
                              "within maxima equal lower above short")
# One counter at `now`: sighting: its newest one; state, left, top, add, next_ts, lost: None when it did not evaluate;
# role, mode, noun, source: its `ROLES` entry, else None; reason: why it is not listed, "" for a listed row; open: open,
# closed or not read, open_type, close_ts: the schedule type and when its open entry ends (0: no end), open_why: the
# phase that left it not read, all None for a name that is not listed for another reason than `closed`
Row = namedtuple("Row", "enum sighting kind state left top add next_ts lost role mode noun source reason open "
                        "open_type close_ts open_why", defaults=(None,) * 4)
# One schedule entry of the login: its type's name (`?` or `type N` when it has none), whether the mode can be played at
# `now` (None: its period is not known), the end of that period (0: none), and `phase`: before the start day or past the
# debrief day, for an entry that is open but outside its period
Schedule = namedtuple("Schedule", "type is_open close_ts phase", defaults=("",))
# rows: the listed rows in order; others: the single names not listed; entities: {enum name: [Row per instance of the
# newest message]}; above: how many of the states hold more than the client's maximum
Board = namedtuple("Board", "rows others entities above")
Clock = namedtuple("Clock", "now source behind")


def find_counters(message, type_name=COUNTER_TYPE):
    """Yield (path, submessage) for every submessage of `message` whose full type name is `type_name`. The path is a
    tuple of field names, with the index after a repeated field's name and the key after a map's."""
    for f, value in message.ListFields():
        if f.message_type is None:
            continue
        if f.message_type.GetOptions().map_entry:
            if f.message_type.fields_by_name["value"].message_type is None:
                continue
            items = [((f.name, k), value[k]) for k in sorted(value)]
        elif f.label == f.LABEL_REPEATED:
            items = [((f.name, i), x) for i, x in enumerate(value)]
        else:
            items = [((f.name,), value)]
        for path, sub in items:
            if sub.DESCRIPTOR.full_name == type_name:
                yield path, sub
            else:
                for rest, found in find_counters(sub, type_name):
                    yield path + rest, found


def single_names(sightings):
    """The names of which no message holds two instances. The others count per entity (a shop, a boss), so two of
    their states are not two states of one counter."""
    per_message = Counter((s.order, s.name) for s in sightings)
    return {s.name for s in sightings} - {name for (_, name), n in per_message.items() if n > 1}


def stamp_ok(kind, stamp):
    """Whether `stamp` is the start of a `daily`, `weekly` or `monthly` period in UTC; None for 0 (unstamped)."""
    if kind not in PERIODS:
        raise ValueError(f"{kind} is not a period kind")
    if stamp == 0:
        return None
    if stamp < 0:
        return False
    if kind == DAILY:
        return stamp % DAY == 0
    if kind == WEEKLY:
        return stamp % WEEK == MONDAY
    try:
        return stamp % DAY == 0 and datetime.fromtimestamp(stamp, timezone.utc).day == 1
    except (OverflowError, ValueError, OSError):  # past year 9999
        return False


def _utc(ts):
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (OverflowError, ValueError, OSError):
        return f"{ts} s"


def _state(left, stamp):
    return f"left {left}, stamp {_utc(stamp) if stamp else 0}"


def check_counts(sightings, evaluate):
    """`Counts` of the three checks:
    - stamps: over the distinct (name, left, stamp) of the period kinds, `stamp_ok`;
    - maximum: over the distinct (name, left, stamp) that evaluate at their own stamp, the stored count <= the maximum;
    - pairs: per single name that evaluates, each two neighbouring reply sightings (no push) by (ms, order): the count
      of each state at the second of the later reply; equal, lower (used meanwhile) or above (the rule is wrong)."""
    names, single = {s.name for s in sightings}, single_names(sightings)
    monthly, no_row, errors = set(), set(), set()
    stamps_good = stamps = unstamped = within = maxima = 0
    bad_stamps, bad_max, bad_pairs = [], [], []
    for name, left, stamp in sorted({(s.name, s.left, s.stamp) for s in sightings}):
        got = evaluate(name, left, stamp, stamp)
        if got.kind in PERIODS:
            ok = stamp_ok(got.kind, stamp)
            if ok is None:
                unstamped += 1
            else:
                stamps += 1
                stamps_good += ok
                if not ok:
                    bad_stamps.append((name, f"{_state(left, stamp)}: not the start of a {got.kind} period"))
        if got.why:
            {WHY_MONTHLY: monthly, WHY_NO_ROW: no_row}.get(got.why, errors).add(name)
            continue
        maxima += 1
        within += left <= got.top
        if left > got.top:
            bad_max.append((name, f"{_state(left, stamp)}: above the maximum {got.top}"))
    series = defaultdict(list)
    for s in sightings:
        if s.kind != PUSH_KIND and s.name in single and s.name not in monthly | no_row:
            series[s.name].append(s)
    tally = Counter()
    for name in sorted(series):
        rows = sorted(series[name], key=lambda s: (s.ms, s.order))
        for a, b in zip(rows, rows[1:]):
            at = b.ms // 1000
            was, now = evaluate(name, a.left, a.stamp, at), evaluate(name, b.left, b.stamp, at)
            if was.why or now.why:
                errors.add(name)
                continue
            tally[(now.left > was.left) - (now.left < was.left)] += 1
            if now.left > was.left:
                bad_pairs.append((name, f"{_state(a.left, a.stamp)} ({a.kind}, {_utc(a.ms // 1000)}) predicts "
                                        f"{was.left}; {_state(b.left, b.stamp)} ({b.kind}, {_utc(at)}) shows "
                                        f"{now.left}"))
    return Counts(len(sightings), len({s.order for s in sightings}), len(names), len(single), len(names - single),
                  monthly, no_row, errors, stamps_good, stamps, unstamped, within, maxima, tally[0], tally[-1],
                  tally[1], bad_stamps + bad_max + bad_pairs)


def check_passes(counts):
    """Whether every count is full and no state raised in the client's code."""
    return not (counts.short or counts.errors)


def check_lines(account, counts, folders, left_out, labels):
    """The lines of `check` for `Counts`: `folders` read, `left_out` of another account, `labels` {number: name}."""
    c = counts
    failed = f", {WHY_ERROR} {len(c.errors)}" if c.errors else ""
    pairs = c.equal + c.lower + c.above
    lines = [f"{account}: {c.states} counter states in {c.messages} messages of {folders} folders ({left_out} left "
             f"out); {c.names} names: single {c.single}, per-entity {c.entity}; not evaluated: monthly "
             f"{len(c.monthly)}, no rule row {len(c.no_row)}{failed}",
             f"stamp is a period start: {c.stamps_ok} of {c.stamps}"
             + (f"; unstamped {c.unstamped}" if c.unstamped else ""),
             f"stored count within the client's maximum: {c.within} of {c.maxima}",
             f"later count not above the prediction: {c.equal + c.lower} of {pairs} (equal {c.equal}, lower "
             f"{c.lower})"]
    return lines + [f"  {labels.get(name, f'counter {name}')}: {text}" for name, text in c.short[:MAX_SHORT]]


# --- the list ---------------------------------------------------------------------------------------------------------

def pick_clock(machine, newest, at=None):
    """`Clock` for the list: `at` when given, else the machine's time, else the time of the newest state when the
    machine's clock is up to `MAX_BEHIND` seconds behind it. ValueError with both times when it is further behind."""
    if at is not None:
        return Clock(at, GIVEN, 0)
    behind = newest - machine
    if behind <= 0:
        return Clock(machine, MACHINE, 0)
    if behind > MAX_BEHIND:
        raise ValueError(f"the machine's clock ({_utc(machine)}) is behind the newest state ({_utc(newest)})")
    return Clock(newest, NEWEST, behind)


def _row(s, evaluate, now, enum, role, per_entity):
    """The `Row` of the newest sighting `s` at `now`, and whether its stored count is above the maximum."""
    # a push has the time of the reply before it, which can be older than the stamp the push carries
    then = evaluate(s.name, s.left, s.stamp, max(s.ms // 1000, s.stamp))
    got = evaluate(s.name, s.left, s.stamp, now)
    role = role or (None,) * 4
    why = got.why or then.why
    if why:
        return Row(enum, s, got.kind, *(None,) * 6, *role, PER_ENTITY if per_entity and why != WHY_NO_ROW else why), 0
    state = SEEN if then.next_ts > now else REFILLED if got.add >= got.top else AT_MOST
    if per_entity:
        reason = PER_ENTITY
    elif got.kind == INTERVAL:
        reason = COOLDOWN
    elif not (role[3] or "").startswith(READ_IN_CODE):
        reason = UNREAD
    else:
        reason = "" if role[0] in LISTED else role[0]
    full = got.left + got.add
    return (Row(enum, s, got.kind, state, got.left, got.top, got.add, got.next_ts, full - min(full, got.top), *role,
                reason), int(s.left > then.top))


def schedule_period(entry, days):
    """(start, end) of the login's schedule `entry` in seconds, end 0 for none, as the client computes its start and
    debrief times; None without `days`, the (ActiveDays, DebriefDays) of its config row. The start is the entry's
    modified one when set, else the open time plus the active days; the debrief is the modified one when set, else the
    open time plus the debrief days, or the close time when there are none (READ IN CODE, hu_game_common3.lua
    38326-38360; compared with the time at 38629-38662). The client also drops an entry outside its open and close time
    (38366-38386)."""
    if days is None:
        return None
    active, debrief = days
    start = entry.modifiedActiveTs or entry.openTs + max(active, 0) * DAY
    end = entry.modifiedDebriefTs or (entry.openTs + debrief * DAY if debrief > 0 else entry.closeTs)
    return max(start, entry.openTs), min((t for t in (end, entry.closeTs) if t), default=0)


def schedule_at(name, entry, days, now):
    """The `Schedule` of the login's `entry` of type `name` at `now` (s)."""
    period = schedule_period(entry, days)
    if period is None:
        return Schedule(name, None, 0)
    start, end = period
    phase = ""
    if entry.openTs <= now and (not entry.closeTs or now < entry.closeTs):
        phase = PAST_DEBRIEF if end and now >= end else BEFORE_START if now < start else ""
    return Schedule(name, start <= now and (not end or now < end), end, phase)


def open_state(entry, schedules):
    """(open, closed or not read; schedule type; close time; phase) of a counter by its `OPEN_BY` entry (or None) and
    the login's `Schedule` entries. With several open ones the mode closes when the last of them ends. Phase: of an
    entry outside its period, when the client was not read to refuse the mode then, else None."""
    kind, name, source, refusal = entry or (None, None, "", None)
    if not source.startswith(READ_IN_CODE):
        return NOT_READ, name, None, None
    if kind == ALWAYS:
        return OPEN, None, None, None
    ends = [s.close_ts for s in schedules if s.type == name and s.is_open]
    if ends:
        return OPEN, name, 0 if 0 in ends else max(ends), None
    phase = next((s.phase for s in schedules if s.type == name and s.phase), None)
    if phase and not (refusal or "").startswith(READ_IN_CODE):
        return NOT_READ, name, None, phase
    unnamed = any(s.type == "?" or s.type.startswith("type ") or (s.type == name and s.is_open is None)
                  for s in schedules)
    return (NOT_READ if unnamed or not schedules else CLOSED), name, None, None


def build_board(sightings, evaluate, now, labels, roles=None, single=None, schedules=(), open_by=None):
    """`Board` at `now` (s) of `sightings`, all at or before it: each name's newest state by (ms, order), pushes
    included. `labels` {number: enum name}; `single`: the single names, when more sightings than these decide them;
    `schedules`: the `Schedule` entries of the login."""
    roles = ROLES if roles is None else roles
    open_by = OPEN_BY if open_by is None else open_by
    single = single_names(sightings) if single is None else single
    newest = {}
    for s in sightings:
        if s.name not in newest or (s.ms, s.order) > (newest[s.name].ms, newest[s.name].order):
            newest[s.name] = s
    listed, others, entities, above = [], [], {}, 0
    for name, top in sorted(newest.items()):
        enum = labels.get(name, f"counter {name}")
        role = roles.get(enum)
        if name in single:
            row, over = _row(top, evaluate, now, enum, role, False)
            above += over
            if not row.reason:
                state, kind, close, why = open_state(open_by.get(enum), schedules)
                row = row._replace(reason=CLOSED if state == CLOSED else "", open=state, open_type=kind, close_ts=close,
                                   open_why=why)
            (others if row.reason else listed).append(row)
            continue
        entities[enum] = []
        for s in sightings:
            if s.order == top.order and s.name == name:
                row, over = _row(s, evaluate, now, enum, role, True)
                above += over
                entities[enum].append(row)
    listed.sort(key=lambda r: (r.open != OPEN, r.next_ts, STATES.index(r.state), -r.lost, r.mode, r.sighting.name))
    return Board(listed, others, entities, above)


def not_listed(board):
    """{reason: names} of the names seen that are not a row, in the printed order, without the zeros."""
    n = Counter(r.reason for r in board.others) + Counter(rows[0].reason for rows in board.entities.values())
    return {reason: n[reason] for reason in REASONS if n[reason]}


def roles_read(board):
    """(names with a role read in the client's code, names) of the single daily and weekly names that evaluate."""
    rows = [r for r in board.rows + board.others if r.kind in (DAILY, WEEKLY) and r.state]
    return sum((r.source or "").startswith(READ_IN_CODE) for r in rows), len(rows)


def open_read(board):
    """(listed rows whose open state was read, listed rows)."""
    return sum(r.open == OPEN for r in board.rows), len(board.rows)


def next_reset(board, kind):
    """The smallest next refresh of the listed rows of `kind`, or None."""
    return min((r.next_ts for r in board.rows if r.kind == kind), default=None)


def _minute(ts):
    return _utc(ts)[:16] + " UTC" if ts else "time not known"


def _age(ts, now):
    return f"{max(0, now - ts) // 3600} h old" if ts else "age not known"


def row_line(r, now):
    at = _utc(r.sighting.ms // 1000)[5:16]
    tail = {SEEN: f"seen {at}", REFILLED: f"refilled at the reset, not seen since (last state {at})",
            AT_MOST: f"at most (last state {at})"}[r.state]
    lost = f"; lost at the reset: {'up to ' if r.state == AT_MOST else ''}{r.lost}" if r.lost else ""
    soon = f"; mode closes {_utc(r.close_ts)[5:16]}" if r.close_ts and r.close_ts <= now + CLOSING else ""
    why = f" ({r.open_why})" if r.open_why else ""
    unread = f"; open now: {NOT_READ}{why}" if r.open == NOT_READ else ""
    return f"  {r.mode}: {r.noun} {r.left} of {r.top}, {tail}{lost}{soon}{unread}"


def list_lines(account, board, clock, login, state, ignored, closing, detail):
    """The lines of `list`: `login`, `state` the times (s) of the newest login and state, `ignored` later sightings,
    `closing` the count of schedules that close within 48 h (None: the login has none), `detail` the file's name."""
    now, rows = clock.now, board.rows
    source = f"newest reply: the machine's clock is {clock.behind} s behind" if clock.source == NEWEST else clock.source
    daily, weekly = next_reset(board, DAILY), next_reset(board, WEEKLY)
    resets = []
    if daily is not None:
        resets.append(f"daily reset in {(daily - now) // 3600} h {(daily - now) % 3600 // 60} min")
    if weekly is not None:
        resets.append(f"weekly {'' if resets else 'reset '}in {(weekly - now) // DAY} d "
                      f"{(weekly - now) % DAY // 3600} h")
    lines = [f"{account}: now {_minute(now)} ({source})" + ("; " + ", ".join(resets) if resets else ""),
             f"newest login {_minute(login)} ({_age(login, now)}), newest state {_minute(state)} "
             f"({_age(state, now)}); seen since the last reset: {sum(r.state == SEEN for r in rows)} of {len(rows)} "
             "rows" + (f"; {ignored} later states ignored" if ignored else "")]
    lines += [row_line(r, now) for r in rows[:MAX_ROWS]]
    if len(rows) > MAX_ROWS:
        lines.append(f"  +{len(rows) - MAX_ROWS} more (the detail file has every row)")
    if daily is not None:
        lines.append("rows that lose something at the next daily reset: "
                     f"{sum(1 for r in rows if r.lost and r.next_ts <= daily)} of {len(rows)}")
    lines.append("not listed: " + (", ".join(f"{k} {n}" for k, n in not_listed(board).items()) or "none"))
    read, names = roles_read(board)
    lines.append(f"roles read in code: {read} of {names} names")
    lines.append("open state read: {} of {} rows".format(*open_read(board)))
    if closing is not None:
        acct = "" if " " in account else f" --acct {account}"
        lines.append(f"closing within 48 h: {closing} schedules (python -m tools.info schedules{acct} --within 2)")
    if board.above:
        lines.append(f"{board.above} states above their maximum (python -m tools.today check)")
    return lines + [f"detail: {detail}"]


def _row_doc(r):
    s = r.sighting
    return {"name": r.enum, "number": s.name, "reply": s.kind, "path": list(s.path), "folder": s.folder,
            "seen_ms": s.ms, "stored_left": s.left, "stamp": s.stamp, "kind": r.kind, "state": r.state,
            "left": r.left, "max": r.top, "refill": r.add, "next_refresh": r.next_ts, "lost": r.lost, "role": r.role,
            "mode": r.mode, "noun": r.noun, "source": r.source, "not_listed": r.reason,
            "open": r.open, "open_type": r.open_type, "mode_closes": r.close_ts,
            "open_why": r.open_why}


def detail_doc(account, board, clock, login, state, ignored, closing):
    """The content of the detail file: everything the screen prints, and every counter seen. Times in seconds UTC."""
    read, names = roles_read(board)
    opened, rows = open_read(board)
    return {"version": VERSION, "account": account, "now": clock.now, "clock": clock.source,
            "clock_behind": clock.behind, "newest_login": login, "newest_state": state, "later_ignored": ignored,
            "next_daily": next_reset(board, DAILY), "next_weekly": next_reset(board, WEEKLY),
            "rows": [_row_doc(r) for r in board.rows + board.others],
            "per_entity": [{"name": enum, "number": rows[0].sighting.name, "not_listed": rows[0].reason,
                            "instances": [_row_doc(r) for r in rows]} for enum, rows in board.entities.items()],
            "not_listed": not_listed(board), "roles_read": read, "roles_names": names,
            "open_read": opened, "open_rows": rows,
            "above_maximum": board.above, "closing_48h": closing}
