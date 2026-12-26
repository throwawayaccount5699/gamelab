"""A mode's leaderboard, the teams its players shared and their records (OPT-74): the requests and the session.

Why: the best players' battles are the best start for a search, and the shared list of a mode (`share_lineup.queryLineup`)
is not ordered by the board. READ IN CODE (hot-update 1463096), for Dream Hunt:

- `BossRaceController.OpenRankBoard` (hu_game_module8.lua 125320-125450) opens the view `WzBossRaceWeekly` (107) for the
  running week ("this week") and the one before; the week is the board's one parameter (`RankBoardModel.GetSendParams`,
  hu_game_module5.lua 88486-88590, adds a war zone or a server for other boards and nothing for this one).
- An entry of the reply is a rank, `points` and `entryID` (the uid): no battle and no team. `points` are the kills and the
  time as `BossRace.BattleTimeLimit` minus the milliseconds (RankBoardBossRaceComponent, hu_game_module5.lua 95530-95700;
  the titles of `RankBoard` 108).
- `openPanel` gives the first 20 ranks (`RankBoardView.FirstEnd`; MEASURED on another board: 20 of 21). For the ranks after them
  the client sends `rank.scroll` with `Down` once and then holds the board to be complete (`RankBoardModel.NeedReload`,
  85111-85117).
- `share_lineup.queryByUIDs` gives the shared lineup, with its record's id, of the players it names; the client asks for at
  most 20 at a time and leaves out its own uid (`ShareRankListData.RequestUIDInfo`, hu_game_module7.lua 160750-161120).
  The client takes those uids from a `queryLineup` reply; taking them from the leaderboard is this tool's own choice. The
  request has the same form.
- A player may have shared another battle than the ranked one, so a lineup counts as the ranked battle (`same`) only when
  its kills and its time are the entry's: a lineup's `param` and `damage` are the entry's first two points (MEASURED,
  1 entry, whose time stamp and record agree too).

**Whose board:** the request names no war zone, and the view's name says "Wz". ASSUMED: the server answers with the board of
the war zone of the account that asks.

A session sends the logins, these three and one `queryBtRecord` per listed record that is not stored; nothing is
claimed, bought, played, shared or marked. The game's reply handlers do not run (`gamelab.client.own`).
"""
from typing import NamedTuple

from gamelab.client import own, screens
from gamelab.client.session import LOGIN_IDS, Stop

PER_QUERY = 20     # `ShareRankListData.maxQueryUidCount`: min(Param.ShareLineup_PageDetailCnt, 20)
TOP_MAX = 200      # RankBoardView[107].LimitEnd
SCROLL_DOWN = 2    # enumx.RankBoardScrollType.Down


class Board(NamedTuple):
    view: int      # enumx.RankBoardViewType
    share: int     # enumx.ShareLineupType
    gate: str


BOARDS = {"dream-hunt": Board(107, 6, "ScheduleType_BossRace")}


class BoardTarget(NamedTuple):
    module: str    # the board's name in BOARDS, for the outcome's groups
    params: list   # the board's parameters
    share_id: int
    self_uid: int
    limit: int     # ms; the second of an entry's points is this minus its time
    body = None    # its requests are built from the board's replies (`BoardSession._send_body`)


_GATE = ("ScheduleType_BossRace",)
ROWS = (
    screens.Row(
        "rank", "openPanel", "1112/1", "cs_common.Up_RankOpenPanel", {"openPanel": {"typ": 107, "params": [1]}}, "read-only",
        "READ IN CODE: sender hu_game_module5.lua 88866-88908; argument: the view and the week (module docstring); the "
        "callback hands the reply to RankBoardModel.InitStepData, which stores. The reply has no reward field",
        sender="RankProxy.ReqOpenRankBoard", args=(107, [1]), gate=_GATE, code=("RankBoardModel.GetSendParams",),
        digest="00ac1c00701bb51c", others=True),
    screens.Row(
        "rank", "scroll", "1112/2", "rank.Up_Scroll", {"scroll": {"typ": 107, "params": [1], "scrollTyp": SCROLL_DOWN}},
        "read-only",
        "READ IN CODE: sender hu_game_module5.lua 88910-88963; the same board, the ranks after the first; the callback hands "
        "the reply to RankBoardModel.ReloadStepData, which stores. The reply has the fields of openPanel's",
        sender="RankProxy.ReqGetAllRankBoardData", args=(107, [1], SCROLL_DOWN), gate=_GATE,
        code=("RankBoardModel.GetSendParams",), digest="bcb88d7960df0037", others=True),
    next(r for r in screens.ROWS if r.key == ("share_lineup", "queryByUIDs"))._replace(
        kind="read-only", body={"queryByUIDs": {"type": 6, "id": 1, "uids": [1]}}, args=(6, 1, [1]), gate=_GATE,
        evidence="READ IN CODE: sender hu_game_common1.lua 226124-226154, caller ShareRankListData.RequestUIDInfo (module "
                 "docstring); the caller adds the lineups to its list. `unclear` in screens.ROWS for its arguments, which "
                 "are the board's here. Sharing is `share`, a request of its own"),
)
WIRE_IDS = LOGIN_IDS | {r.id for r in ROWS} | {own.QUERY_ID}


