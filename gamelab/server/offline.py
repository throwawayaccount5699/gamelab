"""The offline server: accepts connections, splits frames, dispatches to handlers, logs unknown messages.

Offline by design (AGENTS.md, hard rules): it binds to loopback unless `--lan` is given (to reach it from a phone
on the same network), and it never connects anywhere itself. It does not forward to, or impersonate a connection
to, the official servers.

    python -m gamelab.server.offline --port <port>

Frames are `len:u32be` + body (docs/protocol/transport.md); gamelab.server.codec opens the body (flag byte, AES with
the key from WORK/keys/request.key, signature, zlib, `cs.Up`) and handlers are looked up by the catalog ID
"module/action" (docs/protocol/messages.md). Unknown messages are logged with a schema-less decode (gamelab.wire) so the catalog can grow from real sessions.
The log goes to server-logs/ in the work folder (or --log-dir); it quotes game traffic, so it is never committed.
"""
import argparse
import asyncio
import ipaddress
import itertools
import os
import time

from gamelab import wire
from gamelab.framing import FrameError, Framing
from gamelab.server import aoi, codec, replay, startup
from gamelab.paths import ensure_outside_repo, work_dir
from gamelab.server import handlers  # noqa: F401  (registers handlers)
from gamelab.server.registry import FALLBACKS, HANDLERS, Refuse
from gamelab.server.replies import reply_ids

HTTP_HEAD_TIMEOUT = 10  # seconds for a whole HTTP request head to arrive; an unfinished one is closed
FRAMING = "len:u32be"  # transport.md, READ IN CODE
# Replies the client checks the signature of: requests in `signProto` (LD-10, READ IN CODE; game_base 13690-13720).
# The handler sets `session.sign_token` to the token the client will check with. `land_battle` is also in
# signProto but has no handler yet.
SIGNED_REPLIES = {"11/1", "11/12", "11/10"}  # conn.sdkLogin, conn.login, conn.reconnect
# Replies sent with svrSeq 0 that do not advance the server's counter. MEASURED (1 capture): sdkLogin and login
# replies carry no svrSeq, and the first frame after login takes 1; the reconnect reply takes the next number.
UNSEQUENCED_REPLIES = {"11/1", "11/12"}
_session_ids = itertools.count(1)


class Session:
    def __init__(self, store):
        self.id = next(_session_ids)
        self.state = {}
        self.store = store
        self.svr_seq = 0  # one per message the server sends after login (Up_Reconnect.svrSeq resumes from it)
        self.sign_token = None  # set by a SIGNED_REPLIES handler: the token the client signs that reply with
        self.kind = None  # "gate" or "aoi", from the first frame (gamelab.server.aoi)


