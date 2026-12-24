"""One reader of the arena messages of a set of folders, and the counts that check the arena's rules (OPT-48).

    python -m tools.arena census [DIR ...] [--acct NAME]

Why: the arena advice needs the newest opponent list, the own score and the login before it, and the back-test needs
the own attacks, the history and its records. One pass over the streams gives them all in time order. `census` then
counts the rules the advice rests on, so that a new capture or pack that breaks one is seen. It plays no battle.

Evidence (MEASURED, 1 run of this command):
- score rule (`gamelab.arena_points`): 64 of 64 recorded changes keyed by result, challenges by the battle's result
  and history entries by `rslt`, read as the own result. The other side's change is minus the own in 64 of 64.
- the opponent's score in the list, and the panel score before the list, are those the server used: 14 of 14 each.
- the ticket is spent when the opponents are drawn: 14 of 14. The team sent is the saved attack team of the opponent's
  map: 14 of 14 (the client loads it).
- a buff week, a robot, a multi-team defence and a reset are counted, so a capture that holds one shows it.
"""
import sys
from collections import namedtuple
from pathlib import Path

from gamelab import arena_points

Panel = namedtuple("Panel", "ms order folder score tickets buffs")
Listing = namedtuple("Listing", "ms order folder oppos tickets resets")
Buy = namedtuple("Buy", "ms order folder tickets")
Attack = namedtuple("Attack", "ms order folder oppo_uid team data output change")
Past = namedtuple("Past", "ts oppo_uid battle_id attack won change")
Login = namedtuple("Login", "ms order folder user")
Events = namedtuple("Events", "panels lists buys attacks history records logins")

SEVEN = frozenset(("mode", "seed", "groupID", "self", "oppo", "stdLvID", "realUID"))  # the BtData fields recorded


def _enum(pool, enum, value):
    return pool.FindEnumTypeByName(f"enumx.{enum}").values_by_name[value].number


def victory(pool):
    """The number of `BattleResult_Victory`."""
    return _enum(pool, "BattleResult", "BattleResult_Victory")


def read(dirs, pool, key):
    """The `Events` of every gate stream in `dirs`. `order` counts the messages read, over all folders."""
    from tools import lineup, replay_battles
    atk, win = _enum(pool, "BattleSide", "BattleSide_Atk"), victory(pool)
    panels, lists, buys, attacks, logins, past, records, order = [], [], [], [], [], {}, {}, 0
    for d in dirs:
        for dn in sorted(Path(d).glob("*_dn.bin")):
            up = dn.with_name(dn.name.replace("_dn", "_up"))
            reqs = {m.cliSeq: m.localArena.challenge
                    for m in (lineup._messages(up, pool, key, "cs.Up") if up.is_file() else ())
                    if m.WhichOneof("req") == "localArena" and m.localArena.WhichOneof("body") == "challenge"}
            for m in lineup._messages(dn, pool, key, "cs.Dn"):
                order += 1
                if m.DESCRIPTOR.full_name != "cs.Dn" or m.WhichOneof("reply") is None:
                    continue
                at = (m.svrMs, order, d)
                logins += [Login(*at, u) for u in lineup._find(m, "cs_common.Dn_User") if len(u.heroes)]
                kind = m.WhichOneof("reply")
                if kind == "btrecord" and m.btrecord.WhichOneof("body") == "queryBtRecord":
                    rec = m.btrecord.queryBtRecord
                    battle = next(iter(replay_battles.find_battles(m)), None) if rec.id else None
                    if battle is not None:
                        records[rec.id] = battle[1:]
                if kind != "localArena":
                    continue
                body = m.localArena.WhichOneof("body")
                r = getattr(m.localArena, body) if body else None
                if body == "openPanel":
                    panels.append(Panel(*at, r.score, r.ticketCnt, len(r.buff.buffIDs)))
                elif body == "refreshOppo":
                    lists.append(Listing(*at, list(r.oppos), r.ticketCnt, r.refreshCnt))
                elif body == "queryOppo":
                    lists.append(Listing(*at, list(r.oppos), None, None))
                elif body == "buyTickets":
                    buys.append(Buy(*at, r.ticketCnt))
                elif body == "challenge":
                    q = reqs.get(m.cliSeq)
                    attacks.append(Attack(*at, q.battle.arg.LocalArenaArg.oppoUid if q else None,
                                          q.battle.fields[0].self if q else None,
                                          r.reply.data, r.reply.output, r.scoreChange))
                elif body == "queryHis":
                    for h in r.hisList:
                        past.setdefault(h.battleID or (h.ts, h.oppoUid), Past(
                            h.ts, h.oppoUid, h.battleID, h.side == atk, h.rslt == win, h.scoreChange))
    for events in (panels, lists, buys, attacks, logins):
        events.sort(key=_when)
    return Events(panels, lists, buys, attacks, sorted(past.values(), key=lambda p: p.ts), records, logins)


