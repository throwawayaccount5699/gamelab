"""Fetch stage battle records through the game's own network client (OPT-30). Steps 3 (`check`) and 5 (`plan`, `run`).

    python -m tools.fetch_records check
    python -m tools.fetch_records plan STAGE [STAGE ...] --acct NAME [--max-age HOURS] [--pace S] [--max-requests N]
    python -m tools.fetch_records run STAGE [STAGE ...] --acct NAME (--to 127.0.0.1:PORT | --live) [same options]
    python -m tools.fetch_records plan|run [--group G ...] --acct NAME ...        (groups, beside or instead of stages)
    python -m tools.fetch_records plan|run --share TYPE:ID [--share ...] [--per-id N] --acct NAME ...   (OPT-47 F1)
    python -m tools.fetch_records plan|run --own [MODULE ...] --acct NAME ...     (the account's own battles, OPT-74)
    python -m tools.fetch_records plan|run --board dream-hunt [--top N] [--own ...] --acct NAME ...   (OPT-74)

`--group G` takes a battle group the client's records button would show (`BattleGroup.IsBtCheckEnabled` and
`BattleMode.IsRecordRecommend` of its mode); any other exits 2 before a file or socket. `--share TYPE:ID` (type 1, 3
or 6) fetches one shared-lineup list (`ShareSession`) and up to `--per-id` (0-20, default 10) records of it; a run is
records (stages, groups) or shares, never both. A share item gets a `share_fetches` row (type, id, session, svr_ms,
listed, queried, live) after the harvest kept the stream. The bound of `plan` is items x (1 + per_id) + 2 for shares.

`--own` fetches the account's OWN recorded battles (`gamelab.client.own`: which panels name them, which are left out and
why): after the logins the panel of each mode that is open in the login, the MODULEs given or megaBoss,
dreamBoss, bossRush, disaster and guildCoopBoss (bossRace only by name: opening it can clear a red dot, and with that flag in the login the run stops, exit 17), and one `queryBtRecord` per listed id the store lacks. For
megaBoss it asks for each boss that the login's push says is alive, and for a dead one while its schedule still runs;
with neither the panel is not sent. Before the login the reviewed rows are held against the pack in use, and a stale row
stops the command (exit 1). The records go to the store as every other one, and a record whose first player is this
account gets an `own_records` row (record_id, uid, module, arg, session, svr_ms, expire_ts); one of another player is
counted and gets none. A panel or record refused with a code of its own is counted and passed over, twice at most; the
third, and any code of the server itself, stops the run. A budget stop keeps what came before it: run it again for the rest. It asks each time, with no
`--max-age`.

`--board dream-hunt` (`gamelab.client.board`) reads the leaderboard of the running week, ranks 1 to `--top` (default 50), then
the lineups those players shared (`share_lineups`, where `tools.modes dream-hunt --teams share:K` finds them) and their
records. A rank gets a `board_entries` row (board, param, session, rank, points, record_id, svr_ms), without the
player's uid. With `--own` both go in one login, the own battles first.

`--acct NAME` is required (ENV-2, docs/accounts.md): the template is that account's newest login pair, the fetch rows
are its own (`record_fetch_accounts`, a table beside `record_fetches`; `plan` counts only its rows) and a `--live` run stops with exit 13 when the login
reply is another account's. A `--live` run also takes the account's lock and checks that its game client is not
running (`tools.accounts.live_guard`; exit 14 when refused); `--to` runs take neither. `migrate_uids` gives the rows
of older runs the account their session folder's frames name; a row it cannot place counts for no account.

`plan` touches no network: it prints the groups of the stages (`records.stage_map`), those fetched within `--max-age`
(default 24 h, from the store's `record_fetches`), the request upper bound (groups to fetch x 11 + 2: one list and at
most ten queries per group, plus the two logins) and the time at `--pace`. `run` does it: `gamelab.client.session`
logs in with the template of the newest official Android `sdkLogin`/`login` pair in WORK/captures/streams (fields
copied: the sdk request's `appID appUID pToken isDebug svrLang`, the login's `appID appUID lang deviceInfo cliVersion ip
hostUrl`; `svrID` and `iToken` come from the live sdk reply, MEASURED 5 of 5 captured pairs: `Up_Login.svrID`/`iToken`
equal the `Dn_SDKLogin` values; `timeZone cmsPushID douyinInfo` stay unset, `needReportYiDunToken` false), lists each
group and queries the records the store lacks. `--to` is a server on this machine (loopback only, never checked
against DNS); `--live` uses the first gate host the client's own `GetHostData` gives after `configure` (Game.json) and
needs the maintainer's say-so; tests never run it. Stream files go to `WORK/records/sessions/fetch-<UTC>/` (named as
tools.pcap_streams names them; not under captures/streams), `records.harvest` stores them, and each finished group gets a
`record_fetches` row (grp, session, svr_ms, listed, queried, live), and its session's account goes to `record_fetch_accounts`. The rows are written only after `records.harvest`
of the session folder succeeded and kept the stream (no `not_gate`, no `bad_streams`); if it raised or dropped the
stream, no row is written, that is said, and the exit code is 1 unless the stop rule's own code is higher. Only rows with
`live` = 1 (a `--live` run) count as fetched in `plan`, `run` and `tools.lineup` (`lineup_seeds.fetched_groups`): a
`--to` run against a local server never hides a group from the live fetch. A table made before the column existed is
migrated by adding `live` (default 0).

Exit codes: 0 done, 1 something missing (named) or the harvest failed, 2 bad arguments (`--to` takes only
127.0.0.1:PORT; `--pace` finite and at least 2), and per stop rule (no retry): 3 refusal, 4 signature, 5 disconnect
(also a refused or failed connect, with the exception class name), 6 control frame, 7 needReportYiDunToken, 8 reply
timeout (15 s, below the client's own 20 s), 9 request budget, 10 transport or client error (the exception class name
is printed), 13 a `--live` login reply that is another account's, 14 refused by the live guard (lock held, game
client running, adb answered oddly). Heartbeats are not counted in the request budget. Only counts are printed: no token, uid, record ID or
host.

Why: the live-server rule (AGENTS.md section 1) says every request is built by the client's own code path. Before the
hosted client (`gamelab.client.hosted.HostedRpc`, the game's `ed.Rpc` run headless) may talk to anyone, `check`
proves it emits what the real client sent: it replays the official fresh-login gate connections of the captures in
WORK through a hosted client on a `MemoryTransport` (no socket) and compares every frame it emits.

What "identical" means (MEASURED: 270 of 519 captured requests have the protobuf fields in canonical
order; the rest differ because lua-protobuf walks the Lua table in `pairs` order):
- Pinned pass. The client's `Encode` stand-in checks that the Lua table equals the captured `cs.Up` as a message and
  returns the captured protobuf bytes. Flag, signature, zlib and AES are then the client's own, and the frame must
  equal the captured one byte for byte. A frame that differs is reported with its connection, request index and the
  part that differs (flag / seq / signature / body).
- Heartbeats are not sent by the replay: the clock advances and `tick()` raises them; they are compared on ID,
  cliSeq and svrSeq.
- sdkLogin and login go through `sdk_login` / `game_login` with the fields read from the captured request, so the
  client's own `LoginProxy` builds the table.
- Unpinned pass. For the btrecord requests (1019/1 and 1019/3) and the share list request (1116/2, OPT-47 F1) the
  protobuf the client builds itself must equal the captured one as a message; the last line of `check` counts the
  share ones.

A push whose game handler fails (it needs models no UI built here; its svrSeq is already kept) is counted, not
raised. The down frames are fed in capture order: before each request until the client's svrSeq equals the request's;
a request the client keeps queued gets the next down frame while a reply is outstanding. The real client sometimes sends the
next request before the reply to the last (MEASURED: two consecutive requests of one connection carry the same
svrSeq) because its UI used `ed.Rpc:SendAsync`: the recv queue's `Available` is true only after an async entry (READ
IN CODE hu_game_base.lua 12120, probed by running it). The replay reads which call a request used from the capture:
async when the next request carries a smaller svrSeq than this request's reply. A down stream that
ends first is counted, not raised. Connections are the official gate connections of every folder under
WORK/captures/streams (`tools.capture_run.gate_dn_streams`), minus the ones to our own server
(`gamelab.server.replay.OWN_SERVER`), minus the ones that do not open with sdkLogin (reconnects, and connections
that began mid-session: counted separately). Only counts are printed: no token, uid, record ID or host.

Delivered replies (OPT-57). A control frame (flag bit 0x08) is never delivered: while requests remain it is skipped
and counted (`control frames skipped by the replay`; delivering it made the client close and stop its
heartbeats). After the last request the replay delivers the remaining down frames (a control frame is counted and not delivered), then counts the requests whose reply is on file (a response frame with their
cliSeq; heartbeats excluded) and whose callback ran. A request with a reply on file and no callback is a MISMATCH line
and exit 1, with the class name when a protobuf stand-in raised (`HostedRpc.failure`). `check` also replays the fetch
session folders (WORK/records/sessions, WORK/modes/state, the arena sessions, WORK/snapshot/streams) and prints a `fetch
sessions:` line with the same counts; their MISMATCH lines say `session connection`.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gamelab import wire  # noqa: E402
from gamelab.client import board, own  # noqa: E402
from gamelab.client.hosted import hot_update_pool  # noqa: E402
from gamelab.client.session import RECORDS_WIRE_IDS, SHARE_WIRE_IDS, RecordsSession, ShareSession  # noqa: E402
from gamelab.framing import Framing  # noqa: E402
from gamelab.paths import work_dir  # noqa: E402
from gamelab.server import codec, replay  # noqa: E402
from tools import accounts, records  # noqa: E402

SDK_LOGIN, LOGIN, RECONNECT, HEARTBEAT = "11/1", "11/12", "11/10", "11/11"
BTRECORD = ("1019/1", "1019/3")
SHARE_LIST = ("1116/2",)   # share_lineup.queryLineup: built by the client, compared as a message like the btrecord ones
CONTROL = 0x08         # flag bit of a control (close) frame; not delivered (session.py)
STEP = 0.25            # seconds of fake clock per tick
SEND_STEPS = 40        # ticks a request may need to leave (the connect timer is 1 s)
HEARTBEAT_STEPS = 20000
SETTLE = 8             # quiet ticks before a queued request is given the next down frame
SDK_FIELDS = ("appID", "appUID", "pToken", "isDebug", "svrLang")
LOGIN_FIELDS = ("appID", "appUID", "lang", "timeZone", "svrID", "iToken", "cmsPushID", "deviceInfo", "cliVersion",
                "ip", "hostUrl", "douyinInfo")


class Missing(Exception):
    """Something the check needs is not in the work folder: the message says what."""


def frames(path):
    return [body for _, body in Framing("len:u32be").feed(Path(path).read_bytes())]


def connections(stream_roots, key):
    """(fresh, reconnects, others): fresh = [(up path, dn path)] of official connections that open with sdkLogin."""
    from tools.capture_run import gate_dn_streams
    fresh, reconnects, others = [], 0, 0
    for root in stream_roots:
        for dn in gate_dn_streams(root, key):
            if any(s in dn.name for s in replay.OWN_SERVER):
                continue
            up = dn.with_name(dn.name.replace("_dn.bin", "_up.bin"))
            first = codec.decode_request(frames(up)[0], key)["id"]
            if first == SDK_LOGIN:
                fresh.append((up, dn))
            elif first == RECONNECT:
                reconnects += 1
            else:
                others += 1
    return fresh, reconnects, others


def diff_part(emitted, captured, key):
    """None when the two frame bodies are equal, else the first part that differs: flag, seq, signature or body."""
    if emitted == captured:
        return None
    if emitted[:1] != captured[:1]:
        return "flag"
    try:
        e, c = codec.decode_request(emitted, key), codec.decode_request(captured, key)
    except codec.CodecError:
        return "body"
    if (e["cliSeq"], e["svrSeq"], e["id"]) != (c["cliSeq"], c["svrSeq"], c["id"]):
        return "seq"
    if e["sign"] != c["sign"]:
        return "signature"
    return "body"


def to_lua(msg):
    """A protobuf message as the plain dict the client's Lua would put in a request table: set fields only."""
    out = {}
    for f, v in msg.ListFields():
        sub = f.message_type is not None
        if sub and f.message_type.GetOptions().map_entry:
            vf = f.message_type.fields_by_name["value"]
            out[f.name] = {k: to_lua(x) if vf.message_type is not None else x for k, x in v.items()}
        elif f.label == f.LABEL_REPEATED:
            out[f.name] = [to_lua(x) if sub else x for x in v]
        else:
            out[f.name] = to_lua(v) if sub else v
    return out


