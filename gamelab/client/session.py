"""A records session: log in through the hosted client, list each group's records, query the ones not stored (OPT-30).

Why: the stage records of other players (`btrecord`, OPT-22) are only on the server. This drives `HostedRpc` (the game's
own `ed.Rpc`, so every request is the client's own bytes) through the same requests the client's records screen sends,
slowly, and stops at the first sign that the server minds. It never retries: a refusal, a bad signature, a dropped
connection or a silent server ends the run with its own exit code, and the operator decides what next.

Order: connect and `sdkLogin` (`LoginProxy:SendSdkLogin`), `login` (`SendLogin`, with `svrID` and `iToken` from the sdk
reply), then per group one list request `btrecord.recommendBtRecord {btGroupID, checkOwnedLineup = true}` (1019/3's
`ReqOpenBattleRecordView` shape, READ IN CODE hu_game_common2.lua 262834-262853; Android captures carry true) and one
`btrecord.queryBtRecord <id>` (`ReqBattleRecordData`) per listed id the store does not hold. One request is in flight at a
time, and requests leave at least `pace` seconds apart (the client's own click lock is `ed.lockClick(2, ...)`, unit
ASSUMED seconds). Heartbeats are the client's own (`ed.RpcHeart`), raised by `tick()` while the session waits.

Reply fields are read with `gamelab.wire` by field number, READ IN CODE (WORK/protos, cs.proto and btrecord.proto):
`cs.Dn` {3 svrMs, 4 error {1 code}, 1019 btrecord}; `btrecord.Dn_Union` {3 recommendBtRecord}; `Dn_RecBtRecord`
{1 records[]}; `BtRecordRec` {2 entry}; `msg.BtRecordEntry` {1 btID}. The reply body of a query is not read here: the
transport's stream files hold it and `tools.records harvest` stores it.

Stop rules (`EXIT`, one code each, no retry): refusal (an error reply; not `RECORD_GONE` to the
query of one record, which is counted and passed over in `RecordsSession` and `ShareSession`), signature (the client's own check failed:
`errorx.Code.SignCheckFailed` = 1018, or its log line), disconnect, control frame (flag bit 0x08, the server closing),
account (13, ENV-2: the login reply's uid is not `expect_uid`, checked before any other request; `expect_uid=None` is
allowed only on a transport that is not `live`; also an sdk reply with `isNewAccount`, before the game login that would
create a character), yidun (`needReportYiDunToken` in the login reply or in a push at any time: a captcha the client
would show), mark (17, `stop_if_marked`: the login shows a flag that the panel about to be opened would use up),
server (15, `SnapshotSession` only: an error code that is not a feature's own), timeout (no reply in
`reply_timeout`), budget (`max_requests` sent, logins included), error (10: any other failure, with the exception class
name in `Outcome.detail`: a transport `send` that raised, a protobuf stand-in (`encode`/`decode`) that raised (the client
calls no callback after its own "proto decode failed", so this stop replaces a 15 s wait), a frame the transport called a ProtocolError (len 0 or above
16 MiB), a Lua error from a reply, a reply that never went through the decode stand-in). A connect that failed
(refused, DNS) is a disconnect (5) with its class name. The tick runs the connect under pcall, so `HostedRpc.failure`
carries these to the wait loop. Only the class name is kept, never the message (it may hold a host).
The timeout default is 15 s, below the client's own `TickReconnect` (`_timeout_packet` = 20 s, READ IN CODE
hu_game_base.lua 11024, 14402-14463): at 30 s the client's own close always came first and a silent server read as a
disconnect. Heartbeats are not counted in `max_requests`.
`PanelSession` (OPT-32, below) reuses all of it for the mode panels: after the logins, one `openPanel` per panel.
`SnapshotSession` (OPT-72, below) sends reviewed read requests and skips a refused one.
`ShareSession` (OPT-47 F1, below) fetches shared-lineup lists (`share_lineup.queryLineup`, `share_body`, read back by
`parse_share_list`) and the records they name, under its own allow list (`SHARE_ALLOWED`, `SHARE_WIRE_IDS`).
ASSUMED: a list reply without a `btrecord` body counts as an empty list (the error field is what says refusal).
"""
import time

