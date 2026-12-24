# Protocol: method and conventions

How the client-server protocol is documented. The catalog itself is [messages.md](messages.md), and the byte-level
transport is [transport.md](transport.md).

## Schema sources

| Source | Build | Files | Messages | Enums | Found by |
|---|---|---|---|---|---|
| **`Pb/igame.pbe` in `igame.pkg`**: 214 (u32le length, FileDescriptorSet) records, loaded by lua-protobuf (LD-3) | iOS 1.8.21 | 214 | 3,224 (3,209 top-level) | 577 top-level | `tools/decode_pkg.py`, then `tools/find_descriptors.py` (214 of 214 byte-exact) |
| **`Pb/igame.pbe` in the hot-update `igame.pkg`** that the Android client downloads into `files/data/` and loads in place of the shipped pack (patch 1463096; LD-12) | Android 1.8.22 on MuMuPlayer | 216 (2 new, 45 changed) | 3,269 | 586 top-level | `tools/decode_pkg.py <folder>`, `tools/find_descriptors.py`; `tools/compare_pkg.py` against the shipped pack. Catalog impact: +50 rows (25 request/response pairs in 7 modules), 0 removed, 0 changed; fields: +207, 1 removed, 0 renumbered or retyped |
| Lua-side `.pb` loaded by lua-protobuf (`pb.load`); bytes not found, probably in the encrypted `igame.pkg` (LD-3, LD-7) | iOS 1.8.21 | 0 | 0 | 0 | `tools/find_descriptors.py` (754 files), `tools/scan_bundles.py` (930,985 objects in 10,871 bundles) |
| C# descriptors in metadata, protobuf-net attributes | iOS 1.8.21 | 0 | 0 | 0 | `tools/find_descriptors.py`, grep of the Cpp2IL output |
| C++ protobuf-lite in `UnityFramework`: LIM chat SDK (`im.v2.*`), not the game protocol | iOS 1.8.21 | 0 | 91 (type names only, no schema) | 0 | strings in `UnityFramework` |

## Method

1. **Schemas:** run `python -m tools.find_descriptors` (all builds in `afk-game/`). The `.proto` files stay in the
   work folder.
2. **Message IDs:** find how a message ID maps to a type. This is usually an enum (`MsgId`, `Cmd`, `Opcode`) in a
   schema, a dictionary filled in a static constructor (IL2CPP output), or a Lua table. Record where the mapping
   lives, not the table itself. In this game the mapping is the oneofs of `cs.Up`, `cs.Dn` and `push.Push`
   (LD-4); `python -m tools.catalog` prints one catalog row per message from them (PROTO-4). Which of those
   requests starts a battle of which mode is in [battles.md](battles.md): `python -m tools.battle_catalog actions`,
   `measured`, `tables`, `rows` and `check` build and check it (PROTO-11).
3. **Traffic:** capture your own session. Split it with
   `python -m tools.decode_frames <stream> --framing <spec>` to see the IDs in the order they occur, and decode each
   body with the schema the ID maps to. To decode every capture in the work folder under the schemas and update the
   catalog's statuses, run `python -m tools.capture_coverage` (a dry run that prints the counts and how many rows are
   behind) and `python -m tools.capture_coverage --update --as-of YYYY-MM-DD` (PROTO-8).
4. **Catalog:** for each message, add a row to [messages.md](messages.md) with its evidence. For a message the
   server must answer, also note which fields the client actually reads, since a minimal reply may be enough to get
   past a screen.

## Status of a message

| Status | Meaning |
|---|---|
| `SEEN` | observed in a capture; schema not yet matched |
| `SCHEMA` | ID mapped to a schema message; fields known |
| `DECODED` | at least one captured frame of the message exists, and every captured frame of it decodes clean (see below) |
| `IMPLEMENTED` | the offline server handles it (`gamelab/server/handlers/<module>.py`) |
| `VERIFIED` | the client accepts the server's reply: it passes that step offline |

### DECODED, exactly

A frame counts when all six hold: (1) its stream splits as `len:u32be` with no bytes left over; (2)
`codec.open_body` opens the body (flag, AES, zlib); (3) the protobuf runtime parses it as the envelope its channel
and flag kind name (gate: `cs.Up`, `cs.Dn`, `push.Push`; world map: `aoi.Up_Union`, `aoi.Notify_Union`,
`aoi.Dn_Union`, `aoi.Push_Union`); (4) the envelope names a message (one module and one action) or is one of three
named shapes with no ID (a refusal, a push with `extra` and no body, a control frame); (5) no message at any depth
holds an entry in the runtime's unknown-field set (`gamelab/strict.py`; it also catches a known number sent with
the wrong wire type, a group, and a proto2 enum value outside its enum); (6) every `bytes` value that has a rule in
`BYTES_RULES` (`tools/capture_coverage.py`, next section) passes it. Rule levels nest to 32; a value at that depth gets the verdict `depth` and fails its frame.