def _when(e):
    return e.ms, e.order


def _newest_before(events, ms, order):
    return max((e for e in events if _when(e) < (ms, order)), key=_when, default=None)


def own_score_before(ev, ms, order):
    """The own score at `(ms, order)`: of the newest panel or challenge result before it; None when there is none."""
    e = _newest_before([*ev.panels, *ev.attacks], ms, order)
    if e is None:
        return None
    return e.score if isinstance(e, Panel) else e.change.selfNewScore


def login_before(ev, uid, ms):
    """(Login, True): the newest login of `uid` at or before `ms`; none: the earliest later one and False; none at
    all: `(None, False)`."""
    mine = [x for x in ev.logins if x.user.uid == uid]
    before = [x for x in mine if x.ms <= ms]
    if before:
        return max(before, key=_when), True
    return min(mine, key=_when, default=None), False


def _who(entry):
    """What tells one listed opponent from another: a user's uid, or a robot's id."""
    return entry.user.btUser.uid if entry.WhichOneof("body") == "user" else ("robot", entry.robot.robotID)


def without_rereads(ev):
    """(`ev` without them, their number): the re-reads of an open list. The client asks `queryOppo` (no ticket count)
    for a list it already drew, so one with the opponents of the list before it, and no challenge in between, is that
    list again and not a second one."""
    kept, again = [], 0
    for li in sorted(ev.lists, key=_when):
        if li.tickets is None and kept and [_who(e) for e in li.oppos] == [_who(e) for e in kept[-1].oppos] \
                and not any(_when(kept[-1]) < _when(a) < _when(li) for a in ev.attacks):
            again += 1
        else:
            kept.append(li)
    return ev._replace(lists=kept), again


def entry_of(ev, attack):
    """(Listing, 1-based position, OppoEntry) the attack was picked from: the newest list before it that holds the
    opponent; None when no list does or the request is missing."""
    if attack.oppo_uid is None:
        return None
    for li in sorted(ev.lists, key=_when, reverse=True):
        if _when(li) < _when(attack):
            for pos, e in enumerate(li.oppos, 1):
                if e.WhichOneof("body") == "user" and e.user.btUser.uid == attack.oppo_uid:
                    return li, pos, e
    return None