from gamelab import wire
from gamelab.client.hosted import HostedRpc

EXIT = {"refusal": 3, "signature": 4, "disconnect": 5, "control": 6, "yidun": 7, "timeout": 8, "budget": 9,
        "error": 10, "state": 11, "weekly": 12, "account": 13, "server": 15,   # 14: tools.accounts.live_guard
        "mark": 17}   # 16: OPT-77
SIGN_CHECK_FAILED = 1018   # errorx.Code.SignCheckFailed (WORK/protos/errorx_errorx.proto)
# The error codes that say one feature is closed to the account, and nothing about the session. READ IN CODE (names:
# WORK/protos errorx_errorx.proto; `ed.RpcHelper:HandleErrorCode`, hu_game_base.lua, takes what to do from the `ErrorCode`
# table's AlertType): each is Tips, a message after which the client goes on. That alone is no proof: 1005
# (MessageRateLimit) is Tips too. Not here: 1002 (UnknownRequest), on which the client quits, and 1017
# (FunctionNotExist), because a server without the function means that the request or the pack is wrong.
# ASSUMED: that the server answers a closed panel with one of these; any other code stops the run.
FEATURE_CODES = {1009: "ModuleSwitchNotOpen", 62033: "GuildNotIn", 82002: "ScheduleClosed", 82010: "ScheduleNotActive"}
CONTROL = 0x08             # flag bit of a control (close) frame (docs/protocol/transport.md)


RECORD_GONE = 11009   # errorx.Code.BattleRecordNotFound: the server no longer holds the record of a `queryBtRecord` (MEASURED,
                      # 3 replies). It says nothing about the account or the session


class Stop(Exception):
    def __init__(self, reason, detail=None):
        super().__init__(reason)
        self.reason, self.detail = reason, detail


class Outcome:
    """What a run did: `stop` (a key of EXIT, or None), `detail` (an exception class name for a disconnect or error
    stop that has one, the error code of a `server` stop), requests sent, and `groups` = [{grp, svr_ms, listed, queried}]
    of the groups that finished (a group the run stopped inside is not in it). `gone` counts the listed records that the
    server no longer has (`RECORD_GONE`), `gone_in` {grp: count} says in which list."""

    def __init__(self):
        self.stop = None
        self.detail = None
        self.requests = 0
        self.queried = 0
        self.gone = 0
        self.gone_in = {}
        self.skipped_stored = 0
        self.failed = 0   # share items whose list reply had no share_lineup body (ShareSession): not in `groups`
        self.groups = []

    @property
    def code(self):
        return EXIT[self.stop] if self.stop else 0


def parse_list(dn):
    """(svr_ms, [btID, ...]) from the cs.Dn bytes of a recommendBtRecord reply; ids in message order, empty ones kept out."""
    svr_ms, ids = 0, []
    for num, wt, v in wire.parse(dn):
        if num == 3 and wt == 0:
            svr_ms = v
        elif num == 1019 and wt == 2:
            for n2, w2, body in wire.parse(v):
                if n2 == 3 and w2 == 2:
                    for n3, w3, rec in wire.parse(body):
                        if n3 == 1 and w3 == 2:
                            for n4, w4, entry in wire.parse(rec):
                                if n4 == 2 and w4 == 2:
                                    for n5, w5, bt in wire.parse(entry):
                                        if n5 == 1 and w5 == 2 and bt:
                                            ids.append(bt.decode("utf-8", "replace"))
    return svr_ms, ids


def stop_if_marked(login, name):
    """Stop("mark") when the login reply `login` (`conn.Dn_Login`) holds the flag `name` of `enumx.FlagType`, before the
    panel that removes it is sent. A login without any flag counts as holding it: every stored login lists some, so
    an empty list means the reply was not understood. shortcut: a flag that a push sets after the login, as at the
    weekly reset, is not seen. MEASURED: localArena.openPanel removed the flag 1 of 1 time the
    state held it and 0 of 13 times it did not, bossRace.openPanel 1 of 1 and 0 of 18."""
    want = login.DESCRIPTOR.file.pool.FindEnumTypeByName("enumx.FlagType").values_by_name["FlagType_" + name].number
    if not login.user.flags or any(f.key.type == want for f in login.user.flags):
        raise Stop("mark", name)


