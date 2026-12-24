"""The ID a reply goes out at, for requests whose response has a different action number (SRV-4).

Why: a response is paired with its request by action name, not by number. On iOS 1.8.21, 1,403 of 1,410 actions
share the number, and 7 do not (`guild_vault` x5, `therapy` x2), whose `Dn_Union` numbers its actions differently
(PROTO-4, docs/protocol/messages.md "Pairs"). The client matches a reply to its request by `cliSeq`, then decodes it
with the `Dn_Union` field it finds (READ IN CODE, game_base 20785-20826), so a reply at the request's own number
would decode as a different action. The map is built from the schemas in WORK/protos with tools.catalog's pairing.
"""
from pathlib import Path

from gamelab.paths import work_dir


def reply_ids(protos_dir=None):
    """{request ID: reply ID} for the requests whose reply number differs; every other reply uses the request's
    own ID. Empty when the schemas are not in the work folder."""
    from tools import catalog  # the catalog's pairing, so the server and messages.md agree by construction
    d = Path(protos_dir or work_dir("protos"))
    if not d.is_dir() or not any(d.glob("*.pb")):
        return {}
    pairs = catalog._pairs(catalog.rows(catalog.load(d)))
    out = {}
    for (mod, name, direction), act in pairs.items():
        dn = pairs.get((mod, name, "S→C"))
        if direction == "C→S" and dn is not None and dn != act:
            out[f"{mod}/{act}"] = f"{mod}/{dn}"
    return out