class Req:
    """One captured request: its frame body, `cs.Up` message and "module/action" ID."""

    def __init__(self, body, key, up_cls):
        self.body = body
        self.id = codec.decode_request(body, key)["id"]
        self.pb = codec.open_body(body, key)[2]
        self.msg = up_cls.FromString(self.pb)

    def module_action(self):
        """(module field name, action field name, the action's value as a Lua-ready body)."""
        for f, v in self.msg.ListFields():
            if f.name in ("cliSeq", "svrSeq"):
                continue
            (af, av), = v.ListFields()
            return f.name, af.name, {af.name: to_lua(av) if af.message_type is not None else av}
        raise ValueError("cs.Up with no request")


class Counts:
    def __init__(self):
        self.requests = self.identical = 0          # non-heartbeat requests, byte-identical
        self.heartbeats = self.numbered = 0
        self.tables = self.table_checked = 0        # pinned encodes whose Lua table equalled the captured message
        self.pairs = self.pairs_ok = 0
        self.btrecord = self.btrecord_ok = 0
        self.shares = self.shares_ok = 0           # share_lineup.queryLineup requests (unpinned pass)
        self.ended_early = self.not_sent = self.push_errors = 0
        self.control_skipped = 0                      # control frames the replay skipped instead of delivering (pinned pass)
        self.on_file = self.answered = self.control = 0   # replies on file / delivered to their callback (pinned pass)
        self.uids = self.uids_ok = 0                # login replies on file / whose uid the hosted client reported alike
        self.diffs = []                             # (connection, request index, id, part)

    def add(self, other):
        for k, v in vars(other).items():
            setattr(self, k, getattr(self, k) + v)