def counts(ev, victory, uid=None, saved_team=None):
    """The counts `census_lines` prints. `victory`: the number of `BattleResult_Victory`; `uid`: the account, for the
    login counts; `saved_team(user, group)`: its saved attack team, for the sent-team counts. A battle that is both a
    captured challenge and a history entry (its record has the challenge's seed) is one score change and one battle; a
    history entry without a record cannot be matched, so it is counted and its number is given (`unmatched`)."""
    ev, rereads = without_rereads(ev)
    challenged = {a.data.seed: a for a in ev.attacks}  # one per battle, also when two folders hold the challenge
    seeds = {b: data.seed for b, (data, _) in ev.records.items()}
    past = [p for p in ev.history if seeds.get(p.battle_id) not in challenged]
    entries = [e for li in ev.lists for e in li.oppos]
    users = [e for e in entries if e.WhichOneof("body") == "user"]
    changes = [(a.change, a.output.result == victory) for a in challenged.values()] + [(p.change, p.won) for p in past]
    # `records` also holds other modes' battles: only one a history entry names is arena evidence
    recorded = [ev.records[b] for b in dict.fromkeys(p.battle_id for p in past) if b in ev.records]
    battles = [a.data for a in challenged.values()] + [data for data, _ in recorded]
    resets = [li.resets for li in ev.lists if li.resets is not None]
    c = {
        "panels": len(ev.panels), "lists": len(ev.lists), "entries": len(entries), "users": len(users),
        "robots": sum(e.WhichOneof("body") == "robot" for e in entries),
        "multi_team": sum(len(e.user.formations) != 1 for e in users),
        "attacks": len(ev.attacks), "attacks_won": sum(a.output.result == victory for a in ev.attacks),
        "history": len(ev.history), "history_attacks": sum(p.attack for p in ev.history),
        "history_defences": sum(not p.attack for p in ev.history),
        "records_have": sum(p.battle_id in ev.records for p in ev.history),
        "score_ok": sum(arena_points.score_delta(x.selfOldScore, x.oppoOldScore, won)
                        == x.selfNewScore - x.selfOldScore for x, won in changes),
        "score_all": len(changes),
        "zero_sum": sum(x.oppoNewScore - x.oppoOldScore == -(x.selfNewScore - x.selfOldScore) for x, _ in changes),
        "both": len(ev.history) - len(past), "unmatched": sum(p.battle_id not in ev.records for p in ev.history),
        "rereads": rereads,
        "resets_used": sum(r < max(resets) for r in resets),
        "buff_panels": sum(p.buffs > 0 for p in ev.panels),
        "extra_fields": sum(any(f.name not in SEVEN for f, _ in d.ListFields()) for d in battles),
        "battles": len(battles),
    }
    c.update(dict.fromkeys(("draw_ok", "draw_all", "list_score_ok", "list_score_all", "own_score_ok", "own_score_all",
                            "login_before", "login_all", "sent_ok", "sent_all"), 0))
    counted = [e for e in (*ev.panels, *ev.buys, *ev.lists) if e.tickets is not None]  # `queryOppo` carries no count
    for li in ev.lists:
        if li.tickets is not None:
            last = _newest_before([e for e in counted if e.folder == li.folder], li.ms, li.order)
            if last is not None:
                c["draw_all"] += 1
                c["draw_ok"] += last.tickets == li.tickets + 1
        if uid is not None:
            c["login_all"] += 1
            c["login_before"] += login_before(ev, uid, li.ms)[1]
    for a in ev.attacks:
        found = entry_of(ev, a)
        if found is None:
            continue
        li, _, e = found
        c["list_score_all"] += 1
        c["list_score_ok"] += e.user.score == a.change.oppoOldScore
        c["own_score_all"] += 1
        c["own_score_ok"] += own_score_before(ev, li.ms, li.order) == a.change.selfOldScore
        if uid is None or saved_team is None or a.team is None:
            continue
        login, before = login_before(ev, uid, li.ms)
        if before:
            c["sent_all"] += 1
            team = saved_team(login.user, e.user.battleGroup)
            c["sent_ok"] += team is not None and team.SerializeToString() == a.team.SerializeToString()
    return c


def census_lines(c, folders, account, config):
    """The lines of the census from `counts`' dict; `config` is `rules_config`'s dict or None."""
    p = c["panels"]
    out = [
        f"folders read: {folders} (account {account})",
        f"panels {p}, opponent lists {c['lists']} ({c['entries']} entries: {c['users']} users, {c['robots']} robots, "
        f"{c['multi_team']} multi-team), challenges {c['attacks']}, history entries {c['history']} "
        f"({c['history_attacks']} attacks, {c['history_defences']} defences), records {c['records_have']} of "
        f"{c['history']}",
        f"score rule: {c['score_ok']} of {c['score_all']} recorded score changes",
        f"the other side's change is minus the own: {c['zero_sum']} of {c['score_all']}",
        f"counted once: {c['both']} battles that are a challenge and a history entry, {c['rereads']} re-reads of an open "
        f"list; history entries without a record, not matched: {c['unmatched']}",
        f"ticket spent at the draw: {c['draw_ok']} of {c['draw_all']}; list score is the one the server used: "
        f"{c['list_score_ok']} of {c['list_score_all']}; own score from the panel before: {c['own_score_ok']} of "
        f"{c['own_score_all']}",
        f"login before the list: {c['login_before']} of {c['login_all']}; team sent is the saved team: "
        f"{c['sent_ok']} of {c['sent_all']}",
        f"resets used: {c['resets_used']} of {c['lists']} lists; panels with a buff: {c['buff_panels']} of {p}; "
        f"battles with a field beyond the seven: {c['extra_fields']} of {c['battles']}",
    ]
    if config is not None:
        g = config
        out.append(f"config: daily tickets {g['daily_tickets']}, ticket limit {g['ticket_limit']}, defence maps "
                   f"{g['defence_maps']}, tiers {g['tiers']}, battle reward equal for a win and a loss in "
                   f"{g['reward_equal']} of {g['reward_rows']} rows, client K parameters {g['elo_k']} and "
                   f"{g['point_k']}")
    return out


CONFIG_KEYS = ("daily_tickets", "ticket_limit", "elo_k", "point_k", "promotion_limit", "top_rank_point",
               "defence_maps", "tiers", "reward_equal", "reward_rows")  # in the order RULES_CONFIG returns them