Two things it does not cover, and the command counts both apart: proto3 enum numbers outside the enum (the runtime
keeps them without flagging), and `bytes` fields with no rule (only that the field is present). Inner messages add
no ID to the rows seen, and their enum numbers are not counted.

### Content of `bytes` fields

`python -m tools.capture_coverage` prints `bytes values: N of M decode clean (K with no rule, F failing)` and one line
per rule. Each rule says what a `bytes` field holds; a value that fails its rule makes its frame not clean (failure
kind `bytes`). Failures carry the field name, the inner message name and field numbers, never the value.

| Field | Layout | How confirmed, and the pack each site was read on |
|---|---|---|
| aoi.Action.details | a serialized `aoi_client.DetailAction` | READ IN CODE: `ed.BaseCrowdAction` `_EncodeDetail` / `DecodeDetail`, hu_game_module7.lua 208745-208837 (hot-update pack). MEASURED: 92 of 92 values decode clean; base present 92 of 92, `Move` carries `move` 26 of 26, `Status` carries `status` 66 of 66; the other 12 oneof members: 0 values; 0 inner out-of-enum numbers, 0 nested `bytes` |
| conn.Dn_CachedMsg.bin | chosen by the sibling `type` (`enumx.CachedMsgType`): `CachedMsgType_Dn` is a `cs.Dn`, `CachedMsgType_Push` is a `push.Push`; any other value has no decoder | READ IN CODE: the reconnect handler, hu_game_base.lua 20888-20925 and 20615-20635 (hot-update pack). MEASURED: Push branch 1 of 1 (an extra-only push with no body; parsed as `cs.Dn` it has unknown fields, so the selector decided it). The Dn branch is READ IN CODE only: 0 values |
| msg.ZoneFog.fogs | not a message: a bitmap. Cell index `i = (y - MinY) * Width + (x - MinX)`; the cell is in byte `i // 8` (0-based) under mask `0x80 >> (i % 8)`; a set bit is an unlocked cell. The client pads with zero bytes when it sets a cell beyond the length. Bounds come from `MapZoneLocs` rows, else from the block's own width and height | READ IN CODE: `ed.BaseZoneData` (game_common1, shipped pack; the hot-update copy is byte-identical, diff exit 0). The client only receives it: `ZoneFog` appears in `Dn_Land`, `Dn_LRaid`, `Dn_ARaid`, in no `Up_` message. Rule checked: the set-bit count equals the sibling `fogsNum`, MEASURED 176 of 176 (`fogsNum` non-zero 176 of 176; neither the byte length nor the bit length equals it in any, so the check is not vacuous). Only 11 distinct (length, count) pairs: the honest sample is 11. The count check does not test bit order or bounds; those rest on READ IN CODE |
| 7 fields not in the captures: `aoi.PushPackage.dataList`, btrecord `raw` (in `Up_ReportClientRawResult`), battle `briefMsg` (`BtOutputRound`), and the `data` field of kv `SetRequest`, `GetResponse`, `MGetEntry`, `QueryEntry` | no rule | MEASURED: 0 values in the captures. Searched the 5,379 `.luae` of the hot-update pack by bytes, then the translation: `dataList` none found; `raw` encoded in game_common2 (`reportClientRawResult`, same in the hot-update copy); `briefMsg` decoded at hu_game_module3.lua 5221 into `ed.BattleBriefMsg`; the four kv fields none found |

**Evidence rule.** Only frames on connections to the official servers count (gate and world map); frames from our
own offline server decode in the command but are never evidence. A row is promoted from `SCHEMA` or `SEEN`, never
demoted: `IMPLEMENTED` and `VERIFIED` keep their status and gain the `decoded:` marker, and a row stays `DECODED`
even when the captures that proved it are not on this machine.

## What may be written here

Message names, IDs, field numbers, types and meanings are interoperability information we write ourselves, so
they are allowed. Extracted `.proto` files, generated code, captures, and real values from captures (account IDs,
tokens, item tables) are not ([data-policy.md](../data-policy.md)).
