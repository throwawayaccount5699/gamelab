"""The panels that name the account's own recorded battles, and the session that fetches those records (OPT-74).

Why: a battle that was played on the phone leaves no capture, but the server keeps it for days: some panels list the
battle ids of the player's own runs, and `btrecord.queryBtRecord` (1019/1) gives the whole battle for an id, the input
(`BtData`: team, squares, seed, boss HP) and the result (`BtOutput`). That is what a simulator result is held against.

**Which panels** (READ IN CODE: every reply of `cs.Dn` that reaches a string field of battle ids, hot-update 1463096;
the client hands these lists to the records view of the mode, `ed.OpenMegaBossChallengeRedordView` and its like):

| Panel | ID | Ids in the reply | Argument, as the client passes it |
|---|---|---|---|
| `megaBoss.openPanel` | 1118/1 | `btIDs` | the boss's id |
| `dreamBoss.openPanel` | 1129/1 | `dreamBoss.groups[].btIDs[]` with `expireTs` | none |
| `bossRace.openPanel` | 1040/1 | `records[].battleID`, `weekBest.battleID` | none |
| `bossRush.openPanel` | 1124/1 | `btIDs[]` with `expireTs` | `Schedule.ParamID` of the open BossRush schedule |
| `disaster.openPanel` | 1109/1 | `bosses[].btIDs[]` with `expireTs` | none |
| `guildCoopBoss.openPanel` | 1022/1 | `btIDs` | none |

Not here, with the reason: `harvestGod.openPanel` (its argument is the progress bar of the running event, and no
schedule type names that event); `graid.enter` (1079/1: it enters the raid and has an `exit` of its own, so it is no
panel to look at); `boost.queryStageRecords`, `mine.*` and `bossRush` `boostHisList` (battles of helpers);
the histories of the player-against-player modes (`localArena`, `wzArena`, `sparring`, `deck`, `fightPit`, `tournament`,
`guildVs`, `duel`, ...: both sides' battles; `tools.arena fetch` has the first). The panels of the towers, of Dura's
Trials, of Union Campaign, of the stages and of the guild boss hold no battle id at all.

`ROWS` are written as `gamelab.client.screens.ROWS` are, and held against the pack in the same way (`problems`) before
anything is sent. Three of them are `unclear` there, because a snapshot sends a fixed body and a row must be good
together with what the client does next. Here the argument is worked out per login and only the request itself is sent:
the game's reply handlers do not run (the callback is this session's).

Nothing is claimed, bought or played, and no stored reply of the panels in `DEFAULT` carried a state
override; the one in `ON_REQUEST` can remove a flag. A session sends the logins, the panels it was given and one
`queryBtRecord` per id that a panel of the same session listed (`OwnSession._check`), and the transport refuses every
other frame (`wire_ids`).
"""
from typing import NamedTuple

from gamelab.client import screens
from gamelab.client.session import CONTROL, FEATURE_CODES, LOGIN_IDS, RECORD_GONE, Forbidden, RecordsSession, Stop, stop_if_marked
from gamelab.server import codec

PUSH = 0x06
ROW_CODES = 5000      # READ IN CODE (errorx.proto): the codes below are the server's and the login's own (1001-2005: rate limit,
                      # maintenance, unknown request) or about the user (3001-4033: kicked, banned)
STOP_CODES = ("SvrIDInfoLose", "SvrIDInvalid")   # names of errorx.Code: about the login's server, not the request
MAX_REFUSALS = 2      # requests refused with a code of their own that a run passes over; the next one stops it
QUERY_ID = "1019/1"

_BY_KEY = {r.key: r for r in screens.ROWS}