def replay_connection(n, up_path, dn_path, rk, sk, cfg, pin_btrecord, counts, hot_pool=None):
    """One connection through a fresh hosted client. pin_btrecord False: the btrecord requests are built by the
    client's own Encode and compared as messages (the other requests stay pinned)."""
    from google.protobuf import message_factory
    from gamelab.client.hosted import HostedRpc
    from gamelab.client.transport import MemoryTransport
    from gamelab.sim import host
    pool = hot_pool or host.pool()
    up_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Up"))
    dn_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Dn"))
    reqs = [Req(b, rk, up_cls) for b in frames(up_path)]
    dn = frames(dn_path)
    now = [0.0]
    t = MemoryTransport()
    rpc = HostedRpc(t, rk, sk, lambda: now[0], pool=hot_pool)
    rpc.configure(cfg)
    connected = []
    t.register(on_connected=lambda: connected.append(1))
    state = {"req": None, "pin": True, "table_ok": 0, "tables": 0}
    orig = rpc._encode

    def encode(name, tbl):
        out = orig(name, tbl)
        if name != "cs.Up" or state["req"] is None:
            return out
        if state["req"].id == HEARTBEAT:   # its `monitor` holds the client's measured round-trip times
            return state["req"].pb
        state["tables"] += 1
        same = up_cls.FromString(out) == state["req"].msg
        state["table_ok"] += same
        if not same and state["pin"]:
            counts.diffs.append((n, state["i"], state["req"].id, "Lua table differs from the captured message"))
        return state["req"].pb if state["pin"] else out
    rpc._lua.globals().PY.encode = rpc._guard("error", encode)

    def svr_seq():
        return rpc._lua.eval("ed.Rpc:GetHelper():GetCurrSvrSeq()") or 0

    def dn_cli_seq(body):
        data = codec.open_body(body, rk)[2]
        return next((v for num, _, v in wire.parse(data) if num == 1), 0)

    # The client's own UI sends a request with `ed.Rpc:SendAsync` (the queue then takes the next request before the
    # reply) or `Send` (it waits). The capture says which: a request sent before the reply to its predecessor carries
    # a smaller svrSeq than that reply. MEASURED lookahead, not a guess at the call site.
    reply_svr = {}
    for body in dn:
        if body[0] & CONTROL:
            continue
        fields = {num: v for num, wt, v in wire.parse(codec.open_body(body, rk)[2]) if wt == 0}
        if 2 in fields and 1 in fields:
            reply_svr.setdefault(fields[1], fields[2])
    async_ = [i + 1 < len(reqs) and reqs[i + 1].id != HEARTBEAT
              and reqs[i + 1].msg.svrSeq < reply_svr.get(r.msg.cliSeq, 0) for i, r in enumerate(reqs)]
    pos = [0]            # next down frame
    login_sent = set()
    outstanding = set()  # cliSeq of the frames the client sent whose reply is not delivered yet

    def deliver_one():
        body = dn[pos[0]]
        pos[0] += 1
        if body[0] & CONTROL:   # the client would close and stop its heartbeats: replay only, the live run has no such path
            if pin_btrecord:
                counts.control_skipped += 1
            return
        outstanding.discard(dn_cli_seq(body))
        rpc.deliver(body)   # a push handler that fails is counted by the client (`push_errors`)

    def new_frames(before, steps):
        """Tick until the client sends. A request that stays queued (the client waits for a reply) gets the next down
        frame after SETTLE quiet ticks, while a reply is outstanding."""
        quiet = 0
        for _ in range(steps):
            now[0] += STEP
            rpc.tick()
            if connected:
                connected.clear()
                rpc.deliver_connected()
            if len(t.sent) > before:
                break
            quiet += 1
            if quiet >= SETTLE and outstanding and pos[0] < len(dn):
                deliver_one()
                quiet = 0
        return t.sent[before:]

    paired = {}
    called = set()       # indexes of the requests whose callback ran
    sent = set()         # indexes of the requests the client sent

    reported = set()     # indexes of the requests a diff already names
    failure_reported = [False]

    def cb(i):
        return lambda *_: called.add(i)

    hosted_uid = []      # the uid the hosted client reported for the login reply (ENV-2)

    def login_cb(i):
        """A login callback with no result (a refused or error reply) is not a delivered reply."""
        def done(r=None, *_):
            if r is not None:
                called.add(i)
                if "uid" in r:
                    hosted_uid.append(r["uid"])
        return done
    for i, req in enumerate(reqs):
        is_hb = req.id == HEARTBEAT
        is_bt = req.id in BTRECORD
        is_share = req.id in SHARE_LIST
        while pos[0] < len(dn) and (svr_seq() != req.msg.svrSeq or outstanding & login_sent
                                          or (req.id == LOGIN and rpc.login_state() != "sdk")):
            deliver_one()   # a login's reply (startCliSeq, the login state) comes before the next request
        if svr_seq() != req.msg.svrSeq:
            counts.ended_early += 1
        state["req"], state["pin"], state["i"] = req, pin_btrecord or not (is_bt or is_share), i
        before = len(t.sent)
        module, action, body = req.module_action()
        if req.id == SDK_LOGIN:
            rpc.sdk_login({k: getattr(req.msg.conn.sdkLogin, k) for k in SDK_FIELDS}, login_cb(i))
        elif req.id == LOGIN:
            if rpc.login_state() != "sdk":   # the down stream ended before the sdkLogin reply
                counts.ended_early += 1
                counts.not_sent += len(reqs) - i
                break
            rpc.game_login(to_lua(req.msg.conn.login), login_cb(i))
        elif not is_hb:
            if async_[i]:
                rpc.send_async(module, body, cb(i))
            else:
                rpc.send(module, body, cb(i))
        out = new_frames(before, HEARTBEAT_STEPS if is_hb else SEND_STEPS)
        state["req"] = None
        if is_hb:
            counts.heartbeats += 1
        elif is_bt and not pin_btrecord:
            counts.btrecord += 1
        elif is_share and not pin_btrecord:
            counts.shares += 1
        else:
            counts.requests += 1
        if not out:
            counts.not_sent += len(reqs) - i
            counts.diffs.append((n, i, req.id, "not sent"))
            reported.add(i)
            break
        sent.add(i)
        emitted = out[0]
        e = codec.decode_request(emitted, rk)
        outstanding.add(e["cliSeq"])
        if req.id in (SDK_LOGIN, LOGIN):
            login_sent.add(e["cliSeq"])
        if is_hb:
            ok = (e["id"], e["cliSeq"], e["svrSeq"]) == (req.id, req.msg.cliSeq, req.msg.svrSeq)
            counts.numbered += ok
            part = None if ok else "seq"
        elif (is_bt or is_share) and not pin_btrecord:
            same = emitted[:1] == req.body[:1] and up_cls.FromString(codec.open_body(emitted, rk)[2]) == req.msg
            if is_share:
                counts.shares_ok += same
            else:
                counts.btrecord_ok += same
            part = None if same else "message"
        else:
            part = diff_part(emitted, req.body, rk)
            counts.identical += part is None
            if req.id in (SDK_LOGIN, LOGIN):
                paired.setdefault(n, []).append(part is None)
        if part:
            counts.diffs.append((n, i, req.id, part))
        if len(out) > 1:
            counts.diffs.append((n, i, req.id, f"{len(out) - 1} extra frame(s) sent"))
    # The frames after the last request: a reply that raised in the client's decode shows here, as no callback.
    replied = set()
    while pos[0] < len(dn):
        body = dn[pos[0]]
        pos[0] += 1
        if body[0] & CONTROL:
            if pin_btrecord:
                counts.control += 1
            continue
        rpc.deliver(body)
        for _ in range(SETTLE):
            now[0] += STEP
            rpc.tick()
    for body in dn[:pos[0]]:
        if body[0] & 0x0e == 0x04 and not body[0] & CONTROL:
            replied.add(dn_cli_seq(body))
    counts.push_errors += rpc.push_errors
    if pin_btrecord:
        on_file = login_reply_uid(dn, rk, dn_cls)
        if on_file is not None:
            counts.uids += 1
            counts.uids_ok += hosted_uid == [on_file]
        for i in range(len(reqs)):
            if reqs[i].id == HEARTBEAT or reqs[i].msg.cliSeq not in replied:
                continue
            counts.on_file += 1
            if i in called:
                counts.answered += 1
            elif i not in sent:
                if i not in reported:   # the stream did not end early: its reply is on file
                    counts.diffs.append((n, i, reqs[i].id, "reply on file, request not sent"))
            else:
                why = f" ({rpc.failure[0]}: {rpc.failure[1]})" if rpc.failure else ""
                failure_reported[0] |= bool(why)
                counts.diffs.append((n, i, reqs[i].id, "reply on file, callback not called" + why))
        if rpc.failure and not failure_reported[0]:   # e.g. a push the decode stand-in raised on
            counts.diffs.append((n, len(reqs), "down frame", f"client failure ({rpc.failure[0]}: {rpc.failure[1]})"))
        counts.tables += state["table_ok"]
        counts.table_checked += state["tables"]
        for ok in paired.values():
            counts.pairs += 1
            counts.pairs_ok += len(ok) == 2 and all(ok)


