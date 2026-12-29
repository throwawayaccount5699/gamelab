# Transport

How bytes travel between client and server (LD-4). Each row says how it was confirmed. iOS 1.8.21 throughout.

Sources: the C# side is our own reading of `UnityFramework` (LD-4). The Lua side is the game's own scripts, decoded by
`tools.decode_pkg` (LD-7) and decompiled with unluac into the work folder. Line numbers are in unluac's output of the
named chunk: `game_base` is `Src/game_base.luae` (from the imported notes; every line cited here was read again), and
`Framework/Init` is `Src/Framework/Init.luae` (our own decompile).

**Capture.** The store build 1.8.21, recorded passively over USB
(`rvictl -s <UDID>`, `tcpdump -i rvi0 'tcp port 10000 or tcp port 80'`), split with `tools.pcap_streams` and read
with `tools.decode_frames --game`. Rows marked MEASURED (1 capture) were checked on it.

| Item | Value | Confirmed by |
|---|---|---|
| Protocol | TCP through `IGame.SocketClient`, no TLS in C#. The game keeps more than one named connection (`NetworkManager.GetNetwork(tag)`): the main one ("gate") and a world-map one ("aoi") with its own login messages (`aoi.proto`) | READ IN CODE (C#: `SocketClient.Reset` 0x6C0AE70; schemas: `aoi.proto`). Channel names IMPORTED |
| Endpoints | Lua passes host and port to `Network.Connect`. The server lists come from the game config (`host.gate`, `host.aoi` in `Data/Raw/Game.jsone`); not quoted here (data policy) | READ IN CODE (C#: `SocketClient.Connect` 0x6C0B930). Config keys IMPORTED |
| Frame header spec | `len:u32be`, then the body. `len` counts the body only. In `gamelab.framing` terms: `"len:u32be"`, `len_includes_header=False` | READ IN CODE (C#: `SocketClient.Send` 0x6C0BDB0, `OnReceive` 0x6C0D788; Lua: `_msg_length = 4`, game_base 10845). MEASURED (1 capture): 149 of 149 gate frames and 95 of 95 world-map frames, 0 bytes left over |
| Empty body | `len <= 0` makes the client drop its whole receive buffer: never send one | READ IN CODE (C#: `OnReceive`) |
| Body layout | `flag:u8`, then `AES?( [sign:32] ‖ zlib?(protobuf) )`: the flag byte is always clear text, and AES covers the signature and the payload together | READ IN CODE (send: `SendMsg`, game_base 12636-12772; receive: `PerformMsg`, game_base 13481-13581). MEASURED (1 capture): 149 of 149 gate frames open this way |
| Flags seen | requests (71): `0x30` sdkLogin/login/reconnect (3), `0x20` (34), `0x00` (34, every one under 16 bytes of payload: short requests are not flagged encrypted at all). Server (78): `0x34`/`0x35` signed conn replies (3, one compressed), `0x24` (31), `0x25` compressed (37), `0x26` push (7). The server compresses far below the client's 512,000-byte threshold: every server body of 646 bytes or more was compressed, every one of 444 or less was not. `notify` and control frames: not seen | MEASURED (1 capture) |
| Flag byte | `0x01` zlib-compressed · `0x20` encrypted · `0x10` signed · `0x08` control (close) frame, clear = normal message · `0x04 0x02` kind: `00` request (`cs.Up`), `01` notify, `10` response (`cs.Dn`), `11` push (`push.Push`) · `0x80 0x40` never read | READ IN CODE (`ParseFlag`, game_base 11023-11120; the sender sets the same bits in `SendMsg`) |
| Send order | encode the protobuf → sign it (uncompressed) → zlib if large → prepend the signature → AES → prepend the flag byte → C# prepends `len` | READ IN CODE (game_base 12636-12772) |
| Receive order | flag → AES-decrypt if `0x20` → split off 32 signature bytes if `0x10` → zlib-inflate if `0x01` → a normal frame goes to the push or reply handler by kind, a control frame to `PerformClose` | READ IN CODE (game_base 13481-13581) |
| Compression | zlib (`ed.Zlib`) when the encoded body is at least 512,000 bytes | READ IN CODE (`WhetherCompress`, game_base 11352-11358, threshold `512000` at 10833) |
| Server encryption | Replies and pushes are AES-encrypted with **the same key and mode** as requests (flag `0x20`) | MEASURED (1 capture): 78 of 78 server frames |
| Encryption | AES with 16-byte blocks, through the native `encrypt.aes_encode` / `aes_decode`. **No key is passed from Lua**: it is fixed in native code. Only the whole 16-byte blocks are encrypted; a shorter tail is appended in clear, and a body under 16 bytes is sent in clear. Every message is encrypted: `nonEncryptProto` is empty or absent in the configs. Mode and key: not traced (native) | READ IN CODE (`WhetherEncrypt`/`Encrypt`/`Decrypt`, game_base 11359-11449, block size `16` at 10834; `ed.Encrypt`, Framework/Init 11538-11612; `_check` and `CheckEncrypted`, game_base 11647-11871; config: decoded `Game.json`, `Config.json`). Mode and key: **AES-128-ECB, no IV, fixed 16-byte key in `UnityFramework` `__TEXT`**, READ IN CODE (`encrypt.aes_encode` at `0xb6d20c` → `igame::utils::aes_128_encrypt` `0x9f33c8`: `AES_set_encrypt_key(.,128)` + looped `AES_ecb_encrypt`; LD-9). Key in `WORK/keys/request.key`, never committed. Checked against captured requests: MEASURED (1 run, `tools.fetch_records check`) 390 of 390 requests re-emitted byte-identical, see "Sending as the client" |
| Signature | 32 lowercase hex characters from the native `network.sign(body, token)`, over the uncompressed protobuf. **Algorithm (LD-10, `igame::Sign::getSign`): `md5_hex( md5_hex(body)[:-1] + key + token[:-1] )`** — the last character of the body's MD5 hash and of the token is dropped before the final MD5. `key` is a fixed 16-byte ASCII constant in `UnityFramework` (`igame::Sign::getSignKey`'s built-in default; `Sign::init` is never called from the game Lua), in `WORK/keys/sign.key`, never committed. `token` is `iToken` after `Dn_SDKLogin`, else the platform app token (so `sdkLogin` signs with the app token). READ IN CODE + MEASURED (6 of 6 signed frames reproduced: 4 with `iToken`, 2 with the app token, which the client sends as `Up_SDKLogin.pToken`; `tests/test_server.py`, `CaptureSignTests`). `gamelab.server.codec.sign`. **The client verifies it on replies** to `signProto` messages: `PerformDnMsg` recomputes `GetMsgSign` over the reply and fails with `SignCheckFailed` on a mismatch (READ IN CODE, game_base 13690-13720). `token` is `iToken` from `Dn_SDKLogin` once that reply is in (`LoginModel` stores it, game_base 279706-279743), else the platform's app token, so `sdkLogin` itself is signed with the app token. Only for messages in `signProto`: `conn.sdkLogin`, `conn.login`, `conn.reconnect`, plus `land_battle` in `Game.json` | READ IN CODE (`GetMsgSign`, game_base 11156-11194; `ed.Sign`, Framework/Init 11615-11667; `CheckSigned`; decoded configs) |
| Envelope | `cs.Up {cliSeq = 1, svrSeq = 2, oneof req}`, `cs.Dn {cliSeq = 1, svrSeq = 2, svrMs = 3, error = 4, extra = 5, oneof reply}`: one oneof field per module (162), each a `<module>.Up_Union` / `Dn_Union` with one field per action. Pushes are `push.Push` | READ IN CODE (schemas, LD-3) |
| Heartbeat | `conn.heartbeat` (`cs.Up.req.conn = 11`, `conn.Up_Union.heartbeat = 11`); the client's check interval is `_heart_check_interval = 10` (unit not traced, seconds ASSUMED) | READ IN CODE (schemas; game_base 10850) |
| Sequence numbers | `cliSeq` (client's request counter, echoed in the reply), `svrSeq` (server's), `Dn_Login.startCliSeq`, and `Up_Reconnect.svrSeq` to resume after a gap (`Dn_Reconnect.cachedMsgs` replays missed replies and pushes). Behaviour on a mismatch: not traced | READ IN CODE (schemas); the resume behaviour IMPORTED |
| Sequence numbers, seen | conn requests use their own low counter (101, 102 on a fresh login; 100 for reconnect), and replies to sdkLogin/login carry `svrSeq = 0`. After login the client's next `cliSeq` is `startCliSeq + 1`. Every later reply and push takes the next `svrSeq` (1, 2, 3, ... from the first push after login); pushes put it in `push.Push.svrSeq` (field 1). Each request carries the last `svrSeq` it saw | MEASURED (1 capture, 2 connections) |
| Refusals and bare pushes | a reply can carry only `error` (`cs.Dn` field 4, `errorx.Dn_Error`) and no reply body; a push can carry only `svrSeq` and `extra`, no body | MEASURED (1 capture: 1 each) |
| World-map channel ("aoi") | its own envelope (`aoi.proto`, not `cs.Up`), sent with flag `0x00`/`0x02` in clear even above 16 bytes; replies `0x04` in clear | MEASURED (1 capture, 2 connections, 95 frames: 74 up, 21 down). Read against `aoi.proto` on the Android capture (PROTO-5): 194 of 194 up (`aoi.Up_Union` with flag `0x00`, `aoi.Notify_Union` with `0x02`) and 52 of 52 down (`aoi.Dn_Union` `0x04`, `aoi.Push_Union` `0x06`) decode; catalog rows in [messages.md](messages.md), "World-map channel"; served by `gamelab/server/aoi.py` (SRV-7) |
| Other traffic | not the game protocol: 35 plain streams in 21 capture folders, all 35 attributed, see "Traffic that is not the game protocol" below (`python -m tools.plain_streams`) | MEASURED (2 runs) |

Corrections to the imported notes: the signature is inside the AES layer,
not in front of it; and the AES key is not derived from the session token. Only the signature uses the token.

## On Android

Android 1.8.22 with hot-update patch 1463096. MEASURED (1 capture; PROTO-5):

- The gate is plain TCP on port 10000 with the same frame header and body layout as on iOS. 173 of 173 requests
  and 183 of 183 server frames open with the LD-9 key, 0 bytes left over.
- The first two requests on the fresh gate connection are `11/1` sdkLogin and `11/12` login (flag `0x30`), as on iOS.
- Flags: requests `0x30` (2), `0x20` (88), `0x00` (83); server `0x34`/`0x35` (2, the signed conn replies),
  `0x24` (82), `0x25` (88), `0x26` (11 pushes). These are the same flag values as on iOS.
- The world-map channel is a second port-10000 connection, which the gate decoder does not read, as on iOS.

## Traffic that is not the game protocol

`python -m tools.plain_streams` (PROTO-9; read-only, writes nothing) attributes every `http` and `other` stream that
`tools.capture_coverage` sets aside. MEASURED (2 runs): 35 plain streams in 21 capture folders, 35 attributed,
0 unattributed; 2 of the 35 are emulator traffic (the `android-java` streams on port 18432). First rule that matches wins; rules 1-3 read the first request head of the up side only.

| Label | What it is | Rule | Count and port | Evidence |
|---|---|---|---|---|
| `chat-sdk-http` | HTTP calls of the chat SDK bundled in the client | User-Agent value starts with `lim-` | 15, port 80 (3 distinct requests) | MEASURED (15 of 15 carry the token) |
| `chat-sdk-link` | the SDK's own TCP link, not HTTP | `other` stream to an address that carried `chat-sdk-http`, both side lengths multiples of 8 | 9, port 8012 | MEASURED (9 of 9 go to the SDK HTTP address; 16 of 16 non-empty sides are multiples of 8) |
| `startup-step-2` | the publisher's startup call (LD-11 step 2) | method `GET`, path before the first `?` ends with `.codee` | 7, port 10000 | MEASURED (7 of 7). Head shape, 7 of 7: `GET <path>?v=<n>?t=<ms> HTTP/1.1` (two `?` parts in the target), three headers (Host, Accept, Accept-Encoding), no Range, one request per connection. The offline server answers it with `--startup-file` (`gamelab/server/startup.py`) |
| `android-java` | a plain HTTP client of the Android runtime | User-Agent value starts with `Dalvik/` | 4: port 80 (2), port 18432 (2) | MEASURED (4 of 4). The 2 port-18432 streams are the emulator's frontend (MuMu). The component behind the 2 port-80 Java streams is ASSUMED |

- The Lua module `Src_UI_Chat_LIM` (class `ed.LIM`) drives the SDK through `igame.LIMHelper`: READ IN CODE (shipped
  game_module8, lines 188480-188760); the binding name is also in the hot-update pack (MEASURED, 1 grep).
- The SDK config sets 23 keys, identical on the shipped and the hot-update pack, and none is a host, address or port:
  READ IN CODE (unluac, both packs).
- The link opens after the gate connection and before the SDK's HTTP calls in 6 of 6 folders that have both a link
  and an SDK HTTP stream. 3 of the 9 link streams are in folders with no SDK HTTP stream and are attributed only
  through the address of another folder's SDK HTTP stream (MEASURED, 1 run).
- `android-java` port 80: the host is in no game file (6 dex files, the IL2CPP literals, the decoded
  Lua; MEASURED, 1 grep each); the component behind the Java stack is ASSUMED. Side note: `18432` has 0 ASCII
  matches in each of the 6 classes*.dex of the APK (MEASURED, 1 run; a binary numeric constant is not ruled out).

## Sending as the client

How `tools.fetch_records` (OPT-30) talks to a gate server. The client's own Lua network layer (`ed.Rpc`, `SendMsg`,
game_base 12636-12772) runs in the hosted runtime (`gamelab/client/hosted.py`); Python stands in only for what the Lua
calls into:

- the socket (`gamelab/client/transport.py`: `len:u32be` framing, loopback unless `live=True`);
- the AES and sign natives (`gamelab.server.codec`), zlib, and lua-protobuf, whose pool is built from the newest
  hot-update `Pb/igame.pbe` (the base pool lacks module 1162);
- the clock, the device and SDK login values (copied from the newest captured Android login,
  `tools.fetch_records.template`), and the UI and analytics sinks.

Login runs through the client's own `LoginProxy:SendSdkLogin` and `SendLogin`: a fresh sdkLogin and login, never a
reconnect. The platform token (`pToken`) comes from the publisher SDK, not from Lua (READ IN CODE, hu_game_base.lua
246975-247090, 283770-283880). MEASURED (4 of 4 captures): the Android `pToken` was the same, each
accepted with a new `iToken`.

| Item | Value | Confirmed by |
|---|---|---|
| Field order | The client's protobuf field order varies (lua-protobuf walks the table). The bar is therefore: given a captured frame's own protobuf, flag, signature and AES output equal byte for byte; a protobuf the client builds itself equal as a message | READ IN CODE (lua-protobuf use in the hosted client); MEASURED (1 run) below |
| Requests re-emitted | 390 of 390 byte-identical | MEASURED (1 run, `tools.fetch_records check`) |
| Heartbeats | numbered alike 86 of 86 | MEASURED (1 run) |
| Login pairs | rebuilt 5 of 5 | MEASURED (1 run) |
| `btrecord` requests built by the client | equal as messages 42 of 42 | MEASURED (1 run) |
| Connections | 5 replayed; 1 reconnect and 2 connections that start without a login are skipped | MEASURED (1 run) |
| Push handlers | 24 failed in game state the headless client has not built; counted, `svrSeq` kept | MEASURED (1 run) |
| Reply timeout | the session waits 15 s for a reply (`reply_timeout`), below the client's own `TickReconnect` close at `_timeout_packet` = 20 s, so a silent server is exit 8, not a disconnect (5) | READ IN CODE (hu_game_base.lua 11024, 14402-14463) |
| Replies delivered | `tools.fetch_records check` drains every down frame after the last request and counts the requests whose reply is on file and whose callback ran: 574 of 574 in the captures, and in the 11 replayed fetch-session connections 2,089 of 2,089, requests byte-identical 2,091 of 2,091 | MEASURED (1 run each, `tools.fetch_records check`); rule in sim/rules.md, "Engine host: unsigned 64-bit fields (OPT-57)" |
| Stand-in failures | an exception in the protobuf `encode` or `decode` stand-in is kept in `HostedRpc.failure` (class name only) and the session stops at once with exit 10; the exception still goes into the Lua, so the client logs "proto decode failed" and calls no callback. Without this the run waited out the 15 s reply timeout and read as server silence (exit 8) | READ IN CODE (gamelab/client/hosted.py, hu_game_base.lua 13763-13773, 14071-14104; REA ev_b13f2e1726ab for the value). Known gap: the Python decode stand-in rejects invalid UTF-8 in a string field, while the client pushes the bytes unchecked (REA ev_8fc9bc4ac0ed), so such a push or reply now stops a run with exit 10; 0 such frames in the 2,879 non-control down frames of the 19 replayed connections, of which 80 are pushes; stopping is the safe direction |
| Retry | none. The client's only resend is after a reconnect: `TickReconnect` (hu_game_base.lua 14404-14463) closes after `_timeout_packet` on the oldest in-flight request, `SendAuthentication` (20703-20807) sends `conn.reconnect`, and `Resend` (14252-14274; call sites 13245, 21085) re-queues the unanswered requests. The hosted client does not reproduce that reconnect (`check` compares 0 reconnect connections), so a resend inside a run is not reproduced | READ IN CODE (hu_game_base.lua, lines as given) |
| Transport failures | a refused or failed connect and a broken send are swallowed by the tick's pcall, so the hosted client keeps the first exception class name (`HostedRpc.failure`); the session stops with 5 (connect) or 10 (any other error: send, ProtocolError, a Lua error, a reply without a decode); a class name is printed, never a message | READ IN CODE (gamelab/client/hosted.py, session.py); tested with fakes |
| Request budget | `--max-requests` counts requests sent (logins included); heartbeats are the client's own and not counted | READ IN CODE (gamelab/client/session.py) |
| Mode panel requests (`tools.modes fetch`, OPT-32) | `dreamBoss.openPanel` 1129/1 (hu_game_module7.lua 2573-2597), `tower.openPanel` 1137/1 (hu_game_common2.lua 17690-17727), `idolTower.openPanel` 1083/1 (hu_game_common2.lua 20989-21023), each `{openPanel = {}}` through `ed.Rpc:Send` after the same two logins; one per panel, in the order given, no retry. The wire module names are camelCase | READ IN CODE; MEASURED (1 run, `tests/test_modes.py`): emitted by the hosted client byte-equal to 12 of 12 captured requests (9 dreamBoss, 1 tower, 2 idolTower), cs.Up without the request counters |
| Own battles (`tools.fetch_records run --own`, OPT-74) | after the logins the panels that name the account's own battles, then `btrecord.queryBtRecord` 1019/1 per listed id: `megaBoss.openPanel` 1118/1 (argument: the boss's id, of the `megaBoss` push after the login), `dreamBoss` 1129/1, `bossRace` 1040/1 (only when named: its reply can remove the flag of a red dot, and the run stops with exit 17 before any panel when the login holds that flag or lists none), `bossRush` 1124/1 (argument: `Schedule.ParamID` of the open schedule), `disaster` 1109/1, `guildCoopBoss` 1022/1. The transport gets exactly the ids of the chosen panels, the logins, the heartbeat and 1019/1 | READ IN CODE: the evidence per row, and the panels left out with the reason, are in `gamelab/client/own.py`; the rows are held against the pack before every run. MEASURED: the push comes before the next reply in 104 of 104 sessions; error 11009 (`BattleRecordNotFound`) is a record's own answer (2 captured) |
| Leaderboard (`tools.fetch_records run --board dream-hunt`, OPT-74) | after the logins `rank.openPanel` 1112/1 (view 107, the week), at most one `rank.scroll` 1112/2 (`Down`: the ranks after the first 20), `share_lineup.queryByUIDs` 1116/6 (type 6, the `BossRaceShare` key, at most 20 uids each; asking for the uids of a leaderboard is the tool's own choice, the client takes them from a `queryLineup` reply), then 1019/1 per listed record | READ IN CODE: `gamelab/client/board.py`; the rows are held against the pack before every run. MEASURED on another board: `openPanel` gave 20 of 21 ranks. ASSUMED: the board is that of the account's war zone |
| Arena requests (`tools.arena fetch`, OPT-42) | `ArenaSession` sends through an allow list and raises `Forbidden` for anything else, before the client's Lua is called: `localArena.openPanel` 1032/1, `localArena.queryOppo` 1032/8 (only after a panel with `isChallenging` true: the client's own condition), `localArena.queryHis` 1032/7, `btrecord.queryBtRecord` 1019/1; a body must hold exactly one action. Bodies are `{openPanel={}}`, `{queryOppo={}}`, `{queryHis={}}` in module `localArena` | READ IN CODE (game_module2.lua 64037-64160, 64838-64887, 74512-74540). MEASURED (1 run, `tests/test_arena.py`): the three bodies equal what `ed.ArenaProxy:ReqOpenArenaMainView`, `ReqGetOppoData` and `ReqHisList` send, 3 of 3; the hosted client emits every captured `1032/1` request byte-equal, 16 of 16. `queryOppo` and `queryHis` are in no capture, so their replies are read by field number only, and that they change nothing is ASSUMED (the client reads them and sends nothing after) |
| Arena requests that are never sent | `refreshOppo` 1032/2 (spends a ticket: `ticketCnt` one lower after it in 10 of 10 replies), `buyTickets`, `giveUpOppo`, `challenge`, `setDefence`, `promotionChallenge` (1032/3-6, /9), `flag.rmFlag` 1039/1 (clears a red dot), and the battle, defence and bet requests of the other modes. Not on the allow list, so refused by name and by default | MEASURED (`refreshOppo`: 10 of 10 replies); READ IN CODE (the others by name and client use). |
| Arena stops (`tools.arena fetch`, OPT-42) | any error reply stops the run (3), a `queryBtRecord` included, as in every session. If `ticketCnt`, `isChallenging`, `refreshCnt` or the presence of `weeklyReport` differ between the panel before and after, it stops with exit 11 (`state`); if the login holds the flag `LocalArena_WeeklyReport`, or lists no flag at all, it stops before any panel with exit 17 (`mark`); if the **first** panel carries a `weeklyReport` all the same, it stops right after it with exit 12 (`weekly`). An early stop leaves the state not read | READ IN CODE: an error reply to `ReqBattleRecordData` shows a toast and returns (hu_game_common2.lua 264141-264164). MEASURED (1 of 1): the first panel of a week carries the report, pays its reward and removes the flag; a panel sent without the flag in the login state has no report and removes nothing (13 of 13). The client shows its settlement window from that report only (READ IN CODE hu_game_module2.lua 70256-70285), so a live run needs `--open-panel`. Tested with fakes |
| Wire guard (`allowed_ids`, OPT-42) | the arena fetch gives its transport the set {11/1, 11/12, 11/11, 1032/1, 1032/7, 1032/8, 1019/1}: every outgoing frame is decoded to its id and refused with `Refused` before it is written if it is not in the set, so the heartbeat and the logins pass and anything the client's own Lua sends on its own (a push handler, a timer) does not; a refusal is an `error` stop with detail `Refused`. Other sessions pass no set and are not checked | tested: the hosted Lua queueing `1032/2` itself writes 0 bytes |
| Refused rows (`tools.snapshot run`, OPT-77) | an error code skips its row only when it is on a list: the four codes of a closed feature (`FEATURE_CODES`) and `SKIP_CODES` (gamelab/client/session.py), each with its reason: the feature or its event is not open, not unlocked, no guild or no match, no such config row or record. Every other code stops the run at once (exit 15) and is named. More than `--max-refusals` skipped rows in a row, or `--max-refused` in all (the stopped runs it goes on from included), stop it too (exit 3) | READ IN CONFIG (`ErrorCode`: the note and the text of each code on the list). The table's `AlertType` is no guide to whose fault a code is: it says what the client shows (READ IN CODE, `ed.RpcHelper:HandleErrorCode`, hu_game_base.lua), and the rate limit, server shutdown, lost session and account faults from 5000 up are `Tips` or `Alert` like a closed event. Tested with fakes. ASSUMED: that the server leaves the session as it is after a code of the list |
| One request in flight | the client waits for a reply before the next send, except UI sends through `SendAsync`, which pipeline: two requests with the same `svrSeq` | MEASURED (1 run, seen in the replay) |
| Heartbeat cadence | checked every 10 s (`GetHeartCheckInterval`) and sent on each check once the login state is Game; the `monitor` payload on every 6th | READ IN CODE (hu_game_base.lua 12262-12310, 20214-20300) |