ROWS = (
    screens.Row(
        "megaBoss", "openPanel", "1118/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: sender hu_game_common1.lua 166550-166603; sent when the boss's view is entered and shown again "
        "(MegaBossManager.Load, OnShow) and before its monument rank; argument: the boss's id, `MegaBoss.BossObjectID` "
        "looked up from the object on the map; not sent for a boss that was never created (the monument's caller). Each "
        "caller hands the reply to MegaBossModel.OnOpenPanel, which stores it and sets a red dot of the client. The "
        "reply has no reward field; recvReward, recvCompensationReward, buyTickets and showKilled (the mark 'death "
        "seen') are requests of their own. The body's value stands in for the boss of the login",
        sender="MegaBossProxy.ReqOpenMainView", args=(1,), gate=("Module_MegaBoss",),
        code=("MegaBossModel.OnOpenPanel", "MegaBossModel.SetMegaBossBattleUSummaries",
              "MegaBossModel.SetOpenPanelData", "MegaBossModel.UpdateOpenPanelBossData",
              "MegaBossModel.RefreshMegaBossRedDot"),
        digest="c4e7a4c59f364c73", others=True),
    _BY_KEY["dreamBoss", "openPanel"],
    _BY_KEY["bossRace", "openPanel"]._replace(evidence=(
        "READ IN CODE: sender hu_game_module8.lua 122819-122915; the handler stores (BossRaceModel.SetOpenPanelData) and "
        "the reply has no reward field. `unclear` in screens.ROWS for what its callers do next: they take a waiting rank "
        "reward from the reward hub by a request of its own (BossRaceController.TryShowLastSettlePopup). "
        "No caller runs here, and the reward hub is not on the allow list. The reply can remove the flag "
        "BossRace_WeeklyEntry (MEASURED), so the run must name the panel (ON_REQUEST) and stops when the login holds the flag")),
    screens.Row(
        "bossRush", "openPanel", "1124/1", "uint32", {"openPanel": 1}, "read-only",
        "READ IN CODE: sender hu_game_common2.lua 35768-35863; argument: `Schedule.ParamID` of the schedule of type "
        "BossRush that runs, or the span of an earlier reply; the handler stores "
        "(BossRushModel.UpdateBossRushOpenPanelData, 34202-34254). The reply names the rewards taken and has no reward "
        "field; recvReward and buyTickets are requests of their own. The body's value stands in for the open span",
        sender="BossRushProxy.ReqBossRushOpenPanel", gate=("ScheduleType_BossRush",),
        code=("BossRushModel.UpdateBossRushOpenPanelData", "BossRushModel.SetMaxDamage", "BossRushModel.SetSelfSpanRank",
              "BossRushModel.SetSelfGroupRank", "BossRushModel.UpdateBoostData", "BossRushModel.GetBossRushSpanID"),
        digest="cca3000d47c6c687", others=True),
    _BY_KEY["disaster", "openPanel"],
    _BY_KEY["guildCoopBoss", "openPanel"],
)
BY_MODULE = {r.module: r for r in ROWS}
# Sent only when the run names it: the reply to `bossRace.openPanel` can remove a flag of the account
# (`extra.override.flag.rmFlags`, BossRace_WeeklyEntry; MEASURED: 3 of 25 replies). The client reads that flag in one place,
# a red dot of the mode's entrance (READ IN CODE hu_game_module8.lua 120581-120585).
# With the flag in the login the session stops before any panel (`stop_if_marked`).
MARKS = {"bossRace": "BossRace_WeeklyEntry"}   # {module: name in enumx.FlagType}
ON_REQUEST = tuple(MARKS)
DEFAULT = tuple(m for m in BY_MODULE if m not in ON_REQUEST)

# {module: ids(the openPanel reply message) -> [(battle id, expiry in epoch seconds or 0)]}
IDS = {
    "megaBoss": lambda p: [(b, 0) for b in p.btIDs],
    "dreamBoss": lambda p: [(b.btID, b.expireTs) for g in p.dreamBoss.groups for b in g.btIDs],
    "bossRace": lambda p: [(r.battleID, 0) for r in (*p.records, p.weekBest)],
    "bossRush": lambda p: [(b.btID, b.expireTs) for b in p.btIDs],
    "disaster": lambda p: [(b.btID, b.expireTs) for boss in p.bosses for b in boss.btIDs],
    "guildCoopBoss": lambda p: [(b, 0) for b in p.btIDs],
}


class Target(NamedTuple):
    module: str
    body: dict   # {"openPanel": argument}


def wire_ids(modules):
    """Every frame a fetch of the panels of `modules` may put on the wire (the transport's `allowed_ids`)."""
    return LOGIN_IDS | {BY_MODULE[m].id for m in modules} | {QUERY_ID}


def problems(pool, probe, modules):
    """[screens.Problem] of the rows of `modules` against the pack: its schemas, what the client's senders send, and the
    digest of the code that was read. A client without a running BossRush sends nothing, so the probe's model gets the
    span of an earlier reply, which the sender takes first."""
    rows = [BY_MODULE[m] for m in modules]
    if "bossRush" in modules:
        probe.lua.execute("local m = ed.Mvc.GetProxy(ed.BossRushProxy).model; if m then m.bossRushSpanID = 1 end")
    return screens.validate(rows, screens.universe(pool), screens.gates(pool)) + screens.drift(rows, probe)


