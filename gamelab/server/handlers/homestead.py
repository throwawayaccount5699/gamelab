"""Homestead requests no own capture answers (SRV-12, SRV-14): homestead.enter, homestead_social.queryVisit.

Why: tapping Homestead on a warm-started offline client sends `homestead_social.queryVisit` (`1104/3`), then
`homestead.enter` (`1157/2`), `homestead_social` `1104/12` and `1154/2` (MEASURED, SRV-14). With a
homestead capture in the replay store (SRV-8), all four are answered from it and the homestead opens.
These handlers are what a session without that capture gets; captured replies outrank them (fallbacks).

- `1104/3` -> `homestead_social.Dn_QueryVisit` {1 visit, 2 likedUIDs}. The client passes `reply.visit` to
  `InitSocialVisitData`, which indexes it with no nil check, and runs `ipairs(likedUIDs)` (READ IN CODE, hot update
  game_common3). The reply here is `visit` present and empty,
  `likedUIDs` absent. A fully empty reply leaves `visit` out: the client fails in
  that callback and sends no further homestead request (MEASURED; the cause READ IN CODE).
- `1157/2` -> `homestead.Dn_Enter` {1 hsAggregation, 2 portalStoneLoc}: empty. The client's `ReqEnter` callback uses
  only whether the request succeeded (READ IN CODE, hot update game_common3).

Not answered here: `homestead.query` (`1157/3`). Its reply goes to `InitEnterData`, which reads `hsEconomy.id` and
`hsMap.id` with no nil check (READ IN CODE), and the live reply always carries all five fields (MEASURED).
An empty reply would fail there, and a made-up homestead map is not a placeholder, so with no capture it is refused
(UnknownRequest), which that request's callback handles (READ IN CODE).
"""
from gamelab import wire
from gamelab.server.registry import handler


@handler("1157/2", fallback=True)
def enter(session, req):
    return b""  # homestead.Dn_Enter, empty


@handler("1104/3", fallback=True)
def query_visit(session, req):
    return wire.f_bytes(1, b"")  # homestead_social.Dn_QueryVisit: an empty visit, no likedUIDs