LOGIN_IDS = frozenset({"11/1", "11/12", "11/11"})   # the logins and the client's own heartbeat
# Every frame a records fetch may put on the wire (the transport's `allowed_ids`): `btrecord` recommendBtRecord and
# queryBtRecord besides the logins.
RECORDS_WIRE_IDS = LOGIN_IDS | {"1019/3", "1019/1"}


class RecordsSession:
    def __init__(self, transport, request_key, sign_key, game_config, template, groups, known_ids=(), *, expect_uid,
                 pool=None, pace=2.0, max_requests=600, reply_timeout=15.0, clock=time.monotonic, step=0.05):
        if expect_uid is None and getattr(transport, "live", False):
            raise ValueError("a live session needs expect_uid: the account its login must answer with (ENV-2)")
        self.t, self.template, self.groups = transport, template, list(groups)
        self.expect_uid = expect_uid
        self.known = set(known_ids)
        self.pace, self.max_requests, self.reply_timeout = pace, max_requests, reply_timeout
        self.clock, self.step = clock, step
        self.out = Outcome()
        self._stop = None
        self._closing = False
        self._connected = []
        self._log_seen = 0
        self._next_at = 0.0
        self.refusal_code = None   # the code of the last error reply; never printed by the sessions
        self.rpc = HostedRpc(transport, request_key, sign_key, clock, pool=pool)
        self.rpc.configure(game_config)
        transport.register(on_connected=lambda: self._connected.append(1), on_message=self._on_message,
                           on_disconnected=self._on_disconnected)

    # ---- what the transport raises (never raises itself: the wait loop looks at `_stop`)
    def _on_message(self, body):
        if body[0] & CONTROL:
            self._stop = self._stop or "control"
            return
        self.rpc.deliver(body)
        logs = self.rpc.logs()
        new, self._log_seen = logs[self._log_seen:], len(logs)
        if any("signature verify failed" in m for m in new):
            self._stop = self._stop or "signature"

    def _on_disconnected(self):
        if not self._closing:
            self._stop = self._stop or "disconnect"

    # ---- waiting
    def _spin(self, until, timeout=None):
        deadline = None if timeout is None else self.clock() + timeout
        while True:
            if self.rpc.yidun_push:
                raise Stop("yidun")
            if self.rpc.failure:
                raise Stop(*self.rpc.failure)
            if self._stop:
                raise Stop(self._stop)
            if until():
                return
            if deadline is not None and self.clock() > deadline:
                raise Stop("timeout")
            self.t.pump(self.step)
            self.rpc.tick()
            while self._connected:
                self._connected.pop()
                self.rpc.deliver_connected()

    def _request(self, send):
        """Pace, count and send one request through `send(on_reply)`; wait for its reply. Returns (result, code)."""
        if self.out.requests >= self.max_requests:
            raise Stop("budget")
        self._spin(lambda: self.clock() >= self._next_at)
        self.out.requests += 1
        box = []
        send(lambda d, c: box.append((d, c)))
        self._spin(lambda: bool(box), self.reply_timeout)
        d, c = box[0]
        self._next_at = self.clock() + self.pace   # from the reply: the send itself leaves a tick after the queueing
        if c is not None:
            self.refusal_code = c
            raise Stop("signature" if c == SIGN_CHECK_FAILED else "refusal")
        return d

    # ---- the session
    def run(self):
        out = self.out
        try:
            self._log_seen = len(self.rpc.logs())
            if self._request(lambda cb: self.rpc.sdk_login(self.template["sdk"], cb))["isNewAccount"]:
                raise Stop("account", "NewAccount")   # the game login would create a character
            svr_id, i_token = self.rpc.sdk_reply
            login = self._request(lambda cb: self.rpc.game_login(
                {**self.template["login"], "svrID": svr_id, "iToken": i_token}, cb))
            if self.expect_uid is not None and login["uid"] != self.expect_uid:   # also 0: a reply with no user
                raise Stop("account")   # before any other request: the pair leads to another character (ENV-2)
            if login["needReportYiDunToken"]:
                raise Stop("yidun")
            self._logged_in(login["login"])
            for grp in self.groups:
                self._group(grp)
        except Stop as s:
            out.stop, out.detail = s.reason, s.detail
        except Exception as e:   # a transport or client error: stop like any other rule, keep the class name only
            out.stop, out.detail = "error", type(e).__name__
        finally:
            self._closing = True
            self.t.close()
        return out

    def _logged_in(self, login):
        """The login reply (`conn.Dn_Login`), before the first group; nothing to do here (`SnapshotSession` reads it)."""

    def _record(self, grp, bt, ask):
        """`ask()` sends the query of record `bt` of the list `grp`: True when the server gave it, False when it is gone
        (`RECORD_GONE`, counted). Any other refusal stops the run as before. The store has no place for a record that is
        gone, so a later run asks for it once more."""
        try:
            ask()
        except Stop as s:
            if s.reason != "refusal" or self.refusal_code != RECORD_GONE:
                raise
            self.out.gone += 1
            self.out.gone_in[grp] = self.out.gone_in.get(grp, 0) + 1
            return False
        self.known.add(bt)
        self.out.queried += 1
        return True

    def _group(self, grp):
        dn = self._request(lambda cb: self.rpc.send(
            "btrecord", {"recommendBtRecord": {"btGroupID": grp, "checkOwnedLineup": True}}, cb))
        svr_ms, ids = parse_list(dn)
        queried = 0
        seen = set()
        for bt in ids:
            if bt in seen:
                continue
            seen.add(bt)
            if bt in self.known:
                self.out.skipped_stored += 1
                continue
            queried += self._record(grp, bt, lambda: self._request(
                lambda cb, bt=bt: self.rpc.send("btrecord", {"queryBtRecord": bt}, cb)))
        self.out.groups.append({"grp": grp, "svr_ms": svr_ms, "listed": len(ids), "queried": queried})


