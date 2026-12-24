"""Pop-up offers (`impulse`) with no offer to show (SRV-13): impulse.triggerImpulse.

Why: opening Battle Modes sends `impulse.triggerImpulse` (`1101/3`, `msg.Empty`); no own capture has its reply, so
with `--refuse-unhandled` the client got error 1002 and showed the "An error has occurred" dialog over Battle Modes.
MEASURED (1 run, Android 1.8.22 with hot update 1463096, warm start).

The client asks for the reply from `ed.ImpulseGiftProxy` and passes `reply.impulse.triggerImpulse` to
`UpdateImpulseGifts`, which reads `lines` (nil-guarded) and `pairs(reply.queues)` (not guarded) (READ IN CODE,
translated game_common1). Reply: `cs_common.Dn_Impulse` {1 queues, 2 lines}, both repeated (schemas, hot update
1463096). Empty means no offer queue and no offer line: nothing to show. MEASURED (1 run): with the empty reply,
Battle Modes opens with no error dialog and no Lua error in the client log, so the unguarded `pairs` takes an absent
repeated field without failing.

shortcut: empty reply (no offers ever, which an offline server wants). Registered as a fallback, so a captured reply
(SRV-8) is sent instead when the replay store has one.
"""
from gamelab.server.registry import handler


@handler("1101/3", fallback=True)
def trigger_impulse(session, req):
    return b""  # cs_common.Dn_Impulse, empty: no offers