def check(stream_roots, rk, sk, cfg, out=print, session_roots=(), pool=None):
    """Replay every fresh-login gate connection (the fetch sessions of `session_roots` too, counted on their own
    line); returns the Counts (and prints the report lines). `pool`: the schemas (default `hot_update_pool()`)."""
    from gamelab.client.hosted import stand_ins
    fresh, reconnects, others = connections(stream_roots, rk)
    if not fresh:
        raise Missing("no official fresh-login gate connection in WORK/captures/streams")
    sess_fresh = connections(session_roots, rk)[0] if session_roots else []
    pinned, unpinned, sess = Counts(), Counts(), Counts()
    hot = pool or hot_update_pool()
    for n, (up, dn) in enumerate(fresh, 1):
        replay_connection(n, up, dn, rk, sk, cfg, True, pinned, hot)
        replay_connection(n, up, dn, rk, sk, cfg, False, unpinned, hot)
    for n, (up, dn) in enumerate(sess_fresh, 1):
        replay_connection(n, up, dn, rk, sk, cfg, True, sess, hot)
    c = pinned
    c.btrecord, c.btrecord_ok = unpinned.btrecord, unpinned.btrecord_ok
    c.shares, c.shares_ok = unpinned.shares, unpinned.shares_ok
    c.diffs += [(n, i, f"{rid} (unpinned)", p) for n, i, rid, p in unpinned.diffs]
    for n, i, rid, part in c.diffs:
        out(f"MISMATCH connection {n} request {i} ({rid}): {part}")
    out(f"requests re-emitted by the hosted client, byte-identical: {c.identical} of {c.requests}")
    out(f"heartbeats numbered alike: {c.numbered} of {c.heartbeats}")
    out(f"login pairs rebuilt from the template: {c.pairs_ok} of {c.pairs}")
    out(f"btrecord requests equal as messages: {c.btrecord_ok} of {c.btrecord}")
    out(f"Lua tables equal to the captured message (pinned Encode): {c.tables} of {c.table_checked}")
    out(f"connections: {len(fresh)}")
    out(f"skipped reconnect connections: {reconnects}")
    out(f"skipped connections without a login at the start: {others}")
    out(f"push handlers that failed in game state the headless client has not built: {pinned.push_errors}")
    out(f"down streams that ended early: {pinned.ended_early}")
    if pinned.not_sent:
        out(f"requests not sent: {pinned.not_sent}")
    out(f"control frames after the last request, not delivered: {pinned.control}")
    out(f"control frames skipped by the replay: {pinned.control_skipped}")
    out("stand-ins: " + ", ".join(f"{k} {len(v)}" for k, v in stand_ins().items())
        + "; pinned for this check: lua_pb.encode of cs.Up")
    out(f"replies on file delivered to their callback: {c.answered} of {c.on_file}")
    out(f"login replies whose uid the hosted client reported as the capture's: {c.uids_ok + sess.uids_ok} of "
        f"{c.uids + sess.uids}")
    for n, i, rid, part in sess.diffs:
        out(f"MISMATCH session connection {n} request {i} ({rid}): {part}")
    out(f"fetch sessions: connections {len(sess_fresh)}, requests byte-identical {sess.identical} of {sess.requests}, "
        f"replies on file delivered to their callback: {sess.answered} of {sess.on_file}")
    if sess.not_sent:
        out(f"fetch sessions: requests not sent: {sess.not_sent}")
    out(f"share requests equal as messages: {c.shares_ok} of {c.shares}")   # last line (OPT-47 F1)
    c.session = sess
    return c


PACE_FLOOR = 2.0        # the client's own click lock, ed.lockClick(2, ...) (unit ASSUMED seconds)
MAX_REQUESTS = 600
PER_GROUP = 11          # one list request and at most ten queries (ASSUMED: the list holds at most ten records)
SDK_TEMPLATE = ("appID", "appUID", "pToken", "isDebug", "svrLang")
LOGIN_TEMPLATE = ("appID", "appUID", "lang", "deviceInfo", "cliVersion", "ip", "hostUrl")
FETCHES = "CREATE TABLE IF NOT EXISTS record_fetches (grp, session, svr_ms, listed, queried, live)"
# The account of a session lives beside `record_fetches`, never in it: an older checkout INSERTs 6 positional values
# into that table and would fail on a 7th column.
FETCH_ACCOUNTS = "CREATE TABLE IF NOT EXISTS record_fetch_accounts (session TEXT PRIMARY KEY, uid INTEGER)"
SHARE_FETCHES = "CREATE TABLE IF NOT EXISTS share_fetches (type, id, session, svr_ms, listed, queried, live)"
# The account's own battles (OPT-74): a `records` row of any session whose first player is `uid`.
OWN_RECORDS = ("CREATE TABLE IF NOT EXISTS own_records (record_id TEXT PRIMARY KEY, uid INTEGER, module, arg, session, "
               "svr_ms, expire_ts)")
BOARD_ENTRIES = ("CREATE TABLE IF NOT EXISTS board_entries (board, param, session, rank, points, record_id, svr_ms, "
                 "PRIMARY KEY (board, param, session, rank))")   # no uid column, as `share_lineups`
BOARD_LINES = 20   # ranks a run prints; `board_entries` holds all
SHARE_TYPES = (1, 3, 6)   # enumx.ShareLineupType: DreamBoss 1, MegaBoss 3, BossRace 6 (WORK/protos)
PER_ID_MAX = 20
LOOPBACK = ("127.0.0.1",)   # the client's GetHostData cannot parse "::1:PORT"; "localhost" is not tried


def login_reply_uid(dn_frames, rk, dn_cls):
    """The uid of the first login reply (`Dn_Login.user.uid`) among the down frames of one connection, or None when
    the stream has none (it ended before the reply). Push frames are not login replies."""
    for body in dn_frames:
        if body[0] & CONTROL:
            continue
        try:
            flag, _, data = codec.open_body(body, rk)
            if flag & 0x06 == 0x06:
                continue
            m = dn_cls.FromString(data)
        except Exception:
            continue
        if m.WhichOneof("reply") == "conn" and m.conn.WhichOneof("body") == "login":
            return m.conn.login.user.uid
    return None


def template(roots, rk, pool=None, *, uid):
    """The login template from the newest official Android `sdkLogin`/`login` pair (by the sdk reply's `svrMs`) of the
    capture folders `roots` named `android-*` whose connection's login reply carries `uid` (ENV-2): {"sdk": {...},
    "login": {...}, "svr_ms": int, "uid": int}. A connection whose down stream ends before the login reply is not
    eligible; equal server times keep the first. Raises Missing (naming the account, never the uid) and ValueError
    when `uid` is None (an account is always chosen)."""
    from google.protobuf import message_factory
    from gamelab import accounts as registry
    from gamelab.sim import host
    if uid is None:
        raise ValueError("template needs the account's uid")
    pool = pool or host.pool()
    up_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Up"))
    dn_cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("cs.Dn"))
    best = None
    for root in roots:
        if not Path(root).name.startswith("android-"):
            continue
        for up, dn in connections([Path(root)], rk)[0]:
            reqs = [Req(b, rk, up_cls) for b in frames(up)[:2]]
            replies = frames(dn)
            if len(reqs) < 2 or reqs[1].id != LOGIN or not replies:
                continue
            if login_reply_uid(replies, rk, dn_cls) != uid:
                continue
            svr_ms = next((v for num, wt, v in wire.parse(codec.open_body(replies[0], rk)[2]) if num == 3 and wt == 0), 0)
            if best is None or svr_ms > best[0]:
                best = (svr_ms, reqs)
    if best is None:
        try:
            who = registry.label(registry.load(), uid)
        except registry.AccountError:
            who = "an unregistered account"
        raise Missing(f"an official Android sdkLogin/login pair of {who} in WORK/captures/streams (an android-* folder)")
    sdk, login = best[1][0].msg.conn.sdkLogin, to_lua(best[1][1].msg.conn.login)
    return {"sdk": {k: getattr(sdk, k) for k in SDK_TEMPLATE},
            "login": {k: login[k] for k in LOGIN_TEMPLATE if k in login}, "svr_ms": best[0], "uid": uid}


def stage_groups():
    """{stage: group} from the game's Stage config (`records.stage_map`)."""
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    return {r[0]: g for g, rows in records.stage_map(lua).items() for r in rows}