# The mode panels the client opens with an empty `openPanel` (OPT-33/35). READ IN CODE (WORK/decompiled):
# dream-realm hu_game_module7.lua 2573-2597 (ReqOpenPanel, module "dreamBoss"), legend-trial hu_game_common2.lua
# 17690-17727 (ReqTowerOpenPanel, "tower"), dura hu_game_common2.lua 20989-21023 (ReqIdolTowerOpenPanel, "idolTower").
# Catalog 1129/1, 1137/1, 1083/1. The wire module name is camelCase (the byte comparison in tests/test_modes.py).
# "charms" (OPT-72) is the charm inventory: no login carries it (`Dn_Gem` holds one flag, `hasGem`; READ IN CODE,
# WORK/protos cs_common.proto). `ed.HeroGemProxy:OpenPanel` sends module "gem", `openPanel = Const.EmptyTable`
# (hu_game_common1.lua 208564-208604, 209196-209238); its reply handler only stores id and amount
# (`HeroGemModel:InitGems`, 207950-207990). Catalog 1084/1. `gem.recycle` takes an empty message too, so a panel is
# named here by module, never found by its shape.
PANELS = {"dream-realm": "dreamBoss", "legend-trial": "tower", "dura": "idolTower", "charms": "gem"}
PANEL_IDS = {"dream-realm": "1129/1", "legend-trial": "1137/1", "dura": "1083/1", "charms": "1084/1"}


def panel_wire_ids(panels):
    """Every frame a fetch of `panels` (keys of `PANELS`) may put on the wire (the transport's `allowed_ids`)."""
    return LOGIN_IDS | {PANEL_IDS[p] for p in panels}


class PanelSession(RecordsSession):
    """Login as `RecordsSession` does, then one `{openPanel = {}}` per panel name in `groups` (keys of `PANELS`), in the
    order given and each once, through the same pacing, budget and stop rules. A finished panel is
    `{"grp": name}` in `Outcome.groups`. The reply body is not read: the transport's stream files hold it."""

    def _group(self, panel):
        self._request(lambda cb: self.rpc.send(PANELS[panel], {"openPanel": {}}, cb))
        self.out.groups.append({"grp": panel})