RULES_CONFIG = """function()
  pcall(function() ed.ConfigMgr:LoadConfigFile('Param') end)
  local function param(name)
    local ok, v = pcall(function() return ed.lookupDataTable('Param', 'Value', enum.ParamName[name]) end)
    if ok then return v end
  end
  local function rows(name)
    pcall(function() ed.ConfigMgr:LoadConfigFile(name) end)
    local ok, t = pcall(function() return ed.getDataTable(name) end)
    if ok and type(t) == 'table' then return t end
  end
  local function count(name)
    local t = rows(name)
    if not t then return nil end
    local n = 0
    for _ in pairs(t) do n = n + 1 end
    return n
  end
  local function same(a, b)
    if type(a) ~= 'table' or type(b) ~= 'table' or #a ~= #b then return false end
    for i = 1, #a do if a[i] ~= b[i] then return false end end
    return true
  end
  local equal, all
  local reward = rows('LocalArenaReward')
  if reward then
    equal, all = 0, 0
    for _, r in pairs(reward) do
      all = all + 1
      if same(r.BattleRewardWin, r.BattleRewardFail) then equal = equal + 1 end
    end
  end
  return param('LocalArena_DailyTicket'), param('LocalArena_TicketsLimit'),
         param('LocalArena_RankEloK1'), param('LocalArena_PointCoefficientK1'),
         param('LocalArena_PromotionLimitPoint'), param('LocalArena_TopRankPoint'),
         count('LocalArenaDefendMap'), count('LocalArenaRankPoint'), equal, all
end"""


def rules_config(lua):
    """{key of CONFIG_KEYS: number or None} from the game's own config tables (the hosted runtime `lua`).
    The runtime's `enum.ParamName` is indexed without the enum's own prefix, as `arena.READ_CONFIG` does."""
    return dict(zip(CONFIG_KEYS, lua.eval(RULES_CONFIG)(), strict=True))


def own_folders(dirs, uid, name, pool, key):
    """Whether no folder of `dirs` holds another account: a list, score or login of one would be mixed with the chosen
    account's team. Prints the refusal, or one line on the folders that show no account (used as given)."""
    from tools import accounts, arena
    table, foreign, silent = accounts.registry.load(), [], []
    for d in dirs:
        seen = set(accounts.folder_uids(d, pool, key)) or arena.login_uids([d], pool, key)
        others = sorted({accounts.registry.name_of(table, u) or "another account" for u in seen - {uid}})
        if others:
            foreign.append(f"{d} ({', '.join(others)})")
        elif not seen:
            silent.append(str(d))
    if foreign:
        print(f"arena: not a folder of {name or 'the chosen account'}: {'; '.join(foreign)}", file=sys.stderr)
        return False
    if silent:
        print(f"no account evidence, used as given: {'; '.join(silent)}", file=sys.stderr)
    return True


def census(args):
    """The `census` command; returns the exit code."""
    from gamelab.server import codec
    from gamelab.sim import host
    from tools import accounts, arena, capture_coverage, mode_smoke
    mode_smoke.use_hotupdate_pack()
    dirs = [Path(d) for d in args.dirs]
    missing = [str(d) for d in dirs if not d.is_dir()]
    if missing:
        print(f"not a folder: {', '.join(missing)}", file=sys.stderr)
        return 1
    if not dirs:
        work = capture_coverage.main_work()
        dirs = [p for root in (work / "captures" / "streams", work / "arena" / "sessions") if root.is_dir()
                for p in sorted(root.iterdir()) if p.is_dir()]
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    pool, key = host.pool(), codec.request_key()
    try:
        name, uid, dirs = arena.choose_account(args, dirs, pool, key, explicit=bool(args.dirs))
    except accounts.registry.AccountError as e:
        print(f"arena: {e}", file=sys.stderr)
        return 2
    if uid is None:
        print("no login (Dn_User) in the folders", file=sys.stderr)
        return 1
    if args.dirs and not own_folders(dirs, uid, name, pool, key):
        return 2

    def saved_team(user, group):
        try:
            return arena.saved_attack_team(user, group, pool)
        except arena.Rebuild:  # more than one team saved: not the one team sent, so counted as a mismatch
            return None

    c = counts(read(dirs, pool, key), victory(pool), uid, saved_team)
    lua = host.new_runtime()
    host.load(lua)
    for line in census_lines(c, len(dirs), name or "not registered", rules_config(lua)):
        print(line)
    return 0 if c["score_ok"] == c["score_all"] > 0 else 1
