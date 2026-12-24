# Offline server

A local server that answers the client so that the game runs without the internet. It speaks the frame header
from [../protocol/transport.md](../protocol/transport.md) and the messages from
[../protocol/messages.md](../protocol/messages.md).

## Run

```sh
.venv/bin/python -m gamelab.server.offline --port <port>
```

The frame header and body layout are fixed by [transport.md](../protocol/transport.md) (`len:u32be`, flag byte,
AES, signature, zlib, `cs.Up`), handled by `gamelab/server/codec.py`. Requests are AES-128-ECB with the key in
`WORK/keys/request.key` (LD-9); without it the server warns and can read only requests under 16 bytes. Replies go
out in clear (flag `0x04`), which the client accepts (READ IN CODE). Replies to sdkLogin, login and reconnect are
signed (flag `0x14`) with the key in `WORK/keys/sign.key` (LD-10); without it the server warns and the client
will refuse those replies. The server binds to `127.0.0.1` by default. Use `--host <your LAN address> --lan` to reach it from a phone on your
own network. Unknown messages are logged with a schema-less decode, and that log is how the next handler to write
is chosen. A reply goes out at the response's own `Dn_Union` number, which differs from the request's for 7 actions
(`gamelab/server/replies.py`, built from `WORK/protos`). The log goes to `afk-work/server-logs/` (`--log-dir` to change it, `--no-log` for none).

`--startup-file FILE` answers the client's plain-HTTP startup-file request (`GET .../mystical.codee?v=<n>?t=<ms>`,
which lands on this port when `tools.emu redirect on` is set) with the bytes of FILE, unchanged
(`gamelab/server/startup.py`). The path is built from `Game.json` by the client's own rule (`lock_mystical_code`
false: the region path; true: `/mystical/compatibility/mystical.<pkgBuildNo>.codee`), READ IN CODE
(`WORK/decompiled/hu_App.lua` 4538-4564). A connection whose first byte is `A`-`Z` is HTTP; a gate frame starts with
`0x00` or `0x01` (u32be length, at most 16 MiB), READ IN CODE (`gamelab/framing.py`). The file is read once at start
from `WORK` (never the repository, 1 byte to 16 MiB); a missing file or config exits before binding. Without the
flag an HTTP connection is logged and closed with no reply. A head that has not finished after 10 s is closed (logged);
a client reset while the file goes out is logged as `client reset` and counts as a request not answered. Check a file
first with `python -m tools.mystical check`: a pass shows a valid container (no bytes after its padding) holding Lua,
with the header digest compared exactly (lower-case hex); it does not show the file is the startup file.

## Pointing the client at it

The method must not modify protection or pinning
([../../AGENTS.md](../../AGENTS.md), hard rules). Options, roughly from least to most invasive:

- the Android emulator's `/etc/hosts` or `iptables`, with the game's UID isolated (`tools.emu`)
  ([../emulator.md](../emulator.md)). LD-11 found that the client first needs the publisher's startup calls
  (CDN, SDK login; the server list only on editor builds, or on a debug-switch build whose whitelist reply turns auto-login off) before it opens the gate.
  All 14 startup steps are classified: on a release cold start only the mystical-code step always sends a Lua
  HTTP request, five more do so only when its package info names a package or patch, none of them is HTTPS only (the
  CDN list has a plain-HTTP entry the client falls back to), the server list is not requested (auto-login);
- DNS on your own network or the hosts file on the PC, for the EXE build;
- the server address in an editable config or Lua file (LD-7);
- if the transport is pinned TLS, it is a blocker: record it in design.md and stop.

## Cold start

`python -m tools.srv_run --cold` runs the unattended cold cycle: server with `--refuse-unhandled`, `--replay` and
`--startup-file` (default `WORK/mystical/mystical.codee`), `tools.emu` stop, isolate on, redirect on, launch (no
`--online`), wait, screenshot, tap, wait, screenshot, logcat, cleanup. It prints `startup file requests: answered A of
B` (only `.codee` targets; other HTTP requests get an `other http requests` line), `gate requests: answered X of Y
sent` (a reply sent unsigned, a handler that returns nothing and a frame the server cannot decode are sent, not
answered; the last shows as `undecodable`) and `last message exchanged: <id>`, and exits 0 only when the startup file
was served at least once and every given route was reached. It checks the startup file and `Game.json` with the
server's own code (`startup.load_startup`) and that nothing listens on the port before any emulator command (exit 2),
writes the server's output to `server-output.txt` in the run folder, and exits 1 if the server ended before the
cleanup. The maintainer decision of 2026-12-17 covers serving the client's own downloaded file from `WORK` at run time, not
getting it.