# ---- the local arena (OPT-42), read-only
ARENA_MODULE = "localArena"   # cs.Up field 1032 (WORK/protos)
ARENA_ALLOWED = frozenset({(ARENA_MODULE, "openPanel"), (ARENA_MODULE, "queryOppo"), (ARENA_MODULE, "queryHis"),
                           ("btrecord", "queryBtRecord")})


# The three bodies, each the client's own (tests/test_arena.py records `ed.ArenaProxy:ReqOpenArenaMainView`,
# `ReqGetOppoData` and `ReqHisList`; READ IN CODE game_module2.lua 64037-64160, 64838-64887: module "localArena").
ARENA_BODIES = {"openPanel": {"openPanel": {}}, "queryOppo": {"queryOppo": {}}, "queryHis": {"queryHis": {}}}
# Every frame an arena fetch may put on the wire (the transport's `allowed_ids`): the logins and the client's own
# heartbeat besides the four requests above.
ARENA_WIRE_IDS = frozenset({"11/1", "11/12", "11/11", "1032/1", "1032/7", "1032/8", "1019/1"})


class Forbidden(Exception):
    """A request a session does not send. The arena session: not on `ARENA_ALLOWED`, not exactly one action, or
    `queryOppo` before a panel that says `isChallenging`. `SnapshotSession`: not one of its rows. Raised before the client's Lua is called, so nothing is queued."""


def _sub(buf, *path):
    """The bytes of the nested message at field numbers `path` of `buf`, or None when one of them is absent."""
    for num in path:
        found = None
        for n, wt, v in wire.parse(buf):
            if n == num and wt == 2:
                found = v
        if found is None:
            return None
        buf = found
    return buf


def parse_panel(dn):
    """{ticketCnt, isChallenging, refreshCnt, weeklyReport (bool)} from the cs.Dn bytes of an `openPanel` reply, or None
    when the reply has no `openPanel` body. READ IN CODE (WORK/protos): cs.Dn 1032, `local_arena.Dn_Union` 1,
    `Dn_OpenPanel` 3 ticketCnt, 5 isChallenging, 6 refreshCnt, 14 weeklyReport."""
    body = _sub(dn, 1032, 1)
    if body is None:
        return None
    out = {"ticketCnt": 0, "isChallenging": False, "refreshCnt": 0, "weeklyReport": False}
    for n, wt, v in wire.parse(body):
        if n == 3 and wt == 0:
            out["ticketCnt"] = v
        elif n == 5 and wt == 0:
            out["isChallenging"] = bool(v)
        elif n == 6 and wt == 0:
            out["refreshCnt"] = v
        elif n == 14 and wt == 2:
            out["weeklyReport"] = True
    return out


def parse_opponents(dn):
    """(users, robots) of a `queryOppo` reply: `Dn_Union` 8, `Dn_QueryOppo.oppos` 1, `OppoEntry` 1 user / 2 robot. A reply
    with no body counts as an empty list (ASSUMED)."""
    body = _sub(dn, 1032, 8)
    users = robots = 0
    for n, wt, v in wire.parse(body or b""):
        if n == 1 and wt == 2:
            for n2, w2, _ in wire.parse(v):
                users += n2 == 1 and w2 == 2
                robots += n2 == 2 and w2 == 2
    return users, robots


def parse_history(dn):
    """The `battleID`s of a `queryHis` reply in message order, empty ones kept: `Dn_Union` 7, `Dn_QueryHis.hisList` 1,
    `msg.LocalArenaHis` 9."""
    ids = []
    for n, wt, v in wire.parse(_sub(dn, 1032, 7) or b""):
        if n == 1 and wt == 2:
            ids += [b.decode("utf-8", "replace") for n2, w2, b in wire.parse(v) if n2 == 9 and w2 == 2] or [""]
    return ids