class OfflineServer:
    def __init__(self, key=None, log_path=None, sign_key=None, replies=None, refuse_unhandled=False, replayed=None,
                 startup=None, http_timeout=HTTP_HEAD_TIMEOUT):
        self.http_timeout = http_timeout
        self.key = key
        self.startup = startup  # (request path, file bytes) of the startup file, or None (gamelab.server.startup)
        self.replayed = replayed or {}  # request ID -> (reply ID, payload) from own captures (gamelab.server.replay)
        self.refuse_unhandled = refuse_unhandled  # answer unknown requests with errorx UnknownRequest
        self.sign_key = sign_key
        self.replies = replies or {}  # request ID -> reply ID where they differ (gamelab.server.replies)
        self.log_path = log_path
        self.store = {}

    def _log(self, line):
        print(line)
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")

    def _describe(self, body):
        try:
            return wire.format_raw(wire.decode_raw(body), indent=2) or "    (empty)"
        except wire.WireError as e:
            return f"    not protobuf ({e}): {body[:64].hex()}"

    async def handle(self, reader, writer):
        framing = Framing(FRAMING)
        session = Session(self.store)
        peer = writer.get_extra_info("peername")
        self._log(f"[{time.strftime('%H:%M:%S')}] session {session.id} connected from {peer}")
        try:
            first = True
            while data := await reader.read(65536):
                if first:
                    first = False
                    if startup.is_http(data):  # the client's startup-file GET lands on this port too
                        await self._http(reader, writer, session, data)
                        break
                try:
                    frames = framing.feed(data)
                except FrameError as e:
                    self._log(f"session {session.id}: {e}; first bytes {data[:32].hex()}")
                    break
                for _, body in frames:
                    try:
                        if session.kind != "gate" and self._aoi_frame(writer, framing, session, body):
                            continue
                    except Exception as e:  # noqa: BLE001  one bad frame must not end the session
                        self._log(f"session {session.id}: world-map frame failed: {e!r}; first bytes "
                                  f"{body[:32].hex()}")
                        continue
                    session.kind = "gate"
                    try:
                        req = codec.decode_request(body, self.key)
                    except codec.CodecError as e:
                        self._log(f"session {session.id}: undecodable gate frame: {e}; first bytes {body[:32].hex()}")
                        continue
                    fn = HANDLERS.get(req["id"])
                    if (fn is None or req["id"] in FALLBACKS) and req["id"] in self.replayed:
                        reply_id, payload = self.replayed[req["id"]]
                        session.svr_seq += 1
                        self._log(f"session {session.id}: {req['id']} answered from a capture")
                        writer.write(framing.encode(codec.encode_reply(
                            reply_id, payload, req["cliSeq"], session.svr_seq, int(time.time() * 1000))))
                        continue
                    if fn is None:
                        p = req["payload"]
                        what = f"value {p}" if isinstance(p, int) else f"({len(p)} bytes)\n{self._describe(p)}"
                        self._log(f"session {session.id}: UNHANDLED {req['id']} cliSeq {req['cliSeq']} {what}")
                        if self.refuse_unhandled and "/" in req["id"]:
                            self._refuse(writer, framing, session, req, codec.UNKNOWN_REQUEST, "offline: not handled")
                        continue
                    try:
                        payload = fn(session, req)
                    except Refuse as r:
                        self._log(f"session {session.id}: {req['id']} refused: {r}")
                        self._refuse(writer, framing, session, req, r.code, r.msg)
                        continue
                    except Exception as e:  # noqa: BLE001  a handler bug must not end the session unlogged
                        self._log(f"session {session.id}: {req['id']} handler failed: {e!r}")
                        continue
                    if payload is None:
                        self._log(f"session {session.id}: {req['id']} handler returned no reply")
                        continue
                    if req["id"] in UNSEQUENCED_REPLIES:
                        svr_seq = 0
                    else:
                        session.svr_seq += 1
                        svr_seq = session.svr_seq
                    token = None
                    unsigned = False
                    if req["id"] in SIGNED_REPLIES:
                        if self.sign_key is None or session.sign_token is None:
                            unsigned = True
                            self._log(f"session {session.id}: {req['id']} reply sent unsigned (no WORK/keys/"
                                      "sign.key or no token); the client will refuse it (LD-10)")
                        else:
                            token = session.sign_token
                    writer.write(framing.encode(codec.encode_reply(
                        self.replies.get(req["id"], req["id"]), payload, req["cliSeq"], svr_seq, int(time.time() * 1000), token, self.sign_key)))
                    if not unsigned:  # an unsigned reply is sent but the client refuses it: not an answer
                        self._log(f"session {session.id}: {req['id']} answered by a handler")
                await writer.drain()
        finally:
            self._log(f"session {session.id} closed")
            writer.close()

    async def _http(self, reader, writer, session, buf):
        """One plain-HTTP request: read the head (within `http_timeout` s in all), answer once, close. With no
        startup file, close with no bytes."""
        deadline = asyncio.get_running_loop().time() + self.http_timeout
        try:
            while (head := startup.parse_head(buf)) is None:
                left = deadline - asyncio.get_running_loop().time()
                try:
                    if left <= 0:
                        raise asyncio.TimeoutError
                    more = await asyncio.wait_for(reader.read(65536), left)
                except asyncio.TimeoutError:
                    self._log(f"session {session.id}: http head not finished within {self.http_timeout} s -> closed")
                    return
                if not more:
                    self._log(f"session {session.id}: http head incomplete -> closed")
                    return
                buf += more
        except ValueError as e:
            self._log(f"session {session.id}: http {e} -> closed")
            return
        method, target = head
        if self.startup is None:
            self._log(f"session {session.id}: http {method} {target} -> closed (no startup file)")
            return
        status, out = startup.respond(method, target, *self.startup)
        try:
            writer.write(out)
            await writer.drain()
        except (ConnectionError, OSError) as e:
            self._log(f"session {session.id}: http {method} {target} -> client reset ({type(e).__name__}); "
                      "not answered")
            return
        self._log(f"session {session.id}: http {method} {target} -> {status} ({len(out)} bytes)")

    def _aoi_frame(self, writer, framing, session, body):
        """Handle one frame if this is a world-map session (decided on its first frame). True if handled."""
        try:
            flag, _, data = codec.open_body(body, self.key)
        except codec.CodecError as e:
            if session.kind == "aoi":  # a bad frame on a world-map session: skip it, the session stays aoi
                self._log(f"session {session.id}: world-map frame not decoded: {e}")
                return True
            return False
        if session.kind is None:
            if not aoi.is_aoi(data):
                return False
            session.kind = "aoi"
            self._log(f"session {session.id}: world-map (aoi) channel")
        dn = aoi.reply(session.state, flag, data)
        if dn is not None:
            writer.write(framing.encode(bytes([aoi.REPLY_FLAG]) + dn))
        return True

    def _refuse(self, writer, framing, session, req, code, msg):
        # a refusal takes the next svrSeq like any reply (MEASURED, 1 capture: the refusal carried one)
        session.svr_seq += 1
        token = None
        if req["id"] in SIGNED_REPLIES:  # the client checks these like their replies (LD-10)
            token = session.sign_token
            if token is None and req["id"] == "11/1":  # refused before the handler set it: the request's pToken
                token = {n: v for n, wt, v in wire.parse(req["payload"]) if wt == 2}.get(3, b"")
            if self.sign_key is None or token is None:
                self._log(f"session {session.id}: {req['id']} refusal sent unsigned; the client will reject it")
                token = None
        # shortcut: `land_battle` is in signProto too but is not in the shipped schemas, so its refusals go unsigned
        writer.write(framing.encode(codec.encode_error(req["cliSeq"], session.svr_seq, int(time.time() * 1000),
                                                       code, msg, token, self.sign_key)))

    async def start(self, host, port):
        return await asyncio.start_server(self.handle, host, port)


