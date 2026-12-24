"""The world-map ("aoi") channel of the offline server (SRV-7).

Why: the client keeps a second connection beside the gate for the world map (transport.md), and on a warm start
it logs in there too (`aoi.Up_Login`, SRV-6). Its envelope is not cs.Up: requests are `aoi.Up_Union` (1 cliSeq,
2 mapID, 3 insID, then a oneof: 10 login, 11 heartbeat, 12 changeMap, 13 queryInactiveMap, 14 queryMatesMap,
15 queryGuildCrowdStates), fire-and-forget updates are `aoi.Notify_Union`, replies are `aoi.Dn_Union` (1 cliSeq,
2 error, then 3 login, 4 heartbeat, 5 changeMap, 6, 7, 8), pushes `aoi.Push_Union` (schemas: aoi/aoi.proto).

MEASURED on the own-session capture (PROTO-5, Android, 1 capture): 194 of 194 frames up and 52 of 52 down decode
with these types. Same frame header and flag byte as the gate, but clear text and unsigned: up flag 0x00 for a
request (`Up_Union`) and 0x02 for a notify (`Notify_Union`, never answered); down 0x04 for a reply and 0x06 for
a push. Each reply echoes the request's cliSeq. The live server's replies: login with `sessionID` only,
changeMap empty, heartbeat with `mapID` only. The client sends mapID 0 in every request (47 of 47); the heartbeat
reply's mapID is the map the client entered with changeMap (`Up_ChangeMap.mapID`), so the server remembers it.

ASSUMED: any non-zero sessionID will do; the query replies (13 to 15) are left empty.
"""
from gamelab import wire

NOTIFY = 0x02
REPLY_FLAG = 0x04
LOGIN, HEARTBEAT, CHANGE_MAP = 10, 11, 12
REPLY_FIELD = {10: 3, 11: 4, 12: 5, 13: 6, 14: 7, 15: 8}  # Up_Union oneof field -> Dn_Union oneof field
SESSION_ID = 1


def is_aoi(data):
    """True if a session's first decoded frame is an aoi request: it carries the aoi login (field 10). The gate's
    first frame is always a cs.Up `conn` request (field 11), and cs.Up has no field 10."""
    try:
        return any(n == LOGIN for n, _, _ in wire.parse(data))
    except wire.WireError:
        return False


def reply(state, flag, data):
    """One aoi frame from the client -> the Dn_Union bytes to send (flag REPLY_FLAG), or None for no reply."""
    if flag & 0x06 == NOTIFY:
        return None
    fields = wire.parse(data)
    cli_seq = next((v for n, _, v in fields if n == 1), 0)
    req = next(((n, v) for n, _, v in fields if n in REPLY_FIELD), None)
    if req is None:
        return None
    num, val = req
    if num == LOGIN:
        body = wire.f_varint(1, SESSION_ID)
    elif num == CHANGE_MAP:
        sub = {n: v for n, _, v in wire.parse(val)} if isinstance(val, bytes) else {}
        state["aoi_map"] = sub.get(1, 0)
        body = b""
    elif num == HEARTBEAT:
        body = wire.f_varint(2, state.get("aoi_map", 0)) if state.get("aoi_map") else b""
    else:
        body = b""
    return wire.f_varint(1, cli_seq) + wire.f_bytes(REPLY_FIELD[num], body)