def make_transport(folder, live, allowed_ids=None, request_key=None):
    """A TcpTransport; `allowed_ids` (a set of "module/action") refuses every other outgoing frame (OPT-42)."""
    from gamelab.client.transport import TcpTransport
    return TcpTransport(folder, live=live, allowed_ids=allowed_ids, request_key=request_key)


def session_folder(base, now=None):
    """A new `fetch-<UTC>` folder under `base`; a name already taken gets `-2`, `-3`, ... (created, so it is reserved)."""
    import datetime
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("fetch-%Y%m%dT%H%M%SZ")
    n = 1
    while True:
        folder = base / (stamp if n == 1 else f"{stamp}-{n}")
        try:
            folder.mkdir(parents=True)
            return folder
        except FileExistsError:
            n += 1


def open_store(sessions=None):
    """The history store with the fetch tables. `sessions`: as for `migrate_uids`."""
    store = records.open_store()
    store.db.execute(FETCHES)
    if "live" not in {r[1] for r in store.db.execute("PRAGMA table_info(record_fetches)")}:
        store.db.execute("ALTER TABLE record_fetches ADD COLUMN live INTEGER DEFAULT 0")   # rows of older runs: not live
    store.db.execute(FETCH_ACCOUNTS)
    store.db.execute(SHARE_FETCHES)
    store.db.execute(OWN_RECORDS)
    store.db.execute(BOARD_ENTRIES)
    store.db.commit()
    migrate_uids(store.db, sessions)
    return store


def migrate_uids(db, base=None):
    """Give each session of `record_fetches` with no row in `record_fetch_accounts` the single uid of its session
    folder (`accounts.folder_uids`: all three kinds of evidence, login or reconnect, continued connection and own battle, not only the frames' own login). It also places the rows an older checkout
    wrote after the last open. A session whose folder is gone, has no evidence or holds two accounts gets no row and
    is fresh for no account. Running it again changes nothing that was settled. `base`: the session folders (default
    WORK/records/sessions)."""
    sessions = [s for s, in db.execute(
        "SELECT DISTINCT f.session FROM record_fetches f LEFT JOIN record_fetch_accounts a ON a.session = f.session "
        "WHERE a.session IS NULL")]
    base = base or work_dir("records") / "sessions"
    todo = [s for s in sessions if (base / s).is_dir()]
    if not todo:
        return
    pool, key = accounts._pool_key()
    for s in todo:
        seen = set(accounts.folder_uids(base / s, pool, key))
        if len(seen) == 1:
            db.execute("INSERT OR IGNORE INTO record_fetch_accounts (session, uid) VALUES (?, ?)", (s, seen.pop()))
    db.commit()


def fresh_groups(db, groups, max_age_hours, now_ms, uid):
    """The groups of `groups` with a live `record_fetches` row of account `uid` whose `svr_ms` is within
    `max_age_hours` of `now_ms`. The list a fetch returns is personal to the asking account (ASSUMED)."""
    if db is None:
        return set()
    cutoff = now_ms - max_age_hours * 3600 * 1000
    return {g for g, in db.execute(
                "SELECT DISTINCT f.grp FROM record_fetches f JOIN record_fetch_accounts a ON a.session = f.session "
                "WHERE f.live = 1 AND f.svr_ms >= ? AND a.uid = ?", (cutoff, uid))
            if g in groups}


def fresh_shares(db, items, max_age_hours, now_ms, uid):
    """The (type, id) items of `items` with a live `share_fetches` row of account `uid` within `max_age_hours`
    (the same rule as `fresh_groups`; the account row is the session's `record_fetch_accounts` one)."""
    if db is None:
        return set()
    cutoff = now_ms - max_age_hours * 3600 * 1000
    return {(t, i) for t, i in db.execute(
                "SELECT DISTINCT f.type, f.id FROM share_fetches f JOIN record_fetch_accounts a ON a.session = f.session "
                "WHERE f.live = 1 AND f.svr_ms >= ? AND a.uid = ?", (cutoff, uid))
            if (t, i) in items}


def plan_numbers(groups, fresh, pace, per=PER_GROUP):
    """(items to fetch, request upper bound, seconds): `per` requests an item (a list and at most `per - 1` queries)
    plus the two logins; nothing to fetch costs nothing."""
    todo = [g for g in groups if g not in fresh]
    bound = len(todo) * per + 2 if todo else 0
    return len(todo), bound, bound * pace


def parse_share(text):
    """(type, id) of a `--share TYPE:ID`; ValueError names what is wrong (never the value). Both are whole numbers
    from 1, the type one of SHARE_TYPES (an enum, so no range of its own) and the id a uint32 (READ IN CODE
    WORK/protos cs_share_lineup_share_lineup.proto, `Up_QueryLineup`: `ShareLineupType type = 1; uint32 id = 2`)."""
    t, sep, i = text.partition(":")
    if not sep:
        raise ValueError("--share needs TYPE:ID")
    if not t.isascii() or not t.isdigit() or not i.isascii() or not i.isdigit():
        raise ValueError("--share TYPE and ID are whole numbers")
    t, i = int(t), int(i)
    if t not in SHARE_TYPES:
        raise ValueError(f"--share TYPE is one of {', '.join(map(str, SHARE_TYPES))}")
    if not 1 <= i < 2 ** 32:
        raise ValueError("--share ID is 1 to 4294967295 (Up_QueryLineup.id is uint32)")
    return t, i


def group_failures(groups):
    """{group: why not} for the `--group` ids the client's records button would not show, read from the game's config
    as the client reads it: `BattleGroup.IsBtCheckEnabled` and `BattleMode.IsRecordRecommend` of the group's
    `BattleGroup.Mode` (READ IN CODE hu_game_module5.lua 29290-29316, hu_game_module1.lua 33598-33606). A group that
    passes is not in the result."""
    from gamelab.sim import host
    lua = host.new_runtime()
    host.load(lua)
    look = lua.eval("""function(g)
      for _, t in ipairs{'BattleMode', 'BattleGroup'} do pcall(function() ed.ConfigMgr:LoadConfigFile(t) end) end
      local m = ed.lookupBattleConfig('BattleGroup', 'Mode', g)
      local check = ed.lookupBattleConfig('BattleGroup', 'IsBtCheckEnabled', g)
      local rec = m and ed.lookupDataTable('BattleMode', 'IsRecordRecommend', m)
      return m, check and true or false, rec and true or false
    end""")
    bad = {}
    for g in groups:
        mode, check, rec = look(g)
        if mode is None:
            bad[g] = "is not in the config"
        elif not check:
            bad[g] = "has BattleGroup.IsBtCheckEnabled false"
        elif not rec:
            bad[g] = f"is of mode {int(mode)}, whose BattleMode.IsRecordRecommend is false"
    return bad


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="replay captured gate connections through the hosted client (no socket)")
    for name, h in (("plan", "print what a run would do (no network)"), ("run", "fetch the records")):
        p = sub.add_parser(name, help=h)
        p.add_argument("stages", nargs="*", type=int, help="Stage IDs")
        p.add_argument("--group", type=int, action="append", default=[], metavar="G",
                       help="a battle group ID (repeatable), beside the stages; its mode must have records")
        p.add_argument("--share", action="append", default=[], metavar="TYPE:ID",
                       help="a shared-lineup list, type 1, 3 or 6 (repeatable); not with stages or groups")
        p.add_argument("--own", nargs="*", default=None, metavar="MODULE", choices=tuple(own.BY_MODULE),
                       help=f"the account's own recorded battles: of {', '.join(own.DEFAULT)}, or of the "
                            f"modules named, which may also be {', '.join(own.ON_REQUEST)}")
        p.add_argument("--board", choices=tuple(board.BOARDS), help="a leaderboard, the teams its players shared and their "
                       "records; alone or in one login with --own")
        p.add_argument("--top", type=int, default=50, metavar="N", help=f"with --board: ranks read, 1-{board.TOP_MAX}")
        p.add_argument("--per-id", type=int, default=10, metavar="N",
                       help=f"records queried per --share item, 0-{PER_ID_MAX} (default 10; a stage or group run "
                            "always queries up to 10)")
        p.add_argument("--max-age", type=float, default=24.0, help="skip groups fetched within this many hours")
        p.add_argument("--pace", type=float, default=PACE_FLOOR, help=f"seconds between requests (at least {PACE_FLOOR:g})")
        p.add_argument("--max-requests", type=int, default=MAX_REQUESTS, help="request budget, logins included; heartbeats are not counted")
        if name == "run":
            p.add_argument("--to", help="a server on this machine, 127.0.0.1:PORT")
            p.add_argument("--live", action="store_true", help="the official server (the maintainer's decision)")
        accounts.add_argument(p)
    return ap


