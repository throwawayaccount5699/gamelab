"""Message handler registry for the offline server.

A handler is registered for one catalog ID ("module/action", docs/protocol/messages.md) and returns the reply's
protobuf payload (the `Dn_*` message), or None for no reply. The server wraps it in `cs.Dn` at the same ID with the
request's cliSeq (gamelab.server.codec):

    from gamelab.server.registry import handler

    @handler("11/11")                   # conn.heartbeat
    def heartbeat(session, req):        # req: dict from codec.decode_request; req["payload"] is the Up_* message
        return b""                      # an empty Dn_Heartbeat

The server sends the reply at the response's own number, which differs from the request's for 7 actions
(guild_vault, therapy; gamelab.server.replies). A handler is still registered under the request's ID.

`session.state` is a dict that lives as long as the connection; `session.store` is shared by all connections
(the offline account, inventory...). Handlers live in gamelab/server/handlers/, one module per feature, and each
implemented message is marked IMPLEMENTED in docs/protocol/messages.md.
"""
HANDLERS = {}
FALLBACKS = set()  # IDs whose handler is a placeholder: a reply from the maintainer's captures (SRV-8) wins over it


class Refuse(Exception):
    """Raise from a handler to answer with an error instead of a reply: `raise Refuse(code, msg)`, code an
    `errorx.Code` value from the schemas. The server sends codec.encode_error at the next svrSeq."""

    def __init__(self, code, msg=""):
        super().__init__(f"{code} {msg}".strip())
        self.code, self.msg = code, msg


def handler(msg_id, fallback=False):
    """fallback=True marks a placeholder (an empty or made-up reply): the server prefers a captured reply for it
    when the replay store has one (SRV-12). Handlers without the flag always win."""
    def register(fn):
        if msg_id in HANDLERS:
            raise ValueError(f"message {msg_id} already handled by {HANDLERS[msg_id].__name__}")
        HANDLERS[msg_id] = fn
        if fallback:
            FALLBACKS.add(msg_id)
        return fn
    return register