def problems(pool, probe):
    """As `own.problems`. The board's model reads a server id of the login and builds a scene when it is made, which a
    probe without a login or a scene has not: both are stand-ins, and neither reaches the request of this board. `scroll`
    has no read verb in its name, so the schema check calls it no candidate; the reading above answers that."""
    probe.lua.execute("ed.HeroShowScene = ed.HeroShowScene or {New = function() return {} end}; "
                      "ed.Mvc.GetProxy(ed.RankBoardModel).curServerID = 1")
    known = (("rank", "scroll"), "not a candidate (no read verb)")
    return [p for p in screens.validate(ROWS, screens.universe(pool), screens.gates(pool)) if (p.key, p.why) != known] \
        + screens.drift(ROWS, probe)


class BoardSession(own.OwnSession):
    """An `OwnSession` whose targets may also be `BoardTarget`s: the board's first `top` ranks, the lineups those players
    shared, then the records that are not stored yet, best rank first. The players are asked for from the last ranks to
    the first, so the newest list of the store is the one of the best ranks (`tools.modes dream-hunt --teams share:K` reads
    the newest list).

    `out.board`: {name: {"params", "share_id", "cnt", "svr_ms", "limit", "entries": [{"rank", "points", "bt": record id or
    None, "same": the shared battle is the ranked one, "seen": [kills, time value] of the lineup or None}]}}; no uid."""

    def __init__(self, *a, top=50, **kw):
        super().__init__(*a, **kw)
        self.top = top
        self.out.board = {}

    def _logged_in(self, login):
        super()._logged_in(login)
        self._bodies = [(t.module, t.body) for t in self.groups if isinstance(t, own.Target)]

    def _send_body(self, module, body):
        """The reply's union of `module`, or None (`OwnSession._ask`)."""
        self._bodies.append((module, body))
        got = self._ask(module, body)
        if got is None:
            return None, 0
        dn = self._dn.FromString(got)
        union, action = getattr(dn, module), next(iter(body))
        if union.WhichOneof("body") != action:
            raise Stop("error", "NoPanelBody")
        return getattr(union, action), dn.svrMs

    def _group(self, target):
        if isinstance(target, own.Target):
            return super()._group(target)
        out, b = self.out, BOARDS[target.module]
        panel, svr_ms = self._send_body("rank", {"openPanel": {"typ": b.view, "params": target.params}})
        if panel is None:
            return
        ranks = {e.rank: e for e in panel.entries}
        if len(ranks) < min(self.top, panel.cnt):
            more, _ = self._send_body("rank", {"scroll": {"typ": b.view, "params": target.params, "scrollTyp": SCROLL_DOWN}})
            ranks.update({e.rank: e for e in more.entries} if more is not None else {})
        entries = [ranks[r] for r in sorted(ranks) if 0 < r <= self.top]
        rows = {e.entryID: {"rank": e.rank, "points": list(e.points), "bt": None, "same": False, "seen": None} for e in entries}
        out.board[target.module] = {"params": target.params, "share_id": target.share_id, "cnt": panel.cnt,
                                    "entries": list(rows.values()), "svr_ms": svr_ms, "limit": target.limit}
        uids = [u for u in rows if u != target.self_uid]
        for i in reversed(range(0, len(uids), PER_QUERY)):
            got, _ = self._send_body("share_lineup", {"queryByUIDs": {"type": b.share, "id": target.share_id,
                                                                      "uids": uids[i:i + PER_QUERY]}})
            for line in got.lineups if got is not None else ():
                if line.uid in rows and line.btRecordID:
                    row, seen = rows[line.uid], [line.param, line.damage]
                    row.update(bt=line.btRecordID, seen=seen, same=row["points"][:2] == seen)
        bts = [r["bt"] for r in rows.values() if r["bt"]]
        self._ids.update(bts)
        queried = 0
        for bt in bts:
            if bt in self.known:
                out.skipped_stored += 1
            elif self._ask("btrecord", {"queryBtRecord": bt}) is not None:
                self.known.add(bt)
                queried += 1
                out.queried += 1
        out.groups.append({"grp": target.module, "svr_ms": svr_ms, "listed": len(bts), "queried": queried})