class ArenaSession(RecordsSession):
    """Read the local arena without spending anything (OPT-42): after the logins, `openPanel`; `queryOppo` only when
    the panel says `isChallenging` (the client's own condition, READ IN CODE game_module2.lua 74512-74540) and `oppos`
    was asked for; with `history`, `queryHis` and one `queryBtRecord` per distinct non-empty `battleID` not in
    `known_ids`, at most `max_records`; then `openPanel` again. The run stops with `state` if `ticketCnt`,
    `isChallenging`, `refreshCnt` or the presence of `weeklyReport` differ between the two panels. The first panel of a
    week carries the report, pays its reward and removes the flag `LocalArena_WeeklyReport` (MEASURED, 1 of 1), so the
    game should be the one to open it: the run stops with `mark` before any panel when the login holds that flag
    (`stop_if_marked`), and with `weekly` right after the first panel if that one carries a `weeklyReport` all the same.

    Every request goes through `_ask`, which refuses anything not on `ARENA_ALLOWED` before it is counted or queued
    (an allow list, so a new action cannot pass); `_send` checks again. A refusal of any request, a record included,
    stops the run, as in `RecordsSession`. Results are attributes of `out`: `open_challenge`, `users`, `robots`,
    `history_listed`, `fetched`, `skipped_known`, `weekly_report`, `state_after` (None when the run stopped before
    the second panel: the state was not read)."""

    def __init__(self, transport, request_key, sign_key, game_config, template, what=("oppos", "history"),
                 known_ids=(), max_records=20, **kw):
        super().__init__(transport, request_key, sign_key, game_config, template, ["arena"], known_ids, **kw)
        self.what, self.max_records = set(what), max_records
        self._challenging = False
        o = self.out
        o.open_challenge, o.users, o.robots, o.history_listed = False, 0, 0, 0
        o.fetched = o.skipped_known = 0
        o.weekly_report, o.state_after = False, None

    def _logged_in(self, login):
        stop_if_marked(login, "LocalArena_WeeklyReport")

    def _check(self, module, body):
        if not isinstance(body, dict) or len(body) != 1:
            raise Forbidden("a request body holds exactly one action")
        action = next(iter(body))
        if (module, action) not in ARENA_ALLOWED:
            raise Forbidden(f"{module}.{action} is not on the arena allow list")
        if action == "queryOppo" and not self._challenging:
            raise Forbidden("queryOppo before a panel with isChallenging")

    def _send(self, module, body, on_reply):
        self._check(module, body)
        self.rpc.send(module, body, on_reply)

    def _ask(self, module, body):
        """One allowed request and its reply (`_request`); a forbidden one raises before it is counted or queued."""
        self._check(module, body)
        return self._request(lambda cb: self._send(module, body, cb))

    def _panel(self):
        panel = parse_panel(self._ask(ARENA_MODULE, ARENA_BODIES["openPanel"]))
        if panel is None:
            raise Stop("error", "NoPanelBody")
        return panel

    def _group(self, _):
        out = self.out
        before = self._panel()
        out.weekly_report = before["weeklyReport"]
        if before["weeklyReport"]:
            raise Stop("weekly")
        out.open_challenge = self._challenging = before["isChallenging"]
        if "oppos" in self.what and self._challenging:
            out.users, out.robots = parse_opponents(self._ask(ARENA_MODULE, ARENA_BODIES["queryOppo"]))
        if "history" in self.what:
            ids = list(dict.fromkeys(i for i in parse_history(self._ask(ARENA_MODULE, ARENA_BODIES["queryHis"]))
                                     if i))
            out.history_listed = len(ids)
            for bt in ids:
                if bt in self.known:
                    out.skipped_known += 1
                    continue
                if out.fetched >= self.max_records:
                    break
                self._ask("btrecord", {"queryBtRecord": bt})
                self.known.add(bt)
                out.fetched += 1
        after = self._panel()
        keys = ("ticketCnt", "isChallenging", "refreshCnt", "weeklyReport")
        out.state_after = "unchanged" if all(before[k] == after[k] for k in keys) else "changed"
        out.groups.append({"grp": "arena"})
        if out.state_after == "changed":
            raise Stop("state")