## What this means for the offline server (SRV)

- **Replies need no key.** The client decrypts a frame only when its flag has `0x20`, so a reply sent with that bit
  clear is read as plain protobuf. READ IN CODE (receive order above). The real
  server does encrypt them (MEASURED), so the clear reply is our choice, not the server's.
- **Requests are encrypted.** Every client message of 16 bytes or more arrives AES-encrypted with a key fixed in the
  client's native code. A server must decrypt them to know what was asked. The key and mode are
  **AES-128-ECB** with a fixed 16-byte key read from `UnityFramework` into `WORK/keys/request.key` (LD-9, allowed by
  the request-encryption decision in design.md, "Imported work"). Decrypt a request by splitting off the whole
  16-byte blocks, ECB-decrypting them with that key, and appending the clear-text short tail; then strip the
  signature (`0x10`) and inflate (`0x01`) per the receive order above.
- **Signatures: requests need no checking, but replies to sdkLogin, login and reconnect must be signed** the way
  the client computes it (the Signature row's formula, `gamelab.server.codec.sign`), or the client stops with
  `SignCheckFailed` (READ IN CODE). The server knows the `iToken` for the login and reconnect replies (it issued it
  in `Dn_SDKLogin`), so it can sign those. The `sdkLogin` reply is signed with the platform **app token**, and the
  client sends that token in the request as `Up_SDKLogin.pToken` (field 3; it calls `LoginModel:ResetToken()`
  just before, so `GetMsgSign` falls back to it). READ IN CODE (game_base 279960-279975, 281355-281410), MEASURED
  (1 capture: 2 of 2 sdkLogin frames). The server signs that reply with the `pToken` it received.
  `gamelab/server` does all three (flag `0x14`: signed, response, clear).
- **svrSeq on conn replies:** sdkLogin and login replies carry `svrSeq` 0 and do not advance the counter; the first
  frame after login takes 1; a reconnect reply takes the next number. MEASURED (1 capture, Sequence numbers row).

## Connection sequence

From the code, then checked on one capture. Message numbers are `cs.Up.req` / `conn.Up_Union` field numbers.

1. TCP connect to a gate host from the config.
2. `conn.sdkLogin` (`req.conn = 11`, `sdkLogin = 1`, signed) → `Dn_SDKLogin {svrID, iToken, isNewAccount}`.
3. `conn.login` (`login = 12`, signed) → `Dn_Login {user, startCliSeq, …}`, plus `extra`.
4. `conn.heartbeat` (`heartbeat = 11`) on the check interval.
5. The world-map channel ("aoi") connects separately and logs in with its own messages.

MEASURED (1 capture): on a fresh gate connection the first two requests are `11/1` sdkLogin then `11/12` login, each
answered before the next; then ordinary module requests. On resume, the first request is `11/10` reconnect instead.
Steps 2 and 3: READ IN CODE (send sites `ed.Rpc:Send("conn", {sdkLogin = …})`, game_base 279964-279998, and
`{login = …}`, game_base 280187-280213; field lists from the schemas). The order between them is ASSUMED from the
login analyzer's step names (`LoginProxy_SendSdkLogin_Begin`, then `LoginProxy_SendLogin_Begin`); the call chain is
not traced. Steps 4 and 5: READ IN CODE for the messages, IMPORTED for the order.