def validate(ap, args):
    """Argument errors exit 2 before any file or socket is touched; returns the (host, port) of --to or None."""
    if args.cmd == "check":
        return None
    if args.own is not None or args.board:
        if args.stages or args.group or args.share:
            ap.error("--own and --board do not go with stages, --group or --share")
        args.own = [] if args.own is None else list(dict.fromkeys(args.own)) or list(own.DEFAULT)
        if not 1 <= args.top <= board.TOP_MAX:
            ap.error(f"--top is 1 to {board.TOP_MAX}")
    elif not (args.stages or args.group or args.share):
        ap.error("no stage, group or share given")
    if args.share and (args.stages or args.group):
        ap.error("--share does not go with stages or --group: a run is records or shares")
    if not 0 <= args.per_id <= PER_ID_MAX:
        ap.error(f"--per-id is 0 to {PER_ID_MAX}")
    try:
        args.shares = list(dict.fromkeys(parse_share(t) for t in args.share))
    except ValueError as e:
        ap.error(str(e))
    if not math.isfinite(args.pace) or args.pace < PACE_FLOOR:
        ap.error(f"--pace must be at least {PACE_FLOOR:g} seconds")
    if args.max_requests < 1:
        ap.error("--max-requests must be 1 or more")
    if not math.isfinite(args.max_age) or args.max_age < 0:
        ap.error("--max-age must not be negative")
    if args.cmd == "plan":
        return None
    if args.live and args.to:
        ap.error("--live and --to exclude each other")
    if not args.live and not args.to:
        ap.error("give --to 127.0.0.1:PORT or --live")
    if args.live:
        return None
    host_, _, port = args.to.rpartition(":")
    if host_ not in LOOPBACK:
        ap.error("--to takes only 127.0.0.1:PORT; use --live for the official server")
    if not port.isdigit() or not 0 < int(port) < 65536:
        ap.error("--to needs a port: 127.0.0.1:PORT")
    return host_, int(port)


def inputs(need_keys):
    """(request key, sign key, Game.json config, capture stream folders); raises Missing naming everything absent."""
    from gamelab.sim import host
    missing, rk, sk, cfg = [], None, None, None
    if need_keys:
        rk, sk = codec.request_key(), codec.sign_key()
        missing += [f"WORK/keys/{n}" for n, v in (("request.key", rk), ("sign.key", sk)) if v is None]
    if not host.available():
        missing.append("WORK/igame (tools.decode_pkg)")
    else:
        game = host.igame_dir() / "jsone" / "Game.json"
        if game.is_file():
            cfg = json.loads(game.read_text(encoding="utf-8"))
        else:
            missing.append("WORK/igame/jsone/Game.json")
    root = work_dir("captures") / "streams"
    roots = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    if need_keys and not roots:
        missing.append("WORK/captures/streams (tools.pcap_streams output)")
    if missing:
        raise Missing("; ".join(missing))
    return rk, sk, cfg, roots


def first_gate(cfg, rk, sk, pool):
    """"host:port" of the gate the client's own `GetHostData` picks from Game.json (live runs)."""
    from gamelab.client.hosted import HostedRpc
    from gamelab.client.transport import MemoryTransport
    rpc = HostedRpc(MemoryTransport(), rk, sk, time.monotonic, pool=pool)
    rpc.configure(cfg)
    h, p = rpc.host_data()
    return f"{h}:{p}"