# ---- the account snapshot (OPT-72), read-only
def snapshot_wire_ids(rows):
    """Every frame a snapshot of `rows` may put on the wire (the transport's `allowed_ids`)."""
    return LOGIN_IDS | {r.id for r in rows}


class SnapshotSession(RecordsSession):
    """Send reviewed read requests (`gamelab.client.screens.Row`, only of kind `read-only`) after the logins, each once,
    or with `twice` the whole list a second time. `gates_of(login)` gives the gate names open for the account, from the
    login reply; a row is sent when all of its `gate` are among them.

    The allow list is the rows themselves: `_send` refuses any other module or body with `Forbidden` before it is
    counted or queued. A row answered with one of `FEATURE_CODES` is skipped, and not asked again in the second pass; one
    more than `max_refusals` stops the run with `refusal`. Every other error code (rate limit, duplicate login,
    maintenance, a kicked or banned user, a code nobody has read) stops the run at once with `server`, the code in
    `Outcome.detail`, and the row is not among the refused. A refused login, and every other stop rule, ends the run at
    once as in `RecordsSession`.

    Results, on `out`: `opened` {row key: times opened}, `refused` {row key: error code}, `closed` (keys whose gate is
    not open), `gates_read` (False when the run stopped before the login reply was read)."""

    def __init__(self, transport, request_key, sign_key, game_config, template, rows, *, gates_of, twice=False,
                 max_refusals=2, **kw):
        rows = list(rows)
        for r in rows:
            if r.kind != "read-only":
                raise Forbidden(f"{r.module}.{r.action} is {r.kind}, not read-only")
        super().__init__(transport, request_key, sign_key, game_config, template, rows * (2 if twice else 1), **kw)
        self.rows, self.gates_of, self.max_refusals = rows, gates_of, max_refusals
        self._bodies = {r.module: [] for r in rows}
        for r in rows:
            self._bodies[r.module].append(r.body)
        self.out.opened, self.out.refused = {}, {}
        self.out.closed, self.out.gates_read = [], False

    def _logged_in(self, login):
        gates = self.gates_of(login)
        self.out.closed = [r.key for r in self.rows if not r.gate or not set(r.gate) <= set(gates)]
        self.out.gates_read = True

    def _check(self, module, body):
        if body not in self._bodies.get(module, ()):
            raise Forbidden(f"a request of {module} that is not one of the snapshot's rows")

    def _send(self, module, body, on_reply):
        self._check(module, body)
        self.rpc.send(module, body, on_reply)

    def _group(self, row):
        out = self.out
        if row.key in out.closed or row.key in out.refused:
            return
        self._check(row.module, row.body)
        try:
            self._request(lambda cb: self._send(row.module, row.body, cb))
        except Stop as s:
            if s.reason != "refusal":
                raise
            if self.refusal_code not in FEATURE_CODES:
                raise Stop("server", f"code {self.refusal_code}") from None
            out.refused[row.key] = self.refusal_code
            if len(out.refused) > self.max_refusals:
                raise
            return
        out.opened[row.key] = out.opened.get(row.key, 0) + 1


# ---- shared lineups (OPT-47 F1), read-only
SHARE_MODULE = "share_lineup"   # cs.Up/cs.Dn field 1116 (WORK/protos)
SHARE_ALLOWED = frozenset({(SHARE_MODULE, "queryLineup"), ("btrecord", "queryBtRecord")})
# Every frame a share fetch may put on the wire (the transport's `allowed_ids`): the logins, the client's own heartbeat,
# `share_lineup.queryLineup` (1116/2) and `btrecord.queryBtRecord` (1019/1).
SHARE_WIRE_IDS = frozenset({"11/1", "11/12", "11/11", "1116/2", "1019/1"})


def share_body(type_, id_):
    """The body of the client's own `ed.ShareRankNet:ReqShareRankList(type, id, nil, nil, 1, false, cb)`: page 1, no hero
    filters, no match-degree order (the game-file test in tests/test_share_session.py runs the client's function and
    compares)."""
    return {"queryLineup": {"type": type_, "id": id_, "includeHeroIDs": [], "excludeHeroIDs": [],
                            "pageID": 1, "orderByMatchDegree": False}}