## Handler status

| Feature | Messages | Module | Status |
|---|---|---|---|
| Connect / handshake | `11/1` sdkLogin, `11/12` login, `11/11` heartbeat, `11/10` reconnect | `handlers/conn.py` | written, synthetic test only; reply values ASSUMED; signed as the client checks (LD-10, 6 of 6 capture frames reproduce); svrSeq as measured |
| Campaign battle | `1143/2` stage.startBattleRound, `1143/3` stage.endBattle | `handlers/stage.py` | written, synthetic tests; start refusals (no account, unknown stage, formation, engine error incl. the buff rule) are `UnknownRequest` 1002 "offline: ...", end failures 42001/42002/42003 (see Error codes below); with `--replay` and the work folder's pack: start replies 28 of 29 equal the server's (the one difference `influenceID`), 2 of 2 captured end exchanges answered as the server did |
| Impulse (Battle Modes) | `1101/3` impulse.triggerImpulse | `handlers/impulse.py` | fallback: an empty `cs_common.Dn_Impulse` (no queues, no offers), a captured reply outranks it; `tests/test_impulse.py` (3 tests); the client's `UpdateImpulseGifts` runs `pairs(reply.queues)` unguarded, READ IN CODE (SRV-13) |
| Homestead | `1157/2` homestead.enter, `1104/3` homestead_social.queryVisit | `handlers/homestead.py` | fallbacks (captured replies outrank them): `1157/2` an empty `Dn_Enter` (the client uses only success, READ IN CODE), `1104/3` a `Dn_QueryVisit` with an empty `visit` (the live reply's shape, MEASURED 1 capture; the client indexes `reply.visit` unguarded, READ IN CODE); `1157/3` homestead.query has no handler (needs a real map; the client reads `hsEconomy.id`/`hsMap.id` unguarded, READ IN CODE), so with `--refuse-unhandled` (as `tools.srv_run` runs it) it is refused 1002, and without that flag it gets no reply (SRV-12, SRV-14) |
| Startup pipeline (HTTP) | the client's `GET .../mystical.codee` (not a gate message) | `startup.py`, `offline.py` | written, synthetic tests only; without the file a cold start stops in startup step 2 of 14 with 20000 |

## Campaign battle

`1143/2` and `1143/3` (SRV-16) are the first handlers that compute something. `gamelab/server/battle.py` owns the
builders (login + formation + config rows -> `msg.BtData`, `msg.BtInputRound`, `msg.BtMsg`, `msg.BtOutput`) and the
`Engine` glue to the hosted runtime; `handlers/stage.py` is the two handlers and the `Battles` service. `tools.lineup`
keeps its template-based `refresh_account` for the optimizer; a test pins both to the same player-wide parts.
`python -m tools.check_stage` prints the counts below. All counts: hot-update pack.

| Rule | What the server does | Evidence and tag |
|---|---|---|
| Login parts | The player set takes uid, heroes, job equips, epic job equips, camp talents, camp pets, magic talents, the current avatar set and the team's fairies from the newest stored login (`tools.lineup.read_account`). Fairies the login lacks are skipped. | start reply built this way equals the server's in 28 of 29 captured replies, MEASURED; same parts as `tools.lineup.ACCOUNT_PARTS`, READ IN CODE (`tools/lineup.py`) and pinned by a test |
| Hero order | Heroes follow the formation's slot order; non-player units add no hero. The input round's slots are sorted by `slotID`. | the team order: the input round built from the client's own formation equals the server's echoed input in 1 of 1 end exchanges with a server reply (`tools.check_stage`); the 20 of 20 rebuilt input rounds check the config parts (they take the team from the server's echo); 28 of 29 start replies equal the server's, MEASURED |
| Buff rule | `[]` on a regular line, else the daily buff of `tools.phase_buff` at the server clock (the client's own rule); never copied from a captured battle. | 28 of 29 equal, MEASURED |
| Seed | A random seed in 2..2**32-1, and an opaque 20-character `id`. | the captured seeds spread over uint32, the `id` is 20 opaque characters, MEASURED; leaving 0 and 1 out is ASSUMED harmless |
| Input round | One round from the client's `ops`, `result` and `damage`, the config's field, scene and monster waves of the group's single field, `oppo.monster.teamID` 1. A group with more than one field is refused. | equals the server's echoed input with `oppoGs` cleared in 20 of 20 recorded campaign battles; the engine gives the same outcome on it, 20 of 20; 0 of 20 groups have more than one field or round, MEASURED |
| Verdict | The engine runs the stored battle plus the client's round; a result that differs from the client's is refused with `BtCheckFailed`. An agreeing result is answered with `result`, `arg`, `output` (`control` the client's) and `data`. | 2 of 2 captured end exchanges answered as the server did, MEASURED; output equals the server's except `btSvrVersion` and `control`, 28 of 28 battles of two streams, MEASURED |
| Error codes | Start failures are `UnknownRequest` 1002 ("offline: ..."); end: no pending battle 1002, round count other than one 42002 `BtCheckOutputInvalid`, engine failure 42001 `BtCheckLuaCrash`, disagreement 42003 `BtCheckFailed`. | codes READ IN CODE (errorx proto); 42003 MEASURED; the mappings to 42001 and 42002 are ASSUMED |

What the client reads (READ IN CODE, `afk-work/decompiled`):

- Start reply: `id` (stored as groundID/id, hu_game_common2.lua near 31691), `roundID`, `roundData.groupID` unguarded.
  `RetryCD`/`RetryCost`: the stored entry is nil-guarded but `.RetryCD`/`.RetryCost` are read unguarded
  (game_module2.lua 255341-255347), a nil passes through and `SetRestartCd` returns on a nil `cd`, so the reply may
  omit both.
- End reply: the inner `endBattle` is indexed unguarded; `output` is nil-checked (hu_game_module3.lua 215022-215034);
  `btSvrVersion` defaults to 0 when missing (hu_game_common2.lua 259229-259243); `output.ext` and `output.control` are
  read unguarded after that (264244-264268); `verifySecs` is read nowhere.
- `influenceID` is read from a unit object (hu_game_module1.lua 58663-58664, 71788-71789; hu_game_common2.lua 227470
  sets 0). The client never computes it, and no script reads the config row of its mode (`RedInfluenceModeParam`);
  one captured start reply of 29 carries it, a new battle that saves its formation (READ IN CODE + MEASURED, LD-15).
  The source is server-side state, an ASSUMED rule (LD-15).
- Only Victory and Defeat appear in the Lua; the `Up_EndBattle` sender is not in the decoded files.

Shortcuts (each is `shortcut:` in `battle.py` or `handlers/stage.py`):

- shortcut: no `RetryCD`/`RetryCost`; `influenceID` stays 0: the level is server-side state, and an account with no try history gets 0 (ASSUMED, LD-15; the one differing start reply of 29).
- shortcut: `hasBtRecord` false; `btSvrVersion` and `verifySecs` unset.
- shortcut: no `cs.Dn.extra`, so a won stage does not advance and nothing is rewarded.
- shortcut: the engine runs on the event loop.
- shortcut: one account, one pending battle (`session.store["stage_battle"]`, replaced by the next start, never cleared).
- shortcut: the account is the newest stored login, not the client's live state.

Under `--replay` the server switches to the hot-update work folder when `GAMELAB_WORK_DIR`
is unset.

## Refusals

A handler refuses with `raise Refuse(code, msg)` (`gamelab.server.registry`; `code` an `errorx.Code` value): the
server sends `cs.Dn` with only `error` (`errorx.Dn_Error`) at the next `svrSeq`, the shape of the refusal seen in
a capture. The client drops the pending request, gives the reply to its callback and, unless the callback
handles it, calls `HandleErrorCode` (READ IN CODE, game_base 13780-13900). By default an unhandled request gets no
answer and stays pending in the client; `--refuse-unhandled` answers it with `UnknownRequest` (1002) instead. What
the client shows for each code is not traced.

## Writing a handler

```python
# gamelab/server/handlers/mail.py  (then import it in handlers/__init__.py)
from gamelab import wire
from gamelab.server.registry import handler

@handler("1001/1")  # mail.openPanel; catalog ID "module/action" from messages.md
def open_panel(session, req):
    fields = {n: v for n, _, v in wire.parse(req["payload"])}  # the Up_* message
    return wire.f_varint(1, 0)  # the Dn_* message; the server wraps it in cs.Dn with the request's cliSeq
```

`session.state` lasts as long as the connection, and `session.store` is shared by all connections. Persistent
offline state (the account, inventory) goes in a file in the work folder, never in the repository.