def run(args, rk, sk, cfg, roots, groups, out=print, *, uid, pool=None, base=None):
    """The `run` command after the arguments and the inputs are checked; returns the exit code. `uid` is the account
    (`--acct`): its template, its fetch rows and, with `--live`, the uid the login reply must carry. A caller that
    has chosen the hot-update pack gives its schemas (`pool`) and the folder for the session, which is in the main work
    folder (`base`)."""
    from gamelab.sim import host
    share = bool(getattr(args, "shares", None))   # `groups` then holds the (type, id) items
    try:
        tpl = template(roots, rk, pool or hot_update_pool(), uid=uid)
    except Missing as e:
        print(f"cannot run, missing: {e}", file=sys.stderr)
        return 1
    try:
        store = open_store(base)
    except Exception as e:  # InsideRepoError and a store that will not open: say so, change nothing
        print(f"cannot open the store: {e}", file=sys.stderr)
        return 1
    with store:
        db = store.db
        now_ms = int(time.time() * 1000)
        fresh = (fresh_shares if share else fresh_groups)(db, set(groups), args.max_age, now_ms, uid)
        todo = [g for g in groups if g not in fresh]
        known = {r for r, in db.execute("SELECT record_id FROM records")}
        out(f"{'items' if share else 'groups'}: {len(groups)}, fetched within {args.max_age:g} h: {len(fresh)}, to fetch: {len(todo)}")
        if not todo:
            return 0
        pool = pool or hot_update_pool()
        if args.live:
            cfg = {**cfg, "host": {**cfg["host"], "gate": [first_gate(cfg, rk, sk, pool)], "aoi": []}}
        else:
            cfg = {**cfg, "host": {**cfg["host"], "gate": [args.to], "aoi": []}}
        base = base or work_dir("records") / "sessions"
        folder = session_folder(base)
        if share:
            transport = make_transport(folder, args.live, SHARE_WIRE_IDS, rk)
            session = ShareSession(transport, rk, sk, cfg, tpl, todo, per_id=args.per_id, known_ids=known, pool=pool,
                                   pace=args.pace, max_requests=args.max_requests, expect_uid=uid if args.live else None)
        else:
            transport = make_transport(folder, args.live, RECORDS_WIRE_IDS, rk)
            session = RecordsSession(transport, rk, sk, cfg, tpl, todo, known, pool=pool, pace=args.pace,
                                     max_requests=args.max_requests, expect_uid=uid if args.live else None)
        outcome = session.run()
        code = outcome.code
        rows_ok = False
        if any(folder.iterdir()):
            try:
                h = records.harvest(store, [folder], host.pool(), rk)
            except Exception as e:
                out(f"harvest failed ({type(e).__name__}): no fetch rows written")
                code = code or 1
            else:
                out(f"stored: records {h['records_new']} new, lineups {h['lineups_new']} new, conflicts "
                    f"{h['records_conflicts'] + h['lineups_conflicts']}"
                    + (f", shares {h['share_new']} new, unpaired {h['share_unpaired']}" if share else ""))
                if h["not_gate"] or h["bad_streams"]:
                    out(f"harvest dropped the stream (not gate {h['not_gate']}, bad {h['bad_streams']}): no fetch rows written")
                    code = code or 1
                elif share and (h["share_unpaired"] or h["share_other_action"]):
                    out(f"a share list reply did not pair with its request (unpaired {h['share_unpaired']}, other action "
                        f"{h['share_other_action']}): no fetch rows written")
                    code = code or 1
                else:
                    rows_ok = True
        else:
            folder.rmdir()
        if share and outcome.failed:
            out(f"items failed (the list reply had no share_lineup body): {outcome.failed}")
            code = code or 1
        if rows_ok:
            for g in outcome.groups:
                if share:
                    db.execute("INSERT INTO share_fetches (type, id, session, svr_ms, listed, queried, live) "
                               "VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (*g["grp"], folder.name, g["svr_ms"], g["listed"], g["queried"], int(args.live)))
                else:
                    db.execute("INSERT INTO record_fetches VALUES (?, ?, ?, ?, ?, ?)",
                               (g["grp"], folder.name, g["svr_ms"], g["listed"], g["queried"], int(args.live)))
            db.execute("INSERT OR REPLACE INTO record_fetch_accounts (session, uid) VALUES (?, ?)", (folder.name, uid))
            db.commit()
        out(f"requests sent: {outcome.requests} of {args.max_requests}; {'items' if share else 'groups'} finished: {len(outcome.groups)} of "
            f"{len(todo)}; records queried: {outcome.queried}; already stored: {outcome.skipped_stored}")
        if outcome.gone:   # in the last line too: a run with gaps must not read as a complete one
            name = lambda g: f"share {g[0]}:{g[1]}" if share else f"group {g}"  # noqa: E731
            out(f"gone from the server, not stored: {outcome.gone} listed records ("
                + ", ".join(f"{name(g)}: {n}" for g, n in outcome.gone_in.items()) + ")")
        out("stopped: " + (f"{outcome.stop} ({outcome.detail})" if outcome.stop and outcome.detail
                           else outcome.stop or "no, finished") + (f"; {outcome.gone} gone" if outcome.gone else ""))
        return code


# ---- the account's own battles (OPT-74)

def own_targets(modules, gates_of, mega_window, rush_params, clock=time.time):
    """`targets(login, bosses)` of an `own.OwnSession`: the panels of `modules` that are open for the account, in the
    order of `own.ROWS`. `mega_window(schedule entries, boss)` gives (schedule id, start, end) or None
    (`tools.primal.boss_window`), `rush_params` {schedule id: ParamID} of the BossRush schedules."""
    from tools import info, primal

    def targets(login, bosses):
        gates, now, out = gates_of(login), clock(), []
        entries = {s.id: (s.openTs, s.closeTs) for s in login.user.schedules}

        def running(boss):
            w = mega_window(entries, boss)
            return w is not None and w[1] <= now < w[2]
        for m, row in own.BY_MODULE.items():
            if m not in modules or not set(row.gate) <= gates:
                continue
            if m == "megaBoss":
                alive = [b for b, state in bosses or () if primal.STATES.get(state) == "alive"]
                args = alive + [b for b, state in bosses or () if state == primal.STATE_DEAD and running(b)]
            elif m == "bossRush":   # one schedule of the type runs at a time; the client takes the first it finds
                args = [rush_params[s.id] for s in login.user.schedules
                        if s.id in rush_params and info.judge(s, now) == info.OPEN][:1]
            else:
                args = [{}]
            out += [own.Target(m, {"openPanel": a}) for a in args]
        return out
    return targets


def pack_targets(pack, modules):
    """`own_targets` with the gates and the `Schedule` table of `pack` (`tools.snapshot.Pack`)."""
    from tools import info, primal, snapshot
    lua = pack.probe.lua
    schedules = primal.read_config(lua)["schedules"]
    types = info.schedule_types(lua, pack.pool)
    param = lua.eval("function(id) return ed.lookupDataTable('Schedule', 'ParamID', id) end")
    return own_targets(modules, snapshot.gate_reader(pack), lambda entries, boss: primal.boss_window(schedules, entries, boss),
                       {i: int(param(i)) for i, t in types.items() if t == "BossRush"})


def hunt_target(rows, weeks, shares, limit_of, clock=time.time):
    """`target(login)` of the Dream Hunt board: the running week and its `BossRaceShare` key from the login's own schedules,
    as `tools.modes fetch --share dream-hunt` finds them (`rows`, `weeks`: `read_hunt_config`, `shares`: `read_share_config`);
    `limit_of(span)`: `hunt_time_limit`."""
    from tools import modes

    def target(login):
        try:
            _, span, week, group, _ = modes.hunt_battle(rows, weeks, modes.hunt_entries(login.user), clock())
            return board.BoardTarget("dream-hunt", [week], modes.hunt_share_id(shares, group), login.user.uid,
                                     limit_of(span))
        except ValueError as e:   # no open hunt, no list for its battle, a week buff the tool does not know
            print(f"dream-hunt: no board to ask for: {e}")
            return None
    return target


def board_targets(pack, name, first):
    """`first`'s targets (`own_targets`), then the board `name` when its mode is open for the account."""
    from tools import modes, snapshot
    lua = pack.probe.lua
    find = {"dream-hunt": lambda: hunt_target(*modes.read_hunt_config(lua), modes.read_share_config(lua),
                                             lambda span: modes.hunt_time_limit(lua, span))}[name]()
    gates_of = snapshot.gate_reader(pack)

    def targets(login, bosses):
        t = find(login) if board.BOARDS[name].gate in gates_of(login) else None
        return first(login, bosses) + ([t] if t else [])
    return targets


def store_boards(db, boards, session):
    """Write the entries of `BoardSession.out.board`; a second write of the same session changes nothing."""
    for name, b in boards.items():
        db.executemany("INSERT OR IGNORE INTO board_entries VALUES (?, ?, ?, ?, ?, ?, ?)",
                       [(name, json.dumps(b["params"]), session, e["rank"], json.dumps(e["points"]), e["bt"], b["svr_ms"])
                        for e in b["entries"]])
    db.commit()


def mark_own(db, listed, uid, session, record_cls):
    """Write an `own_records` row for each entry of `listed` (`own.OwnSession`) that is stored and whose first player is
    `uid`; (own, of another player, not stored). A row that is there stays."""
    n = [0, 0, 0]
    for e in listed:
        row = db.execute("SELECT b.data FROM records r JOIN blobs b ON b.sha256 = r.blob WHERE r.record_id = ?",
                         (e["id"],)).fetchone()
        if row is None:
            n[2] += 1
            continue
        players = getattr(record_cls.FromString(row[0]).data, "self").players
        if not players or players[0].uid != uid:
            n[1] += 1
            continue
        n[0] += 1
        db.execute("INSERT OR IGNORE INTO own_records VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (e["id"], uid, e["module"], e["arg"], session, e["svr_ms"], e["expire_ts"]))
    db.commit()
    return tuple(n)


def run_own(args, rk, sk, cfg, roots, pool, targets, base, out=print, *, uid):
    """`run --own` and `--board` after the arguments, the inputs and the pack are checked; returns the exit code."""
    from google.protobuf import message_factory
    try:
        tpl = template(roots, rk, pool, uid=uid)
    except Missing as e:
        print(f"cannot run, missing: {e}", file=sys.stderr)
        return 1
    try:
        store = open_store(base)
    except Exception as e:  # as in `run`: say so, change nothing
        print(f"cannot open the store: {type(e).__name__}", file=sys.stderr)   # its text can hold a local path
        return 1
    with store:
        db = store.db
        known = {r for r, in db.execute("SELECT record_id FROM records")}
        gate = first_gate(cfg, rk, sk, pool) if args.live else args.to
        cfg = {**cfg, "host": {**cfg["host"], "gate": [gate], "aoi": []}}
        folder = session_folder(base)
        kw = {"pool": pool, "pace": args.pace, "max_requests": args.max_requests, "expect_uid": uid if args.live else None}
        ids = own.wire_ids(args.own) | (board.WIRE_IDS if args.board else frozenset())
        transport = make_transport(folder, args.live, ids, rk)
        session = (board.BoardSession(transport, rk, sk, cfg, tpl, targets, known, top=args.top, **kw) if args.board else
                   own.OwnSession(transport, rk, sk, cfg, tpl, targets, known, **kw))
        o = session.run()
        code, marked = o.code, (0, 0, 0)
        if any(folder.iterdir()):
            try:
                h = records.harvest(store, [folder], pool, rk)
            except Exception as e:
                out(f"harvest failed ({type(e).__name__}): no record is marked as own")
                code = code or 1
            else:
                out(f"stored: records {h['records_new']} new, conflicts {h['records_conflicts']}")
                if h["not_gate"] or h["bad_streams"]:
                    out(f"harvest dropped the stream (not gate {h['not_gate']}, bad {h['bad_streams']})")
                    code = code or 1
                cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtRecord"))
                marked = mark_own(db, o.listed, uid, folder.name, cls)
                if args.board:
                    store_boards(db, o.board, folder.name)
        else:
            folder.rmdir()
        for g in o.groups:
            out(f"{g['grp']}: battles listed {g['listed']}, fetched {g['queried']}")
        if "megaBoss" in args.own and o.bosses is None and o.requests > 1:
            out("megaBoss: the login brought no boss list")
        for name, b in (o.board if args.board else {}).items():
            out(f"{name} {b['params']}: {len(b['entries'])} ranks read of {b['cnt']}, "
                f"{sum(e['bt'] is not None for e in b['entries'])} players shared a team (list {b['share_id']})")
            for e in b["entries"][:BOARD_LINES]:
                kills, rest = (e["points"] + [0, 0])[:2]
                out(f"  {e['rank']}: {kills} kills, {max(0, b['limit'] - rest) / 1000:.1f} s"
                    + ("" if e["bt"] is None else ", team shared" if e["same"] else
                       f", another battle shared: {e['seen'][0]} kills, {max(0, b['limit'] - e['seen'][1]) / 1000:.1f} s"))
        # a board is reached when it was read, and refused under the wire module's name
        reached = {g["grp"] for g in o.groups} | set(o.refused_panels) | (set(o.board) if args.board else set())
        silent = [m for m in [*args.own, *([args.board] if args.board and "rank" not in o.refused_panels else [])]
                  if m not in reached]
        if o.refused_panels:
            out(f"refused panels: {', '.join(o.refused_panels)}")
        if silent:
            out(f"not open, or not reached: {', '.join(silent)}")
        out(f"requests sent: {o.requests} of {args.max_requests}; records fetched {o.queried}, already stored "
            f"{o.skipped_stored}, expired {o.expired}, not found {o.gone}"
            + (f", refused {sum(o.refused.values())} (codes {', '.join(map(str, sorted(o.refused)))})" if o.refused else ""))
        out(f"own battles in the store: {marked[0]} of {len(o.listed)} listed; of another player {marked[1]}, not stored "
            f"{marked[2]}")
        out("stopped: " + (f"{o.stop} ({o.detail})" if o.stop and o.detail else o.stop or "no, finished"))
        return code


def own_command(args, name, uid):
    """`plan|run --own`: the inputs lie in the main work folder, so they are read before the hot-update pack is chosen."""
    from gamelab.paths import InsideRepoError
    from tools import mode_smoke, snapshot
    try:
        rk, sk, cfg, roots = inputs(need_keys=args.cmd == "run")
        base = work_dir("records") / "sessions"
        mode_smoke.use_hotupdate_pack()
        pack = snapshot.open_pack()
    except Missing as e:
        print(f"cannot {args.cmd}, missing: {e}", file=sys.stderr)
        return 1
    except (InsideRepoError, snapshot.PackError) as e:
        print(f"cannot {args.cmd}: {e}", file=sys.stderr)
        return 1
    print(f"pack {pack.number}")
    bad = own.problems(pack.pool, pack.probe, args.own) + (board.problems(pack.pool, pack.probe) if args.board else [])
    for p in bad:
        print(f"{p.kind}: {'.'.join(p.key)}: {p.why}", file=sys.stderr)
    if bad:
        return 1
    if args.cmd == "plan":
        lists = 2 + math.ceil(args.top / board.PER_QUERY) if args.board else 0
        left = max(0, args.max_requests - 2 - len(args.own) - lists)
        if args.own:
            print(f"panels: {len(args.own)} at most ({', '.join(args.own)}), as the login says what is open")
        if args.board:
            print(f"board: {args.board}, ranks 1-{args.top}: at most {lists} requests before the records")
        print(f"requests: 2 logins, the open panels, one per battle not stored yet (up to {left}); budget {args.max_requests}, "
              f"at {args.pace:g} s per request at most {args.max_requests * args.pace / 60:.1f} min")
        return 0
    targets = pack_targets(pack, args.own)
    if args.board:
        targets = board_targets(pack, args.board, targets)
    return accounts.guarded(args.live, name, lambda: run_own(args, rk, sk, cfg, roots, pack.pool, targets, base, uid=uid))


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    validate(ap, args)
    if args.cmd == "check":
        return check_command()
    name, uid = accounts.resolve(ap, args.acct)
    if args.own is not None:
        return own_command(args, name, uid)
    try:
        rk, sk, cfg, roots = inputs(need_keys=args.cmd == "run")
        smap = stage_groups() if args.stages else {}
    except Missing as e:
        print(f"cannot {args.cmd}, missing: {e}", file=sys.stderr)
        return 1
    unknown = sorted({s for s in args.stages if s not in smap})
    if unknown:
        print(f"unknown stage(s): {', '.join(map(str, unknown))}", file=sys.stderr)
        return 2
    bad = group_failures(list(dict.fromkeys(args.group))) if args.group else {}
    if bad:
        for g, why in bad.items():
            print(f"--group {g} {why}", file=sys.stderr)
        return 2
    share = bool(args.shares)
    # stage groups first, then --group ones, each once
    groups = args.shares if share else list(dict.fromkeys([smap[s] for s in args.stages] + args.group))
    if args.cmd == "plan":
        db = open_store().db if records._store_exists() else None
        fresh = (fresh_shares if share else fresh_groups)(db, set(groups), args.max_age, int(time.time() * 1000), uid)
        todo, bound, secs = plan_numbers(groups, fresh, args.pace, 1 + args.per_id if share else PER_GROUP)
        print(f"items: {len(groups)}, fetched within {args.max_age:g} h: {len(fresh)}, to fetch: {todo}" if share else
              f"stages: {len(set(args.stages))}, groups: {len(groups)}, fetched within {args.max_age:g} h: {len(fresh)}, "
              f"to fetch: {todo}")
        print(f"request upper bound: {bound} (budget {args.max_requests}, {'within' if bound <= args.max_requests else 'OVER'}"
              f"); at {args.pace:g} s per request: {secs:.0f} s ({secs / 60:.1f} min)")
        return 0
    return accounts.guarded(args.live, name, lambda: run(args, rk, sk, cfg, roots, groups, uid=uid))


def session_roots():
    """The fetch session folders: WORK/records/sessions, WORK/modes/state, the arena sessions and the live ones of
    `tools.snapshot`, in that order; a missing base is skipped."""
    from tools import arena
    bases = [work_dir("records") / "sessions", work_dir("modes") / "state", arena.sessions_dir(),
             work_dir("snapshot") / "streams"]
    return [p for b in bases if b.is_dir() for p in sorted(b.iterdir()) if p.is_dir()]


def check_command():
    missing = []
    rk, sk = codec.request_key(), codec.sign_key()
    for name, v in (("request.key", rk), ("sign.key", sk)):
        if v is None:
            missing.append(f"WORK/keys/{name}")
    root = work_dir("captures") / "streams"
    roots = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    if not roots:
        missing.append("WORK/captures/streams (tools.pcap_streams output)")
    from gamelab.sim import host
    if not host.available():
        missing.append("WORK/igame (tools.decode_pkg)")
    cfg = None
    if host.available():
        game = host.igame_dir() / "jsone" / "Game.json"
        if game.is_file():
            cfg = json.loads(game.read_text(encoding="utf-8"))
        else:
            missing.append("WORK/igame/jsone/Game.json")
    if missing:
        print("cannot check, missing: " + "; ".join(missing), file=sys.stderr)
        return 1
    try:
        c = check(roots, rk, sk, cfg, session_roots=session_roots())
    except Missing as e:
        print(f"cannot check, missing: {e}", file=sys.stderr)
        return 1
    return 0 if not (c.diffs or c.session.diffs) else 1


if __name__ == "__main__":
    sys.exit(main())