def check_host(host, lan):
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host == "localhost"
    if not loopback and not lan:
        raise SystemExit(f"refusing to bind {host}: offline server binds loopback only; pass --lan to allow "
                         "devices on your local network")


def account_folders(folders, acct, key):
    """The replay `folders` of the account `acct` (`tools.accounts.account_dirs`), so the replay store answers only from
    them. Never raises: with no decoded pack, no key or an unreadable registry the folders stay as given and the limit
    is printed (the store then answers from every folder)."""
    try:
        from gamelab import accounts as registry
        from gamelab.sim import host
        from tools import accounts
        uid = registry.pick(registry.load(), [], acct)
        if key is None or not host.available():
            raise RuntimeError("no decoded pack or no request key")
        return accounts.account_dirs(folders, uid, host.pool(), key, out=print)
    except Exception as e:  # the limit, stated at start
        print(f"replay: --acct {acct} could not filter the replay folders by account ({type(e).__name__}): the replay "
              "store answers from every folder; stage battles still use the account")
        return list(folders)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--lan", action="store_true", help="allow binding a non-loopback address (local network)")
    ap.add_argument("--log-dir", help="default: server-logs/ in the work folder")
    ap.add_argument("--no-log", action="store_true", help="print to the terminal only")
    ap.add_argument("--refuse-unhandled", action="store_true",
                    help="answer requests with no handler with errorx UnknownRequest (1002) instead of silence, so "
                         "the client drops them from its pending list (what it shows for the code: not traced)")
    ap.add_argument("--replay", nargs="+", metavar="STREAMS",
                    help="tools.pcap_streams folders of own captures: answer requests with no handler with the "
                         "official server's reply from them (SRV-8; the data stays in WORK)")
    ap.add_argument("--startup-file", metavar="FILE",
                    help="answer the client's plain-HTTP startup-file request with this file (kept in WORK, sent "
                         "unchanged); without it HTTP connections are closed with no reply")
    from tools import accounts
    accounts.add_argument(ap)  # with --replay: the account whose stage battles run (two accounts and no choice: off)
    args = ap.parse_args(argv)
    if args.acct and not args.replay:
        ap.error("--acct needs --replay: it names the account whose capture folders the replay store and the stage "
                 "battles use")
    if args.acct:
        from gamelab import accounts as registry
        try:
            registry.pick(registry.load(), [], args.acct)
        except registry.AccountError as e:
            ap.error(str(e))
    check_host(args.host, args.lan)
    log_path = None
    if not args.no_log:
        d = ensure_outside_repo(args.log_dir) if args.log_dir else work_dir("server-logs")
        d.mkdir(parents=True, exist_ok=True)
        log_path = d / f"server-{time.strftime('%Y%m%d-%H%M%S')}.log"
    startup_file = None
    if args.startup_file:
        try:
            startup_file = startup.load_startup(args.startup_file)
        except (OSError, ValueError) as e:
            raise SystemExit(f"--startup-file: {e}")
    key = codec.request_key()
    if key is None:
        print("warning: no WORK/keys/request.key (LD-9); encrypted requests will not be readable")
    sign_key = codec.sign_key()
    if sign_key is None:
        print("warning: no WORK/keys/sign.key (LD-10); conn replies will be unsigned and the client refuses them")
    replies = reply_ids()
    if not replies:
        print("warning: no schemas in WORK/protos; replies go out at the request's own number (7 actions differ)")
    replayed = {}
    folders = [ensure_outside_repo(d) for d in args.replay or ()]
    if args.replay:
        # campaign battles (SRV-16): the hosted engine needs the hot-update pack the device runs (LD-12), and
        # host.igame_dir() follows GAMELAB_WORK_DIR; logs and keys are resolved above (the switch comes before the
        # replay store now: --acct reads the folders' logins with the pack's descriptors)
        if not os.environ.get("GAMELAB_WORK_DIR"):
            from gamelab.paths import hotupdate_work_dir
            hot = hotupdate_work_dir()
            if hot.is_dir():
                os.environ["GAMELAB_WORK_DIR"] = str(hot)
        if args.acct:
            folders = account_folders(folders, args.acct, key)
        replayed = replay.load(folders, key)
        print(f"replay: {len(replayed)} request IDs answered from {len(folders)} capture folder(s)")
    srv = OfflineServer(key, log_path, sign_key, replies, args.refuse_unhandled, replayed, startup_file)
    if args.replay:
        from gamelab.server.handlers import stage
        stage.prepare(srv.store, folders, key, srv._log,
                      out=lambda line: None, account=args.acct)  # srv._log prints and writes the line

    async def run():
        server = await srv.start(args.host, args.port)
        print(f"offline server on {args.host}:{args.port}, {len(HANDLERS)} handlers registered")
        async with server:
            await server.serve_forever()

    asyncio.run(run())


if __name__ == "__main__":
    main()