class OwnSession(RecordsSession):
    """After the logins: each panel that `targets` gives, and after each the records it lists, newest expiry first, that
    are not in `known_ids`. `targets(login, bosses)` returns the `Target`s for a login reply; `bosses` is
    [(boss id, `enumx.MegaBossState`)] of the `megaBoss` push that follows the login reply (MEASURED: the push comes
    before the reply to the next request in 104 of 104 sessions), or None when none came within the pace of a request.

    A panel answered with one of `FEATURE_CODES` is closed to the account and left out; a record answered with
    `RECORD_GONE` no longer exists. Another code of a single request (from `ROW_CODES` on, such as `CsvNotFound`) is
    counted in `refused` {code: times} and the run goes on, at most `MAX_REFUSALS` times. A code below that, one of
    `STOP_CODES`, one refusal more, and every other stop rule end the run as in `RecordsSession`.

    Results, on `out`: `listed` [{"id", "module", "arg", "expire_ts", "svr_ms"}] of every id a panel named, each once;
    `expired` (ids past their expiry at the reply's own time, not asked for), `gone`, `closed` and `refused_panels` (modules),
    `bosses`."""

    def __init__(self, transport, request_key, sign_key, game_config, template, targets, known_ids=(), *, pool, **kw):
        from google.protobuf import message_factory
        super().__init__(transport, request_key, sign_key, game_config, template, [], known_ids, pool=pool, **kw)
        self._key, self._targets = request_key, targets
        self._dn, self._push = (message_factory.GetMessageClass(pool.FindMessageTypeByName(n))
                                for n in ("cs.Dn", "push.Push"))
        self._bodies, self._ids = [], set()
        codes = pool.FindEnumTypeByName("errorx.Code").values_by_name
        self._stop_codes = {codes[n].number for n in STOP_CODES}
        o = self.out
        o.listed, o.expired, o.gone, o.closed, o.bosses, o.refused, o.refused_panels = [], 0, 0, [], None, {}, []

    def _on_message(self, body):
        if body[0] & PUSH == PUSH and not body[0] & CONTROL:
            try:
                p = self._push.FromString(codec.open_body(body, self._key)[2])
            except Exception:   # the client's own decode, next, says what a broken frame is
                p = None
            if p is not None and p.megaBoss.WhichOneof("body") == "login":
                self.out.bosses = [(b.bossID, b.state) for b in p.megaBoss.login.bosses]
        super()._on_message(body)

    def _logged_in(self, login):
        self._spin(lambda: self.out.bosses is not None or self.clock() >= self._next_at)
        self.groups = list(self._targets(login, self.out.bosses))
        self._bodies = [(t.module, t.body) for t in self.groups]
        for t in self.groups:
            if t.module in MARKS:
                stop_if_marked(login, MARKS[t.module])

    def _check(self, module, body):
        if (module, body) not in self._bodies and not (
                module == "btrecord" and list(body) == ["queryBtRecord"] and body["queryBtRecord"] in self._ids):
            raise Forbidden(f"a request of {module} that is no panel of this run and no record one of them listed")

    def _ask(self, module, body):
        """The reply's bytes, or None when only this request was refused (class docstring)."""
        self._check(module, body)
        try:
            return self._request(lambda cb: self.rpc.send(module, body, cb))
        except Stop as s:
            out, code = self.out, self.refusal_code
            if s.reason != "refusal" or code in self._stop_codes or code < ROW_CODES and code not in FEATURE_CODES:
                raise
            if module == "btrecord" and code == RECORD_GONE:
                out.gone += 1
            elif module != "btrecord" and code in FEATURE_CODES:
                out.closed.append(module)
            else:
                out.refused[code] = out.refused.get(code, 0) + 1
                if module != "btrecord":
                    out.refused_panels.append(module)
                if sum(out.refused.values()) > MAX_REFUSALS:
                    raise
            return None

    def _group(self, target):
        out = self.out
        got = self._ask(*target)
        if got is None:
            return
        dn = self._dn.FromString(got)
        union = getattr(dn, target.module)
        if union.WhichOneof("body") != "openPanel":
            raise Stop("error", "NoPanelBody")
        ids = {}
        for bt, expire in IDS[target.module](union.openPanel):
            if bt and bt not in self._ids:
                ids.setdefault(bt, expire)
        self._ids.update(ids)
        arg = target.body["openPanel"]
        out.listed += [{"id": bt, "module": target.module, "arg": arg if isinstance(arg, int) else 0, "expire_ts": expire,
                        "svr_ms": dn.svrMs} for bt, expire in ids.items()]
        queried = 0
        for bt, expire in sorted(ids.items(), key=lambda x: -x[1]):
            if bt in self.known:
                out.skipped_stored += 1
            elif expire and expire * 1000 <= dn.svrMs:
                out.expired += 1
            elif self._ask("btrecord", {"queryBtRecord": bt}) is not None:
                self.known.add(bt)
                queried += 1
                out.queried += 1
        out.groups.append({"grp": target.module, "svr_ms": dn.svrMs, "listed": len(ids), "queried": queried})