def parse_share_list(dn):
    """(svr_ms, record ids, entries, uids) from the cs.Dn bytes of a `queryLineup` reply, read by field number. READ IN
    CODE (WORK/protos): cs.Dn 3 svrMs, 1116 share_lineup; `share_lineup.Dn_Union` 2 queryLineup; `Dn_QueryLineup` 1
    lineups[] (`msg.LineupEntry`), 2 uids[] (int64, packed or not). `record ids` are the non-empty `btRecordID`s (entry
    field 5) in list order, duplicates kept; `entries` are the raw bytes of every lineup entry in list order; a reply
    with no `share_lineup` body counts as an empty list (ASSUMED)."""
    svr_ms = 0
    for num, wt, v in wire.parse(dn):
        if num == 3 and wt == 0:
            svr_ms = v
    ids, entries, uids = [], [], []
    for n, wt, v in wire.parse(_sub(dn, 1116, 2) or b""):
        if n == 1 and wt == 2:
            entries.append(v)
            for n2, w2, bt in wire.parse(v):
                if n2 == 5 and w2 == 2 and bt:
                    ids.append(bt.decode("utf-8", "replace"))
        elif n == 2 and wt == 0:
            uids.append(v)
        elif n == 2 and wt == 2:
            pos = 0
            while pos < len(v):
                val, pos = wire.read_varint(v, pos)
                uids.append(val)
    return svr_ms, ids, entries, uids


class ShareSession(RecordsSession):
    """Fetch shared lineups (OPT-47 F1): after the logins, per item `(type, id)` one `queryLineup` list (the body of
    `share_body`), then one `queryBtRecord` per distinct non-empty record id of the list that is not in `known_ids`, at
    most `per_id`. Nothing else is sent: every request goes through `_ask`, which refuses anything not on
    `SHARE_ALLOWED`, or a body of more than one action, before it is counted or queued (`_send` checks again). A
    refusal of any request stops the run, except a record that is gone, as in `RecordsSession`; a gone record counts
    towards `per_id`, so the number of requests keeps its bound. A finished item is
    `{"grp": (type, id), "svr_ms", "listed", "queried"}` in `Outcome.groups` (`listed` counts record ids as listed,
    `queried` those sent); an item the run stopped inside, or whose list reply had no body (`Outcome.failed`), is not in it."""

    def __init__(self, transport, request_key, sign_key, game_config, template, items, per_id=10, known_ids=(), **kw):
        super().__init__(transport, request_key, sign_key, game_config, template, [tuple(i) for i in items],
                         known_ids, **kw)
        self.per_id = per_id

    def _check(self, module, body):
        if not isinstance(body, dict) or len(body) != 1:
            raise Forbidden("a request body holds exactly one action")
        action = next(iter(body))
        if (module, action) not in SHARE_ALLOWED:
            raise Forbidden(f"{module}.{action} is not on the share allow list")

    def _send(self, module, body, on_reply):
        self._check(module, body)
        self.rpc.send(module, body, on_reply)

    def _ask(self, module, body):
        self._check(module, body)
        return self._request(lambda cb: self._send(module, body, cb))

    def _group(self, item):
        type_, id_ = item
        dn = self._ask(SHARE_MODULE, share_body(type_, id_))
        if _sub(dn, 1116, 2) is None:   # no queryLineup body: the item is not finished, and no row may mark it fresh
            self.out.failed += 1
            return
        svr_ms, ids, _entries, _uids = parse_share_list(dn)
        queried = 0
        seen = set()
        for bt in ids:
            if bt in seen:
                continue
            seen.add(bt)
            if bt in self.known:
                self.out.skipped_stored += 1
                continue
            if queried + self.out.gone_in.get(item, 0) >= self.per_id:
                break
            queried += self._record(item, bt, lambda bt=bt: self._ask("btrecord", {"queryBtRecord": bt}))
        self.out.groups.append({"grp": (type_, id_), "svr_ms": svr_ms, "listed": len(ids), "queried": queried})
