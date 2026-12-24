"""Connection sequence (SRV-1): conn.sdkLogin, conn.login, conn.heartbeat, conn.reconnect.

Order and messages: docs/protocol/transport.md, "Connection sequence" (READ IN CODE for the messages, ASSUMED for
the order). Field numbers: `cs/conn/conn.proto` (docs/protocol/messages.md, "Messages in detail").
What the client needs in each reply is not traced: every value below is ASSUMED and the smallest that fills the
fields the client sends back (svrID, iToken) or counts on (startCliSeq). Not tried against the client yet.

Signatures (LD-10): the client checks the replies to sdkLogin, login and reconnect, with its iToken once it has
one, else the platform app token (`GetMsgSign`, game_base 11156-11194). It resets the iToken just before sending
sdkLogin and sends the app token as `Up_SDKLogin.pToken` (game_base 279960-279975), so the sdkLogin reply is
signed with that pToken, and later ones with the iToken we issue. MEASURED (1 capture): 2 of 2 sdkLogin frames
signed with pToken, 4 of 4 login/reconnect frames with iToken. Each handler sets `session.sign_token`.
"""
from gamelab import wire
from gamelab.server.registry import handler

SVR_ID = 1
UID = 1
TOKEN = "offline"


def _login_reply(cli_seq):
    # Dn_Login: 1 user (cs_common.Dn_User, 1 uid), 6 startCliSeq.
    # ASSUMED: the next request number is the one after the login's; Dn_User is otherwise empty.
    return wire.f_bytes(1, wire.f_varint(1, UID)) + wire.f_varint(6, cli_seq + 1)


@handler("11/1")
def sdk_login(session, req):
    # Up_SDKLogin: 1 appID, 2 appUID, 3 pToken. Dn_SDKLogin: 1 svrID, 2 iToken, 3 isNewAccount (left false)
    up = {n: v for n, wt, v in wire.parse(req["payload"]) if wt == 2}
    session.sign_token = up.get(3, b"")
    return wire.f_varint(1, SVR_ID) + wire.f_str(2, TOKEN)


@handler("11/12")
def login(session, req):
    session.sign_token = TOKEN
    return _login_reply(req["cliSeq"])


@handler("11/11")
def heartbeat(session, req):
    return b""  # Dn_Heartbeat: 1 isReset, left false


@handler("11/10")
def reconnect(session, req):
    """Resume the client's session (warm start, SRV-3/SRV-6).

    Up_Reconnect: 1 uid, 4 svrSeq (the last server sequence the client saw), 6 iToken.
    Dn_Reconnect: 1 dnLogin, 2 cachedMsgs, 3 canRetry, 4 startCliSeq, 5 svrSeq, 6 backdoorTs.
    - No dnLogin: with one the client re-inits its player data and then asks to restart ("game data error",
      `OnReconnect`, hot-update game_base). READ IN CODE. Sending it was the black screen of the first runs.
    - canRetry: the client then resends the requests it still waits for, instead of dropping them. READ IN CODE.
    - svrSeq continues from the client's, so its push ordering does not see a step back. ASSUMED.
    - No cachedMsgs (this server keeps none) and no backdoorTs: a mismatch makes the client reload the mystical
      code silently (no dialog), which fails offline. READ IN CODE.
    The client checks the reply with the iToken it holds, which is the one it sends here: ours after a login on
    this server, or the one an earlier session issued (a warm start). Signing with our own token there failed
    with errorx.SignCheckFailed (1018) on the emulator. MEASURED (1 run).
    """
    fields = wire.parse(req["payload"]) if isinstance(req["payload"], bytes) and req["payload"] else []
    up = {n: v for n, _, v in fields}
    token = up.get(6)
    session.sign_token = token if isinstance(token, bytes) and token else TOKEN.encode()
    client_svr_seq = up.get(4, 0)
    if isinstance(client_svr_seq, int) and client_svr_seq > session.svr_seq:
        session.svr_seq = client_svr_seq
    return wire.f_varint(3, 1) + wire.f_varint(4, req["cliSeq"] + 1)
